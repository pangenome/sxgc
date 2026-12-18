# W33: full-corpus multi-superband partition + carry/stitch/assembly prototype

Base: main `fa59bf55` (W29). Isolated worktree only; no push/merge. No
Emender/Tier-2/Architecture-B edits. Default build/runtime path, public `xsa`
surface, default geometry, pins, journal v4, chi-only writer, tail-v2 and the
accepted artifacts are unchanged. The prototype is behind the private gates:

```
compile: -DPFP_LEXICAL_SUPERBAND -DPFP_SHAPE_RADIX_DIRECTORY -DPFP_LEXICAL_SUPERBAND_FULL
runtime: PFP_LEXICAL_SUPERBAND=1 (and PFP_SHAPE_RADIX_DIRECTORY=1 for the W30 directory)
```

No product build script, `xsa` command or default consumer includes
`xsa/runtime/rolling/lexical_superband_full.hpp` or the W33 labs.

## 1. Contract and full-corpus partition

The complete complete-finite-key interval `[empty, empty)` is partitioned into
12 ordered closed superbands: prefix first (`lo=empty`, row 0 END sentinel),
middle carries, final `hi=empty` (terminal/END).  The W30 shape-radix directory
census is the partition source: exact first- and second-byte descriptor/row
census plus one streaming refinement pass per oversized prefix level.  On the
100 MB fixture target 10,000,000 rows needs no deeper refinement than the
directory's 2-byte census (`trace=[]`).  Every band bound is a complete-key
bound, so equal complete finite keys never straddle a band.

Directory rebuild (private W30 lab): `c35513ff1a5d8ea2f8bdb00322d0558afeeb01521020c45abaf2f19396e3c761`
(21,643,264 B), verified all pages/digest in 0.59 s.  Selection of all 12 bands
is one shared sequential `vocab`+`phrases.ref` pass (not a per-band rescan):
6.55 s scan + 3.34 s finalize, 23,735,396 `(band,type)` records,
1,329,240,017 B of exact selection files; global census matches the directory
first-byte census exactly (descriptors 95,434,516, rows 100,000,503).

| Band | key_lo | key_hi | row_base | rows | descriptors | types | ranks | exit | run_base | runs | runs%1024 | local metadata B | postings B | emit wall s |
|---:|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|
| 0 | `empty` | `2066` | 0 | 9867574 | 9368841 | 2110933 | 2289865 | fresh | 0 | 5021219 | 547 | 561,026,648 | 6,981,264 | 27.94 |
| 1 | `2066` | `2c` | 9867574 | 9918952 | 9521999 | 2238084 | 2443558 | fresh | 5021219 | 6945655 | 887 | 570,459,232 | 7,154,552 | 27.51 |
| 2 | `2c` | `5c` | 19786526 | 9909296 | 9357427 | 1752164 | 1898453 | fresh | 11966874 | 4657927 | 775 | 454,034,304 | 6,888,384 | 23.92 |
| 3 | `5c` | `64` | 29695822 | 9486571 | 9037272 | 2186327 | 2396246 | fresh | 16624801 | 2756772 | 164 | 567,162,360 | 6,844,448 | 24.90 |
| 4 | `64` | `65` | 39182393 | 2633682 | 2520455 | 1352688 | 1437230 | fresh | 19381573 | 927584 | 864 | 403,541,160 | 2,456,672 | 8.90 |
| 5 | `65` | `67` | 41816075 | 9968484 | 9534314 | 2204955 | 2419202 | fresh | 20309157 | 3939200 | 896 | 567,920,568 | 7,134,048 | 26.95 |
| 6 | `67` | `6c` | 51784559 | 9968788 | 9538275 | 2190233 | 2403248 | fresh | 24248357 | 2738953 | 777 | 566,497,144 | 7,138,296 | 26.40 |
| 7 | `6c` | `6f` | 61753347 | 9612860 | 9183800 | 2204355 | 2416215 | fresh | 26987310 | 2893974 | 150 | 567,984,288 | 6,927,112 | 24.86 |
| 8 | `6f` | `72` | 71366207 | 6826186 | 6522589 | 1987226 | 2156186 | fresh | 29881284 | 1643224 | 728 | 513,238,840 | 5,278,504 | 18.97 |
| 9 | `72` | `74` | 78192393 | 8777311 | 8395030 | 2146492 | 2341663 | fresh | 31524508 | 3264183 | 695 | 562,538,600 | 6,445,624 | 23.69 |
| 10 | `74` | `78` | 86969704 | 9929700 | 9491187 | 2213153 | 2437855 | fresh | 34788691 | 2856944 | 1008 | 568,953,720 | 7,115,416 | 26.06 |
| 11 | `78` | `empty` | 96899404 | 3101100 | 2963327 | 1148786 | 1222596 | terminal | 37645635 | 1001886 | 414 | 371,775,256 | 2,741,720 | 8.61 |

