# W86 — band-local View/postings + inline occurrence-rank routing prototype

Base: `main` `a062e113` ("docs: dispatch W84-W86 post-W82 lanes"). Isolated
worktree; **one writer**; **no push/merge**; **no Emender/Tier1/Tier2 edits**;
**no product flags/gates/alternate builder**; **no 100 GB/10 GB run** (read-only
100 MB inputs and a 376 B synthetic fixture only; 100 MB inputs were never
written). All byte figures are **decimal** bytes/GB/TB. Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w86/`.

## 0. Result in one paragraph

The W83 no-store target (**4.101x at 100 GB / 4.031x at Pile**, versus 6.286x /
5.723x with a persisted shared occurrence-rank store) requires avoiding the
global View (`74.363693677 GB` / `1.183 TB`), the global posting extent
(`162.447153728 GB` / `2.181 TB`) and the persisted shared rank store
(`218.515972096 GB` uniform / `162.259795968 GB` mixed / `2.857991749632 TB`
Pile). W86 implements a **lab-only band-local execution core**: one sequential
occurrence stream `(type_id, rank, position, successor)` is routed inline to the
exact rank closure of any bounded set of active bands (`C <= 64`) in **two
shared stream passes**, reconstructs PLCP through a **bounded 64 MiB raw page
cache** (no full raw mapping in the router, no persistent rank store), and
fills a band-local `SuperbandView` whose existing `Route`/`Emit`/writer/chi/tail
chain emits the exact canonical rows. On the read-only 100 MB slice the router
reproduced the W59 oracle **field-by-field for all 12 active bands** (`35,813,591`
records, `23,735,396` groups, `52,963,802` RMQ values; 12/12 per-band counts
equal the committed W59 evidence). It emitted band 0 (`b9715e7e…`, `9,867,574`
rows) and continued middle band 1 through the exact band-0 state/carry chain
(`771dcd34…`, `9,918,952` rows; `run_base 5,021,219 -> 11,966,874`). The
production writer produced `m1/m11/m12/m13/chi/carry` artifacts byte-identical
to the baseline writer (band 0: runs `5,021,219`, group `10,887,768 B`, carry
`16,552 B`, chi raw `31,983,544 B`, chi chunks `3,284,127 B` == canonical
convert, tail-v2 `1,037,656 B`). The single shared stream did **2 passes /
6,341,062 events / 101,456,992 B** versus W59's per-band independent closure
**12 passes / 38,046,372 events / 608,741,952 B** (6x less stream work), and
measured band-local postings `6,587,064 B` (scaled `26.70 MB` per 40 M-row band
vs target `27.39 MB`, 0.975x) and local View metadata `50.29 B/row` (vs W53's
53.0 B/row reference; 128.73 GB RAM for 64x40 M rows). The prototype does **not**
yet fuse the stream directly into the local postings ring: it retains a
per-active-band closure window in RAM (`record_bytes_cols 1,432,543,640 B` for
12 bands + `need_rank` `286,508,728 B`), which is the explicit next seam
(§6). Named refusals bound active bands, type-mask credit, raw LCE credit and
missing middle-band state; a clean Lean invariant proves the one-pass inline
need set equals the legacy `base ∪ extra` closure. No 100 GB/Pile measurement
is claimed beyond the accepted W83 ledger. **Date:** 2026-12-20.

## 1. Method and evidence

Read-only sources (no heavy runs):

* 100 MB inputs: `raw` `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw`
  (`100,000,503 B`, SHA `3c965f58…`), compact columns
  `/tmp/range-summary-100m/columns` (`parse.u64`, `inverse`, `vocab`,
  `phrases.ref`, `histogram`) and map directory (read-only; hashes in
  `identity.txt`).
* W83 ledger/amendment/next-seam (`disk/pile-ledger-w83/metrics/ledger.json`),
  W33 full 100 MB receipt (`…/lexical-superband-full-w34-w35-integration/w33-full-100m/summary.json`),
  W59 committed per-band closure counts
  (`…/online-tape-machine/radix-rank-w59/evidence/100m/rank-band-counts.stderr`),
  and W58/W59/W61/W52/W39/W33/W53 design receipts.
* Existing private source seams read-only: `xsa/runtime/rolling/lexical_superband.hpp`,
  `online_radix_rank.hpp`, `occurrence_rank_cache.hpp`, `finite_emit64.hpp`,
  `finite_route64.hpp`, `raw_rank_view64.hpp`.
* No accepted artifact was modified or deleted; product tree `xsa/` and `bit6/`
  are unchanged (`git diff a062e113 -- xsa bit6` empty).

The prototype lives only in this receipt (`scripts/band_local_core_lab.cpp`,
`scripts/band_local_core_gate.py`, `scripts/w86_ledger.py`,
`scripts/test_w86_ledger.py`); the only non-receipt changes are the Lean
invariant `lean/BandLocalCore.lean` and its `lakefile.lean` registration.

## 2. Prototype: inline occurrence routing into band-local rank closure

`scripts/band_local_core_lab.cpp` (`route-closure`, `emit-inline`) is compiled
with the existing private macros `PFP_LEXICAL_SUPERBAND`,
`PFP_RANK_METADATA_CACHE`, `PFP_ONLINE_RADIX_RANK` and refuses unless the three
runtime env gates are `=1`. It is not part of any product build or default path.

### 2.1 Routing rule and exactness

For active band `b` let `sel_b(r)` mean rank `r` is a selected occurrence rank
of a type selected by band `b` (its entire frequency interval
`head..head+freq-1`). The legacy rank closure is `base ∪ extra`:

* `base`: every selected rank and its predecessor (`r-1` when `r>1`);
* `extra`: every selected rank's successor and `successor - 1`.

The inline router walks the single text-order occurrence stream once
(`online59::RankStream59`, equivalently the PFP rank/lift stage event stream)
and marks, per active band, every event whose rank is **selected or the
successor of a selected occurrence** (`target`), plus `target - 1`. Because
successor of an event is simply the next stream rank, one pending event is
enough; no random inverse/parse lookup and no rank→slot array is used. Pass 2
fills `(rank, ordinal, position, type_id, successor)` records for the exact
need set, sorts each band's records by rank, and computes PLCP for every record
whose `rank-1` is also in the closure through one shared
`online59::RawPageCache61` (4 KiB pages, **64 MiB credit**). The Lean theorem
`BandLocalCore.inline_need_eq_closure` proves this need set equals
`base ∪ extra` for every positive rank.

### 2.2 Emit over inline-routed metadata

`emit-inline` opens `SuperbandView` through the precomputed-selection
constructor with `build_maps=false` (no `build_rank_maps`, no global View, no
posting extent, no shared rank store) and installs the routed closure as the
band's local `ranks` / `head_ranks` / `sel_ranks` / group RMQ / `local_control_bytes`.
It then runs the existing band-local `route64::BasicRoute` +
`finiteemit::EmitT` and emits the canonical 12-byte row stream. The existing
production writer (`xsa_finish`), chi-only writer, canonical chi converter and
`xsa stream-context` tail-v2 are run on those rows. For a middle band the
`--prev-state` boundary state and `--carry-in` carry are consumed exactly as in
the existing band-local emit path; a middle band without them is refused by
`inline_middle_band_requires_boundary_state`.

### 2.3 Prototype refusals and bounds (exercised)

* runtime gates `PFP_LEXICAL_SUPERBAND=1`, `PFP_RANK_METADATA_CACHE=1`,
  `PFP_ONLINE_RADIX_RANK=1` (exit 75);
* `route_band_count_budget` (`C <= 64`),
  `route_type_mask_credit` (O(k) type→band mask guard),
  `raw_cache_credit` (credit below one raw LCE page),
  `inline_middle_band_requires_boundary_state`;
* internal exactness checks: `route_rank_duplicate`,
  `route_rank_permutation`, `route_base_outside_need`,
  `route_record_count`, `route_record_rank_order`, `route_need_rank_missing`,
  `route_need_rank_extra`, `route_selected_rank_count`, `route_plcp_extent`.

All 7 external refusals are recorded in `metrics/summary.json` (`refusals`).

## 3. Fixture slice (376 B raw, `m=177`, `k=26`, 11 bands)

`scripts/band_local_core_gate.py` generates deterministic periodic PFP columns
with repeated types (`freq > 1`), duplicate/split descriptors, a unique
terminal type and contiguous per-type rank intervals. W59 online selection
emits 11 compact `XSBANDS2` files (`52,260 B`). Routing all 11 active bands in
two shared passes is exact against `online59::rank_closure_online`
(counts/records/PLCP/group RMQ; `all_exact=1`). Inline emit of band 0 row SHA
`7ca77357b9c79865a5ff489ee9d421fe247fd734daf177f7c435939af106dd9f`
(`41` rows) equals the baseline `lexical_superband_lab emit-local` row SHA, and
`local_metadata_bytes` is equal (`11,208 B`).

## 4. 100 MB slice: exact multi-band routing, rows, writer/chi/tail

All inputs are read-only; fresh compact selection is produced by the W59
online lab (`12` bands, `145,032,347 B`, scan `4.87 s`, finalize `0.24 s`,
`VmHWM 6.9 MB`).

### 4.1 Exact inline routing vs W59 per-band closure and oracle

| check | W86 shared inline routing (12 bands) | W59 per-band independent closure |
|---|---:|---:|
| occurrence stream passes | **2** | 12 |
| occurrence events | **6,341,062** | 38,046,372 |
| stream bytes | **101,456,992** | 608,741,952 |
| selected ranks | 25,862,317 | 25,862,317 |
| base ranks | 30,018,513 | 30,018,513 (sum) |
| extra-only ranks | 5,795,078 | 5,795,078 (sum) |
| closure records | 35,813,591 | 35,813,591 |
| groups / RMQ values | 23,735,396 / 52,963,802 | 23,735,396 / 52,963,802 |
| min record bytes (fb=4) | 573,017,456 | 573,017,456 |
| min group bytes (fb=4) | 496,679,960 | 496,679,960 |
| oracle exactness | **all 12 bands exact** (records, PLCP, group trees, counts) | oracle source |
| route probes / hits | 38,046,372 / 35,813,591 | — |
| PLCP raw LCE calls / bytes | 34,850,722 / 1,386,455,368 | — |
| bounded raw page cache | 64 MiB credit; 8,296,492 loads / 33.98 GB copied | mapped raw, no page loads |
| router phase s (excl. oracle) | pass1 0.436 / pass2 1.336 / sort 3.157 / PLCP 16.715 / total 22.639 | closure total 2.664 (mapped raw) |
| process peak RSS (router + oracle comparison) | 6,088,248 KiB | 1 GB W59 VmHWM 65,872 KiB (per-band one-at-a-time) |

Per-band counts (`types`, `selected_ranks`, `base_ranks`, `extra_only`,
`records`, `groups`, `rmq_values`) equal the committed W59
`rank-band-counts.stderr` for all 12 bands, and totals match
`ONLINE_BAND_TOTAL` (`selected_ranks=25,862,317`, `records=35,813,591`,
`groups=23,735,396`, `rmq_values=52,963,802`, `min_record_bytes=573,017,456`,
`min_group_bytes=496,679,960`). The prototype holds all 12 closures at once on
the 100 MB slice (12 bands); the W83 active-band window is `C=64`, so production
must keep only the active ring, not all bands.

### 4.2 Exact rows and production artifacts (band 0 + continued band 1)

| quantity | W86 inline band 0 | W86 inline band 1 (continued middle) | baseline / W33 pin |
|---|---:|---:|---:|
| row SHA-256 | `b9715e7e…` **exact** | `771dcd34…` **exact** | same pins |
| rows | 9,867,574 | 9,918,952 | 9,867,574 / 9,918,952 |
| descriptors | 9,368,841 | 9,521,999 | same |
| row_base / run_base | 0 / 0 | 9,867,574 / 5,021,219 | same |
| local View metadata B | 496,209,800 (50.29 B/row) | 510,075,744 | baseline 512,876,768 (band 0) |
| local posting extent B | 6,587,064 | 6,721,328 | same baseline / W33 |
| marks bytes | 402,632 | 402,632 | same |
| inline route s / emit total s | 2.445 / 34.801 | 2.281 / 32.575 | baseline 34.616 (band 0) |
| writer runs | 5,021,219 | 6,945,655 | 5,021,219 / 6,945,655 |
| carry-out run_base | 5,021,219 | 11,966,874 | same W33 |
| writer group B | 10,887,768 | 13,463,424 | same W33 |
| writer chi raw B | 31,983,544 | 44,340,944 | same W33 |
| carry B / m13 fixes | 16,552 / 0 | 21,800 / 164 | same W33 |

Parity checks against the baseline oracle on band 0: rows/descriptors/pages/
local_base_pages/row_base/row_end/run_base/posting_extent/posting_peak/
posting_wire/pages_bytes/marks_bytes/arena_bytes/local_lce_calls/
outside_position_reads/outside_prev_lcp_calls/sort_pairs/sort_textcmp/
first_desc_p/first_desc_pred/last_p/last_pred are identical. Baseline
`raw_lce_calls=3,025,951` minus inline emit `raw_lce_calls=736,087` equals
`2,289,864 = selected_ranks - 1` (the baseline PLCP build was replaced by the
router's page-cache PLCP). Group/carry/chi files written from inline band-0
rows are **byte-identical** to the writer run on baseline rows; production
chi-only chunks (`3,284,127 B`) equal `chi_test convert` of the canonical chi
fragment; tail-v2 (`1,037,656 B`, `XSAFRGT2`) is byte-identical to baseline and
matches the W33 band-0 pin. Band 1 is emitted through the exact band-0
boundary state and band-0 carry (`run_base 5,021,219`) and its writer
carry-out continues at `11,966,874` with m13 fixes `164`.

## 5. Accounting vs the W83 no-store target

W83 ledger values (exact, from `disk/pile-ledger-w83/metrics/ledger.json`) and
W86 slice measurements (`metrics/w86-accounting.json` / `.tsv`):

| quantity | 100 GB | Pile | basis |
|---|---:|---:|---|
| no-store target union | **410,103,771,226 (4.101x)** | **5,271,836,185,330 (4.031x)** | W83 ledger |
| shared-store target (uniform fb=8) | 628,552,828,458 (6.286x) | 8,129,763,363,378 (6.216x) | W83 ledger |
| shared-store target (mixed width) | 572,296,652,330 (5.723x) | 8,129,763,363,378 (6.216x) | W83 ledger |
| global View removed | 74,363,693,677 | 1,183,000,000,000 | W83 savings |
| global posting extent removed (net) | 160,619,609,850 | 2,179,172,456,122 | W83 savings |
| band windows added (net cost) | 5,784,939,003 | 5,784,939,003 | W83 savings |
| band-window sum (selection 5.684 GB + temp 0.101 GB + local postings 1.753 GB + LCE 64 MiB + wires 7.67 MB) | 7,612,482,881 | 7,612,482,881 | W83 target rows |
| persisted shared rank store avoided | 218,515,972,096 uniform / 162,259,795,968 mixed | 2,857,991,749,632 | W61 correction |
| replaced W53 rank-cache window | 3,754,931,769 | 3,754,931,769 | W83 savings |

Measured 100 MB slice reconciliation:

* **Shared stream vs per-band rebuild.** 2 shared passes / 6,341,062 events /
  101,456,992 B vs 12 per-band passes / 38,046,372 events / 608,741,952 B
  (**6.0x** less pass/event/stream work); fanout is `35,813,591 / 3,170,531 =
  11.3` closure records per occurrence across 12 active bands.
* **Local postings.** Band-0 posting extent `6,587,064 B` for `9,867,574` rows →
  `26,701,858 B` per 40 M-row band, versus target
  `1,752,766,659 / 64 = 27,386,979 B` per band (**0.975x**); 64 active bands
  target `1.753 GB` disk window. This is the band-local window replacing the
  `162.447 GB` global posting extent (whole-corpus 100 MB oracle posting
  extent `115,373,840 B`; band-0 local posting is `0.057x` of it for `9.9/100`
  of the rows).
* **Local View metadata / rank window.** Measured `50.29 B/row` (band 0,
  `496,209,800 B`; baseline `512,876,768 B = 51.98 B/row`) vs W53's `53.0
  B/row` reference (which is RAM, not disk): `2.011 GB/band` at 40 M rows;
  `128.73 GB` RAM for 64 active bands (reference `135.68 GB`). The global View
  scratch (`58,258,522 B` 100 MB oracle; `74.364 GB` 100 GB target) is not
  created.
* **No persisted shared store.** The router never writes or reads an
  `XSRKMC01`-style store; the 12-band closure window is evidence of exactness
  and active-window size only (`closure_min_bytes_total_100m = 1,069,697,416 B`
  = `573,017,456 + 496,679,960`; band 0 `93,431,956 B`). Avoiding the shared
  store removes the `218.516 / 162.260 GB` (100 GB) or `2.858 TB` (Pile) row
  that would otherwise push the target to 6.286x/5.723x/6.216x.
* **Bounded raw LCE.** PLCP uses a 64 MiB, 4 KiB-page cache: 8,296,492 page
  loads / 33.98 GB copied / 16.715 s for all 12 bands at 100 MB (the W59
  mapped-raw closure takes 2.66 s total). This is the measured cost of removing
  the input-sized raw mapping from the closure path; production should keep a
  raw window or use the rank/lift stage's own LCE.
* **Target union check.** The W83 no-store union row sum reconciles exactly to
  `410,103,771,226 B` (4.101x) at 100 GB and `5,271,836,185,330 B` (4.031x) at
  Pile; the measured slice is consistent with its per-band windows (posting
  0.975x, View 0.949x of the 53 B/row reference) but no 100 GB/Pile run is
  claimed.

## 6. Production seam, order, boundedness and remaining blockers

Recommended seam (single default build; no new flag/gate/alternate builder):

1. **PFP naming/type stage** (W59 fold): accumulate the fixed `1,052,672 B`
   first/two-byte census and emit compact `XSBANDS2` per-band selections into
   the C-band ring. Measured 100 MB: `145,032,347 B`, `4.68 s`, `6.9 MB HWM`.
2. **PFP rank/lift stage** (this seam): expose the sequential occurrence event
   stream `(type_id, rank, position, successor)` inline. Pass 1 routes each
   event to the active bands that need it (`selected`, successor, predecessor,
   successor-1) and pass 2 fills band-local closure records; PLCP uses the
   bounded raw/LCE window; no persisted shared store, no per-band inverse/parse
   scan. At 100 MB this replaces 12 per-band passes with 2 shared passes.
3. **Active-band ring**: keep `C <= 64` band-local View metadata in RAM
   (`~2.1 GB/band` at 40 M rows, `~135.7 GB` declared pool), local postings
   (`1.753 GB` target window, `27.39 MB/band`), local wires (`7.67 MB`), one
   compact carry per band (`8,336 B`), delete each band's selection/scratch
   after emit. Refuse over declared metadata/credit budgets by number.
4. **Route/Emit/Write**: reuse the existing band-local Route/Emit, `xsa_finish`
   group/m11/m12/m13, chi-only chunks, tail-v2 fold, compact carry and stitch
   chain unchanged. Proven exact on bands 0/1 (rows, writer artifacts, carry);
   stitch inputs are byte-identical to baseline, and the 12-band stitch itself
   is unchanged (W33 receipt pins).
5. **Placement/admission** (W83 order): inputs (raw+map+columns) on nvme2,
   working/output on nvme1; count unlinked extents and the ≥15% reserve; pin
   100 MB/1 GB/10 GB before any 100 GB/Pile launch.

Remaining blockers / boundedness gaps (not claimed as solved):

* **Direct-to-postings fusion is not implemented.** The prototype routes to a
  per-band closure vector (`record_bytes_cols 1,432,543,640 B` for 12 bands +
  `need_rank_bytes 286,508,728 B` + PLCP arrays) and then fills
  `SuperbandView`. At 100 GB a 64-band closure window is `45.94 GB` (W59)
  versus the target's `1.753 GB` local posting window; production must fold
  events directly into the band-local posting/View structures and keep only
  the active window, not a per-band rank table.
* **O(k) type mask and O(m) per-band bitsets.** The prototype uses a
  `uint64[k]` type→band mask (`21,515,736 B` at 100 MB; ~20 GB at 100 GB
  `k≈2.5e9`) and two `m/64`-word bitsets per band (`4,755,936 B` for 12 bands;
  ~398 MB per bitset per band at 100 GB). Production must chunk these
  (W61 rank-chunk/64-bit addressing) or route from the PFP rank/lift stage by
  rank chunk; `route_type_mask_credit` is the prototype guard, not a Pile
  solution.
* **`Marks` is O(m) for full-universe tie batches.** Measured band-0
  `marks_bytes=402,632 B` at `m=3,170,531`; at 100 GB a full-universe Marks is
  ~397 MB per lane/band unless the exact rank window (`begin_window`) or
  streamed marks is used.
* **Raw LCE/emit mapping.** The router's PLCP uses the bounded 64 MiB page
  cache, but the emit `SuperbandView` still maps raw and compact columns
  (parse/inverse/vocab/refs) for predecessor/LCE and `at_offset`/`before_successor`
  (`parse_ids[j]` random ordinal lookup). Production inline routing should
  supply the previous occurrence type/stride and a bounded raw window.
* **Emitted slice width.** Rows were emitted for band 0 (prefix) and band 1
  (continued middle) only; bands 2–11 closure metadata are exact vs oracle,
  but their row/stitch chain was not re-emitted here. The 12-band W33 gate
  pins remain the stitch oracle; writer artifacts for bands 0/1 are
  byte-identical to baseline.
* **No Pile/100 GB run.** All target bytes are W83 projections; measured
  ratios are 100 MB/fixture values. Host load was high (loadavg `211→73` on
  256 vCPUs; 8 workers `taskset 0-7`), so timings are directional only.

## 7. Lean invariant

`lean/BandLocalCore.lean` (registered as `lean_lib BandLocalCore`) models the
one-pass inline need set and proves:

* `inline_need_eq_closure`: for every selected-rank predicate `sel`, successor
  map `succ`, and positive rank `x`, `inlineNeed = base ∪ extra` (the exact
  legacy closure);
* `base_subset_inlineNeed` / `extra_subset_inlineNeed` (axiom-free);
* `window_records_monotone`: `C` active bands with `R <= Rmax` records stay
  within `C * Rmax`;
* `shared_route_reads_bounded`: with `C >= 2`, two shared stream passes read
  no more than independent per-band passes (`C * stream`);
* `min_record_bytes_closed`, `group_rmq_even`, `lce_window_monotone`,
  `lce_window_refuses_over_credit`.

`lake build BandLocalCore` passes; only `inline_need_eq_closure` uses core
`propext, Classical.choice, Quot.sound`; the other four main lemmas are
axiom-free. No `sorry`, no Mathlib, no new axioms.

## 8. Files and reproduction

Receipt root:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w86/`

