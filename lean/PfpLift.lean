/-
# `PfpLift` — the recursion: ranking the UPPER tape and lifting reproduces the LOWER order

The five single-level modules (`PfpKeyFilter`, `PfpRangeDecomp`, `PfpRunConcat`,
`PfpWindowOrder`, `PfpAssembly`) describe **one** level of the tape reader: given a
set of representative rows and an order on them, sorting by a packed key with an
exact fallback reproduces the exact order, and the buckets concatenate.  They say
nothing about *why the rows' data can be read off a level up*.

This file formalizes that second half — the lift.  The claim under test is the one
`xsa/runtime/pfp/lift.cpp` is built on: the lower tape is ranked by comparing, for
two owned offsets, their **window** (the phrase remainder from the offset plus the
`w`-symbol overlap into the following phrase) and, only when those windows are
*equal as sequences*, the **rank of the following phrase on the upper tape**.  That
must reproduce the true order of the lower suffixes.

Contents

* §1 the row model: `Row` (owned part, overlap, continuation, following-phrase rank),
  its window `win`, its lower suffix `suffix`, the following phrase's suffix `bnd`,
  and the hypothesis bundle `LiftHyp` (prefix-freeness of distinct windows, the
  overlap belongs to the window, and the recursion hypothesis that `rank` is the
  true suffix order at phrase boundaries);
* §2 `window_then_rank` — the core equivalence: the lift's key comparison on two
  owned offsets is the comparison of their **full lower suffixes**;
* §3 `lift_is_lower_order` — its order form: sorting the owned offsets by
  `(window, then rank)` yields the true lower suffix order (sorted and a permutation),
  i.e. the single-level assembly's content, `PfpKeyFilter.packed_sort_eq_exact_sort`
  with the induced key, is applicable at every level;
* §4 two hand-computed instances: a two-level parse where the lift reproduces the
  direct order (including two tie groups resolved by the upper ranks), and the same
  parse with two upper ranks swapped, where the lift disagrees with the true order;
* §5 `#print axioms` for the two main theorems.

Lean core only: no Mathlib, no `sorry`, no new axioms.

## What the model assumes, and what it does not

`LiftHyp` is deliberately small, and each field is a *checkable claim about a parse*,
not a check about the data being sorted:

* `prefixFree` — distinct eligible representatives are prefix-free.  This is the PFP
  ordering guarantee quoted in `TAPE_VISION.md` §3 (and it is the sole hypothesis of
  `PfpRangeDecomp.prefixFree_ranges_separated`).  Without it the key is unsound —
  `PfpWindowOrder.succ_only_rule_wrong` is the counterexample;
* `ovl_eq` — the overlap is part of the representative: equal windows start their
  continuation at the same place.  This can fail only where the lower text *ends*
  (`lift.cpp` handles that case with its `int(ue)-int(ve)` END clause).  END is modelled
  as a virtual least symbol in `PfpEnd` (`LiftEndHyp` needs `ovl_eq` only for rows that
  continue, and `PfpEnd.end_terminal_tie_first` settles the terminal tie without it);
* `rank_lt` — the **recursion hypothesis**: the upper tape's suffix order is the true
  lower suffix order at phrase boundaries.  That is the level-below theorem, not an
  assumption that the data is sorted.  It is discharged in `PfpLevels.ranks_correct`
  (the level collapse, by induction over levels: `PfpLevels.liftHyp_of_upper` derives
  `rank_lt` from the rung above rather than taking it), so within this file it is the
  only link left conditional.
-/

import PfpAssembly
import PfpKeyFilter
import PfpRangeDecomp
import PfpWindowOrder

namespace PfpLift

open PfpKeyFilter PfpRangeDecomp

/-! ## 1. The row model

`Lex` is lane 2's lexicographic order (shorter-is-smaller on proper prefixes; equal to
lane 4's `LexLt` by `PfpAssembly.lex_iff_lexLt`), and `PrefixFree` is lane 2's. -/

/-- Symbols of the lower tape. -/
abbrev Sym := Nat

