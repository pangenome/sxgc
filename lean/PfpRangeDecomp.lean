/-
# PfpRangeDecomp — count-based ranges are contiguous sorted blocks

The row producer of the tape reader does not sort the whole corpus as one object. It sizes
*bounded key ranges* by exact counts and sorts each range on its own, then concatenates the
range results in key order. That schedule is only sound if, for the order the ranges are keyed
by, (i) each range is a *contiguous block* of the global order and (ii) the per-range sorted
results concatenate to the global order.

This file proves exactly that for the PFP-style keys: a range key is a symbol sequence `p`, a
range is a set of rows of the form `p ++ t` (rows sharing the prefix `p`), and the key set is
*prefix-free* — no key is a prefix of another. Nothing here is an assumption about a particular
trigger or hash: prefix-freeness is the sole hypothesis, so the theorem transfers to any
construction that establishes it.

Contents

* §1 `Lex`, strict lexicographic order on `List Nat` (first differing symbol; a proper prefix is
  smaller), with irreflexivity, transitivity and trichotomy: a total order on finite sequences.
* §2 prefix machinery (`IsPrefix`, `PrefixFree`) and **(b) the crucial lemma**
  `prefixFree_ranges_separated`: two prefix-free keys order *all* of their rows the same way, so
  the ranges are contiguous blocks of the global order.
* §3 **(c)** `pairwise_concat` / `concat_sorts_union`: concatenating the sorted rows of ordered
  ranges yields a sorted list that is a permutation of the whole row set.
* §4 **(a)** recapped at the level of keys: `range_below_of_key_lex` turns a key comparison into a
  comparison of every row of one range against every row of the other.
* §5 **(d)** a worked instance: three rows, two ranges, every hypothesis discharged.

Lean core only (no Mathlib).
-/

namespace PfpRangeDecomp

/-! ## 1. Lexicographic order on finite symbol sequences -/

/-- Strict lexicographic order on symbol sequences: the first differing symbol decides, and a
proper prefix is smaller than its extension. (The last clause is what makes a range of rows
sharing the prefix `p` sit *below* every extension of a key that continues past `p`.) -/
def Lex : List Nat → List Nat → Prop
  | [], [] => False
  | [], _ :: _ => True
  | _ :: _, [] => False
  | a :: as, b :: bs => a < b ∨ (a = b ∧ Lex as bs)

theorem lex_cons_cons {a : Nat} {as : List Nat} {b : Nat} {bs : List Nat} :
    Lex (a :: as) (b :: bs) ↔ a < b ∨ (a = b ∧ Lex as bs) := Iff.rfl

theorem lex_nil_cons (b : Nat) (bs : List Nat) : Lex [] (b :: bs) := trivial

theorem not_lex_cons_nil (a : Nat) (as : List Nat) : ¬ Lex (a :: as) [] := fun h => h

/-- **(a)** Irreflexivity. -/
theorem lex_irrefl (a : List Nat) : ¬ Lex a a := by
  induction a with
  | nil => intro h; exact h
  | cons x xs ih =>
    intro h
    rcases lex_cons_cons.mp h with hlt | ⟨_, hrec⟩
    · exact Nat.lt_irrefl x hlt
    · exact ih hrec

/-- **(a)** Transitivity. -/
theorem lex_trans : ∀ (a b c : List Nat), Lex a b → Lex b c → Lex a c := by
  intro a
  induction a with
  | nil =>
    intro b c h1 h2
    cases b with
    | nil =>
      cases c with
      | nil => exact h1
      | cons z zs => exact trivial
    | cons y ys =>
      cases c with
      | nil => exact absurd h2 (not_lex_cons_nil y ys)
      | cons z zs => exact trivial
  | cons x xs ih =>
    intro b c h1 h2
    cases b with
    | nil => exact absurd h1 (not_lex_cons_nil x xs)
    | cons y ys =>
      cases c with
      | nil => exact absurd h2 (not_lex_cons_nil y ys)
      | cons z zs =>
        rcases lex_cons_cons.mp h1 with h1a | ⟨h1b, h1r⟩
        · rcases lex_cons_cons.mp h2 with h2a | ⟨h2b, _⟩
          · exact lex_cons_cons.mpr (Or.inl (Nat.lt_trans h1a h2a))
          · exact lex_cons_cons.mpr (Or.inl (h2b ▸ h1a))
        · rcases lex_cons_cons.mp h2 with h2a | ⟨h2b, h2r⟩
          · exact lex_cons_cons.mpr (Or.inl (h1b ▸ h2a))
          · exact lex_cons_cons.mpr (Or.inr ⟨h1b.trans h2b, ih ys zs h1r h2r⟩)

