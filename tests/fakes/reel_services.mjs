// Stands in for Google and ElevenLabs, so that the cartoon-reel skill can be tested without keys, money or a network.
// Loaded before the script with node --import. Every request is noted in REEL_LOG.
import { spawnSync } from "node:child_process";
import fs from "node:fs";

const make = (args) => spawnSync("ffmpeg", ["-v", "error", ...args, "pipe:1"], { maxBuffer: 1 << 26 }).stdout;
const reply = (data, status = 200) => new Response(JSON.stringify(data), { status });
const PACE = 0.06, GAP = 0.4; // seconds for a letter, and between two lines
let drawn = 0;

globalThis.fetch = async (url, { headers, body }) => {
  const sent = body && JSON.parse(body), key = headers["x-goog-api-key"] || headers["xi-api-key"];
  const input = sent?.input?.map((part) => (part.type === "image" ? { ...part, data: part.data.length } : part));
  fs.appendFileSync(process.env.REEL_LOG, JSON.stringify({ url, ...sent, ...(input && { input }) }) + "\n");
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
  if (url.includes("/v2/voices")) return reply({ voices: [{ voice_id: "v1", name: "George", labels: { language: "en", gender: "male" } }, { voice_id: "v2", name: "Oleg", labels: { language: "ru", gender: "male" }, preview_url: "https://example.com/oleg.mp3" }] });
  if (url.includes("/shared-voices")) return reply({ voices: [{ voice_id: "v3", name: "Library", gender: "male", language: "ru" }] });
  return reply({ name: "model" });
};
