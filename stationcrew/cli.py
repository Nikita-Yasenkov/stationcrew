"""The stationcrew command: starts the browser UI, or controls agents from the terminal."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__, at_login, paths, upgrade

USAGE = """stationcrew: run a team of coding agents on your own computer.

  stationcrew [--port 8765]    start the browser UI
  stationcrew setup [--provider <provider>] [--start master|team]
                               choose the default provider and the agents to start with
  stationcrew shell            type commands one after another
  stationcrew <command>        run one command, for example: stationcrew status
  stationcrew --version        show the version

Your settings and chats are in {root}. Set STATIONCREW_HOME to use another folder.
"""


def first_project() -> Path | None:
    """On the very first run, agents work in the folder the user started stationcrew from."""
    here = Path.cwd().resolve()
    # A whole drive, or a home folder and what is above it, is not a project.
    if here in {Path.home().resolve(), *Path.home().resolve().parents, Path(here.anchor), paths.ROOT}:
        return None
    return here


def serve(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="stationcrew serve")
    parser.add_argument("--port", type=int, default=int(os.environ.get("STATIONCREW_PORT") or upgrade.DEFAULT_PORT))
    port = parser.parse_args(argv).port
    # Checked first: starting up resumes unfinished work, which must not happen twice.
    if upgrade.port_in_use(port):
        raise SystemExit(f"Port {port} is in use. If stationcrew is already running, open http://127.0.0.1:{port}")
    # Agents reach the server's own tools through this port.
    os.environ["STATIONCREW_PORT"] = str(port)

    from . import agents, setup_flow

    try:
        setup_flow.first_run(first_project())
    except agents.AgentError as exc:
        raise SystemExit(str(exc)) from exc

    import uvicorn

    from . import security, server

    agents.start_all()
    at_login.keep_up()
    if at_login.NOW and not sys.stdout.isatty():
        # Without a window, this goes into a log, where the token has no place.
        print(f"stationcrew runs at http://127.0.0.1:{port}", flush=True)
    else:
        print(f"\nOpen stationcrew: http://127.0.0.1:{port}/?token={security.token()}\nPress Ctrl+C to stop.\n", flush=True)
    # The access log would repeat the token and a line for every page refresh.
    uvicorn.run(server.app, host="127.0.0.1", port=port, access_log=False, log_level="warning")


def main() -> None:
    argv = sys.argv[1:]
    for stream in (sys.stdout, sys.stderr):
        # Agents' replies can hold characters that an older Windows terminal can't show.
        stream.reconfigure(errors="replace")
    if argv[:1] in (["-V"], ["--version"]):
        print(__version__)
        return
    if argv[:1] in (["-h"], ["--help"], ["help"]):
        from . import agents

        print(USAGE.format(root=paths.ROOT))
        agents.print_help()
        return
    if argv[:1] == ["--at-login"] and len(argv) == 2:
        argv = at_login.prepare(argv[1])
    upgrade.copy_old_data()
    if not argv or argv[0].startswith("-"):
        serve(argv)
    elif argv[0] == "serve":
        serve(argv[1:])
    elif argv[0] == "setup":
        from . import agents, setup_flow

        try:
            setup_flow.main(argv[1:], first_project())
        except agents.AgentError as exc:
            raise SystemExit(str(exc)) from exc
    else:
        from . import agents

        agents.main([] if argv == ["shell"] else argv)
