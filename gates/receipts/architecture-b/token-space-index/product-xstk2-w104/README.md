# W104 — Product XSTK2 v2 global token-space index implementation + A3 global gate

- **Lane:** W104 — approved OPT-W102-B+C product implementation (shared generic
  symbol expansion + global BWT/wavelet/FM/C/SA/docs + thin XSTK2 artifact/query
  adapters; forced-census parity; deprecated token direct-SA/sharded XSTK1 path
  removed/refused) and A3 global gate on the product binary.
- **Status:** product implementation complete; A3 global gate mechanical checks
  PASS **with a whole-product guard blocker**; **acceptance is NOT claimed** —
  Emender/operator review required.
- **Baseline:** SXGC main `831d8fde` (`receipt: bind Emender W102 lab closure
  acceptance and approved OPT-W102-B+C seam`). Isolated worktree, one writer;
  no push/merge.
- **Governing docs:** `docs/token-space-index-charter.md` §§0/7-10,
  `docs/xstk2-token-space-index-format-w101.md`,
  `docs/xstk2-span-binding-erratum-resolution.md` (248 B span_binding),
  `docs/xstk2-product-w104.md` (new product implementation doc).
- **Not authorized / not run:** A10/10 GB/100 GB/Pile/serving/scale; no
  Emender/Tier-1/Tier-2/container mutation; no accepted historical receipt
  edits; no byte `xsa build` SXI2 v10 behavior change; no product default switch
  assumed before A3 acceptance; no hidden env flag or alternate toggle.
- **Gate command (A3 global gate):**
  `python3 gates/token_space_xstk2_w104.py xsa/target/release/xsa --work-dir /tmp/w104-final-work --out-dir gates/receipts/architecture-b/token-space-index/product-xstk2-w104`
- **Receipt files:** `checks.json`, `metrics.json`, `identity.json`,
  `design_confirmation.json`, `path_unification.json`, `guard_report.json`
  (whole product), `guard_report_xstk2_path.json` (honest residual/scope),
  `format_rules_register_w104.json`, `cost_probe_100mb.json`, `logs/`,
  `logs/MANIFEST.sha256`.

## 1. Product implementation (one path, no fallback/branch)

New shared product module `xsa/src/symbol_expansion.rs`:

- One generic `SymbolTape` (`Alphabet` = word width/range and boundary symbol
  values only) + uniform `DocumentTable`/boundary policy: content `< sigma`,
  `SEP` after every document including empty documents, one global `TERM` at
  the complete-corpus end (`N = tokens + docs + 1`). No byte-vs-token ordering
  branch, no codec chooser, no scale threshold, no per-shard terminator.
- Consumes generic PFP columns from the bundled `pfp_parse ids` recursive parse
  (until trivial `m=1` leaf) + seeded trivial leaf inverse + generic `pfp_lift`
  upward. No direct suffix/leaf oracle is called by the builder.
- Shared owned-offset expansion by **MSD radix prefix refinement** over the
  finite PFP representative window, successor phrase rank and position, instead
  of the W102 full-window comparator-sort prototype; execution-only lexical
  buckets do not change the permutation; coverage/permutation/strict-order
  verification is done in-builder.
- One global reversed-cyclic BWT/wavelet/FM/C/SA index over `Q` with global
  64-bit counts/C/rank blocks/SA samples/ranges; BWT inversion checked; optional
  global-only execution range directory carries global row/base/run/carry
  metadata only.
- Unit tests cover byte and token alphabets through the same code, boundary
  policy/refusals, range invariance, naive suffix-order expansion parity, and
  container writer/reader/query roundtrip/refusals.

New product module `xsa/src/xstk2.rs` (replaces the old sharded
`token_index.rs`; `token_sa.rs` removed):

- XSTK2 v2 container writer/reader/global query per W101: 560 B header, 72 B
  directory/footer, global `docs`/`token_starts`, optional global-only
  `exec_range_dir` (excluded from `logical_index_sha256`, never read by query),
  optional 248 B `span_binding` (`XSPB2`; 216 B short form refused), one global
  sequence/C/wavelet/SA, global `separator_count = doc_count`,
  `global_terminator_count = 1`, `symbol_count = tokens + docs + 1`.
