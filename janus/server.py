"""MCP server: the tools Claude Code sessions can call, plus the /gate endpoint the hook uses."""

import functools
import hmac
import json
import logging
import os
import platform
import time

import anyio
from mcp.server.mcpserver import Image, MCPServer
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import __version__, audit, remote
from .config import HOST, KILL_KEY, LOG_DIR, MCP_PATH, PORT, READER_EXTENSION_ID, get_token
from .state import GateError

STARTED = time.time()
log = logging.getLogger("janus.server")
hub = None  # set by attach(); the Qt Hub shared with the overlay and F10 thread
TOKEN = get_token()

mcp = MCPServer(
    "janus",
    version=__version__,
    instructions=(
        "Janus controls the user's Windows desktop. Call janus_status first. "
        f"The user can press {KILL_KEY} at any time to stop you; if a tool fails with "
        "STOPPED_BY_USER, stop and ask the user before trying again. If it fails with BUSY, "
        "another session is driving; wait and retry. Before your first keyboard/mouse action "
        "Janus asks the user on a card whether you may take over their keyboard and mouse; "
        "where you can, call need_user first to say what you're about to do. If a tool fails "
        "with TAKEOVER_DECLINED, stop and ask the user in chat; don't retry. Prefer the CLI "
        "when it can do the job; use Janus for GUI work the CLI can't reach."
    ),
)


def attach(h) -> None:
    global hub
    hub = h
    from .engine import guard

    guard.set_approver(h.guard_override)


# ---------------- permission gate endpoint (called by hook.py) ----------------
@mcp.custom_route("/gate", methods=["POST"], include_in_schema=False)
async def gate(request: Request) -> JSONResponse:
    if not hmac.compare_digest(request.headers.get("x-janus-token", ""), TOKEN):
        return JSONResponse({"decision": "deny", "reason": "Bad Janus token"}, status_code=403)
    if hub is None:
        return JSONResponse({"decision": "deny", "reason": "Janus is starting up"})
    body = await request.json()
    decision, reason = await anyio.to_thread.run_sync(
        hub.gate,
        str(body.get("session_id", "")),
        str(body.get("permission_mode", "default")),
        str(body.get("tool", "")),
        str(body.get("cwd", "")),
        str(body.get("detail", "")),
    )
    return JSONResponse({"decision": decision, "reason": reason})


# ---------------- read aloud (called by the Janus Reader Chrome extension) ----------------
READER_ORIGIN = f"chrome-extension://{READER_EXTENSION_ID}"


def _reader_or_error(request: Request):
    """The Reader, or the error response. Only the extension may call: Chrome sets the Origin
    header itself, so a web page can't pretend to be it."""
    if request.headers.get("origin", "") != READER_ORIGIN:
        return None, JSONResponse({"ok": False, "error": "Only the Janus Reader extension"},
                                  status_code=403)
    reader = getattr(hub, "reader", None)
    if reader is None:
        return None, JSONResponse({"ok": False, "error": "Reading aloud is not available"},
                                  status_code=503)
    return reader, None


@mcp.custom_route("/reader/speak", methods=["POST"], include_in_schema=False)
async def reader_speak(request: Request) -> JSONResponse:
    reader, err = _reader_or_error(request)
    if err:
        return err
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"ok": False, "error": "Expected JSON"}, status_code=400)
    chunks = body.get("chunks") if isinstance(body, dict) else None
    if not isinstance(chunks, list):
        return JSONResponse({"ok": False, "error": "chunks must be a list"}, status_code=400)
    title = str(body.get("title", ""))[:200]
    parts = reader.speak(chunks, title)
    audit.record("reader_speak", title=title, parts=parts, mode=str(body.get("mode", ""))[:20])
    return JSONResponse({"ok": parts > 0, "queued": parts, **reader.status()})


@mcp.custom_route("/reader/stop", methods=["POST"], include_in_schema=False)
async def reader_stop(request: Request) -> JSONResponse:
    reader, err = _reader_or_error(request)
    if err:
        return err
    reader.stop()
    audit.record("reader_stop", by="chrome")
    return JSONResponse({"ok": True})


