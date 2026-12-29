# W127 — fresh 100GB preflight / oracle-plan acceptance (NO 100GB build)

> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.


**Status:** fresh bounded **read-only** 100GB preflight and pre-registered
streaming oracle-plan acceptance evidence. **The 100GB token build is NOT
authorized and NOT launched.** No 100GB XSTK2 container exists; no 100GB
Tier-2/G4/G4/Pile/serving/scale claim is made. Acceptance is **not** claimed
here. Actual 100GB build still requires acceptance of this preflight/oracle plan
**and a separate operator go-ahead**.

- **Lane:** W127. **Base SXGC main:** `e9539ce74ec060de430c4dcfad4dd581488963cc`
  (W126 bounded-kernel S0–S5 acceptance `emender_review_w126.json` + W127 lane
  opening). Isolated worktree, one writer; **no push/merge**; **no product
  source edit**.
- **Receipt:**
  `gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127/`
  (`README.md`, `identity.json`, `checks.json`, `metrics.json`,
  `assets_verified.json`, `free_space_and_placement.json`,
  `asset_snapshot_before.json`, `asset_snapshot_after.json`,
  `projections.json`, `memory_wall_ledger.json`, `caps_and_failclosed.json`,
  `commands_and_abort_rules.json`, `predeclared_patterns.json`,
  `predeclared_100gb_patterns.ids`, `oracle_plan.json`,
  `oracle_calibration.json`, `oracle_calibration_a3.jsonl`,
  `oracle_calibration_a10.jsonl`, `oracle_calibration_*_meta.json`,
  `oracle_expected_frozen_tier2_*.json`, `one_global_and_invariance.json`,
  `design_confirmation.json`, `path_unification.json`,
  `guard_report_raw.json`, `tier2_oracle_only.json`, `no_mutation.json`,
  `no_100gb_output.json`, `evidence/a3_gate/`, `evidence/w126_a10_reference.json`,
  `logs/`, `MANIFEST.sha256`, `MANIFEST.verify.json`).
- **Harness:** `gates/token_space_xstk2_w127_preflight.py` (new read-only
  preflight harness; no product code edit).
- **Governing docs:** `docs/token-space-index-charter.md`,
  `docs/bounded-100gb-xstk2-design-w123.md` (§9/§10/§11),
  `TAPE_VISION.md`, `MACHINE_LAW.md`, `ONE_DAY_PLAN.md`,
  `docs/one-day-roadmap.md`.
- **Accepted caps (unchanged, no relaxation):** XSTK2 output
  <= 80,000,000,000 B; scratch/order+metadata <= 256,000,000,000 B; peak
  build/query RSS <= 256 GiB (274,877,906,944 B); build wall <= 86,400 s;
  per-stage resident credit <= 32 GiB.

---

## 1. Canonical 100GB assets and free-disk placement (read-only)

All checks in `assets_verified.json`; before/after snapshots in
`asset_snapshot_{before,after}.json`; no mutation in `no_mutation.json`
(`mutation_between_snapshots=[]`).

