# 93. Inside or outside an outline solid without the nearest-sample search

- Status: accepted (owner, 2026-12-06, from Nodule: "option B" of Nodule's ADR 0024
  s.9.1, approving agatesim speed changes that keep every seed's stone unchanged; the
  method below is Claude's choice within that). Built 2026-12-06 on branch
  `search-free-contains`, not yet pushed (pushing and moving Nodule's pin wait for the owner).
- Date: 2026-12-06
- Builds on: [ADR 0076](0076-changes-for-nodule-n2.md) (outline solids and their distances)
- Spec: Nodule's ADR 0024 s.9 and s.9.1 (stones drawn in the browser; the slow case)

## Context

`Prism` and `Revolution` answer `contains` as `level > 0`, and `level` is the outline's
signed distance (`_Outline.signed`): a nearest-sample search over the densified outline
(about 4000 samples per longest side) for the size, and the outline's 2048-pixel raster
for the sign, with the exact even-odd polygon test wherever the nearest sample is within
2.5 pixel steps. The search is the cost. In Nodule, a stone on a solid of revolution asks
`contains` for millions of points (lattices, growth sites), and in the browser, where
the search runs on one thread, those searches took about half of the slowest stone's
206 s (Nodule's ADR 0024 s.9.1).

## Decision

- `_Outline.inside(points)`: the sign alone, without the search. The raster answers,
  except in a band of pixels near the outline, where the exact polygon test does (in
  parts of 4096 points, bounding its memory). The band is the pixels holding a boundary
  sample, dilated by 6 four-connected steps (built once per outline, when first needed).
- `Revolution.contains` is `inside` of the point's meridian; `Prism.contains` is `inside`
  of (x, y) and |z| below the half height. `level`, `signed` and `wall_distance` are
  unchanged. `Rotated` passes through as before.
- **Why the answers are the same.** `signed` uses the exact test wherever its nearest
  sample is closer than 2.5 pixel steps. Such a point's pixel is at most 3 pixels from
  the sample's pixel in x and in y (2.5 plus half a pixel of rounding at each end) and
  at most 5 in the two together, so it lies in the band, and both use the exact test.
  Outside the band both use the raster. In the band but beyond 2.5 steps, `signed` uses
  the raster and `inside` the exact test; they agree wherever the raster is right that
  far from the outline, which `signed` already assumes. Measured on the preset outlines
  (below), the raster alone was never wrong beyond 2.0 pixel steps from the nearest
  sample, a margin of 0.5 pixel steps; where the raster is wrong farther out, `inside`
  gives the exact answer and `signed` does not. A point lying exactly on a boundary
  sample may also differ: there `signed` gives 0, so `level > 0` is False, while the
  polygon test may say inside (not met in any check below).

## Checks

- Test (`test_outline_inside_answers_as_the_signed_distance_does`): a five-lobed concave
  outline with a spike 0.28 pixels wide; 100,000 points within 8 pixels of the outline,
  20,000 along the spike and 30,000 across the box: `inside` equals `signed > 0` at all
  of them. Negative control: the raster alone (no band) disagrees at more than 100
  points near the edge and more than 100 along the spike (20,140 of 450,000 in a larger
  trial). A one-step band also failed that trial (13 points, 1.3-2 pixels outside the
  outline, where the raster's fill reaches), so the band's width matters.
- Test (`test_outline_solids_contain_as_their_level_says`): `Prism`, `Revolution` and a
  rotated `Revolution` on that outline; `contains` equals `level > 0` at 40,000 points each.
- Preset outlines (scratch probe): `vesicle-almond` (Nodule's prolates) at 45 and 70 mm,
  `seam-slab` and `seam-wavy` at 50 mm; 1-2 million points each within 10 pixels of the
  outline: `inside` equals `signed > 0` at every point. The raster alone was wrong at 3-4 %
  of those points, at most 1.44 (almond), 1.86 (slab) and 2.00 (wavy) pixel steps from
  the nearest sample.
- Nodule, 23 stones: all 17 prolate stones of its check sheets (6 agates, 3 of them with
  moss; 11 of the stone-type sheets), and as controls whose solids this does not touch,
  2 pebbles (rotated ellipsoids), an irregular, 2 vesicles and a thunder egg: the same
  recipe JSON and the same preview pixels as before the change. In the browser (Pyodide)
  the two slowest gave the same recipes and pixels as natively.
- Nodule's full GPU render of sheet 180 stone 6 (a prolate): the same look, backlit and
  preview images, pixel for pixel.
- Time, natively on one thread: Nodule sheet 103 stone 1 recipe 7.6 -> 3.2 s, build
  118 -> 70 s; sheet 2 stone 7 recipe 6.9 -> 2.9 s, build 138 -> 84 s. Peak memory
  natively 512 -> 516 MB (sheet 2 stone 7). In the browser, both stones run the same way before and after
  (fresh profile each): sheet 103 stone 1 195 -> 116 s, sheet 2 stone 7 244 -> 156 s; heap
  606 -> 584 MB.

## Consequences

- Searches remain for wall distances (growth, linings), which need the size, not just the
  sign; Nodule's ADR 0024 s.9.1 lists the other levers.
- Note for later edits: `_scipy.dilate(mask, 0)` dilates until nothing changes (scipy's
  meaning of 0 iterations), i.e. fills the raster; the band needs at least 5 steps.
