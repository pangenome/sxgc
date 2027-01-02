# Operator-approved resource policy (no fixed caps; physical fit + cgroup control)

> **Historical naming note (XSTK3 product switch):** `xstk2_*` runner/profile
> identifiers below are retained historical names; the current token format
> is XSTK3 (`docs/xstk3-token-virtual-end-format.md`).


**Status:** operator-directed policy per
`gates/receipts/architecture-b/token-space-index/operator_resource_policy_direction_1tb.json`
(recorded 2026-12-27). **No 1 TB build, verify, query, or asset mutation was
performed or authorized by this change.** Historical gate receipts and
historical cap-profile results under
`gates/receipts/architecture-b/token-space-index/` are unchanged (read-only
history); only new main behavior is described here. A separate operator
go-ahead is required before any 1 TB run, and verifier decision D1-D6 remains
outstanding.

- **Product seams:** `xsa/src/bounded.rs` (projections + physical-free-space
  fit), `xsa/src/token_build.rs` (`--cap-profile` retired; S0 fit log), and the
  minimal cap/credit/wall call-site blocks in `xsa/src/symbol_expansion.rs`.
- **Gate seam:** `gates/xstk2_1tb_cgroup_runner.py` (`plan`/`dry-run`,
  `self-test`, `cgroup-probe`, explicit `run`; no 1 TB run was executed).
- **No hidden env gate:** there is no environment-variable resource-policy or
  cap selector.

## 1. Policy (operator directive)

The operator approval removes arbitrary fixed product resource caps and uses
real system control/fit instead:

| Resource | Policy |
|---|---|
| **Output** | No fixed output byte cap (`80 GB`, `700 GB` retired). The product projects container bytes and checks actual target filesystem capacity; format/numeric/integrity correctness checks remain fail-closed. |
| **Scratch** | No fixed scratch ledger cap (`256 GB`, `2.8 TB` retired). The product projects the stage scratch ledger and checks actual filesystem free space with the documented safety margin below; actual peaks are recorded. |
| **Memory / RSS** | No fixed stage/tree RSS admission cap (`32 GiB`, `256 GiB`, 512 GiB tree refusal retired). The product logs charged/resident projections, including S1 lanes, S2 workspace, S3 resident charge, S4 resident charge, and projected tree RSS. Physical memory is enforced by the gate runner's dedicated cgroup v2 hard limit and RLIMIT backstops. |
| **Wall** | No fixed product wall refusal (`24 h`, `432,000 s` retired). The product records projected wall and actual stage/timing telemetry; the operator or gate may stop an attempt explicitly. |
| **Correctness** | All format, numeric, overflow, invalid-input and integrity refusals remain fail-closed. Nothing is silently relaxed. |

No arbitrary `256 GiB`, `32 GiB`, `256 GB`, `80 GB`, `700 GB`, `2.8 TB`,
`24 h`, or `432 ks` product refusal remains.

## 2. CLI / API

- `xsa token-build ...` no longer accepts `--cap-profile`; passing it returns
  `TOKEN_INDEX_CAP_PROFILE_RETIRED` and points at this document. The old
  `xstk2-default-v1` and `xstk2-1tb-v1` profiles are retired and impose no
  behavior.
- The internal stage-seam marker `CapProfile` / `CAP_PROFILE_DEFAULT` is
  retained only as a policy label (`operator-resource-policy-v1`) for stage
  logs and existing `_with_profile` seams. It carries no numeric caps and no
  refusal semantics.
- `xsa --help` and `token-build --help` no longer advertise `--cap-profile`.
- Default A3 and 100 MB output bytes and logical digests are unchanged (no
  `build_provenance.cap_profile` manifest field is added).

## 3. S0 physical disk-free fit

Before any corpus-proportional allocation, `token_build` projects the output
container, the stage scratch/order ledger and the declared stage workspaces
from the exact or projected symbol/document counts:

