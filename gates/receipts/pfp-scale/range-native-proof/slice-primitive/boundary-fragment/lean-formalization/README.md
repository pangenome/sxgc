# Descriptor grid and first-touch χ — Lean receipt

Base `91d254c43e50c4ab66bc1b243f0abe3c337912ee`. Two additional Lake targets;
no production changes. Lean 4.37.1, core only (`PfpGridAlgebra` imports the
existing `PfpRunConcat`). Reproduce from `lean/`:

```sh
lake clean
lake build PfpGridAlgebra ChiFirstTouch
lake env lean PfpGridAlgebra.lean
lake env lean ChiFirstTouch.lean
```

[Clean build](build.log): `Build completed successfully (12 jobs).`
[Direct `#print axioms` output](axioms.log): all 41 new theorems (23 + 18).
Seven use no axioms, twelve use only `propext`, one uses `propext, Quot.sound`,
and 21 (including the main results in both modules) use `propext,
Classical.choice, Quot.sound`. No other axioms, proof holes or Mathlib.

## `PfpGridAlgebra` — [grid memo §3](../astra-stocktake/05_m11_one_expansion_memo.md)

* Input: finite ordered lists of `Nat` symbols in one domain. `Grid` is the
  image of `project` (empty or `(N,R,f,l,F,L)` from actual maximal runs),
  not arbitrary inconsistent tuples. `join_runs`, `join_edges`,
  `project_append` and `grid_append` verify the field formulas against
  row concatenation. `empty_concat`, `concat_empty`, `concat_assoc` establish
  the monoid laws. The combining operation reads only the summaries.
* `closed_next`, `closed_last`: `C = R - [last = next.first]` for adjacent
  nonempty ranges; subtract nothing at EOF. Empty ranges own nothing and
  are skipped when looking for the next symbol. `base` sums **closed**
  counts before a range, including its incoming seam in the preceding count.
  `ends_split`, `sum_closed`, `ownership_partition` and `local_closed_end`
  show that the assigned intervals enumerate exactly the global run numbers
  in order, and that local `j < C` has the same exclusive row end as global
  `base + j`. No second deduction for an incoming continued run.
* `sample_iff`, `sampled_end`, `stride_partition`: select precisely those
  local closures with `(base + j) % S = 0`, including global run zero. The
  list agrees with filtering the global grid. Applies to every positive
  stride (in particular `2^sa_stride`; Lean's `%` is total). `continued_demo`
  checks a run across three ranges with counts `[1,0,3]`.

## `ChiFirstTouch` — [first-touch memo](../astra-stocktake/02_chi_multiset_transducer_theory.md)

* Input per column: arbitrary `Int` threshold, active bit and `Nat` position
  (including inactive stale values), and a finite **fixed** sequence of
  clamp-only events or clamp/raise events with `a ≤ b` and already mapped
  witness `w`. Comparisons are strict. `zero_reset`, `zero_never_emits`:
  zero clamps without emitting or clearing; it can still be raised.
* `clamp_pair`, `first_touch`, `track_correct`, `resolve_prepend`, `sweep_eq`:
  collapse the prefix to its minimum, synchronize threshold at first touch,
  then follow the selected payload until emitted, overwritten, or still live.
  `build` separates ordinary output from a fixed-field summary. `resolve`
  needs only that summary, the column and incoming state. `deferred_bound`:
  at most two deferred witnesses per column per fixed segment, excluding
  separate seam/finish processing. `first_touch_correct` preserves exact
  outgoing state and raw multiplicities (`List.Perm`), **not** chronology.
* `sweep_append`, `segments_correct`, `finish_correct`, `columns_correct`:
  compose any finite segmentation; clamp to `-1` once at the end. Pooling
  any finite list of columns (e.g. `List.range 256`) preserves multiplicity
  and pointwise final states. `m3_cold_ne_hot` checks the M3 projection
  (cold 3 vs carried 5 including the extra seam), `zero_retains_payload`
  checks reset and finish, `duplicate_zero_witness` checks two equal zero
  witnesses and reordered output.

**Boundary.** No proof of descriptor/SA realization, row-to-SA lookup, LCP
interiors, open-run reconstruction, cyclic mapping, or extraction of change
events from runs. Evaluate any carry-dependent seam/reset first or supply
its correct fixed projection. The χ state here excludes cross-run metadata
and heap layout. No refinement to C++, resource/word-width bound, ordered
witness file, encoding or container-byte claim follows from these lemmas.
