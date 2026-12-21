// W62 job-level single-order run-grid phase pipeline for the default
// range-fragment Wires/Run path.
//
// Included inside namespace bf by range_fragment.cpp.  Every job is ordered
// once into its bounded lane arena, its exact descriptor-grid summary is
// derived without row expansion, the job summaries are composed into the
// exact range Wires summary (owned run grid, m11/m12/m13 seeds and carry),
// and the same ordered slots are expanded once into the existing replay
// sink/fragment/chi/context contract.  No row or ordered-slot spool exists.
#pragma once

namespace job_pipeline {

using U = uint64_t;

// W81: pipeline tile granularity (descriptors per expansion tile).  The
// emitted rows and equal-key cut rule are independent of the tile width.
static constexpr U TILE_GRAIN = 8192;

// Exact transfer of one DirectGroupScan sweep summary onto an arbitrary
// incoming sweep state.  This is the sweep-only projection of
// pfprows::funnel::direct_apply_scan (the sample/occ half updates carries,
// not sweep state).
static inline void sweep_apply_summary(rangesummary::SweepState& state,
                                       const one_expansion::DerivedWires& d,
                                       U n) {
    rangesummary::SweepTracker seam(n);
    seam.set_state(state);
    seam.advance(u8(d.mid_first.code), d.mid_first.h, d.mid_first.t,
                 d.mid_first.top, d.mid_first.interior);
    rangesummary::SweepState out = state;
    for (unsigned c = 0; c < 256; ++c) {
        const int64_t x = seam.s.rr_len[c];
        if (d.max_raise[c] > d.min_clamp || x < d.max_raise[c]) {
            out.rr_len[c] = d.cold.rr_len[c];
            out.rr_act[c] = d.cold.rr_act[c];
            out.rr_pos[c] = d.cold.rr_pos[c];
        } else if (x > d.min_clamp) {
            out.rr_len[c] = d.min_clamp;
            out.rr_act[c] = 0;
            out.rr_pos[c] = 0;
        } else {
            out.rr_len[c] = x;
            out.rr_act[c] = seam.s.rr_act[c];
            out.rr_pos[c] = seam.s.rr_pos[c];
        }
    }
    out.m = d.cold.m;
    out.p = d.cold.p;
    out.p_sa_last = d.cold.p_sa_last;
    out.previous_interior = d.cold.previous_interior;
    out.first = 0;
    state = out;
}

static inline void append_single_mid_run(pfprows::funnel::DirectGroupScan& mid,
                                         const rangesummary::RunFields& f,
                                         U run_idx, U n) {
    if (!mid.have_run) {
        mid.have_run = true;
        mid.first_run = f;
        mid.min_clamp = INT64_MAX;
        mid.max_raise.fill(-1);
        rangesummary::SweepTracker initial(n);
        mid.cold = initial.s;
    } else {
        check(mid.last_run.code != f.code, "mid single run seam code merge");
        mid.min_clamp = std::min(mid.min_clamp,
            int64_t(std::min<U>(mid.last_run.interior, f.top)));
        mid.max_raise[mid.last_run.code] =
            std::max(mid.max_raise[mid.last_run.code], int64_t(f.top));
        mid.max_raise[f.code] = std::max(mid.max_raise[f.code], int64_t(f.top));
    }
    {
        rangesummary::SweepTracker tr(n);
        tr.set_state(mid.cold);
        tr.advance(u8(f.code), f.h, f.t, f.top, f.interior);
        mid.cold = tr.s;
    }
    auto& h = mid.head[f.code];
    auto& t = mid.tail[f.code];
    if (h.size() < rangesummary::RUN_DIR_OCC) h.push_back(run_idx);
    if (t.size() < rangesummary::RUN_DIR_OCC) t.push_back(run_idx);
    else t[mid.count[f.code] % rangesummary::RUN_DIR_OCC] = run_idx;
    ++mid.count[f.code];
    mid.bytes[f.code] += f.len;
    ++mid.runs;
    mid.last_run = f;
}

// Append a job-middle summary (runs 1..r-2 of a job) to the range middle
// summary.  `run_offset` maps the job-local run index stored in d.mid_head/tail
// to the range-local run index.  The chunk's first run is fresh against the
// accumulated middle last run (job runs alternate symbols), so the seam
// transition is the one LocalWiresSink performs for the first chunk run.
static inline void append_mid_scan(pfprows::funnel::DirectGroupScan& mid,
                                   const one_expansion::DerivedWires& d,
                                   U run_offset, U n) {
    if (!d.mid_runs) return;
    check(d.have_run, "empty middle scan summary");
    if (!mid.have_run) {
        mid.have_run = true;
        mid.first_run = d.mid_first;
        mid.min_clamp = d.min_clamp;
        mid.max_raise = d.max_raise;
        rangesummary::SweepTracker initial(n);
        mid.cold = initial.s;
        sweep_apply_summary(mid.cold, d, n);
    } else {
        check(mid.last_run.code != d.mid_first.code, "mid chunk seam code merge");
        mid.min_clamp = std::min(mid.min_clamp, d.min_clamp);
        mid.min_clamp = std::min(mid.min_clamp,
            int64_t(std::min<U>(mid.last_run.interior, d.mid_first.top)));
        for (unsigned c = 0; c < 256; ++c)
            mid.max_raise[c] = std::max(mid.max_raise[c], d.max_raise[c]);
        mid.max_raise[mid.last_run.code] =
            std::max(mid.max_raise[mid.last_run.code], int64_t(d.mid_first.top));
        mid.max_raise[d.mid_first.code] =
            std::max(mid.max_raise[d.mid_first.code], int64_t(d.mid_first.top));
        sweep_apply_summary(mid.cold, d, n);
    }
    for (unsigned c = 0; c < 256; ++c) {
        const U nB = d.mid_count[c];
        if (!nB) continue;
        const U nA = mid.count[c];
        if (mid.head[c].size() < rangesummary::RUN_DIR_OCC) {
            const U need = rangesummary::RUN_DIR_OCC - mid.head[c].size();
            const U take = std::min<U>(need, d.mid_head[c].size());
            for (U k = 0; k < take; ++k)
                mid.head[c].push_back(d.mid_head[c][k] + run_offset);
        }
        std::array<U, rangesummary::RUN_DIR_OCC> tv;
        const U old_len = std::min<U>(rangesummary::RUN_DIR_OCC, mid.tail[c].size());
        for (U k = 0; k < old_len; ++k) tv[k] = mid.tail[c][k];
        if (nB >= rangesummary::RUN_DIR_OCC) {
            check(d.mid_tail[c].size() == rangesummary::RUN_DIR_OCC,
                  "middle scan tail window shape");
            for (U q = 0; q < rangesummary::RUN_DIR_OCC; ++q) {
                const U r = (nA + q) % rangesummary::RUN_DIR_OCC;
                tv[r] = d.mid_tail[c][q] + run_offset;
            }
        } else {
            check(d.mid_head[c].size() == nB, "middle scan head window shape");
            for (U j = 0; j < nB; ++j) {
                const U r = (nA + j) % rangesummary::RUN_DIR_OCC;
                tv[r] = d.mid_head[c][j] + run_offset;
            }
        }
        const U new_len = std::min<U>(rangesummary::RUN_DIR_OCC, nA + nB);
        mid.tail[c].assign(tv.begin(), tv.begin() + new_len);
        mid.count[c] = nA + nB;
        mid.bytes[c] += d.mid_bytes[c];
    }
    mid.runs += d.mid_runs;
    mid.last_run = d.mid_last;
}

// Exact range Wires summary assembled from independently ordered/gridded job
// summaries.  Every field mirrors one_exansion::GridAccum over the whole range.
struct RangeWiresAccumulator {
    U n = 0;
    U job_calls = 0, job_desc = 0;
    double order_s = 0, grid_s = 0, tile_plan_s = 0;
    U rows = 0, n_runs = 0;
    U first_p = 0, first_h = 0, first_b = 512;
    U last_p = 0, last_h = 0, last_b = 512;
    rangesummary::RunFields first_run{}, tail{};
    bool have_any = false, tail_committed = false, first_job = true;
    pfprows::funnel::DirectGroupScan mid;
    std::array<U, 256> count{}, bytes{};
    descriptor_grid::Grid grid{};
    one_expansion::Counters cnt{};
    one_expansion::OrderCacheStats order{};
    double grid_cpu = 0;

    explicit RangeWiresAccumulator(U n_ = 1) : n(n_) {
        rangesummary::SweepTracker initial(n);
        mid.cold = initial.s;
    }

