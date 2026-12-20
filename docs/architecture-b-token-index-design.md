> **DEPRECATED AS ARCHITECTURE (2026-12-20, operator ruling).** The `2^30`
> document-sharded token-index design, per-shard `TERM`, independent per-shard
> BWT/FM, and query aggregation are rejected. Tier-2 is retained only as a
> frozen positive-control/oracle. The governing work charter is
> [`docs/token-space-index-charter.md`](token-space-index-charter.md): one
> global token suffix order, one global terminator, generic symbol-PFP/range
> engine shared with bytes, execution ranges only as lexical partitions.

# Architecture B: xsa token-space index design (W77; W77b local same-machine pipeline revision)

**Status:** DESIGN ONLY (W77b revision) — no prototype, no build, no xsa source
edit, no runtime gate in this lane. Awaiting operator/Emender confirmation of
this revised design before any implementation lane (W78+) starts. Baseline:
SXGC main `13222391bbe5e4a26f5c48eb9c88bb3dd89df72d` (`docs: record W77
token-space index design`). Prior W77 confirmation bound: design
`1a99bb0514c1392e6ff68952a1f52a72fbdcc6de790fcef7f89eefe1bac53444`,
`design_confirmation.json` file
`0e07a93285e3ae1119b343e34132252163b60566ca30e2279815511f1f99a94e`, canonical
`confirmation_sha256`
`1a6d5b4f76c39ff1af66098f9e7275cdb6d6062d1ca743d303efb5ba796848e7`.

**Goal (operator direction, W77 + W77b):** let a single xsa build surface run a
**same-machine local pipeline** over the node holding the raw corpus and
Tier-1 sidecar/tokenizer and build a **token-order index**, in either (a)
exact built-in tokenizer mode validated against Tier-1 or (b) accepted
locally built Tier-1 sidecar mode, so exact token-space next-symbol
histograms/support/status can be queried at all depths without enumerating
byte occurrences. No sidecar/container is shipped from elsewhere and no
cross-machine transfer is required for the 10 GB/100 GB scale path. This is an
**optional derived per-tokenizer index**. The canonical byte container stays
shared and unchanged; the standalone Tier-2 token-BWT/χ index stays frozen as
baseline/oracle only.

**Receipt and machine-readable confirmation:**
`gates/receipts/architecture-b/token-index-design-w77/README.md`,
`design_confirmation.json` (prior W77 confirmation, bound unchanged) and
`design_confirmation_local_pipeline.json` (W77b revision; requirements matrix,
modes, frozen hashes, format, gate plan, cost estimates, resolved and
remaining questions).

---

## 0. Scope, non-negotiables, and what this lane does not do

In scope (design only): input identity contract; same-machine local pipeline
modes (a) exact built-in tokenizer validated against Tier-1 and (b) accepted
locally built Tier-1 sidecar; token symbols/document policy; token-order index
structure and alternatives; versioned token-space container format distinct
from SXI2; xsa query/API surface and JSONL schema compatibility;
A3-then-A10 parity/cost gate plan and honest baseline comparison; explicit
go/no-go envelope; implementation phases/seams and flags-free single-build
constraints; resolved Emender answers and any new questions for Emender and
the parent.

Out of scope / not authorized by this design:

- No prototype, code change, xsa edit, build, runtime gate, or container
  rebuild in W77/W77b. This document and its receipts are the only W77b
  artifacts.
- No Tier-1/Tier-2/container manifest/shard mutation; no Emender tree edit.
- No replacement of the canonical byte `xsa build` / SXI2 v10 container; no
  overloaded SXI2 member semantics; byte-space behavior unchanged.
- No cross-machine transfer dependency or sidecar/container shipped from
  elsewhere: the local node holds raw corpus and Tier-1/tokenizer and runs the
  build; no network fetch, no remote staging.
- No G4 / 100 GB / Pile / serving / scale / generation / task / production /
  post-cutoff / final U3/C3 claim; no new tokenizer-sidecar v2 claim; no
  host-model or adapter experiment; no reuse/tuning on the consumed S3-PD
  evaluation split.
- No push/merge; one writer in an isolated worktree.

Explicit non-negotiables carried from the Architecture B packet and W67:

1. **One canonical byte container** (SXI2 v10), immutable, shared across
   tokenizers; every tokenizer is an immutable hash-bound Tier-1 sidecar, or
   (mode (a) only) an exact bound built-in tokenizer identity validated
   token-for-token against the accepted Tier-1 contract and reference.
2. **Exactness is the default**: full exact histograms/support/status; no
   silent sampling, shortlist, truncation, or occurrence-enumeration fallback.
3. **SEP/TERM policy**: content IDs `0..100277`; `SEP=100278` after every
   document including empty documents; `TERM=100279` virtual and never in a
   next-symbol histogram; `SEP` and `TERM` are never stored in the Tier-1
   content stream; EOS `100257` and PAD `100277` are ordinary content tokens
   (never stripped); patterns are nonempty content-token sequences only; no
   cross-document matches.
4. **Fail-closed binding and named refusals**; no silent re-tokenization, no
   legacy/fallback reader, no hidden flags or env gates. Mode (a) local
   tokenization is explicit, bound, and validated; it is never a silent
   fallback.
5. **Frozen Tier-2 is oracle/baseline only**; its manifests/shards are
   read-only inputs and are never written, rebuilt, or resharded.
6. **Same-machine local pipeline**: xsa `token-build` runs on the node holding
   raw corpus and Tier-1/tokenizer, streams locally into the token-order
   container, binds tokenizer/Tier-1/corpus hashes in the same pass, and has
   no cross-machine transfer dependency (§2.6).

---

## 1. Frozen inputs and upstream contracts bound by this design

Read-only references inspected for this design (hashes recomputed
read-only; no file modified). Full machine-readable list is in
`gates/receipts/architecture-b/token-index-design-w77/design_confirmation.json`
(prior W77, bound unchanged) and `design_confirmation_local_pipeline.json`
(W77b revision).

### 1.1 SXGC Architecture B evidence (current state)

| Asset | SHA-256 |
|---|---|
| `docs/architecture-b-token-view-design.md` | `8f3e585f56cb7995236437f57585b67f472acdcc6d7f4cb7288f214eabb99eb6` |
| `gates/receipts/architecture-b/design_confirmation_w67.json` | `0528ce593beef1b751f54f50cc200845611afe7aea41f35345f77ed78afeb96f` |
| `design_confirmation_w67.md` | `1e7d2019e0dc9607b37d6113e646b74b6ad98120103ac605396d525420d85659` |
| `gates/receipts/architecture-b/emender_acceptance_v2.json` | `f60622b89366de64f2464d3a248ea86356ddfd2ff7ed8d495f9ac560ab33a9e5` |
| W67 `design_confirmation_w67.json` canonical `confirmation_sha256` | `5309dfd207a3303ecdb701f5a94bf50e4256d3c913c6472ef6bdfc50ddddc7fd` |

Current W67 state this design builds on: `xsa token-view` over canonical byte
container + Tier-1 sidecar is exact (`A3 20/20 + 5/5 refusals`; `A10 81/81 +
3/3 refusals`), emits stable `sxgc-arch-b-token-view-next-token-schema-v1`,
and has **no code gaps**. Its known cost limit is that exact filtering is
`O(W × (LF-walk + d sidecar reads))` where `W` is the byte interval width: a
common single-token context can have `W` in the millions (A10 token id `0`,
byte `!`, width `2,851,843`), so the byte path either pays millions of locate
walks or refuses by name under `--exact-budget`. W77 addresses exactly that
cost class with a token-order index.

### 1.2 Emender Architecture B packet and status (read-only)

Packet root `/home/erikg/emender/docs/paper/architecture_b/`:

| File | SHA-256 |
|---|---|
| `README.md` | `95c6e73d9425392bcc4d3869bde703f93685321b940ade0a1eddf3ea7c2b4dbe` |
| `Tier1_sidecar_contract_v1.md` | `6f44f6948683af86b7a35629147e3c2cb28439c1fd14114318fca247dba5b9b4` |
| `Token_space_adapter_features_v1.md` | `d9add8965897690a61103d967de313f68dcf6a5db8245624956e7ba34a24549d` |
| `A3_A10_sidecar_shape_boundary_policy_v1.md` | `50810ea1988d6869cc17869a297b4a17be6cac93b6af75f97287d4f1d6a80e30` |
| `Parity_eval_design_v1.md` | `987254116564ad53a93675e6f9e071437f049a32cbae6879d15b195399052d1e` |
| `canonical_oracle_vectors_v1.json` | `a6d67953bd8da8e361e9e16c9e4c6ef5fcb80ba07c9626929818ce09db11a460` |
| `EMENDER_DELIVERABLES_RECEIPT.json` | `e20aded38892eedfb634cf063306f67196cbe9e8c1c7cfe8d7ed4e4140d7dcec` |
| `STATUS_ACCEPTANCE_V1.md` | `e18781a048294aa2efd7284afd028c9ce1be8b2b10950df00cd98fde8fcdd988` |
| `STATUS_ACCEPTANCE_RECEIPT.json` | `52a5fdc09d6d84ac2d348c8f89f988ae9568b2e54c870381aa0cfd8c32e67e3d` |
| `STATUS_ACCEPTANCE_V2.md` | `215c491130ce6f8e8cc88ae7915a0117468ff9cae184bc4541e70cbe21963c04` |
| `STATUS_ACCEPTANCE_RECEIPT_V2.json` | `24886d42942a38807bb2c7b5669211cdb69870df0abdf811a1e07db75bef1295` |

### 1.3 Frozen Tier-2 pre-registration, design, and receipts (read-only)

`/home/erikg/emender/docs/paper/`:

| File | SHA-256 |
|---|---|
| `PREREG_TIER2_TOKEN_BWT_CHI_GATE.md` | `013fa905eb5b2c73850f487459fd1623b9f543fd7994ac3116cca06e226277f3` |
| `PREREG_TIER2_TOKEN_BWT_CHI_GATE.json` | `af60cf89912226443044161e6b68cda49be919300d321295c0272e1af280a676` |
| `RESULT_TIER2_TOKEN_BWT_CHI_G1.md` | `edf1a419e25860740b8198a03f20b9903199358ed8e4d51d9e6d7920537cec8c` |
| `RESULT_TIER2_QUERY_EVAL.md` | `c56c46298ee289714c95c50e7126e47ed69e9ef10e6dcd95cf7153e1a9b65cb4` |
| `G2_SCALE_PRICING_SHARDING_A10.md` | `e990347e2e93a74a8fe25727b23ccdb495a7901102a05fd5ff403f75c7563760` |
| `G3_BOUNDED_BUILDER_DESIGN.md` | `7367a344326c367b2aa03e896d87c55215077ae44c7d1b9c37f82a2c9ff6daba` |
| `G3_STORAGE_AMENDMENT.md` | `0b245ed31167b9b5a9914c339019a6486af6810cd6d6ff069bc62ea264a3c358` |
| `G3_CHI_OPTIMIZATION.md` | `c09b690861df54618810ade00f75805eb0147005efeb17e29c06de8eff2a3ce5` |
| `SPEC_TOKENIZER_SIDECAR_TIER1.md` | `3d2ec931e31d5c22fd7db62c9c386995a68efd2cb42f4b7cec180462546f422e` |

### 1.4 Frozen data assets (read-only)

| Asset | SHA-256 / value |
|---|---|
| A3 Tier-1 manifest (`tokenizer_sidecar_a3/manifest.json`) | `db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec` |
| A10 Tier-1 manifest (`tokenizer_sidecar_a10/manifest.json`) | `15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534` |
| A3 Tier-2 frozen oracle manifest (`tier2_a3_reference/manifest.json`) | `9f36f27a27cfa08fb4b8e4df562fb7273dfa9b205a4938816dedc3cc30cb53a7` |
| A10 Tier-2 frozen oracle manifest (`tier2_a10_reference/manifest.json`) | `1da7abfcc10f21796b3598dd651bc32b58745523147b6c89990bbcf6ff05dac7` |
| Accepted Tier-2 query eval report | `9f0f1a0e8902b50eb1ef7c8e11ce492a938c2d5c57da8a805ab974fdef787884` |
| A10 independent C++ oracle output (`a10_pattern_oracle.jsonl`) | `df3aacd2b5b815f5bdaa6275f80dae4e4398f015c5218334cd3171d4ab1413f0` |
| Bound tokenizer vocabulary (`olmicro/models/275m/tokenizer.json`) | `18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300` |
| A3 canonical container (`a3.sxi2`, 3,504,368 B, v10 flags 825) | `253a4e9f0f4287c867a97dbd43d2c0acffd95d94d1aa6bcaaa45474bea808b1b` |
| A10 canonical container (`c10g-k6.sxi2`, 7,780,454,408 B, v10 flags 825) | `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7` |
| A3 Tier-1 token stream (`A3_tier1_token_ids_17bit.bin`, 833,594 tokens) | `90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672` |
| A10 Tier-1 token stream (`A10_tier1_token_ids_17bit.bin`, 2,454,373,233 tokens) | `81c17b4a8c1496aec14594abc952ba60babe85ec8a5e322837f4852b3d0b9ffb` |

Frozen Tier-2 A3/A10 artifact facts (from G1/G3 read-only manifests and
receipts; these are the parity oracle/baseline, never rebuilt by this lane):

- **A3 Tier-2:** 1 shard, `tokens=833,594`, `docs=2,209`, `SEP=2,209`,
  `TERM=1`, `N_symbols=835,804`; artifact bytes `8,723,133` (`wavelet
  1,887,311` + `SA samples 104,519` + `token_chi 6,731,303`), `χ=210,352`
  entries, G1 build `31.827 s` / peak RSS `242,560 KB` (compiled G3 builder:
  `0.30 s`, `22,748 KB`, byte-identical files).
- **A10 Tier-2:** 3 document-disjoint shards at cap `2^30` symbols:
  shard 0 `docs 708,630 / tokens 1,072,953,149 / N 1,073,661,780 /
  virtual_base 0`; shard 1 `docs 702,042 / tokens 1,072,967,682 /
  N 1,073,669,725 / virtual_base 1,073,661,780`; shard 2 `docs 195,913 /
  tokens 308,452,402 / N 308,648,316 / virtual_base 2,147,331,505`;
  total `tokens=2,454,373,233`, `docs=1,606,585`, `SEP=1,606,585`,
  `TERM=3`, `N_symbols=2,455,979,821`;
  artifact `29,329,448,530 B` = wavelet `5,545,142,584` + SA samples
  `306,997,605` + token-χ `23,477,308,341` (`733,665,882` entries, density
  `0.298726/symbol`); build wall sum `3.7109 h` (2.2474 + 1.2939 + 0.1695 h,
  shards sequential, 16 threads/shard), peak RSS `23.19 GiB/shard`.
