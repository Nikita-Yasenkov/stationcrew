#!/usr/bin/env node
// Makes a vertical cartoon reel from <work>/reel.json: Google's Nano Banana or a model on this computer draws the
// pictures, ElevenLabs speaks the narration, and FFmpeg does what a video editor would do. Whatever was paid for is kept
// and never bought twice.
import { spawn, spawnSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const WIDTH = 1080, HEIGHT = 1920, FPS = 30, LOUDNESS = -14; // LUFS, usual for phones
const MOVES = ["in", "out", "left", "right", "up", "down", "still"];
const DRAWS = "gemini-nano-banana-3", SPEAKS = "eleven_v4";
// From the providers' price pages on 2026-12-30: a 1K picture with a little for its thinking, and 1,000 characters of speech.
const PICTURE_PRICE = 0.04, SPEECH_PRICE = 0.08;
const KEYS = {
  google: { names: ["GEMINI_API_KEY", "GOOGLE_API_KEY"], what: "Google draws the pictures with it. Get one at https://aistudio.google.com/apikey. It needs billing turned on: this model has no free tier." },
  eleven: { names: ["ELEVENLABS_API_KEY"], what: "ElevenLabs speaks the narration with it. Get one at https://elevenlabs.io/app/settings/api-keys. API use is part of the paid plans." },
};

// The model for drawing on this computer: FLUX.3 image klein, packed small enough for a 24 GB card.
const LOCAL = {
  name: "flux-3-image-klein-FP8", repo: "unsloth/flux-3-image-klein-FP8", revision: "affde3246472311c236dbde7257652561ee59858",
  size: 12.4, programs: 4, // GB to download
  memory: 20_000, // MB that must be free on the card; it used up to 19 GiB on an RTX 3090
  files: ["LICENSE.md", "NOTICE.md", "transformer/config.json", "vae/config.json", "vae/diffusion_pytorch_model.safetensors",
    ...["chat_template.json", "config.json", "merges.txt", "preprocessor_config.json", "tokenizer.json", "tokenizer_config.json", "video_preprocessor_config.json", "vocab.json"].map((name) => `text_encoder/${name}`),
    "flux-3-image-klein-text_encoder-FP8.safetensors", "flux-3-image-klein-FP8.safetensors"],
};

class Problem extends Error {}
const keyOf = (which) => KEYS[which].names.map((name) => (process.env[name] || "").trim()).find(Boolean);
/** No key may reach the screen, because an agent's output is kept in the chat and sent to its provider. */
const safe = (text) => Object.keys(KEYS).map(keyOf).filter(Boolean).reduce((out, key) => out.replaceAll(key, "[key]"), String(text));
const say = (...lines) => console.log(safe(lines.join("\n")));
const hash = (...parts) => crypto.createHash("sha1").update(JSON.stringify(parts)).digest("hex").slice(0, 16);
const hashFile = (file) => crypto.createHash("sha1").update(fs.readFileSync(file)).digest("hex");
const money = (sum) => "$" + (sum < 0.01 ? "0.01" : sum.toFixed(2));
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

function write(file, data) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file + ".part", data);
  fs.renameSync(file + ".part", file);
}
function run(program, args, cwd) {
  const done = spawnSync(program, args, { encoding: "utf8", cwd, maxBuffer: 1 << 26, windowsHide: true });
  if (done.error || done.status) throw new Problem(`${program} failed: ${done.error?.message || done.stderr.slice(-1200)}`);
  return done.stdout;
}
const ffmpeg = (args, cwd) => run("ffmpeg", ["-hide_banner", "-nostdin", "-v", "error", "-y", ...args], cwd);
const secondsOf = (file) => parseFloat(run("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file]));

// ---------- the reel ----------

function load(work) {
  const file = path.join(work, "reel.json");
  if (!fs.existsSync(file)) throw new Problem(`There is no ${file}. Write it first; SKILL.md shows how.`);
  let reel;
  try { reel = JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, "")); } catch (error) { throw new Problem(`reel.json isn't valid JSON: ${error.message}`); }
  const wrong = [], cast = reel.cast || {}, voice = reel.voice || {};
  const isText = (value) => typeof value === "string" && value.trim() !== "";
  const missing = (name) => !fs.existsSync(path.resolve(work, name));
  if (!isText(reel.look)) wrong.push("`look` is missing: one description of the style, used for every picture.");
  for (const [name, who] of Object.entries(cast)) {
    if (who?.file ? missing(who.file) : !isText(who)) wrong.push(`cast "${name}" needs a description, or { "file": "…" } with a picture that exists.`);
  }
  if (!Array.isArray(reel.shots) || !reel.shots.length) wrong.push("`shots` is empty.");
  for (const [at, shot] of (Array.isArray(reel.shots) ? reel.shots : []).entries()) {
    const where = `Shot ${at + 1}`;
    if (!isText(shot.say) || !letters(shot.say).some((one) => one.shown)) wrong.push(`${where} has nothing to \`say\`.`);
    if (shot.picture ? missing(shot.picture) : !isText(shot.show)) wrong.push(`${where} needs \`show\`, what the picture shows, or \`picture\`, a file that exists.`);
    for (const name of shot.with || []) if (!cast[name]) wrong.push(`${where} has "${name}", who isn't in \`cast\`.`);
    if (shot.move && !MOVES.includes(shot.move)) wrong.push(`${where}: \`move\` can be ${MOVES.join(", ")}.`);
    if (shot.pause !== undefined && !(shot.pause >= 0 && shot.pause <= 5)) wrong.push(`${where}: \`pause\` can be 0 to 5 seconds.`);
  }
  if (voice.speed !== undefined && !(voice.speed >= 0.7 && voice.speed <= 1.2)) wrong.push("`voice.speed` can be 0.7 to 1.2.");
  if (reel.draws !== undefined && !["google", "local"].includes(reel.draws)) wrong.push("`draws` can be google or local.");
  if (reel.pixels !== undefined && ![1, 2, 3, 4].includes(reel.pixels)) wrong.push("`pixels` can be 1 (sharp) to 4 (coarse).");
  if (reel.music && (!isText(reel.music.file) || missing(reel.music.file))) wrong.push("`music.file` doesn't exist.");
  if (wrong.length) throw new Problem(["reel.json needs a change:", ...wrong.map((line) => "- " + line)].join("\n"));
  return { ...reel, cast, voice };
}

