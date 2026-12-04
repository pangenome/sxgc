# Finisher forward bytes (2026-12-04)

**Flush verdict: real, but not in main.** The first lane left commit `9c58bd43`
(`ffin-wip`). Its `Types::open` counted u64 slots and passed the count as a
**byte** length to `write_all`. One terminal token needs two starts (0, n):
`filled=2` writes two bytes instead of sixteen. The subsequent length check
refuses; this was not a silently published bad index. Running that commit's
unaltered `Types::open` in isolation with one eight-byte terminal word
reproduced `starts: column extent`. With a one-byte terminal word it instead
refused `vocab: short or unaligned type table` before the flush; only the
offset header, **not the payload**, needs 8-byte alignment. Neither defect
exists on the `e9738866` base. `forward::prepare` writes complete LE u64
slots into a pre-sized mapping, with neither closure nor payload alignment
assumption. No change to decisions or reference pins.

## What a row asks for

In the single pipe `stream-context` decodes every ordered `row43`; in fused
`stream-finish`, `feed_batch` does the same in the single callback or in
parallel windows. Shard workers process disjoint slices of the same stream.
All call `context_position` **once per row**, including virtual END. Before:
`text[p..p+min(9,n-p)]` in rank order, not `text[p-1]` and not a dictionary-head
scan. These are **distinct prefix bytes supplied**, not a count of CPU loads,
cache misses or physical IO. `ctx::Builder::feed` retains the full prefix as
`prev`, opens/closes sorted trie levels to depth eight, and uses byte nine for
the continuation branch. `avail` from XSEP cuts contributions to counts, doc
sets and branches, **not the sort prefix**. Both structural END and document
end are represented by END branches. For `n>=9`, `n-8` rows request nine
bytes and the other nine rows request 8,7,...,0: `9*n-36` bytes in total.
After: the same logical bytes, **zero RAW prefix bytes per product row**.

For `p<n`, find the owning occurrence `j` on P1, read its lexical ID, and
borrow the type slice starting at `offset[id] + p-start[j]`. There is at
least one owned byte left; a non-terminal type stores the next **eight**
raw bytes as overlap. Even a run crossing *several* one-byte strides needs
no second descent. A giant stride uses the same offset arithmetic; in the
last type the corpus remainder limits the slice, and `p=n` requests an
empty slice without looking up an owner. Higher-level rank choices still
lift to P1 before emission. Private consumers of *fabricated* rows without
a parse retain their direct RAW input API; no product path uses it.

**Work audit.** No new sort, suffix record or corpus scan. One occurrence-order
pass over P1 reads widths from the vocab offset header and writes one LE start
per occurrence plus the owner of each 256-byte text page. The temporary file
(`8*(m+1)+8*(ceil(n/256)+1)` bytes including two end sentinels) is prepared
once per emit attempt, shared by all finish workers and removed when the
attempt ends normally. Per row: two page owners, a bisect of local starts,
parse ID, vocab offset, up to nine type bytes. Within a page there can be
at most 256 starts. These are **new scattered metadata/type accesses**, not
zero random access. The grant calculation deducts the file from the advisory
posting share; neither the scratch suggestion nor a file mapping is an RSS
cap. No rows-stage, parse-stage, public CLI, container or `lean/` change.

## Falsifiers and qualification

Production code `0fcd23b1`, base `e9738866`; release build
`cargo build --release --offline --locked -j 8 --manifest-path xsa/Cargo.toml`.
Binary SHA-256 and raw extracts in `qualification.log`. Affinity 48–95; test
subsets within those cores. No swap/RSS limit or cache flush. Host MemTotal
1,056,599,340 KiB, SwapTotal 8,388,604 KiB. Fresh scratch/output under
`/mnt/nvme2n1/erikg/ffin2-gates-wIA5bB` (full commands, runs and retained
columns; over 6 TB free). No 10 GB or larger runs.

1. **Wire falsifier first** (`04da526f`). Copy the five retained matching
   100 MB vocab-gate columns to private scratch. Pipe actual `pfp_rows RAW
   COLS 8 1073741824 200001006` (`XSA_PFP_KEEP_COLUMNS=1`) to
   `python3 xsa/tests/pfp_rows_predecessor.py RAW COLS`. All 100,000,504
   positions passed the predecessor/wire check. Sample `p % 257 == 0` plus the
   last ten positions: **389,117** forward slices matched, **87,714** crossed
   the owner, END occurred once.
2. **Native lookup with RAW zeroed** (`45ec6031`). Run
   `PFP_ORACLE_RAW=RAW PFP_ORACLE_COLUMNS=COLS cargo test --release --offline
   --locked -j 8 --manifest-path xsa/Cargo.toml build_pfp::forward::tests --
   --include-ignored --nocapture`. The actual lookup was given an all-zero
   RAW file of the correct length: **all 100,000,504 positions / 900,004,491
   bytes matched the independent original**, including END. A non-aligned
   synthetic vocab with 8,195 occurrences, dense triggers and a 16 KiB stride
   also passed at every position. Neither oracle runs in a product build.
3. Products: before running, `git grep -h -oE 'ee8d83b1[0-9a-f]{56}' --
   README.md gates/` and likewise `'5aa10bac[0-9a-f]{56}'`. For each pin:
   `xsa build --pfp DIR/raw --docs-map DIR/map -T FRESH/scratch -o FRESH/index
   -j 8 -m DIAL -v [--consumers 4]`, then independent `sha256sum`. Input `DIR`
   under `/mnt/nvme2n1/erikg/TAPEREADER/sandbox` is `real-v10-map100-S4bZm0/inputs`
   or `rolling-build-1g-U4MRhu/in`. No resume adoption. The 100 MB run used
   the single pipe, the 1 GB run four fused consumers. Live `/proc/PID/maps`
   samples show the finish reader using parse, vocab and navigation, **not RAW**.
4. `python3 xsa/tests/build_pfp.py XSA`, `python3 xsa/tests/test_durable_piece.py`
   (5 tests) and `python3 xsa/tests/build_agc.py XSA` passed. Standalone
   `stream_finish_ffi.py XSA XSA_FINISH 1 4` passed, preserving the private
   no-columns ABI fixture. A supplemental 32,791-byte fixture gave identical
   pipe and fused-C1 products. On **two shards**, its merged context trailer
   and both native fragments `cmp` equal to the earlier raw-reading `e9005a95`
   binary, but **neither** assembler published: identical pre-existing m13
   `3328` vs `3342` refusal. This checks shard context, not a complete sharded
   product; no container fix attempted. An initial all-256-symbol fixture
   was correctly refused by parse (v10 needs one absent END code).

**100 MB (100,000,503 raw B) / 1G:** 91,598,584 B, exact product SHA-256
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`.
Navigation 28,489,280 B. From RAW 93.55 s, raw→prepared 1.601 s, emit
pipeline 91.556 s (the pipeline timer excludes nav preparation and final
publication/checksum); peak wait4 RSS 1,131,884 KiB, 15,537 major faults.
Previous `../vocab/` 100 MB observation was 44.40 s from RAW, 41.185 s emit;
this one is slower (2.11× whole-command). These runs have different parse
schedules, affinity, host load and cache state. No speed promotion or physical
IO saving is established. Per-phase page faults are not attributed by file.