async def _reader_pause_call(request: Request, action: str) -> JSONResponse:
    """pause / resume / toggle. Answers with the state the reading will be in."""
    reader, err = _reader_or_error(request)
    if err:
        return err
    before = reader.state()
    if action == "toggle":
        after = reader.toggle()
    elif action == "pause":
        reader.pause()
        after = "idle" if before == "idle" else "paused"
    else:
        reader.resume()
        after = "idle" if before == "idle" else "reading"
    audit.record(f"reader_{action}", by="chrome", before=before, after=after)
    return JSONResponse({"ok": True, "state": after})


@mcp.custom_route("/reader/pause", methods=["POST"], include_in_schema=False)
async def reader_pause(request: Request) -> JSONResponse:
    return await _reader_pause_call(request, "pause")


@mcp.custom_route("/reader/resume", methods=["POST"], include_in_schema=False)
async def reader_resume(request: Request) -> JSONResponse:
    return await _reader_pause_call(request, "resume")


@mcp.custom_route("/reader/toggle", methods=["POST"], include_in_schema=False)
async def reader_toggle(request: Request) -> JSONResponse:
    """What the extension's "Pause / resume reading" item and Alt+Shift+. call."""
    return await _reader_pause_call(request, "toggle")


@mcp.custom_route("/reader/status", methods=["POST"], include_in_schema=False)
async def reader_status(request: Request) -> JSONResponse:
    reader, err = _reader_or_error(request)
    if err:
        return err
    return JSONResponse({"ok": True, **reader.status()})


# ---------------- Meet notes (the same extension's meet.js, on meet.google.com) ----------------
@mcp.custom_route("/meet/update", methods=["POST"], include_in_schema=False)
async def meet_update(request: Request) -> JSONResponse:
    """The caption blocks Meet shows (speaker + text), sent about once a second while in a call."""
    if request.headers.get("origin", "") != READER_ORIGIN:
        return JSONResponse({"ok": False, "error": "Only the Janus Reader extension"},
                            status_code=403)
    meetings = getattr(hub, "meetings", None)
    if meetings is None:
        return JSONResponse({"ok": False, "error": "Meet notes are not available"}, status_code=503)
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"ok": False, "error": "Expected JSON"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "Expected a JSON object"}, status_code=400)
    return JSONResponse(await anyio.to_thread.run_sync(meetings.update, body))


# ---------------- Watch with me (the same extension's watch.js, on YouTube) ----------------
@mcp.custom_route("/watch/page", methods=["POST"], include_in_schema=False)
async def watch_page(request: Request) -> JSONResponse:
    """A YouTube page with a video: its tab, the video's time and the captions on screen. Janus
    answers whether it is the video being watched (cube → Watch with me)."""
    if request.headers.get("origin", "") != READER_ORIGIN:
        return JSONResponse({"ok": False, "error": "Only the Janus Reader extension"},
                            status_code=403)
    watch = getattr(hub, "watch", None)
    if watch is None:
        return JSONResponse({"ok": False, "error": "Watch with me is not available"},
                            status_code=503)
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"ok": False, "error": "Expected JSON"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "Expected a JSON object"}, status_code=400)
    return JSONResponse(await anyio.to_thread.run_sync(watch.page, body))


