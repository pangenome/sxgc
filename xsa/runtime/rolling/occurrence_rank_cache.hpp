#pragma once
// Private W35 occurrence-rank metadata cache for lexical superbands.
//
// The cache persists the exact occurrence-rank metadata touched by one or
// more lexical superbands so adjacent/overlapping slices (different processes
// or a shared in-process reader) do not rescan `inverse`/`parse.u64` or
// recompute local PLCP/RMQ metadata.  It is keyed by touched type/head-rank
// groups and global ranks and stores, for each cached rank:
//
//   * exact ordinal, text position, successor rank and type id;
//   * exact previous_lcp (PLCP) whenever rank-1 is also cached;
//   * a per-type-group segment tree (local RMQ) over the group's PLCP values.
//
// File layout (`XSRKMC01`, version 1, deterministic):
//   * fixed 32 KiB header region (geometry, page/field sizes, counts, whole
//     data-page FNV-1a digest, header checksum);
//   * fixed 8 KiB pages with a 40-byte checksummed header: record pages sorted
//     by global rank, then group pages holding variable-length RMQ entries
//     sorted by type id / head rank.
//
// Readers use one fd, a bounded LRU page window and an optional byte credit;
// control, credit, geometry, version and corruption refusals are named on
// stderr (`PFP_RANK_METADATA_CACHE_REFUSED kind=...`).  Builds are bounded by
// an optional byte cap and unlink partial output on refusal.
//
// Default builds do not compile or include this header.
#ifndef PFP_RANK_METADATA_CACHE
#error "occurrence_rank_cache.hpp is private to the gated PFP_RANK_METADATA_CACHE prototype"
#endif

#include <algorithm>
#include <cerrno>
#include <cinttypes>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <list>
#include <stdexcept>
#include <unordered_map>
#include <string>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

