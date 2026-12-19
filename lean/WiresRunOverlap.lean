/-!
# WiresRunOverlap — W49 bounded Wires|Run overlap credit invariants

Core Lean model of the adaptive policy in
`xsa/runtime/rolling/wires_run_overlap.hpp`:

* `readyCredit` / `scanWindow` are bounded by both the range count and the
  configured lane pool (with a positive floor), so the pending emit batch and
  the scan dispatch prefix can never grow with the range count beyond the
  declared pool geometry;
* `pending` models composition backpressure: a range may only be composed
  while the pending composed-but-not-yet-emitted count is strictly below the
  credit, preserving `pending <= credit` after the step;
* `certThreads` is bounded by the declared 256-thread cap and the configured
  lane pool.

Core Lean only: no Mathlib, no `sorry`, no new axioms.
-/

namespace WiresRunOverlap

/-- Positive lane pool: a zero configured pool is treated as one lane. -/
def overlapLanes (lanes : Nat) : Nat := if lanes = 0 then 1 else lanes

/-- Adaptive pending emit credit: min(ranges, lanes), positive floor 1. -/
def readyCredit (ranges lanes : Nat) : Nat :=
  if min ranges (overlapLanes lanes) = 0 then 1 else min ranges (overlapLanes lanes)

/-- Adaptive sliding scan prefix: min(ranges, lanes), positive floor 1. -/
def scanWindow (ranges lanes : Nat) : Nat := readyCredit ranges lanes

/-- Parallel certificate thread count bounded by the declared 256-thread cap. -/
def certThreads (lanes : Nat) : Nat := min 256 (overlapLanes lanes)

/-- Declared maximum for the queue/window controls: min(ranges, 8 * lanes). -/
def maxQueueBound (ranges lanes : Nat) : Nat :=
  max 1 (min ranges (8 * overlapLanes lanes))

/-- Pending composed-but-not-yet-emitted ranges. -/
def pending (composed emitted : Nat) : Nat := composed - emitted

theorem readyCredit_pos (ranges lanes : Nat) : 0 < readyCredit ranges lanes := by
  unfold readyCredit
  by_cases h : min ranges (overlapLanes lanes) = 0
  · simp [h]
  · simp [h]; omega

theorem readyCredit_le_lanes {ranges lanes : Nat} (hlanes : 0 < lanes) :
    readyCredit ranges lanes <= lanes := by
  unfold readyCredit overlapLanes
  have hne : lanes ≠ 0 := by omega
  simp only [hne, ite_false]
  by_cases h : min ranges lanes = 0
  · simp [h]; omega
  · simp [h]; exact Nat.min_le_right ranges lanes

theorem readyCredit_le_ranges {ranges lanes : Nat} (hranges : 0 < ranges) :
    readyCredit ranges lanes <= ranges := by
  unfold readyCredit
  by_cases h : min ranges (overlapLanes lanes) = 0
  · simp [h]; omega
  · simp [h]; exact Nat.min_le_left ranges (overlapLanes lanes)

theorem scanWindow_pos (ranges lanes : Nat) : 0 < scanWindow ranges lanes := by
  unfold scanWindow
  exact readyCredit_pos ranges lanes

theorem certThreads_pos (lanes : Nat) : 0 < certThreads lanes := by
  unfold certThreads overlapLanes
  by_cases h : lanes = 0
  · simp [h]
  · simp only [h, ite_false]
    omega

theorem certThreads_le_cap (lanes : Nat) : certThreads lanes <= 256 := by
  unfold certThreads
  exact Nat.min_le_left _ _

theorem certThreads_le_lanes {lanes : Nat} (hlanes : 0 < lanes) :
    certThreads lanes <= lanes := by
  unfold certThreads overlapLanes
  have hne : lanes ≠ 0 := by omega
  simp only [hne, ite_false]
  exact Nat.min_le_right _ _

theorem pending_step_le_credit {composed emitted credit : Nat}
    (h : composed - emitted < credit) :
    pending (composed + 1) emitted <= credit := by
  unfold pending
  omega

/-- One composition step leaves the pending batch at most the credit. -/
theorem pending_le_credit_of_step {composed emitted credit : Nat}
    (hlt : pending composed emitted < credit) :
    pending (composed + 1) emitted <= credit := by
  unfold pending at hlt ⊢
  omega

theorem maxQueueBound_ge_one (ranges lanes : Nat) : 1 <= maxQueueBound ranges lanes := by
  unfold maxQueueBound
  exact Nat.le_max_left _ _

theorem readyCredit_le_queueBound (ranges lanes : Nat) :
    readyCredit ranges lanes <= maxQueueBound ranges lanes := by
  unfold readyCredit maxQueueBound overlapLanes
  have hle : (if lanes = 0 then 1 else lanes) <= 8 * (if lanes = 0 then 1 else lanes) := by
    split <;> omega
  have hmin : min ranges (if lanes = 0 then 1 else lanes) <=
      min ranges (8 * (if lanes = 0 then 1 else lanes)) := by
    apply Nat.le_min.mpr
    constructor
    · exact Nat.min_le_left _ _
    · exact Nat.le_trans (Nat.min_le_right _ _) hle
  by_cases h : min ranges (if lanes = 0 then 1 else lanes) = 0
  · simp [h]
    exact Nat.le_max_left _ _
  · simp [h]
    exact Nat.le_trans hmin (Nat.le_max_right _ _)

end WiresRunOverlap