| Asset | Verification |
|---|---|
| Canonical raw | `/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt`: **100,000,000,000 B**, full rehash **`de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd`** (77.98 s); W97 `pile-head100.sha256` matches. |
| nvme2 copy / absence | The lane brief's `/mnt/nvme2n1/erikg/w97/raw100g/pile-head100.txt` is **absent** on this host. The existing `/mnt/nvme2n1/erikg/pile-head100.txt` (W57/W92 copy) is 100,000,000,000 B and its full rehash is **`de79fe96…`** (72.53 s) — **byte-identical to canonical**; `copy.time.txt` records it was `head -c` from `/mnt/nvme2n1/erikg/pile.txt`. |
| `pilemap100` docs map | `MANIFEST.json` 20,850 B `65cce20598b1…`, `seps.bin` 66,494,092 B `daab7cf7ab57…`, `meta.bin` 548,073,068 B `ae89d3d8d231…`; XSEP v1 / XPM1 v1 / manifest: **doc_count 16,119,767**, corpus_bytes 100,000,000,000, anchors `ceil(D/64)`, row_bytes 34, **`partial_tail=true`**. |
| Tokenizer bundle | `tokenizer.json` 7,137,558 B `18e309ad7f9c…`, `tokenizer_config.json` 332 B `61ee5d651284…`, canonical vocab sha `865b2fe99884…`, **vocab_size 100,278**, pinned **`tokenizers 0.22.2`** (read-only venv query). |
| Frozen A3/A10 read-only oracle assets | A3/A10 Tier-1 manifests, A3/A10 Tier-2 manifests, A10 oracle jsonl `df3aacd2…`, A3 Tier-1 17-bit stream `90aa05fe…`, A3 raw `a5def32e…`, A10 raw `178f411b…`, A3 container `253a4e9f…` all verified read-only; Tier-2 shard payloads stat-only; Tier-2 role `oracle_only` (no rebuild/reshard/mutation). Accepted W126 receipt hashes match `emender_review_w126.json`; W123 receipt manifest verify ok. |
| Free-disk placement | Exact statvfs in `free_space_and_placement.json` (captured 2026-12-22T18:56:41Z): **required free = ceil((scratch_peak 240,618,259,308 + output 62,305,888,788) × 1.10) = 333,216,562,906 B**. nvme2 avail **5,113,568,587,776 B** (f_bsize=4096, f_bavail 1,248,429,831, f_blocks 3,750,208,598, 66.71 % used); nvme1 avail **3,062,240,288,768 B** (f_bavail 747,617,258, f_blocks 3,750,208,598, 80.06 % used); both clear the threshold with >9× headroom. `/tmp` (root fs 93.01 % used, avail 1,065,686,892,544 B, f_bavail 260,177,464) is **not permitted** for 100GB scratch. Placement plan: primary scratch/output `/mnt/nvme2n1/erikg/w127-100gb/{scratch,out}`; alternate `/mnt/nvme1n1/erikg/w127-100gb`; never `/tmp`. |

Host context at preflight: 256 CPUs; MemTotal 1,007.65 GiB, MemAvailable
809.76 GiB, Cached 787.63 GiB, SwapTotal 8 GiB (SwapFree ~0); loadavg
start 18.34 26.31 16.94 → end 30.90 36.20 24.06, peak load1 observed 63.42
(shared host; loadavg/concurrency recorded in `metrics.json` and
`identity.json`).

---

## 2. Projected counts and finalized charged caps/fail-closed formulas

### 2.1 Counts (`projections.json`)

| Quantity | Value | Basis |
|---|---:|---|
| `doc_count` | **16,119,767** | exact from `pilemap100` |
| `token_count` (projection) | **24,543,732,330** | A10 measured density 2,454,373,233 / 10,000,000,000 = 0.2454373233 tokens/byte × 100e9 (100MB density low bound 24,253,686,000); **projection only — no 100GB tokenization run** |
| `symbol_count` `N` | **24,559,852,098** | `tokens + D + 1` (one global TERM) |
| `m` / `k` (product S0 gate) | **794,073,386 / 758,791,513** | `bounded.rs projected_mk(N)` (PROJ_M_PER_N_PPB / PROJ_K_PER_N_PPB); A10-ratio alternative 794,063,213 / 758,789,866 |
| separator / global TERM | 16,119,767 / 1 | uniform boundary policy |
| XSTK2 output (product formula) | **62,305,888,788 B** (62.31 GB) | `ceil(N × 25,369 / 10,000)`; A10 measured-ratio cross-check 62,305,593,719 B; cap 80 GB → ratio 0.7788×, headroom 17.69 GB |

### 2.2 Finalized source-exact stage ledger (`memory_wall_ledger.json`)

Mirrors `xsa/src/bounded.rs charge_stage_ledger` / `charge_s2_parse_scratch`
source constants (all parsed constants match the accepted caps; no product
code change). Column width `colw(N)=5`, `colw(m)=colw(k-1)=4`; packed tape 3 B;
`Q.ids`/PFP column width 4 B.

