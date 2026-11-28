// Run from WSL: node tests/chrome_reader_e2e.js   (Playwright from $PLAYWRIGHT or node_modules;
// full Chromium, hidden; needs ports 7878 + 7879 free in WSL, so it never touches the real Janus).
// End-to-end test of the Janus Reader extension in headless Chromium (no sound, no Windows).
// A stand-in Janus on 127.0.0.1:7878 records what the extension sends.
const http = require("http");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");

const EXT = path.resolve(__dirname, "..", "chrome-reader");
const ID = "bofcgmmidbkjdjgmcpnemfhfiimiampl";
const PAGE = `<!doctype html><html><head><title>Reader test page</title>
<style>.gone{display:none}</style></head><body>
<nav><a href="#">Home</a> <a href="#">Menu item</a></nav>
<article>
  <h1>Big heading</h1>
  <p id="p1">First paragraph has <b>bold words</b> inside it.</p>
  <p id="p2">Second paragraph starts here and PURPLE is the clicked word, then more.</p>
  <div class="gone">Hidden text must not be read.</div>
  <script>var notRead = "script text";</script>
  <p id="p3">Third paragraph ends &amp; the article.</p>
</article>
<footer>Footer links</footer>
</body></html>`;

const got = [];
let janusUp = true;
const fake = http.createServer((req, res) => {
  let body = "";
  req.on("data", (d) => (body += d));
  req.on("end", () => {
    if (!janusUp) { req.socket.destroy(); return; }
    got.push({ path: req.url, origin: req.headers.origin, body: body ? JSON.parse(body) : null });
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ ok: true, queued: 1 }));
  });
});
const site = http.createServer((req, res) => { res.writeHead(200, { "Content-Type": "text/html" }); res.end(PAGE); });

