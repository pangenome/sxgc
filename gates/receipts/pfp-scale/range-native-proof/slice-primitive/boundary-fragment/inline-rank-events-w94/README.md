# W94 — inline rank-ordered PFP event producer + chunked-mask fold

Base: `main` `af03b0c9` ("docs: dispatch W93 unified architecture and W94
inline rank-event producer"). Isolated worktree; **one writer**; **no
push/merge**; **no Emender/Tier1/Tier2 edits**; **no new product flags/gates/
alternate builder**; **no 100 GB/10 GB full run**. Read-only inputs: fixture
(376 B synthetic), 100 MB accepted slice, and a 1 GB band-0 slice. Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/inline-rank-events-w94/`.

The only non-receipt code edits are the bounded rank-ordered event seam in the
existing PFP View/rank stage `xsa/runtime/rolling/raw_rank_view64.hpp` and the
private Lean invariant `lean/InlineRankEvents.lean` + `lean/lakefile.lean`
registration. No product env flag, gate, builder, CLI or accepted artifact is
changed or added.

## 0. Result in one paragraph

W94 replaces W87's lab producer (one text-order rescan of the accepted columns
per rank chunk: **26 scans / 1,318,940,896 B** at 100 MB) with a bounded
rank-ordered event producer over the **existing PFP rank stage's rank-indexed
columns** (`pos`/`psi`/`ordinal`, emitted by a new `rank_events_only` path in
`rawview::View::from_parse`, which skips PLCP/RMQ and the byte-adjacent suffix
check and drops the transient `starts`/`heads` columns). The fold reads those
rank-indexed columns sequentially in **2 shared passes** (pass 1 exact closure
counts, pass 2 direct local View fill), one exact chunk slice per rank chunk,
with bounded event/mask/inverse-page/type-index buffers and credits; it creates
**no fold-owned shared rank store, global postings or temp/spool file**. Every
one of the **3,170,531** 100 MB events was verified field-by-field
(`type_id, ordinal, position, successor, pred_rank, pred_type`) against the W87
legacy producer: **0 mismatches**. The 12-band fold reproduced the committed
W59 counts and W59 oracle **12/12 exact** (`35,813,591` records, `23,735,396`
groups, `52,963,802` RMQ values), the three canonical row streams exact
(`b9715e7e…`, `771dcd34…`, `3b36caea…`), and production `xsa_finish`
group/chi/carry, chi-only chunks and tail-v2 **SHA-equal to the accepted W33
artifacts** for bands 0/1/11. Compared with W87, the measured 100 MB work
drops stream passes **26 → 2**, stream bytes **1,318,940,896 → 152,186,048 B
(8.67x)**, pred membership probes **135,037,584 → 67,519,056 (2.00x)**, route
fold wall **42.27 → 14.06 s** (host load differed: W87 logavg 34.8→278, W94
6.54→7.08; counts are the load-independent evidence), and emit fold wall
**13.35/14.06/10.02 → 4.36/4.34/3.88 s**. Shared PLCP work is unchanged and
exact (**3,170,530 LCE calls / 135,238,448 B / 727,132 raw page loads /
2,978,302,639 B**). Route RSS is **6,459,248 KiB vs 6,238,036 KiB (+3.5%)**
from the sampled type index (64.5 MB) plus the retained rank-event columns
(31.7 MB) and inverse cache (12.7 MB); emit RSS is **+8.9%** band 0
(1,459,532 vs 1,339,436 KiB). At 1 GB, band 0 fold is exact against the W59
oracle (`21,751,215` records, `9,848,615` groups, `22,008,862` RMQ values) and
all **31,784,026** producer events are exact; the fold runs 2 shared passes in
60.98 s with a 3.81 GB retained / 5.13 GB peak rank-stage scratch and a 128
MiB inverse credit holding the 127.1 MB inverse once. Remaining blockers are
explicit: the production `pfp_lift`/rank stage must emit these event fields
directly into the band ring (the current lab still consumes its rank-indexed
columns: 41.36 GB retained / 57.66 GB peak projected at 100 GB), and
`pred_rank` must be emitted inline from text-order adjacency because the
compact inverse at 100 GB is 12.7 GB (random per-rank inverse reads do not
scale); full 100 GB/Pile is not run or claimed. Lean `InlineRankEvents` proves
the unchanged closure rule and the new type-index/inverse-cache credit bounds.
**Date:** 2026-12-20.

## 1. Implementation

### 1.1 Rank-order event producer over the PFP rank stage

`raw_rank_view64::View` already materialises the rank-indexed `pos` (byte
position), `psi` (text-order successor rank) and `ordinal` (text ordinal)
columns from the compact `parse.u64`, `typemeta` and `inverse` columns, plus
the vocabulary. W94 adds:

* `View::event_ordinal(r)`, `View::event_type_of_ordinal(j)` and
  `View::event_type(r)` accessors (six lines) for the exact event fields;
* `View::from_parse(..., bool rank_events_only=false)` where the lab calls
  with `true`: it builds the same rank-indexed `pos`/`psi`/`ordinal` columns
  from the compact columns, then releases the transient text-order `starts`
  and head bitmap and returns without PLCP/RMQ or the byte-adjacent suffix
  check (the fold computes its own shared PLCP). The default `false` path is
  byte-for-byte the existing product View path; no runtime flag, gate or
  alternate builder exists.

`w94::RankEventProducer` (`scripts/inline_rank_events_lab.cpp`) then emits the
W87 event fields in rank order from those rank-indexed columns:

```
for rank r in [lo, hi_eff]:
  ordinal     = view.event_ordinal(r)
  type_id     = view.event_type_of_ordinal(ordinal)
  position    = view.position(r)
  successor   = view.successor(r)
  pred_rank   = ordinal ? inverse[ordinal-1] : 0   // bounded page cache
  pred_type   = ordinal ? view.event_type_of_ordinal(ordinal-1) : 0
```

Each fold pass calls `begin_pass()` once and `produce_chunk(lo, hi_eff)`
sequentially over the 13 chunks; every rank-indexed column is read once per
pass. `pred_rank` is the existing compact inverse column at ordinal-1 through
a bounded 4 KiB page cache (`--inverse-page-bytes`, `--inverse-credit`,
default 64 MiB). The lab's compact columns are produced by the gate from the
accepted legacy columns into the exact production `XSCIDS01`/`XSCTYP01`/
`XSCINV01` formats (`make_compact_columns`), then consumed by the production
`rawview::View` rank stage; no new rank-store format is written.

### 1.2 Chunked masks, pred-mask reuse and sampled type index

W87's need rule is unchanged:

```
need(r) = sel(r) | sel(r+1) | sel(pred(r)) | sel(pred(r+1))
```

The fold still materialises one rank-major active-band selected mask per rank
chunk (`chunk_ranks=262144`, `span * 8 B` peak **2,097,160 B**) and one
bounded event window (`span * 56 B` peak **14,680,120 B**; total chunk peak
**16,777,280 B <= 64 MiB `rank_chunk_credit`**). Two changes reduce pred
membership cost without changing closure exactness:

1. **Pred-mask reuse.** Each event's pred mask is computed once and carried as
   the next event's `pred_next` (W87 queried `events[i].pred` and
   `events[i+1].pred`, computing every event's pred mask twice). Pred membership
   probes drop **135,037,584 → 67,519,056** at 100 MB; pass 1/pass 2 both use
   the same number of lookups (one per event per pass; lookahead overlaps
   contribute 13 extra).
2. **Bounded sampled type-id block index.** For each band, `type_index[b]` is
   the first position in the band's sorted `types` with `id >= b*block`; a
   pred membership query binary-searches only `types[type_index[b] ..
   type_index[b+1]]` instead of the full list. `block` is the smallest power
   of two admitting `B * (ceil(k/block)+1) * idx_width` within
   `--type-index-credit` (default 64 MiB): 100 MB 12 bands uses block 2
   (`64,547,280 B`, 96,173,700 comparisons vs ~135 M × log2 types before); 1 GB
   band 0 uses block 2 (`50,673,324 B`). At 100 GB it stays bounded at 64 MiB
   (block 8192 for 64 bands, k≈2.06e9); it is not an O(k) per-type mask.

### 1.3 Credits and refusals (exercised)

Existing W87 refusals/gates remain: runtime gates `PFP_LEXICAL_SUPERBAND=1`,
`PFP_RANK_METADATA_CACHE=1`, `PFP_ONLINE_RADIX_RANK=1` (exit 75);
`fold_band_count_budget`, `fold_chunk_geometry`, `rank_chunk_credit`,
`fold_metadata_credit`, `raw_cache_credit`,
`fold_middle_band_requires_boundary_state`, and all internal exactness
assertions. New refusals: `fold_type_index_credit` (sampled index above its
credit), `inverse_cache_credit` (page cache credit below one page), plus
producer/internal checks (`rank_event_chunk`, `fold_event_ordinal`,
`inverse_cache_geometry`/`extent`/`ordinal`/`read`,
`fold_type_index_extent`). All **11** external refusals are recorded in
`metrics/summary.json` (`refusals`).

## 2. Fixture and 100 MB exactness

Fixture (`376 B`, `m=177`, `k=26`, 11 bands): producer event oracle
**177/177 exact, 0 mismatches**; direct fold exact vs W59 closure oracle for
all 11 bands (405 records, 896 RMQ values); open band-0 row SHA equals the
baseline `lexical_superband_lab emit-local` stream; `metadata_bytes` equals
`11,208 B`; 11 refusals exercised (including the two new credits).

100 MB (read-only raw `100,000,503 B`, compact columns generated from accepted
`/tmp/range-summary-100m/columns`; `m=3,170,531`, `k=2,689,467`,
`terminal=901,698`; fresh W59 selection 145,032,347 B / 12 bands):

| check | W94 100 MB |
|---|---:|
| producer events checked vs W87 legacy producer | **3/3,170,531 exact, 0 mismatch** |
| fold shared passes / chunks | **2** / 13 chunks (26 chunk reads, 2 passes) |
| fold stream bytes (rank cols + parse + inverse value) | **152,186,048** (76,093,032 + 50,728,680 + 25,364,336) |
| rank-stage retained / peak scratch | **31,705,310 / 44,783,758 B** |
| inverse page loads / bytes (64 MiB credit) | **3,097 / 12,682,188 B** (12.68 MB inverse fits) |
| chunk event / mask / total peak | 14,680,120 / 2,097,160 / **16,777,280 B** (credit 67,108,864) |
| type index bytes / block / comparisons | 64,547,280 / 2 / 96,173,700 |
| W59 per-band counts / oracle | **12/12 exact**; all counts, records, PLCP, group RMQ exact |
| selected / base / extra-only / records | 25,862,317 / 30,018,513 / 5,795,078 / 35,813,591 |
| groups / RMQ values / metadata ring | 23,735,396 / 52,963,802 / **5,681,107,296 B** |
| shared PLCP LCE calls / bytes | 3,170,530 / 135,238,448 |
| raw page loads / bytes (64 MiB credit) | 727,132 / 2,978,302,639 |
| route fold wall / CPU / peak RSS | **14.062 s / user 22.539 + sys 8.331 s / 6,459,248 KiB** |
| work disk (unique files under work dir) | 800,240,044 B including compiled tools + fixture; the 100 MB work dir is 798,196,788 B = 249,895,420 B compact cols + 145,032,347 B selections + 274,667,708 B row streams + 109,058,606 B writer artifacts + 19,542,707 B chi/tail/state scratch; fold itself creates no temp/spool |

Open/middle/final bands 0/1/11 rows are the W33 pins (`b9715e7e…`,
`771dcd34…`, `3b36caea…`), local View metadata (`496,209,800` / `510,075,744` /
`341,931,992 B`), posting extents (`6,587,064` / `6,721,328` / `2,435,232 B`)
and Marks (`402,632 B`) match W86/W87/W33 exactly; production writer
group/chi/carry, chi-only chunks and tail-v2 are SHA-equal to accepted W33
artifacts. Emit fold wall/CPU/RSS at bands 0/1/11: **4.358/4.344/3.884 s**,
user+sys **36.397/35.384/13.016 s**, peak RSS **1,459,532/1,474,568/931,996
KiB**; emit PLCP LCE calls unchanged (480,668 / 590,899 / 136,904);
`outside_prev_lcp_calls=0`.

### 1 GB band-0 check (affordable; full 23-band ring/emit not run)

Read-only raw `1,000,000,665 B`, accepted `/tmp/cols1g` converted to compact
(`k=25,336,659`, `m=31,784,026`, terminal 5,951,369), W52 band-0 selection
60 MB. Command/taskset/load in `logs/1g/route-band0.stderr` (loadavg
6.56→6.92, `taskset 0-7`). Producer event oracle **31,784,026/31,784,026
exact, 0 mismatches**. Fold **2 shared passes** over 122 chunks; W59 oracle
exact (`21,751,215` records, `9,848,615` groups, `22,008,862` RMQ values,
counts/records/groups equal). Wall **60.976 s** (pass1 12.811 + pass2 46.338 +
build 1.421), user+sys **59.109+33.145 s**, RSS **6,979,972 KiB**; stream
1,525,639,040 B; shared LCE **18,665,247 / 1,120,274,158 B**; raw page loads
**16,142,546 / 66,119,810,059 B**; type index 50,673,324 B block 2; inverse
page cache **128 MiB credit** (127,139,840 B cap) holds the 127,136,168 B
compact inverse once with **31,040 page loads**. This is a band-0 exactness
check only; the full 23-band ring, rows/artifacts and 100 GB/Pile remain
unrun.

## 3. Accounting vs W87/W86 and 100 GB projection

Full ledger: `metrics/w94-accounting.json` / `.tsv` (W83 target rows
unchanged: no-store union **410,103,771,226 B = 4.101x at 100 GB**,
**5,271,836,185,330 B = 4.031x at Pile**).

| quantity (100 MB, 12/1 active bands) | W86 | W87 | W94 | change |
|---|---:|---:|---:|---:|
| producer passes / rescans | 2 text-order | 26 text-order chunk scans | **2 rank-order shared** | 13x fewer scans |
| stream bytes | 101,456,992 | 1,318,940,896 | **152,186,048** | 8.67x lower vs W87 |
| pred membership probes | (bitsets) | 135,037,584 | **67,519,056** | 2.00x lower |
| LCE calls / bytes | 34,850,722 / 1,386,455,368 | 3,170,530 / 135,238,448 | **3,170,530 / 135,238,448** | unchanged |
| raw page loads / bytes | 8,296,492 / 33,982,097,532 | 727,132 / 2,978,302,639 | **727,132 / 2,978,302,639** | unchanged |
| closure vectors / type mask / bitsets | 1.719 GB / 21.5 MB / 9.5 MB | 0 | 0 | unchanged |
| chunk mask / event / total peak | — | 2,097,160 / 14,680,120 / 16,777,280 | same | bounded <= 64 MiB |
| route fold wall / RSS | — | 42.268 s / 6,238,036 KiB | **14.062 s / 6,459,248 KiB** | 2.99x wall; +3.5% RSS |
| emit fold wall (b0/b1/b11) | — | 13.35/14.06/10.02 s | **4.36/4.34/3.88 s** | 3.06/3.24/2.58x |
| emit RSS (b0/b1/b11) | 1,451,340 KiB b0 | 1,339,436/1,355,564/810,192 KiB | **1,459,532/1,474,568/931,996 KiB** | +9.0/+8.8/+15.0% |
| local posting / View / Marks | 0.975x target | exact | **exact** | unchanged |
| fold temp/spool | 0 | 0 | **0** | rank-stage scratch only |

**100 GB projections (linear/W83/W82 values; not runs):**

* Event stream passes stay **2**; logical stream bytes scale
  **152,186,048,000 B** vs W87 lab rescans **1,318,940,896,000 B** (rank
  columns 76.09 GB + parse 50.73 GB + inverse logical 25.36 GB).
* Pred probes scale to **67.519 B**; the sampled type index remains bounded
  at the declared **64 MiB** credit (block 8192 for 64 bands at k≈2.06e9),
  independent of k; closure/metadata ring unchanged (**145.44 GB** projected
  at 64×40 M rows, under 192 GiB credit; band-0 50.29 B/row).
* PLCP shared LCE/page work is the same algorithm as W87 (one LCE per rank
  through a 64 MiB raw page cache; 100 MB measured 3.17 M calls / 135.24 MB /
  727 k loads). At 100 GB this is a known raw-window cost, not a new W94
  regression.
* **Blocker A — rank-stage output materialisation.** `rank_events_only`
  retains `ordinal+position+psi` **41,357,348,344 B** and peaks at
  **57,661,687,605 B** at 100 GB (from W82's View column geometry; 74.36 GB
  full View before dropping `starts`/`head`/`aligned`/`rmq`). Production
  `pfp_lift`/rank must emit the event fields directly into the band-local
  ring (bounded 64 MiB rank-inline window) instead of materialising these
  rank-indexed columns; otherwise Pile still carries a global rank store.
* **Blocker B — `pred_rank` inverse lookup.** At 100 MB the 12.68 MB compact
  inverse fits the 64 MiB page cache (3,097 loads); at 1 GB the 127.14 MB
  inverse needs 128 MiB credit to fit once (31,040 loads). At 100 GB `m`
  still fits u32, so the inverse is **12,725,337,952 B** and a 64 MiB cache
  holds ~0.5%; random per-rank `inverse[ordinal-1]` lookups would miss almost
  every event. Production lift must emit `pred_rank` inline from its
  text-order adjacency (or route by bounded rank chunk) — this is the main
  remaining producer seam.
* Local postings remain **0.975x** target (`26,701,858 B` per 40 M-row band;
  64-band window 1.753 GB); `finiteemit Marks` remains O(m) for full-universe
  tie batches (**402,632 B** band 0 at 100 MB; ~397 MB at 100 GB per
  lane/band projection) until the exact rank window is wired; no global
  View/postings or persisted shared store is created by the fold; no random
  raw RMW; no fold temp/spool file.
* **Work disk:** W94 100 MB work dir unique files **800,240,044 B** (compiled tools + fixture + 100 MB work
  dir 798,196,788 B = compact columns 249,895,420 B + selections 145,032,347 B
  + row streams 274,667,708 B + writer artifacts 109,058,606 B + chi/tail/state
  19,542,707 B); rank-stage scratch is
  unlinked file-backed scratch, retained 31,705,310 B / peak 44,783,758 B in
  the stage process; the fold itself writes no temp/spool. At 100 GB the
  projected rank-stage scratch is the 57.66 GB peak / 41.36 GB retained above;
  removal of that store is Blocker A.

## 4. Remaining production seam / blockers

1. **Wire inline event emission into `pfp_lift`/PFP rank stage (Blocker A).**
   W94 proves event fields can be emitted exactly in rank order from the rank
   stage's output and consumed in 2 shared passes at 64 MiB chunk/64 MiB type
   index/64 MiB inverse credit. The production seam is to emit the same six
   fields directly during rank/lift into the band-local ring (no rank-indexed
   `pos`/`psi`/`ordinal` columns, 41.36 GB retained / 57.66 GB peak at
   100 GB). No product flag/gate/alternate builder is required or added.
2. **Emit `pred_rank` inline (Blocker B).** The lab's bounded inverse page
   cache is exact and small at 100 MB/1 GB; it does not scale to 100 GB.
   `pfp_lift`'s text-order pass already knows the previous occurrence rank;
   emitting it with the event (or a bounded rank-chunk predecessor route)
   removes the random inverse lookup entirely. `pfp_lift`'s existing
   rank-indexed `rows(start,next)` plus the inverse scatter are the intended
   inline seam.
3. **Active-band ring lifecycle/placement.** Fill/emit/retire per band with
   the declared 192 GiB metadata credit, local postings per band, and W83
   placement (inputs nvme2, working/output nvme1) remain unwired; no new ring
   state was added here.
4. **`finiteemit Marks` O(m) ties.** Unchanged: band-0 `marks_bytes=402,632`
   at 100 MB; production should use the exact rank window/streamed marks for
   Pile. Emit still maps raw/legacy compact columns for `at_offset`/
   `before_successor`, as W86 noted.
5. **No 100 GB/10 GB run.** 100 MB (12 bands, rows/artifacts bands 0/1/11) and
   1 GB band-0 closure only; all 100 GB/Pile figures are projections from
   measured 100 MB/1 GB ratios and W82/W83 geometry. Host load was low during
   the W94 gate (`6.54 → 7.08` on 256 vCPUs; 8 workers `taskset 0-7`) and
   `6.56 → 6.92` for the 1 GB band-0 run; W87's comparison run was contended
   (`34.8 → 278.0`), so timing ratios are directional while stream/scan/probe/
   LCE counters are load-independent.

## 5. Lean invariant

`lean/InlineRankEvents.lean` (registered as `lean_lib InlineRankEvents`) imports
`BandLocalFold` and proves, with core Lean only (no Mathlib, no `sorry`, no new
axioms):

* `local_need_unchanged`: W94 keeps W87's rank-chunk exact closure rule
  (`localNeed ↔ closureNeed` under valid selection/pred-succ);
* `type_index_credit_admits_iff` and `type_index_credit_refuses_over`:
  sampled type-id block index bytes admission/refusal against
  `type_index_credit_bytes`;
* `inverse_cache_cap_le_credit`: a bounded `page`-byte inverse page cache
  `min pages (credit/page)` never exceeds its declared credit bytes;
* `chunk_credit_unchanged`: the W87 rank-chunk event+mask credit is unchanged.

Axiom log: `logs/lean-axioms.log`; build log: `logs/lean-build.log`.

## 6. Files and reproduction

Receipt root:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/inline-rank-events-w94/`

* `README.md`, `identity.txt`, `logs/commands.txt`, `logs/commands-1g.txt`,
  `logs/verification.txt`.
* `scripts/`: `inline_rank_events_lab.cpp` (private lab producer + fold +
  event oracle), `inline_rank_events_gate.py` (fixture + 100 MB gate),
  `w94_ledger.py`, `test_w94_ledger.py`.
* `metrics/`: `summary.json`, `w94-accounting.json`, `w94-accounting.tsv`.
* `logs/`: compile/nogate, fixture, 100m, 1g, lean build/axioms,
  commands, verification, ledger logs.
* Non-receipt: `xsa/runtime/rolling/raw_rank_view64.hpp` (event accessors +
  `rank_events_only` default-false path), `lean/InlineRankEvents.lean`,
  `lean/lakefile.lean` (registration only).

Reproduce from the worktree root (no 100 GB/Pile run):

```
python3 gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/inline-rank-events-w94/scripts/inline_rank_events_gate.py \
  --profile all --work /tmp/w94-inline-rank-events \
  --evidence gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/inline-rank-events-w94/logs \
  --metrics gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/inline-rank-events-w94/metrics
# 1 GB band-0 producer/fold exactness (see logs/commands-1g.txt; needs /tmp/cols1g and /tmp/w52-1g-full)
python3 gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/inline-rank-events-w94/scripts/w94_ledger.py
python3 gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/inline-rank-events-w94/scripts/test_w94_ledger.py
(cd lean && lake build InlineRankEvents)
```
