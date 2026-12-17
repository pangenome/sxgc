/-!
# ChiWitnessChunks — Elias-Fano chunk mark bounds for the compressed chi witness format

A compressed chi witness chunk encodes a strictly increasing sequence of
`count` offsets `x_i < span` relative to the chunk's first position.  For low
width `l`, the high part is `x_i / 2^l` and its unary mark is
`x_i / 2^l + i`, laid out in a high stream of length
`((span - 1) / 2^l) + count`.

`mark_lt_highBitsLen` proves every mark fits the declared stream extent.
`mark_strictMono` proves the marks are strictly increasing, so unary decoding
recovers the high parts in order and the decoder cannot confuse two entries.
`highPart_lt_highBitsLen` proves any offset's high part stays inside the stream.

Lean core only: no Mathlib, no `sorry`, no new axioms.
-/

namespace ChiWitnessChunks

/-- Low bits are split from `x` by `2^l`; this is C++ `x >> l` for offsets. -/
def highPart (x l : Nat) : Nat := x / (2 ^ l)

/-- The unary mark of entry `i` in a chunk. -/
def mark (x i l : Nat) : Nat := highPart x l + i

/-- High-stream length for a chunk over `[0, span)` with `count` entries. -/
def highBitsLen (span count l : Nat) : Nat :=
  highPart (span - 1) l + count

/-- Every entry's mark fits strictly below the declared high-stream length. -/
theorem mark_lt_highBitsLen (x i span count l : Nat)
    (hx : x < span) (hi : i < count) :
    mark x i l < highBitsLen span count l := by
  unfold mark highBitsLen highPart
  have hsub : x ≤ span - 1 := Nat.le_sub_one_of_lt hx
  have hdiv : x / 2 ^ l ≤ (span - 1) / 2 ^ l :=
    Nat.div_le_div_right (c := 2 ^ l) hsub
  omega

/-- Marks for strictly increasing offsets are strictly increasing. -/
theorem mark_strictMono (x y i j l : Nat) (hxy : x ≤ y) (hij : i < j) :
    mark x i l < mark y j l := by
  unfold mark highPart
  have hdiv : x / 2 ^ l ≤ y / 2 ^ l :=
    Nat.div_le_div_right (c := 2 ^ l) hxy
  omega

/-- Any high part of an offset below the span fits inside the high stream. -/
theorem highPart_lt_highBitsLen (x span count l : Nat)
    (hx : x < span) (hc : 0 < count) :
    highPart x l < highBitsLen span count l := by
  unfold highBitsLen highPart
  have hsub : x ≤ span - 1 := Nat.le_sub_one_of_lt hx
  have hdiv : x / 2 ^ l ≤ (span - 1) / 2 ^ l :=
    Nat.div_le_div_right (c := 2 ^ l) hsub
  omega

end ChiWitnessChunks