namespace rankcache {

using U = uint64_t;
using Big = unsigned __int128;

constexpr char CACHE_MAGIC[8] = {'X', 'S', 'R', 'K', 'M', 'C', '0', '1'};
constexpr char PAGE_MAGIC[8] = {'X', 'S', 'R', 'K', 'P', 'G', '0', '1'};
constexpr U CACHE_VERSION = 1;
constexpr U PAGE_BYTES = 8192;
constexpr U PAGE_HEADER_BYTES = 40;
constexpr U PAGE_PAYLOAD = PAGE_BYTES - PAGE_HEADER_BYTES; // 8152
constexpr U HEADER_BYTES = 32768;
constexpr U HEADER_STRUCT_BYTES = 512;
constexpr U PAGE_KIND_RECORD = 1;
constexpr U PAGE_KIND_GROUP = 2;
constexpr U MAX_CACHE_PAGES = 64;
constexpr U DEFAULT_CACHE_PAGES = 8;
constexpr U MAX_SHARED_CACHE_PAGES = 32768;
constexpr U RECORD_FIELDS = 6; // rank, ordinal, position, successor, type_id, plcp
constexpr U INDEX_BASE = HEADER_STRUCT_BYTES;
constexpr U INDEX_AVAIL = HEADER_BYTES - INDEX_BASE;

struct CacheHeader {
    char magic[8];
    U version, page_bytes, header_bytes;
    U field_bytes, record_bytes, records, record_pages;
    U groups, group_payload_bytes, group_pages;
    U n, m, k, terminal_type;
    U digest, checksum;
    // Sparse page index laid out in the header region after INDEX_BASE:
    // record samples store the first rank of every index_stride-th record page;
    // group samples store (first type_id, payload offset) of the first group
    // entry starting at or after every index_stride-th group page.  Zero
    // index_stride marks a legacy cache with no index (streaming fallback).
    U index_stride;
    U record_index_entries, group_index_entries;
    U record_index_offset, group_index_offset;
    U index_field_bytes;
    U reserved[8];
};
static_assert(sizeof(CacheHeader) <= HEADER_STRUCT_BYTES, "rank cache header layout");
static_assert(offsetof(CacheHeader, checksum) == 128, "rank cache header checksum offset");

struct PageHeader {
    char magic[8];
    U kind, index, payload_bytes, checksum;
};
static_assert(sizeof(PageHeader) == PAGE_HEADER_BYTES, "rank cache page header layout");

inline U fnv1a(const void* p, size_t n, U h = 1469598103934665603ull) {
    const uint8_t* b = static_cast<const uint8_t*>(p);
    for (size_t i = 0; i < n; ++i) { h ^= b[i]; h *= 1099511628211ull; }
    return h;
}

[[noreturn]] inline void refuse(const char* kind, const char* detail = "") {
    std::fprintf(stderr, "PFP_RANK_METADATA_CACHE_REFUSED kind=%s %s\n", kind, detail);
    throw std::runtime_error(std::string("rank metadata cache refused: ") + kind);
}
inline void need(bool ok, const char* kind, const char* detail = "") {
    if (!ok) refuse(kind, detail);
}
inline U divup(U a, U b) { return b ? (a / b + (a % b ? 1 : 0)) : 0; }
inline U next_pow2(U x) {
    U b = 1;
    while (b < x) { need(b <= (U(1) << 62), "group_base_overflow"); b <<= 1; }
    return b;
}

struct Record {
    U rank = 0, ordinal = 0, position = 0, successor = 0, type_id = 0, plcp = 0;
    bool plcp_valid = false;
};

struct Group {
    U type_id = 0, head = 0, freq = 0, base = 0;
    std::vector<U> tree; // 2*base segment tree over group PLCP values
};

struct Config {
    U cache_pages = DEFAULT_CACHE_PAGES;
    U credit_bytes = 0;
    bool credit_set = false;
    bool verify_digest = false;
    U max_bytes = 0;
    bool shared_mode = false; // opt-in in-process shared reader window
};

inline void validate_config(const Config& c) {
    const U max_pages = c.shared_mode ? MAX_SHARED_CACHE_PAGES : MAX_CACHE_PAGES;
    need(c.cache_pages >= 1 && c.cache_pages <= max_pages,
         "invalid_control", "cache_pages");
    if (c.credit_set)
        need(U(c.cache_pages) * PAGE_BYTES <= c.credit_bytes,
             "credit_shortfall", "cache_pages*page_bytes exceeds credit");
}

struct BuildStats {
    U file_bytes = 0, header_bytes = HEADER_BYTES, page_bytes = PAGE_BYTES;
    U field_bytes = 0, record_bytes = 0;
    U records = 0, record_pages = 0;
    U groups = 0, group_payload_bytes = 0, group_pages = 0;
    U rmq_values = 0, digest = 0;
    U n = 0, m = 0, k = 0, terminal_type = 0;
    U index_stride = 0, index_field_bytes = 0;
    U record_index_entries = 0, group_index_entries = 0;
    U index_bytes = 0;
};

struct ReaderStats {
    U page_loads = 0, page_bytes = 0;
};

inline U field_bytes_for(U n, U m, U k, U terminal_type) {
    (void)terminal_type;
    // 4-byte fields require every stored value to fit below the sentinel.
    if (n < 0xffffffffull && m < 0xffffffffull && k < 0xffffffffull) return 4;
    need(n < UINT64_MAX && m < UINT64_MAX && k < UINT64_MAX, "geometry_field_extent");
    return 8;
}

inline void encode_field(uint8_t* dst, U v, U field_bytes) {
    if (field_bytes == 4) {
        need(v <= 0xffffffffull, "field_extent");
        const uint32_t x = uint32_t(v);
        std::memcpy(dst, &x, 4);
    } else {
        std::memcpy(dst, &v, 8);
    }
}
inline U decode_field(const uint8_t* src, U field_bytes) {
    if (field_bytes == 4) {
        uint32_t x = 0;
        std::memcpy(&x, src, 4);
        return U(x);
    }
    U x = 0;
    std::memcpy(&x, src, 8);
    return x;
}
inline U plcp_sentinel(U field_bytes) {
    return field_bytes == 4 ? U(0xffffffffu) : UINT64_MAX;
}
inline U index_sentinel(U ifb) {
    return ifb == 4 ? U(0xffffffffu) : UINT64_MAX;
}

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

inline bool valid_tree(const Group& g, U n, U field_bytes) {
    if (!g.freq || g.base != next_pow2(g.freq)) return false;
    if (g.tree.size() != size_t(2 * g.base)) return false;
    const U sentinel = plcp_sentinel(field_bytes);
    for (U i = 0; i < g.freq; ++i) {
        const U v = g.tree[size_t(g.base + i)];
        if (v == sentinel || v > n) return false;
    }
    for (U i = g.freq; i < g.base; ++i)
        if (g.tree[size_t(g.base + i)] != sentinel) return false;
    for (U i = g.base; i-- > 1;) {
        const U want = std::min(g.tree[size_t(i * 2)], g.tree[size_t(i * 2 + 1)]);
        if (g.tree[size_t(i)] != want) return false;
    }
    return true;
}

// ---- reader with bounded LRU page window ----------------------------------

class Reader {
public:
    Reader(const std::string& path, const Config& cfg) : cfg_(cfg) {
        validate_config(cfg_);
        fd_ = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(fd_ >= 0, "cache_open", path.c_str());
        struct stat st {};
        need(::fstat(fd_, &st) == 0 && S_ISREG(st.st_mode), "cache_stat");
        file_bytes_ = U(st.st_size);
        need(file_bytes_ >= HEADER_BYTES, "cache_extent", "header");
        header_region_.assign(HEADER_BYTES, 0);
        pread_exact(fd_, header_region_.data(), HEADER_BYTES, 0, "cache_header_read");
        std::memcpy(&hdr_, header_region_.data(), sizeof(CacheHeader));
        need(std::memcmp(hdr_.magic, CACHE_MAGIC, 8) == 0, "header_magic");
        need(hdr_.version == CACHE_VERSION, "header_version");
        need(hdr_.page_bytes == PAGE_BYTES, "header_page_bytes");
        need(hdr_.header_bytes == HEADER_BYTES, "header_bytes");
        need(hdr_.field_bytes == 4 || hdr_.field_bytes == 8, "header_field_bytes");
        need(hdr_.record_bytes == RECORD_FIELDS * hdr_.field_bytes, "header_record_bytes");
        {
            CacheHeader c = hdr_;
            c.checksum = 0;
            std::memcpy(header_region_.data(), &c, sizeof(CacheHeader));
            need(fnv1a(header_region_.data(), HEADER_BYTES) == hdr_.checksum, "header_checksum");
        }
        need(hdr_.n > 0 && hdr_.m > 0 && hdr_.k > 0, "header_geometry");
        need(hdr_.terminal_type < hdr_.k, "header_terminal_type");
        need(hdr_.records > 0 && hdr_.groups > 0, "header_counts");
        records_per_page_ = PAGE_PAYLOAD / hdr_.record_bytes;
        need(records_per_page_ > 0, "header_record_pages");
        need(hdr_.record_pages == divup(hdr_.records, records_per_page_),
             "header_record_pages");
        need(hdr_.group_pages == divup(hdr_.group_payload_bytes, PAGE_PAYLOAD),
             "header_group_pages");
        const U total_pages = hdr_.record_pages + hdr_.group_pages;
        need(Big(total_pages) * Big(PAGE_BYTES) + Big(HEADER_BYTES) == Big(file_bytes_),
             "cache_extent", "file size");
        load_index();
        cache_slots_.assign(size_t(cfg_.cache_pages), CacheSlot{});
        cache_storage_.assign(size_t(cfg_.cache_pages) * PAGE_BYTES, 0);
        if (cfg_.cache_pages > MAX_CACHE_PAGES) {
            use_lru_map_ = true;
            lru_it_.reserve(size_t(cfg_.cache_pages) * 2 + 1);
        }
        if (cfg_.verify_digest) verify_all();
    }
    ~Reader() { if (fd_ >= 0) ::close(fd_); }
    Reader(const Reader&) = delete;
    Reader& operator=(const Reader&) = delete;

    const CacheHeader& header() const { return hdr_; }
    const Config& config() const { return cfg_; }
    U file_bytes() const { return file_bytes_; }
    U page_loads() const { return page_loads_; }
    U page_bytes_read() const { return page_bytes_; }
    U field_bytes() const { return hdr_.field_bytes; }
    U record_bytes() const { return hdr_.record_bytes; }
    bool has_sparse_index() const { return has_index_; }
    const std::vector<U>& record_index() const { return record_index_; }
    U index_stride() const { return hdr_.index_stride; }
    U index_bytes() const { return index_bytes_; }
    void reset_counters() { page_loads_ = page_bytes_ = 0; }

    void require_geometry(U n, U m, U k, U terminal_type) const {
        if (hdr_.n != n || hdr_.m != m || hdr_.k != k ||
            hdr_.terminal_type != terminal_type)
            refuse("geometry", "cache geometry differs from superband geometry");
    }

    static PageHeader page_header(const uint8_t* pg) {
        PageHeader ph{};
        std::memcpy(&ph, pg, sizeof(PageHeader));
        return ph;
    }

