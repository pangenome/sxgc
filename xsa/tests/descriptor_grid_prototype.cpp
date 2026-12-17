// W6 corrected descriptor-grid / m11 prototype census and production oracle.
//
// Supersedes the W1 feasibility census by fixing its qualification gaps:
//   * ONE symbol domain: every row (including the prepended END sentinel) is
//     mapped through rangesummary::CodeMap before run equality/recording.
//   * Every sampled tail position is kept and compared, never discarded.
//   * Exact/shared-key jobs take a separate path (and are counted separately).
//   * The full run-boundary sequence (code, length) and every
//     (global_run, tail_position) m11 sample at strides 2^4..2^10 are compared
//     element-by-element against the real production Emit::expand row stream.
//
// It also measures the optimized descriptor-grid prepass from
// astra-stocktake/05_m11_one_expansion_memo.md §3-§5:
//   * homogeneous positive-offset singleton collapse (one symbol/descriptor)
//   * offset-zero homogeneity certificate (charged explicitly) + mixed scan
//   * homogeneous tie certification BEFORE merge (no successor merge)
//   * mixed tie successor merge with per-stream certified symbols
//   * exact/rank-window jobs on a separate descriptor path
//   * first/last run fields and run-count composition (descriptor_grid.hpp)
//   * no run/row spool; counts-only prepass performs ZERO sampled-tail position
//     reads (validation resolves sample references in a separate pass)
//   * optional descriptor-symbol caching in unused upper Slot code bits when
//     payload width permits, without widening Slot or changing the comparator
//
// Test/gate only: nothing here is included by the default production build.
#define RANGE_NATIVE_NO_MAIN
#include "../runtime/pfp/range_native.cpp"
#undef RANGE_NATIVE_NO_MAIN

#include "../runtime/bit6/descriptor_grid.hpp"

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <queue>
#include <string>
#include <vector>

using U = uint64_t;
using descriptor_grid::Grid;

static_assert(sizeof(finiteemit::Slot) == 24, "Slot must remain 24 bytes");

static double cpu_now() {
    timespec t{};
    if (clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t)) return 0;
    return double(t.tv_sec) + double(t.tv_nsec) * 1e-9;
}

static U pack_run(uint16_t code, U len) {
    rawview::need(len < (U(1) << 56), "run length pack");
    return (U(code) << 56) | len;
}

struct Counters {
    // classification
    U pos_singletons = 0, pos_singleton_mass = 0;
    U zero_singletons = 0, zero_singleton_mass = 0;
    U zero_homog_singletons = 0, zero_homog_mass = 0;
    U zero_mixed_singletons = 0, zero_mixed_mass = 0;
    U ties = 0, tie_desc = 0, tie_mass = 0;
    U homog_ties = 0, homog_tie_desc = 0, homog_tie_mass = 0;
    U mixed_ties = 0, mixed_tie_desc = 0, mixed_tie_mass = 0;
    U exact_jobs = 0, exact_desc = 0, exact_mass = 0;
    U exact_homog = 0, exact_mixed = 0;
    // view ops by type (prepass)
    U pos_desc_symbol_probes = 0;
    U tie_desc_symbol_probes = 0;
    U zero_occ_probes = 0;
    U tie_occ_symbol_probes = 0;
    U successor_reads = 0;
    // non-view descriptor/navigation ops, reported separately
    U after_head_calls = 0;
    U span_calls = 0;
    U group_suffix_calls = 0;
    U heap_ops = 0;
    // sampled-tail / endpoint work
    U sampled_tail_pos_reads = 0;      // baseline prepass, all stride-16 samples
    U sampled_tail_pos_reads_s64 = 0;  // stride-64 subset (W1 comparable)
    U sample_endpoint_successor_reads = 0;
    U job_end_endpoint_successor_reads = 0;
    U materialize_after_head_calls = 0;
    // exact-job separate path
    U exact_desc_symbol_probes = 0;
    U exact_occ_probes = 0;
    U exact_successor_reads = 0;
    U exact_heap_ops = 0;
    U exact_occ_symbol_probes = 0;
    U exact_endpoint_successor_reads = 0;
    // descriptor-symbol cache
    U slot_symbol_cache_reads = 0;
    U cache_verify_probes = 0;
    U cache_verify_mismatches = 0;
    // validation-only position resolution for optimized sample refs
    U validation_pos_reads = 0;
    // timing
    double grid_cpu = 0, validation_cpu = 0;
};

struct Cert {
    std::vector<uint8_t> code;
    std::vector<uint8_t> mixed;
    U ops = 0, build_after_head = 0, bytes = 0;
    double cpu = 0;
};

// Tail reference kinds:
//   1 = {head_rank, off}         position = position(head_rank) + off
//   2 = {rank}                   position = position(rank)
//   3 = {successor_rank, left}   position = position(successor_rank) - left
//   4 = {known_position}
//   5 = {slot_begin, slot_count, left} homogeneous tie group in current arena
struct TailRef {
    uint8_t kind = 0;
    U a = 0, b = 0, c = 0;
};

struct GridAccum {
    const rawview::View& view;
    const rangesummary::CodeMap& codes;
    const finiteemit::Emit& emit;
    Counters& c;
    const Cert* cert = nullptr;
    bool optimized = false;
    bool cache_symbols = false;
    bool cache_available = false;
    bool prepass_resolve_samples = false;  // baseline resolves at close_run
    U codes_n = 0;
    U m_rank = 0;

    const finiteemit::Slot* arena = nullptr;
    U arena_d = 0;
    descriptor_grid::Builder local;
    std::vector<Grid> job_grids;
    Grid global_sum{};

    bool have = false;
    uint16_t cur_sym = 0;
    U cur_len = 0;
    TailRef cur_tail{};
    U runs = 0, rows = 0;

    std::vector<U> run_seq;
    std::vector<U> tail_pos16;       // resolved positions (baseline or validation)
    std::vector<TailRef> tail_ref16; // optimized prepass sample references

    GridAccum(const rawview::View& v, const rangesummary::CodeMap& cm,
              const finiteemit::Emit& e, Counters& cc, const Cert* ce,
              bool opt, bool cache_sym, bool cache_avail, bool resolve_now,
              U cn, U mr)
        : view(v), codes(cm), emit(e), c(cc), cert(ce), optimized(opt),
          cache_symbols(cache_sym), cache_available(cache_avail),
          prepass_resolve_samples(resolve_now), codes_n(cn), m_rank(mr) {}

    void init_sentinel(uint16_t sym, U known_pos) {
        global_sum = descriptor_grid::single_run(sym, 1);
        have = true;
        cur_sym = sym;
        cur_len = 1;
        cur_tail = TailRef{4, known_pos, 0, 0};
        rows = 1;
    }