Coverage: total rows `100,000,504` = `n+1` (`n=100,000,503`
raw bytes incl. row 0 sentinel), total runs `38,647,521`;
row and run bases are contiguous with no gaps/overlaps.  All 11 internal
boundaries happened to cut at a fresh run (`fresh=11`, `continue=0` at the full
partition's byte-boundary cuts); one final `terminal` band owns the END row.
`11` internal boundaries still have
partial m1 blocks (`runs % 1024 != 0`) and are regrouped by the N-way stitch.

## 2. Exactness (100 MB full corpus)

* **Global oracle rows.** One `emit-global` pass expanded all 100,000,504 rows
  (146 global bands) while streaming the same bytes into a single-group oracle
  writer and a single-group tail-v2 context.  Every local band row stream is
  byte-identical to its global oracle slice (`band_row_hashes_equal=true`); the
  concatenated total SHA-256 is `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3`.
* **N-way group stitch.** `lexical_superband_full_lab stitch-groups` decoded all
  12 group m1 blocks, regrouped runs on the canonical global 1024-run block grid,
  concatenated m11/m12, applied the final carry's `1752` m13
  cross-group repairs (sum of per-band carry fixes 10,510),
  and rebuilt m13 headers/cells/strides.  All seven members equal the
  single-group oracle byte-for-byte and counts:
  m1 `35967704` B / 38,647,521 runs,
  m4 12 B, m7 256 B, m10 0 B / 38,647,521,
  m11 `4,830,960` B / 603,868,
  m12 `306,720` B / 37,742,
  m13 `30,095,856` B / 1,252,110.
* **Chi union.** Per-band raw fragments concatenate in order to the oracle raw
  fragment: 29,716,347 entries, 237,730,776 B,
  `raw_order_equals=True`, `raw_multiset_equals=True`,
  raw union SHA-256 `4b197473987a0ea880167d74de75768dbddfda455b324efd2b270ec00d5f0063`.  Production per-band chi-only
  chunk writers (`PFP_COMPRESSED_CHI_CHUNKS=1`, carry chain) equal canonical
  conversion of each raw fragment; the union chunk conversion is
  13,691,786 B, SHA-256 `2784e154f47c5bd08c2b2efb4a78532bd1604ca58e9e51f216f49fa7aa9b9bfb`, equal to oracle.
* **Tail-v2 fold.** The 12 per-band `stream-context` v2 partials
  (12,598,504 B sum) fold through `xsa range-fold --map
  --text-len 100000503` to a 6,717,488 B trailer,
  SHA-256 `20bef2bebcf4e64ec36db4613ed15b9c0c2ccc400ac4a96fb75ad635d3fd1334`, equal to the oracle single partial
  trailer.
* **Canonical container pin.** The production `xsa_finish --assemble` path
  consumed the stitched 7-member group, an empty-fix carry copy (m13 repairs
  were already applied by the private stitch), the concatenated chi fragment and
  the folded trailer.  Output: **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**,
  **91,598,584 bytes** (`pin_exact=true`, byte-identical to the
  accepted 100 MB container pin `ee8d83b1…`; independent `cmp` against
  `/tmp/range-summary-100m/assembled.index` passed).  No forbidden row/sideband/
  transport/runs spool was written.

Canonical assembled members (all ten):

| Member | Bytes | Count | SHA-256 |
|---|---:|---:|---|
| m1 | 35,967,704 | 38,647,521 | `2e97605dd6a00b151091e45f39f092b28c26b59fb72c57373ade12d15ba4eecc` |
| m4 | 12 | 0 | `0da64314dec135e73e86cba36a52479f4664f4b2b93ae87c9ff1834e9456298e` |
| m5 | 13,679,143 | 29,716,347 | `48d4156c19ba66969b5b7524192315a72875b361fa7f6214a0dc4f0ee544128c` |
| m7 | 256 | 256 | `37b01d647470df1b5770e277427021b37465ea2c6d75e08d17ef4dda517b49d3` |
| m10 | 0 | 38,647,521 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| m11 | 4,830,960 | 603,868 | `cf383d1fe4b5d301e966fe4aeff89634a54cc47da3b313797d3ac75c5967981c` |
| m12 | 306,720 | 37,742 | `9caf232e24a36ea74acffae93e6a2f728e492716eb284f8cb5237dda55e84397` |
| m13 | 30,095,856 | 1,252,110 | `7e6c1bf1b8aa3bda6406f3be7df8b89a55c66843a4b0304699dea3a76b65e56c` |
| m15 | 37,192 | 16,556 | `d7103edb59054a004bceb1ecf54e179d6ff84129c0d1a5e535ab207217098667` |
| m20 | 6,680,272 | 100,000,503 | `16bd1dba34e7c79898a90c557d5eb1745fa6214df26085cd814d97322a7cbcf9` |

## 3. Edge cases, W30 selector parity and refusals

* **W30 selector parity.** Dispatch-mode prefix `[empty,0a)`: 78,718
  descriptors / 85,780 rows, 5,661,060 column bytes (0.0279 of columns), all
  compared fields (descriptors, rows, type/rank bounds/count, last included
  key) equal the W28 scan manifest (`mode=dispatch`).  Sampled full-partition
  bands (0, 4, 11) take W30 `stream_scan` because each band contains broad
  first bytes; every field still equals the shared selection manifest.
* **Equal-key closure.** A 2-band probe plan split at
  `K9=09090909097d0a0909` yields band0 3,021 descriptors / 3,354 rows,
  band1 95,431,495 / 99,997,149; band0 `first_excluded_key == K9` and band1
  `first_included_key == K9`, descriptors/rows partition exactly, `equal_split=false`.
* **Tiny and empty bands.** Prefix `[empty,02)` selects 9 descriptors / 9 rows
  and emits 10 rows (row 0 sentinel).  Empty and reversed intervals
  (`[0a,0a)`, `[0b,0a)`) refuse by name.
* **Continued runs.** The full 12-band byte cuts were all fresh, so a dedicated
  W29-proven adjacent probe `[empty,0a10)` + `[0a10,0a20)` was run through the
  modified lab: band A ends `continue` (467,974 rows, carry `open=1`,
  `boundary_fresh=0`, run_base 248,690), band B consumes the open carry
  (`carry_in_open=true`, row_base/run_base continuity), and forcing `fresh`
  is refused both by `carry-check` (`carry-out open=0 disagrees with state
  end_boundary continue`) and by the next manifest (`carry open=0 disagrees
  with previous end_boundary`).  The full 12-band plan's fresh boundaries are
  also covered by the W29 adjacent-pair receipt.
* **Terminal/END and final carry.** The final band manifest ends `terminal`,
  the writer's `to==n` carry has the product `open=1/boundary_fresh=1/code=0`
  artifact (relaxed only for terminal state in the private checker), and the
  terminal state is refused as a middle-band carry-in seed (`terminal/pending
  states cannot seed`).
* **Refusal matrix (`refusals.txt`, 25 checks).** Runtime
  gates (both macros); manifest magic `XSBANDM1`/v1, boundary schema v1,
  `closure_ok=false`, `equal_split=true`, `row_end` mismatch; state magic
  `XSBANDB1`/v1, state version 3, non-adjacent `key_hi/key_lo`, row-continuity
  discontinuity, terminal seed; selection magic/version corruption; carry
  `ROWLEDG1`, version 3, unknown magic, row_base, code; corrupt m1 block
  directory in the N-way stitch; `ROWLEDG1` in the final stitch carry; forced
  fresh at a continued boundary; interval empty/reversed.

## 4. Measurements (honest local vs global, working set, gaps)

The global oracle is a single full-corpus View/Route(146 bands, target 1M)/Emit
+ single-group writer/context (not a matched full-build speed claim).  Local
emission ran the 12 lexical bands sequentially.

| Metric | Local multi-superband | Global oracle / build | Ratio / note |
|---|---:|---:|---|
| local metadata sum | 6,275,132,120 B | 58,258,522 B view scratch | **107.7×** (per-band peak 570,459,232 B) |
| local postings sum | 73,106,040 B | 115,373,840 B posting extent | 0.634× |
| pages sum | 8,949,384 B | 765,144 B | per-band local pages |
| arena sum | 4,580,856,768 B | 96,000,000 B | per-band arena allocated sequentially, max band arena 457,837,200 B |
| local emit wall sum | 268.71 s | 181.98 s | sequential bands; expand 224.89 s, view 38.29 s, route 5.53 s, rank-map 35.54 s |
| max RSS per local band | 1,268,148 KiB | 267,264 KiB | global oracle emit max RSS |
| carry files | 534,944 B (12 files) | — | final cross-band repairs 1752; total fixes 10,510 |
| chi raw fragments | 237,730,776 B | 237,730,776 B | byte-identical union |
| chi chunks | 26,242,512 B | 26,242,512 B | union equal |
| tail partials | 12,598,504 B | 12,573,032 B | fold equal |
| selection files | 1,329,240,017 B | — | 23,735,396 `(band,type)` records; 1 shared scan |
| working disk before final | 2,403,289,852 B | — | selection + groups + oracle/local chi + tails |
| final container | 91,598,584 B | canonical pin 91,598,584 B | exact |

Honest remaining gaps:

1. **Local metadata is far above the global View scratch in aggregate
   (107.7×).**  Every band still builds its
   own `SuperbandView` rank map from one inverse + one parse sequential pass
   (rank-map sum 35.54 s), and whole head-rank groups
   of shared types are duplicated across bands that touch different offsets.
   A shared/persistent rank metadata cache (W32-style shared type groups) is not
   implemented; per-band metadata peaks at 570,459,232 B.
2. **W30 selector does not avoid broad-partition rescans by itself.**  Every
   full-partition band contains a broad first byte, so W30 `Selector` falls back
   to `stream_scan` (verified on sampled bands with exact parity).  The shared
   single-pass multi-band selection avoids per-band full-vocab rescans, but its
   exact selection files are large (1,329,240,017 B;
   23,735,396 records at 56 B each); compact delta-coded/streamed
   selection storage is not implemented.
3. **1 GB full-corpus pin not attempted in this budget.**  The gate supports
   `--profile 1g` with the same protocol, but local sequential expand alone
   projects to ~10× this run's 269 s (~45 min+), plus
   global oracle (~30 min+), 10× selection/group disk and W30 refinement passes;
   W28/W29/W30 1 GB partial evidence is unchanged.  No 1 GB full pin is claimed.
4. **All full-partition key cuts were fresh.**  Continued mid-run boundaries are
   proven only by the dedicated W29-proven two-band probe (and forced-fresh
   refusals); a full corpus partition that cuts inside a run is not exercised.
5. **Private stitch/assembly glue.**  The N-way stitch is private lab code; the
   product assembler refuses non-last groups whose run count is not a multiple
   of 1024.  The assembly path therefore passes the production assembler a
   single synthetic stitched group plus an empty-fix carry copy; no product
   command or default path was changed.
6. **No product activation.**  No default path, public command, pin, journal v4,
   chi-only writer, tail-v2 contract or accepted artifact changed.

## 5. Lean invariants

`lean/LexicalSuperband.lean` adds W33 core-Lean invariants (no Mathlib, no
`sorry`): contiguous band list ends at `start + total rows` (no gaps/overlaps),
full-corpus coverage `bandRowsTotal = n+1`, carry run-base additivity, terminal
band has no continuation, and finite band budget shape.  `lake build
LexicalSuperband` passes; `#print axioms` shows only core `propext` for the two
inductive list lemmas and no axioms for the arithmetic lemmas
(`lean-build.log`, `lean-axioms.log`).

## 6. Reproduce

```
python3 xsa/tests/lexical_superband_full_gate.py --profile 100m \
  --target-rows 10000000 --w30-parity-bands sample \
  --raw /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw \
  --map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map \
  --columns /tmp/range-summary-100m/columns \
  --xsa /tmp/w27-target-opt/release/xsa \
  --xsa-finish /home/erikg/.cache/xsa/247450338ea4e8071eaf4e7623d7ffd9036d0481eab3f72abcbffeb2ab8e4a9d/xsa_finish \
  --work /tmp/w33-full-100m --evidence <this-dir>
```

Regression: `W29 lexical_superband_middle_gate.py --compile --no-view-oracle
--no-paged` passes (`w29-regression.log`) and `W28 lexical_superband_gate.py
--compile` passes with 0 view mismatches (`w28-regression.log`).

Fixture: 100 MB raw SHA-256 `3c965f581b46ba72abfd7fee7a0ce2efac5a61cd4dc5725e9253dcebcccc2383`,
columns `/tmp/range-summary-100m/columns`.  Evidence: `summary.json`,
`refusals.txt`, `commands.txt`, `plan.json`, `selection-summary.json`,
per-band manifests/states and stage stderr logs; `source.sha256` lists the
prototype source hashes.
