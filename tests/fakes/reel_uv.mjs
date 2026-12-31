// Stands in for uv and the drawing program it runs. It takes a task from its input and answers as draw_local.py does.
// REEL_UV: "empty" has none of the programs yet, "full" runs out of memory after one picture, "panels" never gets a scene right.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";

const args = process.argv.slice(2), how = process.env.REEL_UV;
const tell = (what) => console.log(JSON.stringify(what));
const lines = readline.createInterface({ input: process.stdin });
lines.on("close", () => process.exit(1)); // as the real one does when its input ends
lines.once("line", (line) => {
  const task = JSON.parse(line), secrets = ["GEMINI_API_KEY", "GOOGLE_API_KEY", "ELEVENLABS_API_KEY"].filter((name) => process.env[name]);
  fs.appendFileSync(process.env.REEL_LOG, JSON.stringify({ uv: args, secrets, card: process.env.CUDA_VISIBLE_DEVICES, ...task }) + "\n");
  if (how === "empty" && args.includes("--offline")) { console.error("error: torch was not found in the cache, and the network is disabled"); process.exit(1); }
  if (task.do === "check") tell({ ready: true });
  if (task.do === "download") for (const name of task.files) {
    const file = path.join(task.cache, `models--${task.repo.replace("/", "--")}`, "snapshots", task.revision, name);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, "");
    tell({ got: name });
  }
  for (const [n, job] of (task.jobs || []).entries()) {
    if (how === "full" && n) { console.error("Traceback (most recent call last):\ntorch.OutOfMemoryError: CUDA out of memory."); process.exit(1); }
    fs.mkdirSync(path.dirname(job.file), { recursive: true });
    spawnSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", `gradients=s=${job.width}x${job.height}:seed=${n + 1}:n=4:d=1`, "-frames:v", "1", "-update", "1", job.file]);
    tell({ drawn: n, seconds: 1, tries: how === "panels" ? 3 : 1, panels: how === "panels" && job.scene });
  }
  process.exit(0);
});