# Token-path performance plan (W131 program, parallel with W130 100GB gate)

> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.


**Goal:** reduce token-build and token-query wall time substantially toward the
range-native byte path while preserving exact logical digests, query answers,
range invariance, refusals, one global TERM/SEP/no-shards SymbolTape, byte SXI2
pins, and all resource/law contracts. This program runs in parallel with the
currently running W130 100GB gate; workers must not touch the live gate process,
its state, or its gate root.

## Observed baseline (2026-12-24)

- **Byte 100GB W118:** 6,144 s (~1 h 42 min) total, avg ~94 cores, peak RSS
  ~433 GiB.
- **Token A10 10GB W122/W126:** ~5,575–6,382 s build; **tokenization alone
  ~3,575 s (~1 h) at ~2.8 MB/s, largely single-core**; 100GB extrapolates to
  ~10 h tokenization alone.
- **Token 100GB W130 attempt 2:** at ~19 h 30 min still in S4/S5 build; S1
  tokenization ~10 h; S3/S4 observed ~575–660% CPU (~6 cores); RSS
  ~130–150 GB; scratch ~185–260 GB. Attempt 1 failed only at the old 256 GB
  scratch cap; operator amended wall-time kill off and scratch ceiling 512 GB.

## Working hypotheses / priority order

1. **S1 tokenization front-end (largest single bottleneck):** `-j16` requested
   but tokenization ~1 core; parallelize doc/chunk encoding with bounded
   per-lane tokenizer state, preserve ordinal stream and exact
   `token_id_stream_sha256`/`token_counts_sha256`; target order-of-magnitude
   reduction (~10 h → ~1–2 h at 100 GB).
2. **S4 streaming LF/BWT self-check + wavelet construction:** single-cycle LF
   walk is sequential random page-cache I/O; 17-level ping-pong wavelet does
   large full-corpus passes at low occupancy. Optimize cache/prefetch/layout and
   parallelize block-level work without dropping exact verification; preserve
   accepted A3/A10 certificates.
3. **S3 streaming MSD expansion + sequential BWT/SA emit:** external
   delta-varint runs, leaf/cross-leaf comparisons and emit currently limited to
   low parallel occupancy and repeated passes. Reduce passes/allocations,
   increase bounded worker parallelism, preserve exact global order and
   range-invariance semantics.
4. **S2 generic PFP parse/lift/tails:** profile A10/100MB/1GB; widen parallel
   waves/lift and reduce serial barriers/IO while preserving exact A3/A10
   digests and fixed stage credits.
5. **Token query/open spans:** direct mode-2 `--op query` re-tokenizes docs on
   demand (~21 min per 86-pattern A10 invocation; ~hours at 100 GB); optimize
   span resolution/caching/parallelism and streaming open while preserving v1
   schema/accounting/spans/refusals.
6. **Architecture convergence (design-only first):** investigate inline
   rank-ordered PFP events/lexical execution ranges and one-runtime-path
   convergence with byte range-native pipeline; no semantic shards, no per-shard
   TERM/index, no cap relaxation.

## Parallel lanes (isolated worktrees; no push/merge)

- **P1 Tokenizer/S1 concurrency:** `xsa/src/token_tokenizer.rs` +
  `token_build.rs` S1 seam; exact stream/count hashes; benchmark A3/A10/100MB.
- **P2 S4 wavelet/LF optimization:** `symbol_expansion.rs` S4 functions/new
  module; exact A3/A10 verifier certificates; benchmark bounded A10/100MB/1GB.
- **P3 S3/S2 expansion + PFP lift:** `symbol_expansion.rs` S2/S3 functions/new
  module; exact A3/A10 logical digests; benchmark A10/100MB/1GB.
- **P4 Query/spans + streaming open:** `token_view.rs`/`xstk2.rs`/new module;
  exact query JSONL/spans/refusals; benchmark A10 read-only container.
- **P5 Profiler + stage benchmark harness (read-only/no product edit):**
  reusable bounded profile scripts and stage attribution; identify remaining
  hot paths; no 100GB builds.

All lanes:
- Use isolated worktrees; commit only; **no push/merge**.
- Do not touch `/mnt/nvme2n1/erikg/xstk2-100gb-gate*` or live PIDs
  `180045/183453/183455`; no 100GB token build/container/raw tokenization.
- Use scratch under `/mnt/nvme2n1/erikg/w131-*` (or nvme1), never `/tmp`; avoid
  filesystem-wide `find /`; use explicit PID/process handling; record loadavg.
