# Replay simulator: EURUSD 30-minute candles patterns

32772 candles, 29 Mar 2024 → 17 Nov 2026 (server time). Costs 1.1 pips/trade. Train < Jul 2025 ≤ Test. 2520 combinations tested, 1706 with enough trades.

- Positive on Train: **168** of 1706
- Positive on BOTH Train and Test: **4** of 1706

## Best per signal family (chosen on Train), and what happened on Test

| Rule | Train trades | avg R | win | t | pips | Test trades | avg R | win | t | pips |
|---|---|---|---|---|---|---|---|---|---|---|
| pattern: engulfing {'pat': 'engulfing', 'ctx': 'trend+RSI'} · stop 1.5×ATR, target 3.0R, max 24h · session | 66 | +0.193 | 36% | +0.91 | +174 | 86 | -0.169 | 26% | -1.02 | -328 |
| pattern: any reversal {'pat': 'any reversal', 'ctx': 'trend+level'} · stop 1.5×ATR, target 2.0R, max 24h · any hour | 97 | +0.164 | 41% | +1.10 | +373 | 142 | -0.245 | 28% | -2.28 | -488 |
| pattern: pin bar {'pat': 'pin bar', 'ctx': 'trend+level'} · stop 1.5×ATR, target 2.0R, max 24h · any hour | 63 | +0.145 | 40% | +0.75 | +209 | 92 | -0.206 | 29% | -1.49 | -180 |
| pattern: double bottom/top {'pat': 'double bottom/top', 'ctx': 'level+RSI'} · stop 2.5×ATR, target 3.0R, max 8h · any hour | 109 | +0.121 | 55% | +1.16 | +341 | 149 | -0.057 | 44% | -0.70 | -238 |
| pattern: inside-bar break {'pat': 'inside-bar break', 'ctx': 'trend'} · stop 2.5×ATR, target 3.0R, max 24h · any hour | 132 | +0.106 | 40% | +0.84 | +234 | 172 | -0.044 | 38% | -0.41 | -138 |

## Top 15 on Train overall → Test

