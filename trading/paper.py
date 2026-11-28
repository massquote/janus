"""Paper trading: forward-test the current formula on live MT4 prices with no money at risk.

    python trading/paper.py open EURUSD SELL --sl 1.10160 --tp 1.09330 [--entry 1.10000 --expires-h 6] --why "..."
    python trading/paper.py check        # update every paper trade from the latest M15 candles
    python trading/paper.py report       # stats: trades, win %, avg R, $ at 0.01 lot, by feature
    python trading/paper.py close ID     # close a paper trade at the current price

Rules (kept the same as the live EA so results are comparable):
- Market orders fill at the current price (BUY at the ask). With --entry it is a LIMIT order that fills when an M15
  candle touches the price before --expires-h hours; otherwise it EXPIRES (no trade).
- Only candles AFTER the open are used (no look-ahead). Sells exit at the ask (bid + spread).
- If the stop and target are both touched in one M15 candle, the STOP counts (pessimistic).
- News guard: 30 min before a high-impact event in news.csv for either currency, close if not at least +5 pips.
- Money is shown for 0.01 lot. Each trade stores the analyzer's features (ADX, RSI, cost, alignment) so we can learn
  which conditions win.
Journal: trading/paper/journal.json
"""

import argparse
import json
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import candles, data_dir, read_csv  # noqa: E402

JOURNAL = HERE / "paper" / "journal.json"
FMT = "%Y.%m.%d %H:%M"


def load():
    return json.loads(JOURNAL.read_text(encoding="utf-8")) if JOURNAL.exists() else []


def save(trades):
    JOURNAL.parent.mkdir(exist_ok=True)
    JOURNAL.write_text(json.dumps(trades, indent=1), encoding="utf-8")


def sym(pair):
    s = {r["base"]: r for r in read_csv(data_dir() / "symbols.csv")}[pair]
    point = float(s["point"])
    pip = point * (10 if int(s["digits"]) in (3, 5) else 1)
    usd_per_pip = float(s["tick_value"]) / float(s["tick_size"]) * pip * 0.01   # at 0.01 lot
    return {"pip": pip, "spread": int(s["spread_points"]) * point, "bid": float(s["bid"]), "ask": float(s["ask"]),
            "usd_per_pip": usd_per_pip, "digits": int(s["digits"])}


def server_offset():
    try:
        return round(float(read_csv(data_dir() / "account.csv")[0]["server_gmt_offset_s"]) / 3600)
    except Exception:  # noqa: BLE001
        return 2


def news_times(pair):
    """High-impact events for the pair's currencies, as server-time datetimes."""
    out, off = [], server_offset()
    try:
        lines = (data_dir() / "news.csv").read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return out
    for ln in lines:
        if ln.startswith("#") or ln.count(",") < 2:
            continue
        t, cur, ev = ln.split(",", 2)
        if cur.strip() in (pair[:3], pair[3:]):
            try:
                out.append((datetime.strptime(t.strip(), FMT) + timedelta(hours=off), f"{cur} {ev.strip()}"))
            except ValueError:
                pass
    return out


def features(pair):
    try:
        rep = json.loads((HERE / "reports" / "latest.json").read_text(encoding="utf-8"))
        p = next(x for x in rep["pairs"] if x["pair"] == pair)
        sc = p["scenarios"][0] if p.get("scenarios") else {}
        return {"bias": p["bias"], "aligned": p["timeframes_aligned_with_H4"], "score": p.get("score"),
                "h4_adx": p["per_tf"]["H4"]["adx"], "h4_rsi": p["per_tf"]["H4"]["rsi"], "h1_adx": p["per_tf"]["H1"]["adx"],
                "h1_dir": p["per_tf"]["H1"]["direction"], "m15_dir": p["per_tf"]["M15"]["direction"],
                "cost_pct_of_stop": sc.get("cost_pct_of_stop"), "cautions": len(p.get("cautions", [])),
                "report_time": rep["generated"]}
    except Exception:  # noqa: BLE001
        return {}


def cmd_open(a):
    pair, side = a.pair.upper(), a.side.upper()
    s = sym(pair)
    bars = candles(data_dir(), pair, "M15")
    now_bar = bars[-1]["time"]
    long = side == "BUY"
    if a.entry is None:
        entry, status = (s["ask"] if long else s["bid"]), "open"
    else:
        entry, status = a.entry, "pending"
    if long and not (a.sl < entry < a.tp) or not long and not (a.tp < entry < a.sl):
        raise SystemExit("Stop and target must be on the correct sides of the entry.")
    t = {"id": uuid.uuid4().hex[:6], "pair": pair, "side": side, "entry": entry, "sl": a.sl, "tp": a.tp,
         "entry_type": "market" if a.entry is None else "limit",
         "status": status, "opened_bar": now_bar, "filled_bar": now_bar if status == "open" else None,
         "expires": (datetime.strptime(now_bar, FMT) + timedelta(hours=a.expires_h)).strftime(FMT),
         "why": a.why, "close_at": a.close_at, "features": features(pair), "risk_pips": round(abs(entry - a.sl) / s["pip"], 1)}
    trades = load()
    trades.append(t)
    save(trades)
    kind = "MARKET filled" if status == "open" else f"LIMIT pending until {t['expires']} (server time)"
    print(f"PAPER {t['id']}: {side} {pair} {kind} @ {entry:.{s['digits']}f} SL {a.sl} TP {a.tp} "
          f"(risk {t['risk_pips']} pips = ${t['risk_pips'] * s['usd_per_pip']:.2f} at 0.01 lot)")


