# W3: private chi-only per-range writer

Base: main `6f1fb754` (M5 merged; default range-native route active). Worktree
only; no push/merge; no Emender/Tier-2 or Architecture-B token_view edit.

## What changed

The range-native helper's per-range writer child now runs the private exact
chi-only path (`xsa_finish --from-rows ... --chi-only` under
`XSA_PFP_FRAGMENT_WRITER=1`).  It keeps the production `RunScanner`/`SweepImpl`,
carry-in/out, continued/fresh closure, final `finish()`, row/histogram checks,
`XSA_PFP_FRAGMENT_WRITER` group state and chi witness fragment (`WitnessBitmap::
SPARSE_FILE` raw u64 positions).  It does **not** construct the local
m1/m11/m12/m13 members or the local `group` container:

- `RangeEmitSession`/`emit_range_one` pass an empty container path and
  `--chi-only`; no `full/range.G/group` is created or journaled.
- `Blocks` gained a private chi-only construction that keeps the exact carry and
  histogram sampling state (`StreamRunIndex::observe_carry_only` is the same
  sample-stamp/row/cum/occ arithmetic without m12/m13 directories), skips m1
  codebook/block encoding, m11 sample collection, m12/m13 directories and
  `ContainerOut` appends.
- `--chi-only` is private: `finish_row_stream` requires
  `XSA_PFP_FRAGMENT_WRITER=1` and an empty output path, refuses non-group or
  multi-consumer use, and prints
  `XSA_FINISH_WRITER_MODE mode=chi-only container=0 m1=0 m11=0 m12=0 m13=0 chi=1`.
  The public/legacy `xsa_finish --from-rows` full writer path, its sideband
  path and `--from-rows` without `--chi-only` are unchanged.
- The journal is `xsa-range-fragment-v2` and records `writer_mode: "chi-only"`
  at the journal and in every group record.  Group records verify only
  `fragment`, `chi`, `tail` and `chi_carry`; no `group` entry exists.  Resume
  refuses a missing/changed journal or group `writer_mode` by name (and refuses
  a journal/group that claims a `group` artifact) instead of ignoring missing
  group files.  The helper `run` adoption check names the same real outputs.
- Tests were not weakened: 28 refusal checks remain (`group-corrupt`/
  `group-missing` were replaced by a real-output `group-chi-corrupt` check and
  a `writer-mode-changed` refusal; the test also asserts no `group` file and
  journal `writer_mode: chi-only`), and `build_pfp.py` additionally asserts the
  chi-only writer marker, journal mode and absence of a group artifact.

## Exact pins

| scale | SHA-256 | bytes | evidence |
|---|---|---:|---|
| 100 MB | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` | 91,598,584 | `range-fragment.py` g16 (28 refusals, validated resume) and g64 (28 refusals); full no-flag default |
| 1 GB | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` | 846,903,896 | internal g160 w64 L64 exact; paired base/new |

Final container bytes are unchanged: paired 100 MB and 1 GB runs are
byte-identical to baseline, and every per-range `writer-carry`, `chi`, `tail`
and `fragment` artifact is byte-identical (0 diffs / 142 groups at 1 GB; 0
diffs / 16 groups at 100 MB).  The only removed artifact is `group`; the `chi`
witness raw counts and `duplicates=0` union checks are unchanged
(1 GB: `raw=distinct=283,296,927`, `duplicates=0` in assembly).

## Measurements (paired on the shared host; load varied)

| scale / geometry | metric | base `6f1fb754` | chi-only | change |
|---|---|---:|---:|---:|
| 100 MB g16 w16 L16 target 1M | wall s | 21.26 | 20.97 | -0.29 s (-1.4%) |
| | CPU (user+sys) s | 247.23 | 248.20 | +0.97 s (noise) |
| | max RSS KiB | 2,952,568 | 2,952,476 | -92 KiB |
| | writer `group` bytes | 71,342,720 | **0** | **-71,342,720 B (-100%)** |
| | writer `add` sum over 16 children, s | 2.698 | 1.892 | -0.806 s (-29.9%) |
| | writer post-row `tail` sum, s | 0.162 | 0.005 | -0.157 s (-96.9%) |
| 1 GB g160 w64 L64 target 10M | wall s | 111.71 | 104.21 | -7.50 s (-6.7%) |
| | CPU (user+sys) s | 3,546.58 | 3,525.68 | -20.90 s (-0.6%) |
| | max RSS KiB | 40,022,272 | 39,985,124 | -37,148 KiB (-0.09%) |
| | writer `group` bytes | 661,593,544 | **0** | **-661,593,544 B (-100%)** |
| | writer `add` sum over 142 children, s | 27.123 | 17.042 | -10.081 s (-37.2%) |
| | writer post-row `tail` sum, s | 1.647 | 0.145 | -1.502 s (-91.2%) |

