# 10 GB exact rung — still not a one-day shape

Date: 2026-12-13 UTC. Input:
`/mnt/nvme2n1/erikg/TAPEREADER/sandbox/packed-10g-l2-b1-t4-r1-GWrxev/in/corpus`
with `/mnt/nvme2n1/erikg/pilemap100`.

## Full build (pre-sorted-union assembly)

Command:

```
xsa build --pfp .../packed-10g-l2-b1-t4-r1-GWrxev/in/corpus \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -j 64 -m 40G --shards 64 --range-summaries -v
```

Identity at launch:

```
git=085ee362b21259dba5312eae3e69b7ed7d4da531 (clean)
source_sha256=0499f5f2cb991579ad9e2018abf4b88b8baed679cb148760367241f6c812af5d
bundle=900c8501aa92763902d17f00cfffd11545847612acfa1f5072db9bd88cd55d82
```

Result:

```
5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7
7,780,454,408 bytes
WALL 2,945.27 s (49.09 min) / MAXRSS 51,664,952 KiB
```

This is **not a one-day pass**. It is slightly slower than the old
`ca070091` K=1 `--consumers 8` rung (2,669 s, different memory geometry and
code path) measured earlier, on a different shared-load window. Neither
number is being used as a quiet-system headline; the stage counts below are
the useful comparison.

## Stage census

```
parse                    45.735 s
vocab                   373.686 s
rows                   1647.042 s
summary-prepass           0.017 s
range contexts+writers  286.940 s  (FOLD_TOTAL schedule_wall)
balanced fold            28.959 s
assemble                356.975 s
total                  2945.27 s
```

`pfp_rows` counters:

```
PFP_ROW_TIME aligned_s=61.737273 count_s=2.806032 plan_s=0.053202
 route_s=287.595390 order_s=441.904104 expand_pipe_s=830.984666
 gather_cpu_s=4884.996154 sort_cpu_s=6458.348255
 key_cmp=75,212,806,943 text_cmp=19,844,101,735 waves=41 tiles=5,746,443
PFP_CHILD_USAGE stage=pfp_rows cpu_s=34126.600592 cores=20.720
PFP_ROW_MARKS lanes=64 marks_bytes_per_lane=40,401,856 total=2,585,718,784
```

At 1 GB the corresponding key/text comparison counts were 5.03 B / 1.10 B;
at 10 GB they are 75.21 B / 19.84 B. Wall component growth is 14.85× for
the total, 15.1× for `expand_pipe_s`, 14.85× for key comparisons, and
18.0× for exact text comparisons. This is why widening/queueing alone
cannot hit one day.

Scratch: 169 GB for the complete build tree, of which the row spools are
`12 * 10,000,000,001 = 120,000,000,012` bytes. `SHARD_MEMORY`
max_shard_kb=25,129,624 and sum=1,602,318,320 KiB; the sum is not physical
memory (shared mappings are counted once per child). Parent max RSS is
51.66 GB in the `-m 40G` row-arena regime.

## Assembly: exact sorted-fragment union

The full build's 356.975 s assembly selected a random-access χ bitmap because
it "fit the grant" (1.25 GB at 10 GB). That is precisely the machine-law
failure: fit in RAM is not storage order. Standalone assembly from the same
validated group/carry/χ files tested two shapes:

| union shape | wall | product |
|---|---:|---|
| immediate bitmap | 356.975 s | exact |
| global range buckets (`XSA_FINISH_CHI_BUCKETS=1`) | 356.46 s | exact |
| **parallel sorted shard fragments + 64-way range merge** | **100.26 s** | exact |

All three produced
`5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`.
The sorted shards are only half of the construction: the merge is
partitioned over 64 position ranges, each independently k-way merging the
same sorted shard runs into a storage-ordered replay part. In the measured
case range populations were 40,768,292..42,348,401 distinct positions, so
the split is balanced without a separate sampling pass. `XSA_CHI_UNION_RANGES`
(default 64, 1..256) controls the fanout.

The sorted-union path is selected when fragment bytes fit the grant; the
forced-residency envs remain as A/B controls. The same assembly path is
exact at 100 MB and 1 GB; the `--selftest-witness-batch` duplicate case is
exact as well. **At Pile scale the current whole-shard RAM sort does not fit
the grant and must become a chunked external-run merge; that work is not
being claimed here.** The 100.26 s assembly is nevertheless the component
that the full 10 GB rerun will use; the 49.09 min full build above still
contains the old 356.975 s assembly.

## Verdict

- Canonical 10 GB bytes: **pass**.
- Final all-in wall with sorted assembly is expected to be roughly 45 min
  under the same conditions; a fresh full run on the final commit is still
  required before calling the rung green.
- No 100 GB launch is justified yet. The old-order row path has
  superlinear comparisons, and vocab/context/assembly also need their own
  bounded, storage-ordered forms. The one-day target is not demonstrated.
