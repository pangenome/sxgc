# Architecture B — SXGC design confirmation (W67)

**Packet/confirmation:** `SXGC-ARCH-B-CONFIRM-W67-V1`  
**Machine-readable receipt:** `design_confirmation_w67.json` in this directory
- JSON file SHA-256: `0528ce593beef1b751f54f50cc200845611afe7aea41f35345f77ed78afeb96f`
- `confirmation_sha256` (canonical JSON without that field, sorted keys, no
  spaces): `5309dfd207a3303ecdb701f5a94bf50e4256d3c913c6472ef6bdfc50ddddc7fd`

**Tested source:** SXGC main `0f7ce42a43b51778d3f0da30c30c8c9c394ca60e`
(`xsa/src` unchanged from implementation commit `47dc4785`, merge `15eb645e`).
**Freshly built/tested binary:** `xsa/target/release/xsa`, SHA-256
`7fd3595ba486c6566411b312e333c99607eca94a238eaccdb8a9602b8e678f76`
(W67 binds its own binary; Emender's `STATUS_ACCEPTANCE_V1` inspected the
main-tree binary `0acad183…`).

**Scope of this confirmation:** the implemented xsa token-space view over one
canonical xsa byte container + read-only hash-bound Tier-1 tokenizer sidecar,
its A3/A10 exact parity against the frozen Tier-2 oracle, its versioned
`next-token` output contract, and an xsa-native token-field experiment
pipeline. It confirms the design/implementation/evidence boundary requested in
`Parity_eval_design_v1.md` §"Prototype seam and authorization boundary". It
grants **no** expanded authorization: no host-model/adapter experiment, no G4
100 GB/Pile, serving/scale, generation/task, production, post-cutoff, or final
U3/C3 claim; no Tier-2/Tier-1/container/manifest/shard mutation; no Emender or
Architecture-B tree edits on the Emender side; no new flags or hidden gates.

---

## 1. Fresh current-main validation (all PASS)

| Step | Command | Result |
|---|---|---|
| Build | `cargo build --release --offline --locked --manifest-path xsa/Cargo.toml -j 8` | PASS, 4m48s, 0 errors (62 pre-existing warnings) |
| Rust unit tests | `cargo test --release --offline --locked --manifest-path xsa/Cargo.toml token_view` | 6 passed, 0 failed |
| Rust unit tests | `cargo test --release --offline --locked --manifest-path xsa/Cargo.toml tier1::tests` | 7 passed, 0 failed |
| Token-view integration | `python3 xsa/tests/token_view.py xsa/target/release/xsa` | PASS (A3 parity, ops, refusals, new schema/batch/budget assertions) |
| Tier-1 sidecar | `python3 xsa/tests/tier1_sidecar.py xsa/target/release/xsa` | PASS (A3 join parity, no-flag identity, A3/A10 fail-closed refusals) |
| Parity gate | `python3 gates/token_view_parity.py xsa/target/release/xsa --out gates/receipts/architecture-b/w67-confirmation/parity --stage all` | PASS |
| Token-field experiment | `python3 gates/w67_token_field_experiment.py xsa/target/release/xsa` | PASS |

Fresh parity (`w67-confirmation/parity/`, result schema
`sxgc-arch-b-token-view-parity-v1` accepted by Emender):

- **A3:** 20/20 patterns exact (`status`, `raw_support`, `content_support`,
  `sep_count`, full `next_symbol_histogram`, no `TERM`, ascending key order,
  accounting) + 5/5 named refusals (invalid SEP token, empty JSONL pattern,
  out-of-vocab token, stale container sha256, wrong container pairing).
  Cost: wall 0.72 s, startup validation 138 ms, cold latency mean 28.4 ms /
  median 0.08 ms / p95 154 ms / max 318 ms, width sum 4,533 (max 2,208, the
  framing probe), LF steps 794,363, histogram size max 210, peak RSS 57.8 MB,
  5 open fds.
- **A10:** 81/81 patterns exact + 3/3 named refusals (wrong framing policy,
  missing `map.meta`, invalid SEP token). Cost: wall 65.8 s, startup validation
  12.9 s, cold latency mean 652 ms / median 2.2 ms / p95 4.33 s / max 10.53 s,
  width sum 2,081 (max 616), LF steps 3,215,961, histogram size max 49, peak
  RSS 471 MB, 5 open fds.
- **No mutation:** 22 accepted paths stat-snapshotted before/after,
  `changed_paths: []`; Tier-2 shards were never re-hashed or written; Tier-1
  manifests/containers are re-validated fail-closed at every startup.