- Frozen Tier-2 gates (A10): storage target `26,033,386,103 B`, hard
  `84,443,495,226 B`; build wall target `4 h`, hard `12 h`; RAM hard
  `32 GiB/shard`, `512 GiB` total. The measured A10 total exceeds the target
  by `3,296,062,427 B (+12.66%)` under the explicitly accepted G3
  storage-target exception; the hard bound is unchanged and binding. A3
  gates: target `8,859,523 B`, hard `28,737,805 B`, time `60 s / 300 s`,
  RAM `1 GiB`.

### 1.5 Related xsa construction findings (W58–W75): what transfers

W77 is a new token-order build, not a byte-build change. The following
findings are bound as design context; none is modified or re-run here.

| Lane | Finding relevant to W77 |
|---|---|
| W58 | Streaming online PFP + dictionary naming reproduces vocab/typemeta/parse exactly; root radix census exact with 1.6 MiB anon; compact typemeta + packed `width(k)`/`width(m)` tape/inverse projects structural columns `218.37 GB -> 151.67–159.92 GB` at 100 GB; vocab obligatory `117.97 GB`. Shows bounded-phase, streaming, no-global-materialization patterns; not a token-suffix sort. |
| W59 | Online radix/superband selector and rank metadata exact vs W30/W33/W35/W52 at fixture/100 MB/1 GB; equal-key closure/offset splits exact (`98.30%/98.92%`); per-band closure repeats the universe, so a shared minimal occurrence-rank store or bounded rank-chunk access is required; `XSRKMC01` rank caches byte-identical. |
| W61 | Streamed canonical `XSRKMC01` writer exact; `1 GB` `VmHWM 185,840 KiB` vs W59 `5,626,444 KiB` (30.3x lower); rank-chunk/64-bit addressing; Pile chunk directory `2.54 MB + leaf 10.49 MB` vs dense `166.28 GB`; field width 8 B at `n/m/k >= 2^32`; 64 MiB raw page cache `23.4M` loads / `96 GB` / `~49 s` at 1 GB. |
| W68 | Compact lift slab regression fix: separate `lower_pages` vs `id_pages`; forced incomplete slab refuses explicitly; exact A3/A10 pins; 1 GB lift `95.83 -> 10.11 s (w4) / 8.51 s (w32)`, 35x lower `rchar/wchar`, zero evictions; 100 GB lift projection `~1.13 ks`. |
| W70 | Fragment v3 m13 final-format 24 B staging and bounded m1 direct complete-block finalization; exact 100 MB/1 GB pins; m13 fragment bytes `-9.92 MB` (100 MB) / `-88.4 MB` (1 GB); projections `-6.888 GB` at 100 GB. |
| W71 | Deterministic parallel expand/scatter on a complete resident slab; exact inverse/pins; 1 GB expand `4.287 -> 0.838 s (w4)` / `3.958 -> 0.322 s (w32)`; 100 GB expand projection `74–185 s` (central `148 s`). |
| W72 | Compact `ROWLEDG1` carry/ledger unconditional default; 38/38 resume refusals; carry bytes eliminated `19.6x–133.6x`; W47 100 GB projection `2.237 GB`; no 100 GB run. |
| W73 | Bounded exact tail-v2 fold: declared accumulator credit/spilling (`1 GiB` default), bounded tail-list transport, `<=16` workers, named credit/overflow/list refusals; synthetic 128/512/2500/32698 folds exact; no 100 GB run. |
| W74 | Bounded chi-union merge regression fix: indexed `FdCache`, flat bounded merge-tree cursor, half allowance capped 8 KB; exact artifact parity; synthetic 512-leaf/64-window `173.2 -> 44.7 s` (3.88x) with FDpeak 64; 100 GB assembly projection `1,394 -> ~900 s`. |
| W75 | Vocabulary/root-census regressions fixed: direct `MAP_SHARED` payload write, parallel thresholded root census; exact pins and 10 GB plans; vocab 10 GB `130.33 -> 66.53 -> 39.51 s`; root census `2.898 -> 0.799 s`; 100 GB vocab projection `~870 s`. |

**Transferable to the token-index build (reuse patterns, not code):**
deterministic thread-invariant parallel phases (W64/W71/W75), bounded slab/page
and forced-refusal discipline (W68), compact shared rank/metadata stores
(W59/W61), bounded external-sort/merge-tree/FD windows (W63/W74), declared
credit/spill and bounded transport (W73), compact journal/resume state (W72),
explicit named refusals and scratch governor. **Not transferable:** byte PFP
parse/tape/route, vocab/typemeta/phrase naming, or byte-order sorted rows —
the Tier-1 token stream is already a typed 17-bit ID sequence, and token-order
suffix sorting is a different sort. xsa's PFP/tape/radix machinery is a
possible future out-of-core construction backend for Pile-scale token sorting
(§5.4), not part of v1.

---

## 2. Input contract and identity binding

### 2.1 Accepted input modes: local Tier-1 sidecar or exact built-in tokenizer validated against Tier-1

Operator direction (W77b, Emender Q5) supersedes the W77 "Tier-1 sidecar only"
input rule: `xsa token-build` must run on the **same node** that holds the raw
corpus and Tier-1 sidecar/tokenizer, in exactly one explicitly selected local
mode:

- **Mode (b) `tier1_sidecar_local`:** consume an accepted **locally built**
  Tier-1 sidecar package (schema `tokenizer-sidecar-tier1-manifest-v1`, magic
  `XST1M001`) read-only. xsa streams the local 17-bit token stream into the
  token-order build; the tokenizer file is hash-validated, never invoked to
  derive token IDs.
- **Mode (a) `builtin_tokenizer_local_validated_against_tier1`:** the explicit
  local tokenizer mode. xsa tokenizes the local raw corpus with its single
  pinned, exact **built-in tokenizer** implementation and the hash-bound
  tokenizer.json/config, and validates the result token-for-token against the
  accepted local Tier-1 manifest/token stream/docs/boundaries before any
  token-order container is published. Mode (a) is never inferred and never
  silently replaces mode (b).

Mode selection is explicit (`--input-mode`, §6.1); both or neither mode,
unknown mode values, or mixing flags across modes refuse by name. There is no
implicit or silent re-tokenization: mode (a) is the only path that invokes a
tokenizer, it is explicitly selected, its tokenizer identity is bound and
verified, and it refuses on any mismatch. A missing Tier-1 sidecar never
causes a silent fallback to mode (a). Tier-1 sidecar creation may remain
Emender-owned for the first prototype; xsa's optional local Tier-1
emit/refresh interface is defined in §2.6.3 and never claims a sidecar v2.
All inputs, scratch and outputs are local same-machine paths; no sidecar or
container is shipped from elsewhere and no network/cross-machine transfer is
used or required. Full local-pipeline contract, dataflow, ownership boundary
and streaming details are in §2.6.

### 2.2 Required identity and validation at build start (fail-closed)

The builder reuses `Tier1::open` (W67 fail-closed binding) and adds
token-order-specific checks before any token-index byte is written:

1. **Manifest:** schema/magic `XST1M001`; version; canonical files-receipts
   checksum over sorted keys/no spaces; manifest bound by its accepted SHA-256
   and recorded in the output container. Any mismatch/missing file refuses.
2. **Tokenizer/config identity:** bound tokenizer path + `sha256`
   (`18e309ad…` for the accepted A3/A10 sidecars), `vocab_sha256`
   (`865b2fe9…` where declared), `vocab_size=100278`, config/implementation
   identity and special-token policy; tokenizer file re-hashed fail-closed.
   Mode (a) additionally requires bit-identical tokenizer implementation/
   config/tokenizer.json identity and validates the built-in implementation
   identity against the accepted Tier-1 reference. Refuse mismatch
   (`TOKEN_INDEX_TOKENIZER_HASH_MISMATCH` / `_IMPL_MISMATCH` / `_POLICY_REFUSED`).
3. **Canonical container binding:** container path/bytes/version=10/flags,
   container SHA-256, raw corpus SHA-256, `m15` raw member SHA-256/CRC-32/
   doc_count/text_len, `seps.bin` and (A10) `meta.bin` SHA-256/flags/stride/
   row schema/tiling, and `m15` vs sidecar document-start agreement, all as
   `Tier1::open` validates today.
4. **Explicit policy, never substituted:** exactly one declared policy:
   - A3: `xsep_v1_flags1_last_partial_tail` (`meta_sha256=null` intentionally;
     content interval `[start_i, next_start-1)` / last doc to `text_len`;
     2,208 framing bytes).
   - A10: `xpm1_pile_seps_meta_v1` (`map.meta` XOR `map.seps` required;
     XPM1 row_bytes 34, `partial_tail=true`; content interval
     `[offset_i, offset_i+length_i)`; 23 explicit zero-length docs; 25 internal
     `0x1E` rows ignored; last partial tail 49,887 B without trailing `0x1E`).
   Cross-policy substitution (A3 policy with meta-bearing container; A10
   without `meta.bin`) refuses by name. Never scan content bytes for `0x1E`.
5. **Token stream and IDs:** 17-bit LSB-first token-ID stream exact
   bytes/SHA/token_count; while reading, every stored ID must satisfy
   `0 <= id <= 100277`; any stored `100278`/`100279` or `>=100278` refuses
   by name (`TOKEN_INDEX_INVALID_TOKEN_ID`). `SEP`/`TERM` are never stored.
6. **Document table and counts:** per-document token counts (`u32`) sum to
   token stream `token_count`; doc count equals `m15` doc count; doc token
   ranges tile `[0, token_count)` in m15 ordinal order; empty docs explicit;
   framing/partial-tail flags consistent with the policy. Any disagreement
   refuses.
7. **Policy symbols:** `vocab_size=100278`, content range `[0,100277]`,
   `SEP=100278`, `TERM=100279`; `special_token_policy.stored_in_stream=false`
   applies to virtual `100278/100279` only; EOS `100257` and PAD `100277` are
   ordinary content tokens (no stripping).
8. **No mutation:** the builder records pre/post hashes of the Tier-1
   manifest/token stream/docs/token counts/tokenizer/container/raw/m15/seps/
   meta; any change aborts. The canonical container is never opened for
   write and no member is modified.
9. **Explicit local mode and local paths:** exactly one of mode (a) or mode
   (b); every bound input, `-T` scratch, optional `--emit-tier1`/
   `--refresh-tier1` directory and `-o` output must be a local same-machine
   path (regular local files/dirs); remote/non-local or missing paths refuse
   by name (`TOKEN_INDEX_NONLOCAL_INPUT_REFUSED`,
   `TOKEN_INDEX_TIER1_REFERENCE_REQUIRED`). No network I/O, no fetched or
   pre-shipped sidecar/container, no cross-machine staging.
10. **Mode (a) mutual validation against Tier-1 (fail-closed before
    publish):** while streaming the local raw corpus through the built-in
    tokenizer, every document's token IDs must equal the accepted local
    Tier-1 token stream at every global index; per-document token counts must
    equal the sidecar docs/token-count table; boundary bitvector/rank/select
    mapping and content spans must equal the accepted boundary bits/docs;
    per-document byte-roundtrip/tiling decode equality and content hashes must
    match; tokenizer implementation/config/tokenizer.json hashes and
    special-token policy must match the accepted manifest. Any mismatch
    refuses by name (`TOKEN_INDEX_TOKENIZER_MISMATCH` etc.) and no token-order
    member is published.
11. **Mode (b) optional local Tier-1 emit/refresh:** when explicitly requested,
    write only to the operator-supplied local directory using the exact
    accepted XST1M001 file set/schema/policy (no new fields, no sidecar v2);
    validate against the existing accepted local Tier-1 manifest/token
    stream/docs/boundaries; refuse on any mismatch or write into any bound
    input/Emender-owned path; never mutate an accepted sidecar in place
    (§2.6.3).

### 2.3 What the token-space container binds

Every token-space container embeds and re-validates (fail-closed at open):
`schema`/magic/version; `tier1_manifest_sha256`; `tokenizer_sha256`;
`vocab_size`; `canonical_container_sha256`; `raw_sha256`; `m15_sha256`;
`seps_sha256`; `meta_sha256` (zero for A3 null); `token_id_stream_sha256`;
`docs_table_sha256`; `token_counts_sha256`; `input_mode_id`/`input_mode`
(`tier1_sidecar_local` vs
`builtin_tokenizer_local_validated_against_tier1`); tokenizer implementation/
config/vocab identity (required in mode a; mode b still records the manifest
identity); `local_pipeline` provenance (`same_machine=true`,
`cross_machine_transfer=false`, `tier1_origin=accepted_local|locally_emitted`);
optional local Tier-1 emit receipt; policy enum/name; symbol IDs;
`orientation_id=reversed_shard_sequence_R_shard`; `doc_count`, `token_count`,
`shard_count`, `N_symbols_total`, `separator_count`, `terminator_count`;
shard plan with 64-bit `virtual_base`s; and the member files-receipts
checksum. All these bindings are validated/hashed during the same local
streaming pass that reads the corpus/token stream (§2.6.4); there is no
separate remote/pre-staged manifest dependency. A token container is
therefore bound to exactly one container+corpus+tokenizer+Tier-1 triple;
changing the tokenizer creates a new sidecar (or mode (a) identity) and a new
token container, never a byte-container change.

### 2.4 Query-time binding

`xsa token-view --token-index FILE.xstk --tokenizer-sidecar MANIFEST ...`
re-validates the Tier-1 manifest and its bound container/raw/m15/seps/meta/
tokenizer/token stream fail-closed at startup and requires
`manifest_sha256(index) == manifest_sha256(--tokenizer-sidecar)` and matching
tokenizer/container hashes. This is the same deliberate startup cost as W67
(about 11 s on A10; amortized once per batch process). The token container's
own member directory and member SHA-256s are verified fail-closed at open.
There is no `--legacy`, no unchecked mode, and no fallback to the byte
occurrence path.

### 2.5 Named refusals (non-exhaustive, fail-closed, nonzero exit, no output)

