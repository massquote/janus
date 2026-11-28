"""Measure the strategy on MT4's stored history instead of judging it by eye.

    python trading/backtest.py            # replay + probability table for the 7 majors
                                          # -> trading/reports/backtest.md and trading/stats.json

Data: MT4's own .hst history files (bid prices). Costs: the live spread from symbols.csv (Classic
account, about 0.9 pip) is paid on every trade. Day-trade horizon: a trade still open after 24 H1 bars is
closed at market. If a bar touches both the stop and the target, the STOP is assumed first (conservative).

1. Replay: H4 trend (EMA50/EMA200 + ADX >= 20) -> H1 aligned -> pullback to H1 EMA20 -> H1 close back
   in the trend direction (an H1 stand-in for the M15 trigger: M15 history is only ~1 month) -> enter next
   bar open; stop beyond the 10-bar swing (>= 1 ATR, skip if > 2.5 ATR); target 2R; session 07-20 UTC.
2. Probability table: for EVERY in-session H1 bar with an H4 trend, a hypothetical trade in the H4
   direction (stop 1.2 H1 ATR, target 2R, 24 bars), grouped by conditions (H4 strength, how stretched,
   H1 alignment, pullback). analyze.py quotes the matching group for each new plan.
"""

import json
import struct
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import adx, atr, data_dir, ema, read_csv, wilder  # noqa: E402

PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD"]
HORIZON = 24          # H1 bars (one trading day)
SESSION = (7, 20)     # UTC hours for entries
RR = 2.0


# ----------------------------------------------------------------- data
def hist_dir() -> Path:
    term = data_dir().parents[2]          # ...\Terminal\<id>
    for d in (term / "history").iterdir():
        if d.is_dir() and any(d.glob("EURUSD60.hst")):
            return d
    raise SystemExit("MT4 history folder not found.")


def read_hst(sym: str, tf: int) -> list[dict]:
    p = hist_dir() / f"{sym}{tf}.hst"
    if not p.exists():
        return []
    b = p.read_bytes()
    out = []
    for off in range(148, len(b) - 59, 60):           # v401 record: time, open, high, low, close, ...
        t, o, h, l_, c = struct.unpack_from("<qdddd", b, off)
        out.append({"t": t, "o": o, "h": h, "l": l_, "c": c})
    return out


def rsi_series(closes: list[float], n: int = 14) -> list[float]:
    gains = [0.0] + [max(b - a, 0) for a, b in zip(closes, closes[1:])]
    losses = [0.0] + [max(a - b, 0) for a, b in zip(closes, closes[1:])]
    g, l_ = wilder(gains, n), wilder(losses, n)
    return [100.0 if lo == 0 else 100 - 100 / (1 + gi / lo) for gi, lo in zip(g, l_)]


def gmt_offset_s() -> int:
    acc = data_dir() / "account.csv"
    try:
        return int(float(read_csv(acc)[0]["server_gmt_offset_s"]))
    except Exception:  # noqa: BLE001
        return 7200


# ----------------------------------------------------------------- features
def h4_state(h4: list[dict]):
    closes = [b["c"] for b in h4]
    e50, e200, a, r = ema(closes, 50), ema(closes, 200), adx(h4), rsi_series(closes)
    states = []
    for i, b in enumerate(h4):
        tr = 1 if e50[i] > e200[i] and b["c"] > e50[i] else -1 if e50[i] < e200[i] and b["c"] < e50[i] else 0
        states.append({"close_t": b["t"] + 4 * 3600, "trend": tr, "adx": a[i], "rsi": r[i]})
    return states


def bucket_adx(x: float) -> str:
    return "<20" if x < 20 else "20-30" if x < 30 else "30-45" if x < 45 else "45+"


def bucket_stretch(rsi: float, trend: int) -> str:
    """How far price has already run in the trend direction (H4 RSI seen from the trade's side)."""
    r = rsi if trend == 1 else 100 - rsi
    return "stretched" if r > 70 else "extended" if r > 60 else "normal"


