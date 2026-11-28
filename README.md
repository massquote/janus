# Janus

A local MCP server that lets Claude Code sessions see and drive the Windows desktop.
The full plan is in `PLAN.html`.

**For an AI using Janus: read [`AI_GUIDE.md`](AI_GUIDE.md).** It covers capabilities, every tool,
workflows, errors and rules. This README is about building and running Janus.

## Setup (once)

```powershell
winget install --id astral-sh.uv -e
cd "D:\AI Projects\janus"
uv sync
uv run pyinstaller janus.spec --noconfirm     # builds dist\Janus\ (Janus.exe + janus-hook.exe)
uv run python install_claude.py --packaged      # hook + skill + MCP registration for Claude Code
```

`install_claude.py` registers the MCP server (`http://127.0.0.1:7878/mcp`), adds the permission hook to
`~/.claude/settings.json` and copies the skill (`skill/janus/SKILL.md`) to `~/.claude/skills/janus`.
Without `--packaged` the hook runs from `.venv` instead (handy while changing the code); `--remove`
takes everything out.

### Packaged vs. source

| | Packaged (default now) | From source (development) |
|---|---|---|
| Start | Desktop shortcut → `dist\Janus\Janus.exe` | `uv run janus` or `Run Janus (console).bat` |
| Hook | `install_claude.py --packaged` | `install_claude.py` |
| After code changes | Rebuild with `pyinstaller janus.spec` | Nothing; just restart |

Packaged Janus starts every program it launches with a clean environment (`engine/procenv.py`),
so apps never inherit its bundled Qt or PATH.

## Permissions

Every Janus tool call goes through a Claude Code PreToolUse hook (`janus/hook.py`) to Janus's gate:

| Situation | What happens |
|---|---|
| Session is in **auto mode** (or bypass) | Runs without asking. Claude Code's own auto-mode checks still apply |
| Any other mode | The cube turns amber and a card asks: **Allow once**, **Allow this session**, **Deny**. No answer in 110 s means deny |
| You allowed this session before | Runs without asking until you press F10 or Janus restarts |
| Another session used Janus in the last 20 s | Refused with `BUSY` (one driver at a time) |
| After **F10** | Everything refused with `STOPPED_BY_USER`, all session approvals cleared, until you choose Resume |
| Something calls the server without the hook | Refused with `NOT_APPROVED` |

`janus_status` is always allowed so Claude can check whether Janus is running.
Windows admin (UAC) prompts are never automated; you approve those yourself.

## Keyboard and mouse takeover

Janus asks before any Claude session uses your keyboard and mouse, so your own typing never gets
mixed into Claude's. It is decided inside Janus (`Hub.takeover` in `janus/state.py`, on the gate the
hook calls), in every Claude mode including auto, and no tool or parameter can skip it.

- **Input tools** (need a takeover): `type_text`, `press_keys`, `mouse_click`, `mouse_drag`, `scroll`,
  `click_element`, `set_text`, `element_action`, `focus_window`, `window_action`, `launch_app`,
  `open_path`, `run_installer`, `run_powershell` (it runs on your desktop and can open windows or send
  keys) and `mt4_setup` (`INPUT_TOOLS` in `state.py`).
- **Never ask**: the look-only tools (`screenshot`, `find_elements`, `get_ui_tree`, `read_text`,
  `list_windows`, `wizard_view`, `screen_info`, `janus_status`, `clipboard_get`, `winget_search`,
  `winget_list`, `installed_apps`, `wait_for_window`, `wait_for_element`), the ones that send no input
  (`clipboard_set`, silent `winget_install` / `upgrade` / `uninstall`, `trade_*`) and `need_user`.

