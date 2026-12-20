# Architecture B token-index direct built-in tokenizer — W98 prototype evidence

- **Lane:** W98 (infinigram-style direct full token index; prototype evidence
  ONLY — **acceptance is NOT claimed**).
- **Baseline:** SXGC main `4ed2488d042fcc634dda005b1b1dcf9788679140`
  (`docs: pivot token index to sidecar-free infinigram-style direct tokenizer path`).
- **Scope:** make direct built-in tokenizer mode (a) streaming per `2^30`
  document-disjoint shard and sidecar-free; raw corpus + docs map + bound
  `tokenizer.json`/config/vocab -> local document-by-document tokenization ->
  token-order SA/BWT/wavelet/FM core (W78A/W78B core unchanged; no PFP-on-tokens
  per W95 NO-GO); exact query/schema/SEP/TERM/refusals; A3 + 100MB + 1GB exact
  gates. No 10GB/100GB full run; no Emender/Tier1/Tier2/container mutation; no
  new public flags, hidden gates, alternate builder, or ordering algorithm.
- **Evidence:** isolated worktree, one writer, no push/merge. Gate command run
  with affinity `taskset -c 0-7`; host loadavg start `10.90, 9.13, 8.31`,
  end `14.58, 12.56, 10.09`; release `xsa` binary SHA-256
  `5abbcffe74d4d5a31e7a05738d54dd68e509abf53d68046095416c67a6a18a45`.

## Files changed

- `xsa/src/token_build.rs`: direct mode (a) path (`--input-mode
  builtin-tokenizer --tokenizer ... --tokenizer-config ... --corpus RAW
  --docs-map DIR`), optional `--validate-against-tier1 MANIFEST` verification
  only, optional `--container` binding; `DirectShardStreamer` online greedy
  `2^30` shard assembling/building one shard at a time (removes
  `mode_a_sequences: Vec<Vec<u32>>` all-shard retention); binds raw/tokenizer/
  config/vocab/docs-map-policy/optional-container in XSTK1 manifest/header;
  named refusals; pre/post bound-input hashes; existing `tier1-sidecar` mode
  and resume semantics unchanged.
- `xsa/src/token_tokenizer.rs`: sidecar-free `DirectDocsMap` parser for XSEP v1
  `seps.bin` (+ optional XPM1 `meta.bin` -> A10 policy), exact document
  intervals, framing-byte validation, A3/A10 policy selection, hashes;
  exposes the incremental 17-bit token-stream hasher for direct builds.
- `xsa/src/token_index.rs`: fail-closed `direct_binding` manifest validation at
  open (raw/tokenizer/config/vocab/docs-map policy/optional container/stream+
  counts hashes); docs-row/vocab accessors; direct-index sidecar compatibility
  check for optional sidecar verification.
- `xsa/src/token_view.rs`: `--token-index` works sidecar-free for
  histograms/status/SEP/support using token IDs already in the index (vocab
  from header, no byte container/sidecar needed); `--op query` byte spans via
  the bound raw corpus + docs map + tokenizer/config (`DirectSpanMapper`,
  re-tokenizes only touched documents and verifies pattern/next-symbol/counts),
  or via an optional `--tokenizer-sidecar` when supplied; exact schema v1,
  deterministic JSONL/batch, byte-path counters truthfully 0, index counters
  on stderr.
- `xsa/tests/token_index.py`: A3 direct no-sidecar build/query tests, core
  member equality vs mode (b)/(a), sidecar-free `--op query` spans, direct
  refusals; existing mode (b)/(a) tests unchanged.
- `gates/token_index_direct_w98.py` (new): W98 gate (A3 38 patterns/33 legacy
  refusals + direct no-sidecar 38 patterns/core/spans/refusals; 100MB/1GB
  slices exact vs accepted A10 Tier-1 prefix and independent query oracle;
  costs/load/affinity; exception register; W99 remaining).
- `gates/token_index_parity.py`: added optional `--byte-baseline` flag
  (default unchanged `38cbc6a5...`; W98 passes main `4ed2488d`) so the legacy
  W78A A3 parity/refusal suite can run on current main without changing the
  frozen W78A receipts.
- Untouched byte stack: `xsa/src/{sxi2,sxi,qlite,build,build_pfp,docstarts}.rs`
  byte-identical to main `4ed2488d` (asserted by legacy gate's byte-baseline
  diff; SXI2 byte behavior untouched).

## Direct mode bindings and fail-closed behavior

- Inputs are local same-machine paths only. Direct build requires
  `--input-mode builtin-tokenizer --tokenizer TOKENIZER_JSON
  --tokenizer-config CONFIG_JSON --corpus RAW --docs-map DIR`; missing inputs
  refuse `TOKEN_INDEX_RAW_CORPUS_REQUIRED` / `TOKEN_INDEX_DOCS_MAP_REQUIRED`.
