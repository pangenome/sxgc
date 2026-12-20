# Architecture B token-space index design — W77/W77b receipt and confirmation

- **Workstream:** Lane W77 (DESIGN-ONLY) SXGC design driver for an Architecture
  B token-order index; **W77b (DESIGN-ONLY revision)** adds the operator's
  same-machine local pipeline constraint (modes (a)/(b), same-pass streaming,
  ownership, gates, refusals) and incorporates Emender's answers to W77
  Q1–Q9.
- **Status:** design-only, awaiting operator/Emender confirmation of the W77b
  revision. No prototype, no xsa source edit, no build, no runtime gate, no
  container/Tier-1/Tier-2 mutation, no Emender tree edit, no push/merge.
- **Baseline:** SXGC main `13222391bbe5e4a26f5c48eb9c88bb3dd89df72d`
  (`docs: record W77 token-space index design`); prior W77 baseline
  `c2a60a2da88d14d8971053b43a6665c599c375bb`.

## Deliverables and hashes

| Artifact | SHA-256 |
|---|---|
| `docs/architecture-b-token-index-design.md` (W77b revision) | `216ea93eff13d54a50fb1018eeed86026ed7e379b98615dc410c821e732f5c10` |
| `docs/architecture-b-token-index-design.md` (prior W77) | `1a99bb0514c1392e6ff68952a1f52a72fbdcc6de790fcef7f89eefe1bac53444` |
| `gates/receipts/architecture-b/token-index-design-w77/design_confirmation.json` (prior W77, file) | `0e07a93285e3ae1119b343e34132252163b60566ca30e2279815511f1f99a94e` |
| prior W77 `confirmation_sha256` (canonical JSON, field excluded) | `1a6d5b4f76c39ff1af66098f9e7275cdb6d6062d1ca743d303efb5ba796848e7` |
| `gates/receipts/architecture-b/token-index-design-w77/design_confirmation_local_pipeline.json` (W77b, file) | `5ec67693070bdfac32c1c3779781628d34108131fa6145fa21a6c0dd163544d0` |
| W77b `confirmation_sha256` (canonical JSON, field excluded) | `32a80daab935ee15660b2423cee9fd669ca71e30267303dd1f0ccb7ea70422f9` |

No source, test, gate script, build artifact, Tier-1/Tier-2 asset, container,
or Emender file was created or modified in W77/W77b.

### Prior W77 confirmation binding (verified)

`design_confirmation.json` is preserved unchanged and bound by W77b. Its
hash was recomputed read-only with the repository convention:

```python
json.dumps(obj_without_confirmation_sha256, sort_keys=True, separators=(',',':'))
```

SHA-256 of that canonical JSON equals the stored
`1a6d5b4f76c39ff1af66098f9e7275cdb6d6062d1ca743d303efb5ba796848e7` (verified
`true`), and the file SHA-256 equals
`0e07a93285e3ae1119b343e34132252163b60566ca30e2279815511f1f99a94e`. The W77b
`design_confirmation_local_pipeline.json` records this binding under
`prior_confirmation` with the same recomputed value.

## What changed in W77b (design revision)

1. **Operator constraint:** tokenizer/token-order build must be a
   same-machine local pipeline, not a sidecar/container shipped from
   elsewhere; xsa `token-build` runs on the node holding raw corpus and
   Tier-1 sidecar/tokenizer, streams locally into the token-order container,
   binds tokenizer/Tier-1/corpus hashes in the same pass, and may optionally
   emit/refresh Tier-1 artifacts locally. No cross-machine transfer dependency
   for the 10 GB/100 GB scale path.
2. **Mode (a) exact built-in tokenizer** (§2.6.2): single pinned built-in
   implementation; bit-identical tokenizer/config/tokenizer.json/vocab hashes
   and special-token policy; docs/SEP/TERM/no-cross; token-for-token
   validation against accepted local Tier-1 manifest/token stream/docs/
   boundaries (including per-doc counts, select/rank spans, content hashes,
   byte-roundtrip tiling) before publishing; named refusal on any mismatch;
   no silent re-tokenization; local artifacts and exactness checks defined.
