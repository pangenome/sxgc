#pragma once
// Private W30 prototype: compact persistent shape<->radix directory for lexical
// superbands.
//
// A descriptor shape is one owned (type_id, off) of a vocab entry; its complete
// finite key is the suffix of the vocab payload at off, its row weight is
// freq[type_id] and its rank group is the contiguous global rank interval
// head..after_head.  The directory is built in ONE sequential vocab/phrases.ref
// pass over all owned shapes (no occurrences, inverse, raw, View, Route or
// global postings) and stores:
//
//   * a fixed sparse two-level radix census (first byte and first two bytes;
//     shapes whose key is one byte long are counted separately);
//   * a per-type-block occurrence-prefix table (head_base, freq_sum) so exact
//     head ranks are resolved without a full refs scan;
//   * a compact inverted dispatch: for every first key byte, the ascending
//     list of type ids whose owned payload contains that byte, encoded with
//     Elias-Fano over the type universe; lists above an optional cap are
//     marked broad and fall back to an exact streaming scan.
//
// All file content is deterministic, versioned and checksummed (header
// checksum, per-page checksums, whole-data-page FNV-1a digest).  Readers use a
// bounded LRU page window under an explicit byte credit.  Exact selection
// streams shapes in any complete-finite-key interval [key_lo,key_hi) or radix
// prefix without rescanning all vocab for narrow partitions.
//
// Default builds do not compile or include this header.
#ifndef PFP_SHAPE_RADIX_DIRECTORY
#error "shape_radix_directory.hpp is private to the gated PFP_SHAPE_RADIX_DIRECTORY prototype"
#endif

#include <algorithm>
#include <cerrno>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fcntl.h>
#include <stdexcept>
#include <string>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

namespace srdir {

using U = uint64_t;
using Big = unsigned __int128;

constexpr char DIR_MAGIC[8] = {'X', 'S', 'R', 'D', 'I', 'R', '0', '1'};
constexpr char PAGE_MAGIC[8] = {'X', 'S', 'R', 'D', 'P', 'G', '0', '1'};
constexpr U DIR_VERSION = 1;
constexpr U PAGE_BYTES = 8192;
constexpr U PAGE_HEADER_BYTES = 40;
constexpr U PAGE_PAYLOAD = PAGE_BYTES - PAGE_HEADER_BYTES; // 8152
constexpr U HEADER_BYTES = 32768;
constexpr U HEADER_STRUCT_BYTES = 512;
constexpr U FIRSTNODE_OFFSET = 512;
constexpr U MAX_CACHE_PAGES = 64;
constexpr U DEFAULT_CACHE_PAGES = 8;
constexpr U MAX_BLOCK_TYPES = 4096;
constexpr U DEFAULT_BLOCK_TYPES = 16;
constexpr U MAX_EF_L = 32;
constexpr U PAGE_KIND_CHILD = 1;
constexpr U PAGE_KIND_BLOCK = 2;
constexpr U PAGE_KIND_DISPATCH = 3;
constexpr U FLAG_BROAD = 1;
constexpr U BUILD_BUF_BYTES = 256 * 1024;      // sequential input buffers
constexpr U TEMP_LIST_BUF_BYTES = 4096;        // per-list temp varint buffer
constexpr U BUILD_MIN_CREDIT = 4 * 1024 * 1024; // fixed build working floor
constexpr U STREAM_CHUNK = 512;                // dispatch stream copy chunk

struct DirHeader {
    char magic[8];
    U version, page_bytes, header_bytes, block_types;
    U n, m, k, descriptors;
    U terminal_type, terminal_width, end_pred_byte;
    U pair_entries, short_key_desc, short_key_rows;
    U block_count, block_pages;
    U child_pages;
    U dispatch_bytes, dispatch_pages;
    U list_cap, broad_lists, list_entries;
    U digest, checksum;
    U reserved[8];
};
static_assert(sizeof(DirHeader) <= HEADER_STRUCT_BYTES, "directory header layout");

struct FirstNode {
    U desc, rows;      // first-byte census of all owned shapes
    U entries;         // dispatch list type-id count (0 if broad or empty)
    U pair_first;      // first child entry index
    U pair_count;      // number of nonzero second-byte children
    U region_off;      // dispatch section byte offset
    U region_bytes;    // low_bytes + high_bytes
    U low_bytes;
    U ef_l;            // Elias-Fano low bit width
    U flags;           // FLAG_BROAD
};
static_assert(sizeof(FirstNode) == 80, "directory first-node layout");
static_assert(FIRSTNODE_OFFSET + 256 * sizeof(FirstNode) <= HEADER_BYTES,
              "directory header region layout");

struct PageHeader {
    char magic[8];
    U kind, index, payload_bytes, checksum;
};
static_assert(sizeof(PageHeader) == PAGE_HEADER_BYTES, "directory page header layout");

struct ChildEntry {
    U desc, rows, key; // key = (first_byte << 8) | second_byte
};
static_assert(sizeof(ChildEntry) == 24, "directory child entry layout");

struct BlockEntry {
    U head_base; // global head rank of the block's first type
    U freq_sum;  // sum of freq over the block's types
};
static_assert(sizeof(BlockEntry) == 16, "directory block entry layout");
constexpr U CHILDREN_PER_PAGE = PAGE_PAYLOAD / sizeof(ChildEntry);
constexpr U BLOCKS_PER_PAGE = PAGE_PAYLOAD / sizeof(BlockEntry);

inline U fnv1a(const void* p, size_t n, U h = 1469598103934665603ull) {
    const uint8_t* b = static_cast<const uint8_t*>(p);
    for (size_t i = 0; i < n; ++i) { h ^= b[i]; h *= 1099511628211ull; }
    return h;
}

[[noreturn]] inline void refuse(const char* kind, const char* detail = "") {
    std::fprintf(stderr, "PFP_SHAPE_RADIX_DIRECTORY_REFUSED kind=%s %s\n", kind, detail);
    throw std::runtime_error(std::string("shape radix directory refused: ") + kind);
}

inline void need(bool ok, const char* kind, const char* detail = "") {
    if (!ok) refuse(kind, detail);
}

inline U divup(U a, U b) { return b ? (a / b + (a % b ? 1 : 0)) : 0; }
inline U narrow(Big x, const char* kind) {
    need(x <= Big(UINT64_MAX), kind);
    return U(x);
}

struct Config {
    U cache_pages = DEFAULT_CACHE_PAGES;
    U credit_bytes = 0;
    bool credit_set = false;
    U block_types = DEFAULT_BLOCK_TYPES;
    U list_cap = 0;
    U max_dir_bytes = 0;
    U build_credit = 0;
    bool build_credit_set = false;
    bool verify_digest = false;
};

inline void validate_config(const Config& c, bool build) {
    need(c.cache_pages >= 1 && c.cache_pages <= MAX_CACHE_PAGES, "invalid_control", "cache_pages");
    if (c.credit_set) {
        need(Big(c.cache_pages) * PAGE_BYTES <= Big(c.credit_bytes), "credit_shortfall",
             "cache_pages*page_bytes exceeds credit");
    }
    need(c.block_types >= 1 && c.block_types <= MAX_BLOCK_TYPES, "invalid_control", "block_types");
    if (build && c.build_credit_set) {
        need(c.build_credit >= BUILD_MIN_CREDIT, "build_credit_shortfall",
             "build working credit below fixed floor");
    }
}

inline int key_cmp(const uint8_t* a, U alen, const uint8_t* b, U blen) {
    const U common = std::min(alen, blen);
    const int c = common ? std::memcmp(a, b, size_t(common)) : 0;
    if (c) return c < 0 ? -1 : 1;
    return alen < blen ? -1 : (alen > blen ? 1 : 0);
}

inline std::string hex_prefix(const std::vector<uint8_t>& v, size_t cap = 128) {
    static const char* d = "0123456789abcdef";
    std::string s;
    const size_t take = std::min<size_t>(v.size(), cap);
    for (size_t i = 0; i < take; ++i) {
        s.push_back(d[v[i] >> 4]);
        s.push_back(d[v[i] & 15]);
    }
    return s;
}

inline std::vector<uint8_t> parse_hex(const std::string& s, const char* kind) {
    need(!(s.size() % 2), kind, "odd hex length");
    auto nib = [&](char c) -> unsigned {
        if (c >= '0' && c <= '9') return unsigned(c - '0');
        if (c >= 'a' && c <= 'f') return unsigned(c - 'a' + 10);
        if (c >= 'A' && c <= 'F') return unsigned(c - 'A' + 10);
        refuse(kind, "bad hex digit");
    };
    std::vector<uint8_t> out;
    out.reserve(s.size() / 2);
    for (size_t i = 0; i < s.size(); i += 2)
        out.push_back(uint8_t((nib(s[i]) << 4) | nib(s[i + 1])));
    return out;
}

// Radix prefix -> half-open complete-finite-key interval [prefix, successor).
// An all-0xff prefix has an empty (unbounded) upper bound.
inline void prefix_interval(const std::vector<uint8_t>& prefix,
                            std::vector<uint8_t>& lo, std::vector<uint8_t>& hi) {
    lo = prefix;
    hi.clear();
    for (size_t i = prefix.size(); i-- > 0;) {
        if (prefix[i] != 0xff) {
            hi.assign(prefix.begin(), prefix.begin() + long(i) + 1);
            hi.back() = uint8_t(hi.back() + 1);
            break;
        }
    }
}

// ---- deterministic byte stream / page helpers -----------------------------

inline void pread_exact(int fd, void* buf, size_t n, U off, const char* what) {
    uint8_t* p = static_cast<uint8_t*>(buf);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::pread(fd, p + at, n - at, off_t(off + at));
        if (z < 0 && errno == EINTR) continue;
        need(z > 0, what, "short pread");
        at += size_t(z);
    }
}

