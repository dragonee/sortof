#!/usr/bin/env python3
"""
Clean up some files.

Usage:
    sortof [options] PATH DESTINATION [PATTERN]

Options:
    -h, --help              Display this message.
    --version               Show version information.
    -S SIZE, --size SIZE    Skip files smaller than SIZE (e.g. 5B, 1k, 2 M, 3 GiB).
    -s TYPE, --sort TYPE    Sort by TYPE: added (default), modified, created, name.
    --asc                   Sort in ascending order.
    --desc                  Sort in descending order.

PATTERN is an optional case-insensitive fnmatch glob (e.g. '*.jpg') that
restricts which entries are shown.
"""

from docopt import docopt
from pathlib import Path
from colorama import init, Fore, Style
from Foundation import NSURL, NSURLAddedToDirectoryDateKey

from collections import deque

import fnmatch
import re
import subprocess

from .moves import Move, compose, invert, perform
from .previews import print_preview, decorate_choices_with_media_player, play_media
from .ui import Choice, ask_for_choices, input_until_valid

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


def clean_loop(path, destination, min_size=0, sort_type='added', reverse=None, pattern=None):
    p = Path(path)

    dest = Path(destination)

    move_choices = [
        Choice("!", "Abort the operation")
    ]

    for subdest in dest.iterdir():
        if not subdest.is_dir():
            continue

        move_choices.append(
            Choice(subdest.name)
        )

    entries = p.iterdir()
    if pattern:
        pat = pattern.lower()
        entries = (e for e in entries if fnmatch.fnmatchcase(e.name.lower(), pat))
    entries = deque(sort_entries(entries, sort_type, reverse=reverse))

    pending = []

    try:
        while entries:
            subpath = entries.popleft()

            if min_size and path_size(subpath) < min_size:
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
                    break

                if response == "apply":
                    perform(pending)
                    print(Fore.YELLOW + "  applied {} move(s)".format(len(pending)) + Style.RESET_ALL)
                    pending = []
                    continue

    except (KeyboardInterrupt, EOFError):
        print("")

    if pending:
        print("{} pending move(s):".format(len(pending)))
        for i, m in enumerate(pending, 1):
            print("  {}. {} -> {}".format(i, m.name, m.dst.name))
        try:
            response, _ = ask_for_choices([
                Choice("apply", "Apply pending moves"),
                Choice("discard", "Discard pending moves"),
            ])
            if response == "apply":
                perform(pending)
                print("Applied {} move(s).".format(len(pending)))
        except (KeyboardInterrupt, EOFError):
            print("")


def main():
    init()

    arguments = docopt(__doc__, version=VERSION)

    min_size = parse_size(arguments['--size']) if arguments['--size'] else 0
    sort_type = parse_sort(arguments['--sort']) if arguments['--sort'] else 'added'

    reverse = None
    if arguments['--asc']:
        reverse = False
    elif arguments['--desc']:
        reverse = True

    try:
        clean_loop(
            arguments['PATH'], arguments['DESTINATION'],
            min_size=min_size, sort_type=sort_type, reverse=reverse,
            pattern=arguments['PATTERN'],
        )
    except (KeyboardInterrupt, EOFError):
        print("")

    p = Path(arguments['PATH'])
    print("{} files left in {}".format(sum(1 for _ in p.iterdir()), p))


if __name__ == "__main__":
    main()