3. **Mode (b) accepted locally built Tier-1 sidecar** (§2.6.3): read-only
   `Tier1::open` fail-closed consumption of a local sidecar; explicit
   Emender-owned read-only vs xsa/local operator-owned write boundary;
   optional explicit `--emit-tier1`/`--refresh-tier1` exact XST1M001 v1 files
   in an operator-owned local dir; no sidecar v2; no in-place mutation; no
   cross-machine transfer.
4. **Same-pass streaming pipeline** (§2.6.1, §2.6.4): local-node dataflow
   diagram; raw corpus -> local token stream -> token-order shard/SA/BWT/
   wavelet/FM build; tokenizer/Tier-1/container/raw/m15/seps/meta hashes bound
   in the same pass; no duplicate corpus/token-stream spool or cross-machine
   staging; bounded local scratch (~23.19 GiB/shard A10 observed; hard 32 GiB/
   shard, 512 GiB total), local journal/resume, atomic `.partial` publish;
   deterministic greedy document-disjoint `2^30` shard plan (A3 1, A10 3,
   virtual_bases `0 / 1,073,661,780 / 2,147,331,505`); local disk/space
   accounting table for A3/A10/100 GB; 100 GB/Pile NOT AUTHORIZED.
5. **Updated requirements matrix (R1–R21), CLI/API/input-selection modes,
   named refusal semantics, gates (G0–G4, both local modes, resource/cost),
   remaining questions, and scope boundaries.** Container revision adds
   `input_mode_id` (1=`tier1_sidecar_local`, 2=
   `builtin_tokenizer_local_validated_against_tier1`) and manifest local-
   pipeline/tokenizer identity provenance; no new members; canonical SXI2 and
   frozen Tier-1/Tier-2 remain untouched/read-only.
6. **Emender Q1–Q9 incorporated verbatim as resolved confirmed constraints**
   (see `emender_review.answers` and design §9.3); only two new questions
   remain (Q10, Q11 below).

## Recommended design in one paragraph

One optional derived **token-space index container** (`XSTK1`, schema
`xsa-token-space-index-container-v1`, `.xstk`) built by a **same-machine local
pipeline** from either (b) an accepted locally built Tier-1 sidecar or (a) xsa's
single pinned exact built-in tokenizer validated token-for-token against
accepted local Tier-1 (no silent re-tokenization, no sidecar/container shipped
from elsewhere, no cross-machine transfer dependency). Per document-disjoint
shard (greedy cap `2^30` symbols, frozen plan: A3 1 shard, A10 3 shards) it
materializes the forward virtual token sequence `S_s` (content IDs 0..100277,
one virtual `SEP=100278` after every document including empty docs, one virtual
`TERM=100279` at shard end), builds the token-order cyclic BWT over
`R_s = reverse(S_s)` with unique `TERM`, a 17-level wavelet matrix (512-bit
rank checkpoints), per-shard cumulative `C` table, SA samples at stride 64 in
shard-local `R_s` coordinates, and a 16-byte-per-doc 64-bit token-start table.
Exact `next-token`/`count`/`branch` answers use FM backward search on
`reverse(P)` and compare no byte occurrences: `O(d·log σ)` rank steps per shard
plus exact wavelet next-symbol histogram reporting, independent of byte
interval width `W` and support, at any depth. `--op query` enumerates
occurrences (output-proportional) and maps byte spans via Tier-1 boundary
select/rank. Output is compatible with
`sxgc-arch-b-token-view-next-token-schema-v1` (identical field set/order;
byte-path counters truthfully zero; index counters journaled on stderr). **No
token-χ member in v1 core** (Emender Q1 confirms no current consumer needs
it): projected A10 core `~5.88 GB` (`5,880,252,293 B`) vs frozen `29.33 GB`,
build projected `~0.3–0.6 h` vs frozen `3.71 h`. Same-pass local pipeline
binds tokenizer/Tier-1/container/raw/m15/seps/meta hashes and uses bounded
local scratch, local resume journal, atomic publish, and no duplicate corpus
spool or cross-machine staging.

## Local same-machine pipeline summary

