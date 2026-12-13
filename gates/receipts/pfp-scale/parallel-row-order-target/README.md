# Direct order task queue: final validation (L=64), L=16 confirmation

## Verdict

The recovered WIP in `xsa/runtime/rolling/finite_emit64.hpp` (direct order
OpenMP task queue, dynamically claimed exact-tie batches, parallel per-job
tile planning) is **exact** at every gate run here, and it improves the
standalone 1 GB direct L=64 row-stage wall time on this shared host:

* exact: focused `pfp_rows` / `pfp_row_funnel` tests, canonical 100 MB
  sideband and range-summary products, and the 129-file 1 GB L=64
  rows/sidebands/manifest digest;
* L=64 wall `100.36 s -> 89.79 s`, occupancy `0.6490 -> 0.7610`;
* **the L=64 one-day gate is NOT passed**: occupancy is `0.7610 < 0.8`.
  The one permitted L=16 confirmation measured `0.8615`, but that is a
  different lane geometry and still a loaded-host measurement; it is not the
  L=64 gate and is not a product-level or quiet-window one-day claim.

No further optimization was attempted. No full 1 GB `xsa build` product was
rerun, no fuzz campaign was run, no old-direct control arm was needed, and
nothing was pushed or merged to `main`.

## Provenance and build

* Base: `45ba6579a49fd7641682532072730a1f60c9e04e`.
* Worktree fast-forwarded to `2985941da2e827a634428755f5bdf42abafd2176`;
  its tree is `20e4edd141f34a05057f94e0e4668baad668bad8`, and the only file
  differing from base is `xsa/runtime/rolling/finite_emit64.hpp`.
* Clean offline build from this source:
  `BUILD_JOBS=4 cargo build --release --locked --offline --manifest-path xsa/Cargo.toml`.
  There was no pre-existing `xsa/target` in this worktree. This rebuilt `xsa`
  and the embedded bundle, including `pfp_rows`, `pfp_parse`, `stream_rank`,
  `pfp_lift` and `xsa_finish`, from the recovered header.
  `/tmp/tools-new` and its stale `pfp_rows` symlink were **not** used.
* Bundle: `xsa/target/release/build/xsa-2dfcfb6cbbc0de33/out/stages-hyme9zso/bundle`.
  Hashes are in `logs/tool-sha256.log`:

```
58127f6a488200d468c26290ab8f3560f510da1c76b1e4cf978c7e77195902f3  pfp_rows
f81b58a4ce63286d15d715aea71f1790b8ad7d961e7e138dd42ef23eac7cebfa  pfp_parse
b4a263debff04b2fc52d1948940a846ef74025c0b413f8fa63a3d1e446b2cb5c  stream_rank
a1897b87f20d87097d94daeb1a040fa55de8fa9cf97a286710ff7786e0258b8e  xsa_finish
c21f33e13ec10b3f4442ea6c4d07cf8b9ba72cfbce74993ce8a57b03597f9dd5  xsa
```

`identity.json` records `source_sha256=f7b0fcf7…` and bundle
`c05a6342…`. Its `git.dirty=true` reflects only these receipt artifacts;
the source digest covers `xsa/{runtime,vendor,src}`, `build.rs`, and
`build_tools.py`.

## Exactness evidence

Focused fixture tests, all against the freshly built bundle:

| test | result | log |
|---|---|---|
| `xsa/tests/pfp_rows.py` | PASS | `logs/pfp_rows.log` |
| `xsa/tests/pfp_row_funnel.py` | PASS: transport + direct rows/manifest, sidebands, direct range-summary Wires, fail-closed modes, replay | `logs/pfp_row_funnel.log` |

Canonical 100 MB suite (`real-v10-map100-S4bZm0/inputs`, 100,000,503-byte
raw), all with `XSA_PFP_ROW_FUNNEL=direct` and the freshly built embedded
`xsa` bundle:

| gate | result | log |
|---|---|---|
| `build_pfp_sideband.py` | PASS, SHA `ee8d83b1…`, 91,598,584 bytes | `logs/build_pfp_sideband-direct.log` |
| `build_pfp_sideband.py --range-summaries` | PASS, same canonical SHA/size | `logs/build_pfp_sideband-direct-rs.log` |
| `build_pfp_range_summaries.py` | PASS, same canonical SHA/size, summary-only carries and resume refusal/adoption | `logs/build_pfp_range_summaries-direct.log` |

No test failed.

### 1 GB standalone L=64 arm

Exactly one recovered-WIP direct L=64 arm was run, using the canonical 1 GB
raw and the retained columns from prior receipts:

```
raw  /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw
cols /tmp/newdirect-1g/cols (parse.u64 phrases.ref inverse vocab histogram)
pfp_rows RAW COLS 64 4294967296 4294967296 --band-sinks 64 ...
XSA_PFP_ROW_FUNNEL=direct XSA_PFP_KEEP_COLUMNS=1
```

Verified geometry in `perf/final-l64/stderr`:

```
PFP_ROW_ARENA base=40670480 slots=88559113 arena=4294967264 grant=4294967296
```

The output was 129 files (`rows.*`, `sideband.*`, `bands.json`). The
digest over sorted filename, NUL, bytes, NUL is exactly the retained
same-geometry baseline:

