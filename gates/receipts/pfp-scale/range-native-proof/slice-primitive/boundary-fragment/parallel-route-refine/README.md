# W10: gated exact parallel parent-local Route refinement (prototype)

Base: main `a1415b9bddb9bd8740221832189c735b805ffe78`. Worktree only; no
push/merge. No Emender/Tier-2 or Architecture-B edits. Default build/runtime,
public `xsa build` surface, default geometry, default route and pins are
unchanged.

## 1. Gate and scope

The prototype is behind a private compile and runtime gate:

- Compile gate: `XSA_BUILD_PARALLEL_ROUTE_REFINE=1` adds
  `-DPFP_PARALLEL_ROUTE_REFINE` to the bundled stages (`build_tools.py`).
  `build.rs` records `cargo:rerun-if-env-changed=XSA_BUILD_PARALLEL_ROUTE_REFINE`.
  Default builds contain no parallel code path at all.
- Runtime gate: `PFP_PARALLEL_ROUTE_REFINE=1` (unset or `0` is the unchanged
  serial DFS path). Optional private controls: `PFP_ROUTE_POOL` (fixed task
  pool, clamped to `team`), `PFP_ROUTE_CREDIT` (hard byte-credit cap).
- Everything new is additive stderr diagnostics in the stage log
  (`PFP_ROUTE_PARALLEL`, `PFP_ROUTE_PARALLEL_FALLBACK`,
  `PFP_ROUTE_REFINE_REFUSED`); existing `PFP_RADIX*`, `RANGE_NATIVE_*`,
  `RANGE_FRAG_*` accounting is preserved and logical values are exact.

## 2. Implemented algorithm

`Route::refine_parallel` in `xsa/runtime/rolling/finite_route64.hpp` replaces
the serial DFS only when compiled and enabled, and falls back to the unchanged
DFS otherwise.

1. **Independent-prefix waves.** Initial over-target root bands become the
   first wave; every wave contains disjoint over-target prefixes in lexical
   order. All ready independent prefixes advance together; there is no serial
   DFS across roots.
2. **Classify (fixed task pool, byte credit).** For each wave node, its per-
   stripe posting streams are decoded once to count the next digit
   (`d`, `rows`), nonzero digit bytes, and the `local==1` text witness. The
   `(wave node, source stripe)` tasks are ordered lane-major so the fixed
   OpenMP pool (`pool <= team`, default `team`) distributes stripes across
   multiple independent prefixes, or all stripes of one prefix when it is the
   only heavy one. A classification chunk admits `ncls` nodes only while
   `ncls * team * DIGITS * sizeof(Load) <= credit`; otherwise it refuses
   explicitly.
3. **Deterministic child plan.** Serial reduction over the wave in lexical
   order uses the exact existing `add_prefix` packing, counters and event
   fields. Split destination layouts remain metadata skeletons until the
   allocation stage.
4. **Deterministic allocation.** All split destination extents of the wave are
   placed first-fit through the existing `PostingSpace` in fixed lexical
   `wave node -> child -> stripe` order, `ftruncate`d and checked against
   `INT64_MAX` and the non-disjoint `other+wire<=2n` bound. This order is
   independent of pool size and credit chunking, so the unlinked scratch
   directory is deterministic per input/geometry (it is not byte-identical to
   serial DFS placement; logical postings are).
5. **Encode (fixed task pool, byte credit).** `(split parent, source stripe)`
   jobs are ordered lane-major and run in batches of at most `pool` jobs with
   `sum(job encoder bytes) <= credit`. Each job selects `PostingEncoder<BUF>`,
   `<8>` or `<1>` under the same remaining budget, re-decodes its parent
   stripe, distributes postings into the preallocated child extents and calls
   `finish`; it refuses with `kind=encode_credit` if one lane's fan-out unit
   does not fit. No unbounded fan-out or per-range encoder arrays exist.
6. **Release/collect and ordered assembly.** Split parent extents are released
   in fixed wave/lane order after the wave encode and the file is trimmed.
   Leaves and heavy children are collected in lexical order. Final leaves are
   put in exact finite-key lexical order by an in-place permutation using a
   full prefix comparator (complete word tuple at `prefix_at`, then the last
   word interval `[lo,hi)`); sorting by `lo` alone is invalid across word
   boundaries. The adjacent strict-order check refuses on overlap/duplicate.
   `PFP_RADIX_EXTEND`/`PFP_RADIX_NOTE` events are emitted in deterministic
   lexical order after assembly.
