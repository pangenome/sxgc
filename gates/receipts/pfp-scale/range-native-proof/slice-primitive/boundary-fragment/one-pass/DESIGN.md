# One-expansion exactness: contract, measured result, and the parallel blocker

## Goal and honest scope

The requested next protocol is a range-local, prefix-free fragment that can be
emitted in one row expansion per range, followed by O(K) prefix composition
and parallel canonical concatenation.  This phase distinguishes two things:

1. **Exact one-expansion full containers are achievable when ranges form a
   sequential carry chain.**  `integrate-full-fused` fuses local Wires
   composition, fragment encoding, chi, and context into the same row
   expansion.  The carry for range g is the output of range g-1, so range g
   cannot start before range g-1 finishes.  This is one expansion, not
   parallel range execution, and is explicitly labeled
   `mode=fused-sequential-one-pass`.
2. **Exact one-expansion *parallel* full containers remain blocked by the chi
   state law.**  A local scan cannot produce a prefix-free exact chi fragment
   under the current `SweepImpl` semantics because witness selection depends
   on incoming sweep state.  The context trailer is already local and
   fold-composable.  m1/m12/m13 have a separate phase/candidate issue for a
   prefix-free protocol, described below.

No cold-chi experiment is part of the implementation.  Those hooks were
removed after measurement; the receipts in `DEAD_ENDS.md` preserve the
counterexamples.

## Implemented contract: fused sequential stream chain

For ranges in canonical order:

* the incoming compact carry is known from the preceding local Wires
  composition (cold only for range 0);
* one `scan_range_rows` expansion feeds, in this order per row:
  * the range-local `OpenScanSink` for Wires,
  * the global/carry-aware `FragEncoder`,
  * the chi writer tee, and
  * the context tee;
* at end of range, the Wires transition produces the next compact carry and
  full `GroupCarry`, which is the next range's input;
* no row or run spool exists.  The row stream is expanded exactly once per
  range, not once for Wires and again for fragments/chi/context.

The existing global fragment format is already exact for m1/m11/m12/m13 when
the carry is known.  Assembly and m5/m20/m15 composition are unchanged.  The
mid-run case uses the same open-boundary Wires algebra and exact full carry;
the chi writer receives the merged open-run state.

Required CLI (lane count forced to one):

```
boundary_lab integrate-full-fused RAW COLS MAP WORKERS GRANT CAP OUTDIR \
  RANGES PLAN_TARGET XSA_FINISH XSA [CANONICAL]
boundary_lab integrate-full-midrun-fused RAW COLS MAP WORKERS GRANT CAP \
  OUTDIR RANGES PLAN_TARGET MID_BOUNDARY XSA_FINISH XSA [CANONICAL]
```

The final log must contain `BOUNDARY_FUSED_PASS ... row_expansions_per_range=1`
and `mode=fused-sequential-one-pass`.  A lane-parallel run is a different,
two-expansion mode and is never reported as one-pass.

## Why exact parallel one-pass chi is blocked

`SweepImpl::advance` (`xsa/runtime/bit6/xsa_finish.cpp`, state near line
2487 and transition near line 2712) carries `rr_len[256]`, `rr_pos[256]`,
`rr_act[256]`, `m`, `p`, `p_sa_last`, and `previous_interior`.  Its witness
emissions depend on that incoming state and on prior runs.  Exact range-local
chi therefore needs either:

* the global carry before the row scan (the current two-pass parallel form),
  or
* a serial carry chain (the fused one-expansion form), or
* a new compact composable summary of the sweep transducer, or
* a row/run-state spool, which this phase forbids.

A cold local sweep is not an equivalent summary.  Measurement:

| local chi experiment | raw/union positions | m5 bytes | full identity |
|---|---:|---:|---|
| canonical | 29,716,347 | 13,679,143 | exact |
| cold, no local finish, K=4 | 29,716,339 | 13,679,141 | fails |
| cold + local finish, K=16 | 29,716,331 | 13,679,139 | fails |
| cold + local finish, K=64 | 29,716,272 | 13,679,124 | fails |
| cold + local finish, mid-run K=4 | 29,716,347 | 13,679,143 | **bytes differ despite equal length** |

The last case is the clearest counterexample: local finalization can produce
the right number of witnesses and the wrong members.  It is not a safe
replacement for carry.

## m11/m12/m13 phase issue for a future local section protocol

A prefix-free local section fragment cannot know global run index `k` or
global per-symbol occurrence `occ`.  This matters because production sampling
is phase-dependent:

* `StreamRunIndex::observe` (`xsa/runtime/bit6/stream_run_index.hpp`)
  samples m12 when `k % 1024 == 0`;
* m13 triggers when `occ[c] % 256 == 0` or `k - lastSample[c] >= 1024`;
* m11 samples every `2^sa_stride`-th global run, and the needed value is the
  run tail's text position, which is not present in m1's code/length stream.

Thus a local m11 record at a local grid is not rebasable to the global grid;
an exact prefix-free local fragment must carry a tail candidate for every
local run (or equivalent information) and let assembly select after the O(K)
run-prefix fold.  That is O(runs), not O(K), and is the next section-protocol
cost to evaluate.  For m12/m13, canonical code/length streams can be decoded
and globally re-sampled, avoiding per-run candidate records, but that decoder
is not yet implemented.  The fused exact path instead uses the sequential
carry chain, so it does not claim this local protocol.

## Assembly/concat status

The already committed `parallel/` receipts measure lane-parallel Wires and
fragment/chi/context execution (two expansions per range).  The fused mode
above measures one expansion with one range lane and records its serial tail.
These are complementary exact configurations, not a claim that the two-pass
mode has one expansion or that the one-pass mode is parallel.

Canonical block concatenation is still the serial assembler in
`assemble_sections`; a bounded streaming/parallel block encoder remains
follow-up work.  The exact full-container writer already streams final m1
payload/directory and invokes production parallel sorted-union for m5.

## Next concrete blocker

To make one expansion per range **and** range-parallel for the full container,
the missing object is a compact, composable exact local summary of the sweep
state transition and its witness output.  Without it, exact chi requires the
range's incoming global `GroupCarry`, which is only available after preceding
local Wires summaries.  The alternatives are a second row expansion, a
forbidden row/run spool, or the sequential fused chain implemented here.
Job-internal slicing remains independently unimplemented.
