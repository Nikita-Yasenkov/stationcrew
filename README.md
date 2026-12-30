<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/combined-dark.svg">
    <img src="docs/brand/combined-light.svg" alt="stationcrew" width="340">
  </picture>
</h1>

<p align="center"><b>Your coding team, on your own computer.</b></p>

<p align="center">
  Give the master a goal, and a team of Claude Code, Codex and Cursor agents plans, builds, tests and researches it with you, from your browser.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-282622?style=flat-square" alt="License: Apache-2.0"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-282622?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-282622?style=flat-square" alt="Windows | macOS | Linux">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#features">Features</a> ·
  <a href="#security-and-privacy">Security</a> ·
  <a href="#documentation">Docs</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/workspace-dark.png">
  <img src="docs/images/workspace-light.png" alt="The stationcrew workspace: chats grouped by project on the left, the open chat in the middle, and the Crew list showing which agents are working, done or waiting for you" width="100%">
</picture>

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and at least one of Claude Code, Codex or Cursor, installed and signed in.

In your project's folder, run this, then open the link it prints:

```bash
uvx --from git+https://github.com/Nikita-Yasenkov/stationcrew stationcrew
```

Or clone it and run it from the clone:

```bash
git clone https://github.com/Nikita-Yasenkov/stationcrew
cd stationcrew
uv run stationcrew
```

stationcrew isn't on PyPI or npm yet. Once it is, `uvx stationcrew` and `npx stationcrew` will do the same thing.

The first start asks which provider is your default, and whether to begin with the default team or only the master. Setup, flags and the access link are in [docs/install.md](docs/install.md).

## How it works

1. **Give one goal.** Write it in the master chat, like you would to a colleague. Small questions the master answers itself.
2. **The master splits it.** It hands parts to the planner, implementer, tester and researcher. Several agents work at the same time, each on its own files.
3. **You answer and review.** Questions from any agent and every result come back to the same chat. The others keep working while one waits for you.

## Features

### Mix providers

Claude Code, Codex and Cursor agents work in one team, through the CLIs you already pay for and sign in to. Each agent has its own model and effort, and you can move one to another provider for a single chat.

### Agents in parallel, and they ask you

The master runs several agents at once, including copies of one (`implementer-2`, `implementer-3`). Any agent can ask you something while the others go on. You can stop one agent and resume it later, or give its task to another.

<img src="docs/images/chat-handoffs.png" alt="A chat where the master hands parts of a goal to the planner, implementer and tester, with a bar under the reply showing who worked and for how long" width="100%">

### A browser you share with the agents

Agents open pages, click, type, take screenshots and read the console, on websites and on your local dev servers. You watch live, and can take over a tab to sign in, then hand it back.

<img src="docs/images/browser-pane.png" alt="The Browser pane beside the chat, with a pointer where the agent clicks and a line saying which agent is using the tab" width="100%">

### Files, PDFs and spreadsheets

Browse, edit and compare what the agents changed. PDFs open with search and zoom; Excel and CSV files open as tables. Tag files with `@`, or attach any file with the paperclip.

<img src="docs/images/files-pane.png" alt="The Files pane showing a project's folder tree and an open file next to the chat" width="100%">

### A terminal in the project's folder

Press Ctrl+J (⌘J on macOS) for a shell in the project's folder. Terminals keep running while you are in another chat.

<img src="docs/images/terminal-pane.png" alt="The Terminal pane with a shell open in the project's folder, below the chat" width="100%">

### Projects, skills and MCP servers

Group chats into projects with one or more folders and a memory of their own. Your installed skills, Claude Code agents and MCP servers are listed and can be edited in place, and skills can be moved or copied between projects.

All of it is described in [docs/workspace.md](docs/workspace.md).

## Security and privacy

- **Local only.** There is no stationcrew cloud. The server only answers on your computer, blocks other websites, and needs your access link.
- **Keys stay with you.** When a task needs an API key, it stays in your environment and is not sent to the agents.
- **A separate browser.** Agents use their own hidden Chrome or Edge, not your tabs or sign-ins.
- **Agents act on their own.** Each CLI reviews risky actions itself. An action it doesn't approve is refused, because nobody is there to answer a prompt.

Details, and how to give agents full permissions, are in [docs/security.md](docs/security.md).

## Requirements

- Windows, macOS or Linux
- [uv](https://docs.astral.sh/uv/getting-started/installation/); it downloads Python 3.11 or newer if needed
- At least one provider: Claude Code, Codex or the Cursor CLI, signed in
- Google Chrome or Microsoft Edge, for the Browser pane

## Documentation

- [Install and setup](docs/install.md): requirements, providers, `stationcrew setup`, flags and the access link
- [The workspace](docs/workspace.md): chats, projects, agents, Files, Browser, Terminal, skills and MCP servers
- [Security and privacy](docs/security.md): access, agent permissions, where your data is
- [Command line](docs/cli.md): terminal commands, the roster, controller commands and importing old goals
- [Development](docs/development.md): running tests, building, and the npm package

## Contributing

Issues and pull requests are welcome. Start with [docs/development.md](docs/development.md); coding agents should read [AGENTS.md](AGENTS.md) first.

## License

[Apache-2.0](LICENSE)
