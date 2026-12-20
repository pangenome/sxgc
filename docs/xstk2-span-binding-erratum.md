# XSTK2 W101 span_binding schema erratum

**Status:** open contract erratum discovered by W103 lab container validation.

`gates/receipts/architecture-b/token-space-index/format-guard-w101/xstk2_format_schema.json`
declares `span_binding` `header_bytes: 216`, but its field list sums to **248 B**:
magic[8] + u32 version + u32 span_policy_id + u64 doc_count (24 B) + 6 x 32 B
binding hashes (192 B) + optional 32 B `tier1_manifest_sha256` (32 B) = 248 B.

W103 lab (`gates/xstk2_container_lab.cpp`) implements/validates the 248 B field
list. The historical W101 receipt is retained byte-for-byte unchanged; product
XSTK2 must use the 248 B layout or an explicitly versioned equivalent, and W101
schema/receipt follow-up must record the correction without in-place
reinterpretation. This does not change the global XSTK2 v2 logical model,
one-global-sequence contract, or query semantics.

Validation: W103 receipt `gates/receipts/architecture-b/token-space-index/xstk2-container-w103/`.
