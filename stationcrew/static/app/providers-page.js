// The programs agents run on: installed, signed in, and the one thing to do when not.
import { t, el, icon, iconButton, api, copy } from "./util.js";
import { action, line, lister, group, nothing } from "./form.js";
import { loadModels } from "./models.js";
import { sheet } from "./dialog.js";
import { showStatus } from "./status.js";
import { toast } from "./toast.js";

const WAIT = 5 * 60 * 1000;   // how long a sign-in in the browser is waited for
let last = null;   // shown at once when the page opens again, while it checks

export const commandBox = (command) => el("div", { class: "cmd" }, el("code", {}, command), iconButton("copy", t("down.copy"), async () => toast(t(await copy(command) ? "toast.copied" : "toast.noCopy"))));
export function providersPage() {
  const list = el("div", { class: "page" }), node = el("div", { class: "fill" }, list), show = lister(list), waiting = new Map();
  let providers = last, checking = new Set(), failed = "";
  const waits = (id) => waiting.get(id) > Date.now();
  function keep(found) {
    const before = providers?.find((item) => item.id === found.id);
    providers = providers.map((item) => item.id === found.id ? found : item);
    last = providers;
    if (found.state === "ready") { if (waits(found.id)) toast(t("say.provReady", { provider: found.name })); waiting.delete(found.id); }
    if (before?.state !== found.state) loadModels(() => {});
  }
  async function check(id) {
    if (checking.has(id)) return;
    checking.add(id);
    draw();
    try { keep((await api(`providers/${id}`)).provider); } catch (error) { toast(error.message); } finally { checking.delete(id); draw(); }
  }
  async function checkAll() {
    if (checking.has("all")) return;
    checking.add("all");
    draw();
    try { const got = (await api("providers")).providers; if (!providers) providers = got; got.forEach(keep); failed = ""; } catch (error) { failed = error.message; } finally { checking.delete("all"); draw(); }
  }
  async function signIn(item) {
    try {
      const got = await api(`providers/${item.id}/sign-in`, {});
      waiting.set(item.id, Date.now() + WAIT);
      if (got.opened) toast(t("say.signin")); else sheet(t("sign.in"), el("div", { class: "f" }, el("p", {}, t("prov.installBody")), commandBox(got.command)));
      draw();
    } catch (error) { toast(error.message); }
  }
  const install = (item) => sheet(t("prov.installTitle", { provider: item.name }), el("div", { class: "f" },
    ...(item.install ? [el("p", {}, t("prov.installBody")), commandBox(item.install)] : [el("p", {}, t("prov.installWeb", { provider: item.name }))]),
    el("p", {}, el("a", { class: "link", href: item.link, target: "_blank", rel: "noopener noreferrer" }, t("prov.site", { provider: item.name })))));
  function row(item) {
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
  function draw() {
    if (!providers) { list.replaceChildren(nothing(failed || t("prov.checking"))); return; }
    show(JSON.stringify([providers, [...checking], providers.map((item) => waits(item.id))]), () => [["prov.need", "sign"], ["prov.ready", "ready"], ["prov.none", "none"]].flatMap(([label, state]) => {
      const some = providers.filter((item) => item.state === state);
      return some.length ? [group(t(label), some.length), el("ul", {}, ...some.map(row))] : [];
    }));
  }
  const all = action("refresh-cw", t("prov.checkAll"), checkAll);
  let first = true;
  return {
    node, title: () => "", actions: () => [all], dirty: () => false, back() {}, failed() {},
    // Checking starts each provider's program, so it repeats only while someone is signing in.
    async load() {
      if (first) { first = false; draw(); await checkAll(); return; }
      await Promise.all((providers || []).filter((item) => item.state === "sign" && waits(item.id)).map((item) => check(item.id)));
      draw();
    },
  };
}
