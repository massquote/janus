// End-to-end test of the Meet notes part of the Janus Reader extension (meet.js + background.js)
// in headless Chromium: no Google account, no sound. Fake Meet pages (same layout as Meet's
// captions, and a captions button that works like Meet's) are served at https://meet.google.com/…,
// and a stand-in Janus on 127.0.0.1:7878 records what the extension sends. The right-click
// items are called the way Chrome calls them (meetControl in background.js).
//
//   node tests/chrome_meet_e2e.js   (from WSL; needs Playwright's Chromium, not the headless shell)
const http = require("http");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");

const EXT = path.resolve(__dirname, "..", "chrome-reader");
const ID = "bofcgmmidbkjdjgmcpnemfhfiimiampl";
const PAGE = `<!doctype html><html><head><title>Meet - Weekly sync</title></head><body>
<div id="controls"></div>
<div id="stage"></div>
<script>
  // Like Meet: the captions button (or the c key) shows / hides the captions box.
  window.ccClicks = 0;
  function setCaptions(on) {
    const b = document.getElementById("cc");
    if (!b) return;
    b.setAttribute("aria-label", on ? "Turn off captions (c)" : "Turn on captions (c)");
    b.querySelector("i").textContent = on ? "closed_caption" : "closed_caption_off";
    document.getElementById("stage").innerHTML = on ? \`
      <div role="region" aria-label="Captions" tabindex="0">
        <div class="wrap"></div>
        <div><button><i class="google-symbols">arrow_downward</i></button></div>
      </div>\` : "";
  }
  function join(withCaptionsButton) {
    document.getElementById("controls").innerHTML =
      '<button aria-label="Leave call"><i class="google-symbols">call_end</i></button>' +
      (withCaptionsButton ? '<button id="cc" aria-label="Turn on captions (c)"><i class="google-symbols">closed_caption_off</i></button>' : "");
    const b = document.getElementById("cc");
    if (b) b.addEventListener("click", () => { window.ccClicks++; setCaptions(!document.querySelector('[role="region"]')); });
  }
  function say(id, name, text) {
    let blk = document.getElementById(id);
    if (!blk) {
      document.querySelector(".wrap").insertAdjacentHTML("beforeend",
        '<div class="blk" id="' + id + '"><div class="hdr"><img alt=""><span>' + name + '</span></div><div class="txt"></div></div>');
      blk = document.getElementById(id);
    }
    const txt = blk.querySelector(".txt");
    if (txt.firstChild) txt.firstChild.data = text; else txt.appendChild(document.createTextNode(text));
  }
</script>
</body></html>`;

const got = [];
let capture = true;
const fake = http.createServer((req, res) => {
  let body = "";
  req.on("data", (d) => (body += d));
  req.on("end", () => {
    got.push({ path: req.url, origin: req.headers.origin, body: JSON.parse(body || "{}") });
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ ok: true, capture, lines: 0 }));
  });
});

