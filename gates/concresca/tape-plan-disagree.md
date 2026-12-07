# Tape budget refusal on `ed9c9ad3`: two models, not a write counter

**Reproduced at 4,415,056 input bytes, the one-thread preflight floor.** The sorter,
concatenator, finish and context tap all exited 0; the finish reported
`ENDPOINT_STREAM_PASS n=4415057 k=1 r=2128099 sentinel_rows=1 seam_classes=0`.
The driver reopened the v10 product, then exited **1**, not a successful build.
The equality gate is right to refuse. The two numbers price *live band RAM per
row* differently. Neither is a measurement of bytes written. Worse, the new
price is not an upper bound on the live row payload, **even on this fixture**.
No product code or invariant was changed.

## Reproduce

From the fresh `planrepro-wip` worktree at `ed9c9ad369438376834e8792de0203ddec34104f`:

```
timeout 450s taskset -c 0-31 cargo build --release --offline --locked -j 8 --manifest-path xsa/Cargo.toml
p=$(timeout 5s mktemp -d /mnt/nvme2n1/erikg/planrepro.XXXXXX)
timeout 200s taskset -c 0-31 python3 gates/concresca/repro_tape_plan_disagree.py xsa/target/release/xsa "$p"
```

The script creates and prints a fresh run directory; wrapper exit 0 means the
expected refusal was seen. The raw input consists of seeded 192-byte A–P blocks
in adjacent pairs (deep but finite ties), one literal RS in the first span; two
positive spans tile `[0,L)` in the XCS2 v1 / XPM1 v1 sidecars. `--threads 1
--memory-gb 8`, default tape LCP slices, no fit override, no reused scratch.
No production corpus, PFP anchor, or 5 GB run needed. `chain.rs:2457–2474` calls
`corpusv2.rs:1887–1924` before launching the stages. Neither table is passed
to the sorter's budget calculation.

Let `N=L+1` (one END). At the most favorable parallelism `P=1`, the old Rust
planner requires `floor((2N - floor(2N/20)) / (32*4)) >= 65536` (for small
nonempty inputs `N<65536` the floor is instead `N`, also unattainable).
`xsa/src/plan.rs:808–818,899–905,1136–1146,1176–1180`.
4,415,056 B is the first passing length. The otherwise identical `--bytes
4415055` control refused *before sorting* with `rows_per_band=65535 floor=65536
(short 1 rows)`. This is a threshold for reaching the gate, **not** a scale at
which per-row accounting changes.

## The 26 bytes, term for term

Below, **P** = `xsa/src/plan.rs`, **C** = `xsa/src/chain.rs`, **S** =
`xsa/runtime/tools/binbwt/scatter_sort.cpp` at the commit above. `xsa/build_tools.py:49–53,113–119`
compiles this runtime copy into the stage bundle, not the top-level prototype.

| Term in the default LCP-on arithmetic (B/row) | Rust | Sorter |
|---|---:|---:|
| Record and second (ping-pong) record | 32 + 32 | 22 + 22 |
| LCP allowance (log labels it `lcp:16`), byte slice, ordered write staging (u64, u8) | 16 + 1 + 9 | 16 + 1 + 9 |
| Tie-round extraction key plane | — | 32 |
| Row-to-extraction-slot planes, u32 ping-pong | — | 4 + 4 |
| Additional run-length / terminator charge in the expression | — | 4 + 2 |
| **Total** | **90** | **116** |

* **90:** P:816–825,841–848 hard-codes the old wire `Row` (three u64 key words
  + packed u64 position/symbol, S:156–160,183–184). Rust prices the row pair,
  two u64 merge LCP arrays, u8 column, u64+u8 output staging. P:1949–1951
  even pins the old values in a unit test.
* **116:** S:1803–1822 resolves `K` (8 by default); S:577–579,1962–1968
  sets `R=8+K+4+2=22`. One packed position/predecessor, captured key, u32
  initial run length, u16 terminator, written contiguously with explicit copies
  at S:3776–3802. No separate position array on the wire, no C-struct alignment
  or padding. `tape_budget_plan`, S:613–631, computes
  `2R + 2*8 + 1 + 8 + 1 + 32 + 2*4 + 4 + 2`. Thus **−20** on two narrower
  records **+46** on key/slot/run allowances = **+26** (28.89% of 90).
  The last 6 is literally additional to run fields already counted in `2R`;
  don't infer a third live run plane just from the formula. Likewise the radix
  kernel has one `lcpv`, not the old merge's two arrays (S:1137–1149).
  This table explains the **prices**, not an allocation census.
* **Misleading diagnostics:** the adjacent comment describing `2*(8+K)+58`
  isn't the executable expression. `SS_TAPE_BUDGET` at S:2124–2149 prints
  `budget.bytes_per_row`; its `bpr_terms=rows:22+pingpong:22+lcp:16+slice:1+stage:9`
  subtotals **70**, omitting all **46** additional bytes. Neither price
  includes per-wave rounding, per-thread scan windows/histograms, sample,
  control reserve or scatter staging (separately `fixed_bytes`/`stage_bytes`,
  P:1122–1135, S:632–642); no per-wave overhead explains the 26. The 41 B
  *disk budget unit* (P:820–825, S:512) is distinct from both arena prices and
  from the 22 B physical wave record.
