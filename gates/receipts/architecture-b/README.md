# Architecture B xsa-side token-space view — receipt and review ledger

- Date: 2026-12-16
- Workstream: SXGC xsa-side Architecture B design driver
- Gate IDs: `ARCH-B-TOKEN-VIEW-PARITY-A3`, `ARCH-B-TOKEN-VIEW-PARITY-A10`
- Core claim: one canonical xsa byte container (`SXI2 v10`) + succinct
  per-tokenizer Tier-1 sidecar + exact token-space view/API. The standalone
  Tier-2 token-BWT/χ index is **frozen as baseline/oracle only**.
- Authorization: operator direction confirmed the complete xsa-side
  Architecture B path through implementation and A3-then-A10 parity/perf gates.
  No G4/100 GB/Pile, serving/scale, generation/task, host-model gate, or
  S3-PD reuse was performed.

## W67 current-main re-verification and design confirmation (2026-12-19)

- **Artifact:** `design_confirmation_w67.md` + `design_confirmation_w67.json`
  (this directory); raw fresh evidence under `w67-confirmation/`.
- **Tested source:** SXGC main commit
  `0f7ce42a43b51778d3f0da30c30c8c9c394ca60e`, `xsa/src` unchanged from
  `47dc4785`; freshly built release binary SHA-256
  `7fd3595ba486c6566411b312e333c99607eca94a238eaccdb8a9602b8e678f76`
  (an earlier `0acad183…` binary was inspected by Emender from the main tree;
  W67 binds its own freshly built/tested binary).
- **Fresh re-validation (all PASS):** `cargo build --release`; `cargo test`
  `token_view` 6/6 and `tier1::tests` 7/7; `xsa/tests/token_view.py` (now also
  asserting the stable `next-token` output schema/order/accounting, JSONL
  batch startup-once/determinism, and named `EXACT_BUDGET_EXCEEDED` refusal);
  `xsa/tests/tier1_sidecar.py`; `gates/token_view_parity.py --stage all`
  (A3 20/20 + 5/5 refusals; A10 81/81 + 3/3 refusals; no mutation of 22
  accepted paths; results in `w67-confirmation/parity/`).
- **xsa-native token-field experiment:** `gates/w67_token_field_experiment.py`
  (predeclared token-ID-only JSONL inputs; A3 12 patterns; A10 representative
  depth 1..16 + 4 canonical vectors; exactness against frozen oracle, byte-span
  query demo incl. `SEP` at document end, `--exact-budget` named refusal,
  fail-closed invalid-pattern batch, exact archive summary fields, cost).
  Evidence: `w67-confirmation/token_field_experiment/`.
