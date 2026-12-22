# W121 — A10 token PFP naming-workspace fix (base main `a6bde5bb`)

- **Lane:** W121 — narrow product fix in `xsa/src/symbol_expansion.rs`.
- **Base:** `main` `a6bde5bb451ab148f66a135faba3d81c4ea33ebe` (includes W120 A10 `map.path` fix).
- **Worktree/branch:** isolated worker worktree; one writer; **no push/merge**.
- **Scope:** one bounded/charged PFP naming-workspace fix + tests/receipt only.
  No format/container/CLI change, no hidden flag/env/chooser, no alternate path,
  no Tier-1/Tier-2/raw/map/container mutation, no 100 GB token run, no A10
  acceptance claim. W120 `map.path` binding remains untouched and verified.
- **Status:** exact W119 blocker fixed; A3/100 MB logical identity and pins
  preserved; synthetic boundary/refusal tests pass; exact A10 persisted-Q.ids
  PFP naming stage + P2..P7/lift chain succeeds with derived grants inside the
  approved 32 GB scratch cap and 128 GiB RSS cap. **No full A10 10 GB build or
  A10 container in W121; W122 must rerun the gate.**

## 1. Exact W119 blocker and corrected parse semantics

W119 recorded A10 direct mode-2 builds failing after full tokenization:

```
xsa: error: token-build: TOKEN_SPACE_EXPANSION_STAGE_FAILED: pfp_parse P1
exited exit status: 1: pfp: packed lower decode exceeds naming workspace
```

W119 described the cause as a hardcoded **4 GiB** naming workspace
(`PFP_SCRATCH_BYTES = 1 << 32`). Reading `xsa/runtime/pfp/parse.cpp` shows the
two `pfp_parse ids` arguments are distinct:

- **Arg 4 `SORT_BYTES` → `memory` (naming workspace / RSS grant):**
  `parse.cpp:386` checks `bytes <= memory - fixed` where `bytes = n * 8` is the
  decoded u64 lower tape; `arena = memory - fixed`; resident ambiguous tails
  are admitted up to `arena / 2`, the rest spill to `ambiguous.tails`.
  In `symbol_expansion.rs` this was hardcoded `PFP_SORT_BYTES = 1 << 30`
  (**1 GiB**).
- **Arg 5 `SCRATCH_BYTES` → `cap` (disk scratch ledger, not RSS):**
  `Scratch{cap}` gauges `occ.ends`, `parse.u64`, `naming.records`,
  `ambiguous.tails` and `typemeta`; only the naming floor refuses. This was
  hardcoded `PFP_SCRATCH_BYTES = 1 << 32` (**4 GiB**).

A10 arithmetic on the exact W119 persisted `Q.ids`
(`n = 2,455,979,819` symbols, `Q.ids = 9,823,919,340 B`):

- decoded u64 lower tape: `n * 8 = 19,647,838,552 B` (18.298 GiB), 18.3× the
  old 1 GiB naming workspace;
- observed P1 naming: `m = 79,406,147` occurrences, `k = 75,878,820` words,
  `tail_bytes = 21,299,072,720 B`.

Merely granting `n * 8` passes `parse.cpp:386` but is **not** sufficient for
the approved A10 caps: measured with `memory = 19,916,274,008 B`,
`tail_budget = 9,956,276,076 B`, so all 21.3 GB of tails spill and
`scratch_peak = 25,110,567,880 B`; adding the persisted `Q.ids` gives
`34,934,485,220 B > 32 GB` scratch/order cap.

## 2. Fix (bounded, charged, fail-closed)

`xsa/src/symbol_expansion.rs` now derives both parse grants per level and stops
passing hardcoded values:

- **Naming workspace (`memory`):**
  `max(1 GiB, n * 24)` where `24 = 8 B decoded u64 tape + 16 B bounded tail
  arena`. Floor preserves the historical exact 1 GiB for A3
  (`n=835,804`) and 100 MB (`n=24,270,243`). Explicit cap
  `PFP_MAX_NAMING_WORKSPACE_BYTES = 64 GiB`; overflow or `charged > cap` fails
  closed with `TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED` **before** writing
  `Q.ids` or allocating a corpus-proportional temporary.
  - A10 value: `24 * 2,455,979,819 = 58,943,515,656 B` (54.897 GiB);
    `tail_budget = 29,469,896,900 B` leaves the 21.3 GB tails resident
    (`tail_spill_bytes = 0`) and keeps total scratch at ~14.3 GB.
  - Max accepted `n = 2,863,311,530`; larger tapes refuse by name.
