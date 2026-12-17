/-!
# ChiWitnessMerge — bounded position-window projection for the chunk union merge

A chunk-native merge cursor decodes only the chunks intersecting a query
position window `[lo, hi)` and yields the fragment values inside that window.
This file proves the core projection invariants: filtering a strictly
increasing chunk sequence to a window preserves strict monotonicity and
membership bounds, never grows the sequence, and disjoint position windows
cannot share a value.

Lean core only: no Mathlib, no `sorry`, no new axioms.
-/

namespace ChiWitnessMerge

/-- A position value is inside the half-open window `[lo, hi)`. -/
def InWindow (lo hi x : Nat) : Prop := lo ≤ x ∧ x < hi

/-- Values of a sorted chunk sequence that fall inside `[lo, hi)`, in order. -/
def window (lo hi : Nat) (xs : List Nat) : List Nat :=
  xs.filter (fun x => decide (lo ≤ x ∧ x < hi))

theorem mem_window_iff {lo hi x : Nat} {xs : List Nat} :
    x ∈ window lo hi xs ↔ x ∈ xs ∧ InWindow lo hi x := by
  simp [window, InWindow]

/-- Window projection preserves the strict order of the chunk sequence. -/
theorem window_pairwise_lt {lo hi : Nat} {xs : List Nat}
    (h : xs.Pairwise (· < ·)) : (window lo hi xs).Pairwise (· < ·) := by
  exact List.Pairwise.filter (fun x => decide (lo ≤ x ∧ x < hi)) h

/-- A window cursor never emits more values than the chunk sequence holds. -/
theorem window_length_le {lo hi : Nat} {xs : List Nat} :
    (window lo hi xs).length ≤ xs.length := by
  exact List.length_filter_le (fun x => decide (lo ≤ x ∧ x < hi)) xs

/-- A value emitted by the cursor lies inside the requested window. -/
theorem window_mem_bounds {lo hi x : Nat} {xs : List Nat}
    (h : x ∈ window lo hi xs) : lo ≤ x ∧ x < hi :=
  ((mem_window_iff.mp h).2)

/-- Disjoint position windows `[a,b)` and `[c,d)` with `b ≤ c` share no value. -/
theorem window_disjoint {a b c d x : Nat} (hbc : b ≤ c) :
    ¬ (InWindow a b x ∧ InWindow c d x) := by
  intro h
  unfold InWindow at h
  omega

end ChiWitnessMerge