The wall/RSS deltas are indicative on this shared host (load ~20-30 in the
background) and are not a scaling claim; the deterministic artifact and work
counts are the primary result.  The stocktake's observed 100 GB writer group
total was 54.651 GB; the same removal eliminates that artifact at 100 GB (not
re-run in this lane).  The 1 GB writer `group` removal is exactly
661,593,544 B; the paired 1 GB run also shows no `group` file in the work tree.

## Validation run

- `cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa` -> pass.
- `cargo test --release --locked --manifest-path xsa/Cargo.toml -p xsa receipt_tests` -> 2 passed.
- `range_fragment selftest /tmp/w3-selftest` (bundle helper) -> `BOUNDARY_SELFTEST_PASS cases=2 ...`.
- `python3 xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16 --workers 16 --lanes 16 --timeout 300 --resume-timeout 180 --work /tmp/w3-rf-100m --evidence ...` -> pass, exact 100 MB pin, 28/28 refusals, validated resume rewrote nothing, no spool files.  Same at `--groups 64 --workers 64 --lanes 64` -> pass, 28/28 refusals.
- `python3 xsa/tests/range_fragment_cancel.py xsa/target/release/xsa --timeout 180` -> `result=pass killed_helper=565980 contexts_seen=4 writers_seen=4 xsa_rc=1`.
- `python3 xsa/tests/build_pfp.py xsa/target/release/xsa` -> pass (including legacy `XSA_BUILD_RANGE_FRAGMENTS=0` exact identity and new chi-only assertions).
- 1 GB internal exact: `g160 w64 L64 target=10000006 grant=1GiB cap=1GiB` -> exact `5aa10bac...`, 846,903,896 B; all 142 contexts `SIDEBAND_TIME` + `text_at_calls=0`; one Route build; no spool files.
- 100 MB no-flag default: exact `ee8d83b1...`, 91,598,584 B; 16/16 contexts `text_at_calls=0`; one Route build; no group file; no spool files.
- Manual refusal checks: top-level `writer_mode: full` refused
  `journal writer_mode full != chi-only`; legacy `xsa-range-fragment-v1`
  journal refused `journal format (expected xsa-range-fragment-v2, writer_mode
  chi-only)`; restored v2 journal adopted all 16 groups and index.

## Remaining disk artifacts for the next lanes (new 1 GB / 100 MB; prior 100 GB)

At 1 GB (142 ranges; new journal, index included in work total 4,330,728,509 B):

| artifact | bytes | note |
|---|---:|---|
| `full/range.*/chi` (raw u64 witnesses) | 2,266,375,416 | unchanged; next candidate compressed chi/EF |
| `fragments/frag.*` (canonical m1/m11/m12/m13) | 811,483,124 | unchanged; M2 assembly stream |
| `full/range.*/tail` (context m20/m15 per range) | 153,965,696 | repeated m15 map remains |
| `full/range.*/chi-carry` | 47,781,040 | journaled carry (plus duplicate `carries/full.*` 47,781,040 B) |
| `full/range.*/writer-carry` | 48,452,816 | private carry-out; not journaled |
| `wires/local.*` | 53,035,424 | local Wires summaries |
| `trailer` | 53,306,768 | balanced fold |
| `index` | 846,903,896 | final product |
| `full/range.*/group` | **0** | removed by this lane |

At 100 MB (16 ranges): chi 237,730,776; fragments 87,713,957; tails 13,202,704;
chi-carry 800,224; writer-carry 876,480; local Wires 7,586,544; trailer
6,717,488; index 91,598,584; group **0**.

At 100 GB the previous live stocktake (`astra-stocktake/04_pile_disk_occupancy.md`)
recorded chi 193.483 GB, boundary fragments 66.807 GB, context tails 22.770 GB,
carries/local summaries/logs 2.541 GB and writer groups 54.651 GB.  This lane
removes the writer-group term; chi/fragment/tail/m15/wire/carry terms remain
for the following lanes.

## Scope

Only the range-native helper's private writer path, journal mode/records, its
tests and `docs/range-fragment.md` changed.  No final container bytes, public
`xsa_finish` defaults, legacy full writer path, Emender/Tier-2 oracle or
Architecture-B token_view file changed.