    U append(const one_expansion::DerivedWires& d,
             const one_expansion::GridRange& g) {
        check(d.local_runs >= 1 && d.rows >= 1, "empty job grid summary");
        const rangesummary::RunFields jf = d.first;
        bool merged0 = false;
        if (!have_any) {
            have_any = true;
            tail = jf;
            first_run = jf;
            n_runs = 1;
            tail_committed = false;
        } else {
            check(!tail_committed, "job append with committed trailing run");
            if (tail.code == jf.code) {
                tail = merge_local_runs(tail, jf);
                if (n_runs == 1) first_run = tail;
                merged0 = true;
            } else {
                if (n_runs == 1) {
                    first_run = tail;
                    tail = jf;
                    n_runs = 2;
                } else {
                    append_single_mid_run(mid, tail, n_runs - 1, n);
                    tail = jf;
                    ++n_runs;
                }
                tail_committed = false;
            }
        }
        const U shift = n_runs - 1; // range run index of job-local run 0
        const U r = d.local_runs;
        if (r >= 3) {
            if (n_runs == 1) {
                append_mid_scan(mid, d, shift, n);
                n_runs += d.mid_runs;
                tail = d.mid_last;
                tail_committed = true;
            } else {
                append_single_mid_run(mid, tail, n_runs - 1, n);
                append_mid_scan(mid, d, shift, n);
                n_runs += d.mid_runs;
                tail = d.mid_last;
                tail_committed = true;
            }
            check(tail.code != d.last.code, "job last merged with middle scan last");
            ++n_runs;
            tail = d.last;
            tail_committed = false;
        } else if (r == 2) {
            check(tail.code != d.last.code, "job two-run seam merge");
            if (n_runs == 1) {
                first_run = tail;
                tail = d.last;
                n_runs = 2;
            } else {
                append_single_mid_run(mid, tail, n_runs - 1, n);
                tail = d.last;
                ++n_runs;
            }
            tail_committed = false;
        } else {
            // r == 1: the whole job is its first/last run; already appended or
            // merged above.
            check(merged0 || n_runs >= 1, "single-run job run accounting");
        }
        (void)merged0;
        if (first_job) {
            first_p = d.first_p; first_h = d.first_h; first_b = d.first_b;
            first_job = false;
        }
        last_p = d.last_p; last_h = d.last_h; last_b = d.last_b;
        rows += d.rows;
        for (unsigned c = 0; c < 256; ++c) {
            count[c] += g.count[c];
            bytes[c] += g.bytes[c];
        }
        if (merged0) {
            check(count[jf.code] > 0, "merged seam symbol count underflow");
            --count[jf.code];
        }
        grid = descriptor_grid::compose(grid, g.grid);
        cnt.add(g.c);
        order.add(g.order);
        grid_cpu += g.grid_cpu;
        return shift;
    }

    LocalWireSummary finalize() {
        check(have_any && n_runs >= 1, "empty range grid accumulation");
        check(mid.runs == (n_runs >= 2 ? n_runs - 2 : 0),
              "range middle run count mismatch: mid=" + num(mid.runs) +
              " runs=" + num(n_runs));
        if (n_runs == 1) {
            first_run = tail;
        }
        first_run = (n_runs == 1) ? tail : first_run;
        const rangesummary::RunFields range_last = tail;
        one_expansion::DerivedWires d;
        d.have_run = mid.runs > 0;
        d.rows = rows;
        d.local_runs = n_runs;
        d.first_p = first_p; d.first_h = first_h; d.first_b = first_b;
        d.last_p = last_p; d.last_h = last_h; d.last_b = last_b;
        d.first = first_run;
        d.last = range_last;
        d.mid_runs = mid.runs;
        d.mid_first = mid.first_run;
        d.mid_last = mid.last_run;
        d.min_clamp = mid.min_clamp;
        d.max_raise = mid.max_raise;
        d.cold = mid.cold;
        d.mid_count = mid.count;
        d.mid_bytes = mid.bytes;
        d.mid_head = std::move(mid.head);
        d.mid_tail = std::move(mid.tail);

        one_expansion::GridRange g;
        g.enabled = true;
        g.supported = true;
        g.primary_wires = true;
        g.rows = rows;
        g.runs = n_runs;
        g.grid = grid;
        g.first_code = uint16_t(first_run.code);
        g.last_code = uint16_t(range_last.code);
        g.first_len = first_run.len;
        g.last_len = range_last.len;
        g.count = count;
        g.bytes = bytes;
        g.c = cnt;
        g.order = order;
        g.grid_cpu = grid_cpu;
        check(g.grid.n == rows && g.grid.r == n_runs,
              "range grid composition extent mismatch");
        check(g.grid.f == g.first_code && g.grid.l == g.last_code &&
              g.grid.F == g.first_len && g.grid.L == g.last_len,
              "range grid composition boundary mismatch");
        LocalWireSummary ws = local_wire_from_grid(d, g);
        ws.mid.first_p = ws.first_p; ws.mid.first_h = ws.first_h;
        ws.mid.first_b = ws.first_b;
        ws.mid.last_p = ws.last_p; ws.mid.last_h = ws.last_h;
        ws.mid.last_b = ws.last_b;
        ws.slice.order_calls = job_calls;
        ws.slice.order_desc = job_desc;
        ws.slice.order_s = order_s;
        ws.slice.expand_rows = 0;
        ws.slice.expand_s = 0.0;
        ws.oe_grid = g;
        ws.oe_grid.enabled = true;
        return ws;
    }
};

}  // namespace job_pipeline

namespace job_pipeline {

// Reusable bounded row packet ring for one (active range, expansion worker).
// The worker expands tiles in increasing tile index order; the range
// coordinator drains the same tiles in exact lexical order.  No packet or
// row leaves memory except through the existing range sink.
struct TeamRowPipe {
    // A pipeline tile (~TILE_GRAIN descriptors) fits in Q packets for the
    // typical row density, so one worker can keep more than one tile buffered
    // while the coordinator drains earlier tiles; W110 raised Q 4 -> 8 (two
    // whole tiles per worker) to absorb tile-cost skew without changing the
    // ordered drain contract.  Q*K rows per worker bounds in-flight row memory
    // (8*4096*12 B + sideband/lens = ~720 KiB/lane; 256 lanes ~184 MiB fixed).
    static constexpr U Q = 8, K = 4096, MAX_SIDE = 9;
    struct Header { U tile = 0, size = 0; bool last = false; };
    std::array<std::array<finiteemit::Row, K>, Q> data;
    std::array<Header, Q> headers;
    std::unique_ptr<std::array<std::array<u8, K * MAX_SIDE>, Q>> side;
    std::unique_ptr<std::array<std::array<u8, K>, Q>> side_len;
    bool with_side = false;
    std::mutex mu;
    std::condition_variable cv;
    U made = 0, used = 0, fill = 0, id = 0;
    bool active = false;
    rawview::Stop stop;
    std::atomic<bool>* cancelled = nullptr;
    double blocked = 0, sink_s = 0, wait_s = 0;
    finiteemit::Row* cur_data = nullptr;
    u8* cur_side = nullptr;
    u8* cur_side_len = nullptr;

    TeamRowPipe(rawview::Stop s, bool sideband_mode, std::atomic<bool>* cancel)
        : with_side(sideband_mode), stop(s), cancelled(cancel) {
        if (with_side) {
            side = std::make_unique<std::array<std::array<u8, K * MAX_SIDE>, Q>>();
            side_len = std::make_unique<std::array<std::array<u8, K>, Q>>();
        }
    }
    bool is_cancelled() const {
        return cancelled && cancelled->load(std::memory_order_relaxed);
    }
    void cancel_wait() const {
        if (is_cancelled()) throw std::runtime_error("job pipeline cancelled");
        stop.check();
    }
    void publish(bool last) {
        check(fill && active, "empty job pipeline packet");
        std::lock_guard<std::mutex> lock(mu);
        headers[made % Q] = Header{id, fill, last};
        ++made;
        fill = 0;
        cv.notify_all();
    }
    void begin(U i) {
        std::lock_guard<std::mutex> lock(mu);
        check(!active && !fill, "overlapping job pipeline tile writer");
        active = true;
        id = i;
        cur_data = nullptr;
        cur_side = nullptr;
        cur_side_len = nullptr;
    }
    void put(const finiteemit::Row& r, const u8* bytes, U len) {
        check(active && len <= MAX_SIDE, "job pipeline row/side extent");
        if (fill == K) publish(false);
        if (!fill) {
            std::unique_lock<std::mutex> lock(mu);
            if (made - used == Q) {
                const double t = now_s();
                while (made - used == Q) {
                    if (is_cancelled()) throw std::runtime_error("job pipeline cancelled");
                    stop.check();
                    cv.wait_for(lock, std::chrono::milliseconds(50));
                }
                blocked += now_s() - t;
            }
            const U q = made % Q;
            cur_data = data[q].data();
            if (with_side) {
                cur_side = (*side)[q].data();
                cur_side_len = (*side_len)[q].data();
            }
        }
        if (with_side) {
            cur_side_len[fill] = u8(len);
            if (len) std::memcpy(cur_side + fill * MAX_SIDE, bytes, len);
        }
        cur_data[fill++] = r;
    }
    void put(const finiteemit::Row& r) { put(r, nullptr, 0); }
    void put_byte(unsigned) {}
    void finish() { publish(true); active = false; }
    void wake() {
        std::lock_guard<std::mutex> lock(mu);
        cv.notify_all();
    }
    template<class Out>
    U drain(Out& out, U wanted, U remaining) {
        U rows = 0;
        for (;;) {
            Header h{};
            finiteemit::Row* rp = nullptr;
            const u8* sp = nullptr;
            const u8* lp = nullptr;
            {
                std::unique_lock<std::mutex> lock(mu);
                if (used == made) {
                    const double tw = now_s();
                    while (used == made) {
                        if (is_cancelled()) throw std::runtime_error("job pipeline cancelled");
                        stop.check();
                        cv.wait_for(lock, std::chrono::milliseconds(50));
                    }
                    wait_s += now_s() - tw;
                }
                const U q = used % Q;
                h = headers[q];
                check(h.tile == wanted && h.size && h.size <= K &&
                      rows <= remaining && h.size <= remaining - rows,
                      "job pipeline wrong tile/row count");
                rp = data[q].data();
                if (with_side) {
                    sp = (*side)[q].data();
                    lp = (*side_len)[q].data();
                }
                // Keep `used` unchanged while the sink consumes this packet:
                // the producer can fill the other Q-1 slots but cannot publish
                // into this slot until it is released below.
                lock.unlock();
            }
            const double put0 = now_s();
            std::exception_ptr put_err;
            try {
                out.put_rows(rp, h.size, sp, lp, MAX_SIDE);
            } catch (...) {
                put_err = std::current_exception();
            }
            sink_s += now_s() - put0;
            {
                std::lock_guard<std::mutex> lock(mu);
                ++used;
                cv.notify_all();
            }
            if (put_err) std::rethrow_exception(put_err);
            rows += h.size;
            if (h.last) return rows;
        }
    }
    void drained() const {
        check(!active && !fill && used == made, "undrained job pipeline tiles");
    }
    void reset() {
        std::lock_guard<std::mutex> lock(mu);
        check(!active && !fill && used == made, "reset undrained job pipeline pipe");
        made = used = fill = id = 0;
        active = false;
        cur_data = nullptr;
        cur_side = nullptr;
        cur_side_len = nullptr;
        cv.notify_all();
    }
};

// One range's replay context (fragment + chi-only writer + context tail),
// using the identical child/artifact contract as emit_range_one's full path.
struct PipelineRangeEmitter {
    const rangesummary::CodeMap& codes;
    const CorpusCodes& ccodes;
    unsigned sa_stride;
    u64 range_id;
    RangePlan rp;
    const FullConfig& full;
    std::string outdir;
    GroupCarry full_carry;
    u64 corpus_n;
    FragEncoder enc;
    FragRowSink sink;
    ChildProc chi_writer, ctx;
    std::unique_ptr<CapsulePipeReader> oe_reader;
    FullRangeArtifacts a;
    ChildCarryFiles carry_tmp;
    std::exception_ptr tail_error;
    std::thread tail_thread;
    u64 jobs = 0, rows = 0;
    double begin = 0;

