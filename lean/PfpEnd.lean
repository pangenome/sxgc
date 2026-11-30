/-
# `PfpEnd` — GAP #2: END as a virtual least symbol

`lift.cpp` breaks a terminal-window tie with `int(ue)-int(ve)`: a window that ends at the tape end
sorts *before* an equal-content window that continues.  `PfpLift.LiftHyp.ovl_eq` cannot hold
there — a terminal offset has no following phrase, hence no overlap and no rank — so the case was
excluded rather than modelled.

Here END is modelled as what it is: a virtual symbol smaller than every symbol, appended to every
tape, so the terminal case falls out of the same lexicographic order.  Symbols are `Nat`; END is
`0` and every real symbol is shifted up by one, so `PfpRangeDecomp.Lex` on shifted lists *is*
lexicographic order with END least (below every real symbol, and never confusable with one), and
the `Lex` toolkit is reused unchanged.  A row is terminal exactly when `rest = []` — its suffix
ends where its window ends — so no flag and no extra hypothesis says where the tape ends.

Contents

* §1 `END`, `shift`, and the finite agreement `lex_shift_end_iff`: the END model computes the same
  tape order `PfpLift` does;
* §2 the END-aware key `endWin` (window plus the symbol past it) and the suffix `endSuffix`;
* §3 `lex_endHead_iff` — the cancellation END makes available (the terminal case as an instance of
  the lexicographic order rather than a special case);
* §4 the new bundle `LiftEndHyp`, why it is *weaker* than `LiftHyp`, and **`end_window_then_rank`**
  — the restatement of `PfpLift.window_then_rank`;
