# W120 — A10 Tier-1 manifest `map.path` directory binding fix (base main `eb6a7f89`)

- **Lane:** W120 — narrow product bug fix in `xsa/src/token_tokenizer.rs`.
- **Base:** `main` `eb6a7f89054a7ee73915d5ba6b7bb20e6f187c10`.
- **Worktree/branch:** isolated worker worktree; one writer; **no push/merge**.
- **Scope:** one bug fix + tests/receipt only. No format/container/CLI change,
  no workaround, no hash weakening, no mutation of Emender/Tier-1/Tier-2/raw/
  map/container assets or historical receipts, no A10 10 GB / 100 GB build or
  gate run (W119 is running separately), no W119 script/receipt edits.
- **Status:** bug fixed; targeted tests and bounded A3/A10 preflights PASS;
  guard effective baseline re-verified (raw 370 unchanged, unmatched 0, no new
  token/XSTK2 class-iii hits); W119 mode-3 caveat remains open until a separate
  W119 rerun on merged W120.

## 1. Bug (exact product defect)

`xsa/src/token_tokenizer.rs` `collect_bound_input_paths()` pushed both
`/map/path` and `/map/seps/path` under the single `seps` label:

- A3 manifest: `map.path` is the XSEP file
  `.../c3/archive/docs_map/seps.bin` and there is no `map.seps` object.
- A10 manifest: `map.path` is the docs-map **directory**
  `/mnt/nvme2n1/erikg/emend/real/qa/pilemap10`, and the XSEP file is
  `map.seps.path` = `.../pilemap10/seps.bin`.

`validate_against_tier1()` then hashed every collected bound input with
`sha256_file()`. On the accepted A10 Tier-1 manifest the directory was hashed
as label `seps`, producing the exact W119 mode-3 failure:

```
xsa: error: token-build: bound input seps: /mnt/nvme2n1/erikg/emend/real/qa/pilemap10 is not a regular file
```

W119 recorded this in
`gates/token_space_xstk2_w119.py` (`checks.mode3_validated_build_blocker`) and
`/tmp/w119-a10/run1/builds/k16777216_validated_mode3/build_record.json`
(`rc=1`, `output_published=false`, no product edit or manifest workaround).

## 2. Fix (minimal, fail-closed)

`collect_bound_input_paths()` now returns `Result<Vec<(String, PathBuf)>>` and:

1. **Manifest-shape selection for `seps`:** if the manifest has `map.seps`
   (A10 policy), bind `/map/seps/path`; otherwise bind flat `/map/path` (A3).
   The A10 `map.path` docs-map directory is therefore never pushed as a file
   input, while the A3 flat `map.path` file remains bound as `seps`.
2. **No double-push/alias break:** the existing canonical-path dedupe and
   first-label retention are preserved; only one seps pointer is pushed per
   manifest shape.
3. **Fail-closed path checks:** every bound path must resolve and be a regular
   file at collection time; a missing selected seps pointer, missing file, or
   directory selected as a bound input returns a named error before
   `sha256_file()`. The old code silently skipped paths whose canonicalize
   failed; that is no longer true for declared bound inputs.
4. No change to `sha256_file()`, pre/post pre-hashes, manifest binding,
   Tier1::open policy parsing, XSTK2 format/container, CLI flags, sidecar-free
   default path, or any hash/no-mutation semantics.

Diff: `identity/source-diff.patch` (15 deletions / 390 insertions; production change is
~35 lines in `collect_bound_input_paths()` plus the `?` at its one call site;
the rest is tests).

## 3. Tests added/extended

In `xsa/src/token_tokenizer.rs` tests:

- `manifest_bound_input_paths_bind_a3_flat_seps_and_a10_nested_seps_read_only`
  — synthetic A3 flat `map.path` and A10 nested `map.seps.path` manifests:
  asserts single `seps` label resolves to the right file, A10 `map.path`
  directory is not bound, all bound paths are unique regular files, and
  pre/post SHA-256 hashing is unchanged (read-only).
- `manifest_bound_input_paths_fail_closed_on_missing_or_directory_inputs` —
  rejects flat `map.path` directory, nested `map.seps.path` directory,
  missing nested file, and missing `/map/seps/path` field.
