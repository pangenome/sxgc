// Private boundary-fragment lab.  Not a product entry point.
#define M1_BLOCK_RUNS XSA_FINISH_M1_BLOCK_RUNS
#define main xsa_finish_embedded_main
#include "../../../xsa/runtime/bit6/xsa_finish.cpp"
#undef main
#undef M1_BLOCK_RUNS
#define RANGE_NATIVE_NO_MAIN
#include "../../../xsa/runtime/pfp/range_native.cpp"
#undef RANGE_NATIVE_NO_MAIN

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <set>
#include <stdexcept>
#include <sys/resource.h>

namespace bf {
using u64 = uint64_t; using u32 = uint32_t; using u8 = uint8_t;
using rowfinish::Blocks;
using rowfinish::CorpusCodes;
using rowfinish::GroupCarry;
static constexpr u64 BLOCK_RUNS = XSA_FINISH_M1_BLOCK_RUNS;
static constexpr u64 INF = rangesummary::INF64;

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
static constexpr u64 FRAG_VERSION = 1;
#pragma pack(push,1)
struct FragHeader {
    char magic[8];
    u64 version;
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
struct M13Disk { u64 run, cum, occ, code; };
#pragma pack(pop)

struct BlockFrag {
    BlockFragDisk d{};
    std::vector<u8> heads, lengths;
};
struct Frag {
    FragHeader h{};
    std::vector<BlockFrag> blocks;
    std::vector<M11Disk> m11;
    std::vector<M12Disk> m12;
    std::vector<M13Disk> m13;
    // Test-only end state, not serialized.  It lets the oracle compare the
    // m12/m13-relevant carry and open-run state without a side channel.
    u64 end_idx_row = 0, end_h = 0, end_top = 0, end_interior = INF;
    std::array<u64,256> end_occ{}, end_cum{}, end_lastSample{}, end_lastSampleOcc{};

    void write(const std::string& path) const {
        FragHeader h = this->h;
        h.header_bytes = sizeof(h);
        size_t payload = blocks.size() * sizeof(BlockFragDisk);
        for (const auto& b : blocks) payload += b.heads.size() + b.lengths.size();
        payload += m11.size() * sizeof(M11Disk) + m12.size() * sizeof(M12Disk) + m13.size() * sizeof(M13Disk);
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
        auto put = [&](const auto& v) {
            std::memcpy(out.data() + at, v.data(), v.size() * sizeof(v[0])); at += v.size() * sizeof(v[0]);
        };
        put(m11); put(m12); put(m13);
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
        auto take = [&](auto& v, u64 count, const char* what) {
            const size_t bytes = size_t(count) * sizeof(v[0]);
            check(at + bytes <= file.size(), path + std::string(": ") + what + " overrun fragment");
            if (count) std::memcpy(v.data(), file.data() + at, bytes);
            at += bytes;
        };
        size_t remaining = file.size() - at;
        check(f.h.m11_count <= remaining / sizeof(M11Disk), path + ": m11 count exceeds payload");
        remaining -= size_t(f.h.m11_count) * sizeof(M11Disk);
        check(f.h.m12_count <= remaining / sizeof(M12Disk), path + ": m12 count exceeds payload");
        remaining -= size_t(f.h.m12_count) * sizeof(M12Disk);
        check(f.h.m13_count <= remaining / sizeof(M13Disk), path + ": m13 count exceeds payload");
        f.m11.resize(size_t(f.h.m11_count)); f.m12.resize(size_t(f.h.m12_count));
        f.m13.resize(size_t(f.h.m13_count));
        take(f.m11, f.h.m11_count, "m11"); take(f.m12, f.h.m12_count, "m12");
        take(f.m13, f.h.m13_count, "m13");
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
static void append_bits(BitsOut& dst, const std::vector<u8>& bytes, u64 nbits) {
    check(bytes.size() == (nbits + 7) / 8, "packed bit byte count");
    for (u64 i = 0; i < nbits; ++i) dst.bit((bytes[size_t(i >> 3)] >> (i & 7)) & 1);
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
            frag.m13.push_back({k, cum[cur_c], occ[cur_c], cur_c});
            lastSample[cur_c] = k; lastSampleOcc[cur_c] = occ[cur_c];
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
        frag.h.m13_count = frag.m13.size();
        frag.end_idx_row = sample_row; frag.end_h = cur_h;
        frag.end_top = cur_top; frag.end_interior = cur_interior;
        frag.end_occ = occ; frag.end_cum = cum;
        frag.end_lastSample = lastSample; frag.end_lastSampleOcc = lastSampleOcc;
        return std::move(frag);
    }
};

} // namespace bf

namespace bf {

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
};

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
    std::vector<M11Disk> m11; std::vector<M12Disk> m12; std::vector<M13Disk> m13;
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
        m13.insert(m13.end(), f.m13.begin(), f.m13.end());
        prev = &f;
    }
    check(row_at == n, "fragments cover " + num(row_at) + " rows, expected " + num(n));
    check(!prev->h.open_flag, "corpus ends inside an open fragment run");
    check(run_at > 0, "fragments contain no runs");
    a.runs = run_at; a.rows = row_at;

