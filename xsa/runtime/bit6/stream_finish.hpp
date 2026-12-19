// Ordered row input needs no seam repair or LCE oracle. Within a BWT run
// the head LCP is its first adjacent LCP and the interior LCP is the minimum
// of the remaining ones. Carry one open run across input packets.
//
// THE ROW-RANGE CONTRACT (I1). One ordered row stream can be written by K
// writers, one per contiguous rank range [A,B) of the same finite stream, and
// their members concatenated in group order. A writer started at A from a
// GroupCarry is the writer that had consumed rows 0..A-1, so `--rows 0:n` with
// no carry files is the unchanged single-group path and every group writes its
// own slice:
//
//   m1    payload blocks concatenate and their (payload, bitPos) directory
//         prefix-sums -- but only if every group but the last ends on the m1
//         block grid, so a continued group must start at a global run index
//         divisible by M1_BLOCK_RUNS (refused otherwise, with the numbers);
//   m12   run-start ROWS are global (`samples.row` is seeded) and m13 run
//         indices are global (`run_base`), so the arrays concatenate and the
//         member headers are rebuilt for the whole;
//   m13   write() closes each symbol's last sample with the distance to the end
//         of the OBSERVED stream. For a group that is the group's own end, so a
//         continued group reports the stride write() would have written for the
//         previous boundary's entry and the merge re-stamps those bytes;
//   m5    NO group writes it. Its witnesses are keyed by TEXT POSITION, not by
//         rank, so the groups' witness sets overlap and no group's positions are a
//         byte range of one bitmap: each group appends ITS OWN positions to a
//         fragment file in its band directory (`--chi-fragment`) and `xsa_finish
//         --assemble` places every fragment into range buckets, deduplicates and
//         encodes m5 there. Writers therefore share no chi state at all;
//   m20/m15  a group consumes rows only: its trailer belongs to the context
//         worker and is not part of this contract yet.
#include <chrono>
#include <cinttypes>
#include <optional>
#include "range_summary.hpp"
#include "repair_ledger.hpp"
#if defined(CHI_TRANSDUCER_SHADOW) || defined(ONE_EXPANSION_PROTOTYPE)
#include "chi_transducer.hpp"
#include <functional>
#include <memory>
#endif
#ifdef ONE_EXPANSION_PROTOTYPE
#include "one_expansion_capsule.hpp"
#endif
namespace rowfinish {
// Wall intervals for the three consumers of this stage. Reporting only.
static inline double now_s() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}
struct Frame { uint32_t pos, lcp, tag; };
static_assert(sizeof(Frame)==12);

// Private C ABI for the fused context/writer subprocess. `state` is Rust-owned
// until xsa_finish_context returns. Row batches are aligned, contiguous row43
// frames, borrowed by rows() only for that call; they must not be retained.
// finish() lends the two payloads back until xsa_finish_context returns; C++
// writes them synchronously and neither retains nor frees either pointer.
struct ContextTrailer {
    const uint8_t* m20; size_t m20_size;
    const uint8_t* m15; size_t m15_size; uint64_t docs;
};
struct ContextHooks {
    void* state;
    void (*rows)(void*,uint64_t,const Frame*,size_t);
    void (*finish)(void*,ContextTrailer*);
    // Worker callbacks borrow ONLY immutable source and their own frame batch.
    // encode returns one opaque Rust-owned partial; drain passes it exactly once
    // to join on the scanner thread. No row pointer survives a callback.
    const void* source;
    void* (*encode)(const void*,uint64_t,const Frame*,size_t);
    void (*join)(void*,uint64_t,size_t,void*);
};

// --------------------------------------------------------------- group carry
// The state of a row writer at one row boundary: the open run neither m1 nor the
// chi sweep has seen yet, the sweep's 256-entry running maxima (SweepImpl) with
// its four scalars, and the two run directories' GLOBAL sampling state -- their
// samples are keyed by global run index and by per-symbol occurrence counts, not
// by rows.
//
// sample_group[c] names the group (by its row_base) whose m13 member holds
// symbol c's latest sample entry, NO_GROUP while c has no sample at all; a
// sample taken by a later group is what closes that entry's stride, so the group
// that takes it reports the repair in `fixes`. Every field is a plain value so
// the three states can be compared and serialized field for field.
static constexpr uint64_t NO_GROUP = ~0ull;

struct GroupCarry {
    static constexpr uint64_t MAGIC = 0x3130505247574f52ull;   // "ROWGRP01", little endian
    static constexpr uint64_t VERSION = 2;
    static constexpr size_t HEADER_WORDS = 21, ARRAY_WORDS = 8*256, GROUPS = 256;
    uint64_t n = 0;             // corpus extent this state belongs to
    uint64_t row_base = 0;      // A: the row this state starts at
    uint64_t run_base = 0;      // global index of the first run this group closes
    uint64_t prev = 0;          // position of row A-1
    bool open = false;          // an open run ends at row A-1
    uint8_t c = 0;
    uint64_t len = 0, h = 0, t = 0, top = 0, interior = 0;
    // The group ended AT a run boundary: it closed its own last run (a producer
    // cuts on a byte change, so the row at B starts a run that belongs to the
    // next group), `c` still names that run's code, and the continuing group's
    // first row must open a DIFFERENT run. Without this the writer would leave
    // its last run open, stamp run_base one run short of the producer's cut and
    // put every continued group off the m1 block grid.
    bool boundary_fresh = false;
    bool first = true;          // the sweep has not advanced yet
    int64_t m = 0;
    int32_t p = -1;
    uint64_t p_sa_last = 0, previous_interior = 0;
    std::array<int64_t,GROUPS> rr_len{};
    std::array<uint64_t,GROUPS> rr_pos{}, rr_act{};
    uint64_t idx_row = 0;       // rows counted by the run directories
    std::array<uint64_t,GROUPS> occ{}, cum{}, lastSample{}, lastSampleOcc{}, sample_group{};
    // (owner: row_base of the group whose m13 holds the entry, global run index
    //  of that entry, symbol, stride write() would have written for it)
    std::vector<std::array<uint64_t,4>> fixes;
    // Private W19 repair-ledger metadata (not serialized in default ROWGRP01 v2).
    // Compact carries store only a bounded local repair slice in `fixes` plus
    // the cumulative prefix cursor/digest; the default format ignores these.
    bool ledger_compact = false;
    bool repair_prefix_pending = false;
    uint64_t repair_prefix_offset = 0, repair_prefix_count = 0, repair_prefix_digest = 0;
    GroupCarry() {
        rr_len.fill(-1);
        sample_group.fill(NO_GROUP);
        m = INT64_MAX;
        previous_interior = INF;
    }
    size_t words() const { return HEADER_WORDS + ARRAY_WORDS + 4*fixes.size(); }
    // A compact carry is emitted as ROWLEDG1 v1 while its cumulative cursor
    // stays inside the legacy cap, and as ROWLEDG1 v2 once the explicit
    // compact chi-only policy is needed; the body is the same bounded local
    // slice plus the u64 cursor/digest.
    static uint64_t ledger_carry_version(uint64_t prefix_count) {
        return prefix_count <= REPAIR_CARRY_CAP ? REPAIR_LEDGER_LEGACY_VERSION
                                                : REPAIR_LEDGER_COMPACT_VERSION;
    }
    static void check_ledger_local_cap(uint64_t count, uint64_t version) {
        const uint64_t cap = repair_ledger_policy_local_cap(
            repair_ledger_policy_for_carry_version(version));
        pf_check(count <= cap, std::string("row-range repair-ledger carry local slice claims ") +
                 std::to_string(count) + " m13 repairs; required cap is " + std::to_string(cap));
    }
    static void check_ledger_prefix_cap(uint64_t count, uint64_t version) {
        const RepairLedgerPolicy policy = repair_ledger_policy_for_carry_version(version);
        const uint64_t cap = repair_ledger_policy_prefix_cap(policy);
        if (version == REPAIR_LEDGER_LEGACY_VERSION)
            pf_check(count <= cap, std::string("row-range repair-ledger carry prefix claims ") +
                     std::to_string(count) + " m13 repairs; required cap is " + std::to_string(cap));
        else
            pf_check(count <= cap, std::string("row-range repair-ledger carry prefix claims ") +
                     std::to_string(count) + " m13 repairs; " +
                     repair_ledger_policy_name(policy) + " policy maximum is " + std::to_string(cap));
    }
    std::vector<uint64_t> pack() const {
        pf_check(!repair_prefix_pending,
                 "row-range carry has a repair-ledger prefix pending materialization before legacy save");
        std::vector<uint64_t> w;
        w.reserve(words());
        for (uint64_t v : {MAGIC, VERSION, n, row_base, run_base, prev, uint64_t(open), uint64_t(c),
                           len, h, t, top, interior, uint64_t(first), uint64_t(m), uint64_t(int64_t(p)),
                           p_sa_last, previous_interior, idx_row, uint64_t(fixes.size()),
                           uint64_t(boundary_fresh)})
            w.push_back(v);
        for (int64_t v : rr_len) w.push_back(uint64_t(v));
        for (const auto* a : {&rr_pos, &rr_act, &occ, &cum, &lastSample, &lastSampleOcc, &sample_group})
            for (uint64_t v : *a) w.push_back(v);
        for (const auto& f : fixes) { w.push_back(f[0]); w.push_back(f[1]); w.push_back(f[2]); w.push_back(f[3]); }
        return w;
    }
    static GroupCarry unpack(const std::vector<uint64_t>& w) {
        GroupCarry g;
        pf_check(w.size() >= HEADER_WORDS && w[0] == MAGIC,
                 "row-range carry is not a group carry (magic " + std::to_string(w.empty() ? 0 : w[0]) +
                 ", expected " + std::to_string(MAGIC) + ")");
        pf_check(w[1] == VERSION, "row-range carry is version " + std::to_string(w[1]) +
                                  ", this writer reads version " + std::to_string(VERSION));
        g.n = w[2]; g.row_base = w[3]; g.run_base = w[4]; g.prev = w[5];
        g.open = w[6] != 0; g.c = uint8_t(w[7]);
        g.len = w[8]; g.h = w[9]; g.t = w[10]; g.top = w[11]; g.interior = w[12];
        g.first = w[13] != 0; g.m = int64_t(w[14]); g.p = int32_t(int64_t(w[15]));
        g.p_sa_last = w[16]; g.previous_interior = w[17]; g.idx_row = w[18];
        const uint64_t fixes = w[19];
        g.boundary_fresh = w[20] != 0;
        pf_check(w.size() == HEADER_WORDS + ARRAY_WORDS + 4*fixes,
                 "row-range carry length " + std::to_string(w.size()) + " is not " +
                 std::to_string(HEADER_WORDS) + " + " + std::to_string(ARRAY_WORDS) + " + 4*" +
                 std::to_string(fixes) + " words");
        size_t at = HEADER_WORDS;
        auto take = [&](std::array<uint64_t,GROUPS>& a) { for (auto& v : a) v = w[at++]; };
        for (auto& v : g.rr_len) v = int64_t(w[at++]);
        take(g.rr_pos); take(g.rr_act); take(g.occ); take(g.cum); take(g.lastSample);
        take(g.lastSampleOcc); take(g.sample_group);
        for (uint64_t k = 0; k < fixes; ++k) g.fixes.push_back({w[at], w[at+1], w[at+2], w[at+3]}), at += 4;
        return g;
    }
    // Private compact vector: identical state header/arrays, a bounded local
    // repair slice, and the cumulative prefix offset/count/digest.  The magic
    // and version are explicit so default readers refuse it by name.
    std::vector<uint64_t> pack_ledger() const {
        const uint64_t local = fixes.size();
        const uint64_t version = ledger_carry_version(repair_prefix_count);
        pf_check(repair_prefix_offset <= repair_prefix_count,
                 "row-range repair-ledger carry prefix offset " + std::to_string(repair_prefix_offset) +
                 " exceeds count " + std::to_string(repair_prefix_count));
        pf_check(repair_prefix_count - repair_prefix_offset == local,
                 "row-range repair-ledger carry local slice " + std::to_string(local) +
                 " does not cover prefix slice " + std::to_string(repair_prefix_count - repair_prefix_offset));
        check_ledger_local_cap(local, version);
        check_ledger_prefix_cap(repair_prefix_count, version);
        std::vector<uint64_t> w;
        w.reserve(REPAIR_LEDGER_HEADER_WORDS + ARRAY_WORDS + 4*fixes.size());
        for (uint64_t v : {REPAIR_LEDGER_MAGIC, version, n, row_base, run_base, prev,
                           uint64_t(open), uint64_t(c), len, h, t, top, interior,
                           uint64_t(first), uint64_t(m), uint64_t(int64_t(p)),
                           p_sa_last, previous_interior, idx_row, local,
                           uint64_t(boundary_fresh), repair_prefix_offset, repair_prefix_count,
                           repair_prefix_digest})
            w.push_back(v);
        for (int64_t v : rr_len) w.push_back(uint64_t(v));
        for (const auto* a : {&rr_pos, &rr_act, &occ, &cum, &lastSample, &lastSampleOcc, &sample_group})
            for (uint64_t v : *a) w.push_back(v);
        for (const auto& f : fixes) { w.push_back(f[0]); w.push_back(f[1]); w.push_back(f[2]); w.push_back(f[3]); }
        return w;
    }
    static GroupCarry unpack_ledger(const std::vector<uint64_t>& w) {
        GroupCarry g;
        pf_check(w.size() >= REPAIR_LEDGER_HEADER_WORDS && w[0] == REPAIR_LEDGER_MAGIC,
                 "row-range repair-ledger carry magic " + std::to_string(w.empty() ? 0 : w[0]) +
                 " is not " + std::to_string(REPAIR_LEDGER_MAGIC));
        const uint64_t version = w[1];
        (void)repair_ledger_policy_for_carry_version(version);
        g.n = w[2]; g.row_base = w[3]; g.run_base = w[4]; g.prev = w[5];
        g.open = w[6] != 0; g.c = uint8_t(w[7]);
        g.len = w[8]; g.h = w[9]; g.t = w[10]; g.top = w[11]; g.interior = w[12];
        g.first = w[13] != 0; g.m = int64_t(w[14]); g.p = int32_t(int64_t(w[15]));
        g.p_sa_last = w[16]; g.previous_interior = w[17]; g.idx_row = w[18];
        const uint64_t local = w[19];
        g.boundary_fresh = w[20] != 0;
        g.repair_prefix_offset = w[21]; g.repair_prefix_count = w[22];
        g.repair_prefix_digest = w[23];
        check_ledger_prefix_cap(g.repair_prefix_count, version);
        check_ledger_local_cap(local, version);
        pf_check(g.repair_prefix_offset <= g.repair_prefix_count &&
                 g.repair_prefix_count - g.repair_prefix_offset == local,
                 "row-range repair-ledger carry prefix slice [" + std::to_string(g.repair_prefix_offset) +
                 "," + std::to_string(g.repair_prefix_count) + ") does not match " +
                 std::to_string(local) + " local repairs");
        pf_check(w.size() == REPAIR_LEDGER_HEADER_WORDS + ARRAY_WORDS + 4*local,
                 "row-range repair-ledger carry length " + std::to_string(w.size()) + " is not " +
                 std::to_string(REPAIR_LEDGER_HEADER_WORDS) + " + " +
                 std::to_string(ARRAY_WORDS) + " + 4*" + std::to_string(local) + " words");
        size_t at = REPAIR_LEDGER_HEADER_WORDS;
        auto take = [&](std::array<uint64_t,GROUPS>& a) { for (auto& v : a) v = w[at++]; };
        for (auto& v : g.rr_len) v = int64_t(w[at++]);
        take(g.rr_pos); take(g.rr_act); take(g.occ); take(g.cum); take(g.lastSample);
        take(g.lastSampleOcc); take(g.sample_group);
        for (uint64_t k = 0; k < local; ++k) g.fixes.push_back({w[at], w[at+1], w[at+2], w[at+3]}), at += 4;
        g.ledger_compact = true;
        return g;
    }
    void save(const std::string& path) const {
        if (ledger_compact) {
#ifdef XSA_BUILD_REPAIR_LEDGER
            const std::vector<uint64_t> w = pack_ledger();
            int fd = ::open(path.c_str(), O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC, 0600);
            pf_check(fd >= 0, "create row-range repair-ledger carry " + path);
            pf_write_full(fd, w.data(), w.size()*8, "row-range repair-ledger carry");
            pf_check(::close(fd) == 0, "close row-range repair-ledger carry " + path);
            return;
#else
            pf_check(false, "row-range repair-ledger carry ROWLEDG1 v1/v2 requires a binary built with XSA_BUILD_REPAIR_LEDGER=1");
#endif
        }
        const std::vector<uint64_t> w = pack();
        int fd = ::open(path.c_str(), O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC, 0600);
        pf_check(fd >= 0, "create row-range carry " + path);
        pf_write_full(fd, w.data(), w.size()*8, "row-range carry");
        pf_check(::close(fd) == 0, "close row-range carry " + path);
    }
    static GroupCarry load(const std::string& path) {
        int fd = ::open(path.c_str(), O_RDONLY|O_CLOEXEC);
        pf_check(fd >= 0, "open row-range carry " + path);
        std::array<uint64_t,HEADER_WORDS> head{};
        pf_read_full(fd, head.data(), sizeof(head), "row-range carry head");
        if (head[0] == REPAIR_LEDGER_MAGIC) {
#ifdef XSA_BUILD_REPAIR_LEDGER
            const uint64_t version = head[1];
            (void)repair_ledger_policy_for_carry_version(version);
            std::array<uint64_t,REPAIR_LEDGER_HEADER_WORDS - HEADER_WORDS> extra_head{};
            pf_read_full(fd, extra_head.data(), sizeof(extra_head), "row-range repair-ledger carry head");
            const uint64_t local = head[19];
            const uint64_t prefix_count = extra_head[1];
            check_ledger_prefix_cap(prefix_count, version);
            check_ledger_local_cap(local, version);
            std::vector<uint64_t> w;
            w.reserve(REPAIR_LEDGER_HEADER_WORDS + ARRAY_WORDS + 4*size_t(local));
            w.insert(w.end(), head.begin(), head.end());
            w.insert(w.end(), extra_head.begin(), extra_head.end());
            w.resize(REPAIR_LEDGER_HEADER_WORDS + ARRAY_WORDS + 4*size_t(local));
            pf_read_full(fd, w.data() + REPAIR_LEDGER_HEADER_WORDS,
                         (ARRAY_WORDS + 4*size_t(local))*8, "row-range repair-ledger carry body");
            char extra; pf_check(::read(fd, &extra, 1) == 0,
                                 "row-range repair-ledger carry " + path + " has trailing bytes");
            pf_check(::close(fd) == 0, "close row-range repair-ledger carry " + path);
            return unpack_ledger(w);
#else
            pf_check(::close(fd) == 0, "close row-range carry " + path);
            pf_check(false, "row-range repair-ledger carry ROWLEDG1 v1/v2 is incompatible with this default writer "
                            "(ROWGRP01 v2 requires XSA_BUILD_REPAIR_LEDGER=1)");
            return GroupCarry{};
#endif
        }
        pf_check(head[0] == MAGIC,
                 "row-range carry has unknown magic " + std::to_string(head[0]) +
                 " (expected ROWGRP01 v2 magic " + std::to_string(MAGIC) +
                 " or ROWLEDG1 v1/v2 magic " + std::to_string(REPAIR_LEDGER_MAGIC) + ")");
        const uint64_t fixes = head[19];
        pf_check(fixes <= REPAIR_CARRY_CAP, "row-range carry claims " + std::to_string(fixes) + " m13 repairs");
        std::vector<uint64_t> w(head.begin(), head.end());
        w.resize(HEADER_WORDS + ARRAY_WORDS + 4*size_t(fixes));
        pf_read_full(fd, w.data() + HEADER_WORDS, (ARRAY_WORDS + 4*size_t(fixes))*8, "row-range carry body");
        char extra; pf_check(::read(fd, &extra, 1) == 0, "row-range carry " + path + " has trailing bytes");
        pf_check(::close(fd) == 0, "close row-range carry " + path);
        return unpack(w);
    }
};