- `--docs-map DIR` must contain XSEP v1 `seps.bin` (flags=1, stride=64); its
  presence alone selects `xsep_v1_flags1_last_partial_tail` (A3 policy) with
  `content_end_i = start_{i+1} - 1` and last `content_end = raw_len`.
  Presence of XPM1 `meta.bin` selects `xpm1_pile_seps_meta_v1` (A10 policy)
  with explicit row lengths/offsets, `partial_tail=true`, and last end =
  raw length. Every non-last declared framing byte must equal `0x1e` and is
  validated, never inferred from content bytes; all hashes/counts fail closed.
- Built-in tokenizer: pinned `tokenizers` 0.22.2 (`onig`, no runtime choice/
  env gate), `normalization=none`, `add_special_tokens=false`, byte-level
  exact tiling per document, content IDs `0..=100277` enforced, EOS `100257`/
  PAD `100277` ordinary content, virtual `SEP=100278` after every document
  including empty docs, one virtual `TERM=100279` per document-disjoint
  `2^30` shard, no cross-document matches, docs/token counts exact.
- XSTK1 header identity for sidecar-free direct builds: `raw_sha256`,
  `tokenizer_sha256`, `seps_sha256`, `meta_sha256` (zero/null if absent),
  optional `container_sha256` (only when supplied), recomputed
  `token_id_stream_sha256` and `token_counts_sha256`, and direct docs-table
  binding; `tier1_manifest_sha256`/`m15_sha256` are zero (no sidecar
  dependency). Manifest `direct_binding`
  (`sxgc-arch-b-token-index-direct-binding-v1`) binds raw corpus, container
  (or null), docs-map seps/meta hashes + policy/doc counts, tokenizer/config/
  vocab/implementation identity, docs policy, recomputed stream/counts and
  docs-member hashes; `TokenIndex::open` verifies it field-for-field against
  header/counts and manifest tokenizer block. Config/vocab hashes are bound in
  the manifest (its SHA-256 is in the header/directory).
- Optional `--validate-against-tier1 MANIFEST` remains verification-only when
  supplied: it opens the accepted local sidecar read-only and validates
  token-for-token, boundaries, content hashes, byte-roundtrip, SEP/TERM and
  exact stream/count hashes in the same streaming callback while the direct
  sharder builds one shard at a time; it is never required for direct
  build/query and never used as a token-stream source. When supplied to A3 it
  emits the same `TOKEN_BUILD_MODE_A_EVIDENCE` and preserves the validated
  sidecar identity; core members are identical to the sidecar-free build.
- No silent re-tokenization/fallback: direct build never invokes a sidecar
  stream; query never falls back between byte/token sources; direct `--op
  query` without a direct binding and without `--tokenizer-sidecar` refuses
  `TOKEN_INDEX_SPAN_SOURCE_REQUIRED`.

## Query sidecar-free contract

- `xsa token-view --token-index OUT.xstk --patterns FILE --op next-token|count|branch`
  requires no `--tokenizer-sidecar` and no byte container: histograms/status/
  SEP/support use token IDs already in the index. Records preserve exact
  `sxgc-arch-b-token-view-next-token-schema-v1` field set/order, ascending
  histogram keys, SEP present, TERM absent, accounting invariants, byte-path
  counters 0, and `TOKEN_VIEW_OPEN`/`TOKEN_VIEW_INDEX_QUERY`/`TOKEN_VIEW_STATS`
  on stderr.
- `--op query` byte spans are exact via the bound direct tokenizer/config +
  raw corpus + docs map (manifest-bound local paths; optional `--corpus`/
  `--docs-map` assertions must match), verifying doc token counts, pattern
  IDs, next symbol, and span within the document interval; `sidecar_rank_calls`/
  `sidecar_token_reads` remain 0 on the direct path (`span_source=direct_tokenizer`).
  If `--tokenizer-sidecar` is supplied, spans use that read-only sidecar after
  compatibility validation; `span_source=tier1_sidecar`. A3 direct span
  occurrences equal optional-sidecar occurrences exactly.

## A3 exact results (PASS, prototype evidence)

- **Legacy W78A A3 suite** (rerun via updated gate with `--byte-baseline
  4ed2488d`): **38/38** report+canonical+framing+depth 1..16+SEP/doc probes
  exact vs frozen Tier-2 oracle; **33/33** named refusals pass; 22-path
  no-mutation `changed_paths=[]`; byte SXI2 stack diff vs main empty; both
  legacy mode (b) and validated mode (a) core members identical; frozen A3
  wavelet/SA payload parity exact. Summary/refusals preserved in
  `a3_legacy_gate_summary.json` / `a3_legacy_refusals.json`.
