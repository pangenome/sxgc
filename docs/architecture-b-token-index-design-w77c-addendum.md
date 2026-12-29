> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.

> **DEPRECATED AS ARCHITECTURE (2026-12-20, operator ruling).** The `2^30`
> document-sharded token-index design, per-shard `TERM`, independent per-shard
> BWT/FM, and query aggregation are rejected. Tier-2 is retained only as a
> frozen positive-control/oracle. The governing work charter is
> [`docs/token-space-index-charter.md`](token-space-index-charter.md): one
> global token suffix order, one global terminator, generic symbol-PFP/range
> engine shared with bytes, execution ranges only as lexical partitions.
> W101 global XSTK2 format/query contract:
> [`docs/xstk2-token-space-index-format-w101.md`](xstk2-token-space-index-format-w101.md).

# Architecture B token-index design — W77c addendum (Q10/Q11 resolved)

Design-only addendum. Baseline sxgc main recorded in
`gates/receipts/architecture-b/token-index-design-w77/design_confirmation_w77c_addendum.json`.
The verified W77b artifacts remain unchanged: design doc `216ea93e…`,
`design_confirmation_local_pipeline.json` file `5ec67693…` canonical
`32a80dab…`, README `e781424a…`.

Emender confirmed W77b and resolved the two remaining questions:

## Q10 — implementation identity/hash rule (resolved)

Both local modes require explicit tokenizer implementation binding. For the
first prototype, prefer a pinned official `tokenizers` **0.22.2** native
binding with its crate/library version plus compiled artifact/implementation
hash recorded. A Rust-native built-in implementation is acceptable only if:

1. tokenizer config sha256 is exact;
2. implementation source/commit + compiled binary/library version hash are
   recorded in the Tier1/XSTK1 receipt;
3. it is bit-identical token-for-token (token IDs + byte spans + document
   boundaries + SEP/TERM policy) against the accepted local Tier1/reference
   tokenizer on all A3/A10 documents; and
4. a frozen edge-case/refusal fixture set also matches exactly: empty docs,
   whitespace/punctuation, unicode/UTF-8 edge bytes, special-token-looking
   text, long-doc boundary, prefix/tail, and invalid tokenizer/config binding
   refusals.

A3/A10 bit identity + refusals is necessary but not sufficient to certify
arbitrary future tokenizers/corpora; printed implementation identity + edge
suite are required. Any mismatch fails closed before publish.

## Q11 — local Tier1 artifact acceptance (resolved)

Locally emitted/refreshed `XST1M001 v1` artifacts are **local-only derived
artifacts until Emender receipts/accepts them**. Explicit
`--emit-tier1`/`--refresh-tier1` writes to an operator-owned local directory,
never mutates accepted sidecars in place, introduces no sidecar v2, and
requires no cross-machine transfer. Mode (a) A3/A10 validation must use the
accepted Emender Tier1 manifests. For a future separately authorized
100 GB/Pile build (not authorized now), mode (a) may validate token-for-token
against a locally emitted Tier1 in scratch, but Emender must receipt/accept
that local Tier1 sidecar before the resulting XSTK1 is treated as accepted
evidence/deployment; local scratch validation alone is not acceptance.

## Prototype status

**No prototype is authorized by this addendum.** Candidate next is W78 bounded
A3-first prototype only after explicit operator authorization, then separately
gated A10 parity/cost; frozen Tier1/Tier2/containers unchanged; no G4/100 GB/
Pile/serving/scale/generation/task claim.
