# W5: reduce context-tail repeated m15 and private context row-echo artifacts

Base: main `d104c32b` (integrated chi-only writer + journal v3).  Worktree only;
no push/merge; no Emender/Tier-2 or Architecture-B `token_view` edit.

## 1. Measured baseline: exact per-range tail and trailer encoding

Confirmed on fresh exact 100 MB (g16 w16 L16, target 1M) and 1 GB (g160 w64
L64, target 10,000,006) builds of the base binary (`/tmp/w5-xsa-base`,
`67443411f1b24ddfa59906aa5b05d0cb100594d3d2ac7086048a728f8ee3b38b`):

```
per-range tail (v3, before):
  u64 m20_len | m20 partial bytes | u64 docs | u64 m15_len | m15 bytes
range-fold trailer (before and after, unchanged):
  u64 m20_len | merged m20 payload | u64 docs | u64 m15_len | m15 bytes
```

`stream-context` stdout was `[rows*12 echo bytes][tail]`; `pump_context_tail`
discarded the echo and wrote the tail.  Every range tail carried the full m15
document map (identical bytes in all ranges; `BALANCED_FOLD` checked
`document_map_differs` and kept one copy, encoding it once into the trailer).

| scale | ranges | tail total B | m20 partials B | repeated m15 B | frame B | trailer B | trailer m15 B |
|---|---:|---:|---:|---:|---:|---:|---:|
| 100 MB | 16 | 13,202,704 | 12,607,248 | 595,072 (37,192 ×16) | 384 (24 ×16) | 6,717,488 | 37,192 |
| 1 GB | 142 | 153,965,696 | 101,217,808 | 52,744,480 (371,440 ×142) | 3,408 (24 ×142) | 53,306,768 | 371,440 |

Trailer sha256: 100 MB `20bef2bebcf4e64ec36db4613ed15b9c0c2ccc400ac4a96fb75ad635d3fd1334`;
1 GB `20b8b5ec3feb3e75a7db2fd4851debde39a9bffced02715f7d2b6119f95daee6`.

## 2. Change

### 2.1 Private range-tail contract v2 (`xsa-range-tail-v2`), m15 encoded once

The range helper sets `XSA_CTX_TAIL=xsa-range-tail-v2` on its private
`stream-context` children.  In that mode `stream-context` emits:

```
8 B "XSAFRGT2" | u64 m20_len | m20 partial bytes | u64 docs | u64 text_len |
32 B SHA-256 of the document-starts sequence (LE u64 stream)
```

No full m15 bytes are written per range.  `range-fold --map MAP --text-len N`
computes the document-starts identity and encodes m15 once from the shared map
(`docstarts::encode`), verifies every tail's `(docs, text_len, starts_sha)`
against it, folds the m20 partials as before, and writes the identical
`[m20][docs][m15_len][m15]` trailer.  Per-tail framing is 64 B instead of
24 B + m15.

Legacy behavior is unchanged: without `--map/--text-len`, `range-fold` folds
the v1 per-tail m20+m15 tails exactly as before (band and `range-native`
routes); the range helper sets the new env only for the private range route.
`xsa_finish` and the public/legacy container are untouched.

### 2.2 Suppress the discarded private context row echo

In `xsa-range-tail-v2` mode `stream-context` does not write its 12 B/row stdout
echo; `pump_context_tail` no longer reads and discards `rows*12` bytes.  The
row input to the context worker, m20 partials, `text_at_calls=0` and every pin
are unchanged.  Non-v2 (legacy) mode keeps the row echo.

### 2.3 Versioned refusal/adoption

- Journal format `xsa-range-fragment-v3` -> **`xsa-range-fragment-v4`** with a
  new `tail_contract: "xsa-range-tail-v2"` field.  v1/v2/v3 journals are
  refused as incompatible by name; a missing/changed `tail_contract` is
  refused by name.
- Resume verifies each journaled tail's `XSAFRGT2` magic in addition to its
  SHA-256/size; a legacy/incompatible tail is refused by name.
- `range-fold --map --text-len` refuses a v1 tail by name
  (`reason=tail_contract_not_v2`); legacy `range-fold` refuses a v2 tail by
  name (`reason=tail_contract_v2_requires_map`).
- Journal v3 workdir resume refusal verified directly:
  `range-fragment resume refused: journal format xsa-range-fragment-v3 is
  incompatible with xsa-range-fragment-v4; use a fresh work directory`.

## 3. Exact outputs and artifacts (paired before/after)

