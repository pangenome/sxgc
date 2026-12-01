// Private row43 producer. Inputs live in the builder's PRIVATE scratch, not
// alongside RAW. The lexical census replaces reparsing/re-deduplicating RAW.
#include "io.hpp"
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
// Dependency-free SHA-256 (no build dependency is added for a stage receipt).
namespace pfpsha {
using U32 = uint32_t; using U64 = uint64_t;
inline U32 ror(U32 x, int n) { return (x >> n) | (x << (32 - n)); }
constexpr U32 K[64] = {
    0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
    0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
    0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
    0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
    0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
    0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
    0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
    0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u};
struct Sha256 {
    U32 h[8] = {0x6a09e667u,0xbb67ae85u,0x3c6ef372u,0xa54ff53au,0x510e527fu,0x9b05688cu,0x1f83d9abu,0x5be0cd19u};
    unsigned char buf[64]{}; size_t fill = 0; U64 total = 0;
    void block(const unsigned char* p) {
        U32 w[64];
        for (int i = 0; i < 16; ++i) w[i] = (U32(p[4*i]) << 24) | (U32(p[4*i+1]) << 16) | (U32(p[4*i+2]) << 8) | U32(p[4*i+3]);
        for (int i = 16; i < 64; ++i) {
            const U32 s0 = ror(w[i-15], 7) ^ ror(w[i-15], 18) ^ (w[i-15] >> 3);
            const U32 s1 = ror(w[i-2], 17) ^ ror(w[i-2], 19) ^ (w[i-2] >> 10);
            w[i] = w[i-16] + s0 + w[i-7] + s1;
        }
        U32 a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], k = h[7];
        for (int i = 0; i < 64; ++i) {
            const U32 t1 = k + (ror(e, 6) ^ ror(e, 11) ^ ror(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i];
            const U32 t2 = (ror(a, 2) ^ ror(a, 13) ^ ror(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
            k = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
        }
        h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += k;
    }
    void put(const void* data, size_t n) {
        const unsigned char* p = static_cast<const unsigned char*>(data); total += n;
        while (n) { const size_t k = std::min(n, sizeof buf - fill); std::memcpy(buf + fill, p, k); fill += k; p += k; n -= k;
            if (fill == sizeof buf) { block(buf); fill = 0; } }
    }
    std::string hex() {
        const U64 bits = total * 8; unsigned char pad[72];
        const size_t padn = fill < 56 ? 56 - fill : 120 - fill;
        std::memset(pad, 0, padn + 8); pad[0] = 0x80; total -= fill;      // padding is not message
        put(pad, padn);
        unsigned char len[8]; for (int i = 0; i < 8; ++i) len[i] = (unsigned char)(bits >> (56 - 8 * i));
        put(len, 8);
        unsigned char out[32];
        for (int i = 0; i < 8; ++i) { out[4*i] = (unsigned char)(h[i] >> 24); out[4*i+1] = (unsigned char)(h[i] >> 16);
                                      out[4*i+2] = (unsigned char)(h[i] >> 8); out[4*i+3] = (unsigned char)h[i]; }
        char s[65]; for (int i = 0; i < 32; ++i) std::snprintf(s + 2 * i, 3, "%02x", out[i]); return std::string(s, 64);
    }
};
} // namespace pfpsha

// The emit checkpoint is one append-only record per COMMITTED RANGE BOUNDARY of the
// ordered walk. It names a position in the emitted sequence - rows in the sink, the
// sink's byte offset, the sha256 of that prefix and the seam (last emitted key) the
// next range starts from - and never a wave index, because wave composition follows
// the grant and the slot count. A torn tail is never recovery state.
struct EmitCheckpoint {
    bool present = false;
    unsigned long long rows = 0, offset = 0, ranges = 0, seam_p = 0, seam_len = 0;
    unsigned seam_terminal = 0;
    std::string sha;
};

inline EmitCheckpoint read_emit_checkpoint(const std::string& at) {
    EmitCheckpoint cp;
    std::FILE* f = std::fopen(at.c_str(), "r");
    if (!f) return cp;
    std::string text; char buf[4096]; size_t got;
    while ((got = std::fread(buf, 1, sizeof buf, f)) > 0) text.append(buf, got);
    std::fclose(f);
    // Only a record terminated by a newline was ever fully written and fsynced.
    const size_t end = text.find_last_of('\n');
    if (end == std::string::npos) return cp;
    const size_t start = end == 0 ? std::string::npos : text.find_last_of('\n', end - 1);
    const size_t from = start == std::string::npos ? 0 : start + 1;
    const std::string line = text.substr(from, end - from);
    static const std::string tag = "PFP_EMIT_CHECKPOINT ";
    if (line.compare(0, tag.size(), tag) != 0) return cp;
    auto field = [&](const char* key) -> std::string {
        const std::string k = std::string(" ") + key + "=";
        const size_t at = line.find(k);
        if (at == std::string::npos) return std::string();
        const size_t b = at + k.size(), e = line.find(' ', b);
        return line.substr(b, e == std::string::npos ? std::string::npos : e - b);
    };
    auto number = [&](const char* key, unsigned long long& out) {
        const std::string v = field(key);
        if (v.empty() || v.find_first_not_of("0123456789") != std::string::npos) return false;
        out = std::strtoull(v.c_str(), nullptr, 10); return true;
    };
    if (!number("rows", cp.rows) || !number("offset", cp.offset) || !number("ranges", cp.ranges)) return cp;
    cp.sha = field("sha256");
    if (cp.sha.size() != 64) return cp;
    (void)number("seam_p", cp.seam_p); (void)number("seam_len", cp.seam_len);
    unsigned long long term = 0; (void)number("seam_terminal", term); cp.seam_terminal = unsigned(term);
    cp.present = true;
    return cp;
}

// The sink is append-only and is truncated to a committed boundary on resume; this
// keeps the running sha256 of the committed prefix and publishes each new boundary
// only after the bytes it certifies are durable (fsync sink -> append record -> fsync
// record), so a reissue never adopts a prefix the disk did not have.
struct EmitJournal {
    int sink = -1;
    std::string at;
    unsigned long long committed = 0;
    pfpsha::Sha256 sha;
    void absorb(unsigned long long bytes) {
        std::vector<char> buf(1u << 20);
        while (committed < bytes) {
            const size_t want = size_t(std::min<unsigned long long>(buf.size(), bytes - committed));
            const ssize_t z = ::pread(sink, buf.data(), want, off_t(committed));
            pfp::check(z == ssize_t(want), "read back PFP emit row sink prefix");
            sha.put(buf.data(), want);
            committed += want;
        }
    }
    void write(unsigned long long rows, unsigned long long bytes, unsigned long long ranges, finiteemit::Span seam) {
        absorb(bytes);
        const std::string digest = sha.hex();
        pfp::check(::fsync(sink) == 0, "fsync PFP emit row sink");
        char line[512];
        const int n = std::snprintf(line, sizeof line,
            "PFP_EMIT_CHECKPOINT rows=%llu offset=%llu sha256=%s ranges=%llu seam_p=%llu seam_len=%llu seam_terminal=%u\n",
            rows, bytes, digest.c_str(), ranges, (unsigned long long)seam.p, (unsigned long long)seam.len, unsigned(seam.terminal));
        pfp::check(n > 0 && size_t(n) < sizeof line, "PFP emit checkpoint line");
        std::FILE* f = std::fopen(at.c_str(), "a");
        pfp::check(f, "append PFP emit checkpoint");
        pfp::check(std::fwrite(line, 1, size_t(n), f) == size_t(n), "write PFP emit checkpoint");
        pfp::check(std::fflush(f) == 0 && ::fsync(::fileno(f)) == 0, "fsync PFP emit checkpoint");
        pfp::check(std::fclose(f) == 0, "close PFP emit checkpoint");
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
// A band boundary is a JOB boundary, so it may fall inside a run. It may not fall
// inside an m1 block: a group's first GLOBAL run index must be a multiple of
// M1_BLOCK_RUNS=1024 (each m1 block carries its own padded bit streams), so the
// group before it closes a whole number of blocks. The plan's jobs are partitioned
// into K contiguous groups by dictionary load and the cut then moves from that
// intended row to the first row at or past it whose run index is on the grid. That
// row need not OPEN a run -- when the intended row is itself inside a grid run the
// cut lands there and the run spans it, with its length, top and interior split
// between the two groups' writers -- so every group records `fresh`: whether the
// byte of its first row differs from the byte of the row before it. Every moved cut
// is counted and reported.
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
    std::vector<char> go;                     // set when band r may write its group
    std::mutex mu; std::condition_variable cv;
    std::vector<U> moves_of;                  // per band: cuts the grid moved
    // THE GATE HOOK for the continued boundary. The cut moves to the OPENING of the
    // first grid run at or past the intended row, which is a fresh boundary; with
    // this set it moves one row further, into that run, so the run spans the cut and
    // the next band's writer closes it whole. Only the cut ROW moves: the product is
    // identical either way, which is what the gate checks.
    bool cut_inside = false;
    U moves = 0, max_rows_moved = 0, rows_total = 0, runs_total = 0;
    unsigned long long io_bytes = 0;

    // Rows go out in the largest stretches the buffer allows: a group boundary is
    // the only thing that splits one buffer's write.
    static void put(int fd, const finiteemit::Row* rows, size_t n) {
        const char* p = reinterpret_cast<const char*>(rows);
        size_t left = n * sizeof(finiteemit::Row);
        while (left) {
            ssize_t z = ::write(fd, p, left);
            if (z > 0) { p += z; left -= size_t(z); continue; }
            pfp::check(z < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK), "PFP band sink closed");
            pollfd want{fd, POLLOUT, 0}; ::poll(&want, 1, 100);
        }
    }
    void start(U g, U row, U run, unsigned byte, bool fresh) {
        group[g].first_row = row; group[g].first_run = run; group[g].first_byte = byte;
        group[g].fresh = fresh; group[g].started = true;
    }

