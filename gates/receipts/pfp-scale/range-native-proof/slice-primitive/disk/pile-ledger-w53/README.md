# W53 — Pile disk ledger and single-path direct assembly plan

Base: `main` `ca43524f9df368b52fb3021a5d639053cb242c99`
("docs: plan remaining one-day, disk, and superband lanes after W47").
Isolated worktree only; **no push/merge**; **no Emender/Tier-2/Architecture-B
edits**; **no production code changes**; no heavy 100 GB/10 GB runs. Read-only
`stat`/header reads of the accepted W47 arm only. Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/disk/pile-ledger-w53/`.

**Operator policy change incorporated.** The W47 stack is now the
unconditional, only default `xsa build` path. This receipt therefore frames
every measurement and design below as an improvement to that **one** build
path: no new private compile/runtime gates, no flags, and no alternate build
type or second product surface is recommended. Where earlier receipts say
"default activation NO-GO", that wording is historical and superseded by this
policy. The scripts here are receipt-only accounting and measurement tools;
they are not a product path. All boxes, stages and lifetimes below are
described as changes to the existing W47 range-fragment/plan/emit/assemble
code folded into the single build.

All byte figures are **decimal** bytes/GB/TB. Gates: 19 accounting checks and 8
unit tests pass (`logs/verification.txt`, `logs/test-pile-ledger.log`).

## 0. Result in one paragraph

The W47 100 GB arm retained **114.3128 GB** of work and **69.1468 GB** of output
(**183.4597 GB** work+output), while the M5-definition working disk is
**638.641 GB** at 100 GB for W47 (**642.923 GB** for W37 = the quoted ~643 GB /
6.43x) because M5-definition adds the input columns (**218.371 GB**), View
scratch (**74.364 GB**) and Route posting extent (**162.447 GB** at W47;
166.728 GB at W37) to work+output. Those are phase- and volume-disjoint terms,
not a simultaneous peak: W47's actual simultaneous maximum is **557.241 GB**
at Route (5.572x the 100 GB input, including raw+map), versus **503.301 GB**
at the end of assembly (5.033x). At Pile 1.30791 TB the same convention gives a
component-union baseline of **9.959 TB = 7.615x** (W31's 8.506–8.806 TB
M5-definition plus measured raw 1.308 TB and map 0.019 TB; the prompt's
~7.5–7.7x), with a lifetime peak of **7.560 TB = 5.780x** at Route. Folding
band-local execution and direct final-member streaming into the one W47 build
removes global View scratch and global posting extent, shrinks the fragment
store from 66.807 GB to 24.908 GB of final-format m11/m12/m13 staging (m1
streams directly into the output container), replaces three cumulative carry
copies with one compact ledger, and bounds selection/cache/postings to 64
active bands. **Target component union: 471.711 GB = 4.717x at 100 GB and
6.057 TB = 4.631x at Pile; lifetime peak 430.00 GB = 4.300x and 5.597 TB =
4.279x.** Both satisfy the <=8x hard bound and the ~4.6–5.4x target without
deleting or modifying any accepted artifact. The largest remaining Pile
working term is the 502.29 GB compressed chi-chunk set; it is already 5.038x
smaller than raw chi and needs a bounded fan-in merge, not a random bitmap.

## 1. Method and evidence

Read-only sources (no heavy runs):

* W47 accepted arm `/mnt/nvme1n1/erikg/w47/100g-wide256`: `out/index`
  (69,146,841,904 B, pin `312958d1…`), `work/range-fragment/`, its 512
  fragment headers, per-range logs, `logs/assemble.stderr`, `logs/fold.stderr`,
  `logs/stages.stderr`, and the immutable inputs under
  `/mnt/nvme2n1/erikg/` (raw, `pilemap100`, `m5-100g/columns`).
  `scripts/measure_w47_components.py` reads only sizes and the 2,304-byte
  fragment headers plus the trailing 400-byte container member directory; it
  neither hashes nor writes the large artifacts. Output:
  `inputs/w47-components.json`.
* Receipts: W47 (`full-100g-wide256-accounting/`), W45
  (`full-100g-wide256-controls/`), W37 (`full-100g-combined/`), W31/W26
  (`plan100g-1g-w27/`, `plan100g-1g-parity/`), W33/W39
  (`lexical-superband-full/`, `superband-selection-rank-cache/`), W30
  (`shape-radix-directory/`), W19 (`repair-ledger/`), and the Astra disk
  stocktake (`astra-stocktake/04_pile_disk_occupancy.md`); laws `MACHINE_LAW.md`
  and `TAPE_VISION.md`.

Projected ratios and their measured bases:

| ratio | value | measured source |
|---|---:|---|
| Pile / 100 GB input | 13.0791 | 1,307,910,000,000 / 100,000,000,000 (W31) |
| Pile columns floor | 2.861 TB | Astra stocktake / W31 (wide-position Pile sensitivity) |
| Pile View-scratch floor | 1.183 TB | Astra stocktake (linear W47 ratio would be 0.973 TB) |
| Pile posting-extent floor | 2.181 TB | Astra stocktake / W31 |
| full W30 `XSRDIR01` / columns | 0.104411 | W30 1 GB: 203,776,000 / 1,951,645,641 |
| W30 build temp / input | 0.400804 | W30 1 GB: 400,804,270 / 1,000,000,665 |
| census-only directory / columns | 0.013425 | projected W30 capped floor: 26,201,044 B (34,283,520 − 8,082,476 dispatch) |
| compact `XSBANDS2` / input | 1.450316 | W39 100 MB: 145,032,347 / 100,000,503 |
| uncompact `XSBANDS1` / input | 13.29106 | W33 100 MB: 1,329,240,017 / 100,000,503 |
| shared rank cache / input | 1.466770 | W39 100 MB: 146,677,760 / 100,000,503 |
| local postings / input | 0.684674 | W39 100 MB sum: 68,467,792 / 100,000,503 |
| local View metadata / row | 53.002 B | W39 largest band: 525,725,408 / 9,918,952 rows |
| compact carry | 4.15 GB / 65k ranges | W19 projection (8,336 B/range state minimum, W47 measured) |

## 2. W47 100 GB disk ledger (exact, measured)

`work` is `work/range-fragment` at end of W47; all rows sum exactly to
114,312,836,871 B (verified; `state/` is empty). Input columns total
218,370,548,689 B: `vocab` 117,967,420,633 + `phrases.ref` 49,501,774,200 +
`parse.u64` 25,450,675,904 + `inverse` 25,450,675,904 + `histogram` 2,048.
The map directory is 1,470,600,831 B (seps 66,494,092 + meta/names/titles/
MANIFEST), not only `seps.bin`.

| component | bytes | GB | lifetime | volume |
|---|---:|---:|---|---|
| **Immutable inputs (whole run)** | | | | |
| raw `pile-head100.txt` | 100,000,000,000 | 100.000 | persistent | nvme2 |
| map directory (`pilemap100`) | 1,470,600,831 | 1.471 | persistent | nvme2 |
| columns (`m5-100g/columns`) | 218,370,548,689 | 218.371 | persistent | nvme2 |
| **Route transients (freed before Wires/Run)** | | | | |
| View scratch (`PFP_VIEW_SCRATCH`) | 74,363,693,677 | 74.364 | Route only | nvme2 |
| posting extent peak (`work/state/postings.route`) | 162,447,153,728 | 162.447 | Route only | nvme1 |
| paged Route directory file | 209,059,840 | 0.209 | Route only | nvme1 |
| paged Route construction extent | 379,985,920 | 0.380 | Route only | nvme1 |
| **Retained work (Run → assembly)** | | | | |
| fragments total | 66,806,580,693 | 66.807 | Run → assembly | nvme1 |
| — m1 block records (56 B × 30,646,602) | 1,716,209,712 | 1.716 | “ | nvme1 |
| — m1 block head bitstreams | 21,258,325,730 | 21.258 | “ | nvme1 |
| — m1 block length bitstreams | 7,882,374,115 | 7.882 | “ | nvme1 |
| — fragment headers (2,304 B × 512) | 1,179,648 | 0.001 | “ | nvme1 |
| — m11 records (16 B × 490,337,464) | 7,845,399,424 | 7.845 | “ | nvme1 |
| — m12 records (16 B × 30,646,092) | 490,337,472 | 0.490 | “ | nvme1 |
| — m13 records (32 B × 862,898,581) | 27,612,754,592 | 27.613 | “ | nvme1 |
| chi chunks (369,287 EF chunks) | 38,403,890,676 | 38.404 | Run → m5 encode | nvme1 |
| tail-v2 partials (512 files) | 4,253,784,272 | 4.254 | Run → fold | nvme1 |
| trailer (m20 2,269,656,072 + m15 36,165,080 once) | 2,305,821,176 | 2.306 | fold → assembly | nvme1 |
| carries: compact `carry.g` (8,336 B × 512) | 4,268,032 | 0.004 | Run | nvme1 |
| carries: `full.g` cumulative copy | 744,596,256 | 0.745 | Run | nvme1 |
| `full/range.g/chi-carry` duplicate | 744,596,256 | 0.745 | Run | nvme1 |
| `full/range.g/writer-carry` duplicate | 747,437,440 | 0.747 | Run | nvme1 |
| wires (`wires/local.g`) | 299,545,120 | 0.300 | Wires → Run | nvme1 |
| per-range logs + work logs/root files | 1,754,667 | 0.002 | Run | nvme1 |
| **Total retained work** | **114,312,836,871** | **114.313** | | nvme1 |
| **Output** | | | | |
| canonical container `out/index` | 69,146,841,904 | 69.147 | assembly → final | nvme1 |
| **Work + output** | **183,459,678,775** | **183.460** | | nvme1 |

Canonical output member table (read from the v7 trailing directory; exact):
m1 29,738,280,736 (31,381,597,694 runs), m4 12, m5 12,194,502,226
(24,185,339,204 witnesses), m7 256, m10 0, m11 3,922,699,728
(490,337,464), m12 248,999,568 (30,646,092), m13 20,736,537,752
(862,898,581), m15 36,165,080 (16,119,767 docs), m20 2,269,656,072
(100,000,000,000 rows); member sum 69,146,841,430 + 474 B header/alignment/
directory = 69,146,841,904.

Cross-check against the other accepted full-gate receipts: W37 work+output is
183,461,251,372 B, W45 is 183,459,482,871 B (retained work 114,312,640,967 +
output 69,146,841,904), and W47 is 183,459,678,775 B (+195,904 B vs W45,
−1,572,597 B vs W37). The ledger is stable to ~2 MB across the three plans;
W47's per-range partition changes chunk bytes by +594,852 B but not the
counts/pins.

### 2.1 Why 183.46 GB vs ~643 GB

The M5-definition is a **component union**, not a simultaneous peak:

```
M5-definition = columns + View scratch + posting extent + retained work + output

