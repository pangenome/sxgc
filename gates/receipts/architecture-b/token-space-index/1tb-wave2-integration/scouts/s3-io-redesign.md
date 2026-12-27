# S3 external-I/O redesign — design scout memo (1 TB Pile-prefix, 512 GiB cgroup)

**Scope:** read-only design scout. No edits, builds, asset mutation, or 1 TB runs.
**Base:** task said main `6023d6c2` (wave-1 + wave-2 A S3). While scouting, main advanced to
`fd7af76b` ("S2: geometry-derived pfp_lift workspace grant and exact 1TB charges"); S3 code
is unchanged (only line numbers shifted +6..8 and `InvView` open helper moved). Citations
below are line numbers at `fd7af76b`; all S3 behavior described is identical at `6023d6c2`.

---

## 1. Baseline (W2-A) audit — exact 1 TB numbers

Geometry used: `N=245,114,326,870` symbols, `m=7,925,043,000` occurrences,
`docs=161,197,670`, `Q.ids=980,457,307,480 B` (4 B/symbol, sigma=100,280),
`wcap=245,114,326,902 B`, `succ=63,400,344,000 B`.
PFP dictionary size `k` is ~7.21e9–7.57e9 (1 TB accounting test uses `k=7,205,311,300`,
`xsa/src/bounded.rs:1162`; `projected_mk(N)` gives `m=7,925,078,821`,
`k=7,572,955,667`, `xsa/src/bounded.rs:143`). With 5-byte packed PFP columns
(`width_for`/`column_width` support u40: `xsa/src/build_pfp/columns.rs:12`,
`xsa/src/bounded.rs:114`), PFP L1 = `parse 39.63 GB + typemeta 72.05 GB + inverse 39.63 GB
= 151.30 GB` (k=7.205e9; 155.0 GB at projected k).

### 1.1 Current resident (anonymous) charge — fits 512 GiB, refuses 32 GiB credit

`s3_resident_bytes` (`xsa/src/symbol_expansion.rs:3370-3388`) at 1 TB, 16 workers,
`POSITION_LEAF_MAX=2,097,152` (`xsa/src/bounded.rs:47`):

| term | bytes |
|---|---:|
| `occ_start` `(m+1)*8` | 63,400,344,008 |
| `succ` `m*8` | 63,400,344,000 |
| inverse-validate bitset `m/8` | 990,630,375 |
| block index `ceil(N/4096)*8` | 478,738,920 |
| permutation bitmap `ceil(N/64)*8` | 30,639,290,864 |
| Q/wcap pread caches `(4096+8)*(32768+8192)` | 168,099,840 |
| 16 leaf workspaces `leaf_max*384 + 2*sigma*36 + 4096` | 13,000,489,984 |
| **total** | **172,077,937,991 B = 160.26 GiB** |

Unit test pins this: `s3_1tb_resident_charge_is_bounded_under_512gib`
(`xsa/src/symbol_expansion.rs:5769-5783`) asserts `< 512 GiB` and `< 200e9`, and asserts it
is `> S3_RSS_CREDIT` (32 GiB, `xsa/src/bounded.rs:54`). So S3 currently **refuses at 1 TB
by name** at `xsa/src/symbol_expansion.rs:4679-4684` and `:4686-4692`.
Removing the 16 leaf windows would drop ~13 GB; the dominant anon terms are `occ_start`
and `succ` (126.8 GB).

### 1.2 Current scratch ledger — refuses the 256 GB cap

