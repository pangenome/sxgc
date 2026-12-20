// W86 private band-local execution-core lab.
//
// Compile (lab only):
//   g++ -O2 -std=c++20 -fopenmp -pthread -DPFP_LEXICAL_SUPERBAND \
//       -DPFP_RANK_METADATA_CACHE -DPFP_ONLINE_RADIX_RANK \
//       -I xsa/runtime -I xsa/runtime/bit6 band_local_core_lab.cpp -o lab
// Runtime gate: PFP_LEXICAL_SUPERBAND=1 PFP_RANK_METADATA_CACHE=1
//               PFP_ONLINE_RADIX_RANK=1 (refuses exit 75 otherwise).
//
// The lab prototypes the W83 no-store band-local core: one sequential
// occurrence stream (type_id, rank, position, successor) is routed inline to
// the active band-local rank closure of any bounded set of active bands
// (C <= 64).  Each band reconstructs its exact closure records, PLCP (via a
// bounded raw page cache, 64 MiB default credit) and per-type-group RMQ
// trees.  No global View scratch, no global posting extent and no persisted
// shared rank store are used.  `emit-inline` then runs the existing
// band-local Route/Emit over the routed rank metadata and emits the exact
// canonical row stream; `route-closure` compares every routed band against
// the W59 rank_closure_online oracle field-by-field.
#ifndef PFP_LEXICAL_SUPERBAND
#error "band_local_core_lab.cpp is private to the gated PFP_LEXICAL_SUPERBAND prototype"
#endif
#ifndef PFP_RANK_METADATA_CACHE
#error "band_local_core_lab.cpp is private to the gated PFP_RANK_METADATA_CACHE prototype"
#endif
#ifndef PFP_ONLINE_RADIX_RANK
#error "band_local_core_lab.cpp is private to the gated PFP_ONLINE_RADIX_RANK prototype"
#endif

#include "rolling/lexical_superband.hpp"
#include "rolling/online_radix_rank.hpp"
#include "rolling/finite_emit64.hpp"

#include <algorithm>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <map>
#include <string>
#include <vector>
#include <unistd.h>
#include <sys/resource.h>

