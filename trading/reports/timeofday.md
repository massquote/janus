# Time-of-day test (Breedon & Ranaldo)

Leg A = sell 06→14 UTC (European hours) · Leg B = buy 14→22 UTC (US hours) · costs: live spread + 0.3 pip per trade.

| Pair | Leg | Trades | Years | Avg net pips/trade | Win % | t-stat (net) | Net pips total | Years positive |
|---|---|---|---|---|---|---|---|---|
| EURUSD | A | 2375 | 2009–2026 | +0.31 | 49.9 | +0.33 | +737 | 7/11 |
| EURUSD | B | 2371 | 2009–2026 | -1.00 | 48.6 | -1.21 | -2369 | 2/11 |
| EURUSD | A+B | 4746 | 2009–2026 | -0.34 | 49.3 | -0.55 | -1632 | 3/11 |
| GBPUSD | A | 2375 | 2009–2026 | -0.33 | 48.9 | -0.31 | -791 | 5/11 |
| GBPUSD | B | 2371 | 2009–2026 | -0.50 | 48.9 | -0.56 | -1178 | 5/11 |
| GBPUSD | A+B | 4746 | 2009–2026 | -0.41 | 48.9 | -0.60 | -1969 | 5/11 |
| USDCHF | A | 2375 | 2009–2026 | -0.88 | 47.6 | -1.05 | -2090 | 4/11 |
| USDCHF | B | 2371 | 2009–2026 | -2.86 | 46.1 | -4.38 | -6785 | 1/11 |
| USDCHF | A+B | 4746 | 2009–2026 | -1.87 | 46.9 | -3.51 | -8875 | 2/11 |
| USDJPY | A | 2375 | 2009–2026 | -1.73 | 46.4 | -1.74 | -4108 | 3/11 |
| USDJPY | B | 2371 | 2009–2026 | +0.58 | 53.1 | +0.65 | +1375 | 7/11 |
| USDJPY | A+B | 4746 | 2009–2026 | -0.58 | 49.8 | -0.86 | -2733 | 3/11 |

## EURUSD by year (net pips)

| Year | Leg A (sell Europe) | Leg B (buy US) | A+B |
|---|---|---|---|
| 2009 | +35 | -100 | -65 |
| 2010 | +559 | -793 | -234 |
| 2011 | +142 | -172 | -30 |
| 2012 | +523 | +273 | +795 |
| 2013 | +158 | +695 | +853 |
| 2021 | -8 | -488 | -496 |
| 2022 | +41 | -359 | -317 |
| 2023 | +157 | -56 | +101 |
| 2024 | -15 | -555 | -569 |
| 2025 | -823 | -171 | -994 |
| 2026 | -34 | -643 | -677 |

t-stat above about +2 means the average is unlikely to be luck. The paper (1997–2007, interbank prices)
found it for EUR but not GBP/CHF/JPY after costs; this checks whether it survived 2009–2026 at retail costs.
