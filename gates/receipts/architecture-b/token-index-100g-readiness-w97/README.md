# Architecture B token-index — W97 100GB readiness, raw prefix, asset audit, and sidecar-free direct-index gate

Lane **W97** (readiness/audit only), baseline **SXGC main `bcc0fd7e`**
(`docs: dispatch W96 A10 token gate and W97 100GB readiness`). Isolated
worktree; one writer; **no production code edits or flags**; no push/merge; no
Tier-1/Tier-2/container/Emender mutation; **no 100GB token build**; no A100
Tier-1 sidecar creation.

## Operator steering incorporated in this receipt

1. **No A100 Tier-1 sidecar dependency.** 100GB tests must build the full token
   index directly from the raw corpus + bound tokenizer/config (+ docs map /
   optional container binding) via local **mode (a)** with streaming shards;
   remove “missing A100 Tier-1 sidecar” as a blocker.
2. **INFINIGRAM-STYLE full token index.** Token-order suffix array/FM over the
   complete tokenized corpus; tokenization front-end only; **NO PFP-on-tokens**;
   **NO Tier-1 sidecar dependency**. W98 is implementing streaming direct
   mode (a).
3. **Path-unification law.** One code path after the symbol-alphabet
   front-end; only justified, self-contained exceptions permitted and they
   must be reviewed/approved. Do not assume a separate direct token
   SA/BWT/FM kernel is an acceptable permanent kernel. This receipt includes a
   `path_unification_exception_audit`; **W99** is doing the unification audit;
   **no 100GB build until the path law is resolved**.

## Executive readiness answer

| Item | State |
|---|---|
| Fresh raw 100GB prefix | **GO** — created/verified `100,000,000,000 B`, SHA-256 `de79fe96…` |
| `pilemap100` coverage and boundary/meta/seps binding | **GO** — verified full prefix coverage/tiling/anchors/framing samples |
| Canonical SXI2 container binding | **GO** — W92 index exists, `69,146,841,904 B`, SHA-256 `312958d1…`; reference identical |
| Tokenizer/config/vocab assets | **GO** — `tokenizer.json` `18e309ad…`, config `61ee5d65…`, vocab `865b2fe9…`, `tokenizers 0.22.2` available |
| 100GB token build now | **NO-GO** — blocked on W98 streaming direct mode (a), W99 path law, accepted caps, and independent exact 100GB oracle |
| A100 Tier-1 sidecar | **Not present and NOT required** under operator decision; not a blocker |

**Blockers (all must clear before any 100GB build):**

1. **W98 streaming direct mode (a) not landed.** Current main mode (a)
   (`xsa/src/token_build.rs`: `mode_a_sequences: Option<Vec<Vec<u32>>>`)
   buffers all planned shard sequences in memory (~98.2 GB for 24.56B symbols,
   plus per-shard clone and SA/wavelet work → >100 GB) and requires
   `--validate-against-tier1` accepted local Tier-1 manifest. It is not
   100GB-safe and has a Tier-1 dependency that the operator decision removes.
2. **W99 path-unification law/exception audit not resolved.** Separate direct
   token SA/BWT/FM is **not** assumed acceptable as a permanent kernel. W97
   lists every byte/token algorithm/threshold/fallback in
   `path_unification_exception_audit.json`; W99 must decide what is shared via
   a generic symbol engine vs approved self-contained exceptions.
3. **Caps not accepted.** Storage/wall/RSS/query envelope below is a
   **proposal only**; operator/Emender must approve exact target/hard caps
   before a 100GB run.
4. **Independent exact 100GB oracle not yet built/pre-registered/run.** No
   100GB Tier2 G4 oracle exists or is authorized; recommended sidecar-free
   independent streaming oracle is defined in `oracle_plan.json`.
5. **Sidecar-free identity/query binding unresolved.** Direct mode (a) must
   define how `XSTK1` header/manifest identity fields (`tier1_manifest_sha256`,
   `input_mode_id=2`, `mode_a_validation`, `local_pipeline` provenance) and
   `xsa token-view` without `--tokenizer-sidecar` (currently required by
   `token_view.rs` / `Tier1::open` / `TokenIndex::validate_identity`) are
   bound; changing XSTK1 v1 schema/format requires explicit approval/version
   decision.

