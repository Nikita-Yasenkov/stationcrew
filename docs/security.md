# Security and privacy

[Back to the README](../README.md)

There is no stationcrew cloud and nothing to sign up for. The server and the agents run on your computer, in your project's folders.

## Access

The server only answers on this computer (`127.0.0.1`), blocks requests from other websites, and requires the access link it prints when it starts.

To reset the link, delete `~/.stationcrew/state/token` and restart stationcrew.

## API keys

If a task needs an API key that is not set, the master asks you to set it up. The key stays in your environment and is not sent to the agents.

## Agent permissions

By default each CLI reviews risky actions itself:

| Provider | Setting stationcrew uses |
|---|---|
| Claude Code | `auto` |
| Cursor | `--auto-review` |
| Codex | `--approve-for-me` |

An action the CLI doesn't approve is refused, because nobody is there to answer a prompt.

To let Claude and Cursor agents skip all checks, set `"permissions": "full"` in `~/.stationcrew/agents.json`. Only do that in folders you can afford to lose.

## Your private files

These are in `.stationcrew` in your home folder:

- `agents.json`: your agents, folders and projects.
- `state/`: chats, sessions, the access token, terminal output and backups.

Set `STATIONCREW_HOME` to use another folder.

## The Browser pane

The Browser is a separate, hidden Chrome or Edge, so agents can't see your own browser's tabs or sign-ins.

If you sign in to a site in the Browser pane, agents in every chat can use that account. Sign-ins stay in `~/.stationcrew/state/browser-profile/`. To clear them, stop stationcrew and delete that folder.

## Files in your project

Each project folder gets a `.stationcrew/` folder for team memory, task files and attachments. It ignores itself in git. To share team memory and task files through git, delete `.stationcrew/.gitignore`.

An older `.local-agents` folder is renamed to `.stationcrew` automatically.

Your agents' providers can read what you attach to a message. See [workspace.md](workspace.md#attachments).
