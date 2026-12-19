# Boundary-fragment range-native executor (default `xsa build` route)

The compiled boundary-fragment range-native executor is the **unconditional
default and only production construction route** for the ordinary single-stream
build.  The W47 fast stack is compiled in and active with no environment gate:
one-expansion grid/chi path, compressed chi chunks, parallel Route refine with
lookahead default L=128 (G=3, bins=513; bounded explicit tuning controls only)
including W48 encode read staging, W49 bounded Wires|Run overlap and parallel
grid certificate (active by default on the all-oversize regime), paged Route
directory/construction, and W46 wide-lane accounting (adaptive
frontier/page/work, pool=team).  Stale disable/invalid env values are refused
by name; fused W40-W43 env prototypes remain OFF/refused as a wide-policy
conflict.

```
xsa build RAW --docs-map MAP -T SCRATCH -o INDEX
xsa build --pfp RAW --docs-map MAP -T SCRATCH -o INDEX   # compatibility alias
```

No environment gate or hidden flag is required; `--pfp` is accepted for
compatibility and both spellings run the same route.  It is not a second public
command: the front door is `xsa build`, and the compiled helper is an internal
bundle stage.

## Default geometry and compatibility boundaries

For an ordinary default build the coordinator computes the range geometry from
the corpus size and the requested workers/memory:

- `groups = clamp(n / 6_250_000, 1, 512)`: the validated 100 MB default shape
  is 16 requested ranges and corpora of 3.2 GB or more select 512; the helper
  still clamps the count to the Route job count.  Finer ranges keep the range
  work-item tail small under the lane batch schedule and let one range's
  ordered descriptor slots fit a lane arena for the retained single-sort
  schedule.  The requested count is an upper bound: the helper clamps it to
  the Route job count and records the actual count in the journal (`ranges`);
  the coordinator adopts that count.  A tiny corpus therefore gets a one-range
  plan rather than an invalid request.
- `lanes = min(groups, workers, min(CPU affinity, 256))`; without an explicit
  `-j`, `workers = clamp(max(4, groups), 1, min(CPU affinity, 256))`.  Small
  archives stay small (`groups=1`, `workers<=4`, `lanes=1`); 100 MB on this
  host is 16/16/16, 1 GB is 160/160/160, and W47's 100 GB on 256 vCPUs is
  512/256/256.  An explicit `-j N` sets the worker team and lane width together
  (still bounded by the range count and `min(affinity, 256)`).
  `grant = min(-m or three quarters of the box grant, 1 GiB)` is a fixed
  per-lane budget, not a corpus-scaled quantity.  The pool budget is
  `lanes x grant` (at most 256 GiB under the min(affinity,256)-lane/1 GiB
  policy) and is reported by `RANGE_NATIVE_POOL`.  The lane series in
  `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/m5-lane-series/`
  shows 2.5x at 1 GB and 4.2x at 10 GB for L=64 versus the M4 default while
  the per-lane budget and uninitialized-slot memory bound are unchanged.
- `target = clamp((n + 1) / 100, 1 MiB, 100,000,000)`: about a hundred ordered
  Route jobs per corpus at small/mid sizes, with a floor that keeps small or
  repetitive corpora out of unary route refinement.  The helper clamps the
  **effective** Route target to `3/4` of its computed preliminary slot
  capacity (`RANGE_NATIVE_PLAN_CAPACITY`) so a band always fits a lane arena
  and `Planner::build` takes its fit-only path.  The 100,000,000 request
  ceiling is the W47 100 GB request; on that corpus the capacity clamp chooses
  the real target (16,579,293 in the W47 gate), avoiding deep multiword Route
  refinement.  This is deterministic and has no legacy raw fallback.

### Fixed lane budget and bounded capacity (M4)

