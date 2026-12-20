// W87 private band-local production-fold lab.
//
// Compile (lab only):
//   g++ -O2 -std=c++20 -fopenmp -pthread -DPFP_LEXICAL_SUPERBAND \
//       -DPFP_RANK_METADATA_CACHE -DPFP_ONLINE_RADIX_RANK \
//       -I xsa/runtime -I xsa/runtime/bit6 band_local_fold_lab.cpp -o lab
// Runtime gate: PFP_LEXICAL_SUPERBAND=1 PFP_RANK_METADATA_CACHE=1
//               PFP_ONLINE_RADIX_RANK=1 (refuses exit 75 otherwise).
//
// The W87 fold routes a rank-ordered occurrence stream directly into the
// active-band local View/postings ring: no per-band closure record vector, no
// O(k) type mask and no O(m) per-band bitsets.  Routing runs in bounded rank
// chunks: each chunk materialises one rank-major active-band selected mask
// (C <= 64, one uint64 per rank) and one bounded event window, then routes the
// exact closure membership
//   need(r) = selected(r) | selected(r+1) | selected(pred(r)) | selected(pred(r+1))
// directly into the band-local View records in rank order.  PLCP is computed
// once per rank through the bounded raw LCE page cache and shared across all
// active bands.  The lab rank-order producer reads the accepted columns with
// one bounded scan per rank chunk (no temp/spool); production PFP rank/lift
// supplies the same rank-ordered events inline.
#ifndef PFP_LEXICAL_SUPERBAND
#error "band_local_fold_lab.cpp is private to the gated PFP_LEXICAL_SUPERBAND prototype"
#endif
#ifndef PFP_RANK_METADATA_CACHE
#error "band_local_fold_lab.cpp is private to the gated PFP_RANK_METADATA_CACHE prototype"
#endif
#ifndef PFP_ONLINE_RADIX_RANK
#error "band_local_fold_lab.cpp is private to the gated PFP_ONLINE_RADIX_RANK prototype"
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
#include <map>
#include <memory>
#include <string>
#include <vector>
#include <unistd.h>
#include <sys/resource.h>