namespace w86 {

using U = uint64_t;
using Big = unsigned __int128;

static double now_s() {
    return std::chrono::duration<double>(
        std::chrono::steady_clock::now().time_since_epoch()).count();
}

struct RouteRec {
    U rank = 0, ordinal = 0, pos = 0, succ = 0, type_id = 0;
};

struct BandClosure {
    std::vector<superband::TypeSel> types;
    std::vector<uint64_t> base_bits;   // selected ranks + head-1 predecessors
    std::vector<uint64_t> need_bits;   // base + successors/successor-1
    std::vector<RouteRec> recs;        // sorted by rank after pass 2
    std::vector<U> plcp;               // aligned with recs
    std::vector<uint8_t> plcp_known;   // aligned with recs
    U selected_ranks = 0, base_ranks = 0, extra_only_ranks = 0;
    U records = 0, groups = 0, rmq_values = 0;
};

struct InlineRouteConfig {
    U raw_lce_page_bytes = 4096;
    U raw_lce_credit_bytes = 64ull << 20;
    U type_mask_credit_bytes = 256ull << 20;
    U max_active_bands = 64;
};

struct InlineRouteStats {
    U bands = 0, passes = 2, events = 0, stream_bytes = 0;
    U type_mask_bytes = 0, need_bits_bytes = 0, base_bits_bytes = 0;
    U route_probes = 0, route_hits = 0;
    U selected_ranks = 0, base_ranks = 0, extra_only_ranks = 0;
    U records = 0, groups = 0, rmq_values = 0;
    U raw_lce_calls = 0, raw_lce_bytes = 0;
    U raw_page_loads = 0, raw_page_bytes = 0;
    U raw_page_bytes_cfg = 0, raw_cache_credit_bytes = 0, raw_cache_bytes = 0;
    U record_bytes_min = 0, group_bytes_min = 0, record_bytes_cols = 0;
    U need_rank_bytes = 0;
    double pass1_s = 0, pass2_s = 0, sort_s = 0, plcp_s = 0, group_s = 0, total_s = 0;
};

static inline void bit_set(std::vector<uint64_t>& b, U r) {
    b[size_t(r >> 6)] |= U(1) << (r & 63);
}
static inline bool bit_get(const std::vector<uint64_t>& b, U r) {
    return (b[size_t(r >> 6)] >> (r & 63)) & 1;
}
static inline void bit_set_mask(std::vector<std::vector<uint64_t>>& dst,
                                U mask, U r) {
    const size_t w = size_t(r >> 6);
    const uint64_t bit = U(1) << (r & 63);
    while (mask) {
        const unsigned b = unsigned(__builtin_ctzll(mask));
        dst[b][w] |= bit;
        mask &= mask - 1;
    }
}

// Route the single sequential occurrence stream inline to the selected rank
// closure of every active band.  Two passes over the stream (independent of
// the active-band count C <= 64): pass 1 resolves the exact need set per band
// (base + predecessor + successor + successor-1); pass 2 fills the records in
// rank order; PLCP then uses one bounded raw page cache shared by all bands.
static InlineRouteStats inline_route(
    const std::string& cols, const std::string& raw,
    U n, U m, U k, U terminal_type,
    const std::vector<std::vector<superband::TypeSel>>& band_types,
    const InlineRouteConfig& cfg,
    std::vector<BandClosure>& out) {
    const double t0 = now_s();
    InlineRouteStats st;
    const size_t B = band_types.size();
    online59::need(B >= 1 && B <= cfg.max_active_bands, "route_band_count_budget");
    online59::need(m > 0 && k > 0 && terminal_type < k, "route_geometry");
    const size_t words = size_t((m >> 6) + 2);
    const U fb = rankcache::field_bytes_for(n, m, k, terminal_type);
    out.assign(B, BandClosure{});
    st.bands = B;
    st.type_mask_bytes = k * sizeof(uint64_t);
    online59::need(st.type_mask_bytes <= cfg.type_mask_credit_bytes,
                   "route_type_mask_credit");
    st.base_bits_bytes = U(B) * U(words) * sizeof(uint64_t);
    st.need_bits_bytes = U(B) * U(words) * sizeof(uint64_t);

    // Static per-band base closure from type frequency intervals; also build
    // a type -> active-band bit mask for inline routing.
    std::vector<uint64_t> type_mask(size_t(k), 0);
    U rmq_total = 0, group_total = 0, selected_total = 0;
    for (size_t b = 0; b < B; ++b) {
        BandClosure& bc = out[b];
        bc.types = band_types[b];
        online59::need(!bc.types.empty(), "route_empty_selection");
        bc.base_bits.assign(words, 0);
        bc.need_bits.assign(words, 0);
        U prev_id = 0, prev_head = 0;
        for (size_t ti = 0; ti < bc.types.size(); ++ti) {
            const auto& t = bc.types[ti];
            online59::need(t.id < k && t.freq > 0 && t.head >= 1 &&
                           t.head + t.freq - 1 <= m, "route_type_extent");
            online59::need(ti == 0 || (t.id > prev_id && t.head > prev_head),
                           "route_type_order");
            type_mask[size_t(t.id)] |= U(1) << b;
            for (U r = t.head; r < t.head + t.freq; ++r) bit_set(bc.base_bits, r);
            if (t.head > 1) bit_set(bc.base_bits, t.head - 1);
            const U base_pow = online59::next_pow2_59(t.freq);
            bc.rmq_values += 2 * base_pow;
            bc.groups += 1;
            bc.selected_ranks += t.freq;
            rmq_total += 2 * base_pow;
            group_total += 1;
            selected_total += t.freq;
            prev_id = t.id;
            prev_head = t.head;
        }
    }
    st.selected_ranks = selected_total;
    st.groups = group_total;
    st.rmq_values = rmq_total;
    st.record_bytes_min = 0; // filled after pass 1 (records * 4 * fb)
    st.group_bytes_min = 0;

    // Pass 1: one sequential occurrence stream; mark the exact need set per
    // band (base r, base predecessor r-1, successor r, successor-1 r-1).
    const double p1 = now_s();
    {
        online59::WidthIndex59 wi;
        wi.load(cols, k, terminal_type);
        online59::RankStream59 rs;
        rs.open(cols, wi, n, m, k);
        std::vector<uint64_t> seen(words, 0);
        U ev = 0, uniq = 0;
        U prev_id = 0;
        bool have_prev = false;
        U id = 0, r = 0, pos = 0;
        while (rs.next(id, r, pos)) {
            online59::need(!bit_get(seen, r), "route_rank_duplicate");
            bit_set(seen, r);
            ++uniq;
            const U own = type_mask[size_t(id)];
            if (own) {
                U mask = own;
                while (mask) {
                    const unsigned b = unsigned(__builtin_ctzll(mask));
                    out[b].need_bits[size_t(r >> 6)] |= U(1) << (r & 63);
                    if (r > 1)
                        out[b].need_bits[size_t((r - 1) >> 6)] |= U(1) << ((r - 1) & 63);
                    mask &= mask - 1;
                }
            }
            if (have_prev) {
                U pm = type_mask[size_t(prev_id)];
                while (pm) {
                    const unsigned b = unsigned(__builtin_ctzll(pm));
                    out[b].need_bits[size_t(r >> 6)] |= U(1) << (r & 63);
                    if (r > 1)
                        out[b].need_bits[size_t((r - 1) >> 6)] |= U(1) << ((r - 1) & 63);
                    pm &= pm - 1;
                }
            }
            prev_id = id;
            have_prev = true;
            ++ev;
        }
        rs.finish();
        online59::need(ev == m && uniq == m, "route_rank_permutation");
        st.events += rs.events();
        st.stream_bytes += rs.bytes_read();
    }
    st.pass1_s = now_s() - p1;

    // Per-band closure membership: base subset of need, exact counts.
    for (size_t b = 0; b < B; ++b) {
        BandClosure& bc = out[b];
        U base_count = 0, need_count = 0;
        for (size_t w = 0; w < words; ++w) {
            online59::need((bc.base_bits[w] & ~bc.need_bits[w]) == 0,
                           "route_base_outside_need");
            base_count += U(__builtin_popcountll(bc.base_bits[w]));
            need_count += U(__builtin_popcountll(bc.need_bits[w]));
        }
        bc.base_ranks = base_count;
        bc.extra_only_ranks = need_count - base_count;
        bc.records = need_count;
        st.records += need_count;
        st.base_ranks += base_count;
        st.extra_only_ranks += bc.extra_only_ranks;
        bc.recs.reserve(size_t(need_count));
    }
    st.record_bytes_min = st.records * 4 * fb;
    st.group_bytes_min = 0;

    // Pass 2: fill records in one sequential stream.  Successor of an event
    // is simply the next stream rank, so one pending index per band suffices.
    const double p2 = now_s();
    {
        online59::WidthIndex59 wi;
        wi.load(cols, k, terminal_type);
        online59::RankStream59 rs;
        rs.open(cols, wi, n, m, k);
        std::vector<size_t> prev_idx(B, size_t(-1));
        U ev = 0, id = 0, r = 0, pos = 0;
        while (rs.next(id, r, pos)) {
            for (size_t b = 0; b < B; ++b) {
                ++st.route_probes;
                if (prev_idx[b] != size_t(-1)) {
                    out[b].recs[prev_idx[b]].succ = r;
                    prev_idx[b] = size_t(-1);
                }
                if (bit_get(out[b].need_bits, r)) {
                    const size_t idx = out[b].recs.size();
                    out[b].recs.push_back(RouteRec{r, ev, pos, 0, id});
                    prev_idx[b] = idx;
                    ++st.route_hits;
                }
            }
            ++ev;
        }
        rs.finish();
        online59::need(ev == m, "route_pass2_count");
        st.events += rs.events();
        st.stream_bytes += rs.bytes_read();
    }
    st.pass2_s = now_s() - p2;

    // Sort each band's records by rank, validate exact closure cardinality and
    // successor/rank extents.
    const double ts = now_s();
    for (size_t b = 0; b < B; ++b) {
        BandClosure& bc = out[b];
        online59::need(bc.recs.size() == bc.records, "route_record_count");
        std::sort(bc.recs.begin(), bc.recs.end(),
                  [](const RouteRec& a, const RouteRec& c) { return a.rank < c.rank; });
        for (size_t i = 0; i < bc.recs.size(); ++i) {
            const RouteRec& r = bc.recs[i];
            online59::need(r.rank >= 1 && r.rank <= m && r.ordinal < m &&
                           r.pos < n && r.succ <= m && r.type_id < k,
                           "route_record_extent");
            online59::need(i == 0 || bc.recs[i - 1].rank < r.rank,
                           "route_record_rank_order");
        }
        // Verify the sorted record set equals the need bitset exactly.
        size_t ri = 0;
        for (size_t w = 0; w < words; ++w) {
            U x = bc.need_bits[w];
            while (x) {
                const unsigned bit = unsigned(__builtin_ctzll(x));
                const U r = U(w) * 64 + bit;
                if (r >= 1 && r <= m) {
                    online59::need(ri < bc.recs.size() && bc.recs[ri].rank == r,
                                   "route_need_rank_missing");
                    ++ri;
                }
                x &= x - 1;
            }
        }
        online59::need(ri == bc.recs.size(), "route_need_rank_extra");
        st.need_rank_bytes += bc.recs.size() * sizeof(U);
    }
    st.sort_s = now_s() - ts;

    // PLCP from one bounded raw page cache shared by all bands (no full raw
    // mapping, no per-band inverse/parse scan).
    const double tp = now_s();
    {
        online59::StreamWriteStats61 rst;
        online59::RawPageCache61 cache;
        cache.open(raw, n, cfg.raw_lce_page_bytes, cfg.raw_lce_credit_bytes, rst);
        for (size_t b = 0; b < B; ++b) {
            BandClosure& bc = out[b];
            bc.plcp.assign(bc.recs.size(), 0);
            bc.plcp_known.assign(bc.recs.size(), 0);
            for (size_t i = 0; i < bc.recs.size(); ++i) {
                const RouteRec& rec = bc.recs[i];
                if (rec.rank == 1) {
                    bc.plcp[i] = 0;
                    bc.plcp_known[i] = 1;
                    continue;
                }
                if (i > 0 && bc.recs[i - 1].rank + 1 == rec.rank) {
                    const U prev_pos = bc.recs[i - 1].pos;
                    bc.plcp[i] = (prev_pos == rec.pos)
                        ? (n - rec.pos)
                        : cache.lce(rec.pos, prev_pos, st.raw_lce_calls,
                                    st.raw_lce_bytes);
                    bc.plcp_known[i] = 1;
                }
                online59::need(bc.plcp[i] <= n, "route_plcp_extent");
            }
        }
        st.raw_page_loads = cache.page_loads();
        st.raw_page_bytes = cache.page_bytes_read();
        st.raw_cache_bytes = cache.cache_bytes();
        st.raw_page_bytes_cfg = cfg.raw_lce_page_bytes;
        st.raw_cache_credit_bytes = cfg.raw_lce_credit_bytes;
    }
    st.plcp_s = now_s() - tp;

    // Group RMQ value count and minimal group bytes (same geometry as W59).
    const double tg = now_s();
    for (size_t b = 0; b < B; ++b) {
        const BandClosure& bc = out[b];
        U rmqv = 0, gbytes = 0;
        for (const auto& t : bc.types) {
            const U base_pow = online59::next_pow2_59(t.freq);
            rmqv += 2 * base_pow;
            gbytes += (3 + 2 * base_pow) * fb;
        }
        st.group_bytes_min += gbytes;
    }
    st.group_s = now_s() - tg;
    st.record_bytes_cols = st.records * sizeof(RouteRec);
    st.total_s = now_s() - t0;
    return st;
}

// Compare one routed band against the W59 rank_closure_online oracle
// (field-by-field records, PLCP, group RMQ trees and counts).
struct OracleCompare {
    bool counts_equal = false, records_equal = false, groups_equal = false;
    U oracle_records = 0, oracle_groups = 0, oracle_rmq_values = 0;
    U oracle_raw_lce_calls = 0, oracle_raw_lce_bytes = 0;
};

static OracleCompare compare_band_with_oracle(
    const std::string& cols, const std::string& raw, U n, U m, U k,
    U terminal_type, const online59::WidthIndex59& wi,
    const BandClosure& bc) {
    std::vector<online59::UnionType59> utypes;
    utypes.reserve(bc.types.size());
    for (const auto& t : bc.types) utypes.push_back({t.id, t.head, t.freq});
    std::vector<rankcache::Record> orecs;
    std::vector<rankcache::Group> ogroups;
    online59::RankClosureStats59 ost;
    online59::rank_closure_online(cols, raw, n, m, k, terminal_type, wi, utypes,
                                  true, true, true, orecs, ogroups, ost);
    OracleCompare oc;
    oc.oracle_records = ost.records;
    oc.oracle_groups = ost.groups;
    oc.oracle_rmq_values = ost.rmq_values;
    oc.oracle_raw_lce_calls = ost.raw_lce_calls;
    oc.oracle_raw_lce_bytes = ost.raw_lce_bytes;
    oc.counts_equal =
        bc.selected_ranks == ost.selected_ranks &&
        bc.base_ranks == ost.base_ranks &&
        bc.extra_only_ranks == ost.extra_only_ranks &&
        bc.records == ost.records &&
        bc.groups == ost.groups &&
        bc.rmq_values == ost.rmq_values;
    // Records field-by-field in rank order.
    oc.records_equal = orecs.size() == bc.recs.size();
    if (oc.records_equal) {
        for (size_t i = 0; i < orecs.size(); ++i) {
            const auto& a = orecs[i];
            const auto& b = bc.recs[i];
            if (a.rank != b.rank || a.ordinal != b.ordinal ||
                a.position != b.pos || a.successor != b.succ ||
                a.type_id != b.type_id) {
                oc.records_equal = false;
                break;
            }
            // W59 fills PLCP whenever rank-1 is also in the closure.
            const bool ovalid = a.plcp_valid;
            const bool bvalid = bc.plcp_known[i] != 0;
            if (ovalid != bvalid || (ovalid && a.plcp != bc.plcp[i])) {
                oc.records_equal = false;
                break;
            }
        }
    }
    // Per-type-group RMQ trees with the oracle sentinel.
    const U fb = rankcache::field_bytes_for(n, m, k, terminal_type);
    oc.groups_equal = ogroups.size() == bc.types.size();
    if (oc.groups_equal) {
        const U sentinel = rankcache::plcp_sentinel(fb);
        std::vector<U> mine;
        size_t ri = 0;
        for (size_t ti = 0; ti < bc.types.size(); ++ti) {
            const auto& t = bc.types[ti];
            const auto& g = ogroups[ti];
            if (g.type_id != t.id || g.head != t.head || g.freq != t.freq)
                { oc.groups_equal = false; break; }
            while (ri < bc.recs.size() && bc.recs[ri].rank < t.head) ++ri;
            if (ri + size_t(t.freq) > bc.recs.size() ||
                bc.recs[ri].rank != t.head) {
                oc.groups_equal = false;
                break;
            }
            const U base_pow = online59::next_pow2_59(t.freq);
            mine.assign(size_t(2 * base_pow), sentinel);
            for (U i = 0; i < t.freq; ++i) {
                const size_t idx = ri + size_t(i);
                if (bc.recs[idx].rank != t.head + i || !bc.plcp_known[idx]) {
                    oc.groups_equal = false;
                    break;
                }
                mine[size_t(base_pow + i)] = bc.plcp[idx];
            }
            if (!oc.groups_equal) break;
            for (U x = base_pow; x-- > 1;)
                mine[size_t(x)] = std::min(mine[size_t(2 * x)], mine[size_t(2 * x + 1)]);
            if (mine.size() != g.tree.size() ||
                !std::equal(mine.begin(), mine.end(), g.tree.begin())) {
                oc.groups_equal = false;
                break;
            }
            ri += size_t(t.freq);
        }
    }
    return oc;
}

static void print_rss(const char* tag) {
    struct rusage ru {};
    unsigned long long vmhwm = 0, vmrss = 0;
    if (FILE* f = std::fopen("/proc/self/status", "r")) {
        char line[160];
        while (std::fgets(line, sizeof line, f)) {
            unsigned long long v = 0;
            if (std::sscanf(line, "VmHWM: %llu kB", &v) == 1) vmhwm = v;
            else if (std::sscanf(line, "VmRSS: %llu kB", &v) == 1) vmrss = v;
        }
        std::fclose(f);
    }
    if (!getrusage(RUSAGE_SELF, &ru))
        std::fprintf(stderr,
            "%s maxrss_kib=%llu vmhwm_kib=%llu vmrss_kib=%llu minflt=%llu majflt=%llu "
            "user_s=%.6f sys_s=%.6f\n",
            tag, (unsigned long long)ru.ru_maxrss, vmhwm, vmrss,
            (unsigned long long)ru.ru_minflt, (unsigned long long)ru.ru_majflt,
            double(ru.ru_utime.tv_sec) + double(ru.ru_utime.tv_usec) * 1e-6,
            double(ru.ru_stime.tv_sec) + double(ru.ru_stime.tv_usec) * 1e-6);
}

static void print_route_line(const char* tag, const InlineRouteStats& st) {
    std::fprintf(stderr,
        "%s bands=%" PRIu64 " passes=%" PRIu64 " events=%" PRIu64 " stream_bytes=%" PRIu64
        " type_mask_bytes=%" PRIu64 " base_bits_bytes=%" PRIu64 " need_bits_bytes=%" PRIu64
        " route_probes=%" PRIu64 " route_hits=%" PRIu64
        " selected_ranks=%" PRIu64 " base_ranks=%" PRIu64 " extra_only=%" PRIu64
        " records=%" PRIu64 " groups=%" PRIu64 " rmq_values=%" PRIu64
        " record_bytes_min=%" PRIu64 " group_bytes_min=%" PRIu64
        " record_bytes_cols=%" PRIu64 " need_rank_bytes=%" PRIu64
        " raw_lce_calls=%" PRIu64 " raw_lce_bytes=%" PRIu64
        " raw_page_loads=%" PRIu64 " raw_page_bytes=%" PRIu64
        " raw_page_bytes_cfg=%" PRIu64 " raw_cache_credit_bytes=%" PRIu64
        " raw_cache_bytes=%" PRIu64
        " pass1_s=%.6f pass2_s=%.6f sort_s=%.6f plcp_s=%.6f group_s=%.6f total_s=%.6f\n",
        tag, st.bands, st.passes, st.events, st.stream_bytes, st.type_mask_bytes,
        st.base_bits_bytes, st.need_bits_bytes, st.route_probes, st.route_hits,
        st.selected_ranks, st.base_ranks, st.extra_only_ranks, st.records, st.groups,
        st.rmq_values, st.record_bytes_min, st.group_bytes_min, st.record_bytes_cols,
        st.need_rank_bytes, st.raw_lce_calls, st.raw_lce_bytes, st.raw_page_loads,
        st.raw_page_bytes, st.raw_page_bytes_cfg, st.raw_cache_credit_bytes,
        st.raw_cache_bytes, st.pass1_s, st.pass2_s, st.sort_s, st.plcp_s, st.group_s,
        st.total_s);
}

} // namespace w86