| Stage | Formula | Bytes | GB | vs 256 GB cap |
|---|---|---:|---:|---:|
| S1 | `s_tape(32+3N) + q_col(64+4N) + docs(32+16D)` | 172,176,881,086 | 172.18 | 0.673× |
| S2 | `q_col + parse_scratch + higher_levels(1.5×l1) + lift_postings(16m)`; `parse_scratch = occ_ends 8(m+1) + naming 40m + parse_transient (64+8m) + typemeta 64+k(colw(m)+colw(N)) + tail_ceiling 24e9` | 206,014,382,346 | 206.01 | 0.805× |
| **S3** | `q_col + l1_columns(parse_col 64+m*4 + typemeta + inverse 64+4m) + wcap(32+N) + runs_or_bwt(64+4N) + samples(8*ceil(N/64)) + perm_bitmap(32+ceil(N/8)) + docs` | **240,618,259,308** | **240.62** | **0.9399×** |
| S4 | `max(lf_phase = (32+5N) + wavelet_member(168+17*(ceil(N/8)+8*ceil(N/512))) + samples + docs, wavelet_phase = 2×(32+3N) + wavelet_member + samples + docs)` | 209,400,407,197 | 209.40 | 0.818× |
| S5 | `wavelet_member + c_member(24+8×100280) + docs×2 + samples + partial_output(62,305,888,788) + 8192` | 124,605,910,093 | 124.61 | 0.487× |

- **Peak stage S3 = 240,618,259,308 B (240.62 GB), ratio 0.939915× the 256 GB
  cap, headroom 15,381,740,692 B (15.38 GB).** S3 is the binding stage.
- **W126 receipt ledger correction (recorded honestly; no W126 edit):** the
  W126 `memory_ledger_w126.json` reported S3 237,931,929,278 B using
  `perm_bitmap` 383,747,722 B (≈ N/64 bytes) and A10-ratio m/k. The current
  source charges `perm_bitmap = 32 + ceil(N/8) = 3,069,981,545 B` and the
  product S0 gate at 100GB uses `projected_mk(N) = (794,073,386, 758,791,513)`;
  the source-exact finalized S3 is **240,618,259,308 B** (difference
  2,686,330,030 B). Both are below the accepted 256 GB cap. No cap relaxation;
  W126 receipt untouched; this is the authoritative W127 finalized charge.
- **Per-stage credits** (`bounded.rs`): S1 16 GiB, S2 32 GiB, S3 32 GiB,
  S4 16 GiB, S5 8 GiB, query 64 GiB; max stage credit 32 GiB ≤ 32 GiB;
  projected tree RSS = 32 GiB + 2 GiB parent overhead = 36,507,222,016 B
  (34 GiB, 0.1328× the 256 GiB cap).
- **Free-disk threshold:** `required_free_bytes = ceil((scratch_peak + output) *
  1.10) = 333,216,562,906 B`; `TOKEN_INDEX_FREE_SPACE_REFUSED` below it.
- **S0 gate order / named refusals** (`caps_and_failclosed.json`):
  `TOKEN_INDEX_OUTPUT_CAP_REFUSED` → `TOKEN_INDEX_SCRATCH_BUDGET_REFUSED` →
  `TOKEN_INDEX_RSS_CREDIT_REFUSED` → `TOKEN_INDEX_WALL_BUDGET_REFUSED` →
  `TOKEN_INDEX_FREE_SPACE_REFUSED`; stage refusals
  `TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED`,
  `TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED`,
  `TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED` (tail > 24e9),
  `TOKEN_SPACE_EXPANSION_CREDIT_REFUSED`,
  `TOKEN_SPACE_EXPANSION_ORDER_INVALID`, `TOKEN_INDEX_WAVELET_INVALID`,
  `TOKEN_INDEX_C_TABLE_MISMATCH`, `TOKEN_INDEX_SCRATCH_REFUSED`,
  `TOKEN_INDEX_OUTPUT_CAP_REFUSED`, `TOKEN_INDEX_OUTPUT_EXISTS/PATH_REFUSED`,
  `TOKEN_INDEX_INPUT_MUTATED`.
