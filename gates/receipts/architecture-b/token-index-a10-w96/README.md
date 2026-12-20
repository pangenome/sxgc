# W96 — A10 (10 GB) mode-(b) xsa token-space index gate (BLOCKED: per-shard peak RSS envelope)

- **Lane:** W96 — A10 mode-(b) `xsa token-build --input-mode tier1-sidecar`
  gate, based on main `bcc0fd7eb902e89cb98716cbd540dfd81fb77be8`
  (`docs: dispatch W96 A10 token gate and W97 100GB readiness`).
- **Worktree:** isolated single-writer worktree; no push/merge; no production
  source edits; no Emender/Tier-1/Tier-2/container mutation.
- **Status:** **BLOCKED — envelope failure.** The mode-(b) A10 build exceeded
  the per-shard peak RSS envelope (`<=32 GiB`) during shard 0 and was stopped
  by the gate monitor. No XSTK1 output was published, so the A10 parity /
  query / refusal gate could **not** run. No silent amendment was applied.
- **Named gate stop condition:**
  `W96_ENVELOPE_PEAK_RSS_PER_SHARD_EXCEEDED`.
- **Scope / steering note:** per operator steering received during the run,
  the product token index is an infinigram-style full token-order suffix/FM
  index with tokenization as front-end only (no PFP-on-tokens, no Tier-1
  sidecar dependency). W96 mode-(b) is retained only as an independent
  validation/oracle baseline; the sidecar is **not** presented as a product
  dependency. Direct sidecar-free mode-(a) A10/100 GB is deferred to
  W98/W99. No A10/100 GB/serving/scale claim is made beyond this gate.

## Fresh build identity

- `cargo build --release --locked` (cwd `xsa/`): rc 0, wall 296.965 s,
  log `logs/build_fresh_xsa.log`.
- Release binary: `xsa/target/release/xsa`, 83,457,048 B,
  SHA-256 `9dbda012d2d4b782ff67d5c57d001cfa22edee677a201294a7b5d71e37ea70a5`.
- `--version`:
  `xsa version=0.1.0 git=bcc0fd7eb902e89cb98716cbd540dfd81fb77be8 source_sha256=45a688eaaada023d2a8e8a4ef1ee14c2a1e6363dba29f2942b0ef49f40b5fa68 bundle=3292dd815f9ff955cb6e4ff10aaed64e3f7abeda64bdf602a1d2d959b4087b64 ...`
- `xsa token-build --help` present (same single binary surface).
- `python3 xsa/tests/default_fast_stack_guard.py`:
  `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 ...`
  (`logs/baseline_identity.log`).

## Bound A10 Tier-1 assets (read-only verification, all PASS)

Accepted A10 Tier-1 manifest `15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534`
(declared and recomputed `files` canonical checksum
`dd350f939bce736d7591d226b99daf45b04227deec8690c76b37e8fdf955d4ab`).
Every bound path exists, size matches, and SHA-256 matches the manifest
(`logs/a10_bound_assets_verification.json`):

| Asset | Bytes | SHA-256 |
|---|---:|---|
| raw corpus (`/mnt/nvme2n1/erikg/pf-10gb.txt`) | 10,000,000,000 | `178f411b196e6741c473b4bbf442086bc64e8c4ae102359fc3c0e3f17a12085d` |
| container (`c10g-k6.sxi2`, SXI2 v10, n=10,000,000,001, flags=825) | 7,780,454,408 | `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7` |
| m15 embedded member (offset 7,776,849,968, codec 15, count 1,606,585) | 3,604,040 | `4d65d3588c5da35190fd89839171b39a24d935bce4f801ada94ff0bd8388b6d7` (crc32 `3635021927` actual==declared) |
| `map/seps.bin` (XSEP) | 6,627,212 | `c3401ef96a89c134e53acc723bdd91aaac20c8b5394670592e2566ebbf8e2e58` |
| `map/meta.bin` (XPM1) | 54,624,880 | `ce640f17d91226c8df3638a5771bd0a6234f8f5397ec1bf768e03b5835a252ed` |
| source map manifest | 20,722 | `e60129889d22c7c677547fa8a11be4c5c3e29ce13153eaeb71ecba08b39ebfa7` |
| boundary bits | 1,250,000,000 | `44a5266a0999cf890cf5ad5d26c452d1d0aacf74036091e02930b6f6c0d498ed` |
| content_sha256 | 51,410,720 | `179ec0e1425d741383394b019626675c69c2be31cdfe6ddb8aa0cab677ac7ab0` |
| documents | 51,410,720 | `5329494db949dd9ce20d6b539c078bcad15529aa00e3c193b0ae76535806a250` |
| token_counts | 6,426,340 | `5c8c4f4bdeca008d8d971cd42b8a52e1dd9d0e8659216a5d9031ad775a90d9b1` |
| token_id_stream (17-bit, 2,454,373,233 tokens) | 5,215,543,121 | `81c17b4a8c1496aec14594abc952ba60babe85ec8a5e322837f4852b3d0b9ffb` |
| tokenizer (`tokenizer.json`, vocab 100,278) | 7,137,558 | `18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300` |

