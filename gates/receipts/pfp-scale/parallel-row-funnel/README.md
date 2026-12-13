# Parallel row funnel — first implementation slice

## Verdict

**Byte-exact candidate; high-width occupancy criterion NOT met.**  The opt-in
`XSA_PFP_ROW_FUNNEL=parallel` path removes the serialized `BandFold::run`
`go[r]` forward chain, the per-band pipe sleeps and the shared per-row range
tracker.  It is exact at fixture, at 1 GB row/shard level, and at the canonical
100 MB product SHA.  It does **not** show a substantial occupancy improvement at
`L=16`; at `L=32/64` the candidate is slightly below the control in the matched
sampler runs.  The remaining limiter is the upstream ordered tile admission and
wave barrier in `finite_emit64.hpp`, not the old row forwarder.  No one-day or
scale claim is made.

`XSA_PFP_ROW_FUNNEL` is unset/0 by default.  The old `BandFold`/pipe path stays
as the control.  The candidate refuses, by name, the modes it cannot make exact
(`--band-summary-glob`, `XSA_PFP_CUT_INSIDE_RUN`, and the single-stream route)
rather than silently falling back.

## Source and tools

- Parent baseline: `e176f050` (ONE_DAY_PLAN append).
- Candidate source: the commit containing this receipt.
- Candidate `pfp_rows` used for the 100 MB product gate:
  `0e073a204ed967071e2e8f73f566b25018fabfbfbd44d6194415133431b39acd`.
- Installed launcher used for the product gate:
  `/home/erikg/sxgc/xsa/target/release/xsa`, bundle
  `11806625fe2d216d3e1100eaee4559f9bc0cca1000fa73c24d861f2cc399529c`.
- Old pre-change control used for default-off identity:
  `16df2684f334f4c1b3a8587e6a95e3ce7dd6d9c5eef0dfd60de74c0b4cb96d26`.
- `tool-sha256.txt` records the row binary and test hashes.

## What changed, and where synchronization was removed

Files:

- `xsa/runtime/pfp/rows.cpp`
- `xsa/runtime/rolling/finite_emit64.hpp`
- `xsa/runtime/rolling/finite_tile_pipe64.hpp`
- `xsa/tests/pfp_row_funnel.py` (new exact differential/fail-closed tests)
- `xsa/tests/pfp_funnel_sampler.py` (new wait4/rusage + per-thread sampler)

### Old control

`BandFold::run(r)` waits on `go[r]`.  Only band 0 starts; each later forwarder
is released by its predecessor after the predecessor has read and forwarded all
of its rows.  `rangesummary::Tracker` is one global per-row tracker in that
chain.  Every row also goes through a pipe and a per-band collection thread.

### Candidate

The candidate keeps transport in job/tile order but makes the per-band outputs
independent:

1. **Compact per-band local summary.** While cat writes the band transport,
   the row observer records first/last byte, local run count and only the
   m1-grid run openings.  The run base for band `r+1` is published in O(1)
   from band `r`'s summary before cat can emit a row of the next band.  Thus
   local runs are never replayed: the grid tape is about one entry per 1024
   runs (359,411 entries / 2.02 MB at 1 GB), not one entry per run.
2. **Exact prefix/greedy composition.** `base`, continuation at the band seam,
   and the same intended-end/grid-opening cut rule as the control are composed
   in band order on compact metadata.  The per-band cut function is evaluated
   with the actual incoming group; there is no row replay and no global per-row
   tracker.  `--band-summary-glob` is refused because this slice does not
   implement its separate global sweep/sample state composition.
3. **Symbolic sideband carry.** Per band, each output carry byte is either a
   literal from that band's payload or the same-position input-carry byte.
   These O(9)-byte maps compose exactly, so sideband headers/payload are
   produced independently at the already-computed group boundaries.
4. **Per-band output workers, started on transport completion.** A worker
   reads only its own transport and pwrites rows/sideband into disjoint final
   extents; it does not wait for a corpus-wide drain or another band's rows.
   Private transport/grid files are unlinked after successful output.
5. **No shared row bitmap.** Output uses sequential buffered `pwrite` at
   offsets fixed by the prefix plan.  Only group metadata and the compact
   prefix are shared.

The shipped source retains the original compile-time `TilePipe` layout and
queue depth (3 packets), so the control path's grant accounting and byte
behavior are unchanged to the byte.  Exploratory deeper-queue builds reduced
lane blocking but did not improve wall/occupancy and were reverted; they are
not part of this change.

### What the per-thread evidence says was removed