`Emit::RowsFloor` is the explicit per-lane budget: fixed controls + the two
`Slot` arrays + a bounded per-lane `Marks` rank window
(`Marks::bytes(min(m, slots))`, not `bytes(m)`) + an explicit 8 MiB
`LANE_MARGIN` + tile controls.  `RANGE_NATIVE_LANE_BUDGET` reports each
component, `RANGE_NATIVE_CAPACITY` reports the post-fit lane geometry, and
`RANGE_NATIVE_POOL` reports the whole lane pool.  Slot storage is raw
uninitialized memory until `order()` fills a live job prefix, so peak RSS
tracks live slots rather than every page of the fixed grant.

`Marks` is lazy and windowed: `exact_windows` allocates at most one
slot-capacity rank window, small ties keep their 16-entry merge, and wide ties
use a k-way heap bounded by the job's descriptor count.  No default-route
structure allocates a corpus-proportional per-lane rank bitmap or uncounted
mark scratch.  The default route's file-backed scratch is the private posting
extent (`PFP_RADIX posting_extent`, `RANGE_NATIVE_POOL posting_extent`) plus
the bounded Marks window and the journaled range artifacts; no rows, sideband,
transport, runs, or descriptor spool is created.

The retained schedule still uses `slot_cap = plan_slots`.  Ranges whose
descriptor load fits a lane arena are packed into prefix batches bounded by
aggregate lane capacity; ranges above `slot_cap` (for example at 100 GB with
the fixed 512-range/64-lane/1 GiB default geometry, where a range averages
~178M descriptors against ~18M slots) are scanned in the same parallel lane
pool, never the control thread, and are replayed by the parallel two-pass
`run` stage.  `RANGE_FRAG_RETAIN` records `retained_ranges`, `nonretained_ranges`,
`oversize_batches`, `slot_cap`, `total_slot_capacity` and replay work.  Cost
dispatch uses `rows + descriptors`.  A non-exact band still over slot capacity
is bounded by `Planner::REFINE_PASSES=2`: it refuses with numbers
(`PFP_PLAN_REFINE_REFUSED`) instead of a single-core refinement tail.

One-range plans are supported: the per-range fragment child always runs as a
group writer (its own chi fragment and carry-out), and final assembly folds the
single context tail and fragment into the same canonical container.  Small
builds take the same default route, with no data-shape change.

Explicit non-default options select the legacy row pipe instead; no explicit
control is silently ignored:

| control | route |
|---|---|
| `--pfp` (ordinary `RAW --docs-map MAP` command) | default range-native |
| `--vocab=buckets`, `--naming=hash-split` | default range-native (front stages only) |
| any explicit `--shards N` (including `1`; `-K`/`--bands`), `--range-summaries` | refused by name for raw builds (legacy row/shard pipe retired) |
| `--scanners K`, `--consumers C` | refused by name for raw builds (legacy row pipe retired) |
| `--naming=typed`, `--typed-scratch` | refused by name for raw builds |
| explicit `XSA_M20_LOOKUPS` (`direct`/`profile`/`bucket`/`carry`/`sideband`) | refused by name for raw builds |
| `--agc`, `--dataset`, `--input FILE|DIR` | compatibility adapter routes, unchanged; they materialize a dataset and are not a selectable raw build type |
| `XSA_BUILD_RANGE_FRAGMENTS=0` | removed; a stale value cannot switch the raw build off the fast stack |

The legacy raw/row-pipe product route is retired: only the non-raw
compatibility adapters keep the row path, and no raw selector silently switches
to it.  The legacy construction chain is reachable only when explicitly
selected via the old internal/legacy entry points (`--tape`, `--bin`,
`--selftest`, or the old `--input PATH --scratch DIR` spelling without `-o`).
The internal column-mode entry
`xsa build --pfp ... --range-native-internal COLUMNS --range-native-work WORK
--range-native-fragments ...` remains available only for isolated column gates
and journal tests; it is not in the public help and is not needed by an
ordinary build.

## Journal and artifacts