- **Load:** W66 100 GB gate was running concurrently (load average ~9.8 before
  / 9.9 after the parity run; ~8.1 -> ~7.6 around the experiment); no heavy
  10 GB/100 GB run was launched by W67.

Fresh test additions (test-only, no `xsa/src` change): `xsa/tests/token_view.py`
now asserts the stable `next-token` JSONL schema/field order, ascending
histogram keys, accounting, `TERM` absence, deterministic one-object-per-input
output, `--patterns-format jsonl` batch behavior (startup validation once per
batch; fail-closed invalid line), `--exact-budget` named refusal, and
occurrence byte-span/next-symbol fields.

## 2. Requirement → implementation matrix

Full machine-readable matrix with per-row evidence is in
`design_confirmation_w67.json` (`requirement_matrix`, 21 rows). Summary:

| ID | Requirement (Emender source) | Implementation / evidence | Status |
|---|---|---|---|
| T1 | `next_token_stats` status `OFF_CORPUS`/`FORCED`/`FORK` over aggregate corpus | `token_view.rs::status_for` on aggregate container; matches frozen oracle on all parity/experiment patterns | satisfied |
| T2 | exact `raw_support` + full `next_symbol_histogram` incl. `SEP` | exact boundary-filtered enumeration; `BTreeMap` histogram ascending IDs; no truncation in `next-token` | satisfied |
| T3 | explicit `content_support`/`sep_count`; `raw == content + sep`; `present=0` when `content_support==0` | accounting computed and fail-closed asserted; experiment asserts `present=0`/zero summary for SEP-only | satisfied |
| T4 | `SEP` explicit boundary branch, never redistributed; `TERM` never present | next-token read/loop guards; all 101 parity + 32 experiment records TERM-free; SEP doc-end demo | satisfied |
| T5 | document/boundary metadata, no-cross-document enforcement | m15/sidecar doc checks, start/internal/end boundary+rank+ID checks; `--op query` emits byte span + doc/token metadata; `rejected_cross_doc` counter | satisfied |
| T6 | refuse invalid pattern / sidecar mismatch / out-of-range / cross-doc / unsupported policy | `INVALID_PATTERN`, startup sha/policy/missing-meta/tokenizer refusals; cross-doc candidates counted/rejected; `Tier1Status::CrossDoc` in sidecar contract | satisfied |
| T7 | no shortlist / exact summary or authorized-sampled refusal | full exact histogram (bounded by vocabulary ≤ 100,279 keys); `--exact-budget` refuses `EXACT_BUDGET_EXCEEDED`; no sampled arm | satisfied |
| T8 | inputs for 21 depth + 6 host features | histogram/support/boundary inputs supplied; exact summary fields produced in experiment; host columns consumer-side/not computed | satisfied |
| T9 | target isolation | token-ID-only inputs; no target/host dependency in `token-view` | satisfied |
| T10 | sampling rules; exact default, no silent approximation | exact path only; `--repeat N` asserts identical answers; sampled estimator design-only | satisfied |
| T11 | minimal ops 1–3 (context→span, boundary count/interval, exact histogram d=1..16 incl. SEP) | tokenizer spelling → FM search → exact filter → ops `next-token`/`count`/`query`/`branch`; A10 depth 1..16 parity | satisfied |
| T12 | minimal ops 4–6 (no-cross-doc, optional doc-set restriction, deterministic ordering/refusals) | doc checks + deterministic ordering; optional doc-set restriction not needed/not implemented (optional by contract) | satisfied |
| C1 | Tier-1 stored representation + fail-closed validation, no legacy fallback | `tier1.rs::Tier1::open` full binding validation at every startup; no fallback path | satisfied |
| C2 | required reader operations + 7-status boundary set | `lookup_byte`, `lookup_boundary`, `sample_row_join`, `doc_info`, `bit_at`, `rank1`, `token_id_at`, `token_ids_at_global`; all 7 statuses; `tier1_sidecar.py` PASS | satisfied |
| C3 | explicit A3/A10 policies, never inferred/substituted; raw vs boundary distinct | policy validation/refusals; A3 framing probe `[218]` width 2,208 all rejected at boundary → `OFF_CORPUS`; no `0x1E` scanning | satisfied |
| E1 | Stage 1 A3 parity + probes + refusals | fresh 20/20 + 5/5 | satisfied |
| E2 | Stage 2 A10 parity sample + refusals + no mutation | fresh 81/81 + 3/3, no-mutation 22 paths | satisfied |
| E3 | cost measurements; no host gate | costs recorded per stage/depth; no host gate | satisfied |
| E4 | prototype seam / authorization boundary | this confirmation artifact; additive rollback unchanged | satisfied |
| S1 | Architecture B packet status reconciled | Emender `STATUS_ACCEPTANCE_V1` (`e18781a0…`) supersedes design-only wording; frozen packet unchanged; no Emender edits | stale status reconciled |
| S2 | versioned stable `next-token` schema + JSONL batch | schema `sxgc-arch-b-token-view-next-token-schema-v1`; existing fields suffice (no field added); batch test/experiment pass | satisfied |

