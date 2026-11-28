"""Seasonality scan: does a currency pair tend to rise or fall at a certain hour or on a certain weekday?

    python trading/seasonality.py   -> trading/reports/seasonality.md

- Day of week: D1 candles (server days), all 7 majors, 2009–2026, open→close in pips.
- Time of day: H4 candles, all 7 majors, each 4-hour block (UTC labels), open→close in pips.
- Hour of day: EURUSD M30 candles (2024–2026) combined into hours.
Every cell is split into two halves of the history; a usable pattern has the SAME sign in both halves, |t| ≥ 2
overall, AND an average move bigger than the trading cost (live spread + 0.2 pip), because you pay the cost every
time you trade it. With ~200 cells tested, about 10 will pass |t| ≥ 2 by luck alone, so the halves check matters.
"""

import math
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import data_dir, read_csv  # noqa: E402
from backtest import read_hst  # noqa: E402

PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD"]
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"]


def tstat(xs):
    n = len(xs)
    if n < 3:
        return 0.0
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    return m / (sd / math.sqrt(n)) if sd else 0.0


def utc_offset(t):
    """Fusion server time = GMT+2, GMT+3 during US daylight saving (2nd Sun Mar → 1st Sun Nov)."""
    y = t.year
    mar = datetime(y, 3, 8) + timedelta(days=(6 - datetime(y, 3, 8).weekday()) % 7)
    nov = datetime(y, 11, 1) + timedelta(days=(6 - datetime(y, 11, 1).weekday()) % 7)
    return 3 if mar <= t < nov else 2


MODE = "c2c" if "c2c" in sys.argv else "o2c"


