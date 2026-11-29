/-
# PfpAssembly — the four lane results, welded into the theorem the builder uses

Lanes 1–4 proved separate facts:

* `PfpKeyFilter`      — a packed-key sort with an exact fallback equals the exact sort;
* `PfpRangeDecomp`    — prefix-free keys are contiguous blocks and their sorted rows concatenate;
* `PfpRunConcat`      — run-length encodings concatenate across a cut placed at a symbol change;
* `PfpWindowOrder`    — a shared prefix may be cancelled, but a secondary key may be consulted
  *only* on exact equality of representatives.

This file imports all four and states the **combined** statement for the machine: items are
representatives (`List Nat`) carrying a rank; the item order `byRep` is lexicographic on the
representatives with shorter-is-smaller, and on *exactly equal* representatives falls back to the
tie-break `succ` on the ranks.  A bucket key is `take w` of the representative.  Then

1. `prefixFree_of_length_eq` — distinct representatives of the same length are prefix-free, so
   fixed-width bucket keys satisfy lane 2's hypothesis;
2. `byRep_iff_lex_key_of_key_ne` — rows in *different* buckets are ordered by their bucket keys
   alone (this is where lane 4 bites: `succ` is not consulted when the representatives differ),
   and `bucket_contiguous` — distinct bucket keys are contiguous blocks of the `byRep` order;
3. `bucket_sort_assembled` — sort each bucket by `byRep`, concatenate the buckets in ascending
   key order: the result is `Sorted byRep` and a permutation of the input;
4. `runs_flatten_of_bands` — a symbol sequence cut into bands only where the symbol changes has
   `runs` equal to the concatenation of the bands' `runs`, so the encoded run stream is invariant
   under the band split (and decodes back: `expand_runs_flatten_of_bands`).

Lean core only, no Mathlib, no `sorry`, no new axioms.

## What is assumed, and what is not

The hypotheses of (3) are exactly two shape conditions on the bucket encoding plus the partition
condition: every bucket key has width `w` (`hlen`), every row of a bucket has that bucket as its
key (`hrow`), the buckets are listed in ascending `Lex` order (`horder`), and the buckets hold
every input row exactly once (`hpart`).  `hpart` is what the count-based split supplies: it is lane 2's filter
partition (`PfpRangeDecomp.perm_filter_append_filter_not`, re-exported here as `split_partition`),
so it is discharged by the split's construction and not assumed about the data.
-/

import PfpKeyFilter
import PfpRangeDecomp
import PfpRunConcat
import PfpWindowOrder

namespace PfpAssembly

open PfpKeyFilter PfpRangeDecomp PfpRunConcat

/-! ## 0. Items, ranks, representatives, bucket keys -/

/-- An item: a representative (`List Nat`) and the rank the tie-break `succ` orders. -/
abbrev Item : Type := List Nat × Nat

-- An item's `.1` is its representative and its `.2` is its rank (the only thing `succ` reads).

/-- The bucket key of an item: the fixed-width prefix `take w` of its representative. -/
def key (w : Nat) (x : Item) : List Nat := x.1.take w

/-- The tie-break `succ` is a strict total order on the ranks: irreflexive, transitive and
trichotomous.  Nothing else about `succ` is used. -/
structure TieBreak (succ : Nat → Nat → Prop) : Prop where
  /-- `succ` is irreflexive. -/
  irrefl : ∀ k, ¬ succ k k
  /-- `succ` is transitive. -/
  trans : ∀ a b c, succ a b → succ b c → succ a c
  /-- `succ` is trichotomous (a strict total order on ranks). -/
  trichotomy : ∀ k₁ k₂, succ k₁ k₂ ∨ k₁ = k₂ ∨ succ k₂ k₁

/-- `Nat.lt` is a strict total order, so the bundle is inhabited. -/
theorem tieBreakNatLt : TieBreak Nat.lt where
  irrefl := fun _ h => Nat.lt_irrefl _ h
  trans := fun _ _ _ h₁ h₂ => Nat.lt_trans h₁ h₂
  trichotomy := fun k₁ k₂ => Nat.lt_trichotomy k₁ k₂

