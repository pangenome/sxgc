# W59: online radix-bin/superband keys and compact occurrence-rank metadata

Base: `main` `97724d06` (`docs: open online PFP tape-machine investigation lanes
W58/W59`). Isolated worktree only; **no push/merge**; no Emender/Tier-2/
Architecture-B edits; **no product code, default builder, product flag/gate or
accepted artifact changed**. No 10 GB/100 GB runs: read-only 100 MB and 1 GB
inputs plus a small fixture. Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/online-tape-machine/radix-rank-w59/`.

The prototype is private and lab-only:

```
compile: -DPFP_ONLINE_RADIX_RANK -DPFP_RANK_METADATA_CACHE   (lab only)
runtime: PFP_ONLINE_RADIX_RANK=1                              (lab refuses exit 75 otherwise)
```

`xsa/runtime/rolling/online_radix_rank.hpp` is included only by
`xsa/tests/online_radix_rank_lab.cpp` / `online_radix_rank_gate.py`; the gate
scans all `xsa` sources and refuses any reference outside those two private
files plus the header. The only other source edit is the existing W30 gate's
private source-scan allowlist entry for the new gate (no product source).

## 0. Result in one short paragraph

Exact online byte-key bins and occurrence-rank metadata are possible **without
a global descriptor/directory table, global View/postings, or materialised
parse/inverse columns**. One bounded sequential type pass accumulates the
exact first/two-byte census in **1,052,672 B** (constant at both
scales; online run peak `VmHWM` 5.2 MiB/6.4 MiB), plans superbands and (only
if needed) refines oversized prefixes with `4,112 B` buckets; one sequential
type pass then emits **byte-identical XSBANDS2 selection files** to W33 (all
12/100 MB and 23/1 GB files SHA-equal; plan/census exact vs W33/W30). A
two-pass sequential occurrence stream `(type_id, rank, position)` builds the
exact W35/W52 occurrence-rank closure: the **100 MB cache is byte-identical
(`ca725f47…`, 146,677,760 B)** to W39/W52, the **1 GB cache is byte-identical
(`35cc6c90…`, 1,449,984,000 B)** to W52, and partial-band band-0 caches are
byte-identical to the existing W35/W52 builder at both scales. The minimal
per-rank record is 4 fields (`ordinal, position, successor, plcp`; rank is
implicit in dense order and `type_id` is group-derived), saving **24.6%/24.5%**
of the W52 file (data 24.7%). The main accounting correction: **98.30%/98.92%
of types have offsets split across bands and share head-rank groups**, so a
per-band rank closure repeats almost the whole universe (per-band minimal
store at 1 GB is 17.95 GB; 0.72 GB per 40 M-row band; 64 active ≈45.9 GB),
whereas one shared minimal online store is **1.094 B/input byte = 109.4 GB at
100 GB / 1.43 TB at Pile**. W53's 3.755 GB rank-cache window is 12.2× below
that measured per-band closure cost; its 3.713 GB selection window is 1.53×
below the measured 1 GB per-band selection ratio. The next production seam is
to fold the online census/selection and the shared minimal rank store into the
single build's PFP naming/rank stages (no separate builder/gate).

## 1. Key mapping, byte-key ordering and equal-key closure

Contract (B): a descriptor shape is one owned `(type_id, off)`; its complete
finite **byte key** is the vocab payload suffix `payload[off..payload_len)`
(`payload_len = width+8` for nonterminal types, `payload_len = width` and
`width == n-p`, `freq == 1` for the unique terminal type); row weight is
`freq[type_id]`; occurrence-rank group is the global interval
`head..head+freq` from the lexical prefix sum. Radix bins/superbands are
intervals of complete byte keys, never numeric vocab ids. `key_cmp` orders
bytes with proper-prefix shorter first; the existing W28/W33 `shape_cmp_full`
additionally tie-breaks the terminal flag only for equal byte strings.
Interval predicates use `key_cmp` on bytes, so equal complete byte keys can
never split across a strict bound.

Verified:

* **Exact mapping** `(type_id, off) -> vocab suffix`: the lab checks sampled
  vocab payloads against raw at `refs.p` (100 MB every 1000th type: 2,690
  types/118,132 B; 1 GB every 10000th: 2,534/113,980 B; fixture all 3 types/48 B)
  with **0 mismatches**, and validates `width+8`/terminal/overlap, `sum
  width*freq == n`, `sum freq == m`, `sum width == D`, unique terminal, and the
  one-byte END shape (`short_key_desc=1`, `short_key_rows=1`,
  `end_pred_byte=30` on both real fixtures).
* **Byte-key radix census vs W30**: all 256 first-byte cells and all two-byte
  children are exact at both scales (100 MB 18,888 pairs; 1 GB 25,870 pairs)
  and equal the freshly rebuilt W30 `XSRDIR01` directory (`c35513ff…`,
  21,643,264 B; `f9294e5f…`, 203,776,000 B), including `n, m, k, descriptors,
  terminal_type, terminal_width, end_pred_byte, short_key_desc/rows`.
* **Superband plan exact vs W33/W52**: online plans equal the committed W33
  100 MB 12-band plan and W52 1 GB 23-band plan, and equal fresh W33 plans
  generated from the W30 directory (`bands` and `trace` exact).
* **Online refinement / split**: with target 2,000,000 rows on 100 MB the
  online plan needs 2 refinement passes (3 over-target prefixes; bucket peak
  8,224 B, total 12,336 B, 406,026,376 stream bytes) and equals the fresh W33
  plan exactly (59 bands, identical trace). Target 100 refuses with
  `kind=refine_bucket_budget` (64 MiB cap). Fixture target 8 also matches W33
  (5 bands, 11 passes).
* **Equal complete-key closure**: 100 MB two-band split at
  `K9 = 09090909097d0a0909` gives band 0 = 3,021 descriptors / 3,354
  descriptor rows, band 1 = 95,431,495 / 99,997,149; `closure_ok=1`,
  `equal_split=0`, `first_excluded_key = key_lo = K9`, and the 80 duplicate
  shapes are one `first_exc_group`. Fixture split at the 16-byte `AB`*8 key
  (two equal nonterminal types plus a terminal shape with the same bytes)
  keeps all equal bytes in band 1; byte `min_group` holds the two nonterminal
  shapes (terminal flag sorts after), descriptors partition 13+19=32.
* **Offsets split across bands, rank groups shared**: full partition union
  reports `multi_band_types = 2,643,648 / 2,689,467` (98.30%) at 100 MB and
  `25,062,034 / 25,336,659` (98.92%) at 1 GB; union validates identical
  `(head, freq, payload_off, word_len)` across every band occurrence. Fixture
  verifies every type's band `selected_offsets` sum to its width across 5 bands.

## 2. Bounded online census, bins and selection

Algorithm (`online_radix_rank.hpp`):

1. **Census pass (1 sequential type pass)**: fixed `256 × {desc,rows}` +
   `65,536 × {desc,rows}` = **1,052,672 B** bucket; no shape/descriptor table.
   Accumulates exact shapes/weights, terminal/END rule and optional sampled raw
   mapping check (pread; no mapping pages).
2. **Plan from census, no extra pass at normal targets**: mirrors W33
   `directory_atoms`/`plan_bands` over complete-key intervals. Only oversized
   prefixes trigger a refinement pass (longest-prefix trie + per-target
   `256 × {desc,rows}` = **4,112 B** bucket; peak refines are bounded by a
   64 MiB budget refusal).
3. **Selection pass (1 sequential type pass)**: classifies each shape by byte
   key interval `band_of`, tracks per-band first/last/min/max and group, and
   appends compact delta-varint type records to per-band temp files as types
   arrive (`64 KiB` buffer/band); finalizes exact `XSBANDS2` headers and copies
   type bytes. Bins are appended sequentially in stream order; no global
   descriptor table is needed. A type appearing in several bands emits one
   compact record per band with the shared head/freq group.

Measured (100 MB / 1 GB; 12 / 23 bands; host loadavg 5.69→6.72 on 256 CPUs;
single-threaded prototype, ~1.0 core; all runs read-only inputs):

| quantity | 100 MB | 1 GB |
|---|---:|---:|
| type stream pass bytes (census / selection) | 203,013,188 / 203,013,188 | 1,951,645,633 / 1,951,645,633 |
| census pass s / rendering | 0.293 / fixed 1,052,672 B | 2.740 / fixed 1,052,672 B |
| plan refinement at production target | 0 passes | 0 passes |
| selection scan s / finalize s | 4.408 / 0.234 | 56.510 / 2.848 |
| compact selection bytes (files) | 145,032,347 | 2,220,450,086 |
| per-band selection bytes avg / max | 12,086,028 / 13,605,616 | 96,541,308 / 109,342,517 |
| per-band temp bytes peak / total | 13,600,762 / 144,974,506 | 109,337,641 / 2,220,337,913 |
| band output buffers | 786,432 B (12×64 KiB) | 1,507,328 B (23×64 KiB) |
| selected type-band records | 23,735,396 | 359,980,181 |
| **exact XSBANDS2 vs fresh W33 oracle** | **12/12 SHA-equal** | **23/23 SHA-equal** |
| online run `VmHWM` (census+plan+select) | 5,212 KiB | 6,388 KiB |

`n`, `m`, `k`, descriptors, per-band `descriptor_count/rows`, `type_count`,
`rank_count`, rows/row-base/row-end and key bounds all equal the W52 per-band
manifests (12/12 and 23/23 bands), and selection totals equal the W52 receipt
bytes/records exactly. The online census/plan/selection therefore replaces the
W30 directory build (`1.79 s`/`16.64 s`, 21.6 MB/203.8 MB directory,
41.2 MB/400.8 MB dispatch temp) plus W33 `select-all` with exactly two
sequential type passes and bounded scratch.

## 3. Occurrence-rank metadata from the streaming occurrence stream

Stream model: after type selection, the online builder consumes a sequential
**text-order** PFP occurrence stream `(type_id, rank, position)` (16 B/event of
`parse.u64`+`inverse` in the lab producer, plus a 4 B/type width index
10,757,868 B / 101,346,636 B used only by the lab producer to derive position;
PFP's rank/lift stage knows these inline, so production needs neither stored
parse/inverse nor the width table). It never materialises a global View,
postings, or dense parse/inverse arrays.

Algorithm (2 sequential passes for a closure):

1. Mark selected head groups and predecessors (`sel_bits`, `base_bits`); scan
   the occurrence stream once to validate the rank permutation and find every
   selected rank's successor plus successor-1 (`extra_bits`).
2. Build the sorted singleton need set (`rank -> slot`), scan the occurrence
   stream again to fill `(rank, ordinal, position, type_id, successor)` in
   rank order; compute exact PLCP from read-only raw LCE when rank-1 is in the
   closure; build per-group RMQ min trees and the exact `XSRKMC01` store.

Exactness against W35/W52 (and every field/PLCP/RMQ, not just counts):

| check | 100 MB | 1 GB |
|---|---|---|
| full union records / groups / RMQ values | 3,170,531 / 2,689,467 / 6,661,792 | 31,784,026 / 25,336,659 / 68,289,896 |
| raw LCE calls / bytes | 3,170,530 / 135,238,448 | 31,784,025 / 1,758,157,542 |
| file bytes / SHA-256 | 146,677,760 / `ca725f47…` | 1,449,984,000 / `35cc6c90…` |
| exact vs W39/W52 oracle | **byte-identical** | **byte-identical** |
| partial band-0 cache bytes / SHA-256 | 127,369,216 / `ad27aaad…` | 772,481,024 / `10c925a2…` |
| partial closure records / groups / base / extra / RMQ | 3,085,872 / 2,110,933 / 2,648,391 / 437,481 / 4,681,702 | 21,751,215 / 9,848,615 / 14,468,072 / 7,283,143 / 22,008,862 |
| band-0 cache exact vs existing W35/W52 builder | **SHA-equal** | **SHA-equal** |
| per-band closure selected ranks / records / groups | 25,862,317 / 35,813,591 / 23,735,396 | 397,411,099 / 646,875,577 / 359,980,181 |
| per-band closure exact vs W52 oracle (all bands) | **12/12 bands** | **23/23 bands** |
| per-band RMQ values (per-band sum) | 52,963,802 | 818,878,080 |
| per-band counts vs W39/W52 aggregate oracle | exact | exact |

**Minimal per-rank data and online replacement of the W52 compact store.**

* Dense rank order makes `rank` implicit; selected group membership makes
  `type_id` derivable, so the minimal record is `ordinal, position, successor,
  plcp` (4 fields × 4 B = 16 B vs W52 24 B); group `base` is derivable from
  `freq`, leaving a 3-field group header plus the same `2*base` RMQ values.
* At 1 GB this is **1,085,743,908 B data / 1,094,365,156 B estimated file**
  vs 1,441,362,752 B data / 1,449,984,000 B file: **355,618,844 B (24.5%)**
  saved; 100 MB is 110,555,644 B vs 146,677,760 B (**24.6%**).
* The W52 compact store **can be built online from the stream** (exact SHA at
  both scales) and a partial-band store is exact too. Current prototype uses
  the existing W52 `rankcache::Builder`, so it materialises records/groups
  (1 GB `VmHWM` 5,626,444 KiB; band 0 2,807,908 KiB); a streaming page writer
  that writes record/group pages as closure groups complete is the next
  implementation step, not a blocker to byte-format replacement.
* Construction work (single-thread, host-directional): 100 MB closure 0.791 s
  + write 2.019 s + union/width overhead = 4.563 s total vs W39 build 4.027 s
  (selection 1.197 + closure 2.184 + write 0.646); 1 GB closure 10.487 s +
  write 19.566 s = 58.711 s total vs W52 build 49.707 s (selection 14.808 +
  closure 27.938 + write 6.961). The stream closure itself is 2.7–2.8× faster
  than the W35/W52 inverse/parse closure; writing via the materialising W52
  builder is the slower part.
* Per-band independent closure is **not** cheap: computing all band closures
  one at a time from the stream costs 12 passes / 608,741,952 B at 100 MB
  (2.66 s) and **23 passes / 11,696,521,568 B at 1 GB (71.6 s, 534,872 KiB
  VmHWM)**. Per-band closure data sums to 859,526,184 + 591,621,544 B at
  100 MB and **15,525,013,848 + 9,035,195,216 B at 1 GB** (minimal
  10,350,009,232 + 7,595,274,492 B). Sharing the selected type groups across
  bands is essential.

## 4. Accounting vs current built columns/View/postings and W53 target

W53 target at 100 GB: component union **471.711 GB (4.717×)**, Pile 1.30791 TB
**6.057 TB (4.631×)**; census-only plan directory 2.932 GB/38.409 GB, full
W30 directory+temp 22.801+40.080 GB/298.724+524.216 GB, selection window
3.713 GB, rank-cache window 3.755 GB, local postings window 1.753 GB.
Projections below use the measured 1 GB ratios linearly (not a 100 GB/Pile
run; see limitations).

| component | measured 100 MB | measured 1 GB | 100 GB projection | Pile projection |
|---|---:|---:|---:|---:|
| online census bucket RAM | 1.05 MB | 1.05 MB | **1.05 MB** | **1.05 MB** |
| W30 full directory / dispatch temp | 21.64 MB / 41.19 MB | 203.78 MB / 400.80 MB | 20.38 GB / 40.08 GB | 266.5 GB / 524.2 GB |
| compact selection bytes (all bands) | 145.03 MB | 2.220 GB | 222.0 GB | 2.904 TB |
| selection window (64×40 M rows) | — | per-band avg 96.54 MB | **5.684 GB avg** (W53 3.713 GB; 1.53×) | same window |
| global rank store minimal (shared) | 110.56 MB | 1.094 GB | **109.4 GB** | **1.431 TB** |
| global rank store W52 file (6-field) | 146.68 MB | 1.450 GB | 145.0 GB | 1.896 TB |
| per-band independent closure minimal (cumulative) | 1.070 GB | 17.945 GB | 1.795 TB | 23.47 TB |
| per-band independent closure W52-format | 1.451 GB | 24.560 GB | 2.456 TB | 32.12 TB |
| 64×40 M-row per-band rank window (minimal) | — | 0.718 GB/band (40 M) | **45.94 GB** (W53 3.755 GB; 12.2×) | same window |
| rank closure occurrence stream (2 passes) | 101.46 MB | 1.017 GB | 101.7 GB | 1.330 TB |
| parse+inverse columns avoided | 50.73 MB | 508.54 MB | 50.9 GB | 665 GB |

Key findings for the single-build seam:

* **Online bins remove the W30 directory/temp** (20.4–22.8 GB + 40.1 GB at
  100 GB; 266–299 GB + 524 GB at Pile) and need only a fixed **1.05 MB**
  census bucket plus per-over-target 4.1 KiB refinement buckets. The cost is
  two sequential type passes (same as W30 build + W33 select combined) and
  compact per-band selection files. At 1 GB the measured selection window for
  64 active 40 M-row bands is 5.684 GB, **1.53× W53's 3.713 GB**, because
  compact type-band records grow 15.3× from 100 MB to 1 GB (10× rows) as
  type→band splitting rises. Fold online census+selection into the PFP
  naming/type stage and emit compact per-band selections into a bounded ring,
  deleting each band after emit; no directory/temp dispatch store is needed.
* **Rank metadata is the dominant unresolved cost.** Because 98–99% of types
  have offsets in multiple byte-key bands, any per-band closure rebuild
  touches 81–99% of all types even for a 2/4/8-band window (100 MB union types
  for 2/4/8 bands = 93.8%/97.4%/99.3%; 1 GB = 80.8%/95.0%/98.0%). Per-band
  independent closure therefore duplicates the universe (64-band minimal
  window ≈45.9 GB, not W53's 3.755 GB). The online-friendly replacement is a
  single **shared minimal occurrence-rank store** emitted once from the
  2-pass stream (109.4 GB at 100 GB / 1.431 TB at Pile; 25% below W52's
  145 GB/1.896 TB), paged/read in bounded windows by Route/Emit, *or* a rank
  chunk store keyed by rank with bounded page credit. Even that adds
  ~109 GB at 100 GB to the W53 target (471.7 → ~581 GB = 5.81×, still under
  the 8× hard bound) and needs a bounded access window at Pile.
* **Minimal per-rank fields** save 24.5–24.7% of the W52 store and keep exact
  PLCP/RMQ/closure/tie values; the next seam is to stream-write XSRKMC01 pages
  in the online builder instead of materialising `vector<Group>` /
  `vector<Record>` (current 1 GB builder `VmHWM` 5.63 GiB).
* **One stream, not band × passes.** Building all band closures independently
  from the stream costs 23 full occurrence passes at 1 GB (11.7 GB read); a
  single text-order pass can route needed ranks to the shared store or to
  active band closures, but any active-band union remains near-global because
  of offset splitting. Do not implement per-band independent closure without
  bounded sharing.

**Recommended next production seam (single build, no separate builder/gate):**
expose the PFP naming/type stream and the rank/inverse stage as in-process
sequential event producers; accumulate the fixed census, plan bands, and emit
compact selections directly into the existing band ring; emit the shared
minimal rank store (or rank-chunk paged store) once from the same occurrence
event stream; delete selection/rank scratch per band after emit; validate on
100 MB/1 GB pins, then 10 GB before any larger run. No product flag, private
gate or alternate default builder is proposed for that fold.

## 5. Limitations, risks and open questions

* Projections are linear from measured 100 MB/1 GB ratios, not 100 GB/Pile
  runs; host load was 5.69→6.72 (256 CPUs) and timings are single-thread
  directional, not controlled speed claims.
* The lab producer reads `parse.u64`/`inverse` sequentially and holds a 4 B/type
  width index to derive text positions; the online consumer itself never
  materialises parse/inverse or a global View/postings. A production PFP
  stage must emit equivalent `(type_id, rank, position)` events inline (W58
  ownership).
* The W52 cache writer currently materialises records/groups (1 GB `VmHWM`
  5.63 GiB); a streaming page writer is required at 100 GB/Pile. The `rank ->
  slot` array is 4 B per occurrence (`m < 2^32` required; 1 GB =127 MB; at
  100 GB `m≈3.18 B` still fits u32 but Pile `m≈41 B` does not; a 64-bit or
  chunked variant is needed). This is a named Pile limitation of the
  prototype.
* Per-band rank store cost contradicts W53's 3.755 GB window; the target
  accounting should be updated before implementing S1/S2. The shared minimal
  store cost (109.4 GB at 100 GB / 1.431 TB Pile) must be bounded/paged and
  reconciled with the 471.7 GB target and Pile free space.
* No product behavior, pins, journal, chi/tail formats or accepted artifacts
  were changed or deleted; only private lab/gate files and the W30 gate's
  private allowlist entry were added.

## 6. Reproduce

```
python3 xsa/tests/online_radix_rank_gate.py --profile all --w33-select-oracle \
  --work /tmp/w59-final-work --evidence <receipt>/evidence
```

The gate compiles the private lab and the existing W30/W33/W35 oracle labs,
runs the fixture phase, then on 100 MB and 1 GB (read-only inputs): W30
directory build/verify + census parity, online census/plan/selection, exact W33
plan and selection SHA comparison, rank-cache exact SHA vs W39/W52, band-0
partial cache exact SHA vs W35/W52 builder, per-band closure counts vs W52,
equal-key and refinement probes, and window union audits. `commands.txt`,
`source.sha256`, `summary.json`, `accounting.json` and per-phase stderr logs
are in this receipt.
