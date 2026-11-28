"""Tiny Janus client for scripts and sessions without the MCP tools loaded.

    python trading/janus_cli.py <tool> '<json args>'      e.g.  janus_cli.py get_ui_tree '{"window": "Fusion"}'

Goes through the permission hook exactly like Claude Code (session id from JANUS_SESSION,
mode from JANUS_MODE, default "auto"). Screenshots are saved to JANUS_SHOT_DIR (or cwd).
"""

import asyncio
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
PORT = os.environ.get("JANUS_PORT", "7878")
HOOK = ROOT / "dist" / "Janus" / "janus-hook.exe"


def gate(tool: str, args: dict) -> str:
    payload = json.dumps({"session_id": os.environ.get("JANUS_SESSION", "janus-cli"),
                          "permission_mode": os.environ.get("JANUS_MODE", "auto"),
                          "tool_name": f"mcp__janus__{tool}", "cwd": os.getcwd(), "tool_input": args})
    cmd = [str(HOOK)] if HOOK.exists() else [sys.executable, str(ROOT / "janus" / "hook.py")]
    out = subprocess.run(cmd, input=payload, capture_output=True, text=True,
                         env={**os.environ, "JANUS_PORT": PORT}).stdout.strip()
    return out


async def call(tool: str, args: dict):
    verdict = gate(tool, args)
    if '"deny"' in verdict:
        print("DENIED by gate:", json.loads(verdict)["hookSpecificOutput"]["permissionDecisionReason"])
        return
    async with streamable_http_client(f"http://127.0.0.1:{PORT}/mcp") as st:
        async with ClientSession(st[0], st[1]) as c:
            await c.initialize()
            r = await c.call_tool(tool, args)
            if r.is_error:
                print("ERROR:", r.content[0].text)
                return
            texts = []
            for i, b in enumerate(r.content):
                if getattr(b, "type", "") == "image":
                    p = Path(os.environ.get("JANUS_SHOT_DIR", ".")) / f"{tool}_{i}.jpg"
                    p.write_bytes(base64.b64decode(b.data))
                    print(f"[image saved: {p}]")
                else:
                    texts.append(b.text)
            if not texts:
                return
            try:  # a list result arrives as one block per item: print it as one JSON array
                items = [json.loads(t) for t in texts]
                print(json.dumps(items if len(items) > 1 or tool in ("find_elements", "list_windows") else items[0], indent=1))
            except ValueError:
                print("\n".join(texts))


if __name__ == "__main__":
    asyncio.run(call(sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}))
