"""Replay simulator: walk through history candle by candle, let a rule decide at each candle close (using only
the past), enter at the next candle's open with a stop and target, then run the timeline forward to see whether the
target or the stop was hit. Tries many signals and settings, tunes on OLD data, then checks on NEW data it never saw.

    python trading/sim.py [PAIR] [patterns]   (default EURUSD; needs PAIR30.hst; "patterns" = candlestick patterns + context)
    -> trading/reports/sim_<PAIR>.md

Honesty rules:
- Decisions use only closed candles; H4 values come from the last COMPLETED 4-hour block.
- Costs: live spread + 0.2 pip slippage per trade.
- If the stop and target are both inside one candle, the stop counts.
- Train = 2024 to 2025-06, Test = 2025-07 to today (continuous 30-minute history starts in 2024). Settings are chosen on Train only.
- Trying hundreds of settings makes some look good by luck, so the report shows how the Train winners did on Test.
"""

import csv
import math
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import product
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import data_dir, read_csv  # noqa: E402
from backtest import read_hst  # noqa: E402

START = datetime(2024, 1, 1)   # 30-minute history is continuous only from 2024 (2022 has a short isolated chunk)
SPLIT = datetime(2025, 7, 1)
SLIP = 0.2


# ----------------------------------------------------------------- indicators (lists aligned with bars)
def ema(xs, n):
    k, out = 2 / (n + 1), []
    for i, v in enumerate(xs):
        out.append(v if i == 0 else v * k + out[-1] * (1 - k))
    return out


def wilder(xs, n):
    out, s = [], 0.0
    for i, v in enumerate(xs):
        s = (s * (n - 1) + v) / n if i >= n else (s * i + v) / (i + 1)
        out.append(s)
    return out


def rsi(c, n):
    g = [0.0] + [max(b - a, 0) for a, b in zip(c, c[1:])]
    l_ = [0.0] + [max(a - b, 0) for a, b in zip(c, c[1:])]
    G, L = wilder(g, n), wilder(l_, n)
    return [100.0 if lo == 0 else 100 - 100 / (1 + gi / lo) for gi, lo in zip(G, L)]


def atr(h, l_, c, n):
    tr = [h[0] - l_[0]] + [max(h[i] - l_[i], abs(h[i] - c[i - 1]), abs(l_[i] - c[i - 1])) for i in range(1, len(c))]
    return wilder(tr, n)


def adx(h, l_, c, n=14):
    pdm = [0.0] + [max(h[i] - h[i - 1], 0) if h[i] - h[i - 1] > l_[i - 1] - l_[i] else 0 for i in range(1, len(c))]
    ndm = [0.0] + [max(l_[i - 1] - l_[i], 0) if l_[i - 1] - l_[i] > h[i] - h[i - 1] else 0 for i in range(1, len(c))]
    a = atr(h, l_, c, n)
    P, N = wilder(pdm, n), wilder(ndm, n)
    dx = [0 if not ai or (p + q) == 0 else 100 * abs(p - q) / (p + q) for p, q, ai in zip(P, N, a)]
    return wilder(dx, n)


def sma_sd(xs, n):
    m, s = [], []
    for i in range(len(xs)):
        w = xs[max(0, i - n + 1):i + 1]
        mu = sum(w) / len(w)
        m.append(mu)
        s.append(math.sqrt(sum((x - mu) ** 2 for x in w) / len(w)))
    return m, s