- **Direct no-sidecar A3 build** (`--input-mode builtin-tokenizer --corpus
  a3.bin --docs-map docs_map`, no sidecar flag): `2,837,144 B`
  (`49d740b7…`), wall `1.696 s`, peak RSS `133,120 KiB`; manifest
  `input_mode=builtin_tokenizer_local_direct`, direct binding present,
  `tier1_manifest_sha256=0…`, recomputed token stream `90aa05fe…` and counts
  `96af9eec…` equal accepted A3 Tier-1.
- **A3 direct optional-validation build** (same direct inputs plus
  `--validate-against-tier1`): `2,839,384 B` (`582fb170…`), wall `1.841 s`,
  peak RSS `133,120 KiB`; evidence 2,209 docs, 833,594 tokens, 2,209 content
  hashes verified, 838,011 boundary/rank checks, 2,209 byte-roundtrip docs.
- **Core member parity:** mode (b), direct no-sidecar and direct validated A3
  all produce byte-identical members 2 docs, 3 shard_dir, 16 c_table,
  17 wavelet, 18 sa_samples (`core_identity` in `a3_direct.json`). Direct
  manifest differs from mode b/a (direct binding, no sidecar identity) as
  expected.
- **Direct sidecar-free query:** 38/38 patterns exact sidecar-free; cold mean
  `0.036 ms` (median 0.011, p95 0.109, max 0.678), warm mean `0.035 ms`.
  Direct `--op query` occurrences equal optional-sidecar occurrences exactly
  (zero sidecar counters on direct path).
- **Direct refusals (6/6):** missing corpus, missing docs map, `--op query`
  span-source required on mode-b index, `--op query` corpus assertion
  mismatch, validated tokenizer hash mismatch, direct config policy refused.

## 100MB / 1GB exact direct slices

Slices are deterministic prefixes of accepted A10 raw `pf-10gb.txt` ending at
a real A10 document content end (`cut_bytes`), with a same-policy XSEP+XPM1
docs map generated in gate scratch from read-only `pilemap10/meta.bin`; direct
builds use raw+docs map+tokenizer only (no sidecar). Independent reference is
the accepted A10 Tier-1 documents/token-stream prefix (read-only).

| Slice | raw bytes | docs | tokens | shards / max symbols | XSTK1 bytes | wall | peak RSS | scratch peak |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 100MB | 100,000,502 | 16,556 | 24,253,685 | 1 / 24,270,242 | 58,906,696 | 44.70 s | 1,133,836 KiB | 58,898,988 B |
| 1GB | 1,000,000,664 | 165,626 | 243,864,411 | 1 / 244,030,038 | 584,938,264 | 464.99 s | 10,460,560 KiB | 584,930,534 B |

Both slice outputs are exact below the `2^30` cap (one shard); each slice is
the accepted A10 raw prefix ending at its selected document's content end
(no trailing framing byte): 100MB doc 16,555 end 100,000,502; 1GB doc 165,625
end 1,000,000,664. Raw/map hashes are in `metrics.json`.

- **Exact vs A10 Tier-1 prefix:** per-document token counts, docs-table rows
  (token_first/count/empty flags), recomputed 17-bit token-ID stream SHA-256
  and token-counts SHA-256 match the accepted A10 Tier-1 prefix exactly for
  both slices:
  - 100MB: docs `16,556`, tokens `24,253,685`, stream
    `bad23b936e9304fef46e2eeef8cf163b8f177c8e92374c93f54b77d83d614152`,
    counts `fc7703e4ea86b0031fdb3cba3ba9a1d1362361d436910081f7efe308942929a5`.
  - 1GB: docs `165,626`, tokens `243,864,411`, stream
    `21341700c169280a5fbd798e9a74507b9a0e4d614f6a947e41999511d2b36254`,
    counts `8eff3717f856046f74b1c911e57a686519762fbe46117b23f4ff0e8933f62958`.
- **Independent query oracle exact:** for patterns `[2181,374,2884]` and
  `[2181,374,2884,11,323]`, sidecar-free `next-token` answers equal a
  brute-force oracle over the decoded A10 token stream prefix (histogram,
  status, raw/content/SEP counts; 100MB support 2/1 FORCED/FORK, 1GB support
  11/1) and match `sxgc-arch-b-token-view-next-token-schema-v1` exactly.
- **Sidecar-free `--op query`:** span mapping succeeds for both slices with
  zero sidecar counters; limits/truncation recorded in `metrics.json`.
- **Storage/cost:** 100MB `58.9 MB` XSTK1 (~2.43 B/symbol), 1GB `584.9 MB`
  (~2.40 B/symbol); build wall/RSS are honest one-observation measurements
  under recorded loadavg/affinity; query next-token cold ~0.02–0.03 ms,
  warm ~0.008–0.012 ms (small prefix support; no serving claim).

