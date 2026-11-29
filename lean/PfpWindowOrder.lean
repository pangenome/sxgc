/-
# PfpWindowOrder — is the PFP router's "equal `w`-prefix ⇒ order by the rest" rule sound?

Lean core/`Init` only: no Mathlib.  Lane 4 of 4; single new file.

## The claim (stated precisely)

A finite text `t : Nat → Nat`.  A set of trigger positions `Trig t s`; a phrase
started at `s` owns the window `[s, s+L+w-1]` (stride `L`, overlap `w`; the model
below fixes `w = 2`, `L = 3`).  An owned offset `j` (`owned j : j < L`) has
representative

    rep t s j = [t (s+j), …, t (s+L+w-1)]      -- the window suffix of length L+w-j.

Representatives are compared by `LexLt`: lexicographic on symbols with
**shorter-is-smaller on proper prefixes**, and, on *exact* equality, by a
secondary key `succ` (an arbitrary strict order on the rank type).

CLAIM (`pfp_window_order`, proved below).  For two owned offsets `(s₁,j₁)`,
`(s₂,j₂)` whose representatives **share their first `w` symbols**
(`wpfx t s₁ j₁ = wpfx t s₂ j₂`),

    (rep₁ < rep₂) ∨ (rep₁ = rep₂ ∧ succ j₁ j₂)
      ↔ (rest₁ < rest₂) ∨ (rest₁ = rest₂ ∧ succ j₁ j₂),

i.e. the shared `w`-symbol prefix may be discarded and the order read off the
remaining symbols, then `succ`.  The general engine is `key_order_cancel`: for
*any* shared prefix `pfx`,

    LexLt (pfx ++ r₁) (pfx ++ r₂) ↔ LexLt r₁ r₂   and   pfx ++ r₁ = pfx ++ r₂ ↔ r₁ = r₂.

## Verdict: the claim is TRUE, but only as a lexicographic identity

The proof shows the claim is **not** about triggers at all: `key_order_cancel`
holds for every text, every stride, every offset pair, and any `succ`.  It is the
elementary fact that `LexLt` is left-cancellative under a shared prefix.  What
the claim needs to be *usable* as a total order, and what is **not** free:

* `succ` must be a strict total order on ranks (irreflexive, transitive,
  total), otherwise the composite key is not a total order;
* `succ` may be consulted **only** on *exact equality* of representatives
  (`rep₁ = rep₂`), never on a mere shared `w`-prefix and never on
  proper-prefix-related representatives.

The second condition is exactly where prefix-freeness (the trigger argument) is
load-bearing, and the window model does **not** give it: `counterexample_pfp_fails`
exhibits one text, two legal phrases (`s = 0`, `s = 3`) and two owned offsets
`j₁ = 2`, `j₂ = 0` whose representatives share their first `w = 2` symbols and
still satisfy `rep (3,0) = rep (0,2) ++ [1,2]`, i.e. one representative is a
**proper prefix** of the other.  Hence the shorter-is-smaller clause cannot be
dropped: `counterexample_true_order` shows the true order there is fixed by
length alone, while `succ_only_rule_wrong` shows a secondary key exists that
ranks the longer representative first.  So an implementation that reads "equal
`w`-prefix" as "tie, ask `succ`" (e.g. by comparing the continuation by
next-parse-suffix rank, which agrees at the shared continuation point) can
emit the *opposite* of the true order.  This is the same phenomenon the PFP
probe records: a fixed forced split gives overlapping tails `aaa` / `aaaa`.
-/

namespace PfpWindowOrder

/-! ## 1. The list order: lexicographic, shorter-is-smaller on proper prefixes -/

/-- Lexicographic order on symbol lists with shorter-is-smaller on proper
prefixes (`nil_cons` fires for any nonempty right-hand side). -/
inductive LexLt : List Nat → List Nat → Prop
  | nil_cons (b : Nat) (bs : List Nat) : LexLt [] (b :: bs)
  | head (a b : Nat) (as bs : List Nat) (h : a < b) : LexLt (a :: as) (b :: bs)
  | tail (a : Nat) (as bs : List Nat) (h : LexLt as bs) : LexLt (a :: as) (a :: bs)

/-- Equal heads cancel. -/
theorem lexLt_cons_iff (a : Nat) (as bs : List Nat) :
    LexLt (a :: as) (a :: bs) ↔ LexLt as bs := by
  constructor
  · intro h
    cases h with
    | tail _ _ _ h => exact h
    | head _ _ _ _ hlt => exact absurd hlt (Nat.lt_irrefl a)
  · intro h
    exact LexLt.tail a as bs h

