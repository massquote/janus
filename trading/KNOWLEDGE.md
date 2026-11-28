# Forex knowledge base for /janus-trade

Researched 17 Nov 2026. Read this before every plan. Each claim has a source at the bottom; where
sources disagreed, the more conservative reading is used.

## 1. The honest baseline

- **Most retail FX/CFD accounts lose money.** Mandatory broker disclosures average about **71%** losing
  accounts (49 regulated brokers, range 51–82%) [3]; OANDA UK reported 76.6% in Sept 2025 [4].
- **Most day traders lose, and costs are a big reason why.** In complete Taiwan exchange records, the large
  majority of day traders lost money; only a small group showed persistent skill [5]. Active trading
  cost individual investors about 3.8 percentage points a year after transaction costs [6].
- **What has real evidence: trend following.** "Time-series momentum" (assets that rose over the past
  months tend to keep rising, and vice versa) was significant in all 58 liquid futures studied, including
  currencies, for about 12 months before partly reversing [7]. A century of data shows trend following
  with positive returns and low correlation to other assets [8].
  **Caveat:** that evidence is for *multi-week to multi-month* trends with diversified portfolios, not
  intraday entries. Our system uses it as a **direction filter** (trade with the D1/H4 trend). The
  H1/M15 entry timing is a practical refinement, not something proven to add edge.

**So the realistic edge is: trade with the higher-timeframe trend, keep costs small relative to the
stop, risk little per trade, and skip marginal setups.** Saying "no trade" is often the best decision.

## 2. Costs: what you actually pay at Fusion Markets

| Account | How you pay | Approx. total cost EURUSD |
|---|---|---|
| **Classic** (no commission) | spread ≈ Zero spread + **0.9 pips** [1][2] | ~0.9–1.0 pip |
| **Zero** | raw spread from 0.0 + **$4.50 per lot round turn** ($0.045 per 0.01 lot) [1] | ~0.5 pip |

Your live spreads are 0.9 pips on every major, which matches the **Classic** account.
Estimated Classic averages: EURUSD ≈ 0.93, AUDUSD ≈ 1.00, USDJPY ≈ 1.04, GBPUSD ≈ 1.04 pips [2]. The
analyzer always uses the **live** spread from MT4.

**Why this matters for you:** with a 12-pip stop, a 0.9-pip cost is **7.5% of your risk on every trade**
before price moves. A **Zero** account would roughly halve that (~0.5 pip). Switching is worth asking Fusion
about: same platform, and a different account type.

**Rule:** skip a setup if round-trip cost is over **10% of the stop distance**, or over **15% of the H1 ATR**.

## 3. Which pairs to trade

Liquidity (BIS Triennial Survey, April 2025): **EUR/USD 21.2%** of global turnover (most traded), **USD/JPY
14.3%**, GBP/USD ≈ 7.6%; global FX reached $9.6 trillion a day [9][10]. More liquidity means tighter spreads and
cleaner trends.

| Pair | Character | Best hours (UTC) | Notes |
|---|---|---|---|
| **EURUSD** | Deepest, cheapest, smoothest | 07–16 | Default first choice |
| **USDJPY** | Very liquid; moves on US yields and BoJ | 00–03, 12–16 | Intervention risk near big levels |
| **GBPUSD** | Larger moves, more whipsaw | 07–16 | Wider stops needed; same cost, so better cost/stop ratio |
| **AUDUSD** | Commodity and China sensitive; often trends | 00–06, 12–16 | Lower ATR, so cost matters more |
| **USDCAD** | Oil sensitive | 12–17 | Canadian data at 13:30 UTC |
| **USDCHF** | Safe-haven; often mirrors EURUSD | 07–16 | Avoid doubling an EURUSD idea |
| **NZDUSD** | Thinnest major, smallest ATR | 21–06, 12–16 | Cost/stop ratio often poor |

**Don't stack the same bet:** EURUSD short + USDCHF long + GBPUSD short are all "long USD". With up to 2 open
trades, a second USD-theme trade doubles the same bet; the 8% total-risk cap limits the damage, and the plan must say so.

## 4. When to trade (and when not to)

- **Best:** the **London–New York overlap, about 12:00–16:00 UTC**. Activity and volatility are highest when
  sessions overlap [11][12]. London morning (07:00–11:00 UTC) is second best.
