# Scheduler variants retained as exact evidence

These are not active architecture recommendations.  They were built and
measured while trying to make the central mux work, then the work stopped and
the independent-range requirement was re-applied.  Raw sample streams are
provided where available; `run.log` and `time.txt` are the direct records.

| variant | exactness | final wall / CPU | why not selected |
|---|---|---|---|
| `unordered/` | canonical 1 GB | 207.504 s / 2337.295 s (sliding) | cross-group/sequence reassembly; larger final wall; global mux retained |
| `chunk-stream/` | canonical 1 GB | 222.801 s / 2269.994 s | per-chunk channel work made final slower; also a first run was lost to a full root filesystem, then fixed and rerun |
| `fair-scan-all64/` | canonical 1 GB | 199.323 s / 2240.818 s | 64 live contexts increased sampled final tree RSS to 116.8 GB without a wall-time win; scan-fairness variant reverted |
| `loaded-repeat/` | canonical 1 GB | 210.590 s / 2328.035 s | repeat under heavier host load; indicates run variance; global mux retained |

The selected checkpoint uses one in-flight job per active group and batches a
completed job into the one-frame context channel.  It is simpler and bounded
by the active-context window, but it still has the central row-stream problem
described in `../INDEPENDENT_RANGE_TARGET.md`.