    PipelineRangeEmitter(const rangesummary::CodeMap& c,
                         const CorpusCodes& cc,
                         unsigned stride, u64 rid, const RangePlan& rp_,
                         const CarryIn& in, const FullConfig& f,
                         const std::string& outdir_, const GroupCarry& fc,
                         u64 corpus_n_, const std::string& raw,
                         const std::string& hist, u64 nrows, u64 raw_n)
        : codes(c), ccodes(cc), sa_stride(stride), range_id(rid), rp(rp_),
          full(f), outdir(outdir_), full_carry(fc), corpus_n(corpus_n_),
          enc(rid, rp_.row_base, rp_.rows, in, cc, stride),
          sink{enc, c, 0} {
        begin = now_s();
        const bool full_mode = full.enabled;
        check(full_mode, "job pipeline requires full range artifacts");
#ifdef ONE_EXPANSION_PROTOTYPE
        const bool oe_proto = true;
#else
        const bool oe_proto = false;
#endif
        a.dir = outdir + "/full/range." + num(range_id);
        std::filesystem::create_directories(a.dir + "/scratch");
        a.chi = a.dir + "/chi";
#ifdef PFP_COMPRESSED_CHI_CHUNKS
        ::unlink((a.chi + ".merge-tmp").c_str());
#endif
        a.tail = a.dir + "/tail";
        a.writer_stdout = a.dir + "/writer.stdout";
        a.writer_stderr = a.dir + "/writer.stderr";
        a.context_stderr = a.dir + "/context.stderr";
        const std::string rows_arg = num(rp.row_base) + ":" + num(rp.row_end);
        std::vector<std::string> wa = {full.xsa_finish, "--from-rows",
            hist, a.dir + "/scratch", "",
            "--rows", rows_arg,
            "--carry-out", carry_tmp.out_path = child_writer_carry_path(a.dir),
            "--chi-fragment", a.chi, "--chi-only"};
        if (range_id > 0) {
            GroupCarry cc2 = full_carry;
            check(cc2.ledger_compact,
                  "range writer requires a compact repair-ledger ROWLEDG1 carry");
            cc2.run_base = 0;
            cc2.save(carry_tmp.in_path = child_carry_in_path(a.dir));
            wa.push_back("--carry-in"); wa.push_back(carry_tmp.in_path);
        }
        if (rp.row_end != corpus_n) {
            wa.push_back("--end-boundary");
            wa.push_back(rp.end_open ? "continue" : "fresh");
        }
        if (oe_proto) {
            write_file(a.writer_stdout, "", 0);
            ChildProc c2 = spawn_piped(wa,
                {{"XSA_PFP_FRAGMENT_WRITER", "1"},
                 {"ONE_EXPANSION_RANGE_ID", num(range_id)}},
                {}, a.writer_stdout, a.writer_stderr, true);
            oe_reader = std::make_unique<CapsulePipeReader>(c2.out);
            c2.out = -1;
            chi_writer = std::move(c2);
        } else {
            chi_writer = spawn_piped(wa, {{"XSA_PFP_FRAGMENT_WRITER", "1"}},
                {}, a.writer_stdout, a.writer_stderr);
        }
        const bool side = row_sideband_enabled();
        int sb[2] = {-1, -1};
        if (side) check(::pipe2(sb, O_CLOEXEC) == 0, "sideband pipe");
        auto ctx_env = side ? std::vector<std::pair<std::string,std::string>>{
                       {"XSA_CTX_ROWS", rows_arg},
                       {"XSA_CTX_TAIL", "xsa-range-tail-v2"},
                       {"XSA_M20_LOOKUPS", "sideband"},
                       {"XSA_CTX_SIDEBAND_FD", "3"}}
                 : std::vector<std::pair<std::string,std::string>>{
                       {"XSA_CTX_ROWS", rows_arg},
                       {"XSA_CTX_TAIL", "xsa-range-tail-v2"},
                       {"XSA_M20_LOOKUPS", "direct"}};
        ctx = spawn_piped({full.xsa, "stream-context", raw, full.map}, ctx_env,
            {"XSA_PFP_ROW_FUNNEL"}, "", a.context_stderr, true,
            side ? sb[0] : -1);
        if (side) {
            ::close(sb[0]); sb[0] = -1;
            sink.side_fd = sb[1];
            sink.side_pump = std::make_unique<SidePump>(sb[1]);
            sink.side_raw_fd = ::open(raw.c_str(), O_RDONLY | O_CLOEXEC);
            check(sink.side_raw_fd >= 0, "open raw for sideband header");
            sink.side_n = raw_n;
        }
        sink.fds = {chi_writer.in, ctx.in};
        grow_row_pipe(chi_writer.in);
        grow_row_pipe(ctx.in);
        sink.tee.resize(2);
        for (auto& t : sink.tee)
            t.reserve(FragRowSink::TEE_CAP + size_t(TeamRowPipe::K) * sizeof(finiteemit::Row));
        if (side)
            sink.side_buf.reserve((1u << 20) + size_t(TeamRowPipe::K) * TeamRowPipe::MAX_SIDE);
        chi_writer.in = -1; ctx.in = -1;
        tail_thread = std::thread(pump_context_tail, ctx.out, a.tail,
                                  std::ref(tail_error));
        jobs = rp.j1 - rp.j0;
        rows = nrows;
    }
    ~PipelineRangeEmitter() {
        if (tail_thread.joinable()) tail_thread.join();
    }
    void put(const finiteemit::Row& r, const u8* side, u64 len) { sink.put(r, side, len); }
    void put(const finiteemit::Row& r) { sink.put(r, nullptr, 0); }
    void put_rows(const finiteemit::Row* rp, u64 n, const u8* side, const u8* lens,
                  u64 side_stride) {
        sink.put_rows(rp, n, side, lens, side_stride);
    }
    Frag finish() {
        sink.close_tees();
        Frag f = enc.finish(!rp.end_open);
        if (rp.end_open) {
            check(f.h.open_flag && f.h.open_start_row + f.h.open_len == rp.row_end &&
                  f.h.runs_closed == rp.runs, "pipeline continued range fragment open state");
        } else {
            check(!f.h.open_flag && f.h.runs_closed == rp.runs,
                  "pipeline fresh range fragment run/open state");
        }
        std::exception_ptr child_error;
        try { wait_child(chi_writer); } catch (...) { child_error = std::current_exception(); }
        try { wait_child(ctx); } catch (...) { if (!child_error) child_error = std::current_exception(); }
        if (tail_thread.joinable()) tail_thread.join();
#ifdef ONE_EXPANSION_PROTOTYPE
        std::vector<u8> oe_capsule;
        if (oe_reader) {
            try { oe_capsule = oe_reader->take(); }
            catch (...) { if (!child_error) child_error = std::current_exception(); }
        }
#endif
        if (child_error) std::rethrow_exception(child_error);
        if (tail_error) std::rethrow_exception(tail_error);
        ctx.out = -1;
#ifdef ONE_EXPANSION_PROTOTYPE
        if (oe_reader)
            resolve_one_expansion_writer(a.chi, carry_tmp.out_path, oe_capsule,
                                         range_id, rp.row_base, rp.row_end, corpus_n,
                                         full_carry);
#endif
        carry_tmp.cleanup();
        a.chi_bytes = std::filesystem::file_size(a.chi);
        a.tail_bytes = std::filesystem::file_size(a.tail);
        a.group_bytes = 0;
        check(a.chi_bytes > 0 && a.tail_bytes > 0, "empty chi/context artifact");
        return f;
    }
};

}  // namespace job_pipeline

