# W123 — bounded 100GB global XSTK2 design and preflight (NO 100GB build)

> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.


**Status:** design + bounded read-only preflight only. **The 100GB token build is
NOT authorized and NOT launched.** Acceptance is **not** claimed, and no
"ready to run" claim is made; a **separate operator go-ahead is required**
before any actual 100GB build.

- **Lane:** W123. **Base SXGC main:** `0b61319c` (W122 A10 10GB scoped acceptance
  `gates/receipts/architecture-b/token-space-index/emender_review_w122.json` +
  W123 lane opening). Isolated worktree, one writer; no push/merge; **no product
  source/default/flag edits are required or authorized in this lane**.
- **Receipt:**
  `gates/receipts/architecture-b/token-space-index/bounded-100gb-design-preflight-w123/`
  (`README.md`, `checks.json`, `memory_ledger.json`, `projections.json`,
  `caps_and_failclosed.json`, `predeclared_patterns.json`,
  `oracle_calibration.json`, `design_confirmation.json`,
  `path_unification.json`, `no_mutation.json`, `tier2_oracle_only.json`,
  `no_100gb_output.json`, `MANIFEST.sha256`).
- **Governing docs:** `docs/token-space-index-charter.md`,
  `docs/xstk2-token-space-index-format-w101.md`,
  `docs/xstk2-container-w103.md`, `docs/xstk2-product-w104.md`,
  `TAPE_VISION.md`, `MACHINE_LAW.md`.
- **Acceptance boundary (from `emender_review_w122.json`):** W122 A10 10GB is
  accepted bounded 10GB only. The 100GB token run is NOT launched/authorized.
  Before any actual 100GB build: this bounded design+preflight meeting the
  provisional caps (XSTK2 <= 80,000,000,000 B; scratch/order+metadata
  <= 256,000,000,000 B; peak build/query RSS <= 256 GiB = 274,877,906,944 B;
  wall <= 86,400 s), a sidecar-free independent streaming exact global oracle
  pre-registered/calibrated vs A3/A10 frozen oracles with a predeclared pattern
  set/hash, one global TERM/SEP/no shards, Tier2 oracle_only/no mutation, no
  100GB Tier2/G4, and a separate operator go-ahead.

---

## 1. What is designed (and what is preserved)

A bounded-memory/streaming construction of the **100GB direct mode-2 global
XSTK2** (sidecar-free built-in tokenizer; no A100 Tier-1 dependency, no
sidecar), preserving every law:

- **one generic `SymbolTape` path** after the tokenizer front-end; byte and
  token alphabets differ only by word width/range and the declared uniform
  boundary policy (`SEP=100278` after every document including empty documents,
  one global `TERM=100279` at the complete-corpus end). No codec chooser, no
  scale threshold, no hidden env gate, no second product surface;
- **one global token suffix order** over `S = tokens(doc_0) SEP … tokens(doc_{D-1}) SEP TERM`,
  `N = token_count + doc_count + 1`;
- **global 64-bit bases/carry/SA/wavelet/C/docs/token_starts**; optional
  execution ranges are lexical intervals of the one global order carrying only
  global base/carry (range-size invariant, excluded from the logical digest and
  never read by query);
- **no `2^30` semantic shards, no `shard_dir`, no per-shard `TERM`, no
  `virtual_base`, no semantic sharding, no query aggregation**; historical
  sharded `XSTK1` refused by name;
- **byte/identity law unchanged**: the same logical members
  (`docs`, `token_starts`, `C`, `wavelet`, `SA samples`) and
  `logical_index_sha256` definition; the streaming mechanics change only
  execution/scheduling, never the logical index or query answers.

The design is executed by the existing product `xsa token-build` (direct
mode 2, generic `symbol_expansion` engine) once the bounded kernels are
implemented in a separately authorized lane; W123 makes **no** such source edit.

---

## 2. Verified canonical assets and projections (read-only)

All checks in `assets_verified.json`; before/after snapshots in
`asset_snapshot_before.json` / `asset_snapshot_after.json`; no mutation in
`no_mutation.json`.

| Asset | Verification |
|---|---|
| 100GB raw prefix | canonical path `/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt`: 100,000,000,000 B, sha256 `de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd` re-verified (matches W97/W119/W122 and `pile-head100.sha256`). The lane brief's `/mnt/nvme2n1/erikg/w97/raw100g/pile-head100.txt` is absent on this host (recorded in `assets_verified.json:path_resolution_notes`); `/mnt/nvme2n1/erikg/pile-head100.txt` is a 100,000,000,000 B W57/W92 copy (stat-verified; W97 recorded the same SHA). |
| `pilemap100` (docs map) | `MANIFEST.json` 20,850 B `65cce205…`, `seps.bin` 66,494,092 B `daab7cf7…`, `meta.bin` 548,073,068 B `ae89d3d8…`; XSEP v1 / XPM1 v1 / manifest coverage doc_count 16,119,767, corpus_bytes 100,000,000,000, partial_tail true verified. |
| Tokenizer bundle | `tokenizer.json` 7,137,558 B `18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300`, `tokenizer_config.json` 332 B `61ee5d65…`, canonical vocab sha256 `865b2fe9…` (vocab_size 100,278) via pinned `tokenizers 0.22.2`. |
| Frozen A3/A10 read-only assets | A3/A10 Tier-1 manifests, A3/A10 Tier-2 manifests, A10 frozen oracle jsonl `df3aacd2…`, A3/A10 raw and A3 container hashes all verified; Tier-2 shard payloads stat-only. |
| Disk placement | free bytes nvme1 3.066 TB, nvme2 5.196 TB, worktree fs 1.089 TB, `/tmp` (root fs, 93% used) 1.089 TB. Required peak = design scratch 209.14 GB + partial output 62.31 GB + 10% = **298.59 GB**; all candidate roots clear the formula, but `/mnt/nvme2n1` (or `/mnt/nvme1n1`) is the preferred scratch/output root, not `/tmp`. |

Expected counts (`projections.json`):

| Quantity | Value | Basis |
|---|---:|---|
| `doc_count` | **16,119,767** | exact from `pilemap100` MANIFEST/XSEP/XPM1 |
| `token_count` (projection) | **24,543,732,330** | A10 measured density 2,454,373,233 / 10,000,000,000 = 0.2454373233 tokens/byte x 100e9 (range 24.25B–24.54B between 100MB and A10 densities); **projection only — no 100GB tokenization run** |
| `symbol_count` `N` | **24,559,852,098** | `token_count + doc_count + 1` (one global TERM) |
| `separator_count` / `global_terminator_count` | 16,119,767 / 1 | uniform boundary policy |
| `parse_l1_m` / `parse_l1_k` (projection) | 794,063,213 / 758,789,866 | A10 measured `m/N`, `k/N` ratios |
| XSTK2 output (projection) | **62,305,727,559 B** (62.31 GB) | A10 measured 2.5369 B/symbol x N; cap 80 GB -> ratio 0.779, headroom 17.69 GB |

---

## 3. Current engine at corpus scale (source-derived + W122 A10 calibration)

### 3.1 Measured W122 A10 calibration (authoritative reference)

`N_A10 = 2,455,979,819`, `D_A10 = 1,606,585`, `m_A10 = 79,406,147`,
`k_A10 = 75,878,820`, 7 PFP levels, output 6,230,559,080 B, scratch peak
12,691,004,613 B, peak tree RSS 81,784,004,608 B (76.17 GiB), xsa peak RSS
79,640,300 KB, wall 6,332.841 s (tokenize 3,772,055.56 ms single-threaded;
PFP chain + expansion 2,460,312.16 ms; pack 24,907.31 ms; open validation
39,591.48 ms), query max RSS 12,490,896 KB, open validation 38,356 ms.
Per-symbol ratios: output 2.5369 B, scratch 5.1668 B, tree RSS 33.30 B,
query RSS 5.085 B, wall 2.579 µs.

