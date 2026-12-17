# Default ordinary `xsa build`: boundary-fragment range-native route

Base: main `15eb645e`.  Worktree only; no push or merge.

## Changed behavior

- The compiled boundary-fragment range-native executor is now the default
  construction route for ordinary `xsa build RAW --docs-map MAP -T SCRATCH -o
  INDEX`.  No environment gate (`XSA_BUILD_RANGE_FRAGMENTS`) is required, and no
  `--pfp` selector is required for the ordinary product build.  `--pfp` remains
  accepted as a compatibility alias for the same route.
- PFP is the default construction route for `xsa build` generally: the ordinary
  raw/product invocation enters `build_pfp` without a route flag.  The legacy
  `build::chain` is reachable only when explicitly selected (`--tape`, `--bin`,
  `--selftest`, or the old `--input PATH --scratch DIR` spelling without `-o`).
  `--agc`, `--dataset` and `--input FILE|DIR -o INDEX` keep entering
  `build_pfp` as before.
- Default geometry is computed from corpus size (no hidden flags):
  `groups = clamp(n / 6_250_000, 1, 64)` (a request; the helper clamps it to the
  Route job count and the coordinator adopts the actual `ranges` count from the
  plan), `lanes = min(groups, 16)`, `workers = -j` (normal default), `grant =
  min(-m or box grant, 1 GiB)`, `target = clamp((n+1)/100, 1 MiB, 10 MiB)`.
  One-range plans are supported (the fragment child runs as a group writer even
  when `from=0,to=n`), so tiny/smoke corpora take the same default route with no
  data-shape change.
- Compatibility boundaries: ordinary `--vocab=buckets`, `--naming=hash-split`
  and `--pfp` work on the default route; any explicit `--shards N` (including
  `1`; `-K`/`--bands`), `--range-summaries`, `--scanners K`, `--consumers C`,
  `--naming=typed`/`--typed-scratch`, explicit `XSA_M20_LOOKUPS`, non-raw
  adapters (`--agc`, `--dataset`, `--input FILE|DIR`), and
  `XSA_BUILD_RANGE_FRAGMENTS=0` select the existing legacy row pipe.  No explicit
  control is silently ignored; `--shard-concurrency`/`--shard-memory` with
  `--shards 1` are refused by name.
- Journal/adoption/refusal/cancellation/sideband guarantees are preserved:
  canonical pins, `text_at_calls=0` in every range context, no
  `rows.*`/`sideband.*`/`*.transport`/`*.runs` files, one Route build, no
  corpus-proportional new RAM.  The outer emit receipt records
  `range_native=fragments;m20_lookups=sideband;unit=range-fragment`; the
  range-fragment journal remains the refusal/adoption contract for the inner
  stages and isolated column-mode gates.  The hidden
  `--range-native-internal ... --range-native-fragments` entry is unchanged and
  remains only for isolated gates/tests (not public help).
- Helper hardening required for one-range/small builds: the single-range writer
  is treated as a group writer when it carries `--carry-out`/`--chi-fragment`,
  `range-fold` accepts one tail, the session ignores `SIGPIPE` so a failed child
  is reported rather than crashing the helper, and the per-range child failure
  path joins its tail pump before rethrowing.  The helper records the actual
  clamped range count in the plan and the journal.

## Compatibility matrix

| invocation/control | route |
|---|---|
| `xsa build RAW --docs-map MAP -T SCRATCH -o INDEX` (no flag/env) | default range-native |
| `xsa build --pfp RAW --docs-map MAP ...` | same default range-native (alias) |
| `--vocab=buckets`, `--naming=hash-split` | front-stage options on default range-native |
| explicit `--shards N` (incl. `1`), `--range-summaries`, `--scanners`, `--consumers` | legacy row/shard pipe |
| `--naming=typed`, `--typed-scratch` | legacy row pipe |
| explicit `XSA_M20_LOOKUPS=...` | legacy row pipe (existing refusals apply) |
| `--agc`, `--dataset`, `--input FILE|DIR` | legacy adapter route, unchanged |
| `XSA_BUILD_RANGE_FRAGMENTS=0` | explicit non-default legacy opt-out |
| `xsa build --tape|--bin|--selftest ...` or `--input ... --scratch` without `-o` | explicit legacy chain |
| `xsa build` with no arguments / malformed options | PFP parser's missing/unknown refusal |
| ambiguous selectors (`--pfp` with `--tape`/`--bin`/`--agc`/`--fasta`/`--fastq`/`--selftest`, `--agc` with `--input`/chain, `--dataset` with `--tape`/`--bin`/`--selftest`, two document sources) | refused by name, unchanged meaning |

