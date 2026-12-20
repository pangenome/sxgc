# Architecture B token-space index design — W77 receipt and confirmation

- **Workstream:** Lane W77 (DESIGN-ONLY): SXGC design driver for an Architecture B
  token-order index built directly from an accepted Tier-1 tokenizer sidecar.
- **Status:** design-only, awaiting operator/Emender design confirmation. No
  prototype, no xsa source edit, no build, no runtime gate, no container/Tier-1/
  Tier-2 mutation, no push/merge.
- **Baseline:** SXGC main `c2a60a2da88d14d8971053b43a6665c599c375bb`
  (`docs: open W77 token-space index design lane`).

## Deliverables and hashes (this lane)

| Artifact | SHA-256 |
|---|---|
| `docs/architecture-b-token-index-design.md` | `1a99bb0514c1392e6ff68952a1f52a72fbdcc6de790fcef7f89eefe1bac53444` |
| `gates/receipts/architecture-b/token-index-design-w77/design_confirmation.json` (file) | `0e07a93285e3ae1119b343e34132252163b60566ca30e2279815511f1f99a94e` |
| `design_confirmation.json` `confirmation_sha256` (canonical JSON, field excluded, sorted keys, no spaces) | `1a6d5b4f76c39ff1af66098f9e7275cdb6d6062d1ca743d303efb5ba796848e7` |

No other file was created or modified in W77 (design/receipt only). No code,
test, gate script, or build artifact exists for this lane.

## Recommended design in one paragraph

One optional derived **token-space index container** (`XSTK1`, schema
`xsa-token-space-index-container-v1`, `.xstk`) built from an accepted Tier-1
tokenizer sidecar only (no tokenizer+corpus mode, no silent re-tokenization). Per
document-disjoint shard (greedy cap `2^30` symbols, frozen plan: A3 1 shard,
A10 3 shards) it materializes the forward virtual token sequence `S_s` (content
IDs 0..100277, one virtual `SEP=100278` after every document including empty
docs, one virtual `TERM=100279` at shard end), builds the token-order cyclic BWT
over `R_s = reverse(S_s)` with unique `TERM`, a 17-level wavelet matrix (512-bit
rank checkpoints), per-shard cumulative `C` table, SA samples at stride 64 in
shard-local `R_s` coordinates, and a 16-byte-per-doc 64-bit token-start table.
Exact `next-token`/`count`/`branch` answers use FM backward search on
`reverse(P)` and compare no byte occurrences: `O(d·log σ)` rank steps per shard
for the interval plus exact wavelet next-symbol histogram reporting, independent
of byte interval width `W` and support, at any depth (1..16 and beyond).
`--op query` explicitly enumerates occurrences (output-proportional) and maps
byte spans via Tier-1 boundary select/rank. Output is compatible with
`sxgc-arch-b-token-view-next-token-schema-v1` (identical field set/order for
contract fields; byte-path counters truthfully zero for the index source; index
counters journaled on stderr). **No token-χ member in v1 core**: exact histograms
do not need it, and A10 χ is `23,477,308,341 B` (~80% of frozen `29.33 GB`),
so the core artifact projects `~5.88 GB` at A10 (`~2.83 MB` A3) with projected
build `~0.3–0.6 h` vs frozen `3.71 h`; token-χ/token suffixient semantics are
defined and left to an explicit v2 amendment if a consumer requires fork
enumeration. Token-order LCP and suffix-link invariants and the token-order
suffixient/χ definitions are specified in the design.

## Input/identity and symbol policy (summary)

- Build input: accepted Tier-1 sidecar (`XST1M001`, A3 manifest `db74eee6…` or
  A10 manifest `15cf7a5c…`) only; `Tier1::open` fail-closed validation of
  manifest schema/checksum, tokenizer/config SHA-256, container/raw/m15/seps/
  meta bindings, explicit policy (`xsep_v1_flags1_last_partial_tail` vs
  `xpm1_pile_seps_meta_v1`, cross-policy substitution refused), token IDs
  0..100277 (stored SEP/TERM/out-of-range refused), doc table/token counts
  tiling and sum; no tokenizer invocation for tokenization.
- Container binds Tier-1 manifest SHA-256, tokenizer SHA-256, container/raw/
  m15/seps/meta/token-stream/docs/token-counts SHA-256, policy, symbol policy,
  counts, shard plan/`virtual_base`s; member SHA-256s + canonical receipts
  checksum; distinct magic/schema from SXI2; canonical byte container untouched.