static std::string arg_after(int argc, char** argv, const std::string& name,
                             const std::string& def = "") {
    for (int i = 1; i + 1 < argc; ++i) if (argv[i] == name) return argv[i + 1];
    return def;
}
static bool has_arg(int argc, char** argv, const std::string& name) {
    for (int i = 1; i < argc; ++i) if (argv[i] == name) return true;
    return false;
}
static std::vector<std::string> args_after(int argc, char** argv, const std::string& name) {
    std::vector<std::string> out;
    for (int i = 1; i < argc; ++i)
        if (argv[i] == name)
            for (int j = i + 1; j < argc && argv[j][0] != '-'; ++j)
                out.push_back(argv[j]);
    return out;
}

static std::string read_text_file(const std::string& path) {
    int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) throw std::runtime_error("open " + path + ": " + std::strerror(errno));
    std::string out;
    char buf[65536];
    for (;;) {
        ssize_t z = ::read(fd, buf, sizeof buf);
        if (z < 0 && errno == EINTR) continue;
        if (z < 0) { ::close(fd); throw std::runtime_error("read " + path); }
        if (!z) break;
        out.append(buf, size_t(z));
    }
    ::close(fd);
    return out;
}
static std::map<std::string, std::string> parse_kv_file(const std::string& path) {
    const std::string text = read_text_file(path);
    std::map<std::string, std::string> kv;
    size_t at = 0;
    while (at < text.size()) {
        size_t eol = text.find('\n', at);
        if (eol == std::string::npos) eol = text.size();
        std::string line = text.substr(at, eol - at);
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (!line.empty()) {
            const size_t eq = line.find('=');
            if (eq == std::string::npos)
                throw std::runtime_error("state line missing '=': " + line);
            const std::string key = line.substr(0, eq);
            if (kv.count(key)) throw std::runtime_error("duplicate state key: " + key);
            kv[key] = line.substr(eq + 1);
        }
        at = eol + 1;
    }
    return kv;
}
static std::string kv_get(const std::map<std::string, std::string>& kv,
                          const std::string& key) {
    const auto it = kv.find(key);
    if (it == kv.end()) throw std::runtime_error("state missing key " + key);
    return it->second;
}
static superband::U kv_u64(const std::map<std::string, std::string>& kv,
                           const std::string& key) {
    const std::string v = kv_get(kv, key);
    char* end = nullptr;
    const unsigned long long x = std::strtoull(v.c_str(), &end, 10);
    if (v.empty() || !end || *end != '\0')
        throw std::runtime_error("state key " + key + " is not decimal: " + v);
    return superband::U(x);
}
struct ParsedState {
    bool have_prev = false;
    superband::BoundaryInput in;
};
static superband::BoundaryInput load_state_boundary(const std::string& path) {
    superband::BoundaryInput in;
    const std::map<std::string, std::string> kv = parse_kv_file(path);
    const std::string magic = kv_get(kv, "magic");
    const superband::U version = kv_u64(kv, "version");
    if (magic != superband::STATE_MAGIC)
        superband::refuse_band("superband boundary state magic '" + magic + "' version " +
            std::to_string(version) + " is incompatible; expected " +
            superband::STATE_MAGIC + " version " + std::to_string(superband::STATE_VERSION));
    if (version != superband::STATE_VERSION)
        superband::refuse_band("superband boundary state version " + std::to_string(version) +
            " is incompatible; expected " + superband::STATE_MAGIC + " version " +
            std::to_string(superband::STATE_VERSION) + " (" + path + ")");
    auto hex_of = [&](const std::string& k) { return superband::parse_hex(kv_get(kv, k)); };
    in.have_prev = true;
    in.prev_magic = magic;
    in.prev_version = version;
    in.prev_key_lo = hex_of("key_lo_hex");
    in.prev_key_hi = hex_of("key_hi_hex");
    in.prev_first_included_key = hex_of("first_included_key_hex");
    in.prev_last_included_key = hex_of("last_included_key_hex");
    in.prev_first_excluded_key = hex_of("first_excluded_key_hex");
    in.prev_last_excluded_left_key = hex_of("last_excluded_left_key_hex");
    in.prev_row_base = kv_u64(kv, "row_base");
    in.prev_rows = kv_u64(kv, "rows");
    in.prev_descriptor_rows = kv_u64(kv, "descriptor_rows");
    in.prev_first_included_type = kv_u64(kv, "first_included_type");
    in.prev_first_included_off = kv_u64(kv, "first_included_off");
    in.prev_last_included_type = kv_u64(kv, "last_included_type");
    in.prev_last_included_off = kv_u64(kv, "last_included_off");
    in.prev_first_excluded_type = kv_u64(kv, "first_excluded_type");
    in.prev_first_excluded_off = kv_u64(kv, "first_excluded_off");
    in.prev_last_excluded_left_type = kv_u64(kv, "last_excluded_left_type");
    in.prev_last_excluded_left_off = kv_u64(kv, "last_excluded_left_off");
    in.prev_last_row_pred = kv_u64(kv, "last_row_pred");
    const std::string end_boundary = kv_get(kv, "end_boundary");
    if (end_boundary != "fresh" && end_boundary != "continue")
        superband::refuse_band("superband boundary state end_boundary '" + end_boundary +
            "' is not fresh or continue; terminal/pending states cannot seed a middle superband");
    in.have_prev_end = true;
    in.prev_end_continue = (end_boundary == "continue");
    return in;
}
static superband::BoundaryInput boundary_input_from_args(int argc, char** argv) {
    superband::BoundaryInput in;
    if (has_arg(argc, argv, "--prev-state"))
        in = load_state_boundary(arg_after(argc, argv, "--prev-state"));
    if (has_arg(argc, argv, "--carry-in")) {
        in.have_carry = true;
        in.carry = superband::load_carry_header(arg_after(argc, argv, "--carry-in"));
    }
    return in;
}
static w86::U parse_u(const std::string& s, const char* what) {
    online59::need(!s.empty(), "invalid_control", what);
    w86::U x = 0;
    for (char c : s) {
        online59::need(c >= '0' && c <= '9', "invalid_control", what);
        const w86::U d = w86::U(c - '0');
        online59::need(x <= (UINT64_MAX - d) / 10, "invalid_control", what);
        x = x * 10 + d;
    }
    return x;
}