`TOKEN_INDEX_INPUT_MODE_REQUIRED` (both/neither/unknown mode);
`TOKEN_INDEX_RETOKENIZATION_REFUSED` (any tokenization not in explicitly
selected mode (a), or any silent/fallback re-tokenization);
`TOKEN_INDEX_TOKENIZER_HASH_MISMATCH`;
`TOKEN_INDEX_TOKENIZER_IMPL_MISMATCH`;
`TOKEN_INDEX_TOKENIZER_POLICY_REFUSED`;
`TOKEN_INDEX_TOKENIZER_MISMATCH` (mode (a) token-for-token/docs/boundary/
content mismatch vs accepted Tier-1);
`TOKEN_INDEX_TIER1_REFERENCE_REQUIRED`;
`TOKEN_INDEX_NONLOCAL_INPUT_REFUSED`;
`TOKEN_INDEX_TIER1_EMIT_PATH_REFUSED`;
`TOKEN_INDEX_TIER1_REFRESH_MISMATCH`;
manifest schema/magic/checksum mismatch; missing file; container/raw/m15/
seps/meta hash or shape mismatch; policy missing/wrong/substituted;
`TOKEN_INDEX_INVALID_TOKEN_ID` (ID `>=100278`, including stored SEP/TERM);
token-count sum/doc-table disagreement; doc/shard gap, overlap, or non-tiling;
single document exceeds the shard cap; `INVALID_PATTERN` (empty, SEP/TERM,
out-of-vocab, over max pattern tokens); member SHA/header/size/version
mismatch; rank block non-monotone / bit padding / `C` table frequency
mismatch; SA sample out of range; shard directory/virtual-base mismatch;
output path exists; scratch credit/space refusal; `EXACT_BUDGET_EXCEEDED`
where a locate/enumeration op exceeds its declared budget. Inconsistent state
during query (TERM in histogram, symbol out of alphabet, interval bounds
violation) is a hard error, never a silently dropped row.

### 2.6 Same-machine local pipeline (W77b: modes (a)/(b), streaming, ownership)

#### 2.6.1 Operator constraint and local node dataflow

Operator constraint (W77b): the tokenizer/token-order build must be a
same-machine local pipeline, not a sidecar/container shipped from elsewhere.
`xsa token-build` runs on the node that holds the raw corpus and Tier-1
sidecar/tokenizer and streams raw corpus/token stream locally into the
token-order container, binding tokenizer/Tier-1/corpus hashes in the same
pass; it may optionally emit/refresh Tier-1 artifacts locally. No
cross-machine transfer dependency exists for the 10 GB/100 GB scale path.

Dataflow (all boxes local to one node; no remote staging):

```text
LOCAL NODE (single machine; no network or cross-machine transfer)
  raw corpus (bound raw_sha256)
  canonical SXI2 v10 container + m15 + seps/meta (bound hashes)
  tokenizer.json + tokenizer config + pinned built-in tokenizer (mode a)
  accepted locally built Tier-1 sidecar (mode b)
  local accepted Tier-1 validation reference (manifest+token stream+docs+boundaries; mode a)
        |
        v  xsa token-build  (one local process; -T local scratch; -j scheduling only)
  P0  local path preflight; explicit mode selection; identity/hash/policy validation;
      deterministic greedy document-disjoint 2^30 shard plan (A3 1, A10 3)
        |
        v  per shard s (m15 ordinal order; sequential by default)
  mode (b): stream local 17-bit token stream slice ---+
  mode (a): stream local raw docs -> exact built-in   +-- same pass:
            tokenizer (normalization none, no special     validate token-for-token vs Tier-1
            insertion, byte-level tiling)                bind tokenizer/Tier-1/container/
                                                          raw/m15/seps/meta hashes
                                                          insert SEP per doc, TERM per shard
                                                          validate IDs 0..100277, no SEP/TERM
                                                          optional local --emit-tier1/--refresh-tier1
        |
        v  bounded int32 S_s buffer (N_s <= 2^30 symbols; 4 B/symbol)
  SA-IS (32-bit) -> BWT B_s -> 17-level wavelet + rank -> C table -> SA samples
        |  verify BWT inversion -> R_s -> reverse equals S_s; per-member SHA
        v
  local scratch .partial members -> deterministic XSTK1 pack (.partial)
        |  fsync -> atomic rename -> OUT.xstk; delete scratch; no partial publish
```

Invariants: (i) all input/output/scratch paths are local same-machine paths;
xsa does no network I/O and never requires a sidecar/container shipped from
another machine; (ii) the same sequential local read/pass validates hashes and
feeds the token-order build; (iii) no duplicate corpus/token-stream spool and
no cross-machine staging; only transient bounded per-shard scratch and the
explicit optional local Tier-1 emit; (iv) fail-closed named refusals before
any publish.

#### 2.6.2 Mode (a): exact built-in tokenizer mode (validated against Tier-1)

Purpose: allow the local pipeline to tokenize the local corpus without
requiring a prebuilt sidecar shipped from elsewhere, while preserving exact
Tier-1 identity and token-order semantics.

Required identity (all fail-closed, hash-bound in the token-space container):

- **Tokenizer implementation:** exactly one pinned built-in implementation
  inside the xsa binary (no runtime choice/plugin/env gate), implementing the
  bound tokenizer.json model semantics (byte-level pre-tokenizer/decoder,
  deterministic vocab/merges, normalization `none`, `add_special_tokens=false`,
  no special-token insertion). The implementation name, version and
  implementation SHA-256 are recorded in the container `manifest` and compared
  against the accepted Tier-1 reference's declared implementation/version
  (`tokenizers` `0.22.2` for the accepted A10 sidecar; A3 declares model
  identity; exact identity rule is Q10). Any difference refuses
  `TOKEN_INDEX_TOKENIZER_IMPL_MISMATCH`.
- **Tokenizer/config files:** local `tokenizer.json` and config must be
  hash- and size-identical to the accepted Tier-1 reference (`sha256`
  `18e309ad…`, `vocab_sha256` `865b2fe9…` where declared, `vocab_size=100278`);
  any mismatch refuses `TOKEN_INDEX_TOKENIZER_HASH_MISMATCH`.
- **Special token policy / docs / SEP / TERM / no-cross:** exactly the
  accepted policy: `normalization="none"`, `add_special_tokens=false`,
  `byte_fallback="exact byte-level decoder; tiling required"`,
  `eos_id=100257` and `pad_id=100277` ordinary content tokens (never
  inserted/stripped), `boundary_id=100278`/`guard_id=100279` virtual only and
  `stored_in_stream=false`, `vocab_size=100278`, content IDs `0..100277`,
  `SEP=100278` after every doc including empty, one virtual `TERM=100279` per
  document-disjoint shard, no cross-document matches, patterns content-only.
  Any policy disagreement refuses `TOKEN_INDEX_TOKENIZER_POLICY_REFUSED`.
- **What exists locally / exactness check:** the local node provides the raw
  corpus, canonical container + m15/seps/meta, tokenizer.json/config
  (vocab/merges/rules), the pinned built-in implementation in xsa, and an
  accepted local Tier-1 manifest/token stream/docs/boundaries reference.
  Exactness is checked in the same streaming pass, per document, before any
  token-order member is published:
  1. tokenizer.json/config/vocab/implementation/policy identity equals the
     accepted Tier-1 manifest (hash/size/field equality);
  2. local tokenization of every raw document content interval (per declared
     A3/A10 framing policy) produces token IDs identical, at every global
     index, to the accepted Tier-1 17-bit token stream slice;
  3. per-document token counts equal docs/token_counts; doc order is m15
     ordinal; boundaries/bitvector and byte spans select/rank equal the
     accepted Tier-1 boundary bits/docs; content hashes match;
  4. every local token decode concatenates byte-exactly to the document
     content bytes (byte-roundtrip tiling proof), no gaps/overlaps;
  5. token IDs `0..100277`, never stored SEP/TERM; EOS/PAD ordinary; no
     cross-document match is structurally possible.
  Any mismatch (one token, count, boundary, hash, policy, identity) refuses
  by name and publishes nothing. Mode (a) never falls back from mode (b) and
  never runs unless explicitly selected; there is no silent re-tokenization.
- **Local validation reference:** mode (a) requires a local accepted Tier-1
  manifest/token stream/docs/boundaries reference on the same node; if absent
  it refuses `TOKEN_INDEX_TIER1_REFERENCE_REQUIRED` (no remote fetch, no
  unvalidated publish). The reference may be the frozen accepted local
  A3/A10 sidecar at gates, or a locally emitted/refreshed XST1M001 sidecar
  (§2.6.3) with the same identity; authority/acceptance of locally emitted
  references is Q11.

#### 2.6.3 Mode (b): accepted locally built Tier-1 sidecar and ownership boundary

Purpose: consume an accepted Tier-1 sidecar built on the same local node; no
external/shipped sidecar or container dependency.

- **Consumption/validation:** `xsa token-build --input-mode tier1-sidecar
  --tokenizer-sidecar LOCAL_MANIFEST` opens the local sidecar read-only via
  `Tier1::open` fail-closed validation (schema/magic `XST1M001`/version,
  canonical files-receipts checksum, tokenizer/config/vocab hash and
  `vocab_size`, container/raw/m15/seps/meta bindings, explicit A3/A10 policy,
  17-bit stream hash/token count, IDs `0..100277` never SEP/TERM, docs token
  counts tiling, content flags). It streams the local 17-bit token stream into
  the token-order build; tokenizer is never invoked for tokenization.
- **Ownership boundary with Emender (explicit):**
  - **Emender-owned (read-only to xsa):** the Tier-1 contract/spec/schema
    (`tokenizer-sidecar-tier1-manifest-v1`, `XST1M001`), the reference reader
    `emender_byte/tier1_sidecar_reader.py`, accepted reference sidecars and
    receipts (e.g. A3/A10 under Emender paths), frozen Tier-2 assets, and the
    Emender tree. xsa never writes into these paths and refuses any output/
    emit/refresh path that resolves into them or into any bound input tree.
  - **xsa/local operator-owned:** `-o OUT.xstk`, local `-T` scratch, and (only
    when explicitly requested) local `--emit-tier1 DIR` / `--refresh-tier1
    DIR` outputs. A locally emitted Tier-1 artifact is an exact XST1M001 v1
    file set (same schema/fields/encodings/receipts/policy; no sidecar v2, no
    new fields). It is local-only and is not claimed to be an
    Emender-accepted authoritative sidecar unless Emender receipts it (Q11).
    For the first prototype, Tier-1 creation remains Emender-owned by default.
- **Optional local Tier-1 emit/refresh interface:**
  - `--emit-tier1 DIR` (with mode (b) or mode (a)): while the same local
    streaming pass already reads the token stream/tokenizes the corpus, also
    write the exact accepted Tier-1 file set into `DIR`: manifest
    (`tokenizer-sidecar-tier1-manifest-v1`, `XST1M001`, files receipts +
    canonical checksum), 17-bit LSB-first token-ID stream, boundary bitvector
    `V`, per-policy documents table, `token_counts.u32`, and content-hash
    file where the declared policy/format has it. Write to `.partial` files,
    verify sizes/hashes/tiling, fsync, then atomic publish; refuse existing
    output path; no in-place append; no v2 fields.
  - `--refresh-tier1 DIR`: require an existing local Tier-1 artifact set in
    `DIR` (or a bound reference), validate it fail-closed against the same
    tokenizer/corpus/container/policy, rebuild locally in the same pass, and
    publish only if the recomputed files/hashes are byte-identical to the
    existing accepted local set; any mismatch refuses
    `TOKEN_INDEX_TIER1_REFRESH_MISMATCH` and leaves the existing set
    untouched. Refresh never mutates an accepted Emender-owned sidecar in
    place; it writes only the operator-supplied local directory.
  - Triggering rule: xsa never auto-emits/refreshes; only explicit flags do;
    `--emit-tier1` and `--refresh-tier1` are mutually exclusive; both are
    local-only and refused if the path is non-local or inside bound/Emender
    trees (`TOKEN_INDEX_TIER1_EMIT_PATH_REFUSED`).
- **No sidecar v2 / no cross-machine transfer:** emitted or consumed Tier-1
  uses only the accepted v1 contract; xsa neither requires nor produces a
  sidecar v2. No network/remote path, no shipped artifact, no cross-machine
  copying of the token stream, boundary bits, container or output.

#### 2.6.4 Same-pass streaming pipeline, bounded local scratch, resume, accounting, scale

- **One local streaming pass per shard:** after mode/path/identity validation
  and deterministic shard planning, each shard is built in a single local
  streaming pass: (mode b) read the local 17-bit token stream slice, or
  (mode a) read the local raw corpus document content intervals and tokenize
  with the exact built-in tokenizer; append virtual SEP after each doc and
  one TERM at shard end; validate IDs/policy/no-cross; fill a bounded `int32`
  `S_s` buffer (`N_s <= 2^30`, 4 B/symbol). In the same pass, validate/bind
  SHA-256 of tokenizer.json/config/implementation, Tier-1 manifest/receipts,
  token stream slice, docs/token counts, container/raw/m15/seps/meta, and
  record pre/post hashes (no mutation). Mode (a) performs the token-for-token
  and boundary/docs/content checks in this same pass. No separate staging
  copy or remote verification pass exists.
- **No cross-machine staging / duplicate spools:** xsa never writes a copy of
  the raw corpus or a persistent second token stream. Transient local scratch
  is bounded to one shard's working set (`S_s`/`Q_s` int32 4 B/symbol, SA
  4 B/symbol, wavelet 2.2578 B/sym, SA samples 0.125 B/sym, C table
  `(σ+1)·8 B/shard`, docs 16 B/doc; observed ~23.19 GiB/shard at A10; hard
  `32 GiB/shard`, `512 GiB` total) and is deleted after publish. The only
  persistent token-stream artifact is the optional explicit local
  `--emit-tier1` set (contract files, not a second corpus). No cross-machine
  staging or shipped sidecar/container.
- **Bounded local scratch, resume, atomic publish:** `-T` scratch and output
  directory are local; per-phase scratch credit/disk preflight and refusal
  with numbers; scratch journal (plan hash + `planned→shard_written→
  shard_verified→container_packed→published`) allows shard-level resume only
  from verified local scratch with matching plan/SHA-256; never resumes from
  transferred/foreign scratch; partial/corrupt scratch is deleted and
  rebuilt; members are `.partial` and verified by header/size/SHA-256; final
  `OUT.xstk.partial` fsynced and atomically renamed; no partial container is
  published; existing output refused; no silent reshard/overwrite.