## Deliverables in this directory

| File | Contents |
|---|---|
| `README.md` | This readiness receipt |
| `identity.json` | Lane/commit/scope/steering/go-no-go/source hashes/no-mutation |
| `asset_audit.json` | Asset paths, sizes, SHA-256, roles, A10 calibration assets, A100 Tier-1 absence audit, free space |
| `prefix_info.json` | Fresh prefix creation/verification, map coverage/boundary binding, canonical container identity/m15 |
| `plan_disk_ram_projections.json` | Projected shard plan, disk ledger, RAM/time/query projections, proposed caps |
| `oracle_plan.json` | Independent exact oracle options, calibration, parity requirements, open questions |
| `path_unification_exception_audit.json` | Byte/token algorithm/threshold/fallback audit and W99/W98 generic symbol-engine requirements |
| `gate_definition.md` | Sidecar-free direct-tokenizer full-index gate definition (preconditions/checks/caps/no-mutation) |
| `commands_and_caps.md` | Exact proposed build/oracle/query commands and cap proposal once W98 lands (no-run statement) |
| `raw_prefix_copy.time.txt` | GNU `time -v` log for fresh prefix creation |
| `raw_prefix.sha256.txt` | Fresh prefix SHA-256 verification line |

## 1. Raw 100GB prefix (fresh, verified)

- Source (read-only, not modified): `/mnt/nvme2n1/erikg/pile.txt`,
  `1,307,910,802,540 B`, mtime `2025-07-11T14:34:59Z`.
- Fresh prefix: `/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt`,
  **`100,000,000,000 B`**, SHA-256
  **`de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd`** —
  **matches W57/W92 expected raw SHA**.
- Creation: `head -c 100000000000 /mnt/nvme2n1/erikg/pile.txt > …`
  (explicit byte count, sequential read); GNU wall `82.87 s` (user `4.07 s`,
  sys `75.01 s`, exit 0); log `raw_prefix_copy.time.txt`.
- Free space after creation: `nvme1 5,394,564,960,256 B` (5.39 TB),
  `nvme2 5,195,879,841,792 B` (5.20 TB). Pre-existing
  `/mnt/nvme2n1/erikg/pile-head100.txt` is the same size and W57/W92 journal
  records the same SHA; not re-hashed in W97.
- `pile.txt` itself was only read; no modification.

## 2. `pilemap100` coverage and boundary/meta/seps binding (verified)

`/mnt/nvme2n1/erikg/pilemap100`:

| File | Bytes | SHA-256 |
|---|---:|---|
| `MANIFEST.json` | 20,850 | `65cce205…` |
| `meta.bin` | 548,073,068 | `ae89d3d8…` |
| `seps.bin` | 66,494,092 | `daab7cf7…` |
| `names.bin` (not required for token index) | 578,428,935 | `0103df99…` |
| `titles.bin` (not required for token index) | 277,583,886 | `b86d12a6…` |

Required map subset for direct mode (a): `seps.bin + meta.bin + MANIFEST.json`
= **`614,588,010 B`** (full dir `1,470,600,831 B`; `names.bin`/`titles.bin`
are external docid labels/titles and are not part of the token-index content
interval binding).

Verified read-only:

- `MANIFEST.json`: `corpus_bytes = 100,000,000,000` (equals fresh prefix),
  `doc_count = 16,119,767`, `partial_tail = true`, `separator_byte = 30`,
  `documents_owning_separator = 16,119,766`; recorded aggregate
  `verification.content_digest_sha256 = 2a6f07ba80a6930231ef921d2d2621bbd603bcd9bf80baae1f86f2ee4f94a45d`
  (map-build verification record; not recomputed over 100GB in W97).
- `seps.bin` (`XSEP` v1, flags 1, stride 64): doc_count `16,119,767`,
  corpus_bytes `100,000,000,000`, anchors `251,872`, base 0, exact file size
  `48 + 4*doc_count + 8*anchor_count = 66,494,092`; all 251,872 anchors match
  `starts[64*k]`; starts equal `meta.bin` offsets.