`charge_stage_ledger` S3 (`xsa/src/bounded.rs:314-327`):
`q_col 980.46 + L1 151.30 + wcap 245.11 + runs_or_bwt 980.46 + samples 30.64 +
perm_bitmap 30.64 + docs 2.58 = 2,421,190,229,657 B ≈ 2.42 TB (2254.9 GiB)`.
`SCRATCH_LEDGER_CAP_BYTES=256,000,000,000` (`xsa/src/bounded.rs:27`) → refused at
`xsa/src/symbol_expansion.rs:4686-4692`. Unit test `one_tb_counts_widen_pfp_columns...`
(`xsa/src/bounded.rs:1162-1185`) explicitly asserts this refusal ("accepted 256 GB scratch
cap is unchanged: 1 TB refuses by name").
For reference, S2's own parse scratch is ~583 GB and S1 ledger ~1.72 TB at 1 TB, so the
256 GB cap is a 100 GB-era cap that every stage refuses at 1 TB. Real filesystem free is
~4.8–5.1 TB on `/mnt/nvme2n1` (measured 5.1 TB avail here), so the physical headroom is
there but the declared ledger must be versioned.

### 1.3 S0 gates also refuse 1 TB today

`check_charged_budgets` (`xsa/src/bounded.rs:407-470`, called from
`xsa/src/token_build.rs:851-885`):
- projected output `projected_output_bytes(N)=621,830,535,836 B` (621.8 GB) > `XSTK2_OUTPUT_CAP_BYTES`
  80 GB (`xsa/src/bounded.rs:25,137`) → `TOKEN_INDEX_OUTPUT_CAP_REFUSED`.
- projected wall `projected_wall_s(N,16)=347,572 s` (96.5 h) > `WALL_CAP_S=86,400 s`
  (`xsa/src/bounded.rs:364-376`, expansion terms not divided by workers) →
  `TOKEN_INDEX_WALL_BUDGET_REFUSED`.
So a **versioned 1 TB cap profile** (output/scratch/credit/wall) is a prerequisite regardless
of S3 algorithm; this memo scopes only the S3 algorithmic/I-O blocker.

### 1.4 The real S3 blocker: random Q page access

Q is 4 B/symbol; its 4 KiB blocks hold 1,024 symbols → `N/1024 = 239,369,460` Q pages
(980.46 GB full scan). Every Q reader is `BoundedColumn` (`xsa/src/symbol_expansion.rs:
1917-2079`) over one shared 32,768-slot (128 MiB) direct-mapped cache
(`:1904-1913`). Two random-access patterns dominate:

1. **`distribute_run` symbol digit.** `feed` reads `ctx.wcap_at(p)` (line 4408) and
   `ctx.q.get(p + depth)` (line 4416) once per position. Positions in a run are ascending
   (`LebReader`, delta-varint, `:3711-3778`), but a run's positions are prefix-partitioned
   and scattered over the whole tape. At depth ≥ 1 a bucket of size `s ≪ Q_pages` touches
   ~`s` distinct 4 KiB Q blocks. Summed over all runs in one byte-stage layer that is ~`N`
   block touches worst case ≈ **`N * 4096 = 1.004 PB`** of random Q reads per sparse
   byte-stage. `wcap` (1 B/pos, 4096 elems/block) has the same pathology when accessed
   through `wcap_at` (line 4408), adding up to another ~1 PB per layer. The current
   algorithm splits each symbol into a 9-bit stage + 8-bit stage (`nbuckets = 1 + ((sigma-1)>>8)+1`
   or `1+256`, `:4347-4361`) and descends ~1–to–many symbol depths, so one build can
   approach tens of PB of random I/O.
2. **Leaf window pre-gather.** `process_run` Normal leaf gathers 65 symbols + `sym_prev`
   per position with `ctx.q.fill(p - 1, gather[..take+1])`
   (`xsa/src/symbol_expansion.rs:4588-4600`). Leaf positions are ascending but sparse;
   expected distinct Q blocks ≈ leaf size, and summing over leaves (every position lands in
   some leaf) is **≈ `N * 4096 = 1.004 PB`** even for typical inputs, plus `capture_sym_prev`
   random `q.get(p-1)` for Eof/Emit leaves (`:4522-4525, :4576-4579`).
At 1 M random 4 KiB IOPS, one PB is 245,114 s ≈ **68 h**; even a single sparse pass is a
showstopper. This is exactly what `MACHINE_LAW` forbids (`docs/bounded-100gb-xstk2-design-w123.md:146-159`).

### 1.5 The exact order law to preserve

Reference in-memory comparator `KeyCtx::cmp_from` (`xsa/src/symbol_expansion.rs:906-941`):
compare `Q[p+k]` for `k<min(win_len(p),win_len(q))`; if equal to the shorter end, compare
`win_len`; then `succ[occ(p)]` vs `succ[occ(q)]`; then `p`. `win_len(p) =
occ_start[occ] + rep_len[occ] - p` (`:913-916`), where `rep_len = stride + PFP_W` (terminal
has no `+PFP_W`, `:3635-3646`). `sort_slice`/`RefineWs` (`:970-1055`) is the reference MSD
radix refinement with `SORT_LEAF=32`, `PREFIX_CUTOFF=64`. Streaming S3 mirrors this through
`sort_slice`/`LeafView`/`sort_by_succ_p` (`:4145-4310`, `:4053-4065`). Product BWT/SA emit
is sequential in final rank order: `BWT[r]=Q[p-1]` (wrap `Q[N-1]=TERM`), `SA[r%64]=(p+1)%N`,
plus C-table and `bwt_sha256` (`xsa/src/symbol_expansion.rs:4840-4872`). Any redesign must
produce the identical permutation, so all digests are byte-identical.

---

## 2. Options evaluated (exact integer projections)

Common assumptions: 16 workers; `leaf_max` as noted; existing 5-byte PFP columns; `Q` kept
through S3 as the symbol source; `occ_start`+`succ` remain resident (126.8 GB) because they
are already needed and fit comfortably. `512 GiB = 549,755,813,888 B`.
`nvme2 free ≈ 4.8 TB` (task) / 5.1 TB (measured). All I/O volumes below are sequential
unless marked random.

### O0 — Baseline W2-A (keep current)
- **Memory:** anon 172.08 GB (160.3 GiB) ≤ 512 GiB; refuses 32 GiB credit.
- **Scratch peak:** ledger 2.42 TB (refuses 256 GB); real on-disk peak ≈ Q 0.98 + L1 0.15 +
  wcap 0.25 + ~2 generations of varint run files (~1.4 TB) ≈ **2.8–3.0 TB** ≤ 4.8 TB.
- **I/O:** **random Q/wcap ~1 PB per sparse byte-stage + ~1 PB leaf gather**, tens of PB
  total; sequential BWT/sample emit 0.77 TB. Wall: one PB @1M IOPS = 68 h; infeasible.
- **Risk:** already shipped; blocker is I/O time and cap refusals. Keeps one path.

### O1 — Layer-synchronous **p-ordered MSD sweep** + route log/radix + packed segment files (RECOMMENDED)
Replace per-run `distribute_run` random Q reads with a global ascending-`p` sweep of all
active runs at a layer, so a single Q cursor reads only touched blocks in ascending order.
Because active runs' position lists are ascending and disjoint, an R-way heap merge (R =
active runs ≤ `N/leaf_max`; with `leaf_max=2,097,152`, R ≤ 116,879 → heap 1.9 MB, 512 B/run
buffers ≈ 60 MB; or one packed segment file with per-run offsets, no fd explosion) yields
globally ascending `p`. A single Q block cursor then serves `Q[p+depth]`; `win_len` comes
from an `occ_start` monotone cursor (no `wcap` file); `succ` from the resident array.
Routing: to avoid the child-fanout problem (see §2.B), write a p-ordered **route log**
`(child_id u32, delta-p varint)` (~5 B/pos dense, 9 B/pos fixed conservative) and partition
it by `child_id` with a **stable LSD radix** (2×16-bit passes for ≤32-bit child ids), writing
child runs into a bounded number of **packed segment files** plus an offset/count directory
(not one inode per child run). Stability preserves ascending `p` inside each child run, so
`Run`/`LebReader`/`RunWriter` invariants are unchanged. Leaf refinement is **fused into the
sweep**: keep emitting deeper digits for still-tied groups rather than pre-gathering
65-symbol windows; the K/Q cursor naturally shrinks to only touched blocks as the active
set shrinks (no branch: same code path reads only needed blocks). Residual ties that remain
after `PREFIX_CUTOFF` and equal windows use the existing resident `(succ, p)` order; the rare
`both windows >64 and equal up to 64` case keeps the existing exact comparator.
- **Memory:** occ_start 63.4 + succ 63.4 + perm bitmap 30.6 + block idx 0.48 + heap ~0.002
  + read buffers ≤ ~0.5 + radix counters 0.5 MB + residual leaf workspace
  (if `leaf_max` reduced to e.g. 131,072: 16*131072*384 = 0.8 GB) + small buffers ≈
  **158–166 GB (≈147–155 GiB) ≤ 512 GiB**; ~350 GiB headroom for kernel/page cache.
