# Replay simulator: EURUSD 30-minute candles

32772 candles, 29 Mar 2024 → 17 Nov 2026 (server time). Costs 1.1 pips/trade. Train < Jul 2025 ≤ Test. 1512 combinations tested, 1388 with enough trades.

- Positive on Train: **254** of 1388
- Positive on BOTH Train and Test: **31** of 1388

## Best per signal family (chosen on Train), and what happened on Test

| Rule | Train trades | avg R | win | t | pips | Test trades | avg R | win | t | pips |
|---|---|---|---|---|---|---|---|---|---|---|
| breakout {'n': 48, 'adx': 25} · stop 2.5×ATR, target 1.5R, max 24h · session | 61 | +0.286 | 56% | +1.93 | +346 | 63 | -0.113 | 40% | -0.75 | -201 |
| EMA cross {'adx': 0} · stop 2.5×ATR, target 2.0R, max 24h · any hour | 77 | +0.200 | 48% | +1.26 | +505 | 100 | -0.114 | 36% | -0.93 | -284 |
| RSI(2) mean reversion {'lvl': 5} · stop 2.5×ATR, target 3.0R, max 24h · session | 175 | +0.141 | 44% | +1.28 | +943 | 238 | -0.088 | 39% | -1.06 | -501 |
| RSI pullback {'adx': 20, 'lvl': 30} · stop 1.5×ATR, target 3.0R, max 24h · session | 72 | +0.123 | 38% | +0.64 | +211 | 88 | -0.185 | 27% | -1.14 | -273 |
| London breakout {'trend': True} · stop 2.5×ATR, target 3.0R, max 8h · session + news filter | 155 | +0.063 | 43% | +0.59 | -98 | 206 | -0.010 | 45% | -0.11 | -148 |
| Bollinger fade (range) {'adx_max': 20} · stop 2.5×ATR, target 3.0R, max 8h · any hour | 184 | +0.058 | 43% | +0.62 | +58 | 276 | -0.010 | 41% | -0.14 | +11 |
| pullback (current idea) {'adx': 20} · stop 2.5×ATR, target 3.0R, max 24h · any hour | 202 | +0.016 | 35% | +0.16 | -232 | 240 | -0.093 | 37% | -1.07 | -781 |

## Top 15 on Train overall → Test

| Rule | Train trades | avg R | win | t | pips | Test trades | avg R | win | t | pips |
|---|---|---|---|---|---|---|---|---|---|---|
| breakout {'n': 48, 'adx': 25} · stop 2.5×ATR, target 1.5R, max 24h · session | 61 | +0.286 | 56% | +1.93 | +346 | 63 | -0.113 | 40% | -0.75 | -201 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 3.0R, max 24h · any hour | 139 | +0.251 | 45% | +1.97 | +928 | 174 | -0.059 | 36% | -0.55 | -234 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 2.0R, max 24h · any hour | 148 | +0.248 | 48% | +2.23 | +849 | 189 | -0.106 | 35% | -1.12 | -531 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 1.5R, max 24h · any hour | 161 | +0.238 | 53% | +2.57 | +982 | 205 | -0.067 | 43% | -0.82 | -396 |
| breakout {'n': 48, 'adx': 25} · stop 2.5×ATR, target 2.0R, max 24h · any hour | 71 | +0.234 | 49% | +1.53 | +241 | 87 | -0.241 | 29% | -1.81 | -617 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 1.5R, max 24h · session + news filter | 128 | +0.229 | 52% | +2.13 | +522 | 138 | +0.036 | 48% | +0.36 | +117 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 3.0R, max 24h · session | 118 | +0.216 | 43% | +1.53 | +490 | 133 | +0.033 | 41% | +0.26 | +75 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 1.5R, max 24h · session | 135 | +0.213 | 52% | +2.04 | +546 | 151 | +0.005 | 46% | +0.05 | +7 |
| EMA cross {'adx': 0} · stop 2.5×ATR, target 2.0R, max 24h · any hour | 77 | +0.200 | 48% | +1.26 | +505 | 100 | -0.114 | 36% | -0.93 | -284 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 3.0R, max 24h · session + news filter | 115 | +0.195 | 42% | +1.37 | +421 | 122 | +0.038 | 41% | +0.29 | +84 |
| breakout {'n': 48, 'adx': 25} · stop 2.5×ATR, target 1.5R, max 24h · any hour | 78 | +0.191 | 54% | +1.48 | +447 | 96 | -0.201 | 36% | -1.70 | -541 |
| breakout {'n': 48, 'adx': 25} · stop 2.5×ATR, target 3.0R, max 24h · any hour | 72 | +0.185 | 46% | +1.11 | +146 | 80 | -0.225 | 29% | -1.50 | -490 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 3.0R, max 8h · session | 134 | +0.176 | 49% | +1.55 | +421 | 154 | +0.011 | 42% | +0.11 | -108 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 2.0R, max 24h · session | 124 | +0.171 | 46% | +1.41 | +418 | 143 | -0.037 | 39% | -0.34 | -139 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 3.0R, max 8h · session + news filter | 131 | +0.156 | 48% | +1.38 | +354 | 144 | +0.031 | 43% | +0.30 | -49 |