    void load_index() {
        const bool any = hdr_.index_stride || hdr_.record_index_entries ||
                         hdr_.group_index_entries || hdr_.record_index_offset ||
                         hdr_.group_index_offset || hdr_.index_field_bytes;
        if (!any) { has_index_ = false; index_bytes_ = 0; return; }
        need(hdr_.index_stride >= 1 &&
             (hdr_.index_stride & (hdr_.index_stride - 1)) == 0,
             "header_index", "index_stride");
        need(hdr_.index_field_bytes == 4 || hdr_.index_field_bytes == 8,
             "header_index", "index_field_bytes");
        need(hdr_.record_index_entries == divup(hdr_.record_pages, hdr_.index_stride),
             "header_index", "record_index_entries");
        need(hdr_.group_index_entries == divup(hdr_.group_pages, hdr_.index_stride),
             "header_index", "group_index_entries");
        const U ifb = hdr_.index_field_bytes;
        const U rec_bytes = hdr_.record_index_entries * ifb;
        const U grp_bytes = hdr_.group_index_entries * 2 * ifb;
        const U rec_off = hdr_.record_index_offset, grp_off = hdr_.group_index_offset;
        need(rec_off >= INDEX_BASE && rec_off % 8 == 0 && rec_off + rec_bytes <= HEADER_BYTES,
             "header_index", "record_index_extent");
        need(grp_off >= INDEX_BASE && grp_off % 8 == 0 && grp_off + grp_bytes <= HEADER_BYTES,
             "header_index", "group_index_extent");
        need(rec_off + rec_bytes <= grp_off || grp_off + grp_bytes <= rec_off,
             "header_index", "index_overlap");
        index_bytes_ = std::max(rec_off + rec_bytes, grp_off + grp_bytes) - INDEX_BASE;
        record_index_.assign(size_t(hdr_.record_index_entries), 0);
        // Index bytes are covered by the header checksum; decode them from the
        // already-checksummed header region copy.
        U prev = 0;
        for (U i = 0; i < hdr_.record_index_entries; ++i) {
            const U v = decode_field(header_region_.data() + rec_off + i * ifb, ifb);
            need(v >= 1 && v <= hdr_.m, "index_corrupt", "record_rank_extent");
            need(i == 0 || v > prev, "index_corrupt", "record_rank_order");
            record_index_[size_t(i)] = v;
            prev = v;
        }
        group_index_type_.assign(size_t(hdr_.group_index_entries), 0);
        group_index_off_.assign(size_t(hdr_.group_index_entries), 0);
        const U sentinel = index_sentinel(ifb);
        bool seen_sentinel = false;
        U prev_type = 0, prev_off = 0;
        for (U i = 0; i < hdr_.group_index_entries; ++i) {
            const U base = grp_off + i * 2 * ifb;
            const U t = decode_field(header_region_.data() + base, ifb);
            const U o = decode_field(header_region_.data() + base + ifb, ifb);
            if (t == sentinel) {
                need(o == sentinel, "index_corrupt", "group_sentinel_offset");
                seen_sentinel = true;
                group_index_type_[size_t(i)] = sentinel;
                group_index_off_[size_t(i)] = sentinel;
                continue;
            }
            need(!seen_sentinel, "index_corrupt", "group_sentinel_order");
            need(t < hdr_.k, "index_corrupt", "group_type_extent");
            need(o < hdr_.group_payload_bytes, "index_corrupt", "group_offset_extent");
            need(i == 0 || t >= prev_type, "index_corrupt", "group_type_order");
            need(i == 0 || o >= prev_off, "index_corrupt", "group_offset_order");
            if (i == 0) need(o == 0, "index_corrupt", "group_first_offset");
            group_index_type_[size_t(i)] = t;
            group_index_off_[size_t(i)] = o;
            prev_type = t; prev_off = o;
        }
        has_index_ = true;
    }

    void load_page_into(size_t slot, U index, U expected_kind) {
        uint8_t* dst = cache_storage_.data() + slot * PAGE_BYTES;
        pread_exact(fd_, dst, PAGE_BYTES, HEADER_BYTES + index * PAGE_BYTES, "page_read");
        PageHeader ph{};
        std::memcpy(&ph, dst, sizeof(PageHeader));
        need(std::memcmp(ph.magic, PAGE_MAGIC, 8) == 0, "page_magic");
        need(ph.index == index, "page_index");
        need(ph.payload_bytes <= PAGE_PAYLOAD, "page_payload_extent");
        need(ph.kind == expected_kind, "page_kind");
        {
            PageHeader c = ph;
            c.checksum = 0;
            const U x = fnv1a(&c, sizeof(PageHeader));
            const U y = fnv1a(dst + PAGE_HEADER_BYTES, PAGE_PAYLOAD, x);
            need(y == ph.checksum, "page_checksum");
        }
        ++page_loads_;
        page_bytes_ += PAGE_BYTES;
    }

    const uint8_t* page(U index, U expected_kind) {
        need(index < hdr_.record_pages + hdr_.group_pages, "page_extent");
        if (use_lru_map_) {
            auto it = lru_it_.find(index);
            if (it != lru_it_.end()) {
                const size_t slot = *it->second;
                lru_.splice(lru_.begin(), lru_, it->second);
                return cache_storage_.data() + slot * PAGE_BYTES;
            }
            size_t slot = 0;
            if (lru_.size() < cache_slots_.size()) {
                slot = lru_.size();
            } else {
                slot = lru_.back();
                lru_it_.erase(cache_slots_[slot].index);
                lru_.pop_back();
            }
            load_page_into(slot, index, expected_kind);
            cache_slots_[slot].valid = true;
            cache_slots_[slot].index = index;
            cache_slots_[slot].clock = ++clock_;
            lru_.push_front(slot);
            lru_it_[index] = lru_.begin();
            return cache_storage_.data() + slot * PAGE_BYTES;
        }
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
        load_page_into(slot, index, expected_kind);
        cache_slots_[slot].valid = true;
        cache_slots_[slot].index = index;
        cache_slots_[slot].clock = ++clock_;
        return cache_storage_.data() + slot * PAGE_BYTES;
    }

    Record decode_record(const uint8_t* p) const {
        const U fb = hdr_.field_bytes;
        Record r;
        r.rank = decode_field(p + 0 * fb, fb);
        r.ordinal = decode_field(p + 1 * fb, fb);
        r.position = decode_field(p + 2 * fb, fb);
        r.successor = decode_field(p + 3 * fb, fb);
        r.type_id = decode_field(p + 4 * fb, fb);
        r.plcp = decode_field(p + 5 * fb, fb);
        r.plcp_valid = (r.plcp != plcp_sentinel(fb));
        if (!r.plcp_valid) r.plcp = 0;
        return r;
    }

