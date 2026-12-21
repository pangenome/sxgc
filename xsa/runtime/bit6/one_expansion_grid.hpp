// Unconditional default production path since W56 (compiled under -DONE_EXPANSION_PROTOTYPE in every ordinary build).
//
// Order-integrated exact descriptor-grid accumulation for the retained
// production schedule (W7 Phase A).  This is the production-side adaptation of
// the W6 optimized descriptor-grid prototype:
//
//   * descriptor symbols are cached in the unused upper Slot.code bits when
//     Emit::pair && payload <= 56 (Slot stays 24 bytes, comparator untouched);
//   * positive-offset singleton descriptors collapse to one constant interval;
//   * offset-zero singletons and equal-key unions collapse when the explicit
//     homogeneity certificate certifies them, otherwise a sorted successor
//     merge yields the exact occurrence symbol sequence;
//   * exact/rank-window jobs are an explicit unsupported/fallback case for the
//     prototype (never silently skipped as if they were empty);
//   * the grid tracks first/last run fields, per-symbol run/byte seeds for
//     m12/m13, exact run boundary TailRefs (head/tail position, top/interior
//     LCP) and the middle-run DirectGroupScan seed fields, and performs ZERO
//     sampled-tail position reads;
//   * homogeneous tie endpoint successor probes and second-tail probes are
//     charged explicitly.
//
// Under the W11 gate a supported range uses this derived summary as the
// primary Wires source; unsupported/exact ranges fall back to the existing
// Wires expansion, and ONE_EXPANSION_VERIFY_WIRES checks field equality.
#pragma once
#include "descriptor_grid.hpp"
#include "range_summary.hpp"

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <ctime>
#include <queue>
#include <thread>
#include <vector>

namespace one_expansion {
using U = uint64_t;

struct OrderCacheStats {
    U cached_descriptors = 0;
    U monotonic_checks = 0;
    U verify_jobs = 0, verify_descriptors = 0, verify_mismatches = 0;
    void add(const OrderCacheStats& o) {
        cached_descriptors += o.cached_descriptors;
        monotonic_checks += o.monotonic_checks;
        verify_jobs += o.verify_jobs;
        verify_descriptors += o.verify_descriptors;
        verify_mismatches += o.verify_mismatches;
    }
};

struct Cert {
    std::vector<uint8_t> code;
    std::vector<uint8_t> mixed;
    std::array<uint16_t, 256> raw{};
    U ops = 0, build_after_head = 0, bytes = 0;
    double cpu = 0;
};

struct Counters {
    U pos_singletons = 0, pos_singleton_mass = 0;
    U zero_singletons = 0, zero_singleton_mass = 0;
    U zero_homog_singletons = 0, zero_homog_mass = 0;
    U zero_mixed_singletons = 0, zero_mixed_mass = 0;
    U ties = 0, tie_desc = 0, tie_mass = 0;
    U homog_ties = 0, homog_tie_desc = 0, homog_tie_mass = 0;
    U mixed_ties = 0, mixed_tie_desc = 0, mixed_tie_mass = 0;
    U exact_jobs = 0, exact_desc = 0, exact_mass = 0;
    U pos_desc_symbol_probes = 0;
    U tie_desc_symbol_probes = 0;
    U zero_occ_probes = 0;
    U tie_occ_symbol_probes = 0;
    U successor_reads = 0;
    U after_head_calls = 0, span_calls = 0, group_suffix_calls = 0, heap_ops = 0;
    U slot_symbol_cache_reads = 0;
    U cache_verify_probes = 0, cache_verify_mismatches = 0;
    U sampled_tail_position_reads = 0;
    U run_seam_calls = 0;
    U run_position_reads = 0;
    U run_lce_calls = 0;
    U run_prev_lcp_calls = 0;
    U homog_tie_endpoint_successor_probes = 0;
    U homog_tie_second_tail_probes = 0;
    U run_seam_slot_cached = 0;
    U sweep_witness_raises = 0;

