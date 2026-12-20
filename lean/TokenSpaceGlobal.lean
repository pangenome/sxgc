/-
# TokenSpaceGlobal — core global token-space index invariants for W100

Self-contained core/`Init` Lean (no Mathlib, no `sorry`, no new axioms).

Contents:
* §1 one global token-space boundary policy: content 0..100277, SEP=100278,
  TERM=100279; content tokens are never SEP/TERM and TERM is never content;
* §2 global counts/ranks and the exact carry/stitch identity for execution
  ranges that are contiguous intervals of one global order:
    rank(lo + d) = global_carry(lo) + local_rank(d)
  where global_carry(lo) = Count x (take lo order);
* §3 range partition invariance: summing per-range counts with global carry
  equals the whole-order count (so one global C table / histogram and one
  global terminator count are independent of execution range size);
* §4 one global TERM: splitting a one-TERM order into ranges still has total
  TERM count 1 (no per-range terminator).
-/

namespace TokenSpaceGlobal

abbrev CONTENT_MAX : Nat := 100277
abbrev SEP : Nat := 100278
abbrev TERM : Nat := 100279

def Content (x : Nat) : Prop := x ≤ CONTENT_MAX

theorem content_lt_sep (x : Nat) (h : Content x) : x < SEP := by
  unfold Content SEP CONTENT_MAX at *
  omega

theorem sep_ne_term : SEP ≠ TERM := by decide

theorem not_content_sep : ¬ Content SEP := by
  unfold Content SEP CONTENT_MAX
  decide

theorem not_content_term : ¬ Content TERM := by
  unfold Content TERM CONTENT_MAX
  decide

theorem content_ne_term (x : Nat) (h : Content x) : x ≠ TERM := by
  have hlt : x < 100278 := content_lt_sep x h
  unfold TERM
  omega

theorem content_ne_sep (x : Nat) (h : Content x) : x ≠ SEP := by
  have hlt : x < 100278 := content_lt_sep x h
  unfold SEP
  omega

/-- Number of occurrences of `x` in a symbol list. -/
def Count (x : Nat) : List Nat → Nat
  | [] => 0
  | y :: ys => (if y = x then 1 else 0) + Count x ys

/-- Rank of `x` before position `p` (prefix [0,p)) of a symbol list. -/
def Rank (x : Nat) (p : Nat) (xs : List Nat) : Nat :=
  Count x (xs.take p)

theorem count_append (x : Nat) (a b : List Nat) :
    Count x (a ++ b) = Count x a + Count x b := by
  induction a with
  | nil => simp [Count]
  | cons y ys ih =>
      simp [Count, ih, Nat.add_assoc]

theorem count_nil (x : Nat) : Count x [] = 0 := rfl

theorem count_single (x y : Nat) :
    Count x [y] = (if y = x then 1 else 0) := by
  simp [Count]

/-- Prefix split identity: `take (lo+d)` is `take lo` followed by the first
`d` symbols of `drop lo`. -/
theorem take_add_split (xs : List Nat) (lo d : Nat) :
    xs.take (lo + d) = xs.take lo ++ (xs.drop lo).take d := by
  induction xs generalizing lo d with
  | nil => simp
  | cons y ys ih =>
      cases lo with
      | zero => simp
      | succ lo' =>
          simp only [List.take, List.drop, Nat.succ_add]
          exact congrArg (List.cons y) (ih lo' d)

theorem take_append_drop (xs : List Nat) (p : Nat) :
    xs.take p ++ xs.drop p = xs := by
  induction xs generalizing p with
  | nil => simp
  | cons y ys ih =>
      cases p with
      | zero => simp
      | succ p' =>
          simp only [List.take, List.drop]
          exact congrArg (List.cons y) (ih p')

/-- Local rank inside a contiguous interval of a global symbol order. -/
theorem rank_carry_stitch (x : Nat) (xs : List Nat) (lo d : Nat) :
    Rank x (lo + d) xs = Count x (xs.take lo) + Rank x d (xs.drop lo) := by
  unfold Rank
  rw [take_add_split xs lo d]
  rw [count_append]

/-- A full-order rank equals the whole-order occurrence count. -/
theorem rank_full (x : Nat) (xs : List Nat) :
    Rank x xs.length xs = Count x xs := by
  unfold Rank
  simp

/-- Count over a partition of one global order equals the sum of range-local
counts: global C table / histogram bases stitched with carries are identical
to the whole-order computation (range-size invariance of logical counts). -/
theorem count_flatten (x : Nat) (rss : List (List Nat)) :
    Count x (List.flatten rss) = (rss.map (fun r => Count x r)).sum := by
  induction rss with
  | nil => simp [Count]
  | cons r rs ih =>
      simp [List.flatten, count_append, ih, List.map, List.sum]

/-- One global TERM split into execution ranges still has total TERM count 1:
a range partition introduces no per-range terminator. -/
theorem one_global_term_count (rss : List (List Nat))
    (h : Count TERM (List.flatten rss) = 1) :
    (rss.map (fun r => Count TERM r)).sum = 1 := by
  rw [← count_flatten]
  exact h

/-- A content token is never the global TERM or SEP, so content-only patterns
and next-symbol histograms cannot contain TERM; document boundaries contribute
SEP instead. -/
theorem content_pattern_excludes_term (pattern : List Nat)
    (h : ∀ t ∈ pattern, Content t) :
    ∀ t ∈ pattern, t ≠ TERM := by
  intro t ht
  exact content_ne_term t (h t ht)

theorem content_only_next_symbols_exclude_term
    (next_symbol : Nat) (hcontent : Content next_symbol) :
    next_symbol ≠ TERM := by
  exact content_ne_term next_symbol hcontent

#print axioms take_add_split
#print axioms rank_carry_stitch
#print axioms count_flatten
#print axioms one_global_term_count

end TokenSpaceGlobal
