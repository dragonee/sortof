from collections import namedtuple
from pathlib import Path


Move = namedtuple('Move', ['name', 'src', 'dst'])


def reduce(moves):
    """Remove cycles from a list of moves.

    For each name, traces states visited (starting from first move's src,
    appending each dst). When a state is revisited, truncates back to that
    state. Returns one Move per name from original source to final
    destination, omitting identity moves (src == dst).
    """
    per_name = {}
    order = []
    for m in moves:
        if m.name not in per_name:
            per_name[m.name] = []
            order.append(m.name)
        per_name[m.name].append(m)

    result = []
    for name in order:
        chain = per_name[name]
        states = [chain[0].src]
        for m in chain:
            dst = m.dst
            try:
                idx = states.index(dst)
                states = states[:idx + 1]
            except ValueError:
                states.append(dst)

        if states[0] != states[-1]:
            result.append(Move(name, states[0], states[-1]))

    return result


def compose(a, b):
    """Group multiplication: concatenation + reduction."""
    return reduce(list(a) + list(b))


def invert(moves):
    """Group inverse: reverse each move's direction and order."""
    return [Move(m.name, m.dst, m.src) for m in reversed(moves)]


def apply_to(moves, state):
    """Apply moves (group action) to a set of (name, bucket) pairs.

    Returns a new set with each name moved to its final destination.
    Names not in the moves remain unchanged. Expects already-reduced moves.
    """
    lookup = {m.name: m.dst for m in moves}
    return {(name, lookup.get(name, bucket)) for name, bucket in state}


def perform(moves):
    """Execute moves as file renames on disk.

    Expects already-reduced moves (as returned by compose).
    """
    for m in moves:
        src_path = Path(m.src) / m.name
        dst_path = Path(m.dst) / m.name
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        src_path.rename(dst_path)
