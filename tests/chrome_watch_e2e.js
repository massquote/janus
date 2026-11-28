// End-to-end test of "Watch with me" in the Janus Reader extension (watch.js + background.js),
// in headless Chromium: no Google account, no sound. A fake YouTube page (YouTube's player layout:
// a playing <video>, the CC button, caption lines) is served at https://www.youtube.com/watch…,
// and a stand-in Janus on 127.0.0.1:7878 records what the extension sends and answers whether
// the tab is the one being watched (cube → Watch with me), as the real one does.
//
//   node tests/chrome_watch_e2e.js   (from WSL; needs Playwright's Chromium, not the headless shell)
const http = require("http");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");

const EXT = path.resolve(__dirname, "..", "chrome-reader");
const ID = "bofcgmmidbkjdjgmcpnemfhfiimiampl";
const CLIP = fs.readFileSync(path.join(__dirname, "watch_clip.webm"));
const page = (title) => `<!doctype html><html><head><title>${title} - YouTube</title></head><body>
<div id="movie_player" class="html5-video-player">
  <video class="html5-main-video" muted autoplay loop playsinline src="https://www.youtube.com/clip.webm"></video>
  <button class="ytp-subtitles-button" aria-pressed="false" data-title-no-tooltip="Subtitles/closed captions"></button>
  <div id="ytp-caption-window-container"></div>
</div>
<script>
  // Like YouTube: the CC button shows / hides the caption lines.
  window.ccClicks = 0;
  window.lines = [];
  const cc = document.querySelector(".ytp-subtitles-button");
  function render() {
    const on = cc.getAttribute("aria-pressed") === "true";
    document.getElementById("ytp-caption-window-container").innerHTML = on && lines.length
      ? '<div class="caption-window"><span class="captions-text">' + lines.map((l) =>
          '<span class="caption-visual-line"><span class="ytp-caption-segment">' + l + '</span></span>').join("") +
        '</span></div>' : "";
  }
  cc.addEventListener("click", () => {
    window.ccClicks++;
    cc.setAttribute("aria-pressed", cc.getAttribute("aria-pressed") === "true" ? "false" : "true");
    render();
  });
  function say(...l) { window.lines = l; render(); }
  function noCaptions() { cc.style.display = "none"; }
  function ad(on) { document.getElementById("movie_player").classList.toggle("ad-showing", on); }
</script>
</body></html>`;

const got = [];
let watched = ""; // the tab title Janus is watching ("" = not watching)
let down = false;
const fake = http.createServer((req, res) => {
  if (down) return req.socket.destroy(); // Janus isn't running
  let body = "";
  req.on("data", (d) => (body += d));
  req.on("end", () => {
    const b = JSON.parse(body || "{}");
    got.push({ path: req.url, origin: req.headers.origin, body: b, at: Date.now() });
    const watch = !!watched && b.tab_title === watched && b.active === true;
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ ok: true, watch, captions: b.captions_available ? "on" : "none" }));
  });
});

