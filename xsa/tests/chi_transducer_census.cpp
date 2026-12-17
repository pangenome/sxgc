// Descriptor / run-grid / m11 feasibility census for the recommended compact
// run-count prepass (astra-stocktake/02_chi_multiset_transducer_theory.md §5.A).
//
// This tool is a measurement prototype only.  It builds the production
// Route/Planner/Emit for a given RAW/COLS geometry, orders each job's
// descriptors with the real `Emit::order`, and walks descriptor key groups to
// measure:
//   * singleton positive-offset mass (constant-symbol intervals)
//   * singleton offset-zero occurrence mass
//   * homogeneous and mixed tie mass / group counts
//   * actual predecessor and successor visits needed
//   * exact total row/run counts (run-grid equality against production runs)
//   * how many m11 (every 64th global run tail) samples fall in constant
//     intervals vs blocks that still require per-occurrence traversal.
//
// It does not claim a production one-expansion implementation.
//
// W6 qualification fixes (see descriptor_grid_prototype.cpp for the optimized
// grid and full production oracle): every row symbol (including the END
// sentinel) is mapped through the same CodeMap domain; resolved sampled tail
// positions are retained and hashed; exact/shared-key jobs are explicitly
// refused rather than silently undercounted.
#define RANGE_NATIVE_NO_MAIN
#include "../runtime/pfp/range_native.cpp"
#undef RANGE_NATIVE_NO_MAIN

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <queue>
#include <string>
#include <vector>

using U = uint64_t;

struct TailRef {
    uint8_t kind = 0;   // 1 const singleton {hi-1, off}; 2 zero-offset z;
                        // 3 tie {succ, left}; 4 known position in a
    U a = 0, b = 0;
};
struct Census {
    const rawview::View* view = nullptr;
    U descriptors = 0, rows = 0, codes_n = 0;
    U singleton_pos_desc = 0, singleton_pos_mass = 0;
    U singleton_zero_desc = 0, singleton_zero_mass = 0;
    U singleton_zero_homog_mass = 0, singleton_zero_mixed_mass = 0;
    U tie_groups = 0, tie_desc = 0, tie_mass = 0;
    U tie_homog_groups = 0, tie_homog_mass = 0;
    U tie_mixed_groups = 0, tie_mixed_mass = 0;
    U exact_jobs = 0, exact_desc = 0, exact_mass = 0;
    U plan_rows = 0;
    U pos_desc_counter = 0;
    U const_desc_probes = 0;          // one symbol lookup per constant interval
    U const_sample_checks = 0;        // first/mid/last verification probes
    U const_sample_mismatches = 0;
    U zero_offset_visits = 0;         // occurrence-level predecessor probes
    U tie_visits = 0;                 // occurrence-level predecessor probes
    U successor_reads = 0;            // v.successor calls for tie streams
    U position_reads = 0;             // v.position calls
    U tie_runs = 0, zero_runs = 0, const_runs = 0;
    U total_runs = 0;
    U m11_samples = 0, m11_const = 0, m11_traversed = 0;
    U m11_tail_hash = 1469598103934665603ull;
    U m11_tail_out_of_range = 0;
    U run_grid_expected = 0, rows_expected = 0;
    // Current pending global run while composing blocks in row order.  A
    // sampled run tail is the only place a position read is necessary.
    bool have_run = false;
    unsigned cur_sym = 0;
    TailRef cur_tail;

    U resolve_tail(const TailRef& r) {
        switch (r.kind) {
            case 1: ++position_reads; return view->position(r.a) + r.b;
            case 2: ++position_reads; return view->position(r.a);
            case 3: ++position_reads; return view->position(r.a) - r.b;
            case 4: return r.a;
            default: return 0;
        }
    }
    void emit_row(unsigned sym, TailRef tail) {
        if (!have_run) {
            have_run = true;
            cur_sym = sym;
            cur_tail = tail;
            return;
        }
        if (sym == cur_sym) {
            cur_tail = tail;
            return;
        }
        close_run();
        have_run = true;
        cur_sym = sym;
        cur_tail = tail;
    }
    void emit_const_interval(unsigned sym, U mass, TailRef tail) {
        if (!mass) return;
        emit_row(sym, tail);
    }
    void close_run() {
        if (!have_run) return;
        const U gk = total_runs;
        if ((gk % 64) == 0) {
            ++m11_samples;
            // Keep the resolved position: a sampled tail must be in the
            // corpus extent, and the ordered (run, tail) stream is hashed so
            // it can be compared with the production emitter's m11 samples.
            const U pos = resolve_tail(cur_tail);
            if (pos >= codes_n) ++m11_tail_out_of_range;
            m11_tail_hash ^= gk;
            m11_tail_hash *= 1099511628211ull;
            m11_tail_hash ^= pos;
            m11_tail_hash *= 1099511628211ull;
            if (cur_tail.kind == 1 || cur_tail.kind == 4) ++m11_const;
            else ++m11_traversed;
        }
        ++total_runs;
        have_run = false;
    }
    void finish() {
        close_run();
    }
};