## Streaming memory evidence

`DirectShardStreamer` greedily fills the current document-disjoint shard up to
`2^30` symbols, writes/verifies its core scratch members as soon as the next
document would overflow, drops the sequence, and starts the next shard. Only
one `S_s` (`u32` / symbol) is retained at a time; the former
`mode_a_sequences: Vec<Vec<u32>>` all-shard retention is removed (gate checks
the source symbol is absent). `max_shard_symbols` equals total symbols for the
single-shard A3/100MB/1GB runs; peak RSS scales with one shard's working set
(1GB: `10.46 GiB` for 244M symbols including tokenizer+SA+BWT+wavelet
buffers), not accumulated across shards. Multi-shard online behaviour is
structural and will be exercised by W99 at 100GB (no >2^30 full shard run in
W98).

## Path unification / exception register (operator law update)

Operator law (recorded mid-run): **after the front-end there must be exactly
one build code path; only the symbol alphabet may be orthogonal. No
alternative ordering algorithms/scale systems/hacky alphabet thresholds; any
exception must be named/approved in review.** W98 is prototype evidence only
and **does not claim acceptance**.

| Exception ID | Description | Status | W98 effect |
|---|---|---|---|
| `UNIFIED-PATH-EXC-TOKEN-ORDER-KERNEL` | Byte PFP/Route/Emit vs token direct SA/BWT/FM | **UNAPPROVED exception** in current architecture (W93/W99 audit) | None added; W98 keeps the existing token-order SA/BWT/FM core and only makes the tokenizer front-end direct/streaming sidecar-free |
| — | Any new W98 exception/fallback/threshold/alternate builder | none | `new_exceptions_added_by_w98 = []` |

- Direct mode is an input-front-end variant (raw + docs map + bound
  tokenizer/config/vocab -> exact content-token stream) of the existing
  token-order kernel; no PFP-on-tokens (W95 NO-GO), no alternate ordering
  kernel, no hidden gate/env/flag, no silent fallback.
- Optional `--validate-against-tier1` is verification only, never a build path
  selector or fallback. Sidecar-free query and optional sidecar span mapping
  are explicit source selections on the same engine.
- `path_unification` is also recorded in `metrics.json`; W99 is auditing the
  unified generic symbol engine and must resolve/approve or retire this
  exception.

## W99 remaining 100GB gate / oracle / caps

- **Gate:** W99 = 100GB raw prefix (`/mnt/nvme2n1/erikg/pile.txt` first 100GB,
  hash to verify; local docs map covering the prefix exactly) + local direct
  tokenizer -> full token-index shard build/gate; no A100 Tier-1 sidecar
  dependency, no Tier1/Tier2/container mutation, no G4/serving/scale claim.
- **Oracle:** independent exactness is still required (e.g. locally
  emitted/accepted Tier-1 or independent tokenizer/stream digest) — W98 only
  verified 100MB/1GB against the accepted A10 Tier-1 prefix and independent
  token-stream query oracle; A100 Tier-1 sidecar does not exist.
- **Projection from A10/W98 (not authorization):** ~16–17M docs, ~24.5B tokens
  (10x A10), ~23–27 shards at `2^30` symbols; core output ~58.8 GB; bounded
  scratch <= ~24 GiB/shard (hard 32 GiB/shard, 512 GiB total); wall target
  <= 4 h measured locally (hard 12 h); same-node raw ~100 GB + docs map +
  ~59 GB output + bounded scratch. W98 measured 1GB direct build `465 s`,
  `10.46 GiB` peak RSS for 244M symbols — use as a shard-scaling input, not a
  100GB claim.
- **Not claimed / not run:** no 10GB/100GB/Pile full run in W98; no
  acceptance, serving, scale, generation/task, G4, or Emender/Tier1/Tier2
  mutation.

## Reproduce

```sh
cargo build --release --manifest-path xsa/Cargo.toml
cargo test --release --manifest-path xsa/Cargo.toml token_build::tests::   # 2/2 pass
cargo test --release --manifest-path xsa/Cargo.toml token_view::tests::    # 6/6 pass
python3 xsa/tests/token_index.py ./xsa/target/release/xsa                  # PASS
python3 gates/token_index_direct_w98.py ./xsa/target/release/xsa   # full A3+100MB+1GB (~9 min, taskset 0-7)
```

Receipt files: `identity.json`, `a3_direct.json`, `metrics.json`,
`gate_summary.json`, `a3_legacy_gate_summary.json`, `a3_legacy_refusals.json`,
`logs/`, `frozen_post_check.json`. Frozen inputs were verified pre-gate and
post-gate (`frozen_inputs_pre_post_equal=true`).
