# M2: streaming, parallel, memory-bounded boundary-fragment assembly

Base: main `3d56ec79` (M1 one-Route session).  Worktree only; no merge to main.

## Change

The production `assemble-native` path no longer builds an `AssemblyResult` with
corpus-sized anonymous vectors and no longer materializes the chi merge replay
array or the m5 high-bit temp:

- **Instrumentation.** `assemble_sections_stream`/`write_full_container` now
  log `BOUNDARY_CONCAT_PROFILE`, `BOUNDARY_ASSEMBLE_PROFILE`,
  `CONTAINER_PROFILE`, `XSA_CHI_UNION_*`, `BOUNDARY_FULL_M5` and
  `BOUNDARY_FULL_CONTAINER_WRITTEN` in `logs/assemble.stderr`.  The Rust
  coordinator logs `RANGE_FRAG_ASSEMBLE_HASH bytes=… assemble_wall_s=…
  hash_wall_s=…`.
- **Streaming m1.** Fragment files are read sequentially (4 MiB buffer,
  preserving the full-file fragment FNV check) without a whole-file vector.
  Canonical blocks are encoded by a fixed-ring bounded pool and drained
  strictly in block order; payload bytes append directly to the streaming m1
  member in 8 MiB batches, and only the 16 B/block directory (54.3 MB at 10 GB)
  spills to an unlinked temp before being copied into its member.
- **Streaming/parallel m13.** The ingest pass validates and counts all samples
  in range order and retains only the level-2 table (3.1 MB at 10 GB); no
  per-symbol sample vectors and no global sorts.  After the m13 directory
  header/counts/l2 table is written, fragment m13 slices are re-read in
  parallel and every entry is pwritten directly into its final member offset
  with per-segment CRC combination.
- **Streaming m11/m12 and context trailer.** m11/m12 are streamed from the
  journaled fragment slices in range order; the fold trailer's m20/m15 regions
  are streamed from the trailer file instead of loading 365 MB whole.
- **Parallel, temp-free m5.** The chi union sorts in memory when raw fits the
  grant, or into unlinked external chunk runs otherwise (generation workers now
  scale up to 32 with the memory budget held at `usable/2`).  A parallel count
  merge computes each position range's distinct count and starting global
  index/cursor; a second parallel merge encodes low/high Elias-Fano bit slices
  directly into the preallocated m5 member, merging only byte-boundary partials
  once.  The 21.4 GB replay-part temp write/read and the ~1 GB high-bit temp
  are gone; the member CRC is combined from per-range segment CRCs.
- **CRC/final hash.** `sxi::crc` is a slice-by-16 CRC-32 (same state) with
  `crc_combine`; Rust hashes the published output once (removed the duplicate
  full-file hash after rename and the duplicate resume pin hash).
- **Sorts verified monotonic.** Range-ordered m11/m12/m13 and block segment
  references are asserted monotonic instead of sorted in both the production
  and lab assembly paths.

No fragment format change, no new public command, no row spool, no materialized
sideband file, and no change to journal/adoption/refusal semantics.

## Exact validation

Release build from the worktree: `cd xsa && cargo build --release`.

### 100 MB journal/corruption gate

`python3 xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16
--workers 16 --lanes 16 --timeout 300 --resume-timeout 180 --evidence …`

