# Item 4: assign ranks in source order, place them by destination block

`XSA_PFP_LIFT_BUCKETS=1` is opt-in (`a90982cf`). Unset selects the shipped `Scatter`. This changes only the inverse sink of a recursive ID lift, not direct ranking, row emission or any published format. Use fresh scratch for a comparison: an adopted rank checkpoint can skip the lift altogether.

## What may be reordered?

At base `9f817eb1`, `xsa/runtime/pfp/lift.cpp:39–61` reads Q in occurrence order, prefix-summing each word's positive stride. Its occurrence interval is `[start,start+stride)` in P. A supplied upper rank selects the slot for `start` and the predecessor's link to its successor; the checks ensure distinct upper ranks and exact coverage of P. Lines 63–81 enumerate each distinct `(word,offset)` with `0 <= offset < stride` and compare its finite numeric ID suffix, including overlap except at END. Lines 159–181 route them by first ID, 213–218 sort slices, 224–240 merge within each range and carry one `rank` across ranges. Equal first IDs stay in one range.

**Both stores matter.** A singleton key visits every occurrence of that word in upper-rank order and does `out.set(rows[r].start+off, ++rank)` (line 90). For equal keys, lines 92–104 heap-merge the occurrence lists by increasing continuation rank, checking strict increase; line 101 does `out.set(row.start+t.at.off, ++rank)`. Rank starts at zero (line 183); it is one-based and *defined by the visit order*. Sorting the targets **before incrementing** would assign different values. The new sink is downstream of both increments; there is no second numbering pass.

**Invariant:** the kth occurrence yield is a pair `(start+off,k)`. The occurrence intervals partition `[0,L)` (`L=c.n` lower ID symbols); all offsets of each interval are yielded exactly once. Targets are thus a permutation with no last-writer-wins dependency. Permute the **already assigned pairs** in any order and the final u64 at each ordinal is unchanged. Range-mass checks and final `rank==L` are retained. On the bucket path each block also checks exact record count, offset bounds, distinct target slots and nonzero in-range ranks.

The shared lower tape (lines 141–158) made one sequential preload of **input P only**, when admitted. It did not change either induction order or inverse-write order. The [1 GB historical trace](../pfp-scale/lift-expand/README.md) measured a median consecutive destination jump of 14,568 pages (59.7 MB). The baseline `pages.hpp::Scatter` has one owner: a complete slab scatters in RAM and flushes in page order; an incomplete direct-mapped slab reads/flushes on collisions. An address change is **not** a measured device fault.

## Price the alternatives

Outer P2→P1 census from [audit C](audit-C-lift-rows.md), scaled from the 100 GB head: `L ≈ 41.609 B`, `D ≈ 40.210 B` owned dictionary offsets. Decimal GB/TB, 4 KiB pages. `8L = 332.87 GB` of output, `P=ceil(L/512) ≈ 81.27 M` pages. No Pile workload, IOPS or speedup was measured here.

| Candidate | Logical cost at Pile |
|---|---|
| Sort `(target,rank)` then scan | At 8–12 B/record the spool costs **332.87–499.31 GB**. Both global integers need 36 bits: 8 B requires some implicit bits, 9 B is a tightly packed explicit pair, two plain u64s cost 665.74 GB. External sort: append spool, read + write sorted runs, read runs in final merge and write the inverse: `4 × spool + 8L` = 1.66–2.33 TB even without intermediate merges. Each further full merge pass adds 0.67–1.00 TB. Forming sorted runs directly during induction (no separate unsorted spool) saves one spool round trip. Comparison sort is on the order of `L log2 L` = 1.47 trillion comparisons. |
| Walk destination pages without an index | Finding hits by replaying the original order costs `P × L ≈ 3.38e18` visits. A page→placements index needs one record per hit (page implicit, 9-bit local position + 36-bit rank: ≥6 whole bytes, 250 GB, or 333 GB at 8 B). One u64 append cursor per page is another 650 MB; one 4 KiB append buffer per page costs 333 GB. Fixed page extents can omit the start-offset directory; the right granularity matters. |
| Resident page LRU | One full inverse takes 333 GB before metadata. Under audit C's 380 GiB scenario the inverse allowance covers only ~28.9 M/81.3 M pages (~36%). LRU buys locality only for pages revisited before eviction. With one cold page per placement it must reload/RMW and dirty-evict (~341 TB logical read+write upper envelope), or spill pending `(target,rank)` and reunite them later, which reduces to the spool/join. No miss rate follows from the median jump. A complete shipped slab writes only `8L` bytes to the file, with no reloads. |

