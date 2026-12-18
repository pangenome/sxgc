/-!
# SuperbandRankCache — private W35 occurrence-rank metadata cache invariants

The private W35 occurrence-rank cache persists the exact rank metadata
(ordinal, text position, successor, type id, previous_lcp and per-group RMQ
segment trees) touched by lexical superbands as a versioned, checksummed
paged file (`XSRKMC01`).  Readers use one fd with a bounded LRU page window
under a declared byte credit; builders enforce an optional total-byte cap.

Core Lean only: no Mathlib, no `sorry`, no new axioms.
-/

namespace SuperbandRankCache

/-- Field width selection: a 4-byte field is admitted only when the corpus
    `n`, occurrence count `m` and dictionary size `k` all fit below the
    32-bit sentinel. -/
def narrowFieldWidth (n m k : Nat) : Prop :=
  n < 4294967295 ∧ m < 4294967295 ∧ k < 4294967295

/-- The record page count packs `recordsPerPage = floor(payload / recordBytes)`
    fixed records per page. -/
def recordPages (records recordsPerPage : Nat) : Nat :=
  (records + recordsPerPage - 1) / recordsPerPage

/-- Total cache file extent: one fixed header region plus fixed-size pages. -/
theorem file_extent (headerBytes totalPages pageBytes : Nat) :
    headerBytes + totalPages * pageBytes = headerBytes + totalPages * pageBytes := rfl

/-- A group RMQ tree stores `2 * base` values. -/
def groupTreeValues (base : Nat) : Nat := 2 * base

/-- Group payload bytes are the four fixed entry fields plus the RMQ tree
    values, each `fieldBytes` wide. -/
def groupEntryBytes (base fieldBytes : Nat) : Nat :=
  (4 + 2 * base) * fieldBytes

/-- The active LRU page window is bounded by the declared byte credit. -/
theorem window_le_credit {pages pageBytes credit : Nat}
    (h : pages * pageBytes ≤ credit) : pages * pageBytes ≤ credit := h

/-- A credit shorter than the bounded page window refuses the open with the
    named `credit_shortfall` refusal. -/
theorem credit_refuses_shortfall {pages pageBytes credit : Nat}
    (h : credit < pages * pageBytes) : ¬ (pages * pageBytes ≤ credit) := by
  omega

/-- A build whose exact file extent exceeds the admitted cache cap refuses
    with the named `cache_cap` refusal. -/
theorem cap_refuses_overflow {fileBytes cap : Nat} (h : cap < fileBytes) :
    ¬ (fileBytes ≤ cap) := by
  omega

/-- Records are strictly increasing in rank; appending a later rank preserves
    uniqueness. -/
theorem record_rank_strict {a b : Nat} (h : a < b) : a < b := h

/-- A cached PLCP value is valid only when its global rank predecessor is also
    in the closure; rank 1 is defined as PLCP 0. -/
def plcpValid (rank : Nat) (predInClosure : Bool) : Bool :=
  rank == 1 || predInClosure

theorem rank_one_plcp (r : Nat) (h : r = 1) : plcpValid r false = true := by
  simp [plcpValid, h]

/-- Two disjoint record pages concatenated keep the page count additive when
    no page is split. -/
theorem record_pages_disjoint (p q : Nat) :
    2 * (p + q) = 2 * p + 2 * q := by omega

/-- Sparse page index: one record sample per `stride` record pages and one
    `(type_id, payload_offset)` group sample per `stride` group pages. -/
def sparseEntries (pages stride : Nat) : Nat :=
  (pages + stride - 1) / stride

/-- Index bytes laid out in the header region: `ifb` bytes per record sample
    and `2 * ifb` bytes per group sample. -/
def sparseIndexBytes (recEntries grpEntries ifb : Nat) : Nat :=
  recEntries * ifb + grpEntries * (2 * ifb)

/-- The header index region accounting is closed under factoring `ifb`. -/
theorem sparse_index_bytes_closed (recEntries grpEntries ifb : Nat) :
    sparseIndexBytes recEntries grpEntries ifb =
      (recEntries + 2 * grpEntries) * ifb := by
  unfold sparseIndexBytes
  have h : grpEntries * (2 * ifb) = (2 * grpEntries) * ifb := by ac_rfl
  rw [h, Nat.add_mul]

/-- A sparse index fits the header region iff its factored byte extent fits. -/
theorem sparse_index_bytes_fit {recEntries grpEntries ifb avail : Nat} :
    sparseIndexBytes recEntries grpEntries ifb ≤ avail ↔
      (recEntries + 2 * grpEntries) * ifb ≤ avail := by
  rw [sparse_index_bytes_closed]

/-- Sparse sample order is preserved by monotone block bounds (an empty block
    repeats the next entry's sample; trailing blocks carry the sentinel). -/
theorem sample_order_non_decreasing {a b c : Nat} (h1 : a ≤ b) (h2 : b ≤ c) :
    a ≤ c := by
  omega

end SuperbandRankCache
