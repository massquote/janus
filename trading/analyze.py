"""Trend report for day trading, from the CSVs that JanusExport.mq4 writes.

    python trading/analyze.py              # all pairs -> trading/reports/latest.md (+ .json)
    python trading/analyze.py EURUSD       # one pair

Day-trading frame: D1 = context, H4 = direction, H1 = setup, M15 = timing.
Output is decision support, not a prediction: trend alignment, strength, volatility, nearby
levels, and long/short scenarios with ATR-based stops sized at RISK_PCT of the balance.
Standard library only.
"""

import csv
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # ⚠ etc. on Windows consoles
from datetime import datetime, timezone
from pathlib import Path

RISK_PCT = 2.0
MAX_RISK_PCT = 6.0  # the executor EA refuses anything riskier
COMMISSION_PIPS = 0.0  # Classic account: cost is in the spread. Zero account: set to 0.45 ($4.50/lot round turn)
TIMEFRAMES = ["D1", "H4", "H1", "M15"]
HERE = Path(__file__).resolve().parent
REPORTS = HERE / "reports"


# ----------------------------------------------------------------- data
def data_dir() -> Path:
    """MT4's MQL4\\Files\\janus folder for the Fusion Markets terminal."""
    if os.environ.get("JANUS_MT4_FILES"):
        return Path(os.environ["JANUS_MT4_FILES"])
    root = Path(os.environ["APPDATA"]) / "MetaQuotes" / "Terminal"
    for d in root.iterdir():
        origin = d / "origin.txt"
        if origin.exists() and "Fusion Markets MetaTrader 4" in origin.read_text(encoding="utf-16", errors="ignore"):
            return d / "MQL4" / "Files" / "janus"
    raise SystemExit("MT4 data folder not found. Set JANUS_MT4_FILES.")


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="ascii", errors="ignore") as f:
        return list(csv.DictReader(f))


def candles(d: Path, base: str, tf: str) -> list[dict]:
    p = d / f"{base}_{tf}.csv"
    if not p.exists():
        return []
    rows = read_csv(p)
    return [{"time": r["time"], "o": float(r["open"]), "h": float(r["high"]), "l": float(r["low"]),
             "c": float(r["close"])} for r in rows]


# ----------------------------------------------------------------- indicators
def ema(values: list[float], n: int) -> list[float]:
    k, out = 2 / (n + 1), []
    for i, v in enumerate(values):
        out.append(v if i == 0 else v * k + out[-1] * (1 - k))
    return out


def wilder(values: list[float], n: int) -> list[float]:
    out = []
    for i, v in enumerate(values):
        if i < n:
            out.append(sum(values[: i + 1]) / (i + 1))
        else:
            out.append((out[-1] * (n - 1) + v) / n)
    return out


def atr(c: list[dict], n: int = 14) -> list[float]:
    tr = [c[0]["h"] - c[0]["l"]] + [
        max(b["h"] - b["l"], abs(b["h"] - a["c"]), abs(b["l"] - a["c"])) for a, b in zip(c, c[1:])
    ]
    return wilder(tr, n)


def adx(c: list[dict], n: int = 14) -> list[float]:
    plus, minus, tr = [0.0], [0.0], [c[0]["h"] - c[0]["l"]]
    for a, b in zip(c, c[1:]):
        up, down = b["h"] - a["h"], a["l"] - b["l"]
        plus.append(up if up > down and up > 0 else 0.0)
        minus.append(down if down > up and down > 0 else 0.0)
        tr.append(max(b["h"] - b["l"], abs(b["h"] - a["c"]), abs(b["l"] - a["c"])))
    s_tr, s_p, s_m = wilder(tr, n), wilder(plus, n), wilder(minus, n)
    dx = []
    for t, p, m in zip(s_tr, s_p, s_m):
        pdi, mdi = (100 * p / t if t else 0), (100 * m / t if t else 0)
        dx.append(100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi else 0)
    return wilder(dx, n)


def rsi(closes: list[float], n: int = 14) -> float:
    gains = [max(b - a, 0) for a, b in zip(closes, closes[1:])]
    losses = [max(a - b, 0) for a, b in zip(closes, closes[1:])]
    g, l_ = wilder(gains, n)[-1], wilder(losses, n)[-1]
    return 100.0 if l_ == 0 else 100 - 100 / (1 + g / l_)


def swings(c: list[dict], k: int = 3) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """Pivot highs/lows: a bar higher (lower) than k bars on each side. Last k bars can't qualify."""
    highs, lows = [], []
    for i in range(k, len(c) - k):
        win = c[i - k: i + k + 1]
        if c[i]["h"] == max(b["h"] for b in win):
            highs.append((i, c[i]["h"]))
        if c[i]["l"] == min(b["l"] for b in win):
            lows.append((i, c[i]["l"]))
    return highs, lows


