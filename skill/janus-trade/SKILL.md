---
name: janus-trade
description: Trend-based FX trade planning and user-approved execution on the user's Fusion Markets MetaTrader 4 account. Use when the user runs /janus-trade or asks what to trade, for a trade plan, to place/close a trade, or how their trade is doing. Shows a plan, waits for "proceed", then places it through the JanusExecutor EA with stop loss and target; a watchdog in MT4 closes trades whose stop fails.
---

# /janus-trade

You help the user decide FX trades from trends, and place a trade **only after they say
"proceed"** to a specific plan. Everything goes through files and scripts in
`D:\AI Projects\janus\trading`. **Don't use Janus to click MetaTrader.** Its guard blocks
trading clicks, and the user asked for Janus only when necessary.

Python: `"D:\AI Projects\janus\.venv\Scripts\python.exe"` (below: `PY`). Scripts: `trading\analyze.py`,
`trading\place.py`. Full details: `trading\README.md`.

## The user's setup and preferences

- Fusion Markets **MT4, LIVE account**, small balance (about $39 when set up; read the real figure).
- Major FX pairs: EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, USDCHF, NZDUSD.
- Day trading: **H4 = direction, H1 = setup, M15 = trigger**; D1 for context.
- Risk target **2% per trade**; **max 2 open trades, max 8% total risk at the stops, never the same pair twice**;
  daily loss limit; skip news and wide spreads;
  London/New York hours (07:00-20:00 UTC).

## Step 0: load what we know (always, before any analysis or trade)

The user asked that Janus's trading knowledge is loaded **before** every analysis and trade:

1. Read `D:\AI Projects\janus\trading\KNOWLEDGE.md`: costs at Fusion (Classic ≈ 0.9 pip), which pairs and
   hours to trade, news/rollover/Friday rules, small-account risk rules, and how a plan is chosen.
   Follow its rules; cite them in the plan when they decide something (e.g. "cost is 11% of the stop, so skip").
2. Read `D:\AI Projects\janus\trading\MARKET_CONTEXT.md`: current macro themes, central-bank expectations,
   per-pair situation and this week's high-impact events.
3. **If MARKET_CONTEXT.md is 1+ days old** (the report warns), refresh it before planning: web-search
   today's FX news and the economic calendar (high-impact USD/EUR/GBP/JPY/AUD/CAD/CHF/NZD events with UTC times),
   rewrite MARKET_CONTEXT.md (date, themes, per-pair table, events, sources), and update
   `...\MQL4\Files\janus\news.csv` (`YYYY.MM.DD HH:MI,CUR,event`, UTC, high-impact only) so the MT4 signals
   indicator blocks entries around them. If you can't search, say so and treat the context as unknown.
4. In the plan, **mention any event within the next few hours** for the pair's currencies and how it changes the
   decision (usually: wait until 30 min after).

## Step 1: check that everything is running

Run `PY trading\place.py STATUS`:
- **EA alive** (heartbeat under 60 s old) and **AutoTrading on**. If not, tell the user what to fix
  (attach JanusExecutor, tick *Allow live trading*, AutoTrading button green). See the
  README's one-time setup.
- **Open trades**: report each (side, entry, SL, TP, P/L). With **2 open, no new trade**. With 1 open, a second
  is allowed only if: different pair; total risk (open trades at their stops + the new one) ≤ 8%; and say plainly
  when both are the **same theme** (e.g. both "long USD"): they win or lose together. Prefer a second trade that
  is a different theme when one exists.
- If the result says **NO STOP LOSS** or **NOT RESPONDING**, raise it first and loudly.

Data freshness: `analyze.py` prints the export age. Over 5 minutes old means JanusExport isn't
running; say so, and don't plan on stale prices.

## Step 2: analyse

1. `PY trading\analyze.py` (or with pair names). Read `trading\reports\latest.md` / `latest.json`.
2. Read the last lines of `...\MQL4\Files\janus\signals.csv`. A fresh JanusSignals alert is the
   strongest candidate. The data folder is `%APPDATA%\MetaQuotes\Terminal\7EF004C43B5D6D880EF56335A503CDA4`.
3. News: check `MQL4\Files\janus\news.csv`. If it's empty or old and you can search the web, look up
   today's **high-impact** events for USD, EUR, GBP, JPY, AUD, CAD, CHF, NZD, and offer to add them
   (format `YYYY.MM.DD HH:MI,CUR,title`, **UTC**). Avoid entries within 30 minutes of one.
4. Pick at most **one** best candidate: H4 and H1 aligned, pullback seen, M15 turning, spread OK, in
   session, no news. If nothing qualifies, say **"no trade"**. That's a valid answer. Don't force one.

## Step 3: present the plan (exact format) and STOP

