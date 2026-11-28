"""Installing software: winget, raw installers, and a one-call view of setup wizards."""

import os
import re
import subprocess
import time

import psutil
from mcp.server.mcpserver.exceptions import ToolError

from . import act, procenv, see, windows

WINGET_FLAGS = ["--accept-source-agreements", "--disable-interactivity"]

# Common winget exit codes (as unsigned hex) -> plain meaning
WINGET_CODES = {
    0: "success",
    0x8A15002B: "already installed, and no newer version is available",
    0x8A150014: "no package matched that id",
    0x8A15000F: "the package source could not be reached (network?)",
    0x8A150010: "the installer hash didn't match (download problem or changed package)",
    0x8A150049: "the installer requires the app to be closed first",
    0x8A150056: "the package is already installed (use winget_upgrade)",
    0x8A150061: "the package is pinned and can't be upgraded",
    0x8A15010C: "the installer failed because a reboot is required first",
    0x8A150109: "the installer was cancelled (an admin prompt may have been declined)",
    0x8A150101: "another installation is already running; try again after it finishes",
    0x8A150011: "multiple packages matched; use the exact id",
}
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SPINNER = re.compile(r"^\s*[-\\|/]?\s*$")  # a lone spinner frame (not a table's ----- rule)


def _clean(out: str) -> str:
    """Strip progress bars and spinners winget draws with carriage returns."""
    lines = []
    for raw in _ANSI.sub("", out).replace("\r\n", "\n").split("\n"):
        line = raw.split("\r")[-1].rstrip()  # keep only the final state of a redrawn line
        if not line or _SPINNER.match(line) or re.search(r"[█▒]{3,}", line):
            continue
        lines.append(line)
    return "\n".join(lines)


def _parse_table(out: str) -> list[dict]:
    """Parse winget's fixed-width tables using the header's column positions."""
    lines = _clean(out).split("\n")
    for i, line in enumerate(lines):
        if i + 1 < len(lines) and set(lines[i + 1].strip()) == {"-"} and "Id" in line:
            header, rows = line, lines[i + 2:]
            break
    else:
        return []
    names = header.split()
    starts = [header.index(n) for n in names]
    out_rows = []
    for row in rows:
        if not row.strip() or row.startswith(("No ", "The following", "…")) or set(row.strip()) == {"-"}:
            continue
        item = {}
        for j, n in enumerate(names):
            end = starts[j + 1] if j + 1 < len(names) else None
            item[n.lower()] = row[starts[j]:end].strip()
        if item.get("id"):
            out_rows.append(item)
    return out_rows


