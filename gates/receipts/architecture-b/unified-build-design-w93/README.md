# Architecture B / unified single-build architecture — W93 design receipt

- **Workstream:** Lane W93 (DESIGN-ONLY) — unified single-build codebase
  architecture for the byte PFP build (`xsa build` → canonical `SXI2 v10`) and
  the Architecture B token-order index (`xsa token-build` → optional derived
  `XSTK1 v1`).
- **Status:** design-only, pending operator/parent confirmation. No prototype,
  no `xsa` source edit, no build, no runtime gate, no container/Tier-1/Tier-2
  mutation, no Emender tree edit, no push/merge.
- **Baseline:** SXGC main `af03b0c9516379a39cd1e35906e6055ba4384cd2`
  (`docs: dispatch W93 unified architecture and W94 inline rank-event
  producer`). Isolated worktree; one writer.
- **Operator concern answered:** the token index must not be a second
  semi-independent build path with separate optimizations; one codebase and
  one build approach (early front-end → byte or tokenized tape → shared code).

## Deliverables and hashes

| Artifact | SHA-256 |
|---|---|
| `docs/unified-build-architecture.md` (design document) | `9700ac3a7b8e9386831646e8c4972c0b6312f1abb4bf04906ee6f11a1a9da9d5` |
| `gates/receipts/architecture-b/unified-build-design-w93/requirements_matrix.json` | `3754b5adf0a3acd0645b3913e9267b8408ce4184e749f9bb16d137c1aa1d527a` |
| `gates/receipts/architecture-b/unified-build-design-w93/design_confirmation.json` (file) | `acb882403ff32158595ce226f0c26a54a33e7c364c33d6703c2d08e4362a0790` |
| `design_confirmation.json` canonical `confirmation_sha256` (field excluded) | `465f63dc6e02282cffaa20f5722184776c646cdb96f0291c53ea96591f67bd16` |
| `gates/receipts/architecture-b/unified-build-design-w93/README.md` (this file) | recorded in commit; not self-referential |

No source, test, gate script, build artifact, Tier-1/Tier-2 asset, container,
or Emender file was created or modified in W93. Only the four files above were
added on this worktree.

### Confirmation hash verification

`design_confirmation.json` follows the repository convention used by W77/W77b:
SHA-256 of canonical JSON with the `confirmation_sha256` field excluded
(`json.dumps(obj, sort_keys=True, separators=(',',':'))`, UTF-8). Recompute:

```python
import json, hashlib
d = json.load(open("gates/receipts/architecture-b/unified-build-design-w93/design_confirmation.json"))
want = d.pop("confirmation_sha256")
got = hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
assert got == want == "465f63dc6e02282cffaa20f5722184776c646cdb96f0291c53ea96591f67bd16"
```

The same convention was verified against the prior W77/W77b confirmations
(`1a6d5b4f…`, `32a80dab…`) before binding.

## Design in one paragraph

Keep **one `xsa` codebase, one binary, and one shared build framework**, with
**two narrow ordering kernels** whose order math is provably different. The
early front-end yields either a byte corpus tape (raw bytes + `m15`/XSEP/XPM1
policy) or a tokenized tape (17-bit token IDs from an accepted Tier-1 sidecar
or the pinned builtin tokenizer validated token-for-token against Tier-1), then
the same framework owns `BuildPlan`/input contract/`SymbolTape`/`DocumentTable`/
SEP-TERM policy, sharding/geometry envelope, credits/scratch/journal/resume,
atomic no-replace publish, IO/mmap/page cache, hashing/identity, refusal
registry, worker pools, and the token-view query schema/CLI layer. Only the
byte PFP/Route/Emit construction kernel (`SXI2 v10` artifact, byte query) and
the token SA-IS/BWT/wavelet/FM kernel (`XSTK1 v1` artifact, token query) are
separate. Artifacts stay distinct and the token index stays an optional derived
per-tokenizer layer. A radical single generic suffix/range/chi engine was
analyzed and rejected for this scope (high pin/complexity/risk for little shared
hot code); the recommendation is shared framework + two kernels.

## 1) What cannot be identical (design §3)

- **Different mathematical orders.** Byte/PFP order is lexicographic order over
  byte strings through an overlapping prefix-free parse (dictionary/phrase
  ranking, range decomposition, Route/Emit rows, m1 byte-run BWT/chi). Token
  order is lexicographic suffix order over reversed 17-bit token sequences
  per document-disjoint shard with structural `SEP`/`TERM`, wavelet FM index
  and exact token histograms. Different sequences, alphabets, boundary models,
  and query objects.
