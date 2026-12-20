# W99 — path-unification audit, exception register, and generic symbol-engine feasibility

- **Workstream:** Lane W99 (DESIGN + BOUNDED AUDIT) — enforce the operator law
  of one build code path after the symbol-alphabet front-end.
- **Status:** design-only + read-only audit, pending operator decisions. No
  product-source edit, no `xsa` build, no runtime/product gate run, no
  A10/10 GB/100 GB/Pile run, no Emender/Tier-1/Tier-2/container mutation, no
  push/merge. Isolated worktree; one writer.
- **Baseline:** SXGC main `fbf8e876` (`docs: enforce single symbol-alphabet
  build path and open W99 path-unification audit`).
- **Operator law:** after the alphabet front-end there must be exactly one
  build code path; the only orthogonal input element may be the symbol
  alphabet (plus clearly justified, self-contained edge adapters). No hacky
  alphabet-size thresholds, alternate ordering algorithms, scale-based build
  systems, or hidden fallbacks. Every exception must be named and approved in
  review/acceptance.

## Deliverables and hashes

| Artifact | SHA-256 | Role |
|---|---|---|
| `docs/symbol-tape-path-unification.md` | `9b983e71da270c33901dc34f0ad382a649ca9b9a15e2aba5406aac868db19800` | design + bounded audit |
| `gates/receipts/architecture-b/path-unification-w99/exception_register.json` | `e4d488fafddf42e3019f809158ab57afa6ea3af82241818447d07a4c2d77b3ed` | full 37-entry exception register |
| `gates/receipts/architecture-b/path-unification-w99/requirements_matrix.json` | `9072ac96af6d16ec8984c7eaf36b5bde037e6787d325939a0da39405c646a5fd` | R1–R15 requirement-to-evidence matrix |
| `gates/receipts/architecture-b/path-unification-w99/guard_report.json` | `f3b6071d5284c37a30b00ef8d8791372d3581d82f31b0e44c09cd52c81e3404a` | baseline static guard scan |
| `gates/receipts/architecture-b/path-unification-w99/design_confirmation.json` (file) | `74ef28bed1be458a8f34750c95245debcb62166ff5cc04da0389481edb3210b6` | machine-readable confirmation |
| `design_confirmation.json` canonical `confirmation_sha256` (field excluded) | `8fd9efe8b3e4cdd2514a958f99f7019de409393fb8b99fae17b1545b119bec30` | canonical confirmation hash |
| `gates/path_unification_guard.py` | `412c9984960b36d16b10e251e56517165e9bd4e54b5903c0bc56da386b47d6a5` | bounded lab-only guard/validator prototype |
| `lean/SymbolTapePath.lean` | `f733e6c9eff66f9610cc62697076d359154efd17f1f05e557a9ccf257d1c9114` | core alphabet-order invariant (compiled) |
| `gates/receipts/architecture-b/path-unification-w99/README.md` | recorded in commit; not self-referential | this receipt |

No `xsa/src`, `xsa/runtime`, container, Tier-1/Tier-2, or Emender file was
modified. Only the W99 docs/receipt files, the lab guard prototype, and the
core Lean invariant were added.

### Confirmation hash verification

`design_confirmation.json` follows the repository convention (same as
W77/W93): SHA-256 of canonical JSON with the `confirmation_sha256` field
excluded (`json.dumps(obj, sort_keys=True, separators=(',',':'))`, UTF-8).

```python
import json, hashlib
d = json.load(open("gates/receipts/architecture-b/path-unification-w99/design_confirmation.json"))
want = d.pop("confirmation_sha256")
got = hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
assert got == want == "8fd9efe8b3e4cdd2514a958f99f7019de409393fb8b99fae17b1545b119bec30"
```

## Verdict in one paragraph

The operator law is **not satisfied** at `fbf8e876`. The system has two full
build paths (byte PFP/Route/Emit → `SXI2 v10` vs token direct
SA-IS/BWT/wavelet/FM → `XSTK1 v1`), byte-internal alphabet/scale thresholds
(`n >= 16 && (!kernel_fits || alphabet < n)`, hard `n >= 8 GiB` vocab-writer
switch), many environment-gated controls/fallbacks, and legacy/compat routes.
The candid register has **37 entries: 15 class (i) adapters, 8 class (ii)
scheduling/data-driven census policies, 14 class (iii) forbidden alternate
algorithms/thresholds/fallbacks**. The biggest conflict is that byte PFP and
token direct SA/BWT/FM are two ordering algorithms, not an alphabet
parameterization; W95 proved generic token-PFP is order-exact and then rejected
it on **performance** (`NO-GO`), which under this law is a performance-driven
algorithm fork requiring an explicit operator decision. Recommendation: unify
the front-end `SymbolTape`/`DocumentTable`/`Alphabet`/`SepTermPolicy` contract
and the generic symbol-PFP/recursive/range construction core, keep exactly two
thin pinned artifact/query adapters (`SXI2 v10` byte; `XSTK1 v1` token), and
approve a self-contained **direct-token-SA performance exception** (or mandate
law-strict generic token-PFP with a new end-to-end parity/cost lane).