- **Mode (a) `builtin_tokenizer_local_validated_against_tier1`:**
  `--input-mode builtin-tokenizer --tokenizer TOKENIZER_JSON
  --tokenizer-config CONFIG_JSON --validate-against-tier1 LOCAL_MANIFEST`.
  Exact bound tokenizer implementation/config/tokenizer.json/vocab hashes,
  `normalization=none`, `add_special_tokens=false`, byte-level tiling
  (`eos=100257`/`pad=100277` ordinary; `SEP=100278` after every doc incl.
  empty; one virtual `TERM=100279` per shard; no cross-doc; content-only
  patterns). Validates token-for-token against accepted local Tier-1
  manifest/token stream/docs/boundaries before publish; refuses by name on any
  mismatch (`TOKEN_INDEX_TOKENIZER_HASH_MISMATCH`, `_IMPL_MISMATCH`,
  `_POLICY_REFUSED`, `_MISMATCH`, `TOKEN_INDEX_TIER1_REFERENCE_REQUIRED`);
  no silent/fallback re-tokenization. Local artifacts: raw corpus, container/
  m15/seps/meta, tokenizer.json/config (vocab/merges/rules), pinned built-in
  implementation, accepted local Tier-1 reference.
- **Mode (b) `tier1_sidecar_local`:** `--input-mode tier1-sidecar
  --tokenizer-sidecar LOCAL_MANIFEST`. Reads the accepted local Tier-1
  sidecar read-only via `Tier1::open` fail-closed (manifest schema/magic/
  receipts checksum, tokenizer/config/vocab hash, container/raw/m15/seps/meta
  bindings, explicit A3/A10 policy, 17-bit stream/IDs, docs/token counts);
  tokenizer never invoked for tokenization.
- **Ownership boundary:** Emender owns the Tier-1 contract/schema/reference
  reader/accepted sidecars/receipts/Emender tree/canonical containers/Tier-2
  (read-only to xsa). xsa may write only `-o OUT.xstk`, local `-T` scratch and
  journal, and explicit local `--emit-tier1 DIR`/`--refresh-tier1 DIR` exact
  XST1M001 v1 files; refuses non-local paths, bound/Emender paths, in-place
  mutation, sidecar v2, and automatic emit/refresh. First prototype Tier-1
  creation remains Emender-owned by default.
- **Same-pass streaming/accounting/scale:** one local streaming pass per shard;
  no duplicate corpus/token-stream spool; bounded per-shard scratch
  (`~23.19 GiB/shard` A10 observed; hard `32 GiB/shard`, `512 GiB` total);
  local journal/resume only from verified scratch; atomic `.partial` publish;
  deterministic shard plan independent of `-j`. Local disk accounting: A10
  raw 10.00 GB + container 7.78 GB + Tier-1 ~6.58 GB + core output 5.88 GB +
  scratch ~23.19 GiB/shard; projected 100 GB raw ~100 GB + container ~77.8 GB
  + Tier-1 ~65.7 GB + core output ~58.8 GB + scratch <=~24 GiB/shard; no
  cross-machine transfer; 100 GB/Pile NOT AUTHORIZED.

## Emender answers to W77 Q1–Q9 (verbatim, now confirmed constraints)

Recorded verbatim in `design_confirmation_local_pipeline.json`
(`emender_review.answers` and `resolved_questions`) and design §9.3:

1. **Q1:** "No current Emender consumer requires per-shard token-chi or token
   suffixient positions; exact histogram/support/status/SEP sufficient; v1
   core may omit token-chi; later chi/fork needs separate v2 member/gate."
2. **Q2:** "Confirm token-index query emits exact
   `sxgc-arch-b-token-view-next-token-schema-v1` field set/order; byte-path
   counters truthfully 0; index counters journaled stderr; no schema bump;
   status/support/content/sep/vocab/hist semantics identical."
3. **Q3:** "Confirm one virtual TERM=100279 per document-disjoint shard;
   terminator_count=shard_count; N=tokens+docs+shard_count; no global merged
   TERM/BWT; SEP after every doc incl empty; SEP never redistributed; TERM
   never in content stream/pattern/hist."
4. **Q4:** "Accept distinct `xsa token-build` subcommand; byte `xsa build`/
   SXI2 untouched/flags-free; distinct container mode avoids overloading
   SXI2."
