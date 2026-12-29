# XSTK2 span_binding erratum resolution (W103 review)

> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.


**Status:** resolved by Emender W103 review.

Fixed `span_binding` header is **248 B**: magic[8] + u32 version + u32
span_policy_id + u64 doc_count + six 32 B binding hashes + zero-allowed 32 B
`tier1_manifest_sha256`. The 216 B short form is refused by name (W103 lab returns
`TOKEN_INDEX_UNSUPPORTED_MEMBER` for the short span-binding member extent;
final dedicated refusal-code naming fixed in product schema review). Historical W101 schema/receipt
files and hashes remain unchanged; the follow-up receipt is
`gates/receipts/architecture-b/token-space-index/format-guard-w101-erratum-248b/`
and acceptance binding is `emender_review_w103.json`. Product XSTK2 must
implement 248 B. W103 remains bounded lab evidence only; W102 expansion and
A3 global gate remain blockers; no product/A10/100GB/Pile/serving/scale
authorization.
