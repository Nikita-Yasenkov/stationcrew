"""Copy data that older versions kept beside the code into the user's data folder."""

from __future__ import annotations

import json
import shutil
import socket
from pathlib import Path

from . import paths

DEFAULT_PORT = 8765


def port_in_use(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _links(folder: str, names: list[str]) -> list[str]:
    """Links to skills in agents' folders. They lead outside, and agents get new ones when they run."""
    return [name for name in names if (Path(folder) / name).is_symlink()]


def copy_old_data(old: Path | None = None) -> bool:
    """Runs once. The old files stay where they are, as a backup."""
    old = old or Path(__file__).resolve().parents[1]
    settings = old / "agents.json"
    if paths.CONFIG_PATH.exists() or not settings.is_file():
        return False
    if port_in_use(DEFAULT_PORT):
        # The old version would keep writing to the old files after the copy.
        raise SystemExit("The old version is still running. Stop it (Ctrl+C in its window), then try again.")
    cfg = json.loads(settings.read_text(encoding="utf-8"))
    project = cfg.get("project")
    if project:
        cfg["project"] = project = str((old / Path(project).expanduser()).resolve())
    # The old version always listed its own folder. Keep it in the list.
    cfg.setdefault("folders", list(dict.fromkeys([*([project] if project else []), str(old)])))
    for source, target in ((".state", "state"), ("workspace", "workspace"), ("skills", "skills")):
        if (old / source).is_dir():
            shutil.copytree(old / source, paths.ROOT / target, ignore=_links, dirs_exist_ok=True)
    # Last, because this file marks the copy as finished.
    paths.ROOT.mkdir(parents=True, exist_ok=True)
    tmp = paths.CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    tmp.replace(paths.CONFIG_PATH)
    print(f"Copied your chats and settings to {paths.ROOT}. The old copies in {old} are no longer used.")
    return True
