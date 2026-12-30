// Dictation: a microphone button for a text field. What the user says appears at the cursor, after each pause. It is never sent by itself.
import { t, el, icon, iconButton, keys, setText } from "./util.js";
import { toast } from "./toast.js";
import { say } from "./say.js";
import { voice, onVoice, prepared, look } from "./voice.js";

const RATE = 16000;
let now = null;                    // the one that listens; there is never a second
const fields = new WeakMap();      // field → its dictation, for the shortcut
export const dictationOf = (field) => fields.get(field);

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

// whose(): the message being written. late(id, text): words that came after the user went to another one.
export function dictation({ field, whose = () => "", late = () => {} }) {
  let rec = null, owner = "", ending = false, starting = false, pieces = [], before = null, mine = "";
  const button = iconButton("mic", "", () => toggle(), { class: "ib mic", hidden: true, "aria-pressed": "false" });
  const bars = el("span", { class: "level", "aria-hidden": "true" }, el("i"), el("i"), el("i"), el("i"));
  const text = el("span", { class: "grow", role: "status" });
  const line = el("div", { class: "row hearing", hidden: true }, bars, text, el("button", { type: "button", class: "tb small", title: `${t("voice.drop")} (Esc)`, onclick: () => { drop(); field.focus(); } }, t("voice.discard")));

  function draw(ready = true) {
    const on = !!rec, label = t(on ? "voice.finish" : "voice.talk");
    button.hidden = !on && (!voice()?.on || field.disabled);
    button.setAttribute("aria-pressed", String(on && !ending));
    button.setAttribute("aria-label", label);
    button.title = `${label} (${keys("Space", true)})`;
    line.hidden = !on;
    setText(text, !on ? "" : t(ending ? "voice.writing" : ready ? "voice.listening" : "voice.loading"));
    if (!on || ending) level(0);
  }
  function level(value) {
    const high = Math.min(1, Math.sqrt(value) * 2.2);
    [...bars.children].forEach((bar, i) => { bar.style.transform = `scaleY(${Math.max(0.15, Math.min(1, high * [0.7, 1, 0.85, 0.55][i]))})`; });
  }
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
  async function begin() {
    if (rec || starting || field.disabled) return;
    now?.finish();
    starting = true;
    const can = await prepared();
    starting = false;
    if (!can || rec || !field.isConnected) return;
    owner = whose();
    before = { value: field.value, from: field.selectionStart, to: field.selectionEnd };
    mine = field.value;
    pieces = [];
    ending = false;
    now = self;
    rec = recording({
      onReady: () => { if (rec && !ending) draw(); },
      onLevel: (value) => { if (!field.isConnected) drop(); else level(value); },
      onText(words) { if (!field.isConnected) return; if (whose() === owner) insert(words); else late(owner, words); },
      onEnd(problem) {
        rec = null;
        ending = false;
        if (now === self) now = null;
        draw();
        if (problem) toast(t(problem));
      },
    });
    draw(false);
    field.focus();
  }
  function finish() { if (rec && !ending) { ending = true; draw(); rec.finish(); } }
  // Takes back what was said, but nothing the user typed in the meantime.
  function drop() {
    if (!rec) return;
    rec.drop();
    if (whose() !== owner || !pieces.length) return;
    if (field.value === mine) { field.value = before.value; field.setSelectionRange(before.from, before.to); } else for (const piece of pieces.reverse()) {
      const at = field.value.lastIndexOf(piece);
      if (at >= 0) field.setRangeText("", at, at + piece.length, "preserve");
    }
    field.dispatchEvent(new Event("input", { bubbles: true }));
  }
  function toggle() { if (rec) { finish(); field.focus(); } else begin(); }
  // Esc throws the recording away and Enter only ends it, so nothing is sent that the user hasn't seen.
  function key(e) {
    if (!rec || e.isComposing || !(e.key === "Escape" || (e.key === "Enter" && !e.shiftKey))) return false;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === "Escape") drop(); else finish();
    return true;
  }
  const self = { button, line, on: () => !!rec, finish, drop, toggle, key, draw: () => { if (!rec) draw(); } };
  fields.set(field, self);
  let seen = false;   // an answer's field is gone once the answer is sent
  const off = onVoice(() => { seen ||= field.isConnected; if (seen && !field.isConnected) off(); else self.draw(); });
  draw();
  if (!voice()) look();
  return self;
}
addEventListener("pagehide", () => now?.drop());