7. **Exact accounting.** `refine_parents`, `refine_steps`, `refine_splits`,
   `refine_unary`, `refine_keep`, `refine_write_offsets`, `refined_offsets`,
   `census_bytes`, `posting_read`, `buckets`, `max_bucket`, `width`,
   `multiword_buckets`, `root_buckets`, `final_bands`, `max_depth` and
   `posting_extent/peak` semantics are mirrored from the serial path.
8. **Fallback.** When the resident posting memfd is active
   (`resident.scratch>=0`), the parallel path prints
   `PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings` and runs the
   unchanged serial DFS. This preserves the resident `posting_ram` charge,
   which sizes the Emit arena and therefore the plan header `slots`, without a
   concurrent spill race. All parallel runs below are resident-inactive.
9. **Explicit refusal.** Invalid `PFP_ROUTE_POOL`/`PFP_ROUTE_CREDIT`, a credit
   below one classification unit, or a credit below one lane's encoder fan-out
   unit prints `PFP_ROUTE_REFINE_REFUSED kind=... required=... budget=...` and
   exits 75. No silent overflow.

## 3. Exact parity and pins

All parity runs use the gated binary with the runtime gate on unless noted;
the same binary's serial path (`PFP_PARALLEL_ROUTE_REFINE` unset) is the
control. Full parity records are in `parity.txt`.

| Rung | Serial plan sha | Parallel plan sha | Logical Route fields | Full output pin |
|---|---|---|---|---|
| 100 MB plan-only, 200 MiB grant, 16 workers, target 1,000,000 | `c2811632afe97df19cde2368fdba438280eb62368bf1c876a509fd53fa172aa7` | same for pool 1/2/4/8/16 and credit 262,144 | identical (`w=14 buckets=21333 ranges=146 max_bucket=995860 refined_offsets=32788983 census_posting_bytes=34526128`) | 100 MB full container `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` (groups/workers/lanes 16, target 1,000,000, grant 200 MiB, parallel active; 41 s total wall, Route build 2.71 s, refine 0.90 s) |
| 100 MB fallback plan-only, 1 GiB grant | `918c3ea90ad3b64271e60b81843aaa3d804f0d791a757f605a175c2e343c6c61` | same (fallback serial; same as serial 1 GiB arm) | identical | covered by W4 default pin; fallback line `reason=resident_postings wire=110661232 limit=523485660` |
| 1 GB plan-only, 64 workers, 142 groups, target 10,000,006, 1 GiB grant | `f6c0f3bace88f575d7d7b2b48048a2242ec7a4edf6f035a970ccdd910085abc2` | identical (`cmp` OK) | identical (`w=12 buckets=28403 ranges=142 max_bucket=9852966 refined_offsets=290244080`) | 1 GB full container `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`, 846,903,896 B (groups 142, workers/lanes 64, target 10,000,006, grant 1 GiB, parallel active; 224 s total wall, Route build 10.28 s, refine 2.65 s) |
| 10 GB plan-only 1 GiB/lane, 64 workers/lanes, target 100,000,000 | `cf97a5b064fc14acf190ecc78f83a1e00a28e502b483488308e311becd12c22f` (W4) | identical (`cmp` OK) | identical for every logical `radix`/`route_phases`/`plan`/`capacity`/`plan_capacity` field | plan only |
| 10 GB plan-only 4 GiB/lane, 64 workers/lanes, target 100,000,000 | `ac0f172316b9b6d4f89a03c6bf2008152bb587fb1e21f1efc98340fec7c9d6ec` (W4) | identical (`cmp` OK) | identical for every logical field | plan only |

Additional exactness checks:

- Standalone non-disjoint Route proof (`finite_route64.cpp` compiled with the
  gate, 100 MB raw/inverse, 16 threads, target 1,000,000 rows): serial and
  parallel both report `bands=153`, `root=f8746038c253cb1bbbf7ed03483a3658032a171fd574d8e6a4c54762a2873362`
  and `max_band_descriptors=965577`; only scratch `wire` differs
  (115,523,176 serial vs 131,318,208 parallel).