* §4 `end_tie_by_rank` (the upper rank plugged back in where one exists) and
  `end_terminal_tie_first` (the code's `int(ue)-int(ve)` clause, with no rank at all);
* §6 axiom audit.
-/

import PfpLevels

namespace PfpEnd

open PfpLift PfpRangeDecomp

/-! ## 1. END as the least symbol, and the finite agreement -/

/-- The virtual END symbol: smaller than every real symbol. -/
abbrev END : Sym := 0

/-- Shift real symbols up by one, leaving `0` free for END. -/
def shift (l : List Sym) : List Sym := l.map (fun a => a + 1)

theorem shift_append (p q : List Sym) : shift (p ++ q) = shift p ++ shift q := List.map_append

theorem shift_injective {a b : List Sym} (h : shift a = shift b) : a = b := by
  induction a generalizing b with
  | nil =>
    cases b with
    | nil => rfl
    | cons c cs => exact absurd h (fun hh => nomatch hh)
  | cons x xs ih =>
    cases b with
    | nil => exact absurd h (fun hh => nomatch hh)
    | cons y ys =>
      have hc : (x + 1) :: shift xs = (y + 1) :: shift ys := h
      simp only [List.cons.injEq] at hc
      rw [ih hc.2, Nat.add_right_cancel_iff.mp hc.1]

/-- **The finite agreement.**  Shifting the real symbols and appending END to both sides leaves
every comparison unchanged: END is *virtual*, appended to the tape rather than inserted into the
alphabet.  The END model therefore *extends* `PfpLift`'s comparison instead of replacing it. -/
theorem lex_shift_end_iff : ∀ (p q : List Sym), Lex (shift p ++ [END]) (shift q ++ [END]) ↔ Lex p q
  | [], [] => by
    refine iff_of_false (fun h => lex_irrefl _ h) (fun h => h)
  | [], y :: ys => by
    refine iff_of_true ?_ (lex_nil_cons y ys)
    show Lex ([END] : List Sym) ((y + 1) :: (shift ys ++ [END]))
    exact lex_cons_cons.mpr (Or.inl (Nat.zero_lt_succ y))
  | x :: xs, [] => by
    refine iff_of_false ?_ (not_lex_cons_nil x xs)
    intro h
    have hh : Lex ((x + 1) :: (shift xs ++ [END])) (END :: ([] : List Sym)) := h
    rcases hh with h1 | ⟨h1, _⟩
    · exact absurd h1 (Nat.not_lt_zero (x + 1))
    · exact absurd h1 (Nat.succ_ne_zero x)
  | x :: xs, y :: ys => by
    have hl : Lex ((x + 1) :: (shift xs ++ [END])) ((y + 1) :: (shift ys ++ [END])) ↔
        (x < y ∨ (x = y ∧ Lex xs ys)) := by
      rw [lex_cons_cons, lex_shift_end_iff xs ys, Nat.add_lt_add_iff_right,
        Nat.add_right_cancel_iff]
    exact hl.trans lex_cons_cons.symm

/-! ## 2. The END-aware key and suffix -/

/-- The symbol past the end of a window sequence: END when the sequence ends the tape, the real
following symbol otherwise.  Always exactly one symbol. -/
def endHeadOf (l : List Sym) : List Sym := shift (l.take 1) ++ (if l = [] then [END] else [])

/-- What is left of the continuation after that symbol. -/
def endRestOf (l : List Sym) : List Sym := shift (l.drop 1) ++ (if l = [] then [] else [END])

theorem endHeadOf_nil : endHeadOf [] = [END] := rfl

theorem endHeadOf_cons (c : Sym) (cs : List Sym) : endHeadOf (c :: cs) = [c + 1] := rfl

theorem endRestOf_nil : endRestOf [] = [] := rfl

theorem endRestOf_cons (c : Sym) (cs : List Sym) : endRestOf (c :: cs) = shift cs ++ [END] := rfl

theorem endHeadOf_length (l : List Sym) : (endHeadOf l).length = 1 := by
  cases l with
  | nil => rw [endHeadOf_nil]; rfl
  | cons c cs => rw [endHeadOf_cons]; rfl

/-- The symbol past the row's window. -/
def endHead (r : Row) : List Sym := endHeadOf r.rest

/-- The rest of the row's continuation, after that symbol. -/
def endRest (r : Row) : List Sym := endRestOf r.rest

/-- The representative the END-aware lift compares: the window plus the symbol past it, which is
END exactly where the window ends the tape.  `Row.win` extended by the one symbol that makes the
terminal tie decidable — `int(ue)-int(ve)` in `lift.cpp`. -/
def endWin (r : Row) : List Sym := shift r.win ++ endHead r

/-- The lower suffix this row stands for, on a tape that ends with END.  Defined in the split
`key ++ untracked remainder` shape `Row.suffix = Row.win ++ Row.rest` has, so the END restatement
of `window_then_rank` needs no reassociation. -/
def endSuffix (r : Row) : List Sym := shift r.win ++ (endHead r ++ endRest r)

theorem endWin_eq (r : Row) : endWin r = shift r.win ++ endHead r := rfl

theorem endSuffix_eq (r : Row) : endSuffix r = shift r.win ++ (endHead r ++ endRest r) := rfl

theorem endWin_length (r : Row) : (endWin r).length = r.win.length + 1 := by
  rw [endWin_eq, List.length_append, endHead, endHeadOf_length, shift, List.length_map]

/-- The END-aware suffix is the row's suffix with its symbols shifted and END appended. -/
theorem endSuffix_alt (r : Row) : endSuffix r = shift r.suffix ++ [END] := by
  rw [endSuffix_eq, PfpLift.Row.suffix, shift_append, endHead, endRest]
  cases hr : r.rest with
  | nil =>
    simp only [endHeadOf_nil, endRestOf_nil, List.append_nil, shift, List.map_nil]
  | cons c cs =>
    rw [endHeadOf_cons, endRestOf_cons, List.cons_append, List.nil_append, List.append_assoc]
    rfl

/-- The END model computes the tape's own suffix order. -/
theorem endSuffix_iff_suffix (r₁ r₂ : Row) :
    Lex (endSuffix r₁) (endSuffix r₂) ↔ Lex r₁.suffix r₂.suffix := by
  rw [endSuffix_alt, endSuffix_alt]
  exact lex_shift_end_iff _ _

/-- Distinct windows give distinct END-aware keys: the key only adds one symbol past the window. -/
theorem endWin_inj_of_ne {r₁ r₂ : Row} (h : r₁.win ≠ r₂.win) : endWin r₁ ≠ endWin r₂ := by
  intro heq
  have hlen : r₁.win.length = r₂.win.length := by
    have := congrArg List.length heq
    rw [endWin_length, endWin_length] at this
    omega
  have h1 : List.take r₁.win.length (endWin r₁) = shift r₁.win := by
    rw [show r₁.win.length = (shift r₁.win).length from (List.length_map _).symm, endWin_eq,
      List.take_left]
  have h2 : List.take r₁.win.length (endWin r₂) = shift r₂.win := by
    rw [hlen, show r₂.win.length = (shift r₂.win).length from (List.length_map _).symm, endWin_eq,
      List.take_left]
  have hc := congrArg (List.take r₁.win.length) heq
  rw [h1, h2] at hc
  exact h (shift_injective hc)

/-- Prefix-freeness is unchanged by shifting the real symbols up. -/
theorem isPrefix_shift {p q : List Sym} (h : IsPrefix (shift p) (shift q)) : IsPrefix p q := by
  obtain ⟨r, hr⟩ := h
  have htake : List.take p.length q = p := by
    refine shift_injective ?_
    rw [show shift (List.take p.length q) = List.take p.length (shift q) from List.map_take,
      hr, show p.length = (shift p).length from (List.length_map _).symm,
      List.take_append_of_le_length (Nat.le_refl _), List.take_length]
  refine ⟨q.drop p.length, ?_⟩
  have hstep := List.take_append_drop p.length q
  rw [htake] at hstep
  exact hstep.symm

theorem prefixFree_shift {p q : List Sym} (h : PrefixFree p q) : PrefixFree (shift p) (shift q) :=
  ⟨fun hp => h.1 (isPrefix_shift hp), fun hq => h.2 (isPrefix_shift hq)⟩

/-! ## 3. Cancellation with END least -/

/-- **`lex_endHead_iff`.**  A window sequence compares by the symbol past its start and — only
on equal symbols — by what follows.  This is `Lex`'s own `lex_cons_cons` with END playing the role
of "the tape ends here": `endHeadOf` is END exactly where the sequence ends, so the terminal case
is not a special case of the lexicographic order but an instance of it. -/
theorem lex_endHead_iff (a b : List Sym) :
    Lex (endHeadOf a ++ endRestOf a) (endHeadOf b ++ endRestOf b) ↔
      Lex (endHeadOf a) (endHeadOf b) ∨ (endHeadOf a = endHeadOf b ∧ Lex a b) := by
  have hsuf : ∀ (c : Sym) (cs : List Sym),
      (endHeadOf (c :: cs) ++ endRestOf (c :: cs)) = ((c + 1) :: (shift cs ++ [END])) :=
    fun c cs => rfl
  have hsuf0 : (endHeadOf ([] : List Sym) ++ endRestOf []) = ([END] : List Sym) := rfl
  have hkey : ∀ (c : Sym) (cs : List Sym), endHeadOf (c :: cs) = ([c + 1] : List Sym) :=
    fun c cs => rfl
  have hkey0 : endHeadOf ([] : List Sym) = [END] := rfl
  cases a with
  | nil =>
    cases b with
    | nil =>
      refine iff_of_false (fun h => lex_irrefl _ h) (fun h => ?_)
      rcases h with h | ⟨_, h⟩
      · exact lex_irrefl _ h
      · exact h
    | cons y ys =>
      refine iff_of_true ?_ (Or.inl ?_)
      · rw [hsuf0, hsuf]
        exact lex_cons_cons.mpr (Or.inl (Nat.zero_lt_succ y))
      · rw [hkey0, hkey, show ([END] : List Sym) = END :: [] from rfl,
          show ([y + 1] : List Sym) = (y + 1) :: [] from rfl, lex_cons_cons]
        exact Or.inl (Nat.zero_lt_succ y)
  | cons x xs =>
    cases b with
    | nil =>
      refine iff_of_false ?_ (fun h => ?_)
      · rw [hsuf, hsuf0]
        intro h
        rcases h with h2 | ⟨h2, _⟩
        · exact absurd h2 (Nat.not_lt_zero (x + 1))
        · exact absurd h2 (Nat.succ_ne_zero x)
      · rcases h with h | ⟨h, _⟩
        · rw [hkey, hkey0, show ([x + 1] : List Sym) = (x + 1) :: [] from rfl,
            show ([END] : List Sym) = END :: [] from rfl] at h
          rcases h with h2 | ⟨h2, _⟩
          · exact absurd h2 (Nat.not_lt_zero (x + 1))
          · exact absurd h2 (Nat.succ_ne_zero x)
        · have hx : x + 1 = END := by
            rw [hkey, hkey0] at h
            simp at h
          exact absurd hx (Nat.succ_ne_zero x)
    | cons y ys =>
      rw [hsuf, hsuf, hkey, hkey]
      have hl : Lex ((x + 1) :: (shift xs ++ [END])) ((y + 1) :: (shift ys ++ [END])) ↔
          (x < y ∨ (x = y ∧ Lex xs ys)) := by
        rw [lex_cons_cons, lex_shift_end_iff xs ys, Nat.add_lt_add_iff_right,
          Nat.add_right_cancel_iff]
      have h1 : Lex ([x + 1] : List Sym) [y + 1] ↔ x < y := by
        rw [show ([x + 1] : List Sym) = (x + 1) :: [] from rfl,
          show ([y + 1] : List Sym) = (y + 1) :: [] from rfl, lex_cons_cons]
        constructor
        · rintro (h | ⟨_, h⟩)
          · exact Nat.add_lt_add_iff_right.mp h
          · exact absurd h (by decide)
        · intro h
          exact Or.inl (Nat.add_lt_add_iff_right.mpr h)
      have h2 : (([x + 1] : List Sym) = [y + 1]) ↔ x = y := by
        constructor
        · intro h; simpa using h
        · intro h; rw [h]
      have h3 : Lex (x :: xs) (y :: ys) ↔ (x < y ∨ (x = y ∧ Lex xs ys)) := lex_cons_cons
      have hstep : (Lex ([x + 1] : List Sym) [y + 1] ∨
            (([x + 1] : List Sym) = [y + 1] ∧ Lex (x :: xs) (y :: ys))) ↔
          (x < y ∨ (x = y ∧ Lex xs ys)) := by
        rw [h1, h2, h3]
        constructor
        · rintro (h | ⟨he, h'⟩)
          · exact Or.inl h
          · rcases h' with h2' | ⟨_, h3'⟩
            · exact Or.inl h2'
            · exact Or.inr ⟨he, h3'⟩
        · rintro (h | ⟨he, hr⟩)
          · exact Or.inl h
          · exact Or.inr ⟨he, Or.inr ⟨he, hr⟩⟩
      exact hl.trans hstep.symm

/-! ## 4. The END restatement of `window_then_rank` -/

/-- **The END-aware bundle.**  It replaces `LiftHyp.ovl_eq` — which cannot hold at the tape end —
and restricts `rank_lt` to the rows that *continue*: a terminal row has no following phrase, so it
has nothing to hand to the upper level, and END decides its ties instead.  Everything else is
`LiftHyp` unchanged, so `LiftEndHyp` is *weaker* than `LiftHyp`. -/
structure LiftEndHyp (rows : List Row) : Prop where
  /-- Distinct window contents are prefix-free (the PFP guarantee). -/
  prefixFree : ∀ r₁, r₁ ∈ rows → ∀ r₂, r₂ ∈ rows → r₁.win ≠ r₂.win → PrefixFree r₁.win r₂.win
  /-- The overlap belongs to the window, for the rows that have a following phrase. -/
  ovl_eq : ∀ r₁, r₁ ∈ rows → ∀ r₂, r₂ ∈ rows → r₁.win = r₂.win →
    r₁.rest ≠ [] → r₂.rest ≠ [] → r₁.ovl = r₂.ovl
  /-- The recursion hypothesis, on the rows that have a following phrase. -/
  rank_lt : ∀ r₁, r₁ ∈ rows → ∀ r₂, r₂ ∈ rows → r₁.rest ≠ [] → r₂.rest ≠ [] →
    (r₁.rank < r₂.rank ↔ Lex r₁.bnd r₂.bnd)

/-- **`end_window_then_rank` — the END restatement of `PfpLift.window_then_rank`.**

Comparing two owned offsets' END-terminated lower suffixes is exactly comparing their END-aware
keys, and only on *equal* keys comparing their continuations.  Two things changed against
`PfpLift`: the key contains the symbol past the window, so a terminal window and a continuing one
with the same content are never a tie; and the tie branch is reached only when both rows continue —
the only case in which a rank exists at all (`end_tie_by_rank`).

Where `PfpLift.window_then_rank` needed `LiftHyp.ovl_eq` for *every* equal-window pair and had to
exclude the terminal case, here equal windows are cancelled by `lex_cancel` and the remaining
comparison is `lex_endHead_iff`, whose END case is exactly `int(ue)-int(ve)`. -/
theorem end_window_then_rank {rows : List Row} (H : LiftEndHyp rows) {r₁ r₂ : Row}
    (h₁ : r₁ ∈ rows) (h₂ : r₂ ∈ rows) :
    Lex (endSuffix r₁) (endSuffix r₂) ↔
      Lex (endWin r₁) (endWin r₂) ∨ (endWin r₁ = endWin r₂ ∧ Lex r₁.rest r₂.rest) := by
  rw [show endSuffix r₁ = shift r₁.win ++ (endHead r₁ ++ endRest r₁) from rfl,
    show endSuffix r₂ = shift r₂.win ++ (endHead r₂ ++ endRest r₂) from rfl]
  by_cases hw : r₁.win = r₂.win
  · have hL : Lex (shift r₁.win ++ (endHead r₁ ++ endRest r₁))
        (shift r₂.win ++ (endHead r₂ ++ endRest r₂)) ↔
        Lex (endHead r₁ ++ endRest r₁) (endHead r₂ ++ endRest r₂) := by
      rw [← hw]
      exact lex_cancel _ _ _
    have hR : Lex (endWin r₁) (endWin r₂) ↔ Lex (endHead r₁) (endHead r₂) := by
      rw [show endWin r₁ = shift r₁.win ++ endHead r₁ from rfl,
        show endWin r₂ = shift r₂.win ++ endHead r₂ from rfl, ← hw]
      exact lex_cancel _ _ _
    have hReq : (endWin r₁ = endWin r₂) ↔ endHead r₁ = endHead r₂ := by
      rw [show endWin r₁ = shift r₁.win ++ endHead r₁ from rfl,
        show endWin r₂ = shift r₂.win ++ endHead r₂ from rfl, ← hw]
      exact ⟨fun h => List.append_cancel_left h, fun h => by rw [h]⟩
    rw [hL, hR, hReq, show endHead r₁ = endHeadOf r₁.rest from rfl,
      show endHead r₂ = endHeadOf r₂.rest from rfl,
      show endRest r₁ = endRestOf r₁.rest from rfl,
      show endRest r₂ = endRestOf r₂.rest from rfl, lex_endHead_iff r₁.rest r₂.rest]
  · have hpf : PrefixFree (shift r₁.win) (shift r₂.win) :=
      prefixFree_shift (H.prefixFree r₁ h₁ r₂ h₂ hw)
    have hL : Lex (shift r₁.win ++ (endHead r₁ ++ endRest r₁))
        (shift r₂.win ++ (endHead r₂ ++ endRest r₂)) ↔ Lex (shift r₁.win) (shift r₂.win) :=
      lex_append_iff_of_prefixFree _ _ _ _ hpf
    have hR : Lex (endWin r₁) (endWin r₂) ↔ Lex (shift r₁.win) (shift r₂.win) := by
      rw [show endWin r₁ = shift r₁.win ++ endHead r₁ from rfl,
        show endWin r₂ = shift r₂.win ++ endHead r₂ from rfl]
      exact lex_append_iff_of_prefixFree _ _ _ _ hpf
    have hne : endWin r₁ ≠ endWin r₂ := endWin_inj_of_ne hw
    rw [hL, hR]
    exact ⟨fun h => Or.inl h, fun h => h.elim id (fun hh => absurd hh.1 hne)⟩

/-- **The rank, plugged back in.**  When both rows continue and their windows agree, comparing the
continuations is comparing the two boundary suffixes with the shared overlap cancelled — exactly
the upper tape's rank comparison.  So the END restatement keeps the whole content of
`window_then_rank` on the rows where a rank exists. -/
theorem end_tie_by_rank {rows : List Row} (H : LiftEndHyp rows) {r₁ r₂ : Row}
    (h₁ : r₁ ∈ rows) (h₂ : r₂ ∈ rows) (hw : r₁.win = r₂.win)
    (hn₁ : r₁.rest ≠ []) (hn₂ : r₂.rest ≠ []) :
    Lex r₁.rest r₂.rest ↔ r₁.rank < r₂.rank := by
  have hovl := H.ovl_eq r₁ h₁ r₂ h₂ hw hn₁ hn₂
  have hcancel : Lex (r₁.ovl ++ r₁.rest) (r₂.ovl ++ r₂.rest) ↔ Lex r₁.rest r₂.rest := by
    rw [hovl, lex_cancel]
  rw [← hcancel]
  exact (H.rank_lt r₁ h₁ r₂ h₂ hn₁ hn₂).symm

/-- **The END tie, as `lift.cpp` computes it (`int(ue)-int(ve)`).**  Two owned offsets with the
same window content, one ending the tape and one continuing: the terminal one sorts **first**, and
the verdict comes from END being least — no rank, no overlap, no extra hypothesis.  This is
precisely the case `LiftHyp.ovl_eq` had to exclude, and `¬ Lex r₁.win r₂.win` records that the
window comparison alone cannot decide it.  Note what the statement does *not* take: no hypothesis
from `LiftEndHyp`, no rank, no overlap — END alone settles the terminal tie. -/
theorem end_terminal_tie_first {r₁ r₂ : Row}
    (hwin : r₁.win = r₂.win) (hterm : r₁.rest = []) (hcont : r₂.rest ≠ []) :
    Lex (endSuffix r₁) (endSuffix r₂) ∧ Lex (endWin r₁) (endWin r₂) ∧ ¬ Lex r₁.win r₂.win := by
  obtain ⟨c, cs, hcs⟩ : ∃ c cs, r₂.rest = c :: cs := by
    cases hr : r₂.rest with
    | nil => exact absurd hr hcont
    | cons c cs => exact ⟨c, cs, rfl⟩
  have hS : Lex (endSuffix r₁) (endSuffix r₂) := by
    rw [endSuffix_eq r₁, endSuffix_eq r₂, ← hwin, lex_cancel, endHead, endHead, endRest, endRest,
      hterm, hcs, endHeadOf_nil, endHeadOf_cons, endRestOf_nil, endRestOf_cons,
      List.append_nil]
    exact lex_cons_cons.mpr (Or.inl (Nat.zero_lt_succ c))
  have hK : Lex (endWin r₁) (endWin r₂) := by
    rw [endWin_eq r₁, endWin_eq r₂, ← hwin, lex_cancel, endHead, endHead, hterm, hcs,
      endHeadOf_nil, endHeadOf_cons]
    exact lex_cons_cons.mpr (Or.inl (Nat.zero_lt_succ c))
  refine ⟨hS, hK, ?_⟩
  intro hlex
  rw [hwin] at hlex
  exact lex_irrefl _ hlex

/-! ## 5. `LiftEndHyp` is weaker than `LiftHyp`

`LiftEndHyp` is `LiftHyp` with two changes, both of them *removals*: `ovl_eq` and `rank_lt` are
demanded only for rows that continue.  That is exactly what END makes unnecessary — a terminal row
has no following phrase, so there is no overlap to agree on and no rank to consult; its place in
the order is settled by END.  So `LiftEndHyp rows` is *weaker* than `LiftHyp rows`: every parse
that satisfies `LiftHyp` satisfies `LiftEndHyp`, and the terminal rows that `LiftHyp` could not
describe at all are now covered. -/

/-- Every parse the old bundle describes is described by the new one. -/
theorem liftEndHyp_of_liftHyp {rows : List Row} (H : LiftHyp rows) : LiftEndHyp rows where
  prefixFree := H.prefixFree
  ovl_eq := fun r₁ h₁ r₂ h₂ hw _ _ => H.ovl_eq r₁ h₁ r₂ h₂ hw
  rank_lt := fun r₁ h₁ r₂ h₂ _ _ => H.rank_lt r₁ h₁ r₂ h₂

/-! ## 6. Axiom audit (no `sorryAx`, no Mathlib) -/

#print axioms PfpEnd.end_window_then_rank
#print axioms PfpEnd.end_tie_by_rank
#print axioms PfpEnd.end_terminal_tie_first
#print axioms PfpEnd.endSuffix_iff_suffix
#print axioms PfpEnd.liftEndHyp_of_liftHyp

end PfpEnd
