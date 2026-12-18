# W30: compact persistent shape↔radix directory for lexical superbands

Base: main `21314884` (W28 receipt merged; W29 not depended on). Isolated
worktree only; no push/merge. No Emender/Tier-2/Architecture-B edits. Default
build/runtime path, public `xsa` surface, pins, journal v4, chi-only writer,
tail-v2 and all accepted artifacts are unchanged. The prototype is behind a
private compile+runtime gate:

```
compile: -DPFP_SHAPE_RADIX_DIRECTORY   (private header/lab only)
runtime: PFP_SHAPE_RADIX_DIRECTORY=1   (lab refuses otherwise with exit 75)
```

The private header `xsa/runtime/rolling/shape_radix_directory.hpp` is included
only by `xsa/tests/shape_radix_directory_lab.cpp` and
`xsa/tests/shape_radix_directory_gate.py`; no product source, `xsa` command or
build script references it (`private_header_references=[]` checked by the
gate).

## 1. Contract

A descriptor **shape** is one owned `(type_id, off)` of a vocab entry; its
complete finite key is the suffix of the vocab payload at `off` (owned width
plus the 8-byte overlap, or finite to the type end for the unique terminal
type), its row weight is `freq[type_id]`, and its rank group is the contiguous
global rank interval `head..after_head` from the frequency prefix sum.  The
directory is built in **one sequential `vocab`+`phrases.ref` pass** over all
owned shapes and supports exact selection/streaming of shapes in any
complete-finite-key interval `[key_lo,key_hi)` or radix prefix (an all-0xff
prefix has an unbounded upper bound).  Equal complete finite keys are closed by
the total-order predicate `key_lo <= key < key_hi`; they can never straddle a
strict bound.

The directory stores no occurrences, inverse, raw text, View, Route or global
postings.  Build and selection open only `vocab` and `phrases.ref` (the gate
proves this by passing a directory containing regular-file hardlinks to those
two files only; `parse.u64`, `inverse` and the raw text are never opened; `n`
is taken from the raw file size outside the lab).

### File format (`XSRDIR01`, version 1, deterministic)

One private scratch file (`0600`, same directory as `--out` result) with a
fixed 32 KiB header region followed by fixed 8 KiB pages:

* **Header region (32 KiB)** — `DirHeader` (magic `XSRDIR01`, version,
  `page_bytes`, `header_bytes`, `block_types`, `n, m, k`, `descriptors`,
  terminal type/width, END-predecessor byte, section counts, `list_cap`,
  `broad_lists`, `list_entries`, whole-file data `digest`, header checksum) and
  the 256 fixed `FirstNode` radix nodes (first-byte census `desc`/`rows`,
  dispatch region offset/bytes/low-byte width/EF width, sparse child slice,
  broad flag).  Header checksum = FNV-1a over the whole 32 KiB with the
  checksum field zeroed.
* **Data pages (8 KiB each)** — 40-byte `PageHeader` (magic `XSRDPG01`, kind,
  absolute page index, `payload_bytes`, per-page FNV-1a checksum over header
  with checksum zeroed plus the full 8152-byte payload) + payload.  Pages are
  stored in three sections, in this exact order:
  1. **Type-block table** (kind 2): one 16-byte `BlockEntry {head_base,
     freq_sum}` per block of `block_types` types (default 16). `head_base` is
     the global head rank of the block's first type; `freq_sum` is the sum of
     occurrences in the block. Selection resolves each candidate type's exact
     head rank from `head_base` plus its block's refs frequencies; the
     `freq_sum` is verified against the columns on every block load.
  2. **Sparse radix census children** (kind 1): sorted 24-byte
     `ChildEntry {desc, rows, key=(first_byte<<8)|second_byte}` for every
     nonzero two-byte prefix (18,888 entries on 100 MB, 25,870 on 1 GB).
     Shapes whose complete key is one byte long (the unique terminal type's
     last offset; `short_key_desc=1`) are counted only in the first-byte node,
     so `first[b] = Σchildren(b) + short[b=end_pred_byte]`.  Exact census
     lookup is O(1) for 1-byte prefixes and binary search over ≤256 children
     for 2-byte prefixes; deeper prefixes report `exact=0` and stream.
  3. **First-byte dispatch lists** (kind 3): byte stream of 256 concatenated
     Elias-Fano regions, each region = `low_bytes` packed L-bit lows followed
     by `high_bytes` unary high buckets, with
     `L = argmin_L ceil(nL/8)+ceil((n+((k-1)>>L))/8)` and
     `H=(k-1)>>L`.  A list holds the ascending type ids whose owned payload
     contains that first byte (deduplicated per type). Lists exceeding the
     optional per-list `--list-cap` are marked `FLAG_BROAD`, their region is
     dropped, and any query touching a broad first byte falls back to the
     exact sequential stream scan.
