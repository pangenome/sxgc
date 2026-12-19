// Private row43 producer. Inputs live in the builder's PRIVATE scratch, not
// alongside RAW. The lexical census replaces reparsing/re-deduplicating RAW.
#include "io.hpp"
#include "../bit6/chi_witness_layout.hpp"
#include "../bit6/range_summary.hpp"
#include "../rolling/finite_emit64.hpp"
#include <csignal>
#include <cmath>
#include <thread>
#include <deque>
#include <pthread.h>

// ------------------------------------------------- K group sinks (I1 step 2)
// A v10 writer reads this stream as RUNS -- maximal stretches of one byte, since
// it opens a run whenever a row's byte changes -- and writes the m1 payload in
// blocks of M1_BLOCK_RUNS runs (stream_finish.hpp: M1_BLOCK_RUNS and
// PF_RUNSTART_STRIDE, bit6/xsa_finish.cpp). A group may therefore end only
// BETWEEN runs and only where the GLOBAL run index is a multiple of
// M1_BLOCK_RUNS: that is the row-range contract the writer refuses anything else
// with, and it is what lets K independent writer chains concatenate their m1.
//
// Pipe and TilePipe own their cat threads and each take one fd, so the producer
// drains its ordered stream into a pipe and this router appends every row to the
// sink of its group. One pass, one extra copy of the row bytes, no reordering:
// the drain is written by the single ordered cat thread.
namespace pfprows {
using pfp::U;
constexpr U M1_BLOCK_RUNS = 1024;

// -------------------------------------- the emit stage's mid-stage checkpoint
// The ordered row stream is TRANSIENT: emit writes it and finish reads it once, so
// the row bytes never become a durable artifact and are never spooled. What this
// stage records is a POSITION: one fsynced line per committed range boundary,
// naming the range, the rows emitted through it and the seam (the last emitted key)
// the next range starts from. That is ~105 bytes per record - tens of kilobytes at
// 100 GB - against the 12 bytes per row a copy of the stream would cost. No grant
// and no thread count appears in a record: range boundaries follow the grant, but
// the position they certify is in the emitted sequence, so a reissue at another -m
// or -j reads the same records.
//
// THE RECORD IS NOT YET A DURABLE PREFIX, and says so. It certifies a position in
// the emit walk; the container bytes at that position are written by the DOWNSTREAM
// writer in the same pipe, so this process can name neither their offset nor their
// hash, and `durable=none` is the truth until the container writer itself appends,
// fsyncs and records them. What blocks that is stated at the writer, in
// xsa/runtime/bit6/stream_finish.hpp above finish_row_stream; the mitigation in the
// meantime is bands (K>=2), where a break costs at most one band's re-emit.
struct EmitProgress {
    std::string at;
    unsigned long long records = 0, bytes = 0;
    void write(unsigned long long rows, unsigned long long ranges, finiteemit::Span seam) {
        char line[256];
        const int n = std::snprintf(line, sizeof line,
            "PFP_EMIT_CHECKPOINT range=%llu rows=%llu seam_vocab_offset=%llu seam_len=%llu seam_terminal=%u durable=none writer_state=in_process\n",
            ranges, rows, (unsigned long long)seam.p, (unsigned long long)seam.len, unsigned(seam.terminal));
        pfp::check(n > 0 && size_t(n) < sizeof line, "PFP emit checkpoint line");
        std::FILE* f = std::fopen(at.c_str(), "a");
        pfp::check(f, "append PFP emit checkpoint");
        pfp::check(std::fwrite(line, 1, size_t(n), f) == size_t(n), "write PFP emit checkpoint");
        pfp::check(std::fflush(f) == 0 && ::fsync(::fileno(f)) == 0, "fsync PFP emit checkpoint");
        pfp::check(std::fclose(f) == 0, "close PFP emit checkpoint");
        ++records; bytes += (unsigned long long)n;
        std::fprintf(stderr, "%s", line);
    }
};

struct Group {
    U first_row = 0;        // index of its first row in the whole stream
    U rows = 0;             // rows it owns; the groups' sum is n+1
    U first_run = 0;        // global index of its first run (a multiple of M1_BLOCK_RUNS)
    U runs = 0;             // runs it owns; no run is split
    unsigned first_byte = 0;
};

struct Router {
    // I/O GRANULARITY, not cut semantics: the drain is read in buffers of this
    // size and each contiguous stretch of a buffer is written to its group's
    // sink with ONE write(). A group boundary inside a buffer splits that one
    // buffer into two writes; nothing else is ever written piecemeal. The row
    // loop below still walks every row, because the run index, the 1024 grid and
    // the manifest are row-level facts.
    static constexpr size_t BUFFER_BYTES = 1u << 20;   // 1 MiB
    std::vector<int> sink;      // one fd per group, opened before emission
    std::vector<Group> group;   // group.back() is the one being written
    U target = 0;               // --split-runs: runs per group, 0 = equal share
    U total = 0;                // rows the producer will write (n+1)
    U rows = 0, runs = 0;       // global row count, global index of the open run
    unsigned prev_byte = 0;
    size_t g = 0;
    // Reported, not used: what the router actually cost in syscalls.
    unsigned long long io_writes = 0, io_bytes = 0, io_reads = 0;

    Router(std::vector<int> fds, U split_runs, U stream_rows)
        : sink(std::move(fds)), target(split_runs), total(stream_rows) {}

    // The next group's first global run index. The stream's run count is not
    // known before it is emitted, so it is estimated from the run/row rate
    // observed so far: est_total = runs*total/rows, target = (g+1)/K of it. At a
    // run boundary `runs >= target` cancels that estimate, so the cut lands on
    // the first grid run boundary at or past the group's (g+1)/K share of the
    // rows -- an equal share of the runs up to the run/row rate.
    U cut_run() const {
        if (target) return (U(g) + 1) * target;
        const long double estimate = rows ? (long double)runs * (long double)total / (long double)rows : 0.0L;
        return U(std::ceil(estimate * ((long double)(U(g) + 1) / (long double)sink.size())));
    }
    void open_group(U first_row, U first_run, unsigned byte) { group.push_back(Group{first_row, 0, first_run, 0, byte}); }
    // A group's sink is closed the moment its last row is written. A group's
    // stream-context reads exactly its own rows and then needs END OF FILE,
    // which this process never sends while it holds every sink open to the end:
    // the chain then stalls on the group boundary and no carry is ever written.
    void close_sink(size_t k) {
        if (sink[k] >= 0 && sink[k] != STDOUT_FILENO) ::close(sink[k]);
        sink[k] = -1;
    }
    void close_all() { for (size_t k = 0; k < sink.size(); ++k) if (sink[k] >= 0) close_sink(k); }
    void write(const finiteemit::Row* r, U n) {
        if (!n) return;
        const char* p = reinterpret_cast<const char*>(r);
        size_t left = sizeof(finiteemit::Row) * n;
        while (left) {
            ssize_t z = ::write(sink[g], p, left);
            if (z > 0) { p += z; left -= size_t(z); ++io_writes; io_bytes += (unsigned long long)z; }
            else pfp::check(errno == EINTR, "PFP row group sink closed");
        }
    }
    void rows_in(const finiteemit::Row* r, U n) {
        U from = 0;
        for (U i = 0; i < n; ++i) {
            const unsigned byte = unsigned(r[i].tag & 511);
            if (group.empty()) open_group(0, 0, byte);       // row 0 opens run 0 and group 0
            else if (byte != prev_byte) {
                ++runs;                                      // the global index of the run this row opens
                if (g + 1 < sink.size() && !(runs % M1_BLOCK_RUNS) && runs >= cut_run()) {
                    write(r + from, i - from); from = i;     // the cut sits between two runs
                    group.back().runs = runs - group.back().first_run;
                    open_group(rows, runs, byte);
                    close_sink(g);                           // group g is complete: its chain needs EOF
                    ++g;
                }
            }
            prev_byte = byte;
            ++rows;
            ++group.back().rows;
        }
        write(r + from, n - from);
    }
    void pump(int in) {
        std::vector<char> buf(BUFFER_BYTES);
        size_t fill = 0;
        for (;;) {
            ssize_t z = ::read(in, buf.data() + fill, buf.size() - fill);
            if (z < 0) { pfp::check(errno == EINTR, "PFP row group drain read"); continue; }
            ++io_reads;
            fill += size_t(z);
            const U whole = U(fill / sizeof(finiteemit::Row));
            if (whole) rows_in(reinterpret_cast<const finiteemit::Row*>(buf.data()), whole);
            fill -= whole * sizeof(finiteemit::Row);
            if (fill) std::memmove(buf.data(), buf.data() + whole * sizeof(finiteemit::Row), fill);
            if (!z) break;
        }
        pfp::check(!fill, "PFP row group drain ended inside a row");
        pfp::check(!group.empty(), "PFP row stream is empty");
        group.back().runs = (runs + 1) - group.back().first_run;   // the open run is this group's
        close_all();                                              // the last group's chain needs EOF too
        pfp::check(rows == total, "PFP row group coverage");
        pfp::check(sink.size() == 1 || group.size() <= sink.size(), "PFP row group count");
    }
    void save(const std::string& to) const {
        FILE* f = std::fopen(to.c_str(), "w");
        pfp::check(f, "write PFP row group manifest");
        std::fprintf(f, "{\"rows\":%llu,\"runs\":%llu,\"m1_block_runs\":%llu,\"split_runs\":%llu,\"sinks\":%zu,\"groups\":[",
                     (unsigned long long)rows, (unsigned long long)(runs + 1), (unsigned long long)M1_BLOCK_RUNS,
                     (unsigned long long)target, sink.size());
        for (size_t i = 0; i < group.size(); ++i)
            std::fprintf(f, "%s{\"first_row\":%llu,\"rows\":%llu,\"first_run\":%llu,\"runs\":%llu,\"first_byte\":%u}",
                         i ? "," : "", (unsigned long long)group[i].first_row, (unsigned long long)group[i].rows,
                         (unsigned long long)group[i].first_run, (unsigned long long)group[i].runs, group[i].first_byte);
        std::fprintf(f, "]}\n");
        pfp::check(std::fclose(f) == 0, "close PFP row group manifest");
    }
    void report(const std::string& manifest) const {
        std::fprintf(stderr, "PFP_ROW_SPLIT sinks=%zu rows=%llu runs=%llu groups=%zu split_runs=%llu manifest=%s"
                     " buffer_bytes=%zu io_reads=%llu io_writes=%llu io_bytes=%llu bytes_per_write=%.1f\n",
                     sink.size(), (unsigned long long)rows, (unsigned long long)(runs + 1), group.size(),
                     (unsigned long long)target, manifest.c_str(), BUFFER_BYTES,
                     io_reads, io_writes, io_bytes,
                     io_writes ? double(io_bytes) / double(io_writes) : 0.0);
        for (size_t i = 0; i < group.size(); ++i)
            std::fprintf(stderr, "PFP_ROW_GROUP g=%zu first_row=%llu rows=%llu first_run=%llu runs=%llu first_byte=%u\n",
                         i, (unsigned long long)group[i].first_row, (unsigned long long)group[i].rows,
                         (unsigned long long)group[i].first_run, (unsigned long long)group[i].runs, group[i].first_byte);
    }
    static std::string path(const std::string& glob, U k) {
        pfp::check(glob.find('%') != std::string::npos, "PFP --sink-glob needs a %d group index");
        char name[4096];
        pfp::check(std::snprintf(name, sizeof name, glob.c_str(), int(k)) > 0, "PFP --sink-glob path too long");
        return name;
    }
};
} // namespace pfprows

// ------------------------------------------------ K band sinks (I1 step 2b)
// Run formation is band-local: band r's writer encodes its own m1 blocks, m12 and
// m13 samples and m20 slice with no shared state, and the members are concatenated
// afterwards. This is not the router above: the producer's cat writes each tile
// STRAIGHT to the sink of the tile's job's band (no drain pipe, no second pass over
// the row bytes), and every band has its own forwarder thread, so band r's rows are
// counted and forwarded while band r+1 is still being produced.
//
// A band boundary is a JOB boundary, and the plan's jobs are partitioned into K
// contiguous groups by dictionary load. The cut then moves from that intended row
// to the first ROW THAT OPENS A RUN at or past it whose run index is on the m1
// block grid: a group's first GLOBAL run index must be a multiple of
// M1_BLOCK_RUNS=1024 (each m1 block carries its own padded bit streams), so the
// group before it closes a whole number of blocks.
//
// WHY THE CUT IS A RUN OPENING AND NOT MERELY A GRID ROW. A cut inside a run makes
// the shard's writer depend on a fact that only exists at the NEXT band's cut (does
// the run at my end continue?), which cannot be known at the band's own start --
// that is the ordering hazard that keeps a per-band row PIPE from being spawnable.
// Cutting on a run opening makes `fresh=1` a property of the cut itself: the band's
// own rows end where the next band's rows begin, its END boundary is `fresh` at its
// own start, and EOF can terminate its rows because no count is needed. The price is
// that band sizes are approximate instead of exactly n/K, which costs nothing (a
// short final band was always accepted). Every moved cut is counted and reported,
// together with each band's deviation from the exact n/K share.
//
// The grid is still the tighter constraint: a run opening is a cut candidate only
// when its global run index is divisible by 1024, so cuts are on 1024-run multiples
// AND on run boundaries, and the cut moves forward to the next such row.
namespace pfprows {
struct BandGroup {
    U first_row = 0;        // absolute index of its first row in the whole stream
    U rows = 0;             // rows written into it; the groups' sum is n+1
    U first_run = 0;        // global index of the run CONTAINING its first row
    U runs = 0;             // runs it closes; save() derives it from the next group
    unsigned first_byte = 0;
    // The run containing first_row starts there (its byte differs from the previous
    // row's) instead of continuing the run the previous band left open.
    bool fresh = true;
    bool started = false;   // a band stamped its first_row/first_run
    U intended_row = 0;     // where the dictionary-load partition meant it to end
};

// ------------------------------------------------- exact LCP-delta sideband
// Private format: a 32-byte header
//   magic "XSBAND01", u8 previous-prefix length, 9 previous-prefix bytes,
//   u8 flags (0 = need9, no document elision), zero padding.
// followed by the concatenated missing suffix bytes for each row. The length
// of row i's slice is m-min(h,m), m=min(n-p,9), so there is no per-row length
// table. A shard's header carries the previous global row's prefix, making
// every shard independently decodable with no raw lookup.
//
// DOCUMENT ELISION IS DELIBERATELY DEFERRED. pfp_rows has no authoritative
// document oracle, so it always emits flags=0 (need9) and the exact raw nine
// bytes even across a document boundary. The consumer's flag-1 path is
// reserved for an emitter that can prove a document clamp.
struct SidebandFile {
    static constexpr size_t HEADER=32;
    static constexpr char MAGIC[8]={'X','S','B','A','N','D','0','1'};
    static void bytes(int fd,const void* data,size_t len){const char* p=(const char*)data;
        while(len){ssize_t z=::write(fd,p,len);if(z>0){p+=z;len-=size_t(z);continue;}pfp::check(z<0&&errno==EINTR,"PFP sideband write");}}
    static void make_header(uint8_t h[HEADER],U prev_len,const uint8_t prev[9]){
        std::memset(h,0,HEADER);std::memcpy(h,MAGIC,8);h[8]=uint8_t(prev_len);if(prev_len)std::memcpy(h+9,prev,prev_len);
    }
    static void header(int fd,U prev_len,const uint8_t prev[9]){
        uint8_t h[HEADER];make_header(h,prev_len,prev);
        bytes(fd,h,HEADER);
    }
};

// One shard's sideband, written by the forward path itself. The forwarder that
// owns a group opens its file, writes the header from the previous global row's
// reconstructed prefix, and appends payload as it forwards rows. A group can be
// continued by the next band's forwarder, which inherits the open file and the
// carry through BandFold; no row-file repack pass exists.
struct SidebandRoute {
    U n,payload=0,rows=0,opened=0;
    std::string glob;
    int fd=-1;U group=~U(0);
    uint8_t carry[9]{};U carry_len=0;
    std::vector<uint8_t> out;
    SidebandRoute(U n,std::string glob):n(n),glob(std::move(glob)){out.reserve(1u<<20);}
    static std::string path(const std::string& glob,U k){
        pfp::check(glob.find('%')!=std::string::npos,"PFP --band-sideband-glob needs a %d shard index");
        char name[4096];pfp::check(std::snprintf(name,sizeof name,glob.c_str(),int(k))>0,"PFP sideband path too long");return name;
    }
    void flush(){if(!out.empty()){SidebandFile::bytes(fd,out.data(),out.size());out.clear();}}
    void open_group(U g){
        flush();
        if(fd>=0)pfp::check(::close(fd)==0,"close shard sideband");
        pfp::check(g==group+1,"sideband groups opened out of order");
        const std::string path=SidebandRoute::path(glob,g);
        fd=::open(path.c_str(),O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC,0600);pfp::check(fd>=0,"create shard sideband");
        SidebandFile::header(fd,carry_len,carry);group=g;++opened;
        std::fprintf(stderr,"PFP_CONTEXT_SIDEBAND shard=%llu file=%s header_prev=%u source=forward_stream\n",
                     (unsigned long long)g,path.c_str(),unsigned(carry_len));
    }
    void row(U p,U h,const uint8_t* suffix,U need){
        pfp::check(p<=n,"sideband row position");const U m=std::min<U>(n-p,9),shared=std::min<U>(h,m);
        pfp::check(need==m-shared,"sideband frame payload length");
        pfp::check(shared<=carry_len,"sideband carry underrun");
        uint8_t cur[9];if(shared)std::memcpy(cur,carry,shared);if(need)std::memcpy(cur+shared,suffix,need);
        carry_len=m;if(m)std::memcpy(carry,cur,m);
        if(need)out.insert(out.end(),suffix,suffix+need);
        payload+=need;++rows;
        if(out.size()>=(1u<<20))flush();
    }
    void finish(U bands){
        flush();if(fd>=0)pfp::check(::close(fd)==0,"close shard sideband");fd=-1;
        pfp::check(opened==bands,"sideband group coverage");
        std::fprintf(stderr,"PFP_CONTEXT_SIDEBAND_DIRECT shards=%llu rows=%llu payload_bytes=%llu header_bytes=%llu source=forward_stream\n",
                     (unsigned long long)bands,(unsigned long long)rows,(unsigned long long)payload,
                     (unsigned long long)(SidebandFile::HEADER*bands));
    }
};


// ------------------------------------------------ parallel row funnel (opt-in)
// The control path below (BandFold) is a serial chain: band r may not even start
// reading until band r-1 has forwarded every row and published `go[r]`.  The
// funnel is the independently-decomposable form of the SAME cut rule.
//
// Transport (cat's existing ordered sink writes) stays exactly where it is, but
// each band now gets its own row file plus a compact local run tape:
//
//   * one row-offset varint per run, and, in sideband mode, one payload-prefix
//     varint per run;
//   * first/last byte and run count, which are all a prefix scan needs to learn
//     the global run number at every band's first row;
//   * a symbolic 9-byte sideband carry per band: every output carry byte is
//     either a literal from this band's side payload or the SAME position of
//     the incoming carry.  Composition of these maps is exact and O(1) per band.
//
// A prefix scan over the compact tapes gives global run bases.  A second exact
// scan picks every 1024-run grid OPENING in the band.  Starting from the
// incoming group, the same greedy rule as BandFold then gives each band's cuts
// as a function of the incoming group; composing those functions over bands
// gives every band's actual incoming group with no row replay and no serial
// forwarder.  Only then do all bands read their own transport files concurrently
// and pwrite their row/sideband pieces into disjoint extents of the final
// per-range files.  There is no shared per-row tracker and no full bitmap.
// One forwarder per band. It reads its own sink -- the cat closes that sink at the
// band's last tile, so the thread sees EOF exactly at the boundary -- counts runs
// the way the writer does (a run opens when the row's byte changes; the byte is
// the low 9 bits of the row's tag) and writes each row to its GROUP's sink,
// starting the next group on the m1 block grid. A group is written by at most two
// bands and never by two at once: band r+1 waits for band r's EOF before it may
// write the group it starts in, which is what keeps the concatenation and the
// group's EOF ordered.
struct BandFold {
    static constexpr size_t BUFFER_BYTES = 1u << 20;
    std::vector<int> in, out;                 // band sinks (read), group sinks (write)
    std::vector<U> first_row;                 // absolute row band r starts at
    std::vector<U> end_row;                   // absolute row where band r's group is meant to end
    std::vector<U> group_of, base;            // group band r starts in, global run index a FRESH first row opens
    std::vector<unsigned> last_byte;          // band r-1's last row's byte, for band r's first row
    std::vector<BandGroup> group;
    // Optional first-class boundary summaries.  The producer is already
    // reading every row here, so this adds no row pass.
    std::unique_ptr<rangesummary::Tracker> summaries;
    // Present only for the opt-in sideband: the per-shard artifact is written
    // here, in the forward path, from frames in the private band pipes.
    std::unique_ptr<SidebandRoute> sideband;
    std::vector<char> go;                     // set when band r may write its group
    std::mutex mu; std::condition_variable cv;
    std::vector<U> moves_of;                  // per band: cuts the grid moved
    // THE GATE HOOK for the cut the run-aligned rule refuses. The cut moves to the
    // OPENING of the first grid run at or past the intended row; with this set the
    // opening is skipped and the cut is attempted one row inside that run, which is
    // the reverted continued boundary, so the refusal below fires.
    bool cut_inside = false;
    U moves = 0, max_rows_moved = 0, rows_total = 0, runs_total = 0;
    // Filled by report(): the largest deviation of a band's row count from n/K.
    mutable U max_share_dev = 0;
    unsigned long long io_bytes = 0;
    // Sideband transport accounting: frame headers + payload carried inside
    // the private band pipes. There is no extra row pass to price.
    unsigned long long sideband_frames = 0, sideband_transport_bytes = 0;

