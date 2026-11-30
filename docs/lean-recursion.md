# The recursion, formalized: `lean/PfpLift.lean`

Status: **proved in Lean 4.36, core only, no Mathlib, no `sorry`, no new axioms.**
Check with `cd lean && lake env lean PfpLift.lean` (silent except for five `#print axioms`
lines, all reporting at most `propext` / `Quot.sound`).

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

## What is STILL not formalized

1. **The level-collapse (where `rank_lt` comes from).** `PfpLift` takes "the upper rank is the
   true order at phrase boundaries" as the recursion hypothesis. Deriving it from the concrete
   upper tape — IDs assigned in window-lex order, then the ID tape's suffix order — is a separate
   induction (over the number of phrases a suffix spans, using prefix-freeness of distinct *phrase*
   windows) and is **not** in this file. Until it is, the recursion is proved conditional on the
   level below, not from the bottom up.
2. **The census / level choice.** Nothing here models *how many* levels to build, the census that
   chooses the level ("the census decides the level, once per corpus, by measurement" —
   `TAPE_VISION.md`), the dictionary-size/word-length yield, or that different levels' censuses
   agree. No theorem states that the chosen level's answer equals the one-level answer.
3. **The concrete trigger hash.** Prefix-freeness of representatives is an assumption here
   (`LiftHyp.prefixFree`). It is `true` for the deployed parse only because of the fixed set of
   complete 8-byte windows in `overlap/rolling/pfp_trigger.hpp`; that derivation — trigger
   windows are complete and a set of complete windows is prefix-free, hence so are the
   representatives — is not formalized. `PfpWindowOrder.succ_only_rule_wrong` records that the
   window model alone does not supply it.
4. **The END clause.** `Row.ovl` is assumed to be an overlap of the size the parse gives; the
   code treats the terminal window specially (`int(ue)-int(ve)` in `lift.cpp:83`, "a strict prefix
   can end at END"). `LiftHyp.ovl_eq` excludes the case of two rows whose windows are equal while
   one of them ends the text. Modelling END as a virtual symbol smaller than all symbols — which
   is what the code's END clause computes — is the honest fix and is not done here.
5. **The posting codec and the descriptor/bucket schedule.** `lift.cpp` writes
   `Offset {word, off}` batches per ID range, re-reads them per wave, and merges equal
   representative groups by walking the aligned `next` pointers. That file format (the
   `lift.offsets` wire, range extents and masses, the "adjacent ranges never split a first ID"
   invariant that lets ranges be processed without a cross-range merge) has no Lean model. The
   codec is only assumed to carry the rows faithfully.
6. **The symbol/ID identity itself.** `PfpLift.Sym = Nat` and the lower text is never materialized;
   rows are given. The tape reader's actual byte column, the `Phrase {p,s,f}` dictionary records
   and the census checks (`owned`, `mass`, `extent`, `rank == c.n`) are outside this file.

## Files

* `lean/PfpLift.lean` — the theorem and its instances.
* `lean/PfpAssembly.lean`, `PfpKeyFilter.lean`, `PfpRangeDecomp.lean`, `PfpWindowOrder.lean` —
  unchanged; reused for `Lex`, `PrefixFree`, `lex_append_iff_of_prefixFree`,
  `prefixFree_of_ne_of_length_eq`, `key_order_cancel`, `lex_iff_lexLt`, `insertionSort` and its
  sorted/permutation lemmas.
