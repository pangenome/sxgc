# Spare-code tail filter: 10 GB rejection for the current geometry

Date: 2026-12-13 UTC. The exact two-byte tail filter was prototyped in
`d3b39b7e` and merged briefly as `9bb3f3a9`; it is rejected and reverted
from the production line. The candidate branch and its 1 GB receipt remain
available if the geometry changes.

At 1 GB the filter reduced full text comparisons by 17.87% while keeping the
canonical container and row bytes exact. The 10 GB full build was exact too
(`5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`), but
the counters show why the extra state does not pay at the target geometry
(`candidate-row-time.log`):

```
tail_valid_cmp=12,295,621,846 tail_diff=3,976,521,032
tail_equal=8,319,100,814 tail_short=7,548,479,889 tail_bits=16
text_cmp=15,867,580,703
```

Only 3.98 B comparisons could be answered by the tail. The other 15.87 B
valid/short comparisons still paid for the packed-tail branch/test before
falling back to the full suffix comparator. The 1 GB A/B had already showed
row wall neutral (143.320 s -> 142.382 s) with gather CPU rising; at 10 GB
the complete-build wall was 2,941.59 s versus 2,945.27 s for the prior
non-tail full build on the same 40 GB geometry. These are loaded-host
numbers, not a controlled microbenchmark, but they do not justify adding
the high-bit state and branch work to the product.

The exact-semantics property was never in doubt; the filter is removed
because its work is not repaid at the scale where the text comparisons live.
It may be reconsidered if a future representation provides cheap, wider,
ordered key bytes rather than a validity bit plus a short tail.