- For every parallel arm the logical `PFP_RADIX`, `PFP_RADIX_PHASES`,
  `RANGE_NATIVE_CAPACITY` (including `slots`, `budget_bytes`, `posting_ram`)
  and plan bytes match the serial control.
- `PFP_RADIX_EXTEND`/`PFP_RADIX_NOTE` visible fields match (multiword pins
  `f421e0c3…` and `166c1583…` pass with gate off and gate on).

## 4. 10 GB plan-only measurements (1 GiB and 4 GiB per lane)

Same inputs/geometry as the W4 ladder (`pf-10gb.txt`, `pilemap100`, saved
`d10g` columns, 512 groups, 64 workers/lanes, target request 100,000,000,
fresh work under `/mnt/nvme1n1/erikg/w10/plan10g-20261217-par`). Raw
`metrics.tsv` and `result.json` are in `ladder-10g-par/`.

| arm | wall s W4→W10 | route wall s W4→W10 | refine s | decode s | encode s | refined offsets | posting extent/peak W4→W10 | max RSS KiB W4→W10 | sampled Pss_Anon KiB W4→W10 | write bytes W4→W10 | wchar | work du MB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 GiB/lane | 458.43 → 530.63 | 335.40 → 394.91 | 228.87 → 276.55 | 106.87 → 74.38 | 120.91 → 201.51 | 12,773,300,016 (same) | 14,174,441,152 → 21,464,075,616 (+51.4%) | 22,556,912 → 22,556,700 | 264,116 → 264,120 | 39,613,952,000 → 38,836,850,688 | 30.218 GB (same) | 0.082 → 0.066 |
| 4 GiB/lane | 327.27 → 315.84 | 177.96 → 164.88 | 72.05 → 63.59 | 33.57 → 21.41 | 38.28 → 41.76 | 4,968,877,554 (same) | 11,885,175,976 → 14,660,864,168 (+23.4%) | 22,418,128 → 22,408,816 | 119,608 → 119,608 | 32,369,647,616 → 33,278,296,064 | 17.286 GB (same) | 0.043 → 0.039 |

Notes and occupancy:

- Both W10 arms ran on a shared 256-CPU host while other lanes/jobs were
  active. W10 recorded load `37.20 41.59 33.85 → 37.82 52.36 44.32` (1 GiB)
  and `37.82 52.36 44.32 → 36.07 46.62 43.95` (4 GiB), versus W4's much lower
  `6–27` load; the 1 GiB arm overlapped the highest load window (up to ~85).
  Therefore the 1 GiB wall/encode regression is not a controlled hardware
  comparison. The 4 GiB arm improved route wall and total wall despite higher
  load; decode time fell 30%/36% in the two arms.
- Reported credit peaks were 39.5 MB (1 GiB, max wave 150 nodes) and 7.1 MB
  (4 GiB, max wave 27 nodes), well below the 1 GiB/4 GiB grants. Encoder jobs
  are fixed-pool batches capped by the same credit; no unbounded fan-out is
  instantiated.
- The large posting-extent/peak increase is a real prototype finding: wave
  allocation places all split children before releasing any wave parent, so
  peak live scratch includes the whole wave frontier (unlike DFS's one-path
  reuse). It is file-backed scratch (RSS peaks unchanged, retained work `du`
  ≈ 0), but it is not bounded by the memory credit and is the main memory/disk
  risk for larger rungs. See `NEXT_STEP.md` for a fixed allocation-window fix.
- `PFP_POSTING_NOTE` remains diagnostic as before; `posting_cap` is not a hard
  disk admission policy in either path.

## 5. Tests run

