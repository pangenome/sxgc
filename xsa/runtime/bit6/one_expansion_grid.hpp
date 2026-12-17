// PROTOTYPE ONLY: compiled only under -DONE_EXPANSION_PROTOTYPE.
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
//     m12/m13, and performs ZERO sampled-tail position reads.
//
// The existing Wires summary remains the authoritative/fallback path in this
// pass; the caller checks the grid against it and refuses a mismatch.
#pragma once
#include "descriptor_grid.hpp"

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <ctime>
#include <queue>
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
    }
};

struct GridRange {
    bool enabled = false;
    bool supported = true;
    U rows = 0, runs = 0;
    descriptor_grid::Grid grid{};
    uint16_t first_code = 0, last_code = 0;
    U first_len = 0, last_len = 0;
    std::array<U, 256> count{}, bytes{};
    Counters c{};
    OrderCacheStats order{};
    double grid_cpu = 0;
};

inline Cert build_cert(const rawview::View& view, const rangesummary::CodeMap& codes, U m) {
    Cert cert;
    cert.code.assign(size_t(m + 2), 0);
    cert.mixed.assign(size_t(m + 2), 0);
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

inline void order_cached(const finiteemit::Emit& emit, U job_index,
                         const finiteemit::Job& j, finiteemit::Slot* a,
                         finiteemit::Slot* tmp, finiteemit::Counts& c,
                         bool cache_ok, OrderCacheStats& os) {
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
    emit.plan.visit(j, [&](U r, U off, U tok, finiteemit::Span s) {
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
        a[i++] = sl;
        ++c.loaded;
    });
    rawview::need(i == d, "sort arena underflow");
    emit.sort_slots(a, d, tmp, c, known, false, nullptr, nullptr);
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
              bool cache_available, bool cache_symbols, GridRange& out)
        : view_(view), codes_(codes), emit_(emit), cert_(cert),
          cache_available_(cache_available), cache_symbols_(cache_symbols), out_(out),
          m_rank_(emit.m) {
        out_.enabled = true;
    }

    void init_sentinel(uint16_t sym) { emit_interval(sym, 1); }

    void process_job(const finiteemit::Job& job, const finiteemit::Slot* a, U d, U known) {
        if (job.exact) {
            out_.supported = false;
            ++c_.exact_jobs;
            c_.exact_desc += job.d;
            c_.exact_mass += job.rows;
            return;
        }
        U i = 0;
        while (i < d) {
            auto key = emit_.span(a[i]);
            ++c_.span_calls;
            U j2 = i + 1;
            while (j2 < d && a[j2].k1 == a[i].k1 && a[j2].k2 == a[i].k2) {
                auto sj = emit_.span(a[j2]);
                ++c_.span_calls;
                ++c_.group_suffix_calls;
                if (!emit_.suffix_less(key, sj, known)) ++j2;
                else break;
            }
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
                    emit_interval(sym, mass);
                } else {
                    ++c_.zero_singletons;
                    c_.zero_singleton_mass += mass;
                    if (cert_ && cert_->mixed[r] == 0) {
                        ++c_.zero_homog_singletons;
                        c_.zero_homog_mass += mass;
                        emit_interval(uint16_t(cert_->code[r]), mass);
                    } else {
                        uint16_t first = 0;
                        bool same = true, any = false;
                        for (U z = r; z < hi; ++z) {
                            const uint16_t sym =
                                uint16_t(codes_.code(view_.at_offset(z, 0, 0)));
                            ++c_.zero_occ_probes;
                            if (!any) { first = sym; any = true; }
                            else if (sym != first) same = false;
                            emit_row(sym);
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
                rawview::need(!key.terminal && key.len > 8, "tie key extent");
                const U left = key.len - 8;
                ++c_.ties;
                c_.tie_desc += cnt;
                struct Stream {
                    U at = 0, end = 0;
                    bool constant = false;
                    uint16_t sym = 0;
                };
                std::vector<Stream> streams(cnt);
                U mass = 0;
                for (U k = 0; k < cnt; ++k) {
                    auto [r, off] = emit_.unpack(a[i + k]);
                    (void)off;
                    const U hi = view_.after_head(r);
                    ++c_.after_head_calls;
                    mass += hi - r;
                    streams[k].at = r;
                    streams[k].end = hi;
                }
                c_.tie_mass += mass;
                bool homogeneous = false;
                uint16_t group_sym = 0;
                bool all_const = true, any = false;
                for (U k = 0; k < cnt; ++k) {
                    auto [r, off] = emit_.unpack(a[i + k]);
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
                homogeneous = all_const && any;
                if (homogeneous) {
                    ++c_.homog_ties;
                    c_.homog_tie_desc += cnt;
                    c_.homog_tie_mass += mass;
                    emit_interval(group_sym, mass);
                } else {
                    struct Entry { U succ, idx, z; };
                    struct Later {
                        bool operator()(const Entry& x, const Entry& y) const {
                            return x.succ > y.succ;
                        }
                    };
                    std::priority_queue<Entry, std::vector<Entry>, Later> heap;
                    auto push_stream = [&](U idx) {
                        auto& st = streams[idx];
                        if (st.at >= st.end) return;
                        const U s = view_.successor(st.at);
                        ++c_.successor_reads;
                        heap.push(Entry{s, idx, st.at});
                        ++c_.heap_ops;
                    };
                    for (U k = 0; k < cnt; ++k) push_stream(k);
                    U previous = 0, occ = 0;
                    uint16_t first_sym = 0;
                    bool any_sym = false, same_sym = true;
                    while (!heap.empty()) {
                        const Entry e = heap.top();
                        heap.pop();
                        ++c_.heap_ops;
                        const U s = e.succ;
                        rawview::need(s > previous && s <= m_rank_,
                                      "tie successor rank order");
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
                        emit_row(sym);
                        ++occ;
                        auto& st = streams[e.idx];
                        ++st.at;
                        if (st.at < st.end) {
                            const U ns = view_.successor(st.at);
                            ++c_.successor_reads;
                            heap.push(Entry{ns, e.idx, st.at});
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
            i = j2;
        }
    }

    void finish() {
        close_run();
        out_.grid = grid_.finish();
        rawview::need(out_.grid.r == out_.runs, "grid run count differs from accumulator");
        c_.sampled_tail_position_reads = 0;
        out_.c = c_;
    }

private:
    void check_cached_symbol(U r, U off, uint16_t sym) {
        if ((c_.slot_symbol_cache_reads & 8191) != 0) return;
        const uint16_t ref = uint16_t(codes_.code(view_.at_offset(r, off, 0)));
        ++c_.cache_verify_probes;
        if (ref != sym) ++c_.cache_verify_mismatches;
    }
    void close_run() {
        if (!have_) return;
        if (!have_first_) {
            have_first_ = true;
            out_.first_code = cur_sym_;
            out_.first_len = cur_len_;
        }
        out_.last_code = cur_sym_;
        out_.last_len = cur_len_;
        ++out_.runs;
        ++out_.count[cur_sym_];
        out_.bytes[cur_sym_] += cur_len_;
        grid_.push_run(cur_sym_, cur_len_);
        have_ = false;
        cur_len_ = 0;
    }
    void emit_row(uint16_t sym) {
        if (!have_) {
            have_ = true; cur_sym_ = sym; cur_len_ = 1;
        } else if (sym == cur_sym_) {
            ++cur_len_;
        } else {
            close_run();
            have_ = true; cur_sym_ = sym; cur_len_ = 1;
        }
        ++out_.rows;
    }
    void emit_interval(uint16_t sym, U mass) {
        if (!mass) return;
        if (!have_) {
            have_ = true; cur_sym_ = sym; cur_len_ = mass;
        } else if (sym == cur_sym_) {
            cur_len_ += mass;
        } else {
            close_run();
            have_ = true; cur_sym_ = sym; cur_len_ = mass;
        }
        out_.rows += mass;
    }

    const rawview::View& view_;
    const rangesummary::CodeMap& codes_;
    const finiteemit::Emit& emit_;
    const Cert* cert_;
    bool cache_available_;
    bool cache_symbols_;
    GridRange& out_;
    U m_rank_;
    descriptor_grid::Builder grid_;
    Counters c_;
    bool have_ = false, have_first_ = false;
    uint16_t cur_sym_ = 0;
    U cur_len_ = 0;
};

}  // namespace one_expansion