## Exception register overview

- **Class (i) — mathematically/artifact-required adapters (15):**
  byte/token alphabets (unused byte END vs SEP=100278/TERM=100279), SEP/TERM
  document policy, token input modes (a)/(b), token validation/policy binding,
  `2^30` shard cap, XSTK1 format constants, SXI2 v10 shape/qlite, query source
  selector/shared schema, container binding, mutual format refusal, m16 names,
  token-χ v1 omission, `--pfp` alias.
- **Class (ii) — resource scheduling / data-driven census (8):**
  mode (a) buffering (must become W98 streaming), PFP lift census
  (`kernel_fits`, `2m<=n`, `owned+m<n`, `lift_bytes<=free`), range/prep
  geometry, vocab bucket writer (incl. 8 GiB switch), retained/oversize
  schedule + named `PFP_WIRES_RUN_FALLBACK`, direct-m1 streaming, χ backing
  selection, token `-j`. Each requires proof + forced-path output-invariance
  parity before approval.
- **Class (iii) — forbidden alternate algorithm/threshold/fallback (14):**
  direct token SA kernel (the main requested exception), W95 performance fork,
  `alphabet < n` / `n >= 16` trigger, environment controls/AB switches,
  `XSA_SA_STRIDE` artifact env, `--naming=hash-split`, retired typed naming,
  legacy `BuildRoute`/`chain.rs` route, legacy band/shard path, env-gated
  fused prototypes, `XSA_M20_LOOKUPS` modes, legacy repair-ledger modes,
  legacy column format, token `--emit-tier1/--refresh-tier1`.

Full evidence (file:line at `fbf8e876`), per-entry action, output-invariance
requirement and guard pattern mapping:
`gates/receipts/architecture-b/path-unification-w99/exception_register.json`.

## W95 re-evaluation (under the law)

W95 receipt bound read-only; not re-run in W99.

- Order exactness: fixture/A3/~100 MB slice all `rep_order_bad=0`; recursive
  lift equals direct ranks; both full-tape SEP-as-symbol and doclocal no-cross
  variants exact (`sep_occ=docs` doclocal; full L1 slice sep=21,057, term=1);
  `lean/TokenPfpOrder.lean` proves the token/SEP/TERM/prefix-free order rules.
- Census/cost: slice L1 m=807,590, k=788,216, owned=24,711,249 (owned/N
  0.9877), metadata 9,536,256 B (0.38117 B/sym); L2 owned/N 0.9993; L3 1.0;
  all-level metadata 9,750,787 B; inherited `owned+m<n` false at every level;
  final XSTK1 storage unchanged; A10 projection metadata ~957.2 MB vs core
  5,880,252,293 B (~16.3%); Pile projection ~125.19 GB vs ~769 GB (~16.3%).
- Scale: `2^30` shard cap (A10 3 shards, Pile 300) gives per-shard P1 ~34.56 M
  at Pile; direct P1 array bound ~1.38 GB << 32 GiB envelope — no SA memory
  cliff token-PFP would rescue.
- Query: PFP parse/dictionary alone cannot answer exact next-symbol
  histograms/status/support/SEP; token wavelet/FM still required (exact,
  O(d·log σ), never TERM). No token-χ v1.
- Verdict: generic token-PFP is mathematically feasible and order-exact, but
  **not acceptable as sole builder on current evidence** (no measured
  end-to-end token-PFP → XSTK1 parity/cost; ~16% additive metadata; recursion
  no-pay). Minimal honest exception: direct-token-SA performance exception
  (shards ≤`2^30`, exact W78A pins/query parity, revisit if shard cap >`2^30`
  or memory cliff or measured generic win) + thin artifact/query adapter
  exception. Law-strict alternative: mandate generic token-PFP and block
  W96/W97/W98/100 GB token gates until an end-to-end parity/cost proof exists.

## Accept/review process added

- Mandatory `path_unification` object in every future `design_confirmation`
  and receipt: `engine_path`, `alphabet_params` (sigma/content_max/sep_id/
  term_id/end_code/digit_bits/sep_term_policy/shard_cap/orientation),
  `thresholds` (id/where/condition/classification/output_invariant/proof),
  `alternate_algorithms` (empty unless each has operator_approval_ref/
  justification/scope/revisit_trigger), `artifact_query_adapters` (must declare
  `contains_ordering_algorithm: false`, `thresholds: []`, pin),
  `proof_output_invariance`, `guard`. Validator:
  `gates/path_unification_guard.py --check-confirmation`.
- Static guard prototype scans `xsa/src` + `xsa/runtime` with a curated
  pattern table, classifies hits against the register, fails on unregistered
  or class-iii hits; `--self-test` passes; baseline report recorded (191 files,
  649 hits: i=115, ii=147, iii=387, unregistered=0; 111 env names seen;
  `--check` fails at baseline as expected).