- **Parse scratch ledger (`cap`):** `max(4 GiB, n * 8)`, bounded by
  `PFP_MAX_SCRATCH_BYTES = 32_000_000_000` (approved A10 scratch/order cap).
  This is the disk scratch grant, not the RSS naming grant.
- **Recursive levels:** P1 is charged on the `Q` symbol count; each P2..Pk is
  charged on its upper census `m` (the next packed lower symbol count), so
  every level is derived and bounded.
- No hidden flag, environment variable, chooser, alternate path, format,
  container, CLI or W120 `map.path` change.

Diff: `identity/source-diff.patch` (production change is ~50 lines plus two
unit tests).

## 3. A10 PFP proof (no 100 GB run, no full 10 GB token-build)

No full A10 10 GB `token-build` (would re-run ~65 min tokenization) and no A10
container were produced. Instead the exact W119 persisted `Q.ids`
(sha256 `a66408a2…`, read-only) was fed to the unchanged bundled-tool sources
(`pfp_parse`/`pfp_lift` compiled from base `xsa/runtime/pfp/`) with the derived
grants:

- **P1 exact candidate budget** (`workspace = 58,943,515,656`,
  `scratch_cap = 19,647,838,552`, 16 workers): `rc=0`, wall 23.03 s,
  `tail_bytes = 21,299,072,720`, `tail_budget = 29,469,896,900`,
  `tail_spill_bytes = 0`, `scratch_peak = 4,446,744,336`,
  `scratch_final = 1,242,279,904`, `scratch_over = 0`,
  max RSS `43,619,868 KB` (41.60 GiB).
- **Output invariant to tail residency:** P1 naming outputs are byte-identical
  across `workspace = 19.9 GB` (spill), `52 GB` (resident) and `58.94 GB`
  (candidate): `parse.u64` sha `c453464f…`, `typemeta` sha `5a0e95ba…`,
  `census` sha `fd59c8ee…`.
- **Full PFP recursion/lift chain:** P2..P7 parse and P7→P6..P2→P1 lifts all
  `rc=0` with unchanged 2 GiB lift grants; censuses
  `2,455,979,819 → 79,406,147 → 2,560,650 → 82,301 → 2,761 → 98 → 3 → 1`;
  `l1/inverse` sha `22a5992c…`. Total derived chain wall ~34.0 s.
- **Scratch/RSS:** conservative total `Q.ids + P1 parse_peak =
  14,270,663,676 B`; external chain monitor peak `12,691,014,224 B` — both
  `< 32,000,000,000 B`. P1 child max RSS 41.60 GiB is well inside the 128 GiB
  cap; the parent xsa during P1 holds symbol tape + Q (~19.65 GB), so the
  estimated tree peak is ~61 GiB, but W121 did not run the full build/tree and
  W122 must measure it honestly.

Logs: `logs/13_a10_p1_candidate_budget.stderr.log`, `logs/a10_chain_proof.json`,
`logs/a10_chain/`.

## 4. A3 / 100 MB exact identity

- **A3 k0** (base `ab7ef684…` vs candidate `a06e2c59…`): both 2,983,904 B;
  logical index sha `69fb6de6…` exact; candidate deterministic rebuild with the
  same binary is byte-identical (`c4ce6795…`). Base-vs-candidate bytes differ
  only in the embedded `compiled_artifact_bytes`/`compiled_artifact_sha256`,
  derived tokenizer `implementation_sha256`, dependent manifest/header hashes
  and footer checksum (276 bytes in 17 ranges; `logs/14_...json`).
- **100 MB k0:** both 62,395,272 B; logical index sha `39bf09c4…` exact (matches
  W104/W119 pin); same artifact-only diff set.