W47: 218,370,548,689 + 74,363,693,677 + 162,447,153,728 + 114,312,836,871
     + 69,146,841,904 = 638,641,074,869 B = 638.641 GB = 6.386x
W37: same with W37 work 114,314,409,468 and posting 166,727,913,296
     = 642,923,407,034 B = 642.923 GB = 6.429x   <- the quoted ~643 GB / 6.43x
```

The extra **455.181 GB** over 183.460 GB (W47) is exactly columns 218.371 +
View 74.364 + posting 162.447 GB; it is not created at the same time: View
scratch and posting extent live only in Route and are freed (`state/` is empty
at end; W47 `PFP_VIEW_PHASES` reports 74,363,693,677 B scratch and
`PFP_POSTING_NOTE peak=162,447,153,728`; nvme2 free space returns to −17.95 MB
net after the arm). Lifetime maxima at 100 GB:

| phase | live bytes | ratio to 100 GB input (with raw+map) |
|---|---:|---:|
| Route (inputs + View + posting + route metadata) | 557,241,042,685 | 5.572x |
| Run end (inputs + retained work without trailer) | 431,848,165,215 | 4.318x |
| Fold (adds trailer; tails still present) | 434,153,986,391 | 4.342x |
| Assembly end (inputs + all work + output) | 503,300,828,295 | 5.033x |
| **component union (all rows above incl. raw+map)** | **740,700,721,460** | **7.407x** |

So the M5-definition 638.64 GB (6.39x excluding raw/map) and the full-volume
union 740.70 GB (7.41x including raw/map) both exceed the actual simultaneous
peak of 557.24 GB (5.57x); the ratio convention explains the apparent gap.

## 3. Pile 1.30791 TB baseline projection

Baseline is W47 measured components scaled by 13.0791 where the corpus scales
linearly, with W31/Astra floors for columns/View/postings (which do not scale
linearly because Pile packed View widths change). Exact rows are in
`metrics/ledger-pile.tsv`.

| baseline component | 100 GB bytes | Pile bytes | Pile TB |
|---|---:|---:|---:|
| raw (immutable) | 100,000,000,000 | 1,307,910,000,000 | 1.308 |
| map directory | 1,470,600,831 | 19,234,135,329 | 0.019 |
| columns | 218,370,548,689 | 2,861,000,000,000 | 2.861 |
| View scratch | 74,363,693,677 | 1,183,000,000,000 | 1.183 |
| posting extent | 162,447,153,728 | 2,181,000,000,000 | 2.181 |
| Route directory + construction metadata | 589,045,760 | 7,704,188,399 | 0.008 |
| retained work (fragments 874 GB, chi 502 GB, tails 56 GB, trailer 30 GB, carries 29 GB, wires/logs 4 GB) | 114,312,836,871 | 1,495,109,024,718 | 1.495 |
| output container | 69,146,841,904 | 904,378,459,947 | 0.904 |
| **M5-definition** (columns+View+posting+work+output) | **638,641,074,869** | **8,624,487,484,666** | **8.624 (6.594x)** |
| **Full-volume union incl. raw+map+Route metadata** | **740,700,721,460** | **9,959,335,808,393** | **9.959 (7.615x)** |
| Route-phase lifetime peak | 557,241,042,685 | 7,559,848,323,728 | 7.560 (5.780x) |
| End-of-assembly lifetime peak | 503,300,828,295 | 6,587,631,619,994 | 6.588 (5.037x) |

The full-volume union **9.959 TB = 7.615x** matches the planned ~7.5–7.7x
projection (W31's 8.506–8.806 TB M5-definition plus raw 1.308 TB, map 0.019 TB
and Route metadata 0.008 TB; W26's earlier range was 8.51–8.81 TB, and the
W47-based M5-definition 8.624 TB sits inside both ranges). It is inside the
<=8x hard bound by 0.385x, and the lifetime peak is well inside at 5.780x.
The ~4.6–5.4x target is **not** met by the baseline (7.615x union / 5.780x
lifetime).

## 4. Target single-path design (folded into the one W47 build)

No separate mode, gate, flag or build type: these are changes to the single
W47 range plan/emitter/assembler. The existing M5/W45/W47 pins remain the
identity oracle.

### 4.1 Band geometry and bounded in-flight state

* Split the W47 range plan into ordered closed lexical bands at complete-key
  boundaries (equal complete keys never split), **40,000,000 rows per band**
  (≈40 MB input bytes at 1 row/byte). From W39's measured 53.00 B/row local
  View metadata, one band's View metadata is **2.120 GB RAM**; 64 active bands
  = **135.685 GB** local metadata plus at most 64 × 1 GiB lane grants.
  * 100 GB: ceil(100,000,000,001 / 40M) = **2,501 bands**.
  * Pile: ceil(1,307,910,000,001 / 40M) = **32,698 bands**.
  * A larger band or higher concurrency directly raises the RAM bound; the
    formula is `R_band <= metadata_budget / 53.0 B/row` and
    `active_bands * R_band * 53.0 B <= declared metadata pool`.
* Per band, measured W39 ratios give: compact selection **58.01 MB**, one
  uncompact selection temp **0.532 GB** (one band at a time, not ×64), rank
  cache **58.67 MB**, local postings **27.39 MB**, local wires **0.12 MB**.
  With 64 active bands the disk windows are **3.713 GB selections + 0.532 GB
  temp + 3.755 GB cache + 1.753 GB postings + 0.0077 GB wires = 9.761 GB**
  at either scale (band bytes stay constant as the corpus grows). The rank
  cache window is optional: omitting it removes 3.755 GB but costs the W35
  measured rank-map work (8.9–13.3x on closure-heavy slices).
* The table below uses the **census-only plan directory** projection (block
  head table + sparse 2-byte children, 26,201,044 B at 1 GB / 1.9516 GB
  columns = 0.013425 of columns -> **2.932 GB at 100 GB, 38.409 GB at Pile**).
  The W30 full dispatch directory plus its 0.4008 B/input build temp would be
  **22.801 + 40.080 GB at 100 GB** and **298.724 + 524.216 GB at Pile**; that
  conservative variant is reported as 5.317x / 5.231x, still inside 4.6–5.4x.
  Using the census-only floor avoids relying on broad-partition first-byte
  dispatch; the shared one-pass `vocab`+`phrases.ref` selection stream (W33)
  remains the exact selector, so no per-band full-vocab rescan is introduced.

### 4.2 Direct final member encoding/streaming (the key assembly change)

W47's fragments encode an internal representation (66.807 GB) that assembly
reads, re-encodes and scatters. The target writes final-format bytes instead:

| member | W47 fragment bytes | target final-format bytes | target handling |
|---|---:|---:|---|
| m1 blocks | 30,856,909,557 (records+heads+lengths; 29,140,699,845 bitstreams) | 0 extra (29,738,280,736 is output) | complete canonical 1,024-run blocks stream **directly** into the container's m1 payload+directory in read order; only partial seam blocks at band boundaries are buffered (≤1 block per boundary, ≤≈2.4 MB at 2,501 boundaries) and bit-concatenated; no assembly re-encode |
| m11 | 7,845,399,424 (16 B/sample) | 3,922,699,728 | final 8 B tails staged in run order; written into final m11 after m1/m5 |
| m12 | 490,337,472 (16 B/sample) | 248,999,568 | final varint rows + l2 staged; written after m11 |
| m13 | 27,612,754,592 (32 B/entry) | 20,736,537,752 (24 B/entry + l2/header) | final `(cum,run,stride)` entries staged per code with bounded ≤256 append streams; stride patched at the next same-code occurrence; written per code into final m13 |
| fragment headers | 1,179,648 | 0 | not written |
| **total fragments** | **66,806,580,693** | **24,908,237,048 staging beyond output** | **−41,898,343,645 B at 100 GB; −547.993 GB at Pile** |

Why m1 alone can stream into output: the W47 container is v7 streaming — the
64-byte header reserve is fixed and m1 is appended first at offset 64; lexical
band order is row order, so complete blocks append in canonical order. m5,
m11, m12, m13 and m20/m15 come after m1 in the canonical layout and their
final sizes depend on global distinct-chi/m13-entry/trailer counts that are
not known before emission, so they are staged in final format and appended
after m1 and m5 as they complete. m13 staging is the largest remaining
non-output emit artifact (20.7365 GB at 100 GB / 271.215 GB at Pile); it is
already 24 B/entry instead of the 32 B fragment entry. This also removes most
of W47's assembly `ingest_block_s=331.94`, `encode_sum_s=493.28`,
`ingest_m11/m12/m13_s=16.52/1.58/94.86` and `m11/m12/m13` rewrite phases
(assembly 717.75 s total; only chi encode ~80 s, m5 pwrite ~3 s, trailer ~1 s
and finish ~6 s remain, plus staging reads).

### 4.3 Chi chunks, tail-v2, carries

* **Chi chunks already active (W47):** 193,483 MB raw u64 witnesses ->
  **38,403,890,676 B** EF chunks (**5.038x**, 155.079 GB saved at 100 GB /
  2,028.29 GB at Pile); assembly already streams chunk windows without
  materialising raw runs (`union=external_sorted`, `duplicates=0`). At Pile
  the 38.404 GB scales to **502.288 GB**. Do **not** replace this with a
  random-RMW bitmap: a global 12.5 GB (163.5 GB Pile) bitmap updated per
  witness in row order violates `MACHINE_LAW` (~0.6 ms/4 KiB page; the
  historical 2.1 microsecond/row cost). If further reduction is wanted, a
  bounded hierarchical/LSM position merge (fan-in ≤64) is the legal direction;
  an 18–26 GB optional reduction at 100 GB (235–340 GB at Pile) is noted but
  not counted in the target totals.
* **Tail-v2 already active (W47):** m15 stored once (36,165,080 B at 100 GB /
  0.473 GB Pile) instead of repeated in every partial; W5 removed 18.517 GB of
  repeated m15 at 100 GB (242.19 GB Pile). Current target retains tail-v2
  partials **4,253,784,272 B** + trailer **2,305,821,176 B** (5.56 GB / 85.79
  GB Pile). At 2,501/32,698 bands the fold must be a bounded balanced tree
  (≤16 workers, child files deleted after merge), not the current 512-tail
  all-at-once invocation; peak ≤ partials + trailer.
* **Carries:** W47 writes three cumulative repair copies (`full.g`,
  `chi-carry`, `writer-carry`) = 2,236,629,952 B + compact 4,268,032 B at 100
  GB (2.241 GB; 29.31 GB Pile). Target keeps one compact 8,336 B/band state
  (W19 compact projection 4.15 GB at 65k ranges -> **0.160 GB at 100 GB /
  2.088 GB at Pile**) and one append-only ledger; removes 2.081 GB at 100 GB
  / 27.22 GB at Pile. The semantic repair cap (1,048,576) **remains a named
  Pile blocker** until an explicit cap policy is approved; compact storage
  bounds bytes but does not change the cap.

### 4.4 Target component ledger (exact, 100 GB and Pile)

| component | 100 GB bytes | 100 GB GB | Pile bytes | Pile GB | lifetime |
|---|---:|---:|---:|---:|---|
| raw | 100,000,000,000 | 100.000 | 1,307,910,000,000 | 1,307.910 | persistent |
| map directory | 1,470,600,831 | 1.471 | 19,234,135,329 | 19.234 | persistent |
| columns | 218,370,548,689 | 218.371 | 2,861,000,000,000 | 2,861.000 | persistent |
| census-only plan directory | 2,931,647,136 | 2.932 | 38,409,220,050 | 38.409 | census → selection |
| selection window (64 bands) | 3,712,809,408 | 3.713 | 3,712,809,408 | 3.713 | band window |
| selection temp (one band) | 531,693,332 | 0.532 | 531,693,332 | 0.532 | band window |
| rank-cache window (64 bands) | 3,754,931,769 | 3.755 | 3,754,931,769 | 3.755 | band window |
| local postings window (64 bands) | 1,752,766,659 | 1.753 | 1,752,766,659 | 1.753 | band window |
| local wires window (64 bands) | 7,668,355 | 0.008 | 7,668,355 | 0.008 | band window |
| m11 staging (final) | 3,922,699,728 | 3.923 | 51,305,382,012 | 51.305 | emit → assembly |
| m12 staging (final) | 248,999,568 | 0.249 | 3,256,690,250 | 3.257 | emit → assembly |
| m13 staging (final) | 20,736,537,752 | 20.737 | 271,215,250,912 | 271.215 | emit → assembly |
| chi chunks | 38,403,890,676 | 38.404 | 502,288,326,540 | 502.288 | emit → m5 |
| tail partials | 4,253,784,272 | 4.254 | 55,635,669,872 | 55.636 | emit → fold |
| trailer | 2,305,821,176 | 2.306 | 30,158,065,743 | 30.158 | fold → assembly |
| carry ledger | 159,679,231 | 0.160 | 2,087,641,538 | 2.088 | emit |
| output container (includes m1 direct stream) | 69,146,841,904 | 69.147 | 904,378,459,947 | 904.378 | assembly → final |
| **component union** | **471,710,920,486** | **471.711 (4.717x)** | **6,056,638,711,716** | **6,056.639 (4.631x)** | |
| **M5-definition equivalent (excl. raw+map)** | **370,240,319,655** | **370.240 (3.702x)** | **4,729,494,576,387** | **4,729.495 (3.616x)** | |

The `m1_direct_stream` row in `metrics/ledger-*.tsv` is a memo (29.738 GB /
389.0 GB) **inside output** and is excluded from the union sum.

## 5. Peak lifetime and concurrency constraints

| phase | baseline 100 GB | target 100 GB | baseline Pile | target Pile |
|---|---:|---:|---:|---:|
| census / route | 557,241,042,685 (5.572x) | 323,304,489,988 (3.233x) | 7,559,848,323,728 (5.780x) | 4,227,085,048,711 (3.232x) |
| band emit / run | 431,848,165,215 (4.318x) | **429,996,538,142 (4.300x)** | 5,653,095,094,304 (4.322x) | 5,511,052,133,600 (4.214x) |
| fold | 434,153,986,391 (4.342x) | 419,610,842,659 (4.196x) | 5,683,253,160,047 (4.345x) | 5,493,041,109,770 (4.200x) |
| assembly (m5/start) | — | 427,551,560,613 (4.276x) | — | **5,596,898,553,962 (4.279x)** |
| final | 503,300,828,295 (5.033x) | 388,987,991,424 (3.890x) | 6,587,631,619,994 (5.037x) | 5,092,522,595,275 (3.894x) |
| **lifetime peak** | **557.241 GB (5.572x)** | **430.00 GB (4.300x)** | **7.560 TB (5.780x)** | **5.597 TB (4.279x)** |

Concurrency constraints (must be declared bounded pools, not hidden):

1. **Active bands C=64.** Band View metadata is RAM-only, measured 53.0 B/row
   (W39); 40M rows × 53 B = 2.12 GB/band, 64 active = 135.69 GB Pile/100 GB.
   With 64 × 1 GiB lane grants this is ~200 GiB, below W47's observed 445.8
   GiB max RSS; C=128 doubles it to ~400 GiB and is not the baseline.
   `R_band` must be refused if `C * R_band * 53 B > metadata_pool`.
2. **In-flight band windows** (selection/cache/postings/wires) are bounded by
   C; deleting each band's selection/cache/postings after its emit keeps them
   at 9.761 GB at both scales. Never materialise all-band selections: W33
   total compact selections extrapolate to 145.0 GB at 100 GB and 1.896 TB at
   Pile (uncompact 1.329 TB / 17.39 TB).
3. **Chi chunk merge fan-in.** W47 opens one `chi_chunks::Reader` per range
   (`reader_fds=512`) and sizes `runs` by fragment count. At 2,501 bands
   (100 GB) / 32,698 bands (Pile) that is not a bounded FD or cursor set.
   Require hierarchical fan-in ≤64 (or a bounded Reader cache) with the
   declared cursor-byte credit (W47: 251,658,240 B cursor credit, 1,006,632,960
   B budget); exact sorted union unchanged.
4. **m13 per-code staging.** At most 256 append streams (one per M1 code) with
   bounded buffers; a per-band 256-file fan-out would be 64×256 FDs and is
   refused.
5. **Tail fold.** Bounded balanced tree with ≤16 workers and bounded argv;
   W47's 512-tail single invocation must not scale to 32,698 tails.
6. **Carry chain.** A per-band carry dependency orders band starts; W29/W33
   fresh/continued boundary proofs and W42's carry-ordered scheduler bound
   this. Parallel band execution must either carry-order or use a bounded
   lookahead; no full-range carry history copy.

## 6. Component savings at 100 GB and Pile

`metrics/savings.tsv` contains the exact rows; deltas below are relative to the
named reference. Only the first four plus the local-window cost change the
W47 baseline into the target; the chi/tail rows are already active in W47 and
selection compaction is internal to the target window.

| measure | 100 GB saved | Pile saved | note |
|---|---:|---:|---|
| remove global View scratch (band-local RAM) | 74,363,693,677 (74.364 GB) | 1,183,000,000,000 (1.183 TB) | largest single removal; Pile stocktake floor |
| remove global posting extent; 64-band local postings | 160,694,387,069 (160.694 GB) | 2,179,247,233,341 (2.179 TB) | net of 1.753 GB window |
| direct final member encoding/streaming | 41,898,343,645 (41.898 GB) | 547,992,626,367 (0.548 TB) | fragments → 24.908 GB final-format staging; m1 direct |
| dedup/compact carries | 2,081,218,753 (2.081 GB) | 27,221,287,285 (0.027 TB) | three cumulative copies → one compact/band + ledger |
| census-only plan directory vs full W30 dir+temp | 59,949,345,692 (59.949 GB) | 784,530,212,715 (0.785 TB) | avoids full-dir/temp; not a W47-baseline delta |
| compressed chi chunks vs raw chi (already W47) | 155,078,822,956 (155.079 GB) | 2,028,291,433,324 (2.028 TB) | 193.483 → 38.404 GB; no raw assembly runs |
| tail-v2 once-m15 (already W47) | 16,210,394,552 (16.210 GB) | 212,017,371,385 (0.212 TB) | vs M5 22.770 GB tails; m15 once |
| compact selection window (9.165x) | 30,315,563,865 (30.316 GB) | 30,315,563,865 (0.030 TB) | XSBANDS1 → XSBANDS2 inside 64-band window |
| band-local windows added (cost) | −9,759,869,523 (−9.760 GB) | −9,759,869,523 (−0.010 TB) | selection/temp/cache/postings/wires |
| **net full-union change vs baseline** | **−268,989,800,974 (−268.990 GB)** | **−3,902,697,096,677 (−3.903 TB)** | 740.70→471.71 GB / 9.959→6.057 TB |

Reconciliation of the net change (`metrics/reconciliation.tsv`): inputs 0;
View −74.364; postings −160.694; route metadata → plan directory +2.343;
fragments → final staging −41.898; carries −2.081; wires/logs −0.294; new
band windows +7.999 (selection window 3.713 + one selection temp 0.532 +
rank-cache window 3.755; local postings/wires are inside the posting/wires
lines above); chi/tail/trailer/output unchanged.

## 7. Multi-volume placement on current frees

Measured host snapshot (`inputs/host-free.json`): nvme1n1 **7,646,282,342,400 B
(7.646 TB free)**, nvme2n1 **5,255,815,462,912 B (5.256 TB free)**; both
15,360,854,417,408 B. `/` is not used. Exact rows in `metrics/placement.tsv`.

| scenario | scale | nvme2 peak (inputs) | nvme2 reserve | nvme1 peak | nvme1 reserve | total peak | fits >=15%? |
|---|---|---:|---:|---:|---:|---:|---|
| baseline W47 as run (View on nvme2) | Pile | 5.371 TB (102.2%) | −2.2% | 2.399 TB | 68.6% | 7.560 TB | **no** |
| baseline re-split (View+postings+route meta on nvme1) | Pile | 4.188 TB (79.7%) | 20.3% | 3.372 TB | 55.9% | 7.560 TB | **yes** |
| **target single path** | 100 GB | 319.841 GB (6.1%) | 93.9% | 110.155 GB | 98.6% | 429.997 GB | **yes** |
| **target single path** | Pile | 4.188 TB (79.7%) | 20.3% | 1.409 TB | 81.6% | 5.597 TB | **yes** |

Placement rule for the single build: immutable inputs (raw + map + columns =
4.188 TB at Pile) stay on nvme2; all band windows, plan directory, staging,
chi chunks, tails, trailer and output (1.409 TB lifetime peak; 5.597 TB total
with inputs) on nvme1. W47 as run puts View on nvme2: extrapolated to Pile
that would use 5.371 TB on a 5.256 TB free volume (102.2%) and is refused; a
re-split moves View scratch to nvme1 during Route (View+posting peak 3.372 TB
there) and fits with 20.3% / 55.9% reserves. The target needs no re-split and
retains 20.3% nvme2 and 81.6% nvme1 reserve. Accepted 100 GB artifacts on
nvme1/nvme2 are never moved or deleted; the Pile build uses fresh directories.

## 8. Implementation seams and order (single W47 path, no new gates)

All seams modify the existing W47 range plan/emitter/assembler and land
unconditionally in the one build (no private compile/runtime switch, no
alternate build type). Receipt prototypes remain measurement-only.

1. **S1 — census-only plan + bounded shared selection window.** Use exactly
   one sequential `vocab`+`phrases.ref` selection pass (W33) to emit compact
   per-band selections into a C-band ring; keep the census-only directory
   (block head table + sparse 2-byte children); delete each selection after
   its band's View metadata build. Removes global selection/cache blowup and
   the 0.40 B/input W30 dispatch temp; preserves exact complete-key closure.
   Establishes the band manifest/row-base/run-base plan that S2/S3 consume.
2. **S2 — band-local View/Route/Emit with one carry chain.** Replace the
   global View scratch and global posting extent with per-active-band local
   View (RAM, 53 B/row), unlinked local postings window, per-band Wires and
   bounded shared rank cache; use one compact carry per band plus one
   append-only repair ledger (remove the three cumulative copies). Bound
   C=64, R_band=40M rows (2.12 GB local metadata/band), and refuse over
   metadata/credit budgets by number.
3. **S3 — direct final member encoding/streaming.** In the W47 emitter:
   canonical 1,024-run blocks write head/length bitstreams + 8-byte padding +
   16-byte directory entries straight into the m1 container extent; only
   boundary seam blocks are buffered. Stage final-format m11 (8 B tails), m12
   (varint rows + l2) and m13 (24 B entries + l2, per-code bounded append) and
   stream them into the container after m1/m5. Removes 41.90 GB/0.548 TB and
   most of assembly's 717.8 s re-encode/ingest work. (Coordinates with W51;
   W51 owns the general direct-assembly width, W53 owns the disk accounting
   and lexical-band seam.)
4. **S4 — bounded chi chunk fan-in merge.** Replace one-Reader-per-range with
   hierarchical fan-in ≤64 and bounded cursor/credit budgets; keep the exact
   EF chunk format and two-pass distinct-count/encode path; never use a
   random-RMW bitmap. Optional later incremental/LSM position union can cut
   the 38.404 GB (502.288 GB Pile) staging, but is not required for target.
5. **S5 — bounded tail-v2 fold.** Balanced tree fold ≤16 workers over the
   2,501/32,698 partials with bounded argv and child deletion after merge;
   keep m15 once and m20 fold exact.
6. **S6 — admission and placement governor.** Count unlinked extents, per-
   volume free space and the >=15% reserve before launch; place inputs on
   nvme2 and working/output on nvme1; refuse with numbers. Validate on 100 MB
   (`ee8d83b1…`) and 1 GB (`5aa10bac…`) pins, then 10 GB (`5f133df3…`) before
   any 100 GB/Pile launch.

**Next implementation seam:** S3 first (direct final m1 streaming + m11/m12/m13
final-format staging) inside the single W47 emitter/assembler, because it is a
self-contained exact change on the existing pins (100 MB/1 GB/10 GB) that
removes 41.90 GB at 100 GB / 548 GB at Pile and most assembly wall time, then
S4 (bounded chi fan-in) to remove the FD cliff before any 2,501+ band run, then
S1+S2 folded into the same build to remove global View/postings and reach the
4.6–5.4x target. Do not land S1/S2 as a separate executable, private gate,
env flag or alternate build type.

## 9. Assumptions, risks and open questions

* **Projection basis.** The target is an accounting projection from W47
  measured 100 GB components plus W39/W33 100 MB ratios, W30 1 GB
  directory/temp ratios and W19 compact-carry projection. It is not a
  measured 100 GB or Pile run. W52's full 1 GB superband pin and W54's
  multi-process prototype must validate selection/cache/postings/tails
  scaling before Pile. Windowed quantities are insensitive to per-band ratio
  error (±25% changes the 9.76 GB window by ~2.4 GB); the census-only
  directory (38.4 GB Pile) is a component-floor projection, not a new measured
  build; full W30 directory + build temp is the conservative variant (5.23x).
* **Pile floors.** Columns 2.861 TB, View 1.183 TB and posting 2.181 TB are
  Astra stocktake sensitivities, not measured Pile extents; linear W47 ratios
  would give 2.856 TB, 0.973 TB and 2.125 TB. View and posting are removed by
  the target, so the Pile target is much less sensitive to those floors; the
  columns floor dominates (2.861 TB = 2.19x input).
* **RAM / concurrency.** 53 B/row local metadata (W39 max band) × 40M rows ×
  64 active bands = 135.69 GB metadata, plus 64 GiB lane grants and shared
  structures. If the implementation runs more than 64 active bands or larger
  bands, the bound grows linearly and must be declared; C=128 at 40M rows is
  ~400 GiB metadata alone.
* **Fix-it risks.** (a) Local m13 staging needs a bounded per-code writer
  (≤256 streams) and exact stride patching; (b) direct m1 streaming requires
  canonical block-order reorder/ seam buffering with out-of-order band
  completion; (c) carry dependency may limit band parallelism—W54 owns the
  ordered/lookahead protocol; (d) repair-history semantic cap 1,048,576
  remains a Pile refusal until an approved cap policy; (e) Pile chi chunk
  merge and tail fold must be bounded before 32,698 bands; (f) chi chunks are
  still the largest non-output working term (502 GB Pile) and are not reduced
  by this target.
* **One-mode / laws.** View metadata is per-band RAM (bounded by band size and
  active count), not corpus-proportional; no corpus bytes are stored; no
  spool/row/transport artifact; sequential access is preserved (m1 append in
  row order, m11/m12/m13 sequential per band/per code, chi chunk merge,
  balanced tail fold). Random-RMW global bitmap is explicitly rejected by
  `MACHINE_LAW`.
* **No accepted artifact deleted:** W47/W45/W37/M5/W33/W39 inputs, containers,
  and receipts are read-only; all target runs use fresh work/output paths and
  the same canonical pins. The W47 default build is the only product path
  under the operator policy; this receipt changes no production code.

## 10. Files and reproduction

* `README.md` (this file), `commands.txt`, `identity.txt`, `inputs/sources.json`.
* `inputs/w47-components.json` — exact read-only W47 measurement;
  `inputs/host-free.json` — measured nvme1/nvme2 free snapshot.
* `scripts/measure_w47_components.py`, `scripts/pile_ledger.py`,
  `scripts/test_pile_ledger.py`.
* `metrics/`: `ledger.json`, `ledger-100g.tsv`, `ledger-pile.tsv`,
  `savings.tsv`, `reconciliation.tsv`, `lifetimes.tsv`, `peaks.tsv`,
  `placement.tsv`.
* `logs/`: `w47-components.log`, `pile-ledger-run.log`,
  `test-pile-ledger.log`, `verification.txt`.

Reproduce from this receipt root (no heavy runs):

```
python3 scripts/measure_w47_components.py --out inputs/w47-components.json
python3 scripts/pile_ledger.py
python3 scripts/test_pile_ledger.py
```