* **The actual gate:** C:3300–3331 reads `SS_TAPE_BUDGET`, parses its fields
  and tests **exact integer equality**, `bytes_per_row` first. It neither
  counts writes nor divides by rows. `SS_IO` at S:4733–4754 instead obtains
  process I/O counters: here `write_bytes=138829824` for 4,415,057 emitted
  rows (31.44 B/row). `SS_TAPE_PEAK` (S:4609–4625,4636–4656) separately
  measures owned RSS (`budget_ratio=0.1549` of the 4 GiB envelope here);
  even its `arena_peak_bytes` is a *product* of admitted rows and the price.
  None of those measurements supplies `116`.

## Why copying 116 is not an honest fix

1. **It wouldn't even clear the existing equality checks.** With this fixture,
   Rust vs C++ planned 65,536 vs 95,325 rows/band, 5,898,240 vs 11,057,700 B
   needed for the arena unit, 10,747,904 vs 15,633,300 B band window, 17 vs
   12 budget waves. Both plans used the same 41 B disk budget unit, 1 live
   band, 4 target bands/wave, 1,100 pieces, 4 GiB envelope, 8 GiB scratch
   budget. P:1136–1157 divides the 95%-of-2N window by 32; S:648–677 divides
   by `R` and **additionally caps rows/wave by `max(1, arena/BPR)`**. Here
   disk binds. The gate compares *initial budget* waves (12), not the final
   data-dependent survey schedule (`SS_PLAN` / `SS_DONE`: 16 waves;
   S:2663,2703). Skipping a field, comparing with a tolerance, or hard-coding
   a larger constant just moves or conceals the refusal.
2. **Known undercount on the no-slice arm.** `XSA_LCE_VERIFY=1` selects
   `--no-lcp-slices` (C:2742–2745,2990); Rust budgets `32+9=41`, C++
   `R+9=31` (P:846–848, S:628–631,1948). But `wavekey_sort_band` is called
   for an ordinary nonanalytic band of >=2 rows regardless of `lcpOn`
   (S:4027–4050); the first and second P/Kb/Lp/Tp planes alone need **44**
   at K=8, before the LCP and slot planes (S:1121–1149). Disabling slice
   emission does not disable the radix working set. Matching the Rust price
   downward to 31 would validate this real undercharge.
3. **Even the default arm can undercharge, without turning on a debug knob.**
   At one scan thread there is one part (S:3692); the worker's `raw` vector
   reads that whole part and stays in scope across de-interleave and the sort
   call (S:3976–4018,4042–4050). For `m` regular keyed rows its payload is
   `22m`. Both radix row planes are live (`44m`), as are `lcpv` and both u32
   slot planes (`8m+8m`): **82m** in all. At a tie extraction, `t` pairs of
   u64 (position,index) and `t*k` key bytes coexist (S:1075–1080,1455–1468).
   `k` doubles and is capped by `floor(32m/t)` (S:1457,1594). With all
   rows tied through the 32-byte round this subtotal is **82+16+32=130 B/row**.
   This is a payload lower bound *for that shape*, not a proposed replacement
   constant or a claim of a whole-process envelope violation.

   On the actual run, `SORT_RUNKEY band=16 rows=76259`, `SORT_ROUND band=16
   round=3 off=32 k=32 rows_in=64162`. Thus `82*76259 + (16+32)*64162 =
   9,333,014` **live payload bytes** (122.39 per band row) versus
   `116*76259 = 8,846,044` charged. Calculation from logged cardinalities
   and array lifetimes, **not** an RSS reading. It excludes vector spare
   capacity, span lists, windows and other retained buffers, rather than
   assuming every allocation peaks at once. Ample envelope headroom in this
   small run explains why the endpoint and RSS checks passed; it doesn't
   repair the per-row admission model.

## Narrowest repair boundary (not implemented)

First obtain an operator decision: **bound/release the live allocations, or
conservatively price their worst-case overlap on both arms**. The cheapest safe
action now is to keep the refusal. Neither accepting 116 nor replacing it by
130 proves a bound. The producer actually scans raw bytes and sorts keyed raw
suffix positions per band, not PFP parse suffixes (S:3769–3803,4027–4050).
No sort unit, allocator, resource law, dispatch, or product bytes changed here.

Once there is a defensible allocation price, synchronization requires at least:

* Resolve the same key width (including `XSA_WAVE_KEY_BYTES`), LCP policy,
  `N=L+1`, `cap=2N`, budget and P in preflight, checkpoint and runtime; use
  identical integer rounding. C:2245–2256 uses `2*(L+1)`, but C:2497–2500,
  2613–2615,2770–2773 and `xsa/src/recovery.rs:560–575` pass `2*(L+2)`
  at runtime / resume. The latter is two bytes too large; it can flip a
  quotient at a band boundary. S:1891–1896,1966–1968 uses `2*(L+1)`.
