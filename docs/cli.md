# Command line

[Back to the README](../README.md)

Most of the time you use the browser. These commands are for the terminal and for scripts. `stationcrew --help` lists them too.

## Starting and setup

```text
stationcrew [--port 8765]     start the browser UI
stationcrew setup [--provider <provider>] [--start master|team]
stationcrew shell             type commands one after another
stationcrew --version         show the version
```

`stationcrew setup` and its flags are explained in [install.md](install.md#stationcrew-setup).

## Agent commands

Run one with `stationcrew <command>`, or several in a row in `stationcrew shell`.

| Command | What it does |
|---|---|
| `start [name]` | Start one agent, or all agents |
| `send <name> <text>` | Send a message, for example `stationcrew send claude "Reply with pong only."` |
| `status [name]` | Show status |
| `logs <name>` | Show recent log lines |
| `kill <name>` | Stop the agent and hide it from the active list; keep its chat and session |
| `restore <name>` | Bring back a killed agent with that context |
| `respawn <name>` | Keep the agent, clear its session, and start it again |
| `folder` | Choose the project folder |
| `loop` | Show the handoff loop's status |
| `stoploop` | Stop the handoff loop |
| `pause` | Pause the handoff loop after the current turn |
| `resume` | Resume a paused handoff loop |
| `interrupt <text>` | Send a new instruction into the running loop, for example `"change the current goal"` |
| `memory [text]` | Show or replace the team's `MEMORY.md` |
| `timeline` | Show the shared team timeline |
| `list` | List configured agents |
| `help` | Show the help |
| `quit` | Leave `stationcrew shell` |

Kill or respawn writes a `HANDOVER.md` that the next session can read.

## The roster

`~/.stationcrew/agents.json` stores each agent's:

- `name`
- `runtime`: its provider, `claude`, `codex` or `cursor`
- `role`
- `instructions` (optional)
- `project`: the selected project folder. Until one is chosen, each agent uses `workspace/<name>`.

The browser can add more agents. The same file holds `folders`, `projects` and `permissions`; see [workspace.md](workspace.md#projects-and-folders) and [security.md](security.md#agent-permissions).

## Controller commands

The master's messages go through a controller that understands a few commands. The master uses them itself; in the classic UI you could also type them in Master chat, and they ran directly (for example `KILL tester`).

- **`CREATE`** makes a new agent, with `ROLE:` and `INSTRUCTIONS:` on the next lines. Add `RUNTIME:` for another provider than the default one. The master uses it when a needed role is missing.

  ```text
  CREATE imagegen
  ROLE: makes images
  INSTRUCTIONS: Save every image under assets/.
  RUNTIME: codex
  ```

- **`COMMANDS`**, **`SETCOMMAND`**, **`UPDATE`** and **`MEMORY`** let the master edit its own capabilities.
- **`DONE:`** and **`ASK:`** end a handoff loop: the master is finished, or needs you.
- **`STATUS: fix_requested`** from the tester goes to the implementer, and **`STATUS: fix_done`** from the implementer goes back to the tester.

## The handoff loop and team files

The controller runs the handoff loop: the master assigns one agent, that agent's result returns to the master, and this repeats until the master replies `DONE:` or `ASK:`. In the workspace, the master can also run several agents at once; see [workspace.md](workspace.md#parallel-work).

- **Team memory** is `MEMORY.md` in the project's `.stationcrew` folder. It is added to every turn.
- Agents save task files under `.stationcrew/artifacts/<agent>/`.

## Import goals from the classic UI

```bash
python -m stationcrew.import_goals            # import finished goals as chats
python -m stationcrew.import_goals --dry-run  # only show what it would import
```

It imports finished goals from the original UI as chats, and skips goals it already imported. From a clone, put `uv run` in front.

## Legacy: the classic UI

The classic UI at `/classic` is being removed. Until then it works like this; the [workspace](workspace.md) replaces all of it.

- Each agent has a name, provider and role. You create agents, chat with them, and kill or respawn a stuck one. Kill hides the agent and keeps its chat and session; **Past agents** lists killed agents so you can restore them.
- Type `/` in the chat box to see the skills and insert one into the message.
- **Choose folder** opens a folder dialog and sets the project folder the agents work in.
- **Master chat** is the control thread. Ask a question or give the team a goal there, and the message goes to the orchestrator. Controller commands typed there run directly. If a task needs an API key that is not set, Master chat asks you to set it up.
- **Commands** edits the default protocol and lets you add more commands.
- **Team thread** shows every agent message in one feed. Each agent still has its own chat.
- **Team memory** edits `MEMORY.md`.
- While a loop is running, **Pause** holds the next handoff. A later Master chat message starts another loop instead of interrupting the current one.
- If the orchestrator or a needed agent is busy, the controller spawns another agent with that role.
