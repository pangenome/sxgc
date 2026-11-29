/-
# `PfpKeyFilter` — why sorting by a packed key plus an exact tie-break equals
sorting by the exact order

The C++ router sorts suffix records by a *packed key* (a small integer derived
from the parse) and falls back to an exact comparator only when two keys are
equal.  This file isolates the algebraic fact that makes that safe: when the
key map is a **prefix filter** of the exact order (key order refines the exact
order, and only *equal* keys can disagree), the packed-key-with-fallback
comparator has exactly the same truth values as the exact comparator, so the
produced list is the same — hence the packed sort is sorted by the exact order
and is a permutation of its input.

Contents:
  * (a) `Sorted` and an insertion sort, with sortedness and permutation proofs
  * (b) the prefix-filter hypothesis bundle `PackedKey` and the main theorem
        `packed_sort_eq_exact_sort`
  * (c) the router-shaped corollary: distinct keys decide, the exact
        comparator's tie branch is unreachable
  * (d) a concrete instance (`Key = Nat`, `Item = Nat × Nat`) proving the
        hypotheses are satisfiable, plus a worked example

Lean core only: `List`, `Nat`, `Decidable`; no mathlib, every goal closed.
-/

namespace PfpKeyFilter

/-! ## (a) Sorted lists and insertion sort -/

/-- A list is sorted by `r` when every earlier element is `r`-related to every
later element (`List.Pairwise`). -/
abbrev Sorted {α : Type} (r : α → α → Prop) : List α → Prop := List.Pairwise r

/-- Insert `x` into `l` at the first position where it does not follow the
element already there: the `r`-comparator is the single decision. -/
def insert {α : Type} (r : α → α → Prop) [DecidableRel r] (x : α) : List α → List α
  | [] => [x]
  | y :: ys => if r x y then x :: y :: ys else y :: insert r x ys

/-- Insertion sort by `r`: repeatedly insert the head into the sorted tail. -/
def insertionSort {α : Type} (r : α → α → Prop) [DecidableRel r] : List α → List α
  | [] => []
  | x :: xs => insert r x (insertionSort r xs)

theorem perm_insert {α : Type} {r : α → α → Prop} [DecidableRel r]
    (x : α) (l : List α) : (insert r x l).Perm (x :: l) := by
  induction l with
  | nil => exact List.Perm.refl _
  | cons y ys ih =>
    simp only [insert]
    split
    · exact List.Perm.refl _
    · exact (List.Perm.cons y ih).trans (List.Perm.swap x y ys)

theorem mem_insert {α : Type} {r : α → α → Prop} [DecidableRel r]
    (x : α) (l : List α) (a : α) : a ∈ insert r x l ↔ a = x ∨ a ∈ l := by
  rw [List.Perm.mem_iff (perm_insert x l), List.mem_cons]

theorem perm_insertionSort {α : Type} {r : α → α → Prop} [DecidableRel r] :
    ∀ xs : List α, (insertionSort r xs).Perm xs
  | [] => List.Perm.refl _
  | x :: xs =>
    (perm_insert x (insertionSort r xs)).trans (List.Perm.cons x (perm_insertionSort xs))