/-- **(a)** Trichotomy: `Lex` is total on finite symbol sequences. -/
theorem lex_trichotomy (a : List Nat) : ∀ b : List Nat, Lex a b ∨ a = b ∨ Lex b a := by
  induction a with
  | nil =>
    intro b
    cases b with
    | nil => exact Or.inr (Or.inl rfl)
    | cons y ys => exact Or.inl trivial
  | cons x xs ih =>
    intro b
    cases b with
    | nil => exact Or.inr (Or.inr trivial)
    | cons y ys =>
      rcases Nat.lt_trichotomy x y with hlt | heq | hgt
      · exact Or.inl (lex_cons_cons.mpr (Or.inl hlt))
      · subst heq
        rcases ih ys with h | h | h
        · exact Or.inl (lex_cons_cons.mpr (Or.inr ⟨rfl, h⟩))
        · exact Or.inr (Or.inl (by rw [h]))
        · exact Or.inr (Or.inr (lex_cons_cons.mpr (Or.inr ⟨rfl, h⟩)))
      · exact Or.inr (Or.inr (lex_cons_cons.mpr (Or.inl hgt)))

/-- **(a)** The two-element form used to discharge concrete pieces. -/
theorem pairwise_lex_pair {x y : List Nat} : List.Pairwise Lex [x, y] ↔ Lex x y := by
  rw [List.pairwise_cons]
  simp

/-! ## 2. Prefixes, prefix-free keys, and contiguity of the ranges -/

/-- `p` is a (not necessarily proper) prefix of `q`. -/
def IsPrefix (p q : List Nat) : Prop := ∃ r, q = p ++ r

theorem isPrefix_nil (q : List Nat) : IsPrefix [] q := ⟨q, (List.nil_append q).symm⟩

theorem isPrefix_refl (p : List Nat) : IsPrefix p p := ⟨[], (List.append_nil p).symm⟩

theorem isPrefix_cons {a : Nat} {as bs : List Nat} (h : IsPrefix as bs) :
    IsPrefix (a :: as) (a :: bs) := by
  obtain ⟨r, hr⟩ := h
  exact ⟨r, by rw [hr, List.cons_append]⟩

/-- Prefix-freeness of two range keys: neither is a prefix of the other. Because `IsPrefix` is
reflexive this also forces the keys to be distinct (`prefixFree_ne`). -/
def PrefixFree (p q : List Nat) : Prop := ¬ IsPrefix p q ∧ ¬ IsPrefix q p

theorem prefixFree_symm {p q : List Nat} (h : PrefixFree p q) : PrefixFree q p := ⟨h.2, h.1⟩

theorem prefixFree_ne {p q : List Nat} (h : PrefixFree p q) : p ≠ q := by
  intro hpq
  subst hpq
  exact h.2 (isPrefix_refl p)

theorem prefixFree_cons {a b : Nat} {as bs : List Nat} (h : PrefixFree (a :: as) (b :: bs))
    (hab : a = b) : PrefixFree as bs := by
  subst hab
  exact ⟨fun hpre => h.1 (isPrefix_cons hpre), fun hpre => h.2 (isPrefix_cons hpre)⟩

/-- A prefix is never longer than the word it prefixes. -/
theorem length_le_of_isPrefix {p q : List Nat} (h : IsPrefix p q) : p.length ≤ q.length := by
  obtain ⟨r, hr⟩ := h
  rw [hr, List.length_append]
  exact Nat.le_add_right _ _

