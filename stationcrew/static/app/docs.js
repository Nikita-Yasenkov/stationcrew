// The text files that were opened: what is on the disk, what the user wrote, and what someone else changed meanwhile.
// They outlive tabs and chats. Unsaved text is kept on the server, and in this browser until the server has it.
import { t, el, icon, api, agentName, leaf } from "./util.js";
import { loadEditor, newState, newView, changeTo, quiet, showMarks, changedLines, lock } from "./editor.js";
import { say } from "./say.js";
import { fileKey } from "./paths.js";
import { tell, hear } from "./link.js";

const docs = new Map(), listed = new Set(), LOCAL = "stationcrew.edit:";
const FRESH = 15000;   // milliseconds; after a longer pause nobody can tell who changed a file
let changed = () => {};
export const watchDocs = (run) => { changed = run; };

const local = {
  get(doc) { try { return JSON.parse(localStorage.getItem(LOCAL + doc.key)); } catch { return null; } },
  set(doc, edit) { try { localStorage.setItem(LOCAL + doc.key, JSON.stringify(edit)); return true; } catch { return false; } },
  drop(doc) { try { localStorage.removeItem(LOCAL + doc.key); } catch { /* storage is off */ } },
};
export async function loadEdits() {
  // Earlier versions kept a text under the project and the path in it. Two for one file: the second waits until the first is done.
  try {
    for (const old of Object.keys(localStorage).filter((key) => key.startsWith(LOCAL) && key.includes("\n"))) {
      const [root, path] = old.slice(LOCAL.length).split("\n"), key = LOCAL + fileKey(root, path);
      if (localStorage.getItem(key) !== null) continue;
      localStorage.setItem(key, localStorage.getItem(old));
      localStorage.removeItem(old);
    }
  } catch { /* storage is off or full: the old one stays */ }
  try { for (const key of Object.keys(localStorage)) if (key.startsWith(LOCAL)) listed.add(key.slice(LOCAL.length)); } catch { /* storage is off */ }
  try { for (const { root, path } of (await api("files/edits")).edits) listed.add(fileKey(root, path)); changed(); } catch { /* files show it when they open */ }
}

export function docOf(root, path) {
  const key = fileKey(root, path);   // one text for each file, whichever project it is opened from
  if (!docs.has(key)) docs.set(key, { key, root, path, name: leaf(path), kind: "", base: "", version: "", modified: 0, state: null, view: null, dirty: false, gone: false, locked: false, theirs: null, before: null, by: null, readAt: 0, turn: 0 });
  return Object.assign(docs.get(key), { root, path });   // the project it was opened from before may be gone
}
export const unsaved = (root, path) => { const key = fileKey(root, path), doc = docs.get(key); return doc?.state ? doc.dirty : listed.has(key); };
// The name of a file with unsaved text at this path or below it, or "".
export function unsavedIn(full) {
  const top = fileKey(full), keys = [...[...docs.values()].filter((doc) => doc.state && doc.dirty).map((doc) => doc.key), ...[...listed].filter((key) => !docs.get(key)?.state)];
  const found = keys.find((key) => key === top || key.startsWith(top + "/"));
  return found ? docs.get(found)?.name || leaf(found) : "";
}
// Shows both in a tab or a row of the tree, in words for screen readers.
export function fileMarks(node, root, path) {
  const doc = docs.get(fileKey(root, path)), dirty = unsaved(root, path), by = doc?.before && (doc.by?.who ? t("file.changedBy", { agent: agentName(doc.by.who) }) : t(doc.by?.agent ? "file.byAgent" : "file.byOther"));
  const key = `${by || ""} ${dirty}`;
  if (node.key === key) return;
  node.key = key;
  node.replaceChildren(...(by ? [el("span", { title: by }, icon(doc.by?.agent ? "bot" : "refresh-cw"), el("span", { class: "sr" }, ` ${by}`))] : []), ...(dirty ? [el("span", { class: "unsaved", title: t("file.unsaved") }, el("span", { class: "sr" }, ` ${t("file.unsaved")}`))] : []));
}
export const textOf = (doc) => doc.state.doc.toString();

