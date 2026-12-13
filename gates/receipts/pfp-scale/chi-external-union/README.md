# Exact sorted-fragment chi union: external runs

## Scope and policy

`xsa/runtime/bit6/xsa_finish.cpp` now has an external variant of the exact
sorted-fragment union. It does not change m5 or any other public format.

The production selection policy is intentionally unchanged in this slice:

* when shard position bytes fit the grant, the existing whole-shard sorted
  union remains the automatic path (the 10 GB geometry is byte-for-byte the
  old code path);
* `XSA_CHI_UNION_CHUNK_VALUES=N` (positive decimal, power of two not required)
  forces sorted external runs of at most N raw positions;
* `XSA_FINISH_CHI_SORTED_UNION=1` uses the external path when the shards do not
  fit the grant, instead of trying to hold every shard vector in RAM;
* `XSA_FINISH_CHI_SORTED_UNION=0` and the presence of `XSA_FINISH_CHI_BUCKETS`
  still select the legacy paths, exactly as before.

Unconditional automatic selection of external runs when raw bytes exceed the
grant is **not** enabled: 100 GB/Pile speed against the bucket fallback is not
measured yet. The `XSA_CHI_UNION_EXTERNAL selected=0 reason=auto_policy_unchanged`
line says so explicitly rather than silently choosing a new shape.

## Implementation shape

* each shard is partitioned into raw chunks of at most `CHUNK_VALUES`
  positions; chunks are work items, so one large shard still sorts in parallel;
* each chunk is sorted and deduplicated in RAM and written to an unlinked
  `chi_temp` file. The run directory keeps `{fd, count, first, last}` and is
  destroyed/closed by RAII;
* range workers binary-search each run with 8-byte `pread`s for `[lo,hi)`, then
  read only that slice. A sequential-read guard rejects reads outside the
  slice; the merge also requires `sum(data_values) == sum(run_values)`, so a
  full-file reread per range fails the build;
* each range keeps a bounded shared read arena and the existing ordered
  replay-part machinery. The encoder sees increasing distinct positions;
* default `CHUNK_VALUES` comes from `usable(grant)/(16*workers)` (7/8 system
  RAM/4 when no grant), clamped to `[4096, 2^26]`, with at most 8 generation
  workers. Range buffers are bounded separately from the grant.

## Exact gates

`xsa_finish --selftest-witness-batch` (bundled binary):

```
CHI_BUCKET_M5_SELFTEST_PASS ... external_cases=20
WITNESS_BATCH_SELFTEST_PASS ...
```

Every combination `chunk in {1,2,3,7,1024} x ranges in {1,2,64,256}` over
fragments `fa={5,1,5,9,0,9,5}`, `fb={1,7,7,100}` matches the bitmap reference
and the whole-shard sorted union m5 bytes, has the same values, is strictly
increasing, and has the same overlap count.

Packaged 100 MB tests with `XSA_CHI_UNION_CHUNK_VALUES=1024
XSA_CHI_UNION_RANGES=64`:

```
build_pfp_range_summaries.py <xsa> -> PASS ...
  sha256=ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
  bytes=91598584
build_pfp.py <xsa> -> build --pfp: query, document boundaries,
  deterministic bytes, error cleanup and resume adoption passed
```

Direct assembly at 100 MB, chunk=1024, raw=29,716,347 positions
(237,730,776 B), all canonical `ee8d83...a9c`:

| ranges | wall s | xsa_finish peak RSS KiB | generation s | merge s | probes |
|---:|---:|---:|---:|---:|---:|
| 1 | 66.32 | 19,284 | 1.689 | 61.859 | 0 |
| 2 | 36.53 | 21,340 | 1.788 | 31.988 | 580,350 |
| 64 | 6.57 | 146,264 | 1.749 | 2.213 | 34,238,265 |
| 256 | 7.78 | 606,828 | 1.857 | 3.157 | 138,486,462 |

The 1- and 2-range rows are the expected serial-merge limit (the user forced
the fanout); auto remains 64. The 256-range RSS is per-range run metadata:
64 ranges x 29k runs. With the default derived chunk (123 runs at a 32 MiB
grant) the same assembly had 37,712 KiB peak RSS, 0.440 s generation and
0.159 s merge; the legacy bitmap control was 27,480 KiB and a similar wall
(2.69 s vs 2.58 s). This is why the default must be geometry-derived: tiny
forced chunks are a correctness control, not the intended production shape.

## Synthetic repeated-shard RSS check

The four 100 MB group/chi sets were reused, but shard 0's chi file was
concatenated four times. The union and canonical container stay identical;
raw grows to 68,622,348 positions (548,978,784 B), with 38,906,001 duplicate
positions across chunk/shard boundaries.

| external shape | runs | wall s | peak RSS KiB | run bytes |
|---|---:|---:|---:|---:|
| default (grant 32 MiB, chunk=245,760) | 282 | 3.23 | 33,616 | 548,978,784 |
| forced chunk=1024, ranges=64 | 67,016 | 12.95 | 365,196 | 548,978,784 |

The default-derived shape's RSS does not scale with raw position bytes. The
forced tiny-chunk shape grows with run-directory/per-range metadata and probe
traffic; that is the expected cost of forcing 67k runs and is reported, not
hidden.

## Remaining limits

* external I/O is one raw-position write plus one raw-position read, plus
  binary-search probe preads (about 1.15 probe values per raw value at
  chunk=1024/ranges=64; the data itself is read exactly once by the
  `data_values == run_values` gate);
* one fd per run is retained. `RLIMIT_NOFILE` is raised when possible; an
  unreasonable forced chunk (chunk=1 on the 100 MB fixture) is refused with a
  named fd/chunk message rather than silently falling back;
* per-range cursor/heap metadata is O(ranges x runs). Default chunk geometry
  keeps that small; forced tiny chunks can make it large (the r=256 row);
* the production auto switch for raw-bytes-over-grant remains an integration
  decision for the parent. The forced external path is exact and bounded by
  construction; it has not been timed at 100 GB or Pile scale.

## Parent integration: automatic external selection

After the worker commit, automatic selection was changed to use the external
path whenever raw shard bytes exceed the grant, instead of silently returning
to the legacy random bitmap. `XSA_FINISH_CHI_SORTED_UNION=0` and
`XSA_FINISH_CHI_BUCKETS` remain legacy A/B controls; `XSA_CHI_UNION_CHUNK_VALUES`
still forces external runs.

An exact direct assembly of canonical 100 MB with `--grant 1048576` forced
raw bytes over the grant. It selected `auto_raw_exceeds_grant`, built 3,630
runs at 8,192 values, used 31,544 KiB peak RSS, preserved the read-once
invariant, and produced

```
ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
```

The automatic external plan is therefore the production default for the
Pile-scale shape; the forced control remains available for A/B. Timing at
10 GB/100 GB/Pile is still unmeasured and no pace claim is made.
