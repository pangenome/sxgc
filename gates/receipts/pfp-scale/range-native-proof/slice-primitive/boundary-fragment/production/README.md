# Boundary-fragment production integration (private `xsa build` path)

This receipt records the compiled integration of the boundary-fragment range
executor into the one `xsa build` path.  It is private/opt-in
(`--range-native-fragments` on the existing `--range-native-internal` entry;
`docs/range-fragment.md`).

## 1 GB exact production-path gate

Command (fresh work dir, optimized helper binary built at source commit; all
outputs exact):

```
xsa build --pfp /tmp/raw1g --docs-map .../in/map \
  --range-native-internal /tmp/cols1g --range-native-work WORK \
  --range-native-fragments --range-native-groups 64 --range-native-workers 8 \
  --range-native-expand-lanes 16 --range-native-target 10000000 \
  --range-native-grant 1G --range-native-cap 1G \
  --expected-sha 5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b \
  --expected-size 846903896
```

- Result: `rc=0`, `RANGE_FRAG_DONE`, external `cmp_rc=0`; size 846,903,896 B,
  SHA `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`.
- Wrapper wall: **6:23.41** (384 s); max RSS **20,634,924 KiB**.
- Stage walls: plan 47.727 s; Wires+carries 125.395 s; range fragments/chi/
  context 171.512 s; final assembly 23.069 s.
- 64/64 context tails use `XSA_M20_LOOKUPS=sideband` with
  `text_at_calls=0` (the sideband travels through a bounded pipe; no
  `sideband.*` file).  64 ranges / 142 Route jobs / 368,036,627 runs;
  55 fresh + 8 open boundaries; all 63 carry fields matched production.
- No `rows.*`, `sideband.*`, `*.transport`, or `*.runs` files; external
  `cmp_rc=0` against the canonical 1 GB container.

## One-command normal `xsa build --pfp` integration

Fresh scratch, no explicit columns mode:

```
XSA_BUILD_RANGE_FRAGMENTS=1 XSA_RANGE_FRAGMENT_GROUPS=16 \
XSA_RANGE_FRAGMENT_LANES=16 XSA_RANGE_FRAGMENT_TARGET=1000000 \
XSA_RANGE_FRAGMENT_GRANT=1073741824 \
xsa build --pfp /tmp/raw100 --docs-map MAP -T SCRATCH -o INDEX
```

The normal front parse/rank/vocab stages run, then the internal range executor
runs directly and publishes the canonical 100 MB container:
`sha256=ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`,
91,598,584 B, `cmp_rc=0`.  The scratch tree contains no `rows.*` files.  This
was run with the final build from the worktree source without
`--allow-stale-source`.

## Tests

- `xsa/tests/range_fragment.py` — fresh exact 100 MB build (K=16, 16 lanes,
  one-command scratch) plus corruption, truncation, missing-artifact and
  validated-adoption refusals for plan, Wires, compact/full carries, ranges,
  fragments, groups, trailer, index, and journal.  Evidence in
  `test-evidence/`.
- `xsa/tests/range_fragment_cancel.py` — killing the `range_fragment` helper
  terminates `xsa` and reaps every context/writer descendant
  (`cancel-evidence.json`).
- `xsa/tests/range_fragment.py` also asserts every per-range context log has
  `SIDEBAND_TIME` and `text_at_calls=0`.

## Scope notes

- The compiler helper remains an internal bundle stage; no second public
  command.  Normal `xsa build --pfp` can opt into this executor with
  `XSA_BUILD_RANGE_FRAGMENTS=1` (front parse/rank/vocab internal; groups/lanes/
  target via `XSA_RANGE_FRAGMENT_*`), while explicit column mode above remains
  available for isolated gates.
- The run recorded in `1g.*` was made with the production helper before the
  final dead-code/log cleanup build; the final source revalidated the 100 MB
  exact and journal/cancellation suites.  The 10 GB exact production receipt
  is in `../production-10g/` (SHA `5f133df3...`, 46:30 wall, 159 GiB RSS;
  includes the 1 GiB planner-capacity cliff finding).
