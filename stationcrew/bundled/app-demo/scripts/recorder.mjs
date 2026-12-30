// Keeps one hidden Chrome or Edge open and records it. Started by `demo.mjs start`; steps arrive on 127.0.0.1.
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";

const work = path.resolve(process.argv[2]);
const { width: W, height: H, dark } = JSON.parse(process.argv[3]);
const SCALE = 2; // Recorded at twice the page size, so close-ups stay sharp.
const IDLE_MS = 45 * 60_000;
const { chromium } = createRequire(path.join(work, "package.json"))("playwright-core");
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

// Words that should not end up in a video by accident.
const secrets = new Set([os.homedir(), os.userInfo().username, os.hostname()]);
for (const key of ["user.email", "user.name"]) {
  try { secrets.add(execFileSync("git", ["config", key], { cwd: work, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim()); } catch {}
}
const privateWords = [...secrets].filter((word) => word && word.length > 3).map((word) => word.toLowerCase());

async function launch() {
  const args = ["--force-color-profile=srgb", `--force-device-scale-factor=${SCALE}`, `--window-size=${W},${H + 200}`];
  const own = process.env.APP_DEMO_BROWSER;
  const tries = own ? [{ executablePath: own }] : [{ channel: "chrome" }, { channel: "msedge" }, { channel: "chromium" }];
  let last;
  for (const how of tries) {
    try { return await chromium.launch({ ...how, headless: true, args }); } catch (error) { last = error; }
  }
  throw new Error("No Chrome or Edge could be started. Install one, or set APP_DEMO_BROWSER to its program file.\n" + last);
}

const browser = await launch();
const ctx = await browser.newContext({ viewport: null, colorScheme: dark ? "dark" : "light" });
ctx.setDefaultTimeout(8000);
await ctx.addInitScript(() => {
  if (window !== top) return;
  // Hidden Chrome draws no mouse pointer, so the page gets one that follows the real mouse events.
  const add = () => {
    if (document.getElementById("app-demo-pointer")) return;
    const pointer = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    pointer.id = "app-demo-pointer";
    pointer.setAttribute("viewBox", "0 0 24 24");
    pointer.setAttribute("aria-hidden", "true");
    const shape = document.createElementNS("http://www.w3.org/2000/svg", "path");
    for (const [name, value] of Object.entries({ d: "M5 2.5 L5 19.5 L9.6 15.4 L12.6 22 L15.6 20.7 L12.7 14.2 L18.8 13.8 Z", fill: "#1c1c1b", stroke: "#fff", "stroke-width": "1.6", "stroke-linejoin": "round" })) shape.setAttribute(name, value);
    pointer.append(shape);
    Object.assign(pointer.style, { position: "fixed", left: "-60px", top: "-60px", width: "34px", height: "34px", zIndex: "2147483647", pointerEvents: "none", transformOrigin: "20% 10%", transition: "scale .09s" });
    document.documentElement.append(pointer);
    addEventListener("mousemove", (event) => { pointer.style.left = event.clientX - 7 + "px"; pointer.style.top = event.clientY - 3.5 + "px"; }, true);
    addEventListener("mousedown", () => { pointer.style.scale = ".8"; }, true);
    addEventListener("mouseup", () => { pointer.style.scale = "1"; }, true);
  };
  if (document.readyState === "loading") addEventListener("DOMContentLoaded", add); else add();
});
const page = await ctx.newPage();
const cdp = await ctx.newCDPSession(page);
{
  const { windowId, bounds } = await cdp.send("Browser.getWindowForTarget");
  const [innerW, innerH] = await page.evaluate(() => [innerWidth, innerHeight]);
  await cdp.send("Browser.setWindowBounds", { windowId, bounds: { width: bounds.width + W - innerW, height: bounds.height + H - innerH } });
}

let take = null;
let pos = { x: W * 0.6, y: H + 30 };
page.on("domcontentloaded", () => page.mouse.move(pos.x, pos.y).catch(() => {}));
cdp.on("Page.screencastFrame", ({ data, metadata, sessionId }) => {
  if (take) {
    const name = String(take.frames++).padStart(6, "0") + ".jpg";
    take.writes.push(fs.promises.writeFile(path.join(take.dir, name), Buffer.from(data, "base64")));
    fs.appendFileSync(path.join(take.dir, "times.txt"), `${name} ${metadata.timestamp}\n`);
  }
  setTimeout(() => cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {}), 30);
});

function findPrivate(words) {
  const found = [];
  const look = (text, node, range) => {
    const word = text && words.find((item) => text.toLowerCase().includes(item));
    if (!word) return;
    for (const box of (range || node).getClientRects()) {
      if (box.width && box.height && box.bottom > 0 && box.right > 0 && box.top < innerHeight && box.left < innerWidth) found.push({ word, box: [box.x, box.y, box.width, box.height].map(Math.round) });
    }
  };
  const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
  for (let node; (node = walker.nextNode()); ) {
    if (!words.some((item) => node.data.toLowerCase().includes(item))) continue;
    const range = document.createRange();
    const at = Math.min(...words.map((item) => node.data.toLowerCase().indexOf(item)).filter((index) => index >= 0));
    range.setStart(node, at);
    range.setEnd(node, node.data.length);
    look(node.data, node.parentElement, range);
  }
  for (const field of document.querySelectorAll("input:not([type=password]), textarea")) look(field.value, field);
  return found.slice(0, 20);
}
async function watchPrivate(current) {
  while (take === current) {
    const time = Date.now() / 1000;
    const hits = await page.evaluate(findPrivate, privateWords).catch(() => []);
    if (hits.length) {
      current.private += hits.length;
      fs.appendFileSync(path.join(current.dir, "private.jsonl"), hits.map((hit) => JSON.stringify({ time, ...hit })).join("\n") + "\n");
    }
    await sleep(500);
  }
}

const find = (target) => (typeof target === "string" ? page.locator(target).first() : target);
const counts = {};
const count = (name) => name + (counts[name] = (counts[name] || 0) + 1);
const r = {
  sleep,
  /** Starts a take. Name it after what it shows. */
  async start(name) {
    if (take) throw new Error(`Take "${take.name}" is still recording. Call r.stop() first.`);
    if (name === "film") throw new Error("\"film\" means the finished film. Give the take another name.");
    if (!/^[\w-]+$/.test(name)) throw new Error("A take's name may hold letters, digits, - and _.");
    const dir = path.join(work, "takes", name);
    fs.rmSync(dir, { recursive: true, force: true });
    fs.mkdirSync(dir, { recursive: true });
    for (const key of Object.keys(counts)) delete counts[key];
    take = { name, dir, frames: 0, writes: [], private: 0, from: Date.now() };
    await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: W * SCALE, maxHeight: H * SCALE, everyNthFrame: 1 });
    // A still page sends no picture by itself. This moves nothing, but makes Chrome draw once.
    await page.mouse.move(pos.x + 1, pos.y);
    await page.mouse.move(pos.x, pos.y);
    const done = take;
    for (let i = 0; i < 40 && !done.frames; i++) await sleep(50);
    watchPrivate(done);
  },
  async stop() {
    if (!take) throw new Error("Nothing is being recorded.");
    r.mark("end");
    const done = take;
    await cdp.send("Page.stopScreencast");
    take = null;
    await Promise.all(done.writes);
    const seconds = +((Date.now() - done.from) / 1000).toFixed(1);
    return { take: done.name, seconds, frames: done.frames, marks: marksOf(done.name), ...(done.private ? { warning: `Your user name, folder path or email was on the page in this take. See takes/${done.name}/private.jsonl; keep it out of the shots or record again without it.` } : { note: "No user name, folder path or email in this take's page text." }) };
  },
  /** Notes a moment by name, to cut by later. */
  mark(name) { if (take) fs.appendFileSync(path.join(take.dir, "marks.txt"), `${Date.now() / 1000} ${name}\n`); },
  async move(x, y, ms = 650) {
    const from = { ...pos };
    const began = Date.now();
    for (let part = 0; part < 1; ) {
      part = Math.min(1, (Date.now() - began) / Math.max(ms, 1));
      const ease = part < 0.5 ? 4 * part ** 3 : 1 - (-2 * part + 2) ** 3 / 2;
      await page.mouse.move(from.x + (x - from.x) * ease, from.y + (y - from.y) * ease);
      if (part < 1) await sleep(10);
    }
    pos = { x, y };
  },
  /** The place of an element on the page: [x, y, width, height]. Use it for a shot's "show". */
  async box(target) {
    const box = await find(target).boundingBox();
    if (!box) throw new Error("That element isn't visible.");
    return [box.x, box.y, box.width, box.height].map(Math.round);
  },
  async click(target, { ms = 650, dx = 0.5, dy = 0.5 } = {}) {
    if (![dx, dy].every((part) => part >= 0 && part <= 1)) throw new Error("dx and dy say where in the element to click, from 0 (left, top) to 1 (right, bottom). They aren't pixels.");
    await find(target).scrollIntoViewIfNeeded();
    const [x, y, w, h] = await r.box(target);
    if (x + w * dx < 0 || x + w * dx > W || y + h * dy < 0 || y + h * dy > H) throw new Error("That place is outside the visible page, so the click would hit nothing.");
    await r.move(x + w * dx, y + h * dy, ms);
    await sleep(110);
    r.mark(count("click"));
    await page.mouse.down();
    await sleep(70);
    await page.mouse.up();
  },
  /** Types into the field that has the focus. ms is the time per letter. */
  async type(text, ms = 45) {
    r.mark(count("type"));
    for (const letter of text) { await page.keyboard.type(letter); await sleep(ms * (0.6 + Math.random() * 0.8)); }
    r.mark(count("typed"));
  },
  /** Replaces what a field holds, as a person would: click, select all, type. */
  async replace(target, text, ms = 45) {
    await r.click(target);
    await sleep(120);
    await page.keyboard.press("ControlOrMeta+A");
    await sleep(180);
    await r.type(text, ms);
  },
  async scroll(distance, ms = 900) {
    const steps = Math.max(1, Math.round(ms / 16));
    for (let i = 0; i < steps; i++) { await page.mouse.wheel(0, distance / steps); await sleep(14); }
  },
  async until(test, ms = 60_000) {
    for (const began = Date.now(); Date.now() - began < ms; await sleep(200)) if (await test()) return true;
    return false;
  },
  /** Saves a picture of the page at its own size, to look at. */
  async shot(name) {
    const file = path.join(work, "shots", name + ".png");
    await page.screenshot({ path: file, scale: "css" });
    return file;
  },
};
function marksOf(name) {
  const dir = path.join(work, "takes", name);
  if (!fs.existsSync(path.join(dir, "times.txt")) || !fs.existsSync(path.join(dir, "marks.txt"))) return {};
  const zero = +fs.readFileSync(path.join(dir, "times.txt"), "utf8").split(/\s/)[1];
  return Object.fromEntries(fs.readFileSync(path.join(dir, "marks.txt"), "utf8").trim().split("\n").map((line) => [line.slice(line.indexOf(" ") + 1), +(parseFloat(line) - zero).toFixed(2)]));
}