* Model physical wave wire `R`, budgeted disk row (currently **41** on both
  sides) and the approved live-RAM price as **separate units**. For the
  current scheduling rules, compute `disk_rows=max(1,(cap-cap/20)/R)`, take
  the band's minimum of the budget and disk-window limits, and the wave's
  minimum of its disk and RAM limits (S:648–680); recompute dependent
  arena-needed, window, bands and waves. Don't blindly change Rust's wire
  constant: it also defines the 41 B disk term for pieces. Keep the band and
  wave floors and preflight fit honest (S:2033–2048,2063–2076).
* Print the *complete* price terms. Keep **all** equality checks, measured
  RSS/ratio, scratch, endpoint and certification gates; a reserve-induced
  shrink isn't permission to pretend the original plan matched (S:2049–2061).
  Check both arms, nondefault K, disk- and arena-limited waves and END rounding
  boundaries in addition to the public fixture. A fix would change derived
  *values* beyond the per-row estimate (including preflight and resume
  geometry), **not** weaken the planned-vs-run equality invariant.

**Blast radius:** the CLI refusal is on the chain's tape route only
(C:554,597–601,2964–2991,3300–3331); bin uses `cross_lcp_merge` as producer
(C:2863–2875). Direct users of this bundled `scatter_sort` also run its budget
and leaf, but not the driver's equality test. `--pfp` dispatches separately
(`xsa/src/build.rs:39–44,59–66`) and uses `pfp_rows` / `stream-context`
(`xsa/src/build_pfp.rs:2049,2130,2922–2939`), **not this allocator**. Shared
container format is not shared sort code. No PFP pin or oracle run is claimed:
there is no candidate fix. Before a source commit, require both PINS.md SHA
comparisons and the specified PFP smoke and fresh-stage predecessor oracle.

## Run receipt and verbatim refusal

Build rc=0, 3m48s. On this host the newest stage bundle was
`xsa/target/release/build/xsa-2dfcfb6cbbc0de33/out/stages-x88gcfm4/bundle/`;
its `scatter_sort` and the manifest-addressed executable actually launched in
`driver.log:44` both SHA-256 `4a61c41bdee52eb4ab129989972225aa4e94207691f0eec675144749d0a2f8fa`.
First run: `/mnt/nvme2n1/erikg/planrepro.D3PtTs/plan-disagree-hyskk16_`;
repeat with the committed script: `/mnt/nvme2n1/erikg/planrepro.D3PtTs/plan-disagree-upnzu9nw`.
Both refused identically after certification, rc=1. First `driver.log:2,4,14,26,62–65,76,79`;
`scratch/finish-v2.log:46`; `scratch/order-tape.log:10,12,51,263–268,869,872,875`.
One-byte-smaller control: sibling `plan-disagree-3t7y_iml/driver.log`.
The refusal line below is copied without abbreviation from `driver.log:79`:

```text
xsa: error: build: TAPE_PLAN_DISAGREE bytes_per_row: the plan priced 90, the sorter ran 116 (SS_TAPE_BUDGET memory_gb=8.00 budget_bytes=4294967296 scratch_budget_bytes=8589934592 bytes_per_row=116 bpr_terms=rows:22+pingpong:22+lcp:16+slice:1+stage:9 safety=0.85 disk_row_bytes=41 band_share_pct=60 piece_share_pct=40 bands_in_flight=1 rows_per_band=95325 rows_per_band_budget=31426589 rows_per_band_window=95325 binding=scratch-window bands=4 waves=12 rows_per_wave=381300 rows_per_wave_arena=29141147 rows_per_wave_disk=381300 rows_per_wave_binding=disk wave_derivation=arena/(8+K+work)  arena_bytes=3380373160 arena_planned_rows=95325 arena_needed_bytes=11057700 band_window_bytes=15633300 piece_window=1100 piece_window_bytes=2955673600 cap_rows=29141147 fixed_bytes=103309328 stage_bytes=214748360 source=operator --budget-bytes k_source=thread count (P = --threads; K=--pending-bands is the tape window) fd_soft=1048576 fd_hard=1048576 parallel_bands=1 live_rows=95325 budget_rows=37025580 ratio=0.0026). The band plan is ONE derivation - fix plan::tape_band_plan / the producer together, never one of the two
```

Fixture and refused (not promoted) container SHA-256; the repeat's container
is byte-identical. These are synthetic-fixture receipts, **not** PFP pins.

```
2c6b1acacb35aeb4aca6ffb609620f488c3066029b7d29e1a26588d3b94e10fa  fixture.txt
d4fb6a2150803d10fdbfab1ae22c100e1b7a8bb44f958c87d27be9b695182c3e  fixture.starts
e82851224361e3bd4479159c65482c8b9e02f29f1073917857cd74fc4aa151cd  fixture.docs
95098a3ddf42b6d45b6c347484dceb28a01285e9babc2f2718133ab48f539150  scratch/fixture.sxi2
```
