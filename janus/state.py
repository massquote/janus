"""Shared state between the MCP server thread, the F10 thread and the Qt overlay.

The Hub lives on the Qt (main) thread. Other threads call its methods; signals are
delivered to the overlay through Qt's queued connections.

Permission flow (phase 3):
  1. Claude Code's PreToolUse hook POSTs to /gate before every Janus tool call,
     with the session id and its permission mode.
  2. gate() allows straight away in auto mode (or for a session you allowed), else it
     shows the permission card and waits for your click.
  3. An allowed call leaves a short-lived "ticket". The tool itself only runs if it
     finds a matching ticket, so nothing can skip the gate by calling the server directly.

Takeover (asking before Claude uses your keyboard and mouse):
  4. Before the gate hands out a ticket for an INPUT tool (one that types, clicks, scrolls or
     changes the window in front), the session needs a takeover lease. Without one Janus shows
     the "Claude wants to use your keyboard and mouse" card (Continue / Not now) and waits.
  5. Continue = a lease for that one session. Its input calls then go through without a card
     until it has sent no input for takeover_idle_seconds, you press F10, or you choose
     "Take back control" on the cube. Other sessions get BUSY meanwhile.
  6. Not now / no answer = TAKEOVER_DECLINED, and that session's input is refused for
     takeover_decline_cooldown_seconds without another card (no card loops).
  This is all decided here, in Janus; no tool parameter or hook output can skip it.

Remote access (remote.py): calls that came through the SSH tunnel with the remote token go
through begin_remote() instead of the hook's gate. They all share one session id ("remote").
With "unattended" on, their takeover lease is granted without the card (nobody is at this PC);
otherwise the card asks on this screen as usual. F10 refuses them like everything else and drops
the tunnel.
"""

import itertools
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field

from mcp.server.mcpserver.exceptions import ToolError
from PySide6.QtCore import QObject, Signal

from . import audit, config, inputs

ACTIVE_LINGER = 1.5   # seconds the cube stays "active" after a call finishes
TICKET_TTL = 60.0     # an approval must be used within this many seconds
HOLD_SECONDS = 20.0   # one driver at a time: another session waits this long after the last call
ASK_TIMEOUT = 110.0   # unanswered permission cards deny after this many seconds
HELP_WAIT_DEFAULT = 300.0  # need_user: how long Claude waits for you by default
HELP_WAIT_MAX = 1800.0     # need_user: longest allowed wait
NO_ASK_MODES = {"auto", "bypassPermissions"}  # Claude Code modes that don't need the card
EXEMPT_TOOLS = {"janus_status"}             # always allowed, so Claude can check Janus

# Tools that send keyboard or mouse input, or change / steal the window in front. They need a
# takeover lease (the Continue card). Everything else only looks (screenshot, find_elements,
# get_ui_tree, read_text, list_windows, wizard_view, screen_info, janus_status, clipboard_get,
# winget_search / winget_list, installed_apps, wait_for_*), works without the desktop
# (clipboard_set, winget_install / upgrade / uninstall: silent installs, trade_*), or is the
# halt card itself (need_user), and never asks for a takeover.
INPUT_TOOLS = frozenset({
    "type_text", "press_keys", "mouse_click", "mouse_drag", "scroll",
    "click_element", "set_text", "element_action",
    "focus_window", "window_action",
    "launch_app", "open_path", "run_installer",
    "run_powershell",  # runs on the desktop: can open windows and send keys (SendKeys)
    "mt4_setup",       # drags and clicks inside MetaTrader
})
# Trading tools: never through Janus Remote (remote.py), only for sessions on this PC.
REMOTE_LOCAL_ONLY_TOOLS = frozenset({"trade_propose", "trade_close", "mt4_setup"})
REMOTE_TAKEN_BACK_MSG = (
    "TAKEOVER_DECLINED: someone at the remote PC took back control of its keyboard and mouse. "
    "Remote keyboard/mouse control stays off until it is re-enabled at that PC (Janus cube menu "
    "→ Remote access → Allow remote control again). No input was sent. Look-only tools still "
    "work. Stop and tell the user; don't retry."
)
TAKEOVER_ASK_TIMEOUT = 110.0  # unanswered takeover cards count as "Not now" after this long
GATE_BUDGET = 118.0           # the hook gives up after 125 s; both cards must fit inside this