**Code gaps: none found or fixed.** The default token-view path already
satisfies the Emender token-view/API/output-field contract; no `xsa/src` change
was required. Changes are additive test assertions plus W67 evidence and
confirmation artifacts.

## 3. Versioned `next-token` output schema

`sxgc-arch-b-token-view-next-token-schema-v1` (stable): one JSON object per
input pattern in input order, `pattern_id` = input index, `pattern` preserved,
deterministic key order:

`type`, `op`, `pattern_id`, `pattern`, `status`, `raw_support`,
`content_support`, `sep_count`, `vocab_size`, `byte_interval_width`,
`byte_spelling_len`, `rows_located`, `lf_steps`, `max_lf_steps`,
`rejected_start`, `rejected_end`, `rejected_token_mismatch`,
`rejected_cross_doc`, `rejected_out_of_range`, `sidecar_rank_calls`,
`sidecar_token_reads`, `query_us_cold`, `query_us_warm`,
`next_symbol_histogram`.

- Full exact histogram, keys ascending numeric token ID; no truncation or
  shortlist in exact mode.
- `raw_support == content_support + sep_count == sum(histogram)`;
  `sep_count == histogram["100278"]`; `TERM=100279` never present;
  `vocab_size == 100278`.
- Only `query_us_cold`/`query_us_warm` vary between identical runs.
- Existing fields are sufficient for Emender's adapter contract; **no new
  output field was added**. Additions/renames/reorderings are a schema version
  bump. (Field list unchanged from `47dc4785`.)

**Batch behavior (`--patterns-format jsonl`):** accepts bare token-ID arrays
and `{"pattern": [...]}`; validates all patterns once per batch process before
any output (one `TOKEN_VIEW_OPEN`/`TOKEN_VIEW_STATS` journal pair); one object
per input, deterministic order/answers; an invalid line refuses the whole batch
with `INVALID_PATTERN` and no output record.

**Exact-budget observations (fail-closed, never sampling):**

| Stage | Pattern | Byte width | Budget | Result |
|---|---|---:|---:|---|
| A3 | `[218]` (`0x1E` framing token) | 2,208 | 10 | rc=1, `EXACT_BUDGET_EXCEEDED byte_interval_width=2208 exact_budget=10`, stdout empty |
| A10 | `[84057]` | 17 | 10 | rc=1, `EXACT_BUDGET_EXCEEDED byte_interval_width=17 exact_budget=10`, stdout empty |

## 4. xsa-native token-field experiment (runs end-to-end today)

Script `gates/w67_token_field_experiment.py`; raw evidence in
`w67-confirmation/token_field_experiment/` (`experiment_result.json`, per-run
stdout/stderr, predeclared token-ID-only JSONL inputs).

Pipeline: tokenizer-sidecar-driven token context (token IDs only) → bound
tokenizer byte spelling → canonical byte FM-index search → boundary-filtered
exact occurrences/span (`--op query`) → exact next-token histogram/support
(`--op next-token`, `SEP` explicit, `TERM` absent, exact accounting) → exact
archive token-field summary fields (support, total, max count, top-4 with
`(-count, token_id)` tie order, entropy, singleton count, Simpson, boundary
count/fraction, top-1 count, `present`). Host-dependent columns are not
computed (host model unauthorized).

- **A3 (`patterns_a3.jsonl`, 12 patterns):** 11 canonical A3 vectors + framing
  probe `[218]`; 12/12 exact vs frozen oracle; two JSONL batch runs
  deterministic; byte span demo `[2,362,26038]` →
  `pos=1853,end=1863,doc_id=1,local=0,next_symbol=5603`; 12/12 have `TERM`
  absent, `SEP` accounted, `present=0` for `content_support==0`. Cost: wall
  0.48 s, startup 136 ms, query total 333 ms, peak RSS 56.8 MB.