# ----------------------------------------------------------------- per timeframe
def analyse_tf(c: list[dict]) -> dict | None:
    if len(c) < 210:
        return None
    closes = [b["c"] for b in c]
    e20, e50, e200 = ema(closes, 20), ema(closes, 50), ema(closes, 200)
    a = atr(c)[-1]
    x = adx(c)[-1]
    price = closes[-1]
    slope = (e20[-1] - e20[-11]) / a if a else 0  # EMA20 change over 10 bars, in ATRs
    highs, lows = swings(c)
    hh = len(highs) >= 2 and highs[-1][1] > highs[-2][1]
    hl = len(lows) >= 2 and lows[-1][1] > lows[-2][1]
    lh = len(highs) >= 2 and highs[-1][1] < highs[-2][1]
    ll = len(lows) >= 2 and lows[-1][1] < lows[-2][1]
    structure = ("higher highs & higher lows" if hh and hl else "lower highs & lower lows" if lh and ll
                 else "mixed swings")

    score = 0  # -5 .. +5
    score += 1 if price > e50[-1] else -1
    score += 1 if price > e200[-1] else -1
    score += 1 if e50[-1] > e200[-1] else -1
    score += 1 if slope > 0.3 else -1 if slope < -0.3 else 0
    score += 1 if hh and hl else -1 if lh and ll else 0
    direction = "up" if score >= 3 else "down" if score <= -3 else "sideways"
    strength = "strong" if x >= 25 else "moderate" if x >= 20 else "weak"
    if direction != "sideways" and x < 18:
        direction_note = "trend signals but ADX is low: treat as drifting/ranging"
    else:
        direction_note = ""
    return {
        "price": price, "direction": direction, "score": score, "adx": round(x, 1), "strength": strength,
        "atr": a, "ema20": e20[-1], "ema50": e50[-1], "ema200": e200[-1], "ema20_slope_atr": round(slope, 2),
        "rsi": round(rsi(closes), 1), "structure": structure, "note": direction_note,
        "last_swing_high": highs[-1][1] if highs else None, "last_swing_low": lows[-1][1] if lows else None,
        "swing_highs": [h for _, h in highs[-8:]], "swing_lows": [l_ for _, l_ in lows[-8:]],
        "bar_time": c[-1]["time"],
    }


# ----------------------------------------------------------------- sizing
def lots_for(stop_dist: float, sym: dict, balance: float) -> dict:
    tick_size, tick_value = float(sym["tick_size"]), float(sym["tick_value"])
    if stop_dist <= 0 or tick_size <= 0 or tick_value <= 0:
        return {}
    risk_money = balance * RISK_PCT / 100
    loss_per_lot = stop_dist / tick_size * tick_value
    step, min_lot = float(sym["lot_step"]), float(sym["min_lot"])
    raw = risk_money / loss_per_lot
    lots = int(raw / step + 1e-9) * step if step else raw
    raised = lots < min_lot
    lots = max(lots, min_lot)  # can't trade less than the minimum lot
    actual = lots * loss_per_lot
    pct = actual / balance * 100
    return {"lots": round(lots, 2), "risk_money": round(risk_money, 2), "actual_risk": round(actual, 2),
            "actual_pct": round(pct, 1), "raised_to_min_lot": raised, "too_risky": pct > MAX_RISK_PCT}


# ----------------------------------------------------------------- per pair
def fmt(v: float, digits: int) -> str:
    return f"{v:.{digits}f}"


