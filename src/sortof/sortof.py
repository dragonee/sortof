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
from collections import namedtuple
from colorama import init, Fore, Style
from Foundation import NSURL, NSURLAddedToDirectoryDateKey

import fnmatch
import json
import os
import re
import select
import socket
import subprocess
import sys
import tarfile
import termios
import time
import tty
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


IMAGE_EXTS = {
    '.bmp', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif',
    '.tiff', '.tif', '.heic', '.heif', '.ico', '.jp2',
    '.pbm', '.pgm', '.ppm',
}


def show_image_sixel(path):
    suffix = path.suffix.lower()
    if suffix == '.pdf':
        args = [
            "magick", "-density", "150",
            "-background", "white", "-alpha", "remove", "-alpha", "off",
            "{}[0]".format(path), "-geometry", "800x480", "sixel:-",
        ]
    elif suffix in IMAGE_EXTS:
        args = ["magick", str(path), "-geometry", "800x480", "sixel:-"]
    else:
        return False
    try:
        subprocess.run(args, check=False)
    except FileNotFoundError:
        return False
    print()
    return True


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


def format_table_preview(rows, truncated_rows, header=None):
    rows = [list(r) for r in rows if any(v not in (None, '') for v in r)]
    if not rows:
        return None

    def fmt(v):
        if v is None:
            return ''
        s = str(v).replace('\n', ' ').replace('\r', ' ')
        return s if len(s) <= 15 else s[:14] + '…'

    max_cols = 6
    ncols = min(max(len(r) for r in rows), max_cols)
    truncated_cols = any(len(r) > max_cols for r in rows)

    widths = [0] * ncols
    for r in rows:
        for j in range(ncols):
            v = r[j] if j < len(r) else None
            widths[j] = max(widths[j], len(fmt(v)))

    lines = []
    if header:
        lines.append('[{}]'.format(header))
    for r in rows:
        cells = []
        for j in range(ncols):
            v = r[j] if j < len(r) else None
            cells.append(fmt(v).ljust(widths[j]))
        line = ' | '.join(cells).rstrip()
        if truncated_cols:
            line += ' …'
        lines.append(line)
    if truncated_rows:
        lines.append('...')

    return lines


XLSX_EXTS = {'.xlsx', '.xlsm'}


def xlsx_preview(path):
    if path.suffix.lower() not in XLSX_EXTS:
        return None
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception:
        return None

    try:
        ws = wb[wb.sheetnames[0]]
        rows = []
        truncated_rows = False
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= 8:
                truncated_rows = True
                break
            rows.append(row)
        header = wb.sheetnames[0] if len(wb.sheetnames) > 1 else None
    finally:
        wb.close()

    return format_table_preview(rows, truncated_rows, header=header)


def csv_preview(path):
    if not path.is_file() or path.suffix.lower() != '.csv':
        return None
    try:
        import csv
        with open(path, 'r', encoding='utf-8', errors='replace', newline='') as f:
            sample = f.read(4096)
            f.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=',;\t|')
            except csv.Error:
                dialect = csv.excel
            reader = csv.reader(f, dialect)
            rows = []
            truncated_rows = False
            for i, row in enumerate(reader):
                if i >= 8:
                    truncated_rows = True
                    break
                rows.append(row)
    except OSError:
        return None

    return format_table_preview(rows, truncated_rows)


TEXT_EXTS = {'.txt', '.md', '.markdown'}


def text_preview(path):
    if not path.is_file() or path.suffix.lower() not in TEXT_EXTS:
        return None
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            lines = []
            for i, line in enumerate(f):
                if i >= 10:
                    break
                lines.append(line.rstrip('\n'))
    except OSError:
        return None
    return lines or None


def dir_preview(path):
    if not path.is_dir():
        return None
    try:
        entries = sorted(
            path.iterdir(),
            key=lambda p: (not p.is_dir(), p.name.lower()),
        )
    except OSError:
        return None
    lines = []
    for entry in entries[:10]:
        if entry.is_dir():
            lines.append(Fore.LIGHTBLUE_EX + entry.name + '/')
        else:
            lines.append(entry.name)
    if len(entries) > 10:
        lines.append('...')
    return lines or None