- **Scratch peak:** per full-N layer: Q 0.98 (during log build) + parents 0.74–1.23 +
  route log 1.23–2.21 (varint vs fixed); radix temp doubles the log (2.46–4.42). Deleting
  parents before radix gives peak ≈ max(3.0–4.4, 2.5–4.4) ≈ **2.5–4.4 TB ≤ 4.8 TB** (tight
  only with fixed 9 B records; delta-varint p keeps ~1.5–2 TB headroom). Active set shrinks
  after depth 2, so later layers are far smaller. BWT/samples emit adds 0.77 TB after runs.
- **I/O:** per full-N layer ≈ Q scan 0.98 (block-cursor reads, ≤0.98) + route log write
  1.23–2.21 + 2 radix passes (read+write) 4.9–8.8 ≈ **~7–12 TB sequential**; only ~1.5–2.5
  full-N equivalent layers plus a rapidly shrinking residual → **~15–30 TB sequential**.
  Residual leaf gather only for final tied leaves (small fraction; with effective ~10-bit
  token entropy ~2% of N after 5 symbols → ~20 TB worst, ~0.2% after 6 → ~2 TB; can instead
  continue sweep). No corpus-scale random Q I/O. Wall: 15–30 TB @1–2 GB/s = 2–8 h S3-attributable
  sequential I/O; residual random ≤ ~1 h. (Parallelism across independent child buckets
  when their positions are p-contiguous or via the same sweep.)
