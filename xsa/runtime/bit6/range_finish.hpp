#include "../lane_limit.hpp"
// Private --scanners path. The row producer cuts at fresh runs on the m1 grid.
// Summarize those ranges concurrently, prefix only their bounded summaries,
// then replay each range with its exact incoming state to emit the fragments.
namespace rowfinish {

struct MappedRange {
    const Frame* rows = nullptr;
    size_t bytes = 0;
    MappedRange(const std::string& file, uint64_t count) {
        int fd = ::open(file.c_str(), O_RDONLY | O_CLOEXEC);
        struct stat st{};
        pf_check(fd >= 0 && !::fstat(fd, &st) && count && count <= SIZE_MAX/sizeof(Frame) &&
                 uint64_t(st.st_size) == count*sizeof(Frame), "row range size differs from manifest: " + file);
        bytes = size_t(st.st_size);
        void* map = ::mmap(nullptr, bytes, PROT_READ, MAP_PRIVATE, fd, 0);
        pf_check(map != MAP_FAILED && !::close(fd), "map row range: " + file);
        rows = static_cast<const Frame*>(map);
    }
    MappedRange(const MappedRange&) = delete;
    ~MappedRange() { ::munmap(const_cast<Frame*>(rows), bytes); }
};

// Between fresh runs, advance() always clamps all lengths at threshold m3,
// then raises the two endpoint columns to at least the boundary LCP. Both
// comparisons are STRICT: equality preserves the old witness and active bit.
// For one incoming column x the interval [max_raise[c], min_clamp] is exactly
// where it survives every operation. Below the interval it converges with a
// cold (-1) column at a raise; above it a clamp clears it. An EMPTY interval
// means all inputs converged: the later of the crossing raise/clamp overwrote
// every possibility, including its witness. These are STATE transfers only;
// the witness stream itself is produced by replay from the resolved seed.
struct ScanSummary {
    NRun first{};
    uint64_t first_top=0, first_interior=INF, runs=0;
    int64_t min_clamp=INT64_MAX;
    std::array<int64_t,256> max_raise;
    ChiSweepState cold{};
    std::array<uint64_t,256> count{}, bytes{};
    // The last PF_RUNDIR_OCC occurrences always include a forced m13 sample.
    std::array<std::vector<uint64_t>,256> tail;
    ScanSummary() { max_raise.fill(-1); }

    void scan(const Frame* frames, const BandBoundary& band, uint64_t prev, const CorpusCodes& codes) {
        SweepImpl<ChiNullSink> sweep(codes.n, {}, false);
        RunScanner scanner(prev);
        auto closed = [&](const NRun& r, uint64_t top, uint64_t interior) {
            if (!runs) { first=r; first_top=top; first_interior=interior; }
            else {
                pf_check(sweep.p != r.c, "range summary did not close a maximal run");
                min_clamp=std::min(min_clamp,int64_t(std::min(sweep.previous_interior,top)));
                for (unsigned c : {unsigned(sweep.p),unsigned(r.c)})
                    max_raise[c]=std::max(max_raise[c],int64_t(top));
            }
            sweep.advance(r,top,interior);
            auto& t=tail[r.c];
            const uint64_t k=band.first_run+runs++;
            if (t.size()<PF_RUNDIR_OCC) t.push_back(k);
            else t[count[r.c]%PF_RUNDIR_OCC]=k;
            ++count[r.c]; bytes[r.c]+=r.len;
        };
        for (uint64_t j=0; j<band.rows; ++j) scanner.push(frames[j],band.first_row+j,codes,closed);
        closed(scanner.run,scanner.top,scanner.interior);
        sweep.saveState(cold);
    }

