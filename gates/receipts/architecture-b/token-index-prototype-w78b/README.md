# Architecture B token-space index prototype — W78B mode (a) exact built-in local tokenizer

Lane W78B (authorized A3-first prototype component), baseline `38cbc6a5`.
Bounded mode (a) (`builtin_tokenizer_local_validated_against_tier1`) component
with explicit Q10 implementation identity/hash binding, token-for-token A3
Tier-1 validation, and a frozen edge-case/refusal fixture suite. A3 only; no
A10/10 GB/100 GB run; no Tier1/Tier2/container edits; no sidecar v2; no new
product flags/gates/alternate builder; no push/merge.

## Files

- `xsa/src/token_tokenizer.rs` (new): reusable mode (a) component — pinned
  official `tokenizers` 0.22.2 implementation binding, tokenizer/config policy
  and vocab/config hash identity, per-document tokenization with exact byte
  spans and byte-roundtrip tiling, token-for-token/boundary/content/Tier-1
  validation, SEP/TERM virtual sequence builder/digest, named fail-closed
  refusals, pre/post bound-input hash checks, evidence JSON.
- `xsa/tests/w78b_tokenizer_fixtures.py` (new): deterministic generator for the
  frozen fixture suite using the reference Python `tokenizers` 0.22.2 binding.
- `xsa/tests/fixtures/w78b_tokenizer_edge_fixtures_v1.json` (new, frozen;
  SHA-256 `71d3a8febdbbff1f238ee5ea8ba2d67d2663f598aab47faa6a771ad9704d896f`).
- `gates/w78b_tokenizer_mode_a.py` (new): gate runner that runs the Rust
  suite/evidence report, rebuilds release `xsa`, verifies frozen input hashes
  pre/post, and writes these receipts.
- `xsa/Cargo.toml`, `xsa/Cargo.lock`: add
  `tokenizers = { version = "=0.22.2", default-features = false, features = ["onig"] }`.
- `xsa/src/main.rs`: one-line `mod token_tokenizer;` registration.

Minimal merge note for W78A: only `xsa/Cargo.toml` (dependency), `xsa/Cargo.lock`
and `xsa/src/main.rs` (`mod token_tokenizer;`) touch shared files; the new
module is a separate file. W78A should call it from `token-build` rather than
reimplementing it.

## Q10 implementation identity (preferred pinned official crate)

- Implementation: pinned official `tokenizers` crate **0.22.2**, fixed feature
  set `default-features=false, features=["onig"]` (no runtime choice/plugin/env
  gate).
- Cargo.lock crate checksum: `b238e22d44a15349529690fb07bd645cf58149a1b1e44d6cb5bd1641ff1a6223`.
- Implementation source: `xsa/src/token_tokenizer.rs`, source SHA-256
  `8467ff4763cf33b3c3b3422a3791cbc4b9f3328b1fbd96a0bd4833bc54eec888`
  (recorded at run commit `022798a9aa686110768d2bfebefb57cb9d484f4a`).
- Tokenizer/config/vocab SHA-256 (accepted OLMo 275M):
  `tokenizer.json` `18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300`,
  `tokenizer_config.json` `61ee5d6512841da94f3a8efbea2865d9436d414efaabe900a389741ab2b2537a`,
  canonical `vocab_sha256` `865b2fe998843435177058318fe61ebac2db3ab2fe15324ebb5c01a6dec9fe85`
  (`vocab_size=100278`, computed with Python-compatible `ensure_ascii=True`
  canonical JSON, exact match to the A10 manifest value).
- Compiled artifacts: release `xsa` binary SHA-256
  `4d6f920ffddbba6ff46e2e742e687755e829c6ef68d4211f320decfb4ee7aa5c`
  (76,771,656 B); test binary SHA-256
  `a9fc08fd5400552b2ecad986fdd7d839baf05874d93fe5fa774fd90aba79ff19`.
