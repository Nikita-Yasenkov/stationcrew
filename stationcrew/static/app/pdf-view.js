// The pages of a PDF: scrolling, zoom, search and copying. PDF.js draws them; it is loaded when the first PDF is opened.
import { t, el, icon, iconButton, setText, setAttr } from "./util.js";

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

// show({url, key, size}) shows a file, and with another key its next version at the same place.
export function pdfView({ label, extra }) {
  const pages = el("div", { class: "pdfViewer" }), box = el("div", { class: "pages", tabindex: 0, role: "region", "aria-label": label }, pages);
  const page = el("input", { class: "in num", type: "text", inputmode: "numeric", "aria-label": t("pdf.page"), title: t("pdf.page"), autocomplete: "off" }), count = el("span", { class: "mute" });
  const less = el("button", { type: "button", class: "ib", "aria-label": t("pdf.smaller"), title: t("pdf.smaller"), onclick: () => zoom(1 / STEP) }, "−");
  const more = el("button", { type: "button", class: "ib", "aria-label": t("pdf.larger"), title: t("pdf.larger"), onclick: () => zoom(STEP) }, "+");
  const fit = el("button", { type: "button", class: "ib scale", title: t("pdf.fit"), onclick: () => setScale("page-width") });
  const find = el("input", { class: "in", type: "search", "aria-label": t("pdf.find"), placeholder: t("pdf.find"), autocomplete: "off", spellcheck: "false" });
  const found = el("span", { class: "mute", role: "status" }), before = iconButton("chevron-up", t("pdf.before"), () => search(true)), after = iconButton("chevron-down", t("pdf.after"), () => search(false));
  const tools = el("div", { class: "pdf-tools", role: "group", "aria-label": t("pdf.tools") },
    el("div", { class: "row tight" }, page, count), el("div", { class: "row tight" }, less, fit, more), el("div", { class: "row tight pdf-find" }, find, found, before, after), extra);
  const old = el("div", { class: "note", role: "status" }, icon("triangle-alert"), el("span", { class: "grow" }));
  const over = el("div", { class: "pdf-over" });
  const node = el("div", { class: "pdf" }, tools, old, el("div", { class: "stage" }, box, over));
  const controls = [page, less, more, fit, find, before, after];
  // wanted is the file to show, shown the one on the screen, task the one being opened.
  let lib = null, viewer = null, links = null, bus = null, finder = null, shown = null, task = null, wanted = null, failedAt = 0, password = "", covered = "", broken = "", place = null, sought = "", ended = false;
  const stop = new AbortController();

  /* ---------- what is over the pages: a message, or the question for the password ---------- */
  function cover(key, ...content) {
    if (covered === key) return;
    const inside = over.contains(document.activeElement);
    covered = key;
    over.hidden = !key;
    over.replaceChildren(...content);
    if (key.startsWith("password") && inside) over.querySelector("input").focus();
    else if (inside && !key) focus();
  }
  const message = (text) => cover(text, el("p", { class: "mute pad", role: "status" }, text));
  function warn(text) { old.hidden = !text; setText(old.lastElementChild, text); }
  function askPassword(answer, wrong) {
    const field = el("input", { class: "in", type: "password", "aria-label": t("pdf.password"), autocomplete: "off", required: true });
    cover(`password ${wrong} ${Date.now()}`, el("form", { class: "f", onsubmit: (e) => { e.preventDefault(); if (!field.value) return; password = field.value; message(t("web.loading")); answer(password); } },
      el("p", { role: "status" }, t(wrong ? "pdf.wrong" : "pdf.locked")), field, el("div", { class: "row" }, el("button", { type: "submit", class: "tb pri" }, t("pdf.open")))));
  }

  /* ---------- opening ---------- */
  const visible = () => box.clientWidth > 0;
  async function load() {
    if (ended || task || !wanted || wanted.key === shown?.key || !visible() || Date.now() - failedAt < AGAIN) return;
    const file = wanted, mine = task = { key: file.key };
    if (!shown) message(t("web.loading"));
    try {
      lib ||= await loadLib();
      if (ended) return;
      viewer || build();
      const { pdf } = lib, big = file.size > WHOLE;
      let tried = false;
      mine.loading = pdf.getDocument({
        url: file.url, password: password || undefined, cMapUrl: `${LIB}cmaps/`, cMapPacked: true, standardFontDataUrl: `${LIB}standard_fonts/`, wasmUrl: `${LIB}wasm/`, iccUrl: `${LIB}iccs/`,
        disableRange: !big, disableStream: big, disableAutoFetch: big, rangeChunkSize: PART, isOffscreenCanvasSupported: true,
      });
      mine.loading.onPassword = (answer, reason) => {
        askPassword(answer, reason === pdf.PasswordResponses.INCORRECT_PASSWORD && tried);
        tried = true;
      };
      const doc = await mine.loading.promise;
      if (ended || task !== mine) return;
      put(doc, mine);
      failedAt = 0;
    } catch (error) {
      mine.loading?.destroy();
      if (ended || task !== mine) return;
      // A damaged file is read again when it changes, everything else after a moment.
      const damaged = ["InvalidPDFException", "FormatError"].includes(error?.name);
      if (damaged) broken = file.key; else { failedAt = Date.now(); console.error(error); }
      if (shown) { cover(""); warn(t("pdf.old")); } else message(t(damaged ? "pdf.broken" : lib ? "pdf.failed" : "pdf.noViewer"));
    } finally { if (task === mine) task = null; }
    next();
  }
  const next = () => { if (wanted && wanted.key !== broken) load(); };
  function build() {
    const { AnnotationMode } = lib.pdf, { EventBus, PDFLinkService, PDFFindController, PDFViewer, LinkTarget } = lib.viewer;
    bus = new EventBus();
    links = new PDFLinkService({ eventBus: bus, externalLinkTarget: LinkTarget.BLANK, externalLinkRel: "noopener noreferrer nofollow" });
    finder = new PDFFindController({ eventBus: bus, linkService: links });
    // Without a scripting manager, scripts in a PDF have nothing to run in. Forms are only shown.
    viewer = new PDFViewer({ container: box, viewer: pages, eventBus: bus, linkService: links, findController: finder, annotationMode: AnnotationMode.ENABLE, imageResourcesPath: `${LIB}images/`, maxCanvasPixels: 2 ** 25, maxCanvasDim: 32767, abortSignal: stop.signal });
    links.setViewer(viewer);
    bus.on("pagesinit", () => {
      const back = place;
      viewer.currentScaleValue = back?.scale || "auto";
      if (back) go(back);
      setText(count, t("pdf.of", { n: viewer.pagesCount }));
      drawPage();
    });
    bus.on("pagechanging", drawPage);
    bus.on("scalechanging", () => {
      setText(fit, `${Math.round(viewer.currentScale * 100)}%`);
      setAttr(fit, "aria-label", `${fit.textContent}, ${t("pdf.fit")}`);
      keep();
    });
    bus.on("updatefindmatchescount", ({ matchesCount }) => drawFound(matchesCount));
    bus.on("updatefindcontrolstate", ({ state, matchesCount }) => drawFound(matchesCount, state));
  }
  function put(doc, { key, loading: from }) {
    const last = shown;
    keep();
    shown = { key, loading: from };
    sought = "";
    setText(found, "");
    viewer.setDocument(doc);
    links.setDocument(doc);
    last?.loading.destroy();
    warn("");
    cover("");
    for (const control of controls) control.disabled = false;
  }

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
  });
  const focus = () => (over.querySelector("input") || box).focus();

  for (const control of controls) control.disabled = true;
  over.hidden = old.hidden = true;
  return {
    node, focus,
    show(file) { wanted = file; next(); },
    // The browser forgets the scrolling of what is moved to another pane.
    scrollBack() { if (shown && place && visible()) go(place); },
    end() {
      ended = true;
      stop.abort();
      viewer?.setDocument(null);
      links?.setDocument(null);
      task?.loading?.destroy();
      shown?.loading.destroy();
    },
  };
}