Frozen A10 Tier-2 oracle manifest remains read-only at hash
`1da7abfcc10f21796b3598dd651bc32b58745523147b6c89990bbcf6ff05dac7`;
canonical vectors, query eval report, A10 oracle JSONL, depth sample and A3
framing probe hashes were also re-read and are recorded in `identity.json`.
No Tier-1/Tier-2/container file was written, rebuilt, resharded or mutated.

## Mode-(b) build command and envelope result

Command (fresh scratch/output on `/mnt/nvme1n1`; free space observed 5.0 TB
available before build, 5.394 TB available after gate):

```
xsa/target/release/xsa token-build --input-mode tier1-sidecar \
  --tokenizer-sidecar /mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a10/manifest.json \
  -o /mnt/nvme1n1/erikg/xsa-w96-out/a10_mode_b.xstk \
  -T /mnt/nvme1n1/erikg/xsa-w96-scratch -j 32
```

`TOKEN_BUILD_OPEN`: policy `xpm1_pile_seps_meta_v1`, Tier-1 manifest
`15cf7a5c…`, tokenizer `18e309ad…`, docs 1,606,585, tokens 2,454,373,233,
tier1_open_ms 19,613.3.

`TOKEN_BUILD_PLAN`: 3 document-disjoint shards, n_symbols_total 2,455,979,821,
`plan_sha256=491cc6453a6b14f4f560d407a0419273ed48a2d1c1a3a4357b5c2073bb3773ba`:
- shard 0: docs 0..708,630 (708,630 docs), tokens 1,072,953,149, **n_symbols 1,073,661,780**, virtual_base 0
- shard 1: docs 708,630..1,410,672 (702,042 docs), tokens 1,072,967,682, n_symbols 1,073,669,725, virtual_base 1,073,661,780
- shard 2: docs 1,410,672..1,606,585 (195,913 docs), tokens 308,452,402, n_symbols 308,648,316, virtual_base 2,147,331,505

**Envelope measurement (0.2 s `/proc/<pid>/status` / `smaps_rollup` monitor,
`logs/samples.jsonl`, `logs/build_monitor_summary.json`):**

| Metric | Limit | Observed | Result |
|---|---:|---:|---|
| Core XSTK1 storage | <= 8 GB | not produced | not reached |
| Build wall | <= 14,400 s | 169.104 s before stop (shard 0 incomplete) | not completed |
| Peak RSS per shard | <= 32 GiB = 33,554,432 kB | **33,665,260 kB** (VmRSS==VmHWM) = 32.1057 GiB | **FAIL (+110,828 kB = 108.23 MiB = 0.330%)** |
| Peak PSS at stop sample | — | 33,691,159 kB = 32.1304 GiB | recorded |

- RSS trajectory: first >=20 GiB at t=40.5 s; plateau ~32.87 GiB from
  t=138.5 s; peak 33,665,260 kB at t=166.697 s while still inside shard 0
  (no `TOKEN_BUILD_SHARD` line emitted).
- The monitor sent SIGTERM on the first 0.2 s sample above 32 GiB; the process
  exited rc -15 at wall 169.104 s. No `.partial` or final XSTK1 was written;
  scratch contained only `journal.jsonl` (211 B); output directory is empty.
- No silent amendment was applied. The 8 GB storage and 4 h wall limits were
  never reached (no output/wall completion); the 32 GiB per-shard peak RSS
  limit was exceeded. An explicit operator-approved envelope amendment or a
  bounded memory reduction (requiring a production change outside this gate)
  would be needed before re-running.

## Not run because of the stop condition

- **Parity gate: NOT RUN.** No XSTK1 index exists. Planned 42 oracle patterns
  + 40 depth-sample entries (union 81), 14 canonical A10 vectors, shallow-wide
  probe `[0]`, SEP probe `[5403]`, cross-document boundary probe
  `[8339,4696,3136,5403,10714,10517,74723,53408]`, schema/accounting checks,
  JSONL batch determinism, and query startup/latency/fanout/RSS/cost were not
  executed. No parity claim is made.
