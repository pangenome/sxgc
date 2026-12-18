# W31 updated 100 GB and 1.31 TB Pile working-disk / one-day estimate

All figures come from `capacity-inputs.json`, this W31 arm's
`metrics/metrics.json`, and the accepted receipts named in the inputs.
**Measured** means directly observed in the named accepted receipt (M5 100 GB,
W15/W16/W18, W19, W21/W22/W24, W23, W26) or in W31; **projected** means a
linear ratio, an M5 raw count divided by a measured ratio, or W21/W24 synthetic
store geometry. No Pile run and no full gated 100 GB product build were run in
this lane. Regenerate `capacity-estimate.json` / `.tsv` with
`python3 scripts/capacity_estimate.py`.

## 1. Measured inputs

The W23 10 GB ratios, W15/W18 1 GB ratios, W19 repair-ledger compact carries,
W21/W22/W24 directory/construction geometry, W5 tail-v2 measurements and M5 100
GB legacy component measurements are unchanged from W26
(`capacity-inputs.json`). W31 updates the measured 100 GB plan-only terms:

| W31 measured term | Value |
|---|---:|
| View scratch peak (unlinked) | 74,363,693,677 B |
| Posting extent / peak (unlinked) | 166,727,913,296 B |
| Final bands / max depth / depth passes | 12,372 / 619 / 618 |
| Slots preliminary -> final (target) | 18,243,776 -> 18,191,360 (13,682,832) |
| Refined offsets / root offsets | 192,390,850,170 / 84,966,237,833 |
| Census bytes / posting read bytes | 615,677,256,261 / 386,468,624,272 |
| Paged directory file / pages / page bytes | 64,368,640 B / 194 / 331,776 B |
| Paged construction store extent / touched | 77,971,456 / 77,639,680 B |
| Paged construction bounded floor / work credit / window credit | 15,048,144 / 12,109,056 / 2,654,208 B |
| Route floor max anonymous (W26 flat was 101,371,824 B) | **15,236,624 B** |
| Wall / Route wall / Route CPU / average cores | 3,096.7 s / 2,747.58 s / 87,365.76 CPU-s / 29.35 (Route 31.80) |
| M5 100 GB full-run reference (measured legacy) | 20,983 s; helper 19,182.51 s; Route 8,555.62 s |

## 2. Updated 100 GB working-disk projection

Decimal GB. The M5 row is measured legacy; updated rows apply the new gates'
measured W23 ratios where a full combined artifact exists and measured
M5/W26/W31 floors where no gated 100 GB product run exists.

| 100 GB component | M5 legacy GB | Updated low GB | Updated high GB | Label / basis |
|---|---:|---:|---:|---|
| Input columns | 218.371 | 218.371 | 218.371 | measured M5 (W23 10 GB ratio would give 236.0 projected) |
| Unlinked View scratch | 74.364 | 74.364 | 74.364 | measured M5 and W26/W31 (74,363,693,677 B) |
| Unlinked posting extent peak | 166.767 | 166.767 | 166.767 | measured M5 and W26/W31 (166,727,913,296 B) |
| Paged Route directory file | n/a | 0.064 | 0.064 | measured W31 64,368,640 B (194 pages; pinned 2,654,208 B) |
| Paged construction store (transient) | n/a | 0.078 | 0.078 | measured W31 77,971,456 B extent; Route metadata peak 0.142 GB |
| Chi artifacts | 193.483 raw | 29.190 | 32.309 | projected M5 raw / W23 6.628x and W23 3.2309 GB/10 GB x 10 |
| Boundary fragments | 66.807 | 66.807 | 74.987 | measured M5 low; projected W23 linear high |
| Writer groups | 54.651 | 0.000 | 0.000 | measured W23 chi-only |
| Context tails | 22.770 (18.517 repeated m15) | 4.254 | 6.934 | measured M5 m20 partials low; projected W23 linear high |
| Carries / local summaries / logs | 2.541 | 0.033 | 0.367 | projected W19 512-range compact low; W23 ratio high |
| Wires | 0 | 0.408 | 0.408 | projected W23 ratio |
| Trailer | in fold | 3.687 | 3.687 | projected W23 ratio |
| Output container | 69.147 | 69.147 | 77.805 | measured M5 low; projected W23 linear high |
| **Sum including output** | 799.754 helper subtotal (no output) | **633.05** | **656.02** | projected; +0.078 GB transient construction store gives 633.13-656.10 GB |
| **Sum excluding output** | 799.754 | **563.91** | **578.22** | projected; **221.5 GB below M5 helper subtotal at the high end** |

W31 adds a measured 77,971,456 B (0.078 GB) paged construction file extent
(bands 1,566 -> 12,372; 25 input + 16 frontier + 194 output pages) to the
Route metadata footprint. Combined with the 64,368,640 B directory file the
measured Route metadata peak is ~0.142 GB, versus W26's 64,368,640 B directory
plus 63,938,496 B transient flat metadata. Disk is essentially unchanged; the
gain is anonymous memory: the Route floor maximum fell from 101,371,824 B to
15,236,624 B (-86,135,200 B, -84.97%, 6.65x).

## 3. Updated 1.31 TB Pile projection

Pile input 1,307,910,000,000 B = 13.0791x the 100 GB input. Fixed floors use the
stocktake Pile sensitivity; artifacts scale the updated 100 GB terms by
13.0791.