- **Impl size/risk:** **high** (new layer scheduler, route log, radix partition, segment
  index, fused leaf refinement, re-verified equivalence). No second algorithm: replaces
  `distribute_run`/leaf pre-gather in the one streaming path. Byte-identical output is
  provable against `expand_owned_offsets` oracle.
- **One product path:** yes.

### O1b — Same sweep but **no radix / direct per-child writers**
- **Memory/scratch:** same anon; scratch peak lower (no double log): Q 0.98 + parents
  0.74–1.23 + child runs 0.74–1.23 ≈ **2.5–3.5 TB**.
- **I/O:** ~3–4 TB/full layer (≈4–8 TB total) — best.
- **Risk:** **child fanout / inode explosion**. At 1 TB, after the first full symbol
  (17-bit, ~100,280 buckets) average bucket = `N/sigma = 2.44e6 > leaf_max=2.09e6`, so most
  of ~100k buckets are still active; the next stage can create up to ~100k×256 ≈ 25.6M
  child runs (and depth 2 more). One file per child is untenable (inode/dir overhead and
  fd/buffer memory); `ulimit -n` is 1,048,576 here so a few 100k–1M is technically possible,
  but ~25M is not. Requires packed segment files anyway. Keep as an optimization of O1
  (packed segments bound file count) but do not rely on per-child files.
- **One product path:** yes (if packed).

### O2 — k-way merge of p-sorted runs (front-end of O1, without route-log radix)
- This is literally O1's Q-access fix: the compacting merge of active p-sorted run streams.
  Alone it removes the 1 PB distribution Q scans, but:
  - routing still needs either per-child writers (O1b fanout risk) or a route-log
    partition (O1), and
  - leaf window gather (~1 PB) is untouched unless leaf refinement is fused (O1).
- **Memory:** heap R×16 B (R≤117k → 1.9 MB) + buffers 60–500 MB; at `leaf_max=131,072`
  R≤1.87M → heap 30 MB, 512 B buffers 957 MB, still fine. Scratch same as O1/O1b.
- **Recommendation:** treat O2 as the merge front-end of O1, not a standalone lane.

### O3 — Page-ordered gather / batching (leaf windows only)
- Read each touched Q block once and extract all leaf positions that fall in it (leaf
  positions ascending → coalesce). Saves the 1.06× block-boundary over-fetch of a 65-symbol
  window spanning ≤2 blocks, and saves duplicate hits when positions are dense.
