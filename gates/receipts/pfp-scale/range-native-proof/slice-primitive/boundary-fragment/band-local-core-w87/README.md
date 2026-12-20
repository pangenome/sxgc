# W87 — band-local production fold: rank-chunk direct View/postings ring

Base: `main` `f02623c3` ("docs: dispatch W87-W90 programming lanes").
Isolated worktree; **one writer**; **no push/merge**; **no Emender/Tier1/
Tier2 edits**; **no new product flags/gates/alternate builder**; **no
100 GB/10 GB run** (read-only 100 MB inputs + 376 B synthetic fixture only).
All byte figures are **decimal** bytes/GB/TB unless labelled GiB. Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w87/`.

## 0. Result in one paragraph

W87 folds the rank-ordered occurrence stream **directly into the bounded
active-band local `SuperbandView` ring**, removing W86's per-band closure
record vectors, the O(k) type mask and the O(m) per-band base/need bitsets.
The fold processes bounded rank chunks (`chunk_ranks=262144` default):
each chunk materialises one rank-major `uint64` active-band selected mask
(C <= 64; **2,097,160 B peak**) and one event window (56 B/event;
**14,680,120 B peak**, total **16,777,280 B** vs 64 MiB declared
`rank_chunk_credit`). Pass 1 counts the exact closure per band with no
retained masks/vectors; pass 2 writes each band's records directly into its
`SuperbandView` in rank order, with passages
`need(r) = sel(r) | sel(r+1) | sel(pred(r)) | sel(pred(r+1))` proved equal to
the legacy `base ∪ extra` closure in Lean (`band-local-fold` theorem).
PLCP is computed **once per rank** through the existing bounded 64 MiB raw
page cache and shared across all active bands. On the read-only 100 MB slice
the fold reproduced the W59 oracle **field-by-field for all 12 active bands**
(`35,813,591` records, `23,735,396` groups, `52,963,802` RMQ values; all
per-band counts equal committed W59 evidence) and the active ring metadata is
`5,681,107,296 B` for 12 bands (`50.29 B/row` band 0; `56.81 B/row` ring
average). It emitted the exact W33 canonical row streams for the **open band
0** (`b9715e7e…`), **continued middle band 1** (`771dcd34…`) and **terminal
final band 11** (`3b36caea…`), with production writer `group/chi/carry`
artifacts **SHA-equal to the accepted W33 artifacts**, chi-only chunks equal
canonical convert, and tail-v2 SHA-equal for all three boundaries. Local
postings/View/marks bytes match W86/W33 pins exactly (band 0 `496,209,800 B`
View, `6,587,064 B` local posting, `402,632 B` Marks; posting target
`0.975x`). Compared with W86, the 100 MB fold removes **1,719,052,368 B** of
retained closure vectors and **9,511,872 B** of per-band bitsets plus the
`21,515,736 B` type mask, and cuts PLCP LCE work **10.99x in calls / 10.25x
in bytes / 11.41x in raw page loads**. The lab rank-order producer still
rescans accepted columns per chunk (26 scans / `1,318,940,896 B`); production
PFP rank/lift must emit the same rank-ordered event fields inline (2 shared
passes / `101,456,992 B` projected). No full shared rank store, global
View/postings, temp/spool file or random raw RMW is used. **Date:**
2026-12-20. **Load:** shared host `34.8 → 278.0` loadavg on 256 vCPUs,
8 workers `taskset 0-7`; all timings are directional only.

## 1. Method and evidence

Read-only sources (no heavy runs):

* 100 MB inputs: raw
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw`
  (`100,000,503 B`, SHA `3c965f58…`), compact columns
  `/tmp/range-summary-100m/columns` (`parse.u64`, `inverse`, `vocab`,
  `phrases.ref`, `histogram`) and map directory (hashes in `identity.txt`).
* W83 ledger/amendment/next-seam (`disk/pile-ledger-w83/metrics/ledger.json`),
  W59 committed per-band counts (`…/radix-rank-w59/evidence/100m/rank-band-counts.stderr`),
  W33 full 100 MB summary plus accepted artifacts `/tmp/w38-w33-100m`
  (`art-{0,1,10,11}`, `tail-{0,1,11}`), and W86 receipt/prototype.
* Existing private source seams read-only:
  `xsa/runtime/rolling/lexical_superband.hpp`, `online_radix_rank.hpp`,
  `finite_emit64.hpp`, `finite_route64.hpp`.
* Product tree `xsa/` and `bit6/` are unchanged (`git diff f02623c3 -- xsa
  bit6` empty). Only this receipt and the Lean invariant
  `lean/BandLocalFold.lean` + `lean/lakefile.lean` registration were added.