// Load selections and validate a common geometry.
struct BandSelections {
    std::vector<superband::SelectionInput> sels;
    w86::U n = 0, m = 0, k = 0, terminal_type = 0;
};

static BandSelections load_band_selections(const std::vector<std::string>& paths) {
    online59::need(!paths.empty(), "route_selection_required");
    BandSelections bs;
    for (size_t i = 0; i < paths.size(); ++i) {
        superband::SelectionInput s = superband::load_selection_file(paths[i]);
        online59::need(s.valid && !s.types.empty(), "route_selection_invalid");
        if (i == 0) {
            bs.n = s.mf.n; bs.m = s.mf.m; bs.k = s.mf.k;
            bs.terminal_type = s.mf.terminal_type;
        } else {
            online59::need(s.mf.n == bs.n && s.mf.m == bs.m && s.mf.k == bs.k &&
                           s.mf.terminal_type == bs.terminal_type,
                           "route_selection_geometry");
        }
        bs.sels.push_back(std::move(s));
    }
    return bs;
}

static int cmd_route_closure(int argc, char** argv) {
    if (argc < 4) {
        std::fprintf(stderr,
            "route-closure COLS --raw RAW --selection SEL [SEL ...] "
            "[--lce-page-bytes N] [--lce-credit N] [--type-mask-credit N] "
            "[--oracle] [--max-bands N]\n");
        return 2;
    }
    const std::string cols = argv[1];
    const std::string raw = arg_after(argc, argv, "--raw");
    online59::need(!raw.empty(), "route_raw_required");
    const std::vector<std::string> sels = args_after(argc, argv, "--selection");
    BandSelections bs = load_band_selections(sels);
    w86::InlineRouteConfig cfg;
    if (has_arg(argc, argv, "--lce-page-bytes"))
        cfg.raw_lce_page_bytes = parse_u(arg_after(argc, argv, "--lce-page-bytes"), "lce_page_bytes");
    if (has_arg(argc, argv, "--lce-credit"))
        cfg.raw_lce_credit_bytes = parse_u(arg_after(argc, argv, "--lce-credit"), "lce_credit");
    if (has_arg(argc, argv, "--type-mask-credit"))
        cfg.type_mask_credit_bytes = parse_u(arg_after(argc, argv, "--type-mask-credit"), "type_mask_credit");
    if (has_arg(argc, argv, "--max-bands"))
        cfg.max_active_bands = parse_u(arg_after(argc, argv, "--max-bands"), "max_bands");
    std::vector<std::vector<superband::TypeSel>> band_types;
    for (const auto& s : bs.sels) band_types.push_back(s.types);
    std::vector<w86::BandClosure> closures;
    const w86::InlineRouteStats st = w86::inline_route(
        cols, raw, bs.n, bs.m, bs.k, bs.terminal_type, band_types, cfg, closures);
    w86::print_route_line("W86_ROUTE_TOTAL", st);
    bool all_exact = true;
    if (has_arg(argc, argv, "--oracle")) {
        online59::WidthIndex59 wi;
        wi.load(cols, bs.k, bs.terminal_type);
        for (size_t b = 0; b < closures.size(); ++b) {
            const w86::OracleCompare oc = w86::compare_band_with_oracle(
                cols, raw, bs.n, bs.m, bs.k, bs.terminal_type, wi, closures[b]);
            const bool exact = oc.counts_equal && oc.records_equal && oc.groups_equal;
            all_exact = all_exact && exact;
            std::fprintf(stderr,
                "W86_ROUTE_BAND index=%zu types=%zu selected_ranks=%" PRIu64
                " base_ranks=%" PRIu64 " extra_only=%" PRIu64 " records=%" PRIu64
                " groups=%" PRIu64 " rmq_values=%" PRIu64
                " oracle_records=%" PRIu64 " oracle_groups=%" PRIu64
                " oracle_rmq_values=%" PRIu64
                " oracle_raw_lce_calls=%" PRIu64 " oracle_raw_lce_bytes=%" PRIu64
                " counts_equal=%d records_equal=%d groups_equal=%d exact=%d\n",
                b, closures[b].types.size(), closures[b].selected_ranks,
                closures[b].base_ranks, closures[b].extra_only_ranks,
                closures[b].records, closures[b].groups, closures[b].rmq_values,
                oc.oracle_records, oc.oracle_groups, oc.oracle_rmq_values,
                oc.oracle_raw_lce_calls, oc.oracle_raw_lce_bytes,
                int(oc.counts_equal), int(oc.records_equal), int(oc.groups_equal),
                int(exact));
        }
        std::fprintf(stderr, "W86_ROUTE_ORACLE all_exact=%d bands=%zu\n",
                     int(all_exact), closures.size());
    }
    w86::print_rss("W86_ROUTE_RSS");
    return (has_arg(argc, argv, "--oracle") && !all_exact) ? 1 : 0;
}

