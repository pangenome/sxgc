# W125 — bounded-kernel completion (S2 streaming decode + bounded tails, streaming query open, corrected scratch accounting) + full regressions

- **Lane:** W125. **Base SXGC main:** `270acbf0` (W124 partial acceptance
  `emender_review_w124.json` + W125 lane opening). Isolated worktree, one
  writer; **no push/merge**. **No actual 100 GB build/container; no 100 GB
  Tier-2/G4; no G4/Pile/serving/scale claim.** Acceptance is **not** claimed
  here; Emender/operator review required. No cap was relaxed.
- **Receipt:** this directory (`README.md`, `identity.json`, `checks.json`,
  `metrics.json`, `corrected_scratch_accounting.json`,
  `caps_and_failclosed.json`, `memory_ledger_w125.json`,
  `design_confirmation.json`, `guard_report_raw.json`, `guard_effective.json`,
  `no_mutation.json`, `no_100gb_output.json`, `subgates/a3/`,
  `regression/a10_gate/`, `logs/`, `MANIFEST.sha256`).
- **Design:** `docs/bounded-100gb-xstk2-design-w123.md` §9 (W124) + §10 (W125).

## 1. What was implemented (product, W125)

### 1.1 S2 `pfp_parse ids` streaming decode (`xsa/runtime/pfp/parse.cpp`)

- **No whole-`N` `u64[n]` decode** (`8n` = 19.65 GB at A10, 196.5 GB at 100 GB):
  the packed `XSCIDS01` lower tape stays mapped read-only and every stage reads
  it in bounded stripes / by symbol index.
- **`scan_cuts_packed`**: wave-based trigger scan identical to `scan_cuts` but
  each lane decodes only its chunk plus the `W=8` trigger lookahead into a
  small local `u64` buffer (bounded stripe + carry); every decoded symbol is
  still validated against the header alphabet; histogram/`max_id`/root
  first-digit counts are identical.
- **`prefix_occurrence_packed`**: root-scatter prefix words read directly from
  the packed lower tape (same `k1/k2` as `prefix_occurrence<U>`).
- Rust `pfp_naming_workspace_bytes` is now a **fixed resident credit**
  (`4 GiB` tail credit + bounded stripe controls `<= 32 GiB`) independent of
  `n`, so 100 GB no longer refuses S2 workspace before allocation.
- `run_tool` forwards the stage's own stderr (`PFP_ID_PARSE` / `PFP_GATHER` /
  `PFP_LIFT` reported scratch ledger and tail stats) into the build log so the
  receipt carries the authoritative reported numbers.

### 1.2 S2 bounded batched ambiguous-tail compare (`xsa/runtime/pfp/parse.cpp`)

- Tied prefix groups (records with equal first two prefix words) are refined
  **one group at a time** into a single reused arena: the fixed **4 GiB resident
  tail credit**; a single group whose tail bytes exceed 4 GiB spills to one
  reused extent capped at the declared **24 GB ceiling** and fails closed above
  it. The whole-`m` ambiguous-tail gather/spill (21.30 GB at A10 in W124) is
  gone.
- The exact comparator (`Tails::word`), ordinal tie-break, equal-word
  multiplicities and the emitted `parse.u64`/`typemeta`/`census` are
  **byte-identical** to the W124 binary (verified on the 100 MB `Q.ids`
  fixture, a synthetic recursive 3-level chain, forced-spill variants of both,
  and at A10 where the logical digest `9b8e8748…` is unchanged).
- A10 P1 tail stats (from the build log): `tail_bytes=21,299,072,720`,
  `tail_spill_bytes=0` ⇒ **every tied prefix group fit the 4 GiB resident
  credit**; the C++ reported ledger peak fell to `4,446,744,336 B`.

### 1.3 Streaming query open (`xsa/src/xstk2.rs`, `xsa/src/symbol_expansion.rs`)

- `Xstk2Index::open` no longer `read_to_end`s the container (62.3 GB projected)
  or copies the wavelet out of it. Header/footer/directory are read over
  bounded `pread`; padding checks, per-member SHA-256 and sharded-magic checks
  stream over bounded blocks in the original order; the wavelet member is
  parsed directly from its container file region into the one retained copy
  (`WaveletGlobal::from_file_region`). Every refusal name/precedence is
  preserved (A3 refusal battery + A10 corruption battery pass, 42/42 A10).
- A10 query RSS: next-token/count/branch **6.73–6.74 GB** (W124 12.49 GB),
  `query` **8.50 GB** (W124 12.49 GB, remainder is on-demand document
  re-tokenization).

### 1.4 Corrected scratch accounting (`gates/w119_build_run.py`)

- `proc_group_scratch_extents` charges the **union**, keyed by
  `(st_dev, st_ino)`, of: directory-walk live files under the scratch root;
  open fds in the process group including `(deleted)`; and file-backed
  `/proc/<pid>/maps` extents under the scratch root including `(deleted)`.
  The cap is enforced on this true-extent union; the directory-walk peak and
  the reported C++ ledger peaks are recorded alongside it.
- Self-test on the 100 MB direct token build: corrected total
  `134,996,625 B` = dir walk `109,994,738 B` + unlinked/mapped extra
  `31,375,744 B` — the unlinked-but-mapped `naming.records` extent
  (`m*40 = 31,373,120 B`) is now visible to the cap.

## 2. A10 10 GB proof under corrected accounting

