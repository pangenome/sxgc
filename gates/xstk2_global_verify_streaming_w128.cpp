// W128 streaming / bounded independent XSTK2 global order verifier (gate-only;
// never product code).
//
// Standalone from xsa/src.  It parses an XSTK2 v2 container directly through
// bounded `pread` blocks and verifies the same certificate as the W119/W122/W126
// verifier (`gates/xstk2_global_verify_w119.cpp`), with NO whole-N arrays in
// RAM:
//
//   * docs / token_starts tables vs the accepted Tier-1 token-count table
//     (streamed rows, streamed token_counts SHA-256);
//   * C table + wavelet rank-block / zeros / padding invariants (streamed
//     level blocks, no member mmap);
//   * inverse 17-level wavelet-matrix decode -> BWT in external scratch
//     (3-byte symbols, ping-pong files, bounded per-chunk buffers);
//   * BWT histogram vs C table + external LF construction (per-symbol global
//     rank in one sequential pass; variable-width 3..5 B rows);
//   * LF single-cycle traversal from the TERM row over a bounded block cache
//     (`pread` blocks + explicit user-space cache charged to the credit):
//     reconstructs the global sequence digest S[0..n-1] (4-byte LE SHA-256),
//     checks every SA sample against the LF cycle (member 34 via bounded
//     preads), checks the n-cycle / closure, and streams the rank->position
//     mapping into rank-range bucket files (bounded buffered appends) plus the
//     reversed sequence Q in 3-byte symbols;
//   * reconstructed sequence vs the accepted Tier-1 17-bit token stream +
//     SEP/doc + TERM in a separate reverse-Q streaming comparison;
//   * SA-sample order certificate (consecutive sampled ranks) and full
//     adjacent-rank strict-order + lcp-summary certificate on Q through
//     per-thread bounded block caches (`pread` blocks);
//   * independent reconstructed-S binding: while the LF/Q traversal streams
//     reconstructed S, pack content token ids into the oracle's 17-bit
//     LSB-first token-id stream digest (SEP/TERM skipped; SEP-after-every-doc
//     and TERM-last tiling checked against the token_counts array) and compare
//     it to a provided oracle meta/expected `token_id_stream_sha256` and
//     `token_counts_sha256`.
//
// Certificate fields and all deterministic values/hashes are identical to the
// W119/W122/W126 verifier; only timings/peak-RSS differ and extra additive
// fields (`certificate_version`, `certificate_scope`, `reconstructed_s_binding`,
// `reconstructed_s_digest`, `matches_oracle_token_stream`,
// `tier1_stream_comparison`, `lf_cycle_check`, `streaming` keys) are clearly
// versioned as certificate v2.  The pre-existing `bwt_inversion` and `lf`
// objects keep their exact W119/W128 shape in full mode.
//
// 1 TB options (gate-only; default `--certificate-scope full` is unchanged):
//
//   * `--cycle-check orbit` (default) replaces the N/8 permutation bitmap with
//     an O(1) LF orbit-length check from the TERM row.  The LF build already
//     proves LF is a bijection (histogram == C table, per-symbol ranks in
//     disjoint contiguous C intervals), so the orbit from row n-1 has length n
//     iff LF is one n-cycle.  Early return to the TERM row before n steps or
//     non-closure at n steps refuses with `W128_VERIFIER_LF_ORBIT_REFUSED`.
//     `--cycle-check bitmap` keeps the legacy N/8 bitmap path (`permutation_bitmap`
//     charge) for exact legacy accounting/field compatibility.
//   * `--certificate-scope order-lite` skips the `8N` rank-range bucket files,
//     the `positions` map and the all-(N-1) adjacent-rank/LCP certificate.
//     Delta vs full W128 (1 TB): scratch peak drops from `16N = 3.922 TB` to
//     `8N = 1.961 TB` (BWT 3N + LF 5N during LF build; LF 5N + Q 3N during
//     traversal); wall no longer pays the full-order certificate (~1.7e5 s at
//     100 GB x10 optimistic) but the single-threaded LF orbit walk still
//     projects >24 h at 1 TB (~4.8 days at 100 GB calibrated miss cost; NVMe
//     miss risk under a 512 GiB cgroup is uncalibrated).  Retained: docs/C/
//     wavelet invariants, external BWT decode, LF build + orbit cycle check,
//     reconstructed-S oracle digest binding, all 1/64 SA samples against the
//     LF cycle, and the sample-order certificate on Q.  order-lite requires
//     an oracle binding (`--oracle-meta` or the two oracle digest flags);
//     missing/invalid binding refuses `W128_VERIFIER_ORACLE_BINDING_REFUSED`,
//     digest mismatch refuses `W128_VERIFIER_ORACLE_DIGEST_MISMATCH`, invalid
//     scope/flag combinations refuse `W128_VERIFIER_SCOPE_REFUSED`.
//
// Memory: all working buffers and block caches are explicitly charged to
// `--credit-bytes` (default 24 GiB, inside the <= 32 GiB verifier stage-credit
// intent); exceeding the credit refuses fail-closed with
// `W128_VERIFIER_CREDIT_REFUSED`.  No mmap of container/scratch data is used,
// so process RSS is bounded by the charged credit, independent of N.
//
// Scratch: external BWT/LF/Q/bucket extents live under `--scratch-dir`
// (required; nvme scratch, never /tmp for gate runs) and are unlinked on exit.
//
// Build: g++ -O3 -std=c++20 gates/xstk2_global_verify_streaming_w128.cpp \
//          -lcrypto -pthread -o verify_streaming

#include <algorithm>
#include <atomic>
#include <cctype>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <numeric>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <thread>
#include <unistd.h>
#include <vector>

#include <openssl/sha.h>

using std::string;
using std::vector;
using u8 = uint8_t;
using u32 = uint32_t;
using u64 = uint64_t;

static constexpr u32 SEP = 100278;
static constexpr u32 TERM = 100279;
static constexpr u32 ALPHABET = 100280;
static constexpr u32 LEVELS = 17;
static constexpr u32 RANK_BLOCK = 512;
static constexpr u32 SA_STRIDE = 64;
static constexpr u64 HEADER_BYTES = 560;
static constexpr u64 MEMBER_ENTRY_BYTES = 72;
static constexpr u32 CACHE_BLOCK = 4096;
static constexpr u32 DECODE_CHUNK_BITS = 1u << 18;  // multiple of 512
static constexpr u32 LUT_BITS = 20;

static void need(bool ok, const string& why) {
    if (!ok) throw std::runtime_error(why);
}

static double now_s() {
    using namespace std::chrono;
    return duration_cast<duration<double>>(steady_clock::now().time_since_epoch()).count();
}

static u64 proc_status_kb(const char* key) {
    std::ifstream f("/proc/self/status");
    string line;
    size_t klen = std::strlen(key);
    while (std::getline(f, line)) {
        if (line.compare(0, klen, key) == 0) {
            const char* p = line.c_str() + klen;
            while (*p == ' ' || *p == '\t') ++p;
            return std::strtoull(p, nullptr, 10);
        }
    }
    return 0;
}

static inline u32 ld32(const u8* p) {
    u32 v;
    std::memcpy(&v, p, 4);
    return v;
}
static inline u64 ld64(const u8* p) {
    u64 v;
    std::memcpy(&v, p, 8);
    return v;
}
static inline u64 pc64(u64 x) { return static_cast<u64>(__builtin_popcountll(x)); }

static inline u64 load_le(const u8* p, u32 width) {
    u64 v = 0;
    for (u32 i = 0; i < width; ++i) v |= u64(p[i]) << (8 * i);
    return v;
}
static inline void store_le(u8* p, u64 v, u32 width) {
    for (u32 i = 0; i < width; ++i) p[i] = u8(v >> (8 * i));
}

static string hex32(const u8* d) {
    static const char* H = "0123456789abcdef";
    string s;
    s.resize(64);
    for (int i = 0; i < 32; ++i) {
        s[2 * i] = H[d[i] >> 4];
        s[2 * i + 1] = H[d[i] & 15];
    }
    return s;
}

static u32 bytes_for_value(u64 maxval) {
    u32 w = 1;
    while ((maxval >> (8 * w)) != 0) ++w;
    return w;
}

static u32 bit_length(u64 v) {
    u32 n = 0;
    while (v) { ++n; v >>= 1; }
    return n;
}

static void pread_exact(int fd, u8* dst, u64 len, u64 off, const string& what) {
    u64 done = 0;
    while (done < len) {
        ssize_t r = ::pread(fd, dst + done, static_cast<size_t>(std::min<u64>(len - done, 1u << 30)),
                            static_cast<off_t>(off + done));
        if (r < 0) {
            if (errno == EINTR) continue;
            throw std::runtime_error("pread failed: " + what + ": " + std::strerror(errno));
        }
        if (r == 0) throw std::runtime_error("short pread: " + what);
        done += static_cast<u64>(r);
    }
}
static void pwrite_exact(int fd, const u8* src, u64 len, u64 off, const string& what) {
    u64 done = 0;
    while (done < len) {
        ssize_t r = ::pwrite(fd, src + done,
                            static_cast<size_t>(std::min<u64>(len - done, 1u << 30)),
                            static_cast<off_t>(off + done));
        if (r < 0) {
            if (errno == EINTR) continue;
            throw std::runtime_error("pwrite failed: " + what + ": " + std::strerror(errno));
        }
        if (r == 0) throw std::runtime_error("short pwrite: " + what);
        done += static_cast<u64>(r);
    }
}

// ---------------------------------------------------------------- memory budget

struct Budget {
    u64 limit = 0;
    u64 cur = 0;
    u64 peak = 0;
    void charge(u64 n, const char* what) {
        if (n > limit || cur > limit - n) {
            throw std::runtime_error(string("W128_VERIFIER_CREDIT_REFUSED what=") + what +
                                     " need=" + std::to_string(n) + " cur=" + std::to_string(cur) +
                                     " limit=" + std::to_string(limit));
        }
        cur += n;
        if (cur > peak) peak = cur;
    }
    void release(u64 n) {
        need(n <= cur, "budget release underflow");
        cur -= n;
    }
};

// ---------------------------------------------------------------- LF cycle check

enum class CycleCheckMode { Orbit, Bitmap };

// LF construction proves LF is a bijection (each row writes C[sym]+rank[sym] and
// the BWT histogram equals C, so every value in [0,n) is used exactly once).
// Therefore the orbit from the TERM row (row n-1) has length n iff LF is a
// single n-cycle.  Orbit mode needs O(1) memory; bitmap mode keeps the legacy
// N/8 visited-rows allocation for exact accounting compatibility.
struct SingleCycleGuard {
    CycleCheckMode mode = CycleCheckMode::Orbit;
    u64 n = 0;
    u64 start = 0;
    u64 steps = 0;
    vector<u8> bitmap;
    u64 bitmap_bytes_ = 0;

    void init(CycleCheckMode m, u64 n_, Budget& budget) {
        mode = m;
        n = n_;
        start = n_ - 1;
        steps = 0;
        if (mode == CycleCheckMode::Bitmap) {
            bitmap_bytes_ = (n + 7) / 8;
            bitmap.assign(bitmap_bytes_, 0);
            budget.charge(bitmap.capacity(), "permutation_bitmap");
        }
    }
    inline u64 step(u64 row, u64 lfval) {
        ++steps;
        const u64 next = lfval;
        if (mode == CycleCheckMode::Bitmap) {
            u8& bm = bitmap[row >> 3];
            u8 mask = static_cast<u8>(1u << (row & 7));
            need((bm & mask) == 0, "LF cycle revisited a row (not a single n-cycle)");
            bm |= mask;
            if (steps == n) need(next == start, "LF cycle does not close at TERM row");
            return next;
        }
        if (steps == n) {
            if (next != start) {
                throw std::runtime_error(
                    "W128_VERIFIER_LF_ORBIT_REFUSED reason=not_closed_at_n start=" +
                    std::to_string(start) + " next=" + std::to_string(next) +
                    " steps=" + std::to_string(steps));
            }
        } else if (next == start) {
            throw std::runtime_error(
                "W128_VERIFIER_LF_ORBIT_REFUSED reason=early_return step=" +
                std::to_string(steps) + " start=" + std::to_string(start));
        }
        return next;
    }
    void finish() const {
        if (steps != n) {
            throw std::runtime_error("W128_VERIFIER_LF_ORBIT_REFUSED reason=step_count steps=" +
                                     std::to_string(steps) + " n=" + std::to_string(n));
        }
        if (mode == CycleCheckMode::Bitmap) {
            u64 visited = 0;
            for (u64 i = 0; i < n; ++i) {
                if (bitmap[i >> 3] & (1u << (i & 7))) ++visited;
            }
            need(visited == n, "LF cycle did not visit all rows (not a single n-cycle)");
        }
    }
    u64 bitmap_bytes() const { return bitmap_bytes_; }
    void destroy(Budget& budget) {
        if (bitmap_bytes_) {
            vector<u8>().swap(bitmap);
            budget.release(bitmap_bytes_);
            bitmap_bytes_ = 0;
        }
    }
};

// ---------------------------------------------------------------- reconstructed S stream

// Streamed token_counts reader (bounded pread block cache; no whole-docs array).
struct CountsReader {
    int fd = -1;
    u64 docs = 0;
    static constexpr u64 BLK = 1u << 18;
    vector<u8> raw;
    u64 base = 0, len = 0;
    void init(const string& path, u64 docs_) {
        docs = docs_;
        fd = ::open(path.c_str(), O_RDONLY);
        need(fd >= 0, "open counts failed: " + path);
        struct stat st {};
        need(::fstat(fd, &st) == 0, "fstat counts failed");
        need(static_cast<u64>(st.st_size) == docs * 4, "token_counts extent != 4*doc_count");
        raw.resize(BLK * 4);
        base = 0;
        len = 0;
    }
    inline u32 get(u64 i) {
        need(i < docs, "counts index out of range");
        if (i < base || i >= base + len) {
            base = (i / BLK) * BLK;
            len = std::min<u64>(BLK, docs - base);
            pread_exact(fd, raw.data(), len * 4, base * 4, "counts read");
        }
        return ld32(raw.data() + (i - base) * 4);
    }
    u64 bytes() const { return raw.capacity(); }
    void destroy() {
        if (fd >= 0) ::close(fd);
        fd = -1;
        vector<u8>().swap(raw);
    }
};

// SEP-after-every-doc / TERM-last tiling state machine over reconstructed S.
struct DocTiler {
    CountsReader* rd = nullptr;
    const vector<u32>* vc = nullptr;
    u64 docs = 0;
    u64 doc_idx = 0, doc_left = 0;
    u64 content_seen = 0, sep_seen = 0;
    bool term_seen = false;

