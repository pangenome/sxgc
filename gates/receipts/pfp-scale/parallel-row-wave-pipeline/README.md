# Direct row wave pipeline: exact production writes, occupancy still open

## Verdict

`XSA_PFP_ROW_FUNNEL=direct` now has one coherent row-pipeline change:

* a wave's run-opening prepass and final-row pass share **one** OpenMP region,
  with per-band cut publication and lane-claimed prep/row work, so the
  prepass join and the separate row-pass join are gone;
* final rows are pwritten directly from a per-lane coalescing buffer, and the
  exact-order sideband hand-off is chunked with per-lane byte credit;
* `--band-summary-glob` is no longer refused.  Direct produces the same
  per-group range-summary Wires as the control, and the existing
  `xsa_finish --summary-prepass` consumes them without row replay.

Both canonical 1 GB product gates are exact:

```
5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b
846,903,896 bytes
```

This is **not** a high-occupancy or one-day pass.  The final direct L=64
row-stage measurement is 0.649 occupancy, not >=0.8, and clean final
L=8/16/32 paired arms were not collected after the parent stopped the broad
sweep.  The fresh direct route still executes the byte/run prepass to discover
cuts; it is now overlapped, not eliminated.  The range-summary path is exact,
but derives Wires with a parallel scan of the final row files; it does not yet
reuse a receipt-validated prior manifest/summary set to skip the prepass.

## Exactness evidence

### Full 1 GB products (fresh scratch, `XSA_IDENTITY` recorded)

Input and docs map are the canonical 1 GB pair used by the accepted receipt:

```
/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw
/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map
```

| product | range summaries | bytes | SHA-256 | wall s | max RSS KiB | scratch bytes |
|---|---|---:|---|---:|---:|---:|
| `exact/1g-plain/` | off | 846,903,896 | `5aa10baceb00…` | 321.01 | 5,370,768 | 18,847,741,751 |
| `exact/1g-rs/` | on | 846,903,896 | `5aa10baceb00…` | 162.69 | 8,592,476 | 18,985,293,786 |

Both commands are in `exact/run-1g.sh`; each directory has the build log,
`sha.txt`, `size.txt`, `bands.json`, `checkpoint.journal`, and the pfp stage
log.  `exact/1g-rs/pfp-errors.log` contains 64 direct `RANGE_SUMMARY` records
and `XSA_FINISH_SUMMARY_PREPASS ranges=64 carries=63 ... rows=1000000666`,
with no `XSA_FINISH_CARRY_PREPASS`.  Neither scratch tree contains
`*.transport` or `*.runs` files.  The range-summary product is the production
route (`--range-summaries`); the plain product is the control-shape route with
range summaries off.

### Focused tests

With the final source and `XSA_PFP_ROW_FUNNEL=direct`:

* `xsa/tests/pfp_row_funnel.py`: exact plain rows, sidebands, and range-summary
  Wires against the control; transport mode still rejects unsupported modes.
  The direct Wires are compared byte-for-byte, not just by digest.
* `xsa/tests/pfp_rows.py`: pass.
* `xsa/tests/pfp_wide_lanes.py`: pass at 65/128/256 lanes and shard clamping.
* `xsa/tests/range_summary_sweep.py`: pass (2,400,000 randomized advances).
* `xsa/tests/build_pfp_range_summaries.py`: pass at the canonical 100 MB pin,
  including summary-only carry prepass, corruption refusal, and resume
  adoption (`logs/build_pfp_range_summaries-direct.log`).
* `xsa/tests/build_pfp_sideband.py` with and without `--range-summaries`:
  both pass at the canonical 100 MB pin
  (`logs/build_pfp_sideband-direct*.log`).  The direct producer emits
  `PFP_CONTEXT_SIDEBAND_DIRECT ... source=direct_final` and
  `PFP_SIDEBAND_TRANSPORT ... row_pass_bytes=0 source=direct_final`.

### Same-geometry row/sideband exactness at 1 GB, L=64

The final direct row stage was also run standalone at the 4 GiB slot geometry
(`PFP_ROW_ARENA base=40670480 slots=88559113 arena=4294967264 grant=4294967296`).
Its 129 rows/sideband/manifest files match the retained pre-change direct
baseline byte-for-byte:

```
digest 87472b028fdfb5aa395f46b1281e8708c078e441727c0c7e9c541fb806e22c31
(files=129, digest covers sorted filename, NUL, bytes, NUL)
```

