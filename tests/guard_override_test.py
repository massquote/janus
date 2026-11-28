"""Guard override test (sandbox only): blocked action -> card -> Deny / Allow once / Allow 2 minutes.

    set JANUS_PORT=7879 & set JANUS_PROTECTED_APPS=python.exe & python -m janus
    uv run python tests/guard_override_test.py <pid of that Janus copy>
"""
import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
PORT = os.environ.get("JANUS_PORT", "7879")
JANUS_PID = int(sys.argv[1])
for _ in range(60):
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", int(PORT))) == 0:
            break
    time.sleep(0.5)


def gate(tool):
    payload = json.dumps({"session_id": "override-test", "permission_mode": "auto",
                          "tool_name": f"mcp__janus__{tool}", "cwd": "test", "tool_input": {}})
    subprocess.run([PY, str(ROOT / "janus" / "hook.py")], input=payload,
                   capture_output=True, text=True, env={**os.environ, "JANUS_PORT": PORT})


def answer_card(label, delay=1.5):
    """Click a button on Janus's own card (in the Janus test process), like the user would."""
    def run():
        time.sleep(delay)
        import sys as _s
        _s.coinit_flags = 0
        from pywinauto import Desktop
        for w in Desktop(backend="uia").windows(process=JANUS_PID):
            for b in w.descendants(control_type="Button"):
                if b.window_text() == label:
                    b.invoke()
                    return
        print("   (card button not found:", label, ")")
    t = threading.Thread(target=run)
    t.start()
    return t


def data(r):
    items = []
    for b in r.content:
        try:
            items.append(json.loads(b.text))
        except Exception:
            items.append(getattr(b, "text", "?"))
    return items[0] if len(items) == 1 else items


async def main():
    async with streamable_http_client(f"http://127.0.0.1:{PORT}/mcp") as st:
        async with ClientSession(st[0], st[1]) as c:
            await c.initialize()

            async def call(tool, **args):
                gate(tool)
                r = await c.call_tool(tool, args)
                d = data(r)
                return ("REFUSED: " + str(d).split("PROTECTED_APP: ")[-1][:90]) if r.is_error else d

            def find(res):
                return [res] if isinstance(res, dict) else (res if isinstance(res, list) else [])

            async def status(h):
                s = find(await call("find_elements", window=h, name="Status:"))
                return s[0]["name"] if s else "?"

            r = await call("launch_app", target=PY, args=f'"{ROOT / "tests" / "sandbox.py"}"', wait_seconds=15)
            sb = [w for w in r.get("new_windows", []) if w["title"].startswith("Janus Sandbox")]
            h, title = str(sb[0]["handle"]), sb[0]["title"]
            try:
                buy = find(await call("find_elements", window=h, name="Buy"))[0]["ref"]

                answer_card("Deny")
                print("1. click Buy, card -> Deny        :", await call("click_element", element=buy))
                print("   status:", await status(h))

                answer_card("Allow once")
                r = await call("click_element", element=buy)
                print("2. click Buy, card -> Allow once  :", r.get("how") if isinstance(r, dict) else r)
                print("   status:", await status(h))

                t0 = time.time()
                answer_card("Deny", delay=1.0)
                r = await call("element_action", element=buy, action="invoke")
                print(f"3. again right after (asks again?) : {'asked, denied' if 'REFUSED' in str(r) and time.time() - t0 > 0.8 else r}")

                answer_card("Allow 2 minutes")
                r = await call("click_element", element=buy)
                print("4. click Buy, card -> Allow 2 min : ", r.get("how") if isinstance(r, dict) else r)
                t0 = time.time()
                r = await call("element_action", element=buy, action="invoke")
                print(f"5. within 2 min (no card expected) : {r.get('action') if isinstance(r, dict) else r} in {time.time() - t0:.1f}s")
            finally:
                import win32con
                import win32gui
                if win32gui.IsWindow(int(h)) and win32gui.GetWindowText(int(h)) == title:
                    win32gui.PostMessage(int(h), win32con.WM_CLOSE, 0, 0)
                    time.sleep(0.8)
                print("sandbox closed:", not win32gui.IsWindow(int(h)))


asyncio.run(main())
