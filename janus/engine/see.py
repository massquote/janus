"""Perception: screenshots, the UI Automation tree, element search, text reading.

Element references ("e12") from get_ui_tree/find_elements stay valid while the control exists
(the newest 3000 are kept); the action tools take these references.
"""

import ctypes
import io
import itertools
import sys
import threading

sys.coinit_flags = 0  # COINIT_MULTITHREADED: tools run on worker threads, not Qt's thread

import mss  # noqa: E402
import pythoncom  # noqa: E402
import win32api  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
import win32ui  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from PIL import Image as PILImage  # noqa: E402

from . import windows  # noqa: E402

user32 = ctypes.windll.user32
PW_RENDERFULLCONTENT = 0x2

_refs: dict[str, object] = {}  # "e12" -> pywinauto UIAElementInfo
_ref_ids = itertools.count(1)
_lock = threading.Lock()


def _com() -> None:
    """Each worker thread needs COM before talking to UI Automation."""
    try:
        pythoncom.CoInitializeEx(pythoncom.COINIT_MULTITHREADED)
    except pythoncom.com_error:
        pass  # already initialised on this thread


# ---------------------------------------------------------------- screenshots
def _print_window(hwnd: int, w: int, h: int) -> PILImage.Image | None:
    """Capture a window's own pixels, even when other windows cover it."""
    hwnd_dc = win32gui.GetWindowDC(hwnd)
    src = win32ui.CreateDCFromHandle(hwnd_dc)
    mem = src.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src, w, h)
    mem.SelectObject(bmp)
    try:
        if not user32.PrintWindow(hwnd, mem.GetSafeHdc(), PW_RENDERFULLCONTENT):
            return None
        info = bmp.GetInfo()
        img = PILImage.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]),
                                  bmp.GetBitmapBits(True), "raw", "BGRX", 0, 1)
        return None if img.getbbox() is None else img  # all black means it failed
    finally:
        win32gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        src.DeleteDC()
        win32gui.ReleaseDC(hwnd, hwnd_dc)


def _grab(left: int, top: int, width: int, height: int) -> PILImage.Image:
    with mss.MSS() as sct:
        g = sct.grab({"left": left, "top": top, "width": width, "height": height})
        return PILImage.frombytes("RGB", g.size, g.rgb)


def screenshot(window: str | int | None, monitor: int, max_width: int) -> tuple[bytes, dict]:
    if window not in (None, ""):
        win = windows.resolve(window)
        if win["minimized"]:
            raise ToolError(f'"{win["title"]}" is minimized. Restore it first (phase 5: focus_window).')
        x, y, w, h = win["x"], win["y"], win["width"], win["height"]
        img = _print_window(win["handle"], w, h) or _grab(x, y, w, h)
        label = f'window "{win["title"]}" ({win["app"]}, handle {win["handle"]})'
    else:
        with mss.MSS() as sct:
            mons = sct.monitors  # [0] = all monitors together, [1..] = each monitor
            if not 0 <= monitor < len(mons):
                raise ToolError(f"Monitor {monitor} doesn't exist; there are {len(mons) - 1} (0 = all).")
            m = mons[monitor]
        x, y, w, h = m["left"], m["top"], m["width"], m["height"]
        img = _grab(x, y, w, h)
        label = "all monitors" if monitor == 0 else f"monitor {monitor}"

    scale = min(1.0, max_width / img.width) if max_width else 1.0
    if scale < 1.0:
        img = img.resize((round(img.width * scale), round(img.height * scale)), PILImage.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=82)
    meta = {
        "label": label, "screen_x": x, "screen_y": y, "screen_width": w, "screen_height": h,
        "image_width": img.width, "image_height": img.height, "scale": round(scale, 4),
    }
    return buf.getvalue(), meta


def screen_info() -> dict:
    with mss.MSS() as sct:
        mons = [
            {"monitor": i, "x": m["left"], "y": m["top"], "width": m["width"], "height": m["height"]}
            for i, m in enumerate(sct.monitors) if i > 0
        ]
    cx, cy = win32api.GetCursorPos()
    dpi = user32.GetDpiForSystem() if hasattr(user32, "GetDpiForSystem") else 96
    fg = win32gui.GetForegroundWindow()
    return {
        "monitors": mons,
        "scaling_percent": round(dpi / 96 * 100),
        "cursor": {"x": cx, "y": cy},
        "foreground_window": win32gui.GetWindowText(fg) if fg else None,
        "virtual_screen": {
            "x": win32api.GetSystemMetrics(win32con.SM_XVIRTUALSCREEN),
            "y": win32api.GetSystemMetrics(win32con.SM_YVIRTUALSCREEN),
            "width": win32api.GetSystemMetrics(win32con.SM_CXVIRTUALSCREEN),
            "height": win32api.GetSystemMetrics(win32con.SM_CYVIRTUALSCREEN),
        },
    }


