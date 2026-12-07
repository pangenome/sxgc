# External confirmation: the EOF-predecessor fix (f0835744), 5 GB differential

Braydon's Concresca team (7 Dec 2026, same box: 22 GB RAM, NVMe; prefixes of
their 30 GB case-law corpus) ran the differential control on our merged
sorter and their pre-fix tip. Their message, verbatim numbers:

## Fixed run — c2bbb884 (main: reporters' patch + f0835744)

- 2 GB: `XSA_BUILD_DONE chi=442368397`, `ENDPOINT_STREAM_PASS n=2000000001
  k=1 r=575068638 sentinel_rows=1 seam_classes=0`, 16m43s whole.
- 5 GB: `ENDPOINT_STREAM_PASS n=5000000001 k=1 r=1385463324
  sentinel_rows=1 seam_classes=0`, 1h05m25s whole, sorter peak RSS 11.99 GB.
- Pace within 3% of the pre-fix control at every band — the fix costs
  nothing on the sweep.

## Pre-fix control — their 8fa4f7e2 tip (= c2bbb884 minus one hunk in
scatter_sort.cpp; cross_lcp_merge.cpp and xsa_finish.cpp byte-identical)

Fails at EOF in the merge: `TAPE_EMIT_END_ROWS rows=1033 symbol=0
expected=1`, `CROSS_LCP_FATAL` rc 2 at 1:06:27.71. Driver stopped the
finisher (rc 75) 20 bands short of the sweep's end; finisher log held
996 impostor sentinel runs.

## The counters close exactly

- Run-length census: 972 (len 1) + 13 (len 2) + 10 (len 3) + 1 (len 4)
  = 1,032 impostor zero-rows; plus the true one = 1,033 total.
- Heads run from L-p = 65,411 down to 35 — **all inside the
  24 <= L-p < need interval predicted in sentinel-analysis.md** (the
  EOF-lookahead window, need = 65,537).
- 24 runs have head != tail (the len > 1 impostors).
- Correction (Concresca, 7 Dec, accepted): those 24 runs are exactly the
  24 runs of length 2-4 - wrong rows that landed ADJACENT in the BWT and
  coalesced in the RLE sink (the ledger's 'adjacent zeros can coalesce'
  row). The merge counts its 1,033 zero cells on input, before any RLE:
  1,032 wrong rows in 996 runs. One mechanism, no stitching fault.
- At 5 GB the near-end population is the *whole* count, and f0835744
  takes it to zero.

## Verdict

The 5 GB control isolates the single hunk (f0835744, "Preserve the BWT
predecessor in tape windows padded at EOF") as both necessary and
sufficient for the near-end population at this scale, with no pace
penalty. The remaining len>1 impostors (24 runs) sit in the same
interval — consistent with the same mechanism mis-stitching runs across
the pad boundary; also taken to zero by the fix.

## Finish cost scaling they measured (sweep only, working set in RAM)

- 200 MB: ~10 ns/row
- 2 GB: 493 ns/row (987 s)
- 5 GB: 776 ns/row (3,880 s)
- Sorter wall: 200 MB 1:52, 2 GB 16:28, 5 GB 1:04:40.

## Open (non-blocking)

`TAPE_PLAN_DISAGREE (90 vs 116 bytes/row)` — the driver refuses *after*
the product is built (safe failure; the product itself passed the
endpoint check). Present on c2bbb884 at this scale; our own small-fixture
run hit the same refusal during the sentinel lane. The reporters state
their 6 Dec patch addresses it; to be confirmed which hunk, and gated
through the same pins when it lands.