def cells(rows, key, cost):
    """rows: (datetime, pips). Returns rows of stats per key value with halves."""
    if not rows:
        return {}
    rows.sort()
    mid = rows[len(rows) // 2][0]
    g = defaultdict(lambda: ([], [], []))
    for t, p in rows:
        k = key(t)
        if k is None:
            continue
        a, b, c = g[k]
        a.append(p)
        (b if t < mid else c).append(p)
    out = {}
    for k, (a, b, c) in g.items():
        m = sum(a) / len(a)
        mb, mc = (sum(b) / len(b) if b else 0), (sum(c) / len(c) if c else 0)
        same = (mb > 0) == (mc > 0)
        out[k] = {"n": len(a), "avg": m, "t": tstat(a), "h1": mb, "h2": mc, "t1": tstat(b), "t2": tstat(c),
                  "pass": same and abs(tstat(a)) >= 2 and abs(m) > cost and abs(mb) > cost / 2 and abs(mc) > cost / 2,
                  "split": mid}
    return out


def main():
    syms = {r["base"]: r for r in read_csv(data_dir() / "symbols.csv")}
    L = ["# Seasonality scan: hour-of-day and day-of-week", "",
         ("Measured close→close (previous candle's close to this close), which avoids rollover-spread opening prices. " if MODE == "c2c" else "") + "Average open→close move in pips (positive = pair rose). **Bold** = passes all checks: same sign in both halves "
         "of the history, |t| ≥ 2, and bigger than the trading cost. 1st/2nd = the two halves.", ""]
    passed = []

    # ---- day of week (D1)
    L += ["## Day of week (daily candles)", "", "| Pair | Years | " + " | ".join(DAYS) + " |", "|---|---|" + "---|" * 5]
    for pair in PAIRS:
        s = syms[pair]
        pip = float(s["point"]) * (10 if int(s["digits"]) in (3, 5) else 1)
        cost = int(s["spread_points"]) * float(s["point"]) / pip + 0.2
        hb = read_hst(pair, 1440)
        rows = [(datetime.fromtimestamp(b["t"], timezone.utc).replace(tzinfo=None),
                 (b["c"] - (a["c"] if MODE == "c2c" else b["o"])) / pip) for a, b in zip(hb, hb[1:])]
        rows = [r for r in rows if r[0].weekday() < 5]
        if not rows:
            continue
        c = cells(rows, lambda t: t.weekday(), cost)
        txt = []
        for d in range(5):
            x = c.get(d)
            if not x:
                txt.append("")
                continue
            cell = f"{x['avg']:+.1f} (t {x['t']:+.1f}; {x['h1']:+.1f}/{x['h2']:+.1f})"
            if x["pass"]:
                cell = f"**{cell}**"
                passed.append(f"{pair} {DAYS[d]} (whole day): {x['avg']:+.1f} pips/day, t {x['t']:+.2f}, halves {x['h1']:+.1f} / {x['h2']:+.1f} (split {x['split']:%Y})")
            txt.append(cell)
        L.append(f"| {pair} | {rows[0][0]:%Y}–{rows[-1][0]:%Y} | " + " | ".join(txt) + " |")

    # ---- 4-hour blocks (H4), labelled by UTC start hour
    L += ["", "## Time of day (4-hour blocks, UTC start hour)", ""]
    for pair in PAIRS:
        s = syms[pair]
        pip = float(s["point"]) * (10 if int(s["digits"]) in (3, 5) else 1)
        cost = int(s["spread_points"]) * float(s["point"]) / pip + 0.2
        rows = []
        hb = read_hst(pair, 240)
        for a, b in zip(hb, hb[1:]):
            t = datetime.fromtimestamp(b["t"], timezone.utc).replace(tzinfo=None)
            if t.weekday() < 5 and b["t"] - a["t"] <= 4 * 3600 * 3:
                rows.append((t, (b["c"] - (a["c"] if MODE == "c2c" else b["o"])) / pip))
        if not rows:
            continue
        c = cells(rows, lambda t: (t.hour - utc_offset(t)) % 24, cost)
        keys = sorted(c)
        if pair == PAIRS[0]:
            L += ["| Pair | " + " | ".join(f"{k:02d}:00" for k in keys) + " |", "|---|" + "---|" * len(keys)]
        txt = []
        for k in keys:
            x = c[k]
            cell = f"{x['avg']:+.1f} (t {x['t']:+.1f})"
            if x["pass"]:
                cell = f"**{cell}**"
                passed.append(f"{pair} {k:02d}:00–{(k + 4) % 24:02d}:00 UTC: {x['avg']:+.1f} pips/block, t {x['t']:+.2f}, halves {x['h1']:+.1f} / {x['h2']:+.1f}")
            txt.append(cell)
        L.append(f"| {pair} | " + " | ".join(txt) + " |")
    L += ["", "UTC labels shift by an hour around daylight-saving changes in Europe/US; the blocks are approximate."]

    # ---- hours (EURUSD M30 → hourly), plus hour × weekday
    s = syms["EURUSD"]
    pip = float(s["point"]) * 10
    cost = int(s["spread_points"]) * float(s["point"]) / pip + 0.2
    m30 = [b for b in read_hst("EURUSD", 30) if b["t"] >= datetime(2024, 3, 29, tzinfo=timezone.utc).timestamp()]
    hours = defaultdict(lambda: [None, None])
    prev_c = None
    for b in m30:
        t = datetime.fromtimestamp(b["t"], timezone.utc).replace(tzinfo=None)
        k = t.replace(minute=0)
        h = hours[k]
        if h[0] is None:
            h[0] = prev_c if (MODE == "c2c" and prev_c is not None) else b["o"]
        h[1] = b["c"]
        prev_c = b["c"]
    rows = [(k, (o_c[1] - o_c[0]) / pip) for k, o_c in hours.items() if k.weekday() < 5]
    c = cells(rows, lambda t: (t.hour - utc_offset(t)) % 24, cost)
    L += ["", f"## EURUSD hour by hour (30-minute data, {rows and min(rows)[0]:%b %Y}–{rows and max(rows)[0]:%b %Y})", "",
          "| UTC hour | Avg pips | t | 1st half | 2nd half |", "|---|---|---|---|---|"]
    for k in sorted(c):
        x = c[k]
        row = f"| {k:02d}:00 | {x['avg']:+.2f} | {x['t']:+.2f} | {x['h1']:+.2f} | {x['h2']:+.2f} |"
        if x["pass"]:
            row = row.replace(f"| {k:02d}:00 |", f"| **{k:02d}:00** |")
            passed.append(f"EURUSD {k:02d}:00 UTC hour: {x['avg']:+.2f} pips, t {x['t']:+.2f}, halves {x['h1']:+.2f} / {x['h2']:+.2f}")
        L.append(row)
    cw = cells(rows, lambda t: (t.weekday(), (t.hour - utc_offset(t)) % 24), cost)
    best = sorted(cw.items(), key=lambda kv: -abs(kv[1]["t"]))[:10]
    L += ["", "### EURUSD weekday × hour: the 10 strongest of 120 cells", "",
          "| Cell | n | Avg pips | t | 1st half | 2nd half | Passes |", "|---|---|---|---|---|---|---|"]
    for (wd, hr), x in best:
        L.append(f"| {DAYS[wd]} {hr:02d}:00 UTC | {x['n']} | {x['avg']:+.2f} | {x['t']:+.2f} | {x['h1']:+.2f} | {x['h2']:+.2f} | {'yes' if x['pass'] else 'no'} |")
        if x["pass"]:
            passed.append(f"EURUSD {DAYS[wd]} {hr:02d}:00 UTC: {x['avg']:+.2f} pips, t {x['t']:+.2f}, halves {x['h1']:+.2f} / {x['h2']:+.2f}")

    L += ["", "## Patterns that pass every check", ""] + ([f"- {p}" for p in passed] or ["- none"])
    L += ["", f"Cells tested: about {5 * 7 + 6 * 7 + 24 + 120}. Expect roughly 5% to show |t| ≥ 2 by luck; the halves and "
          "cost checks remove most of those, but anything here still needs a forward (paper) test."]
    (HERE / "reports" / f"seasonality{'_c2c' if MODE == 'c2c' else ''}.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