STOPPED_MSG = (
    "STOPPED_BY_USER: the user pressed F10 and cut the AI agent off. Stop and ask the user "
    "before trying again; they resume Janus from the cube's right-click menu."
)


class GateError(ToolError):
    """A refusal Claude should read (MCP passes ToolError text through; other errors are hidden)."""


def _attention_sound() -> None:
    """Windows' exclamation sound, so a "Claude needs you" card gets noticed."""
    try:
        import winsound

        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:
        pass


@dataclass
class AskRequest:
    id: int
    session: str
    mode: str
    tool: str
    project: str
    detail: str
    created: float = field(default_factory=time.time)
    event: threading.Event = field(default_factory=threading.Event)
    decision: str = ""  # "once" | "session" (guard: "2 minutes") | "deny"
    kind: str = "gate"  # "gate" = permission to use Janus; "guard" = override a protected-app block; "trade"; "help" = Claude needs you
    labels: tuple = ()  # trade cards: (yes button, no button)
    timeout: float = ASK_TIMEOUT  # seconds before the card gives up (shown as a countdown)
    where: str = ""   # takeover: title of the window in front when it asked
    result: str = ""  # takeover: "granted" | "declined" | "stopped", set once by whoever finishes it


def _foreground_title() -> str:
    """Title of the window in front now (shown on the takeover card)."""
    try:
        import win32gui

        return win32gui.GetWindowText(win32gui.GetForegroundWindow()) or ""
    except Exception:
        return ""


def target_text(tool: str, detail: str) -> str:
    """Plain words for what an input call is aimed at, from the hook's (maybe cut-off) JSON."""
    try:
        args = json.loads(detail) if detail else {}
    except ValueError:  # the hook cuts long arguments at 400 characters
        args = {k: v for k, v in re.findall(r'"(\w+)":\s*"([^"]*)', detail or "")}
    if not isinstance(args, dict):
        args = {}

    def arg(*names):
        for n in names:
            v = args.get(n)
            if v not in (None, ""):
                return str(v)
        return ""

    parts = []
    if arg("window"):
        parts.append(f'window "{arg("window")[:80]}"')
    if arg("element"):
        parts.append(f"element {arg('element')[:20]}")
    if arg("target", "path"):
        parts.append(f'open "{arg("target", "path")[:120]}"')
    if tool in ("mouse_click", "scroll") and arg("x") and arg("y"):
        parts.append(f"at screen point ({arg('x')}, {arg('y')})")
    if tool == "mouse_drag" and arg("x1"):
        parts.append(f"drag ({arg('x1')}, {arg('y1')}) to ({arg('x2')}, {arg('y2')})")
    if tool == "press_keys" and arg("keys"):
        parts.append(f"keys {arg('keys')[:60]}")
    if tool == "run_powershell" and arg("command"):
        parts.append(f"command {arg('command')[:120]}")
    return "; ".join(parts)