/-- A prefix that already exhausts the word is the word. -/
theorem eq_of_isPrefix_of_length_le {p q : List Nat} (h : IsPrefix p q)
    (hlen : q.length ≤ p.length) : p = q := by
  obtain ⟨r, hr⟩ := h
  have hnil : r = [] := by
    rw [hr, List.length_append] at hlen
    exact List.eq_nil_of_length_eq_zero (by omega)
  rw [hr, hnil, List.append_nil]

/-- Keys of equal length that are not equal are prefix-free: neither can prefix the other. -/
theorem prefixFree_of_ne_of_length_eq {p q : List Nat} (hne : p ≠ q) (hlen : p.length = q.length) :
    PrefixFree p q := by
  refine ⟨fun h => hne (eq_of_isPrefix_of_length_le h (by omega)),
    fun h => hne (eq_of_isPrefix_of_length_le h (by omega)).symm⟩

/-- The comparison of two rows under prefix-free keys is the comparison of the keys themselves:
appending tails cannot change the verdict, because the keys already differ before either ends. -/
theorem lex_append_iff_of_prefixFree : ∀ (p q t u : List Nat), PrefixFree p q →
    (Lex (p ++ t) (q ++ u) ↔ Lex p q) := by
  intro p
  induction p with
  | nil =>
    intro q t u h
    exact absurd (isPrefix_nil q) h.1
  | cons a as ih =>
    intro q t u h
    cases q with
    | nil => exact absurd (isPrefix_nil (a :: as)) h.2
    | cons b bs =>
      rw [List.cons_append, List.cons_append, lex_cons_cons, lex_cons_cons]
      rcases Nat.lt_trichotomy a b with hlt | heq | hgt
      · exact iff_of_true (Or.inl hlt) (Or.inl hlt)
      · subst heq
        have hrec := ih bs t u (prefixFree_cons h rfl)
        constructor
        · rintro (hbad | ⟨_, hx⟩)
          · exact absurd hbad (Nat.lt_irrefl a)
          · exact Or.inr ⟨rfl, hrec.mp hx⟩
        · rintro (hbad | ⟨_, hx⟩)
          · exact absurd hbad (Nat.lt_irrefl a)
          · exact Or.inr ⟨rfl, hrec.mpr hx⟩
      · have hnb : ¬ a < b := by omega
        have hne : ¬ a = b := by omega
        constructor
        · rintro (hx | ⟨hx, _⟩)
          · exact absurd hx hnb
          · exact absurd hx hne
        · rintro (hx | ⟨hx, _⟩)
          · exact absurd hx hnb
          · exact absurd hx hne

/-- **(b) The crucial lemma — the ranges are contiguous blocks of the global order.**  For two
prefix-free keys `p` and `q`, either every row prefixed by `p` is below every row prefixed by `q`,
or the other way round. No interleaving is possible, so a range is never split by rows of a
different range and the ranges may be emitted one after another. -/
theorem prefixFree_ranges_separated (p q : List Nat) (h : PrefixFree p q) :
    (∀ t u : List Nat, Lex (p ++ t) (q ++ u)) ∨
      (∀ t u : List Nat, Lex (q ++ u) (p ++ t)) := by
  have hne : p ≠ q := prefixFree_ne h
  rcases lex_trichotomy p q with hlt | heq | hgt
  · exact Or.inl (fun t u => (lex_append_iff_of_prefixFree p q t u h).mpr hlt)
  · exact absurd heq hne
  · exact Or.inr (fun t u => (lex_append_iff_of_prefixFree q p u t (prefixFree_symm h)).mpr hgt)

/-- **(a) at the level of keys**: rows of a range keyed by the smaller of two prefix-free keys are
below rows of the range keyed by the larger one. -/
theorem range_below_of_key_lex {k₁ k₂ : List Nat} (h : PrefixFree k₁ k₂) (hlt : Lex k₁ k₂)
    {t u : List Nat} : Lex (k₁ ++ t) (k₂ ++ u) :=
  (lex_append_iff_of_prefixFree k₁ k₂ t u h).mpr hlt

