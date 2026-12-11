# Typed tape v1 — contract before implementation

1. `scan` reads RAW once, in storage order, with an eight-byte rolling trigger window. It emits the finite payload **inline** including the eight-byte overlap (no overlap at terminal). No subsequent stage opens RAW. No source offset is needed.
2. Each durable typed stream starts with 8 ASCII bytes `SXGCTT01`, one kind byte (1 scan, 2 named, 3 types), then seven zero bytes. Records are packed, little endian, with **no alignment**: flags at 0 (bit 0 finite; 1 terminal; 2 key extends past 16; 3 representative; 4 lookup/non-head); `phrase_len:u32` at 1; `prefix:u16` at 5 (numeric big-endian first two payload bytes, zero padded); `ordinal:u32` at 7, `block_id:u32` at 11 (low and high halves of the full occurrence ordinal). At 15 follow exactly `phrase_len` bytes. The 16-byte keyword is the first 16 of these bytes, zero padded, not a hash. No extra key, lookup or pointer columns. All byte-PFP records are finite; unclassified scan records have neither role bit. A zero flag ends the stream; then LE `records:u64`, `payload_bytes:u64`, `CRC32:u32` (IEEE CRC over header and serialized records, excluding the terminator/footer). No trailing bytes. Reject lengths above `UINT32_MAX` during the scan with the observed length and cap, not a narrowing cast. Future continuation flag + fragment chain needs a version/reader gate; v1 does not encode it.
3. Fan out by leading byte **before** sorting. Per-child writes only append; cold overflow spools are never admitted as sort buckets. Recursively partition them on successive lexical bytes. EOS before data; for identical payload, nonterminal before terminal. Stable routing preserves ordinal order in exact-key overflow groups, which can drain without a sort. Process bucket descriptors from sequential on-disk manifests, not a corpus-sized task stack.
4. Fit includes record descriptors, not just payload. Sort a fitting leaf once in RAM and concatenate in radix order. No comparison merges. A one-record leaf needs no sort. Count working memory for the largest representable word, not just the mean phrase.
5. Compare the exact keyword, then all remaining bytes and length, then terminal status (shipped identity), finally ordinal; neither a truncated prefix nor a hash establishes equality. Heads assign globally increasing zero-based IDs. Occurrences of a type form an ordinal-ordered run.
6. `types` filters the named stream to one head per type. `vocab` emits the shipped absolute-offset header then finite payload in lexical order; only private forward spools. `tape` projects ordinal/ID from the named scan. Lexical visit order is **not** shipped `parse.u64` order: range-partition on ordinal and fill one dense bounded RAM tile, then append. No disk scatter or second comparison sort.
7. No position-indexed table: block+ordinal identify an occurrence, not a RAW address. Final container row triples (position, LCP, predecessor) and the sequential document-start scan belong downstream; this experiment does not change them.
8. Each stage takes one upstream file and commits one output file plus a receipt. Failed private partitions are not checkpoints. Resume at committed stage boundaries only. The shipped native stages run separately as an oracle, never as prototype stages.

## Result: both shipped files compare equal

The standalone [prototype](../../../gates/prototypes/typed-tape/) passes direct `cmp` on the **100,000,000-byte RAW prefix** of `real-v10-map100-S4bZm0/inputs/raw`. This is *not* the published 100,000,503-byte pin. Shipped oracle: default byte-level `pfp_parse` plus `pfp_parse vocab` compiled from `0a6c0838`. Timed prototype: `56fc1d6e`; `f69ade60` subsequently bounded failure-directory cleanup without changing the native binary. No changes to `xsa`. All runs pinned to CPUs 52–55, native oracle four workers, candidate one. See [stage receipts, provenance, timings and checksums](typed-tape-100000000.json). No container or larger corpus was built.

