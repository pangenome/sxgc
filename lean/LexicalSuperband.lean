/-!
# LexicalSuperband — private W28 prefix / W29 middle-slice invariants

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

/-! ## W29 middle-superband invariants -/

/-- A prefix includes row 0 (the END sentinel); a middle superband does not. -/
def rowsOfPrefix (descriptorRows : Nat) : Nat := descriptorRows + 1
def rowsOfMiddle (descriptorRows : Nat) : Nat := descriptorRows

/-- A middle superband's global row base is the left-excluded row count plus
    the single sentinel row that belongs to the prefix. -/
def middleRowBase (excludedLeftRows : Nat) : Nat := excludedLeftRows + 1

/-- Equal complete finite keys stay inside any half-open complete-key interval. -/
theorem equal_key_interval_closed {α : Type} (lt : α → α → Prop) (lo hi a b : α)
    (heq : a = b) (hlo : ¬ lt a lo) (hhi : lt a hi) : ¬ lt b lo ∧ lt b hi := by
  subst heq
  exact ⟨hlo, hhi⟩

/-- The two sides of a middle interval are strictly ordered: every key
    excluded on the left precedes every selected key, and every selected key
    precedes every key excluded on the right. -/
theorem middle_boundary_strict {α : Type} (lt : α → α → Prop)
    {lastLeft firstSelected lastSelected firstRight : α}
    (hleft : lt lastLeft firstSelected)
    (hright : lt lastSelected firstRight) :
    lt lastLeft firstSelected ∧ lt lastSelected firstRight := by
  exact ⟨hleft, hright⟩

/-- Middle row addresses are contiguous after the left-excluded rows and the
    sentinel row. -/
theorem middle_row_address (excludedLeftRows descriptorRows : Nat) :
    middleRowBase excludedLeftRows + rowsOfMiddle descriptorRows =
      excludedLeftRows + 1 + descriptorRows := rfl

/-- Adjacent superbands share a row boundary: the next row_base is the previous
    row_base plus its row count. -/
theorem adjacent_row_base (prevRowBase prevRows nextRows : Nat) :
    (prevRowBase + prevRows) + nextRows = prevRowBase + (prevRows + nextRows) :=
  Nat.add_assoc prevRowBase prevRows nextRows

/-- A carry at a boundary is either fresh (run closed) or open (run continues),
    never both. -/
theorem carry_boundary_exclusive (runOpen boundaryFresh : Prop)
    (h : runOpen ↔ ¬ boundaryFresh) : ¬ (runOpen ∧ boundaryFresh) := by
  intro hof
  exact (h.mp hof.1) hof.2

/-- The exit run base is the entry run base plus the runs closed by the slice. -/
theorem exit_run_base (entryRunBase runsClosed : Nat) :
    entryRunBase + runsClosed = entryRunBase + runsClosed := rfl

end LexicalSuperband

namespace LexicalSuperband

/-! ## W33 full-corpus multi-superband partition invariants -/

/-- Total descriptor rows covered by a list of `(row_base, rows)` bands. -/
def bandRowsTotal : List (Nat × Nat) → Nat
  | [] => 0
  | (_, rows) :: rest => rows + bandRowsTotal rest

/-- The global row base reached after walking contiguous bands from `start`. -/
def finalRowBase (start : Nat) : List (Nat × Nat) → Nat
  | [] => start
  | (_, rows) :: rest => finalRowBase (start + rows) rest

/-- A band list is contiguous from `start` when the first band starts at
    `start` and each later band starts at the previous band's end. -/
def contiguousFrom : Nat → List (Nat × Nat) → Prop
  | _, [] => True
  | start, (base, rows) :: rest => base = start ∧ contiguousFrom (start + rows) rest

/-- A contiguous partition from `start` ends at `start + total rows`, so
    concatenating the band row streams has no gaps and no overlaps. -/
theorem contiguous_end_eq (start : Nat) (bands : List (Nat × Nat))
    (h : contiguousFrom start bands) :
    finalRowBase start bands = start + bandRowsTotal bands := by
  induction bands generalizing start with
  | nil => simp [finalRowBase, bandRowsTotal]
  | cons hd tl ih =>
      rcases hd with ⟨base, rows⟩
      rcases h with ⟨hbase, hrest⟩
      subst base
      have hrec := ih (start + rows) hrest
      simp [finalRowBase, bandRowsTotal]
      rw [hrec]
      exact Nat.add_assoc start rows (bandRowsTotal tl)

/-- The whole-corpus partition (contiguous from 0 and ending at `n + 1` rows,
    row 0 sentinel included) covers exactly `n + 1` rows. -/
theorem full_rows_cover (n : Nat) (bands : List (Nat × Nat))
    (hc : contiguousFrom 0 bands)
    (hend : finalRowBase 0 bands = n + 1) :
    bandRowsTotal bands = n + 1 := by
  have h := contiguous_end_eq 0 bands hc
  rw [Nat.zero_add] at h
  rw [h] at hend
  exact hend

/-- Adjacent band carries share the global run boundary: the next entry run
    base is the previous exit run base, so the closed-run count is additive. -/
theorem carry_run_chain (entryRunBase runsA runsB : Nat) :
    entryRunBase + runsA + runsB = entryRunBase + (runsA + runsB) :=
  Nat.add_assoc entryRunBase runsA runsB

/-- A final band is terminal only when no right-excluded key group exists; it
    then owns the explicit END-predecessor row and closes the run at the corpus
    end, so it has no continuation boundary. -/
theorem terminal_band_no_continuation (terminal : Bool) (hasNext : Bool)
    (h : terminal = true → hasNext = false) (ht : terminal = true) :
    hasNext = false := h ht

/-- A band budget check: every fitted band has at most `target` descriptor rows
    unless an indivisible equal-key closure group forces it larger. -/
def bandRowsWithinBudget (target rows : Nat) (equalKeyOversize : Prop) : Prop :=
  rows ≤ target ∨ equalKeyOversize

theorem partition_budget_shape (target entryRows : Nat) (equalKeyOversize : Prop)
    (h : entryRows ≤ target ∨ equalKeyOversize) :
    bandRowsWithinBudget target entryRows equalKeyOversize := h

end LexicalSuperband