### 3.2 Current corpus-scale memory/scratch (per stage, 100GB projection)

`memory_ledger.json:current_engine_100gb_projection` lists every structure with
its formula; stage sums (conservative upper bounds) and the measured linear
projection:

| Stage | Dominant current structures (formula @ 100GB) | Current projection | vs cap |
|---|---|---:|---|
| Front-end tokenize + `SymbolTape` | `symbols Vec<u32>` 4N = 98.24 GB (+ `reserve((content_bytes+D+1))` upper bound 400.00 GB), `rows` 48D = 0.774 GB, docs map open 1.03 GB, per-doc transient ~0.28 GB | stage sum **598.47 GB** | > 256 GiB |
| PFP chain (`run_pfp_chain`) | `q=index_order_tape()` 4N = 98.24 GB (allocated **before** the charged budget refusal), `write_ids_column` transient `8N + 4N` = 294.72 GB, parse decoded u64 `8N` = 196.48 GB, resident tail arena `<=12N` = 294.72 GB; SCRATCH `Q.ids 4N`, `parse.u64 4m`, `typemeta 9k`, `naming.records 24m`, `occ.ends 8m`, `inverse 4m` | stage sum **1,708.66 GB**; charged naming workspace **589.44 GB** > 64 GiB; charged scratch **196.48 GB** > 32 GB | refuse |
| Owned-offset expansion | `tape.symbols` 4N, `q_symbols` 4N, `occ_of_pos` 8N, `order` 8N (four N-arrays = 589.44 GB), `seen` NVec<bool> 24.56 GB, `parse.ids` 8m + `freqs/strides` 16k + `inverse` 8m + `occ_start/rep_len/succ` 24m = 50.80 GB, plus `RefineWs.tmp <= 8N` per active worker | stage sum **854.38 GB**; linear A10 peak **817.84 GB** (2.975x cap) | > 256 GiB |
| Global BWT/wavelet/C/SA | `sa_q` 8N, `q` 4N, `bwt` 4N, inversion `lf` 8N + `rev` 4N; wavelet `cur` 4N + `next` 4N + packed `17N/8` = 52.20 GB + rank blocks 6.52 GB; `sa_samples` 3.07 GB; `bwt_sha` temp 4N | stage sum **1,142.42 GB** | > 256 GiB |
| Container pack (`build_xstk2_bytes`) | member copies (wavelet `to_member` 58.70 GB + docs/token_starts/counts 0.58 GB + sa 3.07 GB) + whole `out Vec<u8>` 62.31 GB + resident tape 98.24 GB + wavelet 58.70 GB | stage sum **281.62 GB** | > 256 GiB |
| Query open (`Xstk2Index::open`) | whole container `read_to_end` 62.31 GB + `WaveletGlobal::from_member` copy 58.70 GB + `docs` 0.774 GB + samples 3.07 GB + duplicate-sample bitmap 3.07 GB | **127.93 GB** (linear 0.465x cap) | fits, but O(N) whole-file read |

Measured linear projections (`linear_a10_calibration_projection`): build tree
RSS **817.84 GB** = **2.975x** the 256 GiB cap; scratch **126.91 GB** (0.496x);
query RSS **127.91 GB** (0.465x); wall **63,329 s** (0.733x of 86,400 s; of which
single-threaded tokenization alone is 37,721 s).

### 3.3 Current-engine fail-closed evidence

`caps_and_failclosed.json`:

- constants read from `xsa/src/symbol_expansion.rs`:
  `PFP_WORKSPACE_BYTES_PER_SYMBOL=24` (8 decode + 16 tail arena),
  `PFP_MAX_NAMING_WORKSPACE_BYTES=68,719,476,736` (64 GiB),
  `PFP_SCRATCH_BYTES_PER_SYMBOL=8`, `PFP_MAX_SCRATCH_BYTES=32,000,000,000`;
- at projected `N = 24,559,852,098`: naming workspace charge `24N = 589,436,450,352 B`
  > 64 GiB (max n = 2,863,311,530) and scratch charge `8N = 196,478,816,784 B`
  > 32 GB (max n = 4,000,000,000) -> current engine refuses fail-closed with
  `TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED` **before any 100GB build**;
- source order: `run_pfp_chain` allocates `q = tape.index_order_tape()` (4N)
  **before** `pfp_stage_budgets(n)` refuses (`q_tape_allocated_before_budget_check=true`).
  The bounded design moves every charge ahead of any O(N) allocation;
- charged-budget unit tests pass (`cargo test ... pfp_naming_workspace`:
  2 passed), including `pfp_naming_workspace_refuses_above_explicit_cap`.

---

## 4. Bounded-memory / streaming design (per stage)

Common rules:
- **One mode / dial**: every stage declares a fixed resident credit
  (`<= 32 GiB` per stage process); page-cache-backed MAP_SHARED scratch extents
  are charged in the **scratch ledger**, not the RSS dial.
- **Charged budget before allocation**: each stage computes its exact charge
  formula from `N`, `D`, `m`, `k` and the declared credits and refuses with
  numbers before allocating any O(N) or O(m) structure.
- **MACHINE_LAW**: sequential scans, stable distribution to contiguous groups,
  depth-first MiB-block pread/pwrite for external extents; no random page-per-row
  gather at scale.
- **All named refusals** are fail-closed with numbers; no silent fallback.

### S0 Charged budget gate

Before any stage allocates: compute `N` charge from the docs map + token
projection; refuse by name if:
- `xstk2_projection > 80,000,000,000` (`TOKEN_INDEX_OUTPUT_CAP_REFUSED`);
- any stage scratch ledger peak `> 256,000,000,000` (`TOKEN_INDEX_SCRATCH_BUDGET_REFUSED`);
- any stage dial credit `> 32 GiB` or projected tree RSS `> 256 GiB`
  (`TOKEN_INDEX_RSS_CREDIT_REFUSED`);
- `statvfs` free on the scratch/output root `< scratch_peak + output + 10%`
  (`TOKEN_INDEX_FREE_SPACE_REFUSED`, with numbers);
- projected stage wall from measured throughput pushes cumulative `> 86,400 s`
  (`TOKEN_INDEX_WALL_BUDGET_REFUSED`).

### S1 Front-end tokenization -> packed tape (streaming)

- Stream documents in m15 ordinal order from `pilemap100` (seps/meta offsets,
  never inferring boundaries from `0x1e` content). Per-doc bounded read +
  tokenize with a declared `max_doc_bytes` credit (measured map max
  47,678,952 B; A10 max 8,394,481 B); validate content IDs 0..=100277 and exact
  per-token byte tiling (`BuiltinTokenizer::tokenize_bytes` unchanged).
- Write the symbol tape to scratch as a **generic alphabet-width packed tape**
  (`ceil(word_bits/8)` bytes: 3 B token / 1 B byte) sequentially from a small
  write buffer; accumulate the exact `token_id_stream_sha256` (17-bit packed
  hasher state is O(1)) and per-doc `token_counts` digest; spool `docs` (16 B),
  `token_starts` (16 B) and counts (4 B) rows to scratch — never O(N) RAM.
