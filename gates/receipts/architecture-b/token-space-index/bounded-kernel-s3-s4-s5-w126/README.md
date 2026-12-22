# W126 — S3/S4/S5 streaming kernels (fixed credits <= 32 GiB per stage) + full regressions (no 100 GB build)

- **Lane:** W126. **Base SXGC main:** `7b834fba` (W125 partial acceptance
  `emender_review_w125.json` + W126 S3/S4/S5 lane opening). Isolated worktree,
  one writer; **no push/merge**. **No actual 100 GB build/container; no 100 GB
  Tier-2/G4; no G4/Pile/serving/scale claim.** Acceptance is **not** claimed
  here; Emender/operator review required. No cap was relaxed.
- **Receipt:** this directory (`README.md`, `identity.json`, `checks.json`,
  `metrics.json`, `corrected_scratch_accounting.json`, `caps_and_failclosed.json`,
  `memory_ledger_w126.json`, `design_confirmation.json`, `guard_report_raw.json`,
  `guard_effective.json`, `no_mutation.json`, `no_100gb_output.json`,
  `subgates/a3/`, `regression/a10_gate/`, `logs/`, `MANIFEST.sha256`).
- **Design:** `docs/bounded-100gb-xstk2-design-w123.md` §9 (W124) + §10 (W125)
  + §11 (W126).
- **Gates reused unchanged:** `gates/token_space_xstk2_w104.py` (A3),
  `gates/token_space_xstk2_w125_gate.py` (A10 single-build battery),
  `gates/w119_build_run.py` (corrected scratch monitor), `gates/path_unification_guard.py`.
  The W125-named A10 gate script is reused read-only (no gate/source edit); its
  `container_matches_w122_k0_sha` boolean is informational only (the manifest's
  embedded build-tool artifact digest changes when the bundled C++ tools are
  rebuilt in a fresh worktree, exactly as in W125); the pinned
  `logical_index_sha256` is exact.

## 1. What was implemented (product, W126)

### 1.1 S3 streaming stable MSD distribution expansion + sequential BWT/SA emit
(`xsa/src/symbol_expansion.rs` `expand_streaming` / `expand_streaming_impl`)

- **External-memory stable MSD over the owned PFP windows.** Runs of ascending
  positions are stored as delta-varint scratch extents. Runs larger than the
  4,194,304-position in-memory leaf cap are split into ordered child runs by
  9+8 bit symbol digits (17-bit token alphabet) and, for equal-window EOF groups,
  by 4 successor-rank bytes; the parent run file is deleted immediately after
  distribution. Runs `<= leaf_max` are refined in memory with the same schedule
  as the reference kernel: stable counting partition on the next symbol digit,
  EOF groups ordered by `(successor phrase rank, position)`, exact comparator
  for `<= 32` or `depth >= 64` leaves, global 64-bit bucket/rank bases.
  Position-sorted groups are preserved, the emitted permutation is unchanged,
  and no direct suffix oracle is called by the builder.
- **No whole-N in-RAM `Q`/`occ_of_pos`/`order`/`SA_R`.** `Q.ids` is a
  page-cache-backed read-only mmap; PFP `parse.u64`/`typemeta`/`inverse` are
  read-only mmaps; the 1 B/position capped window length (`wcap`, cap 65) is a
  sequential scratch extent; the occurrence prefix `occ_start` (`m+1` u64) plus
  a `N/4096` block index live in RAM. Bounded per-worker leaf workspaces.
  Resident charge is computed from `N, m, k, workers` and checked against the
  fixed 32 GiB `S3_RSS_CREDIT` before any allocation
  (`TOKEN_SPACE_EXPANSION_CREDIT_REFUSED`); the S3 scratch ledger is checked
  against the accepted 256 GB cap (`TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED`).
- **Sequential BWT / SA-sample emit in final rank order.** The frontier keeps
  runs in rank order; finalized leaves emit `BWT[r] = Q[p-1]` (wrap
  `Q[N-1]=TERM`) and `SA[r/64] = (p+1) mod N` sequentially to the packed BWT
  scratch and the XGSA2 SA-samples member file. A streamed `N/8`-byte
  permutation bitmap detects duplicates; strict order is verified per leaf and
  across leaf boundaries with the exact comparator
  (`TOKEN_SPACE_EXPANSION_ORDER_INVALID`). The reverse-Q target digest is
  stored for the streaming LF self-check; `Q.ids` and the PFP L1 column
  directory are retired at the end of S3 (phase inputs deleted as outputs
  complete).

### 1.2 S4 streaming 17-level wavelet + streaming single-cycle LF-walk self-check
(`build_wavelet_streaming`, `validation_wavelet_member_file`,
`inverse_wavelet_decode_to_bwt`, `lf_walk_self_check`)

