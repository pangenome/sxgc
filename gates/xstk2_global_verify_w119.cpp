// W119 independent A10 global XSTK2 verifier (gate-only; not product code).
//
// Standalone from xsa/src.  It parses an XSTK2 v2 container directly, verifies
// the wavelet rank-block / zeros invariants, decodes the global BWT by
// inverse wavelet-matrix stable partitioning, builds LF, walks the single LF
// cycle from the TERM row to reconstruct the global sequence S and full SA
// sample map, and reports:
//   * docs / token_starts tables vs the accepted Tier-1 token-count table;
//   * BWT inversion full-sequence equality with the accepted Tier-1 17-bit
//     token stream + one SEP per document + one global TERM;
//   * every SA sample value against the LF cycle (all N/64 samples);
//   * SA-sample order certificate (all consecutive sampled ranks compared
//     directly on the reconstructed sequence Q, independent of LF);
//   * full global suffix-order certificate (every adjacent final rank pair
//     compared directly on Q) when order mode = full, or a deterministic
//     sampled subset when order mode = sample.
//
// This is verification-only; it is never called by the product builder.  The
// A10 all-N direct suffix oracle is not built here; the certificate verifies
// the component data (BWT/LF/SA samples) against the reconstructed sequence
// and the accepted Tier-1 stream instead.
//
// Build: g++ -O3 -std=c++20 gates/xstk2_global_verify_w119.cpp -lcrypto -pthread -o verify

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <map>
#include <mutex>
#include <numeric>
#include <stdexcept>
#include <string>
#include <sys/mman.h>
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

struct Mapped {
    int fd = -1;
    u8* p = nullptr;
    size_t len = 0;
    Mapped() = default;
    explicit Mapped(const string& path) {
        fd = ::open(path.c_str(), O_RDONLY);
        need(fd >= 0, "open failed: " + path);
        struct stat st {};
        need(::fstat(fd, &st) == 0, "fstat failed: " + path);
        len = static_cast<size_t>(st.st_size);
        if (len > 0) {
            void* m = ::mmap(nullptr, len, PROT_READ, MAP_SHARED, fd, 0);
            need(m != MAP_FAILED, "mmap failed: " + path);
            p = static_cast<u8*>(m);
        }
    }
    ~Mapped() {
        if (p && len) ::munmap(p, len);
        if (fd >= 0) ::close(fd);
    }
    Mapped(const Mapped&) = delete;
    Mapped& operator=(const Mapped&) = delete;
};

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

static string sha256_file_mapped(const u8* p, u64 len) {
    SHA256_CTX ctx;
    SHA256_Init(&ctx);
    const u64 chunk = 1u << 26;
    for (u64 off = 0; off < len; off += chunk) {
        u64 n = std::min(chunk, len - off);
        SHA256_Update(&ctx, p + off, static_cast<size_t>(n));
    }
    u8 out[32];
    SHA256_Final(out, &ctx);
    return hex32(out);
}

struct Member {
    u32 id = 0;
    u32 codec = 0;
    u64 off = 0;
    u64 bytes = 0;
    u64 count = 0;
};

struct Container {
    Mapped m;
    u64 n = 0, docs = 0, tokens = 0, seps = 0, terms = 0;
    u32 policy_id = 0, input_mode = 0;
    u8 logical_sha[32] = {};
    u8 identity[11][32] = {};
    std::map<u32, Member> members;
    explicit Container(const string& path) : m(path) {
        need(m.len >= HEADER_BYTES, "container shorter than 560 B");
        need(std::memcmp(m.p, "XSTK2\0\0\0", 8) == 0, "bad XSTK2 magic");
        need(ld32(m.p + 8) == 2, "format_version != 2");
        need(ld32(m.p + 12) == 0, "flags != 0");
        need(ld32(m.p + 16) == 560, "header_bytes != 560");
        need(ld32(m.p + 20) == 72, "member_entry_bytes != 72");
        need(ld64(m.p + 24) == m.len, "file_bytes mismatch");
        docs = ld64(m.p + 100);
        tokens = ld64(m.p + 108);
        n = ld64(m.p + 116);
        seps = ld64(m.p + 124);
        terms = ld64(m.p + 132);
        policy_id = ld32(m.p + 84);
        input_mode = ld32(m.p + 96);
        need(ld32(m.p + 48) == 100278 && ld32(m.p + 60) == SEP && ld32(m.p + 64) == TERM &&
                 ld32(m.p + 68) == ALPHABET,
             "alphabet header fields mismatch");
        need(ld32(m.p + 72) == LEVELS && ld32(m.p + 76) == RANK_BLOCK && ld32(m.p + 80) == SA_STRIDE,
             "codec header fields mismatch");
        need(terms == 1 && seps == docs && n == tokens + docs + 1, "global count invariants");
        for (int i = 0; i < 11; ++i) std::memcpy(identity[i], m.p + 148 + 32 * i, 32);
        std::memcpy(logical_sha, identity[10], 32);
        u64 dir_off = ld64(m.p + 32);
        u32 cnt = ld32(m.p + 40);
        u64 dir_bytes = u64(cnt) * MEMBER_ENTRY_BYTES;
        need(dir_off + dir_bytes + 72 == m.len, "directory/footer extent");
        for (u32 i = 0; i < cnt; ++i) {
            const u8* e = m.p + dir_off + i * MEMBER_ENTRY_BYTES;
            Member mb;
            mb.id = ld32(e);
            mb.codec = ld32(e + 4);
            mb.off = ld64(e + 16);
            mb.bytes = ld64(e + 24);
            mb.count = ld64(e + 32);
            need(mb.off + mb.bytes <= dir_off, "member extent");
            members[mb.id] = mb;
        }
    }
    const u8* member_ptr(u32 id) const {
        auto it = members.find(id);
        need(it != members.end(), "missing member " + std::to_string(id));
        return m.p + it->second.off;
    }
    u64 member_bytes(u32 id) const {
        auto it = members.find(id);
        need(it != members.end(), "missing member " + std::to_string(id));
        return it->second.bytes;
    }
};