- **Deterministic shard plan:** unchanged greedy document-disjoint cap
  `2^30` in m15 ordinal order (A3 1 shard; A10 3 shards with
  virtual_bases `0 / 1,073,661,780 / 2,147,331,505`), independent of `-j`;
  never resharded silently; any other plan requires prior agreement (Q6
  confirmed).
- **Local space accounting (design projections; not authorization):** the
  local node must hold, at once or over the run, raw corpus + canonical
  container + Tier-1/tokenizer inputs + output + bounded scratch. A10 (10 GB
  path): raw 10.00 GB, container 7.78 GB, Tier-1 stream 5.22 GB + boundary
  bits 1.25 GB + docs/content/counts ~0.11 GB, core output 5.88 GB, scratch
  peak ~23.19 GiB/shard; 100 GB projected path: raw ~100 GB, container
  ~77.8 GB (recompute from actual), Tier-1 token stream ~52.2 GB + boundary
  bits ~12.5 GB + docs/content/counts ~1.1 GB, core output ~58.8 GB, scratch
  peak <= ~24 GiB/shard. These are same-node local disk requirements; no
  cross-machine transfer of these artifacts is assumed or permitted. If
  local space/scratch credit is insufficient, xsa refuses by name with
  numbers; it never stages on another machine or silently drops validity.
- **10 GB/100 GB scale path:** the same local pipeline serves 10 GB and the
  projected 100 GB path with no cross-machine transfer dependency; both are
  **gated separately** (A3/A10 gates only in the next lane; 100 GB/G4
  NOT AUTHORIZED).

---

## 3. Token-space model, document policy, and coordinates

### 3.1 Alphabet and virtual symbols

Numeric order fixed: `0 < 1 < ... < 100277 < SEP(100278) < TERM(100279)`.
Alphabet size `σ = 100280`, fixed 17-bit width. Content IDs `0..100277` are
ordinary; EOS `100257` and PAD `100277` are ordinary content tokens if they
occur in the Tier-1 stream — never stripped, never document boundaries, never
inserted EOS/PAD markers.

### 3.2 Virtual per-shard sequence (frozen Tier-2 convention)

Documents are taken in `m15` ordinal order (primary `doc_id` 0..doc_count-1).
For document-disjoint shard `s` covering a contiguous ordinal doc range:

1. For each doc in the shard in ordinal order, append its content token IDs
   from the Tier-1 17-bit stream in original order, then append one virtual
   `SEP=100278`. Empty docs contribute no content tokens and exactly one
   `SEP` (adjacent empty docs give adjacent `SEP`s).
2. After the last doc of the shard append one virtual `TERM=100279`.

`S_s` is this forward virtual sequence; `N_s = token_count_s + doc_count_s +
1`; `separator_count_s = doc_count_s`; `terminator_count_s = 1`.
Globally `N_symbols_total = token_count + doc_count + shard_count`. For A3
(1 shard) this is `833,594 + 2,209 + 1 = 835,804`. For A10 (3 shards) it is
`2,454,373,233 + 1,606,585 + 3 = 2,455,979,821`.

**TERM definition for internal shards (explicit):** a token-space container
may use internal document-disjoint shards; each shard is a
**terminator/container unit** with exactly one unique local `TERM` at its
final virtual coordinate. There is no global merged BWT and no global TERM;
global virtual coordinates are the concatenation of shard streams via 64-bit
`virtual_base` (`virtual_base_0=0`,
`virtual_base_{s+1}=virtual_base_s+N_s`). `terminator_count = shard_count`.
A shard is never split inside a document; `TERM` follows only the shard's
final `SEP` and can never appear in a next-symbol histogram. This matches
frozen Tier-2 exactly (A3 1 TERM, A10 3 TERMs) and is the basis for payload
parity checks; if Emender requires a different "unique per container"
convention it must be stated before implementation (see §10).

### 3.3 Coordinates and document starts

All token/document/virtual offsets are **64-bit unsigned** (`u64`) in the
format, even though per-shard `N_s <= 2^30` for 32-bit SA construction.

- **Global content token index** `g ∈ [0, token_count)`: 0-based index into
  the Tier-1 token-ID stream in document order.
- **Document token start:** `token_first_global[doc]` (`u64`), stored in the
  container `docs` table; `token_count[doc]` (`u32`); doc rows tile
  `[0, token_count)`.
- **Document virtual start (global):**
  `doc_virtual_start[doc] = token_first_global[doc] + doc_id + shard_index(doc)`
  because every prior document contributes one `SEP`, and every prior shard
  contributes one `TERM`. Document content occupies
  `[doc_virtual_start, doc_virtual_start + token_count)`, its `SEP` is at
  `doc_virtual_start + token_count`, and shard `s`'s `TERM` is at
  `virtual_base_s + N_s - 1`.
- `doc_id` is always the `m15` ordinal; external source docids only through
  an explicit map/hash binding (not needed for token index queries).

### 3.4 Pattern and occurrence semantics

A token pattern `P=[t1..td]`, `d >= 1`, is a nonempty sequence of content
token IDs only (`0 <= t_i <= 100277`). Empty patterns, patterns containing
`SEP`/`TERM`, and out-of-vocabulary IDs are refused `INVALID_PATTERN`.
Because `SEP` never appears inside a document content run and `TERM` only
follows the shard's final `SEP`, every occurrence of a content-only pattern is
wholly inside one document's content token range: **no cross-document match
is structurally possible**. Overlapping occurrences are counted. The next
symbol after an occurrence ending at document content end is `SEP=100278`;
next symbols are content IDs otherwise; `TERM` never follows a content token
pattern. Histograms include `SEP` explicitly and never include `TERM`.
Accounting invariants (identical to the v1 schema):
`raw_support == content_support + sep_count == sum(histogram)`,
`sep_count == histogram[100278]` when present,
`content_support = sum(count for token in 0..100277)`,
`vocab_size == 100278`; `status` is `OFF_CORPUS` (support 0), `FORCED`
(exactly one distinct next symbol, possibly `SEP`), or `FORK` (≥2 distinct
next symbols) over the **aggregate** container (sum over shards), never per
shard.

The virtual stream is used only for indexing; it is never written as a
second corpus copy in the Tier-1 content stream and never replaces Tier-1 as
the byte↔token authority.

---

## 4. Token-order index structure

### 4.1 Recommended structure: token-order FM index over `R_s`

For each shard `s`, define `R_s = reverse(S_s)` (length `N_s`; `TERM` at local
coordinate 0) and the token-order cyclic BWT `B_s` with unique smallest
`TERM`, row order lexicographic by rotation in numeric symbol order. Frozen
Tier-2 orientation is preserved exactly: build `Q_s = rotate_left(R_s, 1)`;
`SA_Q` suffix array of `Q_s`; BWT row `i` corresponds to rotation start
`SA_R[i] = (SA_Q[i] + 1) mod N_s` in `R_s`; `B_s[i] = R_s[(SA_R[i] - 1) mod N_s]`.
Equivalently, we build the token-order BWT over `R_s` with unique `TERM`.
BWT inversion must reproduce `R_s` token-for-token and reverse to `S_s`.

**Search:** for forward content pattern `P=[t1..td]`, search `reverse(P)` in
`R_s` by FM backward search. Start interval `[lo,hi)=[0,N_s)`. For
`i = 1..d` (left-to-right over `P`, prepending each token to `reverse(P)`):
`lo' = C[t_i] + rank(B_s, t_i, lo)`, `hi' = C[t_i] + rank(B_s, t_i, hi)`,
where `C[t]` is the number of symbols `< t` in `B_s` (cumulative symbol
frequencies; stored per shard in the `c_table` member) and `rank(B_s,t,pos)`
counts symbol `t` in `B_s[0..pos)`. If the interval is empty, `support_s=0`
and subsequent tokens stay empty.

**Next-symbol histogram:** after `d` steps, rows in `[lo,hi)` are the
occurrences of `P` in `S_s`, and the BWT symbols `B_s[lo..hi)` are exactly the
forward next symbols after `P` in `S_s` (including `SEP` at document end,
never `TERM`). Proof sketch: an occurrence of `P` at `S_s` position `p..p+d-1`
corresponds to the rotation of `R_s` starting at `r = N_s - (p+d)` with prefix
`reverse(P)`; its BWT symbol is `R_s[(r-1) mod N_s] = S_s[p+d]`, the forward
next symbol. `TERM` follows only a shard-final `SEP`, which a content-only
pattern cannot end at. The histogram is the exact multiset of `B_s[lo..hi)`
recovered from the wavelet matrix over the fixed alphabet `[0,100279]`; the
`TERM` count is asserted zero. `support_s = hi-lo`.

**Query complexity (independent of byte width `W` and support):** interval
search is `O(d · log σ)` rank steps per shard (`σ=100280`, 17 wavelet levels;
`C` lookup O(1)); next-symbol histogram reporting is bounded by the number of
distinct next symbols `k ≤ σ` and wavelet levels (`O(k log(σ/k) + log σ)` with
a range-reporting traversal, or `O(k log σ)` with a simple traversal).
`count` needs no histogram; `branch` all/top-k sorts only `k` distinct symbols.
There is no byte-occurrence search, no `W` term, and no occurrence enumeration
for `next-token`/`count`/`branch`. `--op query` explicitly enumerates
occurrences (output-proportional): map interval rows to rotation starts via
sampled SA/LF walks (stride 64, local `R_s` coordinates) and then to documents
and byte spans (§7.4). Total next-token cost at depth `d` across `S` shards is
`O(S · d · 17)` rank steps; for A10 (`S=3`, `d=16`) this is ~816 elementary
rank steps, versus up to millions of byte LF walks for shallow byte intervals
in the W67 byte view.

**Generality:** the index supports arbitrary pattern depth `d >= 1` (not
capped at 16); the 1..16 depth range is the adapter/eval requirement, not a
format limit. Maximum pattern tokens is a fail-closed input guard (same
`65536` bound as W67), never a truncation.

**Token LCP / suffix-link equivalents (unambiguous definitions):**

- **Token LCP** `LCP_R(i,j)` of two `R_s` rotations is the number of leading
  equal token symbols (in token units, not bytes); the adjacent token-LCP
  array is `LCP[i] = LCP_R(i-1, i)`. Token-BWT intervals are exactly the row
  ranges sharing a token prefix; their **context token length** is the prefix
  depth.
- **Token suffix link** in the token suffix tree of `R_s` maps an internal
  node for token string `aX` (`|aX| >= 2`) to the internal node for `X`
  (drop the first token; depth `|X| = |aX|-1`); depth-1 nodes link to the
  root. Token suffix links are a construction/derivation object for the
  suffix tree and are only needed if a token-χ/suffixient table is built.
- Token LCP/suffix links are **not stored** in the v1 query container: the
  wavelet FM index + `C` table + SA samples answer every exact histogram,
  support, status, and locate query without them. Storing token LCP would add
  storage without query value.

**Token-order suffixient/χ (defined; optional, not in v1 core):** a
right-maximal fork context is a nonempty content-only token pattern `P` whose
forward occurrence set has at least two distinct next symbols (including
`SEP` when `P` can end a document; equivalently its `reverse(P)` interval in
`R_s` has at least two distinct BWT symbols). A **token suffixient set**
`Suf_s` is a set of virtual token coordinates `x ∈ [0,N_s)` such that for
every right-maximal content pattern `P` and every next symbol `c` occurring
after `P`, some `x ∈ Suf_s` covers `Pc` (i.e., `Pc` is a suffix of
`S_s[0..x)`); `χ_s` is the minimum size of such a set (token-coordinate
adaptation of the Lean `coversAt`/`rightMaximal`/`requirements`/`suffixient`/
`chi` definitions, with the virtual token stream and explicit SEP boundary).
When materialized, a token-χ table follows frozen Tier-2 semantics: per-shard
32-byte entries keyed `(bwt_lo, bwt_hi, context_len)`, `child_count >= 2`,
flags `bit0=SEP present`, `bit1=content present`, sorted unique, no `TERM`;
token-χ witness positions, if ever exported, are 64-bit virtual token
coordinates `(shard_id, local, global=virtual_base+local)`, never byte
offsets. **v1 core stores no token-χ**: exact histograms/support/status do not
need it, and at A10 it is 23,477,308,341 B (80% of the frozen 29.33 GB
artifact). Adding it is a future format version (`v2`) with its own
design confirmation/gate (open question §10.1).

### 4.2 Alternatives evaluated

| Option | Structure / storage | Query cost | Assessment |
|---|---|---|---|
| **A (recommended): token-order BWT/FM + wavelet matrix + SA samples (+ C table, docs) ** | Per-shard cyclic BWT of `R_s`; 17-level wavelet matrix rank checkpoints (`2.2578 B/sym`), SA samples stride 64 (`0.125 B/sym`), `C` table (`(σ+1)·8 B/shard`), docs (`16 B/doc`). Projected core `2.383 B/sym` payload; A10 `~5.88 GB`; A3 core `~2.83 MB` (vs frozen `29.33 GB` A10 / `8.72 MB` A3 with χ). | Exact hist/support/status `O(d·log σ)` per shard, independent of `W`/support; histogram reporting bounded by distinct next symbols; locate output-proportional. | Exact at all depths, predictable storage, proven by frozen Tier-2 query oracle; directly addresses W67 shallow-context cost; no occurrence enumeration for histograms. |
| B: token-order RLBWT / xsa m1-style run-block BWT + rank dirs, adapted from xsa `qlite` | Run-length BWT with compressed block codec + rank dirs + χ. Storage depends on runs; token alphabet (17-bit heads) needs a new head codec (existing m1 Huffman head stream is byte-oriented). | Similar FM rank; existing xsa block-cached kernel could be reused. | Natural-language token BWT run density is unmeasured; wavelet is predictable and already frozen/proven. No evidence RLBWT is smaller than `2.38 B/sym` for token text. Keep as future optimization only if a measured token run census proves a win. |
| C: token suffix array + LCP + token suffixient `sA` + text oracle (sxgc `sA`-style) | Full SA (`4 B/sym` local 32-bit) + LCP/PLCP or sparse samples + χ witness set (`8 B × |Suf|`). | Pattern→interval via binary search over SA needs text access/token stream; exact next-symbol histogram needs scanning all rows in interval (`O(support)`), i.e. occurrence enumeration. | Rejected as sole index: exact histograms at all depths would enumerate support (or need a BWT/wavelet anyway), and χ minimal positions do not carry counts. |
| D: token-χ table alone (plus BWT symbols) | 32 B per fork entry; A10 `23.48 GB` (density `0.2987/sym`); A3 `6.73 MB` (`0.2517/sym`). | Fork lookup/enumeration fast when supplied a frequency structure; χ entries store no full histograms, so counts still need BWT/wavelet; local χ cannot enumerate globally FORK contexts (frozen Tier-2 v1 limitation). | Not sufficient as core; retained as optional fork/χ member only (§4.3). |
| E: token context trie / truncated n-gram table (depth ≤16) | One node per distinct token context up to depth 16 with counts; roughly `O(distinct contexts)` entries, up to `N` per depth, with high per-node overhead; no depths >16. | Very fast lookup at indexed depths. | Rejected: storage explodes, no depth generality (oracle/generality requires arbitrary depth via FM), and context counts must be rebuilt for every new tokenizer/shard plan; violates compact optional-layer goal. |
| F: radix/superband/tape/PFP construction (adapt W58/W59/W61/W63/W73/W74) | Token-ID tape parse / suffix-key radix intervals / superband suffix arrays + shared compact rank metadata (`XSRKMC01`-style) or token-PFP recursive level sort; query fans out bands. | Per-band queries plus fanout; needs a histogram structure per band (wavelet/BWT) or metadata list. | Viable **future scale construction backend** for token suffix sorting beyond per-shard SA-IS memory (Pile projection), reusing xsa bounded workspace/external-sort/rank-store patterns. Not selected for v1: A3/A10 per-shard SA-IS fits `<=32 GiB/shard` and frozen oracle plan, while token-PFP/radix needs a new trigger/prefix-free proof and scale gates. |
| G: full token text copy / suffix automaton | Copy of virtual or content token stream; SA/suffix automaton. | Fast exact counts locally. | Rejected: duplicates the corpus/token stream (violates "one canonical container/no corpus copy" and succinctness), and suffix automaton size is `O(N)` with large constants. |

