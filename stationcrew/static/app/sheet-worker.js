// Reads a workbook or a CSV outside the page's own thread, so a large or broken file can't freeze the page.
// Rows and columns are counted as they are seen: hidden ones are left out here, and only here.
importScripts("./lib/xlsx.js");
/* global XLSX */
const letters = XLSX.utils.encode_col, sheets = [];
const SPARE = [20, 3];   // empty rows and columns after the last ones, to write in
let days = {}, decimal = ".", editable = false;

function decode(bytes) {
  const [a, b] = bytes;
  if (a === 0xff && b === 0xfe) return new TextDecoder("utf-16le").decode(bytes);
  if (a === 0xfe && b === 0xff) return new TextDecoder("utf-16be").decode(bytes);
  try { return new TextDecoder("utf-8", { fatal: true }).decode(bytes); } catch { return new TextDecoder("windows-1252").decode(bytes); }
}

// SheetJS stops at a date with dots, such as dd.mm.yyyy, and at letters such as 年. With a backslash before them it goes on.
const tidied = new Map();
function tidy(format) {
  if (typeof format !== "string") return format;
  if (!tidied.has(format)) {
    let before = "";
    tidied.set(format, format.replace(/"[^"]*"|\\.|\[[^\]]*\]|[^]/gu, (part, i) => {
      const dot = part === "." && /[dmyhs]/i.test(before) && format[i + 1] !== "0";
      if (part !== " ") before = part.length > 1 ? "" : part;
      return dot || (part.length === 1 && part > "\x7f") ? `\\${part}` : part;
    }));
  }
  return tidied.get(format);
}

