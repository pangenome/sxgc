/-
# TokenSpaceExpansion — core generic symbol-PFP owned-offset expansion invariants (W102)

Self-contained core/`Init` Lean (no Mathlib, no `sorry`, no new axioms).

Contents:
* §1 the same boundary-policy parameter record instantiated for the byte
  alphabet (content `0..253`, SEP=254, TERM=255, 8-bit range) and the token
  alphabet (content `0..100277`, SEP=100278, TERM=100279, 17-bit range); only
  word width/range and boundary symbol values differ;
* §2 the owned-offset expansion key: finite PFP representative window, then
  successor phrase rank, then position; lexical leading-symbol slices are
  contiguous intervals of the same global key order;
* §3 expansion correctness: an order that is a permutation of the owned offsets
  and strictly sorted by the expansion key is strictly sorted by the true
  suffix order, given the PFP key-soundness contract proved by PfpLift/PfpEnd;
* §4 lexical slice concatenation and global rank-base/carry stitching:
  concatenating key-sorted symbol slices in ascending symbol range preserves
  the strict global order, and cumulative slice counts telescope so the rank
  base/carry is independent of how many slices a fixed width creates.
-/

namespace TokenSpaceExpansion

/-! ## 1. Uniform boundary policy, parameterized by word width/range -/

structure Boundary where
  name : String
  sigma : Nat
  content_max : Nat
  sep : Nat
  term : Nat
  levels : Nat
  word_bits : Nat
deriving DecidableEq, Repr

def byteBoundary : Boundary :=
  { name := "byte256", sigma := 256, content_max := 253, sep := 254, term := 255,
    levels := 8, word_bits := 8 }

def tokenBoundary : Boundary :=
  { name := "token100280", sigma := 100280, content_max := 100277, sep := 100278,
    term := 100279, levels := 17, word_bits := 17 }

def Boundary.wellFormed (b : Boundary) : Prop :=
  b.content_max < b.sep ∧ b.sep < b.term ∧ b.term + 1 = b.sigma ∧
    b.levels ≥ 1 ∧ (2 ^ b.levels) ≥ b.sigma

theorem byteBoundary_wellFormed : byteBoundary.wellFormed := by
  unfold Boundary.wellFormed
  decide

theorem tokenBoundary_wellFormed : tokenBoundary.wellFormed := by
  unfold Boundary.wellFormed
  decide

/-- The same content/SEP/TERM boundary test works for both alphabets. -/
def Boundary.isContent (b : Boundary) (x : Nat) : Prop := x ≤ b.content_max

theorem boundary_content_ne_sep (b : Boundary) (hwf : b.wellFormed) (x : Nat)
    (h : b.isContent x) : x ≠ b.sep := by
  unfold Boundary.isContent at h
  unfold Boundary.wellFormed at hwf
  exact Nat.ne_of_lt (Nat.lt_of_le_of_lt h hwf.1)

theorem boundary_content_ne_term (b : Boundary) (hwf : b.wellFormed) (x : Nat)
    (h : b.isContent x) : x ≠ b.term := by
  unfold Boundary.isContent at h
  unfold Boundary.wellFormed at hwf
  exact Nat.ne_of_lt (Nat.lt_trans (Nat.lt_of_le_of_lt h hwf.1) hwf.2.1)

/-- Byte and token content symbols both exclude the shared boundary policy
symbols: content-only patterns/histograms never contain SEP or TERM. -/
theorem byte_content_excludes_boundaries (x : Nat) (h : byteBoundary.isContent x) :
    x ≠ byteBoundary.sep ∧ x ≠ byteBoundary.term :=
  ⟨boundary_content_ne_sep byteBoundary byteBoundary_wellFormed x h,
   boundary_content_ne_term byteBoundary byteBoundary_wellFormed x h⟩

theorem token_content_excludes_boundaries (x : Nat) (h : tokenBoundary.isContent x) :
    x ≠ tokenBoundary.sep ∧ x ≠ tokenBoundary.term :=
  ⟨boundary_content_ne_sep tokenBoundary tokenBoundary_wellFormed x h,
   boundary_content_ne_term tokenBoundary tokenBoundary_wellFormed x h⟩

/-! ## 2. Lexicographic window order and the owned-offset expansion key -/

/-- Strict lexicographic order on symbol sequences: first differing symbol
decides, proper prefix is smaller. -/
def Lex : List Nat → List Nat → Prop
  | [], [] => False
  | [], _ :: _ => True
  | _ :: _, [] => False
  | a :: as, b :: bs => a < b ∨ (a = b ∧ Lex as bs)

theorem lex_cons_cons {a : Nat} {as : List Nat} {b : Nat} {bs : List Nat} :
    Lex (a :: as) (b :: bs) ↔ a < b ∨ (a = b ∧ Lex as bs) := Iff.rfl