    inline u32 get(u64 i) const { return rd ? rd->get(i) : (*vc)[i]; }
    void init_reader(CountsReader* r, u64 docs_) {
        rd = r; vc = nullptr; docs = docs_;
        doc_idx = 0; content_seen = 0; sep_seen = 0; term_seen = false;
        doc_left = docs > 0 ? get(0) : 0;
    }
    void init_vec(const vector<u32>* v) {
        rd = nullptr; vc = v; docs = v->size();
        doc_idx = 0; content_seen = 0; sep_seen = 0; term_seen = false;
        doc_left = docs > 0 ? get(0) : 0;
    }
    // Returns true when sym is a content token id (< SEP).
    inline bool put(u64 t, u64 n, u32 sym) {
        if (term_seen) {
            throw std::runtime_error("W128_VERIFIER_S_TILING_REFUSED reason=symbol_after_term step=" +
                                     std::to_string(t) + " sym=" + std::to_string(sym));
        }
        if (sym == TERM) {
            if (!(t + 1 == n && doc_idx == docs && doc_left == 0)) {
                throw std::runtime_error(
                    "W128_VERIFIER_S_TILING_REFUSED reason=term_not_last_or_docs_incomplete step=" +
                    std::to_string(t) + " doc_idx=" + std::to_string(doc_idx) +
                    " docs=" + std::to_string(docs));
            }
            term_seen = true;
            return false;
        }
        if (sym == SEP) {
            if (!(doc_idx < docs && doc_left == 0)) {
                throw std::runtime_error(
                    "W128_VERIFIER_S_TILING_REFUSED reason=sep_before_doc_complete step=" +
                    std::to_string(t) + " doc_idx=" + std::to_string(doc_idx) +
                    " doc_left=" + std::to_string(doc_left));
            }
            ++sep_seen;
            ++doc_idx;
            if (doc_idx < docs) doc_left = get(doc_idx);
            return false;
        }
        if (!(doc_idx < docs && doc_left > 0)) {
            throw std::runtime_error(
                "W128_VERIFIER_S_TILING_REFUSED reason=content_outside_doc step=" +
                std::to_string(t) + " doc_idx=" + std::to_string(doc_idx) +
                " doc_left=" + std::to_string(doc_left));
        }
        --doc_left;
        ++content_seen;
        return true;
    }
    void finish(u64 want_tokens) const {
        need(term_seen, "W128_VERIFIER_S_TILING_REFUSED reason=missing_term");
        need(doc_idx == docs && doc_left == 0,
             "W128_VERIFIER_S_TILING_REFUSED reason=docs_incomplete doc_idx=" +
                 std::to_string(doc_idx) + " docs=" + std::to_string(docs));
        need(sep_seen == docs, "W128_VERIFIER_S_TILING_REFUSED reason=sep_count seen=" +
                                    std::to_string(sep_seen) + " docs=" + std::to_string(docs));
        need(content_seen == want_tokens,
             "W128_VERIFIER_S_TILING_REFUSED reason=content_count seen=" +
                 std::to_string(content_seen) + " expected=" + std::to_string(want_tokens));
    }
};

// Oracle token_id_stream_sha256 scheme: content token ids (0..=100277) packed
// LSB-first as 17-bit fields in document order; SEP/TERM are not in the stream;
// the final partial byte is zero-padded (identical to gates/token_space_stream_oracle_w123.py).
struct TokenStreamHasher {
    SHA256_CTX ctx;
    vector<u8> buf;
    u64 len = 0, acc = 0;
    u32 bits = 0;
    void init() {
        SHA256_Init(&ctx);
        buf.assign(1u << 20, 0);
        len = 0;
        acc = 0;
        bits = 0;
    }
    inline void put(u32 id) {
        acc |= (u64(id) & 0x1FFFFu) << bits;
        bits += 17;
        while (bits >= 8) {
            buf[len++] = static_cast<u8>(acc & 0xFFu);
            acc >>= 8;
            bits -= 8;
            if (len == buf.size()) {
                SHA256_Update(&ctx, buf.data(), static_cast<size_t>(len));
                len = 0;
            }
        }
    }
    string finish() {
        if (len) {
            SHA256_Update(&ctx, buf.data(), static_cast<size_t>(len));
            len = 0;
        }
        if (bits) {
            u8 b = static_cast<u8>(acc & 0xFFu);
            SHA256_Update(&ctx, &b, 1);
            acc = 0;
            bits = 0;
        }
        u8 d[32];
        SHA256_Final(d, &ctx);
        return hex32(d);
    }
    u64 bytes() const { return buf.capacity(); }
    void destroy() { vector<u8>().swap(buf); }
};

// ---------------------------------------------------------------- scratch files

struct ScratchTracker {
    string dir;
    bool keep = false;
    u64 live_bytes = 0;
    u64 peak_bytes = 0;
    u32 serial = 0;
    void note_size_delta(u64 old_sz, u64 new_sz) {
        if (new_sz >= old_sz) live_bytes += (new_sz - old_sz);
        else live_bytes -= (old_sz - new_sz);
        if (live_bytes > peak_bytes) peak_bytes = live_bytes;
    }
};

struct ScratchFile {
    ScratchTracker* tr = nullptr;
    string path;
    int fd = -1;
    u64 size = 0;
    bool alive = false;
    ScratchFile() = default;
    ScratchFile(const ScratchFile&) = delete;
    ScratchFile& operator=(const ScratchFile&) = delete;
    ~ScratchFile() { remove(); }
    int create(ScratchTracker& t, const string& tag) {
        tr = &t;
        path = t.dir + "/w128_" + std::to_string(::getpid()) + "_" + std::to_string(t.serial++) + "_" + tag + ".bin";
        fd = ::open(path.c_str(), O_RDWR | O_CREAT | O_EXCL, 0600);
        need(fd >= 0, "scratch create failed: " + path + ": " + std::strerror(errno));
        alive = true;
        size = 0;
        return fd;
    }
    void grow_to(u64 new_size) {
        need(alive, "scratch file not alive");
        if (new_size > size) {
            need(::ftruncate(fd, static_cast<off_t>(new_size)) == 0,
                 "ftruncate failed: " + path + ": " + std::strerror(errno));
            tr->note_size_delta(size, new_size);
            size = new_size;
        }
    }
    void write_at(u64 off, const u8* data, u64 len) {
        if (len == 0) return;
        if (off + len > size) {
            need(::ftruncate(fd, static_cast<off_t>(off + len)) == 0,
                 "ftruncate failed: " + path + ": " + std::strerror(errno));
            tr->note_size_delta(size, off + len);
            size = off + len;
        }
        pwrite_exact(fd, data, len, off, "scratch write " + path);
    }
    void read_at(u64 off, u8* data, u64 len) const {
        if (len == 0) return;
        need(off + len <= size, "scratch read beyond size: " + path);
        pread_exact(fd, data, len, off, "scratch read " + path);
    }
    void remove() {
        if (!alive) return;
        ::close(fd);
        if (!tr->keep) ::unlink(path.c_str());
        tr->note_size_delta(size, 0);
        alive = false;
        fd = -1;
        size = 0;
    }
};

// ---------------------------------------------------------------- bounded block cache

struct BlockCache {
    u64 slots = 0;
    u64 alloc_bytes = 0;
    u64 hits = 0;
    u64 misses = 0;
    u64* tags = nullptr;
    u8* data = nullptr;
    int fd = -1;
    u64 file_bytes = 0;

    void init(int fd_, u64 file_bytes_, u64 budget_bytes, Budget& budget, const char* what) {
        fd = fd_;
        file_bytes = file_bytes_;
        u64 file_blocks = (file_bytes + CACHE_BLOCK - 1) / CACHE_BLOCK;
        if (file_blocks == 0) file_blocks = 1;
        u64 slot_bytes = 8 + CACHE_BLOCK;  // tag + block
        u64 want_slots = budget_bytes / slot_bytes;
        if (want_slots < 1) want_slots = 1;
        slots = std::min(want_slots, file_blocks);
        // one anonymous mapping: tags[slots] then aligned data[slots*CACHE_BLOCK]
        u64 tag_area = slots * 8;
        u64 data_off = (tag_area + 63) & ~u64(63);
        alloc_bytes = data_off + slots * CACHE_BLOCK;
        budget.charge(alloc_bytes, what);
        void* m = ::mmap(nullptr, static_cast<size_t>(alloc_bytes), PROT_READ | PROT_WRITE,
                         MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (m == MAP_FAILED) {
            budget.release(alloc_bytes);
            alloc_bytes = 0;
            throw std::runtime_error("cache mmap failed");
        }
        u8* base = static_cast<u8*>(m);
        tags = reinterpret_cast<u64*>(base);
        data = base + data_off;
        for (u64 i = 0; i < slots; ++i) tags[i] = 0;
    }
    void destroy(Budget& budget) {
        if (tags) {
            ::munmap(tags, static_cast<size_t>(alloc_bytes));
            budget.release(alloc_bytes);
            tags = nullptr;
            data = nullptr;
            slots = 0;
            alloc_bytes = 0;
        }
    }
    inline const u8* fetch_block(u64 blk) {
        u64 slot = blk % slots;
        if (tags[slot] != blk + 1) {
            u64 off = blk * CACHE_BLOCK;
            u64 avail = (off < file_bytes) ? std::min<u64>(CACHE_BLOCK, file_bytes - off) : 0;
            u8* dst = data + slot * CACHE_BLOCK;
            if (avail) {
                ssize_t r = ::pread(fd, dst, static_cast<size_t>(avail), static_cast<off_t>(off));
                need(r == static_cast<ssize_t>(avail), "cache pread failed");
            }
            if (avail < CACHE_BLOCK) std::memset(dst + avail, 0, CACHE_BLOCK - avail);
            tags[slot] = blk + 1;
            ++misses;
        } else {
            ++hits;
        }
        return data + slot * CACHE_BLOCK;
    }
    inline u64 elem(u64 idx, u32 width) {
        u64 off = idx * width;
        u64 blk = off / CACHE_BLOCK;
        u32 inb = static_cast<u32>(off % CACHE_BLOCK);
        if (inb + width <= CACHE_BLOCK) {
            return load_le(fetch_block(blk) + inb, width);
        }
        u64 v = 0;
        for (u32 i = 0; i < width; ++i) {
            u64 o = off + i;
            const u8* p = fetch_block(o / CACHE_BLOCK) + (o % CACHE_BLOCK);
            v |= u64(*p) << (8 * i);
        }
        return v;
    }
};

// ---------------------------------------------------------------- container

struct Member {
    u32 id = 0;
    u32 codec = 0;
    u64 off = 0;
    u64 bytes = 0;
    u64 count = 0;
};

struct Container {
    int fd = -1;
    u64 file_len = 0;
    u64 n = 0, docs = 0, tokens = 0, seps = 0, terms = 0;
    u32 policy_id = 0, input_mode = 0;
    u8 logical_sha[32] = {};
    u8 identity[11][32] = {};
    std::map<u32, Member> members;

    void open(const string& path) {
        fd = ::open(path.c_str(), O_RDONLY);
        need(fd >= 0, "open failed: " + path);
        struct stat st {};
        need(::fstat(fd, &st) == 0, "fstat failed: " + path);
        file_len = static_cast<u64>(st.st_size);
        need(file_len >= HEADER_BYTES, "container shorter than 560 B");
        u8 hdr[HEADER_BYTES];
        pread_exact(fd, hdr, HEADER_BYTES, 0, "container header");
        need(std::memcmp(hdr, "XSTK2\0\0\0", 8) == 0, "bad XSTK2 magic");
        need(ld32(hdr + 8) == 2, "format_version != 2");
        need(ld32(hdr + 12) == 0, "flags != 0");
        need(ld32(hdr + 16) == 560, "header_bytes != 560");
        need(ld32(hdr + 20) == 72, "member_entry_bytes != 72");
        need(ld64(hdr + 24) == file_len, "file_bytes mismatch");
        docs = ld64(hdr + 100);
        tokens = ld64(hdr + 108);
        n = ld64(hdr + 116);
        seps = ld64(hdr + 124);
        terms = ld64(hdr + 132);
        policy_id = ld32(hdr + 84);
        input_mode = ld32(hdr + 96);
        need(ld32(hdr + 48) == 100278 && ld32(hdr + 60) == SEP && ld32(hdr + 64) == TERM &&
                 ld32(hdr + 68) == ALPHABET,
             "alphabet header fields mismatch");
        need(ld32(hdr + 72) == LEVELS && ld32(hdr + 76) == RANK_BLOCK && ld32(hdr + 80) == SA_STRIDE,
             "codec header fields mismatch");
        need(terms == 1 && seps == docs && n == tokens + docs + 1, "global count invariants");
        for (int i = 0; i < 11; ++i) std::memcpy(identity[i], hdr + 148 + 32 * i, 32);
        std::memcpy(logical_sha, identity[10], 32);
        u64 dir_off = ld64(hdr + 32);
        u32 cnt = ld32(hdr + 40);
        u64 dir_bytes = u64(cnt) * MEMBER_ENTRY_BYTES;
        need(dir_off <= file_len && dir_bytes <= file_len - dir_off &&
                 dir_off + dir_bytes + 72 == file_len,
             "directory/footer extent");
        vector<u8> dir(dir_bytes);
        if (dir_bytes) pread_exact(fd, dir.data(), dir_bytes, dir_off, "directory");
        for (u32 i = 0; i < cnt; ++i) {
            const u8* e = dir.data() + i * MEMBER_ENTRY_BYTES;
            Member mb;
            mb.id = ld32(e);
            mb.codec = ld32(e + 4);
            mb.off = ld64(e + 16);
            mb.bytes = ld64(e + 24);
            mb.count = ld64(e + 32);
            need(mb.off <= dir_off && mb.bytes <= dir_off - mb.off, "member extent");
            members[mb.id] = mb;
        }
    }
    const Member& member(u32 id) const {
        auto it = members.find(id);
        need(it != members.end(), "missing member " + std::to_string(id));
        return it->second;
    }
    ~Container() {
        if (fd >= 0) ::close(fd);
    }
};

// ---------------------------------------------------------------- docs tables

struct DocTables {
    bool docs_ok = false, starts_ok = false;
    string token_counts_sha;
};

static DocTables verify_docs_tables(const Container& c, const string& counts_path) {
    DocTables out;
    int cfd = ::open(counts_path.c_str(), O_RDONLY);
    need(cfd >= 0, "open counts failed: " + counts_path);
    struct stat st {};
    need(::fstat(cfd, &st) == 0, "fstat counts failed");
    u64 clen = static_cast<u64>(st.st_size);
    need(clen == c.docs * 4, "token_counts extent != 4*doc_count");

    SHA256_CTX ctx;
    SHA256_Init(&ctx);

    const Member& dm = c.member(2);
    need(dm.bytes == 32 + c.docs * 16, "docs member extent");
    u8 dh[32];
    pread_exact(c.fd, dh, 32, dm.off, "docs header");
    need(std::memcmp(dh, "XSTD2\0\0\0", 8) == 0, "docs magic");
    need(ld32(dh + 8) == 2 && ld32(dh + 12) == 16, "docs header");
    need(ld64(dh + 16) == c.docs && ld64(dh + 24) == c.tokens, "docs header counts");

    const Member& sm = c.member(3);
    need(sm.bytes == 32 + c.docs * 16, "token_starts member extent");
    u8 sh[32];
    pread_exact(c.fd, sh, 32, sm.off, "token_starts header");
    need(std::memcmp(sh, "XSTT2\0\0\0", 8) == 0, "token_starts magic");
    need(ld32(sh + 8) == 2 && ld32(sh + 12) == 16, "token_starts header");
    need(ld64(sh + 16) == c.docs && ld64(sh + 24) == c.tokens, "token_starts header counts");

    u64 expect_first = 0;
    u64 sum = 0;
    bool dok = true, sok = true;
    const u64 RB = 1u << 16;
    vector<u8> cb(RB * 4), db(RB * 16), sb(RB * 16);
    for (u64 base = 0; base < c.docs; base += RB) {
        u64 nr = std::min<u64>(RB, c.docs - base);
        pread_exact(cfd, cb.data(), nr * 4, base * 4, "token_counts block");
        SHA256_Update(&ctx, cb.data(), static_cast<size_t>(nr * 4));
        pread_exact(c.fd, db.data(), nr * 16, dm.off + 32 + base * 16, "docs block");
        pread_exact(c.fd, sb.data(), nr * 16, sm.off + 32 + base * 16, "starts block");
        for (u64 i = 0; i < nr; ++i) {
            u64 d = base + i;
            u32 cnt = ld32(cb.data() + i * 4);
            u64 ro = i * 16;
            u64 tf = ld64(db.data() + ro);
            u32 dc = ld32(db.data() + ro + 8);
            u32 fl = ld32(db.data() + ro + 12);
            if (tf != expect_first || dc != cnt || fl != (cnt == 0 ? 1u : 0u)) dok = false;
            u64 stf = ld64(sb.data() + ro);
            u64 vs = ld64(sb.data() + ro + 8);
            if (stf != tf || vs != tf + d) sok = false;
            expect_first += cnt;
            sum += cnt;
        }
    }
    if (sum != c.tokens) dok = false;
    u8 dig[32];
    SHA256_Final(dig, &ctx);
    out.token_counts_sha = hex32(dig);
    need(out.token_counts_sha == hex32(c.identity[9]),
         "token_counts_sha256 disagrees with header identity");
    ::close(cfd);
    out.docs_ok = dok;
    out.starts_ok = sok;
    return out;
}

// ---------------------------------------------------------------- oracle binding

static string trim_ws(const string& s) {
    size_t a = 0, b = s.size();
    while (a < b && std::isspace(static_cast<unsigned char>(s[a]))) ++a;
    while (b > a && std::isspace(static_cast<unsigned char>(s[b - 1]))) --b;
    return s.substr(a, b - a);
}

static string lower_hex(const string& s) {
    string o = s;
    for (char& c : o) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return o;
}

static bool is_hex64(const string& s) {
    if (s.size() != 64) return false;
    for (char c : s) {
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))) return false;
    }
    return true;
}