def analyse_pair(d: Path, base: str, sym: dict, account: dict) -> dict:
    digits = int(sym["digits"])
    tfs = {tf: analyse_tf(candles(d, base, tf)) for tf in TIMEFRAMES}
    if not tfs["H4"] or not tfs["H1"]:
        return {"pair": base, "error": "not enough H4/H1 history yet (MT4 may still be downloading it)"}
    h4, h1, m15, d1 = tfs["H4"], tfs["H1"], tfs["M15"], tfs["D1"]
    price = h1["price"]
    pip = float(sym["point"]) * (10 if digits in (3, 5) else 1)

    dirs = [t["direction"] for t in (d1, h4, h1) if t]
    if h4["direction"] == "up" and h1["direction"] == "up":
        bias = "LONG bias"
    elif h4["direction"] == "down" and h1["direction"] == "down":
        bias = "SHORT bias"
    elif h4["direction"] in ("up", "down") and h1["direction"] == "sideways":
        bias = f"{'LONG' if h4['direction'] == 'up' else 'SHORT'} bias, H1 pausing (wait)"
    elif h4["direction"] in ("up", "down") and h1["direction"] not in (h4["direction"], "sideways"):
        bias = "CONFLICT: H1 is moving against H4 (pullback or reversal; stand aside or wait)"
    else:
        bias = "NO TREND on H4: range conditions"
    aligned = sum(1 for x in dirs if x == h4["direction"]) if h4["direction"] != "sideways" else 0

    # nearest levels from H1 and H4 swings
    levels = sorted(set(h1["swing_highs"] + h1["swing_lows"] + h4["swing_highs"] + h4["swing_lows"]))
    above = [lv for lv in levels if lv > price][:2]
    below = [lv for lv in levels if lv < price][-2:][::-1]
    if d1:
        prev = candles(d, base, "D1")[-2]
        above += [prev["h"]] if prev["h"] > price else []
        below += [prev["l"]] if prev["l"] < price else []

    balance = float(account.get("balance", 0) or 0)
    a1 = h1["atr"]
    scen = []
    if "LONG" in bias and "CONFLICT" not in bias:
        sl_struct = (h1["last_swing_low"] or price - 1.5 * a1) - 0.25 * a1
        stop = min(sl_struct, price - 1.0 * a1)
        risk = price - stop
        scen.append({
            "side": "long", "idea": "buy a pullback toward H1 EMA20/EMA50 or the nearest support, with M15 turning up",
            "zone": f"{fmt(min(h1['ema20'], price), digits)} - {fmt(min(h1['ema50'], price), digits)}",
            "invalidation": fmt(stop, digits), "stop_pips": round(risk / pip, 1),
            "target_1R5": fmt(price + 1.5 * risk, digits), "target_2R": fmt(price + 2 * risk, digits),
            "first_resistance": fmt(above[0], digits) if above else None,
            "sizing_at_2pct": lots_for(risk, sym, balance) if balance else {},
        })
    if "SHORT" in bias and "CONFLICT" not in bias:
        sl_struct = (h1["last_swing_high"] or price + 1.5 * a1) + 0.25 * a1
        stop = max(sl_struct, price + 1.0 * a1)
        risk = stop - price
        scen.append({
            "side": "short", "idea": "sell a pullback toward H1 EMA20/EMA50 or the nearest resistance, with M15 turning down",
            "zone": f"{fmt(max(h1['ema20'], price), digits)} - {fmt(max(h1['ema50'], price), digits)}",
            "invalidation": fmt(stop, digits), "stop_pips": round(risk / pip, 1),
            "target_1R5": fmt(price - 1.5 * risk, digits), "target_2R": fmt(price - 2 * risk, digits),
            "first_support": fmt(below[0], digits) if below else None,
            "sizing_at_2pct": lots_for(risk, sym, balance) if balance else {},
        })

    cautions = []
    if h4["adx"] < 20:
        cautions.append("H4 ADX below 20: weak trend, breakouts often fail")
    if m15 and ("LONG" in bias and m15["direction"] == "down" or "SHORT" in bias and m15["direction"] == "up"):
        cautions.append("M15 is against the bias: wait for it to turn before entering")
    if h1["rsi"] > 70 and "LONG" in bias:
        cautions.append(f"H1 RSI {h1['rsi']}: stretched, don't chase; wait for a pullback")
    if h1["rsi"] < 30 and "SHORT" in bias:
        cautions.append(f"H1 RSI {h1['rsi']}: stretched, don't chase; wait for a pullback")
    if h4["rsi"] < 30 and "SHORT" in bias:
        cautions.append(f"H4 RSI {h4['rsi']}: price is stretched at the lows; only sell a real pullback, never the low")
    if h4["rsi"] > 70 and "LONG" in bias:
        cautions.append(f"H4 RSI {h4['rsi']}: price is stretched at the highs; only buy a real pullback, never the high")
    spread = int(sym["spread_points"]) * float(sym["point"])
    cost_pips = spread / pip + COMMISSION_PIPS
    if a1 and cost_pips * pip > 0.15 * a1:
        cautions.append(f"cost {cost_pips:.1f} pips is over 15% of H1 ATR {a1 / pip:.1f} pips (KNOWLEDGE §2)")
    for s in scen:
        s["cost_pct_of_stop"] = round(cost_pips / s["stop_pips"] * 100, 1) if s["stop_pips"] else None
        if s["cost_pct_of_stop"] and s["cost_pct_of_stop"] > 10:
            cautions.append(f"{s['side']}: cost is {s['cost_pct_of_stop']}% of the {s['stop_pips']}-pip stop (> 10%, KNOWLEDGE §2)")
    for ev in upcoming_events(base):
        cautions.append(ev)
    cautions += timing_cautions()

    score = {"LONG bias": 3, "SHORT bias": 3}.get(bias, 1 if "pausing" in bias else 0)
    if score:
        score += min(h4["adx"], 50) / 25                       # trend strength
        best_cost = min((s["cost_pct_of_stop"] or 99) for s in scen) if scen else 99
        score += max(0.0, 1 - best_cost / 10)                   # cheap relative to the stop
        score -= 0.75 * len(cautions)

    return {
        "pair": base, "symbol": sym["symbol"], "price": fmt(price, digits), "bias": bias,
        "timeframes_aligned_with_H4": f"{aligned}/{len(dirs)}",
        "per_tf": {tf: ({k: (fmt(v, digits) if isinstance(v, float) and k in ("price", "ema20", "ema50", "ema200",
                                                                                "last_swing_high", "last_swing_low") else v)
                         for k, v in t.items() if k not in ("swing_highs", "swing_lows", "atr")}
                        | {"atr_pips": round(t["atr"] / pip, 1)}) if t else None
                   for tf, t in tfs.items()},
        "levels_above": [fmt(v, digits) for v in above[:3]], "levels_below": [fmt(v, digits) for v in below[:3]],
        "scenarios": scen, "cautions": cautions,
        "spread_pips": round(spread / pip, 1), "cost_pips": round(cost_pips, 2), "score": round(score, 2),
    }