const spentFile = (work) => path.join(work, "spent.json");
const spent = (work) => (fs.existsSync(spentFile(work)) ? JSON.parse(fs.readFileSync(spentFile(work), "utf8")) : { pictures: 0, characters: 0 });
function spend(work, what, count) {
  const now = spent(work);
  now[what] += count;
  write(spentFile(work), JSON.stringify(now));
}
function allow(work, reel, what, count) {
  const most = { pictures: 40, characters: 10_000, ...reel.limit }[what], had = spent(work)[what];
  if (had + count > most) throw new Problem(`STOPPED BY THE LIMIT: this reel has used ${had} ${what} and needs ${count} more, but the limit is ${most}. Ask the user before you raise \`limit.${what}\` in reel.json.`);
}

// ---------- the services ----------

function need(which) {
  const key = keyOf(which);
  if (!key) throw new Problem(`MISSING KEY: ${KEYS[which].names[0]}. ${KEYS[which].what}\nAsk the user for it as SKILL.md says, under "Keys".`);
  return key;
}

async function call(which, url, body) {
  const key = need(which), headers = which === "google" ? { "x-goog-api-key": key, "Api-Revision": "2026-05-20" } : { "xi-api-key": key };
  const form = body instanceof FormData; // fetch writes the header of a form itself
  for (let turn = 0; ; turn++) {
    let answer, text;
    try {
      answer = await fetch(url, { method: body ? "POST" : "GET", headers: { ...headers, ...(body && !form && { "Content-Type": "application/json" }) }, body: form ? body : body && JSON.stringify(body), signal: AbortSignal.timeout(300_000) });
      text = await answer.text();
    } catch (error) {
      // Not sent again: the request may have arrived, and then it was paid for.
      throw new Problem(`No answer from ${new URL(url).host}: ${error.cause?.message || error.message}. If your sandbox blocks the network, ask for permission to run this outside it.`);
    }
    let data = null;
    try { data = JSON.parse(text); } catch {}
    if (answer.ok && data) return data;
    if ([429, 500, 502, 503, 504].includes(answer.status) && turn < 3) { await sleep([4, 12, 30][turn] * 1000); continue; }
    const detail = data?.error || data?.detail, name = KEYS[which].names.find((one) => process.env[one]);
    const why = (typeof detail === "string" ? detail : detail?.message) || text.slice(0, 300) || "no reason given";
    const code = [detail?.status, detail?.code, detail?.type].join(" ");
    const refused = (answer.status === 401 && !/quota|permission/.test(code)) || /API.key.*(not valid|expired|not found)/i.test(why);
    throw new Problem(refused
      ? `KEY REFUSED: ${name}. ${new URL(url).host} said: ${why}\nAsk the user to replace its value, as SKILL.md says under "Keys".`
      : `${new URL(url).host} answered ${answer.status}: ${why}`);
  }
}

async function draw(prompt, references, ratio) {
  const pictures = references.map((file) => ({ type: "image", mime_type: { ".png": "image/png", ".webp": "image/webp" }[path.extname(file).toLowerCase()] || "image/jpeg", data: fs.readFileSync(file).toString("base64") }));
  const answer = await call("google", "https://generativelanguage.googleapis.com/v1beta/interactions", {
    model: DRAWS, store: false, input: [...pictures, { type: "text", text: prompt }],
    response_format: { type: "image", mime_type: "image/jpeg", aspect_ratio: ratio, image_size: "1K" },
  });
  const parts = (answer.steps || []).filter((step) => step.type === "model_output").flatMap((step) => step.content || []);
  const image = parts.findLast((part) => part.type === "image" && part.data);
  if (!image) throw new Problem(`Google drew no picture. ${parts.map((part) => part.text || "").join(" ").trim() || "Status: " + answer.status}. Describe the scene differently.`);
  return Buffer.from(image.data, "base64");
}

// ---------- drawing on this computer ----------

const modelCache = () => process.env.HF_HUB_CACHE || path.join(process.env.HF_HOME || path.join(process.env.XDG_CACHE_HOME || path.join(os.homedir(), ".cache"), "huggingface"), "hub");
const modelHome = () => path.join(modelCache(), `models--${LOCAL.repo.replace("/", "--")}`, "snapshots", LOCAL.revision);
const hasModel = () => LOCAL.files.every((name) => fs.existsSync(path.join(modelHome(), name)));
const SET_UP = `NOT SET UP: drawing on this computer needs a download first, of about ${Math.round(LOCAL.size + LOCAL.programs)} GB. Ask the user as SKILL.md says, under "Drawing on the user's computer", then run \`reel.mjs download\`.`;