// Minimal flat-key extraction for the W123 oracle meta JSON (no JSON library).
static bool json_find_string(const string& js, const string& key, string& out) {
    const string pat = "\"" + key + "\"";
    size_t p = 0;
    while ((p = js.find(pat, p)) != string::npos) {
        size_t q = p + pat.size();
        while (q < js.size() && std::isspace(static_cast<unsigned char>(js[q]))) ++q;
        if (q < js.size() && js[q] == ':') {
            ++q;
            while (q < js.size() && std::isspace(static_cast<unsigned char>(js[q]))) ++q;
            if (q < js.size() && js[q] == '"') {
                size_t e = js.find('"', q + 1);
                if (e == string::npos) return false;
                out = js.substr(q + 1, e - q - 1);
                return true;
            }
            return false;
        }
        p += pat.size();
    }
    return false;
}

static bool json_find_u64(const string& js, const string& key, u64& out) {
    const string pat = "\"" + key + "\"";
    size_t p = 0;
    while ((p = js.find(pat, p)) != string::npos) {
        size_t q = p + pat.size();
        while (q < js.size() && std::isspace(static_cast<unsigned char>(js[q]))) ++q;
        if (q < js.size() && js[q] == ':') {
            ++q;
            while (q < js.size() && std::isspace(static_cast<unsigned char>(js[q]))) ++q;
            if (q < js.size() && (std::isdigit(static_cast<unsigned char>(js[q])) || js[q] == '-')) {
                size_t e = q;
                while (e < js.size() && (std::isdigit(static_cast<unsigned char>(js[e])) || js[e] == '-')) ++e;
                if (js[q] != '-') {
                    out = std::strtoull(js.substr(q, e - q).c_str(), nullptr, 10);
                    return true;
                }
                return false;
            }
            return false;
        }
        p += pat.size();
    }
    return false;
}

struct OracleBinding {
    bool provided = false;
    bool has_token_stream = false;
    bool has_token_counts = false;
    string source;
    string expected_token_stream_sha256;
    string expected_token_counts_sha256;
};

static OracleBinding load_oracle_binding(const string& meta_path,
                                         const string& cli_stream_sha,
                                         const string& cli_counts_sha,
                                         const Container& c, const DocTables& dt,
                                         bool mandatory) {
    OracleBinding b;
    const bool any_cli = !cli_stream_sha.empty() || !cli_counts_sha.empty();
    if (meta_path.empty() && !any_cli) {
        if (mandatory) {
            throw std::runtime_error(
                "W128_VERIFIER_ORACLE_BINDING_REFUSED reason=missing_binding "
                "certificate-scope=order-lite requires --oracle-meta or "
                "--oracle-token-stream-sha256 and --oracle-token-counts-sha256");
        }
        return b;
    }
    b.provided = true;
    string meta_stream, meta_counts;
    bool meta_has_stream = false, meta_has_counts = false;
    if (!meta_path.empty()) {
        std::ifstream f(meta_path);
        if (!f) {
            throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                     "reason=oracle_meta_open path=" + meta_path);
        }
        std::stringstream ss;
        ss << f.rdbuf();
        const string js = ss.str();
        string raw;
        if (!json_find_string(js, "token_id_stream_sha256", raw)) {
            throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                     "reason=oracle_meta_missing_token_id_stream_sha256 path=" + meta_path);
        }
        meta_stream = lower_hex(trim_ws(raw));
        if (!is_hex64(meta_stream)) {
            throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                     "reason=oracle_meta_invalid_token_id_stream_sha256 path=" + meta_path);
        }
        meta_has_stream = true;
        if (json_find_string(js, "token_counts_sha256", raw)) {
            meta_counts = lower_hex(trim_ws(raw));
            if (!is_hex64(meta_counts)) {
                throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                         "reason=oracle_meta_invalid_token_counts_sha256 path=" + meta_path);
            }
            meta_has_counts = true;
        }
        u64 v = 0;
        if (json_find_u64(js, "token_count", v) && v != c.tokens) {
            throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                     "reason=token_count_mismatch meta=" + std::to_string(v) +
                                     " container=" + std::to_string(c.tokens));
        }
        if (json_find_u64(js, "doc_count", v) && v != c.docs) {
            throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                     "reason=doc_count_mismatch meta=" + std::to_string(v) +
                                     " container=" + std::to_string(c.docs));
        }
        if (json_find_u64(js, "docs_processed", v) && v != c.docs) {
            throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                     "reason=docs_processed_mismatch meta=" + std::to_string(v) +
                                     " container=" + std::to_string(c.docs));
        }
    }
    string cli_stream = lower_hex(trim_ws(cli_stream_sha));
    string cli_counts = lower_hex(trim_ws(cli_counts_sha));
    if (!cli_stream_sha.empty() && !is_hex64(cli_stream)) {
        throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                 "reason=invalid_cli_token_stream_sha256");
    }
    if (!cli_counts_sha.empty() && !is_hex64(cli_counts)) {
        throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                 "reason=invalid_cli_token_counts_sha256");
    }
    if (meta_has_stream) {
        if (!cli_stream.empty() && cli_stream != meta_stream) {
            throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                     "reason=token_stream_digest_conflict meta=" + meta_stream +
                                     " cli=" + cli_stream);
        }
        b.expected_token_stream_sha256 = meta_stream;
        b.has_token_stream = true;
    } else if (!cli_stream.empty()) {
        b.expected_token_stream_sha256 = cli_stream;
        b.has_token_stream = true;
    }
    if (meta_has_counts) {
        if (!cli_counts.empty() && cli_counts != meta_counts) {
            throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                     "reason=token_counts_digest_conflict meta=" + meta_counts +
                                     " cli=" + cli_counts);
        }
        b.expected_token_counts_sha256 = meta_counts;
        b.has_token_counts = true;
    } else if (!cli_counts.empty()) {
        b.expected_token_counts_sha256 = cli_counts;
        b.has_token_counts = true;
    }
    if (b.has_token_counts && b.expected_token_counts_sha256 != dt.token_counts_sha) {
        throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                 "reason=oracle_token_counts_sha256_mismatch oracle=" +
                                 b.expected_token_counts_sha256 + " container=" + dt.token_counts_sha);
    }
    if (mandatory && !b.has_token_stream) {
        throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                 "reason=missing_token_stream_binding");
    }
    if (mandatory && !b.has_token_counts) {
        throw std::runtime_error("W128_VERIFIER_ORACLE_BINDING_REFUSED "
                                 "reason=missing_token_counts_binding");
    }
    b.source = (!meta_path.empty() ? "oracle_meta" : "cli_digest");
    if (!meta_path.empty() && any_cli) b.source += "+cli";
    return b;
}

// ---------------------------------------------------------------- wavelet view

struct WaveletInfo {
    u64 n = 0;
    u32 levels = 0, sigma = 0, rbb = 0;
    u64 member_off = 0;
    u64 nbytes = 0, nblocks = 0;
    u64 zeros[64] = {};
    u64 member_bytes = 0;
    u64 rank_blocks_checked = 0;
    vector<u64> ones_per_level;

    void parse(const Container& c) {
        const Member& m = c.member(33);
        member_off = m.off;
        member_bytes = m.bytes;
        need(member_bytes >= 168, "wavelet member too short");
        u8 hdr[168];
        pread_exact(c.fd, hdr, 168, m.off, "wavelet header");
        need(std::memcmp(hdr, "XGWV2\0\0\0", 8) == 0, "bad wavelet magic");
        need(ld32(hdr + 8) == 2, "wavelet version");
        levels = ld32(hdr + 12);
        sigma = ld32(hdr + 16);
        rbb = ld32(hdr + 20);
        need(levels == LEVELS && sigma == ALPHABET && rbb == RANK_BLOCK, "wavelet header params");
        n = ld64(hdr + 24);
        need(n > 0, "wavelet n zero");
        for (u32 i = 0; i < levels; ++i) zeros[i] = ld64(hdr + 32 + 8 * i);
        nbytes = (n + 7) / 8;
        nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
        u64 want = 168 + u64(levels) * (nbytes + nblocks * 8);
        need(member_bytes == want, "wavelet member extent mismatch");
    }
    u64 level_off(u32 lv) const { return member_off + 168 + u64(lv) * (nbytes + nblocks * 8); }
};

static u64 popcount_bits(const u8* p, u64 bits) {
    u64 ones = 0;
    u64 words = bits / 64;
    for (u64 w = 0; w < words; ++w) {
        u64 v;
        std::memcpy(&v, p + w * 8, 8);
        ones += pc64(v);
    }
    u64 rem = bits - words * 64;
    if (rem) {
        u64 v = 0;
        u64 nb = (rem + 7) / 8;
        for (u64 j = 0; j < nb; ++j) v |= u64(p[words * 8 + j]) << (8 * j);
        u64 mask = (1ULL << rem) - 1;
        ones += pc64(v & mask);
    }
    return ones;
}

static void verify_wavelet_invariants(const Container& c, WaveletInfo& w, int threads) {
    w.ones_per_level.assign(w.levels, 0);
    w.rank_blocks_checked = 0;
    vector<string> errs;
    std::mutex mu;
    std::atomic<u32> next_lv{0};
    std::atomic<u64> rb_total{0};
    int nthreads = std::max(1, std::min<int>(threads, static_cast<int>(w.levels)));
    const u64 BPC = 8192;  // blocks per chunk (512 KiB packed + 64 KiB rank)
    vector<std::thread> pool;
    for (int t = 0; t < nthreads; ++t) {
        pool.emplace_back([&]() {
            vector<u8> pk(BPC * 64), rb(BPC * 8);
            while (true) {
                u32 lv = next_lv.fetch_add(1);
                if (lv >= w.levels) break;
                try {
                    u64 lv_off = w.level_off(lv);
                    u64 pk_off = lv_off;
                    u64 rb_off = lv_off + w.nbytes;
                    u64 cum = 0;
                    u64 checked = 0;
                    for (u64 b0 = 0; b0 < w.nblocks; b0 += BPC) {
                        u64 nb = std::min<u64>(BPC, w.nblocks - b0);
                        u64 pbytes = std::min<u64>(nb * 64, w.nbytes - b0 * 64);
                        pread_exact(c.fd, pk.data(), pbytes, pk_off + b0 * 64, "wavelet packed");
                        pread_exact(c.fd, rb.data(), nb * 8, rb_off + b0 * 8, "wavelet rank blocks");
                        for (u64 i = 0; i < nb; ++i) {
                            u64 b = b0 + i;
                            u64 stored = ld64(rb.data() + i * 8);
                            need(stored == cum, "wavelet rank block mismatch lv=" + std::to_string(lv) +
                                                    " b=" + std::to_string(b));
                            u64 start = b * RANK_BLOCK;
                            u64 end = std::min<u64>(w.n, start + RANK_BLOCK);
                            cum += popcount_bits(pk.data() + i * 64, end - start);
                            ++checked;
                        }
                    }
                    need(w.zeros[lv] == w.n - cum,
                         "wavelet zeros mismatch lv=" + std::to_string(lv));
                    if (w.n % 8 != 0) {
                        u8 last = 0;
                        pread_exact(c.fd, &last, 1, pk_off + w.nbytes - 1, "wavelet padding");
                        u8 mask = static_cast<u8>(~((1u << (w.n % 8)) - 1u));
                        need((last & mask) == 0,
                             "wavelet padding bits nonzero lv=" + std::to_string(lv));
                    }
                    w.ones_per_level[lv] = cum;
                    rb_total.fetch_add(checked);
                } catch (const std::exception& e) {
                    std::lock_guard<std::mutex> g(mu);
                    errs.push_back(e.what());
                }
            }
        });
    }
    for (auto& th : pool) th.join();
    need(errs.empty(), errs.empty() ? "" : errs[0]);
    w.rank_blocks_checked = rb_total.load();
}

// ---------------------------------------------------------------- decode

struct DecodeWorkspace {
    vector<u8> bitbuf, zbuf, obuf, wbuf;
    DecodeWorkspace() {
        bitbuf.resize(DECODE_CHUNK_BITS / 8 + 16);
        zbuf.resize(u64(DECODE_CHUNK_BITS) * 3);
        obuf.resize(u64(DECODE_CHUNK_BITS) * 3);
        wbuf.resize(u64(DECODE_CHUNK_BITS) * 3);
    }
    u64 bytes() const {
        return bitbuf.capacity() + zbuf.capacity() + obuf.capacity() + wbuf.capacity();
    }
};

static void write_symbol_run(ScratchFile& f, u64& off, u32 sym, u64 count, vector<u8>& buf) {
    const u64 cap = 1u << 18;  // symbols per chunk
    if (buf.size() < cap * 3) buf.resize(cap * 3);
    u8 sym3[3] = {u8(sym), u8(sym >> 8), u8(sym >> 16)};
    while (count > 0) {
        u64 n = std::min(count, cap);
        for (u64 i = 0; i < n; ++i) {
            buf[i * 3 + 0] = sym3[0];
            buf[i * 3 + 1] = sym3[1];
            buf[i * 3 + 2] = sym3[2];
        }
        f.write_at(off * 3, buf.data(), n * 3);
        off += n;
        count -= n;
    }
}