### 1.1 Rank-order event rule

For one active band let `sel r` mean rank `r` is selected, `succ r` its
text-order successor rank and `pred s` the inverse text-order predecessor
(`0` sentinel). The legacy closure is `base ∪ extra` (selected ranks and
their predecessors; successors and successor-minus-one). In rank order the
exact need rule is purely local:

```
need(r) = sel(r) | sel(r+1) | sel(pred(r)) | sel(pred(r+1))
```

* `sel(r)` — selected;
* `sel(r+1)` — `r` is the predecessor of selected `r+1`;
* `sel(pred(r))` — `r` is the successor of selected `pred(r)`;
* `sel(pred(r+1))` — `r` is `succ(pred(r+1)) - 1`.

No successor target set, no per-band bitmap and no random inverse/parse
lookup is needed. The lab producer emits per rank
`(type_id, ordinal, position, succ, pred_rank, pred_type)` in rank order;
selected membership is a static interval test on each band's sorted `types`
(rank-major chunk mask for current-chunk ranks; binary search for out-of-chunk
`pred` ranks). Production PFP rank/lift has the rank-indexed `rows`/inverse
fields inline (W59/W61 seam) and can emit the same fields without rescanning.

### 1.2 Direct fold into the active View ring

`scripts/band_local_fold_lab.cpp` (`route-fold`, `emit-fold`), private
receipt lab compiled with existing macros `PFP_LEXICAL_SUPERBAND`,
`PFP_RANK_METADATA_CACHE`, `PFP_ONLINE_RADIX_RANK`, refuses unless the three
runtime env gates are `=1`:

1. **Pass 1 (counts only)** — for each rank chunk, scan the accepted columns
   once for the chunk's rank events (bounded event window + rank-major selected
   mask), evaluate `need`, and accumulate exact per-band `selected`, `base`,
   `extra_only` and `records` counts. No record/mask/closure vector is kept.
2. **Reserve exact View capacities** — each active band's `SuperbandView`
   reserves exactly `records` RankRecs, `selected_ranks` sel_ranks, sorted
   `head_ranks`, and `total_group_rmq_values()` group-tree space; the sum is
   admitted against a declared `fold_metadata_credit` (192 GiB default, which
   admits 64×40 M rows; tiny credit refused by name).
3. **Pass 2 (direct fill)** — rank-order events are appended directly into
   each band's `ranks`/`sel_ranks`/group coordinates; the record's
   `plcp_known` is set iff rank `r-1` is in that band's closure, and its
   shared `plcp` value is computed once per rank via the bounded
   `RawPageCache61` (4 KiB pages, 64 MiB credit). Group RMQ trees are then
   built in place from the folded View records; `local_control_bytes` and
   `fill_stats()` are set exactly as the W86/local emit path expects.
4. **Route/Emit/Write** — existing band-local `BasicRoute`, `EmitT`, writer,
   chi-only chunks, carry and tail-v2 are run unchanged on the folded View.

All chunk/event/mask/probe/credit/refusal counts are printed on
`W87_FOLD_TOTAL` / `W87_EMIT_FOLD`; per-band counts and metadata bytes on
`W87_FOLD_BAND`; oracle comparison on `W87_FOLD_ORACLE_BAND`.

### 1.3 Bounds and named refusals (exercised)

* runtime gates `PFP_LEXICAL_SUPERBAND=1`, `PFP_RANK_METADATA_CACHE=1`,
  `PFP_ONLINE_RADIX_RANK=1` (exit 75);
* `fold_band_count_budget` (`C <= 64`), `fold_chunk_geometry` (`chunk_ranks>0`);
* `rank_chunk_credit` (event window + rank-major mask above declared credit);
* `fold_metadata_credit` (sum of active-band View metadata above declared ring
  credit);
* `raw_cache_credit` (raw LCE credit below one page);
* `fold_middle_band_requires_boundary_state` (non-prefix band without
  boundary/carry);
* internal exactness: `fold_rank_duplicate`, `fold_rank_missing`,
  `fold_successor_missing`, `fold_stream_count`, `fold_count_partition`,
  `fold_selected_group_missing`, `fold_selected_type_mismatch`,
  `fold_selected_plcp_missing`, `fold_record_extent`,
  `fold_record_rank_order`, `fold_group_rmq_values`, `fold_rmq_total`.

All 9 external refusals are recorded in `metrics/summary.json` (`refusals`).

## 2. Fixture slice (376 B raw, `m=177`, `k=26`, 11 bands)

