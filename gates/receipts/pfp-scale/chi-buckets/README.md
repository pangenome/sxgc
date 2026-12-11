# Range-bucketed chi placement (100 MB gate)

**Contract at `ff2288dc`.** `xsa/runtime/bit6/xsa_finish.cpp:2862–2942`:
`OWN_FILE` kept one bit per text position (anonymous if admitted, otherwise
file-mapped). `add` rejected out-of-range positions, counted repeated attempts,
and returned false for duplicates. `for_each_sorted` enumerated set bits in
strict order and checked the population. `SPARSE_FILE` was different: a band
appended native 8-byte positions in emission order and retained its fragment;
only assembly deduplicated their union. No rank-range concatenation is valid.
`stream_finish.hpp:420–432` wrote codec 105: three u64s (`l`, `chi*l`,
`highbits`), the packed low bits, then unary high marks at `(p >> l) + i`.
The gaps are in that unary stream, **not** positional delta varints. A normal
sweep must yield exactly chi distinct positions and zero duplicate events;
see `stream_finish.hpp:421` and `xsa_finish.cpp:7984,8489` on the base.

**Implementation `3be3fc23`.** `XSA_FINISH_CHI_BUCKETS=0` selects the old
membership/control path; default is buckets. The chi member presence switch,
checkpoint bitmap/delta schema, and first-occurrence bridge are unchanged.
Non-overlapping ranges, in ascending order, contain the global sorted stream.
Each range is sorted once and adjacent duplicates are collapsed. The ordinary
writer needs no sorted u64 replay: it writes the low stream and spools only
the packed high stream. Assembly alone needs a sorted replay to learn the
union count before selecting the EF width. The per-band sparse arrays are
unchanged. A single 8-byte producer/finisher handshake prices the selected
placement workspace, using file backing when its reservation is refused.
`XSA_FINISH_WITNESS` in the journal records the actual backing.

**Sizing.** At 1.31e12 rows and the proposed 2.6–5.4% density, 34.06–70.74
billion u64s need 272.48–565.92 decimal GB. With 512 top-level ranges this
is **0.532–1.105 GB/range on average**, not a worst-case memory guarantee.
The real 100 MB pin has **29.716%** density. At any density or skew, a range
over `2^28` u64s is repartitioned before sorting (at most 2 GiB/sort); even a
single position witnessed repeatedly terminates. Scratch can cost materially
more than `n/8`: applying the small fixture density to the full corpus would
imply ~3.11 TB of raw positions, not an estimate of its actual density.
One 8192-u64 append buffer/range means **33,554,432 B** at 512 ranges,
versus **163,750,000,000 B** for the bitmap: 163,716,445,568 B less
workspace reserved during the row walk. Neither is a whole-process RSS claim.

**Reproduction.** CPU affinity 48–55, `-j4`, no 1 GB or larger corpus, no
cache flush or interruption of other jobs. Base built separately from a
`git archive ff2288dc` export (`xsa`, `agc2flat`, `README.md`, `TAPE_VISION.md`);
both release builds used `BUILD_JOBS=4 cargo build --release --offline
--locked -j4`. Each product used fresh scratch and output:

```sh
A=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs
XSA_SA_STRIDE=6 taskset -c 48-55 "$X" build --pfp "$A/raw" --docs-map "$A/map" \
    -T "$D/scratch" -o "$D/index" -m 1G -j4 --consumers 1 -v
```

For isolated placement timing, make a **separate**, otherwise identical
reference build with `XSA_FINISH_CHI_DUMP=$D/runs`. The dump is the actual
100 MB run stream. `replay.cpp` runs the reference sweep over it once, outside
the timer, then alternates the two storage shapes on the same in-memory
emission-order positions. It takes two wall-clock readings per measured
phase, not two per position. `bitmap_rmw` counts *corpus-addressed bitmap*
RMWs, not cache misses (and not accesses inside the bounded sort). Every
measured iteration compares its encoded member bytes against the reference.
Example from the repository root, with `W` the tested release build’s
`xsa/target/release/build/xsa-*/out/stages-...` directory:

```sh
deps=$W/deps
taskset -c 48-55 g++ -O2 -std=c++17 -DM64=1 -ffunction-sections -fdata-sections \
  -Ixsa/runtime/bit6 -Ixsa/runtime/bit6/pfp_ds_vendor -I$deps/pfp_ds/include \
  -I$deps/spdlog/include -I$deps/gsacak -I$deps/teratools/src/include \
  -I$deps/sdsl/include -I$W/rpfbwt-build/_deps/divsufsort-build/include \
  gates/receipts/pfp-scale/chi-buckets/replay.cpp -Wl,--gc-sections \
  $W/rpfbwt-build/_deps/sdsl-build/lib/libsdsl.a -pthread -o "$D/replay"
taskset -c 48-55 "$D/replay" "$D/runs" "$D/replay-scratch" "$D/old.m5"
```

