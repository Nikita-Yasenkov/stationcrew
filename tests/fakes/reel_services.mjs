// Stands in for Google and ElevenLabs, so that the cartoon-reel skill can be tested without keys, money or a network, and
// for nvidia-smi and uv, so that no graphics card is needed. Loaded before the script with node --import. Every request
// is noted in REEL_LOG.
import childProcess from "node:child_process";
import fs from "node:fs";
import { syncBuiltinESMExports } from "node:module";
import { fileURLToPath } from "node:url";

const { spawn, spawnSync } = childProcess; // kept from before they are replaced
// REEL_CARDS is what nvidia-smi prints. Without it, there is no such program.
childProcess.spawnSync = (program, ...rest) => {
  if (program !== "nvidia-smi") return spawnSync(program, ...rest);
  return process.env.REEL_CARDS ? { status: 0, stdout: process.env.REEL_CARDS } : { error: new Error("ENOENT"), status: null };
};
childProcess.spawn = (program, args, options) => (program === "uv" ? spawn(process.execPath, [fileURLToPath(new URL("reel_uv.mjs", import.meta.url)), ...args], options) : spawn(program, args, options));
syncBuiltinESMExports();

const make = (args) => spawnSync("ffmpeg", ["-v", "error", ...args, "pipe:1"], { maxBuffer: 1 << 26 }).stdout;
const reply = (data, status = 200) => new Response(JSON.stringify(data), { status });
const PACE = 0.06, GAP = 0.4; // seconds for a letter, and between two lines
let drawn = 0;
/** What a form holds, with the length of its sound in seconds instead of the sound. */
async function fields(form) {
  const file = form.get("audio_file"), input = Buffer.from(await file.arrayBuffer());
  const raw = spawnSync("ffmpeg", ["-v", "error", "-i", "pipe:0", "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"], { input, maxBuffer: 1 << 26 }).stdout;
  return { name: file.name, seconds: raw.length / 16000, top_k: form.get("top_k"), title: input.includes("Secret title") };
}

globalThis.fetch = async (url, { headers, body }) => {
  const form = body instanceof FormData, sent = form ? await fields(body) : body && JSON.parse(body), key = headers["x-goog-api-key"] || headers["xi-api-key"];
  const input = sent?.input?.map((part) => (part.type === "image" ? { ...part, data: part.data.length } : part));
  fs.appendFileSync(process.env.REEL_LOG, JSON.stringify({ url, ...sent, ...(form && { type: headers["Content-Type"] || "form" }), ...(input && { input }) }) + "\n");
  if (key.startsWith("wrong")) return reply({ detail: { status: "invalid_api_key", message: `Invalid API key ${key}` } }, 401);
  if (url.endsWith("/interactions")) {
    if (JSON.stringify(input).includes("forbidden")) return reply({ status: "completed", steps: [{ type: "model_output", content: [{ type: "text", text: "I can't draw that." }] }] });
    const [w, h] = sent.response_format.aspect_ratio === "1:1" ? [1024, 1024] : [756, 1344], n = drawn++;
    const picture = make(["-f", "lavfi", "-i", `gradients=s=${w}x${h}:seed=${n + 1}:n=4:d=1`, "-vf", `drawgrid=w=84:h=84:t=3:c=white@0.4,drawbox=x=iw/3:y=ih/3:w=iw/3:h=ih/4:c=black:t=8`, "-frames:v", "1", "-f", "mjpeg"]);
    return reply({ status: "completed", steps: [{ type: "thought" }, { type: "model_output", content: [{ type: "image", mime_type: "image/jpeg", data: picture.toString("base64") }] }] });
  }
  if (url.includes("/with-timestamps")) {
    const characters = [...sent.text], from = [], to = [];
    let at = 0;
    for (const sign of characters) { from.push(at); at += sign === "\n" ? GAP : PACE; to.push(at); }
    const sound = make(["-f", "lavfi", "-i", `sine=f=440:r=44100:d=${at}`, "-f", "mp3"]);
    return reply({ audio_base64: sound.toString("base64"), alignment: { characters, character_start_times_seconds: from, character_end_times_seconds: to } });
  }
  if (url.endsWith("/similar-voices")) {
    const like = (n, more) => ({ voice_id: `s${n}`, name: `Alike ${n}`, gender: "male", language: "en", preview_url: `https://example.com/s${n}.mp3`, ...more });
    return reply({ voices: [like(1, { rate: 2 }), like(2, { language: "ru", is_added_by_user: true }), ...[3, 4, 5, 6, 7].map((n) => like(n)), like(8, { verified_languages: [{ language: "ru" }] })], has_more: false });
  }
  if (url.includes("/v2/voices")) return reply({ voices: [{ voice_id: "v1", name: "George", labels: { language: "en", gender: "male" } }, { voice_id: "v2", name: "Oleg", labels: { language: "ru", gender: "male" }, preview_url: "https://example.com/oleg.mp3" }] });
  if (url.includes("/shared-voices")) return reply({ voices: [{ voice_id: "v3", name: "Library", gender: "male", language: "ru" }] });
  return reply({ name: "model" });
};
