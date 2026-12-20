/-
# TokenPfpOrder — core token-ID PFP invariants for W95

Self-contained core/`Init` Lean (no Mathlib, no `sorry`, no new axioms).

Contents:
* §1 numeric token/SEP/TERM boundary facts;
* §2 lexicographic order on token lists (numeric order, shorter-is-smaller on
  proper prefixes) and the shared-prefix cancellation identity used by token
  PFP phrase/owned-offset ordering;
* §3 the exact-phrase successor-rank tie rule (`succ` is consulted only on
  exact representative equality);
* §4 fixed-width trigger prefix-freeness: all W-token trigger patterns have
  the same length, so none is a proper prefix of another.
-/

namespace TokenPfp

abbrev SEP : Nat := 100278
abbrev TERM : Nat := 100279

/-- Content tokens are the non-virtual token IDs before SEP. -/
def Content (x : Nat) : Prop := x < SEP

theorem content_lt_sep (x : Nat) (h : Content x) : x < SEP := h

theorem sep_ne_term : SEP ≠ TERM := by decide

theorem not_content_sep : ¬ Content SEP := by
  intro h
  exact Nat.lt_irrefl SEP h

theorem not_content_term : ¬ Content TERM := by
  unfold Content
  decide

/-- Lexicographic order on token lists: numeric token order, shorter-is-smaller
on proper prefixes. -/
inductive LexLt : List Nat → List Nat → Prop
  | nil_cons (b : Nat) (bs : List Nat) : LexLt [] (b :: bs)
  | head (a b : Nat) (as bs : List Nat) (h : a < b) : LexLt (a :: as) (b :: bs)
  | tail (a : Nat) (as bs : List Nat) (h : LexLt as bs) : LexLt (a :: as) (a :: bs)

theorem lexLt_cons_iff (a : Nat) (as bs : List Nat) :
    LexLt (a :: as) (a :: bs) ↔ LexLt as bs := by
  constructor
  · intro h
    cases h with
    | tail _ _ _ h => exact h
    | head _ _ _ _ hlt => exact absurd hlt (Nat.lt_irrefl a)
  · intro h
    exact LexLt.tail a as bs h

/-- Shared token prefixes cancel in token-phrase/owned-offset comparison. -/
theorem key_order_cancel : ∀ (pfx r₁ r₂ : List Nat),
    LexLt (pfx ++ r₁) (pfx ++ r₂) ↔ LexLt r₁ r₂
  | [], _, _ => Iff.rfl
  | b :: pfx, r₁, r₂ => by
      have ih := key_order_cancel pfx r₁ r₂
      exact (lexLt_cons_iff b (pfx ++ r₁) (pfx ++ r₂)).trans ih

theorem key_eq_cancel (pfx r₁ r₂ : List Nat) :
    (pfx ++ r₁ = pfx ++ r₂) ↔ r₁ = r₂ := by
  constructor
  · intro h
    exact List.append_cancel_left h
  · intro h
    exact congrArg (fun z => pfx ++ z) h

/-- Token-PFP ordering key: compare finite phrase representatives by LexLt
(shorter-is-smaller on prefixes); consult the successor parse rank `succ`
only on exact representative equality. -/
theorem token_pfp_order_key (pfx r₁ r₂ : List Nat) (k₁ k₂ : Nat)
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

/-- A list `w` is a prefix of `v` if `v = w ++ suffix`. -/
def Prefix (w v : List Nat) : Prop := ∃ suffix, v = w ++ suffix

/-- Fixed-width trigger patterns are prefix-free: no W-token trigger word is a
proper prefix of another W-token trigger word. -/
theorem fixed_width_trigger_prefix_free (W : Nat) (T : List (List Nat))
    (hlen : ∀ t ∈ T, t.length = W) :
    ∀ x ∈ T, ∀ y ∈ T, Prefix x y → x = y := by
  intro x hx y hy hpre
  rcases hpre with ⟨suffix, rfl⟩
  have hxlen : x.length = W := hlen x hx
  have hylen : (x ++ suffix).length = W := hlen (x ++ suffix) hy
  have hsum : x.length + suffix.length = W := by
    simpa [List.length_append] using hylen
  have hsuf : suffix.length = 0 := by omega
  have hnil : suffix = [] := by
    cases suffix with
    | nil => rfl
    | cons z zs => simp at hsuf
  rw [hnil, List.append_nil]

/-- A concrete W=8 token trigger witness (the existing FNV-1a mod-31 rule is a
fixed-width predicate over 8 whole token IDs; this records the fixture word). -/
theorem fixture_trigger_word_width :
    ([1, 4, 0, 0, 0, 0, 0, 0] : List Nat).length = 8 := by decide

#print axioms key_order_cancel
#print axioms token_pfp_order_key
#print axioms fixed_width_trigger_prefix_free

end TokenPfp