    U view_ops() const {
        return pos_desc_symbol_probes + tie_desc_symbol_probes + zero_occ_probes +
               tie_occ_symbol_probes + successor_reads;
    }
    void add(const Counters& o) {
        pos_singletons += o.pos_singletons; pos_singleton_mass += o.pos_singleton_mass;
        zero_singletons += o.zero_singletons; zero_singleton_mass += o.zero_singleton_mass;
        zero_homog_singletons += o.zero_homog_singletons; zero_homog_mass += o.zero_homog_mass;
        zero_mixed_singletons += o.zero_mixed_singletons; zero_mixed_mass += o.zero_mixed_mass;
        ties += o.ties; tie_desc += o.tie_desc; tie_mass += o.tie_mass;
        homog_ties += o.homog_ties; homog_tie_desc += o.homog_tie_desc;
        homog_tie_mass += o.homog_tie_mass;
        mixed_ties += o.mixed_ties; mixed_tie_desc += o.mixed_tie_desc;
        mixed_tie_mass += o.mixed_tie_mass;
        exact_jobs += o.exact_jobs; exact_desc += o.exact_desc; exact_mass += o.exact_mass;
        pos_desc_symbol_probes += o.pos_desc_symbol_probes;
        tie_desc_symbol_probes += o.tie_desc_symbol_probes;
        zero_occ_probes += o.zero_occ_probes;
        tie_occ_symbol_probes += o.tie_occ_symbol_probes;
        successor_reads += o.successor_reads;
        after_head_calls += o.after_head_calls; span_calls += o.span_calls;
        group_suffix_calls += o.group_suffix_calls; heap_ops += o.heap_ops;
        slot_symbol_cache_reads += o.slot_symbol_cache_reads;
        cache_verify_probes += o.cache_verify_probes;
        cache_verify_mismatches += o.cache_verify_mismatches;
        sampled_tail_position_reads += o.sampled_tail_position_reads;
        run_seam_calls += o.run_seam_calls;
        run_position_reads += o.run_position_reads;
        run_lce_calls += o.run_lce_calls;
        run_prev_lcp_calls += o.run_prev_lcp_calls;
        homog_tie_endpoint_successor_probes += o.homog_tie_endpoint_successor_probes;
        homog_tie_second_tail_probes += o.homog_tie_second_tail_probes;
        run_seam_slot_cached += o.run_seam_slot_cached;
        sweep_witness_raises += o.sweep_witness_raises;
    }
};

struct GridRange {
    bool enabled = false;
    bool supported = true;
    bool primary_wires = false;
    U rows = 0, runs = 0;
    descriptor_grid::Grid grid{};
    uint16_t first_code = 0, last_code = 0;
    U first_len = 0, last_len = 0;
    std::array<U, 256> count{}, bytes{};
    Counters c{};
    OrderCacheStats order{};
    double grid_cpu = 0;
};

// A row position reference used by the grid-derived Wires summary.  It is
// resolved only when a run closes (or not at all in counts-only use):
//   1 = position(rank a) + b          (singleton descriptor endpoint)
//   3 = position(successor rank a) - b (tie occurrence endpoint)
//   4 = literal position a            (END sentinel row)
struct TailRef {
    uint8_t kind = 0;
    U a = 0, b = 0;
};

inline bool same_tail_ref(const TailRef& x, const TailRef& y) {
    return x.kind == y.kind && x.a == y.a && x.b == y.b;
}

// Exact run-boundary metadata derived from the descriptor grid and used to
// reconstruct the retained pass's local Wires summary without the Wires row
// expansion.  Every field mirrors LocalWireSummary / DirectGroupScan.
struct DerivedWires {
    bool have_run = false;
    U rows = 0, local_runs = 0;
    U first_p = 0, first_h = 0, first_b = 512;
    U last_p = 0, last_h = 0, last_b = 512;
    rangesummary::RunFields first{}, last{};
    U mid_runs = 0;
    rangesummary::RunFields mid_first{}, mid_last{};
    int64_t min_clamp = INT64_MAX;
    std::array<int64_t, 256> max_raise{};
    rangesummary::SweepState cold{};
    std::array<U, 256> mid_count{}, mid_bytes{};
    std::array<std::vector<U>, 256> mid_head, mid_tail;
    DerivedWires() { max_raise.fill(-1); }
};

inline Cert build_cert(const rawview::View& view, const rangesummary::CodeMap& codes, U m) {
    Cert cert;
    cert.code.assign(size_t(m + 2), 0);
    cert.mixed.assign(size_t(m + 2), 0);
    cert.raw[0] = 256;
    for (unsigned b = 0; b < 256; ++b)
        if (codes.hist[b]) cert.raw[codes.map[b]] = uint16_t(b);
    const double start = [] {
        timespec t{};
        return clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t) ? 0.0
            : double(t.tv_sec) + double(t.tv_nsec) * 1e-9;
    }();
    for (U r = 1; r <= m; ++r) {
        if (!view.is_head(r)) continue;
        const U hi = view.after_head(r);
        ++cert.build_after_head;
        uint16_t first = 0;
        bool mixed = false;
        for (U z = r; z < hi; ++z) {
            const uint16_t sym = uint16_t(codes.code(view.at_offset(z, 0, 0)));
            ++cert.ops;
            if (z == r) first = sym;
            else if (sym != first) { mixed = true; break; }
        }
        cert.code[r] = uint8_t(first);
        cert.mixed[r] = mixed ? 1 : 0;
    }
    cert.bytes = cert.code.size() + cert.mixed.size();
    cert.cpu = [] {
        timespec t{};
        return clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t) ? 0.0
            : double(t.tv_sec) + double(t.tv_nsec) * 1e-9;
    }() - start;
    return cert;
}

// W49 occupancy fill for the serial Wires certificate: partition the head
// rank scan across the same configured lanes and write disjoint per-head
// entries.  Counters (ops/build_after_head), raw mapping and every code/mixed
// byte are identical to build_cert; only wall time falls.
inline Cert build_cert_parallel(const rawview::View& view,
                                const rangesummary::CodeMap& codes, U m,
                                U threads, double* wall_s_out) {
    if (threads <= 1) {
        Cert c = build_cert(view, codes, m);
        if (wall_s_out) *wall_s_out = c.cpu;
        return c;
    }
    Cert cert;
    cert.code.assign(size_t(m + 2), 0);
    cert.mixed.assign(size_t(m + 2), 0);
    cert.raw[0] = 256;
    for (unsigned b = 0; b < 256; ++b)
        if (codes.hist[b]) cert.raw[codes.map[b]] = uint16_t(b);
    const U chunk = m ? std::max<U>(1, (m + threads - 1) / threads) : 0;
    std::vector<U> ops(size_t(threads), 0), heads(size_t(threads), 0);
    const double start_proc = [] {
        timespec t{};
        return clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t) ? 0.0
            : double(t.tv_sec) + double(t.tv_nsec) * 1e-9;
    }();
    const double start_wall = [] {
        timespec t{};
        return clock_gettime(CLOCK_MONOTONIC, &t) ? 0.0
            : double(t.tv_sec) + double(t.tv_nsec) * 1e-9;
    }();
    std::vector<std::thread> pool;
    pool.reserve(size_t(threads));
    for (U t = 0; t < threads; ++t) {
        pool.emplace_back([&, t] {
            if (!m) return;
            const U lo = 1 + t * chunk;
            if (lo > m) return;
            U hi = lo + chunk;
            if (hi < lo || hi > m + 1) hi = m + 1;
            for (U r = lo; r < hi; ++r) {
                if (!view.is_head(r)) continue;
                const U h = view.after_head(r);
                ++heads[size_t(t)];
                uint16_t first = 0;
                bool mixed = false;
                for (U z = r; z < h; ++z) {
                    const uint16_t sym = uint16_t(codes.code(view.at_offset(z, 0, 0)));
                    ++ops[size_t(t)];
                    if (z == r) first = sym;
                    else if (sym != first) { mixed = true; break; }
                }
                cert.code[size_t(r)] = uint8_t(first);
                cert.mixed[size_t(r)] = mixed ? 1 : 0;
            }
        });
    }
    for (auto& th : pool) th.join();
    U total_ops = 0, total_heads = 0;
    for (U t = 0; t < threads; ++t) {
        total_ops += ops[size_t(t)];
        total_heads += heads[size_t(t)];
    }
    cert.ops = total_ops;
    cert.build_after_head = total_heads;
    cert.bytes = cert.code.size() + cert.mixed.size();
    const double end_proc = [] {
        timespec t{};
        return clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t) ? 0.0
            : double(t.tv_sec) + double(t.tv_nsec) * 1e-9;
    }();
    const double end_wall = [] {
        timespec t{};
        return clock_gettime(CLOCK_MONOTONIC, &t) ? 0.0
            : double(t.tv_sec) + double(t.tv_nsec) * 1e-9;
    }();
    cert.cpu = end_proc - start_proc;
    if (wall_s_out) *wall_s_out = end_wall - start_wall;
    return cert;
}