| command | result |
|---|---|
| `python3 -B xsa/tests/parallel_route_refine.py /tmp/w10-xsa-gated --default-xsa /tmp/w10-xsa-default …` | pass: 12 arms, 11 checks: determinism pool 1/2/4/8/16, budget credit 262,144, refusals credit 1024 / pool 0 / invalid credit, fallback at 1 GiB, compile-gate-off default binary; plan bytes and logical fields exact |
| `python3 -B xsa/tests/range_fragment.py /tmp/w10-xsa-gated --groups 16 --workers 16 --lanes 16 --target 1000000 --grant 209715200 --cap 209715200 …` with `PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_POOL=8` | pass exact 100 MB pin `ee8d83b1…`, 28 refusals, 16/16 contexts, one Route build, parallel path active |
| `python3 -B xsa/tests/range_fragment.py /tmp/w10-xsa-gated --raw rolling-build-1g/raw --map rolling-build-1g/map --columns d1g/columns --groups 142 --workers 64 --lanes 64 --target 10000006 --grant 1073741824 --cap 1073741824 --expected-sha 5aa10bac… --expected-size 846903896 …` with gate on | pass exact 1 GB pin `5aa10bac…`, 28 refusals, 142/142 contexts, one Route build, parallel path active |
| `PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_POOL=64 taskset -c 0-63 python3 -B gates/pfp_plan_ladder.py … --grants 1G,4G` | pass; both arms rc=0; plan files byte-identical to W4 |
| `python3 -B xsa/tests/plan_accounting.py` on gated and default binaries | pass both (`jobs=137 ranges=16 final_bands=137 max_depth=13`) |
| `python3 -B xsa/tests/finite_route64_multiword.py` with gate off and gate on | pass both pins `f421e0c3…`, `166c1583…` |
| `python3 -B xsa/tests/build_pfp.py /tmp/w10-xsa-gated` | pass |
| standalone `finite_route64_test.cpp` | pass (`FR_TEST_OK`, `PFP_POSTING_SPILL` preserved) |
| `g++ -std=c++20 -O2 -fopenmp -DPFP_PARALLEL_ROUTE_REFINE -c xsa/runtime/rolling/finite_route64.cpp` and `-DPFP_PARALLEL_ROUTE_REFINE -c xsa/runtime/pfp/range_native.cpp` | compile clean |
| `lake build RouteCapacity` / `lake env lean RouteCapacity.lean` | pass; no `sorry`, only `[propext, Classical.choice, Quot.sound]` (credit_task_bound uses `[propext]`) |

`lean-credit.txt` records the axioms. `lean/RouteCapacity.lean` now also
proves `credit_task_bound` (`tasks * unit <= credit -> tasks <= credit / unit`
for `0 < unit`) and `credit_refuses_below_unit` (credit below one unit admits
no positive task count), matching the two explicit refusal cases. No duplicate
of the grid/chi Lean lanes; no Mathlib/sorry/new axioms.

## 6. Findings and limits

- **Exact parallel prefix work is safe and deterministic:** same bands,
  postings, counters, plan bytes and full container pins on 100 MB and 1 GB;
  same plan bytes as W4 on 10 GB 1/4 GiB; independent of pool size (1–64) and
  credit cap.
- **Decode/classification parallelizes across independent prefixes** (10 GB
  decode 106.9→74.4 s at 1 GiB, 33.6→21.4 s at 4 GiB), but this prototype
  does not remove the deep single-chain dependency: a wave with one heavy
  prefix still uses stripe parallelism only.
- **Encode did not improve** (1 GiB +67%, 4 GiB +9%, confounded by host load
  and larger scratch extents). Wave-level batching reorders stripes across
  parents; it does not add I/O parallelism beyond the fixed pool and writes the
  same cumulative payload (`wchar` identical).
- **Posting extent/peak rises** with wave width (+51% at 1 GiB, +23% at
  4 GiB) because split destinations for the whole wave are allocated before
  parent extents are released. This is the main prototype limitation; the fix
  is a deterministic fixed-size allocation/encode/release window per wave
  (independent of pool/credit so extents stay deterministic) or a paged
  preassigned extent directory.
- **Resident memfd fallback** is required to preserve `posting_ram`-based
  `slots` plan parity; parallel execution currently requires resident-inactive
  postings (`root wire > resident_limit`). A bounded spill barrier or
  compaction could lift this later.
- **No multiway/first-divergence partitioning** was implemented; the existing
  one-digit-per-pass tree, band boundaries and `add_prefix` packing are kept
  exact. No one-day or Pile performance claim is made.

## 7. Next step

See `NEXT_STEP.md` for the explicit multiway/first-divergence bounded
partitioning algorithm and the fixed-window extent fix. Recommended immediate
follow-up: (1) fixed allocation window to remove the posting-peak regression,
(2) bounded first-divergence lookahead for heavy parents, (3) paged immutable
plan/directory and bounded active window, then re-run matched 10 GB/100 GB
arms.
