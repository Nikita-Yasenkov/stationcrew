> Background only. The three design stages below are finished. Layout A was chosen, with a foldable chat list. Build from HANDOFF.md.

# Design a new desktop workspace for stationcrew

## The product
stationcrew runs a team of coding agents on the user's own computer. The user talks to one **master** agent. It answers, or hands work to other agents (researcher, planner, implementer, tester, or ones it creates), and up to 4 can work at once. Agents run on **providers**: Claude Code, Codex and Cursor today, more than 40 later, including local models.

Users are developers who keep it open all day beside their other tools. They need to:
1. Give the team a goal and see who is doing what.
2. Notice quickly when an agent needs an answer, fails or finishes.
3. Check the work (files, web pages, command output) without leaving the app.

It is a web UI served from the user's computer and will become an installable desktop PWA for Windows, macOS and Linux.

## What to design
Replace today's chat page with side panels by one workspace. Don't restyle the old layout.

**Work tools**
- Chat: main tool. Shows handoffs, parallel agents, timers, results, questions to the user, Stop, and provider, model and effort choices.
- Browser: a live page that both agents and the user can control.
- File explorer and text editor: tabs, unsaved changes, and what an agent changed.
- Terminal: several sessions. Always clear whether the user or an agent is typing.

**Management**
- Agents: provider, model, effort, role, instructions, can run in parallel.
- Providers: found, not found, needs sign-in, local model not running.
- Skills, MCP servers, integrations and connected accounts, environment variables, team memory, commands.

Several of these overlap. Propose a simple grouping and explain it. Don't give each one its own top-level menu item.

## Decide these first
- How chat, browser, editor and terminal share the screen: what is always visible, what opens on demand, how panes split, resize, and return after a restart.
- What belongs to one chat, one project folder, or the whole app, and how the user can tell.
- How the user follows 4 busy chats without opening each one.
- How a user with one master agent and a user with 15 agents both get a screen that suits them.

## Rules
- Chat stays usable whatever else is open. Never squeeze the window into three narrow columns.
- Use one icon set. Common tools (refresh, close, split, back) are icons with tooltips and accessible names. Destructive or unusual actions keep text labels.
- No explanatory paragraph under page titles. Put help where the question comes up.
- Use one page header layout: title left, actions right.
- Every main action works by keyboard. Include a command palette, right-click menus and visible "more" menus. Avoid shortcuts that browsers reserve, such as Ctrl+N, Ctrl+T and Ctrl+W.
- Text contrast at least 4.5:1. Input borders, icons and focus rings at least 3:1. Click targets at least 24x24px.
- Announce new replies and agent questions to screen readers. Never show status by color alone.
- Hide secret values after saving. Show where each is used and allow replacing or deleting it.
- Ask before destructive actions, or offer undo that doesn't vanish while hovered or focused.
- Design light and dark themes. Aim for calm, dense and precise, like a professional tool. Avoid purple gradients, glowing effects, oversized cards and decorative illustrations.

**Keep from today's UI:** neutral colors with blue for running and orange for "needs you", visible focus rings, per-agent timers, undo, keyboard-friendly chat.

## States to cover
First run, no provider found, empty project, agents working, agent waiting for the user, agent failed, sign-in needed, unsaved file, file changed by an agent while open, long lists, and **server not running**. An installed PWA can still open when its local server is stopped, so this screen must explain how to start it.

## Work in stages
**Stage 1: structure. Stop after this and wait for my choice.**
- A map of the app and your grouping of the management areas.
- Three clearly different workspace layouts as simple wireframes, each showing: one chat only; chat with editor and terminal; four agents working while one needs an answer.
- The trade-offs of each and your recommendation.

**Stage 2: key screens, after I choose.**
A clickable HTML prototype with realistic content: the workspace in the three situations above, Agents, Providers, environment variables, and server not running. Design for 1440x900, and show how it adapts at 1024 and 390px wide.

**Stage 3: handoff.**
Colors, type, spacing, icons, components with all their states, pane behavior, keyboard shortcuts and exact interface text. It must be buildable in plain HTML, CSS and JavaScript. Name any library you think is needed and why.

Don't write production code. If something is unclear, state your assumption and continue. Ask only if the answer would change the layout.