| What happens | Result |
|---|---|
| A session's first input call | The card **"Claude wants to use your keyboard and mouse"** pops up on top of everything (with the same sound and tray notification as `need_user`; the cube turns amber): the session's folder and short id, the tool, its target (window, element, point, program) and the window in front now. Buttons **Continue** / **Not now**. The call waits up to 110 s |
| **Continue** | That session gets a lease: its input calls go through without asking. The cube shows Claude driving as usual, and its tooltip says who has your keyboard and mouse |
| The lease ends | After `takeover_idle_seconds` (120 s) with no input from that session (a long call such as typing or an installer counts as input until it ends), on **F10**, or on cube right-click → **Take back control (… has your keyboard and mouse)**. Typing or a drag that is still running stops. The tray says "You have the keyboard and mouse back"; the next input call asks again |
| **Not now**, or no answer in 110 s | The call fails with `TAKEOVER_DECLINED` (telling Claude to stop and ask you in chat, not retry). For `takeover_decline_cooldown_seconds` (60 s) that session's input is refused at once with no new card. Take back control does the same, so no card pops up right after it |
| Another session wants input while one holds the lease (or while the card is open) | `BUSY`, no card. Its look-only calls work as before |
| Not in auto mode | The usual permission card comes first, then the takeover card (both fit in the hook's 125 s) |

Settings in `%LOCALAPPDATA%\Janus\config.json`:

```json
{ "ask_before_takeover": true, "takeover_idle_seconds": 120, "takeover_decline_cooldown_seconds": 60 }
```

`ask_before_takeover` is read once when Janus starts (so a running session can't switch it off for
itself; restart Janus after changing it). The two times are read on every use (idle 10 s to 1 hour,
cooldown 5 s to 1 hour). No MCP tool changes them. `janus_status` reports `takeover`
(`ask_before_takeover`, `lease_active`, `lease_project`).

The actions log records `takeover_requested`, `takeover_granted`, `takeover_declined` (reason
`not now` / `timeout`) and `takeover_ended` (reason `idle`, `take_back`, `F10` or `menu`).
Tests: `tests/takeover_test.py` (22, no desktop input and no card on screen: a fake card answers,
and the real card widget is checked on Qt's offscreen platform). From WSL:
`./.venv/Scripts/python.exe -m pytest tests/takeover_test.py`.

## Run

Janus starts manually.

- **Normal:** double-click **Janus** on the desktop. It runs `dist\Janus\Janus.exe`: no console,
  just the cube and a tray icon.
- **With a log console:** double-click `Run Janus (console).bat`, or run `uv run janus`.

Starting it twice shows "Janus is already running".

## Using the cube

| What you do | What happens |
|---|---|
| Drag the cube | Moves it; the position is remembered |
| Press **F10** anywhere | Claude is cut off at once: the cube turns red, held keys and mouse buttons are released, and every tool call fails with `STOPPED_BY_USER` |
| Double-click the cube | Opens the Claude coordinator (see the next row) |
| Right-click the cube or the tray icon | Open Claude coordinator (projects) (Windows Terminal tab `claude: coordinator` → WSL Ubuntu → the projects root `~/projects` → `claude`, so that folder's `CLAUDE.md` applies; it connects to Janus by itself), Stop now, Resume, Open log folder, Show/hide cube, Quit. Change the folder/command with `JANUS_AGENT_DIR` (defaults to `JANUS_PROJECTS_DIR`; set it to `~` for the old home-folder behaviour), `JANUS_AGENT_DISTRO`, `JANUS_AGENT_COMMAND` |
| Right-click → **Take back control** | Shown while a Claude session holds your keyboard and mouse (see "Keyboard and mouse takeover"): ends its lease at once |
| Right-click → **Open Claude in project ▸** | One entry per folder directly inside `~/projects` in the same WSL distro (hidden folders left out, A-Z). Click one to open a Windows Terminal tab titled `claude: <folder>` running `claude` in that folder (the same command as the coordinator entry, only `--cd` is that folder; the root itself is the coordinator entry). The list is read through `wsl.exe` in the background at start-up and every time the menu opens, so the menu shows the last known list at once and updates itself while open; new folders appear without a restart. "Projects folder not found" if it isn't there. Folders whose names contain `;`, `"` or `\` are shown greyed out (Windows Terminal can't pass them safely). Change the folder with `JANUS_PROJECTS_DIR` (`~/...` or an absolute Linux path) |
| Terminal look | Every terminal these entries open is a new Windows Terminal window of 100×26 (`wt --size`, set with `JANUS_TERMINAL_SIZE`, e.g. `120,30`) using the hidden profile "Janus Claude" with a 9 pt font (`JANUS_TERMINAL_FONT_SIZE`). Windows Terminal has no font flag, so Janus writes that profile as a fragment, `%LOCALAPPDATA%\Microsoft\Windows Terminal\Fragments\Janus\janus.json`, at start-up and before each launch when it is missing or out of date (`agents.ensure_profile`). Windows Terminal reads fragments when it starts, so a new or changed one applies after every Windows Terminal window has been closed once; until then (or if the file can't be written) the tab opens with your default profile |
| Right-click → the open Claude sessions | Listed right under "Open Claude coordinator (projects)", one line per Windows Terminal tab running Claude: its task (the tab title Claude sets) and an orange dot = waiting for you or blue dot = working; waiting ones first. Click one to bring its window to the front and switch to its tab. Read fresh every time the menu opens (`janus/agents.py`: `list_sessions`, `focus_session`) |
| Double-click the tray icon | Show or hide the cube |
| Hover the cube | Shows what Janus is doing |

Cube: tumbles in random directions when idle; while Claude is working it spins fast and steadily around
its current axis (about one turn per 1.9 s), with lightning during a tool call and vivid colours swirling
inside that change to a new random set every 1-2 s (glow and edges stay blue;
`STATES["active"]` + `mix` in `overlay/window.py`, `uMix` in `overlay/cube.frag`); amber while asking
permission; red and still when stopped.

Logs: `%LOCALAPPDATA%\Janus\logs` (`actions.log` lists every tool call, F10 press and resume).

## Read aloud in Chrome (Janus Reader)

Right-click any page in Chrome → **Janus Reader**:

| Item | Reads |
|---|---|
| Read aloud from here | from the word you right-clicked to the end of the page |
| Read the whole page aloud | the page's main article when it holds most of the text, otherwise everything |
| Read the selected text aloud | the selection |
| Pause / resume reading (Alt+Shift+.) | pauses; again carries on from the same spot (mid-sentence) |
| Stop reading (Alt+Shift+S) | stops (also while paused) |

- Keyboard shortcuts (manifest `commands`, work on any page while Chrome is in front): **Alt+Shift+.** (period) pauses / resumes, **Alt+Shift+S** stops. Change them at `chrome://extensions/shortcuts` (if a shortcut shows as "Not set" after updating, set it there; Chrome won't take one another extension already uses). Chromium refuses Alt+Shift+P and Alt+Shift+R for extensions.

- The extension is in `chrome-reader/` (load it once: `chrome://extensions` → Developer mode → Load unpacked → that folder). Its manifest `key` fixes the ID `bofcgmmidbkjdjgmcpnemfhfiimiampl`, and Janus's `/reader/speak`, `/reader/stop`, `/reader/pause`, `/reader/resume`, `/reader/toggle` and `/reader/status` answer only that ID (Chrome sets the Origin header, so a web page can't pretend to be it).
- How that key and ID were made (to make a new pair, e.g. for another fork): `openssl genrsa -out reader.pem 2048`,
  `openssl rsa -in reader.pem -pubout -outform DER -out reader.der`; the manifest `key` is
  `base64 -w0 reader.der`, and the ID is the first 32 hex digits of `sha256sum reader.der` with 0-9a-f
  mapped to a-p (`tr 0-9a-f a-p`). Put the new ID in `READER_EXTENSION_ID` (`janus/config.py`, or set
  `JANUS_READER_EXTENSION_ID`) and in `tests/chrome_*_e2e.js`. The private key isn't needed to load the
  unpacked extension, so it isn't kept (`*.pem` is in `.gitignore`).
- Janus reads with the Windows voice (`janus/reader.py`, one thread owns SAPI), paragraph by paragraph, default speed "a bit faster" (SAPI rate +2, about 1.25×). Speed and voice: cube right-click → **Read aloud (Chrome)**; saved in `%LOCALAPPDATA%\Janus\reader.json`. **Pause reading aloud** (**Resume reading aloud** while paused) and **Stop reading aloud** show in the cube menu while it reads; the Read aloud (Chrome) submenu has Pause / Resume reading and Stop reading too. F10 also stops it, paused or not. Pause uses SAPI's own `SpVoice.Pause()` / `Resume()` on the voice's thread, so it stops within a word or so (what the sound card already has still plays) and resumes mid-sentence; `/reader/status` reports `state`: `idle`, `reading` or `paused`. Speed and voice can be changed while paused. Every pause / resume / toggle from Chrome is in the audit log (`reader_pause`, `reader_resume`, `reader_toggle`).
- If Janus isn't running, the extension reads with Chrome's own voice at 1.25×; pause / resume and stop work there too (`chrome.tts.pause` / `resume`).
- After updating the extension, reload it (`chrome://extensions` → Janus Reader → reload); after updating Janus, restart it.
- Can't read: Chrome's own pages (`chrome://`, the Web Store), the PDF viewer, Google Docs (drawn on a canvas). Pages open before the extension was added get its script on first use (that once, "from here" reads the whole page).
- Tests: `tests/reader_test.py` (14, no sound: a fake voice that counts pauses like SAPI), `tests/chrome_reader_e2e.js` (17 checks: hidden Chromium + a stand-in Janus, including pause/resume, the shortcuts and the Chrome-voice fallback; run with `PLAYWRIGHT=<path to a playwright package> node tests/chrome_reader_e2e.js`).

## Meet notes

Claude can follow a Google Meet call and write the notes. Not every Google account has Meet transcripts, so Janus saves Meet's own captions.

- **Start it from the right-click menu:** in a Meet tab, right-click → Janus Reader → **Take meeting notes** (in the waiting room it starts when you join). The same extension's `chrome-reader/meet.js` turns Meet's captions on by itself (clicks Meet's captions button, or presses `c`), reads the caption blocks Meet shows (speaker + text) about once a second and passes the changed ones through `background.js` to Janus's `/meet/update` (only this extension's Origin is accepted). **Stop meeting notes**, or leaving the call, stops it; captions it turned on go off again after the last words are sent. Nothing is read in a call where it wasn't started.
- A short note on the Meet page says "notes on", "stopped", "Janus isn't running" or "switched off in Janus".
- `janus/meetings.py` keeps one file per meeting: `%LOCALAPPDATA%\Janus\meetings\<date>-<time>-<code>.md`, one line per caption block, `[11:02:13] Me: what was said`. Meet rewrites a block as words arrive, corrects words and drops the start of a long block, so each block is merged word by word (`merge_text`). Meet's "You" is saved as "Me" (change it with `my_name` in `meetings.json`). Back in the same meeting within 3 hours = same file.
- Janus pops a note when the notes start ("let the others know you're taking notes"), when they stop or you leave ("N lines saved, ask Claude for the meeting notes"), and if captions couldn't be turned on ("press c").
- Cube right-click → **Meet notes (captions)**: what is being saved, an on/off switch (off = the extension sends nothing), the latest transcripts (open in Notepad), the folder.
- Claude writes the notes with the `meeting-notes` skill (`~/.claude/skills/meeting-notes/`): a dark HTML page in `Desktop\plans\meetings\`, updated during the call with `/loop 5m /meeting-notes`.
- Meet's class names change often, so `meet.js` goes by layout: the region with aria-label "Captions" (or `div[role=region][tabindex=0]`), and in each block the name element just before the text element (as the open-source TranscripTonic reads it, Nov 2026). If captions are on but nothing is understood, the box's layout (tags and text lengths, no words) is written to the console log as `meet: captions are on but their layout wasn't understood`.
- After updating the extension, reload it (`chrome://extensions` → Janus Reader → reload) and reload any open Meet tab.
- Tests: `tests/meetings_test.py` (18), `tests/chrome_meet_e2e.js` (32 checks: fake Meet pages with a working captions button in hidden Chromium, the right-click items called as Chrome calls them, a stand-in Janus).

## Watch with me

Watch a video, right-click the cube → **Watch with me**, and the focused video is the one Claude learns from. Janus saves what a video says and shows; Claude learns from it.

- **Start:** click the video's window (any app), then cube right-click → **Watch with me**. Janus remembers the last window you used that could be a video (not Janus, a terminal, Explorer or the Start menu), so clicking the cube doesn't change which one is meant. The same item then reads **Stop watching "…" (N min)**. It also stops when that window closes, after 15 minutes with nothing new, or after 4 hours.
- **What's said:**
  - YouTube in Chrome: the video's own captions. `chrome-reader/watch.js` (on youtube.com, also embedded players) asks `/watch/page` every few seconds while a video page is in front; `background.js` adds the tab's title and whether it's the tab in front, and Janus answers "watch" only for the tab showing in the watched window (by title). Then it turns YouTube's captions on (CC) if they're off, sends the words on screen with the video's time about once a second (every 4 s while paused), skips ads, and turns captions off again on stop if it turned them on. No words leave a page that isn't being watched.
  - Anything else (other sites, Loom, Media Player, course apps), or YouTube without captions, or the YouTube tab no longer in front: **Windows Live Captions** (Windows 11). Janus starts it, minimizes it and keeps it off the taskbar, reads its text box over UI Automation (AutomationId `CaptionsTextBlock`, as the LiveCaptions-Translator app does) and closes it afterwards. If it was already open (yours), Janus reads it, doesn't hide or close it, and skips the text it had before. It hears whatever plays on the PC and nothing when the video is muted (Janus says so after 90 s). On first use it may need its one-time setup (Download); Janus shows it and says so.
  - Both show only the latest line or two and correct words as they go, so each new view is lined up with the end of what we have (`align`), never just appended.
- **What's shown:** for YouTube, pictures straight from the video (`watch.js` draws the `<video>` into a canvas: the video's own pixels, up to 1600 wide, sharper than the screen and never covered; a small grey copy is compared every 2 s and a JPEG is sent only when the picture changed and settled). Otherwise (or if the page can't read the video), a picture of only that window (PrintWindow, so other windows in front don't get in) every 2 s, kept when the screen changed and settled (a new slide, code, a settings page) and at least 4 s after the last one; a screen that keeps moving (a talking head) gives one every 45 s at most; 300 at most.
- **Saved** in `%LOCALAPPDATA%\Janus\watch\<YYYY-MM-DD-HHMM>-<title>\`: `watch.md` (one sentence per line, `[14:02:13 | 03:12] what was said` = clock | video time, with the pictures in time order and marks like `--- rewound to 03:10 ---`) and `frames\`. Janus pops a note at start and at the end ("N min, N words, N pictures saved. Ask Claude what it learned").
- Cube right-click → **Watched videos**: what is being watched, the latest videos (watch.md opens in Notepad), the folder.
- Claude learns with the `watch-with-me` skill (`~/.claude/skills/watch-with-me/`): reads watch.md and the pictures, writes a notes page in `Desktop\plans\learned\`, saves a memory, and offers a skill when it's a procedure worth keeping.
- First use of Live Captions on a PC shows "Welcome to live captions … Yes, continue" (Microsoft's consent). Janus never clicks it: it leaves the window on screen and tells you at once.
- Tests: `tests/watch_test.py` (28: lining up caption views, pictures, Live Captions and YouTube sources, pictures from the page, rewinds, the endpoint), `tests/chrome_watch_e2e.js` (35 checks: a fake YouTube page with a playing video (`tests/watch_clip.webm`) and a working CC button in hidden Chromium, a stand-in Janus). Tried with a real YouTube tutorial outside Janus: right window found, window pictures fine; Live Captions stopped at its first-use consent.

## Status

- Phase 1 done: MCP server on `127.0.0.1:7878/mcp`, `janus_status`, action log.
- Phase 2 done: cube overlay (OpenGL shader, transparent, always on top, draggable), tray icon, F10 kill switch.
- Phase 3 done: permission gate (hook + card + tickets), one-driver lock, `list_windows`.
- Phase 4 done: `screen_info`, `screenshot` (window or monitor, works behind other windows,
  Janus's own windows hidden), `get_ui_tree`, `find_elements`, `read_text`. Element references
  like `e12` come from the last tree/search call.
- Phase 5 done: actions (below). Typing pastes by default (exact and instant), keystroke mode for
  password fields; input is only sent when the named window is really in front; F10 interrupts
  typing, drags, waits and PowerShell mid-way.
- Phase 6 done: installer tools (below). 32 tools in all.
- Phase 7 done: the `janus` skill for Claude, `install_claude.py`, and the packaged build. All phases
  in PLAN.html are complete. Tests: `tests/act_test.py --f10` and `tests/install_test.py` (both pass on
  the packaged exe).

## Installer tools

| Tool | What it does |
|---|---|
| `winget_search` | Find packages (name, id, version) |
| `winget_list` | Installed winget packages, or only those with updates |
| `installed_apps` | Everything in Windows' Installed apps list, incl. non-winget software |
| `winget_install` / `winget_upgrade` / `winget_uninstall` | Silent, by exact id; plain-language result codes; waits for admin prompts and notifies you; F10 cancels |
| `run_installer` | Start a downloaded .exe / .msi / .msix and return its window |
| `wizard_view` | One-call summary of a setup wizard page: text, buttons, checkboxes, choices, fields, progress |

`tests/install_test.py` checks these without installing anything.

## Action tools

| Tool | What it does |
|---|---|
| `focus_window`, `window_action` | Bring to front; minimize, maximize, restore, close, move, resize |
| `click_element`, `element_action`, `set_text` | Act on references from `get_ui_tree`/`find_elements` |
| `type_text`, `press_keys` | Text (paste or keystrokes) and shortcuts; F10 is refused |
| `mouse_click`, `mouse_drag`, `scroll` | Raw mouse at screen positions |
| `launch_app`, `open_path` | Start programs, documents, URLs, settings pages; open Explorer |
| `run_powershell` | A command on this desktop session (not admin); F10 kills it |
| `wait_for_window`, `wait_for_element` | Wait for windows or controls; report open admin (UAC) prompts |
| `clipboard_get`, `clipboard_set` | Clipboard text |
| `need_user` | Halt: cube stops and pulses violet, a card asks you to do something only you can do (Done / Can't now), notification + sound; Claude waits and carries on when you click Done |

Testing actions: `tests/act_test.py` drives only `tests/sandbox.py`, a throwaway window it starts and
closes. Never test input on real apps (a test once typed into a real Notepad note).

## Chrome profile

**Every web page Janus opens goes to one Chrome profile** (`janus/engine/chrome.py`): a URL or `.html`
file given to `launch_app` / `open_path`, menu links, and `chrome.exe` started by `launch_app` (the
`--profile-directory` flag is added; another profile is refused). Windows' own handler would give a
link to whichever profile was used last, so Janus never uses it for web pages.

The profile is the `chrome_profile` setting in `%LOCALAPPDATA%\Janus\config.json`, by display name
(or folder, e.g. `"Profile 3"`); the default is `"junnotarte"`:

```json
{ "chrome_profile": "junnotarte" }
```

Its folder is looked up in Chrome's `Local State` each time, so a renumbered folder still works. If that
profile can't be found (or the setting is empty), nothing opens. The file is read on every use, so no
restart is needed. Tests: `tests/chrome_profile_test.py`.

## Tools so far

| Tool | What it does |
|---|---|
| `janus_status` | Is Janus running, stopped by F10, what it can do |
| `list_windows` | Open windows with handle, title, app, position |
| `screen_info` | Monitors, scaling, mouse position, window in front |
| `screenshot` | Image of a window or monitor, scaled, with the mapping back to screen coordinates |
| `get_ui_tree` | Outline of a window's controls with references |
| `find_elements` | Search controls by name, type or automation id |
| `read_text` | Text or value of an element or window |

Notes: suspended Store apps and windows on other virtual desktops are skipped (they have no
readable controls). Chrome exposes page content through UI Automation once asked: the first
tree/search on a Chrome window may show only the frame, the next one shows the page. Prefer a
browser tool for web pages; Janus is the fallback.

Since 17 Nov 2026: `need_user` (halt card) added, and `janus_status` calls no longer renew the
one-driver lock (a stale lock used to give other sessions `BUSY` for as long as status was polled).
Claude Code in WSL connects through `wsl_bridge.py` (see its docstring).

## Testing

`uv run python tests/smoke_client.py` calls `janus_status` like a Claude session would.
Set `JANUS_PORT` to test a second copy on another port.