// ---- band-local emit over inline-routed rank metadata ---------------------

struct RowEdges {
    bool have_desc_first = false, have_last = false;
    w86::U first_desc_p = 0, first_desc_b = 0;
    w86::U last_p = 0, last_b = 0;
};

struct RowStreamSink {
    w86::U& rows;
    w86::U limit;
    RowEdges* edges = nullptr;
    RowStreamSink(w86::U& r, w86::U lim, RowEdges* e = nullptr) : rows(r), limit(lim), edges(e) {}
    static void unpack(const finiteemit::Row& r, w86::U& p, w86::U& h, unsigned& b) {
        p = w86::U(r.p) | (w86::U((r.tag >> 9) & 2047) << 32);
        h = w86::U(r.h) | (w86::U((r.tag >> 20) & 2047) << 32);
        b = unsigned(r.tag & 511);
        (void)h;
    }
    void put(const finiteemit::Row& r, const uint8_t*, w86::U) {
        w86::U p = 0, h = 0; unsigned b = 0;
        unpack(r, p, h, b);
        if (edges) {
            if (!edges->have_desc_first) {
                edges->have_desc_first = true; edges->first_desc_p = p; edges->first_desc_b = b;
            }
            edges->have_last = true; edges->last_p = p; edges->last_b = b;
        }
        if (rows < limit) {
            const ssize_t z = ::write(STDOUT_FILENO, &r, sizeof(r));
            if (z != ssize_t(sizeof(r))) { std::perror("write rows"); std::_Exit(1); }
        }
        ++rows;
    }
    void put(const finiteemit::Row& r) { put(r, nullptr, 0); }
    void put_sentinel(const finiteemit::Row& r) {
        if (rows < limit) {
            const ssize_t z = ::write(STDOUT_FILENO, &r, sizeof(r));
            if (z != ssize_t(sizeof(r))) { std::perror("write sentinel"); std::_Exit(1); }
        }
        ++rows;
    }
    void put_byte(unsigned) { ++rows; }
    void finish() {}
};