- **Different artifacts.** Canonical `SXI2 v10` (shared immutable) vs optional
  derived `XSTK1 v1` (per-tokenizer, bound to one Tier-1/tokenizer/container/
  raw triple). Never an SXI2 member, never replacing SXI2.
- **Minimal `OrderKernel` interface.** `plan`, `build_unit`, `verify_unit`,
  `pack`, `open_query` over shared `BuildPlan`, `SymbolTape`, `DocumentTable`,
  `SepTermPolicy`, `BuildCtx`, `MemberReceipt`/`ArtifactReceipt`/`AtomicTarget`,
  `PatternQuery`. CLI/preflight/scratch/journal/credits/hash/identity/publish/
  workers/refusals/query-record are deliberately not in the interface. The seam
  is an ownership/contract boundary; the byte kernel may keep driving its
  bundled native helper sessions, and the token kernel may run in-process.

## 2) What must be unified (design §4)

One implementation each of: `BuildPlan`/`InputIR`/`SymbolTape`/`DocumentTable`/
SEP-TERM policy; Tier-1/tokenizer validation/front-end modes (a)/(b); sharding/
geometry envelope; credits/disk preflight; scratch/lock/partial staging;
journal/resume/foreign-plan/corrupt-rebuild; atomic publish; IO/mmap/page
cache; hash/canonical JSON/identity/pre-post check; refusal registry; bounded
worker pool (`-j` scheduling-only); query schema/CLI/accounting/budgets/repeat/
stderr; one binary/codebase and orchestrator; no duplicate token-build
container/query/pipeline plumbing and no separate optimization track; optional
derived token index as a distinct artifact.

## Current duplication audit (design §2, baseline `af03b0c9`)

Concrete duplicated shared concerns found (file:line evidence in the design
document and JSON):

- File SHA-256: 6+ implementations across `range_native.rs`, `range_fragment.rs`,
  `build_pfp.rs`, `chain.rs`, `token_build.rs`, `token_tokenizer.rs`,
  `token_index.rs` with four return shapes.
- Hex/bytes SHA-256 and canonical JSON: duplicated in `token_tokenizer.rs`,
  `tier1.rs`, `token_index.rs`, `token_view.rs`.
- Atomic write: `token_build.rs` `atomic_write_file` vs `range_native.rs`/
  `range_fragment.rs` `write_atomic` vs `build_pfp.rs` staged publish.
- Journal/resume: token `append_journal`/`parse_journal`/`resume_candidates` vs
  range-fragment/range-native/build_pfp/chain/recovery state machines.
- Scratch: token `Scratch` has no lock, credit or disk preflight and does not
  use `scratchgov.rs` (byte-only today); byte has `scratch_dir`/`lock_scratch`.
- Bound-input identity/pre-post: token `identity_tuple` + full second
  `open_tier1` vs `VerifiedInputs`/`input_identity`/receipt hashes.
- Sys diag (`proc_status_kb` duplicated in `token_build.rs` and
  `token_view.rs`), CLI helper (`next_arg`), worker pools (byte orchestrators
  vs ad-hoc rayon usage vs single-threaded token build), geometry types (no
  shared `BuildPlan`), refusal codes (scattered literals, no registry).
- Already shared/correctly distinct: one binary/dispatch, `tier1.rs`,
  `docstarts.rs`, token-view v1 schema/emitter, SXI2↔XSTK1 mutual format
  refusal, and the two distinct construction kernels.

## Proposed module map (design §5)

- `framework/*`: one shared orchestrator + input/tape/geometry/scratch/journal/
  publish/hash/refuse/workers/io/diag/query modules. Depends on no kernel.
- `kernel/byte/*`: existing byte kernel (`build_pfp`, `range_native`,
  `range_fragment`, `chain`, SXI2 format/query, and `xsa/runtime/*` C++ stages
  untouched). Never imports the token kernel.
- `kernel/token/*`: `TokenOrderKernel` adapter from `token_sa`, `token_index`,
  `token_build` kernel steps, `token_tokenizer` (mode a), `token_view` token
  source. Never imports the byte kernel (except the documented token-view
  `--container` product dispatch).
- `shared/*`: `tier1.rs`, `docstarts.rs`, `identity.rs`, `recovery.rs`,
  `scratchgov.rs`; existing query/corpus/name/session modules unchanged.

`xsa build` and `xsa token-build` remain thin product adapters over
`framework::run` (W77 Q4 compatible), producing `SXI2 v10` and `XSTK1 v1`
respectively; `xsa token-view` dispatches `--container` or `--token-index`
through the shared query layer.

## 3) Radical alternative review (design §6)

