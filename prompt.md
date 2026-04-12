now i'd like to treat the movement commands as group and the resulting transformation as a group action
  of move group on set S of all possible

  g \in G: g is a list of moves of directories to targets (name, src_bucket, dst_bucket) where bucket is

  multiplication is list concatenation + reduction function that removes multiple (name, _, _) elements
  from the list if a set of moves results in a cycle (e.g. [(name, "A", "B"), (name, "B", "A"), (name2,
  "A", "B"), (name, "A", "B")] -> [(name2, "A", "B"), (name, "A", "B")]
  inverse of [(name, src, dst)] -> [(name, dst,src)]
  empty element is []

  a group acts on a set of tuples (name, src_bucket) and transforms it so that all moves between buckets
  result in another set of tuples (name, dst_bucket)

  In addition to that I'd like to change how moves are performed. When going through the loop, the virtual
  list of moves would be created
  - an undo command (u, u1-9) can be done which would undo last or nth recent move
  - an apply command (a) would then perform the move
  - on Ctrl-C/Ctrl-D if any unapplied moves are still present, the application would ask whether to apply
  the moves


- undo should not pop from the list, but compose
- compose should always reduce
- undo should compose(invert(l[idx:idx+1]))
