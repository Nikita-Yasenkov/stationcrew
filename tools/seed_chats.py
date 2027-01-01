"""Fill an empty stationcrew home with finished chats for trying the chat list.

Five chats in one project and two without one, stored by stationcrew's own code,
as the server stores them. It never runs on the user's real home.

    uv run python tools/seed_chats.py <empty folder>

Then start stationcrew with STATIONCREW_HOME set to that folder and open the
address it prints, with #/chat/1 at the end: the oldest project chat, which
isn't among the latest three, is then open.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_CHATS = 5
LOOSE_CHATS = 2


def main() -> int:
    ask = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ask.add_argument("home", type=Path, help="an empty folder to use as STATIONCREW_HOME")
    home = ask.parse_args().home.expanduser().resolve()
    if home == (Path.home() / ".stationcrew").resolve():
        sys.exit("That is your real stationcrew home. Give an empty folder instead.")
    # Before stationcrew is imported: its modules look up their folders when they load.
    os.environ["STATIONCREW_HOME"] = str(home)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from stationcrew import chats

    if chats.list_chats():
        sys.exit(f"{home} already has chats. Give an empty folder.")
    project = home / "projects" / "shop"
    project.mkdir(parents=True, exist_ok=True)
    # Oldest first, so that the last one made is the newest, as if they were written one after another.
    made = [(f"Shop chat {n}", str(project)) for n in range(1, PROJECT_CHATS + 1)] + [(f"Loose chat {n}", None) for n in range(1, LOOSE_CHATS + 1)]
    for title, folder in made:
        chat = chats.create_chat(title, folder)
        chats.append_event(chat["id"], "user", "you", title)
        chats.append_event(chat["id"], "reply", "master", f"Done: {title}.")
        chats.update_chat(chat["id"], read=2, unread=0)
    print(f"Made {len(made)} chats in {home}:")
    for item in chats.list_chats():
        print(f"  {item['id']:>2}  {item['title']:<14} {item['project'] or '(no project)'}")
    print("Start stationcrew with STATIONCREW_HOME set to this folder, and open #/chat/1 to have a chat outside the latest three open.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