- **Option A (recommended, D1):** shared framework + two narrow kernels.
  Moderate cost, low-to-moderate complexity, low pin risk (byte kernel
  untouched until a narrow adapter stage), clear optimization isolation.
- **Option B (rejected for now):** one generic suffix/range/chi engine over
  both. Would still need two sequence/transition models, two artifact layouts
  and two query models as branches; high pin risk to accepted byte and token
  references; more complexity, worse isolation, multi-month re-gating for no
  A3/A10-scale gain. A future authorized token scale path may reuse bounded
  shared construction patterns (W77 §4.2 option F), but order/artifact/query
  kernels stay distinct.

## Migration/refactor stages preserving exact pins (design §7)

- **P0 (W93):** design only.
- **P1 — shared utility extraction (token-first, passive):** create shared
  hash/diag/refuse/publish/scratch/journal/workers; re-point token modules;
  remove token duplicates; byte untouched.
- **P2 — shared query layer (token-view v1, passive):** one validator, JSONL v1
  emitter/accounting/repeat/budget/limit/stderr; both query kernels fill shared
  `TokenStats`; byte query surfaces unchanged.
- **P3 — `OrderKernel` seam + `TokenOrderKernel` adapter:** token kernel
  adapted under the interface; `xsa token-build` becomes a thin adapter; same
  refusals/pins.
- **P4 — byte orchestration adapter (narrow, last, highest caution):** point
  byte outer orchestration at shared primitives and optionally `framework::run`
  while `ByteOrderKernel` drives existing helper sessions. Do not rewrite
  `xsa/runtime/*`, Route/Emit, m1, or SXI2 v10 layout; split into small
  sub-steps.
- **P5 — optional token improvements inside the shared framework:** wire `-j`
  to shared workers with invariance; mode (a) streaming-shard redesign (W78A
  residual); deferred `--emit-tier1`/`--refresh-tier1` only if authorized.

Pinned references for every stage: byte A3 canonical container
`253a4e9f0f4287c867a97dbd43d2c0acffd95d94d1aa6bcaaa45474bea808b1b` (3,504,368 B,
v10 flags 825) + existing byte tests + any explicitly authorized accepted byte
product pins; token A3 mode (b) `7461284b…` (2,834,128 B), mode (a) `b855ba7a…`
(2,836,640 B), core members identical across modes, XSTW1/XSTS1 payload parity,
38/38 parity, 33/33 refusals, resume/-j invariance, schema freeze; 22-path
no-mutation snapshot. No 10 GB/100 GB re-run is authorized by W93.

## Guards preventing divergence and optimize-once policy (design §8, §9)

Guards: duplicate-primitive allowlist (must shrink), single-binary/single-
builder, cross-import boundary, byte/token exact pin gates, query schema
freeze, refusal registry coverage, artifact-type separation, determinism/`-j`
invariance, no-mutation snapshot.

Optimize once: framework-level improvements (page cache, fd cache, worker
scheduling, credits/spill, journal/resume, verified-input hash reuse,
merge-tree/FD windows, publish, diag) are implemented once and inherited by
both kernels. Kernel-level improvements stay inside that kernel under the
interface. There is no separate token optimization track. W94 (inline
rank-ordered PFP event producer for the W87 fold) is classified as a byte-kernel
optimization, not a token or shared-framework change.

## Explicit decisions (design §10)

| ID | Decision |
|---|---|
| D1 | Shared framework + two narrow kernels; reject generic suffix/range/chi engine now. |
| D2 | One `xsa` binary; `xsa build`/`xsa token-build` are thin adapters over one shared orchestrator; flags-free byte routes/CLI unchanged; no alternate builder/flag. |
| D3 | Distinct artifacts: canonical `SXI2 v10` bytes; optional derived `XSTK1 v1` token index per tokenizer/Tier-1/container. |
| D4 | Minimal `OrderKernel` interface; all orchestration/IO/publish/hash/scratch/journal/credits/workers/refusals/query-record shared. |
| D5 | Migration token-first passive extraction; byte orchestration adapter last and narrow; byte C++ runtime and SXI2 writer/reader untouched. |
| D6 | Optimizations apply once (framework-wide or inside one kernel); no token-only plumbing fork/track; W94 is byte-kernel. |
| D7 | W93 is design-only; only this design doc and W93 receipt files; no code/build/gate/asset mutation. |

## Open questions (design §11)