/-- `Lex` is decidable, so the worked instances can be *computed*. -/
instance instDecidableLex : DecidableRel Lex := fun a b =>
  match a, b with
  | [], [] => isFalse id
  | [], _ :: _ => isTrue trivial
  | _ :: _, [] => isFalse id
  | x :: xs, y :: ys =>
    letI : Decidable (Lex xs ys) := instDecidableLex xs ys
    decidable_of_iff (x < y ∨ (x = y ∧ Lex xs ys)) PfpRangeDecomp.lex_cons_cons

/-- One owned dictionary offset of the parse, as the lift needs it:

* `own`  — the phrase from the offset to its end (possibly empty at the very end);
* `ovl`  — the `w`-symbol overlap: the first `w` symbols of the **following** phrase;
* `rest` — the lower text after those `ovl` symbols;
* `rank` — the upper tape's rank of the following phrase.

So the lower suffix at this offset is `own ++ ovl ++ rest`, and the window the lift
compares is `own ++ ovl`.  `rest` is *not* compared: it is reached only through `rank`,
which is what makes the recursion work. -/
structure Row where
  /-- Phrase remainder, from the owned offset to the phrase end. -/
  own : List Sym
  /-- First `w` symbols of the following phrase (the overlap). -/
  ovl : List Sym
  /-- Lower text after the overlap. -/
  rest : List Sym
  /-- Upper-tape rank of the following phrase. -/
  rank : Nat
deriving DecidableEq, Repr

/-- The representative the lift compares: phrase remainder plus overlap. -/
def Row.win (r : Row) : List Sym := r.own ++ r.ovl

/-- The lower suffix this offset stands for. -/
def Row.suffix (r : Row) : List Sym := r.win ++ r.rest

/-- The lower suffix at the **following phrase's start** — what `rank` orders. -/
def Row.bnd (r : Row) : List Sym := r.ovl ++ r.rest

/-- The hypotheses the lift needs about one parse.  Each is a claim about the parse; none
is a claim that the output is sorted. -/
structure LiftHyp (rows : List Row) : Prop where
  /-- Distinct eligible representatives are prefix-free (the PFP ordering guarantee). -/
  prefixFree : ∀ r₁, r₁ ∈ rows → ∀ r₂, r₂ ∈ rows → r₁.win ≠ r₂.win → PrefixFree r₁.win r₂.win
  /-- The overlap is part of the representative: equal windows give equal overlaps. -/
  ovl_eq : ∀ r₁, r₁ ∈ rows → ∀ r₂, r₂ ∈ rows → r₁.win = r₂.win → r₁.ovl = r₂.ovl
  /-- The recursion hypothesis: `rank` is the true lower suffix order at phrase starts. -/
  rank_lt : ∀ r₁, r₁ ∈ rows → ∀ r₂, r₂ ∈ rows → (r₁.rank < r₂.rank ↔ Lex r₁.bnd r₂.bnd)

/-- **The lift's key order**: window, then (only on equal windows) the following phrase's
upper rank.  This is what the dictionary offsets are sorted by. -/
def keyLe (r₁ r₂ : Row) : Prop :=
  Lex r₁.win r₂.win ∨ (r₁.win = r₂.win ∧ r₁.rank ≤ r₂.rank)

/-- **The true lower order**: the suffixes, lexicographically (shorter-is-smaller). -/
def lowerLe (r₁ r₂ : Row) : Prop :=
  Lex r₁.suffix r₂.suffix ∨ r₁.suffix = r₂.suffix

/-- `keyLe` is decidable, so the worked instances can be *computed*. -/
instance instDecidableKeyLe : DecidableRel keyLe := fun a b =>
  decidable_of_iff (Lex a.win b.win ∨ (a.win = b.win ∧ a.rank ≤ b.rank)) Iff.rfl

/-- `lowerLe` is decidable, so the worked instances can be *computed*. -/
instance instDecidableLowerLe : DecidableRel lowerLe := fun a b =>
  decidable_of_iff (Lex a.suffix b.suffix ∨ a.suffix = b.suffix) Iff.rfl

/-! ### Order machinery -/

/-- A shared prefix can be cancelled (lane 4's `key_order_cancel`, in lane 2's `Lex`). -/
theorem lex_cancel (k r₁ r₂ : List Sym) : Lex (k ++ r₁) (k ++ r₂) ↔ Lex r₁ r₂ := by
  induction k with
  | nil => rw [List.nil_append, List.nil_append]
  | cons a ks ih =>
    rw [List.cons_append, List.cons_append, lex_cons_cons, ih]
    simp

