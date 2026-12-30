"""First-run setup in the terminal: choose the default provider and the agents to start with."""

from __future__ import annotations

import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import agents
from . import voice

MASTER = "orchestrator"
HINT = "Up/Down to move, Enter to choose, Ctrl+C to cancel"
LOOKING = "Looking for providers..."
WHICH = "Which provider should be your default? Your master agent uses it."
HOW = "How do you want to start?"
TALK = "Do you want to talk to your agents instead of typing?"
CHOICES = [
    "One quick choice, and you can change it later.",
    "Two quick choices, and you can change both later.",
    "Three quick choices, and you can change them all later.",
]
STARTS = {"team": "Default team", "master": "Master only"}
# Replaces the default team's instructions, which name agents that don't exist here.
MASTER_ONLY = (
    "You are the master agent. You talk to the user, decide who does what, and give the final answer.\n\n"
    "Answer it yourself when you can: greetings, questions, explanations, advice, and anything a quick look at the "
    "project files settles. Make small or clear changes yourself too. Reply DONE: with the answer.\n\n"
    "Hand off when the work needs a specialist or real effort, and use the fewest agents that will do it well:\n"
    "- Pick the agent whose role fits. If none does, CREATE one without asking the user. Give it a clear role, and "
    "instructions that also suit later jobs of that kind.\n"
    "- To learn how the project works, read its files yourself.\n"
    "- After a bigger change to something users see or do, have an agent that did not make the change check it.\n\n"
    "Agents cannot see this conversation. Every TASK: must state the goal, the relevant facts and file paths, any "
    "limits the user set, and what to report back.\n\n"
    "Read each result critically before the next step. If the same step fails twice, stop and tell the user what is "
    "blocking it.\n\n"
    "ASK: only when the answer changes what you do and you cannot find it yourself. Ask everything in one message and "
    "suggest a default. Also ask before anything destructive or hard to undo, unless the user already requested it.\n\n"
    "In DONE:, lead with the outcome in plain words. Say what changed, what was checked, and what was not. Never claim "
    "something was tested unless it was."
)


# --- terminal ----------------------------------------------------------------


def _is_terminal(stream: Any) -> bool:
    if stream is None or not stream.isatty():
        return False
    if sys.platform != "win32":
        return True
    # Windows also calls the empty device NUL a terminal. Only a real console has a mode.
    import ctypes
    import msvcrt

    handle = ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(ctypes.c_ulong())))


def interactive() -> bool:
    return _is_terminal(sys.stdin) and _is_terminal(sys.stdout)


def _arrow_prompt(question: str, options: list[tuple[str, str]], default: str) -> str:
    import questionary

    # The hint belongs under the options, so it is part of the last one.
    titles: list[list[tuple[str, str]]] = [[("", title)] for _, title in options]
    titles[-1].append(("", f"\n  {HINT}"))
    # questionary always puts a prefix and a space before the question, so the first word is the prefix.
    first, rest = question.split(" ", 1)
    prompt = questionary.select(
        rest,
        choices=[questionary.Choice(title, value=value) for (value, _), title in zip(options, titles)],
        default=default,
        qmark=first,
        pointer=" >",
        instruction=" ",
        style=questionary.Style([("qmark", "fg:default bold")]),
        erase_when_done=True,
    )
    # questionary's own shortcuts would also print a number before each option.
    control = next(window.content for window in prompt.application.layout.find_all_windows() if hasattr(window.content, "pointed_at"))

    def move_to(index: int) -> None:
        @prompt.application.key_bindings.add(str(index + 1), eager=True)
        def _(event: Any) -> None:
            control.pointed_at = index

    for index in range(min(len(options), 9)):
        move_to(index)
    return prompt.unsafe_ask()


def _number_prompt(question: str, options: list[tuple[str, str]], default: str) -> str:
    print(question)
    for number, (_, title) in enumerate(options, 1):
        print(f"  {number}  {title}")
    usual = [value for value, _ in options].index(default) + 1
    while True:
        typed = input(f"Type a number and press Enter, Ctrl+C to cancel [{usual}]: ").strip() or str(usual)
        if typed.isdecimal() and 1 <= int(typed) <= len(options):
            return options[int(typed) - 1][0]
        print(f"Type a number from 1 to {len(options)}.")


