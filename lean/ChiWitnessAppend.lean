/-!
# ChiWitnessAppend — exact raw occurrence preservation for sealed fragment append

A compressed chi phase-1 fragment is duplicate-free (the immutable chunk index
stores only aggregate per-chunk raw counts and a sorted-raw checksum, not
per-value multiplicities).  Appending a bounded witness stream therefore adds
each sealed value once and every extra occurrence individually.

`merge_count` proves the exact raw multiplicity of every value in the merged
stream: one occurrence when the value is in the duplicate-free sealed sequence,
plus the occurrence count in the extra stream.  `merge_raw_length` proves the
merged raw count is the additive sum, and `merge_mem_iff` proves the merged
unique set is the union of the two position sets.

Lean core only: no Mathlib, no `sorry`, no new axioms.
-/

namespace ChiWitnessAppend

/-- A duplicate-free sealed sequence contributes at most one raw occurrence. -/
theorem count_le_one_of_nodup {v : Nat} {xs : List Nat} (h : xs.Nodup) :
    xs.count v ≤ 1 := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
      rw [List.nodup_cons] at h
      have hx := h.1
      have hxs := h.2
      have ih' := ih hxs
      rw [List.count_cons]
      by_cases hxv : x = v
      · subst hxv
        have h0 : xs.count x = 0 := List.count_eq_zero_of_not_mem (by simpa using hx)
        simp [h0]
      · have hbeq : (x == v) = false := by simp [hxv]
        simp [hbeq]
        exact ih'

/-- A duplicate-free sealed sequence's raw count of a value is its indicator. -/
theorem count_eq_indicator_of_nodup {v : Nat} {xs : List Nat} (h : xs.Nodup) :
    xs.count v = if v ∈ xs then 1 else 0 := by
  by_cases hm : v ∈ xs
  · have hpos : 0 < xs.count v := List.count_pos_iff.2 hm
    have hle : xs.count v ≤ 1 := count_le_one_of_nodup h
    have hrhs : (if v ∈ xs then 1 else 0) = 1 := by simp [hm]
    rw [hrhs]
    omega
  · have h0 : xs.count v = 0 := List.count_eq_zero_of_not_mem hm
    simp [hm, h0]

/-- Exact raw multiplicity in the merged stream of a duplicate-free sealed
    fragment and an arbitrary extra witness stream. -/
theorem merge_count (v : Nat) (sealed extras : List Nat) (h : sealed.Nodup) :
    List.count v (sealed ++ extras) = (if v ∈ sealed then 1 else 0) + List.count v extras := by
  rw [List.count_append, count_eq_indicator_of_nodup h]

/-- Merged raw count is the additive sum of sealed and extra raw counts. -/
theorem merge_raw_length (sealed extras : List Nat) :
    (sealed ++ extras).length = sealed.length + extras.length := by
  simp

/-- Merged membership is the union of the sealed and extra position sets. -/
theorem merge_mem_iff (v : Nat) (sealed extras : List Nat) :
    v ∈ sealed ++ extras ↔ v ∈ sealed ∨ v ∈ extras := by
  simp

end ChiWitnessAppend
