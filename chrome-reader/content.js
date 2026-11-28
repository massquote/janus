// Janus Reader, page side: works out which text to read.
//
// It only remembers where the last right-click was. Nothing leaves the page until a "Read ..."
// item is chosen; then the background script asks for the text and hands it to Janus.
//
// Modes:
//   here       from the word that was right-clicked to the end of the page
//   page       the whole page: its main article when one holds most of the text, else everything
//   selection  the selected text
(() => {
  if (globalThis.__janusReader) return; // added twice (manifest + the background's fallback)

  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "SVG", "CANVAS", "IFRAME",
    "OBJECT", "SELECT", "OPTION", "TEXTAREA", "INPUT", "BUTTON"]);
  const MAX_CHUNKS = 5000;
  let last = null; // {caret: {node, offset} | null, target}

  function caretAt(x, y) {
    let node = null;
    let offset = 0;
    if (document.caretPositionFromPoint) {
      const p = document.caretPositionFromPoint(x, y);
      if (p && p.offsetNode) { node = p.offsetNode; offset = p.offset; }
    }
    if (!node && document.caretRangeFromPoint) {
      const r = document.caretRangeFromPoint(x, y);
      if (r) { node = r.startContainer; offset = r.startOffset; }
    }
    if (!node) return null;
    if (node.nodeType !== Node.TEXT_NODE) { // an element: start at the child under the point
      node = node.childNodes[offset] || node;
      offset = 0;
    }
    return { node, offset };
  }

  document.addEventListener("contextmenu", (e) => {
    last = { caret: caretAt(e.clientX, e.clientY), target: e.target };
  }, true);

  const display = new WeakMap();
  const shown = new WeakMap();

  function isBlock(el) {
    let d = display.get(el);
    if (d === undefined) {
      d = getComputedStyle(el).display;
      display.set(el, d);
    }
    return !d.startsWith("inline") && d !== "contents";
  }

  function blockOf(node) {
    let el = node.parentElement;
    while (el && el !== document.body && !isBlock(el)) el = el.parentElement;
    return el || document.body;
  }

  function isShown(el) {
    let v = shown.get(el);
    if (v !== undefined) return v;
    v = true;
    for (let p = el; p && p !== document.documentElement; p = p.parentElement) {
      if (SKIP.has(p.tagName.toUpperCase()) || p.getAttribute("aria-hidden") === "true") {
        v = false;
        break;
      }
    }
    if (v) {
      v = el.checkVisibility
        ? el.checkVisibility({ visibilityProperty: true, opacityProperty: true })
        : !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
    }
    shown.set(el, v);
    return v;
  }

  // Paragraphs of visible text under root, starting at start ({node, offset}) when given.
  function blocksFrom(root, start) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node;
    let startText = null;
    let startOffset = 0;
    if (start && root.contains(start.node)) {
      walker.currentNode = start.node;
      if (start.node.nodeType === Node.TEXT_NODE) {
        node = start.node;
        startText = node;
        startOffset = start.offset;
        const t = node.data; // begin at the start of the clicked word
        while (startOffset > 0 && /\S/.test(t[startOffset - 1])) startOffset--;
      } else {
        node = walker.nextNode();
      }
    } else {
      node = walker.nextNode();
    }
    const chunks = [];
    let cur = "";
    let curBlock = null;
    const push = () => {
      const t = cur.replace(/\s+/g, " ").trim();
      if (t) chunks.push(t);
      cur = "";
    };
    for (; node && chunks.length < MAX_CHUNKS; node = walker.nextNode()) {
      const el = node.parentElement;
      if (!el || !isShown(el)) continue;
      let text = node.data;
      if (node === startText) text = text.slice(startOffset);
      if (!text.trim()) {
        cur += " ";
        continue;
      }
      const b = blockOf(node);
      if (b !== curBlock) {
        push();
        curBlock = b;
      }
      cur += text;
    }
    push();
    return chunks;
  }

  function textLength(el) {
    return (el.innerText || "").replace(/\s+/g, " ").length;
  }

  function mainRoot() {
    const body = document.body;
    const all = textLength(body) || 1;
    let best = null;
    for (const el of document.querySelectorAll("article, main, [role='main']")) {
      if (!isShown(el)) continue;
      const n = textLength(el);
      if (!best || n > best.n) best = { el, n };
    }
    return best && best.n >= all * 0.5 ? best.el : body;
  }

  function collect(mode) {
    const title = document.title || "";
    if (mode === "selection") {
      const t = String(getSelection() || "");
      return { mode, title, chunks: t.split(/\n+/).map((s) => s.trim()).filter(Boolean) };
    }
    if (mode === "here" && last && last.caret) {
      return { mode, title, chunks: blocksFrom(document.body, last.caret) };
    }
    if (mode === "here" && last && last.target && last.target.nodeType === Node.ELEMENT_NODE) {
      return { mode, title, chunks: blocksFrom(document.body, { node: last.target, offset: 0 }) };
    }
    // "page", or "here" without a known click point
    return { mode: "page", title, chunks: blocksFrom(mainRoot(), null) };
  }

  globalThis.__janusReader = { collect, caretAt }; // also used by the tests

  if (globalThis.chrome && chrome.runtime && chrome.runtime.onMessage) {
    chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
      if (!msg || msg.type !== "janus-reader-collect") return false;
      try {
        reply({ ok: true, ...collect(msg.mode) });
      } catch (e) {
        reply({ ok: false, error: String(e), chunks: [] });
      }
      return false;
    });
  }
})();