inline void pwrite_exact(int fd, const void* buf, size_t n, U off, const char* what) {
    const uint8_t* p = static_cast<const uint8_t*>(buf);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::pwrite(fd, p + at, n - at, off_t(off + at));
        if (z < 0 && errno == EINTR) continue;
        need(z > 0, what, "short pwrite");
        at += size_t(z);
    }
}

struct SeqReader {
    int fd = -1;
    U pos = 0, end = 0;
    std::vector<uint8_t> buf;
    size_t bpos = 0, blen = 0;
    void begin(int f, U start, U len) {
        fd = f; pos = start; end = start + len;
        buf.resize(BUILD_BUF_BYTES);
        bpos = blen = 0;
    }
    bool fill() {
        if (pos >= end) return false;
        const U take = std::min<U>(BUILD_BUF_BYTES, end - pos);
        pread_exact(fd, buf.data(), size_t(take), pos, "input_extent");
        pos += take; bpos = 0; blen = size_t(take);
        return true;
    }
    void read(void* out, size_t n, const char* what) {
        uint8_t* o = static_cast<uint8_t*>(out);
        size_t at = 0;
        while (at < n) {
            if (bpos == blen) need(fill(), what, "input stream exhausted");
            const size_t take = std::min(n - at, blen - bpos);
            std::memcpy(o + at, buf.data() + bpos, take);
            bpos += take; at += take;
        }
    }
    U remaining() const { return (end - pos) + (blen - bpos); }
    bool byte(uint8_t& out) {
        if (bpos == blen && !fill()) return false;
        out = buf[bpos++];
        return true;
    }
};

struct VarintTempWriter {
    int fd = -1;
    std::string path;
    std::vector<uint8_t> buf;
    U bytes = 0;
    bool open_on(const std::string& p) {
        path = p;
        fd = ::open(p.c_str(), O_CREAT | O_WRONLY | O_TRUNC | O_CLOEXEC, 0600);
        if (fd < 0) return false;
        buf.resize(TEMP_LIST_BUF_BYTES);
        return true;
    }
    void put_u8(uint8_t v) {
        if (buf.empty()) buf.resize(TEMP_LIST_BUF_BYTES);
        if (buf_used == buf.size()) flush();
        buf[buf_used++] = v;
    }
    void put_varint(U v) {
        while (v >= 0x80) { put_u8(uint8_t(v) | 0x80); v >>= 7; }
        put_u8(uint8_t(v));
    }
    void flush() {
        if (fd < 0 || !buf_used) return;
        pwrite_exact(fd, buf.data(), buf_used, bytes, "temp_write");
        bytes += buf_used;
        buf_used = 0;
    }
    void close_unlink() {
        flush();
        if (fd >= 0) { ::close(fd); fd = -1; }
        if (!path.empty()) { ::unlink(path.c_str()); path.clear(); }
        buf.clear(); buf.shrink_to_fit();
    }
    size_t buf_used = 0;
};

struct Accessors; // forward

// ---- directory reader with bounded LRU page cache -------------------------

class Directory {
public:
    Directory(const std::string& path, const Config& cfg) : cfg_(cfg) {
        validate_config(cfg_, false);
        fd_ = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(fd_ >= 0, "directory_open", path.c_str());
        struct stat st {};
        need(::fstat(fd_, &st) == 0 && S_ISREG(st.st_mode), "directory_stat");
        file_bytes_ = U(st.st_size);
        need(file_bytes_ >= HEADER_BYTES, "directory_truncated", "header");
        header_region_.assign(HEADER_BYTES, 0);
        pread_exact(fd_, header_region_.data(), HEADER_BYTES, 0, "directory_header");
        std::memcpy(&hdr_, header_region_.data(), sizeof(DirHeader));
        need(std::memcmp(hdr_.magic, DIR_MAGIC, 8) == 0, "header_magic");
        need(hdr_.version == DIR_VERSION, "header_version");
        need(hdr_.page_bytes == PAGE_BYTES, "header_page_bytes");
        need(hdr_.header_bytes == HEADER_BYTES, "header_bytes");
        {
            DirHeader c = hdr_;
            c.checksum = 0;
            std::memcpy(header_region_.data(), &c, sizeof(DirHeader));
            const U x = fnv1a(header_region_.data(), HEADER_BYTES);
            need(x == hdr_.checksum, "header_checksum");
        }
        need(hdr_.k > 0 && hdr_.n > 0 && hdr_.descriptors > 0, "header_geometry");
        need(hdr_.block_types >= 1 && hdr_.block_types <= MAX_BLOCK_TYPES, "header_block_types");
        need(hdr_.block_count == divup(hdr_.k, hdr_.block_types), "header_block_count");
        need(hdr_.terminal_type < hdr_.k, "header_terminal_type");
        need(hdr_.broad_lists <= 256, "header_broad_lists");
        std::memcpy(first_, header_region_.data() + FIRSTNODE_OFFSET, sizeof(first_));
        const Big expected_pages = Big(hdr_.block_pages) + Big(hdr_.child_pages) + Big(hdr_.dispatch_pages);
        const Big expected_bytes = Big(HEADER_BYTES) + expected_pages * PAGE_BYTES;
        need(expected_bytes == Big(file_bytes_), "directory_extent");
        cache_slots_.assign(size_t(cfg_.cache_pages), CacheSlot{});
        cache_storage_.assign(size_t(cfg_.cache_pages) * PAGE_BYTES, 0);
        page_count_ = narrow(expected_pages, "directory_pages");
        need(hdr_.dispatch_bytes == 0 ? hdr_.dispatch_pages == 0 : true, "header_dispatch_pages");
        need(hdr_.dispatch_pages == divup(hdr_.dispatch_bytes, PAGE_PAYLOAD), "header_dispatch_pages");
        need(hdr_.child_pages == divup(hdr_.pair_entries, CHILDREN_PER_PAGE), "header_child_pages");
        need(hdr_.block_pages == divup(hdr_.block_count, BLOCKS_PER_PAGE), "header_block_pages");
        dispatch_base_ = hdr_.block_pages + hdr_.child_pages;
    }
    ~Directory() {
        if (fd_ >= 0) ::close(fd_);
    }
    Directory(const Directory&) = delete;
    Directory& operator=(const Directory&) = delete;

    const DirHeader& header() const { return hdr_; }
    const FirstNode& first(unsigned b) const { return first_[b & 255]; }

    U page_loads() const { return page_loads_; }
    U page_bytes_read() const { return page_bytes_; }
    U stream_bytes_read() const { return stream_bytes_; }
    void reset_counters() { page_loads_ = page_bytes_ = stream_bytes_ = 0; }

    // Returns the full PAGE_BYTES page (header at offset 0).
    const uint8_t* page(U index, U expected_kind) {
        need(index < page_count_, "page_extent");
        for (size_t i = 0; i < cache_slots_.size(); ++i) {
            if (cache_slots_[i].valid && cache_slots_[i].index == index) {
                cache_slots_[i].clock = ++clock_;
                return cache_storage_.data() + i * PAGE_BYTES;
            }
        }
        size_t slot = 0;
        U best = UINT64_MAX;
        for (size_t i = 0; i < cache_slots_.size(); ++i) {
            if (!cache_slots_[i].valid) { slot = i; best = 0; break; }
            if (cache_slots_[i].clock < best) { best = cache_slots_[i].clock; slot = i; }
        }
        uint8_t* dst = cache_storage_.data() + slot * PAGE_BYTES;
        pread_exact(fd_, dst, PAGE_BYTES, HEADER_BYTES + index * PAGE_BYTES, "page_read");
        PageHeader ph{};
        std::memcpy(&ph, dst, sizeof(PageHeader));
        need(std::memcmp(ph.magic, PAGE_MAGIC, 8) == 0, "page_magic");
        need(ph.index == index, "page_index");
        need(ph.payload_bytes <= PAGE_PAYLOAD, "page_payload_extent");
        if (expected_kind) need(ph.kind == expected_kind, "page_kind");
        {
            PageHeader c = ph;
            c.checksum = 0;
            const U x = fnv1a(&c, sizeof(PageHeader));
            const U y = fnv1a(dst + PAGE_HEADER_BYTES, PAGE_PAYLOAD, x);
            need(y == ph.checksum, "page_checksum");
        }
        cache_slots_[slot].valid = true;
        cache_slots_[slot].index = index;
        cache_slots_[slot].clock = ++clock_;
        ++page_loads_;
        page_bytes_ += PAGE_BYTES;
        return dst;
    }

    BlockEntry block_entry(U block) {
        need(block < hdr_.block_count, "block_extent");
        const U page_index = block / BLOCKS_PER_PAGE;
        const U slot = block % BLOCKS_PER_PAGE;
        const uint8_t* pg = page(page_index, PAGE_KIND_BLOCK);
        const PageHeader ph = page_header(pg);
        need(ph.payload_bytes >= (slot + 1) * sizeof(BlockEntry), "block_entry_extent");
        BlockEntry e{};
        std::memcpy(&e, pg + PAGE_HEADER_BYTES + slot * sizeof(BlockEntry), sizeof(BlockEntry));
        return e;
    }

    ChildEntry child_entry(U index) {
        need(index < hdr_.pair_entries, "child_extent");
        const U page_index = hdr_.block_pages + index / CHILDREN_PER_PAGE;
        const U slot = index % CHILDREN_PER_PAGE;
        const uint8_t* pg = page(page_index, PAGE_KIND_CHILD);
        const PageHeader ph = page_header(pg);
        need(ph.payload_bytes >= (slot + 1) * sizeof(ChildEntry), "child_entry_extent");
        ChildEntry e{};
        std::memcpy(&e, pg + PAGE_HEADER_BYTES + slot * sizeof(ChildEntry), sizeof(ChildEntry));
        return e;
    }

