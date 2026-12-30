// Messages between the windows of stationcrew in this browser. A window never hears its own.
let channel = null;
const ears = new Map();
try { channel = new BroadcastChannel("stationcrew"); } catch { /* each window then keeps up with the server on its own */ }
channel?.addEventListener("message", (e) => { for (const run of ears.get(e.data.kind) || []) run(e.data); });
export const tell = (kind, data = {}) => { channel?.postMessage({ kind, ...data }); };
export const hear = (kind, run) => { ears.set(kind, [...(ears.get(kind) || []), run]); };
// Something in this browser's storage was changed by another window. "" when all of it is gone.
export const hearStorage = (key, run) => { addEventListener("storage", (e) => { if (e.key === null || e.key === "stationcrew." + key) run(); }); };
