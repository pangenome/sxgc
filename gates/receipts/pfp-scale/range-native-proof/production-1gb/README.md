# Compiled `xsa range-native` 1 GB proof

This directory is the production-mode companion to `../1gb-64/`. It was run
with the compiled xsa command, not the Python lab driver:

```
xsa/target/release/xsa range-native run \
  --raw /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw \
  --map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map \
  --columns /tmp/cols1g --work /tmp/rnprod-1g \
  --groups 64 --workers 8 --grant 4294967296 --cap 4294967296 \
  --stage-concurrency 16 \
  --expected-sha 5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b \
  --expected-size 846903896
```

## Result

* exact container `846,903,896` B,
  `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`;
* `cmp` matches the pre-existing canonical
  `/tmp/main-direct-rs-1g.BUJ3sK/index` and the lab's `/tmp/rn1g-work/index`;
* plan, all 64 Wires, and all 63 carries are byte-identical to the lab proof;
* 64 groups completed with 16 concurrent Wires and 16 concurrent final
  pipelines, balanced fold, and exact assembly;
* compact plan 52,632 B / 278 jobs / 64 groups / 278 segments
  (`de1121d41da054da242630a90d739a6a1e0dac8d030c9276b80803ca2b3e918d`);
* plan bytes scan 1,000,000,665 rows; Wires logical rows 1,000,000,666 but
  1,260,552,953 job rows expanded (260,552,287 boundary re-expansions);
  final generators emit 1,000,000,666 rows exactly once into bounded pipes;
* no `rows.*`, `sideband.*`, `*.transport`, `*.runs`, or disguised
  row-equivalent spool is present in `files.tsv`;
* overall wall 21:42.06, CPU user+sys 70,318.82 s, monitor-reported maximum
  RSS 29,150,008 KiB, 5,400% average CPU occupancy;
* aggregate GNU-time block I/O: 52,624 input units (26,943,488 B) and
  207,001,384 output units (105,984,708,608 B), where each unit is 512 bytes.
  As in the lab proof these counters include transient routing scratch and do
  not measure logical row bytes or cold mmap fault traffic.

Treat timing as a busy shared-machine measurement; `../1gb-64/README.md` has
the per-stage CPU/RSS/I/O breakdown and scaling warning.

The production journal is included (`journal.json`) along with every Wire and
carry. `cmp.txt` is the byte-comparison receipt. Per-group execution logs are
under `range-*/`; full container fragments remain in `/tmp/rnprod-1g`.

`../production-tests-1gb/` reruns the same exact journal suite against this
64-group work: plan corrupt/truncated/trailing/missing, Wires
corrupt/truncated/missing at groups 0/32/63, group corrupt/missing, and
truncated journal. Every case is refused by name. The positive control then
adopts the validated index without rerunning any producer stage.

This is still the private mode. Parse/vocab construction and top-level
`xsa build --pfp` integration remain separate; direct raw context lookups and
the bounded-route scratch issue are documented in `../production-mode.md`.
