#!/usr/bin/env python3
"""
Clean up some files.

Usage:
    sortof [options] PATH DESTINATION [PATTERN]
    sortof --resume [<id>]

Options:
    -h, --help              Display this message.
    --version               Show version information.
    -S SIZE, --size SIZE    Skip files smaller than SIZE (e.g. 5B, 1k, 2 M, 3 GiB).
    -s TYPE, --sort TYPE    Sort by TYPE: added (default), modified, created, name.
    --asc                   Sort in ascending order.
    --desc                  Sort in descending order.
    --resume                Resume a session; without <id>, pick from the last 5.

PATTERN is an optional case-insensitive fnmatch glob (e.g. '*.jpg') that
restricts which entries are shown.
"""

from docopt import docopt
from pathlib import Path
from colorama import init, Fore, Style
from Foundation import NSURL, NSURLAddedToDirectoryDateKey

from collections import deque

import fnmatch
import os
import re
import subprocess
import time

from .moves import Move, compose, invert, perform
from .previews import print_preview, decorate_choices_with_media_player, play_media
from .ui import Choice, ask_for_choices, input_until_valid
from .resume import (
    new_uuid, save_state, delete_state, list_states, find_state,
)

VERSION="1.0"

SIZE_UNITS = {
    'B': 1,
    'K': 1000, 'KB': 1000, 'KIB': 1024,
    'M': 1000**2, 'MB': 1000**2, 'MIB': 1024**2,
    'G': 1000**3, 'GB': 1000**3, 'GIB': 1024**3,
    'T': 1000**4, 'TB': 1000**4, 'TIB': 1024**4,
}

def parse_size(s):
    match = re.match(r'^\s*(\d+(?:\.\d+)?)\s*([KMGT]i?B?|B)?\s*$', s, re.IGNORECASE)
    if not match:
        raise ValueError("Invalid size: {}".format(s))

    return int(float(match.group(1)) * SIZE_UNITS[(match.group(2) or 'B').upper()])


def path_size(path):
    if path.is_file():
        return path.stat().st_size

    result = subprocess.run(
        ["du", "-sk", str(path)],
        capture_output=True, text=True, check=True,
    )
    return int(result.stdout.split()[0]) * 1024


SORT_TYPES = {
    'a': 'added', 'add': 'added', 'added': 'added',
    'm': 'modified', 'mod': 'modified', 'modified': 'modified',
    'c': 'created', 'created': 'created',
    'name': 'name', 'alpha': 'name', 'alphabetical': 'name',
}


def parse_sort(s):
    key = s.lower()
    if key not in SORT_TYPES:
        raise ValueError("Invalid sort type: {}".format(s))
    return SORT_TYPES[key]


def date_added(path):
    url = NSURL.fileURLWithPath_(str(path))
    success, value, _ = url.getResourceValue_forKey_error_(
        None, NSURLAddedToDirectoryDateKey, None
    )
    if success and value is not None:
        return value.timeIntervalSince1970()
    return 0.0


SORT_KEYS = {
    'name': (lambda p: p.name.lower(), False),
    'modified': (lambda p: p.stat().st_mtime, True),
    'created': (lambda p: p.stat().st_birthtime, True),
    'added': (date_added, True),
}


def sort_entries(entries, sort_type, reverse=None):
    key, default_reverse = SORT_KEYS[sort_type]
    if reverse is None:
        reverse = default_reverse
    return sorted(entries, key=key, reverse=reverse)


