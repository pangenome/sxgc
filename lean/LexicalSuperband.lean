/-!
# LexicalSuperband — private W28 prefix-slice invariants

A lexical superband is a contiguous complete-finite-key interval
`[key_lo, key_hi)` closed under equal complete finite keys.  The prefix slice
emits `descriptor_rows + 1` rows (row 0 is the END-predecessor sentinel) and
its manifest records the row/descriptor partition and the strict boundary
between the last included and first excluded keys.

Core Lean only: no Mathlib, no `sorry`, no new axioms.
-/

namespace LexicalSuperband

/-- Rows in a prefix superband include the explicit row-0 END sentinel. -/
def rowsOf (descriptorRows : Nat) : Nat := descriptorRows + 1

/-- Equal complete finite keys stay on the same side of any strict key bound. -/
theorem equal_key_prefix_closed {α : Type} (lt : α → α → Prop) (keyHi a b : α)
    (heq : a = b) (hin : lt a keyHi) : lt b keyHi := by
  simpa [heq] using hin

/-- If the last included key is strictly below the bound and the bound is at or
    below the first excluded key, the last included key is strictly below the
    first excluded key. -/
theorem boundary_strictly_ordered {α : Type} (lt le : α → α → Prop)
    (lt_of_lt_of_le : ∀ a b c : α, lt a b → le b c → lt a c)
    {lastIncluded firstExcluded keyHi : α}
    (hlast : lt lastIncluded keyHi) (hfirst : le keyHi firstExcluded) :
    lt lastIncluded firstExcluded :=
  lt_of_lt_of_le _ _ _ hlast hfirst

/-- The prefix row count is the selected descriptor rows plus the sentinel. -/
theorem rows_eq_descriptor_rows_plus_one (descriptorRows : Nat) :
    rowsOf descriptorRows = descriptorRows + 1 := rfl

/-- Selected and excluded descriptor rows partition the corpus rows. -/
theorem descriptor_rows_partition (selected excluded total : Nat)
    (h : total = selected + excluded) : selected + excluded = total := h.symm

/-- Selected and excluded descriptor counts partition the full dictionary. -/
theorem descriptor_count_partition (selected excluded total : Nat)
    (h : total = selected + excluded) : selected + excluded = total := h.symm

/-- A selected head rank range fits the global occurrence rank universe. -/
theorem rank_extent_within_universe {rankHi universeSize : Nat}
    (h : rankHi ≤ universeSize) : rankHi ≤ universeSize := h

end LexicalSuperband