    U run(size_t r) {
        { std::unique_lock<std::mutex> lock(mu); cv.wait(lock, [&] { return go[r] != 0; }); }
        U gi = group_of[r], outfd = out[gi];
        U seen = 0, rows_g = 0, moved = 0, offset = 0, r0 = 0, cur = 0;
        // `base[r]` is the run index a fresh first row would open, so a first row
        // whose byte continues band r-1's last row stays in the run before it: the
        // numbering is global and continuous across the band boundary either way.
        unsigned prev = r ? last_byte[r] : 512u;     // no row's byte equals 512
        bool started = false;
        std::vector<char> buf(BUFFER_BYTES);
        size_t fill = 0, from = 0;
        for (;;) {
            ssize_t z = ::read(in[r], buf.data() + fill, buf.size() - fill);
            if (z < 0) { pfp::check(errno == EINTR, "PFP band forward read"); continue; }
            if (!z) break;
            io_bytes += (unsigned long long)z;
            fill += size_t(z);
            const size_t whole = fill / sizeof(finiteemit::Row);
            const auto* rows = reinterpret_cast<const finiteemit::Row*>(buf.data());
            for (size_t i = 0; i < whole; ++i) {
                const unsigned byte = unsigned(rows[i].tag & 511);
                const bool opens = byte != prev;               // this row starts a new run
                if (!started) { r0 = r ? (opens ? base[r] : base[r] - 1) : 0; started = true; }
                else if (opens) ++offset;
                cur = r0 + offset;                             // global index of the run this row is in
                const U at = first_row[r] + seen;
                if (gi + 1 < out.size() && at >= group[gi].intended_row && !(cur % M1_BLOCK_RUNS) &&
                    (!cut_inside || !opens)) {
                    // This row starts the next group: the first row at or past the
                    // intended boundary whose run is on the m1 block grid. It need not
                    // open that run: a cut inside the grid run leaves the run to span
                    // the boundary, which the manifest's `fresh` says.
                    put(outfd, rows + from, i - from);
                    from = i;
                    group[gi].rows += rows_g;
                    if (at != group[gi].intended_row) { ++moved; max_rows_moved = std::max(max_rows_moved, at - group[gi].intended_row); }
                    if (outfd != STDOUT_FILENO) ::close(outfd);
                    ++gi;
                    pfp::check(gi < out.size(), "PFP band groups exceed the sink count");
                    outfd = out[gi];
                    rows_g = 0;
                    start(gi, at, cur, byte, opens);
                } else if (!group[gi].started) {
                    // The group this band starts in: only the band that opens it
                    // records its first row, run and byte; a band that continues an
                    // earlier band's group must not restamp them.
                    start(gi, at, cur, byte, opens);
                }
                ++rows_g; ++seen; prev = byte;
            }
            put(outfd, rows + from, whole - from);
            from = 0;
            fill -= whole * sizeof(finiteemit::Row);
            if (fill) std::memmove(buf.data(), buf.data() + whole * sizeof(finiteemit::Row), fill);
        }
        pfp::check(!fill, "PFP band forward ended inside a row");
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
        pfp::check(f, "write PFP band manifest");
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
        pfp::check(std::fclose(f) == 0, "close PFP band manifest");
    }
    void report(const std::string& manifest) const {
        std::fprintf(stderr, "PFP_BAND_SPLIT bands=%zu groups=%zu rows=%llu runs=%llu m1_block_runs=%llu moved_cuts=%llu"
                     " max_rows_moved=%llu cut_inside_run=%u manifest=%s io_bytes=%llu\n", in.size(), group.size(),
                     (unsigned long long)rows_total, (unsigned long long)runs_total, (unsigned long long)M1_BLOCK_RUNS,
                     (unsigned long long)moves, (unsigned long long)max_rows_moved, unsigned(cut_inside),
                     manifest.c_str(), io_bytes);
        for (size_t i = 0; i < group.size(); ++i)
            std::fprintf(stderr, "PFP_BAND_GROUP g=%zu first_row=%llu rows=%llu first_run=%llu fresh=%u runs=%llu"
                         " first_byte=%u intended_row=%llu moved=%llu\n", i, (unsigned long long)group[i].first_row,
                         (unsigned long long)group[i].rows, (unsigned long long)group[i].first_run, unsigned(group[i].fresh),
                         (unsigned long long)group[i].runs, group[i].first_byte, (unsigned long long)group[i].intended_row,
                         (unsigned long long)(group[i].first_row - group[i].intended_row));
        for (size_t i = 0; i < in.size(); ++i)
            std::fprintf(stderr, "PFP_BAND b=%zu first_row=%llu end_row=%llu first_run=%llu\n", i,
                         (unsigned long long)first_row[i], (unsigned long long)end_row[i], (unsigned long long)base[i]);
    }
    static std::string path(const std::string& glob, U k) {
        pfp::check(glob.find('%') != std::string::npos, "PFP --band-sink-glob needs a %d band index");
        char name[4096];
        pfp::check(std::snprintf(name, sizeof name, glob.c_str(), int(k)) > 0, "PFP --band-sink-glob path too long");
        return name;
    }
};
} // namespace pfprows

int main(int argc,char** argv) try {
    using pfp::U; using pfp::File; using pfp::fs::path; using pfp::check;
    check(argc>=6,"usage: pfp_rows RAW PRIVATE_COLUMNS WORKERS SORT_BYTES POSTING_BYTES"
                  " [--sinks K] [--sink-glob DIR/rows.%d] [--split-runs N] [--group-manifest PATH]");
    path dir=argv[2]; U t=pfp::number(argv[3]), grant=pfp::number(argv[4]), cap=pfp::number(argv[5]);
    // I1 step 2: route the ordered stream to K sinks, one group per sink.
    U sinks=1,split_runs=0; std::string glob,manifest;
    // Mid-stage emit resume: the ordered row sink and its checkpoint journal. The
    // stage reads its own record and truncates the sink to the committed boundary.
    std::string sink_path,checkpoint_path;
    // K band sinks (I1 step 2b): jobs -> contiguous groups by dictionary load,
    // each group's rows to its own sink, each band forwarded by its own thread.
    U band_sinks=1; std::string band_glob,band_manifest;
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
        else if (key=="--sink") sink_path=argv[++i];
        else if (key=="--checkpoint") checkpoint_path=argv[++i];
        else check(false,"unknown pfp_rows option");
    }
    check(t && t<=64 && t<=U(omp_get_num_procs()) && cap,"PFP row worker/scratch extent");
    check(sinks && sinks<=64,"PFP row sink count");
    check(sinks==1 || !glob.empty(),"PFP row K sinks need --sink-glob DIR/rows.%d");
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
    // The raw text mapping is read-only file-backed page cache, never sort
    // arena, so rawview::budget() sizes the arena (Emit::emit_arrays) and never
    // refuses a build: the kernel reclaims those pages under pressure.
    rawview::Stop stop{nullptr,0};rawview::Mem text;text.open(n,raw.fd);
    rawview::View view(text.bytes(),n,m,int(t),stop);view.from_parse(parse.fd,refs.fd,k,inverse.fd,grant);
    // No further reads from these columns. Retire them before reserving the
    // posting file; keeping unlinked but still open files wouldn't free space.
    refs.close();parse.close();inverse.close();
    // These columns are also this route's RESUME SPOOLS: the driver adopts them by
    // sha instead of re-parsing the corpus, so it may ask the stage to keep them.
    { const char* keep=std::getenv("XSA_PFP_KEEP_COLUMNS"); if (!keep || *keep!='1')
        for (const char* name:{"phrases.ref","parse.u64","inverse"}) check(pfp::fs::remove(dir/name),"retire consumed PFP column"); }

