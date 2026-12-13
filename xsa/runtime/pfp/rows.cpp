// Private row43 producer. Inputs live in the builder's PRIVATE scratch, not
// alongside RAW. The lexical census replaces reparsing/re-deduplicating RAW.
#include "io.hpp"
#include "../bit6/chi_witness_layout.hpp"
#include "../bit6/range_summary.hpp"
#include "../rolling/finite_emit64.hpp"
#include <csignal>
#include <cmath>
#include <thread>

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
    static void header(int fd,U prev_len,const uint8_t prev[9]){
        uint8_t h[HEADER]{};std::memcpy(h,MAGIC,8);h[8]=uint8_t(prev_len);if(prev_len)std::memcpy(h+9,prev,prev_len);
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
    File refs(dir/"phrases.ref"),parse(dir/"parse.u64"),inverse(dir/"inverse");
    U rb=refs.size(),pb=parse.size(),k=rb/sizeof(pfp::Phrase),m=pb/8;
    check(n && n<(U(1)<<43) && pb==8*m && rb==sizeof(pfp::Phrase)*k && k && k<=m && m<=n && inverse.size()==pb,"PFP column extent");
    // Make the per-lane Marks cost visible: it is corpus-proportional, unlike
    // the fixed per-team controls in RowsFloor, and is scratch-backed here.
    const U marks_lane=route64::narrow(finiteemit::Marks::bytes(m));
    std::fprintf(stderr,"PFP_ROW_MARKS parse_positions=%" PRIu64 " lanes=%" PRIu64
        " marks_bytes_per_lane=%" PRIu64 " marks_bytes_total=%" PRIu64 " backing=scratch\n",
        m,t,marks_lane,marks_lane*t);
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
        for (const char* name:{"phrases.ref","parse.u64","inverse","vocab"}) check(pfp::fs::remove(dir/name),"retire consumed PFP column"); }

    using finiteemit::Emit; using route64::Route;
    U d=view.stats.owned;
    Emit::RowsFloor preliminary(view,t,1,t);
    preliminary.report("preplan",t,grant);
    auto need_bytes=[&](U s){return preliminary.bytes(s,t);};
    U base=route64::narrow(need_bytes(0)),slots=Emit::fit_rows_slots(preliminary,t,d,grant);
    check(slots,"rows anonymous floor exceeds grant (PFP_ROWS_FLOOR phase=preplan)");
    std::fprintf(stderr,"PFP_ROW_ARENA base=%" PRIu64 " slots=%" PRIu64 " arena=%" PRIu64 " grant=%" PRIu64 "\n",
        base,slots,route64::narrow(need_bytes(slots)),grant);
    U target=pfp::ceildiv(slots,2*t);
    Route ix(view,types.bytes(),n,m,int(t),stop); Route::Disjoint budget{cap,slots};
    // Buy the private EF payload only out of the unused half-wave. Growing
    // postings never grow this allowance. Preserve routing parallelism and
    // the old file backing on tight grants or after an oversized refinement.
    const U half=std::max<U>(1,slots/2);
    if(need_bytes(half)<grant)budget.resident_limit=grant-U(need_bytes(half));
    ix.build((dir/"postings").c_str(),target,grant,0,&budget);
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
    const auto half_wave=Emit::RowsFloor(view,t,ix.bands.capacity(),ix.slices.capacity()).bytes(half,t);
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
        ix.bands.size(),e.plan.jobs.size(),e.plan.scans,e.plan.exact,e.slots);
    // K band sinks: the cat writes a tile straight to its band's sink, so run
    // formation is band-local and the members are cat'd afterwards.
    if (band_sinks>1 || !band_manifest.empty()) {
        check(band_glob.size() && band_manifest.size(),"PFP --band-sinks needs --band-sink-glob and --band-manifest");
        check(band_sinks>=2 && band_sinks<=xsa_limits::SHARDS,"PFP shard sink count");
        const auto& jobs=e.plan.jobs;
        const U nb=std::min<U>(band_sinks,U(jobs.size()));

        pfprows::BandFold fold;
        if(sideband)fold.sideband=std::make_unique<pfprows::SidebandRoute>(n,band_sideband_glob);
        if (!band_summary_glob.empty()) {
            fold.summaries=std::make_unique<rangesummary::Tracker>(
                rangesummary::CodeMap(band_summary_histogram),band_summary_glob);
            fold.summaries->start_group(0,0,0);
        }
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
        std::vector<int> write_end(nb),read_end(nb);
        for (U r=0;r<nb;++r) {
            const U b0=bound[r],b1=bound[r+1];
            std::fprintf(stderr,"PFP_SHARD_PLAN r=%llu jobs=%llu..%llu first_row=%llu end_row=%llu\n",(unsigned long long)r,(unsigned long long)b0,(unsigned long long)b1,(unsigned long long)(r?1+row_at[r]:0),(unsigned long long)(1+row_at[r+1]));
            fold.first_row[r]=r?1+row_at[r]:0;fold.end_row[r]=1+row_at[r+1];   // row 0 is the sentinel before job 0
            fold.group[r].intended_row=fold.end_row[r];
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
        std::vector<U> band_last(nb);
        for (U r=0;r<nb;++r) band_last[r]=bound[r+1]-1;
        std::vector<std::thread> forward;
        for (U r=0;r<nb;++r) forward.emplace_back([&fold,r]{try {fold.run(r);} catch (const std::exception& x) {std::fprintf(stderr,"pfp: %s\n",x.what());std::_Exit(1);}});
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
        fold.rows_total=1+row_at.back();
        U cover=0;for (U g=0;g<nb;++g) {if (!fold.group[g].rows) std::fprintf(stderr,"PFP_SHARD_NOTE g=%llu empty\n",(unsigned long long)g);
            if (fold.group[g].first_run%pfprows::M1_BLOCK_RUNS) std::fprintf(stderr,"PFP_SHARD_NOTE g=%llu first_run=%llu off_grid=%llu\n",(unsigned long long)g,(unsigned long long)fold.group[g].first_run,(unsigned long long)(fold.group[g].first_run%pfprows::M1_BLOCK_RUNS));
            if (fold.group[g].first_row!=cover) std::fprintf(stderr,"PFP_SHARD_NOTE g=%llu first_row=%llu cover=%llu\n",(unsigned long long)g,(unsigned long long)fold.group[g].first_row,(unsigned long long)cover);
            cover+=fold.group[g].rows;}
        if (cover!=fold.rows_total) std::fprintf(stderr,"PFP_SHARD_NOTE rows cover=%llu total=%llu\n",(unsigned long long)cover,(unsigned long long)fold.rows_total);
        fold.close_runs();fold.save(band_manifest);fold.report(band_manifest);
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
    std::fprintf(stderr,"PFP_ROW_TIME aligned_s=%.6f count_s=%.6f plan_s=%.6f route_s=%.6f order_s=%.6f expand_pipe_s=%.6f"
        " gather_cpu_s=%.6f sort_cpu_s=%.6f key_cmp=%" PRIu64 " text_cmp=%" PRIu64 " waves=%" PRIu64 " tiles=%" PRIu64 "\n",
        view.stats.build,ix.census_s,ix.plan_s,ix.encode_s,e.sort_wall,e.stream_wall,
        e.totals.gather,e.totals.sort-e.totals.gather,e.totals.keycmp,e.totals.textcmp,e.waves,e.tiles);
    std::fprintf(stderr,"PFP_ROWS parse_positions=%" PRIu64 " phrases=%" PRIu64 " offsets=%" PRIu64
        " emit_fixed=%" PRIu64 " slots=%" PRIu64 " ranges=%zu counted=%" PRIu64 " routed=%" PRIu64 " ordered=%" PRIu64
        " groups=%" PRIu64 " shared_groups=%" PRIu64 " rows=%" PRIu64 " posting_bytes=%" PRIu64 "\n",m,k,d,U(base),slots,ix.bands.size(),counted,routed,e.totals.loaded,e.totals.groups,e.totals.multi,n+1,ix.wire);
    return 0;
} catch (const std::exception& e) { pfp::fail(e.what()); }
