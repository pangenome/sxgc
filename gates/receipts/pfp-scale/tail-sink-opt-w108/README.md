# W108 — Tail/assembly/post-tail and Wires sink/child-chain optimization (ordinary default byte path)

Base: `main` `a96b70e312edc93bd4bf32f64382bcf616e4312c` ("receipt: W107 merged-main
pins exact; update roadmap and start tail/sink lane"). Isolated worktree; one
writer; **no push/merge**. Scope is the ordinary default byte `xsa build`
tail/assembly/post-tail and the Wires sink/child-tee/GridAccum overhead only: no
token/XSTK2/A10/A10-plan edits, no hidden flags or env opt-ins, no alternate
product path, no guard evasion, no 100 GB run, no Pile/serving/scale work. All
builds and arms used `env -i` with no `XSA_BUILD_*`, no `PFP_*` and no
`ONE_EXPANSION_*` variables. Every change is unconditional default-path work;
exact byte pins, plans, columns, range/context invariants and artifacts are
preserved.

## 0. Result in one paragraph

A temporary thread-local profile of the ordinary-default 1 GB and 10 GB tail
(W92 100 GB ledger: fold 286 s, assembly 361 s, post-helper tail 815 s) found
three serial/duplicated costs plus one bounded pipe-buffer mismatch: (1) the
assembly ingest loop validated 20.7 GB of fragment m13 entries with per-entry
`r.copy` and a per-entry `std::string` error message, and validated every
compressed chi chunk's FNV body checksum serially (`XSA_CHI_UNION_EXTERNAL
generation_s` 10.0 s at 10 GB / 90.9 s at 100 GB); (2) the range-fragment
producer hashed the published 69 GB container with SHA-256 once for its journal
and `build_pfp` then hashed the same inode twice more for the emit receipt and
the publish check (W92 52.75 s + 47.72 s + 49.86 s); (3) standalone `range-fold`
encoded the final accumulator (4.25 GB at 100 GB) to a temporary file, fsynced
it, then re-read and re-decoded it to emit the trailer, and serialized partial
encode and trailer emission; and (4) the job-pipeline `PipelineRangeEmitter`
never called the existing 512 KiB `grow_row_pipe` used by the other row-tee
paths, so its two child pipes stayed at the 64 KiB default. W108 adds a bounded
per-fragment checksum pre-pass and bulk-buffered m13/m11/m12 ingest, parallel
per-fragment chi chunk body validation (bounded by lanes, cap 64), exact reuse of
the range-fragment producer's just-computed container digest via a metadata
stamp (fallback rehash when metadata differs), in-memory/concurrent fold
serialization and trailer emission, and the existing 512 KiB row pipe in the
job-pipeline emitter. Measured on alternating pairs: isolated 10 GB fold
**52.97 → 32.94 s (0.622x)**, 1 GB fold **7.40 → 4.96 s (0.669x)**, trailer
SHA-256 exact; ordinary-default 10 GB assembly **44.21 → 15.20 s (0.344x)**,
fold **48.21 → 32.79 s (0.680x)**, post-helper tail **98.73 → 54.37 s
(0.551x)**, whole wall **914.52 → 864.03 s (0.945x)**, CPU **82,449 →
80,526 s**; 1 GB assembly **4.98 → 2.10 s (0.423x)**, fold **7.65 → 5.16 s
(0.675x)**, post-helper tail **13.38 → 8.09 s (0.605x)**, wall **75.09 → 68.01 s
(0.906x)**; 100 MB all stages improved and the pin is exact. On the 1 GB
job-pipeline arm `pipe_block_s` fell **1042.7 → 510.2** and `sink_s`
**407.1 → 397.1** with identical pin/artifacts (stream wall 19.31 → 19.15 s,
neutral under load 30–116). Exact pins unchanged: 100 MB `ee8d83b1…`/91,598,584 B,
1 GB `5aa10bac…`/846,903,896 B, 10 GB `5f133df3…`/7,780,454,408 B, external
`cmp_rc=0` on every arm; artifact parity 84/84, 714/714, 2,564/2,564 and
2,564/2,564 (job-pipeline arm) byte-identical; all `BALANCED_FOLD` deterministic
fields (including pin `acc_bytes`/`acc_sha256`) identical. Honest 100 GB
projection (no 100 GB run): post-helper tail **≈372–389 s (0.46–0.48x W92
815 s, saving ≈426–443 s)**, full W92+W108 ≈8.11 ks; composed with merged
W105/W106/W107 (~7.7–7.9 ks) leaves ≈0.65–0.87 ks above the 6,606 s one-day
budget, so one-day is **not** claimed.

## 1. Profile: where the ordinary-default tail is (1 GB / 10 GB)

Temporary uncommitted instrumentation (removed before the candidate diff) timed
the default 1 GB and 10 GB tail stages and isolated fold phases. The host was
shared and noisy (load 11–220 across arms); stage component ratios and
deterministic counters are the evidence, wall deltas are observed.

### 1.1 Ordinary-default tail stages (base, 10 GB; coordinator + assemble profile)

| component | base 10 GB | base 1 GB | W92 100 GB ledger | note |
|---|---:|---:|---:|---|
| helper Wires+Run session | 722.85 s | 52.61 s | 6,051.07 s | untouched by W108 |
| fold (`RANGE_FOLD` / `BALANCED_FOLD`) | 48.21 s | 7.65 s | 286.41 s | 512 tails; 16 workers; 0 spills |
| assembly (`RANGE_FRAG_ASSEMBLE_PHASES`) | 44.21 s | 4.98 s | 361.14 s | direct m1 adoption |
| — ingest (m11/m12/m13 validation + checksum) | 19.07 s | 2.10 s | 164.04 s | m13 alone 17.01 / 1.74 / 156.47 s |
| — chi chunk validate (`generation_s`) | 9.99 s | 0.90 s | 90.87 s | 38.4 GB compressed chunks at 100 GB, serial |
| — chi count / encode | 4.76 / 6.51 s | 0.61 / 0.67 s | 35.37 / 47.33 s | parallel range workers |
| — m13 entry scatter / finish (fsync) | 1.95 / 1.09 s | 0.40 / 0.14 s | 5.20 / 11.71 s | unchanged by W108 |
| first container SHA-256 (`hash_wall`) | 5.18 s | 0.60 s | 52.75 s | 1.3–1.5 GB/s SHA-256 |
| emit receipt rehash + publish rehash | 5.07 s + ~5 s | ~0.6 s + ~0.6 s | 47.72 + 49.86 s | same inode hashed again twice |
| **post-helper tail** (`post_helper_tail_s`) | **98.73 s** | **13.38 s** | **814.63 s** | includes fold+assembly+hashes |

### 1.2 Isolated fold phase profile (10 GB, candidate before overlap, uncommitted timers)

`m15 0.03 s`; leaf loop `4.40 s` (read 0.38, two SHA-256 0.79, `leaf_slot`
decode/estimate 3.24); reduction merges `12.2 s` across 16 scoped threads;
final `acc.encode()` + SHA-256 `12.1 s` (serial, 693 MB encoded / 2.88 GB heap);
trailer member emission + write/fsync `11.65 s` (serial, 2.88 GB heap → 368 MB).
A rejected experiment (not in the diff) replaced per-batch scoped threads with a
persistent 16-worker pool: 10 GB fold wall was `45.82 s` vs `45.19 s` and
fold RSS rose to 14.0 GB vs 9.8 GB from retained glibc arenas, so it was
reverted. The accepted change overlaps the two independent read-only final
passes (partial encode + member emission) and stops writing/re-reading the
ephemeral accumulator for standalone `range-fold`.

### 1.3 Wires sink / child tee / GridAccum profile (1 GB job-pipeline arm)

W105's 1 GB job-pipeline profile established the remaining Wires seams:
`order_s` 1,637.6 base (W105 base) / 902.1 after W105; `grid_s` 632.7–696.8
thread-s (GridAccum recomputes 165.8 M cmp / 137.8 M seam fallbacks);
`expand_s` 2,153.5–2,070.5 thread-s with `pipe_block` 759–1,106 thread-s;
`sink_s` 470.2–420.7 thread-s; `child_cpu_s` 318–324 s from two child consumers
per active range. Our W108 base arm (already merged W105/W107) measured
`order_s 824.7`, `grid_s 687.9`, `expand_s 1976.7` (`pipe_block_s 1042.7`),
`sink_s 407.1`, `child_cpu_s 323.0`, stream wall 19.31 s. The new bounded change
is the existing 512 KiB row-pipe growth in `PipelineRangeEmitter` (the other two
default row-tee paths already set it; kernel bound 2 × 512 KiB × 32 active
ranges = 32 MiB); it halves producer `pipe_block_s` (1042.7 → 510.2) and shifts
the wait to `drain_wait_s` (96.3 → 147.5) with stream wall 19.31 → 19.15 s
(neutral under rising load 30–116). GridAccum's remaining fallback work needs a
cross-stage key-group marker or a different credit design and was **not**
changed; sink tee bytes/flush ordering are unchanged.

## 2. Changes (source diff: 5 files, +307/-90)

| file | change |
|---|---|
| `xsa/runtime/pfp/range_fragment.cpp` | (a) **Fragment checksum pre-pass**: verify every fragment's exact header-zeroed + payload FNV concurrently across up to `min(lanes, nfrag, 32)` workers with 1 MiB buffers, before the ordered ingest; `FragReader` then verifies coverage and `finish()` keeps the same checksum failure name for the pre-pass. (b) **Bulk ingest**: m11/m12/m13 are copied from the fragment reader in 1 MiB / 96 KiB chunks instead of per 8/24-byte `r.copy`, preserving every check and counter; m13 checks use `if (!cond) throw` so the exact `p + ": …"` message is built only on failure (removing ~5 heap string allocations per m13 entry — 862.9 M entries at 100 GB). (c) **Parallel chi body validation**: chunk-mode `validate_payload()` runs across up to `min(lanes, nfrag, 64)` workers, each with its own `Reader`/fd (no shared cache); the same metadata check and body FNV validation run on the same bytes before the shared-cache readers are built. |
| `xsa/runtime/pfp/job_order_pipeline.hpp` | `PipelineRangeEmitter` calls the existing bounded `grow_row_pipe(chi_writer.in)`/`grow_row_pipe(ctx.in)` (512 KiB) exactly like the other default row-tee paths. |
| `xsa/src/ctx.rs` | `emit_tree` borrows `&[Retained]` instead of consuming the node vector; `FoldAcc::finish()` delegates to a new `FoldAcc::finish_ref(&self)` so the same member bytes can be emitted concurrently with partial serialization. No fold algebra or byte format change. |
| `xsa/src/build_pfp.rs` | (a) `Receipt::build_verified_single_output` reuses the producer's just-computed digest for the emit receipt and the final publish check only while a `FileStamp` (dev/ino/len/mtime/ctime) still matches; otherwise falls back to the unchanged rehash. (b) `finish_balanced_fold` returns the final `FoldAcc`; standalone `range-fold` paths emit the trailer from the in-memory accumulator concurrently with `acc.encode()` + SHA-256 (still printing the pinned `BALANCED_FOLD acc_bytes`/`acc_sha256` and writing the same ledger), and skip writing/re-reading the ephemeral content-addressed accumulator in the temp directory. Persistent band folds keep the durable accumulator path unchanged. |
| `xsa/src/range_fragment.rs` | Returns `PublishedProduct { path, bytes, sha256, FileStamp }` from `internal_build_command_verified` (and from the validated adopt path); `FileStamp` uses dev/ino/len/mtime/ctime so a changed inode/size/time forces a rehash. `internal_build_command` keeps its `io::Result<()>` signature. |

No layout, band, token, posting, plan, journal/tail/chi format, option, default
geometry, grant, target, credit formula, worker cap (`BALANCED_FOLD_WORKERS=16`
preserved), or builder changed. Memory bounds: checksum pre-pass 32 × 1 MiB;
chi validation ≤64 × per-chunk buffer (~150 KiB); ingest buffers 2.1 MiB;
fold overlap transiently holds the trailer member bytes alongside the already
required encoded partial (≈+2.3 GB at 100 GB inside the existing accumulator
credit); row pipes 2 × 512 KiB × 32 active range cap = 32 MiB (already the
other default paths' bound). No corpus-proportional RAM was added.

## 3. Paired measurements (shared host; loadavg recorded per arm)

All arms ran sequentially on the same host/binaries with the same inputs; no
other W108 benchmark ran concurrently. Pins, plans, counters and artifacts are
deterministic; wall/CPU are shared-host observations.

### 3.1 Ordinary default `xsa build RAW --docs-map MAP -T SCRATCH -o OUT -v`

| fixture | arm | wall s | user+sys CPU s | max RSS KiB | load1 before→after | pin / cmp |
|---|---|---:|---:|---:|---|---|
| 100 MB | base | 16.03 | 182.83 | 3,258,488 | 50.0→44.7 | `ee8d83b1…` / — |
| 100 MB | cand | **15.66** (0.977x) | 187.12 | 3,254,468 | 44.7→41.5 | `ee8d83b1…` / cmp 0 |
| 1 GB | base | 75.09 | 3,380.8 | 49,997,276 | 16.7→43.7 | `5aa10bac…` / cmp 0 |
| 1 GB | cand | **68.01** (0.906x) | 3,477.3 | 50,088,256 | 43.7→56.0 | `5aa10bac…` / cmp 0 |
| 10 GB | base | 914.52 | 82,449.5 | 233,003,448 | 39.5→28.2 (5-min peak 87.7) | `5f133df3…` / cmp 0 |
| 10 GB | cand | **864.03** (0.945x) | 80,526.1 | 232,301,748 | 26.7→46.5 (5-min peak 109.7) | `5f133df3…` / cmp 0 |

`cmp` references are the certified W107 pins (`/mnt/nvme1n1/erikg/w107/full/base-*`);
external `cmp_rc=0` for base and candidate at all three scales. Scratch bytes
differ only by log-file lengths (100 MB 368,110,614→368,110,620 B; 1 GB
3,549,275,415→3,549,275,437 B; 10 GB 33,710,024,935→33,710,024,928 B); output
bytes are the exact pins. The 1 GB/10 GB whole-command CPU was higher for the
candidate while load rose during the candidate arm; the deterministic stage
timings and the alternating isolated fold pair (below) are the primary evidence.

### 3.2 Tail stage components (same arms)

| stage | 100 MB base→cand | 1 GB base→cand | 10 GB base→cand |
|---|---:|---:|---:|
| fold (`fold_wall_s`) | 0.857→**0.581** (0.678x) | 7.646→**5.161** (0.675x) | 48.212→**32.788** (0.680x) |
| assembly (`assemble_wall_s`) | 0.785→**0.467** (0.595x) | 4.976→**2.104** (0.423x) | 44.214→**15.204** (0.344x) |
| — ingest (`ingest_s`) | 0.289→**0.035** | 2.101→**0.146** | 19.068→**0.975** |
| — m13 ingest (`ingest_m13_s`) | 0.230→**0.008** | 1.740→**0.070** | 17.008→**0.620** |
| — chi chunk validate (`chi_generate_s`) | 0.077→**0.011** | 0.897→**0.046** | 9.993→**0.241** |
| — chi count / encode | 0.137/0.173→0.132/0.174 | 0.606/0.671→0.621/0.550 | 4.759/6.510→4.411/5.633 |
| `post_helper_tail_s` | 1.757→**1.147** (0.653x) | 13.378→**8.090** (0.605x) | 98.732→**54.367** (0.551x) |
| first container SHA-256 (`hash_wall_s`) | 0.089→0.080 | 0.600→0.676 | 5.178→5.238 |

### 3.3 Alternating isolated fold pairs (same 512/142 tails, trailer cmp)

| fixture | base mean wall | cand mean wall | ratio | trailer SHA-256 | loads |
|---|---:|---:|---:|---|---|
| 10 GB / 512 tails | 52.97 s (51.27, 54.67) | **32.94 s** (30.70, 35.18) | **0.622x** | `7039b9f57c24cc47…` both | 11.7–14.0 |
| 1 GB / 142 tails | 7.40 s (7.39, 7.42) | **4.96 s** (4.75, 5.16) | **0.669x** | `20b8b5ec3feb3e75…` both | not sampled (paired back-to-back) |

Both arms produced byte-identical trailers (`cmp` exact). `BALANCED_FOLD`
deterministic fields are identical base vs candidate at every scale (including
100 MB `acc_sha256 d1f99d6e…`, 1 GB `2fc7bf2d…`, 10 GB `d5f50a52…`, `merges`,
`rows`, `workers_cap=16`, `workers_used`, `resident_peak_bytes`, `spill=0`).

### 3.4 1 GB all-oversize job-pipeline arm (prebuilt exact 1 GB columns)

`xsa build --pfp RAW --docs-map MAP --range-native-internal COLS
--range-native-work W --range-native-fragments --range-native-groups 512
--range-native-workers 256 --range-native-expand-lanes 256
--range-native-target 500000 --range-native-grant 67108864
--range-native-cap 67108864 --range-native-fold-credit 1073741824
--expected-sha 5aa10bac… --expected-size 846903896`

| quantity | base | candidate | ratio |
|---|---:|---:|---:|
| stream wall (`RANGE_FRAG_OVERLAP_PHASES`) | 19.310 s | 19.148 s | 0.992x (load 30→100 / 92→117; noise) |
| `order_s` | 824.71 | 856.99 | 1.039x (unchanged code; load) |
| `grid_s` | 687.90 | 708.12 | 1.029x (unchanged code; load) |
| `expand_s` | 1,976.72 | **1,506.98** | 0.762x |
| — `pipe_block_s` | 1,042.71 | **510.19** | **0.489x** |
| — `drain_wait_s` | 96.34 | 147.54 | shifted wait |
| `sink_s` | 407.08 | 397.09 | 0.976x |
| `child_cpu_s` / `total_cpu_s` | 323.0 / 2,902.2 | 351.6 / 3,041.1 | load |
| whole arm wall | 95.23 s | **88.61 s** | 0.931x (tail included) |
| fold / assemble / post-helper tail | 6.57 / 25.08 / 32.41 s | **4.41 / 23.35 / 28.55 s** | 0.671 / 0.931 / 0.881 |
| pin / artifact parity | `5aa10bac…` | `5aa10bac…` | 2,564/2,564 identical |

`ONE_EXPANSION_GRID`/plan counters checked by the W62 gate are identical
(`jobs=3825`, `order_calls=3825`, `order_desc=938,179,281`,
`expand_rows=1,000,000,665`, `rows`, `phase_jobs`, `phase_m11=5,750,573`,
`boundary_probes=511`) with `baseline_artifacts=identical`.

## 4. Exactness and validation

- **Canonical pins**: 100 MB `ee8d83b1…`/91,598,584 B, 1 GB `5aa10bac…`/
  846,903,896 B, 10 GB `5f133df3…`/7,780,454,408 B; external `cmp_rc=0` on all
  base/candidate default arms and the 1 GB job-pipeline arm. Plans are
  byte-identical (100 MB `84dab417…`, 1 GB `2cafff0f…`, 10 GB `a25d7b66…`).
- **Artifact parity (base vs candidate, byte-identical)**:
  `ARTIFACT_PARITY ranges=16 compared=84 mismatches=0` (100 MB),
  `ranges=142 compared=714 mismatches=0` (1 GB),
  `ranges=512 compared=2564 mismatches=0` (10 GB),
  `ranges=512 compared=2564 mismatches=0` (1 GB job-pipeline arm) — includes
  plan/ranges/fragments/chi/tail/wires/carries/state direct-m1 checkpoint and
  directory.
- **Gates** (`logs/gates/`):
  `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 …`;
  helper `BOUNDARY_SELFTEST_PASS cases=2 fragments=237 …`;
  `RANGE_FOLD_BOUNDED_PASS sizes=128,512,2500,32698 refusals=10 exact=all
  spill_cleanup=1 max_workers=16 transport=list` (synthetic trailer hashes
  match W73: `3a5db47c…`, `e518e19e…`, `ad95537e…`, `ab2c0a90…`);
  `PASS range-fragment journal: exact=ee8d83b1… groups=4
  refusals=plan/Wires/groups/chi/writer-mode/journal/group-log`;
  `SINGLE_ORDER_PHASE_W62_GATE_PASS pin=5aa10bac… size=846903896 groups=512
  jobs=3825 … baseline_artifacts=identical`.
- **Cargo tests** (`logs/tests/cargo-test.log`): `145 passed; 5 failed;
  2 ignored` — exactly the same five pre-existing baseline failures as merged
  main (`build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
  `chain::tests::finish_as_gb_parses_and_defaults`,
  `chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias`,
  `chain::tests::wit_ram_over_the_memory_cap_is_refused`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`);
  0 new failures.
- **No guard evasion**: no new flag/env/product path, no new artifact or
  scratch file shape, the 100 MB/1 GB/10 GB default commands stay ordinary
  `xsa build RAW --docs-map MAP -T SCRATCH -o OUT` (with `-v` only for stage
  logs), and the fast-stack guard passes.

## 5. Honest 100 GB projection (no 100 GB run)

W92 ordinary-default 100 GB baseline: wall **8,549 s** (budget 6,606 s),
`fold 286.412 s`, `assemble 361.139 s`, `post_helper_tail_s 814.627 s`
(helper exit 10.678, gap 6.070, first hash 52.752, emit-receipt rehash 47.715,
finish rehash 49.862). Applying the measured stage ratios:

| component | measured ratio | W92 100 GB | projection |
|---|---:|---:|---:|
| fold | 0.622x (isolated 10 GB) – 0.680x (10 GB full) | 286.4 s | **178–195 s** (save 92–109 s) |
| assembly | 0.344x (10 GB full; component ratios agree: ingest 0.05x, chi validate 0.024x) | 361.1 s | **124 s** (save 237 s) |
| emit-receipt + publish rehashes | removed (metadata-stamped digest reuse) | 47.7 + 49.9 s | **≈0.1 s** (save ≈97.5 s) |
| unchanged helper exit + gap + first hash | 1.0x | 69.5 s | 69.5 s |
| **post-helper tail** | — | **814.6 s** | **372–389 s (save 426–443 s)** |

- Composing the W92 baseline tail saving alone gives full ordinary default
  ≈8,106–8,123 s (vs 8,549 s).
- Composing with the already merged W105/W106/W107 projection (~7.7–7.9 ks,
  remaining gap ~0.9–1.1 ks) leaves **≈7.26–7.47 ks**, still above the
  6,606 s one-day budget by roughly **0.65–0.87 ks**. No one-day claim is made.
- The Wires job-pipeline pipe growth reduces `pipe_block_s` by half on the
  1 GB arm but did not measurably change stream wall there; it is not included
  as a 100 GB wall credit in this projection (only the deterministic tail
  savings are).

## 6. Residual risks / next steps

1. **No 100 GB run** (lane instruction); 100 GB numbers are arithmetic from
   paired 1 GB/10 GB measurements plus W92 counters. The assembly component
   ratios at 10 GB (512 fragments, chunk-mode chi, direct m1) track the 100 GB
   shape closely; fold ratios are bracketed by the isolated 512-tail pair.
2. **Shared-host load**: loadavg reached 100–220 during the 10 GB default pair
   and the Wires arm; the 10 GB base arm ran at lower load than the candidate
   arm (28→88 vs 27→110 five-minute load). Deterministic pins/plans/artifacts,
   stage component timings and the alternating isolated fold pair (load
   12–14 both sides) are the primary evidence; whole-wall ratios (0.945x at
   10 GB, 0.906x at 1 GB) are shared-host observations, not quiet-window
   claims.
3. **Fold transient memory**: standalone `range-fold` now emits the trailer
   concurrently with partial encoding, so the member bytes (2.3 GB at 100 GB)
   coexist with the encoded partial (4.25 GB) and accumulator heap (18.9 GB)
   inside the existing accumulator credit; this is bounded by the fold grant
   and was ~+2.3 GB worst case in the 100 GB shape, but is a real peak increase.
   The ephemeral content-addressed `fold.balanced.<sha>.acc` file is no longer
   written/re-read by standalone `range-fold` (its content-addressed name,
   bytes and SHA-256 still appear in the identical ledger and `BALANCED_FOLD`
   line); persistent band folds still write it for `BandFold::open`.
4. **Digest reuse trust boundary**: `build_pfp` reuses the producer's SHA-256
   only while the file's dev/ino/len/mtime/ctime stamp still matches; any
   metadata change falls back to the original full rehash. This mirrors the
   existing `VerifiedInputs` policy but is a single inode and does not defend
   against an attacker who can modify file contents and restore timestamps.
5. **Parallel validation bounds**: chi validation uses up to `min(lanes, nfrag,
   64)` readers with their own fds (~150 KiB/chunk each); fragment checksum
   pre-pass uses up to `min(lanes, nfrag, 32)` × 1 MiB. Both are fixed bounds,
   not credit components.
6. **Wires residual**: GridAccum was not changed; its remaining repeated
   key/span/seam fallbacks need a cross-stage key-group marker or a separately
   approved bounded-credit design. The 1 GB job-pipeline arm shows `pipe_block`
   halved with stream wall neutral; a 100 GB job-pipeline run is required to
   measure whether the larger pipe absorbs more of the 360k thread-s producer
   block.
7. **Untouched**: token/XSTK2/A10/A10-plan, prep/vocab (W106), Route (W107),
   View, Pile/serving/scale policy, and the one-day activation policy.

## 7. Receipt contents and reproduce

- `README.md`, `scripts/{run_default.sh,run_10g_pair.sh,run_fold_pair.sh,run_wires_arm.sh,artifact_parity.py,build_metrics.py,verify_w108.py}`
- `identity/` (version JSON base/cand, binary SHA-256, git head, source diff,
  build logs/commands)
- `logs/default/{base,cand}-{100m,1g,10g}/` (GNU time, load, rc, pin/size/cmp,
  scratch bytes, stderr, helper `fold.stderr`/`assemble.stderr`/`stages.stderr`)
- `logs/fold-isolated/` (alternating 10 GB/1 GB fold logs and trailer SHA-256)
- `logs/wires-1g/{base,cand}/` (1 GB job-pipeline arm logs, fold/assemble
  profiles, pin)
- `logs/artifact-parity-*.log`, `logs/gates/`, `logs/tests/cargo-test.log`
- `metrics/metrics.json`, `metrics/metrics-summary.txt`

```
# builds (no env gates)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w108-target-cand \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa

# default pins (fresh scratch; run_default.sh is scripts/run_default.sh)
scripts/run_default.sh /tmp/w108/base-bin/xsa  /mnt/nvme1n1/erikg/w108/base-1g \
  RAW MAP /mnt/nvme1n1/erikg/w107/full/base-1g/out/index 0-255 10 -v
# 100 MB: real-v10-map100-S4bZm0/inputs; 10 GB: /mnt/nvme2n1/erikg/pf-10gb.txt + pilemap100

# isolated fold pairs (list files generated from the 10 GB/1 GB range tails)
scripts/run_fold_pair.sh <xsa> tag workdir RAW MAP 10000000000 653462814720 LIST REF

# Wires 1 GB job-pipeline arm
scripts/run_wires_arm.sh <xsa> workdir RAW COLS MAP 5aa10bac… 846903896

# gates
python3 xsa/tests/default_fast_stack_guard.py
python3 xsa/tests/range_fold_bounded.py <xsa> --work /tmp/w108-fold-bounded
python3 xsa/tests/range_fragment.py <xsa> --columns <100m columns>
python3 xsa/tests/single_order_phase_w62_gate.py --work <cand wires arm> \
  --baseline <base wires arm> --groups 512 --pin 5aa10bac… --size 846903896 \
  --raw-total 1000000665
python3 scripts/build_metrics.py
python3 scripts/verify_w108.py   # W108_RECEIPT_VERIFY checks=134 failures=0
```
