# Direct summary seam regression

The production bug was `write_direct_summaries()` passing raw `n` into
`direct_apply_scan()`, while `direct_scan_group()` seeds `SweepTracker` with
`CodeMap.n = raw + 1` (the terminal row).  The fix passes `codes.n` and checks
`codes.n == n + 1`.

`pfp_rows_old` was compiled from `HEAD:xsa/runtime/pfp/rows.cpp` before the
fix (via a private copy of the runtime).  `pfp_rows_new` is the fixed source.
Both ran the same deterministic direct row/summary fixture.  `cmp.txt` proves
all four whole-group Wires are byte-identical.  The `xsa/tests/pfp_direct_summary_seam.py`
regression pins those pre-fix Wire hashes and runs the current production
`pfp_rows`, so later changes fail if they move canonical whole-group Wires.

The per-run composition coordinate was already covered by the range-native
`segtest-all`/`fixedcase` evidence: raw `apply_n` diverges, `codes.n` is exact.