- Symbols: `0 < … < 100277 < SEP(100278) < TERM(100279)`; SEP after every doc
  incl. empty; one TERM per document-disjoint shard/terminator unit
  (`terminator_count=shard_count`, `N_symbols = tokens + docs + shard_count`,
  matching frozen Tier-2 A3/A10; no global merged BWT/TERM); no EOS `100257`/PAD
  `100277` stripping; patterns content-only nonempty; no cross-doc structurally;
  next hist includes SEP never TERM; `raw_support == content_support + sep_count
  == sum(hist)`; exact full hist, no shortlist/sampling/enumeration fallback.

## Requirements matrix and frozen inputs

The machine-readable matrix (`requirements_matrix`, 15 rows R1–R15) and full
frozen hashes/baselines are in `design_confirmation.json`. All design
requirements are addressed; the three design-choice questions recorded as
explicit open questions are: token-χ v2 (Q1), index instrumentation/schema
(Q2), and internal-shard TERM convention (Q3). Frozen assets bound read-only:
Architecture B packet (`README.md 95c6e73d…`, `Tier1_sidecar_contract_v1.md
6f44f694…`, `Token_space_adapter_features_v1.md d9add896…`,
`A3_A10_sidecar_shape_boundary_policy_v1.md 50810ea1…`,
`Parity_eval_design_v1.md 98725411…`, canonical vectors `a6d67953…`,
`EMENDER_DELIVERABLES_RECEIPT.json e20aded3…`, `STATUS_ACCEPTANCE_V1.md
e18781a0…`, `STATUS_ACCEPTANCE_RECEIPT.json 52a5fdc0…`,
`STATUS_ACCEPTANCE_V2.md 215c4911…`, `STATUS_ACCEPTANCE_RECEIPT_V2.json
24886d42…`); Tier-2 pre-registration/receipts (`PREREG_TIER2_TOKEN_BWT_CHI_GATE
md 013fa905… / json af60cf89…`, G1 result `edf1a419…`, query eval result
`c56c4629…`, G2 `e990347e…`, G3 builder `7367a344…`, G3 storage amendment
`0b245ed3…`, G3 chi optimization `c09b6908…`, sidecar spec `3d2ec931…`);
accepted manifests/containers/token streams/vectors as listed in the design §1
and JSON; existing `emender_byte/tier1_sidecar_reader.py` SHA-256
`539cd9b6…` (read-only reference, not executed).

## Gate and budget plan (future lanes; not run in W77)

- **G0 (W77):** this design confirmation; no prototype/build before approval.
- **G1:** synthetic token-order brute-force fixtures (empty/adjacent-empty docs,
  EOS/PAD ordinary, duplicate docs, cross-doc no-match, multi-shard
  `virtual_base`, FORCED-per-shard but FORK-globally, L>1 locate, refusals).
- **G2 (A3 first):** accepted 19 A3 report patterns + 11 canonical vectors +
  framing probe `[218]` (+ optional predeclared A3 depth 1..16 sample), 5
  refusals + token-index refusals; exact status/support/content_support/
  sep_count/full histogram/no TERM/accounting vs frozen oracle; compare A3
  wavelet/SA-sample payload hashes (`d6edc043…`, `f6080ef7…`) where applicable;
  22-path no-mutation stat snapshot (`changed_paths: []`); stop on mismatch.
- **G3 (A10):** accepted 42-pattern A10 oracle + predeclared depth 1..16 sample
  (39) + predeclared shallow-wide patterns (e.g. token id `0`, byte width
  `2,851,843`) + SEP/doc-boundary probes + refusals; exact aggregate parity;
  compare per-shard wavelet/SA hashes where same shard plan; no mutation.
- **G4:** optional-layer go/no-go by operator/Emender; no automatic G4/100 GB/
  Pile/serving/scale/generation/task/adapter claim.