### 4.3 Comparison with frozen Tier-2 and what xsa reuses/improves

**Reuse (exact semantics, oracle-proven):** symbol/document policy,
document-disjoint `2^30` shard cap, `R_s` orientation, `S_s`/`R_s` stream
definitions, 17-level wavelet matrix with 512-bit rank checkpoints, SA-sample
stride 64 in local `R_s` coordinates, token-χ entry semantics if ever built,
and the A3/A10 shard plans. With the same document-disjoint greedy plan and a
correct SA algorithm, the token-order BWT/wavelet/SA-sample payloads are
deterministic and can be compared **byte-for-byte** against the frozen Tier-2
payloads on A3 and A10 (suffix order is unique because `TERM` is unique), in
addition to exact query parity.

**xsa improvements / differences:**

1. **No χ in core v1**: exact histogram/support/status need only the FM
   wavelet; dropping the χ member reduces A10 artifact from
   `29,329,448,530 B` to projected `~5,880,252,293 B` (payload
   `5,852,140,189` + docs/C ≈ `28.1 MB`; ~5.0x smaller) and removes the
   dominant χ build phase (measured shard χ time ~`7,773 s` of `8,090 s` on
   shard 0; ~`513 s` of `610 s` on shard 2). A3 projected core ~`2.83 MB` vs
   `8.72 MB`. This is the central "compact enough for an optional
   per-tokenizer layer" argument, with honest measurement left to the gate.
2. **One distinct versioned token-space container** with embedded Tier-1/
   tokenizer/container/raw/m15/seps/meta hash bindings, per-member SHA-256,
   canonical files-receipts checksum, 64-bit global offsets, explicit
   `virtual_base`, and a 16-byte-per-doc token-start table; not SXI2 and not
   an SXI2 member.
3. **xsa integration:** same `xsa` binary, same Tier-1 fail-closed binder,
   same JSONL v1 output contract, named refusals, bounded workspace/scratch
   governor/journal/atomic publish patterns from the byte build stack.
4. **No query fallback:** if a token index is requested it is used; there is
   no silent byte-occurrence fallback. The byte path remains available as an
   explicit separate source (`--container`), unchanged.

**What xsa does not improve / honest limits:** exact token-order FM index
storage still scales `>=2.383 B/sym` (wavelet + samples) per tokenizer;
A10 core `~5.88 GB` is still a large optional artifact; shallow-context
histograms become cheap but `--op query` occurrence enumeration remains
output/support-proportional; Pile core projection `~769 GB` (+ `~3.07 TB` if
χ were included) is not deployable and is not authorized; construction still
needs a 32-bit SA per shard (or a future out-of-core token sorter).

---

## 5. Token-space container format v1 (`XSTK1`)

**Name:** xsa token-space index container, schema
`xsa-token-space-index-container-v1`, file extension `.xstk`, **magic
`XSTK1\0\0\0`** (distinct from `SXI2`). One file per tokenizer; read-only
after atomic publish; never an SXI2 shape and never accepted by the SXI2
reader (the token reader refuses `SXI2` by name, and vice versa). All fields
little-endian, all offsets `u64`, all hashes SHA-256 (32 bytes), all strings
UTF-8 length-prefixed/JSON member.

### 5.1 Layout overview

```text
offset 0     fixed header (512 B, zero-padded; §5.2)
payload      members, 8-byte aligned, in deterministic order:
               manifest (canonical JSON receipt, §5.3)
               docs (document token-start table, §5.4)
               shard_dir (shard plan, §5.5)
               for s in 0..shard_count-1:
                 c_table[s], wavelet[s], sa_samples[s]   (§5.6)
member dir   member_count * 72 B entries, sorted by member_id (§5.7)
footer       72 B: magic copy, directory_offset, directory_bytes,
             member_count, file_bytes, payload_checksum (§5.7)
```

No optional algorithm flags or members exist in v1: the only token-χ
extension is a future version (`v2`), and any unknown flag/version/member is
refused by name. `flags` v1 must be 0; nonzero refused. `input_mode_id` is a
required identity field (not an optional flag): 1 = `tier1_sidecar_local`,
2 = `builtin_tokenizer_local_validated_against_tier1`; other values refused.
The optional local Tier-1 emit/refresh path (§2.6.3) writes only external
XST1M001 files and adds no XSTK1 member.

### 5.2 Fixed header (512 B)

- `magic[8] = "XSTK1\0\0\0"`; `u32 header_version=1`; `u32 flags=0`;
  `u32 header_bytes=512`; `u32 member_entry_bytes=72`; `u64 file_bytes`;
  `u64 member_directory_offset`; `u32 member_count`; `u32 reserved0`.
- Symbol policy: `u32 vocab_size=100278`, `u32 content_min=0`,
  `u32 content_max=100277`, `u32 sep_id=100278`, `u32 term_id=100279`,
  `u32 alphabet=100280`, `u32 wavelet_levels=17`,
  `u32 rank_block_bits=512`, `u32 sa_stride=64`.
- Policy/orientation/hash ids: `u32 policy_id` (1 =
  `xsep_v1_flags1_last_partial_tail`, 2 = `xpm1_pile_seps_meta_v1`; other
  refused), `u32 orientation_id=1`
  (`reversed_shard_sequence_R_shard`), `u32 hash_id=1` (sha256),
  `u32 input_mode_id` (1 = `tier1_sidecar_local`, 2 =
  `builtin_tokenizer_local_validated_against_tier1`; other refused).
- Counts: `u64 doc_count`, `u64 token_count`, `u64 shard_count`,
  `u64 n_symbols_total`, `u64 separator_count`, `u64 terminator_count`.
- Identity block (10 × 32 B): `tier1_manifest_sha256`,
  `tokenizer_sha256`, `container_sha256`, `raw_sha256`, `m15_sha256`,
  `seps_sha256`, `meta_sha256` (zero for A3 null), `token_id_stream_sha256`,
  `docs_sha256`, `token_counts_sha256`.
- `u64 manifest_member_offset`, `u64 manifest_member_bytes`,
  `u8 manifest_member_sha256[32]`, `u32 reserved2`; remaining bytes zero and
  must be zero at open (nonzero refused).
- `payload_checksum`: canonical SHA-256 over the sorted member receipts
  (`name`, `bytes`, `sha256`; canonical JSON sorted keys/no spaces), same
  convention as Tier-1/Tier-2 manifests, stored in the `manifest` member and
  footer-verified; each member also carries its own SHA-256 in the directory.

### 5.3 `manifest` member

Canonical JSON schema `xsa-token-space-index-manifest-v1` with: header
identity/bindings; `input_mode` (`tier1_sidecar_local` or
`builtin_tokenizer_local_validated_against_tier1`); `local_pipeline`
provenance (`same_machine=true`, `cross_machine_transfer=false`,
`tier1_origin=accepted_local|locally_emitted`, `validation_reference`);
tokenizer identity (`path` basename/hash, `sha256`, `vocab_sha256`,
`vocab_size`, `config_sha256`, `implementation`, `implementation_version`,
`implementation_sha256`, `special_token_policy`); optional `local_tier1_emit`
receipt (dir label, file names/hashes matching the accepted XST1M001 contract,
not a new sidecar schema); policy name; symbol policy; orientation; doc/token/
shard/symbol/SEP/TERM counts; shard plan rows (`shard_id`, `doc_start`,
`doc_count`, `token_start`, `token_count`, `n_symbols`, `virtual_base`,
`separator_count`, `terminator_count=1`, member sizes/SHA-256s, optional future
`chi` = null); member receipts map and canonical checksum; build tool/format
version (no serving/model claim). Open requires the manifest member to agree
field-for-field with the binary header/directory and to match the bound
Tier-1 identity; disagreement refuses.

### 5.4 `docs` member

Header (`XSTD1` magic, version 1, `doc_count`, `token_count`, `row_bytes=16`) +
`doc_count` rows of 16 B: `u64 token_first_global`, `u32 token_count`,
`u32 flags` (`bit0` empty doc; other bits 0). Row index = `doc_id` (m15
ordinal). Validation: `token_first_global` strictly increasing by
`token_count` starting at 0, sum equals `token_count`; `token_count[doc]`
matches the Tier-1 token-count table (hash-bound); empty flag only when count
0; every row maps into exactly one shard by `shard_dir` doc ranges. Doc
virtual starts are derived as in §3.3; `64-bit token starts` are explicit and
checked against shard token/virtual tiling.

### 5.5 `shard_dir` member

Header (`XSHD1` magic, version 1, `shard_count`, row_bytes) + `shard_count`
rows (80 B each): `u64 doc_start`, `u64 doc_count`, `u64 token_start`,
`u64 token_count`, `u64 n_symbols`, `u64 virtual_base`,
`u64 separator_count`, `u64 terminator_count` (=1), `u32 c_table_member_id`,
`u32 wavelet_member_id`, `u32 sa_member_id`, `u32 reserved` (0). Validation:
doc ranges tile `[0,doc_count)` in order; token ranges tile
`[0,token_count)`; `n_symbols = token_count+doc_count+1`;
`separator_count = doc_count`, `terminator_count = 1`; `virtual_base_0=0`,
`virtual_base_{s+1} = virtual_base_s + n_symbols_s`,
`sum n_symbols = n_symbols_total`; `sum separator_count = separator_count`,
`sum terminator_count = terminator_count`; no doc split; cap
`n_symbols_s <= 2^30` (a single doc requiring `tokens+2 > 2^30` refuses).

### 5.6 Per-shard core members

All are new magics distinct from `XT2*` frozen files; their payload layouts
equal the frozen wavelet/SA codecs so the gate can compare payload regions
byte-for-byte with frozen Tier-2 A3/A10 files (headers differ by container
context/magic).

- **`c_table` (`XSTC1`):** magic/version/shard_id/N/sigma; `(sigma+1)` u64
  cumulative counts `C[0]=0`, `C[s+1]=C[s]+freq_s(symbol)`. Validation:
  monotone, `C[sigma]==N`, `freq(TERM)==1`, `freq(SEP)==separator_count_s`,
  `sum freq(0..100277)==token_count_s`; exact match to BWT symbol counts.
- **`wavelet` (`XSTW1`):** magic/version/shard_id/N/`sigma=100280`/
  `levels=17`/`rank_block=512`/reserved; 17 × u64 zeros counts; then per level
  (MSB→LSB stable partition) LSB-first packed bitvector `ceil(N/8)` bytes and
  `ceil(N/512)` little-endian u32 cumulative-rank blocks. Bit padding zero;
  rank blocks monotone; final zero totals consistent; readable APIs:
  `access(i)`, `rank_symbol(sym,pos)`, `range_freq(lo,hi,sym_lo,sym_hi)`,
  `next_symbol_histogram(lo,hi)`. No normalization; exact integer counts.
- **`sa_samples` (`XSTS1`):** magic/version/shard_id/N/`stride=64`/reserved/
  `count=ceil(N/64)`; `u64` values `SA_R[64*k]` in shard-local `R_s`
  coordinates `[0,N)`. Validation: count formula, every value `<N`, sampled
  rows deterministic from SA construction; full sample set is checked against
  the frozen Tier-2 A3/A10 payloads in the gate and spot-checked against LF
  mapping on synthetic fixtures.
- **Optional future `token_chi` (`XSTC2`/v2 only):** not present in v1. If
  later authorized, 32-byte entries `(u64 bwt_lo, u64 bwt_hi, u64 context_len,
  u32 child_count, u8 flags, 3 pad)` sorted unique by full key with frozen
  Tier-2 invariants; container version bumps, so v1 readers refuse it by
  name.

### 5.7 Directory, footer, atomic publish, resume

- **Directory entries (72 B):** `u32 member_id`, `u32 codec`, `u32 flags`,
  `u32 reserved`, `u64 offset`, `u64 bytes`, `u64 count`, `u32 reserved2`,
  `u8 sha256[32]`. Member IDs deterministic: 1=`manifest`, 2=`docs`,
  3=`shard_dir`; shard `s` base `16+8*s`: `+0 c_table`, `+1 wavelet`,
  `+2 sa_samples` (`+3 token_chi` reserved v2). Directory sorted by
  `member_id`; offsets 8-byte aligned, non-overlapping, within file, no gaps
  except zero alignment padding; no unlisted trailing bytes.
- **Footer (72 B):** magic copy `"XSTK1\0\0\0"` (8 B), `u64
  directory_offset`, `u64 directory_bytes`, `u32 member_count`,
  `u32 reserved` (0), `u8 payload_checksum[32]`, `u64 file_bytes` = 72 B
  (8-byte aligned). Open validates header/directory/footer agreement, file
  size, and recomputes the payload checksum from member SHA-256s.
