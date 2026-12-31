# XSTK3 S3 efficiency + unification W14–W17 receipt

Base `78345c57`; integrated on main through `c857964d`.

## Performance work

- **W14-A (`13d88343`):** parallel descriptor scan, one route file per S3
  phase block, bounded fanout (`S3_FLAT_MAX_BLOCKS=32`), weighted single-parent
  child shards, chunk read trimming, `S1_MAX_LANES=32`, `S4_MAX_WORKERS=64`.
  10 GB wall 2,946.4 → **2,044.6 s** (−30.6%), S3 2,346.1 → 1,534.6 s;
  exact pins.
- **W15-C (`8667d261`):** one-stage **17-bit Normal radix** (128 → 64 Normal
  layers), continuous 17-bit leaf spool symbols, exact removal of the `n/8`
  permutation bitmap via structural/count/order proofs. 10 GB wall
  **1,473.8 s**, expansion 943.3 s, merge 30.2 s; 1 GB 110.4 s.
  Ledger stays flat at 1 TB: **3,801,851,229,434 B**, required free 4.866 TB.
- **W15-A/B:** safe IO/leaf wins (64 KiB shard buffer, 256 KiB chunk payload,
  punch batching, OccCursor/succ-key/rayon/leaf-max fixes) and D3 fused phase
  A/B (block-local dense gids + descriptor stitch). W14-B commit `92fb4ac0` was
  inspected; its four candidates were redundant or neutral/worse and not merged.
- **W16-A (`e09eb3d8`):** combined W15-C + safe wins + D3 fused A/B.
  10 GB wall **1,283.4 s** (expansion 782.0 s, CPU 12,481 s vs 14,663 s),
  1 GB **96.4 s**, 100 MB **15.36 s**.
- **W17 (`c857964d`):** merged W16-B unification onto W16-A. Final measured
  10 GB: **1,274.4 s** (user 11,132.9 s, sys 1,102.3 s, max RSS ~13.0 GB),
  100 MB 19.44 s, 1 GB 121.0 s; all exact pins preserved; **264 passed / same
  5 pre-existing failures / 2 ignored**.

## Unification work

- **W14-C (`f99bf105`):** byte virtual-END front-end adapter lab, full generic
  index proof, no-copy raw-Q prototype, memo `docs/byte-front-end-adapter-w14c.md`.
- **W15-D (`67194728`):** GOR v1 ordered-record sink (`OrderedRecordSink` /
  `RecordProjection`), optional `pos`/`lcp`/`prefix` spool columns, exact
  structural/boundary LCP, failure-injection/oracle tests; minimal XSTK3
  projection byte-identical.
- **W15-E (`3ec4c25e`):** no-copy byte `QSource::Raw`, disk-backed
  `ByteVirtualEnd` SymbolTape/DocumentTable, `pfp_parse ids-raw` parity, full
  byte S3-LAYERFLAT all-N order/LCP/BWT oracle on 1,000,003-byte fixture.
- **W16-B/W17:** integrated GOR + raw-Q onto W16-A one-stage/17-bit-spool/
  fused/safe-IO base; no byte product switch. W14-D design memo records the
  remaining blocker: byte-on-generic ordered spool is projected ~0.8–1.3 TB at
  100 GB and ~10–17 TB at the Pile versus the ~3.5 TB Pile disk target; a
  compact projection is required before a byte product switch.

## Exact pins / ledgers

- A3 `48ae06cb…`; 100 MB `62,090,824 / 06529f02…`; 1 GB `616,934,176 /
  19674e31…`; 10 GB `6,200,800,816 / 2238fa53…`; byte 100 MB `91,598,584 /
  ee8d83b1…`.
- Guard baseline exact (`i=134, ii=148, iii=370, unregistered=0`).
- 1 TB S3 resident telemetry 160,204,024,215 B (~149.2 GiB); 100 GB resident
  ~41.71 GiB; no 100 GB/1 TB/Pile run.