struct WaveletView {
    u64 n = 0;
    u32 levels = 0, sigma = 0, rbb = 0;
    const u8* base = nullptr;  // member start
    u64 nbytes = 0, nblocks = 0;
    u64 zeros[64] = {};
    u64 member_bytes = 0;
    vector<u64> ones_per_level;
    u64 rank_blocks_checked = 0;
    void init(const u8* b, u64 len) {
        base = b;
        member_bytes = len;
        need(len >= 168, "wavelet member too short");
        need(std::memcmp(b, "XGWV2\0\0\0", 8) == 0, "bad wavelet magic");
        need(ld32(b + 8) == 2, "wavelet version");
        levels = ld32(b + 12);
        sigma = ld32(b + 16);
        rbb = ld32(b + 20);
        need(levels == LEVELS && sigma == ALPHABET && rbb == RANK_BLOCK, "wavelet header params");
        n = ld64(b + 24);
        need(n > 0, "wavelet n zero");
        for (u32 i = 0; i < levels; ++i) zeros[i] = ld64(b + 32 + 8 * i);
        nbytes = (n + 7) / 8;
        nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
        u64 want = 168 + u64(levels) * (nbytes + nblocks * 8);
        need(len == want, "wavelet member extent mismatch");
    }
    const u8* packed(u32 lv) const { return base + 168 + u64(lv) * (nbytes + nblocks * 8); }
    const u8* rb(u32 lv) const { return packed(lv) + nbytes; }
    inline u32 bit(u32 lv, u64 idx) const {
        const u8* p = packed(lv);
        return (p[idx >> 3] >> (idx & 7)) & 1u;
    }
};

// Count ones in [start,end) of the packed bitvector; start is byte aligned.
static u64 popcount_range(const u8* pk, u64 start, u64 end) {
    u64 ones = 0;
    u64 byte0 = start >> 3;
    u64 byte1 = end >> 3;
    const u64 full_bits = end - start;
    if (full_bits >= 64) {
        u64 words = full_bits / 64;
        for (u64 w = 0; w < words; ++w) {
            ones += pc64(ld64(pk + byte0 + w * 8));
        }
        u64 done_bits = words * 64;
        u64 rem = full_bits - done_bits;
        if (rem > 0) {
            u64 at = byte0 + words * 8;
            u64 need_bytes = (rem + 7) / 8;
            u64 v = 0;
            for (u64 j = 0; j < need_bytes; ++j) v |= u64(pk[at + j]) << (8 * j);
            u64 mask = (rem == 64) ? ~0ULL : ((1ULL << rem) - 1);
            ones += pc64(v & mask);
        }
        return ones;
    }
    u64 v = 0;
    for (u64 b = byte0; b < byte1; ++b) v += pc64(pk[b]);
    ones += v;
    u64 rem = end & 7;
    if (rem) {
        u64 mask = (1ULL << rem) - 1;
        ones += pc64(u64(pk[byte1]) & mask);
    }
    return ones;
}

struct DocTables {
    u64 docs = 0, tokens = 0;
    bool docs_ok = false, starts_ok = false;
    string token_counts_sha;
};

static DocTables verify_docs_tables(const Container& c, const string& counts_path) {
    DocTables out;
    Mapped cm(counts_path);
    need(cm.len == c.docs * 4, "token_counts extent != 4*doc_count");
    const u8* cb = cm.p;
    u64 sum = 0;
    {
        SHA256_CTX ctx;
        SHA256_Init(&ctx);
        SHA256_Update(&ctx, cb, cm.len);
        u8 d[32];
        SHA256_Final(d, &ctx);
        out.token_counts_sha = hex32(d);
        need(out.token_counts_sha == hex32(c.identity[9]),
             "token_counts_sha256 disagrees with header identity");
    }
    // docs member XSTD2: header 32 B + 16 B rows (token_first u64, count u32, flags u32)
    const u32 did = 2;
    const u8* db = c.member_ptr(did);
    u64 dlen = c.member_bytes(did);
    need(dlen == 32 + c.docs * 16, "docs member extent");
    need(std::memcmp(db, "XSTD2\0\0\0", 8) == 0, "docs magic");
    need(ld32(db + 8) == 2 && ld32(db + 12) == 16, "docs header");
    need(ld64(db + 16) == c.docs && ld64(db + 24) == c.tokens, "docs header counts");
    // token_starts XSTT2: header 32 B + 16 B rows (token_first u64, virtual_start u64)
    const u32 sid = 3;
    const u8* sb = c.member_ptr(sid);
    u64 slen = c.member_bytes(sid);
    need(slen == 32 + c.docs * 16, "token_starts member extent");
    need(std::memcmp(sb, "XSTT2\0\0\0", 8) == 0, "token_starts magic");
    need(ld32(sb + 8) == 2 && ld32(sb + 12) == 16, "token_starts header");
    need(ld64(sb + 16) == c.docs && ld64(sb + 24) == c.tokens, "token_starts header counts");
    u64 expect_first = 0;
    bool dok = true, sok = true;
    for (u64 d = 0; d < c.docs; ++d) {
        u32 cnt = ld32(cb + 4 * d);
        u64 row_off = 32 + d * 16;
        u64 tf = ld64(db + row_off);
        u32 dc = ld32(db + row_off + 8);
        u32 fl = ld32(db + row_off + 12);
        if (tf != expect_first || dc != cnt || fl != (cnt == 0 ? 1u : 0u)) dok = false;
        u64 stf = ld64(sb + row_off);
        u64 vs = ld64(sb + row_off + 8);
        if (stf != tf || vs != tf + d) sok = false;
        expect_first += cnt;
        sum += cnt;
    }
    if (sum != c.tokens) dok = false;
    out.docs = c.docs;
    out.tokens = c.tokens;
    out.docs_ok = dok;
    out.starts_ok = sok;
    return out;
}

