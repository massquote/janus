# Strategy lab (2026-11-17 19:22)

Data: MT4 H4 history (EURUSD/GBPUSD/USDJPY/USDCHF since 2009; others since 2025). Costs: live spread + 0.3 pip.
News calendar: not available yet (no news filter).
Out-of-sample = newest 40% of each pair's trades; it was never used to choose parameters.

| Strategy (H4) | Trades | Win % | Expectancy R | Profit factor | Max DD (R) | In-sample exp. | Out-of-sample exp. |
|---|---|---|---|---|---|---|---|
| TSMOM 12-week, weekly rebalance | 1659 | 47.3 | +0.007 | 1.02 | 30.2 | +0.004 | +0.011 |
| Donchian 55/20 (Turtle 2) | 1596 | 31.0 | -0.016 | 0.97 | 89.3 | -0.033 | +0.008 |
| Donchian 20/10 (Turtle 1) | 3168 | 35.9 | +0.012 | 1.03 | 54.4 | +0.027 | -0.01 |
| RSI(2) mean reversion | 9988 | 48.3 | -0.035 | 0.88 | 349.1 | -0.036 | -0.033 |
| Current rules: pullback + 2R | 2495 | 31.6 | -0.057 | 0.92 | 171.0 | -0.065 | -0.044 |
| EMA50/200 cross + 3 ATR trailing | 502 | 35.9 | -0.035 | 0.92 | 36.8 | -0.012 | -0.069 |

## Per pair (expectancy R / trades)

| Strategy | EURUSD | GBPUSD | USDJPY | AUDUSD | USDCAD | USDCHF | NZDUSD |
|---|---|---|---|---|---|---|---|
| Donchian 55/20 (Turtle 2) | -0.083 / 382 | -0.102 / 390 | +0.077 / 348 | -0.206 / 44 | +0.448 / 36 | +0.025 / 359 | +0.08 / 37 |
| Donchian 20/10 (Turtle 1) | -0.005 / 749 | -0.034 / 751 | +0.061 / 715 | +0.041 / 70 | +0.368 / 69 | -0.011 / 743 | +0.047 / 71 |
| EMA50/200 cross + 3 ATR trailing | +0.024 / 107 | -0.052 / 123 | -0.105 / 110 | +0.281 / 7 | +1.214 / 10 | -0.157 / 133 | +0.401 / 12 |
| TSMOM 12-week, weekly rebalance | -0.023 / 394 | -0.003 / 383 | +0.089 / 386 | -0.107 / 34 | -0.15 / 36 | -0.003 / 391 | -0.087 / 35 |
| RSI(2) mean reversion | -0.032 / 2330 | -0.016 / 2330 | -0.06 / 2337 | -0.002 / 230 | -0.065 / 230 | -0.031 / 2291 | -0.026 / 240 |
| Current rules: pullback + 2R | -0.056 / 585 | -0.096 / 634 | -0.035 / 547 | -0.222 / 54 | +0.239 / 46 | -0.036 / 575 | -0.111 / 54 |

Read: expectancy is the average result per trade in R (1R = the initial stop). Profit factor > 1.2 and positive
out-of-sample expectancy are the minimum before any live use. Swaps (overnight interest) are not included.