    // m1: sort segment references by canonical block/run and concatenate the
    // unpadded bitstreams before the one production padding call per block.
    std::sort(block_refs.begin(), block_refs.end(), [](const BlockFrag* x, const BlockFrag* y) {
        return std::tie(x->d.block_index, x->d.first_run) <
               std::tie(y->d.block_index, y->d.first_run);
    });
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
    std::sort(m11.begin(), m11.end(), [](const M11Disk& x, const M11Disk& y) { return x.run < y.run; });
    for (u64 i = 0; i < want11; ++i) {
        check(m11[size_t(i)].run == i * stride, "m11 sample run grid");
        a.m11.push_back(m11[size_t(i)].tail);
    }

    // m12: exact global run-start sample set, including row zero.
    const u64 want12 = (run_at + PF_RUNSTART_STRIDE - 1) / PF_RUNSTART_STRIDE;
    check(m12.size() == want12, "m12 sample count " + num(m12.size()) +
          " != " + num(want12));
    std::sort(m12.begin(), m12.end(), [](const M12Disk& x, const M12Disk& y) { return x.run < y.run; });
    for (u64 i = 0; i < want12; ++i) {
        check(m12[size_t(i)].run == i * PF_RUNSTART_STRIDE, "m12 sample run grid");
        check(m12[size_t(i)].row < n, "m12 run-start row outside corpus");
        a.m12.push_back(m12[size_t(i)].row);
    }