// Materialize the full cumulative repair prefix for a Memory-mode carry that
// was built with only its bounded local slice.  The prefix is a contiguous
// prefix of the single append-only ledger, in the same order the default
// implementation copied from all_fixes.
inline void materialize_repair_prefix(GroupCarry& g, const RepairLedger& ledger) {
    if (!g.repair_prefix_pending) return;
    pf_check(g.repair_prefix_count <= ledger.entries.size(),
             "row-range repair-ledger materialization needs prefix " +
             std::to_string(g.repair_prefix_count) + " repairs, ledger has " +
             std::to_string(ledger.entries.size()));
    g.fixes.assign(ledger.entries.begin(),
                   ledger.entries.begin() + static_cast<std::ptrdiff_t>(g.repair_prefix_count));
    g.repair_prefix_pending = false;
}

struct Blocks {
    ContainerOut* out = nullptr;
    const unsigned sa_stride;
    M1Code code{};
    bool encode_m1 = true;          // false: the private chi-only writer
    bool collect_sparse = true;     // m11 samples
    bool sample_dirs = true;        // m12/m13 directory accumulators
    BitsOut heads, lengths;
    // The m1 block grid, the m12 run-start rows and the m13 run indices are all
    // global: `run_base` is the index of the first run this writer closes.
    uint64_t run_base = 0, runs = 0, payload = 0;
    uint64_t group = 0;                 // this group's row_base, i.e. the owner of its m13 tails
    std::vector<uint8_t> buffer;
    std::vector<std::array<uint64_t,2>> directory;
    StreamRunIndex samples;
    std::vector<uint64_t> sparse;
    std::array<uint64_t,256> sample_group{};
    std::vector<std::array<uint64_t,4>> fixes;

