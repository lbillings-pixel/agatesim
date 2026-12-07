# 98. Imports paid at each browser start are deferred

- Status: accepted (owner, 2026-12-07, from Nodule: "edit agatesim for faster app
  start"). Built 2026-12-07 on branch `lazy-scipy`. Pushing it and moving Nodule's pin
  are asked separately.
- Date: 2026-12-07
- Builds on: [ADR 0096](0096-the-dendrite-loop-in-webassembly-for-the-browser.md),
  [ADR 0097](0097-bounded-nearest-searches.md) (agatesim in Nodule's browser app)
- Spec: Nodule's ADR 0024 s.9 (stones drawn in the browser)

## Context

Nodule's app runs agatesim in Pyodide and pays every import again at each start. On
a desktop the imports take 3.0 s. On a phone stand-in (Chrome throttled 4x) they take
13.3 s, about 40 % of the 35 s wait for a first stone. A profile inside Pyodide
(Nodule runs/phone-perf-2026-12-07, measured) found two costs in agatesim that no
browser stone uses:

- `scipy.integrate`, imported at the top of `_scipy` for `solve_ivp`, brings
  `scipy.optimize`: 3.0 s on the phone stand-in. `solve_ode` serves only the
  front-feedback model, and `solve_anisotropic` (`scipy.sparse.linalg`) only the
  staged and ordering models. Natively, none of seven browser stones (simple, flint
  puddingstone, thunder egg, crystal blades, moss, dendrites) calls either.
- `__version__ = version("agatesim")` in `__init__` reads the installed metadata,
  which imports email and urllib: 0.6 s inclusive on the stand-in. The app never reads
  the version.

## Decision

- `_scipy` imports `scipy.integrate` and `scipy.sparse` (with `scipy.sparse.linalg`)
  inside the two functions that use them, as `minimize_lbfgs` already did with
  `scipy.optimize`.
- `__version__` is read on first use, through a module `__getattr__` (PEP 562).
  `from agatesim import __version__` works unchanged.

## Consequences

- No result changes: the same functions are called with the same arguments.
- A first call to `solve_ode` or `solve_anisotropic` pays the import then, natively
  about 0.15 s (warm disk).
- **Measured:**
  - Natively, Nodule's app imports (warm, 4 runs each) took 0.88-0.92 s instead of
    1.07-1.13 s.
  - Through `T101-02`, `F0-05` and `A104-04`, `scipy.integrate` and `scipy.optimize`
    are never loaded. `scipy.sparse` still is, by `scipy.spatial`.
  - `tests/test_front_feedback.py`, `test_ordering.py` and `test_staged.py` pass
    (36 tests).
- **Estimated:** in the browser, the same deferrals measured with stand-ins saved
  2.1 s (integrate) and 0.3 s (version) on the phone stand-in, with each stone's
  picture byte-identical.
- **Not done here:** scipy's array-API shim imports numpy's lazy submodules
  (`numpy.testing`, `numpy.f2py`, `numpy.ma`, about 2 s on the stand-in). That is a
  scipy matter; any workaround belongs in Nodule's app start-up, not in agatesim.
