# stationcrew

Run a team of coding agents (Claude Code, Codex, Cursor) on your own computer, from the browser.

## Start

In your project's folder, run one of these, then open the link it prints:

```
uvx stationcrew
npx stationcrew
```

Both need [uv](https://docs.astral.sh/uv/getting-started/installation/), and at least one of the providers (Claude Code, Codex or Cursor) under [Requirements](#requirements).

The first start asks two questions: which provider is your default, and whether to begin with the default team or only the master. The master, the default team and agents the master creates use the default provider. To change it, or to add missing default agents, run `stationcrew setup`; it never removes an agent. In scripts, `stationcrew setup --provider codex --start master` asks nothing (`--start team` for the default team). Without a terminal, the first start uses the default team on the first provider it finds.

## How it works

Each agent has a name, provider, and role. Use the browser UI to create agents, chat with them, and kill or respawn a stuck agent. Kill hides the agent and keeps its chat and session. Use **Past agents** to list killed agents and restore them. Type `/` in the chat box to see available skills and insert one into the message. Use **Choose folder** to open a folder dialog and set the project folder the agents work in. **Master chat** is the control thread: ask a question or give the team a goal there, and the message goes to the orchestrator. Type a controller command such as `KILL tester` in Master chat to run it directly. Create a new agent from Master chat with `CREATE`, for example `CREATE imagegen` plus `ROLE:` and `INSTRUCTIONS:` on the next lines. Add `RUNTIME:` to use another provider than the default one. The orchestrator can use the same `CREATE` command when a needed role is missing. Master chat can also edit its own capabilities with `COMMANDS`, `SETCOMMAND`, `UPDATE`, and `MEMORY`. If a task needs an API key that is not set, Master chat asks you to set it up. The key stays in your environment and is not sent to the agents. **Commands** edits the default protocol and lets you add more commands. **Team thread** shows every agent message in one feed. Each agent still has its own chat. The controller then runs the handoff loop: orchestrator assigns one child, the child result returns to the orchestrator, and this repeats until the orchestrator replies `DONE:` or `ASK:`. **Team memory** edits `MEMORY.md` in the project `.stationcrew` folder; that memory is injected into every turn. Agents save task files under `.stationcrew/artifacts/<agent>/`. Tester `STATUS: fix_requested` goes to the implementer, and implementer `STATUS: fix_done` goes back to the tester. Kill or respawn writes a `HANDOVER.md` the next session can read. While a loop is running, Pause holds the next handoff. A later Master chat message starts another loop instead of interrupting the current one. If the orchestrator or a needed agent is busy, the controller spawns another agent with that role.

## Browser UI

You only need to open the access link once in each browser; after that, [http://127.0.0.1:8765](http://127.0.0.1:8765) works on its own. Use `--port` for another port.

## Security and privacy

- **Access:** the server only answers on this computer, blocks requests from other websites, and requires the access link. To reset the link, delete `~/.stationcrew/state/token` and restart.
- **Agent permissions:** by default each CLI reviews risky actions itself (`auto` for Claude, `--auto-review` for Cursor, `--approve-for-me` for Codex). An action it doesn't approve is refused, because nobody is there to answer a prompt. To let Claude and Cursor agents skip all checks, set `"permissions": "full"` in `~/.stationcrew/agents.json`. Only do that in folders you can afford to lose.
- **Private files:** your agents and folders (`agents.json`), chats, sessions and access token (`state/`) are in `.stationcrew` in your home folder. Set `STATIONCREW_HOME` to use another folder.
- **Browser:** it is a separate, hidden Chrome or Edge, so agents can't see your own browser's tabs or sign-ins. If you sign in to a site in the Browser panel, agents in every chat can use that account. Sign-ins stay in `~/.stationcrew/state/browser-profile/`; to clear them, stop the controller and delete that folder.
- **Project files:** `.stationcrew/` ignores itself in git. Delete `.stationcrew/.gitignore` to share team memory and task files. An older `.local-agents` folder is renamed automatically.

### The workspace

The main page shows your chats, grouped by project, next to the chat you have open. **Files**, **Browser**, **Terminal** and **Crew** open in panes beside it, also in a new chat before your first message. What you open there stays open when you send it. **Team** (agents, skills, commands, memory), **Connections** (providers, MCP servers) and **Settings** are below the chat list. Press Ctrl+K (⌘K on macOS) to search for anything, and Ctrl+/ for the other shortcuts.

If stationcrew stops, the page shows the command that starts it again and reconnects by itself. The previous page is at [http://127.0.0.1:8765/old](http://127.0.0.1:8765/old) for now, with the same chats and settings, and the original UI at [http://127.0.0.1:8765/classic](http://127.0.0.1:8765/classic).

- Each chat has its own master session. The master answers itself or hands off to presets, and every agent's result is posted in that chat.
- **Agents** holds the presets. A chat gets its own copy of a preset the first time the master uses it. Preset edits apply to existing chats from their next turn.
- An agent the master creates is added to **Agents**, so every chat can use it. When the master changes an agent, that applies to its own chat only.
- Each chat has its own folder. The project menu at the top sets it for a new chat and pins the folders you use most (saved as `folders` in `~/.stationcrew/agents.json`). To move an existing chat, use **Move to another project** in its menu. New chats start in the folder you chose last. After a switch, the master rereads the chat's history, because CLI sessions belong to one folder. Team memory is per folder.
- Press **New project** above the chat list to make a project with a name and one or more folders, such as a website and its server, and say in a few words what each folder is for. Its folders are listed under its name; press them, or the plus and folder button, to change them. That button also turns a plain folder into a project and brings its chats along. A new project doesn't take over chats its folders already have; move those with **Move to another project**. **Remove project** keeps the chats and deletes no files. Agents start in the first folder and can read and change files in all of them. They are told to follow each folder's own `AGENTS.md` or `CLAUDE.md`. Folders inside one another can't be combined. A folder that is missing is left out until it is back; if it is the one agents start in, you are asked to put it back or move the chat. Taking a folder out deletes nothing. The master names the folder for each task, and you see it on the agent's line.
- A project has a memory of its own, saved on this computer. Agents read it first, then the memory of the folder their task is in, which is the same in every project that has that folder. Edit both under **Team > Memory**. Projects are saved on this computer only, as `projects` in `~/.stationcrew/agents.json`.
- Each agent has a usual model, set on **Agents**. The model button in the message box changes the master or any other agent for that chat only, from its next turn. It can also move that agent to another installed provider (Claude Code, Codex or Cursor) to use its models; the agent then starts a new session there and reads the chat's history first. Next to the model you can choose how much effort Claude Code and Codex put into thinking: more effort is slower and uses more of your plan. Cursor has the effort in its model names. "Default" is whatever the CLI itself is set to.
- Under each reply that several agents worked on, a bar shows who worked and for how long.
- The master can run several agents of a chat at the same time, including any number of copies of one agent (`implementer-2`, `implementer-3` and so on). It continues when all of them are done. Agents in a chat share its folders, so the master is told never to give two of them the same files. Switch **Can run in parallel** off under **Team** for an agent that must work alone.
- Any number of chats can work at once, and chats in the same folder edit the same files. There is no limit on agents or handoffs either, so a goal can use a lot of your plan; **Stop** ends it.
- A message sent while an agent is working is read when that turn ends. **Stop** ends the turn immediately.
- You can also stop one agent while the others go on. Its task then waits: resume it, give it to another agent, or go on without it. A failed agent can try again until the others are done. After a restart of stationcrew, agents that were working wait in the same way, and nothing starts by itself.
- Any agent can ask you something while the others go on. Its question appears in the chat, the crew and the list of chats that need you; your answer goes straight to that agent, and it continues in the same session. The message box still writes to the master: if everyone left is waiting for you, it reads the message at once, together with the open questions, and those questions close.
- If a run fails because its provider is signed out, the agent is paused instead, the master too. Sign in from the card, and everyone who was paused goes on by itself; or use another provider in this chat. Whether you are signed in is the provider's own answer, so other failures, such as a usage limit, still show as failures.
- If a working agent gives no output and does not use the browser for 10 minutes, the chat says so and shows its last step. Keep waiting, restart it (it goes on in the same session), or give its task to another agent. Nothing is ended because it takes long. To have stationcrew restart such an agent by itself, once in each request, switch it on in Settings → Agents.
- `python -m stationcrew.import_goals` imports finished goals from the original UI as chats. It skips goals it already imported, and `--dry-run` previews.
- **Browser** opens a live web page beside the chat. Agents can open pages, click, type, take screenshots and read the console, on websites and on your local dev servers. It opens only when you click **Browser**. You can click and type in the page too, for example to sign in. While an agent uses the page, a pointer shows where it clicks, and **What the agent did** lists its steps. Each agent has its own tabs, as many as it needs, and the first one continues in those you opened. A link that opens a new window becomes a tab too. You can look at one tab while the agent works in another, and open tabs of your own with **+**. File downloads and uploads don't work, and only web addresses open, not local files. A tab closes after 30 minutes without use.
- The line below the page says who is using it. While an agent works there, choose **Take over** to click and type yourself, for example to sign in. The agent's browser tools then can't act on that tab, read it or take screenshots of it until you choose **Hand to** and the agent's name. It can go on in its other tabs meanwhile. If it waits for the page and you have closed the panel, the chat tells you.
- Type `@` and a few letters to tag a file or folder of the project, in a message or in an answer to an agent. Tags show as labels above the text and stay with an unsent message. Every agent that works on the message gets their paths and reads the files itself, so save your changes first; stationcrew asks if you forgot. The list leaves out what git ignores. You can also press **+** beside a file in Files, or above an open file; with lines selected, it tags only those lines and sends their text along. Your next message starts without tags.
- Attach a file from anywhere on your computer with the paperclip, by dropping it on the message box, or by pasting a screenshot, also in an answer to an agent. stationcrew copies it, and when you send the message the copy goes to `.stationcrew/attachments` in the project, where git ignores it. Your agents' providers can read what you attach. There is no size limit, but agents may read only a part of a large file. Moving a chat to another project takes its attachments along, and deleting it deletes them; your own files stay as they are.
- **Files** opens that chat's folder beside the chat. In a project with several folders it shows them all, and its search looks in all of them. File paths in agents' messages open there too; if a path fits several files, you pick one. Each file opens once, so text you haven't saved is there in every project that has the file. Edit a file and save it with Ctrl+S (⌘S on macOS). Unsaved text is kept when you close the page. If an agent changed the file meanwhile, you compare both versions and pick one; saving never replaces the agent's version by itself. Files over 1 MB can only be read.
- Right-click a file or folder in **Files** to open it in your browser, show it in File Explorer, Finder or your file manager, open a terminal there, cut, copy, paste, rename or delete it, or copy its path. Folders also have **New file** and **New folder**. F2, Delete and Ctrl+C, X and V (⌘ on macOS) work too. Open tabs follow a renamed or moved file, nothing is ever overwritten, and what you delete goes to the Recycle Bin or trash. On Linux this needs `xdg-utils` and `gio`.
- PDFs open in **Files** too, from the folder, a reply or an attachment. You can scroll, zoom, search, go to a page and copy text; click the percentage to fit the width. When an agent changes the PDF, it is shown again at the same place. If it needs a password, stationcrew asks and doesn't save it. Scripts inside a PDF never run.
- **Fill in a form** in a PDF by clicking its fields. **Save**, Ctrl+S (⌘S) or going on to something else in stationcrew saves it, and nothing else in the PDF changes. Sums that a form works out with its own scripts stay empty. Signed PDFs can only be read.
- Excel files (`.xlsx`, `.xlsm`, `.xls`) and `.csv` files open as tables, with their sheets as tabs. Select a cell to see its formula. A `.csv` can be edited as text with the pencil. Charts, pictures, notes, colors and hidden rows aren't shown, and macros never run. stationcrew doesn't calculate: a formula that has no result in the file is shown as it is, which is common in files agents make. Up to 600,000 rows are shown, and files that unpack to more than 200 MB aren't.
- **Change a cell** in an `.xlsx` or `.xlsm` file: select it and type, or press F2 to change what is there. Enter saves it at once, Ctrl+Z (⌘Z) takes it back. Only that cell changes; charts, pictures and everything else in the file stay as they are. Formulas are written in English, such as `=SUM(A1:A9)`, and their results appear when you open and save the file in Excel. Text that is partly bold becomes plain when you change it. If someone else changed the file meanwhile, or it is open in Excel, nothing is saved. `.xls` files and protected sheets can only be read.
- Word files (`.docx`, `.docm`) open as pages, with tables, pictures, headers, footnotes and comments. Tracked changes are marked; press **Show changes** to see only the final text. It isn't an exact copy of Word: page breaks and fonts can differ. A line above the pages names what isn't shown, such as charts. Old `.doc` files can only be opened in their own program.
- **Change text** in a Word file: double-click a paragraph, or press **Change text** and click one. Enter saves, Shift+Enter starts a new line, Esc cancels. Words keep the bold, links and colors around them; pictures, notes, page numbers and layout stay, and can only be changed in Word. If the document records changes, yours is recorded too, with the author “stationcrew”. Headers, footnotes, text boxes and protected or signed files can only be read here.
- Before your first change to a PDF, Excel or Word file, stationcrew keeps a copy in `~/.stationcrew/state/documents/`. **Go back to it** above the file brings it back.
- **Open in its own program** opens a PDF, Excel, Word or PowerPoint file in the program you have for it, on the computer that runs stationcrew. It is also in the ⋯ menu. For files that can contain macros it asks first. On Linux this needs a desktop and `xdg-utils`.
- **Terminal** (Ctrl+J, ⌘J on macOS) opens a shell in the project's folder. If the project has several folders, you pick one, and each terminal's tab shows its folder. Terminals belong to their folder, so every chat with that folder shows the same ones, and they keep running while you are elsewhere. They end when you close their tab or stop stationcrew; their last output is kept in `~/.stationcrew/state/terminals/` until you close the tab. While a terminal has the keyboard, every key goes to it; F6 leaves it. On Linux and macOS, copy with Ctrl+Shift+C or ⌘C. Agents run their commands in their provider, not here.
- **Skills** lists every installed skill, including plugins, and opens its definition. Your own skills can be edited there; synced, built-in and plugin skills are read-only. Each save keeps the previous version in `~/.stationcrew/state/skill-backups/`.
- **Agents > Import** copies Claude Code agent files from `.claude/agents` in your home folder and your chat folders. Later edits to a file don't change the copy. Tool limits in a file become instructions, not enforced limits.
- **MCP servers** lists the servers configured in Claude Code, Codex and Cursor. Switching one off applies to agents here from their next turn. Your own Claude Code and Codex sessions keep it; Cursor shares the switch with its command line in that folder. **Add server** and **Remove** change the provider's own settings. Copies of the Cursor and Codex settings files, which can contain keys, are kept in `~/.stationcrew/state/mcp-backups/`.
- **Skills**, **Agents** and the `/` menu pick up additions and changes made elsewhere within a few seconds while the page is visible.
- Chats are stored in `~/.stationcrew/state/chats.json` and `~/.stationcrew/state/chats/`.

## CLI

```
stationcrew setup
stationcrew start
stationcrew send claude "Reply with pong only."
stationcrew status
stationcrew kill claude
stationcrew restore claude
stationcrew respawn claude
stationcrew folder
stationcrew loop
stationcrew stoploop
stationcrew pause
stationcrew resume
stationcrew interrupt "change the current goal"
stationcrew memory
stationcrew timeline
```

Kill stops the agent, hides it from the active list, and keeps its chat and session. Restore brings a killed agent back with that context. Respawn keeps the agent, clears its session, and starts it again.

## Roster

`~/.stationcrew/agents.json` stores `name`, `runtime` (its provider: `claude`, `codex`, or `cursor`), `role`, optional `instructions`, and the selected `project` folder. The UI can add more agents. Until a project folder is chosen, each agent uses `workspace/<name>`.

## Requirements

- Claude Code: `claude`
- Codex: `codex`
- Cursor CLI: `%LOCALAPPDATA%\cursor-agent\agent.cmd`
- Cursor login once: `agent login`
- For the browser: Google Chrome or Microsoft Edge
- Python 3.11 or newer (uv downloads it if needed)

## Development

```
uv run stationcrew
uv run python -m unittest discover -s tests
uv build
```

On Windows, `serve.cmd` and `agents.cmd` run this folder's code without installing it, with the `python` on your PATH. To use another Python, create `local.cmd` next to them with `set "STATIONCREW_PYTHON=C:\path\to\python.exe"`.

The npm package in `npm/` only starts the Python package of the same version, so change the version in `stationcrew/__init__.py` and `npm/package.json` together, and publish to PyPI first.

## License

[Apache-2.0](LICENSE)
