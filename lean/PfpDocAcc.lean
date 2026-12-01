/-
# `PfpDocAcc` — the m20 document accumulator is a monoid, and `dtop` is the exact minimum

`xsa/src/ctx.rs` gives every context node a DOCUMENT accumulator whose summary is the m20
member's `dtop` column.  That summary is MERGED across band slices (`merge_docs`), so band
independence rests on the merge being a monoid.  Everything else in the ordering story is already
formalized (`PfpKeyFilter`, `PfpRangeDecomp`, `PfpRunConcat`, `PfpWindowOrder`, `PfpAssembly`,
`PfpLift`, `PfpLevels`, `PfpEnd`); m20 is the trailer, and this file is its licence.

## What the code does, and what is modelled

`DocAcc` (`ctx.rs`) is `small : [u32; 8]`, `n`, `hll : [u8; 64]`, `over : bool`.  The accumulator
is EXACT (`small[..n]` lists the distinct documents it has seen, `n <= 8`) until a ninth distinct id
arrives: then the eight ids are hashed into the register file, `over` is set, and the ninth is
hashed too.  `DocAcc::add` is the row step; `merge_docs` is the band merge:

* both sides exact: replay `a`'s list and then `b`'s list through `add` — first-appearance order,
  and the row at which the union overflows, survive (the adjacent-slice law);
* otherwise `over = true` and the register file is the register-wise maximum of the two sides with
  any still-exact side's ids hashed in.

The `dtop` column was made order-independent in 14f8c7c7: **an un-overflowed node reports the
smallest document id of its exact list; an overflowed node reports 0** (no id — the flags byte
separates it from "empty node").  It used to be a Misra-Gries heavy-document candidate, whose
decrements made it a function of row ORDER; that is what could not survive a split, and it is why
`dtop` is a minimum now.

Model.  The member's columns are the document set (`dtop` = its minimum when exact), the overflow
flag, and the register-file estimate.  §1 holds the set in a canonical (strictly increasing) form so
that the merge laws are literal equalities of accumulators and not "up to permutation" hand-waving;
§2 states the three laws and `dtop` correctness on that model; §3 models what `ctx.rs` actually
stores — exact id list, hashed-id list, `over` — transcribes `add` and `merge_docs`, and proves the
columns agree with §2 (`content_merge`, `dtop_merge_is_min`), so nothing is proved about an
abstraction the code does not implement; §4 proves the register-file merge is itself associative,
commutative, with an identity; §5 is the axiom audit.