    // Rows go out in the largest stretches the buffer allows: a group boundary is
    // the only thing that splits one buffer's write.
    static void put(int fd, const finiteemit::Row* rows, size_t n) {
        const char* p = reinterpret_cast<const char*>(rows);
        size_t left = n * sizeof(finiteemit::Row);
        while (left) {
            ssize_t z = ::write(fd, p, left);
            if (z > 0) { p += z; left -= size_t(z); continue; }
            pfp::check(z < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK), "PFP shard sink closed");
            pollfd want{fd, POLLOUT, 0}; ::poll(&want, 1, 100);
        }
    }
    void start(U g, U row, U run, unsigned byte, bool fresh) {
        // A band never starts inside a run. `fresh=0` would mean the run before the
        // band must be carried into it, which cannot be known here: refuse by name
        // rather than publish a band whose writer cannot be told its boundary.
        const std::string why = "PFP shard g=" + std::to_string(g) + " would start at row " + std::to_string(row) +
                                " inside global run " + std::to_string(run) + " (first byte " + std::to_string(byte) +
                                "): a shard cut must fall on a run boundary, never inside one";
        pfp::check(fresh, why.c_str());
        group[g].first_row = row; group[g].first_run = run; group[g].first_byte = byte;
        group[g].fresh = fresh; group[g].started = true;
        // Published BEFORE this band's first row byte is written (the caller writes the
        // previous group's tail, stamps this group here and only then forwards a row of
        // it), so a driver that spawns a writer per band can read the band's name, start
        // row, run index and --end-boundary off the record instead of the later manifest.
        std::fprintf(stderr, "PFP_SHARD_START g=%llu first_row=%llu first_run=%llu fresh=%u first_byte=%u\n",
                     (unsigned long long)g, (unsigned long long)row, (unsigned long long)run,
                     unsigned(fresh), byte);
    }

    U run(size_t r) {
        { std::unique_lock<std::mutex> lock(mu); cv.wait(lock, [&] { return go[r] != 0; }); }
        U gi = group_of[r], outfd = out[gi];
        U seen = 0, rows_g = 0, moved = 0, offset = 0, r0 = 0, cur = 0, run_open_row = 0;
        bool opened_as_candidate = false;
        // `base[r]` is the run index a fresh first row would open, so a first row
        // whose byte continues band r-1's last row stays in the run before it: the
        // numbering is global and continuous across the band boundary either way.
        unsigned prev = r ? last_byte[r] : 512u;     // no row's byte equals 512
        bool started = false;
        std::vector<char> buf(BUFFER_BYTES);
        std::vector<uint8_t> frame_rows,frame_side;
        size_t fill = 0, from = 0;
        // A frame starts with two little-endian u32 counts. EOF is legal only at
        // a frame boundary; a short frame is corruption, never a row count.
        auto read_full=[&](void* data,size_t len,bool boundary){
            size_t at=0;char* p=(char*)data;
            while(at<len){ssize_t z=::read(in[r],p+at,len-at);
                if(z>0){at+=size_t(z);continue;}
                if(z<0 && errno==EINTR)continue;
                if(!z && boundary && !at)return false;
                pfp::check(false,"PFP shard sideband frame ended early");}
            return true;
        };
        for (;;) {
            size_t whole=0;const finiteemit::Row* rows=nullptr;const uint8_t* side_bytes=nullptr;size_t side_size=0;
            if(sideband){
                uint32_t frame[2];
                if(!read_full(frame,sizeof frame,true))break;
                pfp::check(frame[0] && frame[0]<=65536 && frame[1]<=frame[0]*9,"PFP shard sideband frame extent");
                frame_side.resize(frame[1]);if(frame[1])read_full(frame_side.data(),frame_side.size(),false);
                frame_rows.resize(size_t(frame[0])*sizeof(finiteemit::Row));read_full(frame_rows.data(),frame_rows.size(),false);
                whole=frame[0];rows=reinterpret_cast<const finiteemit::Row*>(frame_rows.data());
                side_bytes=frame_side.data();side_size=frame_side.size();
                io_bytes+=12ull*whole;++sideband_frames;sideband_transport_bytes+=8ull+frame[1];
            }else{
                ssize_t z = ::read(in[r], buf.data() + fill, buf.size() - fill);
                if (z < 0) { pfp::check(errno == EINTR, "PFP shard forward read"); continue; }
                if (!z) break;
                io_bytes += (unsigned long long)z;
                fill += size_t(z);
                whole = fill / sizeof(finiteemit::Row);
                rows = reinterpret_cast<const finiteemit::Row*>(buf.data());
            }
            size_t side_at=0;
            for (size_t i = 0; i < whole; ++i) {
                const unsigned byte = unsigned(rows[i].tag & 511);
                const bool opens = byte != prev;               // this row starts a new run
                // `base[r]` is the run index a FRESH first row opens, so a first row whose
                // byte continues band r-1's last row stays in the run before it: the numbering
                // is global and continuous across the band boundary either way. A band (a
                // transport PIPE) may start inside a run; a GROUP may not, and start() refuses it.
                if (!started) { r0 = r ? (opens ? base[r] : base[r] - 1) : 0; started = true; }
                else if (opens) ++offset;
                cur = r0 + offset;                             // global index of the run this row is in
                const U at = first_row[r] + seen;
                // A CUT CANDIDATE sits on the m1 block grid at or past the group's
                // intended end, and the cut is taken only when the row OPENS that run.
                const bool candidate = gi + 1 < out.size() && at >= group[gi].intended_row && !(cur % M1_BLOCK_RUNS);
                if (opens) {
                    // Whether this run opened as a candidate -- i.e. whether a cut was
                    // possible at its opening. A grid run that opened BEFORE the intended
                    // end is simply skipped: the next grid opening is 1024 runs later and
                    // is the cut. A grid run that opened as a candidate and did not cut
                    // there can only be the forced hook below, which no band may start
                    // from: that is the mid-run cut the run-aligned rule refuses.
                    opened_as_candidate = candidate;
                    if (candidate && !cut_inside) {
                        // This row starts the next group: the first row at or past the
                        // intended boundary that OPENS a run whose global index is on the
                        // m1 block grid. The old group's tail is written first, so the
                        // new group's record is published before its first row byte.
                        if (summaries) summaries->cut(gi + 1, at, cur);
                        put(outfd, rows + from, i - from);
                        from = i;
                        group[gi].rows += rows_g;
                        if (at != group[gi].intended_row) { ++moved; max_rows_moved = std::max(max_rows_moved, at - group[gi].intended_row); }
                        if (outfd != STDOUT_FILENO) ::close(outfd);
                        ++gi;
                        pfp::check(gi < out.size(), "PFP shard groups exceed the sink count");
                        outfd = out[gi];
                        rows_g = 0;
                        start(gi, at, cur, byte, true);
                        if(sideband)sideband->open_group(gi);
                    }
                } else if (candidate && opened_as_candidate) {
                    const std::string why = "PFP shard cut refused: row " + std::to_string(at) + " is " +
                                            std::to_string(at - run_open_row) + " rows into global run " +
                                            std::to_string(cur) + " which opened at row " +
                                            std::to_string(run_open_row) + " (on the m1 block grid of " +
                                            std::to_string(M1_BLOCK_RUNS) + " runs): a shard cut must fall on a run " +
                                            "boundary, so shard " + std::to_string(gi + 1) + " would otherwise start " +
                                            "inside that run";
                    pfp::check(false, why.c_str());
                }
                if (opens) run_open_row = at;
                if (summaries) {
                    const uint64_t p = uint64_t(rows[i].p) | (uint64_t((rows[i].tag >> 9) & 2047) << 32);
                    const uint64_t h = uint64_t(rows[i].h) | (uint64_t((rows[i].tag >> 20) & 2047) << 32);
                    summaries->row(at, p, h, byte);
                }
                if (!group[gi].started) {
                    // The group this band starts in: only the band that opens it
                    // records its first row, run and byte; a band that continues an
                    // earlier band's group must not restamp them.
                    start(gi, at, cur, byte, opens);
                    if(sideband)sideband->open_group(gi);
                }
                if(sideband){
                    const U p=U(rows[i].p)|(U((rows[i].tag>>9)&2047)<<32);
                    const U h=U(rows[i].h)|(U((rows[i].tag>>20)&2047)<<32);
                    const U m=std::min<U>(sideband->n-p,9),need=m-std::min<U>(h,m);
                    pfp::check(side_at+need<=side_size,"PFP shard sideband frame underrun");
                    pfp::check(sideband->group==gi,"PFP shard sideband group continuity");
                    sideband->row(p,h,need?side_bytes+side_at:nullptr,need);side_at+=need;
                }
                ++rows_g; ++seen; prev = byte;
            }
            if(sideband)pfp::check(side_at==side_size,"PFP shard sideband frame overrun");
            put(outfd, rows + from, whole - from);
            from = 0;
            if(sideband)continue;
            fill -= whole * sizeof(finiteemit::Row);
            if (fill) std::memmove(buf.data(), buf.data() + whole * sizeof(finiteemit::Row), fill);
        }
        pfp::check(sideband || !fill, "PFP shard forward ended inside a row");
        group[gi].rows += rows_g;
        // `cur` is the global index of the LAST row's run, so the run a fresh
        // first row of the next band opens is cur+1, and the stream's run count is
        // cur+1 after the last band.
        // A group's sink is closed by the band that OWNS it -- the one that cuts
        // out of it -- so a group a moved cut handed on stays open for the band
        // that continues in it; only the last band closes the last group.
        if (outfd != STDOUT_FILENO && r + 1 == go.size()) ::close(outfd);
        {
            std::lock_guard<std::mutex> lock(mu);
            if (r + 1 < go.size()) {
                group_of[r + 1] = gi; base[r + 1] = cur + 1; last_byte[r + 1] = prev; go[r + 1] = 1;
            } else runs_total = cur + 1;
            moves_of[r] = moved;
            moves += moved;
            ++rows_bands;
        }
        cv.notify_all();
        return seen;
    }
    U rows_bands = 0;

    // A group CLOSES the runs from its first_run up to the next group's: when a
    // boundary falls inside a run, that run is the next group's to close and the
    // count is unchanged. The last group closes every run to the end.
    void close_runs() {
        U next_run = runs_total;
        for (size_t i = group.size(); i-- > 0;) {
            if (!group[i].started) { group[i].runs = 0; continue; }
            group[i].runs = next_run - group[i].first_run;
            next_run = group[i].first_run;
        }
    }
    void save(const std::string& to) const {
        FILE* f = std::fopen(to.c_str(), "w");
        pfp::check(f, "write PFP shard manifest");
        std::fprintf(f, "{\"rows\":%llu,\"runs\":%llu,\"m1_block_runs\":%llu,\"sinks\":%zu,\"bands\":%zu,\"moved_cuts\":%llu,"
                     "\"max_rows_moved\":%llu,\"groups\":[",
                     (unsigned long long)rows_total, (unsigned long long)runs_total, (unsigned long long)M1_BLOCK_RUNS,
                     out.size(), in.size(), (unsigned long long)moves, (unsigned long long)max_rows_moved);
        for (size_t i = 0; i < group.size(); ++i)
            std::fprintf(f, "%s{\"first_row\":%llu,\"rows\":%llu,\"first_run\":%llu,\"fresh\":%s,\"runs\":%llu,\"first_byte\":%u,\"intended_row\":%llu}",
                         i ? "," : "", (unsigned long long)group[i].first_row, (unsigned long long)group[i].rows,
                         (unsigned long long)group[i].first_run, group[i].fresh ? "true" : "false",
                         (unsigned long long)group[i].runs, group[i].first_byte, (unsigned long long)group[i].intended_row);
        std::fprintf(f, "]}\n");
        pfp::check(std::fclose(f) == 0, "close PFP shard manifest");
    }
    void report(const std::string& manifest) const {
        std::fprintf(stderr, "PFP_SHARD_SPLIT shards=%zu groups=%zu rows=%llu runs=%llu m1_block_runs=%llu moved_cuts=%llu"
                     " max_rows_moved=%llu cut_inside_run=%u manifest=%s io_bytes=%llu\n", in.size(), group.size(),
                     (unsigned long long)rows_total, (unsigned long long)runs_total, (unsigned long long)M1_BLOCK_RUNS,
                     (unsigned long long)moves, (unsigned long long)max_rows_moved, unsigned(cut_inside),
                     manifest.c_str(), io_bytes);
        // Deviation from the EXACT n/K share: the bands are cut on 1024-run multiples
        // and run openings, and the plan partitions jobs by dictionary load, so neither
        // the intended rows nor the delivered rows are n/K. Both are reported per band.
        const U share = rows_total / (group.empty() ? 1 : U(group.size()));
        for (size_t i = 0; i < group.size(); ++i) {
            const long long dev = (long long)group[i].rows - (long long)share;
            max_share_dev = std::max(max_share_dev, U(dev < 0 ? -dev : dev));
            // The intended END row is the plan's, the delivered rows are the
            // manifest's: their difference is what the grid moved the cut by (the
            // `dev_from_share` line above is the dictionary-load partition's, not
            // the cut's, and it is the larger of the two).
            std::fprintf(stderr, "PFP_SHARD_GROUP g=%zu first_row=%llu rows=%llu first_run=%llu fresh=%u runs=%llu"
                         " first_byte=%u intended_row=%llu dev_from_intended=%+lld share=%llu dev_from_share=%+lld\n", i,
                         (unsigned long long)group[i].first_row, (unsigned long long)group[i].rows,
                         (unsigned long long)group[i].first_run, unsigned(group[i].fresh),
                         (unsigned long long)group[i].runs, group[i].first_byte, (unsigned long long)group[i].intended_row,
                         (long long)group[i].rows - (long long)(group[i].intended_row - group[i].first_row),
                         (unsigned long long)share, dev);
        }
        std::fprintf(stderr, "PFP_SHARD_DEV max_rows_moved=%llu max_dev_from_share=%llu share=%llu shards=%zu"
                     " grid_runs=%llu\n", (unsigned long long)max_rows_moved, (unsigned long long)max_share_dev,
                     (unsigned long long)share, group.size(), (unsigned long long)M1_BLOCK_RUNS);
        for (size_t i = 0; i < in.size(); ++i)
            std::fprintf(stderr, "PFP_SHARD b=%zu first_row=%llu end_row=%llu first_run=%llu\n", i,
                         (unsigned long long)first_row[i], (unsigned long long)end_row[i], (unsigned long long)base[i]);
    }
    static std::string path(const std::string& glob, U k) {
        pfp::check(glob.find('%') != std::string::npos, "PFP --band-sink-glob needs a %d shard index");
        char name[4096];
        pfp::check(std::snprintf(name, sizeof name, glob.c_str(), int(k)) > 0, "PFP --band-sink-glob path too long");
        return name;
    }
};

