# W101 XSTK2 span_binding schema erratum — resolution receipt

Confirmed by Emender W103 review: fixed `span_binding` header is **248 B**
(magic8 + u32 version + u32 span_policy_id + u64 doc_count + 6x32 B binding
hashes + zero-allowed 32 B tier1_manifest_sha256). The 216 B short form is
refused by name (W103 lab returns `TOKEN_INDEX_UNSUPPORTED_MEMBER: span_binding member too short / extent requires 248 B`; final refusal code fixed in product schema review).

Historical W101 schema/receipt hashes remain unchanged (`format-guard-w101/guard_report.json`
`5622f85f…`); this is a follow-up erratum, not in-place reinterpretation.
See `schema_erratum.json`, `docs/xstk2-span-binding-erratum-resolution.md`,
and Emender binding `../emender_review_w103.json`.