**Choice: coarsen the index and use the inverse itself as its temporary spool.** `xsa/runtime/pfp/lift_buckets.hpp`: at most `2^20` targets/block; a record is `(rank << 20) | local_offset`, exact under the existing `L < 2^43` check. No global target compression assumption: the bucket's start supplies its high bits. A block of `len` targets receives exactly `len` u64 records, so its bucket fits in the *same* `8*len` file extent as the final inverse. One fd, no comparison sort, no extra scratch beyond the existing postings and inverse (`16D+8L` ≈ 976.23 GB). This avoids the separate sort spool, merge work and intermediate sort passes; it is not necessarily cheaper in wall time than a fully resident direct scatter.

The writer appends in batches to each extent (not a single sequential disk head). Finish flushes tails, visits blocks in ascending order, reads each block into bounded buffers, scatters its ranks into a zeroed dense block in RAM, then overwrites that same file extent in one sequential write. No record in a future block is overwritten. Cost: `8L` write + `8L` read + `8L` write = **998.62 GB**, exclusive of unchanged input/offsets. At the projected 380 GiB grant: ~39,682 buckets; 64 KiB per append buffer, 8 B cursor/bucket, 8 MiB dense block = **2.61 GB** total, charged against, not in addition to, the original inverse allowance. ~5.08 M batch appends and ~39.7k block reads + as many output writes; 41.6 B buffer insertions and 41.6 B dense RAM placements still occur. Oversized bucket directories are explicitly refused if even one cursor and record per bucket cannot fit. The original reserved allowance, slots, input-cache decision and wave plan are left unchanged for matched comparisons.

A bandwidth-only *scenario*: 999 GB at a sustained 1 GB/s for these three streams would take ~999 s (333 s at 3 GB/s) for **destination traffic alone**. Real rates differ between interleaved appends and forward draining, kernel caching, serial list/heap work and lower-tape cache misses still matter. Neither this division nor multiplying 41.6 B by the law's cold-page latency predicts a Pile expand wall.

## Gates and measurements — 100 MB only, all walls contended

Release `a90982cfd597aa440ce6f12c8e8921fb518eba98` (clean), bundle `4805a09b7647a5cd76fdc94e11991c450fda78a65d6efcdaf18f0b03813af1c4`. All builds/tests pinned to CPUs 56–59; four build/sort workers maximum. A separate 100 GB build was active. No 1 GB (or larger) fixture run, no cache drops, no isolated or disk-cold timing claim.

* Two fresh public `build --pfp` runs of `real-v10-map100-S4bZm0/inputs` (100,000,503 raw bytes), `-j 4 -m 128M --consumers 4`, buckets off/on. The deliberately small grant forces `PFP_CENSUS level=1 ... descend=1`; a larger grant could silently skip the tested path. Both emitted 3,170,531 ranks from 3,162,140 owned offsets and 3,358 shared groups. Both published files passed `cmp` against `ladder/sh4.sxi2` and the **exact** 91,598,584-byte SHA-256 `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`. All ten member extents compared equal individually, including m5 (13,679,143 bytes; `48d4156c19ba66969b5b7524192315a72875b361fa7f6214a0dc4f0ee544128c`). Public build's single lift expand/finish/total seconds: off `.131/.024/.555`, on `.123/.021/.530`.
* Full retained `columns/` directories were byte-compared: `parse.u64`, `phrases.ref`, `histogram`, `inverse`, `vocab`. **Not just container equality**: compared both lifts' full 25,364,248-byte inverse column to a third produced by the shipped `pfp_lift` (`802770ec…` binary); SHA-256 `afc938c0a1e96a62a2a6159fa119546a919b3042f8820847c207890bc9cafe67` in every arm. All 16 direct timed outputs below passed `cmp` against that shipped file. The extended `pfp_lift.py` additionally compares to independent direct suffix ranks on synthetic inputs, with continuation ties, wide IDs, tighter grants, multi-bucket/partial last block, and the exact original scratch cap. `build_pfp.py` (opt-in env) passed; `test_durable_piece.py` passed 5/5.

