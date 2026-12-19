# W64 — prep / vocab / lift optimization on the compact-column default path

Base: `main` `475fad8b` ("docs: dispatch W66 combined default100GB gate and W64
prep optimization"). Isolated worktree; **one writer**; no push/merge; no
Emender/Tier-2/Architecture-B edits; no product flag, gate or alternate
builder; no 10 GB full or 100 GB run (W66's full 100 GB run was executing on
the same host throughout; every timing here is contended/directional). Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/online-tape-machine/prep-w64/`.

## 0. Result in one paragraph

The ordinary raw `xsa build` default path now gives its prep stages a **bounded
adaptive team** (same corpus-size group formula as the range geometry, capped
at 32 and CPU affinity; explicit `-j` still fixes one width and non-raw legacy
adapters keep the historical 4-worker default) and parallelizes the hot vocab
work that was single-threaded: the resident vocab gather / bucket start scan,
the bucket writer's per-source sort+gather, and the independent full-file
SHA-256 passes in receipt building and the range-fragment input identity. All
products are byte-identical: pins `ee8d83b1…` (100 MB) and `5aa10bac…` (1 GB)
reproduce exactly, contexts are 16/16 and 142/142 zero, journal v4 / chi-only /
tail-v2, no spool, and the 1 GB range-fragment identity shas equal W60's. In a
clean /dev/shm stage bench (raw on nvme2n1, taskset-limited) 100 MB prep stages
fall `1.23 -> 0.66 s` (0.54x) and 1 GB `13.70 -> 5.63 s` (0.41x), with
identical column SHAs; the forced bucket writer at 1 GB (6 sources/1 target,
the 100 GB shape) falls `15.28 -> 7.43 s` (0.49x). The full 1 GB default build
under W66 contention falls `103.60 -> 93.07 s` wall and `raw-to-prepared`
`17.56 -> 8.18 s` (0.466x), exact pin. A 1 GB direct `pfp_lift` w4/w32 run
(`89.36 / 89.61 s`) shows lift is expand-bound (85 s serial), so the 100 GB
projection is bounded to **~2.55 ks (2.3–2.8 ks, 0.58–0.71x of W57's 3,958 s
prep)**: parse phase sum 1,020 -> ~309 s projected from 1 GB ratios, lift sort
324 -> ~150 s, vocab 986 -> ~550 s, post-vocab finalize 365 -> ~230 s. No
10 GB/100 GB run; projection is explicitly directional.

## 1. Changes (all default path, no product flags)

| file | change |
|---|---|
| `xsa/src/build_pfp.rs` | `prep_default_workers(n,cpus)`: `groups=clamp(n/6.25MB,1,512)`, `cap=min(32,cpus)`, `workers=clamp(groups,4,cap)`. Used only when the source is raw and `-j` was not explicit; explicit `-j` and non-raw adapters are unchanged. The one `workers` string feeds parse, `pfp_parse ids`, `stream_rank`, `pfp_lift`, and the vocab stage's new optional 6th `WORKERS` argument. `Receipt::build` hashes multi-output stages (parse tape+typemeta+histogram) concurrently with the same path/sha/size order. |
| `xsa/runtime/pfp/parse.cpp` | `pfp_parse vocab RAW DIR [GRANT [WORKERS]]` and `vocab-buckets RAW DIR MEMORY [WORKERS]` (old arity keeps `WORKERS=1`, so fixtures behave as before). Resident gather (`workers>1`) uses two bounded width-prefix passes over the packed tape, then per-chunk `PositionGather` plus one atomic first-occurrence claim per type; destination words are disjoint by ID and any occurrence of an ID has the identical finite word. The forced-bucket start scan uses the same two-pass prefix + atomic start store. `PFP_VOCAB_GATHER` reports `workers=`; `PFP_PARSE`/`PFP_ID_PARSE` report `workers=`. The in-place packed-tape rewrite stays ascending/serial: a parallel variant is unsafe because slot `j`'s packed bytes can overlap an earlier slot's eight-byte read (measured corruption then reverted; see §6). |
| `xsa/runtime/pfp/vocab_buckets.hpp` | The bucket writer builds K independent target-spool groups (`K = min(workers, sources, fd/mem fanout, memory/4 / max_run_bytes)`) and sorts+gathers source runs in parallel (`omp for` over groups; each run's target fragments stay disjoint). K=1 reproduces the old single-spool layout for tight-memory tests. Cross-range representative monotonicity is validated up front (source ranges partition positions); Phase C merges all K spools per target window and still proves `copied==length`. `PFP_VOCAB_BUCKETS` reports `workers=` and `groups=`; `source_ranges`, `target_ranges`, `fragments`, `request_spool` and `payload_spool` are unchanged. |
| `xsa/src/range_fragment.rs` | `input_identity` hashes raw, seps and the five compact columns concurrently with scoped threads, preserving the exact JSON entries/order and full-file reads (the resume/tamper refusal contract is unchanged; the 1 GB candidate journal identity shas equal W60's). |
| `xsa/tests/pfp_vocab_buckets.py` | Exercises both writers at `workers=1` and `workers=4` (exact output, `workers=`/`groups=` markers) and adds exact refusals for a packed parse ID outside the alphabet in both writers and both worker widths. |
| `xsa/tests/default_fast_stack_guard.py` | Source guard for the bounded prep worker formula/wiring and vocab worker accounting. |
| `docs/build-pfp.md`, `-j` help | Document bounded adaptive prep team versus explicit `-j` / legacy default. |

No wire format, compact header, journal receipt format, grant, target, product
option or builder changed. Column bytes are identical (`185,348,212 B` at
100 MB, `1,800,533,545 B` at 1 GB).

## 2. Exact gates (candidate bundle `373bbe7d…`, xsa sha `e2a42e94…`)

| gate | result |
|---|---|
| 100 MB full default (`real-v10-map100`, taskset 0-15, fresh scratch) | **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**, 91,598,584 B — exact |
| 1 GB full default (`rolling-build-1g`, taskset 0-63, fresh scratch) | **`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`**, 846,903,896 B — exact |
| contexts `text_at_calls=0` | 16/16 (100 MB), 142/142 (1 GB), 0 bad |
| journal / writer / tail | `xsa-range-fragment-v4` / `chi-only` / `xsa-range-tail-v2` |
| no spool (`rows.*`, `sideband.*`, `*.transport`, `*.runs`, state files) | none (0) |
| 1 GB identity shas vs W60 | raw, map_seps, parse.u64, typemeta, vocab, inverse, histogram all equal |
| columns disk | 100 MB `185,348,212 B`, 1 GB `1,800,533,545 B`; identical base/candidate |
| range-fragment work disk | 100 MB `140,299,542 -> 140,299,701 B`; 1 GB `1,484,792,507 -> 1,484,792,533 B` (unchanged) |

## 3. Measured deltas (all contended by W66 on the shared host)

### 3.1 Full ordinary builds (default, no `-j`; W66 running)

| quantity | 100 MB base | 100 MB cand | 1 GB base | 1 GB cand |
|---|---:|---:|---:|---:|
| host load before | `9.26 21.81 49.90` | `7.80 9.23 19.55` | `13.39 10.41 19.66` | `12.59 9.91 19.55` |
| wall s | 17.75 | 17.78 | 103.60 | **93.07** |
| user / sys s | 176.07 / 6.82 | 188.05 / 7.89 | 2,782.59 / 180.88 | 2,853.32 / 212.15 |
| avg CPU % | 1,030 | 1,101 | 2,860 | 3,293 |
| max RSS KiB | 3,199,456 | 3,207,028 | 41,171,984 | 41,194,024 |
| `raw-to-prepared` s | 1.518 | 1.597 | 17.562 | **8.178** (0.466x) |
| parse stage s | 0.369 | 0.922* | 4.454 | **2.410** |
| `pfp_parse ids` s | 0.057 | 0.060 | 0.572 | **0.480** |
| `stream_rank` s | 0.093 | 0.051 | 0.949 | **0.417** |
| vocab stage s | 0.742 | **0.293** | 9.177 | **2.749** |
| prep phase sum s | 1.261 | 1.326* | 15.152 | **6.056** (0.400x) |

\* At 100 MB the candidate's 16-worker `pfp_parse` scan ran while W66 was
thrashing dirty page cache (the candidate's clean stage bench below measures
parse `0.43 -> 0.26 s`); the 100 MB full wall is unchanged. Range-fragment
session wall was unaffected (1 GB: `66.801 -> 66.841 s`). The candidate prep
uses more CPU (expected parallel work; OpenMP barrier spin is included) and
the same peak RSS (range helper dominates).

### 3.2 Clean prep stage bench (/dev/shm scratch, raw on nvme2n1, exact SHAs)

Base = 4 workers; candidate = `prep_default_workers` (16 at 100 MB on taskset
0-31, 32 at 1 GB on taskset 0-63). Load before/after `18.49/18.01`,
`22.79/22.27` (W66 lift phase running).

| scale | stage | base wall / user+sys / maxRSS KiB | cand wall / user+sys / maxRSS KiB | ratio |
|---|---|---:|---:|---:|
| 100 MB | parse | 0.43 / 1.40 / 268,296 | 0.26 / 2.34 / 210,944 | 0.60x |
| 100 MB | id-parse | 0.05 / 0.09 / 38,912 | 0.05 / 0.22 / 38,912 | 1.00x |
| 100 MB | leaf rank | 0.09 / 0.31 / 108,544 | 0.05 / 0.60 / 100,352 | 0.56x |
| 100 MB | vocab | 0.66 / 0.65 / 268,316 | 0.30 / 2.67 / 229,380 | **0.45x** |
| 100 MB | **sum** | **1.23** / 2.45 / — | **0.66** / 5.83 / — | **0.54x** |
| 1 GB | parse | 4.51 / 14.64 / 2,805,760 | 2.06 / 29.70 / 2,703,360 | **0.46x** |
| 1 GB | id-parse | 0.49 / 0.83 / 372,736 | 0.43 / 2.25 / 372,736 | 0.88x |
| 1 GB | leaf rank | 0.90 / 2.98 / 1,116,160 | 0.50 / 6.99 / 1,050,624 | 0.56x |
| 1 GB | vocab | 7.80 / 7.80 / 2,613,268 | 2.64 / 44.96 / 2,535,424 | **0.34x** |
| 1 GB | **sum** | **13.70** / 26.25 / — | **5.63** / 83.90 / — | **0.41x** |

All eight stage SHAs are equal base vs candidate (100 MB parse
`3df1eb19…`, typemeta `883a2394…`, inverse `c39cba9b…`, vocab `4c1799b5…`;
1 GB parse `6d4b3e6e…`, typemeta `5263070b…`, inverse `3fef67bd…`, vocab
`12ed89a2…`). Parse phase ratios at 1 GB: scan `1.39 -> 0.54` (0.39x), root
`0.67 -> 0.63` (0.94x), radix `0.64 -> 0.14` (0.21x), gather `0.61 -> 0.13`
(0.21x), name `0.84 -> 0.24` (0.28x).

### 3.3 Forced bucket writer (6 sources / 1 target = 100 GB shape)

`vocab-buckets` at 1 GB with memory `6.8 GB` (sources=6, targets=1); 100 MB
memory 200 MB (sources=20, targets=1). Candidate workers 32 (1 GB) / 16
(100 MB), groups=6 / 13.

| scale | base wall / user+sys / maxRSS KiB | cand wall / user+sys / maxRSS KiB | ratio | sha |
|---|---:|---:|---:|---|
| 100 MB | 1.00 / 0.99 / 262,156 | 0.76 / 3.27 / 261,820 | 0.76x | `4c1799b5…` both |
| 1 GB | 15.28 / 15.26 / 2,516,780 | 7.43 / 49.48 / 2,502,316 | **0.49x** | `12ed89a2…` both |

`source_pages`/`source_bytes` shift slightly (e.g. 1 GB `243,730 -> 243,735`
pages) because each gather group starts a fresh monotone page cursor and any
occurrence of a type may supply the identical finite word; fragments, spool
bytes and final vocab bytes are exact.

### 3.4 Lift occupancy check (1 GB real columns, exact vs direct inverse)

`pfp_lift` with `lower=columns/parse.u64`, child `level-1/{parse.u64,
typemeta,inverse,census}`, memory 8 GiB, cap `1,528,830,863`, taskset 0-63:

| workers | total s | view | count | route | sort | expand | finish | maxRSS KiB | inverse sha |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 4 | 89.36 | 0.102 | 0.593 | 1.199 | 2.238 | 85.115 | 0.109 | 1,036,288 | `3fef67bd…` |
| 32 | 89.61 | 0.138 | 0.588 | 1.327 | 0.940 | 86.499 | 0.114 | 1,040,732 | `3fef67bd…` |

Both equal the direct `stream_rank` inverse (`3fef67bd…`) and W60's identity
column. Lift is expand-bound at this scale: workers help sort only (0.42x), so
the 100 GB projection leaves expand's 739 s untouched.

## 4. Defensible 100 GB prep projection (no 10 GB/100 GB run)

W57 baseline prep `3,957.72 s` = parse columns 1,108.18 + id/lift/inverse
1,498.54 + vocab 986.23 + post-vocab finalize 364.77.

| component | W57 | basis for projection | projected |
|---|---:|---|---:|
| parse columns | 1,108.2 | phase sum 1,020.35 (scan 139.85, root 60.78, radix 163.92, gather 299.21, name 356.59) x 1 GB measured ratios (scan 0.39, root 0.94, radix 0.21, gather 0.21, name 0.28) -> ~309 s; raw sha, packed rewrite and output hash (~150 s) unchanged (multi-output receipt hash saves ~20 s) | **~450 s** (0.41x) |
| id/lift/inverse | 1,498.5 | lift internal 1,307.4: expand 738.9, route 159.0, count 48.0, finish 29.9, view 7.2 unchanged = 983; sort 324.5 x measured 1 GB 4->32 ratio 0.42 = ~150; id-parse/leaf minor -> internal ~1,130; hashing/receipts rest | **~1,320 s** (0.88x) |
| vocab (bucket writer) | 986.2 | 1 GB 6-source/1-target shape 15.28 -> 7.43 s (0.49x); Phase A metadata/request spool and Phase C target replay stay single-threaded; outer start scan and per-source sort/gather parallel | **~550 s** (0.56x) |
| post-vocab finalize | 364.8 | identity hashing was ~290 GB sequential; now 7 inputs concurrent (largest vocab 118 GB ~95 s) + vocab receipt hash 118 GB (~99 s) + inverse rehash 25.5 GB (~21 s) | **~230 s** (0.63x) |
| **total prep** | **3,957.7** | | **~2,550 s** (range **2,300–2,800 s**, 0.58–0.71x; saving ~1.2–1.7 ks) |

Unchanged floor inside the projection: lift expand ~739 s, lift route+count
~207 s, vocab Phase A/C, raw/output SHA of the raw input and single-output
receipts, and the packed tape rewrite. The 100 MB/1 GB measurements cannot
prove 100 GB scaling; W66's fresh ordinary-default 100 GB gate is the arbiter.

## 5. Tests run (candidate bundle `373bbe7d…`; all rc 0)

```
python3 -B xsa/tests/pfp_parse.py $BIN/pfp_parse $BIN/stream_rank
python3 -B xsa/tests/pfp_lift.py $BIN
python3 -B xsa/tests/pfp_hash_split.py $BIN/pfp_parse
python3 -B xsa/tests/pfp_vocab_buckets.py $BIN/pfp_parse
python3 -B xsa/tests/pfp_rows.py $BIN
python3 -B xsa/tests/pfp_row_funnel.py $BIN
python3 -B xsa/tests/raw_rank_view64_scatter.py
python3 -B xsa/tests/pfp_direct_summary_seam.py $BIN
python3 -B xsa/tests/build_pfp.py xsa/target/release/xsa
python3 -B xsa/tests/build_pfp_resume.py xsa/target/release/xsa
python3 -B xsa/tests/default_fast_stack_guard.py
python3 -B xsa/runtime/rolling/raw_rank_view64_test.py $BIN/pfp_rows
```

`pfp_vocab_buckets.py` now covers `workers=1/4` for both writers plus
out-of-alphabet parse-ID refusals in both writers/worker widths; zero-stride
and fanout refusals remain. `build_pfp.py` covers full product, journal
adoption, `--vocab=buckets`, and corrupt-vocab refusal;
`build_pfp_resume.py` covers inner-lift/leaf resume and changed-input refusal.

## 6. Residual risks / notes

* **Parallel packed-tape rewrite rejected.** A parallel in-place pack of
  `parse.u64` (u64 pending slots -> packed width(k)) is not safe: slot `j`'s
  packed bytes `[j*w,(j+1)*w)` can overlap an earlier slot's eight-byte read
  when `w<8`. It produced a corrupt 100 MB tape in the first candidate build
  and was reverted; the ascending serial loop is retained with a comment.
* **Adaptive prep team cap 32.** Under exact CPU oversubscription (our own
  too-small taskset mask or a busy shared host) OpenMP barrier spin inflated
  CPU 4–10x and once regressed parse wall (`100 MB` full parse 0.369 -> 0.922 s
  under W66 dirty pressure). The 32 cap and explicit `-j` override bound this;
  operators on shared hosts keep `-j` control. Default 1 GB wall still improved
  and clean stage benches improved.
* **Lift expand and vocab single-thread phases remain.** Lift expand ~739 s at
  100 GB, route+count ~207 s, vocab Phase A metadata/request spool and Phase C
  target replay are untouched; the 100 GB projection is dominated by these
  floors and is conservative.
* **Gather accounting changes.** Parallel gather groups reset monotone page
  cursors per chunk/group, so `PFP_VOCAB_GATHER` `pages`/`source_bytes` and
  `PFP_VOCAB_BUCKETS` `source_pages`/`source_bytes` can be slightly larger than
  W57's serial counts (e.g. 1 GB bucket 243,730 -> 243,735 pages). Vocab bytes,
  fragments and SHA are exact.
* **Identity hash parallelism** still reads every byte and produces identical
  digests/JSON; speedup is bounded by the largest single file (vocab) and by
  shared-device I/O. The build's own `inverse` rehash in `emit_ins` was not
  removed (resume-integrity unchanged).
* **No 10 GB/100 GB run.** Projection is directional; W66 (running concurrently
  on the same host) is the full 100 GB exact gate.
