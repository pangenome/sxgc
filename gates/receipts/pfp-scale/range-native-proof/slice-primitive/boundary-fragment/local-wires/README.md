# Parallel prefix-free local Wires summaries

Additive receipt for the boundary-fragment phase.  This is the practical
parallel architecture: **two range-local row expansions**, both parallel:

1. a parallel local Wires/summary scan, followed by an O(K) metadata-only
   prefix/open-run composition; then
2. a parallel replay that emits carry-aware fragments, chi, and context from
   the resolved carries.

It is **not** a one-expansion protocol.  The one-expansion exact checkpoint is
the sequential carry chain in `../one-pass/`; the reason a one-expansion
parallel chi is not currently composable is documented there.

## Local Wires record

Each range's summary is independent of every other range:

* all local runs are counted, with first/last `RunFields` and first/last byte;
* the first and last local runs are boundary records, not sweep transitions;
* strictly interior runs form a `DirectGroupScan` middle summary (sweep
  envelope, per-code counts/bytes, and local head/tail sample indices);
* per-code local run/row counts cover the whole range.

Thus no incoming open length, global run base, or sample phase is needed during
the local scan.  `BOUNDARY_LOCAL_WIRES=1` writes `wires/local.<g>` records and
runs the scans on the same bounded lane pool used for replay.

## O(K) prefix/open composition

`compose_local_wires` first derives continuation from adjacent local
first/last bytes, then:

```
run_prefix[0] = 0
closed_runs[g] = local_runs[g] - end_open[g]
run_prefix[g+1] = run_prefix[g] + closed_runs[g]
```

For each range it merges the two partial boundary runs, advances the boundary
runs explicitly, applies the middle `DirectGroupScan` through production
`direct_apply_scan`, and updates the sample/m13 state for the boundary runs.
The resulting compact and full `GroupCarry` values seed the replay.  Middle
head/tail indices are rebased by `run_prefix[g]`; boundary runs keep their
shared global index when a continuation spans ranges.

This is an O(K) serial prefix tail (no row expansion), measured separately as
`prefix_s`; the local scans themselves are parallel and independent.

## Exactness

All four configurations produce the canonical public container:

```
bytes  = 91,598,584
sha256 = ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
cmp_rc = 0
```

This includes the real mid-run K=4 boundary.  Its local Wires scan is parallel
(`scan_s=26.17 s`), open composition takes 1.28 ms, and replay takes 42.76 s.
`BOUNDARY_LOCAL_PREFIX ... fresh=2 open=1` and the exact full container are the
no-phantom-run/sample proof.

| case | lanes | local Wires scan s | prefix s | replay s | local Wires bytes | wall s | max RSS KiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| K=4 | 4 | 24.95 | 0.0015 | 43.55 | 2,547,840 | 96.28 | 4,543,428 |
| K=16 | 4 | 22.60 | 0.0036 | 43.82 | 7,590,656 | 94.44 | 4,532,672 |
| K=64 | 4 | 23.06 | 0.0174 | 41.15 | 20,778,912 | 93.00 | 4,562,912 |
| mid-run K=4 | 4 | 26.17 | 0.0013 | 42.76 | 2,540,624 | 99.56 | 4,563,244 |

Local Wires bytes are larger than a production Wire because the middle
head/tail sample-index arrays are retained for composition; they are still
range metadata, not row/run spools, and are measured.  `wire_bytes` in
`metrics.tsv` is this local summary size, not the old 23 KB production Wire.

## Current limits

* Two range-local row expansions are performed (summary and replay), both in
  parallel.  One-expansion parallelism is blocked by chi/sweep state, not by
  Wires; see `../one-pass/DESIGN.md`.
* The prefix fold is O(K) and serial (0.001–0.017 s here), not yet an
  associative parallel scan.
* Replay emits carry-aware fragments into the existing serial global-block
  assembler.  Parallel/streaming canonical concat remains follow-up work.
* Context uses `XSA_M20_LOOKUPS=direct`; that law gap is unchanged.