This is a same-geometry direct-vs-direct regression check; the completed
L=8 control and transport arms in `perf/` provide a separate same-geometry
pair (digest `e3ae1c52…`, 8 shards).  The final direct L=8 arm was interrupted
and is not used as evidence.

## What changed

### 1. Fused wave scheduler (no prepass join, no second row-pass join)

`finite_emit64.hpp::order_wave_direct` now owns one fused work phase:

* prepass tiles are claimed atomically and expanded with `expand<2>`;
* each completed band's run/opening bits are published in band order by
  whichever lane finishes work (`DirectFunnel::publish`), which computes the
  exact grid cuts and row-to-group map;
* final-row tiles become claimable as soon as their band's prefix is
  published, so row expansion overlaps other bands' prepass;
* the exact-order side writer starts at wave begin, not after a row-pass join;
* row tiles are claimed in blocks of eight to preserve per-lane group order.

The old transport `parallel` path and the default control path retain their
original wave sizing and static order scheduling.  The direct path alone uses
up to four jobs per lane in a wave.

### 2. Direct row writes with bounded buffering

`DirectRows` no longer pwrites every tile.  It fills a 1 MiB row buffer, and
`DirectFunnel::write_rows` coalesces contiguous extents into a per-lane
1 MiB group buffer, flushing on group change, non-contiguous extent, wave end,
or full buffer.  Offsets remain the exact final group offsets, so there is no
transport, `.runs` file, or central cat.

At final L=64 this reduces system time relative to the pre-coalescing direct
diagnostic (238.00 s -> 125.55 s in the available unpaired runs) while keeping
the same bytes.  `/proc/self/io` reports 13,917,200,384 `write_bytes` for the
final direct stage.

### 3. Exact sideband hand-off with byte credit

Sideband payload is no longer deposited as one whole-tile vector (which was
especially large for exact/equality tiles).  `DirectRows::flush_chunk` emits
bounded 64 KiB chunks.  `DirectFunnel` grants per-lane byte credit before a
chunk is deposited and the exact-order side thread returns it after consuming
the chunk.  Per-lane credit avoids the circular wait a single global credit
would allow; chunks of a tile stay ordered and the tile is retired after its
last chunk.

`PFP_FUNNEL` reports the in-flight credit high-water separately from the
per-wave payload total:

```
side_credit_peak_bytes=16,540,930   (plain 1 GB product)
side_credit_peak_bytes=14,108,320   (range-summary 1 GB product)
side_credit_cap_bytes=16,777,216    (256 KiB x 64 lanes)
```

`side_payload_peak_bytes` is the sum of a wave's payloads, not the amount
simultaneously queued; the credit peak is the queued bound.

### 4. Exact range-summary composition

Direct writes the final group files first, then scans each group's rows in
parallel with a bounded ScanSummary-style transfer (first/last run, cold sweep
state, clamp/raise envelope, per-symbol counts and first/last-256 run
indices).  An O(ranges) prefix materializes the exact sweep/sample state and
m13 repairs, and writes the existing `rangesummary::Wire` format.  The
existing `xsa_finish --summary-prepass` then builds carries exactly as it does
for the control; no row-replay carry prepass is invoked.

Two details required care:

* a group can create at most one m13 fix per symbol.  The fix must be found
  from the group's **first** sample event, while terminal sample state uses the
  last-256 window; using only the latter loses early fixes;
* `SweepState` has alignment padding.  The control tracker now canonicalizes
  it before writing a packed Wire, so exact producers do not differ by
  uninitialized bytes.

The direct summary scan is an extra sequential read of the final row files,
not another row expansion and not a transport.  It is exact, but it is not a
prepass-elimination mechanism.

## Performance evidence (limited; not a sweep)

The broad control/parallel/direct L=8/16/32/64 matrix was stopped by the
parent orchestrator.  Only the completed cases below are claimed.  Wall times
are shared-host measurements and are not quiet-window headlines.

### Final direct L=64 row stage (4 GiB grant, slots=88,559,113)

From `perf/final-l64/metrics.json` and `PFP_ROW_TIME`:

| metric | value |
|---|---:|
| wall s | 100.36 |
| user + sys CPU s | 4,168.60 |
| avg cores | 41.54 |
| occupancy = CPU/(wall*64) | **0.6490** |
| max RSS KiB | 5,339,004 |
| voluntary / involuntary ctx | 406,493 / 7,132 |
| `/proc/self/io` write_bytes | 13,917,200,384 |
| rows/sideband/manifest digest | `87472b02…` (matches same-geometry baseline) |