## Acceptance observations

The reference m5 entry is codec 105, offset 35,967,768, length **13,679,143
B**, chi **29,716,347**. Decoding the v10 trailing `<IIQQQQ>` directory
(not searching for matching bytes) and comparing exactly that extent gives
m5 SHA-256 **`48d4156c19ba66969b5b7524192315a72875b361fa7f6214a0dc4f0ee544128c`**.
The default bucket build passes direct member equality, whole-file `cmp`, and
the 91,598,584-byte container pin
**`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**
from `gates/receipts/pfp-scale/PINS.md`. Sweep emits=29,716,347; bucket
entries=29,716,347; duplicates=0. The post-dedup strict count check runs
before the member closes.

| 100 MB, `-m 1G -j4` | PFP_ROWS_FLOOR preplan / route / emit (B) | witness reservation (B) | arena (B) |
|---|---:|---:|---:|
| ff2288dc bitmap | 4,757,132 / 26,560 / 4,770,748 | 12,500,063 | 1,073,741,779 |
| explicit bitmap control | 4,757,132 / 26,560 / 4,770,748 | 12,500,063 | 1,073,741,779 |
| default buckets | 4,757,132 / 26,560 / 4,770,748 | 1,048,576 | 1,073,741,784 |

The floor excludes optional placement workspace; the smaller reservation
buys row slots, not a change to the fixed floor. Both shape journal lines
report `backing=ram` at this grant. The sparse-fragment forced duplicate
fixture uses *file-backed* bucket append buffers and forces spills in two
uneven ranges. `--selftest-witness-batch`: **32,774 placements, 16,386 unique,
16,388 overlaps**, actual m5 equal to the reference bitmap; a dense-skew
fixture also exercises recursive subdivision down to singleton ranges.
`xsa/tests/build_pfp.py PATH/TO/xsa` and `xsa/tests/test_durable_piece.py`
(no argv, five tests) passed.

Direct member check (paths are the three independently built products):

```python
from pathlib import Path
import hashlib, struct
members = []
for path in ("old/clean-index", "bucket/index", "bitmap/index"):
    data = Path(path).read_bytes()
    count, = struct.unpack_from("<I", data, 32)
    entry, = [m for m in struct.iter_unpack("<IIQQQQ", data[-40*count:]) if m[0] == 5]
    _, codec, off, size, chi, _ = entry
    assert (codec, size, chi) == (105, 13679143, 29716347)
    member = data[off:off+size]
    Path(path+".m5").write_bytes(member)
    print(path, hashlib.sha256(member).hexdigest(), hashlib.sha256(data).hexdigest())
    members.append(member)
assert members[0] == members[1] == members[2]
```

The explicit `=0` control also passes **both** byte comparisons and both
hash pins above. In actual product timings (`XSA_FINISH_TIME`, divided by
100,000,504 rows), the sweep includes chi selection and placement; `chi`
is the m5 finish. `sweep_finish` also closes m1, so it is excluded below
(<0.06 ns/row for each). These are fresh validation builds sharing a host
with a larger independent job, not isolated whole-build speed comparisons.

| product | sweep (ns/row) | m5 finish (ns/row) | sum (ns/row) |
|---|---:|---:|---:|
| ff2288dc bitmap | 51.418 | 6.952 | 58.370 |
| explicit bitmap control | 55.746 | 8.050 | 63.796 |
| default buckets | 46.060 | 29.241 | 75.301 |

The bucketed sweep was cheaper, but sorting made the complete witness phase
**slower** at 100 MB. No speedup at larger scale has been measured here.

**Isolated placement:** medians of three alternating replay measurements per
shape, normalized by corpus rows (not by witnesses). The actual bitmap
had 29,716,347 random corpus-addressed bit RMWs, **not one per corpus row**;
the bucket path had none. Buffer selection and in-bucket sorting are not
claimed to have zero cache misses.

| shape | placements | bitmap RMWs | append/set ns/row | sort+encode ns/row | placement through encoded m5 ns/row |
|---|---:|---:|---:|---:|---:|
| bitmap | 29,716,347 | 29,716,347 | 2.264 | 7.952 | 10.213 |
| buckets | 29,716,347 | 0 | 3.673 | 29.471 | 33.104 |

These are separate medians. All six measured members passed direct equality
with the base product, not merely a population check. Both shapes also passed
`xsa/tests/stream_finish_seam_product.py XSA XSA_FINISH`, including writing
real per-band fragments and assembling the whole product. See [gate excerpts](gates.log).

**Qualification boundary:** no large-corpus throughput, scratch high-water, or
density claim. Before scaling, confirm scratch and file descriptor headroom
(up to 512 live top-level bucket streams at Pile scale, plus any skew
subpartition). Run an idle, size-controlled comparison before concluding this
wins elapsed time. Do not touch an in-progress large build for that test.