namespace funnel {
using pfp::U;

// Compact per-band transport state.  Once the band's global run base is known
// (published by cat at the previous band boundary, before the first row of this
// band), a run entry is needed ONLY when it opens a global m1-grid run.  That
// makes the tape O(runs/1024), not O(runs): the cut rule never looks at another
// run.  The first/last byte and local run count are the entire summary needed
// for the next band's prefix.
struct RunTape {
    static constexpr size_t FLUSH_BYTES = 1u << 20;
    int fd = -1;
    bool with_side = false;
    U base = 0;
    unsigned previous_last = 512;
    U cont = 0;
    U rows = 0, runs = 0, side_bytes = 0;
    unsigned first_byte = 512, last_byte = 512;
    U grid_entries = 0, file_bytes = 0;
    U previous_grid_row = 0, previous_grid_side = 0, previous_grid_run = 0;
    std::vector<uint8_t> bytes;
    explicit RunTape(bool side = false) : with_side(side) { bytes.reserve(FLUSH_BYTES + 32); }
    static void varint(std::vector<uint8_t>& out, U x) {
        while (x >= 128) { out.push_back(uint8_t(x) | 0x80); x >>= 7; }
        out.push_back(uint8_t(x));
    }
    void flush() {
        if (bytes.empty()) return;
        SidebandFile::bytes(fd, bytes.data(), bytes.size());
        file_bytes += bytes.size();
        bytes.clear();
    }
    void row(unsigned byte, U payload) {
        if (!rows) {
            first_byte = byte;
            cont = byte == previous_last ? 1 : 0;
        }
        const bool opens = !rows || byte != last_byte;
        if (opens) {
            const U j = runs;
            // A continued first local run belongs to the previous global run
            // and is not an opening at all.
            if (!(j == 0 && cont)) {
                const U global_run = base + j - cont;
                if (global_run % pfprows::M1_BLOCK_RUNS == 0) {
                    varint(bytes, rows - previous_grid_row);
                    if (with_side) varint(bytes, side_bytes - previous_grid_side);
                    varint(bytes, global_run - previous_grid_run);
                    previous_grid_row = rows;
                    previous_grid_side = side_bytes;
                    previous_grid_run = global_run;
                    ++grid_entries;
                    if (bytes.size() >= FLUSH_BYTES) flush();
                }
            }
            ++runs;
        }
        last_byte = byte;
        ++rows;
        side_bytes += payload;
    }
    U opened_runs() const { return rows ? runs - cont : 0; }
};

// Symbolic carry: after a non-empty band every output byte is either a literal
// from this band or the same-position byte of the incoming carry.  There is no
// rotation: SidebandRoute copies a prefix and appends literal suffix bytes.
struct SymCarry {
    bool any = false;
    unsigned first_shared = 0;
    int len = -1, cur_len = 0;
    bool src[9]{}, cur_src[9]{};
    uint8_t val[9]{}, cur_val[9]{};
    SymCarry() { for (bool& b : cur_src) b = true; }
    void row(U m, U shared, const uint8_t* suffix) {
        if (!any) { any = true; first_shared = unsigned(shared); }
        else pfp::check(shared <= U(cur_len), "sideband carry underrun");
        bool next_src[9]{};
        uint8_t next_val[9]{};
        for (U i = 0; i < m; ++i) {
            if (i < shared) { next_src[i] = cur_src[i]; next_val[i] = cur_val[i]; }
            else { pfp::check(suffix != nullptr, "sideband suffix"); next_src[i] = false; next_val[i] = suffix[i - shared]; }
        }
        for (U i = 0; i < 9; ++i) { cur_src[i] = next_src[i]; cur_val[i] = next_val[i]; }
        cur_len = int(m);
    }
    void finish() {
        len = cur_len;
        for (int i = 0; i < 9; ++i) { src[i] = cur_src[i]; val[i] = cur_val[i]; }
    }
};
struct Carry {
    U len = 0;
    uint8_t bytes[9]{};
};
inline void apply(const SymCarry& s, Carry& in) {
    if (!s.any) return; // empty band: identity, including length
    pfp::check(in.len >= s.first_shared, "sideband carry underrun");
    uint8_t out[9]{};
    for (int i = 0; i < s.len; ++i) out[i] = s.src[i] ? in.bytes[i] : s.val[i];
    in.len = U(s.len);
    for (int i = 0; i < s.len; ++i) in.bytes[i] = out[i];
}

struct GridPoint { U row = 0, run = 0, side = 0, j = 0; };
struct TapeReader {
    int fd;
    bool with_side;
    U entries, at_entry = 0, row = 0, side = 0, run = 0;
    std::vector<uint8_t> buf;
    size_t at = 0, fill = 0;
    TapeReader(int fd, bool with_side, U entries)
        : fd(fd), with_side(with_side), entries(entries), buf(1u << 16) {}
    bool byte(uint8_t& out) {
        if (at == fill) {
            ssize_t z;
            do { z = ::read(fd, buf.data(), buf.size()); } while (z < 0 && errno == EINTR);
            pfp::check(z >= 0, "PFP grid tape read");
            if (!z) return false;
            at = 0; fill = size_t(z);
        }
        out = buf[at++];
        return true;
    }
    U varint() {
        U x = 0;
        unsigned shift = 0;
        uint8_t c;
        do {
            pfp::check(byte(c), "PFP grid tape ended inside a varint");
            pfp::check(shift < 63, "PFP grid tape varint overflow");
            x |= U(c & 127) << shift;
            shift += 7;
        } while (c & 128);
        return x;
    }
    bool next(GridPoint& p) {
        if (at_entry >= entries) return false;
        row += varint();
        if (with_side) side += varint();
        run += varint();
        ++at_entry;
        p = GridPoint{row, run, side, 0};
        return true;
    }
};

struct Cut { U at = 0, run = 0, side = 0, local = 0, g_before = 0; };
struct Seg {
    U g = 0, begin = 0, end = 0, row_off = 0, side_abs = 0, side_end_abs = 0;
    bool header = false;
};

// Bounded sequential writer to one preallocated extent.  Extents of different
// bands are disjoint by construction, so plain pwrite needs no shared file
// position and no cross-band lock.
struct Extent {
    static constexpr size_t CAP = 1u << 20;
    int fd = -1;
    U base = 0, limit = 0, done = 0;
    std::vector<char> buf;
    Extent() { buf.reserve(CAP); }
    ~Extent() { if (fd >= 0) ::close(fd); }
    static void put_at(int fd, const void* data, size_t len, U at) {
        const char* p = static_cast<const char*>(data);
        while (len) {
            ssize_t z = ::pwrite(fd, p, len, off_t(at));
            if (z > 0) { p += z; len -= size_t(z); at += U(z); continue; }
            pfp::check(z < 0 && errno == EINTR, "PFP extent write");
        }
    }
    void start(const std::string& path, U at, U bytes, bool create) {
        pfp::check(fd < 0, "PFP extent still open");
        fd = ::open(path.c_str(), O_WRONLY | O_CLOEXEC | (create ? O_CREAT | O_TRUNC : 0), 0600);
        pfp::check(fd >= 0, "open PFP extent");
        base = at; limit = bytes; done = 0; buf.clear();
    }
    void flush_buffer() {
        if (buf.empty()) return;
        pfp::check(done + buf.size() <= limit, "PFP extent overflow");
        put_at(fd, buf.data(), buf.size(), base + done);
        done += buf.size();
        buf.clear();
    }
    void put(const void* data, size_t len) {
        const char* p = static_cast<const char*>(data);
        while (len) {
            if (buf.empty() && len >= CAP) {
                pfp::check(done + len <= limit, "PFP extent overflow");
                put_at(fd, p, len, base + done);
                done += len;
                return;
            }
            const size_t take = std::min(len, CAP - buf.size());
            buf.insert(buf.end(), p, p + take);
            p += take; len -= take;
            if (buf.size() == CAP) flush_buffer();
        }
    }
    void finish() {
        flush_buffer();
        pfp::check(done == limit, "PFP short extent");
        pfp::check(::close(fd) == 0, "close PFP extent");
        fd = -1;
    }
};

// Dataflow, not a barrier: cat publishes a band's transport-complete event in
// O(1); this coordinator consumes events in band order, computes that one
// band's compact grid and cuts, then launches its independent output worker.
// Band 0 can be written while later bands are still being transported, and no
// worker waits for a corpus-wide drain.  The only cross-band state is the
// compact prefix (run base, cut group, sideband carry).
class Funnel {
public:
    U n, nb;
    bool with_side;
    std::string row_glob, transport_glob, run_glob, side_glob;
    std::vector<U> first_row, end_row, intended, job_band;
    std::vector<int> transport_fd, run_fd;
    std::vector<std::unique_ptr<RunTape>> tape;
    std::vector<SymCarry> sym;
    std::vector<Carry> carry_start;
    std::vector<U> transport_base, previous_last;
    std::vector<U> in_group, group_side, band_side_base;
    std::vector<std::vector<GridPoint>> grid;
    std::vector<std::vector<Cut>> cuts;
    std::vector<std::vector<Seg>> segs;
    std::vector<BandGroup> group;
    std::vector<U> group_header_len;
    std::vector<unsigned> group_first_byte;
    std::vector<uint8_t> group_seen;
    U rows_total = 0, runs_total = 0, moves = 0, max_rows_moved = 0, total_side = 0;
    std::vector<U> moves_of;
    unsigned long long io_bytes = 0, sideband_frames = 0, sideband_transport_bytes = 0;
    double plan_s = 0, output_s = 0, max_output_s = 0, transport_wait_s = 0;
    std::vector<double> output_s_of;

    Funnel(U n, U nb, bool with_side, const std::string& row_glob,
           const std::string& side_glob, std::vector<U> first_row,
           std::vector<U> end_row, std::vector<U> job_band)
        : n(n), nb(nb), with_side(with_side), row_glob(row_glob),
          transport_glob(row_glob + ".transport"), run_glob(row_glob + ".runs"),
          side_glob(side_glob), first_row(std::move(first_row)),
          end_row(std::move(end_row)), intended(this->end_row),
          job_band(std::move(job_band)), transport_base(nb + 1, 0),
          previous_last(nb, 512) {
        pfp::check(this->first_row.size() == nb && this->end_row.size() == nb,
                   "PFP funnel band extent");
        group.assign(nb, BandGroup{});
        grid.resize(nb); cuts.resize(nb); segs.resize(nb);
        in_group.assign(nb, 0); group_side.assign(nb, 0); carry_start.resize(nb);
        for (U g = 0; g < nb; ++g) group[g].intended_row = this->end_row[g];
        moves_of.assign(nb, 0);
        group_header_len.assign(nb, 0);
        group_first_byte.assign(nb, 0);
        group_seen.assign(nb, 0);
        output_s_of.assign(nb, 0);
        tape.reserve(nb);
        sym.resize(nb);
        // The control creates every row sink before consuming columns.  Keep
        // that early path validation and truncation behavior.  pwrite below
        // grows each file to exactly its group's contiguous extent.
        for (U g = 0; g < nb; ++g) {
            const std::string path = BandFold::path(this->row_glob, g);
            int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0666);
            pfp::check(fd >= 0, "open PFP shard group sink");
            pfp::check(::close(fd) == 0, "close PFP shard group sink");
        }
        for (U r = 0; r < nb; ++r) {
            const std::string tpath = BandFold::path(transport_glob, r);
            int tf = ::open(tpath.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NONBLOCK, 0666);
            pfp::check(tf >= 0, "open PFP funnel transport");
            const std::string rpath = BandFold::path(run_glob, r);
            int rf = ::open(rpath.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NONBLOCK, 0600);
            pfp::check(rf >= 0, "open PFP funnel run tape");
            auto t = std::make_unique<RunTape>(with_side);
            t->fd = rf;
            tape.push_back(std::move(t));
            transport_fd.push_back(tf);
            run_fd.push_back(rf);
        }
        tape[0]->base = 0;
        tape[0]->previous_last = 512;
    }
    ~Funnel() {
        if (coordinator.joinable()) coordinator.join();
        for (auto& t : workers) if (t.joinable()) t.join();
        for (int fd : transport_fd) if (fd >= 0) ::close(fd);
        for (int fd : run_fd) if (fd >= 0) ::close(fd);
    }
    std::string transport_path(U r) const { return BandFold::path(transport_glob, r); }
    std::string run_path(U r) const { return BandFold::path(run_glob, r); }
    std::string row_path(U g) const { return BandFold::path(row_glob, g); }
    std::string side_path(U g) const { return SidebandRoute::path(side_glob, g); }

    void observe(U job, const finiteemit::Row* rows, U count, const uint8_t* side_bytes, U side_size) {
        pfp::check(job < job_band.size(), "PFP funnel job band");
        const U r = job_band[job];
        pfp::check(r < nb, "PFP funnel band index");
        RunTape& t = *tape[r];
        size_t at = 0;
        for (U i = 0; i < count; ++i) {
            const unsigned byte = unsigned(rows[i].tag & 511);
            U payload = 0;
            if (with_side) {
                const U p = U(rows[i].p) | (U((rows[i].tag >> 9) & 2047) << 32);
                const U h = U(rows[i].h) | (U((rows[i].tag >> 20) & 2047) << 32);
                pfp::check(p <= n, "sideband row position");
                const U m = std::min<U>(n - p, 9), shared = std::min<U>(h, m);
                payload = m - shared;
                pfp::check(at + payload <= side_size, "PFP shard sideband frame underrun");
                sym[r].row(m, shared, payload ? side_bytes + at : nullptr);
                at += payload;
            }
            t.row(byte, payload);
        }
        pfp::check(at == side_size, "PFP shard sideband frame overrun");
        io_bytes += 12ull * count;
        if (with_side) { ++sideband_frames; sideband_transport_bytes += 8ull + side_size; }
    }

    // Called on cat's thread after the last tile of band r has been observed.
    // This is O(1) prefix publication, not row forwarding.  It also arms the
    // next band's local run selector before cat can emit its first row.
    void transport_end(U r) {
        pfp::check(r < nb, "PFP funnel band index");
        if (transport_finished[r]) return;
        transport_finished[r] = 1;
        pfp::check(transport_fd[r] >= 0, "PFP funnel transport closed twice");
        pfp::check(::close(transport_fd[r]) == 0, "close PFP funnel transport");
        transport_fd[r] = -1;
        transport_base[r + 1] = transport_base[r] + tape[r]->opened_runs();
        const U last = tape[r]->rows ? tape[r]->last_byte : previous_last[r];
        if (r + 1 < nb) {
            previous_last[r + 1] = last;
            tape[r + 1]->base = transport_base[r + 1];
            tape[r + 1]->previous_last = last;
        }
        std::lock_guard<std::mutex> lock(mu);
        transport_done[r] = 1;
        cv.notify_all();
    }