# ----------------------------------------------------------------- news, timing, context
def load_news() -> list[tuple[datetime, str, str]]:
    p = data_dir() / "news.csv"
    out = []
    if p.exists():
        for line in p.read_text(encoding="ascii", errors="ignore").splitlines():
            parts = line.split(",", 2)
            if len(parts) < 2 or line.startswith("#"):
                continue
            try:
                t = datetime.strptime(parts[0].strip(), "%Y.%m.%d %H:%M").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            out.append((t, parts[1].strip(), parts[2].strip() if len(parts) > 2 else ""))
    return out


NEWS = None


def upcoming_events(base: str, hours: float = 6) -> list[str]:
    """High-impact events for either currency from 30 min ago to `hours` ahead."""
    global NEWS
    if NEWS is None:
        NEWS = load_news()
    now = datetime.now(timezone.utc)
    out = []
    for t, cur, title in NEWS:
        if cur in (base[:3], base[3:]):
            mins = (t - now).total_seconds() / 60
            if -30 <= mins <= hours * 60:
                when = f"in {mins:.0f} min" if mins >= 0 else f"{-mins:.0f} min ago"
                rule = " NO ENTRY within 30 min" if abs(mins) <= 30 else ""
                out.append(f"{cur} event {t:%a %H:%M} UTC ({when}): {title}.{rule}")
    return out


def timing_cautions() -> list[str]:
    now = datetime.now(timezone.utc)
    out = []
    if 20 <= now.hour < 23:
        out.append("near the NY close / rollover: widest spreads of the day; don't open (KNOWLEDGE §4)")
    if now.weekday() == 4 and now.hour >= 18:
        out.append("late Friday: don't open a new day trade into the weekend (KNOWLEDGE §4)")
    if now.weekday() == 5 or (now.weekday() == 6 and now.hour < 21):
        out.append("market closed for the weekend")
    return out


def context_age_days() -> float | None:
    p = HERE / "MARKET_CONTEXT.md"
    if not p.exists():
        return None
    import re

    m = re.search(r"As of:\s*\w+\s+(\d{1,2} \w{3} \d{4})", p.read_text(encoding="utf-8"))
    if not m:
        return None
    asof = datetime.strptime(m.group(1), "%d %b %Y").date()
    return (datetime.now().date() - asof).days


def session_now() -> str:
    h = datetime.now(timezone.utc).hour
    s = []
    if 0 <= h < 9:
        s.append("Tokyo")
    if 7 <= h < 16:
        s.append("London")
    if 12 <= h < 21:
        s.append("New York")
    return " + ".join(s) or "between sessions (thin liquidity)"


