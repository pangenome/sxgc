# Architecture B token-space index prototype — W78A (A3-first core)

Lane W78A (authorized A3-first prototype core), baseline `38cbc6a5`, merged
with W78B main `69348491` (`xsa/src/token_tokenizer.rs` mode (a) component).
Code commit `44b36fbd5c0538bcdd4660607bc2705652d72308`; release `xsa` binary
SHA-256 `97da95722a42473828893a6d1995ccdf0db7d514e07a1e50964875459d9455aa`
(82,228,448 B). Isolated worktree; one writer; no push/merge into main; no
Emender/Tier-1/Tier-2/container edits or mutations; no new flags/hidden gates or
alternate builder; A3 only (no A10/10 GB/100 GB run).

## Files and seams

- `xsa/src/token_sa.rs` (new): single bounded 32-bit SA-IS suffix array used for
  the per-shard cyclic BWT; unit-tested against a naive SA oracle on repetitive,
  random and wide-symbol inputs.
- `xsa/src/token_index.rs` (new): `XSTK1` versioned container writer/reader with
  fail-closed open validation (header/footer/directory/member SHA-256/receipts
  checksum), docs table, shard directory, per-shard `C` table, 17-level wavelet
  matrix with 512-bit rank checkpoints, stride-64 `SA_R` samples, cyclic-BWT
  builder/inversion proof, FM backward search, exact aggregate
  histogram/support/status/SEP accounting, and SA-stride-64+LF locate with
  document/token mapping. No token-chi v1 member.
- `xsa/src/token_build.rs` (new): `xsa token-build` subcommand for both local
  modes — (b) `--input-mode tier1-sidecar` (accepted local Tier-1 sidecar,
  `Tier1::open` fail-closed) and (a) `--input-mode builtin-tokenizer
  --tokenizer ... --tokenizer-config ... --validate-against-tier1 ...`
  (integrates W78B `BuiltinTokenizer` / `validate_against_tier1` /
  `ShardSequenceBuilder` evidence/identity, no reimplementation). Deterministic
  greedy document-disjoint `2^30` shard plan (A3 = 1 shard), bounded `S_s`
  buffer, SEP after every document including empty, one TERM per shard, atomic
  `.partial` publish via hard-link (no overwrite), scratch journal/resume,
  corrupt-scratch rebuild, pre/post bound-input identity check, named refusals.
  `--emit-tier1`/`--refresh-tier1` remain deferred and refuse by name.
- `xsa/src/token_view.rs` (extended): explicit exclusive source selector
  (`--container` byte path unchanged, or `--token-index`); token-index query
  path emits the exact `sxgc-arch-b-token-view-next-token-schema-v1` field set
  and order with byte-path counters truthfully 0 and index counters on stderr;
  `next-token`/`count`/`branch`/`query`; `query` byte spans via Tier-1
  `select1`/`rank1`; deterministic JSONL batches; `--repeat`; named refusals
  `TOKEN_VIEW_SOURCE_REQUIRED`/`TOKEN_VIEW_SOURCE_CONFLICT`.
- `xsa/src/tier1.rs` (read-only accessors only; binding/refusal semantics
  unchanged): identity hash/policy/tokenizer metadata getters, `total_tokens`,
  `raw_token_id_at`, and `select1`.
- `xsa/src/main.rs`: registers the modules, `token-build` dispatch and usage
  text; byte subcommands unchanged. `xsa/src/token_tokenizer.rs`,
  `Cargo.toml` and `Cargo.lock` came from the merged W78B main.
- `xsa/tests/token_index.py`: A3 CLI integration test (both modes, payload
  parity, query parity, ops, schema, batch, resume, corrupt scratch, refusals).
- `gates/token_index_parity.py`: A3 parity/cost/no-mutation/refusal/byte-pin
  gate that produced these receipts.
- Untouched byte stack (`git diff 38cbc6a5 -- xsa/src/{sxi2,sxi,qlite,build,build_pfp,docstarts}.rs`
  empty): SXI2 v10 writer/reader and byte paths unchanged.

## XSTK1 container (schema `xsa-token-space-index-manifest-v1`)

