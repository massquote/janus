"""Protected-app guard test, on the sandbox only.

Start a test copy that treats the sandbox (python.exe) as protected:
    set JANUS_PORT=7879 & set JANUS_PROTECTED_APPS=python.exe & python -m janus
    uv run python tests/guard_test.py
"""
import asyncio
import json
import os
import socket
import subprocess
import time
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
PORT = os.environ.get("JANUS_PORT", "7879")
for _ in range(60):
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", int(PORT))) == 0:
            break
    time.sleep(0.5)


def gate(tool):
    payload = json.dumps({"session_id": "guard-test", "permission_mode": "auto",
                          "tool_name": f"mcp__janus__{tool}", "cwd": "test", "tool_input": {}})
    subprocess.run([PY, str(ROOT / "janus" / "hook.py")], input=payload,
                   capture_output=True, text=True, env={**os.environ, "JANUS_PORT": PORT})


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
                return ("REFUSED " + str(d).split("PROTECTED_APP: ")[-1][:110]) if r.is_error else d

            def find(res):
                return [res] if isinstance(res, dict) else (res if isinstance(res, list) else [])

            r = await call("launch_app", target=PY, args=f'"{ROOT / "tests" / "sandbox.py"}"', wait_seconds=15)
            sb = [w for w in r.get("new_windows", []) if w["title"].startswith("Janus Sandbox")]
            h, title = str(sb[0]["handle"]), sb[0]["title"]
            try:
                await call("focus_window", window=h)
                buy = find(await call("find_elements", window=h, name="Buy"))[0]
                hello = find(await call("find_elements", window=h, name="Say hello", control_type="Button"))[0]
                print("read-only find of 'Buy' works:", buy["name"])
                print("click_element Buy        ->", await call("click_element", element=buy["ref"]))
                print("element_action invoke Buy ->", await call("element_action", element=buy["ref"], action="invoke"))
                print("mouse_click on Buy       ->", await call("mouse_click", x=buy["x"] + 20, y=buy["y"] + 10))
                print("mouse_drag in sandbox    ->", await call("mouse_drag", x1=buy["x"], y1=buy["y"], x2=buy["x"] + 30, y2=buy["y"]))
                print("press_keys f9            ->", await call("press_keys", keys="f9", window=h))
                print("click_element Say hello  ->", (await call("click_element", element=hello["ref"])).get("how", "?"), "(allowed: not a trading control)")
                print("press_keys tab           ->", (await call("press_keys", keys="tab", window=h)).get("pressed", "?"), "(allowed)")
                status = find(await call("find_elements", window=h, name="Status:"))
                print("status after all that    ->", status[0]["name"] if status else "?")
            finally:
                import win32con
                import win32gui
                if win32gui.IsWindow(int(h)) and win32gui.GetWindowText(int(h)) == title:
                    win32gui.PostMessage(int(h), win32con.WM_CLOSE, 0, 0)
                    time.sleep(0.8)
                print("sandbox closed:", not win32gui.IsWindow(int(h)))


asyncio.run(main())