def choose(question: str, options: list[tuple[str, str]], default: str) -> str:
    """Ask for one of the (value, title) options. Ctrl+C raises KeyboardInterrupt."""
    answer = None
    if os.environ.get("TERM", "").lower() not in {"dumb", "unknown"}:
        try:
            answer = _arrow_prompt(question, options, default)
        except Exception:  # noqa: BLE001 - whatever stops the arrow-key prompt, numbers still work
            pass
        else:
            # The prompt removes itself. Leave the question and the answer on the screen.
            print(f"{question}\n  {dict(options)[answer]}")
    if answer is None:
        answer = _number_prompt(question, options, default)
    print()
    return answer


# --- providers ---------------------------------------------------------------


def _name(provider: str) -> str:
    return next(item.name for item in agents.PROVIDERS if item.id == provider)


def _works(provider: str) -> bool:
    try:
        agents.which_runtime(provider)
    except agents.AgentError:
        return False
    return True


def find_providers() -> list[str]:
    """The ids of the providers that run here, in the list's order. Each check can take a while."""
    ids = [item.id for item in agents.PROVIDERS]
    shown = _is_terminal(sys.stdout)
    if shown:
        print(LOOKING, end="\r", flush=True)
    with ThreadPoolExecutor(len(ids)) as pool:
        works = list(pool.map(_works, ids))
    if shown:
        print(" " * len(LOOKING), end="\r", flush=True)
    return [provider for provider, ok in zip(ids, works) if ok]


def _find_or_stop() -> list[str]:
    found = find_providers()
    if not found:
        links = "\n".join(f"  {item.name:<13}  {item.install}" for item in agents.PROVIDERS)
        raise SystemExit(
            f"No provider found. stationcrew needs at least one of these:\n{links}\n\nInstall one, then run stationcrew again."
        )
    return found


def _require(provider: str) -> None:
    if not _works(provider):
        item = next(item for item in agents.PROVIDERS if item.id == provider)
        raise SystemExit(f"{item.name} was not found, or it could not run. Nothing was saved.\nInstall it: {item.install}")


def _only_one(provider: str) -> None:
    print(f"Your default provider is {_name(provider)}, the only one found.\n")


# --- settings ----------------------------------------------------------------


def needed() -> bool:
    return not agents.CONFIG_PATH.exists() or agents.load_config().get("setup") == "pending"


def _assign(item: dict[str, Any], provider: str) -> None:
    if item["runtime"] != provider:
        item["runtime"] = provider
        # They belong to the provider they were chosen for.
        item.pop("model", None)
        item.pop("effort", None)


def _add_missing(cfg: dict[str, Any], provider: str) -> list[str]:
    """Add the default agents that aren't there, and bring back removed ones as the user left them."""
    by_name = {item["name"]: item for item in cfg["agents"]}
    has_master = any(
        agents.is_orchestrator(item) for item in cfg["agents"] if not item.get("chat") and not item.get("killed")
    )
    added = []
    for sample in agents.sample_config()["agents"]:
        item = by_name.get(sample["name"])
        if (item and not item.get("killed")) or (sample["name"] == MASTER and has_master):
            continue
        if item:
            item["killed"] = False
        else:
            item = sample
            cfg["agents"].append(item)
        _assign(item, provider)
        added.append(item["name"])
    return added


def _instruct_master(cfg: dict[str, Any], team: bool) -> None:
    """Fit the master's instructions to the agents it has, unless the user edited them."""
    with_team = next(item["instructions"] for item in agents.sample_config()["agents"] if item["name"] == MASTER)
    old, new = (MASTER_ONLY, with_team) if team else (with_team, MASTER_ONLY)
    for item in cfg["agents"]:
        if agents.is_orchestrator(item) and (item.get("instructions") or "").strip() == old:
            item["instructions"] = new


def _runtimes(cfg: dict[str, Any]) -> dict[str, str]:
    return {item["name"]: item["runtime"] for item in cfg["agents"]}