let failures = 0;
function check(name, ok, detail) {
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : "  -> " + JSON.stringify(detail)}`);
  if (!ok) failures++;
}
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  await new Promise((r) => fake.listen(7878, "127.0.0.1", r));
  await new Promise((r) => site.listen(7879, "127.0.0.1", r));
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "reader-prof-"));
  const ctx = await chromium.launchPersistentContext(dir, {
    headless: true,
    channel: "chromium",
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`],
  });
  let [sw] = ctx.serviceWorkers();
  if (!sw) sw = await ctx.waitForEvent("serviceworker");
  check("extension loads with the fixed ID", sw.url().startsWith(`chrome-extension://${ID}/`), sw.url());

  const page = await ctx.newPage();
  await page.goto("http://127.0.0.1:7879/page.html");
  await wait(500);

  // right-click the word PURPLE
  const box = await page.evaluate(() => {
    const t = document.getElementById("p2").firstChild;
    const i = t.data.indexOf("PURPLE");
    const r = document.createRange();
    r.setStart(t, i + 2); r.setEnd(t, i + 3);
    const b = r.getBoundingClientRect();
    return { x: b.left + b.width / 2, y: b.top + b.height / 2 };
  });
  await page.mouse.click(box.x, box.y, { button: "right" });
  await wait(200);
  await page.keyboard.press("Escape");

  const run = (item) => sw.evaluate(async (item) => {
    const [tab] = await chrome.tabs.query({ url: "http://127.0.0.1:7879/*" });
    await handle({ menuItemId: item, frameId: 0 }, tab);
  }, item);

  // 1. from here
  await run("here");
  await wait(300);
  let r = got.pop();
  check("'from here' reaches Janus", r && r.path === "/reader/speak", r);
  check("sent with the extension's Origin", r && r.origin === `chrome-extension://${ID}`, r && r.origin);
  const here = (r && r.body.chunks) || [];
  check("starts at the clicked word", here[0] && here[0].startsWith("PURPLE is the clicked word"), here);
  check("then the next paragraphs, footer included", JSON.stringify(here) ===
    JSON.stringify(["PURPLE is the clicked word, then more.", "Third paragraph ends & the article.", "Footer links"]), here);
  check("mode + title sent", r && r.body.mode === "here" && r.body.title === "Reader test page", r && r.body);

  // 2. whole page (main article)
  await run("page");
  await wait(300);
  r = got.pop();
  const whole = (r && r.body.chunks) || [];
  check("whole page = the article, in order", JSON.stringify(whole) === JSON.stringify([
    "Big heading", "First paragraph has bold words inside it.",
    "Second paragraph starts here and PURPLE is the clicked word, then more.",
    "Third paragraph ends & the article."]), whole);
  check("no hidden, script, menu or footer text", !whole.join(" ").match(/Hidden|script text|Menu item|Footer/), whole);

  // 3. selection
  await page.evaluate(() => {
    const t = document.getElementById("p1").firstChild;
    const r = document.createRange();
    r.setStart(t, 0); r.setEnd(document.getElementById("p1"), 3);
    getSelection().removeAllRanges(); getSelection().addRange(r);
  });
  await run("selection");
  await wait(300);
  r = got.pop();
  check("selected text", r && JSON.stringify(r.body.chunks) === JSON.stringify(["First paragraph has bold words inside it."]), r && r.body);

  // 4. stop
  await run("stop");
  await wait(300);
  r = got.pop();
  check("stop reaches Janus", r && r.path === "/reader/stop" && r.origin === `chrome-extension://${ID}`, r);

  // 4b. pause / resume: the menu item and the shortcuts
  await run("pause");
  await wait(300);
  r = got.pop();
  check("pause/resume reaches Janus", r && r.path === "/reader/toggle" && r.origin === `chrome-extension://${ID}`, r);
  const cmds = await sw.evaluate(() => chrome.commands.getAll());
  const keyOf = (n) => (cmds.find((c) => c.name === n) || {}).shortcut;
  check("shortcuts: Alt+Shift+. pauses/resumes, Alt+Shift+S stops",
    /Alt\+Shift\+(\.|Period)/.test(keyOf("pause-resume") || "") && keyOf("stop-reading") === "Alt+Shift+S", cmds);
  await sw.evaluate(() => togglePause());
  await wait(200);
  r = got.pop();
  check("the pause/resume command's handler calls /reader/toggle", r && r.path === "/reader/toggle", r);
  await sw.evaluate(() => stopAll());
  await wait(200);
  r = got.pop();
  check("the stop command's handler calls /reader/stop", r && r.path === "/reader/stop", r);

  // 5. Janus not running -> Chrome's own voice, a bit faster
  janusUp = false;
  await sw.evaluate(() => {
    self.__tts = []; self.__ttsCtl = [];
    chrome.tts.speak = (t, o) => self.__tts.push([t, o]);
    chrome.tts.stop = () => self.__ttsCtl.push("stop");
    chrome.tts.pause = () => self.__ttsCtl.push("pause");
    chrome.tts.resume = () => self.__ttsCtl.push("resume");
  });
  await run("page");
  await wait(500);
  const tts = await sw.evaluate(() => self.__tts);
  check("falls back to Chrome's voice when Janus is off", tts.length === 4 && tts[0][0] === "Big heading", tts);
  check("fallback speed 1.25 and queued in order", tts.every(([, o], i) => o.rate === 1.25 && o.enqueue === (i > 0)), tts);
  await sw.evaluate(() => { self.__ttsCtl = []; });
  await run("pause");
  await run("pause");
  await sw.evaluate(() => stopAll());
  await wait(300);
  const ctl = await sw.evaluate(() => self.__ttsCtl);
  check("fallback: pause, resume, stop with Chrome's voice", JSON.stringify(ctl) === JSON.stringify(["pause", "resume", "stop"]), ctl);

  await ctx.close();
  fake.close(); site.close();
  console.log(failures ? `${failures} FAILED` : "ALL PASSED");
  process.exit(failures ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
