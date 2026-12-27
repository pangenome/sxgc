# Code Context

Read-only design scout at repo `/home/erikg/sxgc`, main `a16e7875` (W4 integrated). No edits, builds,
1 TB runs, or asset mutation were performed. All byte formulas below are integer projections; measured
W4 facts (24,270,243 positions on 100 MB, avg stride 30.9, median window 30, max 1132, active mass
5.67N depth-visits to `PREFIX_CUTOFF=64`, residual Normal 0.29%N = 70,194, max group 64, 2.58M groups
at depth 3 on 100 MB) are taken from the task/parent brief and the W4 receipt; they are not stored in a
committed receipt at `a16e7875`, so treat the linear 1 TB/100 GB scaling as an estimate to be measured
on the 1→10→100 GB ladder before any 1 TB launch.

## Files Retrieved

1. `gates/receipts/architecture-b/token-space-index/1tb-wave4-integration/README.md` (lines 1-32) —
   W4 integration status, exact S3 ledger (`2,484,590,573,657 B` 1 TB / `246,970,668,773 B` 100 GB),
   1 TB S3 resident (`176,381,236,055 B`, 164.27 GiB, > 32 GiB default credit, < 256 GiB 1 TB credit),
   remaining blocker statement (Normal-leaves gather, group explosion, dense-id overflow).
2. `gates/receipts/architecture-b/token-space-index/1tb-wave3-integration/README.md` (lines 1-54) and
   `.../1tb-wave3-integration/identity.json` (lines 95-125) — W3 p-ordered sweep landed, fused deep
   refinement NOT implemented; `xstk2-1tb-v1` values (`memory.max` 512 GiB, ledger cap 2.8 TB, S3 credit
   256 GiB, output 700 GB, wall 432 ks, required free 3,347,132,842,044 B).
3. `xsa/src/symbol_expansion.rs` (lines 39-40, 944-960, 1104-1210, 3360-3440, 3685-3835, 4220-4270,
   4290-4335, 4539-4615, 4686-4748, 4751-5130, 5131-5405, 5413-5620) — exact order law, `win_len`,
   `OccCursor`/`QCursor`, `layer_nbuckets`, `route_has_prev`, `S3Ctx`, `sort_slice`, `sort_leaf`,
   `child_kind_of`, W3/W4 route+partition+leaf engine, ledger/resident checks and emit loop.
4. `xsa/src/bounded.rs` (lines 24-54, 70-135, 187-250, 408-487, 1434-1535) — provisional caps/default
   profile, `xstk2-1tb-v1`, `projected_mk`, `projected_output_bytes`, `projected_wall_s`,
   `charge_stage_ledger` (S3 `route_phase = 64 + 5N + 8m`), 100 GB/1 TB ledger tests.
5. `gates/xstk2_1tb_cgroup_runner.py` (lines 185-205) — runner mirror of S3 ledger formula/geometry.
6. `gates/receipts/architecture-b/token-space-index/1tb-wave2-integration/scouts/s3-io-redesign.md`
   (whole file) — prior scout: O0-O6 candidate analysis, 1 TB geometry/resident decomposition, random
   I/O lower bound (`~N*4096 = 1.004 PB`), PFP phrase ratio `owned_distinct_strides=0.9745` (A10).
7. `docs/1tb-cap-profile.md` (lines 45-135, 185-220) — profile admission/refusal order, cgroup page-cache
   caveat (file cache counts against `memory.max`), operator decision points.
8. `xsa/src/bounded.rs` tests and `xsa/src/symbol_expansion.rs` tests (lines 6514-6550, 6948-7085) —
   reference-equivalence harness (`expand_owned_offsets`) and 1 TB resident/ledger pins.

## Key Code

### Exact order law (must be preserved bit-for-bit)

`KeyCtx::cmp_from` (`xsa/src/symbol_expansion.rs:949-980`) / `S3Ctx::cmp_from`
(`:4293-4324`): compare `Q[p+k]` for `k < min(win_len(p),win_len(q))`; if equal to the shorter end,
compare `win_len(p)` vs `win_len(q)`; then `succ[occ(p)]` vs `succ[occ(q)]`; then `p`.

`win_len(p)` (`:3685-3689`, mirror `:944-947`):
```rust
let end = occ_start[occ + 1] + if occ == terminal_occ { 0 } else { PFP_W };
end - p
```
with `PFP_W = 8`. `win_len` is resolved in O(1) amortized from resident `occ_start` through the monotone
`OccCursor` (`:3729-3757`) because the stream is globally p-ascending.