Exact pins unchanged: 100 MB `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
(91,598,584 B); 1 GB `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
(846,903,896 B).

- Trailer files are byte-identical (`cmp_rc=0`; same SHA above) at both scales:
  m15-once produces the same accumulator/member bytes as the repeated-m15
  fold.
- All per-range m20 payloads are byte-identical (16/16 at 100 MB, 142/142 at
  1 GB) between base tails and v2 tails.
- All per-range `chi` and `fragments/frag.G` files are byte-identical (0 diffs
  at both scales); Route build count 1, `expand_rows` and retained counts
  unchanged; all contexts `SIDEBAND_TIME` + `text_at_calls=0`; zero
  `rows.*`/`sideband.*`/`*.transport`/`*.runs` files.

Artifact deltas (`artifacts.tsv` per scale):

| scale | work total B | tail total B | repeat m15 B | tail frame B | m20 B | trailer/index/chi/frag |
|---|---:|---:|---:|---:|---:|---|
| 100 MB | 447,226,245 -> **446,631,743** (-594,502) | 13,202,704 -> **12,608,272** (-594,432) | 595,072 -> **0** | 384 -> 1,024 | 12,607,248 (same) | unchanged |
| 1 GB | 4,330,712,901 -> **4,277,972,823** (-52,740,078) | 153,965,696 -> **101,226,896** (-52,738,800) | 52,744,480 -> **0** | 3,408 -> 9,088 | 101,217,808 (same) | unchanged |

Work counts: journal writes 6/10 (5 JSON + 1/5 group-log batches) unchanged;
`group_hash_bytes` 100 MB 339,447,661 -> 338,853,229 and 1 GB 3,279,605,276 ->
3,226,766,476 (the exact tail delta); `fold` accumulator bytes/sha unchanged
(100 MB `a85437d4…`, 12,572,968 B; 1 GB `2fc7bf2d…`, 100,925,264 B).

## 4. Row-echo IPC removed

Planned discarded echo (`rp.rows * 12`) from the range plan:

| scale | rows (sum plan rows) | echo bytes | base `SIDEBAND_TIME write=` sum | new write sum |
|---|---:|---:|---:|---:|
| 100 MB | 100,000,504 | 1,200,006,048 | 0.923 s | **0.000 s** |
| 1 GB | 1,000,000,666 | 12,000,007,992 | 7.549 s | **0.000 s** |

At the 100 GB stocktake scale (100 B rows) this is ~1.2 TB of pipe IPC no
longer written or read (not re-run at 100 GB in this lane).

## 5. Measurements

Paired coordinator lines and GNU time (shared host, load varied; wall numbers
are indicative, artifact/work counts are deterministic):

| scale | metric | base | new | delta |
|---|---|---:|---:|---:|
| 100 MB g16 | coordinator total wall s | 20.933 | 20.854 | -0.079 |
| | helper session wall s | 17.955 | 17.860 | -0.095 |
| | fold wall s | 0.892 | 0.917 | +0.024 |
| | GNU time wall s (separate run) | 20.94 | 18.55 | -2.39 |
| | user+sys CPU s | 247.65 | 213.52 | -34.13 |
| | max RSS KiB | 2,967,856 | 2,980,532 | +12,676 |
| 1 GB g160 | coordinator total wall s | 106.010 | 101.433 | -4.578 |
| | helper session wall s | 85.412 | 81.026 | -4.386 |
| | fold wall s | 7.266 | 6.802 | -0.464 |
| | GNU time wall s | 106.01 | 101.43 | -4.58 |
| | user+sys CPU s | 3,707.30 | 3,354.23 | -353.07 |
| | max RSS KiB | 39,964,208 | 40,001,348 | +37,140 |

The 1 GB `fold` reads/encodes m15 once while retaining the same accumulator;
context CPU falls from dropping per-range m15 encoding and 12 B/row echo.
`maxrss` delta is noise within 0.1%.

## 6. Scale projection and remaining artifacts

The stocktake (`astra-stocktake/04_pile_disk_occupancy.md`) observed at 100 GB:
chi position fragments 193.483 GB, boundary fragments 66.807 GB, writer groups
54.651 GB (removed by W3, already in base), context tails 22.770 GB of which
~18.517 GB was repeated m15, carries/local summaries/logs 2.541 GB.  This lane
removes the repeated m15 term: 100 GB context tails become ~4.254 GB of m20
partials plus 64 B × 512 (~32 KiB) framing, saving about **18.517 GB** on disk
at 100 GB, and eliminates ~1.2 TB of discarded row-echo IPC.  Remaining disk
artifacts at 100 GB (not re-measured in this lane): chi 193.483 GB, boundary
fragments 66.807 GB, compact context tails ~4.254 GB, carries/local
summaries/logs 2.541 GB, plus assembly/view/postings terms.