- **Build/publish:** write `<out>.xstk.partial` in output directory; build
  shards as internal scratch `shard_s.*.partial` files under `-T` scratch;
  verify per-shard headers/sizes/SHA-256 and invariants; pack members in
  deterministic order into the container (single streaming concatenation,
  no extra full copy beyond `-T` scratch); fsync + atomic rename to `<out>.xstk`;
  remove scratch; refuse existing output path by name; never append to a
  published container. All scratch/output paths are local same-machine paths;
  optional `--emit-tier1`/`--refresh-tier1` writes the exact accepted
  XST1M001 v1 file set to an operator-owned local directory only, never into
  bound input/Emender-owned paths (§2.6.3).
- **Resume:** scratch journal (JSONL + plan hash) records
  `planned→shard_written→shard_verified→container_packed→published`; resume
  only reuses scratch shard files whose plan hash and SHA-256 verify, never
  published containers; never reshard silently; any partial/corrupt scratch
  is deleted and rebuilt. No partial container is ever published.

### 5.8 Versioning, update, corruption

- **Version:** header major `header_version=1`; unknown major refused
  `TOKEN_INDEX_UNSUPPORTED_VERSION`. v1 member set fixed; new members
  (including token-χ) require a version increment and a new design
  confirmation/gate. No legacy reader and no silent fallback to the byte path.
- **Update:** artifacts are immutable and content-bound; no in-place update.
  A new Tier-1 manifest/tokenizer/container/raw stream yields a new sidecar
  (or a new mode (a) tokenizer identity) and new token container; rebuild is
  deterministic. The canonical byte container is never rebuilt for a new
  tokenizer. Mode (a) and mode (b) with the same tokenizer/Tier-1/corpus
  identity produce identical core payload hashes; the manifest/header
  `input_mode` records which local input path built the container.
- **Checksum/corruption:** per-member SHA-256 + canonical member-receipts
  checksum + identity block; open verifies all fail-closed before any query
  record. Query-time structural checks (bounds, monotone rank blocks,
  `C`/alphabet/symbol constraints, TERM absence, accounting) turn corruption
  into a hard error. Published containers must remain immutable while loaded
  (same assumption as the SXI2 `qlite` reader); concurrent modification is
  outside the contract.

---

## 6. Query API / CLI and output contract

### 6.1 Product surface (one binary, explicit source)

Byte behavior unchanged; no new binary; same `xsa` binary. Recommended
commands:

```sh
# Mode (b): build from an accepted locally built Tier-1 sidecar (same node)
xsa token-build --input-mode tier1-sidecar \
                --tokenizer-sidecar LOCAL_MANIFEST \
                [--container C] -o OUT.xstk \
                [-T SCRATCH] [-j N] \
                [--emit-tier1 DIR | --refresh-tier1 DIR]

# Mode (a): exact built-in tokenizer, validated token-for-token against a
# local accepted Tier-1 reference before publishing (same node)
xsa token-build --input-mode builtin-tokenizer \
                --tokenizer TOKENIZER_JSON --tokenizer-config CONFIG_JSON \
                --validate-against-tier1 LOCAL_MANIFEST \
                [--container C] -o OUT.xstk \
                [-T SCRATCH] [-j N] \
                [--emit-tier1 DIR | --refresh-tier1 DIR]

# query (existing product surface, explicit source selection; unchanged)
xsa token-view --token-index OUT.xstk --tokenizer-sidecar MANIFEST \
               --patterns FILE [--op next-token|count|branch|query] \
               [--patterns-format lines|jsonl] [--jsonl] [--limit N] \
               [-k N] [--repeat N] [-j N] [--exact-budget N]
```

- **Build input-mode selection is explicit and exclusive:** `--input-mode
  tier1-sidecar` requires `--tokenizer-sidecar`/`--tier1-manifest` (local
  accepted Tier-1 sidecar); `--input-mode builtin-tokenizer` requires
  `--tokenizer` (tokenizer.json), `--tokenizer-config`, and
  `--validate-against-tier1` (local accepted Tier-1 reference), and does not
  accept `--tokenizer-sidecar` (no ambiguous mixing). Both/neither mode or
  cross-mode flags ↔ `TOKEN_INDEX_INPUT_MODE_REQUIRED`; unknown modes refused.
  Mode (a) is the only path that invokes a tokenizer; there is no silent
  re-tokenization and no fallback between modes.
- `--tokenizer-sidecar` / alias `--tier1-manifest` is required at query for
  fail-closed binding and byte-span mapping (must match embedded manifest/
  tokenizer/container hashes). `--container`/`--corpus`/`--docs-map` are
  optional assertions at build/query only; they must match the manifest/
  index binding (mismatch refuses). All build inputs, `-T` scratch, optional
  `--emit-tier1`/`--refresh-tier1` dirs and `-o` output are local
  same-machine paths (no remote/network scheme; non-local/missing paths
  refuse).
- **Optional local Tier-1 emit/refresh:** `--emit-tier1 DIR` and
  `--refresh-tier1 DIR` are optional, mutually exclusive, local-only, and
  write only the exact accepted XST1M001 v1 file set to an operator-owned
  directory (§2.6.3); no sidecar v2; never write into bound input/Emender-
  owned/canonical/frozen paths.
- Source selection at query is explicit and exclusive: exactly one of
  `--container C` (existing byte-occurrence view, unchanged) or
  `--token-index OUT.xstk`. Both or neither → named refusal;
  `--token-index` never falls back to byte enumeration; `--container` never
  uses a token index.
- `-j` is scheduling only; `--repeat N` asserts identical answers; `-T` is
  local scratch; `-o`/`--out`; unknown/legacy options refused by name. No env
  gate or algorithm flag selects input mode/sharding/χ/sampling/legacy
  behavior.
- `--exact-budget N`: fail-closed cost guard. Byte path (unchanged): refuses
  when byte interval width `W>N` (`EXACT_BUDGET_EXCEEDED byte_interval_width=…`).
  Token-index path: histograms/support/status never enumerate occurrences, so
  the guard applies only to operations that locate/enumerate rows (`--op
  query`): if support > N, refuse `EXACT_BUDGET_EXCEEDED support=… budget=…`.
  Never sampling, never truncating a histogram.

### 6.2 Operations

All share the exact token-order engine; one JSON object per input pattern in
input order; `type:"token_view"`, `op`, `pattern_id`, `pattern`:

- `next-token`: exact full `next_symbol_histogram` (ascending numeric token
  keys, including `SEP`, never `TERM`), `status`, `raw_support`,
  `content_support`, `sep_count`, `vocab_size`.
- `count`: exact support/SEP/status fields; no histogram (identical to W67
  `count` shape).
- `branch`: exact branch list; optional `-k N` top-N by `(-count, token_id)`
  with explicit `other` accounting and `truncated` flag (default all exact;
  never a truncation of `next-token`).
- `query`: exact occurrence records `{pos,end,doc_id,token_global_index,
  token_index_local,next_symbol,end_is_doc_end}` where `pos`/`end` are exact
  byte spans mapped via Tier-1 sidecar (or null/omitted only if no span
  requested; design requires Tier-1 so spans are exact), `taken`/`truncated`
  under `--limit` (output cap only, never changes support). Occurrence
  enumeration is explicit, output-proportional, and guarded by
  `--exact-budget`/`--limit`.

### 6.3 Schema compatibility (`sxgc-arch-b-token-view-next-token-schema-v1`)

**Compatibility definition:** the token-index source emits the exact v1 field
set in the exact v1 order and preserves all contract semantics:

`type, op, pattern_id, pattern, status, raw_support, content_support,
sep_count, vocab_size, byte_interval_width, byte_spelling_len, rows_located,
lf_steps, max_lf_steps, rejected_start, rejected_end,
rejected_token_mismatch, rejected_cross_doc, rejected_out_of_range,
sidecar_rank_calls, sidecar_token_reads, query_us_cold, query_us_warm[, op
suffix: next_symbol_histogram | branches/other/truncated | occurrences/taken/
truncated]`.

- Contract fields (`type/op/pattern_id/pattern/status/raw_support/
  content_support/sep_count/vocab_size/next_symbol_histogram`) are identical
  in name, order, semantics, and accounting invariants.
- Byte-path instrumentation fields truthfully report **zero byte-path work**
  for the token-index source: `byte_interval_width=0`, `byte_spelling_len=0`,
  `rows_located=0` (for `next-token`/`count`/`branch`; no occurrence rows are
  located), `lf_steps=0`, `max_lf_steps=0`, `rejected_*=0`,
  `sidecar_rank_calls`/`sidecar_token_reads` = actual counts of Tier-1
  sidecar calls made during the query (0 for pure token-space
  histogram/support/status queries; for `--op query` span mapping, the actual
  rank/select calls); `query_us_cold`/`query_us_warm` = token-index query
  latency. No
  field is added, renamed, or reordered; no schema bump is required.
- Token-index-specific instrumentation (shards queried, per-shard intervals/
  supports, wavelet rank steps, distinct histogram symbols, index open/
  validation milliseconds, peak RSS, fds) is journaled on stderr
  (`TOKEN_VIEW_OPEN source=token_index ...`, `TOKEN_VIEW_STATS ...`) rather
  than added to the record. If Emender prefers index counters in JSONL, that
  is a schema version bump (open question §10.2).
- Batch JSONL behavior identical to W67: validate all patterns once per batch
  process before any output, one startup binding validation per process, one
  object per input in input order, deterministic answers (`--repeat` asserts
  equality), invalid line refuses the whole batch `INVALID_PATTERN` with no
  output record.

### 6.4 Byte↔token mapping via Tier-1

For token-index queries, a pattern is already token IDs; no tokenizer
spelling decode is needed for matching. For `--op query` byte spans and any
span-returning API:

- `doc_id` and local token offset come from the located virtual coordinate
  and the embedded `docs`/`shard_dir` tables; global content token index
  `g = token_first_global[doc] + local_offset`.
- Exact byte start is `select1(V, g)` on the Tier-1 boundary bitvector `V`
  (the byte of the `g`-th content-token start); exact byte end is
  `select1(V, g+d)` unless the occurrence ends at the document's last token,
  in which case it is `content_end[doc]` from the Tier-1 sidecar policy.
- `Tier1::open` validates `V`, docs, counts, m15, seps/meta and policy; the
  mapping validates `V[start]=1`, `rank1(start)=g`, `content_start <= start <
  end <= content_end`, and token IDs at `g..g+d-1` equal `P`. No byte FM
  search, no tokenizer invocation, no re-tokenization.
- Implementation seam: a read-only `select1`/boundary accessor on the
  existing `Tier1` reader (no change to binding/refusal semantics).

### 6.5 Optional derived layer policy

- The canonical byte container remains the shared index; the token-space
  container is an **optional derived per-tokenizer layer** built only on
  request from an accepted Tier-1 sidecar. Byte queries never require it; it
  never replaces SXI2 or Tier-1; it is never auto-built or silently kept in
  sync.
- One product surface: `xsa` binary, explicit source switch; no daemon/serving
  claim; batch single-process only.
- A token container is bound to exactly one tokenizer+Tier-1+container triple;
  multiple tokenizers produce multiple independent optional containers over
  the same canonical byte container (no per-tokenizer byte container, no
  duplicated corpus, no second token stream copy in the container beyond the
  derived index structures).

---

## 7. Build algorithm, phases, and flags-free constraints

### 7.1 Recommended v1 algorithm (fixed, deterministic, no alternate builders)

1. **Local preflight, explicit mode, open/validate Tier-1** (fail-closed,
   §2.2/§2.6): exactly one of mode (a) or mode (b); all bound input/scratch/
   output paths local same-machine paths; validate Tier-1 manifest/identity/
   policy/container/tokenizer bindings; in mode (a) verify tokenizer.json/
   config/vocab hash, built-in implementation identity and special-token
   policy against the accepted local Tier-1 reference; compute/record
   pre-build hashes (same local pass; no remote fetch/shipped artifact).
2. **Plan document-disjoint shards** in m15 ordinal order greedily: add docs
   until the next doc would make `N_s = tokens_s + docs_s + 1 > 2^30`; start a
   new shard; a single doc with `tokens+2 > 2^30` refuses
   (`TOKEN_INDEX_DOC_EXCEEDS_SHARD_CAP`). 64-bit global doc/token/virtual
   offsets. A3 → 1 shard, A10 → 3 shards with the frozen plan bases
   (`virtual_base 0 / 1,073,661,780 / 2,147,331,505`). Plan is deterministic
   and independent of `-j`.
3. **Per shard (sequentially by default; `-j` parallelizes phases inside a
   shard, not output; same local streaming pass):**
   - **Mode (b):** read the local Tier-1 17-bit token stream slice for the
     shard's doc range; **Mode (a):** stream the local raw corpus document
     content intervals (per declared A3/A10 framing policy) through the exact
     pinned built-in tokenizer. In the same pass bind/validate tokenizer/
     Tier-1/container/raw/m15/seps/meta hashes; in mode (a) also compare
     token-for-token and per-doc counts/boundaries/content hashes/byte-
     roundtrip tiling against the accepted local Tier-1 reference before any
     member is written; any mismatch refuses by name.
   - Fill a bounded `int32` buffer (4 B/symbol); validate every ID `<=100277`
     and never `SEP`/`TERM`; insert `SEP` after each doc and one `TERM` at
     shard end; assert `N_s` matches plan and `<=2^30`.
   - Optional local emit/refresh: if explicitly requested, in the same pass
     write/verify the exact accepted XST1M001 v1 file set to the operator-
     supplied local directory (no sidecar v2, no write into bound/Emender
     paths; `--refresh-tier1` publishes only byte-identical local artifacts).
   - Build `Q_s = rotate_left(reverse(S_s),1)` and a 32-bit SA-IS suffix
     array (`libsais`-compatible algorithm or a Rust SA-IS; exactly one
     implementation selected at implementation time, no runtime choice). SA
     order is unique (unique `TERM`), so any correct SA-IS yields identical
     BWT/wavelet payloads.
   - Write `sa_samples` (`SA_R` at rows `64*k`, local `R_s` coordinates);
     compute BWT `B_s[i] = R_s[(SA_R[i]-1) mod N_s]`; free `SA`/`Q` buffers.
   - Build the 17-level wavelet matrix and rank blocks; verify BWT inversion
     reproduces `R_s` and reverse equals `S_s` (exact token equality); write
     `wavelet`; compute `C` table and validate symbol frequencies
     (`TERM=1`, `SEP=docs`, content sum `tokens`); write `c_table`.
   - (No token-χ in v1; if future v2 includes it, build from SA/LCP suffix
     tree with bounded external sort/merge as in G3/W73/W74 patterns.)
   - Write each scratch member as `.partial`; verify header/size/SHA-256;
     journal phase wall/RSS/counters; free large buffers before next phase.
