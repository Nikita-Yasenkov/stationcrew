// The user's own terminals. They belong to the project, run on the server, and go on while no page shows them.
import { t, el, icon, iconButton, setText, setAttr, api, load, save, leaf, copy, MAC } from "./util.js";
import { toast } from "./toast.js";
import { fileKey } from "./paths.js";
import { tell, hear } from "./link.js";

let all = null, windows = 0;   // the terminals there are; null until the server has said so
let changed = () => {};
export const watchTerminals = (run) => { changed = run; };
export async function loadTerminals() {
  try { ({ terminals: all, windows } = await api("terminals")); changed(); } catch { /* asked again when it is needed */ }
}
// After this window opened or closed one, the others look again too.
const renew = async () => { await loadTerminals(); tell("terminals"); };
hear("terminals", loadTerminals);
// Those in any folder of a project, or in the home folder for a chat without one.
export function terminalsOf(folders) {
  const roots = folders.length ? folders.map((folder) => fileKey(folder.path)) : [""];
  return (all || []).filter((item) => roots.includes(item.root && fileKey(item.root))).map((item) => item.id);
}
export const terminalRoot = (id) => all?.find((item) => item.id === id)?.root || "";
export const terminalName = (id) => { const { number } = all?.find((item) => item.id === id) || {}; return number > 1 ? `${t("top.terminal")} ${number}` : t("top.terminal"); };
export async function newTerminal(root, path = "", group = "") {
  const { id } = await api("terminals", { root: root || "", path, group });
  await renew();
  return id;
}
// It really ends a little later, so it can be undone.
export async function closeTerminal(id) {
  const name = terminalName(id);
  await api(`terminals/${id}/close`, {});
  await renew();
  return { name, undo: () => keepTerminal(id) };
}
export async function keepTerminal(id) { await api(`terminals/${id}/keep`, {}); await renew(); }

/* ---------- looks ---------- */
let lib = null;
const loadLib = () => lib ||= Promise.all([import("./lib/xterm.js"), import("./lib/xterm-fit.js")]).catch((error) => { lib = null; throw error; });
const ANSI = {
  light: ["#1c1c1c", "#b3261e", "#1b6e34", "#805500", "#1d5fd1", "#8b2fa8", "#0b6b7a", "#5c5c5c", "#5c5c5c", "#c9372c", "#22863a", "#96650a", "#2f6fe0", "#a043c0", "#0f7f91", "#1c1c1c"],
  dark: ["#3a3a38", "#ff958c", "#7fd191", "#e6c069", "#84b4ff", "#dba1f0", "#74d0dd", "#cfcfcb", "#858580", "#ffb1aa", "#a2e2b0", "#f2d58f", "#a9caff", "#e8bff7", "#9ee2ec", "#ececea"],
};
const NAMES = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"];
const probe = el("span", { hidden: true });
const color = (name) => { probe.style.color = `var(--${name})`; return getComputedStyle(probe).color; };
const dark = matchMedia("(prefers-color-scheme: dark)");
function theme() {
  if (!probe.isConnected) document.body.append(probe);
  const wanted = document.documentElement.dataset.theme, list = ANSI[wanted || (dark.matches ? "dark" : "light")];
  return {
    background: color("bg"), foreground: color("ink"), cursor: color("ink"), cursorAccent: color("bg"), selectionBackground: color("on"), selectionInactiveBackground: color("on"),
    ...Object.fromEntries(list.map((value, i) => [i < 8 ? NAMES[i] : `bright${NAMES[i - 8][0].toUpperCase()}${NAMES[i - 8].slice(1)}`, value])),
  };
}
const shown = new Set();
const recolor = () => { for (const term of shown) term.options.theme = theme(); };
new MutationObserver(recolor).observe(document.documentElement, { attributeFilter: ["data-theme"] });
dark.addEventListener("change", recolor);

// The shell gets every key, except those that leave the terminal or belong to the whole page.
export const appKey = (e) => e.key === "F6" || (MAC ? e.metaKey : e.ctrlKey && e.shiftKey);

