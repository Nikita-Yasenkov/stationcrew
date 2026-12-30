// The user's other devices: whether they may connect, pairing a new one, and signing one out.
import { t, el, icon, api, setAttr, setText } from "./util.js";
import { flipField, field, input, action, line, lister, nothing } from "./form.js";
import { ask } from "./dialog.js";
import { toast } from "./toast.js";

const when = (iso) => new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const said = (error) => error instanceof TypeError ? t("down.title") : error.message;

// The code for a new device. It closes by itself when the device is there.
function pairing(known, done) {
  const picture = el("img", { class: "qr", alt: t("dev.qr") }), code = el("b", { class: "mono code" }), left = el("p", { class: "mute" }), told = el("p", { class: "bad", role: "alert" });
  const again = el("button", { type: "button", class: "tb pri", hidden: true, onclick: make }, t("dev.newCode"));
  const shown = el("div", { class: "pairing" }, picture, code);
  const box = el("dialog", { class: "dlg", "aria-labelledby": "dialog-title", onclose: () => { clearInterval(timer); box.remove(); api("outside/code/drop", {}).catch(() => {}); done(); } },
    el("form", { method: "dialog" }, el("h2", { id: "dialog-title" }, t("dev.add")), el("p", {}, t("dev.scan")), shown, left, told,
      el("div", { class: "row end" }, again, el("button", { class: "tb", autofocus: true }, t("pane.close")))));
  let end = 0, asking = false;
  function over(text) {
    end = 0;
    shown.hidden = left.hidden = true;
    again.hidden = false;
    setText(told, text);
  }
  async function make() {
    again.disabled = true;
    try {
      const got = await api("outside/code", {});
      picture.src = got.picture;
      setText(code, got.code);
      setText(told, "");
      shown.hidden = left.hidden = false;
      again.hidden = true;
      end = Date.now() + got.seconds * 1000;
      count();
    } catch (error) { over(said(error)); }
    again.disabled = false;
  }
  function count() { const s = Math.max(0, Math.ceil((end - Date.now()) / 1000)); setText(left, t("dev.left", { time: `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` })); }
  const timer = setInterval(async () => {
    if (!end) return;
    count();
    if (asking) return;
    asking = true;
    try {
      const now = await api("outside"), added = now.devices.find((item) => !known.has(item.id));
      if (added) { toast(t("toast.paired", { name: added.name })); box.close(); } else if (!now.waiting && end) over(t("dev.over"));
    } catch { /* the page itself says when the server is gone */ }
    asking = false;
  }, 1000);
  document.body.append(box);
  box.showModal();
  make();
}

