# 99. The far-query tree for outline distances

- Status: proposed (owner, 2026-12-08, from Nodule: "Let's pursue the moss agate fix",
  after Nodule's overnight report named the outline searches of its slow moss stone;
  agatesim speed edits that keep every seed's stone unchanged were approved on
  2026-12-06, ADR 0094). Built 2026-12-08 on branch `outline-far-queries`; not merged.
- Date: 2026-12-08
- Builds on: [ADR 0093](0093-inside-or-outside-without-the-search.md) (the outline's
  raster), [ADR 0094](0094-a-faster-tree-for-the-stick-search.md) (the far-query tree)
- Spec: Nodule's ADR 0024 s.9.1 (stones drawn in the browser, on one thread)

## Context

A drawn outline (`_Outline`, used by `Prism` and `Revolution`) answers its signed
distance from the nearest of its boundary samples (about 4,000 per extent; 9,024 on
Nodule's sheet 103 stone 1), found with scipy's default k-d tree. Moss growth asks it
for millions of points inside the cavity, a few millimetres from the wall. On Nodule's
sheet 103 stone 1, natively on one thread (the browser's setting), these searches took
about 39 of the stone's 59-63 s: 4.8 million points, about 8 microseconds each. Most
calls ask about one point; 63 calls from the moss's open-cell pass
(`grow_aggregate`) asked about 3.5 million, at a median 2.3 mm from the wall.

ADR 0094 left every tree but the sticks' on the default layout, because trying the
far-query tree on all of them at once changed 6 of 23 Nodule stones. In those trees the
*choice* of sample matters, and samples on a lattice tie often.

## Decision

- `_Outline` builds its tree with `NearestIndex(samples, far_queries=True)` (ADR 0094:
  node boxes not shrunk, splits at the box's middle).
- `_Outline.signed` uses only the distance to the nearest sample, never which sample
  it is. The query is the same exact search, so the distance is the same number even
  where several samples are equally near; only which of them is reported could change,
  and nothing reads it.
- No other tree changes.

## Checks

- Test (`test_outline_distance_is_the_default_trees_even_at_ties`): the spiked outline
  of ADR 0093 with 50,000 points across its box, and a square queried on a 0.25 mm
  lattice, where the centre is equally near several samples: `|signed|` equals the
  default tree's distance exactly. Negative control: scipy's approximate search
  (eps = 1) gives different distances, so the comparison can fail.
- Nodule, 45 stones (sheet 103 and sheet 102 whole, 4 each of sheets 1, 68 and 180, 6
  other stones, 3 fragment stones; moss stones, thunder eggs, sticks, hollows): the
  same recipe, pictures, masks and summary with the change patched in as without.
- Time, Nodule sheet 103 stone 1, natively, one thread: 59.1 -> 30.0 s (same output;
  measured with other work running, see below for the timing alone).

## Consequences

- No seed's stone changes, so Nodule's phone library and cabinet need no redraw.
- What remains on Nodule's slowest moss stones (natively, one thread): the moss loop
  (which the browser runs in WebAssembly, ADR 0096, so native timing overstates it
  there) and the moss's nearest-ball searches, `Aggregate3._index` (about 15-17 s on
  sheet 1 stone 2 and sheet 68 stone 3). Those also use only distances on their
  hottest path (`distance_below`), but the same tree also serves `order_at` and
  `traced_at`, which read the index; that change is left to the owner (taken up in
  ADR 0100: a second tree for the distance-only calls).
