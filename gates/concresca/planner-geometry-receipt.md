# Tape geometry, live-row price and public guidance

Scope: plan END-inclusive rows per band/wave from row bytes, threads, the memory envelope and the derived scratch budget. No change to the sort unit, allocation, corpus scans, PFP route, disk governor, equality checks, at-write guards or index format. On the tape route the sorter still scans corpus bytes and orders **keyed raw suffix positions**, not the PFP parse. This receipt qualifies planner agreement, not a new builder or a larger scale.

## Geometry and price

`xsa/src/plan.rs::tape_band_plan` and the packaged `scatter_sort.cpp::tape_budget_plan` both use their one resolved `bytes_per_row` in the denominator **and** in arena need. For `P` live workers the budget limit is `floor((floor(budget/8)*3)/bytes_per_row/P)`; the independent 2N disk window buys whole wave records, divided over `4P` bands. The smaller band wins. The same arena/disk minimum, integer roundings, floor, headroom and feasibility checks still apply. Disk row accounting for the band/piece ceiling is a separate unit. Nominal live need / arena = 0.375 / 0.40 = **93.75%**, leaving 6.25% of the nominal arena. Actual scan/sample/control and staging costs vary with threads and memory: the nominal ratio is **not** a relaxation of the measured arena check. The unit test bounds need from both sides to within one row per worker.

For either LCP policy, `R=8+K+4+2` is the actual record. In `xsa/runtime/tools/binbwt/scatter_sort.cpp`, the raw read buffer in `band_worker` (line 3963) survives the call to `wavekey_sort_band` (4029). Both row planes, `lcpv` and slot planes exist on both arms (1114–1143); extraction uses 16-byte `(position,index)` pairs and up to 32 key bytes per band row. Slice and escape vectors are built at 4070 before the `lcpOn` branch at 4102. Suppressing slice publication therefore cannot buy a cheaper leaf. The measured dense-tie subtotal is `3R + 8 + 8 + 16 + 32 = 130` at default K=8 (122.39 observed for the logged partially tied band). Above it the allowance is `R` for growing record planes, `8*16` for live/growing span lists, and `2*(16+1+8+1)` for retained escape/slice/position/symbol staging. **332 B/live row** vs 116/31; for a fixed geometry the charge can only increase. Raising K increases the price and the disk record, shrinking the allowed band/wave capacity. Plan-only pricing bounds the budget model, not data-dependent peak RSS or unforeseeable writes - the at-write guard remains the backstop.

## Full before/after plan-only matrix

Base `c765ab8654f7f987b1d56f394f01f38f2a841977` and candidate built separately in `sxgc-geometry`. `truncate` to exactly 5,000,000,000 / 30,000,000,000 bytes (sparse synthetic file, one-document XSEP). One command per cell, default K=8 and slices, CPUs 32–47, no fit override:

```
xsa build --tape --plan-only --input SYNTHETIC --docs-map MAP --scratch FRESH --memory-gb M --threads P
```

All 96 prints returned 0 (not itself evidence of fit): take `XSA_PLAN_RAM`, `XSA_PLAN_DISC` and `SCRATCH_BOUND_PLAN_ONLY`. Both disk checks passed throughout, leaving RAM as the verdict. A = admitted, R = refused. `B` = live budget limit (the old disk-budget formula before the change), `W` = 2N disk window. Need and actual arena are GiB as printed, not ratios rounded to decide fit.

