# In-process range scanners: 100 MB correctness gate, not a launch recommendation

**Decision:** add opt-in `--scanners K`, keep all defaults. `--shards K` is a
recovery boundary, not K concurrent scanners on base `9e46186e`.

## What runs, from the source

* **Existing fused `--consumers C`:** `finish_row_stream` owns the one open
  `RunScanner`, ordered `SweepImpl` (including pending witnesses/heap) and
  `Blocks`/`StreamRunIndex` (global run number, per-symbol occurrence counts,
  last sample and stride). `RunEncoders` hands m1 blocks and m20 row windows to
  workers, not those state machines. The scanner drains jobs in order. `read`
  includes waiting for ordered rows from `pfp_rows`; `pre` includes the first
  row/reservation handshake; `scan_dispatch` includes waiting for consumer
  slots. These are elapsed intervals, not pure scanner CPU.
* **Existing `--shards K`:** `build_pfp.rs::{band_product,spawn_stage}`. One
  naming/rank/lift and one `pfp_rows --band-sinks` invocation. The producer
  writes **12 bytes per row once total**, in buffered stretches, to `rows.k`.
  Each context/writer pair has **two independent stdin opens of its own file**;
  neither child reads other ranges' rows. The writer also reads the histogram
  and its predecessor's carry (except k=0), and writes a group container,
  sparse chi positions and outgoing carry. It does not redo lift, docstarts,
  or final assembly. Each context child stats RAW for the extent, maps
  vocab/parse/navigation pages (`forward::Prefix::open` with nav), loads the
  corpus-prefix docstarts/pages, builds a mergeable trie, **re-encodes the
  complete m15**, and echoes `12 * range_rows` bytes that the parent discards.
  The driver hashes row files and fragments for receipts; `BandFold::absorb`
  checks the duplicate docstarts and reads, verifies, folds and durably writes
  the growing accumulator. Finally **one** `xsa_finish --assemble` builds the
  chi union, merges members, patches m13 and attaches the combined trailer.
* `SHARD_PROCESSES ... shards_in_flight=1 reason=carry_chain` is literal: the
  loop reaps both children before advancing. The context and writer overlap
  *within* a shard only. The state-only CLI prepass is not invoked. Expect a
  clean run to pay row materialization, receipt and fold costs and **not** to
  gain N-way writer CPU. No exact slowdown follows from code. A per-shard
  `XSA_FINISH_TIME` is not total finish wall. The old overlapping 1 GB
  318/2,225/3,443 s results are not speed ratios.

## New path and seam contract

The new path reuses only the run/m1-grid-aligned row split. One `range-finish`
process maps the disjoint row files and shares one read-only context navigator
and document map. `range_finish.hpp` runs parallel scouts and context windows,
resolves bounded prefix summaries, then runs **K concurrent writers**. Each
owns its own run scanner, sweep, directories, m1 and witness fragments. The
coordinator joins m20 in rank order, encodes m15 once and invokes the existing
assembler once. The temporary range directory is removed on success; a failed
attempt is replaced on reissue. It does not provide per-range recovery.

One-run lookback initializes row formation, **not** the witness or sample
columns (`stream_finish_threshold.py` has 7-byte counterexamples). For a fresh
run transition the sweep clamps all lengths and then raises two columns, with
strict comparisons. Each non-END column preserves its incoming witness exactly
on `[max_raise, min_clamp]`; below it follows the cold sweep, above it a clamp
clears it, and if the interval is empty all initial states converge. The first
transition is applied with the true predecessor. Summaries describe *terminal
state*, never the witnesses to emit. The replay from the resolved seed emits
those. Each m13 column needs at most its last 256 occurrences to reconstruct
its final sample because every 256th occurrence forces a sample. The ordered
prefix touches no row files. Before assembly **every predicted live seed is
checked against its predecessor writer's actual outgoing state**; mismatches
refuse publication. The END column's length matters but it never emits.

This trades a pipe for `12*n` bytes of scratch (1,200,006,048 B here), group
containers and sparse witness fragments. This is not a zero-spool design or a
claim that page cache is free. The first K-1 range files are visited for the
summary, context and real scan; the last range needs no successor summary.