namespace job_pipeline {

struct PipelineCounters {
    u64 ranges = 0, rows = 0;
    u64 order_calls = 0, order_desc = 0, expand_rows = 0;
    double order_s = 0, expand_s = 0, wall_s = 0;
    u64 jobs = 0, tiles = 0;
    u64 order_workers = 0, expand_threads = 0, active_range_cap = 0;
    double grid_s = 0, tile_plan_s = 0, compose_s = 0;
    double scan_wall_sum = 0, emit_wall_sum = 0, sink_s = 0, cat_wait_s = 0;
    double pipe_block_s = 0, drain_wait_s = 0, merge_s = 0;
    double proc_cpu_s = 0, child_cpu_s = 0, total_cpu_s = 0;
    double avg_cores = 0, lane_occupancy = 0;
    double first_emit_start_s = -1, last_scan_end_s = -1, last_emit_end_s = -1;
    double overlap_s = 0;
    u64 emit_before_all_scans = 0;
    u64 pending_peak = 0, ready_queue_peak = 0, credit_hits = 0, scan_inflight_peak = 0;
    u64 ready_credit = 0, scan_window = 0;
    u64 pool_cap = 0, peak_retained_slots = 0;
    u64 boundary_probes = 0, boundary_desc = 0;
    u64 phase_jobs = 0, phase_m11 = 0;
    u64 marker_pool_bytes = 0, marker_peak_bytes = 0;
};

struct JobGridResult {
    one_expansion::DerivedWires d;
    one_expansion::GridRange gr;
    one_expansion::OrderCacheStats ord;
    u64 order_calls = 0, order_desc = 0;
    u64 local_runs = 0, rows = 0;
    uint16_t first_code = 0, last_code = 0;
    double order_s = 0, grid_s = 0, tile_s = 0;
    finiteemit::Span prev{};
    finiteemit::Emit::DirectTilePlan plan;
    bool valid = false;
    void clear_summary() {
        one_expansion::DerivedWires ed;
        one_expansion::GridRange eg;
        d = std::move(ed);
        gr = std::move(eg);
    }
};

struct PipeTile {
    finiteemit::Emit::DirectTile tile;
    const finiteemit::Slot* arena = nullptr;
    u64 job = 0;
    u64 job_rows = 0;
    u64 marker_base = 0;
};

struct RangeRunStat {
    u64 order_calls = 0, order_desc = 0, tiles = 0;
    double order_s = 0, grid_s = 0, tile_plan_s = 0;
};

struct JobOrderPipeline {
    using U = uint64_t;
    rn::Engine& e;
    std::vector<std::unique_ptr<rn::LaneEngine>>& lane;
    u64 nlanes;
    const rangesummary::CodeMap& codes;
    const CorpusCodes& ccodes;
    unsigned sa_stride;
    const one_expansion::Cert* cert;
    const std::string& raw;
    const std::string& hist;
    const std::string& workdir;
    std::vector<RangePlan>& ranges;
    std::vector<LocalWireSummary>& scans;
    std::vector<CarryIn>& carry_in;
    std::vector<GroupCarry>& full_carries;
    LocalWireComposer& composer;
    const FullConfig& full;
    u64 corpus_n;
    u64 slot_cap;
    u64 ready_credit, scan_window;
    std::vector<u8>& prod;
    DirectM1Stream* direct = nullptr;

    U K = 0, J = 0;
    bool cache_avail = false;
    std::atomic<bool> failed{false};
    std::atomic<bool> shutting{false};
    std::mutex mu, log_mu;
    std::condition_variable cv;
    std::exception_ptr first_error;

    finiteemit::SlotArena pool;
    U pool_cap = 0;
    finiteemit::MarkerBuffer pool_marker;
    U pool_marker_bytes = 0;
    std::map<U, U> free_blocks;
    std::vector<U> job_slot_off, job_slot_len;

    std::vector<U> job_range;
    std::vector<U> job_local_runs, job_rows, job_range_local_base;
    std::vector<uint16_t> job_first_code, job_last_code;
    U phase_jobs = 0, phase_m11 = 0;
    std::vector<std::unique_ptr<JobGridResult>> job_res;
    std::vector<finiteemit::Span> job_out_prev;
    std::vector<const finiteemit::Slot*> job_arena;
    std::unique_ptr<std::atomic<U>[]> job_tiles_left;
    std::vector<u8> job_order_done, job_grid_done;
    std::vector<U> range_jobs, range_load;
    std::vector<U> range_next_merge, range_done_jobs;
    std::vector<std::unique_ptr<RangeWiresAccumulator>> accum;
    std::vector<RangeRunStat> range_stat;
    std::vector<u8> scan_complete, first_b_known, range_ready, range_emitted;
    std::vector<unsigned> probe_first_b;
    std::vector<LocalWireSummary> verify_saved;
    bool verify_wires = false;
    std::vector<double> range_scan_t0, range_scan_wall, range_emit_wall;
    U next_claim_job = 0, retained_slots = 0, peak_retained_slots = 0;
    U composed_count = 0, emitted_count = 0, scans_done_count = 0, next_comp = 0;
    std::deque<U> ready_ranges;
    double compose_s_sum = 0;
    double first_emit_start_s = -1, last_scan_end_s = -1, last_emit_end_s = -1;
    U emit_before_all_scans = 0;
    U pending_peak = 0, ready_peak = 0, credit_hits = 0, scan_inflight_peak = 0;
    U tiles_total = 0;
    double expand_rows_sum = 0, expand_s_sum = 0, grid_s_sum = 0, tile_s_sum = 0, order_s_sum = 0;
    U order_calls_sum = 0, order_desc_sum = 0;
    double sink_s_sum = 0, cat_wait_s_sum = 0, merge_s_sum = 0;
    U boundary_probes = 0, boundary_desc = 0;
    U ordering_active = 0;
    double t_stream0 = 0, t_pool0 = 0;

    struct ActiveSlot {
        JobOrderPipeline* st = nullptr;
        U id = 0, team = 1;
        std::mutex mu;
        std::condition_variable cv;
        std::condition_variable tile_cv;
        U gen = 0;
        U workers_done = 0;
        bool active = false, done = false, shutdown = false;
        U range_id = 0;
        std::vector<PipeTile> tiles;
        std::vector<U> owner;
        std::atomic<U> next_tile{0};
        std::vector<std::unique_ptr<TeamRowPipe>> pipes;
        RangePlan rp;
        CarryIn in;
        GroupCarry full_carry;
        bool sentinel = false;
        finiteemit::Row sentinel_row{};
        U nrows = 0;
        U expected_m11 = 0;
    };
    std::unique_ptr<ActiveSlot[]> slots;
    std::vector<u8> slot_done, slot_running;
    U slot_count_ = 0;
    U slots_count() const { return slot_count_; }

