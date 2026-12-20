// Unconditional default production chi witness format since W56 (compiled
// under -DPFP_COMPRESSED_CHI_CHUNKS in every ordinary build).
//
// Immutable sorted compressed witness chunks for the exact chi path.
// A chi fragment file is a fixed little-endian header, a sequence of canonical
// Elias-Fano chunks (sorted unique text positions) and a fixed-size chunk
// index.  The index is searchable by position partition: every chunk carries
// its `[first,last]`, unique/raw counts, offset, encoded byte count, checksum
// and low-bit width.  Chunks are disjoint and strictly ordered, but *fragments*
// are not assumed disjoint -- the union path still merges fragment sets.
//
// The writer bounds memory with a spill buffer and a bounded-fan-in merge of
// unlinked scratch runs.  Canonical chunk boundaries depend only on the sorted
// unique sequence and `chunk_values`, never on arrival order, buffer flushes or
// spill boundaries, so the published file is byte-deterministic for a multiset
// and configuration.  The reader uses one file descriptor and bounded chunk
// buffers/cache (and an optional bounded multi-reader FD cache).
#pragma once

#include <algorithm>
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <functional>
#include <limits>
#include <list>
#include <atomic>
#include <condition_variable>
#include <memory>
#include <mutex>
#include <queue>
#include <unordered_map>
#include <stdexcept>
#include <string>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>
#include <utility>
#include <vector>

namespace chi_chunks {

static constexpr char MAGIC[8] = {'X', 'S', 'C', 'H', 'I', 'W', 'C', '1'};
static constexpr uint64_t VERSION = 1;
static constexpr uint64_t HEADER_BYTES = 192;
static constexpr uint64_t ENTRY_BYTES = 64;
static constexpr uint64_t CODEC_EF = 1;
static constexpr uint64_t FLAG_ZERO = 1;
static constexpr unsigned CODEC_SHIFT = 8;

static constexpr uint64_t HDR_MAGIC = 0;
static constexpr uint64_t HDR_VERSION = 8;
static constexpr uint64_t HDR_HEADER_BYTES = 16;
static constexpr uint64_t HDR_FLAGS = 24;
static constexpr uint64_t HDR_CORPUS_N = 32;
static constexpr uint64_t HDR_RAW_COUNT = 40;
static constexpr uint64_t HDR_UNIQUE_COUNT = 48;
static constexpr uint64_t HDR_FIRST = 56;
static constexpr uint64_t HDR_LAST = 64;
static constexpr uint64_t HDR_CHUNK_COUNT = 72;
static constexpr uint64_t HDR_INDEX_OFFSET = 80;
static constexpr uint64_t HDR_INDEX_BYTES = 88;
static constexpr uint64_t HDR_BODY_BYTES = 96;
static constexpr uint64_t HDR_RAW_CHECKSUM = 104;
static constexpr uint64_t HDR_UNIQUE_CHECKSUM = 112;
static constexpr uint64_t HDR_BODY_CHECKSUM = 120;
static constexpr uint64_t HDR_INDEX_CHECKSUM = 128;
static constexpr uint64_t HDR_HEADER_CHECKSUM = 136;
static constexpr uint64_t HDR_RESERVED = 144;

static constexpr uint64_t ENT_FIRST = 0;
static constexpr uint64_t ENT_LAST = 8;
static constexpr uint64_t ENT_UNIQUE = 16;
static constexpr uint64_t ENT_RAW = 24;
static constexpr uint64_t ENT_OFFSET = 32;
static constexpr uint64_t ENT_BYTES = 40;
static constexpr uint64_t ENT_CHECKSUM = 48;
static constexpr uint64_t ENT_LOW_WIDTH = 56;

static constexpr uint64_t FNV_OFFSET = 1469598103934665603ULL;

[[noreturn]] inline void fail(const std::string& msg) {
    throw std::runtime_error("chi chunk " + msg);
}

inline uint64_t fnv1a_bytes(uint64_t h, const void* data, size_t n) {
    const uint8_t* p = static_cast<const uint8_t*>(data);
    for (size_t i = 0; i < n; ++i) { h ^= p[i]; h *= 1099511628211ULL; }
    return h;
}

inline uint64_t fnv1a_u64(uint64_t h, uint64_t v) {
    uint8_t b[8];
    for (unsigned i = 0; i < 8; ++i) b[i] = uint8_t(v >> (8 * i));
    return fnv1a_bytes(h, b, 8);
}

inline void put_u64(uint8_t* p, uint64_t v) {
    for (unsigned i = 0; i < 8; ++i) p[i] = uint8_t(v >> (8 * i));
}

inline uint64_t get_u64(const uint8_t* p) {
    uint64_t v = 0;
    for (unsigned i = 0; i < 8; ++i) v |= uint64_t(p[i]) << (8 * i);
    return v;
}

inline void write_all(int fd, const void* data, size_t n, const char* what) {
    const uint8_t* p = static_cast<const uint8_t*>(data);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::write(fd, p + at, n - at);
        if (z > 0) { at += size_t(z); continue; }
        if (z < 0 && errno == EINTR) continue;
        fail(std::string(what) + " failed: " + std::strerror(errno));
    }
}

inline void pwrite_all(int fd, const void* data, size_t n, uint64_t off, const char* what) {
    const uint8_t* p = static_cast<const uint8_t*>(data);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::pwrite(fd, p + at, n - at, off_t(off + at));
        if (z > 0) { at += size_t(z); continue; }
        if (z < 0 && errno == EINTR) continue;
        fail(std::string(what) + " failed: " + std::strerror(errno));
    }
}

inline void pread_all(int fd, void* data, size_t n, uint64_t off, const char* what) {
    uint8_t* p = static_cast<uint8_t*>(data);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::pread(fd, p + at, n - at, off_t(off + at));
        if (z > 0) { at += size_t(z); continue; }
        if (z == 0) fail(std::string(what) + " truncated");
        if (errno == EINTR) continue;
        fail(std::string(what) + " failed: " + std::strerror(errno));
    }
}

inline uint64_t ef_low_width(uint64_t universe, uint64_t count) {
    if (!count || universe <= count) return 0;
    const uint64_t q = universe / count;
    unsigned l = 0;
    while (l < 63 && (q >> (l + 1)) != 0) ++l;
    return l;
}

inline void ef_geometry(uint64_t universe, uint64_t count, uint64_t low_width,
                        uint64_t& low_bytes, uint64_t& high_bits) {
    low_bytes = (count * low_width + 7) / 8;
    high_bits = count ? ((universe - 1) >> low_width) + count : 0;
}

class BitWriter {
public:
    void put_lsb(uint64_t v, unsigned w) {
        for (unsigned i = 0; i < w; ++i) put_bit(unsigned((v >> i) & 1));
    }
    void put_bit(unsigned b) {
        acc_ |= uint8_t((b & 1u) << nbits_);
        if (++nbits_ == 8) flush_byte();
    }
    void put_zeros(uint64_t k) {
        while (k) {
            const unsigned take = unsigned(std::min<uint64_t>(k, 8 - nbits_));
            nbits_ += take;
            k -= take;
            if (nbits_ == 8) flush_byte();
        }
    }
    void finish() { if (nbits_) flush_byte(); }
    std::vector<uint8_t>& bytes() { return bytes_; }
    const std::vector<uint8_t>& bytes() const { return bytes_; }
private:
    void flush_byte() { bytes_.push_back(acc_); acc_ = 0; nbits_ = 0; }
    std::vector<uint8_t> bytes_;
    uint8_t acc_ = 0;
    unsigned nbits_ = 0;
};

class BitReader {
public:
    BitReader(const uint8_t* p, uint64_t limit_bits)
        : p_(p), limit_(limit_bits) {}
    unsigned get_bit() {
        if (pos_ >= limit_) fail("payload truncated");
        const unsigned b = unsigned((p_[pos_ >> 3] >> (pos_ & 7)) & 1u);
        ++pos_;
        return b;
    }
    uint64_t get_lsb(unsigned w) {
        uint64_t v = 0;
        for (unsigned i = 0; i < w; ++i) v |= uint64_t(get_bit()) << i;
        return v;
    }
    uint64_t pos() const { return pos_; }
private:
    const uint8_t* p_;
    uint64_t limit_;
    uint64_t pos_ = 0;
};

struct Metadata {
    uint64_t corpus_n = 0;
    uint64_t raw_count = 0;
    uint64_t unique_count = 0;
    uint64_t first = 0, last = 0;
    uint64_t chunk_count = 0;
    uint64_t index_offset = 0, index_bytes = 0;
    uint64_t body_bytes = 0;
    uint64_t raw_checksum = 0, unique_checksum = 0;
    uint64_t body_checksum = 0, index_checksum = 0;
    uint64_t flags = 0, codec = 0, version = 0, header_bytes = 0;
    bool zero_witness = false;
};

struct Entry {
    uint64_t first = 0, last = 0;
    uint64_t unique_count = 0, raw_count = 0;
    uint64_t data_offset = 0, data_bytes = 0;
    uint64_t checksum = 0;
    uint64_t low_width = 0;
};

struct WriterConfig {
    uint64_t chunk_values = 1u << 16;
    uint64_t buffer_values = 1u << 21;
    size_t max_open_runs = 32;
};

inline uint64_t env_positive(const char* name, uint64_t fallback, uint64_t max_value) {
    const char* v = std::getenv(name);
    if (!v || !*v) return fallback;
    if (std::strspn(v, "0123456789") != std::strlen(v))
        throw std::runtime_error(std::string(name) + " expects a positive integer");
    errno = 0;
    const unsigned long long want = std::strtoull(v, nullptr, 10);
    if (errno == ERANGE || want == 0 || want > max_value)
        throw std::runtime_error(std::string(name) + " is out of range");
    return uint64_t(want);
}

inline WriterConfig writer_config_from_env() {
    WriterConfig c;
    c.chunk_values = env_positive("PFP_CHI_CHUNK_VALUES", c.chunk_values, 1ull << 28);
    c.buffer_values = env_positive("PFP_CHI_BUFFER_VALUES", c.buffer_values, 1ull << 28);
    const uint64_t fanin = env_positive("PFP_CHI_MERGE_FANIN", c.max_open_runs, 256);
    if (fanin < 2) throw std::runtime_error("PFP_CHI_MERGE_FANIN must be in 2..256");
    c.max_open_runs = size_t(fanin);
    return c;
}