let failures = 0;
function check(name, ok, detail) {
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : "  -> " + JSON.stringify(detail).slice(0, 600)}`);
  if (!ok) failures++;
}
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(cond, ms = 5000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (await cond()) return true;
    await wait(100);
  }
  return false;
}
const of = (code) => got.filter((g) => g.body.meeting === code);
const blocksOf = (code) => of(code).flatMap((g) => g.body.blocks || []);
const toastOf = (page) => page.evaluate(() => (document.getElementById("janus-meet-toast") || {}).textContent || "");

(async () => {
  await new Promise((r) => fake.listen(7878, "127.0.0.1", r));
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "meet-prof-"));
  const ctx = await chromium.launchPersistentContext(dir, {
    headless: true,
    channel: "chromium",
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`],
  });
  await ctx.route("https://meet.google.com/**", (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: PAGE }));
  let [sw] = ctx.serviceWorkers();
  if (!sw) sw = await ctx.waitForEvent("serviceworker");
  check("extension loads with the fixed ID", sw.url().startsWith(`chrome-extension://${ID}/`), sw.url());
  const menu = (code, on) => sw.evaluate(async ([code, on]) => {
    const [tab] = await chrome.tabs.query({ url: `https://meet.google.com/${code}` });
    return meetControl(tab, on);
  }, [code, on]);

  // 0. Not started: captions on, people talking, nothing leaves the page.
  const p0 = await ctx.newPage();
  await p0.goto("https://meet.google.com/qqq-wwww-eee");
  await p0.evaluate(() => { join(true); setCaptions(true); say("x1", "Sam Lee", "Private talk nobody asked to save"); });
  await wait(3000);
  check("nothing sent unless Take meeting notes was chosen", of("qqq-wwww-eee").length === 0, of("qqq-wwww-eee"));
  await p0.close();

  // 1. Started in the waiting room: nothing sent yet, the page says when it starts.
  const page = await ctx.newPage();
  await page.goto("https://meet.google.com/abc-defg-hij");
  const r1 = await menu("abc-defg-hij", true);
  check("the right-click reaches the Meet tab", r1 && r1.ok && r1.armed === true && r1.in_call === false, r1);
  check("the page says notes start on joining", /start when you join/.test(await toastOf(page)), await toastOf(page));
  await wait(2500);
  check("nothing sent before joining", of("abc-defg-hij").length === 0, of("abc-defg-hij"));

  // 2. Joined: the extension turns captions on with Meet's button, and Janus hears about it.
  await page.evaluate(() => join(true));
  check("captions turned on by the extension", await waitFor(() => page.evaluate(() => !!document.querySelector('[role="region"]'))),
    await page.evaluate(() => window.ccClicks));
  check("…with one click on Meet's captions button", (await page.evaluate(() => window.ccClicks)) === 1, await page.evaluate(() => window.ccClicks));
  check("joining is reported", await waitFor(() => of("abc-defg-hij").some((g) => g.body.in_call && g.body.captions_on)), of("abc-defg-hij"));
  let g = of("abc-defg-hij")[0];
  check("from the extension, to /meet/update", g.path === "/meet/update" && g.origin === `chrome-extension://${ID}`, g);
  check("code + title sent", g.body.meeting === "abc-defg-hij" && g.body.title === "Weekly sync", g.body);

  // 3. People talk. Meet's layout: block = [name part (avatar + name), text part].
  await page.evaluate(() => say("b1", "You", "Hello every"));
  check("first caption sent", await waitFor(() => blocksOf("abc-defg-hij").some((b) => b.text === "Hello every")), got.slice(-3));
  const first = blocksOf("abc-defg-hij").find((b) => b.text === "Hello every");
  check("speaker read from the name part", first && first.speaker === "You", first);
  check("icon text never read as speech", !blocksOf("abc-defg-hij").some((b) => /arrow_downward|call_end|closed_caption/.test(b.text + b.speaker)), blocksOf("abc-defg-hij"));
  await page.evaluate(() => say("b1", "You", "Hello everyone, can you hear me?"));
  check("growing text sent under the same id",
    await waitFor(() => blocksOf("abc-defg-hij").some((b) => b.id === first.id && b.text === "Hello everyone, can you hear me?")), blocksOf("abc-defg-hij"));
  const before = got.length;
  await page.evaluate(() => say("b2", "Sam Lee", "Yes, loud and clear."));
  check("new speaker sent", await waitFor(() => blocksOf("abc-defg-hij").some((b) => b.speaker === "Sam Lee")), blocksOf("abc-defg-hij"));
  const second = got.slice(before).find((x) => (x.body.blocks || []).some((b) => b.speaker === "Sam Lee"));
  check("only the changed block is sent", second && second.body.blocks.length === 1, second && second.body);
  check("a different id for the new block", second && second.body.blocks[0].id !== first.id, second && second.body.blocks);
  await page.evaluate(() => say("b1", "You", "Hello everyone, can you all hear me?"));
  check("correction to an earlier block sent",
    await waitFor(() => blocksOf("abc-defg-hij").some((b) => b.id === first.id && b.text.includes("can you all hear"))), blocksOf("abc-defg-hij"));
  const quiet = got.length;
  await wait(3000);
  check("no repeats while nothing changes", got.length === quiet, got.slice(quiet));

  // 4. Stop meeting notes: the last words and "stopped" go to Janus, captions go off again.
  await page.evaluate(() => say("b2", "Sam Lee", "Yes, loud and clear. Bye."));
  await menu("abc-defg-hij", false);
  check("stop is reported", await waitFor(() => of("abc-defg-hij").some((x) => x.body.stopped)), of("abc-defg-hij").slice(-2));
  const st = of("abc-defg-hij").find((x) => x.body.stopped);
  check("…with the last words", (st.body.blocks || []).some((b) => b.text === "Yes, loud and clear. Bye.") ||
    blocksOf("abc-defg-hij").some((b) => b.text === "Yes, loud and clear. Bye."), st.body);
  check("captions turned off again (we turned them on)", await waitFor(() => page.evaluate(() => !document.querySelector('[role="region"]'))), 0);
  check("the page says stopped", /stopped/.test(await toastOf(page)), await toastOf(page));
  const afterStop = got.length;
  await page.evaluate(() => { setCaptions(true); say("b3", "Sam Lee", "Said after the stop"); });
  await wait(3000);
  check("nothing sent after stopping", got.length === afterStop && !blocksOf("abc-defg-hij").some((b) => /after the stop/.test(b.text)), got.slice(afterStop));
  await page.evaluate(() => setCaptions(false));

  // 5. Janus's cube menu switched saving off: nothing sent, and the page says why.
  capture = false;
  await menu("abc-defg-hij", true);
  check("the page says notes are switched off in Janus", await waitFor(() => toastOf(page).then((t) => /switched off in Janus/.test(t))), await toastOf(page));
  const off = got.length;
  await page.evaluate(() => say("b4", "Sam Lee", "Secret part"));
  await wait(3000);
  check("nothing sent while saving is off", !got.slice(off).some((x) => (x.body.blocks || []).length), got.slice(off));
  check("no flood while saving is off", got.length - off <= 1, got.length - off);
  capture = true;

  // 6. Leaving the call stops the notes: one last message, then silence.
  await wait(10500); // the next "still here" brings Janus's capture: true
  await page.evaluate(() => { document.getElementById("controls").innerHTML = ""; document.getElementById("stage").innerHTML = ""; });
  check("leaving is reported", await waitFor(() => of("abc-defg-hij").some((x) => x.body.in_call === false)), of("abc-defg-hij").slice(-2));
  const left = got.length;
  await wait(2500);
  check("silent after leaving", got.length === left, got.slice(left));

  // 7. Captions can't be turned on (no button, the c key does nothing): Janus is told once.
  const p2 = await ctx.newPage();
  await p2.goto("https://meet.google.com/nop-qrst-uvw");
  await p2.evaluate(() => join(false));
  await menu("nop-qrst-uvw", true);
  check("captions-off reported after the tries", await waitFor(() => of("nop-qrst-uvw").some((x) => x.body.captions_failed), 22000), of("nop-qrst-uvw").slice(-2));
  await menu("nop-qrst-uvw", false);

  // 8. A captions box this reader doesn't understand: its layout (no words) goes to Janus's log.
  const p3 = await ctx.newPage();
  await p3.goto("https://meet.google.com/xyz-abcd-efg");
  await p3.evaluate(() => {
    join(true);
    document.getElementById("stage").innerHTML =
      '<div role="region" aria-label="Captions"><div><p>some caption words in a layout nobody expected</p></div></div>';
  });
  await menu("xyz-abcd-efg", true);
  check("layout outline sent", await waitFor(() => of("xyz-abcd-efg").some((x) => x.body.debug)), of("xyz-abcd-efg").slice(-2));
  const dbg = (of("xyz-abcd-efg").find((x) => x.body.debug) || {}).body || {};
  check("outline has the structure, not the words", /region/.test(dbg.debug) && /text:\d+/.test(dbg.debug) &&
    !/caption words/.test(dbg.debug), dbg.debug);

  await ctx.close();
  fake.close();
  console.log(failures ? `${failures} FAILED` : "ALL PASSED");
  process.exit(failures ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
