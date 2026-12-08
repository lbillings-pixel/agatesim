# 100. The far-query tree for the moss's distance searches

- Status: proposed (owner, 2026-12-08, from Nodule: the second moss search approved
  "to measure and pursue", on the same terms as ADR 0099: agatesim speed edits that keep
  every seed's stone unchanged, approved 2026-12-06, ADR 0094). Built 2026-12-08 on
  branch `outline-far-queries`; not merged.
- Date: 2026-12-08
- Builds on: [ADR 0094](0094-a-faster-tree-for-the-stick-search.md) (the far-query
  tree), [ADR 0097](0097-bounded-nearest-searches.md) (bounded searches),
  [ADR 0099](0099-the-far-query-tree-for-outline-distances.md) (the same change for
  outlines)
- Spec: Nodule's ADR 0024 s.9.1 (stones drawn in the browser, on one thread)

## Context

A moss aggregate (`Aggregate3`) is drawn as balls on its cells' jittered centres and
answers every question about them from one k-d tree, `_index`, on scipy's default layout.
After ADR 0099, these searches were the largest cost left on Nodule's slowest moss stones
that is not the moss loop itself (about 15-17 s of sheet 1 stone 2 and sheet 68 stone 3,
natively, one thread). Their hottest path, `distance_below`, reads only the distance to
the nearest ball, as does `distance`.

ADR 0094 left this tree alone on purpose. Trying the far-query layout on every tree at
once changed 6 of 23 Nodule stones, 5 of them moss stones. The ball centres sit near a
lattice, so two balls can be exactly equally near a point. When that happens, which ball
the tree names depends on its layout. `order_at`, `traced_at` and `nearest_plume` read
that ball (its attachment order, plume and place along the branch), so on another layout
they could answer differently, and the stone would change.

## Decision

- `Aggregate3` keeps `_index` (default layout) for `order_at`, `traced_at` and
  `nearest_plume`, which read the ball.
- A second tree, `_far_index`, built on first use with
  `NearestIndex(centres, far_queries=True)`, serves `distance` and `distance_below`.
  They read only the distance. The search is exact in both layouts, so the nearest
  distance is the same number even where several balls are equally near; only which ball
  is named could differ, and these two calls never read it.
- No other tree changes.

## Checks

- Test (`test_the_moss_distance_tree_gives_the_default_distances_even_at_ties`): on the
  box aggregate, `distance` and `distance_below` equal the default tree's distances
  exactly at 20,000 points. Samples on a 0.5 mm lattice queried on a 0.25 mm lattice
  (over 1,000 exact ties) give the default tree's distances exactly, with and without a
  bound. Negative control: scipy's approximate search (eps = 1) gives different
  distances, so the comparison can fail.
- Nodule, the same 45 stones as ADR 0099 (sheets 103 and 102 whole, 4 each of sheets 1,
  68 and 180, 6 thunder-egg and 3 fragment stones), made with the pinned agatesim and with
  this branch (ADR 0099 and this change together, the branch's own code, not a patch):
  45 of 45 the same recipe, pictures, masks and summary.
- Time, natively, one thread, each run alone (2026-12-08; pinned once,
  the branch columns twice, within 1 s):

  | Nodule stone | pinned | ADR 0099 only | with this change |
  |---|---|---|---|
  | sheet 103 stone 1 | 57.2 s | 30.1-30.4 s | 26.1-26.2 s |
  | sheet 1 stone 2 | 61.5 s | 61.0-61.2 s | 46.5-46.6 s |
  | sheet 68 stone 3 | 59.7 s | 59.9-60.8 s | 40.1 s |

  This change saves 4, 15 and 20 s on them. All three give the same output in every
  column.
- Memory: peak working set 0.47, 0.52-0.53 and 0.45 GB, at most 0.01 GB above ADR 0099
  alone.

## Consequences

- No seed's stone changes, so Nodule's phone library and cabinet need no redraw.
- Each moss aggregate builds two trees where it built one: at most 0.01 GB more on the
  stones timed, and the build time is inside the savings above.
- The rest of these stones' time was not profiled again here. The moss loop, a large
  part before, runs in WebAssembly in the browser (ADR 0096).