def clean_loop(state, persist):
    p = Path(state["path"])
    dest = Path(state["destination"])
    min_size = state["min_size"]

    move_choices = [
        Choice("!", "Abort the operation")
    ]

    for subdest in dest.iterdir():
        if not subdest.is_dir():
            continue

        move_choices.append(
            Choice(subdest.name)
        )

    entries = deque(p / name for name in state["queue"])
    pending = [Move(m["name"], Path(m["src"]), Path(m["dst"])) for m in state["pending"]]

    def save(current=None):
        # `current` is popped from `entries` while being decided; put it back
        # at the front of the snapshot so a resume re-shows it.
        queue = ([current] if current is not None else []) + list(entries)
        state["queue"] = [e.name for e in queue]
        state["pending"] = [
            {"name": m.name, "src": str(m.src), "dst": str(m.dst)} for m in pending
        ]
        persist(state)

    current = None

    try:
        while entries:
            subpath = entries.popleft()
            current = subpath

            if min_size and path_size(subpath) < min_size:
                current = None
                continue

            print_preview(subpath)

            while True:
                choices = [
                    Choice("skip", "Go to the next item"),
                    Choice("move", "Move to other directory"),
                    Choice("open", "Open the file"),
                    Choice("create", "Create a directory and then move"),
                ]
                default_choice, choices = decorate_choices_with_media_player(subpath, choices)
                if pending:
                    choices.append(Choice("undo", "Undo a recent move (u, u1-9)"))
                    choices.append(Choice("apply", "Apply all pending moves"))

                response, tail = ask_for_choices(choices, default=default_choice)

                if response == "skip":
                    break

                if response == "play":
                    play_media(subpath)
                    continue

                if response == "move":
                    directory, _ = ask_for_choices(move_choices, case_sensitive=False, read=tail)

                    if directory == '!':
                        continue

                    pending = compose(pending, [Move(subpath.name, p, dest / directory)])
                    print(Fore.YELLOW + "  -> {} ({} pending)".format(directory, len(pending)) + Style.RESET_ALL)
                    break

                if response == "open":
                    subprocess.Popen(["open", subpath], start_new_session=True)
                    continue

                if response == "create":
                    directory = input_until_valid("mkdir: ", "Input new directory name")

                    new_dir = dest / directory

                    pending = compose(pending, [Move(subpath.name, p, new_dir)])
                    move_choices.append(Choice(new_dir.name))
                    print(Fore.YELLOW + "  -> {} ({} pending)".format(directory, len(pending)) + Style.RESET_ALL)
                    break

                if response == "undo":
                    n = len(pending)
                    idx = n - 1
                    if tail and tail.isdigit():
                        i = int(tail)
                        if 1 <= i <= n:
                            idx = n - i
                    target = pending[idx]
                    pending = compose(pending, invert(pending[idx:idx + 1]))
                    entries.appendleft(target.src / target.name)
                    print(Fore.YELLOW + "  undone: {} -> {} ({} pending)".format(
                        target.name, target.dst.name, len(pending)
                    ) + Style.RESET_ALL)
                    # Stay on the current item; the undone entry is now queued
                    # next. (A `break` here would drop the current item.)
                    continue

                if response == "apply":
                    perform(pending)
                    print(Fore.YELLOW + "  applied {} move(s)".format(len(pending)) + Style.RESET_ALL)
                    pending = []
                    save(current)
                    continue

            current = None

    except (KeyboardInterrupt, EOFError):
        print("")

    # An item interrupted mid-decision is still popped; re-queue it so a
    # resume picks up exactly where we left off.
    if current is not None:
        entries.appendleft(current)
        current = None

    if pending:
        print("{} pending move(s):".format(len(pending)))
        for i, m in enumerate(pending, 1):
            print("  {}. {} -> {}".format(i, m.name, m.dst.name))
        try:
            response, _ = ask_for_choices([
                Choice("apply", "Apply pending moves"),
                Choice("keep", "Keep them pending for --resume"),
                Choice("discard", "Discard pending moves"),
            ])
            if response == "apply":
                perform(pending)
                print("Applied {} move(s).".format(len(pending)))
                pending = []
            elif response == "discard":
                # Return the sources to the queue so they aren't lost from a
                # resumed session; the user can revisit them.
                entries.extendleft(reversed([m.src / m.name for m in pending]))
                pending = []
        except (KeyboardInterrupt, EOFError):
            print("")

    save()


