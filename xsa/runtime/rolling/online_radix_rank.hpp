#pragma once
// Private W59 online radix-bin/superband key and occurrence-rank metadata
// prototype.
//
// The prototype consumes only sequential streams:
//   * a sequential PFP/type stream in lexical type-id order (vocab payload +
//     phrases.ref p, width, freq), from which it accumulates an exact
//     first/second-byte radix census, plans complete-byte-key superbands and
//     emits exact XSBANDS2 selection files without a global descriptor table;
//   * a sequential text-order PFP occurrence stream (type_id, rank, position)
//     plus read-only raw LCE, from which it builds the exact W35/W52
//     occurrence-rank closure (records, PLCP, per-group RMQ) without
//     materialising parse/inverse columns or a global View/postings table.
//
// A descriptor shape is one owned (type_id, off); its finite byte key is the
// vocab payload suffix at off (owned width plus the 8-byte overlap, or finite
// to the type end for the unique terminal type); its row weight is
// freq[type_id] and its rank group is head..head+freq from the frequency
// prefix sum.  Radix bins/superbands are intervals of complete byte keys
// (never numeric vocab ids); equal complete byte keys are closed.
//
// Default builds do not compile or include this header.
#ifndef PFP_ONLINE_RADIX_RANK
#error "online_radix_rank.hpp is private to the gated PFP_ONLINE_RADIX_RANK prototype"
#endif
#ifndef PFP_RANK_METADATA_CACHE
#error "online_radix_rank.hpp reuses the gated W35 occurrence rank cache types"
#endif

#include "occurrence_rank_cache.hpp"

#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <limits>
#include <memory>
#include <queue>
#include <stdexcept>
#include <string>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>
#include <utility>
#include <vector>

namespace online59 {

using U = uint64_t;
using Big = unsigned __int128;

[[noreturn]] inline void refuse(const char* kind, const char* detail = "") {
    std::fprintf(stderr, "PFP_ONLINE_RADIX_RANK_REFUSED kind=%s %s\n", kind, detail);
    throw std::runtime_error(std::string("online radix/rank refused: ") + kind);
}
inline void need(bool ok, const char* kind, const char* detail = "") {
    if (!ok) refuse(kind, detail);
}
inline void need(bool ok, const char* kind, const std::string& detail) {
    if (!ok) refuse(kind, detail.c_str());
}
inline double now_s() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}
inline U divup(U a, U b) { return b ? a / b + (a % b ? 1 : 0) : 0; }

inline int key_cmp(const uint8_t* a, U alen, const uint8_t* b, U blen) {
    const U common = std::min(alen, blen);
    int c = common ? std::memcmp(a, b, size_t(common)) : 0;
    if (c) return c < 0 ? -1 : 1;
    return alen < blen ? -1 : (alen > blen ? 1 : 0);
}
// W28/W33 complete-shape order: bytes first, then the terminal flag for equal
// byte strings.  Interval predicates use key_cmp on bytes only, so equal
// complete byte keys can never split across a strict bound.
inline int shape_cmp_full(const uint8_t* ap, U al, bool at,
                          const uint8_t* bp, U bl, bool bt) {
    const int c = key_cmp(ap, al, bp, bl);
    if (c) return c;
    if (at != bt) return at ? 1 : -1;
    return 0;
}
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

// ---- sequential fixed-buffer reader ---------------------------------------

class SeqReader {
public:
    SeqReader() = default;
    SeqReader(const SeqReader&) = delete;
    ~SeqReader() { if (fd_ >= 0) ::close(fd_); }
    void begin(int fd, U start, U end, size_t cap = 64 * 1024) {
        fd_ = fd;
        buf_.resize(cap);
        pos_ = start;
        end_ = end;
        bpos_ = blen_ = 0;
    }
    U remaining() const { return (end_ - pos_) + (blen_ - bpos_); }
    void read(void* dst, size_t n, const char* what) {
        uint8_t* b = static_cast<uint8_t*>(dst);
        size_t at = 0;
        while (at < n) {
            if (bpos_ == blen_) fill(what);
            const size_t take = std::min(n - at, blen_ - bpos_);
            std::memcpy(b + at, buf_.data() + bpos_, take);
            bpos_ += take;
            at += take;
        }
    }
private:
    void fill(const char* what) {
        need(pos_ < end_, "stream_extent", what);
        const U want = std::min<U>(U(buf_.size()), end_ - pos_);
        size_t got = 0;
        while (got < want) {
            ssize_t z = ::pread(fd_, buf_.data() + got, size_t(want - got), off_t(pos_ + got));
            if (z < 0 && errno == EINTR) continue;
            need(z > 0, "stream_read", what);
            got += size_t(z);
        }
        pos_ += want;
        bpos_ = 0;
        blen_ = got;
    }
    int fd_ = -1;
    U pos_ = 0, end_ = 0;
    std::vector<uint8_t> buf_;
    size_t bpos_ = 0, blen_ = 0;
};

inline void read_all_fd(int fd, void* p, size_t n, const char* what) {
    uint8_t* b = static_cast<uint8_t*>(p);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::read(fd, b + at, n - at);
        if (z < 0 && errno == EINTR) continue;
        need(z > 0, "read_fd", what);
        at += size_t(z);
    }
}
inline void write_all_fd(int fd, const void* p, size_t n, const char* what) {
    const uint8_t* b = static_cast<const uint8_t*>(p);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::write(fd, b + at, n - at);
        if (z < 0 && errno == EINTR) continue;
        need(z > 0, "write_fd", what);
        at += size_t(z);
    }
}
inline void pread_exact(int fd, void* buf, size_t n, U off, const char* what) {
    uint8_t* p = static_cast<uint8_t*>(buf);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::pread(fd, p + at, n - at, off_t(off + at));
        if (z < 0 && errno == EINTR) continue;
        need(z > 0, "pread_exact", what);
        at += size_t(z);
    }
}

// ---- sequential PFP/type stream (vocab + phrases.ref only) ----------------

struct TypeRecord59 {
    U id = 0, p = 0, width = 0, freq = 0, head = 0;
    U payload_off = 0, payload_len = 0;
    const uint8_t* payload = nullptr;
};

