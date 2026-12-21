// Private boundary-fragment lab.  Not a product entry point.
#define M1_BLOCK_RUNS XSA_FINISH_M1_BLOCK_RUNS
#define main xsa_finish_embedded_main
#include "../bit6/xsa_finish.cpp"
#undef main
#undef M1_BLOCK_RUNS
#define RANGE_NATIVE_NO_MAIN
#include "range_native.cpp"
#undef RANGE_NATIVE_NO_MAIN

#include "rolling/wires_run_overlap.hpp"

#ifdef ONE_EXPANSION_PROTOTYPE
#include "../bit6/one_expansion_capsule.hpp"
#include "../bit6/one_expansion_grid.hpp"
#endif

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <condition_variable>
#include <csignal>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <set>
#include <sstream>
#include <mutex>
#include <stdexcept>
#include <sys/resource.h>
#include <sys/wait.h>
#include <thread>
#include <spawn.h>
extern char **environ;

namespace bf {
using u64 = uint64_t; using u32 = uint32_t; using u8 = uint8_t;
using rowfinish::Blocks;
using rowfinish::CorpusCodes;
using rowfinish::GroupCarry;
using rowfinish::RepairLedger;
using rowfinish::RepairLedgerMode;
using rowfinish::RepairLedgerPolicy;
using rowfinish::RepairPrefix;
using rowfinish::repair_ledger_mode;
using rowfinish::repair_ledger_mode_name;
using rowfinish::repair_ledger_policy_for_mode;
using rowfinish::repair_ledger_policy_prefix_cap;
using rowfinish::repair_ledger_policy_tag;
static constexpr u64 BLOCK_RUNS = XSA_FINISH_M1_BLOCK_RUNS;
static constexpr u64 INF = rangesummary::INF64;

static inline void check(bool ok, const char* msg) { if (!ok) throw std::runtime_error(msg); }
static void check(bool ok, const std::string& msg) { if (!ok) throw std::runtime_error(msg); }
static std::string num(u64 v) { return std::to_string(v); }

static std::vector<u8> read_file(const std::string& path) {
    int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC);
    check(fd >= 0, "open " + path + ": " + std::strerror(errno));
    struct stat st {};
    check(::fstat(fd, &st) == 0 && st.st_size >= 0, "stat " + path);
    std::vector<u8> b(size_t(st.st_size));
    size_t at = 0;
    while (at < b.size()) {
        ssize_t z = ::read(fd, b.data() + at, b.size() - at);
        check(z > 0 || (z < 0 && errno == EINTR), "read " + path);
        if (z > 0) at += size_t(z);
    }
    check(::close(fd) == 0, "close " + path);
    return b;
}
static void write_file(const std::string& path, const void* data, size_t n) {
    std::string tmp = path + ".tmp";
    int fd = ::open(tmp.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    check(fd >= 0, "create " + tmp);
    const u8* p = static_cast<const u8*>(data); size_t at = 0;
    while (at < n) {
        ssize_t z = ::write(fd, p + at, n - at);
        check(z > 0 || (z < 0 && errno == EINTR), "write " + tmp);
        if (z > 0) at += size_t(z);
    }
    check(::fsync(fd) == 0 && ::close(fd) == 0, "fsync " + tmp);
    check(::rename(tmp.c_str(), path.c_str()) == 0, "publish " + path);
}
static bool same_file(const std::string& a, const std::string& b) {
    std::vector<u8> x = read_file(a), y = read_file(b);
    return x.size() == y.size() && std::memcmp(x.data(), y.data(), x.size()) == 0;
}
static u64 fnv(const void* data, size_t n, u64 h = 1469598103934665603ULL) {
    const u8* p = static_cast<const u8*>(data);
    for (size_t i = 0; i < n; ++i) { h ^= p[i]; h *= 1099511628211ULL; }
    return h;
}

static constexpr char FRAG_MAGIC[8] = {'X','S','B','F','R','G','0','1'};
// v3 stores the m11 tail, m12 run-start row and m13 directory entry in their
// final-member value forms (8 B/sample and 24 B/entry); the global run indices
// are reconstructed from the header's run_base/runs_closed and sa_stride.
static constexpr u64 FRAG_VERSION = 3;
#pragma pack(push,1)
struct FragHeader {
    char magic[8];
    u64 version;
    u64 sa_stride;
    u64 range_id, row_base, row_count, run_base, runs_closed;
    u64 first_run_row, row_at_start;
    u64 start_open_flag, start_open_code, start_open_len, start_open_tail, start_open_start_row;
    u64 start_open_h, start_open_top, start_open_interior;
    u64 open_flag, open_code, open_len, open_tail, open_start_row, open_h, open_top, open_interior;
    u64 block_count, m11_count, m12_count, m13_count;
    u64 header_bytes, payload_bytes, checksum;
    u64 code_runs[256];
};
struct BlockFragDisk {
    u64 block_index, first_run, run_count, heads_nbits, lengths_nbits, heads_bytes, lengths_bytes;
};
struct M11Disk { u64 run, tail; };
struct M12Disk { u64 run, row; };
// Final-format m13 entry baked into the fragment: (cum, run, stride).  The
// stride is patched when the next sample of the same code is appended; the
// last entry of a range leaves stride 0 for assembly to patch at the next
// same-code occurrence (or the final code run count).
struct M13FinalDisk { u64 cum, run, stride; };
// Per-fragment m13 staging directory: at most 256 per-code append streams,
// each carrying its count and global sample occurrence bounds.
struct M13StageDirDisk {
    u64 count[256];
    u64 first_occ[256];
    u64 last_occ[256];
};
#pragma pack(pop)
static_assert(sizeof(M13FinalDisk) == 24, "m13 final entry is 24 bytes");
static_assert(sizeof(M13StageDirDisk) == 3 * 256 * 8, "m13 staging directory layout");

struct BlockFrag {
    BlockFragDisk d{};
    std::vector<u8> heads, lengths;
};
struct Frag {
    FragHeader h{};
    std::vector<BlockFrag> blocks;
    std::vector<M11Disk> m11;
    std::vector<M12Disk> m12;
    std::array<std::vector<M13FinalDisk>,256> m13;
    std::array<u64,256> m13_first_occ{}, m13_last_occ{};
    // Test-only end state, not serialized.  It lets the oracle compare the
    // m12/m13-relevant carry and open-run state without a side channel.
    u64 end_idx_row = 0, end_h = 0, end_top = 0, end_interior = INF;
    std::array<u64,256> end_occ{}, end_cum{}, end_lastSample{}, end_lastSampleOcc{};

    u64 m13_total() const {
        u64 n = 0;
        for (const auto& v : m13) n += v.size();
        return n;
    }

    void write(const std::string& path) const {
        FragHeader h = this->h;
        h.header_bytes = sizeof(h);
        const u64 m13_entries = m13_total();
        check(h.m13_count == m13_entries, "fragment m13 count disagrees with staging");
        size_t payload = blocks.size() * sizeof(BlockFragDisk);
        for (const auto& b : blocks) payload += b.heads.size() + b.lengths.size();
        // m11/m12 are staged in final-member value form: 8-byte tails and 8-byte
        // run-start rows; their run grid is reconstructed from run_base/runs_closed.
        payload += m11.size() * 8 + m12.size() * 8 +
                   sizeof(M13StageDirDisk) + m13_entries * sizeof(M13FinalDisk);
        h.payload_bytes = payload;
        h.checksum = 0;
        std::vector<u8> out(sizeof(h) + payload);
        std::memcpy(out.data(), &h, sizeof(h));
        size_t at = sizeof(h);
        for (const auto& b : blocks) {
            std::memcpy(out.data() + at, &b.d, sizeof(b.d)); at += sizeof(b.d);
        }
        for (const auto& b : blocks) {
            std::memcpy(out.data() + at, b.heads.data(), b.heads.size()); at += b.heads.size();
            std::memcpy(out.data() + at, b.lengths.data(), b.lengths.size()); at += b.lengths.size();
        }
        for (const auto& v : m11) { std::memcpy(out.data() + at, &v.tail, 8); at += 8; }
        for (const auto& v : m12) { std::memcpy(out.data() + at, &v.row, 8); at += 8; }
        M13StageDirDisk dir{};
        for (unsigned c = 0; c < 256; ++c) {
            dir.count[c] = m13[c].size();
            dir.first_occ[c] = m13_first_occ[c];
            dir.last_occ[c] = m13_last_occ[c];
        }
        std::memcpy(out.data() + at, &dir, sizeof(dir)); at += sizeof(dir);
        for (unsigned c = 0; c < 256; ++c) {
            if (m13[c].empty()) continue;
            const size_t bytes = m13[c].size() * sizeof(M13FinalDisk);
            std::memcpy(out.data() + at, m13[c].data(), bytes); at += bytes;
        }
        check(at == out.size(), "fragment serializer length");
        h.checksum = fnv(out.data(), out.size());
        std::memcpy(out.data(), &h, sizeof(h));
        write_file(path, out.data(), out.size());
    }

    static Frag read(const std::string& path) {
        std::vector<u8> file = read_file(path);
        check(file.size() >= sizeof(FragHeader), path + ": short fragment header");
        Frag f; std::memcpy(&f.h, file.data(), sizeof(f.h));
        check(!std::memcmp(f.h.magic, FRAG_MAGIC, 8), path + ": bad fragment magic");
        check(f.h.version == FRAG_VERSION, path + ": fragment version");
        check(f.h.header_bytes == sizeof(FragHeader), path + ": fragment header length");
        check(f.h.payload_bytes == file.size() - sizeof(FragHeader), path + ": fragment payload length");
        FragHeader h = f.h; h.checksum = 0;
        const u64 want = fnv(&h, sizeof(h));
        const u64 got = fnv(file.data() + sizeof(h), file.size() - sizeof(h), want);
        check(got == f.h.checksum, path + ": fragment checksum");
        check(f.h.block_count <= (1u << 20) && f.h.m11_count <= (1ull << 40) &&
              f.h.m12_count <= (1ull << 40) && f.h.m13_count <= (1ull << 40),
              path + ": unreasonable fragment counts");
        const size_t base = sizeof(FragHeader);
        const size_t bend = base + size_t(f.h.block_count) * sizeof(BlockFragDisk);
        check(bend <= file.size(), path + ": block record overruns fragment");
        std::vector<BlockFragDisk> bd(size_t(f.h.block_count));
        if (!bd.empty()) std::memcpy(bd.data(), file.data() + base, bd.size() * sizeof(bd[0]));
        size_t at = bend;
        f.blocks.resize(bd.size());
        for (size_t i = 0; i < bd.size(); ++i) {
            const auto& d = bd[i];
            check(d.heads_bytes == (d.heads_nbits + 7) / 8 &&
                  d.lengths_bytes == (d.lengths_nbits + 7) / 8,
                  path + ": bitstream byte/bit disagreement");
            check(d.run_count > 0 && d.run_count <= BLOCK_RUNS &&
                  d.block_index == d.first_run / BLOCK_RUNS &&
                  d.first_run % BLOCK_RUNS + d.run_count <= BLOCK_RUNS,
                  path + ": invalid block segment geometry");
            check(at + d.heads_bytes + d.lengths_bytes <= file.size(),
                  path + ": block bitstreams overrun fragment");
            f.blocks[i].d = d;
            f.blocks[i].heads.assign(file.begin() + at, file.begin() + at + d.heads_bytes);
            at += d.heads_bytes;
            f.blocks[i].lengths.assign(file.begin() + at, file.begin() + at + d.lengths_bytes);
            at += d.lengths_bytes;
        }
        size_t remaining = file.size() - at;
        check(f.h.sa_stride >= 1 && f.h.sa_stride <= 40, path + ": fragment m11 stride");
        check(f.h.m11_count <= remaining / 8, path + ": m11 count exceeds payload");
        remaining -= size_t(f.h.m11_count) * 8;
        check(f.h.m12_count <= remaining / 8, path + ": m12 count exceeds payload");
        remaining -= size_t(f.h.m12_count) * 8;
        check(remaining >= sizeof(M13StageDirDisk), path + ": m13 directory overrun");
        check(f.h.m13_count <= (remaining - sizeof(M13StageDirDisk)) / sizeof(M13FinalDisk),
              path + ": m13 count exceeds payload");
        f.m11.resize(size_t(f.h.m11_count)); f.m12.resize(size_t(f.h.m12_count));
        const u64 run_end = f.h.run_base + f.h.runs_closed;
        check(run_end >= f.h.run_base, path + ": fragment run extent overflow");
        auto grid_first = [&](u64 step) -> u64 {
            const u64 rem = f.h.run_base % step;
            const u64 add = rem ? step - rem : 0;
            check(add <= ~f.h.run_base, path + ": fragment run grid overflow");
            return f.h.run_base + add;
        };
        const u64 m11_step = 1ull << f.h.sa_stride;
        u64 m11_run = grid_first(m11_step);
        for (u64 i = 0; i < f.h.m11_count; ++i) {
            check(m11_run >= f.h.run_base && m11_run < run_end,
                  path + ": m11 sample outside the closed-run grid");
            M11Disk d{}; d.run = m11_run;
            std::memcpy(&d.tail, file.data() + at, 8); at += 8;
            f.m11[size_t(i)] = d;
            check(m11_step <= ~m11_run, path + ": m11 run grid overflow");
            m11_run += m11_step;
        }
        u64 m12_run = grid_first(PF_RUNSTART_STRIDE);
        for (u64 i = 0; i < f.h.m12_count; ++i) {
            check(m12_run >= f.h.run_base && m12_run < run_end,
                  path + ": m12 sample outside the closed-run grid");
            M12Disk d{}; d.run = m12_run;
            std::memcpy(&d.row, file.data() + at, 8); at += 8;
            f.m12[size_t(i)] = d;
            check(PF_RUNSTART_STRIDE <= ~m12_run, path + ": m12 run grid overflow");
            m12_run += PF_RUNSTART_STRIDE;
        }
        {
            M13StageDirDisk dir{};
            check(file.size() - at >= sizeof(dir), path + ": m13 directory overrun");
            std::memcpy(&dir, file.data() + at, sizeof(dir)); at += sizeof(dir);
            u64 total = 0;
            for (unsigned c = 0; c < 256; ++c) {
                check(dir.count[c] <= f.h.m13_count, path + ": m13 directory count");
                check(total + dir.count[c] >= total, path + ": m13 directory count overflow");
                total += dir.count[c];
            }
            check(total == f.h.m13_count, path + ": m13 directory count");
            for (unsigned c = 0; c < 256; ++c) {
                const u64 cnt = dir.count[c];
                f.m13_first_occ[c] = dir.first_occ[c];
                f.m13_last_occ[c] = dir.last_occ[c];
                if (cnt == 0) {
                    check(dir.first_occ[c] == 0 && dir.last_occ[c] == 0,
                          path + ": m13 empty directory state");
                    continue;
                }
                check(dir.first_occ[c] <= dir.last_occ[c],
                      path + ": m13 sample occ range");
                f.m13[c].resize(size_t(cnt));
                for (u64 j = 0; j < cnt; ++j) {
                    M13FinalDisk e{};
                    check(at + sizeof(e) <= file.size(), path + ": m13 entry overrun");
                    std::memcpy(&e, file.data() + at, sizeof(e)); at += sizeof(e);
                    if (j + 1 < cnt)
                        check(e.stride > 0 && e.stride <= PF_RUNDIR_OCC,
                              path + ": m13 staged stride");
                    else
                        check(e.stride == 0, path + ": m13 staged tail stride");
                    f.m13[c][size_t(j)] = e;
                }
            }
        }
        check(at == file.size(), path + ": trailing bytes inside fragment payload");
        return f;
    }
};

// Serialize exactly the bits that are logically present, including the final
// partial byte still in BitsOut's accumulator.
static std::vector<u8> bits_snapshot(const BitsOut& b) {
    check(b.mem.size() == b.bitPos / 8 && b.nbits == b.bitPos % 8,
          "BitsOut accumulator shape");
    std::vector<u8> out = b.mem;
    if (b.nbits) out.push_back(u8(b.acc));
    return out;
}
static void append_bits_ptr(BitsOut& dst, const u8* bytes, u64 nbits) {
    check(bytes != nullptr || nbits == 0, "packed bit source missing");
    // BitsOut is LSB-first with at most seven live bits in `acc`.  A source
    // appended at a byte-aligned destination is a direct whole-byte copy plus
    // at most one partial accumulator insert; whole canonical blocks start
    // byte-aligned, so this avoids the per-byte accumulator loop for almost
    // every fragment segment.
    const u64 whole = nbits / 8, rem = nbits % 8;
    if (dst.nbits == 0) {
        if (whole) dst.mem.insert(dst.mem.end(), bytes, bytes + size_t(whole));
        dst.bitPos += whole * 8;
        if (rem) {
            dst.acc = __uint128_t(bytes[size_t(whole)] & u8((1u << rem) - 1));
            dst.nbits = unsigned(rem);
            dst.bitPos += rem;
        }
        return;
    }
    for (u64 i = 0; i < whole; ++i) {
        dst.acc |= __uint128_t(bytes[size_t(i)]) << dst.nbits;
        dst.nbits += 8; dst.bitPos += 8;
        if (dst.nbits >= 8) {
            dst.byte(u8(dst.acc));
            dst.acc >>= 8; dst.nbits -= 8;
        }
    }
    if (rem) {
        const u8 v = bytes[size_t(whole)] & u8((1u << rem) - 1);
        dst.acc |= __uint128_t(v) << dst.nbits;
        dst.nbits += unsigned(rem); dst.bitPos += rem;
        if (dst.nbits >= 8) {
            dst.byte(u8(dst.acc));
            dst.acc >>= 8; dst.nbits -= 8;
        }
    }
}
static void append_bits(BitsOut& dst, const std::vector<u8>& bytes, u64 nbits) {
    check(bytes.size() == (nbits + 7) / 8, "packed bit byte count");
    append_bits_ptr(dst, bytes.data(), nbits);
}

// ---------------------------------------------------------------------------
// W84 direct final m1 emitter-to-container streaming.
//
// The range emitter normally stages each range's m1 block segments in its
// fragment; assembly then re-reads them and appends complete canonical blocks
// through an ordered sink.  For the supported default Wires+Run emit paths
// (job pipeline, W49 overlap and the retained single-sort path), the ordered
// emitter below commits completed range blocks directly into the output
// container's m1 member payload as they become the contiguous canonical
// prefix.  Only the block straddling a range boundary stays bit-concatenated
// (bounded to one block); ahead-of-prefix completed ranges sit in a bounded
// reorder window (C=64, bounded byte credit) until the prefix reaches them.
// The m1 member header is written once; per-block directory entries (16 B) are
// staged in a bounded file and appended by assembly after the payload.  Shapes
// outside the supported emit paths keep the existing fragment m1 staging and
// assembly ingest path unchanged (exact fallback).
// ---------------------------------------------------------------------------
static void put_le64(u8* p, u64 v) { std::memcpy(p, &v, 8); }

static std::array<u8, 2336> direct_m1_member_header(const std::array<u64,256>& freq) {
    const M1Code code = canonical_huffman_m1(freq);
    std::array<u8, 2336> h{};
    u64 sum = 0;
    for (unsigned c = 0; c < 256; ++c) {
        put_le64(h.data() + 8 * c, sum);
        sum += freq[c];
        h[2048 + c] = u8(code.lens[c]);
    }
    put_le64(h.data() + 2312, BLOCK_RUNS);
    put_le64(h.data() + 2328, h.size());
    return h;
}

static constexpr char DIRECT_M1_CKPT_MAGIC[8] = {'X','S','A','M','1','D','R','1'};
static constexpr u64 DIRECT_M1_CKPT_VERSION = 1;
static constexpr u64 DIRECT_M1_REORDER_WINDOW = 64;
static constexpr u64 DIRECT_M1_REORDER_CREDIT = 4ull << 30;
#pragma pack(push,1)
struct DirectM1Checkpoint {
    char magic[8];
    u64 version;
    u64 range_count, runs_total, block_count;
    u64 payload_bytes, directory_bytes;
    u64 direct_blocks, seam_blocks;
    u64 m1_crc, directory_fnv;
    u64 checksum;
};
#pragma pack(pop)
static_assert(sizeof(DirectM1Checkpoint) == 96, "direct m1 checkpoint layout");

static std::string direct_m1_ckpt_path(const std::string& workdir) {
    return workdir + "/state/m1-direct.ckpt";
}
static std::string direct_m1_dir_path(const std::string& workdir) {
    return workdir + "/state/m1-direct.dir";
}
static bool direct_m1_checkpoint_complete(const std::string& workdir) {
    return std::filesystem::is_regular_file(direct_m1_ckpt_path(workdir));
}
static DirectM1Checkpoint read_direct_m1_checkpoint(const std::string& workdir) {
    const std::string p = direct_m1_ckpt_path(workdir);
    std::vector<u8> b = read_file(p);
    check(b.size() == sizeof(DirectM1Checkpoint), p + ": direct m1 checkpoint length");
    DirectM1Checkpoint d;
    std::memcpy(&d, b.data(), sizeof(d));
    check(!std::memcmp(d.magic, DIRECT_M1_CKPT_MAGIC, 8) && d.version == DIRECT_M1_CKPT_VERSION,
          p + ": direct m1 checkpoint magic/version");
    const u64 want = d.checksum;
    d.checksum = 0;
    check(fnv(&d, sizeof(d)) == want, p + ": direct m1 checkpoint checksum");
    check(d.directory_bytes == d.block_count * 16, p + ": direct m1 directory geometry");
    check(d.direct_blocks + d.seam_blocks == d.block_count, p + ": direct m1 block split");
    return d;
}

struct DirectM1PendingCapacity : std::runtime_error {
    explicit DirectM1PendingCapacity(const std::string& m) : std::runtime_error(m) {}
};

struct DirectM1Stats {
    u64 ranges = 0, runs = 0, blocks = 0, direct_blocks = 0, seam_blocks = 0;
    u64 payload_bytes = 0, directory_bytes = 0, peak_reorder_bytes = 0;
    u64 peak_reorder_ranges = 0, deferred_ranges = 0;
    u64 reorder_window = 0, reorder_credit = 0;
    u64 m1_crc = 0, directory_fnv = 0;
    bool mixed = false;
};

class DirectM1Stream {
public:
    DirectM1Stream(const std::string& tmp_path, const std::string& workdir,
                   const std::array<u64,256>& freq, u64 total_ranges,
                   const std::vector<u8>* deferred_mask = nullptr)
        : workdir_(workdir), total_ranges_(total_ranges) {
        check(total_ranges_ > 0, "direct m1 stream empty range plan");
        if (deferred_mask) {
            check(deferred_mask->size() == total_ranges_, "direct m1 deferred mask shape");
            deferred_ = *deferred_mask;
            deferred_ordinal_.assign(size_t(total_ranges_), ~u64(0));
            u64 dcount = 0;
            for (u64 g = 0; g < total_ranges_; ++g)
                if (deferred_[size_t(g)]) deferred_ordinal_[size_t(g)] = dcount++;
            def_count_ = dcount;
            mixed_ = def_count_ > 0 && def_count_ < total_ranges_;
            if (mixed_) {
                submitted_.assign(size_t(total_ranges_), 0);
                def_submitted_.assign(size_t(def_count_), 0);
                while (nd_frontier_ < total_ranges_ && deferred_[size_t(nd_frontier_)])
                    ++nd_frontier_;
            } else {
                deferred_.clear();
                deferred_ordinal_.clear();
                def_count_ = 0;
            }
        }
        partial_ = tmp_path + ".partial";
        ckpt_ = direct_m1_ckpt_path(workdir);
        dir_path_ = direct_m1_dir_path(workdir);
        ::unlink(partial_.c_str());
        ::unlink(ckpt_.c_str());
        ::unlink(dir_path_.c_str());
        fd_ = ::open(partial_.c_str(), O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0666);
        check(fd_ >= 0, "create direct m1 container partial " + partial_ + ": " + std::strerror(errno));
        dir_fd_ = ::open(dir_path_.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        check(dir_fd_ >= 0, "create direct m1 directory stage " + dir_path_ + ": " + std::strerror(errno));
        std::array<u8, 64> reserve{};
        pf_write_full(fd_, reserve.data(), reserve.size(), "direct m1 header reserve");
        header_ = direct_m1_member_header(freq);
        pf_write_full(fd_, header_.data(), header_.size(), "direct m1 member header");
        m1_crc_ = sxi::crc(~0u, header_.data(), header_.size());
        payload_file_off_ = 64 + header_.size();
        dir_fnv_ = 1469598103934665603ULL;
    }
    ~DirectM1Stream() {
        if (fd_ >= 0) ::close(fd_);
        if (dir_fd_ >= 0) ::close(dir_fd_);
    }
    DirectM1Stream(const DirectM1Stream&) = delete;
    DirectM1Stream& operator=(const DirectM1Stream&) = delete;

    // Buffer one range's canonical block segments.  The caller may clear its
    // Frag immediately: the segments are moved into the bounded reorder window
    // and committed in range order as the contiguous prefix allows.
    void submit(u64 rid, std::vector<BlockFrag>&& blocks) {
        u64 bytes = 0;
        for (const auto& b : blocks) {
            check(b.d.heads_bytes <= ~u64(0) - bytes, "direct m1 block bytes overflow");
            bytes += b.d.heads_bytes;
            check(b.d.lengths_bytes <= ~u64(0) - bytes, "direct m1 block bytes overflow");
            bytes += b.d.lengths_bytes;
        }
        std::unique_lock<std::mutex> lk(mu_);
        for (;;) {
            if (error_) std::rethrow_exception(error_);
            check(rid < total_ranges_, "direct m1 range id outside plan");
            check(rid >= next_range_, "direct m1 range submitted out of order");
            if (mixed_) check(!submitted_[size_t(rid)], "direct m1 duplicate range " + num(rid));
            const u64 credit_left = buffered_bytes_ >= DIRECT_M1_REORDER_CREDIT
                ? 0 : DIRECT_M1_REORDER_CREDIT - buffered_bytes_;
            bool window_ok = false, credit_ok = false;
            if (!mixed_) {
                window_ok = rid == next_range_ ||
                    rid < next_range_ + DIRECT_M1_REORDER_WINDOW;
                credit_ok = rid == next_range_ || bytes <= credit_left;
            } else if (deferred_[size_t(rid)]) {
                const u64 ord = deferred_ordinal_[size_t(rid)];
                window_ok = rid == next_range_ ||
                    ord < def_frontier_ord_ + DIRECT_M1_REORDER_WINDOW;
                credit_ok = rid == next_range_ || bytes <= credit_left;
            } else {
                window_ok = rid == next_range_ ||
                    rid < nd_frontier_ + DIRECT_M1_REORDER_WINDOW;
                credit_ok = rid == next_range_ || bytes <= credit_left;
            }
            if (window_ok && credit_ok) break;
            if (mixed_ && !credit_ok && !release_deferred_ && rid != next_range_) {
                // A deferred gap cannot commit until the later Run stage fills
                // it, so credit blocking here would deadlock the Wires stage.
                // The shape is unsupported for mixed direct streaming; fail by
                // name so the session retries the exact staged fallback.
                auto ex = std::make_exception_ptr(DirectM1PendingCapacity(
                    "direct m1 mixed pending bytes exceed reorder credit:"
                    " buffered=" + num(buffered_bytes_) + " submit=" + num(bytes) +
                    " credit=" + num(DIRECT_M1_REORDER_CREDIT)));
                if (!error_) error_ = ex;
                cv_.notify_all();
                std::rethrow_exception(ex);
            }
            cv_.wait(lk);
        }
        auto ins = pending_.emplace(rid, PendingRange{std::move(blocks), bytes});
        check(ins.second, "direct m1 duplicate range " + num(rid));
        if (mixed_) {
            submitted_[size_t(rid)] = 1;
            if (deferred_[size_t(rid)]) {
                const u64 ord = deferred_ordinal_[size_t(rid)];
                def_submitted_[size_t(ord)] = 1;
                while (def_frontier_ord_ < def_count_ &&
                       def_submitted_[size_t(def_frontier_ord_)])
                    ++def_frontier_ord_;
            }
            while (nd_frontier_ < total_ranges_ &&
                   (deferred_[size_t(nd_frontier_)] || submitted_[size_t(nd_frontier_)]))
                ++nd_frontier_;
        }
        buffered_bytes_ += bytes;
        peak_buffered_ = std::max(peak_buffered_, buffered_bytes_);
        pending_peak_ = std::max(pending_peak_, u64(pending_.size()));
        try {
            drain_locked();
        } catch (...) {
            if (!error_) error_ = std::current_exception();
            cv_.notify_all();
            throw;
        }
        cv_.notify_all();
    }

    DirectM1Stats finish(u64 expected_runs) {
        expected_runs_ = expected_runs;
        std::unique_lock<std::mutex> lk(mu_);
        if (error_) std::rethrow_exception(error_);
        drain_locked();
        check(next_range_ == total_ranges_, "direct m1 missing ranges: committed " + num(next_range_) +
              " of " + num(total_ranges_));
        if (mixed_)
            check(nd_frontier_ == total_ranges_ && def_frontier_ord_ == def_count_,
                  "direct m1 mixed submission coverage");
        check(expected_runs_ > 0, "direct m1 expected total run count missing");
        flush_payload_locked();
        flush_dir_locked();
        if (dir_fd_ >= 0) {
            const int f = dir_fd_;
            dir_fd_ = -1;
            check(::fsync(f) == 0, "fsync direct m1 directory stage");
            check(::close(f) == 0, "close direct m1 directory stage");
        }
        check(::fsync(fd_) == 0, "fsync direct m1 container partial");
        check(runs_emitted_ == expected_runs_, "direct m1 run coverage: blocks carry " +
              num(runs_emitted_) + " runs of " + num(expected_runs_));
        check(blocks_emitted_ == (expected_runs_ + BLOCK_RUNS - 1) / BLOCK_RUNS,
              "direct m1 block count differs from canonical run grid");
        check(!pending_open_, "direct m1 pending seam block at end of stream");
        DirectM1Checkpoint d{};
        std::memcpy(d.magic, DIRECT_M1_CKPT_MAGIC, 8);
        d.version = DIRECT_M1_CKPT_VERSION;
        d.range_count = total_ranges_;
        d.runs_total = expected_runs_;
        d.block_count = blocks_emitted_;
        d.payload_bytes = payload_written_;
        d.directory_bytes = dir_bytes_;
        d.direct_blocks = direct_blocks_;
        d.seam_blocks = seam_blocks_;
        d.m1_crc = m1_crc_;
        d.directory_fnv = dir_fnv_;
        d.checksum = 0;
        d.checksum = fnv(&d, sizeof(d));
        write_file(ckpt_, &d, sizeof(d));
        DirectM1Stats s;
        s.ranges = total_ranges_;
        s.runs = runs_emitted_;
        s.blocks = blocks_emitted_;
        s.direct_blocks = direct_blocks_;
        s.seam_blocks = seam_blocks_;
        s.payload_bytes = payload_written_;
        s.directory_bytes = dir_bytes_;
        s.peak_reorder_bytes = peak_buffered_;
        s.peak_reorder_ranges = pending_peak_;
        s.deferred_ranges = mixed_ ? def_count_ : 0;
        s.reorder_window = DIRECT_M1_REORDER_WINDOW;
        s.reorder_credit = DIRECT_M1_REORDER_CREDIT;
        s.m1_crc = m1_crc_;
        s.directory_fnv = dir_fnv_;
        s.mixed = mixed_;
        return s;
    }

    // Switch a mixed stream to its deferred-release phase (Run stage): credit
    // may now block because the stage emits every deferred gap in lexical
    // order, so the contiguous prefix is guaranteed to advance.
    void release_deferred() {
        std::lock_guard<std::mutex> lk(mu_);
        release_deferred_ = true;
        cv_.notify_all();
    }
    struct Snapshot {
        u64 pending_ranges = 0, buffered_bytes = 0, next_range = 0, blocks_committed = 0;
    };
    Snapshot snapshot() {
        std::lock_guard<std::mutex> lk(mu_);
        return Snapshot{u64(pending_.size()), buffered_bytes_, next_range_, blocks_emitted_};
    }

private:
    struct PendingRange { std::vector<BlockFrag> blocks; u64 bytes = 0; };
    std::string workdir_, partial_, ckpt_, dir_path_;
    u64 total_ranges_ = 0, expected_runs_ = 0;
    int fd_ = -1, dir_fd_ = -1;
    std::array<u8, 2336> header_{};
    u64 payload_file_off_ = 0, payload_written_ = 0, dir_bytes_ = 0, dir_file_off_ = 0;
    u64 m1_crc_ = ~0u, dir_fnv_ = 0;
    u64 runs_emitted_ = 0, blocks_emitted_ = 0, direct_blocks_ = 0, seam_blocks_ = 0;
    std::vector<u8> payload_buf_, dir_buf_;
    std::mutex mu_;
    std::condition_variable cv_;
    std::map<u64, PendingRange> pending_;
    u64 next_range_ = 0, buffered_bytes_ = 0, peak_buffered_ = 0, pending_peak_ = 0;
    std::vector<u8> deferred_, submitted_;
    std::vector<u64> deferred_ordinal_;
    std::vector<u8> def_submitted_;
    u64 def_count_ = 0, def_frontier_ord_ = 0, nd_frontier_ = 0;
    bool mixed_ = false, release_deferred_ = false;
    bool pending_open_ = false;
    u64 pending_index_ = 0, pending_first_ = 0, pending_runs_ = 0;
    BitsOut pending_heads_, pending_lengths_;
    std::exception_ptr error_;

    void drain_locked() {
        for (;;) {
            auto it = pending_.find(next_range_);
            if (it == pending_.end()) return;
            PendingRange pr = std::move(it->second);
            pending_.erase(it);
            check(pr.bytes <= buffered_bytes_, "direct m1 reorder byte accounting");
            buffered_bytes_ -= pr.bytes;
            for (const auto& b : pr.blocks) commit_segment_locked(b);
            ++next_range_;
            if (next_range_ == total_ranges_) flush_pending_block_locked();
        }
    }
    void commit_segment_locked(const BlockFrag& b) {
        const auto& d = b.d;
        check(d.heads_bytes == (d.heads_nbits + 7) / 8 &&
              d.lengths_bytes == (d.lengths_nbits + 7) / 8,
              "direct m1 block bitstream byte/bit disagreement");
        check(b.heads.size() == d.heads_bytes && b.lengths.size() == d.lengths_bytes,
              "direct m1 block bitstream shape");
        check(d.run_count > 0 && d.run_count <= BLOCK_RUNS &&
              d.block_index == d.first_run / BLOCK_RUNS &&
              d.first_run % BLOCK_RUNS + d.run_count <= BLOCK_RUNS,
              "direct m1 invalid block segment geometry");
        check(runs_emitted_ <= ~u64(0) - d.run_count, "direct m1 run count overflow");
        runs_emitted_ += d.run_count;
        const bool complete = d.first_run % BLOCK_RUNS == 0 && d.run_count == BLOCK_RUNS;
        if (!pending_open_ && complete) {
            append_direct_block_locked(b);
            return;
        }
        if (!pending_open_) {
            pending_open_ = true;
            pending_index_ = d.block_index;
            pending_first_ = d.first_run;
            pending_runs_ = 0;
            pending_heads_ = BitsOut();
            pending_lengths_ = BitsOut();
        }
        check(pending_index_ == d.block_index && pending_first_ + pending_runs_ == d.first_run,
              "direct m1 seam block continuity");
        append_bits_ptr(pending_heads_, b.heads.data(), d.heads_nbits);
        append_bits_ptr(pending_lengths_, b.lengths.data(), d.lengths_nbits);
        pending_runs_ += d.run_count;
        check(pending_runs_ <= BLOCK_RUNS, "direct m1 seam block overflow");
        if (pending_runs_ == BLOCK_RUNS) flush_pending_block_locked();
    }
    void append_direct_block_locked(const BlockFrag& b) {
        check(b.d.block_index == blocks_emitted_, "direct m1 block index order");
        const u64 off = payload_written_;
        const u64 bits = b.d.heads_nbits | (b.d.lengths_nbits << 32);
        std::vector<u8> payload;
        payload.reserve(b.heads.size() + b.lengths.size() + 8);
        payload.insert(payload.end(), b.heads.begin(), b.heads.end());
        payload.insert(payload.end(), b.lengths.begin(), b.lengths.end());
        const size_t pad = (0 - payload.size()) & 7;
        payload.insert(payload.end(), pad, 0);
        append_payload_locked(payload);
        append_dir_entry_locked(off, bits);
        ++blocks_emitted_;
        ++direct_blocks_;
    }
    void flush_pending_block_locked() {
        if (!pending_open_) return;
        check(pending_runs_ > 0, "direct m1 empty pending seam block");
        check(pending_index_ == blocks_emitted_, "direct m1 seam block index order");
        std::vector<u8> payload;
        std::vector<std::array<u64,2>> directory;
        u64 off = payload_written_;
        Blocks::encode_block(pending_heads_, pending_lengths_, payload, directory, off);
        check(directory.size() == 1, "direct m1 seam block encoder directory shape");
        append_payload_locked(payload);
        append_dir_entry_locked(directory[0][0], directory[0][1]);
        ++blocks_emitted_;
        ++seam_blocks_;
        pending_open_ = false;
        pending_runs_ = 0;
        pending_heads_ = BitsOut();
        pending_lengths_ = BitsOut();
    }
    void append_payload_locked(const std::vector<u8>& p) {
        check(!p.empty(), "direct m1 empty block payload");
        m1_crc_ = sxi::crc(m1_crc_, p.data(), p.size());
        payload_buf_.insert(payload_buf_.end(), p.begin(), p.end());
        payload_written_ += p.size();
        if (payload_buf_.size() >= (8u << 20)) flush_payload_locked();
    }
    void flush_payload_locked() {
        if (payload_buf_.empty()) return;
        pf_pwrite_full_or_seek(fd_, payload_buf_.data(), payload_buf_.size(), payload_file_off_);
        payload_file_off_ += payload_buf_.size();
        payload_buf_.clear();
    }
    void append_dir_entry_locked(u64 off, u64 bits) {
        u8 ent[16];
        std::memcpy(ent, &off, 8);
        std::memcpy(ent + 8, &bits, 8);
        dir_fnv_ = fnv(ent, sizeof(ent), dir_fnv_);
        dir_buf_.insert(dir_buf_.end(), ent, ent + 16);
        dir_bytes_ += 16;
        if (dir_buf_.size() >= (1u << 16)) flush_dir_locked();
    }
    void flush_dir_locked() {
        if (dir_buf_.empty()) return;
        pf_pwrite_full_or_seek(dir_fd_, dir_buf_.data(), dir_buf_.size(), dir_file_off_);
        dir_file_off_ += dir_buf_.size();
        dir_buf_.clear();
    }
};

// Session-scoped owner for the ordered m1 emitter.  The default coordinator
// runs the Wires and Run stages in one helper session.  In the mixed
// retained/oversize default shape the Wires stage emits every retained range
// and declares the oversize range ids deferred for the Run stage; the same
// stream stays open across the stage boundary and the Run stage submits the
// deferred fragments in lexical order before finishing the checkpoint.  A
// fresh helper session rebuilds an incomplete direct state from the retained
// fragments and the plan rather than leaving a mixed staged/direct workdir.
struct DirectM1Session {
    std::string tmp, workdir;
    std::unique_ptr<DirectM1Stream> stream;
    bool mixed = false, finished = false, disabled = false;
    u64 deferred_ranges = 0;
    void reset_for_wires(const std::string& wd, const std::string& t) {
        stream.reset();
        tmp = t; workdir = wd;
        mixed = false; finished = false; disabled = false; deferred_ranges = 0;
    }
    void clear() {
        stream.reset();
        mixed = false; finished = false; deferred_ranges = 0;
    }
    DirectM1Stream* begin(const std::string& t, const std::string& wd,
                          const std::array<u64,256>& freq, u64 total_ranges,
                          const std::vector<u8>* deferred_mask) {
        if (disabled || t.empty()) return nullptr;
        if (!stream) {
            tmp = t; workdir = wd;
            stream = std::make_unique<DirectM1Stream>(t, wd, freq, total_ranges,
                                                      deferred_mask);
            mixed = deferred_mask != nullptr;
            u64 dc = 0;
            if (deferred_mask) for (u8 v : *deferred_mask) dc += v ? 1 : 0;
            deferred_ranges = dc;
            finished = false;
        }
        return stream.get();
    }
};

static void log_direct_m1(const DirectM1Stats& st) {
    std::fprintf(stderr,
        "RANGE_FRAG_M1_DIRECT mode=%s ranges=%llu runs=%llu blocks=%llu "
        "direct_blocks=%llu seam_blocks=%llu payload_bytes=%llu "
        "directory_bytes=%llu reorder_window=%llu reorder_credit=%llu "
        "peak_reorder_bytes=%llu peak_reorder_ranges=%llu deferred_ranges=%llu "
        "m1_crc=%llu directory_fnv=%llu\n",
        st.mixed ? "mixed" : "direct",
        (unsigned long long)st.ranges, (unsigned long long)st.runs,
        (unsigned long long)st.blocks, (unsigned long long)st.direct_blocks,
        (unsigned long long)st.seam_blocks, (unsigned long long)st.payload_bytes,
        (unsigned long long)st.directory_bytes, (unsigned long long)st.reorder_window,
        (unsigned long long)st.reorder_credit, (unsigned long long)st.peak_reorder_bytes,
        (unsigned long long)st.peak_reorder_ranges,
        (unsigned long long)st.deferred_ranges,
        (unsigned long long)st.m1_crc, (unsigned long long)st.directory_fnv);
}

// Write one range fragment.  When direct m1 streaming is active the canonical
// block segments are handed to the ordered emitter first and the fragment is
// written without m1 staging (block_count 0); the fallback path writes the
// unchanged v3 fragment with its staged m1 blocks.
static void write_range_fragment(Frag& f, u64 rid, const std::string& workdir,
                                 DirectM1Stream* direct) {
    if (direct) {
        direct->submit(rid, std::move(f.blocks));
        f.blocks.clear();
        f.h.block_count = 0;
    }
    f.write(workdir + "/fragments/frag." + num(rid));
}

struct CarryIn {
    u64 run_base = 0, idx_row = 0;
    bool open = false;
    u8 c = 0;
    u64 len = 0, h = 0, t = 0, top = 0, interior = INF, start_row = 0;
    u64 prev = 0;
    bool boundary_fresh = false;
    std::array<u64,256> occ{}, cum{}, lastSample{}, lastSampleOcc{};
};

#pragma pack(push,1)
struct CompactCarryDisk {
    char magic[8];
    u64 version, range_id, row_base, row_count, run_base, idx_row;
    u64 open_flag, code, len, h, t, top, interior, start_row, prev, boundary_fresh;
    u64 occ[256], cum[256], last_sample[256], last_sample_occ[256];
    u64 checksum;
};
#pragma pack(pop)
static constexpr char CARRY_MAGIC[8] = {'X','S','B','C','A','R','R','1'};
static constexpr u64 CARRY_VERSION = 1;
static void write_compact_carry(const std::string& path, u64 range_id, u64 row_base,
                                u64 row_count, const CarryIn& in) {
    CompactCarryDisk d{};
    std::memcpy(d.magic, CARRY_MAGIC, 8);
    d.version = CARRY_VERSION; d.range_id = range_id; d.row_base = row_base;
    d.row_count = row_count; d.run_base = in.run_base; d.idx_row = in.idx_row;
    d.open_flag = in.open; d.code = in.c; d.len = in.len; d.h = in.h;
    d.t = in.t; d.top = in.top; d.interior = in.interior;
    d.start_row = in.start_row; d.prev = in.prev; d.boundary_fresh = in.boundary_fresh;
    std::copy(in.occ.begin(), in.occ.end(), d.occ);
    std::copy(in.cum.begin(), in.cum.end(), d.cum);
    std::copy(in.lastSample.begin(), in.lastSample.end(), d.last_sample);
    std::copy(in.lastSampleOcc.begin(), in.lastSampleOcc.end(), d.last_sample_occ);
    d.checksum = 0; d.checksum = fnv(&d, sizeof(d));
    write_file(path, &d, sizeof(d));
}
static CarryIn read_compact_carry(const std::string& path, u64 range_id,
                                  u64 row_base, u64 row_count) {
    std::vector<u8> b = read_file(path);
    check(b.size() == sizeof(CompactCarryDisk), path + ": compact carry length");
    CompactCarryDisk d; std::memcpy(&d, b.data(), sizeof(d));
    check(!std::memcmp(d.magic, CARRY_MAGIC, 8) && d.version == CARRY_VERSION,
          path + ": compact carry magic/version");
    const u64 want = d.checksum; d.checksum = 0;
    check(fnv(&d, sizeof(d)) == want, path + ": compact carry checksum");
    check(d.range_id == range_id && d.row_base == row_base && d.row_count == row_count,
          path + ": compact carry identity");
    CarryIn in;
    in.run_base = d.run_base; in.idx_row = d.idx_row; in.open = d.open_flag != 0;
    in.c = u8(d.code); in.len = d.len; in.h = d.h; in.t = d.t; in.top = d.top;
    in.interior = d.interior; in.start_row = d.start_row; in.prev = d.prev;
    in.boundary_fresh = d.boundary_fresh != 0;
    std::copy(std::begin(d.occ), std::end(d.occ), in.occ.begin());
    std::copy(std::begin(d.cum), std::end(d.cum), in.cum.begin());
    std::copy(std::begin(d.last_sample), std::end(d.last_sample), in.lastSample.begin());
    std::copy(std::begin(d.last_sample_occ), std::end(d.last_sample_occ), in.lastSampleOcc.begin());
    return in;
}
static bool same_carry_in(const CarryIn& a, const CarryIn& b) {
    return a.run_base == b.run_base && a.idx_row == b.idx_row && a.open == b.open &&
           a.c == b.c && a.len == b.len && a.h == b.h && a.t == b.t &&
           a.top == b.top && a.interior == b.interior && a.start_row == b.start_row &&
           a.prev == b.prev && a.boundary_fresh == b.boundary_fresh &&
           a.occ == b.occ && a.cum == b.cum && a.lastSample == b.lastSample &&
           a.lastSampleOcc == b.lastSampleOcc;
}

struct FragEncoder {
    const CorpusCodes& codes;
    const unsigned sa_stride;
    const M1Code code;
    Frag frag;
    u64 row_base = 0, row_count = 0, run_base = 0;
    u64 sample_row = 0, runs_closed = 0, rows_seen = 0;
    std::array<u64,256> occ{}, cum{}, lastSample{}, lastSampleOcc{};
    bool start_checked = false;
    bool cur_open = false;
    u8 cur_c = 0;
    u64 cur_len = 0, cur_h = 0, cur_t = 0, cur_top = 0, cur_interior = INF, cur_start_row = 0;
    u64 cur_block = ~0ull, cur_block_first = 0, cur_block_runs = 0;
    BitsOut heads, lengths;

    FragEncoder(u64 range_id, u64 rb, u64 rc, const CarryIn& in,
                const CorpusCodes& cc, unsigned stride)
        : codes(cc), sa_stride(stride), code(canonical_huffman_m1(cc.freq)),
          row_base(rb), row_count(rc), run_base(in.run_base),
          sample_row(in.idx_row), occ(in.occ), cum(in.cum),
          lastSample(in.lastSample), lastSampleOcc(in.lastSampleOcc) {
        check(rc > 0, "empty fragment ranges are not representable");
        std::memcpy(frag.h.magic, FRAG_MAGIC, 8);
        frag.h.version = FRAG_VERSION;
        frag.h.sa_stride = sa_stride;
        frag.h.range_id = range_id; frag.h.row_base = rb; frag.h.row_count = rc;
        frag.h.run_base = in.run_base;
        frag.h.first_run_row = in.idx_row;
        frag.h.row_at_start = in.idx_row;
        frag.h.start_open_flag = in.open;
        if (in.open) {
            cur_open = true; cur_c = in.c; cur_len = in.len; cur_h = in.h; cur_t = in.t;
            cur_top = in.top; cur_interior = in.interior; cur_start_row = in.start_row;
            frag.h.start_open_code = in.c; frag.h.start_open_len = in.len;
            frag.h.start_open_tail = in.t; frag.h.start_open_start_row = in.start_row;
            frag.h.start_open_h = in.h; frag.h.start_open_top = in.top;
            frag.h.start_open_interior = in.interior;
        }
    }

    void finish_block() {
        if (cur_block == ~0ull) return;
        BlockFrag b;
        b.d.block_index = cur_block; b.d.first_run = cur_block_first;
        b.d.run_count = cur_block_runs;
        b.d.heads_nbits = heads.bitPos; b.d.lengths_nbits = lengths.bitPos;
        b.heads = bits_snapshot(heads); b.lengths = bits_snapshot(lengths);
        b.d.heads_bytes = b.heads.size(); b.d.lengths_bytes = b.lengths.size();
        check(b.d.run_count > 0, "empty fragment block segment");
        frag.blocks.push_back(std::move(b));
        heads = BitsOut(); lengths = BitsOut();
        cur_block = ~0ull; cur_block_runs = 0;
    }

    void close_run() {
        check(cur_open, "close_run without an open run");
        const u64 k = run_base + runs_closed;
        if (cur_block != k / BLOCK_RUNS) {
            finish_block();
            cur_block = k / BLOCK_RUNS; cur_block_first = k; cur_block_runs = 0;
        }
        Blocks::encode_run(code, heads, lengths, cur_c, cur_len);
        ++cur_block_runs;
        if (k % PF_RUNSTART_STRIDE == 0) frag.m12.push_back({k, sample_row});
        if (occ[cur_c] % PF_RUNDIR_OCC == 0 || k - lastSample[cur_c] >= PF_RUNDIR_GAP) {
            const unsigned c = unsigned(cur_c);
            auto& v = frag.m13[c];
            if (v.empty()) {
                frag.m13_first_occ[c] = occ[c];
            } else {
                const u64 gap = occ[c] - lastSampleOcc[c];
                check(gap > 0 && gap <= PF_RUNDIR_OCC, "fragment m13 occurrence gap");
                v.back().stride = gap;
            }
            v.push_back({cum[c], k, 0});
            frag.m13_last_occ[c] = occ[c];
            lastSample[c] = k; lastSampleOcc[c] = occ[c];
        }
        if (!(k & ((1ULL << sa_stride) - 1))) frag.m11.push_back({k, cur_t});
        sample_row += cur_len; cum[cur_c] += cur_len; ++occ[cur_c];
        ++runs_closed; ++frag.h.code_runs[cur_c];
        cur_open = false; cur_len = 0;
    }

    void put_row(u64 p, u64 h, unsigned code) {
        check(rows_seen < row_count, "fragment range row overflow");
        ++rows_seen;
        if (!start_checked) {
            if (frag.h.start_open_flag) check(cur_open && code == frag.h.start_open_code,
                                              "open run does not continue at fragment range start");
            start_checked = true;
        }
        if (!cur_open) {
            cur_open = true; cur_c = u8(code); cur_len = 1; cur_h = p; cur_t = p;
            cur_top = h; cur_interior = INF; cur_start_row = sample_row;
        } else if (code == cur_c) {
            ++cur_len; cur_t = p; cur_interior = std::min(cur_interior, h);
        } else {
            close_run();
            cur_open = true; cur_c = u8(code); cur_len = 1; cur_h = p; cur_t = p;
            cur_top = h; cur_interior = INF;
            check(sample_row <= row_base + row_count, "fragment sample row overflow");
            cur_start_row = sample_row;
        }
    }

    Frag finish(bool close_end) {
        if (close_end) {
            if (cur_open) close_run();
            check(sample_row == row_base + row_count,
                  "closed fragment does not reach its row end: sample_row=" +
                  num(sample_row) + " end=" + num(row_base + row_count));
            frag.h.open_flag = 0;
        } else {
            check(cur_open, "non-closed fragment has no open run");
            check(sample_row + cur_len == row_base + row_count,
                  "open fragment run does not reach its row end");
            frag.h.open_flag = 1; frag.h.open_code = cur_c; frag.h.open_len = cur_len;
            frag.h.open_tail = cur_t; frag.h.open_start_row = cur_start_row;
            frag.h.open_h = cur_h; frag.h.open_top = cur_top;
            frag.h.open_interior = cur_interior;
        }
        check(rows_seen == row_count, "fragment row count");
        finish_block();
        frag.h.runs_closed = runs_closed;
        frag.h.block_count = frag.blocks.size();
        frag.h.m11_count = frag.m11.size(); frag.h.m12_count = frag.m12.size();
        frag.h.m13_count = frag.m13_total();
        frag.end_idx_row = sample_row; frag.end_h = cur_h;
        frag.end_top = cur_top; frag.end_interior = cur_interior;
        frag.end_occ = occ; frag.end_cum = cum;
        frag.end_lastSample = lastSample; frag.end_lastSampleOcc = lastSampleOcc;
        return std::move(frag);
    }
};

} // namespace bf

namespace bf {

// ---------------------------------------------------------------------------
// W50 carry-independent local fragment schema + resolver (private lab/test
// prototype).  Reached only from `range_fragment selftest` and the private
// `integrate` lab path; the default build route
// (`xsa build` -> plan-native/wires-native/run-native/assemble-native) never
// calls it, and no new compile/runtime gate is introduced.
//
// A local fragment stores a range's cold local run sequence (local m1 block
// bitstreams), its boundary run records and only the m11 sample tails for the
// one resolved run-base phase (has_phase/phase).  It stores no global
// row_base/run_base-derived index, no m12/m13 directory and no per-local-run
// tail candidate table.  The resolver derives the global row/run base, the
// open-run merges, the canonical 1024-run m1 reblock, m12/m13 directories,
// code_runs and headers from the local fragments alone (cross-checked against
// the composed carry when supplied) and refuses by name when the m11 phase is
// absent or mismatched.
// ---------------------------------------------------------------------------
namespace carry_free {

static constexpr char CF_MAGIC[8] = {'X','S','C','F','R','G','0','1'};
static constexpr u64 CF_VERSION = 1;

#pragma pack(push,1)
struct CFHeaderDisk {
    char magic[8];
    u64 version;
    u64 range_id, row_base, row_count, local_runs;
    u64 first_code, last_code, first_byte, last_byte;
    u64 has_phase, phase, m11_count, block_count;
    u64 first_run_len, first_run_h, first_run_t, first_run_top, first_run_interior;
    u64 last_run_len, last_run_h, last_run_t, last_run_top, last_run_interior;
    u64 header_bytes, payload_bytes, checksum;
};
struct CFBlockDisk {
    u64 first_local_run, run_count, heads_nbits, lengths_nbits, heads_bytes, lengths_bytes;
};
struct CFM11Disk { u64 local_run, tail; };
#pragma pack(pop)

struct CFBlock {
    CFBlockDisk d{};
    std::vector<u8> heads, lengths;
};
struct CFM11 { u64 local_run = 0, tail = 0; };

struct CFrag {
    CFHeaderDisk h{};
    std::vector<CFBlock> blocks;
    std::vector<CFM11> m11;
    u64 bytes() const {
        u64 n = sizeof(CFHeaderDisk);
        for (const auto& b : blocks)
            n += sizeof(CFBlockDisk) + b.heads.size() + b.lengths.size();
        n += m11.size() * sizeof(CFM11Disk);
        return n;
    }
};

// One cold local segmentation of a range's row stream.  The encoder consumes
// no CarryIn: only the O(1) run-base phase (first global run index mod
// 2^sa_stride) and the carry-free outgoing seam flag (end_open, derived from
// boundary bytes) are supplied.  Without a phase it produces no m11 entries
// and the resolver refuses by name.
struct LocalEncoder {
    const CorpusCodes& cc;
    const M1Code huff;
    const unsigned sa_stride;
    const bool end_open;
    CFrag frag;
    u64 rows_seen = 0, local_run_idx = 0;
    bool cur_open = false;
    u8 cur_c = 0;
    u64 cur_len = 0, cur_h = 0, cur_t = 0, cur_top = 0, cur_interior = INF;
    u64 cur_block = ~0ull, cur_block_first = 0, cur_block_runs = 0;
    BitsOut heads, lengths;
    bool have_rows = false, first_recorded = false;
    u64 first_code = 0, last_code = 0, first_byte = 0, last_byte = 0;

    LocalEncoder(u64 range_id, u64 rb, u64 rc, const CorpusCodes& c_,
                 unsigned stride_exp, bool phase_known, u64 phase_, bool end_open_)
        : cc(c_), huff(canonical_huffman_m1(c_.freq)), sa_stride(stride_exp),
          end_open(end_open_), cur_interior(INF) {
        check(rc > 0, "carry-free empty fragment ranges are not representable");
        check(stride_exp < 63, "carry-free sa stride");
        std::memcpy(frag.h.magic, CF_MAGIC, 8);
        frag.h.version = CF_VERSION;
        frag.h.range_id = range_id;
        frag.h.row_base = rb;
        frag.h.row_count = rc;
        const u64 stride = 1ull << stride_exp;
        frag.h.has_phase = phase_known ? 1 : 0;
        frag.h.phase = phase_known ? (phase_ % stride) : 0;
    }
    void record_run_fields() {
        if (!first_recorded) {
            frag.h.first_run_len = cur_len; frag.h.first_run_h = cur_h;
            frag.h.first_run_t = cur_t; frag.h.first_run_top = cur_top;
            frag.h.first_run_interior = cur_interior;
            first_recorded = true;
        }
        frag.h.last_run_len = cur_len; frag.h.last_run_h = cur_h;
        frag.h.last_run_t = cur_t; frag.h.last_run_top = cur_top;
        frag.h.last_run_interior = cur_interior;
    }
    void finish_block() {
        if (cur_block == ~0ull) return;
        CFBlock b;
        b.d.first_local_run = cur_block_first;
        b.d.run_count = cur_block_runs;
        b.d.heads_nbits = heads.bitPos; b.d.lengths_nbits = lengths.bitPos;
        b.heads = bits_snapshot(heads); b.lengths = bits_snapshot(lengths);
        b.d.heads_bytes = b.heads.size(); b.d.lengths_bytes = b.lengths.size();
        check(b.d.run_count > 0, "carry-free empty local block segment");
        frag.blocks.push_back(std::move(b));
        heads = BitsOut(); lengths = BitsOut();
        cur_block = ~0ull; cur_block_runs = 0;
    }
    void close_run(bool encode) {
        check(cur_open, "carry-free close_run without an open run");
        const u64 j = local_run_idx;
        if (encode) {
            if (cur_block != j / BLOCK_RUNS) {
                finish_block();
                cur_block = j / BLOCK_RUNS; cur_block_first = j; cur_block_runs = 0;
            }
            Blocks::encode_run(huff, heads, lengths, cur_c, cur_len);
            ++cur_block_runs;
            if (frag.h.has_phase) {
                const u64 stride = 1ull << sa_stride;
                if (((frag.h.phase + j) % stride) == 0)
                    frag.m11.push_back({j, cur_t});
            }
            record_run_fields();
            ++local_run_idx;
            cur_open = false; cur_len = 0;
        } else {
            record_run_fields();
        }
    }
    void put_row(u64 p, u64 h, unsigned code, unsigned raw_byte) {
        check(rows_seen < frag.h.row_count, "carry-free local fragment row overflow");
        if (!have_rows) { first_code = code; first_byte = raw_byte; have_rows = true; }
        last_code = code; last_byte = raw_byte;
        if (!cur_open) {
            cur_open = true; cur_c = u8(code); cur_len = 1;
            cur_h = p; cur_t = p; cur_top = h; cur_interior = INF;
        } else if (code == cur_c) {
            ++cur_len; cur_t = p; cur_interior = std::min(cur_interior, h);
        } else {
            close_run(true);
            cur_open = true; cur_c = u8(code); cur_len = 1;
            cur_h = p; cur_t = p; cur_top = h; cur_interior = INF;
        }
        ++rows_seen;
    }
    CFrag finish() {
        if (end_open) {
            check(cur_open, "carry-free open local fragment has no open run");
            record_run_fields();
        } else if (cur_open) {
            close_run(true);
        }
        check(rows_seen == frag.h.row_count, "carry-free local fragment row count: " +
              num(rows_seen) + " != " + num(frag.h.row_count));
        finish_block();
        frag.h.local_runs = local_run_idx + (end_open ? 1 : 0);
        check(frag.h.local_runs > 0, "carry-free local fragment has no runs");
        check(frag.h.first_run_len > 0 && frag.h.last_run_len > 0,
              "carry-free local fragment missing boundary run fields");
        u64 block_runs = 0;
        for (const auto& b : frag.blocks) block_runs += b.d.run_count;
        check(block_runs == local_run_idx, "carry-free local block run coverage");
        frag.h.first_code = first_code; frag.h.last_code = last_code;
        frag.h.first_byte = first_byte; frag.h.last_byte = last_byte;
        frag.h.m11_count = frag.m11.size();
        frag.h.block_count = frag.blocks.size();
        frag.h.header_bytes = sizeof(CFHeaderDisk);
        return std::move(frag);
    }
};

struct BitReader {
    const u8* data = nullptr;
    u64 nbits = 0, pos = 0;
    bool bit() {
        check(pos < nbits, "carry-free m1 bitstream overrun");
        const u64 byte = pos >> 3;
        const unsigned off = unsigned(pos & 7);
        ++pos;
        return ((data[byte] >> off) & 1) != 0;
    }
};

struct HuffDec {
    std::array<u64,64> min_code{};
    std::array<unsigned,64> count{};
    std::array<std::vector<unsigned>,64> syms;
    unsigned max_len = 0;
    explicit HuffDec(const M1Code& h) {
        std::array<std::vector<std::pair<u64,unsigned>>,64> tmp;
        for (unsigned c = 0; c < 256; ++c) {
            const unsigned l = unsigned(h.lens[c]);
            check(l >= 1 && l < 64, "carry-free m1 codebook length");
            tmp[l].push_back({h.codes[c], c});
            max_len = std::max(max_len, l);
        }
        for (unsigned l = 1; l < 64; ++l) {
            if (tmp[l].empty()) continue;
            std::sort(tmp[l].begin(), tmp[l].end());
            min_code[l] = tmp[l][0].first;
            count[l] = unsigned(tmp[l].size());
            for (const auto& p : tmp[l]) syms[l].push_back(p.second);
        }
    }
    unsigned next(BitReader& br) const {
        u64 val = 0;
        for (unsigned l = 1; l <= max_len; ++l) {
            val = (val << 1) | u64(br.bit());
            if (count[l] && val >= min_code[l] && val - min_code[l] < count[l])
                return syms[l][size_t(val - min_code[l])];
        }
        check(false, "carry-free m1 head code not decodable");
        return 0;
    }
};

static u64 read_gamma(BitReader& br) {
    unsigned zeros = 0;
    while (!br.bit()) {
        ++zeros;
        check(zeros < 64, "carry-free m1 gamma code overrun");
    }
    u64 v = 1;
    for (unsigned i = 0; i < zeros; ++i) v = (v << 1) | u64(br.bit());
    return v;
}

struct ResolveStats {
    u64 local_bytes = 0, canonical_bytes = 0, all_tail_bytes = 0;
    u64 local_runs = 0, runs = 0, m11 = 0, m12 = 0, m13 = 0, blocks = 0;
};

struct OpenState {
    bool open = false;
    u64 code = 0, len = 0, h = 0, t = 0, top = 0, interior = INF, start_row = 0;
};

static u64 canonical_frag_bytes(const Frag& f) {
    u64 n = sizeof(FragHeader);
    for (const auto& b : f.blocks)
        n += sizeof(BlockFragDisk) + b.heads.size() + b.lengths.size();
    n += f.m11.size() * 8 + f.m12.size() * 8 +
         sizeof(M13StageDirDisk) + f.m13_total() * sizeof(M13FinalDisk);
    return n;
}

// Resolve local fragments into canonical range fragments.  `carry_check`, when
// supplied, is the composer's independently derived carry state; every field
// the resolver derives is cross-checked against it (disagreement is a named
// refusal).
static std::vector<Frag> resolve(const std::vector<CFrag>& local,
                                 const CorpusCodes& cc, unsigned sa_stride,
                                 u64 total_rows,
                                 const std::vector<CarryIn>* carry_check,
                                 ResolveStats* stats = nullptr) {
    check(!local.empty(), "carry-free resolve: no local fragments");
    check(sa_stride < 63, "carry-free resolve sa stride");
    const u64 stride = 1ull << sa_stride;
    const M1Code code = canonical_huffman_m1(cc.freq);
    const HuffDec huff(code);
    std::vector<Frag> out;
    out.reserve(local.size());
    ResolveStats st;
    u64 row_cursor = 0, run_cursor = 0;
    OpenState open;
    bool prev_end_open = false;
    std::array<u64,256> occ{}, cum{}, lastSample{}, lastSampleOcc{};
    const u64 K = local.size();
    for (u64 g = 0; g < K; ++g) {
        const CFrag& cf = local[size_t(g)];
        check(memcmp(cf.h.magic, CF_MAGIC, 8) == 0 && cf.h.version == CF_VERSION,
              "carry-free fragment magic/version at range " + num(g));
        check(cf.h.range_id == g, "carry-free fragment range ids are not contiguous");
        check(cf.h.row_count > 0, "carry-free empty fragment range " + num(g));
        check(cf.h.row_base == row_cursor,
              "carry-free fragment row base discontinuity at range " + num(g));
        const bool start_open = prev_end_open;
        const bool end_open = (g + 1 < K) &&
            (cf.h.last_byte == local[size_t(g + 1)].h.first_byte);
        if (end_open) {
            check(cf.h.last_code == local[size_t(g + 1)].h.first_code,
                  "carry-free seam code continuation mismatch at range " + num(g));
        } else if (g + 1 < K) {
            check(cf.h.last_byte != local[size_t(g + 1)].h.first_byte,
                  "carry-free fresh boundary bytes are equal at range " + num(g));
            check(cf.h.last_code != local[size_t(g + 1)].h.first_code,
                  "carry-free fresh boundary codes are equal at range " + num(g));
        }
        check(cf.h.local_runs > 0, "carry-free local run count is zero at range " + num(g));
        const u64 closed_g = cf.h.local_runs - (end_open ? 1 : 0);
        check(open.open == start_open,
              "carry-free open run continuity at range " + num(g));
        if (start_open) {
            check(cf.h.first_code == open.code,
                  "carry-free open run code mismatch at range " + num(g));
            check(open.start_row + open.len == cf.h.row_base,
                  "carry-free open run row extent mismatch at range " + num(g));
        }
        const u64 first_run_row = start_open ? open.start_row : cf.h.row_base;
        // Snapshot the composed carry state for the post-derivation check.
        std::array<u64,256> occ0 = occ, cum0 = cum;
        std::array<u64,256> lastSample0 = lastSample, lastSampleOcc0 = lastSampleOcc;
        if (carry_check && g < carry_check->size()) {
            const CarryIn& ci = (*carry_check)[size_t(g)];
            check(ci.run_base == run_cursor,
                  "carry-free run base disagrees with composed carry at range " + num(g));
            check(ci.idx_row == first_run_row,
                  "carry-free run start row disagrees with composed carry at range " + num(g));
            check(ci.open == start_open,
                  "carry-free open flag disagrees with composed carry at range " + num(g));
            if (start_open) {
                check(ci.c == open.code && ci.len == open.len && ci.h == open.h &&
                      ci.t == open.t && ci.top == open.top && ci.interior == open.interior &&
                      ci.start_row == open.start_row,
                      "carry-free open fields disagree with composed carry at range " + num(g));
            }
            check(ci.occ == occ0 && ci.cum == cum0 && ci.lastSample == lastSample0 &&
                  ci.lastSampleOcc == lastSampleOcc0,
                  "carry-free sample state disagrees with composed carry at range " + num(g));
        }
        Frag f;
        f.h = FragHeader{};
        std::memcpy(f.h.magic, FRAG_MAGIC, 8);
        f.h.version = FRAG_VERSION;
        f.h.sa_stride = sa_stride;
        f.h.range_id = g;
        f.h.row_base = cf.h.row_base;
        f.h.row_count = cf.h.row_count;
        f.h.run_base = run_cursor;
        f.h.first_run_row = first_run_row;
        f.h.row_at_start = first_run_row;
        f.h.start_open_flag = start_open ? 1 : 0;
        if (start_open) {
            f.h.start_open_code = open.code;
            f.h.start_open_len = open.len;
            f.h.start_open_tail = open.t;
            f.h.start_open_start_row = open.start_row;
            f.h.start_open_h = open.h;
            f.h.start_open_top = open.top;
            f.h.start_open_interior = open.interior;
        }
        u64 sample_row = first_run_row;
        u64 block_index = ~0ull, block_first = 0, block_runs = 0;
        BitsOut bheads, blengths;
        auto finish_block = [&] {
            if (block_index == ~0ull) return;
            BlockFrag b;
            b.d.block_index = block_index;
            b.d.first_run = block_first;
            b.d.run_count = block_runs;
            b.d.heads_nbits = bheads.bitPos; b.d.lengths_nbits = blengths.bitPos;
            b.heads = bits_snapshot(bheads); b.lengths = bits_snapshot(blengths);
            b.d.heads_bytes = b.heads.size(); b.d.lengths_bytes = b.lengths.size();
            check(b.d.run_count > 0, "carry-free empty canonical block segment");
            f.blocks.push_back(std::move(b));
            bheads = BitsOut(); blengths = BitsOut();
            block_index = ~0ull; block_runs = 0;
        };
        u64 local_run_seen = 0;
        for (const auto& blk : cf.blocks) {
            check(blk.d.first_local_run == local_run_seen,
                  "carry-free local block first run discontinuity at range " + num(g));
            check(blk.d.run_count > 0, "carry-free empty local block at range " + num(g));
            BitReader hbr{blk.heads.data(), blk.d.heads_nbits, 0};
            BitReader lbr{blk.lengths.data(), blk.d.lengths_nbits, 0};
            for (u64 i = 0; i < blk.d.run_count; ++i) {
                const unsigned c = huff.next(hbr);
                const u64 len = read_gamma(lbr);
                check(len > 0, "carry-free local run length is zero at range " + num(g));
                const u64 j = local_run_seen++;
                check(j < closed_g, "carry-free local block run count exceeds closed runs at range " + num(g));
                u64 mcode = c, mlen = len;
                if (j == 0 && start_open) {
                    check(c == open.code, "carry-free continued first run code mismatch at range " + num(g));
                    mlen = open.len + len;
                }
                const u64 k = run_cursor + j;
                if (k % PF_RUNSTART_STRIDE == 0) f.m12.push_back({k, sample_row});
                if (occ[mcode] % PF_RUNDIR_OCC == 0 ||
                    k - lastSample[mcode] >= PF_RUNDIR_GAP) {
                    auto& v = f.m13[mcode];
                    if (v.empty()) {
                        f.m13_first_occ[mcode] = occ[mcode];
                    } else {
                        const u64 gap = occ[mcode] - lastSampleOcc[mcode];
                        check(gap > 0 && gap <= PF_RUNDIR_OCC,
                              "carry-free m13 occurrence gap at range " + num(g));
                        v.back().stride = gap;
                    }
                    v.push_back({cum[mcode], k, 0});
                    f.m13_last_occ[mcode] = occ[mcode];
                    lastSample[mcode] = k; lastSampleOcc[mcode] = occ[mcode];
                }
                if (block_index != k / BLOCK_RUNS) {
                    finish_block();
                    block_index = k / BLOCK_RUNS; block_first = k; block_runs = 0;
                }
                Blocks::encode_run(code, bheads, blengths, u8(mcode), mlen);
                ++block_runs;
                sample_row += mlen; cum[mcode] += mlen; ++occ[mcode];
                ++f.h.code_runs[mcode];
            }
            check(hbr.pos == blk.d.heads_nbits && lbr.pos == blk.d.lengths_nbits,
                  "carry-free local block bitstream length mismatch at range " + num(g));
        }
        check(local_run_seen == closed_g,
              "carry-free local closed run count mismatch at range " + num(g));
        // Open-run state and canonical open fields.
        if (end_open) {
            OpenState nxt;
            nxt.open = true;
            if (start_open && cf.h.local_runs == 1) {
                check(cf.h.last_code == open.code,
                      "carry-free continued open run code mismatch at range " + num(g));
                nxt.code = open.code;
                nxt.len = open.len + cf.h.last_run_len;
                nxt.h = open.h;
                nxt.t = cf.h.last_run_t;
                nxt.top = open.top;
                nxt.interior = std::min(open.interior,
                    std::min(cf.h.last_run_top, cf.h.last_run_interior));
                nxt.start_row = open.start_row;
            } else {
                nxt.code = cf.h.last_code;
                nxt.len = cf.h.last_run_len;
                nxt.h = cf.h.last_run_h;
                nxt.t = cf.h.last_run_t;
                nxt.top = cf.h.last_run_top;
                nxt.interior = cf.h.last_run_interior;
                nxt.start_row = cf.h.row_base + cf.h.row_count - cf.h.last_run_len;
            }
            check(sample_row + nxt.len == cf.h.row_base + cf.h.row_count,
                  "carry-free open run does not reach the range row end at range " + num(g));
            f.h.open_flag = 1;
            f.h.open_code = nxt.code;
            f.h.open_len = nxt.len;
            f.h.open_tail = nxt.t;
            f.h.open_start_row = nxt.start_row;
            f.h.open_h = nxt.h;
            f.h.open_top = nxt.top;
            f.h.open_interior = nxt.interior;
            open = nxt;
        } else {
            check(sample_row == cf.h.row_base + cf.h.row_count,
                  "carry-free closed range does not reach its row end: sample_row=" +
                  num(sample_row) + " end=" + num(cf.h.row_base + cf.h.row_count));
            f.h.open_flag = 0;
            open = OpenState{};
        }
        // m11: phase-resolved local samples, shifted by the derived run base.
        check(cf.h.has_phase != 0,
              "carry-free m11 phase missing at range " + num(g) +
              ": an unknown-phase bounded fragment cannot emit m11 (retaining all local tails is 8*local_runs bytes)");
        const u64 want_phase = run_cursor % stride;
        check(cf.h.phase == want_phase,
              "carry-free m11 phase mismatch at range " + num(g) + ": local=" +
              num(cf.h.phase) + " derived=" + num(want_phase));
        u64 want11 = 0;
        for (u64 j = 0; j < closed_g; ++j)
            if (((run_cursor + j) % stride) == 0) ++want11;
        check(cf.m11.size() == want11,
              "carry-free m11 sample count mismatch at range " + num(g) + ": local=" +
              num(cf.m11.size()) + " expected=" + num(want11));
        u64 prev_local = 0;
        bool have_prev = false;
        for (const auto& m : cf.m11) {
            check(m.local_run < closed_g, "carry-free m11 local run out of range at range " + num(g));
            check((run_cursor + m.local_run) % stride == 0,
                  "carry-free m11 sample grid mismatch at range " + num(g));
            if (have_prev) check(m.local_run > prev_local,
                  "carry-free m11 local run order at range " + num(g));
            have_prev = true; prev_local = m.local_run;
            f.m11.push_back({run_cursor + m.local_run, m.tail});
        }
        finish_block();
        f.h.runs_closed = closed_g;
        f.h.block_count = f.blocks.size();
        f.h.m11_count = f.m11.size();
        f.h.m12_count = f.m12.size();
        f.h.m13_count = f.m13_total();
        st.local_bytes += cf.bytes();
        st.local_runs += cf.h.local_runs;
        st.all_tail_bytes += cf.h.local_runs * 8;
        st.canonical_bytes += canonical_frag_bytes(f);
        st.runs += closed_g;
        st.m11 += f.m11.size();
        st.m12 += f.m12.size();
        st.m13 += f.h.m13_count;
        st.blocks += f.blocks.size();
        out.push_back(std::move(f));
        run_cursor += closed_g;
        row_cursor += cf.h.row_count;
        prev_end_open = end_open;
    }
    check(row_cursor == total_rows, "carry-free fragments cover " + num(row_cursor) +
          " rows, expected " + num(total_rows));
    check(!prev_end_open, "carry-free corpus ends inside an open local run");
    check(run_cursor > 0, "carry-free fragments contain no runs");
    if (stats) *stats = st;
    return out;
}

} // namespace carry_free

struct AssemblyResult {
    u64 runs = 0, rows = 0;
    std::vector<u64> m11;
    std::vector<u64> m12;
    std::array<std::vector<u64>,256> dir_run, dir_cum;
    std::array<std::vector<uint16_t>,256> dir_stride;
    std::array<u64,256> occ{}, last_sample_occ{};
    std::vector<std::array<u64,2>> directory;
    std::vector<u8> payload;
    u64 payload_bytes = 0;
    u64 concat_blocks = 0, concat_max_queue = 0;
    u64 slice_desc = 0, slice_marks = 0, slice_emit = 0, slice_successor_probes = 0;
    u64 slice_run_probes = 0, slice_run_ranks = 0, slice_seed_rows = 0, slice_seed_desc = 0;
    u64 slice_index_builds = 0, slice_index_rows = 0, slice_index_marks = 0, slice_index_bytes = 0;
    int concat_lanes = 1;
    double concat_encode_s = 0, concat_wait_s = 0;
    double concat_ingest_s = 0, concat_drain_s = 0, concat_finalize_s = 0, concat_sample_s = 0;
    double route_view_s = 0, route_census_s = 0, route_plan_s = 0, route_encode_s = 0;
    double route_fsync_s = 0, route_other_s = 0, route_cpu_s = 0;
    double wires_lane_cpu_s = 0, replay_lane_cpu_s = 0;
    double section_compare_s = 0, full_compare_s = 0;
};

static void m13_append_code_entries(AssemblyResult& a, unsigned c,
                                    const std::vector<M13FinalDisk>& v,
                                    u64 first_occ, u64 last_occ,
                                    u64 run_at, u64 total_runs_c,
                                    const std::string& ctx) {
    if (v.empty()) return;
    check(first_occ <= last_occ && last_occ < total_runs_c, ctx + " occ range");
    u64 occ = first_occ;
    for (size_t j = 0; j < v.size(); ++j) {
        const M13FinalDisk& s = v[j];
        check(s.run < run_at, ctx + " run range");
        check(occ < total_runs_c, ctx + " occ range");
        if (!a.dir_run[c].empty()) {
            check(s.run > a.dir_run[c].back(), ctx + " order");
            check(occ > a.last_sample_occ[c], ctx + " order");
            check(occ - a.last_sample_occ[c] <= PF_RUNDIR_OCC, ctx + " occurrence gap");
            a.dir_stride[c].back() = uint16_t(occ - a.last_sample_occ[c]);
        } else {
            check(occ <= PF_RUNDIR_OCC, ctx + " first occurrence gap");
        }
        a.dir_run[c].push_back(s.run);
        a.dir_cum[c].push_back(s.cum);
        a.dir_stride[c].push_back(0);
        a.last_sample_occ[c] = occ;
        if (j + 1 < v.size()) {
            check(s.stride > 0 && s.stride <= PF_RUNDIR_OCC, ctx + " staged stride");
            occ += s.stride;
        } else {
            check(s.stride == 0, ctx + " staged tail stride");
            check(occ == last_occ, ctx + " staged tail occ");
        }
    }
}

static u64 m13_finish_assembly(AssemblyResult& a,
                               const std::array<u64,256>& code_runs,
                               const std::string& ctx) {
    u64 total_entries = 0;
    for (unsigned c = 0; c < 256; ++c) {
        const u64 total = code_runs[c];
        const bool have = !a.dir_run[c].empty();
        check((total != 0) == have, ctx + " presence");
        if (have) check(total - a.last_sample_occ[c] <= PF_RUNDIR_OCC, ctx + " final gap");
        a.occ[c] = total;
        if (!have) a.last_sample_occ[c] = 0;
        total_entries += a.dir_run[c].size();
    }
    return total_entries;
}

static AssemblyResult assemble_sections(const std::vector<Frag>& fragments,
                                        u64 n, unsigned sa_stride) {
    check(!fragments.empty(), "no fragments");
    AssemblyResult a;
    std::vector<const Frag*> fs;
    for (const auto& f : fragments) fs.push_back(&f);
    std::sort(fs.begin(), fs.end(), [](const Frag* x, const Frag* y) {
        return x->h.range_id < y->h.range_id;
    });
    u64 row_at = 0, run_at = 0;
    const Frag* prev = nullptr;
    std::vector<const BlockFrag*> block_refs;
    std::vector<M11Disk> m11; std::vector<M12Disk> m12;
    std::array<u64,256> code_runs{};
    for (size_t i = 0; i < fs.size(); ++i) {
        const Frag& f = *fs[i];
        check(f.h.range_id == i, "fragment range ids are not contiguous");
        check(f.h.row_base == row_at, "fragment row base discontinuity at range " + num(i));
        check(f.h.run_base == run_at, "fragment run base discontinuity at range " + num(i));
        check(f.h.row_at_start == f.h.first_run_row,
              "fragment first-run/row-at-start disagreement at range " + num(i));
        if (f.h.start_open_flag)
            check(f.h.first_run_row <= f.h.row_base, "open run starts after its range");
        else
            check(f.h.first_run_row == f.h.row_base, "fresh fragment starts mid-run");
        if (prev) {
            if (prev->h.open_flag) {
                check(f.h.start_open_flag, "range does not inherit the previous open run");
                check(f.h.start_open_code == prev->h.open_code &&
                      f.h.start_open_len == prev->h.open_len &&
                      f.h.start_open_tail == prev->h.open_tail &&
                      f.h.start_open_start_row == prev->h.open_start_row,
                      "open carry mismatch at range " + num(i));
                check(f.h.run_base == prev->h.run_base + prev->h.runs_closed,
                      "open run global index mismatch at range " + num(i));
            } else {
                check(!f.h.start_open_flag, "range starts open after a fresh boundary");
                check(f.h.run_base == prev->h.run_base + prev->h.runs_closed,
                      "fresh run base mismatch at range " + num(i));
            }
        }
        row_at += f.h.row_count; run_at += f.h.runs_closed;
        for (unsigned c = 0; c < 256; ++c) code_runs[c] += f.h.code_runs[c];
        for (const auto& b : f.blocks) block_refs.push_back(&b);
        m11.insert(m11.end(), f.m11.begin(), f.m11.end());
        m12.insert(m12.end(), f.m12.begin(), f.m12.end());
        prev = &f;
    }
    check(row_at == n, "fragments cover " + num(row_at) + " rows, expected " + num(n));
    check(!prev->h.open_flag, "corpus ends inside an open fragment run");
    check(run_at > 0, "fragments contain no runs");
    a.runs = run_at; a.rows = row_at;

    // m1: fragments are range-ordered, so their block segment references are
    // already in canonical (block_index, first_run) order; the loop below
    // asserts that continuity instead of sorting.
    const u64 block_count = (run_at + BLOCK_RUNS - 1) / BLOCK_RUNS;
    size_t bi = 0;
    for (u64 b = 0; b < block_count; ++b) {
        const u64 begin = b * BLOCK_RUNS, end = std::min(run_at, begin + BLOCK_RUNS);
        u64 at = begin;
        BitsOut heads, lengths;
        while (bi < block_refs.size() && block_refs[bi]->d.block_index == b) {
            const BlockFrag& s = *block_refs[bi++];
            check(s.d.first_run == at, "m1 block " + num(b) + " segment starts at run " +
                  num(s.d.first_run) + ", expected " + num(at));
            append_bits(heads, s.heads, s.d.heads_nbits);
            append_bits(lengths, s.lengths, s.d.lengths_nbits);
            at += s.d.run_count;
        }
        check(at == end, "m1 block " + num(b) + " covers " + num(at - begin) +
              " runs, expected " + num(end - begin));
        check(bi == block_refs.size() || block_refs[bi]->d.block_index > b,
              "m1 block segments out of order");
        Blocks::encode_block(heads, lengths, a.payload, a.directory, a.payload_bytes);
    }
    check(bi == block_refs.size(), "fragment block indices exceed canonical run count");

    // m11: exact global sparse-tail sample set.
    const u64 stride = 1ULL << sa_stride;
    const u64 want11 = (run_at + stride - 1) / stride;
    check(m11.size() == want11, "m11 sample count " + num(m11.size()) +
          " != " + num(want11));
    for (u64 i = 0; i < want11; ++i) {
        check(m11[size_t(i)].run == i * stride, "m11 sample run grid");
        a.m11.push_back(m11[size_t(i)].tail);
    }

    // m12: exact global run-start sample set, including row zero.
    const u64 want12 = (run_at + PF_RUNSTART_STRIDE - 1) / PF_RUNSTART_STRIDE;
    check(m12.size() == want12, "m12 sample count " + num(m12.size()) +
          " != " + num(want12));
    for (u64 i = 0; i < want12; ++i) {
        check(m12[size_t(i)].run == i * PF_RUNSTART_STRIDE, "m12 sample run grid");
        check(m12[size_t(i)].row < n, "m12 run-start row outside corpus");
        a.m12.push_back(m12[size_t(i)].row);
    }

    // m13: the fragments stage the final 24-byte per-code streams; patch each
    // range's last stride at the next same-code occurrence and close the final
    // occurrence against the code's total run count here.
    u64 m13_records = 0;
    for (const Frag* fp : fs) {
        m13_records += fp->h.m13_count;
        for (unsigned c = 0; c < 256; ++c)
            m13_append_code_entries(a, c, fp->m13[c], fp->m13_first_occ[c],
                                    fp->m13_last_occ[c], run_at, code_runs[c],
                                    "m13 sample");
    }
    u64 m13_total = m13_finish_assembly(a, code_runs, "m13 sample");
    check(m13_total == m13_records, "m13 grouping count");
    return a;
}

static double now_s();

struct BlockTask {
    u64 block_index = 0, first_run = 0, run_count = 0;
    BitsOut heads, lengths;
    // Complete canonical block already in final padded payload form: assembly
    // copies it straight to the container without bit concatenation/re-encode.
    bool finalized = false;
    std::vector<u8> final_payload;
    std::array<u64,2> final_directory{};
};
struct BlockResult {
    u64 block_index = ~0ull;
    std::vector<u8> payload;
    std::vector<std::array<u64,2>> directory;
};

// Bounded producer/consumer block encoder.  Fragment bitstreams are ingested
// once; only completed canonical blocks and the resulting payload are kept.
class BlockEncoderPool {
public:
    BlockEncoderPool(int lanes, u64 capacity)
        : lanes_(std::max(1, lanes)), capacity_(capacity), results_(capacity) {
        for (int t = 0; t < lanes_; ++t) workers_.emplace_back([this, t] { run(t); });
    }
    void submit(std::unique_ptr<BlockTask> task) {
        std::unique_lock<std::mutex> lock(mu_);;
        cv_space_.wait(lock, [&] { return queue_.size() < size_t(lanes_ * 2); });
        max_queue_ = std::max<u64>(max_queue_, queue_.size() + 1);
        queue_.push_back(std::move(task));
        cv_.notify_one();
    }
    void finish() {
        {
            std::lock_guard<std::mutex> lock(mu_);
            done_ = true;
        }
        cv_.notify_all();
        for (auto& t : workers_) t.join();
        joined_ = true;
        if (error_) std::rethrow_exception(error_);
    }
    ~BlockEncoderPool() {
        if (joined_) return;
        {
            std::lock_guard<std::mutex> lock(mu_);
            done_ = true;
        }
        cv_.notify_all();
        for (auto& t : workers_) if (t.joinable()) t.join();
    }
    std::vector<BlockResult> results_;
    std::atomic<u64> blocks_{0};
    u64 max_queue_ = 0;
    double encode_s_ = 0, wait_s_ = 0;
private:
    int lanes_;
    u64 capacity_;
    std::mutex mu_;
    std::condition_variable cv_, cv_space_;
    std::deque<std::unique_ptr<BlockTask>> queue_;
    bool done_ = false;
    std::vector<std::thread> workers_;
    std::exception_ptr error_;
    bool joined_ = false;
    void run(int t) {
        double encode = 0, wait = 0;
        for (;;) {
            std::unique_ptr<BlockTask> task;
            {
                std::unique_lock<std::mutex> lock(mu_);
                const double w0 = now_s();
                cv_.wait(lock, [&] { return done_ || !queue_.empty(); });
                wait += now_s() - w0;
                if (queue_.empty()) {
                    if (done_) break;
                    continue;
                }
                task = std::move(queue_.front()); queue_.pop_front();
                cv_space_.notify_one();
            }
            const double e0 = now_s();
            try {
                check(task->block_index < capacity_, "block index exceeds capacity");
                BlockResult r;
                r.block_index = task->block_index;
                u64 payload = 0;
                Blocks::encode_block(task->heads, task->lengths, r.payload,
                                     r.directory, payload);
                check(r.directory.size() == 1, "block encoder directory shape");
                results_[task->block_index] = std::move(r);
                blocks_.fetch_add(1, std::memory_order_relaxed);
            } catch (...) {
                std::lock_guard<std::mutex> lock(mu_);
                if (!error_) error_ = std::current_exception();
            }
            encode += now_s() - e0;
        }
        encode_[t] = encode; wait_[t] = wait;
    }
public:
    std::vector<double> encode_, wait_;
    void init_stats() { encode_.assign(lanes_, 0); wait_.assign(lanes_, 0); }
};

// Stream fragment files one at a time, hand completed canonical blocks to a
// bounded encoder pool, and retain only encoded payload/results plus the final
// sample directories.  No range's block/sample vectors survive its turn.
static AssemblyResult assemble_sections_stream(const std::vector<std::string>& paths,
                                               u64 n, unsigned sa_stride,
                                               int lanes) {
    AssemblyResult a;
    const double t_ingest0 = now_s();
    u64 row_at = 0, run_at = 0;
    FragHeader prev{}; bool have_prev = false;
    std::array<u64,256> code_runs{};
    std::vector<M11Disk> m11; std::vector<M12Disk> m12;
    struct StagedM13Chunk {
        std::vector<M13FinalDisk> entries;
        u64 first_occ = 0, last_occ = 0;
    };
    std::array<std::vector<StagedM13Chunk>,256> per;
    u64 m13_records = 0;
    const u64 capacity = n / BLOCK_RUNS + 2;
    BlockEncoderPool pool(std::max(1, lanes), capacity);
    pool.init_stats();
    std::unique_ptr<BlockTask> cur;
    u64 max_block = 0;
    auto submit_current = [&] {
        if (!cur) return;
        max_block = std::max(max_block, cur->block_index);
        pool.submit(std::move(cur));
    };
    for (size_t i = 0; i < paths.size(); ++i) {
        Frag f = Frag::read(paths[i]);
        check(f.h.range_id == i, "stream fragment range id");
        check(f.h.row_base == row_at, "stream fragment row base");
        check(f.h.run_base == run_at, "stream fragment run base");
        check(f.h.row_at_start == f.h.first_run_row,
              "stream fragment first-run/row-at-start");
        if (f.h.start_open_flag)
            check(f.h.first_run_row <= f.h.row_base, "stream open run starts after range");
        else
            check(f.h.first_run_row == f.h.row_base, "stream fresh fragment starts mid-run");
        if (have_prev) {
            if (prev.open_flag) {
                check(f.h.start_open_flag, "stream open run not inherited");
                check(f.h.start_open_code == prev.open_code &&
                      f.h.start_open_len == prev.open_len &&
                      f.h.start_open_tail == prev.open_tail &&
                      f.h.start_open_start_row == prev.open_start_row,
                      "stream open carry mismatch");
            } else {
                check(!f.h.start_open_flag, "stream fresh boundary starts open");
            }
            check(f.h.run_base == prev.run_base + prev.runs_closed,
                  "stream run base continuity");
        }
        row_at += f.h.row_count; run_at += f.h.runs_closed;
        for (unsigned c = 0; c < 256; ++c) code_runs[c] += f.h.code_runs[c];
        m11.insert(m11.end(), f.m11.begin(), f.m11.end());
        m12.insert(m12.end(), f.m12.begin(), f.m12.end());
        m13_records += f.h.m13_count;
        for (unsigned c = 0; c < 256; ++c) {
            if (f.m13[c].empty()) continue;
            StagedM13Chunk chunk;
            chunk.entries = std::move(f.m13[c]);
            chunk.first_occ = f.m13_first_occ[c];
            chunk.last_occ = f.m13_last_occ[c];
            per[c].push_back(std::move(chunk));
        }
        for (const auto& b : f.blocks) {
            if (cur && cur->block_index != b.d.block_index) {
                check(b.d.block_index > cur->block_index &&
                      cur->run_count == BLOCK_RUNS,
                      "stream partial block before next block");
                submit_current();
            }
            if (!cur) {
                cur = std::make_unique<BlockTask>();
                cur->block_index = b.d.block_index;
                cur->first_run = b.d.first_run;
            }
            check(cur->block_index == b.d.block_index &&
                  cur->first_run + cur->run_count == b.d.first_run,
                  "stream block segment continuity");
            append_bits(cur->heads, b.heads, b.d.heads_nbits);
            append_bits(cur->lengths, b.lengths, b.d.lengths_nbits);
            cur->run_count += b.d.run_count;
            check(cur->run_count <= BLOCK_RUNS, "stream block overflow");
            if (cur->run_count == BLOCK_RUNS) submit_current();
        }
        prev = f.h; have_prev = true;
    }
    check(have_prev && row_at == n, "stream fragment row coverage");
    check(!prev.open_flag, "stream ends with open run");
    check(run_at > 0, "stream has no runs");
    submit_current();
    const double t_ingest1 = now_s();
    pool.finish();
    const double t_drain1 = now_s();
    for (double v : pool.encode_) a.concat_encode_s += v;
    for (double v : pool.wait_) a.concat_wait_s += v;
    a.concat_blocks = pool.blocks_;
    a.concat_max_queue = pool.max_queue_;
    a.concat_lanes = lanes;
    a.concat_ingest_s = t_ingest1 - t_ingest0;
    a.concat_drain_s = t_drain1 - t_ingest1;
    a.runs = run_at; a.rows = row_at;
    const u64 block_count = (run_at + BLOCK_RUNS - 1) / BLOCK_RUNS;
    check(a.concat_blocks == block_count, "stream encoded block count");
    const double t_finalize0 = now_s();
    for (u64 b = 0; b < block_count; ++b) {
        BlockResult& r = pool.results_[b];
        check(r.block_index == b && r.directory.size() == 1,
              "stream missing encoded block " + num(b));
        for (auto d : r.directory) {
            d[0] += a.payload_bytes;
            a.directory.push_back(d);
        }
        a.payload.insert(a.payload.end(), r.payload.begin(), r.payload.end());
        a.payload_bytes += r.payload.size();
        std::vector<u8>().swap(r.payload);
        std::vector<std::array<u64,2>>().swap(r.directory);
    }
    const double t_sample0 = now_s();
    a.concat_finalize_s = t_sample0 - t_finalize0;

    const u64 stride = 1ULL << sa_stride;
    const u64 want11 = (run_at + stride - 1) / stride;
    check(m11.size() == want11, "stream m11 sample count");
    for (u64 i = 0; i < want11; ++i) {
        check(m11[size_t(i)].run == i * stride, "stream m11 grid");
        a.m11.push_back(m11[size_t(i)].tail);
    }
    const u64 want12 = (run_at + PF_RUNSTART_STRIDE - 1) / PF_RUNSTART_STRIDE;
    check(m12.size() == want12, "stream m12 sample count");
    for (u64 i = 0; i < want12; ++i) {
        check(m12[size_t(i)].run == i * PF_RUNSTART_STRIDE, "stream m12 grid");
        check(m12[size_t(i)].row < n, "stream m12 row range");
        a.m12.push_back(m12[size_t(i)].row);
    }
    for (unsigned c = 0; c < 256; ++c)
        for (const auto& chunk : per[c])
            m13_append_code_entries(a, c, chunk.entries, chunk.first_occ,
                                    chunk.last_occ, run_at, code_runs[c],
                                    "stream m13");
    u64 m13_total = m13_finish_assembly(a, code_runs, "stream m13");
    check(m13_total == m13_records, "stream m13 count");
    a.concat_sample_s = now_s() - t_sample0;
    return a;
}

static void write_tail_members(ContainerOut& out, const CorpusCodes& codes,
                               unsigned sa_stride, u64 n, u64 runs,
                               const std::vector<u64>& m11,
                               StreamRunIndex& samples) {
    out.begin(4,4,0); out.num(0x434e4158,4); out.num(0);
    out.begin(7,7,256); out.write(codes.map, sizeof(codes.map));
    out.begin(10,110,runs);
    out.begin(11,111,m11.size()); out.num(sa_stride); out.num(m11.size());
    if (!m11.empty()) out.write(m11.data(), 8 * m11.size());
    samples.write(out, runs);
}

static StreamRunIndex assembled_samples(u64 n, const AssemblyResult& a);
static u64 get_le(const u8* p, unsigned n);

static void write_section_container(const std::string& path, const CorpusCodes& codes,
                                    unsigned sa_stride, u64 n,
                                    const AssemblyResult& a) {
    ::unlink(path.c_str()); ::unlink((path + ".partial").c_str());
    ContainerOut out(path, 10, true);
    Blocks blocks(out, codes.freq, sa_stride);
    (void)blocks; // constructor wrote the canonical m1 header/code table
    if (!a.payload.empty()) out.append(a.payload.data(), a.payload.size());
    if (!a.directory.empty()) out.append(a.directory.data(), 16 * a.directory.size());
    out.ms[0].count = a.runs;
    StreamRunIndex samples = assembled_samples(n, a);
    write_tail_members(out, codes, sa_stride, n, a.runs, a.m11, samples);
    out.finish(n, 1, a.runs, 1ull | 8 | 16 | PF_FLAG_M1_BLOCKED | 256 | 512);
}

static StreamRunIndex assembled_samples(u64 n, const AssemblyResult& a) {
    StreamRunIndex samples;
    samples.row = n;
    samples.runStart = a.m12;
    std::copy(a.occ.begin(), a.occ.end(), samples.occ);
    std::copy(a.last_sample_occ.begin(), a.last_sample_occ.end(), samples.lastSampleOcc);
    for (unsigned c = 0; c < 256; ++c) {
        samples.dirRun[c] = a.dir_run[c]; samples.dirCum[c] = a.dir_cum[c];
        samples.dirStride[c] = a.dir_stride[c];
    }
    return samples;
}

// --------------------------------------------------------- M2 streaming assembly
// One-pass-per-artifact streaming assembly used by the production
// assemble-native path.  m1 blocks are encoded in a bounded parallel pool and
// appended directly to the streaming container; m13 samples are counted and
// validated in the fragment pass and written back directly into the output
// member in parallel; chi positions are sorted externally (or in memory when
// they fit the grant), merged twice (count + encode) per range and bit-encoded
// straight into the m5 member.  No corpus-sized anonymous vector is retained.

struct AssemblyProfile {
    u64 runs = 0, rows = 0, blocks = 0, max_queue = 0, lanes = 0;
    u64 payload_bytes = 0, directory_bytes = 0;
    u64 m11_count = 0, m12_count = 0, m13_count = 0;
    u64 m1_direct_blocks = 0, m1_seam_blocks = 0;
    u64 chi_raw = 0, chi_distinct = 0, chi_overlaps = 0;
    u64 chi_runs = 0;
    double header_s = 0, ingest_s = 0, ingest_fill_s = 0;
    double ingest_meta_s = 0, ingest_block_s = 0, ingest_m11_s = 0;
    double ingest_m12_s = 0, ingest_m13_s = 0;
    double encode_s = 0, wait_s = 0, drain_s = 0, m1_dir_s = 0;
    double chi_generate_s = 0, chi_count_s = 0, chi_encode_s = 0;
    double m5_crc_s = 0, m5_pwrite_s = 0, m5_seal_s = 0;
    double m11_s = 0, m12_s = 0, m13_header_s = 0, m13_entries_s = 0;
    double m20_s = 0, m15_s = 0, finish_s = 0, total_s = 0;
};

struct FragMeta {
    FragHeader h{};
    u64 file_bytes = 0;
    u64 m11_off = 0, m12_off = 0, m13_off = 0;
};

// Sequential buffered reader over a fragment payload that also reproduces the
// fragment's FNV-1a checksum over the exact file bytes (header zeroed checksum
// then payload).
struct FragReader {
    int fd = -1;
    std::string path;
    u64 file_bytes = 0, fetched = 0, delivered = 0;
    std::vector<u8> buf;
    size_t bpos = 0, bend = 0;
    u64 fnv_h = 0, want_sum = 0;
    bool verify_fnv = true;
    double fill_s = 0;

    FragReader(int f, const std::string& p, u64 bytes, u64 expected_fnv,
               const FragHeader& header_zeroed, bool fnv_check = true)
        : fd(f), path(p), file_bytes(bytes), buf(1u << 22), want_sum(expected_fnv),
          verify_fnv(fnv_check) {
        check(bytes >= sizeof(FragHeader), p + ": short fragment header");
        fetched = sizeof(FragHeader);
        if (verify_fnv) fnv_h = fnv(&header_zeroed, sizeof(header_zeroed));
    }
    void fill() {
        if (bpos) {
            std::memmove(buf.data(), buf.data() + bpos, bend - bpos);
            bend -= bpos; bpos = 0;
        }
        check(bend < buf.size(), path + ": fragment request exceeds read buffer");
        if (fetched >= file_bytes) return;
        const size_t take = size_t(std::min<u64>(buf.size() - bend, file_bytes - fetched));
        const double t0 = now_s();
        pf_pread_full(fd, buf.data() + bend, take, fetched, "fragment stream");
        fill_s += now_s() - t0;
        if (verify_fnv) fnv_h = fnv(buf.data() + bend, take, fnv_h);
        fetched += take;
        bend += take;
    }
    void ensure(size_t n) {
        while (bend - bpos < n) {
            fill();
            if (bend - bpos < n) check(false, path + ": short fragment payload");
        }
    }
    const u8* take(size_t n) {
        if (!n) return nullptr;
        ensure(n);
        const u8* p = buf.data() + bpos;
        bpos += n; delivered += n;
        return p;
    }
    void copy(void* dst, size_t n) {
        u8* d = static_cast<u8*>(dst);
        while (n) {
            const size_t z = std::min<size_t>(n, 1u << 20);
            std::memcpy(d, take(z), z);
            d += z; n -= z;
        }
    }
    void finish() {
        const u64 payload = file_bytes - sizeof(FragHeader);
        check(delivered == payload, path + ": fragment trailing bytes");
        check(bpos == bend && fetched == file_bytes, path + ": fragment reader coverage");
        if (verify_fnv) check(fnv_h == want_sum, path + ": fragment checksum");
    }
};

// Bounded ordered block pool: workers encode blocks in parallel; the producer
// drains completed results strictly in block-index order into its sink.  Task
// and result slots are fixed rings, so no per-block map/tree allocation is
// made and at most `window` block results are live.
class StreamingBlockPool {
public:
    using Sink = std::function<void(BlockResult&)>;
    StreamingBlockPool(int lanes, size_t window, Sink sink)
        : lanes_(std::max(1, lanes)), window_(std::max<size_t>(4, window)),
          sink_(std::move(sink)), task_slots_(window_),
          result_slots_(window_), result_ready_(window_, false) {
        encode_.assign(size_t(lanes_), 0.0);
        wait_.assign(size_t(lanes_), 0.0);
        workers_.reserve(size_t(lanes_));
        for (int t = 0; t < lanes_; ++t)
            workers_.emplace_back([this, t] { run(t); });
    }
    ~StreamingBlockPool() {
        if (joined_) return;
        {
            std::lock_guard<std::mutex> lock(mu_);
            done_ = true;
        }
        cv_work_.notify_all();
        for (auto& th : workers_) if (th.joinable()) th.join();
    }
    void submit(std::unique_ptr<BlockTask> task) {
        std::unique_lock<std::mutex> lock(mu_);
        for (;;) {
            drain_locked(lock);
            if (error_) std::rethrow_exception(error_);
            if (submitted_ - next_out_ < window_) break;
            cv_done_.wait(lock);
        }
        const size_t slot = size_t(submitted_ % window_);
        task_slots_[slot] = std::move(task);
        ++submitted_;
        max_queue_ = std::max<u64>(max_queue_, submitted_ - next_out_);
        cv_work_.notify_one();
    }
    u64 finish() {
        {
            std::lock_guard<std::mutex> lock(mu_);
            done_ = true;
        }
        cv_work_.notify_all();
        for (auto& th : workers_) if (th.joinable()) th.join();
        joined_ = true;
        std::unique_lock<std::mutex> lock(mu_);
        drain_locked(lock);
        if (error_) std::rethrow_exception(error_);
        check(next_out_ == submitted_, "block pool consumed block count mismatch");
        return next_out_;
    }
    std::vector<double> encode_, wait_;
    std::atomic<u64> blocks_{0};
    u64 max_queue_ = 0;
private:
    int lanes_;
    size_t window_;
    Sink sink_;
    std::mutex mu_;
    std::condition_variable cv_work_, cv_done_;
    std::vector<std::unique_ptr<BlockTask>> task_slots_;
    std::vector<BlockResult> result_slots_;
    std::vector<bool> result_ready_;
    u64 submitted_ = 0, next_out_ = 0, next_work_ = 0;
    bool done_ = false, joined_ = false;
    std::exception_ptr error_;
    std::vector<std::thread> workers_;

    void drain_locked(std::unique_lock<std::mutex>& lock) {
        std::vector<size_t> ready;
        while (result_ready_[size_t(next_out_ % window_)]) {
            const size_t slot = size_t(next_out_ % window_);
            result_ready_[slot] = false;
            ready.push_back(slot);
            ++next_out_;
        }
        if (!ready.empty()) {
            lock.unlock();
            try {
                for (size_t slot : ready) sink_(result_slots_[slot]);
            } catch (...) {
                for (size_t slot : ready) {
                    BlockResult& r = result_slots_[slot];
                    r.block_index = ~0ull; r.payload.clear(); r.directory.clear();
                }
                throw;
            }
            for (size_t slot : ready) {
                BlockResult& r = result_slots_[slot];
                r.block_index = ~0ull; r.payload.clear(); r.directory.clear();
            }
            lock.lock();
        }
        cv_done_.notify_all();
    }
    void run(int t) {
        double encode = 0, wait = 0;
        for (;;) {
            std::unique_ptr<BlockTask> task;
            u64 idx = 0;
            {
                std::unique_lock<std::mutex> lock(mu_);
                const double w0 = now_s();
                cv_work_.wait(lock, [&] { return done_ || next_work_ < submitted_; });
                wait += now_s() - w0;
                if (next_work_ >= submitted_) {
                    if (done_) break;
                    continue;
                }
                idx = next_work_++;
                const size_t slot = size_t(idx % window_);
                task = std::move(task_slots_[slot]);
                check(bool(task), "block pool missing task slot");
            }
            const double e0 = now_s();
            const size_t slot = size_t(idx % window_);
            try {
                BlockResult& r = result_slots_[slot];
                r.block_index = task->block_index;
                r.payload.clear();
                r.directory.clear();
                if (task->finalized) {
                    r.payload = std::move(task->final_payload);
                    r.directory.push_back(task->final_directory);
                } else {
                    u64 payload = 0;
                    Blocks::encode_block(task->heads, task->lengths, r.payload,
                                         r.directory, payload);
                }
                check(r.directory.size() == 1, "block encoder directory shape");
                task.reset();
                blocks_.fetch_add(1, std::memory_order_relaxed);
                std::lock_guard<std::mutex> lock(mu_);
                result_ready_[slot] = true;
            } catch (...) {
                std::lock_guard<std::mutex> lock(mu_);
                if (!error_) error_ = std::current_exception();
            }
            encode += now_s() - e0;
            cv_done_.notify_all();
        }
        encode_[size_t(t)] = encode;
        wait_[size_t(t)] = wait;
    }
};

// Writes a bit-packed range slice directly into its final output byte range.
// Interior bytes are pwritten in bounded chunks (up to buf_cap) and their CRC
// state is accumulated; the first/last span bytes are returned as masked
// contributions for the caller to OR with neighboring ranges.  Memory is O(1)
// with respect to the range bit length.
struct BitBoundary {
    u64 rel = 0;   // byte offset relative to the field start
    u8 value = 0, mask = 0;
};
struct BitSpanResult {
    u64 start_rel = 0;       // relative to field start
    u64 span_bytes = 0;
    u64 mid_rel = 0, mid_len = 0;
    uint32_t mid_crc = 0;    // raw state crc(~0u, middle bytes)
    double pwrite_s = 0;
    std::array<BitBoundary, 2> bd{};
    int nbd = 0;
};
class RangeBitWriter {
public:
    RangeBitWriter(int fd, u64 field_abs, u64 field_bytes,
                   u64 bit_off, u64 bit_len, size_t buf_cap = 1u << 18)
        : fd_(fd), field_abs_(field_abs), field_bytes_(field_bytes),
          bit_off_(bit_off), bit_len_(bit_len), buf_cap_(buf_cap) {
        span_start_ = bit_off_ / 8;
        sb_ = unsigned(bit_off_ % 8);
        span_bytes_ = bit_len_ ? (u64(sb_) + bit_len_ + 7) / 8 : 0;
        check(span_start_ <= field_bytes_ && span_bytes_ <= field_bytes_ - span_start_,
              "m5 bit span outside field");
        nbits_ = bit_len_ ? sb_ : 0;
        buf_.reserve(std::min<size_t>(buf_cap_, 1u << 16));
    }
    void emit_lsb(u64 v, unsigned w) {
        if (!w) return;
        check(w <= 64, "bit span lsb width");
        const u64 mask = w == 64 ? ~0ull : ((1ull << w) - 1);
        acc_ |= __uint128_t(v & mask) << nbits_;
        nbits_ += w;
        emitted_ += w;
        while (nbits_ >= 8) flush_byte();
    }
    void emit_bit(unsigned b) {
        acc_ |= __uint128_t(b & 1) << nbits_;
        ++nbits_; ++emitted_;
        if (nbits_ >= 8) flush_byte();
    }
    void emit_zeros(u64 k) {
        emitted_ += k;
        while (k) {
            const unsigned take = unsigned(std::min<u64>(k, 8 - nbits_));
            nbits_ += take; k -= take;
            if (nbits_ >= 8) flush_byte();
        }
    }
    BitSpanResult finish() {
        check(emitted_ == bit_len_, "m5 bit span emitted length");
        if (nbits_) flush_byte();
        flush_mid();
        check(byte_index_ == span_bytes_, "m5 bit span byte count");
        BitSpanResult r;
        r.start_rel = span_start_;
        r.span_bytes = span_bytes_;
        if (mid_len_) { r.mid_rel = span_start_ + first_mid_j_; r.mid_len = mid_len_; r.mid_crc = mid_crc_; }
        r.pwrite_s = pwrite_s_;
        r.nbd = nbd_;
        for (int i = 0; i < nbd_; ++i) r.bd[size_t(i)] = bd_[size_t(i)];
        return r;
    }
private:
    int fd_;
    u64 field_abs_, field_bytes_, bit_off_, bit_len_;
    u64 span_start_ = 0, span_bytes_ = 0;
    unsigned sb_ = 0;
    unsigned __int128 acc_ = 0;
    unsigned nbits_ = 0;
    u64 emitted_ = 0, byte_index_ = 0;
    u64 first_mid_j_ = 0, buf_start_j_ = 0;
    bool mid_started_ = false;
    std::vector<u8> buf_;
    size_t buf_cap_;
    uint32_t mid_crc_ = ~0u;
    u64 mid_len_ = 0;
    double pwrite_s_ = 0;
    std::array<BitBoundary, 2> bd_{};
    int nbd_ = 0;

    void flush_mid() {
        if (buf_.empty()) return;
        const u64 start_rel = span_start_ + buf_start_j_;
        const double t0 = now_s();
        pf_pwrite_full_or_seek(fd_, buf_.data(), buf_.size(), field_abs_ + start_rel);
        pwrite_s_ += now_s() - t0;
        mid_crc_ = sxi::crc(mid_crc_, buf_.data(), buf_.size());
        mid_len_ += buf_.size();
        buf_.clear();
    }
    void flush_byte() {
        check(byte_index_ < span_bytes_, "m5 bit span byte overflow");
        const u8 byte = u8(acc_);
        check((acc_ >> 8) == 0 || nbits_ > 8, "m5 bit accumulator residue");
        acc_ >>= 8; nbits_ -= 8;
        const u64 j = byte_index_++;
        const u64 abs_bit_start = (span_start_ + j) * 8;
        const u64 own_lo = std::max(abs_bit_start, bit_off_);
        const u64 own_hi = std::min(abs_bit_start + 8, bit_off_ + bit_len_);
        const u8 mask = own_lo < own_hi
            ? u8(((1u << (own_hi - own_lo)) - 1u) << (own_lo - abs_bit_start)) : 0;
        check((byte & u8(~mask)) == 0, "m5 bit span stray bits");
        if (j == 0 || j + 1 == span_bytes_) {
            check(nbd_ < 2, "m5 bit span boundary count");
            bd_[size_t(nbd_++)] = {span_start_ + j, byte, mask};
        } else {
            if (!mid_started_) { mid_started_ = true; first_mid_j_ = j; }
            if (buf_.empty()) buf_start_j_ = j;
            buf_.push_back(byte);
            if (buf_.size() >= buf_cap_) flush_mid();
        }
    }
};

// Sorted position run: in-memory vector when the union fits the grant, or an
// unlinked sorted chunk file when the external path is selected.
struct SortedRun {
    bool in_mem = false;
    std::vector<u64> vals;
    int fd = -1;
    u64 count = 0, first = 0, last = 0;
#ifdef PFP_COMPRESSED_CHI_CHUNKS
    bool chunk = false;
    const chi_chunks::Reader* reader = nullptr;
#endif
    SortedRun() = default;
    SortedRun(const SortedRun&) = delete;
    SortedRun& operator=(const SortedRun&) = delete;
    SortedRun(SortedRun&& o) noexcept { *this = std::move(o); }
    SortedRun& operator=(SortedRun&& o) noexcept {
        if (this != &o) {
            if (fd >= 0) ::close(fd);
            in_mem = o.in_mem; vals = std::move(o.vals); fd = o.fd;
            count = o.count; first = o.first; last = o.last; o.fd = -1;
#ifdef PFP_COMPRESSED_CHI_CHUNKS
            chunk = o.chunk; reader = o.reader; o.reader = nullptr;
#endif
        }
        return *this;
    }
    ~SortedRun() { if (fd >= 0) ::close(fd); }
};
struct RunSlice { uint32_t run = 0; u64 a = 0, b = 0; };

template <class Emit>
static u64 merge_range_distinct(const std::vector<SortedRun>& runs,
                                const std::vector<RunSlice>& slices,
                                u64 budget_bytes, u64 range_count,
                                u64 lo, u64 hi,
                                Emit&& emit) {
    if (slices.empty()) return 0;
#ifdef PFP_COMPRESSED_CHI_CHUNKS
    if (runs[slices[0].run].chunk) {
        const size_t block = chi_chunks::cursor_block_bytes(
            budget_bytes, range_count, slices.size());
        const u64 credit = u64(slices.size()) * 2 * u64(block);
        if (budget_bytes && credit > budget_bytes)
            chi_chunks::fail("cursor buffer credit " + num(credit) + " exceeds budget " +
                             num(budget_bytes) + " for " + num(slices.size()) +
                             " active fragments (block " + num(block) + ")");
        chi_chunks::CursorConfig cfg;
        cfg.block_bytes = block;
        std::vector<std::unique_ptr<chi_chunks::WindowCursor>> leaves;
        leaves.reserve(slices.size());
        for (const auto& s : slices) {
            auto cursor = std::make_unique<chi_chunks::WindowCursor>(
                *runs[s.run].reader, lo, hi, s.a, s.b, cfg);
            if (!cursor->done()) leaves.push_back(std::move(cursor));
        }
        auto root = chi_chunks::build_merge_tree(std::move(leaves),
                                                 chi_chunks::DEFAULT_MERGE_FANIN);
        if (!root) return 0;
        u64 count = 0, value = 0;
        while (root->next(value)) { emit(value); ++count; }
        return count;
    }
#else
    (void)lo;
    (void)hi;
#endif
    struct Item { u64 value; uint32_t s; };
    auto sift_down = [](std::vector<Item>& h, size_t i) {
        const size_t n = h.size();
        for (;;) {
            size_t b = i;
            const size_t l = 2 * i + 1, r = l + 1;
            if (l < n && h[l].value < h[b].value) b = l;
            if (r < n && h[r].value < h[b].value) b = r;
            if (b == i) break;
            std::swap(h[i], h[b]);
            i = b;
        }
    };
    std::vector<Item> heap;
    heap.reserve(slices.size());
    u64 count = 0, last = 0;
    bool have = false;
    auto take = [&](u64 value) {
        if (!have || value != last) { emit(value); ++count; last = value; have = true; }
        else check(value >= last, "chi run not sorted");
    };
    const bool memory = runs[slices[0].run].in_mem;
    if (memory) {
        std::vector<u64> at(slices.size(), 0);
        for (size_t s = 0; s < slices.size(); ++s) {
            at[s] = slices[s].a;
            const auto& v = runs[slices[s].run].vals;
            if (at[s] < slices[s].b) heap.push_back({v[size_t(at[s])], uint32_t(s)});
        }
        for (size_t i = heap.size() / 2; i-- > 0;) sift_down(heap, i);
        while (!heap.empty()) {
            const Item top = heap[0];
            take(top.value);
            const auto& v = runs[slices[top.s].run].vals;
            if (++at[top.s] < slices[top.s].b) {
                heap[0].value = v[size_t(at[top.s])];
                sift_down(heap, 0);
            } else {
                heap[0] = heap.back();
                heap.pop_back();
                if (!heap.empty()) sift_down(heap, 0);
            }
        }
        return count;
    }
    struct Cursor { u64 pos = 0, stop = 0; uint32_t off = 0, at = 0, len = 0, cap = 0; };
    std::vector<Cursor> cursors(slices.size());
    u64 buffer_values = 1ull << 20;
    if (budget_bytes) {
        const u64 fair = budget_bytes / 8 / std::max<u64>(1, range_count) / 4;
        buffer_values = std::min<u64>(buffer_values, std::max<u64>(64, fair));
    }
    const u64 share = std::max<u64>(1, buffer_values / std::max<size_t>(1, slices.size()));
    u64 arena_values = 0;
    for (size_t s = 0; s < slices.size(); ++s) {
        Cursor& c = cursors[s];
        c.pos = slices[s].a; c.stop = slices[s].b;
        const u64 cap = std::max<u64>(1, std::min<u64>(c.stop - c.pos, share));
        c.cap = uint32_t(cap);
        c.off = uint32_t(arena_values);
        arena_values += cap;
    }
    check(arena_values <= UINT32_MAX, "chi range buffer too large");
    std::vector<u64> arena_buf(static_cast<size_t>(arena_values));
    auto refill = [&](uint32_t s) -> u64 {
        Cursor& c = cursors[s];
        const u64 left = c.stop - c.pos;
        const uint32_t take = uint32_t(std::min<u64>(c.cap, left));
        check(take > 0, "empty chi refill");
        check(u64(c.off) + take <= arena_values, "chi buffer bounds");
        pf_pread_full(runs[slices[s].run].fd, arena_buf.data() + c.off,
                      u64(take) * 8, c.pos * 8, "chi run slice");
        c.pos += take; c.at = 0; c.len = take;
        return arena_buf[c.off];
    };
    for (size_t s = 0; s < slices.size(); ++s)
        heap.push_back({refill(uint32_t(s)), uint32_t(s)});
    for (size_t i = heap.size() / 2; i-- > 0;) sift_down(heap, i);
    while (!heap.empty()) {
        const Item top = heap[0];
        take(top.value);
        Cursor& c = cursors[top.s];
        bool more = true;
        u64 next = 0;
        if (c.at + 1 < c.len) {
            ++c.at;
            next = arena_buf[c.off + c.at];
        } else if (c.pos < c.stop) {
            next = refill(top.s);
        } else {
            more = false;
        }
        if (more) {
            heap[0].value = next;
            sift_down(heap, 0);
        } else {
            heap[0] = heap.back();
            heap.pop_back();
            if (!heap.empty()) sift_down(heap, 0);
        }
    }
    return count;
}

static std::vector<RunSlice> find_range_slices(const std::vector<SortedRun>& runs,
                                               u64 lo, u64 hi) {
    std::vector<RunSlice> out;
    out.reserve(runs.size());
    for (uint32_t i = 0; i < runs.size(); ++i) {
        const SortedRun& r = runs[i];
        if (!r.count) continue;
        if (r.last < lo || r.first >= hi) continue;
#ifdef PFP_COMPRESSED_CHI_CHUNKS
        if (r.chunk) {
            const auto loc = chi_chunks::locate_chunks(*r.reader, lo, hi);
            if (loc.first < loc.second)
                out.push_back({i, loc.first, loc.second});
            continue;
        }
#endif
        u64 a = 0, b = r.count;
        if (r.in_mem) {
            const auto& v = r.vals;
            a = uint64_t(std::lower_bound(v.begin(), v.end(), lo) - v.begin());
            b = uint64_t(std::lower_bound(v.begin() + ptrdiff_t(a), v.end(), hi) - v.begin());
        } else {
            auto lower = [&](u64 key, u64 begin, u64 end) {
                while (begin < end) {
                    const u64 mid = begin + (end - begin) / 2;
                    u64 value = 0;
                    pf_pread_full(r.fd, &value, 8, mid * 8, "chi run index");
                    if (value < key) begin = mid + 1;
                    else end = mid;
                }
                return begin;
            };
            if (r.first < lo) a = lower(lo, 0, r.count);
            if (r.last >= hi) b = lower(hi, a, r.count);
        }
        if (a < b) out.push_back({i, a, b});
    }
    return out;
}

static uint32_t combine_bit_field(ContainerOut& out, const std::vector<BitSpanResult>& results,
                                  u64 field_abs, u64 field_bytes, uint32_t state,
                                  double& write_s, double& crc_s) {
    struct Piece { u64 rel, len; uint32_t crc; bool raw; u8 val; };
    std::map<u64, std::pair<u8, u8>> boundary;
    std::vector<Piece> pieces;
    for (const auto& r : results) {
        write_s += r.pwrite_s;
        for (int i = 0; i < r.nbd; ++i) {
            const auto& b = r.bd[size_t(i)];
            auto& slot = boundary[b.rel];
            check((slot.second & b.mask) == 0, "m5 boundary bit overlap");
            slot.first = u8(slot.first | b.value);
            slot.second = u8(slot.second | b.mask);
        }
        if (r.mid_len) pieces.push_back({r.mid_rel, r.mid_len, r.mid_crc, false, 0});
    }
    for (const auto& kv : boundary) {
        const double t0 = now_s();
        pf_pwrite_full_or_seek(out.fd, &kv.second.first, 1, field_abs + kv.first);
        write_s += now_s() - t0;
        pieces.push_back({kv.first, 1, 0, true, kv.second.first});
    }
    std::sort(pieces.begin(), pieces.end(), [](const Piece& a, const Piece& b) { return a.rel < b.rel; });
    u64 cursor = 0;
    for (const auto& p : pieces) {
        check(p.rel == cursor, "m5 field piece coverage");
        cursor += p.len;
        if (p.raw) {
            const double t0 = now_s();
            state = sxi::crc(state, &p.val, 1);
            crc_s += now_s() - t0;
        } else {
            const double t0 = now_s();
            state = sxi::crc_combine(state, p.crc, p.len);
            crc_s += now_s() - t0;
        }
    }
    check(cursor == field_bytes, "m5 field byte coverage");
    return state;
}

// Streaming, parallel m5 assembly.  The chi fragment union is sorted either in
// memory (when it fits the grant) or into unlinked external chunk runs; a
// parallel count merge computes the exact per-range distinct counts and the
// starting global index/cursor of every range; a second parallel merge encodes
// each range's low/high bit slices directly into the preallocated m5 member.
// The member CRC is combined from per-range segment CRCs, never re-reading the
// encoded bytes.
static void build_m5_streaming(ContainerOut& out, u64 n,
                               const std::vector<std::string>& chi_paths,
                               const std::string& chi_union, u64 grant, int lanes,
                               AssemblyProfile& prof) {
#ifdef PFP_COMPRESSED_CHI_CHUNKS
    const bool chunk_mode = chi_chunks::runtime_enabled();
#else
    const bool chunk_mode = false;
#endif
    u64 raw = 0;
    u64 chi_chunk_bytes = 0, chi_chunk_count = 0, chi_fragment_unique = 0;
    for (const auto& p : chi_paths) {
        if (chunk_mode) {
#ifdef PFP_COMPRESSED_CHI_CHUNKS
            chi_chunks::Reader rd(p);
            const auto& m = rd.meta();
            check(m.corpus_n == n, "chi chunk corpus extent differs from assembly");
            raw += m.raw_count;
            chi_fragment_unique += m.unique_count;
            chi_chunk_count += m.chunk_count;
            chi_chunk_bytes += chi_chunks::file_bytes(p);
            continue;
#endif
        }
        struct stat st {};
        check(::stat(p.c_str(), &st) == 0 && st.st_size >= 0 && st.st_size % 8 == 0,
              "chi fragment " + p);
        raw += u64(st.st_size) / 8;
    }
    if (chunk_mode) {
        const u64 raw_bytes = raw * 8;
        const u64 saved = raw_bytes > chi_chunk_bytes ? raw_bytes - chi_chunk_bytes : 0;
        std::fprintf(stderr,
            "XSA_CHI_CHUNKS_LAYOUT fragments=%zu raw=%llu fragment_unique_sum=%llu "
            "chunks=%llu chunk_bytes=%llu raw_bytes=%llu saved_bytes=%llu\n",
            chi_paths.size(), (unsigned long long)raw,
            (unsigned long long)chi_fragment_unique,
            (unsigned long long)chi_chunk_count, (unsigned long long)chi_chunk_bytes,
            (unsigned long long)raw_bytes, (unsigned long long)saved);
    }
    const auto forced_sorted = shape_residency::forced("XSA_FINISH_CHI_SORTED_UNION");
    const bool bucket_forced = std::getenv("XSA_FINISH_CHI_BUCKETS") != nullptr;
    const auto chunk_override = WitnessBitmap::chi_union_chunk_override();
    const bool chunk_requested = chunk_override.has_value();
    const bool raw_fits = grant >= 8 && raw <= grant / 8;
    const bool sorted_union = !bucket_forced && (forced_sorted ? *forced_sorted : true);
    const bool external = sorted_union && (chunk_requested || !raw_fits);
    const char* reason = chunk_requested ? "environment" :
                         raw_fits ? "forced" : "auto_raw_exceeds_grant";
    prof.chi_raw = raw;
    if (!sorted_union) {
        const bool buckets = chi_witness::select(n, grant, 0);
        if (!buckets) ::unlink((chi_union + ".chi-bitmap").c_str());
        const double t0 = now_s();
        WitnessBitmap union_bits(n, chi_union, true, 0,
                                buckets ? WitnessBitmap::OWN_FILE : WitnessBitmap::IMMEDIATE_BITMAP);
        u64 placed = 0;
        for (const auto& f : chi_paths) placed += place_witnesses(union_bits, f);
        const u64 overlaps = union_bits.seal_union(placed);
        const u64 chi = union_bits.totalValues;
        rowfinish::write_chi(out, union_bits, n, chi);
        prof.chi_encode_s = now_s() - t0;
        prof.chi_distinct = chi; prof.chi_overlaps = overlaps;
        std::fprintf(stderr,
            "BOUNDARY_FULL_M5 fragments=%zu raw=%llu chi=%llu overlaps=%llu bytes=%llu union=bitmap\n",
            chi_paths.size(), (unsigned long long)raw, (unsigned long long)chi,
            (unsigned long long)overlaps, (unsigned long long)out.ms.back().bytes);
        return;
    }

    const size_t nfrag = chi_paths.size();
    std::vector<SortedRun> runs;
    WitnessBitmap::ExternalChunkPlan plan{};
    u64 gen_workers = 0;
    const double t_load0 = now_s();
#ifdef PFP_COMPRESSED_CHI_CHUNKS
    std::unique_ptr<chi_chunks::FdCache> fd_cache;
    std::vector<std::unique_ptr<chi_chunks::Reader>> chunk_readers;
#endif
    if (chunk_mode) {
#ifdef PFP_COMPRESSED_CHI_CHUNKS
        // Chunk fragments are already sorted unique sets with a position
        // partition index.  Keep the validated metadata/index per fragment,
        // but route every descriptor through one bounded shared FD cache and
        // merge each position range with a bounded-fan-in cursor tree so >64
        // bands never open one descriptor (or one flat heap) per fragment.
        plan = WitnessBitmap::external_chunk_plan(raw, grant);
        if (chunk_override) plan.chunk_values = *chunk_override;
        fd_cache = std::make_unique<chi_chunks::FdCache>(chi_chunks::DEFAULT_READER_FDS);
        chunk_readers.resize(nfrag);
        runs.resize(nfrag);
        // Validate every chunk file's body checksum concurrently: each worker
        // owns one reader/fd and validates the exact same bytes and checks as
        // the serial loop did, bounded by the assembly lane count and a fixed
        // worker cap (no shared fd cache, no corpus-sized buffer).
        {
            const size_t want = size_t(lanes > 0 ? lanes : 1);
            const size_t workers_n = std::max<size_t>(1, std::min<size_t>(want, std::min<size_t>(nfrag, 64)));
            std::atomic<size_t> next_validate{0};
            std::mutex err_mu; std::exception_ptr first_error;
            auto validate = [&] {
                try {
                    for (;;) {
                        const size_t i = next_validate.fetch_add(1, std::memory_order_relaxed);
                        if (i >= nfrag) break;
                        chi_chunks::Reader rd(chi_paths[i], chi_chunks::ReaderConfig());
                        if (rd.meta().corpus_n != n)
                            check(false, "chi chunk corpus extent differs from assembly");
                        rd.validate_payload();
                    }
                } catch (...) {
                    std::lock_guard<std::mutex> lock(err_mu);
                    if (!first_error) first_error = std::current_exception();
                }
            };
            std::vector<std::thread> workers;
            workers.reserve(workers_n);
            for (size_t t = 0; t < workers_n; ++t) workers.emplace_back(validate);
            for (auto& th : workers) th.join();
            if (first_error) std::rethrow_exception(first_error);
        }
        for (size_t i = 0; i < nfrag; ++i) {
            std::unique_ptr<chi_chunks::Reader> rd(
                new chi_chunks::Reader(chi_paths[i], chi_chunks::ReaderConfig(), fd_cache.get()));
            const auto& m = rd->meta();
            check(m.corpus_n == n, "chi chunk corpus extent differs from assembly");
            SortedRun r;
            r.chunk = true;
            r.reader = rd.get();
            r.count = m.unique_count;
            if (r.count) { r.first = m.first; r.last = m.last; }
            chunk_readers[i] = std::move(rd);
            runs[i] = std::move(r);
        }
        gen_workers = 1;
        plan.generation_workers = 1;
        prof.chi_generate_s = now_s() - t_load0;
        prof.chi_runs = nfrag;
#endif
    } else if (external) {
        plan = WitnessBitmap::external_chunk_plan(raw, grant);
        if (chunk_override) plan.chunk_values = *chunk_override;
        {
        size_t hardware = std::thread::hardware_concurrency();
        if (!hardware) hardware = 1;
        size_t want = std::max<size_t>(1, std::min<size_t>(32, hardware));
        if (!chunk_requested) {
            const u64 usable = plan.budget_bytes ? plan.budget_bytes
                                                 : std::max<u64>(1ull << 20, raw);
            u64 c = std::max<u64>(4096, usable / 16 / want);
            c = std::min<u64>(c, 1ull << 26);
            if (raw && c > raw) c = std::max<u64>(1, raw);
            if (raw / std::max<u64>(1, c) + nfrag > 4096) {
                c = std::max<u64>(c, raw / 4096 + 1);
                want = std::min<size_t>(want, std::max<size_t>(
                    1, usable / 16 / std::max<u64>(1, c)));
            }
            plan.chunk_values = c;
        }
        const u64 chunk = plan.chunk_values;
        check(chunk > 0, "external chi chunk");
        std::vector<u64> shard_counts(nfrag, 0), shard_run_base(nfrag + 1, 0);
        std::vector<int> shard_fds(nfrag, -1);
        u64 run_count = 0;
        for (size_t i = 0; i < nfrag; ++i) {
            int fd = ::open(chi_paths[i].c_str(), O_RDONLY | O_CLOEXEC);
            check(fd >= 0, "open chi fragment " + chi_paths[i] + ": " + std::strerror(errno));
            struct stat st {};
            check(::fstat(fd, &st) == 0 && st.st_size >= 0 && u64(st.st_size) % 8 == 0,
                  "chi fragment " + chi_paths[i]);
            const u64 count = u64(st.st_size) / 8;
            shard_counts[i] = count; shard_fds[i] = fd;
            run_count += count / chunk + (count % chunk != 0);
            shard_run_base[i + 1] = run_count;
        }
        gen_workers = std::max<u64>(1, std::min<u64>(want, std::max<u64>(1, run_count)));
        plan.generation_workers = gen_workers;
        WitnessBitmap::external_fd_budget(run_count + nfrag);
        std::fprintf(stderr,
            "XSA_CHI_UNION_EXTERNAL_PLAN reason=%s chunk_source=%s fragments=%zu "
            "runs=%llu raw=%llu run_values=%llu run_bytes=%llu chunk_values=%llu "
            "generation_workers=%llu budget_bytes=%llu system_bytes=%llu\n",
            reason, plan.source, nfrag, (unsigned long long)run_count,
            (unsigned long long)raw, (unsigned long long)raw,
            (unsigned long long)(raw * 8), (unsigned long long)chunk,
            (unsigned long long)gen_workers, (unsigned long long)plan.budget_bytes,
            (unsigned long long)plan.system_bytes);
        runs.resize(size_t(run_count));
        std::atomic<u64> next{0};
        std::mutex err_mu; std::exception_ptr first_error;
        auto generate = [&] {
            std::vector<u64> values;
            try {
                for (;;) {
                    const u64 job = next.fetch_add(1, std::memory_order_relaxed);
                    if (job >= run_count) break;
                    {
                        std::lock_guard<std::mutex> lock(err_mu);
                        if (first_error) break;
                    }
                    const size_t i = size_t(std::upper_bound(shard_run_base.begin(),
                        shard_run_base.end(), job) - shard_run_base.begin()) - 1;
                    const u64 run_index = job - shard_run_base[i];
                    const u64 at = run_index * chunk;
                    const size_t take = size_t(std::min<u64>(chunk, shard_counts[i] - at));
                    values.resize(take);
                    pf_pread_full(shard_fds[i], values.data(), u64(take) * 8, at * 8,
                                  "external chi shard run");
                    std::sort(values.begin(), values.end());
                    values.erase(std::unique(values.begin(), values.end()), values.end());
                    const int fd = chi_temp(chi_union);
                    pf_write_full(fd, values.data(), values.size() * 8, "external chi run");
                    SortedRun r;
                    r.fd = fd; r.count = values.size();
                    r.first = values.front(); r.last = values.back();
                    runs[size_t(job)] = std::move(r);
                }
            } catch (...) {
                std::lock_guard<std::mutex> lock(err_mu);
                if (!first_error) first_error = std::current_exception();
            }
        };
        std::vector<std::thread> workers;
        workers.reserve(size_t(gen_workers));
        for (u64 t = 0; t < gen_workers; ++t) workers.emplace_back(generate);
        for (auto& th : workers) th.join();
        for (int fd : shard_fds) if (fd >= 0) pf_check(::close(fd) == 0, "close chi fragment");
        if (first_error) std::rethrow_exception(first_error);
        prof.chi_generate_s = now_s() - t_load0;
        prof.chi_runs = run_count;
        }
    } else {
        runs.resize(nfrag);
        std::vector<std::exception_ptr> errors(nfrag);
        std::vector<std::thread> workers;
        workers.reserve(nfrag);
        for (size_t i = 0; i < nfrag; ++i) {
            workers.emplace_back([&, i] {
                try {
                    int fd = ::open(chi_paths[i].c_str(), O_RDONLY | O_CLOEXEC);
                    check(fd >= 0, "open chi fragment " + chi_paths[i] + ": " + std::strerror(errno));
                    struct stat st {};
                    check(::fstat(fd, &st) == 0 && st.st_size >= 0 && u64(st.st_size) % 8 == 0,
                          "chi fragment length");
                    const size_t count = size_t(u64(st.st_size) / 8);
                    std::vector<u64> values(count);
                    if (count) pf_pread_full(fd, values.data(), count * 8, 0, "chi fragment");
                    pf_check(::close(fd) == 0, "close chi fragment");
                    std::sort(values.begin(), values.end());
                    values.erase(std::unique(values.begin(), values.end()), values.end());
                    SortedRun r;
                    r.in_mem = true;
                    r.count = values.size();
                    if (r.count) { r.first = values.front(); r.last = values.back(); }
                    r.vals = std::move(values);
                    runs[i] = std::move(r);
                } catch (...) { errors[i] = std::current_exception(); }
            });
        }
        for (auto& th : workers) th.join();
        for (const auto& e : errors) if (e) std::rethrow_exception(e);
        prof.chi_generate_s = now_s() - t_load0;
        prof.chi_runs = nfrag;
    }

    const u64 merge_budget = chunk_mode ? plan.budget_bytes
                                       : (external ? plan.budget_bytes : 0);
    const size_t range_count = WitnessBitmap::chi_union_ranges(n);
    std::vector<u64> part_counts(range_count, 0), part_first(range_count, 0),
                     part_last(range_count, 0);
    std::vector<std::vector<RunSlice>> slices(range_count);
    const double t_count0 = now_s();
    {
        const size_t workers_n = std::max<size_t>(1, std::min<size_t>(
            lanes > 0 ? size_t(lanes) : size_t(1), range_count));
        std::atomic<size_t> next{0};
        std::mutex err_mu; std::exception_ptr first_error;
        auto count_range = [&] {
            try {
                for (;;) {
                    const size_t r = next.fetch_add(1, std::memory_order_relaxed);
                    if (r >= range_count) break;
                    const u64 lo = u64((__uint128_t(n) * r) / range_count);
                    const u64 hi = u64((__uint128_t(n) * (r + 1)) / range_count);
                    std::vector<RunSlice> sl = find_range_slices(runs, lo, hi);
                    u64 first = 0, last = 0, cnt = 0;
                    merge_range_distinct(runs, sl, merge_budget,
                        range_count, lo, hi, [&](u64 value) {
                            check(value >= lo && value < hi && value < n,
                                  "chi position outside range");
                            if (!cnt) first = value;
                            last = value; ++cnt;
                        });
                    slices[r] = std::move(sl);
                    part_counts[r] = cnt; part_first[r] = first; part_last[r] = last;
                }
            } catch (...) {
                std::lock_guard<std::mutex> lock(err_mu);
                if (!first_error) first_error = std::current_exception();
            }
        };
        std::vector<std::thread> workers;
        workers.reserve(workers_n);
        for (size_t t = 0; t < workers_n; ++t) workers.emplace_back(count_range);
        for (auto& th : workers) th.join();
        if (first_error) std::rethrow_exception(first_error);
    }
    u64 distinct = 0, min_range = UINT64_MAX, max_range = 0;
    for (size_t r = 0; r < range_count; ++r) {
        distinct += part_counts[r];
        if (part_counts[r]) {
            min_range = std::min(min_range, part_counts[r]);
            max_range = std::max(max_range, part_counts[r]);
        }
    }
    if (min_range == UINT64_MAX) min_range = 0;
    check(distinct <= raw, "sorted chi union has more distinct positions than the fragments");
    const u64 chi = distinct;
    const u64 duplicates = raw - distinct;
    prof.chi_distinct = chi; prof.chi_overlaps = duplicates;
    prof.chi_count_s = now_s() - t_count0;
#ifdef PFP_COMPRESSED_CHI_CHUNKS
    if (chunk_mode) {
        u64 windows = 0, credit_bytes = 0, max_block = 0, max_active = 0;
        u64 max_tree_fanin = 0, max_tree_depth = 0;
        for (size_t r = 0; r < range_count; ++r) {
            const auto& sl = slices[r];
            if (sl.empty()) continue;
            const size_t block = chi_chunks::cursor_block_bytes(
                merge_budget, range_count, sl.size());
            windows += sl.size();
            credit_bytes += u64(sl.size()) * 2 * u64(block);
            max_block = std::max<u64>(max_block, block);
            max_active = std::max<u64>(max_active, sl.size());
            const auto shape = chi_chunks::merge_tree_shape(
                sl.size(), chi_chunks::DEFAULT_MERGE_FANIN);
            max_tree_fanin = std::max<u64>(max_tree_fanin, shape.max_fanin);
            max_tree_depth = std::max<u64>(max_tree_depth, shape.depth);
        }
        const size_t fd_peak = fd_cache ? fd_cache->peak_open() : 0;
        const size_t fd_opens = fd_cache ? fd_cache->opens() : 0;
        const size_t fd_evictions = fd_cache ? fd_cache->evictions() : 0;
        const size_t fd_hits = fd_cache ? fd_cache->hits() : 0;
        std::fprintf(stderr,
            "XSA_CHI_CHUNK_MERGE fragments=%zu chunks=%llu ranges=%zu windows=%llu "
            "max_active=%llu max_block_bytes=%llu cursor_buffer_credit_bytes=%llu "
            "budget_bytes=%llu reader_files=%zu reader_fds=%zu fd_cache_max=%zu "
            "fd_cache_opens=%zu fd_cache_evictions=%zu fd_cache_hits=%zu "
            "fanin_limit=%zu max_tree_fanin=%llu max_tree_depth=%llu\n",
            nfrag, (unsigned long long)chi_chunk_count, range_count,
            (unsigned long long)windows, (unsigned long long)max_active,
            (unsigned long long)max_block, (unsigned long long)credit_bytes,
            (unsigned long long)merge_budget, nfrag, fd_peak,
            chi_chunks::DEFAULT_READER_FDS, fd_opens, fd_evictions, fd_hits,
            chi_chunks::DEFAULT_MERGE_FANIN,
            (unsigned long long)max_tree_fanin, (unsigned long long)max_tree_depth);
    }
#endif

    unsigned l = chi ? unsigned(std::log2(double(n + 1) / double(chi))) : 0;
    check(l < 64, "chi Elias-Fano low width");
    const u64 low_total_bits = chi * u64(l);
    const u64 highbits = chi ? (n >> l) + chi + 1 : 0;
    const u64 low_bytes = (low_total_bits + 7) / 8;
    const u64 high_bytes = (highbits + 7) / 8;

    const double t_begin = now_s();
    out.begin(5, 105, chi);
    out.num(l); out.num(chi * u64(l)); out.num(highbits);
    check(out.ms.back().bytes == 24, "m5 header byte count");
    const u64 member_off = out.ms.back().offset;
    const u64 low_field_abs = member_off + 24;
    const u64 high_field_abs = low_field_abs + low_bytes;

    std::vector<u64> prefix_count(range_count, 0), prefix_last(range_count, 0);
    {
        u64 cum = 0, last_p = 0;
        bool any = false;
        for (size_t r = 0; r < range_count; ++r) {
            prefix_count[r] = cum;
            prefix_last[r] = any ? last_p : 0;
            if (part_counts[r]) { last_p = part_last[r]; any = true; }
            cum += part_counts[r];
        }
        check(cum == chi, "chi prefix total");
    }
    size_t last_nonempty = SIZE_MAX;
    for (size_t r = 0; r < range_count; ++r)
        if (part_counts[r]) last_nonempty = r;
    std::vector<u64> low_bits(range_count, 0), high_len(range_count, 0),
                     cursor_in(range_count, 0);
    u64 high_sum = 0, low_sum = 0;
    for (size_t r = 0; r < range_count; ++r) {
        if (!part_counts[r]) continue;
        cursor_in[r] = prefix_count[r] == 0 ? 0
            : ((prefix_last[r] >> l) + prefix_count[r]);
        const u64 natural_end = (part_last[r] >> l) + prefix_count[r] + part_counts[r];
        const u64 end = r == last_nonempty ? highbits : natural_end;
        check(end >= cursor_in[r], "chi high range extent");
        high_len[r] = end - cursor_in[r];
        low_bits[r] = part_counts[r] * u64(l);
        high_sum += high_len[r]; low_sum += low_bits[r];
    }
    check(high_sum == highbits, "chi high total bits");
    check(low_sum == low_total_bits, "chi low total bits");

    std::vector<BitSpanResult> low_res(range_count), high_res(range_count);
    const double t_encode0 = now_s();
    {
        const size_t active = [&] {
            size_t c = 0; for (auto v : part_counts) c += v != 0; return c;
        }();
        const size_t workers_n = std::max<size_t>(1, std::min<size_t>(
            lanes > 0 ? size_t(lanes) : size_t(1), std::max<size_t>(1, active)));
        std::atomic<size_t> next{0};
        std::mutex err_mu; std::exception_ptr first_error;
        auto encode_range = [&] {
            try {
                for (;;) {
                    const size_t r = next.fetch_add(1, std::memory_order_relaxed);
                    if (r >= range_count) break;
                    if (!part_counts[r]) continue;
                    const u64 lo = u64((__uint128_t(n) * r) / range_count);
                    const u64 hi = u64((__uint128_t(n) * (r + 1)) / range_count);
                    RangeBitWriter lw(out.fd, low_field_abs, low_bytes,
                                      prefix_count[r] * u64(l), low_bits[r]);
                    RangeBitWriter hw(out.fd, high_field_abs, high_bytes,
                                      cursor_in[r], high_len[r]);
                    u64 i = prefix_count[r];
                    u64 cursor = cursor_in[r];
                    u64 emitted = 0;
                    merge_range_distinct(runs, slices[r],
                        merge_budget, range_count, lo, hi, [&](u64 p) {
                            check(p < n, "chi position outside corpus");
                            if (l) lw.emit_lsb(p, l);
                            const u64 mark = (p >> l) + i;
                            check(mark >= cursor && mark < highbits, "chi high mark extent");
                            hw.emit_zeros(mark - cursor);
                            hw.emit_bit(1);
                            cursor = mark + 1;
                            ++i; ++emitted;
                        });
                    check(emitted == part_counts[r], "chi range encode count");
                    if (r == last_nonempty) {
                        check(cursor <= highbits, "chi high trailing zeros");
                        hw.emit_zeros(highbits - cursor);
                    } else {
                        check(cursor == cursor_in[r] + high_len[r], "chi high range end");
                    }
                    low_res[r] = lw.finish();
                    high_res[r] = hw.finish();
                }
            } catch (...) {
                std::lock_guard<std::mutex> lock(err_mu);
                if (!first_error) first_error = std::current_exception();
            }
        };
        std::vector<std::thread> workers;
        workers.reserve(workers_n);
        for (size_t t = 0; t < workers_n; ++t) workers.emplace_back(encode_range);
        for (auto& th : workers) th.join();
        if (first_error) std::rethrow_exception(first_error);
    }
    prof.chi_encode_s = now_s() - t_encode0;

    const double t_seal0 = now_s();
    uint32_t state = out.ms.back().checksum;
    state = combine_bit_field(out, low_res, low_field_abs, low_bytes, state,
                              prof.m5_pwrite_s, prof.m5_crc_s);
    state = combine_bit_field(out, high_res, high_field_abs, high_bytes, state,
                              prof.m5_pwrite_s, prof.m5_crc_s);
    out.ms.back().checksum = state;
    out.ms.back().bytes = 24 + low_bytes + high_bytes;
    out.extent = std::max(out.extent, out.ms.back().offset + out.ms.back().bytes);
    prof.m5_seal_s = now_s() - t_seal0;
    check(out.ms.back().bytes == 24 + low_bytes + high_bytes, "m5 member geometry");
    if (external) {
        struct rusage ru {};
        pf_check(::getrusage(RUSAGE_SELF, &ru) == 0, "chi assembly getrusage");
        std::fprintf(stderr,
            "XSA_CHI_UNION_EXTERNAL reason=%s chunk_source=%s fragments=%zu runs=%llu "
            "ranges=%zu raw=%llu distinct=%llu duplicates=%llu chunk_values=%llu "
            "generation_workers=%llu generation_s=%.6f count_s=%.6f encode_s=%.6f "
            "peak_rss_kb=%llu\n",
            reason, plan.source, nfrag, (unsigned long long)prof.chi_runs,
            range_count, (unsigned long long)raw, (unsigned long long)chi,
            (unsigned long long)duplicates, (unsigned long long)plan.chunk_values,
            (unsigned long long)gen_workers, prof.chi_generate_s,
            prof.chi_count_s, prof.chi_encode_s, (unsigned long long)ru.ru_maxrss);
    }
    std::fprintf(stderr,
        "XSA_CHI_UNION_STREAM reason=%s fragments=%zu runs=%llu ranges=%zu raw=%llu "
        "distinct=%llu duplicates=%llu min_range=%llu max_range=%llu generation_s=%.6f "
        "count_s=%.6f encode_s=%.6f seal_s=%.6f external=%d\n",
        reason, nfrag, (unsigned long long)prof.chi_runs, range_count,
        (unsigned long long)raw, (unsigned long long)chi,
        (unsigned long long)duplicates, (unsigned long long)min_range,
        (unsigned long long)max_range, prof.chi_generate_s, prof.chi_count_s,
        prof.chi_encode_s, prof.m5_seal_s, int(external));
    std::fprintf(stderr,
        "XSA_CHI_UNION_SORTED fragments=%zu ranges=%zu raw=%llu distinct=%llu "
        "duplicates=%llu min_range=%llu max_range=%llu external=%d\n",
        nfrag, range_count, (unsigned long long)raw, (unsigned long long)chi,
        (unsigned long long)duplicates, (unsigned long long)min_range,
        (unsigned long long)max_range, int(external));
    std::fprintf(stderr,
        "BOUNDARY_FULL_M5 fragments=%zu raw=%llu chi=%llu overlaps=%llu bytes=%llu union=%s\n",
        nfrag, (unsigned long long)raw, (unsigned long long)chi,
        (unsigned long long)duplicates, (unsigned long long)out.ms.back().bytes,
        external ? "external_sorted" : "sorted");
    (void)t_begin;
}

struct M13ChunkInfo { uint32_t crc = ~0u; };

static void write_full_container(const std::string& path, const CorpusCodes& codes,
                                 unsigned sa_stride, u64 n,
                                 const std::vector<std::string>& fragment_paths,
                                 const std::vector<std::string>& chi_paths,
                                 const std::string& chi_union, u64 grant,
                                 const std::string& trailer_path, int lanes,
                                 AssemblyProfile& prof,
                                 const std::string& direct_workdir = "") {
    const double t_total0 = now_s();
    prof.lanes = u64(std::max(1, lanes));
    check(!fragment_paths.empty(), "no fragments");
    const size_t nfrag = fragment_paths.size();
    const u64 stride = 1ULL << sa_stride;
    check(sa_stride < 63, "sa stride");

    // Pass 0: headers, chain validation, totals.
    const double t_hdr0 = now_s();
    u64 row_at = 0, run_at = 0;
    std::array<u64, 256> code_runs{};
    std::vector<FragMeta> meta(nfrag);
    FragHeader prev{};
    bool have_prev = false;
    for (size_t i = 0; i < nfrag; ++i) {
        const std::string& p = fragment_paths[i];
        int fd = ::open(p.c_str(), O_RDONLY | O_CLOEXEC);
        check(fd >= 0, "open " + p + ": " + std::strerror(errno));
        struct stat st {};
        check(::fstat(fd, &st) == 0 && st.st_size >= (off_t)sizeof(FragHeader), p + ": short fragment header");
        const u64 bytes = u64(st.st_size);
        FragHeader h{};
        pf_pread_full(fd, &h, sizeof(h), 0, "fragment header");
        check(::close(fd) == 0, "close " + p);
        check(!std::memcmp(h.magic, FRAG_MAGIC, 8), p + ": bad fragment magic");
        check(h.version == FRAG_VERSION, p + ": fragment version");
        check(h.header_bytes == sizeof(FragHeader), p + ": fragment header length");
        check(h.payload_bytes == bytes - sizeof(FragHeader), p + ": fragment payload length");
        check(h.block_count <= (1u << 20) && h.m11_count <= (1ull << 40) &&
              h.m12_count <= (1ull << 40) && h.m13_count <= (1ull << 40),
              p + ": unreasonable fragment counts");
        check(h.range_id == i, "stream fragment range id");
        check(h.row_base == row_at, "stream fragment row base");
        check(h.run_base == run_at, "stream fragment run base");
        check(h.row_at_start == h.first_run_row, "stream fragment first-run/row-at-start");
        if (h.start_open_flag)
            check(h.first_run_row <= h.row_base, "stream open run starts after range");
        else
            check(h.first_run_row == h.row_base, "stream fresh fragment starts mid-run");
        if (have_prev) {
            if (prev.open_flag) {
                check(h.start_open_flag, "stream open run not inherited");
                check(h.start_open_code == prev.open_code &&
                      h.start_open_len == prev.open_len &&
                      h.start_open_tail == prev.open_tail &&
                      h.start_open_start_row == prev.open_start_row,
                      "stream open carry mismatch");
            } else {
                check(!h.start_open_flag, "stream fresh boundary starts open");
            }
            check(h.run_base == prev.run_base + prev.runs_closed,
                  "stream run base continuity");
        }
        meta[i].file_bytes = bytes; meta[i].h = h;
        row_at += h.row_count; run_at += h.runs_closed;
        for (unsigned c = 0; c < 256; ++c) code_runs[c] += h.code_runs[c];
        prev = h; have_prev = true;
    }
    check(have_prev && row_at == n, "stream fragment row coverage");
    check(!prev.open_flag, "stream ends with open run");
    check(run_at > 0, "stream has no runs");
    prof.runs = run_at; prof.rows = row_at;
    const u64 block_count = (run_at + BLOCK_RUNS - 1) / BLOCK_RUNS;
    const u64 want11 = (run_at + stride - 1) / stride;
    const u64 want12 = (run_at + PF_RUNSTART_STRIDE - 1) / PF_RUNSTART_STRIDE;
    check(block_count <= SIZE_MAX / 16, "m1 directory size overflow");
    prof.header_s = now_s() - t_hdr0;

    ::unlink(path.c_str());
    const bool direct = !direct_workdir.empty() && direct_m1_checkpoint_complete(direct_workdir);
    DirectM1Checkpoint direct_ckpt{};
    std::unique_ptr<ContainerOut> out_holder;
    if (direct) {
        direct_ckpt = read_direct_m1_checkpoint(direct_workdir);
        check(direct_ckpt.range_count == nfrag,
              "direct m1 checkpoint range count differs from fragments");
        check(direct_ckpt.runs_total == run_at,
              "direct m1 checkpoint run total differs from fragments");
        check(direct_ckpt.block_count == block_count,
              "direct m1 checkpoint block count differs from canonical run grid");
        for (size_t i = 0; i < nfrag; ++i)
            check(meta[i].h.block_count == 0,
                  "direct m1 checkpoint with staged fragment m1 blocks at range " + num(i));
        const std::string partial = path + ".partial";
        struct stat pst {};
        check(::stat(partial.c_str(), &pst) == 0, "direct m1 container partial missing");
        check(u64(pst.st_size) == 64 + 2336 + direct_ckpt.payload_bytes,
              "direct m1 container partial length differs from checkpoint");
        out_holder = std::make_unique<ContainerOut>(path, 10, true, true);
    } else {
        ::unlink((path + ".partial").c_str());
        out_holder = std::make_unique<ContainerOut>(path, 10, true);
    }
    ContainerOut& out = *out_holder;
    out.hashDiagnostics = false;
    out.writeVersion = 10;
    out.profile = true;
    if (direct) {
        const std::array<u8, 2336> want_header = direct_m1_member_header(codes.freq);
        std::array<u8, 2336> got_header{};
        pf_pread_full(out.fd, got_header.data(), got_header.size(), 64,
                      "direct m1 member header verify");
        check(got_header == want_header,
              "direct m1 member header differs from the canonical codebook");
        out.ms[0].bytes = 2336 + direct_ckpt.payload_bytes;
        out.ms[0].count = 0;
        out.ms[0].checksum = u32(direct_ckpt.m1_crc);
        out.extent = 64 + out.ms[0].bytes;
        out.streamIdx = 0;
        prof.blocks = block_count;
        prof.payload_bytes = direct_ckpt.payload_bytes;
        prof.directory_bytes = direct_ckpt.directory_bytes;
        prof.m1_direct_blocks = direct_ckpt.direct_blocks;
        prof.m1_seam_blocks = direct_ckpt.seam_blocks;
    } else {
        Blocks blocks(out, codes.freq, sa_stride);
        (void)blocks; // canonical m1 header/codebook
    }

    const int dir_fd = chi_temp(path + ".m1dir");
    std::vector<u8> dir_buf; dir_buf.reserve(1 << 16);
    std::vector<u8> m1_buf; m1_buf.reserve(8u << 20);
    u64 sink_payload = 0, sink_blocks = 0, sink_dir_bytes = 0;
    auto sink = [&](BlockResult& r) {
        check(r.block_index == sink_blocks, "stream block order");
        check(r.directory.size() == 1, "stream block encoder directory shape");
        const u64 off = sink_payload, bits = r.directory[0][1];
        u8 ent[16];
        std::memcpy(ent, &off, 8); std::memcpy(ent + 8, &bits, 8);
        dir_buf.insert(dir_buf.end(), ent, ent + 16);
        sink_dir_bytes += 16;
        if (dir_buf.size() >= (1u << 16)) {
            pf_write_full(dir_fd, dir_buf.data(), dir_buf.size(), "m1 directory spill");
            dir_buf.clear();
        }
        sink_payload += r.payload.size();
        m1_buf.insert(m1_buf.end(), r.payload.begin(), r.payload.end());
        if (m1_buf.size() >= (8u << 20)) {
            out.append(m1_buf.data(), m1_buf.size());
            m1_buf.clear();
        }
        ++sink_blocks;
    };
    StreamingBlockPool pool(direct ? 1 : std::max(1, lanes),
                            direct ? 4 : size_t(std::max(2, lanes)) * 4, sink);

    std::array<u64, 256> m13_seen{}, m13_prev_run{}, m13_prev_occ{};
    m13_seen.fill(0); m13_prev_run.fill(0); m13_prev_occ.fill(0);
    std::vector<std::array<u64, 256>> frag_m13_counts(nfrag), frag_m13_first_occ(nfrag);
    std::vector<std::array<u64, 256>> frag_m13_last_occ(nfrag);
    for (size_t i = 0; i < nfrag; ++i) {
        frag_m13_counts[i].fill(0);
        frag_m13_first_occ[i].fill(0);
        frag_m13_last_occ[i].fill(0);
    }
    std::array<std::vector<std::pair<u64, u64>>, 256> m13_l2;
    std::vector<u64> m12_l2;
    m12_l2.reserve(size_t((run_at + PF_RUNSTART_L2 - 1) / PF_RUNSTART_L2));
    u64 m11_seen = 0, m12_seen = 0, m13_total = 0;
    std::unique_ptr<BlockTask> cur;
    auto submit_current = [&] {
        if (!cur) return;
        ++prof.m1_seam_blocks;
        pool.submit(std::move(cur));
    };
    auto submit_final_block = [&](FragReader& r, const BlockFragDisk& b) {
        check(b.heads_nbits <= 65535 && b.lengths_nbits <= 65535,
              "v10 block bit counts overflow");
        check(b.heads_bytes == (b.heads_nbits + 7) / 8 &&
              b.lengths_bytes == (b.lengths_nbits + 7) / 8,
              "direct block bitstream shape");
        auto task = std::make_unique<BlockTask>();
        task->block_index = b.block_index;
        task->first_run = b.first_run;
        task->run_count = b.run_count;
        const size_t bits_bytes = size_t(b.heads_bytes + b.lengths_bytes);
        const size_t pad = (0 - bits_bytes) & 7;
        task->final_payload.assign(bits_bytes + pad, 0);
        r.copy(task->final_payload.data(), size_t(b.heads_bytes));
        r.copy(task->final_payload.data() + b.heads_bytes, size_t(b.lengths_bytes));
        task->final_directory = {0, b.heads_nbits | (b.lengths_nbits << 32)};
        task->finalized = true;
        pool.submit(std::move(task));
    };

    const double t_ing0 = now_s();
    // Validate every fragment checksum concurrently: the FNV walk is
    // independent per fragment, so a bounded worker set verifies the exact
    // same header-zeroed + payload digest before the ordered ingest loop
    // reads the validated payloads without repeating the serial hash.
    {
        const size_t want = size_t(lanes > 0 ? lanes : 1);
        const size_t workers_n = std::max<size_t>(1, std::min<size_t>(want, std::min<size_t>(nfrag, 32)));
        std::atomic<size_t> next_fnv{0};
        std::mutex err_mu; std::exception_ptr first_error;
        auto verify = [&] {
            std::vector<u8> buf(1u << 20);
            try {
                for (;;) {
                    const size_t i = next_fnv.fetch_add(1, std::memory_order_relaxed);
                    if (i >= nfrag) break;
                    const std::string& p = fragment_paths[i];
                    int fd = ::open(p.c_str(), O_RDONLY | O_CLOEXEC);
                    check(fd >= 0, "open " + p + ": " + std::strerror(errno));
                    FragHeader hz = meta[i].h; hz.checksum = 0;
                    u64 h = fnv(&hz, sizeof(hz));
                    const u64 end = meta[i].file_bytes;
                    for (u64 at = sizeof(FragHeader); at < end;) {
                        const size_t z = size_t(std::min<u64>(buf.size(), end - at));
                        pf_pread_full(fd, buf.data(), z, at, "fragment stream");
                        h = fnv(buf.data(), z, h);
                        at += z;
                    }
                    check(::close(fd) == 0, "close " + p);
                    if (h != meta[i].h.checksum)
                        throw std::runtime_error(p + ": fragment checksum");
                }
            } catch (...) {
                std::lock_guard<std::mutex> lock(err_mu);
                if (!first_error) first_error = std::current_exception();
            }
        };
        std::vector<std::thread> workers;
        workers.reserve(workers_n);
        for (size_t t = 0; t < workers_n; ++t) workers.emplace_back(verify);
        for (auto& th : workers) th.join();
        if (first_error) std::rethrow_exception(first_error);
    }
    std::vector<u64> m11_buf(1u << 16);
    std::vector<u64> m12_buf(1u << 16);
    std::vector<M13FinalDisk> m13_buf(4096);
    for (size_t i = 0; i < nfrag; ++i) {
        const double t_meta0 = now_s();
        const std::string& p = fragment_paths[i];
        const FragHeader& h = meta[i].h;
        int fd = ::open(p.c_str(), O_RDONLY | O_CLOEXEC);
        check(fd >= 0, "open " + p + ": " + std::strerror(errno));
        FragHeader hz = h; hz.checksum = 0;
        FragReader r(fd, p, meta[i].file_bytes, h.checksum, hz, false);

        std::vector<BlockFragDisk> bd(size_t(h.block_count));
        r.copy(bd.data(), bd.size() * sizeof(BlockFragDisk));
        u64 bits_bytes = 0;
        for (const auto& b : bd) {
            check(b.heads_bytes == (b.heads_nbits + 7) / 8 &&
                  b.lengths_bytes == (b.lengths_nbits + 7) / 8,
                  p + ": bitstream byte/bit disagreement");
            check(b.run_count > 0 && b.run_count <= BLOCK_RUNS &&
                  b.block_index == b.first_run / BLOCK_RUNS &&
                  b.first_run % BLOCK_RUNS + b.run_count <= BLOCK_RUNS,
                  p + ": invalid block segment geometry");
            check(b.heads_bytes <= UINT64_MAX - bits_bytes, p + ": block bitstream size overflow");
            bits_bytes += b.heads_bytes;
            check(b.lengths_bytes <= UINT64_MAX - bits_bytes, p + ": block bitstream size overflow");
            bits_bytes += b.lengths_bytes;
        }
        u64 off = sizeof(FragHeader) + bd.size() * sizeof(BlockFragDisk);
        check(off <= meta[i].file_bytes && bits_bytes <= meta[i].file_bytes - off,
              p + ": block bitstreams overrun fragment");
        off += bits_bytes;
        meta[i].m11_off = off;
        check(h.sa_stride >= 1 && h.sa_stride <= 40, p + ": fragment m11 stride");
        check(h.m11_count <= (meta[i].file_bytes - off) / 8,
              p + ": m11 count exceeds payload");
        off += h.m11_count * 8;
        meta[i].m12_off = off;
        check(h.m12_count <= (meta[i].file_bytes - off) / 8,
              p + ": m12 count exceeds payload");
        off += h.m12_count * 8;
        meta[i].m13_off = off;
        check(meta[i].file_bytes >= off && meta[i].file_bytes - off >= sizeof(M13StageDirDisk),
              p + ": m13 directory overrun");
        check(h.m13_count <= (meta[i].file_bytes - off - sizeof(M13StageDirDisk)) / sizeof(M13FinalDisk),
              p + ": m13 count exceeds payload");
        off += sizeof(M13StageDirDisk) + h.m13_count * sizeof(M13FinalDisk);
        check(off == meta[i].file_bytes, p + ": trailing bytes inside fragment payload");
        prof.ingest_meta_s += now_s() - t_meta0;

        const double t_blk0 = now_s();
        for (const auto& b : bd) {
            if (cur && cur->block_index != b.block_index) {
                check(b.block_index > cur->block_index && cur->run_count == BLOCK_RUNS,
                      "stream partial block before next block");
                submit_current();
            }
            if (!cur && b.block_index == b.first_run / BLOCK_RUNS &&
                b.first_run % BLOCK_RUNS == 0 && b.run_count == BLOCK_RUNS) {
                // A complete canonical block inside one range is already in
                // final padded payload form: append it directly through the
                // ordered sink, never bit-concatenating or re-encoding it.
                submit_final_block(r, b);
                ++prof.m1_direct_blocks;
                continue;
            }
            if (!cur) {
                cur = std::make_unique<BlockTask>();
                cur->block_index = b.block_index;
                cur->first_run = b.first_run;
            }
            check(cur->block_index == b.block_index &&
                  cur->first_run + cur->run_count == b.first_run,
                  "stream block segment continuity");
            const u8* hb = r.take(size_t(b.heads_bytes));
            append_bits_ptr(cur->heads, hb, b.heads_nbits);
            const u8* lb = r.take(size_t(b.lengths_bytes));
            append_bits_ptr(cur->lengths, lb, b.lengths_nbits);
            cur->run_count += b.run_count;
            check(cur->run_count <= BLOCK_RUNS, "stream block overflow");
            if (cur->run_count == BLOCK_RUNS) submit_current();
        }
        prof.ingest_block_s += now_s() - t_blk0;

        const double t_m11_0 = now_s();
        for (u64 left = h.m11_count; left;) {
            const size_t take = size_t(std::min<u64>(left, m11_buf.size()));
            r.copy(m11_buf.data(), take * 8);
            check(m11_seen + take <= want11, "stream m11 grid");
            m11_seen += take;
            left -= take;
        }
        prof.ingest_m11_s += now_s() - t_m11_0;

        const double t_m12_0 = now_s();
        for (u64 left = h.m12_count; left;) {
            const size_t take = size_t(std::min<u64>(left, m12_buf.size()));
            r.copy(m12_buf.data(), take * 8);
            check(m12_seen + take <= want12, "stream m12 grid");
            for (size_t q = 0; q < take; ++q) {
                check(m12_buf[q] < n, "stream m12 row range");
                if ((m12_seen + q) % (PF_RUNSTART_L2 / PF_RUNSTART_STRIDE) == 0)
                    m12_l2.push_back(m12_buf[q]);
            }
            m12_seen += take;
            left -= take;
        }
        prof.ingest_m12_s += now_s() - t_m12_0;

        const double t_m13_0 = now_s();
        M13StageDirDisk dir{};
        r.copy(&dir, sizeof(dir));
        u64 dir_total = 0;
        for (unsigned c = 0; c < 256; ++c) {
            const u64 cnt = dir.count[c];
            check(cnt <= h.m13_count, p + ": m13 directory count");
            check(dir_total + cnt >= dir_total, p + ": m13 directory count overflow");
            dir_total += cnt;
            frag_m13_counts[i][c] = cnt;
            frag_m13_first_occ[i][c] = dir.first_occ[c];
            frag_m13_last_occ[i][c] = dir.last_occ[c];
        }
        check(dir_total == h.m13_count, p + ": m13 directory count");
        for (unsigned c = 0; c < 256; ++c) {
            const u64 cnt = dir.count[c];
            if (!cnt) {
                check(dir.first_occ[c] == 0 && dir.last_occ[c] == 0,
                      p + ": m13 empty directory state");
                continue;
            }
            check(dir.first_occ[c] <= dir.last_occ[c] && dir.last_occ[c] < code_runs[c],
                  p + ": stream m13 occ range");
            u64 occ = dir.first_occ[c];
            for (u64 j = 0; j < cnt;) {
                const size_t take = size_t(std::min<u64>(cnt - j, m13_buf.size()));
                r.copy(m13_buf.data(), take * sizeof(M13FinalDisk));
                for (size_t q = 0; q < take; ++q, ++j) {
                    const M13FinalDisk& s = m13_buf[q];
                    if (s.run >= run_at)
                        throw std::runtime_error(p + ": stream m13 range");
                    if (occ >= code_runs[c])
                        throw std::runtime_error(p + ": stream m13 occ range");
                    const u64 gidx = m13_seen[c];
                    if (gidx % PF_RUNDIR_L2 == 0) m13_l2[c].push_back({s.cum, s.run});
                    if (gidx == 0) {
                        if (occ > PF_RUNDIR_OCC)
                            throw std::runtime_error(p + ": stream m13 first gap");
                    } else {
                        if (!(s.run > m13_prev_run[c] && occ > m13_prev_occ[c]))
                            throw std::runtime_error(p + ": stream m13 order");
                        if (occ - m13_prev_occ[c] > PF_RUNDIR_OCC)
                            throw std::runtime_error(p + ": stream m13 gap");
                    }
                    m13_prev_run[c] = s.run; m13_prev_occ[c] = occ;
                    ++m13_seen[c]; ++m13_total;
                    if (j + 1 < cnt) {
                        if (!(s.stride > 0 && s.stride <= PF_RUNDIR_OCC))
                            throw std::runtime_error(p + ": stream m13 gap");
                        occ += s.stride;
                        if (occ >= code_runs[c])
                            throw std::runtime_error(p + ": stream m13 occ range");
                    } else {
                        if (s.stride != 0)
                            throw std::runtime_error(p + ": stream m13 staged tail stride");
                        if (occ != dir.last_occ[c])
                            throw std::runtime_error(p + ": stream m13 staged tail occ");
                    }
                }
            }
        }
        prof.ingest_m13_s += now_s() - t_m13_0;
        r.finish();
        prof.ingest_fill_s += r.fill_s;
        check(::close(fd) == 0, "close " + p);
    }
    prof.ingest_s = now_s() - t_ing0;
    submit_current();
    const double t_drain0 = now_s();
    const u64 drained = pool.finish();
    prof.drain_s = now_s() - t_drain0;
    check(direct || drained == block_count, "stream encoded block count");
    prof.blocks = direct ? block_count : drained;
    for (double v : pool.encode_) prof.encode_s += v;
    for (double v : pool.wait_) prof.wait_s += v;
    prof.max_queue = pool.max_queue_;
    check(direct || sink_blocks == block_count, "m1 sink block count");
    check(prof.m1_direct_blocks + prof.m1_seam_blocks == block_count,
          "m1 direct/seam block classification");
    const double t_m1dir0 = now_s();
    if (direct) {
        const std::string dir_path = direct_m1_dir_path(direct_workdir);
        struct stat dst {};
        check(::stat(dir_path.c_str(), &dst) == 0 &&
              u64(dst.st_size) == direct_ckpt.directory_bytes,
              "direct m1 directory stage missing or wrong length");
        const int dfd = ::open(dir_path.c_str(), O_RDONLY | O_CLOEXEC);
        check(dfd >= 0, "open direct m1 directory stage " + dir_path);
        std::vector<u8> bufr(1u << 16);
        u64 at = 0, dir_fnv = 1469598103934665603ULL;
        while (at < direct_ckpt.directory_bytes) {
            const size_t z = size_t(std::min<u64>(bufr.size(), direct_ckpt.directory_bytes - at));
            pf_pread_full(dfd, bufr.data(), z, at, "direct m1 directory stage read");
            dir_fnv = fnv(bufr.data(), z, dir_fnv);
            out.append(bufr.data(), z);
            at += z;
        }
        check(::close(dfd) == 0, "close direct m1 directory stage");
        check(dir_fnv == direct_ckpt.directory_fnv,
              "direct m1 directory stage digest differs from checkpoint");
    } else {
        if (!dir_buf.empty()) {
            pf_write_full(dir_fd, dir_buf.data(), dir_buf.size(), "m1 directory spill");
            dir_buf.clear();
        }
        if (!m1_buf.empty()) {
            out.append(m1_buf.data(), m1_buf.size());
            m1_buf.clear();
        }
        check(sink_dir_bytes == block_count * 16, "m1 directory byte count");
        std::vector<u8> copy_buf(1u << 20);
        for (u64 at = 0; at < sink_dir_bytes;) {
            const size_t z = size_t(std::min<u64>(copy_buf.size(), sink_dir_bytes - at));
            pf_pread_full(dir_fd, copy_buf.data(), z, at, "m1 directory copy");
            out.write(copy_buf.data(), z);
            at += z;
        }
    }
    check(::close(dir_fd) == 0, "close m1 directory spill");
    out.ms[0].count = run_at;
    prof.directory_bytes = direct ? direct_ckpt.directory_bytes : sink_dir_bytes;
    prof.payload_bytes = direct ? direct_ckpt.payload_bytes : sink_payload;
    check(out.ms[0].bytes ==
              2336 + prof.payload_bytes + prof.directory_bytes,
          "m1 member byte count");
    prof.m1_dir_s = now_s() - t_m1dir0;
    if (direct) {
        std::fprintf(stderr,
            "RANGE_FRAG_M1_ADOPT mode=direct path=%s ranges=%zu runs=%llu blocks=%llu "
            "direct_blocks=%llu seam_blocks=%llu payload_bytes=%llu "
            "directory_bytes=%llu m1_crc=%llu directory_fnv=%llu\n",
            path.c_str(), nfrag, (unsigned long long)run_at,
            (unsigned long long)block_count,
            (unsigned long long)direct_ckpt.direct_blocks,
            (unsigned long long)direct_ckpt.seam_blocks,
            (unsigned long long)direct_ckpt.payload_bytes,
            (unsigned long long)direct_ckpt.directory_bytes,
            (unsigned long long)direct_ckpt.m1_crc,
            (unsigned long long)direct_ckpt.directory_fnv);
    }

    check(m11_seen == want11, "stream m11 sample count");
    check(m12_seen == want12, "stream m12 sample count");
    const u64 m12_l2_want = (run_at + PF_RUNSTART_L2 - 1) / PF_RUNSTART_L2;
    check(m12_l2.size() == m12_l2_want, "stream m12 l2 count");
    u64 m13_presence = 0;
    for (unsigned c = 0; c < 256; ++c) {
        const u64 total = code_runs[c];
        check((total != 0) == (m13_seen[c] != 0), "stream m13 presence");
        if (m13_seen[c])
            check(total - m13_prev_occ[c] <= PF_RUNDIR_OCC, "stream m13 final gap");
        m13_presence += m13_seen[c];
    }
    check(m13_presence == m13_total, "stream m13 count");
    prof.m11_count = want11; prof.m12_count = want12; prof.m13_count = m13_total;

    // ---- chi / m5
    build_m5_streaming(out, n, chi_paths, chi_union, grant, lanes, prof);

    // ---- m4, m7, m10
    out.begin(4, 4, 0); out.num(0x434e4158, 4); out.num(0);
    out.begin(7, 7, 256); out.write(codes.map, sizeof(codes.map));
    out.begin(10, 110, run_at);

    // ---- m11 streamed from the fragments
    const double t_m11w0 = now_s();
    out.begin(11, 111, want11); out.num(sa_stride); out.num(want11);
    {
        std::vector<u8> rbuf(1u << 20);
        std::vector<u64> stage;
        stage.reserve(1u << 16);
        u64 seen = 0;
        for (size_t i = 0; i < nfrag; ++i) {
            int fd = ::open(fragment_paths[i].c_str(), O_RDONLY | O_CLOEXEC);
            check(fd >= 0, "open " + fragment_paths[i]);
            const u64 bytes = meta[i].h.m11_count * 8;
            for (u64 at = 0; at < bytes;) {
                const size_t chunk = size_t(std::min<u64>(rbuf.size(), bytes - at));
                check(chunk % 8 == 0, "m11 stream alignment");
                pf_pread_full(fd, rbuf.data(), chunk, meta[i].m11_off + at, "m11 stream");
                for (size_t q = 0; q < chunk; q += 8) {
                    M11Disk d{};
                    std::memcpy(&d.tail, rbuf.data() + q, 8);
                    check(seen < want11, "m11 stream grid");
                    stage.push_back(d.tail);
                    ++seen;
                    if (stage.size() == stage.capacity()) {
                        out.write(stage.data(), stage.size() * 8);
                        stage.clear();
                    }
                }
                at += chunk;
            }
            check(::close(fd) == 0, "close " + fragment_paths[i]);
        }
        if (!stage.empty()) out.write(stage.data(), stage.size() * 8);
        check(seen == want11, "m11 stream count");
    }
    prof.m11_s = now_s() - t_m11w0;

    // ---- m12 streamed from the fragments
    const double t_m12w0 = now_s();
    out.begin(12, 112, want12);
    for (u64 v : std::array<u64, 8>{PF_RUNSTART_STRIDE, want12, run_at, n,
                                    PF_RUNSTART_L2, m12_l2_want, 64,
                                    64 + 8 * m12_l2_want}) out.num(v);
    {
        NumBuf b;
        for (u64 v : m12_l2) b.put(out, v);
        u64 seen = 0;
        std::vector<u8> rbuf(1u << 20);
        for (size_t i = 0; i < nfrag; ++i) {
            int fd = ::open(fragment_paths[i].c_str(), O_RDONLY | O_CLOEXEC);
            check(fd >= 0, "open " + fragment_paths[i]);
            const u64 bytes = meta[i].h.m12_count * 8;
            for (u64 at = 0; at < bytes;) {
                const size_t chunk = size_t(std::min<u64>(rbuf.size(), bytes - at));
                check(chunk % 8 == 0, "m12 stream alignment");
                pf_pread_full(fd, rbuf.data(), chunk, meta[i].m12_off + at, "m12 stream");
                for (size_t q = 0; q < chunk; q += 8) {
                    M12Disk d{};
                    std::memcpy(&d.row, rbuf.data() + q, 8);
                    check(seen < want12, "m12 stream grid");
                    b.put(out, d.row);
                    ++seen;
                }
                at += chunk;
            }
            check(::close(fd) == 0, "close " + fragment_paths[i]);
        }
        b.flush(out);
        check(seen == want12, "m12 stream count");
    }
    prof.m12_s = now_s() - t_m12w0;

    // ---- m13 header/counts/l2, then parallel direct scatter of entries
    std::vector<std::array<u64, 256>> m13_base(nfrag), m13_next(nfrag);
    {
        std::array<u64, 256> running{};
        running.fill(0);
        for (size_t i = 0; i < nfrag; ++i) {
            m13_base[i] = running;
            for (unsigned c = 0; c < 256; ++c) running[c] += frag_m13_counts[i][c];
        }
        for (unsigned c = 0; c < 256; ++c) {
            u64 next = code_runs[c];
            for (size_t i = nfrag; i-- > 0;) {
                if (frag_m13_counts[i][c]) {
                    m13_next[i][c] = next;
                    next = frag_m13_first_occ[i][c];
                } else {
                    m13_next[i][c] = next;
                }
            }
        }
    }
    const double t_m13h0 = now_s();
    u64 l2total = 0;
    for (unsigned c = 0; c < 256; ++c) l2total += m13_l2[c].size();
    const u64 l2off = 72 + 8 * (256 + 257);
    const u64 entoff = l2off + 16 * l2total;
    out.begin(13, 115, m13_total);
    for (u64 v : std::array<u64, 9>{PF_RUNDIR_OCC, PF_RUNDIR_GAP, 256, PF_RUNDIR_L2,
                                    m13_total, n, run_at, entoff, l2off}) out.num(v);
    {
        NumBuf b;
        for (unsigned c = 0; c < 256; ++c) b.put(out, m13_seen[c]);
        u64 offsets[257];
        offsets[0] = 0;
        for (unsigned c = 0; c < 256; ++c) offsets[c + 1] = offsets[c] + m13_seen[c];
        for (unsigned c = 0; c < 256; ++c) b.put(out, offsets[c]);
        b.put(out, offsets[256]);
        for (unsigned c = 0; c < 256; ++c)
            for (const auto& e : m13_l2[c]) { b.put(out, e.first); b.put(out, e.second); }
        b.flush(out);
    }
    check(out.ms.back().bytes == entoff, "run directory prefix size");
    prof.m13_header_s = now_s() - t_m13h0;

    const double t_m13e0 = now_s();
    const u64 m13_member_off = out.ms.back().offset;
    std::array<u64, 256> m13_symbol_off{};
    {
        u64 sym = 0;
        for (unsigned c = 0; c < 256; ++c) { m13_symbol_off[c] = sym; sym += m13_seen[c]; }
        check(sym == m13_total, "m13 symbol offsets");
    }
    std::vector<std::array<M13ChunkInfo, 256>> chunk_info(nfrag);
    for (size_t i = 0; i < nfrag; ++i)
        for (unsigned c = 0; c < 256; ++c) chunk_info[i][c].crc = ~0u;
    {
        const size_t workers_n = std::max<size_t>(1, std::min<size_t>(
            lanes > 0 ? size_t(lanes) : size_t(1), nfrag));
        std::atomic<size_t> next{0};
        std::mutex err_mu; std::exception_ptr first_error;
        auto worker = [&] {
            std::vector<u8> rbuf(1u << 20);
            try {
                for (;;) {
                    const size_t i = next.fetch_add(1, std::memory_order_relaxed);
                    if (i >= nfrag) break;
                    const std::string& p = fragment_paths[i];
                    int fd = ::open(p.c_str(), O_RDONLY | O_CLOEXEC);
                    check(fd >= 0, "open " + p);
                    u64 src_off = meta[i].m13_off + sizeof(M13StageDirDisk);
                    for (unsigned c = 0; c < 256; ++c) {
                        const u64 cnt = frag_m13_counts[i][c];
                        if (!cnt) continue;
                        const u64 bytes = cnt * sizeof(M13FinalDisk);
                        check(src_off <= meta[i].file_bytes &&
                              bytes <= meta[i].file_bytes - src_off,
                              "m13 fragment count overflow");
                        const u64 last_occ = frag_m13_last_occ[i][c];
                        const u64 next_occ = m13_next[i][c];
                        check(next_occ > last_occ, "m13 final occ");
                        const u64 gap = next_occ - last_occ;
                        check(gap > 0 && gap <= PF_RUNDIR_OCC, "m13 final stride");
                        const u64 dest_off = entoff +
                            24 * (m13_symbol_off[c] + m13_base[i][c]);
                        const u64 last_rel = (cnt - 1) * sizeof(M13FinalDisk);
                        uint32_t crc = ~0u;
                        for (u64 at = 0; at < bytes;) {
                            size_t chunk = size_t(std::min<u64>(rbuf.size(), bytes - at));
                            chunk = (chunk / sizeof(M13FinalDisk)) * sizeof(M13FinalDisk);
                            check(chunk > 0, "m13 stream chunk");
                            pf_pread_full(fd, rbuf.data(), chunk, src_off + at, "m13 entry stream");
                            if (at <= last_rel && last_rel < at + chunk) {
                                const size_t rel = size_t(last_rel - at) + 16;
                                std::memcpy(rbuf.data() + rel, &gap, 8);
                            }
                            pf_pwrite_full_or_seek(out.fd, rbuf.data(), chunk,
                                                   m13_member_off + dest_off + at);
                            crc = sxi::crc(crc, rbuf.data(), chunk);
                            at += chunk;
                        }
                        chunk_info[i][c].crc = crc;
                        src_off += bytes;
                    }
                    check(src_off == meta[i].m13_off + sizeof(M13StageDirDisk) +
                          meta[i].h.m13_count * sizeof(M13FinalDisk),
                          "m13 fragment count mismatch");
                    check(::close(fd) == 0, "close " + p);
                }
            } catch (...) {
                std::lock_guard<std::mutex> lock(err_mu);
                if (!first_error) first_error = std::current_exception();
            }
        };
        std::vector<std::thread> workers;
        workers.reserve(workers_n);
        for (size_t t = 0; t < workers_n; ++t) workers.emplace_back(worker);
        for (auto& th : workers) th.join();
        if (first_error) std::rethrow_exception(first_error);
    }
    {
        uint32_t state = out.ms.back().checksum;
        u64 rel_cursor = entoff;
        u64 sym_off = 0;
        for (unsigned c = 0; c < 256; ++c) {
            for (size_t i = 0; i < nfrag; ++i) {
                const u64 len = frag_m13_counts[i][c] * 24;
                if (!len) continue;
                const u64 expect = entoff + 24 * (sym_off + m13_base[i][c]);
                check(rel_cursor == expect, "m13 entry chunk offset");
                state = sxi::crc_combine(state, chunk_info[i][c].crc, len);
                rel_cursor += len;
            }
            sym_off += m13_seen[c];
        }
        check(rel_cursor == entoff + 24 * m13_total, "m13 entry byte coverage");
        out.ms.back().checksum = state;
        out.ms.back().bytes = rel_cursor;
        out.extent = std::max(out.extent, out.ms.back().offset + out.ms.back().bytes);
    }
    prof.m13_entries_s = now_s() - t_m13e0;

    // ---- m20 / m15 context trailer streamed from the fold output
    const double t_m200 = now_s();
    const int tfd = ::open(trailer_path.c_str(), O_RDONLY | O_CLOEXEC);
    check(tfd >= 0, "open context trailer " + trailer_path);
    struct stat tst {};
    check(::fstat(tfd, &tst) == 0 && tst.st_size >= 24, "short context trailer");
    const u64 trailer_bytes = u64(tst.st_size);
    auto pread_le = [&](u64 off) {
        u8 b[8];
        pf_pread_full(tfd, b, 8, off, "context trailer header");
        u64 v = 0; std::memcpy(&v, b, 8); return v;
    };
    const u64 m20_bytes = pread_le(0);
    check(m20_bytes <= trailer_bytes && 8 + m20_bytes + 16 <= trailer_bytes,
          "context trailer m20 extent");
    const u64 docs = pread_le(8 + m20_bytes);
    const u64 m15_bytes = pread_le(8 + m20_bytes + 8);
    check(docs > 0 && docs < n, "context trailer document count");
    check(24 + m20_bytes + m15_bytes == trailer_bytes, "context trailer length");
    auto stream_trailer_range = [&](u64 off, u64 bytes) {
        std::vector<u8> buf(1u << 20);
        for (u64 at = 0; at < bytes;) {
            const size_t z = size_t(std::min<u64>(buf.size(), bytes - at));
            pf_pread_full(tfd, buf.data(), z, off + at, "context trailer stream");
            out.write(buf.data(), z);
            at += z;
        }
    };
    out.begin(20, 20, n - 1);
    stream_trailer_range(8, m20_bytes);
    prof.m20_s = now_s() - t_m200;
    const double t_m150 = now_s();
    out.begin(15, 15, docs);
    stream_trailer_range(24 + m20_bytes, m15_bytes);
    check(::close(tfd) == 0, "close context trailer");
    prof.m15_s = now_s() - t_m150;

    const double t_fin0 = now_s();
    out.finish(n, 1, run_at, 1ull | 8 | 16 | PF_FLAG_M1_BLOCKED | 256 | 512);
    prof.finish_s = now_s() - t_fin0;
    prof.total_s = now_s() - t_total0;
    std::fprintf(stderr,
        "BOUNDARY_FULL_CONTAINER_WRITTEN path=%s runs=%llu m20_bytes=%llu docs=%llu m15_bytes=%llu\n",
        path.c_str(), (unsigned long long)run_at, (unsigned long long)m20_bytes,
        (unsigned long long)docs, (unsigned long long)m15_bytes);
}

static void print_assembly_profile(const AssemblyProfile& p) {
    const double sample_s = p.ingest_m11_s + p.ingest_m12_s + p.ingest_m13_s +
        p.m11_s + p.m12_s + p.m13_header_s + p.m13_entries_s;
    std::fprintf(stderr,
        "BOUNDARY_CONCAT_PROFILE ingest_s=%.6f drain_s=%.6f finalize_s=%.6f "
        "sample_s=%.6f encode_sum_s=%.6f wait_sum_s=%.6f blocks=%llu lanes=%llu queue=%llu "
        "m1_direct_blocks=%llu m1_seam_blocks=%llu\n",
        p.ingest_s, p.drain_s, p.m1_dir_s, sample_s, p.encode_s, p.wait_s,
        (unsigned long long)p.blocks, (unsigned long long)p.lanes,
        (unsigned long long)p.max_queue, (unsigned long long)p.m1_direct_blocks,
        (unsigned long long)p.m1_seam_blocks);
    std::fprintf(stderr,
        "BOUNDARY_ASSEMBLE_PROFILE total_s=%.6f header_s=%.6f ingest_s=%.6f "
        "ingest_fill_s=%.6f ingest_meta_s=%.6f ingest_block_s=%.6f "
        "ingest_m11_s=%.6f ingest_m12_s=%.6f ingest_m13_s=%.6f "
        "encode_sum_s=%.6f wait_sum_s=%.6f drain_s=%.6f m1_dir_s=%.6f "
        "chi_generate_s=%.6f chi_count_s=%.6f chi_encode_s=%.6f "
        "m5_pwrite_s=%.6f m5_crc_s=%.6f m5_seal_s=%.6f "
        "m11_s=%.6f m12_s=%.6f m13_header_s=%.6f m13_entries_s=%.6f "
        "m20_s=%.6f m15_s=%.6f finish_s=%.6f "
        "payload_bytes=%llu directory_bytes=%llu blocks=%llu m11=%llu m12=%llu "
        "m13=%llu chi_raw=%llu chi_distinct=%llu chi_overlaps=%llu chi_runs=%llu "
        "lanes=%llu\n",
        p.total_s, p.header_s, p.ingest_s, p.ingest_fill_s, p.ingest_meta_s,
        p.ingest_block_s, p.ingest_m11_s, p.ingest_m12_s, p.ingest_m13_s,
        p.encode_s, p.wait_s, p.drain_s, p.m1_dir_s,
        p.chi_generate_s, p.chi_count_s, p.chi_encode_s, p.m5_pwrite_s,
        p.m5_crc_s, p.m5_seal_s, p.m11_s, p.m12_s, p.m13_header_s,
        p.m13_entries_s, p.m20_s, p.m15_s, p.finish_s,
        (unsigned long long)p.payload_bytes, (unsigned long long)p.directory_bytes,
        (unsigned long long)p.blocks, (unsigned long long)p.m11_count,
        (unsigned long long)p.m12_count, (unsigned long long)p.m13_count,
        (unsigned long long)p.chi_raw, (unsigned long long)p.chi_distinct,
        (unsigned long long)p.chi_overlaps, (unsigned long long)p.chi_runs,
        (unsigned long long)p.lanes);
}

struct TestRun { u8 c; u64 len, h, t, row_start, row_end; };
static void write_reference_container(const std::string& path, const CorpusCodes& codes,
                                      unsigned sa_stride, u64 n,
                                      const std::vector<TestRun>& runs) {
    ::unlink(path.c_str()); ::unlink((path + ".partial").c_str());
    ContainerOut out(path, 10, true);
    Blocks blocks(out, codes.freq, sa_stride);
    for (const auto& r : runs) {
        NRun nr{}; nr.c = r.c; nr.len = r.len; nr.h = r.h; nr.t = r.t;
        blocks.add(nr);
    }
    blocks.finish(true);
    blocks.samples.row = n;
    write_tail_members(out, codes, sa_stride, n, blocks.runs, blocks.sparse, blocks.samples);
    out.finish(n, 1, blocks.runs, 1ull | 8 | 16 | PF_FLAG_M1_BLOCKED | 256 | 512);
}

struct MemberView { u32 id = 0, codec = 0; u64 offset = 0, bytes = 0, count = 0; u32 checksum = 0; };
static u64 get_le(const u8* p, unsigned n) {
    u64 v = 0; for (unsigned i = 0; i < n; ++i) v |= u64(p[i]) << (8 * i); return v;
}
static std::vector<MemberView> members(const std::string& path) {
    std::vector<u8> f = read_file(path);
    check(f.size() >= 64 && !std::memcmp(f.data(), "SXI2", 4), path + ": not SXI2");
    const u64 count = get_le(f.data() + 32, 4), length = get_le(f.data() + 40, 8);
    check(count > 0 && count <= 64 && length == f.size() && length >= 40 * count,
          path + ": invalid trailing directory");
    const u64 dir = length - 40 * count;
    std::vector<MemberView> out;
    for (u64 i = 0; i < count; ++i) {
        const u8* d = f.data() + dir + 40 * i;
        MemberView m;
        m.id = u32(get_le(d, 4)); m.codec = u32(get_le(d + 4, 4));
        m.offset = get_le(d + 8, 8); m.bytes = get_le(d + 16, 8);
        m.count = get_le(d + 24, 8); m.checksum = u32(get_le(d + 32, 4));
        check(m.offset <= length && m.bytes <= length - m.offset,
              path + ": member outside container");
        out.push_back(m);
    }
    return out;
}
static std::vector<u8> member_bytes(const std::string& path, u32 id) {
    for (const auto& m : members(path)) if (m.id == id) {
        std::vector<u8> f = read_file(path);
        return std::vector<u8>(f.begin() + m.offset, f.begin() + m.offset + m.bytes);
    }
    throw std::runtime_error(path + ": missing member m" + num(id));
}
static bool member_equal(const std::string& a, const std::string& b, u32 id) {
    std::vector<u8> x = member_bytes(a, id), y = member_bytes(b, id);
    return x.size() == y.size() && std::memcmp(x.data(), y.data(), x.size()) == 0;
}

} // namespace bf

namespace bf {

static u64 test_lcp(u64 row) {
    return (row * 0x9e3779b97f4a7c15ULL) >> 60;
}
static CarryIn replay_carry(const std::vector<TestRun>& runs, u64 total_rows, u64 at) {
    check(at < total_rows, "replay carry needs a row inside the corpus");
    size_t k = 0;
    while (k < runs.size() && runs[k].row_end <= at) ++k;
    check(k < runs.size(), "replay carry run lookup");
    CarryIn in;
    StreamRunIndex idx;
    for (size_t j = 0; j < k; ++j) idx.observe(j, runs[j].c, runs[j].len);
    in.run_base = k;
    in.idx_row = idx.row;
    std::copy(std::begin(idx.occ), std::end(idx.occ), in.occ.begin());
    std::copy(std::begin(idx.cum), std::end(idx.cum), in.cum.begin());
    std::copy(std::begin(idx.lastSample), std::end(idx.lastSample), in.lastSample.begin());
    std::copy(std::begin(idx.lastSampleOcc), std::end(idx.lastSampleOcc), in.lastSampleOcc.begin());
    if (at != runs[k].row_start) {
        in.open = true; in.c = runs[k].c; in.len = at - runs[k].row_start;
        in.h = runs[k].h; in.t = at - 1; in.start_row = runs[k].row_start;
        in.top = test_lcp(runs[k].row_start); in.interior = INF;
        for (u64 r = runs[k].row_start + 1; r < at; ++r)
            in.interior = std::min(in.interior, test_lcp(r));
        check(in.idx_row == runs[k].row_start, "open replay row base");
    } else {
        check(in.idx_row == at, "fresh replay row base");
    }
    return in;
}

static bool fresh_at(const std::vector<TestRun>& runs, u64 total_rows, u64 at) {
    if (at == total_rows) return true;
    size_t k = 0;
    while (k < runs.size() && runs[k].row_end <= at) ++k;
    check(k < runs.size(), "freshness run lookup");
    return at == runs[k].row_start;
}

static Frag encode_run_range(u64 range_id, const std::vector<TestRun>& runs,
                             u64 total_rows, u64 lo, u64 hi,
                             const CorpusCodes& codes, unsigned sa_stride) {
    check(lo < hi && hi <= total_rows, "synthetic range extent");
    CarryIn in = replay_carry(runs, total_rows, lo);
    FragEncoder enc(range_id, lo, hi - lo, in, codes, sa_stride);
    size_t k = 0;
    while (k < runs.size() && runs[k].row_end <= lo) ++k;
    u64 at = lo;
    while (at < hi) {
        check(k < runs.size(), "synthetic range run coverage");
        const u64 end = std::min(hi, runs[k].row_end);
        for (u64 r = at; r < end; ++r) enc.put_row(r, test_lcp(r), runs[k].c);
        at = end;
        if (at == runs[k].row_end) ++k;
    }
    return enc.finish(fresh_at(runs, total_rows, hi));
}

static std::vector<TestRun> make_runs(unsigned style, u64& total_rows) {
    std::vector<TestRun> runs;
    u64 row = 0, seed = style == 0 ? 0x123456789abcdefULL : 0x9e3779b97f4a7c15ULL;
    auto rnd = [&]() { seed ^= seed >> 12; seed ^= seed << 25; seed ^= seed >> 27;
                       return seed * 2685821657736338717ULL; };
    const u64 count = style == 0 ? 2600 : 3300;
    for (u64 i = 0; i < count; ++i) {
        u64 len = 1 + rnd() % (style == 0 ? 23 : 7);
        if (style == 1 && (i == 997 || i == 1024 || i == 2049)) len = 5000 + i;
        if (style == 1 && i == 1500) len = 30000;
        u8 c = u8(rnd() % 9);
        if (!runs.empty() && c == runs.back().c) c = u8((c + 1 + rnd() % 8) % 9);
        TestRun r; r.c = c; r.len = len; r.h = row; r.t = row + len - 1;
        r.row_start = row; row += len; r.row_end = row;
        runs.push_back(r);
    }
    total_rows = row;
    return runs;
}

static std::vector<u64> split_boundaries(const std::vector<TestRun>& runs,
                                         u64 total_rows, unsigned style) {
    std::vector<u64> b{0, total_rows};
    auto add = [&](u64 x) { if (x > 0 && x < total_rows) b.push_back(x); };
    if (style == 0) {
        for (u64 i : {1ull, 7ull, 1023ull, 1024ull, 1025ull, 2047ull, 2500ull})
            if (i < runs.size()) add(runs[i].row_start);
        for (u64 i : {2ull, 1022ull, 1024ull, 1026ull, 2048ull})
            if (i < runs.size()) add(runs[i].row_start + runs[i].len / 2);
    } else if (style == 1) {
        // Many cuts inside the long runs around canonical block boundaries,
        // plus arbitrary cuts in the small-run population.
        for (u64 i : {996ull, 997ull, 998ull, 1023ull, 1024ull, 1025ull, 1026ull,
                      1499ull, 1500ull, 1501ull, 2048ull, 2049ull, 2050ull}) {
            if (i >= runs.size()) continue;
            add(runs[i].row_start);
            for (unsigned q = 1; q < 8; ++q) add(runs[i].row_start + runs[i].len * q / 8);
        }
        u64 seed = 0xdeadbeef12345678ULL;
        for (unsigned i = 0; i < 160; ++i) {
            seed ^= seed >> 12; seed ^= seed << 25; seed ^= seed >> 27;
            add(1 + seed % (total_rows - 1));
        }
    }
    std::sort(b.begin(), b.end());
    b.erase(std::unique(b.begin(), b.end()), b.end());
    check(b.size() >= 2 && b.front() == 0 && b.back() == total_rows, "split coverage");
    return b;
}

static void expect_throw(const std::string& what, const std::function<void()>& fn) {
    bool threw = false;
    try { fn(); } catch (const std::exception&) { threw = true; }
    check(threw, "malformed fragment accepted: " + what);
}

// Exact-chi carry probe.  SweepImpl emits a witness when a raised threshold is
// later clamped below it; its witness set is therefore a function of the
// incoming 256-column state AND of the ordered per-run (code, head, tail, top,
// interior) sequence.  These checks record the two blockers for a single-pass
// fragment: (a) the same rows under a cold local sweep and under the exact
// carry emit different positions; (b) two runs with the same m1-visible
// (code, length) but different LCP/positions emit different positions, so a
// fragment m1 payload cannot reconstruct chi.
static void chi_carry_probe() {
    using Sink = std::function<void(u64)>;
    using Sweep = SweepImpl<Sink>;
    auto adv = [](Sweep& s, unsigned c, u64 h, u64 t, u64 top, u64 interior) {
        s.advance(NRun{uint8_t(c), 1, h, t}, top, interior);
    };
    // Same local run sequence: exact carry vs cold local sweep.
    auto local = [&](Sweep& s, std::vector<u64>& out) {
        adv(s, 1, 10, 11, 5, INF);
        adv(s, 2, 20, 21, 3, INF);
        adv(s, 3, 30, 31, 1, INF);
        s.finish();
        (void)out;
    };
    std::vector<u64> cold_out, hot_out;
    Sweep cold(10000, [&](u64 v) { cold_out.push_back(v); }, false);
    local(cold, cold_out);
    Sweep hot(10000, [&](u64 v) { hot_out.push_back(v); }, false);
    adv(hot, 9, 400, 401, 10, INF);   // establish carry p=9, tail=401
    hot.rr_len[4] = 10; hot.rr_pos[4] = hot.witness(500); hot.rr_act[4] = true;
    hot.first = false; hot.previous_interior = INF;
    hot.heapInit();
    local(hot, hot_out);
    check(cold_out != hot_out, "chi carry probe: carry did not change witness output");
    // Same m1 (code, length) sequence, different LCP/positions.
    std::vector<u64> a_out, b_out;
    {
        Sweep s(10000, [&](u64 v) { a_out.push_back(v); }, false);
        adv(s, 1, 100, 101, 2, INF);
        adv(s, 2, 200, 201, 9, INF);
        adv(s, 3, 300, 301, 4, INF);
        s.finish();
    }
    {
        Sweep s(10000, [&](u64 v) { b_out.push_back(v); }, false);
        adv(s, 1, 150, 151, 2, INF);
        adv(s, 2, 250, 251, 9, INF);
        adv(s, 3, 350, 351, 4, INF);
        s.finish();
    }
    check(a_out != b_out, "chi probe: m1-only run stream cannot determine witnesses");
    std::fprintf(stderr,
        "BOUNDARY_CHI_CARRY_PROBE cold=%zu hot=%zu same_m1_different_chi=1 cold_first=%llu hot_first=%llu\n",
        cold_out.size(), hot_out.size(),
        (unsigned long long)(cold_out.empty() ? 0 : cold_out.front()),
        (unsigned long long)(hot_out.empty() ? 0 : hot_out.front()));
}

static void carry_free_selftest(const std::string& dir, const CorpusCodes& codes);

static int selftest(const std::string& dir) {
    chi_carry_probe();
    {
        std::array<u8, 37> data{};
        for (size_t i = 0; i < data.size(); ++i) data[i] = u8(i * 37 + 11);
        std::array<uint32_t, 256> table{};
        for (unsigned i = 0; i < 256; ++i) {
            uint32_t x = i;
            for (int k = 0; k < 8; ++k) x = (x >> 1) ^ (0xedb88320U & (0u - (x & 1)));
            table[i] = x;
        }
        uint32_t ref = ~0u;
        for (u8 b : data) ref = table[(ref ^ b) & 255] ^ (ref >> 8);
        check(sxi::crc(~0u, data.data(), data.size()) == ref, "crc slice-by-16 reference");
        const uint32_t whole = sxi::crc(~0u, data.data(), data.size());
        const uint32_t a = sxi::crc(~0u, data.data(), 17);
        const uint32_t b = sxi::crc(~0u, data.data() + 17, data.size() - 17);
        check(sxi::crc_combine(a, b, data.size() - 17) == whole, "crc combine concatenation");
        check(sxi::crc_combine(a, sxi::crc(~0u, nullptr, 0), 0) == a, "crc combine zero tail");
    }
    std::filesystem::remove_all(dir);
    std::filesystem::create_directories(dir);
    const std::string hist_path = dir + "/histogram";
    std::array<u64,256> hist{};
    for (unsigned b = 0; b < 16; ++b) hist[b] = 1000 + b;
    write_file(hist_path, hist.data(), sizeof(hist));
    const CorpusCodes codes(hist_path);
    carry_free_selftest(dir, codes);
    const unsigned sa_stride = 4;
    u64 cases = 0, fragments_written = 0;
    u64 open_ranges = 0, zero_run_ranges = 0, split_blocks = 0, max_ranges_per_block = 0;
    for (unsigned style = 0; style < 2; ++style) {
        u64 total_rows = 0;
        const std::vector<TestRun> runs = make_runs(style, total_rows);
        const std::vector<u64> bounds = split_boundaries(runs, total_rows, style);
        const std::string cdir = dir + "/case" + num(style);
        std::filesystem::create_directories(cdir);
        std::vector<Frag> fragments;
        for (size_t g = 0; g + 1 < bounds.size(); ++g) {
            Frag f = encode_run_range(g, runs, total_rows, bounds[g], bounds[g + 1],
                                      codes, sa_stride);
            const std::string path = cdir + "/frag." + num(g);
            f.write(path); ++fragments_written;
            // Independently replay the production sample state and check the
            // fragment's start/end carry contracts against it.
            const CarryIn start = replay_carry(runs, total_rows, bounds[g]);
            check(f.h.run_base == start.run_base && f.h.first_run_row == start.idx_row &&
                  f.h.row_at_start == start.idx_row && f.h.start_open_flag == start.open,
                  "fragment start carry differs from production replay");
            if (start.open)
                check(f.h.start_open_code == start.c && f.h.start_open_len == start.len &&
                      f.h.start_open_tail == start.t && f.h.start_open_start_row == start.start_row &&
                      f.h.start_open_h == start.h && f.h.start_open_top == start.top &&
                      f.h.start_open_interior == start.interior,
                      "fragment open start state");
            if (bounds[g + 1] < total_rows) {
                const CarryIn end = replay_carry(runs, total_rows, bounds[g + 1]);
                check(f.h.open_flag == end.open, "fragment end-open flag");
                check(f.end_idx_row == end.idx_row && f.end_occ == end.occ &&
                      f.end_cum == end.cum && f.end_lastSample == end.lastSample &&
                      f.end_lastSampleOcc == end.lastSampleOcc,
                      "fragment m12/m13 sample state differs from production replay");
                if (end.open) {
                    check(f.h.open_code == end.c && f.h.open_len == end.len &&
                          f.h.open_tail == end.t && f.h.open_start_row == end.start_row &&
                          f.h.open_h == end.h && f.h.open_top == end.top &&
                          f.h.open_interior == end.interior,
                          "fragment open end state");
                }
            } else {
                check(!f.h.open_flag, "final fragment ends open");
            }
            fragments.push_back(std::move(f));
        }
        std::map<u64,std::set<u64>> block_spans;
        for (const auto& f : fragments) {
            if (f.h.start_open_flag || f.h.open_flag) ++open_ranges;
            if (f.h.runs_closed == 0) ++zero_run_ranges;
            for (const auto& b : f.blocks) block_spans[b.d.block_index].insert(f.h.range_id);
        }
        for (const auto& kv : block_spans) {
            max_ranges_per_block = std::max<u64>(max_ranges_per_block, kv.second.size());
            if (kv.second.size() > 1) ++split_blocks;
        }
        const std::string ref = cdir + "/reference.sxi";
        const std::string got = cdir + "/assembled.sxi";
        write_reference_container(ref, codes, sa_stride, total_rows, runs);
        const AssemblyResult ar = assemble_sections(fragments, total_rows, sa_stride);
        write_section_container(got, codes, sa_stride, total_rows, ar);
        check(same_file(ref, got), "assembled section container differs (case " + num(style) + ")");
        const std::vector<Frag> reread = [&] {
            std::vector<Frag> v;
            for (size_t g = 0; g + 1 < bounds.size(); ++g)
                v.push_back(Frag::read(cdir + "/frag." + num(g)));
            return v;
        }();
        const AssemblyResult ar2 = assemble_sections(reread, total_rows, sa_stride);
        const std::string got2 = cdir + "/assembled-reread.sxi";
        write_section_container(got2, codes, sa_stride, total_rows, ar2);
        check(same_file(ref, got2), "reread fragment container differs (case " + num(style) + ")");
        std::vector<std::string> stream_paths;
        for (size_t g = 0; g + 1 < bounds.size(); ++g)
            stream_paths.push_back(cdir + "/frag." + num(g));
        const AssemblyResult ar3 = assemble_sections_stream(stream_paths, total_rows,
                                                            sa_stride, 2);
        const std::string got3 = cdir + "/assembled-stream.sxi";
        write_section_container(got3, codes, sa_stride, total_rows, ar3);
        check(same_file(ref, got3), "stream-assembled container differs (case " + num(style) + ")");
        ++cases;
    }

    // Corruption and resume refusal.  Valid fragments are mutated with a
    // fresh checksum so structural checks, not just framing, are exercised.
    auto load_case = [&](const std::string& d) {
        std::vector<std::pair<u64,std::string>> paths;
        for (const auto& e : std::filesystem::directory_iterator(d)) {
            const std::string name = e.path().filename().string();
            if (name.rfind("frag.", 0) == 0)
                paths.push_back({std::stoull(name.substr(5)), e.path().string()});
        }
        std::sort(paths.begin(), paths.end());
        std::vector<Frag> v;
        for (const auto& p : paths) v.push_back(Frag::read(p.second));
        return v;
    };
    auto container_n = [&](const std::string& p) {
        std::vector<u8> b = read_file(p);
        check(b.size() >= 64 && !std::memcmp(b.data(), "SXI2", 4), "container header");
        return get_le(b.data() + 8, 8);
    };
    const std::string c0 = dir + "/case0", c1 = dir + "/case1";
    const std::string good = c0 + "/frag.0";
    expect_throw("magic", [&] {
        std::vector<u8> b = read_file(good); b[0] ^= 1;
        write_file(dir + "/bad-magic", b.data(), b.size()); Frag::read(dir + "/bad-magic");
    });
    expect_throw("truncated", [&] {
        std::vector<u8> b = read_file(good); b.resize(b.size() - 1);
        write_file(dir + "/bad-trunc", b.data(), b.size()); Frag::read(dir + "/bad-trunc");
    });
    expect_throw("trailing", [&] {
        std::vector<u8> b = read_file(good); b.push_back(0);
        write_file(dir + "/bad-trailing", b.data(), b.size()); Frag::read(dir + "/bad-trailing");
    });
    expect_throw("checksum", [&] {
        std::vector<u8> b = read_file(good); b.back() ^= 1;
        write_file(dir + "/bad-checksum", b.data(), b.size()); Frag::read(dir + "/bad-checksum");
    });
    const u64 n0 = container_n(c0 + "/reference.sxi");
    const u64 n1 = container_n(c1 + "/reference.sxi");
    expect_throw("range id", [&] {
        std::vector<Frag> v = load_case(c1);
        check(v.size() > 1, "range mutation fixture");
        v[1].h.range_id = 99; v[1].write(dir + "/bad-range");
        v[1] = Frag::read(dir + "/bad-range");
        assemble_sections(v, n1, 4);
    });
    expect_throw("block coverage", [&] {
        std::vector<Frag> v = load_case(c1);
        bool mutated = false;
        for (auto& f : v) if (!f.blocks.empty()) {
            ++f.blocks[0].d.first_run; f.write(dir + "/bad-block");
            f = Frag::read(dir + "/bad-block"); mutated = true; break;
        }
        check(mutated, "block mutation fixture");
        assemble_sections(v, n1, 4);
    });
    expect_throw("m12 sample count", [&] {
        std::vector<Frag> v = load_case(c1);
        v[0].m12.clear(); v[0].h.m12_count = 0; v[0].write(dir + "/bad-m12");
        v[0] = Frag::read(dir + "/bad-m12");
        assemble_sections(v, n1, 4);
    });

    expect_throw("m13 code-run count", [&] {
        std::vector<Frag> v = load_case(c1);
        v[0].h.code_runs[200] += 1; v[0].write(dir + "/bad-code-runs");
        v[0] = Frag::read(dir + "/bad-code-runs");
        assemble_sections(v, n1, 4);
    });

    // A dedicated carry/resume case: one long run is split into four ranges,
    // so the middle ranges contain only open-run continuation state.
    u64 long_rows = 0;
    const std::vector<TestRun> long_runs = make_runs(1, long_rows);
    const auto& lr = long_runs[997];
    const std::vector<u64> cuts{0, lr.row_start + lr.len / 5, lr.row_start + 2 * lr.len / 5,
                                lr.row_start + 3 * lr.len / 5, long_rows};
    const std::string rdir = dir + "/resume";
    std::filesystem::create_directories(rdir);
    std::vector<Frag> rv;
    for (size_t g = 0; g + 1 < cuts.size(); ++g) {
        Frag f = encode_run_range(g, long_runs, long_rows, cuts[g], cuts[g + 1], codes, 4);
        f.write(rdir + "/frag." + num(g)); rv.push_back(std::move(f));
    }
    check(rv[0].h.open_flag && rv[1].h.start_open_flag && rv[1].h.open_flag &&
          rv[2].h.start_open_flag && rv[2].h.open_flag && rv[3].h.start_open_flag,
          "long-run resume fixture does not cross four ranges");
    check(rv[1].h.runs_closed == 0 && rv[2].h.runs_closed == 0,
          "middle continuation ranges closed unrelated runs");
    const std::string rref = rdir + "/reference.sxi", rgot = rdir + "/assembled.sxi";
    write_reference_container(rref, codes, 4, long_rows, long_runs);
    write_section_container(rgot, codes, 4, long_rows, assemble_sections(rv, long_rows, 4));
    check(same_file(rref, rgot), "long-run resume fragments differ from canonical sections");
    expect_throw("open carry", [&] {
        std::vector<Frag> v = load_case(rdir);
        v[1].h.start_open_len += 1; v[1].write(rdir + "/bad-open");
        v[1] = Frag::read(rdir + "/bad-open");
        assemble_sections(v, long_rows, 4);
    });
    expect_throw("open run index", [&] {
        std::vector<Frag> v = load_case(rdir);
        v[2].h.run_base += 1; v[2].write(rdir + "/bad-run-base");
        v[2] = Frag::read(rdir + "/bad-run-base");
        assemble_sections(v, long_rows, 4);
    });
    (void)n0;
    check(open_ranges > 0 && zero_run_ranges > 0 && split_blocks > 0 &&
          max_ranges_per_block >= 4,
          "selftest did not exercise open runs, zero-run ranges, and one block across ranges");
    std::fprintf(stderr,
        "BOUNDARY_SELFTEST_PASS cases=%llu fragments=%llu open_ranges=%llu "
        "zero_run_ranges=%llu split_blocks=%llu max_ranges_per_block=%llu dir=%s\n",
        (unsigned long long)cases, (unsigned long long)fragments_written,
        (unsigned long long)open_ranges, (unsigned long long)zero_run_ranges,
        (unsigned long long)split_blocks, (unsigned long long)max_ranges_per_block,
        dir.c_str());
    return 0;
}

} // namespace bf


namespace bf {

struct ByteEdgeSink {
    u64 rows = 0, first_run_len = 0, last_run_len = 0;
    unsigned first = 512, last = 512, prev = 512, cur = 512;
    u64 cur_len = 0;
    std::vector<u8> bytes;
    void put_byte(unsigned b) {
        bytes.push_back(u8(b));
        if (!rows) { first = b; cur = b; cur_len = 1; }
        else if (b == cur) ++cur_len;
        else {
            if (!first_run_len) first_run_len = cur_len;
            cur = b; cur_len = 1;
        }
        prev = b; last = b; last_run_len = cur_len; ++rows;
    }
    void put(finiteemit::Row, const uint8_t*, U) {}
    void finish() {
        if (!first_run_len) first_run_len = rows;
        if (!cur_len) last_run_len = 0;
    }
};

struct EdgeInfo {
    bool valid = false, out_valid = false;
    u64 first = 512, last = 512, rows = 0, first_run_len = 0, last_run_len = 0;
    std::vector<u8> bytes;
    std::shared_ptr<const finiteemit::SliceRunIndex> run_index;
    u64 run_index_rows = 0, run_index_marks = 0, run_index_bytes = 0;
    finiteemit::Span out{};
};

static finiteemit::Span scan_job_last_span(rn::Engine& e, u64 j) {
    const auto job = e.emit->plan.jobs[j];
    finiteemit::Span best{};
    if (job.exact) {
        check(job.d && job.anchor.len, "exact edge job has no anchor");
        return job.anchor;
    }
    const U known = std::max<U>(e.emit->skip(job.band), job.depth);
    bool have = false;
    u64 got = 0;
    finiteemit::Slot best_slot{};
    e.emit->plan.visit(job, [&](U r, U off, U tok, finiteemit::Span s) {
        const finiteemit::Slot sl = e.emit->pack(r, off, tok, known, s);
        if (!have) { best = s; best_slot = sl; have = true; }
        else if (sl.k1 != best_slot.k1 || sl.k2 != best_slot.k2) {
            if (sl.k1 > best_slot.k1 ||
                (sl.k1 == best_slot.k1 && sl.k2 > best_slot.k2)) {
                best = s; best_slot = sl;
            }
        } else if (e.emit->cmp_from(best, s, known) < 0) {
            best = s; best_slot = sl;
        }
        ++got;
    });
    check(have && got == job.d, "edge last-span descriptor coverage");
    return best;
}

struct EdgeCache {
    rn::Engine& e;
    std::vector<EdgeInfo> v;
    u64 scans = 0, rows = 0;
    u64 last_peeks = 0;
    // Additive instrumentation for the parallel fast-edge last-span probes.
    u64 last_span_workers = 0, last_span_probes = 0, last_span_max_in_flight = 0;
    u64 run_index_builds = 0, run_index_rows = 0, run_index_marks = 0, run_index_bytes = 0;
    explicit EdgeCache(rn::Engine& e_) : e(e_), v(e_.emit->plan.jobs.size()) {}
    EdgeInfo& get(u64 j) {
        EdgeInfo& x = v[j];
        if (x.valid) return x;
        const auto job = e.emit->plan.jobs[j];
        finiteemit::Counts c;
        e.emit->order(j, job, e.arena.data(), e.sort_tmp.data(), c, false, nullptr, nullptr);
        ByteEdgeSink sink;
        e.emit->expand<2>(j, job, e.arena.data(), finiteemit::Span{}, e.marks.at(0),
                          sink, c, job.d);
        check(sink.rows == job.rows, "boundary scan row count");
        x.first = sink.first; x.last = sink.last; x.rows = sink.rows;
        x.first_run_len = sink.first_run_len; x.last_run_len = sink.last_run_len;
        x.bytes = std::move(sink.bytes);
        if (job.exact) { x.out = job.anchor; x.out_valid = true; }
        else if (job.d) { x.out = e.emit->span(e.arena[job.d - 1]); x.out_valid = true; }
        x.valid = true;
        ++scans; rows += job.rows;
        return x;
    }
    const std::shared_ptr<const finiteemit::SliceRunIndex>& run_index(u64 j) {
        EdgeInfo& x = get(j);
        if (x.run_index) return x.run_index;
        const auto job = e.emit->plan.jobs[j];
        auto index = std::make_shared<finiteemit::SliceRunIndex>();
        const u64 marks0 = e.emit->slice_work_marks;
        if (job.exact) {
            std::vector<U> heads;
            e.emit->plan.visit(job, [&](U head, U, U, finiteemit::Span) {
                heads.push_back(head);
            });
            index->add(*e.view, heads, e.marks.at(0), 0, true);
            x.run_index_rows = job.rows;
        } else {
            finiteemit::Counts c;
            e.emit->order(j, job, e.arena.data(), e.sort_tmp.data(), c);
            const auto groups = e.emit->slice_groups(j, job, e.arena.data());
            for (const auto& g : groups) {
                std::vector<U> heads;
                heads.reserve(g.end - g.first);
                for (U k = g.first; k < g.end; ++k)
                    heads.push_back(e.emit->unpack(e.arena[k]).first);
                index->add(*e.view, heads, e.marks.at(0), g.first, false);
                x.run_index_rows += g.rows;
            }
        }
        x.run_index_marks = x.run_index_rows;
        (void)marks0;
        x.run_index_bytes = index->runs.size() * sizeof(finiteemit::RankRun) +
            (index->group_first.size() + index->group_offset.size() +
             index->group_count.size()) * sizeof(U);
        x.run_index = std::move(index);
        ++run_index_builds; run_index_rows += x.run_index_rows;
        run_index_marks += x.run_index_marks; run_index_bytes += x.run_index_bytes;
        return x.run_index;
    }
};

struct RangePlan {
    u64 j0 = 0, j1 = 0, row_base = 0, row_end = 0, rows = 0;
    u64 first_run = 0, runs = 0, first_byte = 512, last_byte = 512;
    u64 first_lo = 0, last_hi = ~0ull;
    bool start_open = false, end_open = false;
    std::shared_ptr<const finiteemit::SliceRunIndex> first_slice_index, last_slice_index;
    finiteemit::Span prev_in{};
};
struct BoundaryPick {
    u64 j = 0, row_base = 0, cut = 0;
    finiteemit::Span prev_in{};
    bool continuation = false;
    bool internal = false;
    std::shared_ptr<const finiteemit::SliceRunIndex> slice_index;
};

struct LastSpanPoolStats {
    u64 workers = 0, probes = 0, max_in_flight = 0;
};

// Exact parallel boundary/seam last-span probes.  Each candidate cut is an
// independent read-only Route/Planner posting visit; the result is stored in
// its own candidate slot so the ordered reduction is just the caller's
// index-order copy.  The pool is bounded by the engine worker width and the
// number of cuts, and a failure cancels further claims before all workers join
// and the first exception is rethrown.
static LastSpanPoolStats probe_job_last_spans(
        rn::Engine& e, const std::vector<BoundaryPick>& picks,
        std::vector<finiteemit::Span>& last) {
    LastSpanPoolStats stats;
    const u64 n = picks.size();
    if (!n) return stats;
    const u64 want = std::max<u64>(1, u64(e.ix->team));
    stats.workers = std::min<u64>(want, n);
    std::atomic<u64> next{0}, in_flight{0}, probes{0}, max_in_flight{0};
    std::atomic<bool> failed{false};
    std::mutex err_mu;
    std::exception_ptr first_error;
    auto work = [&]() {
        try {
            for (;;) {
                if (failed.load(std::memory_order_relaxed)) break;
                const u64 i = next.fetch_add(1, std::memory_order_relaxed);
                if (i >= n) break;
                const u64 cur = in_flight.fetch_add(1, std::memory_order_relaxed) + 1;
                u64 seen = max_in_flight.load(std::memory_order_relaxed);
                while (seen < cur && !max_in_flight.compare_exchange_weak(
                        seen, cur, std::memory_order_relaxed)) {}
                try {
                    last[size_t(i)] = scan_job_last_span(e, picks[size_t(i)].j - 1);
                } catch (...) {
                    in_flight.fetch_sub(1, std::memory_order_relaxed);
                    throw;
                }
                in_flight.fetch_sub(1, std::memory_order_relaxed);
                probes.fetch_add(1, std::memory_order_relaxed);
            }
        } catch (...) {
            failed.store(true, std::memory_order_relaxed);
            std::lock_guard<std::mutex> lock(err_mu);
            if (!first_error) first_error = std::current_exception();
        }
    };
    std::vector<std::thread> pool;
    pool.reserve(size_t(stats.workers));
    try {
        for (u64 t = 0; t < stats.workers; ++t) pool.emplace_back(work);
    } catch (...) {
        failed.store(true, std::memory_order_relaxed);
        for (auto& th : pool) th.join();
        throw;
    }
    for (auto& th : pool) th.join();
    if (first_error) std::rethrow_exception(first_error);
    stats.probes = probes.load(std::memory_order_relaxed);
    stats.max_in_flight = max_in_flight.load(std::memory_order_relaxed);
    return stats;
}

static std::vector<BoundaryPick> choose_boundaries(rn::Engine& e, u64 ranges,
                                                   EdgeCache& cache, u64& search_jobs,
                                                   int continuation_boundary = -1,
                                                   int internal_boundary = -1) {
    const auto& jobs = e.emit->plan.jobs;
    const u64 J = jobs.size();
    const char* fast_env = std::getenv("BOUNDARY_FAST_EDGES");
    const bool fast_edges = fast_env && *fast_env == '1';
    check(!fast_edges || (continuation_boundary < 0 && internal_boundary < 0),
          "BOUNDARY_FAST_EDGES is only for ordinary fresh/continued job edges");
    check(ranges >= 1 && ranges <= J, "range count must be in [1,jobs]");
    std::vector<u64> row_at(J + 1, 0);
    for (u64 j = 0; j < J; ++j) row_at[j + 1] = row_at[j] + jobs[j].rows;
    check(row_at[J] == e.n, "route job row coverage");
    const u64 total_rows = e.n + 1;
    if (ranges == 1) return {};
    std::vector<u64> edge_row(J + 1, 0);
    for (u64 j = 1; j < J; ++j) edge_row[j] = row_at[j] + 1;
    edge_row[J] = total_rows;
    // Fast mode chooses the nearest job edge and derives the seam spans from
    // route postings, without any row expansion for boundary planning.
    std::vector<BoundaryPick> out;
    u64 prev_j = 0;
    for (u64 g = 1; g < ranges; ++g) {
        const u64 remain = ranges - 1 - g;
        const u64 lo_j = prev_j + 1;
        const u64 hi_j = J - 1 - remain;
        check(lo_j <= hi_j, "not enough jobs for distinct range boundaries");
        const u64 target = u64((__uint128_t(total_rows) * g) / ranges);
        auto lo_it = edge_row.begin() + lo_j, hi_it = edge_row.begin() + hi_j + 1;
        u64 pos = u64(std::lower_bound(lo_it, hi_it, target) - edge_row.begin());
        if (pos > hi_j) pos = hi_j;
        if (fast_edges) {
            const u64 best_j = std::max<u64>(lo_j, std::min<u64>(hi_j, pos));
            BoundaryPick b;
            b.j = best_j; b.row_base = edge_row[best_j];
            // The local Wires pass discovers fresh/continued boundaries from
            // the actual BWT bytes of adjacent ranges.  The preceding job's
            // seam span is collected in parallel after all cuts are chosen.
            out.push_back(b); prev_j = best_j;
            continue;
        }
        if (int(g) == internal_boundary) {
            u64 best_j = 0, best_cut = 0, best_len = 0, best_dist = ~0ull;
            u64 radius = 0;
            for (;;) {
                const u64 wlo = pos > radius ? std::max(lo_j, pos - radius) : lo_j;
                const u64 whi = std::min(hi_j, pos + radius);
                for (u64 j = wlo; j <= whi; ++j) {
                    const EdgeInfo& ei = cache.get(j);
                    if (ei.bytes.size() < 3) continue;
                    for (u64 i = 0; i < ei.bytes.size();) {
                        u64 k = i + 1;
                        while (k < ei.bytes.size() && ei.bytes[k] == ei.bytes[i]) ++k;
                        const u64 len = k - i;
                        if (len >= 3) {
                            const u64 cut = i + len / 2;
                            const u64 at = row_at[j] + 1 + cut;
                            const u64 d = at > target ? at - target : target - at;
                            if (len > best_len || (len == best_len && d < best_dist)) {
                                best_len = len; best_dist = d; best_j = j; best_cut = cut;
                            }
                        }
                        i = k;
                    }
                }
                if (best_j && radius >= 256) break;
                if (wlo == lo_j && whi == hi_j) break;
                radius = radius ? radius * 2 : 1;
            }
            check(best_j && best_cut > 0 && best_cut < jobs[best_j].rows,
                  "no job-internal run cut found for boundary " + num(g));
            BoundaryPick b;
            b.j = best_j; b.cut = best_cut; b.internal = true; b.continuation = true;
            b.row_base = row_at[best_j] + 1 + best_cut;
            b.prev_in = cache.get(best_j - 1).out;
            b.slice_index = cache.run_index(best_j);
            std::fprintf(stderr,
                "BOUNDARY_INTERNAL g=%llu job=%llu cut=%llu run_len=%llu row_base=%llu exact=%d\n",
                (unsigned long long)g, (unsigned long long)best_j,
                (unsigned long long)best_cut, (unsigned long long)best_len,
                (unsigned long long)b.row_base, int(jobs[best_j].exact));
            out.push_back(b); prev_j = best_j;
            continue;
        }
        u64 best_j = 0, best_dist = ~0ull, best_seam = 0;
        u64 radius = 0;
        for (;;) {
            const u64 wlo = pos > radius ? std::max(lo_j, pos - radius) : lo_j;
            const u64 whi = std::min(hi_j, pos + radius);
            for (u64 j = wlo; j <= whi; ++j) {
                const EdgeInfo& left = cache.get(j - 1);
                const EdgeInfo& right = cache.get(j);
                const bool continuation = int(g) == continuation_boundary;
                if (continuation ? left.last != right.first : left.last == right.first) continue;
                const u64 d = edge_row[j] > target ? edge_row[j] - target : target - edge_row[j];
                if (continuation) {
                    const u64 seam = left.last_run_len + right.first_run_len;
                    if (seam > best_seam || (seam == best_seam && d < best_dist)) {
                        best_seam = seam; best_dist = d; best_j = j;
                    }
                } else if (d < best_dist) { best_dist = d; best_j = j; }
            }
            // For a continuation, keep a bounded local search so the proof can
            // exercise a non-trivial merged length instead of the first 1+1
            // seam.  Fresh boundaries keep the original nearest-first search.
            if (best_j && (continuation_boundary != int(g) || radius >= 256)) break;
            if (wlo == lo_j && whi == hi_j) break;
            radius = radius ? radius * 2 : 1;
        }
        check(best_j, "no " + std::string(continuation_boundary == int(g) ? "continued" : "fresh") +
              " job edge found for range " + num(g) + " (search bound reached)");
        if (continuation_boundary == int(g))
            std::fprintf(stderr, "BOUNDARY_CONTINUATION g=%llu job=%llu seam_len=%llu\n",
                         (unsigned long long)g, (unsigned long long)best_j,
                         (unsigned long long)best_seam);
        BoundaryPick b;
        b.j = best_j; b.row_base = edge_row[best_j];
        b.continuation = int(g) == continuation_boundary;
        const EdgeInfo& left = cache.get(best_j - 1);
        check(left.out_valid, "boundary job has no row-out seam");
        b.prev_in = left.out;
        out.push_back(b);
        prev_j = best_j;
    }
    if (fast_edges) {
        std::vector<finiteemit::Span> last(out.size());
        const LastSpanPoolStats ps = probe_job_last_spans(e, out, last);
        for (size_t i = 0; i < out.size(); ++i) out[i].prev_in = last[i];
        cache.last_peeks += out.size();
        cache.last_span_workers = ps.workers;
        cache.last_span_probes = ps.probes;
        cache.last_span_max_in_flight = ps.max_in_flight;
    }
    search_jobs = cache.scans;
    return out;
}

static std::vector<RangePlan> make_ranges(rn::Engine& e, u64 range_count,
                                          const std::vector<BoundaryPick>& bounds) {
    const auto& jobs = e.emit->plan.jobs;
    const u64 J = jobs.size();
    std::vector<RangePlan> r(range_count);
    u64 prev_boundary_j = 0, prev_row = 0;
    for (u64 g = 0; g < range_count; ++g) {
        RangePlan x;
        if (g == 0) {
            x.j0 = 0; x.first_lo = 0;
        } else {
            x.j0 = bounds[g - 1].j;
            x.first_lo = bounds[g - 1].cut;
            x.prev_in = bounds[g - 1].prev_in;
            x.start_open = bounds[g - 1].continuation;
        }
        if (g + 1 == range_count) {
            x.j1 = J; x.last_hi = ~0ull;
        } else if (bounds[g].cut == 0) {
            x.j1 = bounds[g].j; x.last_hi = ~0ull;
        } else {
            x.j1 = bounds[g].j + 1; x.last_hi = bounds[g].cut;
            x.last_slice_index = bounds[g].slice_index;
        }
        if (g && bounds[g - 1].cut != 0)
            x.first_slice_index = bounds[g - 1].slice_index;
        if (g + 1 < range_count) x.end_open = bounds[g].continuation;
        x.row_base = prev_row;
        x.row_end = g == range_count - 1 ? e.n + 1 : bounds[g].row_base;
        x.rows = x.row_end - x.row_base;
        check(x.j1 > x.j0 && x.row_end > x.row_base, "empty range");
        r[g] = x;
        prev_boundary_j = g + 1 < range_count ? bounds[g].j : J;
        prev_row = x.row_end;
    }
    check(prev_boundary_j == J && prev_row == e.n + 1, "range cover");
    return r;
}

// MODE=1 emits the exact row (position, LCP, tag) without materializing the
// sideband; m1/m12/m13 need only those row fields.
template<class Consumer>
struct ForwardRows {
    Consumer& consumer;
    void put(const finiteemit::Row& r, const u8* side, u64 len) { consumer.put(r, side, len); }
    void put_byte(unsigned) {}
    void finish() {}
};

template<class Consumer>
struct SliceForward {
    Consumer& consumer;
    void put(const finiteemit::Row& r, const u8* side, u64 len) { consumer.put(r, side, len); }
    void finish() {}
};

struct SliceWork {
    u64 desc = 0, marks = 0, emit = 0, successor_probes = 0;
    u64 run_probes = 0, run_ranks = 0, seed_rows = 0, seed_desc = 0;
    // Order/expand work of the production whole-job path: one order() call per
    // job sorts its descriptor slots, then expand() walks every row.  These
    // counters make the Wires/replay duplicate measurable without timing alone.
    u64 order_calls = 0, order_desc = 0, expand_rows = 0;
    double order_s = 0, expand_s = 0;
    void add(const SliceWork& o) {
        desc += o.desc; marks += o.marks; emit += o.emit;
        successor_probes += o.successor_probes; run_probes += o.run_probes;
        run_ranks += o.run_ranks; seed_rows += o.seed_rows; seed_desc += o.seed_desc;
        order_calls += o.order_calls; order_desc += o.order_desc;
        expand_rows += o.expand_rows; order_s += o.order_s; expand_s += o.expand_s;
    }
};
template<class E>
static SliceWork read_slice_work(const E& eng) {
    SliceWork w;
    w.desc = eng.emit->slice_work_desc; w.marks = eng.emit->slice_work_marks;
    w.emit = eng.emit->slice_work_emit;
    w.successor_probes = eng.emit->slice_work_successor_probes;
    w.run_probes = eng.emit->slice_work_run_probes;
    w.run_ranks = eng.emit->slice_work_run_ranks;
    w.seed_rows = eng.emit->slice_seed_rows_scanned;
    w.seed_desc = eng.emit->slice_seed_desc;
    return w;
}

template<class E, class Consumer>
static void emit_job_interval(E& eng, u64 j, const finiteemit::Job& job,
                              u64 lo, u64 hi, const finiteemit::Span& job_prev,
                              Consumer& consumer, SliceWork* work = nullptr,
                              const finiteemit::SliceRunIndex* run_index = nullptr,
                              bool sideband = false) {
    check(lo < hi && hi <= job.rows, "job interval bounds");
    if (lo == 0 && hi == job.rows) {
        finiteemit::Counts c;
        finiteemit::GroupMarker job_marker{};
        const finiteemit::GroupMarker* marker_ptr = nullptr;
        if (!job.exact) {
            job_marker = eng.marker_view(0, job.d);
            marker_ptr = &job_marker;
        }
        eng.emit->order(j, job, eng.arena.data(), eng.sort_tmp.data(), c,
                        false, nullptr, nullptr, marker_ptr);
        if (work) {
            ++work->order_calls; work->order_desc += c.loaded;
            work->order_s += c.sort;
        }
        ForwardRows<Consumer> sink{consumer};
        if (sideband)
            eng.emit->template expand<0>(j, job, eng.arena.data(), job_prev,
                                eng.marks.at(0), sink, c, job.d, false, false,
                                marker_ptr);
        else
            eng.emit->template expand<1>(j, job, eng.arena.data(), job_prev,
                                eng.marks.at(0), sink, c, job.d, false, false,
                                marker_ptr);
        if (work) { work->expand_rows += c.rows; work->expand_s += c.produce; }
        return;
    }
    const SliceWork before = read_slice_work(eng);
    const finiteemit::Slot* slots = nullptr;
    if (!job.exact) {
        finiteemit::Counts c;
        eng.emit->order(j, job, eng.arena.data(), eng.sort_tmp.data(), c);
        slots = eng.arena.data();
        if (work) {
            ++work->order_calls; work->order_desc += c.loaded;
            work->order_s += c.sort;
        }
    }
    const double slice_t0 = now_s();
    const std::vector<u64> cuts{lo, hi};
    auto states = eng.emit->slice_cuts(j, job, slots, job_prev, cuts, eng.marks.at(0));
    if (run_index) rn::attach_slice_runs(states, *run_index, job.exact);
    const finiteemit::SliceSeed seed{j, lo, hi, states[0], states[1]};
    finiteemit::Counts c;
    SliceForward<Consumer> sink{consumer};
    eng.emit->slice_emit(seed, job, slots, eng.marks.at(0), sink, c, run_index);
    check(c.rows == hi - lo, "slice interval row count");
    if (work) {
        work->expand_rows += hi - lo;
        work->expand_s += now_s() - slice_t0;
        const SliceWork after = read_slice_work(eng);
        SliceWork delta;
        delta.desc = after.desc - before.desc; delta.marks = after.marks - before.marks;
        delta.emit = after.emit - before.emit;
        delta.successor_probes = after.successor_probes - before.successor_probes;
        delta.run_probes = after.run_probes - before.run_probes;
        delta.run_ranks = after.run_ranks - before.run_ranks;
        delta.seed_rows = after.seed_rows - before.seed_rows;
        delta.seed_desc = after.seed_desc - before.seed_desc;
        work->add(delta);
    }
}

template<class Consumer>
static u64 scan_range_rows(rn::Engine& e, const RangePlan& r,
                           const finiteemit::Span& prev_in, Consumer& consumer,
                           u64& jobs_expanded, u64& job_rows_expanded,
                           SliceWork* work = nullptr, bool sideband = false) {
    finiteemit::Span prev = prev_in;
    u64 rows = 0;
    if (r.row_base == 0) {
        finiteemit::Row sentinel = finiteemit::row(e.n, 0, e.view->end_predecessor());
        consumer.put(sentinel); ++rows;
    }
    for (u64 j = r.j0; j < r.j1; ++j) {
        const auto job = e.emit->plan.jobs[j];
        const u64 lo = j == r.j0 ? r.first_lo : 0;
        const u64 hi = j + 1 == r.j1 && r.last_hi != ~0ull ? r.last_hi : job.rows;
        check(lo < hi && hi <= job.rows, "range job interval");
        const finiteemit::SliceRunIndex* sindex = nullptr;
        if (j == r.j0 && r.first_slice_index) sindex = r.first_slice_index.get();
        if (j + 1 == r.j1 && r.last_slice_index) sindex = r.last_slice_index.get();
        emit_job_interval(e, j, job, lo, hi, prev, consumer, work, sindex, sideband);
        rows += hi - lo; ++jobs_expanded; job_rows_expanded += hi - lo;
        if (job.exact) prev = job.anchor;
        else { check(job.d > 0, "empty ordinary job"); prev = e.emit->span(e.arena[job.d - 1]); }
    }
    check(rows == r.rows, "range row scan coverage " + num(rows) + " != " + num(r.rows));
    return rows;
}

static void write_all_fd(int fd, const void* data, size_t n, const std::string& what) {
    const u8* p = static_cast<const u8*>(data);
    while (n) {
        ssize_t z = ::write(fd, p, n);
        if (z > 0) { p += z; n -= size_t(z); continue; }
        if (z < 0 && errno == EINTR) continue;
        throw std::runtime_error(what + ": " + std::strerror(errno));
    }
}

struct SidePump {
    int fd;
    std::mutex mu;
    std::condition_variable cv;
    std::deque<std::vector<u8>> q;
    bool done = false;
    std::exception_ptr err;
    // Declared last: the pump thread reads every preceding member, so all of
    // them must be constructed before it can start.
    std::thread th;
    explicit SidePump(int f) : fd(f) {
        th = std::thread([this] {
            try {
                for (;;) {
                    std::vector<u8> chunk;
                    {
                        std::unique_lock<std::mutex> lk(mu);
                        cv.wait(lk, [&] { return done || !q.empty(); });
                        if (q.empty()) break;
                        chunk = std::move(q.front()); q.pop_front();
                        cv.notify_all();
                    }
                    write_all_fd(fd, chunk.data(), chunk.size(), "sideband pipe");
                }
            } catch (...) {
                err = std::current_exception();
                { std::lock_guard<std::mutex> lk(mu); done = true; }
                cv.notify_all();
            }
        });
    }
    ~SidePump() { try { finish(); } catch (...) {} }
    void put(const u8* p, u64 n) {
        if (!n) return;
        std::vector<u8> chunk(p, p + n);
        std::unique_lock<std::mutex> lk(mu);
        cv.wait(lk, [&] { return q.size() < 8 || done; });
        if (!done) q.push_back(std::move(chunk));
        cv.notify_all();
    }
    void finish() {
        if (th.joinable()) {
            { std::lock_guard<std::mutex> lk(mu); done = true; }
            cv.notify_all();
            th.join();
        }
        if (fd >= 0) { ::close(fd); fd = -1; }
        if (err) { std::exception_ptr e = err; err = nullptr; std::rethrow_exception(e); }
    }
};

struct FragRowSink {
    FragEncoder& enc;
    const rangesummary::CodeMap& codes;
    u64 rows = 0;
    std::vector<int> fds;
    std::vector<std::vector<u8>> tee;
    int side_fd = -1;
    int side_raw_fd = -1;
    u64 side_n = 0;
    std::unique_ptr<SidePump> side_pump;
    bool side_header_written = false;
    std::vector<u8> side_buf;
    u64 side_bytes = 0;
    static constexpr size_t TEE_CAP = 1 << 20;
    void flush_one(size_t i) {
        if (i >= tee.size() || tee[i].empty()) return;
        write_all_fd(fds[i], tee[i].data(), tee[i].size(), "range tee");
        tee[i].clear();
    }
    void flush() { for (size_t i = 0; i < tee.size(); ++i) flush_one(i); }
    void flush_side() {
        if (side_pump && !side_buf.empty()) {
            side_pump->put(side_buf.data(), side_buf.size());
            side_buf.clear();
        }
    }
    void close_tees() {
        flush_side();
        flush();
        if (side_pump) { side_pump->finish(); side_pump.reset(); side_fd = -1; }
        else if (side_fd >= 0) { ::close(side_fd); side_fd = -1; }
        if (side_raw_fd >= 0) { ::close(side_raw_fd); side_raw_fd = -1; }
        for (int fd : fds) if (fd >= 0) ::close(fd);
        fds.clear(); tee.clear();
    }
    void put(const finiteemit::Row& r) { put(r, nullptr, 0); }
    void put(const finiteemit::Row& r, const u8* side, u64 len) {
        const unsigned b = unsigned(r.tag & 511);
        const u64 p = u64(r.p) | (u64((r.tag >> 9) & 2047) << 32);
        const u64 h = u64(r.h) | (u64((r.tag >> 20) & 2047) << 32);
        enc.put_row(p, h, codes.code(b)); ++rows;
        if (side_pump) {
            if (!side_header_written) {
                u8 head[32]{};
                std::memcpy(head, "XSBAND01", 8);
                if (side_raw_fd >= 0 && p < side_n) {
                    const u64 m = std::min<u64>(side_n - p, 9);
                    size_t got = 0;
                    while (got < m) {
                        ssize_t z = ::pread(side_raw_fd, head + 9 + got, size_t(m - got), off_t(p + got));
                        check(z > 0 || (z < 0 && errno == EINTR), "sideband header pread");
                        if (z > 0) got += size_t(z);
                    }
                    head[8] = u8(m);
                }
                side_buf.insert(side_buf.end(), head, head + sizeof(head));
                side_header_written = true;
                flush_side();
            }
            if (len) {
                side_buf.insert(side_buf.end(), side, side + len);
                side_bytes += len;
            }
            if (side_buf.size() >= (1u << 20)) flush_side();
        }
        if (!fds.empty()) {
            static_assert(sizeof(r) == 12, "row43 wire frame");
            const u8* raw = reinterpret_cast<const u8*>(&r);
            for (size_t i = 0; i < fds.size(); ++i) {
                auto& b = tee[i];
                b.insert(b.end(), raw, raw + sizeof(r));
                if (b.size() >= TEE_CAP) { flush_side(); flush_one(i); }
            }
        }
    }
    // W81 packet form: identical concatenated sideband and tee byte streams,
    // with one bulk row-frame append per tee instead of one per row.
    void put_rows(const finiteemit::Row* rp, u64 n, const u8* side, const u8* lens,
                  u64 side_stride) {
        if (!n) return;
        if (side_pump && !side_header_written) {
            const finiteemit::Row& r0 = rp[0];
            const u64 p0 = u64(r0.p) | (u64((r0.tag >> 9) & 2047) << 32);
            u8 head[32]{};
            std::memcpy(head, "XSBAND01", 8);
            if (side_raw_fd >= 0 && p0 < side_n) {
                const u64 m = std::min<u64>(side_n - p0, 9);
                size_t got = 0;
                while (got < m) {
                    ssize_t z = ::pread(side_raw_fd, head + 9 + got, size_t(m - got), off_t(p0 + got));
                    check(z > 0 || (z < 0 && errno == EINTR), "sideband header pread");
                    if (z > 0) got += size_t(z);
                }
                head[8] = u8(m);
            }
            side_buf.insert(side_buf.end(), head, head + sizeof(head));
            side_header_written = true;
            flush_side();
        }
        for (u64 i = 0; i < n; ++i) {
            const finiteemit::Row& r = rp[i];
            const unsigned b = unsigned(r.tag & 511);
            const u64 p = u64(r.p) | (u64((r.tag >> 9) & 2047) << 32);
            const u64 h = u64(r.h) | (u64((r.tag >> 20) & 2047) << 32);
            enc.put_row(p, h, codes.code(b)); ++rows;
            if (side_pump && side && lens) {
                const u64 len = lens[i];
                if (len) {
                    check(len <= side_stride, "packet sideband row extent");
                    side_buf.insert(side_buf.end(), side + i * side_stride,
                                    side + i * side_stride + len);
                    side_bytes += len;
                }
            }
        }
        if (side_pump && side_buf.size() >= (1u << 20)) flush_side();
        if (!fds.empty()) {
            static_assert(sizeof(finiteemit::Row) == 12, "row43 wire frame");
            const u8* raw = reinterpret_cast<const u8*>(rp);
            const size_t nbytes = size_t(n) * sizeof(finiteemit::Row);
            for (size_t i = 0; i < fds.size(); ++i) {
                auto& b = tee[i];
                b.insert(b.end(), raw, raw + nbytes);
                if (b.size() >= TEE_CAP) { flush_side(); flush_one(i); }
            }
        }
    }
};

template<class Consumer>
static u64 scan_range_rows_lane(rn::LaneEngine& e, u64 n, rawview::View& view,
                                const RangePlan& r, const finiteemit::Span& prev_in,
                                Consumer& consumer, u64& jobs_expanded,
                                u64& job_rows_expanded, SliceWork* work = nullptr,
                                bool sideband = false) {
    finiteemit::Span prev = prev_in;
    u64 rows = 0;
    if (r.row_base == 0) {
        finiteemit::Row sentinel = finiteemit::row(n, 0, view.end_predecessor());
        consumer.put(sentinel); ++rows;
    }
    for (u64 j = r.j0; j < r.j1; ++j) {
        const auto job = e.emit->plan.jobs[j];
        const u64 lo = j == r.j0 ? r.first_lo : 0;
        const u64 hi = j + 1 == r.j1 && r.last_hi != ~0ull ? r.last_hi : job.rows;
        check(lo < hi && hi <= job.rows, "lane range job interval");
        const finiteemit::SliceRunIndex* sindex = nullptr;
        if (j == r.j0 && r.first_slice_index) sindex = r.first_slice_index.get();
        if (j + 1 == r.j1 && r.last_slice_index) sindex = r.last_slice_index.get();
        emit_job_interval(e, j, job, lo, hi, prev, consumer, work, sindex, sideband);
        rows += hi - lo; ++jobs_expanded; job_rows_expanded += hi - lo;
        if (job.exact) prev = job.anchor;
        else { check(job.d > 0, "empty ordinary job"); prev = e.emit->span(e.arena[job.d - 1]); }
    }
    check(rows == r.rows, "lane range row scan coverage");
    return rows;
}

static double now_s();
static double thread_cpu_s();

struct LocalWireSummary {
    SliceWork slice;
    u64 rows = 0, local_runs = 0;
    u64 first_p = 0, first_h = 0, first_b = 512;
    u64 last_p = 0, last_h = 0, last_b = 512;
    rangesummary::RunFields first{}, last{};
    pfprows::funnel::DirectGroupScan mid;
    std::array<u64,256> count{}, bytes{};
#ifdef ONE_EXPANSION_PROTOTYPE
    one_expansion::GridRange oe_grid;
    // W41: true when the Wires summary came from the fused row expansion
    // (LocalWiresSink), with no descriptor grid or certificate pass.
    bool fused_row_wires = false;
#endif
};

// A prefix-free local Wires scan: first and last runs are boundary records;
// only runs known to be strictly interior are in the composable middle
// summary.  The scan has no incoming carry and can run in any lane.
struct LocalWiresSink {
    LocalWireSummary s;
    rangesummary::SweepTracker sweep;
    rangesummary::RunFields cur{};
    const rangesummary::CodeMap& codes;
    bool open = false;
    u64 index = 0;
    explicit LocalWiresSink(const rangesummary::CodeMap& c) : sweep(c.n), codes(c) {}
    void advance_middle(const rangesummary::RunFields& f, u64 idx) {
        auto& out = s.mid;
        if (!out.runs) { out.first_run = f; out.have_run = true; }
        else {
            out.min_clamp = std::min(out.min_clamp,
                int64_t(std::min<u64>(sweep.s.previous_interior, f.top)));
            out.max_raise[sweep.s.p] = std::max(out.max_raise[sweep.s.p], int64_t(f.top));
            out.max_raise[f.code] = std::max(out.max_raise[f.code], int64_t(f.top));
        }
        sweep.advance(u8(f.code), f.h, f.t, f.top, f.interior);
        auto& t = out.tail[f.code];
        auto& h = out.head[f.code];
        if (h.size() < rangesummary::RUN_DIR_OCC) h.push_back(idx);
        if (t.size() < rangesummary::RUN_DIR_OCC) t.push_back(idx);
        else t[out.count[f.code] % rangesummary::RUN_DIR_OCC] = idx;
        ++out.count[f.code]; out.bytes[f.code] += f.len;
        ++out.runs; out.last_run = f;
    }
    void end_run() {
        const u64 idx = index;
        s.count[cur.code]++; s.bytes[cur.code] += cur.len;
        if (idx == 0) s.first = cur;
        if (idx >= 1) advance_middle(cur, idx);
        ++index;
    }
    void put(const finiteemit::Row& r) {
        const unsigned b = unsigned(r.tag & 511);
        const u64 p = u64(r.p) | (u64((r.tag >> 9) & 2047) << 32);
        const u64 h = u64(r.h) | (u64((r.tag >> 20) & 2047) << 32);
        if (!s.rows) { s.first_p = p; s.first_h = h; s.first_b = b; }
        s.last_p = p; s.last_h = h; s.last_b = b;
        const unsigned code = codes.code(b);
        if (open && cur.code == code) {
            ++cur.len; cur.t = p; cur.interior = std::min(cur.interior, h);
        } else {
            if (open) end_run();
            cur = rangesummary::RunFields{code, 1, p, p, h, rangesummary::INF64};
            open = true;
        }
        ++s.rows;
    }
    void finish() {
        if (open) {
            const u64 idx = index;
            s.count[cur.code]++; s.bytes[cur.code] += cur.len;
            if (idx == 0) { s.first = cur; s.last = cur; }
            else s.last = cur;
            ++index;
        }
        s.local_runs = index;
        s.mid.cold = sweep.s;
        check(s.local_runs > 0, "empty local Wires scan");
        check(s.mid.runs == (s.local_runs >= 2 ? s.local_runs - 2 : 0),
              "local Wires middle run count");
    }
};
struct LocalCollector {
    LocalWiresSink& scan;
    u64 rows = 0;
    void put(const finiteemit::Row& r, const u8*, u64) { scan.put(r); ++rows; }
    void put(const finiteemit::Row& r) { put(r, nullptr, 0); }
};

static LocalWireSummary scan_local_engine(rn::Engine& e,
                                          const rangesummary::CodeMap& codes,
                                          const RangePlan& rp) {
    LocalWiresSink scan(codes);
    LocalCollector collector{scan};
    u64 jobs = 0, rows = 0;
    scan_range_rows(e, rp, rp.prev_in, collector, jobs, rows, &scan.s.slice);
    scan.finish();
    check(collector.rows == rp.rows && scan.s.rows == rp.rows, "local Wires row count");
    scan.s.mid.first_p = scan.s.first_p; scan.s.mid.first_h = scan.s.first_h;
    scan.s.mid.first_b = scan.s.first_b;
    scan.s.mid.last_p = scan.s.last_p; scan.s.mid.last_h = scan.s.last_h;
    scan.s.mid.last_b = scan.s.last_b;
    return std::move(scan.s);
}

static LocalWireSummary scan_local_lane(rn::LaneEngine& le, u64 n, rawview::View& view,
                                        const rangesummary::CodeMap& codes,
                                        const RangePlan& rp) {
    LocalWiresSink scan(codes);
    LocalCollector collector{scan};
    u64 jobs = 0, rows = 0;
    scan_range_rows_lane(le, n, view, rp, rp.prev_in, collector, jobs, rows, &scan.s.slice);
    scan.finish();
    check(collector.rows == rp.rows && scan.s.rows == rp.rows, "local Wires lane row count");
    scan.s.mid.first_p = scan.s.first_p; scan.s.mid.first_h = scan.s.first_h;
    scan.s.mid.first_b = scan.s.first_b;
    scan.s.mid.last_p = scan.s.last_p; scan.s.mid.last_h = scan.s.last_h;
    scan.s.mid.last_b = scan.s.last_b;
    return std::move(scan.s);
}

#ifdef ONE_EXPANSION_PROTOTYPE
static void check_run_fields_equal(const rangesummary::RunFields& a,
                                   const rangesummary::RunFields& b,
                                   const char* what) {
    if (a.code == b.code && a.len == b.len && a.h == b.h && a.t == b.t &&
        a.top == b.top && a.interior == b.interior) return;
    throw std::runtime_error(std::string("one-expansion grid Wires mismatch: ") + what +
        " run fields grid{code=" + num(a.code) + ",len=" + num(a.len) + ",h=" + num(a.h) +
        ",t=" + num(a.t) + ",top=" + num(a.top) + ",interior=" + num(a.interior) +
        "} wires{code=" + num(b.code) + ",len=" + num(b.len) + ",h=" + num(b.h) +
        ",t=" + num(b.t) + ",top=" + num(b.top) + ",interior=" + num(b.interior) + "}");
}
static void check_local_wire_equal(const LocalWireSummary& a, const LocalWireSummary& b,
                                   const char* what) {
    auto fail = [&](const char* f) {
        throw std::runtime_error(std::string("one-expansion grid Wires mismatch: ") +
                                 what + " " + f);
    };
    auto failv = [&](const char* f, u64 x, u64 y) {
        throw std::runtime_error(std::string("one-expansion grid Wires mismatch: ") +
                                 what + " " + f + " grid=" + num(x) + " wires=" + num(y));
    };
    if (a.rows != b.rows) failv("rows", a.rows, b.rows);
    if (a.local_runs != b.local_runs) failv("local_runs", a.local_runs, b.local_runs);
    if (a.first_p != b.first_p) failv("first_p", a.first_p, b.first_p);
    if (a.first_h != b.first_h) failv("first_h", a.first_h, b.first_h);
    if (a.first_b != b.first_b) failv("first_b", a.first_b, b.first_b);
    if (a.last_p != b.last_p) failv("last_p", a.last_p, b.last_p);
    if (a.last_h != b.last_h) failv("last_h", a.last_h, b.last_h);
    if (a.last_b != b.last_b) failv("last_b", a.last_b, b.last_b);
    check_run_fields_equal(a.first, b.first, "first");
    check_run_fields_equal(a.last, b.last, "last");
    if (a.count != b.count || a.bytes != b.bytes) fail("symbol count/bytes");
    const auto& x = a.mid;
    const auto& y = b.mid;
    if (x.have_run != y.have_run) fail("mid have_run");
    if (x.runs != y.runs) failv("mid runs", x.runs, y.runs);
    if (x.first_p != y.first_p) failv("mid first_p", x.first_p, y.first_p);
    if (x.first_h != y.first_h) failv("mid first_h", x.first_h, y.first_h);
    if (x.first_b != y.first_b) failv("mid first_b", x.first_b, y.first_b);
    if (x.last_p != y.last_p) failv("mid last_p", x.last_p, y.last_p);
    if (x.last_h != y.last_h) failv("mid last_h", x.last_h, y.last_h);
    if (x.last_b != y.last_b) failv("mid last_b", x.last_b, y.last_b);
    check_run_fields_equal(x.first_run, y.first_run, "mid first_run");
    check_run_fields_equal(x.last_run, y.last_run, "mid last_run");
    if (x.min_clamp != y.min_clamp)
        failv("mid min_clamp", u64(x.min_clamp), u64(y.min_clamp));
    if (x.max_raise != y.max_raise) fail("mid max_raise");
    if (x.cold.rr_len != y.cold.rr_len || x.cold.rr_pos != y.cold.rr_pos ||
        x.cold.rr_act != y.cold.rr_act || x.cold.m != y.cold.m || x.cold.p != y.cold.p ||
        x.cold.p_sa_last != y.cold.p_sa_last ||
        x.cold.previous_interior != y.cold.previous_interior ||
        x.cold.first != y.cold.first)
        fail("mid cold sweep state");
    if (x.count != y.count || x.bytes != y.bytes) fail("mid count/bytes");
    for (unsigned c = 0; c < 256; ++c) {
        if (x.head[c] != y.head[c]) fail("mid head runs");
        if (x.tail[c] != y.tail[c]) fail("mid tail runs");
    }
}
static LocalWireSummary local_wire_from_grid(one_expansion::DerivedWires& d,
                                             const one_expansion::GridRange& g) {
    LocalWireSummary ws;
    ws.rows = d.rows; ws.local_runs = d.local_runs;
    ws.first_p = d.first_p; ws.first_h = d.first_h; ws.first_b = d.first_b;
    ws.last_p = d.last_p; ws.last_h = d.last_h; ws.last_b = d.last_b;
    ws.first = d.first; ws.last = d.last;
    ws.count = g.count; ws.bytes = g.bytes;
    auto& m = ws.mid;
    m.have_run = d.have_run;
    m.first_p = ws.first_p; m.first_h = ws.first_h; m.first_b = ws.first_b;
    m.last_p = ws.last_p; m.last_h = ws.last_h; m.last_b = ws.last_b;
    m.first_run = d.mid_first; m.last_run = d.mid_last;
    m.runs = d.mid_runs; m.min_clamp = d.min_clamp; m.max_raise = d.max_raise;
    std::memset(&m.cold, 0, sizeof(m.cold));
    m.cold.rr_len = d.cold.rr_len; m.cold.rr_pos = d.cold.rr_pos;
    m.cold.rr_act = d.cold.rr_act; m.cold.m = d.cold.m; m.cold.p = d.cold.p;
    m.cold.p_sa_last = d.cold.p_sa_last;
    m.cold.previous_interior = d.cold.previous_interior;
    m.cold.first = d.cold.first;
    m.count = d.mid_count; m.bytes = d.mid_bytes;
    m.head = std::move(d.mid_head);
    m.tail = std::move(d.mid_tail);
    return ws;
}

// W41 fused oversized-range row-derived Wires path (single whole range with a
// known cold carry): order each job once into the bounded per-job lane arena
// and expand the same ordered slots into the replay writer while a
// LocalWiresSink consumes those rows.  The row stream is the only source of
// both the fragment/chi/tail/carry artifacts and the exact LocalWireSummary/
// carry fields; no descriptor GridAccum and no homogeneity certificate are
// built for this supported geometry.  The two-pass schedule with the grid
// remains the default and the fallback for unsupported geometries.
struct FusedOversizeEmit {
    LocalWireSummary summary;
    SliceWork work;
    u64 expected_runs = 0;
    bool row_wires = false;
    // W43 intra-range job/tile parallelism counters (zero for the W41 K=1
    // serial path and for the serial fallback).
    bool parallel = false;
    u64 parallel_team = 0, parallel_waves = 0, parallel_tiles = 0;
    double parallel_cat_wait_s = 0;
    double parallel_scan_s = 0, parallel_order_wall_s = 0;
    double parallel_expand_wall_s = 0, parallel_sink_s = 0;
};

template<class ReplaySink>
struct FusedRowWiresSink {
    ReplaySink& replay;
    LocalWiresSink& wires;
    void put(const finiteemit::Row& r, const u8* side, u64 len) {
        replay.put(r, side, len);
        wires.put(r);
    }
    void put(const finiteemit::Row& r) { put(r, nullptr, 0); }
};

// One bounded lane arena per intra-range worker.  Each wave places at most one
// whole job in each lane arena (descriptor sum per lane <= that lane's
// slot_cap), so the touched pages are bounded by the existing lane pool's
// per-lane grant instead of a range's descriptor total.
struct FusedArenaPool {
    std::vector<finiteemit::Slot*> arena, sort_tmp;
    u64 slots = 0;
};

static bool fused_oversize_range_supported(const finiteemit::Emit& emit, u64 slots,
                                           const RangePlan& rp) {
    if (rp.row_base != 0 || rp.start_open || rp.end_open) return false;
    for (u64 j = rp.j0; j < rp.j1; ++j) {
        const auto& job = emit.plan.jobs[j];
        const u64 lo = j == rp.j0 ? rp.first_lo : 0;
        const u64 hi = j + 1 == rp.j1 && rp.last_hi != ~0ull ? rp.last_hi : job.rows;
        if (job.exact || lo != 0 || hi != job.rows || job.d == 0 || job.d > slots)
            return false;
    }
    return true;
}

// W43 bounded intra-range job/tile parallelism for the carry-ordered fused
// multi-range scheduler.  Each wave places at most one whole job per lane arena
// (each job's descriptors stay inside one lane's slot_cap grant), so a wave
// costs at most one bounded arena slice per lane and never retains a range's
// ordered slots.  The consecutive whole jobs of a wave are ordered once each
// in parallel into their lane arenas, cut into equal-key-safe tiles by
// Emit::plan_direct_tiles, and expanded once per tile on a bounded worker team
// into per-worker bounded row packets.  The calling thread drains the packets
// in lexical job/tile order into the replay sink and the row-derived
// LocalWiresSink.  Completion order never reaches the sink, no rows/sideband
// bytes are spooled, and range-to-range carry composition stays strictly
// sequential in the caller.
static constexpr u64 FUSED_TILE_PIPE_Q = 3, FUSED_TILE_PIPE_K = 2048, FUSED_TILE_MAX_SIDE = 9;

struct FusedRowPipe {
    struct Header { u64 tile = 0, size = 0; bool last = false; };
    std::array<std::array<finiteemit::Row, FUSED_TILE_PIPE_K>, FUSED_TILE_PIPE_Q> data;
    std::array<Header, FUSED_TILE_PIPE_Q> headers;
    std::unique_ptr<std::array<std::array<u8, FUSED_TILE_PIPE_K * FUSED_TILE_MAX_SIDE>,
                               FUSED_TILE_PIPE_Q>> side;
    std::unique_ptr<std::array<std::array<u8, FUSED_TILE_PIPE_K>,
                               FUSED_TILE_PIPE_Q>> side_len;
    bool with_side = false;
    std::mutex mu;
    std::condition_variable cv;
    u64 made = 0, used = 0, fill = 0, id = 0;
    bool active = false, done = false;
    rawview::Stop stop;
    std::atomic<bool>* cancelled = nullptr;
    double blocked = 0, sink_s = 0;
    FusedRowPipe(rawview::Stop s, bool sideband_mode, std::atomic<bool>* cancel)
        : with_side(sideband_mode), stop(s), cancelled(cancel) {
        if (with_side) {
            side = std::make_unique<std::array<std::array<u8, FUSED_TILE_PIPE_K * FUSED_TILE_MAX_SIDE>,
                                               FUSED_TILE_PIPE_Q>>();
            side_len = std::make_unique<std::array<std::array<u8, FUSED_TILE_PIPE_K>,
                                                   FUSED_TILE_PIPE_Q>>();
        }
    }
    bool is_cancelled() const {
        return cancelled && cancelled->load(std::memory_order_relaxed);
    }
    void cancel_wait() const {
        if (is_cancelled()) throw std::runtime_error("fused parallel cancelled");
        stop.check();
    }
    void publish(bool last) {
        check(fill && active, "empty fused tile packet");
        std::lock_guard<std::mutex> lock(mu);
        headers[made % FUSED_TILE_PIPE_Q] = Header{id, fill, last};
        ++made;
        fill = 0;
        cv.notify_all();
    }
    void begin(u64 i) {
        check(!active && !fill && !done, "overlapping fused tile writer");
        active = true;
        id = i;
    }
    void put(const finiteemit::Row& r, const u8* bytes, u64 len) {
        check(active && len <= FUSED_TILE_MAX_SIDE, "fused row/side extent");
        if (fill == FUSED_TILE_PIPE_K) publish(false);
        if (!fill) {
            std::unique_lock<std::mutex> lock(mu);
            if (made - used == FUSED_TILE_PIPE_Q) {
                const double t = now_s();
                while (made - used == FUSED_TILE_PIPE_Q) {
                    cancel_wait();
                    cv.wait_for(lock, std::chrono::milliseconds(50));
                }
                blocked += now_s() - t;
            }
        }
        if (with_side) {
            (*side_len)[made % FUSED_TILE_PIPE_Q][fill] = u8(len);
            if (len) std::memcpy(&(*side)[made % FUSED_TILE_PIPE_Q][fill * FUSED_TILE_MAX_SIDE],
                                 bytes, len);
        }
        data[made % FUSED_TILE_PIPE_Q][fill++] = r;
    }
    void put(const finiteemit::Row& r) { put(r, nullptr, 0); }
    void put_byte(unsigned) {}
    void finish() { publish(true); active = false; }
    void close() {
        std::lock_guard<std::mutex> lock(mu);
        check(!active && !fill, "incomplete fused tile");
        done = true;
        cv.notify_all();
    }
    void wake() {
        std::lock_guard<std::mutex> lock(mu);
        cv.notify_all();
    }
    template<class Out>
    u64 drain(Out& out, u64 wanted, u64 remaining) {
        u64 rows = 0;
        for (;;) {
            Header h{};
            u64 q = 0;
            {
                std::unique_lock<std::mutex> lock(mu);
                while (used == made && !done) {
                    if (is_cancelled()) throw std::runtime_error("fused parallel cancelled");
                    stop.check();
                    cv.wait_for(lock, std::chrono::milliseconds(50));
                }
                check(used < made, "fused tile stream ended early");
                q = used % FUSED_TILE_PIPE_Q;
                h = headers[q];
                check(h.tile == wanted && h.size && h.size <= FUSED_TILE_PIPE_K &&
                      rows <= remaining && h.size <= remaining - rows,
                      "fused wrong tile/row count");
                const double put0 = now_s();
                for (u64 i = 0; i < h.size; ++i) {
                    if (with_side)
                        out.put(data[q][i], &(*side)[q][i * FUSED_TILE_MAX_SIDE],
                                (*side_len)[q][i]);
                    else
                        out.put(data[q][i], nullptr, 0);
                }
                sink_s += now_s() - put0;
                ++used;
                cv.notify_all();
            }
            rows += h.size;
            if (h.last) return rows;
        }
    }
    void drained() const {
        check(done && !active && !fill && used == made, "undrained fused tiles");
    }
};

struct FusedTileQueue {
    std::mutex mu;
    std::condition_variable cv;
    std::vector<unsigned> owner;
    u64 next = 0;
    std::atomic<bool>* cancelled = nullptr;
    FusedTileQueue(size_t count, std::atomic<bool>* cancel)
        : owner(count, ~0u), cancelled(cancel) {}
    u64 claim(unsigned lane) {
        std::lock_guard<std::mutex> lock(mu);
        if (next >= u64(owner.size())) return next;
        const u64 i = next++;
        owner[size_t(i)] = lane;
        cv.notify_all();
        return i;
    }
    unsigned hold(u64 i, double& wait, rawview::Stop stop) {
        std::unique_lock<std::mutex> lock(mu);
        const double t = now_s();
        while (owner[size_t(i)] == ~0u) {
            if (cancelled && cancelled->load(std::memory_order_relaxed))
                throw std::runtime_error("fused parallel cancelled");
            stop.check();
            cv.wait_for(lock, std::chrono::milliseconds(50));
        }
        wait += now_s() - t;
        return owner[size_t(i)];
    }
};

template<class E>
static bool fused_parallel_eligible(const E& eng, const RangePlan& rp, u64 team,
                                    const FusedArenaPool* pool) {
    if (team <= 1 || rp.j0 >= rp.j1 || rp.rows == 0) return false;
    if (!pool || pool->arena.empty() || pool->arena.size() != pool->sort_tmp.size() ||
        !pool->slots)
        return false;
    for (u64 j = rp.j0; j < rp.j1; ++j) {
        const auto& job = eng.emit->plan.jobs[j];
        const u64 lo = j == rp.j0 ? rp.first_lo : 0;
        const u64 hi = j + 1 == rp.j1 && rp.last_hi != ~0ull ? rp.last_hi : job.rows;
        if (job.exact || lo != 0 || hi != job.rows || job.d == 0 || job.d > pool->slots)
            return false;
    }
    return true;
}

template<class E, class Out>
static void scan_fused_range_tiled(E& eng, const RangePlan& rp, Out& out,
                                   bool sideband, u64 team, const FusedArenaPool* pool,
                                   FusedOversizeEmit& fused,
                                   u64& jobs_expanded, u64& rows_expanded) {
    finiteemit::Emit& em = *eng.emit;
    check(pool && pool->arena.size() == pool->sort_tmp.size() && pool->slots,
          "fused parallel arena pool shape");
    const u64 nlanes = std::min<u64>(team, pool->arena.size());
    check(nlanes > 0, "fused parallel arena pool coverage");
    finiteemit::Span wave_prev = rp.prev_in;
    const double range_t0 = now_s();
    u64 j = rp.j0;
    u64 total_jobs = 0, total_rows = 0, waves = 0, tiles = 0;
    double cat_wait = 0, order_wall_total = 0, expand_wall_total = 0, sink_total = 0;
    while (j < rp.j1) {
        const u64 w0 = j;
        const u64 wjobs = std::min<u64>(nlanes, rp.j1 - j);
        check(wjobs > 0 && wjobs <= pool->arena.size(), "fused parallel wave lane coverage");
        for (u64 k = 0; k < wjobs; ++k) {
            const u64 d = em.plan.jobs[w0 + k].d;
            check(d > 0 && d <= pool->slots, "fused parallel job arena bounds");
        }
        std::vector<finiteemit::Slot*> job_arena(static_cast<size_t>(wjobs));
        std::vector<finiteemit::Slot*> job_tmp(static_cast<size_t>(wjobs));
        for (u64 k = 0; k < wjobs; ++k) {
            job_arena[static_cast<size_t>(k)] = pool->arena[static_cast<size_t>(k)];
            job_tmp[static_cast<size_t>(k)] = pool->sort_tmp[static_cast<size_t>(k)];
        }
        std::vector<finiteemit::Emit::DirectTilePlan> plans(static_cast<size_t>(wjobs));
        std::vector<u64> loaded(static_cast<size_t>(wjobs), 0);
        std::vector<double> order_wall(static_cast<size_t>(wjobs), 0);
        std::atomic<bool> cancel{false};
        const double ow0 = now_s();
        {
            std::vector<std::exception_ptr> errs(static_cast<size_t>(wjobs));
            auto order_work = [&](u64 k) {
                try {
                    const u64 jj = w0 + k;
                    const auto job = em.plan.jobs[jj];
                    finiteemit::Counts c;
                    const double t0 = now_s();
                    em.order(jj, job, job_arena[static_cast<size_t>(k)],
                             job_tmp[static_cast<size_t>(k)], c);
                    const double t1 = now_s();
                    plans[static_cast<size_t>(k)] = em.plan_direct_tiles(jj, job,
                        0, job.d, job_arena[static_cast<size_t>(k)]);
                    loaded[static_cast<size_t>(k)] = c.loaded;
                    order_wall[static_cast<size_t>(k)] = t1 - t0;
                } catch (...) {
                    cancel.store(true, std::memory_order_relaxed);
                    errs[static_cast<size_t>(k)] = std::current_exception();
                }
            };
            std::vector<std::thread> pool_threads;
            pool_threads.reserve(static_cast<size_t>(wjobs));
            for (u64 k = 0; k < wjobs; ++k) pool_threads.emplace_back(order_work, k);
            for (auto& th : pool_threads) th.join();
            for (const auto& ex : errs) if (ex) std::rethrow_exception(ex);
        }
        j += wjobs;
        order_wall_total += now_s() - ow0;
        double ew0 = now_s();
        std::vector<finiteemit::Emit::DirectTile> work;
        std::vector<finiteemit::Slot*> work_arena;
        u64 wave_tiles = 0, wave_want_rows = 0;
        for (const auto& pl : plans) wave_tiles += pl.tiles.size();
        work.reserve(static_cast<size_t>(wave_tiles));
        work_arena.reserve(static_cast<size_t>(wave_tiles));
        finiteemit::Span chain = wave_prev;
        for (u64 k = 0; k < wjobs; ++k) {
            const u64 jj = w0 + k;
            auto& pl = plans[static_cast<size_t>(k)];
            wave_want_rows += em.plan.jobs[jj].rows;
            if (!pl.tiles.empty()) {
                pl.tiles[0].prev = chain;
                for (auto& tile : pl.tiles) {
                    work.push_back(std::move(tile));
                    work_arena.push_back(job_arena[static_cast<size_t>(k)]);
                }
            }
            if (pl.out_valid) chain = pl.out_prev;
            fused.work.order_calls += 1;
            fused.work.order_desc += loaded[static_cast<size_t>(k)];
            fused.work.order_s += order_wall[static_cast<size_t>(k)];
            check(loaded[static_cast<size_t>(k)] == em.plan.jobs[jj].d,
                  "fused parallel order descriptor count");
        }
        wave_prev = chain;
        check(!work.empty() && work_arena.size() == work.size(),
              "fused parallel wave produced no tiles");
        const u64 we = std::min<u64>(team, work.size());
        std::vector<std::unique_ptr<FusedRowPipe>> pipes;
        pipes.reserve(static_cast<size_t>(we));
        for (u64 t = 0; t < we; ++t)
            pipes.push_back(std::make_unique<FusedRowPipe>(em.stop, sideband, &cancel));
        FusedTileQueue queue(work.size(), &cancel);
        std::vector<std::thread> pool_threads;
        pool_threads.reserve(static_cast<size_t>(we));
        std::vector<double> expand_wall(static_cast<size_t>(we), 0);
        std::vector<u64> expand_rows(static_cast<size_t>(we), 0);
        std::vector<std::exception_ptr> errs(static_cast<size_t>(we));
        auto expand_work = [&](u64 t) {
            try {
                FusedRowPipe& pipe = *pipes[static_cast<size_t>(t)];
                finiteemit::Marks marks(em.m, em.v.scratch_dir);
                for (;;) {
                    if (cancel.load(std::memory_order_relaxed)) break;
                    const u64 i = queue.claim(unsigned(t));
                    if (i >= work.size()) break;
                    auto& z = work[static_cast<size_t>(i)];
                    const auto job = em.plan.jobs[z.job];
                    finiteemit::Counts c;
                    pipe.begin(i);
                    const double t0 = now_s();
                    if (sideband)
                        em.expand<0>(z.job, job, work_arena[static_cast<size_t>(i)] + z.start,
                                     z.prev, marks, pipe, c, z.len);
                    else
                        em.expand<1>(z.job, job, work_arena[static_cast<size_t>(i)] + z.start,
                                     z.prev, marks, pipe, c, z.len);
                    const double t1 = now_s();
                    expand_wall[static_cast<size_t>(t)] += t1 - t0;
                    expand_rows[static_cast<size_t>(t)] += c.rows;
                }
                pipe.close();
            } catch (...) {
                cancel.store(true, std::memory_order_relaxed);
                errs[static_cast<size_t>(t)] = std::current_exception();
            }
        };
        for (u64 t = 0; t < we; ++t) pool_threads.emplace_back(expand_work, t);
        std::exception_ptr main_err;
        u64 wave_rows = 0, emitted_jobs = 0;
        try {
            u64 current_job = ~0ull;
            u64 job_emitted = 0;
            for (u64 i = 0; i < work.size(); ++i) {
                const auto& z = work[static_cast<size_t>(i)];
                if (z.job != current_job) {
                    if (current_job != ~0ull)
                        check(job_emitted == em.plan.jobs[current_job].rows,
                              "fused parallel job row mass mismatch");
                    current_job = z.job;
                    job_emitted = 0;
                }
                const u64 remaining = em.plan.jobs[z.job].rows - job_emitted;
                const unsigned lane = queue.hold(i, cat_wait, em.stop);
                const u64 rows = pipes[static_cast<size_t>(lane)]->drain(out, i, remaining);
                job_emitted += rows;
                wave_rows += rows;
                fused.work.expand_rows += rows;
                if (z.last) {
                    check(job_emitted == em.plan.jobs[z.job].rows,
                          "fused parallel job row mass mismatch");
                    ++emitted_jobs;
                }
            }
            if (current_job != ~0ull)
                check(job_emitted == em.plan.jobs[current_job].rows,
                      "fused parallel job row mass mismatch");
        } catch (...) {
            main_err = std::current_exception();
            cancel.store(true, std::memory_order_relaxed);
        }
        if (cancel.load(std::memory_order_relaxed))
            for (auto& p : pipes) p->wake();
        for (auto& th : pool_threads) th.join();
        for (const auto& ex : errs) if (ex && !main_err) main_err = ex;
        if (main_err) std::rethrow_exception(main_err);
        check(emitted_jobs == wjobs && wave_rows == wave_want_rows,
              "fused parallel wave row/job coverage");
        for (const auto& p : pipes) {
            p->drained();
            sink_total += p->sink_s;
        }
        expand_wall_total += now_s() - ew0;
        u64 expand_total = 0;
        for (u64 r : expand_rows) expand_total += r;
        check(expand_total == wave_rows, "fused parallel expand row coverage");
        for (double w : expand_wall) fused.work.expand_s += w;
        ++waves;
        tiles += work.size();
        total_jobs += wjobs;
        total_rows += wave_rows;
    }
    check(total_rows == rp.rows - (rp.row_base == 0 ? 1 : 0),
          "fused parallel range row coverage");
    fused.parallel = true;
    fused.parallel_team = team;
    fused.parallel_waves += waves;
    fused.parallel_tiles += tiles;
    fused.parallel_cat_wait_s += cat_wait;
    fused.parallel_scan_s += now_s() - range_t0;
    fused.parallel_order_wall_s += order_wall_total;
    fused.parallel_expand_wall_s += expand_wall_total;
    fused.parallel_sink_s += sink_total;
    jobs_expanded = total_jobs;
    rows_expanded = total_rows;
}

template<class E, class Sink>
static void scan_fused_oversize_range(E& eng, rn::Engine* base, u64 n,
        rawview::View& view, const rangesummary::CodeMap& codes, const RangePlan& rp,
        Sink& sink, bool sideband, u64& jobs, u64& rows, FusedOversizeEmit& fused,
        u64 team = 1, const FusedArenaPool* pool = nullptr) {
    check(base != nullptr, "fused oversized range requires a lane engine");
    LocalWiresSink wires(codes);
    FusedRowWiresSink<Sink> out{sink, wires};
    if (rp.row_base == 0) {
        out.put(finiteemit::row(n, 0, view.end_predecessor()));
    }
    finiteemit::Span prev = rp.prev_in;
    u64 nrows = rp.row_base == 0 ? 1 : 0;
    u64 njobs = 0;
    if (fused_parallel_eligible(eng, rp, team, pool)) {
        u64 pjobs = 0, prows = 0;
        scan_fused_range_tiled(eng, rp, out, sideband, team, pool, fused, pjobs, prows);
        njobs += pjobs;
        nrows += prows;
    } else {
    for (u64 j = rp.j0; j < rp.j1; ++j) {
        const auto job = eng.emit->plan.jobs[j];
        finiteemit::Counts c_ord, c_exp;
        const double ord0 = now_s();
        eng.emit->order(j, job, eng.arena.data(), eng.sort_tmp.data(), c_ord);
        const double ord1 = now_s();
        const double exp0 = now_s();
        ForwardRows<FusedRowWiresSink<Sink>> fsink{out};
        if (sideband)
            eng.emit->template expand<0>(j, job, eng.arena.data(), prev,
                                         eng.marks.at(0), fsink, c_exp, job.d);
        else
            eng.emit->template expand<1>(j, job, eng.arena.data(), prev,
                                         eng.marks.at(0), fsink, c_exp, job.d);
        const double exp1 = now_s();
        fused.work.order_calls += 1;
        fused.work.order_desc += c_ord.loaded;
        fused.work.order_s += ord1 - ord0;
        fused.work.expand_rows += c_exp.rows;
        fused.work.expand_s += exp1 - exp0;
        check(c_exp.rows == job.rows, "fused oversized replay row count");
        nrows += job.rows;
        ++njobs;
        check(job.d > 0, "empty ordinary job");
        prev = eng.emit->span(eng.arena[job.d - 1]);
    }
    }
    check(nrows == rp.rows, "fused oversized range row coverage");
    wires.finish();
    check(wires.s.rows == rp.rows, "fused oversized Wires row count");
    LocalWireSummary derived = std::move(wires.s);
    derived.mid.first_p = derived.first_p; derived.mid.first_h = derived.first_h;
    derived.mid.first_b = derived.first_b;
    derived.mid.last_p = derived.last_p; derived.mid.last_h = derived.last_h;
    derived.mid.last_b = derived.last_b;
    const char* ov = std::getenv("ONE_EXPANSION_VERIFY_WIRES");
    if (ov && std::string(ov) == "1") {
        if constexpr (std::is_same_v<E, rn::LaneEngine>) {
            LocalWireSummary reference = scan_local_lane(eng, n, view, codes, rp);
            check_local_wire_equal(derived, reference, "fused row Wires vs Wires expansion");
            fused.work.add(reference.slice);
        } else {
            check(false, "ONE_EXPANSION_VERIFY_WIRES requires a lane engine");
        }
    }
    fused.row_wires = true;
    fused.expected_runs = derived.local_runs - (rp.end_open ? 1 : 0);
    derived.fused_row_wires = true;
    derived.slice = fused.work;
    fused.summary = std::move(derived);
    jobs = njobs;
    rows = nrows;
}

// W42 carry-ordered multi-range fused scheduler.  A range's incoming carry
// (global run base, open run, occ/cum/lastSample, sample phase and chi sweep)
// is exact only after the previous range's local summary is composed, so ranges
// run in carry order.  Each range still gets ONE descriptor order and ONE row
// expansion because the previous range's closed/local summary (and therefore
// this range's carry) is known before its scan starts.  The only lookahead is
// the boundary byte on each side of a range seam: a bounded descriptor-key
// scan of the single boundary job, using the same exact comparator as
// `Emit::order`, with no radix sort and no row expansion.  The W40 `K=1` path
// and the unchanged two-pass schedule remain the fallback for every unsupported
// job (exact/rank-window or partial-job interval).
struct BoundaryByteProbe {
    unsigned first_byte = 512, last_byte = 512;
    u64 descriptors = 0, key_cmps = 0, text_cmps = 0, occurrence_ops = 0, tie_classes = 0;
};

static BoundaryByteProbe scan_job_boundary_bytes(rn::Engine& e, u64 job_index) {
    const auto job = e.emit->plan.jobs[job_index];
    check(!job.exact, "fused multi-range boundary lookahead requires an ordinary job");
    const finiteemit::Emit& em = *e.emit;
    const rawview::View& v = *e.view;
    const u64 known = std::max<u64>(em.skip(job.band), job.depth);
    BoundaryByteProbe out;
    finiteemit::Slot min_slot{}, max_slot{};
    finiteemit::Span min_span{}, max_span{};
    u64 min_count = 0, max_count = 0;
    u64 min_r = 0, min_off = 0, max_r = 0, max_off = 0;
    auto cmp_slot = [&](const finiteemit::Slot& x, const finiteemit::Span& sx,
                        const finiteemit::Slot& y, const finiteemit::Span& sy) -> int {
        if (x.k1 != y.k1) return x.k1 < y.k1 ? -1 : 1;
        if (x.k2 != y.k2) return x.k2 < y.k2 ? -1 : 1;
        ++out.key_cmps;
        ++out.text_cmps;
        const int z = em.cmp_from(sx, sy, known);
        return z < 0 ? -1 : (z > 0 ? 1 : 0);
    };
    em.plan.visit(job, [&](u64 r, u64 off, u64 tok, finiteemit::Span s) {
        ++out.descriptors;
        const finiteemit::Slot sl = em.pack(r, off, tok, known, s);
        if (!min_count) {
            min_slot = sl; min_span = s; min_count = 1; min_r = r; min_off = off;
        } else {
            const int z = cmp_slot(sl, s, min_slot, min_span);
            if (z < 0) { min_slot = sl; min_span = s; min_count = 1; min_r = r; min_off = off; }
            else if (z == 0) ++min_count;
        }
        if (!max_count) {
            max_slot = sl; max_span = s; max_count = 1; max_r = r; max_off = off;
        } else {
            const int z = cmp_slot(sl, s, max_slot, max_span);
            if (z > 0) { max_slot = sl; max_span = s; max_count = 1; max_r = r; max_off = off; }
            else if (z == 0) ++max_count;
        }
    });
    check(out.descriptors == job.d && min_count && max_count,
          "fused multi-range boundary lookahead descriptor coverage");
    auto class_byte = [&](const finiteemit::Span& key, const finiteemit::Slot& key_slot,
                          u64 count, u64 single_r, u64 single_off,
                          bool want_first) -> unsigned {
        if (count == 1) {
            const u64 hi = v.after_head(single_r);
            check(hi > single_r, "fused multi-range boundary singleton has no occurrence");
            const u64 z = want_first ? single_r : hi - 1;
            const u64 p = v.position(z) + single_off;
            ++out.occurrence_ops;
            return unsigned(v.at_offset(z, single_off, p));
        }
        ++out.tie_classes;
        check(!key.terminal && key.len > 8, "fused multi-range boundary tie class has a short key");
        const u64 left = key.len - 8;
        bool have = false;
        u64 best = 0;
        em.plan.visit(job, [&](u64 r, u64 off, u64 tok, finiteemit::Span s) {
            const finiteemit::Slot sl = em.pack(r, off, tok, known, s);
            if (sl.k1 != key_slot.k1 || sl.k2 != key_slot.k2) return;
            ++out.key_cmps;
            if (em.cmp_from(key, s, known) != 0) return;
            const u64 hi = v.after_head(r);
            for (u64 z = r; z < hi; ++z) {
                const u64 succ = v.successor(z);
                ++out.occurrence_ops;
                if (!have || (want_first ? succ < best : succ > best)) {
                    best = succ; have = true;
                }
            }
        });
        check(have && best <= em.m, "fused multi-range boundary tie class has no occurrence");
        const u64 pos = v.position(best);
        check(pos >= left, "fused multi-range boundary tie row position underrun");
        return unsigned(v.before_successor(best, left, pos - left));
    };
    out.first_byte = class_byte(min_span, min_slot, min_count, min_r, min_off, true);
    out.last_byte = class_byte(max_span, max_slot, max_count, max_r, max_off, false);
    return out;
}

static bool fused_multirange_supported(const rn::Engine& e,
                                       const std::vector<RangePlan>& ranges) {
    if (ranges.size() < 2) return false;
    for (size_t g = 0; g < ranges.size(); ++g) {
        const auto& rp = ranges[g];
        if (rp.rows == 0 || rp.j0 >= rp.j1 || rp.first_lo != 0) return false;
        for (u64 j = rp.j0; j < rp.j1; ++j) {
            const auto& job = e.emit->plan.jobs[j];
            const u64 hi = j + 1 == rp.j1 && rp.last_hi != ~0ull ? rp.last_hi : job.rows;
            if (job.exact || hi != job.rows || job.d == 0 || job.d > e.plan_slots)
                return false;
        }
    }
    return true;
}

// Oversized/two-pass ranges: order each whole job into the lane's bounded
// per-job slot arena (offset 0, reused for the next job so no range slots are
// retained across jobs) and accumulate the exact descriptor grid in ascending
// job order.  The derived LocalWireSummary supplies the range's Wires/carry/
// m12/m13 fields exactly as the retained pass (W11/W12), so the Wires expand<1>
// row expansion is skipped here; the range's single full expansion is the later
// replay.  Exact/rank-window jobs and partial-job intervals keep the unchanged
// Wires row scan as the explicit `source=Wires` fallback.
static LocalWireSummary scan_local_lane_oversize(rn::LaneEngine& le, u64 n,
        rawview::View& view, const rangesummary::CodeMap& codes,
        const RangePlan& rp, const one_expansion::Cert* oe_cert) {
    const bool oe_enabled = oe_cert != nullptr;
    const bool oe_cache_available = le.emit->pair && le.emit->payload <= 56;
    const char* oe_verify_env = std::getenv("ONE_EXPANSION_VERIFY_WIRES");
    const bool oe_verify_wires = oe_enabled && oe_verify_env && std::string(oe_verify_env) == "1";
    bool oe_primary_supported = oe_enabled;
    if (oe_primary_supported)
        for (u64 j = rp.j0; j < rp.j1; ++j) {
            const auto& job = le.emit->plan.jobs[j];
            const u64 lo = j == rp.j0 ? rp.first_lo : 0;
            const u64 hi = j + 1 == rp.j1 && rp.last_hi != ~0ull ? rp.last_hi : job.rows;
            if (job.exact || lo != 0 || hi != job.rows || job.d == 0 ||
                job.d > le.arena.size() || job.d > le.sort_tmp.size())
                oe_primary_supported = false;
        }
    if (!oe_primary_supported)
        return scan_local_lane(le, n, view, codes, rp);
    one_expansion::GridRange oe_grid;
    one_expansion::OrderCacheStats oe_order;
    one_expansion::GridAccum oe_acc(view, codes, *le.emit, oe_cert,
                                    oe_cache_available, oe_cache_available, oe_grid,
                                    finiteemit::key_meta_available(le.emit->payload));
    if (rp.row_base == 0) {
        const uint16_t end_pred = view.end_predecessor();
        oe_acc.init_sentinel(uint16_t(codes.code(uint16_t(end_pred))), n, end_pred);
    }
    SliceWork work;
    finiteemit::Span prev = rp.prev_in;
    // The row-0 END sentinel row is counted by the grid's init_sentinel block.
    u64 rows = rp.row_base == 0 ? 1 : 0;
    for (u64 j = rp.j0; j < rp.j1; ++j) {
        const auto job = le.emit->plan.jobs[j];
        finiteemit::GroupMarker job_marker = le.marker_view(0, job.d);
        finiteemit::Counts c;
        const double oe_ord0 = now_s();
        one_expansion::order_cached(*le.emit, j, job, le.arena.data(),
                                    le.sort_tmp.data(), c, oe_cache_available, oe_order,
                                    &job_marker);
        c.sort = now_s() - oe_ord0;
        const u64 known = std::max<u64>(le.emit->skip(job.band), job.depth);
        const double oe_g0 = now_s();
        oe_acc.process_job(job, le.arena.data(), job.d, known, prev, &job_marker);
        oe_grid.grid_cpu += now_s() - oe_g0;
        work.order_calls += 1; work.order_desc += c.loaded; work.order_s += c.sort;
        rows += job.rows;
        check(job.d > 0, "empty ordinary job");
        prev = le.emit->span(le.arena[job.d - 1]);
    }
    check(rows == rp.rows, "oversize local Wires range coverage");
    oe_acc.finish();
    oe_grid.order = oe_order;
    oe_grid.c.sampled_tail_position_reads = 0;
    LocalWireSummary ws;
    if (oe_grid.supported) {
        check(oe_grid.rows == rp.rows, "one-expansion grid range row count");
        LocalWireSummary derived = local_wire_from_grid(oe_acc.derived(), oe_grid);
        check(oe_grid.rows == derived.rows && oe_grid.runs == derived.local_runs,
              "one-expansion grid rows/runs differ from derived Wires summary");
        check(oe_grid.count == derived.count && oe_grid.bytes == derived.bytes,
              "one-expansion grid m12/m13 seeds differ from derived Wires summary");
        check(oe_grid.first_code == derived.first.code &&
              oe_grid.first_len == derived.first.len &&
              oe_grid.last_code == derived.last.code &&
              oe_grid.last_len == derived.last.len,
              "one-expansion grid first/last run differs from derived Wires summary");
        if (oe_verify_wires) {
            LocalWireSummary reference = scan_local_lane(le, n, view, codes, rp);
            check_local_wire_equal(derived, reference, "oversize grid vs Wires expansion");
            work.add(reference.slice);
        }
        oe_grid.primary_wires = true;
        ws = std::move(derived);
    } else {
        // Defensive explicit fallback for an unsupported grid (exact jobs are
        // pre-filtered above): the Wires row scan owns the summary.
        ws = scan_local_lane(le, n, view, codes, rp);
    }
    ws.slice.add(work);
    ws.oe_grid = std::move(oe_grid);
    ws.oe_grid.enabled = true;
    return ws;
}
#endif

// Pass 1 of the retained two-pass schedule: one order() per job, with the
// ordered slot array kept in the lane arena at a recorded offset.  Under the
// one-expansion prototype the order-integrated exact descriptor grid is the
// primary source of the local Wires summary for supported ranges, so the
// retained Wires row expansion is skipped (row_expansions stays 1: replay only).
// Unsupported/exact ranges keep the existing Wires expansion as the fallback.
static LocalWireSummary scan_local_lane_retained(rn::LaneEngine& le, u64 n,
        rawview::View& view, const rangesummary::CodeMap& codes,
        const RangePlan& rp, std::vector<u64>& offsets, SliceWork& work,
        u64 base_slots = 0
#ifdef ONE_EXPANSION_PROTOTYPE
        , const one_expansion::Cert* oe_cert = nullptr
#endif
        ) {
    const size_t jobs_n = size_t(rp.j1 - rp.j0);
    offsets.assign(jobs_n, 0);
    LocalWiresSink scan(codes);
    LocalCollector collector{scan};
#ifdef ONE_EXPANSION_PROTOTYPE
    const bool oe_enabled = oe_cert != nullptr;
    const bool oe_cache_available = le.emit->pair && le.emit->payload <= 56;
    const char* oe_verify_env = std::getenv("ONE_EXPANSION_VERIFY_WIRES");
    const bool oe_verify_wires = oe_enabled && oe_verify_env && std::string(oe_verify_env) == "1";
    bool oe_primary_supported = oe_enabled;
    if (oe_primary_supported)
        for (u64 j = rp.j0; j < rp.j1; ++j)
            if (le.emit->plan.jobs[j].exact) oe_primary_supported = false;
    const bool wires_expand = !oe_enabled || !oe_primary_supported || oe_verify_wires;
    one_expansion::GridRange oe_grid;
    one_expansion::OrderCacheStats oe_order;
    std::unique_ptr<one_expansion::GridAccum> oe_acc;
    if (oe_enabled) {
        oe_acc = std::make_unique<one_expansion::GridAccum>(view, codes, *le.emit, oe_cert,
                                                            oe_cache_available, oe_cache_available,
                                                            oe_grid,
                                                            finiteemit::key_meta_available(le.emit->payload));
        if (rp.row_base == 0) {
            const uint16_t end_pred = view.end_predecessor();
            oe_acc->init_sentinel(uint16_t(codes.code(uint16_t(end_pred))), n, end_pred);
        }
    }
    const double oe_t0 = oe_enabled ? now_s() : 0.0;
#else
    const bool wires_expand = true;
#endif
    u64 rows = 0, used_slots = base_slots;
    if (rp.row_base == 0) {
        finiteemit::Row sentinel = finiteemit::row(n, 0, view.end_predecessor());
        if (wires_expand) collector.put(sentinel);
        ++rows;
    }
    finiteemit::Span prev = rp.prev_in;
    const u64 arena_slots = le.arena.size();
    for (u64 j = rp.j0; j < rp.j1; ++j) {
        const auto job = le.emit->plan.jobs[j];
        const u64 lo = j == rp.j0 ? rp.first_lo : 0;
        const u64 hi = j + 1 == rp.j1 && rp.last_hi != ~0ull ? rp.last_hi : job.rows;
        check(lo == 0 && hi == job.rows, "retained Wires scan needs whole jobs");
        check(job.d <= le.sort_tmp.size(), "retained job exceeds sort scratch");
        check(used_slots <= arena_slots && job.d <= arena_slots - used_slots,
              "range ordered slots exceed lane arena");
        finiteemit::GroupMarker job_marker = le.marker_view(used_slots, job.d);
        finiteemit::Counts c;
#ifdef ONE_EXPANSION_PROTOTYPE
        if (oe_enabled) {
            const double oe_ord0 = now_s();
            one_expansion::order_cached(*le.emit, j, job, le.arena.data() + used_slots,
                                        le.sort_tmp.data(), c, oe_cache_available, oe_order,
                                        &job_marker);
            c.sort = now_s() - oe_ord0;
            const u64 known = std::max<u64>(le.emit->skip(job.band), job.depth);
            const double oe_g0 = now_s();
            oe_acc->process_job(job, le.arena.data() + used_slots, job.d, known, prev,
                                &job_marker);
            oe_grid.grid_cpu += now_s() - oe_g0;
        } else
#endif
        le.emit->order(j, job, le.arena.data() + used_slots, le.sort_tmp.data(), c,
                       false, nullptr, nullptr, &job_marker);
        work.order_calls += 1; work.order_desc += c.loaded; work.order_s += c.sort;
        if (wires_expand) {
            ForwardRows<LocalCollector> sink{collector};
            le.emit->template expand<1>(j, job, le.arena.data() + used_slots, prev,
                                        le.marks.at(0), sink, c, job.d, false, false,
                                        &job_marker);
            work.expand_rows += c.rows; work.expand_s += c.produce;
        }
        offsets[size_t(j - rp.j0)] = used_slots;
        // Keep the slot-array offset aligned to the job's own slice for replay.
        check(used_slots <= UINT64_MAX - job.d, "retained slot offset overflow");
        const u64 last_slot = used_slots + job.d;
        used_slots = last_slot;
        rows += hi - lo;
        if (job.exact) prev = job.anchor;
        else {
            check(job.d > 0, "empty ordinary job");
            prev = le.emit->span(le.arena[last_slot - 1]);
        }
    }
    check(rows == rp.rows, "retained local Wires range coverage");
    if (wires_expand) {
        scan.finish();
        check(collector.rows == rp.rows && scan.s.rows == rp.rows, "retained local Wires row count");
        scan.s.mid.first_p = scan.s.first_p; scan.s.mid.first_h = scan.s.first_h;
        scan.s.mid.first_b = scan.s.first_b;
        scan.s.mid.last_p = scan.s.last_p; scan.s.mid.last_h = scan.s.last_h;
        scan.s.mid.last_b = scan.s.last_b;
    }
#ifdef ONE_EXPANSION_PROTOTYPE
    if (oe_enabled) {
        oe_acc->finish();
        oe_grid.order = oe_order;
        oe_grid.c.sampled_tail_position_reads = 0;
        if (oe_grid.supported) {
            check(oe_grid.rows == rp.rows, "one-expansion grid range row count");
            LocalWireSummary derived = local_wire_from_grid(oe_acc->derived(), oe_grid);
            check(oe_grid.rows == derived.rows && oe_grid.runs == derived.local_runs,
                  "one-expansion grid rows/runs differ from derived Wires summary");
            check(oe_grid.count == derived.count && oe_grid.bytes == derived.bytes,
                  "one-expansion grid m12/m13 seeds differ from derived Wires summary");
            check(oe_grid.first_code == derived.first.code &&
                  oe_grid.first_len == derived.first.len &&
                  oe_grid.last_code == derived.last.code &&
                  oe_grid.last_len == derived.last.len,
                  "one-expansion grid first/last run differs from derived Wires summary");
            if (oe_primary_supported) {
                if (oe_verify_wires)
                    check_local_wire_equal(derived, scan.s, "grid vs Wires expansion");
                oe_grid.primary_wires = true;
                scan.s = std::move(derived);
            } else if (wires_expand) {
                // Fallback range: Wires expansion remains authoritative.
                check_local_wire_equal(derived, scan.s, "fallback grid vs Wires expansion");
            }
            // Otherwise keep the existing Wires summary; a supported grid
            // agrees with it on the fields above.
            if (!oe_primary_supported) {
                check(oe_grid.rows == scan.s.rows && oe_grid.runs == scan.s.local_runs,
                      "one-expansion grid rows/runs differ from Wires summary");
                check(oe_grid.count == scan.s.count && oe_grid.bytes == scan.s.bytes,
                      "one-expansion grid m12/m13 seeds differ from Wires summary");
            }
        }
        scan.s.oe_grid = std::move(oe_grid);
        scan.s.oe_grid.enabled = true;
        (void)oe_t0;
    }
#endif
    return std::move(scan.s);
}

// Replay a range from the ordered slots pass 1 retained at `offsets`: no
// order(), no descriptor gather.  The row stream is identical to
// scan_range_rows_lane (same prev chain, sentinel, sideband mode).
template<class Consumer>
static u64 scan_range_rows_slots_lane(rn::LaneEngine& le, u64 n, rawview::View& view,
        const RangePlan& rp, const finiteemit::Span& prev_in, Consumer& consumer,
        u64& jobs_expanded, u64& job_rows_expanded, SliceWork* work,
        bool sideband, const std::vector<u64>& offsets) {
    check(offsets.size() == size_t(rp.j1 - rp.j0), "retained slot offsets shape");
    finiteemit::Span prev = prev_in;
    u64 rows = 0;
    if (rp.row_base == 0) {
        finiteemit::Row sentinel = finiteemit::row(n, 0, view.end_predecessor());
        consumer.put(sentinel); ++rows;
    }
    for (u64 j = rp.j0; j < rp.j1; ++j) {
        const auto job = le.emit->plan.jobs[j];
        const u64 lo = j == rp.j0 ? rp.first_lo : 0;
        const u64 hi = j + 1 == rp.j1 && rp.last_hi != ~0ull ? rp.last_hi : job.rows;
        check(lo == 0 && hi == job.rows, "retained replay needs whole jobs");
        const u64 off = offsets[size_t(j - rp.j0)];
        check(off <= le.arena.size() && job.d <= le.arena.size() - off,
              "retained slot offset bounds");
        finiteemit::Counts c;
        finiteemit::GroupMarker job_marker{};
        const finiteemit::GroupMarker* marker_ptr = nullptr;
        if (!job.exact && le.marker_ready()) {
            job_marker = le.marker_view(off, job.d);
            marker_ptr = &job_marker;
        }
        ForwardRows<Consumer> sink{consumer};
        if (sideband)
            le.emit->template expand<0>(j, job, le.arena.data() + off, prev,
                                        le.marks.at(0), sink, c, job.d, false, false,
                                        marker_ptr);
        else
            le.emit->template expand<1>(j, job, le.arena.data() + off, prev,
                                        le.marks.at(0), sink, c, job.d, false, false,
                                        marker_ptr);
        if (work) {
            work->expand_rows += c.rows;
            work->expand_s += c.produce;
        }
        rows += hi - lo; ++jobs_expanded; job_rows_expanded += hi - lo;
        if (job.exact) prev = job.anchor;
        else {
            check(job.d > 0, "empty ordinary job");
            prev = le.emit->span(le.arena[off + job.d - 1]);
        }
    }
    check(rows == rp.rows, "retained replay row coverage");
    return rows;
}

static std::vector<LocalWireSummary> scan_local_wires(
        rn::Engine& base, const rangesummary::CodeMap& codes,
        const std::vector<RangePlan>& ranges, int lanes, u64 workers, u64 grant,
        double& prep_s, double& cpu_sum) {
    std::vector<LocalWireSummary> out(ranges.size());
    lanes = int(std::max<u64>(1, std::min<u64>(u64(std::max(1, lanes)), ranges.size())));
    if (lanes <= 1) {
        prep_s = 0;
        const double c0 = thread_cpu_s();
        for (u64 g = 0; g < ranges.size(); ++g) {
            out[g] = scan_local_engine(base, codes, ranges[g]);
            if (std::getenv("BOUNDARY_LOCAL_WIRES_DEBUG"))
                std::fprintf(stderr, "LOCAL_WIRES g=%llu runs=%llu mid=%llu\\n",
                    (unsigned long long)g, (unsigned long long)out[g].local_runs,
                    (unsigned long long)out[g].mid.runs);
        }
        cpu_sum = thread_cpu_s() - c0;
        return out;
    }
    std::vector<u64> order(ranges.size());
    for (u64 i = 0; i < order.size(); ++i) order[i] = i;
    std::sort(order.begin(), order.end(), [&](u64 a, u64 b) {
        if (ranges[a].rows != ranges[b].rows) return ranges[a].rows > ranges[b].rows;
        return a < b;
    });
    std::atomic<u64> next{0};
    std::vector<double> prep(lanes, 0.0), cpu(lanes, 0.0);
    std::vector<std::exception_ptr> errors(lanes);
    auto shared_markers = std::make_shared<finiteemit::MarkerPool>(
        std::min<u64>(base.plan_slots, finiteemit::GROUP_MARKER_MAX_SLOTS_PER_LANE), u64(lanes));
    std::vector<std::thread> pool;
    for (int t = 0; t < lanes; ++t) {
        pool.emplace_back([&, t] {
            const double c0 = thread_cpu_s();
            try {
                const double p0 = now_s();
                rn::LaneEngine le(*base.ix, *base.view, workers, grant,
                                  base.plan_slots, base.posting_ram, shared_markers, u64(t));
                prep[t] = now_s() - p0;
                for (;;) {
                    const u64 i = next.fetch_add(1, std::memory_order_relaxed);
                    if (i >= order.size()) break;
                    const u64 g = order[i];
                    out[g] = scan_local_lane(le, base.n, *base.view, codes, ranges[g]);
                }
            } catch (...) { errors[t] = std::current_exception(); }
            cpu[t] = thread_cpu_s() - c0;
        });
    }
    for (auto& th : pool) th.join();
    for (const auto& e : errors) if (e) std::rethrow_exception(e);
    prep_s = 0; for (double v : prep) prep_s = std::max(prep_s, v);
    cpu_sum = 0; for (double v : cpu) cpu_sum += v;
    return out;
}

static rangesummary::RunFields merge_local_runs(const rangesummary::RunFields& a,
                                                const rangesummary::RunFields& b) {
    check(a.code == b.code, "merged run code mismatch");
    rangesummary::RunFields r;
    r.code = a.code; r.len = a.len + b.len; r.h = a.h; r.t = b.t;
    r.top = a.top;
    // b.top is the first continued row's LCP, which the writer's RunScanner
    // folds into interior; b.interior alone excludes it and would drop a
    // clamp/witness at a range boundary inside an open run.
    r.interior = std::min(a.interior, std::min(b.top, b.interior));
    return r;
}
static void carry_sweep_from_tracker(pfprows::funnel::DirectScanCarry& c,
                                     const rangesummary::SweepTracker& tr) {
    c.first = tr.s.first != 0; c.m = tr.s.m; c.p = tr.s.p;
    c.p_sa_last = tr.s.p_sa_last; c.previous_interior = tr.s.previous_interior;
    c.rr_len = tr.s.rr_len; c.rr_pos = tr.s.rr_pos;
    for (unsigned x = 0; x < 256; ++x) c.rr_act[x] = tr.s.rr_act[x];
}
static void advance_boundary_run(pfprows::funnel::DirectScanCarry& carry,
                                 const rangesummary::RunFields& f, u64 n) {
    rangesummary::SweepTracker tr(n);
    rangesummary::SweepState in{};
    in.rr_len = carry.rr_len; in.rr_pos = carry.rr_pos;
    for (unsigned c = 0; c < 256; ++c) in.rr_act[c] = u8(carry.rr_act[c]);
    in.m = carry.m; in.p = carry.p; in.p_sa_last = carry.p_sa_last;
    in.previous_interior = carry.previous_interior; in.first = carry.first ? 1 : 0;
    tr.set_state(in);
    tr.advance(u8(f.code), f.h, f.t, f.top, f.interior);
    carry_sweep_from_tracker(carry, tr);
}
static void observe_carry_run(pfprows::funnel::DirectScanCarry& carry, u64 k,
                              unsigned c, u64 len, u64 owner,
                              std::vector<std::pair<u64,std::array<u64,4>>>& fixes) {
    const u64 previous_occ = carry.lastSampleOcc[c];
    const u64 previous_group = carry.sample_group[c];
    const u64 previous_run = carry.lastSample[c];
    if (carry.occ[c] % rangesummary::RUN_DIR_OCC == 0 ||
        k - carry.lastSample[c] >= rangesummary::RUN_DIR_GAP) {
        carry.lastSample[c] = k; carry.lastSampleOcc[c] = carry.occ[c];
    }
    carry.idx_row += len; carry.cum[c] += len; ++carry.occ[c];
    if (carry.lastSample[c] == k) {
        if (previous_group != rangesummary::NO_GROUP && previous_group != owner)
            fixes.push_back({k, {previous_group, previous_run, c,
                                   carry.lastSampleOcc[c] - previous_occ}});
        carry.sample_group[c] = owner;
    }
}
static GroupCarry make_group_carry(const pfprows::funnel::DirectScanCarry& state,
                                   const CarryIn& nx, u64 n, u64 row_base,
                                   const std::vector<std::array<u64,4>>& fixes) {
    GroupCarry g;
    g.n = n; g.row_base = row_base; g.run_base = nx.run_base; g.prev = nx.prev;
    g.open = nx.open; g.c = nx.c; g.len = nx.len; g.h = nx.h; g.t = nx.t;
    g.top = nx.top; g.interior = nx.interior; g.boundary_fresh = nx.boundary_fresh;
    g.first = state.first; g.m = state.m; g.p = state.p;
    g.p_sa_last = state.p_sa_last; g.previous_interior = state.previous_interior;
    for (unsigned c = 0; c < 256; ++c) {
        g.rr_len[c] = state.rr_len[c]; g.rr_pos[c] = state.rr_pos[c];
        g.rr_act[c] = state.rr_act[c];
    }
    g.idx_row = nx.idx_row;
    for (unsigned c = 0; c < 256; ++c) {
        g.occ[c] = nx.occ[c]; g.cum[c] = nx.cum[c];
        g.lastSample[c] = nx.lastSample[c]; g.lastSampleOcc[c] = nx.lastSampleOcc[c];
        g.sample_group[c] = state.sample_group[c];
    }
    g.fixes = fixes;
    return g;
}

// Incremental local Wires carry composer.  One call per range in plan order;
// the caller supplies the next boundary's first byte (or end_open=false for the
// last range).  This is the same transition compose_local_wires used to run in
// one loop, split so a range can be replayed as soon as its own carry and the
// following range's first byte exist.
struct LocalWireComposer {
    std::vector<LocalWireSummary>& scans;
    const rangesummary::CodeMap& codes;
    std::vector<RangePlan>& ranges;
    std::vector<CarryIn>& carry_in;
    std::vector<GroupCarry>& full_carries;
    bool full_enabled;
    RepairLedgerMode ledger_mode = RepairLedgerMode::Off;
    bool use_ledger = false;
    RepairLedger ledger;
    std::vector<std::array<u64,4>> all_fixes;
    pfprows::funnel::DirectScanCarry carry;
    rangesummary::RunFields open_run{};
    u64 open_start = 0, run_prefix = 0;
    u64 fresh_checks = 0, open_checks = 0, stepped = 0;
    bool have_open = false, prev_end_open = false;
    LocalWireComposer(std::vector<LocalWireSummary>& s, const rangesummary::CodeMap& c,
                      std::vector<RangePlan>& r, std::vector<CarryIn>& ci,
                      std::vector<GroupCarry>& fc, bool full,
                      RepairLedgerMode lm = RepairLedgerMode::Off)
        : scans(s), codes(c), ranges(r), carry_in(ci), full_carries(fc), full_enabled(full),
          ledger_mode(lm), use_ledger(lm != RepairLedgerMode::Off),
          ledger(repair_ledger_policy_for_mode(lm)) {
        const u64 K = scans.size();
        carry_in.assign(K, CarryIn{});
        carry_in[0].prev = codes.n - 1; carry_in[0].boundary_fresh = true;
        if (full_enabled) {
            full_carries.assign(K, GroupCarry{});
            full_carries[0].n = codes.n; full_carries[0].row_base = 0;
            full_carries[0].run_base = 0; full_carries[0].prev = codes.n - 1;
            full_carries[0].boundary_fresh = true;
            if (use_ledger) {
                full_carries[0].ledger_compact = true;
                full_carries[0].repair_prefix_pending = false;
                full_carries[0].repair_prefix_offset = 0;
                full_carries[0].repair_prefix_count = 0;
                full_carries[0].repair_prefix_digest = rowfinish::REPAIR_LEDGER_FNV_OFFSET;
            }
        }
    }
    void step(u64 g, bool end_open) {
        const u64 K = scans.size();
        check(g == stepped && g < K, "local Wires composition order");
        check(scans[g].local_runs > 0, "empty local Wires range");
        auto& s = scans[g];
        if (end_open) {
            check(g + 1 < K, "last range cannot end open");
            check(scans[g].last_b == scans[g + 1].first_b,
                  "boundary byte continuation mismatch");
            check(scans[g].last.code == scans[g + 1].first.code,
                  "boundary code continuation mismatch");
        } else if (g + 1 < K) {
            check(scans[g].last_b != scans[g + 1].first_b,
                  "fresh boundary bytes are equal");
            check(scans[g].last.code != scans[g + 1].first.code,
                  "fresh boundary codes are equal");
        }
        ranges[g].start_open = g ? prev_end_open : false;
        ranges[g].end_open = end_open;
        ranges[g].first_run = run_prefix;
        ranges[g].runs = s.local_runs - (end_open ? 1 : 0);
        ranges[g].first_byte = s.first_b;
        ranges[g].last_byte = s.last_b;
        for (unsigned c = 0; c < 256; ++c) {
            for (auto& k : s.mid.head[c]) k += run_prefix;
            for (auto& k : s.mid.tail[c]) k += run_prefix;
        }
        const u64 next_prefix = run_prefix + ranges[g].runs;
        std::vector<std::pair<u64,std::array<u64,4>>> fixes_g;
        const u64 owner = ranges[g].row_base;
        u64 row_cursor = ranges[g].row_base;
        if (s.local_runs == 1) {
            rangesummary::RunFields f = s.first;
            if (ranges[g].start_open) {
                check(have_open, "local Wires missing incoming open run");
                f = merge_local_runs(open_run, f);
                row_cursor = open_start;
            }
            if (ranges[g].end_open) {
                have_open = true; open_run = f; open_start = row_cursor;
                carry.idx_row = open_start;
            } else {
                advance_boundary_run(carry, f, codes.n);
                observe_carry_run(carry, run_prefix, f.code, f.len, owner, fixes_g);
                carry.idx_row = row_cursor + f.len;
                have_open = false;
            }
        } else {
            rangesummary::RunFields first = s.first;
            if (ranges[g].start_open) {
                check(have_open, "local Wires missing incoming first run");
                first = merge_local_runs(open_run, first);
                row_cursor = open_start;
            }
            advance_boundary_run(carry, first, codes.n);
            observe_carry_run(carry, run_prefix, first.code, first.len, owner, fixes_g);
            row_cursor += first.len;
            if (s.mid.runs) {
                u64 mid_rows = 0;
                for (unsigned c = 0; c < 256; ++c) mid_rows += s.mid.bytes[c];
                pfprows::funnel::direct_apply_scan(s.mid, owner, 0, codes.n, carry, fixes_g);
                row_cursor += mid_rows;
                carry.idx_row = row_cursor;
            }
            rangesummary::RunFields last = s.last;
            const u64 last_start = ranges[g].row_end - last.len;
            check(last_start == row_cursor, "local Wires row cursor/last run mismatch");
            if (ranges[g].end_open) {
                have_open = true; open_run = last; open_start = last_start;
                carry.idx_row = open_start;
            } else {
                advance_boundary_run(carry, last, codes.n);
                observe_carry_run(carry, run_prefix + s.local_runs - 1,
                                  last.code, last.len, owner, fixes_g);
                have_open = false;
                carry.idx_row = row_cursor + last.len;
                check(carry.idx_row == ranges[g].row_end, "local Wires end row");
            }
        }
        std::sort(fixes_g.begin(), fixes_g.end(),
                  [](const auto& a, const auto& b) { return a.first < b.first; });
        std::vector<std::array<u64,4>> fixes_local;
        RepairPrefix prefix{};
        if (use_ledger) {
            fixes_local.reserve(fixes_g.size());
            for (const auto& f : fixes_g) fixes_local.push_back(f.second);
            prefix = ledger.append(fixes_local);
        } else {
            for (const auto& f : fixes_g) all_fixes.push_back(f.second);
        }
        run_prefix = next_prefix;
        if (g + 1 < K) {
            CarryIn nx;
            nx.run_base = run_prefix; nx.open = end_open;
            nx.boundary_fresh = !end_open; nx.prev = s.last_p;
            nx.idx_row = have_open ? open_start : ranges[g].row_end;
            nx.start_row = nx.idx_row;
            if (nx.open) {
                check(have_open, "missing open carry at local boundary");
                nx.c = u8(open_run.code); nx.len = open_run.len; nx.h = open_run.h;
                nx.t = open_run.t; nx.top = open_run.top; nx.interior = open_run.interior;
                ++open_checks;
                check(open_run.code == scans[g + 1].first.code,
                      "open run code does not meet next range");
                check(run_prefix == ranges[g].first_run + s.local_runs -
                      (ranges[g].end_open ? 1 : 0), "open run index continuity");
            } else {
                nx.c = u8(s.last.code); nx.len = 0; nx.top = s.last.top;
                nx.interior = s.last.interior;
                ++fresh_checks;
            }
            std::copy(carry.occ.begin(), carry.occ.end(), nx.occ.begin());
            std::copy(carry.cum.begin(), carry.cum.end(), nx.cum.begin());
            std::copy(carry.lastSample.begin(), carry.lastSample.end(), nx.lastSample.begin());
            std::copy(carry.lastSampleOcc.begin(), carry.lastSampleOcc.end(), nx.lastSampleOcc.begin());
            carry_in[g + 1] = nx;
            if (full_enabled) {
                if (use_ledger) {
                    full_carries[g + 1] = make_group_carry(carry, nx, codes.n,
                                                           ranges[g + 1].row_base, fixes_local);
                    auto& gc = full_carries[g + 1];
                    gc.ledger_compact = true;
                    gc.repair_prefix_pending = false;
                    gc.repair_prefix_offset = prefix.offset;
                    gc.repair_prefix_count = prefix.count;
                    gc.repair_prefix_digest = prefix.digest;
                } else {
                    full_carries[g + 1] = make_group_carry(carry, nx, codes.n,
                                                           ranges[g + 1].row_base, all_fixes);
                }
            }
        }
        prev_end_open = end_open;
        ++stepped;
    }
    void finish() { check(!have_open, "corpus ends inside an open local Wires run"); }
};

static void compose_local_wires(std::vector<LocalWireSummary>& scans,
                                const rangesummary::CodeMap& codes,
                                std::vector<RangePlan>& ranges,
                                std::vector<CarryIn>& carry_in,
                                std::vector<GroupCarry>& full_carries,
                                bool full_enabled,
                                std::vector<std::array<u64,4>>& all_fixes,
                                u64& run_total,
                                u64& fresh_checks, u64& open_checks,
                                RepairLedger* ledger_out = nullptr,
                                RepairLedgerMode ledger_mode = RepairLedgerMode::Off) {
    const u64 K = scans.size();
    LocalWireComposer c(scans, codes, ranges, carry_in, full_carries, full_enabled, ledger_mode);
    for (u64 g = 0; g < K; ++g) {
        bool end_open = false;
        if (g + 1 < K) end_open = scans[g].last_b == scans[g + 1].first_b;
        c.step(g, end_open);
    }
    c.finish();
    if (ledger_mode == RepairLedgerMode::Off) all_fixes = c.all_fixes;
    else all_fixes.clear();
    if (ledger_out) *ledger_out = std::move(c.ledger);
    run_total = c.run_prefix;
    fresh_checks = c.fresh_checks;
    open_checks = c.open_checks;
}

static void log_repair_ledger(const char* where, const RepairLedger& ledger,
                              RepairLedgerMode mode) {
    if (mode == RepairLedgerMode::Off) return;
    u64 max_prefix = 0, prefix_sum = 0;
    for (const auto& p : ledger.prefixes) {
        max_prefix = std::max(max_prefix, p.count);
        prefix_sum += p.count;
    }
    std::fprintf(stderr,
        "REPAIR_LEDGER where=%s mode=%s policy=%s prefix_cap=%llu ranges=%zu repairs=%llu max_local=%llu "
        "max_prefix=%llu prefix_sum=%llu ledger_bytes=%llu local_slice_bytes=%llu "
        "naive_prefix_bytes=%llu digest=%016llx\n",
        where, repair_ledger_mode_name(mode),
        repair_ledger_policy_tag(ledger.policy),
        (unsigned long long)repair_ledger_policy_prefix_cap(ledger.policy),
        ledger.prefixes.size(),
        (unsigned long long)ledger.entries.size(),
        (unsigned long long)ledger.max_local, (unsigned long long)max_prefix,
        (unsigned long long)prefix_sum, (unsigned long long)ledger.ledger_bytes(),
        (unsigned long long)ledger.local_slice_fix_bytes(),
        (unsigned long long)ledger.naive_prefix_fix_bytes(),
        (unsigned long long)ledger.digest);
}

// W50 private fixture: carry-independent local fragment schema against the
// synthetic global oracle (the exact production Blocks/StreamRunIndex
// reference container), all seams and strides 2^4..2^10.
static std::vector<TestRun> cf_make_runs(unsigned style, u64& total_rows) {
    std::vector<TestRun> runs;
    u64 row = 0, seed = style == 0 ? 0x123456789abcdefULL : 0x9e3779b97f4a7c15ULL;
    auto rnd = [&]() { seed ^= seed >> 12; seed ^= seed << 25; seed ^= seed >> 27;
                       return seed * 2685821657736338717ULL; };
    const u64 count = style == 0 ? 2600 : 3300;
    for (u64 i = 0; i < count; ++i) {
        u64 len = 1 + rnd() % (style == 0 ? 23 : 7);
        if (style == 1 && (i == 997 || i == 1024 || i == 2049)) len = 5000 + i;
        if (style == 1 && i == 1500) len = 30000;
        u8 c = u8(1 + rnd() % 9);
        if (!runs.empty() && c == runs.back().c) c = u8(1 + (c % 9));
        TestRun r; r.c = c; r.len = len; r.h = row; r.t = row + len - 1;
        r.row_start = row; row += len; r.row_end = row;
        runs.push_back(r);
    }
    total_rows = row;
    return runs;
}

static LocalWireSummary cf_local_summary(const std::vector<TestRun>& runs, u64 lo, u64 hi,
                                         const rangesummary::CodeMap& cmap) {
    check(lo < hi, "carry-free local summary extent");
    LocalWiresSink sink(cmap);
    u64 rows = 0;
    size_t k = 0;
    while (k < runs.size() && runs[k].row_end <= lo) ++k;
    u64 at = lo;
    while (at < hi) {
        check(k < runs.size(), "carry-free local summary run coverage");
        const u64 end = std::min(hi, runs[k].row_end);
        const unsigned raw = unsigned(runs[k].c) - 1;
        for (u64 r = at; r < end; ++r) {
            sink.put(finiteemit::row(r, test_lcp(r), raw));
            ++rows;
        }
        at = end;
        if (at == runs[k].row_end) ++k;
    }
    sink.finish();
    check(rows == hi - lo && sink.s.rows == hi - lo, "carry-free local summary row count");
    LocalWireSummary s = std::move(sink.s);
    s.mid.first_p = s.first_p; s.mid.first_h = s.first_h; s.mid.first_b = s.first_b;
    s.mid.last_p = s.last_p; s.mid.last_h = s.last_h; s.mid.last_b = s.last_b;
    return s;
}

static carry_free::CFrag cf_encode_range(u64 g, const std::vector<TestRun>& runs,
                                         u64 total_rows, u64 lo, u64 hi,
                                         const CorpusCodes& codes, unsigned sa_stride,
                                         bool has_phase, u64 phase, bool end_open) {
    (void)total_rows;
    carry_free::LocalEncoder enc(g, lo, hi - lo, codes, sa_stride, has_phase, phase, end_open);
    size_t k = 0;
    while (k < runs.size() && runs[k].row_end <= lo) ++k;
    u64 at = lo;
    while (at < hi) {
        check(k < runs.size(), "carry-free encode run coverage");
        const u64 end = std::min(hi, runs[k].row_end);
        const unsigned raw = unsigned(runs[k].c) - 1;
        for (u64 r = at; r < end; ++r)
            enc.put_row(r, test_lcp(r), runs[k].c, raw);
        at = end;
        if (at == runs[k].row_end) ++k;
    }
    return enc.finish();
}

static void carry_free_selftest(const std::string& dir, const CorpusCodes& codes) {
    const std::string cfdir = dir + "/carry-free";
    std::filesystem::create_directories(cfdir);
    rangesummary::CodeMap cmap(dir + "/histogram");
    u64 cases = 0, ranges_ok = 0, open_seams = 0, fresh_seams = 0;
    u64 local_bytes = 0, canonical_bytes = 0, all_tail_bytes = 0;
    u64 total_runs = 0, total_m11 = 0, total_m12 = 0, total_m13 = 0;
    u64 runs64 = 0, m11_64 = 0;
    u64 refusals = 0;
    for (unsigned style = 0; style < 2; ++style) {
        u64 total_rows = 0;
        const std::vector<TestRun> runs = cf_make_runs(style, total_rows);
        const std::vector<u64> bounds = split_boundaries(runs, total_rows, style);
        const u64 K = bounds.size() - 1;
        for (unsigned exp = 4; exp <= 10; ++exp) {
            const u64 stride = 1ull << exp;
            std::vector<RangePlan> ranges(static_cast<size_t>(K));
            for (u64 g = 0; g < K; ++g) {
                ranges[size_t(g)].row_base = bounds[size_t(g)];
                ranges[size_t(g)].row_end = bounds[size_t(g + 1)];
                ranges[size_t(g)].rows = bounds[size_t(g + 1)] - bounds[size_t(g)];
            }
            std::vector<Frag> oracle;
            std::vector<LocalWireSummary> scans(static_cast<size_t>(K));
            for (u64 g = 0; g < K; ++g) {
                oracle.push_back(encode_run_range(g, runs, total_rows, bounds[size_t(g)],
                                                  bounds[size_t(g + 1)], codes, exp));
                scans[size_t(g)] = cf_local_summary(runs, bounds[size_t(g)],
                                                    bounds[size_t(g + 1)], cmap);
            }
            std::vector<CarryIn> carry_in;
            std::vector<GroupCarry> full_carries;
            std::vector<std::array<u64,4>> all_fixes;
            u64 run_total = 0, fresh_checks = 0, open_checks = 0;
            compose_local_wires(scans, cmap, ranges, carry_in, full_carries, false,
                                all_fixes, run_total, fresh_checks, open_checks);
            std::vector<carry_free::CFrag> local;
            local.reserve(size_t(K));
            for (u64 g = 0; g < K; ++g) {
                const u64 phase = carry_in[size_t(g)].run_base % stride;
                local.push_back(cf_encode_range(g, runs, total_rows, bounds[size_t(g)],
                                                bounds[size_t(g + 1)], codes, exp, true,
                                                phase, ranges[size_t(g)].end_open));
            }
            carry_free::ResolveStats st;
            const std::vector<Frag> resolved =
                carry_free::resolve(local, codes, exp, total_rows, &carry_in, &st);
            check(resolved.size() == size_t(K), "carry-free resolved range count");
            for (u64 g = 0; g < K; ++g) {
                const std::string po = cfdir + "/oracle." + num(style) + "." + num(exp) + "." + num(g);
                const std::string pr = cfdir + "/resolved." + num(style) + "." + num(exp) + "." + num(g);
                oracle[size_t(g)].write(po);
                resolved[size_t(g)].write(pr);
                check(same_file(po, pr), "carry-free resolved fragment differs from oracle at style=" +
                      num(style) + " exp=" + num(exp) + " range=" + num(g));
                ::unlink(po.c_str()); ::unlink(pr.c_str());
                ++ranges_ok;
            }
            // Section assembly oracle: resolved fragments assemble to the
            // canonical reference container members.
            const std::string rdir = cfdir + "/case." + num(style) + "." + num(exp);
            std::filesystem::create_directories(rdir);
            const std::string ref = rdir + "/reference.sxi";
            const std::string got = rdir + "/carry-free.sxi";
            write_reference_container(ref, codes, exp, total_rows, runs);
            write_section_container(got, codes, exp, total_rows,
                                    assemble_sections(resolved, total_rows, exp));
            check(same_file(ref, got), "carry-free section container differs at style=" +
                  num(style) + " exp=" + num(exp));
            for (const auto& r : ranges) {
                if (r.end_open) ++open_seams; else ++fresh_seams;
            }
            local_bytes += st.local_bytes; canonical_bytes += st.canonical_bytes;
            all_tail_bytes += st.all_tail_bytes; total_runs += st.runs;
            total_m11 += st.m11; total_m12 += st.m12; total_m13 += st.m13;
            if (exp == 6) { runs64 += st.runs; m11_64 += st.m11; }
            ++cases;
        }
    }

    // Named refusal fixtures on the first style / stride 16 geometry.
    {
        u64 total_rows = 0;
        const std::vector<TestRun> runs = cf_make_runs(0, total_rows);
        const std::vector<u64> bounds = split_boundaries(runs, total_rows, 0);
        const u64 K = bounds.size() - 1;
        const unsigned exp = 4;
        const u64 stride = 1ull << exp;
        std::vector<RangePlan> ranges(static_cast<size_t>(K));
        for (u64 g = 0; g < K; ++g) {
            ranges[size_t(g)].row_base = bounds[size_t(g)];
            ranges[size_t(g)].row_end = bounds[size_t(g + 1)];
            ranges[size_t(g)].rows = bounds[size_t(g + 1)] - bounds[size_t(g)];
        }
        std::vector<LocalWireSummary> scans(static_cast<size_t>(K));
        for (u64 g = 0; g < K; ++g)
            scans[size_t(g)] = cf_local_summary(runs, bounds[size_t(g)], bounds[size_t(g + 1)], cmap);
        std::vector<CarryIn> carry_in;
        std::vector<GroupCarry> full_carries;
        std::vector<std::array<u64,4>> all_fixes;
        u64 run_total = 0, fresh_checks = 0, open_checks = 0;
        compose_local_wires(scans, cmap, ranges, carry_in, full_carries, false,
                            all_fixes, run_total, fresh_checks, open_checks);
        std::vector<carry_free::CFrag> local;
        for (u64 g = 0; g < K; ++g)
            local.push_back(cf_encode_range(g, runs, total_rows, bounds[size_t(g)],
                                            bounds[size_t(g + 1)], codes, exp, true,
                                            carry_in[size_t(g)].run_base % stride,
                                            ranges[size_t(g)].end_open));
        const auto good = local;
        auto expect_refuse = [&](const std::string& what, const std::vector<carry_free::CFrag>& v) {
            bool threw = false;
            try { carry_free::resolve(v, codes, exp, total_rows, &carry_in, nullptr); }
            catch (const std::exception&) { threw = true; }
            check(threw, "carry-free resolver accepted malformed fixture: " + what);
            ++refusals;
        };
        expect_refuse("phase missing", [&] {
            auto v = good; v[0].h.has_phase = 0; return v;
        }());
        expect_refuse("phase mismatch", [&] {
            auto v = good; v[0].h.phase = (v[0].h.phase + 1) % stride; return v;
        }());
        expect_refuse("m11 count", [&] {
            auto v = good;
            for (auto& f : v) if (!f.m11.empty()) { f.m11.pop_back(); break; }
            return v;
        }());
        expect_refuse("seam byte", [&] {
            auto v = good;
            for (size_t g = 0; g + 1 < v.size(); ++g) {
                if (v[g].h.last_byte == v[g + 1].h.first_byte) {
                    v[g + 1].h.first_byte = (v[g + 1].h.first_byte + 1) % 256;
                    break;
                }
            }
            return v;
        }());
        expect_refuse("local run count", [&] {
            auto v = good; v[0].h.local_runs += 1; return v;
        }());
        expect_refuse("local block run count", [&] {
            auto v = good;
            for (auto& f : v) if (!f.blocks.empty()) { f.blocks[0].d.run_count += 1; break; }
            return v;
        }());
        expect_refuse("open run length", [&] {
            auto v = good;
            for (size_t g = 0; g < v.size(); ++g) if (ranges[g].end_open) {
                v[g].h.last_run_len += 1; break;
            }
            return v;
        }());
    }
    const u64 extra = local_bytes >= canonical_bytes
        ? local_bytes - canonical_bytes : canonical_bytes - local_bytes;
    std::fprintf(stderr,
        "CARRY_FREE_SELFTEST_PASS styles=2 strides=4..10 cases=%llu ranges=%llu "
        "open_seams=%llu fresh_seams=%llu refusals=%llu byte_identity=1 section_identity=1\n",
        (unsigned long long)cases, (unsigned long long)ranges_ok,
        (unsigned long long)open_seams, (unsigned long long)fresh_seams,
        (unsigned long long)refusals);
    std::fprintf(stderr,
        "CARRY_FREE_BOUND local_bytes=%llu canonical_bytes=%llu extra_abs_bytes=%llu "
        "all_tail_candidate_bytes=%llu runs=%llu m11=%llu m12=%llu m13=%llu "
        "local_header_bytes=%zu canonical_header_bytes=%zu\n",
        (unsigned long long)local_bytes, (unsigned long long)canonical_bytes,
        (unsigned long long)extra, (unsigned long long)all_tail_bytes,
        (unsigned long long)total_runs, (unsigned long long)total_m11,
        (unsigned long long)total_m12, (unsigned long long)total_m13,
        sizeof(carry_free::CFHeaderDisk), sizeof(FragHeader));
    std::fprintf(stderr,
        "CARRY_FREE_OBSTRUCTION m11_phase_missing_refused=1 stride_exp=6 "
        "runs=%llu m11_samples=%llu all_tail_bytes=%llu m11_bytes=%llu ratio=%llu\n",
        (unsigned long long)runs64, (unsigned long long)m11_64,
        (unsigned long long)(8 * runs64), (unsigned long long)(8 * m11_64),
        (unsigned long long)(m11_64 ? (runs64 / m11_64) : 0));
}

static void save_local_wires(const std::string& path, const LocalWireSummary& s) {
    std::vector<u8> out;
    auto put = [&](const auto& v) {
        const u8* p = reinterpret_cast<const u8*>(&v);
        out.insert(out.end(), p, p + sizeof(v));
    };
    const char magic[8] = {'X','S','L','W','I','R','E','1'};
    out.insert(out.end(), magic, magic + 8);
    put(s.rows); put(s.local_runs); put(s.first_p); put(s.first_h); put(s.first_b);
    put(s.last_p); put(s.last_h); put(s.last_b); put(s.first); put(s.last);
    put(s.count); put(s.bytes);
    put(s.mid.runs); put(s.mid.min_clamp); put(s.mid.max_raise); put(s.mid.cold);
    put(s.mid.count); put(s.mid.bytes);
    for (unsigned c = 0; c < 256; ++c) {
        const u64 hn = s.mid.head[c].size(), tn = s.mid.tail[c].size();
        put(hn); put(tn);
        if (hn) out.insert(out.end(), reinterpret_cast<const u8*>(s.mid.head[c].data()),
                           reinterpret_cast<const u8*>(s.mid.head[c].data()) + hn * sizeof(u64));
        if (tn) out.insert(out.end(), reinterpret_cast<const u8*>(s.mid.tail[c].data()),
                           reinterpret_cast<const u8*>(s.mid.tail[c].data()) + tn * sizeof(u64));
    }
    write_file(path, out.data(), out.size());
}

struct OpenHints {
    bool start_open = false;
    rangesummary::RunFields start{};
    bool leave_open = false;
};

// Range-local Wires scanner with an open run on either boundary.  It mirrors
// production ScanSink's state transition, but can merge the first local run
// with an incoming open prefix and can leave the last local run unadvanced.
struct OpenScanSink {
    pfprows::funnel::DirectGroupScan out;
    rangesummary::SweepTracker sweep;
    rangesummary::RunFields cur{};
    const rangesummary::CodeMap& codes;
    u64 first_run;
    bool open = false, first_to_close = true, have_open = false;
    rangesummary::RunFields open_run{};
    OpenHints hints;
    u64 rows = 0;
    OpenScanSink(const rangesummary::CodeMap& c, u64 fr, const OpenHints& h)
        : sweep(c.n), codes(c), first_run(fr), hints(h) {}
    void close_run() {
        rangesummary::RunFields f = cur;
        if (first_to_close && hints.start_open) {
            check(f.code == hints.start.code, "open run code changes at range start");
            f.len = hints.start.len + cur.len;
            f.h = hints.start.h;
            f.t = cur.t;
            f.top = hints.start.top;
            f.interior = std::min(hints.start.interior, cur.interior);
        }
        first_to_close = false;
        if (!out.have_run) { out.first_run = f; out.have_run = true; }
        else {
            out.min_clamp = std::min(out.min_clamp,
                int64_t(std::min<u64>(sweep.s.previous_interior, f.top)));
            out.max_raise[sweep.s.p] = std::max(out.max_raise[sweep.s.p], int64_t(f.top));
            out.max_raise[f.code] = std::max(out.max_raise[f.code], int64_t(f.top));
        }
        sweep.advance(uint8_t(f.code), f.h, f.t, f.top, f.interior);
        auto& t = out.tail[f.code];
        auto& h = out.head[f.code];
        const u64 run_index = first_run + out.runs;
        if (h.size() < rangesummary::RUN_DIR_OCC) h.push_back(run_index);
        if (t.size() < rangesummary::RUN_DIR_OCC) t.push_back(run_index);
        else t[out.count[f.code] % rangesummary::RUN_DIR_OCC] = run_index;
        ++out.count[f.code]; out.bytes[f.code] += f.len;
        ++out.runs; out.last_run = f;
    }
    void put(const finiteemit::Row& r) {
        const unsigned b = unsigned(r.tag & 511);
        const u64 p = u64(r.p) | (u64((r.tag >> 9) & 2047) << 32);
        const u64 h = u64(r.h) | (u64((r.tag >> 20) & 2047) << 32);
        if (!rows) { out.first_p = p; out.first_h = h; out.first_b = b; }
        out.last_p = p; out.last_h = h; out.last_b = b;
        const unsigned code = codes.code(b);
        if (open && cur.code == code) {
            ++cur.len; cur.t = p; cur.interior = std::min(cur.interior, h);
        } else {
            if (open) close_run();
            cur = rangesummary::RunFields{code, 1, p, p, h, rangesummary::INF64};
            open = true;
        }
        ++rows;
    }
    void finish() {
        if (open) {
            if (hints.leave_open) {
                open_run = cur;
                if (first_to_close && hints.start_open) {
                    open_run.len = hints.start.len + cur.len;
                    open_run.h = hints.start.h;
                    open_run.t = cur.t;
                    open_run.top = hints.start.top;
                    open_run.interior = std::min(hints.start.interior, cur.interior);
                }
                have_open = true;
                open = false;
            } else close_run();
        }
        out.cold = sweep.s;
        check(out.have_run || have_open, "empty component scan");
    }
};
struct OpenCollector {
    OpenScanSink& scan;
    u64 rows = 0;
    void put(const finiteemit::Row& r, const u8*, u64) { scan.put(r); ++rows; }
    void put(const finiteemit::Row& r) { put(r, nullptr, 0); }
};

static double now_s();

struct WireScanResult {
    pfprows::funnel::DirectGroupScan sc;
    rangesummary::RunFields open_run{};
    bool have_open = false;
    u64 rows = 0, jobs = 0, rows_expanded = 0;
};

static WireScanResult scan_wire_engine(rn::Engine& e,
                                       const rangesummary::CodeMap& codes,
                                       const RangePlan& rp,
                                       const OpenHints& hints) {
    OpenScanSink scan(codes, 0, hints);
    OpenCollector collector{scan};
    u64 jobs = 0, rows = 0;
    scan_range_rows(e, rp, rp.prev_in, collector, jobs, rows);
    scan.finish();
    WireScanResult r;
    r.sc = std::move(scan.out); r.open_run = scan.open_run; r.have_open = scan.have_open;
    r.rows = scan.rows; r.jobs = jobs; r.rows_expanded = rows;
    check(r.rows == rp.rows, "wire scan row count");
    return r;
}

static std::vector<WireScanResult> scan_wires_parallel(
        rn::Engine& base, const rangesummary::CodeMap& codes,
        const std::vector<RangePlan>& ranges, int lanes, u64 workers, u64 grant,
        double& prep_s) {
    std::vector<WireScanResult> out(ranges.size());
    std::atomic<u64> next{0};
    std::vector<double> prep(lanes, 0.0);
    std::vector<std::thread> pool;
    for (int t = 0; t < lanes; ++t) {
        pool.emplace_back([&, t] {
            const double p0 = now_s();
            rn::LaneEngine le(*base.ix, *base.view, workers, grant,
                              base.plan_slots, base.posting_ram);
            prep[t] = now_s() - p0;
            for (;;) {
                const u64 g = next.fetch_add(1, std::memory_order_relaxed);
                if (g >= ranges.size()) break;
                OpenHints hints; // every parallel range is fresh at both ends
                OpenScanSink scan(codes, 0, hints);
                OpenCollector collector{scan};
                u64 jobs = 0, rows = 0;
                scan_range_rows_lane(le, base.n, *base.view, ranges[g], ranges[g].prev_in,
                                     collector, jobs, rows);
                scan.finish();
                WireScanResult r;
                r.sc = std::move(scan.out); r.open_run = scan.open_run;
                r.have_open = scan.have_open; r.rows = scan.rows;
                r.jobs = jobs; r.rows_expanded = rows;
                check(r.rows == ranges[g].rows, "parallel wire scan row count");
                out[g] = std::move(r);
            }
        });
    }
    for (auto& t : pool) t.join();
    prep_s = 0; for (double v : prep) prep_s = std::max(prep_s, v);
    return out;
}

static GroupCarry open_full_carry(const pfprows::funnel::DirectScanCarry& state,
                                  const CarryIn& nx, u64 n,
                                  const std::vector<std::array<u64,4>>& fixes) {
    GroupCarry g;
    g.n = n; g.row_base = 0; // caller fills row_base
    g.run_base = nx.run_base; g.prev = nx.prev;
    g.open = nx.open; g.c = nx.c; g.len = nx.len; g.h = nx.h; g.t = nx.t;
    g.top = nx.top; g.interior = nx.interior; g.boundary_fresh = false;
    g.first = state.first; g.m = state.m; g.p = state.p;
    g.p_sa_last = state.p_sa_last; g.previous_interior = state.previous_interior;
    for (unsigned c = 0; c < 256; ++c) {
        g.rr_len[c] = state.rr_len[c]; g.rr_pos[c] = state.rr_pos[c];
        g.rr_act[c] = state.rr_act[c];
    }
    g.idx_row = nx.idx_row;
    for (unsigned c = 0; c < 256; ++c) {
        g.occ[c] = nx.occ[c]; g.cum[c] = nx.cum[c];
        g.lastSample[c] = nx.lastSample[c]; g.lastSampleOcc[c] = nx.lastSampleOcc[c];
        g.sample_group[c] = state.sample_group[c];
    }
    g.fixes = fixes;
    return g;
}

struct ChildProc {
    pid_t pid = -1;
    int in = -1;
    int out = -1;
    std::string name;
};

static ChildProc spawn_piped(const std::vector<std::string>& args,
                             const std::vector<std::pair<std::string,std::string>>& envs,
                             const std::vector<std::string>& unset_envs,
                             const std::string& stdout_path,
                             const std::string& stderr_path,
                             bool stdout_pipe = false,
                             int extra_fd = -1) {
    check(!args.empty(), "empty child command");
    int p[2];
    check(::pipe2(p, O_CLOEXEC) == 0, "pipe: " + std::string(std::strerror(errno)));
    int op[2] = {-1, -1};
    if (stdout_pipe) check(::pipe2(op, O_CLOEXEC) == 0,
                           "stdout pipe: " + std::string(std::strerror(errno)));
    int outfd = -1, errfd = -1;
    if (!stdout_pipe)
        outfd = ::open(stdout_path.c_str(), O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC, 0600);
    errfd = ::open(stderr_path.c_str(), O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC, 0600);
    check(errfd >= 0 && (stdout_pipe || outfd >= 0), "child log files");
    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    posix_spawn_file_actions_adddup2(&fa, p[0], STDIN_FILENO);
    posix_spawn_file_actions_addclose(&fa, p[0]);
    posix_spawn_file_actions_addclose(&fa, p[1]);
    if (stdout_pipe) {
        posix_spawn_file_actions_adddup2(&fa, op[1], STDOUT_FILENO);
        posix_spawn_file_actions_addclose(&fa, op[0]);
        posix_spawn_file_actions_addclose(&fa, op[1]);
    } else {
        posix_spawn_file_actions_adddup2(&fa, outfd, STDOUT_FILENO);
    }
    posix_spawn_file_actions_adddup2(&fa, errfd, STDERR_FILENO);
    if (outfd >= 0) posix_spawn_file_actions_addclose(&fa, outfd);
    if (errfd >= 0) posix_spawn_file_actions_addclose(&fa, errfd);
    if (extra_fd >= 0) {
        posix_spawn_file_actions_adddup2(&fa, extra_fd, 3);
        if (extra_fd != 3) posix_spawn_file_actions_addclose(&fa, extra_fd);
    }
    std::vector<std::string> env;
    for (char** e = environ; e && *e; ++e) env.emplace_back(*e);
    auto set_env = [&](const std::string& k, const std::string& v) {
        const std::string prefix = k + "=";
        for (auto& x : env) if (x.rfind(prefix, 0) == 0) { x = prefix + v; return; }
        env.push_back(prefix + v);
    };
    for (const auto& kv : envs) set_env(kv.first, kv.second);
    for (const auto& k : unset_envs) {
        const std::string prefix = k + "=";
        env.erase(std::remove_if(env.begin(), env.end(),
                  [&](const std::string& x) { return x.rfind(prefix, 0) == 0; }), env.end());
    }
    std::vector<char*> argv, envp;
    for (const auto& a : args) argv.push_back(const_cast<char*>(a.c_str()));
    argv.push_back(nullptr);
    for (auto& e : env) envp.push_back(e.data());
    envp.push_back(nullptr);
    pid_t pid = -1;
    const int rc = ::posix_spawn(&pid, argv[0], &fa, nullptr, argv.data(), envp.data());
    posix_spawn_file_actions_destroy(&fa);
    if (outfd >= 0) ::close(outfd);
    if (errfd >= 0) ::close(errfd);
    ::close(p[0]);
    if (stdout_pipe) ::close(op[1]);
    check(rc == 0, "posix_spawn " + args[0] + ": " + std::strerror(rc));
    ChildProc c; c.pid = pid; c.in = p[1]; c.out = stdout_pipe ? op[0] : -1; c.name = args[0];
    return c;
}

// W89: bounded pipe capacity for the two row-consumer children.  The default
// 64 KiB pipe makes the parent's 1 MiB tee flush and the child's 384 KiB read
// alternate in small copies; 512 KiB lets one child read chunk sit in flight
// while the coordinator encodes the next packet.  Bounded kernel memory is
// 2 * 512 KiB * active ranges (32 ranges -> 32 MiB).  Failures leave the
// kernel default; no artifact or contract changes.
static void grow_row_pipe(int fd) {
    if (fd >= 0) (void)::fcntl(fd, F_SETPIPE_SZ, 512 << 10);
}
static void wait_child(ChildProc& c) {
    if (c.in >= 0) { ::close(c.in); c.in = -1; }
    int status = 0;
    while (::waitpid(c.pid, &status, 0) < 0 && errno == EINTR) {}
    check(WIFEXITED(status) && WEXITSTATUS(status) == 0,
          c.name + " exited with status " + num(WIFEXITED(status) ? WEXITSTATUS(status) : -1));
    c.pid = -1;
}

#ifdef ONE_EXPANSION_PROTOTYPE
// Bounded private result channel: read the chi-only child's fixed-size capsule
// while the parent is still streaming rows, so a full pipe can never deadlock.
struct CapsulePipeReader {
    int fd = -1;
    std::thread th;
    std::vector<u8> bytes;
    std::exception_ptr err;
    explicit CapsulePipeReader(int f) : fd(f) {
        if (fd >= 0)
            th = std::thread([this] {
                try {
                    std::vector<u8> buf(1 << 14);
                    for (;;) {
                        ssize_t z = ::read(fd, buf.data(), buf.size());
                        if (z > 0) { bytes.insert(bytes.end(), buf.data(), buf.data() + z); continue; }
                        if (z < 0 && errno == EINTR) continue;
                        check(z == 0, std::string("read one-expansion capsule: ") + std::strerror(errno));
                        break;
                    }
                } catch (...) { err = std::current_exception(); }
            });
    }
    ~CapsulePipeReader() {
        if (th.joinable()) th.join();
        if (fd >= 0) { ::close(fd); fd = -1; }
    }
    std::vector<u8> take() {
        if (th.joinable()) th.join();
        if (fd >= 0) { ::close(fd); fd = -1; }
        if (err) { std::exception_ptr e = err; err = nullptr; std::rethrow_exception(e); }
        return std::move(bytes);
    }
};

static chi_transducer::State state_from_group_carry(const GroupCarry& g) {
    chi_transducer::State s;
    for (unsigned cc = 0; cc < 256; ++cc) {
        s.rr_len[cc] = g.rr_len[cc];
        s.rr_pos[cc] = g.rr_pos[cc];
        s.rr_act[cc] = g.rr_act[cc] ? 1 : 0;
    }
    s.m = g.m;
    s.p = g.p;
    s.p_sa_last = g.p_sa_last;
    s.previous_interior = g.previous_interior;
    s.first = g.first ? 1 : 0;
    return s;
}

static bool carry_matches_state(const GroupCarry& g, const chi_transducer::State& s) {
    if (g.first != (s.first != 0) || g.m != s.m || g.p != s.p ||
        g.p_sa_last != s.p_sa_last || g.previous_interior != s.previous_interior)
        return false;
    for (unsigned cc = 0; cc < 256; ++cc) {
        if (g.rr_len[cc] != s.rr_len[cc] || g.rr_pos[cc] != s.rr_pos[cc] ||
            (g.rr_act[cc] != 0) != (s.rr_act[cc] != 0))
            return false;
    }
    return true;
}

// Delayed chi resolution (W7 Phase B/C): the child streamed ordinary first-touch
// witnesses into the sparse fragment and returned only the bounded summary.
// Resolve against the exact incoming carry, append the deferred witnesses
// without O_TRUNC reopening, and apply the finish clamp only at corpus end.
static void resolve_one_expansion_writer(const std::string& chi_path,
                                         const std::string& writer_carry_path,
                                         const std::vector<u8>& capsule_bytes,
                                         u64 range_id, u64 range_from, u64 range_to,
                                         u64 corpus_n, const GroupCarry& incoming) {
    const one_expansion::Capsule cap = one_expansion::parse_capsule(capsule_bytes);
    one_expansion::check_capsule_identity(cap, range_id, range_from, range_to, corpus_n);
    chi_transducer::Transducer tr(corpus_n, true);
    const chi_transducer::State incoming_state = state_from_group_carry(incoming);
    chi_transducer::Result res = tr.resolve(cap.summary, incoming_state);
    check(chi_transducer::same_state(res.out, cap.ref_state),
          "one-expansion resolved state differs from child reference sweep");
    check(cap.header.ordinary + res.deferred.size() == cap.header.ref_chi,
          "one-expansion witness count differs from child reference sweep");
    chi_transducer::State post = res.out;
    std::vector<uint64_t> tail = res.deferred;
    u64 finish_extra = 0;
    if (range_to == corpus_n) {
        auto extra = chi_transducer::finish_clamp(post, corpus_n, true);
        finish_extra = extra.size();
        tail.insert(tail.end(), extra.begin(), extra.end());
    }
    u64 after = 0;
#ifdef PFP_COMPRESSED_CHI_CHUNKS
    const bool chunk_path = chi_chunks::runtime_enabled();
    bool chunk_adopted = false;
    u64 chunk_raw = 0, chunk_unique = 0, chunk_chunks = 0;
#else
    const bool chunk_path = false;
#endif
    if (chunk_path) {
#ifdef PFP_COMPRESSED_CHI_CHUNKS
        ::unlink((chi_path + ".merge-tmp").c_str());
        {
            chi_chunks::Reader phase1(chi_path);
            const auto& pm = phase1.meta();
            check(pm.corpus_n == corpus_n,
                  "one-expansion chunk phase-1 corpus extent differs");
            check(pm.raw_count == cap.header.ordinary,
                  "one-expansion chunk phase-1 raw count differs from capsule ordinary count");
        }
        const chi_chunks::WriterConfig wcfg = chi_chunks::writer_config_from_env();
        const chi_chunks::MergeResult mr =
            chi_chunks::merge_sealed_chunk_atomic(chi_path, corpus_n, tail, wcfg);
        after = mr.bytes;
        chunk_raw = mr.raw_count; chunk_unique = mr.unique_count;
        chunk_chunks = mr.chunk_count; chunk_adopted = mr.adopted_existing;
        check(mr.raw_count == cap.header.ordinary + tail.size(),
              "one-expansion chunk merged raw count mismatch");
        check(after == std::filesystem::file_size(chi_path),
              "one-expansion chunk merged file size mismatch");
#endif
    } else {
        const u64 before = std::filesystem::file_size(chi_path);
        check(before == cap.header.ordinary * 8,
              "one-expansion ordinary chi fragment length differs from capsule count");
        const u64 appended = one_expansion::append_u64s(chi_path, tail);
        after = std::filesystem::file_size(chi_path);
        check(after == before + appended && after == (cap.header.ordinary + tail.size()) * 8,
              "one-expansion deferred append length mismatch");
    }
    GroupCarry wc = GroupCarry::load(writer_carry_path);
    check(wc.n == corpus_n,
          "one-expansion writer carry corpus extent differs");
    check(wc.ledger_compact,
          "one-expansion writer carry format is not compact repair-ledger ROWLEDG1");
    check(carry_matches_state(wc, post),
          "one-expansion writer carry state differs from resolved state");
    std::fprintf(stderr,
        "ONE_EXPANSION_WRITER range_id=%llu from=%llu to=%llu events=%llu ordinary=%llu "
        "deferred=%zu finish=%llu ref_chi=%llu total=%llu state_ok=1 carry_ok=1 chi_bytes=%llu\n",
        (unsigned long long)range_id, (unsigned long long)range_from,
        (unsigned long long)range_to, (unsigned long long)cap.header.events,
        (unsigned long long)cap.header.ordinary, res.deferred.size(),
        (unsigned long long)finish_extra, (unsigned long long)cap.header.ref_chi,
        (unsigned long long)(cap.header.ordinary + res.deferred.size() + finish_extra),
        (unsigned long long)after);
#ifdef PFP_COMPRESSED_CHI_CHUNKS
    if (chunk_path) {
        std::fprintf(stderr,
            "ONE_EXPANSION_CHUNK_MERGE range_id=%llu ordinary=%llu deferred=%zu finish=%llu "
            "raw=%llu unique=%llu chunks=%llu adopted=%d chi_bytes=%llu\n",
            (unsigned long long)range_id, (unsigned long long)cap.header.ordinary,
            res.deferred.size(), (unsigned long long)finish_extra,
            (unsigned long long)chunk_raw, (unsigned long long)chunk_unique,
            (unsigned long long)chunk_chunks, int(chunk_adopted),
            (unsigned long long)after);
    }
#endif
}
#endif

// The private range-tail contract (`xsa-range-tail-v2`) suppresses the context
// worker's 12-bytes/row echo: the range helper discards it, so the child writes
// only its magic-tagged m20 partial and document-map identity.
static void pump_context_tail(int fd, const std::string& tail_path,
                              std::exception_ptr& error) {
    try {
        int out = ::open(tail_path.c_str(), O_WRONLY|O_CREAT|O_TRUNC|O_CLOEXEC, 0600);
        check(out >= 0, "create context tail " + tail_path);
        std::vector<u8> buf(1 << 20);
        for (;;) {
            ssize_t z = ::read(fd, buf.data(), buf.size());
            if (z > 0) { write_all_fd(out, buf.data(), size_t(z), "context tail"); continue; }
            if (z < 0 && errno == EINTR) continue;
            check(z == 0, "read context tail: " + std::string(std::strerror(errno)));
            break;
        }
        check(::close(out) == 0, "close context tail");
        ::close(fd);
    } catch (const std::exception& e) {
        std::fprintf(stderr, "TAIL_PUMP_ERROR %s\n", e.what());
        error = std::current_exception();
    } catch (...) {
        std::fprintf(stderr, "TAIL_PUMP_ERROR unknown\n");
        error = std::current_exception();
    }
}

static void run_child(const std::vector<std::string>& args,
                      const std::vector<std::pair<std::string,std::string>>& envs,
                      const std::vector<std::string>& unset_envs,
                      const std::string& stdout_path,
                      const std::string& stderr_path) {
    ChildProc c = spawn_piped(args, envs, unset_envs, stdout_path, stderr_path, false);
    if (c.in >= 0) { ::close(c.in); c.in = -1; }
    wait_child(c);
}

struct FullConfig {
    bool enabled = false;
    bool fused = false;
    int continuation_boundary = -1;
    int internal_boundary = -1;
    std::string map, xsa_finish, xsa;
};
struct FullRangeArtifacts {
    std::string dir, chi, tail, writer_stdout, writer_stderr, context_stderr;
    u64 chi_bytes = 0, tail_bytes = 0;
    // Retained as an explicit zero: the range-native writer child is chi-only
    // and produces no local m1/m11/m12/m13 group container.
    u64 group_bytes = 0;
};

// Child carry-in/writer-carry are transient scratch only: the one persistent
// per-band carry is carries/carry.<g> (the compact per-band state), and the
// append-only repair ledger is the in-memory RepairLedger.  These paths are
// unlinked as soon as the chi-only writer has consumed/produced them.
struct ChildCarryFiles {
    std::string in_path, out_path;
    ChildCarryFiles() = default;
    ChildCarryFiles(const ChildCarryFiles&) = delete;
    ChildCarryFiles& operator=(const ChildCarryFiles&) = delete;
    ~ChildCarryFiles() { cleanup(); }
    void cleanup() {
        if (!in_path.empty()) { ::unlink(in_path.c_str()); in_path.clear(); }
        if (!out_path.empty()) { ::unlink(out_path.c_str()); out_path.clear(); }
    }
};
static std::string child_carry_in_path(const std::string& dir) {
    return dir + "/scratch/carry-in.tmp";
}
static std::string child_writer_carry_path(const std::string& dir) {
    return dir + "/scratch/writer-carry.tmp";
}

struct IntegrationStats {
    u64 jobs = 0, ranges = 0, edge_jobs = 0, edge_rows = 0;
    u64 wires_jobs = 0, wires_rows = 0, fragment_jobs = 0, fragment_rows = 0;
    u64 fragment_bytes = 0, wire_bytes = 0, carry_bytes = 0, plan_bytes = 0;
    u64 job_dir_bytes = 0, route_builds = 1;
    u64 chi_bytes = 0, tail_bytes = 0, group_bytes = 0, lanes = 1, row_expansions = 2;
    double route_s = 0, boundary_s = 0, wires_s = 0, wires_scan_s = 0, lane_prepare_s = 0;
    double prefix_s = 0, fragment_s = 0, assemble_s = 0, fold_s = 0, full_s = 0;
    u64 concat_blocks = 0, concat_max_queue = 0;
    u64 slice_desc = 0, slice_marks = 0, slice_emit = 0, slice_successor_probes = 0;
    u64 slice_run_probes = 0, slice_run_ranks = 0, slice_seed_rows = 0, slice_seed_desc = 0;
    u64 slice_index_builds = 0, slice_index_rows = 0, slice_index_marks = 0, slice_index_bytes = 0;
    int concat_lanes = 1;
    double concat_encode_s = 0, concat_wait_s = 0;
    double concat_ingest_s = 0, concat_drain_s = 0, concat_finalize_s = 0, concat_sample_s = 0;
    double route_view_s = 0, route_census_s = 0, route_plan_s = 0, route_encode_s = 0;
    double route_fsync_s = 0, route_other_s = 0, route_cpu_s = 0;
    double wires_lane_cpu_s = 0, replay_lane_cpu_s = 0;
    double section_compare_s = 0, full_compare_s = 0;
};

static double now_s() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}
static long maxrss_kib() {
    rusage ru{}; getrusage(RUSAGE_SELF, &ru); return ru.ru_maxrss;
}
static double cpu_s() { return double(std::clock()) / CLOCKS_PER_SEC; }
static double thread_cpu_s() {
    timespec t{};
    if (::clock_gettime(CLOCK_THREAD_CPUTIME_ID, &t) != 0) return 0;
    return double(t.tv_sec) + double(t.tv_nsec) * 1e-9;
}
static double process_cpu_s() {
    timespec t{};
    if (::clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &t) != 0) return 0;
    return double(t.tv_sec) + double(t.tv_nsec) * 1e-9;
}
static double children_cpu_s() {
    rusage ru{};
    if (getrusage(RUSAGE_CHILDREN, &ru) != 0) return 0;
    return double(ru.ru_utime.tv_sec) + double(ru.ru_utime.tv_usec) * 1e-6 +
           double(ru.ru_stime.tv_sec) + double(ru.ru_stime.tv_usec) * 1e-6;
}

static void write_bands_manifest(const std::string& path, u64 n,
                                 const std::vector<RangePlan>& ranges) {
    std::string s = "{\"rows\":" + num(n) + ",\"groups\":[";
    for (size_t g = 0; g < ranges.size(); ++g) {
        const auto& r = ranges[g];
        if (g) s += ',';
        s += "{\"first_row\":" + num(r.row_base) + ",\"rows\":" + num(r.rows) +
             ",\"first_run\":" + num(r.first_run) + ",\"runs\":" + num(r.runs) +
             ",\"intended_row\":" + num(r.row_base) +
             ",\"first_byte\":" + num(r.first_byte) + ",\"fresh\":" +
             (r.start_open ? "false" : "true") + "}";
    }
    s += "]}\n";
    write_file(path, s.data(), s.size());
}

struct EmitRangeResult {
    Frag frag;
    FullRangeArtifacts artifact;
    SliceWork slice;
    u64 jobs = 0, rows = 0, fragment_bytes = 0;
    u64 chi_bytes = 0, tail_bytes = 0, group_bytes = 0;
    double wall = 0;
};

static bool row_sideband_enabled() {
    const char* s = std::getenv("BOUNDARY_M20_SIDEBAND");
    return s && std::string(s) == "1";
}
static void write_range_sideband_header(int fd, const finiteemit::Span& prev_in,
                                        u64 row_base, const uint8_t* text, u64 n) {
    u8 h[32]{};
    std::memcpy(h, "XSBAND01", 8);
    if (row_base && prev_in.p < n) {
        const u64 m = std::min<u64>(n - prev_in.p, 9);
        check(m <= 9, "sideband header extent");
        h[8] = u8(m);
        std::memcpy(h + 9, text + prev_in.p, m);
    }
    write_all_fd(fd, h, sizeof(h), "sideband header");
}

template<class E>
static EmitRangeResult emit_range_one(E& eng, rn::Engine* base,
                                      const rangesummary::CodeMap& codes,
                                      const CorpusCodes& ccodes,
                                      unsigned sa_stride, u64 range_id,
                                      const std::string& raw,
                                      const std::string& hist,
                                      const RangePlan& rp,
                                      const CarryIn& in,
                                      const FullConfig& full,
                                      const std::string& outdir,
                                      const GroupCarry& full_carry,
                                      u64 corpus_n,
                                      const std::vector<u64>* retained_offsets = nullptr,
                                      const RepairLedger* ledger = nullptr,
                                      RepairLedgerMode ledger_mode = RepairLedgerMode::Off
#ifdef ONE_EXPANSION_PROTOTYPE
                                      , FusedOversizeEmit* fused = nullptr
                                      , u64 fused_team = 1
                                      , const FusedArenaPool* fused_pool = nullptr
#endif
                                      ) {
    const double begin = now_s();
    EmitRangeResult res;
    FragEncoder enc(range_id, rp.row_base, rp.rows, in, ccodes, sa_stride);
    FragRowSink sink{enc, codes, 0};
    ChildProc chi_writer, ctx;
    FullRangeArtifacts a;
    ChildCarryFiles carry_tmp;
    const bool full_mode = full.enabled;
#ifdef ONE_EXPANSION_PROTOTYPE
    const bool oe_proto = true; // unconditional production chi path (W56)
    std::unique_ptr<CapsulePipeReader> oe_reader;
#endif
    if (full_mode) {
        a.dir = outdir + "/full/range." + num(range_id);
        std::filesystem::create_directories(a.dir + "/scratch");
        a.chi = a.dir + "/chi";
#ifdef PFP_COMPRESSED_CHI_CHUNKS
        // A previous interrupted one-expansion chunk merge may have left its
        // sibling temporary; remove it before producing a fresh phase-1 file.
        ::unlink((a.chi + ".merge-tmp").c_str());
#endif
        a.tail = a.dir + "/tail";
        a.writer_stdout = a.dir + "/writer.stdout";
        a.writer_stderr = a.dir + "/writer.stderr";
        a.context_stderr = a.dir + "/context.stderr";
        // The private chi-only child constructs no m1/m11/m12/m13 member or
        // local group container; its grid checks are an m1 rule and are off.
        const std::string rows_arg = num(rp.row_base) + ":" + num(rp.row_end);
        std::vector<std::string> wa = {full.xsa_finish, "--from-rows",
            hist, a.dir + "/scratch", "",
            "--rows", rows_arg,
            "--carry-out", carry_tmp.out_path = child_writer_carry_path(a.dir),
            "--chi-fragment", a.chi, "--chi-only"};
        if (range_id > 0) {
            GroupCarry cc = full_carry;
            check(cc.ledger_compact,
                  "range writer requires a compact repair-ledger ROWLEDG1 carry");
            cc.run_base = 0;
            cc.save(carry_tmp.in_path = child_carry_in_path(a.dir));
            wa.push_back("--carry-in"); wa.push_back(carry_tmp.in_path);
        }
        if (rp.row_end != corpus_n) {
            wa.push_back("--end-boundary");
            wa.push_back(rp.end_open ? "continue" : "fresh");
        }
        chi_writer = [&]() {
#ifdef ONE_EXPANSION_PROTOTYPE
            if (oe_proto) {
                write_file(a.writer_stdout, "", 0);
                ChildProc c = spawn_piped(wa,
                    {{"XSA_PFP_FRAGMENT_WRITER", "1"},
                     {"ONE_EXPANSION_RANGE_ID", num(range_id)}},
                    {}, a.writer_stdout, a.writer_stderr, true);
                oe_reader = std::make_unique<CapsulePipeReader>(c.out);
                c.out = -1;
                return c;
            }
#endif
            return spawn_piped(wa, {{"XSA_PFP_FRAGMENT_WRITER", "1"}}, {}, a.writer_stdout, a.writer_stderr);
        }();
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
            sink.side_n = eng.emit->n;
        }
        sink.fds = {chi_writer.in, ctx.in};
        sink.tee.resize(2);
        grow_row_pipe(chi_writer.in);
        grow_row_pipe(ctx.in);
        chi_writer.in = -1; ctx.in = -1;
    }
    std::exception_ptr tail_error;
    std::thread tail_thread;
    if (full_mode)
        tail_thread = std::thread(pump_context_tail, ctx.out, a.tail,
                                  std::ref(tail_error));
    u64 jobs = 0, rows = 0;
    const bool side = full_mode && row_sideband_enabled();
#ifdef ONE_EXPANSION_PROTOTYPE
    if (fused) {
        check(base != nullptr, "fused oversized range requires a lane engine");
        scan_fused_oversize_range(eng, base, base->n, *base->view, codes, rp,
                                  sink, side, jobs, rows, *fused, fused_team, fused_pool);
        res.slice = fused->work;
    } else
#endif
    if constexpr (std::is_same_v<E, rn::Engine>) {
        check(retained_offsets == nullptr, "retained slots need a lane engine");
        scan_range_rows(eng, rp, rp.prev_in, sink, jobs, rows, &res.slice, side);
    } else if (retained_offsets) {
        scan_range_rows_slots_lane(eng, base->n, *base->view, rp, rp.prev_in, sink,
                                   jobs, rows, &res.slice, side, *retained_offsets);
    } else {
        scan_range_rows_lane(eng, base->n, *base->view, rp, rp.prev_in, sink, jobs, rows, &res.slice, side);
    }
    sink.close_tees();
    Frag f = enc.finish(!rp.end_open);
#ifdef ONE_EXPANSION_PROTOTYPE
    const u64 want_runs = fused ? fused->expected_runs : rp.runs;
#else
    const u64 want_runs = rp.runs;
#endif
    if (rp.end_open) {
        check(f.h.open_flag && f.h.open_start_row + f.h.open_len == rp.row_end &&
              f.h.runs_closed == want_runs, "continued range fragment open state");
    } else {
        check(!f.h.open_flag && f.h.runs_closed == want_runs,
              "fresh range fragment run/open state");
    }
    if (full_mode) {
        std::exception_ptr child_error;
        try { wait_child(chi_writer); } catch (...) { child_error = std::current_exception(); }
        try { wait_child(ctx); } catch (...) { if (!child_error) child_error = std::current_exception(); }
        tail_thread.join();
#ifdef ONE_EXPANSION_PROTOTYPE
        std::vector<u8> oe_capsule;
        if (oe_proto && oe_reader) {
            try { oe_capsule = oe_reader->take(); }
            catch (...) { if (!child_error) child_error = std::current_exception(); }
        }
#endif
        if (child_error) std::rethrow_exception(child_error);
        if (tail_error) std::rethrow_exception(tail_error);
        ctx.out = -1;
#ifdef ONE_EXPANSION_PROTOTYPE
        if (oe_proto)
            resolve_one_expansion_writer(a.chi, carry_tmp.out_path, oe_capsule,
                                         range_id, rp.row_base, rp.row_end, corpus_n,
                                         full_carry);
#endif
        carry_tmp.cleanup();
        a.chi_bytes = std::filesystem::file_size(a.chi);
        a.tail_bytes = std::filesystem::file_size(a.tail);
        res.chi_bytes = a.chi_bytes; res.tail_bytes = a.tail_bytes;
        res.group_bytes = a.group_bytes;
        check(a.chi_bytes > 0 && a.tail_bytes > 0, "empty chi/context artifact");
    }
    res.jobs = jobs; res.rows = rows;
    res.frag = std::move(f);
    res.artifact = std::move(a);
    res.wall = now_s() - begin;
    return res;
}

struct RangeEmitSession {
    FragEncoder enc;
    FragRowSink sink;
    ChildProc chi_writer, ctx;
    FullRangeArtifacts art;
    ChildCarryFiles carry_tmp;
    std::exception_ptr tail_error;
    std::thread tail_thread;
    RangePlan rp;
    bool full_mode = false;
    RangeEmitSession(u64 range_id, const RangePlan& rp_, const CarryIn& in,
                     const rangesummary::CodeMap& codes, const CorpusCodes& ccodes,
                     unsigned sa_stride, const FullConfig& full,
                     const std::string& raw, const std::string& hist,
                     const std::string& outdir, const GroupCarry& full_carry,
                     u64 corpus_n, const uint8_t* text = nullptr, u64 n = 0,
                     const RepairLedger* ledger = nullptr,
                     RepairLedgerMode ledger_mode = RepairLedgerMode::Off)
        : enc(range_id, rp_.row_base, rp_.rows, in, ccodes, sa_stride),
          sink(enc, codes, 0), rp(rp_), full_mode(full.enabled) {
        if (!full_mode) return;
        art.dir = outdir + "/full/range." + num(range_id);
        std::filesystem::create_directories(art.dir + "/scratch");
        art.chi = art.dir + "/chi";
        art.tail = art.dir + "/tail";
        art.writer_stdout = art.dir + "/writer.stdout";
        art.writer_stderr = art.dir + "/writer.stderr";
        art.context_stderr = art.dir + "/context.stderr";
        const std::string rows_arg = num(rp.row_base) + ":" + num(rp.row_end);
        std::vector<std::string> wa = {full.xsa_finish, "--from-rows",
            hist, art.dir + "/scratch", "",
            "--rows", rows_arg,
            "--carry-out", carry_tmp.out_path = child_writer_carry_path(art.dir),
            "--chi-fragment", art.chi, "--chi-only"};
        if (range_id > 0) {
            GroupCarry cc = full_carry;
            check(cc.ledger_compact,
                  "range writer requires a compact repair-ledger ROWLEDG1 carry");
            cc.run_base = 0; // unused local m1 grid; chi-only writer constructs no m1
            cc.save(carry_tmp.in_path = child_carry_in_path(art.dir));
            wa.push_back("--carry-in"); wa.push_back(carry_tmp.in_path);
        }
        if (rp.row_end != corpus_n) {
            wa.push_back("--end-boundary");
            wa.push_back(rp.end_open ? "continue" : "fresh");
        }
        chi_writer = spawn_piped(wa, {{"XSA_PFP_FRAGMENT_WRITER", "1"}}, {}, art.writer_stdout, art.writer_stderr);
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
            {"XSA_PFP_ROW_FUNNEL"}, "", art.context_stderr, true,
            side ? sb[0] : -1);
        if (side) {
            ::close(sb[0]); sb[0] = -1;
            sink.side_fd = sb[1];
            sink.side_pump = std::make_unique<SidePump>(sb[1]);
            sink.side_raw_fd = raw.empty() ? -1 : ::open(raw.c_str(), O_RDONLY | O_CLOEXEC);
            check(raw.empty() || sink.side_raw_fd >= 0, "open raw for sideband header");
            sink.side_n = n;
        }
        sink.fds = {chi_writer.in, ctx.in};
        sink.tee.resize(2);
        grow_row_pipe(chi_writer.in);
        grow_row_pipe(ctx.in);
        chi_writer.in = -1; ctx.in = -1;
        tail_thread = std::thread(pump_context_tail, ctx.out, art.tail,
                                  std::ref(tail_error));
    }
    ~RangeEmitSession() {
        if (tail_thread.joinable()) tail_thread.join();
    }
    Frag finish() {
        sink.close_tees();
        Frag f = enc.finish(!rp.end_open);
        if (rp.end_open) {
            check(f.h.open_flag && f.h.open_start_row + f.h.open_len == rp.row_end &&
                  f.h.runs_closed == rp.runs, "continued range fragment open state");
        } else {
            check(!f.h.open_flag && f.h.runs_closed == rp.runs,
                  "fresh range fragment run/open state");
        }
        if (full_mode) {
            std::exception_ptr child_error;
            try { wait_child(chi_writer); } catch (...) { child_error = std::current_exception(); }
            try { wait_child(ctx); } catch (...) { if (!child_error) child_error = std::current_exception(); }
            if (tail_thread.joinable()) tail_thread.join();
            if (child_error) std::rethrow_exception(child_error);
            if (tail_error) std::rethrow_exception(tail_error);
            ctx.out = -1;
            carry_tmp.cleanup();
            art.chi_bytes = std::filesystem::file_size(art.chi);
            art.tail_bytes = std::filesystem::file_size(art.tail);
            check(art.chi_bytes > 0 && art.tail_bytes > 0, "empty chi/context artifact");
        }
        return f;
    }
};

#ifdef ONE_EXPANSION_PROTOTYPE
#include "job_order_pipeline.hpp"
#endif

struct FusedCollector {
    OpenScanSink& wires;
    FragRowSink& frag;
    u64 rows = 0;
    void put(const finiteemit::Row& r, const u8* side, u64 len) {
        wires.put(r); frag.put(r, side, len); ++rows;
    }
    void put(const finiteemit::Row& r) { put(r, nullptr, 0); }
};

// Lab-only pair scan: one row stream feeds both the canonical FragEncoder
// (the existing oracle fragment) and the carry-independent LocalEncoder.  The
// local encoder consumes no CarryIn, only the O(1) run-base phase and the
// boundary-derived outgoing seam flag.  Reached only from the private
// `integrate` lab path; not a product route.
struct CarryFreePair {
    Frag oracle;
    carry_free::CFrag local;
    u64 jobs = 0, rows = 0;
    SliceWork work;
};
template<class E>
static CarryFreePair emit_range_pair(E& eng, rn::Engine* base, u64 n,
                                     rawview::View& view, const rangesummary::CodeMap& codes,
                                     const CorpusCodes& cc, unsigned sa_stride, u64 g,
                                     const RangePlan& rp, const CarryIn& in,
                                     bool has_phase, u64 phase) {
    CarryFreePair out;
    FragEncoder enc(g, rp.row_base, rp.rows, in, cc, sa_stride);
    carry_free::LocalEncoder cf(g, rp.row_base, rp.rows, cc, sa_stride,
                                has_phase, phase, rp.end_open);
    struct Sink {
        FragEncoder& enc;
        carry_free::LocalEncoder& cf;
        const rangesummary::CodeMap& codes;
        u64 rows = 0;
        void put(const finiteemit::Row& r, const u8*, u64) { put(r); }
        void put(const finiteemit::Row& r) {
            const unsigned b = unsigned(r.tag & 511);
            const u64 p = u64(r.p) | (u64((r.tag >> 9) & 2047) << 32);
            const u64 h = u64(r.h) | (u64((r.tag >> 20) & 2047) << 32);
            const unsigned c = codes.code(b);
            enc.put_row(p, h, c);
            cf.put_row(p, h, c, b);
            ++rows;
        }
    } sink{enc, cf, codes};
    u64 jobs = 0, expanded = 0;
    if constexpr (std::is_same_v<E, rn::Engine>)
        scan_range_rows(eng, rp, rp.prev_in, sink, jobs, expanded, &out.work, false);
    else
        scan_range_rows_lane(eng, n, view, rp, rp.prev_in, sink, jobs, expanded, &out.work, false);
    check(sink.rows == rp.rows, "carry-free pair row count " + num(sink.rows) +
          " != " + num(rp.rows));
    out.oracle = enc.finish(!rp.end_open);
    out.local = cf.finish();
    out.jobs = jobs; out.rows = expanded;
    return out;
}

static int integrate(const std::string& raw, const std::string& cols,
                     u64 workers, u64 grant, u64 cap, const std::string& outdir,
                     u64 range_count, u64 plan_target,
                     const std::string& canonical,
                     const FullConfig& full = FullConfig()) {
    const double t_begin = now_s(), cpu_begin = cpu_s();
    if (full.enabled) std::signal(SIGPIPE, SIG_IGN);
    std::filesystem::remove_all(outdir);
    std::filesystem::create_directories(outdir + "/wires");
    std::filesystem::create_directories(outdir + "/carries");
    std::filesystem::create_directories(outdir + "/fragments");
    if (full.enabled) std::filesystem::create_directories(outdir + "/full");
    IntegrationStats st;
    st.ranges = range_count;
    if (const char* le = std::getenv("BOUNDARY_RANGE_LANES"))
        st.lanes = std::max<u64>(1, std::min<u64>(range_count, std::stoull(le)));
    const bool fused = full.enabled && (full.fused || std::getenv("BOUNDARY_FUSED") != nullptr);
    const bool local_wires = std::getenv("BOUNDARY_LOCAL_WIRES") != nullptr;
    const RepairLedgerMode ledger_mode = full.enabled ? repair_ledger_mode() : RepairLedgerMode::Off;
    const char* fast_env = std::getenv("BOUNDARY_FAST_EDGES");
    const bool fast_edges = fast_env && *fast_env == '1';
    check(!fast_edges || local_wires,
          "BOUNDARY_FAST_EDGES requires the local Wires parallel path");
    check(!fused || st.lanes == 1, "fused one-expansion mode is a sequential carry chain; use BOUNDARY_RANGE_LANES=1");
    check(!(fused && local_wires), "local Wires is the two-pass parallel mode; do not combine it with fused");
    setenv("RANGE_NATIVE_PLAN_TARGET", num(plan_target).c_str(), 1);
    const double route_cpu0 = process_cpu_s();
    const double t_route = now_s();
    rn::Engine e(raw, cols, workers, grant, cap, true);
    st.route_s = now_s() - t_route;
    st.route_cpu_s = process_cpu_s() - route_cpu0;
    st.route_view_s = e.view->stats.build;
    st.route_census_s = e.ix->census_s;
    st.route_plan_s = e.ix->plan_s;
    st.route_encode_s = e.ix->encode_s;
    st.route_fsync_s = e.ix->fsync_s;
    st.route_other_s = st.route_s - st.route_view_s - st.route_census_s -
                       st.route_plan_s - st.route_encode_s - st.route_fsync_s;
    st.jobs = e.emit->plan.jobs.size();
    st.job_dir_bytes = st.jobs * sizeof(finiteemit::Job);
    const rangesummary::CodeMap codes(cols + "/histogram");
    const CorpusCodes ccodes(cols + "/histogram");
    const unsigned sa_stride = pf_sa_stride();

    const double t_boundary = now_s();
    EdgeCache edges(e);
    u64 search_jobs = 0;
    const std::vector<BoundaryPick> bounds = choose_boundaries(e, range_count, edges,
                                                             search_jobs,
                                                             full.continuation_boundary,
                                                             full.internal_boundary);
    std::vector<RangePlan> ranges = make_ranges(e, range_count, bounds);
    st.edge_jobs = edges.scans; st.edge_rows = edges.rows;
    st.slice_index_builds = edges.run_index_builds;
    st.slice_index_rows = edges.run_index_rows;
    st.slice_index_marks = edges.run_index_marks;
    st.slice_index_bytes = edges.run_index_bytes;
    st.boundary_s = now_s() - t_boundary;
    check(edges.scans == search_jobs, "edge accounting");
    std::fprintf(stderr,
        "BOUNDARY_PLAN ranges=%llu jobs=%llu edge_jobs=%llu edge_rows=%llu target=%llu fast_edges=%d edge_peeks=%llu "
        "parallel_workers=%llu parallel_probes=%llu max_in_flight=%llu\n",
        (unsigned long long)range_count, (unsigned long long)st.jobs,
        (unsigned long long)st.edge_jobs, (unsigned long long)st.edge_rows,
        (unsigned long long)plan_target, int(fast_edges),
        (unsigned long long)edges.last_peeks,
        (unsigned long long)edges.last_span_workers,
        (unsigned long long)edges.last_span_probes,
        (unsigned long long)edges.last_span_max_in_flight);
    for (u64 g = 0; g < range_count; ++g)
        std::fprintf(stderr,
            "BOUNDARY_RANGE g=%llu jobs=[%llu,%llu) rows=[%llu,%llu) count=%llu prev_in=%d\n",
            (unsigned long long)g, (unsigned long long)ranges[g].j0,
            (unsigned long long)ranges[g].j1, (unsigned long long)ranges[g].row_base,
            (unsigned long long)ranges[g].row_end, (unsigned long long)ranges[g].rows,
            int(g != 0));

    // Local per-range Wires scans, with local run indices.  Open boundaries
    // merge the continuing run's prefix/suffix and leave its last sample
    // unobserved until the range that closes it.
    const double t_wires = now_s();
    pfprows::funnel::DirectScanCarry carry;
    std::vector<CarryIn> carry_in(range_count);
    carry_in[0].prev = e.n; carry_in[0].boundary_fresh = true;
    std::vector<GroupCarry> full_carries;
    if (full.enabled) {
        full_carries.resize(range_count);
        full_carries[0].n = codes.n; full_carries[0].row_base = 0;
        full_carries[0].run_base = 0; full_carries[0].prev = e.n;
        full_carries[0].boundary_fresh = true;
        if (ledger_mode != RepairLedgerMode::Off) {
            full_carries[0].ledger_compact = true;
            full_carries[0].repair_prefix_pending = false;
            full_carries[0].repair_prefix_offset = 0;
            full_carries[0].repair_prefix_count = 0;
            full_carries[0].repair_prefix_digest = rowfinish::REPAIR_LEDGER_FNV_OFFSET;
        }
    }
    std::vector<Frag> fragments;
    std::vector<FullRangeArtifacts> full_ranges;
    if (full.enabled) full_ranges.resize(range_count);
    std::vector<std::array<u64,4>> all_fixes;
    RepairLedger ledger;
    u64 carry_checks = 0, open_carry_checks = 0, run_prefix = 0;
    if (local_wires) {
        const double t_scan = now_s();
        std::vector<LocalWireSummary> scans = scan_local_wires(
            e, codes, ranges, int(st.lanes), workers, grant, st.lane_prepare_s,
            st.wires_lane_cpu_s);
        st.wires_scan_s = now_s() - t_scan;
        std::fprintf(stderr, "BOUNDARY_LOCAL_WIRES ranges=%llu lanes=%llu scan_s=%.6f\n",
                     (unsigned long long)range_count, (unsigned long long)st.lanes,
                     st.wires_scan_s);
        const double t_prefix = now_s();
        compose_local_wires(scans, codes, ranges, carry_in, full_carries,
                            full.enabled, all_fixes, run_prefix,
                            carry_checks, open_carry_checks, &ledger, ledger_mode);
        log_repair_ledger("integrate-local", ledger, ledger_mode);
        st.prefix_s = now_s() - t_prefix;
        for (u64 g = 0; g < range_count; ++g) {
            const std::string lp = outdir + "/wires/local." + num(g);
            save_local_wires(lp, scans[g]);
            st.wire_bytes += std::filesystem::file_size(lp);
            st.wires_jobs += ranges[g].j1 - ranges[g].j0;
            st.wires_rows += scans[g].rows - (ranges[g].row_base == 0 ? 1 : 0);
            st.slice_desc += scans[g].slice.desc; st.slice_marks += scans[g].slice.marks;
            st.slice_emit += scans[g].slice.emit;
            st.slice_successor_probes += scans[g].slice.successor_probes;
            st.slice_run_probes += scans[g].slice.run_probes;
            st.slice_run_ranks += scans[g].slice.run_ranks;
            st.slice_seed_rows += scans[g].slice.seed_rows;
            st.slice_seed_desc += scans[g].slice.seed_desc;
        }
        std::fprintf(stderr,
            "BOUNDARY_LOCAL_PREFIX ranges=%llu runs=%llu fresh=%llu open=%llu prefix_s=%.6f\n",
            (unsigned long long)range_count, (unsigned long long)run_prefix,
            (unsigned long long)carry_checks, (unsigned long long)open_carry_checks,
            st.prefix_s);
    } else {
    u64 previous_last_byte = 512;
    bool any_open = false;
    for (const auto& r : ranges) any_open |= r.start_open || r.end_open;
    const bool parallel_wires = !fused && st.lanes > 1 && !any_open;
    std::vector<WireScanResult> pre_scans;
    if (parallel_wires) {
        const double t_scan = now_s();
        pre_scans = scan_wires_parallel(e, codes, ranges, int(st.lanes), workers, grant,
                                        st.lane_prepare_s);
        st.wires_scan_s = now_s() - t_scan;
    }
    for (u64 g = 0; g < range_count; ++g) {
        WireScanResult wr;
        std::unique_ptr<RangeEmitSession> fused_emit;
        Frag fused_frag;
        if (fused) {
            OpenHints hints;
            hints.start_open = ranges[g].start_open;
            hints.leave_open = ranges[g].end_open;
            if (hints.start_open) {
                hints.start.code = carry_in[g].c;
                hints.start.len = carry_in[g].len;
                hints.start.h = carry_in[g].h;
                hints.start.t = carry_in[g].t;
                hints.start.top = carry_in[g].top;
                hints.start.interior = carry_in[g].interior;
                check(hints.start.len > 0 && carry_in[g].idx_row == carry_in[g].start_row,
                      "bad incoming open run");
            }
            auto scan = std::make_unique<OpenScanSink>(codes, 0, hints);
            fused_emit = std::make_unique<RangeEmitSession>(g, ranges[g], carry_in[g],
                codes, ccodes, sa_stride, full, raw, cols + "/histogram", outdir,
                full.enabled ? full_carries[g] : GroupCarry(), codes.n,
                e.emit->text, e.emit->n, full.enabled ? &ledger : nullptr, ledger_mode);
            FusedCollector collector{*scan, fused_emit->sink, 0};
            u64 jobs = 0, rows = 0;
            const bool side = full.enabled && row_sideband_enabled();
            scan_range_rows(e, ranges[g], ranges[g].prev_in, collector, jobs, rows, nullptr, side);
            scan->finish();
            wr.sc = std::move(scan->out); wr.open_run = scan->open_run;
            wr.have_open = scan->have_open; wr.rows = scan->rows;
            wr.jobs = jobs; wr.rows_expanded = rows;
            check(collector.rows == ranges[g].rows, "fused collector row count");
        } else if (parallel_wires) {
            wr = std::move(pre_scans[g]);
        } else {
            OpenHints hints;
            hints.start_open = ranges[g].start_open;
            hints.leave_open = ranges[g].end_open;
            if (hints.start_open) {
                hints.start.code = carry_in[g].c;
                hints.start.len = carry_in[g].len;
                hints.start.h = carry_in[g].h;
                hints.start.t = carry_in[g].t;
                hints.start.top = carry_in[g].top;
                hints.start.interior = carry_in[g].interior;
                check(hints.start.len > 0 && carry_in[g].idx_row == carry_in[g].start_row,
                      "bad incoming open run");
            }
            wr = scan_wire_engine(e, codes, ranges[g], hints);
        }
        st.wires_jobs += wr.jobs; st.wires_rows += wr.rows_expanded;
        if (g && !ranges[g].start_open)
            check(wr.sc.first_b != previous_last_byte, "range does not begin on a fresh run");
        previous_last_byte = wr.sc.last_b;
        pfprows::funnel::DirectGroupScan sc = std::move(wr.sc);
        check(sc.runs > 0 || ranges[g].end_open, "scan closed no run and has no open run");
        if (ranges[g].end_open) check(wr.have_open, "missing open run at range end");
        for (unsigned c = 0; c < 256; ++c) {
            for (auto& k : sc.head[c]) k += run_prefix;
            for (auto& k : sc.tail[c]) k += run_prefix;
        }
        std::vector<std::pair<u64,std::array<u64,4>>> fixes;
        if (sc.runs)
            pfprows::funnel::direct_apply_scan(sc, ranges[g].row_base, ranges[g].rows,
                                               codes.n, carry, fixes);
        carry.idx_row = ranges[g].end_open
            ? ranges[g].row_end - wr.open_run.len : ranges[g].row_end;
        std::sort(fixes.begin(), fixes.end(), [](const auto& a, const auto& b) { return a.first < b.first; });
        check(fixes.size() <= rangesummary::MAX_FIXES, "wire fix count");
        rangesummary::Wire w{};
        w.corpus_n = codes.n; w.group = g; w.first_row = ranges[g].row_base;
        w.rows = ranges[g].rows; w.first_run = run_prefix; w.runs = sc.runs;
        w.first_p = sc.first_p; w.first_h = sc.first_h; w.first_b = sc.first_b;
        w.last_p = sc.last_p; w.last_h = sc.last_h; w.last_b = sc.last_b;
        w.first_run_fields = sc.first_run;
        w.last_run_fields = sc.runs ? sc.last_run : wr.open_run;
        w.sweep.rr_len = carry.rr_len; w.sweep.rr_pos = carry.rr_pos;
        for (unsigned c = 0; c < 256; ++c) w.sweep.rr_act[c] = u8(carry.rr_act[c]);
        w.sweep.m = carry.m; w.sweep.p = carry.p; w.sweep.p_sa_last = carry.p_sa_last;
        w.sweep.previous_interior = carry.previous_interior;
        w.sweep.first = carry.first ? 1 : 0;
        w.sample.occ = carry.occ; w.sample.cum = carry.cum;
        w.sample.lastSample = carry.lastSample; w.sample.lastSampleOcc = carry.lastSampleOcc;
        w.sample.sample_group = carry.sample_group; w.sample.idx_row = carry.idx_row;
        w.new_fixes = fixes.size();
        for (size_t i = 0; i < fixes.size(); ++i) w.fixes[i] = fixes[i].second;
        const std::string wp = outdir + "/wires/wire." + num(g);
        w.save(wp); st.wire_bytes += sizeof(w);
        std::vector<std::array<u64,4>> fixes_local;
        RepairPrefix prefix{};
        if (ledger_mode != RepairLedgerMode::Off) {
            fixes_local.assign(w.fixes.begin(), w.fixes.begin() + w.new_fixes);
            prefix = ledger.append(fixes_local);
        } else {
            for (u64 i = 0; i < w.new_fixes; ++i) all_fixes.push_back(w.fixes[i]);
        }
        ranges[g].first_run = run_prefix; ranges[g].runs = sc.runs;
        ranges[g].first_byte = sc.first_b; ranges[g].last_byte = sc.last_b;
        run_prefix += sc.runs;
        if (g + 1 < range_count) {
            CarryIn nx;
            nx.run_base = run_prefix; nx.idx_row = carry.idx_row;
            nx.open = ranges[g + 1].start_open;
            nx.boundary_fresh = !nx.open;
            nx.prev = sc.last_p;
            if (nx.open) {
                check(ranges[g].end_open, "next range starts open without a continued boundary");
                nx.c = u8(wr.open_run.code); nx.len = wr.open_run.len;
                nx.h = wr.open_run.h; nx.t = wr.open_run.t;
                nx.top = wr.open_run.top; nx.interior = wr.open_run.interior;
                nx.start_row = carry.idx_row;
            } else {
                check(!ranges[g].end_open, "next range starts fresh after a continued boundary");
                nx.c = u8(sc.last_run.code); nx.top = sc.last_run.top;
                nx.interior = sc.last_run.interior; nx.start_row = carry.idx_row;
            }
            std::copy(carry.occ.begin(), carry.occ.end(), nx.occ.begin());
            std::copy(carry.cum.begin(), carry.cum.end(), nx.cum.begin());
            std::copy(carry.lastSample.begin(), carry.lastSample.end(), nx.lastSample.begin());
            std::copy(carry.lastSampleOcc.begin(), carry.lastSampleOcc.end(), nx.lastSampleOcc.begin());
            carry_in[g + 1] = nx;
            if (full.enabled) {
                GroupCarry gc;
                const auto& carry_fixes =
                    ledger_mode != RepairLedgerMode::Off ? fixes_local : all_fixes;
                if (nx.open) {
                    gc = open_full_carry(carry, nx, codes.n, carry_fixes);
                    gc.row_base = ranges[g + 1].row_base;
                    ++open_carry_checks;
                } else {
                    rowfinish::BandBoundary next{ranges[g + 1].row_base,
                        ranges[g + 1].rows, run_prefix, true};
                    gc = rowfinish::carry_from_summary(w, next, codes.n, carry_fixes);
                    check(gc.row_base == ranges[g + 1].row_base && gc.run_base == nx.run_base &&
                          gc.idx_row == nx.idx_row && gc.prev == nx.prev && gc.c == nx.c &&
                          gc.len == 0 && gc.top == nx.top && gc.interior == nx.interior &&
                          !gc.open && gc.boundary_fresh && gc.occ == nx.occ &&
                          gc.cum == nx.cum && gc.lastSample == nx.lastSample &&
                          gc.lastSampleOcc == nx.lastSampleOcc,
                          "compact carry differs from production GroupCarry");
                    ++carry_checks;
                }
                if (ledger_mode != RepairLedgerMode::Off) {
                    gc.ledger_compact = true;
                    gc.repair_prefix_pending = false;
                    gc.repair_prefix_offset = prefix.offset;
                    gc.repair_prefix_count = prefix.count;
                    gc.repair_prefix_digest = prefix.digest;
                }
                full_carries[g + 1] = gc;
            }
        }
        std::fprintf(stderr,
            "BOUNDARY_WIRE g=%llu first_run=%llu runs=%llu rows=%llu first_byte=%llu "
            "last_byte=%llu fixes=%zu start_open=%d end_open=%d open_len=%llu\n",
            (unsigned long long)g, (unsigned long long)ranges[g].first_run,
            (unsigned long long)ranges[g].runs, (unsigned long long)ranges[g].rows,
            (unsigned long long)ranges[g].first_byte,
            (unsigned long long)ranges[g].last_byte, fixes.size(),
            int(ranges[g].start_open), int(ranges[g].end_open),
            (unsigned long long)(ranges[g].end_open ? wr.open_run.len : 0));
        if (fused) {
            fused_emit->rp.runs = ranges[g].runs;
            fused_emit->rp.first_run = ranges[g].first_run;
            fused_frag = fused_emit->finish();
            const std::string fp = outdir + "/fragments/frag." + num(g);
            fused_frag.write(fp);
            st.fragment_bytes += std::filesystem::file_size(fp);
            if (full.enabled) {
                full_ranges[g] = fused_emit->art;
                st.chi_bytes += fused_emit->art.chi_bytes;
                st.tail_bytes += fused_emit->art.tail_bytes;
                st.group_bytes += fused_emit->art.group_bytes;
                std::fprintf(stderr,
                    "BOUNDARY_FULL_RANGE g=%llu chi_bytes=%llu tail_bytes=%llu group_bytes=%llu wall_s=0 context_lookup=%s\n",
                    (unsigned long long)g,
                    (unsigned long long)fused_emit->art.chi_bytes,
                    (unsigned long long)fused_emit->art.tail_bytes,
                    (unsigned long long)fused_emit->art.group_bytes,
                    row_sideband_enabled() ? "sideband" : "direct");
            }
            fragments.push_back(std::move(fused_frag));
        }
    }
    }
    if (!local_wires) log_repair_ledger("integrate", ledger, ledger_mode);
    st.wires_s = now_s() - t_wires;
    const std::string manifest = outdir + "/bands.json";
    write_bands_manifest(manifest, e.n, ranges);
    st.plan_bytes = std::filesystem::file_size(manifest);
    for (u64 g = 0; g < range_count; ++g) {
        const std::string cp = outdir + "/carries/carry." + num(g);
        write_compact_carry(cp, g, ranges[g].row_base, ranges[g].rows, carry_in[g]);
        st.carry_bytes += std::filesystem::file_size(cp);
    }
    std::fprintf(stderr,
        "BOUNDARY_CARRY_CHECK compact_ranges=%llu production_fields_match=%llu open_carry_checks=%llu\n",
        (unsigned long long)(carry_checks + open_carry_checks),
        (unsigned long long)carry_checks, (unsigned long long)open_carry_checks);

    // Second independent range pass: emit canonical-section fragments (and,
    // in full mode, tee the same rows into chi and context children).  Lanes
    // share one immutable Route; each lane owns its Emit/arena/Marks and its
    // range's children.  No row bytes are retained.
    const double t_frag = now_s();
    if (fused) {
        st.row_expansions = 1;
        st.fragment_jobs = st.wires_jobs;
        st.fragment_rows = st.wires_rows;
        st.fragment_s = 0;
    } else {
        std::vector<EmitRangeResult> emitted(range_count);
        const bool cf_lab = !full.enabled && local_wires;
        std::vector<carry_free::CFrag> cf_local(cf_lab ? static_cast<size_t>(range_count) : 0);
        if (st.lanes > 1) {
            std::atomic<u64> next{0};
            std::vector<std::exception_ptr> errors(range_count);
            std::vector<double> prep(st.lanes, 0.0), cpu(st.lanes, 0.0);
            std::vector<std::thread> pool;
            for (u64 t = 0; t < st.lanes; ++t) {
                pool.emplace_back([&, t] {
                    const double c0 = thread_cpu_s();
                    try {
                        const double p0 = now_s();
                        rn::LaneEngine le(*e.ix, *e.view, workers, grant,
                                          e.plan_slots, e.posting_ram);
                        prep[t] = now_s() - p0;
                        for (;;) {
                            const u64 g = next.fetch_add(1, std::memory_order_relaxed);
                            if (g >= range_count) break;
                            if (cf_lab) {
                                CarryFreePair pr = emit_range_pair(le, &e, e.n, *e.view,
                                    codes, ccodes, sa_stride, g, ranges[g], carry_in[g],
                                    true, carry_in[g].run_base % (1ull << sa_stride));
                                emitted[g].frag = std::move(pr.oracle);
                                emitted[g].jobs = pr.jobs; emitted[g].rows = pr.rows;
                                emitted[g].slice = pr.work;
                                cf_local[g] = std::move(pr.local);
                            } else {
                                emitted[g] = emit_range_one(le, &e, codes, ccodes, sa_stride, g,
                                    raw, cols + "/histogram", ranges[g], carry_in[g], full,
                                    outdir, full.enabled ? full_carries[g] : GroupCarry(), codes.n,
                                    nullptr, full.enabled ? &ledger : nullptr, ledger_mode);
                            }
                        }
                    } catch (...) { errors[t] = std::current_exception(); }
                    cpu[t] = thread_cpu_s() - c0;
                });
            }
            for (auto& th : pool) th.join();
            for (const auto& e0 : errors) if (e0) std::rethrow_exception(e0);
            for (u64 t = 0; t < st.lanes; ++t) {
                st.lane_prepare_s = std::max(st.lane_prepare_s, prep[t]);
                st.replay_lane_cpu_s += cpu[t];
            }
        } else {
            const double c0 = thread_cpu_s();
            for (u64 g = 0; g < range_count; ++g) {
                if (cf_lab) {
                    CarryFreePair pr = emit_range_pair(e, nullptr, e.n, *e.view,
                        codes, ccodes, sa_stride, g, ranges[g], carry_in[g],
                        true, carry_in[g].run_base % (1ull << sa_stride));
                    emitted[g].frag = std::move(pr.oracle);
                    emitted[g].jobs = pr.jobs; emitted[g].rows = pr.rows;
                    emitted[g].slice = pr.work;
                    cf_local[g] = std::move(pr.local);
                } else {
                    emitted[g] = emit_range_one(e, nullptr, codes, ccodes, sa_stride, g,
                        raw, cols + "/histogram", ranges[g], carry_in[g], full,
                        outdir, full.enabled ? full_carries[g] : GroupCarry(), codes.n,
                        nullptr, full.enabled ? &ledger : nullptr, ledger_mode);
                }
            }
            st.replay_lane_cpu_s = thread_cpu_s() - c0;
        }
        if (cf_lab) {
            carry_free::ResolveStats cfst;
            const std::vector<Frag> resolved = carry_free::resolve(
                cf_local, ccodes, sa_stride, codes.n, &carry_in, &cfst);
            std::filesystem::create_directories(outdir + "/carry-free");
            for (u64 g = 0; g < range_count; ++g) {
                const std::string po = outdir + "/carry-free/oracle." + num(g);
                const std::string pr = outdir + "/carry-free/resolved." + num(g);
                emitted[g].frag.write(po);
                resolved[g].write(pr);
                check(same_file(po, pr),
                      "carry-free lab resolved fragment differs from FragEncoder oracle at range " +
                      num(g));
                ::unlink(po.c_str()); ::unlink(pr.c_str());
            }
            for (u64 g = 0; g < range_count; ++g) emitted[g].frag = resolved[g];
            const u64 extra = cfst.local_bytes >= cfst.canonical_bytes
                ? cfst.local_bytes - cfst.canonical_bytes
                : cfst.canonical_bytes - cfst.local_bytes;
            std::fprintf(stderr,
                "CARRY_FREE_LAB ranges=%llu verified=1 local_bytes=%llu canonical_bytes=%llu "
                "extra_abs_bytes=%llu all_tail_candidate_bytes=%llu runs=%llu m11=%llu m12=%llu "
                "m13=%llu\n",
                (unsigned long long)range_count,
                (unsigned long long)cfst.local_bytes,
                (unsigned long long)cfst.canonical_bytes,
                (unsigned long long)extra,
                (unsigned long long)cfst.all_tail_bytes,
                (unsigned long long)cfst.runs,
                (unsigned long long)cfst.m11,
                (unsigned long long)cfst.m12,
                (unsigned long long)cfst.m13);
        }
        for (u64 g = 0; g < range_count; ++g) {
            st.fragment_jobs += emitted[g].jobs; st.fragment_rows += emitted[g].rows;
            st.fragment_bytes += emitted[g].fragment_bytes;
            st.chi_bytes += emitted[g].chi_bytes; st.tail_bytes += emitted[g].tail_bytes;
            st.group_bytes += emitted[g].group_bytes;
            st.slice_desc += emitted[g].slice.desc; st.slice_marks += emitted[g].slice.marks;
            st.slice_emit += emitted[g].slice.emit;
            st.slice_successor_probes += emitted[g].slice.successor_probes;
            st.slice_run_probes += emitted[g].slice.run_probes;
            st.slice_run_ranks += emitted[g].slice.run_ranks;
            st.slice_seed_rows += emitted[g].slice.seed_rows;
            st.slice_seed_desc += emitted[g].slice.seed_desc;
            if (full.enabled) {
                full_ranges[g] = std::move(emitted[g].artifact);
                std::fprintf(stderr,
                    "BOUNDARY_FULL_RANGE g=%llu chi_bytes=%llu tail_bytes=%llu group_bytes=%llu wall_s=%.6f context_lookup=%s\n",
                    (unsigned long long)g, (unsigned long long)emitted[g].chi_bytes,
                    (unsigned long long)emitted[g].tail_bytes,
                    (unsigned long long)emitted[g].group_bytes, emitted[g].wall,
                    row_sideband_enabled() ? "sideband" : "direct");
            }
            const std::string fp = outdir + "/fragments/frag." + num(g);
            emitted[g].frag.write(fp);
            st.fragment_bytes += std::filesystem::file_size(fp);
            fragments.push_back(std::move(emitted[g].frag));
        }
        st.fragment_s = now_s() - t_frag;
    }
    u64 split_blocks = 0, max_ranges_per_block = 0, non_grid_starts = 0, block_segments = 0;
    {
        std::map<u64,std::set<u64>> spans;
        for (const auto& f : fragments) {
            if (f.h.range_id && f.h.run_base % BLOCK_RUNS) ++non_grid_starts;
            block_segments += f.blocks.size();
            for (const auto& b : f.blocks) spans[b.d.block_index].insert(f.h.range_id);
        }
        for (const auto& kv : spans) {
            max_ranges_per_block = std::max<u64>(max_ranges_per_block, kv.second.size());
            if (kv.second.size() > 1) ++split_blocks;
        }
    }
    std::fprintf(stderr,
        "BOUNDARY_BLOCK_SPANS split_blocks=%llu max_ranges_per_block=%llu "
        "non_grid_range_starts=%llu block_segments=%llu\n",
        (unsigned long long)split_blocks, (unsigned long long)max_ranges_per_block,
        (unsigned long long)non_grid_starts, (unsigned long long)block_segments);
    const double t_assemble = now_s();
    const std::string section = outdir + "/sections.sxi";
    const bool stream_assemble = std::getenv("BOUNDARY_STREAM_ASSEMBLE") == nullptr ||
                                 std::string(std::getenv("BOUNDARY_STREAM_ASSEMBLE")) != "0";
    int concat_lanes = int(st.lanes);
    if (const char* cl = std::getenv("BOUNDARY_CONCAT_LANES"))
        concat_lanes = std::max(1, std::min(64, int(std::stoul(cl))));
    std::vector<std::string> fragment_paths;
    for (u64 g = 0; g < range_count; ++g)
        fragment_paths.push_back(outdir + "/fragments/frag." + num(g));
    AssemblyResult ar;
    u64 assembled_runs = 0;
    const bool need_section_assembly = !full.enabled ||
        std::getenv("BOUNDARY_WRITE_SECTION") != nullptr || !stream_assemble;
    if (need_section_assembly) {
        if (stream_assemble) {
            std::vector<Frag>().swap(fragments); // release range payloads before ingest
            ar = assemble_sections_stream(fragment_paths, codes.n, sa_stride, concat_lanes);
            st.concat_blocks = ar.concat_blocks;
            st.concat_max_queue = ar.concat_max_queue;
            st.concat_lanes = ar.concat_lanes;
            st.concat_encode_s = ar.concat_encode_s;
            st.concat_wait_s = ar.concat_wait_s;
            st.concat_ingest_s = ar.concat_ingest_s;
            st.concat_drain_s = ar.concat_drain_s;
            st.concat_finalize_s = ar.concat_finalize_s;
            st.concat_sample_s = ar.concat_sample_s;
        } else {
            ar = assemble_sections(fragments, codes.n, sa_stride);
            st.concat_lanes = 1;
        }
        assembled_runs = ar.runs;
        check(ar.runs == run_prefix, "fragment/wire total run disagreement");
        if (!full.enabled || std::getenv("BOUNDARY_WRITE_SECTION"))
            write_section_container(section, ccodes, sa_stride, codes.n, ar);
    }
    st.assemble_s = need_section_assembly ? now_s() - t_assemble : 0;
    if (full.enabled && !need_section_assembly) std::vector<Frag>().swap(fragments);

    const double t_section_compare = now_s();
    if (!canonical.empty() && !full.enabled) {
        std::filesystem::create_directories(outdir + "/compare");
        bool ok = true;
        u64 canonical_runs = 0;
        for (const auto& m : members(canonical)) if (m.id == 1) canonical_runs = m.count;
        check(canonical_runs == assembled_runs, "canonical m1 run count differs from fragments");
        for (u32 id : {1u,4u,7u,10u,11u,12u,13u}) {
            const bool same = member_equal(canonical, section, id);
            if (!same) ok = false;
            write_file(outdir + "/compare/m" + num(id) + ".canonical",
                       member_bytes(canonical, id).data(), member_bytes(canonical, id).size());
            write_file(outdir + "/compare/m" + num(id) + ".fragment",
                       member_bytes(section, id).data(), member_bytes(section, id).size());
            std::fprintf(stderr, "BOUNDARY_MEMBER_CMP m%u equal=%d canonical_bytes=%zu fragment_bytes=%zu\n",
                         id, int(same), member_bytes(canonical, id).size(),
                         member_bytes(section, id).size());
        }
        check(ok, "fragment sections differ from canonical container");
    }
    st.section_compare_s = now_s() - t_section_compare;
    if (full.enabled) {
        const double t_fold = now_s();
        std::vector<std::string> fold = {full.xsa, "range-fold", "--map", full.map,
            "--text-len", num(codes.n - 1), outdir + "/full/trailer"};
        std::vector<std::string> chi_paths;
        for (const auto& a : full_ranges) {
            fold.push_back(a.tail);
            chi_paths.push_back(a.chi);
        }
        run_child(fold, {}, {"XSA_PFP_ROW_FUNNEL"}, outdir + "/full/fold.stdout",
                  outdir + "/full/fold.stderr");
        st.fold_s = now_s() - t_fold;
        const std::string full_index = outdir + "/index";
        const double t_full = now_s();
        AssemblyProfile aprof;
        write_full_container(full_index, ccodes, sa_stride, codes.n, fragment_paths,
                             chi_paths, outdir + "/full/chi-union", grant,
                             outdir + "/full/trailer", concat_lanes, aprof);
        assembled_runs = aprof.runs;
        check(assembled_runs == run_prefix, "fragment/wire total run disagreement");
        st.concat_blocks = aprof.blocks;
        st.concat_max_queue = aprof.max_queue;
        st.concat_lanes = aprof.lanes;
        st.concat_encode_s = aprof.encode_s;
        st.concat_wait_s = aprof.wait_s;
        st.concat_ingest_s = aprof.ingest_s;
        st.concat_drain_s = aprof.drain_s;
        st.concat_finalize_s = aprof.m1_dir_s;
        st.concat_sample_s = aprof.ingest_m11_s + aprof.ingest_m12_s + aprof.ingest_m13_s +
            aprof.m11_s + aprof.m12_s + aprof.m13_header_s + aprof.m13_entries_s;
        print_assembly_profile(aprof);
        st.full_s = now_s() - t_full;
        bool full_same = false;
        const double t_full_compare = now_s();
        if (!canonical.empty()) {
            const std::vector<u8> ca = read_file(canonical), cb = read_file(full_index);
            full_same = ca.size() == cb.size() &&
                        (ca.empty() || std::memcmp(ca.data(), cb.data(), ca.size()) == 0);
            auto member_map = [&](const std::vector<u8>& f, const std::string& path) {
                check(f.size() >= 64 && !std::memcmp(f.data(), "SXI2", 4),
                      path + ": full compare header");
                const u64 count = get_le(f.data() + 32, 4), length = get_le(f.data() + 40, 8);
                check(length == f.size() && length >= 40 * count,
                      path + ": full compare directory");
                const u64 dir = length - 40 * count;
                std::map<u32,std::pair<u64,u64>> out;
                for (u64 i = 0; i < count; ++i) {
                    const u8* d = f.data() + dir + 40 * i;
                    const u32 id = u32(get_le(d, 4));
                    const u64 off = get_le(d + 8, 8), bytes = get_le(d + 16, 8);
                    check(off <= length && bytes <= length - off,
                          path + ": full compare member bounds");
                    out[id] = {off, bytes};
                }
                return out;
            };
            const auto ma = member_map(ca, canonical), mb = member_map(cb, full_index);
            for (u32 id : {5u,20u,15u}) {
                const auto ia = ma.find(id), ib = mb.find(id);
                check(ia != ma.end() && ib != mb.end(), "full compare member missing");
                const bool same = ia->second.second == ib->second.second &&
                    (ia->second.second == 0 ||
                     std::memcmp(ca.data() + ia->second.first,
                                 cb.data() + ib->second.first,
                                 ia->second.second) == 0);
                std::fprintf(stderr,
                    "BOUNDARY_FULL_MEMBER_CMP m%u equal=%d canonical_bytes=%zu full_bytes=%zu\n",
                    id, int(same), size_t(ia->second.second), size_t(ib->second.second));
                check(same, "full context/chi member differs from canonical");
            }
            check(full_same, "full container differs from canonical");
        }
        st.full_compare_s = now_s() - t_full_compare;
        std::fprintf(stderr,
            "BOUNDARY_FULL_PASS ranges=%llu bytes=%llu canonical_cmp=%d chi_bytes=%llu "
            "tail_bytes=%llu group_bytes=%llu fold_s=%.6f full_s=%.6f "
            "context_lookup=%s context_solution=%s\n",
            (unsigned long long)range_count,
            (unsigned long long)std::filesystem::file_size(full_index),
            int(full_same), (unsigned long long)st.chi_bytes,
            (unsigned long long)st.tail_bytes, (unsigned long long)st.group_bytes,
            st.fold_s, st.full_s,
            row_sideband_enabled() ? "sideband" : "direct",
            row_sideband_enabled() ? "sideband_exact" : "INCOMPLETE");
    }
    const double wall = now_s() - t_begin;
    if (fused) std::fprintf(stderr,
        "BOUNDARY_FUSED_PASS ranges=%llu row_expansions_per_range=1 rows=%llu\n",
        (unsigned long long)range_count, (unsigned long long)codes.n);
    std::fprintf(stderr,
        "BOUNDARY_INTEGRATION_PASS ranges=%llu jobs=%llu rows=%llu runs=%llu "
        "route_builds=%llu edge_jobs=%llu edge_rows=%llu wires_jobs=%llu wires_rows=%llu "
        "fragment_jobs=%llu fragment_rows=%llu fragment_bytes=%llu wire_bytes=%llu "
        "carry_bytes=%llu plan_bytes=%llu job_dir_bytes=%llu route_s=%.6f boundary_s=%.6f "
        "wires_s=%.6f wires_scan_s=%.6f lane_prepare_s=%.6f prefix_s=%.6f "
        "fragment_s=%.6f assemble_s=%.6f fold_s=%.6f full_s=%.6f "
        "chi_bytes=%llu tail_bytes=%llu "
        "group_bytes=%llu wall_s=%.6f cpu_s=%.6f maxrss_kib=%ld "
        "concat_blocks=%llu concat_lanes=%d concat_encode_s=%.6f "
        "concat_wait_s=%.6f concat_max_queue=%llu "
        "slice_desc=%llu slice_marks=%llu slice_emit=%llu "
        "slice_successor_probes=%llu slice_run_probes=%llu slice_run_ranks=%llu "
        "slice_seed_rows=%llu slice_seed_desc=%llu "
        "slice_index_builds=%llu slice_index_rows=%llu slice_index_marks=%llu "
        "slice_index_bytes=%llu "
        "mode=%s scaling_claim=0 lanes=%llu row_expansions=%llu\n",
        (unsigned long long)st.ranges, (unsigned long long)st.jobs,
        (unsigned long long)codes.n, (unsigned long long)assembled_runs,
        (unsigned long long)st.route_builds, (unsigned long long)st.edge_jobs,
        (unsigned long long)st.edge_rows, (unsigned long long)st.wires_jobs,
        (unsigned long long)st.wires_rows, (unsigned long long)st.fragment_jobs,
        (unsigned long long)st.fragment_rows, (unsigned long long)st.fragment_bytes,
        (unsigned long long)st.wire_bytes, (unsigned long long)st.carry_bytes,
        (unsigned long long)st.plan_bytes, (unsigned long long)st.job_dir_bytes,
        st.route_s, st.boundary_s, st.wires_s, st.wires_scan_s,
        st.lane_prepare_s, st.prefix_s, st.fragment_s, st.assemble_s,
        st.fold_s, st.full_s, (unsigned long long)st.chi_bytes,
        (unsigned long long)st.tail_bytes, (unsigned long long)st.group_bytes,
        wall, cpu_s() - cpu_begin, maxrss_kib(),
        (unsigned long long)st.concat_blocks, st.concat_lanes,
        st.concat_encode_s, st.concat_wait_s,
        (unsigned long long)st.concat_max_queue,
        (unsigned long long)st.slice_desc, (unsigned long long)st.slice_marks,
        (unsigned long long)st.slice_emit,
        (unsigned long long)st.slice_successor_probes,
        (unsigned long long)st.slice_run_probes,
        (unsigned long long)st.slice_run_ranks,
        (unsigned long long)st.slice_seed_rows,
        (unsigned long long)st.slice_seed_desc,
        (unsigned long long)st.slice_index_builds,
        (unsigned long long)st.slice_index_rows,
        (unsigned long long)st.slice_index_marks,
        (unsigned long long)st.slice_index_bytes,
        fused ? "fused-sequential-one-pass" :
            (local_wires ? "local-wires-two-pass-parallel" :
             (st.lanes > 1 ? "lane-parallel" : "sequential-range-scans")),
        (unsigned long long)st.lanes, (unsigned long long)st.row_expansions);
    const double residual = wall - st.route_s - st.boundary_s - st.wires_s -
        st.fragment_s - st.assemble_s - st.fold_s - st.full_s -
        st.section_compare_s - st.full_compare_s;
    std::fprintf(stderr,
        "BOUNDARY_ROUTE_PROFILE view_s=%.6f census_s=%.6f plan_s=%.6f encode_s=%.6f "
        "fsync_s=%.6f other_s=%.6f route_s=%.6f route_cpu_s=%.6f workers=%llu\n",
        st.route_view_s, st.route_census_s, st.route_plan_s, st.route_encode_s,
        st.route_fsync_s, st.route_other_s, st.route_s, st.route_cpu_s,
        (unsigned long long)workers);
    std::fprintf(stderr,
        "BOUNDARY_CONCAT_PROFILE ingest_s=%.6f drain_s=%.6f finalize_s=%.6f "
        "sample_s=%.6f encode_sum_s=%.6f wait_sum_s=%.6f blocks=%llu lanes=%d queue=%llu\n",
        st.concat_ingest_s, st.concat_drain_s, st.concat_finalize_s,
        st.concat_sample_s, st.concat_encode_s, st.concat_wait_s,
        (unsigned long long)st.concat_blocks, st.concat_lanes,
        (unsigned long long)st.concat_max_queue);
    std::fprintf(stderr,
        "BOUNDARY_VERIFY_PROFILE section_compare_s=%.6f full_compare_s=%.6f residual_s=%.6f\n",
        st.section_compare_s, st.full_compare_s, residual);
    std::fprintf(stderr,
        "BOUNDARY_LANE_CPU wires_lane_cpu_s=%.6f replay_lane_cpu_s=%.6f "
        "wires_scan_s=%.6f replay_s=%.6f lanes=%llu\n",
        st.wires_lane_cpu_s, st.replay_lane_cpu_s, st.wires_scan_s,
        st.fragment_s, (unsigned long long)st.lanes);
    return 0;
}

static int test_full_writer(const std::string& out, const std::string& canonical,
                             const std::string& frag_dir, const std::string& hist,
                             const std::string& trailer,
                             const std::vector<std::string>& chi_paths) {
    std::vector<std::pair<u64,std::string>> fps;
    for (const auto& e : std::filesystem::directory_iterator(frag_dir)) {
        const std::string name = e.path().filename().string();
        if (name.rfind("frag.", 0) == 0)
            fps.push_back({std::stoull(name.substr(5)), e.path().string()});
    }
    std::sort(fps.begin(), fps.end());
    std::vector<std::string> paths;
    for (const auto& p : fps) paths.push_back(p.second);
    check(!paths.empty(), "no test fragments");
    const CorpusCodes codes(hist);
    const unsigned stride = pf_sa_stride();
    AssemblyProfile prof;
    write_full_container(out, codes, stride, codes.n, paths, chi_paths,
                         out + ".chi-union", 1ull << 30, trailer, 4, prof);
    print_assembly_profile(prof);
    const bool same = same_file(out, canonical);
    std::fprintf(stderr, "TEST_FULL_WRITER same=%d out=%s canonical=%s\n",
                 int(same), out.c_str(), canonical.c_str());
    check(same, "test full writer differs from canonical");
    return 0;
}

} // namespace bf

namespace bf {

struct FragPlan {
    u64 n = 0, m = 0, jobs = 0, ranges = 0, target = 0;
    u64 workers = 0, grant = 0, cap = 0;
    std::vector<RangePlan> r;
};

static void save_frag_plan(const std::string& path, const FragPlan& p) {
    std::string s = "XSAFRAGPLAN1\n";
    s += "H " + num(p.n) + " " + num(p.m) + " " + num(p.jobs) + " " +
         num(p.ranges) + " " + num(p.target) + " " + num(p.workers) + " " +
         num(p.grant) + " " + num(p.cap) + "\n";
    for (size_t g = 0; g < p.r.size(); ++g) {
        const auto& x = p.r[g];
        s += "R " + num(g) + " " + num(x.j0) + " " + num(x.j1) + " " +
             num(x.row_base) + " " + num(x.row_end) + " " + num(x.rows) + " " +
             num(x.first_lo) + " " + num(x.last_hi) + " " +
             num(x.prev_in.p) + " " + num(x.prev_in.len) + " " +
             num(x.prev_in.terminal ? 1 : 0) + " " +
             num(x.start_open ? 1 : 0) + " " + num(x.end_open ? 1 : 0) + " " +
             num(x.first_run) + " " + num(x.runs) + "\n";
    }
    write_file(path, s.data(), s.size());
}

static FragPlan load_frag_plan(const std::string& path) {
    std::ifstream in(path);
    check(bool(in), "open plan " + path);
    std::string magic;
    std::getline(in, magic);
    check(magic == "XSAFRAGPLAN1", path + ": plan magic");
    std::string line;
    check(bool(std::getline(in, line)), path + ": plan header missing");
    std::istringstream hs(line);
    std::string htag;
    FragPlan p;
    hs >> htag >> p.n >> p.m >> p.jobs >> p.ranges >> p.target >> p.workers >> p.grant >> p.cap;
    check(htag == "H" && !hs.fail() && p.ranges > 0 && p.ranges <= (1ull << 20),
          path + ": plan header");
    p.r.resize(size_t(p.ranges));
    for (size_t g = 0; g < p.r.size(); ++g) {
        check(bool(std::getline(in, line)), path + ": plan range missing");
        std::istringstream rs(line);
        std::string rtag; u64 gg, j0, j1, rb, re, rows, fl, lh, pp, pl, pt, so, eo, fr, rr;
        rs >> rtag >> gg >> j0 >> j1 >> rb >> re >> rows >> fl >> lh >> pp >> pl >> pt >> so >> eo >> fr >> rr;
        check(rtag == "R" && gg == g && !rs.fail(), path + ": plan range row");
        auto& x = p.r[g];
        x.j0 = j0; x.j1 = j1; x.row_base = rb; x.row_end = re; x.rows = rows;
        x.first_lo = fl; x.last_hi = lh;
        x.prev_in = finiteemit::Span{pp, pl, pt != 0};
        x.start_open = so != 0; x.end_open = eo != 0;
        x.first_run = fr; x.runs = rr;
    }
    check(!std::getline(in, line), path + ": trailing plan lines");
    return p;
}

static void set_plan_target(const FragPlan& p) {
    setenv("RANGE_NATIVE_PLAN_TARGET", num(p.target).c_str(), 1);
}

static void plan_with_engine(rn::Engine& e, u64 requested_ranges, u64 workers, u64 grant,
                              u64 cap, u64 target, const std::string& plan_path) {
    const u64 jobs = e.emit->plan.jobs.size();
    check(jobs > 0, "route has no jobs");
    const u64 ranges = std::max<u64>(1, std::min<u64>(requested_ranges, jobs));
    const double t_plan0 = now_s();
    EdgeCache edges(e);
    u64 search_jobs = 0;
    auto bounds = choose_boundaries(e, ranges, edges, search_jobs, -1, -1);
    auto rr = make_ranges(e, ranges, bounds);
    const double plan_s = now_s() - t_plan0;
    FragPlan p;
    p.n = e.n + 1; p.m = e.m; p.jobs = jobs; p.ranges = ranges;
    p.target = target; p.workers = workers; p.grant = grant; p.cap = cap;
    p.r.assign(rr.begin(), rr.end());
    save_frag_plan(plan_path, p);
    std::fprintf(stderr,
        "RANGE_FRAG_PLAN_PHASES plan_s=%.6f edge_jobs=%llu edge_rows=%llu edge_peeks=%llu "
        "slice_index_builds=%llu slice_index_rows=%llu slice_index_marks=%llu "
        "slice_index_bytes=%llu jobs=%llu ranges=%llu requested=%llu target=%llu "
        "parallel_workers=%llu parallel_probes=%llu max_in_flight=%llu\n",
        plan_s, (unsigned long long)edges.scans, (unsigned long long)edges.rows,
        (unsigned long long)edges.last_peeks, (unsigned long long)edges.run_index_builds,
        (unsigned long long)edges.run_index_rows, (unsigned long long)edges.run_index_marks,
        (unsigned long long)edges.run_index_bytes, (unsigned long long)jobs,
        (unsigned long long)ranges, (unsigned long long)requested_ranges,
        (unsigned long long)target,
        (unsigned long long)edges.last_span_workers,
        (unsigned long long)edges.last_span_probes,
        (unsigned long long)edges.last_span_max_in_flight);
    std::fprintf(stderr, "RANGE_FRAG_PLAN n=%llu m=%llu jobs=%llu ranges=%llu requested=%llu target=%llu\n",
                 (unsigned long long)p.n, (unsigned long long)p.m,
                 (unsigned long long)p.jobs, (unsigned long long)p.ranges,
                 (unsigned long long)requested_ranges, (unsigned long long)p.target);
}

static void frag_plan(const std::string& raw, const std::string& cols,
                      u64 workers, u64 grant, u64 cap, u64 ranges,
                      u64 target, const std::string& plan_path) {
    check(ranges >= 1 && workers && grant && cap && target, "fragment plan geometry");
    setenv("RANGE_NATIVE_PLAN_TARGET", num(target).c_str(), 1);
    if (!std::getenv("RANGE_NATIVE_POSTINGS"))
        setenv("RANGE_NATIVE_POSTINGS", (plan_path + ".postings").c_str(), 1);
    setenv("BOUNDARY_FAST_EDGES", "1", 1);
    rn::Engine e(raw, cols, workers, grant, cap, true);
    plan_with_engine(e, ranges, workers, grant, cap, target, plan_path);
}

static void wires_with_engine(rn::Engine& e, const std::string& cols,
                               u64 workers, u64 grant, u64 cap, u64 lanes,
                               FragPlan p, const std::string& workdir,
                               const std::string& ranges_path) {
    check(e.n + 1 == p.n && e.m == p.m && e.emit->plan.jobs.size() == p.jobs,
          "fragment wires view/plan mismatch");
    const rangesummary::CodeMap codes(cols + "/histogram");
    const bool local_wires = true;
    (void)local_wires;
    const RepairLedgerMode ledger_mode = repair_ledger_mode();
    RepairLedger ledger;
    std::vector<RangePlan> ranges = p.r;
    std::vector<CarryIn> carry_in(ranges.size());
    std::vector<GroupCarry> full_carries(ranges.size());
    double lane_prepare_s = 0, wires_lane_cpu_s = 0;
    const double wires_t0 = now_s();
    auto scans = scan_local_wires(e, codes, ranges, int(lanes), workers, grant,
                                  lane_prepare_s, wires_lane_cpu_s);
    const double wires_s = now_s() - wires_t0;
    std::vector<std::array<u64,4>> all_fixes;
    u64 carry_checks = 0, open_carry_checks = 0, run_prefix = 0;
    compose_local_wires(scans, codes, ranges, carry_in, full_carries, true,
                        all_fixes, run_prefix, carry_checks, open_carry_checks,
                        &ledger, ledger_mode);
    log_repair_ledger("wires", ledger, ledger_mode);
    for (u64 g = 0; g < p.ranges; ++g) {
        save_local_wires(workdir + "/wires/local." + num(g), scans[g]);
        write_compact_carry(workdir + "/carries/carry." + num(g), g,
                            ranges[g].row_base, ranges[g].rows, carry_in[g]);
    }
    p.r = ranges;
    save_frag_plan(ranges_path, p);
    SliceWork totals;
    for (u64 g = 0; g < p.ranges; ++g) totals.add(scans[g].slice);
    std::fprintf(stderr, "RANGE_FRAG_WIRES ranges=%llu runs=%llu fresh=%llu open=%llu wires_s=%.6f lane_prepare_s=%.6f order_calls=%llu order_desc=%llu expand_rows=%llu order_s=%.6f expand_s=%.6f\n",
                 (unsigned long long)p.ranges, (unsigned long long)run_prefix,
                 (unsigned long long)carry_checks, (unsigned long long)open_carry_checks,
                 wires_s, lane_prepare_s,
                 (unsigned long long)totals.order_calls,
                 (unsigned long long)totals.order_desc,
                 (unsigned long long)totals.expand_rows,
                 totals.order_s, totals.expand_s);
}

static void frag_wires(const std::string& raw, const std::string& cols,
                       u64 workers, u64 grant, u64 cap, u64 lanes,
                       const std::string& plan_path, const std::string& workdir,
                       const std::string& ranges_path) {
    FragPlan p = load_frag_plan(plan_path);
    check(p.workers == workers && p.grant == grant && p.cap == cap,
          "fragment wires geometry differs from plan");
    set_plan_target(p);
    std::filesystem::create_directories(workdir + "/wires");
    std::filesystem::create_directories(workdir + "/carries");
    std::filesystem::create_directories(workdir + "/state");
    if (!std::getenv("RANGE_NATIVE_POSTINGS"))
        setenv("RANGE_NATIVE_POSTINGS", (workdir + "/state/postings.wires").c_str(), 1);
    rn::Engine e(raw, cols, workers, grant, cap, true);
    wires_with_engine(e, cols, workers, grant, cap, lanes, p, workdir, ranges_path);
}

static void emit_ranges_with_engine(rn::Engine& e, const std::string& raw,
                                    const std::string& cols, const std::string& map,
                                    u64 workers, u64 grant,
                                    u64 cap, u64 lanes,
                                    const std::vector<RangePlan>& ranges,
                                    const std::string& workdir,
                                    const std::string& xsa_finish_path,
                                    const std::string& xsa_path,
                                    const std::vector<u64>& ids,
                                    DirectM1Stream* direct = nullptr) {
    const rangesummary::CodeMap codes(cols + "/histogram");
    const CorpusCodes ccodes(cols + "/histogram");
    const unsigned sa_stride = pf_sa_stride();
    std::filesystem::create_directories(workdir + "/fragments");
    std::filesystem::create_directories(workdir + "/full");
    std::filesystem::create_directories(workdir + "/state");
    FullConfig full;
    full.enabled = true; full.map = map;
    full.xsa_finish = xsa_finish_path; full.xsa = xsa_path;
    if (ids.empty()) return;
    // The run stage consumes only the compact per-band carry (carries/carry.<g>)
    // and the append-only repair ledger.  Rebuild the exact GroupCarry state
    // and ledger from the frozen plan + independent local Wires scans; the
    // compact per-band carry read from disk is checked against the replay.
    const RepairLedgerMode emit_ledger_mode = repair_ledger_mode();
    std::vector<RangePlan> replay_ranges = ranges;
    double replay_prep_s = 0, replay_cpu_s = 0;
    const int replay_lanes = int(std::max<u64>(1, std::min<u64>(lanes, ranges.size())));
    std::vector<LocalWireSummary> scans = scan_local_wires(
        e, codes, replay_ranges, replay_lanes, workers, grant,
        replay_prep_s, replay_cpu_s);
    std::vector<CarryIn> replay_carry_in(ranges.size());
    std::vector<GroupCarry> replay_full_carries(ranges.size());
    std::vector<std::array<u64,4>> replay_all_fixes;
    RepairLedger replay_ledger;
    u64 replay_run_prefix = 0, carry_checks = 0, open_carry_checks = 0;
    compose_local_wires(scans, codes, replay_ranges, replay_carry_in,
                        replay_full_carries, true, replay_all_fixes, replay_run_prefix,
                        carry_checks, open_carry_checks, &replay_ledger,
                        emit_ledger_mode);
    if (!ranges.empty())
        check(replay_run_prefix == ranges.back().first_run + ranges.back().runs,
              "run ledger replay total run count differs from frozen ranges");
    for (u64 g = 0; g < ranges.size(); ++g) {
        check(replay_ranges[g].first_run == ranges[g].first_run &&
              replay_ranges[g].runs == ranges[g].runs &&
              replay_ranges[g].start_open == ranges[g].start_open &&
              replay_ranges[g].end_open == ranges[g].end_open,
              "run ledger replay range state differs from frozen plan at range " + num(g));
        check(replay_full_carries[g].ledger_compact,
              "run ledger replay produced a non-compact carry at range " + num(g));
    }
    // Cost-aware dispatch (longest expected range first): range work scales
    // with rows and with the descriptors that must be ordered/expanded.  When
    // the ordered m1 emitter owns the fragments, dispatch lexically so the
    // contiguous range prefix is always claimed by an unblocked worker and the
    // bounded reorder window/credit can never deadlock.
    std::vector<u64> order = ids;
    if (direct) {
        std::sort(order.begin(), order.end());
    } else {
        std::vector<double> cost(ranges.size(), 0);
        for (u64 g : ids) {
            u64 d = 0;
            for (u64 j = ranges[g].j0; j < ranges[g].j1; ++j)
                d += e.emit->plan.jobs[j].d;
            cost[g] = double(ranges[g].rows) + double(d);
        }
        std::sort(order.begin(), order.end(), [&](u64 a, u64 b) {
            if (cost[a] != cost[b]) return cost[a] > cost[b];
            return a < b;
        });
    }
    const double run_t0 = now_s();
    u64 nlanes = std::max<u64>(1, std::min<u64>(lanes, order.size()));
    std::atomic<size_t> next{0};
    std::vector<std::exception_ptr> errs(nlanes);
    std::atomic<size_t> failed{0};
    std::mutex err_mu, stats_mu;
    SliceWork totals;
    u64 total_rows = 0;
    auto shared_markers = std::make_shared<finiteemit::MarkerPool>(
        std::min<u64>(e.plan_slots, finiteemit::GROUP_MARKER_MAX_SLOTS_PER_LANE), nlanes);
    auto work = [&](size_t lane) {
        SliceWork lane_work;
        u64 lane_rows = 0;
        try {
            rn::LaneEngine le(*e.ix, *e.view, workers, grant, e.plan_slots, e.posting_ram,
                              shared_markers, u64(lane));
            while (!failed.load(std::memory_order_relaxed)) {
                size_t i = next.fetch_add(1, std::memory_order_relaxed);
                if (i >= order.size()) break;
                u64 g = order[i];
                check(g < ranges.size(), "fragment range id");
                const RangePlan& r = ranges[g];
                std::string cp = workdir + "/carries/carry." + num(g);
                CarryIn in = read_compact_carry(cp, g, r.row_base, r.rows);
                check(same_carry_in(in, replay_carry_in[g]),
                      "run compact carry " + cp + " differs from append-only ledger replay");
                const GroupCarry& gc = replay_full_carries[g];
                EmitRangeResult res = emit_range_one(le, &e, codes, ccodes, sa_stride, g,
                    raw, cols + "/histogram", r, in, full, workdir, gc, codes.n,
                    nullptr, &replay_ledger, emit_ledger_mode);
                write_range_fragment(res.frag, g, workdir, direct);
                lane_work.add(res.slice);
                lane_rows += res.rows;
                std::fprintf(stderr, "RANGE_FRAG_RANGE g=%llu rows=%llu chi_bytes=%llu tail_bytes=%llu group_bytes=%llu wall_s=%.6f end_s=%.6f\n",
                             (unsigned long long)g, (unsigned long long)res.rows,
                             (unsigned long long)res.chi_bytes,
                             (unsigned long long)res.tail_bytes,
                             (unsigned long long)res.group_bytes, res.wall, now_s());
            }
        } catch (...) {
            failed.store(1);
            std::lock_guard<std::mutex> lock(err_mu);
            errs[lane] = std::current_exception();
        }
        std::lock_guard<std::mutex> lock(stats_mu);
        totals.add(lane_work);
        total_rows += lane_rows;
    };
    std::vector<std::thread> pool;
    for (size_t t = 0; t < nlanes; ++t) pool.emplace_back(work, t);
    for (auto& th : pool) th.join();
    for (const auto& ex : errs) if (ex) std::rethrow_exception(ex);
    std::fprintf(stderr,
                 "RANGE_FRAG_RUN ranges=%zu lanes=%llu rows=%llu order_calls=%llu order_desc=%llu expand_rows=%llu order_s=%.6f expand_s=%.6f wall_s=%.6f\n",
                 order.size(), (unsigned long long)nlanes, (unsigned long long)total_rows,
                 (unsigned long long)totals.order_calls,
                 (unsigned long long)totals.order_desc,
                 (unsigned long long)totals.expand_rows,
                 totals.order_s, totals.expand_s, now_s() - run_t0);
}

// Retained single-sort production schedule.  Each range's jobs are ordered
// once into a lane's arena (bounded by that lane's plan slots), the local Wires
// summary is computed from the same row expansion, and the ordered slots stay
// in the lane until the range's exact carry exists.  The replay pass then
// expands the same rows from those retained slots: no second descriptor
// gather, no second radix sort.  Work is batched over a prefix of ranges so the
// aggregate retained descriptors never exceed the existing per-lane arenas.
// Ranges whose descriptors exceed one lane arena fall back to the ordinary
// two-pass path (their replay is left to the run stage).
struct OverlapEmitSummary {
    bool active = false;
    u64 ranges = 0, rows = 0, order_calls = 0, order_desc = 0, expand_rows = 0;
    double order_s = 0, expand_s = 0, wall_s = 0;
};

static std::vector<bool> wires_and_replay_with_engine(
        rn::Engine& e, const std::string& raw, const std::string& cols,
        const std::string& map, u64 workers, u64 grant, u64 cap, u64 lanes,
        FragPlan p, const std::string& workdir, const std::string& ranges_path,
        const std::string& xsa_finish_path, const std::string& xsa_path,
        OverlapEmitSummary* overlap_out = nullptr,
        DirectM1Session* direct_session = nullptr) {
    check(e.n + 1 == p.n && e.m == p.m && e.emit->plan.jobs.size() == p.jobs,
          "fragment wires view/plan mismatch");
    const u64 K = p.ranges;
    std::vector<u8> prod(static_cast<size_t>(K), 0);
#ifdef ONE_EXPANSION_PROTOTYPE
    // W40-W43 fused env prototypes remain OFF/refused under the default wide
    // policy (wide_lane_decl refuses the fused env conflict by name).
    const bool fused_single = one_expansion::env_enabled("ONE_EXPANSION_FUSED_OVERSIZE") && K == 1;
    const bool fused_multi = one_expansion::env_enabled("ONE_EXPANSION_FUSED_MULTIRANGE") &&
        fused_multirange_supported(e, p.r);
    // Carry-ordered fused ranges run one at a time, so their intra-range wave
    // uses the expansion lane budget (workers x expand-lanes) instead of
    // clamping the pool to K.
    const u64 fused_team = std::max<u64>(1, std::min<u64>(workers, lanes));
    const u64 nlanes_req = fused_multi ? fused_team : K;
#else
    const bool fused_single = false;
    const bool fused_multi = false;
    const u64 nlanes_req = K;
#endif
    const u64 nlanes = std::max<u64>(1, std::min<u64>(lanes, nlanes_req));
    if (nlanes <= 1 && !fused_single && !fused_multi) {
        // Single-lane geometry is the sequential carry chain already covered by
        // the original path; keep it unchanged.
        wires_with_engine(e, cols, workers, grant, cap, lanes, p, workdir, ranges_path);
        return std::vector<bool>(static_cast<size_t>(K), false);
    }
    const double t_all0 = now_s();
    double lane_prepare_s = 0, oversize_scan_s = 0, retained_scan_s = 0;
    double compose_s = 0, replay_s = 0, save_s = 0;
    std::filesystem::create_directories(workdir + "/wires");
    std::filesystem::create_directories(workdir + "/carries");
    std::filesystem::create_directories(workdir + "/fragments");
    std::filesystem::create_directories(workdir + "/full");
    std::filesystem::create_directories(workdir + "/state");
    const rangesummary::CodeMap codes(cols + "/histogram");
    const CorpusCodes ccodes(cols + "/histogram");
    const unsigned sa_stride = pf_sa_stride();
    FullConfig full;
    full.enabled = true; full.map = map;
    full.xsa_finish = xsa_finish_path; full.xsa = xsa_path;
    std::vector<RangePlan> ranges = p.r;
    std::vector<u64> load(static_cast<size_t>(K), 0);
    std::vector<double> cost(static_cast<size_t>(K), 0);
    for (u64 g = 0; g < K; ++g) {
        u64 d = 0;
        for (u64 j = ranges[g].j0; j < ranges[g].j1; ++j)
            d += e.emit->plan.jobs[j].d;
        load[g] = d;
        cost[g] = double(ranges[g].rows) + double(d);
    }
    const u64 slot_cap = e.plan_slots;
    const char* direct_env = std::getenv("XSA_RANGE_DIRECT_M1_TMP");
    const std::string direct_tmp = direct_env ? std::string(direct_env) : std::string();
    std::unique_ptr<DirectM1Stream> direct;
    auto start_direct = [&](const std::vector<u8>* deferred_mask) -> DirectM1Stream* {
        if (direct_tmp.empty()) return nullptr;
        if (direct_session)
            return direct_session->begin(direct_tmp, workdir, ccodes.freq, K, deferred_mask);
        if (!direct) {
            direct = std::make_unique<DirectM1Stream>(direct_tmp, workdir, ccodes.freq, K,
                                                      deferred_mask);
        }
        return direct.get();
    };
    auto finish_direct = [&]() {
        DirectM1Stream* s = direct_session ? direct_session->stream.get() : direct.get();
        if (!s) return;
        const u64 runs_total = ranges.empty() ? 0 :
            ranges.back().first_run + ranges.back().runs;
        const DirectM1Stats st = s->finish(runs_total);
        log_direct_m1(st);
        if (direct_session) {
            direct_session->finished = true;
            direct_session->mixed = false;
            direct_session->deferred_ranges = 0;
            direct_session->stream.reset();
        } else {
            direct.reset();
        }
    };
#ifdef ONE_EXPANSION_PROTOTYPE
    const bool oe_enabled = true; // unconditional production grid path (W56)
    // The supported single cold-carry fused range derives Wires from its one
    // row expansion, so the descriptor-grid certificate is not needed at all.
    const bool fused_row_planned = (fused_single && K == 1 && load[0] > slot_cap &&
        fused_oversize_range_supported(*e.emit, slot_cap, ranges[0])) || fused_multi;
    std::unique_ptr<one_expansion::Cert> oe_cert;
    std::vector<u64> oe_m11_expected;
    bool oe_expected_valid = false;
    if (oe_enabled && !fused_row_planned) {
        const u64 cert_threads = wires_run_overlap::cert_threads_for(nlanes);
        double cert_wall_s = 0;
        oe_cert = std::make_unique<one_expansion::Cert>(
            one_expansion::build_cert_parallel(*e.view, codes, e.m, cert_threads,
                                               &cert_wall_s));
        if (cert_threads > 1)
            std::fprintf(stderr,
                "PFP_WIRES_RUN_CERT parallel=1 threads=%llu wall_s=%.6f cpu_s=%.6f "
                "ops=%llu after_head=%llu bytes=%llu\n",
                (unsigned long long)cert_threads, cert_wall_s, oe_cert->cpu,
                (unsigned long long)oe_cert->ops,
                (unsigned long long)oe_cert->build_after_head,
                (unsigned long long)oe_cert->bytes);
        std::fprintf(stderr,
            "ONE_EXPANSION_GRID_CERT ops=%llu after_head=%llu bytes=%llu cpu_s=%.6f\n",
            (unsigned long long)oe_cert->ops, (unsigned long long)oe_cert->build_after_head,
            (unsigned long long)oe_cert->bytes, oe_cert->cpu);
    }
#endif

    std::vector<LocalWireSummary> scans(static_cast<size_t>(K));
    std::vector<CarryIn> carry_in;
    std::vector<GroupCarry> full_carries;
    const RepairLedgerMode ledger_mode = repair_ledger_mode();
    LocalWireComposer composer(scans, codes, ranges, carry_in, full_carries, true, ledger_mode);
    wires_run_overlap::Policy overlap_policy;
    bool overlap_stream = false;
#ifdef ONE_EXPANSION_PROTOTYPE
    if (oe_enabled && !fused_single && !fused_multi) {
        overlap_policy = wires_run_overlap::policy(K, nlanes);
        bool all_oversize = true;
        for (u64 g = 0; g < K; ++g)
            if (load[g] <= slot_cap) { all_oversize = false; break; }
        if (!all_oversize) {
            std::fprintf(stderr,
                "PFP_WIRES_RUN_FALLBACK reason=nonoversize ranges=%llu lanes=%llu\n",
                (unsigned long long)K, (unsigned long long)nlanes);
        } else {
            bool supported = true;
            for (u64 g = 0; g < K && supported; ++g) {
                const auto& rp = ranges[g];
                for (u64 j = rp.j0; j < rp.j1; ++j) {
                    const auto& job = e.emit->plan.jobs[j];
                    const u64 lo = j == rp.j0 ? rp.first_lo : 0;
                    const u64 hi = j + 1 == rp.j1 && rp.last_hi != ~0ull
                        ? rp.last_hi : job.rows;
                    if (lo != 0 || hi != job.rows || job.exact || job.d == 0 ||
                        job.d > slot_cap) {
                        supported = false;
                        break;
                    }
                }
            }
            if (supported) {
                overlap_stream = true;
            } else {
                std::fprintf(stderr,
                    "PFP_WIRES_RUN_FALLBACK reason=unsupported_range ranges=%llu lanes=%llu\n",
                    (unsigned long long)K, (unsigned long long)nlanes);
            }
        }
        std::fprintf(stderr,
            "PFP_WIRES_RUN_POLICY version=1 schedule=%s lanes=%llu ranges=%llu "
            "ready_credit=%llu scan_window=%llu cert_threads=%llu stream=%d "
            "bounded_queue=1 default_activation=ACTIVE\n",
            wires_run_overlap::schedule_name(overlap_policy.schedule),
            (unsigned long long)nlanes, (unsigned long long)K,
            (unsigned long long)overlap_policy.ready_credit,
            (unsigned long long)overlap_policy.scan_window,
            (unsigned long long)overlap_policy.cert_threads, int(overlap_stream));
    }
#endif
    {
        const U marks_win = route64::narrow(finiteemit::Marks::bytes(std::min<u64>(e.m, slot_cap)));
        const U per_lane_arena = slot_cap * 2 * sizeof(finiteemit::Slot);
        // W115: the bounded 1-bit key-group marker is charged explicitly; the
        // per-lane worst case (min(slot_cap, 22,104,849) bits = 2,763,107 B)
        // must fit the declared 8 MiB LANE_MARGIN and the whole-pool cap.
        const U marker_lane_b = finiteemit::group_marker_bytes_lane(slot_cap);
        check(marker_lane_b <= finiteemit::GROUP_MARKER_MAX_BYTES_PER_LANE,
              "key-group marker per-lane cap");
        // Shared bit-addressed per-lane slices: lane_bits x nlanes bits must
        // fit the whole-pool 5,658,841,344-slot / 707,355,168 B cap exactly
        // (256 x 22,104,849 bits = 707,355,168 B; no per-lane byte rounding).
        const U marker_lane_bits = std::min<U>(slot_cap, finiteemit::GROUP_MARKER_MAX_SLOTS_PER_LANE);
        check(marker_lane_bits > 0 && nlanes <= finiteemit::GROUP_MARKER_MAX_SLOTS_POOL / marker_lane_bits,
              "key-group marker whole-pool cap");
        const U marker_pool_bytes = (nlanes * marker_lane_bits + 7) / 8;
        check(marker_pool_bytes <= finiteemit::GROUP_MARKER_MAX_BYTES_POOL,
              "key-group marker whole-pool cap");
        std::fprintf(stderr,
            "RANGE_NATIVE_POOL lanes=%llu slot_cap=%llu total_slot_capacity=%llu "
            "arena_bytes_per_lane=%llu total_arena_bytes=%llu "
            "marks_window_bytes_per_lane=%llu total_marks_window_bytes=%llu "
            "margin_bytes_per_lane=%llu total_margin_bytes=%llu posting_extent=%llu "
            "posting_ram=%llu grant_per_lane=%llu workers=%llu "
            "key_group_marker_bytes_per_lane=%llu total_key_group_marker_bytes=%llu "
            "key_group_marker_lane_slots=%llu "
            "key_group_marker_cap_bytes_per_lane=%llu key_group_marker_cap_bytes_pool=%llu\n",
            (unsigned long long)nlanes, (unsigned long long)slot_cap,
            (unsigned long long)(nlanes * slot_cap),
            (unsigned long long)per_lane_arena,
            (unsigned long long)(nlanes * per_lane_arena),
            (unsigned long long)marks_win,
            (unsigned long long)(nlanes * marks_win),
            (unsigned long long)finiteemit::Emit::LANE_MARGIN,
            (unsigned long long)(nlanes * finiteemit::Emit::LANE_MARGIN),
            (unsigned long long)e.ix->wire, (unsigned long long)e.posting_ram,
            (unsigned long long)grant, (unsigned long long)workers,
            (unsigned long long)marker_lane_b,
            (unsigned long long)marker_pool_bytes,
            (unsigned long long)marker_lane_bits,
            (unsigned long long)finiteemit::GROUP_MARKER_MAX_BYTES_PER_LANE,
            (unsigned long long)finiteemit::GROUP_MARKER_MAX_BYTES_POOL);
    }
    auto lane_marker_pool = std::make_shared<finiteemit::MarkerPool>(
        std::min<U>(slot_cap, finiteemit::GROUP_MARKER_MAX_SLOTS_PER_LANE), nlanes);
    std::vector<std::unique_ptr<rn::LaneEngine>> lane(nlanes);
    {
        const double t_prep = now_s();
        std::vector<std::exception_ptr> lerr(nlanes);
        std::vector<std::thread> lpool;
        for (u64 t = 0; t < nlanes; ++t) {
            lpool.emplace_back([&, t] {
                try {
                    lane[t] = std::make_unique<rn::LaneEngine>(*e.ix, *e.view, workers, grant,
                                                               e.plan_slots, e.posting_ram,
                                                               lane_marker_pool, t);
                } catch (...) { lerr[t] = std::current_exception(); }
            });
        }
        for (auto& th : lpool) th.join();
        for (const auto& ex : lerr) if (ex) std::rethrow_exception(ex);
        lane_prepare_s = now_s() - t_prep;
    }
    std::vector<u64> lane_used(nlanes, 0);
    std::vector<double> lane_cost(nlanes, 0);
    std::vector<u64> range_lane(static_cast<size_t>(K), ~0ull);
    std::vector<u64> range_base(static_cast<size_t>(K), 0);
    std::vector<std::vector<u64>> range_offsets(static_cast<size_t>(K));
    std::vector<u8> scanned(static_cast<size_t>(K), 0), composed(static_cast<size_t>(K), 0);
    std::vector<u8> retained(static_cast<size_t>(K), 0), replayed(static_cast<size_t>(K), 0);
    SliceWork pass1_work, replay_work;
    u64 retained_count = 0, oversize_count = 0, batches = 0, oversize_batches = 0, replay_rows = 0;
    u64 replayed_count = 0;
    u64 scan_cursor = 0, next_comp = 0;

#ifdef ONE_EXPANSION_PROTOTYPE
    if (overlap_stream) {
        // W62: job-level single-order run-grid phase pipeline.  Each job is
        // ordered once into a bounded slot pool, its descriptor grid supplies
        // the exact local/range Wires summary and run-grid phase without row
        // expansion, and the same ordered slots are expanded once into the
        // existing replay sink/fragment/chi/context contract.  Unsupported
        // shapes keep the explicit W49 overlap fallback below.
        bool job_pipeline_done = false;
        bool job_pipeline_ok = overlap_stream;
        const char* job_pipeline_fallback = "job_pipeline_capacity";
        if (job_pipeline_ok) {
            const u64 total_cap = nlanes > UINT64_MAX / e.plan_slots
                ? UINT64_MAX : nlanes * e.plan_slots;
            for (u64 g = 0; g < K && job_pipeline_ok; ++g) {
                u64 ld = 0;
                for (u64 j = ranges[size_t(g)].j0; j < ranges[size_t(g)].j1; ++j) {
                    const u64 d = e.emit->plan.jobs[j].d;
                    if (ld <= UINT64_MAX - d) ld += d;
                    else { ld = UINT64_MAX; break; }
                }
                if (ld > total_cap) job_pipeline_ok = false;
            }
        }
        if (job_pipeline_ok) {
            const std::string job_hist_path = cols + "/histogram";
            DirectM1Stream* dm = start_direct(nullptr);
            job_pipeline::JobOrderPipeline pipe(
                e, lane, nlanes, codes, ccodes, sa_stride, oe_cert.get(), raw,
                job_hist_path, workdir, ranges, scans, carry_in, full_carries,
                composer, full, codes.n, e.plan_slots,
                overlap_policy.ready_credit, overlap_policy.scan_window, prod, dm);
            job_pipeline::PipelineCounters pc = pipe.run();
            finish_direct();
            for (u64 g = 0; g < K; ++g) pass1_work.add(scans[size_t(g)].slice);
            oversize_count = K; retained_count = 0; replayed_count = 0;
            replay_rows = 0; batches = 1; oversize_batches = 1;
            for (u64 g = 0; g < K; ++g) {
                scanned[size_t(g)] = 1;
                composed[size_t(g)] = 1;
            }
            next_comp = K;
            oversize_scan_s = pc.wall_s;
            compose_s = pc.compose_s;
            replay_s = 0.0; retained_scan_s = 0.0;
            if (overlap_out) {
                overlap_out->active = true;
                overlap_out->ranges = K;
                overlap_out->rows = pc.rows;
                overlap_out->order_calls = 0;
                overlap_out->order_desc = 0;
                overlap_out->expand_rows = pc.expand_rows;
                overlap_out->order_s = 0.0;
                overlap_out->expand_s = pc.expand_s;
                overlap_out->wall_s = pc.wall_s;
            }
            std::fprintf(stderr,
                "RANGE_FRAG_JOB_PIPELINE jobs=%llu ranges=%llu order_calls=%llu "
                "order_desc=%llu expand_rows=%llu rows=%llu tiles=%llu order_s=%.6f "
                "grid_s=%.6f tile_plan_s=%.6f expand_s=%.6f sink_s=%.6f "
                "scan_wall_sum=%.6f emit_wall_sum=%.6f pool_cap=%llu "
                "peak_retained_slots=%llu boundary_probes=%llu boundary_desc=%llu "
                "phase_jobs=%llu phase_m11=%llu pipe_block_s=%.6f cat_wait_s=%.6f "
                "drain_wait_s=%.6f merge_s=%.6f key_group_marker_pool_bytes=%llu "
                "key_group_marker_peak_bytes=%llu\n",
                (unsigned long long)pc.jobs, (unsigned long long)pc.ranges,
                (unsigned long long)pc.order_calls, (unsigned long long)pc.order_desc,
                (unsigned long long)pc.expand_rows, (unsigned long long)pc.rows,
                (unsigned long long)pc.tiles, pc.order_s, pc.grid_s,
                pc.tile_plan_s, pc.expand_s, pc.sink_s, pc.scan_wall_sum,
                pc.emit_wall_sum, (unsigned long long)pc.pool_cap,
                (unsigned long long)pc.peak_retained_slots,
                (unsigned long long)pc.boundary_probes,
                (unsigned long long)pc.boundary_desc,
                (unsigned long long)pc.phase_jobs,
                (unsigned long long)pc.phase_m11,
                pc.pipe_block_s, pc.cat_wait_s, pc.drain_wait_s, pc.merge_s,
                (unsigned long long)pc.marker_pool_bytes,
                (unsigned long long)pc.marker_peak_bytes);
            std::fprintf(stderr,
                "RANGE_FRAG_OVERLAP ranges=%llu lanes=%llu scans=%llu emits=%llu "
                "rows=%llu order_calls=0 order_desc=0 expand_rows=%llu "
                "order_s=0.000000 expand_s=%.6f order_pass_calls=%llu "
                "order_pass_desc=%llu order_pass_s=%.6f job_pipeline=1\n",
                (unsigned long long)K, (unsigned long long)nlanes,
                (unsigned long long)K, (unsigned long long)K,
                (unsigned long long)pc.rows, (unsigned long long)pc.expand_rows,
                pc.expand_s, (unsigned long long)pc.order_calls,
                (unsigned long long)pc.order_desc, pc.order_s);
            std::fprintf(stderr,
                "RANGE_FRAG_OVERLAP_PHASES schedule=%s stream_wall_s=%.6f "
                "scan_wall_sum=%.6f emit_wall_sum=%.6f lane_occupancy=%.6f "
                "proc_cpu_s=%.6f child_cpu_s=%.6f total_cpu_s=%.6f avg_cores=%.6f "
                "first_emit_start_s=%.6f last_scan_end_s=%.6f last_emit_end_s=%.6f "
                "overlap_s=%.6f emit_before_all_scans=%llu pending_peak=%llu "
                "ready_queue_peak=%llu credit_hits=%llu scan_inflight_peak=%llu "
                "ready_credit=%llu scan_window=%llu job_pipeline=1 "
                "order_workers=%llu expand_threads=%llu active_range_cap=%llu "
                "pool_cap=%llu peak_retained_slots=%llu\n",
                wires_run_overlap::schedule_name(overlap_policy.schedule),
                pc.wall_s, pc.scan_wall_sum, pc.emit_wall_sum, pc.lane_occupancy,
                pc.proc_cpu_s, pc.child_cpu_s, pc.total_cpu_s, pc.avg_cores,
                pc.first_emit_start_s, pc.last_scan_end_s, pc.last_emit_end_s,
                pc.overlap_s, (unsigned long long)pc.emit_before_all_scans,
                (unsigned long long)pc.pending_peak,
                (unsigned long long)pc.ready_queue_peak,
                (unsigned long long)pc.credit_hits,
                (unsigned long long)pc.scan_inflight_peak,
                (unsigned long long)pc.ready_credit,
                (unsigned long long)pc.scan_window,
                (unsigned long long)pc.order_workers,
                (unsigned long long)pc.expand_threads,
                (unsigned long long)pc.active_range_cap,
                (unsigned long long)pc.pool_cap,
                (unsigned long long)pc.peak_retained_slots);
            job_pipeline_done = true;
        } else if (overlap_stream) {
            std::fprintf(stderr,
                "PFP_WIRES_RUN_FALLBACK reason=%s ranges=%llu lanes=%llu\n",
                job_pipeline_fallback, (unsigned long long)K, (unsigned long long)nlanes);
        }
        if (!job_pipeline_done) {
        // W49: one bounded lane pool serves both the one-expansion scan and the
        // two-pass replay.  A range becomes emit-ready as soon as its scan and
        // the following boundary's first byte exist; composition is
        // backpressured at the declared ready credit and scan dispatch stays
        // inside the declared sliding prefix window.
        struct OverlapTask {
            enum Kind { Scan, Emit, Done } kind = Done;
            u64 g = 0;
        };
        const double t_stream0 = now_s();
        const double proc_cpu0 = process_cpu_s();
        const double child_cpu0 = children_cpu_s();
        std::vector<double> scan_cost(static_cast<size_t>(K), 0.0);
        std::vector<double> emit_cost(static_cast<size_t>(K), 0.0);
        for (u64 g = 0; g < K; ++g) {
            const double c = double(ranges[size_t(g)].rows) + 8.0 * double(load[size_t(g)]);
            scan_cost[size_t(g)] = c;
            emit_cost[size_t(g)] = 1.35 * c;
        }
        DirectM1Stream* dm = start_direct(nullptr);
        std::mutex ov_mu;
        std::condition_variable ov_cv;
        std::deque<u64> ready_emit;
        std::vector<u8> scan_claimed(static_cast<size_t>(K), 0);
        std::vector<u8> scan_done_v(static_cast<size_t>(K), 0);
        std::vector<u8> composed_v(static_cast<size_t>(K), 0);
        std::vector<u8> emitted_v(static_cast<size_t>(K), 0);
        std::atomic<bool> failed{false};
        u64 scan_lo = 0, scan_inflight = 0, scan_done_count = 0;
        u64 composed_count = 0, emitted_done = 0;
        u64 pending_peak = 0, ready_peak = 0, credit_hits = 0;
        u64 scan_inflight_peak = 0, emit_started_before_all_scans = 0;
        bool all_scans_done = false, credit_blocked = false;
        double compose_total_s = 0.0;
        double first_emit_start_rel = -1.0, last_scan_end_rel = -1.0, last_emit_end_rel = -1.0;
        std::vector<std::exception_ptr> lane_errs(nlanes);
        std::vector<SliceWork> lane_scan_work(nlanes), lane_emit_work(nlanes);
        std::vector<double> lane_scan_wall(nlanes, 0.0), lane_emit_wall(nlanes, 0.0);
        std::vector<u64> lane_scan_ranges(nlanes, 0), lane_emit_ranges(nlanes, 0);
        std::vector<u64> lane_emit_rows(nlanes, 0);

        auto pick_scan_locked = [&]() -> u64 {
            if (scan_lo >= K) return ~0ull;
            const u64 end = std::min<u64>(K, scan_lo + overlap_policy.scan_window);
            u64 best = ~0ull;
            double best_c = -1.0;
            for (u64 g = scan_lo; g < end; ++g) {
                if (scan_claimed[size_t(g)]) continue;
                const double c = scan_cost[size_t(g)];
                if (c > best_c || (c == best_c && (best == ~0ull || g < best))) {
                    best_c = c; best = g;
                }
            }
            return best;
        };
        auto advance_compose_locked = [&]() {
            for (;;) {
                if (next_comp >= K) break;
                if (!scan_done_v[size_t(next_comp)]) break;
                if (next_comp + 1 < K && !scan_done_v[size_t(next_comp + 1)]) break;
                const u64 pending = composed_count - emitted_done;
                if (pending >= overlap_policy.ready_credit) {
                    if (!credit_blocked) { ++credit_hits; credit_blocked = true; }
                    break;
                }
                credit_blocked = false;
                const bool end_open = next_comp + 1 < K &&
                    scans[size_t(next_comp)].last_b == scans[size_t(next_comp + 1)].first_b;
                const double tc0 = now_s();
                composer.step(next_comp, end_open);
                compose_total_s += now_s() - tc0;
                composed_v[size_t(next_comp)] = 1;
                composed[size_t(next_comp)] = 1;
                ready_emit.push_back(next_comp);
                if (ready_emit.size() > ready_peak) ready_peak = ready_emit.size();
                ++next_comp;
                ++composed_count;
                const u64 after = composed_count - emitted_done;
                wires_run_overlap::check_pending_credit(after, overlap_policy.ready_credit);
                if (after > pending_peak) pending_peak = after;
            }
        };
        auto claim_locked = [&](OverlapTask& task) -> bool {
            if (failed.load(std::memory_order_relaxed)) {
                task.kind = OverlapTask::Done;
                return true;
            }
            advance_compose_locked();
            u64 emit_g = ~0ull;
            size_t emit_pos = 0;
            double emit_c = -1.0;
            for (size_t i = 0; i < ready_emit.size(); ++i) {
                const u64 g = ready_emit[i];
                const double c = emit_cost[size_t(g)];
                if (c > emit_c || (c == emit_c && g < emit_g)) {
                    emit_c = c; emit_g = g; emit_pos = i;
                }
            }
            const u64 scan_g = pick_scan_locked();
            const double scan_c = scan_g == ~0ull ? -1.0 : scan_cost[size_t(scan_g)];
            const bool choose_emit = emit_g != ~0ull && (scan_g == ~0ull || emit_c >= scan_c);
            if (choose_emit) {
                ready_emit.erase(ready_emit.begin() + std::ptrdiff_t(emit_pos));
                task.kind = OverlapTask::Emit;
                task.g = emit_g;
                if (first_emit_start_rel < 0) first_emit_start_rel = now_s() - t_stream0;
                if (!all_scans_done) ++emit_started_before_all_scans;
                return true;
            }
            if (scan_g != ~0ull) {
                scan_claimed[size_t(scan_g)] = 1;
                ++scan_inflight;
                if (scan_inflight > scan_inflight_peak) scan_inflight_peak = scan_inflight;
                while (scan_lo < K && scan_claimed[size_t(scan_lo)]) ++scan_lo;
                task.kind = OverlapTask::Scan;
                task.g = scan_g;
                return true;
            }
            if (scan_done_count == K && emitted_done == K) {
                task.kind = OverlapTask::Done;
                return true;
            }
            return false;
        };
        auto ov_worker = [&](u64 li) {
            try {
                for (;;) {
                    OverlapTask task;
                    {
                        std::unique_lock<std::mutex> lk(ov_mu);
                        for (;;) {
                            if (claim_locked(task)) break;
                            ov_cv.wait(lk);
                        }
                    }
                    if (task.kind == OverlapTask::Done) break;
                    if (failed.load(std::memory_order_relaxed)) break;
                    if (task.kind == OverlapTask::Scan) {
                        const u64 g = task.g;
                        const double ts = now_s();
                        LocalWireSummary s = scan_local_lane_oversize(
                            *lane[size_t(li)], e.n, *e.view, codes, ranges[size_t(g)],
                            oe_cert.get());
                        const double wall = now_s() - ts;
                        scans[size_t(g)] = std::move(s);
                        lane_scan_work[size_t(li)].add(scans[size_t(g)].slice);
                        lane_scan_wall[size_t(li)] += wall;
                        ++lane_scan_ranges[size_t(li)];
                        std::fprintf(stderr,
                            "RANGE_FRAG_SCAN g=%llu rows=%llu wall_s=%.6f end_s=%.6f "
                            "retained=0 load=%llu overlap=1\n",
                            (unsigned long long)g,
                            (unsigned long long)ranges[size_t(g)].rows, wall, now_s(),
                            (unsigned long long)load[size_t(g)]);
                        {
                            std::lock_guard<std::mutex> lk(ov_mu);
                            scan_done_v[size_t(g)] = 1;
                            scanned[size_t(g)] = 1;
                            --scan_inflight;
                            ++scan_done_count;
                            if (scan_done_count == K) {
                                all_scans_done = true;
                                last_scan_end_rel = now_s() - t_stream0;
                            }
                            ov_cv.notify_all();
                        }
                    } else {
                        const u64 g = task.g;
                        const double ts = now_s();
                        EmitRangeResult res = emit_range_one(
                            *lane[size_t(li)], &e, codes, ccodes, sa_stride, g, raw,
                            cols + "/histogram", ranges[size_t(g)], carry_in[size_t(g)],
                            full, workdir, full_carries[size_t(g)], codes.n, nullptr,
                            &composer.ledger, ledger_mode);
                        const double wall = now_s() - ts;
                        write_range_fragment(res.frag, g, workdir, dm);
                        lane_emit_work[size_t(li)].add(res.slice);
                        lane_emit_wall[size_t(li)] += wall;
                        lane_emit_rows[size_t(li)] += res.rows;
                        ++lane_emit_ranges[size_t(li)];
                        std::fprintf(stderr,
                            "RANGE_FRAG_RANGE g=%llu rows=%llu chi_bytes=%llu tail_bytes=%llu "
                            "group_bytes=%llu wall_s=%.6f end_s=%.6f overlap=1\n",
                            (unsigned long long)g, (unsigned long long)res.rows,
                            (unsigned long long)res.chi_bytes,
                            (unsigned long long)res.tail_bytes,
                            (unsigned long long)res.group_bytes, res.wall, now_s());
                        {
                            std::lock_guard<std::mutex> lk(ov_mu);
                            emitted_v[size_t(g)] = 1;
                            prod[size_t(g)] = 1;
                            ++emitted_done;
                            last_emit_end_rel = now_s() - t_stream0;
                            ov_cv.notify_all();
                        }
                    }
                }
            } catch (...) {
                std::lock_guard<std::mutex> lk(ov_mu);
                lane_errs[size_t(li)] = std::current_exception();
                failed.store(true, std::memory_order_relaxed);
                ov_cv.notify_all();
            }
        };
        {
            std::vector<std::thread> pool;
            pool.reserve(size_t(nlanes));
            for (u64 t = 0; t < nlanes; ++t) pool.emplace_back(ov_worker, t);
            for (auto& th : pool) th.join();
        }
        for (u64 t = 0; t < nlanes; ++t)
            if (lane_errs[size_t(t)]) std::rethrow_exception(lane_errs[size_t(t)]);
        check(failed.load(std::memory_order_relaxed) == false, "overlap worker failed");
        SliceWork emit_work;
        double scan_wall_sum = 0.0, emit_wall_sum = 0.0;
        u64 scan_ranges_total = 0, emit_ranges_total = 0, emit_rows_total = 0;
        for (u64 t = 0; t < nlanes; ++t) {
            pass1_work.add(lane_scan_work[size_t(t)]);
            emit_work.add(lane_emit_work[size_t(t)]);
            scan_wall_sum += lane_scan_wall[size_t(t)];
            emit_wall_sum += lane_emit_wall[size_t(t)];
            scan_ranges_total += lane_scan_ranges[size_t(t)];
            emit_ranges_total += lane_emit_ranges[size_t(t)];
            emit_rows_total += lane_emit_rows[size_t(t)];
        }
        check(scan_ranges_total == K, "overlap scan range coverage");
        check(emit_ranges_total == K, "overlap emit range coverage");
        check(emit_rows_total == e.n, "overlap emit row coverage");
        for (u64 g = 0; g < K; ++g) {
            check(scan_done_v[size_t(g)] && composed_v[size_t(g)] && emitted_v[size_t(g)],
                  "overlap range task completion");
        }
        finish_direct();
        const double stream_wall = now_s() - t_stream0;
        const double proc_cpu = process_cpu_s() - proc_cpu0;
        const double child_cpu = children_cpu_s() - child_cpu0;
        const double total_cpu = proc_cpu + child_cpu;
        const double avg_cores = stream_wall > 0.0 ? total_cpu / stream_wall : 0.0;
        const double lane_occ = stream_wall > 0.0
            ? (scan_wall_sum + emit_wall_sum) / (double(nlanes) * stream_wall) : 0.0;
        const double overlap_s = (first_emit_start_rel >= 0.0 && last_scan_end_rel >= 0.0 &&
                                  last_scan_end_rel > first_emit_start_rel)
            ? last_scan_end_rel - first_emit_start_rel : 0.0;
        oversize_count = K; retained_count = 0; replayed_count = 0; replay_rows = 0;
        batches = 1; oversize_batches = 1;
        oversize_scan_s = stream_wall;
        compose_s = compose_total_s;
        replay_s = 0.0; retained_scan_s = 0.0;
        if (overlap_out) {
            overlap_out->active = true;
            overlap_out->ranges = K;
            overlap_out->rows = emit_rows_total;
            overlap_out->order_calls = emit_work.order_calls;
            overlap_out->order_desc = emit_work.order_desc;
            overlap_out->expand_rows = emit_work.expand_rows;
            overlap_out->order_s = emit_work.order_s;
            overlap_out->expand_s = emit_work.expand_s;
            overlap_out->wall_s = stream_wall;
        }
        std::fprintf(stderr,
            "RANGE_FRAG_OVERLAP ranges=%llu lanes=%llu scans=%llu emits=%llu rows=%llu "
            "order_calls=%llu order_desc=%llu expand_rows=%llu order_s=%.6f expand_s=%.6f\n",
            (unsigned long long)K, (unsigned long long)nlanes,
            (unsigned long long)scan_ranges_total, (unsigned long long)emit_ranges_total,
            (unsigned long long)emit_rows_total, (unsigned long long)emit_work.order_calls,
            (unsigned long long)emit_work.order_desc, (unsigned long long)emit_work.expand_rows,
            emit_work.order_s, emit_work.expand_s);
        std::fprintf(stderr,
            "RANGE_FRAG_OVERLAP_PHASES schedule=%s stream_wall_s=%.6f scan_wall_sum=%.6f "
            "emit_wall_sum=%.6f lane_occupancy=%.6f proc_cpu_s=%.6f child_cpu_s=%.6f "
            "total_cpu_s=%.6f avg_cores=%.6f first_emit_start_s=%.6f "
            "last_scan_end_s=%.6f last_emit_end_s=%.6f overlap_s=%.6f "
            "emit_before_all_scans=%llu pending_peak=%llu ready_queue_peak=%llu "
            "credit_hits=%llu scan_inflight_peak=%llu ready_credit=%llu scan_window=%llu\n",
            wires_run_overlap::schedule_name(overlap_policy.schedule), stream_wall,
            scan_wall_sum, emit_wall_sum, lane_occ, proc_cpu, child_cpu, total_cpu,
            avg_cores, first_emit_start_rel, last_scan_end_rel, last_emit_end_rel,
            overlap_s, (unsigned long long)emit_started_before_all_scans,
            (unsigned long long)pending_peak, (unsigned long long)ready_peak,
            (unsigned long long)credit_hits, (unsigned long long)scan_inflight_peak,
            (unsigned long long)overlap_policy.ready_credit,
            (unsigned long long)overlap_policy.scan_window);
        }
    } else
#endif
#ifdef ONE_EXPANSION_PROTOTYPE
    if (fused_multi) {
        const double t_multi = now_s();
        // Exact boundary-byte lookahead: the only cross-range fact needed before
        // a range's scan is whether its outgoing run continues into the next
        // range, which is decided by the two boundary symbols.
        std::vector<unsigned> first_b(static_cast<size_t>(K), 512);
        std::vector<unsigned> last_b(static_cast<size_t>(K), 512);
        struct ProbeTask { bool first_side = false; u64 range = 0, job = 0; };
        std::vector<ProbeTask> tasks;
        for (u64 g = 0; g + 1 < K; ++g) {
            tasks.push_back(ProbeTask{false, g, ranges[size_t(g)].j1 - 1});
            tasks.push_back(ProbeTask{true, g + 1, ranges[size_t(g + 1)].j0});
        }
        std::vector<BoundaryByteProbe> probes(tasks.size());
        std::atomic<size_t> next_probe{0};
        std::vector<std::exception_ptr> perr(nlanes);
        std::vector<std::thread> ppool;
        for (u64 t = 0; t < nlanes; ++t) {
            ppool.emplace_back([&, t] {
                try {
                    for (;;) {
                        const size_t i = next_probe.fetch_add(1, std::memory_order_relaxed);
                        if (i >= tasks.size()) break;
                        probes[i] = scan_job_boundary_bytes(e, tasks[i].job);
                    }
                } catch (...) { perr[t] = std::current_exception(); }
            });
        }
        for (auto& th : ppool) th.join();
        for (const auto& ex : perr) if (ex) std::rethrow_exception(ex);
        u64 probe_desc = 0, probe_key = 0, probe_text = 0, probe_occ = 0, probe_ties = 0;
        for (size_t i = 0; i < tasks.size(); ++i) {
            probe_desc += probes[i].descriptors;
            probe_key += probes[i].key_cmps;
            probe_text += probes[i].text_cmps;
            probe_occ += probes[i].occurrence_ops;
            probe_ties += probes[i].tie_classes;
            if (tasks[i].first_side) first_b[size_t(tasks[i].range)] = probes[i].first_byte;
            else last_b[size_t(tasks[i].range)] = probes[i].last_byte;
        }
        u64 open_seams = 0, fresh_seams = 0;
        for (u64 g = 0; g + 1 < K; ++g) {
            if (last_b[size_t(g)] == first_b[size_t(g + 1)]) ++open_seams;
            else ++fresh_seams;
        }
        // Private fail-closed refusal fixture: perturb one resolved boundary
        // byte so the independent lookahead and the scanned range summary must
        // disagree; the default (env unset) is untouched.
        const char* inject_env = std::getenv("ONE_EXPANSION_FUSED_BOUNDARY_INJECT");
        if (inject_env && *inject_env && K > 1) {
            const std::string mode(inject_env);
            auto other_byte = [&](unsigned actual, unsigned avoid) -> unsigned {
                for (unsigned b = 0; b < 256; ++b)
                    if (b != actual && b != avoid && codes.code(b) != codes.code(avoid))
                        return b;
                throw std::runtime_error("fused boundary injection has no distinct byte");
            };
            if (mode == "last") last_b[0] = other_byte(last_b[0], first_b[1]);
            else if (mode == "first") first_b[1] = other_byte(first_b[1], last_b[0]);
            else throw std::runtime_error("unknown ONE_EXPANSION_FUSED_BOUNDARY_INJECT mode " + mode);
        }
        std::fprintf(stderr,
            "RANGE_FRAG_FUSED_BOUNDARY ranges=%llu probes=%zu descriptors=%llu "
            "key_cmps=%llu text_cmps=%llu occurrence_ops=%llu tie_classes=%llu "
            "lookahead_s=%.6f open_seams=%llu fresh_seams=%llu\n",
            (unsigned long long)K, tasks.size(), (unsigned long long)probe_desc,
            (unsigned long long)probe_key, (unsigned long long)probe_text,
            (unsigned long long)probe_occ, (unsigned long long)probe_ties,
            now_s() - t_multi, (unsigned long long)open_seams,
            (unsigned long long)fresh_seams);
        // Bounded one-job-per-lane arena pool for the intra-range wave; the
        // per-lane slot capacity is the lane pool's existing grant geometry.
        FusedArenaPool fused_pool;
        for (u64 t = 0; t < nlanes; ++t) {
            check(lane[size_t(t)]->arena.size() == lane[0]->arena.size() &&
                  lane[size_t(t)]->sort_tmp.size() == lane[0]->arena.size(),
                  "fused arena pool lane geometry");
            fused_pool.arena.push_back(lane[size_t(t)]->arena.data());
            fused_pool.sort_tmp.push_back(lane[size_t(t)]->sort_tmp.data());
        }
        fused_pool.slots = lane[0]->arena.size();
        u64 fused_jobs = 0, fused_rows = 0;
        u64 parallel_ranges = 0, parallel_waves = 0, parallel_tiles = 0, parallel_team = 0;
        double parallel_cat_wait_s = 0, parallel_scan_s = 0, parallel_order_wall_s = 0;
        double parallel_expand_wall_s = 0, parallel_sink_s = 0;
        bool prev_end_open = false;
        for (u64 g = 0; g < K; ++g) {
            const bool end_open = g + 1 < K && last_b[size_t(g)] == first_b[size_t(g + 1)];
            if (g + 1 < K) {
                // The composer checks the next seam against the next range's
                // first symbol before that range is scanned; the bounded
                // lookahead supplies exactly that symbol and is re-verified
                // against the scanned grid summary below.
                scans[size_t(g + 1)].first_b = first_b[size_t(g + 1)];
                scans[size_t(g + 1)].first.code = codes.code(first_b[size_t(g + 1)]);
            }
            ranges[size_t(g)].start_open = (g > 0) && prev_end_open;
            ranges[size_t(g)].end_open = end_open;
            FusedOversizeEmit fo;
            const double ts = now_s();
            EmitRangeResult res = emit_range_one(*lane[0], &e, codes, ccodes,
                sa_stride, g, raw, cols + "/histogram", ranges[size_t(g)],
                carry_in[size_t(g)], full, workdir, full_carries[size_t(g)],
                codes.n, nullptr, &composer.ledger, ledger_mode, &fo, fused_team,
                &fused_pool);
            res.frag.write(workdir + "/fragments/frag." + num(g));
            if (fo.parallel) {
                ++parallel_ranges;
                parallel_team = std::max(parallel_team, fo.parallel_team);
                parallel_waves += fo.parallel_waves;
                parallel_tiles += fo.parallel_tiles;
                parallel_cat_wait_s += fo.parallel_cat_wait_s;
                parallel_scan_s += fo.parallel_scan_s;
                parallel_order_wall_s += fo.parallel_order_wall_s;
                parallel_expand_wall_s += fo.parallel_expand_wall_s;
                parallel_sink_s += fo.parallel_sink_s;
            }
            LocalWireSummary summary = std::move(fo.summary);
            if (g + 1 < K)
                check(summary.last_b == last_b[size_t(g)],
                      "fused multi-range boundary last byte mismatch at range " + num(g));
            if (g > 0) {
                check(summary.first_b == first_b[size_t(g)],
                      "fused multi-range boundary first byte mismatch at range " + num(g));
                check(summary.first.code == codes.code(first_b[size_t(g)]),
                      "fused multi-range boundary first code mismatch at range " + num(g));
            }
            scans[size_t(g)] = std::move(summary);
            prod[size_t(g)] = 1;
            scanned[size_t(g)] = 1;
            composed[size_t(g)] = 1;
            pass1_work.add(scans[size_t(g)].slice);
            fused_jobs += res.jobs;
            fused_rows += res.rows;
            std::fprintf(stderr,
                "RANGE_FRAG_RANGE g=%llu rows=%llu chi_bytes=%llu tail_bytes=%llu group_bytes=%llu wall_s=%.6f end_s=%.6f fused=1\n",
                (unsigned long long)g, (unsigned long long)res.rows,
                (unsigned long long)res.chi_bytes,
                (unsigned long long)res.tail_bytes,
                (unsigned long long)res.group_bytes, res.wall, now_s());
            std::fprintf(stderr,
                "RANGE_FRAG_SCAN g=%llu rows=%llu wall_s=%.6f end_s=%.6f retained=0 load=%llu fused=1\n",
                (unsigned long long)g, (unsigned long long)ranges[size_t(g)].rows,
                now_s() - ts, now_s(), (unsigned long long)load[size_t(g)]);
            composer.step(g, end_open);
            prev_end_open = end_open;
            next_comp = g + 1;
        }
        oversize_count = K;
        batches = 1;
        oversize_batches = 1;
        std::fprintf(stderr,
            "RANGE_FRAG_FUSED_MULTIRANGE ranges=%llu probes=%zu jobs=%llu rows=%llu "
            "order_calls=%llu order_desc=%llu expand_rows=%llu wall_s=%.6f "
            "team=%llu parallel_ranges=%llu parallel_waves=%llu parallel_tiles=%llu\n",
            (unsigned long long)K, tasks.size(), (unsigned long long)fused_jobs,
            (unsigned long long)fused_rows,
            (unsigned long long)pass1_work.order_calls,
            (unsigned long long)pass1_work.order_desc,
            (unsigned long long)pass1_work.expand_rows, now_s() - t_multi,
            (unsigned long long)fused_team, (unsigned long long)parallel_ranges,
            (unsigned long long)parallel_waves, (unsigned long long)parallel_tiles);
        const u64 packet_rows = FUSED_TILE_PIPE_Q * FUSED_TILE_PIPE_K;
        const u64 per_row_bytes = sizeof(finiteemit::Row) +
            (row_sideband_enabled() ? FUSED_TILE_MAX_SIDE : 0);
        std::fprintf(stderr,
            "RANGE_FRAG_FUSED_PARALLEL ranges=%llu team=%llu lanes=%llu parallel_ranges=%llu "
            "waves=%llu tiles=%llu cat_wait_s=%.6f scan_s=%.6f order_wall_s=%.6f "
            "expand_wall_s=%.6f sink_s=%.6f packet_rows_per_worker=%llu "
            "total_packet_rows=%llu packet_bytes_per_worker=%llu total_packet_bytes=%llu "
            "sideband=%d grain=%llu\n",
            (unsigned long long)K, (unsigned long long)fused_team,
            (unsigned long long)nlanes,
            (unsigned long long)parallel_ranges, (unsigned long long)parallel_waves,
            (unsigned long long)parallel_tiles, parallel_cat_wait_s,
            parallel_scan_s, parallel_order_wall_s, parallel_expand_wall_s,
            parallel_sink_s,
            (unsigned long long)packet_rows,
            (unsigned long long)(packet_rows * fused_team),
            (unsigned long long)(packet_rows * per_row_bytes),
            (unsigned long long)(packet_rows * per_row_bytes * fused_team),
            int(row_sideband_enabled()), (unsigned long long)finiteemit::Emit::GRAIN);
    } else
#endif
    {
    // Ranges whose ordered slots cannot fit one lane arena are scanned in the
    // same parallel lane pool as ordinary Wires work (never the control thread)
    // and are left for the parallel two-pass replay in the run stage.
    std::vector<u64> oversize_ids;
    for (u64 g = 0; g < K; ++g)
        if (load[g] > slot_cap) oversize_ids.push_back(g);
    std::vector<u8> deferred_mask(static_cast<size_t>(K), 0);
    for (u64 g : oversize_ids) deferred_mask[size_t(g)] = 1;
    const u64 retained_ranges = K - u64(oversize_ids.size());
    // Mixed retained/oversize default shapes: the Wires stage emits every
    // retained range and declares the oversize ids deferred for the Run stage.
    // The same session-scoped stream stays open across the stage boundary and
    // commits the retained ranges ahead of the oversize gaps in its bounded
    // reorder buffer (C=64 emission window over the retained sequence, 4 GiB
    // credit); the Run stage submits the deferred fragments in lexical order
    // and finishes the checkpoint.  Shapes whose pending retained bitstreams
    // exceed the credit fail by name and retry the exact staged fallback.
    DirectM1Stream* dm = nullptr;
    bool direct_mixed = false;
    if (oversize_ids.empty()) {
        dm = start_direct(nullptr);
    } else if (retained_ranges > 0 && direct_session != nullptr && !direct_tmp.empty() &&
               !fused_single && !fused_multi) {
        dm = start_direct(&deferred_mask);
        if (dm) {
            direct_mixed = true;
            std::fprintf(stderr,
                "RANGE_FRAG_M1_DEFER mode=mixed ranges=%llu deferred=%zu retained=%llu\n",
                (unsigned long long)K, oversize_ids.size(),
                (unsigned long long)retained_ranges);
        }
    }
    if (!oversize_ids.empty()) {
        const double t_oversize = now_s();
        std::sort(oversize_ids.begin(), oversize_ids.end(), [&](u64 a, u64 b) {
            if (cost[size_t(a)] != cost[size_t(b)]) return cost[size_t(a)] > cost[size_t(b)];
            return a < b;
        });
        std::atomic<size_t> next_os{0};
        std::vector<std::exception_ptr> errors(nlanes);
        std::vector<u64> lane_oversize(nlanes, 0);
        std::vector<SliceWork> lane_work(nlanes);
        std::vector<std::thread> pool;
        for (u64 t = 0; t < nlanes; ++t) {
            pool.emplace_back([&, t] {
                try {
                    for (;;) {
                        const size_t i = next_os.fetch_add(1, std::memory_order_relaxed);
                        if (i >= oversize_ids.size()) break;
                        const u64 g = oversize_ids[i];
                        const double ts = now_s();
#ifdef ONE_EXPANSION_PROTOTYPE
                        if (fused_single && g == 0 &&
                            fused_oversize_range_supported(*lane[t]->emit,
                                                           lane[t]->arena.size(),
                                                           ranges[size_t(g)])) {
                            FusedOversizeEmit fo;
                            EmitRangeResult res = emit_range_one(*lane[t], &e, codes, ccodes,
                                sa_stride, g, raw, cols + "/histogram", ranges[size_t(g)],
                                carry_in[size_t(g)], full, workdir, full_carries[size_t(g)],
                                codes.n, nullptr, &composer.ledger, ledger_mode, &fo);
                            const u64 closed_runs = fo.summary.local_runs -
                                (ranges[size_t(g)].end_open ? 1 : 0);
                            const u64 want_m11 =
                                descriptor_grid::sample_count(closed_runs, sa_stride);
                            check(res.frag.m11.size() == want_m11,
                                  "fused row Wires m11 seed count differs from fragment");
                            res.frag.write(workdir + "/fragments/frag." + num(g));
                            scans[size_t(g)] = std::move(fo.summary);
                            prod[size_t(g)] = 1;
                            std::fprintf(stderr,
                                "RANGE_FRAG_RANGE g=%llu rows=%llu chi_bytes=%llu tail_bytes=%llu group_bytes=%llu wall_s=%.6f end_s=%.6f fused=1 row_wires=1\n",
                                (unsigned long long)g, (unsigned long long)res.rows,
                                (unsigned long long)res.chi_bytes,
                                (unsigned long long)res.tail_bytes,
                                (unsigned long long)res.group_bytes, res.wall, now_s());
                        } else {
                            scans[size_t(g)] = scan_local_lane_oversize(*lane[t], e.n, *e.view, codes,
                                                                        ranges[size_t(g)], oe_cert.get());
                        }
#else
                        scans[size_t(g)] = scan_local_lane(*lane[t], e.n, *e.view, codes, ranges[size_t(g)]);
#endif
                        lane_work[t].add(scans[size_t(g)].slice);
                        std::fprintf(stderr,
                            "RANGE_FRAG_SCAN g=%llu rows=%llu wall_s=%.6f end_s=%.6f retained=0 load=%llu fused=%d\n",
                            (unsigned long long)g, (unsigned long long)ranges[size_t(g)].rows,
                            now_s() - ts, now_s(), (unsigned long long)load[size_t(g)],
                            int(prod[size_t(g)]));
                        scanned[size_t(g)] = 1;
                        ++lane_oversize[t];
                    }
                } catch (...) { errors[t] = std::current_exception(); }
            });
        }
        for (auto& th : pool) th.join();
        for (const auto& ex : errors) if (ex) std::rethrow_exception(ex);
        for (u64 c : lane_oversize) oversize_count += c;
        check(oversize_count == oversize_ids.size(), "oversize scan accounting");
        for (const auto& w : lane_work) pass1_work.add(w);
        ++batches; ++oversize_batches;
        oversize_scan_s = now_s() - t_oversize;
    }

    while (next_comp < K) {
        while (scan_cursor < K && scanned[size_t(scan_cursor)]) ++scan_cursor;
        bool scanned_this_round = false;
        if (scan_cursor < K) {
            const u64 s = scan_cursor;
            check(load[s] <= slot_cap, "retained batch meets an oversized range");
            std::vector<std::vector<u64>> assign(nlanes);
            std::vector<u64> used_after;
            std::vector<double> cost_after;
            u64 total_free = 0;
            for (u64 f : lane_used) total_free += slot_cap - f;
            u64 sumd = 0, end = s;
            while (end < K) {
                if (scanned[size_t(end)]) { ++end; continue; }
                check(load[end] <= slot_cap, "oversize range inside retained batch");
                if (load[end] > total_free - sumd) break;
                sumd += load[end]; ++end;
            }
            auto try_pack = [&](u64 lo, u64 hi) {
                std::vector<u64> ids;
                for (u64 g = lo; g < hi; ++g)
                    if (!scanned[size_t(g)]) ids.push_back(g);
                std::sort(ids.begin(), ids.end(), [&](u64 a, u64 b) {
                    if (cost[size_t(a)] != cost[size_t(b)])
                        return cost[size_t(a)] > cost[size_t(b)];
                    return a < b;
                });
                for (auto& v : assign) v.clear();
                used_after = lane_used;
                cost_after = lane_cost;
                for (u64 g : ids) {
                    u64 best = nlanes;
                    for (u64 t = 0; t < nlanes; ++t) {
                        if (load[g] > slot_cap - used_after[t]) continue;
                        if (best == nlanes || cost_after[t] < cost_after[best]) best = t;
                    }
                    if (best == nlanes) return false;
                    assign[best].push_back(g);
                    used_after[best] += load[g];
                    cost_after[best] += cost[size_t(g)];
                }
                return true;
            };
            while (end > s && !try_pack(s, end)) --end;
            check(end > s, "retained batch has no fitting range");
            for (u64 t = 0; t < nlanes; ++t) {
                u64 cursor = lane_used[t];
                for (u64 g : assign[t]) {
                    range_lane[size_t(g)] = t;
                    range_base[size_t(g)] = cursor;
                    cursor += load[size_t(g)];
                    retained[size_t(g)] = 1;
                    ++retained_count;
                }
                check(cursor == used_after[t], "retained lane base accounting");
                lane_used[t] = used_after[t];
                lane_cost[t] = cost_after[t];
            }
            const double t_retained_scan = now_s();
            std::vector<std::exception_ptr> errors(nlanes);
            std::vector<SliceWork> lane_work(nlanes);
            std::vector<std::thread> pool;
            for (u64 t = 0; t < nlanes; ++t) {
                if (assign[t].empty()) continue;
                pool.emplace_back([&, t] {
                    try {
                        for (u64 g : assign[t]) {
                            const double ts = now_s();
                            scans[size_t(g)] = scan_local_lane_retained(
                                *lane[t], e.n, *e.view, codes, ranges[size_t(g)],
                                range_offsets[size_t(g)], lane_work[t], range_base[size_t(g)]
#ifdef ONE_EXPANSION_PROTOTYPE
                                , oe_cert.get()
#endif
                                );
                            std::fprintf(stderr,
                                "RANGE_FRAG_SCAN g=%llu rows=%llu wall_s=%.6f end_s=%.6f retained=1 load=%llu\n",
                                (unsigned long long)g, (unsigned long long)ranges[size_t(g)].rows,
                                now_s() - ts, now_s(), (unsigned long long)load[size_t(g)]);
                            scanned[size_t(g)] = 1;
                        }
                    } catch (...) { errors[t] = std::current_exception(); }
                });
            }
            for (auto& th : pool) th.join();
            for (const auto& ex : errors) if (ex) std::rethrow_exception(ex);
            for (const auto& w : lane_work) pass1_work.add(w);
            retained_scan_s += now_s() - t_retained_scan;
            scan_cursor = end;
            ++batches;
            scanned_this_round = true;
        }
        u64 progressed = 0;
        const double t_compose = now_s();
        while (next_comp < K && scanned[size_t(next_comp)] &&
               (next_comp == K - 1 || scanned[size_t(next_comp + 1)])) {
            bool end_open = false;
            if (next_comp + 1 < K)
                end_open = scans[size_t(next_comp)].last_b == scans[size_t(next_comp + 1)].first_b;
            composer.step(next_comp, end_open);
            composed[size_t(next_comp)] = 1;
            ++next_comp;
            ++progressed;
        }
        compose_s += now_s() - t_compose;
        std::vector<std::vector<u64>> replay_by_lane(nlanes);
        for (u64 g = 0; g < next_comp; ++g)
            if (composed[size_t(g)] && retained[size_t(g)] && !replayed[size_t(g)])
                replay_by_lane[range_lane[size_t(g)]].push_back(g);
        bool any_replay = false;
        for (auto& v : replay_by_lane) any_replay = any_replay || !v.empty();
        if (any_replay) {
            const double t_replay = now_s();
            std::vector<std::exception_ptr> errors(nlanes);
            std::vector<u64> lane_rows(nlanes, 0), lane_replayed(nlanes, 0);
            std::mutex replay_mu;
            std::vector<std::thread> pool;
            for (u64 t = 0; t < nlanes; ++t) {
                if (replay_by_lane[t].empty()) continue;
                pool.emplace_back([&, t] {
                    try {
                        for (u64 g : replay_by_lane[t]) {
                            EmitRangeResult res = emit_range_one(*lane[t], &e, codes, ccodes,
                                sa_stride, g, raw, cols + "/histogram", ranges[size_t(g)],
                                carry_in[size_t(g)], full, workdir, full_carries[size_t(g)],
                                codes.n, &range_offsets[size_t(g)], &composer.ledger, ledger_mode);
#ifdef ONE_EXPANSION_PROTOTYPE
                            if (oe_expected_valid && g < oe_m11_expected.size())
                                check(res.frag.m11.size() == oe_m11_expected[size_t(g)],
                                      "one-expansion grid m11 seed count differs from fragment");
#endif
                            write_range_fragment(res.frag, g, workdir, dm);
                            std::fprintf(stderr,
                                "RANGE_FRAG_RANGE g=%llu rows=%llu chi_bytes=%llu tail_bytes=%llu group_bytes=%llu wall_s=%.6f end_s=%.6f retained=1 load=%llu\n",
                                (unsigned long long)g, (unsigned long long)res.rows,
                                (unsigned long long)res.chi_bytes,
                                (unsigned long long)res.tail_bytes,
                                (unsigned long long)res.group_bytes, res.wall, now_s(),
                                (unsigned long long)load[size_t(g)]);
                            lane_rows[t] += res.rows;
                            { std::lock_guard<std::mutex> lk(replay_mu);
                              replay_work.add(res.slice); }
                            replayed[size_t(g)] = 1;
                            prod[size_t(g)] = 1;
                            ++lane_replayed[t];
                        }
                    } catch (...) { errors[t] = std::current_exception(); }
                });
            }
            for (auto& th : pool) th.join();
            for (const auto& ex : errors) if (ex) std::rethrow_exception(ex);
            for (u64 t = 0; t < nlanes; ++t) {
                replay_rows += lane_rows[t];
                replayed_count += lane_replayed[t];
                // Recompute the lane's retained occupancy; at most the single
                // held range (highest scanned, not yet composed) remains.  Move
                // it to offset 0 so a freed hole cannot overlap a later batch.
                std::vector<u64> remain;
                for (u64 g = 0; g < K; ++g)
                    if (retained[size_t(g)] && !replayed[size_t(g)] &&
                        range_lane[size_t(g)] == t) remain.push_back(g);
                check(remain.size() <= 1, "multiple held ranges on one lane");
                if (remain.empty()) {
                    lane_used[t] = 0;
                    lane_cost[t] = 0;
                } else {
                    const u64 g = remain[0];
                    lane_cost[t] = cost[size_t(g)];
                    const u64 base = range_base[size_t(g)];
                    if (base) {
                        std::memmove(lane[t]->arena.data(),
                                     lane[t]->arena.data() + base,
                                     size_t(load[size_t(g)]) * sizeof(finiteemit::Slot));
                        lane[t]->marker_move_down(base, load[size_t(g)]);
                        for (u64& off : range_offsets[size_t(g)]) {
                            check(off >= base, "held range slot base");
                            off -= base;
                        }
                        range_base[size_t(g)] = 0;
                    }
                    lane_used[t] = load[size_t(g)];
                }
            }
            replay_s += now_s() - t_replay;
        }
        if (!scanned_this_round && progressed == 0) {
            check(next_comp == K, "composer stalled before range scan coverage");
        }
    }
    if (dm) {
        if (direct_mixed) {
            const DirectM1Stream::Snapshot snap = dm->snapshot();
            std::fprintf(stderr,
                "RANGE_FRAG_M1_HOLD mode=mixed ranges=%llu deferred_ranges=%zu "
                "pending_ranges=%llu buffered_bytes=%llu next_range=%llu "
                "committed_blocks=%llu\n",
                (unsigned long long)K, oversize_ids.size(),
                (unsigned long long)snap.pending_ranges,
                (unsigned long long)snap.buffered_bytes,
                (unsigned long long)snap.next_range,
                (unsigned long long)snap.blocks_committed);
        } else {
            finish_direct();
        }
    }
    }
    composer.finish();
    for (u8 done : scanned) check(done, "wires range scan coverage");
#ifdef ONE_EXPANSION_PROTOTYPE
    if (oe_enabled) {
        u64 checked = 0, row_checked = 0, unsupported = 0;
        u64 grid_rows = 0, grid_local_runs = 0, grid_closed_runs = 0;
        u64 primary_wires = 0;
        u64 row_rows = 0, row_local_runs = 0, row_closed_runs = 0;
        bool ownership_ok = false;
        u64 m11_expected = 0;
        one_expansion::Counters tot;
        one_expansion::OrderCacheStats ord;
        double grid_cpu = 0;
        // Exact/rank-window jobs exceed the lane slot arena (the planner only
        // marks a cell exact when its descriptor mass exceeds `slots`), so the
        // range holding one is never retained and never reaches GridAccum.
        // Count them from the shared plan so the fallback line reports the
        // real exact-job total instead of a grid-only zero.
        std::vector<u64> range_exact(static_cast<size_t>(K), 0);
        u64 plan_exact_jobs = 0, plan_exact_desc = 0, plan_exact_mass = 0;
        for (u64 g = 0; g < K; ++g)
            for (u64 j = ranges[size_t(g)].j0; j < ranges[size_t(g)].j1; ++j) {
                const auto& jb = e.emit->plan.jobs[size_t(j)];
                if (!jb.exact) continue;
                ++range_exact[size_t(g)];
                ++plan_exact_jobs;
                plan_exact_desc += jb.d;
                plan_exact_mass += jb.rows;
            }
        std::vector<descriptor_grid::Grid> gs(static_cast<size_t>(K));
        for (u64 g = 0; g < K; ++g) {
            const auto& gr = scans[size_t(g)].oe_grid;
            if (gr.enabled && gr.supported) {
                ++checked;
                if (gr.primary_wires) ++primary_wires;
                grid_rows += gr.rows; grid_local_runs += gr.runs;
                tot.add(gr.c); ord.add(gr.order); grid_cpu += gr.grid_cpu;
                gs[size_t(g)] = gr.grid;
                continue;
            }
            if (scans[size_t(g)].fused_row_wires) {
                ++row_checked;
                row_rows += scans[size_t(g)].rows;
                row_local_runs += scans[size_t(g)].local_runs;
                descriptor_grid::Grid rg;
                rg.n = scans[size_t(g)].rows;
                rg.r = scans[size_t(g)].local_runs;
                rg.f = uint16_t(scans[size_t(g)].first.code);
                rg.l = uint16_t(scans[size_t(g)].last.code);
                rg.F = scans[size_t(g)].first.len;
                rg.L = scans[size_t(g)].last.len;
                gs[size_t(g)] = rg;
                continue;
            }
            ++unsupported;
            std::fprintf(stderr,
                "ONE_EXPANSION_GRID_UNSUPPORTED g=%llu enabled=%d supported=%d "
                "exact_jobs=%llu source=Wires\n",
                (unsigned long long)g, int(gr.enabled), int(gr.supported),
                (unsigned long long)range_exact[size_t(g)]);
        }
        oe_m11_expected.assign(static_cast<size_t>(K), 0);
        if (checked + row_checked == K && unsupported == 0) {
            const auto closed = descriptor_grid::closed_runs(gs);
            const auto bases = descriptor_grid::closed_bases(gs);
            u64 sum = 0;
            bool ok = true;
            const u64 stride = 1ULL << sa_stride;
            for (u64 g = 0; g < K; ++g) {
                if (closed[size_t(g)] != ranges[size_t(g)].runs ||
                    bases[size_t(g)] != ranges[size_t(g)].first_run) ok = false;
                sum += closed[size_t(g)];
                if (scans[size_t(g)].fused_row_wires) row_closed_runs += closed[size_t(g)];
                u64 cnt = 0;
                for (u64 k = bases[size_t(g)]; k < bases[size_t(g)] + closed[size_t(g)]; ++k)
                    if ((k & (stride - 1)) == 0) ++cnt;
                oe_m11_expected[size_t(g)] = cnt;
                m11_expected += cnt;
            }
            grid_closed_runs = sum;
            if (sum != composer.run_prefix ||
                m11_expected != descriptor_grid::sample_count(composer.run_prefix, sa_stride))
                ok = false;
            ownership_ok = ok;
            check(ok, "one-expansion grid global ownership/m11 seed mismatch");
            oe_expected_valid = true;
        }
        if (checked > 0 || row_checked == 0)
            std::fprintf(stderr,
            "ONE_EXPANSION_GRID enabled=1 ranges=%llu checked=%llu fallback=%llu "
            "primary_wires=%llu exact_jobs=%llu exact_desc=%llu exact_mass=%llu "
            "rows=%llu local_runs=%llu closed_runs=%llu "
            "ownership=%d m11_samples_seed=%llu "
            "view_ops=%llu position_reads=%llu pos_singletons=%llu zero_singletons=%llu "
            "ties=%llu homog_ties=%llu mixed_ties=%llu successor_reads=%llu "
            "slot_cache_reads=%llu after_head=%llu span=%llu heap_ops=%llu "
            "cache_verify=%llu cache_verify_mismatches=%llu order_cached=%llu "
            "order_monotonic_checks=%llu run_seam_calls=%llu run_position_reads=%llu "
            "run_lce_calls=%llu run_prev_lcp_calls=%llu "
            "homog_tie_endpoint_successor_probes=%llu homog_tie_second_tail_probes=%llu "
            "run_seam_slot_cached=%llu sweep_witness_raises=%llu "
            "grid_cpu_s=%.6f cert_ops=%llu cert_bytes=%llu cert_cpu_s=%.6f\n",
            (unsigned long long)K, (unsigned long long)checked, (unsigned long long)unsupported,
            (unsigned long long)primary_wires,
            (unsigned long long)plan_exact_jobs,
            (unsigned long long)plan_exact_desc,
            (unsigned long long)plan_exact_mass,
            (unsigned long long)grid_rows,
            (unsigned long long)grid_local_runs, (unsigned long long)grid_closed_runs,
            int(ownership_ok), (unsigned long long)m11_expected,
            (unsigned long long)tot.view_ops(),
            (unsigned long long)tot.sampled_tail_position_reads,
            (unsigned long long)tot.pos_singletons, (unsigned long long)tot.zero_singletons,
            (unsigned long long)tot.ties, (unsigned long long)tot.homog_ties,
            (unsigned long long)tot.mixed_ties, (unsigned long long)tot.successor_reads,
            (unsigned long long)tot.slot_symbol_cache_reads,
            (unsigned long long)tot.after_head_calls, (unsigned long long)tot.span_calls,
            (unsigned long long)tot.heap_ops, (unsigned long long)tot.cache_verify_probes,
            (unsigned long long)tot.cache_verify_mismatches,
            (unsigned long long)ord.cached_descriptors,
            (unsigned long long)ord.monotonic_checks,
            (unsigned long long)tot.run_seam_calls, (unsigned long long)tot.run_position_reads,
            (unsigned long long)tot.run_lce_calls, (unsigned long long)tot.run_prev_lcp_calls,
            (unsigned long long)tot.homog_tie_endpoint_successor_probes,
            (unsigned long long)tot.homog_tie_second_tail_probes,
            (unsigned long long)tot.run_seam_slot_cached,
            (unsigned long long)tot.sweep_witness_raises,
            grid_cpu,
            (unsigned long long)(oe_cert ? oe_cert->ops : 0),
            (unsigned long long)(oe_cert ? oe_cert->bytes : 0),
            oe_cert ? oe_cert->cpu : 0.0);
        if (row_checked > 0)
            std::fprintf(stderr,
                "ONE_EXPANSION_ROW_WIRES enabled=1 ranges=%llu checked=%llu fallback=%llu "
                "primary_wires=%llu exact_jobs=%llu exact_desc=%llu exact_mass=%llu "
                "rows=%llu local_runs=%llu closed_runs=%llu "
                "ownership=%d m11_samples_seed=%llu grid_ranges=%llu cert_built=%d "
                "grid_cpu_s=0.000000 cert_ops=%llu cert_bytes=%llu cert_cpu_s=%.6f\n",
                (unsigned long long)K, (unsigned long long)row_checked,
                (unsigned long long)unsupported, (unsigned long long)row_checked,
                (unsigned long long)plan_exact_jobs,
                (unsigned long long)plan_exact_desc,
                (unsigned long long)plan_exact_mass,
                (unsigned long long)row_rows,
                (unsigned long long)row_local_runs, (unsigned long long)row_closed_runs,
                int(ownership_ok), (unsigned long long)m11_expected,
                (unsigned long long)checked, int(oe_cert != nullptr),
                (unsigned long long)(oe_cert ? oe_cert->ops : 0),
                (unsigned long long)(oe_cert ? oe_cert->bytes : 0),
                oe_cert ? oe_cert->cpu : 0.0);
        if (unsupported)
            std::fprintf(stderr,
                "ONE_EXPANSION_GRID_FALLBACK ranges=%llu unsupported=%llu "
                "exact_jobs=%llu exact_desc=%llu exact_mass=%llu source=Wires\n",
                (unsigned long long)K, (unsigned long long)unsupported,
                (unsigned long long)plan_exact_jobs,
                (unsigned long long)plan_exact_desc,
                (unsigned long long)plan_exact_mass);
        check(oe_expected_valid || unsupported > 0, "one-expansion grid failed without a fallback count");
    }
#endif
    const double t_save = now_s();
    for (u64 g = 0; g < K; ++g) {
        save_local_wires(workdir + "/wires/local." + num(g), scans[size_t(g)]);
        write_compact_carry(workdir + "/carries/carry." + num(g), g,
                            ranges[size_t(g)].row_base, ranges[size_t(g)].rows,
                            carry_in[size_t(g)]);
    }
    log_repair_ledger("wires", composer.ledger, ledger_mode);
    p.r = ranges;
    save_frag_plan(ranges_path, p);
    save_s = now_s() - t_save;
    const double total_s = now_s() - t_all0;
    std::fprintf(stderr,
        "RANGE_FRAG_WIRES_PHASES lane_prepare_s=%.6f oversize_scan_s=%.6f retained_scan_s=%.6f "
        "compose_s=%.6f replay_s=%.6f save_s=%.6f wires_s=%.6f lanes=%llu ranges=%llu\n",
        lane_prepare_s, oversize_scan_s, retained_scan_s, compose_s, replay_s, save_s,
        total_s, (unsigned long long)nlanes, (unsigned long long)K);
    std::fprintf(stderr,
        "RANGE_FRAG_WIRES ranges=%llu runs=%llu fresh=%llu open=%llu wires_s=%.6f lane_prepare_s=%.6f order_calls=%llu order_desc=%llu expand_rows=%llu order_s=%.6f expand_s=%.6f\n",
        (unsigned long long)p.ranges, (unsigned long long)composer.run_prefix,
        (unsigned long long)composer.fresh_checks, (unsigned long long)composer.open_checks,
        total_s, lane_prepare_s,
        (unsigned long long)pass1_work.order_calls,
        (unsigned long long)pass1_work.order_desc,
        (unsigned long long)pass1_work.expand_rows,
        pass1_work.order_s, pass1_work.expand_s);
    std::fprintf(stderr,
        "RANGE_FRAG_RETAIN ranges=%llu lanes=%llu batches=%llu oversize_batches=%llu "
        "slot_cap=%llu total_slot_capacity=%llu retained_ranges=%llu nonretained_ranges=%llu "
        "replayed=%llu replay_rows=%llu replay_order_calls=%llu replay_order_desc=%llu replay_expand_s=%.6f\n",
        (unsigned long long)K, (unsigned long long)nlanes, (unsigned long long)batches,
        (unsigned long long)oversize_batches, (unsigned long long)e.plan_slots,
        (unsigned long long)(nlanes * e.plan_slots),
        (unsigned long long)retained_count, (unsigned long long)oversize_count,
        (unsigned long long)replayed_count,
        (unsigned long long)replay_rows,
        (unsigned long long)replay_work.order_calls,
        (unsigned long long)replay_work.order_desc,
        replay_work.expand_s);
    std::vector<bool> produced(static_cast<size_t>(K), false);
    for (u64 g = 0; g < K; ++g) produced[size_t(g)] = prod[size_t(g)] != 0;
    finiteemit::MarkerCredit::report("wires_run");
    return produced;
}

static void frag_run(const std::string& raw, const std::string& cols,
                     const std::string& map, u64 workers, u64 grant, u64 cap,
                     u64 lanes, const std::string& plan_path,
                     const std::string& ranges_path, const std::string& workdir,
                     const std::string& xsa_finish_path, const std::string& xsa_path,
                     const std::vector<u64>& ids) {
    FragPlan plan = load_frag_plan(plan_path);
    FragPlan rp = load_frag_plan(ranges_path);
    check(plan.n == rp.n && plan.m == rp.m && plan.jobs == rp.jobs &&
          plan.ranges == rp.ranges && plan.target == rp.target,
          "fragment ranges/plan mismatch");
    check(plan.workers == workers && plan.grant == grant && plan.cap == cap,
          "fragment run geometry differs from plan");
    set_plan_target(plan);
    rn::Engine e(raw, cols, workers, grant, cap, true);
    check(e.n + 1 == plan.n && e.m == plan.m && e.emit->plan.jobs.size() == plan.jobs,
          "fragment run view/plan mismatch");
    if (!std::getenv("RANGE_NATIVE_POSTINGS"))
        setenv("RANGE_NATIVE_POSTINGS", (workdir + "/state/postings.run").c_str(), 1);
    emit_ranges_with_engine(e, raw, cols, map, workers, grant, cap, lanes, rp.r,
                            workdir, xsa_finish_path, xsa_path, ids);
}

// One Engine/Route build serves the plan, Wires and replay stages of one
// production run.  The Rust coordinator owns the journal and the artifact
// checks, and drives this session with short commands on stdin after each
// stage's completion line on stdout.  This keeps the one-command surface and
// journaled adoption/refusal unchanged while building Route exactly once.
static void session_stage(const char* name) {
    std::printf("RANGE_FRAG_STAGE %s\n", name);
    std::fflush(stdout);
}

static void frag_session(const std::string& raw, const std::string& cols,
                         const std::string& map, u64 workers, u64 grant, u64 cap,
                         u64 lanes, const std::string& plan_path,
                         const std::string& ranges_path, const std::string& workdir,
                         const std::string& xsa_finish_path, const std::string& xsa_path) {
    std::signal(SIGPIPE, SIG_IGN);
    check(workers && grant && cap && lanes, "fragment session geometry");
    const char* target_env = std::getenv("RANGE_NATIVE_PLAN_TARGET");
    check(target_env && *target_env, "fragment session target");
    const u64 target = std::stoull(target_env);
    check(target > 0, "fragment session target positive");
    setenv("BOUNDARY_FAST_EDGES", "1", 1);
    std::filesystem::create_directories(workdir + "/state");
    if (!std::getenv("RANGE_NATIVE_POSTINGS"))
        setenv("RANGE_NATIVE_POSTINGS", (workdir + "/state/postings.route").c_str(), 1);
    const double route_cpu0 = process_cpu_s();
    const double route_t0 = now_s();
    rn::Engine e(raw, cols, workers, grant, cap, true);
    const double route_wall = now_s() - route_t0;
    const double route_cpu = process_cpu_s() - route_cpu0;
    std::fprintf(stderr,
                 "RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=%.6f cpu_s=%.6f maxrss_kib=%ld\n",
                 route_wall, route_cpu, maxrss_kib());
    {
        const rawview::ProcIo io = rawview::proc_io();
        const rawview::ProcMem mem = rawview::proc_mem();
        const auto& ix = *e.ix;
        std::fprintf(stderr,
            "RANGE_FRAG_ROUTE_PHASES view_s=%.6f route_s=%.6f root_census_s=%.6f "
            "root_plan_s=%.6f root_encode_s=%.6f "
            "refine_s=%.6f refine_decode_s=%.6f refine_encode_s=%.6f refine_space_s=%.6f "
            "planner_s=%.6f prepare_s=%.6f engine_s=%.6f route_wall_s=%.6f route_cpu_s=%.6f "
            "refine_parents=%llu refine_steps=%llu refine_splits=%llu refine_unary=%llu "
            "refine_keep=%llu refine_write_offsets=%llu root_buckets=%llu final_bands=%llu "
            "max_depth=%llu refined_offsets=%llu root_offsets=%llu census_bytes=%llu "
            "posting_read_bytes=%llu posting_extent=%llu posting_peak=%llu posting_ram=%llu "
            "workers=%llu grant=%llu rchar=%llu wchar=%llu syscr=%llu syscw=%llu "
            "read_bytes=%llu write_bytes=%llu minflt=%llu majflt=%llu inblock=%llu "
            "oublock=%llu maxrss_kib=%llu pss_anon_kib=%llu pss_file_kib=%llu rss_kib=%llu "
            "vm_hwm_kib=%llu\n",
            e.view_s, e.route_build_s, ix.root_census_s,
            ix.root_plan_s, ix.root_encode_s, ix.refine_s, ix.refine_decode_s,
            ix.refine_encode_s, ix.refine_space_s, e.planner_s, e.prepare_s, e.total_s,
            route_wall, route_cpu, (unsigned long long)ix.refine_parents,
            (unsigned long long)ix.refine_steps, (unsigned long long)ix.refine_splits,
            (unsigned long long)ix.refine_unary, (unsigned long long)ix.refine_keep,
            (unsigned long long)ix.refine_write_offsets, (unsigned long long)ix.root_buckets,
            (unsigned long long)ix.final_bands, (unsigned long long)ix.max_depth_used,
            (unsigned long long)ix.refined_offsets, (unsigned long long)ix.root_offsets,
            (unsigned long long)ix.census_bytes, (unsigned long long)ix.posting_read,
            (unsigned long long)ix.posting_extent, (unsigned long long)ix.posting_peak,
            (unsigned long long)e.posting_ram, (unsigned long long)workers,
            (unsigned long long)grant, (unsigned long long)io.rchar,
            (unsigned long long)io.wchar, (unsigned long long)io.syscr,
            (unsigned long long)io.syscw, (unsigned long long)io.read_bytes,
            (unsigned long long)io.write_bytes, (unsigned long long)io.minflt,
            (unsigned long long)io.majflt, (unsigned long long)io.inblock,
            (unsigned long long)io.oublock, (unsigned long long)io.maxrss_kib,
            (unsigned long long)mem.pss_anon, (unsigned long long)mem.pss_file,
            (unsigned long long)mem.rss, (unsigned long long)mem.vm_hwm);
    }
    // Ranges whose fragment/chi/context artifacts this session produced while
    // sorting their jobs once for the Wires summary.  A resumed or restarted
    // session starts empty and replays every missing range through the
    // ordinary two-pass path.
    std::vector<bool> produced;
    OverlapEmitSummary overlap_emit;
    DirectM1Session session_direct;
    double plan_stage_s = 0, wires_stage_s = 0, run_stage_s = 0;
    std::string cmd;
    while (std::getline(std::cin, cmd)) {
        std::istringstream in(cmd);
        std::string op;
        in >> op;
        if (op.empty()) continue;
        if (op == "plan") {
            u64 ranges = 0;
            in >> ranges;
            check(!in.fail() && ranges >= 1, "fragment session plan ranges");
            const double tp0 = now_s();
            plan_with_engine(e, ranges, workers, grant, cap, target, plan_path);
            plan_stage_s += now_s() - tp0;
            session_stage("plan");
        } else if (op == "wires") {
            FragPlan p = load_frag_plan(plan_path);
            check(p.workers == workers && p.grant == grant && p.cap == cap,
                  "fragment wires geometry differs from plan");
            std::filesystem::create_directories(workdir + "/wires");
            std::filesystem::create_directories(workdir + "/carries");
            const char* direct_env = std::getenv("XSA_RANGE_DIRECT_M1_TMP");
            const std::string direct_tmp = direct_env ? std::string(direct_env) : std::string();
            session_direct.reset_for_wires(workdir, direct_tmp);
            auto clear_direct_artifacts = [&]() {
                if (!direct_tmp.empty()) {
                    ::unlink((direct_tmp + ".partial").c_str());
                    ::unlink(direct_m1_ckpt_path(workdir).c_str());
                    ::unlink(direct_m1_dir_path(workdir).c_str());
                }
            };
            clear_direct_artifacts();
            const double tw0 = now_s();
            overlap_emit = OverlapEmitSummary{};
            try {
                produced = wires_and_replay_with_engine(e, raw, cols, map, workers, grant,
                    cap, lanes, p, workdir, ranges_path, xsa_finish_path, xsa_path,
                    &overlap_emit, &session_direct);
            } catch (const DirectM1PendingCapacity& ex) {
                // Mixed shape whose ahead-of-gap retained bitstreams exceed the
                // reorder credit: retry the Wires stage on the exact staged
                // fallback instead of blocking before the Run stage can fill
                // the deferred gaps.
                std::fprintf(stderr,
                    "RANGE_FRAG_M1_FALLBACK reason=pending_credit ranges=%llu detail=%s\n",
                    (unsigned long long)p.ranges, ex.what());
                session_direct.clear();
                session_direct.disabled = true;
                clear_direct_artifacts();
                overlap_emit = OverlapEmitSummary{};
                produced = wires_and_replay_with_engine(e, raw, cols, map, workers, grant,
                    cap, lanes, p, workdir, ranges_path, xsa_finish_path, xsa_path,
                    &overlap_emit, &session_direct);
            }
            wires_stage_s += now_s() - tw0;
            session_stage("wires");
        } else if (op == "run") {
            std::vector<u64> ids;
            u64 id = 0;
            while (in >> id) ids.push_back(id);
            check(!in.fail() || in.eof(), "fragment session run ids");
            FragPlan plan = load_frag_plan(plan_path);
            FragPlan rp = load_frag_plan(ranges_path);
            check(plan.n == rp.n && plan.m == rp.m && plan.jobs == rp.jobs &&
                  plan.ranges == rp.ranges && plan.target == rp.target,
                  "fragment ranges/plan mismatch");
            check(plan.workers == workers && plan.grant == grant && plan.cap == cap,
                  "fragment run geometry differs from plan");
            check(e.n + 1 == plan.n && e.m == plan.m &&
                  e.emit->plan.jobs.size() == plan.jobs,
                  "fragment run view/plan mismatch");
            std::vector<u64> todo;
            const bool direct_ckpt = direct_m1_checkpoint_complete(workdir);
            for (u64 g : ids) {
                const bool files_exist =
                    std::filesystem::is_regular_file(workdir + "/fragments/frag." + num(g)) &&
                    std::filesystem::is_regular_file(workdir + "/full/range." + num(g) + "/chi") &&
                    std::filesystem::is_regular_file(workdir + "/full/range." + num(g) + "/tail");
                const bool have = files_exist &&
                    (direct_ckpt || (g < produced.size() && produced[size_t(g)]));
                if (!have) todo.push_back(g);
            }
            const double tr0 = now_s();
            const char* direct_env = std::getenv("XSA_RANGE_DIRECT_M1_TMP");
            const std::string direct_tmp = direct_env ? std::string(direct_env) : std::string();
            DirectM1Stream* dm = nullptr;
            bool finish_dm = false;
            const bool session_mixed_open = session_direct.stream && session_direct.mixed &&
                !session_direct.finished;
            const bool direct_incomplete = !direct_ckpt &&
                (std::filesystem::is_regular_file(direct_m1_dir_path(workdir)) ||
                 (!direct_tmp.empty() &&
                  std::filesystem::is_regular_file(direct_tmp + ".partial")));
            if (session_mixed_open) {
                // Same-session Run stage: fill the deferred oversize gaps in
                // the open ordered emitter, then write the checkpoint.
                check(!todo.empty(), "direct m1 mixed run stage has no deferred ranges");
                dm = session_direct.stream.get();
                dm->release_deferred();
                finish_dm = true;
            } else if (direct_incomplete) {
                // A prior helper session emitted ranges directly but never
                // wrote the checkpoint (for example it stopped after Wires).
                // Rebuild every range in lexical order so the resumed workdir
                // never mixes staged and direct fragments.
                check(ids.size() == rp.ranges,
                      "direct m1 incomplete state without a full range replay");
                todo.clear();
                for (u64 g = 0; g < rp.ranges; ++g) todo.push_back(g);
                session_direct.clear();
                session_direct.disabled = false;
                if (!direct_tmp.empty()) {
                    const CorpusCodes ccodes(cols + "/histogram");
                    session_direct.tmp = direct_tmp;
                    session_direct.workdir = workdir;
                    session_direct.stream = std::make_unique<DirectM1Stream>(
                        direct_tmp, workdir, ccodes.freq, rp.ranges);
                    session_direct.mixed = false;
                    session_direct.finished = false;
                    dm = session_direct.stream.get();
                    finish_dm = true;
                    std::fprintf(stderr,
                        "RANGE_FRAG_M1_REBUILD mode=run ranges=%llu\n",
                        (unsigned long long)rp.ranges);
                } else {
                    ::unlink(direct_m1_ckpt_path(workdir).c_str());
                    ::unlink(direct_m1_dir_path(workdir).c_str());
                }
            }
            if (!todo.empty()) {
                emit_ranges_with_engine(e, raw, cols, map, workers, grant, cap, lanes, rp.r,
                                        workdir, xsa_finish_path, xsa_path, todo, dm);
                if (finish_dm) {
                    const u64 runs_total = rp.r.empty() ? 0 :
                        rp.r.back().first_run + rp.r.back().runs;
                    const DirectM1Stats st = dm->finish(runs_total);
                    log_direct_m1(st);
                    session_direct.finished = true;
                    session_direct.mixed = false;
                    session_direct.deferred_ranges = 0;
                    session_direct.stream.reset();
                }
            } else if (overlap_emit.active && overlap_emit.ranges == ids.size())
                std::fprintf(stderr,
                    "RANGE_FRAG_RUN ranges=%llu lanes=%llu rows=%llu order_calls=%llu "
                    "order_desc=%llu expand_rows=%llu order_s=%.6f expand_s=%.6f wall_s=%.6f\n",
                    (unsigned long long)overlap_emit.ranges, (unsigned long long)lanes,
                    (unsigned long long)overlap_emit.rows,
                    (unsigned long long)overlap_emit.order_calls,
                    (unsigned long long)overlap_emit.order_desc,
                    (unsigned long long)overlap_emit.expand_rows,
                    overlap_emit.order_s, overlap_emit.expand_s, overlap_emit.wall_s);
            else
                std::fprintf(stderr, "RANGE_FRAG_RUN ranges=0 adopted_retained=%zu\n", ids.size());
            run_stage_s += now_s() - tr0;
            session_stage("run");
        } else if (op == "quit") {
            break;
        } else {
            check(false, "fragment session unknown command " + op);
        }
    }
    check(!(session_direct.stream && session_direct.mixed && !session_direct.finished),
          "direct m1 mixed stream unfinished at session end");
    std::fprintf(stderr,
                 "RANGE_FRAG_SESSION_PHASES plan_s=%.6f wires_s=%.6f run_s=%.6f session_wall_s=%.6f\n",
                 plan_stage_s, wires_stage_s, run_stage_s, now_s() - route_t0);
}

static void frag_assemble(const std::string& cols, u64 grant, u64 lanes,
                          const std::string& ranges_path, const std::string& workdir,
                          const std::string& out_path, const std::string& trailer_path) {
    FragPlan p = load_frag_plan(ranges_path);
    set_plan_target(p);
    const CorpusCodes codes(cols + "/histogram");
    const unsigned sa_stride = pf_sa_stride();
    std::vector<std::string> paths;
    std::vector<std::string> chi_paths;
    for (u64 g = 0; g < p.ranges; ++g) {
        paths.push_back(workdir + "/fragments/frag." + num(g));
        chi_paths.push_back(workdir + "/full/range." + num(g) + "/chi");
    }
    AssemblyProfile prof;
    const double t_assemble = now_s();
    write_full_container(out_path, codes, sa_stride, p.n, paths, chi_paths,
                         workdir + "/chi-union", grant, trailer_path, int(lanes), prof,
                         workdir);
    const double assemble_s = now_s() - t_assemble;
    print_assembly_profile(prof);
    std::fprintf(stderr, "RANGE_FRAG_ASSEMBLE_PHASES assemble_s=%.6f ranges=%llu bytes=%llu\n",
                 assemble_s, (unsigned long long)p.ranges,
                 (unsigned long long)std::filesystem::file_size(out_path));
    std::fprintf(stderr, "RANGE_FRAG_ASSEMBLE ranges=%llu bytes=%llu\n",
                 (unsigned long long)p.ranges,
                 (unsigned long long)std::filesystem::file_size(out_path));
}

} // namespace bf

int main(int argc, char** argv) {
    try {
        if (argc >= 10 && std::string(argv[1]) == "plan-native") {
            bf::frag_plan(argv[2], argv[3], std::stoull(argv[4]), std::stoull(argv[5]),
                          std::stoull(argv[6]), std::stoull(argv[7]), std::stoull(argv[8]),
                          argv[9]);
            return 0;
        }
        if (argc >= 11 && std::string(argv[1]) == "wires-native") {
            bf::frag_wires(argv[2], argv[3], std::stoull(argv[4]), std::stoull(argv[5]),
                           std::stoull(argv[6]), std::stoull(argv[7]), argv[8], argv[9], argv[10]);
            return 0;
        }
        if (argc >= 14 && std::string(argv[1]) == "run-native") {
            const char* session = std::getenv("XSA_RANGE_FRAGMENT_SESSION");
            if (session && std::string(session) == "1") {
                bf::frag_session(argv[2], argv[3], argv[4], std::stoull(argv[5]),
                                 std::stoull(argv[6]), std::stoull(argv[7]),
                                 std::stoull(argv[8]), argv[9], argv[10], argv[11],
                                 argv[12], argv[13]);
                return 0;
            }
            std::vector<uint64_t> ids;
            for (int i = 14; i < argc; ++i) ids.push_back(std::stoull(argv[i]));
            bf::frag_run(argv[2], argv[3], argv[4], std::stoull(argv[5]), std::stoull(argv[6]),
                         std::stoull(argv[7]), std::stoull(argv[8]), argv[9], argv[10],
                         argv[11], argv[12], argv[13], ids);
            return 0;
        }
        if (argc >= 9 && std::string(argv[1]) == "assemble-native") {
            bf::frag_assemble(argv[2], std::stoull(argv[3]), std::stoull(argv[4]),
                              argv[5], argv[6], argv[7], argv[8]);
            return 0;
        }
        if (argc >= 2 && std::string(argv[1]) == "selftest") {
            const std::string dir = argc > 2 ? argv[2] : "/tmp/boundary-lab-selftest";
            return bf::selftest(dir);
        }
        if (argc >= 9 && std::string(argv[1]) == "integrate") {
            const std::string raw = argv[2], cols = argv[3];
            const uint64_t workers = std::stoull(argv[4]), grant = std::stoull(argv[5]);
            const uint64_t cap = std::stoull(argv[6]), ranges = std::stoull(argv[8]);
            const uint64_t target = argc > 9 ? std::stoull(argv[9]) : 10000;
            const std::string canonical = argc > 10 ? argv[10] : "";
            return bf::integrate(raw, cols, workers, grant, cap, argv[7], ranges,
                                 target, canonical);
        }
        if (argc >= 8 && std::string(argv[1]) == "test-full-writer") {
            std::vector<std::string> chi;
            for (int i = 7; i < argc; ++i) chi.push_back(argv[i]);
            return bf::test_full_writer(argv[2], argv[3], argv[4], argv[5], argv[6], chi);
        }
        if (argc >= 12 && (std::string(argv[1]) == "integrate-full-fused" ||
                           std::string(argv[1]) == "integrate-full")) {
            const bool fused_mode = std::string(argv[1]) == "integrate-full-fused";
            const std::string raw = argv[2], cols = argv[3], map = argv[4];
            const uint64_t workers = std::stoull(argv[5]), grant = std::stoull(argv[6]);
            const uint64_t cap = std::stoull(argv[7]), ranges = std::stoull(argv[9]);
            const uint64_t target = std::stoull(argv[10]);
            bf::FullConfig full;
            full.enabled = true; full.fused = fused_mode; full.map = map;
            full.xsa_finish = argv[11]; full.xsa = argv[12];
            const std::string canonical = argc > 13 ? argv[13] : "";
            return bf::integrate(raw, cols, workers, grant, cap, argv[8], ranges,
                                 target, canonical, full);
        }
        if (argc >= 14 && (std::string(argv[1]) == "integrate-full-midrun-fused" ||
                           std::string(argv[1]) == "integrate-full-midrun")) {
            const bool fused_mode = std::string(argv[1]) == "integrate-full-midrun-fused";
            const std::string raw = argv[2], cols = argv[3], map = argv[4];
            const uint64_t workers = std::stoull(argv[5]), grant = std::stoull(argv[6]);
            const uint64_t cap = std::stoull(argv[7]), ranges = std::stoull(argv[9]);
            const uint64_t target = std::stoull(argv[10]);
            bf::FullConfig full;
            full.enabled = true; full.fused = fused_mode; full.map = map;
            full.continuation_boundary = int(std::stoull(argv[11]));
            full.xsa_finish = argv[12]; full.xsa = argv[13];
            const std::string canonical = argc > 14 ? argv[14] : "";
            return bf::integrate(raw, cols, workers, grant, cap, argv[8], ranges,
                                 target, canonical, full);
        }
        if (argc >= 12 && std::string(argv[1]) == "integrate-full-internal") {
            const std::string raw = argv[2], cols = argv[3], map = argv[4];
            const uint64_t workers = std::stoull(argv[5]), grant = std::stoull(argv[6]);
            const uint64_t cap = std::stoull(argv[7]), ranges = std::stoull(argv[9]);
            const uint64_t target = std::stoull(argv[10]);
            bf::FullConfig full;
            full.enabled = true; full.map = map;
            full.internal_boundary = int(std::stoull(argv[11]));
            full.xsa_finish = argv[12]; full.xsa = argv[13];
            const std::string canonical = argc > 14 ? argv[14] : "";
            return bf::integrate(raw, cols, workers, grant, cap, argv[8], ranges,
                                 target, canonical, full);
        }
        if (argc >= 11 && std::string(argv[1]) == "integrate-internal") {
            const std::string raw = argv[2], cols = argv[3];
            const uint64_t workers = std::stoull(argv[4]), grant = std::stoull(argv[5]);
            const uint64_t cap = std::stoull(argv[6]), ranges = std::stoull(argv[8]);
            const uint64_t target = std::stoull(argv[9]);
            bf::FullConfig full;
            full.internal_boundary = int(std::stoull(argv[10]));
            const std::string canonical = argc > 11 ? argv[11] : "";
            return bf::integrate(raw, cols, workers, grant, cap, argv[7], ranges,
                                 target, canonical, full);
        }
        if (argc >= 11 && std::string(argv[1]) == "integrate-midrun") {
            const std::string raw = argv[2], cols = argv[3];
            const uint64_t workers = std::stoull(argv[4]), grant = std::stoull(argv[5]);
            const uint64_t cap = std::stoull(argv[6]), ranges = std::stoull(argv[8]);
            const uint64_t target = std::stoull(argv[9]);
            bf::FullConfig full;
            full.continuation_boundary = int(std::stoull(argv[10]));
            const std::string canonical = argc > 11 ? argv[11] : "";
            return bf::integrate(raw, cols, workers, grant, cap, argv[7], ranges,
                                 target, canonical, full);
        }
        if (argc >= 14 && std::string(argv[1]) == "integrate-full-midrun") {
            const std::string raw = argv[2], cols = argv[3], map = argv[4];
            const uint64_t workers = std::stoull(argv[5]), grant = std::stoull(argv[6]);
            const uint64_t cap = std::stoull(argv[7]), ranges = std::stoull(argv[9]);
            const uint64_t target = std::stoull(argv[10]);
            bf::FullConfig full;
            full.enabled = true; full.map = map;
            full.continuation_boundary = int(std::stoull(argv[11]));
            full.xsa_finish = argv[12]; full.xsa = argv[13];
            const std::string canonical = argc > 14 ? argv[14] : "";
            return bf::integrate(raw, cols, workers, grant, cap, argv[8], ranges,
                                 target, canonical, full);
        }
        std::fprintf(stderr,
            "usage: boundary_lab selftest [OUTDIR]\n"
            "       boundary_lab integrate RAW COLS WORKERS GRANT CAP OUTDIR RANGES [PLAN_TARGET] [CANONICAL]\n"
            "       boundary_lab integrate-full RAW COLS MAP WORKERS GRANT CAP OUTDIR RANGES PLAN_TARGET XSA_FINISH XSA [CANONICAL]\n"
            "       boundary_lab integrate-full-fused RAW COLS MAP WORKERS GRANT CAP OUTDIR RANGES PLAN_TARGET XSA_FINISH XSA [CANONICAL]\n"
            "       boundary_lab integrate-full-midrun-fused RAW COLS MAP WORKERS GRANT CAP OUTDIR RANGES PLAN_TARGET MID_BOUNDARY XSA_FINISH XSA [CANONICAL]\n");
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "BOUNDARY_LAB_FATAL: %s\n", e.what());
        return 1;
    }
}