/* ---------- one terminal ---------- */
export function terminalView(id, { onNew, onGone }) {
  const screen = el("div", { class: "screen" }), note = el("p", { class: "mute pad", role: "status" }, t("term.wait"));
  const state = el("span", {}), folder = el("span", { class: "mute el grow" });
  const again = el("button", { type: "button", class: "tb small", hidden: true, onclick: () => { resize(true); term.focus(); } }, t("term.again"));
  const node = el("div", { class: "fill" }, el("div", { class: "term" }, screen, note), el("div", { class: "note foot" }, el("span", { class: "row" }, icon("user")), state, folder, again, el("span", { class: "mute leaving" }, t("term.leave"))));
  let wanted = false, term = null, fit = null, socket = null, retry = 0, ended = false, replaying = 0, size = "", alive = null;
  const tell = (data) => { if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(data)); };

  // Asks the server for the size that fits here. That also starts the shell the first time.
  function resize(start = false) {
    if (!term || !screen.offsetParent || socket?.readyState !== WebSocket.OPEN) return;
    const fits = fit.proposeDimensions();
    if (!fits?.cols || !fits.rows) return;
    const key = `${fits.cols}x${fits.rows}`;
    if (key === size && !start) return;
    size = key;
    tell({ cols: fits.cols, rows: fits.rows, start });
  }
  function show(got) {
    alive = got.alive;
    if (got.cols !== term.cols || got.rows !== term.rows) term.resize(got.cols, got.rows);   // another window may have changed it
    const over = !alive && got.code !== null;
    again.hidden = !over;
    setText(state, over ? t("term.ended", { code: got.code }) : t("term.you"));
    term.options.disableStdin = over;
  }
  function connect() {
    retry = 0;
    const ws = socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/terminals/${encodeURIComponent(id)}`);
    ws.onopen = () => { size = ""; resize(); };
    ws.onmessage = (e) => {
      if (ws !== socket) return;
      const got = JSON.parse(e.data);
      if (got.error) { note.hidden = false; setText(note, got.error); }
      else if (got.again !== undefined) {
        // Old output. Questions in it were answered long ago, so nothing is sent back while it is drawn.
        replaying += 1;
        term.reset();
        term.write(got.again, () => { replaying -= 1; });
        note.hidden = true;
      } else if (got.text !== undefined) term.write(got.text, () => tell({ seen: got.text.length }));
      else show(got);
    };
    ws.onclose = (e) => {
      if (ws !== socket) return;
      socket = null;
      if (e.code === 4404) { onGone(); return; }
      setText(state, t("term.lost"));
      retry = setTimeout(connect, 2000);
    };
  }
  async function begin() {
    let parts;
    try { parts = await loadLib(); } catch { setText(note, t("term.noScreen")); return; }
    if (ended) return;
    const [{ Terminal }, { FitAddon }] = parts;
    term = new Terminal({
      fontFamily: getComputedStyle(document.documentElement).getPropertyValue("--mono"), fontSize: 13, lineHeight: 1.25, theme: theme(), minimumContrastRatio: 4.5, scrollback: 5000,
      screenReaderMode: !!load("termReader"), macOptionIsMeta: false, windowsPty: windows ? { backend: "conpty", buildNumber: windows } : undefined,
    });
    fit = new FitAddon();
    term.loadAddon(fit);
    term.attachCustomKeyEventHandler((e) => {
      if (appKey(e)) {
        if (!MAC && e.type === "keydown" && e.code === "KeyC" && term.hasSelection()) { e.preventDefault(); copyText(); }
        return false;   // Ctrl+Shift+V pastes by itself
      }
      if (windows && e.ctrlKey && !e.altKey && !e.shiftKey && e.type === "keydown") {
        if (e.code === "KeyV") return false;   // the browser pastes
        if (e.code === "KeyC" && term.hasSelection()) { e.preventDefault(); copyText(); return false; }
      }
      return true;
    });
    term.onData((text) => { if (!replaying) tell({ text }); });
    term.open(screen);
    term.textarea.setAttribute("aria-label", terminalName(id));
    // The size belongs to the window in use.
    term.textarea.addEventListener("focus", () => { size = ""; resize(); });
    shown.add(term);
    new ResizeObserver(() => resize()).observe(screen);
    if (wanted) term.focus();
    connect();
  }
  async function copyText() {
    const text = term.getSelection();
    if (await copy(text)) term.clearSelection(); else toast(t("toast.noCopy"));
  }
  begin();
  const plus = iconButton("plus", t("term.new"), onNew);
  return {
    node,
    buttons: [plus],
    focus: () => { wanted = true; term?.focus(); },
    menu: () => [
      { icon: "plus", label: t("term.new"), run: onNew },
      { icon: "copy", label: t("term.copy"), off: !term?.hasSelection(), run: copyText },
      { icon: "text", label: t("term.reader"), checked: !!load("termReader"), run: () => { save("termReader", !load("termReader")); for (const item of shown) item.options.screenReaderMode = !!load("termReader"); } },
    ],
    end() {
      ended = true;
      clearTimeout(retry);
      const old = socket;
      socket = null;
      old?.close();
      if (term) { shown.delete(term); term.dispose(); }
    },
    draw({ folders }) {
      const root = terminalRoot(id);
      setText(folder, root ? folders.find((item) => fileKey(item.path) === fileKey(root))?.name || leaf(root) : t("term.home"));
      setAttr(folder, "title", root);
      resize();
    },
  };
}
