# W131-P4 — token-view open validation + direct mode-2 `--op query` span resolution optimization

- **Lane:** W131-P4 (isolated worktree, base main `40860372`). **No push/merge.**
  Parallel with live W130 100GB gate; `/mnt/nvme2n1/erikg/xstk2-100gb-gate*` and
  PIDs `180045/183453/183455` were not touched. **No 100GB token build,
  container, or raw tokenization.** Scratch under
  `/mnt/nvme2n1/erikg/w131-p4-scratch` only (no `/tmp` product scratch, no
  filesystem-wide `find /`). **Acceptance is not claimed here.**
- **Product changes (single path; no flags/env/second surface):**
  1. `xsa/src/token_view.rs`: direct-tokenizer `--op query` byte-span
     resolution now groups located occurrences by `doc_id`, tokenizes each
     document once per pattern, reuses a bounded deterministic LRU cache
     across patterns/repeat passes (`SPAN_CACHE_MAX_TOKENS = 32,000,000`
     tokenized tokens ≈ 640 MB ids+spans; documents larger than the budget
     are not cached), and resolves independent documents in parallel with
     rayon up to the existing `-j` value. Every occurrence still undergoes
     the exact tokenizer-id, token-count, next-symbol, doc-end and byte-span
     validations; first-error selection matches the serial occurrence order.
     `-j 1` stays serial. No schema/flag/env change.
  2. `xsa/src/symbol_expansion.rs`: `WaveletGlobal::validate_invariants` now
     counts rank-block one bits with 64-bit `count_ones` over packed bytes
     instead of a per-bit loop (same bad/checks semantics, same rank-block
     and padding checks). This is the open-validation hot spot (74.8% of base
     open; see `benchmarks/profile_a10_open_phases.json`).
  - **Identity note:** `xsa/src/token_tokenizer.rs` was deliberately **not
    changed**. `SOURCE_TEXT = include_str!("token_tokenizer.rs")` is bound as
    `direct_binding.tokenizer.source_file_sha256`, so even a behavior-neutral
    edit there breaks direct-binding identity for existing accepted A3/A10
    containers. An attempted `encode_fast` change was reverted before final
    build; final binary passes the binding hash check on the accepted W126
    containers.
- **Read-only inputs:** W126 A10 container `/mnt/nvme2n1/erikg/w126/a10/out/a10.xstk2`
  sha256 `cf0e8553…` (logical `9b8e8748…`), W126 A3 `build_k0/a3.xstk2`
  sha256 `7113c9ac…` (logical `69fb6de6…`), W126 100MB `mon100/out/i.xstk2`
  sha256 `681bcdc5…` (logical `39bf09c4…`), W126 A3 invalid fixtures, and the
  read-only A10/A3 Tier-1 manifests. No input was mutated.

## 1. Profiling (base `40860372`, accepted containers)

- **Open validation (A10 6.23 GB container):** base binary wall `46.82 s`,
  user `36.57 s`, sys `6.46 s`, max RSS `6,735,172 kB`,
  `index_open_validation_ms 46169.7` (W122 baseline `38327.0 ms`). Temporary
  phase timers (reverted): member SHA-256 `4,493.5 ms`, wavelet read/parse
  `3,557.9 ms`, wavelet `validate_invariants` `28,313.8 ms`, histogram
  `37.1 ms`, total `37,827.7 ms`. The per-bit invariant scan was the
  dominant open cost.
- **Direct mode-2 `--op query` (A10 86 exact patterns):** accepted W122
  baseline wall `1272.69 s`, `query_total_ms 1224079.36`, max RSS
  `12,490,892 kB`; W126 regression log `1244923.88 ms`; P5 profiler
  `1291.8 s` wall with `1244.9 s` (96.4%) single-core document
  re-tokenization. Accepted JSONL has 18,287 occurrence rows over 9,062
  unique docs, while the single-entry cache re-tokenized 15,148 doc events
  / 709,087,736 tokens (≤268 shared docs were reloaded across patterns).
  Grouping + bounded cache alone removes the thrash; `-j 8` parallelizes
  independent document tokenizations; largest single documents bound the
  tail wall.

## 2. Bounded benchmarks (read-only; shared host, loadavg recorded)

All final runs used binary sha256
`f495463f3ddd1251dc38295da859006509a244d6bc4401efb95b055fa4d6fff6`
(`benchmarks/query_open_benchmarks.json`, `benchmarks/baseline_metrics.json`,
`logs/`).