/** The NVIDIA card with the most free memory. Throws if none can draw, or, unless it may be busy, if none has room at the moment. */
function card(mayBeBusy = false) {
  const asked = spawnSync("nvidia-smi", ["--query-gpu=uuid,name,memory.total,memory.free", "--format=csv,noheader,nounits"], { encoding: "utf8", windowsHide: true });
  const cards = asked.error || asked.status ? [] : asked.stdout.trim().split("\n").map((line) => line.split(",").map((part) => part.trim())).map(([id, name, total, free]) => ({ id, name, total: +total, free: +free }));
  const gb = (mb) => Math.round(mb / 1024), best = cards.filter((one) => one.total >= LOCAL.memory).sort((a, b) => b.free - a.free)[0];
  if (!best) throw new Problem(`NO CARD FOR IT: drawing on this computer needs Windows or Linux and an NVIDIA graphics card with 24 GB of memory. ${cards.length ? `This one has ${cards.map((one) => `${one.name} with ${gb(one.total)} GB`).join(", ")}.` : "nvidia-smi found none here."} Nano Banana works everywhere: leave \`draws\` out of reel.json.`);
  if (best.free < LOCAL.memory && !mayBeBusy) throw new Problem(`THE CARD IS BUSY: ${best.name} has ${gb(best.free)} GB free and ${Math.ceil(LOCAL.memory / 1024)} GB are needed. Another program is using it, such as a game or another model. Don't stop it yourself: try again later, or ask the user.`);
  return best;
}

/** Gives draw_local.py a task and passes on what it reports. Its input stays open, so that it ends when this program does. */
function python(task, heard, { online = false, card: id } = {}) {
  const env = { ...process.env, HF_HUB_DISABLE_TELEMETRY: "1", HF_HUB_DISABLE_IMPLICIT_TOKEN: "1", HF_HUB_DISABLE_PROGRESS_BARS: "1", ...(!online && { HF_HUB_OFFLINE: "1" }), ...(id && { CUDA_VISIBLE_DEVICES: id }) };
  for (const name of Object.values(KEYS).flatMap((one) => one.names)) delete env[name];
  return new Promise((done, fail) => {
    const child = spawn("uv", ["run", "--quiet", ...(online ? [] : ["--offline"]), "--script", path.join(here, "draw_local.py")], { env, windowsHide: true });
    let errors = "", started = false, problem = "";
    child.on("error", () => fail(new Problem("MISSING PROGRAM: uv, which runs the drawing program. The user can install it from https://docs.astral.sh/uv/getting-started/installation/.")));
    child.stderr.setEncoding("utf8").on("data", (text) => (errors = (errors + text).slice(-4000)));
    readline.createInterface({ input: child.stdout }).on("line", (line) => {
      if (!line.startsWith("{")) return;
      const what = JSON.parse(line);
      started = true;
      if (what.problem) problem = what.problem;
      else heard(what);
    });
    child.on("close", (code) => {
      if (problem) fail(new Problem(problem));
      else if (!code) done();
      else if (/OutOfMemoryError/.test(errors)) fail(new Problem("THE CARD IS FULL: another program took its memory while this was drawing. Try again when it is free."));
      else if (!online && !started && !/Traceback/.test(errors)) fail(new Problem(SET_UP)); // uv has none of the programs yet
      else fail(new Problem(`The drawing program stopped: ${errors.trim().slice(-1200) || `code ${code}`}`));
    });
    child.stdin.on("error", () => {}); // It ended before it read the task; `close` says why.
    child.stdin.write(JSON.stringify(task) + "\n");
  });
}

async function drawHere(queue) {
  const { id } = card();
  if (!hasModel()) throw new Problem(SET_UP);
  say(`Drawing ${queue.length} on this computer (${queue.map((job) => job.what).join(", ")}), free of charge. A picture takes about 15 to 40 seconds on an RTX 3090.`);
  const jobs = queue.map(({ prompt, references, ratio, file }) => ({
    prompt, references: references.map((one) => path.resolve(one)), file: path.resolve(file), seed: parseInt(hash(path.basename(file)).slice(0, 8), 16),
    ...(ratio === "1:1" ? { scene: false, width: 1024, height: 1024 } : { scene: true, width: 768, height: 1360 }),
  }));
  await python({ do: "draw", home: modelHome(), jobs }, ({ drawn, seconds, tries, panels }) => say(`  ${queue[drawn].what}: ${seconds} s${panels ? ". STILL IN PANELS after 3 tries: see what SKILL.md says about `look`" : tries > 1 ? `, try ${tries}, because it came out in panels before` : ""}`), { card: id });
}

async function download() {
  card(true);
  say(`Downloading the programs and ${LOCAL.name}, about ${Math.round(LOCAL.size + LOCAL.programs)} GB. If this is cut off, run it again: files that are complete are kept.`);
  await python({ do: "download", cache: modelCache(), repo: LOCAL.repo, revision: LOCAL.revision, files: LOCAL.files, size: LOCAL.size }, ({ got }) => /safetensors$/.test(got) && say(`  ${got}`), { online: true });
  say(`Ready. The model is in ${modelHome()}.`);
}

