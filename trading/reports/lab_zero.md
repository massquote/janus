# Strategy lab (2026-11-17 19:26)

Data: MT4 H4 history (EURUSD/GBPUSD/USDJPY/USDCHF since 2009; others since 2025). Costs: live spread + 0.3 pip.
News calendar: not available yet (no news filter).
Out-of-sample = newest 40% of each pair's trades; it was never used to choose parameters.

| Strategy (H4) | Trades | Win % | Expectancy R | Profit factor | Max DD (R) | In-sample exp. | Out-of-sample exp. |
|---|---|---|---|---|---|---|---|
| Donchian 55/20 (Turtle 2) | 1590 | 31.4 | -0.004 | 0.99 | 80.2 | -0.023 | +0.024 |
| TSMOM 12-week, weekly rebalance | 1658 | 47.6 | +0.01 | 1.03 | 29.4 | +0.007 | +0.015 |
| Donchian 20/10 (Turtle 1) | 3163 | 36.3 | +0.022 | 1.05 | 47.2 | +0.036 | +0.001 |
| RSI(2) mean reversion | 9989 | 49.2 | -0.024 | 0.92 | 248.7 | -0.025 | -0.023 |
| Current rules: pullback + 2R | 2482 | 31.9 | -0.047 | 0.93 | 145.9 | -0.055 | -0.034 |
| EMA50/200 cross + 3 ATR trailing | 502 | 35.9 | -0.029 | 0.93 | 34.8 | -0.006 | -0.063 |

## Per pair (expectancy R / trades)

| Strategy | EURUSD | GBPUSD | USDJPY | AUDUSD | USDCAD | USDCHF | NZDUSD |
|---|---|---|---|---|---|---|---|
| Donchian 55/20 (Turtle 2) | -0.065 / 379 | -0.098 / 390 | +0.093 / 346 | -0.2 / 44 | +0.456 / 36 | +0.036 / 358 | +0.089 / 37 |
| Donchian 20/10 (Turtle 1) | +0.002 / 749 | -0.024 / 749 | +0.068 / 715 | +0.053 / 70 | +0.38 / 69 | -0.0 / 742 | +0.098 / 69 |
| EMA50/200 cross + 3 ATR trailing | +0.03 / 107 | -0.048 / 123 | -0.099 / 110 | +0.29 / 7 | +1.222 / 10 | -0.151 / 133 | +0.412 / 12 |
| TSMOM 12-week, weekly rebalance | -0.019 / 394 | +0.004 / 382 | +0.093 / 386 | -0.102 / 34 | -0.146 / 36 | -0.003 / 391 | -0.082 / 35 |
| RSI(2) mean reversion | -0.022 / 2329 | -0.008 / 2332 | -0.051 / 2334 | +0.021 / 230 | -0.053 / 230 | -0.02 / 2294 | -0.011 / 240 |
| Current rules: pullback + 2R | -0.05 / 581 | -0.079 / 632 | -0.029 / 547 | -0.222 / 54 | +0.239 / 46 | -0.026 / 569 | -0.094 / 53 |

Read: expectancy is the average result per trade in R (1R = the initial stop). Profit factor > 1.2 and positive
out-of-sample expectancy are the minimum before any live use. Swaps (overnight interest) are not included.