# ----------------------------------------------------------------- data
def load(pair):
    bars = [b for b in read_hst(pair, 30) if b["t"] >= START.replace(tzinfo=timezone.utc).timestamp()]
    if len(bars) < 5000:
        raise SystemExit(f"{pair}: not enough 30-minute history ({len(bars)} candles).")
    T = [datetime.fromtimestamp(b["t"], timezone.utc).replace(tzinfo=None) for b in bars]   # server time
    O, H, L, C = ([b[k] for b in bars] for k in "ohlc")
    # H4 blocks from M30 (server-time 4h buckets); each M30 bar sees the last COMPLETED block
    blocks, cur, key = [], None, None
    blk_of = []
    for t, o, h, l_, c in zip(T, O, H, L, C):
        k = (t.date(), t.hour // 4)
        if k != key:
            if cur:
                blocks.append(cur)
            cur, key = [o, h, l_, c], k
        else:
            cur[1], cur[2], cur[3] = max(cur[1], h), min(cur[2], l_), c
        blk_of.append(len(blocks) - 1)            # index of last completed block
    hc = [b[3] for b in blocks]
    hh = [b[1] for b in blocks]
    hl = [b[2] for b in blocks]
    h4 = {"e50": ema(hc, 50), "e200": ema(hc, 200), "adx": adx(hh, hl, hc), "rsi": rsi(hc, 14)}
    d = {"T": T, "O": O, "H": H, "L": L, "C": C, "blk": blk_of, "h4": h4,
         "e20": ema(C, 20), "e40": ema(C, 40), "e100": ema(C, 100), "rsi14": rsi(C, 14), "rsi2": rsi(C, 2),
         "atr": atr(H, L, C, 14)}
    d["bbm"], d["bbs"] = sma_sd(C, 20)
    return d


def news_block(T):
    """Server-time candles within 30 min of a high-impact USD/EUR event (any time inside the candle)."""
    ev = []
    with open(HERE / "data" / "events_history.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["currency"] in ("USD", "EUR"):
                ev.append(datetime.strptime(r["utc_datetime"], "%Y-%m-%d %H:%M") + timedelta(hours=2))
    ev.sort()
    out, j = [], 0
    for t in T:
        while j < len(ev) and ev[j] < t - timedelta(minutes=60):
            j += 1
        out.append(j < len(ev) and ev[j] <= t + timedelta(minutes=60))
    return out


# ----------------------------------------------------------------- signals: return +1 / -1 / 0 at bar i (decided at its close)
def trend(d, i, adx_min):
    b = d["blk"][i]
    if b < 200:
        return 0
    h = d["h4"]
    if h["adx"][b] < adx_min:
        return 0
    return 1 if h["e50"][b] > h["e200"][b] else -1


def sig_pullback(d, i, p):        # our current idea: H4 trend + pullback to the M30 EMA40 (≈ H1 EMA20) and close back
    t = trend(d, i, p["adx"])
    if not t:
        return 0
    e = d["e40"][i]
    if t > 0 and d["L"][i] <= e < d["C"][i] and d["rsi14"][i] > 45:
        return 1
    if t < 0 and d["H"][i] >= e > d["C"][i] and d["rsi14"][i] < 55:
        return -1
    return 0


def sig_rsi_pull(d, i, p):        # H4 trend + M30 RSI(14) dips below 40 then crosses back up (mirror for shorts)
    t = trend(d, i, p["adx"])
    r0, r1 = d["rsi14"][i - 1], d["rsi14"][i]
    if t > 0 and r0 < p["lvl"] <= r1:
        return 1
    if t < 0 and r0 > 100 - p["lvl"] >= r1:
        return -1
    return 0


def sig_breakout(d, i, p):        # close beyond the last N candles' high/low, optionally only with the H4 trend
    n = p["n"]
    hi, lo = max(d["H"][i - n:i]), min(d["L"][i - n:i])
    s = 1 if d["C"][i] > hi else -1 if d["C"][i] < lo else 0
    if s and p["adx"] is not None and trend(d, i, p["adx"]) != s:
        return 0
    return s


def sig_meanrev(d, i, p):         # Connors-style: RSI(2) extreme against the H4 trend, buy the dip in an uptrend
    t = trend(d, i, 0)
    if t > 0 and d["rsi2"][i] < p["lvl"]:
        return 1
    if t < 0 and d["rsi2"][i] > 100 - p["lvl"]:
        return -1
    return 0


def sig_bbfade(d, i, p):          # range market (H4 ADX low): fade a close outside the 2-sigma Bollinger band
    b = d["blk"][i]
    if b < 200 or d["h4"]["adx"][b] >= p["adx_max"]:
        return 0
    m, s = d["bbm"][i], d["bbs"][i]
    if d["C"][i] < m - 2 * s:
        return 1
    if d["C"][i] > m + 2 * s:
        return -1
    return 0


def sig_ema_cross(d, i, p):       # M30 EMA20 crosses EMA100, with the H4 trend
    a0, a1, b0, b1 = d["e20"][i - 1], d["e20"][i], d["e100"][i - 1], d["e100"][i]
    s = 1 if a0 <= b0 and a1 > b1 else -1 if a0 >= b0 and a1 < b1 else 0
    return s if s and trend(d, i, p["adx"]) == s else 0


def sig_london_orb(d, i, p):      # Asian range (server 02:00–09:30) breakout during London/NY (server 10–17)
    t = d["T"][i]
    if not 10 <= t.hour < 17:
        return 0
    key = t.date()
    rng = d.setdefault("_asia", {}).get(key)
    if rng is None:
        hs = [j for j in range(max(0, i - 40), i) if d["T"][j].date() == key and 2 <= d["T"][j].hour < 10]
        rng = (max(d["H"][j] for j in hs), min(d["L"][j] for j in hs)) if len(hs) >= 10 else (None, None)
        d["_asia"][key] = rng
    hi, lo = rng
    if hi is None:
        return 0
    s = 1 if d["C"][i] > hi else -1 if d["C"][i] < lo else 0
    if s and p["trend"] and trend(d, i, 0) != s:
        return 0
    return s


SIGNALS = {
    "pullback (current idea)": (sig_pullback, [{"adx": a} for a in (0, 20, 30)]),
    "RSI pullback": (sig_rsi_pull, [{"adx": a, "lvl": v} for a in (0, 20) for v in (30, 40)]),
    "breakout": (sig_breakout, [{"n": n, "adx": a} for n in (20, 48) for a in (None, 0, 25)]),
    "RSI(2) mean reversion": (sig_meanrev, [{"lvl": v} for v in (5, 10)]),
    "Bollinger fade (range)": (sig_bbfade, [{"adx_max": a} for a in (20, 25)]),
    "EMA cross": (sig_ema_cross, [{"adx": a} for a in (0, 20)]),
    "London breakout": (sig_london_orb, [{"trend": t} for t in (False, True)]),
}
# ----------------------------------------------------------------- candlestick patterns + the formula's context
def pat_dir(d, i, pat):
    """+1 bullish / -1 bearish pattern completed at candle i (M30), else 0."""
    O, H, L, C, A = d["O"], d["H"], d["L"], d["C"], d["atr"]
    rng = H[i] - L[i]
    if rng <= 0 or rng < 0.5 * A[i]:
        return 0
    body = abs(C[i] - O[i])
    if pat in ("engulfing", "any reversal"):
        pb = abs(C[i - 1] - O[i - 1])
        if C[i - 1] < O[i - 1] and C[i] > O[i] and C[i] >= O[i - 1] and O[i] <= C[i - 1] and body > pb:
            return 1
        if C[i - 1] > O[i - 1] and C[i] < O[i] and C[i] <= O[i - 1] and O[i] >= C[i - 1] and body > pb:
            return -1
    if pat in ("pin bar", "any reversal"):
        lw, uw = min(O[i], C[i]) - L[i], H[i] - max(O[i], C[i])
        if lw >= 2 * body and lw >= 0.6 * rng and C[i] >= L[i] + 0.66 * rng:
            return 1
        if uw >= 2 * body and uw >= 0.6 * rng and C[i] <= H[i] - 0.66 * rng:
            return -1
    if pat == "inside-bar break":
        if H[i - 1] <= H[i - 2] and L[i - 1] >= L[i - 2]:
            if C[i] > H[i - 2]:
                return 1
            if C[i] < L[i - 2]:
                return -1
    if pat == "double bottom/top":          # retest of the 24h low/high (within 0.3 ATR) that closes back away from it
        lo, hi = min(L[i - 48:i - 3]), max(H[i - 48:i - 3])
        if abs(L[i] - lo) <= 0.3 * A[i] and min(L[i - 3:i]) > lo and C[i] > O[i] and C[i] > L[i] + 0.5 * rng:
            return 1
        if abs(H[i] - hi) <= 0.3 * A[i] and max(H[i - 3:i]) < hi and C[i] < O[i] and C[i] < H[i] - 0.5 * rng:
            return -1
    return 0


def sig_pattern(d, i, p):
    s = pat_dir(d, i, p["pat"])
    if not s:
        return 0
    ctx = p["ctx"]
    if "trend" in ctx and trend(d, i, 20) != s:
        return 0
    if "pullback" in ctx:                   # the candle touched the M30 EMA40 (≈ H1 EMA20), i.e. a pullback in the trend
        e = d["e40"][i]
        if not (d["L"][i] <= e <= d["H"][i] or abs((d["L"][i] if s > 0 else d["H"][i]) - e) <= 0.3 * d["atr"][i]):
            return 0
    if "level" in ctx:                      # at support (for buys) / resistance (for sells): the last 24h low / high
        lo, hi = min(d["L"][i - 48:i]), max(d["H"][i - 48:i])
        near = (d["L"][i] - lo <= 0.5 * d["atr"][i]) if s > 0 else (hi - d["H"][i] <= 0.5 * d["atr"][i])
        if not near:
            return 0
    if "RSI" in ctx:                         # momentum stretched the other way before the pattern
        r = d["rsi14"][i - 1]
        if (s > 0 and r > 40) or (s < 0 and r < 60):
            return 0
    return s


PATTERNS = {f"pattern: {pat}": (sig_pattern, [{"pat": pat, "ctx": c} for c in
                                               ("none", "trend", "trend+pullback", "level", "trend+level", "level+RSI", "trend+RSI")])
            for pat in ("engulfing", "pin bar", "any reversal", "inside-bar break", "double bottom/top")}


EXITS = [{"k": k, "R": R, "hold": h} for k, R, h in product((1.0, 1.5, 2.5), (1.0, 1.5, 2.0, 3.0), (16, 48))]
FILTERS = [{"session": s, "news": n} for s, n in ((False, False), (True, False), (True, True))]


# ----------------------------------------------------------------- simulation
def simulate(d, fn, p, ex, flt, pip, cost, news):
    T, O, H, L, C, A = d["T"], d["O"], d["H"], d["L"], d["C"], d["atr"]
    trades, i, n = [], 260 * 8, len(C) - 1
    while i < n:
        s = 0
        if (not flt["session"] or 9 <= T[i].hour < 21) and not (flt["news"] and (news[i] or news[i + 1])):
            s = fn(d, i, p)
        if not s:
            i += 1
            continue
        if (T[i + 1] - T[i]) > timedelta(hours=6):          # weekend / data gap: skip
            i += 1
            continue
        entry = O[i + 1]
        stop = ex["k"] * A[i]
        if stop / pip < 3:
            i += 1
            continue
        sl, tp = entry - s * stop, entry + s * ex["R"] * stop
        res, j = None, i + 1
        last = min(n, i + ex["hold"])
        while j <= last:
            if (T[j] - T[j - 1]) > timedelta(hours=6) and j > i + 1:   # gap (weekend): exit at the open after it
                res = (O[j] - entry) * s
                break
            hit_sl = L[j] <= sl if s > 0 else H[j] >= sl
            hit_tp = H[j] >= tp if s > 0 else L[j] <= tp
            if hit_sl:
                res = -stop
                break
            if hit_tp:
                res = ex["R"] * stop
                break
            j += 1
        if res is None:
            j = min(j, n)
            res = (C[j] - entry) * s
        net_pips = res / pip - cost
        trades.append((T[i + 1], net_pips / (stop / pip), net_pips))
        i = j + 1
    return trades


def stats(tr):
    if not tr:
        return {"n": 0, "avgR": 0, "win": 0, "t": 0, "pips": 0}
    r = [x[1] for x in tr]
    n, m = len(r), sum(r) / len(r)
    sd = math.sqrt(sum((x - m) ** 2 for x in r) / (n - 1)) if n > 1 else 0
    return {"n": n, "avgR": m, "win": 100 * sum(x[2] > 0 for x in tr) / n, "t": m / (sd / math.sqrt(n)) if sd else 0,
            "pips": sum(x[2] for x in tr)}


def fmt(s):
    return f"{s['n']} | {s['avgR']:+.3f} | {s['win']:.0f}% | {s['t']:+.2f} | {s['pips']:+.0f}"


def main():
    pair = (sys.argv[1] if len(sys.argv) > 1 else "EURUSD").upper()
    global SIGNALS
    tag = ""
    if "patterns" in sys.argv[2:]:
        SIGNALS, tag = PATTERNS, "_patterns"
    sy = {r["base"]: r for r in read_csv(data_dir() / "symbols.csv")}[pair]
    pip = float(sy["point"]) * (10 if int(sy["digits"]) in (3, 5) else 1)
    cost = int(sy["spread_points"]) * float(sy["point"]) / pip + SLIP
    print(f"Loading {pair} 30-minute history…", flush=True)
    d = load(pair)
    news = news_block(d["T"])
    rows = []
    total = sum(len(v[1]) for v in SIGNALS.values()) * len(EXITS) * len(FILTERS)
    print(f"{len(d['C'])} candles {d['T'][0]:%Y-%m-%d} → {d['T'][-1]:%Y-%m-%d}; testing {total} rule combinations…", flush=True)
    for name, (fn, plist) in SIGNALS.items():
        for p, ex, flt in product(plist, EXITS, FILTERS):
            tr = simulate(d, fn, p, ex, flt, pip, cost, news)
            tr_in = [x for x in tr if x[0] < SPLIT]
            tr_out = [x for x in tr if x[0] >= SPLIT]
            rows.append({"signal": name, "p": p, "ex": ex, "flt": flt, "train": stats(tr_in), "test": stats(tr_out)})
        print(f"  done: {name}", flush=True)

    ok = [r for r in rows if r["train"]["n"] >= 60 and r["test"]["n"] >= 30]
    ok.sort(key=lambda r: r["train"]["avgR"], reverse=True)
    pos_train = [r for r in ok if r["train"]["avgR"] > 0]
    both = [r for r in ok if r["train"]["avgR"] > 0 and r["test"]["avgR"] > 0]
    def desc(r):
        f = ("session" if r["flt"]["session"] else "any hour") + (" + news filter" if r["flt"]["news"] else "")
        return f"{r['signal']} {r['p']} · stop {r['ex']['k']}×ATR, target {r['ex']['R']}R, max {r['ex']['hold'] // 2}h · {f}"

    L = [f"# Replay simulator: {pair} 30-minute candles{tag.replace('_', ' ')}", "",
         f"{len(d['C'])} candles, {d['T'][0]:%d %b %Y} → {d['T'][-1]:%d %b %Y} (server time). Costs {cost:.1f} pips/trade. "
         f"Train < {SPLIT:%b %Y} ≤ Test. {len(rows)} combinations tested, {len(ok)} with enough trades.", "",
         f"- Positive on Train: **{len(pos_train)}** of {len(ok)}",
         f"- Positive on BOTH Train and Test: **{len(both)}** of {len(ok)}", "",
         "## Best per signal family (chosen on Train), and what happened on Test", "",
         "| Rule | Train trades | avg R | win | t | pips | Test trades | avg R | win | t | pips |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    seen = set()
    for r in ok:
        if r["signal"] in seen:
            continue
        seen.add(r["signal"])
        L.append(f"| {desc(r)} | {fmt(r['train'])} | {fmt(r['test'])} |")
    L += ["", "## Top 15 on Train overall → Test", "",
          "| Rule | Train trades | avg R | win | t | pips | Test trades | avg R | win | t | pips |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in ok[:15]:
        L.append(f"| {desc(r)} | {fmt(r['train'])} | {fmt(r['test'])} |")
    top = ok[:15]
    if top:
        L += ["", f"Average Test result of the Top 15 Train rules: **{sum(r['test']['avgR'] for r in top) / len(top):+.3f}R** per trade."]
    robust = sorted(both, key=lambda r: min(r["train"]["t"], r["test"]["t"]), reverse=True)[:10]
    L += ["", "## Most robust (positive in both, ranked by the weaker t-stat)", "",
          "| Rule | Train trades | avg R | win | t | pips | Test trades | avg R | win | t | pips |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in robust:
        L.append(f"| {desc(r)} | {fmt(r['train'])} | {fmt(r['test'])} |")
    L += ["", "How to read: avg R is the average result per trade in units of the risk (−1 = full stop, +2 = 2R target). "
          "t above ~2 on BOTH periods would be worth paper-trading. With hundreds of combinations, expect a few to look "
          "good by luck; a real edge should hold on Test."]
    out = HERE / "reports" / f"sim_{pair}{tag}.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
