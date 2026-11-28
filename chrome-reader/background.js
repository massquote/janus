// Janus Reader, background: the right-click items, and handing the text to Janus.
//
// Janus (on this PC, http://127.0.0.1:7878) reads it with the Windows voice at the speed set
// in its cube menu. If Janus isn't running, Chrome's own voice reads it instead, a bit faster
// than normal.
//
// Pause / resume and stop also have keyboard shortcuts (manifest "commands"; change them at
// chrome://extensions/shortcuts): Alt+Shift+. pauses or resumes, Alt+Shift+S stops.

const API = "http://127.0.0.1:7878/reader";
const FALLBACK_RATE = 1.25;
const WHERE = ["page", "link", "image", "video", "audio", "frame"];

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: "here", title: "Read aloud from here", contexts: WHERE });
    chrome.contextMenus.create({ id: "selection", title: "Read the selected text aloud", contexts: ["selection"] });
    chrome.contextMenus.create({ id: "page", title: "Read the whole page aloud", contexts: [...WHERE, "selection"] });
    chrome.contextMenus.create({ id: "pause", title: "Pause / resume reading (Alt+Shift+.)", contexts: ["all"] });
    chrome.contextMenus.create({ id: "stop", title: "Stop reading (Alt+Shift+S)", contexts: ["all"] });
    // Meet notes, only on Meet pages: saves the captions to Janus for Claude's notes (meet.js).
    const meet = { contexts: ["all"], documentUrlPatterns: ["https://meet.google.com/*"] };
    chrome.contextMenus.create({ id: "meet-start", title: "Take meeting notes", ...meet });
    chrome.contextMenus.create({ id: "meet-stop", title: "Stop meeting notes", ...meet });
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  const id = String(info.menuItemId);
  if (id === "meet-start" || id === "meet-stop") {
    meetControl(tab, id === "meet-start").catch((e) => console.warn("Janus Reader (Meet notes):", e));
    return;
  }
  handle(info, tab).catch((e) => console.warn("Janus Reader:", e));
});

// Start or stop the meeting notes in a Meet tab. A Meet tab opened before the extension was
// added or reloaded doesn't have meet.js yet: add it, then ask again.
async function meetControl(tab, on) {
  if (!tab || tab.id < 0) return null;
  const msg = { type: "janus-meet-control", on };
  try {
    return await chrome.tabs.sendMessage(tab.id, msg, { frameId: 0 });
  } catch (_) {
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["meet.js"] });
    return chrome.tabs.sendMessage(tab.id, msg, { frameId: 0 });
  }
}

async function handle(info, tab) {
  const mode = String(info.menuItemId);
  if (mode === "stop") return stopAll();
  if (mode === "pause") return togglePause();
  let res = tab && tab.id >= 0 ? await collect(tab.id, info.frameId || 0, mode) : null;
  if ((!res || !res.chunks || !res.chunks.length) && info.selectionText) {
    res = { mode: "selection", chunks: [info.selectionText] }; // e.g. text selected in a box
  }
  if (!res || !res.chunks || !res.chunks.length) {
    console.warn("Janus Reader: no text found to read");
    return;
  }
  return speak(res.chunks, (tab && tab.title) || res.title || "", res.mode);
}

async function collect(tabId, frameId, mode) {
  const msg = { type: "janus-reader-collect", mode };
  try {
    return await chrome.tabs.sendMessage(tabId, msg, { frameId });
  } catch (_) {
    // The page was open before the extension was added: add the page script now. It has no
    // click point yet, so "from here" reads the whole page this once.
    try {
      await chrome.scripting.executeScript({ target: { tabId, frameIds: [frameId] }, files: ["content.js"] });
      return await chrome.tabs.sendMessage(tabId, msg, { frameId });
    } catch (e) {
      console.warn("Janus Reader: can't read this page (Chrome's own pages can't be read)", e);
      return null;
    }
  }
}

async function call(path, body) {
  const r = await fetch(API + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  if (!r.ok) throw new Error(`Janus answered HTTP ${r.status}`);
  return r.json();
}

// Whether Chrome's own voice (the fallback) is reading, and whether it is paused. Kept in memory
// only: if Chrome restarts the background meanwhile, the first pause/resume press just pauses.
let chromeVoice = false;
let chromeVoicePaused = false;

async function speak(chunks, title, mode) {
  chrome.tts.stop();
  chromeVoice = chromeVoicePaused = false;
  try {
    await call("/speak", { chunks, title, mode });
  } catch (e) {
    console.warn("Janus Reader: Janus not reachable, using Chrome's voice:", e);
    chromeVoice = true;
    chunks.forEach((c, i) => chrome.tts.speak(c, { rate: FALLBACK_RATE, enqueue: i > 0 }));
  }
}

function toggleChromeVoice() {
  if (chromeVoicePaused) chrome.tts.resume();
  else chrome.tts.pause();
  chromeVoicePaused = !chromeVoicePaused;
}

async function togglePause() {
  if (chromeVoice) return toggleChromeVoice();
  try {
    await call("/toggle");
  } catch (_) {
    toggleChromeVoice(); // Janus not running: Chrome's voice may be the one reading
  }
}

async function stopAll() {
  chrome.tts.stop();
  chromeVoice = chromeVoicePaused = false;
  try {
    await call("/stop");
  } catch (_) {
    // Janus not running: nothing else to stop
  }
}

// Keyboard shortcuts (manifest "commands").
chrome.commands.onCommand.addListener((command) => {
  const run = command === "pause-resume" ? togglePause : command === "stop-reading" ? stopAll : null;
  if (run) run().catch((e) => console.warn("Janus Reader:", e));
});

// Meet notes: meet.js (on meet.google.com) hands over the caption blocks, and this passes them to
// Janus, which keeps the meeting's transcript. Sent from here so Janus sees this extension's
// Origin, which a web page can't fake.
const MEET_API = "http://127.0.0.1:7878/meet/update";

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || msg.type !== "janus-meet" || !String(sender.url || "").startsWith("https://meet.google.com/")) {
    return false;
  }
  fetch(MEET_API, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(msg.body || {}),
  })
    .then((r) => r.json())
    .then(reply, () => reply(null)); // Janus isn't running
  return true; // the answer comes later
});

// Watch with me: watch.js (on YouTube) asks whether its video is the one being watched (cube →
// Watch with me) and then hands over the captions. This adds the tab's title and whether it is the
// tab in front, which Janus matches against the watched window; the page can't set them itself.
const WATCH_API = "http://127.0.0.1:7878/watch/page";
const WATCH_SITES = /^https:\/\/(www\.|m\.)?youtube(-nocookie)?\.com\//;

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || msg.type !== "janus-watch" || !sender.tab || !WATCH_SITES.test(String(sender.url || ""))) {
    return false;
  }
  const body = Object.assign({}, msg.body || {}, {
    tab_title: sender.tab.title || "", active: !!sender.tab.active, frame: sender.frameId || 0,
  });
  fetch(WATCH_API, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })
    .then((r) => (r.ok ? r.json() : null))
    .then(reply, () => reply(null)); // Janus isn't running
  return true; // the answer comes later
});