- **Fail-closed evidence:** `bounded::tests` 10/10 pass (includes
  `hundred_gb_projection_fits_accepted_caps_with_actual_4b_ids_and_3b_bwt`,
  `a10_projection_passes_charged_gate`, output/scratch/free/wall/RSS refusal
  tests); full cargo release suite 163 passed / 5 failed = exact same
  pre-existing baseline failures / 0 new; fresh A3 gate 35/35 refusals;
  W126 A10 reference 42/42 refusals.

---

## 3. Wall model and LF-walk IO / page-cache risk

### 3.1 Wall (`memory_wall_ledger.json:wall_model`)

- **S0 wall model constants** (`bounded.rs`, ns/symbol×1000): tokenize 1,536
  (÷ workers), PFP 554, S3 expansion 158, expansion passes 242, verify 289,
  LF walk 150, wavelet 69, pack 10.
  - 8 workers: **40,868 s** (11.4 h; 0.473× the 86,400 s cap; headroom 45,532 s).
  - 16 workers: 38,510 s.
- **Measured A10 linear basis** (W126 single direct mode-2: wall 6,382.369 s
  at 16 threads; tokenize 3,575.5 s sequential, expansion_total 2,695.2 s
  [S3 expansion 1,117.1 s], pack 13.6 s, open validation 32.3 s):
  100GB linear = **63,823.8 s** (0.7387× cap; headroom 22,576.2 s). The
  measured linear basis is the conservative one; both are under the 86,400 s
  cap. Shared-host load/occupancy must be recorded and the wall re-measured on
  the actual 100GB gate host.

### 3.2 LF-walk IO / page-cache behavior (explicit model)

- **LF extent** = 32 + 5N = **122,799,260,522 B** (122.80 GB; 29,980,289
  4KiB pages; A10 measured 12,279,899,127 B). It is an external
  page-cache-backed scratch file converted in place from the decoded BWT and
  explicitly warm-read once, then walked via mmap. It is charged in the **S4
  scratch ledger** (`lf_phase` 184,840,555,067 B; S4 = max(lf_phase,
  wavelet_phase) = 209,400,407,197 B), **not** in the 16 GiB S4 RSS credit;
  no `mlock`.
- **Warm page-cache model**: 150 ns/symbol → **3,684 s**.
- **Page-cache eviction risk (MACHINE_LAW ~0.6 ms per random 4 KiB page):**
  cold first-touch of all pages **17,988 s**; if 1 % of the 24.56 B steps miss
  = **147,359 s** (already > the 86,400 s cap); worst case every step misses
  = **14,735,911 s** (infeasible).
- **Maximum step page-miss fraction for the wall cap**:
  **0.334 %** under the S0 model wall (40,868 s) and **0.178 %** under the
  measured linear A10 wall (63,823.8 s). The LF extent must stay essentially
  page-cache resident.
- **Host context:** 1,007.65 GiB MemTotal, 809–810 GiB MemAvailable,
  787–810 GiB Cached; LF 122.8 GB = 114.4 GiB ≈ **11.3 % of MemTotal**. It
  fits when uncontended, but the shared host (256 cores, other jobs) can evict
  it; sequential scratch extents use 64 MiB blocks, and the LF walk is the
  only random-access pass at 100 GB. The gate must record `MemAvailable`,
  `Dirty/Writeback`, page faults, `df` and loadavg, avoid concurrent
  memory-heavy host jobs, and abort by explicit PID on wall breach.
- **Independent order verifier risk:** the existing W119/W122/W126 independent
  XSTK2 order/sequence verifier is linear-RSS (A10 measured 44,753,148 KB =
  45.83 GB); 100GB linear projection **458,273,241,413 B (~458.3 GB) > 256 GiB
  cap**. A streaming/bounded verifier adaptation or an explicit
  operator-approved verifier memory allowance is required before the future
  100GB gate can run that certificate. Recorded explicitly, not skipped.

---

## 4. Pre-registered 122-pattern streaming exact oracle plan and calibration

