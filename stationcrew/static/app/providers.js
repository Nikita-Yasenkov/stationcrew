// What is known about the providers, and the one thing to do when one isn't ready. Connections and the start screens show it.
import { t, el, iconButton, api, copy } from "./util.js";
import { line } from "./form.js";
import { loadModels } from "./models.js";
import { sheet } from "./dialog.js";
import { showStatus } from "./status.js";
import { toast } from "./toast.js";

const WAIT = 5 * 60 * 1000, AGAIN = 4000;   // how long a sign-in in the browser is waited for, and how often it is checked
const checking = new Set(), waiting = new Map(), watchers = new Map();
let providers = null, failed = "", polledAt = 0;
export const waits = (id) => waiting.get(id) > Date.now();
const changed = () => { for (const draw of watchers.values()) draw(); };

export const known = () => providers;
export const problem = () => failed;
// One draw function per place. A place that is built again takes over from its older self.
export const watch = (place, draw) => { watchers.set(place, draw); return () => { if (watchers.get(place) === draw) watchers.delete(place); }; };
// Changes whenever the rows would look different.
export const stamp = () => JSON.stringify([providers, [...checking], (providers || []).map((item) => waits(item.id))]);

export const commandBox = (command) => el("div", { class: "cmd" }, el("code", {}, command), iconButton("copy", t("down.copy"), async () => toast(t(await copy(command) ? "toast.copied" : "toast.noCopy"))));

function keep(found) {
  const before = providers?.find((item) => item.id === found.id);
  providers = providers.map((item) => item.id === found.id ? found : item);
  if (found.state === "ready") { if (waits(found.id)) toast(t("say.provReady", { provider: found.name })); waiting.delete(found.id); }
  if (before?.state !== found.state) loadModels(() => {});
}
async function check(id) {
  if (checking.has(id)) return;
  checking.add(id);
  changed();
  try { keep((await api(`providers/${id}`)).provider); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); } finally { checking.delete(id); changed(); }
}
export async function checkAll() {
  if (checking.has("all")) return;
  checking.add("all");
  changed();
  try { const got = (await api("providers")).providers; if (!providers) providers = got; got.forEach(keep); failed = ""; } catch (error) { failed = error instanceof TypeError ? t("down.title") : error.message; } finally { checking.delete("all"); changed(); }
}
// Checking starts each provider's program, so it repeats only while someone is signing in.
export async function poll() {
  if (Date.now() - polledAt < AGAIN) return;
  polledAt = Date.now();
  await Promise.all((providers || []).filter((item) => item.state === "sign" && waits(item.id)).map((item) => check(item.id)));
  changed();
}
// From a card in a chat, which may be shown before the providers were ever looked at.
export async function signInTo(id) {
  if (!providers) await checkAll();
  const item = providers?.find((one) => one.id === id);
  if (!item) toast(failed);
  else if (item.state === "none") install(item);
  else { item.state = "sign"; await signIn(item); }
}
async function signIn(item) {
  try {
    const got = await api(`providers/${item.id}/sign-in`, {});
    waiting.set(item.id, Date.now() + WAIT);
    if (got.opened) toast(t("say.signin")); else sheet(t("sign.in"), el("div", { class: "f" }, el("p", {}, t("prov.installBody")), commandBox(got.command)));
    changed();
  } catch (error) { toast(error.message); }
}
const install = (item) => sheet(t("prov.installTitle", { provider: item.name }), el("div", { class: "f" },
  ...(item.install ? [el("p", {}, t("prov.installBody")), commandBox(item.install)] : [el("p", {}, t("prov.installWeb", { provider: item.name }))]),
  el("p", {}, el("a", { class: "link", href: item.link, target: "_blank", rel: "noopener noreferrer" }, t("prov.site", { provider: item.name })))));

export function row(item) {
  const busy = checking.has(item.id) || checking.has("all"), wait = item.state === "sign" && waits(item.id);
  const mark = el("span", { role: "img" }), about = wait ? t("sign.wait") : item.state === "sign" ? t("st.sign") : item.state === "none" ? t("prov.noneOne") : item.known ? t("prov.signedIn") : t("prov.unknown");
  showStatus(mark, wait ? "run" : { ready: "ok", sign: "sign", none: "idle" }[item.state]);
  for (const name of ["title", "aria-label"]) mark.setAttribute(name, about);
  const fix = (label, run) => el("button", { type: "button", class: "tb small", "data-key": `${item.id} fix`, onclick: () => run(item) }, label);
  return line({ id: item.id, mark, name: item.name, about: busy ? t("prov.checking") : about, extra: [
    item.state === "sign" ? fix(t("sign.in"), signIn) : item.state === "none" ? fix(t("prov.install"), install) : null,
    iconButton("refresh-cw", t("prov.check", { provider: item.name }), () => check(item.id), { "data-key": `${item.id} check` }),
  ] });
}
