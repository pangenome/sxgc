# W6 corrected descriptor-grid / m11 prototype

Base: `main` `91d254c4`. Isolated worktree only; no push/merge. No
Emender/Tier-2 or Architecture-B edits. Production defaults, replay path, pins
and one-expansion activation are unchanged: the optimized grid is test/gate-only
and is not included by the default build.

The dedicated Lean lane 33273619 is formalizing the descriptor-grid run algebra
and first-touch chi transition. No descriptor-grid Lean module is present in
this isolated worktree at this base, so this lane kept the executable
prototype/census primary and did not duplicate the formalization.

## 1. Files changed or added

- `xsa/runtime/bit6/descriptor_grid.hpp` (new, isolated prototype/oracle):
  `Grid = (N,R,f,l,F,L)`, associative `compose`, single-run constructor,
  streaming `Builder`, global closed-run ownership `C_g = R_g - e_g`,
  `B_g = sum_{i<g} C_i`, and m11 sample-grid helpers (`sample_count`,
  `sample_indices`) for strides `2^4..2^10`.
- `xsa/tests/descriptor_grid_test.cpp` (new, fast pure test):
  composition/associativity/empty identity/first-last run fields, random row
  partitions including a run spanning >=3 ranges, ownership, sampled-run
  ownership, actual suffix arrays `AABCB$` and `AABBAB$`, real `AAAAB$` BWT
  `B$AAAA` run spanning four ranges, and the open-run merge law including the
  mandatory `top_B` term (M3 duplicate-witness bug regression).
- `xsa/tests/descriptor_grid_prototype.cpp` (new, test/gate-only):
  - corrected census and production row-stream oracle;
  - optimized descriptor-grid prepass:
    * homogeneous positive-offset singleton collapse (one symbol per descriptor)
    * offset-zero homogeneity certificate (explicitly charged) + mixed traversal
    * homogeneous tie certification before merge (no successor merge)
    * mixed tie successor merge with per-stream certified symbols
    * separate exact/shared-key job path
    * per-job/global first-last run grids and run-count composition
    * no run/row spool; counts-only prepass issues ZERO sampled-tail position reads
    * sampled tail references resolved in a separate validation pass
    * descriptor-symbol caching in unused upper `Slot.code` bits when
      `pair && payload <= 56`, without widening `Slot` (24 B) or changing the
      comparator; fallback to vocabulary lookup otherwise
  - compares the full `(code,length)` run sequence, per-job and global Grids,
    run ownership, and every `(global_run,tail_position)` m11 sample at strides
    `2^4..2^10` element-by-element against the real production `Emit::expand`
    row stream on the same ordered slots.
- `xsa/tests/chi_transducer_census.cpp` (W1 census qualification fixes):
  one mapped symbol domain for the END sentinel and every ordinary row;
  resolved sampled tail positions retained (extent-checked and hashed) rather
  than discarded; exact/shared-key jobs explicitly refused instead of silently
  undercounted.
- `xsa/tests/chi_transducer_real_sweep_test.cpp` (extended):
  `AABCB$` actual suffix array; code-zero retained-payload parity
  (`len0=0 act0=1 pos0=0`); 3-range composition with empty/zero-run and
  single-run ranges for `AABCB$`/`AABBAB$` against the uninterrupted real
  `SweepImpl`; a run spanning three row ranges merged with the `top_B` rule.

## 2. 100 MB corrected baseline vs optimized descriptor grid

Command (same 137-job, 16-worker, 1 GiB grant/cap, target 1,048,576 geometry as
W1; raw sha `3c965f581b46ba72abfd7fee7a0ce2efac5a61cd4dc5725e9253dcebcccc2383`):

```
RANGE_NATIVE_PLAN_TARGET=1048576 RANGE_NATIVE_POSTINGS=/tmp/w6-postings \
  /tmp/descriptor_grid_prototype /tmp/raw100 /tmp/chi-transducer-w1/columns \
  16 1073741824 1073741824 100000504 38647521
```

Full output: `prototype-100m.out` (exit 0, `DESCRIPTOR_GRID_PASS`, wall 2:47.04,
user CPU 183.10 s, max RSS 1,689,656 KiB).

Measured rows/descriptors: `rows=100000504 plan_rows=100000503
descriptors=95434516 jobs=137 exact_jobs=0`.

| prepass view operation | W1 baseline (stride-64) | W1 baseline all strides | optimized no-cache | optimized slot cache |
|---|---:|---:|---:|---:|
| positive-offset singleton descriptor symbols | 79,315,486 | 79,315,486 | 79,315,486 | 0 (92,745,049 slot reads) |
| tie descriptor constant symbols | 0 | 0 | 13,429,563 | 0 (included above) |
| offset-zero occurrence symbols | 3,170,531 | 3,170,531 | 257,657 | 257,657 |
| uncertified offset-zero tie occurrence symbols | 0 | 0 | 0 | 0 |
| mixed-tie successor reads | 15,171,792 | 15,171,792 | 7,413,590 | 7,413,590 |
| sampled-tail position reads in prepass | 603,867 | 2,415,470 | **0** | **0** |
| sampled-tail endpoint successor probes | 0 | 0 | 94,640 | 94,640 |
| job-end open tail endpoint successor probes | 0 | 0 | 22 | 22 |
| **total prepass view ops** | **113,433,468** | **115,245,071** | **100,510,958** | **7,765,909** |
| ops / row | 1.134329 | 1.152445 | 1.005105 | 0.077659 |