/* ---------- what the user types, and back ---------- */
const DAY = 86400000, pad = (number, size = 2) => String(number).padStart(size, "0");
const isDate = (cell) => !!cell?.z && cell.z !== "General" && XLSX.SSF.is_date(cell.z);
const zero = () => Date.UTC(days.date1904 ? 1904 : 1899, days.date1904 ? 0 : 11, days.date1904 ? 1 : 30);
// A number as people here write it. "" when it isn't one.
function numberOf(text) {
  const [, share] = text.match(/^(.*?)\s*%$/) || [], group = decimal === "," ? "." : ",", plain = (share ?? text).replace(/[\s\u00a0\u202f']/g, "");
  const grouped = new RegExp(`^[+-]?\\d{1,3}(\\${group}\\d{3})+(\\${decimal}\\d*)?$`), simple = new RegExp(`^[+-]?(\\d+(\\${decimal}\\d*)?|\\${decimal}\\d+)(e[+-]?\\d+)?$`, "i");
  const clean = grouped.test(plain) ? plain.replaceAll(group, "") : simple.test(plain) ? plain : /^[+-]?\d+\.\d+$/.test(plain) ? plain.replace(".", decimal) : "";
  const number = clean === "" ? NaN : Number(clean.replace(decimal, "."));
  return Number.isFinite(number) ? share === undefined ? number : Number((number / 100).toPrecision(15)) : "";
}
// 2026-03-04, or in the order of this computer. Then maybe a time. Excel counts days, and gets those before March 1900 wrong.
function dateOf(text) {
  const [, date, hours, minutes, seconds = 0] = text.match(/^(\d[\d./-]*\d)?[ T]*(?:(\d{1,2}):(\d\d)(?::(\d\d))?)?$/) || [];
  if ((!date && hours === undefined) || hours > 23 || minutes > 59 || seconds > 59) return "";
  const time = hours === undefined ? 0 : (hours * 3600 + minutes * 60 + +seconds) / 86400;
  if (!date) return time;
  const parts = date.split(/[./-]/), iso = /^\d{4}-/.test(date), order = iso ? ["y", "m", "d"] : [...new Set(days.short.replace(/[^ymd]/g, ""))];
  if (parts.length !== 3) return "";
  const { y, m, d } = Object.fromEntries(order.map((key, i) => [key, +parts[i]])), year = y < 30 ? 2000 + y : y < 100 ? 1900 + y : y, at = new Date(Date.UTC(year, m - 1, d));
  if (at.getUTCMonth() !== m - 1 || at.getUTCDate() !== d) return "";
  const count = Math.round((at - zero()) / DAY);
  return count > (days.date1904 ? 0 : 60) ? count + time : "";
}
function read(text, cell) {
  const word = text.trim();
  if (!word) return { kind: "empty" };
  if (text.startsWith("'")) return { kind: "text", value: text.slice(1) };
  if (cell?.z === "@") return { kind: "text", value: text };
  if (word.startsWith("=") && word.length > 1) return { kind: "formula", value: word };
  if (/^(true|false)$/i.test(word)) return { kind: "bool", value: /^t/i.test(word) };
  const date = isDate(cell) ? dateOf(word) : "";
  const number = date === "" ? numberOf(word) : date;
  if (number === "") return { kind: "text", value: text };
  // As in Excel: 9 in a cell for percentages means 9%, and 0.09 does too.
  return { kind: "number", value: date === "" && /%/.test(cell?.z || "") && !word.endsWith("%") && Math.abs(number) >= 1 ? Number((number / 100).toPrecision(15)) : number };
}
function typedOf(cell) {
  if (cell.f) return `=${cell.f}`;
  if (cell.t === "b") return String(cell.v).toUpperCase();
  if (cell.t === "n") {
    if (isDate(cell)) {
      const at = new Date(Math.round((zero() + cell.v * DAY) / 1000) * 1000), time = `${pad(at.getUTCHours())}:${pad(at.getUTCMinutes())}${at.getUTCSeconds() ? `:${pad(at.getUTCSeconds())}` : ""}`;
      if (cell.v < 1) return time;
      const date = days.short.replace(/y+|m+|d+/g, (part) => ({ y: pad(at.getUTCFullYear(), 4), m: pad(at.getUTCMonth() + 1), d: pad(at.getUTCDate()) })[part[0]]);
      return cell.v % 1 ? `${date} ${time}` : date;
    }
    const share = /%/.test(cell.z || ""), number = share ? Number((cell.v * 100).toPrecision(15)) : cell.v;
    return String(number).replace(".", decimal) + (share ? "%" : "");
  }
  const text = String(cell.v ?? "");
  return cell.t === "s" && read(text, cell).kind !== "text" ? `'${text}` : text;
}

// What a cell shows, written with its number format. A formula that was never calculated has no result to show.
function look(cell) {
  if (!cell) return null;
  const formula = cell.f ? `=${cell.f}` : "", waits = !!formula && (cell.t === "z" || cell.v === undefined);
  let text = cell.z === "m/d/yy" ? undefined : cell.w;   // the short date looks as it does on this computer
  if (waits) text = formula;
  else if (text === undefined && cell.t === "n") {
    try { text = XLSX.SSF.format(tidy(cell.z === "m/d/yy" ? days.short : cell.z ?? "General"), cell.v, days); } catch { text = String(cell.v); }
  } else if (text === undefined) text = cell.t === "z" || cell.v == null ? "" : cell.t === "b" ? String(cell.v).toUpperCase() : String(cell.v);
  text = text.trim() === "" ? "" : text;
  if (!text && !formula) return null;
  return { text, formula, waits, typed: editable ? typedOf(cell) : "", right: cell.t === "n" && !waits, middle: cell.t === "b" || cell.t === "e" };
}

// The numbers of the rows or columns that are seen, or null when that is all of them.
function seen(count, list) {
  if (!list?.some((item) => item?.hidden)) return null;
  const out = [];
  for (let i = 0; i < count; i++) if (!list[i]?.hidden) out.push(i);
  return out;
}
function prepare(name, sheet) {
  const data = sheet["!data"] || [];
  let rows = 0, cols = 0;
  data.forEach((row, r) => { if (row) for (let c = row.length - 1; c >= 0; c--) if (look(row[c])) { rows = r + 1; if (c >= cols) cols = c + 1; break; } });
  const used = [rows, cols];
  if (editable && rows) { rows = Math.min(1048576, rows + SPARE[0]); cols = Math.min(16384, cols + SPARE[1]); }
  const down = seen(rows, sheet["!rows"]), across = seen(cols, sheet["!cols"]);
  const place = (list, from, to) => {   // where from and to are among the seen ones
    if (!list) return [from, to];
    const first = list.findIndex((i) => i >= from), last = list.findLastIndex((i) => i <= to);
    return first < 0 || last < first ? null : [first, last];
  };
  const merges = [];
  for (const { s, e } of sheet["!merges"] || []) {
    if (s.r >= rows || s.c >= cols) continue;
    const r = place(down, s.r, Math.min(e.r, rows - 1)), c = place(across, s.c, Math.min(e.c, cols - 1));
    if (r && c && (r[1] > r[0] || c[1] > c[0])) merges.push({ top: r[0], bottom: r[1], left: c[0], right: c[1], cell: look(data[s.r]?.[s.c]) });
  }
  const columns = [];
  for (let i = 0; i < (across ? across.length : cols); i++) {
    const c = across ? across[i] : i, given = sheet["!cols"]?.[c]?.wpx;
    let chars = 0;
    if (!given) for (let r = 0; r < Math.min(rows, 200); r++) chars = Math.max(chars, look(data[r]?.[c])?.text.split("\n")[0].length || 0);
    columns.push({ name: letters(c), width: Math.round(given ? Math.min(800, given * 1.15) : Math.min(360, Math.max(72, chars * 7.6 + 20))) });
  }
  sheets.push({ data, down, across });
  const last = (list, count) => (list ? list.filter((i) => i < count).length : count);
  return { name, rows: down ? down.length : rows, used: [last(down, used[0]), last(across, used[1])], columns, merges, less: !!(down || across) };
}

// SheetJS reads anything as a table, even noise. Workbooks are a ZIP (PK) or begin with D0 CF. Some programs also save plain tables as .xls.
function isBook(bytes, old) {
  const [a, b] = bytes;
  return (a === 0x50 && b === 0x4b) || (a === 0xd0 && b === 0xcf) || (old && bytes.length > 0 && !bytes.subarray(0, 1000).includes(0));
}

function open({ bytes, text, table, old, date, comma, edit }) {
  editable = !!edit;
  decimal = comma ? "," : ".";
  sheets.length = 0;
  if (bytes && !table && !isBook(new Uint8Array(bytes), old)) throw new Error("no workbook");
  const csv = (string) => XLSX.read(string, { type: "string", raw: true, dense: true });   // raw: a number such as 00123 stays as it is written
  const book = text !== undefined ? csv(text) : table ? csv(decode(new Uint8Array(bytes))) : XLSX.read(bytes, { type: "array", dense: true, cellStyles: true, cellHTML: false, bookFiles: true });
  days = { date1904: !!book.Workbook?.WBProps?.date1904, short: date };
  const files = book.keys || [], has = (pattern) => files.some((file) => pattern.test(file)), hidden = book.Workbook?.Sheets || [];
  delete book.files;
  const shown = book.SheetNames.filter((_, i) => !hidden[i]?.Hidden).map((name) => prepare(table ? "" : name, book.Sheets[name]));
  let waits = false;
  for (const { data } of sheets) waits ||= data.some((row) => row?.some((cell) => cell?.f && look(cell)?.waits));
  return {
    sheets: shown, waits,
    missing: [["charts", /^\/?xl\/charts\//], ["pictures", /^\/?xl\/media\//], ["notes", /^\/?xl\/(comments|threadedComments)/]].filter(([, pattern]) => has(pattern)).map(([name]) => name)
      .concat(shown.some((sheet) => sheet.less) ? ["hiddenRows"] : [], shown.length < book.SheetNames.length ? ["hiddenSheets"] : []),
  };
}
function rows({ sheet, from, to }) {
  const { data, down, across } = sheets[sheet], out = [];
  for (let i = from; i < to; i++) {
    const r = down ? down[i] : i, row = data[r] || [];
    out.push({ number: r + 1, cells: across ? across.map((c) => look(row[c])) : Array.from(row, look) });
  }
  return out;
}
// Where a cell really is, and what the typed text means in it.
function typed({ sheet, row, col, text }) {
  const { data, down, across } = sheets[sheet], r = down ? down[row] : row, c = across ? across[col] : col, cell = data[r]?.[c];
  return { cell: `${letters(c)}${r + 1}`, ...read(text, cell) };
}

onmessage = ({ data }) => {
  try {
    postMessage({ id: data.id, got: { open, rows, typed }[data.job](data) });
  } catch (error) {
    postMessage({ id: data.id, error: /password-protected|encrypted file/i.test(error?.message) ? "password" : error instanceof RangeError ? "large" : "broken" });
  }
};