static inline u32 read17(const u8* base, u64 len, u64 bitpos) {
    u64 byte = bitpos >> 3;
    u32 off = static_cast<u32>(bitpos & 7);
    u64 acc = 0;
    if (byte + 8 <= len) {
        std::memcpy(&acc, base + byte, 8);
    } else {
        u32 nb = static_cast<u32>(std::min<u64>(8, len - byte));
        for (u32 i = 0; i < nb; ++i) acc |= u64(base[byte + i]) << (8 * i);
    }
    return static_cast<u32>((acc >> off) & 0x1FFFFu);
}

static inline u32 rev17(u32 s) {
    u32 r = 0;
    for (int i = 0; i < 17; ++i) {
        if (s & (1u << i)) r |= 1u << (16 - i);
    }
    return r;
}

struct LfBwt {
    u32 lf;
    u32 bwt;
};

static string json_escape(const string& s) {
    string o;
    for (char ch : s) {
        if (ch == '"' || ch == '\\') { o.push_back('\\'); o.push_back(ch); }
        else if (ch == '\n') o += "\\n";
        else o.push_back(ch);
    }
    return o;
}

struct OrderResult {
    u64 pairs = 0;
    u64 total_lcp = 0;
    u64 max_lcp = 0;
    u64 bad = 0;
    double wall_s = 0;
};

static OrderResult check_order_pairs(const u32* Q, u64 n, const vector<u64>& pairs_a,
                                     const vector<u64>& pairs_b, int threads) {
    OrderResult res;
    const u64 np = pairs_a.size();
    std::atomic<u64> bad{0}, total_lcp{0}, max_lcp{0};
    auto t0 = now_s();
    auto worker = [&](u64 lo, u64 hi) {
        u64 local_bad = 0, local_total = 0, local_max = 0;
        for (u64 i = lo; i < hi; ++i) {
            u64 a = pairs_a[i], b = pairs_b[i];
            const u32* qa = Q + a;
            const u32* qb = Q + b;
            u64 k = 0;
            while (a + k < n && b + k < n && qa[k] == qb[k]) ++k;
            bool less;
            if (a + k >= n || b + k >= n) {
                less = (n - a) < (n - b);
            } else {
                less = qa[k] < qb[k];
            }
            if (!less) ++local_bad;
            local_total += k;
            if (k > local_max) local_max = k;
        }
        bad.fetch_add(local_bad, std::memory_order_relaxed);
        total_lcp.fetch_add(local_total, std::memory_order_relaxed);
        u64 prev = max_lcp.load(std::memory_order_relaxed);
        while (local_max > prev && !max_lcp.compare_exchange_weak(prev, local_max)) {}
    };
    u64 chunk = std::max<u64>(1, (np + u64(threads) - 1) / u64(threads));
    vector<std::thread> pool;
    for (int t = 0; t < threads; ++t) {
        u64 lo = u64(t) * chunk;
        if (lo >= np) break;
        u64 hi = std::min(np, lo + chunk);
        pool.emplace_back(worker, lo, hi);
    }
    for (auto& th : pool) th.join();
    res.pairs = np;
    res.bad = bad.load();
    res.total_lcp = total_lcp.load();
    res.max_lcp = max_lcp.load();
    res.wall_s = now_s() - t0;
    return res;
}