    // m13: per-symbol samples are already emitted in global run order by the
    // ranges; group them and reconstruct the same strides production writes.
    std::vector<std::vector<M13Disk>> per(256);
    for (const auto& s : m13) {
        check(s.code < 256 && s.run < run_at, "m13 sample code/run range");
        per[s.code].push_back(s);
    }
    u64 m13_total = 0;
    for (unsigned c = 0; c < 256; ++c) {
        auto& v = per[c];
        std::stable_sort(v.begin(), v.end(), [](const M13Disk& x, const M13Disk& y) {
            return x.run < y.run;
        });
        const u64 total = code_runs[c];
        check((total != 0) == !v.empty(), "m13 sample presence disagrees with code run count");
        u64 prev_run = 0, prev_occ = 0;
        for (size_t i = 0; i < v.size(); ++i) {
            check(v[i].run < run_at && v[i].occ < total, "m13 sample run/occ range");
            if (i) {
                check(v[i].run > prev_run && v[i].occ > prev_occ, "m13 sample order");
                check(v[i].occ - prev_occ <= PF_RUNDIR_OCC, "m13 sample occurrence gap");
            }
            check(v[i].occ - prev_occ <= PF_RUNDIR_OCC, "m13 first sample occurrence gap");
            a.dir_run[c].push_back(v[i].run);
            a.dir_cum[c].push_back(v[i].cum);
            a.dir_stride[c].push_back(i + 1 < v.size()
                ? uint16_t(v[i + 1].occ - v[i].occ) : 0);
            prev_run = v[i].run; prev_occ = v[i].occ;
        }
        if (!v.empty())
            check(total - prev_occ <= PF_RUNDIR_OCC, "m13 final occurrence gap");
        a.occ[c] = total;
        a.last_sample_occ[c] = v.empty() ? 0 : v.back().occ;
        m13_total += v.size();
    }
    check(m13_total == m13.size(), "m13 grouping count");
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
    StreamRunIndex samples;
    samples.row = n;
    samples.runStart = a.m12;
    std::copy(a.occ.begin(), a.occ.end(), samples.occ);
    std::copy(a.last_sample_occ.begin(), a.last_sample_occ.end(), samples.lastSampleOcc);
    for (unsigned c = 0; c < 256; ++c) {
        samples.dirRun[c] = a.dir_run[c]; samples.dirCum[c] = a.dir_cum[c];
        samples.dirStride[c] = a.dir_stride[c];
    }
    write_tail_members(out, codes, sa_stride, n, a.runs, a.m11, samples);
    out.finish(n, 1, a.runs, 1ull | 8 | 16 | PF_FLAG_M1_BLOCKED | 256 | 512);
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

static int selftest(const std::string& dir) {
    std::filesystem::remove_all(dir);
    std::filesystem::create_directories(dir);
    const std::string hist_path = dir + "/histogram";
    std::array<u64,256> hist{};
    for (unsigned b = 0; b < 16; ++b) hist[b] = 1000 + b;
    write_file(hist_path, hist.data(), sizeof(hist));
    const CorpusCodes codes(hist_path);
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

struct EdgeInfo {
    bool valid = false, out_valid = false;
    u64 first = 512, last = 512, rows = 0;
    finiteemit::Span out{};
};

struct EdgeCache {
    rn::Engine& e;
    std::vector<EdgeInfo> v;
    u64 scans = 0, rows = 0;
    explicit EdgeCache(rn::Engine& e_) : e(e_), v(e_.emit->plan.jobs.size()) {}
    EdgeInfo& get(u64 j) {
        EdgeInfo& x = v[j];
        if (x.valid) return x;
        const auto job = e.emit->plan.jobs[j];
        finiteemit::Counts c;
        e.emit->order(j, job, e.arena.data(), e.sort_tmp.data(), c, false, nullptr, nullptr);
        finiteemit::Emit::ByteBits sink;
        e.emit->expand<2>(j, job, e.arena.data(), finiteemit::Span{}, e.marks.at(0),
                          sink, c, job.d);
        check(sink.rows == job.rows, "boundary scan row count");
        x.first = sink.first; x.last = sink.last; x.rows = sink.rows;
        if (job.exact) { x.out = job.anchor; x.out_valid = true; }
        else if (job.d) { x.out = e.emit->span(e.arena[job.d - 1]); x.out_valid = true; }
        x.valid = true;
        ++scans; rows += job.rows;
        return x;
    }
};

struct RangePlan {
    u64 j0 = 0, j1 = 0, row_base = 0, row_end = 0, rows = 0;
    u64 first_run = 0, runs = 0, first_byte = 512, last_byte = 512;
    finiteemit::Span prev_in{};
};
struct BoundaryPick { u64 j = 0, row_base = 0; finiteemit::Span prev_in{}; };

static std::vector<BoundaryPick> choose_boundaries(rn::Engine& e, u64 ranges,
                                                   EdgeCache& cache, u64& search_jobs) {
    const auto& jobs = e.emit->plan.jobs;
    const u64 J = jobs.size();
    check(ranges >= 1 && ranges <= J, "range count must be in [1,jobs]");
    std::vector<u64> row_at(J + 1, 0);
    for (u64 j = 0; j < J; ++j) row_at[j + 1] = row_at[j] + jobs[j].rows;
    check(row_at[J] == e.n, "route job row coverage");
    const u64 total_rows = e.n + 1;
    if (ranges == 1) return {};
    std::vector<u64> edge_row(J + 1, 0);
    for (u64 j = 1; j < J; ++j) edge_row[j] = row_at[j] + 1;
    edge_row[J] = total_rows;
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
        u64 best_j = 0, best_dist = ~0ull;
        u64 radius = 0;
        for (;;) {
            const u64 wlo = pos > radius ? std::max(lo_j, pos - radius) : lo_j;
            const u64 whi = std::min(hi_j, pos + radius);
            for (u64 j = wlo; j <= whi; ++j) {
                const EdgeInfo& left = cache.get(j - 1);
                const EdgeInfo& right = cache.get(j);
                if (left.last == right.first) continue; // continuation of one run
                const u64 d = edge_row[j] > target ? edge_row[j] - target : target - edge_row[j];
                if (d < best_dist) { best_dist = d; best_j = j; }
            }
            if (best_j || (wlo == lo_j && whi == hi_j)) break;
            radius = radius ? radius * 2 : 1;
        }
        check(best_j, "no fresh job edge found for range " + num(g) +
              " (search bound reached)");
        BoundaryPick b;
        b.j = best_j; b.row_base = edge_row[best_j];
        const EdgeInfo& left = cache.get(best_j - 1);
        check(left.out_valid, "boundary job has no row-out seam");
        b.prev_in = left.out;
        out.push_back(b);
        prev_j = best_j;
    }
    search_jobs = cache.scans;
    return out;
}

static std::vector<RangePlan> make_ranges(rn::Engine& e, u64 range_count,
                                          const std::vector<BoundaryPick>& bounds) {
    const auto& jobs = e.emit->plan.jobs;
    const u64 J = jobs.size();
    std::vector<RangePlan> r(range_count);
    u64 prev_j = 0, prev_row = 0;
    for (u64 g = 0; g < range_count; ++g) {
        RangePlan x;
        x.j0 = prev_j;
        x.j1 = g == range_count - 1 ? J : bounds[g].j;
        x.row_base = prev_row;
        x.row_end = g == range_count - 1 ? e.n + 1 : bounds[g].row_base;
        x.rows = x.row_end - x.row_base;
        if (g) x.prev_in = bounds[g - 1].prev_in;
        check(x.j1 > x.j0 && x.row_end > x.row_base, "empty range");
        r[g] = x;
        prev_j = x.j1; prev_row = x.row_end;
    }
    check(prev_j == J && prev_row == e.n + 1, "range cover");
    return r;
}

// MODE=1 emits the exact row (position, LCP, tag) without materializing the
// sideband; m1/m12/m13 need only those row fields.
template<class Consumer>
struct ForwardRows {
    Consumer& consumer;
    void put(const finiteemit::Row& r, const u8*, u64) { consumer.put(r); }
    void put_byte(unsigned) {}
    void finish() {}
};

template<class Consumer>
static u64 scan_range_rows(rn::Engine& e, const RangePlan& r,
                           const finiteemit::Span& prev_in, Consumer& consumer,
                           u64& jobs_expanded, u64& job_rows_expanded) {
    finiteemit::Span prev = prev_in;
    u64 rows = 0;
    if (r.row_base == 0) {
        finiteemit::Row sentinel = finiteemit::row(e.n, 0, e.view->end_predecessor());
        consumer.put(sentinel); ++rows;
    }
    for (u64 j = r.j0; j < r.j1; ++j) {
        const auto job = e.emit->plan.jobs[j];
        finiteemit::Counts c;
        e.emit->order(j, job, e.arena.data(), e.sort_tmp.data(), c);
        ForwardRows<Consumer> sink{consumer};
        e.emit->expand<1>(j, job, e.arena.data(), prev, e.marks.at(0), sink, c, job.d);
        rows += job.rows; ++jobs_expanded; job_rows_expanded += job.rows;
        if (job.exact) prev = job.anchor;
        else { check(job.d > 0, "empty ordinary job"); prev = e.emit->span(e.arena[job.d - 1]); }
    }
    check(rows == r.rows, "range row scan coverage " + num(rows) + " != " + num(r.rows));
    return rows;
}

struct FragRowSink {
    FragEncoder& enc;
    const rangesummary::CodeMap& codes;
    u64 rows = 0;
    void put(const finiteemit::Row& r) {
        const unsigned b = unsigned(r.tag & 511);
        const u64 p = u64(r.p) | (u64((r.tag >> 9) & 2047) << 32);
        const u64 h = u64(r.h) | (u64((r.tag >> 20) & 2047) << 32);
        enc.put_row(p, h, codes.code(b)); ++rows;
    }
};

struct IntegrationStats {
    u64 jobs = 0, ranges = 0, edge_jobs = 0, edge_rows = 0;
    u64 wires_jobs = 0, wires_rows = 0, fragment_jobs = 0, fragment_rows = 0;
    u64 fragment_bytes = 0, wire_bytes = 0, carry_bytes = 0, plan_bytes = 0;
    u64 job_dir_bytes = 0, route_builds = 1;
    double route_s = 0, boundary_s = 0, wires_s = 0, fragment_s = 0, assemble_s = 0;
};

static double now_s() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}
static long maxrss_kib() {
    rusage ru{}; getrusage(RUSAGE_SELF, &ru); return ru.ru_maxrss;
}
static double cpu_s() { return double(std::clock()) / CLOCKS_PER_SEC; }

