"""One-click trade confirmation: Claude proposes, the user clicks Place trade / Don't trade on
Janus's card, and only then Janus hands a one-time ticket to the JanusExecutor EA.

The EA re-checks everything (max lots, stop required, max risk, one open trade, price drift,
expiry). This module never trades without the user's click on the card.
"""

import csv
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError

from .. import audit

MAJORS = {"EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD"}
MAX_LOTS = 0.02


def files_dir() -> Path:
    if os.environ.get("JANUS_MT4_FILES"):
        return Path(os.environ["JANUS_MT4_FILES"])
    root = Path(os.environ["APPDATA"]) / "MetaQuotes" / "Terminal"
    for d in root.iterdir():
        origin = d / "origin.txt"
        if origin.exists() and "MetaTrader" in origin.read_text(encoding="utf-16", errors="ignore"):
            if (d / "MQL4" / "Files" / "janus").exists():
                return d / "MQL4" / "Files" / "janus"
    raise ToolError("MT4's janus files folder wasn't found (is JanusExport attached?).")


def _results(path: Path) -> list[list[str]]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="ascii", errors="ignore") as f:
        return [r for r in csv.reader(f) if r]


def _heartbeat_ok(orders: Path) -> tuple[bool, str]:
    hb = orders / "heartbeat.csv"
    if not hb.exists():
        return False, "the JanusExecutor EA isn't running (no heartbeat)"
    rows = _results(hb)
    try:
        age = (datetime.now(timezone.utc).replace(tzinfo=None)
               - datetime.strptime(rows[1][0], "%Y.%m.%d %H:%M:%S")).total_seconds()
    except (IndexError, ValueError):
        return False, "unreadable EA heartbeat"
    if age > 60:
        return False, f"the EA hasn't responded for {age:.0f}s (is MT4 running?)"
    if rows[1][1] != "on":
        return False, "AutoTrading is off in MT4"
    return True, ""


def _send(line: str, tid: str, wait: float = 30) -> dict:
    orders = files_dir() / "orders"
    orders.mkdir(parents=True, exist_ok=True)
    ticket, results = orders / "ticket.csv", orders / "results.csv"
    if ticket.exists():
        raise ToolError("Another ticket is still waiting for the EA; not sending a second one.")
    before = len(_results(results))
    tmp = ticket.with_suffix(".tmp")
    tmp.write_text(line + "\n", encoding="ascii")
    tmp.replace(ticket)
    end = time.time() + wait
    while time.time() < end:
        time.sleep(0.4)
        new = [r for r in _results(results)[before:] if len(r) > 1 and r[1] == tid]
        if new:
            r = new[-1]
            return {"status": r[2], "detail": r[4], "order": r[3]}
    if ticket.exists():
        ticket.unlink()
        return {"status": "NO_ANSWER", "detail": "the EA didn't answer within 30 s; ticket withdrawn, nothing placed"}
    return {"status": "UNKNOWN", "detail": "the EA took the ticket but logged no result; check MT4"}


def propose(hub, pair: str, side: str, lots: float, entry: float, sl: float, tp: float,
            risk_text: str, why: str, watch: str) -> dict:
    pair, side = pair.upper(), side.upper()
    if pair not in MAJORS:
        raise ToolError(f"{pair} isn't one of the allowed majors.")
    if side not in ("BUY", "SELL"):
        raise ToolError("side must be BUY or SELL.")
    if not (0 < lots <= MAX_LOTS):
        raise ToolError(f"lots must be between 0.01 and {MAX_LOTS}.")
    if not (sl > 0 and tp > 0) or (side == "BUY" and not sl < entry < tp) or (side == "SELL" and not tp < entry < sl):
        raise ToolError("Stop loss and take profit are required and must be on the correct sides of the entry.")
    ok, why_not = _heartbeat_ok(files_dir() / "orders")
    if not ok:
        raise ToolError(f"Can't place trades right now: {why_not}.")

    plan = (f"{side} {pair}  {lots:.2f} lots\n"
            f"Entry  ~{entry}\nStop    {sl}\nTarget  {tp}\n{risk_text}\n\nWhy: {why}\n\nWatch: {watch}")
    if not hub.trade_confirm(f"Trade plan: {side} {pair}", plan, "Place trade", "Don't trade"):
        audit.record("trade_declined", pair=pair, side=side)
        return {"placed": False, "reason": "The user clicked Don't trade (or didn't answer in time). Nothing was sent."}

    tid = uuid.uuid4().hex[:8]
    expires = (datetime.now(timezone.utc) + timedelta(minutes=5)).strftime("%Y.%m.%d %H:%M:%S")
    res = _send(f"{tid},{pair},{side},{lots},{entry},{sl},{tp},{expires}", tid)
    audit.record("trade_sent", pair=pair, side=side, lots=lots, entry=entry, sl=sl, tp=tp, result=res)
    hub.notify.emit(f"Trade {res['status']}", res["detail"][:200])
    return {"placed": res["status"] == "FILLED", **res}


def close(hub, order: int, reason: str) -> dict:
    """Closing only reduces risk, so (at the user's request) there is no confirmation card.
    The EA still only closes orders Janus opened."""
    ok, why_not = _heartbeat_ok(files_dir() / "orders")
    if not ok:
        raise ToolError(f"Can't close through the EA right now: {why_not}. Close it in MT4 by hand.")
    audit.record("close_requested", order=order, reason=reason)
    tid = uuid.uuid4().hex[:8]
    res = _send(f"{tid},CLOSE,{order}", tid)
    audit.record("close_sent", order=order, result=res)
    hub.notify.emit(f"Close {res['status']}", res["detail"][:200])
    return {"closed": res["status"] == "CLOSED", **res}