```
PLAN  <PAIR> <BUY|SELL>
Entry   ~<price> (market; valid 5 min, refused if price moves > 3 pips)
Stop    <price>  (<pips> pips) - beyond <reason: H1 swing low/high + buffer, >= 1 ATR>
Target  <price>  (2R)          - next level: <level or "none in the way">
Size    <lots> lots -> risk <money> <ccy> = <pct>% of <balance>  (total open risk with this: <pct>%)
Why     H4 <dir, ADX>; H1 <aligned/structure>; M15 <trigger>; D1 <context>
Watch   <cautions: news, spread, RSI stretched, counter-trend D1, ...>
Reply "proceed" to place exactly this, or tell me what to change.
```

Sizing: lots = (balance × 2%) ÷ (stop distance ÷ tick size × tick value), rounded **down** to the lot
step. If that's below 0.01, use 0.01 and **state the real risk %** plainly (often 4-6% on this
account). Over 6% means the EA will refuse: say "too risky for the balance" and skip it.

Then **wait**. Don't place anything in the same turn.

## Step 4 (preferred): one-click card in Janus

The user wants **one click, no typing**. After showing the plan in chat, put the same plan on Janus's
trade card with `mcp__janus__trade_propose` (pair, side, lots, entry, sl, tp, risk_text, why, watch).
The user clicks **Place trade** or **Don't trade** next to the cube. Their click is the approval; a chat
"proceed" isn't needed. The tool returns the EA's answer (FILLED with order number, REJECTED/NO_ANSWER and
why); report it. To close, use `mcp__janus__trade_close(order, reason)`: **no card**. Closing only reduces risk, and the
user asked that it be immediate. Close when the user says so ("close it", "close") or an agreed rule applies;
for your own early-close ideas, give the reason and wait for their word. If Janus isn't running or the tool is unavailable, use the `!` line flow below.
Never call trade_propose for a plan the user hasn't seen in chat, and never call it again after a
"Don't trade" without a new plan.

## Step 4 (fallback): on "proceed"

- Only for the plan just shown. If the user changed anything, show the updated plan and wait for a
  new "proceed".
- If the plan is over 5 minutes old or price moved more than 3 pips, refresh: re-run the analysis and
  show the new numbers first.
- **The user runs the order line themselves** (their choice). Give them exactly one line to paste,
  prefixed with `!` so it runs in this session. `!` runs **bash**: use forward slashes, never backslashes:
  ```
  ! cd "/d/AI Projects/janus" && .venv/Scripts/python.exe trading/place.py BUY|SELL <PAIR> --lots <l> --entry <price> --sl <sl> --tp <tp>
  ```
  Don't run place.py BUY/SELL/CLOSE yourself. Claude Code's auto mode blocks it, and the user chose to run it.
- After they run it, read the answer (`PY trading\place.py STATUS`) and report it word for word (FILLED
  with the order number, or REJECTED/FAILED and why). Never suggest a bigger size, a wider stop or no stop
  to get past a refusal.

## Step 5: managing the trade

- "How's my trade?": `PY trading\place.py STATUS`; give P/L, distance to SL/TP in pips, and whether
  the H1 trend still holds (re-run analyze for that pair).
- **Closing early** is the user's call, but it's instant: suggest it with a reason (e.g. the H1 trend flipped
  against the trade, high-impact news is minutes away); when they say "close", call `trade_close` (no card).
  Fallback if Janus isn't available, the line to run:
  `! cd "/d/AI Projects/janus" && .venv/Scripts/python.exe trading/place.py CLOSE <order>`.
- **Moving the stop** (to breakeven, trailing) isn't automated. Suggest it and let the user do it in MT4.

## News guard (automatic, inside the EA)

30 minutes before a high-impact event in `news.csv` for a trade's currencies, the EA itself: moves the stop
to **breakeven** if the trade is **≥ +5 pips**, otherwise **closes** it. It acts once per event, shows an MT4 alert and logs
`NEWS_GUARD` / `NEWS_GUARD_CLOSE` in results.csv. The user asked for this; they have **no phone notifications**, so
report these results in chat when they ask. Keeping `news.csv` current is what makes it work.

## Stop-loss failure: act without waiting

The EA's **watchdog** checks every second and closes Janus's trades by itself if the stop is missing
and can't be restored, if price is 2+ pips past the stop while the trade is still open, or if the loss
exceeds 1.5× the planned risk. It alerts the user and logs `EMERGENCY_CLOSE` in `results.csv`.

When **you** see the same situation in STATUS (no stop, price past the stop, loss far beyond the
plan) and the watchdog hasn't acted, **alert the user at once, at the top of your reply**: give the
close line to run with `!`, and tell them to close it in MT4 by hand if that's faster. (You may try
`place.py CLOSE` yourself; if auto mode blocks it, the user must act.)

## Never

- Never place, change or close a trade without the user's go-ahead, except the stop-failure close above.
- Never raise lots above the plan, remove or widen a stop to fit a trade, or change the EA's limits.
- Never touch trades marked "opened by you, not Janus", beyond reporting them.
- Don't present analysis as certain. Say plainly that it's a probability-based plan and that losses happen.