| Run | Baseline (accepted/base binary) | W131-P4 final | Speed-up / notes |
|---|---|---|---|
| A10 direct query, 86 patterns, `-j 8` | wall `1272.69 s`, query `1224.08 s`, docs `15,148`, tokens `709,087,736`, RSS `12,490,892 kB` (W122; load not recorded) | wall `89.53 s` (user `373.87 s`, sys `29.53 s`, `450%` CPU), query `65.40 s`, docs `9,138`, tokens `171,279,935`, RSS `14,014,616 kB` (`13.37 GiB`), load `128.11 → 117.29` | wall **14.2×**, query **18.7×**, tokens **4.14×** fewer; max RSS `13.37 GiB` (≤128 GiB W122 query cap, ≤256 GiB 100GB query cap) |
| A10 open validation (`--op count`, 86 patterns) | wall `46.82 s`, user `36.57 s`, sys `6.46 s`, open `46,169.7 ms`, RSS `6,735,172 kB` (load ~`167.6`) | wall `11.37 s`, user `6.21 s`, sys `5.15 s`, open `10,749.1 ms`, RSS `6,738,944 kB`, load `111.82 → 108.50` | wall **4.1×**, open validation **4.3×**, user CPU **5.9×** lower |
| A10 sidecar query, 86 patterns | wall `56.76 s`, query `4.20 s`, open `41,014.7 ms`, RSS `12,488,688 kB` (W122) | wall `30.63 s`, query `4.34 s`, open `10,927.9 ms`, sidecar validation `25.61 s`, RSS `7,254,220 kB`, load `117.29 → 111.82` | tier1 span path unchanged; wall improvement from faster open |
| A3 direct query, 36 patterns, `-j 8` | wall `168.14 s` (`99%` CPU, user `167.69 s`), query `167.55 s`, docs `122,617`, tokens `87,504,867`, RSS `135,196 kB`, load `123.82` | wall `14.19 s` (user `15.65 s`, `111%` CPU), query `13.63 s`, docs `2,204`, tokens `828,437`, RSS `135,168 kB`, load `108.50` | wall **11.8×**, docs **55.6×** fewer, tokens **105.6×** fewer; now dominated by 416 M rank/LF steps (P2 scope) |
| 100MB direct query, 11 patterns, `-j 8` | wall `39.64 s` (`99%` CPU, user `33.19 s`), query `38.12 s`, docs `199`, tokens `11,702,475`, RSS `566,020 kB`, load `197.73` | wall `5.71 s` (user `5.07 s`, `107%` CPU), query `4.94 s`, docs `79`, tokens `1,327,229`, RSS `648,572 kB`, load `106.66` | wall **6.9×** (load differs; CPU `6.5×` lower), docs **2.5×**, tokens **8.8×** fewer |

Shared host ran other bounded lanes (loadavg `~104–128` during final runs;
earlier baseline runs at `~124–232`); timings are honest but not a clean
isolated benchmark. No 100GB timing or claim is made.

## 3. Exactness / contracts (all required by acceptance criteria)

Evidence: `benchmarks/exact_jsonl_comparisons.json`,
`exactness_and_contracts.json`, `logs/*`, `guard_*.json`.

- **Exact JSONL / schema v1 / accounting / byte spans:** optimized A10 direct
  query normalized JSONL is byte-equal to the accepted W122 baseline
  (`e9afcb87…`, 86/86 records, occurrences/spans equal, 0 schema/accounting
  errors); A10 sidecar normalized equality (`0d3164a8…`); A3 baseline-vs-opt
  normalized equality (`1f8e21e8…`, 36 records); 100MB baseline-vs-opt
  normalized equality (`6110361f…`, 11 records); A10 `--op count` normalized
  equality. `TOKEN_VIEW_OPEN` still reports `span_source=direct_tokenizer`
  (direct) / `tier1_sidecar` (sidecar) and the accepted logical pins
  `69fb6de6…` / `39bf09c4…` / `9b8e8748…`.
- **Direct vs sidecar spans:** A3 direct and Tier-1-sidecar occurrence lists
  identical; direct `sidecar_rank_calls=0`, `sidecar_token_reads=0`; sidecar
  counters positive.
- **Order/limit/repeat/threads:** A3 `-j 1` == `-j 8` normalized; `--limit 5`
  matches baseline (`taken=5`, `rows_located=5`, `truncated=true`);
  `--repeat 2` determinism check passes and matches pass 0.
- **Range invariance:** A3 `k0`/`k262144`/`k4096` normalized query outputs
  equal.
