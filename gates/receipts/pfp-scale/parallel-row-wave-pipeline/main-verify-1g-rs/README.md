# Merged-main verification: direct 1 GB range-summary product

This is an independent fresh-scratch run from merged `xsa` on `main`, with no
`XSA_PFP_TOOLS` override and no custom `XSA_IDENTITY`; the checkpoint journal
records the actual source and embedded bundle.

## Result

- exit: 0
- bytes: **846,903,896**
- SHA-256: `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
- identity: git `3b4dc3f67dcca9cd6f942f6651378e5bf29d058d`,
  source `c959b4409edeefad2ff38d50010d2cdcc8d4efa272f3bef1d51f022da86b16c3`,
  bundle `e981a5adf5e5eeb931d92f5b89a9b096b7277f5c7a5e7cd7c626de01a1545873`
- command: `XSA_PFP_ROW_FUNNEL=direct`, `--range-summaries`, `-j 64`,
  `--shards 64`, `-m 4G`, fresh scratch
- scratch: 18,985,305,957 apparent file bytes; no `*.transport` or `*.runs`
  residue

The checkpoint confirms `RANGE_SUMMARY_PREPASS ranges=64 carries=63`
`rows_read=0`, so the production carry path consumed the direct composer's
Wires rather than replaying rows.

Focused merged-main tests also pass: `pfp_rows.py`, `pfp_row_funnel.py`
(transport/direct/sideband/range-summary Wires), `build_pfp_range_summaries.py`
with direct, and `build_pfp_sideband.py` with direct. See `tests/`.

## Timing caveat

The run was on a contended host (load 22.62/16.40/13.14 at start, rising to
41.91/30.62/19.25), so its wall is not a quiet one-day headline:

| metric | value |
|---|---:|
| wall | 159.61 s |
| user + sys CPU | 4,765.25 s |
| whole-build avg cores | 29.85 |
| whole-build occupancy of L=64 | **46.6%** |
| max RSS | 8,946,672 KiB |

The standalone direct row-stage measurement from the worker remains 100.36 s,
4,168.60 CPU-s, 41.54 cores, **64.9% of L=64**, with 13,917,200,384 bytes
written. That is progress, **not high-parallelism success**.

Exact full-product integration is now established. The next targets are the
surviving fresh-cut prepass, order/tie sorting, tile planning, and then the
still-serial vocab/assembly stages. A 100 GB launch remains blocked on
sustained occupancy and a fresh exact rung.
