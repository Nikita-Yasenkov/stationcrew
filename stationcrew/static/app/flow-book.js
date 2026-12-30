// The saved flows, as the server has them now. Kept once for the message box, the cards in chats and the Flows page.
import { api } from "./util.js";

let book = null, asked = null;   // book: {flows, removed}
const told = new Set();
const keep = (got) => { const same = JSON.stringify(book) === JSON.stringify(got); book = got; if (!same) for (const fn of [...told]) fn(); return book; };
export const loadFlows = () => asked ||= api("flows").then(keep).finally(() => { asked = null; });
export const flowsNow = () => book?.flows || null;
export const removedFlows = () => book?.removed || [];
export const flowById = (id) => book?.flows.find((flow) => flow.id === id) || null;
export const onFlows = (fn) => { told.add(fn); return () => told.delete(fn); };
// what: "rename", "copy", "undo", "remove" or "restore". Resolves to the flow it is about now, if there is one.
export async function changeFlow(id, what, body = {}) {
  const { id: now, ...got } = await api(`flows/${encodeURIComponent(id)}/${what}`, body);
  keep(got);
  return flowById(now);
}
