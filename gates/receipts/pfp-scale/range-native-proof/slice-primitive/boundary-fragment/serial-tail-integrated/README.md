# Integrated W2+W3: chi-only writer with grouped journal v3

Base: main `cfcd46aa` (W3 chi-only per-range writer + W1 transducer prototype
merged) reconciled with W2 commit `40de1345` (parallel group hashing,
append-only group log, coordinator timers, oversize race fix).  Worktree only;
no push/merge; no Emender/Tier-2 or Architecture-B edits; public `xsa_finish`
and default build geometry unchanged.

## Schema decision

W2 and W3 both wrote `xsa-range-fragment-v2` with incompatible schemas: W3's v2
was a chi-only journal with a per-group JSON array and no `group` artifact;
W2's v2 used an append-only `groups.ndjson` and hashed five files including
`group`.  The integrated schema is a new journal format and keeps only the
real chi-only outputs:

- `journal.json` format `xsa-range-fragment-v3`, top-level
  `writer_mode: "chi-only"`, `group_log: {"path": ".../groups.ndjson",
  "format": "xsa-range-fragment-group-log-v1"}`, plan/Wires/trailer/index
  records, and a committed `groups: {"count", "sha256"}` summary.  There is no
  per-group array in the journal and no stale group-entry requirement.
- `groups.ndjson` is append-only; each line is `{"g", "digest", "record"}` with
  the line digest over the compact JSON record.  A record contains
  `writer_mode: "chi-only"`, the four real outputs (`fragment`, `chi`, `tail`,
  `chi_carry`) and `basis_plan_sha256` / `basis_wires_sha256`.  No `group`
  key is written and a record claiming one is refused.  Records are appended in
  batches of 32 ranges with one `write_all` + `sync_all` per batch.
- Resume refuses legacy `xsa-range-fragment-v1` and `xsa-range-fragment-v2`
  journals by name as incompatible (or any other format), and refuses a
  missing/changed journal or group `writer_mode` by name.  It reads and
  validates the group log (line digest, duplicate/out-of-range/empty/corrupt
  lines), checks the committed count/digest when the journal has one, then
  verifies all four files per group with at most 8 worker threads.  A corrupt,
  truncated, unrecorded or missing group log is refused by name (fail-closed,
  no automatic truncation or adoption).  Validated resume rewrites neither
  `journal.json` nor `groups.ndjson` (mtime and SHA unchanged).

Preserved from W3: private exact chi-only writer child (`--from-rows ...
--chi-only` under `XSA_PFP_FRAGMENT_WRITER=1`), no local m1/m11/m12/m13 or
`group` container, real outputs `fragment`/`chi`/`tail`/`chi_carry`, no public
`xsa_finish` default changes.  Preserved from W2: per-lane oversize accounting
with the post-join `oversize_count == oversize_ids.size()` assertion; bounded
parallel group hashing/verification; one append+fsync per 32-range batch instead
of a full JSON journal rewrite per group; coordinator timers/counters and the
`--range-native-quiet` gate.

## Changed files

- `xsa/runtime/pfp/range_fragment.cpp` — W2 oversize lane accounting race fix.
- `xsa/src/range_fragment.rs` — v3 journal, append-only group log, bounded
  parallel hash/verify, coordinator timers, W3 chi-only record/mode checks.
- `xsa/tests/range_fragment.py` — combined W3/W2 refusal, log, version, resume
  and coordinator-counter checks (36 named refusals).
- `docs/range-fragment.md` — integrated journal/group-log schema and tests.
- `gates/receipts/.../serial-tail-integrated/` — this receipt and evidence.

## Validation

Build (release, locked; includes the bundled native stages):

```text
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa  -> RC=0
xsa/target/release/xsa sha256=3c5d90d84a7f0637a07cf78f069ee6117807aec8c2787934ee8b299eb4eb0bca bytes=69582112
```

Unit tests:

```text
cargo test --release --locked --manifest-path xsa/Cargo.toml -p xsa receipt_tests
2 passed; 0 failed; 136 filtered out
```

100 MB exact (W3 pin `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`,
91,598,584 B), 36 named refusal checks, validated resume read-only:

```text
python3 xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16 --workers 16 --lanes 16 --timeout 600 --resume-timeout 180 --work /mnt/nvme1n1/erikg/w-integrated-rf-g16 --evidence ...
PASS range-fragment journal: exact=ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c groups=16 refusals=plan/Wires/groups/chi/writer-mode/journal/group-log

python3 xsa/tests/range_fragment.py xsa/target/release/xsa --groups 64 --workers 64 --lanes 64 --timeout 900 --resume-timeout 180 --work /mnt/nvme1n1/erikg/w-integrated-rf-g64 --evidence ...
PASS range-fragment journal: exact=ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c groups=64 refusals=plan/Wires/groups/chi/writer-mode/journal/group-log
```

