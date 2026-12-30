// The pages of a PDF: scrolling, zoom, search and copying. PDF.js draws them; it is loaded when the first PDF is opened.
import { t, el, icon, iconButton, keys, setText, setAttr } from "./util.js";
import { cover } from "./cover.js";
import { toast } from "./toast.js";

const LIB = new URL("./lib/pdfjs/", import.meta.url).href;
const WHOLE = 20 * 1048576;   // Up to this size the whole file is read at once, so its pages stay readable when it changes.
const PART = 1048576, AGAIN = 3000, STEP = 1.2, MIN = 0.1, MAX = 8;
let loading = null;
const loadLib = () => loading ||= (async () => {
  const css = el("link", { rel: "stylesheet", href: `${LIB}pdf_viewer.css` });
  const styled = new Promise((done, fail) => { css.onload = done; css.onerror = () => fail(new Error("pdf_viewer.css")); });
  document.head.append(css);
  try {
    const pdf = await import("./lib/pdfjs/pdf.min.mjs"), viewer = await import("./lib/pdfjs/pdf_viewer.mjs");   // the second needs the first
    await styled;
    pdf.GlobalWorkerOptions.workerSrc = `${LIB}pdf.worker.min.mjs`;
    return { pdf, viewer };
  } catch (error) { css.remove(); loading = null; throw error; }
})();