    template <class F>
    void for_each_record(F&& fn) {
        const U fb = hdr_.field_bytes, rb = hdr_.record_bytes;
        U idx = 0, prev_rank = 0;
        for (U p = 0; p < hdr_.record_pages; ++p) {
            const uint8_t* pg = page(p, PAGE_KIND_RECORD);
            const PageHeader ph = page_header(pg);
            const U base = p * records_per_page_;
            const U cnt = std::min<U>(records_per_page_, hdr_.records - base);
            need(ph.payload_bytes == cnt * rb, "page_payload_bytes");
            for (U i = 0; i < cnt; ++i) {
                const Record r = decode_record(pg + PAGE_HEADER_BYTES + i * rb);
                need(r.rank >= 1 && r.rank <= hdr_.m, "record_rank_extent");
                need(idx == 0 || r.rank > prev_rank, "record_order");
                need(r.type_id < hdr_.k, "record_type_extent");
                need(r.ordinal < hdr_.m, "record_ordinal_extent");
                need(r.position < hdr_.n || (hdr_.n == 0), "record_position_extent");
                need(r.successor <= hdr_.m, "record_successor_extent");
                prev_rank = r.rank;
                fn(r, idx);
                ++idx;
            }
        }
        need(idx == hdr_.records, "record_count");
    }

    // Sparse record lookup: read only record pages whose sampled first ranks
    // bracket the requested sorted ranks.  Falls back to the full streaming
    // scan for legacy caches without an index.  Every decoded record is
    // validated exactly as in for_each_record.
    void lookup_records(const std::vector<U>& sorted_ranks,
                        std::vector<Record>& out, std::vector<char>& found) {
        const size_t n = sorted_ranks.size();
        out.assign(n, Record{});
        found.assign(n, 0);
        if (!n) return;
        if (!has_index_) {
            size_t ri = 0;
            for_each_record([&](const Record& r, U) {
                while (ri < n && sorted_ranks[ri] < r.rank) ++ri;
                if (ri < n && sorted_ranks[ri] == r.rank) {
                    out[ri] = r; found[ri] = 1; ++ri;
                }
            });
            return;
        }
        const U fb = hdr_.field_bytes, rb = hdr_.record_bytes;
        size_t ri = 0;
        while (ri < n && sorted_ranks[ri] < record_index_.front()) ++ri;
        while (ri < n) {
            const U r = sorted_ranks[ri];
            if (r > hdr_.m) { ++ri; continue; }
            const auto it = std::upper_bound(record_index_.begin(), record_index_.end(), r);
            need(it != record_index_.begin(), "index_corrupt", "record_lookup_rank");
            const size_t b = size_t(it - record_index_.begin() - 1);
            const U page_begin = U(b) * hdr_.index_stride;
            const U page_end = std::min<U>(hdr_.record_pages,
                                           page_begin + hdr_.index_stride);
            const U block_limit = (b + 1 < record_index_.size())
                ? record_index_[b + 1] : (hdr_.m + 1);
            for (U p = page_begin; p < page_end; ++p) {
                if (ri >= n || sorted_ranks[ri] >= block_limit) break;
                const uint8_t* pg = page(p, PAGE_KIND_RECORD);
                const PageHeader ph = page_header(pg);
                const U base = p * records_per_page_;
                const U cnt = std::min<U>(records_per_page_, hdr_.records - base);
                need(ph.payload_bytes == cnt * rb, "page_payload_bytes");
                U prev_rank = 0;
                for (U i = 0; i < cnt; ++i) {
                    const Record rec = decode_record(pg + PAGE_HEADER_BYTES + i * rb);
                    need(rec.rank >= 1 && rec.rank <= hdr_.m, "record_rank_extent");
                    need(i == 0 || rec.rank > prev_rank, "record_order");
                    need(rec.type_id < hdr_.k, "record_type_extent");
                    need(rec.ordinal < hdr_.m, "record_ordinal_extent");
                    need(rec.position < hdr_.n || (hdr_.n == 0), "record_position_extent");
                    need(rec.successor <= hdr_.m, "record_successor_extent");
                    prev_rank = rec.rank;
                    while (ri < n && sorted_ranks[ri] < rec.rank) ++ri;
                    if (ri < n && sorted_ranks[ri] == rec.rank) {
                        out[ri] = rec; found[ri] = 1; ++ri;
                    }
                }
            }
            while (ri < n && sorted_ranks[ri] < block_limit) ++ri;
        }
    }

    // Sequential byte cursor over group payload pages; used to decode
    // variable-length group RMQ entries across page boundaries.
    struct GroupCursor {
        Reader* r = nullptr;
        U page_i = 0, off = 0, plen = 0;
        const uint8_t* pg = nullptr;
        bool next_page() {
            if (page_i >= r->hdr_.group_pages) return false;
            pg = r->page(r->hdr_.record_pages + page_i, PAGE_KIND_GROUP);
            const PageHeader ph = Reader::page_header(pg);
            const U base = page_i * PAGE_PAYLOAD;
            const U want = std::min<U>(PAGE_PAYLOAD, r->hdr_.group_payload_bytes - base);
            need(ph.payload_bytes == want, "page_payload_bytes");
            plen = ph.payload_bytes;
            off = 0;
            ++page_i;
            return plen > 0;
        }
        bool read(void* out, U n) {
            uint8_t* o = static_cast<uint8_t*>(out);
            U at = 0;
            while (at < n) {
                if (!pg || off >= plen) {
                    if (!next_page()) return false;
                }
                const U take = std::min<U>(n - at, plen - off);
                std::memcpy(o + at, pg + PAGE_HEADER_BYTES + off, size_t(take));
                off += take;
                at += take;
            }
            return true;
        }
        U read_field() {
            uint8_t b[8] = {0};
            need(read(b, r->hdr_.field_bytes), "group_stream_extent");
            return decode_field(b, r->hdr_.field_bytes);
        }
        bool at_end() {
            if (page_i < r->hdr_.group_pages) return false;
            while (pg && off < plen) return false;
            if (!pg) {
                // No page consumed yet; group_pages may be zero.
                return r->hdr_.group_pages == 0;
            }
            return page_i == r->hdr_.group_pages;
        }
    };

