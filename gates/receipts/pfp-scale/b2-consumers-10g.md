# B2: consumers at 10 GB on the final stack (ca070091)

Three serial runs, full box, fresh scratches, -m 24G -j 32, every product
byte-identical to the pin 5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7.

| consumers | wall | step | verdict |
|---|---:|---|---|
| default writer | ~4,910 s | - | (the rname-era runs) |
| 4 | 4,395 s | 1.12x | |
| 8 | 2,669 s | 1.65x | last clean step |
| 16 | 2,723 s | 1.00x | PLATEAU - no gain |

Honest observations, all measured:
- Today's C=4 (4,395 s) is ~1.7x SLOWER than the historical C=4 (2,592 s,
  consumers-10g receipt, pre-tonight code): the vocab descent + file-backed
  substrate added per-row CPU to the emit at cache-resident scales. C=8
  claws it back to 2,669 s - essentially the old code's best wall - so the
  added cost lives on the PARALLEL side and consumers recover it.
- The plateau at C=16 is the sequential producer: the scanner that owns the
  witness state, single-threaded by proof (the committed 7-byte
  counterexample). Consumers cannot absorb it.
- Memory: NO penalty. PFP_ROWS_FLOOR preplan anonymous_bytes=21,515,916 -
  the identical 21 MB floor at C=4, C=8, and the 100 GB dress run; the C=16
  emit child at 13 GiB RSS at a 24 G dial. Consumers share file-backed page
  cache; they duplicate nothing.

LAUNCH CONCLUSION: --consumers 8. The emit wall is producer-bound beyond 8;
the remaining emit levers are algorithmic (producer per-row cost), not
parallelism.

Note: the per-run PFP_CHILD_USAGE rows-line greps came up empty in this
harness (journal file layout); walls are date-delta measured, identity is
sha-gated. Raw evidence: sandbox/b2-consumers-*/ (build.logs, scratches).