    Blocks(ContainerOut& o, const std::array<uint64_t,256>& freq, unsigned stride)
        : out(&o), sa_stride(stride), code(canonical_huffman_m1(freq)) {
        sample_group.fill(NO_GROUP);
        out->beginStream(1, PF_M1_CODEC_STREAM, 0);
        std::array<uint8_t,2336> header{};
        uint64_t sum = 0;
        for (unsigned c=0; c<256; ++c) {
            put(header.data()+8*c,sum,8); sum += freq[c];
            header[2048+c] = uint8_t(code.lens[c]);
        }
        put(header.data()+2312,M1_BLOCK_RUNS,8);
        put(header.data()+2328,header.size(),8);
        out->append(header.data(),header.size());
    }
    // Private chi-only writer: keep only the carry/histogram state; no m1
    // codebook, m1 blocks, m11 samples or m12/m13 directories are constructed.
    Blocks(const std::array<uint64_t,256>&, unsigned stride)
        : out(nullptr), sa_stride(stride), encode_m1(false),
          collect_sparse(false), sample_dirs(false) {
        sample_group.fill(NO_GROUP);
    }
    void flush() { if (out) out->append(buffer.data(),buffer.size()); buffer.clear(); }
    static void encode_run(const M1Code& code,BitsOut& heads,BitsOut& lengths,uint8_t c,uint64_t len) {
        heads.msb(code.codes[c],unsigned(code.lens[c])); lengths.gamma(len);
    }
    static void encode_block(BitsOut& heads,BitsOut& lengths,std::vector<uint8_t>& buffer,
                             std::vector<std::array<uint64_t,2>>& directory,uint64_t& payload) {
        heads.pad(); lengths.pad();
        pf_check(heads.bitPos<=65535 && lengths.bitPos<=65535,"v10 block bit counts overflow");
        directory.push_back({payload,heads.bitPos | lengths.bitPos<<32});
        buffer.insert(buffer.end(),heads.mem.begin(),heads.mem.end());
        buffer.insert(buffer.end(),lengths.mem.begin(),lengths.mem.end());
        size_t bytes = heads.mem.size()+lengths.mem.size(), pad = (0-bytes)&7;
        buffer.insert(buffer.end(),pad,0); payload += bytes+pad;
        heads.mem.clear(); lengths.mem.clear(); heads.bitPos = lengths.bitPos = 0;
    }
    void block() {
        encode_block(heads,lengths,buffer,directory,payload);
        if (buffer.size()>=1<<20) flush();
    }
    // Continue the writer that produced this carry: its global run index, the
    // two run directories' GLOBAL sampling state, and the m13 repairs earlier
    // groups already reported. A cold writer restores the default state.
    void restore(const GroupCarry& g, uint64_t row_base) {
        run_base = g.run_base; group = row_base;
        sample_group = g.sample_group;
        // A compact ledger carry intentionally omits the historical repair
        // history; the chi-only consumer needs only sweep/sample/run/seam state.
        if (g.ledger_compact) fixes.clear();
        else fixes = g.fixes;
        samples.row = g.idx_row;
        for (unsigned c=0; c<256; ++c) {
            samples.occ[c] = g.occ[c]; samples.cum[c] = g.cum[c];
            samples.lastSample[c] = g.lastSample[c]; samples.lastSampleOcc[c] = g.lastSampleOcc[c];
        }
    }
    void observe(const NRun& r) {
        const uint64_t gk = run_base + runs++;                 // this run's global index
        const uint64_t previous_occ = samples.lastSampleOcc[r.c], previous_group = sample_group[r.c];
        const uint64_t previous_run = samples.lastSample[r.c];
        if (sample_dirs) samples.observe(gk,r.c,r.len);
        else samples.observe_carry_only(gk,r.c,r.len);
        // A new sample closes the previous one. Inside this group observe() has
        // already stamped it; when the previous sample belongs to an EARLIER
        // group, that group's member is written and only the merge can re-stamp
        // it, so carry the stride write() would have written for it.
        if (samples.lastSample[r.c] == gk) {
            if (previous_group != NO_GROUP && previous_group != group)
                fixes.push_back({previous_group, previous_run, r.c, samples.lastSampleOcc[r.c] - previous_occ});
            sample_group[r.c] = group;
        }
        if (collect_sparse && !(gk%(1ULL<<sa_stride))) sparse.push_back(r.t);
    }
    void add(const NRun& r) {
        observe(r);
        if (!encode_m1) return;
        encode_run(code,heads,lengths,r.c,r.len);
        if (!(runs%M1_BLOCK_RUNS)) block();
    }
    void finish(bool last,bool encoded=false) {
        // The stream ends here: every entry an earlier group left open is closed
        // by the final symbol counts, exactly as write() closes this group's own.
        if (last) for (unsigned c=0; c<256; ++c)
            if (sample_group[c] != NO_GROUP && sample_group[c] != group)
                fixes.push_back({sample_group[c], samples.lastSample[c], c, samples.occ[c] - samples.lastSampleOcc[c]});
        if (!encode_m1) return;
        if (!encoded && runs%M1_BLOCK_RUNS) block();
        if (!buffer.empty()) flush();
        out->append(directory.data(),16*directory.size()); out->ms[0].count = runs;
        std::vector<std::array<uint64_t,2>>().swap(directory);
    }
};

// The scanner owns SweepImpl and StreamRunIndex for the entire product. Only
// closed runs enter the m1 jobs. Up to one incomplete block stays here across
// jobs; context for a long open run can leave in capped batches before its
// single record is known. Each lane owns one job, with one more being filled.
struct RunEncoders {
    static constexpr size_t ROW_CAP=65536, RUN_CAP=16*M1_BLOCK_RUNS;
    struct Record { uint64_t len, head, tail, top, interior; uint8_t code; };
    struct Job {
        uint64_t first=0;
        std::vector<Frame> rows;
        std::vector<Record> runs;
        std::vector<uint8_t> bytes;
        std::vector<std::array<uint64_t,2>> directory;
        void* partial=nullptr;
    };
    struct Lane {
        Job job;
        std::mutex mu;
        std::condition_variable cv;
        bool work=false, done=false, stop=false;
        std::thread thread;
    };
    Blocks& blocks; const ContextHooks& ctx;
    std::vector<Lane> lanes;
    Job filling;
    std::vector<Record> pending;
    uint64_t sent=0,drained=0,rows=0,encoded_runs=0,cap_jobs=0;

    RunEncoders(unsigned c,Blocks& b,const ContextHooks& hooks) : blocks(b),ctx(hooks),lanes(c) {
        for (auto& lane:lanes) lane.thread=std::thread([this,&lane]{
            std::unique_lock<std::mutex> lock(lane.mu);
            for (;;) {
                lane.cv.wait(lock,[&]{return lane.work||lane.stop;});
                if (lane.stop) return;
                lock.unlock();
                Job& j=lane.job;
                BitsOut heads,lengths; uint64_t bytes=0;
                for (size_t i=0;i<j.runs.size();++i) {
                    const auto& r=j.runs[i];
                    Blocks::encode_run(blocks.code,heads,lengths,r.code,r.len);
                    if ((i+1)%M1_BLOCK_RUNS==0 || i+1==j.runs.size())
                        Blocks::encode_block(heads,lengths,j.bytes,j.directory,bytes);
                }
                if (!j.rows.empty())
                    j.partial=ctx.encode(ctx.source,j.first,j.rows.data(),j.rows.size());
                lock.lock(); lane.work=false; lane.done=true; lane.cv.notify_one();
            }
        });
    }
    ~RunEncoders() {
        for (auto& l:lanes) {std::lock_guard<std::mutex> lock(l.mu); l.stop=true; l.cv.notify_one();}
        for (auto& l:lanes) l.thread.join();
    }
    void drain() {
        Lane& l=lanes[drained%lanes.size()];
        std::unique_lock<std::mutex> lock(l.mu); l.cv.wait(lock,[&]{return l.done;});
        auto& j=l.job;
        for (auto d:j.directory) { d[0]+=blocks.payload; blocks.directory.push_back(d); }
        blocks.buffer.insert(blocks.buffer.end(),j.bytes.begin(),j.bytes.end());
        blocks.payload+=j.bytes.size(); encoded_runs+=j.runs.size();
        if (blocks.buffer.size()>=1<<20) blocks.flush();
        if (j.partial) ctx.join(ctx.state,j.first,j.rows.size(),j.partial);
        j.partial=nullptr; j.rows.clear(); j.runs.clear(); j.bytes.clear(); j.directory.clear();
        l.done=false; ++drained;
    }
    void submit() {
        if (filling.rows.empty() && filling.runs.empty()) return;
        if (sent-drained==lanes.size()) drain();
        Lane& l=lanes[sent%lanes.size()];
        std::lock_guard<std::mutex> lock(l.mu);
        filling.first=rows-filling.rows.size(); std::swap(l.job,filling);
        ++sent; l.work=true; l.cv.notify_one();
    }
    void row(Frame f) {
        filling.rows.push_back(f); ++rows;
        if (filling.rows.size()==ROW_CAP) { ++cap_jobs; submit(); }
    }
    void closed(const NRun& r,uint64_t top,uint64_t interior) {
        pending.push_back({r.len,r.h,r.t,top,interior,r.c});
        if (pending.size()!=M1_BLOCK_RUNS) return;
        filling.runs.insert(filling.runs.end(),pending.begin(),pending.end()); pending.clear();
        if (filling.runs.size()==RUN_CAP) submit();
    }
    void finish() {
        filling.runs.insert(filling.runs.end(),pending.begin(),pending.end()); pending.clear();
        submit(); while (drained<sent) drain();
        if (encoded_runs!=blocks.runs || rows!=blocks.samples.row)
            pf_fail("run encoder coverage at row " + std::to_string(rows) + ": encoded " +
                    std::to_string(encoded_runs) + " runs, scanner observed " + std::to_string(blocks.runs) +
                    " runs covering " + std::to_string(blocks.samples.row) + " rows");
        fprintf(stderr,"XSA_RUN_ENCODERS consumers=%zu jobs=%" PRIu64 " rows=%" PRIu64 " runs=%" PRIu64
                " row_cap=%zu run_cap=%zu row_cap_jobs=%" PRIu64 " max_live_jobs=%zu\n",
                lanes.size(),sent,rows,encoded_runs,ROW_CAP,RUN_CAP,cap_jobs,lanes.size()+1);
    }
};

// Qualification only: observe the live witness columns of the real sweep after
// each CLOSED run. One rr_pos per active non-END code is retained, not a queue
// of all rows since it was selected. Its age is in SA ranks, not text offsets.
struct PendingWitnessProbe {
    std::array<uint64_t,256> position, origin{}, selected_at_crossing{};
    uint64_t live=0, peak=0, previous_chi=0, crossings=0, last_crossing=0;
    uint64_t max_gap=0, max_age=0, oldest_from=0, oldest_until=0, crossings_during_oldest=0;
    uint64_t peak_by_gap[4]{};
    PendingWitnessProbe() { position.fill(UINT64_MAX); }
    void retire(unsigned c,uint64_t row,uint64_t before) {
        const uint64_t age=row-origin[c];
        if (age>max_age) {
            max_age=age; oldest_from=origin[c]; oldest_until=row;
            crossings_during_oldest=before-selected_at_crossing[c];
        }
        position[c]=UINT64_MAX; --live;
    }
    // A crossing is a run opening at which threshold_reset DELIVERS at least one
    // active witness. Measure occupancy just before each advance by rows since
    // the previous such opening (or row zero), excluding the artificial EOF -1.
    void observe(const SweepImpl<WitnessBatch>& sweep,const NRun& run,uint64_t row) {
        const uint64_t gap=row-last_crossing, before=crossings;
        const unsigned bin=gap<=1?0:gap<=16?1:gap<=256?2:3;
        peak_by_gap[bin]=std::max(peak_by_gap[bin],live);
        if (previous_chi!=sweep.chi) {
            ++crossings; max_gap=std::max(max_gap,gap); last_crossing=row; previous_chi=sweep.chi;
        }
        for (unsigned c=1;c<256;++c) {
            const uint64_t next=sweep.rr_act[c]?sweep.rr_pos[c]:UINT64_MAX;
            if (next==position[c]) continue;
            if (position[c]!=UINT64_MAX) retire(c,row,before);
            if (next!=UINT64_MAX) {
                // advance selects only the current run head or the previous run tail.
                position[c]=next; origin[c]=c==run.c?row:row-1; selected_at_crossing[c]=crossings;
                ++live;
            }
        }
        peak=std::max(peak,live);
    }
    void report(uint64_t rows) {
        const uint64_t at_eof=live;
        for (unsigned c=1;c<256;++c) if(position[c]!=UINT64_MAX) retire(c,rows,crossings);
        std::fprintf(stderr,"XSA_FINISH_PENDING rows=%" PRIu64 " peak_entries=%" PRIu64
                     " peak_retained_rows=%" PRIu64 " at_eof=%" PRIu64 " oldest_rows=%" PRIu64
                     " oldest_from=%" PRIu64 " oldest_until=%" PRIu64 " oldest_crossings=%" PRIu64
                     " live_crossings=%" PRIu64 " max_fire_gap_rows=%" PRIu64
                     " peak_at_gap_0_1=%" PRIu64 " peak_at_gap_2_16=%" PRIu64
                     " peak_at_gap_17_256=%" PRIu64 " peak_at_gap_gt256=%" PRIu64 "\n",
                     rows,peak,peak,at_eof,max_age,oldest_from,oldest_until,crossings_during_oldest,
                     crossings,max_gap,peak_by_gap[0],peak_by_gap[1],peak_by_gap[2],peak_by_gap[3]);
    }
};

