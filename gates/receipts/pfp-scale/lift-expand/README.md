# The lift's `expand`: one rank per original ID ordinal

**The 100 GB inverse was resident. The *lower input* did not fit each lane's read cache, even though the caches together could hold five copies.** Keep just one immutable copy when it fits the existing read-cache budget. Do not change the scatter, rank order, or container format. No 100 GB rerun or extrapolated wall-time claim.

## What ran (source lines at baseline `9e46186e`)

* `xsa/runtime/pfp/lift.cpp:34–60,122–127`: lower input `P` is a u64 **ID tape**, not raw corpus bytes. Read the upper `phrases.ref`, `parse.u64` (Q) and `inverse` (inverse Q) in 256-record chunks to build `words[id]={representative_start,stride,first_row}` and `rows[rank(Q)-1]={start_in_P,next_rank}`. This is `view`, once, not once per wave.
* `lift.cpp:62–66,149–171,194–212`: count then route each dictionary offset by first ID. Each sort lane reads its own contiguous posting slice once, initializes `(word,off,first_ID)` slots, and sorts by finite numeric reference. Count and route walk the dictionary twice, **outside** expand. No wave re-scans the row stream. These are not the ordered suffix rows sent to the final emitter.
* `lift.cpp:212–232`: the `expand` timer includes **serial** `inplace_merge` of slices within a range (if split), grouping, rank induction and inverse scatter. `team_sum` is accumulated inside the preceding OpenMP **sort**, not a measure of expand workers. One owner visits sorted ranges in order and carries the running one-based rank across them.
* `lift.cpp:68–105`: walk sorted slots consecutively; group equal finite suffix representatives. First-ID ties compare the following tokens at two unrelated word starts (sequential *within* each short prefix). Singletons walk a word's rank-aligned occurrence list contiguously; shared groups heap-merge multiple lists by continuation `next` rank. `words` and list heads are indirect references. For **each occurrence**, store `++rank` at `inverse_P[rows[r].start + off]`. Rank increases sequentially; the **destination ordinals do not**.
* `xsa/runtime/pfp/pages.hpp:5–19,22–40`; `io.hpp` `File::read/write`: baseline input cache miss = one 4 KiB `pread` (short tail excepted) into a lane-private direct-mapped page. Output is a separate direct-mapped write-back slab. Complete slab: no evictions, only RAM stores in expand, then contiguous page-order `pwrite`s in **finish**. Incomplete slab: collision flushes an old page and reads the requested page in expand; those calls need not hit storage.

The actual 1 GB inverse proves the scatter is not a fixed stride. Invert its 31,784,026 u64 ranks into `pos[rank-1]=ordinal`; for every adjacent rank, compare `pos/512` (4 KiB pages). Of 31,784,025 transitions, 2,911,206 (9.16%) stayed on one page; only 42,084 (0.13%) were ordinal `+1`. Median absolute page jump 14,568 (59.7 MB); p90 40,768. Tiling the slot walk would not make that contiguous. Grouping stores by destination would require buffering `(ordinal,rank)` after induction and adds data movement.

## 100 GB: what is known without a new run

Source: [ladder receipt](../ladder-1-10-100g.md), its `run-ladder.sh` (`-m 380G`), and the already-emitted `PFP_LIFT*` lines of `/mnt/nvme2n1/erikg/ladder/r100g-scratch/.xsa-pfp-9664dd677c7f5b31/errors.log` (no access to corpus/columns). Its `PFP_LIFT_LANES` records give wave `(ranges,slots processed,sort s,expand s)` = `(32,1481676141,689.850,1472.385)`, `(32,1485135107,676.244,1608.809)`, `(3,107547568,27.842,195.494)`. **94.0%** of expand wall was in the first two waves where no range was split (32 lanes, 32 ranges); a faster slice merge cannot erase it. Counts: 3,074,358,816 dictionary offsets, 3,181,334,488 induced ranks and 16,270,772 shared groups. Roughly 0.97 M ranks/s, or 7.8 MB/s of useful inverse payload, **not disk bandwidth**.

