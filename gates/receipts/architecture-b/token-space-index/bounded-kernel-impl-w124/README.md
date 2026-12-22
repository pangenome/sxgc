# W124 — bounded-kernel implementation (S0 charged-budget gate + S1 streaming tape/Q) and required regressions

- **Lane:** W124. **Base SXGC main:** `364a7da6` (W123 design/preflight acceptance
  `emender_review_w123.json` + W124 lane opening). Isolated worktree, one writer;
  no push/merge. **No actual 100GB build/container; no 100GB raw tokenization; no
  100GB Tier-2/G4; no G4/Pile/serving/scale claim.** Acceptance is **not** claimed
  here; Emender/operator review required. No cap was relaxed.
- **Design addendum (approved deltas + blockers):**
  `docs/bounded-100gb-xstk2-design-w123.md` §9.
- **Receipt:** this directory (`README.md`, `checks.json`, `identity.json`,
  `caps_and_failclosed.json`, `memory_ledger_w124.json`,
  `design_confirmation_w124.json`, `guard_report_raw.json`,
  `guard_effective.json`, `no_mutation.json`, `no_100gb_output.json`,
  `subgates/a3/`, `regression/a10_gate/`, `logs/`, `MANIFEST.sha256`).

## 1. What was implemented (product)

- **S0 charged-budget-before-allocation gate** (`xsa/src/bounded.rs`,
  `xsa/src/token_build.rs`, `xsa/src/symbol_expansion.rs`): accepted caps
  (XSTK2 <= 80,000,000,000 B; scratch ledger <= 256,000,000,000 B; per-stage
  credit <= 32 GiB and projected tree RSS <= 256 GiB; wall <= 86,400 s;
  `statvfs` free >= (scratch_peak + output) x 1.10) charged from projected or
  actual `N, D, m, k` before any corpus-proportional allocation, refusing by
  name: `TOKEN_INDEX_OUTPUT_CAP_REFUSED`,
  `TOKEN_INDEX_SCRATCH_BUDGET_REFUSED`, `TOKEN_INDEX_RSS_CREDIT_REFUSED`,
  `TOKEN_INDEX_FREE_SPACE_REFUSED`, `TOKEN_INDEX_WALL_BUDGET_REFUSED`,
  `TOKEN_INDEX_SCRATCH_REFUSED`, `TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED`,
  `TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED`,
  `TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED`.  Checked pre-tokenize
  (docs-map projection), post-tokenize (actual `N`) and post-PFP.
- **S1 streaming front-end** (`ProductTapeSink` in `token_build.rs`,
  `PackedTape`/`DocsSpool` in `bounded.rs`, `write_q_ids_from_packed` in
  `symbol_expansion.rs`): documents are tokenized in m15 order straight into a
  3 B packed `S` scratch tape and a docs-row spool (never an O(N) `Vec<u32>` and
  never the content-bytes over-reserve); O(1) 17-bit stream digest and per-doc
  count digest; one bounded reverse pass writes `Q.ids` (existing 4 B `XSCIDS01`
  format) and retires `S`; `SymbolTape::from_bounded` validates the boundary
  policy by sequential scan.  All three input modes (direct, validated,
  Tier-1 sidecar) stream and cross-check the accepted Tier-1 stream/counts
  digests.
- **`run_pfp_chain`** charges budgets before writing `Q.ids` and no longer
  materialises `index_order_tape()` or an 8 B/symbol `u64` copy.
- **Lift scratch**: `pfp_lift`'s `cap` argument is now census-charged
  `max(2 GiB, child.owned*16 + 64 + child.n*width)` checked against the 256 GB
  scratch cap (approved delta; fixed 2 GiB would refuse a 100 GB child census).
- **Approved ledger deltas:** shared 4 B `Q.ids` PFP column format kept
  unchanged (byte pins untouched); internal 3 B packed symbols for S/BWT.
  Actual-width 100 GB projection: S1 ~172.2 GB, S2 ~206.0 GB, S3 ~188.2 GB,
  S4 **209.14 GB** (0.817x the 256 GB cap, 46.86 GB headroom), S5 ~124.6 GB.

## 2. Required regression evidence (all exact)