theorem lowerLe_trans (a b c : Row) : lowerLe a b → lowerLe b c → lowerLe a c := by
  rintro (h₁ | h₁) (h₂ | h₂)
  · exact Or.inl (PfpRangeDecomp.lex_trans _ _ _ h₁ h₂)
  · exact Or.inl (h₂ ▸ h₁)
  · exact Or.inl (h₁.symm ▸ h₂)
  · exact Or.inr (h₁.trans h₂)

theorem lowerLe_total (a b : Row) : lowerLe a b ∨ lowerLe b a := by
  rcases PfpRangeDecomp.lex_trichotomy a.suffix b.suffix with h | h | h
  · exact Or.inl (Or.inl h)
  · exact Or.inl (Or.inr h)
  · exact Or.inr (Or.inl h)

/-! ## 2. The core equivalence: `window_then_rank`

Two facts have to be extracted from the hypotheses: the rank comparison is an equality
test on the boundary suffix, and consequently equality on the *key* is equality on the
*suffix*. -/

/-- Equal boundary suffixes are equal ranks: `rank` decides the boundary suffix order, and
`Lex` is trichotomous, so agreement on both directions of `<` is equality. -/
theorem bnd_eq_iff_rank_eq {rows : List Row} (H : LiftHyp rows) {r₁ r₂ : Row}
    (h₁ : r₁ ∈ rows) (h₂ : r₂ ∈ rows) :
    r₁.bnd = r₂.bnd ↔ r₁.rank = r₂.rank := by
  constructor
  · intro h
    have hlt : ¬ r₁.rank < r₂.rank := by
      intro hh
      have hlex : Lex r₁.bnd r₂.bnd := (H.rank_lt r₁ h₁ r₂ h₂).mp hh
      rw [h] at hlex
      exact PfpRangeDecomp.lex_irrefl _ hlex
    have hgt : ¬ r₂.rank < r₁.rank := by
      intro hh
      have hlex : Lex r₂.bnd r₁.bnd := (H.rank_lt r₂ h₂ r₁ h₁).mp hh
      rw [h] at hlex
      exact PfpRangeDecomp.lex_irrefl _ hlex
    omega
  · intro h
    rcases PfpRangeDecomp.lex_trichotomy r₁.bnd r₂.bnd with hlt | he | hgt
    · have : r₁.rank < r₂.rank := (H.rank_lt r₁ h₁ r₂ h₂).mpr hlt
      omega
    · exact he
    · have : r₂.rank < r₁.rank := (H.rank_lt r₂ h₂ r₁ h₁).mpr hgt
      omega

