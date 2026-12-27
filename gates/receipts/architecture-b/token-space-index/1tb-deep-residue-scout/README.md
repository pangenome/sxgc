# 1 TB deep-residue S3 design scout receipt

Read-only scout memo (`design.md`) evaluating the remaining Normal-leaf random Q-window gather
blocker at 1 TB. No edits/builds/1 TB runs or asset mutation were performed.

Recommended lane **S3-LAYERFLAT**: flat p-ordered residue stream with bounded-fanout dense child-id
renumbering (P=4096 partitions, in-partition radix by `(low parent id, bucket)`, running global
base), per-layer sorted leaf-run spools, PFP L1 retired before the flat phase, residual depth-64
comparator leaves only (~0.29% of N). Projected 1 TB: ~2.74-2.79 TB tight peak at depth 3 against
the 2.8 TB profile ledger (possible 3.0-3.2 TB review at upper group bound), ~40 TB sequential I/O,
~5.5-11 h S3 I/O lower bound, ~188 GiB resident; 100 GB depth-3 projection ~274-281 GB unless
L1 retirement + bitpacking brings it to ~255 GB (default 256 GB cap margin ~1 GB).

Decision points recorded in `identity.json` (D7-D10) plus the separate verifier D1-D6 request.
No 1 TB algorithm/default-cap change or 1 TB run is authorized by this scout.