The sampler is `xsa/tests/pfp_funnel_sampler.py`; JSON and stderr for the
matched 1 GB runs are in `logs/`.  wait4/rusage supplies process CPU, faults and
context switches.  `/proc/<pid>/task/*/schedstat,stat,wchan` supplies per-thread
CPU, run-queue wait, runnable/sleeping state and sleep reason.  Thread roles
come from `comm` (`band-fwd`, `funnel-plan`, `funnel-out`).

**Provenance caveat.** These per-thread traces are mechanism diagnostics from
an exploratory runtime-queue build (Q=3) in which both arms shared the same
slot geometry.  The final source restores the original compile-time TilePipe
layout and grant accounting, so those traces must not be compared as product
geometry against final10g.  Final-source exactness and the canonical 100 MB
product gate are verified separately.  The occupancy/throughput verdict uses
the final-geometry wait4 A/Bs in the next section, not sampler wall times.

At `L=16/32/64`, the candidate has no `band-fwd` threads and no `pipe_read`
samples.  Context switches fall by roughly 2–2.6x, and the storage write path
changes as described below.  However, the candidate's runnable-thread mean does
not rise: the surviving sleep/admission is in the emitter's `TilePipe`/wave
machinery.

| L | control ctx | candidate ctx | control `band-fwd` samples | candidate `band-fwd` | control futex samples | candidate futex | control pipe samples | candidate pipe |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 16 | 611,196 | 246,220 | 47,417 | 0 | 76,905 | 46,049 | 3,565 | 0 |
| 32 | 1,095,975 | 504,256 | 56,935 | 0 | 113,344 | 74,726 | 1,958 | 0 |
| 64 | 1,190,237 | 578,691 | 73,591 | 0 | 170,764 | 123,037 | 1,053 | 0 |

The remaining candidate futex samples are `funnel-plan` waiting for compact
per-band transport-complete events and the emitter's own synchronization.  The
scheduler's runnable-but-descheduled time is tiny in every arm
(`runqueue_fraction_of_L < 0.0004`), so these sleeps are not host starvation.

### The remaining serialization, named

`PFP_ROW_TRANSPORT` measures the ordered `TilePipe::cat` path:

| L | arm | sink writes | sink send s | sink wait s | lane queue blocked s |
|---:|---|---:|---:|---:|---:|
| 16 | control | 918,881 | 18.590 | 26.129 | 64.375 |
| 16 | candidate | 622,707 | 13.515 | 14.725 | 93.345 |
| 32 | control | 1,039,024 | 26.890 | 3.376 | 459.340 |
| 32 | candidate | 622,884 | 11.868 | 2.837 | 550.856 |
| 64 | control | 1,040,821 | 26.090 | 2.159 | 1,551.858 |
| 64 | candidate | 623,191 | 12.247 | 2.122 | 2,007.257 |

The final-source L=16 exactness run (original TilePipe layout) reports
`sink_send_s=11.401` and `lane_queue_blocked_s=69.618`, so the same admission
term is present in the final geometry.

`lane_queue_blocked_s` is the sum of producer-lane time blocked because a
per-lane `TilePipe` packet ring is full while the central cat drains a
**different** lane in global slice order.  Removing the old forwarder lets
lanes produce farther into that ordered queue, so this admission term gets
larger, not smaller.  The 100 GB/10 GB future plan needs per-band reorder
queues/per-band drain and overlap of wave production with drain (or an
independently claimed next wave), not a larger ring.  This lane did not make
that speculative transport rewrite after the timebox.

## Exactness evidence

### Tests

With `/tmp/funnel-tools` containing the candidate `pfp_rows`, `pfp_parse` and
`stream_rank`:

```
python3 xsa/tests/pfp_rows.py /tmp/funnel-tools
python3 xsa/tests/pfp_row_funnel.py /tmp/funnel-tools
```

Both pass.  The new test covers direct rows, sideband, determinism on replay,
no temp-file residue, and all fail-closed modes.  It also checks that the
candidate's manifest/row/sideband file set is exactly the control's.

### 1 GB row/shard differential

The final-source candidate was run at `L=16` against the retained control
output.  A deterministic set digest covers sorted filename, NUL, bytes, NUL for
all 33 products (`bands.json`, 16 `rows.*`, 16 `sideband.*`):

```
control    4fa9380112ded6f259ae858fa08d466bd5074310f52e82329ae78ee0eae6e983
candidate  4fa9380112ded6f259ae858fa08d466bd5074310f52e82329ae78ee0eae6e983
files      33 == 33 (no transport/run residue)
```