/* ---------- who changed it ---------- */
const whoOf = (by) => by?.who ? agentName(by.who) : by?.agent ? t("file.anAgent") : t("file.another");
export const conflictText = (by) => by ? t("file.conflict", { agent: whoOf(by) }) : t("file.conflictSince");
export const theirsText = (by, key) => by?.who ? t(`${key}.theirs`, { agent: agentName(by.who) }) : t(key === "file" ? "file.other" : "toast.other");
export const changeText = (by, n) => !by ? t("file.since") : n === 1 ? t("file.changedOne", { agent: whoOf(by) }) : t("file.changed", { agent: whoOf(by), n });

/* ---------- changing the text ---------- */
function put(doc, text, mine) {
  const change = changeTo(doc.state, text, mine ? {} : { annotations: quiet() });
  if (!change) return;
  dispatch(doc, change);
}
const dispatch = (doc, change) => { if (doc.view) { doc.view.dispatch(change); doc.state = doc.view.state; } else doc.state = doc.state.update(change).state; };
const isDirty = (doc) => {
  if (doc.known !== doc.base) { doc.known = doc.base; doc.baseText = doc.state.toText(doc.base); }
  return !doc.state.doc.eq(doc.baseText);
};

// Works out what the rest follows from: is it unsaved, and which lines did someone else change.
function settle(doc) {
  if (doc.view) doc.state = doc.view.state;
  // Both ended up the same: there is nothing left to choose.
  if (doc.theirs && doc.theirs.text === textOf(doc)) Object.assign(doc, { base: doc.theirs.text, version: doc.theirs.version, theirs: null });
  doc.dirty = isDirty(doc);
  if (doc.theirs && !doc.dirty) { take(doc, doc.theirs); return; }
  const { lines, n } = doc.before ? changedLines(doc.before.text, doc.state) : { lines: [], n: 0 };
  doc.lines = n;
  if (lines.length || doc.marked) dispatch(doc, showMarks({ lines }));
  doc.marked = lines.length > 0;
  if (doc.following) return;
  persist(doc);
  share(doc);
  changed();
}
// Someone else's version becomes the text here. Their change stays marked until it is accepted.
function take(doc, { text, version, by }) {
  if (doc.before && by?.who !== doc.by?.who) by = { who: "", agent: !!(by?.agent || doc.by?.agent) };   // several changed it
  doc.before ||= { text: doc.base };
  if (doc.before.text === text) doc.before = null;
  Object.assign(doc, { base: text, version, by, theirs: null });
  put(doc, text);
  settle(doc);
}
function edited(doc, state) {
  doc.state = state;
  if (doc.following) return;
  const was = doc.dirty;
  doc.dirty = isDirty(doc);
  persist(doc);
  share(doc);
  if (was !== doc.dirty || doc.theirs) queueMicrotask(() => { if (doc.theirs) settle(doc); else changed(); });
}

/* ---------- the same file in several windows ---------- */
const sharedOf = (doc) => [doc.state.doc, doc.base, doc.version, doc.theirs, doc.before];
// Tells the other windows, soon after the last key.
function share(doc) {
  if (doc.shared && sharedOf(doc).every((part, i) => part === doc.shared[i])) return;
  doc.shared = sharedOf(doc);
  clearTimeout(doc.sharing);
  doc.sharing = setTimeout(() => shareNow(doc), 40);
}
function shareNow(doc) {
  clearTimeout(doc.sharing);
  doc.sharing = 0;
  const { key, dirty, base, version, modified, theirs, before, by } = doc;
  tell("text", { key, dirty, text: textOf(doc), more: { base, version, modified, theirs, before, by } });
}
// The other window keeps the text safe. Here it only has to look the same.
hear("text", ({ key, dirty, text, more }) => {
  const doc = docs.get(key);
  if (dirty) listed.add(key); else listed.delete(key);
  if (doc?.state && !doc.saving) {
    clearTimeout(doc.timer);
    clearTimeout(doc.sharing);
    doc.timer = doc.sharing = 0;
    doc.following = true;
    try {
      Object.assign(doc, more, { gone: false, unsent: false, lost: false, stored: dirty || doc.stored });
      doc.turn += 1;   // what is being read may be older
      put(doc, text);
      settle(doc);
    } finally { doc.following = false; }
    doc.shared = sharedOf(doc);
  }
  changed();
});
// Before a file moves to another window: everything is on the server or in this browser when it opens there.
export function flushDocs() {
  for (const doc of docs.values()) {
    if (doc.sharing) shareNow(doc);
    if (doc.timer) send(doc);
  }
  return Promise.race([Promise.all([...docs.values()].map((doc) => doc.posting)), new Promise((done) => setTimeout(done, 1500))]);
}