inline void order_cached(const finiteemit::Emit& emit, U job_index,
                         const finiteemit::Job& j, finiteemit::Slot* a,
                         finiteemit::Slot* tmp, finiteemit::Counts& c,
                         bool cache_ok, OrderCacheStats& os,
                         const finiteemit::GroupMarker* marker = nullptr) {
    const U known = std::max<U>(emit.skip(j.band), j.depth);
    if (j.exact) {
        if (known && job_index < emit.job_prefix.size()) {
            const U take = std::min<U>(known, 9);
            std::memcpy(emit.job_prefix[job_index].data(), emit.text + j.anchor.p, take);
            emit.job_common_len[job_index] = uint8_t(take);
        }
        return;
    }
    const U d = j.d;
    U i = 0;
    bool first = true;
    emit.plan.visit_batched(j, [&](U r, U off, U tok, finiteemit::Span s) {
        if (first) {
            first = false;
            if (known && job_index < emit.job_prefix.size()) {
                const U take = std::min<U>(known, 9);
                std::memcpy(emit.job_prefix[job_index].data(), emit.text + s.p, take);
                emit.job_common_len[job_index] = uint8_t(take);
            }
        }
        rawview::need(i < d, "sort arena overrun");
        finiteemit::Slot sl = emit.pack(r, off, tok, known, s);
        if (cache_ok && off > 0) {
            rawview::need(s.p > 0, "cached predecessor offset");
            sl.code |= U(emit.text[s.p - 1]) << 56;
            ++os.cached_descriptors;
        }
        if (finiteemit::key_meta_available(emit.payload))
            finiteemit::set_key_meta(sl, emit.payload,
                                      std::min<U>(s.len - known, 16), s.terminal);
        a[i++] = sl;
        ++c.loaded;
    });
    rawview::need(i == d, "sort arena underflow");
    emit.sort_slots(a, d, tmp, c, known, false, nullptr, nullptr, marker);
    for (U k = 1; k < d; ++k) {
        ++os.monotonic_checks;
        rawview::need(a[k - 1].k1 < a[k].k1 ||
                          (a[k - 1].k1 == a[k].k1 && a[k - 1].k2 <= a[k].k2),
                      "cached one-expansion order key monotonicity");
    }
}

class GridAccum {
public:
    GridAccum(const rawview::View& view, const rangesummary::CodeMap& codes,
              const finiteemit::Emit& emit, const Cert* cert,
              bool cache_available, bool cache_symbols, GridRange& out,
              bool key_meta = false)
        : view_(view), codes_(codes), emit_(emit), cert_(cert),
          cache_available_(cache_available), cache_symbols_(cache_symbols),
          key_meta_(key_meta), out_(out), m_rank_(emit.m), sweep_(codes.n) {
        max_raise_.fill(-1);
        out_.enabled = true;
    }

    DerivedWires& derived() { return d_; }
    const DerivedWires& derived() const { return d_; }

    void init_sentinel(uint16_t sym, U known_pos, uint16_t known_raw) {
        rawview::need(cert_ != nullptr && cert_->raw[sym] == known_raw,
                      "grid sentinel predecessor mapping");
        BlockMeta b;
        b.head = b.tail = TailRef{4, known_pos, 0};
        b.top = 0; b.internal_min = rangesummary::INF64;
        b.lh_kind = 0; b.lh_val = 0;
        append_block(sym, 1, b);
    }