// Codec 105 puts ALL low bits before ALL unary high marks. Drain the low
// bits directly and spool only the packed high bits, not an 8-byte replay
// per witness: the ordinary writer needs just one sort and one sorted walk.
static void write_chi(ContainerOut& out, WitnessBitmap& bitmap, uint64_t n, uint64_t chi) {
    pf_check(bitmap.totalValues==chi && !bitmap.duplicates,"chi witness count before encoding");
    unsigned l = chi ? unsigned(std::log2(double(n+1)/double(chi))) : 0;
    uint64_t highbits = chi ? (n>>l)+chi+1 : 0;
    out.begin(5,105,chi); out.num(l); out.num(chi*l); out.num(highbits);
    BitsOut low, high;
    auto drain = [&](BitsOut& bits) {
        if (!bits.mem.empty()) {out.write(bits.mem.data(),bits.mem.size()); bits.mem.clear();}
    };
    auto low_part = [&](uint64_t p) {low.lsb(p,l); if (low.mem.size()>=65536) drain(low);};
    uint64_t i=0, cursor=0, prev=0;
    auto zeros = [&](uint64_t gap) {
        while (gap) {
            const uint64_t z=std::min<uint64_t>(gap,65536*8);
            high.putzeros(z); gap-=z;
            if (high.fd<0 && high.mem.size()>=65536) drain(high);
        }
    };
    auto high_part = [&](uint64_t p) {
        pf_check(p<n && (!i || p>prev),"chi positions not strictly increasing");
        prev=p;
        const uint64_t mark=(p>>l)+i++;
        pf_check(mark>=cursor && mark<highbits,"chi high mark extent");
        zeros(mark-cursor); high.bit(1); cursor=mark+1;
        if (high.fd<0 && high.mem.size()>=65536) drain(high);
    };
    if (bitmap.buckets || bitmap.single_pass) {
        high.fd=chi_temp(bitmap.path);
        bitmap.for_each_sorted([&](uint64_t p) {if (l) low_part(p); high_part(p);});
        low.pad(); drain(low);
    } else {
        // Bitmap control and the assembled union are cheap to replay.
        if (l) bitmap.for_each_sorted(low_part);
        low.pad(); drain(low);
        bitmap.for_each_sorted(high_part);
    }
    pf_check(i==chi && bitmap.totalValues==chi && !bitmap.duplicates,"chi witness count");
    zeros(highbits-cursor); high.pad();
    if (high.fd<0) drain(high); else high.copyTo(out);
    bitmap.cleanup();
}

static uint64_t word() {uint64_t v; pf_read_full(STDIN_FILENO,&v,8,"metadata header"); return v;}
static void member(ContainerOut& out,unsigned id,uint64_t count,uint64_t bytes) {
    out.begin(id,id,count);
    std::vector<uint8_t> buf(1<<20);
    while(bytes) {size_t z=std::min<uint64_t>(bytes,buf.size());pf_read_full(STDIN_FILENO,buf.data(),z,"metadata payload");out.write(buf.data(),z);bytes-=z;}
}

// `--rows A:B` as parsed by the caller; `to == 0` means the histogram's extent.
struct RowRange {
    uint64_t from = 0, to = 0;
    // Whether the run containing row `to` starts there (the row at `to` opens it)
    // or continues this group's last run across the boundary. A producer cuts on
    // the m1 block grid, not on run openings, so most boundaries continue a run.
    bool end_fresh = true;
    // Private range-native helper mode: keep the exact sweep/carry/row and
    // histogram checks and write the chi fragment, but construct no m1, m11,
    // m12 or m13 member and no local group container.
    bool chi_only = false;
    std::string carry_in, carry_out, chi_fragment, witness_budget_file;
    const Frame* mapped_rows = nullptr; // validated private range file, exactly [from,to)
};

// THE CORPUS' CODE ASSIGNMENT, in one place: a run's symbol is the v10 code of
// its byte, so the writer, the prepass and the m7 member must agree on it.
struct CorpusCodes {
    std::array<uint64_t,256> hist{}, freq{};
    uint8_t map[256];
    uint64_t n = 1;
    explicit CorpusCodes(const std::string& histogram) {
        int fd=::open(histogram.c_str(),O_RDONLY|O_CLOEXEC);pf_check(fd>=0,"open byte histogram");
        pf_read_full(fd,hist.data(),sizeof(hist),"byte histogram");::close(fd);
        unsigned code=1;
        for(unsigned b=0;b<256;++b)if(hist[b]) {
            pf_check(code<256 && hist[b]<(1ull<<43) && n<=(1ull<<43)-hist[b],"v10 corpus extent/alphabet");
            map[b]=uint8_t(code);freq[code++]=hist[b];n+=hist[b];
        }
        for(unsigned b=0;b<256;++b)if(!hist[b])map[b]=uint8_t(code++);
        freq[0]=1;pf_check(n>1,"empty corpus");
    }
};

// Row43 -> closed BWT runs. The first row of the next run (or exact EOF) is
// the only lookahead. A long repeat needs one open record, not a row buffer.
struct RunScanner {
    NRun run{};
    uint64_t top=0, interior=INF, prev;
    explicit RunScanner(uint64_t previous) : prev(previous) {}

    template<class Closed>
    void push(Frame f, uint64_t rank, const CorpusCodes& codes, Closed&& closed) {
        const unsigned b=f.tag&511;
        const uint64_t p=f.pos | uint64_t((f.tag>>9)&2047)<<32;
        const uint64_t h=f.lcp | uint64_t((f.tag>>20)&2047)<<32;
        if (!(f.tag>>31 && p<codes.n && (p==codes.n-1)==(rank==0) && b<=256 &&
              (b==256)==(p==0) && h<=codes.n-1-std::max(p,prev)))
            pf_fail("invalid ordered row at rank " + std::to_string(rank) + " positions " +
                    std::to_string(prev) + ":" + std::to_string(p) + " lcp=" + std::to_string(h));
        const uint8_t c=b==256?uint8_t(0):codes.map[b];
        if (!run.len || run.c!=c) {
            if (run.len) closed(run,top,interior);
            run={c,1,p,p}; top=h; interior=INF;
        } else {
            ++run.len; run.t=p; interior=std::min(interior,h);
        }
        prev=p;
    }
};

// Qualification only. Time formation without the writer or its per-run clocks.
// The checksum makes the endpoints, LCPs, length and code observable; the normal
// builder never runs this pass or materializes its input a second time.
static int measure_run_formation(const char* histogram) {
    const CorpusCodes codes(histogram);
    RunScanner scan(codes.n-1);
    uint64_t rows=0, runs=0, checksum=0;
    std::array<uint64_t,256> counts{};
    auto closed=[&](const NRun& r,uint64_t top,uint64_t interior) {
        ++runs; counts[r.c]+=r.len; checksum+=r.h+3*r.t+5*top+7*interior+11*r.len+13*r.c;
    };
    std::vector<Frame> frames(131072);
    double form=0, start=now_s();
    while (rows<codes.n) {
        const size_t take=std::min<uint64_t>(frames.size(),codes.n-rows);
        pf_read_full(0,frames.data(),sizeof(Frame)*take,"formation input");
        double s=now_s();
        for (size_t j=0;j<take;++j) scan.push(frames[j],rows++,codes,closed);
        form+=now_s()-s;
    }
    closed(scan.run,scan.top,scan.interior);
    char extra;
    pf_check(::read(0,&extra,1)==0 && counts==codes.freq,"formation EOF or histogram");
    fprintf(stderr,"XSA_RUN_FORMATION rows=%" PRIu64 " runs=%" PRIu64 " checksum=%" PRIu64
            " form_s=%.6f ns_per_row=%.3f wall_s=%.6f\n",rows,runs,checksum,form,form*1e9/rows,now_s()-start);
    return 0;
}

// ------------------------------------------------------------ carry prepass
// THE BANDS' INDEPENDENCE WIRE. A group writer starts from the state the writer
// before it would have left (GroupCarry), and the only producer of that state is
// that writer on its way out -- so band k cannot begin before band k-1 ends.
// The state is a function of rows 0..A-1 alone, so ONE sequential state-only
// replay of the band row files IN ORDER emits every carry before any writer
// starts, and the K writers then share nothing but this pass.
//
// The pass advances exactly the two states a carry holds and writes no member
// bytes: the chi sweep's cross-run state (SweepImpl::advance's own inputs, with
// no witnesses -- ChiNullSink) and the run directories' GLOBAL sampling state
// (StreamRunIndex::observe, the call Blocks::add makes, so the `fixes` are the
// m13 tail-stride repairs the sequential chain reports).
struct BandBoundary {
    uint64_t first_row = 0, rows = 0, first_run = 0;
    // `first_run` is the global index of the run CONTAINING the band's first row;
    // `fresh` says that run starts there instead of continuing the run the band
    // before it left open.
    bool fresh = true;
};

// The manifest pfp_rows writes for `--band-sinks`. Only the numbers a carry is
// checked against are read; the band list must be contiguous from row 0 and cover
// the corpus, which is what makes `first_row` a legal cut.
static std::vector<BandBoundary> read_band_manifest(const std::string& path) {
    int fd = ::open(path.c_str(), O_RDONLY|O_CLOEXEC);
    pf_check(fd >= 0, "open band manifest " + path);
    std::string text;
    char buf[1<<16]; ssize_t z;
    while ((z = ::read(fd, buf, sizeof buf)) > 0) text.append(buf, size_t(z));
    pf_check(z == 0, "read band manifest " + path);
    pf_check(::close(fd) == 0, "close band manifest " + path);
    const size_t groups = text.find("\"groups\"");
    pf_check(groups != std::string::npos, "band manifest " + path + " has no \"groups\" array");
    auto field = [&](const char* key, size_t from) {
        const std::string k = std::string("\"") + key + "\":";
        const size_t at = text.find(k, from);
        pf_check(at != std::string::npos,
                 "band manifest " + path + " has no " + k + " at or after byte " + std::to_string(from));
        size_t i = at + k.size();
        while (i < text.size() && text[i] == ' ') ++i;
        char* end = nullptr;
        const unsigned long long v = std::strtoull(text.c_str() + i, &end, 10);
        pf_check(end && end != text.c_str() + i, "band manifest " + path + " has a non-numeric " + k);
        return std::pair<uint64_t,size_t>(uint64_t(v), size_t(end - text.c_str()));
    };
    std::vector<BandBoundary> bands;
    for (size_t at = groups;;) {
        if (text.find("\"first_row\":", at) == std::string::npos) break;
        const auto first_row = field("first_row", at);
        const auto rows = field("rows", first_row.second);
        const auto first_run = field("first_run", rows.second);
        const std::string key = "\"fresh\":";
        const size_t f = text.find(key, first_run.second);
        pf_check(f != std::string::npos,
                 "band manifest " + path + " has no " + key + " after byte " + std::to_string(first_run.second));
        const bool fresh = text.compare(f + key.size(), 4, "true") == 0;
        pf_check(fresh || text.compare(f + key.size(), 5, "false") == 0,
                 "band manifest " + path + " has a non-boolean " + key);
        bands.push_back({first_row.first, rows.first, first_run.first, fresh});
        at = f + key.size();
    }
    pf_check(!bands.empty(), "band manifest " + path + " describes no groups");
    return bands;
}