/-- Equal keys have equal lower suffixes: the windows are equal and the ranks are equal,
so the continuations after the shared window are the same sequence. -/
theorem suffix_eq_iff {rows : List Row} (H : LiftHyp rows) {r₁ r₂ : Row}
    (h₁ : r₁ ∈ rows) (h₂ : r₂ ∈ rows) :
    r₁.suffix = r₂.suffix ↔ (r₁.win = r₂.win ∧ r₁.rank = r₂.rank) := by
  constructor
  · intro h
    have hw : r₁.win = r₂.win := by
      rcases PfpRangeDecomp.lex_trichotomy r₁.win r₂.win with hlt | he | hgt
      · have hne : r₁.win ≠ r₂.win := fun hh => by rw [hh] at hlt; exact PfpRangeDecomp.lex_irrefl _ hlt
        have hlex : Lex r₁.suffix r₂.suffix :=
          (PfpRangeDecomp.lex_append_iff_of_prefixFree _ _ _ _ (H.prefixFree r₁ h₁ r₂ h₂ hne)).mpr hlt
        exact absurd (h ▸ hlex) (PfpRangeDecomp.lex_irrefl _)
      · exact he
      · have hne : r₁.win ≠ r₂.win := fun hh => by rw [hh] at hgt; exact PfpRangeDecomp.lex_irrefl _ hgt
        have hlex : Lex r₂.suffix r₁.suffix :=
          (PfpRangeDecomp.lex_append_iff_of_prefixFree _ _ _ _ (H.prefixFree r₂ h₂ r₁ h₁ (fun hh => hne hh.symm))).mpr hgt
        exact absurd (h ▸ hlex) (PfpRangeDecomp.lex_irrefl _)
    refine ⟨hw, ?_⟩
    refine (bnd_eq_iff_rank_eq H h₁ h₂).mp ?_
    have hrest : r₁.rest = r₂.rest := by
      have hh : r₁.win ++ r₁.rest = r₂.win ++ r₂.rest := h
      rw [hw] at hh
      exact List.append_cancel_left hh
    show r₁.ovl ++ r₁.rest = r₂.ovl ++ r₂.rest
    rw [H.ovl_eq r₁ h₁ r₂ h₂ hw, hrest]
  · rintro ⟨hw, hr⟩
    have hrest : r₁.rest = r₂.rest := by
      have hb : r₁.bnd = r₂.bnd := (bnd_eq_iff_rank_eq H h₁ h₂).mpr hr
      have hh : r₁.ovl ++ r₁.rest = r₂.ovl ++ r₂.rest := hb
      rw [H.ovl_eq r₁ h₁ r₂ h₂ hw] at hh
      exact List.append_cancel_left hh
    show r₁.win ++ r₁.rest = r₂.win ++ r₂.rest
    rw [hw, hrest]

/-- **`window_then_rank` — the lift's correctness at the level of one comparison.**

