# yeast235: 235 genomes, 89 MB AGC -> 208 MB index in 24 minutes

BACKFILLED from the session's measured logs (proc_766c and the AGC-adapter lane's
output) because this arm predated the receipt habit. Every number below is verbatim
from those logs; nothing is estimated.

## Input and conversion
`/home/erikg/yeast/yeast235.agc` (89,287,519 B, 235 genomes) -> 3,336,976,858 B of
sequence in 9,901 contigs. Adapter `agc2flat` -> flat text; split into the corpus
contract (`corpus.bin` + a hand-written XSEP v1 `seps.bin`).

## Parse census (one pass)
```
PFP_PARSE bytes=3336976858 count_passes=1 trigger_scans=1
  occurrences=106,189,567   words=5,597,648   owned_offsets=263,782,611
```
Radix: `w=4 buckets=107 ranges=52 max_bucket=7,750,365` - the shallowest census we
have measured; the dictionary collapses to 0.17% of the byte count.

## Build (via --pfp on the converted corpus; -j 16 -m 120G --shards 1)
```
wall 1,434.89 s   user 2,265.99 s   maxrss 17,140,580 KiB (16.3 GiB)
product 208,413,712 B (6.2% of the corpus; 16x smaller)
sha256 921f20cfccc097f3f5c94d14687ff716e4b2c22799ddf7925843554f1f315304
```

## The --agc adapter (merged 4a7433bc)
Reproduced corpus, XSEP, parse tape, phrase references, histogram and inverse
BYTE-IDENTICAL in 39.727 s. VERIFIED END TO END (a later run, 8 cores, -m 120G):
`xsa build --agc yeast235.agc` completed in 1,231.59 s with peak RSS 17,028,120 KiB
and produced the SAME container, sha 921f20cfccc097f3... (MATCH=YES against this
receipt's product). The 1,434.89 s wall above is the earlier 16-core build-path
timing; both routes now stand verified.

## What repetitive genomic data actually changes - the corrected story
- occurrences per byte are the SAME as the Pile (~0.032), but owned offsets per byte
  collapse 11x: 0.079 here vs 0.85 on Pile-100GB - yeast phrases are short and few,
  Pile phrases own long spans (26.7 owned offsets per occurrence vs 2.5).
- That density collapse - not constant per-byte work - is why the wall is
  430 s/GB against the Pile's 635 s/GB. Per-offset cost is NOT constant across
  corpora; tie-heavy repetitive data costs more per offset, and the count collapses
  far enough to win anyway.
- An earlier claim that "repetition shrinks the dictionary and the product, not the
  offset count" was WRONG for this corpus and is corrected here.
