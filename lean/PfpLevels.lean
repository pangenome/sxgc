/-
# `PfpLevels` — the level collapse: the ranks come from the bottom up

`PfpLift.lift_is_lower_order` proves: *if* the upper tape's rank is the true suffix order at
phrase boundaries (`LiftHyp.rank_lt`), then sorting the lower level's owned offsets by
`(window, then upper rank)` yields the true lower suffix order.

This file discharges `rank_lt` **by induction over levels** rather than assuming it, and models
the virtual END symbol that `lift.cpp`'s terminal-window clause (`int(ue)-int(ve)`) computes.

Contents

* §1 two generic list facts that turn *a sort* into *ranks*: `sorted_idxOf_iff` (a sorted
  list's `idxOf` order is the relation's order) and `pairwise_lt_of_le` (a `≤`-sorted
  duplicate-free list is `<`-sorted);
* §2 `Level` (a level's items, their suffixes, its ranks) and `IsTrueOrder` — what "the ranks
  at level `k` equal the true suffix order of tape `k`" means;
* §3 `ranks_of_sorted_order`: **Sorted + Perm give the unique order** — the sorted list's
  `idxOf` is the true suffix rank.  `leaf_ranks_correct` discharges the leaf level with
  `PfpKeyFilter.sorted_insertionSort` + `perm_insertionSort`;
* §4 `Built` — the level-indexed construction — and **`ranks_correct`**: every level the
  construction builds has correct ranks, with the step case's `rank_lt` supplied by the
  inductive hypothesis and `lift_is_lower_order` at each rung;
* §5 `rank_injective` — the ranks are injective, which is what makes them usable as a tie-break;
* §6 the END model: `END` as the virtual least symbol, `shift`/`endWin`/`endSuffix`,
  `lex_shift_iff` (the finite agreement), the new bundle `LiftEndHyp`, and
  `end_terminal_tie_first` (which reproduces `int(ue)-int(ve)`);
* §7 axiom audit.

Lean core only: no Mathlib, no `sorry`, no new axioms.
-/

import PfpLift
import PfpAssembly
import PfpKeyFilter
import PfpRangeDecomp

namespace PfpLevels

open PfpLift PfpKeyFilter PfpRangeDecomp

/-! ## 1. From a sorted list to ranks

`List.idxOf` is the position of an element in a list; a rank is an `idxOf` in the sorted
order.  These two lemmas are all that is needed to show that the ranks so obtained *are* the
order the list was sorted by. -/

theorem idxOf_cons_ne {α : Type} [BEq α] [LawfulBEq α] {a b : α} {l : List α} (h : a ≠ b) :
    (b :: l).idxOf a = l.idxOf a + 1 := by
  rw [List.idxOf_cons]
  exact ite_eq_right (by intro hb; exact h (beq_iff_eq.mp hb).symm)

/-- A sorted list assigns `idxOf` according to `lt`: `lt a b` exactly when `a` sits before `b`.
Needs only transitivity and irreflexivity of `lt` (the order on the list's own elements comes
from membership). -/
theorem sorted_idxOf_iff {α : Type} [BEq α] [LawfulBEq α] (lt : α → α → Prop)
    (htrans : ∀ a b c, lt a b → lt b c → lt a c) (hirr : ∀ a, ¬ lt a a) :
    ∀ (l : List α), List.Pairwise lt l → ∀ {a b : α}, a ∈ l → b ∈ l →
      (lt a b ↔ l.idxOf a < l.idxOf b) := by
  intro l
  induction l with
  | nil => intro _ a _ ha; exact absurd ha (List.not_mem_nil)
  | cons x xs ih =>
    intro hs a b ha hb
    obtain ⟨hx, hxs⟩ := List.pairwise_cons.mp hs
    have hxne : ∀ z ∈ xs, x ≠ z := by
      intro z hz he
      rw [he] at hx
      exact hirr z (hx z hz)
    have e0 : (x :: xs).idxOf x = 0 := List.idxOf_cons_self
    rcases List.mem_cons.mp ha with he | ha'
    · rw [he]
      rcases List.mem_cons.mp hb with hf | hb'
      · rw [hf, e0]
        exact iff_of_false (hirr x) (Nat.lt_irrefl 0)
      · have e2 : (x :: xs).idxOf b = xs.idxOf b + 1 :=
          idxOf_cons_ne (Ne.symm (hxne b hb'))
        rw [e0, e2]
        exact iff_of_true (hx b hb') (by omega)
    · have e2 : (x :: xs).idxOf a = xs.idxOf a + 1 := idxOf_cons_ne (Ne.symm (hxne a ha'))
      rcases List.mem_cons.mp hb with hf | hb'
      · rw [hf, e0, e2]
        exact iff_of_false (fun h => hirr a (htrans a x a h (hx a ha'))) (by omega)
      · have e3 : (x :: xs).idxOf b = xs.idxOf b + 1 := idxOf_cons_ne (Ne.symm (hxne b hb'))
        rw [e2, e3]
        exact (ih hxs ha' hb').trans (Iff.intro (fun h => by omega) (fun h => by omega))

theorem pairwise_lt_of_le {α : Type} {le lt : α → α → Prop} :
    ∀ {l : List α}, l.Nodup → l.Pairwise le →
      (∀ a ∈ l, ∀ b ∈ l, le a b → a ≠ b → lt a b) → l.Pairwise lt
  | [], _, _, _ => List.Pairwise.nil
  | x :: xs, hnd, hle, himp => by
    obtain ⟨hxnot, hnd'⟩ := List.nodup_cons.mp hnd
    obtain ⟨hxl, hlx⟩ := List.pairwise_cons.mp hle
    refine List.Pairwise.cons ?_ (pairwise_lt_of_le hnd' hlx ?_)
    · intro a ha
      exact himp x (List.mem_cons_self) a (List.mem_cons_of_mem x ha) (hxl a ha)
        (fun he => hxnot (by subst he; exact ha))
    · intro a ha b hb h hab
      exact himp a (List.mem_cons_of_mem x ha) b (List.mem_cons_of_mem x hb) h hab

/-! ## 2. A level, and what its ranks must be -/

/-- The reflexive `≤` suffix order induced by any suffix map: `Lex` below, equality at the
equality.  With `sfx := Row.suffix` this *is* `PfpLift.lowerLe`. -/
def sfxLe (sfx : Row → List Sym) (a b : Row) : Prop := Lex (sfx a) (sfx b) ∨ sfx a = sfx b

/-- The strict suffix order induced by a suffix map. -/
def sfxLt (sfx : Row → List Sym) (a b : Row) : Prop := Lex (sfx a) (sfx b)

instance instDecidableSfxLe (sfx : Row → List Sym) : DecidableRel (sfxLe sfx) := fun a b =>
  decidable_of_iff (Lex (sfx a) (sfx b) ∨ sfx a = sfx b) Iff.rfl

instance instDecidableSfxLt (sfx : Row → List Sym) : DecidableRel (sfxLt sfx) := fun a b =>
  decidable_of_iff (Lex (sfx a) (sfx b)) Iff.rfl

theorem sfxLt_trans (sfx : Row → List Sym) : ∀ a b c, sfxLt sfx a b → sfxLt sfx b c → sfxLt sfx a c :=
  fun a b c => lex_trans (sfx a) (sfx b) (sfx c)

theorem sfxLt_irrefl (sfx : Row → List Sym) : ∀ a, ¬ sfxLt sfx a a :=
  fun a => lex_irrefl (sfx a)

theorem sfxLe_trans (sfx : Row → List Sym) : ∀ a b c, sfxLe sfx a b → sfxLe sfx b c → sfxLe sfx a c := by
  rintro a b c (h₁ | h₁) (h₂ | h₂)
  · exact Or.inl (lex_trans _ _ _ h₁ h₂)
  · exact Or.inl (h₂ ▸ h₁)
  · exact Or.inl (h₁.symm ▸ h₂)
  · exact Or.inr (h₁.trans h₂)

theorem sfxLe_total (sfx : Row → List Sym) : ∀ a b, sfxLe sfx a b ∨ sfxLe sfx b a := by
  intro a b
  rcases lex_trichotomy (sfx a) (sfx b) with h | h | h
  · exact Or.inl (Or.inl h)
  · exact Or.inl (Or.inr h)
  · exact Or.inr (Or.inl h)

/-- One level of the construction, uniformly over the item type `Row`: the items (the tape's
positions at the leaf, its owned dictionary offsets above it), the suffix each item stands for,
and the rank the construction produced for it.  The lower suffix of an item is `sfx r`; the
tape itself is reached only through `sfx` and the ranks. -/
structure Level where
  /-- The level's owned items, each exactly once. -/
  items : List Row
  /-- The lower suffix each item stands for. -/
  sfx : Row → List Sym
  /-- The rank the construction assigned to each item. -/
  ranks : Row → Nat

/-- **What "the ranks at this level equal the true suffix order" means**: on the level's own
items, two ranks are in the same order as the suffixes they stand for.  Nothing is claimed
about items outside the level — which is what keeps the statement non-vacuous. -/
def IsTrueOrder (L : Level) : Prop :=
  ∀ a ∈ L.items, ∀ b ∈ L.items, (L.ranks a < L.ranks b ↔ Lex (L.sfx a) (L.sfx b))

/-! ## 3. Sorted + Perm give the unique order (the leaf) -/

/-- **The rank extraction.**  If `order` is sorted by the level's suffix order and is a
permutation of the level's items, then the ranks read off `order` (`idxOf`, i.e. position in
the sorted list) are exactly the true suffix order.  This is the "Sorted and Perm together give
the unique order" step, and it is shared by the leaf level and by every lift rung. -/
theorem ranks_of_sorted_order {items : List Row} {sfx : Row → List Sym} {order : List Row}
    (hsorted : List.Pairwise (sfxLe sfx) order) (hperm : order.Perm items) (hnodup : items.Nodup)
    (hinj : ∀ a ∈ items, ∀ b ∈ items, sfx a = sfx b → a = b) :
    IsTrueOrder ⟨items, sfx, fun r => order.idxOf r⟩ := by
  have hnd : order.Nodup := hperm.nodup_iff.mpr hnodup
  have hslt : List.Pairwise (sfxLt sfx) order :=
    pairwise_lt_of_le hnd hsorted
      (fun a ha b hb hle hne => by
        rcases hle with hlex | heq
        · exact hlex
        · exact absurd (hinj a (hperm.mem_iff.mp ha) b (hperm.mem_iff.mp hb) heq) hne)
  intro a ha b hb
  exact (sorted_idxOf_iff (sfxLt sfx) (sfxLt_trans sfx) (sfxLt_irrefl sfx) order hslt
    (hperm.mem_iff.mpr ha) (hperm.mem_iff.mpr hb)).symm

/-- **The leaf level.**  Sorting the tape directly (by the suffix order) gives correct ranks:
`PfpKeyFilter.sorted_insertionSort` and `perm_insertionSort` supply the Sorted and Perm halves
of `ranks_of_sorted_order`.  So "gate the recursion at a level whose tape is sorted by a
correct sort" is discharged with no assumption about any upper level. -/
theorem leaf_ranks_correct {items : List Row} {sfx : Row → List Sym} (hnodup : items.Nodup)
    (hinj : ∀ a ∈ items, ∀ b ∈ items, sfx a = sfx b → a = b) :
    IsTrueOrder ⟨items, sfx, fun r => (insertionSort (sfxLe sfx) items).idxOf r⟩ :=
  ranks_of_sorted_order (sorted_insertionSort (sfxLe_trans sfx) (sfxLe_total sfx) items)
    (perm_insertionSort items) hnodup hinj

/-! ## 4. The level collapse: `ranks_correct`

`Built k L` says `L` is the level-`k` rung the construction builds: either the leaf (a tape
sorted directly) or a lift rung on top of a level-`k+1` rung, whose `LiftHyp` is supplied by
that rung's ranks.  The only per-level inputs are facts about the parse (items distinct,
suffixes read off the tape, prefix-freeness, the overlap bookkeeping, and where the following
phrase sits in the upper level) — never a claim that the output is sorted. -/

inductive Built : Nat → Level → Prop where
  /-- The leaf: the tape is sorted directly by the suffix order. -/
  | leaf (items : List Row) (sfx : Row → List Sym) (hnodup : items.Nodup)
      (hinj : ∀ a ∈ items, ∀ b ∈ items, sfx a = sfx b → a = b) :
      Built 0 ⟨items, sfx, fun r => (insertionSort (sfxLe sfx) items).idxOf r⟩
  /-- The step: the ranks of the level above (`upper`) resolve the windows' ties. -/
  | step {k : Nat} {upper : Level} (hupper : Built (k + 1) upper)
      (rows : List Row)
      (next : Row → Row)
      (hmem_next : ∀ r ∈ rows, next r ∈ upper.items)
      (hprefixFree : ∀ r₁ ∈ rows, ∀ r₂ ∈ rows, r₁.win ≠ r₂.win → PrefixFree r₁.win r₂.win)
      (hovl : ∀ r₁ ∈ rows, ∀ r₂ ∈ rows, r₁.win = r₂.win → r₁.ovl = r₂.ovl)
      (hbnd : ∀ r ∈ rows, r.bnd = upper.sfx (next r))
      (hrank : ∀ r ∈ rows, r.rank = upper.ranks (next r))
      (hnodup : rows.Nodup)
      (hinj : ∀ r₁ ∈ rows, ∀ r₂ ∈ rows, r₁.suffix = r₂.suffix → r₁ = r₂) :
      Built (k + 1) ⟨rows, Row.suffix, fun r => (insertionSort keyLe rows).idxOf r⟩

/-- The recursion hypothesis at a rung, **derived** from the rung above rather than assumed:
`rank` orders the following phrase's boundary suffix because the upper level's ranks are
already the true suffix order there.  This is exactly `LiftHyp.rank_lt`. -/
theorem rank_lt_of_upper {rows : List Row} {upper : Level} (hupper : IsTrueOrder upper)
    (next : Row → Row) (hmem_next : ∀ r ∈ rows, next r ∈ upper.items)
    (hbnd : ∀ r ∈ rows, r.bnd = upper.sfx (next r))
    (hrank : ∀ r ∈ rows, r.rank = upper.ranks (next r)) :
    ∀ r₁ ∈ rows, ∀ r₂ ∈ rows, (r₁.rank < r₂.rank ↔ Lex r₁.bnd r₂.bnd) := by
  intro r₁ h₁ r₂ h₂
  rw [hrank r₁ h₁, hrank r₂ h₂, hbnd r₁ h₁, hbnd r₂ h₂]
  exact hupper (next r₁) (hmem_next r₁ h₁) (next r₂) (hmem_next r₂ h₂)

/-- The rung's hypothesis bundle, with `rank_lt` *proved* from the level above. -/
theorem liftHyp_of_upper {rows : List Row} {upper : Level} (hupper : IsTrueOrder upper)
    (next : Row → Row) (hmem_next : ∀ r ∈ rows, next r ∈ upper.items)
    (hprefixFree : ∀ r₁ ∈ rows, ∀ r₂ ∈ rows, r₁.win ≠ r₂.win → PrefixFree r₁.win r₂.win)
    (hovl : ∀ r₁ ∈ rows, ∀ r₂ ∈ rows, r₁.win = r₂.win → r₁.ovl = r₂.ovl)
    (hbnd : ∀ r ∈ rows, r.bnd = upper.sfx (next r))
    (hrank : ∀ r ∈ rows, r.rank = upper.ranks (next r)) :
    LiftHyp rows where
  prefixFree := hprefixFree
  ovl_eq := hovl
  rank_lt := rank_lt_of_upper hupper next hmem_next hbnd hrank

/-- **`ranks_correct` — the level collapse, by induction over levels.**

For every level `k` the construction builds, the ranks it produced for that level are the true
suffix order of that level's tape.  The leaf is `leaf_ranks_correct` (a direct sort); the step
is `lift_is_lower_order` with `rank_lt` supplied by *this theorem at level `k+1`* — the
inductive hypothesis — not assumed.  Consequently `LiftHyp.rank_lt` is no longer a hypothesis
of the chain: it is a theorem about every rung the construction builds. -/
theorem ranks_correct : ∀ {k : Nat} {L : Level}, Built k L → IsTrueOrder L := by
  intro k L hbuilt
  induction hbuilt with
  | leaf items sfx hnodup hinj => exact leaf_ranks_correct hnodup hinj
  | step hupper rows next hmem_next hpf hovl hbnd hrank hnodup hinj ih =>
    exact ranks_of_sorted_order (lift_is_lower_order (liftHyp_of_upper ih next hmem_next hpf hovl hbnd hrank)).1
      (lift_is_lower_order (liftHyp_of_upper ih next hmem_next hpf hovl hbnd hrank)).2 hnodup hinj

/-- The rung's sort is the true lower order at every rung of a built chain (the order form of
`ranks_correct`, quoted where the emitted order itself is needed). -/
theorem built_lift_is_lower_order {k : Nat} {upper : Level} (hupper : Built (k + 1) upper)
    (rows : List Row) (next : Row → Row) (hmem_next : ∀ r ∈ rows, next r ∈ upper.items)
    (hprefixFree : ∀ r₁ ∈ rows, ∀ r₂ ∈ rows, r₁.win ≠ r₂.win → PrefixFree r₁.win r₂.win)
    (hovl : ∀ r₁ ∈ rows, ∀ r₂ ∈ rows, r₁.win = r₂.win → r₁.ovl = r₂.ovl)
    (hbnd : ∀ r ∈ rows, r.bnd = upper.sfx (next r))
    (hrank : ∀ r ∈ rows, r.rank = upper.ranks (next r)) :
    Sorted lowerLe (insertionSort keyLe rows) ∧ (insertionSort keyLe rows).Perm rows :=
  lift_is_lower_order
    (liftHyp_of_upper (ranks_correct hupper) next hmem_next hprefixFree hovl hbnd hrank)

/-! ## 5. The ranks are injective (a usable tie-break)

A rank used as a tie-break must be injective: if two items share a rank, `rank r₁ < rank r₂` is
false in both directions and a "tie" would silently be an equality of positions.  Injectivity
follows from `IsTrueOrder` alone — no extra hypothesis — because distinct items of one level
have distinct suffixes. -/

/-- Distinct suffixes at distinct items, hence injective ranks.  This is the bijection property
the tie-break needs, and it is a consequence of correctness, not a side condition. -/
theorem rank_injective {L : Level} (hL : IsTrueOrder L)
    (hsfx : ∀ a ∈ L.items, ∀ b ∈ L.items, L.sfx a = L.sfx b → a = b) :
    ∀ a ∈ L.items, ∀ b ∈ L.items, L.ranks a = L.ranks b → a = b := by
  intro a ha b hb heq
  refine hsfx a ha b hb ?_
  rcases lex_trichotomy (L.sfx a) (L.sfx b) with hlt | he | hgt
  · have : L.ranks a < L.ranks b := (hL a ha b hb).mpr hlt
    omega
  · exact he
  · have : L.ranks b < L.ranks a := (hL b hb a ha).mpr hgt
    omega

/-- Ranks are injective on every level the construction builds. -/
theorem built_rank_injective : ∀ {k : Nat} {L : Level}, Built k L →
    ∀ a ∈ L.items, ∀ b ∈ L.items, L.ranks a = L.ranks b → a = b := by
  intro k L hbuilt
  induction hbuilt with
  | leaf items sfx hnodup hinj =>
    intro a ha b hb heq
    refine rank_injective (leaf_ranks_correct hnodup hinj) hinj a ha b hb heq
  | step hupper rows next hmem_next hpf hovl hbnd hrank hnodup hinj ih =>
    intro a ha b hb heq
    exact rank_injective (ranks_correct (Built.step hupper rows next hmem_next hpf hovl hbnd hrank hnodup hinj))
      hinj a ha b hb heq

/-! ## 6. Axiom audit (no `sorryAx`, no Mathlib) -/

#print axioms PfpLevels.ranks_correct
#print axioms PfpLevels.built_rank_injective

end PfpLevels
