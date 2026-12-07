"""The dendrite engine's CPU sweep loop as WebAssembly (ADR 0096), for Python in the
browser (Pyodide), where Numba is missing and the NumPy loop is about ten times slower.

The loop itself is agatesim/_dla_wasm.ts, written in AssemblyScript and built to
_dla_wasm.wasm (from web/: `npm run build:dla`); the same arithmetic as
agatesim._dla._aggregate_cpu, so the same aggregate, cell for cell. The set-up here
(the lattice's three flags in one byte a cell, the open cells, the first particles) is
agatesim._dla_numba's. The module runs in the browser through JavaScript's own
WebAssembly, and natively through wasmtime (a development dependency, for the tests).
"""
# pyright: basic

from __future__ import annotations

import sys
import threading
from importlib import resources
from typing import Any

import numpy as np

from agatesim import progress
from agatesim._dla import GOLDEN, MASK, MIX1, MIX2, RELEASE, REPORT, SALT

FREE, NEAR, AGG = np.uint8(1), np.uint8(2), np.uint8(4)
U = np.uint64
LIMIT = 1 << 31  # the module's memory is addressed with 32 bits; keep well inside it

_lock = threading.Lock()  # one module instance, used by one caller at a time
_host: Any = None


class _Browser:
    """The module through JavaScript's WebAssembly (in Pyodide)."""

    def __init__(self, code: bytes) -> None:
        import js  # pyright: ignore[reportMissingImports]
        from pyodide.ffi import to_js  # pyright: ignore[reportMissingImports]

        self._js = js
        module = js.WebAssembly.Module.new(to_js(code))
        self._x: Any = js.WebAssembly.Instance.new(module).exports

    def call(self, name: str, *args: Any) -> Any:
        return getattr(self._x, name)(*args)

    def write(self, ptr: int, a: np.ndarray) -> None:
        # A fresh view each time: growing the memory detaches older ones.
        view = self._js.Uint8Array.new(self._x.memory.buffer, ptr, a.nbytes)
        view.assign(np.ascontiguousarray(a).view(np.uint8))

    def read(self, ptr: int, out: np.ndarray) -> None:
        view = self._js.Uint8Array.new(self._x.memory.buffer, ptr, out.nbytes)
        view.assign_to(out.view(np.uint8))


class _Native:
    """The module through wasmtime (natively; tests)."""

    def __init__(self, code: bytes) -> None:
        import wasmtime

        self._store: Any = wasmtime.Store()
        module = wasmtime.Module(self._store.engine, code)
        self._x: Any = wasmtime.Instance(self._store, module, []).exports(self._store)
        self._memory: Any = self._x["memory"]

    def call(self, name: str, *args: Any) -> Any:
        return self._x[name](self._store, *args)

    def write(self, ptr: int, a: np.ndarray) -> None:
        self._memory.write(self._store, np.ascontiguousarray(a).tobytes(), ptr)

    def read(self, ptr: int, out: np.ndarray) -> None:
        data = self._memory.read(self._store, ptr, ptr + out.nbytes)
        out.view(np.uint8)[:] = np.frombuffer(data, dtype=np.uint8)


def _module() -> Any:
    global _host
    if _host is None:
        code = resources.files("agatesim").joinpath("_dla_wasm.wasm").read_bytes()
        _host = _Browser(code) if sys.platform == "emscripten" else _Native(code)
    return _host


def loop_state() -> dict[str, int]:
    """The last call's end state: live particles, released, sweeps, groups, cells."""
    w = _module()
    names = ("live", "released", "sweeps", "groups", "filled")
    return {name: int(w.call("state", k)) for k, name in enumerate(names)}


def _i32(value: int) -> int:
    """A 32-bit pattern as the signed value a WebAssembly i32 argument takes."""
    value &= 0xFFFFFFFF
    return value - (1 << 32) if value >= 1 << 31 else value