`scripts/band_local_fold_gate.py` generates deterministic periodic PFP columns
with repeated types, duplicate/split descriptors, a unique terminal and
contiguous per-type rank intervals. W59 online selection emits 11 compact
`XSBANDS2` files. Rank-chunk direct fold (`chunk_ranks=64`, 3 chunks, 6 scans)
is exact against `online59::rank_closure_online` for all 11 bands
(`counts_equal=1 records_equal=1 groups_equal=1`; 405 records, 896 RMQ
values, 346 selected ranks, 357 base, 48 extra-only). Open band 0 fold emit
row SHA `7ca77357b9c79865a5ff489ee9d421fe247fd734daf177f7c435939af106dd9f`
(41 rows) equals baseline `lexical_superband_lab emit-local`, and
`local_metadata_bytes` is equal (`11,208 B`). Fixture chunk peak 4,160 B vs
1,048,576 B credit.

## 3. 100 MB slice: exact multi-band routing, rows and artifacts

Fresh W59 online compact selection (`12` bands, `145,032,347 B`,
`23,735,396` records) is generated read-only from the accepted columns.

### 3.1 Exact multi-band routing vs W59 oracle

| check | W87 rank-chunk direct fold (12 bands) |
|---|---:|
| fold event passes | **2** (lab chunk-rescan scans: 26 / 1,318,940,896 B) |
| chunk geometry | 262,144 ranks, 13 chunks, 26 chunks processed |
| chunk event / mask / total peak | 14,680,120 / 2,097,160 / **16,777,280 B** (credit 67,108,864) |
| selected ranks | 25,862,317 |
| base ranks | 30,018,513 |
| extra-only ranks | 5,795,078 |
| closure records | 35,813,591 |
| groups / RMQ values | 23,735,396 / 52,963,802 |
| active ring View metadata | **5,681,107,296 B** (12 bands, 56.81 B/row avg; band 0 50.29 B/row) |
| retained closure vector / type mask / bitsets | **0 / 0 / 0 B** |
| shared PLCP LCE calls / bytes | 3,170,530 / 135,238,448 |
| bounded raw cache loads / bytes | 727,132 / 2,978,302,639 (64 MiB credit) |
| oracle exactness | **all 12 bands exact** (counts, records, PLCP, group trees) |
| W59 per-band counts | **12/12 exact** (types/selected/base/extra/records/groups/rmq) |
| process peak RSS (route+oracle) | 6,238,036 KiB |

The W87 totals equal the committed `ONLINE_BAND_TOTAL` exactly
(`selected_ranks=25,862,317`, `records=35,813,591`, `groups=23,735,396`,
`rmq_values=52,963,802`), per-band fields equal all 12 `ONLINE_BAND` lines,
and every `W87_FOLD_ORACLE_BAND` reports `counts_equal=1 records_equal=1
groups_equal=1 exact=1`. Unlike W86, non-selected closure records also carry
their exact PLCP (`plcp_known=true` when `r-1` is in the band closure),
matching the W59 oracle and removing emit-time recomputation
(`outside_prev_lcp_calls=0`).

### 3.2 Open / middle / final exact rows and production artifacts

| quantity | band 0 open | band 1 continued middle | band 11 terminal final |
|---|---:|---:|---:|
| row SHA-256 | `b9715e7e…` **exact** | `771dcd34…` **exact** | `3b36caea…` **exact** |
| rows / row_base | 9,867,574 / 0 | 9,918,952 / 9,867,574 | 3,101,100 / 96,899,404 |
| run_base | 0 | 5,021,219 | 37,645,635 |
| local View metadata B | 496,209,800 (W86 pin) | 510,075,744 (W86 pin) | 341,931,992 |
| local posting extent B | 6,587,064 | 6,721,328 | 2,435,232 |
| marks bytes B | 402,632 | 402,632 | 402,632 |
| fold time / chunk peak | 13.35 s / 16,777,280 B | 14.06 s / 16,777,280 B | 10.02 s / 16,777,280 B |
| fold LCE calls / bytes | 3,044,104 / 126,046,624 | 3,050,363 / 119,381,704 | 2,216,798 / 79,020,504 |
| emit total s (host-loaded) | 55.98 | 71.41 | 21.00 |
| emit raw LCE calls | 480,668 | 590,899 | 136,904 |
| writer runs / carry run_base | 5,021,219 / 5,021,219 | 6,945,655 / 11,966,874 | 1,001,886 / 38,647,521 |
| writer group B | 10,887,768 | 13,463,424 | 2,128,328 |
| writer chi raw B | 31,983,544 | 44,340,944 | 6,137,608 |
| carry B / m13 fixes | 16,552 / 0 | 21,800 / 164 | 72,616 / 1,752 |
| chi-only chunks B | 3,284,127 | 4,241,456 | 862,759 |
| tail-v2 B | 1,037,656 | 1,230,136 | 359,960 |