Work lives in `WORK/range-fragment/` (under the ordinary build's
`SCRATCH/.xsa-pfp-*/range-fragment-work/`):

- `range-plan.txt` — range cuts chosen from coarse Route job edges (no row scan
  for boundary planning; descriptor-only seam spans are scanned in parallel).
- `wires/local.G`, `carries/carry.G`, `carries/full.G` — per-range parallel
  local Wires summaries, compact carries and production GroupCarry state.
- `ranges.txt` — final range plan with fresh/continued boundaries.
- `fragments/frag.G` — canonical m1/m11/m12/m13 boundary fragments.
- `full/range.G/{chi,tail,chi-carry}` — chi witness fragment, context tail
  and incoming chi carry for each range (plus the private writer's
  `writer-carry`; no `group` container).  The range-native helper writer child
  runs the private exact chi-only path (`--from-rows ... --chi-only` under
  `XSA_PFP_FRAGMENT_WRITER=1`): the same `RunScanner`/`SweepImpl`, carry-in/out,
  continued/fresh closure, final finish, row/histogram checks and `chi`
  witness sink, but it constructs no m1/m11/m12/m13 member and writes no local
  m1/m5 group container.  The public/legacy `xsa_finish --from-rows` writer is
  unchanged and still writes the full group container; range-native journals
  record and verify only the chi-only outputs.  The private range tail
  (`xsa-range-tail-v2`): magic `XSAFRGT2`, the range's m20 partial, then the
  shared document-map identity (document count, text length and SHA-256 of the
  document-starts sequence).  The full m15 member is encoded once by the fold
  from the shared map instead of being repeated in every range's tail.
- `trailer` — bounded balanced `range-fold --map MAP --text-len N` of the v2
  context tails: it verifies every tail's document-map identity against the
  map, folds the m20 partials, encodes m15 once and writes the final m20/m15
  trailer the assembler streams. The coordinator passes the tail paths in a
  transient `XSAFOLDLIST1` list file (`--tail-list`) rather than argv (the Pile
  band count would exceed `ARG_MAX`) and declares an accumulator credit
  (`--credit`; ordinary builds pass the box/`-m` grant). Resident accumulators
  are spilled to `fold.spill.*` child files under the fold temp directory when
  the credit is exceeded and unlinked as consumed; a merge pair over credit
  refuses by name. Workers remain capped at 16 and the trailer bytes are
  unchanged.
- `journal.json` — format `xsa-range-fragment-v4` identity and SHA-256/size
  records for the plan, Wires, trailer and index stages, with
  `writer_mode: chi-only`, `tail_contract: xsa-range-tail-v2` and a `groups`
  committed count/digest summary.  Legacy `xsa-range-fragment-v1`,
  `xsa-range-fragment-v2` and `xsa-range-fragment-v3` journals (the first
  full-writer schema, the incompatible W3/W2 v2 schemas and the repeated-m15
  v3 schema) are refused as incompatible by name rather than silently adopted.
  Resume also refuses a missing or changed journal `writer_mode` or
  `tail_contract`, and an incompatible tail magic, by name.
- `groups.ndjson` — append-only per-range group record log
  (`xsa-range-fragment-group-log-v1`): each line is `{"g","digest","record"}`
  where the record has `writer_mode: chi-only`, the real outputs (`fragment`,
  `chi`, `tail`, `chi_carry`) and the plan/Wires basis digests.  No `group`
  entry is written; a record that claims one is refused.  Records are appended
  in batches of 32 ranges with one append and `fsync` per batch, and the
  journal's committed count/digest binds the full set; there is no
  per-group JSON array in the journal.
- `index` — published container, verified against the expected pin before
  rename (the outer build journals its own emit receipt around it).

