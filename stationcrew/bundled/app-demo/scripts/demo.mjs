#!/usr/bin/env node
// Records a web app and turns the recording into a demo video with HyperFrames. Run without arguments for help.
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { narrate, voiceState } from "./voice.mjs";

const HELP = `node demo.mjs <command> <work folder>

  check                          what is installed and what is missing
  start  <work> [--width 1440] [--height 810] [--dark]
                                 opens the hidden recording browser
  do     <work> [step.js]        runs a step in it (code from the file, or from stdin)
  status <work>                  waits up to 80 s for a long step, then says where it is
  stop   <work>                  closes the recording browser
  import <work> <take> <video>   uses a video file as a take, for apps this browser can't open
  sheet  <work> <take> [from] [to] [pictures]
                                 a contact sheet of a take, with the seconds;
                                 the take "film" is the finished film
  build  <work>                  cuts the takes, speaks the narration and writes the film
                                 from <work>/demo.json
  render <work> <out.mp4>        checks and renders the film, then makes a contact sheet of it
  clean  <work>                  deletes the raw takes; the film and demo.json stay`;

// Tested together. Newer versions may work: change them here, then make a short demo to check.
const HYPERFRAMES = "0.10.82";
const PLAYWRIGHT = "1.66.1";
const FPS = 30, BAND = 150, FILM_W = 1920, FILM_H = 1080, VIEW_H = FILM_H - BAND, TAIL = 0.5, PUSH = 0.45, END = 4.2, GAP = 0.35;
const here = path.dirname(fileURLToPath(import.meta.url));
const windows = process.platform === "win32";
const env = { ...process.env, HYPERFRAMES_NO_TELEMETRY: "1", DO_NOT_TRACK: "1" };
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const fail = (text) => { console.error("Error: " + text); process.exit(1); };
const readJson = (file) => JSON.parse(fs.readFileSync(file, "utf8"));
const round = (value) => +value.toFixed(3);

function run(program, args, options = {}) {
  const done = spawnSync(program, args, { encoding: "utf8", maxBuffer: 1 << 28, env, ...options });
  if (done.error) fail(`${program} could not be started: ${done.error.message}`);
  return done;
}
function ffmpeg(args, cwd) {
  const done = run("ffmpeg", ["-hide_banner", "-v", "error", "-y", ...args], { cwd });
  if (done.status) fail("FFmpeg: " + done.stderr.slice(-900));
}
// npm and npx are .cmd files on Windows, which only start through a shell. Every argument here is a fixed word.
const npx = (args, cwd) => run("npx", ["-y", `hyperframes@${HYPERFRAMES}`, ...args], { cwd, shell: windows, input: "" });

function sounds() {
  const roots = [path.resolve(here, "../.."), ...[".agents", ".claude", ".cursor"].map((name) => path.join(os.homedir(), name, "skills"))];
  return roots.map((root) => path.join(root, "media-use", "audio", "assets", "sfx")).find((folder) => fs.existsSync(path.join(folder, "click.mp3")));
}

function check() {
  const [major, minor] = process.versions.node.split(".").map(Number);
  const has = (program) => !spawnSync(program, ["-version"], { stdio: "ignore" }).error;
  const rows = [
    [major > 22 || (major === 22 && minor >= 19), `Node.js ${process.versions.node}`, "HyperFrames needs Node.js 22.19 or newer: https://nodejs.org"],
    [has("ffmpeg") && has("ffprobe"), "FFmpeg and ffprobe", "Install FFmpeg: https://ffmpeg.org/download.html"],
    [!!sounds(), "Click and typing sounds", "Optional. They come with the HyperFrames skills: npx hyperframes skills update"],
    voiceState(),
  ];
  for (const [ok, name, fix] of rows) console.log(ok ? `ok       ${name}` : `MISSING  ${name}. ${fix}`);
  console.log("Chrome or Edge is checked by `start`.");
  if (!rows[0][0] || !rows[1][0]) process.exit(1);
}