- Composite `implementation_sha256` (canonical SHA-256 over implementation
  name/version/features + source file SHA-256 + git commit + compiled artifact
  SHA-256): `959db0bc72308d5aaeb79efcc90972de7177d1f2803087dd1995bf6ddb74e638`.
- Full details: `implementation_identity.json`.

## A3 token-for-token exact evidence (`a3_mode_a_evidence.json`)

Accepted Emender A3 Tier-1 manifest
`db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec`
(read-only via `Tier1::open` + re-validated by mode (a)):

- docs `2209`; content tokens `833594`; content bytes `3954243`; framing
  bytes validated `2208`; empty docs `0`; last partial tail `true`; max doc
  bytes `20089`.
- Recomputed 17-bit token-ID stream SHA-256
  `90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672` == accepted
  manifest/Tier-1 stream SHA-256 (every token ID at every global index matched).
- Recomputed boundary bitvector SHA-256
  `a3bf3813d6b2e1e5839600a90bd21c5ef8e50c3410796a4f718019df5a767dfb` == accepted
  boundary bits SHA-256 (exact byte spans; `838011` boundary/rank checks; all
  `2209` per-document content SHA-256 hashes verified; all `2209` docs
  byte-roundtrip tiled).
- Recomputed token-counts SHA-256
  `96af9eec4f83d3172164e00392888939921813e4eb4008f6a413a5ac149447ff` == accepted.
- SEP/TERM policy: `2209` SEP (one after every doc including empty), `1` TERM
  (one per shard; A3 one greedy document-disjoint shard), `n_symbols=835804`;
  virtual sequence SHA-256
  `d593ce0e90bdb53a3a0a6b0fcb26704ef3f9ccb401bc59267bcd3be64590730e`
  (shard-0 digest `7424bb34830a3cfe5b20ccc41692ebe9927d0b69b5f5da5d50c01e40b07abd54`);
  no cross-document token possible (spans tiled within each doc content
  interval; framing bytes excluded and validated, never inferred from content).
- Cost: wall `1.802 s`, CPU user `1.774 s` / sys `0.027 s`, process peak RSS
  `224544 KiB` (includes tokenizer load + fixture/refusal suites in the
  evidence run; A3 validation alone is ~1.4–1.8 s).
- No mutation: pre/post SHA-256 unchanged for every bound input (manifest,
  tokenizer.json, tokenizer_config.json, raw corpus, container, seps,
  token-id stream, boundary bits, documents, external docid map); accepted
  Tier-2 manifest hash unchanged; no Tier1/Tier2/container writes.

## Frozen edge-case/refusal fixture suite (`edge_fixture_results.json`)

Fixture `71d3a8fe…` generated with reference Python `tokenizers` 0.22.2.
Exact match (token IDs + byte spans + doc boundaries + SEP/TERM digest) on 6
content cases (44 docs, 9700 tokens):
`empty_docs`, `whitespace_punctuation`, `unicode_utf8_edges`,
`special_token_looking_text`, `long_doc_boundary` (32 KiB+ doc between short
prefix/tail docs), `prefix_tail`.

32 refusal cases, all fail closed with the expected named code:
- 5 invalid UTF-8 byte cases (`ff`, truncated `61c3`, surrogate `eda080`,
  overlong `c0af`, lone continuation `80`) → `TOKEN_INDEX_TOKENIZER_POLICY_REFUSED`.
- 27 binding/tokenizer/config refusals: config prefix-space/BOS/EOS/PAD/
  cleanup mutations; tokenizer normalizer/post-processor special-token/model
  type/merges/decoder policy mutations; corrupt tokenizer/config JSON;
  tokenizer/config file hash mismatch; manifest tokenizer/vocab/config SHA,
  implementation name/version, special-token policy and framing-policy
  mutations; non-local URL path (`TOKEN_INDEX_NONLOCAL_INPUT_REFUSED`); missing
  tokenizer file.