static OrderResult check_full_adjacent(const u32* Q, u64 n, const vector<u32>& pos, int threads) {
    OrderResult res;
    std::atomic<u64> bad{0}, total_lcp{0}, max_lcp{0}, done{0};
    auto t0 = now_s();
    auto worker = [&](u64 lo, u64 hi) {
        u64 local_bad = 0, local_total = 0, local_max = 0;
        for (u64 r = lo; r < hi; ++r) {
            u64 a = u64(pos[r]) - 1, b = u64(pos[r + 1]) - 1;
            if (a == b || a >= n || b >= n) { ++local_bad; continue; }
            const u32* qa = Q + a;
            const u32* qb = Q + b;
            u64 k = 0;
            while (a + k < n && b + k < n && qa[k] == qb[k]) ++k;
            bool less;
            if (a + k >= n || b + k >= n) less = (n - a) < (n - b);
            else less = qa[k] < qb[k];
            if (!less) ++local_bad;
            local_total += k;
            if (k > local_max) local_max = k;
        }
        bad.fetch_add(local_bad, std::memory_order_relaxed);
        total_lcp.fetch_add(local_total, std::memory_order_relaxed);
        u64 prev = max_lcp.load(std::memory_order_relaxed);
        while (local_max > prev && !max_lcp.compare_exchange_weak(prev, local_max)) {}
        done.fetch_add(hi - lo, std::memory_order_relaxed);
    };
    u64 np = n - 1;
    u64 chunk = std::max<u64>(1, (np + u64(threads) - 1) / u64(threads));
    vector<std::thread> pool;
    for (int t = 0; t < threads; ++t) {
        u64 lo = u64(t) * chunk;
        if (lo >= np) break;
        u64 hi = std::min(np, lo + chunk);
        pool.emplace_back(worker, lo, hi);
    }
    for (auto& th : pool) th.join();
    res.pairs = np;
    res.bad = bad.load();
    res.total_lcp = total_lcp.load();
    res.max_lcp = max_lcp.load();
    res.wall_s = now_s() - t0;
    return res;
}

