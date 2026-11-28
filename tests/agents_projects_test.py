"""The terminals Janus opens: the coordinator entry, the "Open Claude in project" submenu (listing,
filtering, sorting, odd names), the launch command and the Windows Terminal profile fragment.

    uv run pytest tests/agents_projects_test.py
"""
import importlib
import json
import os
import subprocess
import threading

import pytest

from janus import agents
from janus.agents import Projects, ProjectsMissing, launchable, parse_projects

INNER = "claude || true && exec bash -l"


def nul(*names: str) -> bytes:
    return "".join(n + "\0" for n in names).encode("utf-8")


def test_hidden_left_out_and_sorted_ignoring_case():
    raw = nul("web-app", ".git", "Zeta", "alpha", ".worktrees", "demo1", "Beta", "notes")
    assert parse_projects(raw) == ["alpha", "Beta", "demo1", "notes", "web-app", "Zeta"]


def test_empty_and_junk_output():
    assert parse_projects(b"") == []
    assert parse_projects(nul(".", "..", ".hidden")) == []
    assert parse_projects(b"a\0a\0b") == ["a", "b"]  # duplicates once, last one without its NUL


def test_odd_names_survive_parsing():
    odd = ["a b", "it's", "$(touch x)", "-dash", "Üñí", "semi;colon", 'dq"x', "back\\slash", "new\nline"]
    assert sorted(parse_projects(nul(*odd))) == sorted(odd)


@pytest.mark.parametrize("name", ["web-app", "a b", "it's", "$(touch x)", "`id`", "-dash", "Üñí",
                                  "x && rm -rf ~", "100%", "a|b", "a&b"])
def test_launchable(name):
    assert launchable(name)


@pytest.mark.parametrize("name", ["", "semi;colon", 'dq"x', "back\\slash", "new\nline", "tab\tx",
                                  "bad\ufffdutf8", "rtl\u202eoverride"])
def test_not_launchable(name):
    assert not launchable(name)


