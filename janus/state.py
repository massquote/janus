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
"""

import itertools
import os
import threading
import time
from dataclasses import dataclass, field

from mcp.server.mcpserver.exceptions import ToolError
from PySide6.QtCore import QObject, Signal

from . import audit, inputs

ACTIVE_LINGER = 1.5   # seconds the cube stays "active" after a call finishes
TICKET_TTL = 60.0     # an approval must be used within this many seconds
HOLD_SECONDS = 20.0   # one driver at a time: another session waits this long after the last call
ASK_TIMEOUT = 110.0   # unanswered permission cards deny after this many seconds
HELP_WAIT_DEFAULT = 300.0  # need_user: how long Claude waits for you by default
HELP_WAIT_MAX = 1800.0     # need_user: longest allowed wait
NO_ASK_MODES = {"auto", "bypassPermissions"}  # Claude Code modes that don't need the card
EXEMPT_TOOLS = {"janus_status"}             # always allowed, so Claude can check Janus

STOPPED_MSG = (
    "STOPPED_BY_USER: the user pressed F10 and cut Claude off. Stop and ask the user "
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

    # ---------------- permission gate (server thread, blocking) ----------------
    def gate(self, session: str, mode: str, tool: str, cwd: str, detail: str) -> tuple[str, str]:
        """Decide one tool call. Returns (decision, reason); decision is
        "allow" (you clicked allow), "defer" (auto mode: let Claude Code's own
        checks decide) or "deny"."""
        now = time.time()
        project = os.path.basename(cwd.rstrip("\\/")) or cwd
        with self._lock:
            if self.stopped:
                return "deny", STOPPED_MSG
            if tool in EXEMPT_TOOLS:
                return "defer", "status check"
            if self.holder and self.holder != session and now - self.holder_last < HOLD_SECONDS:
                return "deny", (
                    "BUSY: another Claude session is using Janus right now. "
                    f"Try again in about {int(HOLD_SECONDS - (now - self.holder_last)) + 1} seconds."
                )
            if mode in NO_ASK_MODES or session in self.allowed_sessions:
                self._grant(session, tool, now)
                why = f"session in {mode} mode" if mode in NO_ASK_MODES else "allowed for this session"
                audit.record("gate", session=session, mode=mode, tool=tool, decision="auto", why=why)
                return "defer", why
            req = AskRequest(next(self._ids), session, mode, tool, project, detail)
            self.pending.append(req)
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
                self._grant(session, tool, time.time())
        self.asks_changed.emit()
        self.changed.emit()
        audit.record("gate_answer", session=session, tool=tool,
                     decision=decision or "deny", timed_out=not answered)
        if self.stopped:
            return "deny", STOPPED_MSG
        if decision in ("once", "session"):
            return "allow", "The user allowed this in Janus."
        if not answered:
            return "deny", "The user did not answer Janus's permission card in time."
        return "deny", "The user denied this Janus action. Ask them before trying again."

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
        self.notify.emit("Claude needs you", message[:200])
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

    # ---------------- tool execution (server thread) ----------------
    def begin(self, tool: str) -> None:
        now = time.time()
        with self._lock:
            if self.stopped and tool not in EXEMPT_TOOLS:
                raise GateError(STOPPED_MSG)
            if tool not in EXEMPT_TOOLS:
                for i, (t, ts) in enumerate(self.tickets):
                    if t == tool and now - ts < TICKET_TTL:
                        del self.tickets[i]
                        break
                else:
                    raise GateError(
                        "NOT_APPROVED: Janus tools must be called from Claude Code with the "
                        "Janus permission hook installed (run install_claude.py in the Janus folder)."
                    )
                self.holder_last = now
            self.current = tool
            self.calls += 1
            self.last_activity = now
        self.changed.emit()

    def end(self) -> None:
        with self._lock:
            tool, self.current = self.current, None
            self.last_activity = time.time()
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
            for req in self.pending:
                req.decision = "deny"
                req.event.set()
        inputs.release_all()
        if self.reader is not None:
            self.reader.stop()  # F10 also silences reading aloud
        if not already:
            audit.record("kill_switch", reason=reason)
            self.notify.emit("Janus stopped", "Claude is cut off. Right-click the cube to resume.")
        self.asks_changed.emit()
        self.changed.emit()

    def resume(self) -> None:
        with self._lock:
            self.stopped = False
            self.cancel.clear()
        audit.record("resume")
        self.changed.emit()

    # ---------------- read by the overlay ----------------
    def first_pending(self) -> AskRequest | None:
        with self._lock:
            return self.pending[0] if self.pending else None

    def working(self) -> bool:
        """True while a session is in the middle of a task: a call is running, or one
        finished within HOLD_SECONDS (Claude is thinking about the next step)."""
        return bool(self.current) or (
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
            return "Janus: a Claude session is asking for permission"
        if s == "help":
            return "Janus: halted. Claude needs you, see the card"
        if s == "active":
            return f"Janus: Claude is acting{f' ({self.current})' if self.current else ''}"
        n = len(self.allowed_sessions)
        allowed = f", {n} session{'s' if n != 1 else ''} allowed" if n else ""
        return f"Janus: idle, {self.calls} calls so far{allowed}. Press F10 to stop Claude."
