// The user's other devices: whether they may connect, pairing a new one, and signing one out.
import { t, el, icon, api, setAttr, setText } from "./util.js";
import { flipField, action, line, lister, nothing } from "./form.js";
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

export function devicesPage({ reload }) {
  const sw = el("div", { class: "form" }), list = el("div"), node = el("div", { class: "page" }, sw, list), show = lister(list);
  let now = null, saving = false;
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
  const row = (item) => line({ id: item.id, mark: icon("smartphone"), name: item.name, about: item.live ? t("dev.live") : t("dev.seen", { at: when(item.seen) }),
    extra: [el("button", { type: "button", class: "tb", "data-key": `${item.id} out`, "aria-label": t("dev.outOf", { name: item.name }), onclick: () => out(item) }, t("dev.out"))] });
  const ready = () => now?.open && now.address;
  const plus = action("plus", t("dev.add"), () => pairing(new Set(now.devices.map((item) => item.id)), reload), true);
  function state() {
    if (!now.on) return el("p", { class: "mute pad" }, t("dev.offNote"));
    if (now.problem) return el("p", { class: "bad pad" }, t("dev.port", { port: now.port }));
    return el("p", { class: "mute pad" }, now.address ? t("dev.address", { address: now.address }) : t("dev.noAddress"));
  }
  return {
    node, title: () => "", actions: () => ready() ? [plus] : [], dirty: () => false, back() {}, failed: (text) => { if (!now) list.replaceChildren(nothing(text)); },
    async load() {
      const got = await api("outside");
      if (saving) return;
      now = got;
      if (!sw.firstChild) sw.append(flipField(t("dev.on"), t("dev.onNote"), now.on, turn)); else setAttr(sw.querySelector(".sw"), "aria-checked", String(now.on));
      show(JSON.stringify(now), () => [state(), now.devices.length ? el("ul", {}, ...now.devices.map(row)) : ready() ? nothing(t("dev.none")) : null, el("p", { class: "mute pad" }, t("dev.risk"))]);
    },
  };
}