// ---------- pictures ----------

const drawnBy = (reel) => (reel.draws === "local" ? LOCAL.name : DRAWS);
const PLAIN = "No text, letters, numbers, logos, subtitles, health bars or menus anywhere.";

function castJob(work, reel, name) {
  const who = reel.cast[name];
  if (who.file) return { what: name, file: path.resolve(work, who.file) };
  const prompt = `${reel.look}\n\nA character sheet of one subject: ${who}\nThe same subject twice side by side, whole and uncropped: from the front and from the side at an angle. Plain light grey background. ${PLAIN}`;
  return { what: name, prompt, references: [], ratio: "1:1", file: path.join(work, "cast", `${name.replace(/[^\p{L}\p{N}-]/gu, "_")}-${hash(drawnBy(reel), prompt)}.jpg`) };
}
function shotJob(work, reel, at) {
  const shot = reel.shots[at], what = `shot ${at + 1}`;
  if (shot.picture) return { what, file: path.resolve(work, shot.picture) };
  const names = shot.with || [], references = names.map((name) => castJob(work, reel, name).file);
  const who = names.length ? `The pictures show, in this order: ${names.map((name, n) => `${n + 1}. ${name}`).join(", ")}. Keep each of them exactly the same: face, hair, clothes, colours, shape. Show each once, in the scene, not as a sheet.\n` : "";
  // The local model takes words literally. Without "one single picture" it often draws the scene several times, one above
  // the other, and with "in the upper two thirds" everything gets small.
  const same = names.length ? ` ${names.map((name, n) => `${name} is the one from image ${n + 1}`).join(", ")}: the same face, hair, clothes, colours and shape. Each is there once.` : "";
  const prompt = reel.draws === "local"
    ? `${reel.look}\n\nOne single picture of one moment, filling the whole vertical frame: ${shot.show.trim().replace(/\.$/, "")}.${same} ${PLAIN}`
    : `${reel.look}\n\n${who}The scene: ${shot.show}\nA vertical picture for a phone. Keep faces and whatever matters in the upper two thirds. ${PLAIN}`;
  const ready = references.every((file) => fs.existsSync(file));
  return { what, prompt, references, ratio: "9:16", file: ready ? path.join(work, "pictures", hash(drawnBy(reel), prompt, references.map(hashFile), shot.take || 1) + ".jpg") : "" };
}
const isMissing = (job) => !job.file || !fs.existsSync(job.file);
const jobsOf = (work, reel) => ({ cast: Object.keys(reel.cast).map((name) => castJob(work, reel, name)), shots: reel.shots.map((_, at) => shotJob(work, reel, at)) });

/** Puts pictures side by side, in reading order, so that one look is enough. */
function sheet(files, out, across, [width, height]) {
  const fit = `scale=${width}:${height}:force_original_aspect_ratio=decrease,pad=${width}:${height}:(ow-iw)/2:(oh-ih)/2:0x222222,setsar=1`;
  const down = Math.ceil(files.length / across);
  const chain = files.map((_, n) => `[${n}:v]${fit}[p${n}]`).join(";") + ";" + files.map((_, n) => `[p${n}]`).join("") + `concat=n=${files.length}:v=1:a=0,tile=${across}x${down}:padding=8:margin=8:color=0x222222[v]`;
  ffmpeg([...files.flatMap((file) => ["-i", file]), "-filter_complex", chain, "-map", "[v]", "-frames:v", "1", "-update", "1", "-q:v", "3", out]);
}

async function drawAll(work, reel, onlyCast) {
  const failed = [];
  const make = async (jobs) => {
    // Two shots can be the same picture, which is drawn once.
    const queue = [...new Map(jobs.filter(isMissing).map((job) => [job.file, job])).values()];
    if (!queue.length) return;
    if (reel.draws === "local") return drawHere(queue).catch((error) => { if (!(error instanceof Problem)) throw error; failed.push(error.message); });
    need("google");
    allow(work, reel, "pictures", queue.length);
    say(`Drawing ${queue.length} (${queue.map((job) => job.what).join(", ")}), about ${money(queue.length * PICTURE_PRICE)}.`);
    await Promise.all([0, 1, 2].map(async () => {
      for (let job; (job = queue.shift()); ) {
        try {
          const picture = await draw(job.prompt, job.references, job.ratio);
          spend(work, "pictures", 1);
          write(job.file, picture);
        } catch (error) {
          if (!(error instanceof Problem)) throw error;
          failed.push(`${job.what}: ${error.message}`);
          if (/KEY/.test(error.message)) queue.length = 0; // The others would fail in the same way.
        }
      }
    }));
  };
  await make(jobsOf(work, reel).cast);
  if (!onlyCast && !failed.length) await make(jobsOf(work, reel).shots);
  const { cast, shots } = jobsOf(work, reel);
  const list = (onlyCast ? cast : shots).filter((job) => !isMissing(job));
  if (list.length) {
    const out = path.join(work, onlyCast ? "look-cast.jpg" : "look-shots.jpg");
    sheet(list.map((job) => job.file), out, onlyCast ? 3 : 5, onlyCast ? [480, 480] : [270, 480]);
    say(`Look at ${out}. In reading order: ${list.map((job) => job.what).join(", ")}.`);
    if (onlyCast) say(...list.map((job) => `${job.what}: ${job.file}`));
  }
  if (failed.length) throw new Problem(["Not everything was drawn. What was drawn is kept, so run this again after the fix.", ...new Set(failed)].join("\n"));
}

