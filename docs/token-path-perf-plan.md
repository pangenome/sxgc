# Token-path performance plan (W131 program, parallel with W130 100GB gate)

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