| Rule | Train trades | avg R | win | t | pips | Test trades | avg R | win | t | pips |
|---|---|---|---|---|---|---|---|---|---|---|
| pattern: engulfing {'pat': 'engulfing', 'ctx': 'trend+RSI'} · stop 1.5×ATR, target 3.0R, max 24h · session | 66 | +0.193 | 36% | +0.91 | +174 | 86 | -0.169 | 26% | -1.02 | -328 |
| pattern: engulfing {'pat': 'engulfing', 'ctx': 'trend+RSI'} · stop 1.5×ATR, target 3.0R, max 24h · session + news filter | 65 | +0.176 | 35% | +0.82 | +148 | 83 | -0.136 | 27% | -0.79 | -291 |
| pattern: engulfing {'pat': 'engulfing', 'ctx': 'trend+RSI'} · stop 1.5×ATR, target 3.0R, max 24h · any hour | 93 | +0.176 | 37% | +0.98 | +302 | 134 | -0.056 | 29% | -0.40 | -292 |
| pattern: any reversal {'pat': 'any reversal', 'ctx': 'trend+level'} · stop 1.5×ATR, target 2.0R, max 24h · any hour | 97 | +0.164 | 41% | +1.10 | +373 | 142 | -0.245 | 28% | -2.28 | -488 |
| pattern: engulfing {'pat': 'engulfing', 'ctx': 'trend+RSI'} · stop 1.5×ATR, target 2.0R, max 24h · any hour | 93 | +0.159 | 43% | +1.08 | +273 | 134 | -0.052 | 35% | -0.44 | -265 |
| pattern: any reversal {'pat': 'any reversal', 'ctx': 'trend+level'} · stop 1.5×ATR, target 3.0R, max 24h · any hour | 97 | +0.157 | 35% | +0.90 | +358 | 141 | -0.209 | 26% | -1.68 | -475 |
| pattern: pin bar {'pat': 'pin bar', 'ctx': 'trend+level'} · stop 1.5×ATR, target 2.0R, max 24h · any hour | 63 | +0.145 | 40% | +0.75 | +209 | 92 | -0.206 | 29% | -1.49 | -180 |
| pattern: engulfing {'pat': 'engulfing', 'ctx': 'trend+RSI'} · stop 1.5×ATR, target 1.5R, max 24h · any hour | 93 | +0.144 | 49% | +1.15 | +213 | 137 | -0.036 | 42% | -0.35 | -210 |
| pattern: engulfing {'pat': 'engulfing', 'ctx': 'trend+RSI'} · stop 1.5×ATR, target 1.5R, max 8h · any hour | 95 | +0.135 | 52% | +1.18 | +177 | 137 | -0.036 | 44% | -0.38 | -173 |
| pattern: engulfing {'pat': 'engulfing', 'ctx': 'trend+RSI'} · stop 2.5×ATR, target 3.0R, max 24h · any hour | 82 | +0.128 | 41% | +0.82 | +310 | 122 | -0.130 | 34% | -1.16 | -576 |
| pattern: double bottom/top {'pat': 'double bottom/top', 'ctx': 'level+RSI'} · stop 2.5×ATR, target 3.0R, max 8h · any hour | 109 | +0.121 | 55% | +1.16 | +341 | 149 | -0.057 | 44% | -0.70 | -238 |
| pattern: engulfing {'pat': 'engulfing', 'ctx': 'trend+RSI'} · stop 2.5×ATR, target 3.0R, max 24h · session | 61 | +0.121 | 41% | +0.69 | +259 | 80 | -0.130 | 31% | -0.90 | -441 |
| pattern: double bottom/top {'pat': 'double bottom/top', 'ctx': 'level+RSI'} · stop 1.5×ATR, target 2.0R, max 24h · session + news filter | 60 | +0.120 | 42% | +0.65 | +131 | 85 | -0.120 | 34% | -0.81 | -214 |
| pattern: double bottom/top {'pat': 'double bottom/top', 'ctx': 'level+RSI'} · stop 2.5×ATR, target 1.5R, max 8h · any hour | 111 | +0.116 | 59% | +1.31 | +308 | 151 | -0.063 | 44% | -0.83 | -237 |
| pattern: engulfing {'pat': 'engulfing', 'ctx': 'trend+RSI'} · stop 2.5×ATR, target 3.0R, max 24h · session + news filter | 60 | +0.110 | 40% | +0.62 | +233 | 77 | -0.094 | 32% | -0.63 | -381 |

Average Test result of the Top 15 Train rules: **-0.116R** per trade.

## Most robust (positive in both, ranked by the weaker t-stat)

| Rule | Train trades | avg R | win | t | pips | Test trades | avg R | win | t | pips |
|---|---|---|---|---|---|---|---|---|---|---|
| pattern: pin bar {'pat': 'pin bar', 'ctx': 'none'} · stop 2.5×ATR, target 3.0R, max 24h · any hour | 367 | +0.070 | 43% | +0.98 | +271 | 487 | +0.027 | 38% | +0.42 | +222 |
| pattern: double bottom/top {'pat': 'double bottom/top', 'ctx': 'level+RSI'} · stop 2.5×ATR, target 2.0R, max 24h · session + news filter | 60 | +0.078 | 40% | +0.46 | +200 | 81 | +0.052 | 44% | +0.37 | -21 |
| pattern: double bottom/top {'pat': 'double bottom/top', 'ctx': 'level+RSI'} · stop 1.5×ATR, target 3.0R, max 24h · session + news filter | 60 | +0.042 | 32% | +0.19 | +137 | 84 | +0.102 | 35% | +0.54 | +38 |
| pattern: double bottom/top {'pat': 'double bottom/top', 'ctx': 'level+RSI'} · stop 2.5×ATR, target 2.0R, max 24h · session | 63 | +0.024 | 38% | +0.15 | +130 | 83 | +0.062 | 45% | +0.44 | -28 |

How to read: avg R is the average result per trade in units of the risk (−1 = full stop, +2 = 2R target). t above ~2 on BOTH periods would be worth paper-trading. With hundreds of combinations, expect a few to look good by luck; a real edge should hold on Test.
