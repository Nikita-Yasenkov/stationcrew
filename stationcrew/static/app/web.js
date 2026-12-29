// The browser the agents and the user share: a live picture of the page, and the user's mouse and keyboard.
import { t, el, icon, iconButton, setText, setAttr, arrange, agentName } from "./util.js";
import { toast } from "./toast.js";

const YOU = "You";   // the page the user opened, as the server calls it
const held = (e) => (e.altKey ? 1 : 0) | (e.ctrlKey ? 2 : 0) | (e.metaKey ? 4 : 0) | (e.shiftKey ? 8 : 0);
const nameOf = (who) => who === YOU ? t("chat.you") : agentName(who);
// Only the page has a paste event with the text in it. It goes to the picture that has the keyboard.
document.addEventListener("paste", (e) => { const view = document.activeElement; if (view?.paste) { e.preventDefault(); view.paste(e.clipboardData.getData("text")); } });

export function webView() {
  let chatId = "", socket = null, retry = 0, state = null, working = [], frame = 0, drawn = 0, opening = false;
  const tell = (action) => { if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(action)); };

  const button = (name, key, action) => iconButton(name, t(key), () => tell({ do: action }));
  const back = button("arrow-left", "web.back", "back"), forward = button("arrow-right", "web.forward", "forward"), refresh = button("refresh-cw", "web.refresh", "reload"), shut = button("x", "web.close", "close");
  const address = el("input", { class: "in", type: "text", inputmode: "url", "aria-label": t("web.address"), placeholder: t("web.address"), autocomplete: "off", autocapitalize: "off", spellcheck: "false" });
  const bar = el("form", { class: "addr", onsubmit: (e) => {
    e.preventDefault();
    const url = address.value.trim();
    if (!url || !state) return;
    opening = true;
    tell({ do: "open", url });
    address.blur();
    if (state.url) view.focus();
    show();
  } }, back, forward, refresh, address, shut);
  const pages = el("div", { class: "filt", role: "group", "aria-label": t("web.pages") }), chips = new Map();

  const question = el("p", { class: "grow" }), reply = el("input", { class: "in", "aria-label": t("web.answer"), autocomplete: "off" });
  const asks = el("form", { class: "note asks", role: "alert", hidden: true, onsubmit: (e) => { e.preventDefault(); tell({ do: "dialog", accept: true, text: reply.value }); view.focus(); } },
    question, reply, el("button", { class: "tb small pri" }, t("app.ok")), el("button", { type: "button", class: "tb small", onclick: () => { tell({ do: "dialog", accept: false }); view.focus(); } }, t("app.cancel")));

  const view = el("canvas", { tabindex: 0, role: "application", hidden: true }), empty = el("p", { class: "mute pad", role: "status" });
  const mark = el("span", { class: "row" }), user = el("span", { class: "el" }), doing = el("span", { class: "mute el grow" });
  const foot = el("div", { class: "note foot" }, mark, user, doing, el("span", { class: "mute leave" }, t("web.leave")));
  const node = el("div", { class: "fill" }, bar, pages, asks, el("div", { class: "web" }, view, empty), foot);

  /* the page's picture and state */
  function connect() {
    const ws = socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/chats/${encodeURIComponent(chatId)}/browser`);
    ws.binaryType = "blob";
    ws.onmessage = async (e) => {
      if (ws !== socket) return;
      if (typeof e.data === "string") {
        const data = JSON.parse(e.data);
        opening = false;
        if (data.error) toast(data.error); else state = data;
        show();
        return;
      }
      const number = ++frame, picture = await createImageBitmap(e.data);
      // Pictures can be ready out of order; an older one must not replace a newer one.
      if (ws === socket && number > drawn) {
        drawn = number;
        if (view.width !== picture.width || view.height !== picture.height) { view.width = picture.width; view.height = picture.height; }
        view.getContext("2d").drawImage(picture, 0, 0);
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
    if (!chips.has(who)) chips.set(who, el("button", { type: "button", class: "fc", onclick: () => tell({ do: "pick", who }) }, icon(who === YOU ? "user" : "bot"), nameOf(who)));
    setAttr(chips.get(who), "aria-pressed", who === state.who);
    return chips.get(who);
  }
  function show() {
    const page = !!state?.url, tab = state?.tabs.find((item) => item.who === state.who), ask = state?.dialog;
    if (document.activeElement !== address && !opening) address.value = state?.url || "";
    for (const part of [back, forward, refresh]) part.disabled = !page;
    shut.hidden = !page;
    pages.hidden = !(state?.tabs.length > 1);
    arrange(pages, pages.hidden ? [] : state.tabs.map((item) => chip(item.who)));
    if (!page && document.activeElement === view) address.focus();
    view.hidden = !page;
    setAttr(view, "aria-label", t("web.page", { title: state?.title || state?.url || "" }));
    empty.hidden = page;
    setText(empty, !state ? t("web.wait") : opening ? t("web.opening") : t("web.start"));
    foot.hidden = !page;
    // An agent has the page while it works; otherwise the user does.
    const agent = page && state.who !== YOU && (tab?.doing || working.includes(state.who));
    if (mark.agent !== agent || !mark.firstChild) { mark.agent = agent; mark.replaceChildren(icon(agent ? "bot" : "user")); mark.classList.toggle("bot", !!agent); }
    setText(user, agent ? t("web.agent", { agent: nameOf(state.who) }) : t("web.you"));
    setText(doing, opening ? t("web.opening") : state?.loading ? t("web.loading") : tab?.doing || "");
    if (asks.hidden && ask) { reply.value = ask.default; reply.hidden = ask.kind !== "prompt"; }
    if (ask) setText(question, t("web.asks", { text: ask.text }));
    if (asks.hidden && ask) { asks.hidden = false; (reply.hidden ? asks.querySelector("button") : reply).focus(); } else if (!ask) asks.hidden = true;
  }

  /* the user's mouse and keyboard */
  const point = (e) => { const box = view.getBoundingClientRect(); return { x: (e.clientX - box.left) / box.width * view.width, y: (e.clientY - box.top) / box.height * view.height, modifiers: held(e) }; };
  const mouse = (type, e, more) => tell({ do: "mouse", type, ...point(e), ...more });
  const which = (e) => ["left", "middle", "right"][e.button] || "none";
  let clicks = 1, last = { at: 0, x: 0, y: 0 }, moved = 0, finger = null;
  function count(e) {
    clicks = e.timeStamp - last.at < 450 && Math.hypot(e.clientX - last.x, e.clientY - last.y) < 5 ? clicks % 3 + 1 : 1;
    last = { at: e.timeStamp, x: e.clientX, y: e.clientY };
    return clicks;
  }
  view.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    view.focus();
    view.setPointerCapture(e.pointerId);
    // A finger scrolls the page, or taps.
    if (e.pointerType === "touch") { finger = { x: e.clientX, y: e.clientY, far: false }; return; }
    mouse("mousePressed", e, { button: which(e), buttons: e.buttons, clickCount: count(e) });
  });
  view.addEventListener("pointermove", (e) => {
    if (Date.now() - moved < 40) return;
    moved = Date.now();
    if (e.pointerType !== "touch") { mouse("mouseMoved", e, { buttons: e.buttons, button: e.buttons & 1 ? "left" : "none" }); return; }
    if (!finger || (!finger.far && Math.hypot(e.clientX - finger.x, e.clientY - finger.y) < 8)) return;
    const scale = view.width / view.clientWidth;
    mouse("mouseWheel", e, { deltaX: (finger.x - e.clientX) * scale, deltaY: (finger.y - e.clientY) * scale });
    finger = { x: e.clientX, y: e.clientY, far: true };
  });
  view.addEventListener("pointerup", (e) => {
    if (e.pointerType === "touch") {
      if (finger && !finger.far) { mouse("mousePressed", e, { button: "left", buttons: 1, clickCount: count(e) }); mouse("mouseReleased", e, { button: "left", buttons: 0, clickCount: clicks }); }
      finger = null;
    } else mouse("mouseReleased", e, { button: which(e), buttons: e.buttons, clickCount: clicks });
  });
  view.addEventListener("pointercancel", () => { finger = null; });
  view.addEventListener("contextmenu", (e) => e.preventDefault());
  view.addEventListener("wheel", (e) => { e.preventDefault(); const step = e.deltaMode ? 40 : 1; mouse("mouseWheel", e, { deltaX: e.deltaX * step, deltaY: e.deltaY * step }); }, { passive: false });
  view.paste = (text) => tell({ do: "text", text });
  view.addEventListener("keydown", (e) => {
    // F6 still moves between the areas. Pasting goes through the paste event.
    if (e.key === "F6" || e.isComposing || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "v")) return;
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
      chatId = chat.id;
      working = (chat.working?.all || []).map((agent) => agent.who);
      if (!socket && !retry) connect();
      show();
    },
  };
}