Single direct mode-2 `k=0` build, nvme2 scratch (`/mnt/nvme2n1/erikg/w125/a10`),
no flags/env:

| Quantity | Value |
|---|---:|
| rc | 0 |
| wall | 5022.295 s (loadavg 98.11→15.12; 256-core shared host, 16 threads) |
| output | 6,230,545,696 B (`bb03741e…`), ≤ 8 GB |
| **corrected true scratch peak** | **16,304,443,793 B** ≤ 32,000,000,000 B |
| — dir-walk peak | 16,271,937,937 B (peak at t=3507.85 s, S.pak→Q.ids reverse pass) |
| — unlinked/mapped extra peak | 3,176,251,580 B (unlinked `naming.records` during P1) |
| — reported C++ scratch ledger peak | 4,446,744,336 B (P1) |
| tree RSS peak | 70,191,684 KB ≤ 128 GiB (S3/S4 still in RAM — see blockers) |
| logical digest | `9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f` == W122 pin |
| A10 gate | `regression/a10_gate/` PASS, wall 2119.7 s |

All A10 probes exact: frozen read-only Tier-2 42/42, depth 40/40, 88
predeclared probes (86 exact + 2 over-budget), product next-token/count/branch/
query parity 0 bad on all 86 exact probes, v1 schema/accounting/no-TERM/SEP,
direct-vs-Tier-1-sidecar spans equal with direct sidecar counters 0, 42/42
refusals pass, independent global-order/sequence verifier (full wavelet decode +
LF single n-cycle + all-N sequence vs accepted Tier-1 stream + 38,374,684 SA
samples + 2,455,979,818 strictly-ordered adjacent pairs), no mutation, guard
effective 0 under the existing narrow W104 baseline exception.

## 3. Required regression gates (all exact)

| Gate | Result |
|---|---|
| A3 exact (`subgates/a3/`) | `logical_index_sha256` `69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca` == pin; independent full-order all-N oracle; oracle-writer logical members; range invariance 0/262144/4096 (logical digest + normalized query JSONL + byte spans); deterministic rebuild byte-identical; frozen Tier-2 38/38; direct-scan oracle all ops; refusals all pass; no mutation |
| A10 10 GB single direct mode-2 (`regression/a10_gate/`) | raw build rc 0, all caps ok incl. corrected true scratch 16.30 GB ≤ 32 GB; logical `9b8e8748…` == W122 pin; full probe/verifier/refusal/no-mutation battery (above) |
| 100 MB byte SXI2 pin | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`, 91,598,584 B exact (wall 20.27 s) |
| 1 GB byte SXI2 pin | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`, 846,903,896 B exact (wall 86.24 s) |
| 100 MB direct token probe | logical `39bf09c4…`; corrected true scratch 134,996,625 B (see §1.4) |
| Guard | raw by_class `{i:126, ii:146, iii:370, unregistered:0}` identical to W120/W121/W122/W124 baseline; 370 exact W101 baseline matches; effective forbidden 0 under the existing narrow W104 exception; no new waiver |
| Cargo tests (release) | 162 passed / 5 failed = the exact 5 pre-existing baseline failures / 2 ignored / 0 new; includes new `wavelet_from_file_region_matches_member_bytes` |
| Design confirmation | `TOKEN_SPACE_INDEX_CONFIRMATION_VALID` (`index_object_model`, `range_invariance`, `global_order_oracle`, `path_unification`, `tier2_role=oracle_only`, guard evidence) |

## 4. Explicit remaining blockers (no 100 GB readiness claim)

1. **S3 streaming stable MSD distribution expansion + sequential BWT/SA emit**
   not implemented: `expand_owned_offsets` still materialises `occ_of_pos`,
   `order` and the symbol tape in RAM. A10 fits the 128 GiB tree-RSS gate cap
   (measured 70.19 GB) but exceeds the declared 32 GiB S3 stage credit in RAM.
2. **S4 streaming 17-level wavelet + streaming single-cycle LF-walk self-check**
   not implemented: wavelet levels and the `lf`/`rev` BWT-inversion self-check
   are still built in RAM.
3. **S5 streaming container pack/publish** (no whole-container `Vec`) not
   implemented: `build_xstk2_bytes` still builds the wavelet member and the
   whole container bytes in memory.
4. **100 GB build remains unauthorized**: actual 100 GB still requires S3/S4/S5
   streaming kernels, a fresh 100 GB preflight/oracle plan acceptance, and a
   separate operator go-ahead. No 100 GB Tier-2/G4, Pile, serving or scale
   claim is made.

Also noted honestly: the C++ single-group tail refinement is sequential per
tied prefix group (exact and bounded; 100 GB wall must be re-measured from the
implementation). No cap was relaxed.

## 5. Costs (honest)

- A10 build: wall 5022.295 s, tree RSS peak 70,191,684 KB, corrected true
  scratch peak 16,304,443,793 B, output 6,230,545,696 B, loadavg
  [98.11, 93.48, 89.87] → [15.12, 16.11, 27.94].
- A10 gate: wall 2119.7 s (verifier 496.0 s / 44.8 GB RSS; direct `--op query`
  1286.6 s, 8.50 GB RSS; next/count/branch ~36–39 s, 6.73 GB RSS; loadavg end
  [13.33, 15.59, 17.39]).
- 100 MB byte 20.27 s; 1 GB byte 86.24 s; 100 MB direct token 46.0 s.
- No serving threshold or scale claim.

## 6. Reproduce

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