- `meta.bin` (`XPM1` v1, row_bytes 34, partial_tail 1): doc_count
  `16,119,767`, corpus_bytes `100,000,000,000`, shard_count 30, name_count 22,
  rows_offset 990, exact file size `rows_offset + 34*doc_count = 548,073,068`;
  rows tile with one 1-byte framing separator between documents; first doc
  `[0, 13424)`, last doc `[99,999,999,398, 100,000,000,000)` (602 B, partial
  tail); content sum `99,983,880,234` + framing `16,119,766` =
  `100,000,000,000`; 207 zero-length docs; 268 rows with nonzero internal
  `0x1E` (ignored; boundaries never inferred from content bytes); max doc
  `47,678,952 B`.
- Sampled boundary check against fresh prefix: 18 predeclared non-last framing
  positions (`offset+length`) all equal `0x1E` (bad=0); last raw byte `0x6f`
  (not `0x1E`), consistent with `partial_tail=true`.

**Decision:** `pilemap100` covers the full fresh raw 100GB prefix exactly;
bind `seps.bin + meta.bin + MANIFEST.json` and use the Pile XPM1 policy
(`xpm1_pile_seps_meta_v1`): content interval `[offset_i, offset_i+length_i)`;
never scan content for `0x1E`.

## 3. Canonical container binding (verified)

- **Preferred canonical**: `/mnt/nvme1n1/erikg/w92/100g-default/out/index`
  (`69,146,841,904 B`, SHA-256
  `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`,
  verified) — matches W57/W92 exact pin.
- **Reference**: `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`
  same size and **same SHA-256** `312958d1…` (verified read-only); W92 receipt
  records external `cmp_rc=0` against this reference.
- Both are `SXI2` v10, flags 825, 10 directory members; `m15` raw member
  `36,165,080 B`, CRC-32 `3908939645`, `raw_member_sha256
  950ad605f563c6d450e2c8463cf27c11111d6fc0abcd38cae3b0d97507fd7efa`,
  `doc_count = 16,119,767`, `text_len = 100,000,000,000`; m15 bytes identical
  between canonical and reference.
- Bind the W92 index if direct mode (a) requires container binding; reference
  remains read-only fallback. If W98 makes container binding optional for
  direct mode, the `XSTK1` header/manifest container/m15 fields must have an
  explicit defined value (open question).

## 4. Tokenizer/config/vocab and calibration assets (verified)

- `tokenizer.json` (`/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json`,
  `7,137,558 B`) SHA-256
  `18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300`.
- `tokenizer_config.json` (`…/tokenizer_config.json`, `332 B`) SHA-256
  `61ee5d6512841da94f3a8efbea2865d9436d414efaabe900a389741ab2b2537a`.
- Vocabulary: `vocab_size = 100,278`, canonical `vocab_sha256 =
  865b2fe998843435177058318fe61ebac2db3ab2fe15324ebb5c01a6dec9fe85` (matches
  A10 Tier-1 manifest).
- Reference Python `tokenizers 0.22.2` available in
  `/home/erikg/emender/.venv/bin/python`; xsa mode (a) component pins Rust
  `tokenizers = 0.22.2` (`onig`), source SHA
  `8467ff47…`, W78B composite implementation SHA `959db0bc…` (current W97
  baseline source hash matches W78B).
- **A10 calibration assets (read-only, not dependencies):**
  - A10 raw `/mnt/nvme2n1/erikg/pf-10gb.txt` `10,000,000,000 B`, SHA
    `178f411b…`, byte-identical to first 10GB of fresh raw prefix (`cmp rc=0`).
  - `pilemap10`: `MANIFEST.json e6012988…`, `meta.bin ce640f17…`,
    `seps.bin c3401ef9…`; docs 0..1,606,583 equal `pilemap100` docs
    0..1,606,583; A10 doc 1,606,584 is truncated `49,887/67,144 B` at the
    10GB partial tail (A10 next start folded `10,000,017,258` vs
    `10,000,000,000`), so A10 is only an oracle-implementation calibration
    corpus, not a 100GB aggregate oracle or doc subset.
  - A10 Tier1 manifest `15cf7a5c…` exists read-only; **not required**.
  - A10 Tier2 frozen manifest `1da7abfc…` and
    `tier2_query_eval/a10_pattern_oracle.jsonl df3aacd2…` exist read-only;
    use only to calibrate oracle implementation; never mutate/rebuild Tier-2.
