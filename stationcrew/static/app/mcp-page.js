// Tools from outside that agents can use, for each provider.
import { t, el, icon, api } from "./util.js";
import { field, input, area, select, flip, action, line, lister, group, nothing, editor } from "./form.js";
import { NAMES } from "./models.js";
import { ask } from "./dialog.js";
import { toast } from "./toast.js";

let status = {};   // what each server answered at the last check
export function mcpPage({ changed, reload }) {
  const list = el("div", { class: "page" }), node = el("div", { class: "fill" }, list), show = lister(list);
  let servers = [], open = null, loaded = false, checking = false, turn = 0;
  const act = async (work) => { try { await work(); } catch (error) { toast(error.message); } turn += 1; await reload(); };
  async function check() {
    if (checking) return;
    checking = true;
    draw();
    try { const got = await api("mcp/check", {}); status = got.status; toast(got.errors.join(" ") || t("mcp.checked")); } catch (error) { toast(error.message); }
    checking = false;
    draw();
  }
  function add() {
    const name = input({ required: true, maxlength: 50, pattern: "[A-Za-z0-9][A-Za-z0-9_\\-]*", title: t("mcp.nameRule") }), kind = select([["url", t("mcp.web")], ["command", t("mcp.command")]], "url", { onchange: draw });
    const address = input({ maxlength: 2000, inputmode: "url", placeholder: "https://mcp.example.com/mcp", spellcheck: "false" }), command = input({ maxlength: 4000, placeholder: "npx -y @example/mcp-server", spellcheck: "false" }), fields = area("", { rows: 3, spellcheck: "false", autocomplete: "off" });
    const one = field(t("mcp.web"), address), two = field(t("mcp.command"), command), three = field(" ", fields);
    const boxes = Object.entries(NAMES).map(([id, label], i) => el("label", { class: "row" }, el("input", { type: "checkbox", value: id, checked: !i }), label));
    const web = () => kind.value === "url", picked = () => boxes.map((box) => box.firstChild).filter((box) => box.checked).map((box) => box.value);
    function draw() {
      one.hidden = !web(); two.hidden = web();
      address.required = web(); command.required = !web();
      three.querySelector("label").textContent = t(web() ? "mcp.headers" : "mcp.variables");
      fields.placeholder = web() ? "Authorization: Bearer your-key" : "API_KEY=your-key";
    }
    draw();
    open = { title: t("mcp.add"), ...editor([
      el("div", { class: "pair" }, field(t("agent.name"), name), field(t("mcp.through"), kind)), one, two, three,
      el("div", { class: "f", role: "group", "aria-label": t("mcp.to") }, el("b", { "aria-hidden": "true" }, t("mcp.to")), el("div", { class: "row wrap ticks-row" }, ...boxes)), el("p", { class: "mute" }, t("mcp.note")),
    ], { isNew: true, values: () => [name.value, address.value, command.value, fields.value], save: async () => {
      const pairs = {};
      for (const text of fields.value.split("\n").map((part) => part.trim()).filter(Boolean)) {
        const cut = text.indexOf(web() ? ":" : "=");
        if (cut < 1) throw new Error(t(web() ? "mcp.headerRule" : "mcp.variableRule"));
        pairs[text.slice(0, cut).trim()] = text.slice(cut + 1).trim();
      }
      const got = await api("mcp", { name: name.value.trim(), runtimes: picked(), url: web() ? address.value : "", command: web() ? "" : command.value, fields: pairs });
      const bad = Object.entries(got.failed).map(([id, text]) => `${NAMES[id]}: ${text}`).join(" ");
      toast(bad ? `${t("mcp.addedTo", { providers: got.added.map((id) => NAMES[id]).join(", ") })} ${bad}` : t("mcp.added"));
      close();
      reload();
    } }) };
    node.replaceChildren(open.node);
    changed();
    name.focus();
  }
  function close() { open = null; node.replaceChildren(list); changed(); }
  async function remove(server) {
    const values = { name: server.name, provider: NAMES[server.runtime] };
    if (await ask({ title: t("mcp.removeTitle", values), body: t("mcp.removeBody", values), yes: t("mcp.remove"), bad: true }) !== null) act(async () => { await api("mcp/remove", { id: server.id }); toast(t("toast.deleted", values)); });
  }
  const signIn = (server) => act(async () => { await api("mcp/sign-in", { id: server.id }); toast(t("mcp.signing")); });
  function row(server) {
    const said = server.off_in_cli ? t("mcp.offThere", { provider: NAMES[server.runtime] }) : status[server.id] || "", label = `${server.name}, ${NAMES[server.runtime]}`;
    const toggle = flip(label, server.on, (on) => act(async () => { await api("mcp/switch", { id: server.id, on }); }), { "data-key": `${server.id} on`, disabled: !server.switchable, title: server.switchable ? null : t("mcp.fixed") });
    return line({ id: server.id, mark: icon("server"), name: server.name, about: [server.source, server.about, said].filter(Boolean).join(" · "), extra: [
      /auth|login|sign/i.test(said) ? el("button", { type: "button", class: "tb small", "data-key": `${server.id} sign`, onclick: () => signIn(server) }, t("sign.in")) : null, toggle,
    ], menu: server.removable ? () => [{ icon: "trash-2", label: t("mcp.remove"), bad: true, run: () => remove(server) }] : null });
  }
  function draw() {
    test.disabled = checking;
    if (loaded) show(JSON.stringify([servers, status, turn]), () => [el("p", { class: "mute pad" }, t("mcp.about")), ...Object.entries(NAMES).flatMap(([id, label]) => {
      const some = servers.filter((server) => server.runtime === id);
      return [group(label, some.length), some.length ? el("ul", {}, ...some.map(row)) : nothing(t("mcp.none"))];
    })]);
  }
  const plus = action("plus", t("mcp.add"), add, true), test = action("refresh-cw", t("mcp.check"), check);
  return {
    node, title: () => open?.title || "", actions: () => open ? [open.button] : [test, plus], dirty: () => !!open?.dirty(), back: close,
    failed: (text) => { if (!loaded) list.replaceChildren(nothing(text)); },
    async load() { servers = (await api("mcp")).servers; loaded = true; draw(); },
  };
}