namespace w87 {

using U = uint64_t;
using Big = unsigned __int128;

static double now_s() {
    return std::chrono::duration<double>(
        std::chrono::steady_clock::now().time_since_epoch()).count();
}

struct FoldEvent {
    U type_id = 0, ordinal = 0, pos = 0, succ = 0, pred_rank = 0, pred_type = 0;
    uint8_t present = 0;
};

struct FoldConfig {
    U chunk_ranks = 262144;
    U chunk_credit_bytes = 64ull << 20;
    U raw_lce_page_bytes = 4096;
    U raw_lce_credit_bytes = 64ull << 20;
    U max_active_bands = 64;
    U metadata_credit_bytes = 192ull << 30;
};

struct FoldStats {
    U bands = 0, chunk_ranks = 0, chunk_count = 0, chunks_processed = 0;
    U event_passes = 0, stream_scans = 0, stream_events = 0, stream_bytes = 0;
    U chunk_event_bytes_peak = 0, chunk_mask_bytes_peak = 0, chunk_bytes_peak = 0;
    U chunk_credit_bytes = 0, chunk_event_size = 0;
    U selected_ranks = 0, base_ranks = 0, extra_only_ranks = 0;
    U records = 0, groups = 0, rmq_values = 0;
    U metadata_bytes = 0, metadata_reserved = 0;
    U lce_calls = 0, lce_bytes = 0;
    U raw_page_loads = 0, raw_page_bytes = 0, raw_cache_bytes = 0;
    U raw_page_bytes_cfg = 0, raw_credit_bytes_cfg = 0;
    U pred_membership_probes = 0, need_bits = 0, base_bits = 0;
    double pass1_s = 0, pass2_s = 0, build_s = 0, total_s = 0;
};

struct BandTarget {
    superband::SuperbandView* lv = nullptr;
    U selected_ranks = 0, base_ranks = 0, extra_only = 0;
    U groups = 0, rmq_values = 0, records = 0;
    size_t cursor = 0;
};

static inline bool selected_type(const std::vector<superband::TypeSel>& types, U id) {
    auto it = std::lower_bound(types.begin(), types.end(), id,
        [](const superband::TypeSel& t, U x) { return t.id < x; });
    return it != types.end() && it->id == id;
}

static U mask_for_type(const std::vector<BandTarget>& targets, U id, FoldStats& st) {
    U mask = 0;
    for (size_t b = 0; b < targets.size(); ++b) {
        ++st.pred_membership_probes;
        if (selected_type(targets[b].lv->types, id)) mask |= U(1) << b;
    }
    return mask;
}

static U mask_for_rank_or_type(const std::vector<BandTarget>& targets,
                               U rank, U type_id, U lo, U hi_eff,
                               const std::vector<U>& rank_mask, FoldStats& st) {
    if (!rank) return 0;
    if (rank >= lo && rank <= hi_eff) return rank_mask[size_t(rank - lo)];
    return mask_for_type(targets, type_id, st);
}

// Fill the current chunk's rank-major active-band selected mask from each
// band's sorted selected type intervals.  Bounded by chunk_ranks * 8 B.
static void mark_band_chunk(const BandTarget& bt, size_t& cursor, unsigned b,
                            U lo, U hi_eff, std::vector<U>& rank_mask) {
    const auto& types = bt.lv->types;
    while (cursor < types.size() &&
           types[cursor].head + types[cursor].freq <= lo) ++cursor;
    size_t j = cursor;
    const U bit = U(1) << b;
    while (j < types.size() && types[j].head <= hi_eff) {
        const auto& t = types[j];
        const U end = t.head + t.freq;
        const U s = std::max(lo, t.head);
        const U e = std::min(hi_eff + 1, end);
        if (e > s) {
            for (U rr = s; rr < e; ++rr)
                rank_mask[size_t(rr - lo)] |= bit;
        }
        // Keep an interval that still covers the lookahead rank `hi_eff` so
        // the next chunk (whose lo == hi_eff) can mark it as a processed rank.
        if (end <= hi_eff) ++j;
        else break;
    }
    cursor = j;
}

// Bounded rank-order event producer for one rank chunk.  It scans the accepted
// occurrence stream once (text order) and retains only ranks in [lo, hi_eff],
// where hi_eff is hi (lookahead rank of the next chunk) except on the final
// chunk.  Production PFP rank/lift supplies these fields inline without a
// rescan; no temp file, no full rank store and no random raw access is used.
static void produce_chunk(const std::string& cols, const online59::WidthIndex59& wi,
                          U n, U m, U k, U lo, U hi_eff,
                          std::vector<FoldEvent>& ev, FoldStats& st) {
    const U span = hi_eff - lo + 1;
    ev.assign(size_t(span), FoldEvent{});
    online59::RankStream59 rs;
    rs.open(cols, wi, n, m, k);
    bool have_prev = false;
    U prev_rank = 0, prev_id = 0;
    U ev_i = 0, id = 0, r = 0, pos = 0;
    while (rs.next(id, r, pos)) {
        if (r >= lo && r <= hi_eff) {
            FoldEvent& e = ev[size_t(r - lo)];
            online59::need(!e.present, "fold_rank_duplicate");
            e.type_id = id;
            e.ordinal = ev_i;
            e.pos = pos;
            e.succ = 0;
            e.pred_rank = have_prev ? prev_rank : 0;
            e.pred_type = have_prev ? prev_id : 0;
            e.present = 1;
        }
        if (have_prev && prev_rank >= lo && prev_rank <= hi_eff) {
            FoldEvent& pe = ev[size_t(prev_rank - lo)];
            online59::need(pe.present, "fold_successor_missing");
            pe.succ = r;
        }
        prev_rank = r;
        prev_id = id;
        have_prev = true;
        ++ev_i;
    }
    rs.finish();
    online59::need(ev_i == m, "fold_stream_count");
    for (U rr = lo; rr <= hi_eff; ++rr)
        online59::need(ev[size_t(rr - lo)].present, "fold_rank_missing");
    ++st.stream_scans;
    st.stream_events += rs.events();
    st.stream_bytes += rs.bytes_read();
}

// Fused rank-ordered fold into the active-band local View ring.  Pass 1 counts
// the exact closure per band without storing masks/records; pass 2 fills each
// band-local SuperbandView directly in rank order and computes PLCP once per
// rank through the bounded raw page cache.
static FoldStats run_fold(const std::string& cols, const std::string& raw,
                          U n, U m, U k, U terminal_type,
                          const FoldConfig& cfg, std::vector<BandTarget>& targets) {
    const double t_all = now_s();
    FoldStats st;
    const size_t B = targets.size();
    online59::need(B >= 1 && B <= cfg.max_active_bands, "fold_band_count_budget");
    online59::need(m > 0 && k > 0 && terminal_type < k, "fold_geometry");
    online59::need(cfg.chunk_ranks > 0 && cfg.chunk_ranks <= (U(1) << 40),
                   "fold_chunk_geometry");
    st.bands = B;
    st.chunk_ranks = cfg.chunk_ranks;
    st.chunk_count = m / cfg.chunk_ranks + (m % cfg.chunk_ranks ? 1 : 0);
    st.chunk_credit_bytes = cfg.chunk_credit_bytes;
    st.chunk_event_size = sizeof(FoldEvent);
    st.metadata_reserved = 0;

    std::vector<U> sel_counts(B, 0), base_counts(B, 0), extra_counts(B, 0),
                   rec_counts(B, 0);
    for (size_t b = 0; b < B; ++b) {
        BandTarget& bt = targets[b];
        online59::need(bt.lv != nullptr, "fold_view_missing");
        auto& types = bt.lv->types;
        online59::need(!types.empty(), "fold_empty_selection");
        U selected = 0, groups = 0, rmqv = 0;
        U prev_id = 0, prev_head = 0;
        for (size_t ti = 0; ti < types.size(); ++ti) {
            const auto& t = types[ti];
            online59::need(t.id < k && t.freq > 0 && t.head >= 1 &&
                           t.head + t.freq - 1 <= m, "fold_type_extent");
            online59::need(ti == 0 || (t.id > prev_id && t.head > prev_head),
                           "fold_type_order");
            selected += t.freq;
            groups += 1;
            rmqv += 2 * online59::next_pow2_59(t.freq);
            prev_id = t.id;
            prev_head = t.head;
        }
        bt.selected_ranks = selected;
        bt.groups = groups;
        bt.rmq_values = rmqv;
        bt.base_ranks = bt.extra_only = bt.records = 0;
        bt.cursor = 0;
        sel_counts[b] = selected;
        st.selected_ranks += selected;
        st.groups += groups;
        st.rmq_values += rmqv;
    }

    online59::WidthIndex59 wi;
    wi.load(cols, k, terminal_type);
    std::vector<FoldEvent> ev;
    std::vector<U> rank_mask;

    auto describe_chunk = [&](U c, U& lo, U& hi_excl, U& hi_eff,
                              U& nranks, U& span) {
        lo = c * cfg.chunk_ranks + 1;
        hi_excl = std::min<U>(m + 1, lo + cfg.chunk_ranks);
        nranks = hi_excl - lo;
        hi_eff = (hi_excl <= m) ? hi_excl : m;
        span = hi_eff - lo + 1;
    };

    auto check_credit = [&](U span) {
        const Big need = Big(span) * sizeof(FoldEvent) + Big(span) * sizeof(U);
        online59::need(need <= Big(cfg.chunk_credit_bytes), "rank_chunk_credit");
        st.chunk_event_bytes_peak = std::max<U>(st.chunk_event_bytes_peak,
                                                U(span) * sizeof(FoldEvent));
        st.chunk_mask_bytes_peak = std::max<U>(st.chunk_mask_bytes_peak,
                                               U(span) * sizeof(U));
        st.chunk_bytes_peak = std::max<U>(st.chunk_bytes_peak,
            U(span) * sizeof(FoldEvent) + U(span) * sizeof(U));
    };

    auto compute_need = [&](size_t i, U lo, U hi_eff, U span,
                            const std::vector<U>& mask,
                            const std::vector<FoldEvent>& events,
                            U& need, U& base) {
        const U cur = mask[i];
        const bool has_next = (i + 1 < size_t(span));
        const U nxt = has_next ? mask[i + 1] : 0;
        const FoldEvent& e = events[i];
        const U pred = mask_for_rank_or_type(targets, e.pred_rank, e.pred_type,
                                             lo, hi_eff, mask, st);
        U pred_next = 0;
        if (has_next) {
            const FoldEvent& ne = events[i + 1];
            pred_next = mask_for_rank_or_type(targets, ne.pred_rank,
                                              ne.pred_type, lo, hi_eff, mask, st);
        }
        need = cur | nxt | pred | pred_next;
        base = cur | nxt;
    };

    // ---- pass 1: exact per-band closure counts, no record/mask retention ----
    const double t1 = now_s();
    st.event_passes = 1;
    std::vector<size_t> mask_cursor(B, 0);
    for (U c = 0; c < st.chunk_count; ++c) {
        U lo = 0, hi_excl = 0, hi_eff = 0, nranks = 0, span = 0;
        describe_chunk(c, lo, hi_excl, hi_eff, nranks, span);
        check_credit(span);
        produce_chunk(cols, wi, n, m, k, lo, hi_eff, ev, st);
        rank_mask.assign(size_t(span), 0);
        for (size_t b = 0; b < B; ++b)
            mark_band_chunk(targets[b], mask_cursor[b], unsigned(b),
                            lo, hi_eff, rank_mask);
        for (U i = 0; i < nranks; ++i) {
            U need = 0, base = 0;
            compute_need(size_t(i), lo, hi_eff, span, rank_mask, ev, need, base);
            st.need_bits += U(__builtin_popcountll(need));
            st.base_bits += U(__builtin_popcountll(base));
            U x = need;
            while (x) {
                const unsigned b = unsigned(__builtin_ctzll(x));
                ++rec_counts[b];
                if ((base >> b) & 1) ++base_counts[b];
                else ++extra_counts[b];
                x &= x - 1;
            }
        }
        ++st.chunks_processed;
    }
    st.pass1_s = now_s() - t1;

    for (size_t b = 0; b < B; ++b) {
        targets[b].records = rec_counts[b];
        targets[b].base_ranks = base_counts[b];
        targets[b].extra_only = extra_counts[b];
        st.records += rec_counts[b];
        st.base_ranks += base_counts[b];
        st.extra_only_ranks += extra_counts[b];
        online59::need(sel_counts[b] <= base_counts[b] &&
                       base_counts[b] + extra_counts[b] == rec_counts[b],
                       "fold_count_partition");
    }

    // Reserve the exact band-local View capacities (no closure vector).
    for (size_t b = 0; b < B; ++b) {
        BandTarget& bt = targets[b];
        auto& lv = *bt.lv;
        lv.ranks.clear();
        lv.sel_ranks.clear();
        lv.head_ranks.clear();
        lv.group_rmq_refs.clear();
        lv.group_rmq_data.clear();
        lv.ranks.reserve(size_t(bt.records));
        lv.sel_ranks.reserve(size_t(bt.selected_ranks));
        lv.head_ranks.reserve(lv.types.size());
        for (const auto& t : lv.types) lv.head_ranks.push_back(t.head);
        const U rmqv = lv.total_group_rmq_values();
        online59::need(rmqv == bt.rmq_values, "fold_rmq_total");
        lv.group_rmq_refs.assign(lv.types.size(), superband::SuperbandView::GroupRmqRef{});
        lv.group_rmq_data.reserve(size_t(rmqv));
        bt.cursor = 0;
        const U meta = lv.narrow_bytes();
        bt.lv->local_control_bytes = meta;
        st.metadata_reserved += meta;
        online59::need(st.metadata_reserved <= cfg.metadata_credit_bytes,
                       "fold_metadata_credit");
    }

    // ---- pass 2: route directly into each band-local View in rank order ----
    const double t2 = now_s();
    st.event_passes = 2;
    online59::StreamWriteStats61 rawst;
    online59::RawPageCache61 cache;
    cache.open(raw, n, cfg.raw_lce_page_bytes, cfg.raw_lce_credit_bytes, rawst);
    U prev_need = 0, prev_pos = 0, prev_rank = 0;
    std::fill(mask_cursor.begin(), mask_cursor.end(), 0);
    for (U c = 0; c < st.chunk_count; ++c) {
        U lo = 0, hi_excl = 0, hi_eff = 0, nranks = 0, span = 0;
        describe_chunk(c, lo, hi_excl, hi_eff, nranks, span);
        check_credit(span);
        produce_chunk(cols, wi, n, m, k, lo, hi_eff, ev, st);
        rank_mask.assign(size_t(span), 0);
        for (size_t b = 0; b < B; ++b)
            mark_band_chunk(targets[b], mask_cursor[b], unsigned(b),
                            lo, hi_eff, rank_mask);
        for (U i = 0; i < nranks; ++i) {
            const U r = lo + i;
            const FoldEvent& e = ev[size_t(i)];
            U need = 0, base = 0;
            compute_need(size_t(i), lo, hi_eff, span, rank_mask, ev, need, base);
            const bool pair = r > 1 && (need & prev_need) != 0;
            U plcp_val = 0;
            if (pair) {
                if (prev_pos == e.pos) plcp_val = n - e.pos;
                else plcp_val = cache.lce(e.pos, prev_pos, st.lce_calls, st.lce_bytes);
                online59::need(plcp_val <= n, "fold_plcp_extent");
            }
            const U selected_mask = rank_mask[size_t(i)];
            U x = need;
            while (x) {
                const unsigned b = unsigned(__builtin_ctzll(x));
                const U bit = U(1) << b;
                BandTarget& bt = targets[b];
                auto& lv = *bt.lv;
                const bool sel = (selected_mask & bit) != 0;
                auto& types = lv.types;
                size_t& ci = bt.cursor;
                while (ci < types.size() &&
                       types[ci].head + types[ci].freq <= r) ++ci;
                superband::RankRec rec;
                rec.rank = r;
                rec.ordinal = e.ordinal;
                rec.pos = e.pos;
                rec.succ = e.succ;
                rec.type_id = e.type_id;
                const bool known = (r == 1) || ((prev_need & bit) != 0);
                if (sel) {
                    online59::need(ci < types.size() && types[ci].head <= r &&
                                   r < types[ci].head + types[ci].freq,
                                   "fold_selected_group_missing");
                    online59::need(types[ci].id == e.type_id,
                                   "fold_selected_type_mismatch");
                    rec.selected = true;
                    rec.type_index = ci;
                    rec.group_head = types[ci].head;
                    rec.group_end = types[ci].head + types[ci].freq;
                    rec.sel_index = lv.sel_ranks.size();
                    lv.sel_ranks.push_back(r);
                    online59::need(known, "fold_selected_plcp_missing");
                    rec.plcp = plcp_val;
                    rec.plcp_known = true;
                } else if (known) {
                    rec.plcp = plcp_val;
                    rec.plcp_known = true;
                }
                lv.ranks.push_back(rec);
                x &= x - 1;
            }
            prev_need = need;
            prev_pos = e.pos;
            prev_rank = r;
        }
        ++st.chunks_processed;
    }
    (void)prev_rank;
    st.pass2_s = now_s() - t2;
    st.raw_page_loads = cache.page_loads();
    st.raw_page_bytes = cache.page_bytes_read();
    st.raw_cache_bytes = cache.cache_bytes();
    st.raw_page_bytes_cfg = cfg.raw_lce_page_bytes;
    st.raw_credit_bytes_cfg = cfg.raw_lce_credit_bytes;

    // ---- finalize each local View: exact group RMQ, metadata bytes ----
    const double tb = now_s();
    st.metadata_bytes = 0;
    for (size_t b = 0; b < B; ++b) {
        BandTarget& bt = targets[b];
        auto& lv = *bt.lv;
        online59::need(lv.ranks.size() == bt.records, "fold_record_count");
        if (lv.sel_ranks.size() != bt.selected_ranks) {
            char detail[128];
            std::snprintf(detail, sizeof detail, "band=%zu got=%zu want=%" PRIu64,
                          b, lv.sel_ranks.size(), bt.selected_ranks);
            online59::need(false, "fold_selected_rank_count", detail);
        }
        for (size_t i = 0; i < lv.ranks.size(); ++i) {
            const auto& rec = lv.ranks[i];
            online59::need(rec.rank >= 1 && rec.rank <= m &&
                           rec.ordinal < m && rec.pos < n && rec.succ <= m &&
                           rec.type_id < k, "fold_record_extent");
            online59::need(i == 0 || lv.ranks[i - 1].rank < rec.rank,
                           "fold_record_rank_order");
        }
        lv.build_all_group_rmq();
        online59::need(lv.group_rmq_data.size() == bt.rmq_values,
                       "fold_group_rmq_values");
        lv.local_control_bytes = lv.narrow_bytes();
        lv.fill_stats();
        st.metadata_bytes += lv.local_control_bytes;
    }
    st.build_s = now_s() - tb;
    st.total_s = now_s() - t_all;
    return st;
}

struct OracleCompare {
    bool counts_equal = false, records_equal = false, groups_equal = false;
    U oracle_records = 0, oracle_groups = 0, oracle_rmq_values = 0;
    U oracle_raw_lce_calls = 0, oracle_raw_lce_bytes = 0;
};

static OracleCompare compare_view_with_oracle(
    const std::string& cols, const std::string& raw, U n, U m, U k,
    U terminal_type, const online59::WidthIndex59& wi,
    const BandTarget& bt) {
    const auto& lv = *bt.lv;
    std::vector<online59::UnionType59> utypes;
    utypes.reserve(lv.types.size());
    for (const auto& t : lv.types) utypes.push_back({t.id, t.head, t.freq});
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
        bt.selected_ranks == ost.selected_ranks &&
        bt.base_ranks == ost.base_ranks &&
        bt.extra_only == ost.extra_only_ranks &&
        bt.records == ost.records && lv.ranks.size() == ost.records &&
        bt.groups == ost.groups && bt.rmq_values == ost.rmq_values;
    oc.records_equal = orecs.size() == lv.ranks.size();
    if (oc.records_equal) {
        for (size_t i = 0; i < orecs.size(); ++i) {
            const auto& a = orecs[i];
            const auto& v = lv.ranks[i];
            if (a.rank != v.rank || a.ordinal != v.ordinal ||
                a.position != v.pos || a.successor != v.succ ||
                a.type_id != v.type_id || a.plcp_valid != v.plcp_known ||
                (a.plcp_valid && a.plcp != v.plcp)) {
                oc.records_equal = false;
                break;
            }
        }
    }
    const U fb = rankcache::field_bytes_for(n, m, k, terminal_type);
    const U oracle_sentinel = rankcache::plcp_sentinel(fb);
    oc.groups_equal = ogroups.size() == lv.types.size() &&
                      lv.group_rmq_refs.size() == lv.types.size();
    if (oc.groups_equal) {
        for (size_t ti = 0; ti < lv.types.size(); ++ti) {
            const auto& t = lv.types[ti];
            const auto& g = ogroups[ti];
            if (g.type_id != t.id || g.head != t.head || g.freq != t.freq) {
                oc.groups_equal = false;
                break;
            }
            const auto& ref = lv.group_rmq_refs[ti];
            if (!ref.base || ref.off + 2 * ref.base > lv.group_rmq_data.size() ||
                g.tree.size() != 2 * ref.base) {
                oc.groups_equal = false;
                break;
            }
            for (size_t q = 0; q < g.tree.size(); ++q) {
                const U want = g.tree[q] == oracle_sentinel ? UINT64_MAX : g.tree[q];
                if (lv.group_rmq_data[size_t(ref.off) + q] != want) {
                    oc.groups_equal = false;
                    break;
                }
            }
            if (!oc.groups_equal) break;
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

static void print_fold_line(const char* tag, const FoldStats& st) {
    std::fprintf(stderr,
        "%s bands=%" PRIu64 " chunk_ranks=%" PRIu64 " chunk_count=%" PRIu64
        " chunks_processed=%" PRIu64 " event_passes=%" PRIu64 " stream_scans=%" PRIu64
        " stream_events=%" PRIu64 " stream_bytes=%" PRIu64
        " chunk_event_bytes_peak=%" PRIu64 " chunk_mask_bytes_peak=%" PRIu64
        " chunk_bytes_peak=%" PRIu64 " chunk_credit_bytes=%" PRIu64
        " chunk_event_size=%" PRIu64
        " selected_ranks=%" PRIu64 " base_ranks=%" PRIu64 " extra_only=%" PRIu64
        " records=%" PRIu64 " groups=%" PRIu64 " rmq_values=%" PRIu64
        " metadata_bytes=%" PRIu64 " metadata_reserved=%" PRIu64
        " lce_calls=%" PRIu64 " lce_bytes=%" PRIu64
        " raw_page_loads=%" PRIu64 " raw_page_bytes=%" PRIu64
        " raw_cache_bytes=%" PRIu64 " raw_page_bytes_cfg=%" PRIu64
        " raw_credit_bytes_cfg=%" PRIu64
        " pred_membership_probes=%" PRIu64 " need_bits=%" PRIu64 " base_bits=%" PRIu64
        " pass1_s=%.6f pass2_s=%.6f build_s=%.6f total_s=%.6f\n",
        tag, st.bands, st.chunk_ranks, st.chunk_count, st.chunks_processed,
        st.event_passes, st.stream_scans, st.stream_events, st.stream_bytes,
        st.chunk_event_bytes_peak, st.chunk_mask_bytes_peak, st.chunk_bytes_peak,
        st.chunk_credit_bytes, st.chunk_event_size, st.selected_ranks,
        st.base_ranks, st.extra_only_ranks, st.records, st.groups, st.rmq_values,
        st.metadata_bytes, st.metadata_reserved, st.lce_calls, st.lce_bytes,
        st.raw_page_loads, st.raw_page_bytes, st.raw_cache_bytes,
        st.raw_page_bytes_cfg, st.raw_credit_bytes_cfg,
        st.pred_membership_probes, st.need_bits, st.base_bits,
        st.pass1_s, st.pass2_s, st.build_s, st.total_s);
}

} // namespace w87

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
static w87::U parse_u(const std::string& s, const char* what) {
    online59::need(!s.empty(), "invalid_control", what);
    w87::U x = 0;
    for (char c : s) {
        online59::need(c >= '0' && c <= '9', "invalid_control", what);
        const w87::U d = w87::U(c - '0');
        online59::need(x <= (UINT64_MAX - d) / 10, "invalid_control", what);
        x = x * 10 + d;
    }
    return x;
}

static w87::FoldConfig parse_fold_cfg(int argc, char** argv) {
    w87::FoldConfig cfg;
    if (has_arg(argc, argv, "--chunk-ranks"))
        cfg.chunk_ranks = parse_u(arg_after(argc, argv, "--chunk-ranks"), "chunk_ranks");
    if (has_arg(argc, argv, "--chunk-credit"))
        cfg.chunk_credit_bytes = parse_u(arg_after(argc, argv, "--chunk-credit"), "chunk_credit");
    if (has_arg(argc, argv, "--lce-page-bytes"))
        cfg.raw_lce_page_bytes = parse_u(arg_after(argc, argv, "--lce-page-bytes"), "lce_page_bytes");
    if (has_arg(argc, argv, "--lce-credit"))
        cfg.raw_lce_credit_bytes = parse_u(arg_after(argc, argv, "--lce-credit"), "lce_credit");
    if (has_arg(argc, argv, "--max-bands"))
        cfg.max_active_bands = parse_u(arg_after(argc, argv, "--max-bands"), "max_bands");
    if (has_arg(argc, argv, "--metadata-credit"))
        cfg.metadata_credit_bytes = parse_u(arg_after(argc, argv, "--metadata-credit"), "metadata_credit");
    return cfg;
}

struct BandGeometry {
    w87::U n = 0, m = 0, k = 0, terminal_type = 0;
};

static int cmd_route_fold(int argc, char** argv) {
    if (argc < 4) {
        std::fprintf(stderr,
            "route-fold COLS --raw RAW --selection SEL [SEL ...] [--oracle] "
            "[--chunk-ranks N] [--chunk-credit N] [--lce-page-bytes N] "
            "[--lce-credit N] [--max-bands N] [--metadata-credit N] [--work DIR]\n");
        return 2;
    }
    const std::string cols = argv[1];
    const std::string raw = arg_after(argc, argv, "--raw");
    online59::need(!raw.empty(), "fold_raw_required");
    const std::vector<std::string> sels = args_after(argc, argv, "--selection");
    online59::need(!sels.empty(), "fold_selection_required");
    const std::string work = arg_after(argc, argv, "--work", "/tmp");
    w87::FoldConfig cfg = parse_fold_cfg(argc, argv);
    rawview::Stop stop{nullptr, 0};
    std::vector<std::unique_ptr<superband::SuperbandView>> views;
    std::vector<w87::BandTarget> targets;
    BandGeometry geo;
    for (size_t i = 0; i < sels.size(); ++i) {
        superband::SelectionInput sel = superband::load_selection_file(sels[i]);
        online59::need(sel.valid && !sel.types.empty(), "fold_selection_invalid");
        if (i == 0) {
            geo.n = sel.mf.n; geo.m = sel.mf.m; geo.k = sel.mf.k;
            geo.terminal_type = sel.mf.terminal_type;
        } else {
            online59::need(sel.mf.n == geo.n && sel.mf.m == geo.m &&
                           sel.mf.k == geo.k &&
                           sel.mf.terminal_type == geo.terminal_type,
                           "fold_selection_geometry");
        }
        auto lv = std::make_unique<superband::SuperbandView>(
            raw, cols, sel, stop, work.c_str(), nullptr, false, false
#ifdef PFP_RANK_METADATA_CACHE
            , nullptr, nullptr
#endif
            );
        w87::BandTarget bt;
        bt.lv = lv.get();
        views.push_back(std::move(lv));
        targets.push_back(bt);
    }
    const w87::FoldStats st = w87::run_fold(
        cols, raw, geo.n, geo.m, geo.k, geo.terminal_type, cfg, targets);
    w87::print_fold_line("W87_FOLD_TOTAL", st);
    for (size_t b = 0; b < targets.size(); ++b) {
        const w87::BandTarget& bt = targets[b];
        std::fprintf(stderr,
            "W87_FOLD_BAND index=%zu types=%zu selected_ranks=%" PRIu64
            " base_ranks=%" PRIu64 " extra_only=%" PRIu64 " records=%" PRIu64
            " groups=%" PRIu64 " rmq_values=%" PRIu64 " metadata_bytes=%" PRIu64 "\n",
            b, bt.lv->types.size(), bt.selected_ranks, bt.base_ranks,
            bt.extra_only, bt.records, bt.groups, bt.rmq_values,
            bt.lv->local_control_bytes);
    }
    bool all_exact = true;
    if (has_arg(argc, argv, "--oracle")) {
        online59::WidthIndex59 wi;
        wi.load(cols, geo.k, geo.terminal_type);
        for (size_t b = 0; b < targets.size(); ++b) {
            const w87::OracleCompare oc = w87::compare_view_with_oracle(
                cols, raw, geo.n, geo.m, geo.k, geo.terminal_type, wi, targets[b]);
            const bool exact = oc.counts_equal && oc.records_equal && oc.groups_equal;
            all_exact = all_exact && exact;
            std::fprintf(stderr,
                "W87_FOLD_ORACLE_BAND index=%zu types=%zu selected_ranks=%" PRIu64
                " base_ranks=%" PRIu64 " extra_only=%" PRIu64 " records=%" PRIu64
                " groups=%" PRIu64 " rmq_values=%" PRIu64
                " oracle_records=%" PRIu64 " oracle_groups=%" PRIu64
                " oracle_rmq_values=%" PRIu64
                " oracle_raw_lce_calls=%" PRIu64 " oracle_raw_lce_bytes=%" PRIu64
                " counts_equal=%d records_equal=%d groups_equal=%d exact=%d\n",
                b, targets[b].lv->types.size(), targets[b].selected_ranks,
                targets[b].base_ranks, targets[b].extra_only, targets[b].records,
                targets[b].groups, targets[b].rmq_values, oc.oracle_records,
                oc.oracle_groups, oc.oracle_rmq_values, oc.oracle_raw_lce_calls,
                oc.oracle_raw_lce_bytes, int(oc.counts_equal),
                int(oc.records_equal), int(oc.groups_equal), int(exact));
        }
        std::fprintf(stderr, "W87_FOLD_ORACLE all_exact=%d bands=%zu\n",
                     int(all_exact), targets.size());
    }
    w87::print_rss("W87_FOLD_RSS");
    return (has_arg(argc, argv, "--oracle") && !all_exact) ? 1 : 0;
}

// ---- band-local emit over the directly folded View ------------------------

struct RowEdges {
    bool have_desc_first = false, have_last = false;
    w87::U first_desc_p = 0, first_desc_b = 0;
    w87::U last_p = 0, last_b = 0;
};

struct RowStreamSink {
    w87::U& rows;
    w87::U limit;
    RowEdges* edges = nullptr;
    RowStreamSink(w87::U& r, w87::U lim, RowEdges* e = nullptr) : rows(r), limit(lim), edges(e) {}
    static void unpack(const finiteemit::Row& r, w87::U& p, w87::U& h, unsigned& b) {
        p = w87::U(r.p) | (w87::U((r.tag >> 9) & 2047) << 32);
        h = w87::U(r.h) | (w87::U((r.tag >> 20) & 2047) << 32);
        b = unsigned(r.tag & 511);
        (void)h;
    }
    void put(const finiteemit::Row& r, const uint8_t*, w87::U) {
        w87::U p = 0, h = 0; unsigned b = 0;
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
                               finiteemit::Marks& marks, w87::U limit,
                               w87::U& rows_out, bool emit_sentinel,
                               finiteemit::Span init_prev = {},
                               RowEdges* edges = nullptr) {
    using E = std::remove_reference_t<EmitT>;
    rows_out = 0;
    RowStreamSink sink(rows_out, limit, edges);
    if (emit_sentinel) sink.put_sentinel(finiteemit::row(emit.n, 0, emit.v.end_predecessor()));
    finiteemit::Span chain = init_prev;
    finiteemit::Counts total;
    for (w87::U j = 0; j < emit.plan.jobs.size() && rows_out < limit; ++j) {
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

static int cmd_emit_fold(int argc, char** argv) {
    if (argc < 5) {
        std::fprintf(stderr,
            "emit-fold RAW COLS KEYHI_HEX --selection SEL [--key-lo HEX] "
            "[--prev-state P] [--carry-in C] [--workers N] [--grant N] "
            "[--work DIR] [--chunk-ranks N] [--chunk-credit N] "
            "[--lce-page-bytes N] [--lce-credit N] [--metadata-credit N]\n");
        return 2;
    }
    const std::string raw = argv[1], cols = argv[2];
    const std::vector<uint8_t> hi = superband::parse_hex(argv[3]);
    const std::string sel_path = arg_after(argc, argv, "--selection");
    online59::need(!sel_path.empty(), "fold_selection_required");
    const int workers = std::max(1, std::atoi(arg_after(argc, argv, "--workers", "4").c_str()));
    const w87::U grant = std::strtoull(
        arg_after(argc, argv, "--grant", std::to_string(w87::U(1) << 30)).c_str(),
        nullptr, 10);
    const std::string work = arg_after(argc, argv, "--work", "/tmp");
    w87::FoldConfig cfg = parse_fold_cfg(argc, argv);
    const double t0 = w87::now_s();
    superband::SelectionInput sel = superband::load_selection_file(sel_path);
    online59::need(sel.valid && !sel.types.empty(), "fold_selection_invalid");
    superband::BoundaryInput in = boundary_input_from_args(argc, argv);
    const bool have_boundary = has_arg(argc, argv, "--prev-state") ||
                               has_arg(argc, argv, "--carry-in");
    online59::need(sel.key_lo.empty() || have_boundary,
                   "fold_middle_band_requires_boundary_state");
    (void)hi;
    rawview::Stop stop{nullptr, 0};
    // Open the band view WITHOUT the legacy rank-map build; the direct fold
    // fills the exact band-local rank metadata in rank order.
    auto lvp = std::make_unique<superband::SuperbandView>(
        raw, cols, sel, stop, work.c_str(),
        have_boundary ? &in : nullptr, !sel.key_lo.empty(), false
#ifdef PFP_RANK_METADATA_CACHE
        , nullptr, nullptr
#endif
        );
    superband::SuperbandView& lv = *lvp;
    std::vector<w87::BandTarget> targets(1);
    targets[0].lv = lvp.get();
    const w87::FoldStats fst = w87::run_fold(
        cols, raw, sel.mf.n, sel.mf.m, sel.mf.k, sel.mf.terminal_type,
        cfg, targets);
    w87::print_fold_line("W87_EMIT_FOLD", fst);
    const double t_route = w87::now_s();
    using LocalRoute = route64::BasicRoute<superband::SuperbandView>;
    using LocalEmit = finiteemit::EmitT<LocalRoute, superband::SuperbandView>;
    const auto& mf = lv.manifest();
    finiteemit::Span init_prev{};
    if (!sel.key_lo.empty()) {
        superband::require(in.have_prev,
                           "emit-fold middle slice needs --prev-state");
        w87::U koff = 0, klen = 0; bool kterm = false;
        lv.descriptor_span(in.prev_last_included_type, in.prev_last_included_off,
                           koff, klen, kterm);
        superband::require(superband::key_cmp(lv.vocab + koff, klen,
            in.prev_last_included_key.data(),
            w87::U(in.prev_last_included_key.size())) == 0,
            "previous state's last included key differs from its descriptor span");
        init_prev = finiteemit::Span{koff, klen, kterm};
    }
    LocalRoute ix(lv, lv.vocab, mf.n, mf.m, workers, stop);
    ix.row_total = mf.descriptor_rows;
    const w87::U budget_slots = std::max<w87::U>(1, mf.descriptor_count);
    const w87::U target = budget_slots;
    const w87::U max_slots = budget_slots;
    LocalRoute::Disjoint budget{grant, budget_slots};
    const std::string ppath = work + "/band-local-postings";
    ix.build(ppath.c_str(), target, grant, 0, &budget);
    const double t_routephase = w87::now_s();
    LocalEmit emit(ix);
    emit.plan.local_passes = true;
    emit.prepare(max_slots, grant, true, false, 0, nullptr);
    finiteemit::SlotArena arena, sort_tmp;
    arena.resize(emit.slots); sort_tmp.resize(emit.slots);
    finiteemit::Marks marks(lv.m, work.c_str());
    const double t_prepare = w87::now_s();
    w87::U rows = 0;
    RowEdges edges;
    expand_emit_stream(emit, arena, sort_tmp, marks, ~w87::U(0), rows,
                       mf.row0_included, init_prev, &edges);
    const double t_end = w87::now_s();
    if (rows != mf.rows) {
        std::fprintf(stderr, "W87_EMIT_FOLD_FAIL rows=%" PRIu64 " expected=%" PRIu64 "\n",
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
        " fold_total_s=%.6f fold_pass1_s=%.6f fold_pass2_s=%.6f"
        " fold_chunk_bytes_peak=%" PRIu64 " fold_stream_scans=%" PRIu64
        " fold_lce_calls=%" PRIu64 " fold_lce_bytes=%" PRIu64
        " fold_lce_credit=%" PRIu64 " paged_gate=0 parallel_gate=0 lookahead_env=0\n",
        rows, mf.descriptor_count, ix.band_count(), emit.plan.jobs.size(), emit.slots,
        target, emit.plan.jobs.size(), ix.pages.count, w87::U(lv.head_count()),
        ix.refine_parents, ix.refine_splits, ix.refine_unary, ix.refine_keep,
        mf.row_base, mf.row_end, mf.run_base, int(mf.row0_included),
        t_route - t0, t_routephase - t_route, t_prepare - t_routephase,
        t_end - t_prepare, t_end - t0,
        lv.metadata_bytes(), lv.scratch_bytes(),
        w87::U(ix.pages.flags_mem.size + ix.pages.dir_mem.size),
        ix.posting_extent, ix.posting_peak, ix.wire,
        w87::U(2 * sizeof(finiteemit::Slot) * emit.slots),
        w87::U(finiteemit::Marks::bytes(lv.m)),
        lv.raw_lce_calls, lv.raw_lce_bytes, lv.local_lce_calls, lv.outside_position_reads,
        lv.outside_prev_lcp_calls, emit.totals.keycmp, emit.totals.textcmp,
        edges.first_desc_p, edges.first_desc_b, edges.last_p, edges.last_b,
        lv.scan_s, lv.rank_s, lv.edge_s, lv.open_s,
        fst.total_s, fst.pass1_s, fst.pass2_s, fst.chunk_bytes_peak,
        fst.stream_scans, fst.lce_calls, fst.lce_bytes, fst.raw_credit_bytes_cfg);
    w87::print_rss("W87_EMIT_RSS");
    return 0;
}

int main(int argc, char** argv) {
    const char* g1 = std::getenv("PFP_LEXICAL_SUPERBAND");
    if (!g1 || g1[0] != '1') {
        std::fprintf(stderr, "band_local_fold_lab refused: runtime gate PFP_LEXICAL_SUPERBAND=1 required\n");
        return 75;
    }
    const char* g2 = std::getenv("PFP_RANK_METADATA_CACHE");
    if (!g2 || g2[0] != '1') {
        std::fprintf(stderr, "band_local_fold_lab refused: runtime gate PFP_RANK_METADATA_CACHE=1 required\n");
        return 75;
    }
    const char* g3 = std::getenv("PFP_ONLINE_RADIX_RANK");
    if (!g3 || g3[0] != '1') {
        std::fprintf(stderr, "band_local_fold_lab refused: runtime gate PFP_ONLINE_RADIX_RANK=1 required\n");
        return 75;
    }
    if (argc < 2) {
        std::fprintf(stderr, "usage: band_local_fold_lab route-fold|emit-fold ...\n");
        return 2;
    }
    try {
        const std::string cmd = argv[1];
        if (cmd == "route-fold") return cmd_route_fold(argc - 1, argv + 1);
        if (cmd == "emit-fold") return cmd_emit_fold(argc - 1, argv + 1);
        std::fprintf(stderr, "unknown command %s\n", cmd.c_str());
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "band_local_fold_lab exception: %s\n", e.what());
        return 75;
    }
}
