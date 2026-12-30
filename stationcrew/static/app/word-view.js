// The pages of a Word file. docx-preview draws them; it is loaded when the first one is opened.
import { t, el, setText, setAttr } from "./util.js";
import { cover } from "./cover.js";

const AGAIN = 3000, STEP = 1.2, MIN = 0.2, MAX = 5, FITS = 1.25, EDGE = 16;
let loading = null;
const loadLib = () => loading ||= Promise.all([import("./lib/docx.js"), import("./word-read.js")]).then(([{ renderAsync }, { readWord }]) => ({ renderAsync, readWord })).catch((error) => { loading = null; throw error; });

// The pages live in a frame where no script runs and nothing is loaded, whatever the file brings along.
const FRAME = `<!DOCTYPE html><html><head><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'"><style>
html { color-scheme: light; background: #e8e8e6; } body { margin: 0; } a[data-link] { cursor: pointer; }
</style></head><body></body></html>`;
// Comes after the library's own rules.
const LOOK = `
.docx-wrapper { background: none !important; padding: ${EDGE}px ${EDGE}px 0 !important; width: max-content; min-width: 100%; box-sizing: border-box; }
.docx-wrapper > section.docx { box-shadow: 0 0 0 1px #0002, 0 1px 4px #0003 !important; margin-bottom: ${EDGE}px !important; }
.docx a[href], .docx a[data-link] { color: #0b57d0; text-decoration: underline; }
.docx ins { color: #1a7f37; text-decoration: underline; } .docx del { color: #b42318; text-decoration: line-through; }
.final ins { color: inherit; text-decoration: none; } .final del { display: none; }
.docx-comment-ref { cursor: help !important; } .docx-comment-ref:focus ~ .docx-comment-popover { display: block; }
.docx-comment-popover { color: #1f1f1f; font: 13px/1.45 system-ui, sans-serif; text-indent: 0; text-align: left; border-radius: 6px; max-width: 80vw; }
`;
const OPTIONS = { useBase64URL: true, ignoreFonts: true, renderAltChunks: false, renderChanges: true, renderComments: true, ignoreLastRenderedPageBreak: false };