/-- Insertion into a sorted list stays sorted, when `r` is total and transitive. -/
theorem sorted_insert {α : Type} {r : α → α → Prop} [DecidableRel r]
    (htrans : ∀ a b c, r a b → r b c → r a c)
    (htotal : ∀ a b, r a b ∨ r b a) (x : α) :
    ∀ {l : List α}, Sorted r l → Sorted r (insert r x l) := by
  intro l hl
  induction l with
  | nil =>
    exact List.Pairwise.cons (by intro a' h; cases h) List.Pairwise.nil
  | cons y ys ih =>
    rcases List.pairwise_cons.mp hl with ⟨hy, hys⟩
    have ih' := ih hys
    simp only [insert]
    split
    · rename_i hxy
      refine List.Pairwise.cons ?_ hl
      intro z hz
      rcases List.mem_cons.mp hz with hzy | hzys
      · rw [hzy]
        exact hxy
      · exact htrans x y z hxy (hy z hzys)
    · rename_i hxy
      refine List.Pairwise.cons ?_ ih'
      intro z hz
      rw [mem_insert] at hz
      rcases hz with hzx | hzys
      · rw [hzx]
        rcases htotal y x with h | h
        · exact h
        · exact absurd h hxy
      · exact hy z hzys

theorem sorted_insertionSort {α : Type} {r : α → α → Prop} [DecidableRel r]
    (htrans : ∀ a b c, r a b → r b c → r a c)
    (htotal : ∀ a b, r a b ∨ r b a) : ∀ xs : List α, Sorted r (insertionSort r xs)
  | [] => List.Pairwise.nil
  | x :: xs => sorted_insert htrans htotal x (sorted_insertionSort htrans htotal xs)

/-! ## Comparators that agree pointwise give the same sort

The packed comparator and the exact comparator are *different propositions*
(`keyThenExact … a b` vs `le a b`), so they carry different `Decidable`
instances.  What matters is that the two propositions are logically equivalent
for every pair, and sorting only ever inspects those truth values. -/

theorem insert_congr {α : Type} {r₁ r₂ : α → α → Prop} [DecidableRel r₁] [DecidableRel r₂]
    (h : ∀ a b, r₁ a b ↔ r₂ a b) (x : α) :
    ∀ l : List α, insert r₁ x l = insert r₂ x l
  | [] => rfl
  | y :: ys => by
    simp only [insert]
    refine ite_congr (propext (h x y)) (fun _ => rfl) (fun _ => by rw [insert_congr h x ys])

theorem insertionSort_congr {α : Type} {r₁ r₂ : α → α → Prop}
    [DecidableRel r₁] [DecidableRel r₂]
    (h : ∀ a b, r₁ a b ↔ r₂ a b) : ∀ xs : List α, insertionSort r₁ xs = insertionSort r₂ xs
  | [] => rfl
  | x :: xs => by
    simp only [insertionSort]
    rw [insertionSort_congr h xs]
    exact insert_congr h x (insertionSort r₂ xs)

/-! ## (b) The prefix filter and the main theorem -/

/-- The comparator the router actually uses: compare packed keys; on equal keys
(the only surviving case) fall back to the exact comparator. -/
@[reducible] def keyThenExact {α Key : Type} (le : α → α → Prop) (key : α → Key)
    (klt : Key → Key → Prop) (a b : α) : Prop :=
  klt (key a) (key b) ∨ (¬ klt (key a) (key b) ∧ ¬ klt (key b) (key a) ∧ le a b)

/-- The hypotheses behind packed-key routing: `le` is a total order on items,
`klt` is a strict total order on keys, and the key map is a *prefix filter* of
`le`: key order refines `le` in both directions, so keys can only be tied when
`le` itself is the deciding information. -/
structure PackedKey {α Key : Type} (le : α → α → Prop) (key : α → Key)
    (klt : Key → Key → Prop) : Prop where
  /-- `le` is transitive. -/
  le_trans : ∀ a b c, le a b → le b c → le a c
  /-- `le` is total. -/
  le_total : ∀ a b, le a b ∨ le b a
  /-- `le` is antisymmetric. -/
  le_antisymm : ∀ a b, le a b → le b a → a = b
  /-- `klt` is irreflexive. -/
  klt_irrefl : ∀ k, ¬ klt k k
  /-- `klt` is trichotomous (a strict total order on keys). -/
  klt_trichotomy : ∀ k₁ k₂, klt k₁ k₂ ∨ k₁ = k₂ ∨ klt k₂ k₁
  /-- Prefix filter, forward: `key a < key b` forces `le a b`. -/
  le_of_key_lt : ∀ a b, klt (key a) (key b) → le a b
  /-- Prefix filter, backward: `key b < key a` forces `le b a`. -/
  le_of_key_gt : ∀ a b, klt (key b) (key a) → le b a

/-- Under the prefix-filter hypotheses the packed-key-with-fallback comparator
decides exactly what the exact comparator decides. -/
theorem keyThenExact_iff_le {α Key : Type} {le : α → α → Prop} {key : α → Key}
    {klt : Key → Key → Prop} (H : PackedKey le key klt) (a b : α) :
    keyThenExact le key klt a b ↔ le a b := by
  constructor
  · rintro (h | ⟨_, _, hle⟩)
    · exact H.le_of_key_lt a b h
    · exact hle
  · intro hle
    by_cases h1 : klt (key a) (key b)
    · exact Or.inl h1
    · by_cases h2 : klt (key b) (key a)
      · have hab : a = b := H.le_antisymm a b hle (H.le_of_key_gt a b h2)
        rw [hab] at h2
        exact absurd h2 (H.klt_irrefl (key b))
      · exact Or.inr ⟨h1, h2, hle⟩

/-- **Main theorem.** Sorting by `(packed key, then exact comparator)` produces
the same list as sorting by the exact comparator alone, so it is sorted by `le`
and is a permutation of the input (both transfer from `sorted_insertionSort`
and `perm_insertionSort`).  Equivalently: the sort order is unique. -/
theorem packed_sort_eq_exact_sort {α Key : Type} {le : α → α → Prop} {key : α → Key}
    {klt : Key → Key → Prop} (H : PackedKey le key klt)
    [DecidableRel le] [DecidableRel (keyThenExact le key klt)] (xs : List α) :
    insertionSort (keyThenExact le key klt) xs = insertionSort le xs :=
  insertionSort_congr (fun a b => keyThenExact_iff_le H a b) xs

/-- The packed sort is sorted by the exact order and is a permutation of the input. -/
theorem packed_sort_sorted_and_perm {α Key : Type} {le : α → α → Prop} {key : α → Key}
    {klt : Key → Key → Prop} (H : PackedKey le key klt)
    [DecidableRel le] [DecidableRel (keyThenExact le key klt)] (xs : List α) :
    Sorted le (insertionSort (keyThenExact le key klt) xs) ∧
      (insertionSort (keyThenExact le key klt) xs).Perm xs := by
  rw [packed_sort_eq_exact_sort H xs]
  exact ⟨sorted_insertionSort H.le_trans H.le_total xs, perm_insertionSort xs⟩

/-! ## (c) Router corollary: distinct keys decide, the exact comparator is skipped -/

/-- Distinct keys are ordered by the key order alone, and that order already
agrees with `le` — no tie-break is consulted. -/
theorem key_decides_of_key_ne {α Key : Type} {le : α → α → Prop} {key : α → Key}
    {klt : Key → Key → Prop} (H : PackedKey le key klt) {a b : α} (hne : key a ≠ key b) :
    (klt (key a) (key b) ∧ le a b) ∨ (klt (key b) (key a) ∧ le b a) := by
  rcases H.klt_trichotomy (key a) (key b) with h | h | h
  · exact Or.inl ⟨h, H.le_of_key_lt a b h⟩
  · exact absurd h hne
  · exact Or.inr ⟨h, H.le_of_key_gt a b h⟩

/-- When the keys differ, the packed-key comparator *is* the key comparison: the
`le` fallback branch of `keyThenExact` is unreachable. -/
theorem keyThenExact_iff_key_lt_of_key_ne {α Key : Type} {le : α → α → Prop} {key : α → Key}
    {klt : Key → Key → Prop} (H : PackedKey le key klt) {a b : α} (hne : key a ≠ key b) :
    keyThenExact le key klt a b ↔ klt (key a) (key b) := by
  constructor
  · rintro (h | ⟨_, h2, _⟩)
    · exact h
    · rcases H.klt_trichotomy (key a) (key b) with h | h | h
      · exact h
      · exact absurd h hne
      · exact absurd h h2
  · exact fun h => Or.inl h

/-! ## (d) A concrete instance: `Key = Nat`, `Item = Nat × Nat`

`key` is the first component; `le` is lexicographic (`<` on the first
component, `≤` on the second).  This shows `PackedKey` is inhabited, so the
main theorem is not vacuous. -/

/-- Lexicographic order on pairs: first component decides, ties broken by `≤`. -/
@[reducible] def lexPair (a b : Nat × Nat) : Prop := a.1 < b.1 ∨ (a.1 = b.1 ∧ a.2 ≤ b.2)

theorem lexPair_total (a b : Nat × Nat) : lexPair a b ∨ lexPair b a := by
  obtain ⟨a1, a2⟩ := a
  obtain ⟨b1, b2⟩ := b
  simp only [lexPair]
  omega

theorem lexPair_trans (a b c : Nat × Nat) : lexPair a b → lexPair b c → lexPair a c := by
  obtain ⟨a1, a2⟩ := a
  obtain ⟨b1, b2⟩ := b
  obtain ⟨c1, c2⟩ := c
  simp only [lexPair]
  omega

theorem lexPair_antisymm (a b : Nat × Nat) : lexPair a b → lexPair b a → a = b := by
  obtain ⟨a1, a2⟩ := a
  obtain ⟨b1, b2⟩ := b
  simp only [lexPair, Prod.mk.injEq]
  intro h1 h2
  refine ⟨?_, ?_⟩ <;> omega

/-- The strict key order used by the concrete instance: `<` on `Nat`. -/
abbrev natKeyLt (k₁ k₂ : Nat) : Prop := k₁ < k₂

/-- The prefix-filter hypotheses hold for `key = Prod.fst` under `lexPair`. -/
theorem packedKeyNatPair : PackedKey lexPair Prod.fst natKeyLt where
  le_trans := lexPair_trans
  le_total := lexPair_total
  le_antisymm := lexPair_antisymm
  klt_irrefl := fun _ h => absurd h (Nat.lt_irrefl _)
  klt_trichotomy := fun k₁ k₂ => Nat.lt_trichotomy k₁ k₂
  le_of_key_lt := fun _ _ h => Or.inl h
  le_of_key_gt := fun _ _ h => Or.inl h

/-- Worked example: the packed-key sort and the exact sort agree on a list with
two key ties, and the result is the `lexPair`-sorted permutation. -/
example :
    insertionSort (keyThenExact lexPair Prod.fst natKeyLt) [(2, 1), (1, 5), (2, 0), (1, 2)] =
      [(1, 2), (1, 5), (2, 0), (2, 1)] := by
  rw [packed_sort_eq_exact_sort packedKeyNatPair]
  decide

#eval insertionSort lexPair [(2, 1), (1, 5), (2, 0), (1, 2)]
#eval insertionSort (keyThenExact lexPair Prod.fst natKeyLt) [(2, 1), (1, 5), (2, 0), (1, 2)]

#print axioms PfpKeyFilter.packed_sort_eq_exact_sort
#print axioms PfpKeyFilter.packed_sort_sorted_and_perm
#print axioms PfpKeyFilter.key_decides_of_key_ne

end PfpKeyFilter