| Direct comparison | Bytes | SHA-256 (both sides) |
|---|---:|---|
| `vocab`, including header, sentinel offset and every finite payload byte | 138,465,221 | `1463a93ab59443e240330fc802131b1427cf1cfd84de8d884fa4f3f11f6159e9` |
| `parse.u64`, all 3,170,513 LE u64 lexical IDs **in occurrence order** | 25,364,104 | `d54ab4e15d4205d0288c00464906460e588b0e048b3fd5605497eb01282296ed` |

### Why the order is right

A trigger is tested when its eighth byte arrives; do not test offset zero. On a hit, the just-completed word contains the trigger, and those same eight buffered bytes start the next word. Emit the remaining word at EOF, even if the last trigger ended exactly at EOF. This handles strides shorter than W and read-buffer seams. The scanner rejects empty input and all-256 alphabets as does the shipped byte parser. The finite payload reference is **relative and local**: `[record+15, record+15+phrase_len)`, not a pointer back to RAW or a word table. `prefix` is redundant for validation, not the identity. The sort compares actual bytes through 16, then bytes after 16 on a tie; a shorter equal prefix goes first, equivalent to the padded keyword with finite-length refinement, including NULs. An exact byte/length tie still distinguishes terminal from ordinary: the owned strides are respectively `len` and `len−8`. Earliest ordinal is the representative; no text-position test selects it later.

For partitioning at depth `d`, the ordered alphabet is `[ordinary EOS, terminal EOS, byte 0, …, byte 255]`. Seeing one byte child throughout a partition permits skipping the verified common prefix. Children include the *whole* record, not a suffix pointer. Two sequential manifest files replace an in-memory recursion stack: replace each oversized entry by its ordered children while copying unrefined entries in place **in the output sequence**. This preserves lexical intervals by induction. Either depth increases, the word ends, or the group fits. EOS groups cannot subdivide lexically: drain the segments in append order (strictly increasing ordinal), mark the first as head. Thus even a trillion identical records require no resident tie group. No split separates equal words of the same terminal status, so a fitting leaf compares only adjacent records for head marks, and leaf runs concatenate without cross-leaf ID repair. Replaying head flags assigns IDs starting at zero.

| Stage | One upstream → one durable product | Access to private scratch |
|---|---|---|
| `scan` | RAW → `scan.tt` (text order) | No scratch files; 64 KiB `fread` buffer. Counts/checksums RAW as it goes. |
| `name` | `scan.tt` → `named.tt` (canonical lexical stream) | Radix fanout to append-only segments; sequential job files; drain each leaf, then retire. No `seek`, mapped extent, or global comparator over live files. |
| `types` | `named.tt` → `types.tt` | Emit only representative records; no random access, no table by ID. |
| `vocab` | `types.tt` → shipped `vocab` | Accumulate K while appending lengths and payload, **both in identical lexical order**. Drain the lengths, starting offset `8(K+1)`; append the payload spool. No payload/header lookup. |
| `tape` | `named.tt` → shipped `parse.u64` | Tag the implicit ID with the 64-bit ordinal. Route by high ordinal digits (256-way bounded fanout), then install in one dense *RAM* tile. A tile checks slot range, uniqueness and count. Append tiles by ordinal range. A lexical scan alone cannot emit text order (`[1,0]` in text is `[0,1]` lexically); this projection exists for byte compatibility, not as another canonical naming structure. |

`run.py` publishes the finished file by sync+rename, then publishes its JSON receipt by sync+rename and syncs the directory. Inputs are immutable local files; receipts bind executable SHA, leaf target and path/device/inode/size/mtime/ctime of input and output; every native stage reports inline byte counts and whole-file CRCs. Typed inputs additionally verify footer counts, CRC and exact EOF **before publication**. Adoption uses stat, not a new RAW hash pass. This is local accident detection, not hostile-storage authentication. Use one writer and private scratch. Normal failure cleanup unlinks flat private segments with a streaming directory iterator. A kill can leave an unreferenced attempt directory, never a resumable partition; discard it before retry. A new run without valid matching receipts rebuilds from the first affected boundary. Identical rerun adopted all five; removing only vocab reran only vocab.

