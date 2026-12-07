// The dendrite engine's CPU sweep loop in AssemblyScript, compiled to WebAssembly for
// Python in the browser (Pyodide), where Numba is missing (ADR 0096). The same
// arithmetic as agatesim._dla._aggregate_cpu, so the same aggregate, cell for cell;
// particles are kept in no particular order (as agatesim._dla_numba), which no
// particle's fate depends on. The host (agatesim._dla_wasm) sets up the lattice and
// the first particles, then calls sweeps() in pieces.
// Build (from web/): npm run build:dla  ->  _dla_wasm.wasm beside this file.

const GOLDEN: u64 = 0x9E3779B97F4A7C15;
const SALT: u64 = 0xD1B54A32D192ED03;
const MIX1: u64 = 0xBF58476D1CE4E5B9;
const MIX2: u64 = 0x94D049BB133111EB;
const STEP: u64 = 0;
const STICK: u64 = 1;
const RELEASE: u64 = 2;
const FREE: u8 = 1;
const NEAR: u8 = 2;
const AGG: u8 = 4;
const SCALE: f64 = 1.0 / 9007199254740992.0;

// Pointers into this module's memory (set by setup) and the loop's state.
let cell: usize = 0, off: usize = 0, openc: usize = 0, pos: usize = 0, gid: usize = 0;
let outc: usize = 0, outs: usize = 0, stuck: usize = 0;
let nOpen: u64 = 0, n: i32 = 0, budget: i32 = 0, down: i32 = 0;
let key: u64 = 0, sticking: f64 = 0, side: f64 = 0;
let live: i32 = 0, released: i32 = 0, sweep: i32 = 0, groups: i32 = 0, filled: i32 = 0;

// The loop's state for the host: 0 live particles, 1 released, 2 sweep, 3 groups, 4 filled.
export function state(k: i32): i32 {
  return k == 0 ? live : k == 1 ? released : k == 2 ? sweep : k == 3 ? groups : filled;
}

export function reset(): void {
  heap.reset();  // the stub runtime's bump allocator: free everything
}

export function alloc(bytes: usize): usize {
  return heap.alloc(bytes);
}

@inline function mix(x: u64): u64 {
  x ^= x >> 30; x *= MIX1;
  x ^= x >> 27; x *= MIX2;
  return x ^ (x >> 31);
}

@inline function salt(s: i32, stream: u64): u64 {
  return key + (<u64>s * 4 + stream) * SALT;
}

export function setup(
  cellP: usize, offP: usize, openP: usize, nOpen_: i32, posP: usize, gP: usize, live_: i32,
  outcP: usize, outsP: usize, stuckP: usize, n_: i32, budget_: i32, released_: i32,
  sticking_: f64, side_: f64, down_: i32, keyHi: u32, keyLo: u32,
): void {
  cell = cellP; off = offP; openc = openP; nOpen = <u64>nOpen_; pos = posP; gid = gP;
  live = live_; outc = outcP; outs = outsP; stuck = stuckP; n = n_; budget = budget_;
  released = released_; sticking = sticking_; side = side_; down = down_;
  key = (<u64>keyHi << 32) | <u64>keyLo;
  sweep = 0; groups = 0; filled = 0;
}

@inline function sortRange(p: usize, m: i32): void {
  // insertion sort for short runs, else heap sort; in place, i32 ascending
  if (m < 32) {
    for (let i = 1; i < m; i++) {
      const v = load<i32>(p + (<usize>i << 2));
      let j = i - 1;
      while (j >= 0 && load<i32>(p + (<usize>j << 2)) > v) {
        store<i32>(p + (<usize>(j + 1) << 2), load<i32>(p + (<usize>j << 2)));
        j--;
      }
      store<i32>(p + (<usize>(j + 1) << 2), v);
    }
    return;
  }
  for (let start = (m >> 1) - 1; start >= 0; start--) siftDown(p, start, m);
  for (let end = m - 1; end > 0; end--) {
    const t = load<i32>(p);
    store<i32>(p, load<i32>(p + (<usize>end << 2)));
    store<i32>(p + (<usize>end << 2), t);
    siftDown(p, 0, end);
  }
}

function siftDown(p: usize, root: i32, end: i32): void {
  while (true) {
    let child = 2 * root + 1;
    if (child >= end) return;
    if (child + 1 < end && load<i32>(p + (<usize>(child + 1) << 2)) > load<i32>(p + (<usize>child << 2))) child++;
    const r = load<i32>(p + (<usize>root << 2)), c = load<i32>(p + (<usize>child << 2));
    if (r >= c) return;
    store<i32>(p + (<usize>root << 2), c);
    store<i32>(p + (<usize>child << 2), r);
    root = child;
  }
}

// Sweeps until `last` or no particles; returns the number of live particles.
export function sweeps(last: i32): i32 {
  while (live > 0 && sweep < last) {
    sweep++;
    const sStep = salt(sweep, STEP), sStick = salt(sweep, STICK);
    let m = 0;
    for (let i = 0; i < live; i++) {
      const pi = pos + (<usize>i << 2);
      const g = load<u64>(gid + (<usize>i << 3));
      const d = <i32>(((mix(g + sStep) >> 32) * 6) >> 32);
      const t = load<i32>(pi) + load<i32>(off + (<usize>d << 2));
      if (load<u8>(cell + <usize>t) & FREE) store<i32>(pi, t);
      const q = load<i32>(pi);
      if (load<u8>(cell + <usize>q) & NEAR) {
        const u = <f64>(mix(g + sStick) >> 11) * SCALE;
        const p = (load<u8>(cell + <usize>(q + down)) & AGG) ? sticking : side;
        if (u < p) { store<i32>(stuck + (<usize>m << 2), q); m++; }
      }
    }
    if (m == 0) continue;
    sortRange(stuck, m);
    let size = 0, prev = -1;
    for (let j = 0; j < m; j++) {
      const c = load<i32>(stuck + (<usize>j << 2));
      if (c == prev) continue;
      prev = c;
      const cp = cell + <usize>c;
      const v = load<u8>(cp);
      if (v & AGG) continue;
      store<u8>(cp, (v | AGG) & ~FREE);
      for (let k = 0; k < 6; k++) {
        const np_ = cell + <usize>(c + load<i32>(off + (<usize>k << 2)));
        store<u8>(np_, load<u8>(np_) | NEAR);
      }
      store<i32>(outc + (<usize>(filled + size) << 2), c);
      size++;
    }
    store<i32>(outs + (<usize>groups << 2), size);
    groups++;
    filled += size;
    // Remove the stuck and the buried: every one sits on a cell no longer free.
    for (let i = live - 1; i >= 0; i--) {
      if (!(load<u8>(cell + <usize>load<i32>(pos + (<usize>i << 2))) & FREE)) {
        live--;
        store<i32>(pos + (<usize>i << 2), load<i32>(pos + (<usize>live << 2)));
        store<u64>(gid + (<usize>i << 3), load<u64>(gid + (<usize>live << 3)));
      }
    }
    let topUp = min(n - live, budget - released);
    if (topUp > 0) {
      const s = salt(0, RELEASE);
      for (let j = 0; j < topUp; j++) {
        const gs = <u64>(released + j) * GOLDEN;
        const c = load<i32>(openc + (<usize>(mix(gs + s) % nOpen) << 2));
        if (load<u8>(cell + <usize>c) & FREE) {
          store<i32>(pos + (<usize>live << 2), c);
          store<u64>(gid + (<usize>live << 3), gs);
          live++;
        }
      }
      released += topUp;
    }
  }
  return live;
}