- One sequential reverse block pass over `S` writes `Q.ids`
  (`Q = rotate_left(reverse(S), 1)`), then deletes `S`. Identity hashes are
  unchanged (same digest definitions over the same sequences).
- **Resident**: `workers*(tokenizer + max_doc_bytes + ids + spans) + reorder
  window + O(1)` <= 16 GiB credit. **Scratch**: stage peak **147.94 GB**
  (`S 3N + Q 3N + 36D`), then `Q + spools` ~ 74.3 GB.

### S2 Generic PFP parse recursion + lift (bounded credits)

- `pfp_parse ids` **streams** the packed lower tape in bounded blocks
  (64 MiB stripe; read through the existing mapping) instead of allocating the
  decoded `u64` n-array (`8N`) or a tail arena proportional to `n`. The trigger
  needs only `PFP_W-1 = 7` carry symbols at stripe edges; windows crossing an
  edge are owned by the stripe containing their start and read lookahead from
  the mapping (execution-only cut, no logical boundary change).
- All `m`-sized columns (`parse.u64`, `typemeta`, `naming.records`, `occ.ends`,
  `inverse`) remain MAP_SHARED scratch extents charged in the scratch ledger.
- Ambiguous tails always spill to a bounded charged extent with a declared
  ceiling (24 GB); resident tail credit fixed at 4 GiB (never scaled with `n`);
  tail gather uses depth-first MiB-block pread/pwrite.
- `pfp_lift` keeps fixed `LIFT_SORT_BYTES=2 GiB`, `LIFT_FREE_BYTES=2 GiB`; the
  wave count is execution-only and range-size invariant (exact inverse).
- **Resident**: `fixed + 64 MiB decode block + min(tail_volume, 4 GiB) +
  O(workers)` <= 32 GiB credit, independent of `n`. **Scratch**: `Q.ids 73.68 GB
  + L1 live columns 13.18 GB + naming.records 19.06 GB + occ.ends 6.35 GB +
  tails ceiling 24 GB + higher levels <= 1.5*L1 19.76 GB` = **156.04 GB**.
  Refusals: `TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED`,
  `TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED`,
  `TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED`.

### S3 Owned-offset expansion (streaming stable MSD distribution)

- Partition the global order by first symbol via bounded sequential passes over
  `Q.ids`; **group position lists stay ascending by position after every
  stable route**, so occurrence metadata joins remain monotone/sequential
  (occurrence prefix `occ_start` `5*m` = 3.97 GB in RAM; successor rank via
  sequential reads of the lifted inverse column).
- Refine each group by symbol digit up to a declared in-RAM position credit;
  groups larger than the credit split across sequential passes by the next
  symbol. Leaves `<= SORT_LEAF=32` or depth `>= PREFIX_CUTOFF=64` use the exact
  comparator; equal-window groups are ordered by `(successor phrase rank,
  position)` exactly as today. No direct suffix oracle in the builder.
- Final ranks use global 64-bit bucket bases. The emit pass writes **BWT**
  (`Q[p-1]`, wrap `Q[N-1]=TERM`) and **SA samples** (`(p+1) mod N` every 64th
  rank) sequentially in final rank order, so no whole-`SA_R` spool is needed
  and the random `Q[sa_q[r]-1]` gather of the current kernel is eliminated.
  Optional `exec_range_dir` rows carry global base/carry only.
- **Resident**: position credit (`<= 2^31` positions x 5 B = 10 GiB) +
  `RefineWs.tmp` + `occ_start` + group directory + workers <= 32 GiB credit.
  **Scratch**: `Q.ids 73.68 + L1 columns 13.18 + BWT 73.68 + SA samples 3.07` =
  **163.61 GB**. Pass cost: at least `ceil(N / pass_credit)` first-symbol range
  passes, each one sequential `Q` read (73.68 GB); projected streaming-pass wall
  800 s. Refusals: `TOKEN_SPACE_EXPANSION_CREDIT_REFUSED`,
  `TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED`,
  `TOKEN_SPACE_EXPANSION_ORDER_INVALID` (streamed permutation/strict-order
  verification).

### S4 Global BWT/wavelet/C/SA index (streaming levels)

- Build the 17-level global wavelet by streaming stable-partition passes over
  the BWT scratch file: each level reads BWT sequentially (3 B/symbol), writes
  the packed bitvector `N/8` and 512-bit rank blocks `ceil(N/512)*8`, and writes
  the permuted next-level BWT (ping-pong). `C` table (100,281 u64 = 0.8 MB) and
  global 64-bit counters stay small; SA samples are already global 8 B.
- Cross-check `C` frequencies against the wavelet histogram; BWT inversion is a
  streaming single-cycle LF walk (no whole-`N` `lf`/`rev` arrays, no `4N`
  `bwt_sha` temporary — hash streamed blocks).
- **Resident**: blocked stream buffers + C table <= 16 GiB credit.
  **Scratch**: `BWT current 73.68 + BWT next 73.68 + packed 52.20 + rank blocks
  6.52 + samples 3.07` = **209.14 GB** (peak stage; 0.817x cap; headroom
  46.86 GB). Refusals: `TOKEN_INDEX_WAVELET_INVALID`,
  `TOKEN_INDEX_C_TABLE_MISMATCH`, `TOKEN_INDEX_SCRATCH_REFUSED`.

### S5 Container pack and publish (streaming)

- Write header placeholder, members in ascending id order with 8-byte
  alignment, directory and footer to `OUT.partial`; hash each member and the
  canonical logical digest incrementally; **no whole-container `Vec<u8>`**.
  `docs`/`token_starts`/counts stream from the S1 spools; the wavelet member
  streams from the per-level packed/rb files; SA samples, `exec_range_dir`,
  `span_binding` and manifest are small/streamed.
- Fail-closed open validation streams the `.partial` file (member SHA-256,
  structure, one global TERM, `SEP == doc_count`, no sharded fields), atomic
  `hard_link` publish, pre/post input hash no-mutation checks.
- **Resident**: I/O buffers (<= 8 MiB) + manifest. **Scratch**:
  `wavelet members 58.70 + docs/token_starts/sa 3.59 + partial output 62.31` =
  **124.67 GB**. Refusals: `TOKEN_INDEX_OUTPUT_EXISTS`,
  `TOKEN_INDEX_OUTPUT_PATH_REFUSED`, `TOKEN_INDEX_INPUT_MUTATED`,
  `TOKEN_INDEX_OUTPUT_CAP_REFUSED`.

### Query (RSS <= build cap, honest latency)

- **Current**: `Xstk2Index::open` reads the whole container into `raw`
  (62.31 GB projected) and copies the wavelet out of it; projected open RSS
  **127.93 GB** (linear 0.465x of 256 GiB cap; A10 measured 12.49 GB -> 0.465x).
- **Design**: stream open (header, directory, member-by-member validation and
  hashing over `pread`/bounded blocks; retain one wavelet copy) ->
  **62.56 GB** projected (0.228x cap): wavelet 58.70 GB + samples 3.07 GB +
  docs 0.774 GB. Query RSS stays <= the build cap.
- **Honest latency (no serving claim):** open validation scales linearly from
  A10 38.4 s / 6.23 GB to **~384 s** projected at 100GB (plus per-query µs–ms
  LF/rank work with `SA_STRIDE=64`). Direct mode-2 `--op query` byte spans use
  on-demand document re-tokenization: A10 measured **21.2–21.3 min per
  86-pattern invocation** (15,148 docs / 709M tokens re-tokenized); a 100GB
  invocation scales with the re-tokenized occurrences. No serving threshold or
  claim is made.