static void decode_wavelet_to_bwt(const Container& c, const WaveletInfo& w, const vector<u64>& C,
                                  ScratchTracker& scratch, Budget& budget, u32 threads,
                                  ScratchFile*& out_bwt, double& wall_s) {
    auto t0 = now_s();
    const u64 n = w.n;
    vector<std::pair<u32, u32>> order_syms;
    for (u32 s = 0; s < ALPHABET; ++s) {
        if (C[s + 1] > C[s]) order_syms.emplace_back(u32(([&]() {
            u32 r = 0;
            for (int i = 0; i < 17; ++i) if (s & (1u << i)) r |= 1u << (16 - i);
            return r;
        })()), s);
    }
    std::sort(order_syms.begin(), order_syms.end());

    auto fa = std::make_unique<ScratchFile>();
    auto fb = std::make_unique<ScratchFile>();
    fa->create(scratch, "bwt_a");
    fb->create(scratch, "bwt_b");
    fa->grow_to(n * 3);
    fb->grow_to(n * 3);

    vector<u8> runbuf;
    u64 at = 0;
    for (auto& [rv, s] : order_syms) {
        (void)rv;
        u64 cnt = C[s + 1] - C[s];
        write_symbol_run(*fa, at, s, cnt, runbuf);
    }
    need(at == n, "bit-reversed symbol fill != n");
    runbuf.clear();
    runbuf.shrink_to_fit();

    ScratchFile* cur = fa.get();
    ScratchFile* nxt = fb.get();
    const u32 nthreads = std::max<u32>(1, std::min<u32>(threads, 256));
    const u64 ws_bytes = u64(nthreads) * (sizeof(DecodeWorkspace) + 0);  // charged below
    (void)ws_bytes;
    std::vector<std::unique_ptr<DecodeWorkspace>> workspaces;
    u64 charged = 0;
    for (u32 t = 0; t < nthreads; ++t) {
        workspaces.push_back(std::make_unique<DecodeWorkspace>());
        charged += workspaces.back()->bytes();
    }
    budget.charge(charged, "decode_workspaces");

    const u64 CH = DECODE_CHUNK_BITS;
    const u64 nchunks = (n + CH - 1) / CH;
    for (int lvi = static_cast<int>(w.levels) - 1; lvi >= 0; --lvi) {
        const u32 lv = static_cast<u32>(lvi);
        const u64 pk_off = w.level_off(lv);
        const u64 rb_off = pk_off + w.nbytes;
        const u64 Z = w.zeros[lv];
        std::atomic<u64> next_chunk{0};
        std::atomic<u64> bad{0};
        std::vector<string> errs;
        std::mutex err_mu;
        auto worker = [&](DecodeWorkspace& ws) {
            while (true) {
                u64 ci = next_chunk.fetch_add(1);
                if (ci >= nchunks) break;
                u64 lo = ci * CH;
                u64 len = std::min<u64>(CH, n - lo);
                u64 hi = lo + len;
                try {
                    u64 block = lo / RANK_BLOCK;
                    u64 r1 = 0;
                    if (block < w.nblocks) {
                        u8 b8[8];
                        pread_exact(c.fd, b8, 8, rb_off + block * 8, "decode rank lo");
                        r1 = ld64(b8);
                    }
                    need(r1 <= lo, "decode rank block > chunk start");
                    u64 z = lo - r1;
                    u64 o = r1;
                    u64 bit_bytes = (len + 7) / 8;
                    pread_exact(c.fd, ws.bitbuf.data(), bit_bytes, pk_off + lo / 8, "decode bits");
                    u64 ones = popcount_bits(ws.bitbuf.data(), len);
                    u64 zeros = len - ones;
                    if (z > Z || zeros > Z - z || o > n - Z || ones > n - Z - o) {
                        bad.fetch_add(1);
                        continue;
                    }
                    if (zeros) pread_exact(cur->fd, ws.zbuf.data(), zeros * 3, z * 3, "decode A zeros");
                    if (ones) pread_exact(cur->fd, ws.obuf.data(), ones * 3, (Z + o) * 3, "decode A ones");
                    u64 zi = 0, oi = 0;
                    for (u64 j = 0; j < len; ++j) {
                        u32 bit = (ws.bitbuf[j >> 3] >> (j & 7)) & 1u;
                        const u8* src;
                        if (bit) { src = ws.obuf.data() + oi * 3; ++oi; ++o; }
                        else { src = ws.zbuf.data() + zi * 3; ++zi; ++z; }
                        u8* dst = ws.wbuf.data() + j * 3;
                        dst[0] = src[0]; dst[1] = src[1]; dst[2] = src[2];
                    }
                    pwrite_exact(nxt->fd, ws.wbuf.data(), len * 3, lo * 3, "decode B write");
                    if (hi % RANK_BLOCK == 0 && hi < n) {
                        u8 b8[8];
                        pread_exact(c.fd, b8, 8, rb_off + (hi / RANK_BLOCK) * 8, "decode rank hi");
                        u64 expect_o = ld64(b8);
                        u64 expect_z = hi - expect_o;
                        if (o != expect_o || z != expect_z) bad.fetch_add(1);
                    } else if (hi == n) {
                        if (o != n - Z || z != Z) bad.fetch_add(1);
                    }
                } catch (const std::exception& e) {
                    std::lock_guard<std::mutex> g(err_mu);
                    errs.push_back(e.what());
                }
            }
        };
        {
            vector<std::thread> pool;
            for (u32 t = 0; t < nthreads; ++t) pool.emplace_back(worker, std::ref(*workspaces[t]));
            for (auto& th : pool) th.join();
        }
        need(errs.empty(), errs.empty() ? "" : errs[0]);
        need(bad.load() == 0, "wavelet inverse chunk rank accounting mismatch lv=" + std::to_string(lv));
        std::swap(cur, nxt);
    }
    budget.release(charged);
    workspaces.clear();
    if (nxt == fa.get()) fa->remove(); else fb->remove();
    // release ownership of the decoded BWT file to the caller
    if (cur == fa.get()) fa.release(); else fb.release();
    out_bwt = cur;
    wall_s = now_s() - t0;
}

// ---------------------------------------------------------------- LF build

struct Clookup {
    const vector<u64>* C;
    vector<u32> table;
    u32 shift = 0;
    void build(const vector<u64>& C_, u64 n) {
        C = &C_;
        u32 bits = bit_length(n > 0 ? n - 1 : 0);
        shift = bits > LUT_BITS ? bits - LUT_BITS : 0;
        table.assign(size_t(1) << LUT_BITS, 0);
        u32 s = 0;
        for (u64 idx = 0; idx < (u64(1) << LUT_BITS); ++idx) {
            u64 b0 = idx << shift;
            while (s < ALPHABET && (*C)[s + 1] <= b0) ++s;
            table[idx] = s;
        }
    }
    inline u32 lookup(u64 v) const {
        u64 idx = v >> shift;
        if (idx >= (u64(1) << LUT_BITS)) idx = (u64(1) << LUT_BITS) - 1;
        u32 s = table[idx];
        while (s > 0 && (*C)[s] > v) --s;
        while (s < ALPHABET && (*C)[s + 1] <= v) ++s;
        return s;
    }
};

static void build_lf_external(const Container& c, const ScratchFile& bwt, u64 n,
                              const vector<u64>& C, u32 lf_width, ScratchFile& lf,
                              double& wall_s) {
    auto t0 = now_s();
    lf.grow_to(n * lf_width);
    vector<u64> hist(ALPHABET, 0), seen(ALPHABET, 0);
    vector<u64> prefix(ALPHABET + 1);
    prefix[0] = 0;
    for (u32 s = 0; s < ALPHABET; ++s) prefix[s + 1] = prefix[s] + (C[s + 1] - C[s]);
    const u64 ELEMS = 1u << 20;
    vector<u8> rbuf(ELEMS * 3);
    vector<u8> wbuf(ELEMS * lf_width);
    u64 p = 0;
    while (p < n) {
        u64 cnt = std::min<u64>(ELEMS, n - p);
        pread_exact(bwt.fd, rbuf.data(), cnt * 3, p * 3, "LF pass1 BWT");
        for (u64 i = 0; i < cnt; ++i) {
            u32 sym = load_le(rbuf.data() + i * 3, 3);
            need(sym < ALPHABET, "LF index out of range");
            ++hist[sym];
        }
        p += cnt;
    }
    for (u32 s = 0; s < ALPHABET; ++s) {
        need(hist[s] == C[s + 1] - C[s],
             "BWT symbol frequency disagrees with C table at sym=" + std::to_string(s));
    }
    p = 0;
    while (p < n) {
        u64 cnt = std::min<u64>(ELEMS, n - p);
        pread_exact(bwt.fd, rbuf.data(), cnt * 3, p * 3, "LF pass2 BWT");
        for (u64 i = 0; i < cnt; ++i) {
            u32 sym = load_le(rbuf.data() + i * 3, 3);
            need(sym < ALPHABET, "LF index out of range");
            u64 lfval = C[sym] + seen[sym]++;
            need(lfval < n, "LF index out of range");
            store_le(wbuf.data() + i * lf_width, lfval, lf_width);
        }
        lf.write_at(p * lf_width, wbuf.data(), cnt * lf_width);
        p += cnt;
    }
    for (u32 s = 0; s < ALPHABET; ++s) need(seen[s] == hist[s], "LF index out of range");
    wall_s = now_s() - t0;
}

// ---------------------------------------------------------------- Q reverse writer

struct QWriter {
    int fd = -1;
    u64 n = 0;
    static constexpr u64 QCAP = 1u << 20;  // elements per buffer (3 MiB)
    vector<u8> buf;
    bool has = false;
    u64 cur_block = 0;
    u64 flushes = 0;
    double flush_s = 0;
    void init(int fd_, u64 n_) {
        fd = fd_; n = n_;
        buf.assign(QCAP * 3, 0);
        has = false;
    }
    void flush_block() {
        if (!has) return;
        u64 base = cur_block * QCAP;
        u64 len = std::min<u64>(QCAP, n - base);
        double t0 = now_s();
        pwrite_exact(fd, buf.data(), len * 3, base * 3, "Q flush");
        flush_s += now_s() - t0;
        ++flushes;
        has = false;
    }
    void put(u64 idx, u32 sym) {
        u64 blk = idx / QCAP;
        if (!has) { has = true; cur_block = blk; }
        else if (blk != cur_block) { flush_block(); has = true; cur_block = blk; }
        u64 off = (idx - cur_block * QCAP) * 3;
        buf[off + 0] = u8(sym);
        buf[off + 1] = u8(sym >> 8);
        buf[off + 2] = u8(sym >> 16);
    }
    void finish() { flush_block(); }
    u64 bytes() const { return buf.capacity(); }
};

// ---------------------------------------------------------------- bucket writers

struct BucketWriter {
    ScratchFile* sf = nullptr;
    u64 off = 0;
    vector<u8> buf;
    u64 fill = 0;
    u32 entry_bytes = 8;
    bool packed64 = true;
    u32 shift = 0;
    void init(ScratchFile* f, u32 eb, bool p64, u32 sh, u64 bufsz) {
        sf = f; entry_bytes = eb; packed64 = p64; shift = sh;
        u64 nent = std::max<u64>(1, bufsz / eb);
        buf.resize(nent * eb);
        fill = 0; off = 0;
    }
    inline void append(u64 row_low, u64 pos, u32 pos_width) {
        if (fill + entry_bytes > buf.size()) flush();
        u8* p = buf.data() + fill;
        if (packed64) {
            u64 e = (pos << shift) | row_low;
            std::memcpy(p, &e, 8);
        } else {
            u32 rl = static_cast<u32>(row_low);
            std::memcpy(p, &rl, 4);
            store_le(p + 4, pos, pos_width);
        }
        fill += entry_bytes;
    }
    void flush() {
        if (fill == 0) return;
        sf->write_at(off, buf.data(), fill);
        off += fill;
        fill = 0;
    }
    void finish() { flush(); }
    u64 bytes() const { return buf.capacity(); }
};

// ---------------------------------------------------------------- Tier-1 cursor

struct BitSeqReader {
    int fd = -1;
    u64 file_bytes = 0;
    u64 bitpos = 0;
    vector<u8> buf;
    u64 buf_off = 0, buf_len = 0;
    void init(int fd_, u64 fb) {
        fd = fd_; file_bytes = fb;
        buf.resize(1u << 22);
        buf_off = 0; buf_len = 0; bitpos = 0;
    }
    void ensure(u64 byte, u64 n) {
        if (byte >= buf_off && byte + n <= buf_off + buf_len) return;
        u64 want = std::min<u64>(buf.size(), file_bytes - byte);
        pread_exact(fd, buf.data(), want, byte, "Tier-1 stream");
        buf_off = byte;
        buf_len = want;
    }
    u32 read17() {
        need(bitpos + 17 <= file_bytes * 8, "Tier-1 stream shorter than token bits");
        u64 byte = bitpos >> 3;
        u32 off = static_cast<u32>(bitpos & 7);
        u64 n = std::min<u64>(8, file_bytes - byte);
        ensure(byte, n);
        const u8* p = buf.data() + (byte - buf_off);
        u64 acc = 0;
        if (byte + 8 <= file_bytes) {
            std::memcpy(&acc, p, 8);
        } else {
            for (u64 i = 0; i < n; ++i) acc |= u64(p[i]) << (8 * i);
        }
        bitpos += 17;
        return static_cast<u32>((acc >> off) & 0x1FFFFu);
    }
};

struct Tier1Cursor {
    const vector<u32>* counts = nullptr;
    u64 docs = 0;
    u64 cur_doc = 0;
    bool in_doc = false;
    u64 left = 0;
    BitSeqReader br;
    bool next(u32& out) {
        if (cur_doc >= docs) return false;
        if (!in_doc) {
            left = (*counts)[cur_doc];
            in_doc = true;
        }
        if (left > 0) {
            out = br.read17();
            --left;
            return true;
        }
        out = SEP;
        in_doc = false;
        ++cur_doc;
        return true;
    }
};

static vector<u32> load_counts_vec(const string& path, u64 docs) {
    int fd = ::open(path.c_str(), O_RDONLY);
    need(fd >= 0, "open counts failed: " + path);
    struct stat st {};
    need(::fstat(fd, &st) == 0, "fstat counts failed");
    need(static_cast<u64>(st.st_size) == docs * 4, "token_counts extent != 4*doc_count");
    vector<u32> v(docs);
    const u64 BLK = 1u << 20;
    vector<u8> buf(BLK * 4);
    u64 p = 0;
    while (p < docs) {
        u64 nr = std::min<u64>(BLK, docs - p);
        pread_exact(fd, buf.data(), nr * 4, p * 4, "counts read");
        for (u64 i = 0; i < nr; ++i) v[p + i] = ld32(buf.data() + i * 4);
        p += nr;
    }
    ::close(fd);
    return v;
}

// ---------------------------------------------------------------- pair compare

struct PairStats {
    u64 pairs = 0, bad = 0, total_lcp = 0, max_lcp = 0;
};

static inline u32 qsym(BlockCache& cache, u64 idx) {
    return static_cast<u32>(cache.elem(idx, 3));
}