    void start() {
        coordinator = std::thread([this] {
            pthread_setname_np(pthread_self(), "funnel-plan");
            try { coordinate(); }
            catch (const std::exception& e) { std::fprintf(stderr, "pfp: %s\n", e.what()); std::_Exit(1); }
        });
    }
    void join() {
        if (coordinator.joinable()) coordinator.join();
        for (auto& t : workers) if (t.joinable()) t.join();
    }
    void abort() {
        {
            std::lock_guard<std::mutex> lock(mu);
            aborting = true;
            cv.notify_all();
        }
        if (coordinator.joinable()) coordinator.join();
        for (auto& t : workers) if (t.joinable()) t.join();
    }

    U eval(U r, U g, std::vector<Cut>* out) const {
        size_t i = 0;
        U last_local = 0;
        bool have_cut = false;
        while (g + 1 < nb) {
            const U threshold = group[g].intended_row;
            while (i < grid[r].size()) {
                const GridPoint& p = grid[r][i];
                if (first_row[r] + p.row >= threshold && (!have_cut || p.row > last_local)) break;
                ++i;
            }
            if (i == grid[r].size()) break;
            const GridPoint& p = grid[r][i];
            if (out) out->push_back(Cut{first_row[r] + p.row, p.run, p.side, p.row, g});
            ++g;
            have_cut = true;
            last_local = p.row;
        }
        return g;
    }

    void load_grid(U r) {
        grid[r].clear();
        if (!tape[r]->grid_entries) return;
        const int fd = ::open(run_path(r).c_str(), O_RDONLY | O_CLOEXEC);
        pfp::check(fd >= 0, "open PFP grid tape");
        TapeReader reader(fd, with_side, tape[r]->grid_entries);
        GridPoint p;
        while (reader.next(p)) grid[r].push_back(p);
        pfp::check(reader.at_entry == tape[r]->grid_entries, "PFP grid tape length");
        pfp::check(::close(fd) == 0, "close PFP grid tape");
    }

    void start_group(U g, U first, U run, U side_at) {
        group[g].started = true;
        group[g].first_row = first;
        group[g].first_run = run;
        group[g].fresh = true;
        group_side[g] = side_at;
        if (with_side) {
            pfp::check(g == side_next, "sideband groups opened out of order");
            ++side_next;
            const int fd = ::open(side_path(g).c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
            pfp::check(fd >= 0, "create shard sideband");
            pfp::check(::close(fd) == 0, "close shard sideband");
        }
    }

    void band_metadata(U r) {
        const bool first_row_is_cut = !cuts[r].empty() && cuts[r][0].local == 0;
        if (tape[r]->rows && !first_row_is_cut) {
            const U g = in_group[r];
            if (!group[g].started) {
                const bool fresh = tape[r]->cont == 0;
                const std::string why = "PFP shard g=" + std::to_string(g) + " would start at row " +
                    std::to_string(first_row[r]) + " inside global run " +
                    std::to_string(tape[r]->base - tape[r]->cont) +
                    ": a shard cut must fall on a run boundary, never inside one";
                pfp::check(fresh, why.c_str());
                start_group(g, first_row[r], tape[r]->base - tape[r]->cont, band_side_base[r]);
            }
        }
        for (const Cut& c : cuts[r]) {
            const U ng = c.g_before + 1;
            pfp::check(ng < nb, "PFP funnel group overflow");
            start_group(ng, c.at, c.run, band_side_base[r] + c.side);
            if (c.at != group[c.g_before].intended_row) {
                ++moves; ++moves_of[r];
                max_rows_moved = std::max(max_rows_moved, c.at - group[c.g_before].intended_row);
            }
        }
        U local = 0, side_abs = band_side_base[r], g = in_group[r];
        for (const Cut& c : cuts[r]) {
            if (c.local > local) {
                Seg s; s.g = g; s.begin = local; s.end = c.local; s.side_abs = side_abs;
                s.side_end_abs = band_side_base[r] + c.side;
                segs[r].push_back(s);
            }
            local = c.local;
            side_abs = band_side_base[r] + c.side;
            g = c.g_before + 1;
        }
        if (local < tape[r]->rows) {
            Seg s; s.g = g; s.begin = local; s.end = tape[r]->rows; s.side_abs = side_abs;
            s.side_end_abs = band_side_base[r + 1];
            segs[r].push_back(s);
        }
        for (Seg& s : segs[r]) {
            const U absolute = first_row[r] + s.begin;
            pfp::check(group[s.g].started, "PFP funnel segment in an unstarted group");
            s.row_off = absolute - group[s.g].first_row;
            s.header = group[s.g].first_row == absolute && s.end > s.begin;
            group[s.g].rows += s.end - s.begin;
        }
    }

    void coordinate() {
        Carry carry;
        U incoming = 0;
        band_side_base.assign(nb + 1, 0);
        for (U r = 0; r < nb; ++r) {
            double waited = omp_get_wtime();
            {
                std::unique_lock<std::mutex> lock(mu);
                cv.wait(lock, [&] { return aborting || transport_done[r]; });
                if (aborting) break;
            }
            transport_wait_s += omp_get_wtime() - waited;
            const double begin = omp_get_wtime();
            tape[r]->flush();
            pfp::check(::close(run_fd[r]) == 0, "close PFP grid tape");
            run_fd[r] = -1;
            sym[r].finish();
            band_side_base[r + 1] = band_side_base[r] + tape[r]->side_bytes;
            load_grid(r);
            in_group[r] = incoming;
            cuts[r].clear();
            incoming = eval(r, in_group[r], &cuts[r]);
            band_metadata(r);
            if (with_side) { carry_start[r] = carry; apply(sym[r], carry); }
            plan_s += omp_get_wtime() - begin;
            workers.emplace_back([this, r] {
                pthread_setname_np(pthread_self(), "funnel-out");
                const double start = omp_get_wtime();
                try { output_band(r); }
                catch (const std::exception& e) { std::fprintf(stderr, "pfp: %s\n", e.what()); std::_Exit(1); }
                output_s_of[r] = omp_get_wtime() - start;
                output_s += output_s_of[r];
                max_output_s = std::max(max_output_s, output_s_of[r]);
            });
        }
        if (!aborting) {
            runs_total = transport_base[nb];
            rows_total = n + 1;
            total_side = band_side_base[nb];
            for (auto& t : workers) if (t.joinable()) t.join();
            for (U g = 0; g < nb; ++g) if (group[g].started)
                pfp::check(group_seen[g], "PFP funnel group has no first row");
            if (with_side) pfp::check(side_next == nb, "sideband group coverage");
            // The transport and grid tapes are private to this process attempt.
            // The public products are the row/sideband extents only.
            for (U r = 0; r < nb; ++r) {
                pfp::check(::unlink(transport_path(r).c_str()) == 0, "retire PFP funnel transport");
                pfp::check(::unlink(run_path(r).c_str()) == 0, "retire PFP grid tape");
            }
        }
    }

    void output_band(U r) {
        const int fd = ::open(transport_path(r).c_str(), O_RDONLY | O_CLOEXEC);
        pfp::check(fd >= 0, "open PFP funnel transport");
        Carry carry = with_side ? carry_start[r] : Carry{};
        Extent row_out, side_out;
        size_t si = 0;
        U local = 0;
        bool entered = false;
        auto enter = [&](const finiteemit::Row* first) {
            pfp::check(si < segs[r].size(), "PFP funnel segment overrun");
            const Seg& s = segs[r][si];
            pfp::check(s.begin == local, "PFP funnel segment discontinuity");
            row_out.start(row_path(s.g), s.row_off * sizeof(finiteemit::Row),
                           (s.end - s.begin) * sizeof(finiteemit::Row), false);
            if (s.header) {
                if (first) group_first_byte[s.g] = unsigned(first->tag & 511);
                group_seen[s.g] = 1;
            }
            if (with_side) {
                const U side_off = SidebandFile::HEADER + (s.side_abs - group_side[s.g]);
                side_out.start(side_path(s.g), side_off, s.side_end_abs - s.side_abs, false);
                if (s.header) {
                    uint8_t header[SidebandFile::HEADER];
                    SidebandFile::make_header(header, carry.len, carry.bytes);
                    Extent::put_at(side_out.fd, header, sizeof(header), 0);
                    group_header_len[s.g] = carry.len;
                }
            }
            entered = true;
        };
        auto leave = [&] {
            if (!entered) return;
            row_out.finish();
            if (with_side) side_out.finish();
            entered = false;
        };
        auto rows_plain = [&](const finiteemit::Row* rows, U count) {
            U i = 0;
            while (i < count) {
                if (!entered) enter(rows + i);
                const Seg& s = segs[r][si];
                if (local == s.end) { leave(); ++si; continue; }
                const U take = std::min<U>(count - i, s.end - local);
                pfp::check(take > 0, "PFP funnel empty row span");
                row_out.put(rows + i, take * sizeof(finiteemit::Row));
                local += take; i += take;
            }
        };
        auto rows_side = [&](const finiteemit::Row* rows, U count, const uint8_t* side_bytes, U side_size) {
            size_t at = 0;
            for (U i = 0; i < count; ++i) {
                if (!entered) enter(rows + i);
                if (local == segs[r][si].end) {
                    leave(); ++si;
                    pfp::check(si < segs[r].size(), "PFP funnel segment overrun");
                    enter(rows + i);
                }
                const Seg& cur = segs[r][si];
                pfp::check(local >= cur.begin && local < cur.end, "PFP funnel row outside segment");
                const U p = U(rows[i].p) | (U((rows[i].tag >> 9) & 2047) << 32);
                const U h = U(rows[i].h) | (U((rows[i].tag >> 20) & 2047) << 32);
                pfp::check(p <= n, "sideband row position");
                const U m = std::min<U>(n - p, 9), shared = std::min<U>(h, m), need = m - shared;
                pfp::check(at + need <= side_size, "PFP shard sideband frame underrun");
                pfp::check(shared <= carry.len, "sideband carry underrun");
                const uint8_t* suffix = need ? side_bytes + at : nullptr;
                uint8_t current[9]{};
                if (shared) std::memcpy(current, carry.bytes, shared);
                if (need) std::memcpy(current + shared, suffix, need);
                carry.len = m;
                if (m) std::memcpy(carry.bytes, current, m);
                row_out.put(rows + i, sizeof(finiteemit::Row));
                if (need) side_out.put(suffix, need);
                at += need;
                ++local;
            }
            pfp::check(at == side_size, "PFP shard sideband frame overrun");
        };
        if (with_side) {
            std::vector<uint8_t> side_bytes;
            std::vector<finiteemit::Row> rows;
            for (;;) {
                uint32_t frame[2];
                size_t at = 0;
                bool more = true;
                while (at < sizeof(frame)) {
                    ssize_t z = ::read(fd, reinterpret_cast<char*>(frame) + at, sizeof(frame) - at);
                    if (z > 0) { at += size_t(z); continue; }
                    if (z < 0 && errno == EINTR) continue;
                    pfp::check(z == 0 && at == 0, "PFP shard sideband frame ended early");
                    more = false; break;
                }
                if (!more) break;
                pfp::check(frame[0] && frame[0] <= 65536 && frame[1] <= frame[0] * 9,
                           "PFP shard sideband frame extent");
                side_bytes.resize(frame[1]);
                at = 0;
                while (at < side_bytes.size()) {
                    ssize_t z = ::read(fd, side_bytes.data() + at, side_bytes.size() - at);
                    if (z > 0) { at += size_t(z); continue; }
                    pfp::check(z < 0 && errno == EINTR, "PFP shard sideband frame ended early");
                }
                rows.resize(frame[0]);
                at = 0;
                while (at < rows.size() * sizeof(finiteemit::Row)) {
                    ssize_t z = ::read(fd, reinterpret_cast<char*>(rows.data()) + at,
                                       rows.size() * sizeof(finiteemit::Row) - at);
                    if (z > 0) { at += size_t(z); continue; }
                    pfp::check(z < 0 && errno == EINTR, "PFP shard sideband frame ended early");
                }
                rows_side(rows.data(), frame[0], side_bytes.data(), frame[1]);
            }
        } else {
            std::vector<char> buf(1u << 20);
            size_t fill = 0;
            for (;;) {
                ssize_t z = ::read(fd, buf.data() + fill, buf.size() - fill);
                if (z < 0) { pfp::check(errno == EINTR, "PFP funnel transport read"); continue; }
                if (!z) break;
                fill += size_t(z);
                const U whole = U(fill / sizeof(finiteemit::Row));
                if (whole) rows_plain(reinterpret_cast<const finiteemit::Row*>(buf.data()), whole);
                fill -= whole * sizeof(finiteemit::Row);
                if (fill) std::memmove(buf.data(), buf.data() + whole * sizeof(finiteemit::Row), fill);
            }
            pfp::check(!fill, "PFP funnel transport ended inside a row");
        }
        leave();
        while (si < segs[r].size() && local == segs[r][si].end) ++si;
        pfp::check(local == tape[r]->rows, "PFP funnel transport row count");
        pfp::check(si == segs[r].size(), "PFP funnel segment coverage");
        pfp::check(::close(fd) == 0, "close PFP funnel transport");
    }

    void fill(BandFold& fold) const {
        fold.in.assign(nb, -1);
        fold.out.assign(nb, -1);
        fold.first_row = first_row;
        fold.end_row = end_row;
        fold.base = transport_base;
        fold.base.resize(nb);
        fold.group = group;
        fold.group_of = in_group;
        fold.moves_of = moves_of;
        fold.rows_total = rows_total;
        fold.runs_total = runs_total;
        fold.moves = moves;
        fold.max_rows_moved = max_rows_moved;
        fold.io_bytes = io_bytes;
        fold.sideband_frames = sideband_frames;
        fold.sideband_transport_bytes = sideband_transport_bytes;
        for (U g = 0; g < nb; ++g) if (group[g].started) fold.group[g].first_byte = group_first_byte[g];
    }
    void report() const {
        U grid_points = 0, run_table_bytes = 0;
        for (U r = 0; r < nb; ++r) { grid_points += grid[r].size(); run_table_bytes += tape[r]->file_bytes; }
        // Bounded working buffers per band: run-tape staging (1 MiB), row and
        // side extent buffers (1 MiB each), one transport read/frame buffer
        // (1 MiB plain, or 65536 rows + 9 bytes/row in the sideband frame).
        // TilePipe's existing per-lane packet rings are unchanged at Q=3.
        const U lane_buffers = 4ull * (1ull << 20) + 65536ull * sizeof(finiteemit::Row) + 65536ull * 9ull;
        std::fprintf(stderr,
            "PFP_FUNNEL mode=parallel bands=%llu rows=%llu runs=%llu transport_bytes=%llu"
            " run_table_bytes=%llu grid_points=%llu cuts=%llu moved_cuts=%llu"
            " transport_wait_s=%.6f plan_s=%.6f output_sum_s=%.6f output_max_s=%.6f"
            " lane_buffers_bytes=%llu at_64_lanes_buffers_bytes=%llu\n",
            (unsigned long long)nb, (unsigned long long)rows_total, (unsigned long long)runs_total,
            (unsigned long long)io_bytes, (unsigned long long)run_table_bytes,
            (unsigned long long)grid_points, (unsigned long long)moves,
            (unsigned long long)moves, transport_wait_s, plan_s, output_s, max_output_s,
            (unsigned long long)lane_buffers, 64ull * lane_buffers);
    }

private:
    std::mutex mu;
    std::condition_variable cv;
    std::vector<uint8_t> transport_done = std::vector<uint8_t>(nb, 0);
    std::vector<uint8_t> transport_finished = std::vector<uint8_t>(nb, 0);
    bool aborting = false;
    U side_next = 0;
    std::thread coordinator;
    std::vector<std::thread> workers;
};
// Direct final-row funnel.  The transport candidate above is retained as the
// explicit `transport` mode for A/B evidence.  This mode removes the transient
// full row stream: per wave it keeps only one run-opening bit per row, computes
// the exact group cuts from those bits, then expands the still-resident ordered
// slots a second time into the final row extents.  Sideband payload is handed
// to one exact-order writer, so it is never staged as a row transport either.
class DirectFunnel : public finiteemit::Emit::DirectHooks {
    using DT=finiteemit::Emit::DirectTile;
    struct BandState {
        bool started=false,ended=false,group_start_done=false,rows_seen=false;
        U base=0,cont=0,local_runs=0,last_byte=512,incoming=0,eval_g=0,last_local=0;
        bool have_cut=false;
        size_t cuts_done=0;
    };
    struct SideState {
        int fd=-1;U group=~U(0);U carry_len=0;uint8_t carry[9]{};
        std::vector<uint8_t> buf;U side_next=0;
    };
    struct SideChunk {
        U row_begin=0,rows=0,lane=0,reserved=0;bool last=false;
        std::vector<uint8_t> side,ms;
    };
    struct SideSlot {
        std::mutex mu;std::condition_variable cv;
        std::deque<SideChunk> chunks;
        U rows_total=0;
    };
    // One sequential pwrite stream per lane.  A lane claims row tiles in
    // increasing index order, so its group sequence is nondecreasing; a
    // single current-group buffer coalesces the small per-tile extents into
    // large pwrites without a lane x group buffer matrix.
    struct RowBuf {
        static constexpr U CAP=1u<<20;
        U group=~U(0),offset=0;
        std::vector<char> data;
    };
public:
    U n,nb;bool with_side;U lanes;
    std::string row_glob,side_glob;
    std::vector<U> first_row,end_row,job_band;
    std::vector<int> row_fds;
    std::vector<BandGroup> group;
    std::vector<U> gfirst,transport_base,in_group,moves_of;
    std::vector<std::vector<Cut>> cuts;
    std::vector<BandState> bs;
    std::vector<U> group_rows,group_header_len,group_first_byte;
    std::vector<U> band_side_bytes,band_side_base;
    std::vector<uint8_t> group_seen,side_seen;
    U moves=0,max_rows_moved=0,rows_total=0,runs_total=0,total_side=0;
    U running_base=0,running_last=512,current_incoming=0;