@pytest.fixture(autouse=True)
def local_appdata(tmp_path, monkeypatch):
    """Every test writes the fragment into a temporary folder, never the real one."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return tmp_path


@pytest.fixture
def wt(monkeypatch):
    monkeypatch.setattr(agents.shutil, "which", lambda *a, **k: r"C:\WT\wt.exe")
    monkeypatch.setattr(agents, "AGENT_DISTRO", "Ubuntu")
    monkeypatch.setattr(agents, "PROJECTS_DIR", "~/projects")
    monkeypatch.setattr(agents, "AGENT_DIR", "~/projects")
    monkeypatch.setattr(agents, "TERMINAL_SIZE", "100,26")
    monkeypatch.setattr(agents, "TERMINAL_FONT_SIZE", 9.0)


WT_HEAD = [r"C:\WT\wt.exe", "-w", "new", "--size", "100,26", "new-tab", "-p", agents.PROFILE_GUID]


def test_coordinator_command(wt):
    assert agents.command() == [*WT_HEAD, "--title", "claude: coordinator",
                                "wsl.exe", "-d", "Ubuntu", "--cd", "~/projects", "--", "bash", "-lic",
                                INNER]


def test_project_command(wt):
    assert agents.command(agents.project_path("web-app"), "claude: web-app") == [
        *WT_HEAD, "--title", "claude: web-app",
        "wsl.exe", "-d", "Ubuntu", "--cd", "~/projects/web-app", "--", "bash", "-lic", INNER]


def test_no_profile_when_fragment_cannot_be_written(wt, monkeypatch, tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x")
    monkeypatch.setattr(agents, "fragment_path", lambda: blocker / "Janus" / "janus.json")
    args = agents.command("~/projects/x", "claude: x")
    assert "-p" not in args
    assert args[:7] == [r"C:\WT\wt.exe", "-w", "new", "--size", "100,26", "new-tab", "--title"]


def test_fragment_content_and_rewrite(wt, local_appdata, monkeypatch):
    path = local_appdata / "Microsoft" / "Windows Terminal" / "Fragments" / "Janus" / "janus.json"
    assert agents.fragment_path() == path
    assert agents.ensure_profile()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["profiles"] == [{"guid": agents.PROFILE_GUID, "name": "Janus Claude",
                                 "hidden": True, "font": {"size": 9}}]
    first = path.read_text(encoding="utf-8")
    mtime = path.stat().st_mtime_ns
    assert agents.ensure_profile()  # already current: left alone
    assert path.stat().st_mtime_ns == mtime
    path.write_text("{}", encoding="utf-8")  # out of date: written again
    assert agents.ensure_profile()
    assert path.read_text(encoding="utf-8") == first
    monkeypatch.setattr(agents, "TERMINAL_FONT_SIZE", 9.5)
    assert agents.ensure_profile()
    assert json.loads(path.read_text(encoding="utf-8"))["profiles"][0]["font"] == {"size": 9.5}
    assert not list(path.parent.glob("*.tmp"))


@pytest.mark.parametrize("raw,expected", [("9", 9), ("10", 10), ("9.5", 9.5), ("", 9), ("big", 9),
                                          ("0", 9), ("200", 9)])
def test_font_size_setting(raw, expected):
    from janus import config

    assert config._font_size(raw) == expected


@pytest.mark.parametrize("raw,expected", [("100,26", "100,26"), (" 120 , 30 ", "120,30"),
                                          ("100x26", "100,26"), ("100", "100,26"), ("-1,5", "100,26"),
                                          ("100,26,1", "100,26"), ("5,5", "100,26")])
def test_terminal_size_setting(raw, expected):
    from janus import config

    assert config._term_size(raw) == expected


def test_agent_dir_defaults_to_projects_root(monkeypatch):
    from janus import config

    try:
        monkeypatch.delenv("JANUS_AGENT_DIR", raising=False)
        monkeypatch.setenv("JANUS_PROJECTS_DIR", "~/work")
        assert importlib.reload(config).AGENT_DIR == "~/work"
        monkeypatch.setenv("JANUS_AGENT_DIR", "~")  # set explicitly: it wins
        assert importlib.reload(config).AGENT_DIR == "~"
        monkeypatch.delenv("JANUS_AGENT_DIR")
        monkeypatch.delenv("JANUS_PROJECTS_DIR")
        c = importlib.reload(config)
        assert (c.PROJECTS_DIR, c.AGENT_DIR) == ("~/projects", "~/projects")
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_command_without_windows_terminal(monkeypatch):
    monkeypatch.setattr(agents.shutil, "which", lambda *a, **k: None)
    assert agents.command("~/projects/x", "claude: x")[:5] == ["wsl.exe", "-d", agents.AGENT_DISTRO,
                                                              "--cd", "~/projects/x"]


@pytest.mark.parametrize("name", ["$(touch x)", "a b", "it's", "x && rm -rf ~", "`id`"])
def test_odd_name_only_in_cd_argument(wt, monkeypatch, name):
    launched = []
    monkeypatch.setattr(agents.procenv, "popen", lambda args, **kw: launched.append(args))
    agents.open_project(name)
    args = launched[0]
    assert args[args.index("--cd") + 1] == f"~/projects/{name}"
    assert args[args.index("--title") + 1] == f"claude: {name}"
    assert args[-1] == INNER  # the bash string never carries the folder name
    assert sum(name in a for a in args) == 2  # only --cd and --title


def test_unsafe_name_is_not_launched(wt, monkeypatch):
    launched, notes = [], []
    monkeypatch.setattr(agents.procenv, "popen", lambda args, **kw: launched.append(args))

    class Hub:
        class notify:  # stands in for a Qt signal
            emit = staticmethod(lambda *a: notes.append(a))

    for name in ("semi;colon", 'dq"x', "back\\slash", "..", "a/b"):
        agents.open_project(name, Hub)
    assert launched == []
    assert len(notes) == 5


def test_read_projects_passes_dir_as_argument(monkeypatch):
    seen = {}

    class P:
        returncode = 0

        def communicate(self, timeout=None):
            return nul("b", ".hidden", "a"), b""

    def popen(args, **kw):
        seen["args"], seen["kw"] = args, kw
        return P()

    monkeypatch.setattr(agents.procenv, "popen", popen)
    monkeypatch.setattr(agents, "PROJECTS_DIR", "~/my $(odd) projects")
    assert agents.read_projects() == ["a", "b"]
    args = seen["args"]
    assert args[:6] == ["wsl.exe", "-d", agents.AGENT_DISTRO, "-e", "sh", "-c"]
    assert args[6] == agents._LIST_SCRIPT and "odd" not in args[6]
    assert args[7:] == ["sh", "~/my $(odd) projects"]
    assert seen["kw"]["creationflags"] == subprocess.CREATE_NO_WINDOW


@pytest.mark.parametrize("rc,out,exc", [(3, b"", ProjectsMissing), (1, b"", OSError)])
def test_read_projects_failures(monkeypatch, rc, out, exc):
    class P:
        returncode = rc

        def communicate(self, timeout=None):
            return out, b""

    monkeypatch.setattr(agents.procenv, "popen", lambda args, **kw: P())
    with pytest.raises(exc):
        agents.read_projects()


def wait(p: Projects) -> None:
    for t in threading.enumerate():
        if t.name == "janus-projects":
            t.join(5)


def test_projects_cache_and_refresh():
    lists = [["a"], ["a", "new-one"]]
    p = Projects(reader=lambda: lists.pop(0))
    assert p.snapshot() == ("unknown", [])
    p.refresh()
    wait(p)
    assert p.snapshot() == ("ok", ["a"]) and p.version == 1
    p.refresh()
    wait(p)
    assert p.snapshot() == ("ok", ["a", "new-one"]) and p.version == 2  # new folders, no restart


def test_projects_missing_and_transient_errors():
    results = [ProjectsMissing("x"), ["a"], TimeoutError(), ProjectsMissing("x")]

    def reader():
        r = results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    p = Projects(reader=reader)
    p.refresh()
    wait(p)
    assert p.snapshot() == ("missing", [])
    p.refresh()
    wait(p)
    assert p.snapshot() == ("ok", ["a"])
    p.refresh()  # WSL timed out: keep the last known list
    wait(p)
    assert p.snapshot() == ("ok", ["a"])
    p.refresh()
    wait(p)
    assert p.snapshot() == ("missing", [])


def test_one_read_at_a_time():
    gate, calls = threading.Event(), []

    def reader():
        calls.append(1)
        gate.wait(5)
        return []

    p = Projects(reader=reader)
    p.refresh()
    p.refresh()
    p.refresh()
    gate.set()
    wait(p)
    assert len(calls) == 1


def test_projects_submenu(monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMenu

    from janus.overlay import window

    app = QApplication.instance() or QApplication([])  # noqa: F841 - Qt needs it alive

    class Fixed:
        def __init__(self, state, names):
            self.state, self.names = state, names

        def snapshot(self):
            return self.state, list(self.names)

    opened = []
    monkeypatch.setattr(window, "open_project", lambda n, hub=None: opened.append((n, hub)))

    def texts(m):
        return [(a.text(), a.isEnabled()) for a in m.actions() if not a.isSeparator()]

    sub = QMenu()
    cube = type("Cube", (), {"hub": None})()
    monkeypatch.setattr(window, "projects", Fixed("ok", ["alpha", "A & B", "semi;colon", "web-app"]))
    window.CubeWindow._fill_projects(cube, sub)
    window.CubeWindow._fill_projects(cube, sub)  # refilling replaces, never doubles
    assert texts(sub) == [("alpha", True), ("A && B", True),
                          ("semi;colon  (name has ; \" or \\, can't be opened)", False),
                          ("web-app", True)]
    acts = [a for a in sub.actions() if not a.isSeparator()]
    acts[1].trigger()
    acts[2].trigger()  # disabled: does nothing
    acts[3].trigger()
    assert opened == [("A & B", None), ("web-app", None)]
    assert "projects (root)" not in [t for t, _ in texts(sub)]  # the coordinator entry covers it

    monkeypatch.setattr(window, "projects", Fixed("missing", []))
    window.CubeWindow._fill_projects(cube, sub)
    assert texts(sub) == [("Projects folder not found", False)]

    monkeypatch.setattr(window, "projects", Fixed("unknown", []))
    window.CubeWindow._fill_projects(cube, sub)
    assert texts(sub) == [("Looking for projects…", False)]

    monkeypatch.setattr(window, "projects", Fixed("ok", []))
    window.CubeWindow._fill_projects(cube, sub)
    assert texts(sub) == [("No project folders yet", False)]