# ---------------------------------------------------------------- UI Automation
def _root(window):
    from pywinauto.uia_element_info import UIAElementInfo

    win = windows.resolve(window)
    return win, UIAElementInfo(win["handle"])


MAX_REFS = 3000


def _ref(info) -> str:
    ref = f"e{next(_ref_ids)}"
    _refs[ref] = info
    while len(_refs) > MAX_REFS:  # forget the oldest
        del _refs[next(iter(_refs))]
    return ref


def element(ref: str):
    """Look up a reference from the last tree/search (used by phase 5 actions too)."""
    info = _refs.get(ref)
    if info is None:
        raise ToolError(f"Unknown element {ref}. Get fresh references with get_ui_tree or find_elements.")
    return info


def _describe(info) -> dict:
    r = info.rectangle
    return {
        "type": info.control_type or "?",
        "name": (info.name or "")[:120],
        "automation_id": info.automation_id or "",
        "class": info.class_name or "",
        "x": r.left, "y": r.top, "width": r.width(), "height": r.height(),
        "enabled": bool(info.enabled),
        "visible": bool(info.visible),
    }


def _line(ref: str, d: dict, depth: int) -> str:
    bits = [f'{"  " * depth}[{ref}] {d["type"]}']
    if d["name"]:
        bits.append(f'"{d["name"]}"')
    if d["automation_id"]:
        bits.append(f'id={d["automation_id"]}')
    if not d["enabled"]:
        bits.append("disabled")
    bits.append(f'@({d["x"]},{d["y"]} {d["width"]}x{d["height"]})')
    return " ".join(bits)


# Containers that are mostly noise unless named.
_SKIP_UNNAMED = {"Pane", "Group", "Custom"}


def ui_tree(window, max_depth: int, max_nodes: int) -> str:
    _com()
    with _lock:
        win, root = _root(window)
        lines = [f'Window "{win["title"]}" ({win["app"]}, handle {win["handle"]})']
        count = 0
        truncated = False

        def walk(info, depth: int) -> None:
            nonlocal count, truncated
            if depth > max_depth:
                return
            try:
                kids = info.children()
            except Exception:
                return
            for kid in kids:
                if count >= max_nodes:
                    truncated = True
                    return
                try:
                    d = _describe(kid)
                except Exception:
                    continue
                if not d["visible"] or d["width"] <= 0:
                    continue
                if d["type"] in _SKIP_UNNAMED and not d["name"] and not d["automation_id"]:
                    walk(kid, depth)  # flatten anonymous containers
                    continue
                lines.append(_line(_ref(kid), d, depth))
                count += 1
                walk(kid, depth + 1)

        walk(root, 1)
        if truncated:
            lines.append(f"... stopped at {max_nodes} elements. Use find_elements, or a larger max_nodes.")
        return "\n".join(lines)


def find_elements(window, name: str, control_type: str, automation_id: str, limit: int) -> list[dict]:
    _com()
    with _lock:
        win, root = _root(window)
        name_q, type_q, id_q = name.lower(), control_type.lower(), automation_id.lower()
        out: list[dict] = []
        for info in root.descendants():
            try:
                d = _describe(info)
            except Exception:
                continue
            if name_q and name_q not in d["name"].lower():
                continue
            if type_q and type_q != d["type"].lower():
                continue
            if id_q and id_q != d["automation_id"].lower():
                continue
            if not d["visible"]:
                continue
            out.append({"ref": _ref(info), **d})
            if len(out) >= limit:
                break
        return out


def _bounded(fn, seconds: float):
    """Call a UI Automation getter but give up after `seconds` (some apps never answer).
    Returns None on error or timeout."""
    box: dict = {}

    def run():
        _com()
        try:
            box["v"] = fn()
        except Exception:  # noqa: BLE001
            pass

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    return box.get("v")


def read_text(window, ref: str, max_chars: int) -> dict:
    _com()
    from pywinauto.controls.uiawrapper import UIAWrapper

    with _lock:
        info = element(ref) if ref else _root(window)[1]
        w = UIAWrapper(info)
        texts: list[str] = []
        for get in (
            lambda: w.iface_value.CurrentValue,
            lambda: w.iface_text.DocumentRange.GetText(max_chars),
            lambda: w.legacy_properties().get("Value"),
        ):
            t = _bounded(get, 3.0)
            if t and t not in texts:
                texts.append(str(t))
        if not texts:
            t = _bounded(w.window_text, 3.0)
            if t:
                texts.append(str(t))
        if not texts:  # e.g. a whole window: collect visible text children
            for kid in info.descendants():
                if kid.control_type in ("Text", "Edit", "Document", "Hyperlink") and kid.name:
                    texts.append(kid.name)
                if sum(len(t) for t in texts) > max_chars:
                    break
        text = "\n".join(texts)
        return {"element": ref or "window", "type": info.control_type, "name": info.name,
                "text": text[:max_chars], "truncated": len(text) > max_chars}