    bool child_lookup(unsigned b, unsigned b2, U& desc, U& rows) {
        const FirstNode& n = first_[b & 255];
        U lo = n.pair_first, hi = n.pair_first + n.pair_count;
        while (lo < hi) {
            const U mid = lo + (hi - lo) / 2;
            const ChildEntry e = child_entry(mid);
            need((e.key >> 8) == (b & 255), "child_key_base");
            const unsigned k2 = unsigned(e.key & 255);
            if (k2 == b2) { desc = e.desc; rows = e.rows; return true; }
            if (k2 < b2) lo = mid + 1; else hi = mid;
        }
        desc = rows = 0;
        return false;
    }

    // Exact census for a radix prefix of length 1 or 2 (returns false for
    // deeper prefixes, whose exact count requires streaming).
    bool radix_count(const std::vector<uint8_t>& prefix, U& desc, U& rows) const {
        desc = rows = 0;
        if (prefix.empty() || prefix.size() > 2) return false;
        const FirstNode& n = first_[prefix[0]];
        if (prefix.size() == 1) { desc = n.desc; rows = n.rows; return true; }
        const U b2 = prefix[1];
        // child_lookup is non-const because of the page cache; const_cast is
        // safe here (pure read of validated pages).
        return const_cast<Directory*>(this)->child_lookup(prefix[0], unsigned(b2), desc, rows);
    }

    static PageHeader page_header(const uint8_t* pg) {
        PageHeader ph{};
        std::memcpy(&ph, pg, sizeof(PageHeader));
        return ph;
    }

    // Full self-verification: page checksums/order, whole digest if requested
    // (or always), census partition identities, block head progression,
    // dispatch Elias-Fano monotonicity and counts.
    void verify_all(bool check_digest) {
        U digest = 1469598103934665603ull;
        for (U i = 0; i < page_count_; ++i) {
            U kind = 0;
            if (i < hdr_.block_pages) kind = PAGE_KIND_BLOCK;
            else if (i < hdr_.block_pages + hdr_.child_pages) kind = PAGE_KIND_CHILD;
            else kind = PAGE_KIND_DISPATCH;
            const uint8_t* pg = page(i, kind);
            digest = fnv1a(pg, PAGE_BYTES, digest);
            const PageHeader ph = page_header(pg);
            U used = 0;
            if (kind == PAGE_KIND_BLOCK) {
                const U base = i * BLOCKS_PER_PAGE;
                const U cnt = std::min<U>(BLOCKS_PER_PAGE, hdr_.block_count - std::min(base, hdr_.block_count));
                used = cnt * sizeof(BlockEntry);
            } else if (kind == PAGE_KIND_CHILD) {
                const U base = (i - hdr_.block_pages) * CHILDREN_PER_PAGE;
                const U cnt = std::min<U>(CHILDREN_PER_PAGE, hdr_.pair_entries - std::min(base, hdr_.pair_entries));
                used = cnt * sizeof(ChildEntry);
            } else {
                const U base = (i - dispatch_base_) * PAGE_PAYLOAD;
                used = std::min<U>(PAGE_PAYLOAD, hdr_.dispatch_bytes - std::min(base, hdr_.dispatch_bytes));
            }
            need(ph.payload_bytes == used, "page_payload_bytes");
        }
        need(digest == hdr_.digest, "digest_mismatch");
        (void)check_digest;
        // Census partition identities.
        U first_desc = 0, first_rows = 0;
        U pair_desc = 0, pair_rows = 0;
        U expect_pair_first = 0;
        for (unsigned b = 0; b < 256; ++b) {
            const FirstNode& n = first_[b];
            first_desc += n.desc;
            first_rows += n.rows;
            need(n.pair_first == expect_pair_first, "child_slot_order");
            need(n.pair_count <= 256, "child_count");
            U cd = 0, cr = 0;
            unsigned prev2 = 0;
            for (U j = 0; j < n.pair_count; ++j) {
                const ChildEntry e = child_entry(n.pair_first + j);
                need((e.key >> 8) == b, "child_key_base");
                const unsigned b2 = unsigned(e.key & 255);
                need(j == 0 || b2 > prev2, "child_key_order");
                prev2 = b2;
                cd += e.desc; cr += e.rows;
            }
            expect_pair_first += n.pair_count;
            pair_desc += cd; pair_rows += cr;
            const U short_d = (b == hdr_.end_pred_byte) ? hdr_.short_key_desc : 0;
            const U short_r = (b == hdr_.end_pred_byte) ? hdr_.short_key_rows : 0;
            need(cd + short_d == n.desc, "census_first_desc_partition");
            need(cr + short_r == n.rows, "census_first_rows_partition");
        }
        need(expect_pair_first == hdr_.pair_entries, "child_entry_count");
        need(pair_desc + hdr_.short_key_desc == hdr_.descriptors, "census_desc_partition");
        need(pair_rows + hdr_.short_key_rows == hdr_.n, "census_rows_partition");
        need(first_desc == hdr_.descriptors, "census_first_desc_total");
        need(first_rows == hdr_.n, "census_first_rows_total");
        need(divup(hdr_.k, hdr_.block_types) == hdr_.block_count, "block_count");
        // Block head progression.
        U expect_head = 1, expect_freq = 0;
        for (U bi = 0; bi < hdr_.block_count; ++bi) {
            const BlockEntry e = block_entry(bi);
            need(e.head_base == expect_head, "block_head_order");
            expect_head += e.freq_sum;
            expect_freq += e.freq_sum;
        }
        need(expect_freq == hdr_.m, "block_freq_total");
        need(expect_head == hdr_.m + 1, "block_head_total");
        // Dispatch list regions and Elias-Fano decode.
        U expect_region = 0;
        U total_entries = 0;
        U broad = 0;
        for (unsigned b = 0; b < 256; ++b) {
            const FirstNode& n = first_[b];
            if (n.flags & FLAG_BROAD) {
                need(n.entries == 0 && n.region_bytes == 0, "broad_list_layout");
                ++broad;
                continue;
            }
            need(n.region_off == expect_region, "dispatch_region_order");
            if (n.entries == 0) {
                need(n.region_bytes == 0 && n.low_bytes == 0, "empty_list_layout");
                continue;
            }
            need(n.ef_l <= MAX_EF_L, "ef_l_extent");
            const U low_bytes = (n.entries * n.ef_l + 7) / 8;
            const U H = (hdr_.k - 1) >> n.ef_l;
            const U high_bytes = (n.entries + H + 7) / 8;
            need(n.low_bytes == low_bytes, "ef_low_bytes");
            need(n.region_bytes == low_bytes + high_bytes, "ef_region_bytes");
            need(n.region_off + n.region_bytes <= hdr_.dispatch_bytes, "ef_region_extent");
            expect_region = n.region_off + n.region_bytes;
            total_entries += n.entries;
            EfCursor cur = list_cursor(b);
            U prev = 0, v = 0, cnt = 0;
            while (cur.next(v)) {
                need(v < hdr_.k, "ef_value_extent");
                need(cnt == 0 || v > prev, "ef_value_order");
                prev = v; ++cnt;
            }
            need(cnt == n.entries, "ef_entry_count");
        }
        need(broad == hdr_.broad_lists, "broad_list_count");
        need(expect_region == hdr_.dispatch_bytes, "dispatch_bytes_extent");
        need(total_entries == hdr_.list_entries, "dispatch_list_entries");
        need(hdr_.list_cap == 0 ? hdr_.broad_lists == 0 : true, "broad_list_cap_consistency");
    }

    // ---- Elias-Fano dispatch cursor -------------------------------------
    struct StreamReader {
        Directory* dir = nullptr;
        U off = 0, len = 0, pos = 0;
        uint8_t buf[STREAM_CHUNK];
        size_t bpos = 0, blen = 0;
        void begin(Directory* d, U o, U n) { dir = d; off = o; len = n; pos = 0; bpos = blen = 0; }
        bool byte(uint8_t& out) {
            if (bpos == blen) {
                if (pos >= len) return false;
                const U doff = off + pos;
                const U page_index = dir->dispatch_base_ + doff / PAGE_PAYLOAD;
                const U slot = doff % PAGE_PAYLOAD;
                const uint8_t* pg = dir->page(page_index, PAGE_KIND_DISPATCH);
                const PageHeader ph = Directory::page_header(pg);
                const U take = std::min<U>(STREAM_CHUNK, std::min<U>(len - pos, PAGE_PAYLOAD - slot));
                need(ph.payload_bytes >= slot + take, "dispatch_stream_extent");
                std::memcpy(buf, pg + PAGE_HEADER_BYTES + slot, size_t(take));
                bpos = 0; blen = size_t(take); pos += take;
                dir->stream_bytes_ += take;
            }
            out = buf[bpos++];
            return true;
        }
    };

    struct BitReader {
        StreamReader r;
        uint8_t cur = 0;
        unsigned left = 0;
        bool bit(unsigned& out) {
            if (!left) {
                uint8_t x;
                if (!r.byte(x)) return false;
                cur = x;
                left = 8;
            }
            out = cur & 1u;
            cur >>= 1;
            --left;
            return true;
        }
    };

