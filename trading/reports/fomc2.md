# FOMC-day short USD: follow-up tests

Basket = EURUSD + GBPUSD long, USDJPY + USDCHF short, equal weight, pips per pair per Fed day after costs (live spread + 0.3 pip; stops add 0.5 pip slippage). Stops are judged pessimistically on H4 bars.

## Test 1: with a stop loss

| Stop | Days | Avg net pips | Win % | t-stat | 2014–2026 days | Avg | Win % | t |
|---|---|---|---|---|---|---|---|---|
| none (original) | 104 | +12.4 | 62 | +2.05 |  74 | +12.2 | 61 | +1.72 |
| 1.0 x daily ATR (59 pair-trades stopped) | 104 | +12.4 | 60 | +2.14 |  74 | +13.4 | 59 | +2.05 |
| 0.75 x daily ATR (114 pair-trades stopped) | 104 | +12.0 | 54 | +2.20 |  74 | +13.5 | 54 | +2.17 |
| 0.5 x daily ATR (185 pair-trades stopped) | 104 | +10.8 | 50 | +2.20 |  74 | +10.8 | 50 | +1.94 |
| 0.35 x daily ATR (238 pair-trades stopped) | 104 | +9.6 | 48 | +2.16 |  74 | +11.1 | 47 | +2.23 |

## Test 2: by what the Fed did (no stop)

| Decision | Days | Avg net pips | Win % | t-stat |
|---|---|---|---|---|
| hold | 71 | +13.7 | 62 | +2.00 |
| hike | 17 | +43.7 | 82 | +3.21 |
| cut | 9 | -11.6 | 44 | -0.47 |
| any change (priced-in) | 26 | +24.6 | 69 | +1.87 |
| 2026 (outcome not listed) | 7 | -45.9 | 29 | -2.04 |
| 2022–23 hiking cycle (all meetings) | 12 | +48.0 | 83 | +2.87 |

## By year (no stop)

| Year | Days | Avg net pips | Win % | t-stat |
|---|---|---|---|---|
| 2010 | 8 | +29.5 | 50 | +1.68 |
| 2011 | 8 | +1.4 | 62 | +0.05 |
| 2012 | 8 | +2.3 | 62 | +0.16 |
| 2013 | 6 | +21.4 | 83 | +0.59 |
| 2017 | 5 | +18.4 | 80 | +0.62 |
| 2018 | 8 | +4.5 | 50 | +0.28 |
| 2019 | 8 | +20.6 | 62 | +1.11 |
| 2020 | 7 | +33.5 | 71 | +2.28 |
| 2021 | 7 | +8.2 | 71 | +0.52 |
| 2022 | 8 | +21.0 | 62 | +0.80 |
| 2023 | 8 | +54.1 | 88 | +3.16 |
| 2024 | 8 | +33.5 | 88 | +1.25 |
| 2025 | 8 | -29.1 | 12 | -1.42 |
| 2026 | 7 | -45.9 | 29 | -2.04 |

2025–2026 days: 29 Jan 2025 -0, 19 Mar 2025 -0, 07 May 2025 -76, 18 Jun 2025 -6, 30 Jul 2025 -115, 17 Sep 2025 -41, 29 Oct 2025 -67, 10 Dec 2025 +71, 28 Jan 2026 -77, 18 Mar 2026 -90, 29 Apr 2026 -49, 17 Jun 2026 -86, 29 Jul 2026 +58, 16 Sep 2026 -92, 28 Oct 2026 +15

Note: every hike and scheduled cut since 2015 was signalled in advance, so 'hike' days are the closest historical match to a fully priced-in hike. Samples are small; treat the split as a direction check, not proof.