Magic `XSTK1\0\0\0`; distinct from SXI2 (the token reader refuses SXI2 by name
and the SXI2 reader continues to refuse non-SXI2). 64-bit offsets; members:
1 manifest JSON, 2 docs (`XSTD1`, 16 B rows `u64 token_first_global`,
`u32 token_count`, `u32 flags bit0 empty`), 3 shard_dir (`XSHD1`, 80 B rows,
`virtual_base`, member ids), then per shard `16+8*s`: `c_table` (`XSTC1`,
`(σ+1)` u64 cumulative counts), `wavelet` (`XSTW1`, 17 levels, LSB-first
bitvectors, 512-bit u32 rank blocks), `sa_samples` (`XSTS1`, u64 `SA_R[64*k]`).
Directory entries carry per-member SHA-256; footer carries payload checksum
over canonical member receipts. Manifest binds Tier-1 manifest/tokenizer/
container/raw/m15/seps/meta (null/zero for A3)/token stream/docs/token counts,
input mode, policy, symbol policy, orientation, counts, shard plan, tokenizer
identity, local-pipeline provenance, optional mode (a) validation evidence and
member receipts. Open verifies all hashes, directory/header/footer agreement,
rank-block monotonicity/bit padding/`C` vs wavelet frequencies, SA sample
bounds, docs/shard tiling and identity binding; corruption refuses by name.

### Design arithmetic corrections recorded (supervisor-approved for header)

- **Header size:** design §5.2 says 512 B but its enumerated fields sum to
  **520 B**. Decision: keep every field and set `header_bytes = 520` fixed
  (8-byte aligned, payload starts at 520); any header mismatch refuses by name.
- **Directory entry size:** design §5.7 fixes 72 B entries (`member_entry_bytes
  = 72`) but enumerates 76 B of fields because of two reserved u32 words. The
  redundant second reserved u32 is folded so entries are exactly 72 B:
  `member_id, codec, flags, reserved, offset, bytes, count, sha256[32]`.
