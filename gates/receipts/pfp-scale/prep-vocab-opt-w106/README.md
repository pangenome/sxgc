# W106 — prep/vocab exact occupancy and census reduction (ordinary default byte path)

Base: `main` `073c8eab4129732bcd70d32fd0704fb6a7e61b64` ("receipt: W105
merged-main pins exact; plan next prep/vocab optimization"). Isolated worktree;
one writer; **no push/merge**. Scope was the ordinary default byte `xsa build`
prep performance only: no token/XSTK2/A10/A10-plan edits, no hidden
flags/env opt-ins or alternate product paths, no guard evasion, no 100 GB run,
no Pile/serving/scale work. Every build and stage bench ran under `env -i` with
no `XSA_BUILD_*`, no `PFP_*` and no `ONE_EXPANSION_*` variables. All changes are
unconditional default-path work; exact byte pins and every compact column are
preserved.

## 0. Result in one paragraph

A temporary profile of fresh-column prep at 1 GB and 10 GB found three bounded
default-path costs:

1. **The bucket vocab writer ran one group at 10 GB.** On this 1 TB host the
   default box grant (~651 GB at 10 GB) makes the request window larger than the
   corpus, so `source_ranges=1` and `groups=1`: Phase B sorted 234,472,723
   requests (21.47 s) and gathered 12.88 GB (38.26 s) on a **single lane**
   (63.21 s of a 101.50 s stage; 4.32 average cores despite `workers=32`).
2. **First-occurrence claims serialized on one atomic counter.** The starts
   pass and the resident gather probed/compared a k-bit map, then incremented a
   single global `seen_total` for every unique type (234,472,723 contended atomic
   increments at 10 GB): pass 2 took 10.62 s where pass 1 took 1.51 s.
3. **Packed-column fields used a variable-width `memcpy` per access.** The
   prep hot loops (vocab starts/gather, bucket Phase A, parse tape pack, rank
   leaf, lift token/route/sort/finish) reload 1/2/4/5/8-byte column fields
   millions to billions of times through `xsacol::load`/`store`.

W106 implements three exact, bounded reductions in the unconditional default
path: **one source range per vocab worker** inside the existing priced
stream/extent/workspace budget, **relaxed-probe first-occurrence claims with a
post-pass popcount** instead of a shared counter, and **fixed-width inline
load/store cases** (with the exact byte copy kept for rare page-crossing
widths). On fresh-column stage benches (32 workers, `taskset 0-63`, grant
650 GB):

* 10 GB ordinary-default bucket vocab: **96.23 → 30.86 s (0.321x; -67.9%)**,
  CPU **434.06 → 256.17 s (0.590x)**, output `1d372751…` exact;
* 1 GB ordinary-default resident vocab: **3.77 → 2.02 s (0.536x)**, CPU
  **75.99 → 20.83 s (0.274x)**, output `12ed89a2…` exact;
* 10 GB 68 GB-grant/6-source shape (the W75/W90 100 GB shape; base 6 groups,
  candidate 32 groups): **53.26 → 36.33 s (0.682x)** and **52.74 → 32.90 s
  (0.624x)** on a second pair; CPU **0.34x / 0.30x**, same exact output;
* 10 GB lift stage bench on the same compact columns (W90 geometry; not the
  10 GB ordinary default rank path, but the ordinary-default lift path at
  100 GB): `PFP_LIFT_TIME total` **37.386 → 24.978 s (0.668x)**, exact inverse
  `861d6002…`, identical slab/counters;
* 1 GB full ordinary default prep: `raw-to-prepared` **10.708 → 8.113 s
  (0.758x; -24.2%)**, prep phase sum **8.258 → 5.547 s (0.672x)**; 100 MB
  `raw-to-prepared` **1.504 → 0.956 s (0.636x)**; 10 GB full ordinary default
  prep **148.328 → 82.227 s (0.554x; -44.6%)**.
* Exact pins unchanged: 100 MB `ee8d83b1…`/91,598,584 B, 1 GB `5aa10bac…`/
  846,903,896 B, 10 GB `5f133df3…`/7,780,454,408 B, external `cmp_rc=0` on every
  ordinary-default arm; compact columns are byte-identical base vs candidate.
* Honest 100 GB projection (no 100 GB run): W92 prep **1,632.807 s** has vocab
  662.121 s and lift 384.674 s; measured 10 GB same-shape ratios project
  **~460–560 s vocab (save ~100–200 s)** and **~270–330 s lift (save
  ~55–115 s)**, so prep projects **~1,320–1,480 s (save ~150–315 s; central
  ~1.40 ks, 0.86x W92 prep)**. One-day full build remains blocked; this lane
  removes prep/vocab occupancy waste, not the remaining ~1 ks gap.

## 1. Profiling the ordinary-default prep path (temporary instrumentation)

The profile used an uncommitted copy of base `runtime/pfp` with temporary
`omp_get_wtime()` timers (`/tmp/w106/prof/runtime*`; not in the candidate diff).
Raw lines are saved in `logs/profile-breakdown.txt`. All stage timings are
shared-host observations with pre/post load recorded in the paired logs.

### 1.1 Base 10 GB vocab-buckets breakdown (`grant=650000000000`, `workers=32`)

| phase | base | note |
|---|---:|---|
| starts pass 1 (width prefix) | 1.505 s | parallel over 512 chunks |
| starts pass 2 (first-occurrence claim + stores) | **10.618 s** | 234.47 M `seen_total` atomics |
| bucket Phase A (serial k-type offsets + request spool) | 8.835 s | 1.87 GB offsets + 5.63 GB requests |
| bucket Phase B (sort + gather, `groups=1`) | **63.211 s** | sort 21.466 s + gather 38.256 s on one lane |
| `fdatasync` | 5.249 s | 12.88 GB output |
| total measured | starts 12.127 s + bucket 79.002 s + sync | stage wall 101.50 s, 4.32 avg cores |

At the 68 GB grant (6 sources / 1 target = W75/W90 100 GB shape) base Phase B
with 6 groups took 19.565 s and starts pass 2 took 11.045 s. At 1 GB ordinary
resident vocab the serial `offsets` pass was 0.659 s and the parallel gather
2.752 s (including the same contended `seen_total`).

### 1.2 Base 10 GB prep stage profile

Fresh columns (`taskset 0-63`, 32 workers): parse 19.22 s (base profile:
scan 5.31, root 3.18, radix 1.48, gather 4.83, name 2.21), id-parse 4.78 s,
rank leaf 4.01 s, vocab-buckets 96.23 s. The full ordinary-default 10 GB build
below reports parse 26.892 s, parse P1 5.145 s, rank P1 4.111 s, vocab 93.538 s
(phase sum 129.686 s). `lift` is not selected by the 10 GB default census
(`owned+m >= n` chooses the direct `stream_rank` leaf); its 10 GB bench is used
only as the 100 GB projection anchor.

## 2. Changes (source diff: 4 files, +98/-19)

All edits are in the ordinary default path. No flag, env switch, alternate
builder, wire format, compact header, journal/receipt format, option, grant,
target, default geometry or product path is added; no corpus-proportional RAM
is allocated; the same algorithm and exact byte semantics are kept.

| file | change |
|---|---|
| `xsa/runtime/pfp/columns.hpp` | `xsacol::load`/`store` dispatch fixed widths 1/2/4/5/8 to inline single loads/stores; any other width keeps the exact little-endian `memcpy` (needed only by rare page-crossing fragments). Same values for every width; removes a variable-width `memcpy` from prep/rank/lift hot loops. |
| `xsa/runtime/pfp/parse.cpp` | Adds `claim_bit` (relaxed probe, then atomic OR only if the bit may be unset; repeats skip the RMW) and `popcount_bits`; both the forced-bucket starts pass and the resident gather parallel loop use them and drop the shared `seen_total` atomic. The `seen_count == k` proof is now a post-pass popcount over the k-bit map. Serial workers=1 paths are unchanged. |
| `xsa/runtime/pfp/vocab_buckets.hpp` | `materialize_bucket_vocab` keeps the existing memory-sized source span (`window/sizeof(VocabRequest)`) as a limit, but chooses `sources` so a corpus smaller than the grant still gets one source range per worker (bounded by the priced `max_streams - max_targets` budget). `source_span = ceildiv(n, chosen_sources)`, `sources = ceildiv(n, source_span)` and `groups = min(workers, sources, max_groups)`; every source still fits the priced sort window (`run.bytes <= window`), cross-source seam validation is unchanged, and direct-target words remain disjoint. Tight-memory/multi-target runs keep their previous refusal semantics and spool merge. |
| `xsa/tests/pfp_vocab_buckets.py` | Adds a 64 MiB one-target grant case proving `source_ranges == workers` and `groups == workers` with exact bytes, plus a 100k-occurrence/1000-type duplicate fixture that exercises relaxed first-occurrence claims, the post-pass seen count, both writers and exact `vocab`/`vocab-buckets` output. Existing refusals unchanged. |

## 3. Paired measurements (shared host; load recorded in every log)

All pairs ran sequentially on the same host with the same inputs and binaries;
no other benchmark of ours ran concurrently. Pins, hashes, counters and column
bytes are deterministic; wall/CPU are shared-host observations, not a quiet
window claim.

### 3.1 Ordinary default full `xsa build` pins (fresh scratch, `taskset 0-255 nice -n 10`, `-v`)

| fixture | base pin / bytes | cand pin / bytes | cmp_rc | wall base→cand | CPU base→cand (user+sys) | max RSS base→cand | scratch bytes base→cand |
|---|---|---|---:|---:|---:|---:|---:|
| 100 MB | `ee8d83b1…` / 91,598,584 | identical | 0 / 0 | 17.46→**16.08 s** (0.921x) | 204.60→**187.63 s** (0.917x) | 3,270,696→3,281,424 KiB | 368,111,349→368,111,355 |
| 1 GB | `5aa10bac…` / 846,903,896 | identical | 0 / 0 | 77.37→**72.82 s** (0.941x) | 3,689.62→**3,591.01 s** (0.973x) | 50,038,560→49,971,480 KiB | 3,549,280,600→3,549,280,590 |
| 10 GB | `5f133df3…` / 7,780,454,408 | identical | 0 / 0 | 1016.18→**959.83 s** (0.945x) | 89,117.83→**89,721.10 s** (1.007x) | 231,946,148→233,160,296 KiB | 33,710,043,036→33,710,043,041 |

Load averages before→after: 100 MB base `8.79/12.62/17.98` → `11.13/12.96/18.01`,
cand `11.13/12.96/18.01` → `11.67/12.98/17.93`; 1 GB base `11.67/12.98/17.93`
→ `35.38/21.20/20.45`, cand `35.38/21.20/20.45` → `43.99/28.76/23.25`;
10 GB base `16.42/20.23/21.37` → `29.44/86.63/77.03`, cand `22.78/81.40/75.51` → `24.52/88.39/96.39`.
The 10 GB full pair's whole CPU was 1.007x (wall 0.945x) while its prep phase
sum fell 0.471x and `raw-to-prepared` fell 0.554x: the range-fragment tail and
rising host load (5/15-min load 81–96 during the candidate arm) dominate the
whole-command CPU. FS block counters (GNU time): 100 MB 220,096→220,096 in /
1,704,552→1,704,528 out; 1 GB 2,201,480→2,201,448 in / 21,198,272→21,198,240
out; 10 GB 24,898,040→41,519,416 in / 276,882,624→244,240,848 out (shared page
cache/scratch writeback variance; scratch bytes and pins are exact).

Prep phase walls from the same ordinary-default `-v` logs:

| phase | 100 MB base→cand | 1 GB base→cand | 10 GB base→cand |
|---|---:|---:|---:|
| `parse` | 0.303→0.264 s | 2.500→2.455 s | 26.892→23.108 s |
| `parse P1` (id-parse) | 0.082→0.069 s | 0.622→0.463 s | 5.145→3.588 s |
| `rank P1` (leaf) | 0.072→0.070 s | 0.594→0.570 s | 4.111→3.795 s |
| `vocab` | 0.769→**0.253 s** | 4.542→**2.059 s** | 93.538→**30.591 s** |
| phase sum | 1.226→**0.656 s** (0.535x) | 8.258→**5.547 s** (0.672x) | 129.686→**61.082** s (0.471x; -52.9%) |
| `raw-to-prepared` | 1.504→**0.956 s** (0.636x) | 10.708→**8.113 s** (0.758x) | 148.328→82.227 s (0.554x; -44.6%) |

All five compact columns are byte-identical base vs candidate in each full
build (and to the shipped pins): 100 MB `3df1eb19/883a2394/a514dc3a/c39cba9b/4c1799b5`,
1 GB `6d4b3e6e/5263070b/8c4c96e7/3fef67bd/12ed89a2`, 10 GB
`99a67029/17781cbf/49a0c7ed/861d6002/1d372751`.

### 3.2 Fresh-column prep stage benches (32 workers, `taskset 0-63`, grant 650 GB)

1 GB (`base` → `cand`):

| stage | wall s | user+sys s | max RSS KiB | keys |
|---|---:|---:|---:|---|
| parse | 2.11→1.90 | 36.38→32.93 | 2,736,140→2,736,128 | identical `PFP_PARSE` counters; columns exact |
| id-parse | 0.51→0.40 | 2.40→2.24 | 374,836→374,796 | identical counters; columns exact |
| rank leaf | 0.48→0.41 | 7.07→6.47 | 1,052,688→1,052,684 | inverse `3fef67bd…` exact |
| **vocab (resident)** | **3.77→2.02** | **75.99→20.83** | 2,588,684→2,588,800 | `workers=32`, `PFP_VOCAB_GATHER` k=25,336,659 bytes=1,343,565,825 |
| sum | 6.87→**4.73** (0.689x) | 121.85→**62.47** (0.513x) | — | all eight column hashes (five root + level-1 parse/typemeta/census) identical base/cand |

10 GB (`base` → `cand`):

| stage | wall s | user+sys s | max RSS KiB | keys |
|---|---:|---:|---:|---|
| parse | 19.22→19.35 | 335.53→345.04 | 29,171,712→29,149,188 | identical phase counters/hashes; host I/O noise |
| id-parse | 4.78→3.56 | 17.30→16.51 | 3,729,412→3,729,416 | identical counters; columns exact |
| rank leaf | 4.01→3.94 | 64.46→63.29 | 11,098,376→11,094,288 | inverse `861d6002…` exact |
| **vocab-buckets** | **96.23→30.86** | **434.06→256.17** | 30,448,988→30,047,416 | base `source_ranges=1 groups=1`; cand `source_ranges=32 groups=32`; `request_spool=5,627,345,352`, `payload_spool=0`, `fragments=234,472,723` both; output `1d372751…` |
| sum | 124.24→**57.71** (0.465x) | 851.35→**681.01** (0.800x) | — | all eight column hashes (five root + level-1 parse/typemeta/census) identical base/cand |

The 10 GB vocab stage trades system time (page faults on the 12.88 GB
`MAP_SHARED` output: 46.32→172.45 s, spread over 32 lanes) for a 304 s user-CPU
reduction; average occupancy rises 4.32→8.30 cores of 32. The remaining floor is
the serial Phase A (8.8–9.5 s; 1.87 GB offsets + 5.63 GB request spool),
`fdatasync` (3.9–5.2 s) and page-fault/writeback bandwidth for the 12.88 GB
output; no alternate writer or spool is introduced.

### 3.3 10 GB, 68 GB-grant, 6-source shape pair (100 GB projection anchor)

Same fresh columns, `vocab-buckets RAW DIR 68000000000 32`; base selects
`source_ranges=6 groups=6` (as at 100 GB), candidate selects 32/32. Both output
`1d372751…`.

| run | load before→after | wall s | user+sys s | avg cores | max RSS KiB | source_ranges / groups |
|---|---|---:|---:|---:|---:|---|
| base (1) | `19.55/23.26/22.24`→`19.90/23.16/22.29` | 53.26 | 815.94 | 15.32 | 29,195,440 | 6 / 6 |
| cand (1) | `19.90/23.16/22.29`→`23.88/23.83/22.55` | **36.33** (0.682x) | **274.70** (0.337x) | 7.56 | 29,770,388 | 32 / 32 |
| base (2) | `16.91/22.14/22.02`→`18.29/22.05/22.02` | 52.74 | 838.45 | 15.89 | 29,263,660 | 6 / 6 |
| cand (2) | `18.29/22.05/22.02`→`21.32/22.49/22.18` | **32.90** (0.624x) | **248.87** (0.297x) | 7.56 | 29,407,284 | 32 / 32 |

Output size 12,880,853,680 B, fragments 234,472,723, request_spool
5,627,345,352, payload_spool 0 identical in all arms; source_pages vary only
by the priced monotone cursors (2,429,631–2,429,661), as in W64/W75.

### 3.4 10 GB lift stage bench (W90 geometry, 32 workers, 64 GiB grant)

Same 10 GB compact columns (`parse.u64` `99a67029…`, `typemeta` `17781cbf…`,
`level-1/parse.u64` `763f424c…`); `pfp_lift LOWER CHILD OUT 32 68719476736 15203877477`.
Both arms have `slab_pages=621416 slab_pages_needed=621416 slab_complete=1
slab_evictions=0 slab_reloads=0`, 67 ranges, 3 waves, identical
`shared_groups=608,619`, `posting_bytes=5,054,286,784`, `array_bound=11,880,484,224`
and inverse `861d6002…`.

| quantity | base | cand | ratio |
|---|---:|---:|---:|
| wall s | 38.87 | **26.16** | **0.673x** |
| `PFP_LIFT_TIME total` | 37.386 | **24.978** | **0.668x** |
| view / count / plan | 1.124 / 1.327 / 0.000 | 0.826 / 0.868 / 0.000 | 0.735 / 0.654 |
| route / sort | 12.996 / 13.133 | **7.558 / 8.760** | 0.582 / 0.667 |
| expand / finish | 7.236 / 1.570 | 6.417 / **0.550** | 0.887 / 0.350 |
| user+sys CPU s / max RSS KiB | 263.68 / 11,620,248 | 221.25 / 11,622,648 | 0.839 / 1.0002 |

This bench is not the 10 GB default rank path (`stream_rank` leaf is selected at
10 GB); it measures the ordinary-default lift code that runs at 100 GB.

## 4. Exactness and validation

- **Pins**: 100 MB `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  / 91,598,584 B; 1 GB `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
  / 846,903,896 B; 10 GB `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`
  / 7,780,454,408 B. External `cmp_rc=0` against the certified references on
  every base and candidate ordinary-default arm (`logs/full/*.cmp-rc.txt`,
  `*.index.sha256`, `*.index-size.txt`).
- **Columns**: all five compact columns byte-identical base vs candidate at
  100 MB, 1 GB and 10 GB in both full builds and stage benches; hashes equal
  the shipped pins above.
- **Stage tests (candidate bundle; all rc 0, `logs/tests/stage-tests.log`)**:
  `pfp_vocab_buckets.py` (existing + new grants/duplicate/refusal cases),
  `pfp_parse.py`, `pfp_lift.py`, `pfp_hash_split.py`, `pfp_rows.py`,
  `pfp_row_funnel.py`, `raw_rank_view64_scatter.py` (11 refusals),
  `raw_rank_view64_test.py`, `pfp_direct_summary_seam.py`,
  `build_pfp.py`, `build_pfp_resume.py`, `default_fast_stack_guard.py`
  (`DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0
  compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128
  max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000
  w48_read_staging=1 w49_wires_run_overlap=1`).
- **Cargo tests** (`logs/tests/cargo-test.log`): `cargo test --release --locked
  --manifest-path xsa/Cargo.toml -p xsa` gives 145 passed, 5 failed, 2 ignored
  — the same five pre-existing baseline failures as merged main W104/W105
  (`build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
  `chain::tests::finish_as_gb_parses_and_defaults`,
  `chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias`,
  `chain::tests::wit_ram_over_the_memory_cap_is_refused`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`);
  0 new failures.
- No guard evasion: no env/flag/product-path change; `default_fast_stack_guard`
  passes; no hidden artifact/spool shape was added (vocab `payload_spool=0`,
  `request_spool` unchanged, scratch bytes identical within log tail).

## 5. Honest 100 GB projection (no 100 GB run)

W92 ordinary-default 100 GB prep was **1,632.807 s** = parse columns 400.173 +
id/lift/inverse 477.258 (`PFP_LIFT_TIME total 384.674`) + vocab 662.121 +
post-vocab finalize 93.255. No 100 GB run was launched here.

- **Vocab (100 GB)**: the measured 10 GB 68 GB-grant pair is the same
  6-source/1-target shape as W92's 100 GB vocab and measured **0.624–0.682x
  wall / 0.297–0.337x CPU**. Unchanged floors at 100 GB are larger: the serial
  Phase A (~90 s projected), the 118 GB `fdatasync` (~60 s at W82/W90) and
  page-fault/writeback for 118 GB output; the fixed-width load/store and claim
  savings scale with bytes. Conservatively projecting **0.70–0.85x** gives
  **~460–560 s (save ~100–200 s;** optimistic same-shape linear bound 410–450 s).
- **Lift (100 GB)**: the 10 GB lift bench measures every phase ratio
  (0.582 route, 0.667 sort, 0.887 expand, 0.350 finish, total 0.668x). Applying
  a conservative **0.70–0.85x** to W92's 384.674 s lift gives **~270–330 s
  (save ~55–115 s)**; the ordinary-default lift at 100 GB has the same 67-range,
  3-wave, 32-worker geometry as the bench (W92 `PFP_LIFT_TIME ... ranges=67
  waves=3`).
- **Unchanged**: parse columns (no wall claim; phase counters identical),
  id-parse minor (not claimed), post-vocab finalize 93.255 s (W90 hash fusion
  already removed duplicate passes), and all non-prep stages.
- **Prep total**: **~1,320–1,480 s (save ~150–315 s; central ~1.40 ks, 0.86x
  W92 prep; 0.33–0.37x W57's 3,958 s prep)**. Composing with W105's Wires+Run
  projection (~3.57–3.77 ks) and unchanged remaining stages, an ordinary
  default 100 GB build projects ~7.5–7.9 ks — still above the 6,606 s one-day
  budget by ~0.9–1.3 ks. No one-day or Pile claim follows.

## 6. Residual risks / next steps

1. **No 100 GB run** (lane instruction); all 100 GB numbers are projections
   from exact 100 MB/1 GB/10 GB measurements and W92/W75/W90 receipts. The
   100 GB host working set (118 GB vocab) is larger than the measured fixtures.
2. **Shared-host load**: 1 GB full pair ran under rising load (`11.7→44.0`),
   10 GB shape pairs under load ~17–24 and base 10 GB full under the recorded
   load. Wall ratios are observations, not quiet-window claims; pins, columns,
   counters and exact work counts are deterministic.
3. **Vocab remaining serial floors**: Phase A (serial ID loop + request spool),
   `fdatasync` of the 118 GB output at 100 GB, and page-fault/writeback on the
   `MAP_SHARED` output remain. At 10 GB the candidate stage is 30.86 s wall at
   8.30 avg cores of 32 (base 4.51); raising occupancy further needs a bounded
   per-lane request-spool and prefault/output-write design, not another source
   split.
4. **Fixed-width load/store scope**: `xsacol::load`/`store` are shared by
   prep, rank, lift and route column readers; the switch is exact for all
   widths (default keeps `memcpy`) and all pins/tests pass. The observed 100 MB/
   1 GB/10 GB full pins and 10 GB lift inverse confirm byte identity; any
   non-prep performance change is incidental and not claimed.
5. **10 GB lift bench is not the 10 GB default**: ordinary default chooses the
   direct `stream_rank` leaf at 10 GB; the lift bench is the 100 GB-path anchor
   at the same W90 geometry and keeps one-expansion/lift semantics.
6. **One-day remains blocked** by Wires+Run/Route and post-helper tail as W92/
   W105 recorded; this lane reduces prep/vocab waste only.

## 7. Receipt contents

- `README.md`, `commands.txt`, `metrics/metrics.json`,
  `scripts/{run_default_arm.sh,run_stage.sh,run_prep_stage_pair.sh,build_metrics.py,verify_w106.py}`
- `identity/` (`version-base.json`, `version-cand.json`, `xsa.sha256`,
  `bundle-*.sha256`, `bundle-*-path.txt`, `source-diff.patch`, build logs/times,
  pre-commit status)
- `logs/full/` (100 MB/1 GB/10 GB base/cand `-v` stderr, GNU time, load/free,
  pins/sizes/cmp, scratch bytes, column hashes)
- `logs/stage/` (1 GB/10 GB fresh-column stage pairs, 68 GB-shape vocab pairs,
  10 GB lift bench and leaf child, column hashes, lift inverse hashes)
- `logs/tests/` (`stage-tests.log`, `cargo-test.log`)
- `logs/profile-breakdown.txt` (temporary-timer base profile; timers not in diff)