// Replay ROWFILES in order and save the carry each band would have received at
// its own first_row as <outDir>/carry.<k> for k >= 1 (band 0 starts cold).
static int carry_prepass(const std::string& histogram, const std::string& manifest,
                         const std::vector<std::string>& rowFiles, const std::string& outDir) {
    const double t_entry = now_s();
    CorpusCodes codes(histogram);
    const auto& freq = codes.freq;
    const uint64_t n = codes.n;
    const std::vector<BandBoundary> bands = read_band_manifest(manifest);
    pf_check(bands.size() == rowFiles.size(),
             "the manifest describes " + std::to_string(bands.size()) + " bands but " +
             std::to_string(rowFiles.size()) + " row files were given");
    pf_check(bands[0].first_row == 0, "the first band must start at row 0, not " +
             std::to_string(bands[0].first_row));
    uint64_t covered = 0;
    for (size_t k = 0; k < bands.size(); ++k) {
        pf_check(bands[k].first_row == covered,
                 "band " + std::to_string(k) + " starts at row " + std::to_string(bands[k].first_row) +
                 ", not at " + std::to_string(covered) + ": a band list must be contiguous from row 0");
        covered += bands[k].rows;
    }
    pf_check(covered == n, "the manifest's bands cover " + std::to_string(covered) +
             " rows, the corpus is n=" + std::to_string(n));
    // The two states a carry holds, advanced exactly as Blocks and SweepImpl do.
    SweepImpl<ChiNullSink> sweep(n);
    StreamRunIndex samples;
    std::array<uint64_t,256> sample_group; sample_group.fill(NO_GROUP);
    std::vector<std::array<uint64_t,4>> fixes;
    uint64_t runs = 0, prev = n - 1, top = 0, interior = INF;
    // The band whose m13 owns the samples taken so far. It changes AFTER the row
    // that starts a band, so the run that ends there is still the previous band's
    // -- the band whose writer closed it.
    uint64_t group = 0;
    NRun run{};
    double spend_read = 0, spend_run = 0, spend_carry = 0;
    auto close_run = [&] {
        if (!run.len) return;
        const uint64_t gk = runs;            // this run's GLOBAL index (the pass starts cold)
        const uint64_t previous_occ   = samples.lastSampleOcc[run.c];
        const uint64_t previous_group = sample_group[run.c];
        const uint64_t previous_run   = samples.lastSample[run.c];
        samples.observe(gk, run.c, run.len);
        // A sample this run takes closes the symbol's previous one. If that one
        // belongs to an EARLIER band, its m13 member is already written and only
        // the merge can re-stamp it: this is the (<=256 entry) repair list.
        if (samples.lastSample[run.c] == gk) {
            if (previous_group != NO_GROUP && previous_group != group)
                fixes.push_back({previous_group, previous_run, run.c,
                                 samples.lastSampleOcc[run.c] - previous_occ});
            sample_group[run.c] = group;
        }
        sweep.advance(run, top, interior);
        ++runs;
    };
    auto save_carry = [&](size_t k) {
        const double s = now_s();
        GroupCarry next;
        next.n = n; next.row_base = bands[k].first_row; next.run_base = runs;
        next.prev = prev;
        // A fresh boundary ends the run before it, so the carry holds only the code
        // that run ended with. A continued boundary hands the OPEN run over: the
        // next group closes it, with the length, top and interior it has here.
        next.open = !bands[k].fresh;
        next.c = run.c;
        next.len = next.open ? run.len : 0;
        next.h = next.open ? run.h : 0;
        next.t = next.open ? run.t : 0;
        next.top = top; next.interior = interior; next.boundary_fresh = bands[k].fresh;
        next.first = sweep.first; next.m = sweep.m; next.p = sweep.p;
        next.p_sa_last = sweep.p_sa_last; next.previous_interior = sweep.previous_interior;
        for (unsigned cc=0;cc<256;++cc) {
            next.rr_len[cc]=sweep.rr_len[cc];next.rr_pos[cc]=sweep.rr_pos[cc];
            next.rr_act[cc]=sweep.rr_act[cc]?1:0;
        }
        next.idx_row = samples.row;
        for (unsigned cc=0;cc<256;++cc) {
            next.occ[cc]=samples.occ[cc];next.cum[cc]=samples.cum[cc];
            next.lastSample[cc]=samples.lastSample[cc];next.lastSampleOcc[cc]=samples.lastSampleOcc[cc];
            next.sample_group[cc]=sample_group[cc];
        }
        next.fixes = fixes;
        const std::string path = outDir + "/carry." + std::to_string(k);
        next.save(path);
        fprintf(stderr,"XSA_FINISH_CARRY_PREPASS_BAND band=%zu row_base=%llu run_base=%llu "
                       "idx_row=%llu fresh=%u open_code=%u open_run=%llu m13_fixes=%zu path=%s\n",
                k,(unsigned long long)next.row_base,(unsigned long long)next.run_base,
                (unsigned long long)next.idx_row,unsigned(next.boundary_fresh),unsigned(next.c),
                (unsigned long long)next.len,next.fixes.size(),path.c_str());
        spend_carry += now_s() - s;
    };
    std::vector<Frame> packet(131072);
    for (size_t band = 0; band < rowFiles.size(); ++band) {
        const int fd = ::open(rowFiles[band].c_str(), O_RDONLY|O_CLOEXEC);
        pf_check(fd >= 0, "open band rows " + rowFiles[band]);
        const uint64_t lo = bands[band].first_row, hi = lo + bands[band].rows;
        for (uint64_t rank = lo; rank < hi;) {
            const size_t take = std::min<uint64_t>(packet.size(), hi - rank);
            double s = now_s();
            pf_read_full(fd, packet.data(), take*sizeof(Frame), "band rows");
            spend_read += now_s() - s; s = now_s();
            for (size_t j = 0; j < take; ++j, ++rank) {
                auto f = packet[j]; unsigned b = f.tag&511;
                uint64_t p = f.pos | uint64_t((f.tag>>9)&2047)<<32;
                uint64_t h = f.lcp | uint64_t((f.tag>>20)&2047)<<32;
                pf_check(f.tag>>31 && p<n && (p==n-1)==(rank==0) && b<=256 && (b==256)==(p==0) &&
                         h<=n-1-std::max(p,prev),"invalid ordered row");
                const uint8_t c = b==256?uint8_t(0):codes.map[b];
                const bool opened = !run.len || run.c!=c;
                // A band cut is a JOB boundary: it lands on the m1 block grid but not
                // necessarily on a run opening. The run containing the band's first
                // row is the manifest's first_run either way -- a fresh first row
                // closes the run before it first, a continued one leaves that run
                // open for this band -- and the run must sit on the grid because the
                // groups' m1 blocks only concatenate there. Refuse with both sides.
                if (rank == bands[band].first_row && band) {
                    pf_check(opened == bands[band].fresh,
                             "band " + std::to_string(band) + " starts at row " + std::to_string(rank) +
                             " with code " + std::to_string(int(c)) + " and the " +
                             std::to_string(run.len) + " rows before it end in code " +
                             std::to_string(int(run.c)) + ": fresh=" +
                             std::string(bands[band].fresh ? "true" : "false") +
                             " in the manifest, fresh=" + std::string(opened ? "true" : "false") +
                             " in the row stream");
                    if (bands[band].fresh) close_run();   // a continued row leaves the run open
                    pf_check(bands[band].first_run == runs,
                             "band " + std::to_string(band) + " starts at global run " +
                             std::to_string(runs) + ", the manifest says " +
                             std::to_string(bands[band].first_run));
                    pf_check(runs % M1_BLOCK_RUNS == 0,
                             "band " + std::to_string(band) + " starts at global run " +
                             std::to_string(runs) + ", which is " +
                             std::to_string(runs % M1_BLOCK_RUNS) + " past the m1 block grid of " +
                             std::to_string(M1_BLOCK_RUNS) + " runs: its m1 blocks cannot concatenate");
                    save_carry(band);   // reports `prev` = the row before this one
                } else if (opened) {
                    close_run();
                }
                // The band whose m13 owns the samples taken from here on. It changes
                // AFTER the boundary row, so the run that ends there is still the
                // previous band's -- the band whose writer closed it.
                if (rank == lo) group = lo;
                if (opened) {
                    run = {c, 1, p, p}; top = h; interior = INF;
                } else {
                    ++run.len; run.t = p; interior = std::min(interior, h);
                }
                prev = p;
            }
            spend_run += now_s() - s;
        }
        pf_check(::close(fd) == 0, "close band rows " + rowFiles[band]);
    }
    close_run();
    pf_check(samples.row == n, "the prepass observed " + std::to_string(samples.row) +
             " rows, the corpus is n=" + std::to_string(n));
    pf_check(std::equal(freq.begin(),freq.end(),samples.cum),"prepass BWT histogram differs from the corpus");
    fprintf(stderr,"XSA_FINISH_CARRY_PREPASS bands=%zu rows=%llu runs=%llu carries=%zu "
                   "read=%.6f run=%.6f carry=%.6f wall=%.6f\n",
            bands.size(),(unsigned long long)samples.row,(unsigned long long)runs,
            bands.size()-1,spend_read,spend_run,spend_carry,now_s()-t_entry);
    return 0;
}

// ------------------------------------------------- summary-only carry prepass
// The row producer emitted one RangeSummary per range while it was already
// forwarding the rows.  This pass reads O(ranges) bytes, validates the range
// chain, accumulates the m13 cross-range repairs, and materializes exactly the
// GroupCarry the row-replay prepass would have written at each boundary.
static std::string carry_difference(const GroupCarry& a, const GroupCarry& b) {
#define RS_CMP(field) if (a.field != b.field) return std::string(#field) + ": " + std::to_string(a.field) + " != " + std::to_string(b.field)
    RS_CMP(n); RS_CMP(row_base); RS_CMP(run_base); RS_CMP(prev); RS_CMP(open); RS_CMP(c);
    RS_CMP(len); RS_CMP(h); RS_CMP(t); RS_CMP(top); RS_CMP(interior); RS_CMP(boundary_fresh);
    RS_CMP(first); RS_CMP(m); RS_CMP(p); RS_CMP(p_sa_last); RS_CMP(previous_interior);
    RS_CMP(idx_row);
#undef RS_CMP
    if (a.rr_len != b.rr_len) return "rr_len";
    if (a.rr_pos != b.rr_pos) return "rr_pos";
    if (a.rr_act != b.rr_act) return "rr_act";
    if (a.occ != b.occ) return "occ";
    if (a.cum != b.cum) return "cum";
    if (a.lastSample != b.lastSample) return "lastSample";
    if (a.lastSampleOcc != b.lastSampleOcc) return "lastSampleOcc";
    if (a.sample_group != b.sample_group) return "sample_group";
    if (a.fixes != b.fixes) return "fixes";
    return {};
}
static GroupCarry carry_from_summary(const rangesummary::Wire& w, const BandBoundary& next,
                                     uint64_t n, const std::vector<std::array<uint64_t,4>>& fixes) {
    GroupCarry g;
    g.n = n; g.row_base = next.first_row; g.run_base = next.first_run; g.prev = w.last_p;
    g.open = false; g.c = uint8_t(w.last_run_fields.code); g.len = g.h = g.t = 0;
    g.top = w.last_run_fields.top; g.interior = w.last_run_fields.interior;
    g.boundary_fresh = true;
    g.first = w.sweep.first != 0; g.m = w.sweep.m; g.p = w.sweep.p;
    g.p_sa_last = w.sweep.p_sa_last; g.previous_interior = w.sweep.previous_interior;
    for (unsigned c = 0; c < 256; ++c) {
        g.rr_len[c] = w.sweep.rr_len[c]; g.rr_pos[c] = w.sweep.rr_pos[c];
        g.rr_act[c] = w.sweep.rr_act[c] != 0;
    }
    g.idx_row = w.sample.idx_row;
    for (unsigned c = 0; c < 256; ++c) {
        g.occ[c] = w.sample.occ[c]; g.cum[c] = w.sample.cum[c];
        g.lastSample[c] = w.sample.lastSample[c]; g.lastSampleOcc[c] = w.sample.lastSampleOcc[c];
        g.sample_group[c] = w.sample.sample_group[c];
    }
    g.fixes = fixes;
    return g;
}
static int summary_prepass(const std::string& histogram, const std::string& manifest,
                           const std::vector<std::string>& summaryFiles,
                           const std::string& outDir, const std::string& checkDir) {
    const double t_entry = now_s();
    CorpusCodes codes(histogram);
    const std::vector<BandBoundary> bands = read_band_manifest(manifest);
    pf_check(bands.size() == summaryFiles.size(),
             "the manifest describes " + std::to_string(bands.size()) +
             " ranges but " + std::to_string(summaryFiles.size()) + " summaries were given");
    std::vector<std::array<uint64_t,4>> fixes;
    uint64_t covered = 0, runs = 0, bytes = 0, checked = 0;
    for (size_t k = 0; k < bands.size(); ++k) {
        const auto w = rangesummary::Wire::load(summaryFiles[k]);
        bytes += sizeof(w);
        const BandBoundary& b = bands[k];
        const std::string who = "summary " + std::to_string(k) + " (" + summaryFiles[k] + ")";
        pf_check(w.corpus_n == codes.n, who + " is for n=" + std::to_string(w.corpus_n) +
                 ", histogram is n=" + std::to_string(codes.n));
        pf_check(w.group == k && b.fresh, who + " disagrees with a fresh manifest range");
        pf_check(w.first_row == covered && b.first_row == covered,
                 who + " starts at row " + std::to_string(w.first_row) + ", expected " + std::to_string(covered));
        pf_check(w.first_run == runs && b.first_run == runs,
                 who + " starts at run " + std::to_string(w.first_run) + ", expected " + std::to_string(runs));
        pf_check(w.rows == b.rows, who + " has " + std::to_string(w.rows) +
                 " rows, manifest has " + std::to_string(b.rows));
        if (k + 1 < bands.size())
            pf_check(w.runs == bands[k + 1].first_run - b.first_run,
                     who + " run count does not reach the next manifest range");
        pf_check(w.sample.idx_row == covered + w.rows,
                 who + " sample row state does not reach its own END boundary");
        covered += w.rows; runs += w.runs;
        for (uint64_t j = 0; j < w.new_fixes; ++j) fixes.push_back(w.fixes[j]);
        if (k + 1 == bands.size()) break;
        const BandBoundary& next = bands[k + 1];
        GroupCarry g = carry_from_summary(w, next, codes.n, fixes);
        pf_check(g.row_base == covered && g.run_base == runs,
                 who + " carry does not meet the next range boundary");
        const std::string out = outDir + "/carry." + std::to_string(k + 1);
        g.save(out);
        if (!checkDir.empty()) {
            const std::string ref = checkDir + "/carry." + std::to_string(k + 1);
            const GroupCarry want = GroupCarry::load(ref);
            const std::string diff = carry_difference(g, want);
            pf_check(diff.empty(), "carry." + std::to_string(k + 1) +
                     " differs from row-replay prepass field " + diff);
            ++checked;
        }
        std::fprintf(stderr,
            "XSA_FINISH_SUMMARY_CARRY range=%zu next_row=%llu next_run=%llu fixes=%zu path=%s exact=%d\n",
            k, (unsigned long long)g.row_base, (unsigned long long)g.run_base,
            g.fixes.size(), out.c_str(), int(!checkDir.empty()));
    }
    pf_check(covered == codes.n, "summaries cover " + std::to_string(covered) +
             " rows, corpus is n=" + std::to_string(codes.n));
    std::fprintf(stderr,
        "XSA_FINISH_SUMMARY_PREPASS ranges=%zu carries=%zu bytes=%llu rows=%llu runs=%llu checked=%zu wall=%.6f\n",
        bands.size(), bands.size() - 1, (unsigned long long)bytes, (unsigned long long)covered,
        (unsigned long long)runs, checked, now_s() - t_entry);
    return 0;
}
} // namespace rowfinish

