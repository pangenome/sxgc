# Placement follows the stage's grant

`XSA_SHAPE` is appended to `checkpoint.journal` (including quiet builds) and emitted on the native stage's stderr. One record per **execution** of the site. `footprint` is the random-addressable set; fit means `footprint <= grant - margin`, **including equality**. `margin` includes the stage's other reservations, not just allocator headroom. `sequential_footprint` includes file bytes; it is **not a RAM requirement**. No stage predicts a grant from corpus size or rereads MemAvailable. Adoption does not claim a new machine ran. Direct ranking does not execute or record an inverse lift.

* **Chi.** `rows.cpp` protects the real half-wave row floor `H` after routing. The bitmap fits if `ceil((N+1)/8) <= floor(15/16 × max(0, G-H))`. The existing posting/arena admission still checks the reservation and can spill postings. The producer sends both the choice and the admitted buffer bytes, before the first row; a zero-byte admission denotes file backing, **not** a different shape. On split routes the union runs after the rows stage, not concurrently (`H=0`); range finish gets its own grant, and shard assembly uses the full shards grant after the children retire. Per-group append-only chi fragments are unchanged. The prior `XSA_FINISH_WITNESS` line still reports actual backing (anonymous or file mapping).
* **Recursive lift.** A whole inverse needs `8L` bytes. A third of the grant remaining **after** upper navigation and controls (`base`) is available to the inverse slab. Its protected payload allowance is `4096 × floor(floor(15/16 × floor((G-base)/3)) / sizeof(IdPage))`, because each 4096-byte page has an 8-byte key. This prices safety **before** the existing slab-size cap: a short, complete slab does not falsely fail. When it does not fit, use the inverse itself for packed destination blocks; the additional RAM is exactly `8 × (block + buckets × (1+batch))`. No extra inverse-sized file. This changes neither slot count nor read-cache grant. Deeper lifts price their own census.
* **Vocab.** Fit compares `24K + 8(K+1) + payload` (random refs, offset header and payload) to `floor(15G/16)`. When it does not fit, even the **lower bound** on the alternative is `24K` requests + `payload + 16K` tagged payload (at least one tag per word). That is never less than the resident set for `K>=1`, before counting any split tags, buffers or the common final output. So the writer remains the mapped gather, with `reason=sequential_footprint_exceeds_resident` when it cannot fit. “Resident” names the algorithm, **not** a guarantee that all those pages stay in RAM. The accounting uses the existing prefix scan, not a second pass over refs. Forced execution additionally reports the actual fragments and spool bytes in `PFP_VOCAB_BUCKETS`.

`XSA_FINISH_CHI_BUCKETS` and `XSA_PFP_LIFT_BUCKETS`: unset = automatic; decimal zero = force resident, positive decimal = force buckets (not a bucket count). `--vocab=buckets` forces the bucket writer. Use fresh scratch or `--no-resume` for a whole-build A/B; no shape or grant changes product bytes. The rules above concern PFP: unrelated bridge/checkpoint paths that require immediate membership are not switched to buckets.

## Pile arithmetic, not a Pile performance result

Using the [full map](../pile-full-map.md), [outer lift census](../../machine-law/lift-destination-buckets.md) and [vocab model](../../machine-law/vocab-buckets/README.md), decimal GB/TB, binary GiB grants:

| Site | Resident / threshold | Sequential / default at scale |
|---|---|---|
| Chi, 1,307,910,802,541 rows incl. END | **163,488,850,318 B** bitmap. Needs **174,388,107,006 B** (162.41 GiB) after the half-wave. | 512 × 8192 × 8 = **33,554,432 B buffers** + **3,138,985,926,104 B position spool** at 30% (`8 × ceil(0.30 × rows)`): **3.139 TB**, ~19.2× the bitmap. Selecting buckets trades large sequential scratch for random working-set residency, not for less total space. **Buckets at 60 GiB**, regardless of the row floor. **Resident** if a 380 GiB grant has a 190 GiB half-wave; **buckets** instead if less than 162.41 GiB remains. No unconditional corpus-size cutoff. |
| Lift, outer `L≈41.609 B` | **332.872 GB** inverse; 81,267,579 pages with keys. Need ~**1.067 TB** after base for this full slab and headroom. At 380 GiB, base ~52.2 GB leaves ~111 GB protected inverse payload. | **332.872 GB** inverse file + **2.609 GB** sink arrays (39,682 buckets × 8192 u64s + cursors + 8 MiB drain block). **Buckets** at 380 GiB and 60 GiB for this outer lift, if reached; not necessarily for small inner lifts. |
| Vocab, `K≈27.02 B` | **~2.194 TB** refs + header + payload; needs ~2.34 TB grant. | **~648 GB requests + ~1.762 TB tagged payload = ~2.410 TB** spool, excluding final vocab and workspace. Capacity for both spools plus final output ~3.96 TB (requests retire during gather). **Resident at both grants.** Not a demonstrated off-core win. |