// Steps are code, so only a caller that knows the key may send them. Web pages can't: they can't read it or set the header.
const key = crypto.randomBytes(24).toString("hex");
const Step = Object.getPrototypeOf(async () => {}).constructor;
let job = null;
let stepNumber = fs.readdirSync(path.join(work, "steps")).length;
let used = Date.now();
const state = () => ({ running: !!job && !job.done, recording: take?.name ?? null, ...(take ? { marks: marksOf(take.name) } : {}), ...(job?.done ? job.answer : {}) });
async function run(code) {
  job = { done: false };
  const mine = job;
  try {
    const result = await new Step("page", "ctx", "r", code)(page, ctx, r);
    fs.writeFileSync(path.join(work, "steps", String(++stepNumber).padStart(2, "0") + ".js"), code);
    mine.answer = { ok: true, result };
  } catch (error) {
    mine.answer = { ok: false, error: String(error?.stack || error).replace(/\x1b\[\d+m/g, "").slice(0, 1200) };
    if (take) {
      mine.answer.note = `The take "${take.name}" was stopped here. Reset the app's data and record it again.`;
      await r.stop().catch(() => {});
    }
  }
  mine.done = true;
}
const server = http.createServer(async (request, response) => {
  const answer = (status, body) => { response.writeHead(status, { "content-type": "application/json" }); response.end(JSON.stringify(body, null, 1)); };
  if (request.headers["x-app-demo-key"] !== key) return answer(403, { ok: false, error: "Wrong key." });
  used = Date.now();
  let body = "";
  for await (const chunk of request) body += chunk;
  if (request.url === "/quit") { answer(200, { ok: true }); return quit(); }
  if (request.url === "/run") {
    if (job && !job.done) return answer(409, { ok: false, error: "The step before this one is still running. Use `status` to follow it." });
    run(body);
  }
  // Answers after 80 seconds even if the step goes on, because agents' commands have a time limit.
  for (const began = Date.now(); job && !job.done && Date.now() - began < 80_000; ) await sleep(100);
  answer(200, state());
});
async function quit() {
  fs.rmSync(path.join(work, "recorder.json"), { force: true });
  await browser.close().catch(() => {});
  process.exit(0);
}
browser.on("disconnected", quit);
process.on("SIGTERM", quit);
setInterval(() => { if (Date.now() - used > IDLE_MS && (!job || job.done)) quit(); }, 60_000);
server.requestTimeout = 0;
server.listen(0, "127.0.0.1", () => {
  fs.writeFileSync(path.join(work, "recorder.json"), JSON.stringify({ port: server.address().port, pid: process.pid, key, width: W, height: H }), { mode: 0o600 });
});