- `a10_manifest_bound_input_paths_preflight_if_assets_present` — reads the
  actual accepted A10 manifest shape and proves `seps` binds to
  `.../pilemap10/seps.bin` (not `map.path` dir), `meta` binds to
  `.../pilemap10/meta.bin`, all paths are unique regular files, and bounded
  read-only SHA-256 of `seps.bin`/`meta.bin` matches manifest values. Does
  not read 10 GB raw, 5.2 GB token stream, 1.25 GB bits, or 7.78 GB container.
- Extended `a3_tier1_mode_a_validation_exact_if_assets_present` with A3
  flat `map.path`/no nested `map.seps`, exactly one `seps` input hash, unique
  regular-file bound inputs, and the existing exact token-stream/bits/counts/
  sequence parity assertions.

## 4. Validation evidence

- Targeted `token_tokenizer::tests`: **10 passed, 0 failed** (`logs/02...`).
  Includes A3 full mode-(a) exact validation: 2,209 docs / 833,594 tokens,
  stream SHA `90aa05fe…`, bits SHA `a3bf3813…`, counts SHA `96af9eec…`,
  sequence SHA `7424bb34…`, all input hashes unchanged.
- A10 manifest binding/preflight unit test: **1 passed** (`logs/05...`);
  A10 manifest, `seps.bin`, `meta.bin` pre/post snapshot identical.
- Full `cargo test --release --locked`: **148 passed, 5 failed, 2 ignored**;
  the 5 failures are the documented pre-existing W104 baseline failures
  (`logs/07...`), no new failures.
- Bounded product A3 `--validate-against-tier1` build (`logs/04...`):
  `rc=0`, 2,991,440 B, output SHA `7364eb6c…`, logical index SHA
  `69fb6de6…` (matches W104 accepted A3 logical identity), 2,209 docs /
  833,594 tokens / 835,804 symbols; embedded `mode_a_validation` has 10
  unchanged bound inputs with `seps` = `.../docs_map/seps.bin` SHA
  `b560dcb1…`; A3 input pre/post snapshot identical.
- Guard: fresh raw report `logs/guard_report_raw.json` SHA `61a640ab…`,
  scanned 191 files, `by_class {i:126, ii:146, iii:370, unregistered:0}`;
  all 370 class-iii hits are exact W101 baseline matches; unmatched 0; new
  token/XSTK2 module class-iii 0; token_tokenizer class-iii remains the 4
  pre-existing W78B test env reads; `effective_forbidden=0` under the
  existing operator-approved narrow W104 baseline exception, no new waiver
  (`logs/guard_effective.json`).
- No accepted A3/A10 Tier-1 files, raw/map/container assets, W119 scripts or
  historical receipts were modified.

## 5. W119 mode-3 caveat (not hidden)

W119's A10 global gate recorded mode-3 read-only A10 Tier-1 validation as
blocked by this exact product bug. W120 fixes the product bug and proves the
binding on the actual A10 manifest plus an A3 end-to-end `--validate-against-tier1`
build, but **does not run the A10 10 GB validated build** (W119 running
separately; no A10/100 GB gate run authorized here) and **does not claim A10
gate acceptance**. After W120 merges, W119 mode-3 should be rerun/recorded
separately if still required.

## 6. Reproduce

```sh
CARGO_TARGET_DIR=/tmp/w120-target cargo test --release --locked   --manifest-path xsa/Cargo.toml -p xsa token_tokenizer::tests:: -- --nocapture
CARGO_TARGET_DIR=/tmp/w120-target cargo build --release --locked   --manifest-path xsa/Cargo.toml -p xsa
env -i PATH=/usr/bin:/bin HOME=/home/erikg /tmp/w120-target/release/xsa token-build   --input-mode builtin-tokenizer   --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json   --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json   --corpus /mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/a3.bin   --docs-map /mnt/nvme2n1/erikg/emend/natural-lora-v1/c3/archive/docs_map   --validate-against-tier1 /mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a3/manifest.json   -o /tmp/w120-a3/a3_validated.xstk2 -T /tmp/w120-a3/scratch -j 4 --exec-range-ranks 0
python3 gates/path_unification_guard.py --report   --extra-register gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json   --extra-register gates/receipts/architecture-b/token-space-index/product-xstk2-w104/format_rules_register_w104.json   --json /tmp/w120-logs/guard_report_raw.json
```

Receipt files: `checks.json`, `identity.json`, `identity/source-diff.patch`,
`logs/` (build/test/guard logs, raw+effective guard reports, pre/post snapshot
files).
