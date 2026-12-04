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
| A session's first input call | The card **"An AI agent wants to use your keyboard and mouse"** pops up on top of everything (with the same sound and tray notification as `need_user`; the cube turns amber): the session's folder and short id, the tool, its target (window, element, point, program) and the window in front now. Buttons **Continue** / **Not now**. The call waits up to 110 s |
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

## Remote PC: Janus Remote (control another Windows PC over an SSH tunnel)

**Step-by-step guide for people:** [`docs/janus-remote.html`](docs/janus-remote.html), also opened
from cube/tray right-click → Remote access ▸ **How to use Janus Remote…** (Janus's Chrome profile,
or the default browser when that profile isn't on the PC). Packaged builds include it
(`janus.spec` datas). This section is the technical reference; keep the two in step.

An AI agent on your **main PC** (set up below for Claude Code; any MCP client that can send a
bearer token works) can use the full Janus toolset on a **second Windows PC** (yours,
somewhere else; e.g. to study a VB6 app) without Tailscale or any open port. Both PCs reach out to
one of your droplets over SSH; nothing listens on a public interface.

```
main PC (WSL)                               droplet                              remote PC
AI client ─── remote_bridge.py ── ssh -L ──▶ localhost:7879 ◀── ssh -R ── Janus 127.0.0.1:7880
             (MCP server "janus-remote")     (sshd, user "tunnel")    (started by Janus itself)
```

How it works on the remote PC (`janus/remote.py`):

- **Off by default.** Cube/tray right-click → **Remote access ▸ Allow remote control of this PC**.
  While it's on, Janus starts `C:\Windows\System32\OpenSSH\ssh.exe -N -R
  localhost:7879:127.0.0.1:7880 tunnel@159.65.130.184` itself (no console window) with `BatchMode=yes`,
  `ExitOnForwardFailure=yes`, `ServerAliveInterval=30`, `ServerAliveCountMax=3`,
  `StrictHostKeyChecking=yes`, and restarts it when it drops (1 s, 2 s, 4 s … up to 60 s; back to
  1 s after it stayed up a minute). The submenu shows the state: *connecting*, *connected*,
  *reconnecting* or *error* with the reason (key refused, host key not trusted, port taken, …).
  ssh.exe is tied to Janus (a job object), so it never outlives it.
- **Its own port.** The tunnel ends on **127.0.0.1:7880** (`remote_listen_port`), not on 7878.
  That port answers only `/mcp`, only with `Authorization: Bearer <remote token>` (checked with
  `hmac.compare_digest`) and only while remote access is on (otherwise 403). `/gate` and the Chrome
  extension routes can't be reached through the tunnel. Port 7878 is exactly as before, so local
  AI agent sessions on that PC (and `wsl_bridge.py`) need no change.
- **Remote token**: `%LOCALAPPDATA%\Janus\remote_token` (made on first start,
  `secrets.token_urlsafe(32)`), separate from the hook's `token`, which never leaves the PC.
  Remote access ▸ **Copy remote token** / **Show remote token file** / **New remote token**.
- **No hook on the remote PC for these calls.** Requests with the token skip the hook's ticket;
  approval happens on the main PC (the AI client's own permission prompt, in Claude Code the one
  for `mcp__janus-remote__*` tools, and `need_user` on the main PC's Janus; see below). F10 and the one-driver rule still apply.
- **Unattended mode** (Remote access ▸ **Unattended**, on by default once remote access is on):
  remote sessions get the keyboard and mouse **without** the *Continue* card on the remote screen
  (usually nobody is there to click it). It applies only to authenticated remote requests, never to
  local sessions, and only while remote access is on. Switch it off when someone sits at the remote
  PC: then the card asks there as usual (and times out with `TAKEOVER_DECLINED` if nobody answers).
  The lease still ends after `takeover_idle_seconds` without input, on F10, or Take back control.
- **Take back control stays taken back.** After someone at the remote PC uses cube → *Take back
  control* on the remote session, its keyboard/mouse tools are refused (`TAKEOVER_DECLINED`, saying
  control was taken back and must be re-enabled at that PC) with no time limit, in unattended mode
  too. Look-only tools still work. It comes back only from that PC's menu: Remote access ▸
  **Allow remote control again** (shown while taken back), or switching Unattended or Remote
  access on again. `janus_status` reports `keyboard_mouse_taken_back`. Logged as
  `remote_taken_back` / `remote_allowed_again`.
- **Trading is local only.** `trade_propose`, `trade_close` and `mt4_setup` are refused for remote
  callers with `LOCAL_ONLY` ("only available on the local PC"), whatever the mode; logged as
  `remote_refused`.
- **Visible:** while a remote client is acting (a call in the last minute, or it holds the
  keyboard and mouse) a banner across the top of the remote screen says *"Janus Remote is
  controlling this PC — press F10 to stop"* (click-through, left out of screenshots).
- **F10** on the remote PC stops everything as usual **and drops the tunnel** until Resume.
- **Audit:** every remote call is in `actions.log` with `"remote": true`; also `remote_access`,
  `remote_unattended`, `remote_tunnel` (connected / dropped / stopped), `remote_refused` (bad token,
  or a trading tool),
  `takeover_granted` with `"via": "unattended"`.
- `janus_status` through the tunnel answers `"connection": "remote"` with a note for the AI agent.

Settings (`%LOCALAPPDATA%\Janus\config.json`; Remote access ▸ *Edit settings*). `remote_access`
and `remote_unattended` are read once at start-up and afterwards changed only from the menu (so a
remote session can't widen its own access by editing the file); the connection settings are read
each time the tunnel starts:

```json
{
  "remote_access": false,
  "remote_unattended": true,
  "remote_host": "159.65.130.184",
  "remote_user": "tunnel",
  "remote_ssh_port": 22,
  "remote_port": 7879,
  "remote_listen_port": 7880,
  "remote_ssh_key": ""
}
```

`remote_port` is the port on the droplet's localhost; `remote_ssh_key` empty =
`%USERPROFILE%\.ssh\janus_tunnel`. Changing `remote_listen_port` needs a Janus restart.

The droplet side is port **7879**. On the remote PC the tunnel delivers to **127.0.0.1:7880**, not
7878: keeping the tunnel's end on its own port is what lets Janus tell remote requests from local
ones and keep `/gate` and the Chrome extension routes out of the tunnel's reach.

### 1. Droplet (relay: 159.65.130.184, user `tunnel`)

Already set up: user `tunnel` with a `nologin` shell (so always `ssh -N`; there is no shell), and
the main PC's key `~/.ssh/janus_tunnel` authorized for `-L 7879:localhost:7879` only. The remote
PC's key is added by the droplet admin as:

```
restrict,port-forwarding,permitlisten="localhost:7879" ssh-ed25519 AAAA...remote-pc-key... janus-remote-pc
```

It may only *listen* on the droplet's localhost:7879 (with `GatewayPorts no`, the sshd default, the
forward is never reachable from the internet). No firewall change is needed (only SSH, port 22).

### 2. Remote PC: key, host key, switch on

In PowerShell (the OpenSSH Client is built into Windows 10/11; if `ssh` is missing: Settings →
System → Optional features → OpenSSH Client):

```powershell
# press Enter twice at the passphrase question: no passphrase (Janus runs ssh in BatchMode)
ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\janus_tunnel" -C janus-remote-pc
Get-Content "$env:USERPROFILE\.ssh\janus_tunnel.pub"   # send this ONE line to the droplet admin
```

Once the key is on the droplet, accept the droplet's host key once (answer `yes`; if you can,
compare the fingerprint with `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the droplet).
It prints nothing and keeps running when it works; press Ctrl+C:

```powershell
ssh -i "$env:USERPROFILE\.ssh\janus_tunnel" -N -R localhost:7879:127.0.0.1:7880 tunnel@159.65.130.184
```

Then install and start Janus as usual (see Setup) and switch on Remote access ▸ **Allow remote
control of this PC**. The submenu should say *Tunnel: connected*. Remote access ▸ **Copy remote
token** and get it to the main PC privately (a password manager, or type it; don't email or chat
it). The defaults already point at 159.65.130.184 / `tunnel` / `%USERPROFILE%\.ssh\janus_tunnel`;
change them in Remote access ▸ Edit settings only if they differ.

### 3. Main PC (WSL): token, register `janus-remote`

The key `~/.ssh/janus_tunnel` already exists and is authorized. Accept the droplet's host key once
(it prints nothing and keeps running when it works; Ctrl+C), save the token, register the server:

```bash
ssh -i ~/.ssh/janus_tunnel -o IdentitiesOnly=yes -N -L 127.0.0.1:7879:localhost:7879 tunnel@159.65.130.184

install -d -m 700 ~/.config/janus
( umask 077; read -rsp "Remote token: " t && printf '%s\n' "$t" > ~/.config/janus/remote_token )

claude mcp add --scope user janus-remote -- python3 "/mnt/d/AI Projects/janus/remote_bridge.py"
claude mcp get janus-remote                           # Connected once the remote PC's tunnel is up
```