def settle(t, price, why, bar_time, s):
    long = t["side"] == "BUY"
    pips = ((price - t["entry"]) if long else (t["entry"] - price)) / s["pip"]
    t.update(status="closed", exit=round(price, s["digits"]), exit_bar=bar_time, exit_reason=why,
             pips=round(pips, 1), r=round(pips / t["risk_pips"], 2) if t["risk_pips"] else 0,
             usd=round(pips * s["usd_per_pip"], 2))


def update(t):
    ensure_shadow(t)
    if t.get("shadow"):
        _update(t["shadow"])
    _update(t)


def _update(t):
    if t["status"] not in ("open", "pending"):
        return
    s = sym(t["pair"])
    long, sp = t["side"] == "BUY", s["spread"]
    bars = [b for b in candles(data_dir(), t["pair"], "M15") if b["time"] > (t["filled_bar"] or t["opened_bar"])]
    news = news_times(t["pair"])
    for b in bars:
        bt = datetime.strptime(b["time"], FMT)
        if t["status"] == "pending":
            if b["time"] > t["expires"]:
                t.update(status="expired", exit_reason="limit not reached")
                return
            ask_lo, bid_hi = b["l"] + sp, b["h"]
            if (long and ask_lo <= t["entry"]) or (not long and bid_hi >= t["entry"]):
                t.update(status="open", filled_bar=b["time"])
            continue                                   # managed from the next candle on (no same-candle look-ahead)
        if t.get("close_at") and b["time"] >= t["close_at"]:
            settle(t, b["o"] if long else b["o"] + sp, "time exit", b["time"], s)
            return
        # news guard: at the candle that starts 30 min before an event
        for nt, name in news:
            if bt <= nt - timedelta(minutes=30) < bt + timedelta(minutes=15):
                px = b["o"] if not long else b["o"]
                exit_px = px if long else px + sp
                gain = ((exit_px - t["entry"]) if long else (t["entry"] - exit_px)) / s["pip"]
                if gain < 5:
                    settle(t, exit_px, f"news guard before {name}", b["time"], s)
                    return
        if long:
            hit_sl, hit_tp = b["l"] <= t["sl"], b["h"] >= t["tp"]
        else:
            hit_sl, hit_tp = b["h"] + sp >= t["sl"], b["l"] + sp <= t["tp"]
        if hit_sl:
            settle(t, t["sl"], "stop loss" + (" (stop and target in one candle: counted as stop)" if hit_tp else ""), b["time"], s)
            return
        if hit_tp:
            settle(t, t["tp"], "target", b["time"], s)
            return
    if t["status"] == "pending" and bars and bars[-1]["time"] > t["expires"]:
        t.update(status="expired", exit_reason="limit not reached")


def ensure_shadow(t):
    """Shadow = the same trade entered at MARKET when the signal was given (same stop and target prices).
    Comparing it with the limit order tells us whether waiting for a pullback helps or just misses moves."""
    if "shadow" in t or t.get("entry_type") == "market":
        return
    bars = candles(data_dir(), t["pair"], "M15")
    b0 = next((b for b in bars if b["time"] == t["opened_bar"]), None)
    if not b0:
        return
    s = sym(t["pair"])
    entry = b0["c"] + (s["spread"] if t["side"] == "BUY" else 0)    # price at the signal (approx: that candle's close)
    risk = abs(entry - t["sl"]) / s["pip"]
    t["shadow"] = {"pair": t["pair"], "side": t["side"], "entry": round(entry, s["digits"]), "sl": t["sl"], "tp": t["tp"],
                   "status": "open", "opened_bar": t["opened_bar"], "filled_bar": t["opened_bar"],
                   "expires": "9999", "risk_pips": round(risk, 1), "close_at": t.get("close_at")}


def outcome_money(t, s):
    win = abs(t["tp"] - t["entry"]) / s["pip"]
    return f"if target: +{win:.1f} pips (+${win * s['usd_per_pip']:.2f}) · if stop: −{t['risk_pips']} pips (−${t['risk_pips'] * s['usd_per_pip']:.2f})"


def shadow_text(t):
    sh = t.get("shadow")
    if not sh:
        return ""
    if sh["status"] == "closed":
        return f"\n        market-entry shadow (sold at {sh['entry']}): {sh['exit_reason']} → {sh['pips']:+.1f} pips = {sh['r']:+.2f}R = ${sh['usd']:+.2f}"
    s = sym(sh["pair"])
    px = s["bid"] if sh["side"] == "BUY" else s["ask"]
    pips = ((px - sh["entry"]) if sh["side"] == "BUY" else (sh["entry"] - px)) / s["pip"]
    return f"\n        market-entry shadow (entered at {sh['entry']}): still open, now {pips:+.1f} pips"


