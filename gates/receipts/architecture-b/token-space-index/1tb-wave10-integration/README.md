# 1 TB Pile-prefix enablement — W10 integration receipt

## Merged work

- **W10-A S3-LAYERFLAT efficiency** — worker commit `4ed255b7`, merged as
  `7a59a4d4` (files: `xsa/src/symbol_expansion.rs`, `docs/resource-policy.md`):
  single `pwrite` frame header+payload with 128 KiB flat frames; single `pread`
  frame readers with explicit refusal on truncated/bad lengths; 8 KiB shard
  buffers and 4 MiB punch batches; shared charged `BoundedColumn` Q cache used by
  `QCursor`; exact linear counting grouping replacing both per-task comparison
  sorts (`FlatRouteRec` 24 B, 8 B/record index charged; loaded workspace 32
  B/record within the 32 GiB S3 credit); 8 KiB spool-merge buffers; 1 TB S3
  resident projection updated to 177,277,891,911 B (~165.10 GiB). `prev_sym`
  slimming deferred with design notes (recomputing `Q[p-1]` at emission would
  break the no-Q Eof/Emit property).
- **W10-B unification Phase A** — worker commit `7a4789e6`, merged as `806a1c47`:
  new `xsa/src/symbol_pfp.rs` (shared `PfpCensus`/`ChildParse`/`PfpChainHost`/
  `run_pfp_chain_level`), byte `rank_tape` and token `run_pfp_chain_with_profile`
  delegate to it; new lab-only `xsa/src/symbol_boundary.rs`
  (`TokenStructural` / `ByteVirtualEnd`, generic `DocumentTable`, byte
  virtual-END tape and oracle tests); `xsa/tests/pfp_byte_chain.py`; design and
  Phase B gate in `docs/symbol-machine-unification-phaseA.md`. No byte product
  switch.

## Validation on merged main (binary `8223f60e…`)

- `cargo test --release --locked --manifest-path xsa/Cargo.toml --bin xsa`:
  **224 passed / 5 pre-existing failures / 2 ignored**, 0 new failures.
- A3 gate rc0: logical `69fb6de6…` exact; all range policies equal;
  deterministic rebuild byte-identical (`d5696796…`).
- 100 MB token build (`-j16`, loadavg ~51): out **62,395,272 B**, logical
  `39bf09c4…` exact, wall **33.173 s** (expansion 25.4 s), tree RSS 2.36 GB,
  scratch alloc peak 375 MB / logical 446 MB, 6,103 files.
- 1 GB token build (`-j16`, loadavg ~52): out **619,998,856 B**, logical
  `bd051d5a…` exact, wall **271.656 s**, tree RSS 3.76 GB, scratch alloc peak
  4.350 GB / logical 4.651 GB, 6,116 files.
- 100 MB byte `xsa build` (`-j8`): 91,598,584 B, pin `ee8d83b1…` exact; wall
  26.04 s.
- `token_prefix_limit.py`, `pfp_byte_chain.py`, `build_pfp_resume.py`: PASS.
  Runner `--mode plan` ADMITTED; `--mode self-test` ok=true.
- Guard: `i=134, ii=148, iii=370, unregistered=0` (652 hits); class-iii 370/370
  exact; new modules zero hits; W104 narrow exception unchanged. Class-ii rose
  by 2 due to relocated `lift_census` decision lines in `build_pfp.rs`.

## Worker optimisation evidence

Same-host before/after (loadavg ~45–59): 100 MB `-j16` wall **39.91 → 32.24 s**,
sys **178.7 → 71.0 s**; 1 GB `-j16` wall **315.42 → 274.42 s**, sys
**759.6 → 283.9 s**. `-j64` gave no gain at 1 GB (275.75 s, 3,864 CPU-s vs
1,796 at `-j16`, 24,314 files vs 6,116): per-layer block fanout amplifies
file/syscall overhead, so no `-j` default change. Selective `strace -f -c`
(100 MB): `pread64` 14,666,366 → 1,579,763 (9.3×), `pwrite64` 806,896 →
398,839 (2.0×).

## Remaining bottlenecks / next work

- S3 occupancy remains low (~6.5–7.5 cores at `-j16`): serial root/single-parent
  path, layer-synchronous loop, serial descriptor scan and single-threaded final
  spool merge. Tier-2 structural work is needed before a 1 TB projection.
- `prev_sym` slimming (route width 10→7 B, projected 1 TB scratch ~4.29→~3.55 TB)
  needs a carried leaf symbol channel or leaf-local Q scheme preserving no-Q
  Eof/Emit.
- Phase B requires an operator decision on byte orientation (`BoundaryPolicy::
  ByteVirtualEnd` vs current SEP/TERM policy) and SXI2 adapter scope before any
  byte product switch; generic ordered-record/LCP sink is the next code step.
- No 100 GB or 1 TB build was run; no Pile run authorized.