- Each of the 17 levels reads the packed BWT scratch sequentially in bounded
  blocks, writes the packed bitvector and 512-bit rank blocks into the final
  member layout (fixed level offsets), and writes the permuted next-level BWT
  to ping-pong scratch extents; bounded write buffers only. The member header
  is backfilled; streamed validation checks rank blocks, zeros and padding
  bits; the level-0 BWT histogram is cross-checked exactly against the C table
  (`TOKEN_INDEX_C_TABLE_MISMATCH`).
- The LF self-check is a streamed single-cycle walk with **no whole-N
  `lf`/`rev`/`bwt_sha` arrays in RAM**: the wavelet member is decoded back to
  the BWT sequentially (ping-pong), the decoded BWT scratch is converted in
  place into a packed **5 B/row LF extent** (the symbol is recovered from the
  C table at walk time), then the one LF cycle is walked from the TERM row
  comparing the reconstructed reverse-sequence digest with the stored Q digest
  and checking cycle closure after `N` rows. The LF walk is priced in the
  S0/S4 wall model (`WALL_LF_WALK_US_PER_SYM_X1000 = 150`); the total projected
  100 GB wall is 40,867 s at 8 workers (<= 86,400 s cap) and the wall cap stays
  fail-closed.

### 1.3 S5 streaming container pack/publish (`xsa/src/xstk2.rs`
`write_xstk2_file`; `token_build.rs` writes the `.partial` path directly)

- Deterministic layout written directly to `OUT.partial`: 560 B header, 8-byte
  aligned members in ascending member-id order, 72 B directory, 72 B footer.
  Each member's SHA-256 and the canonical logical digest are computed
  incrementally; `docs`/`token_starts` stream from the document rows; the
  wavelet member and SA samples stream from their scratch files; the manifest
  is built from member metadata receipts. **No whole-container `Vec<u8>` and no
  whole wavelet member copy.** All identity/refusal checks and the fail-closed
  streaming open validation/atomic `hard_link` publish are preserved.
- `build_xstk2_bytes` is retained only as a thin test helper that streams to a
  temp file and reads it back.

### 1.4 Ledger / wall / credits (`xsa/src/bounded.rs`)

- `charge_stage_ledger` updated to the true streaming extents (no cap
  relaxation):
  - S3 = Q column (4N) + L1 columns + `wcap` (1N) + 4N run/BWT peak + samples +
    `N/8` permutation bitmap + docs = **237.93 GB** at 100 GB projected
    (peak stage; ratio 0.929 of the 256 GB cap);
  - S4 = max(2×3N ping-pong BWT + wavelet member + samples + docs,
    5N LF extent + wavelet member + samples + docs) = **209.40 GB**;
  - S5 = wavelet member + docs/token_starts/C/samples + partial output =
    **124.61 GB**.
- Fixed stage credits unchanged and <= 32 GiB (`S3_RSS_CREDIT` 32 GiB; new S3
  resident charge check; refusal names preserved and `TOKEN_SPACE_EXPANSION_CREDIT_REFUSED`
  / `TOKEN_SPACE_EXPANSION_ORDER_INVALID` added).
- Wall model now prices the streaming expansion passes and the streaming LF
  walk: 1,664 ns/symbol at 8 workers = 40,867 s at the projected 100 GB tape
  (<= 86,400 s cap); the S0 gate still refuses above the cap.

## 2. A10 10 GB proof under corrected scratch accounting

Single direct mode-2 `k=0` build on nvme2 scratch (`-j 16`, no flags/env):

| Quantity | Value |
|---|---:|
| rc | 0 |
| wall | **6382.369 s** (loadavg 17.51→7.88; 256-core shared host, 16 threads) |
| output | **6,230,545,696 B** (`cf0e8553…`), ≤ 8 GB |
| logical digest | **`9b8e8748…`** == W122 pin |
| **corrected true scratch peak** | **28,307,848,586 B** ≤ 32,000,000,000 B |
| — dir-walk peak | 25,758,564,434 B |
| — unlinked/mapped peak | 14,735,878,978 B |
| — reported C++ scratch ledger peak | 4,446,744,336 B |
| tree RSS peak | **19,156,561,920 B** (19.16 GB; W125 70.19 GB) |
| stage timings | tokenize 3,575.5 s; S3+S4 `expansion_total` 2,695.2 s (S3 `expansion_ms` 1,117.1 s); pack 13.6 s; open validation 32.3 s |
| A10 gate | `regression/a10_gate/` **PASS**, wall 2233.1 s |

The corrected peak is at the S4 wavelet ping-pong transition: the live
directory-walk extents (2×7.37 GB BWT ping-pong + 5.87 GB wavelet member +
0.31 GB samples = 20.94 GB) plus a still-open deleted BWT extent (7.37 GB,
transient) → union 28.31 GB. It is 3.69 GB under the A10 32 GB cap; this is
recorded as a residual risk (the streaming S4 BWT ping-pong is the A10 scratch
driver). All A10 probes exact: frozen read-only Tier-2 42/42, depth 40/40, 88
predeclared probes (86 exact + 2 over-budget), product next-token/count/branch/
query parity 0 bad, v1 schema/accounting/no-TERM/SEP, direct-vs-Tier-1-sidecar
spans equal with direct sidecar counters 0, 42/42 refusals pass, independent
global-order/sequence verifier (full wavelet decode + LF single n-cycle + all-N
sequence vs accepted Tier-1 stream + all SA samples + adjacent rank pairs; wall
629.59 s), no mutation, guard effective 0.