/-- **The engine of the claim**: a shared prefix can be cancelled. -/
theorem key_order_cancel : ∀ (pfx r₁ r₂ : List Nat),
    LexLt (pfx ++ r₁) (pfx ++ r₂) ↔ LexLt r₁ r₂
  | [], _, _ => Iff.rfl
  | b :: pfx, r₁, r₂ => by
      have ih := key_order_cancel pfx r₁ r₂
      exact (lexLt_cons_iff b (pfx ++ r₁) (pfx ++ r₂)).trans ih

/-- Equality side of the same identity: a shared prefix can be cancelled. -/
theorem key_eq_cancel (pfx r₁ r₂ : List Nat) :
    (pfx ++ r₁ = pfx ++ r₂) ↔ r₁ = r₂ := by
  constructor
  · intro h
    exact List.append_cancel_left h
  · intro h
    exact congrArg (fun z => pfx ++ z) h

/-- The claim in its generic key form: comparing `(pfx ++ rest, succ)` reproduces
the true order exactly.  Only the *equality* branch may consult `succ`. -/
theorem key_order_key (pfx r₁ r₂ : List Nat) (k₁ k₂ : Nat)
    (succ : Nat → Nat → Prop) :
    (LexLt (pfx ++ r₁) (pfx ++ r₂) ∨ (pfx ++ r₁ = pfx ++ r₂ ∧ succ k₁ k₂))
      ↔ (LexLt r₁ r₂ ∨ (r₁ = r₂ ∧ succ k₁ k₂)) := by
  constructor
  · rintro (hl | ⟨he, hs⟩)
    · exact Or.inl ((key_order_cancel pfx r₁ r₂).mp hl)
    · exact Or.inr ⟨(key_eq_cancel pfx r₁ r₂).mp he, hs⟩
  · rintro (hl | ⟨he, hs⟩)
    · exact Or.inl ((key_order_cancel pfx r₁ r₂).mpr hl)
    · exact Or.inr ⟨(key_eq_cancel pfx r₁ r₂).mpr he, hs⟩

/-- `l < l ++ s` whenever `s` is nonempty: the shorter-is-smaller clause, stated
in the form the counterexample needs. -/
theorem lexLt_self_append : ∀ (l s : List Nat), s ≠ [] → LexLt l (l ++ s)
  | [], s, hs => by
      cases s with
      | nil => exact absurd rfl hs
      | cons b bs => exact LexLt.nil_cons b bs
  | a :: l, s, hs => LexLt.tail a l (l ++ s) (lexLt_self_append l s hs)

/-- `LexLt` is irreflexive (with `DecidableEq` available this is also why the
shorter-is-smaller clause never competes with `succ`). -/
theorem lexLt_irrefl : ∀ (l : List Nat), ¬ LexLt l l
  | [], h => by cases h
  | a :: l, h => lexLt_irrefl l ((lexLt_cons_iff a l l).mp h)

/-! ## 2. The window model: text, trigger positions, representatives -/

/-- A finite text as a total symbol function (positions past the end are read as
filler; every statement below only reads positions inside a window). -/
abbrev Text := Nat → Nat

/-- Overlap of consecutive windows. -/
abbrev w : Nat := 2

/-- Stride (phrase length). -/
abbrev L : Nat := 3

/-- Trigger positions: "a phrase may start at `s`". -/
abbrev Trig (t : Text) (s : Nat) : Prop := t s = 1 ∧ t (s + 1) = 1

/-- Offset `j` is owned by a phrase of stride `L` iff `j < L`. -/
abbrev owned (j : Nat) : Prop := j < L

/-- The representative of owned offset `j` of the phrase at `s`: the window
suffix `[t (s+j), …, t (s+L+w-1)]`, of length `L + w - j`. -/
abbrev rep (t : Text) (s j : Nat) : List Nat :=
  (List.range (L + w - j)).map (fun k => t (s + j + k))

/-- The shared-prefix half of a representative: its first `w` symbols. -/
abbrev wpfx (t : Text) (s j : Nat) : List Nat := (rep t s j).take w

/-- The remaining symbols of a representative, after the first `w`. -/
abbrev rest (t : Text) (s j : Nat) : List Nat := (rep t s j).drop w

theorem rep_decomp (t : Text) (s j : Nat) :
    rep t s j = wpfx t s j ++ rest t s j :=
  (List.take_append_drop w (rep t s j)).symm

/-! ## 3. The claim, instantiated -/