- **Projection:** for prefix-grouped leaves positions are sparse (leaf of size M over N,
  gap ≫1024); expected distinct blocks ≈ M, so aggregate is still **≈N blocks = 1.004 PB
  random**. Not sufficient alone; only useful on the tiny residual tie set after O1's deep
  sweep, where volume is bounded by residual fraction (e.g. 0.2% N → ~2 TB random).
- **Memory:** unchanged leaf windows 13 GB (or much less with smaller `leaf_max`/residual).
  **Risk:** low; **one path:** yes.

### O4 — Remove/replace `wcap` and `inv` accesses (fold into O1)
- `wcap` exists only to avoid `occ_of` binary search in `distribute_run`
  (`xsa/src/symbol_expansion.rs:3681-3716`, read at `:4408`). `win_len` is derivable from
  the resident `occ_start` with a monotone cursor for p-ordered sweeps (O(1) amortized), or
  from `OccIndex::win_len` (`:3643-3646`) with `occ_of` (`:3655-3672`). Removing `build_wcap`
  and `wcap_at` drops **245.11 GB scratch**, the wcap cache (8192 slots, ~34 MB), and the
  wcap random-read pathology (~1 PB/layer potential). `inv` is already materialized into
  `succ` then `drop(inv)` (`xsa/src/symbol_expansion.rs:4696-4718`); keep that. Removing
  `wcap` from `charge_stage_ledger` (`xsa/src/bounded.rs:321-327`) and S3 code is a small,
  low-risk prerequisite that both O0-improved and O1 benefit from.
- **Risk:** low; **one path:** yes (no behavior change if `win_len` computed exactly).

### O5 — PFP phrase-level approach (dictionary-suffix sort)
- Sort distinct `(phrase, offset)` suffixes once, then for each distinct suffix sort its
  occurrences by `(succ, p)` (`sort_by_succ_p`). Size = `owned_distinct`.
- **Projection:** A10 measured `owned_distinct_strides = 2,393,229,742` for
  `n=2,455,979,818` (`gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w122/checks.json:1617`)
  → ratio **0.9745**; at 1 TB ≈ `2.389e11` keys (only ~2.5% below N). Packed phrase-suffix
  keys ≈ 0.9745N×3 B = **0.717 TB**; still a ~0.97N-key external suffix sort with high
  implementation complexity and requires proving the lookahead can be replaced by `succ`
  rank (current comparator compares 8 lookahead symbols before `succ`; equivalence is
  plausible from PFP recursion but unproven). **Not a meaningful size win** for this
  near-random-token parse; **risk high; one path** would replace S3 entirely. Reject for
  now (revisit only if a future parse has much larger phrase repeat ratio).
- Note: `owned_distinct_strides` is reported by `ExpansionStats`
  (`xsa/src/symbol_expansion.rs:1060-1068`) — measure exact 1 TB value on A10/100 GB if
  ever revisited.

### O6 — External SA-array alternative (prefix doubling / SA-IS) on Q
- Prefix doubling needs two N-item arrays (`rank`, `SA`, 2×N×8 B = **3.92 TB** scratch)
  and ~`log2(N)≈38` rounds (or ~20 if ranks unique earlier); ~4 radix passes/round over
  2×3.92 TB r/w ⇒ **~600–1,200 TB I/O** (measured-ratio extrapolation) — far worse than O1.
- External SA-IS is linear-ish but a brand-new large algorithm, does not use the PFP parse
  already paid for in S2, and would be a **second algorithm path** (or a wholesale
  replacement). Reject: incompatible with the "one PFP expansion path" and Pile wall budget.

### Summary table