For two owned offsets, the lift's key comparison
(`window`, then — only on equal windows — the following phrase's upper rank) decides
exactly what the comparison of the two full lower suffixes decides.

Both directions use the parse facts, not the data's sortedness:

* differing windows: prefix-freeness means appending the untracked continuations cannot
  change the verdict (`PfpRangeDecomp.lex_append_iff_of_prefixFree`), so the window
  comparison *is* the suffix comparison;
* equal windows: the suffixes share their first `|window|` symbols, so the order is the
  order of the continuations after the window (lane 4's prefix cancellation); those
  continuations start `w` symbols inside the following phrase, and the following
  phrase's *boundary* suffix differs from them only by its own `w`-symbol overlap —
  common to both rows by `ovl_eq`, hence again cancelled.  So the order is the order of
  the boundary suffixes, which is what `rank` is (`rank_lt`). -/
theorem window_then_rank {rows : List Row} (H : LiftHyp rows) {r₁ r₂ : Row}
    (h₁ : r₁ ∈ rows) (h₂ : r₂ ∈ rows) :
    Lex r₁.suffix r₂.suffix ↔
      (Lex r₁.win r₂.win ∨ (r₁.win = r₂.win ∧ r₁.rank < r₂.rank)) := by
  constructor
  · intro hlex
    rcases PfpRangeDecomp.lex_trichotomy r₁.win r₂.win with hw | hw | hw
    · exact Or.inl hw
    · refine Or.inr ⟨hw, (H.rank_lt r₁ h₁ r₂ h₂).mpr ?_⟩
      show Lex (r₁.ovl ++ r₁.rest) (r₂.ovl ++ r₂.rest)
      rw [H.ovl_eq r₁ h₁ r₂ h₂ hw]
      refine (lex_cancel _ _ _).mpr ?_
      have h : Lex (r₁.win ++ r₁.rest) (r₂.win ++ r₂.rest) := hlex
      rw [hw] at h
      exact (lex_cancel _ _ _).mp h
    · have hne : r₁.win ≠ r₂.win := fun hh => by
        rw [hh] at hw
        exact PfpRangeDecomp.lex_irrefl _ hw
      have hcontra : Lex r₂.suffix r₁.suffix :=
        (PfpRangeDecomp.lex_append_iff_of_prefixFree _ _ _ _ (H.prefixFree r₂ h₂ r₁ h₁ (fun hh => hne hh.symm))).mpr hw
      exact absurd (PfpRangeDecomp.lex_trans _ _ _ hlex hcontra) (PfpRangeDecomp.lex_irrefl _)
  · rintro (hw | ⟨hw, hr⟩)
    · have hne : r₁.win ≠ r₂.win := fun hh => by
        rw [hh] at hw
        exact PfpRangeDecomp.lex_irrefl _ hw
      exact (PfpRangeDecomp.lex_append_iff_of_prefixFree _ _ _ _ (H.prefixFree r₁ h₁ r₂ h₂ hne)).mpr hw
    · have hb : Lex (r₁.ovl ++ r₁.rest) (r₂.ovl ++ r₂.rest) := (H.rank_lt r₁ h₁ r₂ h₂).mp hr
      rw [H.ovl_eq r₁ h₁ r₂ h₂ hw] at hb
      have hrest : Lex r₁.rest r₂.rest := (lex_cancel _ _ _).mp hb
      show Lex (r₁.win ++ r₁.rest) (r₂.win ++ r₂.rest)
      rw [hw]
      exact (lex_cancel _ _ _).mpr hrest

/-! ## 3. The recursion: `lift_is_lower_order`

The key order and the lower order agree on every pair of rows of the parse, so the
single-level machinery applies unchanged: `PfpKeyFilter.packed_sort_eq_exact_sort`
applied to the induced key says the two sorts are the same list. -/

/-- The lift's key order **is** the lower suffix order, pair by pair. -/
theorem lift_key_iff_lower {rows : List Row} (H : LiftHyp rows) {r₁ r₂ : Row}
    (h₁ : r₁ ∈ rows) (h₂ : r₂ ∈ rows) (hkey : keyLe r₁ r₂) : lowerLe r₁ r₂ := by
  rcases hkey with hw | ⟨hw, hr⟩
  · exact Or.inl ((window_then_rank H h₁ h₂).mpr (Or.inl hw))
  · rcases Nat.lt_or_eq_of_le hr with hlt | he
    · exact Or.inl ((window_then_rank H h₁ h₂).mpr (Or.inr ⟨hw, hlt⟩))
    · exact Or.inr ((suffix_eq_iff H h₁ h₂).mpr ⟨hw, he⟩)

/-- Conversely, the lower suffix order is the key order. -/
theorem lower_iff_lift_key {rows : List Row} (H : LiftHyp rows) {r₁ r₂ : Row}
    (h₁ : r₁ ∈ rows) (h₂ : r₂ ∈ rows) (hlow : lowerLe r₁ r₂) : keyLe r₁ r₂ := by
  rcases hlow with hlex | he
  · rcases (window_then_rank H h₁ h₂).mp hlex with hw | ⟨hw, hr⟩
    · exact Or.inl hw
    · exact Or.inr ⟨hw, Nat.le_of_lt hr⟩
  · obtain ⟨hw, hr⟩ := (suffix_eq_iff H h₁ h₂).mp he
    exact Or.inr ⟨hw, Nat.le_of_eq hr⟩

/-! ### The sort, and the congruence it needs

`PfpKeyFilter.insertionSort_congr` needs the two comparators to agree on *all* pairs;
here they are only known to agree on pairs drawn from the row list.  The sort only ever
inspects such pairs, so the congruence is stated for a list (`insertionSort_congr_mem`),
which is also what makes the hypothesis bundle non-vacuous: it is a statement about one
parse, not about every conceivable row. -/

theorem mem_insertionSort {r : Row → Row → Prop} [DecidableRel r] (a : Row) (l : List Row) :
    a ∈ PfpKeyFilter.insertionSort r l ↔ a ∈ l :=
  List.Perm.mem_iff (PfpKeyFilter.perm_insertionSort l)

theorem mem_cons_cons_of_mem {α : Type} {a x y : α} {l : List α} (h : a ∈ x :: l) :
    a ∈ x :: y :: l := by
  rcases List.mem_cons.mp h with he | h
  · subst he
    exact List.mem_cons.mpr (Or.inl rfl)
  · exact List.mem_cons_of_mem x (List.mem_cons_of_mem y h)

theorem insert_congr_mem {r₁ r₂ : Row → Row → Prop} [DecidableRel r₁] [DecidableRel r₂]
    {x : Row} {l : List Row}
    (h : ∀ a, a ∈ x :: l → ∀ b, b ∈ x :: l → (r₁ a b ↔ r₂ a b)) :
    PfpKeyFilter.insert r₁ x l = PfpKeyFilter.insert r₂ x l := by
  induction l with
  | nil => rfl
  | cons y ys ih =>
    have hxy : r₁ x y ↔ r₂ x y := h x (by simp) y (by simp)
    have ih' : PfpKeyFilter.insert r₁ x ys = PfpKeyFilter.insert r₂ x ys :=
      ih (fun a ha b hb => h a (mem_cons_cons_of_mem ha) b (mem_cons_cons_of_mem hb))
    simp only [PfpKeyFilter.insert]
    exact ite_congr (propext hxy) (fun _ => rfl) (fun _ => by rw [ih'])

/-- Sorting is determined by the comparator's values on the list's own elements. -/
theorem insertionSort_congr_mem {r₁ r₂ : Row → Row → Prop} [DecidableRel r₁] [DecidableRel r₂]
    {xs : List Row} (h : ∀ a ∈ xs, ∀ b ∈ xs, (r₁ a b ↔ r₂ a b)) :
    PfpKeyFilter.insertionSort r₁ xs = PfpKeyFilter.insertionSort r₂ xs := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    have ih' : PfpKeyFilter.insertionSort r₁ xs = PfpKeyFilter.insertionSort r₂ xs :=
      ih (fun a ha b hb => h a (List.mem_cons_of_mem x ha) b (List.mem_cons_of_mem x hb))
    have hsub : ∀ z, z ∈ x :: PfpKeyFilter.insertionSort r₂ xs → z ∈ x :: xs := by
      intro z hz
      rcases List.mem_cons.mp hz with he | hz
      · subst he
        exact List.mem_cons.mpr (Or.inl rfl)
      · exact List.mem_cons_of_mem x ((mem_insertionSort z xs).mp hz)
    simp only [PfpKeyFilter.insertionSort, ih']
    exact insert_congr_mem (x := x) (l := PfpKeyFilter.insertionSort r₂ xs)
      (fun a ha b hb => h a (hsub a ha) b (hsub b hb))

/-- **`lift_is_lower_order` — the recursion's correctness.**

If the upper tape's rank is the true suffix order at phrase boundaries (`LiftHyp`), then
sorting the owned dictionary offsets by `(window, then upper rank)` produces the true
lower suffix order: the result is `lowerLe`-sorted and holds every offset once.

This is the single-level assembly's content at this level: `keyLe` is precisely the
packed-key-with-exact-fallback comparator shape of `PfpKeyFilter.packed_sort_eq_exact_sort`
(key = window, fallback = the upper rank), and `lift_key_iff_lower` /
`lower_iff_lift_key` discharge the prefix-filter condition with the *induced* key — so the
key sort and the exact sort are the same list, and the exact sort is sorted and a
permutation (`PfpKeyFilter.sorted_insertionSort`, `perm_insertionSort`). -/
theorem lift_is_lower_order {rows : List Row} (H : LiftHyp rows)
    [DecidableRel keyLe] [DecidableRel lowerLe] :
    PfpKeyFilter.Sorted lowerLe (PfpKeyFilter.insertionSort keyLe rows) ∧
      (PfpKeyFilter.insertionSort keyLe rows).Perm rows := by
  have heq : PfpKeyFilter.insertionSort keyLe rows = PfpKeyFilter.insertionSort lowerLe rows :=
    insertionSort_congr_mem
      (fun a ha b hb => ⟨lift_key_iff_lower H ha hb, lower_iff_lift_key H ha hb⟩)
  rw [heq]
  exact ⟨PfpKeyFilter.sorted_insertionSort lowerLe_trans lowerLe_total rows,
    PfpKeyFilter.perm_insertionSort rows⟩

/-! ### The hypothesis bundle is inhabited

A two-row lift instance: two owned offsets whose windows are the single symbols `a` and
`b`, with the following phrases' ranks already in suffix order.  All three fields of
`LiftHyp` are discharged (prefix-freeness from equal window length), so
`lift_is_lower_order` is not vacuous. -/

/-- A row with window `[0]`, continuation `[1]`, following rank 0. -/
def liftA : Row := ⟨[], [0], [1], 0⟩

/-- A row with window `[1]`, continuation `[0]`, following rank 1. -/
def liftB : Row := ⟨[], [1], [0], 1⟩

/-- The two-row parse. -/
def liftRows : List Row := [liftA, liftB]

theorem liftRows_mem {r : Row} (h : r ∈ liftRows) : r = liftA ∨ r = liftB := by
  simpa only [liftRows, List.mem_cons, List.not_mem_nil, or_false] using h

/-- `LiftHyp` is inhabited: the bundle demands checkable facts about a parse, and here is
a parse that supplies them. -/
theorem liftHyp_example : LiftHyp liftRows where
  prefixFree := by
    intro r₁ h₁ r₂ h₂ hne
    rcases liftRows_mem h₁ with rfl | rfl <;> rcases liftRows_mem h₂ with rfl | rfl
    · exact absurd rfl hne
    · exact prefixFree_of_ne_of_length_eq (by decide) rfl
    · exact prefixFree_of_ne_of_length_eq (by decide) rfl
    · exact absurd rfl hne
  ovl_eq := by
    intro r₁ h₁ r₂ h₂ heq
    rcases liftRows_mem h₁ with rfl | rfl <;> rcases liftRows_mem h₂ with rfl | rfl
    · rfl
    · exact absurd heq (by decide)
    · exact absurd heq (by decide)
    · rfl
  rank_lt := by
    intro r₁ h₁ r₂ h₂
    rcases liftRows_mem h₁ with rfl | rfl <;> rcases liftRows_mem h₂ with rfl | rfl <;> decide

/-! ## 4. A worked two-level instance

Lower text over `{0 = a, 1 = b}` (positions 0…7), overlap `w = 1`, four phrases of
length 2 that repeat a block:

    index : 0 1 | 2 3 | 4 5 | 6 7
    block : P0  | P1  | P2  | P3
    symbol: a b | b a | a b | b a

Phrase windows `phrase ++ (first symbol of the next phrase)`, i.e. IDs assigned by window
order: `P0 = ab + a = aba`, `P1 = ba + a = baa`, `P2 = ab + b = abb`, `P3 = ba`
(no following phrase).  Lexicographic window order: `aba < abb < ba < baa`, so the ID
tape (the upper tape) is `[P0, P2, P0, P3]` mapped to `[0, 2, 0, 1]`.  Its suffix order
(rank of each upper position) is

    suffix [0,1]   (position P2) < [0,2,0,1] (P0) < [1] (P1) < [2,0,1] (P3),

so `rank P2 = 0 < rank P0 = 1 < rank P3 = 2 < rank P1 = 3`.  Each row below records the
following phrase's rank; the parsing facts of §2 are exactly the four window/rank blocks
above. -/

/-- Row constructor for the instances, in positional order (`own`, `ovl`, `rest`, `rank`). -/
def row (own ovl rest : List Sym) (rank : Nat) : Row :=
  ⟨own, ovl, rest, rank⟩

/-! The eight owned offsets, one per lower position 0…7, with the following phrase's
upper rank (`lift.cpp`'s `rows[r].next`, 0 where there is no following phrase). -/

/-- Lower position 0 (phrase P0, offset 0): window `aba`, following rank 3. -/
def r0 : Row := row [0, 1] [1] [0, 0, 1, 1, 0] 3

/-- Lower position 1 (P0, offset 1): window `ba`, following rank 3. -/
def r1 : Row := row [1] [1] [0, 0, 1, 1, 0] 3

/-- Lower position 2 (P1, offset 0): window `baa`, following rank 1. -/
def r2 : Row := row [1, 0] [0] [1, 1, 0] 1

/-- Lower position 3 (P1, offset 1): window `aa`, following rank 1. -/
def r3 : Row := row [0] [0] [1, 1, 0] 1

/-- Lower position 4 (P2, offset 0): window `abb`, following rank 2. -/
def r4 : Row := row [0, 1] [1] [0] 2

/-- Lower position 5 (P2, offset 1): window `bb`, following rank 2. -/
def r5 : Row := row [1] [1] [0] 2

/-- Lower position 6 (P3, offset 0): the terminal phrase, so no overlap and no successor. -/
def r6 : Row := row [1, 0] [] [] 0

/-- Lower position 7 (P3, offset 1). -/
def r7 : Row := row [0] [] [] 0

/-- The parse's owned offsets, in text order. -/
def exampleRows : List Row := [r0, r1, r2, r3, r4, r5, r6, r7]

/-- The true lower suffix order, read off the suffixes by hand: position 7 (`a`) < 3
(`aabba`) < 4 (`abba`) < 0 (`abbaabba`) < 6 (`ba`) < 2 (`baabba`) < 5 (`bba`) < 1
(`bbaabba`). -/
def exampleOrder : List Row := [r7, r3, r4, r0, r6, r2, r5, r1]

/-- The direct order, computed from the lower suffixes alone. -/
theorem example_direct_order :
    PfpKeyFilter.insertionSort lowerLe exampleRows = exampleOrder := by
  decide

/-- The lift's order — the owned offsets sorted by `(window, then upper rank)` — is the
same list, including the two tie groups `{0, 4}` (equal windows, ranks 3 vs 2) and
`{1, 5}` (ranks 3 vs 2). -/
theorem example_lift_order :
    PfpKeyFilter.insertionSort keyLe exampleRows = exampleOrder := by
  decide

/-- The lift's order really is the lower order on this parse. -/
theorem example_lift_sorted : PfpKeyFilter.Sorted lowerLe exampleOrder := by
  decide

/-! ### The teeth: a wrong upper rank

The same parse with the ranks of `P1` and `P3` swapped — i.e. an upper tape whose suffix
order is wrong — resolves the two tie groups backwards. -/

/-- Position 0, but the following phrase now carries rank 2. -/
def w0 : Row := row [0, 1] [1] [0, 0, 1, 1, 0] 2

/-- Position 1, following rank 2. -/
def w1 : Row := row [1] [1] [0, 0, 1, 1, 0] 2

/-- Position 2 (rank 1, unchanged). -/
def w2 : Row := row [1, 0] [0] [1, 1, 0] 1

/-- Position 3 (rank 1, unchanged). -/
def w3 : Row := row [0] [0] [1, 1, 0] 1

/-- Position 4, following rank 3 — swapped with position 0's. -/
def w4 : Row := row [0, 1] [1] [0] 3

/-- Position 5, following rank 3. -/
def w5 : Row := row [1] [1] [0] 3

/-- Position 6. -/
def w6 : Row := row [1, 0] [] [] 0

/-- Position 7. -/
def w7 : Row := row [0] [] [] 0

/-- The same parse with the two upper ranks swapped. -/
def wrongRankRows : List Row := [w0, w1, w2, w3, w4, w5, w6, w7]

/-- The wrong ranks make the lift emit position 0 before position 4. -/
theorem wrong_rank_order :
    PfpKeyFilter.insertionSort keyLe wrongRankRows = [w7, w3, w0, w4, w6, w2, w1, w5] := by
  decide

/-- **The theorem's teeth.**  With the two upper ranks swapped, the lift's output is *not*
the lower suffix order: position 0's suffix `abbaabba` sits above position 4's `abba`.
So the rank hypothesis is load-bearing — a wrong upper order produces a wrong lower order,
and `lift_is_lower_order` cannot be weakened to drop it. -/
theorem wrong_rank_disagrees :
    ¬ PfpKeyFilter.Sorted lowerLe (PfpKeyFilter.insertionSort keyLe wrongRankRows) := by
  decide

/-- The theorem applied to that parse: the two owned offsets come out in lower suffix
order (`[0,1]` below `[1,0]`), and no offset is lost. -/
theorem lift_example_correct :
    PfpKeyFilter.Sorted lowerLe (PfpKeyFilter.insertionSort keyLe liftRows) ∧
      (PfpKeyFilter.insertionSort keyLe liftRows).Perm liftRows :=
  lift_is_lower_order liftHyp_example

/-! ## 5. Axiom audit (no `sorryAx`, no Mathlib) -/

#print axioms PfpLift.window_then_rank
#print axioms PfpLift.lift_is_lower_order
#print axioms PfpLift.lift_example_correct
#print axioms PfpLift.example_lift_order
#print axioms PfpLift.wrong_rank_disagrees

end PfpLift