With the recorded 380 GiB grant, 32 workers, `m=102360138`, `k=98154385`, the planner (`lift.cpp:138–146`) gives 6,213,544 pages of P, `cp=1,025,490` pages per lane (16.50%), `ip=6,213,544` inverse pages (**complete**). This reconstructs the reported array bound, 237,955,718,288 B, exactly. P/inverse each occupy 25,450,675,904 B; `words` 2.36 GB, `rows` 1.64 GB; all old input caches together cost 134,675,550,720 B. The induced output isn't thrashing disk. A single core must do billions of indirect lookups, first-ID tie checks and scattered RAM writes. Cache misses on P also require kernel page copies. The old receipt has no per-phase physical I/O counters: the presence of a miss *path* is certain, its actual 100 GB miss rate, storage-vs-page-cache split and cycle breakdown are not measured. Eliminating expand entirely would remove ~7% of a 13-hour build, not 58%; 58% is its share of the lift only.

## 1 GB direct lift on the canonical rolling-build fixture

Real byte parse → real ID parse → direct rank of Q → lift P2 to P1. Roomy public builds choose direct rank of P1 (`owned+m>n` and kernel fits); measuring a roomy public command alone would silently measure **no lift**. `-m 1G` in the public gate below forces the same P1 lift. Direct measurements use a private postings directory, otherwise identical inputs: `n=31784026`, `m=1023982`, `k=1018343`, `owned=31691760`, `shared_groups=40517`, `posting_bytes=507068160`. P and its inverse each 254,272,208 B. Timings below in seconds, all `workers=8`, `plan=0.000`.

| baseline grant | view | count | route | sort | expand | finish | total | waves/ranges/team_sum | slots |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|
| 48 GiB | .108 | 2.048 | 2.241 | 2.300 | 5.908 | .259 | 12.864 | 3/17/24 | 31691760 |
| 4 GiB | .068 | 3.782 | 1.992 | 3.506 | 5.982 | .270 | 15.599 | 3/17/24 | 31691760 |
| 1 GiB | .093 | 1.688 | 3.292 | 8.762 | 13.485 | .273 | 27.593 | 4/29/32 | 18041057 |
| 704 MiB | .078 | 1.865 | 3.593 | 9.513 | 18.930 | .155 | 34.135 | 7/55/56 | 9668844 |

`baseline-meter.patch` brackets slice merge, `View::expand` and final page flush with owner-thread CPU and `/proc/self/io`; [baseline-io.tsv](baseline-io.tsv) has the uncorrected sums by phase and grant. Below: **within timed expand**, merge + induce; logical data calls/s, *not device IOPS*. Excludes six proc-counter reads per snapshot delta; `rchar` measurements include a negligible (<0.1 MB per run) probe bias. MB = decimal. Storage bytes are process-accounted `read_bytes/write_bytes`, not device-request counts.

| grant | lower pages/lane; inverse pages (of 62,079) | merge / induce s | owner CPU s | logical read GB / calls/s / MB/s | logical write GB / calls/s / MB/s | storage read/write MB |
|---|---|---:|---:|---|---|---|
| 48 GiB | 62,079; 62,079 | .022 / 5.882 | 5.90 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 |
| 4 GiB | 43,177; 62,079 | .019 / 5.960 | 5.98 | 6.37 / 259,780 / 1,064 | 0 / 0 / 0 | 0 / 0 |
| 1 GiB | 10,473; 62,079 | .887 / 12.591 | 13.47 | 19.70 / 356,687 / 1,461 | 0 / 0 / 0 | 0 / 0 |
| 704 MiB | 7,066; 56,535 | .128 / 18.792 | 18.91 | 27.84 / 359,045 / 1,471 | 7.93 / 102,213 / 419 | 0 / 90.8 |

48 GiB: a busy single owner (~one CPU-second per wall second), not disk-limited; no file calls in expand. On this run **finish** alone wrote 254.27 MB in 62,079 calls at ~984 MB/s. At 1 GiB, a useful match to the old 100 GB lane-cache fraction (16.87% vs 16.50%), expand executed 4,809,923 real lower `pread`s for just 254 MB of output. The 19.70 GB came from the OS cache, not the drive. In the deliberately tighter 704 MiB control even the inverse evicts, making 1,934,898 small writes. This is a user-cache capacity experiment, **not** a forced cold-kernel-cache experiment. No global cache drops or cgroup limits. Existing unrelated host work was present; no machine-wide disk metrics attributed to this process.

A separate warm 48 GiB **no-store diagnostic** kept the baseline's plan and emitted `checksum += ordinal ^ rank` instead of calling `Scatter::set`, skipping the final flush. The checksum `531166680241486` agreed with an independent sum over the published inverse; this arm does **not** create a valid inverse. Consecutive sink/full/full/sink expand times: **1.640 / 3.219 / 3.162 / 1.627 s**. With both column caches resident, roughly half of expand wall was removable by eliminating scattered destination stores/page management; the rest remained in serial key/list navigation and rank generation. It is not all write bandwidth. These are separate paired runs, not subtractions from the earlier 5.908 s observation.

