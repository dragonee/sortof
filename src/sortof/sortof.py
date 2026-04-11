#!/usr/bin/env python3
"""
Clean up some files.

Usage:
    sortof [options] PATH DESTINATION

Options:
    -h, --help              Display this message.
    --version               Show version information.
    -s SIZE, --size SIZE    Skip files smaller than SIZE (e.g. 5B, 1k, 2 M, 3 GiB).
"""

from docopt import docopt
from pathlib import Path
from collections import namedtuple
from colorama import init, Fore, Style

import re
import subprocess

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

def input_until_valid(
    prompt,
    message,
    check=lambda x: x != '',
    default=None,
    default_prompt="{prompt} [{default}]: "
):
    if default:
        prompt = default_prompt.format(
            prompt=prompt.strip(': '),
            default=default,
        )

    while True:
        s = input(prompt)

        if s == '' and default:
            s = default

        if check(s):
            return s

        print(message)


Choice = namedtuple('Choice', ['name', 'description'], defaults=[''])

def ask_for_choices(choices, case_sensitive=True, read="", default=None):
    prompt = "[{},?] ".format(
        ",".join([choice.name.capitalize() for choice in choices])
    )

    def print_description():
        description = "{}".format(
            "\n".join([
                " ?- {}{}".format(
                    choice.name.capitalize(),
                    f": {choice.description}" if choice.description else ""
                )
                for choice in choices
            ])
        )

        print(description)

    if case_sensitive:
        match = lambda x, y: x == y
    else:
        match = lambda x, y: x.lower() == y.lower()

    if read:
        for choice in choices:
            if match(read[0], choice.name[0]):
                return (choice.name, read[1:])

    while True:
        s = input(prompt)

        if s == '?':
            print_description()
            continue

        if s == '' and default:
            return (default, '')

        for choice in choices:
            if match(s[0], choice.name[0]):
                return (choice.name, s[1:])


def clean_loop(path, destination, min_size=0):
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


    for subpath in p.iterdir():
        if min_size and path_size(subpath) < min_size:
            continue

        foreground_color = Fore.LIGHTBLUE_EX if subpath.is_dir() else Fore.GREEN

        print(foreground_color + str(subpath.name) + Style.RESET_ALL)

        while True:
            response, tail = ask_for_choices([
                Choice("skip", "Go to the next item"),
                Choice("move", "Move to other directory"),
                Choice("open", "Open the file"),
                Choice("create", "Create a directory and then move"),
            ], default="open")

            if response == "skip":
                break
            
            if response == "move":
                directory, _ = ask_for_choices(move_choices, case_sensitive=False, read=tail)

                if directory == '!':
                    continue

                subpath.rename(dest/directory/subpath.name)
                break
            
            if response == "open":
                subprocess.Popen(["open", subpath], start_new_session=True)
            
            if response == "create":
                directory = input_until_valid("mkdir: ", "Input new directory name")

                new_dir = dest/directory
                new_dir.mkdir(exist_ok=True)
                subpath.rename(new_dir/subpath.name)

                move_choices.append(
                    Choice(new_dir.name)
                )

                break


def main():
    init()

    arguments = docopt(__doc__, version=VERSION)

    min_size = parse_size(arguments['--size']) if arguments['--size'] else 0

    try:
        clean_loop(arguments['PATH'], arguments['DESTINATION'], min_size=min_size)
    except KeyboardInterrupt:
        print("")

    p = Path(arguments['PATH'])
    print("{} files left in {}".format(sum(1 for _ in p.iterdir()), p))


if __name__ == "__main__":
    main()