    template <class F>
    void for_each_group(F&& fn) {
        const U fb = hdr_.field_bytes;
        GroupCursor cur;
        cur.r = this;
        U count = 0, prev_type = 0, prev_head = 0, rmq_values = 0;
        for (U gi = 0; gi < hdr_.groups; ++gi) {
            Group g;
            g.type_id = cur.read_field();
            g.head = cur.read_field();
            g.freq = cur.read_field();
            g.base = cur.read_field();
            need(g.type_id < hdr_.k, "group_type_extent");
            need(g.freq > 0 && g.head >= 1 && g.head + g.freq - 1 <= hdr_.m, "group_rank_extent");
            need(g.base == next_pow2(g.freq), "group_base");
            need(count == 0 || g.type_id > prev_type, "group_order");
            need(count == 0 || g.head > prev_head, "group_head_order");
            need(g.base <= hdr_.group_payload_bytes / (2 * fb), "group_tree_extent");
            g.tree.assign(size_t(2 * g.base), 0);
            for (U j = 0; j < 2 * g.base; ++j) {
                uint8_t b[8] = {0};
                need(cur.read(b, fb), "group_tree_extent");
                g.tree[size_t(j)] = decode_field(b, fb);
            }
            need(valid_tree(g, hdr_.n, fb), "group_rmq_corrupt");
            prev_type = g.type_id;
            prev_head = g.head;
            rmq_values += 2 * g.base;
            fn(g, gi);
            ++count;
        }
        need(count == hdr_.groups, "group_count");
        need(cur.at_end(), "group_stream_extent", "trailing payload");
        (void)rmq_values;
    }

    // Sparse group lookup by ascending type id through the header page index.
    // Only blocks whose sampled type range intersects the requested types are
    // decoded; each decoded group is validated exactly like for_each_group.
    struct PayloadCursor {
        Reader* r = nullptr;
        U off = 0;
        void read(void* out, U n) {
            uint8_t* o = static_cast<uint8_t*>(out);
            U at = 0;
            while (at < n) {
                const U abs = off + at;
                const U pg_i = abs / PAGE_PAYLOAD;
                const U in = abs % PAGE_PAYLOAD;
                need(pg_i < r->hdr_.group_pages, "group_stream_extent");
                const uint8_t* pg = r->page(r->hdr_.record_pages + pg_i, PAGE_KIND_GROUP);
                const PageHeader ph = Reader::page_header(pg);
                const U base = pg_i * PAGE_PAYLOAD;
                const U want = std::min<U>(PAGE_PAYLOAD, r->hdr_.group_payload_bytes - base);
                need(ph.payload_bytes == want, "page_payload_bytes");
                const U take = std::min<U>(n - at, want - in);
                need(take > 0, "group_stream_extent");
                std::memcpy(o + at, pg + PAGE_HEADER_BYTES + in, size_t(take));
                at += take;
            }
            off += n;
        }
        U read_field() {
            const U fb = r->hdr_.field_bytes;
            uint8_t b[8] = {0};
            read(b, fb);
            return decode_field(b, fb);
        }
    };

    template <class F>
    void for_each_group_for_types(const std::vector<U>& sorted_types, F&& fn) {
        if (sorted_types.empty()) return;
        if (!has_index_) {
            size_t ti = 0;
            for_each_group([&](const Group& g, U) {
                while (ti < sorted_types.size() && sorted_types[ti] < g.type_id) ++ti;
                if (ti < sorted_types.size() && sorted_types[ti] == g.type_id) {
                    fn(g); ++ti;
                }
            });
            return;
        }
        const U ifb = hdr_.index_field_bytes, fb = hdr_.field_bytes;
        const U sentinel = index_sentinel(ifb);
        size_t ti = 0;
        for (size_t b = 0; b < group_index_type_.size() && ti < sorted_types.size(); ++b) {
            const U tb = group_index_type_[b];
            if (tb == sentinel) break;
            const bool have_next = (b + 1 < group_index_type_.size() &&
                                    group_index_type_[b + 1] != sentinel);
            const U tnext = have_next ? group_index_type_[b + 1] : hdr_.k;
            while (ti < sorted_types.size() && sorted_types[ti] < tb) ++ti;
            if (ti >= sorted_types.size()) break;
            if (sorted_types[ti] >= tnext) continue;
            const U ostart = group_index_off_[b];
            const U onext = have_next ? group_index_off_[b + 1] : hdr_.group_payload_bytes;
            if (!(ostart < onext)) continue;
            PayloadCursor cur;
            cur.r = this; cur.off = ostart;
            U prev_type = 0, prev_head = 0;
            bool first = true;
            while (cur.off < onext) {
                Group g;
                g.type_id = cur.read_field();
                g.head = cur.read_field();
                g.freq = cur.read_field();
                g.base = cur.read_field();
                need(g.type_id < hdr_.k, "group_type_extent");
                need(g.freq > 0 && g.head >= 1 && g.head + g.freq - 1 <= hdr_.m,
                     "group_rank_extent");
                need(g.base == next_pow2(g.freq), "group_base");
                if (first) {
                    need(g.type_id == tb, "index_corrupt", "group_first_type");
                } else {
                    need(g.type_id > prev_type, "group_order");
                    need(g.head > prev_head, "group_head_order");
                }
                need(g.base <= hdr_.group_payload_bytes / (2 * fb), "group_tree_extent");
                g.tree.assign(size_t(2 * g.base), 0);
                for (U j = 0; j < 2 * g.base; ++j) g.tree[size_t(j)] = cur.read_field();
                need(valid_tree(g, hdr_.n, fb), "group_rmq_corrupt");
                prev_type = g.type_id; prev_head = g.head; first = false;
                while (ti < sorted_types.size() && sorted_types[ti] < g.type_id) ++ti;
                if (ti < sorted_types.size() && sorted_types[ti] == g.type_id) {
                    fn(g); ++ti;
                }
                if (ti >= sorted_types.size() || sorted_types[ti] >= tnext) break;
            }
        }
    }

    // Full verification: digest over all data pages plus structural checks.
    void verify_all() {
        U dg = 1469598103934665603ull;
        const U total_pages = hdr_.record_pages + hdr_.group_pages;
        for (U i = 0; i < total_pages; ++i) {
            const U kind = i < hdr_.record_pages ? PAGE_KIND_RECORD : PAGE_KIND_GROUP;
            const uint8_t* pg = page(i, kind);
            dg = fnv1a(pg, PAGE_BYTES, dg);
        }
        need(dg == hdr_.digest, "digest_mismatch");
        for_each_record([](const Record&, U) {});
        for_each_group([](const Group&, U) {});
    }

private:
    struct CacheSlot { bool valid = false; U index = ~U(0), clock = 0; };
    Config cfg_;
    int fd_ = -1;
    U file_bytes_ = 0;
    CacheHeader hdr_{};
    std::vector<uint8_t> header_region_;
    std::vector<CacheSlot> cache_slots_;
    std::vector<uint8_t> cache_storage_;
    U clock_ = 0;
    U records_per_page_ = 0;
    U page_loads_ = 0, page_bytes_ = 0;
    bool has_index_ = false;
    U index_bytes_ = 0;
    std::vector<U> record_index_;
    std::vector<U> group_index_type_, group_index_off_;
    bool use_lru_map_ = false;
    std::list<size_t> lru_;
    std::unordered_map<U, std::list<size_t>::iterator> lru_it_;
};

// ---- deterministic builder -------------------------------------------------

class Builder {
public:
    Builder(const Config& cfg, const std::string& out_path)
        : cfg_(cfg), out_path_(out_path) {
        validate_config(cfg_);
        fd_ = ::open(out_path_.c_str(), O_CREAT | O_RDWR | O_TRUNC | O_CLOEXEC, 0600);
        need(fd_ >= 0, "cache_create", out_path_.c_str());
        std::vector<uint8_t> zero(HEADER_BYTES, 0);
        pwrite_exact(fd_, zero.data(), zero.size(), 0, "cache_header_reserve");
        digest_ = 1469598103934665603ull;
    }
    ~Builder() {
        if (fd_ >= 0) ::close(fd_);
        if (!finished_ && fd_ >= 0 && !out_path_.empty()) ::unlink(out_path_.c_str());
    }