`remote_bridge.py` (Linux python3, standard library only) reuses `wsl_bridge.py`'s relay, sends the
bearer token, talks to `http://127.0.0.1:7879/mcp`, and starts `ssh -N -L
127.0.0.1:7879:localhost:7879 tunnel@159.65.130.184` itself (`IdentitiesOnly=yes`, `BatchMode=yes`,
`ExitOnForwardFailure=yes`, keepalives) when nothing listens there yet or the forward dropped; it
stops its own forward when Claude Code closes it. Settings (add with `-e NAME=value` before `--`):
`JANUS_REMOTE_HOST` (159.65.130.184), `JANUS_REMOTE_USER` (tunnel), `JANUS_REMOTE_SSH_PORT` (22),
`JANUS_REMOTE_KEY` (`~/.ssh/janus_tunnel`), `JANUS_REMOTE_PORT` (droplet, 7879),
`JANUS_REMOTE_LOCAL_PORT` (7879), `JANUS_REMOTE_TOKEN_FILE` (`~/.config/janus/remote_token`).
The remote tools appear as `mcp__janus-remote__*` next to the local `mcp__janus__*`.

**Approving on the main PC.** The local permission hook only matches `mcp__janus__*`, so remote
calls are approved by Claude Code itself: outside auto mode it asks in the terminal before each
`mcp__janus-remote__*` call (allow them per tool as you see fit). With unattended mode on, ask
the agent to call the **local** `need_user` ("I'm about to drive the remote PC's VB6 app for 5
minutes") before it takes over the remote keyboard and mouse.

### Practical requirements on the remote PC

- **Logged in, unlocked and awake.** UI Automation, screenshots and input don't work on a locked
  desktop, the sign-in screen or while asleep. Set: Settings → System → Power → *Sleep* = Never
  (`powercfg /change standby-timeout-ac 0`); Settings → Accounts → Sign-in options → *If you've
  been away* = Never, Dynamic lock off; no screen saver with "On resume, display logon screen".
  Turning the display off is fine. Windows Update restarts end the session: set active hours, and
  automatic sign-in after a restart if you need it (a security trade-off: anyone at the PC gets in).
- **Don't leave an RDP session disconnected** on it: a disconnected RDP session is locked. Use
  the console session (or return it with `tscon %sessionname% /dest:console` as admin).
- **Physical security:** an unlocked unattended PC is open to anyone in the room; the banner and
  F10 are the only safeguards there.
- **UAC prompts can't be automated.** They appear on the secure desktop, which no program (Janus
  included) can see or click. Janus won't change UAC. Options, with their costs:
  1. *Keep UAC as is (recommended)*: do admin steps yourself when you're at the PC, or have the agent
     stop with `need_user`/chat when `admin_prompt_open` is true.
  2. *Pre-approved elevated jobs*: as admin, create a Task Scheduler task "Run with highest
     privileges" for a specific script; the agent starts it with `schtasks /run /tn <name>` (no prompt).
     Safe only for fixed scripts that the agent can't edit.
  3. *Install per user*: `winget_install` with `scope: "user"`, portable apps, apps in
     `%LOCALAPPDATA%`, which often need no admin.
  4. *Lower UAC to "Never notify"*: makes every program run elevated silently, malware included.
     Not recommended.
