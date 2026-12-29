// Open panes and unsent messages. The server keeps them; this browser holds a copy for when it can't be reached.
import { api, load, save } from "./util.js";

const drafts = load("drafts") || {}, unsaved = new Set(load("unsaved") || []);
const layouts = {}, moved = new Set();
let loaded = false, timer = 0, sending = false;

export async function loadViews() {
  if (loaded) return;
  const { views } = await api("views");
  for (const [id, view] of Object.entries(views)) {
    if (view.layout) layouts[id] = view.layout;
    if (view.draft !== undefined && !unsaved.has(id)) drafts[id] = view.draft;
  }
  // Drafts written before the server kept them.
  for (const id of Object.keys(drafts)) if (views[id]?.draft === undefined) unsaved.add(id);
  loaded = true;
  keep();
  sendViews();
}
function keep() { save("drafts", drafts); save("unsaved", [...unsaved]); }
function later() { clearTimeout(timer); timer = setTimeout(sendViews, 400); }

export const draftOf = (id) => drafts[id] || "";
export function setDraft(id, text) {
  if (draftOf(id) === text) return;
  drafts[id] = text;
  unsaved.add(id);
  keep();
  later();
}
export const layoutOf = (id) => layouts[id] || { wide: false, panes: [] };
export function setLayout(id, layout) { layouts[id] = layout; moved.add(id); later(); }
export function forgetView(id) { delete drafts[id]; delete layouts[id]; unsaved.delete(id); moved.delete(id); keep(); }

// Sends what changed. What can't be sent stays marked, and goes with a later try.
export async function sendViews(leaving = false) {
  if (!loaded || (sending && !leaving)) return;
  sending = true;
  try {
    await Promise.all([...new Set([...unsaved, ...moved])].map(async (id) => {
      const draft = unsaved.has(id) ? draftOf(id) : undefined, layout = moved.has(id) ? layouts[id] : undefined;
      try {
        await api(`views/${id}`, { draft, layout }, { keepalive: leaving });
      } catch (error) {
        if (error.status === 400 || error.status === 404) forgetView(id);   // the chat is gone
        return;
      }
      if (draft !== undefined && draft === draftOf(id)) unsaved.delete(id);
      if (layout && layout === layouts[id]) moved.delete(id);
    }));
    keep();
  } finally { sending = false; }
}
addEventListener("pagehide", () => { sendViews(true); });