inline bool runtime_enabled() {
#ifdef PFP_COMPRESSED_CHI_CHUNKS
    const char* e = std::getenv("PFP_COMPRESSED_CHI_CHUNKS");
    if (e && *e && std::strcmp(e, "1") != 0)
        throw std::runtime_error(std::string("PFP_COMPRESSED_CHI_CHUNKS=") + e +
            " is retired: compressed chi chunks are the unconditional production format");
    return true;
#else
    return false;
#endif
}

inline uint64_t file_bytes(const std::string& path) {
    struct stat st {};
    if (::stat(path.c_str(), &st) != 0)
        fail("stat " + path + ": " + std::strerror(errno));
    return uint64_t(st.st_size);
}

class Writer {
public:
    Writer(const std::string& path, uint64_t corpus_n, WriterConfig cfg = writer_config_from_env())
        : path_(path), corpus_n_(corpus_n), cfg_(cfg) {
        if (!corpus_n_) throw std::runtime_error("chi chunk corpus extent must be positive");
        if (!cfg_.chunk_values || !cfg_.buffer_values)
            throw std::runtime_error("chi chunk config values must be positive");
        if (cfg_.max_open_runs < 2 || cfg_.max_open_runs > 256)
            throw std::runtime_error("chi chunk merge fanin must be in 2..256");
        fd_ = ::open(path_.c_str(), O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        if (fd_ < 0) fail("create " + path_ + ": " + std::strerror(errno));
        uint8_t zero[HEADER_BYTES];
        std::memset(zero, 0, sizeof(zero));
        write_all(fd_, zero, sizeof(zero), "header placeholder");
        file_pos_ = HEADER_BYTES;
        buf_.reserve(size_t(std::min<uint64_t>(cfg_.buffer_values, 1ull << 20)));
    }
    Writer(const Writer&) = delete;
    Writer& operator=(const Writer&) = delete;
    ~Writer() {
        for (auto& r : runs_) if (r.fd >= 0) { ::close(r.fd); r.fd = -1; }
        if (fd_ >= 0) { ::close(fd_); fd_ = -1; }
    }
    void add(uint64_t v) {
        if (finished_) throw std::runtime_error("chi chunk writer already finished");
        if (v >= corpus_n_) fail("witness position out of corpus extent");
        ++raw_count_;
        buf_.push_back(v);
        if (buf_.size() >= cfg_.buffer_values) spill();
    }
    void finish();
    bool finished() const { return finished_; }
    uint64_t raw_count() const { return raw_count_; }
    uint64_t unique_count() const { return unique_count_; }
    uint64_t chunk_count() const { return chunk_count_; }
    const std::string& path() const { return path_; }
private:
    struct Run {
        int fd = -1;
        uint64_t count = 0;
        Run() = default;
        explicit Run(int f, uint64_t n) : fd(f), count(n) {}
        Run(const Run&) = delete;
        Run& operator=(const Run&) = delete;
        Run(Run&& o) noexcept : fd(o.fd), count(o.count) { o.fd = -1; }
        Run& operator=(Run&& o) noexcept {
            if (this != &o) {
                if (fd >= 0) ::close(fd);
                fd = o.fd; count = o.count; o.fd = -1;
            }
            return *this;
        }
        ~Run() { if (fd >= 0) ::close(fd); }
    };
    int temp_fd() const {
        std::string tmpl = path_ + ".chi-XXXXXX";
        int fd = ::mkostemp(tmpl.data(), O_CLOEXEC);
        if (fd < 0) fail("create scratch " + tmpl + ": " + std::strerror(errno));
        if (::unlink(tmpl.c_str()) != 0) {
            ::close(fd);
            fail("unlink scratch " + tmpl + ": " + std::strerror(errno));
        }
        return fd;
    }
    void spill() {
        if (buf_.empty()) return;
        std::sort(buf_.begin(), buf_.end());
        const int fd = temp_fd();
        write_all(fd, buf_.data(), buf_.size() * sizeof(uint64_t), "spill run write");
        runs_.push_back(Run(fd, buf_.size()));
        buf_.clear();
    }
    Run merge_runs_to_temp(std::vector<Run> group) const;
    void reduce_runs();
    void close_chunk();
    void emit_distinct(uint64_t v, uint64_t mult);
    void feed_raw(uint64_t v);
    void write_header();

    std::string path_;
    uint64_t corpus_n_ = 0;
    WriterConfig cfg_;
    int fd_ = -1;
    uint64_t file_pos_ = HEADER_BYTES;
    uint64_t raw_count_ = 0, unique_count_ = 0, chunk_count_ = 0;
    uint64_t first_ = 0, last_ = 0;
    uint64_t raw_checksum_ = FNV_OFFSET, unique_checksum_ = FNV_OFFSET;
    uint64_t body_checksum_ = FNV_OFFSET, index_checksum_ = FNV_OFFSET;
    uint64_t body_bytes_ = 0;
    uint64_t index_offset_ = 0, index_bytes_ = 0;
    bool have_pending_ = false, finished_ = false, any_ = false;
    uint64_t pending_value_ = 0, pending_mult_ = 0;
    uint64_t chunk_raw_ = 0;
    std::vector<uint64_t> buf_, uniq_;
    std::vector<Run> runs_;
    std::vector<Entry> entries_;
};

inline void Writer::emit_distinct(uint64_t v, uint64_t mult) {
    if (uniq_.size() == cfg_.chunk_values) close_chunk();
    if (uniq_.empty()) chunk_raw_ = 0;
    uniq_.push_back(v);
    chunk_raw_ += mult;
    ++unique_count_;
    unique_checksum_ = fnv1a_u64(unique_checksum_, v);
    if (!any_) { first_ = v; any_ = true; }
    last_ = v;
}

inline void Writer::feed_raw(uint64_t v) {
    raw_checksum_ = fnv1a_u64(raw_checksum_, v);
    if (have_pending_ && v == pending_value_) { ++pending_mult_; return; }
    if (have_pending_) emit_distinct(pending_value_, pending_mult_);
    pending_value_ = v;
    pending_mult_ = 1;
    have_pending_ = true;
}

inline void Writer::close_chunk() {
    if (uniq_.empty()) return;
    const uint64_t first = uniq_.front(), last = uniq_.back();
    const uint64_t count = uniq_.size();
    if (last < first || last >= corpus_n_) fail("internal chunk bounds");
    const uint64_t universe = last - first + 1;
    const uint64_t l = ef_low_width(universe, count);
    if (l >= 64) fail("low width overflow");
    uint64_t low_bytes = 0, high_bits = 0;
    ef_geometry(universe, count, l, low_bytes, high_bits);
    BitWriter low, high;
    const uint64_t mask = l == 0 ? 0 : ((uint64_t(1) << l) - 1);
    uint64_t cursor = 0;
    for (uint64_t i = 0; i < count; ++i) {
        const uint64_t off = uniq_[size_t(i)] - first;
        if (l) low.put_lsb(off & mask, unsigned(l));
        const uint64_t mark = (off >> l) + i;
        if (mark < cursor) fail("internal high mark order");
        high.put_zeros(mark - cursor);
        high.put_bit(1);
        cursor = mark + 1;
    }
    low.finish();
    high.finish();
    if (low.bytes().size() != low_bytes) fail("internal low byte count");
    if (high.bytes().size() != (high_bits + 7) / 8) fail("internal high byte count");
    std::vector<uint8_t> data;
    data.reserve(size_t(low_bytes + high.bytes().size()));
    data.insert(data.end(), low.bytes().begin(), low.bytes().end());
    data.insert(data.end(), high.bytes().begin(), high.bytes().end());
    Entry e;
    e.first = first; e.last = last;
    e.unique_count = count; e.raw_count = chunk_raw_;
    e.data_offset = file_pos_;
    e.data_bytes = data.size();
    e.checksum = fnv1a_bytes(FNV_OFFSET, data.data(), data.size());
    e.low_width = l;
    write_all(fd_, data.data(), data.size(), "chunk data write");
    body_checksum_ = fnv1a_bytes(body_checksum_, data.data(), data.size());
    body_bytes_ += data.size();
    file_pos_ += data.size();
    entries_.push_back(e);
    ++chunk_count_;
    uniq_.clear();
    chunk_raw_ = 0;
}

inline Writer::Run Writer::merge_runs_to_temp(std::vector<Run> group) const {
    struct Cursor {
        int fd = -1;
        uint64_t count = 0, pos = 0;
        std::vector<uint64_t> block;
        size_t at = 0, len = 0;
    };
    constexpr size_t BLOCK = 4096;
    std::vector<Cursor> cur(group.size());
    struct Item { uint64_t value; uint32_t run; };
    auto later = [](const Item& a, const Item& b) { return a.value > b.value; };
    std::priority_queue<Item, std::vector<Item>, decltype(later)> heap(later);
    auto refill = [&](uint32_t idx) {
        Cursor& c = cur[idx];
        const uint64_t take = std::min<uint64_t>(BLOCK, c.count - c.pos);
        if (!take) fail("internal empty refill");
        c.block.resize(size_t(take));
        pread_all(c.fd, c.block.data(), size_t(take) * 8, c.pos * 8, "scratch run read");
        c.pos += take;
        c.at = 0; c.len = size_t(take);
    };
    for (size_t i = 0; i < group.size(); ++i) {
        cur[i].fd = group[i].fd;
        cur[i].count = group[i].count;
        if (!cur[i].count) continue;
        refill(uint32_t(i));
        heap.push({cur[i].block[0], uint32_t(i)});
    }
    const int out = temp_fd();
    std::vector<uint64_t> outbuf;
    outbuf.reserve(1u << 16);
    uint64_t total = 0;
    auto flush = [&] {
        if (!outbuf.empty()) {
            write_all(out, outbuf.data(), outbuf.size() * 8, "scratch merge write");
            outbuf.clear();
        }
    };
    while (!heap.empty()) {
        const Item top = heap.top(); heap.pop();
        outbuf.push_back(top.value);
        ++total;
        if (outbuf.size() == outbuf.capacity()) flush();
        Cursor& c = cur[top.run];
        if (c.at + 1 < c.len) {
            ++c.at;
            heap.push({c.block[c.at], top.run});
        } else if (c.pos < c.count) {
            refill(top.run);
            heap.push({c.block[0], top.run});
        }
    }
    flush();
    for (auto& r : group) if (r.fd >= 0) { ::close(r.fd); r.fd = -1; }
    return Run(out, total);
}

inline void Writer::reduce_runs() {
    while (runs_.size() > cfg_.max_open_runs) {
        std::vector<Run> group;
        group.reserve(cfg_.max_open_runs);
        for (size_t i = 0; i < cfg_.max_open_runs; ++i)
            group.push_back(std::move(runs_[i]));
        runs_.erase(runs_.begin(), runs_.begin() + ptrdiff_t(cfg_.max_open_runs));
        Run merged = merge_runs_to_temp(std::move(group));
        runs_.push_back(std::move(merged));
    }
}

inline void Writer::write_header() {
    uint8_t h[HEADER_BYTES];
    std::memset(h, 0, sizeof(h));
    std::memcpy(h + HDR_MAGIC, MAGIC, sizeof(MAGIC));
    const uint64_t flags = (CODEC_EF << CODEC_SHIFT) | (chunk_count_ ? 0 : FLAG_ZERO);
    put_u64(h + HDR_VERSION, VERSION);
    put_u64(h + HDR_HEADER_BYTES, HEADER_BYTES);
    put_u64(h + HDR_FLAGS, flags);
    put_u64(h + HDR_CORPUS_N, corpus_n_);
    put_u64(h + HDR_RAW_COUNT, raw_count_);
    put_u64(h + HDR_UNIQUE_COUNT, unique_count_);
    put_u64(h + HDR_FIRST, chunk_count_ ? first_ : 0);
    put_u64(h + HDR_LAST, chunk_count_ ? last_ : 0);
    put_u64(h + HDR_CHUNK_COUNT, chunk_count_);
    put_u64(h + HDR_INDEX_OFFSET, index_offset_);
    put_u64(h + HDR_INDEX_BYTES, index_bytes_);
    put_u64(h + HDR_BODY_BYTES, body_bytes_);
    put_u64(h + HDR_RAW_CHECKSUM, raw_checksum_);
    put_u64(h + HDR_UNIQUE_CHECKSUM, unique_checksum_);
    put_u64(h + HDR_BODY_CHECKSUM, body_checksum_);
    put_u64(h + HDR_INDEX_CHECKSUM, index_checksum_);
    put_u64(h + HDR_HEADER_CHECKSUM, 0);
    const uint64_t sum = fnv1a_bytes(FNV_OFFSET, h, sizeof(h));
    put_u64(h + HDR_HEADER_CHECKSUM, sum);
    pwrite_all(fd_, h, sizeof(h), 0, "header write");
}

inline void Writer::finish() {
    if (finished_) return;
    raw_checksum_ = FNV_OFFSET;
    unique_checksum_ = FNV_OFFSET;
    body_checksum_ = FNV_OFFSET;
    uint64_t merged_raw = 0;
    struct Cursor {
        int fd = -1;
        uint64_t count = 0, pos = 0;
        std::vector<uint64_t> block;
        size_t at = 0, len = 0;
    };
    constexpr size_t BLOCK = 4096;
    if (runs_.empty() && buf_.empty()) {
        // zero-witness representation
    } else if (runs_.empty()) {
        std::sort(buf_.begin(), buf_.end());
        for (uint64_t v : buf_) { feed_raw(v); ++merged_raw; }
        buf_.clear();
    } else {
        if (!buf_.empty()) spill();
        reduce_runs();
        std::vector<Cursor> cur(runs_.size());
        struct Item { uint64_t value; uint32_t run; };
        auto later = [](const Item& a, const Item& b) { return a.value > b.value; };
        std::priority_queue<Item, std::vector<Item>, decltype(later)> heap(later);
        auto refill = [&](uint32_t idx) {
            Cursor& c = cur[idx];
            const uint64_t take = std::min<uint64_t>(BLOCK, c.count - c.pos);
            if (!take) fail("internal final refill");
            c.block.resize(size_t(take));
            pread_all(c.fd, c.block.data(), size_t(take) * 8, c.pos * 8, "final run read");
            c.pos += take;
            c.at = 0; c.len = size_t(take);
        };
        for (size_t i = 0; i < runs_.size(); ++i) {
            cur[i].fd = runs_[i].fd;
            cur[i].count = runs_[i].count;
            if (!cur[i].count) continue;
            refill(uint32_t(i));
            heap.push({cur[i].block[0], uint32_t(i)});
        }
        while (!heap.empty()) {
            const Item top = heap.top(); heap.pop();
            feed_raw(top.value);
            ++merged_raw;
            Cursor& c = cur[top.run];
            if (c.at + 1 < c.len) {
                ++c.at;
                heap.push({c.block[c.at], top.run});
            } else if (c.pos < c.count) {
                refill(top.run);
                heap.push({c.block[0], top.run});
            }
        }
        for (auto& r : runs_) if (r.fd >= 0) { ::close(r.fd); r.fd = -1; }
        runs_.clear();
    }
    if (merged_raw != raw_count_)
        fail("writer raw count mismatch (" + std::to_string(merged_raw) + " != " +
             std::to_string(raw_count_) + ")");
    if (have_pending_) { emit_distinct(pending_value_, pending_mult_); have_pending_ = false; }
    if (!uniq_.empty()) close_chunk();
    if (!raw_count_) {
        if (!entries_.empty() || unique_count_ || any_) fail("internal zero-witness state");
    } else {
        if (entries_.empty() || !unique_count_) fail("internal non-empty witness state");
        first_ = entries_.front().first;
        last_ = entries_.back().last;
    }
    // chunk entries were appended with raw counts; verify aggregate before sealing
    uint64_t sum_unique = 0, sum_raw = 0;
    for (const auto& e : entries_) { sum_unique += e.unique_count; sum_raw += e.raw_count; }
    if (sum_unique != unique_count_ || sum_raw != raw_count_)
        fail("writer chunk count aggregate mismatch");
    // index
    index_offset_ = file_pos_;
    std::vector<uint8_t> idx;
    idx.reserve(entries_.size() * ENTRY_BYTES);
    for (const auto& e : entries_) {
        uint8_t b[ENTRY_BYTES];
        std::memset(b, 0, sizeof(b));
        put_u64(b + ENT_FIRST, e.first);
        put_u64(b + ENT_LAST, e.last);
        put_u64(b + ENT_UNIQUE, e.unique_count);
        put_u64(b + ENT_RAW, e.raw_count);
        put_u64(b + ENT_OFFSET, e.data_offset);
        put_u64(b + ENT_BYTES, e.data_bytes);
        put_u64(b + ENT_CHECKSUM, e.checksum);
        put_u64(b + ENT_LOW_WIDTH, e.low_width);
        idx.insert(idx.end(), b, b + ENTRY_BYTES);
    }
    index_bytes_ = idx.size();
    index_checksum_ = fnv1a_bytes(FNV_OFFSET, idx.data(), idx.size());
    write_all(fd_, idx.data(), idx.size(), "index write");
    file_pos_ += idx.size();
    write_header();
    if (::close(fd_) != 0) { fd_ = -1; fail("close failed: " + std::string(std::strerror(errno))); }
    fd_ = -1;
    finished_ = true;
}

// Bounded shared file-descriptor cache for chunk readers.  A Reader built with
// a cache keeps only its validated metadata/index in memory; the descriptor is
// opened on demand and at most `max_open` files are open at once across all
// readers and worker threads.  This is the bounded-FD credit the range-native
// assembly uses for >64 bands instead of one descriptor per fragment.
//
// Entries are addressed by a stable per-path id so a cursor refill never hashes
// a path.  The fast path only updates the reference count and LRU position
// under a short lock; open/close syscalls run outside the lock so a cache miss
// cannot serialise every merge worker behind one descriptor syscall.  Capacity
// is reserved under the lock before an open and never exceeds `max_open`.
class FdCache {
public:
    using Id = uint32_t;
    explicit FdCache(size_t max_open = 64)
        : max_open_(std::max<size_t>(1, max_open)) {
        struct rlimit rl {};
        if (::getrlimit(RLIMIT_NOFILE, &rl) == 0 && rl.rlim_cur != RLIM_INFINITY &&
            uint64_t(rl.rlim_cur) < uint64_t(max_open_) + 32) {
            fail("fd cache requires " + std::to_string(max_open_ + 32) +
                 " file descriptors but RLIMIT_NOFILE=" + std::to_string(rl.rlim_cur));
        }
    }
    FdCache(const FdCache&) = delete;
    FdCache& operator=(const FdCache&) = delete;
    ~FdCache() {
        std::lock_guard<std::mutex> lock(mu_);
        for (auto& e : entries_) if (e->fd >= 0) ::close(e->fd);
        entries_.clear();
        lru_.clear();
    }
    Id register_path(const std::string& path) {
        std::lock_guard<std::mutex> lock(mu_);
        auto it = path_ids_.find(path);
        if (it != path_ids_.end()) return it->second;
        if (entries_.size() >= size_t(UINT32_MAX)) fail("fd cache path id overflow");
        const Id id = Id(entries_.size());
        entries_.push_back(std::make_unique<Entry>());
        path_ids_.emplace(path, id);
        return id;
    }
    void pread(Id id, const std::string& path, void* data, size_t n, uint64_t off,
               const char* what) {
        int fd = -1;
        bool open_new = false;
        int victim_fd = -1;
        Entry* const entry = [&] {
            std::lock_guard<std::mutex> lock(mu_);
            if (id >= entries_.size()) fail("fd cache unknown id");
            return entries_[id].get();
        }();
        {
            std::unique_lock<std::mutex> lock(mu_);
            Entry& e = *entry;
            for (;;) {
                if (e.fd >= 0) {
                    e.users += 1;
                    if (e.in_lru) lru_.splice(lru_.end(), lru_, e.lru_it);
                    hits_.fetch_add(1, std::memory_order_relaxed);
                    fd = e.fd;
                    break;
                }
                if (e.opening) {
                    e.open_cv.wait(lock, [&] { return !e.opening; });
                    continue;
                }
                if (open_count_ < max_open_) {
                    ++open_count_;
                    e.opening = true;
                    open_new = true;
                } else {
                    // Evict the least recently used descriptor that no worker
                    // is currently reading through.  The capacity moves to the
                    // entry we are about to open; the victim is closed outside
                    // the lock before the new descriptor is opened.
                    Id victim = entries_.size();
                    for (Id id2 : lru_) {
                        const Entry& v = *entries_[id2];
                        if (v.fd >= 0 && v.users == 0) { victim = id2; break; }
                    }
                    if (victim == entries_.size()) {
                        ++cap_waiters_;
                        cap_cv_.wait(lock);
                        --cap_waiters_;
                        continue;
                    }
                    Entry& v = *entries_[victim];
                    victim_fd = v.fd;
                    v.fd = -1;
                    if (v.in_lru) { lru_.erase(v.lru_it); v.in_lru = false; }
                    e.opening = true;
                    open_new = true;
                    evictions_.fetch_add(1, std::memory_order_relaxed);
                }
                misses_.fetch_add(1, std::memory_order_relaxed);
                break;
            }
        }
        if (open_new) {
            if (victim_fd >= 0) ::close(victim_fd);
            const int opened = ::open(path.c_str(), O_RDONLY | O_CLOEXEC);
            if (opened < 0) {
                const int err = errno;
                bool cap_wake = false;
                {
                    std::lock_guard<std::mutex> lock(mu_);
                    entry->opening = false;
                    --open_count_;
                    cap_wake = cap_waiters_ > 0;
                }
                entry->open_cv.notify_all();
                if (cap_wake) cap_cv_.notify_one();
                fail("fd cache open " + path + ": " + std::strerror(err));
            }
            opens_.fetch_add(1, std::memory_order_relaxed);
            {
                std::lock_guard<std::mutex> lock(mu_);
                entry->fd = opened;
                entry->opening = false;
                entry->users = 1;
                entry->in_lru = true;
                lru_.push_back(id);
                entry->lru_it = std::prev(lru_.end());
                const size_t now = open_count_;
                size_t old = peak_open_.load(std::memory_order_relaxed);
                while (now > old &&
                       !peak_open_.compare_exchange_weak(old, now, std::memory_order_relaxed)) {}
                fd = opened;
            }
            entry->open_cv.notify_all();
        }
        try {
            pread_all(fd, data, n, off, what);
        } catch (...) {
            release(id);
            throw;
        }
        release(id);
    }
    void pread(const std::string& path, void* data, size_t n, uint64_t off,
               const char* what) {
        pread(register_path(path), path, data, n, off, what);
    }
    size_t max_open() const { return max_open_; }
    size_t peak_open() const { return peak_open_.load(std::memory_order_relaxed); }
    size_t open_count() const {
        std::lock_guard<std::mutex> lock(mu_);
        return open_count_;
    }
    size_t opens() const { return opens_.load(std::memory_order_relaxed); }
    size_t evictions() const { return evictions_.load(std::memory_order_relaxed); }
    size_t hits() const { return hits_.load(std::memory_order_relaxed); }
    size_t misses() const { return misses_.load(std::memory_order_relaxed); }
private:
    struct Entry {
        int fd = -1;
        uint32_t users = 0;
        bool opening = false;
        bool in_lru = false;
        std::list<Id>::iterator lru_it{};
        std::condition_variable open_cv;
    };
    void release(Id id) {
        bool wake = false;
        {
            std::lock_guard<std::mutex> lock(mu_);
            Entry& e = *entries_[id];
            if (e.users) --e.users;
            wake = (e.users == 0 && cap_waiters_ > 0);
        }
        if (wake) cap_cv_.notify_one();
    }
    size_t max_open_;
    mutable std::mutex mu_;
    std::condition_variable cap_cv_;
    size_t open_count_ = 0;
    uint32_t cap_waiters_ = 0;
    std::vector<std::unique_ptr<Entry>> entries_;
    std::unordered_map<std::string, Id> path_ids_;
    std::list<Id> lru_;
    std::atomic<size_t> peak_open_{0};
    std::atomic<size_t> opens_{0}, evictions_{0}, hits_{0}, misses_{0};
};

struct ReaderConfig {
    size_t max_cached_chunks = 4;
    uint64_t max_chunk_values = 1ull << 24;
    uint64_t max_chunk_bytes = 1ull << 30;
    bool verify_on_open = false;
};

// Bounded-memory forward cursor over one chunk file's values in a window.
class WindowCursor;
class ChunkBitStream;

class Reader {
public:
    explicit Reader(const std::string& path, ReaderConfig cfg = ReaderConfig(),
                    FdCache* cache = nullptr)
        : path_(path), cfg_(cfg), fd_cache_(cache) {
        fd_ = ::open(path_.c_str(), O_RDONLY | O_CLOEXEC);
        if (fd_ < 0) fail("open " + path_ + ": " + std::strerror(errno));
        struct stat st {};
        if (::fstat(fd_, &st) != 0) fail("stat " + path_ + ": " + std::strerror(errno));
        if (st.st_size < 0) fail("negative size " + path_);
        file_size_ = uint64_t(st.st_size);
        if (fd_cache_) fd_id_ = fd_cache_->register_path(path_);
        read_header();
        read_index();
        if (fd_cache_) {
            if (::close(fd_) != 0) fail("close " + path_ + ": " + std::strerror(errno));
            fd_ = -1;
        }
        if (cfg_.verify_on_open) verify_full();
    }
    // Descriptor-free readers read through the shared bounded cache; a Reader
    // without a cache keeps its own descriptor (the original API).
    void read_at(void* data, size_t n, uint64_t off, const char* what) const {
        if (fd_ >= 0) { pread_all(fd_, data, n, off, what); return; }
        if (!fd_cache_) fail("reader has no descriptor or fd cache (" + path_ + ")");
        fd_cache_->pread(fd_id_, path_, data, n, off, what);
    }
    Reader(const Reader&) = delete;
    Reader& operator=(const Reader&) = delete;
    ~Reader() { if (fd_ >= 0) ::close(fd_); }