async function start(work, options) {
  const live = path.join(work, "recorder.json");
  if (fs.existsSync(live)) {
    if (await call(work, "/status").then(() => true, () => false)) fail("The recording browser is already open for this folder. Use `stop` first.");
    fs.rmSync(live);
  }
  for (const name of ["takes", "steps", "shots", "film"]) fs.mkdirSync(path.join(work, name), { recursive: true });
  if (!fs.existsSync(path.join(work, "package.json"))) fs.writeFileSync(path.join(work, "package.json"), '{ "private": true }\n');
  if (!fs.existsSync(path.join(work, "node_modules", "playwright-core"))) {
    const done = run("npm", ["install", "--no-fund", "--no-audit", "--no-save", `playwright-core@${PLAYWRIGHT}`], { cwd: work, shell: windows });
    if (done.status) fail("playwright-core could not be installed: " + done.stderr.slice(-900));
  }
  fs.writeFileSync(path.join(work, "page.json"), JSON.stringify({ width: options.width, height: options.height }));
  const log = path.join(work, "recorder.log");
  const out = fs.openSync(log, "w");
  spawn(process.execPath, [path.join(here, "recorder.mjs"), work, JSON.stringify(options)], { detached: true, windowsHide: true, stdio: ["ignore", out, out] }).unref();
  for (let i = 0; i < 150; i++) {
    await sleep(200);
    if (fs.existsSync(live)) return console.log(`Ready. Pages open at ${options.width} x ${options.height}.`);
    const said = fs.readFileSync(log, "utf8");
    if (/Error/.test(said)) fail(said.slice(0, 1500));
  }
  fail("The recording browser didn't start. See " + log);
}

async function call(work, route, body = "") {
  const file = path.join(work, "recorder.json");
  if (!fs.existsSync(file)) throw new Error("The recording browser isn't open. Use `start` first.");
  const { port, key } = readJson(file);
  const answer = await fetch(`http://127.0.0.1:${port}${route}`, { method: "POST", headers: { "x-app-demo-key": key }, body });
  return answer.json();
}
async function step(work, route, body) {
  const answer = await call(work, route, body).catch((error) => fail(error.message));
  console.log(JSON.stringify(answer, null, 1));
  if (answer.running) console.log("Still running. Use `status` to follow it.");
  if (answer.ok === false) process.exitCode = 1;
}

/** The size the pages were opened at. All takes of one work folder share it. */
function pageSize(work) {
  const file = path.join(work, "page.json");
  return fs.existsSync(file) ? readJson(file) : { width: 1440, height: 810 };
}

/** A take's pictures and named moments, in seconds from its first picture. */
function readTake(work, name) {
  const dir = path.join(work, "takes", name);
  if (!fs.existsSync(path.join(dir, "times.txt"))) fail(`There is no take "${name}". There are: ${fs.readdirSync(path.join(work, "takes")).join(", ") || "none"}`);
  const lines = (file) => (fs.existsSync(path.join(dir, file)) ? fs.readFileSync(path.join(dir, file), "utf8").trim().split("\n").filter(Boolean) : []);
  const frames = lines("times.txt").map((line) => line.split(" ")).map(([file, time]) => [file, +time]);
  const zero = frames[0][1];
  return {
    dir,
    frames: frames.map(([file, time]) => [file, time - zero]),
    marks: Object.fromEntries(lines("marks.txt").map((line) => [line.slice(line.indexOf(" ") + 1), parseFloat(line) - zero])),
    private: lines("private.jsonl").map((line) => JSON.parse(line)).map((hit) => ({ ...hit, time: hit.time - zero })),
  };
}
function pictureAt(frames, time) {
  let low = 0, high = frames.length - 1;
  while (low < high) { const middle = Math.ceil((low + high) / 2); if (frames[middle][1] <= time) low = middle; else high = middle - 1; }
  return frames[low][0];
}
/** A moment is seconds (3.2), a mark ("click1") or a mark with an offset ("click1-0.5"). */
function moment(take, value, where) {
  if (typeof value === "number") return Math.max(0, value);
  const found = Object.keys(take.marks).sort((a, b) => b.length - a.length).find((name) => value === name || (value.startsWith(name) && /^[+-]\d*\.?\d+$/.test(value.slice(name.length))));
  if (!found) fail(`${where}: "${value}" isn't a moment in this take. There are: ${Object.keys(take.marks).join(", ")}`);
  return Math.max(0, take.marks[found] + (parseFloat(value.slice(found.length)) || 0));
}

