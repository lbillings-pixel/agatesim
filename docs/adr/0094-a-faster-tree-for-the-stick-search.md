# 94. A faster k-d tree for the sticks' nearest-sample search

- Status: accepted (owner, 2026-12-06, from Nodule: "option B" of Nodule's ADR 0024
  s.9.1, approving agatesim speed changes that keep every seed's stone unchanged; the
  method below is Claude's choice within that; the browser fix below approved by the
  owner the same evening: "You can edit agatesim"). Built 2026-12-06 on branch
  `far-stick-queries`, not yet pushed (pushing and moving Nodule's pin wait for the owner).
- Date: 2026-12-06
- Builds on: [ADR 0053](0053-stick-agate-in-3d-colour-in-every-view-wider-randomize.md) (sticks in 3D),
  [ADR 0093](0093-inside-or-outside-without-the-search.md) (the previous speed change)
- Spec: Nodule's ADR 0024 s.9.1 (stones drawn in the browser, on one thread)

## Context

A stick stage's solid (`Sticks3`) answers its distance from the sticks whose axis
samples are among a point's 12 nearest (`query_k`, scipy's k-d tree). Each later growth
stage asks it for every point it evaluates, including points deep in the cavity, many
millimetres from any stick. scipy's default tree (median splits, node boxes shrunk to
their points) is slow there: on Nodule's sheet 180 stone 10, one thread, these searches
took 389 of the build's 499 s, for 7.8 million points; points 15 mm from the sticks took
about 270 microseconds each, points beside them about 4.

## Decision

- `NearestIndex(samples, far_queries=True)` builds scipy's tree with
  `compact_nodes=False, balanced_tree=False` (node boxes not shrunk; splits at the box's
  middle). The query is the same exact search, so it returns the same nearest samples
  and distances; only the order among samples at exactly equal distances may change.
- Only `Sticks3._index` uses it. Its samples lie along sticks placed from hashed draws,
  so exactly equal distances do not arise in practice. **Not used elsewhere:** tried on
  every tree at once, it changed the pixels of 6 of 23 Nodule stones (5 with moss, a
  thunder egg), whose samples sit on lattices, where equal distances are common and the
  order among them decides the answer.

- **A browser fix in the same place.** `Sticks3._index` gave `np.repeat` its counts as
  int64; in the browser's WebAssembly numpy (32-bit `intp`) repeat refuses them, so no
  stone with sticks could be made there (found measuring this change). The counts are
  now `np.intp`: the same values, and natively (64-bit) the same type.

## Checks

- Test (`test_far_query_tree_finds_the_same_nearest_samples`): 3000 stick-like rods of
  14 samples; 10,000 points beside them and deep inside; the same 12 nearest indices and
  distances as the default tree. Negative control: scipy's approximate search (eps = 1)
  gives different neighbours, so the comparison can fail.
- Real samples (Nodule sheet 180 stone 10, 81,185 samples on 6028 sticks; 1.5 million
  early and 1 million late query points): identical indices and distances; one thread,
  early points 3.0 -> 3.0 microseconds each, late points (median 2.5 mm away) 13.2 -> 5.8,
  15 mm away 269 -> 53.
- Nodule, 29 stones (all 8 of its check sheets' stones with sticks, and 21 others, which
  build no stick tree): the same recipe JSON and preview pixels as before, with the tree
  change patched in; the 8 with sticks again with this branch's code. Nodule's full GPU
  render of sheet 180 stone 1 (sticks): the same look, backlit and preview images.
- Time, natively on one thread, Nodule sheet 180 stone 10: build 499 -> 191 s (the
  stick searches 389 -> 96 s). In the browser (Pyodide, one stone,
  fresh profile, the int64 fix in both): 869 -> 341 s, recipe and pixels as natively.

## Consequences

- The remaining cost on that stone (native, one thread): the stick searches (96 s), the moss's nearest-ball
  searches (42 s, lattice samples, so left alone) and the moss's aggregation loop (28 s).
