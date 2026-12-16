# Coarse Route + dynamic job edges: 1 GB exact proof

Same private lab mechanism as `../coarse-route/`, now at the canonical 1 GB
rung (`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`,
846,903,896 bytes).  Run with `BOUNDARY_FAST_EDGES=1 BOUNDARY_LOCAL_WIRES=1`,
K=64 ranges, L=16 lanes, target=10,000,000 rows, Route workers=8, grant/cap
1 GiB, and the private lab finisher.  The run completed rc=0, exact
`canonical_cmp=1`, and an external `cmp_rc=0` is in `cmp-proof.txt`.

| metric | value |
|---|---:|
| wall | 281.184 s (GNU elapsed 4:42.00) |
| Route | 41.110 s (view 7.697, census 2.362, encode 30.470) |
| boundary planning | 4.805 s (descriptor seam spans, 0 row scans) |
| Wires scan | 84.986 s (16 lanes) |
| replay | 119.861 s (16 lanes) |
| concat | 8.625 s |
| fold / full write | 6.794 / 13.445 s |
| max RSS | 20,938,648 KiB |
| runs / rows | 368,036,627 / 1,000,000,666 |
| jobs / ranges | 142 / 64 |
| Route bands / depth | 142 / 12 |
| fresh / open boundaries | 55 / 8 (all production carry fields matched) |

`BOUNDARY_FULL_MEMBER_CMP` matched m5, m20 and m15 byte-for-byte as well.
Context still uses the lab's direct lookup in this proof; the follow-up
production helper test uses the exact LCP sideband path.