    void apply(const BandBoundary& band, GroupCarry& g) const {
        pf_check(g.run_base==band.first_run && g.row_base==band.first_row &&
                 (g.first || g.c!=first.c), "range summary disagrees with incoming run boundary");
        // Apply the first transition normally. Its threshold needs the PREVIOUS
        // range's final interior, and its left witness is that run's tail.
        SweepImpl<ChiNullSink> seam(g.n, {}, false);
        seam.m=g.m; seam.p=g.p; seam.p_sa_last=g.p_sa_last;
        seam.first=g.first; seam.previous_interior=g.previous_interior;
        for (unsigned c=0; c<256; ++c) {
            seam.rr_len[c]=g.rr_len[c]; seam.rr_act[c]=g.rr_act[c]; seam.rr_pos[c]=g.rr_pos[c];
        }
        seam.heapInit(); seam.advance(first,first_top,first_interior);
        for (unsigned c=0; c<256; ++c) {
            const int64_t x=seam.rr_len[c];
            if (max_raise[c]>min_clamp || x<max_raise[c]) {
                g.rr_len[c]=cold.rr_len[c]; g.rr_act[c]=cold.rr_act[c]; g.rr_pos[c]=cold.rr_pos[c];
            } else if (x>min_clamp) {
                g.rr_len[c]=min_clamp; g.rr_act[c]=0; g.rr_pos[c]=0;
            } else {
                g.rr_len[c]=x; g.rr_act[c]=seam.rr_act[c]; g.rr_pos[c]=seam.rr_pos[c];
            }
            // END's act and pos are never tested or emitted by threshold_reset.
            // Its length still obeys the heap comparisons, including clamping.
            const uint64_t end=g.occ[c]+count[c];
            uint64_t start=g.occ[c];
            if (count[c]>=PF_RUNDIR_OCC) start=(end-1)/PF_RUNDIR_OCC*PF_RUNDIR_OCC;
            for (uint64_t occ=start; occ<end; ++occ) {
                const uint64_t k=tail[c][(occ-g.occ[c])%PF_RUNDIR_OCC];
                if (!(occ%PF_RUNDIR_OCC) || k-g.lastSample[c]>=PF_RUNDIR_GAP) {
                    g.lastSample[c]=k; g.lastSampleOcc[c]=occ; g.sample_group[c]=band.first_row;
                }
            }
            g.occ[c]=end; g.cum[c]+=bytes[c];
        }
        g.first=false; g.m=cold.m; g.p=cold.p; g.p_sa_last=cold.p_sa_last;
        g.previous_interior=cold.previous_interior; g.prev=cold.p_sa_last;
        g.c=uint8_t(cold.p); g.boundary_fresh=true;
        g.row_base+=band.rows; g.idx_row=g.row_base; g.run_base+=runs;
    }
};

// Verify each predicted live seed against the outgoing state of the actual
// worker before publication. Starting from a cold range 0, this checks the
// whole prefix chain without serializing any scans. Closed-run payload fields
// and patch history are not incoming state; END never emits a witness.
static bool same_live_seed(const GroupCarry& a, const GroupCarry& b) {
    return a.n==b.n && a.row_base==b.row_base && a.run_base==b.run_base && a.prev==b.prev &&
           !a.open && !b.open && a.c==b.c && a.boundary_fresh && b.boundary_fresh &&
           a.first==b.first && a.m==b.m && a.p==b.p && a.p_sa_last==b.p_sa_last &&
           a.previous_interior==b.previous_interior && a.rr_len==b.rr_len &&
           std::equal(a.rr_act.begin()+1,a.rr_act.end(),b.rr_act.begin()+1) &&
           std::equal(a.rr_pos.begin()+1,a.rr_pos.end(),b.rr_pos.begin()+1) &&
           a.idx_row==b.idx_row && a.occ==b.occ && a.cum==b.cum && a.lastSample==b.lastSample &&
           a.lastSampleOcc==b.lastSampleOcc && a.sample_group==b.sample_group;
}

template<class F> static void parallel_ranges(size_t count, F f) {
    std::vector<std::thread> threads;
    std::vector<std::exception_ptr> errors(count);
    try {
        for (size_t k=0; k<count; ++k) threads.emplace_back([&,k]{
            try { f(k); } catch (...) { errors[k]=std::current_exception(); }
        });
    } catch (...) { for (auto& t : threads) t.join(); throw; }
    for (auto& t : threads) t.join();
    for (const auto& e : errors) if (e) std::rethrow_exception(e);
}

static int finish_ranges(const char* hist, const std::string& dir, const char* out,
                         unsigned k, unsigned stride,uint64_t grant, const ContextHooks& ctx) {
    const double entry=now_s();
    const CorpusCodes codes(hist);
    const auto bands=read_band_manifest(dir+"/ranges.json");
    pf_check(k>=2 && k<=xsa_limits::SHARDS && bands.size()==k, "range count differs from --scanners");
    pf_check(stride>=PF_SA_STRIDE_MIN && stride<=PF_SA_STRIDE_MAX, "invalid range m11 stride");
    pf_check(!std::getenv("XSA_FINISH_CHI_DUMP") && !std::getenv("XSA_FINISH_PENDING_PROBE"),
             "single-sweep diagnostics cannot run with --scanners");
    std::vector<std::unique_ptr<MappedRange>> maps;
    std::vector<std::string> groups(k), carries(k), chi(k), seeds(k);
    uint64_t covered=0;
    for (unsigned i=0; i<k; ++i) {
        const auto& b=bands[i];
        pf_check(b.first_row==covered && b.fresh && b.rows && b.rows<=codes.n-covered &&
                 !(b.first_run%M1_BLOCK_RUNS), "ranges must cover fresh runs on the m1 grid");
        covered+=b.rows;
        const std::string suffix="."+std::to_string(i);
        maps.emplace_back(new MappedRange(dir+"/rows"+suffix,b.rows));
        groups[i]=dir+"/group"+suffix; carries[i]=dir+"/carry"+suffix;
        chi[i]=dir+"/chi"+suffix; seeds[i]=dir+"/seed"+suffix;
    }
    pf_check(covered==codes.n,"range rows do not cover histogram extent");
    std::vector<ScanSummary> summaries(k-1); // no successor needs the last seed
    std::vector<void*> context(k);
    parallel_ranges(k,[&](size_t i){
        const auto& b=bands[i];
        if (i+1<k) {
            uint64_t prev=codes.n-1;
            if (i) {
                const Frame& f=maps[i-1]->rows[bands[i-1].rows-1];
                prev=f.pos | uint64_t((f.tag>>9)&2047)<<32;
            }
            summaries[i].scan(maps[i]->rows,b,prev,codes);
        }
        context[i]=ctx.encode(ctx.source,b.first_row,maps[i]->rows,b.rows);
    });
    const double after_scout=now_s();
    GroupCarry seed; seed.n=codes.n;
    for (unsigned i=1; i<k; ++i) {
        summaries[i-1].apply(bands[i-1],seed);
        pf_check(seed.run_base==bands[i].first_run,"range start differs from counted runs");
        seed.save(seeds[i]);
    }
    const double after_prefix=now_s();
    parallel_ranges(k,[&](size_t i){
        RowRange range;
        range.from=bands[i].first_row; range.to=range.from+bands[i].rows;
        if (i) range.carry_in=seeds[i];
        range.carry_out=carries[i]; range.chi_fragment=chi[i]; range.mapped_rows=maps[i]->rows;
        finish_row_stream(hist,dir.c_str(),groups[i].c_str(),range,nullptr,stride);
    });
    const double after_scan=now_s();
    maps.clear();
    // Seeds contain only live sampling state. Collect the repairs recorded by
    // the actual writers in rank order, as required by the existing assembler.
    std::vector<std::array<uint64_t,4>> fixes;
    for (unsigned i=0; i<k; ++i) {
        auto carry=GroupCarry::load(carries[i]);
        pf_check(!carry.ledger_compact,
                 "compact repair-ledger carry ROWLEDG1 omits historical m13 repairs and cannot be used by --scanners range finish");
        if (i+1<k) {
            const auto seed = GroupCarry::load(seeds[i+1]);
            pf_check(!seed.ledger_compact,
                     "compact repair-ledger carry ROWLEDG1 cannot be used as a --scanners range seed");
            pf_check(same_live_seed(carry,seed),
                     "range seed differs from predecessor at seam " + std::to_string(i+1));
        }
        fixes.insert(fixes.end(),carry.fixes.begin(),carry.fixes.end());
        if (i+1==k) { carry.fixes=std::move(fixes); carry.save(carries[i]); }
        ctx.join(ctx.state,bands[i].first_row,bands[i].rows,context[i]);
    }
    ContextTrailer t{}; ctx.finish(ctx.state,&t);
    const std::string trailer=dir+"/trailer";
    int fd=::open(trailer.c_str(), O_CREAT|O_EXCL|O_WRONLY|O_CLOEXEC,0600);
    pf_check(fd>=0 && t.docs && t.docs<codes.n,"create range context trailer");
    pf_write_full(fd,&t.m20_size,8,"context length"); pf_write_full(fd,t.m20,t.m20_size,"context bytes");
    pf_write_full(fd,&t.docs,8,"document count"); pf_write_full(fd,&t.m15_size,8,"document starts length");
    pf_write_full(fd,t.m15,t.m15_size,"document starts"); pf_check(!::close(fd),"close context trailer");
    const double assembled=now_s();
    assembler::assemble(out,groups,carries,chi,dir+"/union",trailer,grant);
    fprintf(stderr,"XSA_RANGE_FINISH scanners=%u rows=%" PRIu64 " scout_context=%.6f prefix=%.6f"
            " scan=%.6f join=%.6f assemble=%.6f total=%.6f\n",k,codes.n,after_scout-entry,
            after_prefix-after_scout,after_scan-after_prefix,assembled-after_scan,now_s()-assembled,now_s()-entry);
    return 0;
}
} // namespace rowfinish

extern "C" int xsa_finish_ranges(const char* hist,const char* dir,const char* out,unsigned k,
                                 unsigned stride,uint64_t grant,const rowfinish::ContextHooks* ctx) {
    try { return rowfinish::finish_ranges(hist,dir,out,k,stride,grant,*ctx); }
    catch (const std::exception& e) { fprintf(stderr,"FATAL range-finish: %s\n",e.what()); return 1; }
}
