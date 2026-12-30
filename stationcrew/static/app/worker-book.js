// The scheduled workers, as the server has them now. Kept once for the Workers page and for deleting a flow.
import { api } from "./util.js";

let book = null, asked = null;   // book: {workers, removed, rota}
const told = new Set();
// The rota looks every few seconds. That alone is no news.
const lasting = (all) => all && JSON.stringify({ ...all, rota: [all.rota.here, all.rota.late] });
const keep = (got) => { const same = lasting(book) === lasting(got); book = got; if (!same) for (const fn of [...told]) fn(); return book; };
export const loadWorkers = () => asked ||= api("workers").then(keep).finally(() => { asked = null; });
export const workersNow = () => book?.workers || null;
export const removedWorkers = () => book?.removed || [];
export const rotaNow = () => book?.rota || { here: true, late: false };
export const onWorkers = (fn) => { told.add(fn); return () => told.delete(fn); };
// what: "on", "off", "drop", "remove" or "restore".
export const changeWorker = async (id, what) => keep(await api(`workers/${encodeURIComponent(id)}/${what}`, {}));
export const workerDetail = (id) => api(`workers/${encodeURIComponent(id)}`);
// Resolves to the worker as it is now. fresh: with the flow as it is now, not the worker's own copy.
export const saveWorker = (worker, { project, group }, id = "", fresh = false) => api(id ? `workers/${encodeURIComponent(id)}` : "workers", { worker, project: project || null, group: group || "", fresh });
// Resolves to the id of the chat. draft: with the change that waits, or to try a worker that was never on.
export const startShift = async (id, draft = false) => (await api(`workers/${encodeURIComponent(id)}/start`, { draft })).chat.id;
// What saveWorker() takes, from what the server has. An empty list of days would be a mistake there.
export const written = ({ name, flow, task, days, times, date, tell }) => ({ name, flow: flow?.id, task: task || undefined, days: days.length ? days : undefined, times, date: date || undefined, tell });