- **A100 Tier-1 sidecar:** none found; not required under operator decision.

## 5. Direct mode (a) required inputs and W98 contract gaps

**Required direct inputs (sidecar-free):**

1. raw prefix: `/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt`
   (`100,000,000,000 B`, SHA `de79fe96…`);
2. docs map: `/mnt/nvme2n1/erikg/pilemap100` (`seps.bin` `daab7cf7…`,
   `meta.bin` `ae89d3d8…`, `MANIFEST.json` `65cce205…`; policy
   `xpm1_pile_seps_meta_v1`);
3. bound tokenizer front-end: `tokenizer.json` `18e309ad…`,
   `tokenizer_config.json` `61ee5d65…`, vocab `100,278` / `865b2fe9…`;
4. optional canonical container binding: W92 index `312958d1…` (with m15
   `950ad605…`, `doc_count 16,119,767`, `text_len 100,000,000,000`) if W98
   requires container binding;
5. local scratch/output path with free space (nvme1 5.39 TB free), same-node
   only; no network/cross-machine transfer; **no Tier-1 sidecar**; no Tier-2
   input; no PFP-on-tokens.

**W98 required behavior (not present in current main):**

- Stream **one shard at a time**: tokenize docs in m15 ordinal order, append
  `SEP=100278` after every doc (including empty) and one `TERM=100279` per
  shard, fill bounded `S_s` (`N_s <= 2^30`; refuse single doc
  `tokens+2 > 2^30`), build token SA/BWT/wavelet/C/samples, free before next
  shard; no all-shard `Vec<Vec<u32>>` buffering.
- Deterministic greedy document-disjoint shard plan in m15 order; exact plan
  from per-doc token counts; independent of `-j`; plan digest/journal.
- Direct binding/fail-closed checks: raw bytes/SHA, map seps/meta/header/tiling,
  tokenizer/config/vocab SHA/size and special-token policy, token IDs
  `0..100277`, UTF-8/tiling/decode equality, framing `0x1E` at
  `offset+length` for non-last docs, partial-tail last doc, SEP/TERM virtual
  only; pre/post no-mutation hashes; local paths only.
- No silent fallback/Tier-1 requirement: direct mode (a) is explicit, and
  missing Tier-1 is not a refusal; define direct-mode provenance/identity in
  `XSTK1` header/manifest (`tier1_manifest_sha256`, `input_mode_id=2`,
  `mode_a_validation`, `local_pipeline`) without silently changing v1 schema.
- Sidecar-free query path: `xsa token-view --token-index` currently requires
  `--tokenizer-sidecar` and `Tier1::open`; W98/W99 must define/implement
  opening `XSTK1` alone + tokenizer identity validation for
  `next-token`/`count`/`branch` (and decide `--op query` byte-span policy).
- Do **not** introduce a second token builder/optimization track or
  PFP-on-tokens; W99 path law must approve or unify the token kernel first.

## 6. Plan, disk, RAM, time, query projections (proposals, not authorization)

Detailed numbers and the 23-row projected shard plan are in
`plan_disk_ram_projections.json`.

**Shard plan projection** (constant A10 token density
`2,454,373,233 / 10,000,000,000 = 0.2454373233 tokens/byte`; **projection
only**, exact plan requires W98 measured token counts):

- docs `16,119,767`; content bytes `99,983,880,234`; framing `16,119,766`;
  zero-length docs `207`; max doc `47,678,952 B`.
- Projected tokens `24,539,759,484`; projected N incl docs + projected shards
  `24,555,879,274`; design doc projection `24,559,798,203` (10× A10).
- Greedy document-disjoint cap `2^30`: **23 projected shards**; max projected
  N_s `1,073,741,794` (30 symbols headroom); max docs/shard `714,821`; last
  shard N_s `934,738,402`; max projected doc tokens `11,702,194` (far below
  cap).