MSD bucket/child kinds (`layer_nbuckets :4225`, `child_kind_of :4713-4741`, `route_has_prev :4247`,
`child_carries_prev :4257`): `Normal{depth,stage}` bucket 0 = Eof (window ended at `depth`), else
`stage 0` = high symbol digits, `stage 1` = low byte, then `depth+1, stage 0`. Eof runs distribute over
`succ_bytes = s3_succ_bytes(m)` (`:4706-4709`, 3 B at 100 MB, 4 B at 100 GB, 5 B at 1 TB) using only the
resident `succ` array; final Eof child becomes `Emit`. Groups that terminate at `PREFIX_CUTOFF=64`
(`:39`) or `SORT_LEAF=32` (`:40`) use the exact comparator (`sort_leaf :4686`, `LeafView::cmp_slots_err
:4360-4435`).

### Current W3/W4 engine (the thing being replaced)

`write_layer_routes` (`:4751-4929`) heap-merges per-parent segments in p-order, writes **one route file
per parent** (`process_layer :5131-5187`, `ctx.route_dir.join("r{i}.rt")`), accumulates per-(parent,
bucket) counts, and `partition_parent` (`:4933-5129`) scatters into per-parent packed leaf/run files.
`Node` work-list (`:4131-4170`) keeps one descriptor per group and is maintained in final-rank order
(`expand_streaming_impl_with_profile :5413-5615`). `process_leaf` (`:5260-5390`) pre-gathers
`S3_WINDOW_SYMS = 65` symbols + `sym_prev` per Normal leaf position via `ctx.q.fill(p-1, ...)`
(`:5316-5338`), which is the ~1 PB random gather blocker.

### Caps and ledger (current)

`xsa/src/bounded.rs:25-54`: default `XSTK2_OUTPUT_CAP_BYTES=80 GB`, `SCRATCH_LEDGER_CAP_BYTES=256 GB`,
`STAGE_RSS_CREDIT_BYTES=32 GiB`, `TREE_RSS_CAP_BYTES=256 GiB`, `WALL_CAP_S=24 h`,
`POSITION_LEAF_MAX=2,097,152`. `CAP_PROFILE_1TB_V1` (`:108-120`): output 700 GB, ledger 2.8 TB, S3
credit 256 GiB, tree 512 GiB, wall 432,000 s, free floor 3,347,133,229,458 B.

`charge_stage_ledger` S3 (`:452-458`):
```text
q_col      = 64 + 4N                       (sigma=100,280 -> 4 B/symbol)
l1_columns = (64+5m) + (64+10k) + (64+5m)  (5 B ids/inv once m,k > 2^32)
route_phase= 64 + 5N + 8m                  (W4; 5 B/symbol route + carried sym_prev)
samples    = ceil(N/64)*8
perm_bitmap= 32 + ceil(N/8)
docs       = 32 + 16D
```
At 1 TB (`N=245,114,326,870`, `m=7,925,043,000`, `k=7,205,311,300`, `D=161,197,670`) this reproduces
`2,484,590,573,657 B`; at 100 GB (`N=24,559,852,098`, `m=794,063,213`, `k=758,789,866`,
`D=16,119,767`) it reproduces `246,970,669,027 B` (receipt pins `246,970,668,773`; 254 B constant
difference).

## Architecture

```
Q.ids (4N) + PFP L1 (parse/typemeta/inverse)
        |  OccIndex (occ_start, 8(m+1)) + succ (8m) resident
        v
S3 layer-synchronous MSD sweep
  root Normal{0,0}
    -> write_layer_routes (p-ordered global heap merge; sequential Q/occ cursors)
    -> partition_parent (stable scatter by bucket, per-parent segments)
    -> per-parent Eof/Normal/leaf nodes in final-rank work-list
  Eof layers: succ bytes only, no Q; sym_prev carried
  Normal leaves: pre-gather 65-symbol windows from Q  <-- ~1 PB random gather
  emit: sequential BWT[r]=Q[p-1] (wrap TERM), SA[r%64]=(p+1)%N, counts, sha256
```

