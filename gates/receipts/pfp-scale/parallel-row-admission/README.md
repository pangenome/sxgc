# Parallel row admission / direct final-row write (opt-in, partial)

## Verdict

`XSA_PFP_ROW_FUNNEL=direct` is a **separate opt-in** that removes the
candidate's transient full row transport and writes final row/sideband extents
directly.  It is byte-exact at the fixture, at 1 GB (`L=16`, `L=32`, and a
same-geometry `L=64` triad), and at the canonical 100 MB product SHA.
`XSA_PFP_ROW_FUNNEL=parallel` (and `1`) keeps the original 65ed70aa transport
candidate semantics, and the default remains the untouched control.

This is **not a one-day/performance pass**.  The direct path still has a
prepass barrier and a row-pass barrier per wave, and its extra run/byte prepass
adds CPU.  A paired L=8/16/32/64 wait4/schedstat sweep was not completed under
the final stop instruction, so wall scaling, per-thread wait states, and the
one-day gate are **not certified**.  The exact best state is committed; the
remaining direct-write/cat/wave work is listed below.

## Modes

| `XSA_PFP_ROW_FUNNEL` | behavior |
|---|---|
| unset / `0` | original control path (unchanged) |
| `parallel`, `1`, `transport` | original 65ed70aa row-funnel candidate (private transport) |
| `direct` | new direct final-row/sideband writer; no full row transport |
| anything else | refused by name |

Unsupported `--band-summary-glob`, `XSA_PFP_CUT_INSIDE_RUN`, and non-band-route
uses fail closed by name for both candidate modes.  No test/pin was weakened.

## What the direct path does

The recovered WIP in `finite_emit64.hpp` is used as the byte-only expansion
mode.  Per wave:

1. **Compact run prepass.**  The already-ordered slot arena is expanded in
   independent per-tile claims into a run-opening bitmap (one bit per row).
   No row bytes and no run table are written.  The prepass records only the
   per-tile first/last byte and row count.
2. **Exact cuts from metadata.**  `DirectFunnel` scans the bitmaps in band
   order, derives each band's global run base, evaluates the same grid-cut
   rule, and builds the wave's row-to-group map.  Group starts, first runs,
   moved cuts, and the manifest are the same objects as the transport
   candidate's.
3. **Direct row pass.**  The same ordered slots are expanded again.  Each lane
   pwrites final row extents at offsets fixed by the cut map.  There is no
   central `TilePipe::cat`, no per-band transport file, and no `.runs` file.
4. **Exact-order sideband writer.**  A lane gives the side writer only its
   sideband payload plus one packed `m/shared` byte per row.  The writer
   consumes tiles in deterministic sequence order, reconstructs the carry,
   and writes the final sideband files once.  This is not a row transport;
   it is bounded per-wave metadata/payload and is priced below.

The prepass is why the design is not yet a performance win at every width:
it repeats the ordered expansion.  `MODE=2` avoids the LCP-sideband work but
still walks the rows.  The two OpenMP phases per wave are also still global
wave joins; they use all configured lanes, but do not overlap adjacent waves.

## Exactness evidence

### Tests

```
python3 xsa/tests/pfp_rows.py /tmp/rowadm-tools
python3 xsa/tests/pfp_row_funnel.py /tmp/rowadm-tools
```

Both pass.  `pfp_row_funnel.py` now runs both `parallel` and `direct` for
plain rows and sideband mode, checks identical file sets/bytes against the
control, checks replay determinism, and checks fail-closed modes.  Logs are in
`logs/pfp_rows-test.log` and `logs/pfp_row_funnel-test.log`.

### 1 GB triad and digests

The 1 GB input is
`/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`
(1,000,000,665 bytes), with the retained columns.  The digest covers sorted
filename, NUL, bytes, NUL for every product.

| L | control/reference | `parallel` | `direct` | files | digest |
|---:|---|---|---|---:|---|
| 16 | retained control | exact | exact | 33 | `4fa9380112ded6f259ae858fa08d466bd5074310f52e82329ae78ee0eae6e983` |
| 32 | retained control | (same candidate semantics) | exact | 65 | `da51a684a02d3ebabcb2a2dbef20ada0490c3718574f887a02ada45ae91976ca` |
| 64 | same-geometry `parallel` reference | exact | exact | 129 | `099053e73ca9487f10a35ba9081feef0c363413a249d81409f8ebe9296954975` |

`exact1g-digests.json` records file counts, total bytes, per-file hashes for
L=16, and confirms no `.transport`/`.runs` residue.  The L=16 manifest SHA is
`876d1da85ab5e13b50f0ecd456744171b20919e370e4998fcfeacd8a0c9712f9`, matching
the previous receipt.

**L=64 comparison caveat.**  An early comparison reported five differing
files.  That was a geometry mismatch in the retained reference, not a direct
byte difference: the retained `samp-control-64` was produced with
`slots=178063128`, while this tree's direct (and `parallel`) geometry uses
`slots=177964840` (`PFP_ROW_ARENA`).  A fresh same-geometry `parallel` L=64
run was made; `direct` matches all 129 files, digest
`099053e73ca9487f10a35ba9081feef0c363413a249d81409f8ebe9296954975`.
The stale cross-geometry comparison is not valid exactness evidence.