- Core output projection: `2.383 B/sym × N ≈ 58,516,660,310 B`;
  `10× A10 actual core 5,880,252,293 = 58,802,522,930 B` (~58.8 GB / 54.8 GiB).

**Disk ledger (with container binding and worst-case retained scratch + partial output):**

| Item | Bytes |
|---|---:|
| fresh raw prefix | 100,000,000,000 |
| `pilemap100` required subset | 614,588,010 |
| canonical container (optional binding) | 69,146,841,904 |
| tokenizer + config | 7,137,890 |
| XSTK1 output projection | 58,802,522,930 |
| retained scratch members projection | 58,802,522,930 |
| partial output during pack projection | 58,802,522,930 |
| **worst-case local peak** | **287,373,613,664 (~267.6 GiB)** |
| peak without container binding | 218,226,771,760 |
| peak if members packed incrementally (no retained scratch) | 228,571,090,734 |
| free `nvme1` after prefix | 5,394,564,960,256 |
| free `nvme2` after prefix | 5,195,879,841,792 |

**RAM projection:** per-shard cap `N_s <= 2^30`; `S_s/R_s/Q_s` u32 4 GiB
each at cap, SA 4 GiB, wavelet ~2.2578 B/sym, SA samples 0.125 B/sym, C table
~0.8 MB, docs table `16 B × 16,119,767 ≈ 257.9 MB`. Observed A10 Tier-2 peak
`23.19 GiB/shard`; design hard `32 GiB/shard`, `512 GiB` total. Current main
mode (a) all-shard buffer is ~98.2 GB + clone → **not 100GB-safe**. Host
available `818 GiB` at audit.

**Time projection:** prefix copy `82.87 s`; W78B A3 mode (a) validation
`1.736 s / 833,594 tokens` (~0.48M tok/s, small corpus); Emender A10
reference builder `126.208 s` at 128 workers for `10 GB / 2,454,373,233 tokens`
(~19.5M tok/s aggregate incl. verification/writes) → ~`1,260 s` (~21 min)
tokenization front-end reference for 100GB if similarly parallelized; W78A A3
core mode (b) `0.339–0.391 s / 835,804 symbols` (~0.4 µs/sym) → lower
projection ~2.8 h for 24.56B symbols; design A10 core projection `0.3–0.6 h`
→ 100GB ~3–6 h. Total wall target **≤8 h**, hard **≤24 h** (proposal; must be
confirmed from W96/A10 + W98 measured data; explicit amendment if exceeded).
Frozen Tier-2 100GB (with χ) target 40 h/hard 120 h is recorded as baseline
only and is not authorization.

**Query proposal:** no serving/scale claim. A3 W78A measured 1-shard cold mean
`0.0458 ms`, warm `0.0425 ms`, startup `37.5 ms`, RSS `13.7 MB`, 5 fds; A10
W96 pending. 100GB projection 23 shards; depth 16 ≈ `23×16×17 = 6,256` rank
steps per pattern. Proposed caps: startup cold target `≤60 s` (hard `≤180 s`;
open validation of ~58.8 GB index; raw/container rehash policy open),
warm next-token mean target `≤10 ms` / p95 `≤50 ms`, query peak RSS
target `≤1 GiB`, open fds `≤32` or `shard_count+8`.

**Proposed build caps (PROPOSAL ONLY, not approved):** storage target
`≤64 GB`, hard `≤80 GB` (explicit amendment if target exceeded); wall target
`≤8 h`, hard `≤24 h`; peak RSS target `≤24 GiB/shard`, hard `≤32 GiB/shard`,
total `≤512 GiB`; scratch preflight `free >= 2*projected_output + 32 GiB +10%`
(~161 GB at 58.8 GB output), refuse with numbers; query caps above. **No
100GB build until operator/Emender accept caps, W98 lands, W99 path law is
resolved, and oracle is ready.**

## 7. Independent exact oracle options

Full details and open questions in `oracle_plan.json`.

- **An A100 parity oracle is needed** for acceptance of the 100GB direct-token
  index; internal invariants/determinism alone are insufficient.