## Checked run

`emit-wip` product commit `0c446d2b77031f041e4034dfadeefb72ff708350`, embedded
source `4828a250b923cf36c780f1d9fcb7495993d155a942a7c02ed2521604e8fd6f68`,
bundle `b62bde490109784cc98075ad8492b6229017d80e1f137880fae31e8d1235c70f`.
Fresh scratch/output under `/mnt/nvme2n1/erikg/emit-lane-final-vD2WKX` (build
log, version, time and independent pin check there). No stage adoption.

```sh
(cd xsa && BUILD_JOBS=4 taskset -c 48-55 cargo build --release --offline --locked -j8)
X=$PWD/xsa/target/release/xsa
A=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs
D=$(mktemp -d /mnt/nvme2n1/erikg/emit-pin-XXXXXX)
XSA_SA_STRIDE=6 taskset -c 48-55 "$X" build --pfp "$A/raw" --docs-map "$A/map" \
    -T "$D/scratch" -o "$D/index" -j8 -m 1G --scanners 4 -v
printf '%s  %s/index\n' "$(git grep -h -oE 'ee8d83b1[0-9a-f]{56}' -- gates/receipts/pfp-scale/PINS.md)" "$D" | sha256sum -c -
```

**EXACT:** 91,598,584 bytes,
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`.
100,000,504 rows; 38,647,521 runs; 492 m13 repairs. The four ranges started
at global runs 0 / 15,234,048 / 24,027,136 / 30,906,368. Writer totals were
2.271 / 1.240 / 0.956 / 1.071 s; **2.273 s elapsed** for the concurrent phase.

| component | elapsed |
|---|---:|
| raw to published product | 31.30 s |
| row production and split | 15.358 s |
| range finish (includes following rows) | 14.258 s |
| scout + context windows | 10.435 s |
| prefix | 0.000841 s |
| concurrent fragment writers | 2.273 s |
| join | 0.382 s |
| one assembly | 1.167 s |

**Contention:** 100 GB ladder active throughout; these are correctness-run
observations only. A prior development run used the same inputs; no cache
flush, no isolated 100 MB baseline, no speedup inferred. The
next lane must run `gates/pfp_range_scan_1g.sh PATH/TO/xsa NEW_RECEIPT_DIR`
only on an otherwise idle box. It refuses while `pgrep -f '[p]ile-head100'`
finds the ladder. Fresh sequential baseline `--consumers 8` vs `--scanners`
2/4/8, same affinity 48–55, -j8/-m8G, full `5aa10bac…` pin on every arm.
Compare **end-to-end**, including split/assembly; only then consider a default.

## Suite and pristine-base exception

`build_pfp.py XSA`, `test_durable_piece.py` (5 tests), `range_finish.py XSA`
(2/3/4 scanners, invalid combinations, failed-cut retry and stride 10),
`stream_finish_threshold.py XSA`, and corrected `build_agc.py XSA` passed.
All were CPU-pinned. The standalone AGC raw and named product pins did not
change.

**Main at `9e46186e` has a failing suite test.** In a fresh detached worktree
at that exact SHA, with `git status --porcelain` empty before and after, a
fresh offline release build and `python3 xsa/tests/build_agc.py
xsa/target/release/xsa` exited 1 at line 95 (`journal.read_bytes() == before`).
The base binary recorded source `700b3d098f835fc34f99a495402492eab86e4117d9ff2dcd2f69a518cfb7bd8a`.
The same old assertion failed on the new binary. Independent base reissue:
journal 4,081 → 4,439 B; `cmp(after, before + first_identity_line)` exact
(358-byte append); product still `e793a5137bf788b1cd4c5b75c8b64375c59797390de63ea08c22d598de01ac76`.
The pristine trace, statuses, journal copies and product digests are in the
run directory above (`base-*`). Since `fbc4df2a`, **one checked XSA_IDENTITY
line per launch is part of the adoption contract**. With approval, the AGC test
now requires precisely that one identical appended line, every previous byte
unchanged, and the same product pin; no append behavior was changed. Run the
Pile relaunch gates on a tree with the corrected, green suite.
