# Launcher identity gate — 2026-12-09

Tested commit `fbc4df2ae744786e6d963a9361227313e9beafb3`, clean, Linux x86_64,
CPUs 32–47. See the [wrong-binary incident](pile-run-wrong-binary-2026-12-08.md).
These are claims about the artifact, not the branch name or a previously extracted cache.

| `xsa version --json` | observed |
|---|---|
| version | `0.1.0` |
| source_sha256 | `95bd39da3dcfca6eb7b9ef60d9fc8aab089fe5604a0af37cfadf2caa65b0cdf6` |
| bundle (SHA256 of the exact JSON manifest bytes) | `9b468b821cfd5a5e160787a5d3e01d3b6d8877c5c6b7d908b4862ffd47ffcb79` |
| stage_hash_count | 9 (executables only, not licenses) |

## Marker evidence

The build looks for these literal byte substrings in the given artifact. `session`
is linked from an archive; it is not a separately extracted executable. The Rust
launcher is linked *after* embedding the manifest, so Rust-only knobs have a
distinct `launcher_source` provenance, not a claim about the native stages.
Each entry below was independently checked against its named input in this build.

| feature | if found / if missing | provenance | exact substring |
|---|---|---|---|
| naming | **msd_radix** / merge | `stage_bytes:pfp_parse` | `naming=msd_radix` |
| vocab | **present** / absent | `stage_bytes:pfp_parse` | `PFP_VOCAB` |
| rows | **file_backed** / resident | `stage_bytes:pfp_rows` | `PFP_ROWS_FLOOR` |
| session | **present** / absent | `stage_bytes:libsession_phrase.a` | `SESSION_CLOSE` |
| consumers | **present** / absent | `launcher_source:build_pfp.rs` | `PFP_CHILD_USAGE` |
| resume | **present** / absent | `launcher_source:build_pfp.rs` | `RESUME_ADOPT stage=` |
| shards | **present** / absent | `launcher_source:build_pfp.rs` | `SHARD_PROCESSES shards=` |
| plans | **present** / absent | `launcher_source:plan.rs` | `XSA_PLAN v=` |

## Reproduce

From the checkout, with the 100 MB pin's `raw` and `map` in `$INPUTS`:

```sh
taskset -c 32-47 timeout 500 cargo build --release --offline --locked -j 8 --manifest-path xsa/Cargo.toml
taskset -c 32-47 timeout 680 python3 -uB xsa/tests/identity.py xsa/target/release/xsa --pin-inputs "$INPUTS" --rebuild
taskset -c 32-47 timeout 130 python3 -B xsa/tests/build_pfp.py xsa/target/release/xsa
```

- **Stale source:** changed only the 64 hex bytes of `source_sha256` inside a
  copy of the executable. From a subdirectory of the checkout, the launch
  journal printed `XSA_IDENTITY` and exited nonzero before creating any scratch
  or output. The operative diagnostic was:

  ```text
  XSA_STALE_SOURCE_REFUSED embedded_source_sha256=0000000000000000000000000000000000000000000000000000000000000000 checkout_source_sha256=95bd39da3dcfca6eb7b9ef60d9fc8aab089fe5604a0af37cfadf2caa65b0cdf6
  ```

  Both flag and environment opt-ins independently built a small SXI2 and wrote
  exactly one `XSA_IDENTITY` and `XSA_STALE_ACCEPTED` with both digests in the
  scratch checkpoint journal. A cold cache worked; corrupting the extracted
  manifest still refused with `SHA256 mismatch`. Selftest, tape, input and
  dataset launches also refused stale source; an unrelated checkout did not.
- **Route features:** independently changed each of the three required values
  in the embedded manifest. Each refused before scratch creation, even with
  `--allow-stale-source`, naming `this binary predates naming=msd_radix`,
  `this binary predates vocab=present` or `this binary predates rows=file_backed`.
  None of the five informational features is required to launch PFP.
- **Versioned install:** `xsa-fbc4df2ae744` was byte-identical to the tested
  executable. SHA256 of `xsa-fbc4df2ae744.manifest.sha256` equaled the `bundle`
  above; a second install refused, and an existing plain `xsa` was untouched.
- **Product:** fresh `build --pfp` on `real-v10-map100-S4bZm0/inputs`, `-m 1G -j 8`,
  produced **91,598,584 bytes**. SHA256
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  matched the full [100 MB pin](PINS.md). The existing `build_pfp.py` gate also passed.
- **Rebuild:** `--rebuild` invokes the same locked offline release build in a
  fresh `CARGO_TARGET_DIR`. The *entire* parsed version JSON, including the
  full manifest digest above, matched.

These checks cannot retrofit a guard into a launcher built before this change:
if `version --json` does not return the identity, do not schedule the binary.
Outside a checkout there is no source tree to compare; use the versioned path
and check its sidecar against the expected bundle ID.
