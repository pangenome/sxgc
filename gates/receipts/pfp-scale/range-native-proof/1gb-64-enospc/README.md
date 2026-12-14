# First 1 GB attempt: routing scratch exhaustion (preserved)

Plan: 1,328 jobs / 64 groups / 1,328 segments at `--grant 1G --cap 1G`.
The Wires phase launched 64 independent route builders. 62 failed with
`raw_rank_view64 refused: short posting write`; process exit 75. The cause was
aggregate temporary posting/scratch capacity on the 87 GB-free root filesystem,
not a row-composition mismatch and not an invalid column. No container was
produced by this attempt and its evidence was not overwritten. The successful
retry used a 4 GiB route grant/cap and 16 concurrent executors (`../1gb-64/`).