def _winget(args: list[str], timeout: float, should_stop, notify=None, label: str = "") -> dict:
    if not _which("winget"):
        raise ToolError("winget isn't available on this PC (install 'App Installer' from the Microsoft Store).")
    proc = procenv.popen(
        ["winget", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    chunks: list[bytes] = []

    import threading

    def pump():
        for chunk in iter(lambda: proc.stdout.read(4096), b""):
            chunks.append(chunk)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    started, end = time.time(), time.time() + timeout
    saw_uac = notified = False
    while proc.poll() is None:
        if should_stop() or time.time() > end:
            for child in psutil.Process(proc.pid).children(recursive=True):
                child.kill()
            proc.kill()
            reader.join(2)
            return {"exit_code": None, "result": "STOPPED_BY_USER (F10)" if should_stop() else
                    f"timed out after {timeout:g}s", "output": _clean(_decode(chunks))[-4000:],
                    "admin_prompt_seen": saw_uac}
        if act.uac_pending():
            saw_uac = True
            if notify and not notified:
                notify("Windows needs your approval",
                       f"{label or 'An installer'} is waiting for the admin prompt. Approve or decline it.")
                notified = True
        time.sleep(0.3)
    reader.join(5)
    code = proc.returncode & 0xFFFFFFFF
    return {
        "exit_code": f"0x{code:08X}" if code > 255 else code,
        "result": WINGET_CODES.get(code, "failed (see output)" if code else "success"),
        "output": _clean(_decode(chunks)),  # callers trim what they return
        "seconds": round(time.time() - started),
        "admin_prompt_seen": saw_uac,
    }


def _decode(chunks: list[bytes]) -> str:
    data = b"".join(chunks)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp437", errors="replace")


def _which(name: str) -> bool:
    import shutil

    return shutil.which(name) is not None


def winget_search(query: str, limit: int, should_stop) -> dict:
    r = _winget(["search", query, *WINGET_FLAGS], 90, should_stop)
    rows = _parse_table(r["output"])
    return {"query": query, "results": rows[:limit], "more": max(0, len(rows) - limit),
            "note": "" if rows else r["output"][-300:]}


def winget_list(query: str, upgrades_only: bool, should_stop) -> dict:
    args = ["upgrade", *WINGET_FLAGS] if upgrades_only else ["list", *([query] if query else []), *WINGET_FLAGS]
    r = _winget(args, 120, should_stop)
    rows = _parse_table(r["output"])
    if upgrades_only and query:
        rows = [x for x in rows if query.lower() in (x.get("name", "") + x.get("id", "")).lower()]
    return {"packages": rows[:300], "count": len(rows)}


def winget_install(pkg_id: str, version: str, scope: str, extra: str, timeout: float,
                   should_stop, notify) -> dict:
    args = ["install", "--id", pkg_id, "--exact", "--silent", "--accept-package-agreements", *WINGET_FLAGS]
    if version:
        args += ["--version", version]
    if scope in ("user", "machine"):
        args += ["--scope", scope]
    if extra:
        args += ["--override", extra]
    r = _winget(args, timeout, should_stop, notify, pkg_id)
    r["package"] = pkg_id
    r["output"] = r["output"][-4000:]
    return r


def winget_upgrade(pkg_id: str, timeout: float, should_stop, notify) -> dict:
    args = ["upgrade", "--id", pkg_id, "--exact", "--silent", "--accept-package-agreements", *WINGET_FLAGS]
    r = _winget(args, timeout, should_stop, notify, pkg_id)
    r["package"] = pkg_id
    r["output"] = r["output"][-4000:]
    return r


def winget_uninstall(pkg_id: str, timeout: float, should_stop, notify) -> dict:
    args = ["uninstall", "--id", pkg_id, "--exact", "--silent", *WINGET_FLAGS]
    r = _winget(args, timeout, should_stop, notify, pkg_id)
    r["package"] = pkg_id
    r["output"] = r["output"][-4000:]
    return r


def run_installer(path: str, args: str, wait_seconds: float, should_stop) -> dict:
    p = os.path.expandvars(os.path.expanduser(path))
    if not os.path.isfile(p):
        raise ToolError(f"Installer not found: {p}")
    ext = os.path.splitext(p)[1].lower()
    if ext == ".msi":
        return act.launch_app("msiexec", f'/i "{p}" {args}'.strip(), wait_seconds, should_stop)
    if ext not in (".exe", ".msix", ".appx", ".msixbundle", ".appxbundle"):
        raise ToolError("run_installer takes .exe, .msi or .msix/.appx files.")
    if ext == ".exe":
        return act.launch_app(p, args, wait_seconds, should_stop)
    return act.launch_app(p, "", wait_seconds, should_stop)  # the App Installer window opens


# ---------------------------------------------------------------- setup wizards
_INTERESTING = {"Button", "CheckBox", "RadioButton", "Edit", "ComboBox", "ProgressBar",
                "Text", "Hyperlink", "Document", "ListItem", "TabItem"}


def wizard_view(window) -> dict:
    """Everything needed to drive a setup wizard page, in one call."""
    see._com()
    from pywinauto.controls.uiawrapper import UIAWrapper

    win, root = see._root(window)
    texts, buttons, checks, radios, fields, progress = [], [], [], [], [], []
    for info in root.descendants():
        try:
            ctype = info.control_type
            if ctype not in _INTERESTING or not info.visible:
                continue
            name = (info.name or "").strip()
            r = info.rectangle
            if r.width() <= 0 or r.height() <= 0:
                continue
        except Exception:  # noqa: BLE001
            continue
        if ctype in ("Text", "Document", "Hyperlink"):
            if name and name not in texts:
                texts.append(name[:400])
            continue
        if ctype == "Button":
            try:
                if info.parent and info.parent.control_type == "TitleBar":
                    continue  # the window's own minimize/maximize/close
            except Exception:  # noqa: BLE001
                pass
        ref = see._ref(info)
        entry = {"ref": ref, "name": name, "enabled": bool(info.enabled)}
        w = UIAWrapper(info)
        if ctype == "Button":
            buttons.append(entry)
        elif ctype == "CheckBox":
            entry["checked"] = see._bounded(w.get_toggle_state, 2.0) == 1
            checks.append(entry)
        elif ctype in ("RadioButton", "ListItem", "TabItem"):
            entry["selected"] = bool(see._bounded(w.is_selected, 2.0))
            radios.append(entry)
        elif ctype in ("Edit", "ComboBox"):
            entry["value"] = see._bounded(lambda: w.iface_value.CurrentValue, 2.0)
            fields.append(entry)
        elif ctype == "ProgressBar":
            entry["percent"] = see._bounded(lambda: w.iface_range_value.CurrentValue, 2.0)
            progress.append(entry)
    return {
        "window": {"title": win["title"], "app": win["app"], "handle": win["handle"]},
        "text": texts[:40],
        "buttons": buttons, "checkboxes": checks, "choices": radios, "fields": fields,
        "progress": progress,
        "admin_prompt_open": act.uac_pending(),
        "tip": "Read the text before agreeing to anything. Untick offers for extra software "
               "(toolbars, other apps) unless the user asked for them.",
    }


def installed_apps(query: str) -> list[dict]:
    """Apps in Windows' uninstall list (includes ones winget doesn't know)."""
    import winreg

    out, seen = [], set()
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    q = query.lower()
    for hive, path in roots:
        try:
            key = winreg.OpenKey(hive, path)
        except OSError:
            continue
        for i in range(winreg.QueryInfoKey(key)[0]):
            try:
                sub = winreg.OpenKey(key, winreg.EnumKey(key, i))

                def val(n, sub=sub):
                    try:
                        return winreg.QueryValueEx(sub, n)[0]
                    except OSError:
                        return ""

                name = val("DisplayName")
                if not name or (q and q not in name.lower()) or name in seen:
                    continue
                seen.add(name)
                out.append({"name": name, "version": val("DisplayVersion"), "publisher": val("Publisher"),
                            "location": val("InstallLocation"),
                            "scope": "user" if hive == winreg.HKEY_CURRENT_USER else "machine"})
            except OSError:
                continue
    return sorted(out, key=lambda x: x["name"].lower())[:300]
