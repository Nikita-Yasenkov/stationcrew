// What this computer can do with the user's voice, and the download it needs. Shared by every microphone button and by Settings.
import { t, api } from "./util.js";
import { ask } from "./dialog.js";
import { toast } from "./toast.js";
import { tell, hear } from "./link.js";

let now = null, timer = 0, asked = false;
const ears = new Set();
export const voice = () => now;
export const onVoice = (run) => { ears.add(run); return () => ears.delete(run); };
export const mb = (bytes) => Math.max(1, Math.round(bytes / 1e6));

const PROBLEMS = {
  net: "voice.net", server: "voice.server", space: "voice.space", damaged: "voice.damaged", disk: "voice.disk", busy: "voice.busy",
  system: "voice.system", python: "voice.python",
};
export const problemText = ({ state, why, error }) => state === "unsupported" ? t(PROBLEMS[why]) : error ? t(PROBLEMS[error] || "voice.disk") : "";

function set(next) {
  const before = now;
  now = next;
  clearTimeout(timer);
  if (next.state === "loading") timer = setTimeout(look, 500);
  if (asked && before?.state === "loading" && next.state !== "loading") {
    asked = false;
    if (next.state === "ready") toast(t("voice.done")); else if (next.error) toast(problemText(next));
  }
  for (const run of ears) run(next);
  return next;
}
export async function look() {
  try { return set(await api("voice")); } catch { if (now?.state === "loading") timer = setTimeout(look, 2000); return now; }
}
async function act(path, body = {}) {
  let next;
  try { next = await api(path, body); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); if (now) set(now); return now; }
  tell("voice");
  return set(next);
}
export const install = () => { asked = true; return act("voice/install"); };
export const cancel = () => { asked = false; return act("voice/cancel"); };
export const remove = () => act("voice/remove");
export const turn = (value) => act("voice", { value });
hear("voice", look);

// Before listening: true when it can start. Otherwise the user hears why, or is asked for the download.
export async function prepared() {
  const next = await look();
  if (!next) { toast(t("down.title")); return false; }
  if (next.state === "ready") return true;
  if (next.state === "unsupported") toast(problemText(next));
  else if (next.state === "loading") toast(t("voice.wait", { part: share(next) }));
  else if (await ask({ title: t("voice.askTitle"), body: t("voice.askBody", { size: mb(next.size) }), yes: t("voice.get") }) !== null) {
    const after = await install();
    if (after?.state === "loading") toast(t("voice.coming")); else if (after?.error) toast(problemText(after));
  }
  return false;
}
export const share = ({ got = 0, size }) => Math.floor(got * 100 / (size || 1));
