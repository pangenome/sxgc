# Item 3: construct PFP vocab in storage order (opt-in)

`xsa build --pfp ... --vocab=buckets` passed the 100 MB byte gate. **Keep the default gather:** on this resident, contended fixture the new vocab stage took **1.093 s vs 0.468 s**. The change is for the off-core regime, which this run does not time. Implementation `ef5324ea` on `vocab-wip`, base `9f817eb1`. No product format, naming, rank/lift, rows or finish change.

## What the old stage actually does

Line references here are to **base** `xsa/runtime/pfp/parse.cpp` (P) and `io.hpp:113–116` (`Phrase`, three LE u64s). The [audit's 13.1× scenario](../audit-A-naming.md) has `M≈41.68B` occurrences, `K≈27.02B` types; these are projections, **not** the counts for the timed 100 GB run.

| Structure | Storage order vs access order | Pile exposure |
|---|---|---|
| `phrases.ref` | P:164–169 first scans lexical `ref[id]` in order. P:175–178 then reads `id=parse[j]`, probes `ref[id]` on **every** occurrence, using start and stride (not necessarily loading count), and advances `pos` even on non-heads. `parse[j]` itself is linear. | Second pass: `M` generally unordered/repeating lookups, not a permutation of `M` distinct records or `M` faults. `24K≈648.47 GB`, ~158.3M pages. |
| `vocab` offsets | P:164–170 emits `at[0..K]` sequentially, including sentinel. P:173–177 reads `at[id],at[id+1]` only on `p==pos`. The two offsets in a pair are adjacent; the **sequence of pairs** is generally not lexical. | `K` pair probes, `8(K+1)≈216.16 GB`, ~52.8M pages. |
| `vocab` payload | P:172,175–179,138–149 copies each head to `dst+at[id]` in representative **text** order. Each finite word is contiguous; the `K` starts form a permutation of the lexical slots. | `D≈1.32922 TB`, ~324.5M payload pages; logical starts are not dirty admissions/writebacks. |

RAW is **not** the random access: positive occurrence strides give increasing representative starts. Nonterminal words overlap by eight bytes, with seam revisits served from the two hot pages. On a page miss P:144–146 rejects a backward fill; pages wholly between requests can be skipped. `PFP_VOCAB_GATHER pages=23775499` counted forward RAW fills at 100 GB. [14,787.717 s](../../../../MACHINE_LAW.md) is the **whole vocab child stage**, including scatter, metadata and `fdatasync`, not a random RAW timing. The three findings stand with these qualifiers; nothing identifies physical misses per component.

## Why two axes

Sorting `(slot,source)` pairs costs **216–324 GB per generation** at 8–12 B × `K` (8 B would require compression/implicit coordinates; neither coordinate fits a u32 in this model). The refs *already* have slot order. Producing pairs from the tape still needs a join: keeping a 648 GB table resident is not a plan at 60 or 380 GiB. Range-sorting `(id,ordinal)` for such a join would spool `16M≈667 GB` before restoring text order. Producing pairs from lexical refs instead removes the `M` lookups, but walking those pairs in target order merely moves the off-core gather to RAW, up to `K` scattered word starts. Choose a larger spool that carries **payload** rather than a cheaper spool that promises only one sequential side.

* `vocab_buckets.hpp:50–67`: scan refs **once** in lexical order, emit exact offsets and append `(source,stride,payload_target)` to the source-range spool. Width is owned stride; add W only when `source+stride != N`, even if the overlap reaches EOF. One request per type. **No `ref[parse[j]]` join, no `at[id]` reread, no occurrence tape scan in the writer** (the launcher's journal hashes are unchanged).
* Lines 69–96: read each source spool once and sort in RAM by start. Unique starts in a contiguous RAW interval of `floor(B/24)` bytes imply at most `B` bytes of requests regardless of density. Visit those intervals in increasing order using the existing forward `PositionGather`. Append `(offset_in_target_range,length,bytes)` to buffered destination spools. Split at **byte** range boundaries; a multi-window word uses a 64 KiB transfer buffer, not word-sized RAM.
* Lines 97–110: read each target spool once into its resident tile; only this RAM tile gets scattered. Emit the tile to the next output bytes and discard it; `fdatasync` before success. Prefix sums assign disjoint, gapless target intervals; sorting permutes complete requests and splitting preserves those intervals. No final writable vocab mapping.

`B=5*floor(grant/8)` bounds the largest sort or assembly (not both at once). Opened streams have explicit buffers, up to 1 MiB each, at most a quarter-grant total. Space is reserved for fixed controls and per-stream state. IO is forward **per stream**, not a promise of contiguous physical extents across files. This is one partition generation on each axis: it **refuses** if stream state or conservative fd fanout cannot fit; it does not silently allocate an unbounded directory or fall back to random IO. At 60 GiB in this Pile scenario: `B=40.27 GB`, 781 possible source ranges, 34 actual target ranges (38 by the conservative `N+8K` precheck), ~835 fd soft limit including headroom. At very small grants a multigeneration partition would be needed. Buffers/tiles are a workspace budget, not an RSS cap on filesystem cache.

**Input contract:** the flagged writer consumes refs from a fresh or digest-verified parse. It checks column geometry, source/overlap bounds, `sum(count)=M`, `sum(stride*count)=N`, one terminal, ordered disjoint owned representative extents, fragment bounds and target byte totals. It does not independently verify the ID→stride consistency of an arbitrary hand-edited `parse.u64`: the direct helper is not a tape validator. The public journal still binds raw, refs and tape; switching writers reruns vocab, same-mode resume can adopt, and legacy default receipts are unmodified.

## Traffic and crossover (model, not benchmark)

| Operation | Logical Pile bytes |
|---|---:|
| Read lexical refs, visit RAW, write final header + payload | 0.64847 TB + ≤1.31 TB + 1.54537 TB |
| Source request spools | `24K = 0.64847 TB` written **and** read |
| Target byte spools | `D + 16F ≈ 1.76153 TB` written **and** read; `K ≤ F ≤ K + target_ranges − 1` |
| Total through these streams | **~8.324 TB** at full RAW coverage; ~4.82 TB of this is scratch traffic |

Budget space, not just time: requests are unlinked/closed as their ranges are consumed; destination spools are closed as tiles are drained. Conservative capacity for both complete spool generations **plus preallocated vocab** is ~3.96 TB, excluding banked columns/RAW, FS overhead and other stages. Outputs are journaled, intermediate spools are not. The algorithm still does CPU sorting and RAM permutation, and page-cache/writeback can change actual device traffic.

The current random-addressable set (refs + offset header + payload) is ~2.194 TB, ~1.675 bytes per RAW byte at the 100 GB density. A cache allowance `C` no longer fits that *whole* set above `N≈C/1.675` (~38 GB for 60 GiB); this is a capacity warning, not a measured hit-rate cliff. At 100 MB the set is just 203 MB and extra sorting/spooling loses. Linear extrapolation of the **old whole-stage** 100 GB time gives ~193,719 s / 53.8 h at Pile. For the new arm to beat that scenario, `8.324 TB / sustained aggregate BW + sort/copy/sync overhead` must be less than 53.8 h: **43 MB/s** if overhead were zero, or e.g. **4.62 h of transfers at 500 MB/s** with the remaining time for CPU and other costs. This is a falsifiable crossover condition, not a claim of 500 MB/s, a measured speedup, or 0.6 ms for every lookup.

## Gate and reproduction

[100m.log](100m.log) records native arm markers, launcher times, identities, direct `cmp` result, tests and a complete member comparison. Fresh scratch per arm, default then buckets, same clean release, 4 CPUs (52–55), `-j 4 -m 2G --consumers 4`, no cache manipulation. The machine was concurrently running a large build **outside this lane**; neither cache state nor device time was isolated. Single observations, not a clean timing series. Vocab-stage wall includes child work and final sync, not journal hashing or full build wall.

| 100,000,503 B pin input | Shipped | Buckets |
|---|---:|---:|
| Vocab wall | 0.468 s | 1.093 s (+0.625 s; 2.34× time) |
| RAW page fills / source bytes | 24,374 / 99,832,567 | identical |
| Vocab bytes / direct comparison | 138,465,988 | equal |
| Requests / tagged payload spool (write once, read once) | — | 64,547,208 / 159,981,716 B |

Both SHA-256s: vocab `4c1799b57441ca9e9c81a7375238d7caeabee9ed26a1d6e79e4a2411630abb19`; container `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` **exactly the committed pin**. Every member, directory and other container byte compared equal, including m5 (`48d4156c19ba66969b5b7524192315a72875b361fa7f6214a0dc4f0ee544128c`). Parse and rank output sizes/digests also match in the two journals. The public 2 GiB run used two source ranges and **one** target range. A separate synthetic 4 MiB workspace test forces three target ranges, a giant split word, repeated IDs, short strides, a nonterminal overlap reaching EOF, terminal bytes, and malformed geometry refusal.

Reproduce from the worktree root, with private scratch and only the named input:

```bash
taskset -c 52-55 env BUILD_JOBS=4 cargo build --manifest-path xsa/Cargo.toml --release --locked --offline -j 4 --bin xsa
D=$(mktemp -d /tmp/item3-vocab.XXXXXX); exe=$PWD/xsa/target/release/xsa
src=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs
for mode in gather buckets; do
  mkdir -p "$D/$mode/scratch"; arm=(); [[ $mode != buckets ]] || arm=(--vocab=buckets)
  taskset -c 52-55 "$exe" build --pfp "$src/raw" --docs-map "$src/map" -m 2G -j 4 --consumers 4 \
    -v -T "$D/$mode/scratch" -o "$D/$mode/index" "${arm[@]}" >"$D/$mode/log" 2>&1 || exit 1
done
taskset -c 52-55 cmp "$D/gather"/scratch/.xsa-pfp-*/columns/vocab "$D/buckets"/scratch/.xsa-pfp-*/columns/vocab
taskset -c 52-55 python3 -B gates/receipts/machine-law/vocab-buckets/member_gate.py "$D/gather/index" "$D/buckets/index"
taskset -c 52-55 python3 -B xsa/tests/build_pfp.py "$exe"
taskset -c 52-55 python3 -B xsa/tests/test_durable_piece.py
# PFP_PARSE is the pfp_parse in this release's native bundle.
taskset -c 52-55 python3 -B xsa/tests/pfp_vocab_buckets.py "$PFP_PARSE"
```

No larger corpus was run. Before considering promotion, measure a nonresident rung in isolation, with a scratch-space preflight, effective cache allowance, spool IO and CPU sort time recorded separately.