## 7. Validation

- `cargo build --release --locked -p xsa` -> pass (`bundle=d6a738b9…`).
- `cargo test --release --locked -p xsa receipt_tests` -> 2 passed
  (`tests/cargo-test.log`).
- `range_fragment selftest /tmp/w5-selftest` -> `BOUNDARY_SELFTEST_PASS
  cases=2 fragments=237 open_ranges=231 zero_run_ranges=174 split_blocks=7
  max_ranges_per_block=18`.
- `python3 xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16
  --workers 16 --lanes 16 --timeout 300 --resume-timeout 180 --work
  /tmp/w5-new-100m --evidence …` -> PASS, exact pin, **40/40 refusal checks**
  (up from 28; added `journal-v3`, `journal-tail-contract-changed`,
  `journal-tail-contract-missing`, `group-tail-contract`, plus legacy/v2 fold
  contract CLI checks), validated resume rewrote no artifact (tails added to
  the before/after set), no spool files, 16/16 contexts `text_at_calls=0`.
  Legacy v1 tails built from the same m20 partials plus the single m15 block
  fold without `--map` to the byte-identical trailer; a v1 tail under `--map`
  and a v2 tail without `--map` are refused by name.  Same test at
  `--groups 64 --workers 64 --lanes 64` -> PASS, 40/40 refusals.
- `python3 xsa/tests/range_fragment_cancel.py xsa/target/release/xsa
  --timeout 180` -> PASS `killed_helper=645751 contexts_seen=4 writers_seen=4
  xsa_rc=1`.
- `python3 xsa/tests/build_pfp.py xsa/target/release/xsa` -> pass (tiny
  default/legacy builds, determinism, resume; asserts `tail_contract`,
  chi-only writer mode, no group, no spool).
- `python3 xsa/tests/build_pfp_sideband.py xsa/target/release/xsa
  --skip-resume` -> PASS (legacy K=4 shard route still exact, exercises the
  refactored `balanced_fold` v1 path).
- `python3 xsa/tests/range_native_journal.py xsa/target/release/xsa --groups 4
  --workers 8` -> PASS (legacy range-native route with v1 tails and legacy
  `range-fold` unchanged).
- 1 GB internal exact: g160 w64 L64 target=10000006 grant/cap 1 GiB -> exact
  `5aa10bac…`, 846,903,896 B, trailer byte-identical, 142/142 m20 payloads
  byte-identical, 142/142 contexts `text_at_calls=0`, no spool files.
- 100 MB timed exact build: exact `ee8d83b1…`, 91,598,584 B, 16/16 contexts
  `text_at_calls=0`, no spool files.

Evidence: `metrics.tsv`, `100m/`, `1g/`, `tests/`.

## 8. Scope / Lean / residual risks

- Files changed: `xsa/runtime/pfp/range_fragment.cpp`,
  `xsa/src/build_pfp.rs`, `xsa/src/build_pfp/m20.rs`,
  `xsa/src/range_fragment.rs`, `xsa/tests/range_fragment.py`,
  `xsa/tests/build_pfp.py`, `docs/range-fragment.md`, plus this receipt.
  No `xsa_finish.cpp`, `stream_finish.hpp`, public container or legacy writer
  change.
- Lean: no Lean formalization added — this lane is an exact wire/format and
  artifact reduction whose correctness is pinned by byte-identical m20
  payloads, trailer, chi/fragment artifacts and container pins, not a new
  algebraic identity; the dedicated Lean lane (33273619) owns grid algebra and
  chi first-touch formalization, so no duplicate Lean work was created.
- 100 GB was not re-run in this lane; the 18.517 GB saving is the exact
  repeated-m15 term measured in the stocktake, and the 1 GB paired run shows
  the same term removed byte-for-byte.
- `range-fold --map` re-encodes m15 once and hashes the document starts once;
  per-range contexts hash their loaded starts for the identity (129 MB at
  100 GB per range; 1.685 GB at Pile per range), a small bounded cost relative
  to context m20 work.
- Static `xsa/runtime/pfp` `integrate-full*` helper paths were updated to pass
  `--map`/`--text-len` (`codes.n - 1` = text length); they compile but were not
  exercised by a gate in this lane.