class TypeStream {
public:
    TypeStream() = default;
    TypeStream(const TypeStream&) = delete;
    ~TypeStream() { close_all(); }
    void open(const std::string& cols, U n) {
        close_all();
        n_ = n;
        vfd_ = ::open((cols + "/vocab").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(vfd_ >= 0, "columns_vocab_hostile", "open failed");
        rfd_ = ::open((cols + "/phrases.ref").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(rfd_ >= 0, "columns_refs_hostile", "open failed");
        struct stat vs {}, rs {};
        need(::fstat(vfd_, &vs) == 0 && S_ISREG(vs.st_mode), "columns_vocab_stat");
        need(::fstat(rfd_, &rs) == 0 && S_ISREG(rs.st_mode), "columns_refs_stat");
        vocab_bytes_ = U(vs.st_size);
        refs_bytes_ = U(rs.st_size);
        need(refs_bytes_ > 0 && refs_bytes_ % 24 == 0, "columns_refs_geometry");
        k_ = refs_bytes_ / 24;
        need(k_ > 0, "columns_k");
        need(vocab_bytes_ >= 8 * (k_ + 1), "columns_vocab_geometry");
        U vox0 = 0, voxk = 0;
        pread_exact(vfd_, &vox0, 8, 0, "columns_vox0");
        pread_exact(vfd_, &voxk, 8, 8 * k_, "columns_voxk");
        need(vox0 == 8 * (k_ + 1), "columns_vox_header");
        need(voxk == vocab_bytes_, "columns_vocab_extent");
        refs_r_.begin(rfd_, 0, refs_bytes_);
        vox_r_.begin(vfd_, 0, 8 * (k_ + 1));
        pay_r_.begin(vfd_, vox0, voxk);
        vox_cur_ = 0;
        vox_next_ = 0;
        vox_r_.read(&vox_cur_, 8, "columns_vox_stream");
        vox_r_.read(&vox_next_, 8, "columns_vox_stream");
        payload_pos_ = vox0;
        payload_got_ = 0;
        slot_ = 0;
        t_ = 0;
        bytes_read_ = 0;
        done_ = false;
        payload_.clear();
    }
    bool next(TypeRecord59& out) {
        if (done_) return false;
        need(t_ < k_, "type_stream_count");
        U rec[3] = {0, 0, 0};
        refs_r_.read(rec, 24, "columns_refs_stream");
        bytes_read_ += 24;
        need(vox_cur_ == payload_pos_, "columns_vocab_contiguity");
        need(vox_next_ >= vox_cur_, "columns_vocab_order");
        const U plen = vox_next_ - vox_cur_;
        payload_.resize(size_t(plen));
        if (plen) pay_r_.read(payload_.data(), size_t(plen), "columns_payload_stream");
        payload_pos_ += plen;
        payload_got_ += plen;
        bytes_read_ += 8 + plen;
        out.id = t_;
        out.p = rec[0];
        out.width = rec[1];
        out.freq = rec[2];
        out.head = slot_ + 1;
        out.payload_off = vox_cur_;
        out.payload_len = plen;
        out.payload = payload_.data();
        slot_ += rec[2];
        ++t_;
        vox_cur_ = vox_next_;
        if (t_ < k_) vox_r_.read(&vox_next_, 8, "columns_vox_stream");
        else done_ = true;
        return true;
    }
    void finish() {
        need(done_, "type_stream_unfinished");
        need(refs_r_.remaining() == 0, "columns_refs_total");
        need(payload_got_ == vocab_bytes_ - 8 * (k_ + 1), "columns_payload_total");
        need(payload_pos_ == vocab_bytes_, "columns_payload_extent");
    }
    U k() const { return k_; }
    U m() const { return slot_; }
    U bytes_read() const { return bytes_read_; }
private:
    void close_all() {
        if (vfd_ >= 0) { ::close(vfd_); vfd_ = -1; }
        if (rfd_ >= 0) { ::close(rfd_); rfd_ = -1; }
    }
    int vfd_ = -1, rfd_ = -1;
    U n_ = 0, k_ = 0, vocab_bytes_ = 0, refs_bytes_ = 0;
    SeqReader refs_r_, vox_r_, pay_r_;
    U vox_cur_ = 0, vox_next_ = 0, payload_pos_ = 0, payload_got_ = 0;
    U slot_ = 0, t_ = 0, bytes_read_ = 0;
    bool done_ = false;
    std::vector<uint8_t> payload_;
};

class MappedReadOnly {
public:
    MappedReadOnly() = default;
    MappedReadOnly(const MappedReadOnly&) = delete;
    ~MappedReadOnly() { if (ptr_ != MAP_FAILED) ::munmap(ptr_, size_); }
    void open(const std::string& path) {
        int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(fd >= 0, "raw_hostile", path.c_str());
        struct stat st {};
        need(::fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0, "raw_stat");
        size_ = U(st.st_size);
        ptr_ = ::mmap(nullptr, size_, PROT_READ, MAP_PRIVATE, fd, 0);
        ::close(fd);
        need(ptr_ != MAP_FAILED, "raw_map");
        // Sampled mapping checks and PLCP LCE touch scattered raw pages; do not
        // let fault-around read-ahead inflate process RSS with mapping pages.
        (void)::madvise(ptr_, size_, MADV_RANDOM);
    }
    const uint8_t* bytes() const { return static_cast<const uint8_t*>(ptr_); }
    U size() const { return size_; }
private:
    void* ptr_ = MAP_FAILED;
    U size_ = 0;
};

inline U raw_lce_pos(const uint8_t* raw, U n, U a, U b, U& calls, U& bytes) {
    ++calls;
    U h = 0;
    const U len = n - std::max(a, b);
    while (len - h >= 8) {
        U x = 0, y = 0;
        std::memcpy(&x, raw + a + h, 8);
        std::memcpy(&y, raw + b + h, 8);
        if (x != y) { bytes += 8; return h + U(__builtin_ctzll(x ^ y)) / 8; }
        h += 8; bytes += 8;
    }
    while (h < len && raw[a + h] == raw[b + h]) { ++h; ++bytes; }
    return h;
}

// ---- online exact shape census --------------------------------------------

struct CensusCell {
    U desc = 0, rows = 0;
};

struct ShapeCensus59 {
    U n = 0, m = 0, k = 0, descriptors = 0, total_rows = 0;
    U terminal_type = 0, terminal_width = 0, end_pred_byte = 0;
    U short_key_desc = 0, short_key_rows = 0;
    U nonempty_pairs = 0;
    std::array<CensusCell, 256> first{};
    std::vector<CensusCell> pair; // 65536 entries, index (b0<<8)|b1
    U types = 0, shapes = 0, bytes_read = 0;
    U mapping_checked_types = 0, mapping_checked_bytes = 0, mapping_mismatches = 0;
    double scan_s = 0;
    U bucket_bytes = 0;
    ShapeCensus59() : pair(65536) {}
};

inline ShapeCensus59 run_shape_census(const std::string& cols, U n,
                                      const std::string& raw_path = std::string(),
                                      U mapping_stride = 0) {
    const double t0 = now_s();
    ShapeCensus59 c;
    c.n = n;
    c.bucket_bytes = sizeof(CensusCell) * (256 + 65536);
    int raw_fd = -1;
    std::vector<uint8_t> raw_check;
    if (mapping_stride > 0) {
        need(!raw_path.empty(), "mapping_raw_required");
        raw_fd = ::open(raw_path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(raw_fd >= 0, "mapping_raw_hostile", raw_path.c_str());
        struct stat rst {};
        need(::fstat(raw_fd, &rst) == 0 && S_ISREG(rst.st_mode) && U(rst.st_size) == n,
             "mapping_raw_extent");
    }
    TypeStream ts;
    ts.open(cols, n);
    U slot = 0;
    Big owned = 0;
    U terminal_last_byte = 0;
    bool have_terminal = false;
    TypeRecord59 r;
    while (ts.next(r)) {
        need(r.p < n && r.width > 0 && r.width <= n - r.p, "census_ref_extent");
        need(r.freq > 0 && r.freq <= n, "census_freq_extent");
        const bool last = (r.width == n - r.p);
        if (last) {
            need(!have_terminal && r.freq == 1, "census_nonunique_terminal");
            have_terminal = true;
            c.terminal_type = r.id;
            c.terminal_width = r.width;
        } else {
            need(n - r.p - r.width >= 8, "census_truncated_overlap");
        }
        const U plen = r.payload_len;
        need(plen == r.width + (last ? 0 : 8), "census_payload_overlap");
        need(plen >= 1, "census_payload_empty");
        owned += Big(r.width) * r.freq;
        if (mapping_stride > 0 && (r.id % mapping_stride) == 0) {
            need(r.p + plen <= n, "census_mapping_extent");
            ++c.mapping_checked_types;
            c.mapping_checked_bytes += plen;
            raw_check.resize(size_t(plen));
            pread_exact(raw_fd, raw_check.data(), size_t(plen), r.p, "mapping_raw_read");
            if (std::memcmp(r.payload, raw_check.data(), size_t(plen)) != 0)
                ++c.mapping_mismatches;
        }
        for (U off = 0; off < r.width; ++off) {
            const uint8_t* kp = r.payload + off;
            const U klen = plen - off;
            need(klen >= 1, "census_key_len");
            const unsigned b0 = kp[0];
            c.first[b0].desc++;
            c.first[b0].rows += r.freq;
            ++c.shapes;
            if (klen == 1) {
                ++c.short_key_desc;
                c.short_key_rows += r.freq;
            } else {
                const unsigned idx = (b0 << 8) | kp[1];
                if (c.pair[idx].desc == 0) ++c.nonempty_pairs;
                c.pair[idx].desc++;
                c.pair[idx].rows += r.freq;
            }
        }
        ++c.types;
        if (last) terminal_last_byte = r.payload[plen - 1];
        slot += r.freq;
    }
    ts.finish();
    if (raw_fd >= 0) ::close(raw_fd);
    need(have_terminal, "census_terminal_missing");
    c.k = ts.k();
    c.m = slot;
    need(c.terminal_type < c.k, "census_terminal_extent");
    need(c.m == ts.m() && owned == Big(n), "census_dictionary_totals");
    c.descriptors = c.shapes;
    c.total_rows = n;
    U fdesc = 0, frows = 0;
    for (unsigned b = 0; b < 256; ++b) {
        U pd = 0, pr = 0;
        for (unsigned b2 = 0; b2 < 256; ++b2) {
            const CensusCell& x = c.pair[(b << 8) | b2];
            pd += x.desc;
            pr += x.rows;
        }
        U sd = 0, sr = 0;
        if (b == terminal_last_byte) {
            sd = c.short_key_desc;
            sr = c.short_key_rows;
        }
        need(pd + sd == c.first[b].desc && pr + sr == c.first[b].rows,
             "census_pair_partition");
        fdesc += c.first[b].desc;
        frows += c.first[b].rows;
    }
    need(fdesc == c.descriptors && frows == n, "census_first_partition");
    c.end_pred_byte = terminal_last_byte;
    c.bytes_read = ts.bytes_read();
    c.scan_s = now_s() - t0;
    return c;
}

// ---- online plan from bounded census + refinement passes -------------------

struct OnlineAtom {
    std::vector<uint8_t> lo;
    U rows = 0, desc = 0;
    bool exact = false;
};

struct OnlinePlanBand {
    std::vector<uint8_t> lo, hi;
    U rows = 0, desc = 0;
};

struct OnlinePlan {
    U n = 0, m = 0, k = 0, descriptors = 0, terminal_type = 0, target_rows = 0;
    std::vector<OnlinePlanBand> bands;
    std::vector<std::string> trace;
};

struct RefineStats59 {
    U passes = 0;
    U over_targets = 0, over_rows = 0;
    U peak_bucket_bytes = 0, total_bucket_bytes = 0;
    U stream_bytes = 0;
    U max_level = 0;
};

inline std::vector<OnlineAtom> atoms_from_census(const ShapeCensus59& c,
                                                 U target_rows,
                                                 std::vector<OnlineAtom>& over) {
    std::vector<OnlineAtom> atoms;
    over.clear();
    auto add_prefix = [&](const std::vector<uint8_t>& p, U rows, U desc) {
        std::vector<uint8_t> lo, hi;
        prefix_interval(p, lo, hi);
        OnlineAtom a;
        a.lo = std::move(lo);
        a.rows = rows;
        a.desc = desc;
        a.exact = false;
        atoms.push_back(std::move(a));
    };
    auto add_exact = [&](const std::vector<uint8_t>& key, U rows, U desc) {
        OnlineAtom a;
        a.lo = key;
        a.rows = rows;
        a.desc = desc;
        a.exact = true;
        atoms.push_back(std::move(a));
    };
    for (unsigned b = 0; b < 256; ++b) {
        const CensusCell n = c.first[b];
        if (n.rows == 0 && n.desc == 0) continue;
        need(n.rows > 0 && n.desc > 0, "census_first_cell");
        U child_rows = 0, child_desc = 0;
        for (unsigned b2 = 0; b2 < 256; ++b2) {
            const CensusCell& e = c.pair[(b << 8) | b2];
            child_rows += e.rows;
            child_desc += e.desc;
        }
        need(child_rows <= n.rows && child_desc <= n.desc, "census_child_overrun");
        const U short_rows = n.rows - child_rows;
        const U short_desc = n.desc - child_desc;
        if (n.rows <= target_rows) {
            add_prefix(std::vector<uint8_t>{uint8_t(b)}, n.rows, n.desc);
            continue;
        }
        if (short_desc || short_rows) {
            need(short_rows > 0 && short_desc > 0, "census_short_key_cell");
            add_exact(std::vector<uint8_t>{uint8_t(b)}, short_rows, short_desc);
        }
        for (unsigned b2 = 0; b2 < 256; ++b2) {
            const CensusCell& e = c.pair[(b << 8) | b2];
            if (!e.desc && !e.rows) continue;
            need(e.rows > 0 && e.desc > 0, "census_pair_cell");
            std::vector<uint8_t> p{uint8_t(b), uint8_t(b2)};
            if (e.rows <= target_rows) {
                add_prefix(p, e.rows, e.desc);
            } else {
                OnlineAtom a;
                a.lo = std::move(p);
                a.rows = e.rows;
                a.desc = e.desc;
                a.exact = false;
                over.push_back(std::move(a));
            }
        }
    }
    return atoms;
}

inline std::vector<OnlineAtom> split_over_target_pass(const std::string& cols, U n,
                                                      const std::vector<OnlineAtom>& targets,
                                                      U target_rows,
                                                      std::vector<OnlineAtom>& next_over,
                                                      RefineStats59& st,
                                                      U max_bucket_bytes) {
    need(!targets.empty(), "refine_empty_targets");
    next_over.clear();
    std::vector<OnlineAtom> out;
    struct TrieNode {
        std::array<int, 256> ch;
        int target = -1;
        TrieNode() { ch.fill(-1); }
    };
    std::vector<TrieNode> trie(1);
    for (size_t ti = 0; ti < targets.size(); ++ti) {
        const auto& p = targets[ti].lo;
        need(!p.empty(), "refine_target_prefix_empty");
        int node = 0;
        for (uint8_t b : p) {
            int nx = trie[node].ch[b];
            if (nx < 0) {
                nx = int(trie.size());
                trie[node].ch[b] = nx;
                trie.emplace_back();
            }
            node = nx;
            need(trie[node].target < 0, "refine_targets_not_prefix_free");
        }
        need(trie[node].target < 0, "refine_duplicate_target");
        trie[node].target = int(ti);
    }
    const size_t T = targets.size();
    const U bucket_bytes = U(T) * (2 * 256 * sizeof(U) + 2 * sizeof(U));
    need(bucket_bytes <= max_bucket_bytes, "refine_bucket_budget");
    st.peak_bucket_bytes = std::max(st.peak_bucket_bytes, bucket_bytes);
    st.total_bucket_bytes += bucket_bytes;
    std::vector<U> child_rows(size_t(T) * 256, 0), child_desc(size_t(T) * 256, 0);
    std::vector<U> self_rows(T, 0), self_desc(T, 0);
    {
        TypeStream ts;
        ts.open(cols, n);
        TypeRecord59 r;
        while (ts.next(r)) {
            need(r.width > 0 && r.freq > 0, "refine_refs");
            const U plen = r.payload_len;
            for (U off = 0; off < r.width; ++off) {
                const uint8_t* kp = r.payload + off;
                const U klen = plen - off;
                need(klen >= 1, "refine_key_len");
                int node = 0;
                for (U i = 0; i < klen; ++i) {
                    const int nx = trie[node].ch[kp[i]];
                    if (nx < 0) break;
                    node = nx;
                    const int tgt = trie[node].target;
                    if (tgt >= 0) {
                        if (i + 1 == klen) {
                            self_desc[size_t(tgt)]++;
                            self_rows[size_t(tgt)] += r.freq;
                        } else {
                            const unsigned b = kp[i + 1];
                            child_desc[size_t(tgt) * 256 + b]++;
                            child_rows[size_t(tgt) * 256 + b] += r.freq;
                        }
                        break;
                    }
                }
            }
        }
        ts.finish();
        st.stream_bytes += ts.bytes_read();
    }
    for (size_t ti = 0; ti < T; ++ti) {
        U rt = 0, dt = 0;
        if (self_desc[ti] || self_rows[ti]) {
            need(self_rows[ti] > 0 && self_desc[ti] > 0, "refine_self_census");
            OnlineAtom a;
            a.lo = targets[ti].lo;
            a.rows = self_rows[ti];
            a.desc = self_desc[ti];
            a.exact = true;
            out.push_back(std::move(a));
            rt += self_rows[ti];
            dt += self_desc[ti];
        }
        for (unsigned b = 0; b < 256; ++b) {
            const U cr = child_rows[ti * 256 + b], cd = child_desc[ti * 256 + b];
            if (!cr && !cd) continue;
            need(cr > 0 && cd > 0, "refine_child_census");
            std::vector<uint8_t> p = targets[ti].lo;
            p.push_back(uint8_t(b));
            if (cr <= target_rows) {
                std::vector<uint8_t> lo, hi;
                prefix_interval(p, lo, hi);
                OnlineAtom a;
                a.lo = std::move(lo);
                a.rows = cr;
                a.desc = cd;
                a.exact = false;
                out.push_back(std::move(a));
            } else {
                OnlineAtom a;
                a.lo = std::move(p);
                a.rows = cr;
                a.desc = cd;
                a.exact = false;
                next_over.push_back(std::move(a));
            }
            rt += cr;
            dt += cd;
        }
        need(rt == targets[ti].rows && dt == targets[ti].desc, "refine_census_disagrees");
    }
    return out;
}

inline OnlinePlan plan_from_census(const ShapeCensus59& c, const std::string& cols,
                                   U target_rows, RefineStats59& rst,
                                   U max_bucket_bytes = 64u * 1024 * 1024) {
    need(target_rows > 0, "plan_target_zero");
    rst = RefineStats59{};
    std::vector<OnlineAtom> over;
    std::vector<OnlineAtom> atoms = atoms_from_census(c, target_rows, over);
    int depth = 0;
    OnlinePlan plan;
    while (!over.empty()) {
        if (++depth > 64) break;
        ++rst.passes;
        rst.max_level = U(depth);
        rst.over_targets += over.size();
        U orb = 0;
        for (const auto& a : over) {
            orb += a.rows;
            rst.over_rows += a.rows;
        }
        char buf[192];
        std::snprintf(buf, sizeof buf,
                      "refine level=%d over_target_prefixes=%zu over_target_rows=%" PRIu64,
                      depth, over.size(), orb);
        plan.trace.emplace_back(buf);
        std::vector<OnlineAtom> next_over;
        std::vector<OnlineAtom> added =
            split_over_target_pass(cols, c.n, over, target_rows, next_over, rst, max_bucket_bytes);
        atoms.insert(atoms.end(), added.begin(), added.end());
        over.swap(next_over);
    }
    for (auto& a : over) atoms.push_back(std::move(a));
    std::sort(atoms.begin(), atoms.end(), [](const OnlineAtom& a, const OnlineAtom& b) {
        return std::lexicographical_compare(a.lo.begin(), a.lo.end(), b.lo.begin(), b.lo.end());
    });
    for (size_t i = 1; i < atoms.size(); ++i)
        need(atoms[i].lo != atoms[i - 1].lo, "plan_atom_duplicate");
    plan.n = c.n; plan.m = c.m; plan.k = c.k; plan.descriptors = c.descriptors;
    plan.terminal_type = c.terminal_type;
    plan.target_rows = target_rows;
    std::vector<OnlinePlanBand> bands;
    OnlinePlanBand cur;
    U cur_rows = 0;
    bool have = false;
    for (const OnlineAtom& a : atoms) {
        need(a.rows > 0 && a.desc > 0, "plan_atom_empty");
        if (have && cur_rows + a.rows > target_rows) {
            bands.push_back(cur);
            cur = OnlinePlanBand{};
            cur_rows = 0;
            have = false;
        }
        if (!have) {
            cur.lo = a.lo;
            have = true;
        }
        cur.rows += a.rows;
        cur.desc += a.desc;
        cur_rows += a.rows;
    }
    if (have) bands.push_back(cur);
    need(!bands.empty(), "plan_empty");
    for (size_t i = 0; i + 1 < bands.size(); ++i) bands[i].hi = bands[i + 1].lo;
    bands.back().hi.clear();
    bands[0].lo.clear();
    U rows_sum = 0, desc_sum = 0;
    for (size_t i = 0; i < bands.size(); ++i) {
        rows_sum += bands[i].rows;
        desc_sum += bands[i].desc;
        need(bands[i].rows > 0 && bands[i].desc > 0, "plan_band_empty");
        if (!bands[i].hi.empty())
            need(key_cmp(bands[i].lo.data(), U(bands[i].lo.size()),
                         bands[i].hi.data(), U(bands[i].hi.size())) < 0,
                 "plan_band_bounds");
        if (i > 0)
            need(key_cmp(bands[i - 1].lo.data(), U(bands[i - 1].lo.size()),
                         bands[i].lo.data(), U(bands[i].lo.size())) < 0,
                 "plan_band_order");
    }
    need(rows_sum == c.n, "plan_row_total");
    need(desc_sum == c.descriptors, "plan_desc_total");
    plan.bands = std::move(bands);
    return plan;
}

inline void write_plan_json(const std::string& path, const OnlinePlan& plan) {
    int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    need(fd >= 0, "plan_json_create", path.c_str());
    std::string s;
    s += "{\n";
    s += "  \"lane\":\"W59 online radix-bin/superband plan\",\n";
    char buf[256];
    std::snprintf(buf, sizeof buf,
        "  \"n\":%" PRIu64 ", \"m\":%" PRIu64 ", \"k\":%" PRIu64
        ", \"descriptors\":%" PRIu64 ", \"terminal_type\":%" PRIu64
        ", \"target_rows\":%" PRIu64 ",\n",
        plan.n, plan.m, plan.k, plan.descriptors, plan.terminal_type, plan.target_rows);
    s += buf;
    s += "  \"bands\":[\n";
    for (size_t i = 0; i < plan.bands.size(); ++i) {
        const auto& b = plan.bands[i];
        const std::string lo = hex_prefix(b.lo, size_t(-1));
        const std::string hi = hex_prefix(b.hi, size_t(-1));
        std::snprintf(buf, sizeof buf,
            "    {\"index\":%zu, \"lo_hex\":\"%s\", \"hi_hex\":\"%s\", "
            "\"planned_rows\":%" PRIu64 ", \"planned_descriptors\":%" PRIu64 "}%s\n",
            i, lo.c_str(), hi.c_str(), b.rows, b.desc,
            (i + 1 < plan.bands.size()) ? "," : "");
        s += buf;
    }
    s += "  ],\n";
    s += "  \"trace\":[";
    for (size_t i = 0; i < plan.trace.size(); ++i) {
        if (i) s += ",";
        s += "\"" + plan.trace[i] + "\"";
    }
    s += "]\n}\n";
    write_all_fd(fd, s.data(), s.size(), "plan_json_write");
    ::fsync(fd);
    ::close(fd);
}

// ---- online selection pass emitting exact XSBANDS2 files -------------------

struct GroupRec59 {
    U type_id = 0, off = 0, head = 0, freq = 0;
};
struct TypeSel59 {
    U id = 0, head = 0, freq = 0, payload_off = 0, word_len = 0, width = 0, selected_offsets = 0;
};
struct Manifest59 {
    U n = 0, m = 0, k = 0, terminal_type = 0;
    U row_base = 0, rows = 0, run_base = 0, row_end = 0;
    U rows_before = 0, rows_after = 0;
    U descriptor_count = 0, descriptor_rows = 0;
    U type_count = 0, type_lo = ~U(0), type_hi = 0;
    U rank_lo = ~U(0), rank_hi = 0, rank_count = 0, head_group_count = 0;
    U excluded_left_descriptors = 0, excluded_left_rows = 0;
    U excluded_right_descriptors = 0, excluded_right_rows = 0;
    U excluded_descriptors = 0, excluded_rows = 0;
    U total_descriptors = 0, total_rows = 0;
    bool row0_included = false;
    U row0_p = 0, row0_h = 0, row0_b = 0;
    bool closure_ok = false, equal_split = false, left_strict = false, right_strict = false;
    bool have_left_excluded = false, have_right_excluded = false;
    U first_included_type = ~U(0), first_included_off = 0;
    U last_included_type = ~U(0), last_included_off = 0;
    U last_excluded_left_type = ~U(0), last_excluded_left_off = 0;
    U first_excluded_type = ~U(0), first_excluded_off = 0;
    std::vector<uint8_t> key_lo, key_hi;
    std::vector<uint8_t> first_included_key, last_included_key;
    std::vector<uint8_t> last_excluded_left_key, first_excluded_key;
    U metadata_bytes = 0;
    U scanned_shapes = 0, scanned_types = 0, scanned_bytes = 0;
    std::array<U, 256> radix_descriptors{}, radix_rows{};
    std::vector<GroupRec59> min_group, max_group, first_exc_group;
};

struct SelectionSummary59 {
    U n = 0, m = 0, k = 0, descriptors = 0, terminal_type = 0;
    U bands = 0, selected_type_records = 0;
    U census_desc = 0, census_rows = 0;
    U selection_file_bytes = 0, temp_bytes_peak = 0, temp_bytes_total = 0;
    U band_buffer_bytes = 0, scan_bytes = 0;
    double scan_s = 0, finalize_s = 0;
    std::vector<std::string> messages;
};

class SelectionWriter59 {
public:
    explicit SelectionWriter59(int fd, size_t cap = 1u << 20)
        : fd_(fd), buf_(cap), off_(0) {}
    void raw(const void* p, size_t n) {
        const uint8_t* b = static_cast<const uint8_t*>(p);
        size_t at = 0;
        while (at < n) {
            if (off_ == buf_.size()) flush();
            const size_t take = std::min(n - at, buf_.size() - off_);
            std::memcpy(buf_.data() + off_, b + at, take);
            off_ += take; at += take;
        }
    }
    void flush() {
        if (!off_) return;
        write_all_fd(fd_, buf_.data(), off_, "selection_write");
        off_ = 0;
    }
    void put(U v) { raw(&v, 8); }
    void put_varint(U v) {
        uint8_t b[10];
        size_t n = 0;
        do {
            uint8_t c = uint8_t(v & 127u);
            v >>= 7;
            if (v) c |= 0x80u;
            b[n++] = c;
        } while (v);
        raw(b, n);
    }
    void put_vec(const std::vector<uint8_t>& v) {
        put(v.size());
        if (!v.empty()) raw(v.data(), v.size());
    }
private:
    int fd_ = -1;
    std::vector<uint8_t> buf_;
    size_t off_ = 0;
};

inline void write_selection_header59(SelectionWriter59& w, const Manifest59& m, U type_count) {
    w.put(m.n); w.put(m.m); w.put(m.k); w.put(m.terminal_type);
    w.put(m.row_base); w.put(m.rows); w.put(m.run_base); w.put(m.row_end);
    w.put(m.rows_before); w.put(m.rows_after);
    w.put(m.descriptor_count); w.put(m.descriptor_rows);
    w.put(m.type_count); w.put(m.type_lo); w.put(m.type_hi);
    w.put(m.rank_lo); w.put(m.rank_hi); w.put(m.rank_count); w.put(m.head_group_count);
    w.put(m.excluded_left_descriptors); w.put(m.excluded_left_rows);
    w.put(m.excluded_right_descriptors); w.put(m.excluded_right_rows);
    w.put(m.excluded_descriptors); w.put(m.excluded_rows);
    w.put(m.total_descriptors); w.put(m.total_rows);
    w.put(m.row0_included ? 1 : 0); w.put(m.row0_p); w.put(m.row0_h); w.put(m.row0_b);
    w.put(m.closure_ok ? 1 : 0); w.put(m.equal_split ? 1 : 0);
    w.put(m.left_strict ? 1 : 0); w.put(m.right_strict ? 1 : 0);
    w.put(m.have_left_excluded ? 1 : 0); w.put(m.have_right_excluded ? 1 : 0);
    w.put(m.first_included_type); w.put(m.first_included_off);
    w.put(m.last_included_type); w.put(m.last_included_off);
    w.put(m.last_excluded_left_type); w.put(m.last_excluded_left_off);
    w.put(m.first_excluded_type); w.put(m.first_excluded_off);
    w.put_vec(m.key_lo); w.put_vec(m.key_hi);
    w.put_vec(m.first_included_key); w.put_vec(m.last_included_key);
    w.put_vec(m.last_excluded_left_key); w.put_vec(m.first_excluded_key);
    w.put(m.metadata_bytes);
    w.put(m.scanned_shapes); w.put(m.scanned_types); w.put(m.scanned_bytes);
    for (unsigned b = 0; b < 256; ++b) w.put(m.radix_descriptors[b]);
    for (unsigned b = 0; b < 256; ++b) w.put(m.radix_rows[b]);
    auto put_group = [&](const std::vector<GroupRec59>& g) {
        w.put(g.size());
        for (const auto& d : g) {
            w.put(d.type_id); w.put(d.off); w.put(d.head); w.put(d.freq);
        }
    };
    put_group(m.min_group); put_group(m.max_group); put_group(m.first_exc_group);
    w.put(type_count);
}

struct BandAcc59 {
    U desc_count = 0, desc_rows = 0;
    U type_count = 0, type_lo = ~U(0), type_hi = 0;
    U rank_lo = ~U(0), rank_hi = 0, rank_count = 0, head_group_count = 0;
    bool have_sel = false;
    std::vector<uint8_t> first_key, last_key;
    bool first_term = false, last_term = false;
    U first_type = ~U(0), first_off = 0, last_type = ~U(0), last_off = 0;
    std::vector<GroupRec59> min_group, max_group;
    int temp_fd = -1;
    std::vector<uint8_t> temp_buf;
    U temp_bytes = 0;
    U prev_id = 0, prev_head = 0, prev_po = 0;
    std::string temp_path;
};

inline void band_put_varint(BandAcc59& a, U v) {
    uint8_t b[10];
    size_t n = 0;
    do {
        uint8_t c = uint8_t(v & 127u);
        v >>= 7;
        if (v) c |= 0x80u;
        b[n++] = c;
    } while (v);
    a.temp_buf.insert(a.temp_buf.end(), b, b + n);
    if (a.temp_buf.size() >= (1u << 16)) {
        write_all_fd(a.temp_fd, a.temp_buf.data(), a.temp_buf.size(), "band_temp");
        a.temp_bytes += a.temp_buf.size();
        a.temp_buf.clear();
    }
}
inline void band_flush(BandAcc59& a) {
    if (!a.temp_buf.empty()) {
        write_all_fd(a.temp_fd, a.temp_buf.data(), a.temp_buf.size(), "band_temp");
        a.temp_bytes += a.temp_buf.size();
        a.temp_buf.clear();
    }
}
inline void band_emit_type(BandAcc59& a, const TypeSel59& t) {
    need(t.id >= a.prev_id && t.head >= a.prev_head && t.payload_off >= a.prev_po &&
         t.freq > 0 && t.word_len > 0, "select_compact_type_fields");
    band_put_varint(a, t.id - a.prev_id);
    band_put_varint(a, t.head - a.prev_head);
    band_put_varint(a, t.freq);
    band_put_varint(a, t.payload_off - a.prev_po);
    band_put_varint(a, t.word_len);
    band_put_varint(a, t.selected_offsets);
    a.prev_id = t.id; a.prev_head = t.head; a.prev_po = t.payload_off;
}

inline SelectionSummary59 select_bands_online(const std::string& cols, U n,
                                              const OnlinePlan& plan,
                                              const std::string& outdir,
                                              const ShapeCensus59* census = nullptr) {
    const double t0 = now_s();
    const size_t B = plan.bands.size();
    need(B > 0, "select_no_bands");
    need(B <= 4096, "select_band_fd_budget");
    std::vector<BandAcc59> acc(B);
    for (size_t i = 0; i < B; ++i) {
        char tag[64];
        std::snprintf(tag, sizeof tag, "online-types-%zu.tmp", i);
        acc[i].temp_path = outdir + "/" + tag;
        acc[i].temp_fd = ::open(acc[i].temp_path.c_str(),
                                O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        need(acc[i].temp_fd >= 0, "select_temp_create", acc[i].temp_path.c_str());
        acc[i].temp_buf.reserve(1u << 16);
    }
    auto cleanup = [&]() {
        for (auto& a : acc) {
            if (a.temp_fd >= 0) { ::close(a.temp_fd); a.temp_fd = -1; }
            if (!a.temp_path.empty()) ::unlink(a.temp_path.c_str());
        }
    };
    SelectionSummary59 sum;
    try {
        auto band_of = [&](const uint8_t* kp, U klen) -> size_t {
            size_t lo = 0, hi = B;
            while (lo + 1 < hi) {
                const size_t mid = lo + (hi - lo) / 2;
                const auto& bl = plan.bands[mid].lo;
                if (key_cmp(kp, klen, bl.data(), U(bl.size())) >= 0) lo = mid;
                else hi = mid;
            }
            return lo;
        };
        TypeStream ts;
        ts.open(cols, n);
        U slot = 0;
        Big owned = 0;
        U eof = plan.k;
        bool have_eof = false;
        U total_descriptors = 0;
        std::array<U, 256> radix_desc{}, radix_rows{};
        for (auto& x : radix_desc) x = 0;
        for (auto& x : radix_rows) x = 0;
        std::vector<U> band_stamp(B, ~U(0));
        std::vector<U> band_counts(B, 0);
        std::vector<size_t> touched;
        touched.reserve(8);
        TypeRecord59 r;
        while (ts.next(r)) {
            const U id = r.id;
            const U p = r.p, width = r.width, freq = r.freq;
            need(p < n && width > 0 && width <= n - p && freq > 0 && freq <= n - slot,
                 "select_ref_extent");
            const bool last = (width == n - p);
            if (last) {
                need(!have_eof && freq == 1, "select_nonunique_terminal");
                eof = id; have_eof = true;
            } else {
                need(n - p - width >= 8, "select_truncated_overlap");
            }
            const U plen = r.payload_len;
            need(plen == width + (last ? 0 : 8), "select_payload_overlap");
            owned += Big(width) * freq;
            total_descriptors += width;
            const U head = slot + 1;
            const bool term = (id == eof);
            const uint8_t* payload = r.payload;
            touched.clear();
            for (U off = 0; off < width; ++off) {
                const uint8_t* kp = payload + off;
                const U klen = plen - off;
                need(klen >= 1, "select_key_len");
                ++radix_desc[kp[0]];
                radix_rows[kp[0]] += freq;
                const size_t bi = band_of(kp, klen);
                BandAcc59& a = acc[bi];
                ++a.desc_count;
                a.desc_rows += freq;
                if (band_stamp[bi] != id) {
                    band_stamp[bi] = id;
                    band_counts[bi] = 1;
                    touched.push_back(bi);
                } else {
                    ++band_counts[bi];
                }
                if (!a.have_sel) {
                    a.have_sel = true;
                    a.first_key.assign(kp, kp + klen);
                    a.first_term = term; a.first_type = id; a.first_off = off;
                    a.last_key.assign(kp, kp + klen);
                    a.last_term = term; a.last_type = id; a.last_off = off;
                    a.min_group.clear(); a.max_group.clear();
                    a.min_group.push_back({id, off, head, freq});
                    a.max_group.push_back({id, off, head, freq});
                } else {
                    const int cmin = shape_cmp_full(kp, klen, term,
                        a.first_key.data(), U(a.first_key.size()), a.first_term);
                    if (cmin < 0) {
                        a.first_key.assign(kp, kp + klen);
                        a.first_term = term; a.first_type = id; a.first_off = off;
                        a.min_group.clear();
                        a.min_group.push_back({id, off, head, freq});
                    } else if (cmin == 0) {
                        a.min_group.push_back({id, off, head, freq});
                    }
                    const int cmax = shape_cmp_full(kp, klen, term,
                        a.last_key.data(), U(a.last_key.size()), a.last_term);
                    if (cmax > 0) {
                        a.last_key.assign(kp, kp + klen);
                        a.last_term = term; a.last_type = id; a.last_off = off;
                        a.max_group.clear();
                        a.max_group.push_back({id, off, head, freq});
                    } else if (cmax == 0) {
                        a.max_group.push_back({id, off, head, freq});
                    }
                }
            }
            for (size_t bi : touched) {
                BandAcc59& a = acc[bi];
                TypeSel59 t;
                t.id = id;
                t.head = head;
                t.freq = freq;
                t.payload_off = r.payload_off;
                t.word_len = plen;
                t.width = width;
                t.selected_offsets = band_counts[bi];
                band_emit_type(a, t);
                ++a.type_count;
                a.head_group_count = a.type_count;
                a.type_lo = std::min(a.type_lo, id);
                a.type_hi = std::max(a.type_hi, id);
                a.rank_lo = std::min(a.rank_lo, head);
                a.rank_hi = std::max(a.rank_hi, head + freq - 1);
                a.rank_count += freq;
            }
            slot += freq;
        }
        ts.finish();
        need(have_eof && eof < plan.k && slot == plan.m && owned == Big(n),
             "select_dictionary_census");
        need(total_descriptors == plan.descriptors, "select_descriptor_total");
        for (size_t i = 0; i < B; ++i) band_flush(acc[i]);
        const double t_scan = now_s() - t0;
        U census_desc = 0, census_rows = 0;
        for (unsigned b = 0; b < 256; ++b) {
            census_desc += radix_desc[b];
            census_rows += radix_rows[b];
        }
        need(census_desc == total_descriptors && census_rows == n, "select_census_partition");
        if (census) {
            need(census->n == n && census->m == plan.m && census->k == plan.k &&
                 census->terminal_type == eof && census->descriptors == total_descriptors,
                 "select_census_geometry");
            for (unsigned b = 0; b < 256; ++b) {
                need(census->first[b].desc == radix_desc[b] &&
                     census->first[b].rows == radix_rows[b],
                     "select_census_first_parity");
            }
        }
        const U row0_b = census ? census->end_pred_byte : 0;
        sum.n = n; sum.m = plan.m; sum.k = plan.k; sum.descriptors = total_descriptors;
        sum.terminal_type = eof; sum.bands = B;
        sum.census_desc = census_desc; sum.census_rows = census_rows;
        sum.band_buffer_bytes = U(B) * 64 * 1024;
        U cum_rows = 0, cum_desc = 0, total_type_records = 0;
        U temp_total = 0, temp_peak = 0;
        for (size_t i = 0; i < B; ++i) {
            BandAcc59& a = acc[i];
            need(a.have_sel && a.desc_count > 0 && a.desc_rows > 0, "select_band_empty");
            need(a.type_count > 0 && a.rank_count > 0, "select_band_no_types");
            const bool have_left = (i > 0);
            const bool have_right = (i + 1 < B);
            Manifest59 mf;
            mf.n = n; mf.m = plan.m; mf.k = plan.k; mf.terminal_type = eof;
            mf.key_lo = plan.bands[i].lo;
            mf.key_hi = plan.bands[i].hi;
            mf.row0_included = (i == 0);
            mf.row_base = (i == 0) ? 0 : (cum_rows + 1);
            mf.rows = a.desc_rows + (i == 0 ? 1 : 0);
            mf.row_end = mf.row_base + mf.rows;
            mf.run_base = 0;
            mf.rows_before = cum_rows;
            mf.rows_after = n - cum_rows - a.desc_rows;
            mf.descriptor_count = a.desc_count;
            mf.descriptor_rows = a.desc_rows;
            mf.type_count = a.type_count;
            mf.type_lo = a.type_lo; mf.type_hi = a.type_hi;
            mf.rank_lo = a.rank_lo; mf.rank_hi = a.rank_hi; mf.rank_count = a.rank_count;
            mf.head_group_count = a.head_group_count;
            mf.excluded_left_descriptors = cum_desc;
            mf.excluded_left_rows = cum_rows;
            mf.excluded_right_descriptors = total_descriptors - cum_desc - a.desc_count;
            mf.excluded_right_rows = n - cum_rows - a.desc_rows;
            mf.excluded_descriptors = mf.excluded_left_descriptors + mf.excluded_right_descriptors;
            mf.excluded_rows = mf.excluded_left_rows + mf.excluded_right_rows;
            mf.total_descriptors = total_descriptors;
            mf.total_rows = n;
            mf.have_left_excluded = have_left;
            mf.have_right_excluded = have_right;
            mf.first_included_key = a.first_key;
            mf.last_included_key = a.last_key;
            mf.first_included_type = a.first_type; mf.first_included_off = a.first_off;
            mf.last_included_type = a.last_type; mf.last_included_off = a.last_off;
            if (have_left) {
                const BandAcc59& prev = acc[i - 1];
                mf.last_excluded_left_key = prev.last_key;
                mf.last_excluded_left_type = prev.last_type;
                mf.last_excluded_left_off = prev.last_off;
            }
            if (have_right) {
                const BandAcc59& next = acc[i + 1];
                mf.first_excluded_key = next.first_key;
                mf.first_excluded_type = next.first_type;
                mf.first_excluded_off = next.first_off;
                mf.first_exc_group = next.min_group;
            }
            bool left_ok = true, right_ok = true;
            if (mf.key_lo.empty()) {
                need(!have_left, "select_prefix_left_excluded");
            } else {
                left_ok = key_cmp(mf.key_lo.data(), U(mf.key_lo.size()),
                                  a.first_key.data(), U(a.first_key.size())) <= 0;
                if (have_left) {
                    const BandAcc59& prev = acc[i - 1];
                    left_ok = left_ok && shape_cmp_full(prev.last_key.data(),
                        U(prev.last_key.size()), prev.last_term,
                        a.first_key.data(), U(a.first_key.size()), a.first_term) < 0;
                }
            }
            if (mf.key_hi.empty()) {
                need(!have_right, "select_terminal_right_excluded");
            } else if (have_right) {
                const BandAcc59& next = acc[i + 1];
                right_ok = shape_cmp_full(a.last_key.data(), U(a.last_key.size()), a.last_term,
                    next.first_key.data(), U(next.first_key.size()), next.first_term) < 0;
                right_ok = right_ok && key_cmp(mf.key_hi.data(), U(mf.key_hi.size()),
                    next.first_key.data(), U(next.first_key.size())) <= 0;
            }
            need(left_ok && right_ok, "select_boundary_not_closed");
            mf.left_strict = left_ok;
            mf.right_strict = right_ok;
            mf.closure_ok = left_ok && right_ok;
            mf.equal_split = false;
            mf.row0_p = n; mf.row0_h = 0; mf.row0_b = row0_b;
            mf.min_group = a.min_group;
            mf.max_group = a.max_group;
            for (unsigned b = 0; b < 256; ++b) {
                mf.radix_descriptors[b] = radix_desc[b];
                mf.radix_rows[b] = radix_rows[b];
            }
            char fn[64];
            std::snprintf(fn, sizeof fn, "selection-%zu.bin", i);
            const std::string sp = outdir + "/" + fn;
            int ofd = ::open(sp.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
            need(ofd >= 0, "select_final_create", sp.c_str());
            SelectionWriter59 w(ofd);
            w.raw("XSBANDS2", 8);
            w.put(U(1));
            write_selection_header59(w, mf, a.type_count);
            w.flush();
            // Copy the buffered delta-varint type records after the header.
            int tfd = ::open(a.temp_path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
            need(tfd >= 0, "select_temp_open", a.temp_path.c_str());
            std::vector<uint8_t> copy(1u << 16);
            for (;;) {
                const ssize_t z = ::read(tfd, copy.data(), copy.size());
                if (z < 0 && errno == EINTR) continue;
                need(z >= 0, "select_temp_read");
                if (z == 0) break;
                write_all_fd(ofd, copy.data(), size_t(z), "select_final_copy");
            }
            ::close(tfd);
            ::fsync(ofd);
            ::close(ofd);
            struct stat ss {};
            need(::stat(sp.c_str(), &ss) == 0, "select_stat");
            sum.selection_file_bytes += U(ss.st_size);
            if (a.temp_bytes > temp_peak) temp_peak = a.temp_bytes;
            temp_total += a.temp_bytes;
            total_type_records += a.type_count;
            ::unlink(a.temp_path.c_str());
            a.temp_path.clear();
            cum_rows += a.desc_rows;
            cum_desc += a.desc_count;
        }
        need(cum_rows == n && cum_desc == total_descriptors, "select_cumulative_partition");
        sum.selected_type_records = total_type_records;
        sum.scan_bytes = ts.bytes_read();
        sum.temp_bytes_peak = temp_peak;
        sum.temp_bytes_total = temp_total;
        sum.scan_s = t_scan;
        sum.finalize_s = now_s() - t0 - t_scan;
        for (auto& a : acc) if (a.temp_fd >= 0) { ::close(a.temp_fd); a.temp_fd = -1; }
        return sum;
    } catch (...) {
        cleanup();
        throw;
    }
}

// ---- sequential occurrence stream + online W35/W52 rank closure ------------

class WidthIndex59 {
public:
    void load(const std::string& cols, U k, U terminal_type) {
        int fd = ::open((cols + "/vocab").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(fd >= 0, "width_vocab_open");
        struct stat st {};
        need(::fstat(fd, &st) == 0 && S_ISREG(st.st_mode), "width_vocab_stat");
        const U vbytes = U(st.st_size);
        need(vbytes >= 8 * (k + 1), "width_vocab_geometry");
        U vox0 = 0, voxk = 0;
        pread_exact(fd, &vox0, 8, 0, "width_vox0");
        pread_exact(fd, &voxk, 8, 8 * k, "width_voxk");
        need(vox0 == 8 * (k + 1) && voxk == vbytes, "width_vocab_extent");
        widths_.resize(size_t(k));
        SeqReader r;
        r.begin(fd, 0, 8 * (k + 1));
        U cur = 0, nxt = 0;
        r.read(&cur, 8, "width_vox_stream");
        for (U i = 0; i < k; ++i) {
            r.read(&nxt, 8, "width_vox_stream");
            need(nxt >= cur, "width_vox_order");
            const U plen = nxt - cur;
            need(plen >= (i == terminal_type ? 1u : 9u), "width_payload_len");
            const U w = plen - (i == terminal_type ? 0 : 8);
            need(w > 0 && w <= 0xffffffffull, "width_extent");
            widths_[size_t(i)] = uint32_t(w);
            cur = nxt;
        }
        need(r.remaining() == 0, "width_vox_total");
        ::close(fd);
        terminal_type_ = terminal_type;
        k_ = k;
    }
    U width(U id) const { return widths_[size_t(id)]; }
    U bytes() const { return U(widths_.size()) * sizeof(uint32_t); }
private:
    std::vector<uint32_t> widths_;
    U k_ = 0, terminal_type_ = 0;
};

class RankStream59 {
public:
    RankStream59() = default;
    RankStream59(const RankStream59&) = delete;
    ~RankStream59() { close_all(); }
    void open(const std::string& cols, const WidthIndex59& wi, U n, U m, U k) {
        close_all();
        n_ = n; m_ = m; k_ = k; wi_ = &wi;
        pfd_ = ::open((cols + "/parse.u64").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(pfd_ >= 0, "rank_parse_open");
        ifd_ = ::open((cols + "/inverse").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(ifd_ >= 0, "rank_inverse_open");
        struct stat ps {}, is {};
        need(::fstat(pfd_, &ps) == 0 && S_ISREG(ps.st_mode), "rank_parse_stat");
        need(::fstat(ifd_, &is) == 0 && S_ISREG(is.st_mode), "rank_inverse_stat");
        need(U(ps.st_size) == 8 * m && U(is.st_size) == 8 * m, "rank_stream_extent");
        parse_r_.begin(pfd_, 0, 8 * m);
        inv_r_.begin(ifd_, 0, 8 * m);
        pos_ = 0; events_ = 0; bytes_ = 0;
    }
    bool next(U& type_id, U& rank, U& pos) {
        if (events_ == m_) return false;
        U id = 0, r = 0;
        parse_r_.read(&id, 8, "rank_parse_stream");
        inv_r_.read(&r, 8, "rank_inverse_stream");
        need(id < k_, "rank_type_extent");
        need(r >= 1 && r <= m_, "rank_value_extent");
        type_id = id;
        rank = r;
        pos = pos_;
        pos_ += wi_->width(id);
        ++events_;
        bytes_ += 16;
        return true;
    }
    void finish() {
        need(events_ == m_, "rank_stream_count");
        need(pos_ == n_, "rank_stream_position_total");
        need(parse_r_.remaining() == 0 && inv_r_.remaining() == 0, "rank_stream_total");
    }
    U events() const { return events_; }
    U bytes_read() const { return bytes_; }
private:
    void close_all() {
        if (pfd_ >= 0) { ::close(pfd_); pfd_ = -1; }
        if (ifd_ >= 0) { ::close(ifd_); ifd_ = -1; }
    }
    int pfd_ = -1, ifd_ = -1;
    U n_ = 0, m_ = 0, k_ = 0, pos_ = 0, events_ = 0, bytes_ = 0;
    const WidthIndex59* wi_ = nullptr;
    SeqReader parse_r_, inv_r_;
};

struct UnionType59 {
    U id = 0, head = 0, freq = 0;
};

struct UnionSelection59 {
    U n = 0, m = 0, k = 0, terminal_type = 0;
    U selection_files = 0, type_band_records = 0, union_types = 0;
    U multi_band_types = 0, selected_rank_total = 0, key_lo_bytes = 0, key_hi_bytes = 0;
    std::vector<UnionType59> types;
};

struct SelectionHeader59 {
    U n = 0, m = 0, k = 0, terminal_type = 0, type_count = 0;
    std::vector<uint8_t> key_lo, key_hi;
};

class SelectionCursor59 {
public:
    SelectionCursor59() = default;
    SelectionCursor59(const SelectionCursor59&) = delete;
    ~SelectionCursor59() { if (fd_ >= 0) ::close(fd_); }
    void open(const std::string& path) {
        if (fd_ >= 0) { ::close(fd_); fd_ = -1; }
        fd_ = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(fd_ >= 0, "selection_open", path.c_str());
        struct stat st {};
        need(::fstat(fd_, &st) == 0 && S_ISREG(st.st_mode), "selection_stat");
        size_ = U(st.st_size);
        r_.begin(fd_, 0, size_);
        char magic[8] = {};
        r_.read(magic, 8, "selection_magic");
        need(std::memcmp(magic, "XSBANDS2", 8) == 0, "selection_magic_value",
             "W59 online reader expects XSBANDS2");
        U version = 0;
        get(version);
        need(version == 1, "selection_version");
        h_ = SelectionHeader59{};
        get(h_.n); get(h_.m); get(h_.k); get(h_.terminal_type);
        U tmp = 0;
        for (int i = 0; i < 8; ++i) get(tmp); // row_base..descriptor_rows
        get(h_.type_count);
        for (int i = 0; i < 32; ++i) get(tmp); // type_lo..first_excluded_off
        get_vec(&h_.key_lo);
        get_vec(&h_.key_hi);
        for (int i = 0; i < 4; ++i) get_vec(nullptr);
        get(tmp); // metadata_bytes
        for (int i = 0; i < 3; ++i) get(tmp); // scanned_shapes/types/bytes
        for (int i = 0; i < 512; ++i) get(tmp); // radix descriptors + rows
        for (int g = 0; g < 3; ++g) {
            U cnt = 0;
            get(cnt);
            need(cnt <= (U(1) << 24), "selection_group_extent");
            for (U i = 0; i < cnt; ++i)
                for (int j = 0; j < 4; ++j) get(tmp);
        }
        U tc2 = 0;
        get(tc2);
        need(tc2 == h_.type_count, "selection_type_count");
        at_ = 0;
        prev_id_ = prev_head_ = prev_po_ = 0;
    }
    bool next(TypeSel59& out) {
        if (at_ >= h_.type_count) return false;
        const U did = get_varint();
        const U dh = get_varint();
        const U freq = get_varint();
        const U dpo = get_varint();
        const U wlen = get_varint();
        const U soff = get_varint();
        need(prev_id_ <= ~U(0) - did && prev_head_ <= ~U(0) - dh &&
             prev_po_ <= ~U(0) - dpo, "selection_delta_overflow");
        const U id = prev_id_ + did;
        const U head = prev_head_ + dh;
        const U po = prev_po_ + dpo;
        need(id < h_.k && head >= 1 && freq > 0 && head + freq - 1 <= h_.m &&
             wlen > 0, "selection_type_extent");
        need(at_ == 0 || (id > prev_id_ && head > prev_head_ && po >= prev_po_),
             "selection_type_order");
        const U width = wlen - (id == h_.terminal_type ? 0 : 8);
        need(width > 0, "selection_width");
        out.id = id;
        out.head = head;
        out.freq = freq;
        out.payload_off = po;
        out.word_len = wlen;
        out.width = width;
        out.selected_offsets = soff;
        prev_id_ = id; prev_head_ = head; prev_po_ = po;
        ++at_;
        return true;
    }
    void finish() {
        need(at_ == h_.type_count, "selection_type_stream_count");
        need(r_.remaining() == 0, "selection_trailing_bytes");
    }
    const SelectionHeader59& header() const { return h_; }
private:
    void get(U& v) { r_.read(&v, 8, "selection_get"); }
    U get_varint() {
        U v = 0;
        unsigned shift = 0;
        for (unsigned i = 0; i < 10; ++i) {
            uint8_t b = 0;
            r_.read(&b, 1, "selection_varint");
            const U part = U(b & 0x7fu);
            if (shift == 63) need(part <= 1, "selection_varint_overflow");
            v |= part << shift;
            if (!(b & 0x80u)) return v;
            shift += 7;
        }
        need(false, "selection_varint_overflow");
        return 0;
    }
    void get_vec(std::vector<uint8_t>* dst) {
        U n = 0;
        get(n);
        need(n <= (U(1) << 20), "selection_vec_extent");
        if (dst) { dst->resize(size_t(n)); if (n) r_.read(dst->data(), size_t(n), "selection_vec"); }
        else if (n) {
            uint8_t tmp = 0;
            for (U i = 0; i < n; ++i) r_.read(&tmp, 1, "selection_vec_skip");
        }
    }
    int fd_ = -1;
    U size_ = 0;
    SeqReader r_;
    SelectionHeader59 h_;
    U at_ = 0, prev_id_ = 0, prev_head_ = 0, prev_po_ = 0;
};

inline UnionSelection59 union_selection_files(const std::vector<std::string>& paths) {
    need(!paths.empty(), "union_no_selections");
    UnionSelection59 u;
    std::vector<std::unique_ptr<SelectionCursor59>> cursors;
    struct Node { U id; size_t ci; TypeSel59 t; };
    struct Cmp {
        bool operator()(const Node& a, const Node& b) const { return a.id > b.id; }
    };
    std::priority_queue<Node, std::vector<Node>, Cmp> heap;
    bool have_header = false;
    for (size_t ci = 0; ci < paths.size(); ++ci) {
        cursors.push_back(std::make_unique<SelectionCursor59>());
        cursors.back()->open(paths[ci]);
        const SelectionHeader59& h = cursors.back()->header();
        if (!have_header) {
            u.n = h.n; u.m = h.m; u.k = h.k; u.terminal_type = h.terminal_type;
            u.key_lo_bytes = h.key_lo.size();
            u.key_hi_bytes = h.key_hi.size();
            have_header = true;
        } else {
            need(h.n == u.n && h.m == u.m && h.k == u.k && h.terminal_type == u.terminal_type,
                 "union_selection_geometry");
        }
        TypeSel59 t;
        need(cursors.back()->next(t), "union_empty_selection");
        heap.push(Node{t.id, ci, t});
    }
    while (!heap.empty()) {
        const U id = heap.top().id;
        bool first = true;
        U head = 0, freq = 0, po = 0, wlen = 0;
        U occurrences = 0;
        while (!heap.empty() && heap.top().id == id) {
            Node node = heap.top();
            heap.pop();
            if (first) {
                head = node.t.head; freq = node.t.freq;
                po = node.t.payload_off; wlen = node.t.word_len;
                first = false;
            } else {
                need(node.t.head == head && node.t.freq == freq &&
                     node.t.payload_off == po && node.t.word_len == wlen,
                     "union_selection_type_mismatch");
            }
            ++occurrences;
            ++u.type_band_records;
            TypeSel59 nt;
            if (cursors[node.ci]->next(nt)) heap.push(Node{nt.id, node.ci, nt});
        }
        u.types.push_back(UnionType59{id, head, freq});
        u.selected_rank_total += freq;
        if (occurrences > 1) ++u.multi_band_types;
    }
    for (auto& c : cursors) c->finish();
    u.selection_files = paths.size();
    u.union_types = u.types.size();
    return u;
}

inline std::vector<UnionType59> load_selection_types(const std::string& path,
                                                     SelectionHeader59* out_header = nullptr) {
    SelectionCursor59 c;
    c.open(path);
    if (out_header) *out_header = c.header();
    std::vector<UnionType59> types;
    types.reserve(size_t(c.header().type_count));
    TypeSel59 t;
    while (c.next(t)) types.push_back(UnionType59{t.id, t.head, t.freq});
    c.finish();
    return types;
}

struct RankClosureStats59 {
    U selected_ranks = 0, base_ranks = 0, extra_only_ranks = 0, need_ranks = 0;
    U records = 0, groups = 0, rmq_values = 0;
    U passes = 0, events = 0, stream_bytes = 0;
    U raw_lce_calls = 0, raw_lce_bytes = 0;
    U field_bytes = 0;
    U w52_record_bytes = 0, min_record_bytes = 0;
    U w52_group_bytes = 0, min_group_bytes = 0, rmq_bytes = 0;
    U peak_bitset_bytes = 0, peak_need_bytes = 0, peak_record_bytes = 0;
    U rank_slot_bytes = 0;
    double pass1_s = 0, pass2_s = 0, plcp_s = 0, group_s = 0;
};

inline U next_pow2_59(U x) {
    U b = 1;
    while (b < x) {
        need(b <= (U(1) << 62), "group_base_overflow");
        b <<= 1;
    }
    return b;
}

inline void rank_closure_online(const std::string& cols, const std::string& raw_path,
                                U n, U m, U k, U terminal_type,
                                const WidthIndex59& wi,
                                const std::vector<UnionType59>& types,
                                bool collect_records, bool build_groups, bool compute_plcp,
                                std::vector<rankcache::Record>& records,
                                std::vector<rankcache::Group>& groups,
                                RankClosureStats59& st) {
    need(!types.empty(), "rank_closure_no_types");
    need(m > 0 && k > 0 && terminal_type < k, "rank_closure_geometry");
    records.clear();
    groups.clear();
    st = RankClosureStats59{};
    const U fb = rankcache::field_bytes_for(n, m, k, terminal_type);
    st.field_bytes = fb;
    const size_t words = size_t((m >> 6) + 2);
    std::vector<uint64_t> sel(words, 0), base(words, 0), extra(words, 0), seen(words, 0);
    auto setbit = [](std::vector<uint64_t>& v, U r) {
        v[size_t(r >> 6)] |= U(1) << (r & 63);
    };
    auto getbit = [](const std::vector<uint64_t>& v, U r) -> bool {
        return (v[size_t(r >> 6)] >> (r & 63)) & 1;
    };
    U sel_count = 0, rmqv = 0;
    U w52_groups = 0, min_groups = 0, rmq_bytes = 0;
    U prev_id = 0, prev_head = 0;
    for (size_t ti = 0; ti < types.size(); ++ti) {
        const UnionType59& t = types[ti];
        need(t.id < k && t.freq > 0 && t.head >= 1 && t.head + t.freq - 1 <= m,
             "rank_closure_type_extent");
        need(ti == 0 || (t.id > prev_id && t.head > prev_head), "rank_closure_type_order");
        const U base_pow = next_pow2_59(t.freq);
        rmqv += 2 * base_pow;
        w52_groups += (4 + 2 * base_pow) * fb;
        min_groups += (3 + 2 * base_pow) * fb;
        rmq_bytes += (2 * base_pow) * fb;
        for (U r = t.head; r < t.head + t.freq; ++r) {
            setbit(sel, r);
            setbit(base, r);
            if (r > 1) setbit(base, r - 1);
        }
        sel_count += t.freq;
        prev_id = t.id;
        prev_head = t.head;
    }
    st.selected_ranks = sel_count;
    st.groups = types.size();
    st.rmq_values = rmqv;
    st.w52_group_bytes = w52_groups;
    st.min_group_bytes = min_groups;
    st.rmq_bytes = rmq_bytes;
    st.peak_bitset_bytes = U(words) * sizeof(uint64_t) * 4;
    {
        const double t1 = now_s();
        RankStream59 rs;
        rs.open(cols, wi, n, m, k);
        U prev_rank = 0;
        bool have_prev = false;
        U ev = 0, uniq = 0;
        U id = 0, r = 0, pos = 0;
        while (rs.next(id, r, pos)) {
            need(!getbit(seen, r), "rank_stream_duplicate_rank");
            setbit(seen, r);
            ++uniq;
            if (have_prev && getbit(sel, prev_rank)) {
                setbit(extra, r);
                if (r > 1) setbit(extra, r - 1);
            }
            prev_rank = r;
            have_prev = true;
            ++ev;
        }
        rs.finish();
        need(ev == m && uniq == m, "rank_stream_rank_permutation");
        st.events += rs.events();
        st.stream_bytes += rs.bytes_read();
        st.passes = 1;
        st.pass1_s = now_s() - t1;
    }
    U base_count = 0, extra_only = 0, need_count = 0;
    for (size_t w = 0; w < words; ++w) {
        base_count += U(__builtin_popcountll(base[w]));
        extra_only += U(__builtin_popcountll(extra[w] & ~base[w]));
        base[w] |= extra[w];
        need_count += U(__builtin_popcountll(base[w]));
    }
    st.base_ranks = base_count;
    st.extra_only_ranks = extra_only;
    st.need_ranks = need_count;
    st.records = need_count;
    st.w52_record_bytes = need_count * 6 * fb;
    st.min_record_bytes = need_count * 4 * fb;
    if (!collect_records) return;
    need(m < 0xffffffffull, "rank_slot_requires_32bit_m");
    need(need_count <= 0xffffffffull, "rank_slot_count_extent");
    std::vector<U> need_ranks;
    need_ranks.reserve(size_t(need_count));
    for (size_t w = 0; w < words; ++w) {
        U x = base[w];
        while (x) {
            const unsigned b = unsigned(__builtin_ctzll(x));
            const U r = U(w) * 64 + b;
            if (r >= 1 && r <= m) need_ranks.push_back(r);
            x &= x - 1;
        }
    }
    need(need_ranks.size() == need_count, "rank_need_extent");
    st.peak_need_bytes = need_ranks.size() * sizeof(U);
    std::vector<uint32_t> slot(size_t(m) + 1, 0);
    st.rank_slot_bytes = slot.size() * sizeof(uint32_t);
    records.resize(size_t(need_count));
    for (size_t i = 0; i < records.size(); ++i) {
        const U r = need_ranks[i];
        records[i].rank = r;
        records[i].ordinal = ~U(0);
        slot[size_t(r)] = uint32_t(i);
    }
    st.peak_record_bytes = records.size() * sizeof(rankcache::Record);
    {
        const double t2 = now_s();
        RankStream59 rs;
        rs.open(cols, wi, n, m, k);
        bool prev_needed = false;
        U prev_slot = 0;
        U ev = 0, filled = 0;
        U id = 0, r = 0, pos = 0;
        while (rs.next(id, r, pos)) {
            if (prev_needed) records[prev_slot].successor = r;
            const bool nn = getbit(base, r);
            if (nn) {
                const U idx = slot[size_t(r)];
                need(idx < records.size() && records[idx].ordinal == ~U(0),
                     "rank_slot_extent");
                records[idx].ordinal = ev;
                records[idx].position = pos;
                records[idx].type_id = id;
                records[idx].successor = 0;
                prev_needed = true;
                prev_slot = idx;
                ++filled;
            } else {
                prev_needed = false;
            }
            ++ev;
        }
        rs.finish();
        need(ev == m && filled == need_count, "rank_pass2_fill");
        st.events += rs.events();
        st.stream_bytes += rs.bytes_read();
        st.passes = 2;
        st.pass2_s = now_s() - t2;
    }
    for (const auto& rec : records) {
        need(rec.rank >= 1 && rec.rank <= m && rec.ordinal < m && rec.position < n &&
             rec.successor <= m && rec.type_id < k, "rank_record_extent");
    }
    if (compute_plcp) {
        const double t3 = now_s();
        MappedReadOnly raw;
        raw.open(raw_path);
        need(raw.size() == n, "rank_raw_extent");
        for (size_t i = 0; i < records.size(); ++i) {
            rankcache::Record& rec = records[i];
            if (rec.rank == 1) {
                rec.plcp = 0;
                rec.plcp_valid = true;
                continue;
            }
            if (i > 0 && records[i - 1].rank == rec.rank - 1) {
                const rankcache::Record& p = records[i - 1];
                rec.plcp = (rec.position == p.position)
                    ? (n - rec.position)
                    : raw_lce_pos(raw.bytes(), n, rec.position, p.position,
                                  st.raw_lce_calls, st.raw_lce_bytes);
                rec.plcp_valid = true;
            } else {
                rec.plcp = 0;
                rec.plcp_valid = false;
            }
            need(rec.plcp <= n, "rank_plcp_extent");
        }
        st.plcp_s = now_s() - t3;
    }
    if (build_groups) {
        const double t4 = now_s();
        const U sentinel = rankcache::plcp_sentinel(fb);
        groups.reserve(types.size());
        size_t ri = 0;
        for (const UnionType59& t : types) {
            const U base_pow = next_pow2_59(t.freq);
            while (ri < records.size() && records[ri].rank < t.head) ++ri;
            need(ri + t.freq <= records.size(), "rank_group_extent");
            rankcache::Group g;
            g.type_id = t.id;
            g.head = t.head;
            g.freq = t.freq;
            g.base = base_pow;
            g.tree.assign(size_t(2 * base_pow), sentinel);
            for (U i = 0; i < t.freq; ++i) {
                const rankcache::Record& rec = records[ri + size_t(i)];
                need(rec.rank == t.head + i, "rank_group_rank_order");
                need(rec.plcp_valid, "rank_group_plcp_missing");
                need(rec.type_id == t.id, "rank_group_type_mismatch");
                g.tree[size_t(base_pow + i)] = rec.plcp;
            }
            for (U x = base_pow; x-- > 1;)
                g.tree[size_t(x)] = std::min(g.tree[size_t(2 * x)],
                                             g.tree[size_t(2 * x + 1)]);
            groups.push_back(std::move(g));
            ri += t.freq;
        }
        st.group_s = now_s() - t4;
    }
}

inline rankcache::BuildStats write_rank_cache59(const std::string& path, U n, U m, U k,
                                                U terminal_type,
                                                const std::vector<rankcache::Record>& records,
                                                const std::vector<rankcache::Group>& groups,
                                                bool verify) {
    rankcache::Config cfg;
    rankcache::Builder b(cfg, path);
    rankcache::BuildStats bs = b.write(n, m, k, terminal_type, records, groups);
    if (verify) {
        rankcache::Config vc;
        vc.verify_digest = true;
        vc.cache_pages = 8;
        vc.shared_mode = true;
        rankcache::Reader rd(path, vc);
        rd.verify_all();
    }
    return bs;
}

// ---- W61 streamed shared occurrence-rank store writer ----------------------
//
// The W59 rank closure materialises vector<Record>, vector<Group> and a 4-byte
// rank->slot array before the W52 builder writes XSRKMC01 pages.  This writer
// consumes the same sequential streams but routes needed ranks through bounded
// rank-chunk temp buckets, then emits canonical XSRKMC01 record/group pages in
// rank/group order while holding only one bounded leaf window, bounded raw
// page cache and bounded page/group buffers.  It produces byte-identical files
// to the W35/W52/W59 oracle at fixture, 100 MB and 1 GB.

struct StreamWriteConfig61 {
    U leaf_span_target = U(1) << 18;      // ranks per leaf window
    U bucket_fanout = 256;                // max buckets per routing level
    U bucket_buffer_bytes = 32 * 1024;    // buffered bytes per bucket writer
    U bucket_credit_bytes = 16 * 1024 * 1024;
    U leaf_credit_bytes = 32 * 1024 * 1024;
    U group_tree_credit_bytes = 64 * 1024 * 1024;
    U raw_page_bytes = 4096;
    U raw_credit_bytes = 64 * 1024 * 1024;
    U bitmap_credit_bytes = 512 * 1024 * 1024;
    U temp_cap_bytes = 0;                 // 0 = uncapped lab temp
    U max_bytes = 0;                      // 0 = uncapped output
    std::string temp_dir;
};

struct StreamWriteStats61 {
    U selected_ranks = 0, base_ranks = 0, extra_only_ranks = 0, need_ranks = 0;
    U records = 0, groups = 0, rmq_values = 0;
    U passes = 2, events = 0, stream_bytes = 0;
    U raw_lce_calls = 0, raw_lce_bytes = 0;
    U field_bytes = 0, record_bytes = 0;
    U w52_record_bytes = 0, min_record_bytes = 0;
    U w52_group_bytes = 0, min_group_bytes = 0, rmq_bytes = 0;
    U record_pages = 0, group_pages = 0, total_pages = 0;
    U group_payload_bytes = 0, file_bytes = 0, digest = 0;
    U index_stride = 0, index_field_bytes = 0;
    U record_index_entries = 0, group_index_entries = 0, index_bytes = 0;
    U bitmap_bytes = 0, bitmap_credit_bytes = 0;
    U root_buckets = 0, bucket_fanout = 0, bucket_buffer_bytes = 0;
    U bucket_buffer_total_bytes = 0, bucket_peak_buffer_bytes = 0;
    U bucket_credit_bytes = 0;
    U leaf_span_target = 0, leaf_windows = 0, leaf_max_span = 0;
    U leaf_peak_bytes = 0, leaf_credit_bytes = 0;
    U group_tree_peak_bytes = 0, group_tree_credit_bytes = 0;
    U raw_page_bytes = 0, raw_page_loads = 0, raw_page_load_bytes = 0;
    U raw_page_hits = 0, raw_cache_credit_bytes = 0;
    U temp_files_created = 0, temp_bytes_written = 0, temp_bytes_read = 0;
    U temp_peak_bytes = 0, temp_cap_bytes = 0;
    U finalize_read_bytes = 0, finalize_verified_pages = 0;
    U record_pages_written = 0, group_pages_written = 0;
    double geometry_s = 0, pass1_s = 0, pass2_s = 0, emit_s = 0, finalize_s = 0;
};

struct TypeMeta61 {
    U id = 0, head = 0, freq = 0;
};

// Sequential type metadata cursor in lexical type-id / head order.  For the
// shared full union it reads only vocab offsets and phrases.ref (no payload),
// so the caller never materialises the union type list; for a single band it
// streams the XSBANDS2 selection file directly.
class TypeCursor61 {
public:
    TypeCursor61() = default;
    TypeCursor61(const TypeCursor61&) = delete;
    ~TypeCursor61() { close_columns(); }

    void open_columns(const std::string& cols, U n, U m, U k, U terminal_type) {
        close_columns();
        columns_ = true;
        n_ = n; m_ = m; k_ = k; terminal_type_ = terminal_type;
        t_ = 0; slot_ = 0;
        int vfd = ::open((cols + "/vocab").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(vfd >= 0, "columns_vocab_hostile", "open failed");
        int rfd = ::open((cols + "/phrases.ref").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(rfd >= 0, "columns_refs_hostile", "open failed");
        vfd_ = vfd;
        rfd_ = rfd;
        struct stat vs {}, rs {};
        need(::fstat(vfd, &vs) == 0 && S_ISREG(vs.st_mode), "columns_vocab_stat");
        need(::fstat(rfd, &rs) == 0 && S_ISREG(rs.st_mode), "columns_refs_stat");
        vocab_bytes_ = U(vs.st_size);
        const U refs_bytes = U(rs.st_size);
        need(refs_bytes == 24 * k_, "columns_refs_geometry", "streamed type source");
        need(vocab_bytes_ >= 8 * (k_ + 1), "columns_vocab_geometry");
        U vox0 = 0, voxk = 0;
        pread_exact(vfd, &vox0, 8, 0, "columns_vox0");
        pread_exact(vfd, &voxk, 8, 8 * k_, "columns_voxk");
        need(vox0 == 8 * (k_ + 1) && voxk == vocab_bytes_, "columns_vocab_extent");
        vox0_ = vox0;
        payload_pos_ = vox0;
        refs_r_.begin(rfd, 0, refs_bytes);
        vox_r_.begin(vfd, 0, 8 * (k_ + 1));
        vfd_ = -1;
        rfd_ = -1; // SeqReader owns both descriptors now
        U cur = 0, nxt = 0;
        vox_r_.read(&cur, 8, "columns_vox_stream");
        vox_r_.read(&nxt, 8, "columns_vox_stream");
        vox_cur_ = cur; vox_next_ = nxt;
        open_ = true;
    }

    void open_selection(const std::string& path, U n, U m, U k, U terminal_type) {
        close_columns();
        columns_ = false;
        sel_.open(path);
        const SelectionHeader59& h = sel_.header();
        need(h.n == n && h.m == m && h.k == k && h.terminal_type == terminal_type,
             "rank_stream_selection_geometry");
        open_ = true;
    }

    bool next(TypeMeta61& out) {
        need(open_, "type_cursor_closed");
        if (!columns_) {
            TypeSel59 t;
            if (!sel_.next(t)) return false;
            out = TypeMeta61{t.id, t.head, t.freq};
            ++t_;
            return true;
        }
        if (t_ >= k_) return false;
        U rec[3] = {0, 0, 0};
        refs_r_.read(rec, 24, "columns_refs_stream");
        need(vox_cur_ == payload_pos_, "columns_vocab_contiguity");
        need(vox_next_ >= vox_cur_, "columns_vocab_order");
        const U plen = vox_next_ - vox_cur_;
        const U p = rec[0], width_ref = rec[1], freq = rec[2];
        const bool terminal = (t_ == terminal_type_);
        need(plen >= 1, "columns_payload_empty");
        need(plen == width_ref + (terminal ? 0 : 8), "columns_payload_overlap");
        need(width_ref > 0 && width_ref <= 0xffffffffull, "columns_width_extent");
        need(p < n_ && width_ref <= n_ - p, "columns_ref_extent");
        need(freq > 0 && freq <= m_ - slot_, "columns_freq_extent");
        out = TypeMeta61{t_, slot_ + 1, freq};
        slot_ += freq;
        payload_pos_ += plen;
        vox_cur_ = vox_next_;
        ++t_;
        if (t_ < k_) vox_r_.read(&vox_next_, 8, "columns_vox_stream");
        return true;
    }

    void finish() {
        need(open_, "type_cursor_closed");
        if (columns_) {
            need(t_ == k_ && slot_ == m_ && payload_pos_ == vocab_bytes_,
                 "columns_type_stream_total");
            need(refs_r_.remaining() == 0 && vox_r_.remaining() == 0,
                 "columns_type_stream_extent");
            need(payload_pos_ == vocab_bytes_, "columns_payload_total");
        } else {
            sel_.finish();
        }
        close_columns();
        open_ = false;
    }
private:
    void close_columns() {
        if (vfd_ >= 0) { ::close(vfd_); vfd_ = -1; }
        if (rfd_ >= 0) { ::close(rfd_); rfd_ = -1; }
    }
    bool columns_ = false, open_ = false;
    int vfd_ = -1, rfd_ = -1;
    U n_ = 0, m_ = 0, k_ = 0, terminal_type_ = 0;
    U vocab_bytes_ = 0, vox0_ = 0, payload_pos_ = 0;
    U vox_cur_ = 0, vox_next_ = 0;
    U slot_ = 0, t_ = 0;
    SeqReader refs_r_, vox_r_;
    SelectionCursor59 sel_;
};

struct ColumnsGeometry61 {
    U n = 0, m = 0, k = 0, terminal_type = 0, terminal_width = 0;
};

// Derive (n, m, k, terminal_type) from vocab headers and phrases.ref without
// reading vocab payloads; one sequential metadata pass.
inline ColumnsGeometry61 detect_columns_geometry61(const std::string& cols, U n) {
    int vfd = ::open((cols + "/vocab").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    need(vfd >= 0, "columns_vocab_hostile", "open failed");
    int rfd = ::open((cols + "/phrases.ref").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    need(rfd >= 0, "columns_refs_hostile", "open failed");
    struct stat vs {}, rs {};
    need(::fstat(vfd, &vs) == 0 && S_ISREG(vs.st_mode), "columns_vocab_stat");
    need(::fstat(rfd, &rs) == 0 && S_ISREG(rs.st_mode), "columns_refs_stat");
    const U vocab_bytes = U(vs.st_size), refs_bytes = U(rs.st_size);
    need(refs_bytes > 0 && refs_bytes % 24 == 0, "columns_refs_geometry");
    const U k = refs_bytes / 24;
    need(vocab_bytes >= 8 * (k + 1), "columns_vocab_geometry");
    U vox0 = 0, voxk = 0;
    pread_exact(vfd, &vox0, 8, 0, "columns_vox0");
    pread_exact(vfd, &voxk, 8, 8 * k, "columns_voxk");
    need(vox0 == 8 * (k + 1) && voxk == vocab_bytes, "columns_vocab_extent");
    SeqReader rec_r, vox_r;
    rec_r.begin(rfd, 0, refs_bytes);
    vox_r.begin(vfd, 0, 8 * (k + 1));
    U cur = 0, nxt = 0;
    vox_r.read(&cur, 8, "columns_vox_stream");
    vox_r.read(&nxt, 8, "columns_vox_stream");
    ColumnsGeometry61 g;
    g.n = n; g.k = k;
    U slot = 0, payload_pos = vox0;
    bool have_terminal = false;
    Big owned = 0;
    for (U t = 0; t < k; ++t) {
        U rec[3] = {0, 0, 0};
        rec_r.read(rec, 24, "columns_refs_stream");
        need(cur == payload_pos, "columns_vocab_contiguity");
        need(nxt >= cur, "columns_vocab_order");
        const U plen = nxt - cur;
        const U p = rec[0], width = rec[1], freq = rec[2];
        need(p < n && width > 0 && width <= n - p, "columns_ref_extent");
        need(freq > 0 && freq <= n, "columns_freq_extent");
        const bool last = (width == n - p);
        if (last) {
            need(!have_terminal && freq == 1, "columns_nonunique_terminal");
            have_terminal = true;
            g.terminal_type = t;
            g.terminal_width = width;
        }
        need(plen >= 1, "columns_payload_empty");
        need(plen == width + (last ? 0 : 8), "columns_payload_overlap");
        owned += Big(width) * Big(freq);
        payload_pos += plen;
        slot += freq;
        cur = nxt;
        if (t + 1 < k) vox_r.read(&nxt, 8, "columns_vox_stream");
    }
    need(have_terminal, "columns_terminal_missing");
    need(payload_pos == vocab_bytes && owned == Big(n), "columns_dictionary_totals");
    need(rec_r.remaining() == 0 && vox_r.remaining() == 0, "columns_type_stream_extent");
    g.m = slot;
    return g;
}

// Bounded raw page cache used for exact PLCP LCE queries.  One 4 KiB page
// cache with a configurable byte credit; clock eviction.  Records and page
// state never hold an input-sized mapping.
class RawPageCache61 {
public:
    RawPageCache61() = default;
    RawPageCache61(const RawPageCache61&) = delete;
    ~RawPageCache61() { if (fd_ >= 0) ::close(fd_); }

    void open(const std::string& path, U n, U page_bytes, U credit_bytes,
              StreamWriteStats61& st) {
        need(page_bytes >= 8 && (page_bytes & (page_bytes - 1)) == 0,
             "invalid_control", "raw_page_bytes");
        need(credit_bytes >= page_bytes, "raw_cache_credit", "credit below one page");
        fd_ = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(fd_ >= 0, "raw_hostile", path.c_str());
        struct stat stt {};
        need(::fstat(fd_, &stt) == 0 && S_ISREG(stt.st_mode) && U(stt.st_size) == n,
             "rank_raw_extent");
        n_ = n;
        page_bytes_ = page_bytes;
        max_pages_ = credit_bytes / page_bytes;
        need(max_pages_ >= 1, "raw_cache_credit");
        slots_.assign(size_t(max_pages_), Slot{});
        data_.assign(size_t(max_pages_) * size_t(page_bytes_), 0);
        size_t hcap = 1;
        while (hcap < size_t(max_pages_) * 4) hcap <<= 1;
        hkeys_.assign(hcap, HEMPTY);
        hvals_.assign(hcap, 0);
        hmask_ = hcap - 1;
        hlive_ = htomb_ = 0;
        clock_ = live_ = loads_ = hits_ = bytes_read_ = 0;
        st.raw_page_bytes = page_bytes_;
        st.raw_cache_credit_bytes = max_pages_ * page_bytes_;
    }

    U lce(U a, U b, U& calls, U& bytes) {
        ++calls;
        const U len = n_ - std::max(a, b);
        StreamCursor ca{this, a}, cb{this, b};
        ca.refill();
        cb.refill();
        U h = 0;
        while (len - h >= 8) {
            const U x = ca.read8();
            const U y = cb.read8();
            if (x != y) {
                bytes += 8;
                return h + U(__builtin_ctzll(x ^ y)) / 8;
            }
            h += 8;
            bytes += 8;
        }
        while (h < len) {
            const uint8_t x = ca.read1();
            const uint8_t y = cb.read1();
            if (x != y) break;
            ++h;
            ++bytes;
        }
        return h;
    }

    U page_loads() const { return loads_; }
    U page_hits() const { return hits_; }
    U page_bytes_read() const { return bytes_read_; }
    U cache_bytes() const { return max_pages_ * page_bytes_; }

private:
    struct Slot { U page = 0; bool valid = false; bool ref = false; };
    static constexpr U HEMPTY = ~U(0);
    static constexpr U HTOMB = ~U(0) - 1;
    static U hash_mix(U x) {
        x ^= x >> 33;
        x *= 0xff51afd7ed558ccdull;
        x ^= x >> 33;
        x *= 0xc4ceb9fe1a85ec53ull;
        x ^= x >> 33;
        return x;
    }
    void hash_insert_raw(U page, size_t slot) {
        U i = hash_mix(page) & U(hmask_);
        for (;;) {
            if (hkeys_[size_t(i)] == HEMPTY || hkeys_[size_t(i)] == HTOMB) {
                if (hkeys_[size_t(i)] == HTOMB) --htomb_;
                hkeys_[size_t(i)] = page;
                hvals_[size_t(i)] = slot;
                ++hlive_;
                return;
            }
            i = (i + 1) & U(hmask_);
        }
    }
    void hash_rebuild() {
        std::vector<U> oldk = std::move(hkeys_);
        std::vector<size_t> oldv = std::move(hvals_);
        hkeys_.assign(oldk.size(), HEMPTY);
        hvals_.assign(oldv.size(), 0);
        hlive_ = htomb_ = 0;
        for (size_t i = 0; i < oldk.size(); ++i)
            if (oldk[i] != HEMPTY && oldk[i] != HTOMB)
                hash_insert_raw(oldk[i], oldv[i]);
    }
    bool hash_find(U page, size_t& slot) const {
        U i = hash_mix(page) & U(hmask_);
        for (;;) {
            const U k = hkeys_[size_t(i)];
            if (k == HEMPTY) return false;
            if (k == page) { slot = hvals_[size_t(i)]; return true; }
            i = (i + 1) & U(hmask_);
        }
    }
    void hash_insert(U page, size_t slot) {
        if ((hlive_ + htomb_ + 1) * 2 >= hkeys_.size()) hash_rebuild();
        hash_insert_raw(page, slot);
    }
    void hash_erase(U page) {
        U i = hash_mix(page) & U(hmask_);
        for (;;) {
            const U k = hkeys_[size_t(i)];
            if (k == HEMPTY) return;
            if (k == page) {
                hkeys_[size_t(i)] = HTOMB;
                --hlive_;
                ++htomb_;
                return;
            }
            i = (i + 1) & U(hmask_);
        }
    }
    const uint8_t* page_ptr(U off, U& avail) {
        need(off < n_, "raw_extent");
        const U page = off / page_bytes_;
        const U poff = off % page_bytes_;
        size_t slot = 0;
        if (hash_find(page, slot)) {
            slots_[slot].ref = true;
            ++hits_;
        } else {
            if (live_ < max_pages_) {
                slot = size_t(live_++);
            } else {
                for (;;) {
                    if (clock_ >= max_pages_) clock_ = 0;
                    if (!slots_[clock_].ref) { slot = size_t(clock_); break; }
                    slots_[clock_].ref = false;
                    ++clock_;
                }
            }
            if (slots_[slot].valid) hash_erase(slots_[slot].page);
            const U base = page * page_bytes_;
            const U plen = std::min<U>(page_bytes_, n_ - base);
            uint8_t* dst = data_.data() + slot * size_t(page_bytes_);
            rankcache::pread_exact(fd_, dst, size_t(plen), base, "raw_read");
            if (plen < page_bytes_) std::memset(dst + plen, 0, size_t(page_bytes_ - plen));
            slots_[slot] = Slot{page, true, true};
            hash_insert(page, slot);
            ++loads_;
            bytes_read_ += plen;
            clock_ = (slot + 1) % max_pages_;
        }
        const U plen = std::min<U>(page_bytes_, n_ - page * page_bytes_);
        avail = plen - poff;
        return data_.data() + slot * size_t(page_bytes_) + poff;
    }
    struct StreamCursor {
        RawPageCache61* c = nullptr;
        U off = 0;
        const uint8_t* p = nullptr;
        U av = 0;
        void refill() { p = c->page_ptr(off, av); }
        U read8() {
            if (av >= 8) {
                U x = 0;
                std::memcpy(&x, p, 8);
                p += 8; av -= 8; off += 8;
                return x;
            }
            uint8_t b[8];
            U got = 0;
            while (got < 8) {
                if (av == 0) refill();
                const U take = std::min<U>(8 - got, av);
                std::memcpy(b + got, p, size_t(take));
                got += take; p += take; av -= take; off += take;
            }
            U x = 0;
            std::memcpy(&x, b, 8);
            return x;
        }
        uint8_t read1() {
            if (av == 0) refill();
            ++off; --av;
            return *p++;
        }
    };
    int fd_ = -1;
    U n_ = 0, page_bytes_ = 0, max_pages_ = 0;
    U clock_ = 0, live_ = 0;
    U loads_ = 0, hits_ = 0, bytes_read_ = 0;
    std::vector<Slot> slots_;
    std::vector<uint8_t> data_;
    std::vector<U> hkeys_;
    std::vector<size_t> hvals_;
    size_t hmask_ = 0, hlive_ = 0, htomb_ = 0;
};

class TempWorkspace61 {
public:
    explicit TempWorkspace61(const std::string& base) {
        const std::string parent = base.empty() ? std::string("/tmp") : base;
        std::string tmpl = parent + "/w61-rank-XXXXXX";
        std::vector<char> buf(tmpl.begin(), tmpl.end());
        buf.push_back('\0');
        char* d = ::mkdtemp(buf.data());
        need(d != nullptr, "temp_dir_create", tmpl.c_str());
        dir_ = d;
    }
    TempWorkspace61(const TempWorkspace61&) = delete;
    ~TempWorkspace61() {
        for (const auto& p : files_) ::unlink(p.c_str());
        if (!dir_.empty()) ::rmdir(dir_.c_str());
    }
    std::string new_file(const char* tag, U level, U idx) {
        const std::string p = dir_ + "/" + tag + "_" + std::to_string(level) +
                              "_" + std::to_string(idx) + ".bin";
        files_.push_back(p);
        return p;
    }
    U created() const { return U(files_.size()); }
private:
    std::string dir_;
    std::vector<std::string> files_;
};

class BucketWriter61 {
public:
    BucketWriter61() = default;
    BucketWriter61(const BucketWriter61&) = delete;
    BucketWriter61& operator=(const BucketWriter61&) = delete;
    BucketWriter61(BucketWriter61&& o) noexcept
        : path_(std::move(o.path_)), fd_(o.fd_), buf_(std::move(o.buf_)),
          used_(o.used_), total_(o.total_) { o.fd_ = -1; }
    BucketWriter61& operator=(BucketWriter61&& o) noexcept {
        if (this != &o) {
            if (fd_ >= 0) ::close(fd_);
            path_ = std::move(o.path_);
            fd_ = o.fd_;
            buf_ = std::move(o.buf_);
            used_ = o.used_;
            total_ = o.total_;
            o.fd_ = -1;
        }
        return *this;
    }
    ~BucketWriter61() { if (fd_ >= 0) ::close(fd_); }
    void open(const std::string& path, U buffer_bytes) {
        path_ = path;
        buf_.assign(size_t(buffer_bytes), 0);
        used_ = 0;
        total_ = 0;
        fd_ = ::open(path_.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        need(fd_ >= 0, "temp_create", path_.c_str());
    }
    void append(const uint8_t* p, size_t n) {
        size_t at = 0;
        while (at < n) {
            if (used_ == buf_.size()) flush();
            const size_t take = std::min(n - at, buf_.size() - used_);
            std::memcpy(buf_.data() + used_, p + at, take);
            used_ += take;
            at += take;
        }
        total_ += n;
    }
    void flush() {
        if (used_) {
            write_all_fd(fd_, buf_.data(), used_, "temp_write");
            used_ = 0;
        }
    }
    void finish() {
        flush();
        if (fd_ >= 0) { ::close(fd_); fd_ = -1; }
    }
    U total() const { return total_; }
    U buffer_bytes() const { return U(buf_.size()); }
private:
    std::string path_;
    int fd_ = -1;
    std::vector<uint8_t> buf_;
    size_t used_ = 0;
    U total_ = 0;
};

// Minimal 4-field shared occurrence-rank store sizing helpers.  `fb` is the
// uniform field width implied by the canonical XSRKMC01 geometry; the caller
// can also compare against a mixed-width layout in accounting.
inline U minimal_store_data_bytes61(U records, U groups, U rmq_values, U fb) {
    return records * 4 * fb + (groups * 3 + rmq_values) * fb;
}
inline U minimal_store_file_bytes61(U records, U groups, U rmq_values, U fb) {
    const U rb = 4 * fb;
    const U rpp = rankcache::PAGE_PAYLOAD / rb;
    need(rpp > 0, "record_page_extent");
    const U rp = rankcache::divup(records, rpp);
    const U gbytes = (groups * 3 + rmq_values) * fb;
    const U gp = rankcache::divup(gbytes, rankcache::PAGE_PAYLOAD);
    return rankcache::HEADER_BYTES + (rp + gp) * rankcache::PAGE_BYTES;
}
inline U mixed_minimal_record_bytes61(U m, U n) {
    return (m < 0xffffffffull ? 4 : 8) * 2 + (n < 0xffffffffull ? 4 : 8) * 2;
}

struct RankChunkPlan61 {
    U m = 0, chunk_ranks = 0, chunk_count = 0, entry_fields = 2;
    U index_field_bytes = 0, index_bytes = 0, rank_bits = 64;
};

// Chunked 64-bit rank addressing: a directory of (first_record, count) entries
// per rank chunk replaces a dense 4-byte rank->slot array (166 GB at Pile) by
// a bounded directory plus one bounded leaf window.
inline RankChunkPlan61 rank_chunk_plan61(U m, U chunk_ranks, U fb) {
    need(m > 0 && chunk_ranks > 0, "invalid_control", "rank_chunk_plan");
    need(m <= (U(1) << 62), "rank_address_overflow");
    const U count = rankcache::divup(m, chunk_ranks);
    need(count <= (U(1) << 48), "rank_chunk_overflow");
    RankChunkPlan61 p;
    p.m = m;
    p.chunk_ranks = chunk_ranks;
    p.chunk_count = count;
    p.index_field_bytes = fb;
    p.index_bytes = count * p.entry_fields * fb;
    return p;
}

// ---- W61 streamed XSRKMC01 writer class ------------------------------------

struct TypeSource61 {
    bool columns_full = false;
    std::string path; // columns directory for full union, selection file otherwise
};

struct LeafRec61 {
    U rank = 0, ordinal = 0, position = 0, successor = 0, type_id = 0;
};

class StreamedRankWriter61 {
public:
    ~StreamedRankWriter61() {
        if (out_fd_ >= 0) { ::close(out_fd_); out_fd_ = -1; }
        if (!finished_ && !out_path_.empty()) ::unlink(out_path_.c_str());
    }
    StreamWriteStats61 run(const std::string& cols, const std::string& raw_path,
                           U n, U m, U k, U terminal_type,
                           const WidthIndex59& wi, const TypeSource61& src,
                           const std::string& out_path,
                           const StreamWriteConfig61& cfg, bool verify) {
        st_ = StreamWriteStats61{};
        cfg_ = cfg;
        n_ = n; m_ = m; k_ = k; terminal_type_ = terminal_type;
        out_path_ = out_path;
        temp_live_ = temp_seq_ = 0;
        rec_slot_ = rec_page_index_ = grp_used_ = grp_page_index_ = 0;
        grp_payload_off_ = next_gidx_ = emitted_ = 0;
        have_prev_record_ = false; prev_rank_ = prev_position_ = 0;
        g_active_ = false; g_fill_ = 0; gt_valid_ = false; have_last_gt_ = false;
        prev_gt_id_ = prev_gt_head_ = 0; rec_page_index_ = 0; grp_page_index_ = 0;

        need(n_ > 0 && m_ > 0 && k_ > 0 && terminal_type_ < k_, "rank_closure_geometry");
        need(m_ <= (U(1) << 62), "rank_address_overflow");
        need(cfg_.leaf_span_target >= 1 && cfg_.leaf_span_target <= (U(1) << 40),
             "invalid_control", "leaf_span_target");
        need(cfg_.bucket_fanout >= 2 && cfg_.bucket_fanout <= 256,
             "invalid_control", "bucket_fanout");
        need(cfg_.raw_page_bytes >= 8 && cfg_.raw_credit_bytes >= cfg_.raw_page_bytes,
             "raw_cache_credit", "invalid raw page config");

        const U fb = rankcache::field_bytes_for(n_, m_, k_, terminal_type_);
        stream_rec_bytes_ = 5 * fb;
        need(stream_rec_bytes_ <= 40, "stream_record_extent");
        need(cfg_.bucket_buffer_bytes >= stream_rec_bytes_, "bucket_buffer_extent",
             "bucket_buffer_bytes below one stream record");
        need(cfg_.leaf_credit_bytes >= sizeof(LeafRec61), "leaf_credit_shortfall",
             "leaf credit below one record window entry");
        st_.field_bytes = fb;

        const U words = (m_ >> 6) + 2;
        const U bit_bytes = words * sizeof(uint64_t);
        st_.bitmap_bytes = bit_bytes * 3;
        st_.bitmap_credit_bytes = cfg_.bitmap_credit_bytes;
        if (cfg_.bitmap_credit_bytes)
            need(Big(st_.bitmap_bytes) <= Big(cfg_.bitmap_credit_bytes),
                 "bitmap_credit_exceeded", bitmap_detail(st_.bitmap_bytes, cfg_.bitmap_credit_bytes));
        std::vector<uint64_t> sel(words, 0), base(words, 0), seen(words, 0);

        // ---- type pass: selected/base bitsets + group geometry ----
        const double tg = now_s();
        U selected_ranks = 0, group_count = 0, rmq_values = 0;
        U w52_group_bytes = 0, min_group_bytes = 0, group_payload = 0;
        {
            TypeCursor61 tc;
            open_cursor(tc, src);
            TypeMeta61 tm;
            U prev_id = 0, prev_head = 0;
            bool first = true;
            while (tc.next(tm)) {
                validate_type_meta(tm, first, prev_id, prev_head);
                const U bp = next_pow2_59(tm.freq);
                ++group_count;
                rmq_values += 2 * bp;
                const U gb = (4 + 2 * bp) * fb;
                w52_group_bytes += gb;
                group_payload += gb;
                min_group_bytes += (3 + 2 * bp) * fb;
                for (U r = tm.head; r < tm.head + tm.freq; ++r) {
                    setbit(sel, r);
                    setbit(base, r);
                    if (r > 1) setbit(base, r - 1);
                }
                selected_ranks += tm.freq;
                prev_id = tm.id;
                prev_head = tm.head;
                first = false;
            }
            tc.finish();
            need(!first, "rank_closure_no_types");
        }
        need(selected_ranks > 0, "rank_closure_no_types");
        U base_ranks = 0;
        for (U w = 0; w < words; ++w) base_ranks += U(__builtin_popcountll(base[size_t(w)]));
        st_.geometry_s = now_s() - tg;

        // ---- pass 1: rank permutation + successor/predecessor closure ----
        const double tp1 = now_s();
        U extra_only = 0;
        {
            RankStream59 rs;
            rs.open(cols, wi, n_, m_, k_);
            U prev_rank = 0, ev = 0, uniq = 0, id = 0, r = 0, pos = 0;
            bool have_prev = false;
            while (rs.next(id, r, pos)) {
                need(!getbit(seen, r), "rank_stream_duplicate_rank");
                setbit(seen, r);
                ++uniq;
                if (have_prev && getbit(sel, prev_rank)) {
                    if (!getbit(base, r)) { setbit(base, r); ++extra_only; }
                    if (r > 1 && !getbit(base, r - 1)) { setbit(base, r - 1); ++extra_only; }
                }
                prev_rank = r;
                have_prev = true;
                ++ev;
            }
            rs.finish();
            need(ev == m_ && uniq == m_, "rank_stream_rank_permutation");
            st_.events += rs.events();
            st_.stream_bytes += rs.bytes_read();
            st_.passes = 1;
        }
        U need_count = 0;
        for (U w = 0; w < words; ++w) need_count += U(__builtin_popcountll(base[size_t(w)]));
        st_.selected_ranks = selected_ranks;
        st_.base_ranks = base_ranks;
        st_.extra_only_ranks = extra_only;
        st_.need_ranks = need_count;
        st_.records = need_count;
        st_.groups = group_count;
        st_.rmq_values = rmq_values;
        st_.w52_record_bytes = need_count * 6 * fb;
        st_.min_record_bytes = need_count * 4 * fb;
        st_.w52_group_bytes = w52_group_bytes;
        st_.min_group_bytes = min_group_bytes;
        st_.rmq_bytes = rmq_values * fb;
        need(w52_group_bytes == group_payload, "group_payload_geometry");
        std::vector<uint64_t>().swap(sel);
        std::vector<uint64_t>().swap(seen);
        st_.pass1_s = now_s() - tp1;

        // ---- geometry + header/index plan (known before writing pages) ----
        need_count_ = need_count;
        group_count_ = group_count;
        group_payload_bytes_ = group_payload;
        setup_geometry(fb, group_payload);
        out_fd_ = ::open(out_path_.c_str(), O_CREAT | O_RDWR | O_TRUNC | O_CLOEXEC, 0600);
        rankcache::need(out_fd_ >= 0, "cache_create", out_path_.c_str());
        finished_ = false;

        // ---- pass 2: route needed occurrence records into bounded rank chunks ----
        const double tp2 = now_s();
        TempWorkspace61 tw(cfg_.temp_dir);
        std::vector<std::string> root_paths;
        std::vector<U> root_totals, root_lo, root_hi;
        {
            const U f = choose_fanout(m_);
            const U bspan = rankcache::divup(m_, f);
            const U nb = rankcache::divup(m_, bspan);
            st_.root_buckets = nb;
            st_.bucket_fanout = cfg_.bucket_fanout;
            st_.bucket_buffer_bytes = cfg_.bucket_buffer_bytes;
            st_.bucket_buffer_total_bytes = nb * cfg_.bucket_buffer_bytes;
            st_.bucket_peak_buffer_bytes = st_.bucket_buffer_total_bytes;
            st_.bucket_credit_bytes = cfg_.bucket_credit_bytes;
            if (cfg_.bucket_credit_bytes)
                need(Big(st_.bucket_buffer_total_bytes) <= Big(cfg_.bucket_credit_bytes),
                     "bucket_credit_shortfall",
                     bitmap_detail(st_.bucket_buffer_total_bytes, cfg_.bucket_credit_bytes));
            st_.leaf_span_target = cfg_.leaf_span_target;
            st_.leaf_credit_bytes = cfg_.leaf_credit_bytes;
            st_.group_tree_credit_bytes = cfg_.group_tree_credit_bytes;
            st_.temp_cap_bytes = cfg_.temp_cap_bytes;
            std::vector<BucketWriter61> writers;
            writers.resize(size_t(nb));
            root_paths.resize(size_t(nb));
            root_totals.resize(size_t(nb));
            root_lo.resize(size_t(nb));
            root_hi.resize(size_t(nb));
            for (U b = 0; b < nb; ++b) {
                root_lo[size_t(b)] = b * bspan;
                root_hi[size_t(b)] = std::min<U>(m_, root_lo[size_t(b)] + bspan);
                root_paths[size_t(b)] = tw.new_file("l", 0, b);
                writers[size_t(b)].open(root_paths[size_t(b)], cfg_.bucket_buffer_bytes);
            }
            temp_seq_ = nb;

            RankStream59 rs;
            rs.open(cols, wi, n_, m_, k_);
            U ev = 0, filled = 0, id = 0, r = 0, pos = 0;
            bool have_pending = false;
            LeafRec61 pend;
            uint8_t recbuf[40];
            while (rs.next(id, r, pos)) {
                if (have_pending) {
                    pend.successor = r;
                    route_root(pend, writers, bspan, nb, recbuf);
                    ++filled;
                    have_pending = false;
                }
                if (getbit(base, r)) {
                    pend.rank = r;
                    pend.ordinal = ev;
                    pend.position = pos;
                    pend.type_id = id;
                    pend.successor = 0;
                    have_pending = true;
                }
                ++ev;
            }
            if (have_pending) {
                pend.successor = 0;
                route_root(pend, writers, bspan, nb, recbuf);
                ++filled;
            }
            rs.finish();
            need(ev == m_ && filled == need_count_, "rank_pass2_fill");
            st_.events += rs.events();
            st_.stream_bytes += rs.bytes_read();
            st_.passes = 2;
            for (U b = 0; b < nb; ++b) {
                writers[size_t(b)].finish();
                root_totals[size_t(b)] = writers[size_t(b)].total();
            }
        }
        st_.pass2_s = now_s() - tp2;
        std::vector<uint64_t>().swap(base);

        // ---- emit phase: rank-ordered records, PLCP, groups, canonical pages ----
        const double te = now_s();
        raw_.open(raw_path, n_, cfg_.raw_page_bytes, cfg_.raw_credit_bytes, st_);
        open_cursor(gtc_, src);
        advance_group();
        for (U b = 0; b < st_.root_buckets; ++b) {
            process_range(tw, root_lo[size_t(b)], root_hi[size_t(b)],
                          root_paths[size_t(b)], root_totals[size_t(b)], 0);
        }
        need(emitted_ == need_count_, "rank_pass2_fill");
        if (rec_slot_) flush_record_page();
        while (gt_valid_) {
            need(g_active_ && g_fill_ == gt_.freq, "rank_group_extent");
            finalize_group();
            advance_group();
        }
        gtc_.finish();
        need(!g_active_, "rank_group_extent");
        if (grp_used_) flush_group_page();
        need(rec_page_index_ == record_pages_, "record_page_total");
        need(grp_page_index_ == group_pages_, "group_page_total");
        need(grp_payload_off_ == group_payload_bytes_, "group_payload_total");
        need(temp_live_ == 0, "temp_extent");
        st_.emit_s = now_s() - te;
        st_.raw_page_loads = raw_.page_loads();
        st_.raw_page_hits = raw_.page_hits();
        st_.raw_page_load_bytes = raw_.page_bytes_read();
        st_.raw_cache_credit_bytes = raw_.cache_bytes();
        st_.temp_files_created = tw.created();

        finalize_file(verify);
        st_.record_pages = record_pages_;
        st_.group_pages = group_pages_;
        st_.total_pages = total_pages_;
        st_.group_payload_bytes = group_payload_bytes_;
        st_.file_bytes = file_bytes_;
        st_.digest = digest_;
        st_.record_bytes = rb_;
        st_.index_stride = stride_;
        st_.index_field_bytes = ifb_;
        st_.record_index_entries = rec_entries_;
        st_.group_index_entries = grp_entries_;
        st_.index_bytes = index_bytes_;
        st_.record_pages_written = rec_page_index_;
        st_.group_pages_written = grp_page_index_;
        return st_;
    }

private:
    static std::string bitmap_detail(U bytes, U credit) {
        char b[128];
        std::snprintf(b, sizeof b, "bytes=%" PRIu64 " cap=%" PRIu64, bytes, credit);
        return std::string(b);
    }
    void setbit(std::vector<uint64_t>& v, U r) {
        v[size_t(r >> 6)] |= U(1) << (r & 63);
    }
    bool getbit(const std::vector<uint64_t>& v, U r) const {
        return (v[size_t(r >> 6)] >> (r & 63)) & 1;
    }
    void open_cursor(TypeCursor61& tc, const TypeSource61& src) const {
        if (src.columns_full) tc.open_columns(src.path, n_, m_, k_, terminal_type_);
        else tc.open_selection(src.path, n_, m_, k_, terminal_type_);
    }
    void validate_type_meta(const TypeMeta61& tm, bool first, U prev_id, U prev_head) const {
        need(tm.id < k_, "rank_closure_type_extent");
        need(tm.freq > 0 && tm.head >= 1 && Big(tm.head) + Big(tm.freq) - 1 <= Big(m_),
             "rank_closure_type_extent");
        if (!first) need(tm.id > prev_id && tm.head > prev_head, "rank_closure_type_order");
    }
    U choose_fanout(U span) const {
        need(span > 0 && cfg_.leaf_span_target > 0, "invalid_control", "span");
        if (span <= cfg_.leaf_span_target) return 1;
        U f = rankcache::divup(span, cfg_.leaf_span_target);
        if (f > cfg_.bucket_fanout) f = cfg_.bucket_fanout;
        need(f >= 2 && f <= cfg_.bucket_fanout, "bucket_fanout_extent");
        return f;
    }
    void temp_cap_check(U add) {
        if (!cfg_.temp_cap_bytes) return;
        if (st_.temp_bytes_written > cfg_.temp_cap_bytes ||
            add > cfg_.temp_cap_bytes - st_.temp_bytes_written) {
            char b[128];
            std::snprintf(b, sizeof b, "bytes=%" PRIu64 " cap=%" PRIu64,
                          st_.temp_bytes_written + add, cfg_.temp_cap_bytes);
            need(false, "temp_cap", b);
        }
    }
    void temp_add_written(U bytes) {
        st_.temp_bytes_written += bytes;
        temp_live_ += bytes;
        if (temp_live_ > st_.temp_peak_bytes) st_.temp_peak_bytes = temp_live_;
    }
    void temp_remove_live(U bytes) {
        need(temp_live_ >= bytes, "temp_extent");
        temp_live_ -= bytes;
    }
    void encode_stream_rec(uint8_t* b, const LeafRec61& r) const {
        rankcache::encode_field(b + 0 * fb_, r.rank, fb_);
        rankcache::encode_field(b + 1 * fb_, r.ordinal, fb_);
        rankcache::encode_field(b + 2 * fb_, r.position, fb_);
        rankcache::encode_field(b + 3 * fb_, r.successor, fb_);
        rankcache::encode_field(b + 4 * fb_, r.type_id, fb_);
    }
    LeafRec61 decode_stream_rec(const uint8_t* b) const {
        LeafRec61 r;
        r.rank = rankcache::decode_field(b + 0 * fb_, fb_);
        r.ordinal = rankcache::decode_field(b + 1 * fb_, fb_);
        r.position = rankcache::decode_field(b + 2 * fb_, fb_);
        r.successor = rankcache::decode_field(b + 3 * fb_, fb_);
        r.type_id = rankcache::decode_field(b + 4 * fb_, fb_);
        return r;
    }
    void route_root(const LeafRec61& rec, std::vector<BucketWriter61>& writers,
                    U bspan, U nb, uint8_t* recbuf) {
        const U ri = rec.rank - 1;
        const U bi = ri / bspan;
        need(bi < nb, "bucket_range_extent");
        encode_stream_rec(recbuf, rec);
        temp_cap_check(stream_rec_bytes_);
        writers[size_t(bi)].append(recbuf, size_t(stream_rec_bytes_));
        temp_add_written(stream_rec_bytes_);
    }
    void setup_geometry(U fb, U group_payload) {
        fb_ = fb;
        rb_ = rankcache::RECORD_FIELDS * fb_;
        rec_per_page_ = rankcache::PAGE_PAYLOAD / rb_;
        need(rec_per_page_ > 0, "build_record_page");
        record_pages_ = rankcache::divup(need_count_, rec_per_page_);
        group_pages_ = rankcache::divup(group_payload_bytes_, rankcache::PAGE_PAYLOAD);
        total_pages_ = record_pages_ + group_pages_;
        file_bytes_ = rankcache::HEADER_BYTES + total_pages_ * rankcache::PAGE_BYTES;
        ifb_ = (m_ < 0xffffffffull && k_ < 0xffffffffull && group_payload < 0xffffffffull)
            ? 4 : 8;
        stride_ = 1;
        rec_entries_ = grp_entries_ = 0;
        grp_off_ = 0;
        index_bytes_ = 0;
        for (;;) {
            rec_entries_ = rankcache::divup(record_pages_, stride_);
            grp_entries_ = rankcache::divup(group_pages_, stride_);
            const U rec_bytes = rec_entries_ * ifb_;
            grp_off_ = ((rankcache::INDEX_BASE + rec_bytes) + 7) / 8 * 8;
            const U grp_bytes = grp_entries_ * 2 * ifb_;
            index_bytes_ = (grp_off_ - rankcache::INDEX_BASE) + grp_bytes;
            if (index_bytes_ <= rankcache::INDEX_AVAIL) break;
            need(stride_ < (U(1) << 30), "index_extent");
            stride_ <<= 1;
        }
        block_bytes_ = stride_ * rankcache::PAGE_PAYLOAD;
        if (cfg_.max_bytes) {
            char db[128];
            std::snprintf(db, sizeof db, "file_bytes=%" PRIu64 " cap=%" PRIu64,
                          file_bytes_, cfg_.max_bytes);
            rankcache::need(file_bytes_ <= cfg_.max_bytes, "cache_cap", db);
        }
        rec_idx_.assign(size_t(rec_entries_), 0);
        grp_idx_type_.assign(size_t(grp_entries_), rankcache::index_sentinel(ifb_));
        grp_idx_off_.assign(size_t(grp_entries_), rankcache::index_sentinel(ifb_));
        rec_page_.assign(size_t(rankcache::PAGE_PAYLOAD), 0);
        grp_page_.assign(size_t(rankcache::PAGE_PAYLOAD), 0);
        rec_first_rank_ = 0;
    }
    void write_canonical_page(U kind, U index, const uint8_t* payload, U used) {
        need(used <= rankcache::PAGE_PAYLOAD, "page_payload_overflow");
        std::vector<uint8_t> out(size_t(rankcache::PAGE_BYTES), 0);
        rankcache::PageHeader ph{};
        std::memcpy(ph.magic, rankcache::PAGE_MAGIC, 8);
        ph.kind = kind;
        ph.index = index;
        ph.payload_bytes = used;
        ph.checksum = 0;
        std::memcpy(out.data(), &ph, sizeof(ph));
        std::memcpy(out.data() + rankcache::PAGE_HEADER_BYTES, payload, size_t(used));
        rankcache::PageHeader c = ph;
        c.checksum = 0;
        const U x = rankcache::fnv1a(&c, sizeof(rankcache::PageHeader));
        const U y = rankcache::fnv1a(out.data() + rankcache::PAGE_HEADER_BYTES,
                                     rankcache::PAGE_PAYLOAD, x);
        ph.checksum = y;
        std::memcpy(out.data(), &ph, sizeof(ph));
        rankcache::pwrite_exact(out_fd_, out.data(), rankcache::PAGE_BYTES,
                                rankcache::HEADER_BYTES + index * rankcache::PAGE_BYTES,
                                "page_write");
    }
    void flush_record_page() {
        need(rec_slot_ > 0 && rec_slot_ <= rec_per_page_, "record_page_overflow");
        const U used = rec_slot_ * rb_;
        write_canonical_page(rankcache::PAGE_KIND_RECORD, rec_page_index_,
                             rec_page_.data(), used);
        if (rec_page_index_ % stride_ == 0) {
            const U b = rec_page_index_ / stride_;
            need(b < rec_entries_, "record_index_extent");
            need(rec_first_rank_ >= 1, "record_index_unfilled");
            rec_idx_[size_t(b)] = rec_first_rank_;
        }
        ++rec_page_index_;
        rec_slot_ = 0;
        rec_first_rank_ = 0;
        std::fill(rec_page_.begin(), rec_page_.end(), 0);
    }
    void emit_record_page(U rank, U ordinal, U position, U successor, U type_id,
                          U plcp, bool plcp_valid) {
        const U sentinel = rankcache::plcp_sentinel(fb_);
        if (rec_slot_ == 0) rec_first_rank_ = rank;
        uint8_t* dst = rec_page_.data() + rec_slot_ * rb_;
        rankcache::encode_field(dst + 0 * fb_, rank, fb_);
        rankcache::encode_field(dst + 1 * fb_, ordinal, fb_);
        rankcache::encode_field(dst + 2 * fb_, position, fb_);
        rankcache::encode_field(dst + 3 * fb_, successor, fb_);
        rankcache::encode_field(dst + 4 * fb_, type_id, fb_);
        rankcache::encode_field(dst + 5 * fb_, plcp_valid ? plcp : sentinel, fb_);
        ++rec_slot_;
        if (rec_slot_ == rec_per_page_) flush_record_page();
    }
    void flush_group_page() {
        need(grp_used_ > 0 && grp_used_ <= rankcache::PAGE_PAYLOAD, "group_page_overflow");
        write_canonical_page(rankcache::PAGE_KIND_GROUP,
                             record_pages_ + grp_page_index_,
                             grp_page_.data(), grp_used_);
        ++grp_page_index_;
        grp_used_ = 0;
        std::fill(grp_page_.begin(), grp_page_.end(), 0);
    }
    void grp_put_bytes(const uint8_t* p, U n) {
        U at = 0;
        while (at < n) {
            if (grp_used_ == rankcache::PAGE_PAYLOAD) flush_group_page();
            const U take = std::min<U>(n - at, rankcache::PAGE_PAYLOAD - grp_used_);
            std::memcpy(grp_page_.data() + grp_used_, p + at, size_t(take));
            grp_used_ += take;
            at += take;
        }
    }
    void grp_put_field(U v) {
        uint8_t b[8] = {0};
        rankcache::encode_field(b, v, fb_);
        grp_put_bytes(b, fb_);
    }
    void advance_group() {
        TypeMeta61 tm;
        if (!gtc_.next(tm)) {
            gt_valid_ = false;
            return;
        }
        validate_type_meta(tm, !have_last_gt_, prev_gt_id_, prev_gt_head_);
        gt_ = tm;
        gt_base_ = next_pow2_59(tm.freq);
        have_last_gt_ = true;
        prev_gt_id_ = tm.id;
        prev_gt_head_ = tm.head;
        gt_valid_ = true;
    }
    void begin_group() {
        need(gt_valid_ && !g_active_, "rank_group_extent");
        need(Big(2) * Big(gt_base_) * sizeof(U) <= Big(cfg_.group_tree_credit_bytes),
             "group_tree_credit",
             bitmap_detail(2 * gt_base_ * sizeof(U), cfg_.group_tree_credit_bytes));
        const U tree_bytes = 2 * gt_base_ * sizeof(U);
        if (tree_bytes > st_.group_tree_peak_bytes) st_.group_tree_peak_bytes = tree_bytes;
        const size_t need_n = size_t(2 * gt_base_);
        if (tree_buf_.size() < need_n) tree_buf_.resize(need_n);
        std::fill(tree_buf_.begin(), tree_buf_.begin() + need_n,
                  rankcache::plcp_sentinel(fb_));
        g_active_ = true;
        g_fill_ = 0;
    }
    void finalize_group() {
        need(gt_valid_ && g_active_ && g_fill_ == gt_.freq, "rank_group_extent");
        const U base = gt_base_;
        const U sentinel = rankcache::plcp_sentinel(fb_);
        for (U i = 0; i < gt_.freq; ++i) {
            const U v = tree_buf_[size_t(base + i)];
            need(v != sentinel && v <= n_, "rank_group_plcp_missing");
        }
        for (U i = gt_.freq; i < base; ++i)
            need(tree_buf_[size_t(base + i)] == sentinel, "rank_group_rmq_padding");
        for (U x = base; x-- > 1;)
            tree_buf_[size_t(x)] = std::min(tree_buf_[size_t(2 * x)],
                                            tree_buf_[size_t(2 * x + 1)]);
        const U off = grp_payload_off_;
        while (next_gidx_ < grp_entries_ &&
               Big(next_gidx_) * Big(block_bytes_) <= Big(off)) {
            grp_idx_type_[size_t(next_gidx_)] = gt_.id;
            grp_idx_off_[size_t(next_gidx_)] = off;
            ++next_gidx_;
        }
        grp_put_field(gt_.id);
        grp_put_field(gt_.head);
        grp_put_field(gt_.freq);
        grp_put_field(base);
        for (U j = 0; j < 2 * base; ++j) grp_put_field(tree_buf_[size_t(j)]);
        grp_payload_off_ += (4 + 2 * base) * fb_;
        need(grp_payload_off_ <= group_payload_bytes_, "group_payload_overflow");
        g_active_ = false;
    }
    void on_record_group(U r, U type_id, U plcp, bool plcp_valid) {
        while (gt_valid_ && r >= gt_.head + gt_.freq) {
            need(g_active_ && g_fill_ == gt_.freq, "rank_group_extent");
            finalize_group();
            advance_group();
        }
        if (gt_valid_ && r >= gt_.head) {
            need(r < gt_.head + gt_.freq, "rank_group_extent");
            if (!g_active_) begin_group();
            need(r == gt_.head + g_fill_, "rank_group_rank_order");
            need(type_id == gt_.id, "rank_group_type_mismatch");
            need(plcp_valid, "rank_group_plcp_missing");
            tree_buf_[size_t(gt_base_ + g_fill_)] = plcp;
            ++g_fill_;
            if (g_fill_ == gt_.freq) {
                finalize_group();
                advance_group();
            }
        }
    }
    void emit_one(const LeafRec61& rec) {
        const U r = rec.rank;
        need(r >= 1 && r <= m_, "rank_record_extent");
        need(!have_prev_record_ || r > prev_rank_, "record_order");
        need(rec.ordinal < m_ && rec.position < n_ && rec.successor <= m_ &&
             rec.type_id < k_, "rank_record_extent");
        U plcp = 0;
        bool plcp_valid = false;
        if (r == 1) {
            plcp = 0;
            plcp_valid = true;
        } else if (have_prev_record_ && prev_rank_ + 1 == r) {
            if (rec.position == prev_position_)
                plcp = n_ - rec.position;
            else
                plcp = raw_.lce(rec.position, prev_position_, st_.raw_lce_calls,
                                st_.raw_lce_bytes);
            plcp_valid = true;
        } else {
            plcp = 0;
            plcp_valid = false;
        }
        need(plcp <= n_, "rank_plcp_extent");
        on_record_group(r, rec.type_id, plcp, plcp_valid);
        emit_record_page(r, rec.ordinal, rec.position, rec.successor, rec.type_id,
                         plcp, plcp_valid);
        prev_rank_ = r;
        prev_position_ = rec.position;
        have_prev_record_ = true;
        ++emitted_;
    }
    void process_range(TempWorkspace61& tw, U lo, U hi, const std::string& path,
                       U file_bytes, U depth) {
        const U span = hi - lo;
        need(span > 0, "bucket_range_extent");
        if (file_bytes == 0) {
            ::unlink(path.c_str());
            return;
        }
        need(file_bytes % stream_rec_bytes_ == 0, "temp_extent");
        if (span > cfg_.leaf_span_target) {
            need(depth < 8, "bucket_depth_extent");
            const U f = choose_fanout(span);
            const U bspan = rankcache::divup(span, f);
            const U nb = rankcache::divup(span, bspan);
            need(Big(nb) * Big(cfg_.bucket_buffer_bytes) <= Big(cfg_.bucket_credit_bytes),
                 "bucket_credit_shortfall",
                 bitmap_detail(nb * cfg_.bucket_buffer_bytes, cfg_.bucket_credit_bytes));
            if (nb * cfg_.bucket_buffer_bytes > st_.bucket_peak_buffer_bytes)
                st_.bucket_peak_buffer_bytes = nb * cfg_.bucket_buffer_bytes;
            std::vector<BucketWriter61> sw;
            sw.resize(size_t(nb));
            std::vector<std::string> spaths;
            spaths.resize(size_t(nb));
            std::vector<U> stot(size_t(nb), 0);
            for (U b = 0; b < nb; ++b) {
                spaths[size_t(b)] = tw.new_file("l", depth + 1, temp_seq_++);
                sw[size_t(b)].open(spaths[size_t(b)], cfg_.bucket_buffer_bytes);
            }
            {
                int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
                need(fd >= 0, "temp_open", path.c_str());
                struct stat stt {};
                need(::fstat(fd, &stt) == 0 && S_ISREG(stt.st_mode) &&
                     U(stt.st_size) == file_bytes, "temp_extent");
                SeqReader r;
                r.begin(fd, 0, file_bytes);
                const U cnt = file_bytes / stream_rec_bytes_;
                uint8_t raw_buf[40];
                for (U i = 0; i < cnt; ++i) {
                    r.read(raw_buf, size_t(stream_rec_bytes_), "temp_read");
                    const LeafRec61 rec = decode_stream_rec(raw_buf);
                    const U ri = rec.rank - 1;
                    need(ri >= lo && ri < hi, "temp_record_range");
                    const U sub = (ri - lo) / bspan;
                    need(sub < nb, "bucket_range_extent");
                    encode_stream_rec(raw_buf, rec);
                    temp_cap_check(stream_rec_bytes_);
                    sw[size_t(sub)].append(raw_buf, size_t(stream_rec_bytes_));
                    temp_add_written(stream_rec_bytes_);
                }
                need(r.remaining() == 0, "temp_extent");
            }
            U sum = 0;
            for (U b = 0; b < nb; ++b) {
                sw[size_t(b)].finish();
                stot[size_t(b)] = sw[size_t(b)].total();
                sum += stot[size_t(b)];
            }
            need(sum == file_bytes, "temp_extent");
            ::unlink(path.c_str());
            temp_remove_live(file_bytes);
            st_.temp_bytes_read += file_bytes;
            for (U b = 0; b < nb; ++b) {
                const U slo = lo + b * bspan;
                const U shi = std::min<U>(hi, slo + bspan);
                process_range(tw, slo, shi, spaths[size_t(b)], stot[size_t(b)], depth + 1);
            }
            return;
        }
        const U leaf_bytes = span * sizeof(LeafRec61);
        if (Big(leaf_bytes) > Big(cfg_.leaf_credit_bytes)) {
            char b[128];
            std::snprintf(b, sizeof b, "bytes=%" PRIu64 " cap=%" PRIu64,
                          leaf_bytes, cfg_.leaf_credit_bytes);
            need(false, "leaf_credit_exceeded", b);
        }
        if (leaf_bytes > st_.leaf_peak_bytes) st_.leaf_peak_bytes = leaf_bytes;
        ++st_.leaf_windows;
        if (span > st_.leaf_max_span) st_.leaf_max_span = span;
        std::vector<LeafRec61> leaf;
        leaf.resize(size_t(span));
        {
            int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
            need(fd >= 0, "temp_open", path.c_str());
            struct stat stt {};
            need(::fstat(fd, &stt) == 0 && S_ISREG(stt.st_mode) &&
                 U(stt.st_size) == file_bytes, "temp_extent");
            SeqReader r;
            r.begin(fd, 0, file_bytes);
            const U cnt = file_bytes / stream_rec_bytes_;
            uint8_t raw_buf[40];
            for (U i = 0; i < cnt; ++i) {
                r.read(raw_buf, size_t(stream_rec_bytes_), "temp_read");
                const LeafRec61 rec = decode_stream_rec(raw_buf);
                const U ri = rec.rank - 1;
                need(ri >= lo && ri < hi, "temp_record_range");
                const U off = ri - lo;
                need(leaf[size_t(off)].rank == 0, "leaf_duplicate_rank");
                need(rec.ordinal < m_ && rec.position < n_ && rec.successor <= m_ &&
                     rec.type_id < k_, "stream_record_extent");
                leaf[size_t(off)] = rec;
            }
            need(r.remaining() == 0, "temp_extent");
        }
        ::unlink(path.c_str());
        temp_remove_live(file_bytes);
        st_.temp_bytes_read += file_bytes;
        for (U off = 0; off < span; ++off)
            if (leaf[size_t(off)].rank) emit_one(leaf[size_t(off)]);
    }
    void finalize_file(bool verify) {
        const double tf = now_s();
        U dg = 1469598103934665603ull;
        std::vector<uint8_t> pg(size_t(rankcache::PAGE_BYTES), 0);
        for (U i = 0; i < total_pages_; ++i) {
            rankcache::pread_exact(out_fd_, pg.data(), rankcache::PAGE_BYTES,
                                   rankcache::HEADER_BYTES + i * rankcache::PAGE_BYTES,
                                   "page_finalize_read");
            rankcache::PageHeader ph{};
            std::memcpy(&ph, pg.data(), sizeof(ph));
            need(std::memcmp(ph.magic, rankcache::PAGE_MAGIC, 8) == 0, "page_magic");
            need(ph.index == i, "page_index");
            need(ph.kind == (i < record_pages_ ? rankcache::PAGE_KIND_RECORD
                                               : rankcache::PAGE_KIND_GROUP),
                 "page_kind");
            U want = 0;
            if (i < record_pages_) {
                const U base = i * rec_per_page_;
                const U cnt = std::min<U>(rec_per_page_, need_count_ - base);
                want = cnt * rb_;
            } else {
                const U gp = i - record_pages_;
                const U base = gp * rankcache::PAGE_PAYLOAD;
                want = std::min<U>(rankcache::PAGE_PAYLOAD, group_payload_bytes_ - base);
            }
            need(ph.payload_bytes == want, "page_payload_bytes");
            rankcache::PageHeader c2 = ph;
            c2.checksum = 0;
            const U x = rankcache::fnv1a(&c2, sizeof(rankcache::PageHeader));
            const U y = rankcache::fnv1a(pg.data() + rankcache::PAGE_HEADER_BYTES,
                                         rankcache::PAGE_PAYLOAD, x);
            need(y == ph.checksum, "page_checksum");
            dg = rankcache::fnv1a(pg.data(), rankcache::PAGE_BYTES, dg);
            st_.finalize_read_bytes += rankcache::PAGE_BYTES;
            ++st_.finalize_verified_pages;
        }
        digest_ = dg;
        build_header(dg);
        struct stat stt {};
        need(::fstat(out_fd_, &stt) == 0 && U(stt.st_size) == file_bytes_,
             "cache_final_extent");
        ::close(out_fd_);
        out_fd_ = -1;
        st_.finalize_s = now_s() - tf;
        if (verify) {
            rankcache::Config vc;
            vc.verify_digest = true;
            vc.cache_pages = 8;
            vc.shared_mode = true;
            rankcache::Reader rd(out_path_, vc);
            rd.verify_all();
        }
        finished_ = true;
    }
    void build_header(U digest) {
        rankcache::CacheHeader h{};
        std::memcpy(h.magic, rankcache::CACHE_MAGIC, 8);
        h.version = rankcache::CACHE_VERSION;
        h.page_bytes = rankcache::PAGE_BYTES;
        h.header_bytes = rankcache::HEADER_BYTES;
        h.field_bytes = fb_;
        h.record_bytes = rb_;
        h.records = need_count_;
        h.record_pages = record_pages_;
        h.groups = group_count_;
        h.group_payload_bytes = group_payload_bytes_;
        h.group_pages = group_pages_;
        h.n = n_; h.m = m_; h.k = k_; h.terminal_type = terminal_type_;
        h.digest = digest;
        h.checksum = 0;
        h.index_stride = stride_;
        h.record_index_entries = rec_entries_;
        h.group_index_entries = grp_entries_;
        h.record_index_offset = rankcache::INDEX_BASE;
        h.group_index_offset = grp_off_;
        h.index_field_bytes = ifb_;
        std::vector<uint8_t> hregion(size_t(rankcache::HEADER_BYTES), 0);
        std::memcpy(hregion.data(), &h, sizeof(rankcache::CacheHeader));
        for (U b = 0; b < rec_entries_; ++b) {
            need(rec_idx_[size_t(b)] >= 1, "record_index_unfilled");
            rankcache::encode_field(hregion.data() + rankcache::INDEX_BASE + b * ifb_,
                                    rec_idx_[size_t(b)], ifb_);
        }
        for (U b = 0; b < grp_entries_; ++b) {
            uint8_t* dst = hregion.data() + grp_off_ + b * 2 * ifb_;
            rankcache::encode_field(dst, grp_idx_type_[size_t(b)], ifb_);
            rankcache::encode_field(dst + ifb_, grp_idx_off_[size_t(b)], ifb_);
        }
        rankcache::CacheHeader c = h;
        c.checksum = 0;
        std::memcpy(hregion.data(), &c, sizeof(rankcache::CacheHeader));
        const U checksum = rankcache::fnv1a(hregion.data(), rankcache::HEADER_BYTES);
        c.checksum = checksum;
        std::memcpy(hregion.data(), &c, sizeof(rankcache::CacheHeader));
        rankcache::pwrite_exact(out_fd_, hregion.data(), rankcache::HEADER_BYTES, 0,
                                "cache_header_write");
        st_.digest = digest;
    }

    StreamWriteConfig61 cfg_{};
    StreamWriteStats61 st_{};
    U n_ = 0, m_ = 0, k_ = 0, terminal_type_ = 0;
    U need_count_ = 0, group_count_ = 0, group_payload_bytes_ = 0;
    U fb_ = 0, rb_ = 0, stream_rec_bytes_ = 0, rec_per_page_ = 0;
    U record_pages_ = 0, group_pages_ = 0, total_pages_ = 0, file_bytes_ = 0;
    U ifb_ = 0, stride_ = 0, rec_entries_ = 0, grp_entries_ = 0;
    U grp_off_ = 0, index_bytes_ = 0, block_bytes_ = 0, digest_ = 0;
    std::string out_path_;
    int out_fd_ = -1;
    bool finished_ = false;
    std::vector<uint8_t> rec_page_, grp_page_;
    std::vector<U> rec_idx_, grp_idx_type_, grp_idx_off_;
    U rec_slot_ = 0, rec_first_rank_ = 0, rec_page_index_ = 0;
    U grp_used_ = 0, grp_page_index_ = 0, grp_payload_off_ = 0, next_gidx_ = 0;
    U emitted_ = 0, temp_live_ = 0, temp_seq_ = 0;
    bool have_prev_record_ = false;
    U prev_rank_ = 0, prev_position_ = 0;
    TypeCursor61 gtc_;
    TypeMeta61 gt_;
    bool gt_valid_ = false, g_active_ = false, have_last_gt_ = false;
    U gt_base_ = 0, g_fill_ = 0, prev_gt_id_ = 0, prev_gt_head_ = 0;
    std::vector<U> tree_buf_;
    RawPageCache61 raw_;
};

} // namespace online59