```
87472b028fdfb5aa395f46b1281e8708c078e441727c0c7e9c541fb806e22c31
```

`metrics.json`, `stderr` and `stdout` are retained; the 12 GB output and
hard-linked input columns were removed after independent digest
verification.

### One L=16 confirmation

Because L=64 occupancy was `>=0.75` and exact, one L=16 arm was run at the
same 4 GiB grant (`perf/final-l16`). As in prior L=16 direct arms, the
lane-dependent base gives `slots=89,157,182` rather than the L=64 slot
count, so its per-shard digest `b86f9d0e…` is not compared across lane
geometries.

Its logical output is nevertheless exact against the L=64 output:

* concatenated shard row streams match:
  `bd2205b38b0149a4d882befe53c390e79c2a361c52562c52072661b2d06ae902`
  (12,000,007,992 bytes);
* sideband payloads with the 32-byte per-shard headers stripped match:
  `8db08c3204c4d5e5994816a8f68fce655a39fc1f077f115ab76d9a059696bf0e`
  (446,120,370 bytes).

See `logs/cross-l-concat-sha256.log` and
`logs/cross-l-sideband-payload-sha256.log`.

## Performance (shared host, not a quiet headline)

Host load was recorded around each arm (`/proc/loadavg`; 256 logical CPUs).
Other tenants were active. In particular L=64 started at
`9.30 11.49 10.02` and ended at `50.71 24.45 14.73`; L=16 started at
`7.47 14.56 12.88` and ended at `20.18 17.08 14.19`.

### L=64

| metric | retained baseline | recovered WIP |
|---|---:|---:|
| wall s | 100.36 | **89.79** |
| user + sys CPU s | 4,168.60 | 4,373.31 |
| avg cores | 41.54 | 48.71 |
| occupancy = CPU/(wall*64) | 0.6490 | **0.7610** |
| max RSS KiB | 5,339,004 | 5,380,776 |
| voluntary / involuntary ctx | 406,493 / 7,132 | 1,851,112 / 7,320 |
| `/proc/self/io` write_bytes | 13,917,200,384 | 13,731,471,360 |
| 129-file digest | `87472b02…` | `87472b02…` |

Phase split from `PFP_ROW_TIME` (wall s / CPU s):

| phase | baseline | recovered WIP |
|---|---|---|
| route | 31.1535 / 1,437.72 | 31.5234 / 1,443.64 |
| order | 24.6851 / 957.03 | 20.5842 / 1,050.94 |
| expand/pipe | 37.4462 / 1,719.89 | 30.4991 / 1,816.63 |

The WIP removes the serial tile-planning tail from `expand_pipe_s`:
`PFP_DIRECT_WAVE` bodies sum to 30.4085 s over 19 waves, leaving only
0.0906 s of `expand_pipe_s` outside the fused bodies (the prior receipt
had about 10.3 s). Summed lane-mean wave components are prep 12.0383 s,
row 16.3671 s, publish 0.0136 s, idle 0.8964 s. `order_s` falls by about
4.1 s while order CPU rises; exact-tie work is now claimed dynamically and
is no longer comparable through the old per-job `sort_cpu_s` diagnostic.

### L=16 confirmation

| metric | value |
|---|---:|
| wall s | 214.17 |
| CPU s | 2,951.98 |
| avg cores | 13.78 |
| occupancy = CPU/(wall*16) | **0.8615** |
| max RSS KiB | 5,191,784 |
| voluntary / involuntary ctx | 735,904 / 5,441 |
| `/proc/self/io` write_bytes | 13,578,166,272 |
| 33-file per-shard digest | `b86f9d0e…` (not cross-geometry comparable) |

L=16 phase split: route 42.3433 s / 482.54 CPU s, order 61.6937 s /
809.94 CPU s, expand/pipe 100.8699 s / 1,623.56 CPU s; fused wave bodies
sum to 100.7831 s, leaving 0.0868 s outside.

## Limits / notes

* The one-day gate is explicitly **not passed at L=64**: `0.7610 < 0.8`.
  The `0.8615` L=16 confirmation must not be substituted for it.
* Wall improved while total CPU increased about 4.9% and voluntary context
  switches rose sharply; the timing is from a loaded shared host.
* The L=64 wrapper initially had a trailing-brace typo in its final
  `exit` after `pfp_rows` had exited 0 and all metrics/digests had been
  written. `run_arm.sh` is fixed in this receipt and was used unchanged
  for L=16; the L=64 arm was not rerun.
* These results validate the standalone row stage only. They do not claim
  a full 1 GB product timing, a one-day certification, or a fresh
  prepass-elimination mechanism.

## Links

* Prior same-geometry baseline and fused wave pipeline:
  [`../parallel-row-wave-pipeline/README.md`](../parallel-row-wave-pipeline/README.md)
  (`perf/final-l64/metrics.json`).
* Prior direct row admission and exactness history:
  [`../parallel-row-admission/README.md`](../parallel-row-admission/README.md).
* Machine-readable arm results: `perf/final-l64/metrics.json`,
  `perf/final-l16/metrics.json`; raw stderr is beside each.
