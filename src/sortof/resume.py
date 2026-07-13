"""Persist and restore sort sessions so they can be resumed later.

State lives under ~/.sortof/resume/<pwd_hash>/<uuid>.json, one file per
session. The pwd_hash buckets sessions by the directory they were started
in, so `--resume` only offers sessions relevant to where you are now.
"""

import hashlib
import json
import os
import time
import uuid
from pathlib import Path


def base_dir():
    return Path.home() / ".sortof" / "resume"


def pwd_hash(cwd=None):
    if cwd is None:
        cwd = os.getcwd()
    resolved = str(Path(cwd).resolve())
    return hashlib.sha256(resolved.encode()).hexdigest()[:16]


def session_dir(cwd=None):
    return base_dir() / pwd_hash(cwd)


def state_path(session_id, cwd=None):
    return session_dir(cwd) / "{}.json".format(session_id)


def new_uuid():
    return uuid.uuid4().hex


def save_state(state):
    """Write state atomically under its own uuid (same file across resumes)."""
    directory = session_dir(state.get("cwd"))
    directory.mkdir(parents=True, exist_ok=True)

    state["updated_at"] = time.time()

    path = directory / "{}.json".format(state["uuid"])
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    tmp.replace(path)


def delete_state(state):
    try:
        state_path(state["uuid"], state.get("cwd")).unlink()
    except FileNotFoundError:
        pass


def list_states(cwd=None, limit=5):
    """Return up to `limit` states for this directory, newest first."""
    directory = session_dir(cwd)
    if not directory.is_dir():
        return []

    states = []
    for f in directory.glob("*.json"):
        try:
            with open(f) as fh:
                states.append(json.load(fh))
        except (OSError, ValueError):
            continue

    states.sort(key=lambda s: s.get("updated_at", 0), reverse=True)
    return states[:limit]


def find_state(session_id, cwd=None):
    """Look up a session by exact uuid or unambiguous prefix.

    Returns (state, error_message); error_message is None on success.
    """
    states = list_states(cwd, limit=None)

    exact = [s for s in states if s.get("uuid") == session_id]
    if exact:
        return exact[0], None

    prefix = [s for s in states if s.get("uuid", "").startswith(session_id)]
    if len(prefix) == 1:
        return prefix[0], None
    if len(prefix) > 1:
        return None, "Ambiguous id '{}' matches {} sessions.".format(
            session_id, len(prefix)
        )
    return None, "No resumable session matching '{}'.".format(session_id)
