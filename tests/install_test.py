"""Phase 6 test: installer tools without installing anything.

    set JANUS_PORT=7879
    uv run python tests/install_test.py

Search/list are read-only; the install call uses a package id that doesn't exist; the
wizard view runs on the throwaway sandbox window.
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
    payload = json.dumps({"session_id": "install-test", "permission_mode": "auto",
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
                t = time.time()
                r = await c.call_tool(tool, args)
                d = data(r)
                return (("ERROR " + str(d)[:220]) if r.is_error else d), round(time.time() - t, 1)

            r, s = await call("winget_search", query="jq", limit=5)
            print(f"winget_search jq ({s}s):", [(x.get("name"), x.get("id"), x.get("version")) for x in r["results"]], "more:", r["more"])
            r, s = await call("winget_list", query="Git.Git")
            print(f"winget_list Git.Git ({s}s):", r["packages"])
            r, s = await call("winget_list", upgrades_only=True)
            print(f"winget_list upgrades ({s}s): {r['count']} packages, e.g.", [(x.get("id"), x.get("version"), x.get("available")) for x in r["packages"][:3]])
            r, s = await call("installed_apps", query="Python 3.12")
            r = [r] if isinstance(r, dict) else r
            print(f"installed_apps 'Python 3.12' ({s}s):", [(x["name"], x["version"], x["scope"]) for x in r][:3])
            r, s = await call("winget_install", id="Janus.NoSuchPackage.Test", scope="user", timeout=120)
            print(f"winget_install fake id ({s}s): code={r.get('exit_code')} result={r.get('result')!r}")
            r, s = await call("run_installer", path=r"C:\nope\setup.exe")
            print("run_installer missing file:", r)

            # wizard_view on the sandbox
            r, _ = await call("launch_app", target=PY, args=f'"{ROOT / "tests" / "sandbox.py"}"', wait_seconds=15)
            sb = [w for w in r.get("new_windows", []) if w["title"].startswith("Janus Sandbox")]
            if not sb:
                print("sandbox did not open")
                return
            h, title = str(sb[0]["handle"]), sb[0]["title"]
            try:
                v, s = await call("wizard_view", window=h)
                print(f"wizard_view sandbox ({s}s):")
                print("   text:", v["text"][:6])
                print("   buttons:", [(b["ref"], b["name"]) for b in v["buttons"]])
                print("   checkboxes:", [(b["name"], b["checked"]) for b in v["checkboxes"]])
                print("   choices:", [(b["name"], b["selected"]) for b in v["choices"]])
                print("   fields:", [(b["name"], b["value"]) for b in v["fields"]])
                print("   admin_prompt_open:", v["admin_prompt_open"])
            finally:
                import win32con
                import win32gui
                if win32gui.IsWindow(int(h)) and win32gui.GetWindowText(int(h)) == title:
                    win32gui.PostMessage(int(h), win32con.WM_CLOSE, 0, 0)
                    time.sleep(0.8)
                print("sandbox closed:", not win32gui.IsWindow(int(h)))


asyncio.run(main())
