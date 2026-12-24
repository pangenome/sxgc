# W131-P1 — bounded parallel S1 tokenization front-end (parallel with live W130 100 GB gate)

- **Lane:** W131-P1. **Base main:** `40860372` (docs: open W131 token-path
  performance plan). Isolated worktree, one writer; **no push/merge**.
  **No actual 100 GB build/container/raw tokenization; the live
  `/mnt/nvme2n1/erikg/xstk2-100gb-gate*` root and PIDs
  `180045/183453/183455` were never touched; no 100 GB Tier-2/G4; no
  G4/Pile/serving/scale claim.** Acceptance is **not** claimed here;
  Emender/operator review required. No cap was relaxed.
- **Code commit:** `2e8a68d0` (`xsa/src/bounded.rs`, `xsa/src/token_build.rs`,
  `xsa/src/token_tokenizer.rs`); binary sha256
  `4e4e5c9800868db3de15ea7628283a6ffcf172d3d239fcc9bb5991b46d5c2724`.
- **Receipt:** this directory (`README.md`, `identity.json`, `checks.json`,
  `metrics.json`, `caps_and_failclosed.json`, `design_confirmation.json`,
  `guard_report_raw.json`, `guard_effective.json`, `no_mutation.json`,
  `no_100gb_output.json`, `baseline/`, `logs/`, `subgates/a3/`,
  `regression/a10_build/`, `MANIFEST.sha256`).
- **Gates reused unchanged:** `gates/token_space_xstk2_w104.py` (A3 exact
  gate), `gates/w119_build_run.py` (A10 monitored build runner),
  `gates/path_unification_guard.py` (guard/confirmation validator). No gate
  or doc edit; `docs/one-day-roadmap.md` untouched.

## 1. Diagnosis: why S1 was ~1 core / ~2.8 MB/s

Measured with temporary `#[cfg(test)]` probes (removed before commit; numbers
in `baseline/diag_breakdown.json`) on the accepted 100 MB token corpus
(16,556 docs, 99,983,948 content bytes, 24,253,686 tokens) and the bound
`tokenizers` 0.22.2 tokenizer, host loadavg 139–156:

| Single-core S1 component | s (100 MB) | MB/s | share |
|---|---:|---:|---:|
| `Tokenizer::encode` total | 43.22 | 2.31 | 100% |
| — Split onig regex pretokenize | 23.00 | 4.35 | 53% |
| — BPE merges (model) | ~11.34 | 7.50 | 26% |
| — Encoding build (per-token `String` clones/offsets) | ~8.88 | — | 21% |
| Byte-tiling proof (`token_bytes` vs doc bytes) | 0.28 | 361 | <1% |
| 17-bit stream hash / packed tape / docs spool / pread | 0.34 | — | <1% |

So S1 is **tokenizer-bound on one core inside the pinned crate encode path**
(53% regex pretokenization, 26% BPE merges, 21% Encoding construction); I/O,
hashing, packing and the byte-tiling proof are negligible. The crate
implementation is pinned by the tokenizer identity
(`implementation_sha256`), so the front-end is parallelised across documents
using the same pinned crate path.

Parallel probes on a 1,500-doc subset showed the suspected ceiling was only
the **one-document tail**: the subset contains the single 3,537,850 B document
(4.03 s alone, 0.88 MB/s), so wall time at 8–16 lanes was capped by that one
document (encode 1.96 → 5.21 MB/s at 16 lanes). With largest-document-first
dispatch inside a bounded lookahead window the tail disappears (measured A10
run below: 16 lanes × 2.2 MB/s ≈ 35 MB/s). Per-thread tokenizer clones and a
shared tokenizer scale identically; glibc arena contention is real but not the
limiter (`MALLOC_ARENA_MAX=1` collapses scaling, default arenas do not).

Measured memory constants (`baseline/diag_breakdown.json`):
per-lane tokenizer clone +13.0 MiB RSS (declared 32 MiB); peak tokenize
transient 47.3 B per document byte on the largest 100 MB document (declared
64 B/byte).

## 2. Implemented change (product, single path)

- **`xsa/src/token_tokenizer.rs`** — `BuiltinTokenizer::lane()` returns a
  `BuiltinTokenizerLane` owning a clone of the pinned crate `Tokenizer` (fresh,
  bounded per-lane BPE cache) over the shared immutable identity/byte tables;
  `tokenize_bytes` and the lane share one `tokenize_bytes_with` code path (no
  second tokenizer surface). `Packed17BitHasher` stages emitted bytes in a
  fixed 64-byte block before one SHA-256 update (byte sequence/digest
  identical; unit-tested against a bytewise reference).