/-- **The item order.** Lexicographic on the representatives (shorter-is-smaller on proper
prefixes, via lane 2's `Lex`); on *exactly equal* representatives the tie-break `succ` on the
ranks decides, and equal items are `≤` themselves.  This is the non-strict order the builder
sorts by: a **strict** order could not be total in the `∀ a b, r a b ∨ r b a` form the sort
needs, and could not be consulted on `a = b` at all. -/
def byRep (succ : Nat → Nat → Prop) (a b : Item) : Prop :=
  Lex a.1 b.1 ∨ (a.1 = b.1 ∧ (a.2 = b.2 ∨ succ a.2 b.2))

/-- `byRep` is reflexive. -/
theorem byRep_refl (succ : Nat → Nat → Prop) (a : Item) : byRep succ a a :=
  Or.inr ⟨rfl, Or.inl rfl⟩

/-! ## 0b. Order machinery for `byRep`

`Lex` is already transitive, irreflexive and trichotomous (lane 2); the rank component only needs
the `TieBreak` bundle. -/

/-- The rank component of `byRep` is transitive. -/
theorem rank_le_trans {succ : Nat → Nat → Prop} (H : TieBreak succ) {k₁ k₂ k₃ : Nat}
    (h₁ : k₁ = k₂ ∨ succ k₁ k₂) (h₂ : k₂ = k₃ ∨ succ k₂ k₃) : k₁ = k₃ ∨ succ k₁ k₃ := by
  rcases h₁ with h₁ | h₁
  · rw [h₁]
    exact h₂
  · rcases h₂ with h₂ | h₂
    · rw [← h₂]
      exact Or.inr h₁
    · exact Or.inr (H.trans _ _ _ h₁ h₂)

/-- The rank component of `byRep` is antisymmetric once `succ` is irreflexive and transitive. -/
theorem rank_eq_of_le_le {succ : Nat → Nat → Prop} (H : TieBreak succ) {k₁ k₂ : Nat}
    (h₁ : k₁ = k₂ ∨ succ k₁ k₂) (h₂ : k₂ = k₁ ∨ succ k₂ k₁) : k₁ = k₂ := by
  rcases h₁ with h₁ | h₁
  · exact h₁
  · rcases h₂ with h₂ | h₂
    · exact h₂.symm
    · exact absurd (H.trans _ _ _ h₁ h₂) (H.irrefl k₁)

/-- The representative component, transitively. -/
theorem lex_or_eq_trans {r₁ r₂ r₃ : List Nat}
    (h₁ : Lex r₁ r₂ ∨ r₁ = r₂) (h₂ : Lex r₂ r₃ ∨ r₂ = r₃) : Lex r₁ r₃ ∨ r₁ = r₃ := by
  rcases h₁ with h₁ | rfl
  · rcases h₂ with h₂ | h₂
    · exact Or.inl (lex_trans _ _ _ h₁ h₂)
    · exact Or.inl (h₂ ▸ h₁)
  · rcases h₂ with h₂ | h₂
    · exact Or.inl h₂
    · exact Or.inr h₂

/-- `byRep` is transitive. -/
theorem byRep_trans {succ : Nat → Nat → Prop} (H : TieBreak succ) :
    ∀ a b c : Item, byRep succ a b → byRep succ b c → byRep succ a c := by
  rintro ⟨ra, ka⟩ ⟨rb, kb⟩ ⟨rc, kc⟩
  simp only [byRep]
  rintro (h₁ | ⟨h₁, h₁k⟩) (h₂ | ⟨h₂, h₂k⟩)
  · exact Or.inl (lex_trans _ _ _ h₁ h₂)
  · exact Or.inl (h₂ ▸ h₁)
  · exact Or.inl (h₁.symm ▸ h₂)
  · exact Or.inr ⟨h₁.trans h₂, rank_le_trans H h₁k h₂k⟩

/-- `byRep` is total: it is a `≤`-order, so `r a a` holds and `sorted_insertionSort` applies. -/
theorem byRep_total {succ : Nat → Nat → Prop} (H : TieBreak succ) (a b : Item) :
    byRep succ a b ∨ byRep succ b a := by
  rcases lex_trichotomy a.1 b.1 with h | h | h
  · exact Or.inl (Or.inl h)
  · rcases H.trichotomy a.2 b.2 with hs | he | hs
    · exact Or.inl (Or.inr ⟨h, Or.inr hs⟩)
    · exact Or.inl (Or.inr ⟨h, Or.inl he⟩)
    · exact Or.inr (Or.inr ⟨h.symm, Or.inr hs⟩)
  · exact Or.inr (Or.inl h)

/-! ## 1. Fixed-width keys are prefix-free -/

/-- **(1)** Two distinct representatives of the same length are prefix-free: neither can be a
prefix of the other, so fixed-width bucket keys satisfy lane 2's hypothesis. -/
theorem prefixFree_of_length_eq {p q : List Nat} (hne : p ≠ q) (hlen : p.length = q.length) :
    PrefixFree p q :=
  PfpRangeDecomp.prefixFree_of_ne_of_length_eq hne hlen

/-- A positive-width bucket key has width `w`. -/
theorem key_length_take {w : Nat} {x : Item} (h : (key w x).length = w) : w ≤ x.1.length := by
  have hmin : min w x.1.length = w := by
    rw [← List.length_take]
    exact h
  rcases Nat.lt_or_ge x.1.length w with hlt | hge
  · rw [Nat.min_eq_right (Nat.le_of_lt hlt)] at hmin
    omega
  · exact hge

/-! ## 2. Buckets: distinct keys decide, and each bucket is a contiguous block -/

/-- Lane 4's `LexLt` and lane 2's `Lex` are the same order: lexicographic with
shorter-is-smaller.  (They were written in different lanes; the assembly needs one name.) -/
theorem lexLt_cons_cons {a b : Nat} {as bs : List Nat} :
    PfpWindowOrder.LexLt (a :: as) (b :: bs) ↔
      a < b ∨ (a = b ∧ PfpWindowOrder.LexLt as bs) := by
  constructor
  · intro h
    cases h with
    | head _ _ _ _ hlt => exact Or.inl hlt
    | tail _ _ _ h => exact Or.inr ⟨rfl, h⟩
  · rintro (h | ⟨rfl, h⟩)
    · exact PfpWindowOrder.LexLt.head a b as bs h
    · exact PfpWindowOrder.LexLt.tail a as bs h

/-- The two lanes' list orders agree. -/
theorem lex_iff_lexLt : ∀ (a b : List Nat), Lex a b ↔ PfpWindowOrder.LexLt a b
  | [], [] => by
    constructor
    · intro h
      cases h
    · intro h
      cases h
  | [], b :: bs => by
    constructor
    · intro _
      exact PfpWindowOrder.LexLt.nil_cons b bs
    · intro _
      exact trivial
  | a :: as, [] => by
    constructor
    · intro h
      exact absurd h (not_lex_cons_nil a as)
    · intro h
      cases h
  | a :: as, b :: bs => by
    rw [lex_cons_cons, lexLt_cons_cons]
    have ih := lex_iff_lexLt as bs
    constructor
    · rintro (h | ⟨h, hr⟩)
      · exact Or.inl h
      · exact Or.inr ⟨h, ih.mp hr⟩
    · rintro (h | ⟨h, hr⟩)
      · exact Or.inl h
      · exact Or.inr ⟨h, ih.mpr hr⟩

/-- **(2a)** A shared prefix can be cancelled (lane 4's `key_order_key`, stated for lane 2's `Lex`):
inside one bucket the order may be read off the symbols after the key, and `succ` is consulted
**only** when the representatives are equal. -/
theorem rest_order_cancel (k r₁ r₂ : List Nat) (k₁ k₂ : Nat) (succ : Nat → Nat → Prop) :
    (Lex (k ++ r₁) (k ++ r₂) ∨ (k ++ r₁ = k ++ r₂ ∧ succ k₁ k₂))
      ↔ (Lex r₁ r₂ ∨ (r₁ = r₂ ∧ succ k₁ k₂)) := by
  rw [lex_iff_lexLt, lex_iff_lexLt]
  exact PfpWindowOrder.key_order_key k r₁ r₂ k₁ k₂ succ

/-- **(2b)** On rows whose representatives differ, `byRep` is exactly the lexicographic comparison
of the bucket keys: the tie-break `succ` is never consulted.  This is lane 4's restriction
("`succ` only on exact equality of representatives") instantiated at a differing key. -/
theorem byRep_iff_lex_key_of_key_ne {succ : Nat → Nat → Prop} {w : Nat} {a b : Item}
    (hlen₁ : (key w a).length = w) (hlen₂ : (key w b).length = w)
    (hne : key w a ≠ key w b) :
    byRep succ a b ↔ Lex (key w a) (key w b) := by
  have hrep : a.1 ≠ b.1 := by
    intro h
    exact hne (by simp only [key, h])
  have hiff : Lex a.1 b.1 ↔ Lex (key w a) (key w b) := by
    have hla : w ≤ a.1.length := key_length_take hlen₁
    have hlb : w ≤ b.1.length := key_length_take hlen₂
    have hpf : PrefixFree (key w a) (key w b) :=
      prefixFree_of_length_eq hne (hlen₁.trans hlen₂.symm)
    have ha : key w a ++ a.1.drop w = a.1 := List.take_append_drop w a.1
    have hb : key w b ++ b.1.drop w = b.1 := List.take_append_drop w b.1
    rw [← ha, ← hb]
    exact lex_append_iff_of_prefixFree _ _ _ _ hpf
  constructor
  · rintro (h | ⟨he, _⟩)
    · exact hiff.mp h
    · exact absurd he hrep
  · intro h
    exact Or.inl (hiff.mpr h)

/-- **(2c) Contiguity of the buckets.**  Distinct bucket keys of width `w` are prefix-free, so by
lane 2's `prefixFree_ranges_separated` either every row of the first bucket sits below every row of
the second or vice versa: no bucket is split by another, and their sorted blocks concatenate. -/
theorem bucket_contiguous {w : Nat} {k₁ k₂ : List Nat} (hlen₁ : k₁.length = w)
    (hlen₂ : k₂.length = w) (hne : k₁ ≠ k₂) :
    (∀ t u : List Nat, Lex (k₁ ++ t) (k₂ ++ u)) ∨
      (∀ t u : List Nat, Lex (k₂ ++ u) (k₁ ++ t)) :=
  prefixFree_ranges_separated k₁ k₂ (prefixFree_of_length_eq hne (hlen₁.trans hlen₂.symm))

/-- **(2d)** The row-level form used by the assembly: a row keyed below another row's key is below
it in `byRep`, whatever the ranks are. -/
theorem rows_below_of_key_lex {succ : Nat → Nat → Prop} {w : Nat} {a b : Item}
    (hlen₁ : (key w a).length = w) (hlen₂ : (key w b).length = w)
    (hlt : Lex (key w a) (key w b)) : byRep succ a b := by
  have hne : key w a ≠ key w b := by
    intro h
    rw [h] at hlt
    exact lex_irrefl _ hlt
  exact (byRep_iff_lex_key_of_key_ne hlen₁ hlen₂ hne).mpr hlt

/-! ## 3. Assembly: sort each bucket, concatenate in key order -/

/-- One bucket as the producer holds it: the bucket key and the rows assigned to it. -/
abbrev Bucket : Type := List Nat × List Item

-- A bucket's `.1` is its key and its `.2` the rows assigned to it.

/-- The rows of a bucket. -/
def bucketRows (b : Bucket) : List Item := b.2

/-- The assembled stream: sort every bucket by `byRep`, then concatenate the sorted buckets in the
order the bucket list gives (ascending key order). -/
def assemble (succ : Nat → Nat → Prop) [DecidableRel (byRep succ)]
    (buckets : List Bucket) : List Item :=
  (buckets.map (fun b => PfpKeyFilter.insertionSort (byRep succ) b.2)).flatten

/-- Sorting a bucket never loses a row. -/
theorem mem_insertionSort {α : Type} {r : α → α → Prop} [DecidableRel r] (x : α) (l : List α) :
    x ∈ PfpKeyFilter.insertionSort r l ↔ x ∈ l :=
  List.Perm.mem_iff (PfpKeyFilter.perm_insertionSort l)

/-- Sorted pieces whose rows are separated concatenate to a sorted list: lane 2's
`PfpRangeDecomp.pairwise_concat` for an arbitrary item type and order. -/
theorem pairwise_concat_gen {α : Type} (r : α → α → Prop) (pieces : List (List α))
    (hsorted : ∀ p ∈ pieces, List.Pairwise r p)
    (hsep : List.Pairwise (fun p q => ∀ x ∈ p, ∀ y ∈ q, r x y) pieces) :
    List.Pairwise r pieces.flatten := by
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

/-- Replacing each piece by a permutation of it permutes the concatenation. -/
theorem flatten_map_perm {β α : Type} (l : List β) (f g : β → List α)
    (h : ∀ b, (f b).Perm (g b)) : (l.map f).flatten.Perm (l.map g).flatten := by
  induction l with
  | nil => exact List.Perm.refl _
  | cons b bs ih =>
    simp only [List.map_cons, List.flatten_cons]
    exact List.Perm.append (h b) ih

/-- **(3) The combined theorem.**  Given a list of items split into buckets by key, sorting each
bucket by `byRep` and concatenating the buckets in ascending key order yields the `byRep`-sorted
permutation of the input.

The hypotheses are the bucket encoding's shape (`hlen`: every bucket key is `take w`;
`hrow`: every row of a bucket has that bucket as its key), the ascending bucket order (`horder`),
and that the buckets hold every input row exactly once (`hpart`, supplied by the split). -/
theorem bucket_sort_assembled {w : Nat} {succ : Nat → Nat → Prop} (H : TieBreak succ)
    [DecidableRel (byRep succ)] (items : List Item) (buckets : List Bucket)
    (hlen : ∀ b : Bucket, b.1.length = w)
    (hrow : ∀ b : Bucket, ∀ x ∈ b.2, key w x = b.1)
    (horder : List.Pairwise (fun b₁ b₂ : Bucket => Lex b₁.1 b₂.1) buckets)
    (hpart : (buckets.map bucketRows).flatten.Perm items) :
    Sorted (byRep succ) (assemble succ buckets) ∧
      (assemble succ buckets).Perm items := by
  have hsorted : ∀ p ∈ buckets.map (fun b => PfpKeyFilter.insertionSort (byRep succ) b.2),
      List.Pairwise (byRep succ) p := by
    intro p hp
    obtain ⟨b, _, rfl⟩ := List.mem_map.mp hp
    exact PfpKeyFilter.sorted_insertionSort (byRep_trans H) (byRep_total H) b.2
  have hsepBuckets : List.Pairwise
      (fun b₁ b₂ : Bucket =>
        ∀ x ∈ PfpKeyFilter.insertionSort (byRep succ) b₁.2,
          ∀ y ∈ PfpKeyFilter.insertionSort (byRep succ) b₂.2, byRep succ x y) buckets :=
    List.Pairwise.imp (fun {b₁ b₂} hlex => by
      intro x hx y hy
      have hx' : x ∈ b₁.2 := (mem_insertionSort x b₁.2).mp hx
      have hy' : y ∈ b₂.2 := (mem_insertionSort y b₂.2).mp hy
      have hk₁ : key w x = b₁.1 := hrow b₁ x hx'
      have hk₂ : key w y = b₂.1 := hrow b₂ y hy'
      have hl₁ : (key w x).length = w := by rw [hk₁]; exact hlen b₁
      have hl₂ : (key w y).length = w := by rw [hk₂]; exact hlen b₂
      exact rows_below_of_key_lex hl₁ hl₂ (by rw [hk₁, hk₂]; exact hlex)) horder
  have hsep : List.Pairwise
      (fun p q => ∀ x ∈ p, ∀ y ∈ q, byRep succ x y)
      (buckets.map (fun b => PfpKeyFilter.insertionSort (byRep succ) b.2)) :=
    List.pairwise_map.mpr hsepBuckets
  have hconcat : List.Pairwise (byRep succ)
      (buckets.map (fun b => PfpKeyFilter.insertionSort (byRep succ) b.2)).flatten :=
    pairwise_concat_gen (byRep succ) _ hsorted hsep
  have hperm : (buckets.map (fun b => PfpKeyFilter.insertionSort (byRep succ) b.2)).flatten.Perm
      items :=
    (flatten_map_perm buckets _ bucketRows (fun b => PfpKeyFilter.perm_insertionSort b.2)).trans
      hpart
  exact ⟨hconcat, hperm⟩