- Compared with the W1 published stride-64 baseline (`113,433,468`), the
  optimized grid reduces the core (prepass position reads excluded, sample
  endpoint successor probes excluded) to `100,416,296` (-11.5%) without cache
  and `7,671,247` (-93.2%) with descriptor-symbol caching. Including the
  stride-16 sampled-tail endpoint probes above, the all-stride totals are
  `100,510,958` (-12.8%) and `7,765,909` (-93.3%).
- Offset-zero homogeneity certificate (explicitly charged, early-exit on first
  mismatch): `ops=3,004,306` view.at_offset reads (vs `m=3,170,531`),
  `bytes=6,341,066` (2 bytes/head rank), `cpu_s=1.307086`. Adding the
  certificate to the cached grid gives `10,770,215` total prepass view ops
  (0.107715/row, -90.7% vs baseline). If the certificate is accumulated during
  existing parse/rank view construction (memo §4.B), the extra grid view reads
  are `7,765,909`.
- Descriptor classification matches between baseline and optimized
  (`classify_match=1`): singleton positive `79,315,486 / 81,658,180` mass;
  offset-zero `2,689,467 / 3,170,531` mass = `2,912,874` homogeneous +
  `257,657` mixed; ties `3,102,452` groups / `13,429,563` descriptors /
  `15,171,792` mass = `2,110,181` homogeneous / `7,758,202` mass +
  `992,271` mixed / `7,413,590` mass.
- Metadata/heap work (reported separately, not counted as view ops):
  `after_head=95,434,516` (both), `span=107,241,242` (both),
  `group_suffix=22,133,837` (both), heap ops `30,343,584` baseline vs
  `14,827,180` optimized.
- Prepass CPU by mode: baseline `32.779815 s`, optimized no-cache
  `31.418276 s`, optimized cache `23.913363 s`, certificate `1.307086 s`,
  order `31.537769 s`, production expansion `42.538012 s`, validation
  `0.067389 s`.

### Exact m11 / boundary equality (all tuples, not just counts)

`RUN_HASHES base=9137edd1fd5fe27e opt_nocache=9137edd1fd5fe27e
opt_cache=9137edd1fd5fe27e prod=9137edd1fd5fe27e`.

`GRID_COMPARISON base_runs_eq=1 opt_nocache_runs_eq=1 opt_cache_runs_eq=1
cache_equal=1 base_job_grids_eq=1 opt_job_grids_eq=1 cache_job_grids_eq=1
base_global_eq=1 opt_global_eq=1 cache_global_eq=1 ownership=1
classify_match=1 total_runs=38647521 rows=100000504`.

Every m11 tuple matched production at every supported stride, zero mismatches:

| stride | samples | prod/base/opt/cache hash |
|---:|---:|---|
| 16 | 2,415,471 | `b36ee34dc77a89a3` |
| 32 | 1,207,736 | `d2cf7ca475a9481c` |
| 64 | 603,868 | `a8a18c46b5793c86` |
| 128 | 301,934 | `53d8ccc93b9b6b1b` |
| 256 | 150,967 | `a29180e3e4de96d4` |
| 512 | 75,484 | `edf565faef20afd0` |
| 1024 | 37,742 | `fd1b1786b60f967f` |

The validation pass resolved the stride-16 union of sample references with
`2,415,470` position reads (subset for stride 64: `603,867`), after the
counts-only prepass had `prepass_position_reads=0`.

### Descriptor-symbol caching feasibility (`CACHE_ORDER`)

`slot_bytes=24 pair=1 payload=34 cache_available=1
cached_descriptors=92,745,049 monotonic_checks=95,434,379 verify_jobs=2
verify_descriptors=1,163,428 verify_mismatches=0 cache_modes_equal=1`.
Sparse cache-vs-`view.at_offset` verification: `11,321` samples, `0`
mismatches. Caching therefore works without widening `Slot` or changing the
comparator when `pair && payload <= 56`; `unpack` masks with `value_mask`, and
the normal `Emit::order` path is untouched. When payload exceeds 56 bits or
packing is token-based, the grid falls back to `view.at_offset`.

## 3. Integrated transducer shadow and default production gate