The global ordering is produced by: group prefixes are in lexicographic order; bucket 0 (Eof) sorts
before any symbol; within an equal-window group order is `(succ, p)`; residual tie at depth 64 uses the
exact comparator. Any replacement must preserve this permutation, not merely the set of positions.

### Design memo: eliminating the Normal-leaf random Q-window gather

#### What the W4 measurements imply

From the probe on 100 MB (`N0=24,270,243`), linear scaling (`1 TB/N0 = 10,099.4`, `100 GB/N0 = 1,011.9`):

| quantity | 100 MB measured | 100 GB projected | 1 TB projected |
|---|---:|---:|---:|
| depth-3 groups | 2.58e6 | 2.61e9 | 2.606e10 |
| active depth-visits to depth 64 | 5.67 N | 1.392e11 | 1.390e12 |
| residual Normal at depth 64 | 0.29% N = 70,194 | 7.12e7 | 7.11e8 |
| max residual group | 64 | 64 | 64 |
| avg occurrence stride / median window | 30.9 / 30 | — | — |
| max window | 1132 | — | — |

Consequences:
- The only way to avoid random window gather for a Normal position is to read its continuation symbols
  in the **layer-synchronous p-ordered sweep**; each active position costs one sequential Q symbol read
  per depth and the measured total is `~5.67N` position-visits (not `mean_window*N ~31N`).
- At 1 TB the active frontier can reach `~2.6e10` to `~1e11` groups at depths 3-4. Any design with
  per-group inode/descriptor/heap/route-file state is dead (even 64 B/group is 1.6-6.4 TB).
- Order-preserving composite ids (`parent_id*F + bucket` with `F=256/512` or per-symbol `sigma`) fit u64
  only through about 3 symbols at 1 TB (`~35+17` bits at depth 3, overflow at depth 4). Dense renumbering
  is mandatory, but a **global external sort** of `~1e11` keys is not affordable under the 2.8 TB ledger
  (see option 1 below).
- Residual gather of only 0.29% N is acceptable: ~7.1e8 positions at 1 TB (~2.9 TB of 4 KiB pages if
  random; less if p-batched), well under the 1 PB blocker.

#### Candidate comparison

All formulas use `N` symbols, `m` occurrences and `G_active` active groups. Reference 1 TB numbers:
`Q=4N=980.46 GB`, `L1=151.30 GB`, `samples+bitmap+docs=63.86 GB`; 100 GB: `Q=98.24 GB`,
`L1=13.18 GB`, `samples+bitmap+docs=6.40 GB`. `nvme2` free 4.5-4.9 TB; cgroup `memory.max` 512 GiB;
1 TB profile ledger cap 2.8 TB; default 100 GB ledger cap 256 GB.

**Option 1 — flat p-ordered residue stream + dense ids + external renumbering.**
One p-ordered stream per layer `(delta_p varint, dense gid w_d bytes)`; renumber by external radix sort
of all nonempty composite child ids whenever `max_id * F` would overflow u64.
- Key array `8*K` bytes; 2-bank radix peak `16*K`; one renumber I/O ~`4*8*K = 32K` bytes; mapping table
  `8*K` bytes (also needs partitioning the active stream by id high bits to apply without random lookup).
  At depth-3 `K=2.606e10`: keys 208.5 GB, 2-bank peak 417 GB, I/O 834 GB, mapping 208 GB. At `K=1e11`:
  keys 800 GB, 2-bank peak 1.6 TB, I/O 3.2 TB, mapping 800 GB. With active stream (~6.5N = 1.59 TB)
  and Q (0.98 TB) live, peak is ~2.9 TB at `K=2.6e10` and ~3.6-4.1 TB at `K=1e11` (`>2.8 TB ledger`,
  borderline against 4.5 TB free). Renumbering recurs every ~2.5-3.5 symbols while ids approach u64.
- 100 GB (`K=2.61e9`): keys 20.9 GB, peak 41.8 GB, I/O 83.5 GB per renumber — fits 256 GB.
- Verdict: **reject** at 1 TB as specified (external sort + mapping + repeated renumbers exceed ledger and
  are unnecessary); keep only the bounded-fanout renumbering technique from option 2.

**Option 2 — multi-level radix partition with bounded fanout (layer-synchronous, recommended core).**
Keep the flat p-ordered residue stream, but partition **by high bits of dense parent id** with bounded
fanout `P=2^pbits` (e.g., 4096, `pbits=12`). For each partition in parent-id order:
- partition file preserves p order (stable append);
- read one partition into memory, radix-sort its records by `(low_parent_id, bucket)` — which is exactly
  the child lexicographic order restricted to that parent range;