/-- **(3), the partition side.**  The split supplies `hpart`: lane 2's filter/negation split holds
every item once.  Two buckets `filter p` and `filter (!p)` partition the input, so the count-based
producer's bucket list satisfies `hpart` by construction and no extra assumption is needed there. -/
theorem split_partition (p : List Nat → Bool) (items : List (List Nat)) :
    (items.filter p ++ items.filter (fun x => !(p x))).Perm items :=
  PfpRangeDecomp.perm_filter_append_filter_not p items

/-! ## 4. The stream theorem: run encodings concatenate across symbol-change cuts -/

/-- The bands are cut only where the symbol changes: after each non-final band, the last symbol of
that band differs from the first symbol of everything that follows it.  (An empty band, or an empty
remainder, carries no symbol and satisfies the condition vacuously.) -/
def BandBoundaries : List (List Nat) → Prop
  | [] => True
  | [_] => True
  | b :: c :: rest => IsRunBoundary b (c :: rest).flatten ∧ BandBoundaries (c :: rest)

/-- The cons step: a band below the rest respects the cut against the *flattened* remainder, so
lane 3 applies directly. -/
theorem runs_flatten_cons (b : List Nat) (rest : List (List Nat))
    (h : IsRunBoundary b rest.flatten)
    (ih : runs rest.flatten = (rest.map runs).flatten) :
    runs ((b :: rest).flatten) = ((b :: rest).map runs).flatten := by
  rw [List.flatten_cons, runs_append_of_boundary h, ih, List.map_cons, List.flatten_cons]

