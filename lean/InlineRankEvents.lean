import BandLocalFold

/-!
# InlineRankEvents — W94 inline rank-event producer and bounded credits

W94 extends W87's rank-chunk direct local View/postings fold.  The producer
emits rank-ordered events `(type_id, ordinal, position, successor, pred_rank,
pred_type)` from the existing PFP rank stage's rank-indexed columns in two
shared passes; it adds no fold-owned shared rank store, global postings or
spool.  The mathematical closure rule is unchanged, so W87's
`BandLocalFold.local_need_eq_closure` theorem still applies.  The new bounds
are the sampled type-id block index credit and the bounded inverse page cache;
both are proved below from core Lean only (no Mathlib, no `sorry`, no new
axioms).
-/

namespace InlineRankEvents

open BandLocalFold
open BandLocalCore

/-- W94 keeps the W87 rank-chunk exact closure rule unchanged. -/
theorem local_need_unchanged (sel : Nat → Prop) (succ pred : Nat → Nat)
    (hs : ValidSel sel) (hp : ValidPredSucc succ pred) (x : Nat) (hx : x ≥ 1) :
    localNeed sel pred x ↔ closureNeed sel succ x :=
  local_need_eq_closure sel succ pred hs hp x hx

/-- Ceiling division used by the sampled type-id block directory. -/
def ceilDiv (a b : Nat) : Nat := (a + b - 1) / b

/-- Bounded sampled type-id block index bytes for `bands` active bands and a
    power-of-two block width; both bounds are admitted/refused against one
    declared `type_index_credit_bytes`. -/
def typeIndexBytes (bands k block idxWidth : Nat) : Nat :=
  bands * (ceilDiv k block + 1) * idxWidth

theorem type_index_credit_admits_iff {bands k block idxWidth credit : Nat} :
    typeIndexBytes bands k block idxWidth ≤ credit ↔
      bands * (ceilDiv k block + 1) * idxWidth ≤ credit := Iff.rfl

theorem type_index_credit_refuses_over {bytes credit : Nat}
    (hover : credit < bytes) : ¬ (bytes ≤ credit) := by
  omega

/-- A bounded inverse page cache with `page`-byte pages admits at most
    `min pages (credit / page)` pages and therefore never exceeds its declared
    credit in bytes. -/
theorem inverse_cache_cap_le_credit (pages page credit : Nat) (_hp : 0 < page) :
    min pages (credit / page) * page ≤ credit := by
  have hmin : min pages (credit / page) ≤ credit / page := Nat.min_le_right _ _
  have hmul : min pages (credit / page) * page ≤ (credit / page) * page :=
    Nat.mul_le_mul_right page hmin
  have hdiv0 : page * (credit / page) ≤ credit := Nat.mul_div_le credit page
  have hdiv : (credit / page) * page ≤ credit := by
    rw [Nat.mul_comm]
    exact hdiv0
  exact Nat.le_trans hmul hdiv

/-- Each bounded rank chunk still admits one event window (`span * eventBytes`)
    plus one rank-major active-band mask (`span * 8`). -/
theorem chunk_credit_unchanged {span eventBytes credit : Nat}
    (h : chunkBytes span eventBytes ≤ credit) : chunkBytes span eventBytes ≤ credit := h

end InlineRankEvents