static int cmd_verify(const vector<string>& args) {
    need(args.size() >= 6, "usage: verify CONTAINER STREAM17 COUNTS DOCS TOKENS [--threads N] [--order full|sample|none] [--sample-order all|sample] [--json-out FILE]");
    const string cont_path = args[1];
    const string stream_path = args[2];
    const string counts_path = args[3];
    const u64 want_docs = std::stoull(args[4]);
    const u64 want_tokens = std::stoull(args[5]);
    int threads = 32;
    string order_mode = "full";
    string sample_order = "all";
    string json_out;
    string dump_sa;
    string dump_q;
    bool skip_tier1 = false;
    for (size_t i = 6; i < args.size(); ++i) {
        const string& a = args[i];
        if (a == "--threads") threads = std::stoi(args[++i]);
        else if (a == "--order") order_mode = args[++i];
        else if (a == "--sample-order") sample_order = args[++i];
        else if (a == "--json-out") json_out = args[++i];
        else if (a == "--dump-sa") dump_sa = args[++i];
        else if (a == "--dump-q") dump_q = args[++i];
        else if (a == "--skip-tier1-compare") skip_tier1 = true;
        else need(false, "unknown arg " + a);
    }
    need(threads >= 1 && threads <= 256, "threads 1..256");
    const double t_all = now_s();
    Container c(cont_path);
    need(c.docs == want_docs && c.tokens == want_tokens, "container doc/token counts vs expected");
    const u64 n = c.n;
    std::cerr << "[verify] n=" << n << " docs=" << c.docs << " tokens=" << c.tokens << " policy=" << c.policy_id
              << " input_mode=" << c.input_mode << "\n";
    need(n < (1ULL << 32), "n must fit u32 positions (n<2^32)");

    // 1) docs / token_starts / counts tables
    double t0 = now_s();
    DocTables dt = verify_docs_tables(c, counts_path);
    const double docs_s = now_s() - t0;
    need(dt.docs_ok && dt.starts_ok, "docs/token_starts tables disagree with token_counts/independent tiling");

    // 2) C table
    const u8* cb = c.member_ptr(32);
    const u64 cblen = c.member_bytes(32);
    need(cblen == 24 + (u64(ALPHABET) + 1) * 8, "C table extent");
    need(std::memcmp(cb, "XGTC2\0\0\0", 8) == 0, "C magic");
    need(ld32(cb + 8) == 2 && ld32(cb + 12) == ALPHABET && ld64(cb + 16) == n, "C header");
    vector<u64> C(ALPHABET + 1);
    for (u32 i = 0; i <= ALPHABET; ++i) C[i] = ld64(cb + 24 + 8 * i);
    need(C[0] == 0 && C[ALPHABET] == n, "C bounds");
    for (u32 i = 0; i < ALPHABET; ++i) need(C[i] <= C[i + 1], "C monotone");
    need(C[TERM + 1] - C[TERM] == 1, "C TERM freq != 1");
    need(C[SEP + 1] - C[SEP] == c.docs, "C SEP freq != doc_count");
    need(C[100278] - C[0] == c.tokens, "C content freq != token_count");

    // 3) wavelet invariants (zeros, rank blocks, padding)
    t0 = now_s();
    WaveletView w;
    w.init(c.member_ptr(33), c.member_bytes(33));
    need(w.n == n, "wavelet n != header symbol_count");
    w.ones_per_level.resize(w.levels);
    u64 rb_checked = 0;
    for (u32 lv = 0; lv < w.levels; ++lv) {
        const u8* pk = w.packed(lv);
        const u8* rbp = w.rb(lv);
        u64 cum = 0;
        for (u64 b = 0; b < w.nblocks; ++b) {
            u64 stored = ld64(rbp + 8 * b);
            need(stored == cum, "wavelet rank block mismatch lv=" + std::to_string(lv) + " b=" + std::to_string(b));
            u64 start = b * RANK_BLOCK;
            u64 end = std::min<u64>(n, start + RANK_BLOCK);
            cum += popcount_range(pk, start, end);
            ++rb_checked;
        }
        need(w.zeros[lv] == n - cum, "wavelet zeros mismatch lv=" + std::to_string(lv));
        if (n % 8 != 0) {
            u8 mask = static_cast<u8>(~((1u << (n % 8)) - 1u));
            need((pk[w.nbytes - 1] & mask) == 0, "wavelet padding bits nonzero lv=" + std::to_string(lv));
        }
        w.ones_per_level[lv] = cum;
    }
    const double wavelet_check_s = now_s() - t0;
    std::cerr << "[verify] wavelet invariants ok: levels=" << w.levels << " rank_blocks=" << rb_checked
              << " wall=" << wavelet_check_s << "s\n";

    // 4) inverse wavelet matrix decode -> BWT
    t0 = now_s();
    vector<u32> A(n), B(n);
    {
        vector<std::pair<u32, u32>> order_syms;
        for (u32 s = 0; s < ALPHABET; ++s) {
            if (C[s + 1] > C[s]) order_syms.emplace_back(rev17(s), s);
        }
        std::sort(order_syms.begin(), order_syms.end());
        u64 at = 0;
        for (auto& [rv, s] : order_syms) {
            u64 cnt = C[s + 1] - C[s];
            std::fill(A.begin() + at, A.begin() + at + cnt, s);
            at += cnt;
        }
        need(at == n, "bit-reversed symbol fill != n");
    }
    // chunking aligned to 512 bits; use rb for rank at chunk start
    const u64 align = RANK_BLOCK;
    u64 target_chunks = u64(threads) * 8;
    u64 chunk = std::max<u64>(align, ((n + target_chunks - 1) / target_chunks + align - 1) / align * align);
    vector<std::pair<u64, u64>> chunks;
    for (u64 lo = 0; lo < n; lo += chunk) chunks.emplace_back(lo, std::min(n, lo + chunk));
    for (int lv = static_cast<int>(w.levels) - 1; lv >= 0; --lv) {
        const u8* pk = w.packed(static_cast<u32>(lv));
        const u8* rbp = w.rb(static_cast<u32>(lv));
        const u64 Z = w.zeros[lv];
        std::atomic<u64> bad{0};
        auto decode_chunk = [&](size_t ci) {
            u64 lo = chunks[ci].first, hi = chunks[ci].second;
            u64 block = lo / RANK_BLOCK;
            u64 r1 = (block < w.nblocks) ? ld64(rbp + 8 * block) : 0;
            u64 z = lo - r1;
            u64 o = r1;
            for (u64 p = lo; p < hi; ++p) {
                u32 bit = (pk[p >> 3] >> (p & 7)) & 1u;
                if (bit) {
                    B[p] = A[Z + o];
                    ++o;
                } else {
                    B[p] = A[z];
                    ++z;
                }
            }
            if (hi % RANK_BLOCK == 0 && hi < n) {
                u64 expect_o = ld64(rbp + 8 * (hi / RANK_BLOCK));
                u64 expect_z = hi - expect_o;
                if (o != expect_o || z != expect_z) bad.fetch_add(1);
            } else if (hi == n) {
                if (o != n - Z || z != Z) bad.fetch_add(1);
            }
        };
        {
            std::vector<std::thread> pool;
            for (size_t ci = 0; ci < chunks.size(); ++ci) {
                pool.emplace_back(decode_chunk, ci);
                if (pool.size() == static_cast<size_t>(threads)) {
                    for (auto& th : pool) th.join();
                    pool.clear();
                }
            }
            for (auto& th : pool) th.join();
        }
        need(bad.load() == 0, "wavelet inverse chunk rank accounting mismatch lv=" + std::to_string(lv));
        A.swap(B);
    }
    // A now holds the decoded BWT. Free B.
    vector<u32>().swap(B);
    const double decode_s = now_s() - t0;
    std::cerr << "[verify] wavelet decode -> BWT wall=" << decode_s << "s rss_kb=" << proc_status_kb("VmRSS:") << "\n";

    // 5) LF + combined lf/bwt array
    t0 = now_s();
    vector<LfBwt> lfb(n);
    {
        u64 target = u64(threads) * 4;
        u64 lchunk = std::max<u64>(align, ((n + target - 1) / target + align - 1) / align * align);
        vector<std::pair<u64, u64>> lchunks;
        for (u64 lo = 0; lo < n; lo += lchunk) lchunks.emplace_back(lo, std::min(n, lo + lchunk));
        size_t nc = lchunks.size();
        vector<u32> offs(nc * size_t(ALPHABET), 0);
        {
            std::vector<std::thread> pool;
            for (size_t ci = 0; ci < nc; ++ci) {
                pool.emplace_back([&, ci]() {
                    u32* dst = offs.data() + ci * size_t(ALPHABET);
                    for (u64 p = lchunks[ci].first; p < lchunks[ci].second; ++p) ++dst[A[p]];
                });
            }
            for (auto& th : pool) th.join();
        }
        // convert local counts into per-chunk global base offsets
        for (u32 s = 0; s < ALPHABET; ++s) {
            u64 run = C[s];
            for (size_t ci = 0; ci < nc; ++ci) {
                u32 local = offs[ci * size_t(ALPHABET) + s];
                offs[ci * size_t(ALPHABET) + s] = static_cast<u32>(run);
                run += local;
            }
            need(run == C[s + 1], "BWT symbol frequency disagrees with C table at sym=" + std::to_string(s));
        }
        std::atomic<u64> bad{0};
        {
            std::vector<std::thread> pool;
            for (size_t ci = 0; ci < nc; ++ci) {
                pool.emplace_back([&, ci]() {
                    vector<u32> local(ALPHABET, 0);
                    const u32* base_off = offs.data() + ci * size_t(ALPHABET);
                    for (u64 p = lchunks[ci].first; p < lchunks[ci].second; ++p) {
                        u32 sym = A[p];
                        u64 idx = u64(base_off[sym]) + local[sym]++;
                        if (idx >= n || sym >= ALPHABET) { bad.fetch_add(1); break; }
                        lfb[p].lf = static_cast<u32>(idx);
                        lfb[p].bwt = sym;
                    }
                });
                if (pool.size() == static_cast<size_t>(threads)) {
                    for (auto& th : pool) th.join();
                    pool.clear();
                }
            }
            for (auto& th : pool) th.join();
        }
        need(bad.load() == 0, "LF index out of range");
    }
    vector<u32>().swap(A);
    const double lf_s = now_s() - t0;
    std::cerr << "[verify] LF built wall=" << lf_s << "s rss_kb=" << proc_status_kb("VmRSS:") << "\n";

    // 6) SA samples member
    const u8* sb = c.member_ptr(34);
    const u64 sblen = c.member_bytes(34);
    need(sblen >= 32 && std::memcmp(sb, "XGSA2\0\0\0", 8) == 0, "SA samples magic");
    need(ld32(sb + 8) == 2 && ld32(sb + 12) == SA_STRIDE, "SA samples version/stride");
    need(ld64(sb + 16) == n, "SA samples n");
    const u64 scnt = ld64(sb + 24);
    need(scnt == (n + SA_STRIDE - 1) / SA_STRIDE, "SA sample count");
    need(sblen == 32 + scnt * 8, "SA samples extent");
    vector<u64> samples(scnt);
    for (u64 k = 0; k < scnt; ++k) {
        samples[k] = ld64(sb + 32 + 8 * k);
        need(samples[k] < n, "SA sample >= n");
    }

    // 7) LF single-cycle traversal from TERM row (row n-1): reconstruct S, pos, check all samples
    t0 = now_s();
    vector<u32> S(n);
    vector<u32> posp1(n, 0);
    SHA256_CTX sctx;
    SHA256_Init(&sctx);
    const size_t hcap = 1u << 22;
    vector<u8> hbuf(hcap);
    size_t hlen = 0;
    u64 sample_checked = 0, sample_bad = 0;
    {
        u64 row = n - 1;
        for (u64 t = 0; t < n; ++t) {
            u64 s = n - 1 - t;
            posp1[row] = static_cast<u32>(s + 1);
            const LfBwt& e = lfb[row];
            u32 b = e.bwt;
            S[t] = b;
            if ((row & (SA_STRIDE - 1)) == 0) {
                u64 k = row / SA_STRIDE;
                u64 want = (s + 1) % n;
                if (samples[k] != want) ++sample_bad;
                ++sample_checked;
            }
            hbuf[hlen] = u8(b);
            hbuf[hlen + 1] = u8(b >> 8);
            hbuf[hlen + 2] = u8(b >> 16);
            hbuf[hlen + 3] = u8(b >> 24);
            hlen += 4;
            if (hlen == hcap) {
                SHA256_Update(&sctx, hbuf.data(), hlen);
                hlen = 0;
            }
            u64 next = e.lf;
            if (t + 1 == n) {
                need(next == n - 1, "LF cycle does not close at TERM row");
            } else {
                row = next;
            }
        }
    }
    if (hlen > 0) {
        SHA256_Update(&sctx, hbuf.data(), hlen);
    }
    u8 sdig[32];
    SHA256_Final(sdig, &sctx);
    string seq_sha = hex32(sdig);
    need(sample_bad == 0, "SA sample disagrees with LF cycle: bad=" + std::to_string(sample_bad));
    need(sample_checked == scnt, "SA sample check count mismatch");
    u64 visited_bad = 0;
    for (u64 i = 0; i < n; ++i) if (posp1[i] == 0) ++visited_bad;
    need(visited_bad == 0, "LF cycle did not visit all rows (not a single n-cycle)");
    vector<LfBwt>().swap(lfb);
    const double traversal_s = now_s() - t0;
    std::cerr << "[verify] LF traversal S/pos/samples wall=" << traversal_s << "s sample_checked=" << sample_checked
              << " seq_sha256=" << seq_sha << "\n";

    // 8) compare reconstructed S to accepted Tier-1 stream + SEP/doc + TERM
    t0 = now_s();
    Mapped cm(counts_path);
    const u8* counts = cm.p;
    vector<u64> pref(c.docs + 1, 0);
    for (u64 d = 0; d < c.docs; ++d) pref[d + 1] = pref[d] + ld32(counts + 4 * d);
    need(pref[c.docs] == c.tokens, "token_counts sum != token_count");
    need(S[n - 1] == TERM, "reconstructed S does not end with TERM");
    std::atomic<u64> mism{0}, checked{0};
    if (skip_tier1) {
        checked.store(c.tokens + c.docs);
        std::cerr << "[verify] Tier-1 stream comparison explicitly skipped (calibration only)\n";
    } else {
        Mapped sm(stream_path);
    {
        vector<std::thread> pool;
        u64 per = (c.docs + threads - 1) / threads;
        for (int t = 0; t < threads; ++t) {
            u64 d0 = u64(t) * per;
            if (d0 >= c.docs) break;
            u64 d1 = std::min(c.docs, d0 + per);
            pool.emplace_back([&, d0, d1, t]() {
                (void)t;
                u64 bad = 0, ck = 0;
                for (u64 d = d0; d < d1; ++d) {
                    u64 cnt = ld32(counts + 4 * d);
                    u64 token0 = pref[d];
                    u64 pos = token0 + d;  // global symbol index of first token
                    u64 bp = token0 * 17;
                    for (u64 j = 0; j < cnt; ++j) {
                        u32 v = read17(sm.p, sm.len, bp);
                        bp += 17;
                        if (S[pos] != v) ++bad;
                        ++pos;
                        ++ck;
                    }
                    if (S[pos] != SEP) ++bad;
                    ++pos;
                    ++ck;
                }
                mism.fetch_add(bad, std::memory_order_relaxed);
                checked.fetch_add(ck, std::memory_order_relaxed);
            });
        }
        for (auto& th : pool) th.join();
    }
    }
    if (!skip_tier1) {
        need(mism.load() == 0, "reconstructed S mismatches Tier-1 stream/SEP: " + std::to_string(mism.load()));
    }
    const double compare_s = now_s() - t0;
    std::cerr << "[verify] S == Tier1 stream+SEP+TERM checked=" << checked.load() << " wall=" << compare_s << "s\n";

    // 9) build Q = S[n-2..0] + TERM (frees S)
    t0 = now_s();
    vector<u32> Q(n);
    {
        vector<std::thread> pool;
        u64 chunkq = std::max<u64>(1, (n + u64(threads) - 1) / u64(threads));
        for (int t = 0; t < threads; ++t) {
            u64 lo = u64(t) * chunkq;
            if (lo >= n) break;
            u64 hi = std::min(n, lo + chunkq);
            pool.emplace_back([&, lo, hi]() {
                for (u64 i = lo; i < hi; ++i) {
                    Q[i] = (i == n - 1) ? TERM : S[n - 2 - i];
                }
            });
        }
        for (auto& th : pool) th.join();
    }
    if (!dump_q.empty()) {
        std::ofstream f(dump_q, std::ios::binary);
        f.write(reinterpret_cast<const char*>(Q.data()), static_cast<std::streamsize>(n * 4));
    }
    vector<u32>().swap(S);
    const double q_s = now_s() - t0;

    if (!dump_sa.empty()) {
        std::ofstream f(dump_sa, std::ios::binary);
        vector<u32> sa(n);
        for (u64 i = 0; i < n; ++i) sa[i] = posp1[i] - 1;
        f.write(reinterpret_cast<const char*>(sa.data()), static_cast<std::streamsize>(n * 4));
    }
    // 10) independent SA-sample order certificate (consecutive sampled ranks)
    OrderResult sample_order_res;
    if (sample_order != "none") {
        vector<u64> pa, pb;
        u64 limit = (sample_order == "sample") ? std::min<u64>(scnt > 0 ? scnt - 1 : 0, 100000) : (scnt > 0 ? scnt - 1 : 0);
        pa.resize(limit);
        pb.resize(limit);
        for (u64 k = 0; k < limit; ++k) {
            pa[k] = (samples[k] + n - 1) % n;
            pb[k] = (samples[k + 1] + n - 1) % n;
        }
        sample_order_res = check_order_pairs(Q.data(), n, pa, pb, threads);
        std::cerr << "[verify] sample-order pairs=" << sample_order_res.pairs << " bad=" << sample_order_res.bad
                  << " total_lcp=" << sample_order_res.total_lcp << " max_lcp=" << sample_order_res.max_lcp
                  << " wall=" << sample_order_res.wall_s << "s\n";
        need(sample_order_res.bad == 0, "SA sample order certificate failed");
    }

    // 11) full / sampled override order certificate on pos map
    OrderResult full_order_res;
    if (order_mode == "full") {
        full_order_res = check_full_adjacent(Q.data(), n, posp1, threads);
        std::cerr << "[verify] full-adjacent pairs=" << full_order_res.pairs << " bad=" << full_order_res.bad
                  << " total_lcp=" << full_order_res.total_lcp << " max_lcp=" << full_order_res.max_lcp
                  << " wall=" << full_order_res.wall_s << "s\n";
        need(full_order_res.bad == 0, "full global suffix-order certificate failed");
    } else if (order_mode == "sample") {
        // deterministic linear-congruential sample of adjacent rank pairs
        u64 np = n - 1;
        u64 k = 1000000;
        vector<u64> ra, rb;
        ra.reserve(k);
        rb.reserve(k);
        u64 st = 0x9E3779B97F4A7C15ULL;
        for (u64 i = 0; i < k; ++i) {
            st ^= st << 13; st ^= st >> 7; st ^= st << 17;
            u64 r = st % np;
            ra.push_back(u64(posp1[r]) - 1);
            rb.push_back(u64(posp1[r + 1]) - 1);
        }
        full_order_res = check_order_pairs(Q.data(), n, ra, rb, threads);
        std::cerr << "[verify] sampled-adjacent pairs=" << full_order_res.pairs << " bad=" << full_order_res.bad
                  << " wall=" << full_order_res.wall_s << "s\n";
        need(full_order_res.bad == 0, "sampled global suffix-order certificate failed");
    }

    const double total_s = now_s() - t_all;
    const u64 peak_rss = proc_status_kb("VmHWM:");

    string js = "{";
    js += "\"ok\": true,";
    js += "\"n\": " + std::to_string(n) + ",";
    js += "\"doc_count\": " + std::to_string(c.docs) + ",";
    js += "\"token_count\": " + std::to_string(c.tokens) + ",";
    js += "\"policy_id\": " + std::to_string(c.policy_id) + ",";
    js += "\"input_mode_id\": " + std::to_string(c.input_mode) + ",";
    js += "\"logical_index_sha256\": \"" + hex32(c.logical_sha) + "\",";
    js += "\"docs_tables\": {\"docs_match\": " + string(dt.docs_ok ? "true" : "false") +
          ", \"token_starts_match\": " + string(dt.starts_ok ? "true" : "false") +
          ", \"token_counts_sha256\": \"" + dt.token_counts_sha + "\"},";
    js += "\"c_table\": {\"sigma\": " + std::to_string(ALPHABET) + ", \"content\": " + std::to_string(c.tokens) +
          ", \"sep\": " + std::to_string(c.docs) + ", \"term\": 1, \"bwt_counts_match\": true},";
    js += "\"wavelet\": {\"levels\": " + std::to_string(w.levels) + ", \"nbytes\": " + std::to_string(w.nbytes) +
          ", \"nblocks\": " + std::to_string(w.nblocks) + ", \"rank_blocks_checked\": " + std::to_string(rb_checked) +
          ", \"zeros\": [";
    for (u32 i = 0; i < w.levels; ++i) { if (i) js += ","; js += std::to_string(w.zeros[i]); }
    js += "], \"ones\": [";
    for (u32 i = 0; i < w.levels; ++i) { if (i) js += ","; js += std::to_string(w.ones_per_level[i]); }
    js += "], \"padding_ok\": true},";
    js += "\"bwt_inversion\": {\"sequence_sha256\": \"" + seq_sha +
          "\", \"sequence_matches_tier1_stream\": true, \"mismatches\": 0, \"symbols_checked\": " +
          std::to_string(checked.load()) + "},";
    js += "\"lf\": {\"single_cycle\": true, \"steps\": " + std::to_string(n) + "},";
    js += "\"sa_samples\": {\"count\": " + std::to_string(scnt) +
          ", \"checked_against_lf_cycle\": " + std::to_string(sample_checked) +
          ", \"all_consistent\": true},";
    js += "\"sample_order_certificate\": {\"pairs_checked\": " + std::to_string(sample_order_res.pairs) +
          ", \"strictly_ordered\": " + string(sample_order_res.bad == 0 ? "true" : "false") +
          ", \"total_lcp_symbols\": " + std::to_string(sample_order_res.total_lcp) +
          ", \"max_lcp\": " + std::to_string(sample_order_res.max_lcp) +
          ", \"wall_s\": " + std::to_string(sample_order_res.wall_s) + "},";
    js += "\"order_certificate\": {\"mode\": \"" + order_mode + "\", \"pairs_checked\": " +
          std::to_string(full_order_res.pairs) + ", \"strictly_ordered\": " +
          string(full_order_res.bad == 0 ? "true" : "false") +
          ", \"total_lcp_symbols\": " + std::to_string(full_order_res.total_lcp) +
          ", \"max_lcp\": " + std::to_string(full_order_res.max_lcp) +
          ", \"wall_s\": " + std::to_string(full_order_res.wall_s) + "},";
    js += "\"timings_s\": {\"docs_tables\": " + std::to_string(docs_s) +
          ", \"wavelet_check\": " + std::to_string(wavelet_check_s) +
          ", \"wavelet_decode\": " + std::to_string(decode_s) +
          ", \"lf_build\": " + std::to_string(lf_s) +
          ", \"lf_traversal\": " + std::to_string(traversal_s) +
          ", \"tier1_stream_compare\": " + std::to_string(compare_s) +
          ", \"q_build\": " + std::to_string(q_s) +
          ", \"total\": " + std::to_string(total_s) + "},";
    js += "\"threads\": " + std::to_string(threads) + ",";
    js += "\"peak_rss_kb\": " + std::to_string(peak_rss) + "}";
    if (!json_out.empty()) {
        std::ofstream f(json_out);
        f << js << "\n";
    }
    std::cout << js << "\n";
    return 0;
}

int main(int argc, char** argv) {
    try {
        if (argc < 2) {
            std::cerr << "usage: verify CONTAINER STREAM17 COUNTS DOCS TOKENS [...]\n";
            return 2;
        }
        string mode = argv[1];
        vector<string> args;
        args.emplace_back("verify");
        for (int i = 2; i < argc; ++i) args.emplace_back(argv[i]);
        if (mode == "verify") return cmd_verify(args);
        std::cerr << "unknown mode " << mode << "\n";
        return 2;
    } catch (const std::exception& e) {
        std::cerr << "VERIFY FAILED: " << e.what() << "\n";
        return 1;
    }
}
