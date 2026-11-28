# Market context

**Update Wed 18 Nov 2026, 14:15 UTC:** web search found only previews, not today's results. UK CPI (07:00) and euro-area final CPI (10:00) are out, but their outcomes weren't found. The dollar still holds the upper hand on a hawkish Fed (BBH). **FOMC minutes are due at 19:00 UTC today**, so no new entries after 18:30 UTC. Live charts: EURUSD ~1.0989 (H4 RSI 29, stretched at the lows); AUDUSD ~0.6743; NZDUSD ~0.5498; USDCAD ~1.4294.
Sources: https://www.corpay.com/resources/market-analysis/uk-weekly-fx-market-update-16-november-2026 ; https://www.bbh.com/us/en/insights/blog/mind-on-the-markets/Drivers-for-the-Week-of-November-16-2026.html ; https://cambridgecurrencies.com/weekly-currency-forecast-16-november-2026/

**As of: Tue 17 Nov 2026, about 10:00 UTC.** Refresh when older than 1 trading day (the /janus-trade skill does
this with a web search). Context explains *why* the trends exist and *what could flip them*; it doesn't replace
the chart rules.

## Big picture: strong US dollar, Fed expected to hike in December

- The **US Dollar Index is at a 19-month high (~103.5–103.7)** on hotter-than-expected US inflation and hawkish Fed
  talk [1][2][3].
- Markets price a **25 bp Fed hike at the 8–9 Dec meeting** as near-certain (sources: ~94% to 100%); the current range is
  3.75–4.00%, and some banks expect another hike in March [2][4].
- **What could flip it:** soft US data (retail sales today, payrolls on 4 Dec) or a less hawkish Fed path would weaken the
  dollar; strong data reinforces it [2].
- Monday saw risk-off (sharp Nasdaq sell-off), which also supported the dollar. **Nvidia earnings tonight (after the
  US close)** can swing risk mood and so JPY/AUD/NZD [5].

## Per pair

| Pair | Situation (17 Nov) | Bias from context | Watch |
|---|---|---|---|
| EURUSD | Broke **below 1.1000** Monday, first time in 19 months [5][6] | Down with the USD | Shorts after a pullback, not at the low; 1.1000 is a magnet / round number |
| GBPUSD | ~1.3200; edged up on good UK jobs (unemployment 4.6%) [5] | Mixed: USD strength vs firm UK data | **UK CPI Wed 07:00 UTC**, UK retail sales Fri 07:00 |
| USDJPY | Fell 3 days from above **160.00** to ~159; **intervention risk** and hawkish BoJ bets [6][7] | **Avoid longs near 160** (Japan intervention can move it 2–4 yen in minutes) | Officials' comments; any spike toward 160 |
| AUDUSD | ~0.6730, fresh 2026 low; weakest major this month; RBA minutes not hawkish [5][8] | Down | **AU jobs Thu 00:30 UTC**; analysts eye 0.6660 [8] |
| USDCAD | ~1.4300; Canada CPI 3.1% vs 3.2% expected (soft) [5] | Up (USD strength + soft CAD inflation) | Oil prices (falling oil weakens CAD) |
| USDCHF | USD +1.8% vs CHF this month [5] | Up | Mirrors EURUSD: don't double up |
| NZDUSD | ~0.5500; inflation expectations 2.36%, little reaction [5] | Down with the USD | Thin liquidity; NZ retail sales Sun 22 Nov |

## This week's high-impact events (UTC)

| When | Ccy | Event | Note |
|---|---|---|---|
| Tue 17 Nov 10:00 | EUR | ZEW sentiment | medium |
| **Tue 17 Nov 13:30** | **USD** | **US retail sales (Oct)** | consensus +0.2% to +0.6% m/m after +0.8%; strong print = firmer USD [9] |
| **Wed 18 Nov 07:00** | **GBP** | **UK CPI** | big GBP mover |
| **Wed 18 Nov 19:00** | **USD** | **FOMC minutes** | "key event of the week" [9][10] |
| Thu 19 Nov 00:30 | AUD | Employment | AUD mover |
| Fri 20 Nov 07:00 | GBP | UK retail sales | |
| **Fri 4 Dec 13:30** | **USD** | **Nonfarm payrolls** | last jobs report before the Fed [2] |
| **Wed 9 Dec 19:00** | **USD** | **FOMC decision** | hike priced in; the surprise is in guidance |

These are in `MQL4\Files\janus\news.csv`, so JanusSignals blocks entries 30 minutes either side.

## How this changes trading this week

1. The **USD-strength theme** is backed by fundamentals (Fed hike), so trend-following **with** the dollar has the wind
   behind it, but EURUSD and AUDUSD are stretched at multi-month lows: **wait for pullbacks**, don't sell the lows.
2. **No new trades 30 minutes either side of the events above**; and avoid holding a fresh day trade into **FOMC minutes
   (Wed 19:00 UTC)**, which is outside our session anyway.
3. **USDJPY:** don't buy near 160 (intervention). It's out of trend on H4 anyway.
4. One USD theme means **one trade**: pick the cleanest pair (lowest cost/stop, best pullback), not several.

## Sources

1. https://www.globalbankingandfinance.com/us-dollar-hits-19-month-peak-fed-hike-bets-aussie-dips/
2. https://www.fxstreet.com/analysis/us-dollar-weekly-forecast-inflation-wont-blink-the-fed-wont-back-down-202611131834
3. https://www.vtmarkets.com/en-eu/analysis/us-dollar-index-hits-18-month-high-as-fed-rate-hike-bets-rise/
4. https://www.fxempire.com/forecasts/article/us-interest-rate-forecast-oil-rally-fuels-december-fed-hike-risks-1640192
5. https://www.fxstreet.com/news/forex-today-us-dollar-corrects-lower-ahead-of-mid-tier-data-releases-202611170718
6. https://www.fxstreet.com/news/forex-today-markets-turn-cautious-to-start-week-us-dollar-holds-firm-202611160721
7. https://fxstreet.com/news/japanese-yen-remains-on-front-foot-vs-retreating-usd-amid-intervention-risks-202611170754
8. https://fxstreet.com/news/aud-usd-price-forecast-more-downside-likely-towards-06660-202611170645
9. https://babypips.com/news/daily-financial-forex-market-recap-2026-11-16
10. https://www.litefinance.org/blog/analysts-opinions/weekly-economic-calendar-for-16112026-22112026/
11. https://ic.com/blog/the-week-ahead-week-commencing-16-november-2026-ic