def _forget_sessions(before: dict[str, str], cfg: dict[str, Any]) -> None:
    """A session belongs to the provider it was started with."""
    for name, runtime in _runtimes(cfg).items():
        if before.get(name, runtime) != runtime and agents.state_path(name).exists():
            state = agents.read_state(name)
            state["session_id"] = None
            agents.write_state(name, state)


def _has_session(name: str) -> bool:
    return (
        agents.CONFIG_PATH.exists() and agents.state_path(name).exists() and bool(agents.read_state(name).get("session_id"))
    )


def _save_first(provider: str, start: str, folder: Path | None, chosen: bool = True, talk: bool = False) -> str | None:
    """Save every choice at once. Returns the folder the agents work in.

    If the user chose nothing, agents they removed or moved to another provider stay that way.
    """
    with agents.CONFIG_LOCK:
        cfg = agents.load_config() if agents.CONFIG_PATH.exists() else agents.sample_config()
        before = _runtimes(cfg)
        cfg.pop("setup", None)
        cfg["default_provider"] = provider
        if talk:
            cfg["voice"] = voice.WANTED
        if folder and not cfg.get("project"):
            cfg["project"] = str(folder)
            cfg.setdefault("new_chat_folder", str(folder))
        samples = {item["name"]: item for item in agents.sample_config()["agents"]}
        if start == "team":
            if chosen:
                _add_missing(cfg, provider)
        else:
            # Without a provider, stationcrew may already have run with the sample team. Keep what the user edited or used.
            used = {item.get("preset") for item in cfg["agents"]}
            cfg["agents"] = [
                item for item in cfg["agents"]
                if item["name"] == MASTER or item["name"] in used or item != samples.get(item["name"]) or _has_session(item["name"])
            ]
        for item in cfg["agents"]:
            if item["name"] in samples and (chosen or item["runtime"] == samples[item["name"]]["runtime"]):
                _assign(item, provider)
            if chosen and item["name"] == MASTER and item.get("killed"):
                item["killed"] = False
        _instruct_master(cfg, start == "team")
        agents.save_config(cfg)
    _forget_sessions(before, cfg)
    return cfg.get("project")


def _change_default(provider: str) -> None:
    master = agents.find_orchestrator()
    if master:
        agent = agents.require_agent(master)
        if agent["runtime"] != provider:
            # First, because it refuses while the master is busy.
            agents.save_preset(master, provider, agent["role"], agent["instructions"])
    with agents.CONFIG_LOCK:
        cfg = agents.load_config()
        cfg["default_provider"] = provider
        agents.save_config(cfg)
    print(f"Your default provider is now {_name(provider)}. Your master agent uses it in new chats.")


def _add_team() -> None:
    provider = agents.default_provider()
    # Checked before the settings are loaded to be changed, because it is slow and a running server can save meanwhile.
    if _add_missing(agents.load_config(), provider):
        _require(provider)
    with agents.CONFIG_LOCK:
        cfg = agents.load_config()
        before = _runtimes(cfg)
        added = _add_missing(cfg, provider)
        _instruct_master(cfg, True)
        agents.save_config(cfg)
    if not added:
        print("No default agents are missing.")
        return
    _forget_sessions(before, cfg)
    names = ["master" if name == MASTER else name for name in added]
    listed = " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))
    print(f"Added {listed}. Your other agents are unchanged.")


# --- flows -------------------------------------------------------------------


def _summary(provider: str, start: str, folder: str | None, talk: bool = False) -> None:
    print(
        "Ready\n"
        f"  Default provider  {_name(provider)}\n"
        f"  Start             {STARTS[start]}\n"
        f"  Folder            {folder or 'Not chosen yet. Choose one in the browser.'}\n"
        + ("  Voice             Downloads while you work. Then press the microphone in the browser.\n" if talk else "")
        + "  To change this later: stationcrew setup"
    )


def _voice_size() -> int:
    """What dictation would download, in MB. 0 when it can't work here or is there already."""
    # Without voice.status(), which reads the settings: until the last answer, nothing is saved.
    return 0 if voice.unsupported() else round(voice.size() / 1e6)