    struct EfCursor {
        Directory* dir = nullptr;
        unsigned list_b = 0;
        U n = 0, L = 0, emitted = 0, prev = 0, zeros = 0;
        bool have_prev = false;
        BitReader low, high;
        bool next(U& out) {
            if (emitted >= n) return false;
            bool found = false;
            unsigned b = 0;
            while (high.bit(b)) {
                if (b) { found = true; break; }
                ++zeros;
            }
            need(found, "dispatch_stream_extent", "unterminated high bits");
            U lowv = 0;
            for (U j = 0; j < L; ++j) {
                unsigned lb = 0;
                need(low.bit(lb), "dispatch_stream_extent", "low bits exhausted");
                lowv |= U(lb) << j;
            }
            const U H = (dir->hdr_.k - 1) >> L;
            need(zeros <= H, "dispatch_value_high");
            const U v = (zeros << L) | lowv;
            need(v < dir->hdr_.k, "dispatch_value_extent");
            if (have_prev && v <= prev) {
                char db[192];
                std::snprintf(db, sizeof db, "v=%" PRIu64 " prev=%" PRIu64 " emitted=%" PRIu64
                              " n=%" PRIu64 " L=%" PRIu64 " zeros=%" PRIu64 " low=%" PRIu64
                              " b=%u",
                              v, prev, emitted, n, L, zeros, lowv, list_b);
                refuse("dispatch_value_order", db);
            }
            prev = v;
            have_prev = true;
            ++emitted;
            out = v;
            return true;
        }
    };

    EfCursor list_cursor(unsigned b) {
        const FirstNode& n = first_[b & 255];
        need(!(n.flags & FLAG_BROAD), "broad_list_cursor");
        EfCursor c;
        c.dir = this;
        c.list_b = b & 255;
        c.n = n.entries;
        c.L = n.ef_l;
        need(c.L <= MAX_EF_L, "ef_l_extent");
        if (c.n) {
            const U low_bytes = n.low_bytes;
            const U high_bytes = n.region_bytes - low_bytes;
            c.low.r.begin(this, n.region_off, low_bytes);
            c.high.r.begin(this, n.region_off + low_bytes, high_bytes);
        }
        return c;
    }

    U dispatch_base() const { return dispatch_base_; }
    U file_bytes() const { return file_bytes_; }
    const Config& config() const { return cfg_; }

private:
    struct CacheSlot { bool valid = false; U index = ~U(0), clock = 0; };
    Config cfg_;
    int fd_ = -1;
    U file_bytes_ = 0;
    DirHeader hdr_{};
    std::vector<uint8_t> header_region_;
    FirstNode first_[256];
    std::vector<CacheSlot> cache_slots_;
    std::vector<uint8_t> cache_storage_;
    U clock_ = 0;
    U page_count_ = 0;
    U dispatch_base_ = 0;
    U page_loads_ = 0, page_bytes_ = 0, stream_bytes_ = 0;
    friend struct StreamReader;
};

// ---- column reader (vocab + phrases.ref only) -----------------------------

struct RefRec { U p = 0, width = 0, freq = 0; };

struct SelectStats {
    std::string mode;
    U candidate_first_bytes = 0, candidate_lists = 0, candidate_types = 0;
    U types_scanned = 0, types_selected = 0;
    U shapes_scanned = 0, shapes_selected = 0;
    U descriptors = 0, rows = 0;
    U type_lo = ~U(0), type_hi = 0;
    U rank_lo = ~U(0), rank_hi = 0, rank_count = 0;
    U excluded_descriptors = 0, excluded_rows = 0;
    // Exact left (below key_lo) / right (at or above key_hi) excluded split
    // over the whole corpus: candidate first-byte buckets are counted per
    // shape and unvisited buckets come from the directory census.
    U excluded_left_descriptors = 0, excluded_left_rows = 0;
    U excluded_right_descriptors = 0, excluded_right_rows = 0;
    U page_loads = 0, page_bytes = 0, dispatch_bytes_logical = 0;
    U blocks_read = 0, ref_bytes_read = 0, vox_bytes_read = 0, payload_bytes_read = 0;
    U last_included_key_len = 0;
    std::vector<uint8_t> last_included_key;
    U last_included_type = ~U(0), last_included_off = 0;
    U last_excluded_left_key_len = 0;
    std::vector<uint8_t> last_excluded_left_key;
    U last_excluded_left_type = ~U(0), last_excluded_left_off = 0;
    // Minimum shape key at or above the upper bound among visited candidate
    // shapes; empty when the upper boundary byte was outside the dispatch set.
    U first_excluded_key_len = 0;
    std::vector<uint8_t> first_excluded_key;
    U first_excluded_type = ~U(0), first_excluded_off = 0;
    struct ShapeRef { U type = 0, off = 0, head = 0, freq = 0; };
    std::vector<ShapeRef> first_excluded_group;
    bool broad_fallback = false;
    U total_col_bytes() const { return ref_bytes_read + vox_bytes_read + payload_bytes_read; }
};