Band 0/1/11 rows are exact W33 pins. Production `xsa_finish` outputs
`group/chi/carry` are **SHA-equal to accepted W33 artifacts**
(`/tmp/w38-w33-100m/art-{0,1,11}`); carry structs match W33 runs/fixes/
`run_base`/`next_row`; chi-only chunks equal `chi_test convert` of the
canonical chi fragment and match W33 chunk byte counts; `stream-context`
tail-v2 `XSAFRGT2` files match W33 tail byte counts and are **SHA-equal to
accepted `tail-{0,1,11}.bin`**. Band 11 boundary state is constructed from
the committed W33 `manifest-10.json` and the accepted `art-10/carry`; band 1
uses the band-0 state and carry.

## 4. Accounting vs W86 and the W83 no-store target

W83 ledger target rows are unchanged: no-store union **410,103,771,226 B
(4.101x) at 100 GB / 5,271,836,185,330 B (4.031x) at Pile**, versus
6.286x/5.723x/6.216x with a persisted shared store. W87 implements the fold
mechanism that makes the no-store target feasible; no 100 GB/Pile measurement
is claimed. Full ledger: `metrics/w87-accounting.json` / `.tsv`.

| quantity | W86 prototype (100 MB) | W87 fold (100 MB) | change |
|---|---:|---:|---:|
| per-band closure record vectors (`record_bytes_cols`) | 1,432,543,640 B | **0** | eliminated |
| per-band need-rank vectors (`need_rank_bytes`) | 286,508,728 B | **0** | eliminated |
| O(k) type mask | 21,515,736 B | **0** | eliminated |
| per-band base+need bitsets | 9,511,872 B | **0** | eliminated |
| rank-major chunk mask peak | — | **2,097,160 B** | bounded |
| chunk event + mask peak | — | **16,777,280 B** | bounded (64 MiB credit) |
| PLCP LCE calls / bytes | 34,850,722 / 1,386,455,368 | **3,170,530 / 135,238,448** | 10.99x / 10.25x |
| raw page loads / bytes | 8,296,492 / 33,982,097,532 | **727,132 / 2,978,302,639** | 11.41x |
| local posting band 0 | 6,587,064 B | **6,587,064 B** | exact equality |
| local View band 0 | 496,209,800 B | **496,209,800 B** | exact equality |
| emit RSS band 0 | 1,451,340 KiB | **1,339,436 KiB** | −7.7% |
| route+oracle RSS (12 bands) | 6,088,248 KiB | **6,238,036 KiB** | ring holds full Views |

**Projections at 100 GB / Pile (W83 ledger values; not runs):**

* **Masks eliminated:** W86's 12-band base+need bitsets are 396,328 B/band/
  bitset at 100 MB → 50,729,984,000 B for 64 bands at 100 GB, plus type mask
  21,515,736,000 B → **72,245,720,000 B eliminated**, replaced by the fixed
  **2,097,160 B** rank-major chunk mask (independent of `C <= 64`).
* **Closure vectors eliminated:** 1,719,052,368 B retained at 100 MB; W87
  retains zero (band-0 emit intermediate 148,121,856 B → 0).
* **Active View ring at 64×40 M rows:** band-0 basis `50.29 B/row` →
  `2,011,476,377 B/band`, **128,734,488,133 B** for 64 bands (W53 53 B/row
  reference 135.68 GB); 12-band ring average `56.81 B/row` →
  `2,272,431,465 B/band`, **145,435,613,782 B** for 64 bands, both under the
  declared **192 GiB (206,158,430,208 B)** ring metadata credit.
* **Local postings:** band 0 `6,587,064 B` for 9,867,574 rows →
  `26,701,858 B` per 40 M-row band vs target `27,386,979 B` (**0.975x**);
  64-band target window **1,752,766,659 B**.
* **PLCP/LCE credit:** shared one-LCE-per-rank PLCP through the 64 MiB raw
  page cache removes per-band PLCP recomputation; exact vs W59.
* **No persisted shared store:** avoids **218,515,972,096 B uniform /
  162,259,795,968 B mixed at 100 GB** and **2,857,991,749,632 B at Pile**;
  removes global View **74,363,693,677 B** and global posting net
  **160,619,609,850 B** at 100 GB (W83 savings).