## Integration seam for W78A `xsa token-build --input-mode builtin-tokenizer`

CLI mapping (W78A owns flag parsing; no product flags added here):
`--tokenizer TOKENIZER_JSON --tokenizer-config CONFIG_JSON
--validate-against-tier1 LOCAL_MANIFEST`.

1. Open the accepted Tier-1 reference with existing `Tier1::open(...)`
   fail-closed (container/raw/m15/seps/meta/tokenizer/stream/bits/docs/counts).
2. `BuiltinTokenizer::open(tokenizer_json, tokenizer_config)` policy-checks
   and loads the pinned client and computes `TokenizerIdentity`.
3. `validate_against_tier1(&manifest_path, raw_corpus_path, &tier1,
   &shard_ranges, |out| { ... })` validates everything in one local streaming
   pass and yields each document's `ids`/`spans` in m15 ordinal order. W78A
   appends `SEP_ID` after each doc and `TERM_ID` at shard end into its bounded
   shard buffer (`ShardSequenceBuilder` enforces/digests the same policy).
   `ShardDocRange` carries the deterministic greedy `2^30` shard doc ranges.
4. Embed `evidence.identity` (`tokenizer_sha256`, `vocab_sha256`, `config_sha256`,
   `implementation`, `implementation_version`, `implementation_sha256`,
   `special_token_policy`) in the XSTK1 manifest/receipt; publish only after
   `Ok`. Any `Err` already carries a `TOKEN_INDEX_*` named refusal and must be
   propagated before any publish.

Q11 behavior in this component: mode (a) A3 validation uses the accepted
Emender A3 Tier-1 manifest read-only. No `--emit-tier1`/`--refresh-tier1`
implementation is included in W78B (optional per Q11; if W78A adds it, it must
write only an operator-owned local dir, exact XST1M001 v1, never mutate
accepted sidecars, no sidecar v2). Local-only paths are enforced
(URL/non-regular paths refuse `TOKEN_INDEX_NONLOCAL_INPUT_REFUSED`); no
cross-machine transfer or runtime network I/O exists.

## Dependency/network note

`tokenizers` 0.22.2 and its transitive crates (including `onig_sys`, which
compiles the bundled oniguruma C sources) are fetched from crates.io on first
build; `xsa/Cargo.lock` is updated with exact versions/checksums. After the
cargo registry cache is populated, `cargo build --offline` works; there is no
runtime network requirement and no network access in tests/gate beyond cargo
dependency resolution.

## Commands run

- `/home/erikg/emender/.venv/bin/python xsa/tests/w78b_tokenizer_fixtures.py`
  (deterministic fixture generation; same SHA on rerun).
- `cargo test --release --manifest-path xsa/Cargo.toml token_tokenizer::tests:: -- --test-threads=1`
- `cargo test --release --manifest-path xsa/Cargo.toml w78b_evidence_report -- --nocapture --test-threads=1`
- `cargo build --release --manifest-path xsa/Cargo.toml`
- `python3 gates/w78b_tokenizer_mode_a.py` → PASS; receipts in this directory.

## Residual notes / blockers

- No blockers. A10 parity/cost is separately gated and not run here.
- `validate_against_tier1` pre/post-hashes every bound input for no-mutation
  evidence; that is cheap at A3 (~10 MB) and scales with corpus/sidecar size at
  A10 (design §2.2.8 requires it; W78A may reuse the same pass results).
- The identity's compiled-artifact hash observed inside the test evidence is the
  test binary; the release `xsa` binary hash is recorded separately in
  `implementation_identity.json` and is what W78A's built binary will bind.
- Mode (a) requires documents to be valid UTF-8 (matching the accepted
  reference tokenizer's `str`/`decode("utf-8")` API); invalid UTF-8 fails closed
  with `TOKEN_INDEX_TOKENIZER_POLICY_REFUSED`.
