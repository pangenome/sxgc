# The recursion, formalized: `lean/PfpLift.lean`, `lean/PfpLevels.lean`, `lean/PfpEnd.lean`

Status: **proved in Lean 4.36, core only, no Mathlib, no `sorry`, no new axioms.**
Check with `cd lean && lake build PfpLift PfpLevels PfpEnd` (the `#print axioms` lines report at
most `propext` / `Quot.sound`).

**Gap register, as of this file.** Two of the seven recursion gaps named below are now closed for
the parts that are formal; the rest are still gaps and are listed in
[What is STILL not formalized](#what-is-still-not-formalized).

| gap | state |
|---|---|
| **#1 level collapse** — where `LiftHyp.rank_lt` comes from | **CLOSED** (`PfpLevels.ranks_correct`, by induction over levels; `rank_lt` is derived from the level above, never assumed) |
| **#2 the END tie** — `int(ue)-int(ve)` in `lift.cpp` | **CLOSED** (`PfpEnd.end_window_then_rank`: the restated comparison holds with END as a virtual least symbol, the terminal tie comes out of the same lexicographic order, and `end_tie_by_rank` keeps the upper rank where one exists) |
| consumed ranks are injective (needed for a tie-break) | **CLOSED** (`PfpLevels.built_rank_injective`) |
| trigger hash → prefix-freeness | open |
| LCP / seam contract, posting codec, m1/m12/m13 encoders, m20 `DocAcc` merge, census/level policy | open |

## What the five single-level modules already covered

`PfpKeyFilter`, `PfpRangeDecomp`, `PfpRunConcat`, `PfpWindowOrder`, `PfpAssembly` formalize
**one level** of the tape reader:

* a packed key with an exact fallback sorts like the exact comparator, provided the key order
  refines the exact order (`PfpKeyFilter.packed_sort_eq_exact_sort`);
* prefix-free keys give contiguous, concatenable ranges
  (`PfpRangeDecomp.prefixFree_ranges_separated`);
* inside a bucket a shared prefix cancels, and a secondary key may be consulted **only** on
  exact equality of representatives (`PfpWindowOrder.key_order_key`, `pfp_window_order`);
* therefore bucket-sort-and-concatenate reproduces the exact order
  (`PfpAssembly.bucket_sort_assembled`).

All of that is conditional on the *rows* and their *order* being given. None of it says why
the rows of the lower level can be ordered by data read at the level **above** — which is what
`xsa/runtime/pfp/lift.cpp` does: it sorts dictionary offsets by a finite reference (the window
from the offset to the phrase end plus the `w`-symbol overlap into the following phrase) and,
only when two representatives are *equal*, by the already-computed rank of the following
upper-tape position.

## What `PfpLift` proves

Row model (`PfpLift.Row`): an owned dictionary offset is

```
own   -- the phrase from the offset to its end
ovl   -- the w-symbol overlap: the first w symbols of the FOLLOWING phrase
rest  -- the lower text after the overlap (never compared)
rank  -- the upper tape's suffix rank of the following phrase
```

so `win r = own ++ ovl` is the representative the lift compares, `suffix r = win ++ rest` is
the lower suffix the offset stands for, and `bnd r = ovl ++ rest` is the lower suffix at the
*following phrase's start* (what `rank` orders).

Hypotheses (`LiftHyp rows`), all claims about the parse, none of them a claim about output:

1. `prefixFree` — distinct eligible representatives are prefix-free. This is the PFP ordering
   guarantee quoted in `TAPE_VISION.md` §3; it is also the sole hypothesis of
   `PfpRangeDecomp.prefixFree_ranges_separated`, and `PfpWindowOrder.succ_only_rule_wrong` is
   the counterexample when it is dropped.
2. `ovl_eq` — the overlap belongs to the representative: equal windows begin their continuation
   at the same place.
3. `rank_lt` — **the recursion hypothesis**: `rank` is the true lower suffix order at phrase
   *boundaries* (`r₁.rank < r₂.rank ↔ Lex r₁.bnd r₂.bnd`). This is the level-below theorem; the
   lift's job is to extend boundary correctness to every owned offset.

### (1) `window_then_rank` — the core equivalence

For two owned offsets,

```
Lex r₁.suffix r₂.suffix  ↔  Lex r₁.win r₂.win ∨ (r₁.win = r₂.win ∧ r₁.rank < r₂.rank)
```

i.e. comparing the lower suffixes is *exactly* comparing (window, then — only on equal
windows — the following phrase's upper rank). The proof is the two cases the parse allows:

* **windows differ.** Prefix-freeness means appending the untracked continuations cannot change
  the verdict (`PfpRangeDecomp.lex_append_iff_of_prefixFree`), so the window comparison already
  is the suffix comparison, in both directions (the reverse direction is where `lex_trans` +
  `lex_irrefl` kill the "opposite window order" branch).
* **windows are equal as sequences.** The suffixes share their first `|window|` symbols, so the
  order is the order of the continuations after the window — lane 4's prefix cancellation. Those
  continuations start `w` symbols *inside* the following phrase; the following phrase's boundary
  suffix differs from them only by its own `w`-symbol overlap, which is common to both rows by
  `ovl_eq`, and cancels again. What is left is the order of the two boundary suffixes — and that
  is what `rank` is by `rank_lt`.

`PfpLift.lex_cancel` supplies the cancellation in lane 2's `Lex` (lane 4 proved it for its own
`LexLt`; `PfpAssembly.lex_iff_lexLt` identifies the two orders).

### (2) `lift_is_lower_order` — the recursion

> If the upper tape's rank is the true suffix order at phrase boundaries, then sorting the owned
> dictionary offsets by `(window, then upper rank)` yields the true lower suffix order: the result
> is `lowerLe`-sorted and holds every offset exactly once.

`keyLe` is precisely the packed-key-with-exact-fallback shape of
`PfpKeyFilter.packed_sort_eq_exact_sort` (key = window, fallback = the upper rank).
`lift_key_iff_lower` and `lower_iff_lift_key` discharge the prefix-filter condition pair by pair
with the *induced* key, so the key sort and the exact sort are the same list, and the exact sort
is sorted and a permutation. One dimension of the same content — the assembly's — so the
single-level theorem applies at every level; nothing about levels is left as an assumption
except the boundary order itself (`rank_lt`), which is the previous level's conclusion.

Because the equivalence is only known on the rows of one parse, the congruence used is
`insertionSort_congr_mem` (sorting depends only on the comparator's values on the list's own
elements). This is deliberate: a *global* hypothesis bundle over all conceivable rows would be
uninhabited, hence the theorem vacuous. `liftHyp_example` proves `LiftHyp` inhabited for a
two-row parse and `lift_example_correct` runs the theorem on it.

### (3) The worked two-level instance, and the teeth

Lower text `a b | b a | a b | b a` over `{a,b}`, `w = 1`, four phrases of length 2. Phrase
windows `aba`, `baa`, `abb`, `ba`, so the ID tape (the upper tape, IDs in window-lex order) is
`[0,2,0,1]` and its suffix ranks are `rank P2 = 0 < rank P0 = 1 < rank P3 = 2 < rank P1 = 3`.

* `example_direct_order` — sorting the eight owned offsets by their *lower suffixes* gives
  `7, 3, 4, 0, 6, 2, 5, 1` (`a < aabba < abba < abbaabba < ba < baabba < bba < bbaabba`).
* `example_lift_order` — sorting the same eight offsets by `(window, then upper rank)` gives the
  **same list**; the two tie groups `{0,4}` and `{1,5}` (equal windows, different windows' ranks)
  are the places where the upper rank decides.
* `wrong_rank_order`, `wrong_rank_disagrees` — with the ranks of `P1` and `P3` swapped the lift
  emits `7, 3, 0, 4, 6, 2, 1, 5`, and that list is **not** `lowerLe`-sorted: position 0's suffix
  `abbaabba` above position 4's `abba`. A wrong upper order produces a wrong lower order, so
  `rank_lt` cannot be dropped or weakened.

Both computations are `by decide` on the concrete rows, i.e. machine-checked, not hand-asserted.

## Why this is the recursive analogue of `PfpAssembly`'s bucket theorem

`bucket_sort_assembled` says: *given* the exact order on rows, the bucket producer (packed key,
exact fallback, concatenated prefix-free ranges) reproduces it. It is a statement about a
**flat** row set at one level.

`lift_is_lower_order` says the same thing with the exact order *replaced by what the level above
supplies*: the packed key is the window, the fallback is the upper rank, and prefix-freeness is
the PFP representative guarantee instead of fixed-width keys. The two compose: at level *k* the
assembly sorts the ID tape's positions; `rank_lt` for level *k−1* is exactly the conclusion the
assembly (plus the level-collapse) delivers at level *k*; `window_then_rank` turns boundary
correctness into correctness at every owned offset. So the recursion is: sort the top tape,
then apply `lift_is_lower_order` once per level downward. That chain is what "ranking the upper
tape and lifting reproduces the lower order" means, and it now has a theorem at each link that
is formalized.

## Gap #1 (level collapse) — CLOSED: `lean/PfpLevels.lean`

`PfpLift.lift_is_lower_order` assumed `LiftHyp.rank_lt`. `PfpLevels` discharges it **by induction
over levels**, so no rung assumes the rung above.

* `Level` is one rung, uniformly over the item type `Row`: `items` (the tape's positions at the
  leaf, its owned dictionary offsets above it), `sfx` (the lower suffix each item stands for), and
  `ranks`. `IsTrueOrder L` is the Goal: on the level's *own* items, `ranks a < ranks b ↔ Lex (sfx
  a) (sfx b)`. Nothing is claimed about items outside the level, which is what keeps it
  non-vacuous.
* `ranks_of_sorted_order` is **"Sorted + Perm give the unique order"**: if `order` is `sfxLe`-sorted
  and a permutation of `items` (with items duplicate-free and their suffixes distinct), then the
  ranks read off `order` (`idxOf`, position in the sorted list) are the true suffix order. The
  machinery is two generic facts: `sorted_idxOf_iff` (a `lt`-sorted list assigns `idxOf` by `lt`;
  needs only transitivity and irreflexivity) and `pairwise_lt_of_le` (a duplicate-free
  `≤`-sorted list is `<`-sorted).
* `leaf_ranks_correct` is the **leaf**: sorting the tape directly, with
  `PfpKeyFilter.sorted_insertionSort` and `perm_insertionSort` supplying the Sorted and Perm
  halves. What "a correct sort" means at the leaf is exactly those two facts.
* `Built` is the level-indexed construction: `Built k L` says `L` is the level-`k` rung. `leaf`
  sorts a tape; `step` lifts on top of a level-`(k+1)` rung, taking as its only per-level inputs
  facts about the parse (`next` lands in the upper level; distinct window contents are
  prefix-free; equal windows have equal overlaps; `r.bnd = upper.sfx (next r)`; `r.rank =
  upper.ranks (next r)`; items duplicate-free; distinct items have distinct suffixes).
* `rank_lt_of_upper` / `liftHyp_of_upper` **derive** `LiftHyp` — including `rank_lt` — from the
  rung above's `IsTrueOrder`, i.e. from *this theorem at level `k+1`*. `rank` orders the following
  phrase's boundary suffix because the upper level's ranks already are the true suffix order there.
* **`ranks_correct`**: for every level the construction builds, the ranks are the true suffix
  order of that level's tape. The step case is `lift_is_lower_order` with `rank_lt` supplied by
  the inductive hypothesis; the leaf case is `leaf_ranks_correct`. So the chain is now proved from
  the bottom up, given only the per-level parse facts.
* `built_rank_injective` / `rank_injective`: **the ranks are injective**, and this is a
  *consequence* of `IsTrueOrder` (distinct items have distinct suffixes), not an extra hypothesis.
  A rank function used as a tie-break must be injective; that is what makes "equal ranks" mean
  "same item" rather than a silently dropped comparison.

## Gap #2 (the END tie) — CLOSED: `lean/PfpEnd.lean`

`lift.cpp:83` breaks a terminal-window tie with `int(ue)-int(ve)`: a window that ends at the tape
end sorts **before** an equal-content window that continues. `LiftHyp.ovl_eq` cannot hold there (a
terminal offset has no following phrase, hence no overlap and no rank), so the old bundle excluded
the case instead of modelling it.

The model: END is the virtual symbol smaller than every symbol, appended to every tape. Symbols are
`Nat`, END is `0`, and every real symbol is shifted up by one (`shift`), so `PfpRangeDecomp.Lex` on
shifted lists *is* lexicographic order with END least, and the whole `Lex` toolkit is reused
unchanged. A row is terminal exactly when `rest = []` — its suffix ends where its window ends — so
no flag is needed.

* `lex_shift_end_iff`: **the finite agreement** — appending END to both sides and shifting the real
  symbols leaves every comparison unchanged. In particular `endSuffix_iff_suffix`: the END model
  computes the same tape order `PfpLift` does. END *extends* the comparison, it does not replace it.
* `endWin` is the END-aware key: the window plus **the one symbol past it** (`endHead`, equal to END
  exactly where the window ends the tape). That extra symbol is what `int(ue)-int(ve)` computes. All
  END keys with the same window length have the same length, so `endWin_inj_of_ne` holds: distinct
  windows give distinct keys.
* **`LiftEndHyp` is the new bundle** and it is *weaker* than `LiftHyp` (`liftEndHyp_of_liftHyp`):
  `prefixFree` unchanged, `ovl_eq` and `rank_lt` demanded **only for rows that continue**
  (`rest ≠ []`). A terminal row has nothing to hand to the upper level; END decides its ties.
* `end_terminal_tie_first`: for equal window content with one row terminal and one continuing, the
  terminal row sorts first in the END model — **and this needs no hypothesis from the bundle, no
  rank and no overlap**. `¬ Lex r₁.win r₂.win` records why the case had to be excluded: the window
  comparison alone cannot decide it.
* `end_tie_by_rank`: when both rows continue and their windows agree, comparing the continuations
  *is* the upper rank comparison (cancel the shared overlap, then `rank_lt`) — the content of
  `window_then_rank` survives inside the END model.
* **`end_window_then_rank` — the restatement of `window_then_rank` holds:**

      Lex (endSuffix r₁) (endSuffix r₂)
        ↔ Lex (endWin r₁) (endWin r₂) ∨ (endWin r₁ = endWin r₂ ∧ Lex r₁.rest r₂.rest)

  Comparing two owned offsets' END-terminated suffixes is comparing their END-aware keys, and only
  on *equal* keys comparing their continuations. Two things changed against `PfpLift`: the key
  carries the symbol past the window (so a terminal window and a continuing one with the same
  content are never a tie), and the tie branch is reached only when both rows continue — the only
  case in which a rank exists (`end_tie_by_rank` then replaces the continuation comparison by the
  upper rank). The equal-window case is the cancellation

      lex_endHead_iff :
        Lex r₁.rest r₂.rest ↔ Lex (endHead r₁) (endHead r₂) ∨ (endHead r₁ = endHead r₂ ∧ Lex r₁.rest r₂.rest)

  i.e. `Lex`'s own `lex_cons_cons` with END in the role of "the tape ends here" — the terminal case
  is an instance of the lexicographic order, not a special case beside it. The differing-window
  case is `lex_append_iff_of_prefixFree` on `prefixFree_shift`ed windows.
* What END still does *not* have: an order form of `lift_is_lower_order` with `endWin` as the sort
  key (`PfpLift`'s sort/permutation statement, re-run with the END-aware comparator). That is a
  corollary of the pointwise equivalence above and is not stated; the rank form
  (`end_tie_by_rank`) carries the same content for the tie-break.

## The hypothesis set the whole chain now rests on

Independent of any gap above, the proved chain (leaf sort → `ranks_correct` per level →
`window_then_rank` → `lift_is_lower_order`) is conditional on exactly this, per level `k`:

1. `prefixFree` — distinct eligible representatives are prefix-free (the PFP ordering guarantee;
   `TAPE_VISION.md` §3). **This is the only hypothesis that the deployed trigger has to earn, and it
   is not formalized** (gap: trigger hash, item 1 below).
2. `ovl_eq` — the `w`-symbol overlap belongs to the representative: equal windows begin their
   continuation in the same place.
3. `rank` fidelity — `r.rank = upper.ranks (next r)` and `r.bnd = upper.sfx (next r)`: the rank field
   is the upper level's rank of the *following phrase*, and the boundary suffix really is the upper
   level's item. `rank_lt` itself is **no longer a hypothesis** (it is `rank_lt_of_upper`, from
   `ranks_correct` at the rung above).
4. items are duplicate-free, and distinct items have distinct suffixes (`{r₁ r₂} ⊆ rows`, `r₁.suffix
   = r₂.suffix → r₁ = r₂`). This is the injectivity the rank tie-break needs, and it is supplied by
   `rank_injective`/`built_rank_injective` at every rung.
5. the leaf rung's tape is sorted by a correct sort: Sorted by the suffix order **and** a
   permutation of the rung's positions (`sorted_insertionSort` + `perm_insertionSort`).

Under (1)–(5) `ranks_correct` holds at every rung unconditionally; with the END model (2) and (3)
are needed only where `rest ≠ []`.

## What is STILL not formalized

1. **The concrete trigger hash.** `prefixFree` (hypothesis (1) above) is an assumption. It is true
   for the deployed parse only because of the fixed set of complete 8-byte windows in
   `xsa/runtime/rolling/pfp_trigger.hpp` (the modulo-31 hash); that derivation — trigger windows are
   complete, a set of complete windows is prefix-free, hence so are the representatives — is not
   formalized. `PfpWindowOrder.succ_only_rule_wrong` records that the window model alone does not
   supply it.
2. **The census / level choice.** Nothing here models *how many* levels to build, the census that
   chooses the level ("the census decides the level, once per corpus, by measurement" —
   `TAPE_VISION.md`), the dictionary-size/word-length yield, or that different levels' censuses
   agree. No theorem states that the chosen level's answer equals the one-level answer.
3. **The LCP / seam layer.** `Emit::seam` (`finite_emit64.hpp:45-48`), `Emit::cmp`'s chunking,
   `rawview::View::extend`/`lce`, `previous_lcp` and the `(pos, lcp, predecessor)` row tuple are
   unmodelled. `Emit::seam`'s `need(...)` — a proper-prefix exhaustion between different finite keys
   can only be the EOF suffix — is the only statement of that invariant, and it lives in C++, not in
   Lean. The END work above is what an LCP/seam statement would sit on.
4. **The posting codec and the descriptor/bucket schedule.** `lift.cpp` writes `Offset {word, off}`
   batches per ID range, re-reads them per wave, and merges equal representative groups by walking
   the aligned `next` pointers. That file format (the `lift.offsets` wire, range extents and masses,
   the "adjacent ranges never split a first ID" invariant that lets ranges be processed without a
   cross-range merge) has no Lean model. Likewise `Encoder`/`decode` (`finite_route_bits.hpp:37-71`),
   the `Layout` EF shape and `Pages::locate`'s virtual-page arithmetic.
5. **The m1 block grid and the m12/m13 run/carry encoders.** `M1_BLOCK_RUNS = 1024` is what makes
   per-band m1 payloads concatenable; `BandFold` may cut *inside* a run and hand the open run on
   through `save_carry` (open flag, code, length, top, interior, m13 sample repairs). Lean models
   runs (`PfpRunConcat`), never blocks, padded bit streams, m12/m13 encoders, or the carry protocol.
6. **The m20 document accumulator.** `DocAcc` (`ctx.rs:539`), `doc_summary`, `finish_slice`, the
   band-order merge `merge_slices` (`ctx.rs:1467`) with its equality refusal, and
   `build_pfp.rs:807 merge_trailers` are all outside every Lean file: no theorem says the merged
   accumulator equals the one-computation accumulator, or that a disagreement is refused.
7. **The packed key itself.** `PfpKeyFilter` assumes a prefix filter exists; it does not prove that
   `(k1,k2)` from `parse.cpp:105` (or `Slot.k1/k2`) is one, and the `BAD`/unkeyed-window escape is a
   third comparator branch the model has no syntax for.
8. **The symbol/ID identity itself.** `PfpLift.Sym = Nat` and the lower text is never materialized;
   rows are given. The tape reader's actual byte column, the `Phrase {p,s,f}` dictionary records and
   the census checks (`owned`, `mass`, `extent`, `rank == c.n`) are outside these files.

## Reproduction

```
cd lean
lake build PfpLift PfpLevels PfpEnd     # builds the three modules and prints the axioms
lake env lean PfpLevels.lean            # gap #1: silent except the ranking theorems' axioms
lake env lean PfpEnd.lean               # gap #2: silent except the END theorems' axioms
```

`#print axioms` reports

* `PfpLevels.ranks_correct`, `PfpLevels.built_rank_injective`, `PfpEnd.end_window_then_rank`:
  `[propext, Quot.sound]`;
* `PfpEnd.end_tie_by_rank`, `PfpEnd.end_terminal_tie_first`, `PfpEnd.endSuffix_iff_suffix`:
  `[propext]`;
* `PfpEnd.liftEndHyp_of_liftHyp`: no axioms.

There is no `sorryAx` and no Mathlib.

## Files

* `lean/PfpLift.lean` — the one-level theorem (`window_then_rank`, `lift_is_lower_order`) and its
  instances.
* `lean/PfpLevels.lean` — gap #1: `Level`, `IsTrueOrder`, `ranks_of_sorted_order`,
  `leaf_ranks_correct`, `Built`, `ranks_correct`, `rank_injective`, `built_rank_injective`.
* `lean/PfpEnd.lean` — gap #2: END as a virtual least symbol, `lex_shift_end_iff`,
  `endWin`/`endSuffix`, `LiftEndHyp`, `end_terminal_tie_first`, `end_tie_by_rank`.
* `lean/PfpAssembly.lean`, `PfpKeyFilter.lean`, `PfpRangeDecomp.lean`, `PfpWindowOrder.lean` —
  unchanged; reused for `Lex`, `PrefixFree`, `lex_append_iff_of_prefixFree`,
  `prefixFree_of_ne_of_length_eq`, `key_order_cancel`, `lex_iff_lexLt`, `insertionSort` and its
  sorted/permutation lemmas.