- **Versioned output schema:** `--op next-token` JSONL is frozen as
  `sxgc-arch-b-token-view-next-token-schema-v1` (existing fields suffice for
  Emender's adapter contract; no field added). Full definition in
  `design_confirmation_w67.json` (`token_view_next_token_schema`).
- **Emender handshake:** Emender `STATUS_ACCEPTANCE_V1.md` (`e18781a0…`) /
  `STATUS_ACCEPTANCE_RECEIPT.json` (`52a5fdc0…`) at Emender commit `70a3cc742`
  accept the interface conditionally on this W67 re-verification. No Emender
  tree file was edited. Host-field/adapter experiment, G4/100 GB/Pile,
  serving/scale, generation/task, production, post-cutoff, and final U3/C3
  claims remain unauthorized.

## Bound design packet and frozen assets (read-only)

Design packet `/home/erikg/emender/docs/paper/architecture_b/` (all hashes
verified before implementation): `README.md` `95c6e73d…`,
`Tier1_sidecar_contract_v1.md` `6f44f694…`,
`Token_space_adapter_features_v1.md` `d9add896…`,
`A3_A10_sidecar_shape_boundary_policy_v1.md` `50810ea1…`,
`Parity_eval_design_v1.md` `98725411…`,
`canonical_oracle_vectors_v1.json` `a6d67953…`,
`EMENDER_DELIVERABLES_RECEIPT.json` `e20aded3…`.

Frozen assets hash-verified by the gate (`verify_frozen_hashes`, no Tier-2
shard re-hash):

| Asset | SHA-256 |
|---|---|
| A3 Tier-1 manifest | `db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec` |
| A10 Tier-1 manifest | `15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534` |
| A3 Tier-2 oracle manifest | `9f36f27a27cfa08fb4b8e4df562fb7273dfa9b205a4938816dedc3cc30cb53a7` |
| A10 Tier-2 oracle manifest | `1da7abfcc10f21796b3598dd651bc32b58745523147b6c89990bbcf6ff05dac7` |
| Accepted Tier-2 query eval report | `9f0f1a0e8902b50eb1ef7c8e11ce492a938c2d5c57da8a805ab974fdef787884` |
| A10 independent C++ oracle JSONL | `df3aacd2b5b815f5bdaa6275f80dae4e4398f015c5218334cd3171d4ab1413f0` |
| Canonical oracle vectors | `a6d67953bd8da8e361e9e16c9e4c6ef5fcb80ba07c9626929818ce09db11a460` |
| Bound tokenizer vocabulary | `18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300` |
| A3 container (`a3.sxi2`) | `253a4e9f0f4287c867a97dbd43d2c0acffd95d94d1aa6bcaaa45474bea808b1b` |
| A10 container (`c10g-k6.sxi2`) | `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7` |

Tier-1 manifest validation (including container/sidecar/tokenizer file hashes)
is re-run fail-closed at every `xsa token-view` startup by `Tier1::open` /
`TokenizerVocab::load`; the gate journal records the resulting
`tier1_manifest_sha256` and `tokenizer_sha256`.

## Implementation seams (committed on the worktree)

- `xsa/src/tier1.rs` (+67/−3): read-only accessors for the token view
  (`tokenizer_path`, `tokenizer_sha256`, `vocab_size`, `doc_info`, `bit_at`,
  `rank1`, `token_id_at`, `token_ids_at_global`), stored tokenizer identity,
  and optional validation of declared `special_token_policy.boundary_id`
  (`100278`) / `guard_id` (`100279`). Binding/refusal semantics unchanged.
- `xsa/src/token_view.rs` (new): Architecture B token-space view — hash-bound
  tokenizer vocabulary loader (GPT-2 byte-level decode), token-ID pattern
  parser/validator, byte-spelling construction, canonical byte FM-index search
  (`qlite::Index`/`Ctx`), exact start/internal/end token-boundary filtering,
  document/no-cross-document checks, SEP/document-end accounting, exact
  full-histogram aggregation, JSONL output and named refusals.
- `xsa/src/main.rs` (+7): `mod token_view;`, `token-view` dispatch, usage text.
  One `xsa` binary surface; byte-space commands unchanged.
- `xsa/src/token_view.rs` unit tests: 6 tests (byte decoder, spelling decode,
  status rule, pattern parsing, invalid pattern validation, branch tie order).
- `xsa/tests/token_view.py`: A3 integration test over canonical vectors,
  accepted A3 report, framing probe, operations `next-token`/`count`/`query`/
  `branch`, and refusals (optional A10 via `XSA_TEST_A10=1`).
- `gates/token_view_parity.py`: A3-then-A10 parity/cost gate with frozen hash
  verification, no-mutation stat snapshot, refusals, and cost recording.
- `docs/architecture-b-token-view-design.md`: xsa-side design document.

## Token-space view contract implemented

`xsa token-view --container C --tokenizer-sidecar MANIFEST --patterns FILE
[--op next-token|count|query|branch] [--patterns-format lines|jsonl] [--jsonl]
[--limit N] [-k N] [--exact-budget N] [--repeat N] [-j N] [--docs-map DIR]
[--corpus FILE]` (`--tier1-manifest` is accepted as an alias of
`--tokenizer-sidecar`).

Exact filtering per content-token pattern `[t1..td]`:
1. validate content token IDs (`0..100277`; SEP/TERM/out-of-vocab refused
   `INVALID_PATTERN`);
2. map to exact byte spelling `B = spell(t1)||…||spell(td)` via the bound
   tokenizer vocabulary;
3. backward-search the canonical byte container for `B` → byte interval width
   `W` (absent byte → `OFF_CORPUS`, width 0);
4. locate every byte occurrence; accept iff start is a content token boundary
   (`lookup_byte == BOUNDARY`), `end <= content_end` of the `m15` document, all
   `d` sidecar token IDs equal the pattern, every internal cumulative token byte
   offset is a token boundary with matching rank, and the end is either a token
   boundary inside the same document or `content_end` (document end); otherwise
   reject with counted reason;
5. next symbol is the next content token ID, or `SEP=100278` exactly at
   document end; `TERM=100279` never appears;
6. `raw_support == content_support + sep_count == sum(histogram)`; status is
   `OFF_CORPUS` (0) / `FORCED` (1 distinct next symbol) / `FORK` (>=2);
7. output JSONL with deterministic histogram key order (ascending numeric
   token ID), counters, and cold/warm latency; stderr journals
   `TOKEN_VIEW_OPEN` / `TOKEN_VIEW_STATS`.

Byte-space behavior is unchanged (`xsa query`, `xsa branches`, `xsa sample-rows`
etc. untouched). No content-byte framing inference: framing/document ends come
only from `m15` + the explicit A3/A10 sidecar policy.

### Versioned `next-token` output schema

`--op next-token` JSONL is the versioned stable adapter-facing contract
`sxgc-arch-b-token-view-next-token-schema-v1`: one object per input pattern in
input order, `pattern_id` = input index, `pattern` preserved, deterministic
key order (`type`, `op`, `pattern_id`, `pattern`, `status`, `raw_support`,
`content_support`, `sep_count`, `vocab_size`, `byte_interval_width`,
`byte_spelling_len`, `rows_located`, `lf_steps`, `max_lf_steps`,
`rejected_start`, `rejected_end`, `rejected_token_mismatch`,
`rejected_cross_doc`, `rejected_out_of_range`, `sidecar_rank_calls`,
`sidecar_token_reads`, `query_us_cold`, `query_us_warm`,
`next_symbol_histogram`), full histogram with ascending numeric token-ID keys
(no truncation/shortlist in exact mode), `SEP=100278` explicit,
`TERM=100279` never present, `raw_support == content_support + sep_count ==
sum(next_symbol_histogram)`. No new field is required for Emender adapter
compatibility; additions are a version bump. Asserted in `xsa/tests/token_view.py`
and `gates/w67_token_field_experiment.py`.

## Gate results

Evidence files in this directory:
- `a3_parity_result.json` — A3 stage (20 patterns, 5 refusals)
- `a10_parity_result.json` — A10 stage (81 patterns, 3 refusals, warm measurement)
- `gate_summary.json` — stage summary + no-mutation assertion
- `a3_framing_probe_v1.json`, `a10_depth_sample_v1.json` — pre-declared samples
  with frozen-oracle expectations and selection metadata
- `a3_patterns.ids`, `a10_patterns.ids`, `refusal_inputs_a3/`,
  `refusal_inputs_a10/` — exact gate inputs (refusal manifests are temp copies
  only; accepted manifests were never modified)

### Stage 1 — A3 parity: PASS

- 20/20 patterns exact (`status`, `raw_support`, `sep_count`,
  `content_support`, full `next_symbol_histogram`, no TERM, ordering/accounting):
  19 accepted A3 report patterns + framing probe `[218]` (token spelling =
  raw `0x1E`). Statuses: 8 FORCED, 8 OFF_CORPUS, 4 FORK; depths 1..5.
- Framing probe: byte interval width 2,208 (all A3 `0x1E` bytes are framing),
  every occurrence rejected at the start boundary (`rejected_start=2208`),
  result `OFF_CORPUS`, support 0. This proves framing bytes are never counted
  as content and no content inference occurs.
- Refusals 5/5: invalid SEP token (`100278`), empty JSONL pattern, out-of-vocab
  token (`1000000`), stale container sha256 (temp manifest copy), wrong
  container pairing (A3 manifest + A10 container). All exit nonzero with the
  named reason and no `token_view` output record.
- Cost (20 patterns, `-j 1`, `--exact-budget 10000`): startup validation 143.7 ms
  (sidecar 21.3 + vocab 105.0 + index 17.4); cold latency mean 29.29 ms / median
  0.08 ms / p95 163.63 ms / max 326.55 ms; warm repeat-3 mean 27.98 ms; peak RSS
  57,460 KB; open fds 5; byte interval widths sum 4,533 / max 2,208; LF steps
  794,363; max fanout (histogram size) 210; stage wall 1.87 s.

### Stage 2 — A10 parity sample: PASS

- 81/81 patterns exact against frozen oracle outputs: accepted 42-pattern A10
  oracle set (`a10_pattern_oracle.jsonl`, cross-checked against
  `tier2_query_eval_report.json` and canonical A10 vectors) + pre-declared
  depth 1..16 sample (`a10_depth_sample_v1.json`, 39 patterns not already in the
  42). Statuses: 35 FORCED, 27 FORK, 19 OFF_CORPUS; depths 1..16 all covered;
  SEP-next and content-next strata included; multi-shard aggregate equals the
  oracle's summed result.
- Refusals 3/3: wrong framing policy (temp A10 manifest copy), missing XPM1
  `map.meta` (temp copy), invalid SEP token pattern. All refused by name.
- Cost (81 patterns, `-j 1`, `--exact-budget 20000`, `--repeat 3` parity run):
  startup sidecar validation 10,971 ms (full hash/validation of 7.78 GB
  container + 1.25 GB bitvector + 5.21 GB token stream + docs/seps/meta) +
  vocab 102.7 ms + index 37.7 ms = 11.11 s; cold latency mean 1.957 s / median
  6.94 ms / p95 7.90 s / max 32.94 s; warm (repeat passes) mean 2.133 s; byte
  interval widths sum 2,081 / max 616; LF steps 3,215,961; max fanout 49; peak
  RSS 1,002,248 KB (includes file-backed mmap pages touched by the byte query
  kernel; no corpus-proportional heap; `decoded_bytes=0`); open fds 9; stage
  wall 515.24 s (3 repeats).
- Warm/cold subset measurement (A10 canonical 14, `--repeat 3`, 35.26 s wall,
  peak RSS 512,868 KB): cold mean 444.60 ms / median 79.96 ms / p95 959.38 ms /
  max 3,548.59 ms; warm mean 624.61 ms / median 113.02 ms. Warm is not slower
  by contract; it records observed variance under the block-cache/page-cache
  working set.
- Baseline reference (not a serving claim): frozen Tier-2 query eval report
  recorded A3 mean 1.21 ms (lazy load 0.0003 s), A10 mean 2.33 ms (lazy load
  0.0005 s) without accepting the xsa startup hash validation. xsa exact
  latency is dominated by per-candidate LF-walk locate cost
  (`O(W × LF-walk)`), which is the explicit Architecture B cost trade-off.

### No mutation / no rebuild

- `snapshot_paths()` covered 22 accepted paths (Tier-1 manifests, Tier-2
  manifests, Tier-2 shard files from manifest `files`, canonical vectors, query
  eval report, A10 oracle JSONL, tokenizer, sample inputs); before/after
  `(size, mtime_ns)` equal on all; `changed_paths: []`.
- No Tier-2 manifest/index write, rebuild, or reshard; no Tier-2 shard re-hash
  in the gate; no container rebuild or member change; no per-tokenizer byte
  container or corpus copy.
- No host-model gate, no S3-PD evaluation reuse, no G4/serving/scale claim.

## Tests run

- `cargo test --release --manifest-path xsa/Cargo.toml token_view` — 6 passed.
- `cargo test --release --manifest-path xsa/Cargo.toml tier1::tests` — 7 passed.
- `python3 xsa/tests/token_view.py xsa/target/release/xsa` — PASS (A3 parity,
  ops, refusals).
- `python3 xsa/tests/tier1_sidecar.py xsa/target/release/xsa` — PASS (existing
  A3 Tier-1 join/no-flag/refusals unchanged).
- `python3 gates/token_view_parity.py xsa/target/release/xsa --out
  gates/receipts/architecture-b --stage all --warm` — PASS (A3 20/20 + 5/5
  refusals; A10 81/81 + 3/3 refusals; no mutation).

## Limitations / open risks

1. **Shallow-context exact cost.** Exact filtering is `O(W × LF-walk)`. A
   single common token can have `W` in the millions (e.g., token id 0 byte `!`
   has A10 width 2,851,843); `--exact-budget` refuses `EXACT_BUDGET_EXCEEDED`
   with numbers rather than silently sampling. The opt-in sampled-estimator arm
   is design-only in `docs/architecture-b-token-view-design.md` §4.3 and is not
   implemented or authorized for parity.
2. **Startup validation cost.** Fail-closed binding hashes ~14 GB for A10
   (`~11 s` observed). This is a deliberate contract cost, distinct from query
   latency; a persistent/batch process amortizes it.
3. **Mmap RSS.** Peak RSS on the 81-pattern A10 batch reached ~1.0 GB, from
   file-backed mmap pages touched by the byte query kernel; heap is bounded and
   `decoded_bytes=0`. No corpus-proportional heap was materialized.
4. **Tokenizer vocabulary source.** Token ID → byte spelling is loaded from the
   hash-bound `tokenizer.json` (7.1 MB), not stored in the sidecar. This keeps
   the sidecar succinct; a future sidecar schema could carry spellings if Emender
   chooses.
5. **Scope.** No host-model/adapter gate, no serving/batch protocol beyond
   one-process multi-pattern invocation, no G4/100 GB/Pile, no production claim.

## Recommended next step

1. Emender binds `design_confirmation_w67.json` (and its
   `confirmation_sha256`) and updates its architecture-b packet status to
   point at the W67 confirmation; the frozen `ARCH-B-DESIGN-V1` design packet
   files remain unchanged (the earlier design-only language is already
   reconciled by `STATUS_ACCEPTANCE_V1`).
2. Operator review of the W67 evidence. If accepted, freeze the exact path and
   cost envelope; keep Tier-2 frozen as oracle/baseline; do not add a sampled
   arm or a host-field/adapter gate without separate pre-registration and a
   fresh document-disjoint split. A later authorized step could add an exact
   summary-only mode for very wide histograms if needed, but it is not required
   for these gates (full exact histograms are bounded by vocabulary and were
   economic for every tested pattern; wide byte intervals refuse by name).

## W67 fresh evidence index (`w67-confirmation/`)

- `parity/` — fresh `token_view_parity.py --stage all` results on the W67
  binary (A3 20/20 + 5/5 refusals; A10 81/81 + 3/3 refusals; no mutation).
- `token_field_experiment/` — predeclared token-ID-only JSONL inputs, raw
  stdout/stderr of each `xsa token-view` invocation, and
  `experiment_result.json` (schema/order/accounting/determinism/oracle parity,
  byte-span + SEP demo, exact-budget refusal, cost, archive summary fields).
- `logs/` — build/test logs with binary SHA-256 and load records.
- `fresh_parity.commands.txt` — parity invocation, binary SHA-256, load.

Accepted files in this directory (`a3_parity_result.json`, `a10_parity_result.json`,
`gate_summary.json`, probes/samples/inputs) were not modified by W67; their
hashes bound by Emender's `STATUS_ACCEPTANCE_V1` are re-verified in
`design_confirmation_w67.json` (`pre_w67_bindings`). `README.md` is the only
accepted file updated by W67 (status/schema confirmation), and both the
pre-W67 and post-W67 hashes are recorded.

## Emender final acceptance (V2, closed)

Emender commit `6237c8bbb` (`STATUS_ACCEPTANCE_V2.md` `215c4911…`,
`STATUS_ACCEPTANCE_RECEIPT_V2.json` `24886d42…`) binds W67 merge `be834b5e` /
commit `eaf0232d`, tested main `0f7ce42a`, binary `7fd3595b…`, confirmation
JSON file `0528ce59…` (canonical `5309dfd2…`) and MD `1e7d2019…`, and
confirms stable schema `sxgc-arch-b-token-view-next-token-schema-v1`.
Frozen ARCH-B-DESIGN-V1 and STATUS_ACCEPTANCE_V1 files unchanged. Machine
binding: `emender_acceptance_v2.json`. Scope remains bounded: no host-field /
adapter experiment, sampled arm, G4/100GB/Pile, serving/scale, or
generation/task claim.