---

## 5. Memory/scratch ledger summary and headroom

From `memory_ledger.json:bounded_design_100gb_ledger` (formulas per structure in
the ledger):

| Stage | Scratch peak (100GB) | Resident credit ceiling | Primary cap check |
|---|---:|---:|---|
| S1 front-end tokenize + tape | 147.94 GB | 16 GiB | scratch <= 256 GB |
| S2 PFP parse + lift | 156.04 GB | 32 GiB | scratch <= 256 GB |
| S3 owned-offset expansion | 163.61 GB | 32 GiB | scratch <= 256 GB |
| S4 global BWT/wavelet/C/SA | **209.14 GB** | 16 GiB | **peak; 0.817x cap, 46.86 GB headroom** |
| S5 container pack/publish | 124.67 GB | 8 GiB | output <= 80 GB |
| Query open (streaming) | — | 62.56 GB RSS | <= 256 GiB cap (0.228x) |

Cap-compliance summary (`checks.json:cap_compliance_design`, all ok):

| Cap | Projected | Ratio | Headroom |
|---|---:|---:|---:|
| XSTK2 <= 80,000,000,000 B | 62,305,727,559 B | 0.779x | 17.69 GB |
| scratch/order+metadata <= 256,000,000,000 B | 209,142,490,661 B | 0.817x | 46.86 GB |
| peak build/query RSS <= 256 GiB | 32 GiB/stage credit (projected tree <= ~96 GiB); query 62.56 GB | <=0.35x | >=160 GiB |
| wall <= 86,400 s | 32,368 s (9.0 h) | 0.375x | 54,032 s |

Design wall breakdown (projections from measured A10 throughput): parallel
front-end tokenize 4,715 s (8 workers; current single-thread linear would be
37,721 s) + reverse tape pass 300 s + PFP chain 13,617 s + in-RAM expansion sort
3,879 s + streaming expansion passes 800 s + streaming order verification
7,108 s + streaming 17-level wavelet 1,700 s + streaming pack 249 s = 32,368 s.

**Limits/assumptions (honest):**
- All 100GB numbers are projections: counts from A10 density, memory/scratch
  from source formulas plus measured A10 linear calibration, wall from measured
  A10 per-stage throughput. No 100GB run exists.
- `parse_l1_m/k`, tails volume, max phrase stride, and per-stage L2/L3 entries
  at 100GB are projections from A10 ratios; the implementation lane must
  measure them and the charged budget gate must refuse if actuals exceed the
  ledger (tail ceiling 24 GB, higher levels <=1.5x L1).
- The 17-level wavelet streaming pass count and the expansion streaming pass
  count are engineering estimates; the wall cap check must be re-evaluated from
  measured stage throughput before any 100GB run.
- Shared-host contention is real (W122 A10 build wall varied 5,575–6,336 s;
  the A10 oracle calibration loadavg rose 51 -> 103 at 96 workers). Wall
  projections must be re-measured on the actual gate host.
- The bounded kernels are **design-only** in W123 (no product source edit
  authorized). Implementation and exactness/range-invariance/global-order/guard
  gates are prerequisites before any 100GB run.
- No cap relaxation is assumed or requested.

---

## 6. Pre-registered sidecar-free streaming exact global oracle

- **Oracle:** `gates/token_space_stream_oracle_w123.py` (independent gate code,
  not product code). It reads only the raw corpus, docs map (`seps.bin` +
  `meta.bin` + manifest), and the bound tokenizer/config via pinned
  `tokenizers 0.22.2`; it reads **no** Tier-1/Tier-2/index/shard data and writes
  no persistent token stream or index.
- **Semantics:** exact global answers over `S = tokens(doc) SEP … TERM`:
  occurrences never cross SEP; `next_symbol` is content or SEP at doc end; TERM
  never appears in histogram/pattern; `support == content_support + sep_count ==
  sum(histogram)`; `status in {OFF_CORPUS, FORCED, FORK}`; also recomputes exact
  per-doc u32 `token_counts_sha256` and 17-bit LSB-first
  `token_id_stream_sha256`, plus exact framing-byte (`0x1e`) and per-token byte
  tiling checks.
- **Bounded streaming:** documents streamed in m15 ordinal order; parallel over
  disjoint contiguous doc chunks (each worker sequential pread, one doc buffer,
  pattern counters, bounded chunk packed buffer); parent stitches the 17-bit
  stream digest carry across chunk boundaries; memory formula
  `workers*(tokenizer + max_doc_bytes + ids + spellings) + 4*doc_count +
  patterns*(1+sigma_next)`, independent of `N`; no spool.
- **Pre-registered pattern set** (`predeclared_patterns.json`,
  `predeclared_100gb_patterns.ids`): **122 unique patterns** = frozen A10
  Tier-2 42 + A10 depth sample 40 + W119 shallow-wide/SEP 7 + A3 frozen
  expected 20 + A3 depth/SEP 18, deduplicated in fixed order. Canonical pattern
  list sha256 `ad58040ead0fd89ad9bc310e6cfd019aa1f9254217e493aa39e3ce384b127a5c`;
  ids file sha256 `d3139b305cc16700484cdbefb9405ff756512e2150bd3b505a2045d59a276acd`.
  A future 100GB oracle run MUST use exactly this set and ids-file hash; any
  change needs a new pre-registration receipt before the run.
- **Read-only calibration** (`oracle_calibration.json`; expected answers from
  the frozen Tier-2 manifests via read-only `LazyTier2Index`):
  - **A3 full** (2,209 docs, 3,956,451 B): **122/122** patterns exact
    (status/support/content_support/sep_count/histogram); tokens 833,594;
    17-bit stream sha `90aa05fe…` == accepted A3 Tier-1; wall 1.38 s, 8 workers.
  - **A10 full** (1,606,585 docs, 10,000,000,000 B): **122/122** patterns exact
    vs frozen A10 Tier-2; `token_id_stream_sha256 81c17b4a…` and
    `token_counts_sha256 5c8c4f4b…` == accepted A10 Tier-1; tokens 2,454,373,233;
    framing bytes 1,606,584 and tiling docs 1,606,585 checked; wall 170.3 s at
    96 workers (loadavg 51.3 -> 103.4), parent max RSS 1,097,656 KB, child max
    RSS 1,832,636 KB.
  - The oracle was **NOT** run on the 100GB raw. Linear 100GB projection
    ~1,700 s at 96 workers plus raw hashing.
- **For the future 100GB gate:** combine this independent streaming query oracle
  (predeclared set/hash above) with the accepted independent XSTK2 BWT/LF/SA
  order certificate (W122/W119 design: full wavelet decode + LF single cycle +
  all-N reconstruction + all SA samples + all adjacent rank pairs, calibrated
  against the direct-SA oracle on A3/100MB). A full 100GB all-N direct-SA
  oracle is infeasible under the provisional caps; the limit is stated, not
  silently skipped. No 100GB Tier-2/G4 oracle exists or is authorized.

---

## 7. Required review metadata

- **`index_object_model`** (`design_confirmation.json`): one global suffix order
  over the complete tokenized corpus; one global `TERM` at complete-corpus end;
  `SEP` after every document including empty; global docs/token_starts tables;
  one global BWT/wavelet/FM/C/SA with global 64-bit bases/carry; optional global
  base/carry execution-range directory only (execution-only, range-size
  invariant); no semantic shards/`shard_dir`/per-shard TERM/`virtual_base`/shard
  aggregation.