* **Digest** = FNV-1a over every 8 KiB data page in file order.  Total file
  size is exactly `32768 + (block_pages+child_pages+dispatch_pages)*8192`.

### Build (one pass, bounded memory)

`stream_columns` streams `phrases.ref` sequentially and reads the vocab offset
header and payload streams sequentially (two sequential readers over `vocab`;
no mmap, no random access).  Per type the builder updates the fixed 1 MiB
two-byte census table, the 256-bit per-type byte mask, the per-block
head/freq summary (streamed directly into block pages as they fill), and
appends one varint delta per distinct byte into 256 temporary list files with
4 KiB buffers.  After the vocab/refs pass: census pages are written, Elias-Fano
regions are encoded from the temp files (two sequential temp passes per list,
still no vocab/refs read), the header is written, and temp files are unlinked.
Fixed build working set is 4 MiB (`BUILD_MIN_CREDIT`; measured peak RSS 4096
KiB on both fixtures).  Temporary encoded-list disk was 41.2 MB (100 MB) /
400.8 MB (1 GB) and was removed before gate completion (no residue).

### Selection (exact, no full-vocab rescan for narrow partitions)

1. Candidate first bytes from `[key_lo,key_hi)`: `lo_b = key_lo.empty()?0:
   key_lo[0]`; `hi_b = key_hi.empty()?255 : key_hi.size()==1 ?
   key_hi[0]-1 : key_hi[0]`.  Any key satisfying the interval has first byte in
   `[lo_b,hi_b]`; the exact total-order predicate is then applied to every
   candidate shape.  (Since all keys are nonempty, a length-1 upper bound
   excludes its byte entirely.)
2. **Dispatch path**: when no candidate first byte is broad and the sum of
   candidate list entries is `≤ max(k/16, 1024)`, open an Elias-Fano cursor per
   candidate list and merge them in ascending type order (min-heap, dedupe
   equal types across lists).  Each candidate type's refs block is `pread` once
   (≤B refs entries, verified against the directory `freq_sum`); its vocab
   offset header entry and payload are `pread`; the payload suffix keys are
   filtered exactly.  Heads come from the block table plus the refs block.
3. **Streaming fallback**: if any candidate first byte is broad, or the
   candidate list entry sum exceeds the admission limit, stream all types
   sequentially (same sequential reader as build), validate every block boundary
   head/freq against the directory, and filter exact keys.  This is the bounded
   radix-partition dispatch/streaming selector: it is exact and reads the whole
   columns (identical asymptotic work to the W28 full scan) for broad
   partitions, while narrow partitions avoid rescanning the vocabulary.
4. Terminal/END rules: the terminal type is the unique type with
   `width == n - p`, `freq == 1`, `payload_len == width` (no 8-byte overlap);
   its shape keys are finite to the payload end (the unique one-byte key is its
   last offset).  `end_pred_byte = payload[width-1] = raw[n-1]` is stored in
   the header and matches the W28 row-0 END-predecessor `row0_b`.
5. Bounded reader: an LRU page window of `--cache-pages` (default 8, max 64)
   pages of 8 KiB under an optional `--credit` byte budget; `--verify-digest`
   forces a full digest pass.  Refusals are named on stderr
   (`PFP_SHAPE_RADIX_DIRECTORY_REFUSED kind=...`).

### Why not a per-shape (D-size) directory?

There are `D = 95,434,516` shapes (100 MB) and `938,179,281` (1 GB). A
per-shape directory mapping every shape to its radix class needs at least one
radix byte per shape (`95.4 MB` / `938.2 MB`, already 4.4×/4.6× our file) and
with coordinates (delta-coded type id + offset ≥5 B/shape) `477 MB` / `4.69 GB`.
That is D-scale and rejected.  The prototype therefore stores the compact
radix dictionary (first/two-byte sparse census + per-type first-byte dispatch
in Elias-Fano + block head table), which is corpus-scaling at ~0.23 bytes/shape
(0.104–0.107 of the vocab+refs columns) rather than postings, and offers an
optional per-list cap for a bounded-disk mode (measured below).  A depth-2
(first-two-byte) dispatch would hold 78.4 M / 769.4 M `(type,bigram)` pairs
(vs 40.8 M / 396.9 M byte pairs), so only the first-byte dispatch is stored and
multi-byte prefixes inside a common first byte use the exact streaming filter.

