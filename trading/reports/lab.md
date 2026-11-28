# Strategy lab (2026-11-17 19:41)

Data: MT4 H4 history (EURUSD/GBPUSD/USDJPY/USDCHF since 2009; others since 2025). Costs: live spread + 0.3 pip.
News calendar: loaded, 1642 events.
Out-of-sample = newest 40% of each pair's trades; it was never used to choose parameters.

| Strategy (H4) | Trades | Win % | Expectancy R | Profit factor | Max DD (R) | In-sample exp. | Out-of-sample exp. |
|---|---|---|---|---|---|---|---|
| Donchian 55/20 (Turtle 2) [no entries 24h before news] | 1487 | 31.6 | -0.006 | 0.99 | 68.8 | -0.022 | +0.019 |
| TSMOM 12-week, weekly rebalance | 1659 | 47.3 | +0.007 | 1.02 | 30.2 | +0.004 | +0.011 |
| TSMOM 12-week, weekly rebalance [no entries 24h before news] | 1640 | 47.4 | +0.008 | 1.02 | 29.5 | +0.006 | +0.011 |
| Donchian 55/20 (Turtle 2) | 1596 | 31.0 | -0.016 | 0.97 | 89.3 | -0.033 | +0.008 |
| Donchian 20/10 (Turtle 1) | 3168 | 35.9 | +0.012 | 1.03 | 54.4 | +0.027 | -0.01 |
| EMA50/200 cross + 3 ATR trailing [no entries 24h before news] | 431 | 37.1 | -0.023 | 0.94 | 31.4 | -0.027 | -0.017 |
| Donchian 20/10 (Turtle 1) [no entries 24h before news] | 2932 | 36.1 | +0.01 | 1.02 | 58.1 | +0.03 | -0.019 |
| RSI(2) mean reversion [no entries 24h before news] | 8801 | 48.2 | -0.038 | 0.87 | 337.5 | -0.042 | -0.032 |
| RSI(2) mean reversion | 9988 | 48.3 | -0.035 | 0.88 | 349.1 | -0.036 | -0.033 |
| Current rules: pullback + 2R | 2495 | 31.6 | -0.057 | 0.92 | 171.0 | -0.065 | -0.044 |
| Current rules: pullback + 2R [no entries 24h before news] | 2233 | 31.6 | -0.056 | 0.92 | 153.0 | -0.053 | -0.061 |
| EMA50/200 cross + 3 ATR trailing | 502 | 35.9 | -0.035 | 0.92 | 36.8 | -0.012 | -0.069 |

## Per pair (expectancy R / trades)

| Strategy | EURUSD | GBPUSD | USDJPY | AUDUSD | USDCAD | USDCHF | NZDUSD |
|---|---|---|---|---|---|---|---|
| Donchian 55/20 (Turtle 2) | -0.083 / 382 | -0.102 / 390 | +0.077 / 348 | -0.206 / 44 | +0.448 / 36 | +0.025 / 359 | +0.08 / 37 |
| Donchian 55/20 (Turtle 2) [no entries 24h before news] | -0.084 / 357 | -0.076 / 362 | +0.071 / 324 | -0.195 / 40 | +0.542 / 31 | +0.037 / 339 | +0.13 / 34 |
| Donchian 20/10 (Turtle 1) | -0.005 / 749 | -0.034 / 751 | +0.061 / 715 | +0.041 / 70 | +0.368 / 69 | -0.011 / 743 | +0.047 / 71 |
| Donchian 20/10 (Turtle 1) [no entries 24h before news] | +0.012 / 682 | -0.044 / 698 | +0.052 / 666 | +0.073 / 65 | +0.387 / 64 | -0.022 / 693 | +0.058 / 64 |
| EMA50/200 cross + 3 ATR trailing | +0.024 / 107 | -0.052 / 123 | -0.105 / 110 | +0.281 / 7 | +1.214 / 10 | -0.157 / 133 | +0.401 / 12 |
| EMA50/200 cross + 3 ATR trailing [no entries 24h before news] | +0.092 / 94 | -0.085 / 105 | -0.163 / 90 | +0.461 / 6 | +1.214 / 10 | -0.129 / 114 | +0.401 / 12 |
| TSMOM 12-week, weekly rebalance | -0.023 / 394 | -0.003 / 383 | +0.089 / 386 | -0.107 / 34 | -0.15 / 36 | -0.003 / 391 | -0.087 / 35 |
| TSMOM 12-week, weekly rebalance [no entries 24h before news] | -0.02 / 393 | +0.001 / 381 | +0.1 / 375 | -0.242 / 30 | -0.15 / 36 | -0.001 / 390 | -0.087 / 35 |
| RSI(2) mean reversion | -0.032 / 2330 | -0.016 / 2330 | -0.06 / 2337 | -0.002 / 230 | -0.065 / 230 | -0.031 / 2291 | -0.026 / 240 |
| RSI(2) mean reversion [no entries 24h before news] | -0.034 / 2043 | -0.014 / 2055 | -0.061 / 2045 | -0.023 / 205 | -0.059 / 207 | -0.04 / 2034 | -0.052 / 212 |
| Current rules: pullback + 2R | -0.056 / 585 | -0.096 / 634 | -0.035 / 547 | -0.222 / 54 | +0.239 / 46 | -0.036 / 575 | -0.111 / 54 |
| Current rules: pullback + 2R [no entries 24h before news] | -0.041 / 516 | -0.099 / 566 | -0.027 / 484 | -0.294 / 51 | +0.267 / 45 | -0.044 / 523 | -0.188 / 48 |

Read: expectancy is the average result per trade in R (1R = the initial stop). Profit factor > 1.2 and positive
out-of-sample expectancy are the minimum before any live use. Swaps (overnight interest) are not included.