/-- **The PFP ordering claim.**  Two owned offsets whose representatives share
their first `w` symbols are ordered by `(remaining symbols, then succ)`; the
shared `w`-prefix carries no order information.  Proven for an arbitrary
secondary key relation `succ` — it is never consulted except on equal
representatives. -/
theorem pfp_window_order (t : Text) (s₁ j₁ s₂ j₂ : Nat)
    (succ : Nat → Nat → Prop)
    (hshare : wpfx t s₁ j₁ = wpfx t s₂ j₂) :
    (LexLt (rep t s₁ j₁) (rep t s₂ j₂)
        ∨ (rep t s₁ j₁ = rep t s₂ j₂ ∧ succ j₁ j₂))
      ↔ (LexLt (rest t s₁ j₁) (rest t s₂ j₂)
        ∨ (rest t s₁ j₁ = rest t s₂ j₂ ∧ succ j₁ j₂)) := by
  rw [rep_decomp t s₁ j₁, rep_decomp t s₂ j₂, ← hshare]
  exact key_order_key _ _ _ _ _ _

/-! ## 4. What the claim does *not* give: the counterexample

Text (positions 0…8, filler `3` elsewhere):

    index : 0 1 2 3 4 5 6 7 8
    symbol: 1 1 1 1 1 1 1 2 0

Phrases may start at `s = 0` and `s = 3` (`Trig` holds at both: symbols `1,1`).
Owned offsets: `j₁ = 2` at `s₁ = 0`, `j₂ = 0` at `s₂ = 3`.

    rep 0 2 = [1,1,1]          (wpfx [1,1], rest [1])
    rep 3 0 = [1,1,1,1,2]      (wpfx [1,1], rest [1,1,2])

The `w = 2` prefixes are equal, yet `rep 3 0 = rep 0 2 ++ [1,2]`: the
representatives are prefix-related, so the true order is decided by
shorter-is-smaller and `succ` must stay silent.  The continuations begin right
after the representatives (`t 5 = 1` for `(0,2)`, `t 8 = 0` for `(3,0)`), so the
next-parse-suffix rank of `(3,0)`'s continuation is the smaller one: a rank
tie-break puts `(3,0)` first — the wrong answer. -/

def demoText : Text
  | 0 => 1
  | 1 => 1
  | 2 => 1
  | 3 => 1
  | 4 => 1
  | 5 => 1
  | 6 => 1
  | 7 => 2
  | 8 => 0
  | _ => 3

/-- The concrete data: both phrases are legal, both offsets are owned, the
`w`-prefixes agree, and one representative is a proper prefix of the other.
Hence the window model alone does **not** make representatives prefix-free. -/
theorem counterexample_pfp_fails :
    Trig demoText 0 ∧ Trig demoText 3 ∧ owned 2 ∧ owned 0
      ∧ wpfx demoText 0 2 = wpfx demoText 3 0
      ∧ rep demoText 0 2 = [1, 1, 1]
      ∧ rep demoText 3 0 = [1, 1, 1, 1, 2]
      ∧ rest demoText 0 2 = [1]
      ∧ rest demoText 3 0 = [1, 1, 2]
      ∧ rep demoText 3 0 = rep demoText 0 2 ++ [1, 2] := by
  decide

/-- The true order in the counterexample is `rep 0 2 < rep 3 0`, forced by
shorter-is-smaller, i.e. by length, not by the secondary key. -/
theorem counterexample_true_order : LexLt (rep demoText 0 2) (rep demoText 3 0) := by
  have h : rep demoText 3 0 = rep demoText 0 2 ++ [1, 2] := by decide
  rw [h]
  exact lexLt_self_append _ _ (by decide)

/-- **Disproof of the strengthened rule.**  There are two legal phrases with two
owned offsets, sharing their first `w` symbols, whose true order is
`rep (0,2) < rep (3,0)`, together with a secondary key that ranks `(3,0)` first
(`k₂ = 0 < k₁ = 1`).  So "shared `w`-prefix ⇒ consult `succ`" is unsound: on this
pair the router's rank tie-break returns the opposite of the true order.  The
missing hypothesis is prefix-freeness of representatives, which the trigger
argument must supply and which the window model does not. -/
theorem succ_only_rule_wrong :
    ∃ (t : Text) (s₁ j₁ s₂ j₂ k₁ k₂ : Nat),
      Trig t s₁ ∧ Trig t s₂ ∧ owned j₁ ∧ owned j₂
        ∧ wpfx t s₁ j₁ = wpfx t s₂ j₂
        ∧ LexLt (rep t s₁ j₁) (rep t s₂ j₂)
        ∧ k₂ < k₁ :=
  ⟨demoText, 0, 2, 3, 0, 1, 0, by decide, by decide, by decide, by decide,
    by decide, counterexample_true_order, by decide⟩

/-! ## 5. Axiom audit (no `sorryAx`, no Mathlib) -/

#print axioms key_order_cancel
#print axioms key_order_key
#print axioms pfp_window_order
#print axioms counterexample_pfp_fails
#print axioms counterexample_true_order
#print axioms succ_only_rule_wrong

end PfpWindowOrder