Frozen baselines recorded in JSON: A3 `8,723,133 B / χ 210,352 / 31.8 s`
(compiled builder `0.30 s`); A10 3 shards, `N=2,455,979,821`,
`tokens=2,454,373,233`, `docs=1,606,585`, `χ=733,665,882`,
`storage=29,329,448,530 B`, build `3.71 h` (2.2474+1.2939+0.1695 h, shards
sequential, 16 threads/shard), peak `23.19 GiB/shard`; frozen A10 gates target
`26,033,386,103 B` / hard `84,443,495,226 B`, time `4 h / 12 h`, RAM `32 GiB/
shard` & `512 GiB` total; the measured Tier-2 total exceeds target by
`3,296,062,427 B (+12.66%)` under the accepted G3 storage-target exception
(hard bound unchanged). Query baselines: frozen Tier-2 lazy reader A3 mean
`1.21 ms`, A10 mean `2.33 ms`; W67 xsa byte view A10 startup `11.11 s`, cold
mean `1.957 s`, peak RSS `1.002 GB`, shallow-wide token id 0 width `2,851,843`.
Proposed xsa optional-layer envelope: **GO** if exact parity/refusals/no
mutation and measured A10 core `<= 8 GB`, build `<= 4 h`, peak `<= 32 GiB/
shard`, query latency recorded honestly; **conditional/amendment** if storage
between `8 GB` and hard or build between `4 h` and `12 h` (explicit amendment
like G3, never silent relaxation); **NO-GO** on correctness failure, hard bound
breach, `>12 h`, `>32 GiB/shard`/`>512 GiB`, or binding failure. Projections
for 100 GB (~58.8 GB core) and Pile (~769 GB core; ~3.84 TB with χ) are
clearly marked **NOT AUTHORIZED**.

## Explicit constraints/questions for Emender and the parent

1. **Token-χ/fork enumeration:** v1 core omits token-χ (A10 23.48 GB; exact
   histograms don't need it). Confirm whether any consumer requires per-shard
   token-χ or token suffixient positions; if yes, authorize v2 member/gate.
2. **Schema instrumentation:** confirm token-index `next-token` may emit the
   exact `sxgc-arch-b-token-view-next-token-schema-v1` field set/order with
   byte-path counters truthfully `0` and index counters journaled on stderr;
   any new JSONL field needs a schema version bump.
3. **TERM convention:** confirm one virtual `TERM=100279` per document-disjoint
   shard (terminator unit), `N=tokens+docs+shard_count`, no global merged BWT
   (matches frozen Tier-2 A3/A10); a different convention changes semantics.
4. **Build surface:** confirm distinct `xsa token-build` subcommand keeps
   canonical byte `xsa build`/SXI2 untouched and flags-free, or specify how
   the operator wants the token build reachable through `xsa build` without
   overloading SXI2 semantics.
5. **Input boundary:** confirm no tokenizer+corpus direct input / no silent
   re-tokenization; Tier-1 sidecar construction stays Emender-owned; no
   sidecar v2 claim.
6. **Shard plan parity:** confirm frozen greedy doc-disjoint `2^30` plan (A3 1,
   A10 3, exact `virtual_base`s) for payload-hash comparison.
7. **Span mapping/startup cost:** `--op query` requires `--tokenizer-sidecar`
   and re-validates Tier-1 fail-closed (~11 s A10); byte spans use Tier-1
   boundary select/rank, no tokenizer invocation. Confirm.
8. **Cost envelope:** confirm/accept the go/no-go envelope above or set
   thresholds before W78.
9. **Parent constraints:** W78+ stays isolated/no push-merge/no Tier-1-Tier-2-
   container-Emender edits/no G4-100 GB-Pile-serving-scale-generation-task
   claim/no prototype before design confirmation; frozen PREREG_TIER2 and
   Tier-2 assets stay read-only.

## Validation performed in W77

- Read-only inspection/hashing of SXGC docs/receipts/source and Emender
  read-only architecture-b/Tier-2 docs/manifests; no files outside this
  worktree were modified.
- Design consistency pass over §3–§5: A3/A10 counts and shard plan match frozen
  manifests; core projection `5,852,140,189` payload + `25,705,360` docs +
  `2,406,744` C tables = `5,880,252,293 B` (vs frozen `29,329,448,530 B`);
  A3 core projection `2,829,422 B` (vs frozen `8,723,133 B`).
- No code change, no `cargo` build/test, no runtime gate, no container/Tier-1/
  Tier-2 write. Only design/receipt files are committed on this worktree.

## Resulting acceptance shape

Implemented the W77 design driver: design document + design-confirmation receipt
with requirements matrix, frozen hashes/baselines, recommended format/algorithm,
gate/cost plan, projections, go/no-go criteria, and explicit Emender/parent
questions. Out of scope and intentionally absent: prototype, build, xsa edit,
runtime gate, Tier-1/Tier-2/container mutation, push/merge.