### Canonical 100 MB product

`build-100m/command.sh` builds with the direct tool override:

```
sha256  ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
bytes   91,598,584
rc      0
```

`build-100m/errors.log` contains `PFP_FUNNEL mode=direct`, and no
`*.transport`/`*.runs` files remain in the scratch.

## Failure history (explicit)

- The first direct 1 GB L=16 attempt was **not exact** (bands/rows/sidebands
  differed).  Root cause: after clearing a continued first-row run bit, the
  local run counter already counted only *new* global runs, so the grid index
  had to be `base + j`; the code still used `base + j - cont` and skipped the
  first grid point.  This shifted cuts in bands with `cont=1`.  Fixed.
- The same bug produced a small reproducible fuzz mismatch (seed 7, 1 MB,
  `L=2`, 4 shards, 64 MiB grant).  After the fix the saved case is exact in
  all 9 files.
- An early L=64 comparison showed `bands.json`, `rows.16`, `rows.17`,
  `sideband.16`, `sideband.17` differences.  As described above, the retained
  reference had different slot geometry.  The same-geometry exactness test is
  clean.
- One fuzz case (`abcde` repeated, 300 KB, `L=4`, 2 shards, 32 MiB grant)
  appeared to hang.  A focused control run with the same input also timed out
  in route/radix (`PFP_RADIX_EXTEND`), so this is a pre-existing pathological
  route case, not direct-specific nontermination.  No further fuzz campaign
  was run.
- Some random fuzz cases failed the control's own `sideband group coverage`
  check; those cases were not counted as direct results.

## Timing diagnostics (not a gate)

Only `time(1)` (`user`/`sys`/wall, maxrss, context switches, `oublock`) was
collected for the final exact runs.  These are **not** the required paired
wait4/schedstat measurements and were not load-sampled.  `oublock_bytes` is
`rusage.oublock * 512`, not `/proc/self/io write_bytes`.  L=32 `parallel` was
not re-timed.

| L | arm | wall s | CPU s | avg cores | occupancy | maxrss KiB | vol ctx | oubblock bytes |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 16 | parallel | 200.97 | 2029.89 | 10.10 | 0.631 | 9,428,800 | 123,760 | 26,019,057,664 |
| 16 | direct | 232.56 | 2660.96 | 11.44 | 0.715 | 9,449,056 | 194,611 | 13,602,713,600 |
| 32 | direct | 156.37 | 3096.75 | 19.80 | 0.619 | 9,383,468 | 83,946 | 13,723,379,200 |
| 64 | parallel | 122.09 | 3200.19 | 26.21 | 0.410 | 9,268,048 | 575,806 | 26,551,488,512 |
| 64 | direct | 104.17 | 3820.98 | 36.68 | 0.573 | 9,363,808 | 65,946 | 13,930,278,976 |

`occupancy = CPU/(wall*L)`.  Direct's filesystem output blocks are about half
the transport candidate's at every measured width, consistent with removing
the full row transport.  Direct uses more CPU (the prepass) and is slower at
L=16, faster at L=64 in these unpaired runs.  These numbers do not establish
wall scaling or the one-day gate.

### Metadata price

| L | peak run-bit bytes/wave | peak side payload bytes/wave | peak `m/shared` bytes/wave |
|---:|---:|---:|---:|
| 16 | 11,889,496 | 103,682,061 | 93,306,642 |
| 32 | 11,161,272 | 100,257,783 | 87,608,921 |
| 64 | 8,949,152 | 71,109,799 | 70,290,018 |

`PFP_ROW_TRANSPORT` for direct reports the final row pwrite count/bytes
(`sink_bytes=11,998,959,420` at L=16, including the sentinel), with
`lane_queue_blocked_s=0` because there is no `TilePipe` cat queue.

## Remaining blockers / patch plan

1. **Wave joins remain.**  Direct removes the central ordered cat, but each
   wave still has an OpenMP prepass join followed by an OpenMP row-pass join.
   It does not overlap adjacent waves or double-buffer the arena.
2. **Prepass repeats expansion.**  The byte prepass is cheaper than full row
   expansion but still adds CPU; L=16 wall is slower than the transport
   candidate in the available runs.  A future design should derive cut
   metadata without a second full expansion, or overlap/pipeline the two
   phases across waves within the grant.
3. **Sideband is an exact-order handoff.**  It is bounded per wave, but a
   lane can deposit its whole tile's side payload; there is no byte-level
   backpressure beyond the wave boundary.  A future design should bound and
   schedule this handoff per band.
4. **Required gate measurements are missing.**  No paired L=8/16/32/64
   wait4/rusage run, no per-thread schedstat/wchan census, no load series, and
   no per-band blocked/drain timing was collected for direct.  The one-day
   gate is therefore not passed.

## Files

- `metrics.json` — machine-readable exactness and timing diagnostics.
- `exact1g-digests.json` — per-L product-set digests and L=16 file hashes.
- `logs/` — direct and parallel 1 GB stderr, test logs.
- `build-100m/` — canonical product command, build/errors logs, journal.
- `tool-sha256.txt` — binary and source hashes.

This receipt links to, and does not overwrite,
[`../parallel-row-funnel/README.md`](../parallel-row-funnel/README.md).