- **Oracle:** `gates/token_space_stream_oracle_w123.py` (sha256
  `aca68bf08e82db8457a5485244736ad0b1234bccabeb4a82b0480e8387eab0a7`),
  independent gate code; reads only raw + docs map (`seps.bin`/`meta.bin`/
  manifest) + bound tokenizer/config via pinned `tokenizers 0.22.2`; reads no
  Tier-1/Tier-2/index/shard data; writes no persistent token stream/index; no
  spool. Exact semantics over `S = tokens(doc_0) SEP … SEP TERM`: occurrences
  never cross SEP; next symbol is content or SEP at doc end; TERM never in
  histogram/pattern; `support == content_support + sep_count == sum(histogram)`;
  `status ∈ {OFF_CORPUS, FORCED, FORK}`; exact UTF-8, token-id 0..=100277,
  framing `0x1e` and per-token byte-tiling checks; exact u32
  `token_counts_sha256` and 17-bit LSB-first `token_id_stream_sha256`.
  Bounded memory `workers*(tokenizer + max_doc_bytes + ids + spellings) +
  4*doc_count + patterns*(1+sigma_next)`, independent of N.
- **Pre-registered pattern set (`predeclared_patterns.json`,
  `predeclared_100gb_patterns.ids`):** **122 unique patterns** = frozen A10
  Tier-2 42 + A10 depth sample 40 + W119 shallow-wide/SEP 7 + A3 frozen
  expected 20 + A3 depth/SEP 18, deduped in fixed order (depth 1..16).
  Canonical pattern-list sha256 **`ad58040ead0fd89ad9bc310e6cfd019aa1f9254217e493aa39e3ce384b127a5c`**
  and ids file sha256 **`d3139b305cc16700484cdbefb9405ff756512e2150bd3b505a2045d59a276acd`**
  are **identical to the W123 pre-registration** (`matches_w123_preregistration=true`;
  ids file byte-identical). A future 100GB oracle run MUST use exactly this
  pattern order and ids-file hash; any change needs a new pre-registration
  receipt before the run.
- **Read-only calibration (exact, vs frozen Tier-2; oracle NOT run on 100GB):**
  - **A3 full** (2,209 docs, 3,956,451 B): **122/122** patterns exact
    (status/support/content_support/sep_count/histogram); tokens 833,594;
    17-bit stream `90aa05fe5910…` == accepted A3 Tier-1; wall 1.146 s at
    8 workers; parent RSS 626,688 KB, child RSS 124,708 KB.
  - **A10 full** (1,606,585 docs, 10,000,000,000 B): **122/122** patterns
    exact vs frozen A10 Tier-2; `token_id_stream_sha256 81c17b4a8c14…` and
    `token_counts_sha256 5c8c4f4bdeca…` == accepted A10 Tier-1; tokens
    2,454,373,233; wall **133.933 s** at 96 workers (loadavg 10.60→63.42;
    parent RSS 1,162,644 KB, child RSS 1,829,340 KB). The oracle was **not**
    run on the 100GB raw; linear 100GB oracle projection ~1,800 s at 96
    workers plus raw hashing, bounded memory independent of N.
- **Future 100GB oracle plan** (`oracle_plan.json`): exact command
  `pinned-python gates/token_space_stream_oracle_w123.py --corpus RAW100
  --docs-map MAP100 --tokenizer TOKENIZER --tokenizer-config CONFIG
  --patterns receipt/predeclared_100gb_patterns.ids --out oracle_100gb.jsonl
  --meta-out oracle_100gb_meta.json --workers 96 --chunks 384 --hash-raw`;
  expected outputs: 122-record JSONL in predeclared order with
  pattern_id/pattern/status/raw_support/content_support/sep_count/histogram;
  meta with token/digests/doc counts; cross-checks against product
  next-token/count/branch (normalized v1 schema/accounting, no TERM/SEP) and
  direct-mode query spans, plus exact `token_id_stream_sha256` /
  `token_counts_sha256` / token/doc counts. No 100GB Tier-2/G4 exists or is
  authorized, so the 122 expected answers are produced by this independent
  oracle at gate time (only the pattern set/hash is pre-registered); limits:
  the oracle is a query-answer oracle, not the full order certificate; a full
  all-N direct suffix array is infeasible; the W119 order verifier is
  linear-RSS (see §3.2).

---