// show({url, key, v, size, signed}) shows a file, and with another key its next version at the same place.
// save(make, v) writes the filled in form over version v; make gives the new file.
export function pdfView({ label, extra, save }) {
  const pages = el("div", { class: "pdfViewer" }), box = el("div", { class: "pages", tabindex: 0, role: "region", "aria-label": label }, pages);
  const page = el("input", { class: "in num", type: "text", inputmode: "numeric", "aria-label": t("pdf.page"), title: t("pdf.page"), autocomplete: "off" }), count = el("span", { class: "mute" });
  const less = el("button", { type: "button", class: "ib", "aria-label": t("pdf.smaller"), title: t("pdf.smaller"), onclick: () => zoom(1 / STEP) }, "−");
  const more = el("button", { type: "button", class: "ib", "aria-label": t("pdf.larger"), title: t("pdf.larger"), onclick: () => zoom(STEP) }, "+");
  const fit = el("button", { type: "button", class: "ib scale", title: t("pdf.fit"), onclick: () => setScale("page-width") });
  const find = el("input", { class: "in", type: "search", "aria-label": t("pdf.find"), placeholder: t("pdf.find"), autocomplete: "off", spellcheck: "false" });
  const found = el("span", { class: "mute", role: "status" }), before = iconButton("chevron-up", t("pdf.before"), () => search(true)), after = iconButton("chevron-down", t("pdf.after"), () => search(false));
  const tools = el("div", { class: "pdf-tools", role: "group", "aria-label": t("pdf.tools") },
    el("div", { class: "row tight" }, page, count), el("div", { class: "row tight" }, less, fit, more), el("div", { class: "row tight pdf-find" }, find, found, before, after), extra);
  const cape = cover(() => box.focus()), about = el("p", { class: "mute sheet-about", hidden: true });
  const says = el("span", { class: "grow", role: "status" }), saveButton = el("button", { type: "button", class: "tb small pri", title: `${t("file.save")} (${keys("S")})`, onclick: () => commit() }, t("file.save"));
  const filled = el("div", { class: "note", hidden: true }, icon("pencil"), says, el("div", { class: "row tight" }, el("button", { type: "button", class: "tb small", onclick: discard }, t("pdf.discard")), saveButton));
  const node = el("div", { class: "doc-view pdf" }, tools, filled, cape.line, about, el("div", { class: "stage" }, box, cape.over));
  const controls = [page, less, more, fit, find, before, after];
  // wanted is the file to show, shown the one on the screen, task the one being opened.
  let lib = null, viewer = null, links = null, bus = null, finder = null, shown = null, task = null, wanted = null, failedAt = 0, password = "", broken = "", place = null, sought = "", ended = false, dirty = false, job = null;   // dirty: fields were filled in, and are not saved
  const stop = new AbortController();

  function askPassword(answer, wrong) {
    const field = el("input", { class: "in", type: "password", "aria-label": t("pdf.password"), autocomplete: "off", required: true });
    cape.show(`password ${wrong} ${Date.now()}`, el("form", { class: "f", onsubmit: (e) => { e.preventDefault(); if (!field.value) return; password = field.value; cape.message(t("web.loading")); answer(password); } },
      el("p", { role: "status" }, t(wrong ? "pdf.wrong" : "pdf.locked")), field, el("div", { class: "row" }, el("button", { type: "submit", class: "tb pri" }, t("pdf.open")))));
  }

  /* ---------- opening ---------- */
  const visible = () => box.clientWidth > 0;
  async function load() {
    if (ended || task || !wanted || wanted.key === shown?.key || !visible() || dirty || Date.now() - failedAt < AGAIN) return;
    const file = wanted, mine = task = { key: file.key };
    if (!shown) cape.message(t("web.loading"));
    try {
      lib ||= await loadLib();
      if (ended) return;
      viewer || build();
      const { pdf } = lib, big = file.size > WHOLE;
      let tried = false;
      mine.loading = pdf.getDocument({
        url: file.url, password: password || undefined, cMapUrl: `${LIB}cmaps/`, cMapPacked: true, standardFontDataUrl: `${LIB}standard_fonts/`, wasmUrl: `${LIB}wasm/`, iccUrl: `${LIB}iccs/`,
        disableRange: !big, disableStream: big, disableAutoFetch: big, rangeChunkSize: PART,
      });
      mine.loading.onPassword = (answer, reason) => {
        askPassword(answer, reason === pdf.PasswordResponses.INCORRECT_PASSWORD && tried);
        tried = true;
      };
      const doc = await mine.loading.promise;
      if (ended || task !== mine) return;
      if (dirty) { mine.loading.destroy(); return; }   // something was filled in meanwhile
      put(doc, mine, file);
      failedAt = 0;
    } catch (error) {
      mine.loading?.destroy();
      if (ended || task !== mine) return;
      // A damaged file is read again when it changes, everything else after a moment.
      const damaged = ["InvalidPDFException", "FormatError"].includes(error?.name);
      if (damaged) broken = file.key; else { failedAt = Date.now(); console.error(error); }
      pages.inert = false;
      if (shown) { cape.hide(); cape.warn(t("pdf.old")); } else cape.message(t(damaged ? "pdf.broken" : lib ? "pdf.failed" : "pdf.noViewer"));
    } finally { if (task === mine) task = null; }
    next();
  }
  const next = () => { drawFilled(); if (wanted && wanted.key !== broken) load(); };
  function build() {
    const { AnnotationMode } = lib.pdf, { EventBus, PDFLinkService, PDFFindController, PDFViewer, LinkTarget } = lib.viewer;
    bus = new EventBus();
    links = new PDFLinkService({ eventBus: bus, externalLinkTarget: LinkTarget.BLANK, externalLinkRel: "noopener noreferrer nofollow" });
    finder = new PDFFindController({ eventBus: bus, linkService: links });
    // Without a scripting manager, scripts in a PDF have nothing to run in.
    viewer = new PDFViewer({ container: box, viewer: pages, eventBus: bus, linkService: links, findController: finder, annotationMode: AnnotationMode.ENABLE_FORMS, imageResourcesPath: `${LIB}images/`, maxCanvasPixels: 2 ** 25, maxCanvasDim: 32767, abortSignal: stop.signal });
    links.setViewer(viewer);
    bus.on("pagesinit", () => {
      const back = place;
      viewer.currentScaleValue = back?.scale || "auto";
      if (back) go(back);
      setText(count, t("pdf.of", { n: viewer.pagesCount }));
      drawPage();
    });
    bus.on("pagechanging", drawPage);
    bus.on("annotationlayerrendered", ({ source }) => { if (shown?.signed) for (const field of source.div.querySelectorAll(".annotationLayer :is(input, select, textarea)")) field.disabled = true; });
    bus.on("scalechanging", () => {
      setText(fit, `${Math.round(viewer.currentScale * 100)}%`);
      setAttr(fit, "aria-label", `${fit.textContent}, ${t("pdf.fit")}`);
      keep();
    });
    bus.on("updatefindmatchescount", ({ matchesCount }) => drawFound(matchesCount));
    bus.on("updatefindcontrolstate", ({ state, matchesCount }) => drawFound(matchesCount, state));
  }
  function put(doc, { key, loading: from }, { v, signed }) {
    const last = shown;
    keep();
    shown = { key, loading: from, doc, v, signed };
    explain(shown);
    pages.inert = false;
    sought = "";
    setText(found, "");
    viewer.setDocument(doc);
    links.setDocument(doc);
    last?.loading.destroy();
    cape.warn("");
    cape.hide();
    for (const control of controls) control.disabled = false;
  }

  /* ---------- filling in a form ---------- */
  async function explain(one) {
    const fields = await one.doc.getFieldObjects().catch(() => null), scripts = fields && await one.doc.hasJSActions().catch(() => false);
    if (one !== shown || ended) return;
    const text = fields && one.signed ? t("pdf.signed") : scripts ? t("pdf.scripts") : "";
    about.hidden = !text;
    setText(about, text);
  }
  function drawFilled() {
    const late = dirty && !job && wanted && wanted.key !== shown.key;
    filled.hidden = !dirty;
    saveButton.hidden = late;
    if (dirty) setText(says, t(late ? "pdf.late" : "pdf.filled"));
  }
  const typed = (e) => { if (e.target.closest?.(".annotationLayer") && e.target.matches("input, select, textarea") && !dirty && !job) { dirty = true; drawFilled(); } };
  for (const kind of ["input", "change", "resetform"]) pages.addEventListener(kind, typed, true);
  const commit = () => job ||= Promise.resolve().then(saveForm).finally(() => { job = null; if (!ended) next(); });
  async function saveForm() {
    if (!dirty || (wanted.key !== shown.key)) return;
    const { doc, v } = shown, inside = pages.contains(document.activeElement);
    document.activeElement?.closest(".annotationLayer") && document.activeElement.blur();   // the last field hands over its value when it is left
    pages.inert = true;
    // Until the new version is shown, nothing can be filled in: it would be lost.
    try { const now = await save(() => doc.saveDocument(), v); dirty = false; pages.inert = now !== v; } catch (problem) { pages.inert = false; toast(problem instanceof TypeError ? t("file.notSaved") : problem.message); }
    if (inside && !ended) box.focus();
  }
  function discard() { if (job) return; box.focus(); dirty = false; shown.key = ""; next(); }   // leaving the field counts as a change, so that comes first
  // Going on to something else in stationcrew saves, as in tables. Another window doesn't.
  node.addEventListener("focusout", (e) => { if (dirty && !job && !node.contains(e.relatedTarget) && document.hasFocus() && !ended && node.isConnected) commit(); });

  /* ---------- the place: which page is on top, and how far down in it ---------- */
  function keep() {
    if (!shown || !visible() || !viewer.pagesCount) return;
    const n = viewer.currentPageNumber;
    let at = n;
    while (at > 1 && viewer.getPageView(at - 1).div.offsetTop > box.scrollTop) at -= 1;
    const { div } = viewer.getPageView(at - 1);
    place = { page: at, down: (box.scrollTop - div.offsetTop) / div.offsetHeight, left: box.scrollLeft, scale: viewer.currentScaleValue };
  }
  function go({ page: n, down, left }) {
    const { div } = viewer.getPageView(Math.min(n, viewer.pagesCount) - 1);
    box.scrollTop = div.offsetTop + (n > viewer.pagesCount ? 0 : down * div.offsetHeight);
    box.scrollLeft = left;
  }
  box.addEventListener("scroll", keep, { passive: true });
  let width = 0;
  new ResizeObserver(() => {
    const now = box.clientWidth;
    if (ended || !now) { width = 0; return; }
    if (shown && now !== width) {
      const back = place;   // moving to another pane has set the scrolling to 0
      if (isNaN(viewer.currentScaleValue)) viewer.currentScaleValue = viewer.currentScaleValue;
      if (back) { go(back); keep(); }
      viewer.update();
    }
    width = now;
    next();
  }).observe(box);

  /* ---------- the buttons ---------- */
  function setScale(value) { if (shown) viewer.currentScaleValue = String(value); }
  const zoom = (by) => setScale(Math.min(MAX, Math.max(MIN, Math.round(viewer.currentScale * by * 100) / 100)));
  function drawPage() { if (document.activeElement !== page) page.value = viewer.currentPageNumber; }
  function toPage() {
    const n = Number(page.value);
    if (shown && Number.isInteger(n) && n >= 1) viewer.currentPageNumber = Math.min(n, viewer.pagesCount);
    if (shown) page.value = viewer.currentPageNumber;
  }
  page.addEventListener("focus", () => page.select());
  page.addEventListener("change", toPage);
  page.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); toPage(); page.select(); } });

  function search(back, typed) {
    const query = find.value;
    if (!shown || (!query && !sought)) return;
    const type = typed || query !== sought ? "" : "again";
    sought = query;
    if (!query) setText(found, "");
    bus.dispatch("find", { source: node, type, query, caseSensitive: false, entireWord: false, highlightAll: true, findPrevious: back, matchDiacritics: false });
  }
  function drawFound({ current = 0, total = 0 } = {}, state) {
    if (!sought) { setText(found, ""); return; }
    if (total) setText(found, t("pdf.found", { n: current, total }));
    else if (state === lib.viewer.FindState.NOT_FOUND) setText(found, t(finder._pageContents.some((text) => text?.trim()) ? "pdf.none" : "pdf.noText"));
  }
  find.addEventListener("input", () => search(false, true));
  find.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); search(e.shiftKey); }
    if (e.key === "Escape" && find.value) { e.preventDefault(); e.stopPropagation(); find.value = ""; search(false, true); }
  });
  node.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "f" && shown) { e.preventDefault(); find.focus(); find.select(); }
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "s" && dirty) { e.preventDefault(); commit(); }
  });
  const focus = () => (cape.over.querySelector("input") || box).focus();

  for (const control of controls) control.disabled = true;
  return {
    node, focus,
    show(file) { wanted = file; next(); },
    // The browser forgets the scrolling of what is moved to another pane.
    scrollBack() { if (shown && place && visible()) go(place); },
    async end() {
      ended = true;
      await job;   // a form that is being saved still needs its file
      stop.abort();
      viewer?.setDocument(null);
      links?.setDocument(null);
      task?.loading?.destroy();
      shown?.loading.destroy();
    },
  };
}