| GB | GiB | Threads | Before → after | Binding | Need before → after | Actual arena |
|---:|---:|---:|:---:|:---:|---:|---:|
| 5 | 16 | 8 | R → A | B → B | 6.79 → 6.00 | 6.35 |
| 5 | 16 | 22 | R → A | B → B | 6.79 → 6.00 | 6.31 |
| 5 | 16 | 32 | R → A | B → B | 6.79 → 6.00 | 6.28 |
| 5 | 16 | 48 | R → A | B → B | 6.79 → 6.00 | 6.22 |
| 5 | 24 | 8 | R → A | B → B | 10.19 → 9.00 | 9.58 |
| 5 | 24 | 22 | R → A | B → B | 10.19 → 9.00 | 9.54 |
| 5 | 24 | 32 | R → A | B → B | 10.19 → 9.00 | 9.51 |
| 5 | 24 | 48 | R → A | B → B | 10.19 → 9.00 | 9.45 |
| 5 | 32 | 8 | A → A | W → B | 11.66 → 12.00 | 12.81 |
| 5 | 32 | 22 | A → A | W → B | 11.66 → 12.00 | 12.77 |
| 5 | 32 | 32 | A → A | W → B | 11.66 → 12.00 | 12.74 |
| 5 | 32 | 48 | A → A | W → B | 11.66 → 12.00 | 12.68 |
| 5 | 48 | 8 | A → A | W → B | 11.66 → 18.00 | 19.27 |
| 5 | 48 | 22 | A → A | W → B | 11.66 → 18.00 | 19.23 |
| 5 | 48 | 32 | A → A | W → B | 11.66 → 18.00 | 19.20 |
| 5 | 48 | 48 | A → A | W → B | 11.66 → 18.00 | 19.14 |
| 5 | 64 | 8 | A → A | W → B | 11.66 → 24.00 | 25.73 |
| 5 | 64 | 22 | A → A | W → B | 11.66 → 24.00 | 25.69 |
| 5 | 64 | 32 | A → A | W → B | 11.66 → 24.00 | 25.66 |
| 5 | 64 | 48 | A → A | W → B | 11.66 → 24.00 | 25.60 |
| 5 | 96 | 8 | A → A | W → W | 11.66 → 33.38 | 38.65 |
| 5 | 96 | 22 | A → A | W → W | 11.66 → 33.38 | 38.61 |
| 5 | 96 | 32 | A → A | W → W | 11.66 → 33.38 | 38.58 |
| 5 | 96 | 48 | A → A | W → W | 11.66 → 33.38 | 38.52 |
| 30 | 16 | 8 | R → A | B → B | 6.79 → 6.00 | 6.35 |
| 30 | 16 | 22 | R → A | B → B | 6.79 → 6.00 | 6.31 |
| 30 | 16 | 32 | R → A | B → B | 6.79 → 6.00 | 6.28 |
| 30 | 16 | 48 | R → A | B → B | 6.79 → 6.00 | 6.22 |
| 30 | 24 | 8 | R → A | B → B | 10.19 → 9.00 | 9.58 |
| 30 | 24 | 22 | R → A | B → B | 10.19 → 9.00 | 9.54 |
| 30 | 24 | 32 | R → A | B → B | 10.19 → 9.00 | 9.51 |
| 30 | 24 | 48 | R → A | B → B | 10.19 → 9.00 | 9.45 |
| 30 | 32 | 8 | R → A | B → B | 13.58 → 12.00 | 12.81 |
| 30 | 32 | 22 | R → A | B → B | 13.58 → 12.00 | 12.77 |
| 30 | 32 | 32 | R → A | B → B | 13.58 → 12.00 | 12.74 |
| 30 | 32 | 48 | R → A | B → B | 13.58 → 12.00 | 12.68 |
| 30 | 48 | 8 | R → A | B → B | 20.37 → 18.00 | 19.27 |
| 30 | 48 | 22 | R → A | B → B | 20.37 → 18.00 | 19.23 |
| 30 | 48 | 32 | R → A | B → B | 20.37 → 18.00 | 19.20 |
| 30 | 48 | 48 | R → A | B → B | 20.37 → 18.00 | 19.14 |
| 30 | 64 | 8 | R → A | B → B | 27.16 → 24.00 | 25.73 |
| 30 | 64 | 22 | R → A | B → B | 27.16 → 24.00 | 25.69 |
| 30 | 64 | 32 | R → A | B → B | 27.16 → 24.00 | 25.66 |
| 30 | 64 | 48 | R → A | B → B | 27.16 → 24.00 | 25.60 |
| 30 | 96 | 8 | R → A | B → B | 40.74 → 36.00 | 38.65 |
| 30 | 96 | 22 | R → A | B → B | 40.74 → 36.00 | 38.61 |
| 30 | 96 | 32 | R → A | B → B | 40.74 → 36.00 | 38.58 |
| 30 | 96 | 48 | R → A | B → B | 40.74 → 36.00 | 38.52 |

**32 flips (R→A), 16 unchanged (A→A), no new refusals at the matrix's default K.** Every flip had a budget-bound stale `0.6*116/(4*41) ≈ 0.4244` need exceeding the actual arena, at both small dials on 5 GB and every dial on 30 GB. The candidate purchases fewer rows at the higher live price; every flipped need is now ≤ 3/8 of the budget and below the actual arena. On 5 GB the formerly admitted 32–64 GiB runs switch from window to budget binding; at 96 GiB the window still binds (need 33.38 vs 11.66 GiB, both fit). No assertion was removed to admit them.

A default-K negative control outside the matrix demonstrates that pricing did not merely open admissions: 200,000,000 bytes, 2 GiB, P=48, **A→R**. Old disk-window band 89,962 at 116 B/row implied 0.47 GiB needed against 0.61 GiB actual arena. At 332 B/row the live budget buys only 50,533 rows/band, below the unchanged fold floor; even that unit needs 0.75 GiB. See `floor-control/{before,after}.log` (plan-only, not a build).

An independent wide-record refusal: 30 GB, K=1024, 16 GiB, P=48 has 4,396 B/live-row and a live budget of 6 GiB. It buys 30,531 rows/worker, below the unchanged 65,536 floor. `--scratch-budget-gb 1` and `1024` both warn; their `XSA_PLAN_TAPE` lines are identical (16.000 GiB budget). `xsa build --help` labels both occurrences retired, and `XSA_PLAN_ALTERNATIVE` names `--threads`, `--memory-gb`, `--scratch` rather than the retired input. The older generic floor refusal's `needed_memory_gb` estimates the *current* unit, not a sufficient dial to lift it to the floor.

