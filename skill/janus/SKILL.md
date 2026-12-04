---
name: janus
description: Drive the user's Windows desktop through the Janus MCP tools (mcp__janus__*) - see windows, click, type, install software, run setup wizards. Use when a task needs GUI work the CLI can't do (installers, settings dialogs, Explorer, desktop apps), or when the user says "use janus". Covers the see-act-verify loop, safe typing, installers and admin prompts, F10 stops, and privacy.
---

# Using Janus

Janus is a local MCP server that lets you see and control the user's Windows desktop. A
glowing cube on their screen shows when you're acting. They can press **F10** at any time to
cut you off.

## When to use it

- **Use the CLI first.** If a shell command can do the job (`winget`, `git`, config files,
  `npm`), do that. Janus is for what the CLI can't reach: setup wizards, Windows Settings,
  app preferences, Explorer, dialogs, desktop apps.
- Web pages: use a browser tool first (Playwright, Claude in Chrome). When it fails or can't
  reach something, Janus can drive the user's Chrome: see "Web pages in Chrome" below.
- Start every Janus task with `janus_status`. If it isn't available, Janus isn't running;
  tell the user to double-click **Janus** on the desktop.

## Taking over the keyboard and mouse (Janus asks the user first)

Before your **first** input call (`type_text`, `press_keys`, `mouse_click`, `mouse_drag`, `scroll`,
`click_element`, `set_text`, `element_action`, `focus_window`, `window_action`, `launch_app`,
`open_path`, `run_installer`, `run_powershell`, `mt4_setup`) Janus shows the user a card:
**"An AI agent wants to use your keyboard and mouse"**, **Continue** / **Not now**. Your call waits (up
to 110 s). It happens in every mode, auto included, and no parameter skips it. Look-only tools
(`screenshot`, `find_elements`, `get_ui_tree`, `read_text`, `list_windows`, `wizard_view`, ...) and
`need_user` never ask.
- **Continue** gives your session a lease: later input calls don't ask, until you've sent no
  input for 2 minutes (the user can change `takeover_idle_seconds`), the user presses F10, or they
  click **Take back control** on the cube. Then the next input call asks again.
- **`TAKEOVER_DECLINED`** (Not now, no answer, or they took back control): **stop and ask the user
  in chat** whether and when you may use their keyboard and mouse. Don't retry; for about 60 s
  Janus refuses your input anyway.
- `BUSY` on an input call: another session holds the keyboard and mouse.
- Good practice: call `need_user` first to say what you're about to do ("I'll fill in the form in
  Chrome; take your hands off the keyboard, then click Done"), then do the step's input together.

## When you're stuck: `need_user` (don't just stop)

If the next step needs something only the user can do (password or passphrase, sign-in, 2FA
code, a Windows admin prompt, plugging something in, a decision), call **`need_user`** instead of
ending your turn:
- `message`: one or two plain sentences saying exactly what to do, e.g. "Type your passphrase in
  the Cygwin window and press Enter, then click Done." Never ask for the secret itself.
- `window`: the window they need; it's brought to the front so they can act at once.
- The cube halts (still, pulsing violet), a card shows the message with **Done** / **Can't now**,
  the tray pops a notification and Windows plays a sound. It waits (default 300 s, max 1800).
- `done` → check the result (`screenshot` / `read_text`) and carry on by yourself.
  `cant` or `timeout` → stop and say in chat what you're waiting for.

## Web pages in Chrome (when browser tools can't)

- **One Chrome profile only.** Every Chrome window you open or act in must be the profile named by
  Janus's `chrome_profile` setting (`%LOCALAPPDATA%\Janus\config.json`, default "junnotarte").
  URLs and HTML files given to `launch_app` / `open_path` already open there, and `launch_app chrome`
  gets the right `--profile-directory=<folder>` added (the folder of that profile name in Chrome's
  `Local State`). Never start Chrome in another profile or through the default browser. Before
  acting in an existing Chrome window, check its profile button shows that profile; if not, open a
  new window in it instead.
- Chrome shows page content to Windows accessibility on request. The **first** `find_elements` /
  `get_ui_tree` on a Chrome window may return only the browser frame; ask again and the page
  appears (`Document`, `Hyperlink`, `Button`, `Edit`, `ComboBox`, `ListItem`...).
- Navigate in a **new tab** (`press_keys` `ctrl+t` with `window`, then type the URL + Enter), not
  in the user's open tabs. The address bar is the Edit "Address and search bar".