// show({url, key}) shows a file, and with another key its next version at the same place.
export function wordView({ label, extra }) {
  const frame = el("iframe", { class: "word", title: label, sandbox: "allow-same-origin", srcdoc: FRAME });
  const button = (key, sign, by) => el("button", { type: "button", class: "ib", "aria-label": t(key), title: t(key), onclick: () => setScale(scale * by) }, sign);
  const less = button("pdf.smaller", "−", 1 / STEP), more = button("pdf.larger", "+", STEP);
  const fit = el("button", { type: "button", class: "ib scale", title: t("pdf.fit"), onclick: () => setScale(0) });
  const changed = el("button", { type: "button", class: "tb small", "aria-pressed": "true", hidden: true, onclick: () => { final = !final; drawFinal(); } }, t("word.changes"));
  const tools = el("div", { class: "pdf-tools", role: "group", "aria-label": t("word.tools") }, el("div", { class: "row tight" }, less, fit, more), el("div", { class: "row tight" }, changed), el("span", { class: "grow" }), extra);
  const cape = cover(() => focus()), about = el("p", { class: "mute sheet-about", role: "status", hidden: true });
  const node = el("div", { class: "doc-view" }, tools, cape.line, about, el("div", { class: "stage" }, frame, cape.over));
  // wanted is the file to show, shown the one on the screen. zoomed is 0 while the page fits the width.
  let width = 0, wanted = null, shown = "", busy = false, broken = "", failedAt = 0, ended = false, parts = null, place = null, zoomed = 0, scale = 1, final = false, inside = null;

  /* ---------- opening ---------- */
  async function load() {
    if (ended || busy || !wanted || wanted.key === shown || wanted.key === broken || Date.now() - failedAt < AGAIN) return;
    const file = wanted;
    busy = true;
    if (!parts) cape.message(t("web.loading"));
    try {
      const { renderAsync, readWord } = await loadLib(), res = await fetch(file.url);
      if (!res.ok) throw new Error(res.status === 413 ? "large" : "fetch");
      const got = await readWord(await res.arrayBuffer()), styles = el("div"), body = el("div");
      if (ended) return;
      try { await renderAsync(got.data, body, styles, OPTIONS); } catch (error) { console.error(error); throw new Error("broken"); } finally { CSS.highlights?.delete("docx-comments"); }
      if (ended) return;
      if (!got.missing.has("boxes") && hides(body, got.texts)) got.missing.add("text");
      tame(body);
      keep();
      parts = [styles, el("style", {}, LOOK), body];
      shown = file.key;
      failedAt = 0;
      changed.hidden = !got.changes;
      const lines = got.missing.size ? t("sheet.missing", { what: [...got.missing].map((name) => t(name === "charts" ? "sheet.charts" : `word.${name}`)).join(", ") }) : "";
      about.hidden = !lines;
      setText(about, lines);
      cape.warn("");
      cape.hide();
      put();
    } catch (error) {
      if (ended) return;
      const why = ["password", "large", "broken"].includes(error.message) ? error.message : "";
      if (why) broken = file.key; else failedAt = Date.now();
      if (parts) cape.warn(t("pdf.old")); else cape.message(t(why === "broken" ? "word.broken" : why ? `sheet.${why}` : "sheet.failed"));
    } finally { busy = false; }
    if (wanted.key !== file.key) load();
  }
  // Every piece of text in the file has to be somewhere on the pages.
  function hides(body, texts) {
    const drawn = new Set(), walk = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) drawn.add(walk.currentNode.data);
    return texts.some((text) => !drawn.has(text));
  }
  // A link keeps its address to itself until it is clicked. Otherwise the frame could end up on another website.
  function tame(body) {
    for (const link of body.querySelectorAll("a")) {
      const to = link.getAttribute("href") || "";
      if (to.startsWith("#")) continue;
      link.removeAttribute("href");
      link.removeAttribute("target");
      let good = false;
      try { good = ["http:", "https:", "mailto:"].includes(new URL(to).protocol); } catch { /* not a whole address */ }
      if (good) { link.dataset.link = link.title = to; link.tabIndex = 0; link.setAttribute("role", "link"); }
    }
    for (const mark of body.querySelectorAll(".docx-comment-ref")) { mark.tabIndex = 0; mark.setAttribute("role", "note"); mark.setAttribute("aria-label", t("word.comment")); }
  }

  /* ---------- the frame ---------- */
  // It loads again whenever it is moved to another pane, and is empty then.
  frame.addEventListener("load", () => {
    inside = frame.contentDocument;
    if (!inside) return;
    inside.documentElement.lang = document.documentElement.lang;
    inside.addEventListener("keydown", pass);
    inside.addEventListener("pointerdown", () => frame.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })));
    inside.addEventListener("click", follow);
    inside.addEventListener("scroll", keep, { passive: true });
    put();
  });
  function follow(e) {
    const link = e.target.closest?.("[data-link]");
    if (!link) return;
    e.preventDefault();
    open(link.dataset.link, "_blank", "noopener,noreferrer");
  }
  // The workspace's own keys go on working while the pages have the keyboard.
  function pass(e) {
    if (e.key === "Enter" && e.target.closest?.("[data-link]")) { follow(e); return; }
    const { key, code, ctrlKey, metaKey, shiftKey, altKey } = e;
    if (!frame.dispatchEvent(new KeyboardEvent("keydown", { key, code, ctrlKey, metaKey, shiftKey, altKey, bubbles: true, cancelable: true }))) e.preventDefault();
  }
  function put() {
    if (!inside?.body || !parts) return;
    inside.body.replaceChildren(...parts);
    drawFinal();
    drawScale();
    go();
  }
  function drawFinal() {
    parts?.[2].classList.toggle("final", final);
    setAttr(changed, "aria-pressed", !final);
  }

  /* ---------- zoom ---------- */
  const visible = () => frame.clientWidth > 0;
  function setScale(next) { keep(); zoomed = next && Math.max(MIN, Math.min(MAX, next)); drawScale(); go(); focus(); }
  function drawScale() {
    if (!visible() || !parts || !inside?.body) return;
    const page = Math.max(1, ...[...parts[2].querySelectorAll("section.docx")].slice(0, 20).map((one) => parseFloat(one.style.width) * (/pt$/.test(one.style.width) ? 4 / 3 : 1) || 0));
    scale = zoomed || (page > 1 ? Math.min(FITS, (inside.documentElement.clientWidth - 2) / (page + 2 * EDGE)) : 1);
    parts[2].style.zoom = scale;
    setText(fit, `${Math.round(scale * 100)}%`);
    setAttr(fit, "aria-label", `${fit.textContent}, ${t("pdf.fit")}`);
  }
  new ResizeObserver(() => { if (ended || frame.clientWidth === width) return; width = frame.clientWidth; drawScale(); go(); }).observe(frame);

  /* ---------- the place: the paragraph on top, and how far down in it ---------- */
  let lines = null, linesOf = null;
  const list = () => { if (linesOf !== parts) { linesOf = parts; lines = [...parts[2].querySelectorAll("article p")]; } return lines; };
  function keep() {
    // Hidden, the pages lose their place. Until it is restored, the old one counts.
    if (!visible() || frame.clientWidth !== width || !parts || !inside?.body?.contains(parts[2])) return;
    const all = list(), view = inside.documentElement;
    if (!all.length || view.scrollTop < 1) { place = null; return; }
    let low = 0, high = all.length - 1;
    while (low < high) { const mid = (low + high) >> 1; if (all[mid].getBoundingClientRect().bottom > 0) high = mid; else low = mid + 1; }
    const box = all[low].getBoundingClientRect();
    place = { n: low, text: all[low].textContent, down: -box.top / scale, left: view.scrollLeft };
  }
  function go() {
    if (!place || !visible() || !parts) return;
    // The nearest paragraph with the same words, because an agent may have added some above it.
    const all = list(), { n, text } = place;
    let at = Math.min(n, all.length - 1);
    if (text.trim()) for (let away = 0; away < all.length; away++) {
      if (all[n - away]?.textContent === text) { at = n - away; break; }
      if (all[n + away]?.textContent === text) { at = n + away; break; }
    }
    if (at < 0) return;
    const view = inside.documentElement, saved = place;
    view.scrollTop += all[at].getBoundingClientRect().top + saved.down * scale;
    view.scrollLeft = saved.left;
  }
  const focus = () => { if (cape.over.hidden) frame.focus(); };

  return {
    node, focus,
    show(file) { wanted = file; load(); },
    scrollBack: go,
    end() { ended = true; parts = null; },
  };
}
