# Versioned 1 TB build cap profile (`xstk2-1tb-v1`) and cgroup-v2 attempt path

**Status:** reviewed admission/profile + gate preflight helper only. **No 1 TB
build, verify, query, or asset mutation was performed or authorized.** The
default A10/100 GB caps are unchanged. A separate operator go-ahead is required
before any 1 TB run.

- **Lane:** W3 cap-profile (`w3-cap-profile`), isolated worktree from committed
  main base `abdd16df`.
- **Product seam:** `xsa/src/bounded.rs` (`CapProfile`,
  `CAP_PROFILE_DEFAULT`, `CAP_PROFILE_1TB_V1`, profile-aware admission
  helpers), `xsa/src/token_build.rs` (`--cap-profile NAME`), and the minimal
  profile-aware stage checks in `xsa/src/symbol_expansion.rs`.
- **Gate seam:** `gates/xstk2_1tb_cgroup_runner.py` (`plan`/`dry-run`,
  `self-test`, and explicit future `run` mode).
- **No hidden gate:** there is no environment-variable profile selector. The
  only selector is the explicit CLI flag `xsa token-build --cap-profile NAME`.

## 1. Profile identities and CLI selection

| Identity | Meaning |
|---|---|
| `xstk2-default-v1` | Accepted provisional A10/100 GB caps; selected when `--cap-profile` is omitted, byte-for-byte unchanged. |
| `xstk2-1tb-v1` | Reviewed 1 TB Pile-prefix build admission envelope (this document). |

Known names are resolved by `bounded::cap_profile_by_name`. Any other name is
refused before allocation/path work:

```
TOKEN_INDEX_CAP_PROFILE_REFUSED: unknown --cap-profile "xstk2-1tb-v2";
known profiles: xstk2-default-v1 (accepted provisional caps), xstk2-1tb-v1
(reviewed 1 TB build profile)
```

`TOKEN_BUILD_BUDGET` log lines include `cap_profile=<name>`. Legacy/default
manifest bytes are unchanged; a non-default profile records only
`build_provenance.cap_profile` in the manifest extra (not in the logical index
digest). The product and gate both fail closed before corpus-proportional
allocation.

## 2. Exact profile values

| Field | `xstk2-default-v1` (unchanged) | `xstk2-1tb-v1` |
|---|---:|---:|
| Output ceiling (`output_cap_bytes`) | 80,000,000,000 B | **700,000,000,000 B** (700 GB) |
| Scratch ledger ceiling (`scratch_ledger_cap_bytes`) | 256,000,000,000 B | **2,800,000,000,000 B** (2.80 TB) |
| Per-stage RSS dial (`stage_rss_credit_bytes`) | 34,359,738,368 B (32 GiB) | **274,877,906,944 B** (256 GiB) |
| Tree RSS cap (`tree_rss_cap_bytes`) | 274,877,906,944 B (256 GiB) | **549,755,813,888 B** (512 GiB) |
| Build wall cap (`wall_cap_s`) | 86,400 s (24 h) | **432,000 s** (120 h) |
| Free-space floor (`free_space_floor_bytes`) | 0 (formula only) | **3,347,133,229,458 B** |
| S1 RSS credit | 17,179,869,184 B (16 GiB) | 17,179,869,184 B (16 GiB) |
| S2 RSS credit | 34,359,738,368 B (32 GiB) | 34,359,738,368 B (32 GiB) |
| S3 RSS credit | 34,359,738,368 B (32 GiB) | **274,877,906,944 B** (256 GiB) |
| S4 RSS credit | 17,179,869,184 B (16 GiB) | 17,179,869,184 B (16 GiB) |
| S5 RSS credit | 8,589,934,592 B (8 GiB) | 17,179,869,184 B (16 GiB) |

The profile admission envelope is separate from the **attempt** enforcement
used by the gate runner:

| Attempt backstop | Value |
|---|---:|
| cgroup-v2 `memory.max` | **549,755,813,888 B** (512 GiB) |
| cgroup-v2 `memory.high` throttle | 515,396,075,520 B (480 GiB) |
| cgroup-v2 `memory.swap.max` | 0 |
| cgroup-v2 `memory.oom.group` | 1 |
| `RLIMIT_AS` backstop | 4,398,046,511,104 B (4 TiB; covers mapped file extents) |
| `RLIMIT_DATA` backstop | 549,755,813,888 B (512 GiB anonymous data) |

`memory.max` is a hard attempt cap, not a silent relaxation of the profile or
of the A10/100 GB defaults. A profile tree-RSS admission of 512 GiB does not by
itself claim anonymous RSS is 512 GiB; see the page-cache caveat in §6.

## 3. Formula-derived reference numbers (current geometry)

Reference geometry for the unit tests and preflight self-test:

`N = 245,114,326,870`, `docs = 161,197,670`, `m = 7,925,043,000`,
`k = 7,205,311,300`, `sigma = 100,280`, `workers = 16`.