    // Fused-wave state.  The prepass and the final-row pass share one OpenMP
    // region; a band's row tasks become claimable as soon as its own prepass
    // tiles and every earlier band's cut publication are complete.
    U wave_base=0,wave_row_count=0,wave_row_cursor=0,base_group=0,max_band_wave=0;
    U first_wave_band=0;
    std::vector<U> tile_band,wave_tile_band,tile_side_bytes;
    std::vector<DT>* wave_tiles=nullptr;
    bool collecting_starts=false;
    std::vector<U> band_begin,band_end;
    std::unique_ptr<std::atomic<int>[]> prep_remaining;
    std::unique_ptr<std::atomic<U>[]> band_starts_end;
    std::atomic<U> prep_next{0},row_next{0},row_completed{0},row_ready_prefix{0};
    U publish_r=0;
    std::mutex pub_mu;
    std::vector<std::pair<U,U>> row_starts,pending_starts;
    std::vector<std::unique_ptr<SideSlot>> side_slots;
    std::vector<RowBuf> row_bufs;
    SideState ss;
    std::thread side_thread;
    std::atomic<bool> side_abort{false};
    U prep_bits_peak=0,side_payload_peak=0,side_ms_peak=0;

    // Byte-credit sideband hand-off.  Credit is per lane, so a lane can never
    // be blocked by a later tile while the exact-order writer waits for that
    // lane's earlier tile (the circular wait that a single global credit
    // would permit).  An oversized tile reserves the whole lane credit and
    // proceeds alone.
    std::mutex credit_mu;
    std::condition_variable credit_cv;
    std::vector<U> credit_used;
    U credit_cap,credit_peak=0,credit_live=0;