# ---------------- tools ----------------
def tracked(fn):
    """Check the gate's ticket (or F10), light up the cube while the tool runs, log it."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if remote.is_remote():  # came through the tunnel with the remote token (remote.RemoteGate)
            if hub is None:
                raise GateError("Janus is starting up")
            detail = json.dumps(kwargs, ensure_ascii=False, default=str)[:400]
            hub.begin_remote(fn.__name__, detail)  # STOPPED_BY_USER / BUSY / TAKEOVER_DECLINED
            audit.record(fn.__name__, args=kwargs, remote=True)
        else:
            if hub is not None:
                hub.begin(fn.__name__)  # raises STOPPED_BY_USER / NOT_APPROVED
            audit.record(fn.__name__, args=kwargs)
        try:
            return fn(*args, **kwargs)
        finally:
            if hub is not None:
                hub.end()

    return wrapper


def _uac_open() -> bool:
    from .engine.act import uac_pending

    return uac_pending()


@mcp.tool()
@tracked
def janus_status() -> dict:
    """Check that Janus is running, whether the user has stopped it, and what it can do."""
    stopped = bool(hub and hub.stopped)
    lease = hub.lease_info() if hub is not None else None
    return {
        "running": True,
        "version": __version__,
        "pid": os.getpid(),
        "uptime_seconds": round(time.time() - STARTED),
        "machine": platform.node(),
        "windows": platform.version(),
        "kill_switch": KILL_KEY,
        "state": "stopped_by_user" if stopped else "ready",
        "log_dir": str(LOG_DIR),
        # Grows phase by phase; see PLAN.html.
        "capabilities": ["see", "act", "install"],
        "admin_prompt_open": _uac_open(),
        # Keyboard/mouse tools need the user's "Continue" on Janus's takeover card first.
        "takeover": {
            "ask_before_takeover": bool(hub and hub.ask_before_takeover),
            "lease_active": lease is not None,
            "lease_project": lease["project"] if lease else "",
        },
        **_remote_status(),
    }


def _remote_status() -> dict:
    """What a remote caller (through the tunnel) needs to know; nothing extra for local callers."""
    if not remote.is_remote():
        return {"connection": "local"}
    ra = getattr(hub, "remote", None)
    unattended = bool(ra and ra.unattended_now())
    taken_back = bool(ra and ra.taken_back)
    return {
        "connection": "remote",
        "remote": {
            "unattended": unattended,
            "keyboard_mouse_taken_back": taken_back,
            **({"taken_back_note": (
                "Someone at the remote PC took back control of its keyboard and mouse. Input "
                "tools are refused until it is re-enabled at that PC (Janus cube menu → Remote "
                "access → Allow remote control again). Look-only tools work."
            )} if taken_back else {}),
            "local_only_tools": ["trade_propose", "trade_close", "mt4_setup"],
            "note": (
                "You are controlling the user's REMOTE PC through Janus remote access; usually "
                "nobody sits in front of it. "
                + ("Keyboard/mouse takeover there is pre-approved (unattended mode), so before "
                   "you take over, ask the user on their MAIN PC with the need_user tool of the "
                   "local Janus server (in Claude Code: mcp__janus__need_user). "
                   if unattended else
                   "Keyboard/mouse takeover shows the Continue card on the REMOTE screen; if "
                   "nobody is there it times out with TAKEOVER_DECLINED. ")
                + "need_user on this server shows its card on the remote screen, not the main "
                "PC. Windows admin (UAC) prompts there can't be clicked by automation; a locked "
                "or sleeping remote desktop can't be automated."
            ),
        },
    }


READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False)


@mcp.tool(annotations=READ_ONLY)
@tracked
def list_windows() -> list[dict]:
    """List the visible top-level windows: handle, title, app, process id, position, and state."""
    from .engine import windows

    return windows.visible_windows()


@mcp.tool(annotations=READ_ONLY)
@tracked
def screen_info() -> dict:
    """Monitors (position and size), display scaling, mouse position and the window in front."""
    from .engine import see

    return see.screen_info()


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@tracked
def screenshot(window: str = "", monitor: int = 1, max_width: int = 1280) -> list:
    """Take a screenshot of one window, or of a whole monitor when `window` is empty.

    A window is captured even when other windows cover it. The image is scaled down to
    max_width pixels; the returned text gives the mapping back to screen coordinates.
    monitor: 1 = main monitor, 2.. = others, 0 = all monitors together.
    window: a handle from list_windows, a title (or part of one), or an app name like
    'notepad.exe'. Empty means the window in front.
    """
    from .engine import see

    data, m = see.screenshot(window or None, monitor, max_width)
    note = (
        f"Screenshot of {m['label']}. Screen area: x={m['screen_x']}, y={m['screen_y']}, "
        f"{m['screen_width']}x{m['screen_height']}. Image: {m['image_width']}x{m['image_height']} "
        f"(scale {m['scale']}). Screen point = (screen_x + image_x / scale, "
        f"screen_y + image_y / scale). Prefer get_ui_tree/find_elements over pixel positions."
    )
    return [note, Image(data=data, format="jpeg")]


@mcp.tool(annotations=READ_ONLY, structured_output=False)
@tracked
def get_ui_tree(window: str = "", max_depth: int = 6, max_nodes: int = 250) -> str:
    """Outline of a window's controls (buttons, fields, menus, lists, text) as indented lines.

    Each line starts with a reference like [e12] that later tools accept. Unnamed layout
    containers are flattened. References stay valid while the control exists.
    window: a handle from list_windows, a title (or part of one), or an app name like
    'notepad.exe'. Empty means the window in front.
    """
    from .engine import see

    return see.ui_tree(window or None, max_depth, max_nodes)


@mcp.tool(annotations=READ_ONLY)
@tracked
def find_elements(window: str = "", name: str = "", control_type: str = "",
                  automation_id: str = "", limit: int = 30) -> list[dict]:
    """Search a window for controls. name matches part of the label (case-insensitive);
    control_type is a UI Automation type like Button, Edit, MenuItem, ListItem, CheckBox,
    ComboBox, Hyperlink, TabItem, Text; automation_id matches exactly. Returns references.
    window: a handle from list_windows, a title (or part of one), or an app name like
    'notepad.exe'. Empty means the window in front.
    """
    from .engine import see

    return see.find_elements(window or None, name, control_type, automation_id, limit)


@mcp.tool(annotations=READ_ONLY)
@tracked
def read_text(window: str = "", element: str = "", max_chars: int = 8000) -> dict:
    """Read the text or value of an element (by reference, e.g. 'e12') or of a whole window.
    window: a handle from list_windows, a title (or part of one), or an app name like
    'notepad.exe'. Empty means the window in front.
    """
    from .engine import see

    return see.read_text(window or None, element, max_chars)




# ================================================================ actions (phase 5)
ACTS = ToolAnnotations(readOnlyHint=False, destructiveHint=False)
RISKY = ToolAnnotations(readOnlyHint=False, destructiveHint=True)


def _should_stop() -> bool:
    return bool(hub and hub.cancel.is_set())


def _input_stop() -> bool:
    """For tools that type or click: F10, or the keyboard-and-mouse lease ended (Take back control)."""
    return bool(hub and (hub.cancel.is_set() or hub.input_cancel.is_set()))


@mcp.tool(annotations=ACTS)
@tracked
def focus_window(window: str) -> dict:
    """Bring a window to the front (restoring it if minimized).

    window: a handle from list_windows, a title (or part of one), or an app name."""
    from .engine import act

    return act.focus_window(window)


@mcp.tool(annotations=RISKY)
@tracked
def window_action(window: str, action: str, x: int | None = None, y: int | None = None,
                  width: int | None = None, height: int | None = None) -> dict:
    """minimize, maximize, restore, close, move (x, y) or resize (width, height) a window.
    close asks the app politely, like clicking X; it may show a save prompt.

    window: a handle from list_windows, a title (or part of one), or an app name."""
    from .engine import act

    return act.window_action(window, action, x, y, width, height)


@mcp.tool(annotations=ACTS)
@tracked
def wait_for_window(title: str, timeout: float = 20, gone: bool = False) -> dict:
    """Wait until a window whose title contains `title` appears (or disappears with gone=True).
    Also reports whether a Windows admin (UAC) prompt is open; only the user can answer those."""
    from .engine import act

    return act.wait_for_window(title, min(timeout, 300), gone, _should_stop)


@mcp.tool(annotations=ACTS)
@tracked
def click_element(element: str, button: str = "left", double: bool = False,
                  method: str = "auto") -> dict:
    """Click an element by reference (e.g. 'e12' from get_ui_tree/find_elements).
    method: auto (press buttons/menu items directly, mouse otherwise), invoke, or mouse."""
    from .engine import act

    return act.click_element(element, button, double, method)


@mcp.tool(annotations=ACTS)
@tracked
def element_action(element: str, action: str) -> dict:
    """Do something to an element without the mouse: invoke, toggle (checkboxes), select
    (list/tab items, radio buttons), expand, collapse (tree items, combo boxes), focus,
    scroll_into_view. Some apps don't react to select/toggle like a real click; if nothing
    changes, use click_element instead."""
    from .engine import act

    return act.element_action(element, action)


@mcp.tool(annotations=ACTS)
@tracked
def set_text(element: str, text: str) -> dict:
    """Replace the text in a field (by reference). Sets the value directly when the field
    allows it, otherwise clicks it, selects all and types."""
    from .engine import act

    return act.set_text(element, text, _input_stop)


@mcp.tool(annotations=ACTS)
@tracked
def wait_for_element(window: str = "", name: str = "", control_type: str = "",
                     timeout: float = 20) -> dict:
    """Wait until a control appears in a window (e.g. an installer's 'Next' or 'Finish' button).
    Returns its reference.

    window: a handle from list_windows, a title (or part of one), or an app name."""
    from .engine import act

    return act.wait_for_element(window or None, name, control_type, min(timeout, 300), _should_stop)


@mcp.tool(annotations=ACTS)
@tracked
def type_text(text: str, window: str = "", mode: str = "auto", interval_ms: int = 25) -> dict:
    """Type text into whatever has keyboard focus (any language).
    mode: auto (paste anything longer than 3 characters, keystrokes for short text),
    paste (clipboard + Ctrl+V, then your clipboard text is restored), or keys (one keystroke
    per character; use for password fields and apps that block paste; newlines press Enter).
    Give `window` to bring that window to the front first."""
    from .engine import act, inputs_send

    target = _input_target(window)
    _guard_keys(typing=True)
    if mode == "paste" or (mode == "auto" and len(text) > 3):
        if _input_stop():
            return {"typed_characters": 0, "of": len(text), "stopped": True}
        inputs_send.paste_text(text)
        return {"typed_characters": len(text), "how": "paste", "into": target}
    n = inputs_send.type_text(text, max(20, interval_ms) / 1000, _input_stop)
    return {"typed_characters": n, "of": len(text), "how": "keys", "into": target,
            "stopped": n < len(text) and _input_stop()}


def _guard_keys(keys: str = "", typing: bool = False) -> None:
    import win32gui

    from .engine import guard

    guard.check_keys(win32gui.GetForegroundWindow(), keys, typing)


def _input_target(window: str) -> str:
    """Focus `window` if given and refuse to send input anywhere else.
    Returns the title of the window that will receive the input."""
    import win32gui

    from .engine import act, windows

    if window:
        res = act.focus_window(window)
        if not res["focused"]:
            raise GateError(
                f'Could not bring "{res["window"]["title"]}" to the front, so no input was sent '
                "(it would have gone to another window). Try focus_window, or click into it first."
            )
        return res["window"]["title"]
    fg = win32gui.GetForegroundWindow()
    return windows.resolve(fg)["title"] if fg else "(no window in front)"


@mcp.tool(annotations=ACTS)
@tracked
def press_keys(keys: str, window: str = "") -> dict:
    """Press keys or shortcuts: 'ctrl+s', 'alt+f4', 'win+r', 'enter', or a sequence
    'ctrl+a, delete, tab'. Give `window` to bring that window to the front first.
    F10 is reserved for Janus's kill switch."""
    from .engine import inputs_send

    target = _input_target(window)
    _guard_keys(keys)
    return {"pressed": inputs_send.press_keys(keys, _input_stop), "into": target}


@mcp.tool(annotations=ACTS)
@tracked
def mouse_click(x: int, y: int, button: str = "left", clicks: int = 1) -> dict:
    """Click at a screen position (use screenshot's mapping or element positions)."""
    from .engine import guard, inputs_send

    guard.check_point(x, y)
    inputs_send.click(x, y, button, clicks)
    return {"clicked": [x, y], "button": button, "clicks": clicks}


@mcp.tool(annotations=ACTS)
@tracked
def mouse_drag(x1: int, y1: int, x2: int, y2: int, button: str = "left",
               duration_ms: int = 400) -> dict:
    """Press at (x1, y1), move to (x2, y2), release. For sliders, selections, drag-and-drop."""
    from .engine import guard, inputs_send

    guard.check_point(x1, y1)
    guard.check_point(x2, y2)
    inputs_send.drag(x1, y1, x2, y2, button, max(50, duration_ms) / 1000, _input_stop)
    return {"dragged": [[x1, y1], [x2, y2]]}


@mcp.tool(annotations=ACTS)
@tracked
def scroll(x: int, y: int, amount: int = -3, horizontal: bool = False) -> dict:
    """Scroll the mouse wheel over (x, y). Negative = down (or left), positive = up (or right)."""
    from .engine import inputs_send

    inputs_send.scroll(x, y, amount, horizontal)
    return {"scrolled": amount, "at": [x, y]}


@mcp.tool(annotations=RISKY)
@tracked
def launch_app(target: str, args: str = "", wait_seconds: float = 10) -> dict:
    """Start a program or open something with Windows: an exe on PATH ('notepad'), a full path,
    a document, a URL, or a settings page ('ms-settings:display'). Waits for its window and
    returns it. Reports when a Windows admin (UAC) prompt opened.
    URLs, HTML files and chrome.exe always open in the configured Chrome profile (chrome_profile
    setting), never another one."""
    from .engine import act

    return act.launch_app(target, args, min(wait_seconds, 120), _input_stop)


@mcp.tool(annotations=ACTS)
@tracked
def open_path(path: str, select: bool = False) -> dict:
    """Open a folder in File Explorer or a file in its default app (HTML files: Chrome, in the
    configured profile). select=True opens Explorer with the file highlighted instead."""
    from .engine import act

    return act.open_path(path, select)


@mcp.tool(annotations=RISKY)
@tracked
def run_powershell(command: str, timeout: float = 60, cwd: str = "") -> dict:
    """Run a PowerShell command as the user (not admin) and return its output.
    F10 kills it. Prefer your own shell tool for plain CLI work; use this when the command
    must run on this desktop session (e.g. it opens windows)."""
    from .engine import act

    return act.run_powershell(command, min(timeout, 1800), cwd, _input_stop)


@mcp.tool(annotations=READ_ONLY)
@tracked
def clipboard_get() -> dict:
    """Read text from the Windows clipboard."""
    from .engine import act

    return act.clipboard_get()


@mcp.tool(annotations=ACTS)
@tracked
def clipboard_set(text: str) -> dict:
    """Put text on the Windows clipboard."""
    from .engine import act

    return act.clipboard_set(text)


@mcp.tool(annotations=RISKY)
@tracked
def mt4_setup(programs: list[str] | None = None, enable_live_trading: bool = False) -> dict:
    """Attach Janus's own MetaTrader programs (JanusExport, JanusSignals, JanusExecutor)
    to MT4's active chart, the one narrow exception to the MetaTrader guard. With
    enable_live_trading=True it also ticks 'Allow live trading' for JanusExecutor and turns
    AutoTrading on. Only call this when the user asked for exactly this setup."""
    from .engine import guard, mt4

    what = ("attach " + ", ".join(programs or ["JanusExport", "JanusSignals", "JanusExecutor"])
            + " to the active MT4 chart (drag from Navigator, press OK)"
            + ("; tick 'Allow live trading' for JanusExecutor and turn AutoTrading ON" if enable_live_trading else ""))
    if not guard.request(what):
        raise GateError("PROTECTED_APP: the user declined the guard override for MT4 setup.")
    return mt4.setup(programs or ["JanusExport", "JanusSignals", "JanusExecutor"],
                     enable_live_trading, _input_stop)


@mcp.tool(annotations=RISKY)
@tracked
def trade_propose(pair: str, side: str, lots: float, entry: float, sl: float, tp: float,
                  risk_text: str, why: str, watch: str) -> dict:
    """Show a trade plan on Janus's card with 'Place trade' / 'Don't trade' buttons. Only if the
    user clicks 'Place trade' is a one-time ticket handed to the MT4 JanusExecutor EA (which
    re-checks its limits). Always asks the user, even in auto mode; waits up to ~2 minutes.
    risk_text: e.g. 'Risk 1.52 USD = 3.9% of 38.94'. why/watch: the plan's reasons and cautions."""
    from .engine import trade

    return trade.propose(hub, pair, side, lots, entry, sl, tp, risk_text, why, watch)


@mcp.tool(annotations=RISKY)
@tracked
def trade_close(order: int, reason: str) -> dict:
    """Close a Janus-opened MT4 order now (no card: closing only reduces risk). Use it when the user
    says to close, or for an agreed rule. For your own early-close ideas, explain and wait for the user's word."""
    from .engine import trade

    return trade.close(hub, order, reason)


# ================================================================ halt: Claude needs the user
@mcp.tool(annotations=READ_ONLY)
@tracked
def need_user(message: str, window: str = "", wait_seconds: float = 300) -> dict:
    """HALT and ask the user to do something only they can do: type a password or passphrase,
    sign in, enter a 2FA code, approve a Windows admin (UAC) prompt, plug something in, or decide.
    The cube stops and pulses violet, a card shows your message with 'Done' / 'Can't now', the tray
    pops a notification and Windows plays a sound. Waits for their click (default 300 s, max 1800).

    Use this instead of ending your turn when you're stuck, then carry on by yourself.
    Also good before a keyboard/mouse task: say what you're about to do, so the user expects
    Janus's "An AI agent wants to use your keyboard and mouse" card (need_user itself never asks it).
    message: one or two plain sentences saying exactly what to do, e.g. "Type your passphrase in
    the Cygwin window and press Enter, then click Done."
    window: optional window (handle, title or app) brought to the front first so they can act at once.
    Returns answer: done (check the result, then continue) | cant (stop, ask in chat) |
    timeout (nobody answered; stop and say what you're waiting for). F10 = STOPPED_BY_USER."""
    focused = ""
    if window:
        from .engine import act

        try:
            focused = str(act.focus_window(window)["window"].get("title") or window)
        except Exception:
            focused = window  # can't bring it forward; the card still says what to do
    answer = hub.need_user(message, focused or window, wait_seconds) if hub is not None else "timeout"
    if answer == "stopped":
        from .state import STOPPED_MSG

        raise GateError(STOPPED_MSG)
    hints = {
        "done": "The user says it's done. Check the result (screenshot/read_text), then continue.",
        "cant": "The user can't do it now. Stop this task and ask them in chat how to go on.",
        "timeout": "Nobody answered in time. Stop and tell the user in chat what you're waiting for.",
    }
    return {"answer": answer, "window": focused or window, "next": hints[answer]}


# ================================================================ installers (phase 6)
def _notify(title: str, msg: str) -> None:
    if hub is not None:
        hub.notify.emit(title, msg)


@mcp.tool(annotations=READ_ONLY)
@tracked
def winget_search(query: str, limit: int = 15) -> dict:
    """Search winget for software. Returns name, id, version, source. Use the id to install."""
    from .engine import install

    return install.winget_search(query, limit, _should_stop)


@mcp.tool(annotations=READ_ONLY)
@tracked
def winget_list(query: str = "", upgrades_only: bool = False) -> dict:
    """Installed packages winget knows about (filter by name/id), or only those with an
    upgrade available."""
    from .engine import install

    return install.winget_list(query, upgrades_only, _should_stop)


@mcp.tool(annotations=READ_ONLY)
@tracked
def installed_apps(query: str = "") -> list[dict]:
    """Apps in Windows' 'Installed apps' list (includes software winget doesn't track),
    with version, publisher and install folder."""
    from .engine import install

    return install.installed_apps(query)


@mcp.tool(annotations=RISKY)
@tracked
def winget_install(id: str, version: str = "", scope: str = "", override_args: str = "",
                   timeout: float = 1800) -> dict:
    """Install a package silently by its exact winget id (from winget_search).
    scope: 'user' (no admin needed when the package supports it), 'machine', or empty.
    If Windows shows an admin prompt, this waits for the user to answer it (they get a
    notification). F10 cancels. Returns a plain-language result plus winget's output."""
    from .engine import install

    return install.winget_install(id, version, scope, override_args, min(timeout, 7200),
                                  _should_stop, _notify)


@mcp.tool(annotations=RISKY)
@tracked
def winget_upgrade(id: str, timeout: float = 1800) -> dict:
    """Upgrade an installed package by its exact winget id."""
    from .engine import install

    return install.winget_upgrade(id, min(timeout, 7200), _should_stop, _notify)


@mcp.tool(annotations=RISKY)
@tracked
def winget_uninstall(id: str, timeout: float = 900) -> dict:
    """Uninstall a package by its exact winget id. Only do this when the user asked for it."""
    from .engine import install

    return install.winget_uninstall(id, min(timeout, 3600), _should_stop, _notify)


@mcp.tool(annotations=RISKY)
@tracked
def run_installer(path: str, args: str = "", wait_seconds: float = 30) -> dict:
    """Start a downloaded installer (.exe, .msi, .msix) and return its window.
    Then use wizard_view and click_element to go through it. Pass silent switches in args
    (e.g. '/S', '/quiet') when you know the installer supports them."""
    from .engine import install

    return install.run_installer(path, args, min(wait_seconds, 300), _input_stop)


@mcp.tool(annotations=READ_ONLY)
@tracked
def wizard_view(window: str = "") -> dict:
    """One-call summary of a setup wizard or dialog: its text, buttons, checkboxes, choices,
    fields and progress bars, each with a reference for click_element/element_action.
    Also says whether a Windows admin prompt is open (only the user can answer it).

    window: a handle from list_windows, a title (or part of one), or an app name."""
    from .engine import install

    return install.wizard_view(window or None)


def _listen(port: int):
    import socket

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: nobody else may share the port
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind((HOST, port))
        s.listen(128)
        s.setblocking(False)
    except OSError:
        s.close()
        raise
    return s


def build_app(access=None, remote_port: int | None = None):
    """The MCP app (with /gate and the extension routes), behind RemoteGate when remote access
    exists: connections on remote_port may only reach /mcp with the remote token."""
    app = mcp.streamable_http_app(streamable_http_path=MCP_PATH, host=HOST)
    if access is not None and remote_port:
        app = remote.RemoteGate(app, access, remote_port, MCP_PATH)
    return app


def run() -> None:
    """Serve 127.0.0.1:PORT (local Claude sessions, the hook, the Chrome extension) and, on its
    own socket, 127.0.0.1:remote_listen_port (only the SSH tunnel's end; see remote.py)."""
    import uvicorn

    sockets = [_listen(PORT)]
    access = getattr(hub, "remote", None)
    remote_port = None
    if access is not None:
        try:
            sockets.append(_listen(access.listen_port))
            remote_port = access.listen_port
            access.listening = True
            log.info("Remote-access listener on http://%s:%s%s (tunnel only, token required)",
                     HOST, remote_port, MCP_PATH)
        except OSError as e:
            access.listen_error = (f"Port {access.listen_port} on 127.0.0.1 is in use, so remote "
                                   f"access can't work ({e.strerror or e}). Change "
                                   "remote_listen_port in config.json and restart Janus.")
            log.error(access.listen_error)
        if access.enabled:
            access.start_tunnel()
    log.info("MCP server on http://%s:%s%s", HOST, PORT, MCP_PATH)
    app = build_app(access, remote_port)
    server = uvicorn.Server(uvicorn.Config(app, log_level=mcp.settings.log_level.lower()))
    anyio.run(server.serve, sockets)