| Option | anon vs 512 GiB | scratch peak vs 4.8 TB | Q I/O | wall (S3) | risk | one path |
|---|---|---|---|---|---|---|
| O0 baseline | 160.3 GiB (ok, >32 GiB credit) | ledger 2.42 TB (refuses 256 GB); disk ~3.0 TB | tens of PB random | infeasible | shipped | yes |
| **O1 layer p-sweep + route log/radix + packed segments** | ~147–155 GiB | **2.5–4.4 TB** | **~15–30 TB sequential** | **~2–8 h** | high | yes |
| O1b direct child writers | ~147–155 GiB | 2.5–3.5 TB | ~4–8 TB seq | ~1–3 h | very high (file fanout ~25M) | yes |
| O2 merge front-end | ~147–155 GiB | same as O1 | fixes dist. Q only; leaf 1 PB remains unless fused | — | medium | yes (part of O1) |
| O3 page-batched gather | same | none | still ~1 PB alone; tiny residual after O1 | — | low | yes |
| O4 remove wcap/inv | same | −245 GB | removes wcap random reads | — | low | yes |
| O5 PFP phrase-level | — | ~0.72 TB keys (0.9745N) | external sort ≥0.97N | — | high | replaces path |
| O6 external SA | — | 3.92 TB arrays | 600–1200 TB | years | very high | second path |

---

## 3. Recommended next lane

**Lane "S3-POS": layer-synchronous p-ordered MSD sweep, with route-log radix to packed
segment files, `wcap` removed, leaf refinement fused into the sweep.**

This is one algorithm path (it is the existing MSD order law implemented with sequential
Q access instead of per-run random Q access), produces the identical permutation/BWT/SA
samples/digests, and has no sharding/fallback/env flag. It also gives a clean seam to drop
`wcap` and the 1 PB leaf pre-gather.

**Prerequisite (separate small lane, not S3 algorithm):** versioned 1 TB cap profile for
the S0 gates that currently refuse: output cap (621.8 GB > 80 GB), scratch ledger cap
(2.42 TB > 256 GB), S3 credit (160.3 GiB > 32 GiB), and wall cap (347,572 s > 86,400 s).
Document as a 1 TB profile keyed on exact geometry, fail-closed, no env flag
(`xsa/src/bounded.rs:25-54,292-345,364-470`; `xsa/src/token_build.rs:851-885`).

### 3.1 Suggested implementation seams (file:function)

- `xsa/src/symbol_expansion.rs`
  - `expand_streaming_impl` (`:4650-4930`): raise S3 credit check to the 1 TB profile;
    remove `build_wcap` (`:4725`); build the layer scheduler replacing the `items` queue
    loop (`:4798-4900`).
  - `build_wcap`/`wcap_at` (`:3681-3716`, `:3888-3891`): remove; derive `win_len` from
    `OccIndex::win_len` (`:3643-3646`) with a monotone p-cursor (`occ_start` resident).
  - `OccIndex` (`:3518-3678`): add a sequential `wlen_cursor` (or resolve `occ` while p
    ascends) — no block-index binary search needed in the sweep.
  - `distribute_run` (`:4347-4505`): replace feed/random-Q with the p-ordered sweep +
    route-log writer; keep `RunWriter`/`LebReader`/`RunSeg` (`:3711-3860`) as segment
    primitives.
  - `process_run` (`:4527-4625`) and `LeafOut`/`capture_sym_prev` (`:4514-4525`): replace
    the 65-symbol pre-gather (`:4588-4600`) with fused deeper-sweep symbols; keep
    `sort_slice`/`LeafView`/`sort_slice` comparator (`:3962-4310`) for residual leaves
    only. `sym_prev` (`Q[p-1]`) is obtained by the same sequential Q cursor during the
    sweep and carried with the position.
  - `emit` loop (`:4838-4872`): unchanged (sequential BWT/samples/digests).
  - Add route-log radix + packed segment-index helpers (new functions near the run I/O
    block, ~`:3711-3860`), bounded 2×16-bit LSD with a preallocated single output file and
    per-child offset directory (no per-child inode).
- `xsa/src/bounded.rs`
  - drop `wcap` from `charge_stage_ledger` S3 (`:321-327`) once removed from code; keep
    constants in one place; add the 1 TB profile constants/tests
    (`:1098-1215`, `:5769`-style S3 tests in symbol_expansion).
  - `POSITION_LEAF_MAX` (`:47`) stays a grain choice; residual leaf workspace charged in
    `s3_resident_bytes` (`xsa/src/symbol_expansion.rs:3370-3388`).
