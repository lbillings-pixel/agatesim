"""Branched inclusions in 3D (ADR 0025): moss and plume from 3D aggregation."""

from __future__ import annotations

import functools
import math

import numpy as np
import pytest

from agatesim import _dla, _rd
from agatesim._scipy import NearestIndex
from agatesim.criteria import evaluate
from agatesim.fields import Fields, Phase
from agatesim.grid import FloatArray
from agatesim.models.growth import InclusionGrowth, ProceduralGrowth
from agatesim.volume.config import SliceConfig, load_volume_preset
from agatesim.volume.dendrites import Aggregate3, Lattice3, basin_depth, grow, local_reach
from agatesim.volume.growth import PlumeLook, plume_direction
from agatesim.volume.simulate import VolumeSimulation, prepare_volume


def _box(upward: float = 0.0, seed: int = 0) -> tuple[Lattice3, np.ndarray]:
    lattice, agg = _box_aggregate(upward, seed)
    return lattice, agg.centres()


def _box_aggregate(upward: float = 0.0, seed: int = 0) -> tuple[Lattice3, Aggregate3]:
    lattice = Lattice3.around(np.zeros(3), np.full(3, 8.0), 0.25)
    nx, ny, _nz = lattice.shape
    free = np.ones(lattice.size, dtype=bool)
    # Seeds on the floor (k = 1), spread over it.
    i, j = np.meshgrid(np.arange(2, nx - 2, 6), np.arange(2, ny - 2, 6))
    seeds = (i + nx * (j + ny * 1)).ravel().astype(np.int64)
    agg = grow(
        lattice,
        free,
        seeds,
        density=0.01,
        amount=0.02,
        sticking=0.5,
        upward=upward,
        gravity=np.array([0.0, 0.0, -1.0]),
        rng=np.random.default_rng(seed),
    )
    return lattice, agg


def test_aggregation_is_deterministic() -> None:
    _, a = _box(0.0)
    _, b = _box(0.0)
    assert np.array_equal(a, b)


def test_upward_bias_turns_branches_vertical() -> None:
    """Particles stick more readily to the tops of branches, so plume branches
    run with gravity; without the bias they point every way (about 0.5)."""
    values: list[float | None] = []
    for upward in (0.0, 0.9):
        config = load_volume_preset("plume-3d")
        model = config.model.model_copy(update={"dendrite_upward": upward})
        result = prepare_volume(config.model_copy(update={"model": model})).cut(
            SliceConfig(resolution=384)
        )
        ev = {r.id: r for r in evaluate("plume", result.result).results}
        values.append(ev["anisotropic-growth"].value)
    assert values[0] is not None
    assert values[1] is not None
    assert values[0] < 0.6 < 0.8 < values[1]


@pytest.mark.parametrize("name", ["moss-3d", "moss-dense-3d", "plume-3d"])
def test_inclusion_presets_pass_on_their_configured_cut(name: str) -> None:
    config = load_volume_preset(name)
    config = config.with_slice(config.slice.model_copy(update={"resolution": 512}))
    assert config.archetype is not None
    ev = evaluate(config.archetype, prepare_volume(config).cut().result)
    assert ev.passed, ev.to_json()


def test_cuts_and_volume_agree_on_inclusions() -> None:
    """A cut is the model at its pixels, inclusions included."""
    sim = prepare_volume(load_volume_preset("moss-3d"))
    cut = sim.cut(SliceConfig(resolution=128))
    xx, yy = cut.result.grid.coords()
    direct = sim.evaluate(cut.plane.points(xx, yy), cut.result.domain.mask.ravel())
    assert np.array_equal(direct.phase, cut.result.fields.phase.ravel())


def test_gpu_and_cpu_grow_the_same_aggregate(monkeypatch: pytest.MonkeyPatch) -> None:
    """ADR 0057: every random number is a hash of the particle and the sweep,
    so the GPU path gives exactly the CPU path's aggregate."""
    if _rd.array_module(prefer_gpu=True) is np:
        pytest.skip("no usable GPU")
    monkeypatch.setattr(_dla, "GPU_MIN_PARTICLES", 0)  # take the GPU path at this size
    monkeypatch.setenv("AGATESIM_GPU", "0")
    _, cpu = _box(0.5, seed=4)
    monkeypatch.setenv("AGATESIM_GPU", "1")
    _, gpu = _box(0.5, seed=4)
    assert np.array_equal(cpu, gpu)


