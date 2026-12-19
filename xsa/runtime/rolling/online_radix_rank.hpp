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

} // namespace online59