4. **Pack container** deterministically (member order, directory, footer,
   manifest receipts with `input_mode`/local-pipeline provenance), fsync,
   atomic rename; remove scratch; record actual bytes, wall, peak RSS, local
   scratch peak, emitted/refreshed Tier-1 bytes/hashes, load average, and
   verify Tier-1/container/tokenizer hashes unchanged after build.
5. **Mutations/refusals:** no write inside container/Tier-1/Tier-2/Emender/
   canonical paths; no output unless all shards verified; existing output
   refused; scratch credit/disk guard with numbers; named refusals at every
   gate; no cross-machine staging/network I/O; no duplicate corpus spool.

### 7.2 Phases/seams (proposed for a later authorized implementation lane)

Design-only; no file edits in W77. Proposed seams:

- `xsa/src/token_index.rs` (new): `.xstk` format structs/reader/writer, open
  validation, per-shard wavelet/rank/`C` access, FM backward search,
  histogram/status/accounting, locate mapping, JSONL record emission.
- `xsa/src/token_build.rs` (new): `token-build` subcommand, explicit local
  input modes (a)/(b), shard planner, same-pass streaming pipeline, local
  Tier-1 emit/refresh (or split into `tier1_emit.rs`), scratch/journal/atomic
  publish, named refusals.
- `xsa/src/builtin_tokenizer.rs` (new, mode (a)): single pinned exact
  built-in tokenizer implementation for the bound tokenizer.json model
  (byte-level pre-tokenizer/decoder, deterministic vocab/merges, normalization
  `none`, `add_special_tokens=false`, byte-roundtrip tiling), implementation
  identity/hash, per-document tokenization and token-for-token/boundary/docs
  validation helpers; no runtime choice/plugin/env gate.
- `xsa/src/token_sa.rs` (new): bounded 32-bit SA-IS per shard (or a pinned
  vendored Apache-2.0 `libsais` if selected at implementation; one choice,
  not a flag).
- `xsa/src/tier1.rs`: read-only accessors only (`total_tokens`, doc/token
  table iteration, `select1` boundary for span mapping); binding/refusal
  semantics unchanged; optional local Tier-1 emit reader-side helpers must
  not change accepted validation semantics.
- `xsa/src/token_view.rs`: add `--token-index` source dispatch and record
  emission; byte source path unchanged.
- `xsa/src/main.rs`: register modules, `token-build` dispatch, usage text.
- Tests/gates: `xsa/tests/token_index.py` (A3/A10 parity, refusals, schema,
  spans, batch), `xsa/tests/token_index_fixture.py` (synthetic fixtures),
  `gates/token_index_parity.py`, receipts under
  `gates/receipts/architecture-b/token-index-w78/` (future lane).
- Untouched: `xsa/src/sxi2.rs`, `qlite.rs`, byte `build*.rs`/range paths,
  SXI2 v10 format/members, Tier-1/Tier-2 assets, Emender tree.

### 7.3 Flags-free single-build constraints

- One build algorithm and one shard policy (document-disjoint, cap `2^30`,
  greedy m15 ordinal) for v1; two explicit input modes (a)/(b) are identity
  and input selections, not algorithm flags; no `--legacy`, no `--no-chi`, no
  `--shards`, no environment gate, no alternate builder/fallback; stale/
  unknown options refused by name.
- `-j N` and `-T DIR` affect scheduling/scratch only; output bytes are
  identical for any `-j` (gate asserts output SHA equality and determinism;
  `--repeat` asserts identical query answers). Mode (a) and mode (b) over the
  same tokenizer/Tier-1/corpus identity produce identical core payloads
  (manifest `input_mode` differs).
- Bounded workspace per phase; one full shard's arrays at most `~24 B/symbol`
  peak; per-shard `<=32 GiB` hard, total `<=512 GiB` hard (frozen gates);
  local scratch/output paths only.
- No spool of a second corpus/token stream and no cross-machine staging; no
  stored bytes; virtual `S_s` exists transiently per shard and is deleted
  after publish; the only persistent token-stream artifact is the explicit
  optional local `--emit-tier1` contract file set; the container stores only
  index structures and doc table (plus derived doc table not a content
  stream copy).
- Atomic publish, no partial artifact, no silent reshard/overwrite; local
  scratch cleanup and disk/credit refusals with numbers; no network I/O or
  remote fetch.

---

## 8. Gate and budget plan

### 8.1 Stage sequence (A3 first, fail-closed)

Gate scripts are for a future authorized implementation lane; W77/W77b run no
gate. Reuse W67 accepted pattern sets/inputs read-only so parity is directly
comparable:

- **G0 (W77/W77b):** this revised design confirmation accepted/bound
  (including Emender Q1–Q9 answers and the same-machine local pipeline). No
  prototype/build before approval.
- **G1 synthetic fixtures (mandatory before A3):** brute-force token-order
  oracle on tiny virtual streams: single-token docs, multi-token docs, empty
  docs, adjacent empty docs, duplicate docs, doc ending at SEP, EOS `100257`
  as ordinary content, PAD `100277` ordinary, high IDs near `100277`,
  cross-document non-match ("would cross if boundaries ignored"), off-corpus,
  multi-shard fixture with explicit `virtual_base` (TERM per shard, no
  match across shards/TERM, SEP at doc ends, aggregate FORCED-in-each-shard
  but FORK-globally, one-shard-only, L>1 locate `N_s - j - L`/end `N_s - j`),
  refusals; compare SA/BWT/wavelet/`C`/SA samples/query answers exactly. Add
  local-pipeline fixtures: mode (b) local sidecar; mode (a) fixture tokenizer
  exact match + one-token/count/boundary/content-hash/policy/impl/hash
  mismatches refusing by name; missing/nonlocal/ambiguous input-mode flags;
  optional local `--emit-tier1`/`--refresh-tier1` roundtrip and path/ownership/
  refresh-mismatch refusals; deterministic shard plan and `-j` invariance.
- **G2 A3 parity (first real stage):** A3 Tier-1 `db74eee6…`; accepted A3
  report 19 patterns + 11 canonical vectors + framing probe `[218]`
  (expected `OFF_CORPUS`, width 2,208→index `OFF_CORPUS`); optional
  predeclared A3 depth 1..16 sample from the frozen A3 oracle (extend the
  19-pattern/report set while keeping expected values frozen and read-only);
  5 refusals (invalid SEP token, empty pattern, out-of-vocab, stale container
  hash, wrong A3/A10 pairing), plus token-index refusals (corrupted member
  SHA, wrong magic/version, truncated file, docs/shard gap, TERM in symbol
  table, stored ID `>=100278`, wrong policy) and local-pipeline refusals
  (`TOKEN_INDEX_INPUT_MODE_REQUIRED`, `_TOKENIZER_HASH_MISMATCH`,
  `_TOKENIZER_IMPL_MISMATCH`, `_TOKENIZER_POLICY_REFUSED`,
  `_TOKENIZER_MISMATCH`, `_TIER1_REFERENCE_REQUIRED`,
  `_NONLOCAL_INPUT_REFUSED`, `_TIER1_EMIT_PATH_REFUSED`,
  `_TIER1_REFRESH_MISMATCH`). Run **both local modes** on A3: mode (b) from
  the accepted local A3 Tier-1 sidecar; mode (a) built-in tokenizer +
  tokenizer.json/config validated token-for-token against the accepted local
  A3 Tier-1 before publishing; assert both modes produce identical core
  payload hashes and exact query parity. Compare every record to frozen
  Tier-2 oracle: `status`, `raw_support`, `content_support`, `sep_count`,
  full `next_symbol_histogram` incl. SEP, `TERM` absence, ascending order,
  accounting. Also compare A3 per-shard wavelet/SA-sample **payload hashes**
  to frozen A3 Tier-2 (`d6edc043…`, `f6080ef7…`); if exact, assert equality;
  either way query parity is required. If mode (b) emit/refresh is exercised,
  assert emitted Tier-1 token stream/bits/docs/counts/manifest hashes equal
  the accepted A3 sidecar (or refuse on any difference) and no Emender-owned
  path is written. No mutation (22-path stat snapshot precedent: Tier-1
  manifests/files, Tier-2 manifests/shards, canonical vectors, query eval
  report, A10 oracle JSONL, tokenizer, sample inputs; `changed_paths: []`;
  Tier-2 shards never re-hashed/written). If any mismatch/refusal fails, stop;
  no G3.
- **G3 A10 parity sample:** A10 Tier-1 `15cf7a5c…`; accepted 42-pattern
  oracle set (`a10_pattern_oracle.jsonl`, cross-checked to query eval report
  and canonical A10 vectors) + predeclared depth 1..16 sample
  (`a10_depth_sample_v1.json`, 39 patterns) = 81 patterns as W67, plus
  predeclared **shallow-wide** patterns (e.g. token id `0`, expected from
  frozen oracle) to demonstrate no `W` dependence; SEP/doc-boundary probes
  (SEP-next, SEP-only FORCED, doc-end, cross-doc non-match, empty docs);
  refusals: wrong policy, missing `map.meta`, invalid SEP token, plus index
  corruption/version/binding and local tokenizer/mode/local-path/emit-path
  refusals. Run both local modes on A10: mode (b) from the accepted local
  A10 Tier-1 sidecar; mode (a) built-in tokenizer validated token-for-token
  against accepted local A10 Tier-1 (same-pass hash binding); assert equal
  core payload hashes and exact query parity; record local disk/scratch/
  tokenization cost; no cross-machine staging/transfer. Compare exact
  status/support/full histogram/SEP/content accounting/no TERM; aggregate
  shard sums equal frozen multi-shard oracle. Compare A10 per-shard wavelet/
  SA-sample payload hashes to frozen Tier-2 payloads where the same shard
  plan is used; query parity required regardless.
- **G4 optional-layer go/no-go:** operator/Emender review of G2/G3 cost and
  parity; decide whether the optional per-tokenizer layer is useful/compact
  enough. No automatic G4 100 GB/Pile, serving, generation/task, or adapter
  claim.

### 8.2 Measurements required per stage

Build: wall (`time`), CPU/wall/occupancy, peak RSS (GNU/`VmHWM`), load
average, local scratch/work disk peak, output bytes, emitted/refreshed local
Tier-1 bytes/hashes if any, per-phase times, χ entries (0 or future), shard
plan actual, thread count (`-j` invariance SHAs), mode (a) built-in
tokenization time vs mode (b) stream-read time, same-pass hash/validation
time, local input paths, exact pins; assert no network/cross-machine staging.
Query: cold/warm latency mean/median/p95/max grouped by depth 1..16 and by
support/histogram distinct-symbol size; startup validation time; peak RSS/
RSS start/end; open fds; per-shard fanout (`shards_queried`), rank steps,
distinct histogram symbols, rows located for `query`, `lf_steps/max_lf_steps`
for locate, exact-budget refusals. Baselines recorded alongside, not asserted
as serving claims: frozen Tier-2 query eval A3 mean `1.21 ms` (lazy load
`0.0003 s`), A10 mean `2.33 ms` (lazy load `0.0005 s`); W67 xsa byte view
A3 wall `0.72 s` / startup `138 ms` / peak `57.8 MB`; A10 startup `11.11 s`
/ cold mean `1.957 s` / peak `1.002 GB`; A3 `8,723,133 B`/`χ210,352`/`31.8 s`;
A10 `29,329,448,530 B`/`χ733,665,882`/`3.71 h`/`23.19 GiB/shard`.

### 8.3 Frozen gates, targets, and go/no-go

Frozen Tier-2 gates remain binding where applicable (A3: target
`8,859,523 B`, hard `28,737,805 B`, `60 s / 300 s`, `1 GiB`; A10: target
`26,033,386,103 B`, hard `84,443,495,226 B`, `4 h / 12 h`, `32 GiB/shard`,
`512 GiB` total). **If measured storage exceeds the declared target, an
explicit amendment like G3 is required; never a silent relaxation.** For the
v1 core (no χ) the xsa design target is stronger:

- **Target (core v1, proposed):** A10 storage `<= 8 GB` (projected
  `~5.88 GB`), build wall `<= 4 h` (projected `~0.3–0.6 h` by removing χ
  phase; must be measured; both local modes (a)/(b) must meet it), peak RSS
  `<= 32 GiB/shard`, query next-token warm p95 well below the byte-view
  wide-context cost (to be recorded; no serving threshold frozen here).
  **Hard (frozen):** storage `84,443,495,226 B`, wall `12 h`, RSS
  `32 GiB/shard` / `512 GiB` total, zero correctness or refusal failures, no
  mutation. Local pipeline is fail-closed: any silent re-tokenization,
  cross-machine/remote dependency, non-local path, or local disk/scratch
  overcommit refuses by name and is NO-GO.
- **Optional-layer go/no-go:** **GO** if (a) A3 and A10 parity exact on all
  accepted patterns/depths 1..16/SEP/doc/accounting/refusals in **both local
  modes (a)/(b)** and mode (a) validated token-for-token against accepted
  Tier-1, (b) no accepted asset mutation, (c) A10 core storage `<= 8 GB` and
  build `<= 4 h` at `<= 32 GiB/shard` with local disk/scratch accounting, and
  (d) query next-token latency is recorded honestly and shallow-wide patterns
  no longer depend on `W`. **CONDITIONAL/AMEND** if storage is between
  `8 GB` and the frozen hard bound or build is between `4 h` and `12 h`:
  report and require explicit operator/Emender amendment (like G3) before
  calling the layer optional-but-recommended. **NO-GO** if any parity/refusal
  fails, storage exceeds the frozen hard bound, build exceeds `12 h`, any
  shard exceeds `32 GiB` or total `512 GiB`, local pipeline/cross-machine
  invariant fails, or the artifact cannot be bound/validated fail-closed. If
  χ is required in a later version, its measured A10 storage/build must be
  judged against the frozen `29.33 GB / 3.71 h` baseline with a fresh
  amendment.
- **Honest baseline comparison:** the core v1 target claims only that exact
  histograms/support/status require no χ and no byte enumeration; it must
  report actual storage/build/query against the frozen `29 GB / 3.7 h`
  Tier-2 baseline and the W67 byte-view latency/RSS; if measured results are
  worse than projected or not clearly below the baseline, say so and do not
  call the layer compact.

### 8.4 Resource/disk projections (design estimates; not authorization)