def test_the_hashed_draws_are_even() -> None:
    """The six directions and the uniform draws are evenly spread."""
    g = _dla.spread(np, np.arange(60_000, dtype=np.uint64))
    k = _dla.direction(np, _dla.draw(np, g, _dla.salt(7, 3, _dla.STEP)))
    counts = np.bincount(k, minlength=6)
    assert counts.min() > 9_500
    assert counts.max() < 10_500
    u = _dla.uniform(np, _dla.draw(np, g, _dla.salt(7, 3, _dla.STICK)))
    assert u.min() >= 0.0
    assert u.max() < 1.0
    assert abs(float(u.mean()) - 0.5) < 0.01


def test_the_default_budget_keeps_its_sweeps_and_bigger_lattices_get_more() -> None:
    assert _dla.max_sweeps(4_000_000) == _dla.max_sweeps(1_000) == 40_000
    assert _dla.max_sweeps(32_000_000) == 160_000  # twice the cells across, four times the sweeps


def test_the_cell_budget_sets_the_branch_width() -> None:
    """A budget big enough for the cavity keeps the intended width; the default
    coarsens it (ADR 0056)."""
    lo, hi = np.zeros(3), np.full(3, 40.0)
    assert Lattice3.around(lo, hi, 0.12, 40_000_000).h == pytest.approx(0.12)
    assert Lattice3.around(lo, hi, 0.12).h > 0.2


