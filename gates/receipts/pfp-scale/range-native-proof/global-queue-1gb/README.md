# Exact central-mux checkpoint (not the target architecture)

**The scheduler in this directory is a preserved regression checkpoint, not
the independent-range end state.**  It still moves every row through a shared
job/delivery queue and per-group sockets.  See `../INDEPENDENT_RANGE_TARGET.md`
for the required slice primitive and removal list.  No default was changed and
no 10 GB run was launched.

## Canonical result

| check | result |
|---|---|
| index | 846,903,896 B, SHA-256 `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` |
| exact comparison | `sliding16/cmp.txt`, `all64/cmp.txt`: `CMP_MATCH_CANONICAL_1G` against `/tmp/main-direct-rs-1g.BUJ3sK/index` |
| Wires/carries | 64 Wires and 63 carries byte-identical to the canonical reference |
| plan | 52,632 B, SHA-256 `de1121d41da054da242630a90d739a6a1e0dac8d030c9276b80803ca2b3e918d` |
| no row spool | `forbidden-row-spools.txt = 0`; no `rows.*`, `sideband.*`, `*.transport`, `*.runs` |
| jobs | `RANGE_NATIVE_EXEC_MUX ... expanded_jobs=278` for both fresh runs; one-group recovery expands 3 |

## Measured runs

`time.txt` is `/usr/bin/time`; `run.log` has per-stage child CPU/wall and block
I/O; `phases.json`/`samples.jsonl.gz` give the 0.5 s process-tree samples.
The selected non-fair queue is the exact code in the checkpoint commit.  These
are shared-host measurements, not a quiet-machine benchmark claim.

| configuration | whole wall / CPU | final wall | final child CPU | sampled final avg cores | sampled tree RSS |
|---|---:|---:|---:|---:|---:|
| accepted prior `workqueue-1gb/sliding16` | 591.77 s / 6045.12 s | 203.752 s | 2313.530 s | 10.04 | 66,261,040 KiB |
| this checkpoint, sliding16 | **582.31 s / 5863.86 s** | 204.391 s | **2212.089 s** | 9.60 | 68,510,336 KiB |
| accepted prior `workqueue-1gb/all64` | 583.64 s / 6002.94 s | 196.364 s | 2305.010 s | 10.47 | 67,232,528 KiB |
| this checkpoint, all64 | 578.90 s / 5988.67 s | 199.059 s | 2241.023 s | 9.98 | 69,291,016 KiB |

The whole-run improvement is small and partly phase/queue variance; the final
stage did **not** reach the direct backend wall time and the all-64 final is
slower than the prior token checkpoint.  The exact result is a lower-CPU
checkpoint, not a claim that the global scheduler shape succeeded.

### Wires accounting (same algorithm as workqueue checkpoint)

`logs/wire-all.stderr` records the actual queue waits.  For the selected
sliding16 run:

```
jobs=278 lanes=16 ring=32 rows=1000000665
worker_expand_wall_sum=1516.747607
worker_slot_wait_wall_sum=87.500942
consumer_wait_ready_wall=74.556328
consumer_scan_wall=29.530514
wall_s=104.089167
```

The all64 run's corresponding Wires queue wall is 106.982402 s; its expansion
wait sum is 94.465228 s and scan is 29.331209 s.  These are run-condition
measurements, not a Wires parallelism change: the Wires source was unchanged
in this checkpoint.  The serial ordered consumer/scan remains and is in the
removal list for the independent-range design.

## Repeated-run and falsified variants

`../global-queue-experiments/` keeps compact evidence for:

* unrestricted out-of-order deliveries plus a Rust reorder map: exact, but
  final wall 207.504 s (sliding) / 215.405 s (all64), so rejected;
* direct per-chunk streaming without one-job batching: exact on a completed
  run, but final wall 222.801 s and CPU 2269.994 s, so reverted;
* a fair scan cursor that gave all 64 groups simultaneous contexts: exact,
  final wall 199.323 s, but sampled final tree RSS rose to 116,757,232 KiB and
  the whole run was 582.71 s.  Reverted; 64 live contexts did not buy wall
  time.

One later repeat under heavier host load reached 603.71 s overall (final
210.590 s / 2328.035 CPU-s) while remaining exact.  That variance is why this
checkpoint makes only narrow claims: correctness, bounded private lifecycle,
and the measured CPU/wall tables above.