- 10-item reviewer checklist in design doc §6.3; no lane accepted without
  `path_unification` + guard report + exact pins/parity/no-mutation.
- `lean/SymbolTapePath.lean` compiles with `cd lean && lake env
  lean SymbolTapePath.lean` (Lean 4.37.1): `lexLt_map_iff` and
  `induced_order_agree`; no `sorry`, no new axioms.

## Recommendations / open questions

- **OQ1:** generic symbol-PFP engine for both vs explicit direct-token-SA
  exception. Recommend explicit direct-token-SA performance exception +
  generic symbol-PFP core (W93 D1); law-strict alternative requires new
  end-to-end generic token-PFP parity/cost lane.
- **OQ2:** approve EX-T1 data-driven census terms; require forced parity for
  EX-T2..T7; replace/prove EX-T3 8 GiB vocab switch; remove EX-F3/E-F5 hard
  thresholds/artifact env.
- **OQ3:** confirm adapter boundary (SXI2 v10 byte + XSTK1 v1 token only; no
  ordering algorithm/thresholds; token-χ v1 omitted; SEP/TERM/DocumentTable/
  Orientation front-end contract).
- **OQ4:** authorize cleanup/refusal of hash-split, legacy route/chain/band,
  env-gated fused/repair/lookup paths, `XSA_SA_STRIDE`, and an env whitelist
  for the 111 names seen at baseline.
- **OQ5:** W98/W96/W97 and 10 GB/100 GB impact: W98 must stream mode (a) per
  `2^30` shard on direct token SA under the exception; W96/W97 proceed under
  the exception with `path_unification`; byte 10 GB/100 GB pins untouched/not
  re-run; law-strict generic token-PFP blocks token gates until proven.
- **OQ6:** adopt guard/checklist as mandatory review gate and assign burn-down
  owner for the 387 class-iii baseline hits.
- **OQ7:** accept Lean invariants and require forced-path parity matrix
  (lift/direct, vocab writers, χ backings, retained/oversize/direct-m1).

## Validation performed

```sh
python3 gates/path_unification_guard.py --self-test
# -> SELF_TEST PASS

python3 gates/path_unification_guard.py --report \
  --json gates/receipts/architecture-b/path-unification-w99/guard_report.json
# -> scanned_files=191 hits=649 by_class i=115 ii=147 iii=387 unregistered=0

python3 gates/path_unification_guard.py --check
# -> rc=1, PATH_UNIFICATION_GUARD_FAIL: class-iii (forbidden) hits: 387
#    (expected at baseline; candid audit, not an acceptance)

python3 gates/path_unification_guard.py --check-confirmation \
  gates/receipts/architecture-b/path-unification-w99/design_confirmation.json
# -> PATH_UNIFICATION_VALID (design-only pending baseline explicitly allowed;
#    accepted lanes still require guard.forbidden=0)

cd lean && lake env lean SymbolTapePath.lean
# -> rc=0, no output (Lean 4.37.1)
```

Bound inputs (read-only; full SHA-256 list in `design_confirmation.json`):
`docs/remaining-work-plan.md` `4351f844…`, `docs/unified-build-architecture.md`
`9700ac3a…`, `docs/architecture-b-token-index-design.md` `216ea93e…`, W95
`README.md` `0834fa35…`/`metrics.json` `60afee59…`/`checks.json` `e4e9be9c…`,
W93 `design_confirmation.json` `acb88240…`, W78A/W78B READMEs `3a20f1a5…`/
`46ecc35a…`, and audited source hashes (`build_pfp.rs` `48808018…`,
`range_fragment.cpp` `ec580eb3…`, `token_build.rs` `15a08517…`,
`token_index.rs` `c94778a6…`, `token_sa.rs` `a516e87a…`, `token_view.rs`
`096b9deb…`, etc.).

## Resulting acceptance shape

Implemented the W99 design + bounded audit deliverable:
`docs/symbol-tape-path-unification.md` plus
`gates/receipts/architecture-b/path-unification-w99/{README.md,
design_confirmation.json, exception_register.json, requirements_matrix.json,
guard_report.json}`, with the candid 37-entry exception register (i/ii/iii),
explicit biggest-conflict statement, generic symbol-tape engine design,
W95 NO-GO re-evaluation (census/cost/storage/time/query/`2^30`/SEP-TERM),
minimal explicit operator exception, mandatory `path_unification` review
schema/validator, static guard prototype + baseline report, reviewer
checklist, Lean order-invariance invariant, recommendations/open questions, and
W96/W97/W98/10 GB/100 GB impact. Out of scope and intentionally absent:
product-source edits, builds, product/runtime gates, A10/10 GB/100 GB/Pile
runs, Emender/Tier-1/Tier-2/container mutation, new product flags/alternate
builder, push/merge.
