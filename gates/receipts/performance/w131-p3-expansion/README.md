# W131-P3 — S3 streaming expansion + S2 PFP parse/lift bounded parallel optimization

- **Lane:** W131-P3 (parallel with live W130 100 GB gate; **not touched**).
- **Base main:** `40860372125016c22e762ff108d3eaebfcc21c07`. Isolated worktree,
  one writer; **commit only, no push/merge**.
- **Receipt:** `gates/receipts/performance/w131-p3-expansion/`.
- **Scope:** `xsa/src/symbol_expansion.rs` (S2/S3), `xsa/runtime/pfp/parse.cpp`,
  `xsa/runtime/pfp/lift.cpp`, `xsa/runtime/pfp/lift_buckets.hpp`,
  `xsa/tests/pfp_lift.py`. No product format, alphabet law, query schema,
  container layout, range semantics, or cap was changed. `docs/one-day-roadmap.md`
  was not edited.
- **Non-claims:** no 100 GB build/container/raw tokenization, no A10 re-run, no
  G4/Pile/serving/scale claim, no push/merge. A10 logical pin
  `9b8e8748…` is preserved by construction and by the exact bounded anchors; it
  was not re-measured in this lane (see Residual risks).

## 1. What was implemented

### 1.1 S2 `pfp_parse ids` bounded parallel ambiguous-tail refinement (`parse.cpp`)
- Pass 1 classifies tied prefix groups, tags records and measures each lexical
  shard's maximum tail volume in parallel (disjoint record ranges; integer
  reductions are order-independent).
- The fixed **4 GiB resident tail credit** is still the only resident tail
  budget, but it is now split into disjoint slices across up to `workers` lanes
  (contiguous lexical-shard ranges; the largest lane count whose summed slice
  maxima fit `4 GiB` is chosen). Each lane gathers/sorts only its own groups
  into its saved `Tails` slice; `bases[h+1]` word counts and exact ordinal/tail
  order are identical to the serial path.
- `gather_tail_symbols` hoists the legal packed widths (`1/2/4/5/8`) out of the
  inner symbol-expansion loop; decoded values are byte-identical to
  `xsacol::load`.
- The on-disk spill path is unchanged (one reused extent capped at the declared
  **24 GB** ceiling, one group at a time); no cap was relaxed and no new env
  flag/gate was added.

### 1.2 S2 `pfp_lift` parallel range merge + parallel bounded bucket expand
- Per-range slice merges (`std::inplace_merge` of lane-sorted slices) now run
  concurrently over the ranges in a wave, each with its own lower-tape cache.
- `LiftBuckets` destination buckets are now expandable by all wave ranges
  concurrently: each lane owns bounded append buffers, slots are reserved in
  the bucket placement extent with an atomic counter at flush time, and
  `finish()` scatters placements by target offset (order inside a bucket is
  irrelevant). Output inverse bytes and tie/merge semantics are identical to
  the single-writer path.
- `LiftBuckets::layout` takes the lane count and charges/prints the per-lane
  buffers truthfully (`buffer_bytes` includes per-lane buffers and cursors;
  `sink_arrays == buffer_bytes + packed_bytes` still holds). The lift sort/free
  dials remain **2 GiB / 2 GiB** and the census-charged scratch cap is
  unchanged.

### 1.3 S3 streaming MSD expansion + BWT/SA emit (`symbol_expansion.rs`)
- **Bounded rayon pool:** `expand_streaming_impl` now builds a local rayon pool
  with exactly `workers` threads and installs the whole frontier/emit loop in
  it. This fixes the P5 finding that `-j1`/`-j16` both used the default
  256-thread rayon pool while S3 credit was charged only for `workers` threads.
- **Multi-segment external runs, parallel stable distribution:** a `Run` is an
  ordered list of implicit position ranges and/or self-contained delta-varint
  lane segments. The implicit root is split into contiguous position ranges and
  distributed across lanes; multi-segment runs group contiguous segments into
  lanes. Each lane writes per-bucket delta-varint segments with continuous
  deltas; child runs concatenate lane segments in lane order, which is exactly
  the sequential stable MSD distribution order. Parent segment files are
  retired after distribution. No whole-N arrays; no direct suffix oracle.
- **Exact depth-local comparator and verification:** `cmp_from(..., start)`
  uses the shared prefix depth known for a Normal MSD run; `wcap`
  (`min(win_len,65)`) resolves most comparisons without touching the occurrence
  prefix table, refining with exact `win_len` only for two long windows
  (>= 65). Within-leaf order is verified at the tightest shared depth
  (partition boundaries after child ordering, comparator base cases,
  identical-window successor groups); Eof/Emit groups verify the exact
  `(successor, position)` order. Cross-leaf boundaries still use the full
  comparator from depth 0. Unary radix levels skip the stable copy. Large
  slices refine disjoint key groups concurrently on the bounded pool with
  per-task `SortWs`; `S3_PAR_SORT_MIN` is an internal grain constant (65,536 in
  production, 8 under `cfg(test)` so the unit tests exercise the parallel
  branch).
