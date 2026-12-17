# W10 next-step algorithm (not implemented in this pass)

This pass commits the gated exact parallel refinement prototype and its
findings. Multiway/first-divergence partitioning and paged directory work are
intentionally deferred. The concrete next algorithm is below.

## 0. Immediate bounded fix: fixed allocation/encode/release window

Problem measured in this pass: the wave allocator places all split children
before releasing any wave parent, so 10 GB `posting_peak` rose from 14.17 GB
to 21.46 GB (1 GiB) and 11.89 GB to 14.66 GB (4 GiB), while retained work
`du` and RSS stayed ~unchanged. Fix without changing logical bands/plan:

- Add a fixed window size `W_alloc` (e.g. 8–16 wave nodes; a constant, not
  derived from pool/credit). Process each lexical wave in deterministic
  windows of at most `W_alloc` nodes.
- Within a window: classify/reduce the whole window (hist credit may sub-chunk
  for memory only, without allocating extents), allocate all child layouts in
  fixed lexical node→child→stripe order, encode all split jobs (fixed pool,
  encoder credit), release all split parents in fixed order, then collect
  leaves/heavy children. Only then start the next window.
- Window boundaries are independent of `pool` and credit, so the scratch
  extent directory remains deterministic per input/geometry; logical bands,
  postings, plan bytes and output pins remain unchanged.
- Bound each window's destination extent reservation with a declared byte
  credit (`PFP_ROUTE_EXTENT_CREDIT`) and refuse explicitly when a window's
  required reservation exceeds it; keep `posting_cap` diagnostic semantics.
- Expected effect: peak live scratch approaches serial DFS reuse (parent
  extent freed before the next window's children allocate) while retaining
  cross-prefix stripe tasks within the window.

## 1. Bounded first-divergence lookahead for a heavy parent

Input: an over-target band with fixed prefix `P` of width `w`, a witness
representative `W` in the band, and lookahead `L` digits (`L` bounded, e.g.
64 or 128, with `L <= key_length` and a hard compile/runtime cap such as 256).

1. Decode the parent's per-stripe posting streams once (same monotone decode
   and stripe-local cursors as W10) and, for each descriptor, scan at most
   `L` digits beyond `w` until the first position `h` where its digit differs
   from `W` at `h`. Classify into exact bins:
   - `lower(h)`: first deviation at `h`, digit `< W[h]`;
   - `higher(h)`: first deviation at `h`, digit `> W[h]`;
   - `match`: the first `L` digits equal `W` (allowing END=0 implicit zeros);
   - `exact-end` / complete finite key cases are distinguished by the existing
     finite-key rules, not by ordinal.
   Each bin records exact `(descriptors, rows)` counts separately per stripe
   and the representative position for any witness needed later.
2. Ordered bins around `W` are: `lower(h)` for `h` ascending (shallow to
   deep), then `match`, then `higher(h)` for `h` descending (deep to shallow).
   This is exact lexicographic order because a single finite-key digit
   alphabet (END=0, byte+1) defines the order; a lower deviation at a deeper
   position is lexically later than a lower deviation at a shallower position,
   and a higher deviation at a deeper position is lexically earlier than a
   higher deviation at a shallower position.
3. Represent each bin as an exact band interval in the current word/tuple
   coordinate:
   - `lower(h)`/`higher(h)` span the appropriate contiguous range of child
     digit values at `h` with the already-fixed prefix before `h`;
   - `match` advances the common prefix by `L` digits (or to the finite-key
     limit) with the same word-witness scheme as `Band::prefix_at`.
   Pack consecutive bins with the exact existing descriptor/row weight rule
   (`add_prefix` generalized to arbitrary `[lo,hi)` ranges) so bands still
   close only between occupied prefixes and no band exceeds the target unless
   it is a single unresolved bin.
4. Progress and bounds:
   - A single-bucket lookahead that does not cover the key advances only the
     proven common prefix; do not assume a split occurred or that samples prove
     capacity.
   - `match` over target repeats with the next bounded window; lower/higher
     bins over target either recurse on a bounded first-divergence window or
     fall back to one-digit refinement.
   - Enforce a provisional generation cap (e.g. three posting generations per
     descriptor) and a per-parent bin/fanout cap. Over-cap or unresolved exact
     ties go to the established successor-rank/exact-window path or explicit
     refusal naming measured descriptors/slots/required grant; never split by
     arbitrary descriptor ordinal.
   - Keep encoder fan-out bounded by packing bins before encoding and by the
     W10 fixed-pool byte-credit batch mechanism; retire first-level extents
     incrementally. Do not concatenate EF bitstreams with incompatible
     universes.
5. Verify with exact synthetic adversaries: long unary paths, near-unary chains
   with tiny departures, repeated finite ties, END and terminal phrases,
   stripe-boundary heavy parents, word/width crossings, and 100 MB/1 GB/10 GB
   pins plus oracle band/offset checks. Under the same 1 GiB lane grant, compare
   one-digit baseline vs bounded lookahead vs exact sampled-fence counting.

## 2. Paged immutable plan/directory and bounded active window

Before 100 GB/Pile attempts:

- Introduce a shared Route workspace declaration separate from per-lane Emit
  arenas: lane count, arena bytes, real Marks, tie merge workspace, margin,
  Route worker count, max active physical shards, encoder fan-out/buffer cap,
  resident directory pages, plan cache, active leaf descriptors, live scratch
  cap and cumulative temporary-write cap.
- Store the full per-stripe layout directory file-backed and pin only the
  active superband pages and per-lane cursors; publish one immutable job
  directory consumed by all lanes instead of repeating `Emit::prepare` planning
  per lane.
- Use lexical superbands (contiguous ordered keys) and physical source stripes
  as independent dimensions; gather descriptors by bounded source-block order
  to avoid per-digit random View access.
- Keep one shared immutable plan and publish ordered results by lexical
  ordinal, never by task completion order.

## 3. Qualification order

1. 100 MB and 1 GB plan/short parity (including all pins and new tests).
2. 10 GB plan-only ladder (1/2/4 GiB grants) with matched host load; then
   matched full 10 GB end-to-end with external hash/cmp against
   `5f133df3…` and exact member identity.
3. Only after the above qualify, consider 100 GB plan-only and full gates;
   no one-day Pile performance is claimed from this prototype.