/* ---------- keeping unsaved text ---------- */
const editOf = (doc) => ({ text: textOf(doc), base: doc.base, version: doc.version });
function persist(doc) {
  clearTimeout(doc.timer);
  doc.timer = setTimeout(() => send(doc), 400);
}
function send(doc) {
  clearTimeout(doc.timer);
  doc.timer = 0;
  if (!doc.dirty) {
    local.drop(doc);
    listed.delete(doc.key);
    doc.unsent = false;
    if (doc.stored) { doc.stored = false; post(doc, doc.latest = { text: null }); }
    return;
  }
  const edit = doc.latest = editOf(doc);
  doc.lost = !local.set(doc, edit);
  listed.add(doc.key);
  doc.unsent = true;
  post(doc, edit);
}
// One after another, so an older text never replaces a newer one.
function post(doc, edit) {
  doc.posting = (doc.posting || Promise.resolve()).then(async () => {
    try {
      await api("files/edits", { root: doc.root, path: doc.path, ...edit });
      if (edit.text === null) return;
      doc.stored = true;
      if (doc.latest === edit) { doc.unsent = doc.lost = false; local.drop(doc); }
    } catch (error) {
      // This browser still has it. sendEdits tries again, unless the server refused it.
      if (edit.text === null) doc.stored = true;
      doc.unsent = true;
      doc.refused = !(error instanceof TypeError) && doc.latest === edit;
    }
  });
}
export function sendEdits() { for (const doc of docs.values()) if (doc.unsent && !doc.refused && !doc.timer) send(doc); }
addEventListener("pagehide", () => { for (const doc of docs.values()) if (doc.timer) { if (doc.dirty) local.set(doc, editOf(doc)); else local.drop(doc); } });
// Only when neither the server nor this browser could keep it.
addEventListener("beforeunload", (e) => { for (const doc of docs.values()) if (doc.timer) send(doc); if ([...docs.values()].some((doc) => doc.dirty && doc.unsent && doc.lost)) e.preventDefault(); });

/* ---------- reading ---------- */
function first(doc, got) {
  const kept = local.get(doc) || got.edit, gone = got.kind === "gone";
  if (gone && !kept) return;
  const edit = kept && kept.text !== got.text ? kept : null, moved = edit && !gone && edit.version !== got.version;
  doc.stored = !!got.edit;
  doc.locked = !!got.locked;
  Object.assign(doc, gone || moved ? { base: edit.base, version: edit.version } : { base: got.text, version: got.version });
  if (moved) doc.theirs = { text: got.text, version: got.version, by: null };
  doc.state = newState({ text: edit ? edit.text : got.text, name: doc.name, label: doc.path, locked: doc.locked, onEdit: (state) => edited(doc, state) });
  doc.shared = sharedOf(doc);   // nothing new for the others
  settle(doc);
}
// Shows it in the editor, at the place where it was left.
export function openDoc(doc, parent) {
  if (doc.scroll?.value.range.head > doc.state.doc.length) doc.scroll = null;
  doc.view = newView(doc.state, parent, doc.scroll || undefined);
  const { scrollDOM } = doc.view;
  // Kept while scrolling: once the pane is hidden or moved, the browser has forgotten it.
  scrollDOM.addEventListener("scroll", () => { if (doc.view && scrollDOM.offsetParent) doc.scroll = doc.view.scrollSnapshot(); });
}
export const scrollBack = (doc) => { if (doc.scroll && doc.scroll.value.range.head <= doc.view.state.doc.length) doc.view.dispatch({ effects: doc.scroll }); };
// The tab is closed or hidden for good. The text stays.
export function closeDoc(doc) {
  if (!doc.view) return;
  doc.state = doc.view.state;
  doc.view.destroy();
  doc.view = null;
}
// Looks at the disk. Returns the answer for anything that isn't text.
export async function readDoc(doc) {
  if (doc.saving || doc.reading) return null;
  const turn = doc.turn, fresh = Date.now() - doc.readAt < FRESH;
  doc.reading = true;
  try {
    const editor = loadEditor().catch((error) => { console.error(error); return false; });
    const got = await api(`files/open?${new URLSearchParams({ root: doc.root, path: doc.path, exact: true, seen: doc.gone ? 0 : doc.modified })}`);
    if ((got.kind === "text" || got.edit) && !await editor) throw new Error(t("file.noEditor"));
    if (turn !== doc.turn) return null;   // it was saved in the meantime
    doc.readAt = Date.now();
    if (got.same) return null;
    Object.assign(doc, { info: got, gone: got.kind === "gone", modified: got.modified || 0 });
    if (got.kind === "gone") { if (!doc.state) first(doc, got); changed(); return got; }
    if (got.kind !== "text") {
      // It became something else, such as a picture. Unsaved text stays until the user decides.
      if (doc.state && !doc.dirty) { closeDoc(doc); doc.state = null; }
      return got;
    }
    if (!doc.state) { first(doc, got); return got; }
    if (got.locked !== doc.locked) { doc.locked = got.locked; dispatch(doc, lock(doc.locked)); }
    const next = { text: got.text, version: got.version, by: got.version === doc.theirs?.version ? doc.theirs.by : fresh ? got.by : null };
    if (got.version === doc.version) doc.theirs = null;
    else if (!doc.dirty) { take(doc, next); return got; }
    else doc.theirs = next;
    settle(doc);
    return got;
  } finally { doc.reading = false; }
}