## 2. Measured results

Timings were taken on a shared host (loadavg 45-56 at start, recorded in
`summary.json`); they are directional and not a controlled speed claim.  Pair
dumps were only used for equality checks and timed separately; the `select_s`
and `ref_s` columns are in-process wall time without dumping.  The reference is
the W28-equivalent full-vocab/refs selector (same selection predicate as W28
`scan_manifest`, sequential scan without W28's rank-map/view build).

### Directory size and build

| Fixture | shapes D | columns bytes | directory bytes | ratio | bytes/shape | dispatch bytes | block table | census children | build pass s | finalize s | build total s | temp bytes | peak RSS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 MB | 95,434,516 | 203,013,196 | 21,643,264 | 0.1066 | 0.227 | 18,346,352 | 331 pages (2.71 MB) | 18,888 | 1.396 | 0.648 | 2.052 | 41,189,569 | 4 KiB |
| 1 GB | 938,179,281 | 1,951,645,641 | 203,776,000 | 0.1044 | 0.217 | 176,746,670 | 3,112 pages (25.5 MB) | 25,870 | 12.380 | 6.069 | 18.457 | 400,804,270 | 4 KiB |

Second builds are byte-identical (`sha256` 100 MB
`c35513ff1a5d8ea2f8bdb00322d0558afeeb01521020c45abaf2f19396e3c761`; 1 GB
`f9294e5f454eec13a6a7bfcdf49ee598b886beb356e2e2b22301d2206b0b9ad6`).
`verify` (all page checksums + whole digest + census partition + block head
progression + full Elias-Fano decode of every list) passed: 100 MB 0.60 s
(5,332 pages), 1 GB 5.57 s (49,863 pages).

### W28 prefix `[empty, 0a)` — exactness and selection vs full-vocab scan

| Fixture | shapes | descriptors | rows | selected types | rank_count | select s | ref scan s | col bytes sel / ref | ratio | types scanned / k | dir page bytes | dispatch logical |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 MB | 78,718 | 78,718 | 85,780 | 24,920 | 27,589 | 0.140 | 0.596 | 5,661,060 / 203,013,196 | 0.0279 | 24,920 / 2,689,467 (0.93%) | 3,022,848 | 27,075 |
| 1 GB | 787,010 | 787,010 | 952,165 | 227,571 | 281,716 | 1.306 | 5.849 | 48,216,379 / 1,951,645,641 | 0.0247 | 227,571 / 25,336,659 (0.90%) | 27,828,224 | 248,957 |

Exact pair sets (sorted `(type_id, off)`) match the reference byte-for-byte
(`sha256` 100 MB
`62924794a20c501f99af2762947939013a6809109e004a0527b3fce5706a9308`; 1 GB
`2db32cbc2fb50bb07d3e2059b89728324515f543c14847562cf677cd00067878`), and dual
FNV hashes + all counts/type/rank fields match.  W28 manifest parity for the
prefix holds on all 17 compared fields on both fixtures (`descriptor_count`,
`descriptor_rows`, `type_count`, `type_lo/hi`, `rank_lo/hi/count`,
`excluded_descriptors/rows`, `last_included_key_hex`, `terminal_type`,
`end_pred_byte`, `n`, `m`, `k`, `descriptors`).

### Interval/prefix battery (all exact vs reference)

100 MB (pair dumps compared exactly for ≤2 M shapes; dual FNV + counts for
larger):

| query | mode | shapes | select s | ref s | col ratio | exact |
|---|---|---:|---:|---:|---:|---|
| prefix `09` | dispatch | 78,709 | 0.060 | 0.862 | 0.0279 | dump sha |
| prefix `01` | dispatch | 9 | 0.001 | 0.854 | 0.00002 | dump sha |
| interval `["", "0c")` | stream_scan | 1,111,927 | 0.616 | 0.551 | 1.000 | dump sha |
| interval `["09", "0c")` | stream_scan | 1,111,918 | 0.857 | 0.899 | 1.000 | dump sha |
| equal-key `[K9, K9+00)` (80 dup shapes) | dispatch | 80 | 0.061 | 0.918 | 0.0279 | dump sha |
| `[empty, K9)` | dispatch | 3,021 | 0.052 | 0.515 | 0.0279 | dump sha |
| prefix `1e` (END-predecessor byte) | dispatch | 16,485 | 0.051 | 0.928 | 0.0324 | dump sha |
| prefix `65` (common `e`) | stream_scan | 8,100,698 | 1.122 | 1.111 | 1.000 | dual FNV |
| prefix `6520` (deep inside `e`) | stream_scan | 2,205,092 | 1.109 | 1.109 | 1.000 | dual FNV |
| full `[empty, empty)` | stream_scan | 95,434,516 | 3.622 | 3.764 | 1.000 | dual FNV |

1 GB: prefix `09` 786,760/0.533 s/ref 8.284 s/col 0.0247; prefix `01` 125/
0.002 s/ref 8.043 s; equal-key boundary `[K,K+00)` 1 shape/0.533 s/ref 9.145 s;
`[empty,K)` 787,009/0.515 s/ref 6.883 s; prefix `1e` 164,240/0.537 s/ref 8.670 s
(all pair dumps equal).  Equal-key closure on the real fixtures: 100 MB
`K9 = 09090909097d0a0909` has 80 shapes, all selected by `[K9,K9\x00)`, none by
`[empty,K9)`, and `[empty,K9)` (3,021) + `[K9,empty)` (95,431,495) partitions
`D = 95,434,516` and `n = 100,000,503`; 1 GB boundary key `K` is 1 shape and
`[empty,K)` + `[K,K\x00)` = W28 prefix 787,010 shapes/952,165 rows.

### Census lookup

1,000,000 lookups cycling 6 prefixes: 9.1 ns/op (100 MB, 1 child page load) and
7.3 ns/op (1 GB); 1-byte and 2-byte census counts equal exact selection counts
for `09`, `65`, `6520`, `ff`, `0a`; 3+ byte prefixes report `exact=0`.

### Bounded capped-list modes (measured limits)

| Fixture | list cap | broad lists | file bytes | dispatch bytes | W28 select | broad `e`/space select |
|---|---:|---:|---:|---:|---|---|
| 100 MB | 30,000 | 90 | 4,014,080 | 799,776 | dispatch, 0.055 s, exact | stream_scan fallback, 1.118 s, exact |
| 100 MB | 100 | 186 | 3,211,264 | 1,317 | stream_scan fallback, 0.490 s, exact | stream_scan fallback, 1.080 s, exact |
| 1 GB | 300,000 | 90 | 34,283,520 | 8,082,476 | dispatch, 0.498 s, exact (pairs equal full dir) | `20` stream_scan fallback, 156,799,290 shapes, descriptors/rows equal census, 12.84 s |

The capped directory floor is the block head table (2.71 MB at 100 MB / 25.5 MB
at 1 GB, `--block-types` configurable) plus header/census (~0.5–0.7 MB).
**Honest limit:** dispatch accelerates only narrow first-byte partitions
(roughly ≤ `k/16` candidate type entries).  For a common first byte (`e`,
space), a multi-byte prefix inside a common first byte, or any interval whose
candidate byte range covers many common bytes, selection is the exact
sequential stream scan over all vocab/refs: same work/bytes as the W28 full
scan (`col_ratio=1.0`) and slightly slower/faster within noise.  It never
rescan-avoids a broad partition with this compact directory.

## 3. Refusals and corruption matrix

Synthetic fixture (12 types, n=1000, duplicate 9-byte key `09DUPKEY99` in 3
shapes across 2 non-terminal types and the terminal type, multi-byte `e `
prefixes, 0xff keys, END-predecessor `0x39`), built twice byte-identically and
exercised with 44 interval/prefix pair-set checks (default and `--list-cap 3`
broad fallback):

* runtime gate: missing/`0` `PFP_SHAPE_RADIX_DIRECTORY` → exit 75 named;
  compile without `-DPFP_SHAPE_RADIX_DIRECTORY` fails with the private-header
  message;
* controls: `--cache-pages 0`/`65` → `invalid_control`; `--cache-pages 8
  --credit 1024` → `credit_shortfall`; `--build-credit 1024` →
  `build_credit_shortfall`; `--block-types 0`/`5000` → `invalid_control`;
  `--max-dir-bytes 1024` → `directory_cap` (no partial output left);
  wrong columns geometry → `columns_refs_geometry`; `--expect-n` mismatch →
  `geometry_n`;
* corruption: header magic, header version, header checksum, page magic, page
  index, page checksum, truncated, extra byte, digest-only (header rehashed so
  only the whole-file digest fails), block `freq_sum` (page checksum + digest
  rehashed so only directory-vs-columns block validation fails), dispatch
  Elias-Fano payload corruption (page checksum + digest rehashed so only
  monotone/extent decode fails) — all refused by name;
* main fixture spot checks: header magic/version, page magic/checksum,
  truncated, extra byte on both fixtures;
* no `rows.*`, `sideband.*`, `*.transport`, `*.runs` or `*postings*` under the
  work tree; temp list directory empty after build.

## 4. Lean invariant and reproduce

`lean/ShapeRadixDirectory.lean` (registered in `lean/lakefile.lean`) contains
core-Lean-only invariants for the census/row/descriptor partition identities,
Elias-Fano low/high byte region split, block head progression/composition,
narrow-vs-broad list admission, bounded page-window credit and shortfall
refusal, and streaming selection partition.  No Mathlib, no `sorry`, no new
axioms; `lake build ShapeRadixDirectory` passes.

```
# private lab compile
g++ -O2 -std=c++20 -DPFP_SHAPE_RADIX_DIRECTORY -I xsa/runtime \
  xsa/tests/shape_radix_directory_lab.cpp -o /tmp/shape_radix_directory_lab

# synthetic-only gate (exhaustive refusals/corruption/duplicate-key checks)
python3 xsa/tests/shape_radix_directory_gate.py --compile \
  --raw /tmp/raw100 --columns /tmp/range-summary-100m/columns \
  --work /tmp/srdir-gate-syn --profile synthetic

# 100 MB gate (writes this directory's evidence)
python3 xsa/tests/shape_radix_directory_gate.py --compile \
  --raw /tmp/raw100 --columns /tmp/range-summary-100m/columns \
  --work /tmp/srdir-gate100 --evidence <this-dir> \
  --w28-manifest gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/lexical-superband/manifest.json \
  --profile 100m

# 1 GB gate (writes <this-dir>/1gb)
python3 xsa/tests/shape_radix_directory_gate.py --compile \
  --raw /tmp/raw1g --columns /tmp/rowadm-parallel-16/columns \
  --work /tmp/srdir-gate1g --evidence <this-dir>/1gb \
  --w28-manifest gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/lexical-superband/1gb/manifest.json \
  --profile 1g
```

Fixtures: 100 MB raw SHA-256
`3c965f581b46ba72abfd7fee7a0ce2efac5a61cd4dc5725e9253dcebcccc2383`,
columns `/tmp/range-summary-100m/columns` (vocab 138,465,988 B, refs
64,547,208 B); 1 GB raw SHA-256
`c382daa53d0e66fdc921c32d356961b7e8189ceee0a435bb3b66e06b203ebb61`,
columns `/tmp/rowadm-parallel-16/columns` (vocab 1,343,565,825 B, refs
608,079,816 B).

Evidence in this directory: `summary.json`, `synthetic-summary.json`,
`build.stderr`, `verify.stderr`, `select-w28.stderr`, `reference-w28.stderr`,
`lookup.stderr`, `commands.txt`, `compile.log`, `compile-nogate.log`; 1 GB
evidence under `1gb/`.

## 5. Remaining gaps / explicit non-goals

1. **No W29/superband wiring.** The directory is a private selector prototype;
   `lexical_superband.hpp`/`SuperbandView`, local Route/Emit, journals, chi and
   tail-v2 are untouched and do not consume it yet.  Multi-superband carry and
   boundary M1 stitching remain W29 work.
2. **Broad-partition limit.** First-byte dispatch only; a common first byte or
   a deep prefix inside it falls back to the exact sequential scan (measured
   `col_ratio=1.0`).  A depth-2 dispatch is 78.4 M/769.4 M `(type,bigram)`
   pairs and was not stored; shared head-rank metadata caching and
   multi-superband reuse are not wired.
3. **Corpus-scaling disk.** Full dispatch is ~0.22 bytes/shape (0.104–0.107 of
   the columns); the block head table is ~1 byte per 16 types.  The capped mode
   bounds disk to the block table + census but forces broad fallbacks.  No
   100 GB/Pile sizing or default activation is claimed.
4. **No matched speed claim.** Shared-host timings (loadavg 45-56) are
   recorded for direction only; the directory build is ~3.5× one full W28 scan
   and is amortized only if reused across many superbands, which is not wired
   here.
