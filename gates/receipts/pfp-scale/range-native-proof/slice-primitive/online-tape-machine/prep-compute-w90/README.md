# W90 — prep compute reduction after W82

Base: `main` `f02623c3` ("docs: dispatch W87-W90 programming lanes"). Isolated
worktree; **one writer**; no push/merge; no Emender/Tier-1/Tier-2 edits; no new
product flag, gate or alternate builder; no 100 GB run and no full 10 GB product
run (100 MB / 1 GB ordinary-default exact pins, 10 GB prep-stage benches and
plan-only exact pins). Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/online-tape-machine/prep-compute-w90/`.

## 0. Result in one paragraph

W82's prep wall was 1,952.9 s at 100 GB (`parse 483.6`, `id/lift/inverse 650.5`
with lift 526.0, `vocab 629.8`, `post-vocab finalize 189.0`). This lane removes
duplicate SHA-256 passes, overlaps no work that changes a byte, and reduces the
measured prep floors without changing any column header, journal receipt line,
vocab payload, plan, option, default geometry, grant or builder:

1. **Receipt/identity hash fusion (no duplicate passes).** `build_pfp` now reuses
   the SHA-256 its journal receipts already proved for parse outputs
   (`parse.u64`, `typemeta`, `histogram`), rank output (`inverse`) and nested
   `id-parse`/`rank` stage inputs, instead of re-reading them; the range-fragment
   coordinator accepts the invoking build's already-verified raw, seps and five
   column hashes (`VerifiedInputs`) and falls back to fresh hashing on any
   metadata size mismatch. At 100 GB W82 this removes ~59 GB of duplicate
   single-threaded hashing and the 262.6 GB fresh `input_identity` pass, while
   the journal identity bytes/values are identical to the fresh-hash build
   (100 MB/1 GB base vs candidate identity entries are equal apart from their
   scratch root path).
2. **Parse packed-tape rewrite.** The serial in-place ordinal→width(k) pack loop
   is replaced by a bounded wave-parallel rewrite (8,192-word chunks, barrier
   between read-snapshot and write per wave, width-8 already canonical). It is
   exact and measured 0.437 → **0.105 s** at 10 GB (0.24x) on the same columns;
   full 10 GB `parse.u64`/`typemeta` hashes are identical.
3. **Lift count/route/finish.** The serial offset census is split by owned-offset
   mass across the worker team (integer cell sums, identical plan); route write
   batches grow adaptively from 64 to up to 4,096 `Offset`s (priced 1/32 of the
   grant, capped 64 KiB/cell) cutting ~48M 1 KiB `pwrite`s at 100 GB; `Scatter`
   finish packs consecutive 2-4 KiB inverse pages into ≤64 KiB writes instead
   of per-page pwrites. Paired 10 GB lift: `count 9.825 → 1.201 s` (0.12x),
   `route 25.617 → 10.340 s` (0.40x), `finish 3.092 → 2.431 s` (0.79x), total
   `60.235 → 36.621 s` (0.61x), `view/sort/expand` unchanged in code; exact
   inverse `861d6002…`.
4. **Vocab bucket-buffer I/O.** `VocabBucket` replaces stdio `FILE*` put/get
   with an explicit block buffer over a raw descriptor (same temp files, same
   bytes, same 1 MiB block, buffered read path for fragments and direct `pread`
   for a large run). 10 GB `request_spool`/`payload_spool`/output are
   byte-identical; system CPU fell 75 → 49 s in the paired run while wall was
   flat (49.75 vs 50.72 s under changing host load). Vocab Phase A/request-spool
   serial iteration, starts scan and fdatasync remain the floor.
5. **Tests/refusals**: added a 600 KB/2-worker multi-wave parse rewrite case and
   a 100k-type multi-block vocab flush/direct+spooled case; all existing parse,
   lift, vocab, hash-split, rows, funnel, View scatter, journal/resume and
   default-fast-stack tests pass (including exact refusal fixtures).

All exact gates reproduce: 100 MB `ee8d83b1…`/91,598,584 B, 1 GB `5aa10bac…`/
846,903,896 B, 10 GB plans `d126dae1…` and `a25d7b66…`; compact column hashes
at 100 MB/1 GB/10 GB are exact; 16/16 and 142/142 contexts complete, journal
`xsa-range-fragment-v4`/`chi-only`/`xsa-range-tail-v2`, no spool; disk unchanged.

## 1. Changes (default path only; no new flags/gates/builders)

| file | change |
|---|---|
| `xsa/src/build_pfp.rs` | `receipt_output_sha` reuses the exact output SHA-256 recorded by the already-built/just-adopted journal receipt; `rank_tape` consumes the caller's verified tape digest and reuses id-parse/child-rank output hashes for `child_inputs` and `lift_inputs`; `emit_ins` reuses parse `histogram` and rank `inverse` receipt hashes; range-fragment invocation passes `VerifiedInputs` (raw/seps/five columns with sizes) to the coordinator. Every named stage receipt still hashes its own outputs after exit; adoption still re-hashes all outputs in `check_outputs_params`. |
| `xsa/src/range_fragment.rs` | Adds `VerifiedInputs` and `internal_build_command_verified(args, verified)`; `input_identity` keeps the direct-CLI/self-hash path when no verified inputs are supplied, and for verified inputs still stats every file and falls back to `sha256_file` on any byte-size mismatch. Identity JSON shape/order/values unchanged. No CLI option added. |
| `xsa/runtime/pfp/parse.cpp` | `pack_resolved_tape` replaces the serial in-place packed rewrite at both the byte and ID parse levels; 8,192-word chunk, per-wave read snapshot then barrier then write; `iw==8` returns immediately (already canonical). Width<8 waves are disjoint: each chunk's packed writes end at `(j+1)*iw <= 8*(j+1)`, before the next chunk's first read. |
| `xsa/runtime/pfp/lift.cpp` | Parallel offset census (balanced word-ID cuts by owned mass, per-lane `Cell` sums reduced in integer order) and `View::offsets_range`; adaptive priced route `Batch` (`batch_items = clamp(memory/(32*1024*16), 64, 4096)`), all charged in `base`/`fits` and `array_bound`; route flush uses the larger buffer. `PFP_LIFT*` counters/plan unchanged. |
| `xsa/runtime/pfp/pages.hpp` | `Scatter::finish` packs consecutive `IdPage`s into ≤64 KiB batches and issues one `pwrite` per batch instead of 6.2M 2-4 KiB pwrites at 100 GB; bytes at every final offset are identical (same `store` layout, final resize unchanged). |
| `xsa/runtime/pfp/vocab_buckets.hpp` | `VocabBucket` uses a raw `fd` + explicit buffer: forward `put` memcpy/flush via `pwrite_all`, buffered small `get`/direct `pread_all` for large `get`, same temp-file lifecycle/unlinked names. No change to request/target spool layout, fragments, `journal_vocab_shape`, worker/fd/memory caps or refusal messages. |
| `xsa/tests/pfp_parse.py` | Adds ~600 KB random fixture at `workers=2` (~19k triggers, multiple packed-rewrite waves) asserting exact tape/typemeta/histogram and rank permutation. |
| `xsa/tests/pfp_vocab_buckets.py` | Adds 100,000-type fixture at 4 MiB/8 MiB grants and 4/2 workers: multiple request-buffer flushes, direct mapping (`target_ranges=1`) and spool merge (`target_ranges=2`), exact vocab bytes, `payload_spool` marker, no leftover files. |

No wire format, compact header (`XSCIDS01`/`XSCTYP01`/`XSCINV01`), vocab byte,
journal/receipt format, option, grant, target, default geometry or builder
changed. `PFP_*` diagnostic line formats are unchanged.

## 2. Exact gates and tests

Final ordinary-default build: `env -i PATH=… CARGO_TARGET_DIR=/tmp/w90-target-final2
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa`;
`bundle=3661941d…`, `source_sha256` and `xsa_sha256` in `identity/`; guard
`DEFAULT_FAST_STACK_GUARD_PASS gates=5 …`. All gates ran from `/tmp` (no
worktree ancestor) on the final binary/tools; stage tools match the built bundle.

| gate | result |
|---|---|
| 100 MB ordinary default full (fresh scratch, `taskset 0-63`, nice 5, load 138→141) | **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**, 91,598,584 B — exact; columns `3df1eb19/883a2394/c39cba9b/4c1799b5`; journal 16 ranges complete, no spool |
| 1 GB ordinary default full (fresh scratch, `taskset 0-63`, nice 5, load 118→45) | **`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`**, 846,903,896 B — exact; columns `6d4b3e6e/5263070b/3fef67bd/12ed89a2`; journal 142 ranges complete, no spool |
| 10 GB plan d126 (compact columns `w80/cols10g`, groups 64/workers 32/target 50M/grant 4 GiB, `taskset 0-31`) | **`d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`** — exact; wall 118.00 s, CPU 2,171%, maxRSS 34,349,352 KiB |
| 10 GB plan a25 (groups 512/workers 256/target 100M/grant 1 GiB, `taskset 0-255`) | **`a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd`** — exact; wall 115.63 s, CPU 15,915%, maxRSS 35,042,432 KiB |
| 10 GB compact columns | `parse.u64` `99a67029…`, `typemeta` `17781cbf…`, `inverse` `861d6002eb8e7040e2da5ee8912933b66e75c3e49fba6b75b8dffe3285fc6e00`, `vocab` `1d372751…` — exact vs W60/W75/W80 |
| 100 MB/1 GB identity | range-fragment journal `identity` objects equal base vs candidate on every path/sha/bytes/geometry field except the scratch-root path prefix |
| `pfp_parse.py` | PASS (incl. new multi-wave 2-worker packed rewrite; all refusals) |
| `pfp_lift.py` | PASS (parallel count/route-batch/batched-finish exact, wide/fixture/refusal cases) |
| `pfp_vocab_buckets.py` | PASS (new 100k-type direct + spooled flush case; both writer refusals) |
| `pfp_hash_split.py`, `pfp_rows.py`, `pfp_row_funnel.py`, `raw_rank_view64_scatter.py` (11 refusals), `raw_rank_view64_test.py`, `pfp_direct_summary_seam.py` | PASS (`logs/tests/final2.log`) |
| `default_fast_stack_guard.py`, `build_pfp.py`, `build_pfp_resume.py` (typed + untyped, resume/refusals) | PASS |

No 10 GB full product run and no 100 GB run was launched. `verify_w90.py` checks
the receipt's pins/columns/journal/test markers.

## 3. 10 GB prep-stage measurements and disk evidence

All stage benches use the same compact 10 GB columns/raw, `taskset -c 0-31`,
`nice -n 5`, and record load in `logs/bench/*.log`/`metrics/stage_bench_10g.tsv`.
The host was shared throughout with other fleet lanes (W85/W87/W88/W89 etc.);
load varied from ~15 to ~245, and some runs overlapped a 200+ core helper. Wall
numbers are therefore paired, contended observations; exact hashes/counters are
deterministic. `metrics/lift_phases_10g.tsv` is the full phase table.

### 3.1 Lift (10 GB, same lower/child columns, 32 workers, memory 64 GiB, cap 15.2 GB)

| run | view | count | route | sort | expand | finish | total | wall | user/sys | maxRSS KiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| base (load ~86) | 1.223 | 9.825 | 25.617 | 15.871 | 4.606 | 3.092 | 60.235 | 61.80 | 234.9 / 29.7 | 11,615,640 |
| candidate (load ~135→?) | 1.081 | **1.201** | **10.340** | 15.180 | 6.388 | **2.431** | **36.621** | 38.41 | 251.8 / 17.1 | 11,617,928 |
| repeat base1→cand1 (load 50/28) | 1.131→1.097 | 5.462→**0.933** | 18.072→**9.107** | 11.872→11.775 | 4.312→4.198 | 2.833→2.419 | 43.682→**29.530** | 45.22→30.75 | | |
| repeat base2→cand2 (load 23/95) | 1.086→1.580 | 5.467→**1.386** | 22.830→**9.657** | 17.421→13.055 | 7.059→4.514 | 4.283→2.600 | 58.146→**32.792** | 60.73→34.11 | | |

`slots=315,892,924 extent=315,892,924 ranges=67 waves=3` and
`posting_bytes=5,054,286,784` are identical; `array_bound` rises by the priced
10 GB route batch/cell buffers (11,813,612,928 → 11,880,484,224 B, still ≤64 GiB
grant); `lower_resident_bytes`, slab complete/evictions/reloads unchanged; output
inverse hash `861d6002…` equal base/candidate and W60. A 10 GB run with a
temporary timer (`10g-pk-*`, not committed) isolates the parse packed rewrite:
serial `0.437 s` vs parallel `0.105 s` (0.24x), with identical columns.

### 3.2 Parse / ID-parse / vocab (10 GB)

* Parse pair (`10g-parsep-*`): phase sums are dominated by host scan noise
  (base 20.0/29.3 s vs candidate 25.8/50.6 s across 4 runs); the controlled
  subphase is the packed rewrite above. Full `parse.u64`/`typemeta` hashes are
  exact in every run. `10g-fin-*idparse` walls were 6.06 vs 4.60 s (same load
  regime; scan outlier on the base run); `parse.u64`/`typemeta`/`census` exact.
* Vocab bucket (`10g-vosc-*`, 68 GB grant = 6-source/1-target W82 shape):
  base walls 67.70/61.12 s vs candidate 79.74/66.09 s under load 155-212
  (not a clean win); paired final run `10g-fin-*vocabb`: 49.75 vs 50.72 s.
  `groups=6`, `source_ranges=6`, `target_ranges=1`, `fragments=234,472,723`,
  `request_spool=5,627,345,352`, `payload_spool=0` identical; system CPU
  75.06 → 49.00 s (pinned buffer removes stdio copies), user 369.97 vs 369.30 s;
  output `1d372751…` exact. `10g-prof-vocabb` is a temporary-timer profiling
  build (not committed): under extreme load Phase A read/put (~16/13 s) plus
  starts scan/fdatasync remain serial floors; we did not claim a vocab wall win.

### 3.3 Disk and memory deltas (100 MB / 1 GB full pins)

| quantity | 100 MB base | 100 MB cand | 1 GB base | 1 GB cand |
|---|---:|---:|---:|---:|
| full wall s | 23.69 | 21.66 | 100.01 | 99.39 |
| user / sys s | 264.73 / 10.75 | 253.20 / 9.46 | 2,831.53 / 123.04 | 2,829.32 / 118.72 |
| maxRSS KiB | 3,269,492 | 3,270,696 | 41,415,568 | 41,436,012 |
| `raw-to-prepared` s | 1.643 | **1.436** | 9.173 | **8.680** |
| columns bytes | 185,348,212 | 185,348,212 | 1,800,533,545 | 1,800,533,545 |
| range-fragment work bytes | 91,159,430 | 91,159,426 | 901,779,523 | 901,779,525 |
| spool files | 0 | 0 | 0 | 0 |

Peak RSS is unchanged within noise (helper-dominated at 1 GB); no new scratch
file or extent is added. 10 GB stage disk outputs/column extents are identical
(parse/inverse 1,272,658,016 B, typemeta 2,110,254,571 B, vocab 12,880,853,680 B;
lift `posting_bytes` same; vocab `request_spool` same).

## 4. 100 GB prep / one-day projection (honest, not run)

W82 100 GB prep `1,952.862 s` = parse columns 483.576 + id/lift/inverse 650.510
(`PFP_LIFT_TIME 526.005`) + vocab 629.758 + post-vocab finalize 189.019.

| component | W82 | evidence / projection | projected |
|---|---:|---|---:|
| duplicate hashing removed | in all stages | 59.16 GB duplicate single-thread hash bytes (parse tape+typemeta 31.29 GB, rank tape 12.73 GB, child/lift duplicates ~2.42 GB, emit hist+inverse 12.73 GB) at measured Rust ~1-2 GB/s | save **30-60 s** |
| range-fragment identity pass | in finalize 189 s | 262.6 GB concurrent fresh hash removed (raw 100 GB + seps 0.66 GB + columns 162 GB); slowest vocab 118 GB thread at 1-2 GB/s; identity JSON verified equal | save **50-110 s** |
| parse packed rewrite | in parse wall | 0.437→0.105 s at 10 GB (0.24x), linear m; 100 GB ~4.4 s → ~1.1 s | save **~3 s** |
| lift count | 57.268 | paired 10 GB ratio 0.12-0.25 (5.46→0.93-1.39; 9.83→1.20) | 7-14 s; save **43-50 s** |
| lift route | 188.331 | paired 10 GB ratio 0.40-0.50 (25.6→10.3; 18.1→9.1; 22.8→9.7) | 76-94 s; save **94-112 s** |
| lift finish | 29.509 | batched ≤64 KiB writes, ratio 0.61-0.79 at 10 GB; 6.2M→~194k pwrites at 100 GB | 18-25 s; save **4-11 s** |
| lift unchanged | 250.897 | view 10.920 + sort 152.110 + expand 87.867 untouched | 250.897 s |
| lift total | 526.005 | | **~350-385 s**; save **140-175 s** |
| vocab | 629.758 | bucket buffer neutral-to-small on wall; starts scan/Phase A/6 groups/fdatasync floors unchanged | **~610-640 s** (flat, no claim) |
| **prep total** | **1,952.862** | central ~300 s saving, range 250-345 s | **~1,610-1,700 s** (0.82-0.87x W82; 0.41-0.43x W57 3,957.7 s) |

**One-day:** W82 full wall 11,102 s (1.6806x the 6,606 s budget). Applying the
prep projection yields ~10,760-10,850 s (~1.63-1.64x budget). Prep is not the
one-day gate: Wires+Run 5,821 s, Route 2,019 s and fold/assembly remain. No
100 GB timing is claimed; these are directional projections anchored to W82
receipts plus paired 10 GB phase ratios.

## 5. Residual risks / blockers

1. **Host contention:** W90 ran alongside heavy fleet lanes (load 15-245, one
   200+ core helper); 10 GB wall pairs are noisy and one vocab pair is flat.
   Exact pins, columns, plans, journal identity, counters and tests are
   deterministic and independent of load.
2. **No 100 GB run and no full 10 GB product run.** The 100 GB projection and
   one-day statement are directional; the 10 GB plan pins and prep stages are
   the largest executed scale.
3. **Identity reuse contract:** `VerifiedInputs` reuses parent hashes only when
   the file's current byte size matches the size passed; a size change falls
   back to a fresh hash. A same-size external modification between the parent
   hash and helper start is not re-hashed in the fresh-emit path (the scratch
   lock excludes concurrent builders). Direct `--range-native-internal` CLI
   still hashes every byte fresh and all resume/tamper tests pass.
4. **Vocab serial floors remain:** `materialize_vocab` start scan (two passes
   over packed tape with random stride reads), Phase A serial `k` ID loop, the
   6-7 concurrent source gathers writing a 118 GB `MAP_SHARED` output, and
   fdatasync 118 GB (~62 s at W82) were not parallelized; source-count
   splitting was prototyped and rejected (at 10 GB it raised system CPU 75→139 s
   via XFS page-fault/fragment contention without wall gain).
5. **Lift floors:** sort (152 s at W82) and expand (88 s) are untouched; finish
   remains write-bandwidth bound at 10 GB; `array_bound` increases by the priced
   route batch/cell allowance (0.3% at 10 GB) and remains within the grant.
6. **Parse floors:** scan/gather/root/radix and raw/output receipt hashing remain;
   the rewrite saves only ~3 s at 100 GB but removes the serial in-place pass.
7. **One-day remains blocked** by Wires+Run/Route and post-helper tail, as W82
   already recorded; this lane does not claim a one-day build.

## 6. Reproduce

```
R=gates/receipts/pfp-scale/range-native-proof/slice-primitive/online-tape-machine/prep-compute-w90
# build (identity in identity/)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w90-target-final2 \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
# pins (fresh scratch; run from /tmp so the checkout digest guard is not engaged)
$R/scripts/run_pins.sh XSA TAG OUT_ROOT RAW MAP
$R/scripts/run_plan10g.sh XSA d126 WORK   # a25 likewise
python3 -B $R/scripts/verify_w90.py
# stages (see logs/bench for exact argv; run_stage.sh records time/load)
python3 -B xsa/tests/pfp_parse.py BUNDLE/pfp_parse BUNDLE/stream_rank
python3 -B xsa/tests/pfp_lift.py BUNDLE
python3 -B xsa/tests/pfp_vocab_buckets.py BUNDLE/pfp_parse
python3 -B xsa/tests/default_fast_stack_guard.py
python3 -B xsa/tests/build_pfp_resume.py XSA
```

Raw inputs: 100 MB `real-v10-map100-S4bZm0/inputs/raw`+`map`, 1 GB
`rolling-build-1g-U4MRhu/in/raw`+`map`, 10 GB `/mnt/nvme2n1/erikg/pf-10gb.txt` +
`pilemap100` + compact columns `w80/cols10g` (all hashes recorded above).
Receipt scratch/tool trees remain under `/mnt/nvme1n1/erikg/w90/`.