// ---------- narration ----------

/** The signs of a line. [Tags] steer the voice and stress marks help it, so neither is shown in the captions. */
function letters(text) {
  let tag = false;
  return [...text.trim()].map((sign) => {
    if (sign === "[") tag = true;
    const one = { sign, tag, shown: !tag && sign !== "\u0301" && !/\s/.test(sign), space: /\s/.test(sign) };
    if (sign === "]") tag = false;
    return one;
  });
}
function speechJob(work, reel) {
  const text = reel.shots.map((shot) => shot.say.trim()).join("\n"), { id, speed = 1, stability = 0.7 } = reel.voice;
  const body = { text, model_id: SPEAKS, ...(reel.language && { language_code: reel.language }), voice_settings: { stability, speed } };
  const file = path.join(work, "speech", hash(id, body, reel.voice.take || 1));
  return { id, body, sound: file + ".mp3", times: file + ".json", missing: !fs.existsSync(file + ".mp3") || !fs.existsSync(file + ".json") };
}
async function speak(work, reel) {
  if (!reel.voice.id) throw new Problem("Choose a voice first: run `voices`, then put its id into `voice.id` in reel.json.");
  const job = speechJob(work, reel);
  if (job.missing) {
    need("eleven");
    allow(work, reel, "characters", job.body.text.length);
    say(`Speaking ${job.body.text.length} characters, about ${money((job.body.text.length / 1000) * SPEECH_PRICE)}.`);
    const answer = await call("eleven", `https://api.elevenlabs.io/v1/text-to-speech/${encodeURIComponent(job.id)}/with-timestamps?output_format=mp3_44100_128`, job.body);
    spend(work, "characters", job.body.text.length);
    write(job.sound, Buffer.from(answer.audio_base64, "base64"));
    write(job.times, JSON.stringify(answer.alignment || {}));
  }
  return job;
}

/** When each word of each line is spoken, in seconds of the recording. */
function timings(reel, times, length) {
  const lines = reel.shots.map((shot) => letters(shot.say)), signs = lines.flat().filter((one) => !one.space);
  const heard = (times.characters || []).flatMap((sign, n) => (/^\s*$/.test(sign) ? [] : [...sign].map(() => [times.character_start_times_seconds[n], times.character_end_times_seconds[n]])));
  // The service may count the signs of [tags] or leave them out.
  const tags = heard.length === signs.length, total = tags ? signs.length : signs.filter((one) => !one.tag).length, exact = heard.length === total;
  if (!exact) say("Note: the timings don't match the text, so the captions follow the length of the words. Check them closely.");
  let n = 0;
  return lines.map((line) => {
    const words = [], span = [Infinity, 0];
    let word = null;
    for (const one of line) {
      if (one.space) { word = null; continue; }
      if (one.tag && !tags) continue;
      const [from, to] = exact ? heard[n] : [(length * n) / total, (length * (n + 1)) / total];
      n++;
      span[0] = Math.min(span[0], from);
      span[1] = Math.max(span[1], to);
      if (!one.shown) continue;
      if (!word) words.push((word = { text: "", from, to }));
      word.text += one.sign;
      word.to = to;
    }
    return { from: span[0], to: span[1], words };
  });
}

/** Cuts the recording between the lines and says when each shot starts in the reel. */
function plan(reel, lines, length) {
  const cuts = [0, ...lines.slice(1).map((line, n) => (lines[n].to + line.from) / 2), length];
  let start = 0;
  return lines.map((line, n) => {
    const last = n === lines.length - 1, from = cuts[n], to = Math.max(cuts[n + 1], from + 0.1);
    const frames = Math.max(FPS / 2, Math.round((to - from + (reel.shots[n].pause ?? (last ? 1.2 : 0.2))) * FPS));
    const shot = { from, to, frames, start, words: line.words.map((word) => ({ ...word, from: start + word.from - from, to: start + word.to - from })) };
    start += frames / FPS;
    return { ...shot, end: start };
  });
}

// ---------- captions ----------

