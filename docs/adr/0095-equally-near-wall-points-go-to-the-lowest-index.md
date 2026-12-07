# 95. Equally near wall points go to the lowest index

- Status: accepted (owner, 2026-12-06, from Nodule: a one-time approval to build this
  rule in `_node_distance`'s wall search, after Nodule's stand-in test, Nodule ADR 0024
  s.9.1). Built 2026-12-06 on branch `node-distance-tie-rule`; merged, pushed and
  Nodule's pin moved with the owner's approval the same evening ("Yes to all").
- Date: 2026-12-06
- Builds on: [ADR 0093](0093-inside-or-outside-without-the-search.md),
  [ADR 0094](0094-a-faster-tree-for-the-stick-search.md) (the same nearest-sample index)
- Spec: Nodule's ADR 0024 s.9.1 (stones drawn in the browser must match the desktop)

## Context

A stored cavity (`sampled.py`) gets each grid node's distance to its wall once
(`_node_distance`): a k-d tree finds the nearest wall crossing, and nodes near the wall
then refine that distance by a closest-point step that starts from that crossing. Wall
crossings sit on the grid, so several are often exactly equally near a node. The tree
returns one of them according to its own layout, which differs between platforms:
natively and in the browser (Pyodide) the distances agree but the chosen crossing can
differ, the refinement starts elsewhere, and the stone changes. Nodule's sheet 103
stone 4 (a winding thunder egg) differed by 17 pixels between the two, traced to this
search (*verified* by stage hashes, Nodule ADR 0024 s.9.1).

## Decision

- `NearestIndex.query_lowest(points)`: the same exact nearest distance, and among
  samples at exactly that distance the lowest index. It asks the tree for the 8 nearest
  and doubles k for any point whose k-th nearest is still at the nearest distance, so
  every tie is seen; the choice no longer depends on the tree's layout.
- `_node_distance` uses it in place of `query`. Nothing else changes: other searches
  keep `query` (their samples are not on a lattice, or a tie there was not found to move
  a stone).
- Distances are unchanged; only which of several equally near crossings starts the
  refinement can change, so stones that meet such ties move slightly natively, once.

## Checks

- Test `test_tied_nearest_samples_go_to_the_lowest_index`: a shuffled lattice with a
  hole (30 samples tied nearest the origin, so k widens past 8 and 16), 3001 points on
  and between lattice points; for both tree layouts the distances and the lowest index
  equal a brute-force search's. Negative controls: the highest index among ties, and the
  tree's own plain choice, both fail the comparison. agatesim's sampled, volume,
  fracture and level-bound tests (86), ruff and pyright pass.
- Nodule, 24 stones (type sheet 101 and agate sheet 103, all 12 of each), natively on
  one thread with this branch: the same recipes; 13 use this search, and of those only
  sheet 103 stone 4 moved, by 80 pixels (0.03 %) against today's pinned build, as
  Nodule's stand-in test predicted. (Against Nodule's older sweep file the stone also
  shows a changed stored cavity; that came from Nodule's own tie fix, not this one.)
- In the browser with this branch: all 13 stones that use the search have the same
  recipe and pixels as natively (0 pixels differ), sheet 103 stone 4 included, which
  differed by 17 pixels before. Nodule's tie, thunder-egg, 3D thunder-egg and lump tests
  (44) pass with this branch.
- Cost, natively on one thread: the search's stage took 0.2-0.45 s longer on each of
  the 13 stones (e.g. 5.98 -> 6.30 s, 6.57 -> 7.01 s, 3.79 -> 3.99 s), about 5-7 %;
  peak traced memory of `_node_distance` 60 -> 60 MB on sheet 103 stone 4 and
  58 -> 72 MB on type sheet 101 stone 1. Browser heap after the 12-stone page 701 MB,
  within the 832 MB of Nodule's earlier 24-stone page.

## Consequences

- Stones whose stored cavities meet tied wall crossings may move slightly from what
  earlier versions drew (one in 13 here, by 0.03 %); recipes are unchanged.
- The browser and the desktop draw those stones alike.
- Any other search whose samples sit on a lattice and whose chosen sample matters
  should use `query_lowest` too, if a platform difference turns up there.