/-! ## 3. Concatenating the sorted ranges in key order -/

/-- Every row of the piece `p` lies below every row of the piece `q`. -/
def Below (p q : List (List Nat)) : Prop := ∀ x ∈ p, ∀ y ∈ q, Lex x y

/-- **(c) step 1**: sorted pieces whose rows are separated concatenate to a sorted list. The
separation hypothesis is exactly what (b) supplies for consecutive prefix ranges. -/
theorem pairwise_concat (pieces : List (List (List Nat)))
    (hsorted : ∀ p ∈ pieces, List.Pairwise Lex p)
    (hsep : List.Pairwise Below pieces) :
    List.Pairwise Lex pieces.flatten := by
  induction pieces with
  | nil => exact List.Pairwise.nil
  | cons p rest ih =>
    rw [List.flatten_cons, List.pairwise_append]
    refine ⟨hsorted p List.mem_cons_self, ?_, ?_⟩
    · exact ih (fun q hq => hsorted q (List.mem_cons_of_mem p hq))
        (List.pairwise_cons.mp hsep).2
    · intro x hx y hy
      obtain ⟨q, hq, hyq⟩ := List.mem_flatten.mp hy
      exact (List.pairwise_cons.mp hsep).1 q hq x hx y hyq

/-- Splitting a list by a decidable test and its negation: the two pieces together are the whole
list. This is the permutation content of "the ranges partition the row set" — no row is lost and
none is counted twice. -/
theorem perm_filter_append_filter_not (p : List Nat → Bool) (items : List (List Nat)) :
    (items.filter p ++ items.filter (fun x => !(p x))).Perm items := by
  induction items with
  | nil => exact List.Perm.nil
  | cons x xs ih =>
    cases hpx : p x with
    | true =>
      have h1 : (x :: xs).filter p = x :: xs.filter p := List.filter_cons_of_pos hpx
      have h2 : (x :: xs).filter (fun y => !(p y)) = xs.filter (fun y => !(p y)) :=
        List.filter_cons_of_neg (by simp [hpx])
      rw [h1, h2, List.cons_append]
      exact List.Perm.cons x ih
    | false =>
      have h1 : (x :: xs).filter p = xs.filter p := List.filter_cons_of_neg (by simp [hpx])
      have h2 : (x :: xs).filter (fun y => !(p y)) = x :: xs.filter (fun y => !(p y)) :=
        List.filter_cons_of_pos (by simp [hpx])
      rw [h1, h2]
      exact List.Perm.trans List.perm_middle (List.Perm.cons x ih)

/-- **(c)** Concatenating the per-range sorted row lists in key order yields a sorted list that is
a permutation of the whole row set: the rows come back sorted, all of them, once each. -/
theorem concat_sorts_union (items : List (List Nat)) (pieces : List (List (List Nat)))
    (hperm : pieces.flatten.Perm items)
    (hsorted : ∀ p ∈ pieces, List.Pairwise Lex p)
    (hsep : List.Pairwise Below pieces) :
    List.Pairwise Lex pieces.flatten ∧ pieces.flatten.Perm items :=
  ⟨pairwise_concat pieces hsorted hsep, hperm⟩

/-! ## 4. A worked instance: three rows, two ranges

Rows `[1,0]`, `[1,2]`, `[2,0]`; keys `[1]` and `[2]`. The `[1]`-range holds the first two rows,
the `[2]`-range the last one. The hypotheses of `concat_sorts_union` are discharged from the
prefix structure, not assumed: `[1]` and `[2]` are prefix-free (equal length, distinct), so (b)
orders the two ranges, and the split is a filter/negation split, so the rows are partitioned. -/

/-- Range key of the first range. -/
def exKey₁ : List Nat := [1]

/-- Range key of the second range. -/
def exKey₂ : List Nat := [2]

/-- The row set. -/
def exRows : List (List Nat) := [[1, 0], [1, 2], [2, 0]]