Phase split from the same log:

| phase | wall s | CPU s | occupancy |
|---|---:|---:|---:|
| route | 31.1535 | 1,437.72 | 0.716 |
| order | 24.6851 | 957.03 | 0.608 |
| expand/pipe | 37.4462 | 1,719.89 | 0.717 |

The fused wave bodies themselves sum to 27.1369 s over 19 waves, with
lane-mean prep 10.9156 s, row 15.2686 s, publish 0.0122 s, and idle 0.3506 s.
The remaining ~10.3 s of `expand_pipe_s` is work/tile planning outside the
fused bodies.  Thus the prepass is overlapped, but it is still CPU work, and
order/tie sorting plus tile planning are now visible blockers.

### Completed L=8 control/transport pair (final source)

| arm | wall s | CPU s | occupancy | write_bytes | digest |
|---|---:|---:|---:|---:|---|
| control | 325 | 1,951 | 0.750 | 13,626,855,424 | `e3ae1c52…` |
| `parallel` transport | 336 | 1,985 | 0.738 | 26,016,632,832 | `e3ae1c52…` |

The direct L=8 arm was interrupted before producing `metrics.json`; it is
marked `INTERRUPTED.md` and is not evidence.  The transport arm wrote about
twice the control's block bytes at the same geometry, consistent with the
extra full transport stream.

### Historical comparison, not a paired gate

The previous direct receipt measured 104.17 s wall / 0.573 occupancy at L=64
in an 8 GiB arena (`slots=177,964,840`).  It is a different slot geometry and
is not used as a same-geometry A/B.  The final 4 GiB geometry is recorded
above; no cross-geometry digest comparison is made.

## Remaining blockers / patch plan

1. **Fresh-cut prepass remains.**  Exact group offsets require the run-opening
   map before final writes.  This slice hides that prepass inside the fused
   wave, but a fresh direct build still performs the byte/run expansion.
   Eliminating it requires a receipt-validated cut/run/carry artifact from a
   prior equivalent attempt, or a different parallel cut-discovery scheme.
   No such reuse is claimed here.
2. **Order and tile planning are serial tails.**  At L=64 the order phase is
   24.69 s and `expand_pipe_s` contains ~10.3 s outside fused wave bodies.
   Equal-key exact suffix sorting and serial tile construction limit occupancy
   independently of the old wave joins.
3. **Range summaries are post-composed.**  Direct supports the production
   summary path exactly, but the summary scan reads final row files once.
   Reusing prior summary/cut metadata is not implemented.
4. **High occupancy is unpassed.**  Final direct L=64 is 0.649.  Completed
   control/transport L=8 arms are 0.750/0.738.  No final L=8 direct result and
   no L=16/32/64 schedstat/wchan sweep is claimed.  A one-day pass is not
   claimed.

## Files

* `exact/1g-plain/`, `exact/1g-rs/` — canonical 1 GB product evidence.
* `perf/final-l64/` — final direct row-stage metrics/log and digest.
* `perf/control-L8/`, `perf/parallel-L8/` — completed paired L=8 arms.
* `perf/direct-L8/INTERRUPTED.md` — stopped arm, no metrics.
* `run_arm.sh` — standalone pfp_rows arm runner (wait4/rusage via
  `/usr/bin/time`, `/proc/self/io`, optional schedstat/wchan sampler).
* `reduce_sched.py` — reducer for sampled sched traces (no final traces were
  collected before the stop).
* `logs/` — focused 100 MB and fixture test logs.

This receipt links to, and does not overwrite,
[`../parallel-row-admission/README.md`](../parallel-row-admission/README.md).

## Identity

`identity.json` is the final `xsa version --json` record
(`source_sha256=c959b4409edeefad2ff38d50010d2cdcc8d4efa272f3bef1d51f022da86b16c3`,
`bundle=e9bf93a1baee479cb22fcef6172b608a8ec285fa3f8373f638ad00d6718b8464`).
`tool-sha256.txt` records the standalone final-source `pfp_rows` binary used
for the focused L=64 measurement and fixture tests.  The full-product logs
were produced by the same functional source; the only later source change was
the `PFP_CONTEXT_SIDEBAND_DIRECT` diagnostic line, which does not affect
bytes.
