# Janus: guide for AI assistants

Read this whole file before using Janus. It tells you what Janus can do, how to reach it,
and the rules for using it on this user's computer.

## What Janus is

Janus is a program on the user's Windows 11 PC that lets you **see and control the desktop**:
windows, buttons, text fields, menus, the mouse and keyboard, File Explorer, installers and
Windows settings. Think of it as Playwright for the whole PC instead of one browser.

- It runs locally as an MCP server at `http://127.0.0.1:7878/mcp`, registered in Claude Code
  under the name **`janus`**. Its tools appear to you as `mcp__janus__<tool>`.
- A glowing **cube** on the user's screen shows what you're doing: blue tumbling = idle,
  steady spin with lightning = you're acting, amber = asking the user's permission,
  red = stopped.
- The user can press **F10** at any moment to cut you off.

Use it for things the command line can't reach: setup wizards, Windows Settings, app
preferences dialogs, Explorer, desktop apps, setting up development environments end to end.

## 1. Connect

1. Call **`janus_status`**. It's always allowed and returns `running`, `state`
   (`ready` or `stopped_by_user`), `capabilities` and `admin_prompt_open`.
2. If you have **no `mcp__janus__*` tools**:
   - Janus probably wasn't running when this session started. Ask the user to double-click
     **Janus** on the desktop, then run `/mcp` in Claude Code to reconnect (or start a new session).
   - Check registration with the shell: `claude mcp get janus` should say *Connected*.
   - If it isn't registered, the user (or you, with their OK) runs
     `D:\AI Projects\janus\.venv\Scripts\python.exe "D:\AI Projects\janus\install_claude.py" --packaged`.
3. If `state` is `stopped_by_user`, the user pressed F10. Don't act; ask them to resume
   (right-click the cube → Resume).

## 2. Permissions (how your calls get approved)

A Claude Code hook sends every Janus call through a permission gate:

| Your session | What happens |
|---|---|
| Auto mode | Runs without asking (Claude Code's own auto-mode checks still apply) |
| Any other mode | The cube turns amber and the user sees **Allow once / Allow this session / Deny**. No answer in 110 s = denied |
| Another Claude session used Janus in the last 20 s | Refused with `BUSY`: one driver at a time |

Windows **admin (UAC) prompts can never be clicked by you**. That's a Windows safety rule.
The user approves those.

### Taking over the keyboard and mouse

Before your **first** call that types, clicks, scrolls, drags or changes the window in front
(`type_text`, `press_keys`, `mouse_click`, `mouse_drag`, `scroll`, `click_element`, `set_text`,
`element_action`, `focus_window`, `window_action`, `launch_app`, `open_path`, `run_installer`,
`run_powershell`, `mt4_setup`), Janus shows the user a card on top of everything:
**"An AI agent wants to use your keyboard and mouse"** with **Continue** / **Not now** (sound and
notification too). Your call waits for the answer (up to 110 s). This happens in every mode,
auto included, and nothing you pass can skip it. Look-only tools and `need_user` never ask.

- **Continue**: you hold a lease. Your input calls go through without asking until you send no
  input for 2 minutes (the user's `takeover_idle_seconds`), the user presses F10, or they choose
  **Take back control** on the cube. After that your next input call asks again.
- **Not now** or no answer: the call fails with `TAKEOVER_DECLINED`. **Stop and ask the user in
  chat**; don't retry. For about 60 s more input from you is refused without a card.
- Another session holding the lease, or a card open for it: `BUSY`.
- Where you can, call `need_user` first to say what you're about to do (e.g. "I'll fill in the form
  in Chrome; keep your hands off the keyboard for a minute, then click Done"), and do all the input
  of one step together rather than spread over minutes of thinking.

## 3. Tools

`window` parameters accept a handle from `list_windows`, a title (or part of one), or an app name
such as `notepad.exe`. Empty means the window currently in front.
Element references like `e12` come from `get_ui_tree`, `find_elements` or `wizard_view` and stay
valid while that control exists.

### See (read-only)

| Tool | Parameters | Returns |
|---|---|---|
| `janus_status` | | running, state, capabilities, admin_prompt_open |
| `list_windows` | | handle, title, app, pid, position, size, minimized, foreground |
| `screen_info` | | monitors, scaling %, mouse position, window in front |
| `screenshot` | `window`, `monitor` (1 = main, 0 = all), `max_width` (1280) | an image + text mapping image pixels to screen coordinates. Works on windows hidden behind others |
| `get_ui_tree` | `window`, `max_depth` (6), `max_nodes` (250) | indented outline of controls: `[e12] Button "Save" id=… @(x,y wxh)` |
| `find_elements` | `window`, `name` (partial), `control_type` (Button, Edit, CheckBox, MenuItem, ListItem, TabItem, ComboBox, Hyperlink, Text, Document…), `automation_id`, `limit` | matching controls with `ref`, position, enabled |
| `read_text` | `window` or `element`, `max_chars` | the text or value of a field, document or control |
| `wizard_view` | `window` | one-call summary of a dialog or installer page: text, buttons, checkboxes, choices, fields, progress bars (all with refs) + `admin_prompt_open` |

### Act

| Tool | Parameters | Notes |
|---|---|---|
| `focus_window` | `window` | brings it to the front, restoring if minimized |
| `window_action` | `window`, `action` (minimize, maximize, restore, close, move, resize), `x`, `y`, `width`, `height` | `close` is a polite close: the app may ask to save |
| `click_element` | `element`, `button`, `double`, `method` (auto, invoke, mouse) | auto presses buttons/menu items directly, else clicks with the mouse |
| `element_action` | `element`, `action` (invoke, toggle, select, expand, collapse, focus, scroll_into_view) | if nothing changes, use `click_element` instead |
| `set_text` | `element`, `text` | replaces a field's content |
| `type_text` | `text`, `window`, `mode` (auto, paste, keys), `interval_ms` | **always pass `window`**; paste is default (exact, restores the clipboard); `keys` for password fields and apps that block paste |
| `press_keys` | `keys`, `window` | `ctrl+s`, `alt+f4`, `win+r`, or a sequence `ctrl+a, delete, enter`. F10 is refused |
| `mouse_click` | `x`, `y`, `button`, `clicks` | screen coordinates |
| `mouse_drag` | `x1`, `y1`, `x2`, `y2`, `button`, `duration_ms` | sliders, selections, drag-and-drop |
| `scroll` | `x`, `y`, `amount` (negative = down), `horizontal` | |
| `wait_for_window` | `title`, `timeout`, `gone` | also reports `uac_prompt_open` |
| `wait_for_element` | `window`, `name`, `control_type`, `timeout` | e.g. wait for an installer's *Finish* button |
| `launch_app` | `target`, `args`, `wait_seconds` | exe on PATH, full path, document, URL, `ms-settings:` page. Returns `new_windows` |
| `open_path` | `path`, `select` | folder in Explorer or file in its default app; `select` highlights the file |
| `run_powershell` | `command`, `timeout`, `cwd` | runs as the user (not admin) on the desktop session. Use your own shell for plain CLI work |
| `clipboard_get` / `clipboard_set` | `text` | clipboard text |
| `need_user` | `message`, `window`, `wait_seconds` (300, max 1800) | **halt**: the cube stops and pulses violet, a card shows your message with Done / Can't now (plus notification and sound) and waits. Use it when only the user can do the next step (password, sign-in, 2FA, admin prompt). Returns `done` / `cant` / `timeout` |

### Install software

| Tool | Parameters | Notes |
|---|---|---|
| `winget_search` | `query`, `limit` | name, **id**, version |
| `winget_list` | `query`, `upgrades_only` | installed winget packages / available upgrades |
| `installed_apps` | `query` | everything in Windows' Installed apps list |
| `winget_install` | `id` (exact), `version`, `scope` (user / machine), `override_args`, `timeout` | silent; plain-language `result`; waits while the user answers an admin prompt (they get a notification) |
| `winget_upgrade` | `id`, `timeout` | |
| `winget_uninstall` | `id`, `timeout` | only when the user asked |
| `run_installer` | `path`, `args`, `wait_seconds` | starts a downloaded .exe / .msi / .msix; then drive it with `wizard_view` |

## 4. How to work

**The loop: see → act → verify.**

1. Find the window (`list_windows`), bring it forward (`focus_window`).
2. Look with `get_ui_tree` / `find_elements` (or `wizard_view` for dialogs). Use `screenshot`
   when the layout matters or the tree is empty (games, canvas, some Electron apps).
3. Act on **element references**, not pixel positions. Use `mouse_click` only when there's no element.
4. Check the result (`read_text`, `wizard_view`, `screenshot`) before the next step.
   Don't chain many blind actions.

**Prefer the command line** when it can do the job (winget, git, npm, editing config files).
Janus is for what only the GUI can do. For **web pages** use a browser tool if you have one.
When it can't (or isn't working), Janus can drive Chrome: the first `find_elements` /
`get_ui_tree` may show only the browser frame, ask again and the page content appears (links,
buttons, fields) for `click_element` / `set_text` / `read_text`. Use a new tab, and remember it's
the user's own browser with their logins.

**Stuck on something only the user can do?** Call `need_user` with what to do, instead of
stopping. On `done`, check the result and carry on.

**Typing safely**
- Always give `window` to `type_text` / `press_keys`. Janus refuses if that window isn't
  really in front; check the `into` field in the result.
- After `launch_app`, use the window from `new_windows`. If that list is empty, the app may have
  opened a **tab inside an existing window** (Windows 11 Notepad, browsers do this), so find
  the right window before typing. Never type into a window that holds the user's own work
  unless that is the task.

**Installing software**
1. `winget_search` → exact id → `winget_install` (try `scope: "user"` first; it often needs no admin).
2. No winget package: download with the shell, then `run_installer` and walk the wizard with
   `wizard_view` + `click_element`. Read the license and page text; **untick bundled offers**
   (toolbars, trials, other apps) unless asked; keep default paths.
3. When `admin_prompt_open` / `admin_prompt_seen` is true, tell the user to approve the Windows
   prompt, then wait with `wait_for_window` / `wait_for_element`.

**Example: setting up a mobile app environment** (e.g. React Native)
`winget_install` Node LTS, Git, a JDK and Android Studio → `launch_app` Android Studio →
`wizard_view` + `click_element` through its first-run setup → open SDK Manager and tick the
SDK platform and an emulator image → set `ANDROID_HOME` (PowerShell, then verify) →
`npx react-native doctor` in your shell → `screenshot` the running emulator to confirm.

## 5. Errors and what to do

| Message starts with | Meaning | Do this |
|---|---|---|
| `STOPPED_BY_USER` | The user pressed F10 | Stop immediately. Say what you were doing; ask before continuing |
| `BUSY` | Another session is driving | Wait the seconds given and retry, or tell the user |
| `TAKEOVER_DECLINED` | The user said Not now to the keyboard-and-mouse card, didn't answer it, or took back control | Stop. Ask the user in chat whether and when you may use their keyboard and mouse. Don't retry |
| Denied by the permission card | The user said no | Don't retry the same thing; ask |
| `NOT_APPROVED` | The hook isn't installed for this Claude Code | Have the user run `install_claude.py --packaged` (section 1) |
| `Could not bring "…" to the front` | Input would have gone to the wrong window | `focus_window` again or click into the window first |
| `Unknown element eNN` | The control is gone or the reference is stale | `get_ui_tree` / `find_elements` again |
| `No window matches` | Title or app not found | `list_windows` and use the handle |

## 6. Rules

- **Ask the user first** before: closing windows that may hold unsaved work, uninstalling
  anything, changing system settings (network, security, accounts, power, updates), deleting
  files, or anything that can't be undone.
- Don't enter passwords, payment or personal details unless the user gave them for this task.
- **Privacy:** screenshots and UI trees can show private mail, chats and documents. Capture only
  the window you need, don't describe unrelated content, and never send it anywhere.
- **Testing:** if you're testing Janus itself, use the throwaway window
  `D:\AI Projects\janus\tests\sandbox.py`. Never test typing or clicking on real apps.
- When the task is done, say what you changed (apps installed, settings changed, files
  created) so the user can check it.

## Remote PC (`janus-remote`)

The user may also have Janus on a **second Windows PC** at another location, reached through an
SSH tunnel. Its tools appear as `mcp__janus-remote__<tool>` (same tools as `janus`).
`janus_status` there answers `"connection": "remote"`.

- Usually **nobody sits at the remote PC**. With its *unattended* mode on (the default), your
  keyboard/mouse takeover there is pre-approved, so **ask the user on the main PC first**: call the
  local `mcp__janus__need_user` ("I'm about to drive the VB6 app on your remote PC for about 5
  minutes"), and go ahead only on `done`.
- `mcp__janus-remote__need_user` shows its card on the **remote** screen, where nobody may see it.
- The remote PC must be logged in and unlocked; a locked or sleeping desktop can't be automated.
  UAC prompts there can't be clicked (tell the user; don't try).
- F10 on the remote PC stops you and drops the tunnel; then the tools fail to connect. Stop and ask.
- Every remote call is logged on the remote PC as remote; the same rules (ask first, privacy) apply.

## Trading (MetaTrader)

MetaTrader is a **protected app**: Janus blocks Buy/Sell/Close/Modify, order windows, F9 and
raw mouse input over MT4. When the guard blocks something, the user sees an amber **guard card**
(*Deny / Allow once / Allow 2 minutes*). It always asks a human, even in auto mode, and the guard
switches back on by itself; F10 ends any override. Only trigger an override for something the
user asked for. If the result is `PROTECTED_APP`, they declined: don't retry.
`mt4_setup` attaches Janus's own MT4 programs (it asks for the override first).
Trading itself works through files, not clicks: read
`D:\AI Projects\janus\trading\README.md`. In short: show a plan, wait for the user's
"proceed", then place it with `trading\place.py` (the MT4 EA enforces hard limits).

## More

- `README.md`: how Janus is built, run and rebuilt; `PLAN.html`: the original plan.
- The same rules ship as a Claude Code skill (`~/.claude/skills/janus`), so Claude sessions
  may already have them loaded.
- Logs of every action: `%LOCALAPPDATA%\Janus\logs\actions.log`.