- **`range_invariance`**: required exact (`logical_index_sha256`, logical
  members, normalized query JSONL, byte spans) across range sizes
  0/1048576/16777216; A10 basis from W122 (`9b8e8748…` identical across policies).
- **`global_order_oracle`**: sidecar-free independent streaming exact global
  oracle pre-registered/calibrated; exact equality required; Tier-2 reuse
  `read_only_oracle_only`; limits stated.
- **`path_unification`**: one generic `SymbolTape` engine, only alphabet word
  width/range and thin artifact/query adapters differ; no hidden env gate, no
  second surface; evidence in `path_unification.json`.
- **`tier2_role`**: `oracle_only` (read-only, no mutation; no format reuse; no
  100GB Tier-2/G4).
- **Guard evidence:** whole-product guard raw report sha256
  `61a640abdb8286373bde2af9b661b447375bdf53e2d96c1b59d3b52cbe50bad0`, byte-identical
  to the W120/W121/W122 baseline (by_class i=126, ii=146, iii=370,
  unregistered=0; raw forbidden 370 pre-existing byte-path hits preserved
  unchanged), effective forbidden 0 under the existing narrow W104
  operator-approved exception (unmatched=0, new token/XSTK2 module class-iii=0,
  no new waiver); `path_unification.json` `TOKEN_SPACE_INDEX_CONFIRMATION_VALID`;
  product source unchanged (`git diff --name-only 0b61319c -- xsa` empty); new
  W123 oracle code clean under the sharded-architecture markers (harness hits
  classified as explicit `false` declarations / prohibition prose only).

---

## 8. Validation, reproduce, and non-authorization

- Receipt `checks.json:all_ok = true`; `MANIFEST.sha256` verified
  (`MANIFEST.verify.json: ok=true`, 32 files); before/after asset snapshots
  identical (`no_mutation.json`); no large `*.xstk2` under any touched root
  (`no_100gb_output.json`).
- Reproduce (bounded, read-only; ~4.5 min, 96 workers for the A10 calibration
  at shared-host load; raw 100GB hash ~70 s):
  ```sh
  python3 gates/token_space_xstk2_w123_preflight.py \
    --out-dir gates/receipts/architecture-b/token-space-index/bounded-100gb-design-preflight-w123 \
    --work-dir /tmp/w123-design-preflight --workers-a10 96 --workers-a3 8
  ```
  Standalone oracle (pinned interpreter; read-only):
  ```sh
  /mnt/nvme2n1/erikg/emend/phase4/tpilot/venv/bin/python \
    gates/token_space_stream_oracle_w123.py --corpus RAW --docs-map MAP \
    --tokenizer TOKENIZER_JSON --tokenizer-config CONFIG_JSON \
    --patterns gates/receipts/architecture-b/token-space-index/bounded-100gb-design-preflight-w123/predeclared_100gb_patterns.ids \
    --out OUT.jsonl --meta-out META.json --workers N --hash-raw
  ```

**Explicit non-authorization:** the 100GB token build is NOT authorized and NOT
launched in W123; no 100GB XSTK2 container exists; the 100GB streaming oracle
was not run. Implementation of the bounded kernels in a separately authorized
lane, a fresh gate on the final caps, and an explicit operator go-ahead are all
required before any actual 100GB build. No 100GB acceptance/readiness-to-run,
G4, Pile, serving or scale claim is made.

---

## 9. W124 implementation addendum (bounded kernels; approved deltas + status)

**Lane W124** (base `364a7da6`; isolated worktree, one writer; no push/merge; **no
100GB build/container**).  This addendum records the implementation facts that
differ from the W123 projections above (supervisor-approved deltas) and the
implemented vs remaining bounded kernels.  No cap was relaxed.

**Approved ledger deltas (supervisor decision, recorded honestly):**
- **Q.ids / PFP column width = 4 B/symbol (not 3 B).**  The shared
  `XSCIDS01`/`XSCTYP01`/`XSCINV01` column format (`xsa/src/build_pfp/columns.rs`,
  `xsa/runtime/pfp/columns.hpp`) pins `width = col_width(k-1)`; for the 100280
  alphabet that is 4 B.  The shared byte/token column format is unchanged (byte
  pins preserved); the internal S3/S4 BWT scratch file is 3 B packed symbols
  (`ceil(17/8)`).  With actual 4 B `Q.ids`: S1 ~172.5 GB, S2 ~206 GB (incl. the
  24 GB tail ceiling and the lift wire+inverse charge), S3 ~188.2 GB, S4
  **209.14 GB** (3 B BWT ping-pong + packed/rb/samples).  S4 remains the peak at
  0.817x the 256 GB scratch cap (46.86 GB headroom).
- **`pfp_lift` scratch cap is census-charged, not a fixed 2 GiB assertion.**  The
  lift `cap` argument is now `max(2 GiB, child.owned*16 + 64 + child.n*width)`
  checked against the 256 GB scratch cap with `TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED`
  (W123 fixed `LIFT_FREE_BYTES=2 GiB` would refuse a 100 GB child census).
  `LIFT_SORT_BYTES` (RSS dial) stays 2 GiB; the byte path is untouched.
- **Ambiguous tails**: the charge/ceiling is implemented in the Rust planner
  (`pfp_tail_credit_check`, 4 GiB resident credit, 24 GB scratch ceiling,
  `TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED`), and the A10 P1 tail volume
  21,299,072,720 B fits the 24 GB ceiling.  The C++ batched/streamed tail
  compare is **not** implemented in W124 (explicit remaining blocker, §9.3).
- **S4 BWT-inversion self-check** becomes a streaming single-cycle LF walk over
  the wavelet (no `lf`/`rev`/`4N bwt_sha` arrays); its wall is priced in the S0
  wall model.  Implementation is **not** completed in W124 (§9.3).

### 9.1 Implemented in W124 (verified)

- **S0 charged-budget-before-allocation gate** (`xsa/src/bounded.rs`,
  `xsa/src/token_build.rs`, `xsa/src/symbol_expansion.rs`): accepted caps
  (`XSTK2 <= 80,000,000,000`; scratch ledger `<= 256,000,000,000`; per-stage
  credit `<= 32 GiB` and projected tree RSS `<= 256 GiB`; wall `<= 86,400 s`;
  `statvfs` free `>= (scratch_peak + output) * 1.10`) are charged from projected
  or actual `N, D, m, k` and refuse *before* any corpus-proportional allocation
  with `TOKEN_INDEX_OUTPUT_CAP_REFUSED`, `TOKEN_INDEX_SCRATCH_BUDGET_REFUSED`,
  `TOKEN_INDEX_RSS_CREDIT_REFUSED`, `TOKEN_INDEX_FREE_SPACE_REFUSED`,
  `TOKEN_INDEX_WALL_BUDGET_REFUSED`, `TOKEN_INDEX_SCRATCH_REFUSED`,
  `TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED`,
  `TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED`,
  `TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED`.  Pre-tokenize (docs-map
  projection), post-tokenize (actual `N`) and post-PFP (actual/charged) checks.
- **S1 streaming front-end** (`ProductTapeSink` in `token_build.rs`,
  `PackedTape`/`DocsSpool` in `bounded.rs`, `write_q_ids_from_packed` in
  `symbol_expansion.rs`): documents are tokenized in m15 order straight into a
  3 B packed `S` scratch tape plus a docs-row spool (never an O(N) `Vec<u32>`
  and never the `content_bytes` over-reserve); the 17-bit stream digest and
  per-doc counts digest are accumulated O(1); one bounded reverse pass writes
  `Q.ids` (4 B `XSCIDS01`) and retires `S`; `SymbolTape::from_bounded` validates
  the boundary policy by a sequential scan.  All three input modes stream.