**Repeated direct lift of the same 100 MB parse.** Only change within each pair: sink env `0/1`. Warm inputs, four alternating pairs (`AB BA AB BA`), same binary, same grant, same wave geometry, no container stages in these timings. `expand` includes serial slice merge, grouping, rank assignment and sink inserts; `finish` includes the complete bucket drain (or the shipped slab flush). Seconds; medians per column, total covers the entire lift, not the build.

| grant / sink | expand (all four) | median expand | median finish | median expand+finish | median total |
|---|---|---:|---:|---:|---:|
| 128 MiB / shipped path | .128, .128, .150, .126 | .128 | .024 | .154 | .500 |
| 128 MiB / buckets | .102, .102, .106, .098 | .102 | .013 | .115 | .450 |
| 64 MiB / shipped path | 1.851, 1.985, 1.970, 1.859 | 1.915 | .013 | 1.928 | 3.081 |
| 64 MiB / buckets | .495, .530, .522, .505 | .514 | .015 | .529 | 1.594 |

At 128 MiB: P resident, default inverse slab complete (6,193 pages), 9 ranges / 3 waves. At 64 MiB: input caches nonresident (no preload), slab 5,019 / 6,193 pages, 31 ranges / 8 waves. Both bucket arms report 4 buckets × up to 1,048,576 ordinals, batch 8,192 u64s, 8,650,784 bytes total sink arrays. The 64 MiB case shows why to target *incomplete* slabs: the improvement persists after including finish. Neither number is a Pile wall estimate.

A separate counter run per arm took `/proc/self/io` deltas in a parent immediately around waiting for its single lift child (includes the child's counters, loader, logs and a small probe overhead). Below are **whole-stage logical** counters, not physical IOPS. On 64 MiB the high remaining read volume is consistent with unchanged input-cache misses. All four runs had `read_bytes=0` and `write_bytes=75,968,512` in this warm kernel cache; reductions in logical traffic did not mean the same reduction in device writes.

| grant / off→on | rchar GB | wchar GB | write calls |
|---|---:|---:|---:|
| 128 MiB | .080 → .105 | .076 → .101 | 55,630 → 49,830 |
| 64 MiB | 10.581 → 8.894 | 1.763 → .101 | 467,575 → 49,878 |

### Reproduce without a scale run

Run the following shell pinned with `taskset -c 56-59`. Use a fresh private `G` per run; `D` denotes the 100 MB fixture directory above. `C` is the candidate bundle directory. No whole-build reuse for A/B.

```sh
BUILD_JOBS=4 cargo build --release --offline --locked -j 4 --manifest-path xsa/Cargo.toml
X=$PWD/xsa/target/release/xsa
for arm in 0 1; do
  mkdir "$G/scratch$arm"
  XSA_PFP_LIFT_BUCKETS=$arm "$X" build --pfp "$D/raw" --docs-map "$D/map" \
    -T "$G/scratch$arm" -o "$G/index$arm" -m 128M -j 4 --consumers 4 -v 2>"$G/index$arm.log" || exit 1
done
cmp "$G/index0" "$G/index1" && sha256sum "$G/index1"
diff -qr "$G"/scratch0/.xsa-pfp-*/columns "$G"/scratch1/.xsa-pfp-*/columns
python3 -BE xsa/tests/pfp_lift.py "$C"
XSA_PFP_LIFT_BUCKETS=1 python3 -BE xsa/tests/build_pfp.py "$X"
python3 -BE xsa/tests/test_durable_piece.py
# Direct lift with the same upper inverse, not a container run at a new grant:
mkdir "$G/q"
P=$(echo "$G"/scratch0/.xsa-pfp-*/columns/parse.u64)
"$C/pfp_parse" ids "$P" "$G/q" 4 2147483648 2147483648
"$C/stream_rank" inverse "$G/q/parse.u64" "$G/q/inverse" 4 2147483648
for mb in 128 64; do for arm in 0 1; do
  XSA_PFP_LIFT_BUCKETS=$arm "$C/pfp_lift" "$P" "$G/q" "$G/inv-$mb-$arm" 4 "$((mb<<20))" 268435456 || exit 1
  cmp "$G/inv-$mb-$arm" "$G"/scratch0/.xsa-pfp-*/columns/inverse || exit 1
done; done
```

No default change. Next gate when the box is available: compare the complete 1 GB inverse, then collect actual append throughput, lower-cache misses and physical traffic at a nonresident grant before a scale decision.
