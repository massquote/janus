"""Open Claude sessions in the cube's right-click menu.

    uv run pytest tests/agents_sessions_test.py
"""
import os

import pytest

from janus import agents
from janus.agents import order, parse_title


@pytest.mark.parametrize("title,expected", [
    ("✳ Fix the login bug", {"task": "Fix the login bug", "state": "waiting"}),
    ("◑ Release checklist", {"task": "Release checklist", "state": "working"}),
    ("◐ Janus MCP auto-connect", {"task": "Janus MCP auto-connect", "state": "working"}),
    ("◓ x", {"task": "x", "state": "working"}),
    ("◒ x", {"task": "x", "state": "working"}),
    ("⠂ x", {"task": "x", "state": "working"}),
    ("✳ Claude Code", {"task": "Claude Code", "state": "waiting"}),
])
def test_claude_titles(title, expected):
    assert parse_title(title) == expected


@pytest.mark.parametrize("title", [
    "", "✳", "user@pc: ~/projects", "Windows PowerShell", "Claude agent",
    "Board - Dev Projects - Google Chrome", "✳Task no space", "★ starred thing",
])
def test_other_titles_are_not_sessions(title):
    assert parse_title(title) is None


def test_waiting_first_then_window_order():
    s = [{"task": "a", "state": "working"}, {"task": "b", "state": "waiting"},
         {"task": "c", "state": "working"}, {"task": "d", "state": "waiting"}]
    assert [x["task"] for x in order(s)] == ["b", "d", "a", "c"]


def test_scan_lists_every_claude_tab(monkeypatch):
    class Tab:
        def __init__(self, t):
            self.t = t

        def window_text(self):
            return self.t

    tabs = {1: [Tab("✳ Task one")], 2: [Tab("user@pc: ~"), Tab("◑ Task two"), Tab("✳ Task three")]}
    monkeypatch.setattr(agents, "_tab_items", lambda h: tabs[h])
    got = agents._scan([1, 2])
    assert [(s["task"], s["handle"], s["tab"], s["tabs"]) for s in got] == [
        ("Task one", 1, 0, 1), ("Task two", 2, 1, 3), ("Task three", 2, 2, 3)]


def test_menu_lines(monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMenu

    from janus.overlay import window

    app = QApplication.instance() or QApplication([])  # noqa: F841 - Qt needs it alive
    sessions = [
        {"task": "Fix the login bug", "state": "waiting", "handle": 1, "tab": 0, "tabs": 1},
        {"task": "Fix A & B", "state": "working", "handle": 2, "tab": 0, "tabs": 1},
    ]
    monkeypatch.setattr(window, "list_sessions", lambda: sessions)
    clicked = []
    monkeypatch.setattr(window, "focus_session", clicked.append)

    m = QMenu()
    m.addAction("Open Claude coordinator (projects)")
    m.addSeparator()
    end = m.addSeparator()
    m.addAction("Stop Claude now (F10)")
    shown = []
    window.CubeWindow._fill_sessions(None, m, shown, end)
    window.CubeWindow._fill_sessions(None, m, shown, end)  # a second open replaces, never doubles
    texts = [a.text() for a in m.actions() if not a.isSeparator()]
    assert texts == ["Open Claude coordinator (projects)",
                     "Claude sessions: 2 open, 1 waiting for you",
                     "Fix the login bug  —  waiting for you",
                     "Fix A && B  —  working",
                     "Stop Claude now (F10)"]
    shown[2].trigger()
    assert clicked == [sessions[1]]

    monkeypatch.setattr(window, "list_sessions", list)
    window.CubeWindow._fill_sessions(None, m, shown, end)
    texts = [a.text() for a in m.actions() if not a.isSeparator()]
    assert texts == ["Open Claude coordinator (projects)", "No Claude sessions open", "Stop Claude now (F10)"]
