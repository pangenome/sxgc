import BandLocalCore

/-!
# BandLocalFold — W87 rank-ordered band-local fold invariant

W87 folds a rank-ordered occurrence stream directly into the active-band
local View/postings ring in bounded rank chunks.  For one active band let
`sel r` mean rank `r` is selected, `succ r` its text-order successor rank (`0`
for the last occurrence), and `pred s` the inverse text-order predecessor
(`0` when `s` is the first occurrence).  For a positive rank `x`, the local
rank-chunk rule is

  localNeed x := sel x ∨ sel (x+1) ∨ sel (pred x) ∨ sel (pred (x+1)).

`local_need_eq_closure` proves this equals the exact legacy rank closure
`base ∪ extra` from `BandLocalCore` whenever `pred`/`succ` are inverse on
positive ranks and rank `0` is not selected.  Hence the bounded chunk router
marks exactly the closure and retains no per-band closure vector, no O(k)
type mask and no O(m) per-band bitset.

Core Lean only: no Mathlib, no `sorry`, no new axioms.
-/


namespace BandLocalFold

open BandLocalCore

/-- W87 rank-ordered chunk need rule for one active band. -/
def localNeed (sel : Nat → Prop) (pred : Nat → Nat) (x : Nat) : Prop :=
  sel x ∨ sel (x + 1) ∨ sel (pred x) ∨ sel (pred (x + 1))

/-- Rank `0` is the absent/sentinel rank and is never selected. -/
def ValidSel (sel : Nat → Prop) : Prop := ¬ sel 0

/-- `pred` is a two-sided inverse of `succ` on positive ranks, with both maps
    sending the absent sentinel to `0`. -/
def ValidPredSucc (succ pred : Nat → Nat) : Prop :=
  pred 0 = 0 ∧ succ 0 = 0 ∧
  (∀ p, succ p > 0 → pred (succ p) = p) ∧
  (∀ s, pred s > 0 → succ (pred s) = s)

/-- The W87 rank-chunk local rule equals the legacy `base ∪ extra` closure for
    every positive rank. -/
theorem local_need_eq_closure (sel : Nat → Prop) (succ pred : Nat → Nat)
    (hs : ValidSel sel) (hp : ValidPredSucc succ pred) (x : Nat) (hx : x ≥ 1) :
    localNeed sel pred x ↔ closureNeed sel succ x := by
  rcases hp with ⟨hpred0, hsucc0, hpred, hsucc⟩
  constructor
  · intro h
    rcases h with hsel | hselnext | hpredsel | hprednext
    · exact Or.inl (Or.inl hsel)
    · exact Or.inl (Or.inr ⟨x + 1, hselnext, by omega, by omega⟩)
    · have hpos : pred x > 0 :=
        Nat.pos_of_ne_zero (fun hz => hs (hz ▸ hpredsel))
      have hsuccx : succ (pred x) = x := hsucc x hpos
      exact Or.inr (Or.inl ⟨pred x, hpredsel, hsuccx⟩)
    · have hpos : pred (x + 1) > 0 :=
        Nat.pos_of_ne_zero (fun hz => hs (hz ▸ hprednext))
      have hsuccx : succ (pred (x + 1)) = x + 1 := hsucc (x + 1) hpos
      exact Or.inr (Or.inr ⟨pred (x + 1), hprednext, by omega, by omega⟩)
  · intro h
    rcases h with hbase | hextra
    · rcases hbase with hsel | ⟨r, hrsel, hrgt, hxr⟩
      · exact Or.inl hsel
      · have hreq : r = x + 1 := by omega
        exact Or.inr (Or.inl (hreq ▸ hrsel))
    · rcases hextra with ⟨p, hpsel, hsuccp⟩ | ⟨p, hpsel, hsuccgt, hxr⟩
      · have hppos : pred (succ p) = p := hpred p (by omega)
        have hxeq : succ p = x := hsuccp
        have hpredsel : sel (pred x) := by rw [← hxeq, hppos]; exact hpsel
        exact Or.inr (Or.inr (Or.inl hpredsel))
      · have hppos : pred (succ p) = p := hpred p (by omega)
        have hxp1 : succ p = x + 1 := by omega
        have hpredsel : sel (pred (x + 1)) := by rw [← hxp1, hppos]; exact hpsel
        exact Or.inr (Or.inr (Or.inr hpredsel))

/-- The bounded rank chunk holds at most `span` events and one rank-major
    active-band mask (`span * 8` bytes for C <= 64). -/
def chunkBytes (span eventBytes : Nat) : Nat := span * eventBytes + span * 8

theorem chunk_bytes_monotone (span eventBytes : Nat) (_h : 0 < span) :
    span * 8 ≤ chunkBytes span eventBytes := by
  unfold chunkBytes
  exact Nat.le_add_left (span * 8) (span * eventBytes)

theorem chunk_credit_admits_iff {span eventBytes credit : Nat} :
    chunkBytes span eventBytes ≤ credit ↔
      span * eventBytes + span * 8 ≤ credit := Iff.rfl

theorem chunk_credit_refuses_over {span eventBytes credit : Nat}
    (hover : credit < chunkBytes span eventBytes) :
    ¬ (chunkBytes span eventBytes ≤ credit) := by
  omega

/-- The bounded active ring retains only `C <= 64` local View slots, each
    bounded by its declared per-band record count. -/
def ringRecords (bands perBand : Nat) : Nat := bands * perBand

theorem ring_records_monotone (bands lo hi : Nat) (h : lo ≤ hi) :
    ringRecords bands lo ≤ ringRecords bands hi := by
  unfold ringRecords
  exact Nat.mul_le_mul_left bands h

end BandLocalFold
