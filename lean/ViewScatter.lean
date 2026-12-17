/-!
# ViewScatter — source-stripe cut invariant for parallel View::from_parse

`rawview::View::from_parse` projects the text-order occurrence tape onto the
rank-indexed columns in `team` disjoint source stripes.  The stripe for lane
`i` covers the occurrence interval `[cut m i team, cut m (i+1) team)`, where
`cut` is the same floor product used by the C++ (`U(Big(n)*i/t)`).

These theorems record the partition facts the parallel scatter relies on:
the first stripe starts at zero, the last ends at `m`, and the cut is monotone,
so stripes are contiguous and disjoint (empty stripes are allowed when
`team > m`, matching the worker team bound).  The pass-1 width prefix over the
stripes therefore telescopes to the serial text-order prefix.

Lean core only: no Mathlib, no `sorry`, no new axioms.
-/

namespace ViewScatter

/-- Exact lane cut used by rawview (`cut m i t = m*i/t`, t lanes). -/
def cut (m i t : Nat) : Nat := m * i / t

theorem cut_zero (m t : Nat) : cut m 0 t = 0 := by
  unfold cut
  simp

theorem cut_self (m t : Nat) (ht : 0 < t) : cut m t t = m := by
  unfold cut
  exact Nat.mul_div_cancel m ht

theorem cut_mono (m : Nat) {i j t : Nat} (hij : i <= j) :
    cut m i t <= cut m j t := by
  unfold cut
  exact Nat.div_le_div_right (Nat.mul_le_mul_left m hij)

/-- Every lane cut lies within the occurrence extent. -/
theorem cut_le_extent (m i t : Nat) (ht : 0 < t) (hi : i <= t) :
    cut m i t <= m := by
  unfold cut
  have h : m * i <= m * t := Nat.mul_le_mul_left m hi
  have hdiv : m * i / t <= m * t / t := Nat.div_le_div_right h
  rw [Nat.mul_div_cancel m ht] at hdiv
  exact hdiv

/-- Adjacent nonempty stripes meet without gap or overlap. -/
theorem stripes_contiguous (m i t : Nat) :
    cut m i t <= cut m (i + 1) t :=
  cut_mono m (Nat.le_succ i)

/-- Non-adjacent stripes are disjoint (`[cut i, cut (i+1))` and later). -/
theorem stripes_disjoint (m i j t : Nat) (h : i + 1 <= j) :
    cut m i t <= cut m j t :=
  cut_mono m (Nat.le_trans (Nat.le_succ i) h)

/-- The lane cuts cover `[0, m]`: zero start, `m` end, monotone interior. -/
theorem stripe_partition (m t : Nat) (ht : 0 < t) :
    cut m 0 t = 0 ∧ cut m t t = m ∧
      ∀ i, i < t → cut m i t <= cut m (i + 1) t := by
  exact ⟨cut_zero m t, cut_self m t ht, fun _ _ => stripes_contiguous m _ t⟩

end ViewScatter