## 5. One global TERM/SEP/no-shards/range invariance/oracle/refusals/no-mutation/guard effective0

- **Fresh bounded A3 product gate** (`evidence/a3_gate/`, wall 43.986 s;
  loadavg 59.07→33.16; xsa binary sha256 `f4e7b03cb0c1…`, 84,761,704 B built
  fresh from base `e9539ce7`):
  - `logical_index_sha256` **`69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca`**;
  - range invariance across `whole_corpus_0 / 262144 / 4096`: logical digest,
    logical members and normalized next-token/count/branch/query JSONL all
    identical; exec_range_dir present only for k>0; byte spans/derived members
    equal to the independent C++ oracle writer;
  - independent full-order direct suffix-array oracle on all N=835,804
    positions (permutation all positions, verification-only); deterministic
    rebuild byte-identical; oracle-writer logical members equal;
  - frozen Tier-2 38/38 exact on all three policies; independent direct-scan
    oracle exact for all four ops; accepted A3 Tier-1 direct-vs-sidecar spans
    equal; schema/accounting no-TERM/SEP checked (456 records);
  - refusals **35/35** pass; no mutation (30 frozen paths unchanged).
- **Accepted W122/W126 A10 reference verified read-only**
  (`evidence/w126_a10_reference.json`): logical `9b8e8748…` == W122 pin;
  N 2,455,979,819 / tokens 2,454,373,233 / docs 1,606,585; one global TERM;
  SEP == doc_count; no semantic shards/no `shard_dir`/no per-shard TERM/no 2^30
  boundary; global 64-bit tables; range invariance across
  0/1048576/16777216 (+mode3) on logical digest, logical members, normalized
  query JSONL and byte spans; refusals 42/42; independent order certificate ok
  (wall 629.59 s, with the stated limit); no mutation; no A10 build rerun.
- **Guard effective0** (`path_unification.json`, `guard_report_raw.json`):
  whole-product raw report sha256
  **`791623b4d3316224c4fcc6e9b57653479148af02cea189268d34a3d4aac87e9f`**
  byte-identical to the W126 accepted baseline (`791623b4…`; differs from the
  older W120–W122 baseline `61a640ab…` because W125/W126 changed source line
  positions, documented in W126); by_class `{i:126, ii:146, iii:370,
  unregistered:0}`; raw forbidden 370; all 370 class-iii hits exact W101
  baseline matches; unmatched **0**; new token/XSTK2 module class-iii **0**;
  **effective_forbidden 0** under the existing narrow W104 operator-approved
  baseline exception; no new waiver; product source unchanged
  (`git diff e9539ce7 -- xsa` empty); new W127 code static scan clean
  (oracle unchanged/clean; harness hits are explicit `false` declarations /
  prohibition prose only); `design_confirmation.json` validated
  `TOKEN_SPACE_INDEX_CONFIRMATION_VALID`; requires review metadata
  `index_object_model`, `range_invariance`, `global_order_oracle`,
  `path_unification`, `tier2_role=oracle_only`, guard evidence present.
- **Cargo release tests:** 163 passed / 5 failed = exact same 5 pre-existing
  baseline failures / 0 new / 2 ignored; `bounded::tests` 10/10 pass.
- **No mutation / no 100GB output:** before/after snapshots identical; no
  `.xstk2` ≥ 1 GB anywhere under touched roots (only small A3 fixtures
  ~3 MB each under the nvme2 work dir); Tier-2 `oracle_only` unchanged.

---

## 6. Future 100GB gate — exact commands, caps, thresholds, abort and monitoring rules

Full detail in `commands_and_abort_rules.json`. Summary:

**Preconditions:** acceptance of this W127 preflight/oracle-plan receipt + a
separate recorded operator go-ahead; fresh clean release build with binary
sha256/bundle identity recorded; canonical asset hashes re-verified
(raw `de79fe96…`, map `65cce205…`/`daab7cf7…`/`ae89d3d8…` doc_count
16,119,767 partial_tail, tokenizer `18e309ad…`/`61ee5d65…`/`865b2fe9…`
100,278 pinned 0.22.2); free-space check; oracle pre-registration verified;
product source unchanged/guard effective0.