    JobOrderPipeline(rn::Engine& e_, std::vector<std::unique_ptr<rn::LaneEngine>>& lane_,
                     U nlanes_, const rangesummary::CodeMap& codes_,
                     const CorpusCodes& ccodes_, unsigned sa_stride_,
                     const one_expansion::Cert* cert_, const std::string& raw_,
                     const std::string& hist_, const std::string& workdir_,
                     std::vector<RangePlan>& ranges_,
                     std::vector<LocalWireSummary>& scans_,
                     std::vector<CarryIn>& carry_in_,
                     std::vector<GroupCarry>& full_carries_,
                     LocalWireComposer& composer_, const FullConfig& full_,
                     U corpus_n_, U slot_cap_, U ready_credit_, U scan_window_,
                     std::vector<u8>& prod_, DirectM1Stream* direct_ = nullptr)
        : e(e_), lane(lane_), nlanes(nlanes_), codes(codes_), ccodes(ccodes_),
          sa_stride(sa_stride_), cert(cert_), raw(raw_), hist(hist_),
          workdir(workdir_), ranges(ranges_), scans(scans_), carry_in(carry_in_),
          full_carries(full_carries_), composer(composer_), full(full_),
          corpus_n(corpus_n_), slot_cap(slot_cap_), ready_credit(ready_credit_),
          scan_window(scan_window_), prod(prod_), direct(direct_) {
        K = ranges.size();
        J = e.emit->plan.jobs.size();
        cache_avail = e.emit->pair && e.emit->payload <= 56;
        job_range.assign(size_t(J), 0);
        job_local_runs.assign(size_t(J), 0);
        job_rows.assign(size_t(J), 0);
        job_range_local_base.assign(size_t(J), 0);
        job_first_code.assign(size_t(J), 0);
        job_last_code.assign(size_t(J), 0);
        U max_range_load = 0, max_job_d = 0;
        for (U g = 0; g < K; ++g) {
            range_jobs.push_back(ranges[size_t(g)].j1 - ranges[size_t(g)].j0);
            U ld = 0;
            for (U j = ranges[size_t(g)].j0; j < ranges[size_t(g)].j1; ++j) {
                job_range[size_t(j)] = g;
                const auto& jb = e.emit->plan.jobs[j];
                check(!jb.exact && jb.d > 0 && jb.d <= slot_cap,
                      "job pipeline unsupported job definition");
                const U lo = j == ranges[size_t(g)].j0 ? ranges[size_t(g)].first_lo : 0;
                const U hi = (j + 1 == ranges[size_t(g)].j1 &&
                              ranges[size_t(g)].last_hi != ~0ull)
                    ? ranges[size_t(g)].last_hi : jb.rows;
                check(lo == 0 && hi == jb.rows, "job pipeline job interval");
                ld += jb.d;
                max_job_d = std::max(max_job_d, jb.d);
            }
            range_load.push_back(ld);
            max_range_load = std::max(max_range_load, ld);
        }
        U total_descriptors = 0;
        for (U j = 0; j < J; ++j) {
            const U d = e.emit->plan.jobs[j].d;
            if (total_descriptors <= UINT64_MAX - d) total_descriptors += d;
            else total_descriptors = UINT64_MAX;
        }
        U total_capacity = nlanes > UINT64_MAX / slot_cap
            ? UINT64_MAX : nlanes * slot_cap;
        pool_cap = std::min<U>(total_capacity, total_descriptors);
        check(pool_cap >= max_job_d && pool_cap >= max_range_load,
              "job pipeline slot pool capacity");
        pool.resize(pool_cap);
        // W115: charged 1-bit-per-pooled-slot key-group marker (whole-pool cap
        // 707,355,168 B); over-cap geometries refuse in MarkerBuffer.
        pool_marker.allocate_pool(pool_cap);
        pool_marker_bytes = finiteemit::group_marker_bytes_pool(pool_cap);
        std::fprintf(stderr,
            "KEY_GROUP_MARKER path=pool slots=%llu bytes=%llu cap_bytes=%llu "
            "cap_slots=%llu per_lane_cap_bytes=%llu credit=charged_pool\n",
            (unsigned long long)pool_cap, (unsigned long long)pool_marker_bytes,
            (unsigned long long)finiteemit::GROUP_MARKER_MAX_BYTES_POOL,
            (unsigned long long)finiteemit::GROUP_MARKER_MAX_SLOTS_POOL,
            (unsigned long long)finiteemit::GROUP_MARKER_MAX_BYTES_PER_LANE);
        free_blocks[0] = pool_cap;
        job_slot_off.assign(size_t(J), ~0ull);
        job_slot_len.assign(size_t(J), 0);
        job_res.resize(size_t(J));
        job_out_prev.assign(size_t(J), finiteemit::Span{});
        job_arena.assign(size_t(J), nullptr);
        job_tiles_left = std::make_unique<std::atomic<U>[]>(size_t(J));
        for (U j = 0; j < J; ++j)
            job_tiles_left[size_t(j)].store(0, std::memory_order_relaxed);
        job_order_done.assign(size_t(J), 0);
        job_grid_done.assign(size_t(J), 0);
        range_next_merge.assign(size_t(K), 0);
        range_done_jobs.assign(size_t(K), 0);
        accum.resize(size_t(K));
        range_stat.resize(size_t(K));
        scan_complete.assign(size_t(K), 0);
        first_b_known.assign(size_t(K), 0);
        range_ready.assign(size_t(K), 0);
        range_emitted.assign(size_t(K), 0);
        probe_first_b.assign(size_t(K), 512);
        const char* ov = std::getenv("ONE_EXPANSION_VERIFY_WIRES");
        verify_wires = ov && std::string(ov) == "1";
        if (verify_wires) verify_saved.resize(size_t(K));
        range_scan_t0.assign(size_t(K), 0);
        range_scan_wall.assign(size_t(K), 0);
        range_emit_wall.assign(size_t(K), 0);
        prod.assign(size_t(K), 0);
    }

    void set_error(std::exception_ptr ep) {
        failed.store(true, std::memory_order_relaxed);
        {
            std::lock_guard<std::mutex> lk(mu);
            if (!first_error) first_error = ep;
            cv.notify_all();
        }
        if (slots) {
            for (U s = 0; s < slots_count(); ++s) {
                std::lock_guard<std::mutex> lk(slots[s].mu);
                slots[s].cv.notify_all();
                for (auto& p : slots[s].pipes) if (p) p->wake();
            }
        }
    }
    void check_failed() {
        if (failed.load(std::memory_order_relaxed))
            throw std::runtime_error("job pipeline failed");
    }

    U pool_alloc_locked(U d) {
        for (auto it = free_blocks.begin(); it != free_blocks.end(); ++it) {
            if (it->second < d) continue;
            const U off = it->first, rem = it->second - d;
            free_blocks.erase(it);
            if (rem) free_blocks[off + d] = rem;
            retained_slots += d;
            if (retained_slots > peak_retained_slots) peak_retained_slots = retained_slots;
            return off;
        }
        return ~0ull;
    }
    void pool_free_locked(U off, U d) {
        check(retained_slots >= d, "pool retained slot underflow");
        retained_slots -= d;
        auto it = free_blocks.lower_bound(off);
        if (it != free_blocks.begin()) {
            auto p = std::prev(it);
            if (p->first + p->second == off) {
                off = p->first;
                d += p->second;
                free_blocks.erase(p);
            }
        }
        it = free_blocks.lower_bound(off);
        if (it != free_blocks.end() && off + d == it->first) {
            d += it->second;
            free_blocks.erase(it);
        }
        free_blocks[off] = d;
    }

    void merge_locked(U g) {
        if (!accum[size_t(g)])
            accum[size_t(g)] = std::make_unique<RangeWiresAccumulator>(codes.n);
        auto& acc = *accum[size_t(g)];
        const U j0 = ranges[size_t(g)].j0, j1 = ranges[size_t(g)].j1;
        while (range_next_merge[size_t(g)] < j1 - j0) {
            const U j = j0 + range_next_merge[size_t(g)];
            if (!job_grid_done[size_t(j)]) break;
            auto& jr = *job_res[size_t(j)];
            const U base_local = acc.append(jr.d, jr.gr);
            job_local_runs[size_t(j)] = jr.local_runs;
            job_rows[size_t(j)] = jr.rows;
            job_range_local_base[size_t(j)] = base_local;
            job_first_code[size_t(j)] = jr.first_code;
            job_last_code[size_t(j)] = jr.last_code;
            acc.job_calls += jr.order_calls;
            acc.job_desc += jr.order_desc;
            acc.order_s += jr.order_s;
            acc.grid_s += jr.grid_s;
            acc.tile_plan_s += jr.tile_s;
            jr.clear_summary();
            auto& rs = range_stat[size_t(g)];
            rs.order_calls += jr.order_calls; rs.order_desc += jr.order_desc;
            rs.order_s += jr.order_s; rs.grid_s += jr.grid_s;
            rs.tile_plan_s += jr.tile_s;
            order_calls_sum += jr.order_calls; order_desc_sum += jr.order_desc;
            order_s_sum += jr.order_s; grid_s_sum += jr.grid_s;
            tile_s_sum += jr.tile_s;
            ++range_done_jobs[size_t(g)];
            ++range_next_merge[size_t(g)];
        }
        if (range_done_jobs[size_t(g)] == range_jobs[size_t(g)] &&
            !scan_complete[size_t(g)]) {
            LocalWireSummary ws = acc.finalize();
            if (g > 0) {
                check(ws.first_b == probe_first_b[size_t(g)],
                      "job pipeline range first byte differs from boundary probe at range " +
                      num(g));
                check(ws.first.code == codes.code(probe_first_b[size_t(g)]),
                      "job pipeline range first code differs from boundary probe at range " +
                      num(g));
            }
            if (verify_wires) verify_saved[size_t(g)] = ws;
            scans[size_t(g)] = std::move(ws);
            scan_complete[size_t(g)] = 1;
            const double end = now_s();
            const double wall = range_scan_t0[size_t(g)] > 0
                ? end - range_scan_t0[size_t(g)] : 0.0;
            range_scan_wall[size_t(g)] = wall;
            ++scans_done_count;
            if (scans_done_count == K) last_scan_end_s = end - t_stream0;
            std::lock_guard<std::mutex> lk(log_mu);
            std::fprintf(stderr,
                "RANGE_FRAG_SCAN g=%llu rows=%llu wall_s=%.6f end_s=%.6f retained=0 "
                "load=%llu overlap=1 job_pipeline=1\n",
                (unsigned long long)g, (unsigned long long)ranges[size_t(g)].rows,
                wall, end, (unsigned long long)range_load[size_t(g)]);
        }
    }

    void compose_locked() {
        while (next_comp < K && scan_complete[size_t(next_comp)] &&
               (next_comp + 1 == K || first_b_known[size_t(next_comp + 1)])) {
            const U g = next_comp;
            bool end_open = false;
            if (g + 1 < K)
                end_open = scans[size_t(g)].last_b == scans[size_t(g + 1)].first_b;
            const double t0 = now_s();
            composer.step(g, end_open);
            compose_s_sum += now_s() - t0;
            range_ready[size_t(g)] = 1;
            ready_ranges.push_back(g);
            if (ready_ranges.size() > ready_peak) ready_peak = ready_ranges.size();
            ++composed_count;
            const U pending = composed_count > emitted_count ? composed_count - emitted_count : 0;
            if (pending > pending_peak) pending_peak = pending;
            if (pending >= ready_credit) ++credit_hits;
            ++next_comp;
        }
        cv.notify_all();
    }