def line(t):
    return _line(t) + shadow_text(t)


def _line(t):
    s = sym(t["pair"])
    head = f"{t['id']} {t['side']} {t['pair']} @ {t['entry']:.{s['digits']}f} SL {t['sl']} TP {t['tp']}"
    if t["status"] in ("open", "pending"):
        head += f"\n        {outcome_money(t, s)}"
    if t["status"] == "open":
        px = s["bid"] if t["side"] == "BUY" else s["ask"]
        pips = ((px - t["entry"]) if t["side"] == "BUY" else (t["entry"] - px)) / s["pip"]
        return f"OPEN    {head} · now {pips:+.1f} pips (${pips * s['usd_per_pip']:+.2f}) · to SL {abs(px - t['sl']) / s['pip']:.1f} / to TP {abs(t['tp'] - px) / s['pip']:.1f} pips"
    if t["status"] == "pending":
        return f"PENDING {head} · expires {t['expires']}"
    if t["status"] == "expired":
        return f"EXPIRED {head} · {t['exit_reason']}"
    return f"CLOSED  {head} · {t['exit_reason']} at {t['exit_bar']}: {t['pips']:+.1f} pips = {t['r']:+.2f}R = ${t['usd']:+.2f}"


def cmd_check(_a):
    trades = load()
    for t in trades:
        update(t)
    save(trades)
    for t in trades[-15:]:
        print(line(t))
    if not trades:
        print("No paper trades yet.")


def cmd_close(a):
    trades = load()
    t = next((x for x in trades if x["id"] == a.id), None)
    if not t or t["status"] not in ("open", "pending"):
        raise SystemExit("No open paper trade with that id.")
    update(t)
    if t["status"] == "open":
        s = sym(t["pair"])
        settle(t, s["bid"] if t["side"] == "BUY" else s["ask"], "closed by hand", candles(data_dir(), t["pair"], "M15")[-1]["time"], s)
    elif t["status"] == "pending":
        t.update(status="expired", exit_reason="cancelled")
    save(trades)
    print(line(t))


def cmd_report(_a):
    trades = load()
    for t in trades:
        update(t)
    save(trades)
    sh = [t["shadow"] for t in trades if t.get("shadow", {}).get("status") == "closed"]
    if sh:
        print(f"Market-entry shadows (sell/buy at once instead of waiting): {len(sh)} closed · "
              f"win {100 * sum(x['pips'] > 0 for x in sh) / len(sh):.0f}% · avg {sum(x['r'] for x in sh) / len(sh):+.2f}R · "
              f"${sum(x['usd'] for x in sh):+.2f}")
    done = [t for t in trades if t["status"] == "closed"]
    print(f"Paper trades: {len(trades)} total · {len(done)} closed · "
          f"{sum(t['status'] == 'open' for t in trades)} open · {sum(t['status'] == 'pending' for t in trades)} pending · "
          f"{sum(t['status'] == 'expired' for t in trades)} expired")
    if not done:
        return
    wins = [t for t in done if t["pips"] > 0]
    print(f"Win rate {100 * len(wins) / len(done):.0f}% · avg {sum(t['r'] for t in done) / len(done):+.2f}R · "
          f"total {sum(t['pips'] for t in done):+.1f} pips = ${sum(t['usd'] for t in done):+.2f} at 0.01 lot")
    by = {}
    for t in done:
        f = t.get("features", {})
        for key, val in [("H4 ADX", "≥ 40" if (f.get("h4_adx") or 0) >= 40 else "< 40"),
                         ("aligned", f.get("aligned")), ("exit", t["exit_reason"].split(" (")[0].split(" before")[0])]:
            by.setdefault((key, val), []).append(t["r"])
    print("\nBy condition (avg R, count):")
    for (key, val), rs in sorted(by.items()):
        print(f"  {key} {val}: {sum(rs) / len(rs):+.2f}R ({len(rs)})")
    print("\n" + "\n".join(line(t) for t in done[-10:]))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open")
    o.add_argument("pair")
    o.add_argument("side", choices=["BUY", "SELL", "buy", "sell"])
    o.add_argument("--sl", type=float, required=True)
    o.add_argument("--tp", type=float, required=True)
    o.add_argument("--entry", type=float, help="limit price; omit for market")
    o.add_argument("--expires-h", type=float, default=6)
    o.add_argument("--why", default="")
    o.add_argument("--close-at", help='time exit, server time "YYYY.MM.DD HH:MM" (closes at that candle open)')
    sub.add_parser("check")
    sub.add_parser("report")
    c = sub.add_parser("close")
    c.add_argument("id")
    a = ap.parse_args()
    {"open": cmd_open, "check": cmd_check, "report": cmd_report, "close": cmd_close}[a.cmd](a)


if __name__ == "__main__":
    main()
