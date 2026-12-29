// The agents a chat can use: their role, provider, model and instructions.
import { t, el, icon, api, agentName } from "./util.js";
import { field, input, area, select, flipField, action, line, lister, group, nothing, editor } from "./form.js";
import { NAMES, offerOf, labelOf, effortsOf, effortName, setPresets } from "./models.js";
import { form } from "./dialog.js";
import { toast } from "./toast.js";
import { showStatus } from "./status.js";

const OTHER = "+";   // "Another model…", for a full name typed by hand

// Provider, model and effort. What can be picked depends on the one before.
function modelFields(agent) {
  let runtime = agent.runtime, model = agent.model || "", effort = agent.effort || "", typing = false;
  const node = el("div", { class: "pair" });
  const standard = (value) => value ? t("chat.defaultIs", { value }) : t("chat.default");
  function draw(focus) {
    const offer = offerOf(runtime), models = offer?.models || [], usual = offer?.default, levels = effortsOf(runtime, model);
    if (effort && levels.length && !levels.includes(effort)) effort = "";
    const provider = select(Object.entries(NAMES).map(([id, name]) => [id, offerOf(id)?.available === false ? `${name} (${t("prov.noneOne")})` : name]), runtime, { onchange: () => { runtime = provider.value; model = effort = ""; typing = false; draw("provider"); } });
    const none = standard(usual && usual !== "default" ? labelOf(runtime, usual) : "");
    let picker, names = null;
    // Cursor has hundreds, so its list filters while typing.
    if (typing || models.length > 40) {
      names = el("datalist", { id: "agent-models" }, ...models.map((item) => el("option", { value: item.id }, item.label)));
      picker = input({ value: model, placeholder: none, maxlength: 100, list: names.id, oninput: () => { model = picker.value.trim(); } });
    } else {
      const known = model && !models.some((item) => item.id === model) ? [...models, { id: model, label: model }] : models;
      picker = select([["", none], ...known.map((item) => [item.id, item.label]), [OTHER, t("agent.otherModel")]], model, { onchange: () => { typing = picker.value === OTHER; model = typing ? "" : picker.value; draw("model"); } });
    }
    const level = levels.length ? select([["", t("chat.default")], ...levels.map((item) => [item, effortName(item)])], effort, { onchange: () => { effort = level.value; } }) : null;
    node.replaceChildren(field(t("agent.provider"), provider), field(t("agent.modelLabel"), picker), ...(level ? [field(t("agent.effort"), level)] : []), ...(names ? [names] : []));
    if (focus) (focus === "provider" ? provider : picker).focus();
  }
  draw();
  return { node, get: () => ({ runtime, model, effort }) };
}