- Inside the remote PC, `need_user` shows its card on the **remote** screen; use the main PC's
  `mcp__janus__need_user` to reach you.

Tests: `tests/remote_test.py` (52: trading refused remotely, Take back control staying until re-enabled, the token check, the tunnel-only port and its marking through the
real MCP server on two local ports, remote calls in the Hub with and without unattended mode, F10,
the ssh command line, backoff and supervisor states with a fake ssh; no network, no real ssh).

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
| Press **F10** anywhere | The AI agent is cut off at once: the cube turns red, held keys and mouse buttons are released, and every tool call fails with `STOPPED_BY_USER` |
| Double-click the cube | Opens the Claude coordinator (see the next row) |
| Right-click the cube or the tray icon | Open Claude coordinator (projects) (Windows Terminal tab `claude: coordinator` → WSL Ubuntu → the projects root `~/projects` → `claude`, so that folder's `CLAUDE.md` applies; it connects to Janus by itself), Stop now, Resume, Open log folder, Show/hide cube, Quit. Change the folder/command with `JANUS_AGENT_DIR` (defaults to `JANUS_PROJECTS_DIR`; set it to `~` for the old home-folder behaviour), `JANUS_AGENT_DISTRO`, `JANUS_AGENT_COMMAND` |
| Right-click → **Take back control** | Shown while an AI agent session holds your keyboard and mouse (see "Keyboard and mouse takeover"): ends its lease at once |
| Right-click → **Open Claude in project ▸** | One entry per folder directly inside `~/projects` in the same WSL distro (hidden folders left out, A-Z). Click one to open a Windows Terminal tab titled `claude: <folder>` running `claude` in that folder (the same command as the coordinator entry, only `--cd` is that folder; the root itself is the coordinator entry). The list is read through `wsl.exe` in the background at start-up and every time the menu opens, so the menu shows the last known list at once and updates itself while open; new folders appear without a restart. "Projects folder not found" if it isn't there. Folders whose names contain `;`, `"` or `\` are shown greyed out (Windows Terminal can't pass them safely). Change the folder with `JANUS_PROJECTS_DIR` (`~/...` or an absolute Linux path) |
| Terminal look | Every terminal these entries open is a new Windows Terminal window of 100×26 (`wt --size`, set with `JANUS_TERMINAL_SIZE`, e.g. `120,30`) using the hidden profile "Janus Claude" with a 9 pt font (`JANUS_TERMINAL_FONT_SIZE`). Windows Terminal has no font flag, so Janus writes that profile as a fragment, `%LOCALAPPDATA%\Microsoft\Windows Terminal\Fragments\Janus\janus.json`, at start-up and before each launch when it is missing or out of date (`agents.ensure_profile`). Windows Terminal reads fragments when it starts, so a new or changed one applies after every Windows Terminal window has been closed once; until then (or if the file can't be written) the tab opens with your default profile |
| Right-click → the open Claude sessions | Listed right under "Open Claude coordinator (projects)", one line per Windows Terminal tab running Claude: its task (the tab title Claude sets) and an orange dot = waiting for you or blue dot = working; waiting ones first. Click one to bring its window to the front and switch to its tab. Read fresh every time the menu opens (`janus/agents.py`: `list_sessions`, `focus_session`) |
| Double-click the tray icon | Show or hide the cube |
| Hover the cube | Shows what Janus is doing |

Cube: tumbles in random directions when idle; while the AI agent is working it spins fast and steadily around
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
Claude Code in WSL connects through `wsl_bridge.py` (see its docstring); a remote PC through
`remote_bridge.py` (see "Remote PC").

## Testing

`uv run python tests/smoke_client.py` calls `janus_status` like a Claude session would.
Set `JANUS_PORT` to test a second copy on another port.