## Exact gates

### 100 MB ordinary default (no `--pfp`, no env gate)

Fresh scratch, ordinary defaults (`-j` omitted -> 4 workers):

```
xsa/target/release/xsa build <raw100> --docs-map <map100> \
  -T /tmp/rn-default-100m/scratch -o /tmp/rn-default-100m/index
```

- `rc=0`, silent; `index` = **91,598,584 B**, SHA-256
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  (`100m-default.index.sha256`, `100m-default.time.log`).
- wall **0:29.41** (29.41 s), user 269.83 s, sys 35.22 s, max RSS
  **16,182,052 KiB** (~15.43 GiB); load before 10.95/9.30/8.67 → after
  13.06/9.99/8.92 (`100m-default.uptime.*`).
- 16 ranges (`jobs=137`, `target=1,048,576`), one `RANGE_FRAG_ROUTE_BUILD
  builds=1` (3.998 s, 11.69 CPU-s), 16/16 contexts
  `SIDEBAND_TIME ... text_at_calls=0`; 0 forbidden
  rows/sideband/transport/runs files; journal emit line
  `range_native=fragments;m20_lookups=sideband;unit=range-fragment`
  (`100m-default.scratch-summary.txt`).
- After deleting only the public link, reissue adopts parse/rank/vocab/emit
  (`RESUME_ADOPT stage=emit`, `RESUME_UNIT stage=emit unit=range-fragment`,
  `BUILD_DONE`) and re-links the exact pin (`100m-default.resume.stderr`).
- Byte-identical to the paired legacy opt-out build (`cmp`, same pin).

### 100 MB paired legacy opt-out (`XSA_BUILD_RANGE_FRAGMENTS=0`)

Fresh scratch, same inputs/box/geometry, `XSA_BUILD_RANGE_FRAGMENTS=0`:

- `rc=0`, exact pin `ee8d83b1...`, 91,598,584 B
  (`100m-legacy.index.sha256`).
- wall **1:47.06** (107.06 s), user 234.46 s, sys 9.46 s, max RSS
  **4,693,728 KiB** (~4.48 GiB); load 13.01/12.81/9.25 → 8.76/11.20/9.05.
- Default range-native vs legacy opt-out at 100 MB: **-72.5 % wall**
  (107.06 s → 29.41 s, 3.64×), with fixed per-lane RSS cost higher
  (15.43 GiB vs 4.48 GiB at the default 1 GiB-grant / 16-lane geometry).
  The legacy opt-out was measured on the immediately preceding worktree build
  (identical legacy row code path).

### 1 GB ordinary default (no `--pfp`, no env gate)

Fresh scratch, ordinary defaults (`-j` omitted -> 4 workers), raw
`/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`:

- `rc=0`, silent; `index` = **846,903,896 B**, SHA-256
  `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
  (`1g-default.index.sha256`, `1g-default.time.log`).
- wall **5:55.59** (355.59 s), user 3,758.59 s, sys 139.15 s, max RSS
  **20,624,556 KiB** (~19.67 GiB); load before 8.00/9.09/8.68 → after
  13.22/13.58/10.86 (`1g-default.uptime.*`).
- 64 ranges (`jobs=142`, `target=10,000,006`), one `RANGE_FRAG_ROUTE_BUILD
  builds=1` (55.49 s, 174.24 CPU-s), 64/64 contexts `text_at_calls=0`; 0
  forbidden files; same journal route line
  (`1g-default.scratch-summary.txt`).
- Gain context: the recorded legacy K=1 1 GB baseline in
  `gates/receipts/bands/1g-k1-vs-k2.md` is 501.67 s / 45.4 GB RSS; the ordinary
  default here is 355.59 s (-29.1 % wall) at 19.67 GiB (not a same-host paired
  run).  A fresh legacy K=1 opt-out attempt on this host was stopped after 8
  min (still in the legacy row stage, 46 GB RSS) and is not used as a timing.

## Tests run (all on the worktree release build)

- `python3 xsa/tests/build_pfp.py xsa/target/release/xsa` — PASS (includes
  ordinary no-flag default, `--pfp` compatibility, legacy opt-out, 16-context
  sideband/assembly checks, hashes, resume/refusal, output non-overwrite, shard
  refusal, naming/vocab switches).
- `python3 xsa/tests/build_pfp_resume.py xsa/target/release/xsa` — PASS.
- `python3 xsa/tests/build_pfp_resume.py xsa/target/release/xsa --naming=typed`
  — PASS (typed remains the explicit legacy route).
- `python3 xsa/tests/build_pfp_sideband.py xsa/target/release/xsa` — PASS
  (100 MB exact pin, resume/corruption, direct sideband check).
- `python3 xsa/tests/build_pfp_range_summaries.py xsa/target/release/xsa` —
  PASS (100 MB exact pin, summary/carry refusal, resume; legacy `--shards`
  route).
- `python3 xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16
  --workers 16 --lanes 16 --timeout 300 --resume-timeout 180` — PASS exact pin,
  28 refusal checks, validated adoption.
- `python3 xsa/tests/range_fragment_cancel.py xsa/target/release/xsa --timeout
  120` — PASS (`killed_helper` terminated xsa, no surviving context/writer).
- `python3 xsa/tests/build_pfp_typed.py xsa/target/release/xsa` — PASS.
- `python3 xsa/tests/identity.py xsa/target/release/xsa` — PASS (identity,
  stale source, feature refusals).
- `python3 xsa/tests/dataset_lane.py xsa/target/release/xsa` — PASS.
- `python3 xsa/tests/stream_finish_threshold.py xsa/target/release/xsa` — PASS
  (7-byte one-range default builds).
- `python3 xsa/tests/range_finish.py xsa/target/release/xsa` — PASS (legacy
  scanner route matches the default single-chain container).
- `python3 xsa/tests/finite_route64_multiword.py xsa/target/release/xsa` —
  PASS (legacy `--consumers 1 --shards 1` route).
- `xsa build --help`, `xsa build --pfp --help`, legacy-chain `--input` refusal,
  `--text`/`--fasta` refusals, `--dataset`+`--tape` mutual exclusion, and
  malformed-map default failure (no published index) checked manually.

## Open issues / residual risks

- Fixed per-lane grant memory: default `grant = min(box/-m, 1 GiB)` with
  `lanes = min(groups, 16)` gives ~15 GiB RSS at 100 MB and ~20 GiB at 1 GB.
  Raising grant or lanes is a later bounded-capacity/lane-memory (M4) decision;
  explicit `--tape`/`--bin` or `XSA_BUILD_RANGE_FRAGMENTS=0` remain available
  when a smaller-footprint legacy build is wanted.
- The default target ceiling (10 MiB) keeps a band's descriptor mass below the
  1 GiB-grant slot capacity; 10 GB/100 GB default runs on this exact geometry
  are not part of this receipt and remain the next scale measurement.
- `xsa/tests/run_encoders.py` (`--consumers 1` legacy) times out on this host
  both on this worktree and on the pre-change main binary (legacy row-route
  refinement case); it is not introduced by this change and is left for the
  legacy row workstream.
- Named raw maps (`names.tsv`) work on the default route (m16 appended by the
  outer build, exact vs legacy opt-out, completed-resume exact); the narrow
  inner-journal restart window after an outer m16 append remains a refusal-by-
  name path rather than a silent rebuild, by design.