- **A10 (`patterns_a10_depth16.jsonl`, 20 patterns):** predeclared one frozen
  depth-sample entry per depth 1..16 (doc-end `SEP` window chain plus the
  depth-1 rare-token FORK) + 4 canonical A10 vectors (FORK, SEP+content,
  SEP-only, OFF_CORPUS); 20/20 exact vs frozen oracle; `--repeat 2`
  deterministic; byte-span/SEP demo `[60,30058]` →
  `pos=605685108,end=605685117,doc_id=100411,local=85,next_symbol=100278,`
  `end_is_doc_end=true` (`content_support=0, sep_count=1, present=0`); SEP-only
  vector `[5907,1665,39094,534]` → `raw_support=74, content_support=0,
  sep_count=74, FORCED, present=0`. Cost: wall 12.0 s (startup validation
  10.4 s once per batch), query total 799 ms, cold mean 39.9 ms / median 85 µs
  / max 446 ms, warm mean 39.3 ms, width sum 327 (max 208), peak RSS 474 MB,
  5 open fds.
- No host/model evaluation, no target data, no Sx-PD reuse, no G4/serving
  claim; no accepted asset modified (no-mutation 22 paths, `changed_paths: []`).

**How researchers run experiments today:**

- **Byte-space baseline:** `xsa query` / `xsa branches` / `xsa sample-rows` on
  the canonical container (unchanged byte semantics; includes non-token-aligned
  and cross-document byte matches).
- **Tier-2 baseline / frozen oracle:** read-only frozen Tier-2 token-BWT/χ
  manifests (`9f36f27a…` A3, `1da7abfc…` A10) with accepted report
  `9f0f1a0e…`; baseline/oracle only, never rebuilt or mutated.
- **xsa-native token-field:** write token-ID JSONL contexts (depths 1..16) and
  run `xsa token-view --container C --tokenizer-sidecar MANIFEST --patterns
  FILE --patterns-format jsonl --op next-token [--exact-budget N] [-j N]`;
  exact per-pattern histogram/support/SEP accounting feeds archive features
  directly; host features only under a separately authorized pre-registration.

## 5. Emender packet status and remaining handshake

Emender commit `70a3cc742` (`STATUS_ACCEPTANCE_V1.md` `e18781a0…`,
`STATUS_ACCEPTANCE_RECEIPT.json` `52a5fdc0…`) accepts the token-view interface
as compatible with `Token_space_adapter_features_v1.md`, conditional on this
W67 re-verification. The frozen `ARCH-B-DESIGN-V1` packet files are unchanged
(bound hashes verified read-only; no Emender tree edit). The earlier
"design-only, awaiting SXGC confirmation/prototype gate" wording is therefore
**stale status**, already reconciled by Emender's own addendum and formally
confirmed here.

Pre-W67 SXGC receipt/design hashes bound by Emender were re-verified against
git blobs at `0f7ce42a`; only `gates/receipts/architecture-b/README.md` was
updated by W67 (status/schema/confirmation sections). All parity result files,
probes, samples and `docs/architecture-b-token-view-design.md` are unchanged.

Remaining Emender handshake items:

1. Bind `design_confirmation_w67.json` (`confirmation_sha256`
   `5309dfd2…`, file `0528ce59…`) in Emender's Architecture B receipt/status.
2. Update Emender's packet README/status to reference the W67 confirmation
   (frozen design files themselves remain unchanged).
3. Confirm `sxgc-arch-b-token-view-next-token-schema-v1` as the stable
   adapter-facing contract.
4. Host-field/adapter experiment stays unauthorized until a fresh
   document-disjoint token-context/target manifest and separate pre-registration;
   16-depth batch throughput and exact-budget behavior are now demonstrated.
5. Operator decision remains on a shallow/wide-context cost envelope (and
   whether any sampled arm or exact summary-only mode is ever authorized).
6. Any sidecar spelling-table schema v2 remains out of scope.

## 6. Residual risks / limitations

1. Shallow-context exact cost is `O(W × LF-walk)`; wide contexts refuse by name
   under `--exact-budget`. No cost envelope is frozen here.
2. A10 startup validation hashes ~14 GB (~10–13 s observed); single-process
   batch path, no serving/scale claim.
3. Peak RSS is file-backed mmap pages (~0.47–1.0 GB on wide batches); heap is
   bounded, no corpus-proportional heap.
4. Token spellings are loaded from hash-bound `tokenizer.json` (7.1 MB), not
   stored in the sidecar (possible future v2, out of scope).
5. Fresh A10 parity ran without `--warm`; the accepted receipt retains the
   earlier `--warm` measurement, while the experiment A10 depth 1..16 run used
   `--repeat 2` for warm/determinism.
6. No host-model/adapter experiment, G4/100 GB/Pile, serving/scale,
   generation/task, production, post-cutoff, or final U3/C3 claim is made.
