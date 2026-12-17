#pragma once
#include <cstdint>

// DOCUMENTED WORKER/SHARD BOUND (not a fixed-array bound).
//
// The row/shard lane arrays are sized dynamically, so nothing in the pipeline
// requires a 64-lane ceiling. The accepted -j/--scanners/--consumers and
// --shards/--shard-concurrency/--band-sinks values are nevertheless capped at
// 256, because a build must not turn a typo into unbounded threads, thread
// stacks, per-lane bitmap storage or fds:
//
//   * the two rank-view budgets reserve 2 MiB per lane: 512 MiB at 256;
//   * 256 default 8 MiB Linux thread stacks are 2 GiB of virtual address space
//     (not resident memory), comfortably inside the 64-bit address space;
//   * shard forwarding uses one 1 MiB buffer + O(1) descriptors per band, so
//     256 bands is about 256 MiB of transport buffers;
//   * descriptors stay O(K) and far below the 1,048,576 fd limit here.
//
// This bound is NOT a claim that K=256 is a useful shape. The default emitter
// prices a bounded per-lane Marks rank window (min(m,slots), not m/8) plus the
// explicit lane margin in RowsFloor; the legacy non-scratch emit_arrays term
// still conservatively prices team*Marks::bytes(m). Capacity planning must
// still price the lane budget before choosing K; see Emit::emit_arrays /
// RowsFloor, Marks::bytes, and RANGE_NATIVE_POOL.
namespace xsa_limits {
inline constexpr std::uint64_t WORKERS = 256;
inline constexpr std::uint64_t SHARDS = 256;
} // namespace xsa_limits