    void ordering_worker(U t) {
        try {
            auto& le = *lane[size_t(t)];
            for (;;) {
                check_failed();
                U j = 0, off = 0;
                {
                    std::unique_lock<std::mutex> lk(mu);
                    for (;;) {
                        if (failed.load(std::memory_order_relaxed) || shutting.load())
                            return;
                        if (next_claim_job >= J) return;
                        const auto& jb = e.emit->plan.jobs[next_claim_job];
                        const U o = pool_alloc_locked(jb.d);
                        if (o != ~0ull) {
                            j = next_claim_job++;
                            off = o;
                            break;
                        }
                        cv.wait(lk);
                    }
                    const U g = job_range[size_t(j)];
                    if (j == ranges[size_t(g)].j0 && range_scan_t0[size_t(g)] == 0)
                        range_scan_t0[size_t(g)] = now_s();
                    job_slot_off[size_t(j)] = off;
                    job_slot_len[size_t(j)] = e.emit->plan.jobs[j].d;
                    job_arena[size_t(j)] = pool.data() + off;
                    ++ordering_active;
                    if (ordering_active > scan_inflight_peak)
                        scan_inflight_peak = ordering_active;
                }
                const auto job = le.emit->plan.jobs[j];
                finiteemit::Slot* arena = pool.data() + off;
                finiteemit::GroupMarker job_marker = pool_marker.view(off, job.d);
                finiteemit::Counts c;
                one_expansion::OrderCacheStats ord_job;
                const double ord0 = now_s();
                one_expansion::order_cached(*le.emit, j, job, arena,
                                            le.sort_tmp.data(), c, cache_avail, ord_job,
                                            &job_marker);
                c.sort = now_s() - ord0;
                {
                    std::lock_guard<std::mutex> lk(mu);
                    if (j < e.emit->job_prefix.size() && j < le.emit->job_prefix.size()) {
                        e.emit->job_prefix[size_t(j)] = le.emit->job_prefix[size_t(j)];
                        e.emit->job_common_len[size_t(j)] = le.emit->job_common_len[size_t(j)];
                    }
                }
                finiteemit::Span prev{};
                {
                    const U g = job_range[size_t(j)];
                    std::unique_lock<std::mutex> lk(mu);
                    const bool first_of_range = (j == ranges[size_t(g)].j0);
                    cv.wait(lk, [&] {
                        return failed.load(std::memory_order_relaxed) ||
                               shutting.load() || first_of_range ||
                               job_order_done[size_t(j - 1)] != 0;
                    });
                    if (failed.load(std::memory_order_relaxed) || shutting.load())
                        return;
                    prev = first_of_range ? ranges[size_t(g)].prev_in
                                          : job_out_prev[size_t(j - 1)];
                    job_out_prev[size_t(j)] = le.emit->span(arena[job.d - 1]);
                    job_order_done[size_t(j)] = 1;
                    cv.notify_all();
                }
                const U g = job_range[size_t(j)];
                one_expansion::GridRange gr;
                one_expansion::GridAccum acc(*e.view, codes, *le.emit, cert,
                                             cache_avail, cache_avail, gr,
                                             finiteemit::key_meta_available(le.emit->payload));
                if (ranges[size_t(g)].row_base == 0 && j == ranges[size_t(g)].j0) {
                    const uint16_t end_pred = e.view->end_predecessor();
                    acc.init_sentinel(uint16_t(codes.code(uint16_t(end_pred))), e.n, end_pred);
                }
                const U known = std::max<U>(le.emit->skip(job.band), job.depth);
                const double g0 = now_s();
                acc.process_job(job, arena, job.d, known, prev, &job_marker);
                const double g1 = now_s();
                acc.finish();
                const double tp0 = now_s();
                one_expansion::DerivedWires dd = std::move(acc.derived());
                finiteemit::Emit::DirectTilePlan plan =
                    le.emit->plan_direct_tiles(j, job, 0, job.d, arena, TILE_GRAIN, &job_marker);
                const double tp1 = now_s();
                auto res = std::make_unique<JobGridResult>();
                res->d = std::move(dd);
                res->gr = std::move(gr);
                res->ord = ord_job;
                res->gr.order = ord_job;
                res->gr.grid_cpu = g1 - g0;
                res->local_runs = res->d.local_runs;
                res->rows = res->d.rows;
                res->first_code = res->gr.first_code;
                res->last_code = res->gr.last_code;
                res->order_calls = 1;
                res->order_desc = c.loaded;
                res->order_s = c.sort;
                res->grid_s = g1 - g0;
                res->tile_s = tp1 - tp0;
                res->prev = prev;
                res->plan = std::move(plan);
                res->valid = true;
                {
                    std::lock_guard<std::mutex> lk(mu);
                    job_res[size_t(j)] = std::move(res);
                    job_grid_done[size_t(j)] = 1;
                    if (ordering_active) --ordering_active;
                    const double m0 = now_s();
                    merge_locked(g);
                    compose_locked();
                    merge_s_sum += now_s() - m0;
                }
            }
        } catch (...) {
            set_error(std::current_exception());
        }
    }

    void expansion_worker(ActiveSlot& slot, U w) {
        try {
            finiteemit::Marks marks(e.emit->m, e.view->scratch_dir);
            const finiteemit::Emit& em = *e.emit;
            U seen_gen = 0;
            for (;;) {
                std::unique_lock<std::mutex> lk(slot.mu);
                slot.cv.wait(lk, [&] {
                    return failed.load(std::memory_order_relaxed) || slot.shutdown ||
                           (slot.active && slot.gen != seen_gen);
                });
                if (failed.load(std::memory_order_relaxed))
                    throw std::runtime_error("job pipeline failed");
                if (slot.shutdown) break;
                seen_gen = slot.gen;
                const U total = slot.tiles.size();
                lk.unlock();
                for (;;) {
                    if (failed.load(std::memory_order_relaxed))
                        throw std::runtime_error("job pipeline failed");
                    const U i = slot.next_tile.fetch_add(1, std::memory_order_relaxed);
                    if (i >= total) break;
                    const PipeTile& pt = slot.tiles[size_t(i)];
                    const U pj = pt.job;
                    const finiteemit::Slot* pbase = pt.arena;
                    const finiteemit::Span pprev = pt.tile.prev;
                    const U pstart = pt.tile.start, plen = pt.tile.len;
                    auto& pipe = *slot.pipes[size_t(w)];
                    pipe.begin(i);
                    {
                        std::lock_guard<std::mutex> lk2(slot.mu);
                        slot.owner[size_t(i)] = w;
                        slot.tile_cv.notify_one();
                    }
                    const auto job = em.plan.jobs[pj];
                    finiteemit::GroupMarker tile_marker =
                        pool_marker.view(pt.marker_base + pstart, plen);
                    finiteemit::Counts c;
                    const double t0 = now_s();
                    if (row_sideband_enabled())
                        em.template expand<0>(pj, job, pbase + pstart,
                                              pprev, marks, pipe, c, plen, cache_avail,
                                              finiteemit::key_meta_available(em.payload),
                                              &tile_marker);
                    else
                        em.template expand<1>(pj, job, pbase + pstart,
                                              pprev, marks, pipe, c, plen, cache_avail,
                                              finiteemit::key_meta_available(em.payload),
                                              &tile_marker);
                    const double t1 = now_s();
                    {
                        std::lock_guard<std::mutex> lk2(mu);
                        expand_rows_sum += double(c.rows);
                        expand_s_sum += t1 - t0;
                    }
                    const U left =
                        job_tiles_left[size_t(pj)].fetch_sub(1, std::memory_order_acq_rel) - 1;
                    if (left == 0) {
                        std::lock_guard<std::mutex> lk2(mu);
                        const U off = job_slot_off[size_t(pj)];
                        const U len = job_slot_len[size_t(pj)];
                        check(off != ~0ull, "released job has no slot block");
                        job_tiles_left[size_t(pj)].store(0, std::memory_order_relaxed);
                        pool_free_locked(off, len);
                        cv.notify_all();
                    }
                }
                // W81 generation barrier: the coordinator must not reuse this
                // slot until every expansion worker has left this generation.
                {
                    std::lock_guard<std::mutex> lk2(slot.mu);
                    ++slot.workers_done;
                    slot.cv.notify_all();
                }
            }
        } catch (...) {
            set_error(std::current_exception());
        }
    }