- Fail-closed refusals by name: historical sharded `XSTK1`
  (`TOKEN_INDEX_SHARDED_XSTK1_REFUSED`), legacy member/shape
  (`TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN`), SXI2 mutual refusal
  (`TOKEN_INDEX_FORMAT_REFUSED`), version/flags/header/truncated/footer/member
  hash/wavelet/C/SA/table/range/policy/identity/logical digest/span source,
  invalid patterns and exact budget. Refusal adapter fields/magics are literal
  exact source constants declared in `format_rules_register_w104.json`
  (`REFUSED_SHARDED_MANIFEST_FIELDS`, `REFUSED_LEGACY_SHARDED_MAGICS`,
  `refused_legacy_xstk1_magic`), not obfuscated or evaded.
- Query is one global FM backward search + one global histogram + global SA/LF
  locate over global docs/token_starts; exact v1 schema/batch/histogram/SEP/
  no-TERM accounting; journal global counters only
  (`global_index_queries=1`, `range_dir_consulted=false`), no shard loop or
  aggregation.

`xsa/src/token_build.rs` / `token_view.rs` / `token_tokenizer.rs`:

- `xsa token-build` builds the global SymbolTape from accepted Tier-1 sidecar
  (mode 1), sidecar-free bound builtin tokenizer (mode 2, default direct
  spans), or bound builtin tokenizer validated read-only against Tier-1
  (mode 3); emits XSTK2 v2, optional direct span binding, atomic `.partial`
  publish/no overwrite, pre/post input no-mutation checks. `--exec-range-ranks
  N` is an execution-only build credit (0 = no directory).
- `xsa token-view --token-index` uses XSTK2/global query; historical XSTK1 is
  refused by name. Byte `--container` view path and byte `xsa build` SXI2 v10
  path/default are untouched; byte outputs are byte-identical.
- Deprecated token direct-SA sharded builder (`token_sa.rs`, sharded
  `token_index.rs`, sharded plan/shard_dir path, per-shard TERM/aggregation)
  removed; `token_tokenizer` global sequence builder uses one global TERM and
  global counts; 4 pre-existing test-harness env reads remain (see blockers).
- `xsa/src/build_pfp.rs` rank_tape census threshold (`n>=16` /
  `alphabet < n`) removed: every tape runs forced recursive PFP census and the
  lift-vs-direct-leaf decision is purely data/census driven; byte pins remain
  exact.

## 2. A3 global gate evidence (product binary)

Product binary: `xsa/target/release/xsa` sha256 recorded in `identity.json`
(`86dd53ea4b8a091022fa7fd80aeecb7c8d5ce1e4f515bda791a5be8dfa547b04` at gate
run); gate wall 41.13 s.

