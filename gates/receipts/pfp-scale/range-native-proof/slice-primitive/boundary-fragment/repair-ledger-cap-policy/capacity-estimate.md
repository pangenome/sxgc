# W36 updated Pile repair-history / carry capacity estimate

This updates the W19/W23/W26/W31 capacity estimates only where the compact
chi-only repair-history cap was a blocker.  All numbers are either measured in
this lane / named prior receipts or explicitly labelled projected; no 100 GB
or Pile run was performed.

## 1. Policy change

- **Measured/declared guard:** legacy `ROWGRP01 v2` and `ROWLEDG1 v1`
  cumulative cap stays **1,048,576**; local slice guard stays **1,048,576**.
- **New:** `ROWLEDG1 v2` compact chi-only policy allows a u64 cumulative cursor
  up to the declared maximum **4,294,967,296** (`1<<32`), while the carry body
  remains `16,576 + 32 * local` bytes, bounded by the local slice guard.
- **Headroom:** `4,294,967,296 / 9,564,613 = 449.05x` the W19 K=65k projection;
  `4,294,967,296 - 9,564,613 = 4,285,402,683` repairs of sparse-cursor headroom.
  The practical binding limit below the declared maximum is in-memory ledger
  storage: 32 B/repair, i.e. 306.3 MB at the 9,564,613 K=65k projection.

## 2. Measured repair/carry facts driving the update

| Scale | repairs | max local | max prefix | compact carry total (3 variants) | default carry total | ledger bytes | naive prefix bytes |
|---|---:|---:|---:|---:|---:|---:|---:|
| 100 MB g16 | 2,378 | 164 | 2,378 | 1,013,600 B | 2,476,192 B | 76,480 B | 611,264 B |
| 100 MB g64 | 9,065 | 176 | 9,065 | 4,041,696 B | - | 291,616 B | 9,453,536 B |
| 1 GB g142 | 20,895 | 171 | 20,895 | 9,059,872 B | 144,014,896 B | 672,048 B | 46,099,296 B |
| synthetic K65k | 9,564,613 | 148 | 9,564,613 | 4,150,522,848 B projected | 29,845,279,301,376 B projected | 307,627,616 B measured | 9,938,831,590,112 B measured |

The synthetic K65k entry was exercised directly in `repair_ledger_test`:
65,000 ranges totalling 9,564,613 repairs, 1.05 s wall / 0.47 s user / 0.57 s sys
for the whole test binary (which also runs the legacy 1,048,576-cap and 1,048,577
crossing cases), max RSS 658,300 KiB.  The 1,048,577 crossing is accepted under
`ROWLEDG1 v2`; the legacy policy still refuses it by name.

## 3. Updated 100 GB and 1.31 TB Pile repair/carry terms

| Quantity | Old reading (W19/W26/W31) | W36 update | Label |
|---|---:|---:|---|
| 100 GB M5 max prefix repairs | 88,612 | 88,612 (unchanged) | measured prior |
| 100 GB compact carries | remain `ROWLEDG1 v1` (<=1,048,576) | byte-identical to W19 | measured 100 MB/1 GB parity; projection at 100 GB |
| 100 GB carry bytes (compact, 512 ranges) | 0.033-0.367 GB | unchanged | projected |
| 1.31 TB Pile linear repairs from M5 density | ~1,158,965 | 1,158,965 <= 4,294,967,296 | projected (88,612 x 13.0791) |
| K=65k projection | 9,564,613 > 1,048,576 (refused) | 9,564,613 <= 4,294,967,296 (accepted) | projected W19 density |
| K=65k compact carry bytes (3 variants) | ~4.15 GB | 4,150,522,848 B | projected |
| K=65k in-memory ledger | ~307.6 MB | 307,627,616 B | measured synthetic |
| Pile carries + logs term | 0.0004-0.0048 TB | unchanged | projected W26/W31 |
| Repair-cap blocker | blocked at >1,048,576 | **removed for private compact chi-only v2** | policy result |

Pile capacity is therefore no longer blocked by the repair-history cumulative
cap in the private compact chi-only path: the linear Pile projection
(~1.16M repairs) and the K=65k 9.56M projection both fit the declared v2
maximum and the compact carry/ledger storage (4.15 GB carry projection /
0.31 GB ledger at K=65k), with the legacy local-slice guard and explicit
maximum/overflow refusals retained.  The Pile end-to-end blockers remain the
fixed 6.225 TB inputs+View+postings floor, the 8.51-8.81 TB total projection
(W31), and the full-pipeline wall (M5 100 GB 3.18x the one-day budget); no
default activation, no 100 GB or Pile run, and no change to `ROWGRP01 v2`.
