"""Hand ONE user-approved order to the JanusExecutor EA and wait for its answer.

Only run this after the user said "proceed" to this exact plan.

    python trading/place.py BUY EURUSD --lots 0.01 --entry 1.10020 --sl 1.09850 --tp 1.10360
    python trading/place.py CLOSE 12345678          # close an order Janus opened
    python trading/place.py STATUS                  # last results + open positions summary

The EA re-checks everything (allowed symbol, max lots, stop loss present, max risk %, one open
trade, price drift, 5-minute expiry) and may refuse. Its answer is printed.
"""

import argparse
import csv
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # ⚠ etc. on Windows consoles
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze import data_dir  # noqa: E402

ORDERS = data_dir() / "orders"
TICKET = ORDERS / "ticket.csv"
RESULTS = ORDERS / "results.csv"


def results() -> list[list[str]]:
    if not RESULTS.exists():
        return []
    with open(RESULTS, newline="", encoding="ascii", errors="ignore") as f:
        return [r for r in csv.reader(f) if r]


def send(line: str, tid: str, wait: float = 30) -> None:
    ORDERS.mkdir(parents=True, exist_ok=True)
    if TICKET.exists():
        sys.exit("A ticket is already waiting (is the JanusExecutor EA attached and running?). Not sending another.")
    before = len(results())
    tmp = TICKET.with_suffix(".tmp")
    tmp.write_text(line + "\n", encoding="ascii")
    tmp.replace(TICKET)  # atomic: the EA never reads a half-written ticket
    end = time.time() + wait
    while time.time() < end:
        time.sleep(0.5)
        new = [r for r in results()[before:] if len(r) > 1 and r[1] == tid]
        if new:
            r = new[-1]
            print(f"{r[2]}: {r[4]}" + (f" (order #{r[3]})" if r[3] not in ("", "0") else ""))
            return
    if TICKET.exists():
        TICKET.unlink()  # never leave a stale order behind
        sys.exit("No answer from the EA within 30 s, so the ticket was withdrawn. Is JanusExecutor attached "
                 "to a chart with AutoTrading on (smiley face)?")
    sys.exit("The EA took the ticket but no result was logged yet; check MT4's Experts tab.")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["BUY", "SELL", "CLOSE", "STATUS"], type=str.upper)
    ap.add_argument("target", nargs="?", help="symbol for BUY/SELL, order number for CLOSE")
    ap.add_argument("--lots", type=float)
    ap.add_argument("--entry", type=float)
    ap.add_argument("--sl", type=float)
    ap.add_argument("--tp", type=float)
    a = ap.parse_args()

    if a.action == "STATUS":
        hb = ORDERS / "heartbeat.csv"
        if hb.exists():
            rows = [r for r in csv.reader(open(hb, newline="", encoding="ascii", errors="ignore")) if r]
            utc = rows[1][0]
            try:
                age = (datetime.now(timezone.utc).replace(tzinfo=None)
                       - datetime.strptime(utc, "%Y.%m.%d %H:%M:%S")).total_seconds()
            except ValueError:
                age = None
            alive = age is not None and age < 60
            print(f"EA: {'alive' if alive else 'NOT RESPONDING'} (heartbeat {utc} UTC"
                  f"{f', {age:.0f}s ago' if age is not None else ''}) · AutoTrading {rows[1][1]} · "
                  f"watchdog {rows[1][2]} · balance {rows[1][3]} equity {rows[1][4]} {rows[1][5]}")
            trades = rows[3:]
            print("Open trades:" if trades else "Open trades: none")
            for t in trades:
                print(f"  #{t[0]} {t[2]} {t[3]} {t[1]} @ {t[4]}  SL {t[5]}  TP {t[6]}  P/L {float(t[7]):+.2f}"
                      f"{'' if t[8] == 'yes' else '  (opened by you, not Janus)'}"
                      f"{'  ⚠ NO STOP LOSS' if float(t[5]) == 0 else ''}")
        else:
            print("EA heartbeat not found: JanusExecutor isn't attached/running yet.")
        print("Recent EA results:")
        for r in results()[-8:]:
            print("  " + " | ".join(r))
        return
    tid = uuid.uuid4().hex[:8]
    if a.action == "CLOSE":
        if not a.target or not a.target.isdigit():
            sys.exit("CLOSE needs the order number.")
        send(f"{tid},CLOSE,{a.target}", tid)
        return
    if not (a.target and a.lots and a.entry and a.sl and a.tp):
        sys.exit("BUY/SELL need: SYMBOL --lots --entry --sl --tp (stop loss and target are required).")
    expires = (datetime.now(timezone.utc) + timedelta(minutes=5)).strftime("%Y.%m.%d %H:%M:%S")
    send(f"{tid},{a.target.upper()},{a.action},{a.lots},{a.entry},{a.sl},{a.tp},{expires}", tid)


if __name__ == "__main__":
    main()