theorem lex_irrefl (a : List Nat) : ¬ Lex a a := by
  induction a with
  | nil => intro h; exact h
  | cons x xs ih =>
    intro h
    rcases lex_cons_cons.mp h with hlt | ⟨_, hrec⟩
    · exact Nat.lt_irrefl x hlt
    · exact ih hrec

instance instDecidableLex : DecidableRel Lex := fun a b =>
  match a, b with
  | [], [] => isFalse id
  | [], _ :: _ => isTrue trivial
  | _ :: _, [] => isFalse id
  | x :: xs, y :: ys =>
    letI : Decidable (Lex xs ys) := instDecidableLex xs ys
    decidable_of_iff (x < y ∨ (x = y ∧ Lex xs ys)) lex_cons_cons

/-- One owned offset of the PFP parse: its finite representative window (from
the owned offset to the phrase end plus the PFP overlap, terminal shorter), the
successor phrase's suffix rank (0 = END), and its unique global position. -/
structure Owned where
  win : List Nat
  succ : Nat
  pos : Nat
deriving DecidableEq, Repr

/-- The expansion key order: representative window, then successor rank, then
unique position (a total tie-break). This is exactly what the builder sorts by. -/
def keyLt (a b : Owned) : Prop :=
  Lex a.win b.win ∨
    (a.win = b.win ∧ (a.succ < b.succ ∨ (a.succ = b.succ ∧ a.pos < b.pos)))

theorem keyLt_of_window_lex {a b : Owned} (h : Lex a.win b.win) : keyLt a b :=
  Or.inl h

instance instDecidableKeyLt : DecidableRel keyLt := fun a b => by
  unfold keyLt
  infer_instance

theorem keyLt_irrefl (a : Owned) : ¬ keyLt a a := by
  unfold keyLt
  rintro (h | ⟨_, h | h⟩)
  · exact lex_irrefl a.win h
  · exact Nat.lt_irrefl a.succ h
  · exact Nat.lt_irrefl a.pos h.2

/-- A leading-symbol bucket: all windows are non-empty, so the first symbol is
the primary key component. Items of an earlier symbol bucket sit strictly below
items of a later bucket in the same global key order. -/
theorem bucket_below_of_leading_lt {x y : Nat} {xs ys : List Nat} (h : x < y) :
    Lex (x :: xs) (y :: ys) :=
  lex_cons_cons.mpr (Or.inl h)

/-- Lexical execution slices are ordered contiguous symbol intervals; every
item in slice i has a leading symbol below every item in slice j (i<j), so all
slice-i keys are strictly below all slice-j keys. -/
theorem slice_below_of_leading_lt {a b : Owned} {xa xb : Nat} {ta tb : List Nat}
    (ha : a.win = xa :: ta) (hb : b.win = xb :: tb) (hlt : xa < xb) : keyLt a b := by
  apply keyLt_of_window_lex
  rw [ha, hb]
  exact bucket_below_of_leading_lt hlt

/-! ## 3. Expansion order correctness -/

/-- The PFP key-soundness contract: for owned offsets of one parse, comparing
the finite representative window and then the successor phrase rank agrees with
comparing the true suffix order (plus the unique-position tie-break). This is
the content of `PfpLift.window_then_rank` / `PfpEnd.end_window_then_rank`; the
builder verifies that its emitted permutation is `keyLt`-sorted, and the
oracle verifies the contract on every position. -/
structure KeySound (suffix : Owned → List Nat) (items : List Owned) : Prop where
  sound : ∀ a ∈ items, ∀ b ∈ items, a.pos ≠ b.pos →
    (Lex (suffix a) (suffix b) ↔ keyLt a b)

theorem pairwise_of_rel (l : List Owned) (R S : Owned → Owned → Prop)
    (h : ∀ a ∈ l, ∀ b ∈ l, R a b → S a b) (hR : l.Pairwise R) : l.Pairwise S := by
  induction l with
  | nil => exact List.Pairwise.nil
  | cons x xs ih =>
    rw [List.pairwise_cons] at hR ⊢
    refine ⟨?_, ?_⟩
    · intro y hy
      exact h x List.mem_cons_self y (List.mem_cons_of_mem x hy) (hR.1 y hy)
    · apply ih
      · intro a ha b hb
        exact h a (List.mem_cons_of_mem x ha) b (List.mem_cons_of_mem x hb)
      · exact hR.2

