# Parallel PFP parse — 100 MB identity, 1 GB cost (2026-12-04)

**The 1 GB byte parse took 23.769 s at `-j1` and 5.850 s at `-j16`: 4.06× at `-m 48G`.** This is the byte-parse child, not the rank trial, type-table materialization, prepared-column emitter or whole build. The timed parses ran consecutively, both on CPUs 0–23, with no other qualification arm in flight. Cache state and other host activity were not controlled. At `-m 256M` the j16 parse took 155.827 s and used only 1.650 cores on average: the roomy speedup is **not** a low-dial or Pile-scale speedup.

## Invariant and bounded work

* Input: byte symbols (or complete u64 IDs at the next level). The new trigger prepass assigns each possible window **start** to one 64 KiB input block, reads up to seven symbols across its right edge and accepts every complete modulo-31 hit. Start zero is implicit; `n` terminates the last phrase. No I/O boundary is a cut. A wave keeps only one block bitmap and histogram/max-ID per lane. Prefix sums of the hit counts give disjoint write extents in the **existing** `occ.ends`; this writes metadata, not a copy of the corpus. Histogram addition and ID-level maximum omit the lookahead.
* Phrase work is partitioned by ordinal intervals **after** cuts are known. Ordinal `i` starts at `occ.ends[i-1]` (zero for `i=0`), owns the stride to `occ.ends[i]`, and includes eight symbols of overlap unless terminal. No lane walks a giant phrase searching for a seam. Prefixes come from this position-ordered pass; the ambiguous-tail gather sums lane extents before copying to disjoint destinations with two hot source pages per lane. A seam can fetch a page in both lanes.
* Sort audit: the two existing `std::sort`/pairwise `std::merge` passes and bounded external merge still order **finite phrase occurrences**: first by the two prefix words, then by ordered prefix tag and exact ambiguous tail, with original ordinal last. They do not compare raw suffixes or assign IDs in completion order. Chunk count tables are runs of equal words in bounded **lexical merge-stream slices**, not per-text-shard hash maps. Only adjacent runs can coincide; add their counts across slices/merge batches and keep the earliest occurrence. Final IDs still scatter to original text ordinals. A complete page slab can write disjoint ordinals concurrently; the bounded evicting slab retains its ordered scatter. The global prefix tagging, merge and lexical reference writer are not claimed to be fully parallel.
* Resource trade: there is one trigger scan, a new position-ordered **prefix** sweep, and the existing position-ordered tail sweep when needed (`corpus_sweeps=3` on the anchors). The separate vocab pass is unchanged. No dictionary-sized auxiliary map, whole-cut RAM vector or extra scratch column. The two grant-bounded sort arrays also buffer the external merge output. No change to the public entry point, product, lexical alphabet, rank, lift, rows or writer.

## Protocol and data

Implementation `44a82f42`, base `48c20d6f`. On `pparse-wip`, `timeout 240s cargo build --release --offline --locked -j 8 --manifest-path xsa/Cargo.toml` (CPU affinity 0–47). Tested release binary SHA-256 `a2ac6952cff4afbf2c9ef9075ae03173c1225c1854b84f51606cde5d0f4feaa1`. Full commands, per-arm logs, columns and products: `/mnt/nvme2n1/erikg/pparse-gates-PWGsvv`. Compact verbatim extracts: `parallel-parse.log`.

All public arms used `xsa build --pfp DIR/raw --docs-map DIR/map -T FRESH/scratch -o FRESH/index -m DIAL -j J --consumers 4 -v`, no adopted stages. `DIR` was `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs` or `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in`. Scratch and output on `/mnt/nvme2n1` (>6 TB free). Host MemTotal 1,056,599,340 KiB, SwapTotal 8,388,604 KiB; no RSS/swap cap or cache flush. `-m` is the priced workspace, not a total RSS claim. The roomy and low-dial product builds overlapped **after** the two isolated parse timings, with disjoint CPU sets. Product times are not an isolated end-to-end performance comparison. No 10 GB or larger input.

**(a) Tape identity was tested first.** Fresh stage directories; byte parse, direct inverse of the resulting tape and vocab on 100,000,503 bytes at j1 vs j16. `cmp` all five files, then repeat against the actual fresh public builds, including both journaled `PFP_VOCAB` digests. Additional direct j4 and the pre-change `48c20d6f` byte parser at j1 produced the same bytes.

