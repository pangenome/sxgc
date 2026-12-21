# W112 — prep residual Phase A / writeback / parse / lift / finalize optimization (ordinary default byte path)

Base: `main` `f222a76eeca49e3c49e1a25c5ba5ee250817801e` ("receipt: W111
merged-main pins exact; update roadmap and start prep residual lane"). Context
read before profiling: `ONE_DAY_PLAN.md`, `docs/one-day-roadmap.md`, the W109
actual prep breakdown (`one-day-combined-100g-w109`), the W106 prep/vocab
receipt, and the W110/W111 receipts. Isolated
worktree; one writer; **no push/merge**. Scope was the ordinary default byte
`xsa build` prep stages only: no token/XSTK2/A10/A10-plan edits, no hidden flags
or env opt-ins, no alternate product path, no guard evasion, no 100 GB run, no
Pile/serving/scale work. Every build and arm ran under `env -i` with no
`XSA_BUILD_*`, no `PFP_*` and no `ONE_EXPANSION_*` variables; every
ordinary-default arm was the unflagged command `xsa build RAW --docs-map MAP -T
SCRATCH -o OUT` (`-v` only to record the per-stage lines; no `--pfp`, no
`-m`/`-j`, no internal range flags, no `--expected-sha`/`--expected-size`). All
changes are unconditional default-path work; exact byte pins, compact columns,
plans, ranges, trailers and every per-range artifact are preserved.

## 0. Result in one paragraph

A temporary profile of the ordinary-default 10 GB prep (`logs/profile/`) and
the W109 full 100 GB prep ledger (1,379.6 s = parse columns 391.6 + id/lift
inverse 364.3 with lift 293.0 + vocab 518.3 + post-vocab finalize 105.5) found
five bounded default-path residuals: (1) **serial coordinator digests** — the
raw-input SHA-256 ran before the parse child (95 s at 100 GB; 9.5 s at 10 GB),
the composite `rank` receipt re-hashed the inverse the level receipt had just
hashed (12 s at 100 GB), and the 118 GB vocab digest ran after the child's
`fdatasync` instead of beside it; (2) **serial Phase A** in the bucket vocab
writer (8.2 s of 31.0 s at 10 GB; ~72 s at 100 GB) while the whole team waited;
(3) **serial ID-level packed decode** in `pfp_parse ids` (2.46 s of 3.71 s at
10 GB), and the child `fdatasync` (10.5 s at 10 GB) sitting alone at the end of
the vocab stage; (4) **lift zero-fill**: `std::vector<IdPage>(ip)` +
`std::vector<Item>(slots)` value-initialized 10.13 GB at 10 GB (4.97 s wall
serial; ~50 s at 100 GB) before any work; (5) **lift route / wave geometry**:
the posting route was a single-core 3.07 B-offset loop (6.9 s of 22.4 s
internal at 10 GB; 79.4 s at 100 GB), and the 67-range/3-wave layout left a
3-range last wave whose expand ran on 3 lanes for 1.9 s (44.5 s at 100 GB)
while 29 lanes idled. W112 implements exact bounded reductions for all five in
the default path: **parallel chunked Phase A** (exact chunk prefix offsets +
disjoint offset writes + per-chunk-per-source request runs, priced in the
existing stream/extent budget), **raw-input digest overlap with the parse
child**, **vocab sync overlapped with the receipt digest** (durability still
completes before the receipt is appended), **fresh-receipt digest reuse** for
the composite rank receipt, **parallel ID packed decode**, **default-initialized
(after first-use-written) lift slab/arena**, **parallel exact disjoint-extent route**,
and **balanced lift ranges/waves** (67 ranges/3 waves → 32 ranges/1 wave,
`shared_groups` 608,619 exact). **Measured paired on this shared host**
(load recorded per arm): ordinary-default prep `raw-to-prepared` **100 MB
0.793 → 0.621 s (0.783×, −21.7%)**, **1 GB 6.793 → 5.187 s (0.764×, −23.6%)**,
**10 GB 78.481 → 56.793 s (0.724×, −27.6%)**; exact pins `ee8d83b1…` (100 MB),
`5aa10bac…` (1 GB), `5f133df3…` (10 GB) with external `cmp_rc=0`, and identical
columns, plan, ranges and trailer at every scale (`84dab417…`/`2cafff0f…`/
`a25d7b66…`). Paired 10 GB fresh-column prep benches: id-parse **4.13 → 1.87 s
(0.453×)**, vocab-buckets **30.99 → 14.26 s (0.460×, occupancy 7.34 → 19.46
cores)**, lift **23.89 → 12.34 s (0.517×; internal 22.37 → 10.85 s, route
6.92 → 1.73 s, expand 4.30 → 2.14 s, occupancy 7.33 → 17.46 cores)** with the
inverse `861d6002…` byte-identical; the byte parse bench is unchanged within
load noise (21.49 → 19.71 s). Gates/units pass (`DEFAULT_FAST_STACK_GUARD_PASS`,
`pfp_lift`, `pfp_parse`, `pfp_vocab_buckets`, `pfp_hash_split`, `pfp_rows`,
`pfp_row_funnel`, raw-rank view64, direct-summary seam, `build_pfp`,
`build_pfp_resume`, W62 resume/refusal paths); cargo test is `145 passed;
5 failed; 2 ignored` — the same five pre-existing baseline failures as merged
main. Honest 100 GB projection (no 100 GB run): prep **~950–996 s
(0.689–0.722×, saving ~384–429 s)**; composed with W111's full-build projection
(~7,700–7,750 s) → full ordinary-default **~7,271–7,366 s**, remaining gap
**~665–760 s** to the 6,606 s one-day budget. One-day is **not** met and not
claimed. Candidate CPU rises modestly on the parallelised stages (more
parallel page faults; vocab +22%, lift +23%) while wall, occupancy and prep
wall fall; a progressive `sync_file_range(SYNC_FILE_RANGE_WRITE)` writeback
overlap experiment was measured and **rejected** (§1.4).

## 1. Profiling the ordinary-default prep path

The base profile used temporary uncommitted copies of `runtime/pfp` with
`omp_get_wtime()`/`getrusage` timers and prints (`/tmp/w112/runtime_prof`;
**not** in the diff). Raw logs are `logs/profile/`. All stage timings are
shared-host observations with pre/post load recorded in the paired logs.

### 1.1 1 GB / 10 GB ordinary-default prep phase lines (base, `-v`)

100 MB base: parse 0.243, parse P1 0.050, rank P1 0.056, vocab 0.191 s;
`raw-to-prepared` 0.793 s.
1 GB base: parse 1.957, parse P1 0.423, rank P1 0.417, vocab 1.681 s;
`raw-to-prepared` 6.793 s.
10 GB base: parse 20.867, parse P1 3.892, rank P1 4.059, vocab 29.803 s;
`raw-to-prepared` 78.481 s. The unphased remainder (coordinator digests and
stage boundaries) is 19.86 s: raw-input SHA (~9.5 s) + vocab SHA-256 over
12.88 GB (~11–12 s) minus the level-receipt digest reuse (W90 already reuses
`receipt_output_sha` for inputs; the composite `rank` receipt still re-hashed
the inverse the `leaf`/`lift` receipt had just hashed).

At 100 GB (W109, base `2afa6a89`): prep 1,379.624 s = parse_columns 391.574
(internal `PFP_PARSE` phases scan 69.31 + root 40.26 + radix 44.15 + gather
78.18 + name 64.93 = 296.83; raw digest and stage boundary ~94.7),
id_lift_inverse 364.261 (`PFP_LIFT_TIME` 293.005 = view 8.48 + count 9.83 +
route 79.356 + sort 108.039 [including ~52 s slab/arena zero-fill] + expand
81.132 [18.4 + 18.3 + **44.5 on 3 lanes**] + finish 6.167; plus parse-output
digest ~18, ID parse, composite inverse digest ~12), vocab 518.304, finalize
105.485.

### 1.2 Base 10 GB stage internals (temporary instrumentation)

| stage | instrumented split (base) |
|---|---|
| byte parse (10 GB, fresh dir) | 26.20 s wall; phases scan 6.15, root 6.51, radix 1.42, gather 3.39, name 3.35 = 20.83; process/scratch/reserve ~5.4 |
| id-parse (`parse.u64` 1.27 GB) | 3.71 s wall; **serial packed decode 2.464 s**; phases scan 0.257 + root 0.202 + radix 0.152 + gather 0.057 + name 0.099 |
| bucket vocab (10 GB, grant 650 GB) | 48.5 s wall at load 36–56; starts 2.451; **Phase A (serial offsets + request spool) 8.213** (k=234,472,723; request spool 5.63 GB, offsets 1.87 GB); Phase B (32 groups: sort + gather 12.88 GB) 24.995; munmap/post 0.858; **fdatasync 10.487** (the same output alone measured 3.5–5.4 s in isolation; the stage's 5.6 GB request spool + offsets are also dirty in the page cache) |
| lift (10 GB bench, cols from W106, mem 64 GB) | wall 21.93 s / internal 20.589 + **alloc 4.968**; view 0.826, count 0.840, **route 6.368 serial**, sort 8.039 (incl. ~4.6 s zero-fill; wave 2+3 sort only 1.61/0.07), expand 3.915 (1.02 + 1.03 + **1.90 on 3 lanes**), finish 0.602; ranges 67 (waves 32+32+3); slab 2.55 GB + arena 7.58 GB zero-filled by value-initialization |
| coordinator digests (10 GB) | raw SHA-256 over 10 GB ≈ 9.5 s before the parse child; vocab SHA-256 over 12.88 GB ≈ 11–12 s after the child; level/rank receipts re-hash the 1.27 GB inverse twice |

### 1.3 Why each item is bounded and exact

* Bucket Phase A: chunk sums of `width+overlap` are exact integer sums; the
  global offset of type `i` is its chunk prefix plus the intra-chunk prefix.
  Requests are an unordered *set* per source range that Phase B sorts by `p`
  (positions are unique on valid input; the seam check compares exact min/max),
  so per-chunk-per-source runs concatenated and sorted are the same sorted run
  as one spool. `first_pos`/`last_pos` reductions mirror the serial
  `min`/`max` update in ascending ID/chunk order (ties resolve to the latest ID,
  as serial does). Offset writes are disjoint byte extents (`8*id`), so the
  file is byte-identical.
* Storage: each live stream keeps its existing 4096 B control charge and the
  buffer block is `min(1 MiB, memory/4 / streams)` with
  `streams = chunks*sources + (direct ? 0 : groups*targets)`; `chunks` is capped
  so `streams <= max_streams`, which is the existing fd/memory pricing. At
  10 GB/100 GB production shapes `block` stays 1 MiB and the added spool
  buffers are ≤ 992 MiB (worker×source-proportional, **not** corpus-proportional;
  sample `PFP_VOCAB_BUCKETS` lines are identical in every deterministic field
  including `block=1048576`).
* Raw digest overlap: the receipt is built only after joining the thread; the
  same `sha256_file` function and bytes are hashed; resuming with a stored
  parse receipt still hashes before `adopt` (unchanged refusal order).
* Vocab sync: the child no longer calls `fdatasync`; the coordinator opens the
  written file read-only, runs `sync_data()` on one thread while hashing it on
  the other, joins both, and appends the vocab receipt only afterwards. The
  durability point is unchanged relative to the durable receipt (a kill before
  the append leaves the same `RESUME_REUSE_REFUSED ... field=no_receipt`
  contract as before). `sync_data` on a read-only fd of the same inode was
  verified to flush another process's dirty `MAP_SHARED` pages.
* Rank digest reuse: `rank_tape` returns the exact `(sha, bytes)` from the
  `leaf.N`/`lift.N` receipt it just built for the same path in the same
  invocation; the composite `rank` receipt is built from that freshly proved
  digest. Adopted receipts return `None` and still re-hash from disk.
* Lift zero-fill: `new IdPage[ip]` default-initializes only the page keys
  (every value slot is written once by `set()` before `finish()` reads it);
  `new Item[slots]` is uninitialized and written before each sort/merge/expand.
* Parallel route: lanes own contiguous ID slices (`cuts`, unchanged) and each
  `(lane, range)` extent is the exact prefix of earlier lanes' counts; ranges
  are cell groups in ascending first-token order, so lane order = ID order =
  the serial posting order. Per-lane range cursors assert exact fill before
  return; `post.size()==wire` and `routed==extent` still hold.
* Balanced ranges: both parts of an equality group share the same first token
  and therefore the same cell, and ranges never split a cell, so any
  cell-boundary range partition yields the same global sorted order and the
  same `shared_groups` count. Each range is ≥ `goal` and ≤ `slots`, so the
  range count is ≤ `want` and every production wave expands one range per lane.
* `route_buf = min(64 MiB, memory/16)` prices the per-lane per-range posting
  buffers; the existing conservative `Batch` pricing is kept, so the array
  bound only grows by ≤ 64 MiB and the grant checks stay honest.

### 1.4 Rejected experiment

Progressive writeback via `sync_file_range(out.fd, 0, 0, SYNC_FILE_RANGE_WRITE)`
from a helper thread during the direct-target gather (every 250 ms) was
implemented and measured on the 10 GB vocab bench: on this kernel the call
waits for writeback, and because the 32 lanes scatter words across the whole
target randomly, flushing partial 4 KB pages caused repeated writeback of the
same pages (10 GB wall 45.3 s; phase B 24.73 s unchanged, writeback join 8.55 s
and residual `fdatasync` 7.08 s versus 10.49 s alone). The variant was reverted;
the retained overlap instead syncs the completed file concurrently with the
coordinator's vocab digest, which cannot re-dirty a page.

## 2. Changes (source diff: 5 files, +283/-93)

All edits are in the ordinary default byte prep path. No flag, env switch,
alternate builder, wire format, compact header, journal/receipt format, option,
grant, target, default geometry or product path is added; no
corpus-proportional RAM is allocated; the same algorithms and exact byte
semantics are kept.

| file | change |
|---|---|
| `xsa/runtime/pfp/parse.cpp` | Parallelizes the ID-level packed tape decode with the existing worker team (exact same width/`check`, `make_unique_for_overwrite` storage). Removes the resident vocab writer's `fdatasync` (the receipt boundary now syncs, §1.3). |
| `xsa/runtime/pfp/pages.hpp` | `Scatter` owns its `IdPage` slab as a default-initialized `std::unique_ptr<IdPage[]>` with an explicit page count instead of a zero-filling `std::vector<IdPage>(ip)`; same `set`/`finish` bytes, no zero-fill. |
| `xsa/runtime/pfp/vocab_buckets.hpp` | Parallel chunked Phase A: pass 1 per-chunk validations/payload sums and source counts; exact global offset prefix; pass 2 writes each chunk's disjoint offsets slice and per-chunk-per-source request runs (lazily opened, priced in `streams` and `block`); exact seam validation from per-chunk min/max; Phase B concatenates the chunk runs for a source into the same sorted array. Removes the bucket writer's `fdatasync`. |
| `xsa/runtime/pfp/lift.cpp` | (a) `new IdPage[ip]` + `new Item[slots]` default-initialized storage instead of zero-filling vectors; (b) parallel posting route with per-lane/per-range buffers and exact disjoint extents (`route_buf = min(64 MiB, memory/16)` priced); (c) `offsets_range` visitor parameter renamed `token` (it already binned by the destination token); (d) balanced ranges: goal `ceildiv(owned, waves*workers)` capped at `slots`, turning 67 ranges / 3 waves into 32 ranges / 1 wave at 10 GB (and 100 GB shape). |
| `xsa/src/build_pfp.rs` | (a) Fresh ordinary parse hashes the raw input on a private thread while the parse stage runs, joins before building the receipt (errors detach and propagate); (b) `rank_tape` returns the fresh `leaf`/`lift` output digest and the composite `rank` / `rank.N` receipt reuses it instead of re-hashing; (c) the ordinary vocab receipt syncs the file on a thread concurrently with the SHA-256 and joins both before appending the receipt. |

## 3. Paired measurements (shared host; load recorded per arm)

All pairs ran sequentially with the same inputs and binaries. Pins, hashes,
columns, plans and counters are deterministic; wall/CPU are shared-host
observations under heavy variable load (host load 50–260 during the pairs), not
a quiet-window claim.

### 3.1 Ordinary-default full `xsa build` pins (`-v`, `taskset 0-255 nice -n 10`)

| fixture | pin / bytes | cmp_rc | columns / plan / ranges / trailer | prep base→cand | prep ratio | wall base→cand | CPU base→cand (user+sys) | max RSS base→cand (KiB) | load before→after |
|---|---|---:|---|---:|---:|---:|---:|---:|---|
| 100 MB | `ee8d83b1…` / 91,598,584 | 0 / 0 | identical (plan `84dab417…`) | 0.793→**0.621 s** | **0.783×** (−21.7%) | 12.67→12.56 s | 148.55→148.41 s | 3,276,204→3,266,616 | base 132.98/133.84/148.79→130.87/133.34/148.38; cand 130.87/133.34/148.38→131.13/133.31/148.14 |
| 1 GB | `5aa10bac…` / 846,903,896 | 0 / 0 | identical (plan `2cafff0f…`) | 6.793→**5.187 s** | **0.764×** (−23.6%) | 67.15→66.28 s | 3,553.21→3,709.95 s | 50,118,852→50,071,108 | base 131.13/133.31/148.14→135.45/134.22/147.45; cand 135.45/134.22/147.45→145.29/137.46/147.67 |
| 10 GB | `5f133df3…` / 7,780,454,408 | 0 / 0 | identical (plan `a25d7b66…`) | 78.481→**56.793 s** | **0.724×** (−27.6%) | 894.32→834.00 s | 76,033.86→75,032.02 s | 232,977,076→232,558,184 | base 143.02/137.12/147.50→161.34/226.93/206.63; cand 151.87/222.75/205.49→85.29/175.12/201.35 |

Column SHA-256 maps (base and candidate identical in each arm) are in
`logs/default/{base,cand}-*/columns.sha256`; plan/ranges/trailer digest files
are beside them. Disk/working set: `du -sb` scratch 100 MB
368,111,488→368,111,493 B, 1 GB 3,549,281,623→3,549,281,664 B, 10 GB
33,710,046,745→33,710,046,647 B (the +5/+41/−98 B are directory-entry
metadata; every column, plan, range and trailer byte is identical). GNU time
FS blocks (1 KiB) inputs/outputs: 100 MB 241,320/1,773,856→220,112/1,749,256;
1 GB 2,237,704/21,001,120→2,201,536/21,001,152; 10 GB
22,016,808/242,966,000→22,017,096/243,410,280 (shared page-cache/writeback
variance). Minor faults at 10 GB rise 240,308,574→248,256,818 (+3.3%, the
parallel first-touch of the lift slab/arena and the priced request runs);
major faults are unchanged (5,076,519→5,075,052). The 10 GB whole wall improved 60 s while the host load moved
from 143→161 (base) to 152→85 (cand); the deterministic evidence for this lane
is the prep stage (`raw-to-prepared`), which fell 21.7 s (27.6%) under the same
command and exact outputs. Whole-run CPU is 0.987× at 10 GB (tail stages
dominate it), while the prep children are: parse cpu 364.5→349.9 s, vocab cpu
226.8→249.3 s (+22 s from parallel page faults/spool buffers; wall −10.9 s,
occupancy 7.61→13.20 cores).

### 3.2 Prep phase deltas (ordinary default, `-v`)

| phase | 100 MB base→cand | 1 GB base→cand | 10 GB base→cand |
|---|---:|---:|---:|
| parse (child) | 0.243→0.239 | 1.957→1.942 | 20.867→19.974 |
| parse P1 (ID parse + decode) | 0.050→**0.025** | 0.423→**0.190** | 3.892→**1.326** (0.341×) |
| rank P1 / leaf | 0.056→0.051 | 0.417→0.417 | 4.059→4.040 |
| vocab | 0.191→**0.150** | 1.681→**1.311** | 29.803→**18.887** (0.634×) |
| coordinator remainder (digests/sync/boundaries) | 0.253→**0.156** | 2.315→**1.327** | 19.860→**12.566** (−7.29 s) |
| **`raw-to-prepared`** | **0.793→0.621** | **6.793→5.187** | **78.481→56.793** |

The 10 GB coordinator remainder drops 7.29 s: the ~9.5 s raw digest is hidden
behind the parse child, the ~1.27 GB inverse is hashed once rather than twice,
and the 12.88 GB vocab sync overlaps the digest (net of the concurrent sync
share). At 100 GB the raw digest (~95 s) and inverse digest (~12 s) are fully
behind work, and the vocab sync share is hidden behind the ~105 s vocab digest.

### 3.3 10 GB fresh-column prep stage benches (32 workers, `taskset 0-63`)

| stage | wall base→cand | ratio | CPU base→cand | avg cores base→cand | max RSS KiB base→cand | load before (side) | exact output |
|---|---:|---:|---:|---:|---:|---|---|
| byte parse (fresh dir) | 21.49→19.71 s | 0.917× (unchanged code; load noise) | 358.27→352.25 s | 16.67→17.87 | 29,153,284→29,161,544 | 69 / 68 | `PFP_PARSE` counters identical; columns identical |
| id-parse (`parse.u64`) | 4.13→**1.87 s** | **0.453×** | 16.62→17.33 s (1.043×) | 4.02→**9.27** | 3,729,416→3,612,672 | 75 / 72 | `level-1/{parse.u64,typemeta,census}` identical |
| vocab-buckets (grant 650 GB) | 30.99→**14.26 s** | **0.460×** | 227.54→277.49 s (1.22×) | 7.34→**19.46** | 29,855,164→30,980,652 | 77 / 72 | `vocab` `1d372751…` identical; every `PFP_VOCAB_BUCKETS` field identical except `source_pages` ±1 (already dynamic) and load |
| lift (mem 64 GB, free 15.2 GB) | 23.89→**12.34 s** | **0.517×** | 175.08→215.47 s (1.23×) | 7.33→**17.46** | 11,622,012→11,495,368 | 74 / 77 | inverse `861d6002…` identical; `shared_groups=608,619`, `counted=routed=ordered=ranks=315,892,924` identical |

Lift internals (`PFP_LIFT_TIME` last line, 10 GB bench):
view 0.892→0.908, count 1.021→1.009, **route 6.918→1.729 (0.250×)**,
sort 8.607→4.461 (base includes ~4.6 s zero-fill; candidate absorbs parallel
first-touch faults), **expand 4.300→2.136 (0.497×; waves 3→1, ranges 67→32,
`expand_lanes_max` 32 with all wave expand teams full)**, finish 0.628→0.603,
**total 22.366→10.846 (0.485×)**. Candidate `getrusage` (`logs/profile/
cand-10g-lift-rusage.log`) attributes the extra system CPU to parallel
anonymous page faults and per-lane posting writes (minflt 410k→3.55M; no major
faults; route sys time falls from the serial pwrite path).

1 GB bench stage pairs: parse 1.89→1.91 s (load 66–70, unchanged), id-parse
0.41→0.19 s (0.463×), rank leaf 0.41→0.41 s, resident vocab 1.70→1.29 s
(0.759×; child sync now at the receipt boundary); all eight column hashes
identical.

Note: the candidate vocab-buckets/vocab stage benches do not include the
child `fdatasync`; in the ordinary build the coordinator runs that sync
concurrently with the vocab digest and joins both before the receipt (§3.1
`raw-to-prepared` is the end-to-end measure).

## 4. Exactness, invariants and scope

* Pins exact at 100 MB/1 GB/10 GB with external `cmp_rc=0`;
  columns (`parse.u64`, `typemeta`, `inverse`, `vocab`, `histogram`), plan,
  ranges and trailer SHA-256 identical base vs candidate at every scale.
* Lift `counted == routed == ordered == ranks == 315,892,924`, `shared_groups`
  608,619, `posting_bytes` 5,054,286,784 and inverse `861d6002…` identical.
* No flags/env opt-ins, no alternate algorithm/product path, no guard evasion,
  no token/XSTK2/A10 edits; `DEFAULT_FAST_STACK_GUARD_PASS` with the same
  markers as merged main.
* No corpus-proportional RAM: the only added allocation is the priced
  `chunks*sources` request-run set (≤ 992 MiB worker×source-proportional at the
  32×32 production shape, or smaller by the `block` divisor under tight grants)
  and `route_buf ≤ 64 MiB`; the lift slab/arena byte sizes are unchanged and
  already in the grant.
* The bucket writer's start/prefix arithmetic was kept in `uint64`; chunk sums
  are checked against `m`/`n` with the same refusal names
  (`vocab reference`, `vocab word extent`, `incomplete vocab references`,
  `overlapping vocab representatives`, `too many representatives in vocab
  source range`).
* Standalone `pfp_parse vocab`/`vocab-buckets` no longer fdatasyncs its output;
  the durable boundary is the coordinator's receipt append (sync and digest
  both complete before the journal line). This is documented as the one
  contract change to the internal stage binary; xsa `build` durability is
  preserved.

## 5. Gates, units and tests

`logs/tests/`: `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1
opt_in=0 compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128
max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000
w48_read_staging=1 w49_wires_run_overlap=1`; `pfp_lift.py` PASS (including
forced buckets, tight grants, refusals and parallel slab); `pfp_parse.py` PASS;
`pfp_vocab_buckets.py` PASS (both writers, duplicates, refusals);
`pfp_hash_split.py` PASS; `pfp_rows.py` PASS; `pfp_row_funnel.py` PASS;
`raw_rank_view64_scatter.py` PASS; `raw_rank_view64_test.py` PASS;
`pfp_direct_summary_seam.py` PASS; `build_pfp.py` (query/document boundaries/
deterministic bytes/error cleanup/resume adoption) PASS; `build_pfp_resume.py`
(delimiter resume without second vocab invocation; recursive resume keeps
journaled inner lift/leaf) PASS. Cargo test: `145 passed; 5 failed; 2 ignored`
with the identical five baseline failures as merged main
(`chain::tests::{finish_as_gb_parses_and_defaults,
skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias,
wit_ram_over_the_memory_cap_is_refused}`,
`build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
`qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`).

## 6. Honest 100 GB projection (no 100 GB run)

Component accounting from the W109 100 GB prep ledger and the measured 10 GB
ratios (not a measured 100 GB gate):

| component | W109 100 GB base | W112 projected | basis |
|---|---:|---:|---|
| parse_columns | 391.574 s | **~298 s** | ~95 s raw SHA hidden behind the ~297 s parse child; parse work unchanged |
| id_lift_inverse | 364.261 s | **~180 s** | ID packed decode 24.6→1.6 s (−23); lift 293.0×0.485→~142 s (−151); composite inverse digest reuse (−12); parse-output digest (~18) and child parse unchanged |
| vocab (child) | 518.304 s | **~370–415 s** | Phase A 0.127× of ~72 s serial (−63 s); child sync removed from this stage and run at the receipt boundary |
| post-vocab finalize | 105.485 s | **~105–107 s** | 118 GB digest ~105 s; vocab sync (40–85 s projection) runs concurrently and is hidden behind it |
| **prep total** | **1,379.624 s** | **~951–996 s (0.689–0.722×; −384 to −429 s)** | |

Composed with W111's full 100 GB projection (~7,700–7,750 s): full ordinary
default **~7,271–7,366 s**, remaining gap to 6,606 s **~665–760 s**. One-day is
**not** met and not claimed; a fresh combined 100 GB gate is required after
merge.

## 7. Residual seams (not changed here)

* Parse `gather_s` (78.2 s at 100 GB) is sequential-order page-gather bound
  (24.4 M page touches, 6.2 M major faults); `name_s` (64.9 s) is tied-group
  sorting (2.48 B tied occurrences, max residual 4.24 M); `root_s` (40.3 s) is
  the 8-lane root scatter (page-generation faults serialize on the inode lock);
  `radix_s` 44.1 s is the MSD sort. None has a bounded exact shortcut in the
  current code shape.
* Vocab `starts` prefix pass over 3.18 B occurrences with a per-occurrence
  `stride_of(id)` lookup (~24 s at 100 GB) still reads the 18.6 GB typemeta
  randomly twice.
* Coordinator digests `typemeta` (18.6 GB, ~17 s, hashed concurrently with the
  smaller `parse.u64`) and `vocab` (118 GB, ~105 s) are still single SHA-256
  streams; only overlapping them further (e.g. producer-stamped digests with a
  file-stamp check) could remove that wall.
* Lift `finish` (6.2 s at 100 GB) and `view` (8.5 s) remain single-threaded;
  the first wave's sort + expand still absorb parallel first-touch faults of
  the 25.5 GB slab and 73.8 GB arena.
* Bucket Phase B sort/gather (the 12.88 GB gather at 10 GB) is unchanged; its
  occupancy is now 19.5 cores of 32 mostly because Phase A no longer holds the
  team idle.

## 8. Files, commands and identity

* `identity/`: clean base build `build-base.log`/`.time` (`version-base.json`
  git `f222a76e` dirty=false source `3ff9cb7a…` bundle `53e270e6…`), candidate
  build `build-cand.log`/`.time` (`version-cand.json` git `f222a76e`
  dirty=true source `5206f0b0…` bundle `ea70dd5d…`), `xsa-{base,cand}.sha256`,
  `bundle-{base,cand}.sha256`, `source-diff.patch` (xsa/ only), `git-head.txt`.
* `logs/default/{base,cand}-{100m,1g,10g}/`: rc, GNU time, index sha/size,
  cmp_rc, load/free/df, stderr/stdout, scratch bytes, `columns.sha256`,
  `plan/ranges/trailer.sha256`.
* `logs/stage10g/`, `logs/stage1g/`: paired fresh-column bench logs + `.time` +
  flat column digest files; `logs/profile/`: base instrumented breakdown logs
  (parse, id-parse decode, vocab Phase A/B/sync, lift alloc) and candidate lift
  `getrusage` trace; `logs/tests/`: unit/gate/resume logs and cargo test log.
* `metrics/metrics.json` (collected by `scripts/build_metrics.py`), `scripts/`
  (`run_default.sh`, `run_stage.sh`, `run_stage_pair.sh`,
  `run_stage_pair_1g.sh`, `collect_default_arm.sh`, `build_metrics.py`,
  `verify_w112.py`). `python3 -B scripts/verify_w112.py` prints
  `W112_VERIFY_PASS`.
* Builds: `env -i PATH=… HOME=… CARGO_TARGET_DIR=… cargo build --release
  --locked --manifest-path xsa/Cargo.toml -p xsa` (base from a clean `f222a76e`
  worktree, candidate from the dirty candidate tree). Inputs: 100 MB
  `real-v10-map100-S4bZm0/inputs/{raw,map}`; 1 GB
  `rolling-build-1g-U4MRhu/in/{raw,map}`; 10 GB `/mnt/nvme2n1/erikg/pf-10gb.txt`
  + `/mnt/nvme2n1/erikg/pilemap100`; references `w105/cand-default-{100m,1g}/out/
  index` and `w111/base-10g/out/index` (pins identical). No 100 GB run; no
  token/XSTK2/A10/Pile/serving/scale claim.