| Quantity | Formula (source mirror) | Exact value | Profile check |
|---|---|---:|---|
| Output projection | `ceil(N * 25,369 / 10,000)` | 621,830,535,837 B | <= 700,000,000,000 B |
| S1 ledger | `32+3N + 64+4N + 32+16D` | 1,718,379,450,938 B | |
| S2 ledger | Q + parse scratch + higher levels + lift | 1,874,068,831,468 B | |
| **S3 ledger (peak)** | Q + L1 + 5N route/segment phase + 8m carried `sym_prev` + samples + bitmap + docs | **2,484,590,573,657 B** | <= 2,800,000,000,000 B |
| S4 ledger | `2*(32+3N) + wavelet + samples + docs` | 2,089,880,852,791 B | |
| S5 ledger | wavelet + C + 2 docs + samples + partial + 8192 | 1,243,605,400,552 B | |
| Projected tree RSS | max stage credit + 2 GiB parent overhead | 277,025,390,592 B (258 GiB) | <= 549,755,813,888 B |
| Projected build wall @16 workers | `ceil(N * 1,418 / 1e9)` s | 347,573 s | <= 432,000 s |
| Required free, formula | `ceil((scratch_peak + output) * 1.10)` | **3,347,322,842,044 B** | <= nvme2 free |
| Profile free-space floor | reference projection from the 1 TB scout | 3,347,133,229,458 B | admission uses `max(formula, floor)` |

For the scout projection `N = 245,100,000,000`, `docs = 161,200,000`,
`m = 7,925,000,000`, `k = 7,205,000,000`, the same formulas give output
621,794,190,000 B, S3 ledger 2,484,454,200,416 B, and required free
3,416,873,229,458 B. After the W3 p-ordered sweep moved
the S3 ledger to the 5 B/symbol route phase (wcap removed), and the W4
succ-resolved `sym_prev` carry adds `8*m` B (one position per occurrence can
exit a Normal stage-0 run into an Eof bucket at a given depth; the u32 is
carried in the parent route record and the child leaf segment), the reference
formula values are 2,484,590,573,657 B and 3,417,063,220,444 B; admission uses
`max(formula, floor)`, so the formula is binding. The admission always computes the
formula from the actual supplied geometry; the floor is a minimum only.

`charge_stage_ledger` S3 now includes the W3 5 B/symbol route phase (the former
`wcap` term is gone) plus the W4 `8*m` `sym_prev` carry, reconciled during the
W4 S3 leaf lane. Default caps (80 GB output / 256 GB ledger / 32 GiB S3 credit)
are unchanged and still fail closed.

## 4. Admission and refusal order (fail closed before allocation)

Product S0 order (`check_charged_budgets_for`):

1. `TOKEN_INDEX_OUTPUT_CAP_REFUSED` — projected output > profile output cap.
2. `TOKEN_INDEX_SCRATCH_BUDGET_REFUSED` — stage ledger peak > profile scratch cap.
3. `TOKEN_INDEX_RSS_CREDIT_REFUSED` — any stage credit > dial, or projected tree RSS > profile tree cap.
4. `TOKEN_INDEX_WALL_BUDGET_REFUSED` — projected wall > profile wall cap.
5. `TOKEN_INDEX_FREE_SPACE_REFUSED` — statvfs free < `max(ceil((scratch_peak+output)*1.10), profile free floor)`.

Every refusal prints numbers and `cap_profile=<name>`. The default
`xstk2-default-v1` still refuses the 1 TB reference geometry at step 1 (output
cap 80,000,000,000 B), and its 256 GB scratch / 32 GiB S3 credit / 24 h wall
caps remain unchanged. The 1 TB profile is the only path that admits the
reference geometry, and only when free space clears the formula and the gate
runner's cgroup-v2/RLIMIT/path checks pass.

Stage checks use the selected profile minimally:

- S2 parse/lift workspace and scratch checks use `profile.s2_rss_credit` and
  `profile.scratch_ledger_cap_bytes`.
- S3 resident/ledger checks use `profile.s3_rss_credit` (256 GiB) and
  `profile.scratch_ledger_cap_bytes` (2.80 TB).
- S4 resident check uses `profile.s4_rss_credit` (16 GiB).
- S1 remains the accepted 16 GiB credit; S5 has no separate resident check.
- Existing 32-bit `m`/`k` occurrence-index and other stage refusals remain
  fail-closed until their authorized lanes land.

## 5. Gate runner: preflight, self-test, and future run

`gates/xstk2_1tb_cgroup_runner.py` is a gate helper (no product source/env
dependency). It mirrors the exact profile/formula numbers and adds:

- **Paths:** absolute scratch/output only under the explicit nvme2 root
  `/mnt/nvme2n1/erikg`; `/tmp` and non-nvme2 paths refuse by
  `XSTK2_1TB_PATH_REFUSED`; existing output or `.partial` refuses by
  `XSTK2_1TB_OUTPUT_EXISTS_REFUSED`; non-empty/non-directory scratch refuses by
  `XSTK2_1TB_SCRATCH_NONEMPTY_REFUSED`.
- **Free space:** statvfs on both scratch and output roots must clear the
  computed scratch+output*1.10 floor (and profile floor), else
  `XSTK2_1TB_FREE_SPACE_REFUSED`.
- **cgroup v2:** creates/enters a dedicated transient `systemd-run --user
  --scope` and verifies `memory.max=549,755,813,888`,
  `memory.high=515,396,075,520`, `memory.swap.max=0`,
  `memory.oom.group=1` in a scope whose only member tree is the launched
  process; delegation/permission failure is `XSTK2_1TB_CGROUP_UNAVAILABLE`
  and control/membership failures are `XSTK2_1TB_CGROUP_CONFIG_REFUSED` /
  `XSTK2_1TB_CGROUP_MEMBERSHIP_REFUSED`.
- **RLIMIT backstop:** child command is wrapped with `/usr/bin/prlimit
  --as=4398046511104 --data=549755813888`; missing/failed backstop is
  `XSTK2_1TB_RLIMIT_REFUSED`.
- **Accounting:** records cgroup `memory.peak`, `memory.events` (`oom 0`,
  `oom_kill 0`, `oom_group_kill 0`), `memory.stat` refaults/major faults
  (`workingset_refault_file`, `workingset_refault_anon`, `pgmajfault`,
  `pgfault`, file/anon), `memory.pressure`, `cpu.stat`, `loadavg`, meminfo.
- **Stop policy / caps:** reuses the monitored build runner's PID/PGID-only
  `killpg` enforcement for output/scratch/tree-RSS/wall caps; no pattern-based
  or global kills.
- **Modes:** `--mode plan` / `--mode dry-run` compute the JSON preflight
  (`sxgc-xstk2-1tb-cap-preflight-v1`) without launching any build;
  `--mode self-test` checks profile values, refusal names, and a tiny cgroup +
  RLIMIT probe child (`sxgc-xstk2-1tb-cap-selftest-v1`); `--mode run` is
  explicit and requires `--xsa`, corpus, docs map, tokenizer/config, and
  publishes `sxgc-xstk2-1tb-cap-run-v1` (no 1 TB run was executed).
- **Preflight schema:** `cap_profile`, `attempt_cgroup`, `cgroup_v2`,
  `geometry`, `projections`, `admission`, `paths`, `free_space`,
  `refusal_names`, `operator_decision_points`, `output_state`,
  `launched_1tb_build=false`. Geometry comes from explicit `--n/--docs/--m/--k`
  or, when `--docs-map` is supplied, from its read-only `MANIFEST.json`
  (`doc_count`, `corpus_bytes`, exact raw-size binding); `m/k` default to the
  current `projected_mk` ratios.

## 6. cgroup page-cache caveat and residual risk

cgroup v2 `memory.max` charges **file-backed page cache and mapped scratch**
to the cgroup, not only anonymous RSS. A 512 GiB attempt cap therefore forces
reclaim while the 1 TB build's Q column (~980 GB) and other mapped/extents are
live; `workingset_refault_file` and `pgmajfault` must be reviewed before any
wall/feasibility claim. The 512 GiB cap is deliberately separate from the
profile admission; do not present it as an anonymous-only RSS limit.

Residual blockers/risks remain:

- S2 PFP parse/lift working set and S3 external Q/leaf I/O are still under
  design/measurement; bounded anonymous charge (S3 resident 172,077,937,991 B
  = 160.26 GiB at the synthetic 1 TB geometry, inside the 256 GiB credit) does
  not prove 512 GiB page-cache feasibility.
- 32-bit `m`/`k` occurrence-index limits and the S3 external I/O redesign are
  separate lanes; 1 TB still refuses fail-closed at the current stage code.
- Verifier scratch/wall and query/open envelopes are separate decisions
  (full W128 1 TB projection is ~3.922 TB scratch and multi-day wall); this
  profile does not authorize or widen them.
- Shared-host load and page-miss wall variance remain unbounded without host
  exclusivity/measurement.

## 7. Operator decision points

1. Approve `xstk2-1tb-v1` numbers and any later version (no silent edits).
2. After a 100 -> 300 GB rehearsal, choose the build `memory.max` (the 512 GiB
   attempt cap is initial; page-cache counts).
3. Approve the 432,000 s build wall cap and any per-phase extension; no silent
   wall-kill disable.
4. Confirm nvme2 free clears the computed scratch+output*1.10 floor (and the
   profile floor) before any launch; keep output/scratch on explicit nvme2
   paths, never `/tmp`.
5. Review S2/S3 working-set/refault risk and verifier placement separately.
6. Record separate operator go-ahead before any 1 TB build/verify/query.