/-- The `[1]`-range: the rows whose item carries the prefix `[1]`. -/
def exRange₁ : List (List Nat) := exRows.filter (fun x => List.isPrefixOf exKey₁ x)

/-- The rows the `[1]`-range did not take — for this row set exactly the `[2]`-range. -/
def exRange₂ : List (List Nat) := exRows.filter (fun x => !(List.isPrefixOf exKey₁ x))

theorem exRange₁_val : exRange₁ = [[1, 0], [1, 2]] := by decide

theorem exRange₂_val : exRange₂ = [[2, 0]] := by decide

theorem exRange₂_is_prefix_range : exRange₂ = exRows.filter (fun x => List.isPrefixOf exKey₂ x) := by
  decide

/-- `[0] < [2]`: first differing symbol decides. -/
theorem lex_zero_two : Lex [0] [2] := lex_cons_cons.mpr (Or.inl (by decide))

/-- `[1,0] < [1,2]`: equal heads, then `[0] < [2]`. -/
theorem lex_10_12 : Lex [1, 0] [1, 2] := lex_cons_cons.mpr (Or.inr ⟨rfl, lex_zero_two⟩)

/-- The first key is below the second. -/
theorem exKey_lt : Lex exKey₁ exKey₂ := by
  show Lex [1] [2]
  exact lex_cons_cons.mpr (Or.inl (by decide))

theorem exKey_distinct : exKey₁ ≠ exKey₂ := by
  show [1] ≠ [2]
  decide

/-- The two range keys are prefix-free: equal length, distinct. -/
theorem exKey_prefixFree : PrefixFree exKey₁ exKey₂ :=
  prefixFree_of_ne_of_length_eq exKey_distinct rfl

/-- (b) instantiated: the `[1]`-range lies entirely below the `[2]`-range. -/
theorem exRange₁_below_exRange₂ : Below exRange₁ exRange₂ := by
  rw [exRange₁_val, exRange₂_val]
  intro x hx y hy
  simp only [List.mem_cons, List.not_mem_nil, or_false] at hx hy
  obtain rfl | rfl := hx
  · obtain rfl := hy
    exact range_below_of_key_lex (t := [0]) (u := [0]) exKey_prefixFree exKey_lt
  · obtain rfl := hy
    exact range_below_of_key_lex (t := [2]) (u := [0]) exKey_prefixFree exKey_lt

/-- **(d)** The worked instance, end to end: the two prefix ranges are separated, each range is
sorted on its own, their concatenation is sorted, it holds every row exactly once, and it is the
global order `[1,0] < [1,2] < [2,0]`. -/
theorem example_two_ranges :
    exRange₁ = [[1, 0], [1, 2]] ∧ exRange₂ = [[2, 0]] ∧
      List.Pairwise Lex (exRange₁ ++ exRange₂) ∧ (exRange₁ ++ exRange₂).Perm exRows ∧
        exRange₁ ++ exRange₂ = [[1, 0], [1, 2], [2, 0]] := by
  have hmain := concat_sorts_union exRows [exRange₁, exRange₂]
    (perm_filter_append_filter_not (fun x => List.isPrefixOf exKey₁ x) exRows)
    (by
      intro p hp
      simp only [List.mem_cons, List.not_mem_nil, or_false] at hp
      obtain rfl | rfl := hp
      · exact pairwise_lex_pair.mpr lex_10_12
      · rw [exRange₂_val]
        exact List.Pairwise.cons (fun a ha => absurd ha List.not_mem_nil) List.Pairwise.nil)
    (by
      refine List.pairwise_cons.mpr ⟨?_, ?_⟩
      · intro q hq
        simp only [List.mem_cons, List.not_mem_nil, or_false] at hq
        subst hq
        exact exRange₁_below_exRange₂
      · exact List.Pairwise.cons (fun a ha => absurd ha List.not_mem_nil) List.Pairwise.nil)
  refine ⟨exRange₁_val, exRange₂_val, ?_, ?_, ?_⟩
  · simpa using hmain.1
  · simpa using hmain.2
  · rw [exRange₁_val, exRange₂_val]
    rfl

end PfpRangeDecomp