def _ask_first(folder: Path | None) -> None:
    found = _find_or_stop()
    one = len(found) == 1
    size = _voice_size()
    total = 1 + (not one) + bool(size)
    step = iter(range(1, total + 1))

    def ask(question: str, options: list[tuple[str, str]], default: str) -> str:
        return choose(f"{next(step)} of {total}  {question}" if total > 1 else question, options, default)

    print(f"Welcome to stationcrew. {CHOICES[total - 1]}\n\nProviders found on this computer")
    for item in agents.PROVIDERS:
        print(f"  {item.name:<13}  {'found' if item.id in found else 'not found'}")
    print()
    provider = found[0]
    if one:
        _only_one(provider)
    else:
        provider = ask(WHICH, [(item, _name(item)) for item in found], provider)
    start = ask(
        HOW,
        [
            ("team", "Default team    Master, researcher, planner, implementer and tester."),
            ("master", "Master only     One agent. It creates others when a job needs them."),
        ],
        "team",
    )
    talk = bool(size) and ask(
        TALK,
        [
            ("no", "Not now    You can still switch it on in the browser."),
            ("yes", f"Yes        Downloads {size} MB. It understands English, and your voice stays on this computer."),
        ],
        "no",
    ) == "yes"
    _summary(provider, start, _save_first(provider, start, folder, talk=talk), talk)


def _use_defaults(provider: str, folder: Path | None) -> None:
    project = _save_first(provider, "team", folder, chosen=False)
    print(f'Using the default team on {_name(provider)}. Run "stationcrew setup" to change this.')
    if project:
        print(f"Agents will work in {project}. You can choose another folder in the browser.")


def _run_again() -> None:
    count = len(agents.presets())
    print(f"You have {count} agents. Setup keeps all of them.\n" if count != 1 else "You have 1 agent. Setup keeps it.\n")
    todo = choose(
        "What do you want to change?",
        [("provider", "Change the default provider"), ("team", "Add the missing default agents"), ("cancel", "Cancel")],
        "provider",
    )
    if todo == "cancel":
        print("Nothing was changed.")
        return
    if todo == "team":
        _add_team()
    else:
        found = _find_or_stop()
        provider, current = found[0], agents.default_provider()
        if len(found) == 1:
            _only_one(provider)
        else:
            provider = choose(WHICH, [(item, _name(item)) for item in found], current if current in found else provider)
        _change_default(provider)
    print("\nStart it with: stationcrew")


def _cancelled() -> SystemExit:
    return SystemExit("\nSetup cancelled. Nothing was saved.")


def first_run(folder: Path | None) -> None:
    """Before the server starts. Does nothing for a user who already has settings."""
    if not needed():
        return
    try:
        if interactive():
            _ask_first(folder)
        elif found := find_providers():
            _use_defaults(found[0], folder)
        else:
            # The settings keep their mark, so the next start asks.
            if folder and not agents.load_config().get("project"):
                agents.set_project(folder)
            print("No provider found. Agents can't answer until you install one.")
    except (KeyboardInterrupt, EOFError):
        raise _cancelled() from None


def main(argv: list[str], folder: Path | None) -> None:
    parser = argparse.ArgumentParser(
        prog="stationcrew setup",
        description="Choose the default provider and the agents to start with. With an option, setup asks nothing.",
    )
    parser.add_argument("--provider", choices=[item.id for item in agents.PROVIDERS], help="the default provider")
    parser.add_argument("--start", choices=["master", "team"], help="only the master, or the default team")
    args = parser.parse_args(argv)
    try:
        if args.provider:
            _require(args.provider)
        if needed():
            if args.provider or args.start:
                provider, start = args.provider or _find_or_stop()[0], args.start or "team"
                _summary(provider, start, _save_first(provider, start, folder))
            elif interactive():
                _ask_first(folder)
            else:
                _use_defaults(_find_or_stop()[0], folder)
            print("\nStart it with: stationcrew")
        elif args.provider or args.start:
            if args.provider:
                _change_default(args.provider)
            if args.start == "team":
                _add_team()
            elif args.start == "master":
                print("Setup never removes agents, so yours are all kept.")
            print("\nStart it with: stationcrew")
        elif interactive():
            _run_again()
        else:
            raise SystemExit("Setup can't ask questions here. Use: stationcrew setup --provider <provider> --start master|team")
    except (KeyboardInterrupt, EOFError):
        raise _cancelled() from None