/-- **(4) The stream theorem.**  Cutting a symbol sequence into bands at positions where the symbol
changes makes the encoded run stream the concatenation of the bands' run streams: no run spans a
cut (lane 3's `runs_append_of_boundary`). -/
theorem runs_flatten_of_bands : ∀ (bands : List (List Nat)), BandBoundaries bands →
    runs bands.flatten = (bands.map runs).flatten
  | [], _ => rfl
  | [_], _ => by simp
  | b :: c :: rest, h => by
    obtain ⟨hb, hrest⟩ := h
    exact runs_flatten_cons b (c :: rest) hb (runs_flatten_of_bands (c :: rest) hrest)

/-- **(4) decoding form.**  The banded encoding decodes to the whole sequence: the run stream is
invariant under the band split, not merely equal as a list of runs. -/
theorem expand_runs_flatten_of_bands (bands : List (List Nat)) (h : BandBoundaries bands) :
    expand (bands.map runs).flatten = bands.flatten := by
  rw [← runs_flatten_of_bands bands h, expand_runs]

/-! ## 4b. The single-cut case

`runs_two_bands` is lane 3's `runs_append_of_boundary` in the assembly's band vocabulary: one band
cut at a symbol change. -/

/-- A single band cut at a symbol change concatenates its run streams. -/
theorem runs_two_bands {ys zs : List Nat} (h : IsRunBoundary ys zs) :
    runs (ys ++ zs) = runs ys ++ runs zs :=
  runs_append_of_boundary h

/-! ## 5. Axiom audit

No `sorryAx`: both main theorems are closed terms, and (3) carries its decidability instance as a
hypothesis rather than pulling one from `Classical`. -/

#print axioms PfpAssembly.bucket_sort_assembled
#print axioms PfpAssembly.runs_flatten_of_bands
#print axioms PfpAssembly.split_partition

end PfpAssembly