    void feed_grid(U r,U local,U global,BandState& st){
        const U absolute=first_row[r]+local;
        while(st.eval_g+1<nb){
            const U g=st.eval_g;
            if(absolute>=group[g].intended_row && (!st.have_cut || local>st.last_local)){
                cuts[r].push_back(Cut{absolute,global,0,local,g});
                if(absolute!=group[g].intended_row){
                    ++moves;++moves_of[r];
                    max_rows_moved=std::max(max_rows_moved,absolute-group[g].intended_row);
                }
                st.eval_g=g+1;st.have_cut=true;st.last_local=local;
                continue;
            }
            break;
        }
    }
    void start_group_meta(U g,U first,U run,bool fresh){
        pfp::check(g<nb,"PFP direct group index");
        if(group[g].started){
            pfp::check(group[g].first_row==first && group[g].first_run==run,
                       "PFP direct duplicate group start");
            return;
        }
        group[g].started=true;group[g].first_row=first;group[g].first_run=run;group[g].fresh=fresh;
        gfirst[g]=first;
        if(collecting_starts && first>=wave_base)pending_starts.push_back({first,g});
    }
    void process_groups(U r){
        BandState& st=bs[r];
        if(!st.started || !st.rows_seen)return;
        if(!st.group_start_done){
            st.group_start_done=true;
            const bool first_row_is_cut=!cuts[r].empty() && cuts[r][0].local==0;
            if(!first_row_is_cut){
                const U g=st.incoming;
                if(g<nb && !group[g].started)
                    start_group_meta(g,first_row[r],st.base-st.cont,st.cont==0);
            }
        }
        while(st.cuts_done<cuts[r].size()){
            const Cut c=cuts[r][st.cuts_done++];
            const U ng=c.g_before+1;
            pfp::check(ng<nb,"PFP direct cut group overflow");
            start_group_meta(ng,c.at,c.run,true);
        }
    }
    void finalize_band(U r){
        BandState& st=bs[r];
        if(st.ended)return;
        process_groups(r);
        st.ended=true;
        if(st.started){
            // local_runs counts set bits AFTER the continued first-row bit was
            // cleared, so it is already the number of newly opened global runs.
            const U opened=st.rows_seen?st.local_runs:0;
            running_base+=opened;
            if(st.rows_seen)running_last=st.last_byte;
            current_incoming=st.eval_g;
        }else{
            in_group[r]=current_incoming;
            transport_base[r]=running_base;
        }
        runs_total=running_base;
    }
    void open_side_group(U g){
        pfp::check(with_side,"direct side writer without sideband");
        if(ss.fd>=0){
            if(!ss.buf.empty()){SidebandFile::bytes(ss.fd,ss.buf.data(),ss.buf.size());ss.buf.clear();}
            pfp::check(::close(ss.fd)==0,"close direct shard sideband");
        }
        ss.group=g;
        const std::string path=SidebandRoute::path(side_glob,g);
        ss.fd=::open(path.c_str(),O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC,0600);
        pfp::check(ss.fd>=0,"create direct shard sideband");
        uint8_t header[SidebandFile::HEADER];
        SidebandFile::make_header(header,ss.carry_len,ss.carry);
        ss.buf.insert(ss.buf.end(),header,header+SidebandFile::HEADER);
        group_header_len[g]=ss.carry_len;side_seen[g]=1;++ss.side_next;
    }
    void side_payload(const uint8_t* p,U len){
        while(len){
            if(ss.buf.size()==(1u<<20)){
                SidebandFile::bytes(ss.fd,ss.buf.data(),ss.buf.size());ss.buf.clear();
            }
            const size_t take=std::min<size_t>(len,(1u<<20)-ss.buf.size());
            ss.buf.insert(ss.buf.end(),p,p+take);p+=take;len-=U(take);
        }
    }
    U side_limit_for(U tile)const{
        const U b=wave_tile_band[tile];
        pfp::check(b<nb,"direct side tile band");
        return band_starts_end[b].load(std::memory_order_acquire);
    }
    void side_run(){
        try{
            U at=wave_base;size_t si=0;U limit=0;
            auto wait_limit=[&](U tile){
                for(;;){
                    if(side_abort.load())return false;
                    limit=side_limit_for(tile);
                    if(limit)return true;
                    std::this_thread::sleep_for(std::chrono::microseconds(20));
                }
            };
            auto advance=[&](){
                while(si<limit && row_starts[si].first<=at){
                    const U g=row_starts[si].second;++si;
                    if(g!=ss.group)open_side_group(g);
                }
            };
            if(wave_base==0){
                if(!wait_limit(0))return;
                advance();                 // row 0: END sentinel, no suffix
                ss.carry_len=0;++at;
            }
            for(U i=0;i<side_slots.size();++i){
                if(!wait_limit(i))return;
                SideSlot& slot=*side_slots[i];
                bool last=false;
                while(!last){
                    std::unique_lock<std::mutex> lock(slot.mu);
                    slot.cv.wait(lock,[&]{return !slot.chunks.empty() || side_abort.load();});
                    if(side_abort.load())return;
                    SideChunk chunk=std::move(slot.chunks.front());slot.chunks.pop_front();lock.unlock();
                    pfp::check(chunk.row_begin==at && chunk.ms.size()==chunk.rows,"direct side chunk order");
                    pfp::check(limit>=si,"direct side start prefix regressed");
                    size_t off=0;
                    for(U r=0;r<chunk.rows;++r){
                        advance();
                        const U m=chunk.ms[r]>>4,shared=chunk.ms[r]&15;
                        pfp::check(m<=9 && shared<=m,"direct side extent");
                        const U need=m-shared;
                        pfp::check(off+need<=chunk.side.size(),"direct side underrun");
                        pfp::check(shared<=ss.carry_len,"direct side carry underrun");
                        uint8_t cur[9]{};
                        if(shared)std::memcpy(cur,ss.carry,shared);
                        if(need)std::memcpy(cur+shared,chunk.side.data()+off,need);
                        ss.carry_len=m;if(m)std::memcpy(ss.carry,cur,m);
                        if(need){side_payload(chunk.side.data()+off,need);total_side+=need;}
                        off+=need;++at;
                    }
                    pfp::check(off==chunk.side.size(),"direct side chunk overrun");
                    side_release(chunk.lane,chunk.reserved);
                    last=chunk.last;
                }
            }
        }catch(const std::exception& e){
            std::fprintf(stderr,"pfp: %s\n",e.what());std::_Exit(1);
        }
    }
    void side_reserve(U lane,U bytes)override{
        if(!with_side || !bytes)return;
        const U need=std::min(bytes,credit_cap);
        std::unique_lock<std::mutex> lock(credit_mu);
        credit_cv.wait(lock,[&]{return credit_used[lane]==0 || credit_used[lane]+need<=credit_cap;});
        credit_used[lane]+=need;credit_live+=need;credit_peak=std::max(credit_peak,credit_live);
    }
    void side_release(U lane,U bytes){
        if(!with_side || !bytes)return;
        {std::lock_guard<std::mutex> lock(credit_mu);pfp::check(credit_used[lane]>=bytes,"direct side credit underflow");
         credit_used[lane]-=bytes;pfp::check(credit_live>=bytes,"direct side credit live underflow");credit_live-=bytes;}
        credit_cv.notify_all();
    }
public:
    DirectFunnel(U n,U nb,U lanes,bool with_side,const std::string& row_glob,
                 const std::string& side_glob,std::vector<U> first_row,
                 std::vector<U> end_row,std::vector<U> job_band)
        :n(n),nb(nb),with_side(with_side),lanes(lanes),row_glob(row_glob),side_glob(side_glob),
         first_row(std::move(first_row)),end_row(std::move(end_row)),job_band(std::move(job_band)),
         row_bufs(lanes),credit_used(lanes,0),credit_cap(256u<<10){
        pfp::check(this->first_row.size()==nb && this->end_row.size()==nb && this->job_band.size(),
                   "PFP direct band extent");
        group.assign(nb,BandGroup{});
        for(U g=0;g<nb;++g)group[g].intended_row=this->end_row[g];
        gfirst.assign(nb,~U(0));transport_base.assign(nb+1,0);in_group.assign(nb,0);moves_of.assign(nb,0);
        cuts.resize(nb);bs.resize(nb);
        group_rows.assign(nb,0);group_header_len.assign(nb,0);group_first_byte.assign(nb,0);
        group_seen.assign(nb,0);side_seen.assign(nb,0);
        band_side_bytes.assign(nb,0);band_side_base.assign(nb+1,0);
        for(U g=0;g<nb;++g){
            const std::string path=BandFold::path(this->row_glob,g);
            int fd=::open(path.c_str(),O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC,0666);
            pfp::check(fd>=0,"open PFP direct group sink");
            pfp::check(::close(fd)==0,"close PFP direct group sink");
        }
        for(U g=0;g<nb;++g){
            const std::string path=BandFold::path(this->row_glob,g);
            int fd=::open(path.c_str(),O_WRONLY|O_CLOEXEC);
            pfp::check(fd>=0,"open PFP direct row extent");
            row_fds.push_back(fd);
        }
        if(with_side)ss.buf.reserve(1u<<20);
    }
    ~DirectFunnel(){
        abort();
        if(ss.fd>=0)::close(ss.fd);
        for(int fd:row_fds)if(fd>=0)::close(fd);
    }
    void abort(){
        side_abort.store(true);
        for(auto& slot:side_slots){std::lock_guard<std::mutex> lock(slot->mu);slot->cv.notify_all();}
        credit_cv.notify_all();
        if(side_thread.joinable())side_thread.join();
    }
    U band_of_job(U job)const override{
        pfp::check(job<job_band.size(),"PFP direct job band");return job_band[job];
    }
    bool sideband_mode()const override{return with_side;}
    void wave_begin(std::vector<DT>& tiles,U wb,unsigned sentinel_byte)override{
        wave_base=wb;wave_row_count=0;wave_row_cursor=wb+(wb==0?1:0);
        wave_tiles=&tiles;
        const U nt=tiles.size();
        tile_band.resize(nt);wave_tile_band.resize(nt);tile_side_bytes.assign(nt,0);
        max_band_wave=0;
        for(U i=0;i<nt;++i){tile_band[i]=tiles[i].band;wave_tile_band[i]=tiles[i].band;max_band_wave=std::max(max_band_wave,tiles[i].band);}
        first_wave_band=nt?tiles[0].band:nb;
        band_begin.assign(nb,0);band_end.assign(nb,0);
        for(U i=0;i<nt;){
            const U b=tile_band[i];const U begin=i;
            while(i<nt && tile_band[i]==b)++i;
            band_begin[b]=begin;band_end[b]=i;
        }
        prep_remaining=std::make_unique<std::atomic<int>[]>(nb);
        band_starts_end=std::make_unique<std::atomic<U>[]>(nb);
        for(U b=0;b<nb;++b){
            prep_remaining[b].store(int(band_end[b]-band_begin[b]),std::memory_order_relaxed);
            band_starts_end[b].store(0,std::memory_order_relaxed);
        }
        prep_next.store(0,std::memory_order_relaxed);row_next.store(0,std::memory_order_relaxed);
        row_completed.store(0,std::memory_order_relaxed);row_ready_prefix.store(0,std::memory_order_relaxed);
        publish_r=0;pending_starts.clear();
        row_starts.clear();row_starts.reserve(2*nb+4);row_starts.push_back({wb,base_group});
        side_slots.clear();side_slots.reserve(nt);
        for(U i=0;i<nt;++i)side_slots.push_back(std::make_unique<SideSlot>());
        side_abort.store(false);
        if(with_side)side_thread=std::thread([this]{side_run();});
        (void)sentinel_byte;
    }
    U prep_claim()override{
        U i=prep_next.load(std::memory_order_relaxed);
        while(i<tile_band.size()){
            if(prep_next.compare_exchange_weak(i,i+1,std::memory_order_relaxed))return i;
        }
        return ~U(0);
    }
    void prep_done(U index)override{
        pfp::check(index<tile_band.size(),"direct prepass index");
        prep_remaining[tile_band[index]].fetch_sub(1,std::memory_order_release);
    }
    // Publish every band whose prepass is complete, in band order.  The caller
    // holds no lock while expanding; publication itself is serialized because
    // it advances the global run/group prefix state.
    bool publish()override{
        std::unique_lock<std::mutex> lock(pub_mu,std::try_to_lock);
        if(!lock.owns_lock())return false;
        bool progress=false;
        while(publish_r<=max_band_wave){
            const U r=publish_r;const U begin=band_begin[r],end=band_end[r];
            if(begin<end){
                if(prep_remaining[r].load(std::memory_order_acquire)!=0)break;
                process_band(r,begin,end);
                row_ready_prefix.store(end,std::memory_order_release);
                progress=true;
            }else if(r<max_band_wave){
                if(bs[r].started && !bs[r].ended)finalize_band(r);
                else if(!bs[r].started && !bs[r].ended){
                    bs[r].ended=true;in_group[r]=current_incoming;transport_base[r]=running_base;
                }
            }
            ++publish_r;
        }
        if(publish_r>max_band_wave){
            wave_row_count=wave_row_cursor-wave_base;
            row_ready_prefix.store(tile_band.size(),std::memory_order_release);
        }
        return progress;
    }
    void process_band(U r,U begin,U end){
        BandState& st=bs[r];
        if(!st.started){
            st.started=true;st.base=running_base;st.incoming=current_incoming;st.eval_g=current_incoming;
            transport_base[r]=st.base;in_group[r]=st.incoming;
            if(r==0 && wave_base==0){
                st.cont=0;st.local_runs=1;st.last_byte=512;st.rows_seen=true;
                feed_grid(r,0,0,st); // global run zero opens at local row zero
            }else{
                const unsigned fb=(*wave_tiles)[begin].first_byte;
                st.cont=(fb==running_last)?1:0;
                st.local_runs=0;st.last_byte=running_last;
            }
        }
        U row=wave_row_cursor;
        if(row<first_row[r])row=first_row[r];
        // The wave's first band accounts for the sentinel row (row 0) even
        // though job tiles start at row 1.
        const U band_row_begin=std::max(wave_base,first_row[r]);
        for(U i=begin;i<end;++i){(*wave_tiles)[i].row_begin=row;row+=(*wave_tiles)[i].rows;}
        wave_row_cursor=row;
        const U band_row_end=row;
        // Process this band's run-opening bitmaps and exact grid cuts.
        pending_starts.clear();
        collecting_starts=true;
        for(U i=begin;i<end;++i){
            DT& t=(*wave_tiles)[i];if(!t.rows)continue;
            st.rows_seen=true;
            if(t.first_byte==st.last_byte && !t.bits.empty())t.bits[0]&=~U(1);
            U j=st.local_runs;
            const U local_base=t.row_begin-first_row[r];
            for(size_t w=0;w<t.bits.size();++w){
                U word=t.bits[w];
                while(word){
                    const unsigned b=unsigned(std::countr_zero(word));
                    const U idx=U(w*64)+b;if(idx>=t.rows)break;
                    const U global=st.base+j;
                    if(global%pfprows::M1_BLOCK_RUNS==0)feed_grid(r,local_base+idx,global,st);
                    ++j;word&=word-1;
                }
            }
            st.local_runs=j;st.last_byte=t.last_byte;
        }
        process_groups(r);
        // The row->group map for this band is a prefix of the wave's start
        // table: the incoming group at the band's first row, then every group
        // opened inside the band.  Counting the same entries prices each
        // group's rows exactly once per wave.
        const U group_at=(r==first_wave_band && wave_base>first_row[r])?base_group:st.incoming;
        const size_t first_index=row_starts.size();
        row_starts.push_back({band_row_begin,group_at});
        for(const auto& s:pending_starts)
            if(s.first>=band_row_begin && s.first<band_row_end)row_starts.push_back(s);
        const size_t end_index=row_starts.size();
        for(size_t k=first_index;k<end_index;++k){
            const U from=row_starts[k].first;
            const U to=k+1<end_index?row_starts[k+1].first:band_row_end;
            pfp::check(to>=from,"direct band group extent");
            group_rows[row_starts[k].second]+=to-from;
        }
        collecting_starts=false;
        band_starts_end[r].store(row_starts.size(),std::memory_order_release);
        pending_starts.clear();
        if(r<max_band_wave)finalize_band(r);
    }
    static constexpr U ROW_BLOCK=8;
    U row_claim(U& count)override{
        U prefix=row_ready_prefix.load(std::memory_order_acquire);
        U i=row_next.load(std::memory_order_relaxed);
        while(i<prefix){
            const U take=std::min<U>(ROW_BLOCK,prefix-i);
            if(row_next.compare_exchange_weak(i,i+take,std::memory_order_relaxed,
                                              std::memory_order_acquire)){count=take;return i;}
            prefix=row_ready_prefix.load(std::memory_order_acquire);
        }
        return ~U(0);
    }
    void row_done(U count)override{row_completed.fetch_add(count,std::memory_order_release);}
    void flush_row_buf(U lane){
        RowBuf& b=row_bufs[lane];
        if(b.data.empty())return;
        pfp::check(b.group<row_fds.size(),"direct row buffer group");
        finiteemit::Emit::pwrite_full(row_fds[b.group],b.data.data(),b.data.size(),b.offset);
        b.offset+=b.data.size();b.data.clear();
    }
    void write_rows(U lane,U group,U offset,const char* data,U len)override{
        pfp::check(lane<row_bufs.size(),"direct row buffer lane");
        RowBuf& b=row_bufs[lane];
        if(b.group!=group || (!b.data.empty() && b.offset+b.data.size()!=offset))flush_row_buf(lane);
        if(b.group!=group){b.group=group;b.offset=offset;b.data.clear();}
        if(len>=RowBuf::CAP){
            flush_row_buf(lane);
            pfp::check(group<row_fds.size(),"direct row extent group");
            finiteemit::Emit::pwrite_full(row_fds[group],data,len,offset);
            b.group=group;b.offset=offset+len;b.data.clear();
            return;
        }
        if(b.data.size()+len>RowBuf::CAP)flush_row_buf(lane);
        if(b.data.empty())b.offset=offset;
        b.data.insert(b.data.end(),data,data+len);
        if(b.data.size()==RowBuf::CAP)flush_row_buf(lane);
    }
    U starts_end(U tile)const override{
        pfp::check(tile<tile_band.size(),"direct starts tile");
        return band_starts_end[tile_band[tile]].load(std::memory_order_acquire);
    }
    const std::pair<U,U>* wave_starts_data()const override{return row_starts.data();}
    const std::vector<U>& group_first_row()const override{return gfirst;}
    int row_fd(U g)const override{pfp::check(g<row_fds.size(),"PFP direct row fd");return row_fds[g];}
    void note_group_first(U g,unsigned byte)override{
        if(g<nb && !group_seen[g]){group_seen[g]=1;group_first_byte[g]=byte;}
    }
    void side_chunk(U index,U lane,U row_begin,U rows,std::vector<uint8_t>&& side,
                    std::vector<uint8_t>&& ms,U reserved,bool last)override{
        pfp::check(index<side_slots.size(),"direct side chunk index");
        tile_side_bytes[index]+=side.size();
        if(!with_side)return;
        SideSlot& slot=*side_slots[index];
        {std::lock_guard<std::mutex> lock(slot.mu);
         SideChunk chunk;chunk.row_begin=row_begin;chunk.rows=rows;chunk.lane=lane;
         chunk.reserved=reserved;chunk.last=last;
         chunk.side=std::move(side);chunk.ms=std::move(ms);
         slot.chunks.push_back(std::move(chunk));slot.rows_total+=rows;}
        slot.cv.notify_all();
    }
    void wave_done()override{
        for(U lane=0;lane<row_bufs.size();++lane)flush_row_buf(lane);
        if(with_side && side_thread.joinable())side_thread.join();
        U bits=0,wave_side=0,wave_ms=0;
        for(size_t i=0;i<side_slots.size();++i){
            band_side_bytes[wave_tile_band[i]]+=tile_side_bytes[i];
            wave_side+=tile_side_bytes[i];
            wave_ms+=side_slots[i]->rows_total;
        }
        for(U i=0;i<tile_band.size();++i)bits+=U((*wave_tiles)[i].bits.size()*sizeof(U));
        prep_bits_peak=std::max(prep_bits_peak,bits);
        side_payload_peak=std::max(side_payload_peak,wave_side);
        side_ms_peak=std::max(side_ms_peak,wave_ms);
        if(wave_base+wave_row_count==n+1){
            for(U r=0;r<=max_band_wave;++r){
                if(bs[r].started && !bs[r].ended)finalize_band(r);
                else if(!bs[r].started && !bs[r].ended){
                    bs[r].ended=true;in_group[r]=current_incoming;transport_base[r]=running_base;
                }
            }
        }
        base_group=row_starts.empty()?base_group:row_starts.back().second;
    }
    bool finished()const override{return row_completed.load(std::memory_order_acquire)==tile_band.size();}
    U wave_rows()const override{return wave_row_count;}
    void finish(){
        if(with_side){
            if(ss.fd>=0){
                if(!ss.buf.empty()){SidebandFile::bytes(ss.fd,ss.buf.data(),ss.buf.size());ss.buf.clear();}
                pfp::check(::close(ss.fd)==0,"close direct shard sideband");ss.fd=-1;
            }
            pfp::check(ss.side_next==nb,"direct sideband group coverage");
        }
        band_side_base.assign(nb+1,0);
        for(U r=0;r<nb;++r)band_side_base[r+1]=band_side_base[r]+band_side_bytes[r];
        total_side=band_side_base[nb];rows_total=n+1;
        if(with_side)
            std::fprintf(stderr,"PFP_CONTEXT_SIDEBAND_DIRECT shards=%llu rows=%llu payload_bytes=%llu header_bytes=%llu source=direct_final\n",
                         (unsigned long long)nb,(unsigned long long)rows_total,
                         (unsigned long long)total_side,
                         (unsigned long long)(pfprows::SidebandFile::HEADER*nb));
        U cover=0;for(U g=0;g<nb;++g)cover+=group_rows[g];
        pfp::check(cover==rows_total,"direct group row coverage");
        for(U g=0;g<nb;++g)if(group[g].started)pfp::check(group_seen[g],"direct group has no first row");
        if(with_side)for(U g=0;g<nb;++g)if(group[g].started)pfp::check(side_seen[g],"direct sideband group has no header");
    }
    void fill(BandFold& fold)const{
        fold.in.assign(nb,-1);fold.out.assign(nb,-1);
        fold.first_row=first_row;fold.end_row=end_row;
        fold.base=transport_base;fold.base.resize(nb);
        fold.group=group;
        for(U g=0;g<nb;++g)if(group[g].started){
            fold.group[g].first_byte=group_first_byte[g];
            fold.group[g].rows=group_rows[g];
        }
        fold.group_of=in_group;fold.moves_of=moves_of;
        fold.rows_total=rows_total;fold.runs_total=runs_total;fold.moves=moves;
        fold.max_rows_moved=max_rows_moved;
        fold.io_bytes=12ull*(n+1);
        fold.sideband_frames=0;fold.sideband_transport_bytes=0;
    }
    void report()const{
        U cut_count=0;for(U r=0;r<nb;++r)cut_count+=cuts[r].size();
        const U lane_buffers=4ull*(1ull<<20)+65536ull*sizeof(finiteemit::Row)+65536ull*9ull;
        std::fprintf(stderr,
            "PFP_FUNNEL mode=direct bands=%llu rows=%llu runs=%llu transport_bytes=0"
            " run_table_bytes=0 grid_points=0 cuts=%llu moved_cuts=%llu"
            " transport_wait_s=0 plan_s=0 output_sum_s=0 output_max_s=0"
            " prep_bits_peak_bytes=%llu side_payload_peak_bytes=%llu side_ms_peak_bytes=%llu"
            " side_credit_peak_bytes=%llu side_credit_cap_bytes=%llu"
            " lane_buffers_bytes=%llu at_64_lanes_buffers_bytes=%llu\n",
            (unsigned long long)nb,(unsigned long long)rows_total,(unsigned long long)runs_total,
            (unsigned long long)cut_count,(unsigned long long)moves,
            (unsigned long long)prep_bits_peak,(unsigned long long)side_payload_peak,
            (unsigned long long)side_ms_peak,(unsigned long long)credit_peak,
            (unsigned long long)(credit_cap*lanes),
            (unsigned long long)lane_buffers,64ull*lane_buffers);
    }
};
// ---------------------------------------------------------------------------
// Exact range summaries for the direct row route.
//
// The direct writer has already put each group's final rows in their final
// file.  A range-summary Wire is the group's post-state, so deriving it needs
// only a sequential scan of those final rows, not another expansion and not a
// transport.  Groups are scanned in parallel into the same bounded
// state-transfer shape as the existing `--scanners` path (first run, cold
// state, clamp/raise envelope, per-symbol run counts and last-256 run
// indices); an O(ranges) prefix then materializes the exact sweep/sample
// state at every group boundary.  The existing `xsa_finish --summary-prepass`
// consumes these files unchanged.
struct DirectScanCarry {
    bool first=true;
    int64_t m=rangesummary::IINF;
    int32_t p=-1;
    U p_sa_last=0,previous_interior=rangesummary::INF64;
    std::array<int64_t,256> rr_len{};
    std::array<U,256> rr_pos{},rr_act{};
    U idx_row=0;
    std::array<U,256> occ{},cum{},lastSample{},lastSampleOcc{},sample_group{};
    DirectScanCarry(){rr_len.fill(-1);sample_group.fill(rangesummary::NO_GROUP);}
};
struct DirectGroupScan {
    bool have_run=false;
    U first_p=0,first_h=0,first_b=0,last_p=0,last_h=0,last_b=0;
    rangesummary::RunFields first_run{},last_run{};
    U runs=0;
    int64_t min_clamp=INT64_MAX;
    std::array<int64_t,256> max_raise{};
    rangesummary::SweepState cold{};
    std::array<U,256> count{},bytes{};
    std::array<std::vector<U>,256> tail,head;
    DirectGroupScan(){max_raise.fill(-1);}
};
static void direct_scan_group(const finiteemit::Row* rows,U row_count,U first_run,
                              const rangesummary::CodeMap& codes,DirectGroupScan& out){
    pfp::check(row_count!=0,"direct range summary of an empty group");
    rangesummary::SweepTracker sweep(codes.n);
    rangesummary::RunFields cur{};
    bool open=false;
    auto close_run=[&](){
        if(!out.have_run){out.first_run=cur;out.have_run=true;}
        else{
            out.min_clamp=std::min(out.min_clamp,
                int64_t(std::min<U>(sweep.s.previous_interior,cur.top)));
            out.max_raise[sweep.s.p]=std::max(out.max_raise[sweep.s.p],int64_t(cur.top));
            out.max_raise[cur.code]=std::max(out.max_raise[cur.code],int64_t(cur.top));
        }
        sweep.advance(uint8_t(cur.code),cur.h,cur.t,cur.top,cur.interior);
        auto& t=out.tail[cur.code];
        auto& h=out.head[cur.code];
        const U run_index=first_run+out.runs;
        if(h.size()<rangesummary::RUN_DIR_OCC)h.push_back(run_index);
        if(t.size()<rangesummary::RUN_DIR_OCC)t.push_back(run_index);
        else t[out.count[cur.code]%rangesummary::RUN_DIR_OCC]=run_index;
        ++out.count[cur.code];out.bytes[cur.code]+=cur.len;
        ++out.runs;out.last_run=cur;
    };
    for(U i=0;i<row_count;++i){
        const finiteemit::Row& r=rows[i];
        const unsigned b=unsigned(r.tag&511);
        const U p=U(r.p)|(U((r.tag>>9)&2047)<<32);
        const U h=U(r.h)|(U((r.tag>>20)&2047)<<32);
        if(!i){out.first_p=p;out.first_h=h;out.first_b=b;}
        out.last_p=p;out.last_h=h;out.last_b=b;
        const unsigned code=codes.code(b);
        if(open && cur.code==code){++cur.len;cur.t=p;cur.interior=std::min(cur.interior,h);}
        else{
            if(open)close_run();
            cur=rangesummary::RunFields{code,1,p,p,h,rangesummary::INF64};
            open=true;
        }
    }
    if(open)close_run();
    out.cold=sweep.s;
}
// Apply one group's state-transfer summary to the exact incoming carry.  This
// is the same clamp/raise envelope as the `--scanners` ScanSummary; the
// first transition is replayed from the real incoming state because a fresh
// group's first run still depends on the previous group's last interior.
static void direct_apply_scan(const DirectGroupScan& sc,U first_row,U rows,U n,
                              DirectScanCarry& g,
                              std::vector<std::pair<U,std::array<U,4>>>& fixes){
    pfp::check(sc.have_run,"direct range summary has no run");
    pfp::check(g.first || g.p!=int32_t(sc.first_run.code),
               "direct range summary does not start on a fresh run");
    rangesummary::SweepTracker seam(n);
    rangesummary::SweepState in{};
    in.rr_len=g.rr_len;in.rr_pos=g.rr_pos;
    for(unsigned c=0;c<256;++c)in.rr_act[c]=uint8_t(g.rr_act[c]);
    in.m=g.m;in.p=g.p;in.p_sa_last=g.p_sa_last;in.previous_interior=g.previous_interior;
    in.first=g.first?1:0;
    seam.set_state(in);
    seam.advance(uint8_t(sc.first_run.code),sc.first_run.h,sc.first_run.t,
                 sc.first_run.top,sc.first_run.interior);
    for(unsigned c=0;c<256;++c){
        const int64_t x=seam.s.rr_len[c];
        if(sc.max_raise[c]>sc.min_clamp || x<sc.max_raise[c]){
            g.rr_len[c]=sc.cold.rr_len[c];g.rr_act[c]=sc.cold.rr_act[c];g.rr_pos[c]=sc.cold.rr_pos[c];
        }else if(x>sc.min_clamp){
            g.rr_len[c]=sc.min_clamp;g.rr_act[c]=0;g.rr_pos[c]=0;
        }else{
            g.rr_len[c]=x;g.rr_act[c]=seam.s.rr_act[c];g.rr_pos[c]=seam.s.rr_pos[c];
        }
        const U end=g.occ[c]+sc.count[c];
        // At most one m13 repair per symbol can be created in this group:
        // the first sample taken here closes the previous owner's stride.
        // It must be found from the group's first occurrences (a forced
        // sample is at most 256 occurrences away); the last-256 window below
        // is only for terminal sample state.
        if(sc.count[c]){
            const U occ0=g.occ[c],last=g.lastSample[c];
            const U limit=std::min<U>(sc.count[c],rangesummary::RUN_DIR_OCC);
            for(U j=0;j<limit;++j){
                const U occ=occ0+j,k=sc.head[c][j];
                if(!(occ%rangesummary::RUN_DIR_OCC) || k-last>=rangesummary::RUN_DIR_GAP){
                    const U previous_group=g.sample_group[c];
                    const U previous_occ=g.lastSampleOcc[c];
                    if(previous_group!=rangesummary::NO_GROUP && previous_group!=first_row)
                        fixes.push_back({k,{previous_group,last,c,occ-previous_occ}});
                    break;
                }
            }
        }
        U start=g.occ[c];
        if(sc.count[c]>=rangesummary::RUN_DIR_OCC)start=(end-1)/rangesummary::RUN_DIR_OCC*rangesummary::RUN_DIR_OCC;
        for(U occ=start;occ<end;++occ){
            const U k=sc.tail[c][(occ-g.occ[c])%rangesummary::RUN_DIR_OCC];
            if(!(occ%rangesummary::RUN_DIR_OCC) || k-g.lastSample[c]>=rangesummary::RUN_DIR_GAP){
                g.lastSample[c]=k;g.lastSampleOcc[c]=occ;g.sample_group[c]=first_row;
            }
        }
        g.occ[c]=end;g.cum[c]+=sc.bytes[c];
    }
    g.first=false;g.m=sc.cold.m;g.p=sc.cold.p;g.p_sa_last=sc.cold.p_sa_last;
    g.previous_interior=sc.cold.previous_interior;g.idx_row=first_row+rows;
}
static std::string direct_summary_path(const std::string& glob,U k){
    pfp::check(glob.find('%')!=std::string::npos,"--band-summary-glob needs a %d range index");
    char name[4096];
    const int n=std::snprintf(name,sizeof(name),glob.c_str(),int(k));
    pfp::check(n>0 && size_t(n)<sizeof(name),"summary path too long");
    return name;
}
static void write_direct_summaries(U n,U nb,U lanes,const std::string& row_glob,
                                   const BandFold& fold,
                                   const rangesummary::CodeMap& codes,
                                   const std::string& glob){
    std::vector<DirectGroupScan> scans(nb);
#pragma omp parallel for num_threads(lanes) schedule(dynamic,1)
    for(U g=0;g<nb;++g){
        const BandGroup& group=fold.group[g];
        pfp::check(group.started,"direct range summary missing group");
        pfp::check(group.rows && group.rows<=SIZE_MAX/sizeof(finiteemit::Row),
                   "direct range summary group extent");
        const std::string path=BandFold::path(row_glob,g);
        const int fd=::open(path.c_str(),O_RDONLY|O_CLOEXEC);
        pfp::check(fd>=0,"open direct rows for range summary");
        const size_t bytes=size_t(group.rows)*sizeof(finiteemit::Row);
        void* map=::mmap(nullptr,bytes,PROT_READ,MAP_PRIVATE,fd,0);
        pfp::check(map!=MAP_FAILED,"map direct rows for range summary");
        pfp::check(::close(fd)==0,"close direct rows for range summary");
        (void)::madvise(map,bytes,MADV_SEQUENTIAL);
        direct_scan_group(static_cast<const finiteemit::Row*>(map),group.rows,group.first_run,codes,scans[g]);
        pfp::check(::munmap(map,bytes)==0,"unmap direct rows for range summary");
    }
    DirectScanCarry carry;
    // scan cold state is indexed by CodeMap.n (raw bytes + the terminal row),
    // so the transfer seam must use that same coordinate.  Passing the raw
    // byte count here silently shifts every sweep position by one.
    pfp::check(codes.n==n+1,"direct range summary corpus/code extent");
    for(U g=0;g<nb;++g){
        const BandGroup& group=fold.group[g];
        std::vector<std::pair<U,std::array<U,4>>> fixes;
        direct_apply_scan(scans[g],group.first_row,group.rows,codes.n,carry,fixes);
        std::sort(fixes.begin(),fixes.end(),[](const auto& a,const auto& b){return a.first<b.first;});
        pfp::check(fixes.size()<=rangesummary::MAX_FIXES,"direct range summary m13 repair count");
        rangesummary::Wire w;
        w.corpus_n=codes.n;w.group=g;w.first_row=group.first_row;w.rows=group.rows;
        w.first_run=group.first_run;w.runs=scans[g].runs;
        w.first_p=scans[g].first_p;w.first_h=scans[g].first_h;w.first_b=scans[g].first_b;
        w.last_p=scans[g].last_p;w.last_h=scans[g].last_h;w.last_b=scans[g].last_b;
        w.first_run_fields=scans[g].first_run;w.last_run_fields=scans[g].last_run;
        w.sweep.rr_len=carry.rr_len;w.sweep.rr_pos=carry.rr_pos;
        for(unsigned c=0;c<256;++c)w.sweep.rr_act[c]=uint8_t(carry.rr_act[c]);
        w.sweep.m=carry.m;w.sweep.p=carry.p;w.sweep.p_sa_last=carry.p_sa_last;
        w.sweep.previous_interior=carry.previous_interior;w.sweep.first=carry.first?1:0;
        w.sample.occ=carry.occ;w.sample.cum=carry.cum;w.sample.lastSample=carry.lastSample;
        w.sample.lastSampleOcc=carry.lastSampleOcc;w.sample.sample_group=carry.sample_group;
        w.sample.idx_row=carry.idx_row;
        w.new_fixes=fixes.size();
        for(size_t i=0;i<fixes.size();++i)w.fixes[i]=fixes[i].second;
        const std::string path=direct_summary_path(glob,g);
        w.save(path);
        std::fprintf(stderr,
            "RANGE_SUMMARY group=%llu rows=%llu first_row=%llu first_run=%llu runs=%llu "
            "first_byte=%llu last_byte=%llu m13_fixes=%zu bytes=%zu path=%s source=direct_scan\n",
            (unsigned long long)g,(unsigned long long)w.rows,(unsigned long long)w.first_row,
            (unsigned long long)w.first_run,(unsigned long long)w.runs,
            (unsigned long long)w.first_b,(unsigned long long)w.last_b,
            fixes.size(),sizeof(w),path.c_str());
    }
}

} // namespace funnel

} // namespace pfprows

