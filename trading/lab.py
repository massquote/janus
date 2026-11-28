"""Strategy lab: test many strategies on MT4's history with real costs, honestly.

    python trading/lab.py                 -> trading/reports/lab.md (+ lab.json)
    python trading/lab.py --last-week     -> also replays the last 7 days with that day's events

Every strategy is a function that, at a closed bar i, may return an entry: direction, initial stop distance
and an exit style. The simulator then walks forward bar by bar:
  - costs: live spread + 0.3 pip slippage on every trade (sells exit at ask)
  - a bar touching both stop and target counts as a STOP (conservative)
  - exits: fixed target (R multiple), ATR trailing stop, opposite-channel exit, max holding time
  - optional news filter: no entries within N hours before a high-impact event for either currency
    (needs trading/data/events_history.csv: utc_datetime,currency,event,source)
Results are split into IN-SAMPLE (older 60%) and OUT-OF-SAMPLE (newest 40%); only rules that work in
both are worth trading. Parameters are fixed up front (no tuning on the out-of-sample part).
"""

import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import adx, atr, data_dir, ema, read_csv  # noqa: E402
from backtest import gmt_offset_s, read_hst, rsi_series  # noqa: E402

PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD"]
TF_SECONDS = {240: 4 * 3600, 1440: 86400, 60: 3600}


