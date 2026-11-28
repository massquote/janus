"""Claude Code PreToolUse hook for Janus tools (matcher: mcp__janus__.*).

Sends the call to Janus's permission gate and turns the answer into a hook decision:
  allow (you clicked Allow on the card)     -> permissionDecision "allow"
  defer (auto mode / allowed session)       -> no output, Claude Code's normal checks apply
  deny  (you clicked Deny, F10, busy, ...)  -> permissionDecision "deny" with the reason
If Janus isn't running, it prints nothing and the call fails on its own.

Standard library only, so it starts fast.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

PORT = os.environ.get("JANUS_PORT", "7878")
TOKEN_FILE = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Janus" / "token"
PREFIX = "mcp__janus__"


def decide(decision: str, reason: str) -> None:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": reason,
    }}))


def main() -> None:
    data = json.load(sys.stdin)
    tool = data.get("tool_name", "")
    if not tool.startswith(PREFIX):
        return
    detail = json.dumps(data.get("tool_input") or {}, ensure_ascii=False)
    body = json.dumps({
        "session_id": data.get("session_id", ""),
        "permission_mode": data.get("permission_mode", "default"),
        "tool": tool[len(PREFIX):],
        "cwd": data.get("cwd", ""),
        "detail": detail[:400],
    }).encode()
    try:
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return  # Janus has never run; nothing to gate
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT}/gate", data=body, method="POST",
        headers={"Content-Type": "application/json", "X-Janus-Token": token},
    )
    try:
        with urllib.request.urlopen(req, timeout=125) as resp:
            answer = json.load(resp)
    except (urllib.error.URLError, OSError, ValueError):
        return  # Janus not running: let the tool call fail by itself
    if answer.get("decision") == "allow":
        decide("allow", answer.get("reason", "Allowed in Janus"))
    elif answer.get("decision") == "deny":
        decide("deny", answer.get("reason", "Denied by Janus"))
    # "defer": print nothing


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a broken hook must never break the session
    sys.exit(0)