## Independent width and product checks

`python3 xsa/tests/tape_plan_width.py xsa/target/release/xsa` calls just the packaged C++ budget function and compares price, rows/band and rows/wave to the actual CLI prints. Both 30 GB (budget-bound band) and 150 MB (window-bound band), P=22/M=16, for both `XSA_LCE_VERIFY=0/1`. 24 exact triples, including below-floor plans. Price pairs are **planner / sorter**, B/row:

| K | 1 | 4 | 8 | 16 | 64 | 1024 |
|---|---:|---:|---:|---:|---:|---:|
| Price | 304/304 | 316/316 | 332/332 | 364/364 | 556/556 | 4396/4396 |

Gates used CPUs 32–47 and fresh scratch on `/mnt/nvme2n1`. Logs, input generators, raw plan prints and checks are retained at `/mnt/nvme2n1/erikg/geometry.XnuV77/`. No cache flush, hard RSS or swap isolation, no performance or traffic claim. No production input or 5/30 GB construction. Release commands: `BUILD_JOBS=12 cargo build --release --offline --locked -j 12 --manifest-path xsa/Cargo.toml`; `cargo test --release --offline --locked -j 8 --manifest-path xsa/Cargo.toml plan::`. `after-xsa.sha` / `stage.sha` identify the binaries.

* Tape: generator and build argv from `gates/concresca/repro_tape_plan_disagree.py`, using the positive `tape.py` checker from the `planfix-end-Zgl9qx` review. Its inner historical wrapper returns 1 **because** the driver succeeds. Both actual drivers returned 0, produced `XSA_BUILD_DONE`, `CONTAINER_CERTIFIED`, `ENDPOINT_STREAM_PASS` and no `TAPE_PLAN_DISAGREE`. 4,415,051 bytes: 95,324 rows/band, 381,296 rows/wave, `a8ebad3e17f3953f2e949778e986240ea058f4becd6916e12dd2f3ac03918427`; 4,415,056 bytes: 95,325 / 381,300, `95098a3ddf42b6d45b6c347484dceb28a01285e9babc2f2718133ab48f539150`. Checked both complete products with `sha256sum --check` against the preceding receipt.
* `python3 xsa/tests/scatter_sort_predecessor.py FRESH_BUNDLE/scatter_sort`: 4,097 ordered rows including END, zero wrong predecessors; fresh sorter SHA `1e982eac4fec52dc320ae61231b931fdd0128e97ba3357764a48ff7aa672ecc0`.
* Release `plan::`: 15/15, including the new margin and wide-record refusal assertions.
* `python3 xsa/tests/build_pfp.py XSA`: passed (`pfp.log`, exit 0).
* `python3 xsa/tests/test_durable_piece.py`: passed (`durable.log`, exit 0).
* `python3 xsa/tests/build_agc.py XSA`: passed (`agc.log`, exit 0).
* pin100m: `real-v10-map100-S4bZm0/inputs, -m 1G -j 8 --consumers 4`; fresh `xsa build --pfp DIR/raw --docs-map DIR/map -T FRESH/scratch -o INDEX`, 56.57 s raw to index, 91,598,584 bytes; **EXACT** `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`. Expected from `git grep -h -oE 'ee8d83b1[0-9a-f]{56}' -- gates/receipts/pfp-scale/PINS.md`; verified independently with `sha256sum --check`.
* pin1g: `rolling-build-1g-U4MRhu/in, -m 48G -j 16 --consumers 4`; fresh `xsa build --pfp DIR/raw --docs-map DIR/map -T FRESH/scratch -o INDEX`, 457.39 s raw to index, 846,903,896 bytes; **EXACT** `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`. Expected from `git grep -h -oE '5aa10bac[0-9a-f]{56}' -- gates/receipts/pfp-scale/PINS.md`; verified independently with `sha256sum --check`.

**Separate pre-existing debug finding (not a release pass).** Extra standalone `rustc --edition=2021 --test xsa/src/plan.rs` with debug overflow checks: candidate 14/15, pristine base 13/14. Identical `the_skip_line_carries_the_numbers_and_the_plan_journals_it` panic: `attempt to subtract with overflow` at candidate `plan.rs:1612`, base `plan.rs:1644` (`scratch_free_bytes * BIN_PHASE_HEADROOM_PCT / 100 - producer_disc_bytes`, a bin diagnostic). Base source extracted with `git show c765ab86:xsa/src/plan.rs`, compiled with the same flags. `fast-plan.log`, `base-plan.log` preserve both. No change to that expression or assertion; release uses wrapping arithmetic there. Follow up outside this tape-pricing lane.
