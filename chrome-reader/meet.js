// Janus Meet notes: what is said in a Google Meet call, from Meet's own captions (CC).
//
// Started from the right-click menu (Janus Reader → "Take meeting notes"), never by itself.
// Then it turns Meet's captions on, and about once a second reads the caption blocks Meet shows
// (who is speaking + what they said) and hands the ones that changed to Janus on this PC
// (through background.js). Janus keeps one transcript file per meeting, and Claude writes the
// notes from it. "Stop meeting notes", or leaving the call, stops it.
//
// Meet's class names change often, so this goes by the layout instead: the captions box is a
// region (aria-label "Captions"), and in each block the speaker's name comes just before the text.
(() => {
  if (window.__janusMeet) return;
  window.__janusMeet = true;

  const PAGE = Math.random().toString(36).slice(2, 8); // keeps block ids apart after a reload
  const BEAT_MS = 10000; // "still in the call" while nothing new is said
  const RETRY_MS = 15000; // Janus not answering: try again after this
  const CC_TRIES = 8; // turning captions on: attempts, 2 s apart
  const SKIP = "button, [role='button'], .google-symbols, .material-icons, .material-symbols-outlined, svg, style, script";
  const ids = new WeakMap(); // caption text element -> block id
  const sent = new Map(); // block id -> what Janus last got
  let next = 1, lastPost = 0, quietUntil = 0, busy = false, capture = true, wasInCall = false;
  let armed = false, stopping = false, ccTries = 0, nextCc = 0, ccFailed = false, weTurnedOn = false, turnOff = false;
  let downToast = false, offToast = false, debugSent = 0, lastDebug = 0, toastTimer = 0;

  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const iconOf = (el) => clean((el.querySelector(".google-symbols, .material-icons, .material-symbols-outlined, i") || {}).textContent);

  function meetingCode() {
    const m = location.pathname.match(/^\/([a-z]{3,4}-[a-z]{4}-[a-z]{3})(?:\/|$)/);
    return m ? m[1] : "";
  }

  function inCall() {
    for (const b of document.querySelectorAll("button")) {
      if ((b.getAttribute("aria-label") || "").toLowerCase().includes("leave call")) return true;
      if (iconOf(b) === "call_end") return true;
    }
    return false;
  }

  function captionsBox() {
    return document.querySelector('[role="region"][aria-label*="caption" i]') ||
      document.querySelector('div[role="region"][tabindex="0"]');
  }

  // Meet's captions button ("Turn on captions (c)" / "Turn off captions (c)").
  function captionsButton() {
    let byIcon = null;
    for (const b of document.querySelectorAll("button")) {
      if (/turn (on|off) captions/i.test(b.getAttribute("aria-label") || "")) return b;
      if (!byIcon && ["closed_caption_off", "closed_caption", "translate_cc"].includes(iconOf(b))) byIcon = b;
    }
    return byIcon;
  }

  // On already: the box is there, or the button says so (Meet may still be drawing the box).
  function captionsOn() {
    if (captionsBox()) return true;
    const b = captionsButton();
    return !!b && (/turn off captions/i.test(b.getAttribute("aria-label") || "") || b.getAttribute("aria-pressed") === "true");
  }

  // Turn captions on or off: click the button, or every other try press "c" (Meet's shortcut).
  function switchCaptions(attempt) {
    const b = captionsButton();
    if (b && attempt % 2 === 0) {
      b.click();
      return;
    }
    for (const type of ["keydown", "keyup"]) {
      document.body.dispatchEvent(new KeyboardEvent(type, { key: "c", code: "KeyC", keyCode: 67, which: 67, bubbles: true }));
    }
  }

  function title() {
    const el = document.querySelector("[data-meeting-title]");
    const t = (el && el.getAttribute("data-meeting-title")) ||
      clean((document.querySelector(".u6vdEc") || {}).textContent) ||
      document.title.replace(/^Meet\s*[-–—:]\s*/i, "");
    return clean(t).slice(0, 150);
  }

  // A short note on the Meet page itself, bottom left, for 6 seconds.
  function toast(text) {
    let el = document.getElementById("janus-meet-toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "janus-meet-toast";
      Object.assign(el.style, {
        position: "fixed", left: "16px", bottom: "96px", zIndex: "2147483647", maxWidth: "360px",
        background: "#1f2733", color: "#e8edf3", padding: "8px 12px", borderRadius: "8px",
        font: "13px/1.4 system-ui, sans-serif", boxShadow: "0 2px 10px rgba(0,0,0,.45)", pointerEvents: "none",
      });
      document.documentElement.appendChild(el);
    }
    el.textContent = text;
    el.style.display = "block";
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.style.display = "none"; }, 6000);
  }

  // One entry per caption block: the element holding the words, and the name just before it.
  function blocks(box) {
    const out = [], seen = new Set();
    const walk = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
    for (let t = walk.nextNode(); t; t = walk.nextNode()) {
      if (!t.data.trim()) continue;
      const el = t.parentElement;
      if (!el || seen.has(el) || el.closest(SKIP)) continue;
      const nameEl = el.previousElementSibling;
      if (!nameEl) continue;
      const speaker = clean(nameEl.textContent);
      if (!speaker || speaker.length > 80) continue;
      seen.add(el);
      out.push({ el, speaker, text: clean(el.textContent) });
    }
    return out;
  }

  // The captions box's layout without its words (tags, roles, text lengths), sent to Janus's
  // log when captions are on but no block was understood, so the reader can be fixed.
  function outline(el, depth = 0) {
    if (depth > 7) return "";
    const attrs = ["role", "aria-label", "tabindex"]
      .filter((a) => el.hasAttribute(a))
      .map((a) => `[${a}=${el.getAttribute(a).slice(0, 30)}]`).join("");
    const cls = el.classList.length ? "." + [...el.classList].slice(0, 3).join(".") : "";
    const own = [...el.childNodes].filter((n) => n.nodeType === 3 && n.data.trim()).map((n) => n.data.trim().length);
    const kids = [...el.children].slice(0, 12).map((c) => outline(c, depth + 1)).filter(Boolean);
    return `${el.tagName.toLowerCase()}${cls}${attrs}${own.length ? `{text:${own.join("+")}}` : ""}` +
      (kids.length ? `(${kids.join(" ")})` : "");
  }

  function post(body) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage({ type: "janus-meet", body }, (res) => {
          void chrome.runtime.lastError; // Janus isn't running
          resolve(res || null);
        });
      } catch (_) {
        resolve(null); // the extension was reloaded: this copy is orphaned
      }
    });
  }

  function start() {
    if (!meetingCode()) return toast("Open a Meet call first, then choose Take meeting notes.");
    armed = true;
    stopping = false;
    ccTries = 0;
    ccFailed = false;
    downToast = offToast = false;
    quietUntil = 0;
    lastPost = 0; // tell Janus now, so it shows "notes on" straight away
    toast(inCall() ? "Janus meeting notes: on. Turning captions on…"
      : "Janus meeting notes: on. They start when you join the call.");
  }

  function stop() {
    if (!armed) return toast("Janus meeting notes are not on.");
    armed = false;
    stopping = wasInCall; // nothing to tell Janus if the call hadn't started
    quietUntil = 0;
    turnOff = weTurnedOn; // captions go off again after the last words are sent
    weTurnedOn = false;
    if (!stopping) captionsOffIfWeTurnedThemOn();
    toast("Janus meeting notes: stopped. Ask your AI assistant for the meeting notes.");
  }

  function captionsOffIfWeTurnedThemOn() {
    if (turnOff && captionsOn()) switchCaptions(0);
    turnOff = false;
  }

  chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
    if (!msg || msg.type !== "janus-meet-control") return false;
    if (msg.on) start();
    else stop();
    reply({ ok: true, armed, in_call: inCall(), captions_on: !!captionsBox() });
    return false;
  });

  async function tick() {
    if (!chrome.runtime || !chrome.runtime.id) return clearInterval(timer); // orphaned copy
    const code = meetingCode();
    const now = Date.now();
    if (!code || busy || (!armed && !stopping)) return;
    if (now < quietUntil) return;
    const call = inCall();
    if (!call && !wasInCall) return; // the waiting room: nothing to say yet
    if (call && !wasInCall) ccTries = 0; // just joined: captions may need turning on
    let box = call ? captionsBox() : null;
    if (armed && call && !box && ccTries < CC_TRIES && now >= nextCc && !captionsOn()) {
      switchCaptions(ccTries++);
      weTurnedOn = true;
      nextCc = now + 2000;
      box = captionsBox();
    }
    if (box) ccTries = CC_TRIES; // on now; if you turn them off later, leave them off
    const failed = armed && call && !box && ccTries >= CC_TRIES && !ccFailed;
    const found = box ? blocks(box) : [];
    const changed = [];
    for (const b of found) {
      let id = ids.get(b.el);
      if (!id) {
        id = `${PAGE}-${next++}`;
        ids.set(b.el, id);
      }
      if (b.text && sent.get(id) !== b.speaker + "\n" + b.text) changed.push({ id, speaker: b.speaker, text: b.text });
    }
    if (!(capture && changed.length) && !stopping && !failed && call === wasInCall && now - lastPost < BEAT_MS) return;
    const body = {
      meeting: code, title: title(), in_call: call, captions_on: !!box,
      blocks: capture ? changed : [], stopped: stopping || undefined, captions_failed: failed || undefined,
    };
    if (box && !found.length && clean(box.textContent).length > 20 && debugSent < 3 && now - lastDebug > 60000) {
      body.debug = outline(box);
      debugSent++;
      lastDebug = now;
    }
    busy = true;
    lastPost = now;
    const res = await post(body).finally(() => { busy = false; });
    if (!res || !res.ok) {
      quietUntil = now + RETRY_MS;
      if (!downToast && armed) toast("Janus isn't running, so the meeting notes can't be saved yet. Start Janus; they'll carry on.");
      downToast = true;
      return;
    }
    downToast = false;
    if (failed) ccFailed = true;
    if (stopping) {
      stopping = false;
      captionsOffIfWeTurnedThemOn();
    }
    wasInCall = call;
    if (!call) armed = false; // left the call: notes stop with it
    capture = res.capture !== false;
    if (!capture && armed && !offToast) {
      toast("Meeting notes are switched off in Janus (cube menu → Meet notes).");
      offToast = true;
    }
    if (capture) for (const c of changed) sent.set(c.id, c.speaker + "\n" + c.text);
  }

  const timer = setInterval(() => { tick().catch(() => { busy = false; }); }, 1000);
})();
