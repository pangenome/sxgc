# W97 proposed commands and caps (do NOT run now)

**Status: PROPOSAL ONLY — no 100GB build, oracle, or query run in W97.**
Exact flag names/invocation must match the final W98 streaming direct mode (a)
CLI and W99 path-law decision. The commands below are the intended final gate
shape once W98/W99/caps/oracle preconditions are cleared.

## Current blockers to execution

- W98 streaming direct mode (a) not landed; current main mode (a) buffers all
  shard sequences and requires `--validate-against-tier1` (Tier-1 sidecar).
- W99 path-unification exception audit not resolved/approved.
- Caps below not accepted by operator/Emender.
- Independent exact oracle not implemented/pre-registered/calibrated/run.
- Sidecar-free query/identity binding not defined (`token-view` currently
  requires `--tokenizer-sidecar`).

**No Tier-1 sidecar is required or expected.** Missing A100 Tier-1 sidecar is
not a blocker.

## Environment / isolation template

```sh
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o <GATE>/logs/arm-time.txt \
  <XSA_BIN> token-build ...
```

Record before/after: `df -B1`, `/proc/meminfo` available, loadavg, process
list; use `setsid nohup` detached wrapper with samplers/waiter if following
W92 gate convention. Fresh local scratch/output directory; never reuse bound
input dirs; refuse existing output. No network/cross-machine transfer.

## Proposed 100GB direct build command (after W98 lands; flags TBD by W98)

```sh
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o /mnt/nvme1n1/erikg/w99/100g-direct/logs/arm-time.txt \
  /mnt/nvme1n1/erikg/w99/target-w98/release/xsa token-build \
    --input-mode builtin-tokenizer \
    --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json \
    --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json \
    --corpus /mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt \
    --docs-map /mnt/nvme2n1/erikg/pilemap100 \
    --container /mnt/nvme1n1/erikg/w92/100g-default/out/index \
    -T /mnt/nvme1n1/erikg/w99/100g-direct/scratch \
    -o /mnt/nvme1n1/erikg/w99/100g-direct/out/index.xstk \
    -j <N>
```

Notes / required W98 confirmation:

- **Do not** pass `--tokenizer-sidecar` or `--validate-against-tier1`; direct
  mode must not require Tier-1. W98 must define exact direct flags and whether
  `--container` binding is optional/required.
- `--docs-map` must select the Pile XPM1 policy (`seps.bin + meta.bin`); never
  scan content bytes for `0x1E`.
- `-j` is scheduling only; output bytes must be identical for any allowed `-j`
  (gate asserts `-j` invariance or documented deterministic repeat).
- Preflight must refuse with numbers if `free_bytes < 2*projected_output +
  32GiB + 10%` (~161 GB at 58.8 GB output) or if output exists/inside bound
  input tree.
- Stop immediately on any wall/RSS/storage cap breach; report exact numbers and
  NO-GO; no silent relaxation.

## Proposed independent exact oracle commands (future gate lane)

Calibration (read-only against frozen A3/A10 oracles; no mutation):

```sh
/home/erikg/emender/.venv/bin/python <ORACLE_SCRIPT> \
  --corpus <A3/A10 raw> --docs-map <A3/A10 pilemap> \
  --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json \
  --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json \
  --patterns <predeclared patterns> \
  --out <GATE>/oracle-a3-a10-expected.jsonl
# require exact match to frozen A3/A10 Tier2 oracle outputs; read-only
```

100GB oracle (Option 1; do not run until W98/W99/caps approval and pattern
pre-registration):

```sh
/home/erikg/emender/.venv/bin/python <ORACLE_SCRIPT> \
  --corpus /mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json \
  --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json \
  --patterns <pre-registered 100GB pattern set + sha256> \
  --workers <N> \
  --out <GATE>/oracle-100g-expected.jsonl
```

Oracle requirements: independent of xsa token-build/token-view and PFP; valid
UTF-8; token IDs `0..100277`; byte tiling/decode; framing validation; exact
`next-token`/`count`/`branch` histograms/support/status/SEP/accounting; no
persistent index/token stream; writes only its own local receipt/scratch; no
Tier1/Tier2 mutation; no 100GB Tier2 G4 oracle.

## Proposed sidecar-free query commands (after W98 defines query binding)

```sh
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  /mnt/nvme1n1/erikg/w99/target-w98/release/xsa token-view \
    --token-index /mnt/nvme1n1/erikg/w99/100g-direct/out/index.xstk \
    --patterns <pre-registered patterns> --op next-token --repeat 2 -j <N> \
    --exact-budget <N>
```

Also `--op count` and `--op branch -k <K>`; include `--op query` only if
W98/W99 defines sidecar-free byte-span policy. Current main requires
`--tokenizer-sidecar`; do not assume that survives the operator decision.

## Proposed caps (PROPOSAL ONLY)

| Cap | Target | Hard | Notes |
|---|---:|---:|---|
| XSTK1 output storage | ≤64 GB | ≤80 GB | projection 58.8 GB (2.383 B/sym × 24.56B sym; 10× A10 actual 5,880,252,293 = 58,802,522,930 B); explicit amendment if >64 GB, NO-GO if >80 GB |
| Total wall | ≤8 h | ≤24 h | core projection 3–6 h + tokenization front-end ~0.5–1 h reference (A10 builder 126 s/10 GB at 128 workers); must be confirmed by W96/A10 + W98; no 100GB run yet |
| Peak RSS/shard | ≤24 GiB | ≤32 GiB | bounded by 2^30 symbol cap; observed A10 Tier2 23.19 GiB/shard; current main mode(a) all-shard buffer ~98.2 GB → must be fixed by W98 streaming |
| Total RSS | — | ≤512 GiB | design total hard bound |
| Scratch disk preflight | `free >= 2*projected_output + 32 GiB + 10%` (~161 GB) | refuse with numbers | retained members + partial output worst-case; free nvme1 5.39 TB after prefix |
| Query startup cold | ≤60 s | ≤180 s | sidecar-free validation policy open; index ~58.8 GB member SHA validation |
| Query warm next-token | mean ≤10 ms, p95 ≤50 ms | recorded honestly | 23 shards; A3 measured 0.0458 ms cold mean (1 shard); A10 W96 pending; **no serving/scale claim** |
| Query peak RSS / fds | ≤1 GiB / ≤32 or shard_count+8 | — | measure and record |

All numbers are proposals; operator/Emender acceptance is required before
launch. Storage target/hard and wall caps must be explicitly recorded in the
future gate receipt and any exceedance reported, never silently relaxed.

## Concrete request to operator/Emender (future)

1. Approve or amend the caps table above (storage/wall/RSS/scratch/query).
2. Confirm the sidecar-free direct mode (a) XSTK1 identity/manifest contract
   and sidecar-free query behavior (W98 open questions).
3. Confirm W99 path-unification decision/exception for token kernel before
   100GB build.
4. Pre-register/approve the 100GB oracle pattern set and run order; confirm no
   Tier2 G4/serving/scale claim.
5. Authorize the future gate lane to run only after W98 + W99 + oracle +
   caps are ready.

**W97 does not execute any of these commands.**