- **`xsa/src/bounded.rs`** — `plan_s1_parallel(max_doc_bytes, total_bytes,
  requested_lanes)` charges the front-end **before allocation**:
  - `fixed(lanes) = lanes*32 MiB + 2*window_bytes + 128*window_docs`;
    `window_bytes = min(max(4*max_doc_bytes*lanes, 32 MiB), total_bytes)`;
    `window_docs = min(1_048_576, max(4*lanes, window_bytes/4096))`;
    feasible iff `fixed + 64*max_doc_bytes <= S1_RSS_CREDIT` (16 GiB);
    lanes are reduced (never the credit) until feasible; refuse by name
    (`TOKEN_INDEX_RSS_CREDIT_REFUSED`) when one lane is infeasible;
  - `in_flight_doc_budget_bytes = (S1_RSS_CREDIT - fixed) / 64` bounds
    simultaneous tokenizing document bytes; `window_id_credit_bytes` bounds
    out-of-order buffered token IDs (enforced live, fail-closed).
  - `PackedTapeWriter::push_all` bulk-appends symbols (byte-identical file;
    unit-tested) so the serial ordered emitter is not the new bottleneck.
- **`xsa/src/token_build.rs`** — the sidecar-free direct S1 loop now calls one
  bounded front-end (`tokenize_documents_ordered` via
  `tokenize_direct_parallel`): `plan.lanes` worker threads each own a tokenizer
  lane and one reused document buffer; the calling thread admits documents into
  the bounded lookahead window, dispatches the **largest in-window document
  that fits the remaining in-flight byte budget**, buffers completed IDs by
  ordinal, and calls the same `ProductTapeSink::push_doc` **strictly in
  ascending document ordinal order**, so the 3 B packed `S` tape, docs spool,
  reverse `Q.ids`, `token_id_stream_sha256`, `token_counts_sha256` and
  `sequence_sha256` are exact. The first failing document by ordinal is the
  deterministic refusal (`anyhow::Error` preserved); lane-setup and emit
  failures cancel all lanes fail-closed. `TOKEN_BUILD_S1_LANES` /
  `TOKEN_BUILD_S1_STATS` stderr lines record the charged plan and observed
  bounds. Lanes come only from the existing `-j`; **no env gate, no hidden
  flag, no fallback, no second surface** (`lanes = 1` is the same function).

A10 charged plan (logged): `lanes=16 max_doc_bytes=8394481
window_bytes=537246784 window_docs=131163 in_flight_doc_budget_bytes=242995560
window_id_credit_bytes=1074493568 declared_credit_bytes=2165400128` ≤
`S1_RSS_CREDIT=17179869184` (13% of credit).
A10 observed: `max_window_bytes=537246784 max_window_docs=89984
max_buffered_docs=89470 max_buffered_bytes=539703588
max_in_flight_doc_bytes=24868099`.

## 3. Benchmarks (bounded; shared-host loadavg recorded)

S1 tokenize throughput over docs-map content bytes (`metrics.json`):

| Corpus | S1 before | S1 after | speedup |
|---|---:|---:|---:|
| A3 (3,954,243 B, `-j 8`) | 1263.53 ms (3.13 MB/s) | **232.63 ms (17.0 MB/s)** | 5.4× |
| 100 MB token (99,983,948 B, `-j 16`) | 46322.02 ms (2.16 MB/s) | **3531.98 ms (28.3 MB/s)** | 13.1× |
| A10 10 GB (9,998,393,416 B, `-j 16`) | 3,575,503 ms (2.80 MB/s, W126) | **283,936 ms (35.2 MB/s)** | 12.6× |

End-to-end walls / resources:

| Run | wall before | wall after | RSS peak after | scratch peak | loadavg |
|---|---:|---:|---:|---:|---|
| A3 build | 4.626 s | **1.701 s** | 281 MB | n/a | 116.7→133.3 |
| 100 MB token build | 80.052 s | **27.953 s** | 2.33 GB (before 0.64 GB) | n/a | 115.6→133.3 |
| A10 10 GB single build | 6382.369 s (W126) | **3212.43 s** | 18.9 GiB tree (W126 17.8 GiB) | **28.31 GB** (≤32 GB cap) | 124.6→137.5 |

A10 10 GB single build (`regression/a10_build/build_record.json`, run via
`gates/w119_build_run.py`, `-j 16`, no flags/env): rc 0, `caps_ok`, no cap
breach; out **6,230,545,696 B** (`148c322b…`); **logical digest
`9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f` ==
W122/W124/W126 pin**; stage timings tokenize 283,935.77 ms, S3/S4
`expansion_total` 2,804,312.71 ms (`expansion_ms` 1,169,790.19 ms), pack
15,610.51 ms, open validation 37,452.95 ms; tree RSS peak 19,816,824 KB;
true scratch peak 28,307,848,586 B (identical union to W126, ≤ 32 GB A10 cap).

## 4. Exactness / gates / tests (all exact)