- `rc=0`, exact pin/size `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  (91,598,584 B), 28/28 refusal checks refused by name, validated resume
  rewrote no artifact; `logs/stages.stderr` has one
  `RANGE_FRAG_ROUTE_BUILD builds=1`.
- 16/16 per-range context logs have `SIDEBAND_TIME` and `text_at_calls=0`; no
  `rows.*`, `sideband.*`, `*.transport`, or `*.runs` files.
- The test now also asserts the assembly instrumentation lines and
  `RANGE_FRAG_ASSEMBLE_HASH` are present.

### Cancellation

`python3 xsa/tests/range_fragment_cancel.py xsa/target/release/xsa --timeout 120`
— pass (`killed_helper` terminated `xsa`, `xsa_rc=1`, no survivors).

### Normal `XSA_BUILD_RANGE_FRAGMENTS=1` 100 MB regression

Fresh scratch one-command build (`16 groups / 16 lanes / target 1,000,000 /
grant 1 GiB`): `rc=0`, wall **32.32 s**, 273.78 user / 31.68 sys CPU, max RSS
16,183,756 KiB, index SHA
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
(91,598,584 B); assembly helper 1.581 s, hash 0.084 s; 16/16 contexts
`text_at_calls=0`; no rows/sideband/transport/runs files.

### 1 GB fresh exact production gate

`xsa build --pfp /tmp/raw1g --docs-map …/in/map --range-native-internal
/tmp/cols1g --range-native-work /tmp/m2-final-1g --range-native-fragments
--range-native-groups 64 --range-native-workers 8 --range-native-expand-lanes
16 --range-native-target 10000000 --range-native-grant 1073741824
--range-native-cap 1073741824 --expected-sha 5aa10bac… --expected-size 846903896`

- `rc=0`, exact pin `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`,
  846,903,896 B.
- Full build wall 5:22.57 (322.57 s) vs paired baseline 5:29.78 (329.78 s),
  full max RSS 20,580,340 KiB (dominated by the 4 GiB × 16 route lanes).
- Assembly helper: **12.698 s** (12.716 s coordinator wall), 88.09 user /
  21.11 sys CPU, max RSS **523,684 KiB**, `write_bytes=3,119,165,440`;
  final Rust hash 0.670 s.
- 64/64 context logs have `SIDEBAND_TIME` and `text_at_calls=0`; no
  rows/sideband/transport/runs files; `RANGE_FRAG_ROUTE_BUILD builds=1`.

### 10 GB exact assembly confirmation

Using the existing journaled 10 GB `production-10g` fragment/chi/trailer work
directory (`/tmp/xsa-frag-10g-e2e/range-fragment`), fresh output path, same
`assemble-native` command geometry (`grant=4294967296`, `lanes=32`):

- Exact canonical pin `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`,
  **7,780,454,408 B**.
- `rc=0`; 64 fragments / 372 external chi runs / 3,473,883,891 runs /
  99,899,961 m13 samples.

Paired same-host assembly-stage comparison (old bundle vs new bundle,
sequential, same inputs):

| | baseline | M2 |
|---|---:|---:|
| wall | 204.24 s | **90.17 s** (-55.8%) |
| user / sys CPU | 524.64 / 155.39 s | 868.61 / 204.64 s |
| avg occupancy | 3.32 cores | **11.89 cores** |
| max RSS | 15,204,472 KiB (14.50 GiB) | **2,065,064 KiB (1.97 GiB)** |
| write_bytes | 51,571,150,848 (48.0 GiB) | **29,250,314,240 (27.2 GiB)** |
| scratch peak (df delta, shared host) | 44,322,336,768 (41.3 GiB) | **25,942,446,080 (24.2 GiB)** |
| load avg before → after | 14.89 → 8.61 | 13.56 → 22.03 |

Paired 1 GB assembly-only comparison on the same work directory:

| | baseline | M2 |
|---|---:|---:|
| wall | 20.35 s | **13.62 s** |
| max RSS | 2,088,716 KiB | **525,684 KiB** |
| write_bytes | 5,477,830,656 | **3,119,157,248** |

The full 10 GB three-stage production build (plan + Wires + replay ≈ 46 min
and ~159 GiB baseline) was not rerun in this milestone; the exact 10 GB
assembly stage above plus the fresh 100 MB/1 GB full-pipeline gates cover the
changed path.  The 10 GB exact pin test remains ready to run end to end.

### Selftest

`range_fragment selftest /tmp/m2-selftest` passes, including new byte-wise CRC
reference and `crc_combine` concatenation checks; also verified the
`XSA_FINISH_CHI_SORTED_UNION=0` bitmap fallback at 1 GB (exact pin `5aa10bac…`).

## Instrumentation breakdown

1 GB assembly (`1g-final.assemble.stderr.log`, seconds):

- ingest 6.227 (meta/descriptors 0.488, block append+submit 4.161, m11
  scan 0.216, m12 scan 0.022, m13 scan 1.340; seq read/FNV 0.231 is nested
  inside those section scans);
  block encode worker sum 6.627, worker wait sum 90.148, pool drain 0.008.
- m1 directory finalize 0.013; chi generation 0.822, count merge 1.097,
  m5 encode 2.780 (direct pwrite 0.139, CRC combine/seal 0.004).
- m11 stream 0.101, m12 stream 0.007, m13 header 0.001, m13 parallel entries
  0.482, m20 0.074, m15 0.001, container finish/fsync 0.433.
- `CONTAINER_PROFILE`: 314 sequential calls, 445,736,724 B, pwrite 0.391,
  CRC 0.172, finish/fsync 0.431 (m5/m13 direct member writes are accounted
  inside their phase timings).

10 GB assembly (`10g-assembly-modified.stderr.log`, seconds):

- ingest 51.735 (block 36.521, m13 scan 11.913, meta 0.912, m11 2.183,
  m12 0.203; seq read/FNV 2.719 is nested inside those section scans); block
  encode worker sum 48.549.
- chi generation 7.976, count merge 5.446, m5 encode 14.010 (direct pwrite
  1.569).
- m11 0.935, m12 0.061, m13 entries 2.996, m20 0.423, m15 0.004,
  finish/fsync 1.935; `CONTAINER_PROFILE` pwrite 3.269, CRC 1.555.

## Memory / disk bounds

- Removed from anonymous RAM: m1 payload copy and `AssemblyResult` vector
  (`BlockResult results_` was ~547 MB at 10 GB alone), all m11/m12/m13 vectors
  (~6.6 GB at 10 GB), chi replay parts (21.4 GB) and the m5 high-bit temp.
- Fixed per-grant/per-lane bounds: external chi generation buffers are
  `usable/2` (2.0 GiB at 4 GiB grant); per-range chi merge arenas are capped at
  `min(1M values, budget/4/ranges)` (≤8 MiB/range, ~256 MiB at 32 workers);
  m1 payload buffer 8 MiB; block pool window `4 × lanes` small results;
  m13 worker buffers 256 × 8 KiB × lanes (≤64 MiB at 32 lanes); m5
  `RangeBitWriter` buffers 256 KiB × 2 × lanes (≤16 MiB at 32 lanes).
- Remaining corpus-proportional items are small: m13 level-2 table
  (~3.1 MB at 10 GB), the m1 directory spill (54.3 MB scratch), and the
  external chi sorted runs (21.4 GB peak scratch, one copy instead of the
  former run+replay+high-temp materialization).

## Tests / files

- `xsa/runtime/pfp/range_fragment.cpp` — streaming full assembly, parallel
  m5/m13, bounded block pool, instrumentation, lab sort removal.
- `xsa/runtime/bit6/sxi_format.hpp` — slice-by-16 CRC and `crc_combine`.
- `xsa/runtime/bit6/xsa_finish.cpp` — optional `ContainerOut` profile counters.
- `xsa/src/range_fragment.rs` — single final output hash, resume pin check
  without second hash, assembly/hash timing log.
- `xsa/tests/range_fragment.py` — asserts assembly instrumentation logs.

## Residual risks / next

- User CPU at 10 GB rose 524.6 → 868.6 s (second parallel chi merge + bit
  encoding), although wall fell 2.26× and occupancy rose 3.6×.  The largest
  remaining serial phase is the single-threaded fragment block ingest loop
  (36.5 s at 10 GB); batching block tasks or a lock-free ring would cut it.
- Full 10 GB production pipeline (plan/Wires/replay + assembly) should be
  rerun once on main after merge; this receipt certifies the exact 10 GB
  assembly stage.
- Scratch/df peak figures are 1 s samples on a shared host with other users;
  the 10 GB delta is large and directional, not a quiet-host headline.