Average Test result of the Top 15 Train rules: **-0.067R** per trade.

## Most robust (positive in both, ranked by the weaker t-stat)

| Rule | Train trades | avg R | win | t | pips | Test trades | avg R | win | t | pips |
|---|---|---|---|---|---|---|---|---|---|---|
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 1.5R, max 24h · session + news filter | 128 | +0.229 | 52% | +2.13 | +522 | 138 | +0.036 | 48% | +0.36 | +117 |
| breakout {'n': 48, 'adx': 25} · stop 1.5×ATR, target 3.0R, max 24h · session + news filter | 65 | +0.069 | 31% | +0.32 | +44 | 65 | +0.079 | 31% | +0.36 | -11 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 1.0R, max 8h · session + news filter | 154 | +0.042 | 53% | +0.57 | -39 | 168 | +0.021 | 53% | +0.30 | +36 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 3.0R, max 8h · session + news filter | 131 | +0.156 | 48% | +1.38 | +354 | 144 | +0.031 | 43% | +0.30 | -49 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 3.0R, max 24h · session + news filter | 115 | +0.195 | 42% | +1.37 | +421 | 122 | +0.038 | 41% | +0.29 | +84 |
| London breakout {'trend': True} · stop 2.5×ATR, target 3.0R, max 24h · session + news filter | 153 | +0.035 | 36% | +0.28 | -263 | 191 | +0.096 | 41% | +0.89 | +336 |
| breakout {'n': 48, 'adx': 0} · stop 2.5×ATR, target 3.0R, max 24h · session | 118 | +0.216 | 43% | +1.53 | +490 | 133 | +0.033 | 41% | +0.26 | +75 |
| breakout {'n': 20, 'adx': None} · stop 2.5×ATR, target 3.0R, max 24h · session + news filter | 307 | +0.019 | 38% | +0.23 | -255 | 348 | +0.045 | 41% | +0.58 | +152 |
| London breakout {'trend': True} · stop 2.5×ATR, target 1.0R, max 8h · session + news filter | 203 | +0.019 | 52% | +0.28 | -106 | 260 | +0.013 | 55% | +0.23 | +40 |
| breakout {'n': 48, 'adx': 25} · stop 1.5×ATR, target 3.0R, max 24h · session | 67 | +0.093 | 31% | +0.44 | +46 | 67 | +0.044 | 30% | +0.20 | -40 |

How to read: avg R is the average result per trade in units of the risk (−1 = full stop, +2 = 2R target). t above ~2 on BOTH periods would be worth paper-trading. With hundreds of combinations, expect a few to look good by luck; a real edge should hold on Test.