- **Q.ids without transient O(N) copies**: `run_pfp_chain` charges budgets
  before writing `Q.ids` and no longer materialises `index_order_tape()` or an
  8 B/symbol `u64` copy.
- **Charged lift scratch**: `run_pfp_chain` reads the child census and passes a
  census-charged `cap` (see above) instead of the fixed 2 GiB.

Exactness at the accepted pins: A3 `logical_index_sha256`
`69fb6de6…` (oracle-writer logical members equal, range invariance, 38/38
frozen Tier-2, all-op direct-scan oracle, 35 refusal kinds, deterministic
rebuild, guard by_class preserved); A10 10GB direct mode-2 single rebuild
`logical_index_sha256` `9b8e8748…`; 100 MB token logical digest `39bf09c4…`;
byte SXI2 pins `ee8d83b1…` (91,598,584 B) and `5aa10bac…` (846,903,896 B).

### 9.2 Receipt

`gates/receipts/architecture-b/token-space-index/bounded-kernel-impl-w124/`.

### 9.3 Explicit remaining blockers (not completed in W124)

1. **S2 `pfp_parse ids` streaming decode**: the C++ parse still decodes the
   packed lower tape into a `u64[n]` array (`8*n`), charged at `8*n + controls`
   against the 32 GiB stage credit.  It fits A10 (19.65 GB) but refuses 100 GB
   fail-closed with `TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED` before allocation.
   A 100 GB build therefore still cannot pass S2.
2. **S2 bounded/streamed ambiguous-tail compare**: the C++ gather is still
   whole-`m` (spill-to-disk when over the resident credit); no batched or
   extended-prefix exact refinement yet.  The charge/ceiling refusal is in place.
3. **S3 streaming stable MSD distribution expansion + sequential BWT/SA emit**:
   the current expansion still materialises `Q` (4N) plus `occ_of_pos`/`order`
   (8N each) anonymously; `num_transient` exceeds the declared S3 32 GiB credit
   at 100 GB.  Not implemented.
4. **S4 streaming 17-level wavelet + streaming LF-walk self-check**: the wavelet
   builder still builds levels in RAM and the inversion check uses `lf`/`rev`.
   Not implemented.
5. **S5 streaming container pack/publish** and **streaming query open**: the
   writer still builds the wavelet member and whole container in memory; the
   reader still `read_to_end`s the whole container and copies the wavelet.  Not
   implemented.

### 9.4 A10 true-extent scratch-cap residual risk (W124 finding)

W124's approved monitor reported A10 scratch peak `31,783,946,917 B`
(`caps_ok=True`), but `parse.cpp` unlinks the `naming.records` extent
(`m*40 = 3.18 GB`) while keeping it mapped, and the monitor cannot see that
unlinked extent.  Under the design's 32 GiB S2 stage credit, the 21.30 GB A10
ambiguous-tail volume spills whole, so true concurrent extents are about
**35.5 GB** (`Q.ids 9.82 + unlinked naming.records 3.18 + spilled
ambiguous.tails 21.30 + parse.u64 0.32 + typemeta 0.61`), i.e. **~3.5 GB above
the W122 A10 32 GB scratch cap** while still well below the accepted 256 GB
provisional cap.  This is an explicit blocker/residual risk; resolving it
requires the S2 batched/streamed tail compare (or an approved A10 scratch-cap
adjustment for the bounded engine).  No cap was relaxed or silently hidden.

Consequently **no 100GB readiness/acceptance is claimed**, and the 100GB build
remains unauthorized: S2/S3/S4/S5 and the streaming open are prerequisites for
any 100GB run, together with a separate 100GB preflight/oracle acceptance and
operator go-ahead.

---

## 10. W125 bounded-kernel completion addendum (S2 streaming decode + bounded tails, streaming query open, corrected accounting)

**Lane W125** (base `270acbf0`; isolated worktree, one writer; no push/merge; **no
100 GB build/container**). Receipt:
`gates/receipts/architecture-b/token-space-index/bounded-kernel-completion-w125/`.
No cap was relaxed; the A10 32 GB scratch cap is enforced on the **corrected
true-extent union**. Acceptance is **not** claimed here; Emender/operator review
required.

### 10.1 Implemented in W125 (verified)

- **S2 `pfp_parse ids` streaming decode** (`xsa/runtime/pfp/parse.cpp`): the
  packed `XSCIDS01` lower tape stays mapped read-only instead of being decoded
  into a whole-`N` `u64[n]` array (`8n` = 19.65 GB at A10, 196.5 GB projected at
  100 GB). `scan_cuts_packed` scans bounded stripes with the `W=8` trigger
  lookahead carry per lane; root-scatter prefix words use
  `prefix_occurrence_packed` on the mapped packed tape; every decoded symbol is
  validated against the header alphabet. `pfp_naming_workspace_bytes` is now a
  fixed resident credit (4 GiB tail credit + bounded stripe controls `<= 32 GiB`)
  independent of `n`, so 100 GB no longer refuses S2 workspace before
  allocation. `run_tool` forwards the stage's own stderr (`PFP_ID_PARSE` /
  `PFP_GATHER` / `PFP_LIFT` reported scratch ledger and tail stats) to the build
  log.
- **S2 bounded batched ambiguous-tail compare**: tied prefix groups (equal first
  two prefix words) are refined **one group at a time** into one reused arena:
  fixed **4 GiB resident tail credit**; a single group over it spills to one
  reused extent capped at the declared **24 GB ceiling** and fails closed above
  it. The whole-`m` ambiguous-tail gather/spill (21.30 GB at A10) is gone. The
  exact comparator (`Tails::word`), ordinal tie-break and multiplicities are
  byte-identical to W124 (verified on the 100 MB `Q.ids` fixture, a synthetic
  deterministic recursive 3-level chain, forced-spill variants of both, and the
  A10 logical digest `9b8e8748…`).
- **Streaming query open** (`xsa/src/xstk2.rs`,
  `WaveletGlobal::from_file_region` in `xsa/src/symbol_expansion.rs`): header,
  footer and directory are read over bounded `pread`; padding, member SHA-256
  and sharded-magic checks stream over bounded blocks in the original order;
  the wavelet member is parsed directly from its container file region into the
  one retained copy (no whole-container `read_to_end` buffer, no second wavelet
  copy). All refusal names/precedence are preserved (A3 refusal battery + A10
  42/42 corruption battery pass). A10 query RSS: next-token/count/branch
  6.73–6.74 GB (W124 12.49 GB), `query` 8.50 GB (remainder is on-demand document
  re-tokenization).
- **Corrected scratch accounting** (`gates/w119_build_run.py`): the monitor
  charges the union, keyed by `(st_dev, st_ino)`, of directory-walk live files,
  open fds (including `(deleted)`), and file-backed `/proc/<pid>/maps` extents
  under the scratch root (including `(deleted)`); the cap is enforced on this
  true-extent union and the reported C++ ledger peaks are recorded. 100 MB
  self-test: corrected total 134,996,625 B = dir walk 109,994,738 B +
  unlinked/mapped 31,375,744 B (the unlinked `naming.records` extent `m*40` is
  now visible).

### 10.2 A10 proof under corrected accounting (W125)