- accumulate child counts/sizes, assign **dense child ids in global lexicographic order** using a running
  offset passed from partition to partition (no global sort, no composite-id overflow: ids are renumbered
  every layer into `[0, G_{d+1})`);
- write the next layer's p-ordered active files (per partition, re-sorted back by p — still in memory),
  or fuse the next P-way p-merge directly;
- resolved leaves get their exact rank base = parent base + sum of preceding sibling sizes, so leaf runs
  are produced in strictly increasing base order per layer; store per-layer run spools `(base delta,
  len, symbols)` and k-way merge the ≤~65 sorted layer spools into final rank order at the end.
- Dense ids require no global external sort and no `u64` composite: at 1 TB `G=2.6e10` gives `w=5 B`,
  `G=1e11` gives `w=5 B` (37 bits); partition low bits are ~2.9-3.3 B; per-partition keys
  `C_d/P <= 2.6e7` for `G=1e11`, ~51 MB in memory. Per-partition records `A_d/P <= 6.0e7`, ~1 GB
  workspace at 16 B/record; 16 workers ~16-24 GB anon.
- Peak scratch formula (live active/spool + partitions + descriptors):
  `P3 = q_col + fixed + max_d(A_d * r_d) + desc_d`, where `r_d` is the per-position active+route/spool
  coefficient (~5.4 B at depth 1, ~6.5 B worst at depth 3), and `desc_d ~ 4 B * G_active(d)` (compressed
  base-gap + size descriptors processed in slices, peak roughly one to two layers of descriptors).
  - 1 TB, depth 1: `5.4N=1.324 TB` + Q `0.980` + fixed `0.064` = **2.37 TB** (L1 retired early).
  - 1 TB, depth 3: `6.5N=1.593 TB` + desc `~0.10-0.15 TB` + Q `0.980` + fixed `0.064` =
    **~2.74-2.79 TB** (L1 retired). Tight but ≤2.8 TB. If `G_active` reaches 1e11 (desc ~0.4-0.8 TB),
    peak ~3.0-3.2 TB → explicit cap review needed. If PFP L1 is not retired early, add `151 GB` and
    depth 3 exceeds 2.8 TB.
  - 100 GB, depth 1: `5.4N=132.6 GB` + Q `98.24` + fixed `6.40` = **237.2 GB** (L1 retired) < 256 GB.
  - 100 GB, depth 3: `6.5N=159.6 GB` + desc `~10-16 GB` + Q `98.24` + fixed `6.40` =
    **274-281 GB** > 256 GB default. Bit-packing (`r_d≈5.5 B`, desc ~10 GB) gives ~255 GB, marginal;
    otherwise the default 100 GB ledger cap needs a reviewed amendment (or proof on the ladder that
    `A_d*r_d ≤ 5.5N` and descriptors ≤10 GB).
  - S3 resident anon: drop the 16×`leaf_max`×384 pre-gather workspace (12.3 GB at 100 GB, 13.0 GB at
    1 TB) and per-parent route/segment/heap descriptors; add P buffers (256 MB) and per-worker partition
    workspace (~15-25 GB worst). 1 TB resident ≈ `176 - 13 + ~25 = ~188 GB` < 256 GiB S3 credit;
    100 GB resident ≈ `29.5 - 12.3 + ~3-5 = ~20-22 GB` < 32 GiB default credit (0.65 B/symbol headroom
    issue removed).
- I/O and wall: per active visit ~`read active (6.5B) + write route partition (6-7B) + read route
  partition (6-7B) + write next active (6.5B) ≈ 25 B`; `5.67N = 1.39e12` visits → ~35 TB sequential,
  plus Q sequential reads (≤~4N per dense layer, ~4-6 TB total), Eof ~0.8 TB, descriptors ~0.8 TB,
  leaf spool ~2 TB → **~40 TB sequential**. At 1-2 GB/s sustained → **~5.5-11 h** S3-attributable I/O
  lower bound, before in-memory radix/sort CPU and host load. This is well below the 120 h 1 TB build
  wall cap but must be calibrated on the 1→10→100 GB ladder and folded into `projected_wall_s`.
  No corpus-scale random Q I/O; only depth-64 residual ~0.29%N random/p-batched (~2.9 TB, ~0.8 h at
  1M IOPS).