- **Query/refusal gate: NOT RUN** (0 refusals executed; planned list in
  `parity.json` / `refusals.json`).
- Mode-(a) A10 and 100 GB were not run (out of scope; mode-(a) sidecar-free
  path deferred to W98/W99).

## Verified unaffected / no mutation

- **22-path accepted-path snapshot pre/post:** `checked_paths=22`,
  `changed_paths=[]`, `passed=true` (`logs/no_mutation_22path.json`; paths
  include both Tier-1 manifests, both Tier-2 manifests and shard files,
  canonical vectors, query eval report, A10 oracle JSONL, tokenizer, framing
  and depth probes). Accepted receipt files in `gates/receipts/architecture-b/`
  were not modified.
- **Byte SXI2 unchanged:** `git diff bcc0fd7e -- xsa/src/{sxi2,sxi,qlite,build,build_pfp,docstarts}.rs`
  empty; `python3 xsa/tests/build_pfp.py <xsa>` PASS; `xsa/tests/token_view.py`
  PASS; `xsa/tests/tier1_sidecar.py` PASS (`logs/test_*.log`).
- **Token A3 tests PASS:** `python3 xsa/tests/token_index.py <xsa>` PASS
  (`token-index tests PASS`), `cargo test --release --locked token_` 27 passed
  / 0 failed, `cargo test --release --locked tier1::` 7 passed / 0 failed.
- **Production edits:** none (`production_edits=[]`). Only this new receipt
  directory was added.

## Evidence index (SHA-256)

| Artifact | SHA-256 |
|---|---|
| `identity.json` | `d21bc420221811ff36931f610f692ccd76729146d0295ee23bc92a943f0f2b25` |
| `metrics.json` | `2fee759dd7e857f15d5337ef15379fdc97a2f9cdfb54d1175f758a30185e94c0` |
| `parity.json` | `bf0d89108a75c1cd54514fdd15b1c52e88cc20ddd9a0229a71a2918e248123fc` |
| `refusals.json` | `2e753eb429e7ecc4362d080e81a3f8e7dc5af3ebb00c1be66da228f7ce25d99d` |
| `gate_summary.json` | `5535938de6b513b3fd702a1aca4211331ed4c01c2b325b0763ddd4cc30193b74` |
| `logs/a10_bound_assets_verification.json` | `e8dd95325ea5e738d1f7b33955243faeaded4129db54609c96074e4267402dcc` |
| `logs/build_stderr.log` | `699b75f35060db79779e7eeaeada0ca769d676f885cbdd4a98b1a3a6878889c2` |
| `logs/build_monitor_summary.json` | `0f215b0fd91589953bef6f26a9c6b07f587ee609c69fbe0434d912d2de63019c` |
| `logs/samples.jsonl` | `2b0c397bf1113a29e144e1fa17476556ef20dff9e68aedfe58d2f71b83608a15` |
| `logs/baseline_identity.log` | `5b7c9201f79eb0ad4045f3c5bd3915298b5121be08d8c92d49c8d63e7ca9c42a` |
| `logs/no_mutation_22path.json` | `04547c9448312b27a473d540772d51f9e5f89e16d2d7d186cb43a80921a4b928` |
| `logs/build_fresh_xsa.log` | `651849b3371f366adacfbc505d06f2d79c378304fe58d1f45f48786e8ec165de` |

Other logs: `build_stdout.log` (empty; killed before stdout), raw build
stderr/stdout and monitor script in `logs/`, `test_*.log`, `cargo_test_*.log`,
`snapshot22_{pre,post}.json`, and scripts `build_monitor.py`,
`verify_a10_bound_assets.py`, `snapshot22.py`.

## Blockers / next step

1. **Blocker:** A10 mode-(b) shard 0 (n_symbols 1,073,661,780) peak RSS
   reached 32.1057 GiB > 32 GiB envelope (by 108.2 MiB, 0.33%) before shard 0
   completed. No XSTK1 output exists; parity/query/refusals are blocked.
2. **Operator decision required:** either approve a bounded memory reduction
   (separate production change/lane, not part of W96) or explicitly approve an
   envelope amendment. Do not silently amend the envelope. After that, a fresh
   mode-(b) build and the full A10 parity/query/refusal gate must be rerun.
3. Sidecar-free mode-(a) A10/100 GB remains deferred to W98/W99 per operator
   steering. No A10 parity, serving, or scale claim is made here.