/-- Any permutation of the owned offsets that is strictly increasing under the
expansion key is strictly increasing under the true suffix order, provided the
key-soundness contract holds on the item set and positions are unique. -/
theorem expansion_is_suffix_order (suffix : Owned → List Nat) (items order : List Owned)
    (H : KeySound suffix items)
    (hperm : order.Perm items)
    (huniq : ∀ a ∈ items, ∀ b ∈ items, a.pos = b.pos → a = b)
    (hsorted : order.Pairwise keyLt) :
    order.Pairwise (fun a b => Lex (suffix a) (suffix b)) := by
  apply pairwise_of_rel order keyLt (fun a b => Lex (suffix a) (suffix b))
  · intro a ha b hb hk
    have haI : a ∈ items := hperm.mem_iff.mp ha
    have hbI : b ∈ items := hperm.mem_iff.mp hb
    have hne : a ≠ b := by
      intro hab
      subst hab
      exact keyLt_irrefl a hk
    have hpos : a.pos ≠ b.pos := by
      intro hp
      exact hne (huniq a haI b hbI hp)
    exact (H.sound a haI b hbI hpos).mpr hk
  · exact hsorted

/-! ## 4. Lexical slice concatenation and global rank-base/carry stitching -/

/-- Sorted pieces whose rows are pairwise separated concatenate to a sorted
list. This is the invariant for emitting the expansion in declared lexical
symbol slices and concatenating them in symbol order. -/
def Below (p q : List Owned) : Prop := ∀ x ∈ p, ∀ y ∈ q, keyLt x y

theorem slice_concat_sorted (pieces : List (List Owned))
    (hsorted : ∀ p ∈ pieces, p.Pairwise keyLt)
    (hsep : List.Pairwise Below pieces) :
    List.Pairwise keyLt pieces.flatten := by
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

/-- Total symbols in a symbol-count interval `[lo, hi)`. -/
def intervalCount (counts : List Nat) (lo hi : Nat) : Nat :=
  ((counts.drop lo).take (hi - lo)).sum

/-- Global rank base of an interval is the prefix count before `lo`. -/
def rankBase (counts : List Nat) (lo : Nat) : Nat := (counts.take lo).sum

theorem take_add_split (xs : List Nat) (lo d : Nat) :
    xs.take (lo + d) = xs.take lo ++ (xs.drop lo).take d := by
  induction xs generalizing lo d with
  | nil => simp
  | cons y ys ih =>
    cases lo with
    | zero => simp
    | succ lo' =>
      simp only [List.take, List.drop, Nat.succ_add]
      exact congrArg (List.cons y) (ih lo' d)

/-- Global rank base/carry stitching for lexical slices: the rank base of the
end of a slice equals the rank base of its start plus the slice row count. Any
partition of the symbol range into slices telescopes to the same global base
and total, so lexical slice width cannot change the emitted permutation or its
global ranks. -/
theorem slice_rank_base_stitch (counts : List Nat) (lo w : Nat) :
    rankBase counts (lo + w) = rankBase counts lo + intervalCount counts lo (lo + w) := by
  unfold rankBase intervalCount
  rw [take_add_split counts lo w, List.sum_append]
  rw [Nat.add_sub_cancel_left]

/-- A three-part lexical split repeats the carry exactly: base(lo) +
rows(lo,mid) + rows(mid,hi) = base(hi). -/
theorem slice_rank_base_split (counts : List Nat) (lo mid hi : Nat) (h1 : lo ≤ mid)
    (h2 : mid ≤ hi) :
    rankBase counts hi =
      rankBase counts lo + intervalCount counts lo mid + intervalCount counts mid hi := by
  have hlo : lo + (mid - lo) = mid := Nat.add_sub_of_le h1
  have hmid : mid + (hi - mid) = hi := Nat.add_sub_of_le h2
  rw [← hmid, slice_rank_base_stitch counts mid (hi - mid)]
  rw [← hlo, slice_rank_base_stitch counts lo (mid - lo)]

/-! ## 5. Concrete two-alphabet expansion key instances (same functions) -/

/-- Byte-alphabet key example: equal windows, successor rank breaks the tie. -/
example : keyLt
    { win := [byteBoundary.content_max - 252, byteBoundary.sep], succ := 3, pos := 9 }
    { win := [byteBoundary.content_max - 252, byteBoundary.sep], succ := 4, pos := 10 } := by
  decide

/-- Token-alphabet key example through the same `keyLt`: window comparison first. -/
example : keyLt
    { win := [tokenBoundary.content_max, tokenBoundary.sep], succ := 1, pos := 2 }
    { win := [tokenBoundary.content_max, tokenBoundary.term], succ := 0, pos := 3 } := by
  decide

#print axioms boundary_content_ne_sep
#print axioms byte_content_excludes_boundaries
#print axioms token_content_excludes_boundaries
#print axioms keyLt_irrefl
#print axioms slice_below_of_leading_lt
#print axioms expansion_is_suffix_order
#print axioms slice_concat_sorted
#print axioms slice_rank_base_stitch
#print axioms slice_rank_base_split

end TokenSpaceExpansion
