# Opt-in typed byte naming

`xsa build --pfp RAW --docs-map MAP --naming=typed` runs the promoted,
manifest-covered `typed_tape`. The default stays `pfp_parse`. Only positional
RAW is opted in: `--agc`, `--input` (including the raw alias), `--dataset` and
`--vocab=buckets` are refused by name. A canonical dataset's `corpus.bin` *is*
a byte stream, but the dataset adapter is not enabled for this option. No
external prototype, Python driver, or stand-in for `pfp_parse` is needed.

## Handoff and recovery

Scan hashes RAW and counts the 256-bin histogram as it emits the overlapping
finite words. **One RAW scan for fresh byte naming**, not for the entire
builder: rows/finish still have their usual dependencies. `name` produces the
ordered typed stream and `phrases.ref`; `tape` restores occurrence order;
`types` filters heads; the typed vocab projection writes the absolute offsets
and payload. No shipped vocab writer is invoked. The `parse` receipt owns all
four synced columns, including the already-produced vocab. After rank the
`vocab` receipt names the ordinary RAW/tape/refs dependencies and K; both
receipts bind `naming=typed` and the executable SHA. A valid parse proves
vocab even across an interrupted lift before a separate vocab receipt exists.
A missing or changed receipted file fails closed. Changing ownership to/from
typed requires fresh scratch or deliberate `--no-resume`, not opportunistic
reuse. Partial private radix passes are not restart boundaries.

## Admission (bytes)

Scratch and RAM are independent. `--typed-scratch` is a logical grant on the
filesystem holding `-T`; it defaults to `max(65536,2N)` and cannot enlarge the
ordinary scheduler. Before each typed admission the journal records the terms,
grant/source, headroom, file-block size and `statvfs` free bytes/inodes. Free
space is measured, not reserved against other writers. Before rank/rows work
(including a partial resume), price the parked vocab **in addition to** the
complete ordinary logical budget. Do not treat that budget as an OS quota on
the existing finish, shard or scanner routes.

* `S = 29 + N + 23M` for M occurrences. Admit scan with `M <= N` before
  reading any bytes: `24N+29+2048+64` plus file allowance. Then derive exact
  M from the checked scan size without reopening RAW. Use `K <= M` and
  representative payload `<= D = N+8(M-1)` until heads are available.
* For `name`, price scan, named output, **two** private generations of
  located records (`S+8M` each), **two** job manifests (`40M` each) and
  `24M` refs. For `tape`, price `S+32M+8×16M` (all eight u64 digit levels);
  for `types`, `2S+32M`; for vocab, `S+32M+(D+4M)+(D+8(M+1))`.
  Take the maximum of these and `ordinary_budget+D+8(M+1)`; add 2048 for
  the histogram. Deliberately pessimistic: not a sampled high-water mark.
* Add two file blocks per potentially live file (partial data block and
  metadata allowance): 12 at scan, `32+min(2M,32768)` at projection. The
  native tool **enforces** 32,768 concurrent on-disk segment paths (not open
  descriptors): account on creation and retirement, even after closing the
  writer; refuse before creating 32,769. It reports high-water and refused
  count. `RLIMIT_NOFILE` must independently cover 288 descriptors for fanout,
  ancestors and headroom. No cap on occurrence count is implied by either.
* One 16 MiB sort leaf/tile, `5×min(N,UINT32_MAX)` for two growing long words
  and an old allocation, plus 32 MiB fixed headroom; compare with the typed
  memory grant (at most 32 GiB). This worst-case bound needs no speculative
  phrase-length distribution. Native typed processes enforce the smaller of the granted RAM,
  the prototype's 32 GiB VM ceiling and the inherited address-space limit. The v1 phrase length limit
  remains in force. A tight grant can legitimately refuse a corpus which
  would have fit in hindsight.

## Reproduce

Start a shell with `taskset -c 42-43 bash`. Product builds use `-j 2` because
the shipped builder rejects four workers on a two-CPU affinity. Cargo and its
native build use at most four jobs. Run these serially from the worktree:

```sh
set -eu
export BUILD_JOBS=4
cargo build --release --offline --locked -j 4 --manifest-path xsa/Cargo.toml
B=$PWD/xsa/target/release/xsa
src=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs
D=$(mktemp -d)
python3 -B xsa/tests/build_pfp_typed_100m.py "$B" "$src" "$D/real"
python3 -B xsa/tests/build_pfp_typed.py "$B"
python3 -B xsa/tests/build_pfp_resume.py "$B" --naming=typed
python3 -B xsa/tests/build_pfp_resume.py "$B"
python3 -B xsa/tests/build_pfp.py "$B"
python3 -B xsa/tests/test_durable_piece.py
python3 -B xsa/tests/build_agc.py "$B"
```

The real gate uses the complete RAW and original map for the published pin in
`gates/receipts/pfp-scale/PINS.md`; the 100,000,000-byte prefix is a separately
named build, not that pin. Both sets of four columns are checked against the
[shipped oracle bindings](typed-tape-bridge-proof.json). Test-only hashing is
out of band. The recursive fixture compares two fresh container files directly;
the delimiter-path resume test removes the public link and checks adoption
without a second naming or vocab invocation.

**1 GB pending**. No larger fixture was tested, and no speedup is claimed.
