#!/usr/bin/env node
// Starts the Python program of the same version through uv.
"use strict";

const { spawn } = require("node:child_process");
const { existsSync } = require("node:fs");
const { homedir } = require("node:os");
const path = require("node:path");
const { version } = require("./package.json");

const windows = process.platform === "win32";

function findUvx() {
  const name = windows ? "uvx.exe" : "uvx";
  // uv's installer uses the last two folders, which an already open terminal may not have on its PATH.
  const folders = [
    ...(process.env.PATH || "").split(path.delimiter),
    path.join(homedir(), ".local", "bin"),
    path.join(homedir(), ".cargo", "bin"),
  ];
  return folders.filter(Boolean).map((folder) => path.join(folder, name)).find((file) => existsSync(file));
}

const uvx = findUvx();
if (!uvx) {
  console.error(
    "stationcrew needs uv, a small tool that runs Python programs. Install it, then run this again:\n\n  " +
      (windows
        ? 'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
        : "curl -LsSf https://astral.sh/uv/install.sh | sh") +
      "\n\nMore ways to install it: https://docs.astral.sh/uv/getting-started/installation/",
  );
  process.exit(1);
}

// STATIONCREW_PACKAGE runs a local build instead of the published one.
const source = process.env.STATIONCREW_PACKAGE || `stationcrew==${version}`;
const child = spawn(uvx, ["--from", source, "stationcrew", ...process.argv.slice(2)], {
  stdio: "inherit",
  env: { ...process.env, STATIONCREW_STARTED_BY: "npx" }, // so the page can show how to start it again
});
// Ctrl+C reaches the child too. Wait for it, so it can shut down properly.
process.on("SIGINT", () => {});
process.on("SIGTERM", () => child.kill("SIGTERM"));
child.on("error", (error) => {
  console.error(`Could not start uv: ${error.message}`);
  process.exit(1);
});
child.on("exit", (code) => process.exit(code ?? 1));