    const Metadata& meta() const { return meta_; }
    const std::string& path() const { return path_; }
    const std::vector<Entry>& entries() const { return entries_; }

    // Verify every chunk payload checksum and the body checksum in one
    // sequential pass.  The chunk cursor below validates decoded structure as
    // it walks only the chunks intersecting a window.
    void validate_payload() const {
        std::vector<uint8_t> data;
        uint64_t body_sum = FNV_OFFSET;
        for (size_t i = 0; i < entries_.size(); ++i) {
            read_chunk_data(i, data);
            body_sum = fnv1a_bytes(body_sum, data.data(), data.size());
        }
        if (body_sum != meta_.body_checksum)
            fail("body checksum mismatch (" + path_ + ")");
    }

    template<class Fn>
    void for_each(Fn&& fn) {
        std::vector<uint8_t> data;
        std::vector<uint64_t> vals;
        uint64_t body_sum = FNV_OFFSET, uniq_sum = FNV_OFFSET;
        uint64_t total = 0, prev = 0;
        bool any = false;
        for (size_t i = 0; i < entries_.size(); ++i) {
            read_chunk_data(i, data);
            body_sum = fnv1a_bytes(body_sum, data.data(), data.size());
            decode_chunk(i, data, vals);
            if (!vals.empty()) {
                if (i > 0 && any && vals.front() <= prev)
                    fail("sequence not disjoint (" + path_ + ")");
                for (uint64_t v : vals) {
                    if (any && v <= prev) fail("sequence not strictly increasing (" + path_ + ")");
                    prev = v; any = true; ++total;
                    uniq_sum = fnv1a_u64(uniq_sum, v);
                    fn(v);
                }
            }
        }
        if (total != meta_.unique_count) fail("unique count mismatch (" + path_ + ")");
        if (body_sum != meta_.body_checksum) fail("body checksum mismatch (" + path_ + ")");
        if (uniq_sum != meta_.unique_checksum) fail("unique checksum mismatch (" + path_ + ")");
    }

