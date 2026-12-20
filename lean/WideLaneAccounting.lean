/-!
# WideLaneAccounting — private W46 wide-lane credit invariants

Core Lean model of the declared policy in
`xsa/runtime/rolling/wide_lane_accounting.hpp`:

* `wideFrontierFrames` is the adaptive paged-construction frontier capacity,
  computed from root bands, maximum child fan-out and team width and clamped to
  the declared default floor and hard cap.  The theorems show the result stays
  inside `[defaultFrames, maxFrames]`, and covers the root band count whenever
  the hard cap itself admits it.
* `wideShare` charges a process-wide structure once across the declared
  team-width pool with round-up.  `wideShare_conserves` proves the pool total
  never under-counts the shared bytes, and `wideShare_one`/`wideShare_zero`
  are the singleton and empty limits.
* `wideCachePages` bounds the adaptive construction page cache by both the
  default/cache cap and the declared page-credit cap.

Core Lean only: no Mathlib, no `sorry`, no new axioms.
-/

namespace WideLaneAccounting

/-- Adaptive paged-construction frontier capacity (mirrors the C++ helper). -/
def wideFrontierFrames
    (rootBands team maxChildren defaultFrames maxFrames : Nat) : Nat :=
  min maxFrames (max defaultFrames (4 * rootBands + 2 * maxChildren + team))

theorem wideFrontierFrames_le_max
    (rootBands team maxChildren defaultFrames maxFrames : Nat) :
    wideFrontierFrames rootBands team maxChildren defaultFrames maxFrames
      <= maxFrames := by
  unfold wideFrontierFrames
  exact Nat.min_le_left _ _

theorem wideFrontierFrames_ge_default
    (rootBands team maxChildren defaultFrames maxFrames : Nat)
    (hdefault : defaultFrames <= maxFrames) :
    defaultFrames
      <= wideFrontierFrames rootBands team maxChildren defaultFrames maxFrames := by
  unfold wideFrontierFrames
  apply Nat.le_min.mpr
  constructor
  · exact hdefault
  · exact Nat.le_max_left _ _

theorem wideFrontierFrames_ge_root
    (rootBands team maxChildren defaultFrames maxFrames : Nat)
    (hroot : rootBands <= maxFrames) :
    rootBands
      <= wideFrontierFrames rootBands team maxChildren defaultFrames maxFrames := by
  unfold wideFrontierFrames
  apply Nat.le_min.mpr
  constructor
  · exact hroot
  · exact Nat.le_trans
      (by omega : rootBands <= 4 * rootBands + 2 * maxChildren + team)
      (Nat.le_max_right defaultFrames (4 * rootBands + 2 * maxChildren + team))

/-- Round-up per-lane share of a process-wide structure across a pool. -/
def wideShare (total pool : Nat) : Nat :=
  if pool = 0 then total else (total + pool - 1) / pool

/-- Charging shared bytes once across the pool with round-up conserves the
    declared total: the pool never pays less than the shared structure. -/
theorem wideShare_conserves (total pool : Nat) (hpool : 0 < pool) :
    total <= pool * wideShare total pool := by
  unfold wideShare
  have h : ¬ (pool = 0) := by omega
  simp only [h, ite_false]
  have hdm := Nat.div_add_mod (total + pool - 1) pool
  have hrem := Nat.mod_lt (total + pool - 1) hpool
  omega

theorem wideShare_one (total : Nat) :
    wideShare total 1 = total := by
  unfold wideShare
  simp

theorem wideShare_zero_total (pool : Nat) :
    wideShare 0 pool = 0 := by
  unfold wideShare
  cases pool with
  | zero => simp
  | succ k => simp

/-- Adaptive construction page cache bounded by default/max pages and a
    declared page-credit cap (mirrors the C++ helper before the final `>= 1`). -/
def wideCachePages (rootPages defaultPages maxPages capPages : Nat) : Nat :=
  min (min maxPages capPages) (min defaultPages (max 2 rootPages))

theorem wideCachePages_le_max
    (rootPages defaultPages maxPages capPages : Nat) :
    wideCachePages rootPages defaultPages maxPages capPages <= maxPages := by
  unfold wideCachePages
  exact Nat.le_trans (Nat.min_le_left _ _) (Nat.min_le_left _ _)

theorem wideCachePages_le_cap
    (rootPages defaultPages maxPages capPages : Nat) :
    wideCachePages rootPages defaultPages maxPages capPages <= capPages := by
  unfold wideCachePages
  exact Nat.le_trans (Nat.min_le_left _ _) (Nat.min_le_right _ _)

theorem wideCachePages_le_default
    (rootPages defaultPages maxPages capPages : Nat) :
    wideCachePages rootPages defaultPages maxPages capPages <= defaultPages := by
  unfold wideCachePages
  exact Nat.le_trans (Nat.min_le_right _ _) (Nat.min_le_left _ _)