    void begin_job(const finiteemit::Slot* a, U d) {
        arena = a;
        arena_d = d;
        local.clear();
    }

    void materialize_kind5(bool at_job_end) {
        rawview::need(cur_tail.kind == 5, "kind5 tail without group");
        rawview::need(arena != nullptr && cur_tail.a + cur_tail.b <= arena_d,
                      "kind5 slot extent");
        U max_s = 0;
        for (U k = 0; k < cur_tail.b; ++k) {
            auto [r, off] = emit.unpack(arena[cur_tail.a + k]);
            (void)off;
            const U hi = view.after_head(r);
            ++c.materialize_after_head_calls;
            const U s = view.successor(hi - 1);
            if (at_job_end) ++c.job_end_endpoint_successor_reads;
            else ++c.sample_endpoint_successor_reads;
            if (s > max_s) max_s = s;
        }
        rawview::need(max_s > 0 && max_s <= m_rank, "kind5 max successor rank");
        cur_tail = TailRef{3, max_s, cur_tail.c, 0};
    }

    void end_job() {
        if (have && cur_tail.kind == 5) materialize_kind5(true);
        const Grid lg = local.finish();
        job_grids.push_back(lg);
        global_sum = descriptor_grid::compose(global_sum, lg);
    }

    U resolve_tail_pos(const TailRef& t, U global_run) {
        switch (t.kind) {
            case 1:
                ++c.sampled_tail_pos_reads;
                if ((global_run & 63) == 0) ++c.sampled_tail_pos_reads_s64;
                return view.position(t.a) + t.b;
            case 2:
                ++c.sampled_tail_pos_reads;
                if ((global_run & 63) == 0) ++c.sampled_tail_pos_reads_s64;
                return view.position(t.a);
            case 3:
                ++c.sampled_tail_pos_reads;
                if ((global_run & 63) == 0) ++c.sampled_tail_pos_reads_s64;
                return view.position(t.a) - t.b;
            case 4:
                return t.a;
            default:
                rawview::need(false, "unresolved tail reference");
                return 0;
        }
    }

    void close_run() {
        if (!have) return;
        const U k = runs;
        run_seq.push_back(pack_run(cur_sym, cur_len));
        if ((k & 15) == 0) {
            if (prepass_resolve_samples) {
                rawview::need(tail_pos16.size() == k / 16, "sample position grid");
                tail_pos16.push_back(resolve_tail_pos(cur_tail, k));
            } else {
                if (cur_tail.kind == 5) materialize_kind5(false);
                rawview::need(tail_ref16.size() == k / 16, "sample ref grid");
                tail_ref16.push_back(cur_tail);
            }
        }
        ++runs;
        have = false;
        cur_len = 0;
        cur_tail = TailRef{};
    }

    void emit_row(uint16_t sym, TailRef tail) {
        if (!have) {
            have = true;
            cur_sym = sym;
            cur_len = 1;
            cur_tail = tail;
        } else if (sym == cur_sym) {
            ++cur_len;
            cur_tail = tail;
        } else {
            close_run();
            have = true;
            cur_sym = sym;
            cur_len = 1;
            cur_tail = tail;
        }
        local.push_symbol(sym);
        ++rows;
    }

    void emit_interval(uint16_t sym, U mass, TailRef tail) {
        if (!mass) return;
        if (!have) {
            have = true;
            cur_sym = sym;
            cur_len = mass;
            cur_tail = tail;
        } else if (sym == cur_sym) {
            cur_len += mass;
            cur_tail = tail;
        } else {
            close_run();
            have = true;
            cur_sym = sym;
            cur_len = mass;
            cur_tail = tail;
        }
        local.push_run(sym, mass);
        rows += mass;
    }

    void finish_all() {
        if (have) close_run();
    }
};

static void check_cached_symbol(GridAccum& A, const finiteemit::Slot& slot,
                                U r, U off, uint16_t sym) {
    (void)slot;
    if ((A.c.slot_symbol_cache_reads & 8191) != 0) return;
    const uint16_t ref =
        uint16_t(A.codes.code(A.view.at_offset(r, off, 0)));
    ++A.c.cache_verify_probes;
    if (ref != sym) ++A.c.cache_verify_mismatches;
}

