// Janus "Watch with me": the captions of the YouTube video you are watching.
//
// You start it from the Janus cube (right-click → Watch with me) on the window you're watching.
// While a YouTube video is open in a visible tab, this asks Janus (through background.js) every
// few seconds whether it is the one being watched; Janus matches the tab to the window by title.
// Only then are captions sent: it turns YouTube's captions on (CC) if they're off, sends the words
// on screen with the video's time about once a second, and turns captions off again when Janus
// says watching has stopped, if it was the one that turned them on.
// It also sends pictures straight from the video (its own pixels, sharper than the screen and
// never covered by other windows): a small copy is compared every 2 s, and a full one is sent when
// the picture changed and settled, as Janus does for other windows.
// Nothing is sent while an ad plays. Without captions, Janus uses Windows Live Captions instead.
(() => {
  if (window.__janusWatch) return;
  window.__janusWatch = true;

  const ASK_MS = 3000; // not watched: ask again after this
  const PLAY_MS = 1000; // watched and playing: send the captions this often
  const PAUSE_MS = 4000; // watched and paused: "still here"
  const RETRY_MS = 20000; // Janus isn't running
  let watched = false, weTurnedOn = false, ccTries = 0, nextAt = 0, busy = false, toastTimer = 0;
  // pictures from the video
  const LOOK_MS = 2000, STILL = 0.02, CHANGE = 0.04, MIN_GAP = 4000, MOTION_GAP = 45000, MAX_W = 1600;
  let prevG = null, keptG = null, lastKeep = -Infinity, nextLook = 0, frames = ""; // "ok" / "blocked"
  const small = document.createElement("canvas");
  small.width = 160;
  small.height = 90;
  const big = document.createElement("canvas");

  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const isVideoPage = () => /^\/(watch|embed\/|live\/|shorts\/)/.test(location.pathname);
  const video = () => document.querySelector("video.html5-main-video") || document.querySelector("#movie_player video, .html5-video-player video");
  const player = () => document.getElementById("movie_player") || document.querySelector(".html5-video-player");
  const ccButton = () => document.querySelector(".ytp-subtitles-button");

  // YouTube hides the CC button, or labels it "unavailable", when a video has no captions.
  function ccAvailable(b) {
    if (!b || b.getAttribute("aria-disabled") === "true") return false;
    if (getComputedStyle(b).display === "none") return false;
    const label = b.getAttribute("data-title-no-tooltip") || b.getAttribute("title") || b.getAttribute("aria-label") || "";
    return !/unavailable/i.test(label);
  }
  const ccOn = (b) => !!b && b.getAttribute("aria-pressed") === "true";

  // The caption lines on screen now, as one line of text.
  function captionText() {
    const lines = [...document.querySelectorAll(".caption-visual-line")];
    const parts = lines.length
      ? lines.map((l) => [...l.querySelectorAll(".ytp-caption-segment")].map((s) => s.textContent).join(" "))
      : [...document.querySelectorAll(".ytp-caption-segment")].map((s) => s.textContent);
    return clean(parts.join(" "));
  }

  function videoTitle() {
    return clean(document.title.replace(/^\(\d+\)\s*/, "").replace(/\s+-\s+YouTube$/, "")).slice(0, 200);
  }

  function pageUrl() {
    const u = new URL(location.href);
    const v = u.searchParams.get("v");
    return v ? `https://www.youtube.com/watch?v=${v}` : `${u.origin}${u.pathname}`;
  }

  // The video's picture as 160 x 90 grey values (throws if Chrome won't let pages read it).
  function grey(v) {
    const ctx = small.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(v, 0, 0, 160, 90);
    const d = ctx.getImageData(0, 0, 160, 90).data;
    const g = new Uint8Array(160 * 90);
    for (let i = 0; i < g.length; i++) g[i] = (d[i * 4] * 299 + d[i * 4 + 1] * 587 + d[i * 4 + 2] * 114) / 1000;
    return g;
  }

  // Share of the picture (16 x 9 areas) that differs between two grey copies.
  function changed(a, b) {
    const cells = new Float32Array(144);
    for (let y = 0; y < 90; y++) {
      for (let x = 0; x < 160; x++) cells[((y / 10) | 0) * 16 + ((x / 10) | 0)] += Math.abs(a[y * 160 + x] - b[y * 160 + x]);
    }
    let n = 0;
    for (const c of cells) if (c / 100 > 12) n++;
    return n / 144;
  }

  // A full picture (JPEG data URL) when the video's picture changed and settled, else null.
  function lookAtVideo(v, now) {
    if (frames === "blocked" || now < nextLook || v.readyState < 2 || !v.videoWidth) return null;
    nextLook = now + LOOK_MS;
    let g;
    try {
      g = grey(v);
    } catch (_) {
      frames = "blocked"; // Janus takes pictures of the window instead
      return null;
    }
    frames = "ok";
    let lo = 255, hi = 0;
    for (const x of g) { if (x < lo) lo = x; if (x > hi) hi = x; }
    if (hi - lo < 10) return null; // a blank (black) picture: the video isn't drawn yet
    const moved = prevG ? changed(g, prevG) : 1;
    const differs = keptG ? changed(g, keptG) : 1;
    prevG = g;
    if (differs < CHANGE || now - lastKeep < (moved < STILL ? MIN_GAP : MOTION_GAP)) return null;
    const w = Math.min(v.videoWidth, MAX_W);
    big.width = w;
    big.height = Math.round(v.videoHeight * w / v.videoWidth);
    big.getContext("2d").drawImage(v, 0, 0, big.width, big.height);
    try {
      const data = big.toDataURL("image/jpeg", 0.8);
      keptG = g;
      lastKeep = now;
      return data;
    } catch (_) {
      frames = "blocked";
      return null;
    }
  }

  function toast(text) {
    let el = document.getElementById("janus-watch-toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "janus-watch-toast";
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

  function post(body) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage({ type: "janus-watch", body }, (res) => {
          void chrome.runtime.lastError; // Janus isn't running
          resolve(res || null);
        });
      } catch (_) {
        resolve(null); // the extension was reloaded: this copy is orphaned
      }
    });
  }

  function captionsBackOff() {
    const b = ccButton();
    if (weTurnedOn && ccOn(b)) b.click();
    weTurnedOn = false;
  }

  async function tick() {
    if (!chrome.runtime || !chrome.runtime.id) return clearInterval(timer); // orphaned copy
    const now = Date.now();
    if (busy || now < nextAt) return;
    const v = video();
    if (!v || !isVideoPage() || document.visibilityState !== "visible") {
      nextAt = now + ASK_MS;
      return;
    }
    const b = ccButton();
    const ad = !!(player() && player().classList.contains("ad-showing"));
    const playing = !v.paused && !v.ended;
    const body = {
      title: videoTitle(), url: pageUrl(), playing, ad,
      time: Number.isFinite(v.currentTime) ? Math.round(v.currentTime * 10) / 10 : null,
      duration: Number.isFinite(v.duration) ? Math.round(v.duration) : null,
      captions_available: ccAvailable(b), captions_on: ccOn(b),
      text: watched && !ad && ccOn(b) ? captionText() : "", // words leave the page only while watched
    };
    if (watched && !ad) {
      const picture = lookAtVideo(v, now);
      if (picture) body.picture = picture;
      body.frames = frames;
    }
    busy = true;
    const res = await post(body).finally(() => { busy = false; });
    if (!res || !res.ok) {
      nextAt = now + RETRY_MS;
      return;
    }
    if (!res.watch) {
      if (watched) {
        watched = false;
        captionsBackOff();
        toast("Janus stopped watching. Ask your AI assistant what it learned.");
      }
      nextAt = now + ASK_MS;
      return;
    }
    if (!watched) {
      watched = true;
      ccTries = 0;
      prevG = keptG = null;
      lastKeep = -Infinity;
      nextLook = 0;
      toast("Janus is watching with you: saving the captions and the screens that change.");
    }
    if (ccOn(b)) ccTries = 3; // on: if you turn them off later, leave them off
    else if (body.captions_available && ccTries < 3) {
      ccTries++;
      b.click();
      weTurnedOn = true;
    }
    nextAt = now + (playing ? PLAY_MS : PAUSE_MS);
  }

  const timer = setInterval(() => { tick().catch(() => { busy = false; }); }, 500);
})();