5. **Q5:** "Operator direction supersedes 'never tokenizer+corpus':
   `xsa token-build` must support same-machine local tokenizer input as well
   as accepted local Tier1 sidecar. Direct tokenizer mode must use an exact
   bound tokenizer implementation validated token-for-token against Tier1 on
   A3/A10, never silently retokenize, bind tokenizer/Tier1/corpus hashes,
   optionally emit/refresh Tier1 artifacts locally. Tier1 sidecar creation may
   remain Emender-owned for first prototype; no sidecar v2 expected/out of
   scope. Design revision must include same-machine local pipeline."
6. **Q6:** "Confirm frozen greedy document-disjoint 2^30 shard plan (A3 1;
   A10 3; exact virtual_bases) required for payload-hash/query parity; any
   other plan prior agreement."
7. **Q7:** "Confirm query revalidates bound Tier1 sidecar fail-closed at open
   (~11s A10; batch amortizes), byte spans via Tier1 boundary select/rank, no
   tokenizer invocation, no serving threshold."
8. **Q8:** "Accept go/no-go envelope exact A3/A10 parity, core A10 <=8GB
   storage/<=4h wall/<=32GiB peak RSS per shard, frozen hard bounds unchanged,
   explicit storage amendment if target exceeded, latency recorded honestly;
   no claim until parity/no-mutation/cost accepted."
9. **Q9:** "Confirm W78+ isolated; no Tier1/Tier2/container/Emender edits or
   frozen asset mutation; no G4/100GB/Pile/serving/scale/generation/task; no
   prototype/build before design confirmation; frozen PREREG_TIER2/Tier2
   assets read-only."

### Remaining (new) questions only

- **Q10 (Emender/operator):** Mode (a) built-in tokenizer implementation
  identity/hash rule: is a Rust-native built-in implementation acceptable if
  bit-identical on A3/A10 (plus gate refusals), or must it use a specific
  implementation/native binding (e.g. `tokenizers 0.22.2`) with its own hash?
- **Q11 (Emender/operator):** Are locally emitted/refreshed Tier-1 artifacts
  local-only until Emender receipts them, and may mode (a) at the projected
  100 GB path validate against a locally emitted Tier-1 after A3/A10 gate
  authorization or does it require a locally Emender-accepted sidecar?

No other open questions; Q1–Q9 are resolved constraints.

## Requirements matrix and frozen inputs