def _cases() -> list[dict[str, object]]:
    """Engine inputs on a small lattice with scattered walls, so particles get
    buried, stick from every side and are topped up."""
    rng = np.random.default_rng(11)
    nx = ny = nz = 40
    flat = rng.random(nx * ny * nz) > 0.15
    shape = flat.reshape(nz, ny, nx)
    for axis in range(3):  # the border is never free
        shape = np.moveaxis(shape, axis, 0)
        shape[[0, -1]] = False
        shape = np.moveaxis(shape, 0, axis)
    flat = shape.ravel()
    seeds = np.flatnonzero(flat)[::997].astype(np.int64)
    off = [1, -1, nx, -nx, nx * ny, -nx * ny]
    free = int(flat.sum()) - len(seeds)
    base: dict[str, object] = {
        "flat": flat, "seeds": seeds, "off": off, "n": free // 50, "budget": free // 10,
        "sticking": 0.5, "side": 0.5, "down": -nx * ny, "key": 12345, "sweeps_allowed": 40_000,
    }  # fmt: skip
    return [
        base,
        {**base, "side": 0.05},  # upward bias
        {**base, "sticking": 1.0, "side": 1.0, "n": free // 5, "budget": free // 2},
        {**base, "sweeps_allowed": 300},  # stops at the sweep limit
        {**base, "n": 40, "budget": 400},  # fewer particles than parallel chunks
        {**base, "n": free // 10, "budget": free // 50},  # the budget below the concentration
    ]


@pytest.mark.parametrize("case", range(6))
def test_the_compiled_loop_grows_the_numpy_loops_aggregate(case: int) -> None:
    """ADR 0061: the compiled CPU loop gives the reference loop's aggregate,
    sweep by sweep."""
    from agatesim import _dla_numba

    kwargs = _cases()[case]
    args = tuple(kwargs[k] for k in ("flat", "seeds", "off", "n", "budget", "sticking", "side",
                                     "down", "key", "sweeps_allowed"))  # fmt: skip
    reference = _dla._aggregate_cpu(*args)  # type: ignore[arg-type]
    compiled = _dla_numba.aggregate_cpu(*args)  # type: ignore[arg-type]
    assert len(reference) > 2
    assert len(compiled) == len(reference)
    for a, b in zip(compiled, reference, strict=True):
        assert np.array_equal(a, b)


def test_nothing_attaches_without_room(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no particles that can stick, only the seeds come back, on either loop."""
    from agatesim import _dla_numba

    kwargs = {**_cases()[0], "sticking": 0.0, "side": 0.0, "sweeps_allowed": 50}
    args = tuple(kwargs[k] for k in ("flat", "seeds", "off", "n", "budget", "sticking", "side",
                                     "down", "key", "sweeps_allowed"))  # fmt: skip
    for result in (_dla._aggregate_cpu(*args), _dla_numba.aggregate_cpu(*args)):  # type: ignore[arg-type]
        assert len(result) == 1
        assert np.array_equal(result[0], kwargs["seeds"])  # type: ignore[arg-type]


def test_numba_can_be_declined(monkeypatch: pytest.MonkeyPatch) -> None:
    """AGATESIM_NUMBA=0 runs the reference loop, with the same result."""
    _, fast = _box(0.5, seed=2)
    monkeypatch.setenv("AGATESIM_NUMBA", "0")
    assert _dla.compiled_engine() is None
    _, reference = _box(0.5, seed=2)
    assert np.array_equal(fast, reference)


# ADR 0096: the WebAssembly loop, for Python in the browser (run natively through wasmtime).

_ARGS = ("flat", "seeds", "off", "n", "budget", "sticking", "side", "down", "key", "sweeps_allowed")


def _wasm_cases() -> list[dict[str, object]]:
    """The compiled loop's cases, a key whose low 32 bits are above 2**31 (signed
    arguments), a crowd that sticks by the hundred in one sweep and runs out, and
    gravity reversed."""
    cases = _cases()
    base = cases[0]
    free = int(np.count_nonzero(base["flat"])) - len(base["seeds"])  # type: ignore[arg-type]
    return [
        *cases,
        {**base, "key": 0x700DFACE_DEADBEEF, "side": 0.2},
        {**base, "sticking": 1.0, "side": 1.0, "n": free // 2, "budget": free // 2},
        {**base, "down": 40 * 40, "side": 0.05},  # gravity the other way: the cell below is +
    ]


@pytest.mark.parametrize("case", range(9))
def test_the_webassembly_loop_grows_the_numpy_loops_aggregate(case: int) -> None:
    """The WebAssembly loop gives the reference loop's aggregate, sweep by sweep:
    the same groups, in order, as 64-bit cell numbers."""
    from agatesim import _dla_wasm

    kwargs = _wasm_cases()[case]
    args = tuple(kwargs[k] for k in _ARGS)
    reference = _dla._aggregate_cpu(*args)  # type: ignore[arg-type]
    wasm = _dla_wasm.aggregate_cpu(*args)  # type: ignore[arg-type]
    assert len(reference) > 2
    assert len(wasm) == len(reference)
    for a, b in zip(wasm, reference, strict=True):
        assert a.dtype == np.int64
        assert np.array_equal(a, b)
    if case == 7:  # the crowd: groups past the sort's short-run limit, and no particle left
        assert max(len(c) for c in wasm[1:]) >= 32
        end = _dla_wasm.loop_state()
        assert end["live"] == 0
        assert end["sweeps"] < kwargs["sweeps_allowed"]  # type: ignore[operator]


def test_a_different_key_grows_a_different_aggregate() -> None:
    """Negative control for the comparison above: the WebAssembly loop with another
    key does not match the reference."""
    from agatesim import _dla_wasm

    kwargs = _wasm_cases()[0]
    reference = _dla._aggregate_cpu(*(kwargs[k] for k in _ARGS))  # type: ignore[arg-type]
    other = _dla_wasm.aggregate_cpu(*({**kwargs, "key": 12346}[k] for k in _ARGS))  # type: ignore[arg-type]
    same = len(other) == len(reference) and all(
        np.array_equal(a, b) for a, b in zip(other, reference, strict=True)
    )
    assert not same


def test_the_webassembly_loop_returns_the_seeds_alone_without_room() -> None:
    from agatesim import _dla_wasm

    kwargs = {**_cases()[0], "sticking": 0.0, "side": 0.0, "sweeps_allowed": 50}
    result = _dla_wasm.aggregate_cpu(*(kwargs[k] for k in _ARGS))  # type: ignore[arg-type]
    assert len(result) == 1
    assert np.array_equal(result[0], kwargs["seeds"])  # type: ignore[arg-type]
    kwargs = {**_cases()[0], "budget": 0}  # no particle released at all
    result = _dla_wasm.aggregate_cpu(*(kwargs[k] for k in _ARGS))  # type: ignore[arg-type]
    assert len(result) == 1


def test_the_browser_takes_the_webassembly_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """In Pyodide (sys.platform 'emscripten') the WebAssembly loop is the compiled
    engine, whatever AGATESIM_NUMBA says, unless AGATESIM_WASM=0; it declines
    lattices without six neighbours."""
    from agatesim import _dla_wasm

    monkeypatch.setattr(_dla.sys, "platform", "emscripten")
    monkeypatch.setenv("AGATESIM_NUMBA", "0")
    assert _dla.compiled_engine() is _dla_wasm
    monkeypatch.setenv("AGATESIM_WASM", "0")
    assert _dla.compiled_engine() is None
    kwargs = _cases()[0]
    assert _dla_wasm.supports(kwargs["flat"], kwargs["off"], 10, 10, 10)  # type: ignore[arg-type]
    assert not _dla_wasm.supports(kwargs["flat"], [1, -1, 40, -40], 10, 10, 10)  # type: ignore[arg-type]


# ADR 0079: each plume traced, tilted plumes, colour per plume and halos.


def test_tracing_gives_each_cell_a_plume_and_a_branch_back_to_its_seed() -> None:
    lattice, agg = _box_aggregate(0.5, seed=3)
    assert agg.plume is not None
    assert agg.along is not None
    nx, ny, _ = lattice.shape
    n_seeds = int(np.count_nonzero(agg.order == 0))
    assert agg.plumes == n_seeds
    assert np.array_equal(agg.plume[:n_seeds], np.arange(n_seeds))
    assert np.all(agg.along[:n_seeds] == 0)
    assert np.all((agg.along >= 0) & (agg.along <= 1))
    # Each cell beyond the seeds touches a cell of its own plume one step nearer the
    # seed, so a plume is a connected branch, not cells claimed at a distance.
    where = {int(c): k for k, c in enumerate(agg.cells)}
    longest = np.zeros(agg.plumes)
    np.maximum.at(longest, agg.plume, agg.along)
    steps = np.rint(agg.along * 1e6).astype(np.int64)  # along is depth / plume's longest
    for k in range(n_seeds, len(agg.cells)):
        nbs = [where.get(int(agg.cells[k] + o)) for o in (1, -1, nx, -nx, nx * ny, -nx * ny)]
        assert any(
            j is not None and agg.plume[j] == agg.plume[k] and steps[j] < steps[k] for j in nbs
        )
    grown = np.bincount(agg.plume, minlength=agg.plumes) > 1
    assert np.all(longest[grown] == 1)


def test_tilt_snaps_to_the_nearest_lattice_axis() -> None:
    gravity = np.array([0.0, 0.0, -1.0])

    def direction(tilt: float, azimuth: float = 0.0) -> list[float]:
        how = InclusionGrowth(1.0, 0.1, 0.1, 0.5, 0.1, 90.0, tilt_deg=tilt, azimuth_deg=azimuth)
        return plume_direction(gravity, how).tolist()

    assert direction(30) == [0, 0, 1]
    assert direction(90) == [1, 0, 0]
    assert direction(90, 90) == [0, 1, 0]
    assert direction(90, 200) == [-1, 0, 0]
    assert direction(180) == [0, 0, -1]


def test_each_plume_draws_its_own_tints_and_halo() -> None:
    model = load_volume_preset("plume-3d").model
    assert isinstance(model, ProceduralGrowth)
    rng = np.random.default_rng(0)
    alike = PlumeLook.draw(model.model_copy(update={"dendrite_tint_change": 0.4}), 50, rng)
    assert np.allclose(alike.tip - alike.base, 0.4)
    assert np.allclose(alike.tint(np.array([3, 3]), np.array([0.0, 1.0])), [0.5, 0.9])
    assert alike.halo.all()  # the default share is every plume
    varied = PlumeLook.draw(
        model.model_copy(update={"dendrite_tint_spread": 0.2, "dendrite_halo_share": 0.5}), 50, rng
    )
    assert varied.base.std() > 0.05
    assert 10 < int(varied.halo.sum()) < 40
    none = PlumeLook.draw(model.model_copy(update={"dendrite_halo_share": 0.0}), 50, rng)
    assert not none.halo.any()


Grids = dict[str, tuple[Fields, np.ndarray, tuple[int, int, int]]]
STYLED = {
    "dendrite_tilt_deg": 90.0,
    "dendrite_tint_change": 0.5,
    "dendrite_tint_spread": 0.1,
    "dendrite_halo_mm": 1.0,
}


@functools.cache
def _plume_grid(
    update: tuple[tuple[str, float], ...],
) -> tuple[VolumeSimulation, Fields, np.ndarray, tuple[int, int, int]]:
    """plume-3d's plumes (coarse lattice) with these model changes, on a 3D grid of
    points 0.3 mm apart. Made once per change: several tests share each."""
    config = load_volume_preset("plume-3d")
    model = config.model.model_copy(update={"dendrite_cells_3d": 1.0, **dict(update)})
    sim = prepare_volume(config.model_copy(update={"model": model}))
    lo, hi = sim.solid.bounds()
    xx, yy, zz = np.meshgrid(*[np.arange(lo[i], hi[i], 0.3) for i in range(3)], indexing="ij")
    points = np.stack([xx.ravel(), yy.ravel(), zz.ravel()], axis=1)
    fields = sim.evaluate(points, sim.solid.contains(points))
    return sim, fields, points, (xx.shape[0], xx.shape[1], xx.shape[2])


def _plume(**update: float) -> tuple[VolumeSimulation, Fields, np.ndarray, tuple[int, int, int]]:
    """Changes equal to plume-3d's own values are dropped, so a negative control at
    the default shares the plain grid."""
    model = load_volume_preset("plume-3d").model
    return _plume_grid(tuple(sorted((k, v) for k, v in update.items() if getattr(model, k) != v)))


def _wall(sim: VolumeSimulation, points: np.ndarray) -> np.ndarray:
    inside = sim.solid.contains(points)
    wall = np.full(len(points), np.nan)
    wall[inside] = sim.solid.wall_distance(points[inside])
    return wall


@pytest.fixture(scope="module")
def plume_grids() -> Grids:
    """Plain (rising, one tint, no halo) and styled (sideways, varied tints, halos)."""
    return {name: _plume(**update)[1:] for name, update in (("plain", {}), ("styled", STYLED))}


def _leans_along_x(fields: Fields, shape: tuple[int, int, int]) -> bool:
    """Neighbouring inclusion voxels pair up more often along x than along z
    (gravity's axis): the branches run sideways."""
    inc = (fields.phase == Phase.INCLUSION).reshape(shape)
    pairs = [int((inc & np.roll(inc, -1, axis=a)).sum()) for a in (0, 2)]
    return pairs[0] > 1.05 * pairs[1]


def test_tilted_plumes_grow_sideways(plume_grids: Grids) -> None:
    fields, _, shape = plume_grids["styled"]
    assert _leans_along_x(fields, shape)
    fields, _, shape = plume_grids["plain"]  # negative control: rising plumes
    assert not _leans_along_x(fields, shape)


def _tint_varies(fields: Fields) -> bool:
    tint = fields.impurity[fields.phase == Phase.INCLUSION]
    return float(np.ptp(tint)) > 0.3


def test_plumes_vary_in_tint_within_one_stone(plume_grids: Grids) -> None:
    assert _tint_varies(plume_grids["styled"][0])
    assert not _tint_varies(plume_grids["plain"][0])  # negative control: one tint


def _clear_round_plumes(fields: Fields, points: np.ndarray) -> bool:
    """Chalcedony within 0.6 mm of an inclusion is nearly all clear and colourless."""
    inc = fields.phase == Phase.INCLUSION
    ch = np.flatnonzero(fields.phase == Phase.CHALCEDONY)
    d, _ = NearestIndex(points[inc]).query(points[ch])
    near = ch[d <= 0.6]
    clear = (fields.translucency[near] >= 0.85) & (fields.impurity[near] < 0.01)
    return float(clear.mean()) > 0.9


def test_halos_clear_the_chalcedony_round_plumes(plume_grids: Grids) -> None:
    fields, points, _ = plume_grids["styled"]
    assert _clear_round_plumes(fields, points)
    assert fields.band_impurity is not None  # the steps' own values are kept (ADR 0078)
    fields, points, _ = plume_grids["plain"]  # negative control: no halo
    assert not _clear_round_plumes(fields, points)


def _faint_bands_round_plumes(fields: Fields, points: np.ndarray) -> bool:
    """Coloured bands within 0.6 mm of an inclusion keep a small part of their colour:
    between a tenth and six tenths of the steps' own value, at the median."""
    assert fields.band_impurity is not None
    inc = fields.phase == Phase.INCLUSION
    ch = np.flatnonzero(fields.phase == Phase.CHALCEDONY)
    d, _ = NearestIndex(points[inc]).query(points[ch])
    near = ch[(d <= 0.6) & (fields.band_impurity[ch] > 0.05)]
    kept = float(np.median(fields.impurity[near] / fields.band_impurity[near]))
    return 0.1 < kept < 0.6


def test_partial_clearing_leaves_faint_bands_in_halos(plume_grids: Grids) -> None:
    """ADR 0085. Negative control: a wholly clear halo (the default) keeps none."""
    _, fields, points, _ = _plume(**STYLED, dendrite_halo_clearing=0.7)
    assert _faint_bands_round_plumes(fields, points)
    fields, points, _ = plume_grids["styled"]
    assert not _faint_bands_round_plumes(fields, points)


def _coat_rate(fields: Fields, points: np.ndarray, wall: np.ndarray, start: float) -> float:
    """How fast chalcedony grew round the plumes, against its growth from the wall:
    the median of each point's distance to the nearest plume over the wall growth
    (plume-3d: 26 mm at an even rate after the plume stage) when it filled. Points
    0.5-1.5 mm from a plume and over 8 mm from the wall, so the wall's bands reach
    them later than any coat could."""
    inc = fields.phase == Phase.INCLUSION
    ch = np.flatnonzero(fields.phase == Phase.CHALCEDONY)
    d, _ = NearestIndex(points[inc]).query(points[ch])
    sel = (d >= 0.5) & (d <= 1.5) & (wall[ch] > 8.0)
    grown = 26.0 * (fields.t_dep[ch[sel]] - start)
    return float(np.median(d[sel] / grown))


@pytest.mark.parametrize(("rate", "thin"), [(0.15, True), (1.0, False)])
def test_slow_wrap_gives_thin_coats_round_plumes(rate: float, thin: bool) -> None:
    """ADR 0080: at a wrap rate below 1, bands grow round plumes more slowly than from
    the wall. Negative control: the default rate, where the coats grow as fast."""
    sim, fields, points, _ = _plume(dendrite_wrap_rate=rate)
    wall = _wall(sim, points)
    start = 0.25  # plume-3d: the plume stage ends here (its dendrite schedule)
    assert (_coat_rate(fields, points, wall, start) < 0.5) is thin


def _within_reach(fields: Fields, wall: np.ndarray, reach_mm: float) -> bool:
    """Every inclusion point lies within reach of the wall (plus a lattice cell and a
    grid step of slack)."""
    inc = fields.phase == Phase.INCLUSION
    return bool(inc.any()) and float(wall[inc].max()) <= reach_mm + 0.6


@pytest.mark.parametrize(("reach", "kept"), [(4.0, True), (0.0, False)])
def test_plumes_stay_within_their_reach_of_the_wall(reach: float, kept: bool) -> None:
    """ADR 0081: plumes grow only within reach of the wall. Negative control: without a
    reach (0), plume-3d's plumes rise farther than 4 mm."""
    sim, fields, points, _ = _plume(dendrite_reach_mm=reach)
    wall = _wall(sim, points)
    assert _within_reach(fields, wall, 4.0) is kept


# ADR 0086: a reach that follows the local depth of the cavity.


def _two_lobes(small: float) -> tuple[Lattice3, np.ndarray, np.ndarray]:
    """Depth below the surface of two overlapping balls (radii 8 and `small`, centres
    11 apart; `small` 0 leaves one ball), on a 0.5 mm lattice. Outside is -1."""
    lattice = Lattice3.around(np.zeros(3), np.array([30.0, 20.0, 20.0]), 0.5)
    c = lattice.centres()
    depth = 8.0 - np.linalg.norm(c - np.array([10.0, 10.0, 10.0]), axis=1)
    if small > 0:
        depth = np.maximum(depth, small - np.linalg.norm(c - np.array([21.0, 10.0, 10.0]), axis=1))
    return lattice, c, np.where(depth > 0, depth, -1.0).astype(np.float32)


def _side_lobe_is_shallower(small: float) -> bool:
    """Cells round the second centre climb to a depth near 4, not the main ball's 8."""
    lattice, c, depth = _two_lobes(small)
    basin = basin_depth(depth, lattice.shape)
    side = (np.linalg.norm(c - np.array([21.0, 10.0, 10.0]), axis=1) < 2.5) & (depth > 0)
    main = np.linalg.norm(c - np.array([10.0, 10.0, 10.0]), axis=1) < 6.0
    assert float(np.abs(basin[main] - 8.0).max()) < 0.5
    return bool(side.any()) and float(np.abs(basin[side] - 4.0).max()) < 0.5


def test_basin_depth_tells_a_side_lobe_from_the_main_one() -> None:
    assert _side_lobe_is_shallower(4.0)
    assert not _side_lobe_is_shallower(0.0)  # negative control: one ball, no side lobe


def test_basin_depth_does_not_climb_across_regions() -> None:
    lattice, c, depth = _two_lobes(0.0)
    below = c[:, 2] < 6.0
    basin = basin_depth(depth, lattice.shape, below)
    inside = depth > 0
    assert float(basin[inside & below].max()) < 4.5  # the cap under z = 6 is 4 deep
    assert float(basin[inside & ~below].min()) > 7.5


def _side_fills_less(contrast: float) -> bool:
    """The side lobe (depth 4) fills a clearly smaller share of its depth than the
    main one (depth 8)."""
    lattice, c, depth = _two_lobes(4.0)
    basin = basin_depth(depth, lattice.shape)
    reach = local_reach(basin, 0.6, contrast)
    side = np.linalg.norm(c - np.array([21.0, 10.0, 10.0]), axis=1) < 2.5
    main = np.linalg.norm(c - np.array([10.0, 10.0, 10.0]), axis=1) < 6.0
    fill_side = float(np.median(reach[side] / basin[side]))
    fill_main = float(np.median(reach[main] / basin[main]))
    assert abs(fill_main - 0.6) < 0.01  # the deepest lobe keeps the plain share
    return fill_side < 0.75 * fill_main


def test_contrast_makes_a_side_lobe_fill_less_of_its_depth() -> None:
    """ADR 0086. Negative control: at contrast 0 both lobes fill the same share."""
    assert _side_fills_less(1.0)
    assert not _side_fills_less(0.0)


def test_contrast_takes_the_deepest_on_each_side_of_a_floor() -> None:
    lattice, c, depth = _two_lobes(0.0)
    below = c[:, 2] < 6.0
    basin = basin_depth(depth, lattice.shape, below)
    reach = local_reach(basin, 0.5, 2.0, below)
    under = (depth > 0) & below
    cap = under & (basin == basin[under].max())  # the cap under z = 6, about 4 deep
    # Scaled by the ball's 8 instead, the cap would reach a quarter of this.
    assert cap.any()
    assert np.allclose(reach[cap], 0.5 * basin[cap])


@pytest.mark.parametrize(("share", "kept"), [(0.3, True), (0.0, False)])
def test_plumes_stay_within_a_share_of_the_local_depth(share: float, kept: bool) -> None:
    """ADR 0086. Negative control: without a share (0), plume-3d's plumes rise farther
    than three tenths of the cavity's depth."""
    sim, fields, points, _ = _plume(dendrite_reach_share=share)
    wall = _wall(sim, points)
    assert _within_reach(fields, wall, 0.3 * float(np.nanmax(wall))) is kept


def _probe_points(n: int = 20000, seed: int = 5) -> np.ndarray:
    """Points inside and well outside the box aggregate's lattice."""
    return np.random.default_rng(seed).uniform(-7.0, 7.0, (n, 3))


def test_bounded_searches_match_the_full_search_where_they_matter() -> None:
    """ADR 0097: the bounded queries give the full queries' answers wherever those
    can matter, and inf (or no plume) elsewhere."""
    _, agg = _box_aggregate(0.5, seed=3)
    p = _probe_points()
    full_d, full_i = NearestIndex(agg.centres()).query(p)  # the full search, as before
    surface = full_d - agg.radius
    hit = full_d <= agg.radius
    assert hit.any()
    assert (~hit).any()
    order = np.where(hit, agg.order[full_i], np.inf)
    assert np.array_equal(agg.order_at(p), order)
    o, pl, al = agg.traced_at(p)
    assert np.array_equal(o, order)
    assert np.array_equal(pl, np.where(hit, agg.plume[full_i], -1))  # type: ignore[index]
    assert np.array_equal(al, np.where(hit, agg.along[full_i], np.nan), equal_nan=True)  # type: ignore[index]
    d, plume = agg.nearest_plume(p, 0.6)
    near = surface < 0.6
    assert near.any()
    assert (~near).any()
    assert np.array_equal(d[near], surface[near])
    assert np.array_equal(plume[near], agg.plume[full_i][near])  # type: ignore[index]
    assert np.all((d[~near] >= 0.6) & ((plume[~near] == -1) == np.isinf(d[~near])))
    limit = np.random.default_rng(6).uniform(-1.0, 3.0, len(p))
    limit[:50] = np.inf
    limit[50:60] = np.nan
    below = agg.distance_below(p, limit)
    must = surface < limit
    assert must.sum() > 100
    assert np.array_equal(below[must], surface[must])
    rest = ~must & ~np.isnan(limit)
    assert np.all((below[rest] == surface[rest]) | np.isinf(below[rest]))
    assert np.all(np.isinf(below[50:60]))
    assert np.array_equal(below[:50], surface[:50])  # infinite limits: the full search


def test_a_bounded_search_finds_nothing_beyond_its_bound() -> None:
    """Negative control (ADR 0097): with a bound below every point's nearest
    distance, the bounded search reports no sample, so a check that the bound is
    honoured can fail."""
    samples = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
    points = np.array([[0.0, 0.0, 2.0], [5.0, 0.0, 0.0]])
    d, i = NearestIndex(samples).query(points, upper=1.5)
    assert np.isinf(d).all()
    assert (i == 2).all()
    d, i = NearestIndex(samples).query(points)
    assert np.array_equal(d, [2.0, 4.0])
    assert np.array_equal(i, [0, 1])


def test_bound_groups_cover_each_searchable_point_once_with_room() -> None:
    from agatesim.volume.dendrites import bound_groups

    reach = np.array([0.5, 1.0, 3.9, 4.0, 17.0, np.inf, np.nan, 0.0, -2.0, 1e9])
    groups = bound_groups(reach, 1.0)
    seen = np.concatenate([g for g, _ in groups])
    assert sorted(seen.tolist()) == [0, 1, 2, 3, 4, 5, 9]  # NaN, 0, negative: no search
    for g, upper in groups:
        assert np.isinf(upper) or np.all(reach[g] < upper)  # each reach inside its bound
    with pytest.raises(ValueError, match="must be positive"):
        bound_groups(reach, 0.0)


def test_the_growth_solid_keeps_its_distances_with_bounded_searches() -> None:
    """ADR 0097: the solid's distance (wall, balls of many sizes, a coated aggregate)
    is the same, value for value, as the full searches give."""
    from agatesim.volume.growth import NEAREST_SITES, GrowthSolid

    _, agg = _box_aggregate(0.5, seed=3)
    rng = np.random.default_rng(8)
    centres = rng.uniform(-4.0, 4.0, (300, 3))
    radii = rng.uniform(0.05, 0.6, 300)
    solid = GrowthSolid(wall=0.3, centres=centres, radii=radii, aggregates=((agg, 0.1, 0.5),))
    p = _probe_points(30000, seed=9)
    d_wall = rng.uniform(-1.0, 6.0, len(p))
    h = p[:, 2]
    got = solid.distance(p, d_wall, h)
    # The same sum by the full searches, as before ADR 0097.
    want = np.minimum(d_wall - 0.3, h + np.inf)
    want = np.minimum(want, agg.distance(p) / 0.5 - 0.1)
    _, idx = NearestIndex(centres).query_k(p, NEAREST_SITES)
    off = p[:, None, :] - centres[idx]
    balls = np.sqrt(np.sum(off * off, axis=2)) - radii[idx]
    want = np.minimum(want, balls.min(axis=1))
    assert np.array_equal(got, want)
    # Negative control: dropping the balls changes the answer, so the check can fail.
    bare = GrowthSolid(wall=0.3, aggregates=((agg, 0.1, 0.5),)).distance(p, d_wall, h)
    assert not np.array_equal(bare, want)


def test_bounded_stick_searches_match_the_full_search_where_they_matter() -> None:
    """ADR 0097 for sticks: reads within the radius, and distances below a limit,
    equal the full search's; the solid's distance with sticks is unchanged."""
    from agatesim.volume.growth import GrowthSolid
    from agatesim.volume.sticks import Sticks3

    rng = np.random.default_rng(11)
    a = rng.uniform(-4.0, 4.0, (400, 3))
    d = rng.normal(size=(400, 3))
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    sticks = Sticks3(a=a, b=a + rng.uniform(0.5, 3.0, (400, 1)) * d, radius=0.15)
    p = _probe_points(30000, seed=12)
    full, along, which = sticks._nearest(p)  # pyright: ignore[reportPrivateUsage]
    hit = full <= sticks.radius
    assert hit.any()
    assert (~hit).any()
    assert np.array_equal(sticks.order_at(p), np.where(hit, along, np.inf))
    assert np.array_equal(sticks.owner_at(p), np.where(hit, which, -1))
    limit = rng.uniform(-0.5, 1.5, len(p))
    limit[:40] = np.inf
    limit[40:50] = np.nan
    below = sticks.distance_below(p, limit)
    surface = full - sticks.radius
    must = surface < limit
    assert must.sum() > 100
    assert np.array_equal(below[must], surface[must])
    assert np.all(np.isinf(below[40:50]))
    d_wall = rng.uniform(-1.0, 6.0, len(p))
    got = GrowthSolid(wall=0.2, aggregates=((sticks, 0.05, 1.0),)).distance(p, d_wall, p[:, 2])
    assert np.array_equal(got, np.minimum(d_wall - 0.2, sticks.distance(p) - 0.05))


def test_the_moss_distance_tree_gives_the_default_distances_even_at_ties() -> None:
    """ADR 0100: `distance` and `distance_below` search a far-query tree; their
    distances are the default tree's exactly, on an aggregate and on samples on a
    lattice queried on a lattice, where several samples are often equally near."""
    _, agg = _box_aggregate(0.5, seed=3)
    p = _probe_points()
    want = NearestIndex(agg.centres()).query(p)[0] - agg.radius
    assert np.array_equal(agg.distance(p), want)
    assert np.array_equal(agg.distance_below(p, np.full(len(p), np.inf)), want)
    g = np.arange(0.0, 4.0, 0.5)
    samples = np.stack(np.meshgrid(g, g, g), -1).reshape(-1, 3)
    q = np.arange(-1.0, 5.0, 0.25)
    points = np.stack(np.meshgrid(q, q, q), -1).reshape(-1, 3)
    default, far = NearestIndex(samples), NearestIndex(samples, far_queries=True)
    two = default.query_k(points, 2)[0]
    assert (two[:, 0] == two[:, 1]).sum() > 1000  # many exact ties
    for upper in (math.inf, 0.3, 1.0):
        assert np.array_equal(far.query(points, upper)[0], default.query(points, upper)[0])
    # Negative control: the comparison rejects a search that is not exact (scipy's
    # approximate search, eps = 1).
    tree = NearestIndex(agg.centres())._tree  # pyright: ignore[reportPrivateUsage]
    approx: FloatArray = np.asarray(tree.query(p, eps=1.0)[0], dtype=np.float64)  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    assert not np.array_equal(approx - agg.radius, want)