**Exact build command (direct mode-2, builtin tokenizer, one global order):**

```sh
/usr/bin/time -v xsa/target/release/xsa token-build \
  --input-mode builtin-tokenizer \
  --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json \
  --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json \
  --corpus /mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -o /mnt/nvme2n1/erikg/w127-100gb/out/pile-head100.xstk2 \
  -T /mnt/nvme2n1/erikg/w127-100gb/scratch \
  -j 16 --exec-range-ranks 0
```

No flags/env beyond the documented ones; no shards; no A100 Tier-1 sidecar;
scratch and output on nvme2 (never `/tmp`); threads and loadavg recorded.

**Monitored invocation:** `gates/w119_build_run.py run_build(cmd,
out_path=…, scratch_dir=…, logs_dir=…, tag='100gb_build', caps=W127_100GB_CAPS,
poll_s=2.0)` — MUST pass the accepted 100GB caps dict
`{xstk2_storage_max_bytes: 80,000,000,000; scratch_order_metadata_max_bytes:
256,000,000,000; peak_build_rss_max_bytes: 274,877,906,944;
build_wall_max_s: 86,400}`; do NOT reuse the A10 defaults. The corrected
scratch monitor charges the union of directory-walk live files, open fds
(including deleted) and file-backed `/proc/<pid>/maps` extents (including
deleted), keyed by `(st_dev, st_ino)`; reported C++ ledger peaks recorded.

**Free-disk thresholds:** `required_free_bytes = ceil((scratch_peak
240,618,259,308 + output 62,305,888,788) × 1.10) = 333,216,562,906 B`;
preflight nvme2 avail 5,113,568,587,776 B, nvme1 avail 3,062,240,288,768 B;
scratch/output on nvme1 or nvme2 only; `/tmp` forbidden (93.01 % used);
`TOKEN_INDEX_FREE_SPACE_REFUSED` if below; record `df`/statvfs start/end.

**Fail-closed/abort rules:**

- Pre-run: any canonical asset/oracle/statvfs mismatch → abort, do not start.
- Product S0 gate (pre-tokenize, post-tokenize, post-PFP): charged caps before
  any O(N) allocation; named refusals with numbers (see §2.2); non-zero exit,
  no container, empty JSONL stdout.
- Stage refusals abort the build with non-zero exit and no published output.
- Monitor abort (kill launched process group by explicit PID): corrected
  scratch union > 256,000,000,000 B; tree RSS > 274,877,906,944 B; output or
  `.partial` > 80,000,000,000 B; elapsed > 86,400 s; outer timeout
  wall_cap + 60 s; or LF-walk page-fault/load projection implying wall breach
  (miss fraction > ~0.33 % model / ~0.18 % measured linear).
- Operator abort only by explicit PID/process-group signal to the launched
  build PID (`kill -TERM/-KILL <pid>` or `os.killpg(pgid, SIGKILL)` of the
  launched session). **No `pkill`, `pgrep`, `killall` or pattern kills.**
- No signals from the product (NO SIGNALS law); only the external monitor may
  SIGKILL the launched process group on cap breach.
- Any breach/refusal: record reason, elapsed, loadavg, scratch union, tree
  RSS/PSS, output bytes, exit code; no silent rerun/relaxation; no acceptance
  claim.

**Loadavg/concurrency recording:** `/proc/loadavg` at start/end + every 2 s
monitor sample + peak load1; nproc 256; build `-j 16`; oracle workers 96 /
chunks 384 for a 100GB oracle; cargo/test jobs; `df -B1` and
`MemAvailable/Dirty/Writeback` at gate start/end; page faults if available.
Wall must be reported with shared-host load/occupancy context.

**Post-run validation checklist** (also in `commands_and_abort_rules.json`):

1. build rc 0; output exists, no `.partial`; output ≤ 80 GB; output sha256.
2. corrected true scratch union peak ≤ 256 GB; tree RSS ≤ 256 GiB;
   per-stage credits ≤ 32 GiB; wall ≤ 86,400 s; no breach; stage wall with
   loadavg/occupancy recorded.