- Act with `find_elements` (name + control_type) → `click_element` / `set_text`; read with
  `read_text` on an element or the Document. `scroll`, and `screenshot` + `mouse_click`, for
  canvas or custom widgets.
- Only Janus reaches the native parts: file upload / save dialogs (`wizard_view`, then
  `set_text` the path), JavaScript alert / confirm boxes, permission prompts, extension popups.
- It is the user's own browser with their logins: everything happens as them. Look-only on
  production sites unless asked; ask before submitting forms, sending messages, paying or deleting.

## The loop: see, act, verify

1. **Find the window.** `list_windows`, then `focus_window` if it isn't in front.
2. **Look.** Prefer `get_ui_tree` or `find_elements` (exact names and references like `e12`).
   Use `screenshot` when the layout matters or the tree is empty (games, canvas apps,
   some Electron apps). For dialogs and installers, `wizard_view` gives everything in one call.
3. **Act on references, not pixels.** `click_element`, `set_text`, `element_action`. Fall back to
   `mouse_click` with coordinates from the screenshot's mapping only when there's no element.
4. **Verify.** After each meaningful step, check the result with `read_text`, `wizard_view` or a
   screenshot. Don't chain many blind actions.

References stay valid while the control exists. After a window changes a lot (a new wizard page),
look again.

## Typing safely

- Always pass `window` to `type_text` and `press_keys`. Janus refuses to send input if that
  window isn't really in front. Read the `into` field of the result.
- `type_text` pastes by default (exact and fast) and restores the user's clipboard. Use
  `mode: "keys"` for password fields or apps that block paste.
- Never type into a window that holds the user's own work unless that's the task. Windows 11
  Notepad and browsers add *tabs* to existing windows, so after `launch_app` check
  `new_windows`. If it's empty, find the right window before typing.
- F10 is reserved. `press_keys` refuses it.

## Installing software

1. `winget_search` to find the exact id, `winget_list`/`installed_apps` to see what's there.
2. `winget_install` with `scope: "user"` when the user doesn't need it machine-wide (often
   avoids an admin prompt). Report the `result` in plain words.
3. No winget package? Download with the CLI, then `run_installer`, and walk the wizard with
   `wizard_view` + `click_element`:
   - Read the license and page text before clicking Next/Agree. Tell the user what you agreed to.
   - **Untick bundled offers** (toolbars, antivirus trials, other apps) unless asked for.
   - Keep default install paths unless the user said otherwise.
4. **Admin prompts (UAC):** you can't click them, by design. When a result says
   `admin_prompt_open` / `admin_prompt_seen`, tell the user to approve or decline it, then wait
   with `wait_for_window` / `wait_for_element`. `winget_install` already waits and notifies them.

## Stops and refusals

- `STOPPED_BY_USER`: the user pressed F10. **Stop immediately.** Say what you were doing and
  ask before continuing; they resume Janus from the cube's right-click menu.
- `BUSY`: another Claude session is driving. Wait a little and retry, or tell the user.
- `TAKEOVER_DECLINED`: the user didn't let you take their keyboard and mouse (or took them back).
  Stop and ask in chat; don't retry.
- Denied by the permission card: don't retry the same action. Ask the user.
- `PROTECTED_APP`: a protected app (MetaTrader) blocked it, and the user declined the **guard card**
  (Deny / Allow once / Allow 2 minutes). Only trigger guard-blocked actions the user asked for;
  never try to get around the guard another way.
- `NOT_APPROVED`: the Janus hook isn't installed in this Claude Code setup. Tell the user to
  run `install_claude.py` in the Janus folder.

## Ask first

Confirm with the user before: closing windows that may hold unsaved work, uninstalling
anything, changing system settings (network, security, accounts, power, updates), deleting
files, or anything you can't undo. Don't enter passwords, payment or personal details unless
the user gave them for this task.

## Remote PC (`mcp__janus-remote__*`)

Same tools, on the user's second PC through an SSH tunnel; usually nobody is at it. Its takeover is
pre-approved there (unattended mode), so first ask the user on the MAIN PC with the local
`mcp__janus__need_user` and proceed only on `done`. `need_user` on janus-remote shows on the remote
screen. A locked or sleeping remote PC can't be automated; its UAC prompts can't be clicked.
Details: `AI_GUIDE.md` (Remote PC).

## Privacy

Screenshots and UI trees can show the user's private content (mail, chats, documents). Capture
only the window you need (`screenshot` with `window`), don't describe unrelated content, and
don't send it anywhere.