    void range_coordinator(ActiveSlot& slot) {
        try {
            U seen_gen = 0;
            for (;;) {
                RangePlan rp;
                CarryIn in;
                GroupCarry fc;
                bool sentinel = false;
                finiteemit::Row sent_row{};
                U nrows = 0, rid = 0, expected_m11 = 0;
                {
                    std::unique_lock<std::mutex> lk(slot.mu);
                    slot.cv.wait(lk, [&] {
                        return failed.load(std::memory_order_relaxed) || slot.shutdown ||
                               (slot.active && slot.gen != seen_gen);
                    });
                    if (failed.load(std::memory_order_relaxed))
                        throw std::runtime_error("job pipeline failed");
                    if (slot.shutdown) break;
                    seen_gen = slot.gen;
                    rp = slot.rp; in = slot.in; fc = slot.full_carry;
                    sentinel = slot.sentinel; sent_row = slot.sentinel_row;
                    nrows = slot.nrows; rid = slot.range_id;
                    expected_m11 = slot.expected_m11;
                }
                {
                    std::lock_guard<std::mutex> lk(mu);
                    if (first_emit_start_s < 0.0)
                        first_emit_start_s = now_s() - t_stream0;
                    if (scans_done_count < K) ++emit_before_all_scans;
                }
                PipelineRangeEmitter em(codes, ccodes, sa_stride, rid, rp, in, full,
                                        workdir, fc, corpus_n, raw, hist, nrows, e.n);
                if (sentinel) em.put(sent_row);
                const U total_tiles = slot.tiles.size();
                U current_job = ~0ull, job_emitted = 0;
                U emitted_jobs = 0, total_rows = 0;
                double cat_wait = 0, sink_wall = 0;
                for (U i = 0; i < total_tiles; ++i) {
                    const PipeTile& pt = slot.tiles[size_t(i)];
                    if (pt.job != current_job) {
                        if (current_job != ~0ull)
                            check(job_emitted == e.emit->plan.jobs[current_job].rows,
                                  "job pipeline job row mass mismatch");
                        current_job = pt.job;
                        job_emitted = 0;
                    }
                    const U remaining = pt.job_rows - job_emitted;
                    U owner = ~0ull;
                    {
                        std::unique_lock<std::mutex> lk(slot.mu);
                        const double tw = now_s();
                        slot.tile_cv.wait(lk, [&] {
                            return failed.load(std::memory_order_relaxed) ||
                                   slot.owner[size_t(i)] != ~0ull;
                        });
                        cat_wait += now_s() - tw;
                        if (failed.load(std::memory_order_relaxed))
                            throw std::runtime_error("job pipeline failed");
                        owner = slot.owner[size_t(i)];
                    }
                    const double ts0 = now_s();
                    const U rows = slot.pipes[size_t(owner)]->drain(em, i, remaining);
                    sink_wall += now_s() - ts0;
                    job_emitted += rows;
                    total_rows += rows;
                    if (pt.tile.last) {
                        check(job_emitted == pt.job_rows,
                              "job pipeline job row mass mismatch");
                        ++emitted_jobs;
                    }
                }
                if (current_job != ~0ull)
                    check(job_emitted == e.emit->plan.jobs[current_job].rows,
                          "job pipeline job row mass mismatch");
                check(total_rows == nrows - (sentinel ? 1 : 0),
                      "job pipeline range row coverage");
                Frag f = em.finish();
                check(f.m11.size() == expected_m11,
                      "job pipeline per-job m11 phase grid mismatch at range " + num(rid) +
                      ": fragment=" + num(f.m11.size()) + " expected=" + num(expected_m11));
                write_range_fragment(f, rid, workdir, direct);
                const double wall = now_s() - em.begin;
                {
                    std::lock_guard<std::mutex> lk(log_mu);
                    std::fprintf(stderr,
                        "RANGE_FRAG_RANGE g=%llu rows=%llu chi_bytes=%llu tail_bytes=%llu "
                        "group_bytes=%llu wall_s=%.6f end_s=%.6f overlap=1 job_pipeline=1\n",
                        (unsigned long long)rid, (unsigned long long)total_rows,
                        (unsigned long long)em.a.chi_bytes,
                        (unsigned long long)em.a.tail_bytes,
                        (unsigned long long)em.a.group_bytes, wall, now_s());
                }
                {
                    std::unique_lock<std::mutex> lk(slot.mu);
                    slot.cv.wait(lk, [&] {
                        return failed.load(std::memory_order_relaxed) || slot.shutdown ||
                               slot.workers_done == slot.team;
                    });
                    if (failed.load(std::memory_order_relaxed))
                        throw std::runtime_error("job pipeline failed");
                    slot.active = false;
                    slot.done = true;
                    slot.cv.notify_all();
                }
                {
                    std::lock_guard<std::mutex> lk(mu);
                    prod[size_t(rid)] = 1;
                    range_emitted[size_t(rid)] = 1;
                    range_emit_wall[size_t(rid)] = wall;
                    last_emit_end_s = now_s() - t_stream0;
                    sink_s_sum += (sink_wall + cat_wait);
                    cat_wait_s_sum += cat_wait;
                    ++emitted_count;
                    if (slot.id < slot_done.size())
                        slot_done[size_t(slot.id)] = 1;
                    cv.notify_all();
                }
            }
        } catch (...) {
            set_error(std::current_exception());
        }
    }

    void probe_first_bytes() {
        t_pool0 = now_s();
        if (K <= 1) return;
        std::atomic<U> next{1};
        std::vector<std::exception_ptr> errs(static_cast<size_t>(nlanes), nullptr);
        std::vector<std::thread> pool_threads;
        const U workers = std::max<U>(1, std::min<U>(nlanes, K - 1));
        for (U t = 0; t < workers; ++t) {
            pool_threads.emplace_back([&, t] {
                try {
                    for (;;) {
                        U g = next.fetch_add(1, std::memory_order_relaxed);
                        if (g >= K) break;
                        const u64 j0 = ranges[size_t(g)].j0;
                        BoundaryByteProbe pb = scan_job_boundary_bytes(e, j0);
                        check(pb.first_byte < 512, "job pipeline boundary first byte extent");
                        probe_first_b[size_t(g)] = pb.first_byte;
                        std::lock_guard<std::mutex> lk(mu);
                        scans[size_t(g)].first_b = pb.first_byte;
                        scans[size_t(g)].first.code = codes.code(pb.first_byte);
                        first_b_known[size_t(g)] = 1;
                        ++boundary_probes;
                        boundary_desc += pb.descriptors;
                    }
                } catch (...) { errs[size_t(t)] = std::current_exception(); }
            });
        }
        for (auto& th : pool_threads) th.join();
        for (const auto& ex : errs) if (ex) std::rethrow_exception(ex);
        first_b_known[0] = 0;
        std::lock_guard<std::mutex> lk(log_mu);
        std::fprintf(stderr,
            "RANGE_FRAG_JOB_BOUNDARY ranges=%llu probes=%llu descriptors=%llu wall_s=%.6f\n",
            (unsigned long long)K, (unsigned long long)boundary_probes,
            (unsigned long long)boundary_desc, now_s() - t_pool0);
    }