- **Recommended (Option 1): sidecar-free independent streaming exact oracle.**
  Separate program (not xsa token-build/token_view, not PFP; e.g. Python
  `tokenizers 0.22.2` + numpy/multiprocessing) streams raw100GB docs in m15
  order using `pilemap100`, tokenizes each doc with `add_special_tokens=false`,
  verifies UTF-8/IDs/tiling/framing, and accumulates exact
  `next-token`/`count`/`branch` histograms/support/status/SEP for a predeclared
  pattern set. No persistent token stream/index; no Tier-1 dependency.
  Calibrate the oracle implementation read-only against frozen A3/A10 Tier2
  oracles first; then run on the full 100GB (projected ~21 min tokenization
  reference at 128 workers, plus bounded matching; measure).
- **Option 2 (pre-gate only):** bounded subset oracle + internal XSTK1
  invariants + double-build determinism / `-j` invariance; not full aggregate
  parity.
- **Option 3 (absent/unauthorized):** 100GB Tier2 G4 oracle — **not
  authorized** (G4 100GB/Pile NO-GO); do not build, read as authority, or
  mutate Tier-2. A10 frozen Tier2 oracle is calibration only (and A10 cuts the
  10GB partial-tail doc, so it is not a 100GB aggregate oracle).
- **Option 4 (optional future):** Emender-owned independent oracle only if
  separately authorized; not a W97/W98 prerequisite.
- **Gate parity:** exact match of status/raw_support/content_support/sep_count/
  full ascending histogram incl. SEP and never TERM/accounting for every
  predeclared pattern; schema `sxgc-arch-b-token-view-next-token-schema-v1`;
  no mutation; no G4/serving/scale claim.

## 8. Path-unification exception audit (summary; details in JSON)

Operator law: one code path after the symbol-alphabet front-end; only
justified self-contained exceptions permitted and reviewed/approved. W97
audited every byte/token algorithm/threshold/fallback (full entries with
files/constants in `path_unification_exception_audit.json`):

- **Byte side:** PFP parse/rank/lift/range/Route/Emit/m1/χ kernel and its
  geometry thresholds (`RANGE_FRAGMENT_BYTES_PER_GROUP=6_250_000`, groups
  1..512, workers/lanes ≤256, target `1 MiB..100,000,000`, grant `≤1 GiB/lane`,
  pool ≤256 GiB); explicit legacy selectors (`--tape`/`--bin`/`--selftest`,
  `--pfp` alias, `--agc`/`--dataset`/`--input` adapters, `--text` refusal);
  byte query threshold `PARALLEL_LOCATE_MIN=4096`, pattern caps `65,536`,
  `EXACT_BUDGET_EXCEEDED`; fixed public byte query surfaces.
- **Token side:** mode flags (`--input-mode tier1-sidecar` vs
  `builtin-tokenizer`; current `--validate-against-tier1` dependency),
  deferred `--emit-tier1`/`--refresh-tier1` refusal, single-thread `-j`;
  `SHARD_CAP=2^30` greedy plan; SA-IS + reversed-shard cyclic BWT + wavelet
  `LEVELS=17`, rank block `512`, SA stride `64`, alphabet `100280`, SEP/TERM
  policy, orientation id 1, no token-χ in v1; XSTK1 v1 identity fields and
  `input_mode_id` 1/2; query source selector exclusive and current Tier-1
  sidecar requirement; tokenizer front-end (`tokenizers 0.22.2` onig, valid
  UTF-8, tiling/decode checks, edge/refusal suite); W95 token-PFP lab is
  **NO-GO product / must not become a path**; no PFP-on-tokens; no silent
  fallback between modes/sources.
- **W99 generic symbol-engine requirements:** one shared early front-end
  `SymbolTape` (byte corpus or tokenized), one `BuildPlan`/`InputIR`/
  `DocumentTable`/`SepTermPolicy` envelope, one scratch/journal/resume/credit/
  disk-preflight/atomic-publish/hash/identity/refusal-registry/worker-pool/IO
  layer (collapse W93 duplication inventory), one order-kernel contract
  (or approved generic symbol engine), one shared query record/schema layer;
  every byte/token exception explicitly listed/approved with guards and exact
  pins; no separate token optimization track. **W97 approves no exception; no
  100GB build until W99 resolves path law.**