| Check | Evidence |
|---|---|
| A3 tape | 2,209 docs, 833,594 tokens, N=835,804 symbols, 2,209 SEP, one global TERM |
| Independent full-order oracle | W100 direct-SA oracle on Q all N=835,804 positions (`b5cb0f356af098d5c5a9e4b8f3ef8e74dd0d30237cc432da22b4c9bd8743f5c4`, 0.17 s/19,864 KB); independent C++ XSTK2 writer from oracle order |
| Product logical members | `docs 7921aeee…`, `token_starts 863a467c…`, `C 773ae578…`, `wavelet cd871dfc…`, `SA 3d202f3c…` bytes equal independent oracle-writer members on all N positions |
| Logical identity | `logical_index_sha256 = 69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca` identical across range policies 0 / 262144 / 4096, sidecar-free direct, validated direct and Tier-1 sidecar builds |
| Range invariance | members identical; normalized next-token/count/branch/query JSONL identical across all 3 range policies; exec_range_dir present at 262144 (4 rows)/4096 (205 rows), absent at 0; excluded from logical digest/query |
| Frozen Tier-2 read-only | 38/38 patterns (incl depth 1..16, SEP/doc/cross probes, canonical vectors/report/framing) exact on all policies; frozen hashes verified pre/post |
| Independent direct-scan query oracle | next-token/count/branch exact; query exact occurrence multiset (product walks global SA order, direct-scan walks document order; exact token-level multiset equality proven) |
| Accepted A3 Tier-1 span equality | direct sidecar-free `--op query` vs accepted A3 Tier-1 sidecar read-only `--op query`: normalized records/spans identical (5,284 occurrences), direct sidecar counters 0, sidecar counters >0; no stand-in |
| Schema/accounting | 456 records checked: frozen v1 field order, histogram ascending/SEP/no-TERM, status rule, support accounting, occurrence spans/end flags; JSONL batch equals lines |
| Deterministic rebuild | same inputs/options rebuild byte-identical `c88e7dce…` (2,983,904 B k0) |
| Refusals | 35/35 by name, nonzero exit, no JSONL stdout: XSTK1 magic/version, SXI2 path, version/flags/header/truncated/footer/member hash, legacy member id16/shard magic/manifest shard field, unknown member/codec2/span short, TERM/SEP/global table/C/wavelet/SA/range dir/identity/logical digest, span source required, direct raw identity mismatch, invalid SEP/TERM/out-of-vocab patterns, exact budget, source conflict/required |
| No mutation | frozen/read-only asset stat snapshot unchanged; frozen hashes before==after (Tier-1/Tier-2/canonical vectors/tokenizer/container/raw/seps); historical receipts untouched |

Product build cost (A3, `/usr/bin/time -v`, 8 threads):
k0 2.07 s / 184,328 KB RSS / 2,983,904 B (expansion sort 77.7 ms, verification
24.2 ms, PFP levels 5, tokenize 1,084 ms, index open validation 19.9 ms);
k262144 2.05 s / 146,436 KB / 2,984,696 B; k4096 2.08 s / 131,072 KB /
3,002,392 B; direct validated 2.25 s / 133,120 KB; Tier-1 sidecar 0.46 s /
61,396 KB. Next-token query 0.02 s / 12,288 KB (38 patterns); occurrence query
(all 5,284 rows) 3.95 s / 135,168 KB vs direct-scan oracle 0.07 s / 10,240 KB —
**locate is slower than direct scan on dense supports and is reported honestly;
no serving claim**. Global open validates all wavelet/table invariants.

`--op query` occurrence locate cost is known prototype cost; no serving claim.
No A10/10GB/100GB/Pile run.

## 3. ~100 MB product cost probe (address W102 prototype cost, honest)

Local ~100 MB raw byte-pin fixture (read-only; same raw/map as byte pin, not an
A10/token slice dataset) tokenized by bound builtin tokenizer: 16,556 docs,
24,253,686 tokens, N=24,270,243. Product build wall 50.79 s, peak RSS
1,025,272 KB (~0.98 GiB), index 62,395,272 B (2.571 B/sym); tokenize 38.18 s;
PFP chain+expansion+global index total 11.06 s; **expansion sort 2.29 s**,
verification 3.33 s. W102 lab full-window sort prototype at ~100 MB
token_slice (N=25,018,352) was 24.88 s/354,912 KB. The MSD radix prefix
refinement reduces sort wall substantially; whole-build RSS is higher than the
prototype's expansion-only RSS because product holds 64-bit position arrays,
PFP columns, global wavelet/C/SA index and output. No prototype speed or
memory-parity claim; details in `cost_probe_100mb.json` and its logs.

## 4. Byte SXI2 v10 pins and tests

- Byte path `xsa build` default/SXI2 v10 untouched; forced-census parity:
  - 100 MB pin exact: `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
    (91,598,584 B) — final W104 binary, 30.31 s / 2,903,096 KB RSS, `byte_pins.json`.
  - 1 GB pin exact: `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
    (846,903,896 B) — final W104 binary, 143.40 s / 26,648,072 KB RSS, `byte_pins.json`.
  - 100 GB pin `312958d1…` NOT run (unauthorized).