// Process one non-exact job's ordered descriptors into the grid accumulator.
static void process_job(GridAccum& A, const finiteemit::Job& job, U known) {
    auto& emit = A.emit;
    auto& view = A.view;
    auto& codes = A.codes;
    auto& c = A.c;
    const finiteemit::Slot* a = A.arena;
    const U d = job.d;
    U i = 0;
    while (i < d) {
        auto key = emit.span(a[i]);
        ++c.span_calls;
        U j2 = i + 1;
        while (j2 < d && a[j2].k1 == a[i].k1 && a[j2].k2 == a[i].k2) {
            auto sj = emit.span(a[j2]);
            ++c.span_calls;
            ++c.group_suffix_calls;
            if (!emit.suffix_less(key, sj, known)) ++j2;
            else break;
        }
        if (j2 == i + 1) {
            auto [r, off] = emit.unpack(a[i]);
            const U hi = view.after_head(r);
            ++c.after_head_calls;
            const U mass = hi - r;
            rawview::need(mass > 0, "singleton descriptor mass");
            if (off > 0) {
                ++c.pos_singletons;
                c.pos_singleton_mass += mass;
                uint16_t sym;
                if (A.optimized && A.cache_symbols && A.cache_available) {
                    sym = uint16_t(codes.code(uint8_t(a[i].code >> 56)));
                    ++c.slot_symbol_cache_reads;
                    check_cached_symbol(A, a[i], r, off, sym);
                } else {
                    sym = uint16_t(codes.code(view.at_offset(r, off, 0)));
                    ++c.pos_desc_symbol_probes;
                }
                A.emit_interval(sym, mass, TailRef{1, hi - 1, off, 0});
            } else {
                ++c.zero_singletons;
                c.zero_singleton_mass += mass;
                if (A.optimized && A.cert && A.cert->mixed[r] == 0) {
                    ++c.zero_homog_singletons;
                    c.zero_homog_mass += mass;
                    A.emit_interval(uint16_t(A.cert->code[r]), mass,
                                    TailRef{2, hi - 1, 0, 0});
                } else if (A.optimized) {
                    ++c.zero_mixed_singletons;
                    c.zero_mixed_mass += mass;
                    for (U z = r; z < hi; ++z) {
                        const uint16_t sym =
                            uint16_t(codes.code(view.at_offset(z, 0, 0)));
                        ++c.zero_occ_probes;
                        A.emit_row(sym, TailRef{2, z, 0, 0});
                    }
                } else {
                    uint16_t first = 0;
                    bool same = true, any = false;
                    for (U z = r; z < hi; ++z) {
                        const uint16_t sym =
                            uint16_t(codes.code(view.at_offset(z, 0, 0)));
                        ++c.zero_occ_probes;
                        if (!any) { first = sym; any = true; }
                        else if (sym != first) same = false;
                        A.emit_row(sym, TailRef{2, z, 0, 0});
                    }
                    if (same) {
                        ++c.zero_homog_singletons;
                        c.zero_homog_mass += mass;
                    } else {
                        ++c.zero_mixed_singletons;
                        c.zero_mixed_mass += mass;
                    }
                }
            }
        } else {
            const U cnt = j2 - i;
            rawview::need(!key.terminal && key.len > 8, "tie key extent");
            const U left = key.len - 8;
            ++c.ties;
            c.tie_desc += cnt;
            struct Stream {
                U at = 0, end = 0;
                bool constant = false;
                uint16_t sym = 0;
            };
            std::vector<Stream> streams(cnt);
            U mass = 0;
            for (U k = 0; k < cnt; ++k) {
                auto [r, off] = emit.unpack(a[i + k]);
                (void)off;
                const U hi = view.after_head(r);
                ++c.after_head_calls;
                mass += hi - r;
                streams[k].at = r;
                streams[k].end = hi;
            }
            c.tie_mass += mass;
            bool homogeneous = false;
            uint16_t group_sym = 0;
            if (A.optimized) {
                bool all_const = true, any = false;
                for (U k = 0; k < cnt; ++k) {
                    auto [r, off] = emit.unpack(a[i + k]);
                    if (off > 0) {
                        uint16_t sym;
                        if (A.cache_symbols && A.cache_available) {
                            sym = uint16_t(codes.code(uint8_t(a[i + k].code >> 56)));
                            ++c.slot_symbol_cache_reads;
                            check_cached_symbol(A, a[i + k], r, off, sym);
                        } else {
                            sym = uint16_t(codes.code(view.at_offset(r, off, 0)));
                            ++c.tie_desc_symbol_probes;
                        }
                        streams[k].constant = true;
                        streams[k].sym = sym;
                    } else if (A.cert && A.cert->mixed[r] == 0) {
                        streams[k].constant = true;
                        streams[k].sym = uint16_t(A.cert->code[r]);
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
            }
            if (A.optimized && homogeneous) {
                ++c.homog_ties;
                c.homog_tie_desc += cnt;
                c.homog_tie_mass += mass;
                A.emit_interval(group_sym, mass, TailRef{5, i, cnt, left});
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
                    const U s = view.successor(st.at);
                    ++c.successor_reads;
                    heap.push(Entry{s, idx, st.at});
                    ++c.heap_ops;
                };
                for (U k = 0; k < cnt; ++k) push_stream(k);
                U previous = 0, occ = 0;
                uint16_t first_sym = 0;
                bool any = false, same = true;
                while (!heap.empty()) {
                    const Entry e = heap.top();
                    heap.pop();
                    ++c.heap_ops;
                    const U s = e.succ;
                    rawview::need(s > previous && s <= A.m_rank,
                                  "tie successor rank order");
                    previous = s;
                    uint16_t sym;
                    if (A.optimized && streams[e.idx].constant) {
                        sym = streams[e.idx].sym;
                    } else if (A.optimized) {
                        sym = uint16_t(codes.code(view.at_offset(e.z, 0, 0)));
                        ++c.tie_occ_symbol_probes;
                    } else {
                        sym = uint16_t(codes.code(view.before_successor(s, left, 0)));
                        ++c.tie_occ_symbol_probes;
                    }
                    if (!any) { first_sym = sym; any = true; }
                    else if (sym != first_sym) same = false;
                    A.emit_row(sym, TailRef{3, s, left, 0});
                    ++occ;
                    auto& st = streams[e.idx];
                    ++st.at;
                    if (st.at < st.end) {
                        const U ns = view.successor(st.at);
                        ++c.successor_reads;
                        heap.push(Entry{ns, e.idx, st.at});
                        ++c.heap_ops;
                    }
                }
                rawview::need(occ == mass, "tie occurrence mass");
                if (A.optimized) {
                    rawview::need(!same, "mixed-certified tie unexpectedly constant");
                    ++c.mixed_ties;
                    c.mixed_tie_desc += cnt;
                    c.mixed_tie_mass += mass;
                } else if (same) {
                    ++c.homog_ties;
                    c.homog_tie_desc += cnt;
                    c.homog_tie_mass += mass;
                } else {
                    ++c.mixed_ties;
                    c.mixed_tie_desc += cnt;
                    c.mixed_tie_mass += mass;
                }
            }
        }
        i = j2;
    }
}

// Separate exact/rank-window job path: validate key equality via plan.visit,
// collapse a certified homogeneous class, otherwise merge occurrence streams.
static void process_exact_job(GridAccum& A, const finiteemit::Job& job) {
    auto& emit = A.emit;
    auto& view = A.view;
    auto& codes = A.codes;
    auto& c = A.c;
    rawview::need(!job.anchor.terminal && job.anchor.len > 8, "exact key extent");
    const U left = job.anchor.len - 8;
    struct Desc {
        U r = 0, off = 0, hi = 0;
        bool constant = false;
        uint16_t sym = 0;
    };
    std::vector<Desc> ds;
    U mass = 0;
    emit.plan.visit(job, [&](U r, U off, U tok, finiteemit::Span s) {
        (void)tok;
        rawview::need(!emit.cmp(s, job.anchor), "nonuniform exact job class");
        Desc d;
        d.r = r;
        d.off = off;
        d.hi = view.after_head(r);
        ++c.after_head_calls;
        mass += d.hi - r;
        if (off > 0) {
            d.constant = true;
            d.sym = uint16_t(codes.code(view.at_offset(r, off, 0)));
            ++c.exact_desc_symbol_probes;
        } else if (A.cert && A.cert->mixed[r] == 0) {
            d.constant = true;
            d.sym = uint16_t(A.cert->code[r]);
        }
        ds.push_back(d);
    });
    rawview::need(mass == job.rows, "exact job descriptor mass");
    ++c.exact_jobs;
    c.exact_desc += ds.size();
    c.exact_mass += mass;
    bool all_const = true, any = false;
    uint16_t group_sym = 0;
    for (const auto& d : ds) {
        if (d.constant) {
            if (!any) { group_sym = d.sym; any = true; }
            else if (d.sym != group_sym) all_const = false;
        } else {
            all_const = false;
        }
    }
    if (all_const && any) {
        ++c.exact_homog;
        U max_s = 0;
        for (const auto& d : ds) {
            const U s = view.successor(d.hi - 1);
            ++c.exact_endpoint_successor_reads;
            if (s > max_s) max_s = s;
        }
        rawview::need(max_s > 0 && max_s <= A.m_rank, "exact endpoint successor");
        A.emit_interval(group_sym, mass, TailRef{3, max_s, left, 0});
        return;
    }
    ++c.exact_mixed;
    struct Entry { U succ, idx, z; };
    struct Later {
        bool operator()(const Entry& x, const Entry& y) const {
            return x.succ > y.succ;
        }
    };
    std::priority_queue<Entry, std::vector<Entry>, Later> heap;
    for (U idx = 0; idx < ds.size(); ++idx) {
        const U s = view.successor(ds[idx].r);
        ++c.exact_successor_reads;
        heap.push(Entry{s, idx, ds[idx].r});
        ++c.exact_heap_ops;
    }
    U previous = 0, occ = 0;
    std::vector<U> at(ds.size());
    for (U idx = 0; idx < ds.size(); ++idx) at[idx] = ds[idx].r;
    while (!heap.empty()) {
        const Entry e = heap.top();
        heap.pop();
        ++c.exact_heap_ops;
        const U s = e.succ;
        rawview::need(s > previous && s <= A.m_rank, "exact successor rank order");
        previous = s;
        uint16_t sym;
        if (ds[e.idx].constant) {
            sym = ds[e.idx].sym;
        } else {
            sym = uint16_t(codes.code(view.at_offset(e.z, 0, 0)));
            ++c.exact_occ_symbol_probes;
        }
        A.emit_row(sym, TailRef{3, s, left, 0});
        ++occ;
        ++at[e.idx];
        if (at[e.idx] < ds[e.idx].hi) {
            const U ns = view.successor(at[e.idx]);
            ++c.exact_successor_reads;
            heap.push(Entry{ns, e.idx, at[e.idx]});
            ++c.exact_heap_ops;
        }
    }
    rawview::need(occ == mass, "exact occurrence mass");
}

// Production row-stream oracle: exact Emit::expand row order -> global runs
// and stride-16 tail positions (covers all strides 2^4..2^10).
struct ProdSink {
    const rangesummary::CodeMap& codes;
    std::vector<U> runs;
    std::vector<U> tail16;
    descriptor_grid::Builder global;
    descriptor_grid::Builder local;
    std::vector<Grid> job_grids;
    bool have = false;
    uint16_t cur_code = 0;
    U cur_len = 0, cur_tail = 0;
    U total_runs = 0, total_rows = 0;
    bool in_job = false;
    explicit ProdSink(const rangesummary::CodeMap& c) : codes(c) {}
    void begin_job() { local.clear(); in_job = true; }
    void end_job() {
        in_job = false;
        job_grids.push_back(local.finish());
    }
    void put_row_raw(unsigned byte_raw, U p) {
        const uint16_t code = uint16_t(codes.code(byte_raw));
        global.push_symbol(code);
        if (in_job) local.push_symbol(code);
        ++total_rows;
        if (!have) {
            have = true;
            cur_code = code;
            cur_len = 1;
            cur_tail = p;
        } else if (code == cur_code) {
            ++cur_len;
            cur_tail = p;
        } else {
            close_run();
            have = true;
            cur_code = code;
            cur_len = 1;
            cur_tail = p;
        }
    }
    void close_run() {
        const U k = total_runs;
        runs.push_back(pack_run(cur_code, cur_len));
        if ((k & 15) == 0) tail16.push_back(cur_tail);
        ++total_runs;
        have = false;
        cur_len = 0;
    }
    void put(const finiteemit::Row& r, const uint8_t*, U) {
        const unsigned b = unsigned(r.tag & 511);
        const U p = U(r.p) | (U((r.tag >> 9) & 2047) << 32);
        put_row_raw(b, p);
    }
    void put_byte(unsigned) {}
    void finish() {}  // Emit::expand calls this per job; global run stays open
    void finish_all() { if (have) close_run(); }
};

struct OrderCacheStats {
    U cached_descriptors = 0;
    U monotonic_checks = 0;
    U order_verify_jobs = 0;
    U order_verify_descriptors = 0;
    U order_verify_mismatches = 0;
};

static void order_cached(const finiteemit::Emit& emit, U job_index,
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
    // Cheap sorted invariant (high code bits must not influence order).
    for (U k = 1; k < d; ++k) {
        ++os.monotonic_checks;
        rawview::need(a[k - 1].k1 < a[k].k1 ||
                          (a[k - 1].k1 == a[k].k1 && a[k - 1].k2 <= a[k].k2),
                      "cached order key monotonicity");
    }
}

static Cert build_cert(const rawview::View& view,
                       const rangesummary::CodeMap& codes, U m) {
    Cert cert;
    cert.code.assign(size_t(m + 2), 0);
    cert.mixed.assign(size_t(m + 2), 0);
    const double t0 = cpu_now();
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
    cert.cpu = cpu_now() - t0;
    return cert;
}

static U fnv1a_update(U h, U v) {
    h ^= v;
    h *= 1099511628211ull;
    return h;
}

int main(int argc, char** argv) try {
    if (argc < 6) {
        std::fprintf(stderr,
                     "usage: descriptor_grid_prototype RAW COLS WORKERS GRANT CAP "
                     "[EXPECTED_ROWS EXPECTED_RUNS]\n");
        return 2;
    }
    const std::string raw = argv[1], cols = argv[2];
    const U workers = std::stoull(argv[3]);
    const U grant = std::stoull(argv[4]);
    const U cap = std::stoull(argv[5]);
    U expected_rows = 0, expected_runs = 0;
    if (argc > 6) expected_rows = std::stoull(argv[6]);
    if (argc > 7) expected_runs = std::stoull(argv[7]);

    const double total_t0 = cpu_now();
    const double total_wall0 = omp_get_wtime();

    rn::Engine e(raw, cols, workers, grant, cap, false);
    auto& emit = *e.emit;
    const auto& view = *e.view;
    auto& plan = emit.plan;
    const rangesummary::CodeMap codes(cols + "/histogram");
    const U job_count = plan.jobs.size();
    const U m_rank = emit.m;
    rawview::need(job_count > 0, "no jobs");

    U max_d = 0, total_descriptors = 0, total_plan_rows = 0;
    for (U j = 0; j < job_count; ++j) {
        max_d = std::max(max_d, plan.jobs[j].d);
        total_descriptors += plan.jobs[j].d;
        total_plan_rows += plan.jobs[j].rows;
    }
    e.arena.resize(max_d);
    e.sort_tmp.resize(max_d);
    e.marks.clear();

    // Descriptor-symbol cache feasibility: Slot stays 24 bytes and unpack only
    // reads value_mask; upper code bits free iff pair mode and payload <= 56.
    const bool cache_available = emit.pair && emit.payload <= 56;
    OrderCacheStats ocs;

    // Offset-zero homogeneity certificate: explicitly charged view reads and
    // bytes.  In production this can be accumulated during view construction.
    Cert cert = build_cert(view, codes, m_rank);

    Counters base_c, opt_nc_c, opt_cache_c;
    GridAccum base(view, codes, emit, base_c, &cert, false, false,
                   cache_available, true, codes.n, m_rank);
    GridAccum opt_nc(view, codes, emit, opt_nc_c, &cert, true, false,
                     cache_available, false, codes.n, m_rank);
    GridAccum opt_cache(view, codes, emit, opt_cache_c, &cert, true, true,
                        cache_available, false, codes.n, m_rank);
    const U sentinel_sym = uint16_t(codes.code(view.end_predecessor()));
    const U sentinel_pos = codes.n - 1;
    base.init_sentinel(uint16_t(sentinel_sym), sentinel_pos);
    opt_nc.init_sentinel(uint16_t(sentinel_sym), sentinel_pos);
    opt_cache.init_sentinel(uint16_t(sentinel_sym), sentinel_pos);

    ProdSink prod(codes);
    prod.put_row_raw(view.end_predecessor(), sentinel_pos);
    if (expected_runs) {
        const U s16 = descriptor_grid::sample_count(expected_runs, 4);
        for (GridAccum* a : {&base, &opt_nc, &opt_cache}) {
            a->run_seq.reserve(size_t(expected_runs));
            a->tail_pos16.reserve(size_t(s16));
            a->tail_ref16.reserve(size_t(s16));
            a->job_grids.reserve(size_t(job_count));
        }
        prod.runs.reserve(size_t(expected_runs));
        prod.tail16.reserve(size_t(s16));
        prod.job_grids.reserve(size_t(job_count));
    }
    finiteemit::Marks marks(m_rank, view.scratch_dir);

    finiteemit::Span prev{};
    double order_cpu = 0, prod_cpu = 0;
    U order_verify_jobs = 0;
    for (U j = 0; j < job_count; ++j) {
        const auto job = plan.jobs[j];
        rawview::need(job.d <= max_d, "job descriptor overrun");
        finiteemit::Counts oc;
        const double to0 = cpu_now();
        order_cached(emit, j, job, e.arena.data(), e.sort_tmp.data(), oc,
                     cache_available, ocs);
        order_cpu += cpu_now() - to0;

        // Verify cached sorting against the unchanged production order() on a
        // couple of jobs (identity and comparator parity).
        if (!job.exact && job.d > 0 && job.d <= 4000000 && order_verify_jobs < 2) {
            std::vector<finiteemit::Slot> normal(job.d), ntmp(job.d);
            finiteemit::Counts vc;
            emit.order(j, job, normal.data(), ntmp.data(), vc);
            for (U k = 0; k < job.d; ++k) {
                const auto n = emit.unpack(normal[k]);
                const auto g = emit.unpack(e.arena[k]);
                if (n != g) ++ocs.order_verify_mismatches;
            }
            ocs.order_verify_descriptors += job.d;
            ++ocs.order_verify_jobs;
            ++order_verify_jobs;
        }

        const U known = std::max<U>(emit.skip(job.band), job.depth);

        base.begin_job(e.arena.data(), job.d);
        opt_nc.begin_job(e.arena.data(), job.d);
        opt_cache.begin_job(e.arena.data(), job.d);

        double tg = cpu_now();
        if (job.exact) process_exact_job(base, job);
        else if (job.d) process_job(base, job, known);
        base.end_job();
        base_c.grid_cpu += cpu_now() - tg;

        tg = cpu_now();
        if (job.exact) process_exact_job(opt_nc, job);
        else if (job.d) process_job(opt_nc, job, known);
        opt_nc.end_job();
        opt_nc_c.grid_cpu += cpu_now() - tg;

        tg = cpu_now();
        if (job.exact) process_exact_job(opt_cache, job);
        else if (job.d) process_job(opt_cache, job, known);
        opt_cache.end_job();
        opt_cache_c.grid_cpu += cpu_now() - tg;

        // Production oracle expansion on the same ordered slots.
        prod.begin_job();
        if (job.d) {
            finiteemit::Counts pc;
            const double tp0 = cpu_now();
            emit.expand<0>(j, job, e.arena.data(), prev, marks, prod, pc, job.d);
            prod_cpu += cpu_now() - tp0;
        }
        prod.end_job();

        if (job.d > 0) prev = job.exact ? job.anchor : emit.span(e.arena[job.d - 1]);
    }
    base.finish_all();
    opt_nc.finish_all();
    opt_cache.finish_all();
    prod.finish_all();

    // Resolve optimized sample references in a separate validation pass: the
    // counts-only prepass above issued ZERO position reads for sampled tails.
    const double tv0 = cpu_now();
    auto resolve_refs = [&](GridAccum& A) {
        A.tail_pos16.reserve(A.tail_ref16.size());
        for (size_t i = 0; i < A.tail_ref16.size(); ++i) {
            const TailRef& t = A.tail_ref16[i];
            U pos = 0;
            switch (t.kind) {
                case 1: ++A.c.validation_pos_reads; pos = view.position(t.a) + t.b; break;
                case 2: ++A.c.validation_pos_reads; pos = view.position(t.a); break;
                case 3: ++A.c.validation_pos_reads; pos = view.position(t.a) - t.b; break;
                case 4: pos = t.a; break;
                default: rawview::need(false, "unresolved optimized sample ref"); break;
            }
            A.tail_pos16.push_back(pos);
        }
        A.c.validation_cpu = cpu_now() - tv0;
    };
    resolve_refs(opt_nc);
    resolve_refs(opt_cache);
    base_c.validation_cpu = 0;

    // ---- Exact comparisons against the production row stream ---------------
    bool ok = true;
    auto compare_runs = [&](const std::vector<U>& got, const char* name) {
        bool eq = got.size() == prod.runs.size();
        size_t first_bad = got.size();
        if (eq) {
            for (size_t k = 0; k < got.size(); ++k) {
                if (got[k] != prod.runs[k]) { eq = false; first_bad = k; break; }
            }
        }
        if (!eq) {
            std::fprintf(stderr,
                         "RUN_SEQUENCE_MISMATCH %s got_runs=%zu prod_runs=%zu first=%zu\n",
                         name, got.size(), prod.runs.size(), first_bad);
            ok = false;
        }
        return eq;
    };
    const bool base_runs_eq = compare_runs(base.run_seq, "baseline");
    const bool opt_nc_runs_eq = compare_runs(opt_nc.run_seq, "optimized-nocache");
    const bool opt_cache_runs_eq = compare_runs(opt_cache.run_seq, "optimized-cache");
    const bool cache_equal = (opt_nc.run_seq == opt_cache.run_seq);

    // Per-job and global Grid summary comparison.
    auto compare_job_grids = [&](const GridAccum& A, const char* name) {
        if (A.job_grids.size() != prod.job_grids.size()) {
            std::fprintf(stderr, "JOB_GRID_COUNT_MISMATCH %s %zu vs %zu\n", name,
                         A.job_grids.size(), prod.job_grids.size());
            ok = false;
            return false;
        }
        for (size_t i = 0; i < A.job_grids.size(); ++i) {
            if (!descriptor_grid::same_grid(A.job_grids[i], prod.job_grids[i])) {
                std::fprintf(stderr, "JOB_GRID_MISMATCH %s job=%zu\n", name, i);
                ok = false;
                return false;
            }
        }
        return true;
    };
    const bool base_jobs_eq = compare_job_grids(base, "baseline");
    const bool opt_nc_jobs_eq = compare_job_grids(opt_nc, "optimized-nocache");
    const bool opt_cache_jobs_eq = compare_job_grids(opt_cache, "optimized-cache");
    const Grid prod_global = prod.global.finish();
    const bool base_global_eq = descriptor_grid::same_grid(base.global_sum, prod_global);
    const bool opt_nc_global_eq = descriptor_grid::same_grid(opt_nc.global_sum, prod_global);
    const bool opt_cache_global_eq = descriptor_grid::same_grid(opt_cache.global_sum, prod_global);
    if (!base_global_eq || !opt_nc_global_eq || !opt_cache_global_eq) {
        std::fprintf(stderr, "GLOBAL_GRID_MISMATCH base=%d opt=%d cache=%d\n",
                     int(base_global_eq), int(opt_nc_global_eq), int(opt_cache_global_eq));
        ok = false;
    }

    // Global ownership over the real row partition [sentinel+job0, job1, ...].
    bool ownership_ok = true;
    {
        std::vector<Grid> ranges = prod.job_grids;
        if (ranges.empty()) {
            ranges.push_back(descriptor_grid::single_run(uint16_t(sentinel_sym), 1));
        } else {
            ranges[0] = descriptor_grid::compose(
                descriptor_grid::single_run(uint16_t(sentinel_sym), 1), ranges[0]);
        }
        const std::vector<U> closed = descriptor_grid::closed_runs(ranges);
        const std::vector<U> bases = descriptor_grid::closed_bases(ranges);
        U sum = 0;
        for (size_t g = 0; g < ranges.size(); ++g) {
            if (bases[g] != sum) ownership_ok = false;
            sum += closed[g];
        }
        if (sum != prod.total_runs) ownership_ok = false;
        // Every stride-16 sampled run must be owned by exactly one range.
        size_t g = 0;
        for (U k = 0; k < prod.total_runs; k += 16) {
            while (g < ranges.size() && k >= bases[g] + closed[g]) ++g;
            if (g >= ranges.size() || k < bases[g]) { ownership_ok = false; break; }
        }
        if (!ownership_ok) {
            std::fprintf(stderr, "OWNERSHIP_MISMATCH total_closed=%llu runs=%llu\n",
                         (unsigned long long)sum, (unsigned long long)prod.total_runs);
            ok = false;
        }
    }

    // m11 comparison at strides 2^4..2^10 (all tuples, not just counts).
    const U stride16_count = descriptor_grid::sample_count(prod.total_runs, 4);
    bool m11_sizes_ok = prod.tail16.size() == stride16_count &&
                        base.tail_pos16.size() == stride16_count &&
                        opt_nc.tail_pos16.size() == stride16_count &&
                        opt_cache.tail_pos16.size() == stride16_count;
    if (!m11_sizes_ok) {
        std::fprintf(stderr,
                     "M11_SAMPLE_SIZE_MISMATCH prod=%zu base=%zu opt=%zu cache=%zu want=%llu\n",
                     prod.tail16.size(), base.tail_pos16.size(),
                     opt_nc.tail_pos16.size(), opt_cache.tail_pos16.size(),
                     (unsigned long long)stride16_count);
        ok = false;
    }
    struct M11StrideResult {
        unsigned exp = 0;
        U samples = 0;
        bool prod_base_eq = false, prod_opt_eq = false, prod_cache_eq = false;
        U prod_hash = 0, base_hash = 0, opt_hash = 0, cache_hash = 0;
        U mismatches = 0;
    };
    std::vector<M11StrideResult> m11;
    for (unsigned exp = 4; exp <= 10; ++exp) {
        M11StrideResult r;
        r.exp = exp;
        r.samples = descriptor_grid::sample_count(prod.total_runs, exp);
        const U step = U(1) << (exp - 4);
        const U stride = U(1) << exp;
        bool pb = true, po = true, pc = true;
        for (U m = 0; m < r.samples; ++m) {
            const U idx16 = m * step;
            const U k = m * stride;
            rawview::need(idx16 < prod.tail16.size(), "m11 index");
            const U pp = prod.tail16[idx16];
            const U bp = base.tail_pos16[idx16];
            const U op = opt_nc.tail_pos16[idx16];
            const U cp = opt_cache.tail_pos16[idx16];
            if (pp != bp) { pb = false; ++r.mismatches; }
            if (pp != op) { po = false; ++r.mismatches; }
            if (pp != cp) { pc = false; ++r.mismatches; }
            r.prod_hash = fnv1a_update(fnv1a_update(r.prod_hash, k), pp);
            r.base_hash = fnv1a_update(fnv1a_update(r.base_hash, k), bp);
            r.opt_hash = fnv1a_update(fnv1a_update(r.opt_hash, k), op);
            r.cache_hash = fnv1a_update(fnv1a_update(r.cache_hash, k), cp);
        }
        r.prod_base_eq = pb;
        r.prod_opt_eq = po;
        r.prod_cache_eq = pc;
        if (!pb || !po || !pc) ok = false;
        m11.push_back(r);
    }

    // Classification parity between baseline (post-traversal) and optimized
    // (certified before merge).
    const bool classify_ok =
        base_c.pos_singletons == opt_nc_c.pos_singletons &&
        base_c.pos_singleton_mass == opt_nc_c.pos_singleton_mass &&
        base_c.zero_singletons == opt_nc_c.zero_singletons &&
        base_c.zero_singleton_mass == opt_nc_c.zero_singleton_mass &&
        base_c.zero_homog_mass == opt_nc_c.zero_homog_mass &&
        base_c.zero_mixed_mass == opt_nc_c.zero_mixed_mass &&
        base_c.homog_ties == opt_nc_c.homog_ties &&
        base_c.homog_tie_mass == opt_nc_c.homog_tie_mass &&
        base_c.mixed_ties == opt_nc_c.mixed_ties &&
        base_c.mixed_tie_mass == opt_nc_c.mixed_tie_mass &&
        base_c.exact_jobs == opt_nc_c.exact_jobs;
    if (!classify_ok) {
        std::fprintf(stderr, "CLASSIFICATION_MISMATCH base_vs_opt\n");
        ok = false;
    }
    if (!base_runs_eq || !opt_nc_runs_eq || !opt_cache_runs_eq || !cache_equal ||
        !base_jobs_eq || !opt_nc_jobs_eq || !opt_cache_jobs_eq)
        ok = false;
    if (ocs.order_verify_mismatches || opt_nc_c.cache_verify_mismatches ||
        opt_cache_c.cache_verify_mismatches)
        ok = false;
    if (expected_rows && prod.total_rows != expected_rows) {
        std::fprintf(stderr, "ROWS_MISMATCH got=%llu want=%llu\n",
                     (unsigned long long)prod.total_rows,
                     (unsigned long long)expected_rows);
        ok = false;
    }
    if (expected_runs && prod.total_runs != expected_runs) {
        std::fprintf(stderr, "RUNS_MISMATCH got=%llu want=%llu\n",
                     (unsigned long long)prod.total_runs,
                     (unsigned long long)expected_runs);
        ok = false;
    }

    auto total_view_ops = [](const Counters& c, bool s64_only) {
        return c.pos_desc_symbol_probes + c.tie_desc_symbol_probes +
               c.zero_occ_probes + c.tie_occ_symbol_probes + c.successor_reads +
               (s64_only ? c.sampled_tail_pos_reads_s64 : c.sampled_tail_pos_reads) +
               c.exact_desc_symbol_probes + c.exact_occ_probes +
               c.exact_successor_reads + c.exact_occ_symbol_probes +
               c.exact_endpoint_successor_reads +
               c.sample_endpoint_successor_reads +
               c.job_end_endpoint_successor_reads;
    };
    const U base_ops_s64 = total_view_ops(base_c, true);
    const U base_ops_all = total_view_ops(base_c, false);
    const U opt_nc_ops = total_view_ops(opt_nc_c, false);
    const U opt_cache_ops = total_view_ops(opt_cache_c, false);
    const U opt_cache_ops_plus_cert = opt_cache_ops + cert.ops;

    const double total_cpu = cpu_now() - total_t0;
    const double total_wall = omp_get_wtime() - total_wall0;

    std::printf(
        "DESCRIPTOR_GRID_CENSUS rows=%llu plan_rows=%llu descriptors=%llu jobs=%llu "
        "exact_jobs=%llu\n",
        (unsigned long long)prod.total_rows, (unsigned long long)total_plan_rows,
        (unsigned long long)total_descriptors, (unsigned long long)job_count,
        (unsigned long long)base_c.exact_jobs);
    std::printf(
        "W1_BASELINE singleton_pos_desc=%llu mass=%llu const_probes=%llu "
        "zero_desc=%llu mass=%llu homog_mass=%llu mixed_mass=%llu zero_visits=%llu "
        "ties=%llu tie_desc=%llu tie_mass=%llu homog_ties=%llu homog_mass=%llu "
        "mixed_ties=%llu mixed_mass=%llu tie_visits=%llu successor_reads=%llu "
        "sampled_tail_pos_reads_all=%llu sampled_tail_pos_reads_s64=%llu "
        "total_view_ops_s64=%llu ops_per_row_s64=%.6f total_view_ops_all=%llu\n",
        (unsigned long long)base_c.pos_singletons,
        (unsigned long long)base_c.pos_singleton_mass,
        (unsigned long long)base_c.pos_desc_symbol_probes,
        (unsigned long long)base_c.zero_singletons,
        (unsigned long long)base_c.zero_singleton_mass,
        (unsigned long long)base_c.zero_homog_mass,
        (unsigned long long)base_c.zero_mixed_mass,
        (unsigned long long)base_c.zero_occ_probes,
        (unsigned long long)base_c.ties, (unsigned long long)base_c.tie_desc,
        (unsigned long long)base_c.tie_mass,
        (unsigned long long)base_c.homog_ties,
        (unsigned long long)base_c.homog_tie_mass,
        (unsigned long long)base_c.mixed_ties,
        (unsigned long long)base_c.mixed_tie_mass,
        (unsigned long long)base_c.tie_occ_symbol_probes,
        (unsigned long long)base_c.successor_reads,
        (unsigned long long)base_c.sampled_tail_pos_reads,
        (unsigned long long)base_c.sampled_tail_pos_reads_s64,
        (unsigned long long)base_ops_s64,
        prod.total_rows ? double(base_ops_s64) / double(prod.total_rows) : 0.0,
        (unsigned long long)base_ops_all);
    std::printf(
        "OPT_GRID_NOCACHE singleton_pos_desc=%llu mass=%llu pos_probes=%llu "
        "zero_desc=%llu zero_homog=%llu zero_homog_mass=%llu zero_mixed=%llu "
        "zero_mixed_mass=%llu zero_occ_probes=%llu "
        "ties=%llu homog_ties=%llu homog_desc=%llu homog_mass=%llu "
        "mixed_ties=%llu mixed_desc=%llu mixed_mass=%llu tie_desc_probes=%llu "
        "tie_occ_probes=%llu successor_reads=%llu sample_endpoint_succ=%llu "
        "job_end_endpoint_succ=%llu prepass_position_reads=%llu total_view_ops=%llu "
        "ops_per_row=%.6f\n",
        (unsigned long long)opt_nc_c.pos_singletons,
        (unsigned long long)opt_nc_c.pos_singleton_mass,
        (unsigned long long)opt_nc_c.pos_desc_symbol_probes,
        (unsigned long long)opt_nc_c.zero_singletons,
        (unsigned long long)opt_nc_c.zero_homog_singletons,
        (unsigned long long)opt_nc_c.zero_homog_mass,
        (unsigned long long)opt_nc_c.zero_mixed_singletons,
        (unsigned long long)opt_nc_c.zero_mixed_mass,
        (unsigned long long)opt_nc_c.zero_occ_probes,
        (unsigned long long)opt_nc_c.ties,
        (unsigned long long)opt_nc_c.homog_ties,
        (unsigned long long)opt_nc_c.homog_tie_desc,
        (unsigned long long)opt_nc_c.homog_tie_mass,
        (unsigned long long)opt_nc_c.mixed_ties,
        (unsigned long long)opt_nc_c.mixed_tie_desc,
        (unsigned long long)opt_nc_c.mixed_tie_mass,
        (unsigned long long)opt_nc_c.tie_desc_symbol_probes,
        (unsigned long long)opt_nc_c.tie_occ_symbol_probes,
        (unsigned long long)opt_nc_c.successor_reads,
        (unsigned long long)opt_nc_c.sample_endpoint_successor_reads,
        (unsigned long long)opt_nc_c.job_end_endpoint_successor_reads,
        (unsigned long long)opt_nc_c.sampled_tail_pos_reads,
        (unsigned long long)opt_nc_ops,
        prod.total_rows ? double(opt_nc_ops) / double(prod.total_rows) : 0.0);
    std::printf(
        "OPT_GRID_CACHE slot_symbol_cache_reads=%llu pos_probes=%llu "
        "tie_desc_probes=%llu total_view_ops=%llu ops_per_row=%.6f "
        "cache_verify_samples=%llu cache_verify_mismatches=%llu\n",
        (unsigned long long)opt_cache_c.slot_symbol_cache_reads,
        (unsigned long long)opt_cache_c.pos_desc_symbol_probes,
        (unsigned long long)opt_cache_c.tie_desc_symbol_probes,
        (unsigned long long)opt_cache_ops,
        prod.total_rows ? double(opt_cache_ops) / double(prod.total_rows) : 0.0,
        (unsigned long long)opt_cache_c.cache_verify_probes,
        (unsigned long long)opt_cache_c.cache_verify_mismatches);
    std::printf(
        "CERT char=offset_zero_certificate ops=%llu build_after_head=%llu bytes=%llu "
        "cpu_s=%.6f opt_cache_ops_plus_cert=%llu\n",
        (unsigned long long)cert.ops, (unsigned long long)cert.build_after_head,
        (unsigned long long)cert.bytes, cert.cpu,
        (unsigned long long)opt_cache_ops_plus_cert);
    std::printf(
        "DESCRIPTOR_META base_after_head=%llu opt_after_head=%llu base_span=%llu "
        "opt_span=%llu base_group_suffix=%llu opt_group_suffix=%llu "
        "base_heap_ops=%llu opt_heap_ops=%llu\n",
        (unsigned long long)base_c.after_head_calls,
        (unsigned long long)opt_nc_c.after_head_calls,
        (unsigned long long)base_c.span_calls,
        (unsigned long long)opt_nc_c.span_calls,
        (unsigned long long)base_c.group_suffix_calls,
        (unsigned long long)opt_nc_c.group_suffix_calls,
        (unsigned long long)base_c.heap_ops,
        (unsigned long long)opt_nc_c.heap_ops);
    std::printf(
        "CACHE_ORDER slot_bytes=%zu pair=%d payload=%u cache_available=%d "
        "cached_descriptors=%llu monotonic_checks=%llu verify_jobs=%llu "
        "verify_descriptors=%llu verify_mismatches=%llu cache_modes_equal=%d\n",
        sizeof(finiteemit::Slot), int(emit.pair), emit.payload,
        int(cache_available), (unsigned long long)ocs.cached_descriptors,
        (unsigned long long)ocs.monotonic_checks,
        (unsigned long long)ocs.order_verify_jobs,
        (unsigned long long)ocs.order_verify_descriptors,
        (unsigned long long)ocs.order_verify_mismatches,
        int(cache_equal));
    auto hash_runs = [](const std::vector<U>& v) {
        U h = 1469598103934665603ull;
        for (U x : v) h = fnv1a_update(h, x);
        return fnv1a_update(h, U(v.size()));
    };
    const U prod_run_hash = hash_runs(prod.runs);
    const U base_run_hash = hash_runs(base.run_seq);
    const U opt_run_hash = hash_runs(opt_nc.run_seq);
    const U cache_run_hash = hash_runs(opt_cache.run_seq);
    std::printf(
        "PROD_ORACLE rows=%llu runs=%llu m11_stride64_samples=%llu "
        "run_hash=%016" PRIx64 " m11_stride64_hash=%016" PRIx64 "\n",
        (unsigned long long)prod.total_rows, (unsigned long long)prod.total_runs,
        (unsigned long long)descriptor_grid::sample_count(prod.total_runs, 6),
        prod_run_hash, m11.empty() ? U(0) : m11[2].prod_hash);
    std::printf(
        "RUN_HASHES base=%016" PRIx64 " opt_nocache=%016" PRIx64
        " opt_cache=%016" PRIx64 " prod=%016" PRIx64 "\n",
        base_run_hash, opt_run_hash, cache_run_hash, prod_run_hash);
    for (const auto& r : m11) {
        std::printf(
            "M11 stride_exp=%u stride=%llu samples=%llu prod_base_eq=%d "
            "prod_opt_eq=%d prod_cache_eq=%d mismatches=%llu prod_hash=%016" PRIx64
            " base_hash=%016" PRIx64 " opt_hash=%016" PRIx64
            " cache_hash=%016" PRIx64 "\n",
            r.exp, (unsigned long long)(U(1) << r.exp),
            (unsigned long long)r.samples, int(r.prod_base_eq), int(r.prod_opt_eq),
            int(r.prod_cache_eq), (unsigned long long)r.mismatches, r.prod_hash,
            r.base_hash, r.opt_hash, r.cache_hash);
    }
    std::printf(
        "GRID_COMPARISON base_runs_eq=%d opt_nocache_runs_eq=%d opt_cache_runs_eq=%d "
        "cache_equal=%d base_job_grids_eq=%d opt_job_grids_eq=%d cache_job_grids_eq=%d "
        "base_global_eq=%d opt_global_eq=%d cache_global_eq=%d ownership=%d "
        "classify_match=%d total_runs=%llu rows=%llu\n",
        int(base_runs_eq), int(opt_nc_runs_eq), int(opt_cache_runs_eq),
        int(cache_equal), int(base_jobs_eq), int(opt_nc_jobs_eq),
        int(opt_cache_jobs_eq), int(base_global_eq), int(opt_nc_global_eq),
        int(opt_cache_global_eq), int(ownership_ok), int(classify_ok),
        (unsigned long long)prod.total_runs, (unsigned long long)prod.total_rows);
    std::printf(
        "TIMING base_grid_cpu_s=%.6f opt_nocache_grid_cpu_s=%.6f "
        "opt_cache_grid_cpu_s=%.6f cert_cpu_s=%.6f order_cpu_s=%.6f "
        "prod_expand_cpu_s=%.6f validation_cpu_s=%.6f total_cpu_s=%.6f "
        "total_wall_s=%.6f validation_pos_reads_nocache=%llu "
        "validation_pos_reads_cache=%llu\n",
        base_c.grid_cpu, opt_nc_c.grid_cpu, opt_cache_c.grid_cpu, cert.cpu,
        order_cpu, prod_cpu, opt_nc_c.validation_cpu, total_cpu, total_wall,
        (unsigned long long)opt_nc_c.validation_pos_reads,
        (unsigned long long)opt_cache_c.validation_pos_reads);
    std::printf("DESCRIPTOR_GRID_%s\n", ok ? "PASS" : "FAIL");
    return ok ? 0 : 1;
} catch (const std::exception& ex) {
    std::fprintf(stderr, "DESCRIPTOR_GRID_FAIL: %s\n", ex.what());
    return 1;
}