* **Bounded Marks:** `finiteemit Marks` remains O(m) for full-universe ties
  unless the exact rank window is used; measured band-0 `marks_bytes=402,632`
  at 100 MB (~397 MB at 100 GB per lane/band projection).
* **Disk/temp:** no temp/spool/rank-store file, no global View/postings, no
  random raw RMW; only the band-local posting extent (`6.59 MB` band 0) and
  existing work artifacts.

## 5. Production seam, blockers and remaining work

1. **PFP rank/lift inline rank-order events (blocker).** The lab producer
   scans the accepted columns once per rank chunk per pass (`26` scans /
   `1,318,940,896 B` at 100 MB) because it only has text-order
   `parse.u64`/`inverse`. Production PFP lift already has rank-indexed
   `rows` (`pos`, `next` successor) and the inverse scatter; it must emit the
   rank-ordered event fields `(rank, type_id, ordinal, position, successor,
   pred_rank, pred_type)` inline (2 shared passes, `101,456,992 B` projected),
   eliminating the chunk rescan. Until that seam lands, the lab's scan factor
   (13x) is not Pile-production timing.
2. **Active-band ring admission/placement.** The fold fills C <= 64 local
   Views with a declared 192 GiB metadata credit and 64 MiB chunk credit;
   production must wire the ring slot lifecycle (fill band, emit, retire
   selection/scratch, reuse slot), local postings per band, and the W83
   placement governor (inputs on nvme2, working/output on nvme1).
3. **Pred membership cost.** `selected(pred(r))` uses binary search over the
   band's sorted type ids when `pred_rank` is outside the current rank chunk
   (`135,037,584` probes at 100 MB). Correct and bounded in memory, but a
   production seam can replace it with a chunked type-rank interval index or
   a bounded predecessor lookup cache; no correctness gap.
4. **Marks and raw window.** `finiteemit Marks` stays O(m) for full-universe
   ties; production should use the exact rank window/streamed marks for Pile.
   Emit still maps raw/compact columns for `at_offset`/`before_successor`
   (ordinal lookup), as W86 noted; the fold itself uses only the bounded raw
   page cache for PLCP and maps no global View/postings.
5. **No 100 GB/Pile run.** All 100 GB/Pile numbers are W83 projections; the
   measured slice is 100 MB/fixture only. Host load was heavily contended
   (`34.8 → 278.0` loadavg); timing comparisons are directional, not a
   performance claim.

## 6. Lean invariant

`lean/BandLocalFold.lean` (registered as `lean_lib BandLocalFold`) models the
rank-order local rule and proves:

* `local_need_eq_closure`: with `ValidSel` (`¬ sel 0`) and `ValidPredSucc`
  (`pred`/`succ` inverse on positive ranks, sentinel 0), for every positive
  rank `x`, `localNeed sel pred x ↔ closureNeed sel succ x` (the exact legacy
  `base ∪ extra` closure);
* `chunk_bytes_monotone`, `chunk_credit_admits_iff`,
  `chunk_credit_refuses_over`: the bounded chunk event+mask admission/refusal;
* `ring_records_monotone`: `C` active bands with bounded per-band records.

`lake build BandLocalFold` passes. Only `local_need_eq_closure` and
`chunk_credit_refuses_over` use core `propext, Classical.choice, Quot.sound`
(from `omega`); the other two are axiom-free. No `sorry`, no Mathlib, no new
axioms.

## 7. Files and reproduction

Receipt root:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w87/`

* `README.md`, `commands.txt`, `identity.txt`.
* `scripts/`: `band_local_fold_lab.cpp` (private lab),
  `band_local_fold_gate.py` (fixture + 100 MB gate),
  `w87_ledger.py`, `test_w87_ledger.py`.
* `metrics/`: `summary.json` (full gate summary), `w87-accounting.json`,
  `w87-accounting.tsv`.
* `logs/`: `compile.log`, `compile-nogate.log`, `fixture/*`, `100m/*`,
  `w87-ledger.log`, `test-w87-ledger.log`, `lean-build.log`,
  `lean-axioms.log`, `verification.txt`.
* Non-receipt: `lean/BandLocalFold.lean`, `lean/lakefile.lean` (registration
  only).

Reproduce from the worktree root (no 100 GB/Pile run):

```
python3 gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w87/scripts/band_local_fold_gate.py \
  --profile all --work /tmp/w87-band-local-fold \
  --evidence gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w87/logs \
  --metrics gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w87/metrics
python3 gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w87/scripts/w87_ledger.py
python3 gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w87/scripts/test_w87_ledger.py
(cd lean && lake build BandLocalFold)
```