Resume re-hashes every journaled artifact before adoption using a bounded
worker pool (at most 8 threads) for the group files.  A corrupt, truncated,
duplicated, unrecorded or missing group log, and a corrupt, truncated or
missing plan, Wires file, compact/full carry, ranges file, fragment, chi, tail,
chi-carry, trailer or index is refused by name and no producer is run.  An
unjournaled stage may execute; an unjournaled file is never adopted.  Fresh
mode refuses a non-empty `WORK/range-fragment/`.  On a completed outer build
the ordinary build's emit receipt is the durability unit for the published
container; the range-fragment journal remains the refusal/adoption contract
when the outer emit receipt is absent or a column-mode gate is rerun.

## One Route build

The production path starts one long-lived compiled `range_fragment` helper
session; its single `rn::Engine` (View + Route + postings) serves the plan,
Wires and replay stages.  The Rust coordinator keeps journal ownership and
artifact verification: it sends `plan`, `wires` and `run <ids>` commands on the
helper stdin only after the previous stage's journal record is durable, and the
helper reports completion lines on stdout (`logs/stages.stdout` /
`logs/stages.stderr`).  It still verifies every adopted artifact and refuses
corruption before starting the session.  The session logs
`RANGE_FRAG_ROUTE_BUILD builds=1` after its one Route construction.  This
avoids serializing Route state across processes (which would require persisting
the View's scratch mappings and posting payload) while keeping one public
`xsa build` surface, compiled helpers only, bounded RAM, and the existing
journal/adoption semantics.

After the helper exits, the coordinator hashes the per-range group files with
at most 8 worker threads and appends one group-log batch per 32 ranges; it
never rewrites the full JSON journal per group.  `RANGE_FRAG_HELPER_EXIT`
records helper session/exit timing and `RANGE_FRAG_COORDINATOR` records
`helper_exit_s`, `group_hash_wall_s`, `group_hash_workers`,
`group_commit_wall_s`, `group_verify_wall_s`, `journal_writes`/`journal_bytes`
(plus the JSON/group-log split), `fold_wall_s`, `assemble_wall_s`,
`hash_wall_s`, `post_helper_tail_s` and `total_wall_s` (suppressed by
`--range-native-quiet`, which ordinary default builds pass).

The boundary-protocol ranges may cut inside a run and off the m1 1024-run grid;
the fragment assembler rebuilds canonical m1/m11/m12/m13, and the private
chi-only writer child (`--chi-only` with `XSA_PFP_FRAGMENT_WRITER=1`) neither
constructs m1 members nor applies the m1-grid concatenation refusal.  The
legacy full writer keeps the environment opt-out for its own standalone
finisher path.  Public `xsa_finish` and `xsa build` defaults do not set either.

## Context law

The range path uses the exact LCP-delta sideband produced by the production
row emitter.  The per-range sideband travels through a bounded pipe (fd 3;
`XSA_CTX_SIDEBAND_FD`) from a bounded writer queue to `xsa stream-context` in
`XSA_M20_LOOKUPS=sideband` mode; no `sideband.*` regular file is created and
`stream-context` performs zero `text.at` calls.  The range helper sets
`XSA_CTX_TAIL=xsa-range-tail-v2` on its private context children, which
suppresses the legacy 12-bytes/row stdout echo the range pump discards and
emits only the compact tail.  The legacy unset/default mode keeps the row echo
and per-tail m15 bytes unchanged (band and `range-native` routes).  The old
`direct` lookup mode remains available only as a lab comparison
(`BOUNDARY_M20_SIDEBAND` unset).  Every range's `context.stderr` records
`SIDEBAND_TIME` and `text_at_calls=0`.

## Tests

- `python3 xsa/tests/range_fragment.py xsa/target/release/xsa` — exact 100 MB
  column-mode build plus corruption/missing/adoption checks for plan, Wires,
  carries, ranges, fragments, chi/writer-mode, group log and journal version;
  validated resume rewrites neither `journal.json` nor `groups.ndjson`.
- `python3 xsa/tests/range_fragment_cancel.py xsa/target/release/xsa` — killing
  the range helper terminates xsa and reaps every context/writer descendant.
- `python3 xsa/tests/build_pfp.py xsa/target/release/xsa` — ordinary
  `xsa build --pfp` and no-flag default builds, byte determinism, resume,
  refusal and diagnostic checks.

## One-command normal `xsa build` integration

An ordinary command needs no environment gate:

```
xsa build RAW --docs-map MAP -T SCRATCH -o INDEX
```

The workflow lives in `SCRATCH/.xsa-pfp-*/range-fragment-work/range-fragment/`
and emits the canonical container directly; no `rows.*` stage is written.  The
normal emit stage adopts an existing validated journal on resume.  Explicit
column mode remains available for isolated gates, and all public defaults and
existing row behavior are unchanged when legacy is explicitly selected.

Validated one-command 100 MB exact build (fresh scratch, ordinary defaults):
output SHA `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`,
91,598,584 B, byte-identical (`cmp_rc=0`) to the canonical container; 16/16
range contexts `text_at_calls=0`; one Route build; no rows/sideband/transport/
runs files in scratch.  The 1 GB canonical pin is
`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
(846,903,896 B).

## Streaming final assembly (M2)

`assemble-native` streams the final container instead of retaining the
corpus-sized m1 payload/directory, m11/m12/m13 vectors or a merged chi position
array:

- **m1.** Fragments are read sequentially with a bounded buffer and a single
  pass over each file (preserving the fragment FNV check).  Canonical blocks
  are encoded by a bounded fixed-ring block pool and drained strictly in block
  order; payload bytes are appended directly to the streaming m1 member in
  8 MiB batches and only the 16 B/block directory spills to an unlinked temp
  before being copied to its member.
- **m13.** The ingest pass validates and counts every sample in range (global
  run) order and collects only the level-2 table; no per-symbol sample vectors
  or global sorts are retained.  Once the directory header/counts/l2 table is
  written, fragment m13 slices are re-read in parallel and each entry is
  pwritten directly into its final member offset with per-segment CRC
  combination.
- **m11/m12.** Streamed from the journaled fragment m11/m12 slices in range
  order (the grid/order checks are asserted instead of sorting).
- **m5/chi union.** The chi fragments are either sorted in memory (when the raw
  union fits the grant) or into unlinked external chunk runs; a parallel count
  merge computes each position range's distinct count and the starting global
  index/cursor, then a second parallel merge encodes low/high Elias-Fano bit
  slices directly into the preallocated m5 member (byte-boundary partials are
  merged once).  The replay-array temp and the high-bit temp are gone; the
  member CRC is combined from the per-range segment CRCs.
- **context trailer.** The fold trailer is read and written as a streamed file
  region (m20/m15), not loaded whole.
- **CRC/final hash.** `sxi::crc` is slice-by-16 with a `crc_combine` helper for
  parallel segment CRCs (same CRC-32 state); the Rust coordinator hashes the
  output once (the second full-file hash after rename and the duplicate resume
  pin hash are removed).

Assembly instrumentation is emitted in `logs/assemble.stderr`:
`BOUNDARY_CONCAT_PROFILE`, `BOUNDARY_ASSEMBLE_PROFILE`, `CONTAINER_PROFILE`,
`XSA_CHI_UNION_*`, `BOUNDARY_FULL_M5` and `BOUNDARY_FULL_CONTAINER_WRITTEN`;
the coordinator logs `RANGE_FRAG_ASSEMBLE_HASH bytes=… assemble_wall_s=…
hash_wall_s=…` after hashing.  See
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/m2-stream-assembly/`.

## Retained single-sort schedule and exact-chi boundary (M3)

The default range executor no longer sorts every job's descriptor slots twice.
The `wires` command runs one retained schedule: a prefix batch of ranges is
ordered once per job into each lane's existing slot arena (bounded by the
lane's plan slots), the same row expansion feeds the local Wires summary, an
incremental O(K) composer derives the exact carry for each range, and the range
is replayed from those retained ordered slots (no second descriptor gather or
radix sort).  Batch prefixes respect the aggregate lane-arena capacity; a range
whose descriptors exceed one lane arena is left to the ordinary two-pass replay
in the `run` command.  Cost-aware packing dispatches the largest expected
ranges first within a batch.  The `run` command adopts ranges this session
already produced and replays only missing ranges (for example after a resumed
partial group set).

Exact chi remains the fusion blocker: `SweepImpl` emits a witness when a
per-symbol threshold raised at an earlier run boundary is later clamped below
it, so the witness set depends on both the incoming 256-column carry state and
the ordered per-run `(code, head, tail, top-LCP, interior-LCP)` sequence.  The
fragment m1 payload carries only `(code, length)` and the compact range summary
carries only the state transition, so neither can reconstruct chi; replaying
chi from compact run records at 10 GB would be a 3.47B-record run spool, which
the no-row-spool law forbids.  The range worker therefore still expands rows a
second time for chi/fragment/context, but never re-sorts the descriptor slots
and never writes a row/sideband/transport/runs file.  The proof probe is in
`range_fragment selftest` (`BOUNDARY_CHI_CARRY_PROBE`) and the M3 receipt under
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/m3-single-pass/`.

The finer 297-range 10 GB geometry also exposed a pre-existing boundary
interior omission in `merge_local_runs`: the continued run's first local row
LCP (`b.top`) must join `interior` (as the writer's `RunScanner` does).
Fixing it restores exact chi parity (`duplicates=0`, raw=distinct
2,676,925,006 on the 10 GB pin).

Work counters are emitted in `RANGE_FRAG_WIRES` (`order_calls`, `order_desc`,
`expand_rows`, `order_s`, `expand_s`) and `RANGE_FRAG_RETAIN`
(`retained_ranges`, `nonretained_ranges`, `replayed`, `replay_order_calls`,
`replay_order_desc`, `replay_expand_s`); `RANGE_FRAG_SCAN`/`RANGE_FRAG_RANGE`
record each range's end time and wall for occupancy/tail accounting.

## Bounded capacity and lane memory (M4)

The default geometry stays the fixed M3 shape (`groups <= 512`,
`lanes <= 16`, `grant <= 1 GiB` per lane) with an explicit requested target
ceiling of 256 MiB; the helper clamps the effective target to `3/4` of the lane
slot capacity.  The requested ceiling is only an upper bound (capacity chooses
the real target on large corpora), so dense buckets just above the old 10 MiB
ceiling no longer trigger deep multiword Route refinement.  Three changes
remove the M3/default capacity cliffs without adding a spool or a new public
surface:

- `Marks` is lazy and windowed (`exact_windows` at most `min(m, slots)` bits;
  wide ties use a k-way descriptor merge).  `RowsFloor` charges the bounded
  window and an explicit 8 MiB per-lane margin; slot arenas are uninitialized
  until filled, so RSS is live-slot proportional.
- The helper clamps the effective Route target to `3/4` of preliminary slot
  capacity before `Route::build` (request ceiling 256 MiB), keeping
  `Planner::build` on its fit-only path (`RANGE_NATIVE_PLAN_REFINE scans=0`)
  and avoiding deep multiword Route refinement just above an artificial 10 MiB
  ceiling.  Any remaining over-capacity non-exact band has a bounded
  `REFINE_PASSES=2` guard that refuses with numbers.
- Oversized ranges are scanned in parallel on the lane pool (no control-thread
  serial fallback) and replayed by the parallel two-pass `run` path; fitting
  ranges keep the retained single-sort schedule.  The plan and retain logs
  expose capacity, oversized ranges, batches and slots.

Measurements and the memory/disk audit are in
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/m4-capacity/`.