- Scratch projection: `charge_stage_ledger(n, d, m, k, sigma)` (conservative
  upper bound over S1..S5; current 1 TB reference peak is S3-LAYERFLAT =
  `3,801,851,229,434 B`: Q column 4N + 9 B/active-record route extent
  (leading delta varint plus bit-packed 17-bit one-stage bucket, dense-gid and
  17-bit `prev_sym` fixed fields) + 19/8N leaf spool (17/8N continuously
  bit-packed BWT symbols + 1/4N samples/descriptor allowance) + samples/docs;
  PFP L1 is retired before the flat phase and there is no global permutation
  bitmap.  The retired 8N route + 3.25N spool + n/8 bitmap ledger is replaced
  by 9N route + 19/8N spool and no bitmap, a net -32 B header change at 1 TB
  (route +1N offset by spool -0.875N and bitmap -0.125N).  Every Normal
  (one 17-bit symbol layer per token depth, `1 + sigma` buckets) and Eof/Emit
  route record carries the sweep-captured `prev_sym = Q[p-1]` in the compact
  record, so leaf emission never reads Q in dense-gid (scattered-position)
  order; the sequential route sweep reads Q once per layer in ascending
  position order, keeping Q block loads bounded by the charged reader cache.
  Exact permutation is proved structurally by strict route-position order,
  layer leaf/active record accounting, strict leaf order and final rank-spool
  `[0,n)` coverage rather than a bitmap.  The flat-phase projection is ~3.80
  TB; hole-punching keeps the live scratch bounded by this charge. The
  parallel route sweep disables hole-punching only for the shards read
  concurrently by multiple dense-id route blocks (at most one straddling
  shard interval per block boundary); their live extents remain inside the
  same route projection.  Layer grouping, leaf emission and active
  payload/descriptor writes run in one fused dense-id block pass: active child
  payloads use block-local dense gids and descriptors carry an absolute block
  first base, stitched after the layer into the exact global gid/rank/gap
  stream, and route sweep adds the folded shard gid base when decoding.  The
  100 GB reference projection is `380,935,624,022 B` (S3-LAYERFLAT flat phase).
- Output projection: `ceil(n * 25,369 / 10,000)` (current 1 TB reference =
  `621,830,535,837 B`).
- Safety margin: `ceil((scratch_peak + output) * 1.10)` (documented 10%
  margin). When scratch and output live on the same filesystem the combined
  requirement applies to that filesystem; when they are on different
  filesystems each filesystem must clear its own `110%` requirement.
- Free space is read from `statvfs` on the actual target scratch/output
  filesystem (nearest existing ancestor if the target directory does not exist
  yet). Refusal happens only when physical free space is insufficient:
  `TOKEN_INDEX_FREE_SPACE_REFUSED`, with the projected bytes, free bytes and
  formula in the message.
- Invalid geometry (`n <= 1` or `docs == 0`) remains
  `TOKEN_INDEX_GLOBAL_TABLE_INVALID`.

Telemetry: `TOKEN_BUILD_BUDGET` records `resource_policy`, projected output,
scratch peak and stage, declared max stage workspace, projected tree RSS,
projected wall, actual scratch/output free and required bytes, the 10% margin
and `no_fixed_caps=true`. `TOKEN_SPACE_EXPANSION_RESIDENT` records the S3/S4
resident charges; `TOKEN_BUILD_STATS` records actual wall, peak RSS and
per-stage timings.

## 4. Memory enforcement (gate runner)

The product logs projections but does not refuse an attempt on a fixed
stage/tree cap (including a 176 GiB S3 resident charge or a 512 GiB tree
attempt). The gate runner enforces the operator-approved attempt controls:

| Attempt control | Value |
|---|---:|
| cgroup v2 `memory.max` | **549,755,813,888 B** (512 GiB) |
| cgroup v2 `memory.high` throttle | 515,396,075,520 B (480 GiB) |
| cgroup v2 `memory.swap.max` | 0 |
| cgroup v2 `memory.oom.group` | 1 |
| `RLIMIT_AS` backstop | 4,398,046,511,104 B (4 TiB; covers mapped file extents) |
| `RLIMIT_DATA` backstop | 549,755,813,888 B (512 GiB anonymous data) |

The runner verifies the dedicated `systemd-run --user --scope` membership and
records `memory.peak`, `memory.events` (`oom`, `oom_kill`, `oom_group_kill`),
`memory.stat` (`workingset_refault_file`, `workingset_refault_anon`,
`pgmajfault`, `pgfault`, file/anon), `memory.pressure`, `cpu.stat`, `loadavg`
and meminfo. OOM events refuse with `XSTK2_1TB_CGROUP_OOM_REFUSED`; cgroup
unavailability/config/membership failures and RLIMIT failures keep their named
gate refusals.

### cgroup page-cache caveat

cgroup v2 `memory.max` charges **file-backed page cache and mapped scratch**,
not only anonymous RSS. A 512 GiB attempt limit forces reclaim while a large Q
column and mapped/extents are live; `workingset_refault_file` and `pgmajfault`
must be reviewed before any wall/feasibility claim. The 512 GiB cgroup limit is
an attempt control, not an anonymous-only RSS claim and not a product cap.

## 5. Active and retired refusals

Active resource-policy product refusal:

- `TOKEN_INDEX_FREE_SPACE_REFUSED` — actual target filesystem free space below
  the projected scratch + output 110% margin (or `statvfs` unavailable).
- `TOKEN_INDEX_CAP_PROFILE_RETIRED` — explicit rejection of the retired
  `--cap-profile` flag.
- All correctness/format/numeric/integrity refusals are unchanged. The S1
  bounded-window density guard and S1 lane plan still use
  `TOKEN_INDEX_RSS_CREDIT_REFUSED` as a declared bounded-workspace guard; the
  32-bit leaf-run slot index guard still uses
  `TOKEN_SPACE_EXPANSION_CREDIT_REFUSED`.

Retired product refusal names (no longer emitted for admission):

- `TOKEN_INDEX_OUTPUT_CAP_REFUSED`
- `TOKEN_INDEX_SCRATCH_BUDGET_REFUSED`
- `TOKEN_INDEX_RSS_CREDIT_REFUSED` for stage/tree admission
- `TOKEN_INDEX_WALL_BUDGET_REFUSED`
- `TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED`,
  `TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED`,
  `TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED`
- `TOKEN_INDEX_CAP_PROFILE_REFUSED` (replaced by the retirement refusal)

Gate-runner refusal names:

- `XSTK2_1TB_PATH_REFUSED`, `XSTK2_1TB_OUTPUT_EXISTS_REFUSED`,
  `XSTK2_1TB_SCRATCH_NONEMPTY_REFUSED`, `XSTK2_1TB_INPUT_REFUSED`,
  `XSTK2_1TB_FREE_SPACE_REFUSED`, `XSTK2_1TB_CGROUP_UNAVAILABLE`,
  `XSTK2_1TB_CGROUP_CONFIG_REFUSED`, `XSTK2_1TB_CGROUP_MEMBERSHIP_REFUSED`,
  `XSTK2_1TB_CGROUP_OOM_REFUSED`, `XSTK2_1TB_RLIMIT_REFUSED`.
  `XSTK2_1TB_PROFILE_ADMISSION_REFUSED` is retired with the cap profile.

## 6. Remaining bounded-workspace declarations

These values are algorithm/projection declarations, not admission caps:

- S1 parallel lane plan: declared `16 GiB` planning credit (`S1_RSS_CREDIT`)
  sizes lanes/window and in-flight document budget; lane count shrinks for
  large documents and the emitter keeps a bounded buffered-ID window guard.
- S2 naming workspace grant: declared `32 GiB` passed to `pfp_parse` as its
  streaming workspace budget.
- S3/S4 resident projections: declared `32 GiB`/`16 GiB` telemetry values used
  for worker-dial accounting and logs; the actual S3-LAYERFLAT charge is
  ~149.20 GiB (160,204,024,215 B) at the 1 TB reference geometry (reported in
  TOKEN_SPACE_EXPANSION_RESIDENT), including the per-worker loaded partition
  record plus linear grouping-order workspace (32 B/record), one bounded
  comparator leaf workspace per concurrent leaf-emitting worker (at most
  `leaf_max` positions × 384 B, covering pre-gathered windows, occurrence and
  precomputed successor keys and bounded sort transients), per-worker final
  spool-merge reader buffers of the parallel partition blocks, the parallel
  route-sweep per-worker Q cursor rings and `4P + workers` shard-reader
  buffers (`64 KiB` each), `P + workers` route chunk buffers (`256 KiB` payload
  frames), the one-stage per-worker 100k-bucket grouping offset workspace
  (4 B/bucket), and the direct single-parent mapping/writer workspace charged
  as `max(route chunk-buffer workspace, workers × ((1+sigma) × 32 B +
  min(workers,32) × 2 × 64 KiB lane buffers))` — no per-bucket 64 KiB scatter
  buffers or 100k-way bucket heap exist.  The retired `n/8` permutation bitmap
  is not charged (1 TB resident charge is 30.6 GB lower than W14-A).  The
  sequential route-sweep Q cursors share the charged bounded Q reader cache so
  route blocks do not issue duplicate block preads; leaf emission uses the
  carried compact `prev_sym` and does not read Q.  At 100 GB the same
  projection is ~41.71 GiB (44,786,368,734 B), above the declared 32 GiB
  telemetry projection but far below the 512 GiB cgroup limit.
- Ambiguous-tail scratch projection term: `24 GB` conservative projection term
  inside `charge_s2_parse_scratch` (not a runtime refusal).
- `POSITION_LEAF_MAX = 2,097,152` leaf-window bound and the 32-bit leaf-run
  slot index guard remain correctness/boundedness guards.

## 7. Gate runner modes and schemas

`gates/xstk2_1tb_cgroup_runner.py` mirrors the policy and projections without
reading product source or environment gates:

- `--mode plan` / `--mode dry-run` — JSON preflight
  `sxgc-xstk2-1tb-resource-preflight-v1`: exact geometry/projections, actual
  `statvfs` output/scratch records, same-filesystem detection, combined or
  split `110%` free-space fit, path/placement checks (absolute paths under
  the operator-approved roots `/mnt/nvme2n1/erikg` or `/mnt/nvme1n1/erikg` —
  nvme1n1 added by operator decision 2027-01-02 for 1 TB scratch/output,
  logs/results and verifier scratch; `/tmp` refused; disjoint scratch/output;
  no existing output or `.partial`; empty scratch), statvfs telemetry for both
  allowed-root filesystems with per-device `110%` requirements, and
  cgroup-v2 capability; never launches a build.
- `--mode self-test` — `sxgc-xstk2-1tb-resource-selftest-v1`: preflight,
  explicit refusal checks (`XSTK2_1TB_PATH_REFUSED`,
  `OUTPUT_EXISTS_REFUSED`, `SCRATCH_NONEMPTY_REFUSED`,
  `FREE_SPACE_REFUSED`, invalid geometry), retired-cap admission checks, and a
  tiny dedicated-scope cgroup + RLIMIT probe child
  (`sxgc-xstk2-1tb-cgroup-probe-v1`). No build is launched.
- `--mode cgroup-probe` — internal probe run inside the transient scope.
- `--mode run` — explicit operator run mode; re-execs inside the dedicated
  user scope, configures/verifies the cgroup controls, wraps the product with
  the RLIMIT backstops, and monitors telemetry only (no fixed
  output/scratch/RSS/wall kill caps). `run` is **not executed** by this lane
  and no 1 TB build/verify/query is authorized.

## 8. Reference projections and unchanged outputs

Current 1 TB reference geometry (`N = 245,114,326,870`, `docs = 161,197,670`,
`m = 7,925,043,000`, `k = 7,205,311,300`, `sigma = 100,280`, `workers = 16`):

| Quantity | Value |
|---|---:|
| Output projection | 621,830,535,837 B |
| S3 scratch ledger peak | 3,801,851,229,434 B |
| Required free (110% margin) | 4,866,049,941,799 B |
| Wall projection (telemetry) | 347,573 s stale model; 100 MB linear scaling ~394,720 s (~109.6 h) — see wall warning |
| S3 resident projection (telemetry) | 160,204,024,215 B (~149.20 GiB) |
| Legacy declared stage-credit projection (telemetry; S3-LAYERFLAT resident above is authoritative) | 36,507,222,016 B |

Default A3 and 100 MB builds keep exact output bytes and logical digests:
A3 logical `69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca`;
100 MB output `62,395,272 B`, logical
`39bf09c44e7afc48490d20867e21dc6fa5eebaf6068aa83f4e418f0641a9dc5f`.

**Wall warning:** the 100 MB LAYERFLAT expansion was ~100–121 s versus ~19 s
for the previous per-parent path while partition fanout was sequential. The
dense-id worker blocks cut it to ~60.9 s expansion / ~68.9 s wall at loadavg
130–142, and the parallel dense-id route sweep (exact per-partition route
record bytes/order, underway 100 MB expansion 31.215 s / wall 39.472 s at
loadavg 167.49→164.19, peak RSS 2,359,416 kB) reduces the per-layer
`route_sweep` p-merge from ~43.8 s to ~10.4 s in the temporary instrumented
profile (removed before commit); the old 347,573 s wall model and the W6
~167 h expansion / ~190 h wall linear projection are stale. The 100 MB
expansion now linear-projects to ~86.7 h (wall ~109.6 h) at 10,000× and the
1→10→100 GB ladder calibration is still required before any 1 TB wall
estimate or launch. There is no wall refusal cap.

**W13-D route-carry fix and measured ladder:** W13-A's leaf-local bounded Q
cursor resolved `Q[p-1]` after whole dense-gid partitions were loaded, so leaf
records touched Q blocks in scattered position order. At 10 GB Q has ~1.8M
4 KiB blocks against 32,768 cache slots, so nearly every Normal leaf record
missed the direct-mapped cache and issued a separate 4 KiB `pread` (10 GB sys
10,985 s vs 2,681 s pre-W13; 1 GB sys 967 s vs prior 264–369 s). W13-D carries
`prev_sym = Q[p-1]` in every route record bit-packed with the bucket and
  dense-gid fields (`ceil(log2 sigma)` bits; 17 bits for the token alphabet),
  captured
by the route sweep's monotone sequential QCursor; leaf emission no longer
reads Q. Measured on the fixed binary (sha256 `9223c2852d01…`, exact XSTK3
logical pins; 10 GB loadavg ranged ~58–188, so wall is load-confounded):

- 100 MB token: wall 33.68 s, user 161.46 s, sys 90.91 s, scratch peak
  `378,857,670 B` (ledger S3 `376,197,301 B`), output `62,090,824 B`,
  logical `06529f02…`.
- 1 GB token: wall 223.67 s, user 1,531.83 s, sys 294.49 s, scratch peak
  `3,891,731,980 B` (ledger S3 `3,782,548,678 B`), output `616,934,176 B`,
  logical `19674e31…`; combined W13-A/B/C was wall 282.50 s, user 1,615.05 s,
  sys 967.49 s, scratch peak `3,642,949,530 B`.
- 10 GB token: wall 2,946.38 s, user 20,336.16 s, sys 2,728.89 s, scratch
  peak `64,592,458,005 B` (du alloc `36,791,341,056 B` / logical
  `58,673,904,267 B`; ledger S3 `38,068,490,745 B`), output `6,200,800,816 B`,
  logical `2238fa53…`; combined W13-A/B/C was wall 3,520.22 s, user
  22,128.61 s, sys 10,985.47 s, scratch peak `56,578,313,207 B`.

No 100 GB, 1 TB or Pile run was performed by W13-D.

## 9. Operator/verifier gates still required

1. Separate operator go-ahead before any 1 TB build, verify or query.
2. Confirm the cgroup `memory.max`/`memory.high` and RLIMIT backstop values for
   the specific attempt; page cache counts toward the cgroup limit.
3. Confirm the target filesystems clear the computed 110% free-space margin
   and that scratch/output stay on explicit nvme2 or nvme1 paths under the
   operator-approved roots (never `/tmp`).
4. Review S2/S3 working-set/refault telemetry and the outstanding verifier
   decision D1-D6 separately; this policy does not authorize or widen them.
5. Historical cap-profile receipts remain unchanged and are not rewritten.