    void process_job(const finiteemit::Job& job, const finiteemit::Slot* a, U d,
                     U known, finiteemit::Span job_prev,
                     const finiteemit::GroupMarker* marker = nullptr) {
        if (job.exact) {
            out_.supported = false;
            ++c_.exact_jobs;
            c_.exact_desc += job.d;
            c_.exact_mass += job.rows;
            return;
        }
        finiteemit::Span prev_key = job_prev;
        const finiteemit::Slot* prev_slot = nullptr;
        bool prev_span_valid = true;
        U i = 0;
        // W110: the group's key span lives across group boundaries.  A fallback
        // boundary comparison resolves the next group's first slot span; keeping
        // it avoids resolving that same span again in the next group's boundary
        // or seam fallback (no counter, artifact or decision changes).
        finiteemit::Span key{};
        bool key_valid = false;
        const bool use_marker = marker && marker->enabled();
        if (use_marker) marker->check();
        U marker_groups = 0, boundary_steps = 0, seam_fast = 0;
        while (i < d) {
            auto load_key = [&]() {
                if (!key_valid) { key = emit_.span(a[i]); key_valid = true; }
            };
            ++c_.span_calls;
            U j2 = i + 1;
            bool carry_next = false;
            finiteemit::Span next_key{};
            if (use_marker) {
                // W115: the charged exact key-group marker replaces the
                // duplicated equal-(k1,k2) boundary comparison.  Keep the
                // W62 logical span/group-suffix counter semantics: every
                // same-(k1,k2) successor the comparison path would examine
                // counts as one logical step.
                j2 = marker->next_start(i + 1);
                const U same_group = j2 - i - 1;
                c_.span_calls += same_group;
                c_.group_suffix_calls += same_group;
                U extra = 0;
                if (j2 < d && a[j2].k1 == a[i].k1 && a[j2].k2 == a[i].k2) {
                    ++c_.span_calls;
                    ++c_.group_suffix_calls;
                    extra = 1;
                }
                ++marker_groups;
                boundary_steps += same_group + extra;
            } else {
            while (j2 < d && a[j2].k1 == a[i].k1 && a[j2].k2 == a[i].k2) {
                ++c_.span_calls;
                ++c_.group_suffix_calls;
                const int rel = key_meta_
                    ? finiteemit::slot_cmp_known(a[i], a[j2], emit_.payload) : 2;
                if (rel == 0) { ++j2; continue; }
                if (rel == -1) break;
                load_key();
                auto sj = emit_.span(a[j2]);
                // rel == 2 proved both keys carry 16 equal stored bytes past
                // `known`, so the exact suffix comparison starts at known + 16.
                const U skip = key_meta_ ? known + 16 : known;
                if (!emit_.suffix_less(key, sj, skip)) ++j2;
                else { next_key = sj; carry_next = true; break; }
            }
            }
            U h0 = 0;
            bool seam_done = false;
            if (prev_slot && key_meta_)
                seam_done = finiteemit::slot_seam_known(*prev_slot, a[i], known,
                                                        emit_.payload, h0);
            if (!seam_done) {
                load_key();
                const finiteemit::Span pv = prev_span_valid ? prev_key
                                                            : emit_.span(*prev_slot);
                bool sf = false;
                h0 = prev_slot ? emit_.seam_slots(prev_slot, a[i], pv, key, known, &sf)
                               : emit_.seam(prev_key, key);
                if (sf) ++seam_fast;
            }
            ++c_.run_seam_calls;
            if (prev_slot) ++c_.run_seam_slot_cached;
            if (j2 == i + 1) {
                auto [r, off] = emit_.unpack(a[i]);
                const U hi = view_.after_head(r);
                ++c_.after_head_calls;
                const U mass = hi - r;
                rawview::need(mass > 0, "singleton descriptor mass");
                if (off > 0) {
                    ++c_.pos_singletons;
                    c_.pos_singleton_mass += mass;
                    uint16_t sym;
                    if (cache_symbols_ && cache_available_) {
                        sym = uint16_t(codes_.code(uint8_t(a[i].code >> 56)));
                        ++c_.slot_symbol_cache_reads;
                        check_cached_symbol(r, off, sym);
                    } else {
                        sym = uint16_t(codes_.code(view_.at_offset(r, off, 0)));
                        ++c_.pos_desc_symbol_probes;
                    }
                    append_block(sym, mass, const_block(r, off, hi, mass, h0));
                } else {
                    ++c_.zero_singletons;
                    c_.zero_singleton_mass += mass;
                    if (cert_ && cert_->mixed[r] == 0) {
                        ++c_.zero_homog_singletons;
                        c_.zero_homog_mass += mass;
                        append_block(uint16_t(cert_->code[r]), mass,
                                     const_block(r, 0, hi, mass, h0));
                    } else {
                        uint16_t first = 0;
                        bool same = true, any = false;
                        for (U z = r; z < hi; ++z) {
                            const uint16_t raw = view_.at_offset(z, 0, 0);
                            ++c_.zero_occ_probes;
                            const uint16_t sym = uint16_t(codes_.code(raw));
                            if (!any) { first = sym; any = true; }
                            else if (sym != first) same = false;
                            U h = h0;
                            if (z > r) {
                                ++c_.run_prev_lcp_calls;
                                h = view_.previous_lcp(z);
                            }
                            append_block(sym, 1, row_block(TailRef{1, z, 0}, h));
                        }
                        if (same) {
                            ++c_.zero_homog_singletons;
                            c_.zero_homog_mass += mass;
                        } else {
                            ++c_.zero_mixed_singletons;
                            c_.zero_mixed_mass += mass;
                        }
                    }
                }
            } else {
                const U cnt = j2 - i;
                load_key();
                rawview::need(!key.terminal && key.len > 8, "tie key extent");
                const U left = key.len - 8;
                ++c_.ties;
                c_.tie_desc += cnt;
                auto& streams = tie_streams_;
                streams.resize(size_t(cnt));
                U mass = 0;
                for (U k = 0; k < cnt; ++k) {
                    auto [r, off] = emit_.unpack(a[i + k]);
                    const U hi = view_.after_head(r);
                    ++c_.after_head_calls;
                    mass += hi - r;
                    streams[k].at = r;
                    streams[k].end = hi;
                    streams[k].off = off;
                    streams[k].constant = false;
                    streams[k].sym = 0;
                }
                c_.tie_mass += mass;
                uint16_t group_sym = 0;
                bool all_const = true, any = false;
                for (U k = 0; k < cnt; ++k) {
                    const U r = streams[k].at, off = streams[k].off;
                    if (off > 0) {
                        uint16_t sym;
                        if (cache_symbols_ && cache_available_) {
                            sym = uint16_t(codes_.code(uint8_t(a[i + k].code >> 56)));
                            ++c_.slot_symbol_cache_reads;
                            check_cached_symbol(r, off, sym);
                        } else {
                            sym = uint16_t(codes_.code(view_.at_offset(r, off, 0)));
                            ++c_.tie_desc_symbol_probes;
                        }
                        streams[k].constant = true;
                        streams[k].sym = sym;
                    } else if (cert_ && cert_->mixed[r] == 0) {
                        streams[k].constant = true;
                        streams[k].sym = uint16_t(cert_->code[r]);
                    } else {
                        streams[k].constant = false;
                    }
                    if (streams[k].constant) {
                        if (!any) { group_sym = streams[k].sym; any = true; }
                        else if (streams[k].sym != group_sym) all_const = false;
                    } else {
                        all_const = false;
                    }
                }
                const bool homogeneous = all_const && any;
                if (homogeneous) {
                    ++c_.homog_ties;
                    c_.homog_tie_desc += cnt;
                    c_.homog_tie_mass += mass;
                    append_block(group_sym, mass,
                                 homog_tie_block(streams, left, mass, h0));
                } else {
                    struct Later {
                        bool operator()(const Entry& x, const Entry& y) const {
                            return x.succ > y.succ;
                        }
                    };
                    auto& heap = tie_heap_;
                    heap.clear();
                    auto heap_push = [&](const Entry& e) {
                        heap.push_back(e);
                        std::push_heap(heap.begin(), heap.end(), Later{});
                    };
                    auto push_stream = [&](U idx) {
                        auto& st = streams[idx];
                        if (st.at >= st.end) return;
                        const U s = view_.successor(st.at);
                        ++c_.successor_reads;
                        heap_push(Entry{s, idx, st.at});
                        ++c_.heap_ops;
                    };
                    for (U k = 0; k < cnt; ++k) push_stream(k);
                    U previous = 0, occ = 0;
                    uint16_t first_sym = 0;
                    bool any_sym = false, same_sym = true;
                    while (!heap.empty()) {
                        std::pop_heap(heap.begin(), heap.end(), Later{});
                        const Entry e = heap.back();
                        heap.pop_back();
                        ++c_.heap_ops;
                        const U s = e.succ;
                        rawview::need(s > previous && s <= m_rank_,
                                      "tie successor rank order");
                        U h = h0;
                        if (occ > 0) {
                            U aligned;
                            if (s == previous + 1) {
                                ++c_.run_prev_lcp_calls;
                                aligned = view_.previous_lcp(s);
                            } else {
                                ++c_.run_lce_calls;
                                aligned = view_.lce(previous, s);
                            }
                            rawview::need(aligned >= 8, "tie continuations miss trigger");
                            h = left + aligned;
                        }
                        previous = s;
                        uint16_t sym;
                        if (streams[e.idx].constant) {
                            sym = streams[e.idx].sym;
                        } else {
                            sym = uint16_t(codes_.code(view_.at_offset(e.z, 0, 0)));
                            ++c_.tie_occ_symbol_probes;
                        }
                        if (!any_sym) { first_sym = sym; any_sym = true; }
                        else if (sym != first_sym) same_sym = false;
                        append_block(sym, 1, row_block(TailRef{3, s, left}, h));
                        ++occ;
                        auto& st = streams[e.idx];
                        ++st.at;
                        if (st.at < st.end) {
                            const U ns = view_.successor(st.at);
                            ++c_.successor_reads;
                            heap_push(Entry{ns, e.idx, st.at});
                            ++c_.heap_ops;
                        }
                    }
                    rawview::need(occ == mass, "tie occurrence mass");
                    if (same_sym) {
                        ++c_.homog_ties;
                        c_.homog_tie_desc += cnt;
                        c_.homog_tie_mass += mass;
                    } else {
                        ++c_.mixed_ties;
                        c_.mixed_tie_desc += cnt;
                        c_.mixed_tie_mass += mass;
                    }
                }
            }
            prev_key = key_valid ? key : finiteemit::Span{};
            prev_span_valid = key_valid;
            prev_slot = &a[i];
            i = j2;
            if (carry_next) { key = next_key; key_valid = true; }
            else { key = finiteemit::Span{}; key_valid = false; }
        }
        if (marker_groups)
            finiteemit::MarkerCredit::note_boundary(marker_groups, boundary_steps);
        if (seam_fast) finiteemit::MarkerCredit::note_seam_fast(seam_fast);
    }