| Corpus | N symbols | Shards | Core payload+docs+C (projected) | With χ (frozen Tier-2 actual/projection) | Build wall baseline | Status |
|---|---:|---:|---:|---:|---:|---|
| A3 | 835,804 | 1 | ~2.83 MB | 8,723,133 B (actual) | 31.8 s G1 / 0.30 s compiled | Gate target; not built in W77/W77b |
| A10 (10 GB) | 2,455,979,821 | 3 | ~5.88 GB (actual core payload sum `5,852,140,189` + docs/C `28,112,104` = `5,880,252,293 B`) | 29,329,448,530 B (actual, 3.71 h, 23.19 GiB/shard) | 3.71 h actual (with χ); core projected `~0.3–0.6 h` | Gate target; not built in W77/W77b |
| 100 GB (projected) | 24,559,798,203 | 23 | ~58.8 GB | ~293.6 GB measured-density; frozen target `260,333,860,952 B` / hard `844,434,948,428 B` | frozen target 40 h / hard 120 h | **NOT AUTHORIZED** (G4) |
| Pile full (projected) | 321,220,253,779 | 300 | ~769 GB | ~3.84 TB measured-density; frozen target `3.405 TB` / hard `11.044 TB` | frozen target 500 h / hard 1500 h | **NOT AUTHORIZED**; host free space below hard bound |

**Local-node disk/space accounting (same-machine pipeline; design projections):**

| Corpus | Local raw corpus | Local SXI2 container | Local Tier-1/tokenizer inputs | Core XSTK1 output | Bounded local scratch peak | Cross-machine transfer |
|---|---:|---:|---:|---:|---:|---|
| A3 | 3.96 MB | 3.50 MB | boundary 0.49 MB + token stream 1.77 MB + docs/counts ~0.9 MB | ~2.83 MB | small (<~0.1 GB) | none |
| A10 (10 GB) | 10.00 GB | 7.78 GB | token stream 5.22 GB + boundary 1.25 GB + docs/content/counts ~0.11 GB | 5.88 GB | ~23.19 GiB/shard (frozen observed); hard 32 GiB/shard | none |
| 100 GB (projected) | ~100 GB | ~77.8 GB (recompute) | token stream ~52.2 GB + boundary ~12.5 GB + docs/content/counts ~1.1 GB | ~58.8 GB | <=~24 GiB/shard (cap-bound) | none |

All of these are local same-machine paths; the local node must have free disk
for inputs + output + bounded scratch, and preflight refuses with numbers if
not. No cross-machine staging, remote fetch, or shipped sidecar/container is
assumed or permitted. These projections scale A10 measured densities/units and
must be recomputed from the actual Tier-1 manifest before any future build;
they are not a launch authorization or a serving/scale claim. Only A3/A10
gates are proposed for a future lane.

---

## 9. Implementation phases, risks, and remaining questions

### 9.1 Proposed phases (all after W77/W77b approval; none authorized now)

- **P0 (W78 design acceptance):** bind W77b revised design confirmation
  (including Emender Q1–Q9 resolved constraints and local pipeline modes
  (a)/(b)); freeze format constants (including `input_mode_id`), schema
  compatibility decision, shard plan, and gates.
- **P1 (format + fixture):** `XSTK1` reader/writer structs, fail-closed open
  validation, synthetic brute-force fixtures (§8.1 G1), including local
  mode/path/ownership/refusal fixtures and exact built-in tokenizer fixture;
  no real-data build.
- **P2 (A3 parity/cost):** builder (SA-IS + wavelet + samples + C + docs)
  plus both local modes (mode (b) accepted local A3 Tier-1; mode (a) exact
  built-in tokenizer validated token-for-token against accepted A3 Tier-1),
  G2 exact parity/refusals/no-mutation/cost, payload hash compare, optional
  local emit/refresh gate, no cross-machine transfer.
- **P3 (A10 parity/cost):** A10 build under frozen resource gates, G3 parity
  at depths 1..16, shallow-wide patterns, refusals, no mutation, local
  disk/scratch/cost table, both local modes with equal core payloads; explicit
  storage-target amendment if needed.
- **P4 (optional-layer decision):** operator/Emender Go/no-go; no G4/Pile/
  serving/adapter claim. Any token-χ/v2, tokenizer-sidecar v2, or 100 GB local
  path is a separate authorization/design.

### 9.2 Residual risks

1. **Core storage still scales ~2.38 B/sym**; A10 ~5.88 GB per tokenizer is
   much smaller than 29.33 GB but still non-trivial; Pile ~769 GB is not
   deployable and not authorized.
2. **Build time/RSS for core without χ is projected, not measured** (projection
   from G3 phase splits: chi dominates ~90%+ of shard wall; core may be
   ~0.3–0.6 h A10, but SA/wavelet/IO must be measured).
3. **Startup validation** re-hashes ~14 GB on A10 (~11 s in W67); batch
   amortizes, single queries pay it. No serving claim.
4. **Locate cost** (`--op query`) is output/support-proportional with sampled
   SA/LF walks; full-histogram ops do not locate.
5. **Payload byte-parity** with frozen Tier-2 requires the same shard plan
   and exact BWT/wavelet conventions; any deliberate format/optimization
   difference must be documented and parity checked logically (gate still
   requires exact query parity).
6. **Token-χ/fork enumeration is omitted from v1 core**; if a consumer needs
   per-shard χ/suffixient, a v2 member/cost/build amendment is required.
7. **Tokenizer spelling**: token-index matching does not need tokenizer.json
   spellings; span mapping uses Tier-1 boundary select/rank; the hash-bound
   tokenizer identity is still validated at build/open. A sidecar spelling
   table v2 remains out of scope.
8. **Container immutability**: like SXI2 `qlite`, published `.xstk` files must
   stay immutable while loaded; corruption after open is outside the memory-map
   contract (open-time member SHA validation is fail-closed).
9. **Mode (a) built-in tokenizer parity/performance:** xsa's single pinned
   built-in tokenizer must reproduce the bound tokenizer.json implementation
   semantics bit-for-bit; undocumented normalization/special-token/byte-fallback
   differences refuse rather than silently differ. Local tokenization adds CPU
   cost (no cross-machine transfer); it must still meet the core build wall
   target/hard bounds. Exact implementation identity rule is Q10.
10. **Locally emitted Tier-1 authority (Q11):** local `--emit-tier1`/
    `--refresh-tier1` shares the same tokenizer implementation as the mode (a)
    path; the independent A3/A10 gate oracle is the frozen accepted Tier-1
    sidecar. Whether local emitted sidecars need Emender receipt/acceptance is
    open (Q11); they never mutate Emender-owned paths and never claim v2.
11. **Local disk/scratch capacity:** 10 GB/100 GB local path needs raw corpus,
    container, Tier-1/tokenizer inputs, output and bounded scratch on the same
    node; insufficient space refuses with numbers rather than staging on
    another machine. No 100 GB/Pile authorization follows from this design.

### 9.3 Resolved Emender answers (W77b) and remaining questions

Emender reviewed W77 and answered Q1–Q9; these are now confirmed constraints
(verbatim answers preserved in `design_confirmation_local_pipeline.json`):

1. **Q1 — Token-χ / fork enumeration (resolved):** "No current Emender
   consumer requires per-shard token-chi or token suffixient positions; exact
   histogram/support/status/SEP sufficient; v1 core may omit token-chi; later
   chi/fork needs separate v2 member/gate." → v1 core omits token-χ; any
   future χ/fork requires a separate v2 design/member/gate.
2. **Q2 — Schema instrumentation (resolved):** "Confirm token-index query
   emits exact `sxgc-arch-b-token-view-next-token-schema-v1` field set/order;
   byte-path counters truthfully 0; index counters journaled stderr; no schema
   bump; status/support/content/sep/vocab/hist semantics identical." →
   unchanged schema; index counters on stderr.
3. **Q3 — TERM convention (resolved):** "Confirm one virtual TERM=100279 per
   document-disjoint shard; terminator_count=shard_count;
   N=tokens+docs+shard_count; no global merged TERM/BWT; SEP after every doc
   incl empty; SEP never redistributed; TERM never in content
   stream/pattern/hist." → §3.2 confirmed.
4. **Q4 — Build surface (resolved):** "Accept distinct `xsa token-build`
   subcommand; byte `xsa build`/SXI2 untouched/flags-free; distinct container
   mode avoids overloading SXI2." → §6.1 confirmed.
5. **Q5 — Input boundary / local pipeline (resolved; supersedes W77):**
   "Operator direction supersedes 'never tokenizer+corpus': `xsa token-build`
   must support same-machine local tokenizer input as well as accepted local
   Tier1 sidecar. Direct tokenizer mode must use an exact bound tokenizer
   implementation validated token-for-token against Tier1 on A3/A10, never
   silently retokenize, bind tokenizer/Tier1/corpus hashes, optionally
   emit/refresh Tier1 artifacts locally. Tier1 sidecar creation may remain
   Emender-owned for first prototype; no sidecar v2 expected/out of scope.
   Design revision must include same-machine local pipeline." → §2.1,
   §2.2 items 9–11, §2.6.
6. **Q6 — Shard plan/parity (resolved):** "Confirm frozen greedy
   document-disjoint 2^30 shard plan (A3 1; A10 3; exact virtual_bases)
   required for payload-hash/query parity; any other plan prior agreement." →
   frozen plan retained.
7. **Q7 — Span mapping/startup cost (resolved):** "Confirm query revalidates
   bound Tier1 sidecar fail-closed at open (~11s A10; batch amortizes), byte
   spans via Tier1 boundary select/rank, no tokenizer invocation, no serving
   threshold." → §2.4/§6.4 confirmed.
8. **Q8 — Optional-layer cost envelope (resolved):** "Accept go/no-go envelope
   exact A3/A10 parity, core A10 <=8GB storage/<=4h wall/<=32GiB peak RSS per
   shard, frozen hard bounds unchanged, explicit storage amendment if target
   exceeded, latency recorded honestly; no claim until parity/no-mutation/cost
   accepted." → §8.3 confirmed; both local modes must meet it.
9. **Q9 — Scope constraints (resolved):** "Confirm W78+ isolated; no
   Tier1/Tier2/container/Emender edits or frozen asset mutation; no
   G4/100GB/Pile/serving/scale/generation/task; no prototype/build before
   design confirmation; frozen PREREG_TIER2/Tier2 assets read-only." →
   confirmed.

**Remaining/new questions (only new; Q1–Q9 resolved):**

1. **Q10 — Built-in tokenizer implementation identity (new; Emender/operator):**
   Mode (a) requires one pinned, deterministic built-in implementation of the
   bound tokenizer.json model, validated token-for-token against accepted
   A3/A10 Tier-1, with implementation/config/tokenizer.json hashes bound. Is
   a Rust-native built-in implementation acceptable if bit-identical on
   A3/A10 (plus gate refusals), or must mode (a) use a specific implementation/
   native binding (e.g. `tokenizers 0.22.2`) with its own implementation hash?
   Confirm the exact implementation identity/hash rule before P1/P2.
2. **Q11 — Acceptance of locally emitted/refreshed Tier-1 artifacts (new;
   Emender/operator):** Design allows explicit local `--emit-tier1`/
   `--refresh-tier1` producing the exact XST1M001 v1 file set in an
   operator-owned local directory (no sidecar v2, no Emender-owned writes),
   and mode (a) validation against a local reference. Confirm whether locally
   emitted/refreshed Tier-1 artifacts are local-only until Emender receipts
   them, and whether mode (a) at the projected 100 GB path may validate
   against a locally emitted Tier-1 after A3/A10 gate authorization or
   requires a locally Emender-accepted sidecar.

No other open questions; Q1–Q9 are resolved constraints.

---

## 10. Traceability summary (Emender must-haves → sections)

| Must-have | Where addressed |
|---|---|
| Input/identity binding; no silent re-tokenization; explicit local modes (a) exact built-in tokenizer validated vs Tier-1 and (b) accepted local Tier-1 sidecar; A3/A10 policy; container binds tokenizer/Tier1/corpus/input_mode; no SXI2 overload | §2.1–§2.6, §5.2–§5.3, §7.1 |
| Same-machine local pipeline: local node raw corpus/Tier-1, dataflow diagram, same-pass streaming/hash binding, no cross-machine staging/dup spools, bounded local scratch/resume/atomic publish, deterministic shard plan, local disk accounting, 10 GB/100 GB no-transfer path | §2.6.1, §2.6.4, §5.7, §7.1–§7.3, §8.4 |
| Mode (a) built-in tokenizer identity/hashes/config/special-token policy/docs/SEP/TERM/no-cross; token-for-token validation vs Tier-1 manifest/token stream/docs/boundaries before publish; named refusal; no silent re-tokenization | §2.6.2, §2.2 items 2/9/10, §2.5, §6.1 |
| Mode (b) accepted local Tier-1 sidecar; Emender ownership boundary; explicit local emit/refresh interface; no sidecar v2; what xsa may write vs Emender-owned | §2.6.3, §2.2 item 11, §5.7, §6.1 |
| Token symbols: 0..100277, SEP after every doc incl. empty, TERM unique per terminator/shard, never stored, no EOS/PAD stripping, patterns content-only, no cross-doc, next hist incl. SEP never TERM, accounting, exactness | §3.1–§3.4, §4.1, §6.2–§6.3 |
| Token-order suffixient/χ/suffix-link/LCP invariants; doc starts/64-bit token offsets; exact intervals/histograms at all depths without byte enumeration; sharding/virtual_base/no global merged artifact | §3.3, §4.1, §4.3, §5.4–§5.6, §7.1 |
| Versioned separate container + query API; schema v1 compatibility; JSONL batch; named refusals (incl. local-pipeline refusals); Tier-1 byte↔token span mapping; one surface/optional layer | §5.1–§5.8, §6.1–§6.5 |
| A3 then A10 parity vs frozen Tier-2 oracle depths 1..16, 19+cv/canonical, 42+sample, SEP/doc/refusals, no mutation 22-path, cost metrics vs frozen baseline, storage-amendment rule; both local modes + local pipeline gates | §8.1–§8.4, §1.3–§1.4 |
| Emender Q1–Q9 resolved constraints (verbatim in confirmation JSON) and new questions Q10/Q11; prior W77 confirmation hash binding preserved | §9.3, confirmation receipts |
| Scope boundary: optional derived per-tokenizer index, byte container shared, no G4/100 GB/Pile/serving/scale/generation/task/sidecar v2/no cross-machine transfer; frozen refs bound; no prototype before confirmation | §0, §2.1, §2.6, §6.5, §8.4, §9.3 |