- **A3 `--validate-against-tier1`** (W120 path): `rc=0`, logical sha
  `69fb6de6…`; `token_tokenizer` tests 10/10 including A3 mode-a exact and A10
  manifest preflight. W120 `map.path` fix remains effective.

## 5. Tests and guard

- Added `xsa/src/symbol_expansion.rs::tests::pfp_naming_workspace_is_charged_bounded_and_preserves_small_tape_floor`
  and `pfp_naming_workspace_refuses_above_explicit_cap` (A3/100 MB floor, exact
  A10 grant/tail budget, max boundary refusal, overflow refusal, scratch cap).
- `symbol_expansion::tests`: **5 passed, 0 failed** (`logs/02…`).
- `token_tokenizer::tests`: **10 passed, 0 failed** (`logs/04…`).
- Full `cargo test --release --locked --offline`: **150 passed, 5 failed,
  2 ignored** (`logs/03…`); the 5 are the documented pre-existing W104/W120
  baseline failures; no new failures.
- Guard: fresh raw report sha `61a640ab…` — **identical** to the W120 baseline
  scan; `by_class {i:126, ii:146, iii:370, unregistered:0}`, unmatched class-iii
  0, new token/XSTK2 module class-iii 0, `effective_forbidden = 0` under the
  existing narrow W104 operator-approved baseline exception; no new waiver.
  The historical `PFP_SORT_BYTES = 1 << 30` class-i baseline hit is preserved as
  the small-tape floor.

## 6. No mutation

All frozen assets (A3/A10 manifests, raw, seps, meta, tokenizer, Tier2
manifests/oracle; 12 paths) have identical pre/post size, mtime, inode, mode and
sha256 snapshots (`logs/assets_{pre,post}_snapshot.json`, identical). W119
`Q.ids` was read-only; historical receipts untouched; no A10/Tier1/Tier2/raw/
map/container mutation; no A10 container produced.

## 7. Remaining A10 gate steps (W122)

1. Merge W121 and build a fresh binary from merged main.
2. W122 reruns bounded A10 10 GB W119 gate on approved A10 assets: full 10 GB
   token-build (~65 min tokenization) with P1 workspace 58,943,515,656 B and
   scratch cap 19,647,838,552 B, then P2..lift and Rust owned-offset expansion /
   global index / wavelet / pack.
3. Record final caps: peak RSS ≤ 128 GiB, total scratch/order ≤ 32 GB, wall ≤ 6 h,
   XSTK2 storage ≤ 8 GB, honest query RSS/latency; **no A10 acceptance until
   W122 completes**.
4. W122 reruns W119 mode-3 read-only A10 Tier-1 validation on merged W120+W121.
5. W122 runs W119 predeclared probes/oracle/direct-vs-sidecar/range-invariance/
   refusals/query parity on the produced A10 container.

## 8. Reproduce

```sh
CARGO_TARGET_DIR=/tmp/w121-target cargo test --release --locked --offline \
  --manifest-path xsa/Cargo.toml -p xsa symbol_expansion::tests -- --nocapture
CARGO_TARGET_DIR=/tmp/w121-target cargo build --release --locked --offline \
  --manifest-path xsa/Cargo.toml -p xsa
# A3 exact base/candidate build (same command with base/candidate binary):
env -i PATH=/usr/bin:/bin HOME=/home/erikg /tmp/w121-xsa-candidate token-build \
  --input-mode builtin-tokenizer \
  --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json \
  --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json \
  --corpus /mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.bin \
  --docs-map /mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/docs_map \
  -o /tmp/w121-candidate-proof/a3/a3.xstk2 -T /tmp/w121-candidate-proof/a3/scratch \
  -j 8 --exec-range-ranks 0
# A10 P1 naming proof on W119 persisted Q.ids (read-only):
mkdir -p /tmp/w121-proof/a10_p1 && /tmp/w121-bin/pfp_parse ids \
  /tmp/w119-a10/run1/scratch/k1048576_direct_mode2/symbol-expansion/Q.ids \
  /tmp/w121-proof/a10_p1 16 58943515656 19647838552
```

Receipt files: `checks.json`, `identity.json`, `identity/source-diff.patch`,
`logs/` (build/test/guard logs, snapshots, A10 chain proof and logs).
