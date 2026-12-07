# 97. Bounded nearest searches where far answers cannot matter

- Status: accepted (owner, 2026-12-07, from Nodule: "edit agatesim, push a branch and
  PR; if CI is green and the sweep matches to the pixel, merge, push, and move Nodule's
  pin", given for tonight's search speed-up). Built 2026-12-07 on branch `search-caps`.
- Date: 2026-12-07
- Builds on: [ADR 0094](0094-a-faster-tree-for-the-stick-search.md),
  [ADR 0095](0095-equally-near-wall-points-go-to-the-lowest-index.md) (the same
  nearest-sample index), [ADR 0096](0096-the-dendrite-loop-in-webassembly-for-the-browser.md)
- Spec: Nodule's ADR 0024 s.9 (stones drawn in the browser; speed work must keep each
  seed's stone unchanged)

## Context

After the WebAssembly loop (ADR 0096), Nodule's slowest browser stones are led by
nearest-sample searches. On Nodule's agate sheet 180 stone 4 (moss) the browser spent
186 of 217 s in `NearestIndex.query`; natively, with one thread, every such search was
the moss aggregate's ball index (`Aggregate3._index`): the growth solid's distance
(`GrowthSolid.distance`, 5.6 million points in 42 calls), the traced read
(`traced_at`) and the halos (`nearest_plume`). Most query points lie far from every
ball, and a k-d tree is slowest for such points, though the answer for them is not
used: the solid's distance takes the minimum with a nearer wall, a point outside the
balls reads as outside, and a halo fades to nothing beyond its width.

## Decision

- `NearestIndex.query` and `query_k` take an optional bound `upper`: samples no nearer
  than it are not reported (distance inf, index n). The tree prunes everything beyond
  the bound, so far points cost little; for the others the answer is the full search's.
- `Aggregate3` searches no farther than it must:
  - `order_at` and `traced_at`: only within the ball radius (beyond it a point is
    outside, whatever the nearest ball);
  - `nearest_plume(points, within)`: within the halo width plus the radius, called so by
    the halos (beyond it a halo's weight is zero);
  - `distance_below(points, limit)`: exact wherever the distance is below each point's
    `limit`, inf elsewhere. `GrowthSolid.distance` asks it for a coated aggregate with the
    limit `(d + offset) x rate`, where `d` is the solid's distance so far: a larger
    aggregate distance cannot lower `d`.
- `GrowthSolid.distance`'s balls of many sizes (crystal and spherulite sites) search only
  within `d` plus the largest radius; a ball not found then cannot lower `d`.
- `Sticks3` (crystal blades, ADR 0094) does the same: `order_at` and `owner_at` within the
  radius, and `distance_below` for the growth solid. A stick's axis lies within half a
  sample step of its axis samples, so samples are sought within the reach plus that half
  step; a stick none of whose samples is found then lies beyond the reach. The Inclusion
  protocol gains `distance_below`; chemical-garden tubes answer it with their full
  distance.
- Per-point bounds are served by `bound_groups`: points are grouped by the first bound
  `start x 4^k` past their reach (with a relative margin of 1e-9 for rounding), points
  of infinite reach searched without a bound, and points whose reach is NaN or not
  positive not searched (their result cannot change).
- Everything else is unchanged; the bound constants are `imposed` (exactness does not
  depend on their values, only speed).

## Evidence

- Tests (`tests/test_volume_dendrites.py`): the bounded reads equal the full search's
  value for value wherever they can matter (orders, plumes, positions along a branch,
  halo distances, `distance_below` with finite, infinite and NaN limits), and the growth
  solid's distance (wall, 300 balls of many sizes, a coated aggregate) equals the sum by
  full searches. Negative controls: a bound below every point's distance reports no
  sample; the solid without its balls gives a different distance; a zero first bound is
  refused.
- Same stones (*verified*, natively with one search thread, as in the browser; Nodule's
  harness `runs/browser-stones`): Nodule's 24-stone sweep (type sheet 101, agate sheet 103)
  gave the same recipes and every pixel as before (`native-sweep-0095.json`), and so did
  the three slow stones below. Negative control: with every bound cut to a third, agate
  sheet 180 stone 4 differed in 1,988 pixels, so the comparison can fail.
- Time (*measured*, native, one search thread, 2026-12-07; other work ran alongside, so a
  few seconds are noise): Nodule's agate sheet 180 stone 4 155 -> 38 s (its searches
  133 -> 16 s); sheet 104 stone 4 38.5 -> 27.6 s (crystal-blade searches 29 -> 18 s); sheet
  1 stone 10 101 -> 96 s (led by the moss loop and site searches, which need every
  nearest site and are unchanged). The 24-stone sweep 287 -> 303 s, within the noise of
  the work alongside (no stone there is led by these searches).
- In the browser (*verified*, Pyodide 314.0.8, scipy 1.18.0, headless Chrome on the
  owner's PC; this branch bundled by Nodule's `make_zip.py`): the three slow stones gave
  the native recipes and every pixel. Sheet 180 stone 4 217 -> 47 s (searches 186 ->
  26 s); sheet 104 stone 4 51 -> 37 s; sheet 1 stone 10 120 -> 111 s.

## Consequences

- The same stones, faster where searches lead (moss, plumes, crystal balls). Only
  values that cannot matter are skipped, so stones are unchanged; ties among exactly
  equally near samples are left to the tree as before.
- Callers that need the nearest sample of a far point keep calling without a bound.
