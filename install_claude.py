"""Connect Claude Code to Janus: permission hook + skill (safe to run again).

    python install_claude.py             # hook (using this folder's .venv) + skill
    python install_claude.py --packaged  # hook using dist\\Janus\\janus-hook.exe instead
    python install_claude.py --remove    # take both out

Keeps every other setting and hook in ~/.claude/settings.json and makes a .bak copy first.
Also registers the MCP server if it isn't registered yet.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CLAUDE = Path.home() / ".claude"
SETTINGS = CLAUDE / "settings.json"
SKILLS = ["janus", "janus-trade"]  # folders under skill/ copied to ~/.claude/skills/
MATCHER = "mcp__janus__.*"


def hook_command(packaged: bool) -> str:
    if packaged:
        exe = ROOT / "dist" / "Janus" / "janus-hook.exe"
        if not exe.exists():
            sys.exit(f"{exe} not found. Build first: uv run pyinstaller janus.spec")
        return f'"{exe.as_posix()}"'
    py = (ROOT / ".venv" / "Scripts" / "python.exe").as_posix()
    return f'"{py}" "{(ROOT / "janus" / "hook.py").as_posix()}"'


def set_hook(remove: bool, packaged: bool) -> None:
    settings = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
    if SETTINGS.exists():
        shutil.copy2(SETTINGS, SETTINGS.with_suffix(".json.bak"))
    pre = settings.setdefault("hooks", {}).setdefault("PreToolUse", [])
    pre[:] = [e for e in pre if e.get("matcher") != MATCHER]
    if not remove:
        pre.append({"matcher": MATCHER,
                    "hooks": [{"type": "command", "command": hook_command(packaged), "timeout": 130}]})
    if not pre:
        del settings["hooks"]["PreToolUse"]
    if not settings["hooks"]:
        del settings["hooks"]
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    print(("Removed" if remove else "Installed") + f" the Janus hook in {SETTINGS}")


def set_skill(remove: bool) -> None:
    for name in SKILLS:
        dst = CLAUDE / "skills" / name
        if dst.exists():
            shutil.rmtree(dst)
        if not remove:
            shutil.copytree(ROOT / "skill" / name, dst)
        print(("Removed" if remove else "Installed") + f" the {name} skill in {dst}")


def register_mcp() -> None:
    claude = shutil.which("claude")
    if not claude:
        print("Claude Code CLI not found on PATH; register Janus yourself (see README).")
        return
    listed = subprocess.run([claude, "mcp", "get", "janus"], capture_output=True, text=True)
    if listed.returncode == 0:
        print("MCP server 'janus' is already registered.")
        return
    subprocess.run([claude, "mcp", "add", "--scope", "user", "--transport", "http",
                    "janus", "http://127.0.0.1:7878/mcp"], check=False)


def main() -> None:
    remove = "--remove" in sys.argv
    set_hook(remove, "--packaged" in sys.argv)
    set_skill(remove)
    if not remove:
        register_mcp()
    print("Done. Start a new Claude Code session to pick up the changes.")


if __name__ == "__main__":
    main()
