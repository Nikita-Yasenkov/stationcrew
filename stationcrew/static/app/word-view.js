// The pages of a Word file. docx-preview draws them; it is loaded when the first one is opened.
import { t, el, icon, setText, setAttr } from "./util.js";
import { cover } from "./cover.js";
import { toast } from "./toast.js";

const AGAIN = 3000, STEP = 1.2, MIN = 0.2, MAX = 5, FITS = 1.25, EDGE = 16;
let loading = null;
const loadLib = () => loading ||= Promise.all([import("./lib/docx.js"), import("./word-read.js")]).then(([{ renderAsync }, { readWord, MARK }]) => ({ renderAsync, readWord, MARK })).catch((error) => { loading = null; throw error; });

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
.edits [data-n] { cursor: text; } .edits [data-n]:hover { outline: 1px dashed #0b57d0; outline-offset: 2px; } .edits [data-n].edited { outline: 2px solid #0b57d0; outline-offset: 2px; }
.final ins { color: inherit; text-decoration: none; } .final del { display: none; }
.docx-comment-ref { cursor: help !important; } .docx-comment-ref:focus ~ .docx-comment-popover { display: block; }
.docx-comment-popover { color: #1f1f1f; font: 13px/1.45 system-ui, sans-serif; text-indent: 0; text-align: left; border-radius: 6px; max-width: 80vw; }
`;
const OPTIONS = { useBase64URL: true, ignoreFonts: true, renderAltChunks: false, renderChanges: true, renderComments: true, ignoreLastRenderedPageBreak: false };

// show({url, key, v}) shows a file, and with another key its next version at the same place.
// read(n, v) gives the words of a paragraph of version v, save({n, text, was}) changes them, and undo() takes the last change back.
export function wordView({ label, extra, read, save, undo }) {
  const frame = el("iframe", { class: "word", title: label, sandbox: "allow-same-origin", srcdoc: FRAME });
  const button = (key, sign, by) => el("button", { type: "button", class: "ib", "aria-label": t(key), title: t(key), onclick: () => setScale(scale * by) }, sign);
  const less = button("pdf.smaller", "−", 1 / STEP), more = button("pdf.larger", "+", STEP);
  const fit = el("button", { type: "button", class: "ib scale", title: t("pdf.fit"), onclick: () => setScale(0) });
  const changed = el("button", { type: "button", class: "tb small", "aria-pressed": "true", hidden: true, onclick: () => { final = !final; drawFinal(); } }, t("word.changes"));
  const pencil = el("button", { type: "button", class: "tb small", "aria-pressed": "false", hidden: true, onclick: () => { if (open) close(); else edit(onTop()); } }, t("word.edit"));
  const tools = el("div", { class: "pdf-tools", role: "group", "aria-label": t("word.tools") }, el("div", { class: "row tight" }, less, fit, more), el("div", { class: "row tight" }, changed, pencil), el("span", { class: "grow" }), extra);
  const cape = cover(() => focus()), about = el("p", { class: "mute sheet-about", role: "status", hidden: true });
  const field = el("textarea", { class: "in", rows: 2, "aria-label": t("word.paragraph"), title: t("word.how") }), hint = el("p", { class: "mute" });
  // The buttons leave the keyboard in the field, because leaving it saves.
  const act = (name, text, run, look = "tb small", inner = text) => el("button", { type: "button", class: look, title: text, "aria-label": text, name, onmousedown: (e) => e.preventDefault(), onclick: run }, inner);
  const bar = el("div", { class: "word-bar", role: "group", "aria-label": t("word.edit"), hidden: true }, field, hint, el("div", { class: "row tight" },
    act("before", t("word.before"), () => step(-1), "ib", icon("chevron-up")), act("after", t("word.after"), () => step(1), "ib", icon("chevron-down")), el("span", { class: "grow" }),
    act("cancel", t("app.cancel"), () => close()), act("save", t("file.save"), done, "tb small pri")));
  const node = el("div", { class: "doc-view" }, tools, cape.line, about, bar, el("div", { class: "stage" }, frame, cape.over));
  // wanted is the file to show, shown the one on the screen. zoomed is 0 while the page fits the width.
  let width = 0, wanted = null, shown = "", busy = false, broken = "", failedAt = 0, ended = false, parts = null, place = null, zoomed = 0, scale = 1, final = false, inside = null, version = 0, open = null, job = null;   // open is the paragraph being changed: {n, was}

  /* ---------- opening ---------- */
  async function load() {
    if (ended || busy || !wanted || wanted.key === shown || wanted.key === broken || Date.now() - failedAt < AGAIN) return;
    const file = wanted;
    busy = true;
    if (!parts) cape.message(t("web.loading"));
    try {
      const { renderAsync, readWord, MARK } = await loadLib(), res = await fetch(file.url);
      if (!res.ok) throw new Error(res.status === 413 ? "large" : "fetch");
      const got = await readWord(await res.arrayBuffer()), styles = el("div"), body = el("div");
      if (ended) return;
      try { await renderAsync(got.data, body, styles, OPTIONS); } catch (error) { console.error(error); throw new Error("broken"); } finally { CSS.highlights?.delete("docx-comments"); }
      if (ended) return;
      if (!got.missing.has("boxes") && hides(body, got.texts)) got.missing.add("text");
      tame(body);
      number(body, MARK);
      keep();
      parts = [styles, el("style", {}, LOOK), body];
      shown = file.key;
      version = file.v;
      pencil.hidden = !file.edit;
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

  // The marks become numbers on the paragraphs. One with a page break is drawn in two pieces.
  function number(body, mark) {
    for (const spot of body.querySelectorAll(`span[id^="${mark}"]`)) { const line = spot.closest("p"); if (line) line.dataset.n = spot.id.slice(mark.length); spot.remove(); }
    let last = "";
    for (const page of body.getElementsByTagName("article")) {
      const lines = [...page.querySelectorAll("p[data-n]")], first = page.querySelector("p");
      if (last && first?.parentElement === page && !first.dataset.n) first.dataset.n = last;
      last = lines.at(-1)?.dataset.n || last;
    }
  }

  /* ---------- changing a paragraph ---------- */
  const numbered = () => list().filter((line) => line.dataset.n);
  const onTop = () => +(numbered().find((line) => line.getBoundingClientRect().bottom > 0) || numbered()[0])?.dataset.n;
  function drawOpen() {
    bar.hidden = !open;
    setAttr(pencil, "aria-pressed", !!open);
    parts?.[2].classList.toggle("edits", !!open);
    for (const line of parts?.[2].querySelectorAll(".edited") || []) line.classList.remove("edited");
    if (open) for (const line of parts?.[2].querySelectorAll(`[data-n="${open.n}"]`) || []) line.classList.add("edited");
  }
  async function edit(n) {
    if (pencil.hidden || !await commit()) return;
    if (!(n >= 0)) { toast(t("word.only")); return; }
    let got;
    try { got = await read(n, version); } catch (problem) { toast(problem instanceof TypeError ? t("sheet.failed") : problem.message); return; }
    if (ended) return;
    open = { n, was: got.text };
    field.value = got.text;
    setText(hint, [got.things && t("word.things"), got.tracked && t("word.tracked")].filter(Boolean).join(" "));
    hint.hidden = !hint.textContent;
    drawOpen();
    // Into sight, without moving more than needed.
    const line = parts[2].querySelector(".edited"), view = inside.documentElement, box = line?.getBoundingClientRect();
    if (box && (box.bottom < 0 || box.top > view.clientHeight - 24)) view.scrollTop += box.top - view.clientHeight / 3;
    field.focus();
  }
  // Resolves to true when nothing is left to save. What can't be saved stays in the field.
  const commit = () => job ||= saveOpen().finally(() => { job = null; });
  async function saveOpen() {
    if (!open || field.value === open.was) return true;
    const { n, was } = open, text = field.value;
    field.readOnly = true;
    bar.classList.add("saving");
    let error = "";
    try { version = await save({ n, text, was }); open = { n, was: text }; } catch (problem) { error = problem instanceof TypeError ? t("file.notSaved") : problem.message; }
    field.readOnly = false;
    bar.classList.remove("saving");
    if (error && !ended) { toast(error); field.focus(); }
    return !error;
  }
  function close() { open = null; drawOpen(); focus(); }
  async function done() { if (await commit()) close(); }
  async function step(by) {
    const all = [...new Set(numbered().map((line) => +line.dataset.n))], next = all[all.indexOf(open.n) + by];
    if (next !== undefined) await edit(next);
  }
  field.addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); done(); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
  });
  // Going on to something else in stationcrew saves. Another window doesn't.
  bar.addEventListener("focusout", (e) => { if (open && !bar.contains(e.relatedTarget) && document.hasFocus() && !ended && node.isConnected) commit(); });

  /* ---------- the frame ---------- */
  // It loads again whenever it is moved to another pane, and is empty then.
  frame.addEventListener("load", () => {
    inside = frame.contentDocument;
    if (!inside) return;
    inside.documentElement.lang = document.documentElement.lang;
    inside.addEventListener("keydown", pass);
    inside.addEventListener("pointerdown", () => frame.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true })));
    inside.addEventListener("click", (e) => { if (open && inside.getSelection().isCollapsed) pick(e); else follow(e); });
    inside.addEventListener("dblclick", (e) => { if (!open) pick(e); });
    inside.addEventListener("scroll", keep, { passive: true });
    put();
  });
  function pick(e) {
    const line = e.target.closest?.("p");
    if (line && !pencil.hidden && +line.dataset.n !== open?.n) edit(line.dataset.n ? +line.dataset.n : -1); else if (line) field.focus();
  }
  function follow(e) {
    const link = e.target.closest?.("[data-link]");
    if (!link) return;
    e.preventDefault();
    window.open(link.dataset.link, "_blank", "noopener,noreferrer");
  }
  // The workspace's own keys go on working while the pages have the keyboard.
  function pass(e) {
    if (e.key === "Enter" && e.target.closest?.("[data-link]")) { follow(e); return; }
    const { key, code, ctrlKey, metaKey, shiftKey, altKey } = e;
    if (!pencil.hidden && (ctrlKey || metaKey) && !shiftKey && !altKey && key.toLowerCase() === "z") { e.preventDefault(); undo(); return; }
    if (!frame.dispatchEvent(new KeyboardEvent("keydown", { key, code, ctrlKey, metaKey, shiftKey, altKey, bubbles: true, cancelable: true }))) e.preventDefault();
  }
  function put() {
    if (!inside?.body || !parts) return;
    inside.body.replaceChildren(...parts);
    drawFinal();
    drawOpen();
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
    const page = Math.max(1, ...[...parts[2].getElementsByTagName("section")].slice(0, 20).map((one) => parseFloat(one.style.width) * (/pt$/.test(one.style.width) ? 4 / 3 : 1) || 0));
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
    dirty: () => !!open && field.value !== open.was,
    show(file) { wanted = file; load(); },
    scrollBack: go,
    end() { ended = true; parts = null; },
  };
}
