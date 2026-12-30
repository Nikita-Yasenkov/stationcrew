// Narration for the film. Speaks the lines on this computer (Kokoro, through HyperFrames), or takes the user's own
// recordings, brings them to one loudness, and reads the spoken ones back with speech recognition.
import { spawn, spawnSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const windows = process.platform === "win32";
// Tested together. Everything goes into this folder and HyperFrames' own cache, never into the user's Python.
const PACKAGES = ["kokoro-onnx==0.7.0", "soundfile==0.14.0", "faster-whisper==1.2.1"];
const home = path.join(os.homedir(), ".cache", "app-demo");
const place = path.join(home, "voice");
const python = path.join(place, ...(windows ? ["Scripts", "python.exe"] : ["bin", "python"]));
const ready = path.join(place, "app-demo-ready.txt");
const LOUDNESS = -16, PEAK = 0.84; // LUFS, and about -1.5 dB: usual for web video.

const starts = (program, args) => { const done = spawnSync(program, args, { encoding: "utf8" }); return !done.error && done.status === 0 ? done.stdout.trim() : null; };
const isReady = () => fs.existsSync(python) && fs.existsSync(ready) && fs.readFileSync(ready, "utf8") === PACKAGES.join("\n");
/** The Python programs that can make the voice's own environment. */
function maker() {
  if (starts("uv", ["--version"])) return { uv: true };
  for (const name of ["python3", "python"]) {
    const [major, minor] = (starts(name, ["-c", "import sys; print(*sys.version_info[:2])"]) || "0 0").split(" ").map(Number);
    if (major === 3 && minor >= 10 && minor <= 13) return { name };
  }
  return null;
}
export function voiceState() {
  if (isReady()) return [true, "Narration voice"];
  return maker() ? [true, "Narration voice (the first narrated `build` downloads it, about 720 MB)"] : [false, "Narration voice", "Optional. It needs uv (https://docs.astral.sh/uv/) or Python 3.10 to 3.13. Without them, narration can use recorded files"];
}

function setUp() {
  if (isReady()) return;
  const how = maker();
  if (!how) throw new Error("The narration voice needs uv (https://docs.astral.sh/uv/) or Python 3.10 to 3.13. Install one, or use recorded files: \"say\": { \"file\": \"…\" }.");
  console.log("Setting up the narration voice. This happens once.");
  fs.rmSync(place, { recursive: true, force: true });
  fs.mkdirSync(home, { recursive: true });
  const steps = how.uv
    ? [["uv", ["venv", "--quiet", "--no-project", "--python", "3.12", place]], ["uv", ["pip", "install", "--quiet", "--python", python, ...PACKAGES]]]
    : [[how.name, ["-m", "venv", place]], [python, ["-m", "pip", "install", "--quiet", "--disable-pip-version-check", ...PACKAGES]]];
  for (const [program, args] of steps) {
    const done = spawnSync(program, args, { encoding: "utf8" });
    if (done.error || done.status) throw new Error("The narration voice could not be set up: " + (done.error?.message || done.stderr.slice(-900)));
  }
  fs.writeFileSync(ready, PACKAGES.join("\n"));
}

const start = (program, args, options) => new Promise((done) => {
  let out = "";
  const child = spawn(program, args, { ...options, stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
  child.stdout.on("data", (data) => { out += data; });
  child.stderr.on("data", (data) => { out += data; });
  child.on("error", (error) => done({ ok: false, out: error.message }));
  child.on("close", (code) => done({ ok: code === 0, out }));
});
const ffmpeg = (args) => { const done = spawnSync("ffmpeg", ["-hide_banner", "-nostdin", "-y", ...args], { encoding: "utf8" }); if (done.status) throw new Error("FFmpeg: " + (done.error?.message || done.stderr.slice(-900))); return done.stderr; };

/** Brings a recording to stereo, 48 kHz and the film's loudness, without the silence around it. */
function level(from, to) {
  const quiet = "silenceremove=start_periods=1:start_threshold=-50dB";
  const base = `aresample=48000,aformat=channel_layouts=stereo,${quiet},areverse,${quiet},areverse`;
  const said = ffmpeg(["-i", from, "-vn", "-af", `${base},loudnorm=print_format=json`, "-f", "null", "-"]);
  const loud = parseFloat(/"input_i"\s*:\s*"([^"]+)"/.exec(said)?.[1]);
  if (!Number.isFinite(loud)) throw new Error("There is no sound in " + from);
  ffmpeg(["-i", from, "-vn", "-af", `${base},volume=${(LOUDNESS - loud).toFixed(2)}dB,alimiter=limit=${PEAK}:level=disabled`, "-ar", "48000", "-c:a", "pcm_s16le", to]);
}
const secondsOf = (file) => +spawnSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file], { encoding: "utf8" }).stdout;
const plain = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");