# ----------------------------------------------------------------- report
def main() -> None:
    d = data_dir()
    if not (d / "symbols.csv").exists():
        raise SystemExit(f"No export yet in {d}. Attach the JanusExport indicator to any MT4 chart.")
    syms = {r["base"]: r for r in read_csv(d / "symbols.csv")}
    account = (read_csv(d / "account.csv") or [{}])[0] if (d / "account.csv").exists() else {}
    wanted = [a.upper() for a in sys.argv[1:]] or list(syms)

    exported = account.get("exported_local", "")
    age_min = None
    try:
        age_min = (datetime.now() - datetime.strptime(exported, "%Y.%m.%d %H:%M:%S")).total_seconds() / 60
    except ValueError:
        pass

    pairs = [analyse_pair(d, b, syms[b], account) for b in wanted if b in syms]
    report = {"generated": datetime.now().isoformat(timespec="seconds"), "data_exported": exported,
              "data_age_minutes": round(age_min, 1) if age_min is not None else None,
              "session_utc": session_now(), "risk_pct": RISK_PCT,
              "balance": account.get("balance"), "currency": account.get("currency"), "pairs": pairs}

    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "latest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    lines = [f"# Trend report ({report['generated']})", "",
             f"Data exported {exported or '?'}"
             + (f" ({age_min:.0f} min ago){'  **STALE: is the indicator still attached?**' if age_min and age_min > 5 else ''}"
                if age_min is not None else "")
             + f" · session: {report['session_utc']} · sizing at {RISK_PCT}% of {account.get('balance', '?')} {account.get('currency', '')}",
             "", "Decision support, not a prediction. Read KNOWLEDGE.md and MARKET_CONTEXT.md with this report."]
    cage = context_age_days()
    if cage is None or cage >= 1:
        lines.append(f"**⚠ MARKET_CONTEXT.md is {'missing' if cage is None else f'{cage} day(s) old'}: refresh news and events before trading.**")
    ranked = sorted((p for p in pairs if "error" not in p and p.get("scenarios")), key=lambda p: -p["score"])
    lines += ["", "**Ranking** (trend strength + cost vs stop − cautions; higher is better):"]
    lines += [f"{i}. {p['pair']} {p['bias']} · score {p['score']} · cost {p['scenarios'][0].get('cost_pct_of_stop')}% of stop"
              f" · {len(p['cautions'])} caution(s)" for i, p in enumerate(ranked, 1)] or ["- no pair has a trend scenario right now"]
    lines += ["", "| Pair | Price | Bias | D1 | H4 | H1 | M15 | H4 ADX | H1 ATR (pips) |",
              "|---|---|---|---|---|---|---|---|---|"]
    for p in pairs:
        if "error" in p:
            lines.append(f"| {p['pair']} | | {p['error']} | | | | | | |")
            continue
        t = p["per_tf"]
        g = lambda tf: (t[tf]["direction"] if t.get(tf) else "-")  # noqa: E731
        lines.append(f"| {p['pair']} | {p['price']} | {p['bias']} | {g('D1')} | {g('H4')} | {g('H1')} | {g('M15')} | "
                     f"{t['H4']['adx']} | {t['H1']['atr_pips']} |")
    for p in pairs:
        if "error" in p:
            continue
        lines += ["", f"## {p['pair']}: {p['bias']}", "",
                  f"Price {p['price']} · aligned with H4: {p['timeframes_aligned_with_H4']} · spread {p['spread_pips']} pips",
                  f"Resistance: {', '.join(p['levels_above']) or '-'} · Support: {', '.join(p['levels_below']) or '-'}"]
        for tf in ("H4", "H1", "M15"):
            t = p["per_tf"].get(tf)
            if t:
                lines.append(f"- **{tf}**: {t['direction']} ({t['strength']}, ADX {t['adx']}), {t['structure']}, "
                             f"RSI {t['rsi']}, EMA20 slope {t['ema20_slope_atr']} ATR{('; ' + t['note']) if t['note'] else ''}")
        for s in p["scenarios"]:
            z = s["sizing_at_2pct"]
            size = (f"{z['lots']} lots = risk {z['actual_risk']} ({z['actual_pct']}%)"
                    + (" (minimum lot; above the 2% target)" if z["raised_to_min_lot"] and z["actual_pct"] > RISK_PCT else "")
                    + (f" — TOO RISKY (> {MAX_RISK_PCT:g}%), EA would refuse" if z["too_risky"] else "")) if z else "n/a"
            lines.append(f"- Scenario **{s['side']}**: {s['idea']}. Zone {s['zone']}; invalid beyond {s['invalidation']} "
                         f"({s['stop_pips']} pips); targets 1.5R {s['target_1R5']}, 2R {s['target_2R']}; size at {RISK_PCT}%: {size}")
        if not p["scenarios"]:
            lines.append("- No trend-following scenario: stand aside or treat as a range.")
        for c in p["cautions"]:
            lines.append(f"- ⚠ {c}")
    (REPORTS / "latest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
