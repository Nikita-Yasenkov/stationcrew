# The workspace

[Back to the README](../README.md)

The main page shows your chats, grouped by project, next to the chat you have open. **Files**, **Browser**, **Terminal** and **Crew** open in panes beside it. **Team** (agents, skills, commands, memory), **Connections** (providers, MCP servers) and **Settings** are below the chat list.

Press Ctrl+K (⌘K on macOS) to search for anything, and Ctrl+/ for the other shortcuts.

If stationcrew stops, the page shows the command that starts it again and reconnects by itself.

- [Chats and the master](#chats-and-the-master)
- [Projects and folders](#projects-and-folders)
- [Models, providers and effort](#models-providers-and-effort)
- [Parallel work](#parallel-work)
- [Stopping, waiting and questions](#stopping-waiting-and-questions)
- [Tags and attachments](#tags-and-attachments)
- [Arranging the panes](#arranging-the-panes)
- [Files](#files)
- [Browser](#browser)
- [Terminal](#terminal)
- [Skills, agents and MCP servers](#skills-agents-and-mcp-servers)
- [Where chats are stored](#where-chats-are-stored)
- [Older pages](#older-pages)

## Chats and the master

- Each chat has its own master session. The master answers itself or hands off to presets, and every agent's result is posted in that chat.
- **Agents** holds the presets. A chat gets its own copy of a preset the first time the master uses it. Preset edits apply to existing chats from their next turn.
- An agent the master creates is added to **Agents**, so every chat can use it. When the master changes an agent, that applies to its own chat only.
- Under each reply that several agents worked on, a bar shows who worked and for how long.

## Projects and folders

- Each chat has its own folder. The project menu at the top sets it for a new chat and pins the folders you use most (saved as `folders` in `~/.stationcrew/agents.json`). New chats start in the folder you chose last.
- To move an existing chat, use **Move to another project** in its menu. After a switch, the master rereads the chat's history, because CLI sessions belong to one folder.
- Team memory is per folder.

### Projects with several folders

- Press **New project** above the chat list to make a project with a name and one or more folders, such as a website and its server. Say in a few words what each folder is for.
- Its folders are listed under its name; press them, or the plus and folder button, to change them. That button also turns a plain folder into a project and brings its chats along.
- A new project doesn't take over chats its folders already have; move those with **Move to another project**.
- **Remove project** keeps the chats and deletes no files. Taking a folder out deletes nothing.
- Agents can read and change files in all of its folders, and start in the first one. They are told to follow each folder's own `AGENTS.md` or `CLAUDE.md`.
- To keep a chat to one folder, pick it on the page of a new chat, or later with the folder button in the message box. Agents then start in that folder, and change files in the others only if you ask. After a switch, they begin new sessions and the master rereads the chat's history.
- Agents know the skills in every folder of the project, and so does the list at `/`.
- Folders inside one another can't be combined.
- A folder that is missing is left out until it is back. If it is the one agents start in, you are asked to put it back or move the chat.
- The master names the folder for each task, and you see it on the agent's line.

### Memory

A project has a memory of its own, saved on this computer. Agents read it first, then the memory of the folder their task is in, which is the same in every project that has that folder. Edit both under **Team > Memory**.

Projects are saved on this computer only, as `projects` in `~/.stationcrew/agents.json`.

## Models, providers and effort

- Each agent has a usual model, set on **Agents**.
- The model button in the message box changes the master or any other agent for that chat only, from its next turn.
- It can also move that agent to another installed provider (Claude Code, Codex or Cursor) to use its models. The agent then starts a new session there and reads the chat's history first.
- Next to the model you can choose how much effort Claude Code and Codex put into thinking. More effort is slower and uses more of your plan. Cursor has the effort in its model names. "Default" is whatever the CLI itself is set to.

## Parallel work

- The master can run several agents of a chat at the same time, including any number of copies of one agent (`implementer-2`, `implementer-3` and so on). It continues when all of them are done.
- Agents in a chat share its folders, so the master is told never to give two of them the same files. Switch **Can run in parallel** off under **Team** for an agent that must work alone.
- Any number of chats can work at once, and chats in the same folder edit the same files.
- There is no limit on agents or handoffs either, so a goal can use a lot of your plan. **Stop** ends it.

## Stopping, waiting and questions

- A message sent while an agent is working is read when that turn ends. **Stop** ends the turn immediately.
- You can also stop one agent while the others go on. Its task then waits: resume it, give it to another agent, or go on without it.
- A failed agent can try again until the others are done.
- After a restart of stationcrew, agents that were working wait in the same way, and nothing starts by itself.
- Any agent can ask you something while the others go on. Its question appears in the chat, the crew and the list of chats that need you. Your answer goes straight to that agent, and it continues in the same session.
- The message box still writes to the master. If everyone left is waiting for you, it reads the message at once, together with the open questions, and those questions close.
- If a run fails because its provider is signed out, the agent is paused instead, the master too. Sign in from the card, and everyone who was paused goes on by itself; or use another provider in this chat. Whether you are signed in is the provider's own answer, so other failures, such as a usage limit, still show as failures.
- If a working agent gives no output and does not use the browser for 10 minutes, the chat says so and shows its last step. Keep waiting, restart it (it goes on in the same session), or give its task to another agent. Nothing is ended because it takes long.
- To have stationcrew restart such an agent by itself, once in each request, switch it on in **Settings → Agents**.

## Tags and attachments

### Tags

- Type `@` and a few letters to tag a file or folder of the project, in a message or in an answer to an agent. The list leaves out what git ignores.
- Tags show as labels above the text and stay with an unsent message. Your next message starts without tags.
- Every agent that works on the message gets their paths and reads the files itself, so save your changes first; stationcrew asks if you forgot.
- You can also press **+** beside a file in Files, or above an open file. With lines selected, it tags only those lines and sends their text along.

### Attachments

- Attach a file from anywhere on your computer with the paperclip, by dropping it on the message box, or by pasting a screenshot, also in an answer to an agent.
- stationcrew copies it. When you send the message, the copy goes to `.stationcrew/attachments` in the project, where git ignores it.
- Your agents' providers can read what you attach.
- There is no size limit, but agents may read only a part of a large file.
- Moving a chat to another project takes its attachments along, and deleting it deletes them. Your own files stay as they are.

## Arranging the panes

What you open fills the space beside the chat. Drag tabs to split it into panes, side by side and with no space between them: 1 × 2, 2 × 2, 3 × 2 or any other way.

- Drag a tab to a side of a pane to put it there, to the middle of a pane or onto its tabs to add it to them, or to the edge of the whole space to give it that entire side. An outline shows where it will be. Let go outside the window to open it in its own window. Esc gives up.
- Drag a whole pane by the dots or the empty part of its tab bar. In the middle of another pane, the two swap places.
- Drag the line between panes to resize them. With Shift, only that part of the line moves.
- **Arrange panes** at the top right has ready-made arrangements, such as **2 × 2** and **3 × 2**. They spread your open tabs over the panes.
- With the keyboard, focus the dots: the arrow keys move the pane, and with Shift they resize it. **Move tab to a pane on the right** and **Move tab to a lower pane** are in the pane's **More** menu.
- **Full width, chat below** gives the panes the whole window.

If you would rather place panes freely, choose **Let panes float** under **Arrange panes**. They then overlap on a canvas, which gets larger when you move one past its right or lower edge. **Stop floating** in the **More** menu puts them side by side again.

Each chat keeps its own arrangement. Windows narrower than 600 pixels, such as on a phone, show the panes below each other instead.

## Files

- **Files** opens that chat's folder beside the chat. In a project with several folders it shows them all, and its search looks in all of them.
- File paths in agents' messages open there too. If a path fits several files, you pick one.
- Each file opens once, so text you haven't saved is there in every project that has the file.
- Edit a file and save it with Ctrl+S (⌘S on macOS). Unsaved text is kept when you close the page.
- If an agent changed the file meanwhile, you compare both versions and pick one. Saving never replaces the agent's version by itself.
- Files over 1 MB can only be read.

### PDFs

- PDFs open in **Files** too, from the folder, a reply or an attachment.
- You can scroll, zoom, search, go to a page and copy text. Click the percentage to fit the width.
- When an agent changes the PDF, it is shown again at the same place.
- If it needs a password, stationcrew asks and doesn't save it.
- Scripts inside a PDF never run, and forms can only be read.

### Spreadsheets

- Excel files (`.xlsx`, `.xlsm`, `.xls`) and `.csv` files open as tables, with their sheets as tabs. Select a cell to see its formula.
- They can only be read, except that a `.csv` can still be edited as text with the pencil.
- Charts, pictures, notes, colors and hidden rows aren't shown, and macros never run.
- stationcrew doesn't calculate: a formula that has no result in the file is shown as it is, which is common in files agents make.
- Up to 600,000 rows are shown, and files that unpack to more than 200 MB aren't.

### Open in its own program

**Open in its own program** opens a PDF, Excel, Word or PowerPoint file in the program you have for it, on the computer that runs stationcrew. It is also in the ⋯ menu. For files that can contain macros it asks first. On Linux this needs a desktop and `xdg-utils`.

## Browser

- **Browser** opens a live web page beside the chat. It opens only when you click **Browser**.
- Agents can open pages, click, type, take screenshots and read the console, on websites and on your local dev servers.
- You can click and type in the page too, for example to sign in.
- While an agent uses the page, a pointer shows where it clicks, and **What the agent did** lists its steps.
- **+** opens a new browser tab beside it, as in a terminal. Each has a page of its own, goes by the page's title, and can be moved like any other tab. Closing the tab closes the page, and **Undo** opens it again.
- The **Browser** tab itself follows the agents. Each agent has its own pages, as many as it needs, in a row below the address. You can look at one while the agent works in another.
- An agent can also read and use the pages you opened, and the first one starts in the one you looked at last. When it opens another address, it leaves the pages in your own tabs as they are.
- A link that opens a new window stays in the same tab, in a row below the address.
- A page closes after 30 minutes without use. One in a tab of your own opens again when you go back to it.
- **Not supported yet:** file downloads and uploads, and local files; only web addresses open.

### Taking over a tab

- The line below the page says who is using it.
- While an agent works there, choose **Take over** to click and type yourself, for example to sign in. The agent's browser tools then can't act on that tab, read it or take screenshots of it until you choose **Hand to** and the agent's name. It can go on in its other tabs meanwhile.
- If it waits for the page and you have closed the panel, the chat tells you.

Where sign-ins are kept, and who can use them: [security.md](security.md#the-browser-pane).

## Terminal

- **Terminal** (Ctrl+J, ⌘J on macOS) opens a shell in the project's folder. If the project has several folders, you pick one, and each terminal's tab shows its folder.
- Terminals belong to their folder, so every chat with that folder shows the same ones, and they keep running while you are elsewhere.
- They end when you close their tab or stop stationcrew. Their last output is kept in `~/.stationcrew/state/terminals/` until you close the tab.
- While a terminal has the keyboard, every key goes to it; F6 leaves it.
- On Linux and macOS, copy with Ctrl+Shift+C or ⌘C.
- Agents run their commands in their provider, not here.

## Skills, agents and MCP servers

- **Skills** lists every installed skill, including plugins, and opens its definition. Your own skills can be edited there; synced, built-in and plugin skills are read-only. Each save keeps the previous version in `~/.stationcrew/state/skill-backups/`.
- Type `/` in the message box to pick a skill and insert it into the message.
- **Agents > Import** copies Claude Code agent files from `.claude/agents` in your home folder and your chat folders. Later edits to a file don't change the copy. Tool limits in a file become instructions, not enforced limits.
- **MCP servers** lists the servers configured in Claude Code, Codex and Cursor. Switching one off applies to agents here from their next turn. Your own Claude Code and Codex sessions keep it; Cursor shares the switch with its command line in that folder.
- **Add server** and **Remove** change the provider's own settings. Copies of the Cursor and Codex settings files, which can contain keys, are kept in `~/.stationcrew/state/mcp-backups/`.
- **Skills**, **Agents** and the `/` menu pick up additions and changes made elsewhere within a few seconds while the page is visible.

## Where chats are stored

Chats are stored in `~/.stationcrew/state/chats.json` and `~/.stationcrew/state/chats/`. To bring in finished goals from the classic UI, see [cli.md](cli.md#import-goals-from-the-classic-ui).

## Older pages

Two older pages still work for now, with the same chats and settings. Both are being removed:

- [http://127.0.0.1:8765/old](http://127.0.0.1:8765/old): the previous workspace page.
- [http://127.0.0.1:8765/classic](http://127.0.0.1:8765/classic): the original UI. What it did is in [cli.md](cli.md#legacy-the-classic-ui).
