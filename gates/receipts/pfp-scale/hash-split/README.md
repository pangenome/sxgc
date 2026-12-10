# Opt-in hash-split naming: byte-level parse ABI and identity gate

`xsa build --pfp RAW --docs-map MAP --naming=hash-split ...` selects this arm **only for the byte parse**. Omit the flag for shipped naming. To time the parse without building an index: `pfp_parse --naming=hash-split RAW EMPTY_DIR WORKERS SORT_BYTES SCRATCH_BYTES`. Neither invocation adopts another arm's parse receipt. A direct `pfp_parse` requires a fresh directory; it does not resume a partly written sort. The `xsa` driver only journals successful parses.

**Result: both product gates passed.** Fresh shipped and flagged SXI2s compared equal byte-for-byte. No container or column pin was regenerated.

| fixture | index bytes | SHA-256 (matches `PINS.md`) | evidence |
|---|---:|---|---|
| 100 MB | 91,598,584 | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` | [column, vocab marker, posting-list and index comparisons](100m.log) |
| 1 GB | 846,903,896 | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` | [same comparisons](1g.log) |

[Fixture receipt](fixtures.log): forced collision/overflow gate, shipped parser and recursive inverse tests, CLI resume transitions. No true hash collision was observed on the two bank inputs; this is **not** the reason the algorithm is exact.

## What the current stage actually exchanges

Shipped-line citations in this table refer to **`9e46186e`** (`git show 9e46186e:<path> | nl -ba`). LE u64 is used throughout. `N` is raw byte length, `M` the number of occurrences, `K` the number of exact types.

| Seam | Exact bytes / meaning | Source at base |
|---|---|---|
| Scan → byte naming | Nonempty raw, `N < 2^43`; `occ.ends` is `M` exclusive **stride** ends, not word ends: positive trigger starts followed by `N` exactly once. Start zero is implicit. `p = i ? ends[i-1] : 0`, `e = ends[i]`, `stride=e-p`. Finite bytes are `[p,e+8)` except `[p,N)` for the terminal word. Every eligible window is tested, even overlapping hits. Byte census: 256 u64 counts; v10 needs an absent byte. Per-text-stripe prefix-root counts are private scan state, not a serialized journal input. | `xsa/runtime/pfp/parse.cpp:57-109,122-130,193-225`; `xsa/runtime/rolling/pfp_trigger.hpp:7-15` |
| Ordered exact vocabulary | Compare unsigned finite byte strings, then length when common bytes match, then terminal flag (`false` before `true`). Equal words order by ascending ordinal, so the representative is **earliest raw start**, not the first unstable radix insertion. | `xsa/runtime/pfp/parse.cpp:27-54,318-355` |
| Byte parse → rank and journal | `parse.u64`: `M` zero-based lexical IDs **in text order**. `phrases.ref`: `K` triples `(earliest_start,stride,count)` in lexical ID order. `histogram`: 2,048 B. Counts sum to `M`, `sum(stride*count)=N`, exactly one terminal. `owned_offsets=sum(stride over types)` is logged, not another byte column. The parse receipt hashes **raw** as input, and the above three files as outputs. `occ.ends` is retired, not checkpointed. The tape **is not** an input to byte naming. | `xsa/runtime/pfp/io.hpp:113-119`; `parse.cpp:211-225,257,342-358,372-376`; `xsa/src/build_pfp.rs:2681,2775-2796` |
| Recursive ID naming | `pfp_parse ids` *does* consume the lower `parse.u64` as whole numeric symbols. Its **output** census is five u64s `(lower_symbol_count,M,K,owned,max_input_id)` in `census`, not a pre-existing count file to supply to the byte stage. This path, the lift and the inverse are unchanged. | `xsa/runtime/pfp/parse.cpp:193-197,372-385`; `xsa/runtime/pfp/io.hpp:117-119`; `xsa/src/build_pfp.rs:1228-1267` |
| Vocab handoff | After rank, `pfp_parse vocab RAW COLUMNS` writes `K+1` **file-relative byte offsets** followed by the exact finite bytes in lexical ID order. The native marker is `PFP_VOCAB_GATHER`; the **journal** records `PFP_VOCAB k=K bytes=LEN sha=SHA256` after hashing the file, with raw/tape/refs as receipt inputs. No alternate vocab writer. | `xsa/runtime/pfp/parse.cpp:152-183`; `xsa/src/build_pfp.rs:2820-2847` |
| Rows / occurrence lists | `pfp_rows` opens raw for **length only** and reads refs, tape, inverse and vocab. Counts define list spans; the text-order walk recovers each raw start by summing strides and scatters starts/successor ranks by inverse rank. **No separate lexical posting-list file** is produced by shipped naming or consumed by rows. The study's third `lists` output would add unused bytes to the build. Identical tape and refs imply identical text-order occurrences and multiplicities; the gate also checks the real downstream columns and final container directly. | `xsa/runtime/pfp/rows.cpp:518-533`; `xsa/runtime/rolling/raw_rank_view64.hpp:277-304` |