* `README.md`, `commands.txt`, `identity.txt`.
* `scripts/`: `band_local_core_lab.cpp` (private lab),
  `band_local_core_gate.py` (fixture + 100 MB gate), `w86_ledger.py`,
  `test_w86_ledger.py`.
* `fixture/`: deterministic 376 B fixture (`raw`, `cols/`, 11 compact
  `sel/selection-*.bin`).
* `metrics/`: `summary.json` (full gate summary), `w86-accounting.json`,
  `w86-accounting.tsv`.
* `logs/`: `compile.log`, `compile-nogate.log`, `fixture/*`, `100m/*`,
  `w86-ledger.log`, `test-w86-ledger.log`, `lean-build.log`,
  `lean-axioms.log`, `verification.txt`.
* Non-receipt: `lean/BandLocalCore.lean`, `lean/lakefile.lean` (registration
  only).

Reproduce from the worktree root (no 100 GB/Pile run):

```
python3 gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w86/scripts/band_local_core_gate.py \
  --profile all --work /tmp/w86-band-local-core \
  --evidence gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w86/logs \
  --metrics gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w86/metrics
python3 gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w86/scripts/w86_ledger.py
python3 gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/band-local-core-w86/scripts/test_w86_ledger.py
(cd lean && lake build BandLocalCore)
```