/**
 * lines: [{ where, say }], where say is a text or { file }. Gives back [{ file, seconds, said, heard }] in the same order.
 * Lines that haven't changed are not spoken again.
 */
export async function narrate(work, lines, voice = {}, hyperframes, env) {
  const { name = "af_heart", speed = 1, lang } = voice;
  // These go through a shell on Windows, so nothing but plain names and numbers may pass.
  if (!/^[a-z]{2}_[a-z]+$/.test(name)) throw new Error(`"${name}" isn't a voice. Voices look like af_heart.`);
  if (!(speed >= 0.7 && speed <= 1.3)) throw new Error("The voice's speed must be between 0.7 and 1.3. Beyond that it is hard to follow.");
  if (lang !== undefined && !/^[a-z]{2}(-[a-z]{2})?$/.test(lang)) throw new Error(`"${lang}" isn't a language code like en-us.`);
  // Tried: the local voice turns Japanese and Chinese texts into nonsense.
  if (/^[jz]/.test(name) || /^(ja|zh)/.test(lang || "")) throw new Error("The local voice can't speak Japanese or Chinese properly. Use recorded files instead: \"say\": { \"file\": \"…\" }.");
  const dir = path.join(work, "voice");
  fs.mkdirSync(dir, { recursive: true });
  const jobs = lines.map(({ where, say }) => {
    const own = typeof say === "object" && say ? path.resolve(work, say.file || "") : null;
    if (own ? !fs.existsSync(own) || !fs.statSync(own).isFile() : !String(say).trim()) throw new Error(`${where}: ${own ? "there is no such recording: " + own : "the narration is empty."}`);
    const key = crypto.createHash("sha1").update(own ? fs.readFileSync(own) : JSON.stringify([say.trim(), name, speed, lang])).digest("hex").slice(0, 16);
    return { where, own, said: own ? null : say.trim(), key, file: path.join(dir, key + ".wav") };
  });

  const missing = [...new Map(jobs.filter((job) => !fs.existsSync(job.file)).map((job) => [job.key, job])).values()];
  if (missing.some((job) => !job.own)) setUp();
  const queue = [...missing];
  let first = null; // The first line alone, because it may have to download the voice.
  const speak = async (job) => {
    if (job.own) return level(job.own, job.file);
    fs.writeFileSync(path.join(dir, job.key + ".txt"), job.said);
    const done = await start("npx", ["-y", `hyperframes@${hyperframes}`, "tts", "--text-file", job.key + ".txt", "--voice", name, "--speed", String(speed), ...(lang ? ["--lang", lang] : []), "--output", job.key + "-raw.wav", "--json"], { cwd: dir, shell: windows, env: { ...env, HYPERFRAMES_PYTHON: python } });
    const raw = path.join(dir, job.key + "-raw.wav");
    if (/not found in available voices/.test(done.out)) throw new Error(`There is no voice "${name}". To see the voices: npx hyperframes@${hyperframes} tts --list`);
    if (!done.ok || !fs.existsSync(raw)) throw new Error(`${job.where}: the line could not be spoken. ${done.out.slice(-700)}`);
    level(raw, job.file);
    fs.rmSync(raw);
  };
  const turn = queue.findIndex((job) => !job.own);
  if (turn >= 0) { [first] = queue.splice(turn, 1); await speak(first); }
  await Promise.all([0, 1, 2].map(async () => { for (let job; (job = queue.shift()); ) await speak(job); }));

  const store = path.join(dir, "heard.json");
  const heard = fs.existsSync(store) ? JSON.parse(fs.readFileSync(store, "utf8")) : {};
  const unread = [...new Set(jobs.filter((job) => !job.own && heard[job.key] === undefined).map((job) => job.key))];
  if (unread.length) {
    const code = { a: "en", b: "en", e: "es", f: "fr", h: "hi", i: "it", p: "pt" }[name[0]];
    const done = await start(python, [path.join(here, "hear.py"), path.join(home, "whisper"), store, (lang || code || "").slice(0, 2), ...unread.map((key) => key + ".wav")], { cwd: dir, env: { ...env, PYTHONUTF8: "1", HF_HUB_DISABLE_TELEMETRY: "1", HF_HUB_DISABLE_SYMLINKS_WARNING: "1" } });
    if (done.ok) Object.assign(heard, JSON.parse(fs.readFileSync(store, "utf8")));
    else console.log("The narration couldn't be read back: " + done.out.slice(-300));
  }
  return jobs.map(({ own, said, key, file }) => ({ file, seconds: secondsOf(file), said, heard: own ? null : heard[key] ?? null, same: !own && heard[key] !== undefined && plain(heard[key]) === plain(said) }));
}