- `xsa/src/token_build.rs`: no algorithmic change; S0 profile wiring only (`:851-885`).

### 3.2 Bugs/risks found in current seams to carry into the lane
- **Child fanout:** current `distribute_run` creates one `r{id}.run` file per nonempty
  child bucket per lane (`:4432-4436` with `ctx.next_run_id`). At 1 TB the layer-1 child
  count can reach ~10^5 and layer-2 tens of millions; packed segment files are required.
- **`wcap`/`succ` geometry:** `wcap` cap 65 and `win_len` agree (`:3681-3716`,
  `:3643-3646`); `PREFIX_CUTOFF=64` (`:35-36` current `:35-39` region) means windows can
  exceed 65 and `LeafView::cmp_slots` falls back to `q.get` (`:4018-4038`). Preserve this
  path and do not silently change `SORT_LEAF=32`/`PREFIX_CUTOFF=64`.
- **`Eof` successor stages:** `s3_succ_bytes(m)=5` for 1 TB (m>2^32, `:4315-4318`); Eof
  ordering uses `(succ,p)` and never Q (`:4428-4434`, `sort_by_succ_p :4053-4065`). A
  p-sweep must keep Eof stages reading `succ` only (no Q) and preserve bucket order.
- **Position invariants:** `RunWriter::push` requires ascending p (`:3790-3806`); LSD
  radix must be stable so child runs stay ascending; keep `verify_succ_p`/leaf/cross-leaf
  strict-order checks (`,:4067-4134`, `:4810-4816`) and permutation bitmap (`:4824-4850`).

### 3.3 Validation plan (no 1 TB run)
1. **Unit/reference equivalence:** extend `streaming_expansion_matches_naive_order_in_memory_and_external`
   (`xsa/src/symbol_expansion.rs:5667-5697`) to drive the new sweep with tiny `leaf_max`
   and forced multi-layer radix (`child_id` > 2^16 by synthetic sigma) and assert equal
   BWT/samples/`bwt_sha256` to `expand_owned_offsets` (`:1073`). Add a test that route-log
   radix preserves ascending p per child and matches the current `distribute_run` child
   order exactly.
2. **A3 product gate:** `python3 gates/token_space_xstk2_w104.py ...` must keep
   `logical_index_sha256=69fb6de6…` and all 38 Tier-2 + 35 refusals (receipt
   `gates/receipts/architecture-b/token-space-index/1tb-wave1-integration/identity.json`).
3. **100 MB token build pin:** output `62,395,272 B`, logical `39bf09c4…`,
   `symbol_count=24,270,243`, `out_sha256=88485750…` (same identity receipt). Any diff is
   a blocker.
4. **A10 (10 GB) pin:** logical `9b8e8748…`, output `6,230,545,696 B`
   (`cf0e8553…`), wall/scratch re-measured; acceptance requires
   `expansion_ms` not regress beyond the existing bound and S3 anon ≤ declared credit
   (`docs/bounded-100gb-xstk2-design-w123.md:723-742`).
5. **1 GB and 10 GB pins:** 100 MB/1 GB SXI2 pins `ee8d83b1…`/`5aa10bac…`
   (`docs/bounded-100gb-xstk2-design-w123.md:740-742`); rerun the 1 GB/10 GB token builds
   and compare container bytes/logical digests; verify no new files in
   `gates/receipts/`/assets.
6. **Cgroup/RSS accounting test:** add a synthetic 1 TB test asserting anon charge
   (including route buffers, segment directory, residual leaf workspace) < 512 GiB and
   that all scratch is charged (except page cache) with `memory.max` + no-swap; verify
   `posix_fadvise`/`FADV_DONTNEED` after segment consumption is **not** used to break the
   charge (page cache still counts in the cgroup; the design must fit anon+L1 and bound
   live scratch, per task constraint).
7. **Adversarial/refusal:** keep `TOKEN_SPACE_EXPANSION_ORDER_INVALID`,
   `TOKEN_SPACE_EXPANSION_CREDIT_REFUSED`, `TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED`
   fail-closed; add long-common-prefix tests for residual `>64` comparator.