def pptx_preview(path):
    if not path.is_file() or path.suffix.lower() != '.pptx':
        return None

    try:
        with zipfile.ZipFile(path) as z:
            thumb_name = next(
                (n for n in z.namelist() if n.startswith('docProps/thumbnail.')),
                None,
            )
            if thumb_name:
                thumb_bytes = z.read(thumb_name)
                try:
                    subprocess.run(
                        ["magick", "-", "-geometry", "512x384", "sixel:-"],
                        input=thumb_bytes, check=False,
                    )
                    print()
                    return None
                except FileNotFoundError:
                    pass
    except (zipfile.BadZipFile, OSError):
        pass

    try:
        import pptx
        prs = pptx.Presentation(str(path))
    except Exception:
        return None

    slides = list(prs.slides)
    if not slides:
        return None

    lines = []
    for shape in slides[0].shapes:
        if not shape.has_text_frame:
            continue
        for para in shape.text_frame.paragraphs:
            text = para.text.strip()
            if not text:
                continue
            if len(text) > 80:
                text = text[:79] + '…'
            lines.append(text)
            if len(lines) >= 10:
                return lines
    return lines or None


DOCX_EXTS = {'.docx'}


def docx_preview(path):
    if not path.is_file() or path.suffix.lower() not in DOCX_EXTS:
        return None
    try:
        import docx
        doc = docx.Document(str(path))
    except Exception:
        return None
    lines = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        if len(text) > 80:
            text = text[:79] + '…'
        lines.append(text)
        if len(lines) >= 10:
            break
    return lines or None


PREVIEW_FUNCTIONS = [archive_preview, xlsx_preview, csv_preview, text_preview, docx_preview, pptx_preview, dir_preview]


def get_preview(path):
    for fn in PREVIEW_FUNCTIONS:
        result = fn(path)
        if result:
            return result
    return None


MEDIA_EXTS = {
    '.mp3', '.m4a', '.flac', '.wav', '.ogg', '.oga', '.opus', '.aac',
    '.wma', '.aiff', '.aif', '.ape', '.alac',
    '.mp4', '.mkv', '.avi', '.mov', '.webm', '.m4v', '.wmv', '.flv',
    '.mpg', '.mpeg', '.ts', '.3gp',
}


def mpv_send(sock_path, command):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(sock_path)
        s.sendall((json.dumps({"command": command}) + "\n").encode())
        s.close()
    except OSError:
        pass


def play_media(path):
    sock_path = "/tmp/sortof-mpv-{}.sock".format(os.getpid())
    try:
        os.unlink(sock_path)
    except FileNotFoundError:
        pass

    try:
        proc = subprocess.Popen(
            ["mpv", "--no-video", "--really-quiet",
             "--input-ipc-server={}".format(sock_path), str(path)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        print("mpv not found — install with: brew install mpv")
        return

    for _ in range(50):
        if os.path.exists(sock_path):
            break
        time.sleep(0.05)

    print(Fore.LIGHTBLACK_EX + "playing: f/n = +10s, x/esc = stop" + Style.RESET_ALL)

    fd = sys.stdin.fileno()
    old_attrs = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while select.select([sys.stdin], [], [], 0)[0]:
            sys.stdin.read(1)
        while proc.poll() is None:
            r, _, _ = select.select([sys.stdin], [], [], 0.1)
            if not r:
                continue
            ch = sys.stdin.read(1)
            if ch == '\x1b':
                if select.select([sys.stdin], [], [], 0.01)[0]:
                    sys.stdin.read(2)
                    continue
                mpv_send(sock_path, ["quit"])
                break
            if ch in ('x', 'X'):
                mpv_send(sock_path, ["quit"])
                break
            if ch in ('f', 'n', 'F', 'N'):
                mpv_send(sock_path, ["seek", 10])
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
        try:
            os.unlink(sock_path)
        except FileNotFoundError:
            pass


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
    entries = sort_entries(entries, sort_type, reverse=reverse)

    for subpath in entries:
        if min_size and path_size(subpath) < min_size:
            continue

        if not subpath.is_dir():
            show_image_sixel(subpath)

        preview = get_preview(subpath)
        if preview:
            for line in preview:
                print(Fore.LIGHTBLACK_EX + ': ' + line + Style.RESET_ALL)

        foreground_color = Fore.LIGHTBLUE_EX if subpath.is_dir() else Fore.GREEN

        print(foreground_color + str(subpath.name) + Style.RESET_ALL)

        choices = [
            Choice("skip", "Go to the next item"),
            Choice("move", "Move to other directory"),
            Choice("open", "Open the file"),
            Choice("create", "Create a directory and then move"),
        ]
        if not subpath.is_dir() and subpath.suffix.lower() in MEDIA_EXTS:
            choices.insert(3, Choice("play", "Preview audio with mpv"))

        default_choice = "play" if any(c.name == "play" for c in choices) else "open"

        while True:
            response, tail = ask_for_choices(choices, default=default_choice)

            if response == "skip":
                break

            if response == "play":
                play_media(subpath)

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
