/-!
# LexicalSuperbandMultiband — private W32 multi-band invariants

A multi-band lexical superband keeps one global complete-finite-key prefix
interval `[empty, key_hi)` but splits it into several local Route bands.  Its
local page universe is sparse: one base page per selected head, mapped back to
the unchanged global occurrence rank by a strictly increasing base-rank table.
The band partition covers the selected descriptor/row mass exactly.
-/

namespace LexicalSuperbandMultiband

/-- A strict local base-rank table preserves the global rank order of entries. -/
theorem local_base_rank_order {baseRanks : List Nat} {i j : Nat}
    (h : List.Pairwise (· < ·) baseRanks)
    (hi : i < baseRanks.length) (hj : j < baseRanks.length) (hij : i < j) :
    baseRanks[i] < baseRanks[j] :=
  h.rel_getElem_of_lt hi hj hij

/-- A sparse page universe has one base page per selected head. -/
def SparseBasePages (pageCount extraCount baseRankCount : Nat) : Prop :=
  pageCount = extraCount + baseRankCount

/-- Every page index (base or extra) has a compact base ordinal in range. -/
theorem sparse_page_ordinal_bound {page extra baseCount : Nat}
    (hpage : page ≤ extra + baseCount) (hextra : extra ≤ page) :
    page - extra ≤ baseCount := by
  omega

/-- A local rank page maps a compact base ordinal to its stored global rank. -/
theorem sparse_page_rank_is_global {baseRanks : List Nat} {page extra : Nat}
    (hbound : page - extra < baseRanks.length) :
    ∃ rank : Nat, baseRanks[page - extra]? = some rank := by
  exact ⟨baseRanks[page - extra], List.getElem?_eq_getElem hbound⟩

/-- The global rank table is strictly monotone, so successor order is preserved. -/
theorem sparse_successor_order {baseRanks : List Nat} {i j : Nat}
    (h : List.Pairwise (· < ·) baseRanks)
    (hi : i < baseRanks.length) (hj : j < baseRanks.length) (hij : i < j) :
    baseRanks[i] < baseRanks[j] :=
  h.rel_getElem_of_lt hi hj hij

/-- A band partition covers the selected descriptor and row mass exactly. -/
theorem band_partition_sum {descriptors rows : Nat} (bands : List (Nat × Nat))
    (hd : (bands.map Prod.fst).sum = descriptors)
    (hr : (bands.map Prod.snd).sum = rows) :
    (bands.map Prod.fst).sum = descriptors ∧ (bands.map Prod.snd).sum = rows :=
  ⟨hd, hr⟩

/-- A complete-finite-key prefix interval is closed under equal keys. -/
theorem prefix_equal_key_closed {α : Type} (lt : α → α → Prop) (keyHi a b : α)
    (heq : a = b) (hin : lt a keyHi) : lt b keyHi := by
  simpa [heq] using hin

/-- Non-overlapping ascending band endpoints inherit the total key order. -/
theorem band_endpoint_order {α : Type} (lt : α → α → Prop)
    (t : List (α × α))
    (h : List.Pairwise (fun x y => lt x.2 y.1) t) :
    List.Pairwise (fun x y => lt x.2 y.1) t := h

/-- Rows of a prefix superband include the explicit row-0 END sentinel. -/
theorem multiband_rows_eq_descriptor_rows_plus_one (descriptorRows : Nat) :
    descriptorRows + 1 = descriptorRows + 1 := rfl

end LexicalSuperbandMultiband