| Check | Result |
|---|---|
| A3 gate `gates/token_space_xstk2_w104.py` (`subgates/a3/`, wall 42.37 s) | PASS: `logical_index_sha256` `69fb6de6…` == pin across k0/k262144/k4096; logical members == independent oracle writer; independent full-order oracle all N=835,804; deterministic rebuild byte-identical; frozen Tier-2 38/38; direct-scan oracle all 4 ops + query occurrence multiset; direct-vs-Tier-1 span equality; 35/35 refusals; no mutation |
| A10 10 GB single build | logical `9b8e8748…` == pin; out bytes 6,230,545,696; caps_ok; streaming open validation on the published container |
| 100 MB token direct probe | logical `39bf09c4…` == W104/W119/W124/W126 pin; out 62,395,272 B |
| 100 MB byte SXI2 pin | `ee8d83b1…`, 91,598,584 B exact |
| 1 GB byte SXI2 pin | `5aa10bac…`, 846,903,896 B exact |
| Guard (`guard_effective.json`) | raw by_class `{i126, ii146, iii370, unregistered0}` identical to W120–W126; 370/370 class-iii are exact W101 baseline matches (4 are pre-existing W78B test-fixture env toggles in `token_tokenizer.rs`); unmatched 0; new token/XSTK2 module class-iii 0; effective forbidden 0 under the existing narrow W104 exception; no new waiver/env gate |
| Design confirmation | `TOKEN_SPACE_INDEX_CONFIRMATION_VALID` (`--profile token-index`), guard self-test PASS |
| Cargo release tests (`logs/cargo_test_release.log`) | **173 passed / 5 failed = exact same 5 pre-existing baseline failures / 2 ignored / 0 new**; 10 new tests pass (ordered/bounded front-end, earliest-ordinal error, emit-failure stop, lane-setup failure, window token-ID credit refusal, parallel-vs-sequential digest equality with the bound tokenizer, tokenizer lane equality, 17-bit hasher block staging, S1 credit plan, `push_all` byte identity) |

## 5. Costs, limits, explicit non-claims

- S1 is no longer the bottleneck at A10 (283.9 s of 3212.4 s wall = 8.8%;
  S3/S4 `expansion_total` is now 87%). Projected 100 GB tokenization at 16
  lanes ≈ 2,840 s (~47 min) versus ~10 h single-core (projection only, not
  executed).
- RSS rises with lanes: A10 tree RSS peak 18.9 GiB vs W126 17.8 GiB (+~1.1 GiB:
  16 lane tokenizer clones ~0.2 GiB + bounded window result buffer up to
  539.7 MB + lane transients). All within the 16 GiB S1 credit (13% charged)
  and the 256 GiB tree RSS cap. Scratch is unchanged (S1 parallelism adds no
  scratch extents).
- The 100 GB docs-map largest document is 47,678,952 B (W127/W129 preflight);
  the charged plan keeps 16 lanes there (`in_flight_doc_budget_bytes ≈ 163 MB`
  ≥ 47.7 MB, window work ≈ 83 s ≥ 54 s max-doc time) — a **charged design
  projection, not executed**. A document past the declared S1 document bound
  (≥ ~260 MB at 1 lane) refuses by name; a mid-size document reduces lanes
  rather than the credit (unit-tested).
- **Not rerun in this lane (one-A10-run bound):** the A10 86-probe query
  battery and the A10 global-order/sequence verifier. Query/verifier code is
  untouched; the A3 gate verified all four query ops, schema/accounting, spans,
  range invariance and refusals with this binary; the A10 container passed
  streaming open validation during the build.
- Shared-host loadavg was 82–174 during all runs (other tenants + live W130
  gate ~6 cores); wall/throughput numbers are load-confounded. 100 GB remains
  unauthorized; the W130 gate status was not evaluated here.

## 6. Reproduce

```sh
cargo build --release --locked --offline --manifest-path xsa/Cargo.toml
# A3 exact gate
python3 gates/token_space_xstk2_w104.py xsa/target/release/xsa \
  --work-dir /mnt/nvme2n1/erikg/w131-p1-a3gate/work --out-dir <receipt>/subgates/a3
# 100 MB token probe
xsa/target/release/xsa token-build --input-mode builtin-tokenizer \
  --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json \
  --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json \
  --corpus /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw \
  --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map \
  -o /mnt/nvme2n1/erikg/w131-p1-100m/t.xstk2 -T /mnt/nvme2n1/erikg/w131-p1-100m/scratch \
  -j 16 --exec-range-ranks 0
# A10 single monitored build
python3 gates/w119_build_run.py --xsa xsa/target/release/xsa \
  --out /mnt/nvme2n1/erikg/w131-p1-a10/out/a10.xstk2 --scratch /mnt/nvme2n1/erikg/w131-p1-a10/scratch \
  --logs-dir /mnt/nvme2n1/erikg/w131-p1-a10/logs --record-json /mnt/nvme2n1/erikg/w131-p1-a10/build_record.json \
  --tag a10_build -- --input-mode builtin-tokenizer \
  --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json \
  --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json \
  --corpus /mnt/nvme2n1/erikg/pf-10gb.txt --docs-map /mnt/nvme2n1/erikg/emend/real/qa/pilemap10 \
  -o /mnt/nvme2n1/erikg/w131-p1-a10/out/a10.xstk2 -T /mnt/nvme2n1/erikg/w131-p1-a10/scratch \
  -j 16 --exec-range-ranks 0
```

**Explicit non-authorization:** no 100 GB build/container/raw tokenization; no
100 GB Tier-2/G4; no G4/Pile/serving/scale claim; separate operator go-ahead
required.
