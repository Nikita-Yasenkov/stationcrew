// Small helpers shared by every part of the workspace.
let texts = {};

export async function loadTexts() {
  const files = await Promise.all(["strings.json", "strings-extra.json"].map(async (name) => {
    const res = await fetch("/static/app/" + name);
    if (!res.ok) throw new Error(`${name}: ${res.status}`);
    return res.json();
  }));
  texts = Object.assign({}, ...files);
  if (AWAY) texts["down.title"] = texts["away.down"];
}

// The logo is drawn inside the page, so that it has the color of the text around it, and is there when the server is not.
const logos = {};
export const loadLogos = () => Promise.all(["combined", "symbol"].map(async (name) => {
  try {
    const res = await fetch(`/static/app/logo/${name}.svg`), svg = new DOMParser().parseFromString(await res.text(), "image/svg+xml").documentElement;
    if (res.ok && svg.localName === "svg") logos[name] = svg;
  } catch { /* the page works without it */ }
}));
export function logo(name, text) {
  const svg = logos[name] && document.importNode(logos[name], true);
  if (!svg) return null;
  svg.setAttribute("class", `logo ${name}`);
  if (text) { svg.setAttribute("role", "img"); svg.setAttribute("aria-label", text); } else svg.setAttribute("aria-hidden", "true");
  return svg;
}
export const t = (key, values = {}) => (texts[key] ?? key).replace(/\{(\w+)\}/g, (all, name) => values[name] ?? all);

// Builds an element. Text always goes in as text, so names and messages can't add HTML.
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.filter((child) => child != null));
  return node;
}

const SVG = "http://www.w3.org/2000/svg", EXTRA = new Set(["calendar-clock", "circle", "columns-2", "columns-3", "grid-2x2", "grid-3x2", "grip-vertical", "layout-grid", "mic", "power", "volume-2", "volume-x"]);   // in icons-extra.svg
export function icon(name) {
  const svg = document.createElementNS(SVG, "svg"), use = document.createElementNS(SVG, "use");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", `/static/app/${EXTRA.has(name) ? "icons-extra" : "icons"}.svg#i-${name}`);
  svg.append(use);
  return svg;
}
export const iconButton = (name, label, onclick, props = {}) =>
  el("button", { type: "button", class: "ib", "aria-label": label, title: label, onclick, ...props }, icon(name));

export function setText(node, text) { if (node.textContent !== text) node.textContent = text; }
export function setAttr(node, name, value) { if (node.getAttribute(name) !== String(value)) node.setAttribute(name, value); }

// Puts children in this order, moving only those out of place, so focus and scrolling survive.
export function arrange(parent, children) {
  const wanted = new Set(children), focused = document.activeElement;
  for (const child of [...parent.children]) if (!wanted.has(child)) child.remove();
  children.forEach((child, i) => { if (parent.children[i] !== child) parent.insertBefore(child, parent.children[i] ?? null); });
  if (focused !== document.activeElement && parent.contains(focused)) focused.focus({ preventScroll: true });
}

const LONGEST = 12000;   // from another device: without its VPN, a request would hang for a minute
export async function api(path, body, options = {}) {
  let res, data;
  try {
    res = await fetch("/api/" + path, { ...(AWAY ? { signal: AbortSignal.timeout(LONGEST) } : {}), ...(body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), ...options,
    }) });
    data = await res.json().catch((error) => { if (AWAY && res.ok) throw error; return {}; });
  } catch (error) { throw AWAY && (!res || res.ok) && !options.signal?.aborted ? new TypeError(error.message) : error; }   // as if there was no connection
  if (!res.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : t("app.error"));
    error.status = res.status;
    throw error;
  }
  return data;
}

export const esc = (text) => String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export function load(key) { try { return JSON.parse(localStorage.getItem("stationcrew." + key)); } catch { return null; } }
export function save(key, value) { try { localStorage.setItem("stationcrew." + key, JSON.stringify(value)); } catch { /* storage is off */ } }

// On another device of the user. Much is refused there, see outside.py.
export const AWAY = "away" in document.documentElement.dataset;
export const MAC = /Mac|iP/.test(navigator.platform);
export const keys = (key, shift) => (MAC ? (shift ? "⌘⇧" : "⌘") : shift ? "Ctrl+Shift+" : "Ctrl+") + key;

export function clock(iso, until) {
  const s = Math.max(0, Math.floor(((until ? new Date(until) : Date.now()) - new Date(iso)) / 1000)), two = (n) => String(n).padStart(2, "0");
  return s < 3600 ? `${Math.floor(s / 60)}:${two(s % 60)}` : `${Math.floor(s / 3600)}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}`;
}
// A time of today, or a day and a time.
export function moment(at) {
  const day = new Date(at), today = day.toDateString() === new Date().toDateString();
  return day.toLocaleString([], today ? { timeStyle: "short" } : { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
export const agentName = (alias) => alias ? alias[0].toUpperCase() + alias.slice(1) : "";
export const plain = (text) => (text || "").replace(/[*_`#>]+/g, "").replace(/\s+/g, " ").trim();
export const parts = (path) => (path || "").split(/[\\/]/).filter(Boolean);
export const size = (bytes) => bytes < 1024 ? `${bytes} B` : bytes < 1048576 ? `${(bytes / 1024).toFixed(1)} KB` : `${(bytes / 1048576).toFixed(1)} MB`;
export async function copy(text) {
  // Browsers allow this only on this computer's own address or over https.
  try { await navigator.clipboard.writeText(text); return true; } catch { return false; }
}
export const leaf = (path) => parts(path).at(-1) || path || "";
