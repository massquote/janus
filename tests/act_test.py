"""Phase 5 action test. Drives ONLY the sandbox window this test starts.

    set JANUS_PORT=7879  (a test copy of Janus, with the hook's auto mode)
    uv run python tests/act_test.py [--f10]

--f10 also presses F10 mid-action (needs the test copy to own F10, so your normal
Janus must be closed). The sandbox is closed at the end.
"""
import asyncio
import ctypes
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
for _ in range(60):
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", int(PORT))) == 0:
            break
    time.sleep(0.5)


def gate(tool):
    payload = json.dumps({"session_id": "act-test", "permission_mode": "auto",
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
            print("tool count:", len((await c.list_tools()).tools))

            async def call(tool, **args):
                gate(tool)
                r = await c.call_tool(tool, args)
                d = data(r)
                return ("ERROR " + str(d)[:220]) if r.is_error else d

            def find(res):
                return [res] if isinstance(res, dict) else (res if isinstance(res, list) else [])

            r = await call("launch_app", target=PY, args=f'"{ROOT / "tests" / "sandbox.py"}"', wait_seconds=15)
            sandbox = [w for w in r.get("new_windows", []) if w["title"].startswith("Janus Sandbox")]
            if not sandbox:
                print("sandbox did not open:", r)
                return
            h = str(sandbox[0]["handle"])
            title = sandbox[0]["title"]
            print(f"launch_app -> {title} (handle {h})")

            try:
                print("focus_window ->", (await call("focus_window", window=h))["focused"])
                name = find(await call("find_elements", window=h, name="Name", control_type="Edit"))[0]["ref"]
                notes = [e for e in find(await call("find_elements", window=h, name="Notes")) if e["type"] in ("Edit", "Document")][0]["ref"]
                print("set_text Name ->", await call("set_text", element=name, text="Sam"))
                print("read_text Name ->", repr((await call("read_text", element=name))["text"]))

                print("click_element Notes ->", (await call("click_element", element=notes))["how"])
                sample = "Hello from Janus ✓ — ünïcödé 日本\nline two\twith tab, symbols {}[]()+^%~ C:\\tmp"
                print("type_text (paste) ->", await call("type_text", text=sample, window=h))
                got = (await call("read_text", element=notes))["text"].replace("\r\n", "\n").replace("\r", "\n")
                print("   exact match:", got == sample, "" if got == sample else repr(got))
                print("type_text (keys) ->", await call("type_text", text=" ok", window=h, mode="keys"))
                got = (await call("read_text", element=notes))["text"].replace("\r\n", "\n").replace("\r", "\n")
                print("   ends with ' ok':", got.endswith(" ok"))
                print("press_keys ctrl+a, ctrl+c ->", await call("press_keys", keys="ctrl+a, ctrl+c", window=h))
                cb = await call("clipboard_get")
                print("   clipboard has the notes:", isinstance(cb, dict) and (cb.get("text") or "").startswith("Hello from Janus"))
                print("press_keys f10 ->", await call("press_keys", keys="f10"))

                hello = find(await call("find_elements", window=h, name="Say hello", control_type="Button"))[0]["ref"]
                print("click_element Say hello ->", (await call("click_element", element=hello))["how"])
                status = find(await call("find_elements", window=h, name="Status:"))
                print("   status:", status[0]["name"] if status else "?")
                check = find(await call("find_elements", window=h, name="Enable feature"))[0]["ref"]
                print("element_action toggle ->", await call("element_action", element=check, action="toggle"))
                banana = find(await call("find_elements", window=h, name="Banana"))[0]["ref"]
                print("element_action select Banana ->", (await call("element_action", element=banana, action="select"))["action"])
                status = find(await call("find_elements", window=h, name="Status:"))
                print("   status:", status[0]["name"] if status else "?")
                print("element_action bad ->", await call("element_action", element=banana, action="fly"))

                w = await call("window_action", window=h, action="resize", width=600, height=500)
                wa = w["window_after"]
                print("window_action resize ->", wa["width"], "x", wa["height"])
                cherry = find(await call("find_elements", window=h, name="Cherry"))[0]
                print("mouse_click Cherry ->", await call("mouse_click", x=cherry["x"] + 10, y=cherry["y"] + cherry["height"] // 2))
                status = find(await call("find_elements", window=h, name="Status:"))
                print("   status:", status[0]["name"] if status else "?")
                print("scroll ->", await call("scroll", x=wa["x"] + 100, y=wa["y"] + 200, amount=-2))
                print("minimize ->", (await call("window_action", window=h, action="minimize"))["window_after"]["minimized"])
                print("focus_window restores ->", (await call("focus_window", window=h))["focused"])
                print("run_powershell ->", await call("run_powershell", command="'ok'; 2+2", timeout=30))
                print("wait_for_window missing 2s ->", await call("wait_for_window", title="zz-no-such-window", timeout=2))
                print("wait_for_element Say hello ->", (await call("wait_for_element", window=h, name="Say hello", timeout=5))["found"])

                if "--f10" in sys.argv:
                    def press_f10():
                        time.sleep(1.0)
                        ctypes.windll.user32.keybd_event(0x79, 0, 0, 0)
                        ctypes.windll.user32.keybd_event(0x79, 0, 2, 0)
                    threading.Thread(target=press_f10).start()
                    t0 = time.time()
                    r = await call("type_text", text="x" * 200, window=h, mode="keys", interval_ms=40)
                    print(f"F10 mid-typing -> {r} after {time.time() - t0:.1f}s")
                    print("next call after F10 ->", await call("list_windows"))
            finally:
                import win32con
                import win32gui
                if win32gui.IsWindow(int(h)) and win32gui.GetWindowText(int(h)) == title:
                    win32gui.PostMessage(int(h), win32con.WM_CLOSE, 0, 0)
                    time.sleep(0.8)
                print("sandbox closed:", not win32gui.IsWindow(int(h)))


asyncio.run(main())