- Preserve exact A3 `69fb6de6…`, A10 `9b8e8748…`, 100MB token `39bf09c4…`,
  byte pins `ee8d83b1…`/`5aa10bac…`, one global TERM/SEP/no-shards, exact v1
  query schema/accounting/range invariance/XSTK1+SXI2 refusals, guard
  effective0, and no cap relaxation.
- Benchmark with bounded scopes (A3/100MB/1GB/A10 single runs), not concurrent
  heavy 100GB runs; report wall/CPU/RSS/scratch and loadavg.

## Status (2026-12-24, W131-INT integration; acceptance not claimed here)

All four optimization lanes (P1 S1, P2 S4, P3 S2/S3, P4 query/open) were
cherry-picked cleanly into one integration worktree on base main `f9d1930d`
(zero textual conflicts; shared `symbol_expansion.rs`/`token_build.rs` preserve
all lane features, stats/credits and guard rules). Combined validation is clean;
receipt: `gates/receipts/performance/w131-integrated/` (checks/metrics/identity/
logs/MANIFEST).

- **A3 exact gate** (`gates/token_space_xstk2_w104.py`): mechanical PASS;
  logical `69fb6de6…` exact across k0/k262144/k4096 (range invariance, members
  identical), deterministic rebuild byte-identical, all-N direct-SA oracle,
  38/38 frozen Tier-2, 35/35 refusals, no mutation, guard effective 0. W128
  streaming verifier certificate exact on the fresh A3 container (SA/Q dumps ==
  W104 oracle).
- **100 MB token**: logical `39bf09c4…` exact, out 62,395,272 B, wall 11.256 s
  (5.49× vs W126 61.762 s): S1 3.663 s, S3 1.969 s, S4 3.889 s derived
  (wavelet 812.5 / decode 489.1 / LF 2,221.9 ms), S6 0.095 s.
- **Byte SXI2 pins**: 100 MB `ee8d83b1…` (91,598,584 B) and 1 GB `5aa10bac…`
  (846,903,896 B) exact.
- **A10 10 GB single direct-mode2 build** (`gates/w119_build_run.py`, W122
  caps): logical `9b8e8748…` exact, out 6,230,545,696 B, wall **1,184.738 s**
  (5.39× vs W126 6,382.37 s; 2.71× vs P1-only 3,212.43 s), tree RSS 15.10 GiB,
  corrected true scratch 25.47 GB (≤ 32 GB cap). Stage wall: S1 301.313 s
  (11.87×), S2 tool clock 13.707 s, S3 345.269 s (3.24×), S4 425.611 s derived
  (3.59×; `s4_wavelet_ms` 39,828.9, `s4_decode_ms` 25,666.9, `s4_lf_ms`
  343,738.2 ms), S5 15.156 s, S6 open validation 10.519 s. W128 streaming
  verifier on the produced A10 container matched accepted W122/W126/W128
  certificates field-exact (logical `9b8e8748…`, sequence `cf8535ca…`, single
  LF cycle 2,455,979,819 steps; 25.62 GB accounted ≤ 24 GiB credit).
- **A10 query/open** on the fresh container: direct 86-pattern `--op query`
  normalized exact vs accepted W122 oracle (wall 83.37 s, query 62.19 s,
  9,138 docs / 171,279,935 tokens; 15.3× wall / 19.7× query vs W122); open
  validation 10,610.3 ms (4.35× vs W122 46,169.7 ms); sidecar query 27.90 s;
  count/next-token/branch exact vs accepted W128 records; 26/26 invalid-fixture
  refusals byte-identical to baseline; named refusals pass with empty stdout;
  guard raw by_class `{i126, ii146, iii370, unregistered0}` with effective 0;
  all 20 raw/map/Tier1/Tier2/A3/A10/100 MB asset snapshots unchanged.
- **Tests**: `cargo test --release --locked --offline` 182 passed / 5 failed
  (exact same 5 pre-existing W126 failures) / 2 ignored / 0 new; 19 new lane
  tests pass; `xsa/tests/pfp_lift.py` and `pfp_parse.py` PASS from this tree.

**Remaining hotspots:** S3 partition-key scans/sort, S4 single-cycle LF walk
(single-threaded, memory-latency bound; now ~29% of A10 wall), and S1 pinned-
crate tokenization. **Non-claims:** no 100 GB build/container/raw tokenization/
Tier-2/G4/Pile/serving/scale claim; no push/merge; Tier-2 remains read-only
`oracle_only`; `docs/one-day-roadmap.md` untouched. Independent acceptance
review is still required.