/** Puts the film's pictures at these seconds side by side. */
function filmSheet(work, times, columns, out) {
  const frames = [...new Set(times.map((time) => Math.max(0, Math.round(time * FPS))))];
  ffmpeg(["-i", path.join(work, "film.mp4"), "-vf", `select='${frames.map((n) => `eq(n,${n})`).join("+")}',scale=640:-2,tile=${columns}x${Math.ceil(frames.length / columns)}:padding=4:color=red`, "-fps_mode", "passthrough", "-frames:v", "1", out]);
  return out;
}

function sheet(work, name, from, to, pictures) {
  if (name === "film") {
    if (!fs.existsSync(path.join(work, "film.mp4"))) fail("Use `render` first.");
    const last = +run("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path.join(work, "film.mp4")]).stdout - 1 / FPS;
    from = Number(from ?? 0); to = Math.min(last, Number(to ?? last)); pictures = Math.min(24, Number(pictures ?? 12), Math.floor((to - from) * FPS) + 1);
    const times = Array.from({ length: pictures }, (_, i) => from + ((to - from) * i) / Math.max(1, pictures - 1));
    console.log(`${filmSheet(work, times, 4, path.join(work, "shots", "sheet-film.png"))}\nSeconds, left to right and then down: ${times.map((time) => time.toFixed(2)).join("  ")}`);
    return;
  }
  const take = readTake(work, name);
  const last = Math.max(take.frames.at(-1)[1], take.marks.end || 0);
  from = Number(from ?? 0); to = Number(to ?? last); pictures = Math.min(24, Number(pictures ?? 12));
  const times = Array.from({ length: pictures }, (_, i) => from + ((to - from) * i) / Math.max(1, pictures - 1));
  const list = path.join(take.dir, "sheet.ffconcat");
  fs.writeFileSync(list, "ffconcat version 1.0\n" + times.map((time) => `file '${pictureAt(take.frames, time)}'\nduration 1\n`).join(""));
  const out = path.join(work, "shots", `sheet-${name}.png`);
  ffmpeg(["-safe", "0", "-f", "concat", "-i", list, "-vf", `scale=720:-2,tile=3x${Math.ceil(pictures / 3)}:padding=6:color=red`, "-frames:v", "1", out]);
  console.log(`${out}\nSeconds, left to right and then down: ${times.map((time) => time.toFixed(1)).join("  ")}`);
  console.log("Moments: " + Object.entries(take.marks).map(([mark, time]) => `${mark} ${time.toFixed(2)}`).join(", "));
}

function importVideo(work, name, video) {
  if (name === "film") fail("\"film\" means the finished film. Give the take another name.");
  if (!/^[\w-]+$/.test(name || "")) fail("A take's name may hold letters, digits, - and _.");
  if (!fs.existsSync(video || "")) fail("There is no such video: " + video);
  const dir = path.join(work, "takes", name);
  fs.rmSync(dir, { recursive: true, force: true });
  for (const folder of [dir, path.join(work, "shots"), path.join(work, "film")]) fs.mkdirSync(folder, { recursive: true });
  // Padded to the page's shape, because the film's camera counts on one page size.
  const page = pageSize(work), W = page.width * 2, H = page.height * 2;
  ffmpeg(["-i", path.resolve(video), "-vf", `fps=${FPS},scale=${W}:${H}:force_original_aspect_ratio=decrease,pad=${W}:${H}:-1:-1:color=white,scale=out_range=full:out_color_matrix=bt601,format=yuvj420p`, "-q:v", "2", "-start_number", "0", path.join(dir, "%06d.jpg")]);
  const files = fs.readdirSync(dir).filter((file) => file.endsWith(".jpg")).sort();
  fs.writeFileSync(path.join(dir, "times.txt"), files.map((file, i) => `${file} ${i / FPS}\n`).join(""));
  fs.writeFileSync(path.join(dir, "marks.txt"), `${files.length / FPS} end\n`);
  console.log(`Take "${name}": ${(files.length / FPS).toFixed(1)} s. Its page size counts as ${page.width} x ${page.height}.`);
}

/** Where the picture sits so that the page area [x, y, w, h] fills the view without showing past the page's edge. */
function place([x, y, w, h], page) {
  const zoom = Math.max(FILM_W / page.width, VIEW_H / page.height, Math.min(FILM_W / w, VIEW_H / h, 3));
  const clamp = (value, least) => Math.min(0, Math.max(least, value));
  return { zoom, x: clamp(FILM_W / 2 - (x + w / 2) * zoom, FILM_W - page.width * zoom), y: clamp(VIEW_H / 2 - (y + h / 2) * zoom, VIEW_H - page.height * zoom) };
}
const visible = (spot) => [-spot.x / spot.zoom, -spot.y / spot.zoom, FILM_W / spot.zoom, VIEW_H / spot.zoom];
const touches = ([ax, ay, aw, ah], [bx, by, bw, bh]) => ax < bx + bw && bx < ax + aw && ay < by + bh && by < ay + ah;

async function build(work) {
  const plan = readJson(path.join(work, "demo.json"));
  const film = path.join(work, "film");
  const video = path.join(film, "assets", "video");
  fs.mkdirSync(video, { recursive: true });
  const notes = [];
  if (!plan.shots?.length) fail("demo.json has no shots.");
  const page = pageSize(work);
  fs.rmSync(path.join(film, "assets", "voice"), { recursive: true, force: true }); // So lines that were dropped don't stay.
  const lines = [...plan.shots.map((shot, i) => ({ shot: i, where: `Shot ${i + 1}`, say: shot.say })), { shot: "end", where: "End", say: plan.end?.say }].filter((line) => line.say !== undefined);
  const spoken = new Map();
  if (lines.length) (await narrate(work, lines, plan.voice, HYPERFRAMES, env).catch((error) => fail(error.message))).forEach((voice, i) => spoken.set(lines[i].shot, { ...lines[i], ...voice }));

  let at = 0;
  const shots = plan.shots.map((shot, index) => {
    const where = `Shot ${index + 1} ("${shot.title}")`;
    if (!shot.title || !shot.take || !shot.parts?.length || !shot.view?.length) fail(`${where} needs title, take, parts and view.`);
    const take = readTake(work, shot.take);
    const files = [], sounds = [], secret = [];
    const parts = shot.parts.map(([from, to, speed = 1]) => [moment(take, from, where), moment(take, to, where), speed]);
    for (const [from, to, speed] of parts) {
      if (to <= from) fail(`${where}: a part ends before it starts.`);
      const offset = files.length / FPS;
      const inFilm = (time) => (time >= from && time < to ? offset + (time - from) / speed : null);
      for (const [mark, time] of Object.entries(take.marks)) {
        const when = inFilm(time);
        if (when === null || speed > 6) continue;
        if (/^click\d+$/.test(mark)) sounds.push({ kind: "click", at: when, length: 0.36 });
        const typed = /^type(\d+)$/.exec(mark);
        if (typed) sounds.push({ kind: "typing", at: when, length: Math.max(0.2, (Math.min(to, take.marks["typed" + typed[1]] ?? to) - time) / speed) });
      }
      for (const hit of take.private) { const when = inFilm(hit.time); if (when !== null) secret.push({ ...hit, when }); }
      for (let i = 0; i < Math.round(((to - from) / speed) * FPS); i++) files.push(pictureAt(take.frames, from + (i / FPS) * speed));
    }
    const cut = files.length / FPS;
    const voice = spoken.get(index);
    if (voice) {
      // The shot stands still until its line is finished, so no line is ever cut off.
      voice.at = shot.sayAt ?? (index > 0 && shot.enter === "push" ? 0.5 : 0.3);
      while (files.length / FPS < voice.at + voice.seconds + GAP) files.push(files.at(-1));
      const still = files.length / FPS - cut;
      if (still > 1.5) notes.push(`${where} stands still for ${still.toFixed(1)} s while the narration ends. Show more of the take, or shorten the line.`);
      for (const hit of secret.filter(({ when }) => when > cut - 0.6)) secret.push({ ...hit, when: files.length / FPS });
    }
    const length = round(files.length / FPS);
    for (let i = 0; i < TAIL * FPS; i++) files.push(files.at(-1)); // Held while the next shot comes in.
    const list = path.join(take.dir, `shot-${index + 1}.ffconcat`);
    fs.writeFileSync(list, "ffconcat version 1.0\n" + files.map((file) => `file '${file}'\nduration ${1 / FPS}\n`).join(""));
    // The pictures are full-range BT.601 JPEGs. Without saying so, white turns slightly blue.
    ffmpeg(["-safe", "0", "-f", "concat", "-i", list, "-vf", `scale=${page.width * 2}:${page.height * 2}:in_color_matrix=bt601:in_range=full:out_range=tv:out_color_matrix=bt709:flags=lanczos+accurate_rnd+full_chroma_int,format=yuv420p`, "-r", String(FPS), "-frames:v", String(files.length), "-c:v", "libx264", "-preset", "medium", "-crf", "13", "-g", "15", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-an", "-movflags", "+faststart", path.join(video, `shot-${index + 1}.mp4`)]);

    const view = shot.view.map(({ at: when = 0, show, move = 0.55 }) => {
      if (!Array.isArray(show) || show.length !== 4) fail(`${where}: "show" is a page area, [x, y, width, height].`);
      return { when, move, ...place(show, page) };
    });
    const flat = view.find(({ zoom }) => zoom < 1.5);
    if (flat && length > 2.5 && view.length === 1) notes.push(`${where} stays on nearly the whole page, where text is small. Move in on what matters.`);
    const words = shot.title.split(/\s+/).length;
    if (length < 0.5 + 0.3 * words) notes.push(`${where} lasts ${length.toFixed(1)} s, too short to read its title.`);
    if (shot.title.length > 50) notes.push(`${where}: the title is too long for one line. Keep it under 50 letters.`);
    for (const hit of secret) {
      const now = view.filter(({ when }) => when <= hit.when + 0.5);
      const seen = now.slice(-2).filter((spot, i, all) => i === all.length - 1 || hit.when < all[i + 1].when + all[i + 1].move);
      if (seen.some((spot) => touches(visible(spot), hit.box))) { notes.push(`PRIVATE: "${hit.word}" can be seen in ${where} at ${(at + hit.when).toFixed(1)} s of the film. Move the view, cut that part, or record again without it.`); break; }
    }
    const made = { id: `shot-${index + 1}`, title: shot.title, at: round(at), length, push: index > 0 && shot.enter === "push", view, sounds };
    at += length;
    return made;
  });

  const look = { ink: "#1c1c1b", paper: "#ffffff", soft: "#b9b9b4", ...plan.look };
  const copy = (from, folder) => { const file = path.resolve(work, from); if (!fs.existsSync(file)) fail("There is no such file: " + from); fs.mkdirSync(path.join(film, "assets", folder), { recursive: true }); fs.copyFileSync(file, path.join(film, "assets", folder, path.basename(file))); return `assets/${folder}/${path.basename(file)}`; };
  const font = look.font ? copy(look.font, "fonts") : null;
  const end = plan.end || {};
  const logo = end.logo ? copy(end.logo, "brand") : null;
  if (!logo && !end.name) fail('"end" needs a logo or a name.');
  const lastWords = spoken.get("end");
  if (lastWords) lastWords.at = 0.7;
  const endLength = round(lastWords ? Math.max(END, lastWords.at + lastWords.seconds + 1) : END);
  const endAt = round(at), total = round(at + endLength);

  const library = sounds();
  const effects = [];
  const under = spoken.size ? 0.5 : 1; // Clicks and typing step back behind a voice.
  if (library && plan.sounds !== false) {
    fs.mkdirSync(path.join(film, "assets", "sfx"), { recursive: true });
    for (const name of ["click", "typing", "whoosh-short"]) fs.copyFileSync(path.join(library, name + ".mp3"), path.join(film, "assets", "sfx", name + ".mp3"));
    for (const shot of shots) {
      if (shot.push) effects.push(["whoosh-short", shot.at, 0.57, 0.35]);
      for (const { kind, at: when, length } of shot.sounds) {
        // The typing sound is 1.5 s long, so longer typing repeats it.
        for (let done = 0; done < length - 0.05; done += kind === "typing" ? 1.45 : length) effects.push([kind, shot.at + when + done, Math.min(length - done, kind === "typing" ? 1.45 : 0.36), kind === "typing" ? 0.45 : 0.7]);
      }
    }
    effects.push(["whoosh-short", endAt - 0.05, 0.57, 0.35]);
  } else if (plan.sounds !== false) notes.push("There are no sounds, because the HyperFrames skill media-use wasn't found.");
  const audio = [
    ...effects.map(([name, when, length, volume]) => ({ src: `assets/sfx/${name}.mp3`, when, length, volume: round(volume * under), track: 4 })),
    ...[...spoken.values()].map((voice) => ({ src: copy(voice.file, "voice"), when: (voice.shot === "end" ? endAt : shots[voice.shot].at) + voice.at, length: voice.seconds, volume: 1, track: 3 })),
    ...(plan.audio || []).map(({ file, at: when = 0, length, volume = 0.5 }, i) => ({ src: copy(file, "audio"), when, length: length ?? total - when, volume, track: 5 + i })),
  ];

  const text = (value) => String(value).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");
  const titleFrom = (i) => round(shots[i].at + (shots[i].push ? 0.2 : 0));
  const titleTo = (i) => (i + 1 < shots.length ? titleFrom(i + 1) : round(endAt + 0.12));
  const html = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=${FILM_W}, height=${FILM_H}" />
    <title>${text(plan.name || "Demo")}</title>
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
    <style>
${font ? `      @font-face { font-family: "Film"; src: url("${font}"); font-weight: 100 900; }\n` : ""}      :root { --ink: ${look.ink}; --paper: ${look.paper}; --soft: ${look.soft}; }
      * { margin: 0; padding: 0; box-sizing: border-box; }
      html, body { width: ${FILM_W}px; height: ${FILM_H}px; overflow: hidden; background: var(--paper); }
      #root { position: relative; width: ${FILM_W}px; height: ${FILM_H}px; overflow: hidden; font-family: ${font ? '"Film", ' : ""}Inter, sans-serif; background: var(--paper); }
      #view { position: absolute; left: 0; top: ${BAND}px; width: ${FILM_W}px; height: ${VIEW_H}px; overflow: hidden; }
      .layer { position: absolute; left: 0; top: 0; width: ${FILM_W}px; height: ${VIEW_H}px; overflow: hidden; }
      .cam, .cam video { position: absolute; left: 0; top: 0; width: ${page.width * 2}px; height: ${page.height * 2}px; }
      .cam { transform-origin: 0 0; }
      #band { position: absolute; left: 0; top: 0; width: ${FILM_W}px; height: ${FILM_H}px; background: var(--ink); transform-origin: 0 0; z-index: 20; }
      .title { position: absolute; left: 96px; top: 0; height: ${BAND}px; line-height: ${BAND}px; font-size: 64px; font-weight: 700; letter-spacing: -0.025em; color: var(--paper); white-space: nowrap; z-index: 21; }
      .title span { display: inline-block; white-space: pre; }
      #end { position: absolute; inset: 0; z-index: 22; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; color: var(--paper); }
      #end-logo { max-width: 800px; max-height: 220px; width: 800px; object-fit: contain; }
      #end-name { font-size: 140px; font-weight: 700; letter-spacing: -0.035em; line-height: 1.1; }
      #end-line1 { margin-top: 64px; font-size: 56px; font-weight: 700; letter-spacing: -0.02em; line-height: 1.2; }
      #end-line2 { margin-top: 24px; font-size: 42px; font-weight: 400; line-height: 1.3; color: var(--soft); }
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="${total}" data-width="${FILM_W}" data-height="${FILM_H}">
      <div id="view" data-layout-allow-overflow>
${shots.map((shot, i) => `        <div class="layer" id="layer-${i + 1}" style="z-index: ${i + 1}" data-layout-allow-overflow><div class="cam" id="cam-${i + 1}"><video id="${shot.id}" class="clip" src="assets/video/${shot.id}.mp4" data-start="${shot.at}" data-duration="${round(shot.length + TAIL - 0.04)}" data-track-index="${i % 2}" muted playsinline></video></div></div>`).join("\n")}
      </div>
      <div id="band"></div>
${shots.map((shot, i) => `      <h2 id="title-${i + 1}" class="title clip" data-start="${titleFrom(i)}" data-duration="${round(titleTo(i) - titleFrom(i))}" data-track-index="2">${shot.title.trim().split(/\s+/).map((word, k, all) => `<span>${text(word)}${k + 1 < all.length ? " " : ""}</span>`).join("")}</h2>`).join("\n")}
      <div id="end" class="clip" data-start="${endAt}" data-duration="${endLength}" data-track-index="2">
        ${logo ? `<img id="end-logo" src="${logo}" alt="${text(plan.name || "")}" />` : `<p id="end-name">${text(end.name)}</p>`}
${end.line1 ? `        <p id="end-line1">${text(end.line1)}</p>\n` : ""}${end.line2 ? `        <p id="end-line2">${text(end.line2)}</p>\n` : ""}      </div>
${audio.map((item, i) => `      <audio id="audio-${i + 1}" src="${item.src}" data-start="${round(Math.max(0, item.when))}" data-duration="${round(item.length)}" data-track-index="${item.track}" data-volume="${item.volume}"></audio>`).join("\n")}
    </div>
    <script>
      const tl = gsap.timeline({ paused: true });
      const shots = ${JSON.stringify(shots.map(({ at, length, push, view }) => ({ at, length, push, view: view.map((spot) => ({ when: spot.when, move: spot.move, scale: round(spot.zoom / 2), x: round(spot.x), y: round(spot.y) })) })))};
      const spot = ({ scale, x, y }) => ({ scale, x, y });
      // The same place, a little closer. Around the view's middle, so the page's edge never shows.
      const closer = ({ scale, x, y }, by) => ({ scale: scale * by, x: ${FILM_W / 2} - (${FILM_W / 2} - x) * by, y: ${VIEW_H / 2} - (${VIEW_H / 2} - y) * by });
      tl.set("#band", { scaleY: ${BAND} / ${FILM_H} }, 0);
      shots.forEach((shot, i) => {
        const cam = "#cam-" + (i + 1), layer = "#layer-" + (i + 1), first = shot.view[0], next = shots[i + 1], over = shot.at + shot.length;
        if (i === 0 || shot.push) tl.set(cam, spot(first), shot.at);
        else tl.fromTo(cam, closer(first, 1.07), { ...spot(first), duration: 0.5, ease: "expo.out" }, shot.at);
        shot.view.slice(1).forEach((to) => tl.to(cam, { ...spot(to), duration: to.move, ease: "power2.inOut" }, shot.at + to.when));
        // The layer slides, not the page in it: the page is wider than the view and would cover the shot before it.
        if (shot.push && i > 0) tl.fromTo(layer, { x: ${FILM_W} }, { x: 0, duration: ${PUSH}, ease: "power3.inOut" }, shot.at);
        if (next && next.push) tl.to(layer, { x: -${FILM_W}, duration: ${PUSH}, ease: "power3.inOut" }, over);
        if (i > 0) tl.fromTo("#title-" + (i + 1) + " span", { opacity: 0, filter: "blur(6px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.14, stagger: 0.06, ease: "none" }, shot.at + (shot.push ? 0.22 : 0.02));
      });
      tl.to("#title-${shots.length} span", { opacity: 0, filter: "blur(6px)", duration: 0.12, ease: "none" }, ${round(endAt - 0.1)});
      tl.to("#band", { scaleY: 1, duration: 0.42, ease: "power3.inOut" }, ${round(endAt - 0.05)});
      tl.fromTo("${logo ? "#end-logo" : "#end-name"}", { clipPath: "inset(-10% 100% -10% 0%)" }, { clipPath: "inset(-10% 0% -10% 0%)", duration: 0.7, ease: "power3.out" }, ${round(endAt + 0.4)});
${end.line1 ? `      tl.fromTo("#end-line1", { opacity: 0, filter: "blur(8px)" }, { opacity: 1, filter: "blur(0px)", duration: 0.2, ease: "none" }, ${round(endAt + 1)});\n` : ""}${end.line2 ? `      tl.fromTo("#end-line2", { opacity: 0 }, { opacity: 1, duration: 0.25, ease: "none" }, ${round(endAt + 1.35)});\n` : ""}      window.__timelines = window.__timelines || {};
      window.__timelines["main"] = tl;
    </script>
  </body>
</html>
`;
  fs.writeFileSync(path.join(film, "index.html"), html);
  fs.writeFileSync(path.join(film, "cuts.json"), JSON.stringify([...shots.slice(1).map((shot) => shot.at), endAt]));
  console.log(`Film written: ${total.toFixed(1)} s, ${shots.length} shots.`);
  for (const shot of shots) console.log(`  ${shot.at.toFixed(1).padStart(5)} s  ${shot.length.toFixed(1)} s  ${shot.title}`);
  if (spoken.size) console.log("Narration. Speech recognition read it back, because you can't hear it:");
  for (const { where, shot, at: when, seconds, said, heard, same } of spoken.values()) {
    console.log(`  ${((shot === "end" ? endAt : shots[shot].at) + when).toFixed(1).padStart(5)} s  ${seconds.toFixed(1)} s  ${where}: ${said ?? "your recording"}`);
    if (said) console.log(same ? "                 heard the same" : `                 heard: ${heard ?? "(not read back)"}`);
  }
  for (const note of notes) console.log("- " + note);
  if (notes.some((note) => note.startsWith("PRIVATE"))) process.exitCode = 1;
}

function render(work, out) {
  if (!out) fail("Say where to save the video: render <work> <out.mp4>");
  const film = path.join(work, "film");
  if (!fs.existsSync(path.join(film, "index.html"))) fail("Use `build` first.");
  const checked = npx(["check", "--json"], film);
  let report;
  try { report = JSON.parse(checked.stdout.slice(checked.stdout.indexOf("{"))); } catch { fail("HyperFrames' check didn't finish: " + (checked.stderr || checked.stdout).slice(-900)); }
  const errors = Object.entries(report).flatMap(([part, value]) => (value?.findings || value?.issues || []).filter((item) => (item.severity || item.level) === "error").map((item) => `${part}: ${item.message}`));
  if (errors.length || report.ok === false) fail("HyperFrames' check found errors:\n" + (errors.join("\n") || JSON.stringify(report).slice(0, 1500)));
  const made = npx(["render", "--output", "film.mp4", "--fps", String(FPS), "--quality", "high"], film);
  if (made.status || !fs.existsSync(path.join(film, "film.mp4"))) fail("The render failed: " + (made.stderr + made.stdout).slice(-1500));
  const target = path.resolve(out);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.renameSync(path.join(film, "film.mp4"), path.join(work, "film.mp4"));
  fs.copyFileSync(path.join(work, "film.mp4"), target);
  const facts = JSON.parse(run("ffprobe", ["-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration,size", "-of", "json", target]).stdout);
  const seconds = +facts.format.duration, picture = facts.streams.find((item) => item.codec_type === "video");
  const loud = /max_volume: (.*)/.exec(run("ffmpeg", ["-hide_banner", "-i", target, "-af", "volumedetect", "-vn", "-f", "null", "-"]).stderr)?.[1];
  const count = Math.ceil(seconds);
  const picked = path.join(work, "shots", "film.png");
  ffmpeg(["-i", target, "-vf", `fps=1,scale=640:-2,tile=4x${Math.ceil(count / 4)}:padding=4:color=red`, "-frames:v", "1", picked]);
  console.log(`${target}\n${picture.width} x ${picture.height}, ${seconds.toFixed(1)} s, ${(facts.format.size / 1e6).toFixed(1)} MB, loudest sound ${loud || "none"}`);
  console.log(`Look at one picture per second of it: ${picked}`);
  const cuts = readJson(path.join(film, "cuts.json"));
  console.log(`And at each change of shot, one per row (0.1 s before, then 0.1, 0.25 and 0.6 s after): ${filmSheet(work, cuts.flatMap((cut) => [-0.1, 0.1, 0.25, 0.6].map((by) => cut + by)), 4, path.join(work, "shots", "film-cuts.png"))}`);
}

const [command, folder, ...rest] = process.argv.slice(2);
if (command === "check") check();
else if (!command || !folder) { console.log(HELP); process.exitCode = command ? 1 : 0; }
else {
  const work = path.resolve(folder);
  const option = (name, usual) => { const i = rest.indexOf("--" + name); return i < 0 ? usual : Number(rest[i + 1]); };
  if (command === "start") { fs.mkdirSync(work, { recursive: true }); await start(work, { width: option("width", 1440), height: option("height", 810), dark: rest.includes("--dark") }); process.exit(process.exitCode || 0); }
  else if (command === "do") await step(work, "/run", rest[0] ? fs.readFileSync(rest[0], "utf8") : fs.readFileSync(0, "utf8"));
  else if (command === "status") await step(work, "/status");
  else if (command === "stop") await step(work, "/quit");
  else if (command === "import") importVideo(work, rest[0], rest[1]);
  else if (command === "sheet") sheet(work, ...rest);
  else if (command === "build") await build(work);
  else if (command === "render") render(work, rest[0]);
  else if (command === "clean") { if (fs.existsSync(path.join(work, "recorder.json"))) fail("The recording browser is still open. Use `stop` first."); fs.rmSync(path.join(work, "takes"), { recursive: true, force: true }); fs.rmSync(path.join(work, "node_modules"), { recursive: true, force: true }); console.log("The raw takes are deleted."); }
  else fail(`There is no command "${command}".\n\n${HELP}`);
}
