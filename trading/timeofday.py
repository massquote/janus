"""Time-of-day effect (Breedon & Ranaldo 2013; SNB WP 2011-04): a currency tends to weaken during its own
trading hours. For EURUSD: EUR falls in European hours, rises in US hours.

    python trading/timeofday.py   -> trading/reports/timeofday.md

Test on MT4 H4 history (bid), using the broker's server time (GMT+2 winter / GMT+3 summer, tracking New York DST):
  Leg A (Europe): SELL at the open of the 08:00-server bar (~06 UTC), close at the close of the 12:00 bar (~14 UTC)
  Leg B (US):     BUY  at the open of the 16:00-server bar (~14 UTC), close at the close of the 20:00 bar (~22 UTC)
Costs: live spread + 0.3 pip slippage per round trip. No stops (as in the paper). Results in pips.
Controls: GBPUSD, USDCHF, USDJPY (the paper found no after-cost profit there).
"""

import math
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import data_dir, read_csv  # noqa: E402
from backtest import read_hst  # noqa: E402


def legs(bars):
    """Yield (year, leg, gross price move in the leg's direction) per trading day."""
    by_day = defaultdict(dict)
    for b in bars:
        dt = datetime.fromtimestamp(b["t"], timezone.utc)  # server-time clock
        if dt.weekday() < 5:
            by_day[dt.date()][dt.hour] = b
    for day, h in sorted(by_day.items()):
        if 8 in h and 12 in h:
            yield day.year, "A", h[8]["o"] - h[12]["c"]          # short: profit if price falls
        if 16 in h and 20 in h:
            yield day.year, "B", h[20]["c"] - h[16]["o"]         # long: profit if price rises


def tstat(xs):
    n = len(xs)
    if n < 3:
        return 0.0
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))
    return m / (sd / math.sqrt(n)) if sd else 0.0


def main():
    syms = {r["base"]: r for r in read_csv(data_dir() / "symbols.csv")}
    L = ["# Time-of-day test (Breedon & Ranaldo)", "",
         "Leg A = sell 06→14 UTC (European hours) · Leg B = buy 14→22 UTC (US hours) · costs: live spread + 0.3 pip per trade.", "",
         "| Pair | Leg | Trades | Years | Avg net pips/trade | Win % | t-stat (net) | Net pips total | Years positive |",
         "|---|---|---|---|---|---|---|---|---|"]
    detail = {}
    for pair in ["EURUSD", "GBPUSD", "USDCHF", "USDJPY"]:
        bars = read_hst(pair, 240)
        if len(bars) < 2000:
            continue
        pip = float(syms[pair]["point"]) * (10 if int(syms[pair]["digits"]) in (3, 5) else 1)
        cost = int(syms[pair]["spread_points"]) * float(syms[pair]["point"]) / pip + 0.3
        res = defaultdict(list)
        yearly = defaultdict(lambda: defaultdict(float))
        for year, leg, move in legs(bars):
            net = move / pip - cost
            res[leg].append(net)
            res["A+B"].append(net)
            yearly[leg][year] += net
            yearly["A+B"][year] += net
        for leg in ("A", "B", "A+B"):
            xs = res[leg]
            ys = yearly[leg]
            pos = sum(1 for v in ys.values() if v > 0)
            L.append(f"| {pair} | {leg} | {len(xs)} | {min(ys)}–{max(ys)} | {sum(xs) / len(xs):+.2f} | "
                     f"{100 * sum(x > 0 for x in xs) / len(xs):.1f} | {tstat(xs):+.2f} | {sum(xs):+.0f} | {pos}/{len(ys)} |")
        detail[pair] = yearly
    L += ["", "## EURUSD by year (net pips)", "", "| Year | Leg A (sell Europe) | Leg B (buy US) | A+B |", "|---|---|---|---|"]
    if "EURUSD" in detail:
        y = detail["EURUSD"]
        for yr in sorted(y["A+B"]):
            L.append(f"| {yr} | {y['A'][yr]:+.0f} | {y['B'][yr]:+.0f} | {y['A+B'][yr]:+.0f} |")
    L += ["", "t-stat above about +2 means the average is unlikely to be luck. The paper (1997–2007, interbank prices)",
          "found it for EUR but not GBP/CHF/JPY after costs; this checks whether it survived 2009–2026 at retail costs."]
    (HERE / "reports" / "timeofday.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