let failures = 0;
function check(name, ok, detail) {
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : "  -> " + JSON.stringify(detail).slice(0, 600)}`);
  if (!ok) failures++;
}
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(cond, ms = 6000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (await cond()) return true;
    await wait(100);
  }
  return false;
}
const of = (title) => got.filter((g) => g.body.tab_title === `${title} - YouTube`);
const texts = (title) => of(title).map((g) => g.body.text).filter(Boolean);
const toastOf = (p) => p.evaluate(() => (document.getElementById("janus-watch-toast") || {}).textContent || "");
const clicks = (p) => p.evaluate(() => window.ccClicks);
const ccOn = (p) => p.evaluate(() => document.querySelector(".ytp-subtitles-button").getAttribute("aria-pressed") === "true");

(async () => {
  await new Promise((r) => fake.listen(7878, "127.0.0.1", r));
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "watch-prof-"));
  const ctx = await chromium.launchPersistentContext(dir, {
    headless: true,
    channel: "chromium",
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`, "--autoplay-policy=no-user-gesture-required"],
  });
  await ctx.route("https://www.youtube.com/**", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/clip.webm") return route.fulfill({ status: 200, contentType: "video/webm", body: CLIP });
    const titles = { abc123: "Laravel queues in 10 minutes", own: "My own captions", nocc: "No captions here" };
    return route.fulfill({ status: 200, contentType: "text/html", body: page(titles[url.searchParams.get("v")] || "Other") });
  });
  let [sw] = ctx.serviceWorkers();
  if (!sw) sw = await ctx.waitForEvent("serviceworker");
  check("extension loads with the fixed ID", sw.url().startsWith(`chrome-extension://${ID}/`), sw.url());

  // 1. Not watched: the page asks, but no words leave it, even with captions on.
  const p = await ctx.newPage();
  await p.goto("https://www.youtube.com/watch?v=abc123&t=5s&list=xyz");
  await p.evaluate(() => { document.querySelector(".ytp-subtitles-button").click(); say("Private words nobody chose to save"); });
  check("the page asks Janus", await waitFor(() => of("Laravel queues in 10 minutes").length >= 2), got.slice(-2));
  check("no words sent while not watched", texts("Laravel queues in 10 minutes").length === 0, texts("Laravel queues in 10 minutes"));
  check("no pictures sent while not watched", !of("Laravel queues in 10 minutes").some((g) => g.body.picture || g.body.frames), 0);
  const a = of("Laravel queues in 10 minutes").slice(-1)[0];
  check("from the extension, to /watch/page", a.path === "/watch/page" && a.origin === `chrome-extension://${ID}`, a);
  check("tab title + in front added by the extension", a.body.active === true && a.body.frame === 0, a.body);
  check("clean link (video id only)", a.body.url === "https://www.youtube.com/watch?v=abc123", a.body.url);
  check("video name without ' - YouTube'", a.body.title === "Laravel queues in 10 minutes", a.body.title);
  check("captions available + on reported", a.body.captions_available === true && a.body.captions_on === true, a.body);
  check("the video is playing, with its time", a.body.playing === true && typeof a.body.time === "number", a.body);
  await p.evaluate(() => { document.querySelector(".ytp-subtitles-button").click(); say(); }); // the user turns them off again
  const n0 = (await clicks(p));

  // 2. Watched (cube → Watch with me): captions turned on with one click, words sent with the time.
  watched = "Laravel queues in 10 minutes - YouTube";
  check("captions turned on by the extension", await waitFor(() => ccOn(p)), 0);
  check("…with one click on the CC button", (await clicks(p)) === n0 + 1, await clicks(p));
  check("the page says it's watching", /watching with you/.test(await toastOf(p)), await toastOf(p));
  await p.evaluate(() => say("In this video we set up"));
  check("caption words sent", await waitFor(() => texts("Laravel queues in 10 minutes").includes("In this video we set up")), got.slice(-2));
  await p.evaluate(() => say("In this video we set up", "Laravel queues."));
  check("two caption lines sent as one text",
    await waitFor(() => texts("Laravel queues in 10 minutes").includes("In this video we set up Laravel queues.")), got.slice(-2));
  const times = of("Laravel queues in 10 minutes").map((g) => g.body.time).filter((t) => typeof t === "number");
  check("the video's time goes up", times.length > 2 && times.some((t, i) => i && t !== times[i - 1]), times.slice(-6));
  const rate0 = got.length;
  await wait(3000);
  check("about once a second while playing", got.length - rate0 >= 2 && got.length - rate0 <= 5, got.length - rate0);

  // Pictures straight from the video, only while watched.
  const pics = (title) => of(title).filter((g) => g.body.picture);
  check("a picture from the video sent", await waitFor(() => pics("Laravel queues in 10 minutes").length >= 1), of("Laravel queues in 10 minutes").slice(-1).map((g) => g.body.frames));
  const pic = (pics("Laravel queues in 10 minutes")[0] || {}).body || {};
  const jpg = Buffer.from(String(pic.picture || "").replace(/^data:image\/jpeg;base64,/, ""), "base64");
  check("…a JPEG at the video's own size (160x90 clip)", jpg[0] === 0xff && jpg[1] === 0xd8 && jpg.includes(Buffer.from([0xff, 0xc0, 0x00, 0x11, 0x08, 0x00, 0x5a, 0x00, 0xa0])), jpg.slice(0, 4));
  check("…and the page says its pictures work", pic.frames === "ok", pic.frames);
  const picsNow = pics("Laravel queues in 10 minutes").length;
  await wait(3000);
  check("not a picture every look (only when it changes and settles)", pics("Laravel queues in 10 minutes").length - picsNow <= 1, pics("Laravel queues in 10 minutes").length - picsNow);

  // 3. An ad: nothing it says is sent.
  await p.evaluate(() => { ad(true); say("Buy this car today"); });
  await wait(2500);
  check("no words sent during an ad", !texts("Laravel queues in 10 minutes").includes("Buy this car today"), texts("Laravel queues in 10 minutes").slice(-2));
  await p.evaluate(() => { ad(false); say("Back to the queues."); });
  check("words again after the ad", await waitFor(() => texts("Laravel queues in 10 minutes").includes("Back to the queues.")), 0);

  // 4. Paused: still reported (so Janus doesn't switch to Live Captions), less often.
  await p.evaluate(() => document.querySelector("video").pause());
  await wait(1500);
  const paused0 = got.length;
  await wait(6000);
  const pausedNow = got.slice(paused0);
  check("paused: still reported, every few seconds", pausedNow.length >= 1 && pausedNow.length <= 3 && pausedNow.every((g) => g.body.playing === false), pausedNow.map((g) => g.body.playing));
  await p.evaluate(() => document.querySelector("video").play());

  // 5. Stopped (cube → Stop watching): captions off again (the extension turned them on), no more words.
  watched = "";
  check("captions turned off again", await waitFor(() => ccOn(p).then((on) => !on)), 0);
  check("the page says it stopped", /stopped watching/.test(await toastOf(p)), await toastOf(p));
  const stopped = got.length;
  await p.evaluate(() => { document.querySelector(".ytp-subtitles-button").click(); say("After the stop"); });
  await wait(4000);
  check("no words after stopping", !got.slice(stopped).some((g) => g.body.text), got.slice(stopped).map((g) => g.body.text));
  check("no pictures after stopping", !got.slice(stopped).some((g) => g.body.picture), 0);
  check("…and only a quiet ask every few seconds", got.length - stopped <= 2, got.length - stopped);
  await p.close();

  // 6. Captions the user turned on themselves stay on after watching stops.
  const p2 = await ctx.newPage();
  await p2.goto("https://www.youtube.com/watch?v=own");
  await p2.evaluate(() => { document.querySelector(".ytp-subtitles-button").click(); say("Hello from my own captions"); });
  watched = "My own captions - YouTube";
  check("his captions read", await waitFor(() => texts("My own captions").includes("Hello from my own captions")), of("My own captions").slice(-1));
  check("…without clicking CC", (await clicks(p2)) === 1, await clicks(p2));
  watched = "";
  await wait(4000);
  check("his captions left on after stopping", (await ccOn(p2)) && (await clicks(p2)) === 1, await clicks(p2));
  await p2.close();

  // 7. A video without captions: said so (Janus then uses Live Captions), nothing clicked.
  const p3 = await ctx.newPage();
  await p3.goto("https://www.youtube.com/watch?v=nocc");
  await p3.evaluate(() => noCaptions());
  watched = "No captions here - YouTube";
  check("no captions reported", await waitFor(() => of("No captions here").some((g) => g.body.captions_available === false)), of("No captions here").slice(-1));
  await wait(2500);
  check("…and the hidden CC button isn't clicked", (await clicks(p3)) === 0, await clicks(p3));

  // 8. Janus not running: it backs off instead of asking every second.
  down = true;
  await wait(1500);
  const before = got.length;
  let asked = 0;
  const count = () => asked++;
  fake.on("connection", count);
  await wait(8000);
  fake.off("connection", count);
  check("Janus down: backs off", asked <= 2 && got.length === before, asked);
  down = false;
  watched = "";
  await p3.close();

  await ctx.close();
  fake.close();
  console.log(failures ? `${failures} FAILED` : "ALL PASSED");
  process.exit(failures ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