- **Member receipts:** the manifest `members` map covers every non-manifest
  member (manifest's own SHA is in header/directory); the canonical
  receipts checksum is stored in the manifest and footer. This is the same
  acyclic convention as Tier-1 manifests.
- **Query source selector:** exactly one of `--container` or `--token-index` is
  accepted; supplying both refuses `TOKEN_VIEW_SOURCE_CONFLICT` (the task's
  "exactly one source selector" rule takes precedence over reading
  `--container` as an optional assertion at query).
- `--emit-tier1`/`--refresh-tier1` are deferred to W78B+/later lane and refuse
  by name `TOKEN_INDEX_TIER1_EMIT_UNSUPPORTED_W78A`.

## A3 gate result (PASS)

- **Parity:** **38/38** patterns exact against the frozen A3 Tier-2 oracle,
  accepted A3 report (19), canonical vectors (11, cross-checked), framing probe
  (1), predeclared depth 1..16 sample (16, doc 0 prefix) and SEP/doc probes (2):
  doc 0 last token `[627]` FORK support 2386 with SEP count 1994; cross-doc pair
  `[627,2]` OFF_CORPUS support 0. Every record matches exact ascending full
  histogram including SEP, never TERM, accounting invariants, status/raw/content/
  sep counts and the exact v1 schema field order. Depth 1..16 all covered.
- **Refusals:** **33/33** fail closed by name (query invalid/empty/out-of-vocab
  patterns, stale container sha, wrong A3/A10 pairing, source conflict/required,
  SXI2↔XSTK1 format refusals, member SHA flip, bad magic, bad version, truncated,
  header identity flip, docs gap, shard virtual_base, C-table TERM frequency,
  wavelet rank block, SA sample out of range, Tier-1 identity mismatch, build
  missing/unknown/both modes, cross-mode flags, mode (a) missing config/bad
  policy, emit deferred, nonlocal path, output exists, output inside bound input
  dir, stored token ID ≥100278, foreign scratch plan, exact-budget query, plus
  query occurrences equal to byte path).
- **Frozen Tier-2 payload parity:** XSTW1 wavelet payload region is byte-equal to
  frozen `shard_00000.bwt.wavelet.bin` payload (`d6edc043…` file;
  payload SHA-256 `061d80b2…`); XSTS1 SA-sample payload byte-equal to frozen
  `shard_00000.sa.samples.bin` payload (`f6080ef7…` file; payload SHA-256
  `2526e332…`). Headers differ only by magic/container context.
- **Both local modes:** mode (b) output `2,834,128 B` SHA-256 `7461284b…`;
  mode (a) output `2,836,640 B` SHA-256 `b855ba7a…`; all core members
  (docs, shard_dir, c_table, wavelet, sa_samples) are byte-identical between
  modes; token-index query answers are identical; both indexes validate against
  the accepted Tier-1 manifest. Mode (a) evidence: 2,209 docs, 833,594 tokens,
  2,209 content hashes verified, 838,011 boundary/rank checks, 2,209
  byte-roundtrip docs, token stream/boundary/count hashes match accepted A3.
- **No mutation:** 22-path stat snapshot `checked_paths=22`,
  `changed_paths=[]` (Tier-1 manifests/files, Tier-2 manifests/shards, canonical
  vectors, query eval report, A10 oracle, tokenizer, framing/depth receipts);
  Tier-2 shards never written/re-hashed for write; builder pre/post identity
  unchanged.
- **Byte SXI2 unchanged:** source diff empty for
  `sxi2.rs/sxi.rs/qlite.rs/build.rs/build_pfp.rs/docstarts.rs`;
  `xsa/tests/token_view.py`, `xsa/tests/tier1_sidecar.py`,
  `xsa/tests/build_pfp.py` all PASS (logs under `logs/`).
- **Resume/publish:** verified scratch reuse reproduces identical output
  (`source=resume`), corrupt scratch is deleted/rebuilt (`source=built`, same
  SHA), foreign-plan scratch refuses `TOKEN_INDEX_SCRATCH_PLAN_MISMATCH`;
  output existing refuses; `-j 1` and `-j 4` output SHA identical.

## Storage / build / query cost (honest A3 measurements)

| Metric | W78A measured | Frozen A3 baseline |
|---|---|---|
| Core XSTK1 bytes | **2,834,128 B** (core members 2,829,587 B; projection 2,829,000 B, delta +5,128 B) | 8,723,133 B (χ 210,352 entries) |
| Token-χ entries | **0** (v1 core omits χ) | 210,352 |
| Mode (b) build wall | **0.339–0.391 s** | G1 31.827 s; G3 compiled 0.30 s |
| Mode (a) build wall | **2.737–2.745 s** (validation 1.736 s) | n/a (new component) |
| Build peak RSS | mode (b) **48,532 KB**; mode (a) **129,024–131,072 KB** | frozen 242,560 KB |
| Scratch peak | 2,829,587 B | — |
| Index open validation | ~16–20 ms | W67 byte startup 138 ms (A3) |
| Query startup total | **37.5 ms** (sidecar 21.6 ms + index 15.9 ms) | frozen Tier-2 lazy load 0.3 ms |
| Query cold mean / median / p95 / max | **0.0458 ms / 0.0145 ms / 0.147 ms / 0.850 ms** (38 patterns) | frozen query eval mean 1.211 ms |
| Query warm mean / median / p95 / max | **0.0425 ms / 0.0125 ms / 0.132 ms / 0.806 ms** | — |
| Query fanout / rank steps | 38 shard queries (1/shard), 33,752 wavelet rank steps, 1,548 histogram symbols | — |
| Query RSS / fds | max 13,712 KB, 5 fds | W67 byte view A3 57.8 MB peak |
| Host loadavg during run | ~161 / 182 / 227 (1/5/15m) | recorded, contended host |

`XSTK1` is **3.08× smaller** than the frozen A3 Tier-2 artifact and omits the
token-χ phase entirely; exact histogram/support/status/SEP queries need no χ
and no byte-occurrence enumeration. A3 timing is recorded honestly under the
observed heavily loaded host; no serving threshold or A10/100 GB claim is made.

## Receipt/commit note

Receipts were generated at code commit `44b36fbd` with release binary `97da9572…`.
The receipt commit also carries a metadata-only host-loadavg reporting patch in
`gates/token_index_parity.py` plus this README and `docs/remaining-work-plan.md`
entry; core parity/metrics are from that binary/commit. Mode (a)
`implementation_sha256` at that run is `02b18001…` (binds compiled artifact
SHA-256 and runtime HEAD).

## Commands run

- `cargo test --release --offline token_` → 27 passed, 0 failed (includes
  `token_sa`, `token_index`, `token_build`, `token_view`, `tier1`,
  `token_tokenizer`). `cargo test --release --offline tier1::` → 7/7.
  Full `cargo test --release --offline` has 5 pre-existing unrelated failures
  (`build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
  `chain::tests::{finish_as_gb_parses_and_defaults,skip_fit_check_is_the_flag…,
  wit_ram_over_the_memory_cap_is_refused}`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`);
  those files are untouched by W78A (`git diff 69348491` empty).
- `cargo build --release --offline` (binary SHA-256 `97da9572…`).
- `python3 xsa/tests/token_index.py xsa/target/release/xsa` → PASS.
- `python3 gates/token_index_parity.py xsa/target/release/xsa --out gates/receipts/architecture-b/token-index-prototype-w78a`
  → PASS (14.4 s gate wall).
- `python3 xsa/tests/token_view.py <xsa>`, `tier1_sidecar.py <xsa>`,
  `build_pfp.py <xsa>` → PASS (logs in `logs/`).

## Remaining gaps / W78B integration seam / blockers

- **A10 / 10 GB / 100 GB not run** (task scope; no parity/scale claim). The
  shard planner implements the frozen greedy `2^30` cap and A10 expected 3-shard
  bases, but A10 cost/parity remains separately gated.
- **Mode (a)** is integrated from the W78B component (`BuiltinTokenizer`,
  `validate_against_tier1`, `ShardSequenceBuilder` evidence); however the W78A
  builder currently buffers all validated per-shard `S_s` sequences in memory
  for the single `validate_against_tier1` pass. A3 is tiny (~3.3 MB); a future
  A10 mode (a) run needs a streaming split/redesign rather than holding all
  shards resident.
- **`--emit-tier1` / `--refresh-tier1`** are deferred (named refusal); no
  sidecar v2 and no accepted-sidecar mutation exist. Q11 local acceptance rules
  still apply if added later.
- **Token-χ / fork enumeration** is intentionally absent from v1 core (member
  `+3` reserved; future v2 requires separate design/gate).
- Query startup re-validates the Tier-1 sidecar and XSTK1 member hashes
  fail-closed (~38 ms A3; scales with asset bytes at A10); batch amortizes.
- Query `--op query` locate cost is output/support-proportional (SA stride-64
  row samples + LF walk; observed 573 token LF steps for 7 occurrences on A3).
- `implementation_sha256` (mode (a)) binds the compiled artifact SHA-256 and
  runtime `git rev-parse HEAD`; a rebuild or commit changes the mode (a)
  manifest/output SHA while core payload bytes stay identical. The receipt
  records the exact code commit/binary.
- No blockers; A3 gate passes.

## Receipt inventory

- `identity.json` — baseline/commit/binary hashes, frozen inputs, mode (b)/(a)
  container/member hashes, implementation identity, format/decision notes.
- `parity.json` — 38 exact comparisons, depth/SEP probes, frozen payload parity,
  mode identity, operations/schema checks, 22-path no mutation, byte SXI2
  unchanged.
- `metrics.json` — build/query/operation/resume metrics and baselines.
- `refusals.json` — 33 refusal checks with commands/expected codes/log tails.
- `gate_summary.json` — compact PASS summary with host loadavg.
- `logs/` — raw build/query/byte-test logs.

## Emender A3 prototype acceptance (bound)

Emender reviewed/verified W78A/W78B receipt hashes (`bacfc83c…`, `cec7f737…`,
`5cf8f7a7…`, `625017ce…`; W78B inspected) and **accepted W78A/W78B as bounded
A3-first prototype acceptance only**. A10 is not authorized; subsequent A10
gate (mode b only, accepted A10 Tier1 sidecar streaming, frozen A10 Tier2
oracle, 22-path no mutation, <=8GB core/<=4h/<=32GiB peak per shard) requires
separate operator/SXGC authorization. `--emit-tier1`/`--refresh-tier1` remain
deferred; mode (a) A10 waits for streaming-shard redesign; 5 pre-existing
unrelated full-cargo-test failures remain baseline; no token-chi/100GB/Pile/
serving/scale/generation/task/host-adapter claim.

Machine binding: `emender_acceptance_a3.json`. Emender will report A10 gate
remains pending explicit operator authorization.
