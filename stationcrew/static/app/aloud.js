// Reads answers aloud, with the voices that are on this computer. Never with one that sends the text somewhere.
import { t, el, icon, load, save, leaf } from "./util.js";
import { markdown } from "./markdown.js";
import { tell, hear, hearStorage } from "./link.js";

const synth = window.speechSynthesis, MOST = 900, LIST = 5, BLOCKS = "p, h1, h2, h3, h4, h5, h6, ul, ol, li, blockquote, hr, .wide, .code";
export const WAYS = ["never", "spoken", "always"];
export const way = () => WAYS.includes(load("aloud")) ? load("aloud") : "never";
export const setWay = (value) => { save("aloud", value); if (value === "never") hush(); };
export const setVoice = (name) => save("aloudVoice", name);
export const voices = () => (synth?.getVoices() || []).filter((voice) => voice.localService && /^en\b/i.test(voice.lang.replace("_", "-")));
export const voiceNow = () => voices().find((voice) => voice.name === load("aloudVoice")) || voices().find((voice) => voice.default) || voices()[0];
export const onVoices = (run) => synth?.addEventListener("voiceschanged", run);
voices();   // some browsers read the list only when it is asked for

/* ---------- which answers ---------- */
const spoken = new Set();   // the chats whose last message was spoken in this window
export function sent(chat, bySpeech) { hush(); if (bySpeech) spoken.add(chat); else spoken.delete(chat); }
// One window reads: the one the message was spoken in, or with "always", the main one.
export const reads = (chat, main) => way() === "always" ? main : way() === "spoken" && spoken.has(chat);

/* ---------- the words ---------- */
// What can't be listened to is only named, and stays in the chat.
export function wordsOf(text) {
  const box = markdown(text), out = [];
  const add = (words) => { const clean = words.replace(/https?:\/\/\S+/g, t("aloud.link")).replace(/[☑☐]\s*/g, "").replace(/\s+/g, " ").trim(); if (clean && out.at(-1) !== clean) out.push(/[.!?:;…]$/.test(clean) ? clean : clean + "."); };
  for (const link of box.querySelectorAll("a[data-path]")) link.textContent = leaf(link.textContent);
  (function walk(node) {
    let line = "";
    const over = () => { add(line); line = ""; };
    for (const part of node.childNodes) {
      if (!part.matches?.(BLOCKS)) { line += part.nodeName === "BR" ? " " : part.textContent; continue; }
      over();
      const points = part.matches("ul, ol") ? part.querySelectorAll("li").length : 0;
      if (part.matches(".wide, .code")) add(t(part.querySelector("table") ? "aloud.table" : "aloud.code"));
      else if (points > LIST) add(t("aloud.list", { n: points }));
      else walk(part);
    }
    over();
  })(box);
  const all = out.flatMap((words) => words.match(/.+?[.!?…]+(?=\s|$)|.+$/g) || []).map((words) => words.trim());
  let size = 0;
  const fits = all.filter((words, i) => { size += words.length; return !i || size <= MOST; });
  return fits.length < all.length ? [...fits, t("aloud.rest")] : fits;
}

/* ---------- reading ---------- */
let queue = 0, elsewhere = false, blocked = () => false;
const parts = new Set();   // browsers may forget what nobody holds on to, and then never say that it ended
const bar = el("div", { class: "aloud", hidden: true });
document.body.append(bar);
function show() {
  if (!bar.firstChild) bar.append(icon("volume-2"), el("span", {}, t("aloud.now")), el("button", { type: "button", class: "tb small", onclick: () => hush() }, t("aloud.stop")));   // now the texts are there
  bar.hidden = false;
}
export const whileListening = (test) => { blocked = test; };   // the microphone would hear it

export function read(text) {
  const voice = voiceNow();
  if (!voice || blocked()) return;
  const mine = queue;
  for (const words of wordsOf(text)) {
    const part = new SpeechSynthesisUtterance(words);
    part.voice = voice;
    part.lang = voice.lang;
    const over = () => { parts.delete(part); if (mine === queue && !parts.size) hush(); };
    part.addEventListener("end", over);
    part.addEventListener("error", over);
    parts.add(part);
    synth.speak(part);
  }
  if (parts.size) { show(); tell("aloud"); }
}
export function hush() {
  if (elsewhere) { elsewhere = false; tell("hush"); }
  if (!parts.size && bar.hidden) return;
  queue += 1;
  parts.clear();
  bar.hidden = true;
  synth.cancel();
}
// Any key and any press stops it, in every window.
for (const kind of ["keydown", "pointerdown"]) addEventListener(kind, () => hush(), true);
hear("aloud", () => { elsewhere = true; });
hear("hush", () => hush());
hearStorage("aloud", () => { if (way() === "never") hush(); });
addEventListener("pagehide", () => hush());
