// All saved flows: what each does as a picture, and starting, changing, copying and deleting them.
import { t, el, icon } from "./util.js";
import { action, line, lister, group, nothing } from "./form.js";
import { flowsNow, removedFlows, loadFlows, changeFlow, onFlows } from "./flow-book.js";
import { flowPicture } from "./flow-steps.js";
import { needsText, joinsText, sentence } from "./flow-plan.js";
import { loadWorkers } from "./worker-book.js";
import { ask } from "./dialog.js";
import { toast } from "./toast.js";

// toFlow(choice) puts a flow into the message box: to start it, or to say what a new or changed one should do. go(tab, item) opens another page.
export function flowsPage({ changed, toFlow, go: goTo }) {
  const list = el("div", { class: "page" }), node = el("div", { class: "fill" }, list), show = lister(list);
  let open = "", drawn = "";   // open: the id of the flow on screen
  const flow = () => flowsNow()?.find((one) => one.id === open);
  const act = async (work) => { try { return await work(); } catch (error) { toast(error instanceof TypeError ? t("down.title") : error.message); return null; } };
  const start = (one) => toFlow({ id: one.id, name: one.name }), change = (one) => toFlow({ make: one.id, name: one.name });
  const make = () => toFlow({ make: "new", name: "" }), schedule = (one) => goTo("workers", { flow: one.id });

  async function rename(one) { const name = await ask({ title: t("flow.rename"), label: t("agent.name"), value: one.name, yes: t("file.save"), max: 60 }); if (name && name !== one.name) act(() => changeFlow(one.id, "rename", { name })); }
  const copy = (one) => act(async () => { const made = await changeFlow(one.id, "copy"); toast(t("flow.copied", { name: made.name })); });
  const undo = (one) => act(async () => { await changeFlow(one.id, "undo", { version: one.version }); toast(t("flow.undone")); });
  const remove = (one) => act(async () => {
    const used = (await loadWorkers()).workers.filter((worker) => worker.on && worker.flow_id === one.id).map((worker) => worker.name);
    if (used.length && await ask({ title: t("var.deleteTitle", { name: one.name }), body: t(used.length === 1 ? "worker.usesOne" : "worker.usesMany", { names: used.join(", ") }), yes: t("flow.delete"), bad: true }) === null) return;
    await changeFlow(one.id, "remove"); if (open === one.id) close(); toast(t("toast.deleted", { name: one.name }), () => restore(one));
  });
  const restore = (one) => act(() => changeFlow(one.id, "restore"));
  const menu = (one) => [
    { icon: "arrow-right", label: t("flow.go"), run: () => start(one) }, { icon: "calendar-clock", label: t("flow.schedule"), run: () => schedule(one) }, { icon: "pencil", label: t("flow.edit"), run: () => change(one) }, "-",
    { icon: "text", label: t("flow.rename"), run: () => rename(one) }, { icon: "copy", label: t("agent.copy"), run: () => copy(one) }, { icon: "reply", label: t("flow.undo"), off: !one.undo, run: () => undo(one) }, "-",
    { icon: "trash-2", label: t("flow.delete"), bad: true, run: () => remove(one) },
  ];
  const row = (one) => line({ id: one.id, mark: icon("split"), name: one.name, about: one.about, open: () => look(one.id), extra: one.example ? [el("span", { class: "tag used" }, t("flow.example"))] : [], menu: () => menu(one) });
  function look(id) { open = id; draw(); changed(); }
  function close() { open = ""; draw(); changed(); }
  function draw() {
    const one = flow(), next = JSON.stringify([open, one]);
    if (open && !one && flowsNow()) { close(); return; }
    if (next !== drawn) {
      drawn = next;
      node.replaceChildren(one ? el("div", { class: "page pad about-flow", tabindex: 0, role: "region", "aria-label": one.name }, el("p", {}, [sentence(one.about), needsText(one)].filter(Boolean).join(" ")), one.new.length ? el("p", { class: "mute" }, joinsText(one)) : null, flowPicture(one)) : list);
    }
    if (one || !flowsNow()) return;
    const flows = flowsNow(), gone = removedFlows();
    show(JSON.stringify([flows, gone]), () => [
      el("p", { class: "mute pad" }, t("flow.page")),
      flows.length ? el("ul", {}, ...flows.map(row)) : null,
      ...(gone.length ? [group(t("flow.removed"), gone.length), el("ul", {}, ...gone.map((one) => line({ id: one.id, mark: icon("split"), name: one.name, extra: [el("button", { type: "button", class: "tb small", "data-key": `${one.id} back`, onclick: () => restore(one) }, t("agent.restore"))] })))] : []),
    ]);
  }
  const stop = onFlows(() => { if (!node.isConnected && drawn) { stop(); return; } draw(); changed(); });
  const add = action("plus", t("flow.new"), make, true), go = action("arrow-right", t("flow.go"), () => start(flow()), true), edit = action("pencil", t("flow.edit"), () => change(flow())), plan = action("calendar-clock", t("flow.schedule"), () => schedule(flow()));
  return {
    node, title: () => flow()?.name || "", actions: () => flow() ? [edit, plan, go] : [add], dirty: () => false, back: close,
    failed: (text) => { if (!flowsNow()) list.replaceChildren(nothing(text)); },
    async load() { await loadFlows(); draw(); },
  };
}
