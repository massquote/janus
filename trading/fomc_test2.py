"""Follow-up tests for the FOMC-day short-USD effect (see fomc_test.py).

    python trading/fomc_test2.py   -> trading/reports/fomc2.md

Test 1, stop loss: same trade (short USD from the first to the last H4 bar of the Fed day), but with a stop at
k x the pair's daily ATR(14) (previous 14 days, no look-ahead). H4 bars don't show the path inside a bar, so a
bar whose adverse extreme touches the stop counts as stopped (pessimistic), exit = stop - 0.5 pip slippage.

Test 2, "priced-in" decisions: split Fed days by what the Fed did. Since 2015 every hike and scheduled cut was
signalled and fully priced in before the meeting, so "change" days approximate a priced-in move. Outcomes are
hard-coded from the Fed's decision history; 2026 meetings are excluded (outcomes not in this list).
"""

import math
import sys
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import data_dir, read_csv  # noqa: E402
from backtest import read_hst  # noqa: E402
from fomc_test import DIR, fomc_dates, tstat  # noqa: E402

HIKES = {date(*map(int, d.split("-"))) for d in [
    "2015-12-16", "2016-12-14", "2017-03-15", "2017-06-14", "2017-12-13", "2018-03-21", "2018-06-13", "2018-09-26",
    "2018-12-19", "2022-03-16", "2022-05-04", "2022-06-15", "2022-07-27", "2022-09-21", "2022-11-02", "2022-12-14",
    "2023-02-01", "2023-03-22", "2023-05-03", "2023-07-26"]}
CUTS = {date(*map(int, d.split("-"))) for d in [
    "2019-07-31", "2019-09-18", "2019-10-30", "2024-09-18", "2024-11-07", "2024-12-18", "2025-09-17", "2025-10-29",
    "2025-12-10"]}
SLIP = 0.5
KS = [None, 1.0, 0.75, 0.5, 0.35]


def outcome(day):
    """day is the server date; the US decision date is the same day (announcement 18-19 UTC = 20-22 server)."""
    if day.year >= 2026:
        return None
    if day in HIKES:
        return "hike"
    if day in CUTS:
        return "cut"
    return "hold"


def summary(xs):
    if not xs:
        return "| 0 | | | |"
    return f"| {len(xs)} | {sum(xs) / len(xs):+.1f} | {100 * sum(x > 0 for x in xs) / len(xs):.0f} | {tstat(xs):+.2f} |"


def main():
    syms = {r["base"]: r for r in read_csv(data_dir() / "symbols.csv")}
    fdays = fomc_dates()
    res = defaultdict(lambda: defaultdict(float))     # k -> day -> basket pips
    stopped = defaultdict(int)
    for pair, d in DIR.items():
        bars = read_hst(pair, 240)
        pip = float(syms[pair]["point"]) * (10 if int(syms[pair]["digits"]) in (3, 5) else 1)
        cost = int(syms[pair]["spread_points"]) * float(syms[pair]["point"]) / pip + 0.3
        days = defaultdict(list)
        for b in bars:
            days[datetime.fromtimestamp(b["t"], timezone.utc).date()].append(b)
        order = sorted(k for k, v in days.items() if k.weekday() < 5 and len(v) >= 5)
        rng = {k: (max(b["h"] for b in days[k]) - min(b["l"] for b in days[k])) / pip for k in order}
        for i, day in enumerate(order):
            if day not in fdays or i < 14:
                continue
            bs = days[day]
            atr = sum(rng[x] for x in order[i - 14:i]) / 14
            entry = bs[0]["o"]
            for k in KS:
                net = None
                if k is not None:
                    stop = k * atr
                    for b in bs:
                        adverse = (entry - b["l"]) / pip if d > 0 else (b["h"] - entry) / pip
                        if adverse >= stop:
                            net = -stop - SLIP - cost
                            stopped[k] += 1
                            break
                if net is None:
                    net = (bs[-1]["c"] - entry) * d / pip - cost
                res[k][day] += net / len(DIR)

    L = ["# FOMC-day short USD: follow-up tests", "",
         "Basket = EURUSD + GBPUSD long, USDJPY + USDCHF short, equal weight, pips per pair per Fed day after costs "
         "(live spread + 0.3 pip; stops add 0.5 pip slippage). Stops are judged pessimistically on H4 bars.", "",
         "## Test 1: with a stop loss", "",
         "| Stop | Days | Avg net pips | Win % | t-stat | 2014–2026 days | Avg | Win % | t |", "|---|---|---|---|---|---|---|---|---|"]
    for k in KS:
        xs = list(res[k].values())
        late = [v for dd, v in res[k].items() if dd.year >= 2014]
        label = "none (original)" if k is None else f"{k} x daily ATR ({stopped[k]} pair-trades stopped)"
        L.append(f"| {label} {summary(xs)} {summary(late)[1:]}")

    L += ["", "## Test 2: by what the Fed did (no stop)", "",
          "| Decision | Days | Avg net pips | Win % | t-stat |", "|---|---|---|---|---|"]
    groups = defaultdict(list)
    for dd, v in res[None].items():
        o = outcome(dd)
        if o:
            groups[o].append(v)
            if o != "hold":
                groups["any change (priced-in)"].append(v)
        else:
            groups["2026 (outcome not listed)"].append(v)
    for g in ["hold", "hike", "cut", "any change (priced-in)", "2026 (outcome not listed)"]:
        L.append(f"| {g} {summary(groups[g])}")
    cyc = [v for dd, v in res[None].items() if date(2022, 3, 1) <= dd <= date(2023, 7, 31)]
    L.append(f"| 2022–23 hiking cycle (all meetings) {summary(cyc)}")
    L += ["", "## By year (no stop)", "", "| Year | Days | Avg net pips | Win % | t-stat |", "|---|---|---|---|---|"]
    by_year = defaultdict(list)
    for dd, v in sorted(res[None].items()):
        by_year[dd.year].append(v)
    for yr, xs in by_year.items():
        L.append(f"| {yr} {summary(xs)}")
    L += ["", "2025–2026 days: " + ", ".join(f"{dd:%d %b %Y} {v:+.0f}" for dd, v in sorted(res[None].items()) if dd.year >= 2025)]
    L += ["", "Note: every hike and scheduled cut since 2015 was signalled in advance, so 'hike' days are the closest "
          "historical match to a fully priced-in hike. Samples are small; treat the split as a direction check, not proof."]
    (HERE / "reports" / "fomc2.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
