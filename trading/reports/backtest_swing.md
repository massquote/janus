# Swing backtest on H4 history

Trend EMA300/EMA1200 on H4 (≈ daily 50/200) · pullback to H4 EMA50 · stop ≥ 1.5 ATR · target 2R · max ~2 weeks · costs: live spread + 0.3 pip slippage.

| Pair | Years | Trades | Win % | Expectancy (R) | Total R | Max DD (R) | Worst streak | 1st half exp. | 2nd half exp. |
|---|---|---|---|---|---|---|---|---|---|
| EURUSD | 2009–2026 | 210 | 27.1 | -0.245 | -51.45 | 58.7 | 12 | -0.292 | -0.198 |
| GBPUSD | 2009–2026 | 215 | 34.4 | -0.087 | -18.62 | 21.77 | 8 | -0.12 | -0.053 |
| USDJPY | 2009–2026 | 209 | 36.4 | -0.077 | -16.12 | 29.38 | 12 | -0.281 | +0.125 |
| USDCHF | 2009–2026 | 210 | 32.4 | -0.128 | -26.97 | 37.88 | 7 | -0.214 | -0.043 |
| AUDUSD | 2025–2026 | 2 | 0.0 | -1.0 | -2.0 | 2.0 | 2 | -1.0 | -1.0 |
| USDCAD | 2025–2026 | 4 | 25.0 | -0.25 | -1.0 | 3.0 | 3 | -1.0 | +0.5 |
| NZDUSD | 2025–2026 | 7 | 57.1 | +0.714 | +5.0 | 1.0 | 1 | +0.0 | +1.25 |
| **ALL** | | 857 | 32.7 | **-0.13** | -111.15 | 123.4 | 12 | | |

Expectancy > 0 in BOTH halves is the sign of a rule that isn't just one lucky period.