8. **No 1 TB authorization:** do not launch a 1 TB run in this lane; all projections are
   synthetic-count tests + A10/100 MB/1 GB/10 GB gates.

### 3.4 Open questions / residual risks
- Exact residual tie fraction after `D` p-sweep symbols on the real Pile token
  distribution is not measured here (token entropy unknown; estimate 10–12 bits/token →
  D≈5–6). Must measure on A10/100 GB before fixing the sweep depth/grain; if residual
  random gather is non-negligible, increase sweep depth (sequential) rather than gather.
- `leaf_max`/grain constants and the 1 TB cap profile need operator-approved numbers;
  current `S3_RSS_CREDIT=32 GiB`, `SCRATCH_LEDGER_CAP_BYTES=256 GB`,
  `XSTK2_OUTPUT_CAP_BYTES=80 GB`, `WALL_CAP_S=86,400 s` all refuse 1 TB `xsa/src/bounded.rs:25-54`
  and must not be silently relaxed.
- Route-log radix child-id width and packed-segment directory size must stay charged and
  bounded; a directory for up to ~10^5–10^6 child runs is 1.6–16 MB (fine), but worst-case
  depth-2 nonempty children must be bounded by `active_count` / segment packing.
- S1/S2 also refuse 1 TB via the same 256 GB scratch cap (S1 ~1.72 TB, S2 parse scratch
  ~583 GB); a 1 TB end-to-end lane must address them too, though outside this S3 memo.
- Baseline `leaf_max=2,097,152` is large; at 1 TB row-1 average PFP bucket ≈2.44M so
  nearly all depth-1 runs are active. Lowering `leaf_max` reduces residual workspace and
  makes sweep/leaf boundary cleaner, but increases sweep depth; pick from A10 measurement.

---

## 4. Citations (file:line, HEAD `fd7af76b`; S3 logic identical to base `6023d6c2`)
- `xsa/src/symbol_expansion.rs:1912-1913` Q/wcap cache slot constants; `:1917-2079`
  `BoundedColumn` get/fill; `:2087-2178` `QSource` open/get/fill; `:3370-3388`
  `s3_resident_bytes`; `:3643-3646` `OccIndex::win_len`; `:3681-3716` `build_wcap`;
  `:3871-3944` `S3Ctx` (`wcap_at`/`succ`/`cmp_from`); `:3962-4040` `LeafView`;
  `:4145-4310` `sort_slice`/`sort_by_succ_p`; `:4347-4505` `distribute_run`
  (`:4408` wcap, `:4416` q.get, `:4432-4436` per-child writer); `:4514-4525`
  `LeafOut`/`capture_sym_prev`; `:4527-4625` `process_run` (`:4588-4600` leaf gather);
  `:4650-4930` `expand_streaming_impl` (credit `:4694-4702`, succ `:4696-4718`,
  wcap `:4725`, QSource `:4728`, emit `:4838-4872`, retirement `:4923-4929`);
  `:906-1055` reference `KeyCtx`/`RefineWs`; `:5667-5697`, `:5737-5783`, `:5769-5783`,
  `:5793-5830` tests.
- `xsa/src/bounded.rs:25-54` caps/credits; `:114-126` `column_width` (u40→5 B);
  `:143` `projected_mk`; `:292-345` `charge_stage_ledger` (S3 `:314-327`);
  `:364-380` `projected_wall_s`; `:407-470` `check_charged_budgets`;
  `:1098-1185` cap/1 TB ledger tests.
- `xsa/src/token_build.rs:851-885` S0 gate.
- `xsa/src/build_pfp/columns.rs:12-16` `width_for` (u40→5 B).
- `docs/bounded-100gb-xstk2-design-w123.md:146-159` MACHINE_LAW; `:215-241` S3 design;
  `:671-742` W126 S3/S4/S5 streaming evidence.
- `gates/receipts/architecture-b/token-space-index/1tb-wave1-integration/identity.json`
  pins; `.../a10-global-xstk2-gate-w122/checks.json:1617` `owned_distinct_strides=2,393,229,742`.