    void finish() {
        close_run();
        out_.grid = grid_.finish();
        rawview::need(out_.grid.r == out_.runs,
                      "grid run count differs from accumulator");
        finalize_derived();
        c_.sampled_tail_position_reads = 0;
        out_.c = c_;
        d_.rows = out_.rows;
        d_.local_runs = out_.runs;
        d_.mid_runs = mid_runs_;
        d_.mid_first = mid_first_;
        d_.mid_last = mid_last_;
        d_.min_clamp = min_clamp_;
        d_.max_raise = max_raise_;
        // W110: materialize the surviving deferred witness positions before
        // the sweep state is published into the derived Wires summary.
        for (unsigned cc = 0; cc < 256; ++cc) {
            if (!rr_pending_[cc].valid) continue;
            sweep_.s.rr_pos[cc] = sweep_.witness(resolve_ref(rr_pending_[cc].ref));
            rr_pending_[cc].valid = false;
        }
        // Canonicalize SweepState padding (same rule as rangesummary::Wire).
        std::memset(&d_.cold, 0, sizeof(d_.cold));
        d_.cold.rr_len = sweep_.s.rr_len;
        d_.cold.rr_pos = sweep_.s.rr_pos;
        d_.cold.rr_act = sweep_.s.rr_act;
        d_.cold.m = sweep_.s.m;
        d_.cold.p = sweep_.s.p;
        d_.cold.p_sa_last = sweep_.s.p_sa_last;
        d_.cold.previous_interior = sweep_.s.previous_interior;
        d_.cold.first = sweep_.s.first;
        d_.mid_count = mid_count_;
        d_.mid_bytes = mid_bytes_;
        d_.mid_head = std::move(mid_head_);
        d_.mid_tail = std::move(mid_tail_);
        d_.have_run = mid_runs_ > 0;
        out_.c.sampled_tail_position_reads = 0;
    }

private:
    // A run keeps only its boundary TailRefs plus a compact descriptor for
    // the last row's LCP.  Positions and last-row LCPs are resolved on demand:
    // the Wires summary only needs the four boundary runs (first, last,
    // first/last middle) and the sweep witness raises; everything between is
    // counted without touching position().  Lazy resolution yields exactly the
    // same LocalWireSummary fields as the eager Wires row stream.
    struct BlockMeta {
        TailRef head{}, tail{};
        U top = 0, internal_min = rangesummary::INF64;
        // last-row h descriptor: 0 = value, 1 = previous_lcp(a)-b,
        // 2 = c + (a==b+1 ? previous_lcp(a) : lce(b,a)).
        uint8_t lh_kind = 0;
        U lh_val = 0, lh_a = 0, lh_b = 0, lh_c = 0;
    };
    // W110: per-GridAccum scratch reused across tie groups (no per-tie heap
    // allocation; capacity bounded by the largest tie group seen in this range
    // or job, released with the accumulator).
    struct TieStream {
        U at = 0, end = 0, off = 0;
        bool constant = false;
        uint16_t sym = 0;
    };
    struct Entry { U succ, idx, z; };
    std::vector<TieStream> tie_streams_;
    std::vector<Entry> tie_heap_;
    std::vector<U> homog_head_, homog_tail_;
    struct RunMeta {
        uint16_t code = 0;
        U len = 0;
        TailRef head_ref{}, tail_ref{};
        U top = 0, interior = rangesummary::INF64;
        bool head_resolved = false, tail_resolved = false;
        U head_pos = 0, tail_pos = 0;
        uint8_t lh_kind = 0;
        U lh_val = 0, lh_a = 0, lh_b = 0, lh_c = 0;
    };