- **BWT/SA emit:** leaf symbols are computed in parallel into one reused bounded
  buffer; the permutation bitmap is atomic and set concurrently for leaves
  >= 8192; counts/hash/samples/BWT bytes are emitted in final rank order.
- **Corrected S3 resident accounting (no cap relaxation):** S3 resident charge
  is now `occ_start + occurrence transients + permutation bitmap + block index
  + inverse-validate bitmap + workers * (leaf_max*64 + 2*sigma*8 + 4096)`.
  `leaf_max*64` covers positions/occ-ids, partition temporaries and nested
  group/retained successor workspaces; `2*sigma*8` covers outer leaf and nested
  group `SortWs` count tables. The fixed S3 credit remains **32 GiB**;
  100 GB projected resident charge is 22.96 GB <= 32 GiB and A10 is 21.95 GB.
  `s3_resident_bytes` is unit-tested.

## 2. Bounded benchmarks and exact pins

Shared-host load was high and variable (other W131 lanes + live W130); every
run records loadavg. Wall differences should be read with that in mind; S3
internal profile sums are CPU/wall sums across the bounded pool.

| Benchmark | Result |
|---|---|
| **A3 gate** `gates/token_space_xstk2_w104.py` (wall 45.96 s, CPU 123 %, RSS ~345 MB) | **PASS**; logical `69fb6de6…` == pin; deterministic rebuild byte-identical; range invariance (k0/k262144/k4096) equal; frozen Tier-2 38/38; independent full-N oracle equal; 35 refusal battery pass; guard raw by_class `{i126,ii146,iii370,unregistered0}` unchanged, new XSTK2 class-iii 0, effective forbidden 0 under existing narrow W104 baseline exception |
| **100 MB token build final** (`-j 16`, loadavg 103→94, wall **65.20 s**, user 72.20 s + sys 6.81 s = 121 % CPU, peak RSS 543,276 KB) | logical `39bf09c4…` == pin; out 62,395,272 B; stage timings: tokenize 45,602.2 ms (S1, not this lane), `expansion_ms` (S3) **1,982.5 ms**, `expansion_total_ms` 17,530.8 ms, pack 160.0 ms, open validation 364.9 ms; final scratch 60 MB |
| 100 MB token baseline (base binary, loadavg 164→…, wall 85.42 s, RSS 681,372 KB) | logical `39bf09c4…`; S3 `expansion_ms` 10,241.9 ms; `expansion_total_ms` 34,392.4 ms → **S3 5.17×**, S2+S3+S4 pipeline 1.96× faster (host load differs; an earlier same-source final build ran 59.90 s / 2,014.5 ms S3 at loadavg 108) |
| 100 MB token monitored scratch rerun (loadavg 78→80, wall 76.76 s, RSS 543,976 KB) | logical `39bf09c4…`; scratch dir-walk peak **238,655,385 B** (W126 corrected union reference 279,752,509 B); final scratch 60 MB; deleted/mapped child extents not included by this lane's simple monitor |
| **1 GB token build** (`rolling-build-1g-U4MRhu`, `-j 16`, loadavg 97→86, wall **555.60 s**, user 667.72 s + sys 24.73 s = 124 % CPU, peak RSS 2,292,692 KB) | bounded benchmark completed; out 619,998,856 B (`8adf24da…`); tokenize 371,110.6 ms, S3 `expansion_ms` 27,475.0 ms, `expansion_total_ms` 171,850.8 ms, pack 1,486.2 ms, validation 3,673.4 ms; scratch dir-walk peak **2,477,837,606 B**, final 616,538,879 B |
| **S2 100 MB Q.ids** (24,270,243 symbols) base vs opt | all 20 output columns (`l1..l5` parse/typemeta/census/inverse) byte-identical; P1 parse wall 0.232 s → 0.160 s (1.45×); P1 `gather_s` 0.1468 s → 0.0401 s (3.6×) |
| **S2 lift forced buckets 100 MB** P2→P1 (16 workers) | exact inverse bytes; `expand_wall` 0.020 s / `expand_lanes_max=1` → 0.006 s / `expand_lanes_max=16` (3.3× on 783,672 offsets; A10 W126 reference single-lane 13.57 s of 15.70 s lift) |
| **100 MB byte SXI2 pin** (`-j 8`, wall 23.86 s, CPU 710 %, peak RSS 2,934,292 KB) | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`, **91,598,584 B** exact |
| **1 GB byte SXI2 pin** (`-j 32`, wall 1:27.65, CPU 2177 %, peak RSS 26,781,580 KB) | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`, **846,903,896 B** exact |

