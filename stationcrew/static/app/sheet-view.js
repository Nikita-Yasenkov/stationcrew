// A workbook or a CSV as a table. Only the rows and columns on the screen are in the page; the rest stays with the worker.
import { t, el, setText, setAttr } from "./util.js";
import { cover } from "./cover.js";
import { toast } from "./toast.js";

const ROW = 26, HEAD = 26, SIDE = 56, BLOCK = 200, MOST = 600000;   // more rows would be taller than browsers allow
const AGAIN = 3000, PATIENCE = 60000;
let ids = 0;

// How this computer writes a short date. Excel leaves that open in the file.
const dateFormat = () => new Intl.DateTimeFormat(undefined, { year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date()).map(({ type, value }) => ({ year: "yyyy", month: "mm", day: "dd" }[type] || value)).join("").replace(/[^ymd./\- ]/g, "");

// save(change) saves a cell, and undo() the last change; without them the table can only be read. show({url, key, table, old, edit}) or show({text, key, table}) shows a file, and with another key its next version at the same place.
export function sheetView({ label, extra, save, undo }) {
  const id = `sheet${++ids}`, spot = el("span", { class: "spot" }), value = el("output", { class: "formula", tabindex: 0, "aria-label": t("sheet.cell") });
  const field = el("input", { class: "in formula", type: "text", hidden: true, "aria-label": t("sheet.cell"), title: t("sheet.how"), autocomplete: "off", autocapitalize: "off", spellcheck: "false" }), result = el("span", { class: "mute result el", hidden: true });
  const top = el("div", { class: "grid-top", role: "row", "aria-rowindex": 1 }), inner = el("div", { class: "grid-all", role: "presentation" }, top);
  const box = el("div", { class: "grid", tabindex: 0, role: "grid", "aria-label": label, "aria-readonly": "true" }, inner);
  const tabs = el("div", { class: "sheets", role: "tablist", "aria-label": t("sheet.sheets") });
  const cape = cover(() => box.focus()), about = el("p", { class: "mute sheet-about", role: "status" });
  const node = el("div", { class: "doc-view" }, el("div", { class: "cell-bar" }, spot, value, field, result, extra), cape.line, about, el("div", { class: "stage" }, box, cape.over), tabs);
  let worker = null, jobs = new Map(), number = 0, wanted = null, shown = null, busy = "", broken = "", failedAt = 0, ended = false;
  let book = null, at = 0, starts = [0], blocks = new Map(), drawn = new Map(), places = new Map(), frame = 0;
  // editing is the cell being typed in, as "row col".
  let editable = false, editing = "", saving = false;
  about.hidden = tabs.hidden = true;

  /* ---------- the worker ---------- */
  function start() {
    const made = new Worker(new URL("./sheet-worker.js", import.meta.url)), waiting = new Map();
    made.onmessage = ({ data }) => { const job = waiting.get(data.id); waiting.delete(data.id); if (data.error) job?.fail(new Error(data.error)); else job?.done(data.got); };
    made.onerror = (e) => { e.preventDefault(); for (const job of waiting.values()) job.fail(new Error("large")); waiting.clear(); };
    return { made, waiting, end() { made.terminate(); for (const job of waiting.values()) job.fail(new Error("ended")); waiting.clear(); } };
  }
  const ask = (from, message, move) => new Promise((done, fail) => { from.waiting.set(++number, { done, fail }); from.made.postMessage({ ...message, id: number }, move || []); });

  /* ---------- opening ---------- */
  async function load() {
    if (ended || busy || !wanted || wanted.key === shown || wanted.key === broken || Date.now() - failedAt < AGAIN) return;
    const file = wanted, next = start();
    let late = 0;
    busy = file.key;
    if (!book) cape.message(t("web.loading"));
    try {
      let bytes;
      if (file.text === undefined) {
        const res = await fetch(file.url);
        if (!res.ok) throw new Error(res.status === 413 ? "large" : "fetch");
        bytes = await res.arrayBuffer();
      }
      late = setTimeout(() => { for (const job of next.waiting.values()) job.fail(new Error("large")); }, PATIENCE);
      const got = await ask(next, { job: "open", bytes, text: file.text, table: file.table, old: file.old, edit: !!file.edit, date: dateFormat(), comma: (1.5).toLocaleString().includes(",") }, bytes && [bytes]);
      if (ended) { next.end(); return; }
      const name = book?.sheets[at]?.name;
      keep();
      worker?.end();
      worker = next;
      book = got;
      editable = !!file.edit;
      field.hidden = !editable;
      value.hidden = editable;
      setAttr(box, "aria-readonly", !editable);
      shown = file.key;
      failedAt = 0;
      cape.warn("");
      cape.hide();
      at = 0;
      drawBook(Math.max(0, book.sheets.findIndex((sheet) => sheet.name === name)));
    } catch (error) {
      next.end();
      if (ended) return;
      const why = ["password", "large", "broken"].includes(error.message) ? error.message : "";
      if (why) broken = file.key; else failedAt = Date.now();
      if (book) cape.warn(t("pdf.old")); else cape.message(t(why ? `sheet.${why}` : "sheet.failed"));
    } finally { clearTimeout(late); busy = ""; }
    if (wanted.key !== file.key) load();
  }

  /* ---------- the sheets ---------- */
  const sheet = () => book?.sheets[at], count = () => Math.min(MOST, sheet()?.rows || 0);
  const placeOf = () => { const name = sheet()?.name ?? ""; if (!places.has(name)) places.set(name, { top: 0, left: 0, row: 0, col: 0 }); return places.get(name); };
  function keep() { if (book && box.clientWidth) Object.assign(placeOf(), { top: box.scrollTop, left: box.scrollLeft }); }
  function drawBook(which) {
    const many = book.sheets.length > 1 || !!book.sheets[0]?.name;
    tabs.hidden = !many;
    const inside = tabs.contains(document.activeElement);
    tabs.replaceChildren(...(many ? book.sheets.map((one, i) => el("button", { type: "button", role: "tab", id: `${id}-tab${i}`, class: "sheet", onclick: () => pick(i) }, one.name)) : []));
    const missing = book.missing.map((name) => t(`sheet.${name}`)).join(", ");
    const lines = [missing && t("sheet.missing", { what: missing }), book.waits && t("sheet.waits"), book.sheets.some((one) => one.rows > MOST) && t("sheet.first", { n: MOST.toLocaleString() })].filter(Boolean).join(" ");
    about.hidden = !lines;
    setText(about, lines);
    at = which;
    pick(which);
    if (inside) tabs.children[at]?.focus();
  }
  function pick(which) {
    if (which !== at) keep();
    if (which !== at) editing = "";
    at = which;
    blocks = new Map();
    [...tabs.children].forEach((tab, i) => { setAttr(tab, "aria-selected", i === at); tab.tabIndex = i === at ? 0 : -1; });
    tabs.children[at]?.scrollIntoView({ block: "nearest", inline: "nearest" });
    const columns = sheet()?.columns || [];
    starts = [0];
    for (const { width } of columns) starts.push(starts.at(-1) + width);
    for (const row of drawn.values()) row.node.remove();
    drawn.clear();
    inner.style.width = `${SIDE + starts.at(-1)}px`;
    inner.style.height = `${HEAD + count() * ROW}px`;
    setAttr(box, "aria-rowcount", count() + 1);
    setAttr(box, "aria-colcount", columns.length + 1);
    top.key = "";
    if (!count()) cape.message(t("sheet.empty")); else cape.hide();
    const place = placeOf();
    place.row = Math.max(0, Math.min(place.row, count() - 1));
    place.col = Math.max(0, Math.min(place.col, columns.length - 1));
    box.scrollTop = place.top;
    box.scrollLeft = place.left;
    draw();
  }
  tabs.addEventListener("keydown", (e) => {
    const next = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: tabs.children.length - 1 }[e.key];
    if (next === undefined || !tabs.children[next]) return;
    e.preventDefault();
    pick(next);
    tabs.children[at].focus();
  });

  /* ---------- the cells on the screen ---------- */
  // The first one that ends after x.
  function columnAt(x) { let low = 0, high = starts.length - 2; while (low < high) { const mid = (low + high) >> 1; if (starts[mid + 1] > x) high = mid; else low = mid + 1; } return Math.max(0, low); }
  function rowOf(i) {
    const n = Math.floor(i / BLOCK);
    if (!blocks.has(n)) {
      const mine = blocks, from = worker, was = at;
      mine.set(n, null);
      ask(from, { job: "rows", sheet: was, from: n * BLOCK, to: Math.min(count(), (n + 1) * BLOCK) }).then((rows) => { mine.set(n, rows); if (mine === blocks) { later(); drawValue(); } }, () => mine.delete(n));
      if (mine.size > 40) for (const old of mine.keys()) if (Math.abs(old - n) > 10) mine.delete(old);
    }
    return blocks.get(n)?.[i % BLOCK];
  }
  const cellNode = (cell, row, col, left, width, height, name) => {
    const { row: r, col: c } = placeOf(), on = r === row && c === col;
    return el("div", { role: "gridcell", id: on ? `${id}-on` : null, "aria-colindex": col + 2, "aria-selected": on ? "true" : null, class: `cell ${cell?.right ? "right" : cell?.middle ? "middle" : ""} ${cell?.waits ? "waits" : ""} ${name || ""}`, "data-r": row, "data-c": col, style: `left:${left}px;width:${width}px;${height ? `height:${height}px` : ""}` }, cell?.text || "");
  };
  function draw() {
    frame = 0;
    if (!book || !box.clientWidth || !count()) return;
    const x = box.scrollLeft, y = box.scrollTop, last = starts.length - 2, columns = sheet().columns;
    const left = columnAt(x), right = Math.min(last, columnAt(x + box.clientWidth) + 1);
    const from = Math.max(0, Math.floor(y / ROW) - 5), to = Math.min(count(), Math.ceil((y + box.clientHeight) / ROW) + 5);
    const place = placeOf();
    if (top.key !== `${left} ${right} ${place.col}`) {
      top.key = `${left} ${right} ${place.col}`;
      top.replaceChildren(el("div", { class: "corner", role: "columnheader", "aria-colindex": 1, "aria-label": t("sheet.row") }), ...range(left, right + 1).map((c) => el("div", { role: "columnheader", "aria-colindex": c + 2, class: `cell name ${c === place.col ? "on" : ""}`, style: `left:${SIDE + starts[c]}px;width:${columns[c].width}px` }, columns[c].name)));
    }
    // Merged cells belong to the first of their rows that is drawn, so scrolling past their beginning doesn't lose them.
    const joined = sheet().merges.filter((m) => m.bottom >= from && m.top < to && m.right >= left && m.left <= right), covered = new Set(), owners = new Map();
    for (const m of joined) {
      const owner = Math.max(m.top, from);
      owners.set(owner, [...(owners.get(owner) || []), m]);
      for (let r = Math.max(m.top, from); r <= Math.min(m.bottom, to - 1); r++) for (let c = Math.max(m.left, left); c <= Math.min(m.right, right); c++) covered.add(r * 20000 + c);
    }
    for (const [i, row] of drawn) if (i < from || i >= to) { row.node.remove(); drawn.delete(i); }
    for (let i = from; i < to; i++) {
      const data = rowOf(i), mine = owners.get(i) || [];
      const key = `${left} ${right} ${data ? data.number : ""} ${i === place.row ? place.col : ""} ${mine.length ? `${from} ${place.row} ${place.col}` : ""} ${covered.size}`;
      let row = drawn.get(i);
      if (row?.key === key) continue;
      if (!row) { row = { node: el("div", { class: "line", role: "row", "aria-rowindex": i + 2, style: `top:${HEAD + i * ROW}px` }) }; drawn.set(i, row); inner.append(row.node); }
      row.key = key;
      row.node.replaceChildren(el("div", { class: `side ${i === place.row ? "on" : ""}`, role: "rowheader", "aria-colindex": 1 }, data ? String(data.number) : ""),
        ...range(left, right + 1).filter((c) => !covered.has(i * 20000 + c)).map((c) => cellNode(data?.cells[c], i, c, SIDE + starts[c], columns[c].width)),
        ...mine.map((m) => { const node = cellNode(m.cell, m.top, m.left, SIDE + starts[m.left], starts[m.right + 1] - starts[m.left], (m.bottom - m.top + 1) * ROW, "joined"); node.style.top = `${(m.top - i) * ROW}px`; return node; }));
    }
    if (inner.querySelector(`#${id}-on`)) setAttr(box, "aria-activedescendant", `${id}-on`); else box.removeAttribute("aria-activedescendant");
    drawValue();
  }
  const range = (from, to) => Array.from({ length: Math.max(0, to - from) }, (_, i) => from + i);
  const later = () => { frame ||= requestAnimationFrame(draw); };
  const joinedAt = (row, col) => sheet().merges.find((m) => row >= m.top && row <= m.bottom && col >= m.left && col <= m.right);
  function current() {
    const { row, col } = placeOf(), data = count() ? rowOf(row) : null, joined = count() && joinedAt(row, col);
    return { name: data ? `${sheet().columns[col].name}${data.number}` : "", cell: joined ? joined.cell : data?.cells[col] };
  }
  function drawValue() {
    const { name, cell } = current();
    setText(spot, name);
    if (editable) {
      const has = !!cell?.formula && !cell.waits;
      if (!editing && !saving && field.value !== (cell?.typed || "")) field.value = cell?.typed || "";
      result.hidden = !has;
      setText(result, has ? `→ ${cell.text}` : "");
      field.disabled = !count();
      return;
    }
    // The formula, and what comes out of it.
    setText(value, cell ? cell.formula && !cell.waits ? `${cell.formula}  →  ${cell.text}` : cell.text : "");
  }

  /* ---------- changing a cell ---------- */
  function edit(text) {
    if (!editable || saving || !count()) return;
    const { row, col } = placeOf();
    field.focus();
    if (text !== undefined) { field.value = text; editing = `${at} ${row} ${col}`; }
    field.setSelectionRange(field.value.length, field.value.length);
  }
  function drop() { editing = ""; drawValue(); }
  // Resolves to true when nothing is left to save. What can't be saved stays in the field.
  let job = null;   // leaving the field and clicking a cell happen together, and are one save
  const commit = () => job ||= saveCell().finally(() => { job = null; });
  async function saveCell() {
    if (!editing) return true;
    const [sheetAt, row, col] = editing.split(" ").map(Number), text = field.value, name = book.sheets[sheetAt].name, was = blocks.get(Math.floor(row / BLOCK))?.[row % BLOCK]?.cells[col];
    if (sheetAt === at && text === (was?.typed || "")) { drop(); return true; }
    saving = true;
    field.readOnly = true;
    node.classList.add("saving");
    let good = false, error = "";
    try { const change = await ask(worker, { job: "typed", sheet: sheetAt, row, col, text }); await save({ ...change, sheet: name }); good = true; } catch (problem) { error = problem instanceof TypeError ? t("file.notSaved") : problem.message; }
    saving = field.readOnly = false;
    node.classList.remove("saving");
    if (good) editing = "";
    else if (!ended) { toast(error); go(row, col); field.focus(); }
    return good;
  }
  async function done(down, right) { const { row, col } = placeOf(); if (await commit()) { box.focus(); go(row + down, col + right); } }
  field.addEventListener("input", () => { const { row, col } = placeOf(); editing ||= `${at} ${row} ${col}`; });
  field.addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if (e.key === "Enter" || (e.key === "Tab" && editing)) { e.preventDefault(); done(...(e.key === "Tab" ? [0, e.shiftKey ? -1 : 1] : [e.shiftKey ? -1 : 1, 0])); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); drop(); box.focus(); }
  });
  // Going on to something else in stationcrew saves. Another window doesn't.
  field.addEventListener("blur", () => { if (document.hasFocus() && !ended && node.isConnected) commit(); });
  box.addEventListener("dblclick", () => edit());

  /* ---------- going from cell to cell ---------- */
  function go(row, col) {
    const place = placeOf(), last = sheet().columns.length - 1;
    row = Math.max(0, Math.min(count() - 1, row));
    col = Math.max(0, Math.min(last, col));
    const joined = joinedAt(row, col);
    if (joined) { row = joined.top; col = joined.left; }
    Object.assign(place, { row, col });
    const y = row * ROW, wide = Math.min(starts[col + 1] - starts[col], box.clientWidth - SIDE);
    if (y < box.scrollTop) box.scrollTop = y; else if (y + ROW > box.scrollTop + box.clientHeight - HEAD) box.scrollTop = y + ROW + HEAD - box.clientHeight;
    if (starts[col] < box.scrollLeft) box.scrollLeft = starts[col]; else if (starts[col] + wide > box.scrollLeft + box.clientWidth - SIDE) box.scrollLeft = starts[col] + wide + SIDE - box.clientWidth;
    draw();
  }
  box.addEventListener("keydown", (e) => {
    if (editable && count() && !e.isComposing) {
      const mod = e.ctrlKey || e.metaKey;
      const act = mod && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "z" ? undo : mod ? null : e.key === "Enter" || e.key === "F2" ? edit : e.key === "Delete" || e.key === "Backspace" ? () => { edit(""); done(0, 0); } : e.key.length === 1 && !e.altKey && e.key !== " " ? () => edit(e.key) : null;
      if (act) { e.preventDefault(); act(); return; }
    }
    if (!count() || e.altKey) return;
    const { row, col } = placeOf(), ctrl = e.ctrlKey || e.metaKey, page = Math.max(1, Math.floor(box.clientHeight / ROW) - 2), joined = joinedAt(row, col), end = sheet().used.map((n) => Math.max(0, n - 1));
    const to = {
      ArrowDown: ctrl ? [end[0], col] : [(joined?.bottom ?? row) + 1, col], ArrowUp: ctrl ? [0, col] : [row - 1, col], ArrowRight: ctrl ? [row, end[1]] : [row, (joined?.right ?? col) + 1], ArrowLeft: ctrl ? [row, 0] : [row, col - 1],
      PageDown: [row + page, col], PageUp: [row - page, col], Home: ctrl ? [0, 0] : [row, 0], End: ctrl ? end : [row, end[1]],
    }[e.key];
    if (!to) return;
    e.preventDefault();
    e.stopPropagation();
    go(...to);
  });
  box.addEventListener("click", async (e) => { const cell = e.target.closest("[data-r]"); if (cell && getSelection().isCollapsed && await commit()) go(+cell.dataset.r, +cell.dataset.c); });
  box.addEventListener("copy", (e) => { const { cell } = current(); if (!getSelection().isCollapsed || !cell) return; e.clipboardData.setData("text/plain", cell.text); e.preventDefault(); });
  box.addEventListener("scroll", () => { keep(); later(); }, { passive: true });
  new ResizeObserver(() => { if (!ended && book && box.clientWidth) { back(); later(); } }).observe(box);
  function back() { const { top: y, left: x } = placeOf(); if (box.scrollTop !== y) box.scrollTop = y; if (box.scrollLeft !== x) box.scrollLeft = x; }

  return {
    node,
    focus: () => box.focus(),
    show(file) { wanted = file; load(); },
    dirty: () => !!editing,
    scrollBack() { if (book && box.clientWidth) { back(); draw(); } },
    end() { ended = true; worker?.end(); cancelAnimationFrame(frame); },
  };
}