def simulate(h1, i, direction, dist, spread):
    """Enter at bar i+1 open; returns R result (after spread) and how it ended."""
    if i + 1 >= len(h1):
        return None
    entry_bid = h1[i + 1]["o"]
    if direction == 1:
        entry = entry_bid + spread          # buy at ask
        sl, tp = entry - dist, entry + RR * dist
        for j in range(i + 1, min(i + 1 + HORIZON, len(h1))):
            b = h1[j]
            if b["l"] <= sl:
                return -1.0, "stop"
            if b["h"] >= tp:
                return RR, "target"
        last = h1[min(i + HORIZON, len(h1) - 1)]["c"]
        return (last - entry) / dist, "timeout"
    entry = entry_bid                        # sell at bid, exits at ask (= bid + spread)
    sl, tp = entry + dist, entry - RR * dist
    for j in range(i + 1, min(i + 1 + HORIZON, len(h1))):
        b = h1[j]
        if b["h"] + spread >= sl:
            return -1.0, "stop"
        if b["l"] + spread <= tp:
            return RR, "target"
    last = h1[min(i + HORIZON, len(h1) - 1)]["c"] + spread
    return (entry - last) / dist, "timeout"


# ----------------------------------------------------------------- run
def run():
    syms = {r["base"]: r for r in read_csv(data_dir() / "symbols.csv")}
    off = gmt_offset_s()
    replay = {}
    table = defaultdict(lambda: {"n": 0, "target": 0, "stop": 0, "timeout": 0, "sumR": 0.0})
    span = {}

    for pair in PAIRS:
        h1, h4 = read_hst(pair, 60), read_hst(pair, 240)
        if len(h1) < 300 or len(h4) < 250:
            continue
        spread = int(syms[pair]["spread_points"]) * float(syms[pair]["point"]) if pair in syms else 0.0001
        st = h4_state(h4)
        closes = [b["c"] for b in h1]
        e20, e50, a1 = ema(closes, 20), ema(closes, 50), atr(h1)
        span[pair] = (datetime.fromtimestamp(h1[0]["t"] - off, timezone.utc).date().isoformat(),
                      datetime.fromtimestamp(h1[-1]["t"] - off, timezone.utc).date().isoformat())
        k = 0
        trades, last_exit = [], -1
        for i in range(210, len(h1) - 1):
            bar_close = h1[i]["t"] + 3600
            while k + 1 < len(st) and st[k + 1]["close_t"] <= bar_close:
                k += 1
            s = st[k]
            if s["close_t"] > bar_close or s["trend"] == 0:
                continue
            hour = datetime.fromtimestamp(h1[i]["t"] - off, timezone.utc).hour
            if not (SESSION[0] <= hour < SESSION[1]):
                continue
            d = s["trend"]
            aligned = (e20[i] > e50[i] and closes[i] > e50[i]) if d == 1 else (e20[i] < e50[i] and closes[i] < e50[i])
            pulled = any((h1[j]["l"] <= e20[j] + 0.3 * a1[j]) if d == 1 else (h1[j]["h"] >= e20[j] - 0.3 * a1[j])
                         for j in range(i - 5, i + 1))

            # --- probability table (every bar)
            res = simulate(h1, i, d, 1.2 * a1[i], spread)
            if res:
                key = f"adx {bucket_adx(s['adx'])} | {bucket_stretch(s['rsi'], d)} | H1 {'aligned' if aligned else 'not aligned'} | {'pullback' if pulled else 'no pullback'}"
                for kk in (key, "ALL bars with an H4 trend"):
                    t = table[kk]
                    t["n"] += 1
                    t[res[1]] += 1
                    t["sumR"] += res[0]

            # --- replay of the strategy rules
            if i <= last_exit or s["adx"] < 20 or not aligned or not pulled:
                continue
            trig = (closes[i - 1] <= e20[i - 1] and closes[i] > e20[i]) if d == 1 else \
                   (closes[i - 1] >= e20[i - 1] and closes[i] < e20[i])
            if not trig:
                continue
            entry = h1[i + 1]["o"]
            if d == 1:
                swing = min(b["l"] for b in h1[i - 9:i + 1])
                dist = max(entry + spread - (swing - 0.2 * a1[i]), a1[i])
            else:
                swing = max(b["h"] for b in h1[i - 9:i + 1])
                dist = max((swing + 0.2 * a1[i]) - entry, a1[i])
            if dist > 2.5 * a1[i]:
                continue
            r = simulate(h1, i, d, dist, spread)
            if r:
                trades.append({"R": r[0], "how": r[1], "t": h1[i]["t"] - off, "dir": d})
                last_exit = i + HORIZON  # one trade per pair at a time
        replay[pair] = trades
    return replay, table, span