### Bound: fit a leaf, not the corpus

Let `B` be the **sort target**, 1 KiB–8 GiB, and `G=32 GiB` the process workspace ceiling (Linux `RLIMIT_AS` in the driver, or the caller's tighter limit). They are not synonyms. Segments roll **before** the record that would cross B; a single jumbo word gets its own segment, at most `15 + UINT32_MAX` bytes. So every physical radix bin file is `≤max(B, 4 GiB+14 B) < G`, even while its *logical* prefix interval remains oversized on disk. No such logical interval is loaded. For the ordinal pass the segment size is at most `8 × 2^floor(log2(B/8)) ≤ B`. Source size, type count and digit skew do not enter these bounds.

* Lexical sort: charge `sizeof(Record)+len+32` per entry before admission (48-byte `Record` here, including the string descriptor). One vector of the exact count, payloads owned by it; `std::sort` moves records in place, with logarithmic stack. Fresh strings in a fitting leaf have no prior jumbo capacity. The 32 B allowance accounts for terminator and allocator rounding for typical short allocations; VM cap also covers allocator overhead, including page rounding of large allocations. A singleton doesn't allocate a sort vector. No simultaneous parent/child arenas.
* Streaming a long record: even the non-sort path must hold one word; partitioning on a unary digit may also hold a common-prefix exemplar. On this libstdc++ build, a growing string's capacity is at most twice the maximum requested length; for two such strings allow 16 GiB plus up to 4 GiB for an old allocation during growth (before a growth the old capacity is less than the new requested length). Scan is cheaper. Dense ordinal tile `≤ B` plus one retained word. At most 258 live lexical append streams, or 256 ordinal append streams plus one read stream per radix level (at most eight levels for u64); ordinal parent writers close before descent. Control state and stdio buffers are fixed by fanout, not by bin count; scanner/sorter/projector are separate processes. On this platform 32 GiB leaves headroom over either peak. The driver refuses allocations outside the VM limit rather than paging an oversized mmap. This bounds **process** memory, not filesystem page cache or temporary disk usage. There is no `n`, `M`, or `K`-sized RAM allocation. Tighter caller limits work when actual words/leaves fit; do not claim a 4 GiB word fits the gate's 128 MiB process limit.
* The width cap is a real format limit: a trigger-free word can exceed `UINT32_MAX` even in a valid 100 GB corpus. v1 fails closed; tested the exact guard with integer lengths 4,294,967,295 and 4,294,967,296, without generating such a fixture. Extending it requires fragment flags, total lengths, streaming comparisons and cross-fragment checksums, not just casting to u32.

For geometry use `M=3,181,334,488`, `K=2,062,573,925`, owned representative strides `O=84,966,237,833` from the [historical 100 GB receipt](../pfp-scale/100g-parse.json). Scale these counts by 13.1 at 1.31 TB as a **scenario**, not a census. `D=O+8(K−1)` representative payload bytes, `S=37+15M+N+8(M−1)` bytes per full typed stream, `T=37+15K+D` for heads, `V=8(K+1)+D` for shipped vocab. Decimal units below. Working-set bounds are unchanged across rungs; block+ordinal uses 64 bits rather than wrapping ordinal after 4.29B.

| | 100 GB | 1.31 TB |
|---|---:|---:|
| `M / K`, billions | 3.181 / 2.063 | 41.675 / 27.020 |
| `S / T / V`, GB | 173.17 / 132.41 / 117.97 | 2,268.54 / 1,734.51 / 1,545.37 |
| Mean packed root bytes `≈S/256` (not the max) | 0.676 GB | 8.861 GB |
| Logical all-record sort charge at 80 B + payload, **never granted** | 379.96 GB | 4,977.44 GB |
| G / B for the design | 32 GiB / 8 GiB | 32 GiB / 8 GiB |
| Dense ordinal tile (max `2^30` IDs), number of tiles | 8 GiB, 3 | 8 GiB, 39 |

Scratch is the trade: durable outputs alone, if all retained, cost `2S+T+V+8M` (about **8.15 TB** at Pile). While writing vocab add up to `D+4K` private bytes. While refining a bin allow an old and a new generation plus manifests and filesystem overhead; not the default builder's `2N` scratch plan. For Pile `vocab` alone can have `2S+T+V+D+4K ≈ 9.25 TB` live excluding RAW. Pathological distributions affect passes, inode count, space and runtime, **not** resident fanout. No claim that today's builder disk grant suffices.

### What this would replace (base `0a6c0838`)

| Site | Remove from **byte-level parse → vocab** |
|---|---|
| `xsa/runtime/pfp/parse.cpp:58–132,249–279` | `occ.ends`, second prefix walk of RAW, text-stripe placements into 40-byte `naming.records`; scanner carries the overlap and writes complete records. |
| `xsa/runtime/pfp/naming_radix.hpp:33–77`; `parse.cpp:280–311,318–357` | Corpus-sized in-place permutation, ordinal pending writes, lexical-slot patches, `ambiguous.tails` and tail reread; refine complete payload-bearing bins instead. |
| `parse.cpp:365–375`; `xsa/runtime/pfp/io.hpp:115` | `phrases.ref` publication and final `tape[ordinal]` stores. In this path no 24K reference extent (648.47 GB scenario); types are head records and tape is a bounded compatibility projection. |
| `parse.cpp:158–189`; `xsa/runtime/pfp/vocab_buckets.hpp:50–110` | No second RAW reader, tape→ref join, `at[id]` probes (216.16 GB header) or lexical destination writes; no source/destination routing of the alternative gather needed. The **shipped header bytes still exist**, only their permuted use disappears. |
| `xsa/src/build_pfp.rs:2823–2843,2871–2902` | Two current invocations and their old inputs/receipts; do **not** switch them in this prototype. |

These are audit-index items **3, 5 and 7**, not fixes for m20, m5, inverse induction, postings, or query access. The [audit](audit-A-naming.md) correctly attributes the old 23.8M page fills to *forward RAW* rather than random reads. Eliminating a second forward scan is useful, but removing the ref/header/destination probes is the point.

### Cost at 1.31 TB: estimate, not a speed claim

The measured 100,000,000-byte prefix run with `B=floor(8 GiB/13100)=655,720 B` approximates **relative bucket pressure**, not Pile cache misses. It did 317 partitions, 14,780 sorted leaves, max sort charge 654,799 B, 17,816 physical segments, and 49 ordinal tiles. `scan` read exactly 100,000,000 logical bytes; no other stage was passed RAW. All five completed under a tighter **128 MiB** VM ceiling (max RSS 16,384 KiB). Total wall 10.63 s. A separate 16 MiB-target run made 9 partitions, 956 sorted leaves, max sort charge 15,204,736 B and 2 ordinal tiles; both output files also compared equal there. The oracle's own multiple RAW passes are comparison-only.

Count every byte read **and** written through native file streams including private segments and job files. Divide by measured stage seconds including final output sync; this is observed **effective logical bandwidth**, not a disk benchmark. Let `g=(692,683,784−172,921,828)/172,921,828=3.006`, weighted private partition bytes relative to one full typed stream (including manifest work). At the smaller rung use measured rates; at Pile use the 13.1× geometry above, same `g`, and one ordinal partition generation (`ceil(M/2^30)=39`, conservative input-file bound also fits one radix digit above the tile).

| stage | measured logical R+W MB / seconds | effective MB/s | Pile logical traffic TB | hours = bytes / observed BW |
|---|---:|---:|---:|---:|
| scan | 272.92 / 1.454 | 187.71 | `N+S` = 3.579 | 5.30 |
| name | 1,385.37 / 5.728 | 241.84 | `2S(1+g)` = 18.174 | 20.88 |
| types | 330.21 / 1.256 | 262.94 | `S+T` = 4.003 | 4.23 |
| vocab | 551.17 / 1.146 | 481.13 | `T+2(D+4K)+V` = 6.154 | 3.55 |
| compatibility tape | 299.74 / 0.940 | 319.04 | `S+8M+32M` = 3.936 | 3.43 |
| **total, serial prototype** | | | **35.846** | **37.38 h** |

These are about 0.874B / 4.437B / 0.977B / 1.503B / 0.961B **4 KiB sequential page-equivalents**, respectively, not physical page faults. Each file has an advancing cursor, but interleaving buffered writes to different files does not guarantee contiguous device IO. Each additional full lexical repartition costs another `2S≈4.54 TB`, ~5.21 h at that observed rate. Cache, sorting larger leaves, less file metadata per byte, input distribution, actual K, disk free space and writeback could change the estimate in either direction. An 8 GiB leaf was not exercised. Do not subtract this projection from a measured container wall or infer an end-to-end speedup.

### Reproduction and integration boundary

From the worktree root, run this shell **under `taskset -c 52-55`**. This copies no more than 100,000,000 fixture bytes. The hash/`cmp` validation is out-of-band, not a construction pass.

```sh
set -eu
P=gates/prototypes/typed-tape
D=$(mktemp -d); mkdir "$D/oracle"
src=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw
head -c 100000000 "$src" >"$D/raw"; test "$(wc -c <"$D/raw")" -eq 100000000
g++ -std=c++20 -O3 -Wall -Wextra -Werror "$P/typed_tape.cpp" -lz -o "$D/typed_tape"
g++ -std=c++20 -O3 -fopenmp xsa/runtime/pfp/parse.cpp -o "$D/pfp_parse"
"$D/pfp_parse" "$D/raw" "$D/oracle" 4 536870912 2147483648
"$D/pfp_parse" vocab "$D/raw" "$D/oracle"
(ulimit -v 131072; python3 -B "$P/run.py" "$D/typed_tape" "$D/raw" "$D/scaled" --leaf-bytes 655720)
cmp "$D/oracle/parse.u64" "$D/scaled/parse.u64"; cmp "$D/oracle/vocab" "$D/scaled/vocab"
sha256sum "$D/raw" "$D/scaled/parse.u64" "$D/scaled/vocab"
python3 -B "$P/run.py" "$D/typed_tape" "$D/raw" "$D/scaled" --leaf-bytes 655720 # adopts five
python3 -B "$P/test_typed_tape.py" "$D/typed_tape" "$D/pfp_parse"
```

Five small tests cover a nonseekable single-writer RAW FIFO, failed scan/no publication, checksum/truncation/extra bytes, terminal and >16-byte collisions with ordinal bit 32 set, a jumbo singleton, identical-key overflow, a multi-generation ordinal projection, native identity and resume. The 100,000,000-byte prefix SHA is `4719d3e4d49095e8c03896a20c9a4a19c09d1fd9c19aa4ca2c9d20bd50459dbb`.

**Before integration:** `build_pfp.rs:1436,2845–2869` still prices and authenticates refs/tape/inverse/histogram; recursive `rank_tape` (`:1223` onward) has a whole-u64-symbol comparator and is **not** this byte scanner. Fuse histogram *counts* and original input digest into scan (the prototype only tests byte presence and computes CRC); carry K/stride/multiplicity and ordinal-order projections to their consumers instead of recreating a random ref join. Price retained checkpoints/temp generations, enforce disk/inode and memory grants, bind checksums to the product journal, add crash/recovery and strong reuse tests. Rows still takes RAW (`:2977`); replace its remaining needs with sequential typed projections before calling the **whole build** one-scan. Preserve the final (position, LCP, predecessor) boundary, deliver document starts by forward scan rather than text lookups, and separately audit finish facilities (e.g. `:3098–3099,3215`). Then gate the product on all members including m5 and exact container SHA against the *same input*. None of these downstream or production gates is claimed here.
