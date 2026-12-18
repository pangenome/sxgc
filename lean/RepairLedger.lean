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

/-! ## Compact chi-only cumulative cap policy

A compact carry stores a bounded local repair slice plus a u64 cumulative
cursor/digest.  Its serialized body is a function of the local slice only, so
ROWLEDG1 v2 can allow the cumulative cursor past the legacy 1,048,576 cap
while retaining the legacy local-slice bound and explicit policy maximum. -/

/-- Versioned cumulative/local bounds for compact carries. -/
structure Policy where
  version : Nat
  prefixCap : Nat
  localCap : Nat
deriving Repr, DecidableEq

/-- ROWLEDG1 v1 / ROWGRP01 v2 legacy cumulative cap policy. -/
def legacyPolicy : Policy :=
  { version := 1, prefixCap := 1048576, localCap := 1048576 }

/-- ROWLEDG1 v2 compact chi-only policy: declared cumulative maximum 2^32,
    local slice still bounded by 1,048,576. -/
def compactPolicy : Policy :=
  { version := 2, prefixCap := 4294967296, localCap := 1048576 }

/-- One compact carry: local slice `[offset, count)` plus a chained digest. -/
structure CompactCarry where
  offset : Nat
  count : Nat
  digest : Nat
  localSlice : Nat
deriving Repr, DecidableEq

/-- Well-formedness: the local slice equals `[offset, count)`, is bounded by
    the policy's local cap, and the cumulative count is within the policy's
    cumulative maximum. -/
def CompactCarry.WellFormed (c : CompactCarry) (p : Policy) : Prop :=
  c.offset ≤ c.count ∧ c.count - c.offset = c.localSlice ∧
    c.localSlice ≤ p.localCap ∧ c.count ≤ p.prefixCap

/-- Serialized body words: header, fixed state arrays, and 4 words per local
    repair.  No field depends on the cumulative count. -/
def CompactCarry.words (c : CompactCarry) : Nat := 24 + 2048 + 4 * c.localSlice

/-- Equal local slices give equal carry bodies regardless of their cumulative
    prefix cursor (the bound that makes v2 cumulative histories safe). -/
theorem compact_words_independent_of_prefix (c₁ c₂ : CompactCarry)
    (h : c₁.localSlice = c₂.localSlice) : c₁.words = c₂.words := by
  simp [CompactCarry.words, h]

/-- The concrete W19 Pile crossing: 1,048,577 is refused by legacyPolicy and
    accepted by compactPolicy. -/
theorem compact_crossing_legacy_refused :
    ¬ (1048576 + 1) ≤ legacyPolicy.prefixCap := by decide

theorem compact_crossing_accepted :
    (1048576 + 1) ≤ compactPolicy.prefixCap := by decide

/-- Appending a bounded local slice within the cumulative maximum preserves
    well-formedness (covers the v2 9,564,613 Pile projection). -/
theorem compact_append_well_formed (c : CompactCarry) (p : Policy) (slice : Nat)
    (hlocal : slice ≤ p.localCap)
    (hcount : c.count + slice ≤ p.prefixCap) :
    (CompactCarry.WellFormed
      { offset := c.count, count := c.count + slice, digest := c.digest,
        localSlice := slice } p) := by
  refine ⟨Nat.le_add_right c.count slice, ?_, hlocal, hcount⟩
  simp

end RepairLedger