    BlockMeta row_block(const TailRef& ref, U h) const {
        BlockMeta b;
        b.head = b.tail = ref;
        b.top = h; b.internal_min = rangesummary::INF64;
        b.lh_kind = 0; b.lh_val = h;
        return b;
    }

    BlockMeta const_block(U r, U off, U hi, U mass, U h0) {
        BlockMeta b;
        b.head = TailRef{1, r, off};
        b.tail = TailRef{1, hi - 1, off};
        b.top = h0;
        if (mass == 1) {
            b.lh_kind = 0; b.lh_val = h0;
        } else if (mass == 2) {
            // lce(r, hi-1) and previous_lcp(hi-1) are the same single value.
            ++c_.run_prev_lcp_calls;
            const U pl = view_.previous_lcp(hi - 1);
            rawview::need(pl >= off, "singleton last-row lcp");
            b.internal_min = pl - off;
            b.lh_kind = 0; b.lh_val = pl - off;
        } else {
            ++c_.run_lce_calls;
            const U l = view_.lce(r, hi - 1);
            rawview::need(l >= off, "singleton run interior lce");
            b.internal_min = l - off;
            b.lh_kind = 1; b.lh_a = hi - 1; b.lh_b = off;
        }
        return b;
    }

    BlockMeta homog_tie_block(const std::vector<TieStream>& streams, U left, U mass, U h0) {
        const U cnt = streams.size();
        auto& head_s = homog_head_;
        auto& tail_s = homog_tail_;
        head_s.resize(size_t(cnt));
        tail_s.resize(size_t(cnt));
        U s_min = UINT64_MAX, s_max = 0;
        for (U k = 0; k < cnt; ++k) {
            const U r = streams[k].at, hi = streams[k].end;
            rawview::need(hi > r, "homogeneous tie stream extent");
            const U sh = view_.successor(r);
            ++c_.successor_reads;
            ++c_.homog_tie_endpoint_successor_probes;
            rawview::need(sh > 0 && sh <= m_rank_, "homogeneous tie head successor");
            U st = sh;
            if (hi - r > 1) {
                st = view_.successor(hi - 1);
                ++c_.successor_reads;
                ++c_.homog_tie_endpoint_successor_probes;
            }
            rawview::need(st >= sh && st <= m_rank_, "homogeneous tie tail successor");
            head_s[k] = sh; tail_s[k] = st;
            s_min = std::min(s_min, sh);
            s_max = std::max(s_max, st);
        }
        rawview::need(s_min > 0 && s_min <= s_max && s_max <= m_rank_,
                      "homogeneous tie successor extent");
        BlockMeta b;
        b.head = TailRef{3, s_min, left};
        b.tail = TailRef{3, s_max, left};
        b.top = h0;
        b.lh_kind = 0; b.lh_val = h0;
        // mass >= 2: at least two descriptors, each with at least one row.
        ++c_.run_lce_calls;
        const U aligned = view_.lce(s_min, s_max);
        rawview::need(aligned >= 8, "homogeneous tie interior lce");
        b.internal_min = left + aligned;
        U second = 0;
        for (U k = 0; k < cnt; ++k) {
            if (tail_s[k] == s_max) {
                if (streams[k].end - streams[k].at >= 2) {
                    const U s2 = view_.successor(streams[k].end - 2);
                    ++c_.successor_reads;
                    ++c_.homog_tie_second_tail_probes;
                    rawview::need(s2 >= head_s[k] && s2 < s_max,
                                  "homogeneous tie second tail");
                    second = std::max(second, s2);
                }
            } else {
                second = std::max(second, tail_s[k]);
            }
        }
        rawview::need(second > 0 && second < s_max,
                      "homogeneous tie second max successor");
        if (second == s_min) {
            // aligned2 == aligned, already computed for the run interior.
            b.lh_kind = 0; b.lh_val = b.internal_min;
        } else {
            b.lh_kind = 2; b.lh_a = s_max; b.lh_b = second; b.lh_c = left;
        }
        return b;
    }

    uint16_t raw_of(uint16_t sym) const {
        rawview::need(cert_ != nullptr, "grid raw predecessor mapping");
        return cert_->raw[sym];
    }

