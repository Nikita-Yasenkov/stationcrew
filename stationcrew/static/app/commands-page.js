// The words the user and the master type to control the team.
import { t, el, icon, api } from "./util.js";
import { field, input, area, select, flip, flipField, action, line, lister, nothing, editor } from "./form.js";
import { ask } from "./dialog.js";
import { toast } from "./toast.js";

export function commandsPage({ changed, reload }) {
  const list = el("div", { class: "page" }), node = el("div", { class: "fill" }, list), show = lister(list);
  let commands = [], actions = [], open = null, loaded = false;
  // The whole list is saved at once, so start from what the server has now.
  async function store(edit) {
    const now = (await api("commands")).commands;
    commands = (await api("commands", { commands: edit(now) })).commands;
    draw(true);
  }
  const act = async (work) => { try { await work(); } catch (error) { toast(error.message); draw(true); } };
  function edit(command, isNew) {
    let enabled = command.enabled;
    const name = input({ value: command.name, required: true, maxlength: 32, pattern: "[A-Za-z][A-Za-z0-9_]*", title: t("cmd.nameRule"), autocapitalize: "characters", spellcheck: "false" }), usage = input({ value: command.usage }), help = area(command.help, { rows: 4 });
    const does = select(actions.map((item) => [item, item]), command.action);
    const values = () => ({ name: name.value.trim().toUpperCase(), action: does.value, usage: usage.value.trim(), help: help.value.trim(), enabled });
    open = { title: isNew ? t("team.newCommand") : command.name, ...editor([
      el("div", { class: "pair" }, field(t("agent.name"), name), field(t("cmd.does"), does)), field(t("cmd.usage"), usage, t("cmd.usageNote")), field(t("cmd.help"), help, t("cmd.helpNote")),
      flipField(t("cmd.on"), "", enabled, (on) => { enabled = on; }),
    ], { isNew, values, save: async () => {
      await store((now) => {
        if (isNew) return [...now, values()];
        if (!now.some((item) => item.name === command.name)) throw new Error(t("cmd.gone"));
        return now.map((item) => item.name === command.name ? values() : item);
      });
      toast(t("toast.saved"));
      close();
    } }) };
    node.replaceChildren(open.node);
    changed();
    name.focus();
  }
  function close() { open = null; node.replaceChildren(list); changed(); }
  const remove = (command) => act(async () => {
    const at = commands.findIndex((item) => item.name === command.name);
    await store((now) => now.filter((item) => item.name !== command.name));
    toast(t("toast.deleted", { name: command.name }), () => act(() => store((now) => now.toSpliced(at, 0, command))));
  });
  const reset = async () => { if (await ask({ title: t("cmd.resetTitle"), body: t("cmd.resetBody"), yes: t("cmd.reset"), bad: true }) !== null) act(async () => { commands = (await api("commands/reset", {})).commands; draw(); }); };
  const row = (command) => line({ id: command.name, mark: icon("square-slash"), name: command.name, about: command.help, open: () => edit(command), extra: [
    flip(command.name, command.enabled, (on) => act(() => store((now) => now.map((item) => item.name === command.name ? { ...item, enabled: on } : item))), { "data-key": `${command.name} on` }),
  ], menu: () => [{ icon: "pencil", label: t("agent.edit"), run: () => edit(command) }, "-", { icon: "trash-2", label: t("cmd.delete"), bad: true, run: () => remove(command) }] });
  let turn = 0;
  function draw(again) { if (again) turn += 1; show(`${turn} ${JSON.stringify(commands)}`, () => [el("ul", {}, ...commands.map(row))]); }
  const add = action("plus", t("team.newCommand"), () => edit({ name: "", action: actions.includes("ask") ? "ask" : actions[0], usage: "", help: "", enabled: true }, true), true), again = action("refresh-cw", t("cmd.reset"), reset);
  return {
    node, title: () => open?.title || "", actions: () => open ? [open.button] : [again, add], dirty: () => !!open?.dirty(), back: close,
    failed: (text) => { if (!loaded) list.replaceChildren(nothing(text)); },
    async load() { const data = await api("commands"); ({ commands, actions } = data); loaded = true; draw(); },
  };
}