static void compare_pair_seq(BlockCache& cache, u64 n, u64 a, u64 b, u64& k_out, bool& less_out) {
    u64 k = 0;
    while (a + k < n && b + k < n && qsym(cache, a + k) == qsym(cache, b + k)) ++k;
    bool less;
    if (a + k >= n || b + k >= n) less = (n - a) < (n - b);
    else less = qsym(cache, a + k) < qsym(cache, b + k);
    k_out = k;
    less_out = less;
}

// W119 check_order_pairs semantics (sample order / order=sample): no a==b precheck.
static PairStats check_pairs_parallel(const u64* pa, const u64* pb, u64 np, u64 n,
                                      vector<BlockCache>& caches, u32 threads) {
    PairStats res;
    std::atomic<u64> bad{0}, total{0}, mx{0};
    auto worker = [&](u32 t) {
        BlockCache& cache = caches[t];
        u64 lo = (np * t) / threads;
        u64 hi = (np * (t + 1)) / threads;
        u64 lb = 0, lt = 0, lm = 0;
        for (u64 i = lo; i < hi; ++i) {
            u64 a = pa[i], b = pb[i];
            u64 k = 0;
            bool less = false;
            compare_pair_seq(cache, n, a, b, k, less);
            if (!less) ++lb;
            lt += k;
            if (k > lm) lm = k;
        }
        bad.fetch_add(lb, std::memory_order_relaxed);
        total.fetch_add(lt, std::memory_order_relaxed);
        u64 prev = mx.load(std::memory_order_relaxed);
        while (lm > prev && !mx.compare_exchange_weak(prev, lm)) {}
    };
    vector<std::thread> pool;
    for (u32 t = 0; t < threads; ++t) pool.emplace_back(worker, t);
    for (auto& th : pool) th.join();
    res.pairs = np;
    res.bad = bad.load();
    res.total_lcp = total.load();
    res.max_lcp = mx.load();
    return res;
}

// W119 check_full_adjacent semantics: a==b||a>=n||b>=n => bad, no lcp.
static void add_adjacent_pair(BlockCache& cache, u64 n, u64 a, u64 b, u64& bad, u64& total, u64& mx) {
    if (a == b || a >= n || b >= n) { ++bad; return; }
    u64 k = 0;
    bool less = false;
    compare_pair_seq(cache, n, a, b, k, less);
    if (!less) ++bad;
    total += k;
    if (k > mx) mx = k;
}

// ---------------------------------------------------------------- main verify

static string json_escape(const string& s) {
    string o;
    for (char ch : s) {
        if (ch == '"' || ch == '\\') { o.push_back('\\'); o.push_back(ch); }
        else if (ch == '\n') o += "\\n";
        else o.push_back(ch);
    }
    return o;
}

