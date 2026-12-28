# 1 TB Pile-prefix enablement — wave-8 integration receipt

W8 re-ran the operator-approved 1GB + 10GB ladder on the final W7-A binary
`8cf7fe57…` (same code as main `df8b1695`), with sparse-aware scratch monitoring.

## Exact results
- **1GB**: wall **377.276 s**, logical `bd051d5a…` exact, out `619,998,856 B`,
  xsa VmHWM 4.37 GB, allocated scratch peak **4,350,160,896 B**, token-view query rc0 3.04 s.
- **10GB**: wall **3,498.575 s (58m19s)**, logical `9b8e8748…` exact, out
  `6,230,545,696 B`, xsa VmHWM 9.99 GB, tree peak 15.25 GB (incl. helpers),
  allocated scratch peak **43,646,132,224 B** (logical st_size 71.07 GB is a
  sparse-file artifact; allocated equals `du`), token-view query rc0 25.397 s.
- Projected S3 ledger `43,005,352,451 B` matches allocated peak within 1.5%;
  10% free-space margin covers it. 10GB wall is 0.421× W7-B (2.38× faster).
- No 100GB/1TB run; no code changes; verifier D1–D6 remains outstanding.

See `gates/receipts/architecture-b/token-space-index/ladder-w8-1gb-10gb/results.json`
and W8 worker receipt.