template<class EmitT>
static void expand_emit_stream(EmitT& emit, finiteemit::SlotArena& arena,
                               finiteemit::SlotArena& sort_tmp,
                               finiteemit::Marks& marks, w86::U limit,
                               w86::U& rows_out, bool emit_sentinel,
                               finiteemit::Span init_prev = {},
                               RowEdges* edges = nullptr) {
    using E = std::remove_reference_t<EmitT>;
    rows_out = 0;
    RowStreamSink sink(rows_out, limit, edges);
    if (emit_sentinel) sink.put_sentinel(finiteemit::row(emit.n, 0, emit.v.end_predecessor()));
    finiteemit::Span chain = init_prev;
    finiteemit::Counts total;
    for (w86::U j = 0; j < emit.plan.jobs.size() && rows_out < limit; ++j) {
        auto job = emit.plan.jobs[j];
        finiteemit::Counts c;
        emit.template order(j, job, arena.data(), sort_tmp.data(), c);
        emit.template expand<1>(j, job, arena.data(), chain, marks, sink, c, job.d);
        E::add(total, c);
        if (job.exact) chain = job.anchor;
        else if (job.d) chain = emit.span(arena[job.d - 1]);
    }
    emit.totals = total;
}

// Populate a SuperbandView (opened with build_maps=false) with the exact
// band-local rank metadata built by the inline router.
static void fill_view_from_closure(superband::SuperbandView& lv,
                                   const w86::BandClosure& bc) {
    lv.ranks.clear(); lv.sel_ranks.clear(); lv.head_ranks.clear();
    lv.ranks.resize(bc.recs.size());
    lv.sel_ranks.reserve(size_t(bc.selected_ranks));
    lv.head_ranks.reserve(lv.types.size());
    size_t ti = 0;
    w86::U sel_index = 0;
    for (size_t i = 0; i < bc.recs.size(); ++i) {
        const auto& r = bc.recs[i];
        auto& rec = lv.ranks[i];
        rec = superband::RankRec{};
        rec.rank = r.rank; rec.ordinal = r.ordinal; rec.pos = r.pos;
        rec.succ = r.succ; rec.type_id = r.type_id;
        while (ti < lv.types.size() &&
               r.rank >= lv.types[ti].head + lv.types[ti].freq) ++ti;
        if (ti < lv.types.size() && r.rank >= lv.types[ti].head) {
            online59::need(r.rank < lv.types[ti].head + lv.types[ti].freq,
                           "route_group_split");
            online59::need(bc.plcp_known[i], "route_selected_plcp_missing");
            rec.selected = true;
            rec.type_index = ti;
            rec.group_head = lv.types[ti].head;
            rec.group_end = lv.types[ti].head + lv.types[ti].freq;
            rec.sel_index = sel_index++;
            rec.plcp = bc.plcp[i];
            rec.plcp_known = true;
        }
    }
    for (const auto& t : lv.types) {
        lv.head_ranks.push_back(t.head);
        for (w86::U r = t.head; r < t.head + t.freq; ++r) lv.sel_ranks.push_back(r);
    }
    online59::need(sel_index == lv.manifest().rank_count, "route_selected_rank_count");
    lv.build_all_group_rmq();
    lv.local_control_bytes = lv.narrow_bytes();
    lv.fill_stats();
}