    U resolve_ref(const TailRef& r) {
        switch (r.kind) {
            case 1: {
                ++c_.run_position_reads;
                const U p = view_.position(r.a) + r.b;
                rawview::need(p <= emit_.n, "grid row position extent");
                return p;
            }
            case 3: {
                ++c_.run_position_reads;
                const U pos = view_.position(r.a);
                rawview::need(pos >= r.b, "grid tie row position extent");
                const U p = pos - r.b;
                rawview::need(p <= emit_.n, "grid row position extent");
                return p;
            }
            case 4:
                return r.a;
            default:
                rawview::need(false, "grid run row reference");
                return 0;
        }
    }

    U resolve_head(RunMeta& m) {
        if (!m.head_resolved) {
            if (same_tail_ref(m.head_ref, m.tail_ref) && m.tail_resolved)
                m.head_pos = m.tail_pos;
            else m.head_pos = resolve_ref(m.head_ref);
            m.head_resolved = true;
        }
        return m.head_pos;
    }

    U resolve_tail(RunMeta& m) {
        if (!m.tail_resolved) {
            if (same_tail_ref(m.head_ref, m.tail_ref) && m.head_resolved)
                m.tail_pos = m.head_pos;
            else m.tail_pos = resolve_ref(m.tail_ref);
            m.tail_resolved = true;
        }
        return m.tail_pos;
    }

    rangesummary::RunFields materialize_fields(RunMeta& m) {
        const U hp = resolve_head(m);
        const U tp = resolve_tail(m);
        return rangesummary::RunFields{m.code, m.len, hp, tp, m.top, m.interior};
    }

    U resolve_last_h(const RunMeta& m) {
        switch (m.lh_kind) {
            case 0:
                return m.lh_val;
            case 1: {
                ++c_.run_prev_lcp_calls;
                const U pl = view_.previous_lcp(m.lh_a);
                rawview::need(pl >= m.lh_b, "singleton last-row lcp");
                return pl - m.lh_b;
            }
            case 2: {
                U aligned2;
                if (m.lh_a == m.lh_b + 1) {
                    ++c_.run_prev_lcp_calls;
                    aligned2 = view_.previous_lcp(m.lh_a);
                } else {
                    ++c_.run_lce_calls;
                    aligned2 = view_.lce(m.lh_b, m.lh_a);
                }
                rawview::need(aligned2 >= 8, "homogeneous tie last-row lce");
                return m.lh_c + aligned2;
            }
            default:
                rawview::need(false, "grid last-row lcp reference");
                return 0;
        }
    }

    // W110: witness positions are resolved lazily.  The sweep state keeps only
    // the last rr_pos per code, so an overwritten raise never needs its
    // position; each raise records its exact TailRef and finish() resolves the
    // surviving <=256 refs once.  Sweep decisions (rr_len/heap) and the
    // sweep_witness_raises counter are unchanged.
    void defer_witness(unsigned code, const TailRef& ref) {
        rr_pending_[code].ref = ref;
        rr_pending_[code].valid = true;
    }

    void advance_mid(RunMeta& r) {
        rangesummary::SweepState& s = sweep_.s;
        const int64_t lcp_b = int64_t(r.top);
        if (s.first) {
            const U t = resolve_tail(r);
            s.p = r.code; s.p_sa_last = t; s.previous_interior = r.interior;
            s.m = rangesummary::IINF; s.first = 0;
            last_tail_ref_ = r.tail_ref;
            return;
        }
        const int64_t m2 = s.previous_interior == rangesummary::INF64
                               ? rangesummary::IINF
                               : int64_t(s.previous_interior);
        s.previous_interior = r.interior;
        const int64_t mm = std::min(s.m, m2);
        if (r.code != s.p) {
            const int64_t m3 = std::min(mm, lcp_b);
            while (s.rr_len[sweep_.heap_[0]] > m3) {
                const int cc = sweep_.heap_[0];
                s.rr_len[cc] = m3;
                if (cc) {
                    s.rr_pos[cc] = 0; s.rr_act[cc] = 0;
                    rr_pending_[size_t(cc)].valid = false;
                }
                sweep_.down(0);
            }
            if (lcp_b > s.rr_len[s.p]) {
                s.rr_len[s.p] = lcp_b;
                defer_witness(unsigned(s.p), last_tail_ref_);
                s.rr_act[s.p] = 1;
                sweep_.up(sweep_.hpos_[s.p]);
                ++c_.sweep_witness_raises;
            }
            if (lcp_b > s.rr_len[r.code]) {
                s.rr_len[r.code] = lcp_b;
                defer_witness(unsigned(r.code), r.head_ref);
                s.rr_act[r.code] = 1;
                sweep_.up(sweep_.hpos_[r.code]);
                ++c_.sweep_witness_raises;
            }
            s.m = rangesummary::IINF;
        } else {
            s.m = std::min(mm, lcp_b);
        }
        s.p = r.code;
        last_tail_ref_ = r.tail_ref;
    }

    void process_mid(U idx, RunMeta& r) {
        if (mid_runs_ == 0) {
            mid_first_ = materialize_fields(r);
        } else {
            rawview::need(sweep_.s.p >= 0 && sweep_.s.p < 256, "grid sweep code");
            min_clamp_ = std::min(min_clamp_,
                int64_t(std::min<U>(sweep_.s.previous_interior, r.top)));
            max_raise_[size_t(sweep_.s.p)] =
                std::max(max_raise_[size_t(sweep_.s.p)], int64_t(r.top));
            max_raise_[size_t(r.code)] =
                std::max(max_raise_[size_t(r.code)], int64_t(r.top));
        }
        advance_mid(r);
        mid_last_meta_ = r;
        auto& t = mid_tail_[size_t(r.code)];
        auto& h = mid_head_[size_t(r.code)];
        if (h.size() < rangesummary::RUN_DIR_OCC) h.push_back(idx);
        if (t.size() < rangesummary::RUN_DIR_OCC) t.push_back(idx);
        else t[mid_count_[size_t(r.code)] % rangesummary::RUN_DIR_OCC] = idx;
        ++mid_count_[size_t(r.code)];
        mid_bytes_[size_t(r.code)] += r.len;
        ++mid_runs_;
    }

