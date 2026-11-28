# Backtest (2026-11-17T19:20:26)

H1 history per pair: EURUSD 2026-07-21→2026-11-17, GBPUSD 2026-07-21→2026-11-17, USDJPY 2026-07-21→2026-11-17, AUDUSD 2026-07-21→2026-11-17, USDCAD 2026-07-21→2026-11-17, USDCHF 2026-07-21→2026-11-17, NZDUSD 2026-07-21→2026-11-17
Costs: live spread on every trade · 2R target · stop beyond swing (≥ 1 ATR) · closed after 24 H1 bars.

## 1. Strategy replay (H1 version of the rules)

| Pair | Trades | Win % | Expectancy (R/trade) | Total R | Max drawdown (R) | Worst losing streak | Target / Stop / Timeout |
|---|---|---|---|---|---|---|---|
| EURUSD | 12 | 58.3 | +0.539 | +6.47 | 1.68 | 2 | 4/3/5 |
| GBPUSD | 16 | 31.2 | -0.152 | -2.43 | 4.0 | 4 | 3/10/3 |
| USDJPY | 8 | 0.0 | -0.902 | -7.21 | 7.21 | 8 | 0/7/1 |
| AUDUSD | 9 | 33.3 | +0.0 | +0.0 | 2.0 | 2 | 3/6/0 |
| USDCAD | 19 | 26.3 | -0.377 | -7.16 | 7.16 | 5 | 1/12/6 |
| USDCHF | 11 | 27.3 | -0.263 | -2.89 | 5.14 | 6 | 1/7/3 |
| NZDUSD | 13 | 38.5 | +0.027 | +0.35 | 7.0 | 7 | 3/7/3 |
| ALL | 88 | 31.8 | -0.146 | -12.88 | 23.47 | 11 | 15/52/21 |

Break-even win rate at 2R is about 33% before costs. Expectancy > 0 means the rules made money over this period.

## 2. Probability table: trade in the H4 direction from any in-session hour

Stop 1.2 H1 ATR, target 2R, 24 bars. `P(2R first)` vs `P(stop first)`; the rest timed out.

| Conditions | Samples | P(2R first) | P(stop first) | Expectancy (R) |
|---|---|---|---|---|
| adx <20 | extended | H1 aligned | no pullback | 83 | 42.2% | 56.6% | +0.297 |
| adx 30-45 | extended | H1 aligned | no pullback | 65 | 41.5% | 56.9% | +0.276 |
| adx 20-30 | stretched | H1 aligned | pullback | 51 | 39.2% | 58.8% | +0.207 |
| adx <20 | normal | H1 aligned | no pullback | 70 | 40.0% | 60.0% | +0.2 |
| adx 30-45 | stretched | H1 aligned | no pullback | 156 | 37.8% | 59.6% | +0.171 |
| adx 30-45 | normal | H1 aligned | pullback | 155 | 38.1% | 61.9% | +0.142 |
| adx <20 | normal | H1 not aligned | pullback | 464 | 35.6% | 62.3% | +0.089 |
| adx 45+ | stretched | H1 aligned | pullback | 254 | 32.3% | 59.4% | +0.072 |
| adx 30-45 | normal | H1 not aligned | pullback | 342 | 33.6% | 63.5% | +0.056 |
| adx 20-30 | normal | H1 aligned | no pullback | 32 | 28.1% | 62.5% | +0.048 |
| adx 20-30 | normal | H1 not aligned | pullback | 492 | 31.1% | 63.0% | +0.033 |
| adx 45+ | stretched | H1 aligned | no pullback | 114 | 29.8% | 61.4% | +0.022 |
| adx 45+ | normal | H1 not aligned | pullback | 80 | 28.8% | 63.8% | -0.004 |
| ALL bars with an H4 trend | 4629 | 30.0% | 64.6% | -0.025 |
| adx 20-30 | extended | H1 aligned | no pullback | 130 | 30.0% | 68.5% | -0.067 |
| adx 45+ | extended | H1 aligned | pullback | 266 | 27.4% | 62.8% | -0.076 |
| adx <20 | normal | H1 aligned | pullback | 406 | 29.6% | 68.5% | -0.082 |
| adx 30-45 | extended | H1 aligned | pullback | 357 | 26.6% | 65.0% | -0.086 |
| adx 30-45 | stretched | H1 aligned | pullback | 160 | 23.1% | 67.5% | -0.139 |
| adx <20 | extended | H1 aligned | pullback | 148 | 23.0% | 66.9% | -0.194 |
| adx 20-30 | extended | H1 aligned | pullback | 320 | 23.4% | 69.7% | -0.197 |
| adx 20-30 | normal | H1 aligned | pullback | 259 | 22.0% | 70.7% | -0.253 |
| adx 20-30 | stretched | H1 aligned | no pullback | 67 | 17.9% | 71.6% | -0.335 |

Groups with fewer than 30 samples are hidden (too few to trust). Past results don't guarantee future ones;
four months of H1 data covers only one market regime (largely a strong-USD trend).
