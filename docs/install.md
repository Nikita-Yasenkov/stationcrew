# Install and setup

[Back to the README](../README.md)

## Requirements

- Windows, macOS or Linux.
- [uv](https://docs.astral.sh/uv/getting-started/installation/). It downloads Python 3.11 or newer if you don't have it.
- At least one provider, installed and signed in:
  - **Claude Code:** the `claude` command.
  - **Codex:** the `codex` command.
  - **Cursor CLI:** on Windows, `%LOCALAPPDATA%\cursor-agent\agent.cmd`; elsewhere, `cursor-agent` on your PATH. Sign in once with `agent login`.
- Google Chrome or Microsoft Edge, for the Browser pane.

Your existing subscriptions are used. stationcrew has no account of its own.

## Start

stationcrew isn't on PyPI or npm yet. Until it is, run it from GitHub. In your project's folder:

```bash
uvx --from git+https://github.com/Nikita-Yasenkov/stationcrew stationcrew
```

Or from a clone:

```bash
git clone https://github.com/Nikita-Yasenkov/stationcrew
cd stationcrew
uv run stationcrew
```

Once it is published, these will do the same thing:

```bash
uvx stationcrew
npx stationcrew
```

Both need uv. The npm package only starts the Python package through uv; if uv is missing, it prints the command that installs it.

On the very first start, agents work in the folder you started stationcrew from, unless that is your home folder or a whole drive. You can choose another folder in the browser.

## The first start

The first start asks two questions:

1. Which provider is your default.
2. Whether to begin with the default team or only the master.

The master, the default team and the agents the master creates use the default provider.

Without a terminal, the first start asks nothing: it uses the default team on the first provider it finds.

## `stationcrew setup`

Run `stationcrew setup` to change the default provider, or to add missing default agents. It never removes an agent.

In scripts, pass both answers and it asks nothing:

```bash
stationcrew setup --provider codex --start master   # only the master
stationcrew setup --provider claude --start team    # the default team
```

`--provider` is `claude`, `codex` or `cursor`.

## The access link

When it starts, stationcrew prints a link like `http://127.0.0.1:8765/?token=…`. Open it once in each browser; after that, [http://127.0.0.1:8765](http://127.0.0.1:8765) works on its own. To reset the link, see [security.md](security.md#access).

If stationcrew stops, the page shows the command that starts it again and reconnects by itself.

## Flags and settings

| What | How |
|---|---|
| Another port | `stationcrew --port 9000`, or set `STATIONCREW_PORT` |
| Another data folder | Set `STATIONCREW_HOME`. The default is `.stationcrew` in your home folder |
| The version | `stationcrew --version` |
| All commands | `stationcrew --help`, and [cli.md](cli.md) |

If the port is in use, stationcrew says so and stops. If it is already running, open the link for that port.

To try stationcrew without touching your real chats, set `STATIONCREW_HOME` to an empty folder and pass a free `--port`. Starting up resumes unfinished work in whatever home it uses.