    BuildStats write(U n, U m, U k, U terminal_type,
                     const std::vector<Record>& records,
                     const std::vector<Group>& groups) {
        need(n > 0 && m > 0 && k > 0 && terminal_type < k, "build_geometry");
        need(!records.empty() && !groups.empty(), "build_counts");
        const U fb = field_bytes_for(n, m, k, terminal_type);
        const U rb = RECORD_FIELDS * fb;
        const U sentinel = plcp_sentinel(fb);
        const U rec_per_page = PAGE_PAYLOAD / rb;
        need(rec_per_page > 0, "build_record_page");
        const U record_pages = divup(records.size(), rec_per_page);
        // Validate records sorted/unique and per-entry extents, and precompute
        // the group section byte extent.
        U prev_rank = 0;
        for (size_t i = 0; i < records.size(); ++i) {
            const Record& r = records[i];
            need(r.rank >= 1 && r.rank <= m, "build_record_rank");
            need(i == 0 || r.rank > prev_rank, "build_record_order");
            need(r.ordinal < m, "build_record_ordinal");
            need(r.position < n, "build_record_position");
            need(r.successor <= m, "build_record_successor");
            need(r.type_id < k, "build_record_type");
            need(r.plcp <= n, "build_record_plcp");
            if (r.plcp_valid) need(r.plcp != sentinel, "build_record_plcp");
            prev_rank = r.rank;
        }
        U group_payload = 0, rmq_values = 0, prev_type = 0, prev_head = 0;
        std::vector<U> group_starts;
        group_starts.reserve(groups.size());
        for (size_t i = 0; i < groups.size(); ++i) {
            const Group& g = groups[i];
            need(g.type_id < k, "build_group_type");
            need(g.freq > 0 && g.head >= 1 && g.head + g.freq - 1 <= m, "build_group_rank");
            need(g.base == next_pow2(g.freq), "build_group_base");
            need(i == 0 || g.type_id > prev_type, "build_group_order");
            need(i == 0 || g.head > prev_head, "build_group_head_order");
            need(valid_tree(g, n, fb), "build_group_rmq");
            group_starts.push_back(group_payload);
            group_payload += (4 + 2 * g.base) * fb;
            rmq_values += 2 * g.base;
            prev_type = g.type_id;
            prev_head = g.head;
        }
        const U group_pages = divup(group_payload, PAGE_PAYLOAD);
        const U total_pages = record_pages + group_pages;
        const U file_bytes = HEADER_BYTES + total_pages * PAGE_BYTES;
        if (cfg_.max_bytes) {
            char db[96];
            std::snprintf(db, sizeof db, "file_bytes=%" PRIu64 " cap=%" PRIu64, file_bytes, cfg_.max_bytes);
            need(file_bytes <= cfg_.max_bytes, "cache_cap", db);
        }
        // ---- record pages ----
        std::vector<uint8_t> page(PAGE_BYTES, 0);
        U page_index = 0;
        for (U p = 0; p < record_pages; ++p) {
            std::fill(page.begin(), page.end(), 0);
            const U start = p * rec_per_page;
            const U cnt = std::min<U>(rec_per_page, records.size() - start);
            for (U i = 0; i < cnt; ++i) {
                const Record& r = records[size_t(start + i)];
                uint8_t* dst = page.data() + PAGE_HEADER_BYTES + i * rb;
                encode_field(dst + 0 * fb, r.rank, fb);
                encode_field(dst + 1 * fb, r.ordinal, fb);
                encode_field(dst + 2 * fb, r.position, fb);
                encode_field(dst + 3 * fb, r.successor, fb);
                encode_field(dst + 4 * fb, r.type_id, fb);
                encode_field(dst + 5 * fb, r.plcp_valid ? r.plcp : sentinel, fb);
            }
            write_page(page_index++, PAGE_KIND_RECORD, page, cnt * rb);
        }
        // ---- group pages (variable-length entry byte stream) ----
        std::vector<uint8_t> gbuf;
        gbuf.reserve(size_t(group_payload));
        for (const Group& g : groups) {
            uint8_t b[8] = {0};
            auto put = [&](U v) {
                encode_field(b, v, fb);
                gbuf.insert(gbuf.end(), b, b + fb);
            };
            put(g.type_id);
            put(g.head);
            put(g.freq);
            put(g.base);
            for (U v : g.tree) put(v);
        }
        need(gbuf.size() == group_payload, "build_group_payload");
        for (U p = 0; p < group_pages; ++p) {
            std::fill(page.begin(), page.end(), 0);
            const U off = p * PAGE_PAYLOAD;
            const U used = std::min<U>(PAGE_PAYLOAD, group_payload - off);
            std::memcpy(page.data() + PAGE_HEADER_BYTES, gbuf.data() + off, size_t(used));
            write_page(page_index++, PAGE_KIND_GROUP, page, used);
        }
        need(page_index == total_pages, "build_page_total");
        // ---- sparse page index (in the header region) ----
        const U ifb = (m < 0xffffffffull && k < 0xffffffffull &&
                       group_payload < 0xffffffffull) ? 4 : 8;
        const U isent = index_sentinel(ifb);
        U stride = 1, rec_entries = 0, grp_entries = 0;
        U rec_bytes = 0, grp_off = 0, grp_bytes = 0, index_bytes = 0;
        for (;;) {
            rec_entries = divup(record_pages, stride);
            grp_entries = divup(group_pages, stride);
            rec_bytes = rec_entries * ifb;
            grp_off = ((INDEX_BASE + rec_bytes) + 7) / 8 * 8;
            grp_bytes = grp_entries * 2 * ifb;
            index_bytes = (grp_off - INDEX_BASE) + grp_bytes;
            if (index_bytes <= INDEX_AVAIL) break;
            need(stride < (U(1) << 30), "index_extent");
            stride <<= 1;
        }
        // ---- header ----
        CacheHeader h{};
        std::memcpy(h.magic, CACHE_MAGIC, 8);
        h.version = CACHE_VERSION;
        h.page_bytes = PAGE_BYTES;
        h.header_bytes = HEADER_BYTES;
        h.field_bytes = fb;
        h.record_bytes = rb;
        h.records = records.size();
        h.record_pages = record_pages;
        h.groups = groups.size();
        h.group_payload_bytes = group_payload;
        h.group_pages = group_pages;
        h.n = n; h.m = m; h.k = k; h.terminal_type = terminal_type;
        h.digest = digest_;
        h.checksum = 0;
        h.index_stride = stride;
        h.record_index_entries = rec_entries;
        h.group_index_entries = grp_entries;
        h.record_index_offset = INDEX_BASE;
        h.group_index_offset = grp_off;
        h.index_field_bytes = ifb;
        std::vector<uint8_t> hregion(HEADER_BYTES, 0);
        std::memcpy(hregion.data(), &h, sizeof(CacheHeader));
        for (U b = 0; b < rec_entries; ++b) {
            const U page0 = b * stride;
            const U ri = page0 * rec_per_page;
            need(ri < records.size(), "build_record_index");
            encode_field(hregion.data() + INDEX_BASE + b * ifb, records[size_t(ri)].rank, ifb);
        }
        size_t gi = 0;
        const U block_bytes = stride * PAGE_PAYLOAD;
        for (U b = 0; b < grp_entries; ++b) {
            const U block_start = b * block_bytes;
            while (gi < groups.size() && group_starts[gi] < block_start) ++gi;
            uint8_t* dst = hregion.data() + grp_off + b * 2 * ifb;
            if (gi < groups.size()) {
                encode_field(dst, groups[gi].type_id, ifb);
                encode_field(dst + ifb, group_starts[gi], ifb);
            } else {
                encode_field(dst, isent, ifb);
                encode_field(dst + ifb, isent, ifb);
            }
        }
        {
            CacheHeader c = h;
            c.checksum = 0;
            std::memcpy(hregion.data(), &c, sizeof(CacheHeader));
            const U checksum = fnv1a(hregion.data(), HEADER_BYTES);
            c.checksum = checksum;
            std::memcpy(hregion.data(), &c, sizeof(CacheHeader));
            h.checksum = checksum;
        }
        pwrite_exact(fd_, hregion.data(), HEADER_BYTES, 0, "cache_header_write");
        struct stat st {};
        need(::fstat(fd_, &st) == 0 && U(st.st_size) == file_bytes, "cache_final_extent");
        ::close(fd_);
        fd_ = -1;
        finished_ = true;
        BuildStats s;
        s.file_bytes = file_bytes;
        s.field_bytes = fb;
        s.record_bytes = rb;
        s.records = records.size();
        s.record_pages = record_pages;
        s.groups = groups.size();
        s.group_payload_bytes = group_payload;
        s.group_pages = group_pages;
        s.rmq_values = rmq_values;
        s.digest = digest_;
        s.n = n; s.m = m; s.k = k; s.terminal_type = terminal_type;
        s.index_stride = stride;
        s.index_field_bytes = ifb;
        s.record_index_entries = rec_entries;
        s.group_index_entries = grp_entries;
        s.index_bytes = index_bytes;
        return s;
    }

private:
    void write_page(U index, U kind, const std::vector<uint8_t>& page, U used) {
        need(used <= PAGE_PAYLOAD, "page_payload_overflow");
        std::vector<uint8_t> out(PAGE_BYTES, 0);
        PageHeader ph{};
        std::memcpy(ph.magic, PAGE_MAGIC, 8);
        ph.kind = kind;
        ph.index = index;
        ph.payload_bytes = used;
        ph.checksum = 0;
        std::memcpy(out.data(), &ph, sizeof(PageHeader));
        std::memcpy(out.data() + PAGE_HEADER_BYTES, page.data() + PAGE_HEADER_BYTES, size_t(used));
        {
            PageHeader c = ph;
            c.checksum = 0;
            const U x = fnv1a(&c, sizeof(PageHeader));
            const U y = fnv1a(out.data() + PAGE_HEADER_BYTES, PAGE_PAYLOAD, x);
            ph.checksum = y;
            std::memcpy(out.data(), &ph, sizeof(PageHeader));
        }
        pwrite_exact(fd_, out.data(), PAGE_BYTES, HEADER_BYTES + index * PAGE_BYTES, "page_write");
        digest_ = fnv1a(out.data(), PAGE_BYTES, digest_);
    }

