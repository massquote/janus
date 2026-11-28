"""Smoke test: connect to a running Janus the way Claude Code does and call a tool.

    uv run python tests/smoke_client.py                 # janus_status
    uv run python tests/smoke_client.py list_windows    # any tool by name

Set JANUS_PORT to target a copy on another port.
"""

import asyncio
import json
import os
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

URL = f"http://127.0.0.1:{os.environ.get('JANUS_PORT', '7878')}/mcp"
TOOL = sys.argv[1] if len(sys.argv) > 1 else "janus_status"


async def main() -> None:
    async with streamable_http_client(URL) as streams:
        read, write = streams[0], streams[1]
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("tools:", [t.name for t in tools.tools])
            result = await session.call_tool(TOOL, {})
            print("error:" if result.is_error else "ok:", end=" ")
            for block in result.content:
                text = getattr(block, "text", "")
                try:
                    print(json.dumps(json.loads(text), indent=2)[:1500])
                except ValueError:
                    print(text[:1500])


asyncio.run(main())