## Change and limits

`aefbb5ff`, **default-on**, no new flag: if `8*n <= workers*cp*sizeof(Page)`, allocate exactly `8*n` read-only-after-load bytes, read P sequentially once at the start of count, and let every `Cache::token(i)` index that array. Otherwise use the existing bounded per-lane pages. No extra scratch, rank reorder, enlarged grant, unpriced mmap, or output-side change. Fixed accounting charges actual storage, so a tight fit may leave more descriptor slots. At 100 GB the calculated saving is **109.22 GB** of priced private arrays; `slots` already equals `owned`, so this would not change its waves. This is **not** a measured 100 GB time saving. Preloading costs one sequential read of P even for a very repetitive dictionary that would touch only a small subset of a cold tape. Such inputs and multi-socket locality were not benchmarked; the fallback still applies when the combined grant is insufficient.

A probe of the same shared-array mechanism (value-initialized array before read; release elides that initialization) eliminated all expand data calls in the 1 GiB and 4 GiB arms. At 1 GiB it measured 5.162 s expand / 9.758 s total versus 13.485 / 27.593; at 4 GiB with **unchanged geometry**, 4.898 / 8.985 versus 5.982 / 15.599. This targets count, route and sort misses as well as expand. Prefetch scarcely helps a `pread`/copy; parallel writers would need independent rank bases **and** a safe scatter (the old page key/zero-fill state is shared). Neither change is necessary for this result. If the new resident path remains costly, measure parallel expansion over disjoint rank ranges into a dense inverse, comparing against this cheaper baseline, before adding locality-reordering machinery.

### Measured release wall difference (not an estimate)

Direct stage, untouched baseline (A) vs byte-identical-to-bundled release binary (B); same 1 GB prepared inputs, CPU set, 8 workers and 1 GiB grant. Two consecutive post-warm-up A/B pairs; all four full inverse files passed `cmp`. Neither stage instrumented. The changed stage removed ~8.4 s (**74–75%**) of expand and ~16 s (**71–73%**) of total lift wall here. Not a 100 GB speedup or a whole-container speedup.

| 1 GiB grant | view | count | plan | route | sort | expand | finish | total | waves/ranges/slots/team_sum |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| A | .072 | 1.404 | .000 | 2.744 | 6.863 | 11.291 | .274 | 22.648 | 4/29/18041057/32 |
| B | .071 | .370 | .000 | 1.640 | 1.235 | 2.934 | .272 | 6.523 | 3/24/21773446/24 |
| A | .073 | 1.439 | .000 | 2.811 | 6.874 | 11.336 | .246 | 22.779 | 4/29/18041057/32 |
| B | .072 | .347 | .000 | 1.539 | 1.146 | 2.837 | .256 | 6.197 | 3/24/21773446/24 |

Geometry control: reducing B's grant to 984,164,488 B kept **exactly** A's 18,041,057 slots, 29 ranges and 4 waves; expand **3.150** s, total **6.572** s, identical inverse. The gain is not just a different wave count. To replay: for each binary use `pfp_lift p/parse.u64 q NEW_INVERSE 8 1073741824 2000000000`, with the input preparation below.

### Replay

From this checkout, in a fresh private directory on NVMe, use only the 1 GB anchor `rolling-build-1g-U4MRhu/in/raw`. All runs on CPU 56–63, no other lane-B timed arm in flight. `B` is the ladder's extracted `715c790e…` bundle; `git diff dd9a6150 9e46186e -- xsa` is empty. The meter is not product code. For example (run the shell under `taskset -c 56-63`):

```sh
mkdir p q
"$B/pfp_parse" "$RAW" p 8 4294967296 3000000000
"$B/pfp_parse" ids p/parse.u64 q 8 4294967296 3000000000
"$B/stream_rank" inverse q/parse.u64 q/inverse 8 4294967296
mkdir -p base/pfp base/rolling
for name in lift.cpp io.hpp pages.hpp; do
  git -C "$REPO" show 9e46186e:xsa/runtime/pfp/$name > base/pfp/$name
done
cp "$REPO/xsa/runtime/rolling/pfp_trigger.hpp" base/rolling/
patch base/pfp/lift.cpp < "$REPO/gates/receipts/pfp-scale/lift-expand/baseline-meter.patch"
g++ -O3 -std=c++20 -fopenmp base/pfp/lift.cpp -o lift-probe
for mib in 4096 1024 704 49152; do
  ./lift-probe p/parse.u64 q "inverse-$mib" 8 "$((mib<<20))" 2000000000
done
```