// Production text's global jobs are in row order; this mirrors Emit::expand's
// grouping/test without emitting rows except where a group is not a constant
// singleton interval.
int main(int argc, char** argv) try {
    if (argc < 6) {
        std::fprintf(stderr, "usage: chi_transducer_census RAW COLS WORKERS GRANT CAP [EXPECTED_ROWS EXPECTED_RUNS]\n");
        return 2;
    }
    const std::string raw = argv[1], cols = argv[2];
    const U workers = std::stoull(argv[3]);
    const U grant = std::stoull(argv[4]);
    const U cap = std::stoull(argv[5]);
    Census C;
    if (argc > 6) C.rows_expected = std::stoull(argv[6]);
    if (argc > 7) C.run_grid_expected = std::stoull(argv[7]);

    rn::Engine e(raw, cols, workers, grant, cap, false);
    auto& emit = *e.emit;
    const auto& view = *e.view;
    auto& plan = emit.plan;
    const rangesummary::CodeMap codes(cols + "/histogram");
    const U job_count = plan.jobs.size();
    C.view = &view;
    C.codes_n = codes.n;
    // Production prepends the END row (rank 0) with p = codes.n - 1 and the
    // end-predecessor byte.  Its tail position is known in O(1).
    C.emit_row(unsigned(codes.code(view.end_predecessor())), TailRef{4, codes.n - 1, 0});
    C.rows = 1;
    U max_d = 0;
    for (U j = 0; j < job_count; ++j) max_d = std::max(max_d, plan.jobs[j].d);
    // order() writes job.d slots; give it exactly that much scratch.
    e.arena.resize(max_d);
    e.sort_tmp.resize(max_d);
    e.marks.clear();

    for (U j = 0; j < job_count; ++j) {
        const auto job = plan.jobs[j];
        C.descriptors += job.d;
        C.plan_rows += job.rows;
        C.rows += job.rows;
        if (job.exact) {
            // At the 100 MB geometry exact=0.  Count it separately rather than
            // inventing a cheap classification for rank-window jobs.
            ++C.exact_jobs;
            C.exact_desc += job.d;
            C.exact_mass += job.rows;
            continue;
        }
        finiteemit::Counts counts;
        emit.order(j, job, e.arena.data(), e.sort_tmp.data(), counts);
        const U known = std::max<U>(emit.skip(job.band), job.depth);
        const finiteemit::Slot* a = e.arena.data();
        const U d = job.d;
        U i = 0;
        while (i < d) {
            const auto key = emit.span(a[i]);
            U j2 = i + 1;
            while (j2 < d && a[j2].k1 == a[i].k1 && a[j2].k2 == a[i].k2 &&
                   !emit.suffix_less(key, emit.span(a[j2]), known))
                ++j2;
            if (j2 == i + 1) {
                // Singleton descriptor.
                auto [r, off] = emit.unpack(a[i]);
                const U hi = view.after_head(r);
                const U mass = hi - r;
                if (off > 0) {
                    ++C.singleton_pos_desc;
                    C.singleton_pos_mass += mass;
                    // PFP columns have vocab offsets, so at_offset ignores its p
                    // argument: the interval symbol costs one predecessor probe,
                    // not one per occurrence.
                    const unsigned sym = unsigned(codes.code(view.at_offset(r, off, 0)));
                    ++C.const_desc_probes;
                    // Sparse verification of the constant-interval invariant
                    // (mid and last occurrences) without paying the full mass.
                    ++C.pos_desc_counter;
                    if ((C.pos_desc_counter & 4095) == 0) {
                        auto check_at = [&](U z) {
                            const unsigned s = unsigned(codes.code(view.at_offset(z, off, 0)));
                            ++C.const_sample_checks;
                            if (s != sym) ++C.const_sample_mismatches;
                        };
                        if (mass > 1) {
                            check_at(r + mass / 2);
                            check_at(hi - 1);
                        }
                    }
                    C.const_runs += 1;
                    C.emit_const_interval(sym, mass, TailRef{1, hi - 1, off});
                } else {
                    ++C.singleton_zero_desc;
                    C.singleton_zero_mass += mass;
                    unsigned first_sym = 0;
                    bool same = true;
                    U last_p = 0;
                    for (U z = r; z < hi; ++z) {
                        const unsigned sym = unsigned(codes.code(view.at_offset(z, 0, 0)));
                        ++C.zero_offset_visits;
                        if (z == r) first_sym = sym;
                        else if (sym != first_sym) same = false;
                        last_p = z;
                        C.emit_row(sym, TailRef{2, z, 0});
                    }
                    if (same) C.singleton_zero_homog_mass += mass;
                    else C.singleton_zero_mixed_mass += mass;
                    (void)last_p;
                }
            } else {
                // Equal-key tie group.  Merge the descriptor occurrence streams
                // in successor-rank order, exactly as Emit::union_group does.
                ++C.tie_groups;
                C.tie_desc += (j2 - i);
                struct Stream { U at, end; };
                std::vector<Stream> streams;
                streams.reserve(j2 - i);
                U mass = 0;
                for (U k = i; k < j2; ++k) {
                    auto [r, off] = emit.unpack(a[k]);
                    const U hi = view.after_head(r);
                    (void)off;
                    streams.push_back({r, hi});
                    mass += hi - r;
                }
                C.tie_mass += mass;
                struct Entry { U succ; U stream; };
                struct Later { bool operator()(const Entry& x, const Entry& y) const {
                    return x.succ > y.succ;
                } };
                std::priority_queue<Entry, std::vector<Entry>, Later> heap;
                for (U s = 0; s < streams.size(); ++s) {
                    if (streams[s].at < streams[s].end) {
                        const U succ = view.successor(streams[s].at);
                        ++C.successor_reads;
                        heap.push({succ, s});
                    }
                }
                const U left = key.len - 8;
                unsigned first_sym = 0;
                bool same = true;
                bool any = false;
                U last_p = 0;
                while (!heap.empty()) {
                    const Entry en = heap.top();
                    heap.pop();
                    U s_rank = en.succ;
                    const unsigned sym = unsigned(codes.code(view.before_successor(s_rank, left, 0)));
                    ++C.tie_visits;
                    if (!any) { first_sym = sym; any = true; }
                    else if (sym != first_sym) same = false;
                    last_p = s_rank;
                    C.emit_row(sym, TailRef{3, s_rank, left});
                    auto& st = streams[en.stream];
                    ++st.at;
                    if (st.at < st.end) {
                        const U succ = view.successor(st.at);
                        ++C.successor_reads;
                        heap.push({succ, en.stream});
                    }
                }
                (void)last_p;
                if (same) {
                    ++C.tie_homog_groups;
                    C.tie_homog_mass += mass;
                } else {
                    ++C.tie_mixed_groups;
                    C.tie_mixed_mass += mass;
                }
            }
            i = j2;
        }
    }
    C.finish();
    std::printf(
        "CHI_CENSUS rows=%" PRIu64 " plan_rows=%" PRIu64 " descriptors=%" PRIu64 " jobs=%" PRIu64 "\n"
        "SINGLETON_POS descriptors=%" PRIu64 " mass=%" PRIu64 " const_probes=%" PRIu64
        " sample_checks=%" PRIu64 " sample_mismatches=%" PRIu64 "\n"
        "SINGLETON_ZERO descriptors=%" PRIu64 " mass=%" PRIu64 " homog_mass=%" PRIu64
        " mixed_mass=%" PRIu64 " visits=%" PRIu64 "\n"
        "TIES groups=%" PRIu64 " descriptors=%" PRIu64 " mass=%" PRIu64
        " homog_groups=%" PRIu64 " homog_mass=%" PRIu64
        " mixed_groups=%" PRIu64 " mixed_mass=%" PRIu64
        " visits=%" PRIu64 " successor_reads=%" PRIu64 "\n"
        "EXACT jobs=%" PRIu64 " descriptors=%" PRIu64 " mass=%" PRIu64 "\n"
        "RUN_GRID total_runs=%" PRIu64 " expected_runs=%" PRIu64 " rows=%" PRIu64
        " expected_rows=%" PRIu64 " equal=%d\n"
        "PREDECESSOR_COST const_descriptor_probes=%" PRIu64 " zero_offset_visits=%" PRIu64
        " tie_visits=%" PRIu64 " successor_reads=%" PRIu64 " sampled_tail_position_reads=%" PRIu64
        " total_view_ops=%" PRIu64 " ops_per_row=%.6f\n"
        "CONSTANT_COVERAGE const_mass=%" PRIu64 " traversed_mass=%" PRIu64
        " const_fraction=%.6f\n"
        "M11 stride=64 samples=%" PRIu64 " from_constant_interval=%" PRIu64
        " from_traversed=%" PRIu64 " total_expected=%" PRIu64
        " tail_hash=%016" PRIx64 " tail_out_of_range=%" PRIu64 "\n",
        (unsigned long long)C.rows, (unsigned long long)C.plan_rows,
        (unsigned long long)C.descriptors, (unsigned long long)job_count,
        (unsigned long long)C.singleton_pos_desc,
        (unsigned long long)C.singleton_pos_mass,
        (unsigned long long)C.const_desc_probes,
        (unsigned long long)C.const_sample_checks,
        (unsigned long long)C.const_sample_mismatches,
        (unsigned long long)C.singleton_zero_desc,
        (unsigned long long)C.singleton_zero_mass,
        (unsigned long long)C.singleton_zero_homog_mass,
        (unsigned long long)C.singleton_zero_mixed_mass,
        (unsigned long long)C.zero_offset_visits,
        (unsigned long long)C.tie_groups, (unsigned long long)C.tie_desc,
        (unsigned long long)C.tie_mass,
        (unsigned long long)C.tie_homog_groups, (unsigned long long)C.tie_homog_mass,
        (unsigned long long)C.tie_mixed_groups, (unsigned long long)C.tie_mixed_mass,
        (unsigned long long)C.tie_visits, (unsigned long long)C.successor_reads,
        (unsigned long long)C.exact_jobs, (unsigned long long)C.exact_desc,
        (unsigned long long)C.exact_mass,
        (unsigned long long)C.total_runs,
        (unsigned long long)C.run_grid_expected,
        (unsigned long long)C.rows,
        (unsigned long long)C.rows_expected,
        int(C.run_grid_expected ? C.total_runs == C.run_grid_expected : 0),
        (unsigned long long)C.const_desc_probes,
        (unsigned long long)C.zero_offset_visits,
        (unsigned long long)C.tie_visits,
        (unsigned long long)C.successor_reads,
        (unsigned long long)C.position_reads,
        (unsigned long long)(C.const_desc_probes + C.zero_offset_visits + C.tie_visits +
                             C.successor_reads + C.position_reads),
        C.rows ? double(C.const_desc_probes + C.zero_offset_visits + C.tie_visits +
                        C.successor_reads + C.position_reads) / double(C.rows) : 0.0,
        (unsigned long long)C.singleton_pos_mass,
        (unsigned long long)(C.singleton_zero_mass + C.tie_mass),
        C.rows ? double(C.singleton_pos_mass) / double(C.rows) : 0.0,
        (unsigned long long)C.m11_samples,
        (unsigned long long)C.m11_const,
        (unsigned long long)C.m11_traversed,
        (unsigned long long)((C.total_runs + 63) / 64),
        C.m11_tail_hash,
        (unsigned long long)C.m11_tail_out_of_range);
    if (C.rows_expected && C.rows != C.rows_expected) return 1;
    if (C.run_grid_expected && C.total_runs != C.run_grid_expected) return 1;
    if (C.const_sample_mismatches) return 1;
    if (C.exact_jobs) {
        // Do not silently undercount a shared-key/rank-window class.  The full
        // prototype (xsa/tests/descriptor_grid_prototype.cpp) has a separate
        // exact job path; this baseline census refuses instead.
        std::fprintf(stderr,
            "EXACT_JOBS_UNSUPPORTED jobs=%" PRIu64 " descriptors=%" PRIu64 " mass=%" PRIu64
            " action=refuse\n",
            (unsigned long long)C.exact_jobs, (unsigned long long)C.exact_desc,
            (unsigned long long)C.exact_mass);
        return 2;
    }
    if (C.m11_tail_out_of_range) return 1;
    return 0;
} catch (const std::exception& ex) {
    std::fprintf(stderr, "CENSUS_FAIL: %s\n", ex.what());
    return 1;
}