The chi density is a declared scenario, **not a measurement** or scratch quota; actual attempts (and duplicates), recursive repartition for skew/over-2-GiB ranges, sorted replay at assembly, fragments, final output and filesystem/cache behavior affect high water. No Pile run, latency claim, total RSS guarantee or disk capacity admission is implied. The existing row scratch dial is not a filesystem quota.

## Reproduce the byte gate

[pin.py](pin.py) runs five isolated 100 MB builds, sequentially on CPUs 48–51. Every product is hashed against the full [committed pin](../PINS.md); every choice is read back from the quiet-independent checkpoint, not inferred from a flag. The canonical `-m 2G` run sorts the ID tape directly: setting a lift flag alone would **not test lift**. There is no recursive-depth override. In the two lift arms the harness stops its own explicit launcher PID at the rank-grant boundary, adopts the completed 2G parse, runs only rank at the [documented 128 MiB threshold](../../machine-law/lift-destination-buckets.md), stops at the vocab-grant boundary, and resumes at 2G. Rank adopts on the final invocation. One arm forces buckets, the other uses ordinary residency selection under identical grants. No production code or global settings force descent.

```sh
D=$(mktemp -d)
A=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs
X=$PWD/xsa/target/release/xsa
taskset -c 48-51 env BUILD_JOBS=4 cargo build --release --offline --locked -j4 --manifest-path xsa/Cargo.toml
taskset -c 48-51 python3 -BE gates/receipts/pfp-scale/shape-residency/pin.py "$X" "$A" "$D"
taskset -c 48-51 python3 -BE xsa/tests/build_pfp.py "$X"
taskset -c 48-51 python3 -BE xsa/tests/test_durable_piece.py
```

The compiled [chi boundary test](../../../../xsa/tests/chi_witness_residency.cpp) executes the selector on full-Pile **integers only**, including the 60/380 GiB examples above and exact-fit/one-byte-over cases. The [lift test](../../../../xsa/tests/pfp_lift.py) compares auto and forced sinks against direct inverse ranks with both complete and incomplete slabs. The [vocab test](../../../../xsa/tests/pfp_vocab_buckets.py) exercises the veto when the resident set does not fit and checks forced multi-range output bytes. The bucket implementations' pre-existing minimum workspace, descriptor limits and short-write failures still apply. Feasibility of every other stage is separate from selection at these sites.

## Qualification identity

Release source `ac69f1d1185728daa5f78779b471600cd0637f6f`, native/launcher source digest `7cdceb1511ed4976c06923c91dad11519ecbc80adce9f2a1c9cc5d76e47d25ed`, bundle `a14ef6ac580d86f6df61a1e9195b11c5dde5feeb1032435e05ae721b0612a915`. Git reported dirty: qualification files outside the compiled source trees were being written. No checkout mismatch bypass. The 100 GB job was not a fixture; only its historical published counts enter the model above.

**100 MB gate passed.** [Checkpoint shape lines, grants, counters and independent SHA-256s](100m.txt). Default + each individually forced sequential implementation + the auto-selected resident lift all published **91,598,584 B**, SHA-256 **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**. All four alternative products passed whole-file `cmp` against default. Both recursive inverses also passed `cmp` against the direct 2G inverse (`afc938c0a1e96a62a2a6159fa119546a919b3042f8820847c207890bc9cafe67`). No Pile timing inference. `build_pfp.py` passed (unset, chi=0, chi=2); `test_durable_piece.py` passed 5/5; `pfp_lift.py`, `pfp_vocab_buckets.py`, `range_finish.py` and the chi arithmetic gate passed.