    PipelineCounters run() {
        check(K > 0 && J > 0, "empty job pipeline");
        t_stream0 = now_s();
        probe_first_bytes();
        t_stream0 = now_s();
        const double proc_cpu0 = process_cpu_s();
        const double child_cpu0 = children_cpu_s();
        // W89: 32 active range slots match the ~33 ranges the bounded lane
        // slot pool can hold at production scale, so every dispatched range
        // keeps a full adaptive expansion team instead of idling unwired slots.
        const U slot_count = std::max<U>(1, std::min<U>(std::min<U>(nlanes, K), 32));
        const U team = std::max<U>(1, std::min<U>(16, (nlanes + slot_count - 1) / slot_count));
        slots = std::make_unique<ActiveSlot[]>(size_t(slot_count));
        slot_count_ = slot_count;
        slot_done.assign(size_t(slot_count), 0);
        slot_running.assign(size_t(slot_count), 0);
        for (U s = 0; s < slot_count; ++s) {
            auto& sl = slots[size_t(s)];
            sl.st = this; sl.id = s; sl.team = team;
            sl.pipes.reserve(size_t(team));
            for (U w = 0; w < team; ++w)
                sl.pipes.push_back(std::make_unique<TeamRowPipe>(
                    e.emit->stop, row_sideband_enabled(), &failed));
        }
        std::vector<std::thread> ord_threads, exp_threads, coord_threads;
        ord_threads.reserve(size_t(nlanes));
        for (U t = 0; t < nlanes; ++t)
            ord_threads.emplace_back([this, t] { ordering_worker(t); });
        for (U s = 0; s < slot_count; ++s) {
            ActiveSlot& sl = slots[size_t(s)];
            for (U w = 0; w < team; ++w)
                exp_threads.emplace_back([this, &sl, w] { expansion_worker(sl, w); });
            coord_threads.emplace_back([this, &sl] { range_coordinator(sl); });
        }
        try {
            for (;;) {
                std::unique_lock<std::mutex> lk(mu);
                cv.wait(lk, [&] {
                    if (failed.load(std::memory_order_relaxed) || emitted_count == K)
                        return true;
                    if (!ready_ranges.empty()) return true;
                    for (U s = 0; s < slot_count; ++s)
                        if (slot_running[size_t(s)] && slot_done[size_t(s)]) return true;
                    return false;
                });
                if (failed.load(std::memory_order_relaxed))
                    throw std::runtime_error("job pipeline failed");
                for (U s = 0; s < slot_count; ++s) {
                    if (slot_running[size_t(s)] && slot_done[size_t(s)]) {
                        slot_running[size_t(s)] = 0;
                        slot_done[size_t(s)] = 0;
                    }
                }
                for (U s = 0; s < slot_count && !ready_ranges.empty(); ++s) {
                    if (slot_running[size_t(s)]) continue;
                    ActiveSlot& sl = slots[size_t(s)];
                    const U g = ready_ranges.front();
                    ready_ranges.pop_front();
                    range_ready[size_t(g)] = 0;
                    U expected_m11 = 0;
                    {
                        const U stride = 1ULL << sa_stride;
                        U closed_sum = 0;
                        for (U j = ranges[size_t(g)].j0; j < ranges[size_t(g)].j1; ++j) {
                            const U base = ranges[size_t(g)].first_run +
                                           job_range_local_base[size_t(j)];
                            bool cont = false;
                            if (j + 1 < ranges[size_t(g)].j1)
                                cont = job_last_code[size_t(j)] == job_first_code[size_t(j + 1)];
                            else
                                cont = ranges[size_t(g)].end_open != 0;
                            const U lr = job_local_runs[size_t(j)];
                            check(lr >= (cont ? 1u : 0u),
                                  "job pipeline job closed-run accounting");
                            const U closed = lr - (cont ? 1u : 0u);
                            closed_sum += closed;
                            if (closed) {
                                const U first = (base + stride - 1) / stride * stride;
                                if (first < base + closed)
                                    expected_m11 += (base + closed - 1 - first) / stride + 1;
                            }
                            ++phase_jobs;
                        }
                        check(closed_sum == ranges[size_t(g)].runs,
                              "job pipeline per-job closed run sum differs from range runs");
                        phase_m11 += expected_m11;
                    }
                    std::vector<PipeTile> tiles;
                    finiteemit::Span chain = ranges[size_t(g)].prev_in;
                    U ntiles = 0;
                    for (U j = ranges[size_t(g)].j0; j < ranges[size_t(g)].j1; ++j) {
                        auto& jr = *job_res[size_t(j)];
                        auto& pl = jr.plan;
                        if (!pl.tiles.empty()) pl.tiles[0].prev = chain;
                        for (auto& t : pl.tiles) {
                            PipeTile pt;
                            pt.tile = std::move(t);
                            pt.arena = job_arena[size_t(j)];
                            pt.job = j;
                            pt.job_rows = e.emit->plan.jobs[j].rows;
                            pt.marker_base = job_slot_off[size_t(j)];
                            tiles.push_back(std::move(pt));
                            ++ntiles;
                        }
                        if (pl.out_valid) chain = pl.out_prev;
                        job_tiles_left[size_t(j)].store(pl.tiles.size(),
                                                        std::memory_order_release);
                        job_res[size_t(j)].reset();
                    }
                    for (auto& p : sl.pipes) p->reset();
                    {
                        std::lock_guard<std::mutex> lk2(sl.mu);
                        sl.range_id = g;
                        sl.tiles = std::move(tiles);
                        sl.owner.assign(sl.tiles.size(), ~0ull);
                        sl.next_tile.store(0, std::memory_order_relaxed);
                        sl.rp = ranges[size_t(g)];
                        sl.in = carry_in[size_t(g)];
                        sl.full_carry = full_carries[size_t(g)];
                        sl.sentinel = (sl.rp.row_base == 0);
                        if (sl.sentinel)
                            sl.sentinel_row = finiteemit::row(e.n, 0, e.view->end_predecessor());
                        sl.nrows = sl.rp.rows;
                        sl.expected_m11 = expected_m11;
                        sl.workers_done = 0;
                        sl.gen += 1;
                        sl.active = true;
                        sl.done = false;
                        sl.cv.notify_all();
                    }
                    slot_running[size_t(s)] = 1;
                    tiles_total += ntiles;
                    for (U j = ranges[size_t(g)].j0; j < ranges[size_t(g)].j1; ++j) {
                        if (job_tiles_left[size_t(j)].load(std::memory_order_acquire) == 0) {
                            const U off = job_slot_off[size_t(j)];
                            const U len = job_slot_len[size_t(j)];
                            pool_free_locked(off, len);
                        }
                    }
                    cv.notify_all();
                }
                if (emitted_count == K) break;
            }
        } catch (...) {
            set_error(std::current_exception());
        }
        shutting.store(true, std::memory_order_relaxed);
        for (U s = 0; s < slot_count; ++s) {
            ActiveSlot& sl = slots[s];
            {
                std::lock_guard<std::mutex> lk(sl.mu);
                sl.shutdown = true;
                sl.active = false;
                sl.cv.notify_all();
            }
            for (auto& p : sl.pipes) if (p) p->wake();
        }
        {
            std::lock_guard<std::mutex> lk(mu);
            cv.notify_all();
        }
        for (auto& th : ord_threads) th.join();
        for (auto& th : exp_threads) th.join();
        for (auto& th : coord_threads) th.join();
        if (first_error) std::rethrow_exception(first_error);
        if (verify_wires) {
            std::atomic<U> next_v{0};
            std::vector<std::exception_ptr> verr(size_t(nlanes), nullptr);
            const U vworkers = std::max<U>(1, std::min<U>(nlanes, K));
            std::vector<std::thread> vpool;
            for (U t = 0; t < vworkers; ++t) {
                vpool.emplace_back([&, t] {
                    try {
                        for (;;) {
                            const U g = next_v.fetch_add(1, std::memory_order_relaxed);
                            if (g >= K) break;
                            LocalWireSummary ref = scan_local_lane(
                                *lane[size_t(t)], e.n, *e.view, codes, ranges[size_t(g)]);
                            check_local_wire_equal(verify_saved[size_t(g)], ref,
                                                   "job pipeline grid vs Wires expansion");
                        }
                    } catch (...) { verr[size_t(t)] = std::current_exception(); }
                });
            }
            for (auto& th : vpool) th.join();
            for (const auto& ex : verr) if (ex) std::rethrow_exception(ex);
            std::fprintf(stderr, "VERIFY_WIRES_EXACT=1 ranges=%llu source=job_pipeline\n",
                         (unsigned long long)K);
            verify_saved.clear();
        }
        PipelineCounters pc;
        pc.ranges = K;
        pc.jobs = J;
        U total_job_rows = 0;
        for (U g = 0; g < K; ++g)
            total_job_rows += ranges[size_t(g)].rows -
                (ranges[size_t(g)].row_base == 0 ? 1 : 0);
        pc.rows = total_job_rows;
        pc.order_calls = order_calls_sum;
        pc.order_desc = order_desc_sum;
        pc.expand_rows = static_cast<U>(expand_rows_sum);
        pc.order_s = order_s_sum;
        pc.expand_s = expand_s_sum;
        pc.wall_s = now_s() - t_stream0;
        pc.tiles = tiles_total;
        pc.order_workers = nlanes;
        pc.expand_threads = slot_count * team;
        pc.active_range_cap = slot_count;
        pc.grid_s = grid_s_sum;
        pc.tile_plan_s = tile_s_sum;
        pc.compose_s = compose_s_sum;
        for (U g = 0; g < K; ++g) {
            pc.scan_wall_sum += range_scan_wall[size_t(g)];
            pc.emit_wall_sum += range_emit_wall[size_t(g)];
        }
        pc.sink_s = sink_s_sum;
        pc.cat_wait_s = cat_wait_s_sum;
        pc.merge_s = merge_s_sum;
        for (U s = 0; s < slot_count; ++s)
            for (auto& p : slots[size_t(s)].pipes)
                if (p) { pc.pipe_block_s += p->blocked; pc.drain_wait_s += p->wait_s; }
        pc.proc_cpu_s = process_cpu_s() - proc_cpu0;
        pc.child_cpu_s = children_cpu_s() - child_cpu0;
        pc.total_cpu_s = pc.proc_cpu_s + pc.child_cpu_s;
        pc.avg_cores = pc.wall_s > 0 ? pc.total_cpu_s / pc.wall_s : 0;
        const double work = pc.order_s + pc.grid_s + pc.tile_plan_s +
                            pc.expand_s;
        pc.lane_occupancy = pc.wall_s > 0 && nlanes > 0
            ? std::min(1.0, work / (double(nlanes) * pc.wall_s)) : 0;
        pc.first_emit_start_s = first_emit_start_s;
        pc.last_scan_end_s = last_scan_end_s;
        pc.last_emit_end_s = last_emit_end_s;
        pc.overlap_s = (first_emit_start_s >= 0 && last_scan_end_s > first_emit_start_s)
            ? last_scan_end_s - first_emit_start_s : 0;
        pc.emit_before_all_scans = emit_before_all_scans;
        pc.pending_peak = pending_peak;
        pc.ready_queue_peak = ready_peak;
        pc.credit_hits = credit_hits;
        pc.scan_inflight_peak = scan_inflight_peak;
        pc.ready_credit = ready_credit;
        pc.scan_window = scan_window;
        pc.pool_cap = pool_cap;
        pc.peak_retained_slots = peak_retained_slots;
        pc.marker_pool_bytes = pool_marker_bytes;
        pc.marker_peak_bytes = finiteemit::MarkerCredit::peak_bytes.load(std::memory_order_relaxed);
        finiteemit::MarkerCredit::report("job_pipeline");
        pc.boundary_probes = boundary_probes;
        pc.boundary_desc = boundary_desc;
        pc.phase_jobs = phase_jobs;
        pc.phase_m11 = phase_m11;
        return pc;
    }
};

}  // namespace job_pipeline