- Exactness: every layer still routes by `key = 0 if win_len<=depth else Q[p+depth]+1` in parent-major
  bucket order; Eof/Emit use `succ` only; residual uses `S3Ctx::cmp_from`/`sort_leaf`; leaf runs are
  merged by exact base. Output permutation, BWT symbols, SA samples, TERM/SEP counts and digests are
  identical by construction. No new algorithm path, no sharding, no env flag.
- Verdict: **recommend this lane** ("S3-LAYERFLAT"): flat p-ordered residue + bounded-fanout radix
  renumbering (technique from option 2) + per-layer leaf-run spools.

**Option 3 — delimiter/trie streaming.**
A trie over distinct window prefixes needs one node per distinct prefix per depth, ~`sum_d G_d`, with
child maps and parent links. At 1 TB that is `~1e11` nodes × ≥16 B = ≥1.6 TB of node metadata, plus
random node updates during insertion; in-band delimiters are not safe by construction for the byte
alphabet (`NOTE_FROM_EMENDER_DOCUMENT_BOUNDARIES.md:17-25`) and token `SEP` recurs. It also does not
solve the sequential-Q requirement unless layered like option 2. **Reject** (metadata and random I/O;
same group-count problem but worse locality).

**Option 4 — alternative PFP succ/phrase-based.**
Previous scout measured `owned_distinct_strides/N = 2,393,229,742 / 2,455,979,818 = 0.9745` (A10,
`a10-global-xstk2-gate-w122/checks.json:1617`). At 1 TB ~`2.39e11` distinct phrase suffixes ⇒ 8 B keys
=1.91 TB, 2-bank external sort ≥3.8 TB; at 100 GB ~2.4e10 keys =192 GB, sort ≥384 GB > 256 GB default.
It also must prove that replacing the exact 65-symbol window (which compares `PFP_W=8` lookahead symbols
before falling back to `succ`) by phrase `succ` rank is order-equivalent; that equivalence is not proven
and would risk exact-output divergence. **Reject** for the near-random token parse; revisit only if a
future parse has a large phrase-repeat ratio materially below 1.

**Option 5 — external suffix sorting (prefix doubling / SA-IS).**
Two N-item u64 arrays (`rank`, `SA`) = `2*N*8 = 3.92 TB` at 1 TB (same order as the verifier's full
3.9218 TB scratch), ~38 rounds × multiple radix passes ⇒ hundreds of TB sequential I/O; at 100 GB
0.39 TB arrays already exceed the 256 GB default. It is a second algorithm path replacing PFP entirely.
**Reject** (scratch, I/O, and one-product-path incompatibility).

#### How dense group-id ordering is assigned without a huge external sort

1. Parent ids at layer `d` are dense `[0, G_d)` in exact lexicographic prefix order.
2. During the fused p-sweep, each active record gets child key `c = (parent_id, bucket)` and is appended
   (stable, preserving p) to logical partition `k = parent_id >> (bit_width(G_d) - pbits)` using one
   packed segment with `P=4096` logical buckets and bounded 64 KiB per-bucket buffers (256 MB total),
   not per-bucket inodes.
3. Partitions are processed in increasing `k`. Inside partition `k`, parent ids are a contiguous range;
   radix-sorting records by `(low_parent_id, bucket)` yields children in exact global lexicographic order
   for that range. A running counter carried across partitions assigns dense child ids globally.
4. Leaf vs active is decided from the partition-local child count (`count <= 1`, Eof/Emit, or
   depth==64); active children get dense ids and a `(base, size)` descriptor; leaves get
   `base = parent_base + preceding-sibling sizes` and are written as sorted runs to the layer spool.
5. No `u64` composite id ever reaches depth 4: ids are renumbered to `[0, G_{d+1})` every layer, so the
   maximum id is `G_{d+1} ≤ N` (38 bits at 1 TB). Memory for per-partition distinct keys is
   `O(G_{d+1}/P)` (≤51 MB even at `G_{d+1}=1e11`), and per-partition records `O(A_d/P)` (~1 GB worst).

#### Exact semantics checklist for the implementation