`exact1g-l16-files.json` lists names and sizes.  The common artifacts at
`L=32` and `L=64` were also byte-compared with no differences.  The exact
1 GB manifest SHA at L=16 is
`876d1da85ab5e13b50f0ecd456744171b20919e370e4998fcfeacd8a0c9712f9`.

The 1 GB input is
`/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`; columns
were generated with the same tools and reused by hard link:

```
pfp_parse RAW COLS 32 4G 4G
stream_rank inverse COLS/parse.u64 COLS/inverse 32 4G
pfp_parse vocab RAW COLS
```

The per-run row command is the one in `logs/../*` (template):

```
pfp_rows RAW COLS L 8G 8G \
  --band-sinks L --band-sink-glob OUT/rows.%d \
  --band-manifest OUT/bands.json --band-sideband-glob OUT/sideband.%d
# control: XSA_M20_LOOKUPS=sideband
# candidate: XSA_M20_LOOKUPS=sideband XSA_PFP_ROW_FUNNEL=parallel
```

### Canonical 100 MB product

`build-100m/command.sh` runs the installed bundle with the candidate tool
override.  Result:

```
sha256  ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
bytes   91,598,584
rc      0
```

This is the canonical pin used by `build_pfp_range_summaries.py`; here the
route is `--shards 4` with automatic sideband.  `errors.log` contains
`PFP_FUNNEL mode=parallel`, and no `*.transport`/`*.runs` files remain in the
scratch.  Repeating the identical command returns `BUILD_ALREADY_DONE` with the
same SHA (`build-100m/resume.log`).  `--allow-stale-source` is required only
because the prebuilt launcher embeds the parent source digest and this private
branch intentionally differs.

### Default-off identity

The old binary `16df2684...` and the new binary with
`XSA_PFP_ROW_FUNNEL` unset produced identical single-stream stdout, identical
band manifests/rows, and identical sideband files.  Diagnostic stderr remains
timing-dependent and now also includes the `PFP_ROW_TRANSPORT` instrumentation
line; product bytes do not change.

## Scaling measurements (not timing headlines)

All runs are on a shared 256-CPU host.  `/proc/loadavg` was recorded every
second; sampler-run 1-minute load ranges were roughly 38–98 (an unrelated
64-thread `meryl` job was active during the earlier A/Bs).  Wall values under
contention are labeled; CPU time and configured width are the primary evidence.
`L` is the pfp_rows worker count and `--band-sinks` width.  The wait4 tables
use the original compile-time TilePipe layout and are the final-geometry
evidence; the sampler table is mechanism-only for the reason in the provenance
caveat above.

### 1 GB, first matched wait4 sweep (unpinned)

| L | control wall | control CPU | control occ | candidate wall | candidate CPU | candidate occ |
|---:|---:|---:|---:|---:|---:|---:|
| 4 | 462.374 | 1,634.510 | 0.884 | 363.387 | 1,279.429 | 0.880 |
| 8 | 256.474 | 1,511.198 | 0.737 | 246.699 | 1,468.239 | 0.744 |
| 16 | 198.422 | 2,024.031 | 0.638 | 159.761 | 1,569.695 | 0.614 |
| 32 | 153.693 | 2,502.925 | 0.509 | 135.221 | 2,082.057 | 0.481 |

The candidate's wall improved at every width, and CPU fell (less
synchronization work), but **occupancy did not improve**: at L=32 it fell.

### Focused final-path wait4 recheck (unpinned, no sampler)

| L | control wall | control CPU | control occ | candidate wall | candidate CPU | candidate occ |
|---:|---:|---:|---:|---:|---:|---:|
| 16 | 165.887 | 1,622.343 | 0.611 | 159.599 | 1,569.578 | 0.615 |
| 32 | 140.178 | 2,163.471 | 0.482 | 129.637 | 1,969.063 | 0.475 |

The L=16 gain is 0.0034 absolute occupancy, not the required substantial
improvement.  L=32 is lower.

### 1 GB sampler-attached mechanism traces (exploratory geometry, contended)

These rows are not a final-product performance claim; both arms in this table
shared the same exploratory runtime-queue geometry.  They are retained for the
per-thread synchronization census above.

