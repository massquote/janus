"""FOMC-day dollar effect (Mueller, Tahbaz-Salehi & Vedolin, Journal of Finance 2017): the USD tends to
weaken on scheduled FOMC days.

    python trading/fomc_test.py   -> trading/reports/fomc.md

Test: for each scheduled FOMC decision in trading/data/events_history.csv, short USD from the open of the
first H4 bar of the FOMC day (broker server date) to the close of the last H4 bar of that day (which includes
the announcement). Pairs: EURUSD, GBPUSD long; USDJPY, USDCHF short (foreign currency long). Costs: live
spread + 0.3 pip. Compared with ALL OTHER days (same hours) as a baseline.
"""

import csv
import math
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import data_dir, read_csv  # noqa: E402
from backtest import gmt_offset_s, read_hst  # noqa: E402

DIR = {"EURUSD": 1, "GBPUSD": 1, "USDJPY": -1, "USDCHF": -1}  # +1 = buy pair = short USD


def fomc_dates():
    out = set()
    with open(HERE / "data" / "events_history.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["event"].startswith("FOMC") and "unscheduled" not in r["event"].lower():
                t = datetime.strptime(r["utc_datetime"], "%Y-%m-%d %H:%M")
                out.add((t + timedelta(hours=2)).date())   # server date (GMT+2/3) of the announcement
    return out


def tstat(xs):
    n = len(xs)
    if n < 3:
        return 0.0
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    return m / (sd / math.sqrt(n)) if sd else 0.0


def main():
    syms = {r["base"]: r for r in read_csv(data_dir() / "symbols.csv")}
    fdays = fomc_dates()
    L = ["# FOMC-day short-USD test", "", f"{len(fdays)} scheduled FOMC days in the calendar. Hold: first to last H4 bar of the FOMC day "
         "(server date), short USD. Costs: live spread + 0.3 pip.", "",
         "| Pair | FOMC days traded | Avg net pips | Win % | t-stat | Other days avg net pips | Other days t-stat |",
         "|---|---|---|---|---|---|---|"]
    basket_f, basket_o = defaultdict(float), defaultdict(float)
    for pair, d in DIR.items():
        bars = read_hst(pair, 240)
        pip = float(syms[pair]["point"]) * (10 if int(syms[pair]["digits"]) in (3, 5) else 1)
        cost = int(syms[pair]["spread_points"]) * float(syms[pair]["point"]) / pip + 0.3
        days = defaultdict(list)
        for b in bars:
            days[datetime.fromtimestamp(b["t"], timezone.utc).date()].append(b)
        f, o = [], []
        for day, bs in days.items():
            if day.weekday() >= 5 or len(bs) < 5:
                continue
            net = (bs[-1]["c"] - bs[0]["o"]) * d / pip - cost
            (f if day in fdays else o).append(net)
            (basket_f if day in fdays else basket_o)[day] += net / len(DIR)
        L.append(f"| {pair} | {len(f)} | {sum(f) / len(f):+.1f} | {100 * sum(x > 0 for x in f) / len(f):.0f} | {tstat(f):+.2f} | "
                 f"{sum(o) / len(o):+.2f} | {tstat(o):+.2f} |")
    bf, bo = list(basket_f.values()), list(basket_o.values())
    L.append(f"| **4-pair basket** | {len(bf)} | {sum(bf) / len(bf):+.1f} | {100 * sum(x > 0 for x in bf) / len(bf):.0f} | "
             f"{tstat(bf):+.2f} | {sum(bo) / len(bo):+.2f} | {tstat(bo):+.2f} |")
    L += ["", "A t-stat above about +2 on FOMC days, while other days are near zero, would support the effect.",
          "FOMC days are only ~8 a year, so even a real effect gives few trades."]
    (HERE / "reports" / "fomc.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
