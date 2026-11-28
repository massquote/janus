"""Slower, swing-trading version of the trend rules, tested on MT4's long H4 history (up to 17 years).

    python trading/backtest_swing.py   -> trading/reports/backtest_swing.md

Why: the evidence for trend following is about multi-week trends (time-series momentum), not hours.
Rules (longs; shorts mirrored), on H4 bars:
  trend    EMA300 > EMA1200 (≈ daily EMA50/EMA200) and close > EMA300
  pullback price came within 0.5 ATR of the H4 EMA50 in the last 10 bars
  trigger  H4 close back above EMA50
  stop     beyond the 20-bar swing - 0.3 ATR, at least 1.5 ATR, skip if > 4 ATR; target 2R
  exit     stop / target / after 60 H4 bars (~2 weeks)
Costs: live spread + an extra 0.3 pip for slippage, every trade. Each half of the history is shown
separately to see whether the result is stable or just one lucky period.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import atr, data_dir, ema, read_csv  # noqa: E402
from backtest import read_hst, summarize  # noqa: E402

PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD"]
HORIZON, RR = 60, 2.0


def run_pair(pair, spread):
    h4 = read_hst(pair, 240)
    if len(h4) < 1500:
        return [], None
    c = [b["c"] for b in h4]
    e300, e1200, e50, a = ema(c, 300), ema(c, 1200), ema(c, 50), atr(h4)
    trades, last_exit = [], -1
    for i in range(1300, len(h4) - 1):
        if i <= last_exit:
            continue
        d = 1 if e300[i] > e1200[i] and c[i] > e300[i] else -1 if e300[i] < e1200[i] and c[i] < e300[i] else 0
        if not d:
            continue
        pulled = any((h4[j]["l"] <= e50[j] + 0.5 * a[j]) if d == 1 else (h4[j]["h"] >= e50[j] - 0.5 * a[j]) for j in range(i - 9, i + 1))
        trig = (c[i - 1] <= e50[i - 1] and c[i] > e50[i]) if d == 1 else (c[i - 1] >= e50[i - 1] and c[i] < e50[i])
        if not (pulled and trig):
            continue
        entry = h4[i + 1]["o"] + (spread if d == 1 else 0)
        if d == 1:
            dist = max(entry - (min(b["l"] for b in h4[i - 19:i + 1]) - 0.3 * a[i]), 1.5 * a[i])
        else:
            dist = max((max(b["h"] for b in h4[i - 19:i + 1]) + 0.3 * a[i]) - entry, 1.5 * a[i])
        if dist > 4 * a[i]:
            continue
        sl, tp = (entry - dist, entry + RR * dist) if d == 1 else (entry + dist, entry - RR * dist)
        res = None
        for j in range(i + 1, min(i + 1 + HORIZON, len(h4))):
            b = h4[j]
            lo, hi = (b["l"], b["h"]) if d == 1 else (b["l"] + spread, b["h"] + spread)
            if (d == 1 and lo <= sl) or (d == -1 and hi >= sl):
                res = (-1.0, "stop")
                break
            if (d == 1 and hi >= tp) or (d == -1 and lo <= tp):
                res = (RR, "target")
                break
            last_exit = j
        if res is None:
            last = h4[min(i + HORIZON, len(h4) - 1)]["c"] + (0 if d == 1 else spread)
            res = ((last - entry) / dist * d, "timeout")
        trades.append({"R": res[0], "how": res[1], "t": h4[i]["t"], "dir": d})
        last_exit = max(last_exit, i + 1)
    span = (datetime.fromtimestamp(h4[0]["t"], timezone.utc).year, datetime.fromtimestamp(h4[-1]["t"], timezone.utc).year)
    return trades, span


def main():
    syms = {r["base"]: r for r in read_csv(data_dir() / "symbols.csv")}
    L = ["# Swing backtest on H4 history", "",
         "Trend EMA300/EMA1200 on H4 (≈ daily 50/200) · pullback to H4 EMA50 · stop ≥ 1.5 ATR · target 2R · max ~2 weeks · "
         "costs: live spread + 0.3 pip slippage.", "",
         "| Pair | Years | Trades | Win % | Expectancy (R) | Total R | Max DD (R) | Worst streak | 1st half exp. | 2nd half exp. |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    allt, out = [], {}
    for p in PAIRS:
        pip = float(syms[p]["point"]) * (10 if int(syms[p]["digits"]) in (3, 5) else 1)
        spread = int(syms[p]["spread_points"]) * float(syms[p]["point"]) + 0.3 * pip
        trades, span = run_pair(p, spread)
        if not trades:
            L.append(f"| {p} | not enough H4 history | | | | | | | | |")
            continue
        s, h = summarize(trades), len(trades) // 2
        s1, s2 = summarize(trades[:h]), summarize(trades[h:])
        out[p] = {**s, "years": span, "first_half": s1["expectancy_R"], "second_half": s2["expectancy_R"]}
        allt += trades
        L.append(f"| {p} | {span[0]}–{span[1]} | {s['n']} | {s['win_rate']} | {s['expectancy_R']:+} | {s['total_R']:+} | "
                 f"{s['max_drawdown_R']} | {s['worst_losing_streak']} | {s1['expectancy_R']:+} | {s2['expectancy_R']:+} |")
    sa = summarize(allt)
    L.append(f"| **ALL** | | {sa['n']} | {sa['win_rate']} | **{sa['expectancy_R']:+}** | {sa['total_R']:+} | {sa['max_drawdown_R']} | {sa['worst_losing_streak']} | | |")
    L += ["", "Expectancy > 0 in BOTH halves is the sign of a rule that isn't just one lucky period."]
    (HERE / "reports" / "backtest_swing.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    (HERE / "stats_swing.json").write_text(json.dumps({"pairs": out, "all": sa}, indent=1), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
