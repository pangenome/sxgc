# W119 — BLOCKED A10 10GB global XSTK2 gate (blocker-only receipt; no A10 container)

- **Lane:** W119. Base SXGC main `eb6a7f89`. Isolated worktree, one writer; no
  push/merge; no product source/default/flag edits; no 100GB token run; no
  Tier-1/Tier-2/raw/map/container mutation; Tier-2 oracle_only/read-only; no
  G4/Pile/serving/scale claim. **No A10 container was produced; no A10 gate
  acceptance is claimed.**
- **Binary:** `/home/erikg/worktrees/sxgc/pi-worktree-7302f457-a4e1-4d98-bd0e-38b96563ecde-s0-0/xsa/target/release/xsa` sha256 `0a0a80eb32d9cb1b9e0ce83e2e95e7e5486a8b7b3884ef8dffbde82e664fd1ba` (fresh release build from main,
  `cargo build --release --locked --offline`; transcript in logs).
- **Approval:** `gates/receipts/architecture-b/token-space-index/emender_a10_global_gate_approval_w119.json`
  (sha256 `cb9d614400eed8c1734ec8740ec9541c9fb1129b32a5413e6fa8202ac47d615b`), caps XSTK2 <= 8,000,000,000 B,
  scratch/order+metadata <= 32,000,000,000 B, peak build RSS <= 128 GiB, build
  wall <= 6 h, query RSS <= build cap, honest query latency.

## 1. Exact product blockers (current main product binary; no silent fixes)

### Blocker B1 — PFP naming workspace hardcoded to 4 GiB (`PFP_SCRATCH_BYTES`)
Observed on A10 mode-2 direct builds after full tokenization
(2,454,373,233 tokens / 1,606,585 docs):
`xsa: error: token-build: TOKEN_SPACE_EXPANSION_STAGE_FAILED: pfp_parse P1
exited exit status: 1: pfp: packed lower decode exceeds naming workspace`

- `xsa/src/symbol_expansion.rs:32-33`: `PFP_SORT_BYTES = 1 << 30`,
  `PFP_SCRATCH_BYTES = 1 << 32` (4 GiB naming workspace); passed to bundled
  `pfp_parse ids` at `symbol_expansion.rs:454-459`.
- `xsa/runtime/pfp/parse.cpp:386`: `check(bytes <= memory - fixed,
  "packed lower decode exceeds naming workspace")`, where ids-level
  `bytes = n * sizeof(U)` (u64 = 8 B).
- A10 arithmetic: n = 2,455,979,819 symbols -> 19,647,838,552 B
  (18.298 GiB) needed vs 4,294,967,296 B (4.000 GiB) granted
  (4.575x). A3 (n=835,804 -> 6.7 MB) and 100MB
  (n=24,270,243 -> 194 MB) fit, so prior gates never hit it.
- Observed attempts: A `k0_direct_mode2` rc=1 wall 3965.648s;
  B `k1048576_direct_mode2` rc=1 wall 3915.394s; C2
  `k16777216_direct_mode2` stopped by exact PID on supervisor decision at
  3293.94s (rc=137); all caps_ok, no cap
  breach, scratch peak ~9.824 GB (<32 GB), RSS peak ~48 GB (<128 GiB), no
  output published. Logs/records: `attempts/`, `logs/`.

### Blocker B2 — mode-3 read-only A10 Tier-1 validation (`map.path` directory)
Observed:
`xsa: error: token-build: bound input seps: /mnt/nvme2n1/erikg/emend/real/qa/pilemap10 is not a regular file`

- `xsa/src/token_tokenizer.rs:2230 collect_bound_input_paths()` pushes both
  `/map/path` and `/map/seps/path` under label `seps` (~2250);
  `validate_against_tier1` calls `sha256_file()` (~2448), which requires a
  regular file (`token_tokenizer.rs:108-116`).
- A10 manifest has `map.path` = `pilemap10` **directory** (and
  `map.seps.path` = `seps.bin` file); A3's manifest `map.path` was a file.
- Observed attempt: `k16777216_validated_mode3` rc=1 wall
  48.169s, no output. Supervisor notes a separate merged W120
  fixes this; it is not in W119 base main `eb6a7f89` and W119 applied no patch
  or manifest workaround.

## 2. What was completed safely (no A10 container needed)

| Evidence | Result |
|---|---|
| Canonical A10 assets pre-verified | raw 10,000,000,000 B sha `178f411b…`; map seps/meta/MANIFEST; Tier1 manifest `15cf7a5c…`; Tier2 manifest `1da7abfc…`; oracle `df3aacd2…`; tokenizer/config/vocab; Tier1 stream/counts/bits/docs/container hashes |
| Predeclared probes | 88 unique: frozen Tier2 42 + frozen depth sample 40 + 5 shallow-wide + 2 SEP/doc/empty cross |
| Exact direct-scan oracle over accepted A10 Tier-1 stream | 88 records; exact match frozen Tier2 42/42 and depth sample 40/40; shallow/doc probes exact vs read-only Tier2 lazy oracle; wall 1.93s, RSS 5264876 KB |
| Calibration A3 | verifier full order certificate; SA == independent direct-SA oracle on all positions; N=835,804 |
| Calibration 100MB | product build 54.25s / 1074908 KB; logical digest equals W104 cost-probe pin; verifier SA == independent direct-SA oracle; direct-SA equality=True |
| No mutation | stat snapshot + key hashes (raw/Tier1/Tier2/oracle/tokenizer/container) before==after; historical receipts unchanged |
| Guard | raw report preserved (by_class `{'i': 126, 'ii': 146, 'iii': 370, 'unregistered': 0}`); effective forbidden 0 under approved narrow W104 baseline exception (unmatched=0, new token/XSTK2 class-iii=0) |
| Caps | no cap breach observed on attempted A10 builds; see `caps.json` |

## 3. Not produced (honest)

No A10 container exists, so none of the A10 container logs/checks were run:
container structure, range invariance (0/1048576/16777216), XSTK2 Tier2/depth/
oracle query parity, direct-vs-sidecar query spans, independent A10 order
certificate, A10 query latency/RSS, A10 refusals. These are listed in
`checks.json:checks.a10_legs_not_produced` and must be rerun on a fresh fixed
binary after the product-fix lane(s).

## 4. Receipt files

`README.md`, `identity.json`, `checks.json`, `metrics.json`, `caps.json`,
`predeclared_probes.json`, `oracle_direct_scan.jsonl`,
`tier2_readonly_probe_parity.json`, `attempts/*.json`, `logs/`,
`guard_report_raw.json`, `guard_effective.json`, `design_confirmation.json`,
`path_unification.json`, `logs/MANIFEST.sha256`.

## 5. Reproduce blocker evidence

```sh
cargo build --release --locked --offline  # in xsa/
python3 gates/token_space_xstk2_w119.py --xsa xsa/target/release/xsa \
  --work-dir /tmp/w119-a10/run1 \
  --out-dir gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w119 \
  --blocker-only
```