    template<class Fn>
    void for_each_range(uint64_t lo, uint64_t hi, Fn&& fn) {
        if (lo >= hi || entries_.empty()) return;
        size_t i = 0;
        // entries are ordered and disjoint: first entry with last >= lo
        size_t a = 0, b = entries_.size();
        while (a < b) {
            const size_t m = a + (b - a) / 2;
            if (entries_[m].last < lo) a = m + 1; else b = m;
        }
        i = a;
        for (; i < entries_.size() && entries_[i].first < hi; ++i) {
            const auto& vals = cached_chunk(i);
            auto it = std::lower_bound(vals.begin(), vals.end(), lo);
            for (; it != vals.end() && *it < hi; ++it) fn(*it);
        }
    }

    bool lookup(uint64_t v) {
        if (v >= meta_.corpus_n || entries_.empty()) return false;
        size_t a = 0, b = entries_.size();
        while (a < b) {
            const size_t m = a + (b - a) / 2;
            if (entries_[m].last < v) a = m + 1; else b = m;
        }
        if (a >= entries_.size() || entries_[a].first > v) return false;
        const auto& vals = cached_chunk(a);
        return std::binary_search(vals.begin(), vals.end(), v);
    }

    uint64_t count_range(uint64_t lo, uint64_t hi) {
        uint64_t c = 0;
        for_each_range(lo, hi, [&](uint64_t) { ++c; });
        return c;
    }

    void verify_full() {
        for_each([](uint64_t) {});
        if (meta_.zero_witness) {
            if (!entries_.empty() || meta_.raw_count || meta_.unique_count)
                fail("zero-witness flag inconsistent (" + path_ + ")");
        } else if (entries_.empty() || meta_.unique_count == 0)
            fail("non-zero-witness file has no chunks (" + path_ + ")");
    }

