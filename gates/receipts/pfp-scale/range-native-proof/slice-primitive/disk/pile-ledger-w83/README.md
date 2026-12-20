# W83 — Updated Pile disk ledger after W60/W70/W72/W73/W75/W79 and next direct-m1/band-local decision

Base: `main` `f49b9906` ("docs: dispatch W83 updated disk ledger/direct-m1
lane"). Isolated worktree; **one writer**; **no push/merge**; **no
Emender/Tier1/Tier2 edits**; **no 100 GB/Tier1-Tier2 mutation**; **no new
flags/gates**; **no heavy runs**. Accepted W76 receipt/work artifacts were read
read-only (sizes and small headers only). Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/disk/pile-ledger-w83/`.

All byte figures are **decimal** bytes/GB/TB. Gates: 19 ledger accounting
checks, 19 m1-seam prototype checks and 11 unit tests pass
(`logs/verification.txt`, `logs/m1-stream-prototype.log`,
`logs/test-pile-ledger.log`). No 100 GB or Pile measurement is claimed beyond
the accepted W76 receipt; all Pile values are projections at the W31
**1.30791 TB** input ratio (`13.0791x`).

## 0. Result in one paragraph

The accepted ordinary-default W76 full 100 GB arm (merged W60/W70/W72/W73/W74/
W75; later W79/W80/W81 change no disk bytes) has **work 101,008,097,212 B** and
**output 69,146,841,904 B** (**170.154939 GB** work+output), **compact columns
161,981,264,102 B** (W60), View scratch **74,363,693,677 B**, posting extent
**162,447,153,728 B** (W79 maps it `MAP_SHARED` — same extent, more filed RSS)
and Route metadata **589,045,760 B**. The updated full-volume component-union
baseline is **671.006697 GB = 6.710x** at 100 GB (W53's W47 baseline was
740.701 GB = 7.407x) and **9.785322 TB = 7.482x** at Pile on the same
old-representation columns floor (or **9.042891 TB = 6.914x** with W60 columns
projected linearly), versus W53's **9.959336 TB = 7.615x**. The actual
simultaneous lifetime peak is Route **500.851758 GB = 5.0085x** at 100 GB and
**7.559848 TB = 5.780x** Pile (floor; 6.817417 TB = 5.212x linear). The
baseline is inside the `<=8x` hard bound (headroom 1.290x at 100 GB, 0.518x at
Pile floor / 1.086x linear) but still exceeds the `4.6-5.4x` target band (by
1.310x at 100 GB and 2.082x at Pile floor). Recomputing the W53 target with the
W60/W72/W79 accepted changes and the **W59/W61 shared occurrence-rank store
field-width correction** yields an explicit amendment: the W53 target
**4.717x/4.631x is exceeded** when the full shared store is persisted —
**6.286x uniform / 5.723x mixed at 100 GB** and **6.216x at Pile** (inside
8x, above 4.6-5.4x). The recommended no-persisted-store target (inline
occurrence-stream routing + band-local postings + View removal) is
**4.101x at 100 GB / 4.031x at Pile**. The next major disk seam is W53 S3 full
direct final m1 streaming: the W76 m1 fragment staging is **30,856,909,557 B**
(still present because emission is cost-ordered/parallel and the container path
is chosen at assembly); a bounded ordered emitter + seam-block buffer
(≤ 1 block, ≤ ~3.1 KB) + growable container extent with bounded m1-directory
staging removes **30.367 GB at 100 GB / 397.167 GB at Pile** (post-seam union
**6.406x** / **7.178x** floor) and ~300 s of assembly read/copy. The model
reproduces W76's measured 30,645,581 direct / 511 seam blocks exactly. **Date:**
2026-12-20.

## 1. Method and evidence

Read-only sources (no heavy runs):

* Accepted W76 arm `/mnt/nvme1n1/erikg/w76/100g-default` (`scratch/.xsa-pfp-
  9664dd677c7f5b31/range-fragment-work/range-fragment`, `out/index`, columns
  dir). `scripts/measure_w76_components.py` reads only sizes, the 2,312 B v3
  fragment headers, the 56 B block records, the 512 band run counts and the
  trailing container directory; it never writes, deletes or hashes the large
  artifacts. Output: `inputs/w76-components.json` (exact).
* Receipts: W53 (`disk/pile-ledger-w53/`), W76 (full default 100 GB gate), W70
  (fragment v3 m13 24 B + bounded direct m1 block), W72 (compact carry), W73
  (bounded tail-v2 fold), W75 (vocab/root census), W79 (Route encode mapped
  writes + adaptive rung), W60 (compact columns), W58/W59/W61 (online
  tape-machine, shared rank store), W77/W77c (Architecture B design), W80
  (View census/parse scatter), W81 (Wires+Run overhead), and
  `docs/remaining-work-plan.md`. Laws `MACHINE_LAW.md`, `TAPE_VISION.md`.

Projected ratios and their measured bases:

| ratio | value | measured source |
|---|---:|---|
| Pile / 100 GB input | 13.0791 | 1,307,910,000,000 / 100,000,000,000 (W31) |
| W60 compact columns | 161,981,264,102 B | W76 measured (100 GB) |
| Pile columns linear | 2,118,569,151,316 B | W60 measured × 13.0791 |
| Pile columns old floor | 2,861,000,000,000 B | Astra stocktake (W53) |
| Pile View scratch floor | 1,183,000,000,000 B | Astra stocktake (W53) |
| Pile posting extent floor | 2,181,000,000,000 B | Astra stocktake (W53) |
| W59 selection window | 5,684,348,440 B | W59 1 GB linear at 64×40M rows |
| W59 selection temp (40M) | 100,590,563 B | W59 1 GB per-band temp peak scaled |
| W61 shared rank store (uniform) | 218,515,972,096 B | W61 field_bytes_for 8 B at 100 GB |
| W61 shared rank store (mixed) | 162,259,795,968 B | W61 u32/u64 mixed layout |
| W61 shared rank store (Pile) | 2,857,991,749,632 B | W61 Pile fb=8 |
| W61 paged access credit | 67,108,864 B | 64 MiB bounded page cache |
| W72 compact carry | 8,336 B / band | W72 measured (512×8,336 = 4,268,032 in W76) |
| W59 per-band closure window | 45,939,895,783 B | W59 64×40M minimal closure (not viable) |

## 2. Updated W76 100 GB actual ledger (exact, measured)

`work` is `range-fragment` at end of W76; all rows sum exactly to
101,008,097,212 B. `full` = chi 38,403,890,676 + tail 4,253,784,272 +
per-range logs 614,052 = 42,658,289,000 B. Columns = parse.u64 12,725,338,016 +
typemeta 18,563,165,389 + inverse 12,725,338,016 + vocab 117,967,420,633 +
histogram 2,048 = 161,981,264,102 B. Map directory = 1,470,600,831 B (seps
66,494,092 + meta/names/titles/MANIFEST).

| component | bytes | GB | lifetime | volume |
|---|---:|---:|---|---|
| **Immutable inputs (whole run)** | | | | |
| raw `pile-head100.txt` | 100,000,000,000 | 100.000 | persistent | nvme2 |
| map directory (`pilemap100`) | 1,470,600,831 | 1.471 | persistent | nvme2 |
| columns (`m5-100g` compact, W60) | 161,981,264,102 | 161.981 | persistent | nvme2 |
| **Route transients (freed before Wires/Run)** | | | | |
| View scratch (`PFP_VIEW_SCRATCH`) | 74,363,693,677 | 74.364 | Route only | nvme1 |
| posting extent peak (`work/state/postings.route`) | 162,447,153,728 | 162.447 | Route only | nvme1 |
| paged Route directory file | 209,059,840 | 0.209 | Route only | nvme1 |
| paged Route construction extent | 379,985,920 | 0.380 | Route only | nvme1 |
| **Retained work (Run → assembly)** | | | | |
| fragments total (v3, 512/512) | 55,738,673,421 | 55.739 | Run → assembly | nvme1 |
| — m1 block records (56 B × 30,646,602) | 1,716,209,712 | 1.716 | “ | nvme1 |
| — m1 block head bitstreams | 21,258,325,730 | 21.258 | “ | nvme1 |
| — m1 block length bitstreams | 7,882,374,115 | 7.882 | “ | nvme1 |
| — fragment headers (2,312 B × 512) | 1,183,744 | 0.001 | “ | nvme1 |
| — m11 records (8 B × 490,337,464) | 3,922,699,712 | 3.923 | “ | nvme1 |
| — m12 records (8 B × 30,646,092) | 245,168,736 | 0.245 | “ | nvme1 |
| — m13 records (24 B × 862,898,581) | 20,709,565,944 | 20.710 | “ | nvme1 |
| — m13 staging dir (6,144 B × 512) | 3,145,728 | 0.003 | “ | nvme1 |
| chi chunks (369,287 EF chunks) | 38,403,890,676 | 38.404 | Run → m5 encode | nvme1 |
| tail-v2 partials (512 files) | 4,253,784,272 | 4.254 | Run → fold | nvme1 |
| trailer (m20 2,269,656,072 + m15 36,165,080 once) | 2,305,821,176 | 2.306 | fold → assembly | nvme1 |
| carries: compact `carry.<g>` (8,336 B × 512) | 4,268,032 | 0.004 | Run | nvme1 |
| wires (`wires/local.<g>`) | 299,545,120 | 0.300 | Wires → Run | nvme1 |
| full range logs (writer/context stderr) | 614,052 | 0.001 | Run | nvme1 |
| work logs (stages/fold/assemble) | 600,000 | 0.001 | Run | nvme1 |
| root files (journal/groups/plan/ranges) | 900,463 | 0.001 | Run | nvme1 |
| **Total retained work** | **101,008,097,212** | **101.008** | | nvme1 |
| **Output** | | | | |
| canonical container `out/index` | 69,146,841,904 | 69.147 | assembly → final | nvme1 |
| **Work + output** | **170,154,939,116** | **170.155** | | nvme1 |

Canonical output member table (v7 trailing directory; byte-identical to W47):
m1 29,738,280,736 (31,381,597,694 runs; payload 29,247,940,928 + directory
490,337,472 + 2,336 header), m4 12, m5 12,194,502,226 (24,185,339,204
witnesses), m7 256, m10 0, m11 3,922,699,728 (490,337,464), m12 248,999,568
(30,646,092), m13 20,736,537,752 (862,898,581), m15 36,165,080 (16,119,767
docs), m20 2,269,656,072 (100,000,000,000 rows); member sum 69,146,841,430 +
474 B header/alignment/directory = 69,146,841,904.

### 2.1 M5-definition and lifetimes

```
M5-definition (W76) = columns + View + posting + work + output
  = 161,981,264,102 + 74,363,693,677 + 162,447,153,728 + 101,008,097,212
    + 69,146,841,904 = 568,947,050,623 B = 568.947 GB = 5.689x
Full-volume union (incl. raw+map+Route metadata)
  = 671,006,697,214 B = 671.007 GB = 6.710x
```

The W47/W53 M5-definition was 638.641 GB = 6.386x; W76 is 568.947 GB = 5.689x
(−69.694 GB), driven by compact columns (218.371 → 161.981 GB), fragment v3
(66.807 → 55.739 GB) and compact carries.

| phase | live bytes | ratio to 100 GB input (with raw+map) |
|---|---:|---:|
| Route (inputs + View + posting + route metadata) | 500,851,758,098 | 5.0085x |
| Run end (inputs + retained work without trailer) | 362,154,140,969 | 3.6215x |
| Fold (adds trailer; tails still present) | 364,459,962,145 | 3.6446x |
| Assembly end (inputs + all work + output) | 433,606,804,049 | 4.3361x |
| **component union (all rows incl. raw+map)** | **671,006,697,214** | **6.7101x** |

The component union exceeds the actual simultaneous peak of 500.852 GB (5.0085x
at Route): View scratch and posting extent are Route-only and freed before
Wires/Run (`state/` is empty at end); the apparent M5-definition/union gap is
the phase- and volume-disjoint convention, not a simultaneous peak.

## 3. Pile 1.30791 TB baseline projection and gap

Baseline is the W76 measured components scaled by 13.0791 where the corpus
scales linearly, with the Astra stocktake Pile floors for View (1.183 TB) and
posting (2.181 TB), which still exist in the W76 baseline. Columns are shown
both as the W60 compact linear projection (2.118569 TB) and as the conservative
old-representation 2.861 TB floor.

| baseline component | 100 GB bytes | Pile bytes (linear cols) | Pile TB |
|---|---:|---:|---:|
| raw (immutable) | 100,000,000,000 | 1,307,910,000,000 | 1.308 |
| map directory | 1,470,600,831 | 19,234,135,329 | 0.019 |
| columns (W60 compact) | 161,981,264,102 | 2,118,569,151,316 | 2.119 |
| View scratch (floor) | 74,363,693,677 | 1,183,000,000,000 | 1.183 |
| posting extent (floor) | 162,447,153,728 | 2,181,000,000,000 | 2.181 |
| Route directory + construction | 589,045,760 | 7,704,188,399 | 0.008 |
| retained work | 101,008,097,212 | 1,321,095,004,244 | 1.321 |
| output container | 69,146,841,904 | 904,378,459,947 | 0.904 |
| **M5-definition** (cols+View+posting+work+output) | **568,947,050,623** | **7,708,042,615,508** | **7.708 (5.893x)** |
| **Full-volume union, linear columns** | **671,006,697,214** | **9,042,890,939,235** | **9.043 (6.914x)** |
| **Full-volume union, old 2.861 TB columns floor** | 671,006,697,214 | 9,785,321,787,919 | **9.785 (7.482x)** |
| Route-phase lifetime peak, linear columns | 500,851,758,098 | 6,817,417,475,044 | 6.817 (5.212x) |
| Route-phase lifetime peak, old floor | 500,851,758,098 | 7,559,848,323,728 | 7.560 (5.780x) |
| End-of-assembly lifetime peak | 433,606,804,049 | 5,671,186,750,836 | 5.671 (4.336x) |

Comparison with the W53 baseline and target:

| quantity | W53 (W47 basis) | W83 (W76 basis) | delta |
|---|---:|---:|---:|
| 100 GB full union | 740.701 GB = 7.407x | **671.007 GB = 6.710x** | −69.694 GB |
| Pile full union, like-for-like floors | 9.959 TB = 7.615x | **9.785 TB = 7.482x** | −0.174 TB |
| Pile full union, linear W60 columns | — | **9.043 TB = 6.914x** | −0.916 TB vs 9.959 |
| 100 GB lifetime peak | 557.241 GB = 5.572x | **500.852 GB = 5.0085x** | −56.389 GB |
| Pile lifetime peak | 7.560 TB = 5.780x | **7.560 TB = 5.780x** (floor) / 6.817 TB = 5.212x | −0.174 TB max |
| W53 target (published) | 4.717x / 4.631x | see §4 amendment | — |

**Current ratio and gap** (`metrics/peaks.tsv`):

| baseline | ratio | headroom to `<=8x` | excess over `5.4x` | excess over `4.6x` |
|---|---:|---:|---:|---:|
| 100 GB full union | 6.7101x | 1.2899x (129.0 GB) | 1.3101x (131.0 GB) | 2.1101x (211.0 GB) |
| Pile union, linear columns | 6.9140x | 1.0860x (1.420 TB) | 1.5140x (1.981 TB) | 2.3140x (3.027 TB) |
| Pile union, old floor columns | 7.4816x | 0.5184x (0.678 TB) | 2.0816x (2.723 TB) | 2.8816x (3.769 TB) |

So the accepted W76 baseline is inside the `<=8x` hard bound at both scales
(0.518x margin on the conservative Pile floor, 1.086x linear) but still does
not meet the `4.6-5.4x` target; the gap is the global View scratch, global
posting extent, the remaining m1 fragment staging and the 101 GB retained work.

## 4. Corrected target ledger and explicit amendment (W59/W61 rank-store correction)

The W53 target assumed a 3.755 GB per-band rank-cache window and old
218.371 GB columns. W59 measured that **98.30%/98.92% of types have offsets
split across bands and share head-rank groups**, so a per-band independent
closure repeats almost the whole universe: the 64-band minimal window is
**45.94 GB** (12.2× W53's 3.755 GB) and computing all band closures from the
stream costs 23 passes at 1 GB — per-band closure is not viable. W61's
`field_bytes_for()` correction then sizes the canonical minimal shared
occurrence-rank store (4 fields: ordinal, position, successor, plcp; group
header + `2*base` RMQ) at **8 B fields whenever `n`, `m` or `k` >= 2^32**:
at 100 GB `n = 1e11`, so **218.516 GB uniform** or **162.260 GB mixed-width**
(`u32` ordinal/successor, `u64` position/plcp); at Pile all fields need 8 B,
so the shared store is **2.858 TB**. Bounded paged access measured 8 pages /
64 KiB credit (13 page loads / 106,496 B for a 4,096-rank window) and
rank-chunk/64-bit addressing replaces the dense `m*4` slot array (194,000 B
directory at 100 GB, 2,537,280 B at Pile, plus a 10,485,760 B leaf window).

Recomputing the W53 target with the accepted changes:

* W60 compact columns: −56.389 GB at 100 GB / −0.738 TB Pile (already in W76).
* W72 compact carry: 20,848,336 B at 100 GB (2,501 bands × 8,336) / 272,570,528
  B at Pile (32,698 bands) — below W53's 159,679,231 / 2,087,641,538.
* W59 online census: removes the W53 census-only plan directory (2.932 GB /
  38.409 GB) to a fixed 1,052,672 B RAM bucket (+ 4,112 B max over-target
  refinement bucket); the on-disk band window is the compact selection files.
* W59 selection window correction: 5,684,348,440 B (1.53× W53's 3,712,809,408)
  and per-band selection temp 100,590,563 B (W59 online scaled to 40M rows; W53
  used a 531,693,332 B uncompact temp).
* W61 shared store replaces the W53 3,755 GB rank-cache window: add the shared
  store + rank-chunk directory, keep a bounded 64 MiB paged cache.

### 4.1 Corrected target component ledger (exact; 100 GB rows)

| component | no-store target (100 GB) | shared-uniform target (100 GB) | shared-mixed target (100 GB) | lifetime |
|---|---:|---:|---:|---|
| raw | 100,000,000,000 | 100,000,000,000 | 100,000,000,000 | persistent |
| map directory | 1,470,600,831 | 1,470,600,831 | 1,470,600,831 | persistent |
| columns (W60 compact) | 161,981,264,102 | 161,981,264,102 | 161,981,264,102 | persistent |
| selection window (W59) | 5,684,348,440 | 5,684,348,440 | 5,684,348,440 | band_window |
| selection temp (W59 40M) | 100,590,563 | 100,590,563 | 100,590,563 | band_window |
| local postings window (64 bands) | 1,752,766,659 | 1,752,766,659 | 1,752,766,659 | band_window |
| local wires window (64 bands) | 7,668,355 | 7,668,355 | 7,668,355 | band_window |
| rank-inline LCE window | 67,108,864 | — | — | band_window |
| shared rank store (W61) | — | 218,515,972,096 | 162,259,795,968 | emit |
| rank-chunk directory (W61) | — | 194,000 | 194,000 | band_window |
| m1 direct stream (memo, inside output) | 29,738,280,736 | 29,738,280,736 | 29,738,280,736 | excluded |
| m11 staging (final) | 3,922,699,728 | 3,922,699,728 | 3,922,699,728 | emit |
| m12 staging (final) | 248,999,568 | 248,999,568 | 248,999,568 | emit |
| m13 staging (final) | 20,736,537,752 | 20,736,537,752 | 20,736,537,752 | emit |
| chi chunks | 38,403,890,676 | 38,403,890,676 | 38,403,890,676 | emit |
| tail partials | 4,253,784,272 | 4,253,784,272 | 4,253,784,272 | emit |
| trailer | 2,305,821,176 | 2,305,821,176 | 2,305,821,176 | fold |
| carry ledger (W72) | 20,848,336 | 20,848,336 | 20,848,336 | emit |
| output container | 69,146,841,904 | 69,146,841,904 | 69,146,841,904 | assembly→final |
| **component union** | **410,103,771,226 (4.101x)** | **628,552,828,458 (6.286x)** | **572,296,652,330 (5.723x)** | |
| **Pile union** | **5,271,836,185,331 (5.272 TB = 4.031x)** | **8,129,763,363,379 (8.130 TB = 6.216x)** | **8,129,763,363,379 (8.130 TB = 6.216x)** | |

Target Pile columns use the W60 linear projection
(2,118,569,151,316 B); the old 2.861 TB floor would add 742.431 GB. The
mixed-width Pile store equals the uniform store (all Pile fields need 8 B).

Corrected target lifetime peaks (excluding persistent inputs, then including):

| phase | no-store 100 GB | no-store Pile | uniform 100 GB | uniform Pile |
|---|---:|---:|---:|---:|
| census | 263.552 GB (2.636x) | 3.446 TB (2.635x) | 263.552 GB | 3.446 TB |
| band emit | 368.389 GB (3.684x) | 4.726 TB (3.614x) | 586.838 GB (5.868x) | 7.584 TB (5.799x) |
| fold | 363.083 GB (3.631x) | 4.749 TB (3.631x) | 363.083 GB | 4.749 TB |
| assembly m5 | 371.023 GB (3.710x) | 4.853 TB (3.710x) | 371.023 GB | 4.853 TB |
| final | 332.599 GB (3.326x) | 4.350 TB (3.326x) | 332.599 GB | 4.350 TB |
| **peak** | **371.023 GB (3.710x)** | **4.853 TB (3.710x)** | **586.838 GB (5.868x)** | **7.584 TB (5.799x)** |

### 4.2 Explicit amendment

W53 published target **4.717x at 100 GB / 4.631x at Pile** (471.711 GB /
6.057 TB). With the W59/W61 correction:

* **Persisted shared minimal store (uniform 8 B):** 628.553 GB = **6.286x** at
  100 GB and 8.130 TB = **6.216x** at Pile. This **exceeds the 4.6-5.4x target
  band** (by 0.886x at 100 GB and 0.816x at Pile) but remains inside the `<=8x`
  hard bound (headroom 1.71x at 100 GB, 1.78x at Pile).
* **Persisted shared minimal store (mixed width):** 572.297 GB = **5.723x** at
  100 GB and 8.130 TB = **6.216x** at Pile. Exceeds 5.4x at both scales, still
  `< 8x`.
* **No persisted shared store (recommended):** 410.104 GB = **4.101x** at
  100 GB and 5.272 TB = **4.031x** at Pile — below the `4.6-5.4x` band (better
  than target), well inside `<=8x`.

Holding `<=5.4x` while persisting a shared store requires the store to be at
most **129,896,228,774 B (129.896 GB)** at 100 GB and **1,790,877,814,670 B
(1.791 TB)** at Pile: a reduction of **88.620 GB** vs uniform (or **32.364 GB**
vs mixed) at 100 GB and **1.067 TB** vs Pile uniform.

### 4.3 What must change to reach target without weakening exactness

1. **Avoid materialising the full shared store.** Route the single sequential
   occurrence stream `(type_id, rank, position)` directly into the active-band
   postings ring (W59 §4); compute PLCP inline with a bounded raw LCE page
   window (W61 64 MiB credit); derive successor/head groups from the exact
   frequency prefix sums and the `inverse`/`parse` columns already stored.
2. **If random-access persistence is required**, store only irreducible deltas:
   ordinal/position are a permutation reconstructable from the packed
   `inverse`/`parse` columns (12,725,338,016 B each at 100 GB) with one bounded
   pass; successor is derivable from rank group intervals (`head..head+freq`)
   and PLCP; compress PLCP (delta/varint) to keep the persisted store ≤ ~129.9
   GB at 100 GB / ≤ ~1.79 TB at Pile. (Do not assume 4-byte fields: at 100 GB
   and Pile the canonical width rule selects 8 B.)
3. **Keep band-local postings and View removal.** W58 confirmed the global View
   is removable for key census (online vocab+typemeta census, 1.6 MiB anon) and
   band-local emission replaces global View RAM (53 B/row) and the 162.447 GB
   posting extent; W59 confirmed per-band independent closure is not viable
   (45.94 GB window, 23 passes at 1 GB), so postings must be fed from the shared
   occurrence stream rather than a per-band closure rebuild.
4. **Do not replace the χ chunk merge with a random-RMW bitmap**
   (`MACHINE_LAW`); keep W74 bounded fan-in ≤64 and W73 bounded balanced fold.

## 5. Next major disk seam: W53 S3 full direct final m1 streaming

### 5.1 What remains in W76

W70 implemented m13 24-byte staging and bounded direct finalization of complete
canonical blocks **at assembly**; it did not remove the fragment m1 staging.
The W76 fragments still carry **m1 staging 30,856,909,557 B** (`block_records`
1,716,209,712 + `block_heads` 21,258,325,730 + `block_lengths` 7,882,374,115 =
30,856,909,557 B; 30,646,602 blocks / 31,381,597,694 runs). The remaining
fragments after removing m1 staging are **24,881,763,864 B** (m11 3,922,699,712
+ m12 245,168,736 + m13 20,709,565,944 + stage dir 3,145,728 + headers
1,183,744), already final-format. Assembly reads the staged m1 with
`ingest_block_s = 298.379 s` and `m1_dir_s = 0.281 s` (plus the 30.857 GB
fragment write + read round-trip).

### 5.2 Bounded ordered emitter / container-preallocation design

Container v7 layout (measured): 64-byte header reserve; **m1 is the first
member at offset 64**: `2,336 B member header | m1 payload | m1 directory
(16 B/block, 490,337,472 B) | m5 ...`. m1 output member is 29,738,280,736 B
(payload 29,247,940,928 + directory 490,337,472 + 2,336 header). Lexical band
order is row order, so complete canonical 1,024-run blocks may append directly
in run order.

| element | design | bound |
|---|---|---|
| ordered commit | emit bands in canonical lexical/run order; hold completed ahead-of-prefix band m1 pieces in a bounded reorder window (≤ active_range_cap/lookahead) and append the contiguous prefix | reorder window C=64 worst case ≈ 7.78 GB (W76 geometry, real-avg scaled) / 0.82 GB (2,501 bands) / 0.82 GB (32,698 bands) |
| seam block buffer | only the block straddling the canonical prefix boundary is pending; bit-concatenate with the next band's first runs and append when it reaches 1,024 runs (or EOF) | ≤ 1 block per boundary; measured max block payload **3,109 B** (+8 B pad = 3,117 B); 2,501 boundaries ≤ 7.80 MB; 32,698 ≤ 101.9 MB |
| direct blocks | a complete 1,024-run block wholly inside one band is already final padded payload (W70) and appends directly | W76 measured 30,645,581 direct / 511 seam of 30,646,092 blocks |
| output extent | open output once; write 64 B v7 header; append m1 member header (patched with final count/bytes/crc); append blocks in run order via `fallocate`/`fstat` growth; after the last block append the m1 directory; then m5/m7/m11/m12/m13/m20/m15 and the trailing container directory; `ftruncate` to exact size; `fsync` | final m1 size unknown until last seam block; growable extent or upper-bound preallocation + `ftruncate` |
| m1 directory | 16 B/block sequential entries `{payload_offset, bits}`; final offset depends on final payload size; stage (bounded) or preallocate an upper-bound gap and copy down | **490,337,472 B** at 100 GB / **6,413,172,830 B** at Pile (1.6% of m1 staging) |
| no temp/row spool | m1 payload writes directly into the container extent; only the bounded seam buffer and bounded directory staging are transient; no row/sideband spool | sequential append; no random-RMW (`MACHINE_LAW`) |

Exact architecture blockers (all in the single W47/W62 emitter/assembler, not
new flags/gates):

1. **Emission is cost-ordered and parallel** (W62 job pipeline, LPT/waves);
   direct canonical m1 append needs an ordered commit/reorder window instead of
   arbitrary range completion order.
2. **The container path is chosen only at assembly today**; direct m1 requires
   the output extent (or a growable m1 region + final redirect) to be open
   during emit.
3. **m1 directory placement** is payload-size-dependent (sits after payload);
   resolve with bounded directory staging (490 MB) or upper-bound preallocation
   + copy-down.
4. **Later members wait for global counts**: m5 (distinct χ), m11/m12/m13 counts
   and the m20/m15 trailer are produced after Run/fold; m1 streaming must not
   block their final-format staging (24.881/24.908 GB).
5. **W79 mapped Range payload** (`MAP_SHARED`): same 162.447 GB extent, but
   projected +110–120 GB mapped RSS at 100 GB; a concurrency/placement concern,
   not extra disk bytes, that must be budgeted when band-local Route replaces
   the global extent.

### 5.3 Projected bytes and time

| metric | 100 GB | Pile |
|---|---:|---:|
| m1 fragment staging removed (upper bound) | 30,856,909,557 B | 403,580,605,787 B |
| net removed with bounded 490 MB directory staging + 1 seam block | **30,366,568,968 B** | **397,167,392,189 B** |
| post-seam baseline union (linear columns) | 640.640 GB (6.406x) | 8.646 TB (6.610x) |
| post-seam baseline union (old floor columns) | — | 9.388 TB (7.178x) |
| post-seam + band-local postings/View removal | 405.657 GB (4.057x) | 5.284 TB (4.040x) |

Time (W76 directional, shared host): `ingest_block_s 298.379 s + m1_dir_s
0.281 s` is absorbed (read moves to emit as a single direct append); the 30.857
GB fragment write + read round-trip is removed (emit still writes ~29.7 GB into
the container once). Projected assembly reduction **~300–420 s** (assembly
811.6 s → ~400–510 s); the `encode_sum_s 417.872 s` overlaps the sink copy and
is not all m1. W79/W80/W81 do not change these disk bytes.

### 5.4 Prototype model result (`scripts/m1_stream_prototype.py`)

The Python model reproduces the W76 assembly classification exactly from the
real 512-band run counts and verifies ordered append, the seam buffer and the
m1-member geometry:

| case | bands | runs | blocks | direct | seam | max seam buffer | reorder bound (C=64, real-avg scaled) |
|---|---:|---:|---:|---:|---:|---:|---:|
| tiny 4-band crossing (1500 runs) | 4 | 6,000 | 6 | 2 | 4 | 2,064 B | 4,280 B |
| W76 measured 512 bands | 512 | 31,381,597,694 | 30,646,092 | **30,645,581** | **511** | 2,072 B | 7.78 GB |
| target 100 GB 2,501 bands (synthetic) | 2,501 | 31,381,597,694 | 30,646,092 | 30,643,596 | 2,496 | 2,072 B | 0.82 GB |
| target Pile 32,698 bands (synthetic) | 32,698 | 410,443,054,400 | 400,823,296 | 400,790,634 | 32,662 | 2,072 B | 0.82 GB |

All 19 prototype checks pass: canonical append order, seam blocks ≤ bands,
seam buffer ≤ measured max 3,117 B, m1 member = 2,336 + payload + 16×blocks,
and W76 direct/seam/block counts equal 30,645,581 / 511 / 30,646,092. The model
is a scheduling/accounting prototype; the C++ seam is not implemented in W83
(architecture blocker above).

## 6. Band-local postings / View removal reassessment and implementation order

| lane | finding relevant to the disk target |
|---|---|
| W58 | online `vocab`+`typemeta` root census exact with 1.6 MiB anon and no View/postings; global View removable for key census; the full refined posting partition (162.447 GB) is **not** removed by census alone; row emission still needs positions/successor ranks |
| W59 | 98.30%/98.92% of types split across bands; per-band independent closure repeats the universe (64-band minimal window 45.94 GB = 12.2× W53's 3.755 GB; 23 passes at 1 GB). Do not implement per-band closure without sharing; shared minimal store or rank-chunk access required |
| W61 | shared 4-field store 218.516 GB uniform / 162.260 GB mixed at 100 GB, 2.858 TB Pile; bounded page window (8 pages/64 KiB; 13 loads/106,496 B for 4,096 ranks) and rank-chunk/64-bit addressing (194,000 B / 2.537 MB) replace dense `m*4` |
| W77/W77c | Architecture B token-space index is a separate optional derived `XSTK1` container built by an authorized same-machine local pipeline (modes (a)/(b) against accepted Tier1); **not** a substitute for the file-index disk target; no 100 GB/Pile build authorized |
| W79 | Route root/refine encode maps the posting payload `MAP_SHARED` and picks the largest rung that fits the grant: same 162.447 GB extent, syscalls 3.45 M → 120 at 10 GB, projected +110–120 GB mapped RSS at 100 GB; disk unchanged |
| W80/W81 | parallel View compact-typemeta census (10 GB 5.14 → 0.68 s), parse root scatter capped at 8 lanes; W81 Wires+Run tiles −81% (projected Wires+Run 3.4–4.6 ks at 100 GB); no disk-component change |

Verdict: band-local postings and View removal remain the right target direction
(they are already in the target rows: View 74.364 GB / 1.183 TB removed;
posting 162.447 GB / 2.181 TB replaced by 1.753 GB / 7.668 MB windows + bounded
page cache). The open blocker is rank/position/successor/PLCP availability
without a per-band universe rebuild or a 218.516 GB / 2.858 TB persisted store.
Recommended order:

1. **Ordered m1 emitter seam** (this memo): removes 30.367 GB at 100 GB /
   397.167 GB at Pile and ~300 s of assembly read/copy; exact 100 MB/1 GB pins
   and member byte identity; self-contained on the existing pins.
2. **Inline shared occurrence-stream routing into band-local postings** (W59/
   W61 fold): emit `(type_id, rank, position)` once from the PFP rank/lift
   stage, bounded raw LCE for PLCP, route to active-band postings, delete
   per-band scratch after emit; no persisted 218.516 GB/2.858 TB store; removes
   the global posting extent and global View.
3. **Band-local View/Route/Emit with one compact carry chain** (W53 S2 with
   W72/W73 defaults): per-active-band View RAM (53 B/row), local postings
   window, per-band Wires, W59 online census/selection into the band ring,
   compact carry per band; bound C=64 / R_band=40M rows and refuse over
   metadata/credit budgets by number.
4. **Bounded chi fan-in merge** (W74 default ≤64) and **bounded tail-v2 fold**
   (W73 default ≤16 workers, list transport, spill credit); keep exact.
5. **Placement/admission governor for Pile**: inputs on nvme2 (raw+map+
   columns), working/output on nvme1; count unlinked extents and the ≥15%
   reserve before launch; validate 100 MB/1 GB/10 GB pins before any 100 GB/Pile
   launch.

Projected bytes/time for steps 1–3: step 1 −30.367 GB / ~300 s assembly; step 2
−234.983 GB net at 100 GB / −3.362 TB Pile (View+posting minus band windows) and
removes the 218.516 GB persisted-store pressure; step 3 establishes the bounded
band windows (5.784 GB at 100 GB, constant at Pile) and W59 online census
(removes 2.932 GB / 38.409 GB plan directory to a 1.05 MB RAM bucket). After
steps 1–3 the no-store union is the §4.1 **4.101x/4.031x** target.

## 7. Placement on the fresh host snapshot

Read-only host snapshot (`inputs/host-free.json`): nvme1n1 **6,281,544,056,832
B (6.282 TB free)**, nvme2n1 **5,195,935,186,944 B (5.196 TB free)**; both
15,360,854,417,408 B. W76 actually generated compact columns into scratch on
nvme1 (`-T` path), so in the as-run arrangement raw+map were on nvme2 and
columns+View+posting+route metadata+work+output were on nvme1. Exact rows in
`metrics/placement.tsv`.

| scenario | scale | nvme2 peak / reserve | nvme1 peak / reserve | fits ≥15%? |
|---|---|---:|---:|---|
| W76 as run (columns in scratch on nvme1) | 100 GB | 101.471 GB (1.9% used, 98.1%) | 399.381 GB (6.4%, 93.6%) | yes |
| W76 as run (columns on nvme1) | Pile linear | 1.327 TB (25.5%, 74.5%) | 5.490 TB (87.4%, 12.6%) | **no** |
| W76 as run (columns on nvme1) | Pile old floor | 1.327 TB (25.5%, 74.5%) | 6.233 TB (99.2%, 0.8%) | **no** |
| W53 placement rule (inputs incl. columns on nvme2) | 100 GB | 263.452 GB (5.1%, 94.9%) | 237.400 GB (3.8%, 96.2%) | yes |
| W53 placement rule | Pile linear | 3.446 TB (66.3%, 33.7%) | 3.372 TB (53.7%, 46.3%) | yes |
| W53 placement rule | Pile old floor | 4.188 TB (80.6%, 19.4%) | 3.372 TB (53.7%, 46.3%) | yes |
| target no-store | 100 GB | 263.452 GB (5.1%, 94.9%) | 107.572 GB (1.7%, 98.3%) | yes |
| target no-store | Pile | 3.446 TB (66.3%, 33.7%) | 1.407 TB (22.4%, 77.6%) | yes |
| target shared uniform | 100 GB | 263.452 GB (5.1%, 94.9%) | 323.387 GB (5.1%, 94.9%) | yes |
| target shared uniform | Pile | 3.446 TB (66.3%, 33.7%) | 4.138 TB (65.9%, 34.1%) | yes |

Finding: the W76 as-run arrangement (columns generated in scratch on nvme1) does
**not** fit at Pile with a 15% reserve on the fresh snapshot (nvme1 87.4% used
linear / 99.2% old floor). The W53 placement rule — immutable inputs (raw + map
+ columns) on nvme2, all working/output on nvme1 — fits with 33.7%/19.4% nvme2
and 46.3% nvme1 reserve. The persisted uniform shared store raises Pile nvme1
use to 65.9% (34.1% reserve) versus 22.4% for the no-store target.

## 8. Assumptions, risks and open questions

* **Projection basis.** The baseline is exact W76 measured 100 GB components.
  Pile values are projections at 13.0791x; the columns linear projection
  (2.1186 TB) may grow with Pile packed widths (parse/inverse width 5 B vs 4 B,
  typemeta widths) — the old 2.861 TB floor is retained as the conservative
  upper bound. No 100 GB/Pile run is claimed.
* **Shared rank store is the dominant unresolved cost.** It is 218.516 GB
  uniform / 162.260 GB mixed at 100 GB and 2.858 TB at Pile; persisting it
  pushes the target above 4.6–5.4x (to 6.286x/5.723x and 6.216x). The no-store
  inline path is an architecture fold (not a flag) and has not been prototyped
  end-to-end; W61's streamed writer is exact but its raw LCE page cache costs
  ~23.4 M page loads / ~96 GB copied / ~49 s at 1 GB and its temp rank buckets
  (635.7 MB at 1 GB) are not a production artifact.
* **Direct m1 seam.** The ordered emitter needs an ordered commit/reorder window
  (worst case ~7.78 GB at W76 geometry, ~0.82 GB at 2,501/32,698 bands), a
  bounded seam buffer (≤ 1 block, ≤ 3,117 B) and bounded m1 directory staging
  (490 MB / 6.413 GB). The C++ seam is not implemented here; the Python model
  reproduces the W76 direct/seam counts and canonical order.
* **Concurrency / RAM.** W79's mapped Route payload raises projected 100 GB
  mapped RSS by ~110–120 GB; band-local View metadata is 53 B/row (2.12 GB/band
  at 40M rows, 135.69 GB for 64 active bands). The fixed repair-history cap is
  2^32 in the chi-only default and the legacy 1,048,576 cap remains a blocker
  for non-chi-only consumers.
* **χ chunks** remain the largest non-output working term (38.404 GB at 100 GB /
  502.288 GB Pile); the target does not reduce them (W74 bounds the merge
  fan-in; a random-RMW bitmap is rejected by `MACHINE_LAW`).
* **No accepted artifact modified/deleted.** W76/W53/W59/W61 receipts and the
  W76 arm are read-only; all target runs use fresh paths and the same pins.

## 9. Files and reproduction

* `README.md` (this file), `commands.txt`, `identity.txt`.
* `inputs/`: `w76-components.json` (exact read-only W76 measurement),
  `host-free.json`, `sources.json`.
* `scripts/`: `measure_w76_components.py`, `pile_ledger_w83.py`,
  `m1_stream_prototype.py`, `test_pile_ledger_w83.py`.
* `metrics/`: `ledger.json`, `ledger-100g.tsv`, `ledger-pile.tsv`,
  `savings.tsv`, `reconciliation.tsv`, `lifetimes.tsv`, `peaks.tsv`,
  `placement.tsv`, `amendment.json`, `next-seam.json`,
  `m1-stream-prototype.json`.
* `logs/`: `w76-components.log`, `pile-ledger-run.log`,
  `m1-stream-prototype.log`, `test-pile-ledger.log`, `verification.txt`.

Reproduce from this receipt root (no heavy runs):

```
python3 scripts/measure_w76_components.py --out inputs/w76-components.json
python3 scripts/pile_ledger_w83.py
python3 scripts/m1_stream_prototype.py
python3 scripts/test_pile_ledger_w83.py
```
