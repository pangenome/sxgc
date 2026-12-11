# PFP restart qualification (100 MB ceiling)

## What `no_receipt` meant on `0a6c0838`

References here are to **that revision** of `xsa/src/build_pfp.rs`, not to a live build log.

| Evidence | Diagnosis |
| --- | --- |
| `:332–366,371–375` | **Bug.** The writer joined fields with tabs and lists with `;`, without quoting paths or parameter fields. The reader split on those delimiters, silently dropped invalid parameter pairs, and silently filtered out unparseable stage records. A legal `;` in the scratch path reproduces a visible `PFP_STAGE` line but no in-memory receipt. |
| `:382–405,433–436,546–552,567–575` | `no_receipt` meant exactly **no parsed record of that name in the journal opened for this invocation**. `last` searched backward by exact name; the only aliases were for the shards rename. It never renamed `vocab`. A different scratch parent/key (raw plus map path bytes), `--no-resume`, an older executable, or looking at a row appended **after** the logged decision can also account for an apparent discrepancy. Which occurred in an uninspected 100 GB attempt is unknown. |
| `:437–479,481–497` | **Conservative where checked; incomplete schema check.** It rehashed *recorded* inputs, except absent paths under scratch were assumed consumed. Every *recorded* output needed matching path, size and SHA. It checked the requested parameter subset (`shards` accepted the former `bands` key). It did **not** require the receipt to name the invocation's entire input/output set. Missing/renamed output, wrong digest and changed parameter had their own diagnostics; none produced `no_receipt`. |
| `:2661–2671,2720–2721,2842–2843,2867–2869,2871–2903` | **Not a vocab writer ordering/name bug.** Byte parse writes tape, references and histogram. Recursive ranking (including lifts) completes before vocab. A **later, separate native invocation** of `pfp_parse vocab` or `vocab-buckets` writes `columns/vocab`; only after success are raw/tape/refs hashes, `k` (and bucket writer if selected), and the table's hash and size journaled under `vocab`. `PFP_VOCAB` alone is a diagnostic, not that receipt. |
| `:1262–1281,1306–1320,1333–1344,1436,2943,2973–3002,3032–3045` | **Real gaps, not evidence the vocab was renamed.** Unjournaled recursive intermediates lived in temporary level directories. The keep list included `vocab` (`xsa/runtime/pfp/rows.cpp:533–534` also honored KEEP_COLUMNS). Scanner rows were removed before emit was receipted. The one-pass pipe has no row spool or durable container prefix. It was correct not to adopt unproved bytes; silently replaying large stages was not a restart guarantee. |

Thus a valid, matching vocab receipt already parsed from the **same snapshot** could not yield `no_receipt`, and top-level lifts could not follow vocab in this version's stage order. The delimiter failure is independently demonstrated; it is **not** an attribution of the production incident. `XSA_IDENTITY` identifies the executable used for each attempt; it does not authenticate receipt contents. Pairing that provenance with strict receipt decoding and validation makes this class of missing proof visible.

## Restart contract

- New receipt lines use a sixth `v2` column and percent-escape reserved field/list separators and `%`. Ordinary five-column receipts are still read literally (including literal `%`); malformed or torn stage records refuse with a journal location, without trying an older row. Reissuing checks the expected files and parameter values, as well as the hashes. A changed explicit implementation/split option describes a new invocation, not an adoption.
- `id-parse.L`, `leaf.L`, `lift.L` and child `rank.L` have stable names and file dependencies. Child workspaces may be retired **after** a covering rank receipt; a sealed top-level rank is sufficient without rewalking the tree. `parse`, `rank`, `vocab` and the container can all be adopted with different worker/memory grants. A grant governs the execution of any work still needed, not its identity.
- Scanner `rows` records the manifest and each spool before any scanner consumes them. A finisher can start from sealed rows. The completed `emit` binds those row hashes; its scratch spools can then retire. Sharded work keeps split, carry-dependent shard, trailer and container receipts (plus its fold ledger). These are completion boundaries, not resume positions inside a running native sort.
- Ordinary piped rows and emit (with or without consumers) form **one** durability unit. `PFP_BEGIN` precedes the pipeline; only the finished container receipt commits it. No partial stream is advertised as a reusable prefix. An unfinished pipeline refuses with `durable_container_prefix_missing`. Unreceipted partial stage outputs and corrupt or incomplete proofs similarly refuse. `--no-resume` is explicit permission to discard the keyed scratch and start over; no repair by overwriting the evidence. Deleting only the public hard link is safe: a validated scratch index is republished, not rebuilt.

## Qualification

`xsa/tests/build_pfp_resume.py BINARY` builds under a path containing a semicolon, quote and percent sign, deletes the public link, and checks the exact adoption footprint, lack of a second vocab invocation, and product SHA equality. On `0a6c0838` the second build ran vocab (`reason=no_receipt`) and failed that assertion. The test also checks an unreadable last receipt, an omitted vocab input, an unmatched fused begin, and an actual recursive restart stopped before the outer lift. `xsa/tests/range_finish.py BINARY` separately tests a scanner finisher restart from sealed rows versus refusal of uncommitted row spools.

100 MB raw+map: `real-v10-map100-S4bZm0/inputs/{raw,map}`, `-j 4 -m 2G --consumers 4`, CPUs 48–51. The fresh and link-deleted reissue must both give **91,598,584 bytes**, SHA-256 `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` ([pin](PINS.md)). No larger corpus was used.

**Checked:** clean code commit `c7ae4d4c2065b67577c87bfc23cc0e94898c5ee1`, `XSA_IDENTITY source_sha256=fdd34ee1ffba5cd9ca5fa792c377e8f8cb0150478fe9af9d752a64e34b074ca7`. Both independent `sha256sum -c` checks passed. Reissue reported:

```
RESUME_ADOPT stage=parse outputs=3 bytes=89913504
RESUME_ADOPT stage=rank outputs=1 bytes=25364248
RESUME_ADOPT stage=vocab outputs=1 bytes=138465988
RESUME_ADOPT stage=emit outputs=1 bytes=91598584
RESUME_UNIT stage=emit unit=rows+emit
```

Release build and single Rust codec test used offline locked Cargo `-j 4`, `BUILD_JOBS=4`. The codec test and Python `build_pfp_resume.py`, `build_pfp.py`, `test_durable_piece.py` (5/5, no argv), `build_agc.py`, `range_finish.py` and `dataset_lane.py` passed on CPUs 48–51. No 100 GB scratch or process was inspected.