class Columns {
public:
    void open(const std::string& cols, const DirHeader& h) {
        h_ = h;
        vocab_fd_ = ::open((cols + "/vocab").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(vocab_fd_ >= 0, "columns_vocab_hostile", "open failed");
        refs_fd_ = ::open((cols + "/phrases.ref").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(refs_fd_ >= 0, "columns_refs_hostile", "open failed");
        struct stat vs {}, rs {};
        need(::fstat(vocab_fd_, &vs) == 0 && S_ISREG(vs.st_mode), "columns_vocab_stat");
        need(::fstat(refs_fd_, &rs) == 0 && S_ISREG(rs.st_mode), "columns_refs_stat");
        vocab_bytes_ = U(vs.st_size);
        refs_bytes_ = U(rs.st_size);
        need(refs_bytes_ % 24 == 0 && refs_bytes_ / 24 == h_.k, "columns_refs_geometry");
        need(vocab_bytes_ >= 8 * (h_.k + 1), "columns_vocab_geometry");
        U vox0 = 0, voxk = 0;
        pread_exact(vocab_fd_, &vox0, 8, 0, "columns_vox0");
        pread_exact(vocab_fd_, &voxk, 8, 8 * h_.k, "columns_voxk");
        need(vox0 == 8 * (h_.k + 1), "columns_vox_header");
        need(voxk == vocab_bytes_, "columns_vocab_extent");
        payload_base_ = vox0;
    }
    ~Columns() {
        if (vocab_fd_ >= 0) ::close(vocab_fd_);
        if (refs_fd_ >= 0) ::close(refs_fd_);
    }
    void read_block(U block_start, U count, std::vector<RefRec>& out, SelectStats& st) {
        need(block_start + count <= h_.k, "columns_refs_extent");
        out.resize(size_t(count));
        pread_exact(refs_fd_, out.data(), size_t(count) * 24, block_start * 24, "columns_refs_read");
        st.ref_bytes_read += count * 24;
        ++st.blocks_read;
    }
    void read_ref_block_raw(U block_start, U count, std::vector<uint8_t>& out, SelectStats& st) {
        need(block_start + count <= h_.k, "columns_refs_extent");
        out.resize(size_t(count) * 24);
        pread_exact(refs_fd_, out.data(), out.size(), block_start * 24, "columns_refs_read");
        st.ref_bytes_read += out.size();
        ++st.blocks_read;
    }
    void read_vox(U t, U& off, U& end, SelectStats& st) {
        need(t < h_.k, "columns_vox_extent");
        U e[2] = {0, 0};
        pread_exact(vocab_fd_, e, 16, 8 * t, "columns_vox_read");
        st.vox_bytes_read += 16;
        off = e[0];
        end = e[1];
        need(off <= end && end <= vocab_bytes_, "columns_vox_value");
    }
    void read_payload(U off, U len, std::vector<uint8_t>& out, SelectStats& st) {
        need(off <= vocab_bytes_ && len <= vocab_bytes_ - off, "columns_payload_extent");
        out.resize(size_t(len));
        if (len) pread_exact(vocab_fd_, out.data(), size_t(len), off, "columns_payload_read");
        st.payload_bytes_read += len;
    }
    U vocab_bytes() const { return vocab_bytes_; }
    U refs_bytes() const { return refs_bytes_; }

private:
    DirHeader h_{};
    int vocab_fd_ = -1, refs_fd_ = -1;
    U vocab_bytes_ = 0, refs_bytes_ = 0, payload_base_ = 0;
};

// ---- sequential column stream (broad-partition streaming fallback) --------

class ColumnStream {
public:
    void open(const std::string& cols, const DirHeader& h, SelectStats& st) {
        h_ = h;
        vfd_ = ::open((cols + "/vocab").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(vfd_ >= 0, "columns_vocab_hostile", "open failed");
        rfd_ = ::open((cols + "/phrases.ref").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(rfd_ >= 0, "columns_refs_hostile", "open failed");
        struct stat vs {}, rs {};
        need(::fstat(vfd_, &vs) == 0 && S_ISREG(vs.st_mode), "columns_vocab_stat");
        need(::fstat(rfd_, &rs) == 0 && S_ISREG(rs.st_mode), "columns_refs_stat");
        vocab_bytes_ = U(vs.st_size);
        refs_bytes_ = U(rs.st_size);
        need(refs_bytes_ % 24 == 0 && refs_bytes_ / 24 == h_.k, "columns_refs_geometry");
        need(vocab_bytes_ >= 8 * (h_.k + 1), "columns_vocab_geometry");
        U vox0 = 0, voxk = 0;
        pread_exact(vfd_, &vox0, 8, 0, "columns_vox0");
        pread_exact(vfd_, &voxk, 8, 8 * h_.k, "columns_voxk");
        need(vox0 == 8 * (h_.k + 1), "columns_vox_header");
        need(voxk == vocab_bytes_, "columns_vocab_extent");
        refs_r_.begin(rfd_, 0, refs_bytes_);
        vox_r_.begin(vfd_, 0, 8 * (h_.k + 1));
        pay_r_.begin(vfd_, vox0, voxk - vox0);
        vox_cur_ = 0;
        vox_r_.read(&vox_cur_, 8, "columns_vox_stream");
        vox_r_.read(&vox_next_, 8, "columns_vox_stream");
        payload_pos_ = vox0;
        t_ = 0;
        st.ref_bytes_read += refs_bytes_;
        st.vox_bytes_read += 8 * (h_.k + 1);
        st.payload_bytes_read += vocab_bytes_ - vox0;
    }
    ~ColumnStream() {
        if (vfd_ >= 0) ::close(vfd_);
        if (rfd_ >= 0) ::close(rfd_);
    }
    // Reads the next type; returns false at the end.
    bool next(RefRec& r, const uint8_t*& payload, U& plen, U& t) {
        if (t_ >= h_.k) return false;
        U rec[3] = {0, 0, 0};
        refs_r_.read(rec, 24, "columns_refs_stream");
        need(vox_cur_ == payload_pos_, "columns_vocab_contiguity");
        need(vox_next_ >= vox_cur_, "columns_vocab_order");
        plen = vox_next_ - vox_cur_;
        payload_.resize(size_t(plen));
        if (plen) pay_r_.read(payload_.data(), size_t(plen), "columns_payload_stream");
        payload_pos_ += plen;
        r.p = rec[0]; r.width = rec[1]; r.freq = rec[2];
        payload = payload_.data();
        t = t_;
        ++t_;
        vox_cur_ = vox_next_;
        if (t_ < h_.k) vox_r_.read(&vox_next_, 8, "columns_vox_stream");
        return true;
    }
    void finish() {
        need(payload_pos_ == vocab_bytes_, "columns_payload_total");
        need(refs_r_.remaining() == 0, "columns_refs_total");
    }

private:
    DirHeader h_{};
    int vfd_ = -1, rfd_ = -1;
    U vocab_bytes_ = 0, refs_bytes_ = 0;
    SeqReader refs_r_, vox_r_, pay_r_;
    U vox_cur_ = 0, vox_next_ = 0, payload_pos_ = 0, t_ = 0;
    std::vector<uint8_t> payload_;
};

// ---- exact selector over the directory ------------------------------------

class Selector {
public:
    Selector(Directory& dir, const std::string& cols) : dir_(dir), cols_path_(cols) {
        cols_.open(cols, dir.header());
    }

    template <class Sink>
    void run(const std::vector<uint8_t>& key_lo, const std::vector<uint8_t>& key_hi,
             Sink&& sink, SelectStats& st) {
        const DirHeader& h = dir_.header();
        dir_.reset_counters();
        st = SelectStats{};
        st.mode = "empty";
        have_candidates_ = false;
        U lo_b = key_lo.empty() ? 0 : key_lo[0];
        U hi_b = 255;
        if (!key_hi.empty()) {
            if (key_hi.size() == 1) {
                if (key_hi[0] == 0) { finish_interval(st); return; }
                hi_b = key_hi[0] - 1;
            } else {
                hi_b = key_hi[0];
            }
        }
        if (lo_b > hi_b) { finish_interval(st); return; }
        lo_b_ = lo_b; hi_b_ = hi_b; have_candidates_ = true;
        bool broad = false;
        U entries_sum = 0;
        for (U b = lo_b; b <= hi_b; ++b) {
            const FirstNode& n = dir_.first(unsigned(b));
            if (n.flags & FLAG_BROAD) { broad = true; break; }
            entries_sum = narrow(Big(entries_sum) + Big(n.entries), "candidate_entries");
        }
        // Bounded dispatch admission: a first-byte partition whose candidate
        // type entries exceed max(k/16, 1024) is streamed sequentially (exact)
        // instead of merging millions of dispatch entries and per-type random
        // reads.  The 1024 floor keeps tiny fixtures on the dispatch path.
        const U stream_entry_limit = std::max<U>(h.k / 16, 1024);
        const bool stream = broad || entries_sum > stream_entry_limit;
        st.candidate_first_bytes = hi_b - lo_b + 1;
        if (stream) {
            st.mode = "stream_scan";
            st.broad_fallback = broad;
            if (broad) {
                // Count narrow candidate lists for the report.
                for (U b = lo_b; b <= hi_b; ++b) {
                    const FirstNode& n = dir_.first(unsigned(b));
                    if (n.entries) ++st.candidate_lists;
                }
            }
            run_stream_scan(key_lo, key_hi, sink, st);
        } else {
            st.mode = "dispatch";
            run_dispatch(lo_b, hi_b, key_lo, key_hi, sink, st);
        }
        finish_interval(st);
    }

private:
    struct HeapItem { U val; unsigned b; };
    struct HeapCmp {
        bool operator()(const HeapItem& a, const HeapItem& b) const {
            if (a.val != b.val) return a.val > b.val; // min-heap
            return a.b > b.b;
        }
    };
    struct BlockCache {
        bool valid = false;
        U block = ~U(0);
        U start = 0, count = 0;
        U head_base = 0;
        std::vector<RefRec> refs;
        std::vector<U> heads;
    };

    template <class Sink>
    void emit_shape(U t, const uint8_t* payload, U payload_len, U width, U freq, U head,
                    const std::vector<uint8_t>& key_lo, const std::vector<uint8_t>& key_hi,
                    Sink&& sink, SelectStats& st) {
        const DirHeader& h = dir_.header();
        const bool term = (t == h.terminal_type);
        auto cmp_full = [](const uint8_t* ap, U al, bool at,
                           const uint8_t* bp, U bl, bool bt) {
            const int c = key_cmp(ap, al, bp, bl);
            if (c) return c;
            if (at != bt) return at ? 1 : -1;
            return 0;
        };
        auto stored_term = [&](U type) { return type != ~U(0) && type == h.terminal_type; };
        bool selected_type = false;
        for (U o = 0; o < width; ++o) {
            const uint8_t* kp = payload + o;
            const U klen = payload_len - o;
            const bool cand = kp[0] >= lo_b_ && kp[0] <= hi_b_;
            if (!key_lo.empty() && key_cmp(kp, klen, key_lo.data(), U(key_lo.size())) < 0) {
                if (cand) {
                    ++st.excluded_left_descriptors;
                    st.excluded_left_rows += freq;
                    if (st.last_excluded_left_key_len == 0 ||
                        cmp_full(kp, klen, term, st.last_excluded_left_key.data(),
                                 U(st.last_excluded_left_key.size()),
                                 stored_term(st.last_excluded_left_type)) > 0) {
                        st.last_excluded_left_key.assign(kp, kp + klen);
                        st.last_excluded_left_key_len = klen;
                        st.last_excluded_left_type = t;
                        st.last_excluded_left_off = o;
                    }
                }
                continue;
            }
            if (!key_hi.empty() && key_cmp(kp, klen, key_hi.data(), U(key_hi.size())) >= 0) {
                if (cand) {
                    ++st.excluded_right_descriptors;
                    st.excluded_right_rows += freq;
                    if (st.first_excluded_key_len == 0) {
                        st.first_excluded_key.assign(kp, kp + klen);
                        st.first_excluded_key_len = klen;
                        st.first_excluded_type = t;
                        st.first_excluded_off = o;
                        st.first_excluded_group.clear();
                        st.first_excluded_group.push_back({t, o, head, freq});
                    } else {
                        const int c = cmp_full(kp, klen, term, st.first_excluded_key.data(),
                                               U(st.first_excluded_key.size()),
                                               stored_term(st.first_excluded_type));
                        if (c < 0) {
                            st.first_excluded_key.assign(kp, kp + klen);
                            st.first_excluded_key_len = klen;
                            st.first_excluded_type = t;
                            st.first_excluded_off = o;
                            st.first_excluded_group.clear();
                            st.first_excluded_group.push_back({t, o, head, freq});
                        } else if (c == 0) {
                            st.first_excluded_group.push_back({t, o, head, freq});
                        }
                    }
                }
                continue;
            }
            if (!selected_type) {
                selected_type = true;
                ++st.types_selected;
                st.type_lo = std::min(st.type_lo, t);
                st.type_hi = std::max(st.type_hi, t);
                st.rank_lo = std::min(st.rank_lo, head);
                st.rank_hi = std::max(st.rank_hi, head + freq - 1);
                st.rank_count += freq;
            }
            ++st.shapes_selected;
            ++st.descriptors;
            st.rows += freq;
            if (st.last_included_key_len == 0 ||
                cmp_full(kp, klen, term, st.last_included_key.data(),
                         U(st.last_included_key.size()),
                         stored_term(st.last_included_type)) > 0) {
                st.last_included_key.assign(kp, kp + klen);
                st.last_included_key_len = klen;
                st.last_included_type = t;
                st.last_included_off = o;
            }
            sink(t, o, freq, head, head + freq);
        }
    }

    template <class Sink>
    void process_type(U t, const RefRec& r, U head, const std::vector<uint8_t>& key_lo,
                      const std::vector<uint8_t>& key_hi, Sink&& sink, SelectStats& st) {
        const DirHeader& h = dir_.header();
        U off = 0, end = 0;
        cols_.read_vox(t, off, end, st);
        const U payload_len = end - off;
        const U overlap = (t == h.terminal_type) ? 0 : 8;
        need(payload_len == r.width + overlap, "columns_vocab_stride",
             "payload length mismatch");
        cols_.read_payload(off, payload_len, payload_, st);
        need(r.freq > 0, "columns_refs_freq");
        ++st.types_scanned;
        st.shapes_scanned += r.width;
        emit_shape(t, payload_.data(), payload_len, r.width, r.freq, head, key_lo, key_hi,
                   sink, st);
    }

    void load_block(U block, BlockCache& bc, SelectStats& st) {
        if (bc.valid && bc.block == block) return;
        const DirHeader& h = dir_.header();
        const U B = h.block_types;
        const U start = block * B;
        const U count = std::min<U>(B, h.k - start);
        const BlockEntry be = dir_.block_entry(block);
        cols_.read_block(start, count, bc.refs, st);
        U freq_sum = 0;
        bc.heads.assign(size_t(count), 0);
        U head = be.head_base;
        for (U i = 0; i < count; ++i) {
            bc.heads[size_t(i)] = head;
            need(bc.refs[size_t(i)].freq > 0, "columns_refs_freq");
            need(bc.refs[size_t(i)].width > 0, "columns_refs_width");
            head += bc.refs[size_t(i)].freq;
            freq_sum += bc.refs[size_t(i)].freq;
        }
        need(freq_sum == be.freq_sum, "block_freq_mismatch");
        bc.valid = true; bc.block = block; bc.start = start; bc.count = count;
        bc.head_base = be.head_base;
    }

    template <class Sink>
    void run_dispatch(U lo_b, U hi_b, const std::vector<uint8_t>& key_lo,
                      const std::vector<uint8_t>& key_hi, Sink&& sink, SelectStats& st) {
        const DirHeader& h = dir_.header();
        st.candidate_first_bytes = hi_b - lo_b + 1;
        std::vector<Directory::EfCursor> cursors(256);
        std::vector<uint8_t> has_cursor(256, 0);
        std::vector<HeapItem> heap;
        for (U b = lo_b; b <= hi_b; ++b) {
            const FirstNode& n = dir_.first(unsigned(b));
            if (n.entries == 0) continue;
            ++st.candidate_lists;
            cursors[size_t(b)] = dir_.list_cursor(unsigned(b));
            has_cursor[size_t(b)] = 1;
            U v = 0;
            if (cursors[size_t(b)].next(v)) {
                heap.push_back(HeapItem{v, unsigned(b)});
                std::push_heap(heap.begin(), heap.end(), HeapCmp{});
            }
        }
        BlockCache bc;
        U prev_type = 0;
        bool have_prev = false;
        while (!heap.empty()) {
            std::pop_heap(heap.begin(), heap.end(), HeapCmp{});
            const HeapItem top = heap.back();
            heap.pop_back();
            U eq[256];
            unsigned neq = 0;
            eq[neq++] = top.b;
            while (!heap.empty() && heap.front().val == top.val) {
                std::pop_heap(heap.begin(), heap.end(), HeapCmp{});
                eq[neq++] = heap.back().b;
                heap.pop_back();
            }
            need(!have_prev || top.val > prev_type, "dispatch_merge_order");
            prev_type = top.val; have_prev = true;
            ++st.candidate_types;
            const U t = top.val;
            need(t < h.k, "dispatch_type_extent");
            const U block = t / h.block_types;
            load_block(block, bc, st);
            const U li = t - bc.start;
            need(li < bc.count, "block_slot_extent");
            process_type(t, bc.refs[size_t(li)], bc.heads[size_t(li)], key_lo, key_hi, sink, st);
            for (unsigned j = 0; j < neq; ++j) {
                const unsigned b = eq[j];
                U nv = 0;
                if (cursors[b].next(nv)) {
                    heap.push_back(HeapItem{nv, b});
                    std::push_heap(heap.begin(), heap.end(), HeapCmp{});
                }
            }
        }
    }

    template <class Sink>
    void run_stream_scan(const std::vector<uint8_t>& key_lo, const std::vector<uint8_t>& key_hi,
                         Sink&& sink, SelectStats& st) {
        const DirHeader& h = dir_.header();
        ColumnStream stream;
        stream.open(cols_path_, h, st);
        const U B = h.block_types;
        U slot = 0;
        U next_block = 0;
        U block_freq = 0;
        while (true) {
            RefRec r;
            const uint8_t* payload = nullptr;
            U plen = 0, t = 0;
            if (!stream.next(r, payload, plen, t)) break;
            if (t % B == 0) {
                const BlockEntry be = dir_.block_entry(next_block);
                need(be.head_base == slot + 1, "stream_block_head");
                block_freq = 0;
            }
            need(r.width > 0 && r.freq > 0, "columns_refs_freq");
            const U overlap = (t == h.terminal_type) ? 0 : 8;
            need(plen == r.width + overlap, "columns_vocab_stride", "payload length mismatch");
            ++st.candidate_types;
            ++st.types_scanned;
            st.shapes_scanned += r.width;
            emit_shape(t, payload, plen, r.width, r.freq, slot + 1, key_lo, key_hi, sink, st);
            slot += r.freq;
            block_freq += r.freq;
            if (t % B == B - 1 || t + 1 == h.k) {
                const BlockEntry be = dir_.block_entry(next_block);
                need(block_freq == be.freq_sum, "stream_block_freq");
                ++next_block;
            }
        }
        stream.finish();
        need(slot == h.m, "stream_occurrence_total");
        need(next_block == h.block_count, "stream_block_total");
    }

    void finish_interval(SelectStats& st) {
        const DirHeader& h = dir_.header();
        if (have_candidates_) {
            for (unsigned b = 0; b < lo_b_; ++b) {
                st.excluded_left_descriptors += dir_.first(b).desc;
                st.excluded_left_rows += dir_.first(b).rows;
            }
            for (unsigned b = unsigned(hi_b_) + 1; b < 256; ++b) {
                st.excluded_right_descriptors += dir_.first(b).desc;
                st.excluded_right_rows += dir_.first(b).rows;
            }
        } else {
            st.excluded_right_descriptors = h.descriptors - st.descriptors;
            st.excluded_right_rows = h.n - st.rows;
        }
        st.excluded_descriptors = h.descriptors - st.descriptors;
        st.excluded_rows = h.n - st.rows;
        finish_stats(st);
    }
    void finish_stats(SelectStats& st) {
        st.page_loads = dir_.page_loads();
        st.page_bytes = dir_.page_bytes_read();
        st.dispatch_bytes_logical = dir_.stream_bytes_read();
        if (st.type_lo == ~U(0)) { st.type_lo = 0; st.type_hi = 0; }
        if (st.rank_lo == ~U(0)) { st.rank_lo = 0; st.rank_hi = 0; }
    }

    Directory& dir_;
    std::string cols_path_;
    Columns cols_;
    std::vector<uint8_t> payload_;
    U lo_b_ = 0, hi_b_ = 0;
    bool have_candidates_ = false;
};

// ---- streaming builder ----------------------------------------------------

struct BuildStats {
    U n = 0, m = 0, k = 0, descriptors = 0;
    U terminal_type = 0, terminal_width = 0, end_pred_byte = 0;
    U pair_entries = 0, short_key_desc = 0, short_key_rows = 0;
    U block_count = 0, block_pages = 0, child_pages = 0;
    U dispatch_bytes = 0, dispatch_pages = 0, list_entries = 0, broad_lists = 0;
    U file_bytes = 0, header_bytes = HEADER_BYTES;
    U temp_bytes = 0, list_cap = 0;
    U build_working_bytes = BUILD_MIN_CREDIT;
    U digest = 0;
    double pass_s = 0, finalize_s = 0;
};

class Builder {
public:
    Builder(const Config& cfg, const std::string& out_path, const std::string& temp_dir)
        : cfg_(cfg), out_path_(out_path), temp_dir_(temp_dir) {
        validate_config(cfg_, true);
        for (unsigned b = 0; b < 256; ++b) {
            pair_desc_[b].assign(256, 0);
            pair_rows_[b].assign(256, 0);
            prev_type_[b] = 0;
            have_prev_[b] = false;
        }
        for (unsigned b = 0; b < 256; ++b) {
            first_desc_[b] = first_rows_[b] = 0;
            list_entries_[b] = 0;
            broad_[b] = false;
            short_first_desc_[b] = short_first_rows_[b] = 0;
        }
    }
    ~Builder() {
        for (auto& w : temp_) w.close_unlink();
        if (!finished_ && out_fd_ >= 0) {
            ::close(out_fd_); out_fd_ = -1;
            if (!out_path_.empty()) ::unlink(out_path_.c_str());
        }
    }

    void begin_pass() {
        out_fd_ = ::open(out_path_.c_str(), O_CREAT | O_RDWR | O_TRUNC | O_CLOEXEC, 0600);
        need(out_fd_ >= 0, "directory_create", out_path_.c_str());
        // Reserve the deterministic header region; block pages follow at once.
        std::vector<uint8_t> zero(HEADER_BYTES, 0);
        pwrite_exact(out_fd_, zero.data(), zero.size(), 0, "directory_header_reserve");
        temp_.resize(256);
        const std::string prefix = temp_dir_ + "/srlist-";
        for (unsigned b = 0; b < 256; ++b) {
            const std::string lp = prefix + std::to_string(b);
            need(temp_[b].open_on(lp), "temp_create", lp.c_str());
        }
        block_page_buf_.assign(PAGE_PAYLOAD, 0);
        block_page_entries_ = 0;
        block_page_index_ = 0;
        digest_ = 1469598103934665603ull;
    }

    void add_type(U id, const uint8_t* payload, U payload_len, U p, U width, U freq, U n) {
        const U expect_id = types_;
        need(id == expect_id, "build_type_order");
        need(width > 0 && freq > 0, "build_type_extent");
        need(p < n && width <= n - p, "build_ref_extent");
        const bool last = (width == n - p);
        if (last) {
            need(eof_ == ~U(0), "build_terminal_unique");
            need(freq == 1, "build_terminal_freq");
            eof_ = id;
            terminal_width_ = width;
            need(payload_len == width, "build_terminal_stride");
            need(payload_len >= 1, "build_terminal_width");
            end_pred_byte_ = payload[width - 1];
        } else {
            need(n - p - width >= 8, "build_overlap_extent");
            need(payload_len == width + 8, "build_payload_stride");
        }
        // Block head/freq summary.
        const U B = cfg_.block_types;
        if (id % B == 0) {
            block_head_base_ = slot_ + 1;
            block_freq_sum_ = 0;
        }
        block_freq_sum_ += freq;
        // Census and per-type distinct first-byte mask.
        U mask[4] = {0, 0, 0, 0};
        for (U o = 0; o < width; ++o) {
            const unsigned b = payload[o];
            ++first_desc_[b];
            first_rows_[b] += freq;
            mask[b >> 6] |= U(1) << (b & 63);
            const U klen = payload_len - o;
            if (klen >= 2) {
                const unsigned b2 = payload[o + 1];
                ++pair_desc_[b][b2];
                pair_rows_[b][b2] += freq;
            } else {
                ++short_key_desc_;
                short_key_rows_ += freq;
                ++short_first_desc_[b];
                short_first_rows_[b] += freq;
            }
        }
        for (unsigned b = 0; b < 256; ++b) {
            if (!((mask[b >> 6] >> (b & 63)) & 1)) continue;
            if (broad_[b]) continue;
            if (cfg_.list_cap && list_entries_[b] >= cfg_.list_cap) {
                // Exceeded the admitted per-list cap: mark broad and discard the
                // temporary list; selection falls back to exact streaming.
                broad_[b] = true;
                list_entries_[b] = 0;
                temp_[b].close_unlink();
                continue;
            }
            const U delta = have_prev_[b] ? id - prev_type_[b] : id;
            temp_[b].put_varint(delta);
            prev_type_[b] = id;
            have_prev_[b] = true;
            ++list_entries_[b];
        }
        descriptors_ += width;
        owned_bytes_ += Big(width) * Big(freq);
        slot_ += freq;
        ++types_;
        if (id % B == B - 1) flush_block();
    }

    BuildStats finish(U n) {
        const double t_fin0 = now_s();
        need(types_ > 0, "build_empty");
        need(eof_ != ~U(0), "build_terminal_missing");
        need(owned_bytes_ == Big(n), "build_owned_bytes");
        need(slot_ > 0, "build_occurrences");
        if (types_ % cfg_.block_types != 0) flush_block();
        flush_block_page();
        need(owned_bytes_ == Big(n), "build_owned_total");
        // Census partition checks.
        Big fd = 0, fr = 0, pd = 0, pr = 0;
        for (unsigned b = 0; b < 256; ++b) {
            fd += first_desc_[b];
            fr += first_rows_[b];
            U bd = 0, br = 0;
            for (unsigned b2 = 0; b2 < 256; ++b2) { bd += pair_desc_[b][b2]; br += pair_rows_[b][b2]; }
            need(bd + short_first_desc_[b] == first_desc_[b], "census_first_desc_partition");
            need(br + short_first_rows_[b] == first_rows_[b], "census_first_rows_partition");
            pd += bd; pr += br;
        }
        need(pd + Big(short_key_desc_) == Big(descriptors_), "census_desc_partition");
        need(pr + Big(short_key_rows_) == Big(n), "census_rows_partition");
        need(fd == Big(descriptors_), "census_first_desc_total");
        need(fr == Big(n), "census_first_rows_total");
        node_count_ = 0;
        std::vector<ChildEntry> children;
        children.reserve(24576);
        for (unsigned b = 0; b < 256; ++b) {
            U first_idx = U(children.size());
            for (unsigned b2 = 0; b2 < 256; ++b2) {
                if (!pair_desc_[b][b2]) continue;
                ChildEntry e{pair_desc_[b][b2], pair_rows_[b][b2], U((b << 8) | b2)};
                children.push_back(e);
            }
            pair_first_[b] = first_idx;
            pair_count_[b] = U(children.size()) - first_idx;
        }
        const U pair_entries = U(children.size());
        const U child_pages = divup(pair_entries, CHILDREN_PER_PAGE);
        // Exact Elias-Fano region sizes (depend only on entries/k/L).
        U dispatch_bytes = 0;
        U list_entries_total = 0;
        U broad_lists = 0;
        for (unsigned b = 0; b < 256; ++b) {
            if (broad_[b]) {
                ++broad_lists;
                region_off_[b] = dispatch_bytes;
                region_bytes_[b] = 0;
                low_bytes_[b] = 0;
                ef_l_[b] = 0;
                continue;
            }
            const U nb = list_entries_[b];
            list_entries_total += nb;
            region_off_[b] = dispatch_bytes;
            if (!nb) { region_bytes_[b] = 0; low_bytes_[b] = 0; ef_l_[b] = 0; continue; }
            U best_L = 0, best_bytes = UINT64_MAX, best_low = 0;
            for (U L = 0; L <= MAX_EF_L; ++L) {
                const U low_bytes = (nb * L + 7) / 8;
                const U H = (types_ - 1) >> L;
                const U high_bytes = (nb + H + 7) / 8;
                const U total = low_bytes + high_bytes;
                if (total < best_bytes) { best_bytes = total; best_L = L; best_low = low_bytes; }
            }
            ef_l_[b] = best_L;
            low_bytes_[b] = best_low;
            region_bytes_[b] = best_bytes;
            dispatch_bytes = narrow(Big(dispatch_bytes) + Big(best_bytes), "dispatch_bytes");
        }
        const U dispatch_pages = divup(dispatch_bytes, PAGE_PAYLOAD);
        const U block_pages = block_page_index_;
        const Big total_pages = Big(block_pages) + Big(child_pages) + Big(dispatch_pages);
        const Big total_bytes = Big(HEADER_BYTES) + total_pages * PAGE_BYTES;
        if (cfg_.max_dir_bytes) {
            need(total_bytes <= Big(cfg_.max_dir_bytes), "directory_cap",
                 "admitted max_dir_bytes exceeded");
        }
        const U file_bytes = narrow(total_bytes, "directory_size_overflow");
        // ---- write child pages ----
        U child_page_entries = 0;
        std::vector<uint8_t> page_buf(PAGE_PAYLOAD, 0);
        U page_index = block_pages;
        for (U i = 0; i < child_pages; ++i) {
            std::fill(page_buf.begin(), page_buf.end(), 0);
            const U cnt = std::min<U>(CHILDREN_PER_PAGE, pair_entries - child_page_entries);
            std::memcpy(page_buf.data(), children.data() + child_page_entries, size_t(cnt) * sizeof(ChildEntry));
            write_page(page_index, PAGE_KIND_CHILD, page_buf.data(), cnt * sizeof(ChildEntry));
            ++page_index;
            child_page_entries += cnt;
        }
        need(child_page_entries == pair_entries, "child_page_coverage");
        // ---- write dispatch pages (Elias-Fano) ----
        dispatch_page_index_ = block_pages + child_pages;
        dispatch_page_entries_ = 0;
        std::fill(page_buf.begin(), page_buf.end(), 0);
        dispatch_page_buf_.assign(PAGE_PAYLOAD, 0);
        dispatch_page_used_ = 0;
        dispatch_bytes_written_ = 0;
        for (unsigned b = 0; b < 256; ++b) {
            if (broad_[b] || list_entries_[b] == 0) continue;
            const U L = ef_l_[b];
            const U low_bytes = low_bytes_[b];
            const U high_bytes = region_bytes_[b] - low_bytes;
            need(region_off_[b] == dispatch_bytes_written_, "dispatch_region_written");
            // Pass 1: low bits.
            {
                BitWriter bw(this);
                bw.region_start = dispatch_bytes_written_;
                decode_temp(b, [&](U v) {
                    if (L) bw.put_bits(v & ((U(1) << L) - 1), unsigned(L));
                });
                bw.finish_region(low_bytes);
            }
            // Pass 2: high unary bits.
            {
                BitWriter bw(this);
                bw.region_start = dispatch_bytes_written_;
                U prev_high = 0;
                decode_temp(b, [&](U v) {
                    const U h = v >> L;
                    need(h >= prev_high, "temp_high_order");
                    bw.put_zeros(h - prev_high);
                    bw.put_one();
                    prev_high = h;
                });
                bw.finish_region(high_bytes);
            }
            need(dispatch_bytes_written_ == region_off_[b] + region_bytes_[b], "dispatch_region_extent");
        }
        flush_dispatch_page();
        need(dispatch_bytes_written_ == dispatch_bytes, "dispatch_bytes_total");
        need(dispatch_page_entries_ == dispatch_pages, "dispatch_page_total");
        // ---- header ----
        DirHeader h{};
        std::memcpy(h.magic, DIR_MAGIC, 8);
        h.version = DIR_VERSION;
        h.page_bytes = PAGE_BYTES;
        h.header_bytes = HEADER_BYTES;
        h.block_types = cfg_.block_types;
        h.n = n;
        h.m = slot_;
        h.k = types_;
        h.descriptors = descriptors_;
        h.terminal_type = eof_;
        h.terminal_width = terminal_width_;
        h.end_pred_byte = end_pred_byte_;
        h.pair_entries = pair_entries;
        h.short_key_desc = short_key_desc_;
        h.short_key_rows = short_key_rows_;
        h.block_count = divup(types_, cfg_.block_types);
        h.block_pages = block_pages;
        h.child_pages = child_pages;
        h.dispatch_bytes = dispatch_bytes;
        h.dispatch_pages = dispatch_pages;
        h.list_cap = cfg_.list_cap;
        h.broad_lists = broad_lists;
        h.list_entries = list_entries_total;
        h.digest = digest_;
        std::vector<uint8_t> hregion(HEADER_BYTES, 0);
        std::memcpy(hregion.data(), &h, sizeof(DirHeader));
        FirstNode nodes[256];
        for (unsigned b = 0; b < 256; ++b) {
            FirstNode& nd = nodes[b];
            nd.desc = first_desc_[b];
            nd.rows = first_rows_[b];
            nd.entries = broad_[b] ? 0 : list_entries_[b];
            nd.pair_first = pair_first_[b];
            nd.pair_count = pair_count_[b];
            nd.region_off = region_off_[b];
            nd.region_bytes = region_bytes_[b];
            nd.low_bytes = low_bytes_[b];
            nd.ef_l = ef_l_[b];
            nd.flags = broad_[b] ? FLAG_BROAD : 0;
        }
        std::memcpy(hregion.data() + FIRSTNODE_OFFSET, nodes, sizeof(nodes));
        {
            DirHeader c = h;
            c.checksum = 0;
            std::memcpy(hregion.data(), &c, sizeof(DirHeader));
            const U checksum = fnv1a(hregion.data(), HEADER_BYTES);
            c.checksum = checksum;
            std::memcpy(hregion.data(), &c, sizeof(DirHeader));
        }
        pwrite_exact(out_fd_, hregion.data(), HEADER_BYTES, 0, "directory_header_write");
        struct stat st {};
        need(::fstat(out_fd_, &st) == 0 && U(st.st_size) == file_bytes, "directory_final_extent");
        ::close(out_fd_);
        out_fd_ = -1;
        finished_ = true;
        for (auto& w : temp_) { w.close_unlink(); }
        BuildStats s;
        s.n = n; s.m = slot_; s.k = types_; s.descriptors = descriptors_;
        s.terminal_type = eof_; s.terminal_width = terminal_width_; s.end_pred_byte = end_pred_byte_;
        s.pair_entries = pair_entries; s.short_key_desc = short_key_desc_; s.short_key_rows = short_key_rows_;
        s.block_count = h.block_count; s.block_pages = block_pages; s.child_pages = child_pages;
        s.dispatch_bytes = dispatch_bytes; s.dispatch_pages = dispatch_pages;
        s.list_entries = list_entries_total; s.broad_lists = broad_lists;
        s.file_bytes = file_bytes; s.header_bytes = HEADER_BYTES;
        for (auto& w : temp_) s.temp_bytes += w.bytes;
        s.list_cap = cfg_.list_cap;
        s.digest = digest_;
        s.finalize_s = now_s() - t_fin0;
        return s;
    }
    void set_pass_s(double s) { pass_s_ = s; }
    double pass_s() const { return pass_s_; }

private:
    struct BitWriter {
        Builder* b;
        uint8_t cur = 0;
        unsigned nbits = 0;
        U emitted = 0;
        explicit BitWriter(Builder* bb) : b(bb) {}
        void flush_byte() {
            if (!nbits) return;
            b->dispatch_put(cur);
            cur = 0; nbits = 0;
        }
        void put_bit(unsigned bit) {
            cur |= uint8_t((bit & 1u) << nbits);
            ++nbits;
            if (nbits == 8) flush_byte();
        }
        void put_one() { put_bit(1); }
        void put_bits(U v, unsigned count) {
            for (unsigned i = 0; i < count; ++i) put_bit(unsigned((v >> i) & 1));
        }
        void put_zeros(U count) {
            // Bulk advance zero bits.
            while (count && nbits) { put_bit(0); --count; }
            const U full = count / 8;
            for (U i = 0; i < full; ++i) b->dispatch_put(0);
            count -= full * 8;
            while (count) { put_bit(0); --count; }
        }
        void finish_region(U expected_bytes) {
            flush_byte();
            emitted = b->dispatch_bytes_written_ - region_start;
            need(emitted <= expected_bytes, "ef_region_overflow");
            while (emitted < expected_bytes) {
                b->dispatch_put(0);
                ++emitted;
            }
            need(emitted == expected_bytes, "ef_region_written");
        }
        U region_start = 0;
    };

    void dispatch_put(uint8_t v) {
        if (dispatch_page_used_ == PAGE_PAYLOAD) flush_dispatch_page();
        dispatch_page_buf_[dispatch_page_used_++] = v;
        ++dispatch_bytes_written_;
    }
    void flush_dispatch_page() {
        if (dispatch_page_used_ == 0) return;
        std::vector<uint8_t> payload(PAGE_PAYLOAD, 0);
        std::memcpy(payload.data(), dispatch_page_buf_.data(), dispatch_page_used_);
        write_page(dispatch_page_index_, PAGE_KIND_DISPATCH, payload.data(), dispatch_page_used_);
        ++dispatch_page_index_;
        ++dispatch_page_entries_;
        dispatch_page_used_ = 0;
    }
    void write_page(U index, U kind, const uint8_t* payload, U used) {
        need(used <= PAGE_PAYLOAD, "page_payload_overflow");
        std::vector<uint8_t> page(PAGE_BYTES, 0);
        PageHeader ph{};
        std::memcpy(ph.magic, PAGE_MAGIC, 8);
        ph.kind = kind;
        ph.index = index;
        ph.payload_bytes = used;
        ph.checksum = 0;
        std::memcpy(page.data(), &ph, sizeof(PageHeader));
        std::memcpy(page.data() + PAGE_HEADER_BYTES, payload, size_t(used));
        {
            PageHeader c = ph;
            c.checksum = 0;
            const U x = fnv1a(&c, sizeof(PageHeader));
            const U y = fnv1a(page.data() + PAGE_HEADER_BYTES, PAGE_PAYLOAD, x);
            ph.checksum = y;
            std::memcpy(page.data(), &ph, sizeof(PageHeader));
        }
        pwrite_exact(out_fd_, page.data(), PAGE_BYTES, HEADER_BYTES + index * PAGE_BYTES, "page_write");
        digest_ = fnv1a(page.data(), PAGE_BYTES, digest_);
    }
    void flush_block() {
        need(block_page_entries_ < BLOCKS_PER_PAGE, "block_page_overflow");
        BlockEntry e{block_head_base_, block_freq_sum_};
        std::memcpy(block_page_buf_.data() + block_page_entries_ * sizeof(BlockEntry), &e, sizeof(BlockEntry));
        ++block_page_entries_;
        ++blocks_flushed_;
        if (block_page_entries_ == BLOCKS_PER_PAGE) flush_block_page();
    }
    void flush_block_page() {
        if (block_page_entries_ == 0) return;
        const U used = block_page_entries_ * sizeof(BlockEntry);
        // block_page_buf_ is zero-padded beyond used by construction.
        write_page(block_page_index_, PAGE_KIND_BLOCK, block_page_buf_.data(), used);
        ++block_page_index_;
        std::fill(block_page_buf_.begin(), block_page_buf_.end(), 0);
        block_page_entries_ = 0;
    }
    template <class Fn>
    void decode_temp(unsigned b, Fn&& fn) {
        temp_[b].flush();
        const std::string& p = temp_[b].path;
        need(!p.empty(), "temp_missing");
        const U bytes = temp_[b].bytes;
        int fd = ::open(p.c_str(), O_RDONLY | O_CLOEXEC);
        need(fd >= 0, "temp_reopen");
        SeqReader r;
        r.begin(fd, 0, bytes);
        U prev = 0, count = 0;
        uint8_t x = 0;
        while (true) {
            if (!r.byte(x)) break;
            U delta = U(x & 0x7f);
            unsigned shift = 7;
            while (x & 0x80) {
                need(r.byte(x), "temp_varint_extent");
                need(shift < 64, "temp_varint_overflow");
                delta |= U(x & 0x7f) << shift;
                shift += 7;
            }
            const U v = count == 0 ? delta : prev + delta;
            need(v < types_, "temp_value_extent");
            need(count == 0 || v > prev, "temp_value_order");
            prev = v;
            ++count;
            fn(v);
        }
        need(count == list_entries_[b], "temp_entry_count");
        ::close(fd);
    }
    double now_s() const {
        struct timespec ts {};
        ::clock_gettime(CLOCK_MONOTONIC, &ts);
        return double(ts.tv_sec) + double(ts.tv_nsec) * 1e-9;
    }

    Config cfg_;
    std::string out_path_, temp_dir_;
    int out_fd_ = -1;
    bool finished_ = false;
    double pass_s_ = 0;
    std::vector<VarintTempWriter> temp_;
    std::vector<uint8_t> block_page_buf_;
    U block_page_entries_ = 0, block_page_index_ = 0, blocks_flushed_ = 0;
    U digest_ = 0;
    U list_cap_ = 0;
    // Per-pass state.
    std::vector<U> pair_desc_[256];
    std::vector<U> pair_rows_[256];
    U first_desc_[256], first_rows_[256];
    U short_first_desc_[256], short_first_rows_[256];
    U short_key_desc_ = 0, short_key_rows_ = 0;
    U list_entries_[256];
    bool broad_[256];
    U prev_type_[256];
    bool have_prev_[256];
    U pair_first_[256], pair_count_[256];
    U region_off_[256], region_bytes_[256], low_bytes_[256], ef_l_[256];
    U node_count_ = 0;
    U types_ = 0, descriptors_ = 0, slot_ = 0;
    Big owned_bytes_ = 0;
    U eof_ = ~U(0), terminal_width_ = 0, end_pred_byte_ = 0;
    U block_head_base_ = 1, block_freq_sum_ = 0;
    // Dispatch page writer state.
    U dispatch_page_index_ = 0, dispatch_page_entries_ = 0;
    std::vector<uint8_t> dispatch_page_buf_;
    U dispatch_page_used_ = 0, dispatch_bytes_written_ = 0;
};

} // namespace srdir