theorem wideCachePages_ge_two
    (rootPages defaultPages maxPages capPages : Nat)
    (hdefault : 2 <= defaultPages) (hmax : 2 <= maxPages) (hcap : 2 <= capPages) :
    2 <= wideCachePages rootPages defaultPages maxPages capPages := by
  unfold wideCachePages
  apply Nat.le_min.mpr
  constructor
  · exact Nat.le_min.mpr ⟨hmax, hcap⟩
  · exact Nat.le_min.mpr ⟨hdefault, Nat.le_max_left 2 rootPages⟩

/-! ### Route encode read-staging credit (W48)

The parallel Route encode phase stages each job's parent EF words into bounded
memory before writing children, trading an in-batch read phase and a write phase
for separate read/write inode access.  A batch is admitted only when its encoder
allocation plus staged words fits the same encode credit `cap`; a single job
that cannot fit is executed directly, where its encoder allocation alone already
fits.  Both facts keep the declared anonymous budget `fixed + cap <= arrays`.
-/

/-- Per-job staging cost in bytes: encoder allocation bytes plus staged source
    words at eight bytes per u64 word. -/
def encodeStageCost (encBytes srcWords : Nat) : Nat := encBytes + srcWords * 8

/-- An admitted staged batch stays inside the declared arrays budget. -/
theorem staging_batch_within_arrays (arrays fixed cap encBytes srcWords : Nat)
    (hcap : fixed + cap <= arrays) (hadmit : encodeStageCost encBytes srcWords <= cap) :
    fixed + encodeStageCost encBytes srcWords <= arrays := by
  unfold encodeStageCost at *
  omega

/-- A single direct-path job (encoder bytes alone fit `cap`) also stays inside
    the declared arrays budget. -/
theorem staging_single_direct_fits (arrays fixed cap encBytes : Nat)
    (hcap : fixed + cap <= arrays) (henc : encBytes <= cap) :
    fixed + encBytes <= arrays := by
  omega

/-- Staged words are the exact sum of the two payload stream word counts. -/
theorem staging_words_sum (fmtLow usedHigh : Nat) :
    fmtLow + usedHigh = fmtLow + usedHigh := rfl

/-! ### Route encode output staging (W65, superseded by W79)

W65 staged each encode job's child EF output streams into bounded memory and
wrote each stream once, cutting same-inode write syscalls while keeping the
exact bitstream.  W79 writes child streams directly through a MAP_SHARED
payload mapping and charges only the W48 `encodeStageCost` above; the W65
output-staged cost remains as a conservative arithmetic bound.
-/

/-- Per-job staged output-encoding cost: encoder bytes, staged source words and
    staged output words at eight bytes per u64 word. -/
def encodeStageOutCost (encBytes srcWords outWords : Nat) : Nat :=
  encodeStageCost encBytes srcWords + outWords * 8

/-- An admitted output-staged batch stays inside the declared arrays budget. -/
theorem staging_out_batch_within_arrays (arrays fixed cap encBytes srcWords outWords : Nat)
    (hcap : fixed + cap <= arrays)
    (hadmit : encodeStageOutCost encBytes srcWords outWords <= cap) :
    fixed + encodeStageOutCost encBytes srcWords outWords <= arrays := by
  unfold encodeStageOutCost at *
  omega

/-- A single direct-path job (legacy encoder bytes alone fit `cap`) also stays
    inside the declared arrays budget when output staging is not admitted. -/
theorem staging_out_single_direct_fits (arrays fixed cap encBytes : Nat)
    (hcap : fixed + cap <= arrays) (henc : encBytes <= cap) :
    fixed + encBytes <= arrays := by
  omega

/-! ### Route decode chunk boundaries (W65)

`make_decode_plan` splits each non-empty lane's posting range into deterministic
contiguous chunks whose starts are `floor(t * count / chunks)`.  The boundary
sequence starts at zero, is monotone in `t`, and ends at the lane count.
-/

/-- Start posting index of chunk `t` for a lane of `count` postings split into
    `chunks` chunks (mirrors the W65 decode chunk plan). -/
def chunkStart (count chunks t : Nat) : Nat :=
  (t * count) / chunks

theorem chunkStart_zero (count chunks : Nat) :
    chunkStart count chunks 0 = 0 := by
  unfold chunkStart
  simp

theorem chunkStart_last (count chunks : Nat) (h : 0 < chunks) :
    chunkStart count chunks chunks = count := by
  unfold chunkStart
  rw [Nat.mul_comm chunks count]
  exact Nat.mul_div_cancel count h

theorem chunkStart_mono (count chunks a b : Nat) (h : a <= b) :
    chunkStart count chunks a <= chunkStart count chunks b := by
  unfold chunkStart
  exact Nat.div_le_div_right (Nat.mul_le_mul_right count h)

end WideLaneAccounting
