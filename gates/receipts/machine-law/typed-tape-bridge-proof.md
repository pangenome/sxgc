# Typed tape → shipped byte-PFP columns

**All four files compared byte-for-byte equal on both real inputs.** The 100,000,000-byte prefix and the full 100,000,503-byte canonical RAW are separate fixtures. The comparison is against fresh output from the default `pfp_parse` and standalone `pfp_parse vocab` on exactly the same RAW, not an inverse reconstruction or an old digest. This proves a parse/vocab handoff, not replacement of the shipped pipeline, an end-to-end time, or a scale result.

Prototype `da761515`, shipped source and tiny product launcher `257f23ac`. [Machine receipt](typed-tape-bridge-proof.json): exact commands, exit statuses, byte lengths, SHA-256s of both sides, counts, native logs, and tiny container comparison. No changes under `xsa`. Construction and verification were pinned to CPUs 44–47; serial candidate, four oracle/build workers. No input larger than the canonical fixture was read.

## What crossed the boundary

[`bridge.py`](../../prototypes/typed-tape/bridge.py) streams RAW once into the existing scanner while hashing those same bytes. `scan` increments the count of **each RAW byte** (not just phrase heads and not the overlapping payload twice). This is `scan_cuts`' 256 little-endian u64 bins. Later producer stages receive only typed files; oracle, verifier and builder hashing are separate from this one-scan statement.

For consecutive trigger starts `p,e` (implicit `p=0`, final `e=N`), shipped `prefix_occurrence` stores `stride=e−p`; the finite word has `len=e−p+(e==N?0:8)`. The projection in [`typed_tape.cpp`](../../prototypes/typed-tape/typed_tape.cpp) walks `scan.tt` in checked ordinal order. Set `start` to the running sum **before** adding `len−8` for an ordinary word or `len` for the terminal. Carry this u64 in private radix bins only; durable typed-v1 bytes are unchanged. Lexical runs are ordinal-ordered, so the head has the first occurrence's original `start`, not its lexical index or its ordinal. Count through the run, flush one actual `pfp::Phrase{start,stride,count}` per head in ID order. This mirrors `Tails::before`'s ordinal tie-break and `refs.put({head.pos,head.stride,count})` in `parse.cpp`. No RAW gather, global position table, or refs scatter in the candidate.

The existing ordinal tile projection emits `parse.u64` and the existing head/offset/payload writer emits `vocab`. The four regular files have exactly the builder's names and layouts. `manifest.json` records RAW path/size/SHA, `n`, `m`, `k`, sum of representative strides (`owned_offsets`), and the size and SHA of each output. The byte-level builder derives `m=tape_bytes/8`, `k=refs_bytes/24`; it does **not** require an ID-level `census` file. The manifest is evidence, not a product journal entry. The private driver publishes a complete new directory, not individually reusable stages.

## Results

All file sizes are bytes. Each **4/4** means `cmp` exit 0 for the four listed members, including all reference triples **one way** (oracle vs projected, unchanged). The [verifier](../../prototypes/typed-tape/verify_bridge.cpp) independently visited every potential RAW trigger start, checked every tape ID's finite payload against RAW, terminal status, stride against consecutive cuts, first position, every multiplicity, `sum(count)==m`, vocabulary offsets and all histogram bins. It is an out-of-band small-fixture check, not part of the algorithm's workspace.

| RAW fixture | n | m | k | parse.u64 | phrases.ref | histogram | vocab | cmp |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| real prefix (not the published pin) | 100,000,000 | 3,170,513 | 2,689,450 | 25,364,104 | 64,546,800 | 2,048 | 138,465,221 | 4/4 |
| canonical 100 MB RAW, untruncated | 100,000,503 | 3,170,531 | 2,689,467 | 25,364,248 | 64,547,208 | 2,048 | 138,465,988 | 4/4 |
| single NUL, terminal only | 1 | 1 | 1 | 8 | 24 | 2,048 | 17 | 4/4 |
| adjacent triggers, last window ends at EOF | 19 | 12 | 2 | 96 | 48 | 2,048 | 41 | 4/4 |
| same 16-byte prefix, different tails, repeated types | 140 | 7 | 4 | 56 | 96 | 2,048 | 138 | 4/4 |
| duplicate run, NULs, 64 KiB seam and jumbo terminal | 96,009 | 39,994 | 2 | 319,952 | 48 | 2,048 | 56,049 | 4/4 |
| recursive small build RAW | 196,608 | 6,049 | 254 | 48,392 | 6,096 | 2,048 | 12,377 | 4/4 |

RAW SHA-256: prefix `4719d3e4d49095e8c03896a20c9a4a19c09d1fd9c19aa4ca2c9d20bd50459dbb`; full `3c965f581b46ba72abfd7fee7a0ce2efac5a61cd4dc5725e9253dcebcccc2383`. `phrases.ref` SHA-256: prefix `dbc78f02e0d8658bf596aac2068049632b625072ed4486d7a7aa4b777d09f86a`; full `0cf9e7a604dbd066e187181fa445c6874d2d7cac7594f34c18773b4021fd72fc`. Both real projections also passed in fresh runs with `ulimit -v 131072` on the candidate. The unit suite rejects empty RAW without publishing; checks detect a corrupt or truncated ref with byte offset, lexical ID and field, rather than just a hash mismatch.