| Gate | Result |
|---|---|
| A3 exact gate (`subgates/a3/`) | `logical_index_sha256` `69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca` == accepted pin; independent oracle-writer logical members equal; range invariance 0/262144/4096; deterministic rebuild byte-identical; frozen Tier-2 38/38; direct-scan oracle exact all 4 ops; accepted A3 Tier-1 span equality; 35/35 refusal kinds; no mutation |
| 100 MB token cost probe | `logical_index_sha256` `39bf09c44e7afc48490d20867e21dc6fa5eebaf6068aa83f4e418f0641a9dc5f` == W104/W119 pin; 62395272 B; wall 47.89 s; max RSS 953776 KB |
| 100 MB byte SXI2 pin | `ee8d83b1…` / 91598584 B exact (wall 20.23 s) |
| 1 GB byte SXI2 pin | `5aa10bac…` / 846903896 B exact (wall 87.12 s) |
| A10 10 GB single direct mode-2 rebuild (`regression/a10_gate/`) | rc 0, caps_ok, no breach; out 6230545696 B (`42de193e9d237741…`), wall 5283.575 s, scratch peak 31783946917 B, tree RSS peak 70248528 KB; `logical_index_sha256` `9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f` == W122 `9b8e8748…`; frozen Tier-2 42/42; depth 40/40; 88 direct-scan probes; direct-vs-Tier-1 spans equal; independent global-order/sequence verifier; refusal battery 42/42; no mutation |
| Guard (`guard_effective.json`) | raw sha `a731977705efccbd…`, by_class `{'i': 126, 'ii': 146, 'iii': 370, 'unregistered': 0}` (identical to W120/W121/W122 baseline), effective forbidden 0 under the existing narrow W104 operator-approved baseline exception (unmatched 0, new token/XSTK2 module class-iii 0); new `xsa/src/bounded.rs` adds no guard hits |
| Cargo tests (`logs/cargo_test_release.log`) | release: 161 passed / 5 failed = the exact 5 pre-existing baseline failures / 2 ignored / 0 new; 16 new budget/tape tests pass |
| Design confirmation | `design_confirmation_w124.json`: `TOKEN_SPACE_INDEX_CONFIRMATION_VALID` (`tier2_role=oracle_only`, `index_object_model`, `range_invariance`, `global_order_oracle`, `path_unification`, guard evidence) |

## 3. Explicit remaining blockers (no 100 GB readiness claim)

1. **S2 `pfp_parse ids` streaming decode**: still decodes to `u64[n]` (`8n`),
   charged at `8n + controls` vs the 32 GiB stage credit; A10 fits (19.65 GB),
   100 GB refuses fail-closed with `TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED`
   before allocation.
2. **S2 bounded/streamed ambiguous-tail compare** (charge + 24 GB ceiling
   refusal in place; A10 P1 tail volume 21,299,072,720 B fits; C++ batched
   exact compare not implemented).
3. **S3 streaming stable MSD distribution expansion + sequential BWT/SA emit**
   (current expansion is in-RAM).
4. **S4 streaming 17-level wavelet + streaming LF-walk self-check** (current
   wavelet/inversion self-check in RAM).
5. **S5 streaming container pack/publish** and **streaming query open** (current
   writer builds the wavelet member/container in memory; reader `read_to_end`s).

A separate 100 GB preflight/oracle acceptance and explicit operator go-ahead are
required before any actual 100 GB build.  All 100 GB numbers above are the
charged design projections, not executed bounds.

## 3b. Honest A10 scratch-cap finding (residual risk)

The approved W119/W122 monitor reported scratch peak 31783946917 B
(< 32,000,000,000 B cap, `caps_ok=True`).  However `parse.cpp` unlinks the
`naming.records` extent (`m*40` = 3.18 GB at A10) while keeping it mapped, and
the monitor's directory walk cannot see it.  Under the design's 32 GiB S2 stage
credit the 21.30 GB A10 ambiguous-tail volume no longer fits the resident tail
budget (`arena/2` = 17.18 GB) and is spilled as a whole-volume extent; the
concurrent true extents are therefore about **35.5 GB**
(Q.ids 9.82 + unlinked naming.records 3.18 + spilled ambiguous.tails 21.30 +
parse.u64 0.32 + typemeta 0.61), i.e. **~3.5 GB above the W122 A10 32 GB scratch
cap**, while still far below the accepted W123 provisional 256 GB scratch cap.
This is recorded as an explicit blocker/residual risk: satisfying the A10 32 GB
cap together with the design's 4 GiB resident tail credit requires the S2
batched/streamed tail compare (or an approved A10 scratch-cap adjustment for
the bounded engine).  No cap was relaxed or silently hidden.

## 4. Costs (honest)

- A10 single build: wall 5283.575 s, tree RSS peak
  70248528 KB, scratch peak
  31783946917 B, output 6230545696 B, loadavg
  [112.87, 126.55, 108.02] -> [111.32, 110.54, 116.38].
- A10 queries: walls/RSS in `metrics.json` (`regression/a10_gate/`); direct
  mode-2 `--op query` re-tokenizes documents on demand (honest measured cost).
- No serving threshold or scale claim.

## 5. Reproduce

```sh
cargo build --release --locked --offline --manifest-path xsa/Cargo.toml
python3 gates/token_space_xstk2_w104.py xsa/target/release/xsa \
  --work-dir /mnt/nvme2n1/erikg/w124/a3work_final --out-dir /mnt/nvme2n1/erikg/w124/a3out_final
python3 gates/token_space_xstk2_w124_gate.py --xsa xsa/target/release/xsa \
  --work-dir /mnt/nvme2n1/erikg/w124/a10gate --out-dir <receipt>/regression/a10_gate \
  --build-record /mnt/nvme2n1/erikg/w124/a10/build_record.json \
  --a3-work /mnt/nvme2n1/erikg/w124/a3work_final
```

**Explicit non-authorization:** no 100 GB build/container is authorized or
launched; no 100 GB Tier-2/G4; no 100 GB readiness/acceptance; no G4/Pile/
serving/scale claim; separate operator go-ahead required.