    Config cfg_;
    std::string out_path_;
    int fd_ = -1;
    bool finished_ = false;
    U digest_ = 0;
};

inline BuildStats build(const std::string& path, U n, U m, U k, U terminal_type,
                        const std::vector<Record>& records, const std::vector<Group>& groups,
                        const Config& cfg) {
    Builder b(cfg, path);
    return b.write(n, m, k, terminal_type, records, groups);
}

// W52 private prototype: compact bounded-workspace metadata over the existing
// XSRKMC01 cache.  Every record and group page is decoded and validated once
// through the open Reader (page checksums, record fields/order, group trees).
// Superband views over a dense full-partition union cache then reference these
// compact arrays instead of materialising per-band RankRec/GroupRmq vectors, so
// the shared store is bounded by the cache file's field width (4 bytes per
// field where geometry permits) and decoded once per process rather than per
// band.  This is an internal reduction of the private W39 cache path, not a
// new builder gate: sparse/partial caches keep the streaming Reader path.
class SharedStore {
public:
    struct Stats {
        U file_bytes = 0, records = 0, groups = 0, rmq_values = 0;
        U record_bytes = 0, group_bytes = 0, group_tree_bytes = 0;
        U store_bytes = 0, load_page_loads = 0, load_page_bytes = 0;
    };
    explicit SharedStore(Reader& r) {
        file_bytes_ = r.file_bytes();
        hdr_ = r.header();
        const U fb = hdr_.field_bytes;
        need(hdr_.records == hdr_.m, "shared_store_sparse_records",
             "full-partition shared store requires dense ranks 1..m");
        const U pl0 = r.page_loads(), pb0 = r.page_bytes_read();
        records_.reserve(size_t(hdr_.records * hdr_.record_bytes));
        group_meta_.reserve(size_t(hdr_.groups * 5 * fb));
        need(hdr_.group_payload_bytes >= hdr_.groups * 4 * fb, "group_payload_extent");
        group_trees_.reserve(size_t(hdr_.group_payload_bytes - hdr_.groups * 4 * fb));
        U idx = 0;
        r.for_each_record([&](const Record& rec, U) {
            need(rec.rank == idx + 1, "shared_store_dense_order");
            if (rec.plcp_valid) need(rec.plcp <= hdr_.n, "record_plcp_extent");
            uint8_t b[RECORD_FIELDS * 8];
            encode_field(b + 0 * fb, rec.rank, fb);
            encode_field(b + 1 * fb, rec.ordinal, fb);
            encode_field(b + 2 * fb, rec.position, fb);
            encode_field(b + 3 * fb, rec.successor, fb);
            encode_field(b + 4 * fb, rec.type_id, fb);
            encode_field(b + 5 * fb, rec.plcp_valid ? rec.plcp : plcp_sentinel(fb), fb);
            records_.insert(records_.end(), b, b + hdr_.record_bytes);
            ++idx;
        });
        need(idx == hdr_.records, "record_count");
        U tree_fields = 0;
        r.for_each_group([&](const Group& g, U) {
            U meta[5] = {g.type_id, g.head, g.freq, g.base, tree_fields};
            for (unsigned j = 0; j < 5; ++j) {
                uint8_t b[8] = {0};
                encode_field(b, meta[j], fb);
                group_meta_.insert(group_meta_.end(), b, b + fb);
            }
            for (U v : g.tree) {
                uint8_t b[8] = {0};
                encode_field(b, v, fb);
                group_trees_.insert(group_trees_.end(), b, b + fb);
            }
            tree_fields += U(g.tree.size());
        });
        load_page_loads_ = r.page_loads() - pl0;
        load_page_bytes_ = r.page_bytes_read() - pb0;
        need(group_meta_.size() == size_t(hdr_.groups * 5 * fb), "shared_store_group_meta");
        need(group_trees_.size() / fb == tree_fields, "shared_store_group_tree");
    }