## 9. Open questions for Emender/operator/W98/W99

1. **W99 path law:** is direct token SA/BWT/FM a justified, self-contained,
   approved permanent exception (as distinct from byte PFP order), or must the
   generic symbol-engine/order-kernel contract unify it? Must resolve before
   100GB build; W93 D1 two-kernel recommendation is not assumed approved.
2. **W98 direct mode (a) identity/format:** how to populate
   `tier1_manifest_sha256`, `input_mode_id`, `mode_a_validation`,
   `local_pipeline.tier1_origin/validation_reference` without a Tier-1
   sidecar? Reuse `input_mode_id=2` with zero/direct provenance or require a
   format/version/schema decision? Do not silently change XSTK1 v1.
3. **Sidecar-free query binding:** how `token-view` opens `XSTK1` without
   `--tokenizer-sidecar`; whether raw/container hashes are revalidated at
   query open or only index/tokenizer/config; `--op query` byte-span policy
   without Tier-1 mapping (next-token/count/branch are index-only).
4. **Shard plan method:** W98 single-pass incremental greedy plan vs
   count pre-pass; exact expected shard count/digest; confirm 23 projected or
   report measured count; confirm deterministic plan/virtual_base/-j invariance.
5. **Caps acceptance:** exact storage/wall/RSS/query target and hard bounds;
   explicit amendment rule; free-disk/scratch preflight formula; authorization
   to launch 100GB build only after W98 + W99 + oracle + caps.
6. **Oracle authority/pattern set:** pre-registration authority and exact
   pattern list/depth; acceptance of full streaming oracle vs bounded subset;
   run order; no Tier-2 G4/serving/scale claim.
7. **Tokenizer edge policy:** 100GB docs valid UTF-8/max doc 47.7MB; W98 must
   fail closed with named refusal if a document violates policy; oracle and
   build must agree.
8. **Host/run isolation:** recorded loadavg ~6.85/6.01/7.91 at audit; gate
   must use isolated worktree/scratch, `taskset`, `env -i`, recorded load and
   no concurrent heavy job.

## 10. Commands run in W97 (validation)

- Fresh prefix creation + SHA:
  `head -c 100000000000 /mnt/nvme2n1/erikg/pile.txt > /mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt`
  → `100,000,000,000 B`, `de79fe96…` matched; copy log
  `raw_prefix_copy.time.txt`.
- Map audit: Python `struct`/`numpy.memmap` check of `pilemap100` `seps.bin`
  and `meta.bin` (headers, sizes, doc_count/corpus_bytes, anchors all 251,872,
  offsets==starts, 1-byte tiling, 207 zero-length docs, 268 internal-0x1E rows,
  max doc bytes, 18 framing samples against fresh prefix, last byte `0x6f`) →
  `MAP_COVERAGE_PASS`.
- Asset SHA-256: `sha256sum` for `pilemap100` files, `pilemap10` files,
  tokenizer/config, `pf-10gb.txt`, A10 manifests/oracle; W92 index and
  reference index full SHA-256 (both `312958d1…`); SXI2/m15 header/dir/crc/
  SHA read-only check (m15 `950ad605…`); `cmp -n 10000000000` A10 raw vs fresh
  prefix `rc=0`; `pilemap10` vs `pilemap100` first docs check (first 1,606,584
  docs equal; A10 last doc truncated 49,887/67,144 B).
- Plan projection Python greedy simulation from `pilemap100` meta rows and A10
  constant token density (23 projected shards; numbers in
  `plan_disk_ram_projections.json`).
- No `cargo` build/test or token build run; no production source modified; no
  Tier-1/Tier-2/container/Emender writes.

## 11. Receipt/commit note

All files in this directory are new receipt/readiness artifacts on baseline
`bcc0fd7e`; no production code, flags, or frozen asset was changed. The
fresh raw prefix was created outside the repository at
`/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt`; it is not committed.
Commit hash is recorded in git history (`git log`).
