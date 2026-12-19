# W60 — compact parse representation production seam (fleet step 1)

Base: `main` `17d37a83` ("docs: dispatch W60-W65 fleet for compact parse, rank
store, single-order, assembly, Route"). Isolated worktree; **one writer**; no
push/merge; no Emender/Tier-2/Architecture-B edits; no new product flag, gate,
or alternate builder; no 100 GB run. Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/online-tape-machine/compact-parse-w60/`.

## 0. Result in one paragraph

The W58 compact-column prototype is now the **single default `xsa build --pfp`
path** with versioned headers and explicit legacy refusal by name. `typemeta`
(`XSCTYP01`, 64 B header + packed `width(n)` stride + `width(m)` frequency +
terminal id) replaces 24 B/type `phrases.ref`; `parse.u64` (`XSCIDS01`, 64 B +
packed `width(k)` IDs, 1/2/4/5/8 byte canonical widths) and `inverse`
(`XSCINV01`, 64 B + packed `width(m)` ranks) replace the u64 columns; `vocab`
and `histogram` stay unchanged. All production consumers (`parse`,
`stream_rank`, `pfp_lift`, `raw_rank_view64::View`, `rows`, `range_native`,
`range_fragment`, `forward`/context) read only these magics and reject
headerless u64 files by magic/name; `build_pfp` additionally refuses a legacy
`phrases.ref` by name before any stage adoption; journal parameters and
identity checks carry the format names. Route's root radix census now iterates
vocab+typemeta (`source=dictionary_typemeta`) without View head/rank columns;
View, rank columns and full refined postings remain necessary for row emission.
Exact pins `ee8d83b1…` (100 MB) and `5aa10bac…` (1 GB) reproduce byte-for-byte;
100 MB columns fall `253,743,740 -> 185,348,212 B` (0.7305x) and 1 GB
`2,460,192,105 -> 1,800,533,545 B` (0.7319x). A 10 GB compact-column prep +
plan-only run produced the exact M1/merged plan SHA
`d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`
(5,926 B) with `source=dictionary_typemeta`; a full 10 GB product run was not
affordable under the recorded host load. No 100 GB run.

## 1. Versioned compact column layouts (exact wire)

All little-endian, 64-byte header, canonical width:
`width(x)=1 if x<=0xff; 2 if x<=0xffff; 4 if x<=2^32-1; 5 if x<=2^40-1; else 8`.

| file | magic | header fields (bytes 8..) | payload |
|---|---|---|---|
| `parse.u64` | `XSCIDS01` | `m, k, width(k-1)` + reserved | `m × width(k-1)` packed IDs, every value `< k` |
| `typemeta` | `XSCTYP01` | `k, m, n, terminal_id, freq_width(m), stride_width(n)` + reserved | `k × width(m)` frequencies, then `k × width(n)` strides |
| `inverse` | `XSCINV01` | `m, width(m)` + reserved | `m × width(m)` one-based ranks, END=0 |

`typemeta` replaces `phrases.ref`: dictionary extent/frequency/head group are
derived from packed frequencies in lexical ID order; stride is stored packed
and also checked against the obligatory `vocab` word extent; terminal is the
unique `terminal_id`. `vocab` remains the raw sequential dictionary table;
`histogram` remains the 2,048 B 256-byte histogram. Refusals name the column,
field and expected magic:

* `PFP_COLUMN_REFUSED name=phrases.ref field=legacy_24b_ref retired expected=typemeta`
* `PFP parse.u64 format: expected XSCIDS01 packed header (legacy u64 tape refused)`
* `PFP inverse format: expected XSCINV01 packed header (legacy u64 inverse refused)`
* `PFP typemeta format: expected XSCTYP01 packed header (legacy phrases.ref refused)`

`build_pfp.rs` calls `columns::refuse_legacy_columns(&cols)` before any stage
adoption, checks `ids.k/meta.m/tape_len/typemeta_len` geometry, and records
`tape_format=XSCIDS01`, `typemeta_format=XSCTYP01`,
`inverse_format=XSCINV01` in stage journal params; no legacy reader path
exists. `range_native`/`range_fragment` identity lists now require
`typemeta`; `PFP_COLUMNS` is
`["parse.u64","typemeta","inverse","histogram","vocab"]`.

## 2. Consumer changes (all exact, no product gate)

* `xsa/runtime/pfp/parse.cpp`: normal MSD naming and `--naming=hash-split` write
  packed `parse.u64` and `typemeta`; `parse.u64` is reserved with a 64 B header
  and packed in place (future ascending words cannot be overwritten because
  `w<=8`). Recursive `pfp_parse ids` reads a compact packed lower tape only,
  validates every symbol `< k`, and decodes the bounded lower alphabet into the
  naming workspace (charged to `-m`; see residual risks). `vocab` gathers the
  representative payload from the first text-order occurrence using a k-bit
  seen map; `vocab-buckets` uses an unlinked packed representative-start
  scratch (k×width(n)) and the same packed widths/frequencies, never a row
  spool.
* `xsa/runtime/rolling/parse64.cpp`: `stream_rank` reads packed `parse.u64`
  (canonical header/size bounds) and writes packed `inverse`; `plan` unchanged;
  exact certify/permutation checks unchanged.
* `xsa/runtime/pfp/lift.cpp`, `pages.hpp`, `lift_buckets.hpp`: read packed
  lower tape, child `parse.u64`, `typemeta`, `inverse`; decode packed scalar
  access (including page-straddling widths) for postings/sort/expand; write
  packed `inverse` (Scatter packs write-back pages; LiftBuckets writes its
  temporary encoded bucket slots in place and compacts to packed blocks before
  resizing to the final `HEADER + n*width(n)` extent). Lower-tape resident
  accounting uses the packed byte extent.
* `xsa/runtime/rolling/raw_rank_view64.hpp`: `TypeTape` maps the packed tape
  and retains the mapped typemeta; `from_parse` reads `typemeta` frequencies and
  strides (no `phrases.ref`), validates `vocab` word extents against stride/
  terminal, and scatters from packed inverse ranks. `PFP_VIEW_SCRATCH`
  reports `stride_bytes=0` and `input_parse_bytes` as the packed extent.
* `xsa/runtime/pfp/rows.cpp`, `range_native.cpp`: open/validate compact
  headers, pass `typemeta` to `View::from_parse`, and record actual packed
  column sizes in the plan header/identity; `range_native` repeated identity
  checks compare against `typemeta`.
* `xsa/src/build_pfp/forward.rs`: context navigation reads the packed tape
  header, decodes IDs by width, and obtains the terminal id from `typemeta`
  (not the old last-u64 read); `nav_bytes` uses `m` explicitly.
* `xsa/runtime/rolling/finite_route64.hpp`: for a PFP View with dictionary
  metadata (`dictionary_available()`), Route's root census iterates
  `vocab + typemeta` in lexical ID order with the same two-digit key
  function, weights, page counts, stripe assignment and `census_bytes`; the
  non-PFP/lexical-superband View path is unchanged. Full posting encoding,
  refinement and emission still use the View/rank data.

## 3. Exact gates and measurements

All timed commands were wrapped in `/usr/bin/time -v` on `/mnt/nvme2n1`, fresh
scratch, explicit `taskset` masks, host load recorded below. The host was
shared; timings are directional, not quiet-window headlines.

| gate | pin / result |
|---|---|
| 100 MB full (`real-v10-map100`, 100,000,503 B) | **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**, 91,598,584 B |
| 1 GB full (`rolling-build-1g`, 1,000,000,665 B) | **`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`**, 846,903,896 B |
| 10 GB plan-only (10,000,000,000 B; compact columns) | **`d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`**, 5,926 B, exact M1/merged plan |

| quantity | 100 MB full | 1 GB full | 10 GB plan-only |
|---|---:|---:|---:|
| host load at start | `143.14 85.42 89.39` | `199.36 105.91 96.10` | `156.63 81.36 86.87` |
| wall / user / sys s | 32.10 / 195.99 / 6.85 | 466.88 / 2757.49 / 75.32 | 174.87 / 2631.42 / 219.36 |
| avg CPU / max RSS KiB | 631% / 2,937,816 | 606% / 8,894,228 | — / 24,063,368 |
| contexts `text_at_calls=0` | 16 / 16 (0 nonzero) | 142 / 142 (0 nonzero) | n/a |
| journal / writer / tail | v4 / chi-only / tail-v2 | v4 / chi-only / tail-v2 | v4 / chi-only / tail-v2 |
| no spool (`rows.*`/sideband/transport/.runs) | yes | yes | n/a |
| root census source / s | `dictionary_typemeta` / 0.1293 | `dictionary_typemeta` / 1.8970 | `dictionary_typemeta` / 6.6026 |

10 GB compact-column prep (manual stages, same host load): parse 37.18 s wall
(177.06 user / 66.58 sys, 29,222,912 KiB max RSS), `stream_rank` 7.02 s wall
(26.48 user / 11.32 sys, 11,166,096 KiB), `vocab` 649.96 s wall (144.73 user /
501.68 sys, 25,654,608 KiB; host contention on the ordinary mapped destination
path). Plan-only View+Route: `PFP_VIEW_PHASES total_s=25.54`,
`route_wall_s=128.35`, `PFP_RADIX source=dictionary_typemeta
root_buckets=31355 final_bands=297 max_depth=25 target=50000000`.

### Column bytes vs current

| scale | parse.u64 new/old | inverse new/old | typemeta new / refs old | vocab | total new / old | saved | ratio |
|---|---:|---:|---:|---:|---:|---:|---:|
| 100 MB | 12,682,188 / 25,364,248 | 12,682,188 / 25,364,248 | 21,515,800 / 64,547,208 | 138,465,988 | 185,348,212 / 253,743,740 | 68,395,528 | 0.7305 |
| 1 GB | 127,136,168 / 254,272,208 | 127,136,168 / 254,272,208 | 202,693,336 / 608,079,816 | 1,343,565,825 | 1,800,533,545 / 2,460,192,105 | 659,658,560 | 0.7319 |
| 10 GB | 1,272,658,016 / 2,545,315,904 | 1,272,658,016 / 2,545,315,904 | 2,110,254,571 / 5,627,345,352 | 12,880,853,680 | 17,536,426,331 / 23,598,832,888 | 6,062,406,557 | 0.7431 |

`typemeta` includes both packed stride (`width(n)`) and frequency (`width(m)`);
the W58 receipt projected frequency-only (`8.250 GB` at 100 GB vs `16.501 GB`
u64), so this exact layout keeps the stride needed by `parse/vocab` and lift
and saves 0.735–0.743x of the old columns (about 53% of the old
parse+inverse+refs set). `vocab` is obligatory and unchanged.

## 4. Tests run

Passed with the rebuilt release bundle (`/tmp/w60bin` is the same bundle stages
compiled from `build_tools.py`):

```
python3 -B xsa/tests/pfp_parse.py /tmp/w60bin/pfp_parse /tmp/w60bin/stream_rank
python3 -B xsa/tests/pfp_lift.py /tmp/w60bin
python3 -B xsa/tests/pfp_hash_split.py /tmp/w60bin/pfp_parse
python3 -B xsa/tests/pfp_vocab_buckets.py /tmp/w60bin/pfp_parse
python3 -B xsa/tests/pfp_rows.py /tmp/w60bin
python3 -B xsa/tests/pfp_row_funnel.py /tmp/w60bin
python3 -B xsa/tests/raw_rank_view64_scatter.py
python3 -B xsa/tests/pfp_direct_summary_seam.py /tmp/w60bin
python3 -B xsa/tests/build_pfp.py xsa/target/release/xsa
python3 -B xsa/tests/build_pfp_resume.py xsa/target/release/xsa
python3 -B xsa/tests/default_fast_stack_guard.py
python3 -B xsa/runtime/rolling/raw_rank_view64_test.py /tmp/w60bin/pfp_rows
```

`pfp_parse/lift/hash_split/vocab_buckets` fixtures now build packed headers and
decode them; corruption/refusal cases still expect the exact named causes;
`build_pfp.py` passes full product, journal adoption, vocab-writer switch and
legacy-refusal checks; `default_fast_stack_guard.py` enforces compact magics,
`PFP_COLUMNS=typemeta`, legacy-column refusal, and dictionary census wiring.
Full `cargo build --release --offline --locked` succeeded after the final edit.

## 5. Remaining dependency / residual risks

* **View and full postings still required.** Dictionary-only root census
  replaces only the census pass (View rank/head access). `rawview::View` still
  builds ordinal/starts/position/psi/heads/aligned/RMQ (58.3 MB at 100 MB,
  647.6 MB at 1 GB, 7.437 GB at 10 GB) for Route encode/refine and row
  emission, and the refined posting partition remains (100 MB 113,966,208 B;
  1 GB 1,231,887,544 B; 10 GB 12,534,629,464 B). W61/W52/W53 remain the next
  seams for rank-store and band-local emission.
* **Recursive ID parse workspace.** `pfp_parse ids` decodes the packed lower
  tape into a contiguous `U[n]` workspace (checked against `-m`; 25.4 GB at
  100 GB). This is not a retained column or spool but is an anonymous RSS cost
  if level-2 is entered; `rank_tape` still chooses direct/lift per census.
* **Lift bucket temporary extent.** `LiftBuckets` uses in-place 8 B encoded
  bucket slots in the destination `inverse` file and compacts to the packed
  extent before the composite rank receipt; retained column bytes are compact,
  but the transient peak while a bucketed lift is active is still the old
  `8n` destination extent. `Scatter` writes packed pages directly.
* **Vocab bucket scratch.** The optional forced/auto bucket writer uses an
  unlinked packed start scratch (`k×width(n)`) and its existing request/payload
  bucket spools; no retained column or row spool is added. At 10 GB the
  ordinary vocab stage took 649.96 s under host load (the bucket writer is
  still selected only at its existing thresholds).
* **10 GB full product not run.** Host load 156–199 across the window and 1 GB
  full wall 466.88 s imply a >1 h 8-worker full 10 GB run; the exact plan-only
  parity and compact-column build were run instead. No 100 GB run.
* One-day wall is not claimed: prep/columns just became smaller; lift/rank/row
  compute remains (see W58/W59 conclusion and W64/W65).
