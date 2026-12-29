# W10 read-only scouts: unification architecture + W9 efficiency audit

Both memos are committed verbatim here. Key conclusions:

- **Unification:** the generic SymbolTape/PFP/S3-LAYERFLAT core should be the single
  engine; SXI2 and XSTK2 should be thin artifact/query adapters. Current byte
  range-native code is hardwired to 256-symbol SXI2 artifacts (9-byte prefixes, χ,
  m20, m1/m11/m12/m13) and canonical byte order uses a virtual END with no inserted
  SEP, unlike the current SymbolTape SEP/TERM policy. Full byte convergence needs
  a `BoundaryPolicy::ByteVirtualEnd`, generic ordered-record/LCP emitter, and an
  SXI2 adapter; Phase A shared PFP/boundary/sink work first, Phase B byte switch
  gated by exact pins. Honest effort ~2+ quarters, operator decision required.
- **Efficiency:** W9's 12h41m vs W131 4h22m is almost entirely S3-LAYERFLAT
  (39,912s vs 5,233s); W118 byte uses ~94 cores while W9 avg 9.6/16. Highest
  leverage immediate wins: batch chunk writes/hole-punching, replace per-task
  comparison sorts with linear grouping, raise worker dial within resident credit,
  and slim redundant per-record prev_sym (scratch 429→~356GB at 100GB, critical
  for 1TB headroom). Then parallel single-parent/root and spool merge; finally
  fused passes/execution-only chunk ranges to approach W118-class wall.