S3 internal profile (temporary diagnostics on identical optimized code path,
100 MB, loadavg ~292): `root_ms=288`, `dist_ms=177`, `sort_ms=5152` sum
(`part_ms=4130`, `cmp_ms=1823`, `succ_ms=1.9`), `leaf_total_ms=6220` sum,
`emit_ms=536` wall (`syms 105`, `bmp 72`, `seq 359`) across 647 leaves. This
guided the bounded pool, depth-local verification, unary skip, nested group
sort and parallel emit; diagnostics were removed before final commit.

## 3. Tests / guard

- `cargo test --release --locked --offline` (log `logs/cargo_test_release.log`):
  **165 passed / 5 failed / 2 ignored / 0 new**. The 5 failures are the exact
  W126 pre-existing failures (names in `metrics.json`). New tests:
  - `symbol_expansion::tests::pfp_chain_parallel_parse_and_lift_match_serial`
    (workers 1 vs 4: all parse/typemeta/census/inverse columns exact across
    levels),
  - `symbol_expansion::tests::s3_resident_credit_covers_bounded_worker_workspaces`
    (A10/100 GB charged within 32 GiB; worker scaling charges nested workspaces),
  - existing `streaming_expansion_matches_naive_order_in_memory_and_external`
    now runs workers 2 and 3 × leaf_max 4M/8/4/2 (multi-segment runs, unary
    levels, test-grain nested parallel sort) against the naive full order.
- `xsa/tests/pfp_parse.py`: **PASS**; `xsa/tests/pfp_lift.py`: **PASS** (updated
  bucket assertion to require parallel bucket expand, exact output bytes and
  lane counts).
- Guard: raw report preserved unchanged (`guard_report_raw.json`), by_class
  identical to W119…W126 baseline; every one of 370 class-iii hits matches the
  exact W101 baseline; new token/XSTK2 module class-iii 0; effective forbidden
  0 under the existing narrow W104 exception (`guard_effective.json`). No new
  waiver, env gate, flag, codec chooser or fallback.

## 4. Limits / residual risks

- Binary hash note: the final source tree was built as `56abdb8d…` (A3/100MB
  token/byte pins all re-verified on it) and also as `6551f106…` from the
  identical source tree (monitored 100MB scratch and 1GB token benchmark).
  Both are the same committed source; the manifest does not pin a binary.

- **A10 single build not re-run** in this lane (bounded benchmark instruction:
  A3/100 MB/1 GB, at most one A10 if needed; live W130 gate + ~1–2 h A10
  tokenization under shared load). A10 `9b8e8748…` is not claimed re-measured.
  Coverage: S2 base-vs-opt columns byte-identical on the real 100 MB Q.ids at
  all 5 levels, lift forced-bucket inverse exact, S3 multi-segment order exact
  at 100 MB and 1 GB, A3 exact pin + oracle + refusals, byte pins exact.
- 1 GB token build is a bounded benchmark without an accepted logical pin; it
  is not a new scale claim.
- The 100 MB simple monitor covered directory-walk files only (no child mapped
  extents); W126's corrected-union reference for the same 100 MB build class is
  279,752,509 B. 1 GB dir-walk peak 2.48 GB is recorded as measured.
- S3 sort remains the largest S3 component (partition key scans); distribution
  is now parallel and multi-segment but leaf sort partitions still scan each
  level. S4 wavelet/LF walk is P2's lane and was not changed.
- Page-cache-backed scratch extents remain charged in the scratch ledger per
  the accepted design, not the RSS dial.

## 5. Reproduce

```sh
cargo build --release --locked --offline --manifest-path xsa/Cargo.toml
cargo test --release --locked --offline --manifest-path xsa/Cargo.toml
python3 gates/token_space_xstk2_w104.py xsa/target/release/xsa \
  --work-dir <nvme>/a3work --out-dir <nvme>/a3out
# 100 MB token build final:
xsa/target/release/xsa token-build --input-mode builtin-tokenizer \
  --tokenizer .../275m/tokenizer.json --tokenizer-config .../275m/tokenizer_config.json \
  --corpus .../real-v10-map100-S4bZm0/inputs/raw --docs-map .../real-v10-map100-S4bZm0/inputs/map \
  -o <nvme>/out.xstk2 -T <nvme>/scratch -j 16 --exec-range-ranks 0
# 1 GB token build bounded benchmark uses rolling-build-1g-U4MRhu/in/{raw,map}.
# byte pins:
xsa/target/release/xsa build <raw100m> --docs-map <map100m> -T <scratch> -o <out> -j 8
xsa/target/release/xsa build <raw1g>  --docs-map <map1g>  -T <scratch> -o <out> -j 32
# S2 100 MB columns base vs opt:
python3 bench_s2.py <tools_dir> <Q.ids> <work> 16
```
