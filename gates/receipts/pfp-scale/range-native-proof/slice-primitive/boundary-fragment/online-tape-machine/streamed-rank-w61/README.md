# W61: streamed shared occurrence-rank store writer + corrected sizing/selection seam

Base: `main` `17d37a83` (`docs: dispatch W60-W65 fleet for compact parse, rank
store, single-order, assembly, Route`). Isolated worktree; **no push/merge**; no
Emender/Tier-2/Architecture-B edits; **no product code, default builder,
product flag/gate, accepted artifact or call-site changed**. No 10 GB/100 GB
runs: read-only fixture, 100 MB and 1 GB inputs. Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/online-tape-machine/streamed-rank-w61/`.

The prototype remains private and lab-only:

```
compile: -DPFP_ONLINE_RADIX_RANK -DPFP_RANK_METADATA_CACHE   (lab only)
runtime: PFP_ONLINE_RADIX_RANK=1                              (lab refuses exit 75 otherwise)
```

`xsa/runtime/rolling/online_radix_rank.hpp` is included only by
`xsa/tests/online_radix_rank_lab.cpp` / `online_radix_rank_gate.py`; the W59
source scan again refuses any other `xsa` reference. The only source edits are
those three private files (no W30 allowlist entry was needed this lane).

## 0. Result in one short paragraph

W59 proved exact online census/selection and byte-identical XSRKMC01 caches, but
the rank cache prototype still materialised `vector<Record>`/`vector<Group>`
and a 4-byte `rank -> slot` array (`VmHWM` 5,626,444 KiB at 1 GB). W61 replaces
that writer with a **bounded streamed page writer**: needed ranks are routed
through rank-chunk temp buckets, processed in bounded leaf windows in global
rank order, PLCP is computed through a bounded 64 MiB raw page cache, and
canonical XSRKMC01 record/group pages are emitted directly as ranks/groups
complete. Output is **byte-identical to the W35/W52/W59 oracle** at the
fixture, 100 MB and 1 GB (`full` shared union and partial band-0:
`ca725f47…`/`146,677,760 B`, `35cc6c90…`/`1,449,984,000 B`, band-0
`ad27aaad…`/`772,481,024 B`), with `1 GB` `VmHWM` **185,840 KiB (0.177 GiB)
vs 5,626,444 KiB** (30.3x lower), bounded writer state (10.42 MB leaf window,
4.00 MB bucket buffers, 0.52 MB group tree, 64 MiB raw page cache, 11.9 MB
bitmaps), and temp scratch **635.7 MB peak** (full union) / 435.0 MB (band 0)
deleted as consumed. `XSBANDS2` selection output remains SHA-equal to the fresh
W33 oracle at all 12/100 MB and 23/1 GB bands; census/plan parity is unchanged.

The accounting correction is material: the W59 "4-field minimal record =
~109.4 GB at 100 GB" projection assumed 4-byte uniform fields. The canonical
`field_bytes_for()` rule selects **8-byte fields whenever `n`, `m` or `k` >=
2^32**; at 100 GB `n=1e11` and at Pile `m≈41.6e9`, `k≈33.1e9`,
`n=1.30791e12`. Therefore the same 4-field minimal layout is **218.52 GB at
100 GB** (uniform 8-byte; 6.90x additive against the W53 471.711 GB target,
6.86x net replacing its 3.755 GB rank window) or **162.26 GB** with a
mixed-width layout (`u32` ordinal/successor, `u64` position/plcp; ~6.34x
additive). At Pile all fields need 8 bytes, so the minimal shared store is
**2.858 TB**, not 1.431 TB: W53's 6.057 TB target becomes **~8.915 TB = 6.82x**
(still below the 8x hard bound, above the 4.63x target). The W59 5.81x gap was
the 4-byte-field nominal case (`~109.2 GB` by exact page geometry, 109.4 GB by
W59's estimate); all cases are below 8x but the true field-width correction
must be carried before S1/S2. Rank-chunk/64-bit addressing removes the dense
`m*4` slot array (166.28 GB at Pile): a 262,144-rank chunk directory is
2,537,280 B at Pile plus a 10.49 MB leaf window, and the paged shared-store
window measured 8 pages / 64 KiB credit for a 4,096-rank window (13 page
loads / 106,496 B) at both scales. No separate per-band closure was built.

## 1. Streamed canonical XSRKMC01 page writer

Implementation (`online_radix_rank.hpp`, private W61 block):

* **Type metadata cursor** (`TypeCursor61`): full union streams vocabulary
  offsets + `phrases.ref` only (no payload, no materialised union type list);
  partial bands stream the `XSBANDS2` selection file. One pass marks selected
  ranks and predecessor base bits and totals group payload/RMQ counts; a second
  cursor feeds group RMQ emission in head order.
* **Pass 1**: sequential occurrence permutation check and closure set
  (`selected`, `base` selected+predecessors, `extra` successor/predecessor
  discovered in text order). Three bitmaps (`selected/base/seen`), 11.9 MB at
  1 GB (one fewer than W59); freed before emit. `need = base | extra`; base
  ranks/extras match W59 exactly.
* **Pass 2**: routes each complete needed record (rank, ordinal, position,
  successor, type_id) into bounded rank-chunk temp buckets. Root fan-out and
  recursive sub-chunks are bounded to <=256 bucket writers and <=16 MiB of
  bucket buffers; a record is `5 * field_bytes` (`20 B` at 1 GB). The
  successor is resolved with one pending record; no rank->slot array exists.
* **Emit**: processes rank-chunk files in ascending rank order. Each leaf loads
  at most `leaf_span_target` ranks into a value-initialised leaf window
  (10.42 MB peak at 1 GB; 262,144-rank target), then emits records in rank
  order. Record pages are filled sequentially (`8,152 B` payload, exact
  40-byte page headers/checksums) and written to their final offset; PLCP uses
  a bounded clock-eviction 4 KiB raw page cache (64 MiB credit) instead of an
  input-sized mapping; group RMQ trees are built in a reusable buffer (0.52 MB
  max at 1 GB, credit-checked) and appended to group pages in group order.
* **Finalize**: sequential read-back verifies every page header/kind/payload/
  checksum and computes the exact whole-file FNV-1a digest, then builds the
  exact 32 KiB header (skeleton/stride/record/group sparse page index derived
  from the known geometry, no all-page index array) and verifies via the W35
  `rankcache::Reader --verify`. Partial output is unlinked on every refusal.
* **Named refusals** exercised on the fixture: `leaf_credit_exceeded`,
  `bucket_credit_shortfall`, `temp_cap`, `raw_cache_credit`,
  `group_tree_credit`, `cache_cap`, `bitmap_credit_exceeded`,
  `bucket_buffer_extent`, `invalid_control`; existing stream/format refusals
  (`rank_stream_duplicate_rank`, `rank_stream_rank_permutation`,
  `rank_pass2_fill`, `rank_group_extent`, `group_payload_total`,
  `temp_extent`, `page_checksum`, `index_extent`, ...) remain active.

Measured at fixture/100 MB/1 GB (`taskset -c 0-7`, host load 28.03→215.41 on
256 vCPUs; single-threaded lab, contended host, directional timings only):

| quantity | 100 MB | 1 GB |
|---|---:|---:|
| streamed file bytes / SHA-256 | 146,677,760 / `ca725f47…` | 1,449,984,000 / `35cc6c90…` |
| exact vs W35/W52/W59 oracle | **byte-identical** | **byte-identical** |
| partial band-0 bytes / SHA-256 | 127,369,216 / `ad27aaad…` | 772,481,024 / `10c925a2…` |
| band-0 exact vs W35/W52/W59 builder | **SHA-equal** | **SHA-equal** |
| records / groups / RMQ values | 3,170,531 / 2,689,467 / 6,661,792 | 31,784,026 / 25,336,659 / 68,289,896 |
| field bytes / record bytes | 4 / 24 | 4 / 24 |
| occurrence passes / stream bytes | 2 / 101,456,992 | 2 / 1,017,088,832 |
| raw LCE calls / bytes | 3,170,530 / 135,238,448 | 31,784,025 / 1,758,157,542 |
| geometry / pass1 / pass2 s | 0.075 / 0.092 / 0.195 | 0.617 / 1.874 / 3.809 |
| emit / finalize s (incl. verify) | 3.110 / 0.418 | 48.970 / 3.690 |
| streamed total s | 5.77 | 73.46 |
| legacy W59 closure+write total s | 4.56 (writing materialised) | 58.71 (writing materialised) |
| streamed `VmHWM` | **91,548 KiB** | **185,840 KiB** |
| legacy W59 `VmHWM` | 595,200 KiB | 5,626,444 KiB |
| bitmap bytes (3 bitmaps) | 1,188,984 | 11,919,048 |
| raw page cache credit / page loads / bytes | 64 MiB / 727,132 / 2.978 GB | 64 MiB / 23,436,827 / 95.997 GB |
| leaf peak / leaf credit | 9,755,480 / 32 MiB | 10,421,000 / 32 MiB |
| root buckets / bucket buffers / credit | 13 / 425,984 / 16 MiB | 122 / 3,997,696 / 16 MiB |
| group tree peak / credit | 65,536 / 64 MiB | 524,288 / 64 MiB |
| temp peak / written / read | 63,410,620 / 63,410,620 / 63,410,620 | 635,680,520 / 635,680,520 / 635,680,520 |
| finalize read-back / verified pages | 146,644,992 / 17,901 | 1,449,951,232 / 176,996 |

The raw page cache is the residual cost of eliminating the input-sized mapping:
the 1 GB emit does ~23.4 M `pread` page loads (~96 GB copied from the file/page
cache, mostly system time). It is bounded (64 MiB), exact, and replaces W59's
1.8 GB record vector + ~2.4 GB group vector + 127 MB slot array; a production
rank/lift stage should issue LCE from a bounded raw window or lift stream.

## 2. Shared minimal occurrence-rank store sizing and corrected accounting

W59's minimal record (4 fields: `ordinal, position, successor, plcp`; rank and
type derived from dense order and group intervals; group header 3 fields +
`2*base` RMQ values) is implemented as sizing/accounting helpers and measured:

| item | measured 100 MB | measured 1 GB | 100 GB projection | Pile projection |
|---|---:|---:|---:|---:|
| canonical XSRKMC01 file (6-field record, 4-field group) | 146.68 MB | 1.450 GB | 145.00 GB | 1.896 TB |
| minimal 4-field store, **fb=4 (nominal W59)** | 110.27 MB | 1.0916 GB | **109.16 GB** (W59 est. 109.4) | 1.428 TB |
| minimal 4-field store, **fb=8 (required geometry)** | — | 2.1852 GB (same counts) | **218.52 GB** | **2.858 TB** |
| minimal 4-field store, **mixed width** (u32/u64) | — | — | **162.26 GB** | **2.858 TB** |
| W53 target union baseline | — | — | 471.711 GB (4.717x) | 6.057 TB (4.631x) |
| target + corrected uniform-8 minimal store | — | — | **690.23 GB = 6.90x** (net 6.86x) | **8.915 TB = 6.82x** (net 6.81x) |
| target + corrected mixed-width store | — | — | **633.97 GB = 6.34x** (net 6.30x) | 8.915 TB = 6.82x |
| W53 8x hard bound | — | — | 800 GB | 10.463 TB |

\* W59 100 MB `min_file_bytes_estimate` used W52 page overhead; exact minimal
page geometry is 110,272,512 B at 100 MB and 1,091,616,768 B at 1 GB (W59
estimates 110,555,644 B / 1,094,365,156 B, ~0.28 MB / ~2.75 MB higher from
W52 overhead).
The 100 GB/Pile numbers use the W59 linear projection from measured 1 GB
counts (`scale = target_raw / 1 GB raw bytes`), not a 100 GB/Pile run.

Reasons for the correction:

* `rankcache::field_bytes_for(n,m,k,terminal)` picks 4 bytes only when all
  three are `< 2^32`. At 100 GB `n=100,000,000,000`; at Pile `n=1.30791e12`,
  `m≈41.57e9`, `k≈33.14e9`. Uniform 4-field records are therefore **32 B**,
  not 16 B, and group fields/`RMQ` values are 8 B.
* 100 GB mixed-width option: record `ordinal:u32, position:u64,
  successor:u32, plcp:u64` = 24 B; group header `type_id/head/freq` = 12 B
  (all < 2^32 at 100 GB); RMQ leaves 8 B. That yields 161.32 GB data /
  **162.26 GB** exact paged file vs 218.52 GB uniform.
* Pile has no mixed-width saving (all fields require 8 B): 2.858 TB.
* Ranking/ranking window: W53's 3.755 GB rank-cache window is replaced by the
  shared store; net figures subtract that window. The W59 selection-window
  correction remains 1.53x (5.684 GB vs 3.713 GB at 64x40 M rows) and is not
  folded into the union above (it would add ~1.97 GB at 100 GB).

## 3. Bounded paged access/window and 64-bit/chunked rank addressing

* **Paged window measurement**: existing W35 `rankcache::Reader` with
  `shared_mode`, `cache_pages=8` (64 KiB credit) read a sorted 4,096-rank
  window (`stride=1`) from the streamed store at both scales: 13 page loads /
  106,496 B, all 4,096 ranks found, index stride 4 (100 MB) / 64 (1 GB).
  The shared store therefore supports bounded Route/Emit windows without
  per-band closure; no per-band closure was built (W59 measured independent
  per-band minimal closure at 17.95 GB cumulative / ~45.9 GB 64-band window at
  1 GB, 12.2x the 3.755 GB W53 assumption).
* **Rank-chunk/64-bit addressing**: the writer uses 64-bit rank arithmetic and
  never allocates a dense `m*4` slot array. `rank_chunk_plan61` and the
  `sizing` lab command exercise the same directory/leaf plan at Pile geometry
  (`m=41,570,617,801`): chunk `262,144` ranks -> 158,580 chunks, directory
  **2,537,280 B** (2 x 8 B/chunk) + 10,485,760 B leaf window, versus
  **166.28 GB** for dense 4-byte slots (332.56 GB 8-byte). At 100 GB the same
  plan is 194,000 B directory + 10.49 MB leaf. The writer's actual leaf peak
  at 1 GB is 10,421,000 B; its temp rank buckets are 635.7 MB peak (not a
  production format; a production fold should reuse the same chunk routing
  with bounded spill/credit, or write directly from the PFP rank stage).

## 4. Online census+selection integration seam

`XSBANDS2` output is still exact: 12/12 (100 MB) and 23/23 (1 GB) selection
files SHA-equal to the fresh W33 oracle (`files_sha256_equal_w33_oracle=true`);
fresh plan equality, census/W30 pair equality, equal-key closure and
refinement probes all pass unchanged (see `summary.json`).

How to fold without W30 directory/temp or a new builder/flags:

1. Inside the existing PFP naming/type stage, accumulate the fixed
   `1,052,672 B` first/two-byte census bucket (already a sequential type scan;
   no directory table), plan complete-byte-key superbands, and on only
   oversized prefixes accumulate the `4,112 B` refinement buckets.
2. Append compact delta-varint `XSBANDS2` type selections directly into the
   existing band ring / per-band buffers as types are named; finalize headers
   and hand each band to emit. Delete each band's selection scratch after
   emit. This removes the W30 `XSRDIR01` directory (20.4 GB at 100 GB; 266.5 GB
   at Pile) and dispatch temp (40.1 GB / 524.2 GB) plus W33 `select-all`.
3. Feed the same sequential text-order occurrence `(type_id, rank, position)`
   events from the PFP rank/lift stage into the W61 streamed shared rank-store
   writer once; do not rebuild per-band closures. Read rank metadata through
   the bounded page window (`Reader`/chunk plan) and delete rank scratch per
   band. Keep the existing `xsa build` default path; this is an internal fold,
   not a flag or alternate builder.

Disk/time envelope measured for this seam: census bucket fixed 1.05 MB;
selection files 145.03 MB / 2.220 GB (100 MB / 1 GB) with per-band temp peak
13.6 MB / 109.3 MB; streamed shared store 146.68 MB / 1.450 GB plus temp peak
63.4 MB / 635.7 MB and finalize read-back 146.6 MB / 1.450 GB; writer-bound
RAM 91.5 MB / 185.8 MB `VmHWM`. Remaining W53 gap: **6.90x uniform-fb8**
(6.86x net) or **6.34x mixed-width** at 100 GB, and **6.82x** at Pile; under
the 8x hard bound but above the 4.63–4.72x target, so S1/S2 must budget the
8-byte field width (or adopt the mixed-width 4-field format) and page/chunk
the shared store.

## 5. Limitations, risks and open questions

* Projections are linear from measured 1 GB counts, not 100 GB/Pile runs.
  Host load was 28.03→215.41 on 256 vCPUs; all timings are single-threaded
  directional and taskset `0-7` was used for the full final gate.
* The raw LCE page cache trades input-sized mapping for bounded memory; at
  1 GB it costs ~23.4 M page loads / ~96 GB copied / ~49 s emit. Production
  should use a bounded raw window or the PFP rank/lift stream's own LCE.
* The occurrence closure still has O(m) bitmaps (3 x m/8 = 15.6 GB at Pile)
  and the lab's partial-band path reads selection types; full union streams
  type metadata from columns. Production must keep bitmaps bounded/chunked
  (or validate rank permutation in the rank stage) before Pile.
* Temp rank buckets (635.7 MB at 1 GB full union; 435.0 MB band 0) are a lab
  routing mechanism, not a production artifact; they are bounded, deleted as
  consumed, and capped by `--temp-cap` with named refusal.
* The minimal 4-field/mixed-width format is sized and planned, not yet
  emitted as a separate production file; W61 emits canonical XSRKMC01 for
  byte-identical parity. No per-band closure, no W30 directory/temp fold and
  no product call-site/flag change were made.
* `docs/remaining-work-plan.md` was read; no plan/docs file was modified by
  this lane.

## 6. Reproduce

```
taskset -c 0-7 python3 xsa/tests/online_radix_rank_gate.py --profile all \
  --w33-select-oracle --work /tmp/w61-final-work --evidence <receipt>/evidence
```

The gate compiles the private lab and W30/W33/W35 oracle labs, runs the
fixture phase (streamed full/band-0 exactness, all nine named refusals,
sizing/chunk helper, W30/W33/census/equal-key checks), then the 100 MB and
1 GB read-only phases: W30 directory build/verify, online census/plan/selection,
fresh W33 plan and selection SHA comparison, legacy W59 rank cache exactness,
streamed full-union and band-0 exact SHA/bytes/digest parity, bounded rank
window probe, minimal sizing/rank-chunk projections, per-band closure counts,
and window-union audits. `commands.txt`, `source.sha256`, `summary.json`,
`accounting.json`, `evidence/` logs and loadavg snapshots are in this receipt.
