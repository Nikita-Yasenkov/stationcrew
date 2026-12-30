// Dictation: a microphone button for a text field. What the user says appears at the cursor, after each pause. It is never sent by itself.
import { t, el, iconButton, keys, setText, setAttr } from "./util.js";
import { toast } from "./toast.js";
import { say } from "./say.js";
import { voice, onVoice, prepared, look } from "./voice.js";
import { hush, whileListening } from "./aloud.js";

const RATE = 16000;
let now = null;                    // the one that listens; there is never a second
const mics = new WeakMap();        // a field, or the answers of a question → its microphone, for the shortcut
export const micAt = (node) => { for (; node; node = node.parentElement) if (mics.has(node)) return mics.get(node); };
whileListening(() => !!now);

const TROUBLE = { NotAllowedError: "voice.notAllowed", NotFoundError: "voice.noMic", NotReadableError: "voice.micBusy" };

// The microphone and the way to the server. onText, onLevel and onReady are called until onEnd(problem), which comes once.
function recording({ onText, onLevel, onReady, onEnd }) {
  let stream = null, sound = null, socket = null, ended = false, finished = false;
  const early = [];
  function quiet() {
    for (const track of stream?.getTracks() || []) track.stop();
    stream = null;
    sound?.close().catch(() => {});
    sound = null;
  }
  function end(problem = "") {
    if (ended) return;
    ended = true;
    quiet();
    socket?.close();
    onEnd(problem);
  }
  function finish() {
    if (ended || finished) return;
    finished = true;
    quiet();
    if (!socket) end(); else if (socket.readyState === WebSocket.OPEN) socket.send("finish");
  }
  function connect() {
    socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/voice/listen`);
    socket.addEventListener("open", () => { for (const part of early.splice(0)) socket.send(part); if (finished) socket.send("finish"); });
    socket.addEventListener("message", (e) => {
      if (ended) return;
      const message = JSON.parse(e.data);
      if (message.text) onText(message.text);
      if (message.ready) onReady();
      if (message.quiet) { finish(); toast(t("voice.quiet")); }
      if (message.error) end({ taken: "voice.taken", off: "voice.gone" }[message.error] || "voice.crash");
      if (message.done) end();
    });
    socket.addEventListener("close", () => end("voice.lost"));
  }
  async function start() {
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) { end("voice.noBrowser"); return; }
      const got = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      if (ended || finished) { for (const track of got.getTracks()) track.stop(); return; }
      stream = got;
      stream.getTracks()[0].addEventListener("ended", finish);   // unplugged
      sound = new AudioContext();
      const mine = sound;
      await mine.audioWorklet.addModule("/static/app/dictate-sound.js");
      if (sound !== mine) return;
      connect();
      const out = new AudioWorkletNode(mine, "dictate", { channelCount: 1, channelCountMode: "explicit" });
      out.port.onmessage = ({ data }) => {
        if (ended || finished) return;
        if (socket.readyState === WebSocket.OPEN) socket.send(data.sound); else early.push(data.sound);
        onLevel(data.level);
      };
      // Sound above 8 kHz would come back as noise in the slower recording.
      let last = mine.createMediaStreamSource(stream);
      if (mine.sampleRate > RATE) for (const Q of [0.51, 0.6, 0.9, 2.56]) last = last.connect(new BiquadFilterNode(mine, { type: "lowpass", frequency: 7000, Q }));
      last.connect(out).connect(mine.destination);   // it plays nothing, but without this some browsers don't run it
      if (mine.state !== "running") await mine.resume();
    } catch (error) {
      console.warn("The microphone did not start.", error);
      end(TROUBLE[error.name] || "voice.noBrowser");
    }
  }
  start();
  return { finish, drop: () => end() };
}

// A microphone button, and the line that shows it is on. ready(): whether it can be used here. alive(): whether its place on the page is still there.
function listening({ talk = "voice.talk", ready = () => true, alive = () => true, onBegin = () => {}, onWords, onDrop = () => {}, focus = () => {} }) {
  let rec = null, ending = false, starting = false, loading = false, note = "";
  const button = iconButton("mic", "", () => toggle(), { class: "ib mic", hidden: true, "aria-pressed": "false" });
  const bars = el("span", { class: "level", "aria-hidden": "true" }, el("i"), el("i"), el("i"), el("i"));
  const text = el("span", { class: "grow", role: "status" });
  const line = el("div", { class: "row hearing", hidden: true }, bars, text, el("button", { type: "button", class: "tb small", title: `${t("voice.drop")} (Esc)`, onclick: () => { drop(); focus(); } }, t("voice.discard")));

  function draw() {
    const on = !!rec, label = t(on ? "voice.finish" : talk);
    button.hidden = !on && (!voice()?.on || !ready());
    setAttr(button, "aria-pressed", String(on && !ending));
    setAttr(button, "aria-label", label);
    setAttr(button, "title", `${label} (${keys("Space", true)})`);
    line.hidden = !on;
    setText(text, !on ? "" : ending ? t("voice.writing") : note || t(loading ? "voice.loading" : "voice.listening"));
    if (!on || ending) level(0);
  }
  function level(value) {
    const high = Math.min(1, Math.sqrt(value) * 2.2);
    [...bars.children].forEach((bar, i) => { bar.style.transform = `scaleY(${Math.max(0.15, Math.min(1, high * [0.7, 1, 0.85, 0.55][i]))})`; });
  }
  async function begin() {
    if (rec || starting || !ready()) return;
    now?.finish();
    starting = true;
    const can = await prepared();
    starting = false;
    if (!can || rec || !alive()) return;
    [ending, loading, note] = [false, true, ""];
    now = self;
    hush();
    onBegin();
    rec = recording({
      onReady: () => { loading = false; draw(); },
      onLevel: (value) => { if (!alive()) drop(); else level(value); },
      onText: (words) => { if (alive()) onWords(words); },
      onEnd(problem) {
        rec = null;
        if (now === self) now = null;
        draw();
        if (problem) toast(t(problem));
      },
    });
    draw();
    focus();
  }
  function finish() { if (rec && !ending) { ending = true; draw(); rec.finish(); } }
  function drop() { if (rec) { rec.drop(); onDrop(); } }
  function toggle() { if (rec) { finish(); focus(); } else begin(); }
  // Esc throws the recording away and Enter only ends it, so nothing is sent that the user hasn't seen.
  function key(e) {
    if (!rec || e.isComposing || !(e.key === "Escape" || (e.key === "Enter" && !e.shiftKey))) return false;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "Escape") drop(); else finish();
    return true;
  }
  const self = { button, line, on: () => !!rec, finish, drop, toggle, key, draw, tell(words) { note = words; draw(); } };
  let seen = false;   // an answer's button is gone once the answer is sent
  const off = onVoice(() => { seen ||= alive(); if (seen && !alive()) off(); else draw(); });
  draw();
  if (!voice()) look();
  return self;
}

// Dictation into a field. whose(): the message being written. late(id, text): words that came after the user went to another one. spoken(id): some of it was spoken.
export function dictation({ field, whose = () => "", late = () => {}, spoken = () => {} }) {
  let owner = "", pieces = [], before = null, mine = "";
  function insert(words) {
    const { selectionStart: from, selectionEnd: to, value } = field;
    const piece = (/[^\s([{"'“‘]$/.test(value.slice(0, from)) ? " " : "") + words + (/^[\p{L}\p{N}]/u.test(value.slice(to)) ? " " : "");
    field.setRangeText(piece, from, to, "end");
    pieces.push(piece);
    field.dispatchEvent(new Event("input", { bubbles: true }));
    mine = field.value;
    field.scrollTop = field.scrollHeight;
    say(words);
  }
  const mic = listening({
    ready: () => !field.disabled, alive: () => field.isConnected, focus: () => field.focus(),
    onBegin() {
      owner = whose();
      before = { value: field.value, from: field.selectionStart, to: field.selectionEnd };
      mine = field.value;
      pieces = [];
    },
    onWords(words) { spoken(owner); if (whose() === owner) insert(words); else late(owner, words); },
    // Takes back what was said, but nothing the user typed in the meantime.
    onDrop() {
      if (whose() !== owner || !pieces.length) return;
      if (field.value === mine) { field.value = before.value; field.setSelectionRange(before.from, before.to); } else for (const piece of pieces.reverse()) {
        const at = field.value.lastIndexOf(piece);
        if (at >= 0) field.setRangeText("", at, at + piece.length, "preserve");
      }
      field.dispatchEvent(new Event("input", { bubbles: true }));
    },
  });
  mics.set(field, mic);
  return mic;
}

const NUMBERS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"], ORDER = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth"];
const simple = (text) => text.toLowerCase().replace(/[`*]/g, "").replace(/['’]/g, "").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
// Which of the options was said: its number, or its words. -1 when it isn't clear.
export function optionOf(words, options) {
  const said = simple(words), all = options.map(simple), same = all.indexOf(said);
  if (same >= 0) return same;
  const short = said.replace(/^(?:(?:i )?(?:choose|pick|select|take|want)|(?:lets|please) (?:choose|pick|select|take)) /, "").replace(/^the /, "").replace(/(?: (?:please|one|option|answer))+$/, "").replace(/^(?:option|number|answer) (?:number )?/, "");
  const at = /^\d+$/.test(short) ? short - 1 : Math.max(NUMBERS.indexOf(short), ORDER.indexOf(short), short === "to" || short === "too" ? 1 : -1);
  if (at >= 0) return at < options.length ? at : -1;
  // Part of one option is enough, but only when no other has it too.
  const found = short.length > 1 ? all.flatMap((option, i) => ` ${option} `.includes(` ${short} `) || ` ${said} `.includes(` ${option} `) ? [i] : []) : [];
  return found.length === 1 ? found[0] : -1;
}
// Choosing an answer by voice. pick(i) shows the choice; send() is only called for the word "send", said after that.
export function choosing({ options, node, pick, send }) {
  let chosen = -1;
  const mic = listening({
    talk: "ask.speak", alive: () => node.isConnected,
    onBegin: () => { chosen = -1; pick(-1); mic.tell(t("ask.sayOne")); },
    onWords(words) {
      if (chosen >= 0 && /^(?:yes )?(?:please )?send(?: it)?(?: please)?$/.test(simple(words))) { mic.finish(); send(); return; }
      const next = optionOf(words, options);
      if (next >= 0) { chosen = next; pick(next); }
      const line = next >= 0 ? t("ask.chosen", { answer: options[next].replace(/`|\*\*/g, "") }) : t(chosen >= 0 ? "ask.unclearSend" : "ask.unclear", { words: words.replace(/[.!?]+$/, "") });
      mic.tell(line);
    },
    onDrop: () => pick(-1),
  });
  mics.set(node, mic);
  return mic;
}
addEventListener("pagehide", () => now?.drop());
