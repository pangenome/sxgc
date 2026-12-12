# Typed lexical segments: depth-first drain

The scheduler on `b2b4eb7b` splits one bin at a time. It closes its ordered
children, retires the source's last part, and pushes the children in reverse
on a heap worklist. The next pop is the least occupied digit. End-of-word
(nonterminal, then terminal) precedes payload digits in unsigned byte order;
each child is a contiguous lexical interval. Within an interval the original
stable routing, exact/singleton drain or bounded sort determines the rows.
Induction on splits therefore gives the same ordered intervals, rows and
head/lookup flags without parking all leaves in a generation manifest.

## Canonical 100,000,503-byte RAW

At the unchanged **16 MiB** target the name-stage high-water fell **1,006 →
319** (68.3%). Of 198 root digits, two required a second part: 200 root
paths. At the DFS peak, 192 pending siblings held 193 paths, one source part
was still being read, and 125 children held 125 paths. There was no other
generation of parked jobs. The 100,000,000-byte prefix also peaked at 319
(previously 1,006). `segments.stats` is unchanged.

A direct same-box, pinned, **contended**, single comparison on the canonical
scan (with `NameRefs`, `--vm-bytes 1073741824`): base `97e9a638` 6.30 s,
DFS 6.08 s. Both made 9 partitions, sorted 956 leaves, had zero exact runs,
and wrote 1,015 segments. This is not a speedup claim. `cmp` passed for the
entire `named.tt` (SHA-256 `4da2a4276570b92c012041d2e9ac67fa39f77ab9e2a8357e4ad87bee8db0a956`)
and `phrases.ref`, including in the 64/256 MiB trials below. The published
product gate used the normal 16 MiB target throughout.

## What is bounded

Write `L` for the part/leaf target, `S` for private serialized bytes, `F` for
fanout (at most 258), and `D` for the number of nested splits (root counts
as one). During a split, at most `(D−1)(F−1)` logical sibling bins are pending,
plus the current source and up to `F` children. This bounds logical bins, not
physical paths. Apart from the single partly consumed source part, live
records are disjoint. Any two consecutive next-fit parts of a stream total
more than `L`, so a conservative physical bound is `2S/L + O(D × F) + 1`,
not a corpus-independent inode ceiling. The breadth-first term from unrelated
subtrees is gone. The root still serializes *every* record before it can drain.

| L (MiB) | 100 MB root / DFS peak (measured) | Name max RSS (KiB) | 10 GB modeled root | 1.31 TB modeled root |
|---:|---:|---:|---:|---:|
| 16 | 200 / 319 | 17,160 | 1,322 | 154,925–154,949 |
| 64 | 198 / 198 | 53,248 | 450 | 38,811–38,813 |
| 256 | 198 / 198 | 53,248 | 248 | 9,788 |

**Model, not measurements at those scales:** scale each observed root digit's
serialized byte count `s_i` by `a = target_raw_bytes / 100000503`; keep the
observed 198 digits, record mix and maximum serialized record `R = 2795`.
Here `sum(s_i) = 198286956`. Since each nontail part exceeds `L−R` bytes,
`sum ceil(a s_i/L)` to `sum ceil(a s_i/(L−R))` brackets root paths under
those assumptions. It does not predict the DFS total peak; that also needs
the actual prefix tree and partially filled tails. GB/TB here are decimal.
No 10 GB or TB rung was accessed. The previously reported 10 GB refusal at
262,145 is not a new DFS measurement. Denser phrase streams can still hit
the guard on the root alone.

A fanout writer streams through stdio; it does **not** allocate `F × L` RAM.
One leaf sort is resident. The launcher's unchanged VM admission expression
is `32 MiB + L + 5 × min(raw_bytes, UINT32_MAX)`. At 100 MB it gives
550,334,163 / 600,665,811 / 801,992,403 bytes respectively, all within 1 GiB.
At 1.31 TB it requires about 20.047 / 20.094 / 20.281 GiB, within a 32 GiB
VM grant, not a 1 GiB grant. Increasing `L` reduces *multipart* paths, not
occupied digits, and raises possible sort/tile RAM. No grant or target was
changed. The disk preflight still conservatively charges the old manifests;
100 MB at the normal target needed 3,219,902,540 bytes against a 3 GiB grant.
A large run still needs its own disk and inode admission.

## Gates

From the linked worktree, all CPU work confined to cores 42–43:

```sh
(cd xsa && taskset -c 42-43 env BUILD_JOBS=4 cargo build --offline --locked --release -j 4)
bundle=$(dirname "$(find xsa/target/release/build -path '*/bundle/typed_tape' -print -quit)")
taskset -c 42-43 python3 -B gates/prototypes/typed-tape/test_typed_tape.py "$bundle/typed_tape" "$bundle/pfp_parse"
taskset -c 42-43 python3 -B xsa/tests/build_pfp_typed.py xsa/target/release/xsa
inputs=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs
taskset -c 42-43 python3 -B xsa/tests/build_pfp_typed_100m.py xsa/target/release/xsa "$inputs" /tmp/segdfs-evidence/100m
```

* Fresh production `pfp_parse` / `typed_tape`: all 7 checkout tests passed.
  The harness now requests at most the available pinned workers (was fixed at
  four, rejected on two cores).
* Product: unchanged small container; four-level, 85-partition fixture matched
  its independently packed stable sorted byte stream, peak **29 ≤ 34**;
  `XSA_TYPED_MAX_LIVE_SEGMENTS=32768` still refused 32,769 and wrote the exact
  `(32768,32768,32769)` stats. Descriptor refusal remained independent.
* 100 MB: undersized grant refused before scan. Both RAWs matched all four
  shipped columns (`parse.u64`, `phrases.ref`, `histogram`, `vocab`). Full
  container 91,598,584 bytes, SHA-256 `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`;
  prefix 91,597,616 bytes, SHA-256 `864d362f4533be89995cf53eec92f005b8bf227bb6acdb868f7385c70b330c54`.