- Default production 100 MB (`range_fragment.py` with worktree
  `/tmp/w6-target/release/xsa`, 16 groups/16 workers/16 lanes, default
  grant/cap, target 1,048,576): PASS, index `91,598,584 B`, SHA-256
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`.
  `16/16` contexts `text_at_calls=0`; one `RANGE_FRAG_ROUTE_BUILD builds=1`;
  `RANGE_FRAG_WIRES ... runs=38647521 order_calls=146 order_desc=95434516
  expand_rows=100000503`; 28 refusal/resume checks pass; no
  `rows.*`/`sideband.*`/`*.transport`/`*.runs` files. See
  `range-fragment-100m.log`, `range-fragment-100m-summary.json`,
  `range-fragment-100m-stages.stderr`, `range-fragment-100m-assemble.stderr`,
  `spool-and-pin-checks.log`.
- Integrated transducer shadow (compile-time `-DCHI_TRANSDUCER_SHADOW`, separate
  work dir `/tmp/w6-shadow-100m`, `CHI_TRANSDUCER_SHADOW=1`,
  `range_fragment_w6 integrate-full`, 16 ranges, worker/lane `16`,
  grant=cap 1 GiB, target 1,048,576): PASS, same pin
  `ee8d83b1...` / `91,598,584 B`; `BOUNDARY_FULL_M5 raw=29716347
  chi=29716347 overlaps=0`; `BOUNDARY_INTEGRATION_PASS runs=38647521
  rows=100000504 row_expansions=2`; all `16/16` writer ranges report
  `emit_ok=1 state_ok=1 ref_state_ok=1` (`shadow-100m-lines.txt`); no spool
  files (`spool-and-pin-checks.log`). Wall `3:33.61`, max RSS `613,536 KiB`.
- Default `xsa_finish` binary strings contain `0` `CHI_TRANSDUCER_SHADOW`
  occurrences; the shadow build contains `2` (`default-shadow-strings.log`).
- `range_fragment selftest`: `BOUNDARY_SELFTEST_PASS cases=2 fragments=237
  open_ranges=231 zero_run_ranges=174` (`range-fragment-selftest.log`).
- `xsa/tests/build_pfp.py /tmp/w6-target/release/xsa`: pass
  (`build-pfp-test.log`).
- Worktree release build `cargo build --release --locked --offline
  --manifest-path xsa/Cargo.toml -p xsa`: pass, 3m44s (`cargo-build.log`).

## 4. Fixture / oracle tests

- `descriptor-grid-test.log`:
  `DESCRIPTOR_GRID_PASS cases=fixtures+random ownership=ok strides=4..10
  aabcb=ok aabbab=ok run3ranges=ok openrun=ok`.
- `chi-transducer-oracle-test.log`:
  `CHI_TRANSDUCER_ORACLE_PASS cases=2551197 failures=0 summary_bytes=10864
  summary_words=1358 ... cases_code0=1889784`; includes 1,400 actual suffix
  arrays x 27,164 prefix splits and the M3 census.
- `chi-transducer-real-sweep-test.log`:
  `CHI_TRANSDUCER_REAL_SWEEP_PASS cases=183681 finish_cases=2960
  max_deferred=12 deferred_total=244228`; `REAL_M3_PROBE cold=3 hot=5`;
  `AABCB_CODE0 len0=0 act0=1 pos0=0`.

## 5. W1 corrected census output

Running the patched W1 tool on the same 100 MB geometry
(`w1-census-corrected-100m.out`) reproduces the published counts exactly with
the one-symbol-domain fix and a retained resolved-tail hash:
`total_view_ops=113433468 ops_per_row=1.134329`,
`RUN_GRID total_runs=38647521 expected_runs=38647521 equal=1`,
`M11 stride=64 samples=603868 ... tail_hash=1519472a554bdf69
tail_out_of_range=0`, `EXACT jobs=0`.

## 6. Remaining blockers and recommendation

Remaining blockers before production one-expansion activation:

1. **Production wiring is not implemented here**: the optimized grid/χ are
   still test/gate prototypes. The retained schedule must feed the
   order-integrated grid, the delayed χ writer must stream deferred corrections
   into the existing v3 `chi` artifact after carry arrival (without
   `O_TRUNC` reopening), and Phase A/B/C writer-artifact equivalence remains.
2. **Scale not yet qualified**: 1 GB and 10 GB exact run-grid/m11 parity and
   the pinned final artifacts have not been rerun with the optimized grid.
3. **Residual cost is still corpus-scale**: at 100 MB the optimized cache grid
   still reads 92.7 M descriptor slots (0.95/row) and 7.4 M mixed-tie
   successors; grid CPU `23.9 s` + certificate `1.3 s` against `42.5 s`
   production expansion. Fusing the certificate into view construction and
   measuring endpoint/homogeneous-tie cost at larger scales are required.
4. **Exact/rank-window jobs are unexercised at 100 MB (`exact_jobs=0`)** even
   though a separate path is implemented; exact-window geometries and
   unsupported cases still need direct gates.
5. **Sampled-tail endpoint probes**: the optimized prepass has zero position
   reads but issues 94,640 sparse endpoint successor probes for sampled runs
   ending in homogeneous tie groups; this is charged and must be retained in
   production accounting.

**Go/no-go:** GO to continue production-integration work (Phase A order+grid,
Phase B shadowed one-expansion, delayed χ capsule, and 1 GB/10 GB parity gates).
**NO-GO for enabling one-expansion as the production default now**; keep the
current production replay path and defaults unchanged until the wiring, scale,
exact-job, and writer-equivalence blockers above are closed.
