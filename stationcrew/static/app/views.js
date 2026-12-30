// Open panes and unsent messages. The server keeps them; this browser holds a copy for when it can't be reached.
import { api, load, save, AWAY } from "./util.js";
import { tell, hear, hearStorage } from "./link.js";

export const NEW = "new";   // the chat that is not sent yet
const drafts = load("drafts") || {}, tags = load("draftTags") || {}, starts = load("draftFlows") || {}, unsaved = new Set(load("unsaved") || []);
const layouts = {}, moved = new Set(), told = new Set();   // told: from another window, and newer than what the server has
let loaded = false, timer = 0, sending = false;
let changed = () => {};
// run(id) after another window changed an arrangement, run() after it changed a message being written.
export const watchViews = (run) => { changed = run; };
hear("layout", ({ id, layout }) => { layouts[id] = layout; told.add(id); moved.delete(id); changed(id); });
function reread(mine, key) {
  const now = load(key) || {};
  for (const id of Object.keys(mine)) if (!(id in now)) delete mine[id];
  Object.assign(mine, now);
}
hearStorage("drafts", () => { reread(drafts, "drafts"); changed(); });
hearStorage("draftTags", () => { reread(tags, "draftTags"); changed(); });
hearStorage("draftFlows", () => { reread(starts, "draftFlows"); changed(); });

export async function loadViews() {
  if (loaded) return;
  if (AWAY) { loaded = true; return; }   // drafts stay on this device
  const { views } = await api("views");
  for (const [id, view] of Object.entries(views)) {
    if (view.layout && !told.has(id)) layouts[id] = view.layout;
    if (view.draft !== undefined && !unsaved.has(id)) drafts[id] = view.draft;
    if (view.tags && !unsaved.has(id)) tags[id] = view.tags;
  }
  // Drafts written before the server kept them.
  for (const id of Object.keys(drafts)) if (views[id]?.draft === undefined) unsaved.add(id);
  loaded = true;
  keep();
  sendViews();
}
function keep() { save("drafts", drafts); save("draftTags", tags); save("unsaved", [...unsaved]); }
function later() { clearTimeout(timer); timer = setTimeout(sendViews, 400); }

export const draftOf = (id) => drafts[id] || "";
export function setDraft(id, text) {
  if (draftOf(id) === text) return;
  drafts[id] = text;
  unsaved.add(id);
  keep();
  later();
}
// What is tagged in the message being written.
const NONE = [];
export const tagsOf = (id) => tags[id] || NONE;
export function setTags(id, next) {
  if (!next.length && !tagsOf(id).length) return;
  tags[id] = next;
  unsaved.add(id);
  keep();
  later();
}
// The flow that the message being written starts: {id, instead}, or nothing. Only this browser knows it.
export const flowOf = (id) => starts[id] || null;
export function setFlow(id, next) { if (next) starts[id] = next; else delete starts[id]; save("draftFlows", starts); }
export const layoutOf = (id) => layouts[id] || { wide: false, panes: [] };
// For a window that has just opened. The server may not have the latest yet.
export const tellLayout = (id) => { if (layouts[id]) tell("layout", { id, layout: layouts[id] }); };
export function setLayout(id, layout) { layouts[id] = layout; moved.add(id); later(); tell("layout", { id, layout }); }
export function forgetView(id) { delete drafts[id]; delete tags[id]; delete layouts[id]; setFlow(id, null); unsaved.delete(id); moved.delete(id); keep(); }

// Sends what changed. What can't be sent stays marked, and goes with a later try.
export async function sendViews(leaving = false) {
  if (AWAY || !loaded || (sending && !leaving)) return;
  sending = true;
  try {
    await Promise.all([...new Set([...unsaved, ...moved])].map(async (id) => {
      const draft = unsaved.has(id) ? draftOf(id) : undefined, tagged = unsaved.has(id) ? tagsOf(id) : undefined, layout = moved.has(id) ? layouts[id] : undefined;
      try {
        await api(`views/${id}`, { draft, tags: tagged, layout }, { keepalive: leaving });
      } catch (error) {
        if (error.status === 400 || error.status === 404) forgetView(id);   // the chat is gone
        return;
      }
      if (draft !== undefined && draft === draftOf(id) && tagged === tagsOf(id)) unsaved.delete(id);
      if (layout && layout === layouts[id]) moved.delete(id);
    }));
    keep();
  } finally { sending = false; }
}
addEventListener("pagehide", () => { sendViews(true); });