static void write_bands_manifest(const std::string& path, u64 n,
                                 const std::vector<RangePlan>& ranges) {
    std::string s = "{\"rows\":" + num(n) + ",\"groups\":[";
    for (size_t g = 0; g < ranges.size(); ++g) {
        const auto& r = ranges[g];
        if (g) s += ',';
        s += "{\"first_row\":" + num(r.row_base) + ",\"rows\":" + num(r.rows) +
             ",\"first_run\":" + num(r.first_run) + ",\"runs\":" + num(r.runs) +
             ",\"intended_row\":" + num(r.row_base) +
             ",\"first_byte\":" + num(r.first_byte) + ",\"fresh\":true}";
    }
    s += "]}\n";
    write_file(path, s.data(), s.size());
}

static int integrate(const std::string& raw, const std::string& cols,
                     u64 workers, u64 grant, u64 cap, const std::string& outdir,
                     u64 range_count, u64 plan_target,
                     const std::string& canonical) {
    const double t_begin = now_s(), cpu_begin = cpu_s();
    std::filesystem::remove_all(outdir);
    std::filesystem::create_directories(outdir + "/wires");
    std::filesystem::create_directories(outdir + "/carries");
    std::filesystem::create_directories(outdir + "/fragments");
    IntegrationStats st;
    st.ranges = range_count;
    setenv("RANGE_NATIVE_PLAN_TARGET", num(plan_target).c_str(), 1);
    const double t_route = now_s();
    rn::Engine e(raw, cols, workers, grant, cap, true);
    st.route_s = now_s() - t_route;
    st.jobs = e.emit->plan.jobs.size();
    st.job_dir_bytes = st.jobs * sizeof(finiteemit::Job);
    const rangesummary::CodeMap codes(cols + "/histogram");
    const CorpusCodes ccodes(cols + "/histogram");
    const unsigned sa_stride = pf_sa_stride();

    const double t_boundary = now_s();
    EdgeCache edges(e);
    u64 search_jobs = 0;
    const std::vector<BoundaryPick> bounds = choose_boundaries(e, range_count, edges, search_jobs);
    std::vector<RangePlan> ranges = make_ranges(e, range_count, bounds);
    st.edge_jobs = edges.scans; st.edge_rows = edges.rows;
    st.boundary_s = now_s() - t_boundary;
    check(edges.scans == search_jobs, "edge accounting");
    std::fprintf(stderr,
        "BOUNDARY_PLAN ranges=%llu jobs=%llu edge_jobs=%llu edge_rows=%llu target=%llu\n",
        (unsigned long long)range_count, (unsigned long long)st.jobs,
        (unsigned long long)st.edge_jobs, (unsigned long long)st.edge_rows,
        (unsigned long long)plan_target);
    for (u64 g = 0; g < range_count; ++g)
        std::fprintf(stderr,
            "BOUNDARY_RANGE g=%llu jobs=[%llu,%llu) rows=[%llu,%llu) count=%llu prev_in=%d\n",
            (unsigned long long)g, (unsigned long long)ranges[g].j0,
            (unsigned long long)ranges[g].j1, (unsigned long long)ranges[g].row_base,
            (unsigned long long)ranges[g].row_end, (unsigned long long)ranges[g].rows,
            int(g != 0));

    // Local per-range Wires scans, with local run indices.  No row or run spool
    // is written; only the O(1)-per-range summary leaves this phase.
    const double t_wires = now_s();
    pfprows::funnel::DirectScanCarry carry;
    std::vector<CarryIn> carry_in(range_count);
    carry_in[0].prev = e.n; carry_in[0].boundary_fresh = true;
    std::vector<std::array<u64,4>> all_fixes;
    u64 carry_checks = 0;
    u64 run_prefix = 0;
    u64 previous_last_byte = 512;
    for (u64 g = 0; g < range_count; ++g) {
        rn::ScanSink scan(codes, 0);
        rn::RowCollector collector(scan);
        u64 jobs_expanded = 0, rows_expanded = 0;
        scan_range_rows(e, ranges[g], ranges[g].prev_in, collector, jobs_expanded, rows_expanded);
        scan.finish();
        check(collector.rows == ranges[g].rows && scan.rows == ranges[g].rows,
              "wire scan row count");
        st.wires_jobs += jobs_expanded; st.wires_rows += rows_expanded;
        if (g) check(scan.out.first_b != previous_last_byte,
                     "range does not begin on a fresh run");
        previous_last_byte = scan.out.last_b;
        pfprows::funnel::DirectGroupScan sc = scan.out;
        for (unsigned c = 0; c < 256; ++c) {
            for (auto& k : sc.head[c]) k += run_prefix;
            for (auto& k : sc.tail[c]) k += run_prefix;
        }
        std::vector<std::pair<u64,std::array<u64,4>>> fixes;
        pfprows::funnel::direct_apply_scan(sc, ranges[g].row_base, ranges[g].rows,
                                           codes.n, carry, fixes);
        carry.idx_row = ranges[g].row_base + ranges[g].rows;
        std::sort(fixes.begin(), fixes.end(), [](const auto& a, const auto& b) { return a.first < b.first; });
        check(fixes.size() <= rangesummary::MAX_FIXES, "wire fix count");
        rangesummary::Wire w{};
        w.corpus_n = codes.n; w.group = g; w.first_row = ranges[g].row_base;
        w.rows = ranges[g].rows; w.first_run = run_prefix; w.runs = sc.runs;
        w.first_p = sc.first_p; w.first_h = sc.first_h; w.first_b = sc.first_b;
        w.last_p = sc.last_p; w.last_h = sc.last_h; w.last_b = sc.last_b;
        w.first_run_fields = sc.first_run; w.last_run_fields = sc.last_run;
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
        for (u64 i = 0; i < w.new_fixes; ++i) all_fixes.push_back(w.fixes[i]);
        ranges[g].first_run = run_prefix; ranges[g].runs = sc.runs;
        ranges[g].first_byte = sc.first_b; ranges[g].last_byte = sc.last_b;
        run_prefix += sc.runs;
        if (g + 1 < range_count) {
            CarryIn nx;
            nx.run_base = run_prefix; nx.idx_row = ranges[g].row_end;
            nx.open = false; nx.c = u8(sc.last_run.code);
            nx.top = sc.last_run.top; nx.interior = sc.last_run.interior;
            nx.prev = sc.last_p; nx.boundary_fresh = true;
            std::copy(carry.occ.begin(), carry.occ.end(), nx.occ.begin());
            std::copy(carry.cum.begin(), carry.cum.end(), nx.cum.begin());
            std::copy(carry.lastSample.begin(), carry.lastSample.end(), nx.lastSample.begin());
            std::copy(carry.lastSampleOcc.begin(), carry.lastSampleOcc.end(), nx.lastSampleOcc.begin());
            // Independent production cross-check of the compact m12/m13
            // carry.  The full GroupCarry also carries chi sweep transforms
            // and cumulative m13 fixes, which global section assembly does
            // not need and therefore does not serialize.
            rowfinish::BandBoundary next{ranges[g + 1].row_base, ranges[g + 1].rows,
                              run_prefix, true};
            GroupCarry gc = rowfinish::carry_from_summary(w, next, codes.n, all_fixes);
            check(gc.row_base == ranges[g + 1].row_base && gc.run_base == nx.run_base &&
                  gc.idx_row == nx.idx_row && gc.prev == nx.prev && gc.c == nx.c &&
                  gc.len == 0 && gc.top == nx.top && gc.interior == nx.interior &&
                  gc.open == nx.open && gc.boundary_fresh && gc.occ == nx.occ &&
                  gc.cum == nx.cum && gc.lastSample == nx.lastSample &&
                  gc.lastSampleOcc == nx.lastSampleOcc,
                  "compact carry differs from production GroupCarry");
            ++carry_checks;
            carry_in[g + 1] = nx;
        }
        std::fprintf(stderr,
            "BOUNDARY_WIRE g=%llu first_run=%llu runs=%llu rows=%llu first_byte=%llu last_byte=%llu fixes=%zu\n",
            (unsigned long long)g, (unsigned long long)ranges[g].first_run,
            (unsigned long long)ranges[g].runs, (unsigned long long)ranges[g].rows,
            (unsigned long long)ranges[g].first_byte,
            (unsigned long long)ranges[g].last_byte, fixes.size());
    }
    st.wires_s = now_s() - t_wires;
    const std::string manifest = outdir + "/bands.json";
    write_bands_manifest(manifest, e.n, ranges);
    st.plan_bytes = std::filesystem::file_size(manifest);
    for (u64 g = 0; g < range_count; ++g) {
        const std::string cp = outdir + "/carries/carry." + num(g);
        write_compact_carry(cp, g, ranges[g].row_base, ranges[g].rows, carry_in[g]);
        st.carry_bytes += std::filesystem::file_size(cp);
    }
    std::fprintf(stderr, "BOUNDARY_CARRY_CHECK compact_ranges=%llu production_fields_match=1\n",
                 (unsigned long long)carry_checks);

    // Second independent range pass: emit canonical-section fragments.  The
    // global run bases and sample state come from the compact Wires/carry
    // prefix, never from a global ordered row stream.
    const double t_frag = now_s();
    std::vector<Frag> fragments;
    for (u64 g = 0; g < range_count; ++g) {
        CarryIn in = read_compact_carry(outdir + "/carries/carry." + num(g), g,
                                        ranges[g].row_base, ranges[g].rows);
        check(in.run_base == ranges[g].first_run && in.idx_row == ranges[g].row_base &&
              !in.open && in.boundary_fresh,
              "compact carry does not match fresh range boundary");
        FragEncoder enc(g, ranges[g].row_base, ranges[g].rows, in, ccodes, sa_stride);
        FragRowSink sink{enc, codes, 0};
        u64 jobs_expanded = 0, rows_expanded = 0;
        scan_range_rows(e, ranges[g], ranges[g].prev_in, sink, jobs_expanded, rows_expanded);
        check(sink.rows == ranges[g].rows, "fragment row sink count");
        st.fragment_jobs += jobs_expanded; st.fragment_rows += rows_expanded;
        Frag f = enc.finish(true);
        check(!f.h.open_flag && f.h.runs_closed == ranges[g].runs,
              "fresh range fragment run/open state");
        const std::string fp = outdir + "/fragments/frag." + num(g);
        f.write(fp);
        st.fragment_bytes += std::filesystem::file_size(fp);
        fragments.push_back(std::move(f));
    }
    st.fragment_s = now_s() - t_frag;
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
    const AssemblyResult ar = assemble_sections(fragments, codes.n, sa_stride);
    check(ar.runs == run_prefix, "fragment/wire total run disagreement");
    write_section_container(section, ccodes, sa_stride, codes.n, ar);
    st.assemble_s = now_s() - t_assemble;

    if (!canonical.empty()) {
        std::filesystem::create_directories(outdir + "/compare");
        bool ok = true;
        u64 canonical_runs = 0;
        for (const auto& m : members(canonical)) if (m.id == 1) canonical_runs = m.count;
        check(canonical_runs == ar.runs, "canonical m1 run count differs from fragments");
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
    const double wall = now_s() - t_begin;
    std::fprintf(stderr,
        "BOUNDARY_INTEGRATION_PASS ranges=%llu jobs=%llu rows=%llu runs=%llu "
        "route_builds=%llu edge_jobs=%llu edge_rows=%llu wires_jobs=%llu wires_rows=%llu "
        "fragment_jobs=%llu fragment_rows=%llu fragment_bytes=%llu wire_bytes=%llu "
        "carry_bytes=%llu plan_bytes=%llu job_dir_bytes=%llu route_s=%.6f boundary_s=%.6f "
        "wires_s=%.6f fragment_s=%.6f assemble_s=%.6f wall_s=%.6f cpu_s=%.6f maxrss_kib=%ld "
        "mode=sequential-range-scans scaling_claim=0\n",
        (unsigned long long)st.ranges, (unsigned long long)st.jobs,
        (unsigned long long)codes.n, (unsigned long long)ar.runs,
        (unsigned long long)st.route_builds, (unsigned long long)st.edge_jobs,
        (unsigned long long)st.edge_rows, (unsigned long long)st.wires_jobs,
        (unsigned long long)st.wires_rows, (unsigned long long)st.fragment_jobs,
        (unsigned long long)st.fragment_rows, (unsigned long long)st.fragment_bytes,
        (unsigned long long)st.wire_bytes, (unsigned long long)st.carry_bytes,
        (unsigned long long)st.plan_bytes, (unsigned long long)st.job_dir_bytes,
        st.route_s, st.boundary_s, st.wires_s, st.fragment_s, st.assemble_s,
        wall, cpu_s() - cpu_begin, maxrss_kib());
    return 0;
}

} // namespace bf

int main(int argc, char** argv) {
    try {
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
        std::fprintf(stderr,
            "usage: boundary_lab selftest [OUTDIR]\n"
            "       boundary_lab integrate RAW COLS WORKERS GRANT CAP OUTDIR RANGES [PLAN_TARGET] [CANONICAL]\n");
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "BOUNDARY_LAB_FATAL: %s\n", e.what());
        return 1;
    }
}