| 100 MB column | SHA-256 (j1 = j16) |
|---|---|
| `parse.u64` | `b4bcc90bfd6be0d4101e0229642c629f0bbccd254b02a71b402fac3383ed6c9e` |
| `phrases.ref` | `0cf9e7a604dbd066e187181fa445c6874d2d7cac7594f34c18773b4021fd72fc` |
| `inverse` | `afc938c0a1e96a62a2a6159fa119546a919b3042f8820847c207890bc9cafe67` |
| `vocab` | `4c1799b57441ca9e9c81a7375238d7caeabee9ed26a1d6e79e4a2411630abb19` |
| `histogram` | `a514dc3a9b3d03fdd677dde3c932c4a56d175ad249dcbeb87d82f89703edacff` |

**(b,c) Products.** Expected pins were extracted **in full** before qualification: `git grep -h -oE 'ee8d83b1[0-9a-f]{56}' -- README.md gates/` and likewise `'5aa10bac[0-9a-f]{56}'`. Independent `sha256sum` of each published product. 100 MB/1G, j1 (CPUs 0–15) and j16 (16–47): both 91,598,584 B, `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`. 1,000,000,665 B/48G, j16: 846,903,896 B, `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`. From raw: 85.09 s / 19.54 s / 229.67 s respectively; raw to prepared: 3.156 / 1.415 / 13.787 s; prepared emit/finish: 81.644 / 17.852 / 213.578 s.

**(d) Low dial.** A fresh `-m 256M -j16` arm on CPUs 24–47 produced exactly the same 846,903,896 B and full SHA-256 as (c). `cmp` passed on the **published containers**, not just the digests; `parse.u64`, `phrases.ref`, `inverse`, `vocab` and `histogram` all compared equal too. Both 1 GB journals: `PFP_VOCAB k=25336659 bytes=1343565825 sha=12ed89a24687c061426db5eda8655e92513955fb299bba110608272a8178b815`. Roomy ranked P1 directly; 256M descended to P2 and lifted in 25 waves. From raw: 562.99 s, raw-to-prepared: 255.447 s, prepared emit/finish: 305.152 s. Whole-command max RSS 3,133,496 KiB, zero swaps.

**(e) Byte-parse child, 1 GB.** `wait4` CPU sums all threads of the child. The j1 timing-only command was deliberately interrupted **after** its `PFP_CHILD_USAGE stage=pfp_parse` line and successful parse, not represented as a published container. Its three parse outputs also `cmp` equal to the j16 roomy build.

| Dial / workers | Wall s | CPU s | CPU % | Peak RSS KiB | `scan_s` (cut prepass) | Spilled occurrences (last pass) |
|---|---:|---:|---:|---:|---:|---:|
| 48G / 1 | 23.768507 | 23.759742 | 100.0% | 3,711,020 | 5.075527 | 0 |
| 48G / 16 | 5.849513 | 43.554996 | 744.6% | 3,661,888 | 0.670583 | 0 |
| 256M / 16 | 155.827101 | 257.043450 | 165.0% | 1,536,992 | 0.695896 | 29,280,640 |

The 1 GB geometry did not change: 31,784,026 occurrences, 25,336,659 types, 938,179,281 owned offsets. Roomy j1/j16 tail gathers made 243,984/243,999 lane-local page fetches; parse `/proc/self/io` read-bytes deltas were 0/24,576 and writes 1,116,635,136 B on both. These are cached runs; the logical page count (including seam revisits) is **not** physical device traffic. At 256M the 352,847,881 B ambiguous-tail extent spilled, naming used 11 runs and the evicting page scatter, and the measured parse wrote 4,828,704,768 B. Logical scratch peak 2,386,427,553 B, 386,426,223 B above the advisory cap; this is not a strict physical memory or scratch fit. No IO saving or Pile wall-time projection inferred.

**(f) Fixtures.** `python3 xsa/tests/build_pfp.py XSA`, `python3 xsa/tests/test_durable_piece.py` (five tests), `python3 xsa/tests/build_agc.py XSA` all passed, no pin changes. Extra `pfp_parse.py` model checks include overlapping cuts across a 64 KiB seam, a giant no-hit gap, and a dense repeated word spanning many naming slices, at j1/4/16 with a 4 MiB sort grant. `pfp_lift.py` also checks recursive ID parse columns across schedules. Both suites passed. A further reduced-team stress test (`OMP_DYNAMIC=TRUE OMP_THREAD_LIMIT=2` on **pfp_parse only**) also passed. Applying that restriction to the ranker as well correctly refused `runtime did not supply requested team`; no change to the rank team contract.

The extra parse suite's previously stale scratch-refusal stimulus is separately corrected in `bb139fc3`. At cap **2159**, the untouched baseline `parse.cpp` from `48c20d6f` and this parser both succeeded, `scratch_peak=2160 scratch_over=1` (overage is advisory). At **2151**, both refused, `naming floor needs 2152 scratch bytes: granted=2151`. The test still asserts refusal; its hard floor is 5 IDs + histogram + one Occ + one Phrase. No production threshold or pin was changed.
