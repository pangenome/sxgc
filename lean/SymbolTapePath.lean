/-
# SymbolTapePath — core symbol-tape path-unification invariant for W99

Self-contained core/`Init` Lean (no Mathlib, no `sorry`, no new axioms).

The operator law (W99) allows the symbol alphabet to be the one orthogonal
input element after the front-end.  This file states the clean order-theoretic
invariant that makes that law meaningful: when a front-end encodes its symbols
as dense, order-preserving `Nat` IDs (bytes `0..255` with a reserved END, or
token IDs `0..100277` with structural SEP/TERM), the lexicographic order used
by the generic symbol-PFP / symbol-range engine depends only on the *order* of
the alphabet, not on its size, type or name.  Therefore the same generic engine
computes the same phrase/suffix order for every allowed alphabet encoding.

Contents:
* §1 `LexLt`: lexicographic order on symbol lists (numeric order,
  shorter-is-smaller on proper prefixes);
* §2 `OrderEmb`: an alphabet encoding that reflects and preserves `<`;
* §3 `lexLt_map_iff`: order embeddings preserve `LexLt` in both directions;
* §4 a corollary: two order embeddings into `Nat` agree on the induced order.
-/

namespace SymbolTapePath

/-- Lexicographic order on symbol lists: numeric symbol order, shorter-is-smaller
on proper prefixes.  This is the order the generic symbol engine uses. -/
inductive LexLt : List Nat → List Nat → Prop
  | nil_cons (b : Nat) (bs : List Nat) : LexLt [] (b :: bs)
  | head (a b : Nat) (as bs : List Nat) (h : a < b) : LexLt (a :: as) (b :: bs)
  | tail (a : Nat) (as bs : List Nat) (h : LexLt as bs) : LexLt (a :: as) (a :: bs)

/-- An alphabet encoding is order-preserving and order-reflecting: it maps a
concrete symbol alphabet into dense `Nat` IDs without changing `<`. -/
def OrderEmb (f : Nat → Nat) : Prop := ∀ a b : Nat, a < b ↔ f a < f b

theorem lexLt_cons_iff (a : Nat) (as bs : List Nat) :
    LexLt (a :: as) (a :: bs) ↔ LexLt as bs := by
  constructor
  · intro h
    cases h with
    | tail _ _ _ h => exact h
    | head _ _ _ _ hlt => exact absurd hlt (Nat.lt_irrefl a)
  · intro h
    exact LexLt.tail a as bs h

theorem lexLt_cons_head_le {x y : Nat} {xs ys : List Nat}
    (h : LexLt (x :: xs) (y :: ys)) : x ≤ y := by
  cases h with
  | head _ _ _ _ hlt => exact Nat.le_of_lt hlt
  | tail _ _ _ _ => exact Nat.le_refl _

theorem lexLt_cons_same_head {x : Nat} {xs ys : List Nat}
    (h : LexLt (x :: xs) (x :: ys)) : LexLt xs ys := by
  cases h with
  | head _ _ _ _ hlt => exact absurd hlt (Nat.lt_irrefl x)
  | tail _ _ _ htail => exact htail

/-- Order embeddings preserve and reflect lexicographic list order. -/
theorem lexLt_map_iff (f : Nat → Nat) (hf : OrderEmb f) :
    ∀ as bs : List Nat, LexLt as bs ↔ LexLt (as.map f) (bs.map f)
  | [], [] => by
      constructor
      · intro h
        cases h
      · intro h
        cases h
  | [], b :: bs => by
      constructor
      · intro _
        exact LexLt.nil_cons (f b) (bs.map f)
      · intro _
        exact LexLt.nil_cons b bs
  | a :: as, [] => by
      constructor
      · intro h
        cases h
      · intro h
        cases h
  | a :: as, b :: bs => by
      constructor
      · intro h
        cases h with
        | head _ _ _ _ hlt =>
            exact LexLt.head (f a) (f b) (as.map f) (bs.map f) ((hf a b).mp hlt)
        | tail _ _ _ htail =>
            exact LexLt.tail (f a) (as.map f) (bs.map f)
              ((lexLt_map_iff f hf as bs).mp htail)
      · intro h
        rcases Nat.lt_trichotomy a b with hlt | heq | hgt
        · exact LexLt.head a b as bs hlt
        · subst heq
          exact LexLt.tail a as bs ((lexLt_map_iff f hf as bs).mpr
            (lexLt_cons_same_head h))
        · have hle : f a ≤ f b := lexLt_cons_head_le h
          have hblt : f b < f a := (hf b a).mp hgt
          exact absurd hle (Nat.not_le.mpr hblt)

/-- The induced order between two concrete alphabets is representation
independent: any two order embeddings compare the same symbol pairs. -/
theorem induced_order_agree (f g : Nat → Nat) (hf : OrderEmb f) (hg : OrderEmb g)
    (a b : Nat) : (f a < f b) ↔ (g a < g b) :=
  (hf a b).symm.trans (hg a b)

end SymbolTapePath