export function agentsPage({ changed, reload }) {
  const list = el("div", { class: "page" }), node = el("div", { class: "fill" }, list), show = lister(list);
  let agents = [], removed = [], open = null, loaded = false;   // open: the form on screen
  const act = async (work) => { try { await work(); await reload(); } catch (error) { toast(error.message); } };

  function edit(agent, isNew) {
    let parallel = !!agent.parallel;
    const name = input({ value: agent.name, required: true, maxlength: 32, pattern: "[A-Za-z][A-Za-z0-9_\\-]*", title: t("agent.nameRule"), disabled: !isNew });
    const role = input({ value: agent.role, required: true, maxlength: 80, readonly: agent.master }), text = area(agent.instructions, { rows: 12 }), model = modelFields(agent);
    const values = () => ({ ...model.get(), role: role.value.trim(), instructions: text.value.trim(), parallel });
    const before = values(), store = (id, body) => api(`presets/${encodeURIComponent(id)}`, body);
    open = { title: isNew ? t("team.newAgent") : agentName(agent.name), ...editor([
      el("div", { class: "pair" }, field(t("agent.name"), name), field(t("agent.role"), role)), model.node,
      agent.master ? null : flipField(t("agent.parallel"), t("agent.parallelNote"), parallel, (on) => { parallel = on; }),
      field(t("agent.text"), text), el("p", { class: "mute" }, t("agent.note")),
    ], { isNew, values: () => [name.value, values()], save: async () => {
      if (isNew) await api("agents", { name: name.value.trim().toLowerCase(), ...values() }); else await store(agent.name, values());
      toast(t("toast.saved"), isNew ? undefined : () => act(() => store(agent.name, before)));
      close();
      reload();
    } }) };
    node.replaceChildren(open.node);
    changed();
    (isNew ? name : role).focus();
  }
  function close() { open = null; node.replaceChildren(list); changed(); }
  function copyOf(agent) {
    const base = agent.name.replace(/-\d+$/, "").slice(0, 28), used = new Set([...agents, ...removed].map((item) => item.name));
    let n = 2;
    while (used.has(`${base}-${n}`)) n += 1;
    edit({ ...agent, name: `${base}-${n}`, master: false }, true);
  }
  const remove = (agent) => act(async () => {
    await api(`presets/${encodeURIComponent(agent.name)}/remove`, { value: true });
    toast(t("toast.deleted", { name: agentName(agent.name) }), () => restore(agent));
  });
  const restore = (agent) => act(() => api(`presets/${encodeURIComponent(agent.name)}/remove`, { value: false }));
  async function bringIn() {
    let files;
    try { files = (await api("agent-files")).files; } catch (error) { toast(error.message); return; }
    const rows = files.map((file) => el("label", { class: "tick" }, el("input", { type: "checkbox", value: file.id, checked: !file.exists, disabled: file.exists }),
      el("span", {}, el("b", {}, agentName(file.name)), el("span", { class: "mute" }, [file.exists ? t("agent.exists") : "", file.role, file.group, file.limited ? t("agent.limited") : ""].filter(Boolean).join(" · ")))));
    const body = el("div", { class: "ticks" }, ...(rows.length ? rows : [t("agent.noFiles")]));
    if (!await form({ title: t("agent.importTitle"), body: [el("p", { class: "mute" }, t("agent.importNote")), body], yes: t("agent.import"), off: !files.some((file) => !file.exists) })) return;
    const ids = [...body.querySelectorAll("input:checked:not(:disabled)")].map((box) => box.value);
    if (ids.length) act(async () => { const got = await api("agent-files/import", { ids }); toast([got.added.length ? t("agent.imported", { names: got.added.map(agentName).join(", ") }) : "", ...got.failed].filter(Boolean).join(" ")); });
  }
  function row(agent) {
    const model = agent.model ? labelOf(agent.runtime, agent.model) : "", extra = [];
    if (offerOf(agent.runtime)?.available === false) { const mark = el("span", { role: "img" }); showStatus(mark, "fail"); mark.title = `${NAMES[agent.runtime]}: ${t("prov.noneOne")}`; mark.setAttribute("aria-label", mark.title); extra.push(mark); }
    extra.push(el("span", { class: "tag used" }, icon("cpu"), `${NAMES[agent.runtime]} ${model}`.trim()));
    if (agent.effort) extra.push(el("span", { class: "tag used", title: t("agent.effort") }, icon("gauge"), effortName(agent.effort)));
    if (agent.parallel) extra.push(el("span", { class: "tag", role: "img", "aria-label": t("agent.parallel"), title: t("agent.parallel") }, icon("git-fork")));
    return line({ id: agent.name, mark: icon(agent.master ? "crown" : "bot"), name: agentName(agent.name), about: agent.role, open: () => edit(agent), extra, menu: () => [
      { icon: "pencil", label: t("agent.edit"), run: () => edit(agent) }, { icon: "copy", label: t("agent.copy"), run: () => copyOf(agent) }, "-",
      { icon: "trash-2", label: t("agent.delete"), bad: true, off: agent.master, run: () => remove(agent) },
    ] });
  }
  const add = action("plus", t("team.newAgent"), () => edit({ name: "", role: "", runtime: agents.find((agent) => agent.master)?.runtime || "claude", instructions: "" }, true), true);
  const files = action("file", t("agent.import"), bringIn);
  function draw() {
    if (loaded) show(JSON.stringify([agents, removed, Object.keys(NAMES).map((id) => [offerOf(id)?.available, offerOf(id)?.models.length])]), () => [
      el("ul", {}, ...agents.map(row)),
      ...(removed.length ? [group(t("agent.removed"), removed.length), el("ul", {}, ...removed.map((agent) => line({ id: agent.name, mark: icon("bot"), name: agentName(agent.name), about: agent.role, extra: [el("button", { type: "button", class: "tb small", "data-key": `${agent.name} back`, onclick: () => restore(agent) }, t("agent.restore"))] })))] : []),
    ]);
  }
  return {
    node, title: () => open?.title || "", actions: () => open ? [open.button] : [files, add], dirty: () => !!open?.dirty(), back: close,
    failed: (text) => { if (!loaded) list.replaceChildren(nothing(text)); },
    async load() {
      const data = await api("presets");
      agents = data.presets.toSorted((a, b) => b.master - a.master);
      removed = data.removed;
      loaded = true;
      setPresets(data);
      draw();
    },
  };
}