export function devicesPage({ reload, changed }) {
  const sw = el("div", { class: "form" }), way = el("div"), list = el("div"), node = el("div", { class: "page" }, sw, way, list), show = lister(list), showWay = lister(way);
  let now = null, saving = false, fire = null, fireFor = "", awake = "";
  const act = async (work) => { try { await work(); } catch (error) { toast(said(error)); } await reload(); };
  async function turn(on) {
    saving = true;
    try { await api("outside", { value: on }); } catch (error) { toast(said(error)); }
    saving = false;
    await reload();
  }
  async function out(item) {
    if (await ask({ title: t("dev.outTitle", { name: item.name }), body: t("dev.outBody"), yes: t("dev.out"), bad: true }) !== null) act(async () => { await api(`outside/devices/${item.id}`, {}, { method: "DELETE" }); toast(t("toast.signedOut", { name: item.name })); });
  }
  const row = (item) => line({ id: item.id, mark: icon("smartphone"), name: item.name, about: [item.live ? t("dev.live") : t("dev.seen", { at: when(item.seen) }), item.told ? t("push.on") : ""].filter(Boolean).join(" · "),
    extra: [el("button", { type: "button", class: "tb", "data-key": `${item.id} out`, "aria-label": t("dev.outOf", { name: item.name }), onclick: () => out(item) }, t("dev.out"))] });

  // The form stays as it is while the page is read again, so nothing typed is lost.
  const name = input({ required: true, maxlength: 100, spellcheck: "false", autocapitalize: "off", class: "in mono" }), token = input({ type: "password", required: true, maxlength: 200, autocomplete: "off", spellcheck: "false", class: "in mono" });
  const wrong = el("p", { class: "bad", role: "alert" }), step = el("p", { class: "mute", role: "status" }), go = el("button", { type: "submit", class: "tb pri" }, t("dev.connect"));
  const [before, after] = t("dev.terms", { terms: "\n" }).split("\n");
  const setup = el("form", { class: "form", onsubmit: async (e) => {
    e.preventDefault();
    setText(wrong, "");
    go.disabled = true;
    try { await api("outside/name", { name: name.value, token: token.value }); token.value = ""; toast(t("toast.connected")); } catch (error) { setText(wrong, said(error)); }
    go.disabled = false;
    await reload();
  } }, el("div", { class: "f" }, el("b", {}, t("dev.way")), el("p", { class: "mute" }, t("dev.wayText"))),
    el("ol", { class: "ways" }, ...["dev.step1", "dev.step2", "dev.step3"].map((key) => el("li", {}, t(key)))),
    field(t("dev.name"), name, t("dev.nameNote")), field(t("dev.token"), token, t("dev.tokenNote")),
    el("p", { class: "mute" }, before, el("a", { href: "https://letsencrypt.org/repository/", target: "_blank", rel: "noreferrer" }, t("dev.termsLink")), after), wrong, step, el("div", {}, go));

  async function change() {
    if (await ask({ title: t("dev.changeTitle"), body: t("dev.changeBody"), yes: t("dev.change"), bad: true }) !== null) act(() => api("outside/name", {}, { method: "DELETE" }));
  }
  async function allow(e) {
    e.currentTarget.disabled = true;
    try { fire = await api("outside/firewall", {}); toast(t("toast.rule")); } catch (error) { toast(said(error)); }
    draw(true);
  }
  async function unwall(e) {
    e.currentTarget.disabled = true;
    try { fire = await api("outside/firewall", {}, { method: "DELETE" }); toast(t("toast.unruled")); } catch (error) { toast(said(error)); }
    draw(true);
  }
  // The rule outlives the access it was made for.
  const leftover = () => fire?.left ? el("div", { class: "pad" }, el("p", {}, t("dev.fireLeft")), el("div", { class: "row wrap" }, el("button", { type: "button", class: "tb", onclick: unwall, "data-key": "unrule" }, t("dev.fireRemove")), el("span", { class: "mute" }, t("dev.fireNote")))) : null;
  function wall() {
    if (!fire || fire.there) return null;
    if (!fire.needed) return el("p", { class: "mute pad" }, t("dev.fireOther", { port: now.port }));
    return el("div", { class: "form" }, el("div", { class: "f" }, el("b", {}, t("dev.fire")), el("p", {}, t("dev.fireText")), el("pre", { class: "mono rule" }, fire.command),
      el("div", { class: "row wrap" }, el("button", { type: "button", class: "tb pri", onclick: allow, "data-key": "rule" }, t("dev.fireAdd")), el("span", { class: "mute" }, t("dev.fireNote")))));
  }
  // Asleep, the computer answers nobody.
  const stay = () => awake === "devices" ? el("p", { class: "mute pad" }, t("awake.on")) : el("div", { class: "pad" }, el("p", {}, t("awake.risk")), el("button", { type: "button", class: "tb", "data-key": "awake", onclick: () => act(() => api("awake", { mode: "devices" })) }, t("awake.keep")));
  const ready = () => now?.open && now.name;
  const plus = action("plus", t("dev.add"), () => pairing(new Set(now.devices.map((item) => item.id)), reload), true);
  let round = 0;
  function draw(again) {
    if (again) round += 1;
    showWay(JSON.stringify([now.on, now.name, now.address, now.problem, now.renewal, now.until, now.port, fire, awake, round]), () => !now.on ? [el("p", { class: "mute pad" }, t("dev.offNote")), leftover()] : !now.name ? [leftover(), setup] : [
      now.problem ? el("p", { class: "bad pad", role: "status" }, t({ network: "dev.network", port: "dev.port", certificate: "dev.certificate" }[now.problem], { ip: now.ip, port: now.port })) : null,
      now.renewal ? el("p", { class: "bad pad" }, t("dev.renewal", { why: now.renewal })) : null,
      el("div", { class: "pad" }, el("p", {}, t("dev.address", { address: now.address })), now.until ? el("p", { class: "mute" }, t("dev.until", { at: when(now.until) })) : null, el("button", { type: "button", class: "tb", onclick: change, "data-key": "change" }, t("dev.change"))),
      wall(), stay(),
    ]);
    setText(step, { name: t("dev.stepName"), certificate: t("dev.stepCertificate") }[now.step] || "");
    show(JSON.stringify([now.devices, ready(), now.on]), () => [now.devices.length ? el("ul", {}, ...now.devices.map(row)) : ready() ? nothing(t("dev.none")) : null, el("p", { class: "mute pad" }, t("dev.risk"))]);
  }
  return {
    node, title: () => "", actions: () => ready() ? [plus] : [], dirty: () => false, back() {}, failed: (text) => { if (!now) list.replaceChildren(nothing(text)); },
    async load() {
      const [got, { mode }] = await Promise.all([api("outside"), api("awake")]);
      if (saving) return;
      now = got;
      awake = mode;
      if (!sw.firstChild) sw.append(flipField(t("dev.on"), t("dev.onNote"), now.on, turn)); else setAttr(sw.querySelector(".sw"), "aria-checked", String(now.on));
      draw();
      // Asking Windows takes a second, so only once for each address.
      const wanted = ready() ? now.address : now.on && now.name ? "" : "unused";
      if (wanted === fireFor) return;
      fireFor = wanted;
      fire = null;
      if (wanted) api("outside/firewall").then((found) => { if (fireFor === wanted) { fire = found; draw(); changed(); } }).catch(() => { fireFor = ""; });
    },
  };
}
