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
import tarfile
import zipfile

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


def list_archive_entries(path):
    name = path.name.lower()
    try:
        if name.endswith('.zip'):
            with zipfile.ZipFile(path) as z:
                return z.namelist()
        if name.endswith(('.tar.gz', '.tar.xz', '.tar.bz2')):
            with tarfile.open(path) as t:
                return t.getnames()
    except (zipfile.BadZipFile, tarfile.TarError, OSError, EOFError):
        pass
    return None


def parse_archive_tree(names):
    top_dirs = {}
    top_dir_seen = {}
    top_files = []
    top_files_seen = set()

    for raw in names:
        parts = [p for p in raw.split('/') if p and p != '.']
        if not parts:
            continue

        if len(parts) == 1:
            if raw.endswith('/'):
                if parts[0] not in top_dirs:
                    top_dirs[parts[0]] = []
                    top_dir_seen[parts[0]] = set()
            else:
                if parts[0] not in top_files_seen:
                    top_files_seen.add(parts[0])
                    top_files.append(parts[0])
        else:
            top, child = parts[0], parts[1]
            child_is_dir = len(parts) > 2 or raw.endswith('/')

            if top not in top_dirs:
                top_dirs[top] = []
                top_dir_seen[top] = set()

            if child in top_dir_seen[top]:
                if child_is_dir:
                    for i, (c, d) in enumerate(top_dirs[top]):
                        if c == child and not d:
                            top_dirs[top][i] = (c, True)
                            break
            else:
                top_dir_seen[top].add(child)
                top_dirs[top].append((child, child_is_dir))

    top_files = [f for f in top_files if f not in top_dirs]
    return top_dirs, top_files


def format_archive_preview(top_dirs, top_files):
    lines = []
    n_dirs = len(top_dirs)

    def render(child, is_dir):
        return child + ('/' if is_dir else '')

    def sort_children(children):
        return sorted(children, key=lambda x: (not x[1], x[0].lower()))

    sorted_dirs = sorted(top_dirs.items(), key=lambda x: x[0].lower())
    sorted_files = sorted(top_files, key=lambda x: x.lower())

    if n_dirs == 1 and not top_files:
        dir_name, children = sorted_dirs[0]
        children = sort_children(children)
        lines.append(dir_name + '/')
        for c, d in children[:5]:
            lines.append('  ' + render(c, d))
        if len(children) > 5:
            lines.append('  ...')
    elif 1 <= n_dirs <= 5:
        n = {1: 3, 2: 3, 3: 2, 4: 1, 5: 1}[n_dirs]
        for dir_name, children in sorted_dirs:
            children = sort_children(children)
            lines.append(dir_name + '/')
            for c, d in children[:n]:
                lines.append('  ' + render(c, d))
            if len(children) > n:
                lines.append('  ...')
        for f in sorted_files[:n]:
            lines.append(f)
        if len(sorted_files) > n:
            lines.append('...')
    elif n_dirs >= 6:
        cap = 9
        dir_names = [name for name, _ in sorted_dirs]
        for dn in dir_names[:cap]:
            lines.append(dn + '/')
        if len(lines) < cap:
            for f in sorted_files[:cap - len(lines)]:
                lines.append(f)
        if len(dir_names) + len(sorted_files) > len(lines):
            lines.append('...')
    else:
        for f in sorted_files[:9]:
            lines.append(f)
        if len(sorted_files) > 9:
            lines.append('...')

    return lines


def archive_preview(path):
    names = list_archive_entries(path)
    if names is None:
        return None
    top_dirs, top_files = parse_archive_tree(names)
    return format_archive_preview(top_dirs, top_files)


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

        if not subpath.is_dir():
            preview = archive_preview(subpath)
            if preview:
                for line in preview:
                    print(Fore.LIGHTBLACK_EX + ': ' + line + Style.RESET_ALL)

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
