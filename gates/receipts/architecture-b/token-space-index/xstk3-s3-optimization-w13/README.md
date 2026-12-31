# XSTK3 S3-LAYERFLAT optimization wave W13

Base `f7175baf`; merged on `main` through `779642c1`.

## Landed

- **W13-A `f934b5b0`:** dropped Normal `prev_sym` carry from route records
  (~10 B -> ~7 B) and resolved Normal leaf symbols with a leaf-local Q cursor.
  Scratch dropped, but the scattered leaf Q pass later proved to regress sys
  time at scale and was replaced by W13-D.
- **W13-B `dd57d48c`:** parallel p-block root/single-parent distribution with
  exact per-block bucket counts, prefix aggregation, delta continuity, dense
  child bases and worker/range invariance. 100 MB paired 36.28 -> 35.31 s;
  1 GB expansion 210.56 -> 208.18 s (host load noisy).
- **W13-C `e5d9d711`:** rank-block parallel final spool merge with one
  descriptor scan per spool, exact global BWT/sample offsets, per-block count
  reduction, sequential chunked exact BWT SHA, rank-hole/overlap refusals.
  Merge function 3.0x faster at 100 MB (1.58 -> 0.53 s), 4.0x at 1 GB
  (14.21 -> 3.51 s); exact pins.
- **W13-D `779642c1`:** replaced scattered leaf Q reads with compact bit-packed
  route records (leading delta varint + packed bucket/gid/prev_sym; 17-bit
  token prev_sym, 8 B/active record ledger) captured from the route sweep's
  existing sequential Q cursor; single-parent bucket streams carry prev_sym
  only for leaf-bound buckets; immediate exact leaf emission restored.

## Final validation (binary `cbb0180d…`)

- `cargo test --release --locked --bin xsa`: **243 passed / same 5 pre-existing
  failures / 2 ignored**.
- A3 product gate PASS (`48ae06cb…`); byte 100 MB SXI2 pin exact
  `ee8d83b1…` / 91,598,584 B; guard baseline exact (`i=134, ii=148, iii=370,
  unregistered=0`), no new class-iii.
- 100 MB: out 62,090,824 B, logical `06529f02…`; wall 33.68 s, sys 90.91 s.
- 1 GB: out 616,934,176 B, logical `19674e31…`; wall 223.67 s, user 1,531.83 s,
  sys 294.49 s, scratch peak 3.89 GB.
- 10 GB: out 6,200,800,816 B, logical `2238fa53…`; wall **2,946.38 s** (pre-W13
  3,310.18 s, **-11.0%**), user 20,336 s, sys **2,728.9 s** (combined W13A/B/C
  regression was 10,985 s), total CPU 23,065 s, avg 7.83 cores, scratch
  allocated peak **36.79 GB** (pre-W13 39.97 GB, -8.0%), query smoke rc0.
- 1 TB ledger projections: S3 `3,801,851,229,466 B`, required free
  `4,866,049,941,834 B`; 100 GB S3 `380,935,624,055 B`; runner self-test ok.
- Tests/docs updated; no 100 GB/1 TB/Pile run after W13.
