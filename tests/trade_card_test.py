"""Trade card test with a FAKE EA (never touches MT4).

    set JANUS_PORT=7879 & set JANUS_MT4_FILES=<temp dir> & python -m janus
    uv run python tests/trade_card_test.py <janus pid> <temp dir> <screenshot dir>
"""
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
PORT = os.environ.get("JANUS_PORT", "7879")
GPID, FAKE, SHOTS = int(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
orders = FAKE / "orders"
orders.mkdir(parents=True, exist_ok=True)
stop = threading.Event()


def fake_ea():
    """Heartbeat every second; answer each ticket with REJECTED (it's a fake)."""
    while not stop.is_set():
        now = datetime.now(timezone.utc).strftime("%Y.%m.%d %H:%M:%S")
        (orders / "heartbeat.csv").write_text(
            f"utc,autotrading,watchdog,balance,equity,currency\n{now},on,on,38.94,38.94,USD\n"
            "ticket,symbol,side,lots,open_price,sl,tp,profit,by_janus\n")
        t = orders / "ticket.csv"
        if t.exists():
            line = t.read_text().strip()
            t.unlink()
            tid = line.split(",")[0]
            with open(orders / "results.csv", "a") as f:
                f.write(f"{now},{tid},REJECTED,0,FAKE EA got: {line}\n")
        time.sleep(0.5)


def gate(tool):
    payload = json.dumps({"session_id": "trade-card-test", "permission_mode": "auto",
                          "tool_name": f"mcp__janus__{tool}", "cwd": "test", "tool_input": {}})
    subprocess.run([PY, str(ROOT / "janus" / "hook.py")], input=payload, capture_output=True, text=True,
                   env={**os.environ, "JANUS_PORT": PORT})


def click_card(label, delay=1.5, shot=None):
    def run():
        time.sleep(delay)
        sys.coinit_flags = 0
        from pywinauto import Desktop
        for w in Desktop(backend="uia").windows(process=GPID):
            btns = [b for b in w.descendants(control_type="Button") if b.window_text() == label]
            if btns:
                if shot:
                    import mss
                    from PIL import Image
                    r = w.rectangle()
                    with mss.MSS() as s:
                        g = s.grab({"left": r.left, "top": r.top, "width": r.width(), "height": r.height()})
                        Image.frombytes("RGB", g.size, g.rgb).save(shot)
                btns[0].invoke()
                return
        print("   card button not found:", label)
    threading.Thread(target=run).start()


async def main():
    threading.Thread(target=fake_ea, daemon=True).start()
    time.sleep(1.5)
    plan = dict(pair="GBPUSD", side="SELL", lots=0.01, entry=1.31906, sl=1.32058, tp=1.31612,
                risk_text="Risk 1.52 USD = 3.9% of 38.94",
                why="H4 down strong (ADX 51); H1 back at EMA20; M15 below EMA20; strong-USD theme",
                watch="H1 weak (ADX 16); supports 1.31833/1.31775; US retail sales 13:30 UTC")
    async with streamable_http_client(f"http://127.0.0.1:{PORT}/mcp") as st:
        async with ClientSession(st[0], st[1]) as c:
            await c.initialize()

            async def call(tool, **a):
                gate(tool)
                r = await c.call_tool(tool, a)
                return ("ERROR " + r.content[0].text[:150]) if r.is_error else json.loads(r.content[0].text)

            click_card("Don't trade", shot=SHOTS / "trade_card.png")
            print("1. card -> Don't trade :", await call("trade_propose", **plan))
            print("   ticket file left behind:", (orders / "ticket.csv").exists())
            click_card("Place trade")
            print("2. card -> Place trade :", await call("trade_propose", **plan))
            print("3. bad plan (no-stop side) :", await call("trade_propose", **{**plan, "sl": 1.30}))
            print("4. too many lots           :", await call("trade_propose", **{**plan, "lots": 0.5}))
    stop.set()


asyncio.run(main())