- **Refusals:** 26/26 W126 invalid fixtures produce byte-identical
  returncode/stdout/final-stderr baseline vs optimized (including
  `xstk1_magic`, `sxi2_magic`, `wavelet_bad`, `member_sha_bad`); named
  refusals `TOKEN_INDEX_SPAN_SOURCE_REQUIRED`, `TOKEN_INDEX_IDENTITY_MISMATCH`
  (`--corpus`), `EXACT_BUDGET_EXCEEDED`, `TOKEN_INDEX_SHARDED_XSTK1_REFUSED`,
  `TOKEN_INDEX_FORMAT_REFUSED`, `TOKEN_INDEX_WAVELET_INVALID` all pass with
  empty stdout.
- **Guard:** raw guard report `by_class {i:126, ii:146, iii:370,
  unregistered:0}` (all 370 class-iii hits exact W101 baseline matches;
  unmatched/new token-module class-iii 0); `effective_forbidden=0` under the
  existing narrow W104 operator-approved baseline exception. Raw report hash
  `ae7d014e…` differs from W122 only because changed source line shifts alter
  the raw report text; no new waiver.
- **Unit tests:** `cargo test --release --locked --offline -p xsa`:
  `166 passed; 5 failed; 2 ignored`. The 5 failures are the same pre-existing
  failures recorded in W126 `cargo_test_release.log` (163 passed; same 5).
  New tests pass:
  `token_view::tests::span_doc_cache_is_bounded_lru_and_never_stores_oversized_docs`,
  `token_view::tests::map_occurrence_in_doc_maps_exact_span_and_refuses_mismatch`,
  `symbol_expansion::tests::wavelet_count_ones_range_and_invariants_detect_corruption_exactly`.
- **No mutation / scope:** only `xsa/src/token_view.rs` and
  `xsa/src/symbol_expansion.rs` changed; `docs/one-day-roadmap.md` untouched;
  accepted byte SXI2 pins `ee8d83b1…`/`5aa10bac…` were not rerun because no
  byte-path source was changed (bounded scope; no byte pipeline claim).

## 4. Residual risks / limits

- A10 full 86-pattern direct query was benchmarked (read-only) at `-j 8`;
  no 100GB run, no W130 state read/written. A10 peak RSS `13.37 GiB` is higher
  than the single-worker W126 streaming baseline (`8.53 GiB`) because up to
  `-j` document tokenizer encodings are live concurrently plus the bounded
  cache; default `-j 1` avoids that. Projected 100GB peak is expected within
  the 256 GiB query cap but is a projection, not measured.
- A3/100MB query wall is now dominated by global rank/LF locate steps
  (`416 M` rank steps on the A3 36-pattern run), not span re-tokenization;
  further query gains belong to P2 wavelet/rank work. P1 tokenizer work would
  also shrink the remaining A10 per-doc tokenization (`9,138` docs / `171 M`
  tokens).
- Open still reads the wavelet twice (hash pass then parse) and hashes members
  single-threaded; a fused hash+parse is a remaining bounded optimization not
  taken in this lane. Tier-1 sidecar validation (`Tier1::open`) is unchanged.
- `xsa/src/symbol_expansion.rs` is shared with P2's seam; this lane changed
  only `WaveletGlobal::validate_invariants` + a new range helper + one unit
  test (no S4/rank function edits), minimizing merge overlap.
- Host was shared with other bounded lanes and live W130; recorded loadavg
  varies across baseline/optimized runs (see bench JSON), so wall ratios are
  evidence of large algorithmic reduction, not clean isolated timing.

## 5. Receipt files

`README.md`, `identity.json`, `commands.json`,
`benchmarks/query_open_benchmarks.json`, `benchmarks/baseline_metrics.json`,
`benchmarks/exact_jsonl_comparisons.json`,
`benchmarks/profile_a10_open_phases.json`, `exactness_and_contracts.json`,
`guard_report_raw.json`, `guard_effective.json`,
`a10_query_direct_opt.jsonl`, `logs/` (per-command stderr + `/usr/bin/time -v`
logs, instrumented open-phase profile log).

Reproduce key checks (bounded, read-only; use nvme scratch, never `/tmp`):
```sh
cargo build --release --locked --offline --manifest-path xsa/Cargo.toml -p xsa
cargo test --release --locked --offline --manifest-path xsa/Cargo.toml -p xsa
/usr/bin/time -v xsa/target/release/xsa token-view \
  --token-index /mnt/nvme2n1/erikg/w126/a10/out/a10.xstk2 \
  --patterns /mnt/nvme2n1/erikg/w131-p4-scratch/a10_86_patterns.ids \
  --op query --exact-budget 20000 -j 8 --limit 20000
```