| Pile component (TB) | Low | High | Label / basis |
|---|---:|---:|---|
| Input columns | 2.861 | 2.861 | projected stocktake Pile sensitivity |
| View scratch | 1.183 | 1.183 | projected stocktake Pile sensitivity |
| Posting extent peak | 2.181 | 2.181 | projected stocktake Pile sensitivity |
| **Fixed inputs + View + postings** | **6.225** | **6.225** | projected |
| Paged directory/construction extent | 0.011 | 0.011 | projected W24 162,696-band store geometry |
| Chi chunks | 0.382 | 0.423 | projected |
| Boundary fragments | 0.874 | 0.981 | projected |
| Tails (tail-v2, m15 once) | 0.056 | 0.091 | projected |
| Carries + logs | 0.0004 | 0.0048 | projected compact / W23 ratio; cap blocker below |
| Wires | 0.005 | 0.005 | projected |
| Trailer | 0.048 | 0.048 | projected |
| Output container | 0.904 | 1.018 | projected |
| **Total including output** | **8.506** | **8.806** | projected; excludes page locator (0.012 TB), FS overhead, front-stage scratch |

Available space measured at W31 start was **8.210 TB on `/mnt/nvme1n1` and 5.256
TB on `/mnt/nvme2n1`** (13.466 TB combined). `nvme1n1` alone cannot hold
8.51-8.81 TB with a >=15% reserve; the fixed 6.225 TB floor dominates. W31's
paged construction store at 100 GB (0.078 GB) and Pile geometry projection
(0.011 TB) remain negligible against the fixed floors.

## 4. Capacity / correctness blockers retained

1. **Repair-history cap.** W19 compact carries fit disk, but the semantic cap
   is 1,048,576 repairs; M5 measured 88,612 max prefix repairs at 100 GB and
   linear Pile is ~1.16M, above the cap. No cap policy is approved.
2. **Route construction floor is now bounded in the parallel/lookahead path.**
   W31 measured the W25+W27 paged construction path active at 100 GB 1 GiB:
   bounded floor 15,048,144 B, work credit 12,109,056 B, window credit
   2,654,208 B, max Route floor anonymous 15,236,624 B (vs W26 flat
   101,371,824 B). Remaining floor is dominated by flat root metadata before
   construction starts (first Route floor line 8,114,800 B; final emit bounded
   floor 52,003,748 B) plus fixed lane/plan structures.
3. **No 100 GB full run with all gates.** Chi/fragments/tails/output ratios
   remain 10 GB/1 GB measured extrapolations; no full gated 100 GB product
   build or Pile run exists.
4. **Paged directory vs band count.** W31 measured 12,372 bands, 194 pages,
   64,368,640 B file, 2,654,208 B pinned window, 38,649 lookups / 776 page
   loads / 768 evictions (`plan_adopts=0` in plan-only). The directory digest
   differs from W26 (`e5f76391bf55e84e` vs `80d9053560aa03f1`) because W25's
   paged construction leaves encode band/layout records differently from W26's
   flat W21 directory; a 100 MB diagnostic in this lane reproduced the pattern
   (paged-lookahead `a2a209472ef249d1` vs serial-paged/W21
   `08ba15f46d4899b1`, same plan `c2811632...`). W25's full-index parity showed
   unchanged lane output bytes; the field-level directory difference remains a
   follow-up.

## 5. One-day wall math

Pile one-day = 86,400 s; 100 GB-equivalent budget = **6,605.96 s**; required Pile
rate = **15.14M input positions/s**.

| Evidence | Measured wall | vs 100 GB one-day budget | Linear Pile projection |
|---|---:|---:|---:|
| M5 100 GB full run | 20,983 s (5:49:43) | 3.18x | 3.18 days |
| M5 100 GB helper only | 19,182.51 s | 2.90x | 2.90 days |
| M5 100 GB Route only | 8,555.62 s | 1.30x | 1.30 days |
| W23 10 GB combined (all gates) | 2,610.27 s | 3.95x at 100 GB linear | 3.95 days |
| W23 100 GB 4 GiB plan-only | 4,276.87 s | 0.65x | 0.65 day |
| W26 100 GB 1 GiB plan-only | 8,047.99 s (2:14:07) | 1.22x | 1.22 days |
| W26 Route only (64 workers) | 7,720.54 s | 1.17x | 1.17 days |
| **W31 100 GB 1 GiB plan-only (W27+W25)** | **3,096.71 s (51:36.70)** | **0.47x** | **0.47 days** |
| **W31 Route only (64 workers)** | **2,747.58 s** | **0.42x** | **0.42 days** |
| W31 refine only (decode+encode) | 2,007.99 s (decode 1,054.80, encode 935.68) | 0.30x | 0.30 days |

W27 Route work reduction with W25 paged construction materially reduces the
Route plan time in this arm: Route wall 7,720.5 -> 2,747.6 s (2.81x), refine
7,155.0 -> 2,008.0 s (3.56x), decode 3.04x, encode 4.22x, total plan-only wall
8,048.0 -> 3,096.7 s (2.60x). The plan-only arm is now inside the 100
GB-equivalent one-day budget (0.47x). That does **not** make one-day Pile
feasible end-to-end: M5's measured 100 GB full run is still 3.18x budget, and
Wires/replay/assembly/output were not run here. The timings are shared-host
observations under different recorded loads (W31 also had less external
64-lane contention than W26's concurrent W25 ladder at start), so the exact
speedup factor is not a controlled measurement.