    using finiteemit::Emit; using route64::Route;
    U d=view.stats.owned,pg=m+(d-k)/route64::PAGE;
    auto base=Emit::emit_arrays(n,m,t,1,pg,0)+Emit::tile_bytes(0,t);
    // Adapt, don't predict: the crude room/48 estimate is only a starting guess. The
    // wave is then re-sized against the SAME arena formula Emit::prepare shrinks with
    // (real slot arrays plus tile bookkeeping), so a grant that fits a smaller wave gets
    // a smaller wave instead of a refusal on a formula that never measured one. Only a
    // grant that fits no wave at all (the fixed floor alone) is a real need, and it is
    // reported here with the floor and the grant.
    auto need_bytes=[&](U s){return Emit::emit_arrays(n,m,t,1,pg,s)+Emit::tile_bytes(s,t);};
    U slots=std::min(d,std::max<U>(1,grant>base?grant-base:0)/48),guess=slots;bool shrunk=false;
    while (slots>1 && need_bytes(slots)>grant) { U drop=U((need_bytes(slots)-grant)/(2*sizeof(finiteemit::Slot)))+1; slots=slots>drop?slots-drop:0; shrunk=true; }
    {const std::string why="PFP row arena: the fixed floor alone needs "+std::to_string(U(base))+" bytes, sort memory is "+std::to_string(U(grant));check(slots,why.c_str());}
    std::fprintf(stderr,"PFP_ROW_ARENA base=%llu guess_slots=%llu slots=%llu shrunk=%u arena=%llu grant=%llu\n",
        (unsigned long long)U(base),(unsigned long long)guess,(unsigned long long)slots,unsigned(shrunk),(unsigned long long)U(need_bytes(slots)),(unsigned long long)U(grant));
    // NO DESCRIPTOR-SLOT CAP AND NO REFUSAL: the slot count is DERIVED from the
    // room the arena has (two slot arrays of 16 B plus the per-slot plan margin,
    // bounded by the dictionary itself), and Emit::prepare shrinks the wave to
    // fit whatever the real plan turns out to need.
    U target=pfp::ceildiv(slots,2*t);
    Route ix(view,text.bytes(),n,m,int(t),stop); Route::Disjoint budget{cap,slots};
    ix.build((dir/"postings").c_str(),target,grant,0,&budget);
    Emit e(ix); e.prepare(slots,grant,true,false);
    check(!e.plan.scans && e.plan.jobs.size()==ix.bands.size(),"PFP ranges require replay");
    // K band sinks: the cat writes a tile straight to its band's sink, so run
    // formation is band-local and the members are cat'd afterwards.
    if (band_sinks>1 || !band_manifest.empty()) {
        check(band_glob.size() && band_manifest.size(),"PFP --band-sinks needs --band-sink-glob and --band-manifest");
        check(band_sinks>=2 && band_sinks<=64,"PFP band sink count");
        const auto& jobs=e.plan.jobs;
        const U nb=std::min<U>(band_sinks,U(jobs.size()));
        std::vector<U> cumd(jobs.size()+1,0),cumr(jobs.size()+1,0);
        for (U j=0;j<jobs.size();++j) {cumd[j+1]=cumd[j]+jobs[j].d;cumr[j+1]=cumr[j]+jobs[j].rows;}
        pfprows::BandFold fold;
        fold.group.resize(nb);fold.go.assign(nb,0);fold.group_of.assign(nb,0);fold.base.assign(nb,0);
        fold.last_byte.assign(nb,512);fold.moves_of.assign(nb,0);fold.first_row.resize(nb);fold.end_row.resize(nb);
        // The partition is decided ONCE, in job indices, and both the producer's
        // sink switch and the forwarder's targets come from it: two independent
        // walks of the load profile put the band's last job and its end row one
        // job apart, which shifted a band's row base by that job's rows.
        std::vector<U> bound(nb+1,jobs.size());
        { bound[0]=0;U j=0;for (U r=1;r<=nb;++r) {const U share=cumd[jobs.size()]*r/nb;U b=j;while (b<jobs.size() && (b==j || cumd[b]<share)) ++b;j=b;bound[r]=b;}
          bound[nb]=jobs.size();for (U r=nb;r;--r) if (bound[r-1]>=bound[r]) bound[r-1]=bound[r]-1; }
        std::vector<int> write_end(nb),read_end(nb);
        for (U r=0;r<nb;++r) {
            const U b0=bound[r],b1=bound[r+1];
            std::fprintf(stderr,"PFP_BAND_PLAN r=%llu jobs=%llu..%llu first_row=%llu end_row=%llu\n",(unsigned long long)r,(unsigned long long)b0,(unsigned long long)b1,(unsigned long long)(r?1+cumr[b0]:0),(unsigned long long)(1+cumr[b1]));
            fold.first_row[r]=r?1+cumr[b0]:0;fold.end_row[r]=1+cumr[b1];   // row 0 is the sentinel before job 0
            fold.group[r].intended_row=fold.end_row[r];
            int to[2];check(::pipe(to)==0,"PFP band drain pipe");
            const int flags=fcntl(to[1],F_GETFL);check(flags>=0 && !fcntl(to[1],F_SETFL,flags|O_NONBLOCK),"nonblocking band sink");
            read_end[r]=to[0];write_end[r]=to[1];
            const std::string name=pfprows::BandFold::path(band_glob,r);
            const int fd=::open(name.c_str(),O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC,0666);
            check(fd>=0,"open PFP band group sink");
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
        fold.rows_total=1+cumr[jobs.size()];
        U cover=0;for (U g=0;g<nb;++g) {if (!fold.group[g].rows) std::fprintf(stderr,"PFP_BAND_NOTE g=%llu empty\n",(unsigned long long)g);
            if (fold.group[g].first_run%pfprows::M1_BLOCK_RUNS) std::fprintf(stderr,"PFP_BAND_NOTE g=%llu first_run=%llu off_grid=%llu\n",(unsigned long long)g,(unsigned long long)fold.group[g].first_run,(unsigned long long)(fold.group[g].first_run%pfprows::M1_BLOCK_RUNS));
            if (fold.group[g].first_row!=cover) std::fprintf(stderr,"PFP_BAND_NOTE g=%llu first_row=%llu cover=%llu\n",(unsigned long long)g,(unsigned long long)fold.group[g].first_row,(unsigned long long)cover);
            cover+=fold.group[g].rows;}
        if (cover!=fold.rows_total) std::fprintf(stderr,"PFP_BAND_NOTE rows cover=%llu total=%llu\n",(unsigned long long)cover,(unsigned long long)fold.rows_total);
        fold.close_runs();fold.save(band_manifest);fold.report(band_manifest);
    } else if (sinks==1 && manifest.empty() && sink_path.empty()) e.emit_to(STDOUT_FILENO,e.plan.jobs.size(),true);
    else if (sinks==1 && manifest.empty()) {
        // THE ORDERED ROW SPOOL. Emit's product is the ordered row stream, so the
        // stream itself is the sink that carries a mid-stage checkpoint: a break
        // inside emit costs the ranges that were not committed, not the whole
        // 10-hour walk. The grant is not part of the record - the row bytes do not
        // depend on it - so a reissue at another -m adopts the same prefix.
        const auto& jobs=e.plan.jobs;
        check(!checkpoint_path.empty(),"PFP --sink needs --checkpoint");
        const U bytes=12*(n+1);
        std::fprintf(stderr,"PFP_EMIT_SPOOL path=%s rows=%llu bytes=%llu corpus_bytes=%llu corpus_ratio=%.2f extra_copies=0 basis=ordered_row_stream\n",
            sink_path.c_str(),(unsigned long long)(n+1),(unsigned long long)bytes,(unsigned long long)n,double(bytes)/double(n?n:1));
        std::vector<U> cum(jobs.size()+1,0);
        for (U j=0;j<jobs.size();++j) cum[j+1]=cum[j]+jobs[j].rows;
        check(cum.back()==n,"PFP emit range row cover");
        const int fd=::open(sink_path.c_str(),O_RDWR|O_CREAT|O_CLOEXEC,0666);
        check(fd>=0,"open PFP emit row sink");
        pfprows::EmitJournal journal;journal.sink=fd;journal.at=checkpoint_path;
        const pfprows::EmitCheckpoint cp=pfprows::read_emit_checkpoint(checkpoint_path);
        U resume=0,keep=0;bool have_seam=false; finiteemit::Span seam{};
        if (cp.present) {
            check(cp.offset==12*cp.rows,"PFP emit checkpoint offset and rows disagree");
            check(::lseek(fd,0,SEEK_END)>=off_t(cp.offset),"PFP emit row sink is shorter than its own checkpoint");
            // VERIFY BEFORE ADOPTING: a reissue must never continue onto a prefix this
            // record did not certify.
            journal.absorb(cp.offset);
            const std::string digest=journal.sha.hex();
            if (digest!=cp.sha) {
                std::fprintf(stderr,"PFP_EMIT_PREFIX_MISMATCH path=%s offset=%llu stored_sha256=%s current_sha256=%s\n",
                    sink_path.c_str(),cp.offset,cp.sha.c_str(),digest.c_str());
                pfp::fail("PFP emit row sink: the committed prefix is not the bytes this checkpoint certified (refusing to continue onto a corrupt prefix; no product was written)");
            }
            // Where that position sits in THIS plan: range boundaries follow the grant
            // through the slot count, so the committed row position is mapped onto the
            // ranges the current plan cuts there. A position that is a range boundary
            // here is adopted exactly, with the seam the record carries.
            const U want=cp.rows;                       // rows in the sink, row-0 sentinel included
            check(want>=1 && want<=n+1,"PFP emit checkpoint row position");
            resume=U(std::upper_bound(cum.begin(),cum.end(),want-1)-cum.begin())-1;
            if (cum[resume]==want-1) {
                keep=cp.offset;have_seam=true;seam.p=cp.seam_p;seam.len=cp.seam_len;seam.terminal=cp.seam_terminal!=0;
            } else {
                // The range containing the committed position is the atomic unit of the
                // ordered walk (a range's expansion has no restart point inside it), so
                // the sink is truncated to the START of that range and the range is
                // emitted whole. Named, and bounded by one range, never by the stage.
                keep=12*(1+cum[resume]);
            }
            std::fprintf(stderr,"PFP_EMIT_RESUME checkpoint=%s committed_rows=%llu committed_offset=%llu sha256=%s resume_range=%llu ranges=%zu sink_rows=%llu sink_offset=%llu exact_range_boundary=%u\n",
                checkpoint_path.c_str(),cp.rows,cp.offset,cp.sha.c_str(),(unsigned long long)resume,jobs.size(),
                (unsigned long long)(keep/12),(unsigned long long)keep,unsigned(have_seam));
            if (keep!=cp.offset)
                std::fprintf(stderr,"PFP_EMIT_RESUME_COARSE range=%llu reemitted_rows=%llu reason=the_range_is_the_atomic_expansion_unit (the committed position is not a range boundary of this plan; the ranges after it are re-derived, nothing before it is re-emitted)\n",
                    (unsigned long long)resume,(unsigned long long)(cp.rows-1-cum[resume]));
            if (keep!=cp.offset) {journal.sha=pfprows::pfpsha::Sha256();journal.committed=0;journal.absorb(keep);}
        } else {
            std::fprintf(stderr,"PFP_EMIT_FRESH sink=%s reason=%s\n",sink_path.c_str(),"no_committed_emit_checkpoint");
        }
        check(::ftruncate(fd,off_t(keep))==0,"truncate PFP emit row sink to its committed boundary");
        check(::lseek(fd,off_t(keep),SEEK_SET)==off_t(keep),"seek PFP emit row sink");
        e.adopted=keep/12;e.next_job=resume;e.prev=seam;e.seam_pending=!have_seam && resume>0;
        if (e.adopted==n+1) {
            std::fprintf(stderr,"PFP_EMIT_ROWS_COMPLETE rows=%llu offset=%llu sha256=%s ranges=%llu the_ordered_stream_is_fully_committed\n",
                (unsigned long long)e.adopted,(unsigned long long)keep,cp.sha.c_str(),(unsigned long long)jobs.size());
        } else {
            e.checkpoint=[&](U rows,U written,U ranges,finiteemit::Span last){journal.write(rows,written,ranges,last);};
            try {e.emit_to(fd,jobs.size(),true);} catch (...) {::close(fd);throw;}
        }
        ::close(fd);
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