static int cmd_verify(const vector<string>& args) {
    need(args.size() >= 6,
         "usage: verify CONTAINER STREAM17 COUNTS DOCS TOKENS --scratch-dir DIR [--threads N] "
         "[--order full|sample|none] [--sample-order all|sample|none] [--credit-bytes N] "
         "[--json-out FILE] [--dump-sa FILE] [--dump-q FILE] [--skip-tier1-compare] [--keep-scratch] "
         "[--certificate-scope full|order-lite] [--cycle-check orbit|bitmap] "
         "[--oracle-meta FILE] [--oracle-token-stream-sha256 HEX] [--oracle-token-counts-sha256 HEX]");
    const string cont_path = args[1];
    const string stream_path = args[2];
    const string counts_path = args[3];
    const u64 want_docs = std::stoull(args[4]);
    const u64 want_tokens = std::stoull(args[5]);
    u32 threads = 32;
    string order_mode = "full";
    string sample_order = "all";
    string certificate_scope = "full";
    string cycle_check = "orbit";
    string oracle_meta_path, oracle_stream_sha, oracle_counts_sha;
    string json_out, dump_sa, dump_q, scratch_dir;
    u64 credit = 24ULL << 30;
    bool skip_tier1 = false;
    bool keep_scratch = false;
    bool order_explicit = false;
    for (size_t i = 6; i < args.size(); ++i) {
        const string& a = args[i];
        if (a == "--threads") threads = static_cast<u32>(std::stoi(args[++i]));
        else if (a == "--order") { order_mode = args[++i]; order_explicit = true; }
        else if (a == "--sample-order") sample_order = args[++i];
        else if (a == "--json-out") json_out = args[++i];
        else if (a == "--dump-sa") dump_sa = args[++i];
        else if (a == "--dump-q") dump_q = args[++i];
        else if (a == "--scratch-dir") scratch_dir = args[++i];
        else if (a == "--credit-bytes") credit = std::stoull(args[++i]);
        else if (a == "--skip-tier1-compare") skip_tier1 = true;
        else if (a == "--keep-scratch") keep_scratch = true;
        else if (a == "--certificate-scope") certificate_scope = args[++i];
        else if (a == "--cycle-check") cycle_check = args[++i];
        else if (a == "--oracle-meta") oracle_meta_path = args[++i];
        else if (a == "--oracle-token-stream-sha256") oracle_stream_sha = args[++i];
        else if (a == "--oracle-token-counts-sha256") oracle_counts_sha = args[++i];
        else need(false, "unknown arg " + a);
    }
    need(threads >= 1 && threads <= 256, "threads 1..256");
    need(!scratch_dir.empty(), "--scratch-dir is required");
    need(credit >= (512ULL << 20), "--credit-bytes must be >= 512 MiB");
    need(order_mode == "full" || order_mode == "sample" || order_mode == "none",
         "order must be full|sample|none");
    need(sample_order == "all" || sample_order == "sample" || sample_order == "none",
         "sample-order must be all|sample|none");
    need(certificate_scope == "full" || certificate_scope == "order-lite",
         "W128_VERIFIER_SCOPE_REFUSED reason=invalid_certificate_scope value=" + certificate_scope);
    need(cycle_check == "orbit" || cycle_check == "bitmap",
         "W128_VERIFIER_SCOPE_REFUSED reason=invalid_cycle_check value=" + cycle_check);
    const bool order_lite = (certificate_scope == "order-lite");
    const CycleCheckMode cycle_mode =
        (cycle_check == "orbit") ? CycleCheckMode::Orbit : CycleCheckMode::Bitmap;
    if (order_lite) {
        need(!order_explicit || order_mode == "none",
             "W128_VERIFIER_SCOPE_REFUSED reason=order_flag_conflicts_with_order_lite order=" + order_mode);
        order_mode = "none";
        need(sample_order != "none",
             "W128_VERIFIER_SCOPE_REFUSED reason=sample_order_required_in_order_lite");
        need(cycle_mode == CycleCheckMode::Orbit,
             "W128_VERIFIER_SCOPE_REFUSED reason=bitmap_cycle_check_not_allowed_in_order_lite");
        need(dump_sa.empty(),
             "W128_VERIFIER_SCOPE_REFUSED reason=dump_sa_requires_full_certificate_scope");
    }

    const double t_all = now_s();
    Budget budget;
    budget.limit = credit;
    ScratchTracker scratch;
    scratch.dir = scratch_dir;
    scratch.keep = keep_scratch;

    Container c;
    c.open(cont_path);
    need(c.docs == want_docs && c.tokens == want_tokens,
         "container doc/token counts vs expected");
    const u64 n = c.n;
    need(n >= 2, "n must be >= 2 for the order verifier");
    need(n < (1ULL << 40), "n exceeds streaming verifier position width (2^40)");
    std::cerr << "[verify-w128] n=" << n << " docs=" << c.docs << " tokens=" << c.tokens
              << " policy=" << c.policy_id << " input_mode=" << c.input_mode << " credit=" << credit
              << " threads=" << threads << " scratch=" << scratch_dir
              << " certificate_scope=" << certificate_scope << " cycle_check=" << cycle_check
              << " order=" << order_mode << " sample_order=" << sample_order << "\n";

    // 1) docs / token_starts / counts tables
    double t0 = now_s();
    DocTables dt = verify_docs_tables(c, counts_path);
    const double docs_s = now_s() - t0;
    need(dt.docs_ok && dt.starts_ok,
         "docs/token_starts tables disagree with token_counts/independent tiling");
    // Oracle binding is validated before expensive stages (fail-closed).
    OracleBinding binding = load_oracle_binding(oracle_meta_path, oracle_stream_sha,
                                                oracle_counts_sha, c, dt, order_lite);
    if (binding.provided) {
        std::cerr << "[verify-w128] oracle binding source=" << binding.source
                  << " expected_token_stream_sha256=" << binding.expected_token_stream_sha256
                  << " expected_token_counts_sha256="
                  << (binding.has_token_counts ? binding.expected_token_counts_sha256 : string("-"))
                  << "\n";
    }

    // 2) C table
    const Member& cm = c.member(32);
    need(cm.bytes == 24 + (u64(ALPHABET) + 1) * 8, "C table extent");
    vector<u8> cb(cm.bytes);
    pread_exact(c.fd, cb.data(), cm.bytes, cm.off, "C table");
    need(std::memcmp(cb.data(), "XGTC2\0\0\0", 8) == 0, "C magic");
    need(ld32(cb.data() + 8) == 2 && ld32(cb.data() + 12) == ALPHABET &&
             ld64(cb.data() + 16) == n,
         "C header");
    vector<u64> C(u64(ALPHABET) + 1);
    for (u32 i = 0; i <= ALPHABET; ++i) C[i] = ld64(cb.data() + 24 + 8 * i);
    need(C[0] == 0 && C[ALPHABET] == n, "C bounds");
    for (u32 i = 0; i < ALPHABET; ++i) need(C[i] <= C[i + 1], "C monotone");
    need(C[TERM + 1] - C[TERM] == 1, "C TERM freq != 1");
    need(C[SEP + 1] - C[SEP] == c.docs, "C SEP freq != doc_count");
    need(C[100278] - C[0] == c.tokens, "C content freq != token_count");
    budget.charge(C.size() * sizeof(u64), "C_table");

    // 3) wavelet invariants (streamed level blocks)
    t0 = now_s();
    WaveletInfo w;
    w.parse(c);
    need(w.n == n, "wavelet n != header symbol_count");
    verify_wavelet_invariants(c, w, static_cast<int>(threads));
    const double wavelet_check_s = now_s() - t0;
    std::cerr << "[verify-w128] wavelet invariants ok: levels=" << w.levels
              << " rank_blocks=" << w.rank_blocks_checked << " wall=" << wavelet_check_s << "s\n";

    // 4) inverse wavelet matrix decode -> BWT in external scratch
    ScratchFile* bwt = nullptr;
    double decode_s = 0;
    decode_wavelet_to_bwt(c, w, C, scratch, budget, threads, bwt, decode_s);
    std::cerr << "[verify-w128] wavelet decode -> BWT wall=" << decode_s
              << "s rss_kb=" << proc_status_kb("VmRSS:") << " scratch_live=" << scratch.live_bytes << "\n";

    // 5) LF construction in external scratch
    const u32 pos_width = bytes_for_value(n - 1);
    const u32 lf_width = bytes_for_value(n - 1);
    auto lf_file = std::make_unique<ScratchFile>();
    lf_file->create(scratch, "lf");
    double lf_s = 0;
    {
        std::unique_ptr<ScratchFile> bwt_owner(bwt);
        build_lf_external(c, *bwt_owner, n, C, lf_width, *lf_file, lf_s);
        bwt_owner->remove();
    }
    bwt = nullptr;
    std::cerr << "[verify-w128] LF built wall=" << lf_s << "s rss_kb=" << proc_status_kb("VmRSS:")
              << " scratch_live=" << scratch.live_bytes << "\n";

    // C-symbol lookup table (LF value -> BWT symbol via monotone C intervals)
    Clookup cl;
    cl.build(C, n);
    budget.charge(cl.table.capacity() * sizeof(u32), "clookup_table");

    // 6) SA samples member
    const Member& smp = c.member(34);
    need(smp.bytes >= 32, "SA samples magic");
    u8 sh[32];
    pread_exact(c.fd, sh, 32, smp.off, "SA samples header");
    need(std::memcmp(sh, "XGSA2\0\0\0", 8) == 0, "SA samples magic");
    need(ld32(sh + 8) == 2 && ld32(sh + 12) == SA_STRIDE, "SA samples version/stride");
    need(ld64(sh + 16) == n, "SA samples n");
    const u64 scnt = ld64(sh + 24);
    need(scnt == (n + SA_STRIDE - 1) / SA_STRIDE, "SA sample count");
    need(smp.bytes == 32 + scnt * 8, "SA samples extent");
    {
        vector<u8> sbuf(1u << 20);
        u64 k = 0;
        while (k < scnt) {
            u64 nr = std::min<u64>((1u << 20) / 8, scnt - k);
            pread_exact(c.fd, sbuf.data(), nr * 8, smp.off + 32 + k * 8, "SA samples block");
            for (u64 i = 0; i < nr; ++i) {
                u64 v = ld64(sbuf.data() + i * 8);
                need(v < n, "SA sample >= n");
            }
            k += nr;
        }
    }
    const u64 sample_base_off = smp.off + 32;

    // 7) LF single-cycle traversal: S digest, SA samples, Q, rank->pos buckets
    t0 = now_s();
    // choose rank-range buckets (skipped entirely in order-lite scope)
    u64 rows_per_bucket = 0, n_buckets = 0, row_mask = 0;
    u32 shift = 0, entry_bytes = 0;
    bool packed64 = false;
    const u32 bits_n = bit_length(n - 1);
    if (!order_lite) {
        const u64 MAX_BUCKET_ROWS = 1ULL << 25;
        u64 want_buckets = (n + MAX_BUCKET_ROWS - 1) / MAX_BUCKET_ROWS;
        u64 B = 1;
        while (B < want_buckets && B < 4096) B <<= 1;
        u32 bl = 0;
        {
            u64 t = B;
            while (t > 1) { t >>= 1; ++bl; }
        }
        shift = bits_n > bl ? bits_n - bl : 0;
        rows_per_bucket = 1ULL << shift;
        n_buckets = (n + rows_per_bucket - 1) / rows_per_bucket;
        need(n_buckets <= B, "bucket count invariant");
        row_mask = shift ? ((1ULL << shift) - 1) : 0;
        packed64 = (u64(shift) + bits_n) <= 64;
        entry_bytes = packed64 ? 8 : (4 + pos_width);
        if (!packed64) need(shift <= 32, "rank bucket row_low does not fit u32");
        struct rlimit rl {};
        if (::getrlimit(RLIMIT_NOFILE, &rl) == 0 && rl.rlim_cur != RLIM_INFINITY) {
            need(n_buckets + 64 <= rl.rlim_cur,
                 "W128_VERIFIER_FD_LIMIT_REFUSED n_buckets=" + std::to_string(n_buckets) +
                     " soft_limit=" + std::to_string(static_cast<u64>(rl.rlim_cur)) +
                     " required=" + std::to_string(n_buckets + 64));
        }
    }

    // Q file (3-byte symbols) with Q[n-1]=TERM; descending writes streamed
    auto q_file = std::make_unique<ScratchFile>();
    q_file->create(scratch, "q");
    q_file->grow_to(n * 3);
    QWriter qw;
    qw.init(q_file->fd, n);
    budget.charge(qw.bytes(), "q_writer_buffer");
    qw.put(n - 1, TERM);

    // bucket files + buffered writers (full scope only)
    vector<std::unique_ptr<ScratchFile>> bucket_files;
    vector<BucketWriter> bucket_writers(n_buckets);
    u64 bucket_buf_bytes = 0;
    for (u64 b = 0; b < n_buckets; ++b) {
        auto sf = std::make_unique<ScratchFile>();
        sf->create(scratch, "bucket_" + std::to_string(b));
        bucket_files.push_back(std::move(sf));
        u64 bsz = 256u << 10;
        bucket_writers[b].init(bucket_files.back().get(), entry_bytes, packed64, shift, bsz);
        bucket_buf_bytes += bucket_writers[b].bytes();
    }
    budget.charge(bucket_buf_bytes, "bucket_writer_buffers");

    // LF single-cycle guard: O(1) orbit-length check (default) or legacy N/8 bitmap
    SingleCycleGuard cyc;
    cyc.init(cycle_mode, n, budget);

    // LF bounded block cache (full remaining credit minus other stage buffers)
    auto lf_cache = std::make_unique<BlockCache>();
    {
        const u64 reserve_other = (16ULL << 20) + (4ULL << 20) * threads;
        u64 avail = budget.limit - budget.cur;
        need(avail > reserve_other, "W128_VERIFIER_CREDIT_REFUSED lf_cache: credit too small");
        u64 lf_budget = avail - reserve_other;
        lf_cache->init(lf_file->fd, lf_file->size, lf_budget, budget, "lf_block_cache");
    }
    std::cerr << "[verify-w128] LF cache slots=" << lf_cache->slots << " bytes=" << lf_cache->alloc_bytes
              << " (cache_block=" << CACHE_BLOCK << ") cycle_check=" << cycle_check
              << " permutation_bitmap_bytes=" << cyc.bitmap_bytes() << "\n";

    SHA256_CTX sctx;
    SHA256_Init(&sctx);
    const size_t hcap = 1u << 22;
    vector<u8> hbuf(hcap);
    budget.charge(hbuf.capacity(), "sha_buffer");
    size_t hlen = 0;
    u64 sample_checked = 0, sample_bad = 0;
    u32 last_sym = 0;
    // Streamed SEP-after-every-doc / TERM-last tiling + oracle 17-bit content
    // token stream digest over reconstructed S.
    CountsReader counts_rd;
    counts_rd.init(counts_path, c.docs);
    const u64 counts_rd_bytes = counts_rd.bytes();
    budget.charge(counts_rd_bytes, "counts_reader_buffer");
    DocTiler tiler;
    tiler.init_reader(&counts_rd, c.docs);
    TokenStreamHasher tsh;
    tsh.init();
    const u64 tsh_bytes = tsh.bytes();
    budget.charge(tsh_bytes, "token_stream_sha_buffer");
    {
        u64 row = n - 1;
        for (u64 t = 0; t < n; ++t) {
            u64 s = n - 1 - t;
            u64 lfval = lf_cache->elem(row, lf_width);
            need(lfval < n, "LF index out of range");
            u32 sym = cl.lookup(lfval);
            need(sym < ALPHABET, "LF index out of range");
            u64 next = cyc.step(row, lfval);
            if (tiler.put(t, n, sym)) tsh.put(sym);
            if ((row & (SA_STRIDE - 1)) == 0) {
                u64 k = row / SA_STRIDE;
                u8 s8[8];
                pread_exact(c.fd, s8, 8, sample_base_off + k * 8, "SA sample read");
                u64 want = (s + 1) % n;
                if (ld64(s8) != want) ++sample_bad;
                ++sample_checked;
            }
            hbuf[hlen++] = u8(sym);
            hbuf[hlen++] = u8(sym >> 8);
            hbuf[hlen++] = u8(sym >> 16);
            hbuf[hlen++] = u8(sym >> 24);
            if (hlen == hcap) {
                SHA256_Update(&sctx, hbuf.data(), hlen);
                hlen = 0;
            }
            if (t < n - 1) {
                qw.put(n - 2 - t, sym);
            } else {
                last_sym = sym;
            }
            if (!order_lite) {
                u64 b = row >> shift;
                u64 row_low = row & row_mask;
                need(b < n_buckets, "bucket index out of range");
                bucket_writers[b].append(row_low, s, pos_width);
            }
            if (t + 1 < n) row = next;
        }
    }
    cyc.finish();
    if (hlen > 0) SHA256_Update(&sctx, hbuf.data(), hlen);
    qw.finish();
    for (auto& bw : bucket_writers) bw.finish();
    u8 sdig[32];
    SHA256_Final(sdig, &sctx);
    const string seq_sha = hex32(sdig);
    tiler.finish(c.tokens);
    const string reconstructed_s_digest = tsh.finish();
    need(last_sym == TERM, "reconstructed S does not end with TERM");
    need(sample_bad == 0, "SA sample disagrees with LF cycle: bad=" + std::to_string(sample_bad));
    need(sample_checked == scnt, "SA sample check count mismatch");
    const u64 lf_hits = lf_cache->hits;
    const u64 lf_misses = lf_cache->misses;
    const u64 lf_visited_steps = cyc.steps;
    const u64 permutation_bitmap_bytes = cyc.bitmap_bytes();
    lf_cache->destroy(budget);
    lf_cache.reset();
    budget.release(hbuf.capacity());
    cyc.destroy(budget);
    lf_file->remove();
    lf_file.reset();
    // release bucket writer buffers (files stay open for order stage)
    budget.release(bucket_buf_bytes);
    for (auto& bw : bucket_writers) vector<u8>().swap(bw.buf);
    counts_rd.destroy();
    budget.release(counts_rd_bytes);
    tsh.destroy();
    budget.release(tsh_bytes);
    const double traversal_s = now_s() - t0;
    const double q_build_s = qw.flush_s;
    budget.release(qw.bytes());
    vector<u8>().swap(qw.buf);
    std::cerr << "[verify-w128] LF traversal S/pos/samples wall=" << traversal_s
              << "s sample_checked=" << sample_checked << " seq_sha256=" << seq_sha
              << " reconstructed_s_digest=" << reconstructed_s_digest
              << " lf_orbit_visited_steps=" << lf_visited_steps
              << " lf_cache_hits=" << lf_hits << " lf_cache_misses=" << lf_misses
              << " buckets=" << n_buckets << " entry_bytes=" << entry_bytes
              << " rss_kb=" << proc_status_kb("VmRSS:") << " scratch_peak=" << scratch.peak_bytes << "\n";

    // Independent reconstructed-S binding to the provided oracle digest.
    string oracle_matches_json = "null";
    string oracle_compare_status = "not_provided";
    string token_counts_match_oracle_json = "null";
    if (binding.provided) {
        if (reconstructed_s_digest != binding.expected_token_stream_sha256) {
            throw std::runtime_error(
                "W128_VERIFIER_ORACLE_DIGEST_MISMATCH expected=" +
                binding.expected_token_stream_sha256 + " reconstructed_s_digest=" +
                reconstructed_s_digest);
        }
        oracle_matches_json = "true";
        oracle_compare_status = "matched";
        if (binding.has_token_counts) token_counts_match_oracle_json = "true";
    }
    std::cerr << "[verify-w128] reconstructed-S oracle binding status=" << oracle_compare_status
              << " matches_oracle_token_stream=" << oracle_matches_json << "\n";

    // 8) compare reconstructed S to accepted Tier-1 stream + SEP/doc + TERM
    t0 = now_s();
    u64 symbols_checked = 0;
    u64 mismatches = 0;
    string tier1_compare_status = "skipped";
    if (skip_tier1) {
        symbols_checked = c.tokens + c.docs;
        std::cerr << "[verify-w128] Tier-1 stream comparison explicitly skipped (calibration only)\n";
    } else {
        int sfd = ::open(stream_path.c_str(), O_RDONLY);
        need(sfd >= 0, "open Tier-1 stream failed: " + stream_path);
        struct stat sst {};
        need(::fstat(sfd, &sst) == 0, "fstat stream failed");
        u64 stream_bytes = static_cast<u64>(sst.st_size);
        need(stream_bytes * 8 >= c.tokens * 17, "Tier-1 stream shorter than token bits");
        vector<u32> counts = load_counts_vec(counts_path, c.docs);
        budget.charge(counts.capacity() * sizeof(u32), "tier1_counts");
        u64 sum = 0;
        for (u32 v : counts) sum += v;
        need(sum == c.tokens, "token_counts sum != token_count");
        Tier1Cursor cur;
        cur.counts = &counts;
        cur.docs = c.docs;
        cur.br.init(sfd, stream_bytes);
        // reverse-Q streaming: t=0..n-2 -> qidx = n-2-t
        const u64 QCAP = 1u << 20;
        vector<u8> qbuf(QCAP * 3);
        budget.charge(qbuf.capacity(), "tier1_qbuf");
        u64 cur_blk = ~0ULL;
        u64 q_file_bytes = n * 3;
        for (u64 t = 0; t + 1 < n; ++t) {
            u64 qidx = n - 2 - t;
            u64 blk = qidx / QCAP;
            if (blk != cur_blk) {
                u64 base = blk * QCAP;
                u64 len = std::min<u64>(QCAP, n - base);
                pread_exact(q_file->fd, qbuf.data(), len * 3, base * 3, "tier1 Q block");
                cur_blk = blk;
            }
            u32 sym = static_cast<u32>(load_le(qbuf.data() + (qidx - blk * QCAP) * 3, 3));
            u32 exp = 0;
            bool ok = cur.next(exp);
            if (!ok) throw std::runtime_error("reconstructed S mismatches Tier-1 stream/SEP: " +
                                              std::to_string(mismatches + 1));
            if (sym != exp) ++mismatches;
            ++symbols_checked;
        }
        u32 extra = 0;
        if (cur.next(extra)) ++mismatches;
        need(symbols_checked == c.tokens + c.docs,
             "reconstructed S mismatches Tier-1 stream/SEP: " + std::to_string(mismatches));
        need(mismatches == 0,
             "reconstructed S mismatches Tier-1 stream/SEP: " + std::to_string(mismatches));
        tier1_compare_status = "matched";
        ::close(sfd);
        budget.release(qbuf.capacity());
        budget.release(counts.capacity() * sizeof(u32));
    }
    const double compare_s = now_s() - t0;
    std::cerr << "[verify-w128] S == Tier1 stream+SEP+TERM checked=" << symbols_checked
              << " status=" << tier1_compare_status << " wall=" << compare_s << "s\n";

    // ---- Q bounded per-thread caches for order certificates
    budget.charge(1ULL, "order_start");
    budget.release(1ULL);
    const u64 q_blocks = (n * 3 + CACHE_BLOCK - 1) / CACHE_BLOCK;
    // reserve for positions array, sample/order pair buffers, margins
    const u64 positions_bytes = rows_per_bucket * pos_width;
    const u64 pair_reserve = (std::max<u64>(1u << 20, 1000000) * 16) + (1ULL << 20);
    const u64 margin = 128ULL << 20;
    const u64 reserve_order = positions_bytes + pair_reserve + margin;
    u64 avail_order = budget.limit - budget.cur;
    need(avail_order > reserve_order + u64(threads) * (CACHE_BLOCK + 8),
         "W128_VERIFIER_CREDIT_REFUSED q_caches: credit too small for positions+threads");
    u64 cache_budget = avail_order - reserve_order;
    u64 slot_bytes = 8 + CACHE_BLOCK;
    u64 per_thread_budget = cache_budget / threads;
    vector<BlockCache> qcaches(threads);
    budget.charge(0, "noop");
    for (u32 t = 0; t < threads; ++t) {
        qcaches[t].init(q_file->fd, n * 3, per_thread_budget, budget, "q_block_cache");
    }
    std::cerr << "[verify-w128] Q per-thread caches: threads=" << threads
              << " total_alloc=" << (u64(qcaches[0].alloc_bytes) * threads)
              << " slots/thread=" << qcaches[0].slots << " q_blocks=" << q_blocks
              << " rss_kb=" << proc_status_kb("VmRSS:") << "\n";

    // 9) SA-sample order certificate (consecutive sampled ranks)
    PairStats sample_order_res;
    double sample_order_wall = 0;
    if (sample_order != "none") {
        auto tso = now_s();
        u64 limit = (sample_order == "sample") ? std::min<u64>(scnt > 0 ? scnt - 1 : 0, 100000)
                                                : (scnt > 0 ? scnt - 1 : 0);
        const u64 CP = 1u << 20;  // pairs per chunk
        vector<u64> pa, pb;
        vector<u8> sbuf((CP + 1) * 8);
        budget.charge(sbuf.capacity(), "sample_order_buf");
        u64 done = 0;
        while (done < limit) {
            u64 cnt = std::min<u64>(CP, limit - done);
            pread_exact(c.fd, sbuf.data(), (cnt + 1) * 8, sample_base_off + done * 8,
                        "sample order samples");
            pa.resize(cnt);
            pb.resize(cnt);
            budget.charge((pa.capacity() + pb.capacity()) * sizeof(u64), "sample_order_pairs");
            for (u64 i = 0; i < cnt; ++i) {
                u64 sv0 = ld64(sbuf.data() + i * 8);
                u64 sv1 = ld64(sbuf.data() + (i + 1) * 8);
                pa[i] = (sv0 + n - 1) % n;
                pb[i] = (sv1 + n - 1) % n;
            }
            PairStats r = check_pairs_parallel(pa.data(), pb.data(), cnt, n, qcaches, threads);
            sample_order_res.pairs += r.pairs;
            sample_order_res.bad += r.bad;
            sample_order_res.total_lcp += r.total_lcp;
            if (r.max_lcp > sample_order_res.max_lcp) sample_order_res.max_lcp = r.max_lcp;
            budget.release((pa.capacity() + pb.capacity()) * sizeof(u64));
            pa.clear();
            pb.clear();
            done += cnt;
        }
        budget.release(sbuf.capacity());
        sample_order_wall = now_s() - tso;
        std::cerr << "[verify-w128] sample-order pairs=" << sample_order_res.pairs
                  << " bad=" << sample_order_res.bad << " total_lcp=" << sample_order_res.total_lcp
                  << " max_lcp=" << sample_order_res.max_lcp << " wall=" << sample_order_wall << "s\n";
        need(sample_order_res.bad == 0, "SA sample order certificate failed");
    }

    // 10) full / sampled override order certificate on the rank->position map
    // (skipped entirely in order-lite scope)
    PairStats full_order_res;
    double cmp_wall = 0;
    if (!order_lite) {
    // positions array (reused across buckets)
    vector<u8> posbuf(positions_bytes, 0);
    budget.charge(posbuf.capacity(), "positions_array");

    // order=sample precomputed requested ranks
    vector<u64> ord_pa, ord_pb;
    vector<std::pair<u64, u64>> req;  // (rank, tag=2*i+side)
    if (order_mode == "sample") {
        const u64 k = 1000000;
        u64 np = n - 1;
        ord_pa.resize(k);
        ord_pb.resize(k);
        req.resize(2 * k);
        budget.charge((ord_pa.capacity() + ord_pb.capacity()) * sizeof(u64) +
                          req.capacity() * sizeof(std::pair<u64, u64>),
                      "order_sample_reqs");
        u64 st = 0x9E3779B97F4A7C15ULL;
        for (u64 i = 0; i < k; ++i) {
            st ^= st << 13; st ^= st >> 7; st ^= st << 17;
            u64 r = st % np;
            req[2 * i] = {r, 2 * i};
            req[2 * i + 1] = {r + 1, 2 * i + 1};
        }
        std::sort(req.begin(), req.end(),
                  [](const std::pair<u64, u64>& x, const std::pair<u64, u64>& y) {
                      return x.first < y.first;
                  });
    }
    size_t req_pos = 0;

    int dump_sa_fd = -1;
    u64 dump_sa_written = 0;
    if (!dump_sa.empty()) {
        need(n < (1ULL << 32), "dump-sa requires n < 2^32");
        dump_sa_fd = ::open(dump_sa.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
        need(dump_sa_fd >= 0, "open dump-sa failed");
    }

    const u64 sentinel = (pos_width >= 8) ? ~0ULL
                                          : ((1ULL << (8 * pos_width)) - 1);
    std::vector<u8> bucket_rd(4u << 20);
    budget.charge(bucket_rd.capacity(), "bucket_read_buffer");
    u64 prev_last = 0;
    bool have_prev = false;

    for (u64 b = 0; b < n_buckets; ++b) {
        u64 base = b * rows_per_bucket;
        u64 rows = std::min<u64>(rows_per_bucket, n - base);
        // fill positions with sentinel
        std::memset(posbuf.data(), 0xFF, rows * pos_width);
        // stream bucket file entries
        ScratchFile& bf = *bucket_files[b];
        u64 fsz = bf.size;
        u64 off = 0;
        u64 filled = 0;
        u64 blkread = 0;  // entries per read block
        if (entry_bytes) blkread = bucket_rd.size() / entry_bytes;
        while (off < fsz) {
            u64 want = std::min<u64>(bucket_rd.size(), fsz - off);
            bf.read_at(off, bucket_rd.data(), want);
            u64 nent = want / entry_bytes;
            for (u64 i = 0; i < nent; ++i) {
                const u8* p = bucket_rd.data() + i * entry_bytes;
                u64 row_low = 0, pos = 0;
                if (packed64) {
                    u64 e;
                    std::memcpy(&e, p, 8);
                    row_low = e & row_mask;
                    pos = e >> shift;
                } else {
                    u32 rl;
                    std::memcpy(&rl, p, 4);
                    row_low = rl;
                    pos = load_le(p + 4, pos_width);
                }
                need(row_low < rows, "rank bucket row_low out of range");
                need(pos < n, "rank position out of range");
                u8* dst = posbuf.data() + row_low * pos_width;
                need(load_le(dst, pos_width) == sentinel, "duplicate rank in position map");
                store_le(dst, pos, pos_width);
                ++filled;
            }
            off += want;
        }
        need(filled == rows, "rank bucket count mismatch");
        for (u64 i = 0; i < rows; ++i) {
            need(load_le(posbuf.data() + i * pos_width, pos_width) != sentinel,
                 "rank position map incomplete");
        }
        if (dump_sa_fd >= 0) {
            u64 out_n = rows;
            vector<u8> ob(out_n * 4);
            for (u64 i = 0; i < out_n; ++i) {
                u32 v = static_cast<u32>(load_le(posbuf.data() + i * pos_width, pos_width));
                std::memcpy(ob.data() + i * 4, &v, 4);
            }
            // sequential write at rank base
            u64 done = 0;
            while (done < ob.size()) {
                ssize_t r = ::pwrite(dump_sa_fd, ob.data() + done, ob.size() - done,
                                     static_cast<off_t>(dump_sa_written * 4 + done));
                need(r > 0, "dump-sa pwrite failed");
                done += static_cast<u64>(r);
            }
            dump_sa_written += out_n;
        }
        if (order_mode == "full") {
            bool eq_adj = true;
            (void)eq_adj;
            // internal adjacent pairs (rank base+i, base+i+1)
            if (rows >= 2) {
                auto tc0 = now_s();
                std::atomic<u64> bad{0}, total{0}, mx{0};
                u64 npairs = rows - 1;
                auto worker = [&](u32 t) {
                    BlockCache& cache = qcaches[t];
                    u64 lo = (npairs * t) / threads;
                    u64 hi = (npairs * (t + 1)) / threads;
                    u64 lb = 0, lt = 0, lm = 0;
                    for (u64 i = lo; i < hi; ++i) {
                        u64 a = load_le(posbuf.data() + i * pos_width, pos_width);
                        u64 bb = load_le(posbuf.data() + (i + 1) * pos_width, pos_width);
                        add_adjacent_pair(cache, n, a, bb, lb, lt, lm);
                    }
                    bad.fetch_add(lb, std::memory_order_relaxed);
                    total.fetch_add(lt, std::memory_order_relaxed);
                    u64 prev = mx.load(std::memory_order_relaxed);
                    while (lm > prev && !mx.compare_exchange_weak(prev, lm)) {}
                };
                vector<std::thread> pool;
                for (u32 t = 0; t < threads; ++t) pool.emplace_back(worker, t);
                for (auto& th : pool) th.join();
                full_order_res.pairs += npairs;
                full_order_res.bad += bad.load();
                full_order_res.total_lcp += total.load();
                if (mx.load() > full_order_res.max_lcp) full_order_res.max_lcp = mx.load();
                cmp_wall += now_s() - tc0;
            }
            // boundary pair with previous bucket
            u64 cur_first = load_le(posbuf.data(), pos_width);
            if (have_prev) {
                u64 lb = 0, lt = 0, lm = 0;
                add_adjacent_pair(qcaches[0], n, prev_last, cur_first, lb, lt, lm);
                full_order_res.pairs += 1;
                full_order_res.bad += lb;
                full_order_res.total_lcp += lt;
                if (lm > full_order_res.max_lcp) full_order_res.max_lcp = lm;
            }
            prev_last = load_le(posbuf.data() + (rows - 1) * pos_width, pos_width);
            have_prev = true;
        } else if (order_mode == "sample") {
            // fill requested rank positions
            auto it = std::lower_bound(req.begin() + req_pos, req.end(),
                                       std::make_pair(base, u64(0)));
            while (it != req.end() && it->first < base + rows) {
                u64 rank = it->first;
                u64 val = load_le(posbuf.data() + (rank - base) * pos_width, pos_width);
                u64 tag = it->second;
                if ((tag & 1) == 0) ord_pa[tag / 2] = val;
                else ord_pb[tag / 2] = val;
                ++it;
            }
            req_pos = static_cast<size_t>(it - req.begin());
        }
        // delete bucket file after use
        bf.remove();
        bucket_files[b].reset();
    }
    budget.release(bucket_rd.capacity());
    budget.release(posbuf.capacity());
    vector<u8>().swap(posbuf);

    if (order_mode == "full") {
        need(full_order_res.pairs == n - 1, "full adjacent order pair count mismatch");
        need(full_order_res.bad == 0, "full global suffix-order certificate failed");
        std::cerr << "[verify-w128] full-adjacent pairs=" << full_order_res.pairs
                  << " bad=" << full_order_res.bad << " total_lcp=" << full_order_res.total_lcp
                  << " max_lcp=" << full_order_res.max_lcp << " wall=" << cmp_wall << "s\n";
    } else if (order_mode == "sample") {
        auto tc0 = now_s();
        need(req_pos == req.size(), "order=sample requested ranks incomplete");
        PairStats r = check_pairs_parallel(ord_pa.data(), ord_pb.data(), ord_pa.size(), n, qcaches, threads);
        cmp_wall = now_s() - tc0;
        full_order_res = r;
        need(full_order_res.bad == 0, "sampled global suffix-order certificate failed");
        std::cerr << "[verify-w128] sampled-adjacent pairs=" << full_order_res.pairs
                  << " bad=" << full_order_res.bad << " wall=" << cmp_wall << "s\n";
    }
    if (dump_sa_fd >= 0) {
        need(dump_sa_written == n, "dump-sa count mismatch");
        ::close(dump_sa_fd);
    }
    }  // end !order_lite order certificate

    // 11) optional Q dump (u32 LE) for A3 direct-SA calibration
    if (!dump_q.empty()) {
        need(n < (1ULL << 32), "dump-q requires n < 2^32");
        int dfd = ::open(dump_q.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0644);
        need(dfd >= 0, "open dump-q failed");
        const u64 CAP = 1u << 20;
        vector<u8> inb(CAP * 3), outb(CAP * 4);
        budget.charge(inb.capacity() + outb.capacity(), "dump_q_buffers");
        u64 p = 0;
        while (p < n) {
            u64 cnt = std::min<u64>(CAP, n - p);
            pread_exact(q_file->fd, inb.data(), cnt * 3, p * 3, "dump-q read");
            for (u64 i = 0; i < cnt; ++i) {
                u32 v = static_cast<u32>(load_le(inb.data() + i * 3, 3));
                std::memcpy(outb.data() + i * 4, &v, 4);
            }
            u64 done = 0;
            while (done < cnt * 4) {
                ssize_t r = ::pwrite(dfd, outb.data() + done, cnt * 4 - done,
                                     static_cast<off_t>(p * 4 + done));
                need(r > 0, "dump-q pwrite failed");
                done += static_cast<u64>(r);
            }
            p += cnt;
        }
        budget.release(inb.capacity() + outb.capacity());
        ::close(dfd);
    }

    // cache counters + cleanup
    u64 q_hits = 0, q_misses = 0;
    for (u32 t = 0; t < threads; ++t) {
        q_hits += qcaches[t].hits;
        q_misses += qcaches[t].misses;
        qcaches[t].destroy(budget);
    }
    q_file->remove();
    q_file.reset();

    const double total_s = now_s() - t_all;
    const u64 peak_rss = proc_status_kb("VmHWM:");

    // ---- JSON (W119 field names/semantics + streaming accounting)
    string js = "{";
    js += "\"ok\": true,";
    js += "\"certificate_version\": 2,";
    js += "\"n\": " + std::to_string(n) + ",";
    js += "\"doc_count\": " + std::to_string(c.docs) + ",";
    js += "\"token_count\": " + std::to_string(c.tokens) + ",";
    js += "\"policy_id\": " + std::to_string(c.policy_id) + ",";
    js += "\"input_mode_id\": " + std::to_string(c.input_mode) + ",";
    js += "\"logical_index_sha256\": \"" + hex32(c.logical_sha) + "\",";
    js += "\"docs_tables\": {\"docs_match\": " + string(dt.docs_ok ? "true" : "false") +
          ", \"token_starts_match\": " + string(dt.starts_ok ? "true" : "false") +
          ", \"token_counts_sha256\": \"" + dt.token_counts_sha + "\"},";
    js += "\"c_table\": {\"sigma\": " + std::to_string(ALPHABET) + ", \"content\": " +
          std::to_string(c.tokens) + ", \"sep\": " + std::to_string(c.docs) +
          ", \"term\": 1, \"bwt_counts_match\": true},";
    js += "\"wavelet\": {\"levels\": " + std::to_string(w.levels) +
          ", \"nbytes\": " + std::to_string(w.nbytes) + ", \"nblocks\": " + std::to_string(w.nblocks) +
          ", \"rank_blocks_checked\": " + std::to_string(w.rank_blocks_checked) + ", \"zeros\": [";
    for (u32 i = 0; i < w.levels; ++i) { if (i) js += ","; js += std::to_string(w.zeros[i]); }
    js += "], \"ones\": [";
    for (u32 i = 0; i < w.levels; ++i) { if (i) js += ","; js += std::to_string(w.ones_per_level[i]); }
    js += "], \"padding_ok\": true},";
    const string tier1_matches_json = (tier1_compare_status == "matched") ? "true" : "null";
    js += "\"bwt_inversion\": {\"sequence_sha256\": \"" + seq_sha +
          "\", \"sequence_matches_tier1_stream\": " + tier1_matches_json +
          ", \"mismatches\": 0, \"symbols_checked\": " + std::to_string(symbols_checked) + "},";
    js += "\"tier1_stream_comparison\": {\"status\": \"" + tier1_compare_status +
          "\", \"symbols_checked\": " + std::to_string(symbols_checked) +
          ", \"mismatches\": 0},";
    js += "\"reconstructed_s_digest\": \"" + reconstructed_s_digest + "\",";
    js += "\"matches_oracle_token_stream\": " + oracle_matches_json + ",";
    js += "\"lf\": {\"single_cycle\": true, \"steps\": " + std::to_string(n) + "},";
    js += "\"lf_cycle_check\": {\"mode\": \"" + cycle_check + "\", \"visited_steps\": " +
          std::to_string(lf_visited_steps) +
          ", \"closed_at_step_n\": true, \"early_return\": false, "
          "\"permutation_bitmap_bytes\": " + std::to_string(permutation_bitmap_bytes) + "},";
    js += "\"certificate_scope\": {\"scope\": \"" + certificate_scope +
          "\", \"default_scope\": \"full\", \"full_w128_equivalent\": " +
          string(order_lite ? "false" : "true") +
          ", \"retained_checks\": [\"container_open_docs_c_wavelet\", \"wavelet_inverse_decode_bwt\", "
          "\"lf_build\", \"lf_single_cycle_orbit\", \"reconstructed_s_oracle_digest\", "
          "\"sa_samples_all\", \"sample_order_certificate\"], \"skipped_checks\": " +
          string(order_lite ? "[\"rank_range_buckets_8N\", \"positions_array\", "
                              "\"full_adjacent_order_certificate\", \"lcp_summary\"]"
                            : "[]") +
          ", \"note\": \"full is the unchanged default; order-lite requires a supplied oracle binding\"},";
    js += "\"reconstructed_s_binding\": {";
    js += "\"schema\": \"sxgc-w128-reconstructed-s-oracle-binding-v1\",";
    js += "\"reconstructed_s_digest\": \"" + reconstructed_s_digest + "\",";
    js += "\"reconstructed_s_digest_algorithm\": \"sha256(17-bit LSB-first content token id stream; SEP/TERM skipped; SEP-after-every-doc and TERM-last tiling)\",";
    js += "\"expected_token_id_stream_sha256\": " +
          (binding.has_token_stream ? "\"" + binding.expected_token_stream_sha256 + "\"" : "null") + ",";
    js += "\"expected_token_counts_sha256\": " +
          (binding.has_token_counts ? "\"" + binding.expected_token_counts_sha256 + "\"" : "null") + ",";
    js += "\"token_counts_sha256\": \"" + dt.token_counts_sha + "\",";
    js += "\"token_counts_match_oracle\": " + token_counts_match_oracle_json + ",";
    js += "\"oracle_binding_source\": " +
          (binding.provided ? "\"" + binding.source + "\"" : "null") + ",";
    js += "\"matches_oracle_token_stream\": " + oracle_matches_json + ",";
    js += "\"comparison_status\": \"" + oracle_compare_status + "\",";
    js += "\"content_symbols\": " + std::to_string(c.tokens) + ",";
    js += "\"sep_symbols\": " + std::to_string(c.docs) + ",";
    js += "\"sep_after_every_doc\": true, \"term_last\": true, \"tiling_status\": \"ok\"},";
    js += "\"sa_samples\": {\"count\": " + std::to_string(scnt) +
          ", \"checked_against_lf_cycle\": " + std::to_string(sample_checked) +
          ", \"all_consistent\": true},";
    js += "\"sample_order_certificate\": {\"pairs_checked\": " + std::to_string(sample_order_res.pairs) +
          ", \"strictly_ordered\": " + string(sample_order_res.bad == 0 ? "true" : "false") +
          ", \"total_lcp_symbols\": " + std::to_string(sample_order_res.total_lcp) +
          ", \"max_lcp\": " + std::to_string(sample_order_res.max_lcp) +
          ", \"wall_s\": " + std::to_string(sample_order_wall) + "},";
    if (!order_lite) {
        js += "\"order_certificate\": {\"mode\": \"" + order_mode + "\", \"pairs_checked\": " +
              std::to_string(full_order_res.pairs) + ", \"strictly_ordered\": " +
              string(full_order_res.bad == 0 ? "true" : "false") +
              ", \"total_lcp_symbols\": " + std::to_string(full_order_res.total_lcp) +
              ", \"max_lcp\": " + std::to_string(full_order_res.max_lcp) +
              ", \"wall_s\": " + std::to_string(cmp_wall) + "},";
    } else {
        js += "\"order_certificate\": {\"mode\": \"skipped\", \"scope\": \"order-lite\", "
              "\"skipped\": true, \"pairs_checked\": 0, \"strictly_ordered\": null, "
              "\"total_lcp_symbols\": 0, \"max_lcp\": 0, \"wall_s\": 0, "
              "\"skip_reason\": \"certificate-scope=order-lite omits 8N rank buckets and the all-(N-1) adjacent-rank/LCP certificate\"},";
    }
    js += "\"timings_s\": {\"docs_tables\": " + std::to_string(docs_s) +
          ", \"wavelet_check\": " + std::to_string(wavelet_check_s) +
          ", \"wavelet_decode\": " + std::to_string(decode_s) +
          ", \"lf_build\": " + std::to_string(lf_s) +
          ", \"lf_traversal\": " + std::to_string(traversal_s) +
          ", \"tier1_stream_compare\": " + std::to_string(compare_s) +
          ", \"q_build\": " + std::to_string(q_build_s) +
          ", \"total\": " + std::to_string(total_s) + "},";
    js += "\"threads\": " + std::to_string(threads) + ",";
    js += "\"peak_rss_kb\": " + std::to_string(peak_rss) + ",";
    js += "\"streaming\": {";
    js += "\"schema\": \"sxgc-w128-streaming-verifier-v2\",";
    js += "\"certificate_scope\": \"" + certificate_scope + "\",";
    js += "\"cycle_check\": \"" + cycle_check + "\",";
    js += "\"permutation_bitmap_bytes\": " + std::to_string(permutation_bitmap_bytes) + ",";
    js += "\"credit_bytes\": " + std::to_string(credit) + ",";
    js += "\"credit_gib\": " + std::to_string(double(credit) / double(1ULL << 30)) + ",";
    js += "\"accounted_peak_bytes\": " + std::to_string(budget.peak) + ",";
    js += "\"accounted_le_credit\": " + string(budget.peak <= budget.limit ? "true" : "false") + ",";
    js += "\"stage_credit_intent_le_32gib\": " + string(credit <= (32ULL << 30) ? "true" : "false") + ",";
    js += "\"cache_block_bytes\": " + std::to_string(CACHE_BLOCK) + ",";
    js += "\"lf_row_bytes\": " + std::to_string(lf_width) + ",";
    js += "\"pos_row_bytes\": " + std::to_string(pos_width) + ",";
    js += "\"q_symbol_bytes\": 3,";
    js += "\"rank_buckets\": " + std::to_string(n_buckets) + ",";
    js += "\"rank_bucket_entry_bytes\": " + std::to_string(entry_bytes) + ",";
    js += "\"rank_buckets_parallel\": 1,";
    js += "\"lf_block_cache\": {\"hits\": " + std::to_string(lf_hits) +
          ", \"misses\": " + std::to_string(lf_misses) + "},";
    js += "\"q_block_cache\": {\"hits\": " + std::to_string(q_hits) +
          ", \"misses\": " + std::to_string(q_misses) + "},";
    js += "\"scratch_dir\": \"" + json_escape(scratch_dir) + "\",";
    js += "\"scratch_peak_bytes\": " + std::to_string(scratch.peak_bytes) + ",";
    js += "\"scratch_peak_gib\": " + std::to_string(double(scratch.peak_bytes) / double(1ULL << 30)) + ",";
    js += "\"peak_rss_bytes\": " + std::to_string(peak_rss * 1024ULL) + ",";
    js += "\"no_mmap_data\": true,";
    js += "\"mode\": \"streaming_external_multipass\"";
    js += "}}";
    if (!json_out.empty()) {
        std::ofstream f(json_out);
        f << js << "\n";
    }
    std::cout << js << "\n";
    return 0;
}

// ---------------------------------------------------------------- block cache selftest

static int cmd_blockcache_selftest(const vector<string>& args) {
    need(args.size() >= 2, "usage: blockcache-selftest DIR");
    string dir = args[1];
    ScratchTracker tr;
    tr.dir = dir;
    tr.keep = false;
    Budget budget;
    budget.limit = 1ULL << 30;
    ScratchFile sf;
    const u64 nelem = 200000;
    // Test widths 1..8 with distinct deterministic data; force small cache (slots) to
    // exercise eviction and cross-block boundaries.
    u64 total_checks = 0, total_hits = 0, total_misses = 0;
    for (u32 width = 1; width <= 8; ++width) {
        sf.create(tr, "selftest_" + std::to_string(width));
        u64 bytes = nelem * width;
        sf.grow_to(bytes);
        vector<u8> data(bytes);
        for (u64 i = 0; i < nelem; ++i) {
            u64 v = (i * 2654435761ULL + 0x9E3779B9ULL) & ((width >= 8) ? ~0ULL : ((1ULL << (8 * width)) - 1));
            store_le(data.data() + i * width, v, width);
        }
        // write in blocks
        u64 off = 0;
        while (off < bytes) {
            u64 n = std::min<u64>(1 << 20, bytes - off);
            sf.write_at(off, data.data() + off, n);
            off += n;
        }
        // small cache budget: 7 blocks (28728 B) forces eviction on 200k elements
        u64 cache_budget = 7ULL * (CACHE_BLOCK + 8);
        BlockCache bc;
        bc.init(sf.fd, sf.size, cache_budget, budget, "selftest_cache");
        need(bc.slots <= 7, "selftest cache slots");
        u64 st = 0x12345678ULL;
        for (u64 i = 0; i < 200000; ++i) {
            st = st * 6364136223846793005ULL + 1442695040888963407ULL;
            u64 idx = (st >> 16) % nelem;
            u64 got = bc.elem(idx, width);
            u64 want = load_le(data.data() + idx * width, width);
            need(got == want, "blockcache selftest mismatch width=" + std::to_string(width) +
                                  " idx=" + std::to_string(idx));
            ++total_checks;
        }
        // boundary-focused sequential check
        for (u64 idx = 0; idx < nelem; idx += 97) {
            u64 got = bc.elem(idx, width);
            u64 want = load_le(data.data() + idx * width, width);
            need(got == want, "blockcache selftest seq mismatch width=" + std::to_string(width));
            ++total_checks;
        }
        total_hits += bc.hits;
        total_misses += bc.misses;
        bc.destroy(budget);
        sf.remove();
    }
    bool ok = total_checks > 0 && total_misses > 0;
    std::cout << "{\"ok\": " << (ok ? "true" : "false") << ", \"checks\": " << total_checks
              << ", \"hits\": " << total_hits << ", \"misses\": " << total_misses
              << ", \"widths_tested\": \"1..8\", \"cache_blocks\": 7}\n";
    return ok ? 0 : 1;
}

// ---------------------------------------------------------------- orbit/tiling selftest

static string ref_token_stream_sha(const vector<u32>& ids) {
    vector<u8> out;
    u64 acc = 0;
    u32 bits = 0;
    for (u32 id : ids) {
        acc |= (u64(id) & 0x1FFFFu) << bits;
        bits += 17;
        while (bits >= 8) {
            out.push_back(static_cast<u8>(acc & 0xFFu));
            acc >>= 8;
            bits -= 8;
        }
    }
    if (bits) out.push_back(static_cast<u8>(acc & 0xFFu));
    u8 d[32];
    SHA256(out.data(), out.size(), d);
    return hex32(d);
}

static int cmd_orbit_selftest(const vector<string>&) {
    u64 orbit_cases = 0, orbit_passed = 0;
    u64 bitmap_mode_bytes = 0;
    auto run_orbit = [&](const string& name, CycleCheckMode mode, const vector<u64>& lf,
                         bool expect_ok, const string& expect_err) {
        const u64 n = lf.size();
        need(n >= 2, "orbit selftest n");
        ++orbit_cases;
        Budget b;
        b.limit = 1ULL << 30;
        SingleCycleGuard g;
        g.init(mode, n, b);
        if (mode == CycleCheckMode::Bitmap) bitmap_mode_bytes = g.bitmap_bytes();
        bool ok = true;
        string err;
        try {
            u64 row = n - 1;
            for (u64 t = 0; t < n; ++t) {
                u64 next = g.step(row, lf[row]);
                if (t + 1 < n) row = next;
            }
            g.finish();
        } catch (const std::exception& e) {
            ok = false;
            err = e.what();
        }
        const u64 steps = g.steps;
        g.destroy(b);
        if (expect_ok) {
            need(ok, "orbit selftest " + name + " expected pass, got: " + err);
            need(steps == n, "orbit selftest " + name + " step count");
        } else {
            need(!ok, "orbit selftest " + name + " expected refusal");
            need(err.find(expect_err) != string::npos,
                 "orbit selftest " + name + " wrong refusal: " + err);
        }
        ++orbit_passed;
    };
    {
        vector<u64> lf(17);
        for (u64 i = 0; i < 17; ++i) lf[i] = (i == 16) ? 0 : i + 1;
        run_orbit("full_cycle_orbit", CycleCheckMode::Orbit, lf, true, "");
        run_orbit("full_cycle_bitmap", CycleCheckMode::Bitmap, lf, true, "");
    }
    {
        vector<u64> lf(8);
        for (u64 i = 0; i < 8; ++i) lf[i] = i;  // fixed point at TERM row
        run_orbit("fixed_point_early_return", CycleCheckMode::Orbit, lf, false,
                  "W128_VERIFIER_LF_ORBIT_REFUSED reason=early_return");
    }
    {
        vector<u64> lf = {1, 2, 3, 4, 6, 7, 0, 5};  // start n-1=7 -> 5 -> 7 (2-cycle)
        run_orbit("short_cycle_early_return", CycleCheckMode::Orbit, lf, false,
                  "W128_VERIFIER_LF_ORBIT_REFUSED reason=early_return");
        run_orbit("short_cycle_bitmap", CycleCheckMode::Bitmap, lf, false,
                  "LF cycle revisited a row");
    }
    {
        vector<u64> lf = {0, 0, 1, 2, 3, 4, 5, 6};  // chain 7..0 -> 0, not closed at n
        run_orbit("chain_not_closed", CycleCheckMode::Orbit, lf, false,
                  "W128_VERIFIER_LF_ORBIT_REFUSED reason=not_closed_at_n");
    }

    u64 tiling_cases = 0, tiling_passed = 0;
    auto run_tiling_refusal = [&](const string& name, const vector<u32>& counts,
                                  const vector<u32>& seq, u64 n_decl, u32 want_tokens,
                                  const string& expect_err) {
        ++tiling_cases;
        DocTiler t;
        t.init_vec(&counts);
        bool refused = false;
        string err;
        try {
            for (u64 i = 0; i < seq.size(); ++i) t.put(i, n_decl, seq[i]);
            t.finish(want_tokens);
        } catch (const std::exception& e) {
            refused = true;
            err = e.what();
        }
        need(refused, "tiling selftest " + name + " expected refusal");
        need(err.find("W128_VERIFIER_S_TILING_REFUSED") != string::npos &&
                 err.find(expect_err) != string::npos,
             "tiling selftest " + name + " wrong refusal: " + err);
        ++tiling_passed;
    };
    string token_stream_sha;
    bool digest_ok = false;
    {
        ++tiling_cases;
        const vector<u32> counts = {3, 0, 2};
        const vector<u32> seq = {5, 6, 7, SEP, SEP, 8, 9, SEP, TERM};
        const vector<u32> content = {5, 6, 7, 8, 9};
        DocTiler t;
        t.init_vec(&counts);
        TokenStreamHasher h;
        h.init();
        for (u64 i = 0; i < seq.size(); ++i) {
            if (t.put(i, seq.size(), seq[i])) h.put(seq[i]);
        }
        t.finish(5);
        token_stream_sha = h.finish();
        h.destroy();
        const string ref = ref_token_stream_sha(content);
        digest_ok = (token_stream_sha == ref) && !token_stream_sha.empty();
        need(digest_ok, "token stream digest selftest mismatch");
        ++tiling_passed;
    }
    run_tiling_refusal("sep_before_doc_complete", {3}, {5, SEP, TERM}, 3, 1,
                       "reason=sep_before_doc_complete");
    run_tiling_refusal("term_not_last", {1}, {5, TERM, SEP}, 3, 1,
                       "reason=term_not_last_or_docs_incomplete");
    run_tiling_refusal("symbol_after_term", {0}, {SEP, TERM, 5}, 2, 0,
                       "reason=symbol_after_term");
    run_tiling_refusal("content_outside_doc", {1}, {5, 6, SEP, TERM}, 4, 2,
                       "reason=content_outside_doc");
    run_tiling_refusal("missing_term", {0}, {SEP}, 1, 0, "reason=missing_term");

    bool ok = orbit_passed == orbit_cases && tiling_passed == tiling_cases && digest_ok;
    std::cout << "{\"ok\": " << (ok ? "true" : "false")
              << ", \"orbit_cases\": " << orbit_cases
              << ", \"orbit_passed\": " << orbit_passed
              << ", \"orbit_mode_memory_bytes\": 0"
              << ", \"bitmap_mode_bytes_small_n17\": " << bitmap_mode_bytes
              << ", \"tiling_cases\": " << tiling_cases
              << ", \"tiling_passed\": " << tiling_passed
              << ", \"token_stream_digest_matches_reference\": "
              << (digest_ok ? "true" : "false")
              << ", \"token_stream_sha256\": \"" << token_stream_sha << "\"}\n";
    return ok ? 0 : 1;
}

int main(int argc, char** argv) {
    try {
        if (argc < 2) {
            std::cerr << "usage: verify CONTAINER STREAM17 COUNTS DOCS TOKENS ... | "
                         "blockcache-selftest DIR | orbit-selftest\n";
            return 2;
        }
        string mode = argv[1];
        vector<string> args;
        args.emplace_back("verify");
        for (int i = 2; i < argc; ++i) args.emplace_back(argv[i]);
        if (mode == "verify") return cmd_verify(args);
        if (mode == "blockcache-selftest") return cmd_blockcache_selftest(args);
        if (mode == "orbit-selftest") return cmd_orbit_selftest(args);
        std::cerr << "unknown mode " << mode << "\n";
        return 2;
    } catch (const std::exception& e) {
        std::cerr << "VERIFY FAILED: " << e.what() << "\n";
        return 1;
    }
}