    // Exact raw-multiset verification: the chunk's unique sequence must equal
    // the sorted unique sequence of the raw u64 file, and raw count/checksum
    // must match its sorted multiset.
    void verify_against_raw(const std::string& raw_path, uint64_t raw_bytes,
                            uint64_t* raw_unique_out = nullptr) const {
        if (raw_bytes % 8 != 0) fail("raw multiset length is not a multiple of 8");
        const uint64_t count = raw_bytes / 8;
        std::vector<uint64_t> vals;
        vals.resize(size_t(count));
        if (count) {
            int fd = ::open(raw_path.c_str(), O_RDONLY | O_CLOEXEC);
            if (fd < 0) fail("open raw multiset " + raw_path + ": " + std::strerror(errno));
            pread_all(fd, vals.data(), size_t(count) * 8, 0, "raw multiset read");
            ::close(fd);
        }
        for (uint64_t v : vals)
            if (v >= meta_.corpus_n) fail("raw multiset value out of corpus extent");
        std::sort(vals.begin(), vals.end());
        uint64_t raw_sum = FNV_OFFSET, uniq_sum = FNV_OFFSET;
        for (uint64_t v : vals) raw_sum = fnv1a_u64(raw_sum, v);
        std::vector<uint64_t> uniq;
        uniq.reserve(vals.size());
        for (uint64_t v : vals)
            if (uniq.empty() || uniq.back() != v) uniq.push_back(v);
        for (uint64_t v : uniq) uniq_sum = fnv1a_u64(uniq_sum, v);
        if (count != meta_.raw_count) fail("raw count mismatch against raw multiset");
        if (raw_sum != meta_.raw_checksum) fail("raw checksum mismatch against raw multiset");
        if (uniq.size() != meta_.unique_count) fail("unique count mismatch against raw multiset");
        if (uniq_sum != meta_.unique_checksum) fail("unique checksum mismatch against raw multiset");
        std::vector<uint64_t> decoded;
        decoded.reserve(size_t(meta_.unique_count));
        Reader& self = const_cast<Reader&>(*this);
        self.for_each([&](uint64_t v) { decoded.push_back(v); });
        if (decoded != uniq) fail("decoded sequence mismatch against raw multiset");
        if (raw_unique_out) *raw_unique_out = uniq.size();
    }

private:
    friend class WindowCursor;
    friend class ChunkBitStream;
    void read_header() {
        if (file_size_ < HEADER_BYTES) fail("truncated header (" + path_ + ")");
        uint8_t h[HEADER_BYTES];
        read_at(h, sizeof(h), 0, "header read");
        if (std::memcmp(h + HDR_MAGIC, MAGIC, sizeof(MAGIC)) != 0)
            fail("magic mismatch (" + path_ + ")");
        const uint64_t version = get_u64(h + HDR_VERSION);
        if (version != VERSION)
            fail("version mismatch (got " + std::to_string(version) + ", expected " +
                 std::to_string(VERSION) + "; " + path_ + ")");
        const uint64_t header_bytes = get_u64(h + HDR_HEADER_BYTES);
        if (header_bytes != HEADER_BYTES)
            fail("header length mismatch (" + path_ + ")");
        uint8_t copy[HEADER_BYTES];
        std::memcpy(copy, h, sizeof(copy));
        const uint64_t stored = get_u64(copy + HDR_HEADER_CHECKSUM);
        put_u64(copy + HDR_HEADER_CHECKSUM, 0);
        if (fnv1a_bytes(FNV_OFFSET, copy, sizeof(copy)) != stored)
            fail("header checksum mismatch (" + path_ + ")");
        for (uint64_t o = HDR_RESERVED; o < HEADER_BYTES; o += 8)
            if (get_u64(h + o) != 0) fail("reserved header fields nonzero (" + path_ + ")");
        meta_.version = version;
        meta_.header_bytes = header_bytes;
        meta_.flags = get_u64(h + HDR_FLAGS);
        meta_.codec = (meta_.flags >> CODEC_SHIFT) & 0xff;
        if (meta_.codec != CODEC_EF)
            fail("codec unsupported (got " + std::to_string(meta_.codec) + "; " + path_ + ")");
        if (meta_.flags & ~(FLAG_ZERO | (0xffull << CODEC_SHIFT)))
            fail("flags unsupported (" + path_ + ")");
        meta_.zero_witness = (meta_.flags & FLAG_ZERO) != 0;
        meta_.corpus_n = get_u64(h + HDR_CORPUS_N);
        meta_.raw_count = get_u64(h + HDR_RAW_COUNT);
        meta_.unique_count = get_u64(h + HDR_UNIQUE_COUNT);
        meta_.first = get_u64(h + HDR_FIRST);
        meta_.last = get_u64(h + HDR_LAST);
        meta_.chunk_count = get_u64(h + HDR_CHUNK_COUNT);
        meta_.index_offset = get_u64(h + HDR_INDEX_OFFSET);
        meta_.index_bytes = get_u64(h + HDR_INDEX_BYTES);
        meta_.body_bytes = get_u64(h + HDR_BODY_BYTES);
        meta_.raw_checksum = get_u64(h + HDR_RAW_CHECKSUM);
        meta_.unique_checksum = get_u64(h + HDR_UNIQUE_CHECKSUM);
        meta_.body_checksum = get_u64(h + HDR_BODY_CHECKSUM);
        meta_.index_checksum = get_u64(h + HDR_INDEX_CHECKSUM);
        if (!meta_.corpus_n) fail("corpus extent zero (" + path_ + ")");
        if (meta_.chunk_count > (UINT64_MAX / ENTRY_BYTES))
            fail("chunk count overflow (" + path_ + ")");
        if (meta_.index_bytes != meta_.chunk_count * ENTRY_BYTES)
            fail("index geometry mismatch (" + path_ + ")");
        if (meta_.index_offset != HEADER_BYTES + meta_.body_bytes)
            fail("body geometry mismatch (" + path_ + ")");
        if (meta_.index_offset + meta_.index_bytes < meta_.index_offset)
            fail("index offset overflow (" + path_ + ")");
        const uint64_t want_size = meta_.index_offset + meta_.index_bytes;
        if (file_size_ < want_size)
            fail("truncated (" + path_ + ": " + std::to_string(file_size_) + " < " +
                 std::to_string(want_size) + ")");
        if (file_size_ > want_size)
            fail("trailing bytes (" + path_ + ")");
        if (meta_.zero_witness) {
            if (meta_.chunk_count || meta_.raw_count || meta_.unique_count ||
                meta_.body_bytes || meta_.index_bytes || meta_.first || meta_.last)
                fail("zero-witness flag inconsistent (" + path_ + ")");
        } else {
            if (!meta_.chunk_count || meta_.unique_count == 0 || meta_.raw_count == 0)
                fail("empty chunk geometry without zero-witness flag (" + path_ + ")");
            if (meta_.raw_count < meta_.unique_count)
                fail("raw/unique count disagreement (" + path_ + ")");
            if (meta_.last < meta_.first || meta_.last >= meta_.corpus_n)
                fail("position extent out of corpus (" + path_ + ")");
        }
    }

    void read_index() {
        entries_.clear();
        if (!meta_.index_bytes) return;
        if (meta_.index_bytes > cfg_.max_chunk_bytes * 256)
            fail("index exceeds reader bound (" + path_ + ")");
        std::vector<uint8_t> idx(size_t(meta_.index_bytes));
        read_at(idx.data(), idx.size(), meta_.index_offset, "index read");
        if (fnv1a_bytes(FNV_OFFSET, idx.data(), idx.size()) != meta_.index_checksum)
            fail("index checksum mismatch (" + path_ + ")");
        entries_.resize(size_t(meta_.chunk_count));
        uint64_t sum_unique = 0, sum_raw = 0, sum_bytes = 0;
        uint64_t expect_off = HEADER_BYTES;
        for (size_t i = 0; i < entries_.size(); ++i) {
            const uint8_t* b = idx.data() + i * ENTRY_BYTES;
            Entry& e = entries_[i];
            e.first = get_u64(b + ENT_FIRST);
            e.last = get_u64(b + ENT_LAST);
            e.unique_count = get_u64(b + ENT_UNIQUE);
            e.raw_count = get_u64(b + ENT_RAW);
            e.data_offset = get_u64(b + ENT_OFFSET);
            e.data_bytes = get_u64(b + ENT_BYTES);
            e.checksum = get_u64(b + ENT_CHECKSUM);
            e.low_width = get_u64(b + ENT_LOW_WIDTH);
            if (!e.unique_count) fail("empty chunk entry (" + path_ + ")");
            if (e.last < e.first || e.last >= meta_.corpus_n)
                fail("partition bounds out of corpus (" + path_ + ")");
            if (e.raw_count < e.unique_count)
                fail("partition raw count below unique count (" + path_ + ")");
            if (e.unique_count > cfg_.max_chunk_values)
                fail("chunk value count exceeds reader bound (" + path_ + ")");
            if (e.data_bytes > cfg_.max_chunk_bytes)
                fail("chunk data bytes exceed reader bound (" + path_ + ")");
            if (i > 0 && e.first <= entries_[i - 1].last)
                fail("partitions not disjoint/monotone (" + path_ + ")");
            if (e.data_offset != expect_off)
                fail("data geometry mismatch (" + path_ + ")");
            const uint64_t universe = e.last - e.first + 1;
            const uint64_t l = ef_low_width(universe, e.unique_count);
            if (e.low_width != l)
                fail("low width mismatch (" + path_ + ")");
            uint64_t low_bytes = 0, high_bits = 0;
            ef_geometry(universe, e.unique_count, l, low_bytes, high_bits);
            if (e.data_bytes != low_bytes + (high_bits + 7) / 8)
                fail("encoded length mismatch (" + path_ + ")");
            expect_off += e.data_bytes;
            if (expect_off < e.data_offset) fail("data offset overflow (" + path_ + ")");
            sum_unique += e.unique_count;
            sum_raw += e.raw_count;
            sum_bytes += e.data_bytes;
            if (sum_unique < e.unique_count || sum_raw < e.raw_count || sum_bytes < e.data_bytes)
                fail("partition aggregate overflow (" + path_ + ")");
        }
        if (expect_off != meta_.index_offset) fail("body length mismatch (" + path_ + ")");
        if (sum_bytes != meta_.body_bytes) fail("body byte aggregate mismatch (" + path_ + ")");
        if (sum_unique != meta_.unique_count) fail("unique count mismatch (" + path_ + ")");
        if (sum_raw != meta_.raw_count) fail("raw count mismatch (" + path_ + ")");
        if (!meta_.zero_witness) {
            if (entries_.front().first != meta_.first || entries_.back().last != meta_.last)
                fail("extent mismatch (" + path_ + ")");
        }
    }

    void read_chunk_data(size_t i, std::vector<uint8_t>& data) const {
        const Entry& e = entries_[i];
        if (e.data_bytes > cfg_.max_chunk_bytes)
            fail("chunk data bytes exceed reader bound (" + path_ + ")");
        data.resize(size_t(e.data_bytes));
        if (e.data_bytes)
            read_at(data.data(), data.size(), e.data_offset, "chunk data read");
        if (fnv1a_bytes(FNV_OFFSET, data.data(), data.size()) != e.checksum)
            fail("checksum mismatch (chunk " + std::to_string(i) + "; " + path_ + ")");
    }