3. one global TERM == 1; SEP == doc_count == 16,119,767 (including empty
   docs); global docs/token_starts; global 64-bit bases/carry; no semantic
   shards/`shard_dir`/per-shard TERM/`virtual_base`/shard aggregation/2^30
   boundary; historical XSTK1 refused by name.
4. logical identity: record `logical_index_sha256`, members 2/3/32/33/34,
   `token_id_stream_sha256`, `token_counts_sha256`, token/doc counts.
5. oracle: run the pre-registered 122-pattern streaming oracle with exact ids
   file sha `d3139b30…`; compare 122/122 exact to product next-token/count/
   branch answers and direct query spans; record oracle wall/RSS/loadavg and
   output hashes; no 100GB Tier-2/G4.
6. independent order/sequence certificate; note the existing W119/W126
   verifier is linear-RSS (~458 GB projected > 256 GiB cap) — needs a
   bounded/streaming verifier or explicit operator-approved allowance.
7. refusals: A3 fixture battery + header/corruption refusals on copies; all
   expected codes, non-zero rc, empty stdout; record count.
8. no mutation: before/after hashes of raw/map/tokenizer/Tier-1/Tier-2/
   historical receipts unchanged; Tier2 oracle_only; no 100GB Tier2/G4.
9. guard: whole-product raw baseline + effective0 under narrow W104 exception;
   0 unmatched/new token-module class-iii; product source unchanged; no hidden
   env gate/flag/codec chooser/fallback.
10. query/open: streaming open validation RSS ≤ 256 GiB and wall; no serving
    claim; direct `--op query` re-tokenization cost recorded honestly.
11. loadavg/concurrency recorded; scratch cleanup; no `/tmp` scratch; no
    push/merge; explicit non-authorization statement retained if anything is
    not authorized.

---

## 7. Validate / reproduce

```sh
python3 gates/token_space_xstk2_w127_preflight.py \
  --work-dir /mnt/nvme2n1/erikg/w127-preflight --workers-a10 96 --workers-a3 8
```

Read-only; runs raw100 canonical + nvme2 copy rehashes, map/tokenizer/frozen
asset verification, A3/A10 streaming-oracle calibration, cargo release build
(incremental) + tests, fresh bounded A3 product gate (`gates/token_space_xstk2_w104.py`),
whole-product guard + design-confirmation validation, and writes the receipt +
`MANIFEST.sha256`/`MANIFEST.verify.json` (135 files, all hashes verified). Wall
≈ 6 min on this 256-core shared host; no 100GB build, no 100GB container, no
Tier-1/Tier-2/raw/map/tokenizer/canonical/historical-receipt mutation.

---

## 8. Honest limits, residual risks, and explicit non-authorization

- **All 100GB numbers are projections** from the canonical map + W122/W126 A10
  calibration; no 100GB tokenization/build/oracle run exists.
- **S3 ledger headroom is 15.38 GB** (0.9399× the 256 GB cap) after the W126
  ledger correction; S3 is the binding stage.
- **LF random walk over the 122.8 GB page-cache-backed LF extent** is the main
  IO risk: >~0.33 % step page-miss fraction (model wall) or >~0.18 % (measured
  linear wall) breaches the 86,400 s cap; page cache must retain the extent;
  no mlock; monitor confirmed.
- **Independent order verifier linear RSS** (~458 GB projected at 100 GB >
  256 GiB cap) requires a bounded/streaming verifier adaptation or an explicit
  operator-approved verifier memory allowance before the future gate.
- A10 measured scratch headroom remains 3.69 GB under the A10 32 GB cap;
  shared-host wall/occupancy confounds must be re-measured at 100 GB.
- No 100GB Tier-2/G4/Pile/serving/scale claim; Tier-2 is oracle_only/read-only.

**Explicit non-authorization:** the 100GB token build is **NOT authorized and
NOT launched** in W127; no 100GB XSTK2 container exists; the streaming oracle
was **not** run on the 100GB raw. Actual 100GB build still requires acceptance
of this preflight/oracle plan **plus a separate operator go-ahead**. No 100GB
acceptance/readiness-to-run, G4, Pile, serving or scale claim is made.