static int cmd_emit_inline(int argc, char** argv) {
    if (argc < 5) {
        std::fprintf(stderr,
            "emit-inline RAW COLS KEYHI_HEX --selection SEL [--key-lo HEX] "
            "[--prev-state P] [--carry-in C] [--workers N] [--grant N] "
            "[--work DIR] [--lce-page-bytes N] [--lce-credit N]\n");
        return 2;
    }
    const std::string raw = argv[1], cols = argv[2];
    const std::vector<uint8_t> hi = superband::parse_hex(argv[3]);
    const std::string sel_path = arg_after(argc, argv, "--selection");
    online59::need(!sel_path.empty(), "emit_selection_required");
    const int workers = std::max(1, std::atoi(arg_after(argc, argv, "--workers", "4").c_str()));
    const w86::U grant = std::strtoull(
        arg_after(argc, argv, "--grant", std::to_string(w86::U(1) << 30)).c_str(),
        nullptr, 10);
    const std::string work = arg_after(argc, argv, "--work", "/tmp");
    w86::InlineRouteConfig cfg;
    if (has_arg(argc, argv, "--lce-page-bytes"))
        cfg.raw_lce_page_bytes = parse_u(arg_after(argc, argv, "--lce-page-bytes"), "lce_page_bytes");
    if (has_arg(argc, argv, "--lce-credit"))
        cfg.raw_lce_credit_bytes = parse_u(arg_after(argc, argv, "--lce-credit"), "lce_credit");
    const double t0 = w86::now_s();
    superband::SelectionInput sel = superband::load_selection_file(sel_path);
    online59::need(sel.valid && !sel.types.empty(), "emit_selection_invalid");
    superband::BoundaryInput in = boundary_input_from_args(argc, argv);
    const bool have_boundary = has_arg(argc, argv, "--prev-state") ||
                               has_arg(argc, argv, "--carry-in");
    online59::need(sel.key_lo.empty() || have_boundary,
                   "inline_middle_band_requires_boundary_state");
    (void)hi;
    std::vector<std::vector<superband::TypeSel>> band_types{sel.types};
    std::vector<w86::BandClosure> closures;
    const w86::InlineRouteStats rst = w86::inline_route(
        cols, raw, sel.mf.n, sel.mf.m, sel.mf.k, sel.mf.terminal_type,
        band_types, cfg, closures);
    w86::print_route_line("W86_INLINE_ROUTE", rst);
    const double t_route = w86::now_s();
    rawview::Stop stop{nullptr, 0};
    // Open the band view WITHOUT the legacy rank-map build; the routed closure
    // supplies the exact local rank metadata instead.
    auto lvp = std::make_unique<superband::SuperbandView>(
        raw, cols, sel, stop, work.c_str(),
        have_boundary ? &in : nullptr, !sel.key_lo.empty(), false
#ifdef PFP_RANK_METADATA_CACHE
        , nullptr, nullptr
#endif
        );
    superband::SuperbandView& lv = *lvp;
    fill_view_from_closure(lv, closures[0]);
    closures.clear();
    closures.shrink_to_fit();
    const double t_view = w86::now_s();
    using LocalRoute = route64::BasicRoute<superband::SuperbandView>;
    using LocalEmit = finiteemit::EmitT<LocalRoute, superband::SuperbandView>;
    const auto& mf = lv.manifest();
    finiteemit::Span init_prev{};
    if (!sel.key_lo.empty()) {
        superband::require(in.have_prev,
                           "emit-inline middle slice needs --prev-state");
        w86::U koff = 0, klen = 0; bool kterm = false;
        lv.descriptor_span(in.prev_last_included_type, in.prev_last_included_off,
                           koff, klen, kterm);
        superband::require(superband::key_cmp(lv.vocab + koff, klen,
            in.prev_last_included_key.data(),
            w86::U(in.prev_last_included_key.size())) == 0,
            "previous state's last included key differs from its descriptor span");
        init_prev = finiteemit::Span{koff, klen, kterm};
    }
    LocalRoute ix(lv, lv.vocab, mf.n, mf.m, workers, stop);
    ix.row_total = mf.descriptor_rows;
    const w86::U budget_slots = std::max<w86::U>(1, mf.descriptor_count);
    const w86::U target = budget_slots;
    const w86::U max_slots = budget_slots;
    LocalRoute::Disjoint budget{grant, budget_slots};
    const std::string ppath = work + "/band-local-postings";
    ix.build(ppath.c_str(), target, grant, 0, &budget);
    const double t_routephase = w86::now_s();
    LocalEmit emit(ix);
    emit.plan.local_passes = true;
    emit.prepare(max_slots, grant, true, false, 0, nullptr);
    finiteemit::SlotArena arena, sort_tmp;
    arena.resize(emit.slots); sort_tmp.resize(emit.slots);
    finiteemit::Marks marks(lv.m, work.c_str());
    const double t_prepare = w86::now_s();
    w86::U rows = 0;
    RowEdges edges;
    expand_emit_stream(emit, arena, sort_tmp, marks, ~w86::U(0), rows,
                       mf.row0_included, init_prev, &edges);
    const double t_end = w86::now_s();
    if (rows != mf.rows) {
        std::fprintf(stderr, "W86_EMIT_INLINE_FAIL rows=%" PRIu64 " expected=%" PRIu64 "\n",
                     rows, mf.rows);
        return 1;
    }
    superband::require(edges.have_desc_first && edges.first_desc_b == mf.first_descriptor_row_pred,
        "emitted first descriptor row predecessor disagrees with manifest edge prediction");
    superband::require(edges.have_last && edges.last_b == mf.last_row_pred,
        "emitted last row predecessor disagrees with manifest edge prediction");
    std::fprintf(stderr,
        "SUPERBAND_EMIT_LOCAL rows=%" PRIu64 " descriptors=%" PRIu64 " bands=%" PRIu64
        " jobs=%zu slots=%" PRIu64 " target=%" PRIu64 " planned=%" PRIu64 " pages=%" PRIu64
        " local_base_pages=%" PRIu64 " refine_parents=%" PRIu64 " refine_splits=%" PRIu64
        " refine_unary=%" PRIu64 " refine_keep=%" PRIu64
        " row_base=%" PRIu64 " row_end=%" PRIu64 " run_base=%" PRIu64 " row0_included=%d"
        " view_s=%.6f route_s=%.6f prepare_s=%.6f expand_s=%.6f total_s=%.6f"
        " local_metadata_bytes=%" PRIu64 " local_scratch_bytes=%" PRIu64
        " pages_bytes=%" PRIu64 " posting_extent=%" PRIu64 " posting_peak=%" PRIu64
        " posting_wire=%" PRIu64 " arena_bytes=%" PRIu64 " marks_bytes=%" PRIu64
        " raw_lce_calls=%" PRIu64 " raw_lce_bytes=%" PRIu64 " local_lce_calls=%" PRIu64
        " outside_position_reads=%" PRIu64 " outside_prev_lcp_calls=%" PRIu64
        " sort_pairs=%" PRIu64 " sort_textcmp=%" PRIu64
        " first_desc_p=%" PRIu64 " first_desc_pred=%" PRIu64
        " last_p=%" PRIu64 " last_pred=%" PRIu64
        " scan_s=%.6f rank_map_s=%.6f edge_s=%.6f open_s=%.6f"
        " inline_route_s=%.6f inline_pass1_s=%.6f inline_pass2_s=%.6f"
        " inline_plcp_s=%.6f inline_raw_page_loads=%" PRIu64
        " inline_raw_page_bytes=%" PRIu64 " inline_lce_credit=%" PRIu64
        " paged_gate=0 parallel_gate=0 lookahead_env=0\n",
        rows, mf.descriptor_count, ix.band_count(), emit.plan.jobs.size(), emit.slots,
        target, emit.plan.jobs.size(), ix.pages.count, w86::U(lv.head_count()),
        ix.refine_parents, ix.refine_splits, ix.refine_unary, ix.refine_keep,
        mf.row_base, mf.row_end, mf.run_base, int(mf.row0_included),
        t_view - t_route, t_routephase - t_view, t_prepare - t_routephase,
        t_end - t_prepare, t_end - t0,
        lv.metadata_bytes(), lv.scratch_bytes(),
        w86::U(ix.pages.flags_mem.size + ix.pages.dir_mem.size),
        ix.posting_extent, ix.posting_peak, ix.wire,
        w86::U(2 * sizeof(finiteemit::Slot) * emit.slots),
        w86::U(finiteemit::Marks::bytes(lv.m)),
        lv.raw_lce_calls, lv.raw_lce_bytes, lv.local_lce_calls, lv.outside_position_reads,
        lv.outside_prev_lcp_calls, emit.totals.keycmp, emit.totals.textcmp,
        edges.first_desc_p, edges.first_desc_b, edges.last_p, edges.last_b,
        lv.scan_s, lv.rank_s, lv.edge_s, lv.open_s,
        rst.total_s, rst.pass1_s, rst.pass2_s, rst.plcp_s,
        rst.raw_page_loads, rst.raw_page_bytes, rst.raw_cache_credit_bytes);
    w86::print_rss("W86_EMIT_RSS");
    return 0;
}