/* ---------- what the user can do ---------- */
// True when everything is on the disk.
export async function saveDoc(doc) {
  if (!doc.state || doc.saving || doc.theirs) return false;
  if (!doc.dirty && !doc.gone) return true;
  doc.saving = true;
  try {
    clearTimeout(doc.timer);
    await doc.posting;
    const text = textOf(doc);
    const write = (version) => api("files/save", { root: doc.root, path: doc.path, text, version });
    let got = await write(doc.gone ? "" : doc.version);
    if (got.conflict?.version === doc.version) got = await write(doc.version);   // it was gone and came back as it was
    if (got.gone) { doc.gone = true; return false; }
    if (got.conflict) {
      doc.gone = false;
      if (got.conflict.kind !== "text") throw new Error(t("file.notText"));
      doc.theirs = { text: got.conflict.text, version: got.conflict.version, by: got.conflict.by };
      doc.modified = got.conflict.modified || 0;
      return false;
    }
    Object.assign(doc, { base: text, version: got.version, modified: got.modified, gone: false, before: null, stored: false });
    if (!isDirty(doc)) local.drop(doc);
    say(t("toast.saved"));
    return true;
  } finally {
    doc.turn += 1;
    doc.saving = false;
    settle(doc);
  }
}
// Each of these returns a way back.
const restore = (doc, text) => {
  const { base, version, theirs, before, by } = doc;
  return () => { Object.assign(doc, { base, version, theirs, before, by, modified: 0 }); if (text !== undefined) put(doc, text, true); settle(doc); };   // 0: look at the disk again
};
export function discard(doc) { const back = restore(doc, textOf(doc)); put(doc, doc.base, true); settle(doc); return back; }
export function accept(doc) { const { before } = doc; doc.before = null; settle(doc); return () => { doc.before = before; settle(doc); }; }
export function keepMine(doc) { const back = restore(doc), { theirs } = doc; Object.assign(doc, { base: theirs.text, version: theirs.version, theirs: null, before: null }); settle(doc); return back; }
export function useTheirs(doc) {
  const back = restore(doc, textOf(doc)), { theirs } = doc;
  Object.assign(doc, { base: theirs.text, version: theirs.version, theirs: null, before: null });
  put(doc, theirs.text, true);
  settle(doc);
  return back;
}
// Puts the file back as it was before the other change. Returns null when that failed.
export async function undoChange(doc) {
  const now = textOf(doc), { before, by } = doc;
  put(doc, before.text, true);
  if (!await saveDoc(doc)) return null;
  return async () => { if (doc.dirty) return; put(doc, now, true); if (await saveDoc(doc)) { Object.assign(doc, { before, by }); settle(doc); } };
}