    const CacheHeader& header() const { return hdr_; }
    U file_bytes() const { return file_bytes_; }
    U records() const { return hdr_.records; }
    U groups() const { return hdr_.groups; }
    U field_bytes() const { return hdr_.field_bytes; }
    U bytes() const {
        return static_cast<U>(records_.capacity()) + static_cast<U>(group_meta_.capacity()) +
               static_cast<U>(group_trees_.capacity());
    }
    Stats stats() const {
        Stats s;
        s.file_bytes = file_bytes_;
        s.records = hdr_.records;
        s.groups = hdr_.groups;
        s.record_bytes = hdr_.record_bytes;
        s.group_bytes = group_meta_.size();
        s.group_tree_bytes = group_trees_.size();
        s.rmq_values = group_trees_.size() / hdr_.field_bytes;
        s.store_bytes = bytes();
        s.load_page_loads = load_page_loads_;
        s.load_page_bytes = load_page_bytes_;
        return s;
    }

    void require_geometry(U n, U m, U k, U terminal_type) const {
        if (hdr_.n != n || hdr_.m != m || hdr_.k != k ||
            hdr_.terminal_type != terminal_type)
            refuse("geometry", "shared rank store geometry differs from superband geometry");
    }

    // Dense rank record decode: rank r is record index r-1 (validated at load).
    Record record(U rank) const {
        need(rank >= 1 && rank <= hdr_.m, "shared_store_rank_extent");
        const U fb = hdr_.field_bytes;
        const uint8_t* p = records_.data() + size_t(rank - 1) * hdr_.record_bytes;
        Record r;
        r.rank = decode_field(p + 0 * fb, fb);
        r.ordinal = decode_field(p + 1 * fb, fb);
        r.position = decode_field(p + 2 * fb, fb);
        r.successor = decode_field(p + 3 * fb, fb);
        r.type_id = decode_field(p + 4 * fb, fb);
        r.plcp = decode_field(p + 5 * fb, fb);
        r.plcp_valid = (r.plcp != plcp_sentinel(fb));
        if (!r.plcp_valid) r.plcp = 0;
        return r;
    }

    U group_count() const { return hdr_.groups; }
    void group_at(size_t i, U& type_id, U& head, U& freq, U& base) const {
        need(i < hdr_.groups, "shared_store_group_index");
        const U fb = hdr_.field_bytes;
        const uint8_t* p = group_meta_.data() + i * 5 * fb;
        type_id = decode_field(p + 0 * fb, fb);
        head = decode_field(p + 1 * fb, fb);
        freq = decode_field(p + 2 * fb, fb);
        base = decode_field(p + 3 * fb, fb);
    }
    U group_tree_field_offset(size_t i) const {
        need(i < hdr_.groups, "shared_store_group_index");
        const U fb = hdr_.field_bytes;
        const uint8_t* p = group_meta_.data() + i * 5 * fb;
        return decode_field(p + 4 * fb, fb);
    }
    // Segment-tree minimum over PLCP indices [lo, hi) of one selected group,
    // located by its exact (head, freq).  Returns false if the group or range is
    // absent; `out` is UINT64_MAX when the query range is empty.
    bool group_rmq(U head, U freq, U lo, U hi, U& out) const {
        size_t l = 0, r = size_t(hdr_.groups);
        while (l < r) {
            const size_t mid = l + (r - l) / 2;
            U t, h, f, b;
            group_at(mid, t, h, f, b);
            if (h < head) l = mid + 1;
            else r = mid;
        }
        if (l >= hdr_.groups) return false;
        U t, h, f, base;
        group_at(l, t, h, f, base);
        if (h != head || f != freq) return false;
        need(base == next_pow2(freq), "group_base");
        if (lo < 1 || hi > freq || lo > hi) return false;
        const U tree_off = group_tree_field_offset(l);
        const U tree_fields = group_trees_.size() / hdr_.field_bytes;
        if (tree_off + 2 * base > tree_fields) return false;
        const U fb = hdr_.field_bytes;
        const uint8_t* tp = group_trees_.data() + size_t(tree_off) * fb;
        U ans = UINT64_MAX;
        for (lo += base, hi += base; lo < hi; lo >>= 1, hi >>= 1) {
            if (lo & 1) ans = std::min(ans, decode_field(tp + size_t(lo++) * fb, fb));
            if (hi & 1) ans = std::min(ans, decode_field(tp + size_t(--hi) * fb, fb));
        }
        out = ans;
        return true;
    }

private:
    CacheHeader hdr_{};
    U file_bytes_ = 0;
    U load_page_loads_ = 0, load_page_bytes_ = 0;
    std::vector<uint8_t> records_;
    std::vector<uint8_t> group_meta_;
    std::vector<uint8_t> group_trees_;
};

} // namespace rankcache