class Hub(QObject):
    changed = Signal()
    asks_changed = Signal()
    notify = Signal(str, str)  # title, message (shown by the tray)

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self.stopped = False
        self.current: str | None = None
        self.last_activity = 0.0
        self.calls = 0
        self.cancel = threading.Event()        # long-running actions poll this
        self.allowed_sessions: set[str] = set()
        self.pending: list[AskRequest] = []
        self.tickets: list[tuple[str, float]] = []
        self.holder: str | None = None
        self.holder_last = 0.0
        self.guard_until = 0.0  # protected-app guard lifted until this time ("Allow 2 minutes")
        self.reader = None      # read-aloud for the Chrome extension (reader.Reader), set by __main__
        self.meetings = None    # Meet captions -> transcripts (meetings.Meetings), set by __main__
        self.watch = None       # cube → Watch with me (watch.WatchWithMe), set by __main__
        self.remote = None      # remote access (remote.RemoteAccess), set by __main__
        # Takeover lease: the one session allowed to use the keyboard and mouse right now.
        self.ask_before_takeover = config.ask_before_takeover()  # read once, at start-up
        self.lease_session: str | None = None
        self.lease_project = ""
        self.lease_since = 0.0
        self.lease_last = 0.0        # last input from the lease holder (idle timer)
        self.declined: dict[str, tuple[float, str]] = {}  # session -> (refused until, why)
        self.input_cancel = threading.Event()  # set when a lease ends: running input stops
        self.foreground_title = _foreground_title  # replaceable in tests
        self.attention = _attention_sound          # replaceable in tests
        if not self.ask_before_takeover:
            audit.record("takeover_setting", ask_before_takeover=False)

    # ---------------- permission gate (server thread, blocking) ----------------
    def gate(self, session: str, mode: str, tool: str, cwd: str, detail: str) -> tuple[str, str]:
        """Decide one tool call. Returns (decision, reason); decision is
        "allow" (you clicked allow), "defer" (auto mode: let Claude Code's own
        checks decide) or "deny"."""
        now = started = time.time()
        project = os.path.basename(cwd.rstrip("\\/")) or cwd
        self.check_lease()
        with self._lock:
            if self.stopped:
                return "deny", STOPPED_MSG
            if tool in EXEMPT_TOOLS:
                return "defer", "status check"
            if self.holder and self.holder != session and now - self.holder_last < HOLD_SECONDS:
                return "deny", (
                    "BUSY: another AI agent session is using Janus right now. "
                    f"Try again in about {int(HOLD_SECONDS - (now - self.holder_last)) + 1} seconds."
                )
            if tool in INPUT_TOOLS and self.lease_session not in (None, session):
                return "deny", (
                    "BUSY: another AI agent session has the user's keyboard and mouse right now. "
                    "Wait and try again later, or tell the user."
                )
            if mode in NO_ASK_MODES or session in self.allowed_sessions:
                why = f"session in {mode} mode" if mode in NO_ASK_MODES else "allowed for this session"
                if tool not in INPUT_TOOLS:
                    self._grant(session, tool, now)
                    audit.record("gate", session=session, mode=mode, tool=tool, decision="auto", why=why)
                    return "defer", why
                req = None
            else:
                req = AskRequest(next(self._ids), session, mode, tool, project, detail)
                self.pending.append(req)
        if req is None:  # no permission card needed, but this one uses the keyboard / mouse
            ok, reason = self.takeover(session, project, tool, detail, TAKEOVER_ASK_TIMEOUT)
            if not ok:
                return "deny", reason
            with self._lock:
                if self.stopped:
                    return "deny", STOPPED_MSG
                self._grant(session, tool, time.time())
            audit.record("gate", session=session, mode=mode, tool=tool, decision="auto", why=why)
            return "defer", why
        audit.record("gate_ask", session=session, mode=mode, tool=tool, project=project)
        self.asks_changed.emit()
        self.changed.emit()

        answered = req.event.wait(ASK_TIMEOUT)
        with self._lock:
            if req in self.pending:
                self.pending.remove(req)
            decision = req.decision if answered else "deny"
            if decision in ("once", "session") and not self.stopped:
                if decision == "session":
                    self.allowed_sessions.add(session)
                if tool not in INPUT_TOOLS:
                    self._grant(session, tool, time.time())
        self.asks_changed.emit()
        self.changed.emit()
        audit.record("gate_answer", session=session, tool=tool,
                     decision=decision or "deny", timed_out=not answered)
        if self.stopped:
            return "deny", STOPPED_MSG
        if decision in ("once", "session") and tool in INPUT_TOOLS:
            # Permission given; now the keyboard / mouse question, within what the hook waits.
            left = GATE_BUDGET - (time.time() - started)
            if left < 15:
                return "deny", ("The permission card took too long for the keyboard-and-mouse "
                                "question to fit as well. Call the tool again.")
            ok, reason = self.takeover(session, project, tool, detail,
                                       min(TAKEOVER_ASK_TIMEOUT, left))
            if not ok:
                return "deny", reason
            with self._lock:
                if self.stopped:
                    return "deny", STOPPED_MSG
                self._grant(session, tool, time.time())
        if decision in ("once", "session"):
            return "allow", "The user allowed this in Janus."
        if not answered:
            return "deny", "The user did not answer Janus's permission card in time."
        return "deny", "The user denied this Janus action. Ask them before trying again."

    # ---------------- takeover: may Claude use the keyboard and mouse? (blocking) ----------------
    def takeover(self, session: str, project: str, tool: str, detail: str,
                 wait: float = TAKEOVER_ASK_TIMEOUT) -> tuple[bool, str]:
        """Make sure `session` holds the takeover lease before an input tool runs, asking the user
        on the card if it doesn't. Returns (ok, refusal text)."""
        if not self.ask_before_takeover or tool not in INPUT_TOOLS:
            return True, ""
        self.check_lease()
        now = time.time()
        with self._lock:
            if self.stopped:
                return False, STOPPED_MSG
            if self.lease_session == session:
                self.lease_last = now
                return True, ""
            if self.lease_session is not None:
                return False, ("BUSY: another AI agent session has the user's keyboard and mouse "
                               "right now. Wait and try again later, or tell the user.")
            until, why = self.declined.get(session, (0.0, ""))
            if now < until:
                return False, self._declined_msg(why, until - now)
            req = next((r for r in self.pending if r.kind == "takeover"), None)
            if req is not None and req.session != session:
                return False, ("BUSY: Janus is asking the user about another AI agent session "
                               "taking the keyboard and mouse. Try again later.")
            first = req is None
            if first:  # parallel calls from one session share one card
                req = AskRequest(next(self._ids), session, "takeover", tool, project,
                                 target_text(tool, detail), kind="takeover",
                                 labels=("Continue", "Not now"), timeout=wait)
                self.pending.append(req)
                self.holder, self.holder_last = session, now  # others get BUSY while it asks
        if first:
            req.where = self.foreground_title()
            audit.record("takeover_requested", session=session, project=project, tool=tool,
                         target=req.detail, window_in_front=req.where)
            self.notify.emit("An AI agent wants your keyboard and mouse",
                             f"{project or 'An AI agent session'} wants to run {tool}. "
                             "Continue or Not now on the card.")
            self.attention()
            self.asks_changed.emit()
            self.changed.emit()
        end = req.created + req.timeout
        answered = req.event.is_set()
        while not answered and time.time() < end:
            answered = req.event.wait(min(5.0, max(0.0, end - time.time())))
            with self._lock:  # still this session's turn while the user decides
                self.holder_last = time.time()
        emit = False
        with self._lock:
            if not req.result:
                emit = True
                if req in self.pending:
                    self.pending.remove(req)
                if self.stopped:
                    req.result = "stopped"
                elif answered and req.decision == "once" and self.lease_session is None:
                    req.result = "granted"
                    t = time.time()
                    self.lease_session, self.lease_project = session, project
                    self.lease_since = self.lease_last = t
                    self.declined.pop(session, None)
                    self.input_cancel.clear()
                    self.holder, self.holder_last = session, t
                else:
                    req.result = "declined"
                    why = "not now" if answered else "timeout"
                    self.declined[session] = (time.time() + config.takeover_decline_cooldown(), why)
            result = req.result
        if emit:
            if result == "granted":
                audit.record("takeover_granted", session=session, project=project, tool=tool,
                             idle_seconds=config.takeover_idle_seconds())
            elif result == "declined":
                audit.record("takeover_declined", session=session, project=project, tool=tool,
                             reason="not now" if answered else "timeout")
            self.asks_changed.emit()
            self.changed.emit()
        if result == "granted":
            return True, ""
        if result == "stopped":
            return False, STOPPED_MSG
        with self._lock:
            until, why = self.declined.get(session, (time.time(), "not now"))
        return False, self._declined_msg(why, until - time.time())

    @staticmethod
    def _declined_msg(why: str, left: float) -> str:
        what = {
            "timeout": "did not answer Janus's \"An AI agent wants to use your keyboard and mouse\" card",
            "take_back": "took back control of their keyboard and mouse",
        }.get(why, "said \"Not now\" to the AI agent using their keyboard and mouse")
        return (
            f"TAKEOVER_DECLINED: the user {what}. No input was sent. Stop and ask the user in chat "
            "whether and when you may use their keyboard and mouse; don't retry on your own "
            f"(Janus refuses input from this session for about {max(1, int(left) + 1)} more "
            "seconds, and after that every attempt shows them the card again)."
        )

    def check_lease(self) -> None:
        """End the lease once its holder has sent no input for takeover_idle_seconds. Called by the
        gate and by the cube's timer."""
        if self.lease_session is None:
            return
        with self._lock:
            if self.lease_session is None or self.current in INPUT_TOOLS:
                return  # a long input call (typing, an installer) is still running
            if time.time() - self.lease_last < config.takeover_idle_seconds():
                return
            ended = self._end_lease_locked()
        self._lease_ended(ended, "idle")

    def take_back(self) -> None:
        """The cube's "Take back control": end the lease now. That session's input is refused for
        the cooldown, so no card pops up straight away."""
        with self._lock:
            ended = self._end_lease_locked()
            if ended:
                self.declined[ended[0]] = (time.time() + config.takeover_decline_cooldown(),
                                           "take_back")
        if ended and self.remote is not None:
            from .remote import REMOTE_SESSION

            if ended[0] == REMOTE_SESSION:
                # Someone at this PC took control back from the remote session: it stays without
                # keyboard and mouse until re-enabled from this PC's menu (no return after the
                # cooldown, unattended or not).
                self.remote.set_taken_back()
        self._lease_ended(ended, "take_back")

    def _end_lease_locked(self):
        """Clear the lease (caller holds the lock). Returns (session, project, held seconds) or None."""
        if self.lease_session is None:
            return None
        ended = (self.lease_session, self.lease_project, round(time.time() - self.lease_since))
        self.lease_session, self.lease_project = None, ""
        self.input_cancel.set()  # input still running (typing, a drag) stops
        return ended

    def _lease_ended(self, ended, reason: str) -> None:
        if not ended:
            return
        session, project, held = ended
        audit.record("takeover_ended", session=session, project=project, reason=reason,
                     held_seconds=held)
        if reason in ("idle", "take_back"):
            self.notify.emit("You have the keyboard and mouse back",
                             f"{project or 'The AI agent'} no longer controls them"
                             + (" (no input for a while)." if reason == "idle" else "."))
        self.changed.emit()

    def lease_info(self) -> dict | None:
        """The current lease for menus and janus_status, or None."""
        with self._lock:
            if self.lease_session is None:
                return None
            now = time.time()
            return {"project": self.lease_project, "session": self.lease_session,
                    "seconds": round(now - self.lease_since),
                    "idle_seconds": round(now - self.lease_last)}

    # ---------------- guard overrides (tool thread, blocking) ----------------
    GUARD_WINDOW = 120.0  # "Allow 2 minutes"

    def guard_override(self, why: str) -> bool:
        """Ask the user whether a protected-app block may be lifted. Always asks a human, even
        in auto mode. True = go ahead with this action."""
        with self._lock:
            if self.stopped:
                return False
            if time.time() < self.guard_until:
                audit.record("guard_override", why=why, via="2-minute window")
                return True
            req = AskRequest(next(self._ids), "guard", "guard", "guard override", "", why, kind="guard")
            self.pending.append(req)
        audit.record("guard_ask", why=why)
        self.asks_changed.emit()
        self.changed.emit()
        answered = req.event.wait(ASK_TIMEOUT)
        with self._lock:
            if req in self.pending:
                self.pending.remove(req)
            decision = req.decision if answered else "deny"
            allowed = decision in ("once", "session") and not self.stopped
            if allowed and decision == "session":
                self.guard_until = time.time() + self.GUARD_WINDOW
        self.asks_changed.emit()
        self.changed.emit()
        audit.record("guard_override" if allowed else "guard_denied", why=why, decision=decision or "timeout")
        return allowed

    # ---------------- one-click trade confirmation (tool thread, blocking) ----------------
    def trade_confirm(self, title: str, plan: str, yes_label: str, no_label: str) -> bool:
        """Show a trade card; True only if the user clicks yes_label. Always a human click."""
        with self._lock:
            if self.stopped:
                return False
            req = AskRequest(next(self._ids), "trade", "trade", title, "", plan, kind="trade")
            req.labels = (yes_label, no_label)
            self.pending.append(req)
        audit.record("trade_ask", title=title)
        self.asks_changed.emit()
        self.changed.emit()
        answered = req.event.wait(ASK_TIMEOUT)
        with self._lock:
            if req in self.pending:
                self.pending.remove(req)
            ok = answered and req.decision == "once" and not self.stopped
        self.asks_changed.emit()
        self.changed.emit()
        audit.record("trade_answer", title=title, decision="yes" if ok else "no")
        return ok

    # ---------------- Claude is stuck and needs the user (tool thread, blocking) ----------------
    def need_user(self, message: str, where: str, wait: float) -> str:
        """Halt: show a "Claude needs you" card (cube turns violet and stops) and wait for the
        user's click. Returns "done", "cant", "timeout" or "stopped"."""
        wait = max(10.0, min(float(wait or HELP_WAIT_DEFAULT), HELP_WAIT_MAX))
        with self._lock:
            if self.stopped:
                return "stopped"
            req = AskRequest(next(self._ids), "help", "help", where, "", message,
                             kind="help", labels=("Done", "Can't now"), timeout=wait)
            self.pending.append(req)
        audit.record("help_ask", where=where, message=message[:300])
        self.notify.emit("Your AI agent needs you", message[:200])
        _attention_sound()
        self.asks_changed.emit()
        self.changed.emit()
        end = time.time() + wait
        answered = False
        while not answered and time.time() < end:
            answered = req.event.wait(min(5.0, max(0.0, end - time.time())))
            with self._lock:  # still this session's turn while the user acts
                self.holder_last = time.time()
        with self._lock:
            if req in self.pending:
                self.pending.remove(req)
            if self.stopped:
                result = "stopped"
            elif not answered:
                result = "timeout"
            else:
                result = "done" if req.decision == "once" else "cant"
        self.asks_changed.emit()
        self.changed.emit()
        audit.record("help_answer", where=where, result=result,
                     waited=round(time.time() - req.created))
        return result

    def _grant(self, session: str, tool: str, now: float) -> None:
        self.tickets = [(t, ts) for t, ts in self.tickets if now - ts < TICKET_TTL]
        self.tickets.append((tool, now))
        self.holder, self.holder_last = session, now

    def answer(self, req_id: int, decision: str) -> None:
        """Called by the permission card."""
        with self._lock:
            for req in self.pending:
                if req.id == req_id:
                    req.decision = decision
                    req.event.set()
                    break

    # ---------------- remote calls (server thread, blocking) ----------------
    def begin_remote(self, tool: str, detail: str = "") -> None:
        """Start a tool call that came through the tunnel (token already checked). Stands in for
        the hook's gate: F10, one driver at a time, and the keyboard-and-mouse lease (granted
        without a card while unattended mode is on). Raises GateError when refused."""
        from .remote import REMOTE_PROJECT, REMOTE_SESSION

        remote = self.remote
        if tool in REMOTE_LOCAL_ONLY_TOOLS:
            audit.record("remote_refused", reason="trading is local only", tool=tool)
            raise GateError(
                f"LOCAL_ONLY: {tool} (trading / MetaTrader) is only available on the local PC, "
                "never through Janus Remote. Don't retry; tell the user.")
        if remote is None or not remote.enabled:
            raise GateError("REMOTE_OFF: remote access is switched off on this PC.")
        if tool in INPUT_TOOLS and remote.taken_back:
            raise GateError(REMOTE_TAKEN_BACK_MSG)
        if tool in EXEMPT_TOOLS:
            self.begin(tool, remote=True)
            return
        self.check_lease()
        now = time.time()
        with self._lock:
            if self.stopped:
                raise GateError(STOPPED_MSG)
            if self.holder and self.holder != REMOTE_SESSION and now - self.holder_last < HOLD_SECONDS:
                raise GateError(
                    "BUSY: an AI agent session on the remote PC itself is using Janus right now. "
                    f"Try again in about {int(HOLD_SECONDS - (now - self.holder_last)) + 1} seconds.")
            if tool in INPUT_TOOLS and self.lease_session not in (None, REMOTE_SESSION):
                raise GateError(
                    "BUSY: an AI agent session on the remote PC itself has its keyboard and mouse. "
                    "Wait and try again later, or tell the user.")
            granted = None
            if (tool in INPUT_TOOLS and self.ask_before_takeover and remote.unattended_now()
                    and self.lease_session is None):
                until, why = self.declined.get(REMOTE_SESSION, (0.0, ""))
                if now < until:
                    raise GateError(self._declined_msg(why, until - now))
                # Unattended: nobody is at this PC to click Continue; the user approved on the
                # main PC. The lease is otherwise the same (idle end, F10, Take back control).
                self.lease_session, self.lease_project = REMOTE_SESSION, REMOTE_PROJECT
                self.lease_since = self.lease_last = now
                self.input_cancel.clear()
                granted = now
            self.holder, self.holder_last = REMOTE_SESSION, now
        if granted is not None:
            audit.record("takeover_granted", session=REMOTE_SESSION, project=REMOTE_PROJECT,
                         tool=tool, via="unattended", remote=True,
                         idle_seconds=config.takeover_idle_seconds())
            self.notify.emit("Janus Remote is controlling this PC",
                             "From the main PC. Press F10 to stop it.")
            self.changed.emit()
        elif tool in INPUT_TOOLS:
            ok, reason = self.takeover(REMOTE_SESSION, REMOTE_PROJECT, tool, detail,
                                       TAKEOVER_ASK_TIMEOUT)
            if not ok:
                raise GateError(reason)
        self.begin(tool, remote=True)

    # ---------------- tool execution (server thread) ----------------
    def begin(self, tool: str, remote: bool = False) -> None:
        """Start a tool call. Local calls need the ticket the hook's gate left; remote calls
        (remote=True) were checked by begin_remote instead."""
        now = time.time()
        with self._lock:
            if self.stopped and tool not in EXEMPT_TOOLS:
                raise GateError(STOPPED_MSG)
            if tool not in EXEMPT_TOOLS:
                for i, (t, ts) in enumerate(self.tickets if not remote else ()):
                    if t == tool and now - ts < TICKET_TTL:
                        del self.tickets[i]
                        break
                else:
                    if not remote:
                        raise GateError(
                            "NOT_APPROVED: every Janus tool call must first pass Janus's permission "
                            "gate (POST /gate with the token), which the client's hook does. For "
                            "Claude Code: run install_claude.py in the Janus folder.")
                if tool in INPUT_TOOLS and self.ask_before_takeover:
                    if self.lease_session is None:  # ended between the gate and now
                        raise GateError(
                            "TAKEOVER_DECLINED: the user's keyboard-and-mouse lease ended before "
                            "this call ran (F10, Take back control, or idle). No input was sent. "
                            "Stop and ask the user in chat before using their keyboard and mouse."
                        )
                    self.lease_last = now
                self.holder_last = now
            self.current = tool
            self.calls += 1
            self.last_activity = now
        self.changed.emit()

    def end(self) -> None:
        with self._lock:
            tool, self.current = self.current, None
            self.last_activity = time.time()
            if tool in INPUT_TOOLS and self.lease_session is not None:
                self.lease_last = self.last_activity  # idle counts from the end of the last input
            # Status checks must not renew the one-driver lock: a stale holder would block
            # every other session for as long as anyone keeps asking for the status.
            if self.holder and tool not in EXEMPT_TOOLS:
                self.holder_last = self.last_activity
        self.changed.emit()

    # ---------------- F10 / menus ----------------
    def kill(self, reason: str = "F10") -> None:
        with self._lock:
            already = self.stopped
            self.stopped = True
            self.cancel.set()
            self.allowed_sessions.clear()
            self.tickets.clear()
            self.holder = None
            self.guard_until = 0.0  # F10 puts the guard straight back on
            ended = self._end_lease_locked()
            for req in self.pending:
                req.decision = "deny"
                req.event.set()
        inputs.release_all()
        self._lease_ended(ended, reason)
        if self.reader is not None:
            self.reader.stop()  # F10 also silences reading aloud
        if self.remote is not None:
            self.remote.on_kill()  # F10 also drops the tunnel (and the remote session) until Resume
        if not already:
            audit.record("kill_switch", reason=reason)
            self.notify.emit("Janus stopped", "The AI agent is cut off. Right-click the cube to resume.")
        self.asks_changed.emit()
        self.changed.emit()

    def resume(self) -> None:
        with self._lock:
            self.stopped = False
            self.cancel.clear()
        audit.record("resume")
        if self.remote is not None:
            self.remote.on_resume()
        self.changed.emit()

    # ---------------- read by the overlay ----------------
    def first_pending(self) -> AskRequest | None:
        with self._lock:
            return self.pending[0] if self.pending else None

    def working(self) -> bool:
        """True while a session is in the middle of a task: a call is running, or one
        finished within HOLD_SECONDS (Claude is thinking about the next step)."""
        return bool(self.current) or self.lease_session is not None or (
            self.holder is not None and time.time() - self.holder_last < HOLD_SECONDS
        )

    def state(self) -> str:
        if self.stopped:
            return "stop"
        if self.pending:
            return "help" if self.pending[0].kind == "help" else "ask"
        if self.current or time.time() - self.last_activity < ACTIVE_LINGER:
            return "active"
        return "idle"

    def describe(self) -> str:
        s = self.state()
        if s == "stop":
            return "Janus: stopped (F10). Right-click to resume."
        if s == "ask":
            if self.pending and self.pending[0].kind == "takeover":
                return "Janus: an AI agent wants to use your keyboard and mouse, see the card"
            return "Janus: an AI agent session is asking for permission"
        if s == "help":
            return "Janus: halted. Your AI agent needs you, see the card"
        lease = self.lease_project or ("an AI agent session" if self.lease_session else "")
        if s == "active":
            drive = f", {lease} has your keyboard and mouse" if lease else ""
            return f"Janus: the AI agent is acting{f' ({self.current})' if self.current else ''}{drive}"
        if lease:
            return (f"Janus: {lease} has your keyboard and mouse. "
                    "Right-click → Take back control, or press F10.")
        n = len(self.allowed_sessions)
        allowed = f", {n} session{'s' if n != 1 else ''} allowed" if n else ""
        remote = ""
        if self.remote is not None and self.remote.enabled:
            remote = f" Remote access on (tunnel {self.remote.tunnel.state})."
        return f"Janus: idle, {self.calls} calls so far{allowed}. Press F10 to stop the AI agent.{remote}"