    void decode_chunk(size_t i, const std::vector<uint8_t>& data, std::vector<uint64_t>& out) const {
        const Entry& e = entries_[i];
        const uint64_t universe = e.last - e.first + 1;
        const uint64_t l = e.low_width;
        uint64_t low_bytes = 0, high_bits = 0;
        ef_geometry(universe, e.unique_count, l, low_bytes, high_bits);
        const uint64_t high_bytes = (high_bits + 7) / 8;
        if (data.size() != low_bytes + high_bytes)
            fail("payload length mismatch (chunk " + std::to_string(i) + "; " + path_ + ")");
        BitReader low(data.data(), e.unique_count * l);
        BitReader high(data.data() + low_bytes, high_bits);
        out.clear();
        out.reserve(size_t(e.unique_count));
        uint64_t cursor = 0, prev = 0;
        for (uint64_t k = 0; k < e.unique_count; ++k) {
            const uint64_t lo = l ? low.get_lsb(unsigned(l)) : 0;
            uint64_t mark = cursor;
            for (;;) {
                if (high.get_bit()) break;
                ++mark;
            }
            if (mark < k) fail("high mark underflow (chunk " + std::to_string(i) + "; " + path_ + ")");
            const uint64_t hi = mark - k;
            const __uint128_t off128 = (__uint128_t(hi) << l) | __uint128_t(lo);
            if (off128 >= __uint128_t(universe))
                fail("offset out of range (chunk " + std::to_string(i) + "; " + path_ + ")");
            const uint64_t off = uint64_t(off128);
            const uint64_t v = e.first + off;
            if (v > e.last) fail("value past partition end (chunk " + std::to_string(i) + "; " + path_ + ")");
            if (k == 0) {
                if (v != e.first) fail("partition first mismatch (chunk " + std::to_string(i) + "; " + path_ + ")");
            } else if (v <= prev) {
                fail("chunk not strictly increasing (chunk " + std::to_string(i) + "; " + path_ + ")");
            }
            out.push_back(v);
            prev = v;
            cursor = mark + 1;
        }
        if (cursor != high_bits)
            fail("high stream extent mismatch (chunk " + std::to_string(i) + "; " + path_ + ")");
        if (out.empty() || out.front() != e.first || out.back() != e.last)
            fail("partition extent mismatch (chunk " + std::to_string(i) + "; " + path_ + ")");
    }

    struct CachedChunk { size_t index; std::vector<uint64_t> values; };
    const std::vector<uint64_t>& cached_chunk(size_t i) {
        for (auto& c : cache_) if (c.index == i) return c.values;
        std::vector<uint8_t> data;
        read_chunk_data(i, data);
        CachedChunk c;
        c.index = i;
        decode_chunk(i, data, c.values);
        if (cache_.size() >= std::max<size_t>(1, cfg_.max_cached_chunks)) cache_.erase(cache_.begin());
        cache_.push_back(std::move(c));
        return cache_.back().values;
    }

    std::string path_;
    ReaderConfig cfg_;
    FdCache* fd_cache_ = nullptr;
    FdCache::Id fd_id_ = 0;
    int fd_ = -1;
    uint64_t file_size_ = 0;
    Metadata meta_;
    std::vector<Entry> entries_;
    std::vector<CachedChunk> cache_;
};

// Bounded per-cursor read block.  The two Elias-Fano streams of the active
// chunk are consumed sequentially through blocks of this many bytes, so a
// merge worker never materialises a chunk (let alone a fragment) per slice.
struct CursorConfig {
    size_t block_bytes = 4096;
};

// Split `budget_bytes` (an assembly-wide merge read-buffer allowance) across
// the concurrently active range workers, the active cursor slices in one
// worker and the two streams of each cursor.  Returns the block size each
// cursor stream may hold; total cursor buffers stay within half of the
// allowance (apart from the one-byte floor on an extremely small budget).
inline size_t cursor_block_bytes(uint64_t budget_bytes, uint64_t concurrent_jobs,
                                 size_t active_cursors) {
    constexpr size_t kDefault = 4096;
    constexpr size_t kMax = 8192;
    if (!budget_bytes) return kDefault;
    if (!concurrent_jobs) concurrent_jobs = 1;
    if (!active_cursors) active_cursors = 1;
    const uint64_t per_job = budget_bytes / concurrent_jobs / 2;
    const uint64_t per_stream = per_job / (uint64_t(active_cursors) * 2);
    if (per_stream < 1) return 1;
    if (per_stream > kMax) return kMax;
    return size_t(per_stream);
}

// First active chunk and one-past-last active chunk for the position window
// [lo,hi): entries are disjoint and strictly ordered so the candidates form a
// contiguous slice found by two binary searches.
inline std::pair<size_t, size_t> locate_chunks(const Reader& reader, uint64_t lo,
                                               uint64_t hi) {
    const auto& entries = reader.entries();
    if (lo >= hi || entries.empty()) return {0, 0};
    size_t a = 0, b = entries.size();
    while (a < b) {
        const size_t m = a + (b - a) / 2;
        if (entries[m].last < lo) a = m + 1;
        else b = m;
    }
    if (a >= entries.size() || entries[a].first >= hi) return {a, a};
    size_t c = a, d = entries.size();
    while (c < d) {
        const size_t m = c + (d - c) / 2;
        if (entries[m].first < hi) c = m + 1;
        else d = m;
    }
    return {a, c};
}

// Bounded bit-stream reader over one Elias-Fano stream of a chunk payload.
class ChunkBitStream {
public:
    void reset(const Reader* reader, uint64_t off, uint64_t bytes,
               uint64_t bit_limit, size_t block_bytes) {
        reader_ = reader;
        off_ = off;
        bytes_ = bytes;
        bit_limit_ = bit_limit;
        block_bytes_ = std::max<size_t>(1, block_bytes);
        block_.resize(block_bytes_);
        block_start_ = 0;
        block_len_ = 0;
        win_ = 0;
        win_bits_ = 0;
        fill_bits_ = 0;
        bits_ = 0;
    }
    uint64_t get_lsb(unsigned w) {
        if (!w) return 0;
        if (w <= 56) {
            ensure(w);
            if (bit_limit_ - bits_ < w) fail("payload truncated");
            const uint64_t mask = (uint64_t(1) << w) - 1;
            const uint64_t v = win_ & mask;
            win_ >>= w;
            win_bits_ -= w;
            bits_ += w;
            return v;
        }
        uint64_t v = 0;
        for (unsigned i = 0; i < w; ++i) v |= uint64_t(get_bit()) << i;
        return v;
    }
    // Number of zero bits before the next one; consumes the one.
    uint64_t next_zero_run() {
        uint64_t zeros = 0;
        for (;;) {
            const uint64_t remaining = bit_limit_ - bits_;
            if (!remaining) fail("payload truncated");
            const unsigned want = unsigned(std::min<uint64_t>(56, remaining));
            ensure(want);
            const uint64_t avail64 = std::min<uint64_t>(win_bits_, remaining);
            const unsigned avail = unsigned(std::min<uint64_t>(avail64, 56));
            if (!avail) fail("payload truncated");
            const uint64_t mask = (uint64_t(1) << avail) - 1;
            const uint64_t word = win_ & mask;
            if (word) {
                const unsigned z = unsigned(__builtin_ctzll(word));
                const unsigned take = z + 1;
                win_ >>= take;
                win_bits_ -= take;
                bits_ += take;
                return zeros + z;
            }
            zeros += avail;
            win_ >>= avail;
            win_bits_ -= avail;
            bits_ += avail;
        }
    }
    uint64_t position() const { return bits_; }
    uint64_t limit() const { return bit_limit_; }
private:
    unsigned get_bit() {
        ensure(1);
        if (bit_limit_ - bits_ < 1) fail("payload truncated");
        const unsigned b = unsigned(win_ & 1);
        win_ >>= 1;
        --win_bits_;
        ++bits_;
        return b;
    }
    void ensure(unsigned k) {
        while (win_bits_ < k && fill_bits_ < bit_limit_) {
            const uint8_t b = byte_at(fill_bits_ >> 3);
            win_ |= uint64_t(b) << win_bits_;
            win_bits_ += 8;
            fill_bits_ += 8;
        }
    }
    uint8_t byte_at(uint64_t index) {
        if (index < block_start_ || index >= block_start_ + block_len_)
            refill(index);
        return block_[size_t(index - block_start_)];
    }
    void refill(uint64_t index) {
        if (index >= bytes_) fail("payload truncated");
        const uint64_t take = std::min<uint64_t>(block_bytes_, bytes_ - index);
        reader_->read_at(block_.data(), size_t(take), off_ + index,
                         "chunk cursor read");
        block_start_ = index;
        block_len_ = take;
    }
    const Reader* reader_ = nullptr;
    uint64_t off_ = 0, bytes_ = 0, bit_limit_ = 0;
    size_t block_bytes_ = 0;
    std::vector<uint8_t> block_;
    uint64_t block_start_ = 0, block_len_ = 0;
    uint64_t win_ = 0;
    unsigned win_bits_ = 0;
    uint64_t fill_bits_ = 0, bits_ = 0;
};

// Forward cursor over one fragment's values in [lo,hi).  Only the chunks
// intersecting the window are opened and only the active chunks' two streams
// are buffered; values outside the window are skipped in ascending order so
// the cursor yields the exact sorted fragment subset.
class WindowCursor {
public:
    WindowCursor(const Reader& reader, uint64_t lo, uint64_t hi,
                 size_t first_chunk, size_t end_chunk,
                 CursorConfig cfg = CursorConfig())
        : r_(&reader), lo_(lo), hi_(hi), cfg_(cfg) {
        if (!cfg_.block_bytes || cfg_.block_bytes > (1u << 20))
            fail("cursor block bytes out of range");
        const size_t n = reader.entries().size();
        chunk_ = std::min(first_chunk, n);
        end_ = std::min(std::max(end_chunk, chunk_), n);
        if (chunk_ >= end_ || reader.entries()[chunk_].first >= hi_) {
            done_ = true;
            return;
        }
        begin_chunk();
    }
    WindowCursor(const WindowCursor&) = delete;
    WindowCursor& operator=(const WindowCursor&) = delete;
    WindowCursor(WindowCursor&& o) noexcept
        : r_(o.r_), lo_(o.lo_), hi_(o.hi_), cfg_(o.cfg_), chunk_(o.chunk_),
          end_(o.end_), done_(o.done_), e_(o.e_), unique_(o.unique_),
          first_(o.first_), last_(o.last_), universe_(o.universe_),
          l_(o.l_), k_(o.k_), prev_(o.prev_), mark_cursor_(o.mark_cursor_),
          low_(std::move(o.low_)), high_(std::move(o.high_)) {
        o.done_ = true;
    }

