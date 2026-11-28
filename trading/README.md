# Trading assistant (Fusion Markets MT4)

Claude reads the market, shows you a trade plan, and places it **only after you say "proceed"**.
Janus's mouse/keyboard control is not used for trading. Everything goes through files that
three small MT4 programs read and write.

| Program | Kind | Job | Can it trade? |
|---|---|---|---|
| `JanusExport` | indicator | every 60 s writes candles (M15/H1/H4/D1, 7 majors), symbol sizing data and your balance to `MQL4\Files\janus\` | No (indicators can't) |
| `JanusSignals` | indicator | watches the trend rules, shows a status panel, alerts (popup, sound, phone push) when a setup appears | No |
| `JanusExecutor` | Expert Advisor | places one order per approved ticket, with hard limits | Yes, only from a ticket |

## One-time setup in MT4 (by hand, about a minute)

1. In **Navigator**, right-click → **Refresh** (so MT4 sees the new programs).
2. Drag **Indicators → JanusExport** onto any chart → OK.
3. Drag **Indicators → JanusSignals** onto the same chart → OK.
4. Drag **Expert Advisors → JanusExecutor** onto the same chart. On the *Common* tab tick
   **Allow live trading** → OK. Then make sure the toolbar **AutoTrading** button is on (green). The chart's
   top-right corner shows a smiley face when the EA is active.
   Turn AutoTrading off at any time to stop all order placement.
5. Recommended: Tools → Options → Trade → untick **One Click Trading** (your charts show a
   one-click panel set to 1.00 lot, which is dangerous on a small account).

## How a trade happens

1. You ask, for example, "what's good to trade now?". Claude runs `analyze.py`, reads the signals
   panel/log and the account, and shows a **plan**: pair, BUY/SELL, entry, stop loss, take profit,
   lots, risk in % and money, and why (H4/H1/M15 reasons, levels, cautions).
2. You answer **proceed**, change something, or say no.
3. Claude gives you **one line to run** (starting with `!`). You run it; `place.py` writes a one-time ticket,
   and the EA checks the limits and places the order with its stop and target, or refuses and says why.
   Claude then reads and reports the result. (You chose to run order lines yourself; Claude Code's auto
   mode blocks Claude from running them anyway.)
4. Closing early: Claude gives you the `place.py CLOSE <order>` line, and again you run it.

## Hard limits in the EA (inputs; change them only in MT4)

Max **0.02 lots** · stop loss and take profit **required** · max **6% risk** at the stop ·
max **1 open trade** · ticket valid **5 minutes** · refused if price moved more than **3 pips** from the plan ·
only the 7 majors · closes only orders it opened itself. Optional: `ConfirmInMT4 = true` adds a Yes/No
box in MT4 before every order.

## News guard

30 minutes before a high-impact event (from `news.csv`) for a trade's currencies, the EA moves the stop to
breakeven if the trade is at least +5 pips up, otherwise closes it. MT4 shows an alert; results.csv logs it.

## Watchdog (when the stop loss isn't working)

The EA checks Janus's trades every second and **closes one at once**, with an alert and a phone push,
if: it has no stop loss and the planned one can't be restored; price is 2+ pips past the stop while
the trade is still open; or the loss is over 1.5× the planned risk (gap or slippage). These closes
need no approval; that's what you asked for. They're logged as `EMERGENCY_CLOSE`.
Trades you opened yourself are reported but never touched.

## Checking on things

`place.py STATUS` reads the EA's heartbeat (written every 10 s): EA alive, AutoTrading on/off,
balance, equity, every open trade with SL/TP/P&L, and the last EA results.

## Skill

In Claude Code, **`/janus-trade`** runs the whole flow: status check → analysis → plan → wait for
"proceed" → place → manage. Source: `skill\janus-trade\SKILL.md` (installed by `install_claude.py`).

## Knowledge and context (loaded before every plan)

- `KNOWLEDGE.md`: researched evidence, Fusion costs, pair/session choice, news and rollover rules, risk rules, how a plan is chosen (with sources).
- `MARKET_CONTEXT.md`: current macro themes, central banks, per-pair situation, this week's events (refreshed when 1+ days old).
- `news.csv` (in MT4's files): high-impact events in UTC; the signals indicator and the analyzer use it.

## Files

`MQL4\Files\janus\`: `*_M15.csv` etc. (candles), `symbols.csv`, `account.csv` (export) ·
`signals.csv` (signal log) · `news.csv` (high-impact events, `YYYY.MM.DD HH:MI,CUR,title` in UTC, which Claude can
fill from an economic calendar) · `orders\ticket.csv` → `orders\results.csv`.

Source: `trading\mql4\*.mq4`. Reports: `trading\reports\latest.md`.

## For an AI reading this

- Show the plan and wait. Write a ticket only after an explicit **proceed** for that exact plan.
- Never raise size, remove the stop, or work around the EA limits. If the EA refuses, report why.
- At about a $39 balance the minimum lot often risks more than 2%. Say so in the plan.
- Analysis is decision support, not a prediction. Mention news and spread cautions.
- Don't use Janus to click MT4. Use these files. Janus's guard blocks trading clicks anyway.