Single direct mode-2 `k=0` build on nvme2 scratch (`-j 16`, no flags/env):
rc 0, wall **5022.295 s** (loadavg 98.11→15.12), output **6,230,545,696 B**
(`bb03741e…`), logical index SHA `9b8e8748…` == W122 pin, tree RSS peak
70,191,684 KB (S3/S4 still in RAM, see §10.3), and **corrected true scratch peak
16,304,443,793 B <= 32,000,000,000 B** (dir-walk peak 16,271,937,937 B at the
S.pak→Q.ids reverse pass; unlinked/mapped peak 3,176,251,580 B = unlinked
`naming.records` during P1; reported C++ scratch ledger peak 4,446,744,336 B;
A10 P1 tail volume 21,299,072,720 B with `tail_spill_bytes=0`). The A10 gate
(`gates/token_space_xstk2_w125_gate.py`, wall 2119.7 s) is exact: frozen
Tier-2 42/42, depth 40/40, 88 probes, direct-vs-Tier-1 spans equal, 42/42
refusals, independent global-order/sequence verifier, no mutation, guard
effective 0 under the existing narrow W104 baseline exception.

Required regressions all exact: A3 `69fb6de6…` (range invariance 0/262144/4096,
independent all-N oracle, 38/38 Tier-2, deterministic rebuild, refusals);
100 MB/1 GB byte SXI2 pins `ee8d83b1…` (91,598,584 B) / `5aa10bac…`
(846,903,896 B); 100 MB direct token `39bf09c4…`; cargo test release 162
passed / same 5 pre-existing failures / 0 new.

### 10.3 Still blocked in W125 (explicit; no 100 GB readiness claim)

1. **S3 streaming stable MSD distribution expansion + sequential BWT/SA emit**
   is not implemented: `expand_owned_offsets` still materialises `occ_of_pos`,
   `order` and the symbol tape in RAM. A10 fits the 128 GiB tree-RSS gate cap
   (measured 70.19 GB) but exceeds the declared 32 GiB S3 stage credit in RAM.
2. **S4 streaming 17-level wavelet + streaming single-cycle LF-walk self-check**
   is not implemented: wavelet levels and the `lf`/`rev` BWT-inversion
   self-check are still built in RAM.
3. **S5 streaming container pack/publish** (no whole-container `Vec`) is not
   implemented: `build_xstk2_bytes` still builds the wavelet member and the
   whole container bytes in memory.
4. **Actual 100 GB build remains unauthorized**: S3/S4/S5 streaming kernels, a
   fresh 100 GB preflight/oracle plan acceptance and a separate operator
   go-ahead are still required. No 100 GB Tier-2/G4, Pile, serving or scale
   claim is made.

Also recorded honestly: the C++ single-group tail refinement is sequential per
tied prefix group (exact and bounded; a 100 GB wall must be re-measured from the
implementation). The S2 charged ledger still includes the declared 24 GB
single-group spill ceiling as a conservative upper bound (S0 charged peak A10
~42.01 GB, 100 GB S4 209.14 GB, both versus the 256 GB provisional cap); the
measured A10 true extents are 16.30 GB.

---

## 11. W126 S3/S4/S5 streaming-kernel addendum (full bounded streaming kernels)

**Lane W126** (base `7b834fba`; isolated worktree, one writer; no push/merge; **no
100 GB build/container**). Receipt:
`gates/receipts/architecture-b/token-space-index/bounded-kernel-s3-s4-s5-w126/`.
No cap was relaxed. Acceptance is **not** claimed here; Emender/operator review
required.

### 11.1 Implemented in W126 (verified)

- **S3 streaming stable MSD distribution expansion + sequential BWT/SA emit**
  (`xsa/src/symbol_expansion.rs` `expand_streaming` / `expand_streaming_impl`):
  delta-varint ascending position runs in scratch; runs larger than the
  4,194,304-position leaf cap are split (parent deleted after distribution) by
  9+8 bit symbol digits and by 4 successor-rank bytes for equal-window EOF
  groups; runs `<= leaf_max` are refined in memory with the reference schedule
  (stable counting partition, `(successor phrase rank, position)` EOF order,
  exact comparator for `<= 32`/`>= 64`-deep leaves, global 64-bit bucket/rank
  bases); position-sorted groups preserved; no direct suffix oracle in the
  builder; BWT (`Q[p-1]` wrap drain) and SA samples `(p+1) mod N` emitted
  sequentially in final rank order; streamed permutation bitmap and
  leaf/cross-leaf strict-order verification (`TOKEN_SPACE_EXPANSION_ORDER_INVALID`);
  `Q.ids` and PFP L1 columns retired at S3 end. No whole-N in-RAM
  `Q`/`occ_of_pos`/`order`/`SA_R`; fixed S3 resident charge checked against the
  32 GiB stage credit before allocation (`TOKEN_SPACE_EXPANSION_CREDIT_REFUSED`).
- **S4 streaming 17-level wavelet + streaming single-cycle LF-walk self-check**
  (`build_wavelet_streaming`, `validate_wavelet_member_file`,
  `inverse_wavelet_decode_to_bwt`, `lf_walk_self_check`): levels stream from the
  packed BWT scratch through ping-pong next-level BWT extents into the final
  member layout with bounded buffers; header backfilled; streamed rank-block/
  zeros/padding validation; exact C-table vs BWT-histogram cross-check; inverse
  wavelet decode recovers the BWT sequentially; in-place packed 5 B LF extent
  (`lf` row; symbol recovered from the C table at walk time); single-cycle walk
  from the TERM row verifies the reconstructed reverse-Q digest and cycle
  closure; no whole-N `lf`/`rev`/`bwt_sha` arrays in RAM; LF-walk wall priced in
  the S0/S4 wall model; fail-closed wall cap preserved.
- **S5 streaming container pack/publish** (`xsa/src/xstk2.rs`
  `write_xstk2_file`; `token_build.rs` writes the `.partial` path directly):
  deterministic layout written incrementally with member SHA-256 and canonical
  logical digest; docs/token_starts streamed from rows; wavelet member and SA
  samples streamed from scratch files; no whole-container `Vec` and no member
  copy; refusals and streaming open validation/atomic publish preserved.
- **Ledger/wall**: `charge_stage_ledger` S3 ~237.93 GB (peak stage; 0.929× the
  256 GB cap), S4 ~209.40 GB, S5 ~124.61 GB at 100 GB projected; wall model
  prices streaming expansion passes + LF walk (1,664 ns/symbol at 8 workers =
  40,867 s <= 86,400 s cap). Fixed credits <= 32 GiB.
- **Tests**: `streaming_expansion_matches_naive_order_in_memory_and_external`
  (leaf_max 4M/8/4/2), `global_index_is_generic_and_range_invariant_for_byte_and_token_alphabets`
  (streamed wavelet member byte-identical to the in-memory reference; range
  invariance), `wavelet_from_file_region_matches_member_bytes`; cargo release
  163 passed / same 5 pre-existing failures / 0 new.

### 11.2 A10 10 GB proof under corrected accounting (W126)

