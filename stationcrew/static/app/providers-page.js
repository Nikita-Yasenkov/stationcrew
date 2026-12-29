// The programs agents run on: installed, signed in, and the one thing to do when not.
import { t, el } from "./util.js";
import { action, lister, group, nothing } from "./form.js";
import { known, problem, watch, stamp, checkAll, poll, row } from "./providers.js";

export function providersPage() {
  const list = el("div", { class: "page" }), node = el("div", { class: "fill" }, list), show = lister(list);
  const all = action("refresh-cw", t("prov.checkAll"), checkAll);
  let first = true;
  function draw() {
    const providers = known();
    if (!providers) { list.replaceChildren(nothing(problem() || t("prov.checking"))); return; }
    show(stamp(), () => [["prov.need", "sign"], ["prov.ready", "ready"], ["prov.none", "none"]].flatMap(([label, state]) => {
      const some = providers.filter((item) => item.state === state);
      return some.length ? [group(t(label), some.length), el("ul", {}, ...some.map(row))] : [];
    }));
  }
  watch("page", draw);
  return {
    node, title: () => "", actions: () => [all], dirty: () => false, back() {}, failed() {},
    async load() {
      if (first) { first = false; draw(); await checkAll(); } else await poll();
    },
  };
}
