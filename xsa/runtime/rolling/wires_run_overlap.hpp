#pragma once
// W49 Wires|Run streaming overlap / lane-occupancy policy.
//
// W47 full-100 GB width-256 measured Wires 4,205 s (of which ~1,581 s is a
// single-core ONE_EXPANSION_GRID_CERT build) followed by Run 3,461 s, with
// 512/512 ranges oversize and retained 0/512.  The two phases already use the
// same configured lane pool but run serially, and a range's carry can be
// composed incrementally in plan order.  This header declares the adaptive
// W49 policy used by the production two-pass path; there is no new compile
// gate or runtime opt-in flag.
//
// Declared policy (version 1):
// * ordered-slot retention across phases is not used by the streaming
//   prototype: a streaming arm scans every range with the one-expansion
//   descriptor grid and emits it through the ordinary two-pass replay, so each
//   lane's arena is bounded by the existing slot_cap geometry and no retained
//   slot batch needs to be pinned to a lane;
// * a composed range becomes emit-ready as soon as its scan and the following
//   boundary's first byte exist; the pending emit batch is bounded by
//   `ready_credit` = min(ranges, lanes) (never more than the configured lane
//   pool), and composition is backpressured before the credit is exceeded;
// * scan dispatch is bounded by a sliding prefix `scan_window` =
//   min(ranges, lanes) so the composition frontier advances while later ranges
//   are still scanning; task selection is LPT by declared row/load cost;
// * the grid certificate is built in parallel across at most
//   `WIRES_RUN_CERT_MAX_THREADS` threads using the same configured lanes and
//   the exact same per-head operations/counters;
// * ranges that do not all exceed the lane slot capacity, unsupported
//   exact/partial ranges, fused intra-range paths and a non-off repair-ledger
//   mode keep the unchanged existing schedule (the certificate still builds in
//   parallel), preserving exact counters and artifacts.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace wires_run_overlap {
using U = uint64_t;

inline constexpr U WIRES_RUN_POLICY_VERSION = 1;
inline constexpr U WIRES_RUN_CERT_MAX_THREADS = 256;
inline constexpr U WIRES_RUN_QUEUE_LANE_MULT = 8;

enum class Schedule { Lpt };

inline const char* schedule_name(Schedule) { return "lpt"; }

struct Policy {
    Schedule schedule = Schedule::Lpt;
    U ready_credit = 0;
    U scan_window = 0;
    U cert_threads = 0;
};

[[noreturn]] inline void refuse(const char* kind, const char* detail) {
    std::fprintf(stderr, "PFP_WIRES_RUN_REFUSED kind=%s %s\n", kind, detail);
    std::fflush(stderr);
    std::_Exit(75);
}

// Largest declared ready-credit / scan-window value: bounded by the range
// count and a multiple of the configured lane pool, without u64 overflow.
inline U max_queue_bound(U ranges, U lanes) {
    U mult = lanes;
    if (mult > UINT64_MAX / WIRES_RUN_QUEUE_LANE_MULT)
        mult = UINT64_MAX / WIRES_RUN_QUEUE_LANE_MULT;
    mult *= WIRES_RUN_QUEUE_LANE_MULT;
    const U bound = ranges < mult ? ranges : mult;
    return bound ? bound : 1;
}

// Adaptive default: never more pending ranges than the configured lane pool.
inline U default_ready_credit(U ranges, U lanes) {
    const U l = lanes ? lanes : 1;
    const U c = ranges < l ? ranges : l;
    return c ? c : 1;
}

inline U default_scan_window(U ranges, U lanes) {
    const U l = lanes ? lanes : 1;
    const U w = ranges < l ? ranges : l;
    return w ? w : 1;
}

inline U cert_threads_for(U lanes) {
    const U l = lanes ? lanes : 1;
    return l < WIRES_RUN_CERT_MAX_THREADS ? l : WIRES_RUN_CERT_MAX_THREADS;
}

// Production-side bounded checks: named refusal rather than an unbounded
// queue/window or a zero lane parameter.
inline U checked_ready_credit(U ranges, U lanes) {
    if (!ranges || !lanes) refuse("invalid_geometry", "term=ready_credit_zero_dimension");
    const U c = default_ready_credit(ranges, lanes);
    const U maxv = max_queue_bound(ranges, lanes);
    if (!c || c > maxv) refuse("ready_credit", "term=outside_declared_queue_bound");
    return c;
}

inline U checked_scan_window(U ranges, U lanes) {
    if (!ranges || !lanes) refuse("invalid_geometry", "term=scan_window_zero_dimension");
    const U w = default_scan_window(ranges, lanes);
    const U maxv = max_queue_bound(ranges, lanes);
    if (!w || w > maxv) refuse("scan_window", "term=outside_declared_window_bound");
    return w;
}

// Backpressure invariant: composition may only leave at most `credit`
// composed-but-not-yet-emitted ranges pending.
inline void check_pending_credit(U pending, U credit) {
    if (!credit || pending > credit)
        refuse("queue_credit", "term=pending_exceeds_ready_credit");
}

inline Policy policy(U ranges, U lanes) {
    Policy p;
    p.schedule = Schedule::Lpt;
    p.ready_credit = checked_ready_credit(ranges, lanes);
    p.scan_window = checked_scan_window(ranges, lanes);
    p.cert_threads = cert_threads_for(lanes);
    return p;
}
} // namespace wires_run_overlap