| L | arm | wall s | CPU s | avg cores | occupancy | ctx switches | storage write bytes |
|---:|---|---:|---:|---:|---:|---:|---:|
| 16 | control | 176.798 | 1,783.400 | 10.087 | 0.630 | 611,196 | 13,538,275,328 |
| 16 | candidate | 193.838 | 1,917.439 | 9.892 | 0.618 | 246,220 | 26,248,187,904 |
| 32 | control | 134.871 | 2,170.769 | 16.095 | 0.503 | 1,095,975 | 13,715,705,856 |
| 32 | candidate | 141.838 | 2,251.180 | 15.872 | 0.496 | 504,256 | 26,225,295,360 |
| 64 | control | 106.089 | 2,776.134 | 26.168 | 0.409 | 1,190,237 | 13,961,719,808 |
| 64 | candidate | 117.012 | 2,923.323 | 24.983 | 0.390 | 578,691 | 26,669,645,824 |

Sampler attachment and host contention perturb wall (the final-source L=16
exactness rerun took 204.59 s / 2,071.85 s CPU under heavier load), so these
are not speed comparisons.  The CPU/occupancy direction is consistent with the
wait4 recheck: **no occupancy rescue at high width**.  Logical `rchar/wchar`
were nearly identical between arms; storage `write_bytes` doubled because the
candidate's transient transport becomes real file writes instead of pipe
traffic.  Major faults and RSS are in `logs/*.json`.

### 100 MB wait4 sanity sweep

| L | control wall | control occ | candidate wall | candidate occ |
|---:|---:|---:|---:|---:|
| 4 | 27.597 | 0.913 | 28.177 | 0.903 |
| 8 | 16.532 | 0.763 | 16.530 | 0.763 |
| 16 | 13.292 | 0.656 | 13.225 | 0.665 |
| 32 | 11.563 | 0.525 | 11.939 | 0.462 |

At this smaller geometry the row stage is short and the same ordered-admission
limit is already visible.

## Memory and scratch

Per band, the candidate stages at most:

- 1 MiB run-tape buffer;
- 1 MiB row extent buffer + 1 MiB side extent buffer;
- 1 MiB plain transport read buffer, or 65,536-row (786,432 B) plus 9-byte
  side payload (589,824 B) frame buffers in sideband mode.

That is 5,570,560 B per band = **356,515,840 B at 64 bands** for these
buffers, plus grid metadata (359,411 points at 1 GB, about 11.5 MB for 32-byte
`GridPoint`s), `SymCarry` state, and the unchanged `TilePipe` rings (72 KiB
row + 60 KiB side per lane at Q=3).  The measured 1 GB max RSS is about
9.4 GB for both arms and is dominated by route/sort state, not these buffers.

Scratch is **not reduced**.  The candidate writes temporary transport files
and then the final row/sideband products:

| artifact | 1 GB measurement |
|---|---:|
| final row shards | 12,000,007,992 B |
| transient transport (rows + frames) | 12,000,007,992 + 451,102,026 B |
| final sideband files (446,120,370 payload + 512 header) | 446,120,882 B |
| grid run tapes (359,411 entries) | 2,024,544 B |

Transport/grid files are retired only after all outputs succeed, so candidate
peak scratch is the control's final products plus roughly another row stream,
and storage write bytes approximately double.  At 10 GB this would mean
another ~120 GB of transient rows on top of the 120,000,000,012-byte final row
spool, not a spool reduction.  A future integration must either write final
extents during the row pass or budget this explicitly.

## Remaining integration patch

1. Keep this exact candidate opt-in; do not make it the default on occupancy
   evidence.
2. Replace the central, globally ordered `TilePipe::cat` admission with
   per-band ordered work items (per-band reorder queues or per-band drain
   threads).  The exact compact-grid/cut plan is already independent per band
   once transport completes; the remaining task is to let producer lanes
   deliver without blocking behind another lane's slice.
3. Overlap waves or double-buffer the emit arena so a drained band does not
   wait at a global OpenMP wave join before the next wave is admitted.
4. Re-run the same wait4 + per-thread sampler at L=8/16/32/64.  Promotion
   requires Wall improvement **and** occupancy near the requested width, with
   lower `lane_queue_blocked_s`, not merely lower CPU/wait counts.
5. Only then compose `rangesummary::SweepState`/`SampleState` exactly; until
   that lands, `--range-summaries --shards` must remain on the control path.

## Files in this receipt

- `metrics.json` — machine-readable tables and verdict.
- `exact1g-l16-files.json` — names/sizes of the matched 1 GB product set.
- `build-100m/` — command, build log, child errors, journal, canonical SHA.
- `logs/control-1g-L*.{json,stderr}` and
  `logs/candidate-1g-L*.{json,stderr}` — sampler evidence.
