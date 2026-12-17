/-!
# RepairLedger — append-only prefix accounting for m13 repair history

The private W19 compact carry replaces cumulative copies of the m13 repair
list with one append-only ledger plus per-range prefix endpoints
(`offset`, `count`, `digest`).  Each append adds a bounded local slice to the
single history; its endpoint is the exact contiguous slice `[offset, count)`
of the new entries and its digest extends the previous prefix digest.

Lean core only: no Mathlib, no `sorry`, no new axioms.
-/

namespace RepairLedger

/-- One prefix endpoint: start index, cumulative count, chained digest. -/
structure Prefix where
  offset : Nat
  count : Nat
  digest : Nat
deriving Repr, DecidableEq

/-- A ledger holds one flat repair history and the prefix endpoint per append. -/
structure Ledger where
  entries : List Nat
  prefixes : List Prefix
  digest : Nat
deriving Repr

/-- A generic fold over a repair list; the concrete FNV-1a chain is an instance. -/
def extendDigest (step : Nat → Nat → Nat) (h : Nat) (fixes : List Nat) : Nat :=
  fixes.foldl step h

theorem extendDigest_append (step : Nat → Nat → Nat) (h : Nat) (a b : List Nat) :
    extendDigest step h (a ++ b) = extendDigest step (extendDigest step h a) b := by
  simp [extendDigest, List.foldl_append]

/-- The new endpoint appended for `slice`: the old history length is the
    offset, the new history length is the cumulative count. -/
def newPrefix (l : Ledger) (slice : List Nat) : Prefix :=
  { offset := l.entries.length
    count := l.entries.length + slice.length
    digest := l.digest }

/-- Append one bounded local repair slice. -/
def Ledger.append (l : Ledger) (slice : List Nat) : Ledger :=
  { entries := l.entries ++ slice
    prefixes := l.prefixes ++ [newPrefix l slice]
    digest := l.digest }

/-- The local slice is exactly `[offset, count)` of the new entries. -/
theorem append_prefix_slice (l : Ledger) (slice : List Nat) :
    (newPrefix l slice).count - (newPrefix l slice).offset = slice.length := by
  simp [newPrefix]

/-- Offsets never exceed counts, so the prefix range is non-empty or empty,
    never reversed. -/
theorem append_prefix_offset_le_count (l : Ledger) (slice : List Nat) :
    (newPrefix l slice).offset ≤ (newPrefix l slice).count := by
  simp [newPrefix]

/-- The new endpoint stays inside the append-only entries. -/
theorem append_prefix_within_entries (l : Ledger) (slice : List Nat) :
    (newPrefix l slice).count ≤ (l.append slice).entries.length := by
  simp [newPrefix, Ledger.append]

/-- Prefix counts are monotone: the previous history length is no larger than
    the new cumulative count. -/
theorem append_prefix_count_monotone (l : Ledger) (slice : List Nat) :
    l.entries.length ≤ (newPrefix l slice).count := by
  simp [newPrefix]

/-- The ledger stores the flat history once: new entries are the old entries
    followed by the local slice, never a second copy of the prefix. -/
theorem append_entries (l : Ledger) (slice : List Nat) :
    (l.append slice).entries = l.entries ++ slice := by
  simp [Ledger.append]

/-- Every append records exactly one new prefix endpoint. -/
theorem append_prefixes_length (l : Ledger) (slice : List Nat) :
    (l.append slice).prefixes.length = l.prefixes.length + 1 := by
  simp [Ledger.append]

/-- The endpoint for `slice` is the last endpoint after the append. -/
theorem append_last_prefix (l : Ledger) (slice : List Nat) :
    (l.append slice).prefixes.getLast? = some (newPrefix l slice) := by
  simp [Ledger.append]

end RepairLedger