# ----------------------------------------------------------------- events
def load_events() -> list[tuple[int, str, str]]:
    p = HERE / "data" / "events_history.csv"
    if not p.exists():
        return []
    out = []
    with open(p, newline="", encoding="utf-8", errors="ignore") as f:
        for r in csv.DictReader(f):
            try:
                t = datetime.strptime(r["utc_datetime"].strip(), "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
            except (ValueError, KeyError):
                continue
            out.append((int(t.timestamp()), r.get("currency", "").strip(), r.get("event", "").strip()))
    return sorted(out)


def events_near(events, pair, utc_ts, before_h, after_h=0):
    c1, c2 = pair[:3], pair[3:]
    return [e for e in events if e[1] in (c1, c2) and utc_ts - after_h * 3600 <= e[0] <= utc_ts + before_h * 3600]


# ----------------------------------------------------------------- simulator
def simulate(bars, i, d, stop_dist, spread, exit_style, a, extra=None):
    """Enter at bar i+1 open. exit_style: ('target', R, max_bars) | ('trail', atr_mult, max_bars) |
    ('channel', n, max_bars). Returns (R, how, exit_index)."""
    if i + 1 >= len(bars):
        return None
    entry = bars[i + 1]["o"] + (spread if d == 1 else 0.0)
    sl = entry - d * stop_dist
    kind, param, max_bars = exit_style
    tp = entry + d * param * stop_dist if kind == "target" else None
    end = min(i + 1 + max_bars, len(bars))
    for j in range(i + 1, end):
        b = bars[j]
        lo, hi = (b["l"], b["h"]) if d == 1 else (b["l"] + spread, b["h"] + spread)
        if (d == 1 and lo <= sl) or (d == -1 and hi >= sl):
            return (sl - entry) * d / stop_dist, "stop", j
        if tp is not None and ((d == 1 and hi >= tp) or (d == -1 and lo <= tp)):
            return param, "target", j
        # update trailing / channel exits at the close of bar j (applies from the next bar)
        if kind == "trail":
            new = (b["c"] - param * a[j]) if d == 1 else (b["c"] + spread + param * a[j])
            sl = max(sl, new) if d == 1 else min(sl, new)
        elif kind == "channel" and j >= param:
            ch = min(x["l"] for x in bars[j - param + 1:j + 1]) if d == 1 else max(x["h"] for x in bars[j - param + 1:j + 1]) + spread
            sl = max(sl, ch) if d == 1 else min(sl, ch)
    last = bars[end - 1]["c"] + (0 if d == 1 else spread)
    return (last - entry) * d / stop_dist, "timeout", end - 1


# ----------------------------------------------------------------- strategies
# Each returns (direction, stop_distance, exit_style) or None. ind = precomputed indicators.
def s_donchian_55_20(bars, i, ind):
    """Turtle system 2 style: 55-bar breakout, exit on 20-bar opposite channel, stop 2 ATR."""
    if i < 56:
        return None
    hi = max(b["h"] for b in bars[i - 55:i])
    lo = min(b["l"] for b in bars[i - 55:i])
    c = bars[i]["c"]
    if c > hi:
        return 1, 2 * ind["atr"][i], ("channel", 20, 400)
    if c < lo:
        return -1, 2 * ind["atr"][i], ("channel", 20, 400)
    return None


def s_donchian_20_10(bars, i, ind):
    """Turtle system 1 style: 20-bar breakout, 10-bar exit, stop 2 ATR."""
    if i < 21:
        return None
    hi = max(b["h"] for b in bars[i - 20:i])
    lo = min(b["l"] for b in bars[i - 20:i])
    c = bars[i]["c"]
    if c > hi:
        return 1, 2 * ind["atr"][i], ("channel", 10, 300)
    if c < lo:
        return -1, 2 * ind["atr"][i], ("channel", 10, 300)
    return None


def s_ema_trend_trail(bars, i, ind):
    """Trend following: EMA50 crosses EMA200; stop 3 ATR, trailing 3 ATR (let winners run)."""
    e50, e200 = ind["e50"], ind["e200"]
    if i < 201:
        return None
    if e50[i - 1] <= e200[i - 1] and e50[i] > e200[i]:
        return 1, 3 * ind["atr"][i], ("trail", 3.0, 600)
    if e50[i - 1] >= e200[i - 1] and e50[i] < e200[i]:
        return -1, 3 * ind["atr"][i], ("trail", 3.0, 600)
    return None


def s_pullback_2r(bars, i, ind):
    """Our current rules (for comparison): trend + pullback to EMA50 + fixed 2R."""
    e50, e200, e20, a = ind["e50"], ind["e200"], ind["e20"], ind["atr"]
    if i < 201:
        return None
    c = bars[i]["c"]
    d = 1 if e50[i] > e200[i] and c > e50[i] else -1 if e50[i] < e200[i] and c < e50[i] else 0
    if not d:
        return None
    pulled = any((bars[j]["l"] <= e20[j] + 0.3 * a[j]) if d == 1 else (bars[j]["h"] >= e20[j] - 0.3 * a[j]) for j in range(i - 5, i + 1))
    trig = (bars[i - 1]["c"] <= e20[i - 1] < c) if d == 1 else (bars[i - 1]["c"] >= e20[i - 1] > c)
    if pulled and trig:
        return d, 1.5 * a[i], ("target", 2.0, 60)
    return None


def s_rsi2_reversion(bars, i, ind):
    """Short-term mean reversion: RSI(2) < 10 buy / > 90 sell, only against nothing (no trend filter);
    exit when price crosses EMA5 proxy via 5-bar time stop; stop 2 ATR."""
    r = ind["rsi2"][i]
    if r < 10:
        return 1, 2 * ind["atr"][i], ("target", 1.0, 5)
    if r > 90:
        return -1, 2 * ind["atr"][i], ("target", 1.0, 5)
    return None


def s_tsmom_weekly(bars, i, ind):
    """Time-series momentum (Moskowitz-Ooi-Pedersen style, simplified for one account): on the first H4
    bar of each week, go with the sign of the past ~12-week return; hold one week; stop 4 ATR."""
    look = ind["bars_per_week"] * 12
    if i < look + 1 or not ind["week_start"][i]:
        return None
    ret = bars[i]["c"] / bars[i - look]["c"] - 1
    d = 1 if ret > 0 else -1
    return d, 4 * ind["atr"][i], ("target", 99.0, ind["bars_per_week"])


STRATEGIES = {
    "Donchian 55/20 (Turtle 2)": s_donchian_55_20,
    "Donchian 20/10 (Turtle 1)": s_donchian_20_10,
    "EMA50/200 cross + 3 ATR trailing": s_ema_trend_trail,
    "TSMOM 12-week, weekly rebalance": s_tsmom_weekly,
    "RSI(2) mean reversion": s_rsi2_reversion,
    "Current rules: pullback + 2R": s_pullback_2r,
}


# ----------------------------------------------------------------- engine
def indicators(bars, tf):
    c = [b["c"] for b in bars]
    off = gmt_offset_s()
    week_start = [False] + [datetime.fromtimestamp(bars[k]["t"] - off, timezone.utc).isocalendar()[1]
                            != datetime.fromtimestamp(bars[k - 1]["t"] - off, timezone.utc).isocalendar()[1]
                            for k in range(1, len(bars))]
    return {"atr": atr(bars), "e20": ema(c, 20), "e50": ema(c, 50), "e200": ema(c, 200),
            "rsi2": rsi_series(c, 2), "adx": adx(bars), "week_start": week_start,
            "bars_per_week": 5 * 86400 // TF_SECONDS[tf]}


def run_strategy(fn, pair, bars, tf, spread, events, news_filter_h):
    ind = indicators(bars, tf)
    off = gmt_offset_s()
    trades, busy_until = [], -1
    for i in range(1, len(bars) - 1):
        if i <= busy_until:
            continue
        sig = fn(bars, i, ind)
        if not sig:
            continue
        d, dist, style = sig
        if dist <= 0:
            continue
        entry_utc = bars[i + 1]["t"] - off
        near = events_near(events, pair, entry_utc, news_filter_h) if (events and news_filter_h) else []
        if near:
            continue
        r = simulate(bars, i, d, dist, spread, style, ind["atr"])
        if r:
            trades.append({"R": r[0], "how": r[1], "t": entry_utc, "dir": d, "pair": pair,
                           "events_in_trade": len(events_near(events, pair, entry_utc, (r[2] - i) * TF_SECONDS[tf] / 3600)) if events else None})
            busy_until = r[2]
    return trades


def stats(trades):
    n = len(trades)
    if not n:
        return {"n": 0}
    R = [t["R"] for t in trades]
    gross_win = sum(r for r in R if r > 0)
    gross_loss = -sum(r for r in R if r < 0)
    eq = peak = dd = 0.0
    for r in R:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {"n": n, "win": round(100 * sum(r > 0 for r in R) / n, 1), "exp": round(sum(R) / n, 3),
            "pf": round(gross_win / gross_loss, 2) if gross_loss else None, "total": round(sum(R), 1), "dd": round(dd, 1)}


def main():
    syms = {r["base"]: r for r in read_csv(data_dir() / "symbols.csv")}
    events = load_events()
    results = {}
    L = [f"# Strategy lab ({datetime.now():%Y-%m-%d %H:%M})", "",
         f"Data: MT4 H4 history (EURUSD/GBPUSD/USDJPY/USDCHF since 2009; others since 2025). Costs: live spread + 0.3 pip.",
         f"News calendar: {'loaded, ' + str(len(events)) + ' events' if events else 'not available yet (no news filter)'}.",
         "Out-of-sample = newest 40% of each pair's trades; it was never used to choose parameters.", ""]
    for name, fn in STRATEGIES.items():
        for nf in ([0, 24] if events else [0]):
            all_tr, oos_tr, ins_tr, per = [], [], [], {}
            for pair in PAIRS:
                bars = read_hst(pair, 240)
                if len(bars) < 400 or pair not in syms:
                    continue
                pip = float(syms[pair]["point"]) * (10 if int(syms[pair]["digits"]) in (3, 5) else 1)
                import os
                cost = float(os.environ["LAB_COST_PIPS"]) if os.environ.get("LAB_COST_PIPS") else None
                spread = cost * pip if cost is not None else int(syms[pair]["spread_points"]) * float(syms[pair]["point"]) + 0.3 * pip
                tr = run_strategy(fn, pair, bars, 240, spread, events, nf)
                cut = int(len(tr) * 0.6)
                ins_tr += tr[:cut]
                oos_tr += tr[cut:]
                all_tr += tr
                per[pair] = stats(tr)
            key = name + (f" [no entries {nf}h before news]" if nf else "")
            results[key] = {"all": stats(all_tr), "in_sample": stats(ins_tr), "out_of_sample": stats(oos_tr), "per_pair": per}
    L += ["| Strategy (H4) | Trades | Win % | Expectancy R | Profit factor | Max DD (R) | In-sample exp. | Out-of-sample exp. |",
          "|---|---|---|---|---|---|---|---|"]
    for k, v in sorted(results.items(), key=lambda kv: -(kv[1]["out_of_sample"].get("exp") or -9)):
        a, i_, o = v["all"], v["in_sample"], v["out_of_sample"]
        if a["n"]:
            L.append(f"| {k} | {a['n']} | {a['win']} | {a['exp']:+} | {a['pf']} | {a['dd']} | {i_.get('exp', 0):+} | {o.get('exp', 0):+} |")
    L += ["", "## Per pair (expectancy R / trades)", "",
          "| Strategy | " + " | ".join(PAIRS) + " |", "|---|" + "---|" * len(PAIRS)]
    for k, v in results.items():
        L.append(f"| {k} | " + " | ".join(f"{v['per_pair'][p]['exp']:+} / {v['per_pair'][p]['n']}" if v["per_pair"].get(p, {}).get("n") else "-" for p in PAIRS) + " |")
    L += ["", "Read: expectancy is the average result per trade in R (1R = the initial stop). Profit factor > 1.2 and positive",
          "out-of-sample expectancy are the minimum before any live use. Swaps (overnight interest) are not included."]
    (HERE / "reports" / "lab.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    (HERE / "lab.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
