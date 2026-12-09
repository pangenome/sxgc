# The 3-day Pile run executed a pre-radix binary (8 Dec 2026)

**Outcome:** the Pile build launched 2026-12-05 ~22:30 was stopped
2026-12-08 after 2 d 22 h. It was running the OLD naming path, not the
radix - and could never have completed at 1.31 TB.

## The evidence chain

| finding | receipt |
|---|---|
| The running stage child's binary has **zero** `msd_radix`/`naming_radix` strings | `strings /proc/3423834/exe` |
| Its journal vocabulary is the retired path: `sort_s(part=,level=)`, `merge_s=`, `resident_occurrences=`, `spilled_occurrences=`, `external_merge_passes=` | same |
| The bundle that ran (`~/.cache/xsa/c6e1136…/pfp_parse`, dir mtime **2026-12-04 12:41**) has `pfp_parse` = `5f5a9d2b…` | manifest |
| The current build embeds `pfp_parse` = `a6e45b93…`, which HAS `msd_radix` | fresh stage build |
| The launcher `./xsa/target/release/xsa` was last built **2026-12-04 12:41** at launch time (since overwritten by later rebuilds) | mtime history |
| The installed `~/.cargo/bin/xsa` is even older: `0.1.0 (69212476)` of 2026-12-03 | `xsa --version` |

So the launcher binary predated the commits that gave this pipeline its
one-mode-law shape: `48c20d6f` (vocab descent), `e9005a95` (file-backed
rows), `ca070091` (radix naming). It ran the decayed stack: serial merge
tail, no vocab, resident-rows floor.

## Why it could never finish

The pre-`e9005a95` rows stage carries the fixed resident floor measured
at **1.5965 bytes per corpus byte** (`rehearsal-60g-100g.md`: "the fixed
floor alone needs 159647418744 bytes" at 100 GB). At 1.31 TB that is
~2.1 TB of RAM against a 1 TB machine. The `-m 380G` dial was chosen for
the NEW stack's floors (21.5 MB at 100 GB), which the running binary did
not have.

## Root cause of the launch error (not a code bug)

`xsa/build_tools.py` compiles every stage from the current source tree
on every build, and the stage cache is keyed by the MANIFEST digest -
correct behavior. What was missing was any check that the LAUNCHER was
that build. A launcher from Dec 4 embeds a Dec 4 bundle id, extracts the
Dec 4 stages from cache, and runs them, silently and by design.

The launch receipt (`launch-dress-100g.md`) asserted "the full final
stack (ca070091)" on the strength of the git log, not on the binary's
embedded identity. That assertion was wrong and unwritten-checked.

## Fix and qualification

The [launcher identity gate](launcher-identity.md) records the measured binary,
feature markers, stale-source and named feature refusals, exact 100 MB pin, and
independent rebuild. `xsa version --json` and the `XSA_IDENTITY` launch journal
report the embedded source digest and bundle ID. `xsa install --versioned`
writes `xsa-<sha12>` and its exact manifest beside, not over, the plain `xsa`.

## What the sorter tournament means now

Eight arms measured over mmap, all against a kernel that was never
running. The results still stand as measurements of the ALGORITHMS, and
three of them are directly actionable for the next launch:

- hash-split naming: byte-identical, 1.25x cold / 1.54x resident - the
  one arm that beat the incumbent on the production shape;
- chunked explicit IO: 2.83x over the same kernel (page-granular mmap is
  ~10.6k IOPS-bound, not bandwidth-bound);
- depth-first spill-on-overflow: one read + one write per record
  (vs ~9.5 refetches per record for level-synchronous MSD).
