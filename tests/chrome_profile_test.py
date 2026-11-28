"""Every web page Janus opens goes to one Chrome profile (the chrome_profile setting), never another.

No browser is started: Chrome's launch is replaced by a recorder, and Chrome's Local State is a
temporary file.

    uv run pytest tests/chrome_profile_test.py
"""
import json

import pytest

from janus import config
from janus.engine import act, chrome, procenv


def _local_state(tmp_path, cache):
    p = tmp_path / "Local State"
    p.write_text(json.dumps({"profile": {"info_cache": cache}}), encoding="utf-8")
    return p


CACHE = {
    "Default": {"name": "Family"},
    "Profile 3": {"name": "School"},
    "Profile 10": {"name": "junnotarte"},
}


# ---------------- the setting
def test_default_profile_is_junnotarte(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "missing.json")
    assert config.DEFAULTS["chrome_profile"] == "junnotarte"
    assert config.chrome_profile() == "junnotarte"


def test_profile_from_config_file(tmp_path, monkeypatch):
    f = tmp_path / "config.json"
    f.write_text(json.dumps({"chrome_profile": " School ", "other": 1}), encoding="utf-8")
    monkeypatch.setattr(config, "SETTINGS_FILE", f)
    assert config.chrome_profile() == "School"


def test_bad_config_file_gives_the_default(tmp_path, monkeypatch):
    f = tmp_path / "config.json"
    monkeypatch.setattr(config, "SETTINGS_FILE", f)
    f.write_text("{not json", encoding="utf-8")
    assert config.chrome_profile() == "junnotarte"
    f.write_text(json.dumps({"chrome_profile": 5}), encoding="utf-8")  # wrong type: ignored
    assert config.chrome_profile() == "junnotarte"


# ---------------- finding the profile's folder in Chrome's Local State
def test_finds_folder_by_profile_name(tmp_path):
    assert chrome.profile_dir("junnotarte", _local_state(tmp_path, CACHE)) == "Profile 10"


def test_folder_name_also_works(tmp_path):
    assert chrome.profile_dir("Profile 10", _local_state(tmp_path, CACHE)) == "Profile 10"


def test_renumbered_folder_is_found_again(tmp_path):
    cache = {"Default": {"name": "Family"}, "Profile 14": {"name": "junnotarte"}}
    assert chrome.profile_dir("junnotarte", _local_state(tmp_path, cache)) == "Profile 14"


def test_missing_profile_or_local_state_gives_none(tmp_path):
    cache = {"Default": {"name": "Family"}}
    assert chrome.profile_dir("junnotarte", _local_state(tmp_path, cache)) is None
    assert chrome.profile_dir("", _local_state(tmp_path, CACHE)) is None
    assert chrome.profile_dir("junnotarte", tmp_path / "missing") is None
    bad = tmp_path / "bad"
    bad.write_text("{", encoding="utf-8")
    assert chrome.profile_dir("junnotarte", bad) is None


# ---------------- opening pages
@pytest.fixture
def launched(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "missing.json")  # the default profile
    monkeypatch.setattr(chrome, "profile_dir",
                        lambda name, local_state=None: "Profile 10" if name in ("junnotarte", "Profile 10") else None)
    monkeypatch.setattr(procenv, "popen", lambda args, **kw: calls.append(args))
    return calls


def test_what_counts_as_a_web_page(tmp_path):
    page = tmp_path / "page.html"
    page.write_text("<p>x</p>", encoding="utf-8")
    assert chrome.is_web("https://example.com/")
    assert chrome.is_web("http://127.0.0.1:8441/")
    assert chrome.is_web(str(page))
    assert not chrome.is_web(str(tmp_path))                  # a folder
    assert not chrome.is_web(str(tmp_path / "gone.html"))    # no such file
    assert not chrome.is_web("ms-settings:display")
    assert not chrome.is_web(r"C:\notes.txt")


def test_pages_open_in_the_configured_profile(launched):
    assert chrome.open_page("https://example.com/", chrome="chrome.exe") == "Profile 10"
    assert launched[-1] == ["chrome.exe", "--profile-directory=Profile 10", "https://example.com/"]
    chrome.open_page("https://example.com/app", app=True, chrome="chrome.exe")
    assert launched[-1] == ["chrome.exe", "--profile-directory=Profile 10", "--app=https://example.com/app"]


def test_missing_profile_means_nothing_opens(launched, tmp_path, monkeypatch):
    with pytest.raises(chrome.ProfileNotFound):
        chrome.open_page("https://example.com/", profile="Missing")
    f = tmp_path / "config.json"
    f.write_text(json.dumps({"chrome_profile": "Missing"}), encoding="utf-8")
    monkeypatch.setattr(config, "SETTINGS_FILE", f)
    with pytest.raises(chrome.ProfileNotFound):
        chrome.open_page("https://example.com/")
    f.write_text(json.dumps({"chrome_profile": ""}), encoding="utf-8")  # empty: nothing opens
    with pytest.raises(chrome.ProfileNotFound):
        chrome.open_page("https://example.com/")
    assert launched == []


def test_double_click_style_opens_send_web_pages_to_that_profile(launched, monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(procenv, "FROZEN", False)
    monkeypatch.setattr(procenv.os, "startfile", started.append, raising=False)
    procenv.shell_open("https://example.com/")
    assert launched[-1][1:] == ["--profile-directory=Profile 10", "https://example.com/"] and started == []
    procenv.shell_open(str(tmp_path))  # a folder still opens in Explorer
    assert started == [str(tmp_path)]


def test_chrome_started_by_a_tool_gets_the_profile(launched, monkeypatch):
    assert chrome.with_profile("https://x") == '--profile-directory="Profile 10" https://x'
    assert chrome.with_profile("") == '--profile-directory="Profile 10"'
    same = '--profile-directory="Profile 10" --new-window'
    assert chrome.with_profile(same) == same
    with pytest.raises(chrome.ProfileNotFound):  # another profile is refused
        chrome.with_profile('--profile-directory="Default" https://x')

    class Proc:
        pid = 1

    cmds = []
    monkeypatch.setattr(act.shutil, "which", lambda t: r"C:\Chrome\chrome.exe")
    monkeypatch.setattr(act.windows, "visible_windows", lambda *a, **k: [])
    monkeypatch.setattr(procenv, "popen", lambda cmd, **kw: cmds.append(cmd) or Proc())
    act.launch_app("chrome", "https://x", 0, lambda: False)
    assert cmds == ['"C:\\Chrome\\chrome.exe" --profile-directory="Profile 10" https://x']


def test_window_profile_label_matches(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "missing.json")
    labels = {1: "junnotarte", 2: "Sam (junnotarte)", 3: "Family", 4: ""}
    monkeypatch.setattr(chrome, "window_profile", lambda hwnd: labels[hwnd])
    assert [chrome.in_profile(h) for h in (1, 2, 3, 4)] == [True, True, False, False]