def build_state(arguments):
    min_size = parse_size(arguments['--size']) if arguments['--size'] else 0
    sort_type = parse_sort(arguments['--sort']) if arguments['--sort'] else 'added'

    reverse = None
    if arguments['--asc']:
        reverse = False
    elif arguments['--desc']:
        reverse = True

    p = Path(arguments['PATH'])
    dest = Path(arguments['DESTINATION'])
    pattern = arguments['PATTERN']

    entries = p.iterdir()
    if pattern:
        pat = pattern.lower()
        entries = (e for e in entries if fnmatch.fnmatchcase(e.name.lower(), pat))
    entries = sort_entries(entries, sort_type, reverse=reverse)

    now = time.time()
    return {
        "uuid": new_uuid(),
        "cwd": os.getcwd(),
        "path": str(p),
        "destination": str(dest),
        "sort_type": sort_type,
        "reverse": reverse,
        "min_size": min_size,
        "pattern": pattern,
        "queue": [e.name for e in entries],
        "pending": [],
        "created_at": now,
        "updated_at": now,
    }


def time_ago(ts):
    if not ts:
        return "?"
    delta = time.time() - ts
    if delta < 60:
        return "just now"
    if delta < 3600:
        return "{}m ago".format(int(delta // 60))
    if delta < 86400:
        return "{}h ago".format(int(delta // 3600))
    return "{}d ago".format(int(delta // 86400))


def describe_state(state):
    return "{}  ·  {} left, {} pending  ·  {}  ·  {}".format(
        state.get("path", "?"),
        len(state.get("queue", [])),
        len(state.get("pending", [])),
        time_ago(state.get("updated_at")),
        state.get("uuid", "")[:8],
    )


def pick_state(states):
    print("Resume which session? (last {})".format(len(states)))
    for i, state in enumerate(states, 1):
        print("  {}. {}".format(i, describe_state(state)))

    while True:
        try:
            answer = input("Pick [1-{}] or q: ".format(len(states))).strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("")
            return None

        if answer in ('q', ''):
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(states):
            return states[int(answer) - 1]

        print("Enter a number 1-{} or q.".format(len(states)))


def prepare_resume(state):
    """Drop queue/pending entries whose files are gone, then announce."""
    p = Path(state["path"])
    if not p.is_dir():
        print("Source path no longer exists: {}".format(p))
        return None

    present = {e.name for e in p.iterdir()}

    original_queue = state.get("queue", [])
    state["queue"] = [name for name in original_queue if name in present]

    original_pending = state.get("pending", [])
    state["pending"] = [
        m for m in original_pending if (Path(m["src"]) / m["name"]).exists()
    ]

    dropped_queue = len(original_queue) - len(state["queue"])
    dropped_pending = len(original_pending) - len(state["pending"])

    print(Fore.CYAN + "Resuming {}  ({} left, {} pending)".format(
        state.get("uuid", "")[:8], len(state["queue"]), len(state["pending"])
    ) + Style.RESET_ALL)
    if dropped_queue or dropped_pending:
        print(Fore.LIGHTBLACK_EX + "  ({} queued / {} pending no longer present)".format(
            dropped_queue, dropped_pending
        ) + Style.RESET_ALL)

    return state


def resolve_resume(session_id):
    if session_id:
        state, error = find_state(session_id)
        if error:
            print(error)
            return None
        return prepare_resume(state)

    states = list_states(limit=5)
    if not states:
        print("No resumable sessions for this directory.")
        return None

    state = pick_state(states)
    if state is None:
        return None
    return prepare_resume(state)


def persist(state):
    # A finished session (nothing queued, nothing pending) leaves no file.
    if not state["queue"] and not state["pending"]:
        delete_state(state)
    else:
        save_state(state)


def main():
    init()

    arguments = docopt(__doc__, version=VERSION)

    if arguments['--resume']:
        state = resolve_resume(arguments['<id>'])
        if state is None:
            return
    else:
        state = build_state(arguments)

    try:
        clean_loop(state, persist)
    except (KeyboardInterrupt, EOFError):
        print("")

    p = Path(state["path"])
    print("{} files left in {}".format(sum(1 for _ in p.iterdir()), p))


if __name__ == "__main__":
    main()