The reported delta columns per `MEASURE` line are `wall_s`, `owner_cpu_s`, then `rchar wchar syscr syscw read_bytes write_bytes`. Sum `merge` and `induce` for the timer, separately from `finish`. Subtract 6 from `syscr` per line. The baseline and changed direct lifts produce SHA-256 `890855062487130f8552d040e76620d8f4209935988bd502fe3c2a7d3e9ef658` for **inverse P** (not a container pin).

### Release qualification

Built commit `aefbb5ff0b99d8d309885e203a9b9f738bde414a` with `BUILD_JOBS=4 cargo build --offline --release --locked -j 8 --manifest-path xsa/Cargo.toml`. `xsa version --json`: bundle `d3c7140a9eac8bb344aa239b7df3d940c3b483d4445b15e253641347d7e127ac`; release `pfp_lift` SHA-256 `802770ec5d917509ac3f67c2dc896319cae0a0443b9b946a2c2577c38a7201eb` (byte-compared to the direct benchmark binary). `2baa48ae` changes only the qualification, not the stage source. `python3 -BE xsa/tests/pfp_lift.py BUNDLE_DIR` checks the entire inverse against direct rank, including the smaller grant's fallback and a 192 KB tape fitting two lanes' combined grant but not one lane's private share.

Fresh public builds, no resume adoption. Both grants are low enough that the rank census selected this lift, not the direct leaf. To repeat against the *published files*, not just the journal, from the worktree:

```sh
# Run the shell under taskset -c 56-63.
B=xsa/target/release/xsa
S=/mnt/nvme2n1/erikg/TAPEREADER/sandbox
G=$(mktemp -d /mnt/nvme2n1/erikg/expand-pins-XXXXXXXX)
for rung in 100m 1g; do
  case "$rung" in
    100m) dir=$S/real-v10-map100-S4bZm0/inputs; grant=128M; prefix=ee8d83b1; ref=sh4.sxi2;;
    1g) dir=$S/rolling-build-1g-U4MRhu/in; grant=1G; prefix=5aa10bac; ref=r1g.sxi2;;
  esac
  mkdir -p "$G/$rung/scratch"
  "$B" build --pfp "$dir/raw" --docs-map "$dir/map" -T "$G/$rung/scratch" -o "$G/$rung/index" -j 8 -m "$grant" --consumers 4 -v || exit 1
  pin=$(git grep -h -oE "$prefix[0-9a-f]{56}" -- gates/receipts/pfp-scale/PINS.md)
  echo "$pin  $G/$rung/index" | sha256sum -c - || exit 1
  cmp "$G/$rung/index" "/mnt/nvme2n1/erikg/ladder/$ref" || exit 1
done
```

| product gate | resident lower bytes | expand / lift / whole build s | published bytes | SHA-256 |
|---|---:|---:|---:|---|
| `real-v10-map100-S4bZm0/inputs`, 128 MiB | 25,364,248 | .126 / .449 / 33.09 | 91,598,584 | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` |
| `rolling-build-1g-U4MRhu/in`, 1 GiB | 254,272,208 | 2.773 / 6.156 / 411.41 | 846,903,896 | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` |

Both also passed `cmp` against the ladder's existing `sh4.sxi2` (100 MB) and `r1g.sxi2` containers, respectively. These whole-build times are byte gates, **not** matched end-to-end speed comparisons. `python3 -BE xsa/tests/build_pfp.py "$B"` passed; `python3 -BE xsa/tests/test_durable_piece.py` passed all five tests.

**OPEN-PRE-EXISTING — `python3 -BE xsa/tests/build_agc.py "$B"`:** baseline/main and candidate fail the old no-work journal assertion; all previous bytes and the product pin are unchanged, exactly one identical `XSA_IDENTITY` is appended, and a separate lane owns the assertion update.

**Next lane:** after that identity-contract test lands on main, re-gate `expand-wip` against the updated suite and both pins above; merge only if green, then measure the next scheduled 100 GB lift before projecting any Pile-scale savings.