## 3. Required regression gates (all exact)

| Gate | Result |
|---|---|
| A3 exact (`subgates/a3/`, wall 45.30 s) | `logical_index_sha256` `69fb6de6…` == pin; independent all-N oracle; oracle-writer logical members equal; range invariance 0/262144/4096 (digest, normalized JSONL, byte spans); deterministic rebuild byte-identical; frozen Tier-2 38/38; direct-scan oracle all ops; refusals all pass; no mutation |
| A10 10 GB single direct mode-2 (`regression/a10_gate/`, wall 2233.1 s) | raw build rc 0; corrected true scratch 28.31 GB ≤ 32 GB; logical `9b8e8748…` == W122 pin; full probe/verifier/refusal/no-mutation battery (above) |
| 100 MB byte SXI2 pin | `ee8d83b1…`, 91,598,584 B exact |
| 1 GB byte SXI2 pin | `5aa10bac…`, 846,903,896 B exact |
| 100 MB direct token probe | logical `39bf09c4…`; wall 61.92 s; corrected true scratch 279,752,509 B (dir walk 238,759,846 B + unlinked/mapped 145,621,522 B) |
| Guard | raw by_class `{i126, ii146, iii370, unregistered0}` identical to W120/W121/W122/W124/W125; all 370 class-iii hits exact W101 baseline matches; effective forbidden 0 under existing narrow W104 exception; no new waiver/env gate/flag |
| Cargo release tests | 163 passed / 5 failed = exact same pre-existing baseline failures / 2 ignored / 0 new; includes streaming expansion (leaf_max 4M/8/4/2), streaming wavelet vs in-memory reference, range invariance |
| Design confirmation | `index_object_model`, `range_invariance`, `global_order_oracle`, `path_unification`, `tier2_role=oracle_only`, guard evidence (`design_confirmation.json`) |

## 4. Costs, limits, and explicit non-claims

- A10 build wall **6382.369 s** (W125 5022.295 s; streaming S3/S4 is 1.27× the
  in-RAM kernel wall) — within the A10 6 h gate cap. Tree RSS peak dropped from
  70.19 GB to 19.16 GB. The corrected true scratch peak 28.31 GB is within the
  32 GB A10 cap with 3.69 GB headroom.
- `verification_ms` is reported as 0.00 because strict-order verification is
  now performed per leaf (parallel) and at leaf boundaries inside the streaming
  S3 frontier, folded into `expansion_ms`; the old separate full-order scan is
  gone.
- Page-cache-backed scratch extents (`Q.ids`, `wcap`, delta runs, wavelet
  member, LF extent) are charged in the scratch ledger per the accepted design,
  not the RSS dial; the LF walk is a random single-cycle walk over the
  page-cache-backed LF extent (12.28 GB at A10; 122.8 GB projected at 100 GB)
  and must be re-measured on the 100 GB gate host.
- No serving threshold or scale claim.
- **Explicit remaining boundary:** the actual 100 GB build is **NOT authorized
  and NOT launched**; complete S0–S5 acceptance, a fresh 100 GB preflight/oracle
  plan acceptance and a separate operator go-ahead are still required. No 100 GB
  Tier-2/G4/Pile/serving/scale claim.

## 5. Reproduce

```sh
cargo build --release --locked --offline --manifest-path xsa/Cargo.toml
python3 gates/token_space_xstk2_w104.py xsa/target/release/xsa \
  --work-dir <nvme>/a3work --out-dir <nvme>/a3out
python3 gates/w119_build_run.py --xsa xsa/target/release/xsa \
  --out <nvme>/a10/out/a10.xstk2 --scratch <nvme>/a10/scratch \
  --logs-dir <nvme>/a10/logs --record-json <nvme>/a10/build_record.json --tag a10_build \
  -- --input-mode builtin-tokenizer --tokenizer TOKENIZER --tokenizer-config CONFIG \
     --corpus RAW10GB --docs-map PILEMAP10 -o <nvme>/a10/out/a10.xstk2 \
     -T <nvme>/a10/scratch -j 16 --exec-range-ranks 0
python3 gates/token_space_xstk2_w125_gate.py --xsa xsa/target/release/xsa \
  --work-dir <nvme>/a10gate_work --out-dir <receipt>/regression/a10_gate \
  --build-record <nvme>/a10/build_record.json --a3-work <nvme>/a3work
```

**Explicit non-authorization:** no 100 GB build/container is authorized or
launched; no 100 GB Tier-2/G4; no 100 GB readiness/acceptance; no G4/Pile/
serving/scale claim; separate operator go-ahead required.