// WHY THIS WRITER IS NOT YET APPEND-THEN-TRUNCATE, named member by member. The
// emit checkpoint (xsa/runtime/pfp/rows.cpp, EmitProgress) certifies a position in
// the ordered row walk; to make that position a durable PREFIX of the product this
// writer would have to append as rows arrive, fsync at a range boundary, record
// `container_offset` + the prefix's sha256, and on reissue verify, ftruncate to the
// offset and continue. Nothing here needs a LATER PASS over the whole body: every
// member's content is accumulated DURING the one row walk. What blocks it is which
// accumulators are still alive in memory at that boundary:
//
//   m1 payload (Blocks::flush -> out.append)      appended as runs arrive; cheap
//   m1 block directory (Blocks::directory)        16 B per M1_BLOCK_RUNS runs,
//                                                 serialized once, in Blocks::finish
//   m5 witnesses (WitnessBitmap)                  volatile range-bucket scratch
//                                                 keyed by text position; the member
//                                                 is written after sweep.finish()
//   m11 samples (Blocks::sparse)                  8 B per run/2^pf_sa_stride, one
//                                                 in-memory vector, written at close
//   m12/m13 (Blocks::samples, StreamRunIndex)     a run-start row per 1024 runs and
//                                                 18 B per run/256 per symbol, all
//                                                 in-memory, written at close
//
// The m1 write state at a block boundary is empty enough to carry (the two BitsOut
// are closed, the buffer is <1 MiB, the directory is 16 B/block) and the sweep's and
// the run directories' SAMPLING state is already exactly a GroupCarry (above), which
// is what the band writers start from. The two blockers are the last three rows:
//
//   (1) m11/m12/m13 are the bulk of the side state -- at the 100 MB anchor m13 alone
//       is 30,095,856 B of a 91,598,584 B product, so at 100 GB they are tens of GB.
//       Making them resumable means appending them to durable scratch as the walk
//       proceeds, i.e. a SECOND COPY of those members while the attempt runs. That
//       is a cost decision (one copy vs a survivable emit), not a coding detail.
//   (2) m5 cannot be recovered from the committed container at all. Its witnesses
//       come from each run's LCP with the run before it (`top`/`interior` handed to
//       SweepImpl::advance), which the emit stage computes and only the row stream
//       carries -- so no decode of the m1 prefix can rebuild them. This is the one
//       member that genuinely needs the body's own input, not just its bytes.
//
// Until that is decided, this writer is single-attempt: the pipe hands it rows once
// and a break re-runs emit. Bands (K>=2) bound that to one band. Do not answer with
// a row spool: 12 B per row is 1.2 TB at 100 GB to duplicate a transient stream.
static int finish_row_stream(const char* histogram,const char* scratch,const char* output,
                             const rowfinish::RowRange& range = {},
                             const rowfinish::ContextHooks* ctx = nullptr, unsigned sa_stride = pf_sa_stride(), unsigned consumers=1) {
    using namespace rowfinish;
    const double t_entry=now_s();
    CorpusCodes codes(histogram);
    const auto& freq = codes.freq;
    const uint64_t n = codes.n;
    const bool chi_only = range.chi_only;
#ifdef ONE_EXPANSION_PROTOTYPE
    // W56: every range-native chi-only writer child runs the one-expansion path
    // unconditionally (the helper sets ONE_EXPANSION_RANGE_ID as its range
    // identity; there is no operator opt-in gate).
    const bool oe_proto = chi_only && std::getenv("ONE_EXPANSION_RANGE_ID") != nullptr;
#else
    const bool oe_proto = false;
#endif
    if (chi_only) {
        const char* fw = std::getenv("XSA_PFP_FRAGMENT_WRITER");
        pf_check(fw && *fw == '1', "--chi-only is private to the range-native helper writer child");
        pf_check(output && !*output, "--chi-only writes no container: pass an empty output path");
    } else {
        pf_check(output && *output, "row writer container output path is required");
    }
    // ---- the row range and the carried state a continued group starts from
    const uint64_t from=range.from, to=range.to?range.to:n;
    // A fragment-mode child always carries its own chi fragment and carry-out,
    // even when its range is the whole corpus (one-range builds): that is a
    // group writer whose m20/m15 trailer is assembled from the context tail.
    const bool group = from || to != n || !range.carry_out.empty() || !range.chi_fragment.empty();
#ifdef ONE_EXPANSION_PROTOTYPE
    if (oe_proto) {
        pf_check(chi_only && group && !ctx && consumers == 1,
                 "one-expansion writer requires a private chi-only group writer");
        pf_check(!range.chi_fragment.empty(),
                 "one-expansion writer requires --chi-fragment");
    }
#endif
    pf_check(from<to && to<=n,
             "row range " + std::to_string(from) + ":" + std::to_string(to) +
             " is not a non-empty range inside 0:" + std::to_string(n));
    GroupCarry carry; bool carried=false;
    if (!range.carry_in.empty()) {
        carry=GroupCarry::load(range.carry_in);carried=true;
        pf_check(carry.n==n, "row-range carry " + range.carry_in + " is for corpus n=" +
                             std::to_string(carry.n) + ", this corpus is n=" + std::to_string(n));
        pf_check(carry.row_base==from, "row-range carry " + range.carry_in + " starts at row " +
                                       std::to_string(carry.row_base) + ", this group starts at row " +
                                       std::to_string(from));
#ifndef XSA_LAB_SKIP_GROUP_GRID_CHECKS
        { const char* fw = std::getenv("XSA_PFP_FRAGMENT_WRITER");
          if (!chi_only && !(fw && *fw == '1'))
            pf_check(carry.run_base%M1_BLOCK_RUNS==0,
                 "row-range carry continues at global run " + std::to_string(carry.run_base) +
                 ", which is " + std::to_string(carry.run_base%M1_BLOCK_RUNS) + " past the m1 block grid of " +
                 std::to_string(M1_BLOCK_RUNS) + " runs: group it at a run index divisible by " +
                 std::to_string(M1_BLOCK_RUNS) + " or its m1 blocks cannot concatenate");
        }
#endif
        // The carried open run ends at row from-1 by construction (the writer
        // produced it after its last row); its tail is a TEXT position, so only
        // its presence and its ends are checkable here. What continues it is
        // checked against the first row below.
        pf_check(carry.open == (carry.len != 0),
                 "row-range carry " + range.carry_in + " declares open=" + std::to_string(int(carry.open)) +
                 " with a run of " + std::to_string(carry.len) + " rows");
        pf_check(!carry.open || (carry.h < n && carry.t < n),
                 "row-range carry leaves an open run at positions " + std::to_string(carry.h) + ".." +
                 std::to_string(carry.t) + ", outside the corpus n=" + std::to_string(n));
#ifdef XSA_BUILD_REPAIR_LEDGER
        if (carry.ledger_compact) {
            pf_check(chi_only,
                     "compact repair-ledger carry ROWLEDG1 omits historical m13 repairs and cannot be used by the full row writer");
            pf_check(repair_ledger_mode() == RepairLedgerMode::Compact,
                     "compact repair-ledger carry ROWLEDG1 requires PFP_REPAIR_LEDGER=compact in the chi-only writer");
        }
        if (chi_only && repair_ledger_mode() == RepairLedgerMode::Compact && !carry.ledger_compact)
            pf_check(false, "PFP_REPAIR_LEDGER=compact requires a compact repair-ledger carry-in, got ROWGRP01 v2");
#endif
    }
    if (group) {
        pf_check(!range.carry_in.empty() || from==0, "a group that does not start at row 0 needs --carry-in");
        pf_check(!carried || !carry.boundary_fresh || !carry.open,
                 "row-range carry " + range.carry_in + " claims a run boundary AND an open run");
        pf_check(!range.chi_fragment.empty(), "a group writes its own witness fragment: pass --chi-fragment PATH");
        pf_check(!range.carry_out.empty(), "a group run reports its continuation state: pass --carry-out PATH");
    }
    if (chi_only) {
        pf_check(group, "--chi-only writes a fragment/carry group");
        pf_check(consumers == 1, "--chi-only writer has one consumer");
        pf_check(!ctx, "--chi-only writer has no fused context");
        std::fprintf(stderr, "XSA_FINISH_WRITER_MODE mode=chi-only container=0 m1=0 m11=0 m12=0 m13=0 chi=1\n");
    }
    std::unique_ptr<ContainerOut> out;
    if (!chi_only) { out = std::make_unique<ContainerOut>(output,10,true); out->hashDiagnostics=false; }
    std::unique_ptr<Blocks> blocks;
    if (chi_only) blocks = std::make_unique<Blocks>(freq,sa_stride);
    else blocks = std::make_unique<Blocks>(*out,freq,sa_stride);
    std::unique_ptr<RunEncoders> enc;
    if (consumers>1) enc=std::make_unique<RunEncoders>(consumers,*blocks,*ctx);
    blocks->restore(carry,from);   // the default carry is a cold writer
    std::optional<WitnessBitmap> bitmap;
    // A group owns its fragment: an append-only array of the text positions IT
    // selected. Nothing is placed, scanned or encoded here -- the union is
    // --assemble's, over every band's fragment.
    Frame first_frame{};
    chi_witness::Reservation decision{};
    if (!range.witness_budget_file.empty()) {
        pf_check(!group,"a witness reservation needs a single row stream");
        // Receipt of a row orders this read after the producer's final arena
        // admission. The reservation is not resume state or part of the ABI.
        pf_read_full(0,&first_frame,sizeof(first_frame),"first ordered row");
        const int fd=::open(range.witness_budget_file.c_str(),O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
        pf_check(fd>=0,"open witness reservation");
        pf_read_full(fd,&decision,sizeof(decision),"witness reservation");
        pf_check(!::close(fd) && decision.buckets<=1 && (!decision.bytes || decision.bytes==chi_witness::reservation(n,decision.buckets)),"invalid witness reservation");
    }
    if (group) bitmap.emplace(n,range.chi_fragment,WitnessBitmap::SPARSE_FILE);
    else {
        bool buckets=range.witness_budget_file.empty() ? chi_witness::select(n,0,0) : decision.buckets;
        bitmap.emplace(n,scratch,true,decision.bytes,buckets ? WitnessBitmap::OWN_FILE : WitnessBitmap::IMMEDIATE_BITMAP);
    }
    SweepImpl<WitnessBatch> sweep(n,WitnessBatch{&*bitmap,-1},!range.mapped_rows);
    if (carried) {
        sweep.m=carry.m; sweep.p=carry.p; sweep.p_sa_last=carry.p_sa_last;
        sweep.previous_interior=carry.previous_interior; sweep.first=carry.first;
        for (unsigned cc=0;cc<256;++cc) {
            sweep.rr_len[cc]=carry.rr_len[cc]; sweep.rr_pos[cc]=carry.rr_pos[cc]; sweep.rr_act[cc]=carry.rr_act[cc]!=0;
        }
        // The heap is a function of rr_len alone: the fired set is everything
        // above the threshold and its witnesses are emitted in ascending order.
        sweep.heapInit();
    }
#ifdef ONE_EXPANSION_PROTOTYPE
    std::unique_ptr<chi_transducer::Transducer::Builder> oe_builder;
    std::unique_ptr<SweepImpl<ChiNullSink>> oe_ref;
    uint64_t oe_events = 0;
    if (oe_proto) {
        oe_builder = std::make_unique<chi_transducer::Transducer::Builder>(n, true);
        oe_ref = std::make_unique<SweepImpl<ChiNullSink>>(n);
        if (carried) {
            oe_ref->m=carry.m; oe_ref->p=carry.p; oe_ref->p_sa_last=carry.p_sa_last;
            oe_ref->previous_interior=carry.previous_interior; oe_ref->first=carry.first;
            for (unsigned cc=0;cc<256;++cc) {
                oe_ref->rr_len[cc]=carry.rr_len[cc]; oe_ref->rr_pos[cc]=carry.rr_pos[cc];
                oe_ref->rr_act[cc]=carry.rr_act[cc]!=0;
            }
            oe_ref->heapInit();
        }
    }
    auto oe_ref_state = [&]() {
        chi_transducer::State s;
        for (unsigned cc=0;cc<256;++cc) {
            s.rr_len[cc]=oe_ref->rr_len[cc]; s.rr_pos[cc]=oe_ref->rr_pos[cc];
            s.rr_act[cc]=oe_ref->rr_act[cc]?1:0;
        }
        s.m=oe_ref->m; s.p=oe_ref->p; s.p_sa_last=oe_ref->p_sa_last;
        s.previous_interior=oe_ref->previous_interior; s.first=oe_ref->first?1:0;
        return s;
    };
#endif
#ifdef CHI_TRANSDUCER_SHADOW
    const bool chi_shadow = [] {
        const char* e = std::getenv("CHI_TRANSDUCER_SHADOW");
        return e && *e == '1';
    }();
    chi_transducer::Transducer::Builder chi_builder(n, true);
    std::vector<uint64_t> chi_ordinary, chi_ref_out;
    using ChiRefSink = std::function<void(uint64_t)>;
    std::unique_ptr<SweepImpl<ChiRefSink>> chi_ref;
    chi_transducer::State chi_incoming;
    uint64_t chi_events = 0;
    if (chi_shadow) {
        if (carried) {
            for (unsigned cc=0;cc<256;++cc) {
                chi_incoming.rr_len[cc]=carry.rr_len[cc];
                chi_incoming.rr_pos[cc]=carry.rr_pos[cc];
                chi_incoming.rr_act[cc]=carry.rr_act[cc]!=0;
            }
            chi_incoming.m=carry.m; chi_incoming.p=carry.p;
            chi_incoming.p_sa_last=carry.p_sa_last;
            chi_incoming.previous_interior=carry.previous_interior;
            chi_incoming.first=carry.first;
        }
        chi_ref=std::make_unique<SweepImpl<ChiRefSink>>(n,[&](uint64_t v){chi_ref_out.push_back(v);},false);
        if (carried) {
            chi_ref->m=carry.m; chi_ref->p=carry.p; chi_ref->p_sa_last=carry.p_sa_last;
            chi_ref->previous_interior=carry.previous_interior; chi_ref->first=carry.first;
            for (unsigned cc=0;cc<256;++cc) {
                chi_ref->rr_len[cc]=carry.rr_len[cc]; chi_ref->rr_pos[cc]=carry.rr_pos[cc];
                chi_ref->rr_act[cc]=carry.rr_act[cc]!=0;
            }
            chi_ref->heapInit();
        }
    }
#endif
    RunScanner scan(n-1);
    auto& run=scan.run;
    auto& top=scan.top; auto& interior=scan.interior; auto& prev=scan.prev;
    if (carried) {
        prev=carry.prev;
        if (carry.open) { run={carry.c,carry.len,carry.h,carry.t}; top=carry.top; interior=carry.interior; }
    }
    std::unique_ptr<PendingWitnessProbe> pending_probe;
    const char* probe=std::getenv("XSA_FINISH_PENDING_PROBE");
    if (probe && !std::strcmp(probe,"1")) {
        pf_check(!group && !carried,"pending witness measurement needs the whole row stream");
        pending_probe=std::make_unique<PendingWitnessProbe>();
    }
    double spend_add=0,spend_sweep=0;
    auto close_run=[&]{if(run.len){
#ifdef ONE_EXPANSION_PROTOTYPE
        if (oe_proto) {
            blocks->add(run);
            chi_transducer::Event ev{uint8_t(run.c), run.h, run.t, top, interior};
            oe_builder->push(ev, [&](uint64_t v) { bitmap->add(v); });
            oe_ref->advance(run, top, interior);
            ++oe_events;
            return;
        }
#endif
#ifdef CHI_TRANSDUCER_SHADOW
        if (chi_shadow) {
            chi_transducer::Event ev{uint8_t(run.c), run.h, run.t, top, interior};
            chi_builder.push(ev, [&](uint64_t v) { chi_ordinary.push_back(v); });
            chi_ref->advance(run, top, interior);
            ++chi_events;
        }
#endif
        if (enc) {
            blocks->observe(run); sweep.advance(run,top,interior); enc->closed(run,top,interior);
            if (pending_probe) pending_probe->observe(sweep,run,blocks->samples.row-run.len);
            return;
        }
        if (range.mapped_rows) { blocks->add(run); sweep.advance(run,top,interior); return; }
        double s=now_s();blocks->add(run);double m=now_s();sweep.advance(run,top,interior);
        if (pending_probe) pending_probe->observe(sweep,run,blocks->samples.row-run.len);
        spend_add+=m-s;spend_sweep+=now_s()-m;
    }};
    double t_begin=now_s(),spend_read=0,spend_row=0;
    std::vector<Frame> packet(range.mapped_rows ? 0 : 131072);   // 1.5 MiB per read: fewer syscalls, deeper readahead
    // Rows that ARRIVED. The single-stream arm is told its count (`--rows 0:n` is the
    // whole corpus) and reads exactly to `to`; a BAND's rows end at EOF, because the
    // cut that ends a band happens after the band's writer is spawned, so its count is
    // not a spawn-time fact. The count the fold published is compared with `arrived`
    // AFTER the stream closes either way.
    uint64_t arrived=0;
    auto row=[&](const Frame& f,uint64_t rank) {
        scan.push(f,rank,codes,[&](const NRun&,uint64_t,uint64_t){close_run();});
        // The carried run ends at row from-1: this row either continues it
        // (the boundary falls inside a run) or closes it and opens a new one
        // (the boundary falls between runs). Nothing else continues the
        // stream, so the first inherited run always ends between these rows.
        if (carried && rank==from && carry.open)
            pf_check(run.c==carry.c ? (run.len==carry.len+1 && run.t==prev) : run.len==1,
                     "row " + std::to_string(rank) + " neither continues the carried run (code " +
                     std::to_string(int(carry.c)) + ", " + std::to_string(carry.len) +
                     " rows) nor opens a new one (code " + std::to_string(int(run.c)) + ", " +
                     std::to_string(run.len) + " rows)");
        // A producer cuts on a byte change, so the group before this one
        // closed its own last run and this row must open a different one.
        if (carried && rank==from && carry.boundary_fresh)
            pf_check(run.len==1 && run.c!=carry.c,
                     "row " + std::to_string(rank) + " does not open a fresh run: the group carry "
                     "declares a run boundary after code " + std::to_string(int(carry.c)) +
                     " but this row's code is " + std::to_string(int(run.c)) + " (" +
                     std::to_string(run.len) + " rows in the open run)");
        if (enc) enc->row(f);
        ++arrived;
    };
    if (!group) {
        if (!range.witness_budget_file.empty()) {
            row(first_frame,0);
            if(ctx && !enc) ctx->rows(ctx->state,0,&first_frame,1);
        }
        for(uint64_t rank=from+arrived;rank<to;) {
            size_t take=std::min<uint64_t>(packet.size(),to-rank);double s=now_s();
            pf_read_full(0,packet.data(),take*sizeof(Frame),"ordered rows");
            spend_read+=now_s()-s;s=now_s();
            for(size_t j=0;j<take;++j,++rank) row(packet[j],rank);
            spend_row+=now_s()-s;
            if(ctx && !enc) ctx->rows(ctx->state,rank-take,packet.data(),take);
        }
    } else if (range.mapped_rows) {
        const double s=now_s();
        for (uint64_t i=0; i<to-from; ++i) row(range.mapped_rows[i],from+i);
        spend_row=now_s()-s;
    } else {
        // THE BAND ARM IS EOF-TERMINATED. Read whole rows until end of file, then hold
        // the arrived count against the fold's. Trailing bytes that are not whole rows,
        // or whole rows past the fold's count, still refuse: the input must end exactly
        // where the rows end, and nothing after them is tolerated.
        size_t fill=0;   // bytes of a partial row at the tail of `packet`
        for(;;) {
            double s=now_s();
            ssize_t z;
            do { z=::read(STDIN_FILENO,reinterpret_cast<char*>(packet.data())+fill,
                          packet.size()*sizeof(Frame)-fill); } while (z<0 && errno==EINTR);
            spend_read+=now_s()-s;s=now_s();
            pf_check(z>=0,std::string("read band rows: ")+std::strerror(errno));
            const size_t whole=(fill+size_t(z))/sizeof(Frame);
            for(size_t j=0;j<whole;++j) row(packet[j],from+arrived);
            fill=(fill+size_t(z))-whole*sizeof(Frame);
            if(fill) std::memmove(packet.data(),reinterpret_cast<char*>(packet.data())+whole*sizeof(Frame),fill);
            spend_row+=now_s()-s;
            if(!z) break;
        }
        pf_check(!fill,"a band's row stream ended inside a row (" + std::to_string(fill) + " trailing bytes)");
        pf_check(arrived==to-from,
                 "band rows " + std::to_string(from) + ":" + std::to_string(to) + ": the fold's cut says " +
                 std::to_string(to-from) + " rows, " + std::to_string(arrived) +
                 " arrived before end of file");
    }
    // A group that does not end the stream ends ON the m1 block grid: the runs it
    // closes are a whole number of blocks, so they concatenate. Whether the run
    // containing row `to` starts there is the producer's cut, and the manifest says
    // it: a FRESH boundary closes this group's last run here, exactly as row `to`
    // would have, and a CONTINUED one leaves that run open for the next group,
    // which then emits it whole with the length, top and interior of both halves.
    double sweep_finish_s=0;
    bool boundary_fresh=range.end_fresh;
    unsigned boundary_code=0;
    if (to==n) {
        close_run();double sweep_s=now_s();
        if (!oe_proto) sweep.finish();
        if (enc) enc->finish();
        blocks->finish(true,enc!=nullptr);
        if (pending_probe) pending_probe->report(n);
        sweep_finish_s=now_s()-sweep_s;
    } else if (boundary_fresh) {
        close_run();boundary_code=run.c;run={};
        blocks->finish(false);
    } else {
        pf_check(run.len!=0,"a continued row-range boundary needs an open run at row " +
                            std::to_string(to-1) + ", this group has none");
#ifndef XSA_LAB_SKIP_GROUP_GRID_CHECKS
        { const char* fw = std::getenv("XSA_PFP_FRAGMENT_WRITER");
          if (!chi_only && !(fw && *fw == '1'))
            pf_check((blocks->run_base+blocks->runs)%M1_BLOCK_RUNS==0,
                 "a continued row-range boundary at row " + std::to_string(to) + " hands the next group global run " +
                 std::to_string(blocks->run_base+blocks->runs) + ", which is " +
                 std::to_string((blocks->run_base+blocks->runs)%M1_BLOCK_RUNS) + " past the m1 block grid of " +
                 std::to_string(M1_BLOCK_RUNS) + " runs: its m1 blocks cannot concatenate");
        }
#endif
        blocks->finish(false);   // the open run is the next group's to close
    }
    if (to==n) pf_check(std::equal(freq.begin(),freq.end(),blocks->samples.cum),"BWT histogram differs from corpus");
#ifdef CHI_TRANSDUCER_SHADOW
    if (chi_shadow) {
        auto sum = chi_builder.finish();
        chi_transducer::Transducer chi_tr(n, true);
        auto res = chi_tr.resolve(sum, chi_incoming);
        const size_t ordinary_n = chi_ordinary.size();
        std::vector<uint64_t> got = std::move(chi_ordinary);
        got.insert(got.end(), res.deferred.begin(), res.deferred.end());
        chi_transducer::State got_state = res.out;
        const bool finished = (to == n);
        if (finished) {
            auto extra = chi_transducer::finish_clamp(got_state, n, true);
            got.insert(got.end(), extra.begin(), extra.end());
            chi_ref->finish();
        }
        std::sort(got.begin(), got.end());
        std::sort(chi_ref_out.begin(), chi_ref_out.end());
        const bool emit_ok = (got == chi_ref_out);
        auto state_of = [](auto& src) {
            chi_transducer::State st;
            for (unsigned cc=0;cc<256;++cc) {
                st.rr_len[cc]=src.rr_len[cc]; st.rr_pos[cc]=src.rr_pos[cc];
                st.rr_act[cc]=src.rr_act[cc]?1:0;
            }
            st.m=src.m; st.p=src.p; st.p_sa_last=src.p_sa_last;
            st.previous_interior=src.previous_interior; st.first=src.first?1:0;
            return st;
        };
        const bool state_ok = chi_transducer::same_state(got_state, state_of(sweep));
        const bool ref_state_ok = chi_transducer::same_state(got_state, state_of(*chi_ref));
        std::fprintf(stderr,
            "CHI_TRANSDUCER_SHADOW range_from=%llu range_to=%llu rows=%llu events=%llu "
            "carried=%d finished=%d ordinary=%zu deferred=%zu total=%zu ref=%zu "
            "emit_ok=%d state_ok=%d ref_state_ok=%d summary_bytes=%zu summary_words=%zu "
            "deferred_columns=%llu\n",
            (unsigned long long)from, (unsigned long long)to,
            (unsigned long long)(to - from), (unsigned long long)chi_events,
            int(carried), int(finished), ordinary_n, res.deferred.size(), got.size(),
            chi_ref_out.size(), int(emit_ok), int(state_ok), int(ref_state_ok),
            sizeof(chi_transducer::Summary), sum.words(),
            (unsigned long long)res.deferred_columns);
        pf_check(emit_ok && state_ok && ref_state_ok,
                 "chi transducer shadow mismatch");
    }
#endif
    if (to==n) pf_check(std::equal(freq.begin(),freq.end(),blocks->samples.cum),"BWT histogram differs from corpus");
    else for(unsigned c=0;c<256;++c)
        pf_check(blocks->samples.cum[c]<=freq[c],"group run histogram overruns the corpus histogram");
    // The run directories count the rows of the runs they CLOSED, so a group that
    // leaves its last run open to the next group counts one run short of its range.
    // m12/m13 record the range's END row (`to`), which is the row the next group
    // starts at; the carry reports what the directories counted.
    const uint64_t dir_row=blocks->samples.row;
    blocks->samples.row=to;
    double s=now_s();
    // A group's m5 is not its own: --assemble sorts the fragment union
    // and encodes it there. EVERY group closes its fragment here, not
    // only the one that ends the stream -- a group's positions are its own bytes
    // and the last of them are still in the writer's buffer.
    if (group) bitmap->flushFragment();
#ifdef ONE_EXPANSION_PROTOTYPE
    if (oe_proto) {
        const chi_transducer::Summary sum = oe_builder->finish();
        const chi_transducer::State ref = oe_ref_state();
        uint64_t range_id = 0;
        if (const char* e = std::getenv("ONE_EXPANSION_RANGE_ID")) {
            char* end = nullptr; range_id = std::strtoull(e, &end, 10);
            pf_check(e && *e && end && *end == '\0', "ONE_EXPANSION_RANGE_ID is not decimal");
        }
        const std::vector<uint8_t> cap = one_expansion::serialize_capsule(
            range_id, from, to, n, oe_events, bitmap->totalValues, oe_ref->chi,
            sum, ref);
        pf_write_full(STDOUT_FILENO, cap.data(), cap.size(), "one-expansion capsule");
    }
#endif
    if (!chi_only && to==n && !group) write_chi(*out,*bitmap,n,sweep.chi);
    const double chi_s=now_s()-s;s=now_s();
    const uint64_t global_runs=blocks->run_base+blocks->runs;
    if (!chi_only) {
        out->begin(4,4,0);out->num(0x434e4158,4);out->num(0);
        out->begin(7,7,256);out->write(codes.map,sizeof(codes.map));out->begin(10,110,blocks->runs);
        out->begin(11,111,blocks->sparse.size());out->num(sa_stride);out->num(blocks->sparse.size());out->write(blocks->sparse.data(),8*blocks->sparse.size());
        fprintf(stderr,"XSA_FINISH_M11 stride=%u every=%llu samples=%zu runs=%llu source=configured\n",
                sa_stride,1ULL<<sa_stride,blocks->sparse.size(),(unsigned long long)blocks->runs);
        blocks->samples.write(*out,blocks->runs);
    }
    if (group) {
        // A group consumes rows only: the m20/m15 trailer is the context
        // worker's and a group has no trailer of its own yet.
        if (!range.mapped_rows) { char extra;pf_check(::read(0,&extra,1)==0,"a group's rows must end the input"); }
    } else if (ctx) {
        char extra; pf_check(::read(0,&extra,1)==0,"extra ordered rows before fused context trailer");
        ContextTrailer t{};
        ctx->finish(ctx->state,&t);
        pf_check(t.docs && t.docs<n && t.m20 && t.m15,"invalid fused context trailer");
        if (!chi_only) {
            out->begin(20,20,n-1); out->write(t.m20,t.m20_size);
            out->begin(15,15,t.docs); out->write(t.m15,t.m15_size);
        }
    } else {
        // The context worker sends these only after EXACT EOF on the sorter's pipe.
        if (!chi_only) {
            member(*out,20,n-1,word());uint64_t docs=word();pf_check(docs && docs<n,"document count");member(*out,15,docs,word());
        }
        char extra;pf_check(::read(0,&extra,1)==0,"extra bytes after document metadata");
    }
    if (!chi_only) {
        out->writeVersion=10;
        out->finish(n,1,global_runs,(to==n?1ull:0ull)|8|16|PF_FLAG_M1_BLOCKED|256|512);
    }
    if (!range.carry_out.empty()) {
        GroupCarry next;
        next.n=n;next.row_base=to;next.run_base=global_runs;next.prev=prev;
        next.open=run.len!=0;next.c=boundary_fresh?uint8_t(boundary_code):run.c;
        next.len=run.len;next.h=run.h;next.t=run.t;
        next.top=top;next.interior=interior;next.boundary_fresh=boundary_fresh;
        next.first=sweep.first;next.m=sweep.m;next.p=sweep.p;next.p_sa_last=sweep.p_sa_last;
        next.previous_interior=sweep.previous_interior;
        for (unsigned cc=0;cc<256;++cc) {
            next.rr_len[cc]=sweep.rr_len[cc];next.rr_pos[cc]=sweep.rr_pos[cc];next.rr_act[cc]=sweep.rr_act[cc]?1:0;
        }
#ifdef ONE_EXPANSION_PROTOTYPE
        if (oe_proto) {
            chi_transducer::State out_state = oe_ref_state();
            if (to == n) chi_transducer::finish_clamp(out_state, n, true);
            next.first=out_state.first; next.m=out_state.m; next.p=out_state.p;
            next.p_sa_last=out_state.p_sa_last;
            next.previous_interior=out_state.previous_interior;
            for (unsigned cc=0;cc<256;++cc) {
                next.rr_len[cc]=out_state.rr_len[cc];
                next.rr_pos[cc]=out_state.rr_pos[cc];
                next.rr_act[cc]=out_state.rr_act[cc]?1:0;
            }
        }
#endif
        next.idx_row=dir_row;
        for(unsigned cc=0;cc<256;++cc) {
            next.occ[cc]=blocks->samples.occ[cc];next.cum[cc]=blocks->samples.cum[cc];
            next.lastSample[cc]=blocks->samples.lastSample[cc];next.lastSampleOcc[cc]=blocks->samples.lastSampleOcc[cc];
            next.sample_group[cc]=blocks->sample_group[cc];
        }
#ifdef XSA_BUILD_REPAIR_LEDGER
        if (chi_only && repair_ledger_mode() == RepairLedgerMode::Compact) {
            pf_check(!carried || carry.ledger_compact,
                     "PFP_REPAIR_LEDGER=compact requires a compact repair-ledger carry-in, got ROWGRP01 v2");
            const uint64_t base_count = carried ? carry.repair_prefix_count : 0;
            const uint64_t base_digest = carried ? carry.repair_prefix_digest : REPAIR_LEDGER_FNV_OFFSET;
            next.fixes = blocks->fixes;
            next.ledger_compact = true;
            next.repair_prefix_pending = false;
            next.repair_prefix_offset = base_count;
            next.repair_prefix_count = repair_ledger_checked_prefix_count(
                base_count, next.fixes.size(),
                repair_ledger_policy_for_mode(RepairLedgerMode::Compact));
            next.repair_prefix_digest = RepairLedger::extend_digest(base_digest, next.fixes);
        } else
#endif
        next.fixes=blocks->fixes;
        next.save(range.carry_out);
        fprintf(stderr,"XSA_FINISH_ROW_CARRY out=%s next_row=%llu row_base=%llu run_base=%llu open_run=%llu "
                       "open_code=%u boundary_fresh=%u runs=%llu m13_fixes=%zu\n",
                range.carry_out.c_str(),(unsigned long long)to,(unsigned long long)from,
                (unsigned long long)global_runs,(unsigned long long)run.len,
                unsigned(next.c),unsigned(boundary_fresh),(unsigned long long)blocks->runs,
                blocks->fixes.size());
    }
    if (group)
        fprintf(stderr,"XSA_FINISH_ROWS from=%llu to=%llu carried=%d run_base=%llu runs=%llu open_run=%llu\n",
                (unsigned long long)from,(unsigned long long)to,int(carried),
                (unsigned long long)blocks->run_base,(unsigned long long)blocks->runs,(unsigned long long)run.len);
    // The parallel arm times packets, not individual runs; add/sweep=0 would
    // incorrectly report that the scanner had done neither operation.
    if (enc) {
        fprintf(stderr,"XSA_FINISH_TIME total=%.6f pre=%.6f read=%.6f scan_dispatch=%.6f"
                " drain_finish=%.6f chi=%.6f tail=%.6f runs=%" PRIu64 " rows_n=%" PRIu64 "\n",
                now_s()-t_entry,t_begin-t_entry,spend_read,spend_row,sweep_finish_s,chi_s,now_s()-s,blocks->runs,n);
    } else if (range.mapped_rows) {
        fprintf(stderr,"XSA_RANGE_WRITER from=%" PRIu64 " to=%" PRIu64 " runs=%" PRIu64
                " scan=%.6f total=%.6f\n",from,to,blocks->runs,spend_row,now_s()-t_entry);
    } else {
        fprintf(stderr,"XSA_FINISH_TIME total=%.6f pre=%.6f read=%.6f rows=%.6f add=%.6f sweep=%.6f"
            " sweep_finish=%.6f chi=%.6f tail=%.6f runs=%llu rows_n=%llu\n",
            now_s()-t_entry,t_begin-t_entry,spend_read,spend_row,spend_add,spend_sweep,sweep_finish_s,chi_s,
            now_s()-s,(unsigned long long)blocks->runs,(unsigned long long)n);
    }
    return 0;
}

#ifdef XSA_ROW_LIBRARY
extern "C" int xsa_finish_context(const char* hist,const char* scratch,const char* output,
                                  const char* budget,unsigned stride,unsigned consumers,const rowfinish::ContextHooks* ctx) {
    try {
        pf_check(stride>=PF_SA_STRIDE_MIN && stride<=PF_SA_STRIDE_MAX,"invalid fused m11 stride");
        rowfinish::RowRange range; range.witness_budget_file=budget;
        return finish_row_stream(hist,scratch,output,range,ctx,stride,consumers);
    } catch(const std::exception& e) {
        fprintf(stderr,"FATAL stream-finish: %s\n",e.what()); return 1;
    }
}
#endif