| ID | Question | Recommendation | Blocks |
|---|---|---|---|
| OQ1 | Accept module names/paths (`framework/*`, `kernel/byte`, `kernel/token`) and `OrderKernel` trait shape? | Use as target; finalize names in P1/P3 design. | P1/P3 |
| OQ2 | Which exact byte pins gate the P4 byte orchestration adapter (A3 only or 100 MB/1 GB/10 GB too)? | A3 + existing byte tests first; 10 GB/100 GB need separate authorization; W93 authorizes none. | P4 |
| OQ3 | Share SXI2 format helpers or keep SXI2 writer/reader untouched and share only proven byte-identical helpers? | Keep SXI2 untouched initially. | P4 |
| OQ4 | Should `token-build` adopt `identity::Launch::check`/provenance checks (currently absent)? | Explicit decision; it adds a refusal path. | P1/P3 |
| OQ5 | Deferred `--emit-tier1`/`--refresh-tier1` and mode (a) streaming redesign in same lane or separate? | Authorize separately; not needed for deduplication. | P5 |
| OQ6 | Wire token-build `-j` to shared worker pool; in-process parallel SA/wavelet acceptable? | Yes, scheduling-only with invariance gate, after seam. | P3/P5 |
| OQ7 | Confirm refusal registry only centralizes existing codes, no renames/additions without approval. | Yes; existing code strings byte-identical. | P1 |
| OQ8 | Does refactor need new Emender acceptance or internal sxgc confirmation with existing W77/W78 acceptances unchanged? | Internal sxgc design confirmation; existing acceptances unchanged. | all later |
| OQ9 | Confirm W93 does not authorize A10/10 GB/100 GB/Pile, new flags, token-chi, sidecar v2, or production edits. | Confirmed as design §0. | — |

## Bound inputs (read-only; full hashes in `design_confirmation.json`)

- Architecture B design/addendum docs: `architecture-b-token-index-design.md`
  `216ea93e…`, `architecture-b-token-index-design-w77c-addendum.md`
  `916ca2e8…`, `architecture-b-token-view-design.md` `8f3e585f…`.
- W77/W77b/W77c receipts (`design_confirmation_local_pipeline.json` `5ec67693…`
  canonical `32a80dab…`; W77 `design_confirmation.json` `0e07a932…` canonical
  `1a6d5b4f…`), W78A (`gate_summary.json` `625017ce…`,
  `emender_acceptance_a3.json` `01cc4cc4…`), W78B (`gate_summary.json`
  `fa8e9efb…`, `implementation_identity.json` `54a18a8b…`), W67
  `design_confirmation_w67.json` `0528ce59…`.
- Byte docs/receipts: `docs/build-pfp.md` `b5bf0b6e…`, `docs/range-fragment.md`
  `bb8e7a3b…`, `docs/pfp-component-inventory.md` `0832ad49…`,
  `docs/remaining-work-plan.md` `33e02d08…`, W82/W83/W87/W89/W90/W91 README
  hashes recorded in the JSON.
- Source files audited (read-only, hashes/line counts in JSON):
  `xsa/src/{token_build,token_index,token_sa,token_tokenizer,token_view,build,
  build_pfp,range_native,range_fragment,qlite,sxi,sxi2,tier1,plan,scratchgov,
  identity,recovery,main,docstarts}.rs` and the `xsa/runtime` layout.

## Validation performed in W93

- Read-only inspection/line-count/hash of SXGC docs, receipts, and source at
  baseline `af03b0c9`; no production/source/build/asset file changed.
- Duplication audit verified by grep of helper definitions and line locations
  (design §2.3; JSON `duplication_audit`).
- Prior W77/W77b confirmation canonical-hash convention reproduced exactly
  (`json.dumps(..., sort_keys=True, separators=(',',':'))` → SHA-256 matches
  stored `1a6d5b4f…` and `32a80dab…`).
- W93 confirmation self-check: recomputed canonical hash equals stored
  `465f63dc6e02282cffaa20f5722184776c646cdb96f0291c53ea96591f67bd16`.
- Scope check: `git status`/diff shows only the W93 design document and W93
  receipt files; no `cargo` build/test, no runtime gate, no container/Tier-1/
  Tier-2/Emender write, no push/merge.

## Resulting acceptance shape

Implemented the W93 design deliverable: `docs/unified-build-architecture.md`
plus `gates/receipts/architecture-b/unified-build-design-w93/{README.md,
design_confirmation.json,requirements_matrix.json}` with the cannot-be-identical
analysis, minimal `OrderKernel` interface, required unification list, baseline
duplication audit, module/ownership map, radical-alternative comparison,
migration stages preserving byte/token A3 pins, divergence guards, optimize-once
policy, explicit decisions, open questions, and bound input/source hashes. Out
of scope and intentionally absent: prototype, build, `xsa` source edit, runtime
gate, Tier-1/Tier-2/container/Emender mutation, A10/100 GB/Pile claim, push/
merge.