int main(int argc, char** argv) {
    const char* g1 = std::getenv("PFP_LEXICAL_SUPERBAND");
    if (!g1 || g1[0] != '1') {
        std::fprintf(stderr, "band_local_core_lab refused: runtime gate PFP_LEXICAL_SUPERBAND=1 required\n");
        return 75;
    }
    const char* g2 = std::getenv("PFP_RANK_METADATA_CACHE");
    if (!g2 || g2[0] != '1') {
        std::fprintf(stderr, "band_local_core_lab refused: runtime gate PFP_RANK_METADATA_CACHE=1 required\n");
        return 75;
    }
    const char* g3 = std::getenv("PFP_ONLINE_RADIX_RANK");
    if (!g3 || g3[0] != '1') {
        std::fprintf(stderr, "band_local_core_lab refused: runtime gate PFP_ONLINE_RADIX_RANK=1 required\n");
        return 75;
    }
    if (argc < 2) {
        std::fprintf(stderr, "usage: band_local_core_lab route-closure|emit-inline ...\n");
        return 2;
    }
    try {
        const std::string cmd = argv[1];
        if (cmd == "route-closure") return cmd_route_closure(argc - 1, argv + 1);
        if (cmd == "emit-inline") return cmd_emit_inline(argc - 1, argv + 1);
        std::fprintf(stderr, "unknown command %s\n", cmd.c_str());
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "band_local_core_lab exception: %s\n", e.what());
        return 75;
    }
}
