// Open panes and unsent messages. The server keeps them; this browser holds a copy for when it can't be reached.
import { api, load, save } from "./util.js";

export const NEW = "new";   // the chat that is not sent yet
const drafts = load("drafts") || {}, tags = load("draftTags") || {}, unsaved = new Set(load("unsaved") || []);
const layouts = {}, moved = new Set();
let loaded = false, timer = 0, sending = false;

export async function loadViews() {
  if (loaded) return;
  const { views } = await api("views");
  for (const [id, view] of Object.entries(views)) {
    if (view.layout) layouts[id] = view.layout;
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
export const layoutOf = (id) => layouts[id] || { wide: false, panes: [] };
export function setLayout(id, layout) { layouts[id] = layout; moved.add(id); later(); }
export function forgetView(id) { delete drafts[id]; delete tags[id]; delete layouts[id]; unsaved.delete(id); moved.delete(id); keep(); }

// Sends what changed. What can't be sent stays marked, and goes with a later try.
export async function sendViews(leaving = false) {
  if (!loaded || (sending && !leaving)) return;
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