    void finalize_derived() {
        rawview::need(out_.runs > 0, "grid range has no runs");
        if (mid_runs_ > 0) {
            if (mid_runs_ == 1) mid_last_ = mid_first_;
            else mid_last_ = materialize_fields(mid_last_meta_);
            sweep_.s.p_sa_last = mid_last_.t;
        }
        const rangesummary::RunFields f0 = materialize_fields(first_run_);
        d_.first = f0;
        d_.first_p = f0.h;
        d_.first_h = first_run_.top;
        d_.first_b = raw_of(first_run_.code);
        const rangesummary::RunFields fl = materialize_fields(last_run_);
        d_.last = fl;
        d_.last_p = fl.t;
        d_.last_h = resolve_last_h(last_run_);
        d_.last_b = raw_of(last_run_.code);
    }

    void check_cached_symbol(U r, U off, uint16_t sym) {
        if ((c_.slot_symbol_cache_reads & 8191) != 0) return;
        const uint16_t ref = uint16_t(codes_.code(view_.at_offset(r, off, 0)));
        ++c_.cache_verify_probes;
        if (ref != sym) ++c_.cache_verify_mismatches;
    }

    U seam_cached(const finiteemit::Slot& pa, const finiteemit::Slot& pb,
                  const finiteemit::Span& a, const finiteemit::Span& b, U known) {
        return emit_.seam_slots(&pa, pb, a, b, known);
    }

    void append_block(uint16_t sym, U mass, const BlockMeta& b) {
        if (!mass) return;
        if (!have_) {
            have_ = true;
            cur_sym_ = sym; cur_len_ = mass;
            run_head_ = b.head; run_tail_ = b.tail;
            run_top_ = b.top; run_interior_ = b.internal_min;
            run_lh_kind_ = b.lh_kind; run_lh_val_ = b.lh_val;
            run_lh_a_ = b.lh_a; run_lh_b_ = b.lh_b; run_lh_c_ = b.lh_c;
        } else if (sym == cur_sym_) {
            cur_len_ += mass;
            run_tail_ = b.tail;
            run_interior_ = std::min(run_interior_, std::min(b.top, b.internal_min));
            run_lh_kind_ = b.lh_kind; run_lh_val_ = b.lh_val;
            run_lh_a_ = b.lh_a; run_lh_b_ = b.lh_b; run_lh_c_ = b.lh_c;
        } else {
            close_run();
            have_ = true;
            cur_sym_ = sym; cur_len_ = mass;
            run_head_ = b.head; run_tail_ = b.tail;
            run_top_ = b.top; run_interior_ = b.internal_min;
            run_lh_kind_ = b.lh_kind; run_lh_val_ = b.lh_val;
            run_lh_a_ = b.lh_a; run_lh_b_ = b.lh_b; run_lh_c_ = b.lh_c;
        }
        out_.rows += mass;
    }

    void close_run() {
        if (!have_) return;
        RunMeta m;
        m.code = cur_sym_; m.len = cur_len_;
        m.head_ref = run_head_; m.tail_ref = run_tail_;
        m.top = run_top_; m.interior = run_interior_;
        m.lh_kind = run_lh_kind_; m.lh_val = run_lh_val_;
        m.lh_a = run_lh_a_; m.lh_b = run_lh_b_; m.lh_c = run_lh_c_;
        const U run_idx = out_.runs;
        if (run_idx == 0) {
            first_run_ = m;
            out_.first_code = cur_sym_; out_.first_len = cur_len_;
        }
        if (pending_valid_ && pending_idx_ >= 1) process_mid(pending_idx_, pending_);
        pending_valid_ = true; pending_idx_ = run_idx; pending_ = m;
        last_run_ = m;
        out_.last_code = cur_sym_; out_.last_len = cur_len_;
        ++out_.runs;
        ++out_.count[cur_sym_];
        out_.bytes[cur_sym_] += cur_len_;
        grid_.push_run(cur_sym_, cur_len_);
        have_ = false;
        cur_len_ = 0;
    }

    const rawview::View& view_;
    const rangesummary::CodeMap& codes_;
    const finiteemit::Emit& emit_;
    const Cert* cert_;
    bool cache_available_;
    bool cache_symbols_;
    bool key_meta_ = false;
    GridRange& out_;
    U m_rank_;
    rangesummary::SweepTracker sweep_;
    descriptor_grid::Builder grid_;
    Counters c_;
    DerivedWires d_;
    bool have_ = false;
    uint16_t cur_sym_ = 0;
    U cur_len_ = 0;
    TailRef run_head_{}, run_tail_{};
    U run_top_ = 0, run_interior_ = rangesummary::INF64;
    uint8_t run_lh_kind_ = 0;
    U run_lh_val_ = 0, run_lh_a_ = 0, run_lh_b_ = 0, run_lh_c_ = 0;
    bool pending_valid_ = false;
    U pending_idx_ = 0;
    RunMeta pending_{};
    RunMeta first_run_{}, last_run_{};
    struct WitnessRef { TailRef ref{}; bool valid = false; };
    std::array<WitnessRef, 256> rr_pending_{};
    TailRef last_tail_ref_{};
    U mid_runs_ = 0;
    rangesummary::RunFields mid_first_{}, mid_last_{};
    RunMeta mid_last_meta_{};
    int64_t min_clamp_ = INT64_MAX;
    std::array<int64_t, 256> max_raise_{};
    std::array<U, 256> mid_count_{}, mid_bytes_{};
    std::array<std::vector<U>, 256> mid_head_, mid_tail_;
};

}  // namespace one_expansion