**Tiny full pipeline:** the private `XSA_PFP_TOOLS` [test shim](../../prototypes/typed-tape/test_bridge_pipeline.py) ran the bridge at byte-parse time, moved its three parse outputs into parse-work, and delivered its parked vocab when requested after rank. Recursive `pfp_parse ids` and all other tools came from the unchanged verified bundle. Two fresh `build --pfp -j 4 -m 256M` runs with a one-document map, two recursive lifts each. Baseline and typed containers: `cmp` 0, 26,552 bytes, SHA-256 `25582b709f03a9595c943a614bc259157d821c5ef4ef212018b949a8e27460af`. No prewritten journal and no adopted stage. **No real-fixture container was built or claimed here.**

## Production boundary

* **Dispatch and consumers:** an opt-in `--naming=typed` would switch only the byte parse at `xsa/src/build_pfp.rs:2857–2881` and the later vocab invocation at `:2904–2927`. Preserve `:2891–2903`'s tape/refs rank inputs, `k`, and `rank_tape`'s whole-u64 recursive parser/lift. Feed the same RAW/map/hist/tape/refs/vocab/inverse dependencies at `:2935` onward to the unchanged rows/finish route. Rows (and current builder authentication) still use RAW. Do not turn the private test shim into a default or treat `manifest.json` as a shipped interface.
* **Resume and publication:** define a typed byte-parse durability unit. Authenticate the source SHA, naming mode/format version, final paths, checked sizes and SHA of the three parse files **and the precomputed vocab or its retained checkpoint**. Keep `k`, vocab bytes/SHA and the dependencies expected by the later vocab receipt. The current parse receipt owns only three files; its adopt check cannot prove a parked vocab. Distinguish typed from default/hash-split receipts; handle interruptions between parse, rank and vocab without overwriting independently banked rank. Verify failed/restarted and mixed-mode runs before enabling it. This proof did not test production resume.
* **Scratch:** current budget is `max(65536,2N)` (`build_pfp.rs:2664`); the rank calculation subtracts the three retained parse files, **not** an already-produced vocab. For the prefix, the four final columns alone total **228,378,173 B** vs `2N=200,000,000 B`. During naming the private record costs 8 extra bytes per occurrence per active radix generation (25,364,104 B per full generation here); scan and named checkpoints are each 172,921,828 B. At the end of vocab, types (157,291,400 B), the length and word spools (127,707,413 B) and the four final files coexist: **513,376,986 B** before manifest, filesystem rounding or RAW. This is a live composition, not a sampled maximum. Price grants for transient generations/inodes, checkpoints, parked vocab through rank (or defer its materialization), failure cleanup and largest phrase. The v1 u32 phrase limit still applies. A fit, time or speedup at larger rungs is unproven.

## Reproduce

From this worktree, run the following in a shell started with `taskset -c 44-47 bash`. The [JSON](typed-tape-bridge-proof.json) contains the expanded gate commands/paths for this run. The verifier and hashing below reread inputs solely to test the output.

```sh
set -eu
P=gates/prototypes/typed-tape
D=$(mktemp -d); export D
src=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw
test "$(stat -c %s "$src")" = 100000503
mkdir "$D/prefix"; head -c 100000000 "$src" >"$D/prefix/raw"
test "$(stat -c %s "$D/prefix/raw")" = 100000000
g++ -std=c++20 -O3 -Wall -Wextra -Werror "$P/typed_tape.cpp" -lz -o "$D/typed_tape"
g++ -std=c++20 -O3 -fopenmp xsa/runtime/pfp/parse.cpp -o "$D/pfp_parse"
g++ -std=c++20 -O3 -Wall -Wextra -Werror "$P/verify_bridge.cpp" -o "$D/verify_bridge"
python3 -B "$P/test_typed_tape.py" "$D/typed_tape" "$D/pfp_parse"
python3 - <<'PY'
import os, random
from pathlib import Path
d=Path(os.environ['D']); p=b','*8+b'A'*24
for name,raw in {
    'one-nul':bytes(1), 'overlap-eof':b','*19,
    'wide-tie':p+b'1'+p+b'2'+p+b'2'+p+b'1'+b','*8,
    'seams':b','*40001+b'banana banana\0'*4000+b'zzzzzzzz',
    'recursive':(''.join(random.Random(9).choices('ABC',k=8192))*24).encode(),
}.items(): (d/(name+'.raw')).write_bytes(raw)
PY
for case in prefix-100000000 full-100000503 one-nul overlap-eof wide-tie seams recursive; do
  case "$case" in
    prefix-*) raw="$D/prefix/raw"; leaf=655720;;
    full-*) raw="$src"; leaf=655720;;
    *) raw="$D/$case.raw"; leaf=1024;;
  esac
  python3 -B "$P/test_bridge.py" "$D/typed_tape" "$D/pfp_parse" "$D/verify_bridge" \
    "$raw" "$D/proof-$case" --leaf-bytes "$leaf" >"$D/proof-$case.json"
done
XSA=/home/erikg/sxgc/xsa/target/release/xsa  # verified git=257f23ac; or a release build of that source
python3 -B "$P/test_bridge_pipeline.py" "$XSA" "$D/typed_tape" "$D/recursive.raw" "$D/pipeline"
```

To produce just the columns, omit the oracle and verifier: `python3 -B "$P/bridge.py" "$D/typed_tape" "$raw" "$D/fresh-columns" --leaf-bytes 655720`.