function captions(reel, shots) {
  const { size = 72, color = "#ffffff", words: most = 4 } = reel.captions || {};
  const paint = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(color);
  if (!paint) throw new Problem("`captions.color` must look like #ffe600.");
  const time = (at) => { const cs = Math.max(0, Math.round(at * 100)); return `${Math.floor(cs / 360000)}:${String(Math.floor(cs / 6000) % 60).padStart(2, "0")}:${String(Math.floor(cs / 100) % 60).padStart(2, "0")}.${String(cs % 100).padStart(2, "0")}`; };
  const out = [], side = 110, fits = Math.floor((WIDTH - 2 * side) / (size * 0.735)); // every letter of this font is equally wide
  for (const shot of shots) {
    const groups = [];
    let group = null;
    for (const word of shot.words) {
      const dash = /^[—–-]$/.test(word.text);
      if (!dash && (!group || group.length >= most || /[.,!?:;…—–]["»”)]*$/.test(group.at(-1).text))) groups.push((group = []));
      if (!group) groups.push((group = []));
      group.push(word);
    }
    groups.forEach((group, n) => {
      const from = n ? group[0].from : shot.start, until = groups[n + 1] ? groups[n + 1][0].from : Math.min(shot.end, group.at(-1).to + 0.7);
      const rows = [];
      for (const word of group.map((word) => word.text.replace(/[{}\\]/g, ""))) {
        if (rows.length && `${rows.at(-1)} ${word}`.length <= fits) rows.push(`${rows.pop()} ${word}`);
        else rows.push(word);
      }
      // Each row is placed by itself, because the font leaves no room between two. 540 at the bottom keeps clear of the
      // name, text and buttons that TikTok and Instagram put there.
      rows.forEach((row, at) => out.push(`Dialogue: ${at},${time(from)},${time(until)},Line,,0,0,${Math.round(540 + (rows.length - 1 - at) * size * 1.3)},,${row}`));
    });
  }
  return ["[Script Info]", "ScriptType: v4.00+", `PlayResX: ${WIDTH}`, `PlayResY: ${HEIGHT}`, "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
    "[V4+ Styles]", "Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV",
    `Style: Line,Press Start 2P,${size},&H00${paint[3]}${paint[2]}${paint[1]},&H00000000,&H00000000,0,1,10,0,2,${side},${side},540`, "",
    "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text", ...out, ""].join("\n");
}

// ---------- the film ----------

function camera(move, frames, pixels) {
  const w = WIDTH / pixels, h = HEIGHT / pixels, big = pixels > 1 ? 2 : 3; // zoompan moves in whole pixels, so it needs more of them
  const along = `(on/${Math.max(1, frames - 1)})`, mid = ["(iw-iw/zoom)/2", "(ih-ih/zoom)/2"], pan = (way) => (way ? along : `(1-${along})`);
  const [zoom, x, y] = {
    in: [`1+0.14*${along}`, ...mid], out: [`1.14-0.14*${along}`, ...mid], still: ["1", ...mid],
    left: ["1.14", `(iw-iw/zoom)*${pan(false)}`, mid[1]], right: ["1.14", `(iw-iw/zoom)*${pan(true)}`, mid[1]],
    up: ["1.14", mid[0], `(ih-ih/zoom)*${pan(false)}`], down: ["1.14", mid[0], `(ih-ih/zoom)*${pan(true)}`],
  }[move];
  const fill = `scale=${w * big}:${h * big}:force_original_aspect_ratio=increase:flags=lanczos,crop=${w * big}:${h * big}`;
  return `${fill},zoompan=z='${zoom}':x='${x}':y='${y}':d=${frames}:s=${w}x${h}:fps=${FPS}${pixels > 1 ? `,scale=${WIDTH}:${HEIGHT}:flags=neighbor` : ""},setsar=1,format=yuv420p`;
}

async function build(work, out) {
  const reel = load(work), pictures = jobsOf(work, reel).shots, gone = pictures.filter(isMissing);
  if (gone.length) throw new Problem(`Not drawn yet: ${gone.map((job) => job.what).join(", ")}. Run \`draw\` first.`);
  const speech = await speak(work, reel), length = secondsOf(speech.sound);
  const shots = plan(reel, timings(reel, JSON.parse(fs.readFileSync(speech.times, "utf8")), length), length), total = shots.at(-1).end, count = shots.length;
  write(path.join(work, "captions.ass"), captions(reel, shots));
  // Named from inside the work folder, because FFmpeg's filters can't take a Windows path with its colon.
  fs.mkdirSync(path.join(work, "font"), { recursive: true });
  fs.copyFileSync(path.join(here, "..", "assets", "PressStart2P-Regular.ttf"), path.join(work, "font", "PressStart2P-Regular.ttf"));

  const chain = shots.map((shot, n) => `[${n}:v]${camera(reel.shots[n].move || (n % 2 ? "out" : "in"), shot.frames, reel.pixels || 1)}[v${n}]`);
  chain.push(shots.map((_, n) => `[v${n}]`).join("") + `concat=n=${count}:v=1:a=0,subtitles=f=captions.ass:fontsdir=font[v]`);
  chain.push(`[${count}:a]aresample=48000,aformat=channel_layouts=stereo,asplit=${count}${shots.map((_, n) => `[s${n}]`).join("")}`);
  shots.forEach((shot, n) => chain.push(`[s${n}]atrim=${shot.from.toFixed(4)}:${shot.to.toFixed(4)},asetpts=PTS-STARTPTS,apad=whole_dur=${(shot.frames / FPS).toFixed(4)},atrim=0:${(shot.frames / FPS).toFixed(4)}[a${n}]`));
  chain.push(shots.map((_, n) => `[a${n}]`).join("") + `concat=n=${count}:v=0:a=1[talk]`);
  if (reel.music) chain.push(`[${count + 1}:a]aresample=48000,aformat=channel_layouts=stereo,volume=${Number(reel.music.volume ?? 0.12)},afade=t=out:st=${Math.max(0, total - 1.5).toFixed(2)}:d=1.5[music]`, "[talk][music]amix=inputs=2:duration=first:normalize=0[mix]");
  chain.push(`[${reel.music ? "mix" : "talk"}]loudnorm=I=${LOUDNESS}:TP=-1.5:LRA=11,aresample=48000[a]`);
  write(path.join(work, "film.txt"), chain.join(";\n"));

  const target = path.resolve(out), draft = target.replace(/\.mp4$/i, "") + ".part.mp4";
  fs.mkdirSync(path.dirname(target), { recursive: true });
  ffmpeg([...pictures.flatMap((job) => ["-i", path.resolve(job.file)]), "-i", path.resolve(speech.sound), ...(reel.music ? ["-stream_loop", "-1", "-i", path.resolve(work, reel.music.file)] : []),
    "-filter_complex", chain.join(";"), "-map", "[v]", "-map", "[a]", "-t", total.toFixed(3), "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", draft], work);
  fs.renameSync(draft, target);

  const film = path.join(work, "look-film.jpg"), pick = 20;
  ffmpeg(["-i", target, "-vf", `fps=${pick}/${total.toFixed(3)},scale=270:480,tile=5x4:padding=8:margin=8:color=0x222222`, "-frames:v", "1", "-update", "1", "-q:v", "3", film]);
  const used = spent(work);
  say(`Made ${target}: ${total.toFixed(1)} s, ${WIDTH} x ${HEIGHT}, ${(fs.statSync(target).size / 1e6).toFixed(1)} MB.`,
    ...shots.map((shot, n) => `  ${shot.start.toFixed(1).padStart(5)} s  shot ${n + 1}, ${(shot.frames / FPS).toFixed(1)} s${shot.frames / FPS > 7 ? "  LONG: split it or shorten the line" : ""}`),
    `Look at ${film}: 20 moments, evenly spread.`,
    `Used for this reel so far: ${used.pictures} pictures and ${used.characters} characters, about ${money(used.pictures * PICTURE_PRICE + (used.characters / 1000) * SPEECH_PRICE)}.`);
}

// ---------- commands ----------

async function check(local) {
  let good = true;
  const tell = (fine, text) => { good &&= fine; say(`${fine ? "ok" : "NO"}  ${text}`); };
  tell(+process.versions.node.split(".")[0] >= 20, `Node.js 20 or newer (this is ${process.versions.node})`);
  const filters = spawnSync("ffmpeg", ["-hide_banner", "-filters"], { encoding: "utf8", windowsHide: true }), probe = spawnSync("ffprobe", ["-version"], { windowsHide: true });
  tell(!filters.error && !probe.error, "FFmpeg with ffprobe (https://ffmpeg.org/download.html)");
  if (!filters.error) tell(/ subtitles /.test(filters.stdout), / subtitles /.test(filters.stdout) ? "FFmpeg can draw captions" : "This FFmpeg can't draw captions, because it was built without libass. Install a full build. On macOS: `brew install ffmpeg-full`, then put `$(brew --prefix ffmpeg-full)/bin` first in PATH for these commands");
  // Both questions are free of charge. They find a wrong key before anything is made.
  for (const [which, url] of [!local && ["google", `https://generativelanguage.googleapis.com/v1beta/models/${DRAWS}`], ["eleven", "https://api.elevenlabs.io/v2/voices?page_size=1"]].filter(Boolean)) {
    const name = KEYS[which].names.find((one) => (process.env[one] || "").trim());
    if (!name) { tell(false, `MISSING KEY: ${KEYS[which].names[0]}. ${KEYS[which].what}`); continue; }
    try { await call(which, url); tell(true, `${name} is accepted`); } catch (error) { if (!(error instanceof Problem)) throw error; tell(false, error.message); }
  }
  if (local) try {
    const { id, name } = card();
    if (!hasModel()) throw new Problem(SET_UP);
    let ready = false;
    await python({ do: "check" }, (what) => (ready = what.ready), { card: id });
    tell(ready, ready ? `${name} can draw the pictures` : `PyTorch can't use ${name}. Its driver may be too old: https://www.nvidia.com/drivers`);
  } catch (error) { if (!(error instanceof Problem)) throw error; tell(false, error.message); }
  if (!good) process.exitCode = 1;
}

const speaks = (voice, language) => [voice.language, voice.labels?.language, ...(voice.verified_languages || []).map((one) => one.language)].includes(language);
function show(voice) {
  const about = voice.labels || voice, words = [about.language, about.gender, about.age, about.accent, about.descriptive || about.description, about.use_case].filter(Boolean).join(", ");
  const notes = [voice.rate > 1 && `costs ${voice.rate} times as much`, voice.is_added_by_user && "already in the user's voices"].filter(Boolean).map((note) => `  ${note}`).join("");
  return `- ${voice.name} (${words.slice(0, 160)})\n  id ${voice.voice_id}  listen: ${voice.preview_url || "no sample"}${notes}`;
}
const ADD_FIRST = "To use one, the user adds it to their voices on elevenlabs.io first";

async function voices(language = "") {
  const mine = (await call("eleven", "https://api.elevenlabs.io/v2/voices?page_size=100")).voices || [];
  const sorted = language ? [...mine.filter((voice) => speaks(voice, language)), ...mine.filter((voice) => !speaks(voice, language))] : mine;
  say(`In the user's account, ready to use${language ? `, those tested in "${language}" first` : ""}:`, ...sorted.slice(0, 15).map(show));
  if (!language) return;
  const more = (await call("eleven", `https://api.elevenlabs.io/v1/shared-voices?language=${encodeURIComponent(language)}&sort=trending&page_size=8`)).voices || [];
  if (more.length) say("", `In the Voice Library. ${ADD_FIRST}:`, ...more.map(show));
}

/** Finds voices that sound like the narrator of a clip. Only that piece of its sound is sent, without the picture, the file's name or its title. */
async function match(clip, language, from = 0, to = +from + 30) {
  if (/^\w+:\/\//.test(clip)) throw new Problem("`match` needs a file on this computer, not a link. Ask the user for a recording.");
  const file = path.resolve(clip), length = to - from;
  if (!fs.existsSync(file)) throw new Problem(`There is no ${file}.`);
  if (!(from >= 0 && length >= 3 && length <= 60)) throw new Problem("Give the piece to compare as two times in seconds, 3 to 60 seconds apart, such as: match clip.mp4 ru 4 20");
  need("eleven");
  if (!run("ffprobe", ["-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", file]).trim()) throw new Problem("This file has no sound. A screen recording needs the sound of the computer turned on.");
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "reel-match-"));
  let found;
  try {
    const sound = path.join(folder, "voice.mp3"), raw = path.join(folder, "voice.raw"), mono = ["-map", "0:a:0", "-ac", "1"];
    ffmpeg(["-ss", String(from), "-t", String(length), "-i", file, ...mono, "-map_metadata", "-1", "-ar", "44100", "-b:a", "128k", sound, ...mono, "-ar", "8000", "-f", "s16le", raw]);
    const samples = fs.readFileSync(raw), seconds = samples.length / 16000;
    let peak = 0;
    for (let at = 0; at + 1 < samples.length; at += 2) peak = Math.max(peak, Math.abs(samples.readInt16LE(at)));
    if (seconds < 3) throw new Problem(`There are only ${seconds.toFixed(1)} seconds of sound from second ${from} on. At least 3 are needed.`);
    if (peak < 330) throw new Problem("That piece is silent. Choose another one, or record it again with the sound of the computer turned on."); // about -40 dB
    const form = new FormData();
    form.append("audio_file", new Blob([fs.readFileSync(sound)], { type: "audio/mpeg" }), "voice.mp3");
    form.append("top_k", "100"); // It can't be asked for one language only, so the others are sorted out below.
    say(`Sending ${seconds.toFixed(0)} seconds of sound to ElevenLabs.`);
    found = (await call("eleven", "https://api.elevenlabs.io/v1/similar-voices", form)).voices || [];
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
  if (!found.length) return say("ElevenLabs found no voice like this one. Try a piece with only the narrator, without music.");
  const more = found.slice(6).filter((voice) => speaks(voice, language)).slice(0, 4);
  say("Voices from the Voice Library that sound like the clip, in ElevenLabs' order. It gives no score, so only listening tells how close they are:", ...found.slice(0, 6).map(show));
  if (more.length) say("", `Further down the list, but made for or tested in "${language}":`, ...more.map(show));
  say("", `${ADD_FIRST}. This doesn't show that the clip was made with ElevenLabs.`);
}

function cost(work) {
  const reel = load(work), { cast, shots } = jobsOf(work, reel), speech = speechJob(work, reel);
  const count = new Set([...cast, ...shots].filter(isMissing).map((job) => job.file || job.what)).size, signs = speech.missing ? speech.body.text.length : 0;
  const pictures = `${count} pictures (${cast.filter(isMissing).length} of them for the cast)`, words = `${signs} characters of speech, about`;
  say(reel.draws === "local" ? `Still to pay for: ${words} ${money((signs / 1000) * SPEECH_PRICE)}. This computer draws the pictures free of charge, ${pictures} are missing.`
    : `Still to pay for: ${pictures} and ${words} ${money(count * PICTURE_PRICE + (signs / 1000) * SPEECH_PRICE)}. Every picture drawn again adds about ${money(PICTURE_PRICE)}.`,
    `The narration will take about ${Math.round(reel.shots.map((shot) => shot.say).join(" ").length / 14)} seconds.`);
}

const HELP = `reel.mjs check                  is everything here, and are the keys accepted? (free)
reel.mjs check local            the same for drawing on this computer, without Google
reel.mjs download               gets the model for that, about 16 GB; only with the user's yes
reel.mjs voices [language]      voices to choose from, such as: voices ru (free)
reel.mjs match <clip> <language> [from] [to]
                                voices like the narrator in a video or sound file, such as: match clip.mp4 ru 4 20
                                (sends those seconds of sound to ElevenLabs; without times, the first 30)
reel.mjs cost <work>            what is still to be paid for (free)
reel.mjs draw <work> cast       draws the characters
reel.mjs draw <work>            draws every shot that isn't drawn yet
reel.mjs build <work> <out.mp4> speaks the narration and makes the film`;

const [command, first, second, ...rest] = process.argv.slice(2);
try {
  const work = first && path.resolve(first);
  if (command === "check" && (!first || first === "local")) await check(first);
  else if (command === "download") await download();
  else if (command === "voices") await voices(first);
  else if (command === "match" && first && /^[a-z]{2,3}$/.test(second || "")) await match(first, second, ...rest);
  else if (command === "cost" && first) cost(work);
  else if (command === "draw" && first && (!second || second === "cast")) await drawAll(work, load(work), second === "cast");
  else if (command === "build" && first && /\.mp4$/i.test(second || "")) await build(work, second);
  else { say(HELP); if (command) process.exitCode = 2; }
} catch (error) {
  if (!(error instanceof Problem)) throw new Error(safe(error.stack));
  say(error.message);
  process.exitCode = 1;
}