Both summaries contain 36 checks, all `refused=true`:
`plan-{corrupt,truncated,trailing,missing}`, `wires-{0,mid,last}-{corrupt,truncated,missing}`,
`carry-*/fullcarry-*-corrupt`, `ranges-corrupt`, `group-fragment-{corrupt,missing}`,
`group-chi-corrupt`, `journal-writer-mode-{changed,missing}`, `writer-mode-changed`,
`trailer-{corrupt,truncated,missing}`, `index-{corrupt,missing}`, `journal-truncated`,
`journal-v1`, `journal-v2`, and `groups-log-{corrupt,truncated,unrecorded,missing}`.
Validated resume reports `RANGE_FRAG_ADOPT index` and zero journal/log writes.

1 GB internal exact (`g160 w64 L64 target=10000006 grant=1GiB cap=1GiB`,
clamped plan 142 ranges), pin `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`,
846,903,896 B:

```text
RANGE_FRAG_DONE index=.../range-fragment/index bytes=846903896 sha256=5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b ranges=142 plan_sha256=f6c0f3bace88f575d7d7b2b48048a2242ec7a4edf6f035a970ccdd910085abc2
```

142/142 range contexts `SIDEBAND_TIME` + `text_at_calls=0`; one
`RANGE_FRAG_ROUTE_BUILD builds=1`; zero `group` files; zero
rows/sideband/transport/runs files.  Journal `format=xsa-range-fragment-v3`,
`writer_mode=chi-only`, committed `groups={count:142, sha256:5918ec00...}`.

Other gates:

```text
python3 xsa/tests/build_pfp.py xsa/target/release/xsa
build --pfp: query, document boundaries, deterministic bytes, error cleanup and resume adoption passed

python3 xsa/tests/range_fragment_cancel.py xsa/target/release/xsa --timeout 180
{"result":"pass","killed_helper":609948,"contexts_seen":4,"writers_seen":4,"xsa_rc":1}

<bundled>/range_fragment selftest /tmp/integrated-selftest
BOUNDARY_SELFTEST_PASS cases=2 fragments=237 open_ranges=231 zero_run_ranges=174 split_blocks=7 max_ranges_per_block=18

chi_transducer_test (W1 oracle)
CHI_TRANSDUCER_ORACLE_PASS cases=2551197 failures=0 summary_bytes=10864 summary_words=1358 max_deferred=29 deferred_total=4525033 cases_incoming=1906995 cases_candidate=913762 cases_code0=1889784
default bundled xsa_finish (no shadow macro): CHI_TRANSDUCER_SHADOW absent
```

## Coordinator counters (measured; shared host)

Fresh runs, `--range-native-quiet` unset.  The 100 MB and 1 GB runs are single
runs in this lane (no paired baseline rerun); timings are indicative, the
deterministic pins, file counts, journal counts and refusals are the primary
result.  No 100 GB timing was run or claimed here.

| run | total wall s | helper exit s | group hash wall s | hash workers / batches / files / bytes | journal writes (JSON + log) / bytes | fold / assemble / hash s | post-helper tail s |
|---|---:|---:|---:|---|---:|---|---:|
| 100 MB g16 | 19.642702 | 17.119372 | 0.040699 | 8 / 1 / 64 / 339,447,661 | 6 (5 + 1) / 70,986 | 0.904146 / 1.485697 / 0.078331 | 2.523330 |
| 100 MB g64 | 10.122355 | 7.922856 | 0.045213 | 8 / 2 / 256 / 350,896,164 | 7 (5 + 2) / 244,737 | 0.940026 / 1.101432 / 0.096661 | 2.199499 |
| 1 GB g160 | 107.777845 | 90.441372 | 0.358898 | 8 / 5 / 568 / 3,279,605,276 | 10 (5 + 5) / 524,942 | 7.719616 / 8.458790 / 0.718444 | 17.336472 |

Validated 100 MB g16 resume: `journal_writes=0 journal_bytes=0`, `group_verify_wall_s=0.039272`,
`total_wall_s=0.541853`, no mtime or SHA change on artifacts, `journal.json` or
`groups.ndjson`.

## Remaining risks

- v1/v2 journals are intentionally incompatible (refused by name); resuming an
  in-flight pre-integration work directory requires a fresh work directory or
  explicit operator reset.
- `groups.ndjson` append is not transactional: a process killed mid-append can
  leave a partial final line, which resume refuses by name (fail-closed, no
  automatic truncation).
- Group hashing still starts after the helper exits; producer/coordinator
  overlap remains future work, and the worker cap is fixed at 8.
- The 1 GB run is a single measurement on a shared host; no paired old/new or
  100 GB timing is claimed in this lane.
- The W1 shadow-driver (`CHI_TRANSDUCER_SHADOW`) compile/run and
  chi-transducer production integration were not re-run here (out of scope);
  the W1 oracle test and default non-shadow `xsa_finish` bundle check passed.
