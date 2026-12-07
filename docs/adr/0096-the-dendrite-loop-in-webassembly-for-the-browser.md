# 96. The dendrite loop in WebAssembly, for Python in the browser

- Status: accepted (owner, 2026-12-06, from Nodule: "Build it in agatesim", after
  Nodule's measurement, Nodule ADR 0024 s.9; the owner allowed the WebAssembly tool
  downloads the same evening). Built 2026-12-06 on branch `wasm-dla-loop` (pull
  request 21, CI green on Linux, the module rebuilt byte for byte); merged, pushed and
  Nodule's pin moved with the owner's approval the same night.
- Date: 2026-12-06
- Builds on: [ADR 0057](0057-a-reproducible-gpu-dendrite-engine.md) (the hashed
  draws), [ADR 0061](0061-a-compiled-cpu-dendrite-engine.md) (the Numba loop)
- Spec: Nodule's ADR 0024 s.9 (stones drawn in the browser, and their speed)

## Context

Nodule draws stones in the browser with this package under Pyodide, where Numba is
missing, so the dendrite and moss growth runs the NumPy reference loop
(`_dla._aggregate_cpu`). There it took 17-69 s of the slowest moss stones' builds.
Nodule saved one call from each of four such stones and replayed it alone (Nodule ADR
0024 s.9, every replay the same result sweep by sweep, *verified* by a hash):

| call | native NumPy | native Numba, 1 thread | browser NumPy | browser WebAssembly |
|---|---|---|---|---|
| Nodule 105-08 | 28.3 s | 7.7 s | 69.7 s | 9.0 s |
| Nodule 104-06 | 44.8 s | 5.3 s | 68.6 s | 6.7 s |
| Nodule 104-07 | 14.9 s | 4.3 s | 35.1 s | 4.5 s |
| Nodule 105-09 | 8.0 s | 1.9 s | 17.6 s | 1.9 s |

Rearranging the NumPy loop gained nothing; plain JavaScript lacks 64-bit integer
multiplication (measured: at most about 3 times faster). A WebAssembly loop, which has
it, ran at about the Numba loop's one-thread speed.

## Decision

1. **The loop in AssemblyScript** (`src/agatesim/_dla_wasm.ts`, a TypeScript-like
   language that compiles to WebAssembly), the same arithmetic as the NumPy loop and
   arranged as the Numba loop is (one flag byte a cell; particles in no particular order,
   which no particle's fate depends on). Built from `web/` with `npm run build:dla`
   (AssemblyScript 0.27.37, a pinned development dependency of the web project) to
   `src/agatesim/_dla_wasm.wasm`, 1.8 KB, committed so the package needs no build tool:
   `--runtime stub --noAssert --use abort=`, so the module imports nothing.
2. **The host side** (`src/agatesim/_dla_wasm.py`): the Numba loop's set-up in NumPy,
   then the module's sweeps in pieces of `REPORT` sweeps with progress reports (so a run
   can be cancelled), the same signature and result as `_dla_numba.aggregate_cpu`. In
   Pyodide it compiles the module through JavaScript's `WebAssembly` (synchronously; a
   7.8 KB test module also loaded on Chrome's main thread); natively through `wasmtime`,
   a new development dependency, used by the tests.
3. **Chosen only in the browser:** `_dla.compiled_engine()` returns it when
   `sys.platform == "emscripten"`, unless `AGATESIM_WASM=0`; elsewhere nothing changes
   (Numba, or NumPy with `AGATESIM_NUMBA=0`). Each compiled engine now says which calls
   it `supports`; the WebAssembly loop declines lattices without six neighbours, or too
   big for its 32-bit memory (about 2 GB), and the NumPy loop runs them.

## Consequences

- The package gains a second language for this one loop, and the web project a build
  tool; Python users need neither (the built module is committed). CI rebuilds the module
  and fails if it differs from the committed one (the build is byte-stable on Windows:
  two builds from different folders matched; CI's Linux build is the cross-platform
  check).
- Tests (`tests/test_volume_dendrites.py`, run natively through wasmtime): the
  WebAssembly loop gives the NumPy loop's aggregate, sweep by sweep and as 64-bit cell
  numbers, on the Numba loop's six cases, a key whose low word is above 2**31, and a
  crowd that sticks by the hundred in one sweep (past the sort's short-run limit) and
  runs out of particles, and gravity reversed (the cell below at a positive offset);
  the seeds alone when nothing can stick or nothing is released;
  the engine choice. Negative control: the same loop with another key does not match.
- Memory in the browser: the module's memory is a high-water mark, as the Python heap is
  (47.6 MB after Nodule's largest call, 8.3 million cells), plus the set-up's copies
  during a call.
- The run-time estimate (`estimate.py`) still assumes the NumPy loop wherever Numba is
  missing, so it would overstate the browser's time; Nodule does not use it.
- Native results are unchanged (the engine is chosen only in Pyodide).
- Checked in the browser before Nodule's pin moves (2026-12-06 night, Nodule's harness
  bundling this branch): the four saved calls through this module's own glue gave the
  saved results (*verified* by hash), 1.9-8.9 s; three whole moss stones (Nodule agate
  sheet 105 stone 8, sheet 104 stone 6, sheet 1 stone 10, whose loop runs while its face
  is drawn) gave the same recipes and every pixel of their earlier browser runs
  (*verified*), 99 -> 41 s, 84 -> 29 s and 166 -> 120 s, with the WebAssembly loop timed
  as the one that ran.