- **Avoid opening near the NY close / rollover (about 21:00–23:00 UTC; 5 p.m. New York):** spreads are widest and
  volume lowest of the day [11]. CME calls the hour after the NY close often the least liquid hour and advises
  not leaving tight stops into it [13].
- **Avoid high-impact news** (NFP, CPI, central-bank decisions, GDP): liquidity providers pull quotes, spreads
  widen several-fold, stops can trigger on the spread alone, and fills slip [14]. Rule: **no entry within 30
  minutes before or after** a high-impact release for either currency, and consider closing or tightening before it.
- **Fridays after about 18:00 UTC:** don't open new day trades (weekend gap risk; nobody can manage it).
- **Asian session (00:00–06:00 UTC)** for EUR/GBP pairs: often ranging, false breakouts.

## 5. Risk rules (small account edition)

- Target **2%** per trade. At about $39 the **minimum 0.01 lot** usually risks **2–5%**. Always state the real figure.
  The EA refuses anything over 6%.
- **Prefer setups where 0.01 lot ≈ 2–3%**: tighter (but sensible, ≥ 1 ATR) stops on lower-volatility pairs.
- **Daily stop:** after −6% on the day, no more trades (the signals indicator enforces this).
- **Two trades at a time (the user's choice, 17 Nov 2026):** max 2 open, **total risk ≤ 8%** at the stops, never the
  same pair twice (the EA enforces all three). Two USD-theme trades (e.g. GBPUSD short + AUDUSD short) are one bet
  doubled: they move together, so always say so and prefer a second trade with a different driver.
- **Losing streaks are normal:** at a 40% win rate, 5 losses in a row happen regularly. At 4% risk that's about −18%.
  Size so you survive streaks; that's the whole game for a small account.
- **Reward:risk ≥ 2:1** (our target is 2R). With 2R you break even at a 33% win rate before costs.
- Never move the stop further away. Moving it to breakeven after +1R is reasonable (manual, by the user).

## 5b. What OUR OWN TESTS on MT4 history found (17 Nov 2026), read this before trusting any rule

Scripts: `backtest.py`, `backtest_swing.py`, `lab.py`, `timeofday.py`; reports in `trading/reports/`.

| Test | Data | Result per trade (after costs) |
|---|---|---|
| Our day-trade rules (H4 trend + H1 pullback + 2R) | H1, 4 months, 88 trades | **−0.15R**, win 32% |
| Trade with the H4 trend from any hour | 4,629 hours | −0.03R (no edge) |
| Swing pullback + 2R | H4, 2009–2026, 857 trades | **−0.13R**, negative in both halves |
| Donchian 20/10, Donchian 55/20, TSMOM 12-week, EMA cross + trailing, RSI(2) | H4, up to 17 years | between **−0.06R and +0.01R** |
| Same, at Zero-account cost (0.6 pip) | | best +0.02R |
| Same, at ZERO cost | | best +0.03R |
| EURUSD time-of-day (Breedon & Ranaldo) | H4, 2009–2026 | sell-Europe leg +0.3 pip (t = 0.3, i.e. luck); buy-US leg −1.0 pip; gone since 2021 |

| News filter (no entries 24h before 1,642 high-impact events, 2009–2026) on all strategies | | changes results by only ±0.01R |
| **FOMC day, short USD** (Mueller, Tahbaz-Salehi & Vedolin, JF 2017), 4-pair basket, first-to-last H4 bar of the Fed day | 104 Fed days | **+12.4 pips/day, win 62%, t = +2.05**; other days −2.1 pips. **After the paper (2014–2026): +12.2 pips, win 61%, t = +1.72 (74 days)**. **But 2025: −29.1, 2026: −45.9 pips/day (3 wins in the last 15)** |

**Replay simulator (`sim.py`, `reports/sim_EURUSD.md`, 17 Nov 2026):** EURUSD 30-minute candles, Mar 2024 → Nov 2026,
candle-by-candle replay with stop/target, 1,512 rule combinations (pullback, RSI pullback, breakouts, RSI(2), Bollinger
fade, EMA cross, London breakout × stops × targets × session/news filters). Tuned on Apr 2024–Jun 2025, checked on
Jul 2025–Nov 2026:
- The best Train rules (+0.2 to +0.3R) all **failed on Test**; the Top 15 averaged **−0.067R** on Test (overfitting).
- Only 31 of 1,388 were positive in both halves (~2%, about what luck gives).
- **Our current pullback idea: −0.093R on Test.**
- Closest to useful: **break of the last 24 hours' high/low, 07–19 UTC, no entries ±1h of USD/EUR news, stop 2.5×ATR(M30),
  target 1.5R, max 24h**: Train +0.23R (t 2.13), Test +0.04R (t 0.36), so about breakeven. Paper-trade it before any live use.
- **Candlestick patterns + the formula** (`sim.py EURUSD patterns`, `reports/sim_EURUSD_patterns.md`):
  - Tested engulfing, pin bar, inside-bar break and double bottom/top (24h-low retest).
  - Contexts: none, H4 trend, trend+pullback to EMA, at the 24h support/resistance level, trend+level, level+RSI, trend+RSI.
  - 2,520 combinations; **only 4 of 1,706 were positive in both halves**. The Top 15 on Train averaged **−0.116R on Test**.
  - Patterns plus trend/level looked good on Train (engulfing + trend + RSI +0.19R) and lost on Test (−0.17R).
  - The best both-halves result was a plain pin bar, wide stop, 3R: +0.07R / +0.03R, which is about breakeven.
  - **Patterns don't add an edge here.**

**Hour / weekday patterns (`seasonality.py`, `reports/seasonality*.md`, 17 Nov 2026):**
- Measured open→close, almost every pair seemed to rise on Mondays and at 21–23 UTC. That's an **artifact**: candles opening
  at rollover start from a spread-widened bid. Use `seasonality.py c2c` (close→close); most of those effects vanish.
- What survived and stays tradable after costs: **USDJPY BUY on Monday**, entering at the 04:00 server candle (after the
  rollover spread normalizes) and closing at the day's close.
  - 2017–2026: **+8.4 pips net/Monday, win 60%, t +3.4**; with a 0.35–1× daily-ATR stop, +5.8 to +6.9 pips (t ≈ +2.7).
  - It beat the other weekdays **in all 10 years** (excess +1.3 to +30.6 pips).
  - Caveats: it was found by scanning ~200 cells, so it needs a forward test. 0.01 lot ≈ $0.06/pip. A 0.35× ATR stop
    (~35 pips ≈ $2.2) is ~6% of a $38 account. BoJ intervention risk near 160.
  - Paper-trade it with `paper.py open USDJPY BUY ... --close-at "<Mon> 23:30"`.
- Small and marginal: EURUSD SELL 01–02 UTC on Fridays (+1.3 pips, t 2.2, n 137). The rest, including the 15:00 UTC EURUSD dip and
  the European-hours EUR weakness, ≈ 0 after costs.

**Born2Win Philippines (born2win.ph, Coach Ferdie Pabalan), searched 17 Nov 2026:** a paid forex course (free 3-hour
webinar, 68-hour program). Its rules aren't public: press pieces are sponsored, a beginner strategy called "Money Machine" is
named but not described, and the 90–95% accuracy claims are unverified testimonials. To test it we need the user's own notes or
screenshots of the actual entry/exit rules.

**FOMC short-USD: worked 2010–2024, has FAILED since 2025. Do not trade it.** Follow-up tests (`fomc_test2.py`,
`reports/fomc2.md`, 17 Nov 2026):
- **Stops don't hurt it:** with a stop at 0.75× daily ATR it averaged +12.0 pips (t +2.20); 1× ATR +12.4 (t +2.14).
- **Priced-in hikes were its best days:** 17 hike days +43.7 pips, win 82% (t +3.21); the 2022–23 hiking cycle +48.0.
  Holds +13.7; scheduled cuts −11.6 (9 days).
- **But it reversed:** 2025 −29.1 pips/day (1 win in 8), 2026 −45.9 (2 wins in 7). Over the last 15 Fed days the
  dollar *strengthened* on 12. A documented effect that has gone the other way for two years is not something to bet on
  live; re-check after each meeting (`fomc_test2.py` prints the by-year table) and only reconsider if it recovers.
Script: `fomc_test.py` and `fomc_test2.py`; the calendar is in `data/events_history.csv`.

**Conclusion:** none of these chart rules has a usable edge on the 7 USD majors; even with zero costs the best is about
+0.03R per trade. This matches the research (classic technical rules in major FX lost their edge after costs
since the 1990s: Neely et al. 2009; Hsu et al. 2016; Hutchinson et al. 2022). **Any plan built on these rules is
a coin-flip minus costs.** Say so plainly when proposing trades, prefer **no trade or a demo account** until a rule
shows positive expectancy **out of sample** in the lab, and test every new idea in `lab.py` before live use.

## 6. How a plan is chosen (what the analyzer and skill do)

1. **Trend filter:** D1 and H4 agree on direction, H4 ADX ≥ 20 (time-series-momentum logic, section 1).
2. **Setup:** H1 aligned, pullback toward H1 EMA20/50, and not chasing (H4 RSI not extreme: < 30 for shorts or > 70 for longs means wait).
3. **Trigger:** M15 turns back in the trend direction.
4. **Costs:** cost ≤ 10% of the stop and ≤ 15% of the H1 ATR (section 2).
5. **Time:** in session, ideally the overlap; not near rollover, news, or late Friday (section 4).
6. **Risk:** 0.01-lot risk ≤ 6%, preferably ≤ 3% (section 5).
7. **Rank** what's left by trend strength, cost ratio and session fit. Propose **at most one**; otherwise say "no trade".

## Sources

1. Fusion Markets, Zero account: https://fusionmarkets.com/en/Trading/Zero-Trading-Account
2. Fusion Markets Classic pricing (Zero spread + 0.9) and estimated averages: https://fusionmarkets.com/Trading/Classic-Trading-Account ; https://brokerlistings.com/reviews/fusion-markets/spreads ; https://fusionmarkets.freshdesk.com/support/solutions/articles/51000381625-forex
3. BrokerRank, retail loss rates across 49 brokers: https://brokerrank.net/research/retail-loss-rates
4. OANDA UK risk disclosure: https://legal.oanda.com/oel/risk_disclosure_agreement_uk/en ; FCA COBS 22.5: https://handbook.fca.org.uk/handbook/cobs22/cobs22s5
5. Barber, Lee, Liu, Odean, day trading skill (Taiwan): https://faculty.haas.berkeley.edu/odean/papers/day%20traders/Day%20Trading%20Skill%20110523.pdf ; https://econpapers.repec.org/RePEc:eee:finmar:v:18:y:2014:i:c:p:1-24
6. Same group, learning and trading costs: https://faculty.haas.berkeley.edu/odean/papers/day%20traders/day%20trading%20and%20learning%20110217.pdf
7. Moskowitz, Ooi, Pedersen (2012), Time Series Momentum: https://papers.ssrn.com/abstract=2089463 ; https://econpapers.repec.org/RePEc:eee:jfinec:v:104:y:2012:i:2:p:228-250
8. Hurst, Ooi, Pedersen, A Century of Evidence on Trend Following: https://oxfordstrat.com/coasdfASD32/uploads/2016/03/A-Century-of-Evidence-on-Trend-Following-Investing.pdf
9. BIS Triennial Survey 2025 press release: https://www.bis.org/press/p250930.htm ; FX annex: https://www.bis.org/statistics/rpfx25_fx_annex.pdf
10. BOFIT Weekly Review 40/2025: https://www.bofit.fi/en/monitoring/weekly/2025/vw202540_1/
11. Krohn, Mueller, Whelan, FX fixings and returns around the clock: https://benny.aeaweb.org/conference/2020/preliminary/paper/2dedYfDH
12. NBER w12413, intraday FX activity and volatility: https://www.nber.org/papers/w12413.pdf
13. CME Group, When FX futures pause (2026): https://www.cmegroup.com/articles/2026/when-fx-futures-pause.hideRightRail.hideHeader.hideSubnav.hideFooter.hideAddThisExt.html
14. Spread widening around news and rollover: https://www.fxstreet.com/education/the-traders-paradox-why-you-avoid-rollover-but-get-burned-by-news-202512041225 ; https://blackbull.com/en/education-hub/understanding-roll-over-and-widening-spreads-2