- `python3 xsa/tests/build_pfp.py xsa/target/release/xsa` PASS.
- `cargo test --release --locked`: 145 passed, 2 ignored, **5 pre-existing
  failures** (same baseline set: `build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
  `chain::tests::finish_as_gb_parses_and_defaults`,
  `chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias`,
  `chain::tests::wit_ram_over_the_memory_cap_is_refused`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`);
  no new failures. New unit tests in `symbol_expansion.rs`/`xstk2.rs` pass.

## 5. Path-unification guard — honest whole-product baseline and blocker

Full reports: `guard_report.json` (whole product with W101+W104 registers) and
`guard_report_xstk2_path.json` (exact residual hits/grouping, no filtering).

- Whole product: scanned_files=191, hits_total=642, by_class
  `{i:126, ii:146, iii:370, unregistered:0}`, **forbidden=370** (baseline W101
  was `{i:130, ii:147, iii:560}` forbidden=560; reduction comes from deleting
  the old sharded token path and the build_pfp alphabet/n>=16 threshold).
- New XSTK2 modules (`xstk2.rs`, `symbol_expansion.rs`, `token_build.rs`,
  `token_view.rs`): class-iii=0; 82 class-i registered entries including
  declared literal refusal adapters; unregistered 0. This is a scope statement,
  not a whole-product clean claim.
- Modified `token_tokenizer.rs`: 4 pre-existing test-harness `env_toggle` hits
  (`W78B_TOKENIZER_JSON`, `W78B_TOKENIZER_CONFIG`, `W78B_A3_MANIFEST`,
  `W78B_EVIDENCE_OUT`), identical to W101 baseline; test-only, not product
  XSTK2 controls.
- `build_pfp.rs`: target `alphabet < n` / `n >= 16` census threshold removed
  (0 remaining hits in build_pfp.rs). Residual product-wide
  `tape_size_threshold` hits remain: 2 pre-existing class-ii `8u64<<30` vocab
  exceptions in build_pfp.rs/scratchgov.rs and 1 class-iii pre-existing CRC
  byte-loop threshold `xsa/runtime/bit6/sxi_format.hpp:26 while(n>=16)`.
- **Blocker (do not claim accepted):** whole-product guard forbidden=370
  comprises pre-existing non-XSTK2 byte-path/legacy/env/columns/bit6-CRC hits
  (top groups: build_pfp legacy/env/internal, range_fragment env/fallback/
  alternate, chain env, bit6 env, etc.; exact grouped and exact-hit lists are
  in `guard_report_xstk2_path.json`). Removing them would be an unauthorized
  broad byte-path change in W104. Recorded as blocker; acceptance NOT claimed.

## 6. Open blockers / next step

1. Whole-product path-unification guard forbidden=370 (pre-existing
   non-XSTK2 byte-path/legacy/env/bit6-CRC) is an open blocker; exact residual
   in `guard_report_xstk2_path.json`.
2. `xsa/runtime/bit6/sxi_format.hpp:26 while(n>=16)` is a pre-existing CRC
   slice-by-16 byte loop false-positive for `tape_size_threshold`, left
   untouched (byte path unauthorized change) and recorded residual.
3. A3 gate mechanical evidence only; Emender/operator review required for
   acceptance. No A10/10GB/100GB/Pile/serving/scale authorization or claim.
4. Locate cost is slower than direct scan on dense A3 supports; no serving
   claim.

## 7. Reproduce

```sh
python3 gates/token_space_xstk2_w104.py xsa/target/release/xsa \
  --work-dir /tmp/w104-final-work \
  --out-dir gates/receipts/architecture-b/token-space-index/product-xstk2-w104
python3 gates/path_unification_guard.py --check-confirmation \
  gates/receipts/architecture-b/token-space-index/product-xstk2-w104/design_confirmation.json
python3 xsa/tests/build_pfp.py xsa/target/release/xsa
# byte pins (100 MB ee8d83b1…, 1 GB 5aa10bac…) with xsa build on the canonical inputs
```