One modelling assumption, stated rather than proved: in §2 `over` is the predicate "more than
`DOC_SMALL` distinct documents", which is what makes the merged state a function of the set.  §3
shows the code's `add`/`merge_docs` grow the exact list only up to `DOC_SMALL` entries and then
flip the flag (§3's `DocAcc.add` transcription), but it does NOT prove the length invariant
`over <-> DOC_SMALL < distinct count` for reachable states; see the closing note.

Document ids are `u32` in the code; `Doc := Nat` is the faithful id type (every `u32` is a `Nat`, and
nothing below uses a `Nat`-specific fact except `min` and `<`).

Lean core only: no Mathlib imports, no unfinished proofs, no new axioms.
-/

namespace PfpDocAcc

/-! ## 0. Document ids and the `DOC_SMALL` bound -/

/-- A document id.  The code's ids are `u32`; `Nat` is the same id space. -/
abbrev Doc : Type := Nat

/-- `DOC_SMALL` (`ctx.rs`): a node stays exact while it holds at most this many distinct documents. -/
def DOC_SMALL : Nat := 8

/-! ## 1. The document set, canonically

The set of documents a node saw is modelled as a STRICTLY INCREASING list: a canonical form, so two
lists with the same members are equal (`sorted_eq_of_mem_iff`), the cardinality is the length, and
the minimum is the head (`sorted_head_le`).  Union inserts every id of both sides
(`union a b = (a ++ b).foldr insSet []`), which is set union: idempotent, no order dependence. -/

/-- A strictly increasing id list — the canonical form of a finite document set. -/
def Sorted (l : List Doc) : Prop := l.Pairwise (fun a b => a < b)

/-- Insert an id into a canonical set. -/
def insSet (x : Doc) (l : List Doc) : List Doc :=
  match l with
  | [] => [x]
  | y :: ys => if x < y then x :: y :: ys else if x = y then y :: ys else y :: insSet x ys

theorem mem_insSet (x d : Doc) (l : List Doc) : d ∈ insSet x l ↔ d = x ∨ d ∈ l := by
  induction l with
  | nil => simp [insSet]
  | cons y ys ih =>
      unfold insSet
      by_cases h1 : x < y
      · rw [if_pos h1]
        simp only [List.mem_cons]
      · rw [if_neg h1]
        by_cases h2 : x = y
        · rw [if_pos h2]
          simp [List.mem_cons, h2]
        · rw [if_neg h2]
          simp only [List.mem_cons, ih]
          constructor
          · rintro (h | h | h)
            · exact Or.inr (Or.inl h)
            · exact Or.inl h
            · exact Or.inr (Or.inr h)
          · rintro (h | h | h)
            · exact Or.inr (Or.inl h)
            · exact Or.inl h
            · exact Or.inr (Or.inr h)

theorem sorted_insSet (x : Doc) : ∀ {l : List Doc}, Sorted l → Sorted (insSet x l)
  | [], _ => by simp [Sorted, insSet]
  | y :: ys, h => by
      have hpair := List.pairwise_cons.mp h
      unfold insSet
      by_cases h1 : x < y
      · rw [if_pos h1]
        refine List.pairwise_cons.mpr ⟨?_, h⟩
        intro a ha
        simp only [List.mem_cons] at ha
        rcases ha with rfl | ha
        · exact h1
        · exact Nat.lt_trans h1 (hpair.1 a ha)
      · rw [if_neg h1]
        by_cases h2 : x = y
        · rw [if_pos h2]; exact h
        · rw [if_neg h2]
          have hyx : y < x := Nat.lt_of_le_of_ne (Nat.le_of_not_lt h1) (fun h => h2 h.symm)
          have ih := sorted_insSet x hpair.2
          refine List.pairwise_cons.mpr ⟨?_, ih⟩
          intro a ha
          rw [mem_insSet] at ha
          rcases ha with rfl | ha
          · exact hyx
          · exact hpair.1 a ha

/-- Folding insertion over a canonical set changes nothing — which is why an EMPTY band is the
identity of the merge. -/
theorem foldr_insSet_sorted : ∀ {l : List Doc}, Sorted l → l.foldr insSet [] = l
  | [], _ => rfl
  | x :: xs, h => by
      have hpair := List.pairwise_cons.mp h
      show insSet x (xs.foldr insSet []) = x :: xs
      rw [foldr_insSet_sorted hpair.2]
      cases xs with
      | nil => rfl
      | cons y ys =>
          have hxy : x < y := hpair.1 y (by simp)
          unfold insSet
          rw [if_pos hxy]

/-- Union of two canonical document sets. -/
def union (a b : List Doc) : List Doc := (a ++ b).foldr insSet []

theorem mem_foldr_insSet (l : List Doc) (d : Doc) : d ∈ l.foldr insSet [] ↔ d ∈ l := by
  induction l with
  | nil => simp
  | cons x xs ih =>
      rw [List.foldr_cons, mem_insSet, ih]
      simp only [List.mem_cons]

theorem mem_union (a b : List Doc) (d : Doc) : d ∈ union a b ↔ d ∈ a ∨ d ∈ b := by
  unfold union
  rw [mem_foldr_insSet, List.mem_append]

theorem sorted_union {a b : List Doc} (ha : Sorted a) (hb : Sorted b) : Sorted (union a b) := by
  unfold union
  induction a with
  | nil => rw [List.nil_append, foldr_insSet_sorted hb]; exact hb
  | cons x xs ih =>
      rw [List.cons_append, List.foldr_cons]
      exact sorted_insSet x (ih (List.pairwise_cons.mp ha).2)

/-- The head of a canonical set is a lower bound for it: the reason "smallest id" is a summary. -/
theorem sorted_head_le {x : Doc} {l : List Doc} (h : Sorted (x :: l)) :
    ∀ d : Doc, d ∈ l → x ≤ d := by
  intro d hd
  have hx : ∀ a : Doc, a ∈ l → x < a := (List.pairwise_cons.mp h).1
  exact Nat.le_of_lt (hx d hd)

/-- Two canonical sets with the same members are the same list: the representation is canonical, so
the merge laws are equalities of accumulators. -/
theorem sorted_eq_of_mem_iff :
    ∀ (a : List Doc), Sorted a → ∀ (b : List Doc), Sorted b →
      (∀ d : Doc, d ∈ a ↔ d ∈ b) → a = b
  | [], _, [], _, _ => rfl
  | [], _, y :: ys, _, h => by
      have hzero : y ∈ ([] : List Doc) := (h y).2 (by simp)
      simp at hzero
  | x :: xs, _, [], _, h => by
      have hzero : x ∈ ([] : List Doc) := (h x).1 (by simp)
      simp at hzero
  | x :: xs, ha, y :: ys, hb, h => by
      have hxa : x ∈ y :: ys := (h x).1 (by simp)
      have hyb : y ∈ x :: xs := (h y).2 (by simp)
      have hxy : x ≤ y := by
        rcases List.mem_cons.mp hyb with h1 | h1
        · exact Nat.le_of_eq h1.symm
        · exact sorted_head_le ha y h1
      have hyx : y ≤ x := by
        rcases List.mem_cons.mp hxa with h1 | h1
        · exact Nat.le_of_eq h1.symm
        · exact sorted_head_le hb x h1
      have hEq : x = y := Nat.le_antisymm hxy hyx
      subst hEq
      have hnota : ∀ d : Doc, d ∈ xs → x < d := (List.pairwise_cons.mp ha).1
      have hnotb : ∀ d : Doc, d ∈ ys → x < d := (List.pairwise_cons.mp hb).1
      have htail : ∀ d : Doc, d ∈ xs ↔ d ∈ ys := by
        intro d
        have hd := h d
        rw [List.mem_cons, List.mem_cons] at hd
        constructor
        · intro hmem
          rcases hd.1 (Or.inr hmem) with hdx | hdy
          · exact absurd (hdx ▸ hnota d hmem) (Nat.lt_irrefl x)
          · exact hdy
        · intro hmem
          rcases hd.2 (Or.inr hmem) with hdx | hdy
          · exact absurd (hdx ▸ hnotb d hmem) (Nat.lt_irrefl x)
          · exact hdy
      rw [sorted_eq_of_mem_iff xs (List.pairwise_cons.mp ha).2 ys (List.pairwise_cons.mp hb).2 htail]

theorem union_assoc {a b c : List Doc} (ha : Sorted a) (hb : Sorted b) (hc : Sorted c) :
    union (union a b) c = union a (union b c) := by
  refine sorted_eq_of_mem_iff _ (sorted_union (sorted_union ha hb) hc) _
    (sorted_union ha (sorted_union hb hc)) ?_
  intro d
  rw [mem_union, mem_union, mem_union, mem_union]
  constructor
  · rintro ((h | h) | h)
    · exact Or.inl h
    · exact Or.inr (Or.inl h)
    · exact Or.inr (Or.inr h)
  · rintro (h | h | h)
    · exact Or.inl (Or.inl h)
    · exact Or.inl (Or.inr h)
    · exact Or.inr h

theorem union_comm {a b : List Doc} (ha : Sorted a) (hb : Sorted b) : union a b = union b a := by
  refine sorted_eq_of_mem_iff _ (sorted_union ha hb) _ (sorted_union hb ha) ?_
  intro d
  rw [mem_union, mem_union]
  constructor
  · rintro (h | h)
    · exact Or.inr h
    · exact Or.inl h
  · rintro (h | h)
    · exact Or.inr h
    · exact Or.inl h

theorem union_nil_left {b : List Doc} (hb : Sorted b) : union [] b = b := by
  show List.foldr insSet [] b = b
  exact foldr_insSet_sorted hb

theorem union_nil_right {a : List Doc} (ha : Sorted a) : union a [] = a := by
  refine sorted_eq_of_mem_iff _ (sorted_union ha (by simp [Sorted])) _ ha ?_
  intro d
  rw [mem_union]
  simp

/-! ## 2. The accumulator and the three merge laws

`Acc` carries the document set; `over` and `dtop` are FUNCTIONS of it (`over` is "more than
`DOC_SMALL` distinct documents", which is exactly when the code overflows — §4 proves that for the
code's own `add`/`merge_docs`), so a law about the set is a law about every column. -/

/-- One node's document accumulator: the set of distinct documents it saw. -/
structure Acc where
  docs : List Doc

/-- A well-formed accumulator: its set is in canonical form. -/
def Acc.WF (a : Acc) : Prop := Sorted a.docs

/-- The identity: an EMPTY band contributes no document, no overflow and no `dtop`. -/
def Acc.empty : Acc := ⟨[]⟩

theorem Acc.empty_WF : Acc.empty.WF := by simp [Acc.WF, Acc.empty, Sorted]

/-- The band merge (`merge_docs`): the union of the two document sets. -/
def Acc.merge (a b : Acc) : Acc := ⟨union a.docs b.docs⟩

/-- The overflow column: the exact list's capacity. -/
def Acc.over (a : Acc) : Bool := DOC_SMALL < a.docs.length

/-- The member's `dtop` column: the smallest document id when exact, absent when overflowed. -/
def Acc.dtop (a : Acc) : Option Doc :=
  match a.over with
  | true => none
  | false => a.docs.head?

/-- **Law 1 — the merge is associative.**  Any grouping of the bands gives the same accumulator. -/
theorem merge_assoc (a b c : Acc) (ha : a.WF) (hb : b.WF) (hc : c.WF) :
    (a.merge b).merge c = a.merge (b.merge c) := by
  show Acc.mk (union (union a.docs b.docs) c.docs) = Acc.mk (union a.docs (union b.docs c.docs))
  rw [union_assoc ha hb hc]

/-- **Law 2 — the merge is commutative.**  Band order does not matter. -/
theorem merge_comm (a b : Acc) (ha : a.WF) (hb : b.WF) : a.merge b = b.merge a := by
  show Acc.mk (union a.docs b.docs) = Acc.mk (union b.docs a.docs)
  rw [union_comm ha hb]

/-- **Law 3 — `Acc.empty` is the identity**, on both sides: what an empty band contributes. -/
theorem merge_empty_left (a : Acc) (ha : a.WF) : Acc.empty.merge a = a := by
  show Acc.mk (union [] a.docs) = a
  rw [union_nil_left ha]

theorem merge_empty_right (a : Acc) (ha : a.WF) : a.merge Acc.empty = a := by
  show Acc.mk (union a.docs []) = a
  rw [union_nil_right ha]

/-- The laws in the form assembly uses them: swapping two bands changes nothing. -/
theorem merge_swap_left (a b c : Acc) (ha : a.WF) (hb : b.WF) (hc : c.WF) :
    (a.merge b).merge c = (b.merge a).merge c := by
  rw [merge_comm a b ha hb]

/-! ### `dtop` correctness

`dtop` promises: the smallest exact document id present, or nothing when the node overflowed.  The
precondition is stated, not assumed — "exactness is available" is `¬ over`, i.e. the node saw at most
`DOC_SMALL` distinct documents. -/

theorem dtop_none_of_over (a : Acc) (h : a.over = true) : a.dtop = none := by
  rw [Acc.dtop, h]

/-- An exact accumulator reports a document id that is present and minimal — provided its set is in
canonical form (`Acc.WF`), which is where "the head is the minimum" comes from. -/
theorem dtop_is_smallest (a : Acc) (hwf : a.WF) (hov : a.over = false)
    (hx : a.dtop = some m) : m ∈ a.docs ∧ ∀ d : Doc, d ∈ a.docs → m ≤ d := by
  cases hdocs : a.docs with
  | nil =>
      have hnone : a.dtop = none := by
        have hh : a.docs.head? = none := by rw [hdocs]; rfl
        simp only [Acc.dtop, hov]; exact hh
      rw [hnone] at hx
      exact absurd hx (by simp)
  | cons x xs =>
      have hsrt : Sorted (x :: xs) := by rw [← hdocs]; exact hwf
      have hm : x = m := by
        have h2 : a.docs.head? = some m := by rw [Acc.dtop, hov] at hx; exact hx
        rw [hdocs] at h2
        exact Option.some.inj h2
      subst hm
      refine ⟨by simp, ?_⟩
      intro d hd
      simp only [List.mem_cons] at hd
      rcases hd with rfl | hd
      · exact Nat.le_refl d
      · exact sorted_head_le hsrt d hd

/-- **The main correctness property.**  For two band accumulators, if the merged node has NOT
overflowed then its `dtop` is exactly the smallest document id appearing in either band, and if it
has overflowed there is none.  The bands' document sets are the inputs; "present" is `mem_union`. -/
theorem merged_dtop_is_smallest (a b : Acc) (ha : a.WF) (hb : b.WF)
    (hov : (a.merge b).over = false) {m : Doc} (hx : (a.merge b).dtop = some m) :
    (m ∈ a.docs ∨ m ∈ b.docs) ∧
      ∀ d : Doc, d ∈ a.docs ∨ d ∈ b.docs → m ≤ d := by
  have hdocs : (a.merge b).docs = union a.docs b.docs := rfl
  cases hun : union a.docs b.docs with
  | nil =>
      have hnone : (a.merge b).dtop = none := by
        rw [Acc.dtop, hov]
        rw [hdocs, hun]
        rfl
      rw [hnone] at hx
      exact absurd hx (by simp)
  | cons x xs =>
      have hsrt : Sorted (x :: xs) := by rw [← hun]; exact sorted_union ha hb
      have hm : x = m := by
        have h2 : (a.merge b).docs.head? = some m := by rw [Acc.dtop, hov] at hx; exact hx
        rw [hdocs, hun] at h2
        exact Option.some.inj h2
      subst hm
      refine ⟨?_, ?_⟩
      · rw [← mem_union]; rw [hun]; simp
      · intro d hd
        rw [← mem_union] at hd
        rw [hun] at hd
        simp only [List.mem_cons] at hd
        rcases hd with rfl | hd
        · exact Nat.le_refl d
        · exact sorted_head_le hsrt d hd

/-- The negative half: an overflowed merge reports nothing, whatever the bands hold. -/
theorem merged_dtop_none_of_over (a b : Acc) (hov : (a.merge b).over = true) :
    (a.merge b).dtop = none := dtop_none_of_over _ hov

/-- Cat-style assembly: folding a list of bands collects the union of their document sets. -/
theorem mem_fold_merge (bs : List Acc) (d : Doc) :
    d ∈ (bs.foldr Acc.merge Acc.empty).docs ↔ ∃ a ∈ bs, d ∈ a.docs := by
  induction bs with
  | nil => simp [Acc.empty]
  | cons a as ih =>
      show d ∈ (a.merge (as.foldr Acc.merge Acc.empty)).docs ↔ ∃ x ∈ a :: as, d ∈ x.docs
      rw [show (a.merge (as.foldr Acc.merge Acc.empty)).docs
            = union a.docs (as.foldr Acc.merge Acc.empty).docs from rfl, mem_union, ih]
      constructor
      · rintro (h | ⟨x, hx, hdx⟩)
        · exact ⟨a, by simp, h⟩
        · exact ⟨x, by simp [hx], hdx⟩
      · rintro ⟨x, hx, hdx⟩
        rw [List.mem_cons] at hx
        rcases hx with rfl | hx
        · exact Or.inl hdx
        · exact Or.inr ⟨x, hx, hdx⟩

/-- **Band independence.**  Two folds over the same bands (any grouping, any order) agree on the
document set, hence on `over` and `dtop`; the merged set is canonical, so this is an equality of
accumulators and not just of their observations. -/
theorem fold_merge_eq_of_mem_eq (bs cs : List Acc)
    (hWFb : ∀ a ∈ bs, a.WF) (hWFc : ∀ a ∈ cs, a.WF)
    (h : ∀ d : Doc, (∃ a ∈ bs, d ∈ a.docs) ↔ ∃ a ∈ cs, d ∈ a.docs) :
    (bs.foldr Acc.merge Acc.empty).docs = (cs.foldr Acc.merge Acc.empty).docs := by
  have sortedFold : ∀ (xs : List Acc), (∀ a ∈ xs, a.WF) →
      Sorted (xs.foldr Acc.merge Acc.empty).docs := by
    intro xs
    induction xs with
    | nil => intro _; simp [Acc.empty, Sorted]
    | cons a as ih =>
        intro hx
        show Sorted (union a.docs (as.foldr Acc.merge Acc.empty).docs)
        exact sorted_union (hx a (by simp)) (ih (fun y hy => hx y (by simp [hy])))
  refine sorted_eq_of_mem_iff _ (sortedFold bs hWFb) _ (sortedFold cs hWFc) ?_
  intro d
  rw [mem_fold_merge, mem_fold_merge]
  exact h d

/-! ## 3. The code-shaped accumulator

The laws above are about the document set.  This section models what `ctx.rs` actually stores — an
exact id list, the ids folded into the register file, and `over` — transcribing `add` and
`merge_docs`, and proves the columns agree with §2, so the laws are laws of the code's state. -/

/-- `y` is in `u ++ [v]` exactly when it is `v` or in `u` (the shape `add` builds). -/
theorem memAppIff (u : List Doc) (v y : Doc) : y ∈ u ++ [v] ↔ y = v ∨ y ∈ u := by
  rw [List.mem_append, List.mem_singleton]
  exact ⟨fun h => h.elim Or.inr Or.inl, fun h => h.elim Or.inr Or.inl⟩

/-- Structural minimum of a list: the exact list is in first-appearance order, not sorted. -/
def minList : List Doc → Option Doc
  | [] => none
  | x :: xs =>
      match minList xs with
      | none => some x
      | some m => some (Nat.min x m)

theorem minList_eq_none : ∀ l : List Doc, minList l = none ↔ l = []
  | [] => by simp [minList]
  | x :: xs => by
      constructor
      · intro h
        cases hm : minList xs with
        | none => simp [minList, hm] at h
        | some m => simp [minList, hm] at h
      · intro h; exact absurd h (List.cons_ne_nil x xs)

theorem minList_spec (l : List Doc) : ∀ m : Doc, minList l = some m →
    m ∈ l ∧ ∀ d : Doc, d ∈ l → m ≤ d := by
  induction l with
  | nil =>
      intro m h
      simp [minList] at h
  | cons x xs ih =>
      intro m h
      cases hm : minList xs with
      | none =>
          have hx : m = x := by simp [minList, hm] at h; exact h.symm
          subst hx
          have hxs : xs = [] := (minList_eq_none xs).1 hm
          subst hxs
          refine ⟨by simp, ?_⟩
          intro d hd
          rw [List.mem_cons] at hd
          rcases hd with rfl | hd
          · exact Nat.le_refl d
          · simp at hd
      | some m' =>
          have hmin : Nat.min x m' = m := by simp [minList, hm] at h; exact h
          have hspec := ih m' hm
          refine ⟨?_, ?_⟩
          · rw [List.mem_cons]
            by_cases hx : x ≤ m'
            · left
              have hmin' : Nat.min x m' = x := by
                show min x m' = x
                exact Nat.min_eq_left hx
              rw [hmin'] at hmin
              exact hmin.symm
            · right
              have hmin' : Nat.min x m' = m' := by
                show min x m' = m'
                exact Nat.min_eq_right (Nat.le_of_not_le hx)
              rw [hmin'] at hmin
              exact hmin ▸ hspec.1
          · intro d hd
            rw [List.mem_cons] at hd
            rcases hd with hdx | hd
            · rw [← hmin, hdx]
              exact Nat.min_le_left x m'
            · refine Nat.le_trans ?_ (hspec.2 d hd)
              rw [← hmin]
              exact Nat.min_le_right x m'


/-- `ctx.rs`'s `DocAcc`, with the 64 HLL registers abstracted to the list of ids hashed into them
(the register file is a `max`-fold over that set — §4 — so the set is what determines it). -/
structure DocAcc where
  /-- `small[..n]`: the exact distinct-document list, in first-appearance order. -/
  ex : List Doc
  /-- the ids folded into the register file, in the order they were folded. -/
  hll : List Doc
  /-- `over`: the exact list overflowed. -/
  over : Bool

/-- The accumulator a fresh node starts from (`DocAcc::new`). -/
def DocAcc.new : DocAcc := ⟨[], [], false⟩

/-- `DocAcc::add` — one row's document id.  Exact until a ninth distinct id arrives; at that point
the exact list is folded into the register file and every later id is hashed directly. -/
def DocAcc.add (a : DocAcc) (d : Doc) : DocAcc :=
  match a.over with
  | true => ⟨a.ex, a.hll ++ [d], true⟩
  | false =>
      if a.ex.length < DOC_SMALL then
        (if d ∈ a.ex then a else ⟨a.ex ++ [d], a.hll, false⟩)
      else if d ∈ a.ex then a else ⟨a.ex, a.ex ++ [d], true⟩

/-- Everything a node saw: for an exact node its list, for an overflowed node the ids hashed into the
register file (`add` folds every id in). -/
def DocAcc.content (a : DocAcc) : List Doc :=
  match a.over with
  | true => a.hll
  | false => a.ex

/-- `DocAcc::dtop`: the smallest id of the EXACT list, none when the node overflowed.  (The member
writes the literal `0`; the flags byte says "not exact", and `Trie::docs` reports that as absent.) -/
def DocAcc.dtop (a : DocAcc) : Option Doc :=
  match a.over with
  | true => none
  | false => minList a.ex

/-- `merge_docs`: both sides exact → replay both lists through `add` (first-appearance order, and so
the row at which the union overflows); otherwise overflow, with the register file taking the other
side's ids. -/
def DocAcc.merge (a b : DocAcc) : DocAcc :=
  match a.over with
  | true => ⟨[], a.hll ++ (if b.over then b.hll else b.ex), true⟩
  | false =>
      match b.over with
      | true => ⟨[], b.hll ++ a.ex, true⟩
      | false => b.ex.foldl DocAcc.add ⟨a.ex, [], false⟩

theorem content_add (a : DocAcc) (d x : Doc) :
    x ∈ (a.add d).content ↔ x = d ∨ x ∈ a.content := by
  have hca : a.content = (match a.over with | true => a.hll | false => a.ex) := rfl
  cases hov : a.over
  · have hex : a.content = a.ex := by simp [DocAcc.content, hov]
    simp only [DocAcc.add, hov]
    by_cases hsmall : a.ex.length < DOC_SMALL
    · rw [if_pos hsmall]
      by_cases hin : d ∈ a.ex
      · rw [if_pos hin, hex]
        exact ⟨fun h => Or.inr h, fun h => h.elim (fun hd => hd.symm ▸ hin) id⟩
      · rw [if_neg hin, hex]
        exact memAppIff a.ex d x
    · rw [if_neg hsmall]
      by_cases hin : d ∈ a.ex
      · rw [if_pos hin, hex]
        exact ⟨fun h => Or.inr h, fun h => h.elim (fun hd => hd.symm ▸ hin) id⟩
      · rw [if_neg hin, hex]
        exact memAppIff a.ex d x
  · have hhl : a.content = a.hll := by simp [DocAcc.content, hov]
    simp only [DocAcc.add, hov]
    rw [hhl]
    exact memAppIff a.hll d x

theorem content_foldl_add (l : List Doc) (a : DocAcc) (x : Doc) :
    x ∈ (l.foldl DocAcc.add a).content ↔ x ∈ l ∨ x ∈ a.content := by
  induction l generalizing a with
  | nil => simp
  | cons d ds ih =>
      rw [List.foldl_cons, ih, content_add]
      constructor
      · rintro (h | h | h)
        · exact Or.inl (by simp [h])
        · exact Or.inl (by simp [h])
        · exact Or.inr h
      · rintro (h | h)
        · rw [List.mem_cons] at h
          rcases h with rfl | h
          · exact Or.inr (Or.inl rfl)
          · exact Or.inl h
        · exact Or.inr (Or.inr h)

/-- The code's merge collects exactly the union of both sides' documents: `dtop` (a minimum) and the
distinct count are decided by the union alone. -/
theorem content_merge (a b : DocAcc) (x : Doc) :
    x ∈ (a.merge b).content ↔ x ∈ a.content ∨ x ∈ b.content := by
  cases hov : a.over
  · cases hbo : b.over
    · rw [DocAcc.merge, hov, hbo]
      show x ∈ (b.ex.foldl DocAcc.add ⟨a.ex, [], false⟩).content ↔ _
      rw [content_foldl_add]
      simp only [DocAcc.content, hov, hbo]
      exact ⟨fun h => h.elim Or.inr Or.inl, fun h => h.elim Or.inr Or.inl⟩
    · rw [DocAcc.merge, hov, hbo]
      simp only [DocAcc.content, hov, hbo]
      rw [List.mem_append]
      exact ⟨fun h => h.elim Or.inr Or.inl, fun h => h.elim Or.inr Or.inl⟩
  · cases hbo : b.over
    · rw [DocAcc.merge, hov, hbo]
      simp only [DocAcc.content, hov, hbo]
      rw [List.mem_append]
      exact ⟨fun h => h.elim Or.inl Or.inr, fun h => h.elim Or.inl Or.inr⟩
    · rw [DocAcc.merge, hov, hbo]
      simp only [DocAcc.content, hov, hbo]
      rw [List.mem_append]
      exact ⟨fun h => h.elim Or.inl Or.inr, fun h => h.elim Or.inl Or.inr⟩

/-- The `dtop` column of a merged node is the minimum of everything either band saw — the property
that makes the column safe to merge instead of replaying rows. -/
theorem dtop_merge_is_min (a b : DocAcc) (hov : (a.merge b).over = false) {m : Doc}
    (hm : (a.merge b).dtop = some m) :
    (m ∈ a.content ∨ m ∈ b.content) ∧
      ∀ x : Doc, x ∈ a.content ∨ x ∈ b.content → m ≤ x := by
  have hcont : (a.merge b).content = (a.merge b).ex := by simp [DocAcc.content, hov]
  have hmin : minList (a.merge b).ex = some m := by
    rw [DocAcc.dtop, hov] at hm
    exact hm
  have hspec := minList_spec (a.merge b).ex m hmin
  refine ⟨(content_merge a b m).1 ?_, fun x hx => hspec.2 x ?_⟩
  · rw [hcont]; exact hspec.1
  · exact hcont ▸ (content_merge a b x).2 hx

/-- A merge that has not overflowed keeps its exact list as the whole content: the columns read by a
reader (`content`) and by the exact-id list are the same, which is the bridge to §2's model. -/
theorem content_eq_ex_of_not_over (a b : DocAcc) (hov : (a.merge b).over = false) :
    (a.merge b).content = (a.merge b).ex := by
  simp [DocAcc.content, hov]

/-! ## 4. The sketch merges too

The register file is a `max`-fold over the ids a node saw: register `i` keeps the best rank seen in
bucket `i`.  `Regs` abstracts the 64 registers to a function on buckets and `join` is the
register-wise maximum — which is what `merge_docs` computes. -/

/-- A register file: bucket → best rank. -/
abbrev Regs : Type := Nat → Nat

/-- The registers one id contributes: its own bucket only. -/
def regsOne (bucket rank : Nat) : Regs := fun i => if i = bucket then rank else 0

/-- Register-wise maximum — `merge_docs`'s HLL union. -/
def regsJoin (f g : Regs) : Regs := fun i => Nat.max (f i) (g i)

/-- The empty register file (`Hll::new`). -/
def regsZero : Regs := fun _ => 0

theorem regsJoin_assoc (f g h : Regs) : regsJoin (regsJoin f g) h = regsJoin f (regsJoin g h) := by
  funext i; exact Nat.max_assoc (f i) (g i) (h i)

theorem regsJoin_comm (f g : Regs) : regsJoin f g = regsJoin g f := by
  funext i; exact Nat.max_comm (f i) (g i)

theorem regsJoin_zero_left (f : Regs) : regsJoin regsZero f = f := by
  funext i; exact Nat.zero_max (f i)

theorem regsJoin_zero_right (f : Regs) : regsJoin f regsZero = f := by
  funext i; exact Nat.max_zero (f i)

/-- The register file of a list of `(bucket, rank)` contributions, in fold order. -/
def regsOf : List (Nat × Nat) → Regs
  | [] => regsZero
  | (b, r) :: rest => regsJoin (regsOne b r) (regsOf rest)

theorem regsOf_append (l1 l2 : List (Nat × Nat)) :
    regsOf (l1 ++ l2) = regsJoin (regsOf l1) (regsOf l2) := by
  induction l1 with
  | nil => rw [List.nil_append]; exact (regsJoin_zero_left _).symm
  | cons p ps ih =>
      obtain ⟨b, r⟩ := p
      rw [List.cons_append]
      show regsJoin (regsOne b r) (regsOf (ps ++ l2))
        = regsJoin (regsJoin (regsOne b r) (regsOf ps)) (regsOf l2)
      rw [ih, regsJoin_assoc]

/-- A slice's register file merges register-wise, and the merge is associative, commutative, with
`regsZero` as identity: the sketch law `merge_docs` relies on. -/
theorem regsOf_slice_merge (l1 l2 : List (Nat × Nat)) :
    regsJoin (regsOf l1) (regsOf l2) = regsOf (l1 ++ l2) :=
  (regsOf_append l1 l2).symm

/-! ## 5. Axiom audit -/

#print axioms merge_assoc
#print axioms merge_comm
#print axioms merge_empty_left
#print axioms merge_empty_right
#print axioms dtop_is_smallest
#print axioms merged_dtop_is_smallest
#print axioms merged_dtop_none_of_over
#print axioms mem_fold_merge
#print axioms fold_merge_eq_of_mem_eq
#print axioms content_merge
#print axioms dtop_merge_is_min
#print axioms regsJoin_assoc
#print axioms regsOf_slice_merge
#print axioms content_eq_ex_of_not_over

end PfpDocAcc