def summarize(trades):
    n = len(trades)
    if not n:
        return {"n": 0}
    wins = sum(1 for t in trades if t["R"] > 0)
    R = [t["R"] for t in trades]
    eq, peak, dd, streak, worst = 0.0, 0.0, 0.0, 0, 0
    for r in R:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
        streak = streak + 1 if r < 0 else 0
        worst = max(worst, streak)
    return {"n": n, "win_rate": round(100 * wins / n, 1), "expectancy_R": round(sum(R) / n, 3),
            "total_R": round(sum(R), 2), "max_drawdown_R": round(dd, 2), "worst_losing_streak": worst,
            "targets": sum(1 for t in trades if t["how"] == "target"), "stops": sum(1 for t in trades if t["how"] == "stop"),
            "timeouts": sum(1 for t in trades if t["how"] == "timeout")}


def main():
    replay, table, span = run()
    stats = {"generated": datetime.now().isoformat(timespec="seconds"), "horizon_h1_bars": HORIZON, "rr": RR,
             "history": span, "replay": {p: summarize(t) for p, t in replay.items()},
             "replay_all": summarize([t for ts in replay.values() for t in ts]),
             "table": {k: {**v, "p_target": round(100 * v["target"] / v["n"], 1), "p_stop": round(100 * v["stop"] / v["n"], 1),
                           "expectancy_R": round(v["sumR"] / v["n"], 3)} for k, v in table.items() if v["n"]}}
    (HERE / "stats.json").write_text(json.dumps(stats, indent=1), encoding="utf-8")

    L = [f"# Backtest ({stats['generated']})", "",
         "H1 history per pair: " + ", ".join(f"{p} {a}→{b}" for p, (a, b) in span.items()),
         f"Costs: live spread on every trade · 2R target · stop beyond swing (≥ 1 ATR) · closed after {HORIZON} H1 bars.",
         "", "## 1. Strategy replay (H1 version of the rules)", "",
         "| Pair | Trades | Win % | Expectancy (R/trade) | Total R | Max drawdown (R) | Worst losing streak | Target / Stop / Timeout |",
         "|---|---|---|---|---|---|---|---|"]
    for p, s in list(stats["replay"].items()) + [("ALL", stats["replay_all"])]:
        if s["n"]:
            L.append(f"| {p} | {s['n']} | {s['win_rate']} | {s['expectancy_R']:+} | {s['total_R']:+} | {s['max_drawdown_R']} | "
                     f"{s['worst_losing_streak']} | {s['targets']}/{s['stops']}/{s['timeouts']} |")
        else:
            L.append(f"| {p} | 0 | | | | | | |")
    L += ["", "Break-even win rate at 2R is about 33% before costs. Expectancy > 0 means the rules made money over this period.",
          "", "## 2. Probability table: trade in the H4 direction from any in-session hour", "",
          "Stop 1.2 H1 ATR, target 2R, 24 bars. `P(2R first)` vs `P(stop first)`; the rest timed out.", "",
          "| Conditions | Samples | P(2R first) | P(stop first) | Expectancy (R) |", "|---|---|---|---|---|"]
    for k, v in sorted(stats["table"].items(), key=lambda kv: -kv[1]["expectancy_R"]):
        if v["n"] >= 30:
            L.append(f"| {k} | {v['n']} | {v['p_target']}% | {v['p_stop']}% | {v['expectancy_R']:+} |")
    L += ["", "Groups with fewer than 30 samples are hidden (too few to trust). Past results don't guarantee future ones;",
          "four months of H1 data covers only one market regime (largely a strong-USD trend)."]
    (HERE / "reports" / "backtest.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