Single direct mode-2 `k=0` build on nvme2 scratch (`-j 16`, no flags/env): rc 0,
wall **6382.369 s** (loadavg 17.51→7.88), output **6,230,545,696 B**
(`cf0e8553…`), logical index SHA **`9b8e8748…`** == W122 pin, tree RSS peak
**19,156,561,920 B** (19.16 GB; W125 70.19 GB), corrected true scratch peak
**28,307,848,586 B <= 32,000,000,000 B** (dir walk peak 25,758,564,434 B;
unlinked/mapped peak 14,735,878,978 B; union peak 28.31 GB at the S4 wavelet
ping-pong transition = 20.94 GB live + 7.37 GB transient still-open deleted BWT
extent; reported C++ ledger peak 4,446,744,336 B). Stage timings: tokenize
3,575.5 s; S3+S4 pipeline `expansion_total` 2,695.2 s (S3 `expansion_ms`
1,117.1 s); pack 13.6 s; open validation 32.3 s. The A10 gate
(`gates/token_space_xstk2_w125_gate.py`, wall 2233.1 s) PASS: frozen read-only
Tier-2 42/42, depth 40/40, 88 probes (86 exact + 2 over), direct-vs-Tier-1 spans
equal, 42/42 refusals, independent global-order/sequence verifier (wall
629.59 s), no mutation, guard effective 0. A3 exact (`69fb6de6…`), 100 MB/1 GB
byte SXI2 pins (`ee8d83b1…` / `5aa10bac…`), 100 MB direct token (`39bf09c4…`)
all exact.

### 11.3 Limits (honest)

- A10 build wall is 1.27× the W125 in-RAM kernel wall (6382.369 s vs 5022.295 s)
  under lower shared-host load; 100 GB wall must be re-measured on the gate host.
- The LF walk is a random single-cycle walk over the page-cache-backed LF extent
  (12.28 GB at A10; 122.8 GB projected at 100 GB); page-cache-backed scratch is
  charged in the scratch ledger per this design, not the RSS dial.
- The A10 corrected true scratch peak (28.31 GB) is 3.69 GB under the 32 GB cap;
  the S4 BWT ping-pong/deleted-extent transition is the driver.
- **Actual 100 GB build remains unauthorized**: complete S0–S5 acceptance, a
  fresh 100 GB preflight/oracle plan acceptance and a separate operator go-ahead
  are still required. No 100 GB Tier-2/G4/Pile/serving/scale claim.

## 12. W128 streaming / bounded independent order verifier addendum (closes W127 verifier blocker)

**Lane W128** (base `a909e90d`; isolated worktree, one writer; no push/merge;
**no actual 100 GB build/container/raw tokenization**). Artifact
`gates/xstk2_global_verify_streaming_w128.cpp` (gate-only; no product source
edit); harness `gates/token_space_xstk2_w128_bounded_verifier.py`; receipt
`gates/receipts/architecture-b/token-space-index/bounded-verifier-w128/`.
W119/W122/W126 verifier/receipts unchanged. No cap was relaxed.

- **What it verifies (same certificate, no whole-N arrays in RAM):** docs/
  token_starts/token_counts streamed SHA-256, C table, streamed wavelet
  rank-block/zeros/padding invariants, external ping-pong inverse 17-level
  wavelet decode to a 3-byte BWT, external LF build (sequential global rank),
  bounded block-cache LF single-cycle traversal (step-exact sequence SHA-256,
  every SA sample vs the LF cycle, n-cycle/closure), reverse-Q Tier-1
  17-bit stream + SEP/doc + TERM comparison, sample-order certificate and
  full all-(N-1) adjacent-rank strict-order/lcp-summary certificate on Q.
  All deterministic W119 certificate fields/hashes are preserved exactly.
- **Memory bound:** every buffer, block cache (`pread` 4 KiB blocks, no data
  mmap), permutation bitmap and bucket writer is charged to `--credit-bytes`
  (default **24 GiB**, inside the <= 32 GiB stage-credit intent); over-credit
  refuses fail-closed with `W128_VERIFIER_CREDIT_REFUSED`. Measured: A3 peak
  RSS 44.5 MB / accounted 33.7 MB; A10 default 24 GiB credit peak RSS
  24,950,268 kB = 23.79 GiB (accounted 25,621,829,064 B <= 24 GiB), vs the
  W119 linear verifier's 44,753,148 kB (44.75 GB) on the same container
  class; A10 reduced 8 GiB credit run peak RSS 8,244,624 kB = 7.86 GiB <=
  8 GiB (accounted 8,443,131,374 B) with an identical certificate and LF/Q
  cache eviction exercised (LF misses 239,964,566 vs 2,398,418).
- **100 GB projection (projection only; no 100 GB run):** process RSS
  <= 24 GiB charged credit, projected tree RSS ~26 GiB <= 256 GiB cap;
  external scratch peak ~392.96 GB (365.97 GiB: LF 122.80 GB + Q 73.68 GB +
  rank bucket files 196.48 GB) on nvme2 (free 5.1 TB), temporary post-build
  gate scratch separate from the product build's 256 GB scratch cap; wall
  projection ~16.2 h, dominated by the single-threaded bounded-RSS LF cycle
  walk (measured LF 4 KiB pread miss cost 2.01 us/miss from the 8 GiB credit
  run; base per-step cost from the A10 default run). Order Q cache misses are
  scaled from the measured A10 geometric hit ratio (~10.8% per thread at
  A10; ~1.1% projected at 100 GB with 24 GiB credit split over 32 threads).
- **A3 exact:** fresh unchanged W104 A3 gate (logical `69fb6de6…`, range
  invariance 0/262144/4096, deterministic rebuild, 38/38 frozen Tier-2,
  independent all-N direct-SA oracle, 35/35 refusals, no mutation) +
  streaming verifier certificate exact-equal to the W119 reference verifier,
  SA dump `b5cb0f35…` == W104 independent direct-SA oracle, Q dump exact,
  sequence `7424bb34…`, 835,803 adjacent pairs ordered, 13,060 SA samples,
  one LF cycle.
- **A10 exact (read-only W126 container):** logical `9b8e8748…`, sequence
  `cf8535ca…`, 2,455,979,818 symbols checked, 38,374,685 SA samples,
  38,374,684 sample-order pairs (total LCP 134,311,905, max 26,183), all
  2,455,979,818 adjacent pairs strictly ordered (total LCP 162,358,422,735,
  max 154,802), one LF cycle of 2,455,979,819 steps, wavelet zeros/ones
  identical — **exact field equality** with the accepted W122
  `verifier_a10_k0.json` and W126 gate `verifier_a10.json`. Wall 2049 s
  (34:09, loadavg 15.30→23.57) vs W119 accepted 457–629 s: the streaming
  verifier deliberately trades wall for bounded memory.
- **Read-only A10 oracle/query + guard:** direct-scan oracle over accepted
  Tier-1 stream exact vs frozen Tier-2 42/42 + depth 40/40; product
  next-token/count/branch + read-only Tier-1-sidecar query spans exact vs
  oracle (0 bad), v1 schema/accounting/no-TERM/SEP (direct `--op query`
  re-tokenization ~21.2–21.3 min not rerun; W122/W126 accepted evidence
  read-only). Guard raw `791623b4…` == W126/W127 baseline, by_class
  {i126,ii146,iii370,unregistered0}, 370 exact W101 baseline matches,
  unmatched/new token-module class-iii 0, effective_forbidden 0 under the
  existing narrow W104 exception; product source diff vs base empty;
  design confirmation `TOKEN_SPACE_INDEX_CONFIRMATION_VALID`; 33 frozen
  read-only assets unchanged; no ≥1 GiB `.xstk2` in lane dirs.
- **Limits:** 100 GB verifier run is NOT performed (projection only); A10
  wall is slower than the in-RAM verifier; verifier scratch ~366 GiB is
  separate temporary gate scratch; a larger operator-approved verifier credit
  would reduce the LF-walk miss share. **Actual 100 GB build remains NOT
  authorized**: requires W128 verifier acceptance + W127 preflight/oracle
  acceptance + a separate recorded operator go-ahead. No 100 GB
  Tier-2/G4/Pile/serving/scale claim.