## The arm (not a new restart format)

1. Reuse the trigger scan. Hash the full overlapped word and terminal discriminator. Stream `(hash64,ordinal64)` cells into a private spool and count the high hash digits. Use that census for buffered root placement into a second unlinked preallocated extent. The spool then doubles as the overflow destination. No mmap of the big sort table.
2. Depth-first finish: if adjacent root groups fit, `pread` their contiguous tile, sort each **complete** `(hash,ordinal)` subtree in RAM (cycle MSD, unary-difference skips, insertion leaves of ≤24), and `pwrite` the tile back to its final position. Overflowing groups alone undergo a census and buffered digit scatter to the other side, recursing before the next sibling. IO uses 1 MiB blocks, with shorter bucket flushes/tails as needed. The pool is grant-bounded, at most 4 GiB, not 1 MiB per bucket per worker regardless of grant. See `xsa/runtime/pfp/hash_split_radix.hpp`.
3. Stream sorted cells to discover exact types, comparing every hash mate against representatives (length and terminal included). In hash order the resident view is `(hash,rep_ordinal,count,id)` = 32 B. Thin lexical rows `(k1,k2,handle)` = 24 B, with the handle naming the exact representative; it **never** breaks a lexical tie. Cycle-sort the two big-endian prefix words; resolve equal prefixes by comparing finite tails, then lengths/terminal. Stream refs and assign IDs back through the handles.
4. Stream the sorted hash cells a second time alongside the hash-order type view, comparing full words **only** in genuinely colliding groups. Scatter IDs into the shipped text-order tape. This is a sequential **source merge**, not sequential destination IO. `PFP_HASH_SPLIT` charges discovery, tail and true reunion comparisons and logical operand bytes separately, plus process read-byte deltas (not a measurement of physical IO by individual comparisons).

The `PFP_HASH_SORT` fetch count applies to **post-root DFS only**. One input read + one output write per record if every root fits; additional spill fetches if not. The logged spool write, root-placement read/write and the two later sweeps over sorted cells are **also real work**. No claim of 1+1 over the whole naming stage. These unlinked temporaries are consumed in-process and need no durability barrier; `sort_s` is **not** a cold-sort-through-fdatasync benchmark. Algorithm sources: [hash split study](../../../radix-study/hash-split-study.md); chunked study `git show 1b4395ad:gates/radix-study/chunked-io-arm.md` (not on the base branch).

## Reproduce

Use a private directory on a non-live scratch filesystem. The read-only input paths below are the two named pin fixtures, not prefixes sliced from larger inputs. `SHIPPED` is the installed `xsa-dd9a615016c5` (no `xsa/` source differences from `9e46186e`); `SPLIT` is the worktree release binary. Keep each scratch until all comparisons complete. Run from the worktree root:

```sh
export D=$(mktemp -d /tmp/naming-gate.XXXXXX)
taskset -c 32-39 env BUILD_JOBS=4 cargo build --release --offline --locked -j 8 --bin xsa --manifest-path xsa/Cargo.toml
export SHIPPED=$HOME/.cargo/bin/xsa-dd9a615016c5 SPLIT=$PWD/xsa/target/release/xsa
export BASE=/mnt/nvme2n1/erikg/TAPEREADER/sandbox
taskset -c 32-39 bash -ec '
  cd "$D"
  for mode in shipped hash-split; do for scale in 100m 1g; do
    src=$BASE/real-v10-map100-S4bZm0/inputs; mem=1G
    if [[ $scale == 1g ]]; then src=$BASE/rolling-build-1g-U4MRhu/in; mem=8G; fi
    exe=$SHIPPED; arm=()
    if [[ $mode == hash-split ]]; then exe=$SPLIT; arm=(--naming=hash-split); [[ $scale != 1g ]] || mem=48G; fi
    out=$D/$mode-$scale; mkdir -p "$out/scratch"
    "$exe" build --pfp "$src/raw" --docs-map "$src/map" "${arm[@]}" -j 8 -m "$mem" --consumers 4 -v \
      -T "$out/scratch" -o "$out/index" > "$out/log" 2>&1
  done; done'
taskset -c 32-39 bash gates/receipts/pfp-scale/hash-split/verify.sh "$D"
```

Separate small adversarial gate (no external fixture): `python3 -B xsa/tests/pfp_hash_split.py PFP_PARSE`. The production hash is not configurable. The test forces all 64 bits to zero in a test-only instantiation; a true collision run straddles an IO chunk and overflows the DFS tile. Its refs/tape must byte-match shipped naming despite lexical tails in inverted first-occurrence order. A separate small-dial case requires a named refusal when the resident types cannot fit. `xsa/tests/build_pfp.py XSA` checks CLI mode transitions and same-mode resume adoption.

## Measurements and scope

Eight allowed CPUs (32–39), `-j 8`. No 10 GB, 100 GB or Pile inputs; no cache flush, swap changes, live scratch reuse or cgroup limit. The 1 GB anchor is 1,000,000,665 B (<1 GiB). These are **identity gates**, not a controlled speed comparison: the shipped 1 GB arm had a smaller sort grant, native compilation overlapped part of the shipped run, and cache state was not matched. The study's speedups are not claimed here.

| rung | M occurrences | K types | largest placed hash root | DFS bytes read / written | non-head discovery comparisons | reunion comparisons |
|---|---:|---:|---:|---:|---:|---:|
| 100 MB | 3,170,531 | 2,689,467 | 248,112 | 50,728,496 / 50,728,496 | 481,064 | 0 |
| 1 GB | 31,784,026 | 25,336,659 | 2,449,520 | 508,544,416 / 508,544,416 | 6,447,367 | 0 |

`verify.sh` compares all five files and the final SXI2, looks up the **full** product SHA in `../PINS.md`, and checks both journal vocab markers against actual bytes. It additionally uses Python/NumPy to **materialize and byte-compare** the two implied lists of lexical-ID-grouped positions, outside the product/timers. The source digest `c284500f54a61e8128a045c484e987bf694f65441253b3373bae2bd1a7025c90` of the candidate's `xsa/{runtime,vendor,src,build.rs,build_tools.py}` matched its embedded digest. Its `-dirty` identity reflects in-progress untracked gate files; all bundled source is at `df5d9d0c`. The identity's `naming:msd_radix` is the existing **default capability marker**, not evidence of which implementation ran. The fresh `PFP_PARSE ... naming=hash-split` and `PFP_HASH_SORT` lines identify the arm.

**Next lane:** Keep the flag off by default. Price both unlinked `16 × M` byte extents during A; a fit after *root placement* says nothing about the cost of placement or sorting a hot root. Price the 32 B hash view **plus** 24 B lexical rows per distinct type, not just the skinny sortable row. At 4–8 billion types that alone needs 224–448 decimal GB of anonymous space, above a 60 GiB grant. The arm refuses with `PFP_HASH_SPLIT_REFUSED phase=resident_types` instead of silently overcommitting the grant or switching algorithms. Raw, ends and the destination tape remain file-backed, so their RSS/IO is not covered by the type-table budget. Measure these accesses under a real whole-process cap before proposing a Pile build; if K cannot fit, bound/externalize B and re-run the byte gates. There is no mid-A checkpoint or guaranteed nonresident speedup. The next experiment should separate cold-A traffic from exact discovery/tail reads and random tape destinations, rather than extrapolate the 1 GB wall.