- `win_len` from resident `occ_start` with monotone `OccCursor` on p-ascending active files; no `wcap`.
- `bucket = 0 if win_len<=depth else Q[p+depth]+1`; stage-0 high / stage-1 low byte split exactly as
  `layer_nbuckets`/`child_kind_of`; Eof bucket precedes symbol buckets at each internal node.
- Eof/Emit: `succ_bytes = ceil(bit_width(m)/8)` (3/4/5 B at 100 MB/100 GB/1 TB), order by `(succ, p)` only;
  capture `sym_prev` once and carry for succ-resolved leaves; never read Q for Eof bucket selection.
- `PREFIX_CUTOFF=64`/`SORT_LEAF=32` unchanged; residual Normal groups at depth 64 (0.29% N, max 64) use
  exact `S3Ctx::cmp_from`/`LeafView` comparator with window gather limited to those positions; any
  `win_len > 64` shared-prefix case retains the existing fallback.
- Leaf bases are exact rank offsets (parent base + preceding-sibling sizes); within a leaf sort exactly
  before writing its run. Layer spools are sorted by base and disjoint; a final k-way merge over layer
  spools emits `BWT[r]=Q[p-1]` (wrap `Q[N-1]=TERM`), SA samples `(p+1)%N` at `r % 64 == 0`, and C-table
  counts. Keep TERM=1, SEP=D, permutation bitmap, cross-leaf strict comparator check and `bwt_sha256`.
- retire PFP `parse.u64`/`typemeta`/`inverse` **before** the flat phase (only `occ_start`, `succ`, Q are
  needed) so the scratch ledger can drop the 151 GB L1 term at 1 TB / 13.2 GB at 100 GB.

#### Implementation seams

- `xsa/src/symbol_expansion.rs`:
  - Replace `write_layer_routes` (`:4751`), `partition_parent` (`:4933`) and the per-`Node` scheduler in
    `expand_streaming_impl_with_profile` (`:5413-5615`) with a flat layer scheduler + bounded-fanout
    partition/renumber module. Keep `layer_nbuckets` (`:4225`), `child_kind_of` (`:4713`),
    `sort_slice` (`:4539`), `sort_leaf` (`:4686`), `process_leaf`/`LeafView` for residual leaves,
    `OccCursor` (`:3729`), `QCursor` (`:3759`), `capture_sym_prev` (`:5207`).
  - Add per-layer leaf-run spool writer and final k-way merge into the existing sequential emit loop
    (`bwt_writer`, `samples_writer`, counts/hash around `:5550-5620`).
  - Rewrite `s3_resident_bytes` (`:3404-3428`) to remove `leaf_max*384` pre-gather workspaces and
    per-parent route/segment/heap/descriptor terms; add P buffers + per-worker partition workspace.
  - Rewrite the ledger/resident checks (`:5439-5488`) and retire L1 files after `OccIndex::build`/`succ`.
- `xsa/src/bounded.rs`: replace S3 `route_phase` (`:452-458`) with the flat formula (parameterized by
  `A_d`, record widths, `G_active`, descriptor bytes); update `CAP_PROFILE_1TB_V1` (`:108`) and either
  keep or explicitly amend default caps; update the 100 GB/1 TB ledger tests (`:1434-1535`).
- `gates/xstk2_1tb_cgroup_runner.py:185-205`: mirror the exact new S3 formula/geometry and re-run
  `--mode plan/self-test` (no `run`).
- `docs/1tb-cap-profile.md` (§4-5, §8): update formulas; record operator decision for 100 GB default and
  any 1 TB ledger version bump.

#### Required tests / validation (no 1 TB run)

1. Extend `streaming_expansion_matches_naive_order_in_memory_and_external`
   (`xsa/src/symbol_expansion.rs:6514-6550`, `6948-6978`) with tiny `P` (forced partition splits) and
   forced deep sweeps; assert byte-identical BWT, samples, `bwt_sha256` vs `expand_owned_offsets`.
2. Add unit tests: dense child ids strictly lexicographic and never overflow u64 at synthetic
   `G > 2^32` / `1e10` (synthetic counters, no corpus); partition p-order stability; leaf-run spool merge
   reconstructs exact rank order with holes; Eof/Emit leaves resolve with zero Q access; depth-64
   residual comparator with long (>64) equal prefixes; duplicate-position refusal.
3. Pin exact identities: A3 `69fb6de6…`; 100 MB token build `62,395,272 B` / `39bf09c4…`; A10 `9b8e8748…`;
   1 GB/10 GB SXI2 pins; guard effective_forbidden=0; no new token/XSTK2 class-iii hits.
