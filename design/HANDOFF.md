# How to use this folder

- `HANDOFF.md`: the spec. Read it first.
- `BRIEF.md`: the original product brief and rules.
- `prototype/`: the clickable prototype. It is the reference for layout, markup and behavior. Its data is made up and its actions are simulated, so do not ship `data.js` or copy its full redraw on every change.
- `spec/`: a page showing every component in every state. The sample markup is in `spec/spec.js`.
- `strings.json`: every interface text. `tokens.css`: the color tokens. `icons.svg`: the Lucide icons in use, as one sprite.

If two sources disagree, `HANDOFF.md` wins, then the prototype.

---

# stationcrew handoff

How to build the workspace in plain HTML, CSS and JavaScript. The samples use the prototype’s own stylesheet, `app.css`. Try the behavior in the [prototype](https://claude.ai/artifact/YEspD9vAWG4MFZWpgEqWmK).

## What belongs where

- **Whole app:** agents, skills, providers, integrations and accounts, MCP servers, theme, shortcuts, alerts.
- **One project folder:** files and unsaved edits, terminals the user opens, variables, team memory, commands.
- **One chat:** messages, agent runs, browser tabs, terminals its agents open, the provider, model and effort in use, open panes.
- A project can override any app-wide item. Some skills, commands, variables and MCP servers can be set to either scope.
- **Team** holds agents, skills, commands and memory. **Connections** holds providers, integrations, MCP servers and variables. **Settings** holds appearance, alerts and shortcuts.

## Build

No framework is needed. Six libraries are worth adding, because each one replaces months of work or a security risk. Serve them from the local server, not a CDN, so the app works offline.

| Library | For | Why not by hand | License |
|---|---|---|---|
| `lucide-static` 1.96 | Icons | One consistent set. Copy only the icons listed below into one SVG file. | ISC |
| `codemirror` 6 | Editor | Large files, undo, search, syntax colors and screen reader support. The prototype’s text box has none of these. | MIT |
| `@codemirror/merge` | Compare, changed lines | Correct line matching. The prototype’s comparison is only good enough for a demo. | MIT |
| `@xterm/xterm` 6, `@xterm/addon-fit` | Terminal | Escape codes, colors and full-screen programs. Turn on its screen reader mode when the user asks for it. | MIT |
| `marked` | Agent replies | Agents write Markdown. | MIT |
| `dompurify` | Agent replies | Replies can contain text from web pages. Clean the HTML before it enters the page. | MPL-2.0 or Apache-2.0 |

- **Font:** Inter, served locally (`@fontsource-variable/inter`, OFL-1.1), with the system font as fallback.
- **Browser pane:** many sites refuse to load in a frame. Run the page in a browser that the server controls, stream its picture to a `<canvas>`, and send clicks and keys back. Agents and the user then share one page.
- **Drawing:** the prototype redraws everything on each change. In the app, update only the part that changed. Never replace the editor, terminal or message box while they are in use.
- **Installed app:** a service worker keeps the page, styles, icons and font, so the “not running” screen opens without the server.
- **Browsers:** `light-dark()` needs Chrome or Edge 123, Safari 17.5 or Firefox 120.

## Colors

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#ffffff` | `#1c1c1b` | Chat, panes, pages |
| `--chrome` | `#f3f3f2` | `#141413` | Top bar, chat list, tab strip, pane footers |
| `--raise` | `#ffffff` | `#262625` | Inputs, buttons, menus, dialogs |
| `--hover` | `#e9e9e7` | `#2c2c2b` | Hover |
| `--on` | `#dededc` | `#3a3a38` | Selected, pressed, your messages |
| `--line` | `#d4d4d4` | `#3a3a38` | Dividers only, never the edge of a control |
| `--edge` | `#858585` | `#7f7f7b` | Edges of inputs, buttons, menus |
| `--ink` | `#1c1c1c` | `#ececea` | Text, primary button |
| `--mute` | `#5c5c5c` | `#a9a9a5` | Second-level text |
| `--icon` | `#3d3d3d` | `#cfcfcb` | Icons |
| `--run` | `#1d5fd1` | `#84b4ff` | Working, agent mark, focus ring |
| `--ask` | `#a84300` | `#ffa868` | Needs you, sign-in needed |
| `--bad` | `#b3261e` | `#ff958c` | Failed, destructive |
| `--mark` | `#e8f0fd` | `#1e2c44` | Lines an agent changed |
| `--del` | `#fdecea` | `#42211f` | Lines removed in Compare |

### Lowest contrast

| Pair, on every surface below selected | Light | Dark | Needs |
|---|---|---|---|
| `--ink` | 14.0:1 | 11.8:1 | 4.5:1 |
| `--mute` | 5.5:1 | 5.9:1 | 4.5:1 |
| `--icon` | 8.9:1 | 8.9:1 | 3:1 |
| `--run` | 4.7:1 | 6.6:1 | 3:1 |
| `--ask` | 4.9:1 | 7.3:1 | 4.5:1 |
| `--bad` | 5.3:1 | 6.6:1 | 4.5:1 |
| `--edge` | 3.0:1 | 3.4:1 | 3:1 |

- On a selected row, use `--icon` instead of `--mute` for second-level text.
- Don’t put an outlined control on a selected row: `--edge` falls just under 3:1 there.
- Blue means working or focus. Orange means the user is needed. Never use either for decoration, and never without an icon or a word.

```
:root {
  color-scheme: light dark;
  --bg: light-dark(#ffffff, #1c1c1b);
  --chrome: light-dark(#f3f3f2, #141413);
  --raise: light-dark(#ffffff, #262625);
  --hover: light-dark(#e9e9e7, #2c2c2b);
  --on: light-dark(#dededc, #3a3a38);
  --line: light-dark(#d4d4d4, #3a3a38);
  --edge: light-dark(#858585, #7f7f7b);
  --ink: light-dark(#1c1c1c, #ececea);
  --mute: light-dark(#5c5c5c, #a9a9a5);
  --icon: light-dark(#3d3d3d, #cfcfcb);
  --run: light-dark(#1d5fd1, #84b4ff);
  --ask: light-dark(#a84300, #ffa868);
  --bad: light-dark(#b3261e, #ff958c);
  --mark: light-dark(#e8f0fd, #1e2c44);
  --del: light-dark(#fdecea, #42211f);
}
:root[data-theme=light] { color-scheme: light; }
:root[data-theme=dark] { color-scheme: dark; }
```

## Type and spacing

Size, weight and line height, in Inter. Timers use `tabular-nums` so they don’t shift.

| Use | Size / weight / line height |
|---|---|
| Server not running, first run | 26 / 600 / 1.25 |
| Start of a new chat | 24 / 600 / 1.25 |
| Page title | 18 / 600 / 1.5 |
| Dialog title | 17 / 600 / 1.5 |
| Names, card and group titles | 14 / 600 / 1.5 |
| Buttons, field labels, active tab | 14 / 500 / 1.5 |
| Messages and all other text | 14 / 400 / 1.5 |
| Second line in the chat list | 13 / 400 / 1.5 |
| Editor code; terminal uses line height 22 | 13 / 400 / 23px mono |

### Spacing

- 2px: Between icon buttons in a group
- 4px: Between icon and count, tight rows
- 8px: Between controls
- 10px: Between icon and text in a row
- 12px: Side padding of buttons, tabs, bars
- 16px: Between messages, list side padding
- 20px: Chat padding, dialog padding
- 28px: Top of a chat with no work open

### Sizes

| Part | Wide | Phone |
|---|---|---|
| Top bar | 46px high | Two rows of 46px |
| Icon button | 30 x 30 | 40 x 40 |
| Button | 32 high, small 28 | 40 high |
| Input | 34 high | 34 high, 16px text |
| Tab strip | 38 high, close 26 x 26 | 46 high, close 34 x 34 |
| List row | At least 60 high, idle agent 44 | Same |
| Chat row | At least 52 high | At least 60 high |
| Icon | 17, in lists 19, in tabs 15 | Same |
| Corners | 6 controls, 8 rows and cards, 10 menus, dialogs and message box | Same |
| Lines | 1px, question and failed cards 1.5px | Same |

## Icons

Lucide, stroke 1.75, round ends, drawn in the text color. Keep each icon to the meaning listed here.

### Status

| Lucide icon | Meaning |
|---|---|
| `loader-circle` | Working |
| `message-circle-question-mark` | Needs you |
| `log-in` | Sign-in needed |
| `triangle-alert` | Failed |
| `circle-check` | Finished |
| `moon` | Idle |
| `circle-stop` | Stopped |

### Everything else

| Lucide icon | Meaning |
|---|---|
| `panel-left` | Chat list |
| `message-square` | Chat; this chat only |
| `folder` | Project; this project only |
| `laptop` | Whole app; local model |
| `layers` | All scopes |
| `files` | Files |
| `globe` | Browser |
| `terminal` | Terminal |
| `activity` | Crew |
| `users` | Team, all agents |
| `plug` | Connections |
| `settings` | Settings |
| `search` | Search and commands |
| `bell` | No chat needs you; Alerts |
| `bot` | Agent, or done by an agent |
| `user` | You are in control |
| `crown` | Master |
| `cpu` | Provider |
| `gauge` | Effort |
| `git-fork` | Can run in parallel |
| `sparkles` | Skills |
| `square-slash` | Commands |
| `brain` | Memory |
| `blocks` | Integrations |
| `server` | MCP servers |
| `key-round` | Variables |
| `file-code` | File |
| `folder-tree` | Show files |
| `scroll-text` | Full run |
| `corner-down-right` | Your answer |
| `rows-2` | Split |
| `maximize-2` | Full width |
| `minimize-2` | Beside chat |
| `plus` | New |
| `x` | Close, dismiss |
| `ellipsis` | More |
| `pencil` | Edit, write |
| `copy` | Copy, duplicate |
| `trash-2` | Delete, always with text |
| `save` | Save file |
| `check` | Accept change |
| `refresh-cw` | Refresh, check again |
| `refresh-ccw-dot` | Replace value |
| `paperclip` | Attach |
| `arrow-up` | Send |
| `arrow-left` | Back |
| `arrow-right` | Forward, open chat |
| `chevron-down` | Has a menu |
| `chevron-up` | Open docked chat |
| `folder-open` | Choose folder |
| `git-branch` | Clone |
| `unplug` | Server not running |
| `sun-moon` | System theme |
| `sun` | Light |
| `keyboard` | Shortcuts |
| `square` | Join panes |

## Components

### Icon button

Always has a tooltip and the same words as its accessible name. Toggles use `aria-pressed`; openers use `aria-expanded`.

States: Rest; Hover; Focus; On; Disabled; Outlined; Send.

### Button

One primary per card, dialog or page header. Destructive buttons always have text.

States: Primary; Hover; Secondary; Hover; Focus; Destructive; Disabled; Small.

### Text field and choice

The label sits above. Help sits under the field it is about. An error replaces the help and names the fix.

States: Empty; Filled; Focus; Disabled; Error; Select; One of a few; Off; On; Focus.

### Chat row

The second line says what is happening now: the question, the task, or the last message. The more button shows on hover and focus, and always on touch.

States: Working; Needs you; Failed; Finished; Open now; Hover.

### Agent run

One line per agent in the message that started it. Pressing it opens the full run as a tab.

States: Working; Needs you; Failed; Finished; Stopped; Hover.

### Question, failure and sign-in cards

A question offers the agent’s own options, then a free answer. After answering, the card becomes one line.

States: Question; Writing an answer; Answered; Failed; Sign-in needed.

### Message box

Grows to 160px, then scrolls. Drafts are kept per chat. Stop shows only while an agent in this chat works or waits.

States: Empty; Focus, with a draft; Agents working; No provider; Docked below the work.

### Tabs

Drag order is not needed for the first version. The tooltip gives the name and what it belongs to, such as “export.ts · Project”.

States: Active and inactive; Changed by an agent, and unsaved; Hover, and focus.

### Pane bars

Bars at the top are about the file. The footer always says who is in control of a terminal or page.

States: Agent changed the file; Unsaved; Both changed it; Agent in control; You in control.

### Crew and agent rows

Order: needs you, sign-in, failed, working, stopped, finished, idle. Idle agents are one line. The filter buttons count each status.

States: Working; Needs you; Idle; Filters.

### Provider row

Groups in this order: needs you, ready, not found. Each problem has its one fix beside it.

States: Ready; Sign-in needed; Signing in; Local model not running; Starting; Not found.

### Variable row and form

The app never sends a saved value back to the page. The dots are fixed at eight, so they do not give away the length.

States: Saved; Replace.

### Menu

The same menu opens from the more button, a right click and Shift+F10. Delete comes last, after a line.

States: Open, first item focused.

### Dialog and undo message

Ask first when the thing can’t come back: variables, unsaved edits. Offer undo for everything else. Undo stays 8 seconds and the count stops while hovered or focused. At most three show.

States: Ask first; Undo; Done, nothing to undo.

## Panes

Chat list 256 pixels, chat 440 pixels, divider 5 pixels, work takes the rest.

### By window width

| Width | Chat list | Chat and work |
|---|---|---|
| 1161 and up | Beside the chat, foldable | Side by side |
| 1000 to 1160 | Beside the chat; over the page while work is open | Side by side |
| 600 to 999 | Over the page | One at a time; with work open, chat docks below |
| Under 600 | Over the page | Same, with tools in a second row and larger targets |

### Rules

- Chat can’t be closed. Work closes when its last tab closes, and chat then takes the full width, with lines up to 760px.
- Files, browser, crew and full runs open in the upper pane. Terminals open in the lower pane.
- There are two panes at most. The split button disappears when both are open.
- A tool button opens its tool. Pressed again, it puts those tabs away, and the next press brings them back.
- Opening something that is already open goes to its tab. It never opens twice.
- “Full width” puts work above and docks chat below: one status line or the open question, then the message box.
- Team, Connections and Settings cover the work side. Closing them shows the panes as they were.
- Drag a divider, or focus it and use arrow keys. The 5px line has a 13px grab area, so it doesn’t cover the scrollbars. It is the one target under 24px, and the keyboard does the same job.
- Closing a tab with unsaved changes asks first. Closing a pane keeps unsaved text and offers undo.

### What comes back after a restart

| Saved | For | Where |
|---|---|---|
| Chat list open, chat width, pane height, theme | This browser | `localStorage` |
| Open tabs, active tab, split, full width | Each chat | Server |
| Message drafts, unsaved file text | Chat, project | Server, with a local copy for when it stops |
| Terminal output | Project, or chat if an agent opened it | Server. The program itself is gone, so show the old output and a new prompt. |

If a saved size no longer fits, use the nearest allowed size and keep the saved one for later. If a file is gone, leave out its tab.

```
{
  "chat": "csv",
  "wide": false,
  "panes": [
    { "tabs": ["file:src/export.ts", "crew"], "on": 0 },
    { "tabs": ["term:tests"], "on": 0 }
  ]
}
```

## Keyboard

| Action | Windows, Linux | macOS |
|---|---|---|
| Search and commands | `Ctrl+K` | `⌘K` |
| Next chat that needs you | `Ctrl+.` | `⌘.` |
| Chat list | `Ctrl+B` | `⌘B` |
| Files | `Ctrl+Shift+E` | `⌘⇧E` |
| Terminal | `Ctrl+J` | `⌘J` |
| Save file | `Ctrl+S` | `⌘S` |
| Stop this chat | `Ctrl+Shift+.` | `⌘⇧.` |
| Shortcuts | `Ctrl+/` | `⌘/` |
| Next area: message box, panes, chat list | `F6` | `F6` |
| Previous area | `Shift+F6` | `⇧F6` |
| Send, new line | `Enter, Shift+Enter` | `Return, ⇧Return` |
| Command list in the message box | `/` | `/` |
| Menu for the focused item | `Shift+F10` | `More button` |
| Close the top layer | `Esc` | `Esc` |

None of these is a shortcut that browsers keep for themselves, such as Ctrl+N, Ctrl+T or Ctrl+W. Some have a browser use, so call `preventDefault()`.

### Inside a part

| Inside | Keys |
|---|---|
| Tabs | Left and Right move and open. Delete closes a pane tab. Only the active tab is in the Tab order. |
| Menus | Up, Down, Home, End. Enter runs. Esc closes and returns focus to the button that opened it. |
| Palette | Type to filter. Up and Down move the selection while focus stays in the field. Enter opens. |
| Pane divider | Arrow keys resize by 20px. `role="separator"` with current, smallest and largest value. |
| Dialogs | Focus goes to the first field, or to Cancel when there is none. Tab stays inside. Esc cancels. |
| Editor | Tab indents. Esc then Tab moves on, so nobody gets stuck. Ctrl+M (Shift+Option+M on macOS) switches Tab to moving on. CodeMirror has both. |
| Terminal | On Windows and Linux, a focused terminal gets every key except F6 and the app’s Ctrl+Shift shortcuts, because the shell uses Ctrl+K, Ctrl+B and others. F6 leaves it. |

## Screen readers

- Use one polite live region for replies, finished work and results, and one assertive region for questions and failures.
- Say the agent, the chat and the question: “Implementer asks in CSV export: Should the export include refunded orders?” Don’t move focus.
- Don’t read out timers, streaming text or terminal output. Read a reply once, when it is complete.
- If several things finish within 2 seconds, say them as one sentence.
- The message list has `role="log"` with `aria-live="off"`, because the regions above do the talking.
- When a control disappears after use, move focus to the next sensible place. After an answer, that is the message box.
- With reduced motion on, the working icon stands still. Its shape and name still say “Working”.

## States

| State | Shown when | What the user can do |
|---|---|---|
| First run | No project has been opened | Choose a folder or clone. Providers are already being checked below. |
| No provider found | No provider is ready | Install or check again. The message box is off and says why. |
| Empty project | The folder has no files | Start from one of three goals, or write one |
| Working | At least one agent runs | Watch, open a run, stop one, stop all |
| Needs you | An agent asked a question | Answer in the chat, the crew, the docked chat or the badge list |
| Failed | An agent ended with an error | Try again, give it to another agent, read the run. The card says what happened and whether files changed. |
| Sign-in needed | A provider signed the user out | Sign in, or swap provider for this chat. The agent then goes on by itself. |
| Unsaved file | The text differs from the disk | Save or discard. The tab shows a dot. |
| File changed while open | An agent saved a file that has unsaved edits | Compare, keep mine, use theirs. Never overwrite either version before the user picks. |
| Long lists | Over about 100 rows | Search and filters stay in place. Add `content-visibility: auto` to rows. |
| Server not running | A connection fails, then again after 2 seconds | Copy the start command, or try now. The app tries every 5 seconds and returns to the same place. |

## Text

The full list is in `strings.json`.

250 texts. Words in braces are filled in by the app. Use “1 agent” and “1 line” when the number is one. Show ⌘ in place of Ctrl on macOS.

## Open points

- The start command. `stationcrew start` is a placeholder.
- Whether 4 agents at once is the limit for each chat or for the whole app. The design assumes each chat. For the whole app, add a “Waiting for a free agent” status.
- Which install commands to show for each provider. The ones in the prototype need checking against each provider’s own instructions.
- A test with NVDA and VoiceOver. The prototype was checked by keyboard, for names, target sizes and contrast, but not with a screen reader.
