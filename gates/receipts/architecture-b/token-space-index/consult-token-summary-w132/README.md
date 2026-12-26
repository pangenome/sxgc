# W132 — `xsa consult` token exact summary/top-k/ladder/count/scoped ops (v6/XTQC1)

- **Pinned binary:** `/home/erikg/sxgc/xsa/target/release/xsa` SHA-256 `1c4d2772d9bc276909f2cc9608a4e3612188f0ccda1bfee17332886e2dc7dd63`
- **Main commit:** `0b81ac5bf471b609283c3d8ade1a35397877b1ab`
- **Contract:** `CONSULT.md` SHA-256 `852566065c0871eb8d1cb15f88e50d360841e3b3b72a970ddb45cbd58d546391`; compact `docs/consult-token-interface.md`.
- **Scope:** development-only token consult interface for online LM adapter experiments; no production/serving/scale/G4/Pile/Tier2-100GB claim; read-only assets; no Tier1/Tier2/raw/map/index mutation.

## Operations added (same `xsa consult` command; byte SXI2 v3/v4 untouched)
- XTQC1 `0x05 SUMMARY_PTR`, `0x06 SUMMARY_QUERY`, `0x07 EXTEND_SUMMARY`, `0x08 LADDER_SUMMARY` (one request returns exact summaries for suffix depths 1..16/configurable), `0x09 COUNT_PTR` (exact next-symbol count O(wavelet ranks)), `0x0A SUMMARY_PTR_SCOPED` (exclude-source/doc-restrict/exclude-doc-source).
- Batch v6 `--summary [--top-k K<=64]` exact fixed-size summary rows; v5 full-histogram default unchanged; no silent truncation. Explicit `--top-k` requires `--summary`; token v1 exclusions/caps same as v5.
- Exact summary core: status, raw/content/sep support, distinct, entropy Q32.32 over full histogram, top1/top2, singleton, Simpson Q32.32, exact sum_count_sq lo/hi, boundary_fraction Q32.32, optional top-k (-count,symbol asc, includes SEP, never TERM).
- Refusals: top_k>64 `CONSULT_TOKEN_SUMMARY_TOPK_REFUSED`; bad flags `CONSULT_TOKEN_SCOPE_FLAGS_REFUSED`; doc scope required/cap `CONSULT_TOKEN_DOC_SCOPE_REQUIRED`/`CONSULT_TOKEN_DOC_SCOPE_REFUSED`; ladder depths `CONSULT_TOKEN_LADDER_DEPTHS_REFUSED`; count TERM/out-of-vocab `CONSULT_TOKEN_COUNT_SYMBOL_REFUSED`; `--top-k` without `--summary` `CONSULT_TOKEN_SUMMARY_FLAG_REQUIRED`.

## Parity
- Canonical 122 patterns A10: v5 vs v6 topk8 parity bad=0; v5 wall 20.7656s out 1808928B; v6 wall 20.2203s out 21992B.
- Canonical 122 patterns A3: v5 vs v6 topk8 parity bad=0; v5 wall 0.0411s out 26652B; v6 wall 0.0387s out 19544B.
- Online 100GB: 128 full vs summary + 8 ladder (128 entries) + 120 COUNT; parity bad=0.
- Online 100MB: 128 full vs summary + 8 ladder (128 entries) + 120 COUNT; parity bad=0.
- Online 10GB: 128 full vs summary + 8 ladder (128 entries) + 120 COUNT; parity bad=0.
- Online 1GB: 128 full vs summary + 8 ladder (128 entries) + 120 COUNT; parity bad=0.
- Batch real windows 100GB: 120 windows v5 vs v6 parity bad=0.
- Batch real windows 100MB: 120 windows v5 vs v6 parity bad=0.
- Batch real windows 10GB: 120 windows v5 vs v6 parity bad=0.
- Batch real windows 1GB: 120 windows v5 vs v6 parity bad=0.

## Measured cost (read-only, host load recorded in bench_report.json)
| scale | open s | online full 128q wall s | online summary 128q wall s | ladder 8 req wall s | count 120 wall s | full reply B | summary reply B | batch v5 wall s / out B | batch v6 wall s / out B | peak RSS online KB |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|---:|
| 100MB | 0.2191 | 0.0604 | 0.0491 | 0.0462 | 0.0035 | 876812 | 19780 | 0.3366 / 874780 | 0.3189 / 20116 | 75776 |
| 1GB | 1.838 | 0.1314 | 0.1188 | 0.1018 | 0.0035 | 1703924 | 20200 | 2.0705 / 1701892 | 2.0371 / 20536 | 675840 |
| 10GB | 20.2143 | 0.2271 | 0.1833 | 0.1824 | 0.0034 | 2782796 | 20440 | 21.0722 / 2780764 | 17.5443 / 20776 | 6736892 |
| 100GB | 175.6326 | 0.3962 | 0.3558 | 0.3239 | 0.0043 | 4405496 | 20908 | 149.6394 / 4403464 | 200.6142 / 21244 | 66833328 |

## Bottleneck finding
- Shallow wide histograms dominate query cost: depth-1 mean branches `8,846 / 16,693 / 25,240 / 36,068` and full reply mean `106,234 / 200,388 / 302,950 / 432,890 B` across 100MB/1GB/10GB/100GB; depths >=3 are near-empty on these real suffix contexts.
- Persistent online session: **index open/validation dominates total session wall** at 10GB/100GB (opens `0.2191s / 1.838s / 20.2143s / 175.6326s` here vs 100GB all 128 full queries 0.3962s, summaries 0.3558s, ladders 8 req 0.3239s, 120 COUNT calls 0.0043s). Summary/ladder mainly removes 12B/branch serialization and Python branch parsing (reply bytes drop ~200x; batch output bytes drop ~40-200x), while exact summary still traverses every present branch server-side (entropy/Simpson/distinct need all counts).
- Appending a new token via `EXTEND_SUMMARY`/`EXTEND` is O(1) FM ranks and cheap; `COUNT_PTR` is ~O(wavelet levels) and exact for observed-token surprise; `SUMMARY_PTR_SCOPED` supports online exclude-source/doc-restrict/exclude-doc-source with exact enumeration caps.

## Honest limits / non-claims
- `--summary` selects v6 and is explicit; v5 full default unchanged; token batch v1 remains JSONL-only, no `--resume`, sequential per window (`-j` recorded), no byte-span mapping/read/excerpt API (Emender handles token-map excerpts).
- Online scoped summary requires explicit doc_id/own_symbol; doc-scope caps default 1024/8192; above cap refused by name. Online session query timings include high shared-host load (see loadavg in bench_report.json); one run per scale, not a serving claim.
- No Tier1/Tier2/raw/map/index asset mutation; no production/serving/scale/G4/Pile/Tier2-100GB claim.