    bool next(uint64_t& out) {
        while (!done_) {
            if (k_ >= unique_) {
                if (!advance_chunk()) return false;
                continue;
            }
            const uint64_t v = decode_one();
            if (v < lo_) continue;
            if (v >= hi_) {
                done_ = true;
                return false;
            }
            out = v;
            return true;
        }
        return false;
    }
    bool done() const { return done_; }
private:
    std::string chunk_name() const {
        return "chunk " + std::to_string(chunk_) + "; " + r_->path_;
    }
    void begin_chunk() {
        const Entry& e = r_->entries()[chunk_];
        e_ = &e;
        unique_ = e.unique_count;
        first_ = e.first;
        last_ = e.last;
        universe_ = last_ - first_ + 1;
        l_ = unsigned(e.low_width);
        uint64_t low_bytes = 0, high_bits = 0;
        ef_geometry(universe_, unique_, l_, low_bytes, high_bits);
        const uint64_t high_bytes = (high_bits + 7) / 8;
        if (e.data_bytes != low_bytes + high_bytes)
            fail("encoded length mismatch (" + chunk_name() + ")");
        low_.reset(r_, e.data_offset, low_bytes, unique_ * uint64_t(l_),
                   cfg_.block_bytes);
        high_.reset(r_, e.data_offset + low_bytes, high_bytes, high_bits,
                    cfg_.block_bytes);
        k_ = 0;
        prev_ = 0;
        mark_cursor_ = 0;
    }
    bool advance_chunk() {
        ++chunk_;
        if (chunk_ >= end_ || r_->entries()[chunk_].first >= hi_) {
            done_ = true;
            return false;
        }
        begin_chunk();
        return true;
    }
    uint64_t decode_one() {
        const uint64_t lo_bits = l_ ? low_.get_lsb(l_) : 0;
        const uint64_t zeros = high_.next_zero_run();
        const uint64_t mark = mark_cursor_ + zeros;
        if (mark < k_) fail("high mark underflow (" + chunk_name() + ")");
        const uint64_t hi_part = mark - k_;
        const __uint128_t off128 = (__uint128_t(hi_part) << l_) | __uint128_t(lo_bits);
        if (off128 >= __uint128_t(universe_))
            fail("offset out of range (" + chunk_name() + ")");
        const uint64_t v = first_ + uint64_t(off128);
        if (v > last_) fail("value past partition end (" + chunk_name() + ")");
        if (k_ == 0) {
            if (v != first_)
                fail("partition first mismatch (" + chunk_name() + ")");
        } else if (v <= prev_) {
            fail("chunk not strictly increasing (" + chunk_name() + ")");
        }
        prev_ = v;
        mark_cursor_ = mark + 1;
        ++k_;
        if (k_ == unique_) {
            if (mark_cursor_ != high_.limit())
                fail("high stream extent mismatch (" + chunk_name() + ")");
            if (v != last_)
                fail("partition extent mismatch (" + chunk_name() + ")");
        }
        return v;
    }
    const Reader* r_ = nullptr;
    uint64_t lo_ = 0, hi_ = 0;
    CursorConfig cfg_{};
    size_t chunk_ = 0, end_ = 0;
    bool done_ = false;
    const Entry* e_ = nullptr;
    uint64_t unique_ = 0, first_ = 0, last_ = 0, universe_ = 0;
    unsigned l_ = 0;
    uint64_t k_ = 0, prev_ = 0, mark_cursor_ = 0;
    ChunkBitStream low_, high_;
};

// Exact distinct k-way merge of already-windowed chunk cursors.  Duplicate
// values across fragments are emitted once; values within one cursor are
// strictly increasing and each cursor stays inside its window.
template <class Emit>
inline uint64_t merge_windows(std::vector<WindowCursor>& cursors, Emit&& emit) {
    if (cursors.size() > UINT32_MAX) fail("cursor count overflow");
    struct Item { uint64_t value; uint32_t cursor; };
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
    heap.reserve(cursors.size());
    for (size_t i = 0; i < cursors.size(); ++i) {
        uint64_t v = 0;
        if (cursors[i].next(v)) heap.push_back({v, uint32_t(i)});
    }
    for (size_t i = heap.size() / 2; i-- > 0;) sift_down(heap, i);
    uint64_t emitted = 0, last = 0;
    bool have = false;
    while (!heap.empty()) {
        const Item top = heap[0];
        if (!have || top.value != last) {
            emit(top.value);
            ++emitted;
            last = top.value;
            have = true;
        }
        uint64_t next_value = 0;
        if (cursors[top.cursor].next(next_value)) {
            heap[0].value = next_value;
            sift_down(heap, 0);
        } else {
            heap[0] = heap.back();
            heap.pop_back();
            if (!heap.empty()) sift_down(heap, 0);
        }
    }
    return emitted;
}

// Bounded-fan-in exact merge tree over chunk-window cursors.  Each node merges
// at most `fanin` children with the same distinct k-way heap used by
// merge_windows; levels are grouped until one root remains.  The tree keeps
// per-node heap work <= fanin while the leaves remain bounded readers/cursors,
// so >64 fragments never require one descriptor or an unbounded heap per
// position range.
static constexpr size_t DEFAULT_MERGE_FANIN = 64;
static constexpr size_t DEFAULT_READER_FDS = 64;

struct MergeTreeShape {
    size_t leaves = 0, max_fanin = 0, depth = 0;
};

inline MergeTreeShape merge_tree_shape(size_t leaves, size_t fanin) {
    MergeTreeShape s;
    if (fanin < 2) fail("merge tree fanin must be at least 2");
    s.leaves = leaves;
    size_t level = leaves;
    while (level > 1) {
        const size_t take = std::min(fanin, level);
        if (take > s.max_fanin) s.max_fanin = take;
        level = (level + fanin - 1) / fanin;
        ++s.depth;
    }
    return s;
}

class MergeTreeCursor {
public:
    explicit MergeTreeCursor(std::unique_ptr<WindowCursor> leaf) {
        if (leaf) leaves_.push_back(std::move(*leaf));
    }
    MergeTreeCursor(const MergeTreeCursor&) = delete;
    MergeTreeCursor& operator=(const MergeTreeCursor&) = delete;
    bool next(uint64_t& out) {
        if (levels_.empty()) {
            if (leaves_.empty()) return false;
            return leaves_[0].next(out);
        }
        if (levels_.size() == 1) return bottom_next(levels_[0][0], out);
        if (levels_.size() == 2) return root2_next(out);
        return node_next(levels_.size() - 1, 0, out);
    }
private:
    friend std::unique_ptr<MergeTreeCursor> build_merge_tree(
        std::vector<std::unique_ptr<WindowCursor>>, size_t, MergeTreeShape*);
    struct Item { uint64_t value; uint32_t child; };
    struct Node {
        std::vector<Item> heap;
        uint32_t base = 0, children = 0;
        bool child_is_leaf = false;
        bool primed = false, have_last = false, done = false;
        uint64_t last = 0;
    };
    explicit MergeTreeCursor(std::vector<WindowCursor> leaves)
        : leaves_(std::move(leaves)) {}
    static void sift_down(std::vector<Item>& h, size_t i) {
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
    }
    // Replace the heap root with a larger value from the same child, moving
    // the displaced item down once without pairwise swaps.
    static void replace_top(std::vector<Item>& h, uint64_t value) {
        const size_t n = h.size();
        Item v{value, h[0].child};
        size_t i = 0;
        for (;;) {
            size_t l = 2 * i + 1;
            if (l >= n) break;
            size_t b = l, r = l + 1;
            if (r < n && h[r].value < h[l].value) b = r;
            if (h[b].value >= v.value) break;
            h[i] = h[b];
            i = b;
        }
        h[i] = v;
    }
    static void pop_top(std::vector<Item>& h) {
        if (h.size() <= 1) { h.pop_back(); return; }
        Item v = h.back();
        h.pop_back();
        const size_t n = h.size();
        size_t i = 0;
        for (;;) {
            size_t l = 2 * i + 1;
            if (l >= n) break;
            size_t b = l, r = l + 1;
            if (r < n && h[r].value < h[l].value) b = r;
            if (h[b].value >= v.value) break;
            h[i] = h[b];
            i = b;
        }
        h[i] = v;
    }
    bool bottom_next(Node& n, uint64_t& out) {
        if (n.done) return false;
        if (!n.primed) {
            n.primed = true;
            for (uint32_t c = 0; c < n.children; ++c) {
                uint64_t v = 0;
                const uint32_t child = n.base + c;
                if (leaves_[child].next(v)) n.heap.push_back({v, child});
            }
            for (size_t i = n.heap.size() / 2; i-- > 0;) sift_down(n.heap, i);
        }
        while (!n.heap.empty()) {
            const Item top = n.heap[0];
            uint64_t next_value = 0;
            if (leaves_[top.child].next(next_value)) replace_top(n.heap, next_value);
            else pop_top(n.heap);
            if (!n.have_last || top.value != n.last) {
                n.last = top.value;
                n.have_last = true;
                out = top.value;
                return true;
            }
        }
        n.done = true;
        return false;
    }
    bool root2_next(uint64_t& out) {
        Node& root = levels_[1][0];
        if (root.done) return false;
        if (!root.primed) {
            root.primed = true;
            for (uint32_t c = 0; c < root.children; ++c) {
                const uint32_t child = root.base + c;
                uint64_t v = 0;
                if (bottom_next(levels_[0][child], v)) root.heap.push_back({v, child});
            }
            for (size_t i = root.heap.size() / 2; i-- > 0;) sift_down(root.heap, i);
        }
        while (!root.heap.empty()) {
            const Item top = root.heap[0];
            uint64_t next_value = 0;
            if (bottom_next(levels_[0][top.child], next_value))
                replace_top(root.heap, next_value);
            else
                pop_top(root.heap);
            if (!root.have_last || top.value != root.last) {
                root.last = top.value;
                root.have_last = true;
                out = top.value;
                return true;
            }
        }
        root.done = true;
        return false;
    }
    bool child_next(size_t level, const Node& n, uint32_t child, uint64_t& out) {
        if (n.child_is_leaf) return leaves_[child].next(out);
        return node_next(level - 1, child, out);
    }
    bool node_next(size_t level, size_t node, uint64_t& out) {
        Node& n = levels_[level][node];
        if (n.done) return false;
        if (!n.primed) {
            n.primed = true;
            for (uint32_t c = 0; c < n.children; ++c) {
                uint64_t v = 0;
                const uint32_t child = n.base + c;
                if (child_next(level, n, child, v)) n.heap.push_back({v, child});
            }
            for (size_t i = n.heap.size() / 2; i-- > 0;) sift_down(n.heap, i);
        }
        while (!n.heap.empty()) {
            const Item top = n.heap[0];
            uint64_t next_value = 0;
            if (child_next(level, n, top.child, next_value)) replace_top(n.heap, next_value);
            else pop_top(n.heap);
            if (!n.have_last || top.value != n.last) {
                n.last = top.value;
                n.have_last = true;
                out = top.value;
                return true;
            }
        }
        n.done = true;
        return false;
    }
    void build_levels(size_t fanin) {
        size_t below = leaves_.size();
        bool child_is_leaf = true;
        while (below > 1) {
            const size_t count = (below + fanin - 1) / fanin;
            std::vector<Node> level;
            level.reserve(count);
            for (size_t i = 0; i < count; ++i) {
                Node n;
                n.child_is_leaf = child_is_leaf;
                n.base = uint32_t(i * fanin);
                n.children = uint32_t(std::min(fanin, below - i * fanin));
                n.heap.reserve(n.children);
                level.push_back(std::move(n));
            }
            levels_.push_back(std::move(level));
            below = count;
            child_is_leaf = false;
        }
    }
    std::vector<WindowCursor> leaves_;
    std::vector<std::vector<Node>> levels_;
};

inline std::unique_ptr<MergeTreeCursor> build_merge_tree(
        std::vector<std::unique_ptr<WindowCursor>> leaves, size_t fanin,
        MergeTreeShape* shape = nullptr) {
    if (fanin < 2) fail("merge tree fanin must be at least 2");
    if (leaves.empty()) return nullptr;
    if (shape) *shape = merge_tree_shape(leaves.size(), fanin);
    std::vector<WindowCursor> flat;
    flat.reserve(leaves.size());
    for (auto& leaf : leaves) flat.push_back(std::move(*leaf));
    auto root = std::unique_ptr<MergeTreeCursor>(
        new MergeTreeCursor(std::move(flat)));
    root->build_levels(fanin);
    return root;
}

// Result of appending/merging extra raw witnesses into a sealed chunk file.
struct MergeResult {
    uint64_t raw_count = 0;
    uint64_t unique_count = 0;
    uint64_t chunk_count = 0;
    uint64_t extra_count = 0;
    uint64_t body_bytes = 0;
    uint64_t bytes = 0;
    bool adopted_existing = false;
};

// Flow the unique values of a sealed chunk fragment and a caller-supplied
// witness stream into a new canonical chunk file at `out_path` (which must
// differ from `sealed_path`).  The sealed fragment must be duplicate-free
// (`raw_count == unique_count`): the immutable chunk index stores only the
// aggregate per-chunk raw count and the sorted-raw checksum, not per-value
// multiplicities, so a duplicate-bearing sealed fragment cannot be merged
// exactly when new values interleave.  Extra values may repeat each other or
// repeat sealed values; each occurrence is added, so raw_count and the sorted
// raw checksum remain exact.  Canonical chunk boundaries depend only on the
// sorted unique sequence and config, so the output bytes equal a single
// Writer over the combined raw multiset, independent of the phase split.
// `feed_extras` is invoked once with a callable `emit(uint64_t)` and may feed
// several bounded batches without materialising a corpus-sized vector.
template <class FeedExtras>
inline MergeResult merge_sealed_with_extras(const std::string& sealed_path,
                                            const std::string& out_path,
                                            uint64_t corpus_n,
                                            FeedExtras&& feed_extras,
                                            WriterConfig cfg = WriterConfig()) {
    if (sealed_path == out_path)
        fail("merge output must differ from sealed input");
    Reader rd(sealed_path);
    const auto& m = rd.meta();
    if (m.corpus_n != corpus_n) fail("merge corpus extent mismatch (" + sealed_path + ")");
    if (m.raw_count != m.unique_count)
        fail("sealed fragment carries duplicate multiplicities and cannot be merged exactly (" +
             sealed_path + ")");
    uint64_t extra_count = 0;
    {
        Writer w(out_path, corpus_n, cfg);
        rd.for_each([&](uint64_t v) { w.add(v); });
        feed_extras([&](uint64_t v) { w.add(v); ++extra_count; });
        w.finish();
    }
    Reader out(out_path);
    const auto& om = out.meta();
    if (om.corpus_n != corpus_n) fail("merged chunk corpus extent mismatch (" + out_path + ")");
    if (om.raw_count != m.raw_count + extra_count)
        fail("merged chunk raw count mismatch (" + out_path + ")");
    out.verify_full();
    MergeResult r;
    r.raw_count = om.raw_count;
    r.unique_count = om.unique_count;
    r.chunk_count = om.chunk_count;
    r.extra_count = extra_count;
    r.body_bytes = om.body_bytes;
    r.bytes = file_bytes(out_path);
    return r;
}

// Convenience wrapper over a bounded extra witness vector.
inline MergeResult merge_sealed_with_values(const std::string& sealed_path,
                                            const std::string& out_path,
                                            uint64_t corpus_n,
                                            const std::vector<uint64_t>& extras,
                                            WriterConfig cfg = WriterConfig()) {
    return merge_sealed_with_extras(
        sealed_path, out_path, corpus_n,
        [&](auto&& emit) { for (uint64_t v : extras) emit(v); }, cfg);
}

// Atomically adopt the merged/verified canonical chunk file at `sealed_path`:
// an empty extra set verifies the sealed fragment in place (preserving any
// duplicate-bearing raw multiset and the zero-witness representation) without
// rewriting it; a non-empty extra set writes a canonical file to a sibling
// temporary, verifies it, and renames it over `sealed_path` (the sealed input
// is never reopened with O_TRUNC).  On any refusal the temporary is removed.
inline MergeResult merge_sealed_chunk_atomic(const std::string& sealed_path,
                                             uint64_t corpus_n,
                                             const std::vector<uint64_t>& extras,
                                             WriterConfig cfg = WriterConfig()) {
    if (extras.empty()) {
        Reader rd(sealed_path);
        const auto& m = rd.meta();
        if (m.corpus_n != corpus_n)
            fail("merge corpus extent mismatch (" + sealed_path + ")");
        rd.verify_full();
        MergeResult r;
        r.raw_count = m.raw_count;
        r.unique_count = m.unique_count;
        r.chunk_count = m.chunk_count;
        r.body_bytes = m.body_bytes;
        r.bytes = file_bytes(sealed_path);
        r.adopted_existing = true;
        return r;
    }
    {
        Reader rd(sealed_path);
        const auto& m = rd.meta();
        if (m.corpus_n != corpus_n)
            fail("merge corpus extent mismatch (" + sealed_path + ")");
        if (m.raw_count != m.unique_count)
            fail("sealed fragment carries duplicate multiplicities and cannot be merged exactly (" +
                 sealed_path + ")");
    }
    const std::string tmp = sealed_path + ".merge-tmp";
    ::unlink(tmp.c_str());
    struct TempGuard {
        std::string path;
        bool armed = true;
        ~TempGuard() { if (armed) ::unlink(path.c_str()); }
    } guard{tmp};
    MergeResult r = merge_sealed_with_values(sealed_path, tmp, corpus_n, extras, cfg);
    if (::rename(tmp.c_str(), sealed_path.c_str()) != 0)
        fail("adopt merged chunk fragment (" + sealed_path +
             "): " + std::strerror(errno));
    guard.armed = false;
    r.bytes = file_bytes(sealed_path);
    return r;
}

// Bounded multi-reader FD cache: at most `max_open` chi chunk files stay open.
class ReaderPool {
public:
    explicit ReaderPool(size_t max_open = 8, ReaderConfig cfg = ReaderConfig())
        : max_open_(std::max<size_t>(1, max_open)), cfg_(cfg) {}
    Reader& get(const std::string& path) {
        for (auto it = lru_.begin(); it != lru_.end(); ++it) {
            if (it->first == path) { lru_.splice(lru_.begin(), lru_, it); return *lru_.front().second; }
        }
        while (lru_.size() >= max_open_) lru_.pop_back();
        lru_.emplace_front(path, std::make_unique<Reader>(path, cfg_));
        return *lru_.front().second;
    }
    size_t open_count() const { return lru_.size(); }
private:
    size_t max_open_;
    ReaderConfig cfg_;
    std::list<std::pair<std::string, std::unique_ptr<Reader>>> lru_;
};

// Conversion/verification helpers.
inline std::vector<uint64_t> read_raw_u64_file(const std::string& path, uint64_t corpus_n) {
    std::vector<uint8_t> bytes(size_t(file_bytes(path)));
    if (bytes.size() % 8 != 0) fail("raw length is not a multiple of 8 (" + path + ")");
    int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC);
    if (fd < 0) fail("open " + path + ": " + std::strerror(errno));
    if (!bytes.empty()) pread_all(fd, bytes.data(), bytes.size(), 0, "raw read");
    ::close(fd);
    std::vector<uint64_t> vals(bytes.size() / 8);
    for (size_t i = 0; i < vals.size(); ++i) {
        vals[i] = get_u64(bytes.data() + i * 8);
        if (vals[i] >= corpus_n) fail("raw value out of corpus extent (" + path + ")");
    }
    return vals;
}

inline void convert_raw_file(const std::string& raw_path, const std::string& out_path,
                             uint64_t corpus_n, WriterConfig cfg = WriterConfig()) {
    std::vector<uint64_t> vals = read_raw_u64_file(raw_path, corpus_n);
    Writer w(out_path, corpus_n, cfg);
    for (uint64_t v : vals) w.add(v);
    w.finish();
    Reader rd(out_path);
    rd.verify_against_raw(raw_path, file_bytes(raw_path));
}

}  // namespace chi_chunks