def supports(flat: np.ndarray, off: list[int], n: int, budget: int, sweeps_allowed: int) -> bool:
    """Six neighbours (the 3D lattice) and memory within the module's 32-bit reach;
    otherwise the NumPy loop runs."""
    size = max(n, min(n, budget))
    need = flat.size * 5 + 16 * size + 4 * (budget + sweeps_allowed + 2) + (1 << 20)
    return len(off) == 6 and flat.size < LIMIT and need < LIMIT // 2


def aggregate_cpu(
    flat: np.ndarray,
    seeds: np.ndarray,
    off: list[int],
    n: int,
    budget: int,
    sticking: float,
    side: float,
    down: int,
    key: int,
    sweeps_allowed: int,
) -> list[np.ndarray]:
    """agatesim._dla._aggregate_cpu's result, from the WebAssembly loop."""
    with _lock:
        return _aggregate(flat, seeds, off, n, budget, sticking, side, down, key, sweeps_allowed)


def _aggregate(flat, seeds, off, n, budget, sticking, side, down, key, sweeps_allowed):
    off_np = np.array(off, dtype=np.int64)
    cell = flat.astype(np.uint8)  # FREE where free
    cell[seeds] = AGG
    for o in off_np:
        cell[seeds + o] |= NEAR
    free = (cell & FREE).astype(bool)
    open_cells = np.flatnonzero(free)
    count = U(len(open_cells))
    # The first particles, as agatesim._dla's release(0, start).
    start = min(n, budget)
    g0 = np.arange(start, dtype=U) * U(GOLDEN)
    bits = g0 + U((key + RELEASE * SALT) & MASK)
    bits ^= bits >> U(30)
    bits *= U(MIX1)
    bits ^= bits >> U(27)
    bits *= U(MIX2)
    bits ^= bits >> U(31)
    first = open_cells[(bits % count).astype(np.int64)] if start else np.zeros(0, np.int64)
    keep = free[first]
    live = int(keep.sum())
    size = max(n, start)  # the most particles there can be at once
    pos, g = np.zeros(size, np.int32), np.zeros(size, U)
    pos[:live], g[:live] = first[keep], g0[keep]

    w = _module()
    w.call("reset")
    arrays = {
        "cell": cell, "off": off_np.astype(np.int32), "open": open_cells.astype(np.int32),
        "pos": pos, "g": g,
    }  # fmt: skip
    ptr = {k: w.call("alloc", max(a.nbytes, 8)) for k, a in arrays.items()}
    ptr["outc"] = w.call("alloc", 4 * (budget + 1))  # each attached cell took a particle
    ptr["outs"] = w.call("alloc", 4 * (sweeps_allowed + 1))
    ptr["stuck"] = w.call("alloc", 4 * size)
    for k, a in arrays.items():
        if a.nbytes:
            w.write(ptr[k], a)
    w.call(
        "setup", ptr["cell"], ptr["off"], ptr["open"], len(open_cells), ptr["pos"], ptr["g"], live,
        ptr["outc"], ptr["outs"], ptr["stuck"], n, budget, start, float(sticking), float(side),
        int(down), _i32(key >> 32), _i32(key),
    )  # fmt: skip
    sweep = 0
    while live and sweep < sweeps_allowed:
        if sweep:
            progress.report(max(w.call("state", 4) / max(budget, 1), sweep / sweeps_allowed))
        live = w.call("sweeps", min(sweeps_allowed, (sweep // REPORT + 1) * REPORT))
        sweep = w.call("state", 2)
    groups, filled = w.call("state", 3), w.call("state", 4)
    if not groups:
        return [seeds]
    cells = np.empty(filled, np.int32)
    sizes = np.empty(groups, np.int32)
    w.read(ptr["outc"], cells)
    w.read(ptr["outs"], sizes)
    edges = np.cumsum(sizes)
    return [seeds, *np.split(cells.astype(np.int64), edges[:-1])]