4. Add profile/ledger tests asserting the new 1 TB and 100 GB S3 formulas, fail-closed refusals, and the
   measured 100 MB/1 GB/10 GB ladder scratch/RSS/wall before any 1 TB authorization.
5. Confirm no mmap of large scratch (cgroup `memory.max` charges file-backed page cache too,
   `docs/1tb-cap-profile.md:185-200`); use pread with bounded buffers and hole-punch consumed prefixes.

#### Decision on 100 GB default caps

- **Cannot be assumed to remain unchanged.** Default 100 GB S3 ledger is already 246.97 GB of 256 GB;
  the flat design at depth 3 estimates ~274-281 GB unless L1 is retired early **and** records are
  bit-packed to ~5.5 B/position and descriptors ≤~10 GB (then ~255 GB, only ~1 GB margin). With
  `G_active` at the upper bound or any extra workspace the default 256 GB cap refuses by name.
- Recommendation: implement with L1 retirement + bit-packed records, measure on 100 MB/1 GB/10 GB, and
  if 100 GB peak > ~250 GB, request an explicit reviewed amendment (e.g., a versioned 100 GB profile
  with a documented 280-320 GB ledger and matching S3 credit) rather than silently relaxing constants.
  The 1 TB `xstk2-1tb-v1` ledger formula must be rewritten regardless (`route_phase` 5N+8m is obsolete).

#### Residual risks / open questions

- W4 100 MB measurements are not in a committed receipt at `a16e7875`; the `1e10-1e11` group count and
  `5.67N` active mass are linear projections. The real 1 TB `G_active` could push descriptors above the
  2.8 TB ledger (upper bound ~3.0-3.2 TB); this determines whether the 1 TB ledger needs a version bump
  and whether nvme2 free floor (currently 3.347 TB reference) is sufficient.
- Per-layer 100% random residual at depth 64 (~7.1e8 positions, ~2.9 TB if random pages) plus any
  larger-than-expected group tail should be measured on the 10/100 GB ladder; continuing the sweep past
  64 is an alternative but changes the exact cutoff path and wall.
- Host load/page-cache refaults and cgroup `memory.max` (file cache counts) are uncalibrated at 1 TB;
  the 5.5-11 h I/O lower bound assumes ~1-2 GB/s sequential and no host contention.
- Dense-id descriptor encoding (`base gap + size`) must be proven exact for large groups (sizes can
  exceed 2^26 for SEP-common prefixes); use varints or explicit width classes and charge them.
- Eof `succ_bytes` grows 3→4→5 from 100 MB→100 GB→1 TB, adding Eof layer visits and ledger terms not
  covered by the 5.67N Normal measurement.
- The 512 GiB cgroup is not an anonymous-only limit; large scratch reads can refault. Keep partition
  working sets bounded and avoid whole-file mmap.

#### Operator decision points

1. Approve the S3 algorithm lane (`S3-LAYERFLAT`: flat p-ordered residue + bounded-fanout dense
   renumbering + layer-run spools) and authorize implementation/unit+100 MB/1 GB/10 GB ladder work.
2. Approve or reject a versioned **1 TB S3 ledger rewrite** (new flat formula; estimate 2.7-3.1 TB) and
   the associated `xstk2-1tb-v1` version bump/operator review; confirm nvme2 free floor.
3. Decide whether 100 GB default caps remain (requires accepted ladder evidence ≤~250 GB with L1
   retirement + packing) or approve an explicit reviewed 100 GB amendment.
4. Confirm wall calibration/review on the 100 GB build before any 1 TB run; no 1 TB build/verify/query is
   authorized by this memo.
5. Keep verifier order-lite decision D1-D6 separate; this memo does not alter verifier scope.

## Start Here

Open `xsa/src/symbol_expansion.rs` at `expand_streaming_impl_with_profile` (lines 5413-5615) and the
current per-parent path (`write_layer_routes` 4751-4929, `partition_parent` 4933-5129,
`process_leaf` 5260-5390), then `xsa/src/bounded.rs` `charge_stage_ledger` (408-487) and
`CAP_PROFILE_1TB_V1` (108-135). That is the exact seam where the flat layer scheduler replaces per-parent
route files/descriptors and where the Normal-leaf gather (`:5316-5338`) is eliminated.