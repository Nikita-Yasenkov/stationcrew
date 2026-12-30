// The browser the agents and the user share: a live picture of the page, and the user's mouse and keyboard.
import { t, el, icon, iconButton, setText, setAttr, arrange, agentName, load, save } from "./util.js";
import { toast } from "./toast.js";
import { say } from "./say.js";

const YOU = "You";   // the page the user opened, as the server calls it
const held = (e) => (e.altKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0);
const nameOf = (who) => who === YOU ? t("chat.you") : agentName(who);
// Only the page has a paste event with the text in it. It goes to the picture that has the keyboard.
document.addEventListener("paste", (e) => { const view = document.activeElement; if (view?.paste) { e.preventDefault(); view.paste(e.clipboardData.getData("text")); } });

// The agent whose waiting page the pane should show, once it is open.
let sought = "";
export const lookFor = (who) => { sought = who; };

export function webView() {
  // fresh: the user is entering an address for a new tab. blank: this tab has no picture yet.
  let chatId = "", socket = null, retry = 0, state = null, working = [], frame = 0, drawn = 0, opening = false, fresh = false, blank = true, driven = false;
  // Every action says which tab the user saw, so it never lands in another one.
  const tell = (action) => { if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ page: state?.page, ...action })); };

  const button = (name, key, action) => iconButton(name, t(key), () => tell({ do: action }));
  const back = button("arrow-left", "web.back", "back"), forward = button("arrow-right", "web.forward", "forward"), refresh = button("refresh-cw", "web.refresh", "reload"), shut = button("x", "web.close", "close"), plus = iconButton("plus", t("web.tab"), () => startNew());
  const address = el("input", { class: "in", type: "text", inputmode: "url", "aria-label": t("web.address"), placeholder: t("web.address"), autocomplete: "off", autocapitalize: "off", spellcheck: "false" });
  const bar = el("form", { class: "addr", onsubmit: (e) => {
    e.preventDefault();
    const url = address.value.trim();
    if (!url || !state || address.readOnly) return;
    opening = true;
    // A tab the user opens beside a working agent is the user's until they hand it over.
    tell({ do: "open", url, fresh, take: isWorking() });
    fresh = false;
    address.blur();
    if (state.url) view.focus();
    show();
  } }, back, forward, refresh, address, plus, shut);
  address.addEventListener("keydown", (e) => { if (e.key === "Escape" && fresh && state?.page) { e.preventDefault(); e.stopPropagation(); stopNew(); plus.focus(); } });
  const pages = el("div", { class: "filt", role: "group", "aria-label": t("web.agents") }), chips = new Map();
  const tabs = el("div", { class: "filt webtabs", role: "group", "aria-label": t("web.pages") }), tabChips = new Map();
  const newChip = el("button", { type: "button", class: "fc", "aria-pressed": "true", onclick: () => address.focus() }, t("web.tab"));
  const isWorking = () => !!state?.who && state.who !== YOU && (working.includes(state.who) || state.tabs.some((item) => item.who === state.who && item.busy));
  function startNew() { fresh = true; address.value = ""; show(); address.focus(); }
  function stopNew() { fresh = false; address.value = state?.url || ""; show(); }

  const question = el("p", { class: "grow" }), reply = el("input", { class: "in", "aria-label": t("web.answer"), autocomplete: "off" });
  const asks = el("form", { class: "note asks", role: "alert", hidden: true, onsubmit: (e) => { e.preventDefault(); tell({ do: "dialog", accept: true, text: reply.value }); view.focus(); } },
    question, reply, el("button", { class: "tb small pri" }, t("app.ok")), el("button", { type: "button", class: "tb small", onclick: () => { tell({ do: "dialog", accept: false }); view.focus(); } }, t("app.cancel")));

  const view = el("canvas", { tabindex: 0, role: "application", hidden: true }), empty = el("p", { class: "mute pad", role: "status" });
  // Where the agent points and clicks, over the picture.
  const pointer = el("div", { class: "pointer", hidden: true, "aria-hidden": "true" }), ring = el("i");
  pointer.innerHTML = '<svg viewBox="0 0 24 24"><path d="M4 2l15 11-7 1.2L8.5 21z"/></svg>';
  pointer.append(ring);
  const steps = el("ol", { class: "steps-done", "aria-label": t("web.steps"), hidden: !load("webSteps"), tabindex: 0 });
  const stepsButton = iconButton("scroll-text", t("web.steps"), () => { steps.hidden = !steps.hidden; save("webSteps", !steps.hidden); show(); }, { "aria-expanded": "false" });
  const mark = el("span", { class: "row" }), user = el("span", { class: "el" }), doing = el("span", { class: "mute el grow" });
  const control = el("button", { type: "button", class: "tb small", onclick: () => { const take = !state.held; tell({ do: take ? "take" : "hand" }); if (take) view.focus(); } });
  const foot = el("div", { class: "note foot" }, mark, user, doing, el("span", { class: "mute leave" }, t("web.leave")), control, stepsButton);
  const node = el("div", { class: "fill" }, bar, pages, tabs, asks, el("div", { class: "web" }, view, pointer, empty), steps, foot);
  new ResizeObserver(() => place()).observe(view);

  /* what the agent does */
  let clicked = "";
  function place() {
    const spot = state?.spot, shown = !!spot && !view.hidden && !blank && state.who !== YOU && view.width > 0;
    pointer.hidden = !shown;
    if (!shown) return;
    const scale = view.offsetWidth / view.width;
    pointer.style.transform = `translate(${view.offsetLeft + spot.x * scale}px, ${view.offsetTop + spot.y * scale}px)`;
    const key = `${state.who} ${spot.n}`;
    if (key === clicked) return;
    clicked = key;
    ring.className = "";
    if (spot.click) { void ring.offsetWidth; ring.className = "hit"; }   // starts the ring again
  }
  function list() {
    const all = state?.steps || [], key = `${state?.who} ${all.length} ${all.at(-1)?.at}`;
    if (steps.key === key) return;
    steps.key = key;
    const low = steps.scrollHeight - steps.scrollTop - steps.clientHeight < 30;
    steps.replaceChildren(...all.map((step) => el("li", { class: step.failed ? "bad" : null }, el("time", { class: "mute", datetime: step.at }, new Date(step.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })), el("span", {}, step.text))));
    if (low) steps.scrollTop = steps.scrollHeight;   // follows along, unless the user scrolled up
  }

  /* the page's picture and state */
  function connect() {
    const ws = socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/chats/${encodeURIComponent(chatId)}/browser`);
    ws.binaryType = "blob";
    ws.onmessage = async (e) => {
      if (ws !== socket) return;
      if (typeof e.data === "string") {
        const data = JSON.parse(e.data);
        opening = false;
        if (data.error) toast(data.error);
        else {
          // Pictures that come after this message are of this tab; those still being prepared are of the one before.
          if (data.page !== state?.page) { drawn = frame; blank = true; view.getContext("2d").clearRect(0, 0, view.width, view.height); }
          state = data;
        }
        show();
        return;
      }
      const number = ++frame, picture = await createImageBitmap(e.data);
      // Pictures can be ready out of order; an older one must not replace a newer one.
      if (ws === socket && number > drawn) {
        drawn = number;
        if (view.width !== picture.width || view.height !== picture.height) { view.width = picture.width; view.height = picture.height; place(); }
        view.getContext("2d").drawImage(picture, 0, 0);
        if (blank) { blank = false; place(); }
      }
      picture.close();
    };
    ws.onclose = () => { if (ws !== socket) return; socket = null; state = null; show(); retry = setTimeout(() => { retry = 0; connect(); }, 2000); };
  }
  function rest() {
    clearTimeout(retry);
    retry = 0;
    const old = socket;
    socket = null;
    state = null;
    old?.close();
  }
  function chip(who) {
    if (!chips.has(who)) chips.set(who, el("button", { type: "button", class: "fc", onclick: () => { fresh = false; tell({ do: "pick", who, page: "" }); } }, icon(who === YOU ? "user" : "bot"), nameOf(who)));
    setAttr(chips.get(who), "aria-pressed", who === state.who);
    return chips.get(who);
  }
  // One of the agent's tabs. Its icon says who has it: the user, or the agent that works in it.
  function tabChip(item) {
    if (!tabChips.has(item.id)) {
      const mark = el("span", { class: "row still" }), title = el("span", { class: "el" });
      tabChips.set(item.id, Object.assign(el("button", { type: "button", class: "fc", onclick: () => { fresh = false; tell({ do: "pick", page: item.id }); show(); } }, mark, el("span", { class: "mute num" }, String(item.n)), title), { mark, words: title }));
    }
    const chip = tabChips.get(item.id), name = item.title || item.url || t("web.empty"), kind = item.held ? "user" : item.current && state.who !== YOU ? "bot" : "globe";
    if (chip.kind !== kind) { chip.kind = kind; chip.mark.replaceChildren(icon(kind)); chip.mark.classList.toggle("bot", kind === "bot"); }
    setText(chip.words, name);
    const label = `${t("web.nth", { n: item.n, title: name })}${kind === "user" ? `. ${t("web.you")}` : kind === "bot" ? `. ${t("web.here", { agent: nameOf(state.who) })}` : ""}`;
    setAttr(chip, "aria-label", label);
    setAttr(chip, "title", label);
    setAttr(chip, "aria-pressed", !fresh && item.id === state.page);
    return chip;
  }
  function show() {
    const page = !!state?.url && !fresh, tab = state?.tabs.find((item) => item.who === state.who), ask = state?.dialog;
    if (sought && state?.page) { fresh = false; tell({ do: "pick", who: sought, page: "" }); sought = ""; }
    if (!state?.page) fresh = false;
    // While an agent works, its page is only the user's after taking it over.
    driven = page && isWorking() && !state.held;
    if (document.activeElement !== address && !opening && !fresh) address.value = state?.url || "";
    address.readOnly = driven;
    for (const part of [back, forward, refresh]) part.disabled = !page || driven;
    shut.hidden = !state?.page || fresh;
    plus.hidden = !state?.page || fresh;
    tabs.hidden = !fresh && !(state?.pages.length > 1);
    for (const id of tabChips.keys()) if (!state?.pages.some((item) => item.id === id)) tabChips.delete(id);
    arrange(tabs, tabs.hidden ? [] : [...state.pages.map(tabChip), ...(fresh ? [newChip] : [])]);
    pages.hidden = !(state?.tabs.length > 1);
    arrange(pages, pages.hidden ? [] : state.tabs.map((item) => chip(item.who)));
    if (!page && document.activeElement === view) address.focus();
    view.hidden = !page;
    setAttr(view, "aria-label", t("web.page", { title: state?.title || state?.url || "" }));
    empty.hidden = page;
    setText(empty, !state ? t("web.wait") : opening ? t("web.opening") : fresh ? t("web.new") : t("web.start"));
    foot.hidden = !page;
    stepsButton.hidden = !state?.steps?.length;
    steps.classList.toggle("off", !page || stepsButton.hidden);
    setAttr(stepsButton, "aria-expanded", !steps.hidden);
    list();
    place();
    const agent = driven, own = state?.pages.find((item) => item.current), away = agent && own && own.id !== state.page;
    if (mark.agent !== agent || !mark.firstChild) { mark.agent = agent; mark.replaceChildren(icon(agent ? "bot" : "user")); mark.classList.toggle("bot", !!agent); }
    setText(user, away ? t(own.held ? "web.waits" : "web.away", { agent: nameOf(state.who), n: own.n }) : agent ? t("web.agent", { agent: nameOf(state.who) }) : state?.held && state.wanted && isWorking() ? t("say.web", { agent: nameOf(state.who) }) : t("web.you"));
    control.hidden = !agent && !state?.held;
    setText(control, state?.held ? t("web.hand", { agent: nameOf(state.who) }) : t("term.take"));
    control.classList.toggle("pri", !!state?.held);
    setText(doing, opening ? t("web.opening") : state?.loading ? t("web.loading") : agent ? tab?.doing || "" : "");
    if (asks.hidden && ask) { reply.value = ask.default; reply.hidden = ask.kind !== "prompt"; }
    if (ask) setText(question, t("web.asks", { text: ask.text }));
    if (asks.hidden && ask) { asks.hidden = false; (reply.hidden ? asks.querySelector("button") : reply).focus(); } else if (!ask) asks.hidden = true;
  }

  /* the user's mouse and keyboard */
  const point = (e) => { const box = view.getBoundingClientRect(); return { x: (e.clientX - box.left) / box.width * view.width, y: (e.clientY - box.top) / box.height * view.height, modifiers: held(e) }; };
  // Not while an agent has the page. A click then says how to get it.
  const mine = () => !driven && !blank;
  const mouse = (type, e, more) => tell({ do: "mouse", type, ...point(e), ...more });
  const which = (e) => ["left", "middle", "right"][e.button] || "none";
  let clicks = 1, last = { at: 0, x: 0, y: 0 }, moved = 0, finger = null, down = false;
  // A finger held still is a right-click, for the page's own menus.
  const LONG_PRESS = 500;
  function longPress() {
    if (!finger || finger.far || !mine()) return;
    finger.long = true;
    const at = { do: "mouse", ...finger.spot, button: "right", clickCount: 1 };
    tell({ ...at, type: "mousePressed", buttons: 2 });
    tell({ ...at, type: "mouseReleased", buttons: 0 });
    navigator.vibrate?.(15);
  }
  const lift = () => { if (finger) clearTimeout(finger.timer); finger = null; };
  function count(e) {
    clicks = e.timeStamp - last.at < 450 && Math.hypot(e.clientX - last.x, e.clientY - last.y) < 5 ? clicks % 3 + 1 : 1;
    last = { at: e.timeStamp, x: e.clientX, y: e.clientY };
    return clicks;
  }
  view.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    view.focus({ preventScroll: true });   // on the canvas a part of it can be off the screen, and it must stay under the pointer
    if (driven) { control.classList.remove("hint"); void control.offsetWidth; control.classList.add("hint"); say(t("web.first", { agent: nameOf(state.who) })); return; }
    if (!mine()) return;
    down = true;
    view.setPointerCapture(e.pointerId);
    // A finger scrolls the page, or taps.
    if (e.pointerType === "touch") { lift(); finger = { x: e.clientX, y: e.clientY, far: false, spot: point(e), timer: setTimeout(longPress, LONG_PRESS) }; return; }
    mouse("mousePressed", e, { button: which(e), buttons: e.buttons, clickCount: count(e) });
  });
  view.addEventListener("pointermove", (e) => {
    if (!mine() || Date.now() - moved < 40) return;
    moved = Date.now();
    if (e.pointerType !== "touch") { mouse("mouseMoved", e, { buttons: e.buttons, button: e.buttons & 1 ? "left" : "none" }); return; }
    if (!finger || (!finger.far && Math.hypot(e.clientX - finger.x, e.clientY - finger.y) < 8)) return;
    const scale = view.width / view.clientWidth;
    mouse("mouseWheel", e, { deltaX: (finger.x - e.clientX) * scale, deltaY: (finger.y - e.clientY) * scale });
    clearTimeout(finger.timer);
    finger = { x: e.clientX, y: e.clientY, far: true };
  });
  view.addEventListener("pointerup", (e) => {
    if (!down) return;   // it began while the agent had the page
    down = false;
    if (e.pointerType === "touch") {
      if (finger && !finger.far && !finger.long) { mouse("mousePressed", e, { button: "left", buttons: 1, clickCount: count(e) }); mouse("mouseReleased", e, { button: "left", buttons: 0, clickCount: clicks }); }
      lift();
    } else mouse("mouseReleased", e, { button: which(e), buttons: e.buttons, clickCount: clicks });
  });
  view.addEventListener("pointercancel", () => { lift(); down = false; });
  view.addEventListener("contextmenu", (e) => e.preventDefault());
  view.addEventListener("wheel", (e) => { e.preventDefault(); if (!mine()) return; const step = e.deltaMode ? 40 : 1; mouse("mouseWheel", e, { deltaX: e.deltaX * step, deltaY: e.deltaY * step }); }, { passive: false });
  view.paste = (text) => mine() && tell({ do: "text", text });
  view.addEventListener("keydown", (e) => {
    // F6 still moves between the areas. Pasting goes through the paste event.
    if (e.key === "F6" || e.isComposing || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "v")) return;
    if (!mine()) return;   // the workspace's own keys go on working
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "Escape" && e.shiftKey) address.focus();
    else if (e.getModifierState("AltGraph") && e.key.length === 1) tell({ do: "text", text: e.key });
    else tell({ do: "key", key: e.key, code: e.code, number: e.keyCode, modifiers: held(e) });
  });

  return {
    node,
    // Pictures are only sent while someone looks.
    rest, end: rest,
    draw({ chat }) {
      if (chatId !== chat.id) { rest(); chatId = chat.id; }   // a new chat has its own id once it is sent
      working = (chat.working?.all || []).map((agent) => agent.who);
      if (!socket && !retry) connect();
      show();
    },
  };
}