int main(int argc,char** argv) try {
    using pfp::U; using pfp::File; using pfp::fs::path; using pfp::check;
    check(argc>=6,"usage: pfp_rows RAW PRIVATE_COLUMNS WORKERS SORT_BYTES POSTING_BYTES"
                  " [--sinks K] [--sink-glob DIR/rows.%d] [--split-runs N] [--group-manifest PATH]"
                  " [--band-sinks N] [--band-sink-glob DIR/rows.%d] [--band-manifest PATH]"
                  " [--band-summary-glob DIR/summary.%d --band-summary-histogram PATH]"
                  " [--band-sideband-glob DIR/sideband.%d]"
                  " [XSA_M20_LOOKUPS=sideband XSA_PFP_SIDEBAND=PATH])");
    path dir=argv[2]; U t=pfp::number(argv[3]), grant=pfp::number(argv[4]), cap=pfp::number(argv[5]);
    // I1 step 2: route the ordered stream to K sinks, one group per sink.
    U sinks=1,split_runs=0; std::string glob,manifest;
    // The mid-stage checkpoint: metadata only, one record per committed range.
    std::string checkpoint_path, witness_budget_path;
    // K band sinks (I1 step 2b): jobs -> contiguous groups by dictionary load,
    // each group's rows to its own sink, each band forwarded by its own thread.
    U band_sinks=1; std::string band_glob,band_manifest;
    std::string band_summary_glob,band_summary_histogram,band_sideband_glob;
    for (int i=6;i<argc;++i) {
        const std::string_view key=argv[i];
        check(i+1<argc,"PFP row option needs a value");
        if (key=="--sinks") sinks=pfp::number(argv[++i]);
        else if (key=="--sink-glob") glob=argv[++i];
        else if (key=="--split-runs") split_runs=pfp::number(argv[++i]);
        else if (key=="--group-manifest") manifest=argv[++i];
        else if (key=="--band-sinks") band_sinks=pfp::number(argv[++i]);
        else if (key=="--band-sink-glob") band_glob=argv[++i];
        else if (key=="--band-manifest") band_manifest=argv[++i];
        else if (key=="--band-summary-glob") band_summary_glob=argv[++i];
        else if (key=="--band-summary-histogram") band_summary_histogram=argv[++i];
        else if (key=="--band-sideband-glob") band_sideband_glob=argv[++i];
        else if (key=="--witness-budget-file") witness_budget_path=argv[++i];
        else if (key=="--checkpoint") checkpoint_path=argv[++i];
        else check(false,"unknown pfp_rows option");
    }
    const char* lookup_mode=std::getenv("XSA_M20_LOOKUPS");
    const bool sideband_mode=lookup_mode && std::string_view(lookup_mode)=="sideband";
    const char* sideband_env=std::getenv("XSA_PFP_SIDEBAND");
    const std::string sideband_base=sideband_env?sideband_env:"";
    const bool band_route=band_sinks>1 || !band_manifest.empty();
    // The build passes --band-sideband-glob; the env spelling remains for the
    // standalone producer and for the one-stream route.
    const bool sideband=sideband_mode || !band_sideband_glob.empty();
    if(sideband && !band_route){
        check(sideband_mode && !sideband_base.empty(),"single-stream sideband needs XSA_M20_LOOKUPS=sideband and XSA_PFP_SIDEBAND=PATH");
        check(sinks==1 && manifest.empty(),"sideband needs the single pipe or --band-sinks");
    }
    if(sideband && band_route){
        check(band_sinks>=2 && !band_glob.empty() && !band_manifest.empty(),"sideband shards need --band-sinks");
        if(band_sideband_glob.empty()){
            check(!sideband_base.empty(),"sideband shards need --band-sideband-glob or XSA_PFP_SIDEBAND=PATH");
            band_sideband_glob=sideband_base+".%d";
        }
    }
    if(!band_sideband_glob.empty())check(band_route,"--band-sideband-glob requires --band-sinks");
    check(t && t<=xsa_limits::WORKERS && t<=U(omp_get_num_procs()) && cap,"PFP row worker/scratch extent");
    check(sinks && sinks<=xsa_limits::SHARDS,"PFP row sink count");
    check(sinks==1 || !glob.empty(),"PFP row K sinks need --sink-glob DIR/rows.%d");
    check(band_summary_glob.empty() == band_summary_histogram.empty(),
          "PFP --band-summary-glob and --band-summary-histogram are one option");
    check(band_summary_glob.empty() || (band_sinks>=2 && !band_glob.empty() && !band_manifest.empty()),
          "PFP range summaries need the --band-sinks row split");
    const char* funnel_env=std::getenv("XSA_PFP_ROW_FUNNEL");
    const std::string_view funnel_name=funnel_env?std::string_view(funnel_env):std::string_view();
    const bool funnel_any=funnel_env && *funnel_env && funnel_name!="0";
    if(funnel_any)
        check(funnel_name=="parallel" || funnel_name=="1" || funnel_name=="direct" || funnel_name=="transport",
              "XSA_PFP_ROW_FUNNEL must be parallel|direct (final-row direct write) or transport (A/B only)");
    const bool parallel_funnel=funnel_any;
    // `parallel` (and the historical `1`) stays the exact row-funnel candidate
    // that writes private transport.  The final-row direct writer is a separate
    // opt-in; it is byte-exact at the tested scales but its performance gate is
    // not certified.
    const bool direct_funnel=funnel_any && funnel_name=="direct";
    if (parallel_funnel) {
        check(band_route && band_sinks>=2,
              "XSA_PFP_ROW_FUNNEL=parallel requires the --band-sinks row route");
        if(!direct_funnel)
            check(band_summary_glob.empty(),
                  "XSA_PFP_ROW_FUNNEL=parallel does not support --band-summary-glob; use the control path");
        const char* inside=std::getenv("XSA_PFP_CUT_INSIDE_RUN");
        check(!(inside && *inside=='1'),
              "XSA_PFP_ROW_FUNNEL=parallel does not support XSA_PFP_CUT_INSIDE_RUN (the control path refuses this cut)");
    }
    if (split_runs) {
        const std::string why="PFP --split-runs "+std::to_string(split_runs)+" is not a multiple of the m1 block grid of "+
                              std::to_string(pfprows::M1_BLOCK_RUNS)+" runs: a group that starts off the grid cannot concatenate its m1 blocks";
        check(!(split_runs%pfprows::M1_BLOCK_RUNS),why.c_str());
    }
    // The sinks exist before the columns are consumed, so a bad path dies early.
    std::vector<int> out;
    if (glob.empty()) out.push_back(STDOUT_FILENO);
    else for (U k=0;k<sinks;++k) {
        const std::string name=pfprows::Router::path(glob,k);
        const int fd=::open(name.c_str(),O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC,0666);
        check(fd>=0,"open PFP row group sink");
        out.push_back(fd);
    }
    signal(SIGPIPE,SIG_DFL); omp_set_dynamic(0);
    File raw(argv[1]); U n=raw.size();
    File refs(dir/"typemeta"),parse(dir/"parse.u64"),inverse(dir/"inverse");
    uint8_t pth[xsacol::HEADER],mth[xsacol::HEADER],ith[xsacol::HEADER];
    check(xsacol::pread_all(parse.fd,0,pth,xsacol::HEADER),"read parse header");
    U m,k;unsigned pw;
    check(xsacol::parse_ids_header(pth,m,k,pw),"PFP parse.u64 format: expected XSCIDS01 packed header (legacy u64 tape refused)");
    check(xsacol::pread_all(refs.fd,0,mth,xsacol::HEADER),"read typemeta header");
    U tk,tm,tn,tterm;unsigned fw,sw;
    check(xsacol::parse_type_header(mth,tk,tm,tn,tterm,fw,sw),"PFP typemeta format: expected XSCTYP01 packed header (legacy phrases.ref refused)");
    check(xsacol::pread_all(inverse.fd,0,ith,xsacol::HEADER),"read inverse header");
    U im;unsigned iw;
    check(xsacol::parse_inv_header(ith,im,iw),"PFP inverse format: expected XSCINV01 packed header (legacy u64 inverse refused)");
    check(n && n<(U(1)<<43) && tk==k && tm==m && tn==n && tterm<k && im==m && k && k<=m && m<=n
          && parse.size()==xsacol::HEADER+m*U(pw)
          && refs.size()==xsacol::type_size(k,fw,sw)
          && inverse.size()==xsacol::HEADER+im*U(iw),"PFP column extent");
    // Only the immutable input's extent is needed. Finite-key spans now
    // address complete words in the vocab; emitted row positions stay raw.
    raw.close();File vocab(dir/"vocab");rawview::Mem types;types.open(vocab.size(),vocab.fd);
    rawview::Stop stop{nullptr,0};rawview::View view(nullptr,n,m,int(t),stop,dir.c_str());
    view.from_parse(parse.fd,refs.fd,k,inverse.fd,grant,types.bytes(),types.size);
    // The refs and inverse are consumed. The parse and type file remain
    // accessible by mapping throughout emit, even when their names retire.
    refs.close();parse.close();inverse.close();
    // These columns are also this route's RESUME SPOOLS: the driver adopts them by
    // sha instead of re-parsing the corpus, so it may ask the stage to keep them.
    { const char* keep=std::getenv("XSA_PFP_KEEP_COLUMNS"); if (!keep || *keep!='1')
        for (const char* name:{"typemeta","parse.u64","inverse","vocab"}) check(pfp::fs::remove(dir/name),"retire consumed PFP column"); }

    using finiteemit::Emit; using route64::Route;
    U d=view.stats.owned;
    Emit::RowsFloor preliminary(view,t,1,t,m);
    preliminary.report("preplan",t,grant);
    auto need_bytes=[&](U s){return preliminary.bytes(s,t);};
    U base=route64::narrow(need_bytes(0)),slots=Emit::fit_rows_slots(preliminary,t,d,grant);
    check(slots,"rows anonymous floor exceeds grant (PFP_ROWS_FLOOR phase=preplan)");
    std::fprintf(stderr,"PFP_ROW_ARENA base=%" PRIu64 " slots=%" PRIu64 " arena=%" PRIu64 " grant=%" PRIu64 "\n",
        base,slots,route64::narrow(need_bytes(slots)),grant);
    // Marks is lazy and windowed: one slot-capacity rank window per lane, not m/8.
    const U marks_lane=route64::narrow(finiteemit::Marks::bytes(std::min<U>(m,slots)));
    std::fprintf(stderr,"PFP_ROW_MARKS parse_positions=%" PRIu64 " lanes=%" PRIu64
        " marks_bytes_per_lane=%" PRIu64 " marks_bytes_total=%" PRIu64 " backing=scratch bounded_window=slots\n",
        m,t,marks_lane,marks_lane*t);
    U target=pfp::ceildiv(slots,2*t);
    Route ix(view,types.bytes(),n,m,int(t),stop); Route::Disjoint budget{cap,slots};
    // Buy the private EF payload only out of the unused half-wave. Growing
    // postings never grow this allowance. Preserve routing parallelism and
    // the old file backing on tight grants or after an oversized refinement.
    const U half=std::max<U>(1,slots/2);
    if(need_bytes(half)<grant)budget.resident_limit=grant-U(need_bytes(half));
    const double route_cpu0=finiteemit::Emit::cpu_now();
    ix.build((dir/"postings").c_str(),target,grant,0,&budget);
    const double route_cpu1=finiteemit::Emit::cpu_now();
    Emit e(ix); e.plan.local_passes=true;
    if(sideband){
        e.sideband=true;
        if(band_route){
            // No global sideband file and no repack: cat frames each packet's
            // suffix bytes into the private band pipe, and the forwarder that
            // already owns the row stream writes the per-shard artifact.
            e.side_fd=-1;
            std::fprintf(stderr,"PFP_CONTEXT_SIDEBAND mode=shards glob=%s header_bytes=%zu basis=LCP_delta_need9 text_at_calls=0 source=forward_stream\n",
                         band_sideband_glob.c_str(),pfprows::SidebandFile::HEADER);
        }else{
            e.side_fd=::open(sideband_base.c_str(),O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC,0600);
            check(e.side_fd>=0,"open PFP context sideband");
            pfprows::SidebandFile::header(e.side_fd,0,nullptr);
            std::fprintf(stderr,"PFP_CONTEXT_SIDEBAND mode=single file=%s header_bytes=%zu basis=LCP_delta_need9 text_at_calls=0\n",
                         sideband_base.c_str(),pfprows::SidebandFile::HEADER);
        }
    }
    U posting_ram=ix.resident.charge(ix.wire);
#ifdef PFP_PAGED_ROUTE_DIRECTORY
    const auto half_wave=Emit::RowsFloor(view,ix,t,m).bytes(half,t);
#else
    const auto half_wave=Emit::RowsFloor(view,t,ix.band_capacity(),ix.layout_capacity(),m).bytes(half,t);
#endif
    bool buckets=!witness_budget_path.empty() && chi_witness::select(n+1,grant,route64::narrow(half_wave));
    U witness_bytes=chi_witness::reservation(n+1,buckets);
    // Reserve the selected witness placement workspace before the EF spool.
    const U witness=!witness_budget_path.empty() && half_wave+witness_bytes<=grant?witness_bytes:0;
    if(half_wave+posting_ram+witness>grant){ix.resident.spill(ix.fd);posting_ram=0;}
    std::fprintf(stderr,"PFP_POSTING_RAM bytes=%" PRIu64 " limit=%" PRIu64 " extent=%" PRIu64 "\n",posting_ram,budget.resident_limit,ix.wire);
    e.prepare(slots,grant,true,false,posting_ram,witness_budget_path.empty()?nullptr:&witness_bytes);
    // Publish before the first row. The finisher only reads this decision
    // AFTER receiving a row, so no polling, durability or rename is needed.
    if(!witness_budget_path.empty()) {
        chi_witness::Reservation decision{buckets,witness_bytes};
        File(witness_budget_path,true).write(0,&decision,sizeof(decision));
        std::fprintf(stderr,"PFP_WITNESS_RESERVE bytes=%" PRIu64 " arena=%" PRIu64 " grant=%" PRIu64 "\n",witness_bytes,e.arrays,grant);
    }
    if(e.plan.scans)std::fprintf(stderr,"PFP_LOCAL_PLAN bands=%zu leaves=%zu scans=%" PRIu64 " equal_classes=%" PRIu64 " realized_slots=%" PRIu64 "\n",
        ix.band_count(),e.plan.jobs.size(),e.plan.scans,e.plan.exact,e.slots);
    // K band sinks: the cat writes a tile straight to its band's sink, so run
    // formation is band-local and the members are cat'd afterwards.
    if (band_sinks>1 || !band_manifest.empty()) {
        check(band_glob.size() && band_manifest.size(),"PFP --band-sinks needs --band-sink-glob and --band-manifest");
        check(band_sinks>=2 && band_sinks<=xsa_limits::SHARDS,"PFP shard sink count");
        const auto& jobs=e.plan.jobs;
        const U nb=std::min<U>(band_sinks,U(jobs.size()));

        pfprows::BandFold fold;
        fold.group.resize(nb);fold.go.assign(nb,0);fold.group_of.assign(nb,0);fold.base.assign(nb,0);
        fold.last_byte.assign(nb,512);fold.moves_of.assign(nb,0);fold.first_row.resize(nb);fold.end_row.resize(nb);
        // The partition is decided ONCE, in job indices, and both the producer's
        // sink switch and the forwarder's targets come from it: two independent
        // walks of the load profile put the band's last job and its end row one
        // job apart, which shifted a band's row base by that job's rows.
        std::vector<U> bound(nb+1,jobs.size());
        { bound[0]=0;U j=0,mass=0;for (U r=1;r<=nb;++r) {const U share=d*r/nb;
            do {if(j==jobs.size())break;mass+=jobs[j++].d;} while(mass<share);bound[r]=j;}
          bound[nb]=jobs.size();for (U r=nb;r;--r) if (bound[r-1]>=bound[r]) bound[r-1]=bound[r]-1; }
        // Only shard cuts, not all job prefixes, need a resident row count.
        std::vector<U> row_at(nb+1);for(U r=0;r<nb;++r){U end=row_at[r];
            for(U j=bound[r];j<bound[r+1];++j)end+=jobs[j].rows;row_at[r+1]=end;}
        for (U r=0;r<nb;++r) {
            std::fprintf(stderr,"PFP_SHARD_PLAN r=%llu jobs=%llu..%llu first_row=%llu end_row=%llu\n",(unsigned long long)r,(unsigned long long)bound[r],(unsigned long long)bound[r+1],(unsigned long long)(r?1+row_at[r]:0),(unsigned long long)(1+row_at[r+1]));
            fold.first_row[r]=r?1+row_at[r]:0;fold.end_row[r]=1+row_at[r+1];   // row 0 is the sentinel before job 0
            fold.group[r].intended_row=fold.end_row[r];
        }
        std::vector<U> band_last(nb);
        for (U r=0;r<nb;++r) band_last[r]=bound[r+1]-1;
        if (parallel_funnel) {
            // The candidate keeps the control's artifacts and refuses modes it
            // cannot make exact rather than silently taking the serial path.
            std::vector<U> job_band(jobs.size(),0);
            for (U r=0;r<nb;++r) for (U j=bound[r];j<bound[r+1];++j) job_band[j]=r;
            if(direct_funnel){
                auto fn=std::make_unique<pfprows::funnel::DirectFunnel>(
                    n,nb,t,sideband,band_glob,band_sideband_glob,fold.first_row,fold.end_row,std::move(job_band));
                e.direct=fn.get();
                try {e.emit_to(-1,jobs.size(),true);}
                catch (...) {fn->abort();throw;}
                fn->finish();
                fn->fill(fold);
                if(sideband){
                    check(fn->total_side==e.totals.side_bytes,"direct sideband payload != emitter bytes");
                    check(fn->band_side_base[nb]==e.totals.side_bytes,"direct sideband payload total");
                    std::fprintf(stderr,"PFP_SIDEBAND_TRANSPORT frames=0 frame_bytes=0 row_pass_bytes=0 source=direct_final\n");
                }
                fn->report();
            } else {
            auto fn=std::make_unique<pfprows::funnel::Funnel>(
                n,nb,sideband,band_glob,band_sideband_glob,fold.first_row,fold.end_row,std::move(job_band));
            fn->start();
            U jr=0,jc=~U(0);
            std::function<int(U,U)> tap=[&](U job,U rows){
                if (job!=jc) {jc=job;jr=0;}
                jr+=rows;
                const U b=fn->job_band[job];
                if (job==band_last[b] && jr==jobs[job].rows) {
                    fn->transport_end(b);
                    if (b+1<nb) return fn->transport_fd[b+1];
                }
                return fn->transport_fd[b];
            };
            std::function<void(U,const finiteemit::Row*,U,const uint8_t*,U)> observe=
                [&](U job,const finiteemit::Row* rows,U count,const uint8_t* side,U side_bytes){
                    fn->observe(job,rows,count,side,side_bytes);
                };
            e.band.tile=&tap;
            e.band.observe=&observe;
            try {e.emit_to(fn->transport_fd[0],jobs.size(),true);}
            catch (...) {fn->abort();throw;}
            fn->join(); // coordinator joins each independent output worker
            fn->fill(fold);
            if(sideband){
                check(fn->total_side==e.totals.side_bytes,"sideband payload != emitter bytes");
                check(fn->band_side_base[nb]==e.totals.side_bytes,"sideband payload total");
                std::fprintf(stderr,"PFP_SIDEBAND_TRANSPORT frames=%llu frame_bytes=%llu row_pass_bytes=0 source=forward_stream\n",
                             fn->sideband_frames,fn->sideband_transport_bytes);
            }
            fn->report();
            }
        } else {
            if(sideband)fold.sideband=std::make_unique<pfprows::SidebandRoute>(n,band_sideband_glob);
            if (!band_summary_glob.empty()) {
                fold.summaries=std::make_unique<rangesummary::Tracker>(
                    rangesummary::CodeMap(band_summary_histogram),band_summary_glob);
                fold.summaries->start_group(0,0,0);
            }
            std::vector<int> write_end(nb),read_end(nb);
            for (U r=0;r<nb;++r) {
                int to[2];check(::pipe(to)==0,"PFP shard drain pipe");
                const int flags=fcntl(to[1],F_GETFL);check(flags>=0 && !fcntl(to[1],F_SETFL,flags|O_NONBLOCK),"nonblocking shard sink");
                read_end[r]=to[0];write_end[r]=to[1];
                const std::string name=pfprows::BandFold::path(band_glob,r);
                const int fd=::open(name.c_str(),O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC,0666);
                check(fd>=0,"open PFP shard group sink");
                const int of=fcntl(fd,F_GETFL);check(of>=0 && !fcntl(fd,F_SETFL,of|O_NONBLOCK),"nonblocking band group sink");
                fold.out.push_back(fd);
            }
            fold.in=read_end;fold.go[0]=1;fold.base[0]=0;
            { const char* inside=std::getenv("XSA_PFP_CUT_INSIDE_RUN");fold.cut_inside=inside && *inside=='1'; }
            std::vector<std::thread> forward;
            for (U r=0;r<nb;++r) forward.emplace_back([&fold,r]{pthread_setname_np(pthread_self(),"band-fwd");try {fold.run(r);} catch (const std::exception& x) {std::fprintf(stderr,"pfp: %s\n",x.what());std::_Exit(1);}});
            U r=0,jr=0,jc=~U(0);
            std::function<int(U,U)> tap=[&](U job,U rows){
                if (job!=jc) {jc=job;jr=0;}
                jr+=rows;
                if (r+1<nb && job==band_last[r] && jr==jobs[job].rows) {::close(write_end[r]);++r;return write_end[r];}
                return write_end[r];
            };
            e.band.tile=&tap;
            try {e.emit_to(write_end[0],jobs.size(),true);} catch (...) {for (U k=0;k<nb;++k) ::close(write_end[k]);for (auto& t:forward) t.join();throw;}
            ::close(write_end[nb-1]);
            for (auto& t:forward) t.join();
            if(fold.sideband){
                fold.sideband->finish(nb);
                check(fold.sideband->payload==e.totals.side_bytes,"sideband payload != emitter bytes");
                check(fold.sideband->rows==n+1,"sideband row total");
                std::fprintf(stderr,"PFP_SIDEBAND_TRANSPORT frames=%llu frame_bytes=%llu row_pass_bytes=0 source=forward_stream\n",
                             fold.sideband_frames,fold.sideband_transport_bytes);
            }
            if (fold.summaries) fold.summaries->finish();
        }
        fold.rows_total=1+row_at.back();
        U cover=0;for (U g=0;g<nb;++g) {if (!fold.group[g].rows) std::fprintf(stderr,"PFP_SHARD_NOTE g=%llu empty\n",(unsigned long long)g);
            if (fold.group[g].first_run%pfprows::M1_BLOCK_RUNS) std::fprintf(stderr,"PFP_SHARD_NOTE g=%llu first_run=%llu off_grid=%llu\n",(unsigned long long)g,(unsigned long long)fold.group[g].first_run,(unsigned long long)(fold.group[g].first_run%pfprows::M1_BLOCK_RUNS));
            if (fold.group[g].first_row!=cover) std::fprintf(stderr,"PFP_SHARD_NOTE g=%llu first_row=%llu cover=%llu\n",(unsigned long long)g,(unsigned long long)fold.group[g].first_row,(unsigned long long)cover);
            cover+=fold.group[g].rows;}
        if (cover!=fold.rows_total) std::fprintf(stderr,"PFP_SHARD_NOTE rows cover=%llu total=%llu\n",(unsigned long long)cover,(unsigned long long)fold.rows_total);
        fold.close_runs();fold.save(band_manifest);fold.report(band_manifest);
        if(direct_funnel && !band_summary_glob.empty()){
            const rangesummary::CodeMap codes(band_summary_histogram);
            pfprows::funnel::write_direct_summaries(n,nb,t,band_glob,fold,codes,band_summary_glob);
        }
    } else if (sinks==1 && manifest.empty()) {
        // ONE PASS. The ordered rows go straight down stdout into the container
        // writer, so no copy of the stream exists on disk at any point: the durable
        // artifact of this stage is the container the reader is filling, and the only
        // thing emit keeps is a metadata-only position per committed range.
        if (!checkpoint_path.empty()) {
            pfprows::EmitProgress progress; progress.at=checkpoint_path;
            e.checkpoint=[&](U rows,U,U ranges,finiteemit::Span last){progress.write(rows,ranges,last);};
            try {e.emit_to(STDOUT_FILENO,e.plan.jobs.size(),true);} catch (...) {throw;}
            std::fprintf(stderr,"PFP_EMIT_CHECKPOINT_FILE path=%s records=%llu bytes=%llu ranges=%zu rows=%llu basis=metadata_only no_row_bytes=1\n",
                checkpoint_path.c_str(),progress.records,progress.bytes,e.plan.jobs.size(),(unsigned long long)(n+1));
        } else e.emit_to(STDOUT_FILENO,e.plan.jobs.size(),true);
    }
    else {
        pfprows::Router router(out,split_runs,n+1);
        int drain[2];check(::pipe(drain)==0,"PFP row group drain pipe");
        std::thread route([&]{try {router.pump(drain[0]);} catch (const std::exception& x) {std::fprintf(stderr,"pfp: %s\n",x.what());std::_Exit(1);}});
        try {e.emit_to(drain[1],e.plan.jobs.size(),true);} catch (...) {::close(drain[1]);route.join();throw;}
        ::close(drain[1]);route.join();
        if (!manifest.empty()) router.save(manifest);
        router.report(manifest);
    }
    if(sideband){
        if(e.side_fd>=0)check(::close(e.side_fd)==0,"close PFP context sideband");
        e.side_fd=-1;
        std::fprintf(stderr,"PFP_CONTEXT_SIDEBAND_EMIT bytes=%llu rows=%llu slot_bytes=%llu common_bytes=%llu key_bytes=%llu "
                     "bytes_per_row=%.4f input_rows=%llu text_at_calls=0\n",
                     (unsigned long long)e.totals.side_bytes,(unsigned long long)e.totals.side_rows,
                     (unsigned long long)e.totals.side_slot,(unsigned long long)e.totals.side_common,
                     (unsigned long long)e.totals.side_key,
                     double(e.totals.side_bytes)/double(n+1),(unsigned long long)(n+1));
    }
    U counted=0,routed=0;for (auto& stripe:ix.stripe) {counted+=stripe.counted;routed+=stripe.routed;}
    check(counted==d && routed==d && (e.adopted?e.totals.loaded<=d:e.totals.loaded==d) && (e.adopted?e.adopted-1:0)+e.totals.rows==n,"PFP dictionary/output coverage");
    // Producer wall intervals, not additive with concurrent context/writer CPU.
    std::fprintf(stderr,"PFP_ROW_TIME aligned_s=%.6f count_s=%.6f plan_s=%.6f route_s=%.6f route_cpu_s=%.6f order_s=%.6f order_cpu_s=%.6f expand_pipe_s=%.6f expand_cpu_s=%.6f"
        " gather_cpu_s=%.6f sort_cpu_s=%.6f key_cmp=%" PRIu64 " text_cmp=%" PRIu64 " waves=%" PRIu64 " tiles=%" PRIu64 "\n",
        view.stats.build,ix.census_s,ix.plan_s,ix.encode_s,route_cpu1-route_cpu0,e.sort_wall,e.sort_cpu,e.stream_wall,e.stream_cpu,
        e.totals.gather,e.totals.sort-e.totals.gather,e.totals.keycmp,e.totals.textcmp,e.waves,e.tiles);
    std::fprintf(stderr,"PFP_ROW_TRANSPORT sink_writes=%" PRIu64 " sink_bytes=%" PRIu64
        " sink_send_s=%.6f sink_wait_s=%.6f lane_queue_blocked_s=%.6f\n",
        e.sink_stats.writes,e.sink_stats.bytes,e.sink_stats.send_s,e.sink_stats.wait,e.queue_blocked);
    std::fprintf(stderr,"PFP_ROWS parse_positions=%" PRIu64 " phrases=%" PRIu64 " offsets=%" PRIu64
        " emit_fixed=%" PRIu64 " slots=%" PRIu64 " ranges=%zu counted=%" PRIu64 " routed=%" PRIu64 " ordered=%" PRIu64
        " groups=%" PRIu64 " shared_groups=%" PRIu64 " rows=%" PRIu64 " posting_bytes=%" PRIu64 "\n",m,k,d,U(base),slots,ix.band_count(),counted,routed,e.totals.loaded,e.totals.groups,e.totals.multi,n+1,ix.wire);
    // Exact block-layer byte counters at stage exit (see /proc/self/io).
    if(FILE* io=std::fopen("/proc/self/io","r")){
        unsigned long long rchar=0,wchar=0,read_bytes=0,write_bytes=0,cancelled=0;
        char key[64];unsigned long long value;
        while(std::fscanf(io,"%63[^:]: %llu\n",key,&value)==2){
            if(!std::strcmp(key,"rchar"))rchar=value;else if(!std::strcmp(key,"wchar"))wchar=value;
            else if(!std::strcmp(key,"read_bytes"))read_bytes=value;
            else if(!std::strcmp(key,"write_bytes"))write_bytes=value;
            else if(!std::strcmp(key,"cancelled_write_bytes"))cancelled=value;
        }
        std::fclose(io);
        std::fprintf(stderr,"PFP_PROC_IO rchar=%llu wchar=%llu read_bytes=%llu write_bytes=%llu cancelled_write_bytes=%llu\n",
                     rchar,wchar,read_bytes,write_bytes,cancelled);
    }
    return 0;
} catch (const std::exception& e) { pfp::fail(e.what()); }
