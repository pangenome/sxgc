# 1 TB Pile-prefix enablement — wave-6 integration receipt

- **W6-A** — main `400d63c8` (worker `2b86daa4`, base `13d20129`): exact-order
  parallel dense-id partition blocks for S3-LAYERFLAT, in-place route-sweep heap
  sift, bounded resident charging; docs/resource-policy resident telemetry updated.
- **Validation (binary `10a31f35…`, clean `400d63c8`)**: cargo test **215 passed**,
  same 5 pre-existing failures, 2 ignored; A3 exact `69fb6de6…`; 100 MB exact
  `62,395,272 B` / `39bf09c4…`, wall **68.635 s** (down from 116.079 s),
  peak RSS 2,347,652 kB, loadavg 155.36/151.98/141.95; prefix + consult tests PASS;
  runner plan ADMITTED/self-test PASS; guard raw 370 exact baseline matches,
  0 new token/XSTK2 hits, effective_forbidden=0.
- **Accounting**: flat scratch ledger unchanged `4,292,079,883,206 B`; S3 resident
  telemetry `176,814,044,487 B` (~164.67 GiB); no fixed caps reinstated.

## Remaining work
- `route_sweep` is still serial-dominant (~45 s of 60.1 s 100 MB expansion);
  1 TB linear wall projection remains ~167 h expansion/~190 h wall. Profile and
  parallelize the per-layer p-merge/single-parent bucket loop next.
- 1GB/10GB/100GB ladder calibration remains pending; no 100GB/1TB run authorized.
- Verifier decision D1–D6 remains separate.