The machine-readable W77b matrix (`requirements_matrix`, 21 rows R1–R21) and
full frozen hashes/baselines are in `design_confirmation_local_pipeline.json`;
prior W77 matrix (15 rows) remains in `design_confirmation.json` (bound
unchanged). W77b statuses: R3/*Q3*, R5/*Q1*, R6/*Q6*, R7/*Q4*, R8/*Q2+Q7*,
R10/R12/*Q9*, R11/R20/*Q8* confirmed; R16 pending Q10/Q11, R17 pending Q11;
all design requirements addressed. Frozen assets bound read-only:
Architecture B packet (`README.md 95c6e73d…`, `Tier1_sidecar_contract_v1.md
6f44f694…`, `Token_space_adapter_features_v1.md d9add896…`,
`A3_A10_sidecar_shape_boundary_policy_v1.md 50810ea1…`,
`Parity_eval_design_v1.md 98725411…`, canonical vectors `a6d67953…`,
`EMENDER_DELIVERABLES_RECEIPT.json e20aded3…`, `STATUS_ACCEPTANCE_V1.md
e18781a0…`, `STATUS_ACCEPTANCE_RECEIPT.json 52a5fdc0…`,
`STATUS_ACCEPTANCE_V2.md 215c4911…`, `STATUS_ACCEPTANCE_RECEIPT_V2.json
24886d42…`, `SPEC_TOKENIZER_SIDECAR_TIER1.md 3d2ec931…`); Tier-2
pre-registration/receipts (`PREREG_TIER2_TOKEN_BWT_CHI_GATE md 013fa905… /
json af60cf89…`, G1 result `edf1a419…`, query eval result `c56c4629…`, G2
`e990347e…`, G3 builder `7367a344…`, G3 storage amendment `0b245ed3…`, G3
chi optimization `c09b6908…`); accepted manifests/containers/token
streams/vectors as listed in the design §1 and JSONs; existing
`emender_byte/tier1_sidecar_reader.py` SHA-256 `539cd9b6…` (read-only
reference, not executed). Prior W77 confirmation bound:
`0e07a932…` file / `1a6d5b4f…` canonical.

## Gate and budget plan (future lanes; not run in W77/W77b)

- **G0 (W77/W77b):** revised design confirmation; no prototype/build before
  approval.
- **G1:** synthetic token-order brute-force fixtures (empty/adjacent-empty
  docs, EOS/PAD ordinary, duplicate docs, cross-doc no-match, multi-shard
  `virtual_base`, FORCED-per-shard but FORK-globally, L>1 locate, refusals)
  plus local-pipeline fixtures (mode (b) local sidecar; mode (a) fixture
  tokenizer exact + hash/impl/policy/token/count/boundary/content mismatches;
  ambiguous/nonlocal/missing mode; optional emit/refresh roundtrip and
  path/ownership/refresh-mismatch refusals; deterministic plan/`-j`
  invariance).
- **G2 (A3 first):** accepted 19 A3 report patterns + 11 canonical vectors +
  framing probe `[218]` (+ optional predeclared A3 depth 1..16 sample), 5
  refusals + token-index + local-pipeline refusal matrix; run **both local
  modes**: mode (b) accepted local A3 Tier-1; mode (a) exact built-in
  tokenizer validated token-for-token against accepted local A3 Tier-1;
  assert equal core payload hashes and exact status/support/content_support/
  sep_count/full histogram/no TERM/accounting vs frozen oracle; compare A3
  wavelet/SA-sample payload hashes (`d6edc043…`, `f6080ef7…`) where
  applicable; optional emit assertions vs accepted A3 files; 22-path
  no-mutation stat snapshot (`changed_paths: []`); no Emender/bound path
  writes; stop on mismatch.
- **G3 (A10):** accepted 42-pattern A10 oracle + predeclared depth 1..16
  sample (39) + predeclared shallow-wide patterns + SEP/doc-boundary probes +
  refusals; run both local modes; exact aggregate parity; equal core payloads;
  equal per-shard wavelet/SA hashes where same shard plan; local disk/scratch/
  tokenization cost; no cross-machine staging; no mutation.
- **G4:** optional-layer go/no-go by operator/Emender; no automatic G4/100 GB/
  Pile/serving/scale/generation/task/adapter claim.

Frozen baselines recorded in JSON: A3 `8,723,133 B / χ 210,352 / 31.8 s`
(compiled builder `0.30 s`); A10 3 shards, `N=2,455,979,821`,
`tokens=2,454,373,233`, `docs=1,606,585`, `χ=733,665,882`,
`storage=29,329,448,530 B`, build `3.71 h` (2.2474+1.2939+0.1695 h, shards
sequential, 16 threads/shard), peak `23.19 GiB/shard`; frozen A10 gates target
`26,033,386,103 B` / hard `84,443,495,226 B`, time `4 h / 12 h`, RAM `32 GiB/
shard` & `512 GiB` total; measured Tier-2 total exceeds target by
`3,296,062,427 B (+12.66%)` under the accepted G3 storage-target exception
(hard bound unchanged). Query baselines: frozen Tier-2 lazy reader A3 mean
`1.21 ms`, A10 mean `2.33 ms`; W67 xsa byte view A10 startup `11.11 s`, cold
mean `1.957 s`, peak RSS `1.002 GB`, shallow-wide token id 0 width `2,851,843`.
Proposed xsa optional-layer envelope (Q8 accepted): **GO** if exact
parity/refusals/no-mutation in both local modes and measured A10 core
`<= 8 GB`, build `<= 4 h`, peak `<= 32 GiB/shard`, query latency recorded
honestly; **conditional/amendment** if storage between `8 GB` and hard or
build between `4 h` and `12 h` (explicit amendment like G3, never silent
relaxation); **NO-GO** on correctness failure, hard bound breach, `>12 h`,
`>32 GiB/shard`/`>512 GiB`, local pipeline/cross-machine/ownership failure, or
binding failure. Projections for 100 GB (~58.8 GB core; local disk table in
design §8.4) and Pile (~769 GB core; ~3.84 TB with χ) are clearly marked
**NOT AUTHORIZED**.

## Explicit constraints/questions for Emender and the parent

1. **Local pipeline/modes (Q5 confirmed, supersedes W77):** xsa
   `token-build` supports same-machine mode (a) exact built-in tokenizer
   validated against accepted Tier-1 and mode (b) accepted local Tier-1
   sidecar; no sidecar/container shipped from elsewhere; no cross-machine
   transfer dependency for 10 GB/100 GB.
2. **Remaining Q10:** mode (a) built-in tokenizer implementation identity/hash
   rule (Rust-native vs specific implementation/native binding).
3. **Remaining Q11:** authority/acceptance of locally emitted/refreshed Tier-1
   artifacts and mode (a) 100 GB validation reference.
4. **First prototype default (Q5):** Emender-owned Tier-1 sidecar creation
   remains default; optional local emit/refresh is explicit, local-only,
   exact XST1M001 v1, no sidecar v2, no Emender acceptance claim.
5. **GO/NO-GO envelope (Q8 accepted):** both local modes must satisfy exact
   A3/A10 parity, core A10 `<= 8 GB`/`<= 4 h`/`<= 32 GiB/shard`, frozen hard
   bounds, explicit storage amendment if target exceeded, honest latency.
6. **Scope (Q9 confirmed):** W78+ isolated; no push/merge; no
   Tier1/Tier2/container/Emender edits or frozen asset mutation; no
   G4/100 GB/Pile/serving/scale/generation/task claim; no prototype/build
   before design confirmation; frozen PREREG_TIER2/Tier2 read-only.
7. **Canonical byte SXI2/Query contract (Q2/Q4/Q7 confirmed):** byte
   `xsa build`/SXI2 untouched/flags-free; exact v1 schema output no bump;
   query revalidates Tier-1 fail-closed (~11 s A10), spans via Tier-1
   boundary select/rank, no tokenizer invocation.

## Validation performed in W77b

- Read-only inspection/hash of SXGC docs/receipts/source and Emender
  read-only Architecture B/Tier-2 docs/manifests; no files outside this
  worktree were modified.
- Prior confirmation canonical hash verification: recomputed
  `1a6d5b4f76c39ff1af66098f9e7275cdb6d6062d1ca743d303efb5ba796848e7` matches
  stored `confirmation_sha256`; file SHA-256 `0e07a932…` unchanged.
- W77b canonical hash verification: `design_confirmation_local_pipeline.json`
  file SHA-256 `5ec67693…`; canonical recomputation over JSON without
  `confirmation_sha256` (sorted keys, `separators=(',',':')`) equals stored
  `32a80daab935ee15660b2423cee9fd669ca71e30267303dd1f0ccb7ea70422f9`.
- Design consistency pass: local-node dataflow diagram, mode (a)
  identity/validation/refusal and mode (b) ownership/emit/refresh coverage;
  deterministic shard plan and local disk/scratch numbers from frozen A3/A10
  baselines; no changes to canonical SXI2 or frozen Tier-1/Tier-2.
- No code change, no `cargo` build/test, no runtime gate, no container/
  Tier-1/Tier-2 write. Only design/receipt files are committed on this
  worktree.

## Resulting acceptance shape

Implemented the W77b design revision: updated design document plus W77b
machine-readable confirmation with requirements matrix R1–R21, local pipeline
modes (a)/(b), dataflow, ownership, refusals, gates/cost, Emender Q1–Q9
verbatim resolved constraints, remaining Q10/Q11, and prior confirmation hash
binding; README updated with new hashes and canonical verification. Out of
scope and intentionally absent: prototype, build, xsa edit, runtime gate,
Tier-1/Tier-2/container mutation, push/merge.

## W77c addendum — Q10/Q11 resolved (design-only)

Emender confirmed W77b and answered Q10 (implementation identity/hash rule)
and Q11 (local Tier-1 artifact acceptance). See
`design_confirmation_w77c_addendum.json` and
`docs/architecture-b-token-index-design-w77c-addendum.md`. No prototype/build
or xsa edit authorized; W77b verified artifact hashes remain unchanged.
