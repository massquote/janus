"""One narrow, single-purpose exception to the MetaTrader guard: attaching Janus's own
programs (JanusExport, JanusSignals, JanusExecutor) to the active chart and switching on
the permissions the user asked for.

Everything else in MT4 stays blocked (Buy/Sell/Close/Modify, order windows, F9, raw mouse).
The drag starts on one of the three Navigator entries and ends low in the middle of the active
chart, away from the one-click trading panel (top-left). A drop is not a click.
"""

import time

import win32con
import win32gui
from mcp.server.mcpserver.exceptions import ToolError

from .. import audit
from . import inputs_send, see, windows

PROGRAMS = {"JanusExport": "Indicators", "JanusSignals": "Indicators",
            "JanusExecutor": "Expert Advisors"}


def _mt4():
    for w in windows.visible_windows():
        if w["app"].lower() in ("terminal.exe", "terminal64.exe"):
            return w
    raise ToolError("MetaTrader isn't running.")


def _tree(root, name):
    for info in root.descendants():
        try:
            if info.control_type == "TreeItem" and info.name == name:
                return info
        except Exception:  # noqa: BLE001
            continue
    return None


def _active_chart_rect(main_hwnd):
    """The MDI client's top child = the active chart window."""
    mdi = win32gui.FindWindowEx(main_hwnd, 0, "MDIClient", None)
    if not mdi:
        raise ToolError("Couldn't find MT4's chart area.")
    child = win32gui.GetWindow(mdi, win32con.GW_CHILD)
    if not child:
        raise ToolError("No chart is open in MT4. Open one chart first.")
    l, t, r, b = win32gui.GetWindowRect(child)
    return win32gui.GetWindowText(child), (l, t, r, b)


def _dialog(main_hwnd, before: set, timeout: float = 6.0):
    """A new top-level window owned by MT4 (the program's settings dialog)."""
    import win32process

    _, mt4_pid = win32process.GetWindowThreadProcessId(main_hwnd)
    end = time.time() + timeout
    while time.time() < end:
        found = []

        def visit(h, _):
            if h not in before and win32gui.IsWindowVisible(h):
                if win32process.GetWindowThreadProcessId(h)[1] == mt4_pid and win32gui.GetWindowText(h):
                    found.append(h)
            return True

        win32gui.EnumWindows(visit, None)
        if found:
            return found[0]
        time.sleep(0.2)
    return None


def _all_top(pid_hwnd):
    hs = set()
    win32gui.EnumWindows(lambda h, _: hs.add(h) or True, None)
    return hs


def _button(root, names):
    for info in root.descendants():
        try:
            if info.control_type == "Button" and (info.name or "").strip() in names:
                return info
        except Exception:  # noqa: BLE001
            continue
    return None


def _checkbox(root, contains):
    for info in root.descendants():
        try:
            if info.control_type == "CheckBox" and contains.lower() in (info.name or "").lower():
                return info
        except Exception:  # noqa: BLE001
            continue
    return None


def _toggle_on(info) -> str:
    from pywinauto.controls.uiawrapper import UIAWrapper

    w = UIAWrapper(info)
    state = see._bounded(w.get_toggle_state, 2.0)
    if state == 1:
        return "already on"
    for act in (w.toggle, w.invoke):
        try:
            act()
            break
        except Exception:  # noqa: BLE001
            continue
    time.sleep(0.4)
    state = see._bounded(w.get_toggle_state, 2.0)
    return "on" if state == 1 else f"unclear (state {state})"


def setup(programs: list[str], enable_live_trading: bool, should_stop) -> dict:
    from pywinauto.uia_element_info import UIAElementInfo

    see._com()
    steps: list[str] = []
    mt4 = _mt4()
    main = mt4["handle"]
    from .act import focus_window

    focus_window(main)
    root = UIAElementInfo(main)
    chart_title, (l, t, r, b) = _active_chart_rect(main)
    drop = (l + (r - l) // 2, t + int((b - t) * 0.78))  # low middle of the chart
    steps.append(f'active chart "{chart_title}", drop point {drop}')

    for prog in programs:
        if prog not in PROGRAMS:
            raise ToolError(f"{prog} isn't one of Janus's MT4 programs: {', '.join(PROGRAMS)}")
        if should_stop():
            raise ToolError("STOPPED_BY_USER: F10 was pressed during MT4 setup.")
        folder = _tree(root, PROGRAMS[prog])
        if folder is not None:
            from pywinauto.controls.uiawrapper import UIAWrapper

            see._bounded(UIAWrapper(folder).expand, 2.0)
            time.sleep(0.3)
        item = _tree(root, prog)
        if item is None:
            raise ToolError(f"{prog} isn't in MT4's Navigator (restart MT4 so it rescans).")
        from pywinauto.controls.uiawrapper import UIAWrapper

        see._bounded(UIAWrapper(item).iface_scroll_item.ScrollIntoView, 2.0)
        time.sleep(0.3)
        ir = item.rectangle
        if ir.width() <= 0:
            raise ToolError(f"{prog} is scrolled out of view in the Navigator.")
        start = (ir.left + min(40, ir.width() // 2), ir.top + ir.height() // 2)

        before = _all_top(main)
        inputs_send.drag(start[0], start[1], drop[0], drop[1], "left", 0.6, should_stop)
        dlg = _dialog(main, before)
        if not dlg:
            raise ToolError(f"Dragged {prog} but no settings window opened. Check MT4.")
        title = win32gui.GetWindowText(dlg)
        if prog not in title and "Custom Indicator" not in title and "Expert" not in title:
            raise ToolError(f'Unexpected window "{title}" opened after dragging {prog}; left it untouched.')
        droot = UIAElementInfo(dlg)
        note = ""
        if prog == "JanusExecutor" and enable_live_trading:
            # The Common tab holds "Allow live trading"; select it first.
            for info in droot.descendants():
                try:
                    if info.control_type == "TabItem" and (info.name or "").lower() == "common":
                        see._bounded(UIAWrapper(info).select, 2.0)
                        time.sleep(0.3)
                        break
                except Exception:  # noqa: BLE001
                    continue
            cb = _checkbox(droot, "live trading")
            note = f", Allow live trading: {_toggle_on(cb) if cb else 'checkbox not found'}"
        ok = _button(droot, {"OK", "&OK"})
        if ok is None:
            raise ToolError(f'"{title}" has no OK button; left it open for you.')
        see._bounded(UIAWrapper(ok).invoke, 3.0)
        time.sleep(0.8)
        steps.append(f"attached {prog} via '{title}'{note}")
        audit.record("mt4_setup_attach", program=prog, dialog=title)

    if enable_live_trading:
        root = UIAElementInfo(main)
        at = _checkbox(root, "AutoTrading")
        steps.append(f"AutoTrading: {_toggle_on(at) if at else 'button not found'}")
        audit.record("mt4_setup_autotrading", result=steps[-1])
    return {"steps": steps}
