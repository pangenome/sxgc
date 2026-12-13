# Final-tree 10 GB run — exact, but a contended timing window

This is the full fresh run with the assembled fixes on the final source
commit before receipt-only/docs updates.

```
git=e3f2dafb501ef0474dc07a2e138fb4003f460eae (clean)
source_sha256=d868aaad94cc3e5c8e3f1751a0904e6b99e1ced94ee999421aa9383297da38f1
bundle=5a9140e3c295d89ded06d220f5b2b0ed7a9738fa09c86355f179cfd07926166a
```

Command: K=64, `-j 64 -m 40G --shards 64 --range-summaries`.

```
5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7
7,780,454,408 bytes
WALL 3,412.25 s / MAXRSS 51,650,664 KiB
```

**The timing is not a headline.** Load average at completion was
**289.14 305.22 268.16**, with many co-tenant processes. The exact bytes and
operation counts are valid; wall and per-thread aggregate `cpu_s`/`sort_s`
are upper-bound measurements. They must not be compared directly with the
older 2,945.27 s run or with isolated component A/Bs.

| stage | this run |
|---|---:|
| parse | 46.022 s |
| vocab (auto buckets) | 111.924 s |
| pfp_rows | 2,237.663 s |
| contexts/writers schedule | 501.379 s |
| balanced fold | 61.927 s |
| assembly | 162.294 s |
| total | 3,412.25 s |

`pfp_rows` still did 75.21 B key comparisons, 19.84 B text comparisons,
`waves=41`, and 5,746,443 tiles; the row bytes are the same. The row
stage's wall is the contended upper bound, not a regression assertion.
The earlier under-load figures (rows 1,647.042 s; assembly 356.975 s) and the
stand-alone exact assembly A/B (bitmap 356.98 s; global buckets 356.46 s;
sorted shards/range merge 100.26 s) are the relevant structural evidence.

The automatic paths are proven by the journal:

```
build --pfp: VOCAB_WRITER buckets reason=nonresident_destination
PFP_VOCAB_BUCKETS k=234472723 bytes=12880853680 ...
XSA_CHI_UNION_SORTED fragments=64 ranges=64 raw=2676925006 distinct=2676925006
XSA_ASSEMBLE_M5 ... union=sorted_fragments
```

No 100 GB launch is justified from a contended timing window. The next code
work is the row-comparison reduction and the external sideband/sorted-union
form needed when their in-memory gates are exceeded at Pile scale.
