// scatter_sort - THE TAPE MACHINE, prototype.
//
// Replaces "sort positions with random-access LCE at every level" with
// "scatter rows into key-ordered bands once, then sort each band in memory".
//
//   scatter_sort --corpus C --out SA [--ram-gb G] [--threads T]
//                [--sample N] [--scratch DIR] [--keep-rows]
//
// Pipeline:
//   1. SAMPLE   positional stride sample -> recursive 24-byte windows ->
//               prefix BOUNDARIES. A sample suffices: bands only have to be
//               balanced, and every row is routed by a key COMPARISON, so a
//               sampling error can only unbalance a band, never misorder a row.
//   2. SCATTER  ONE sequential pass over the tape (T threads over contiguous
//               text ranges). Each row's 24-byte key is compared against the
//               boundaries and the row (key, position) is appended to that
//               band's file. Text is read exactly once and never again during
//               sorting; the sort is pure in-memory work on fixed-width rows.
//   3. SORT     per band, in RAM: compare keys as two big-endian u64s; only
//               rows whose 24-byte keys are EQUAL fall through to a real
//               suffix comparison. On web text that tie set is ~1% (and 97% of
//               that is uniform-byte runs) - see tools/binbwt/kgram_survey.
//   4. EMIT     bands are key ranges, so emitting them in boundary order IS
//               suffix order: the output is a plain concatenation.
//
// Output: the SA stream in the emitted-SSA format (48-byte header + u64/rank),
// which is exactly what --sa-sample-k 1 writes, so `sa_check` and the banked
// containers can verify it directly.
//
// THE LCP COLUMN IS A BAND STREAM, NOT A FILE. On the tape route (--tape-bands)
// every band carries its own LCP slice next to its SA stream - band_<i>.lcp,
// written before band_<i>.done - with the same lifecycle as the band itself:
// slice published -> consumer folds it -> slice deleted -> band_<i>.lcp.consumed.
// The merge that sorts a band already knows every adjacent LCP (it IS the
// comparison), so the whole column costs one store per row on top of the sort it
// was doing anyway, and residency stays K bands of slice, never n: a single
// 1.34n column file cannot be opened by a streaming consumer that only needs its
// own band (and at 10 GB that file was 13.39 GB resident against a 2n law).
//
// Convention: dollar (plain suffix order, shorter suffix smaller) - established
// empirically against the bin machine's own emitted SA on a 4 MB slice.

#include <algorithm>
#include <atomic>
#include <cinttypes>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <vector>
#include <map>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/resource.h>
#include <unistd.h>
#include <dirent.h>
#include <atomic>
#include <mutex>
#include <condition_variable>
#include <deque>
#include <functional>
#include <memory>
#include <fstream>
#include <sstream>

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;

static void die(const std::string& m) {
    std::fprintf(stderr, "scatter_sort: %s\n", m.c_str());
    std::exit(2);
}

// This is an address-space probe, not the band storage (which uses vectors).
// No explicit huge pages are requested here. Optional reservation flags must
// never force a smaller work unit before ordinary anonymous mmap is tried.
static bool tape_arena_reserve(u64 bytes) {
    const int plain = MAP_PRIVATE | MAP_ANONYMOUS;
    int flags = plain | MAP_NORESERVE;
    for (unsigned fallback = 0; fallback != 2; ++fallback) {
        void* probe = ::mmap(nullptr, (size_t)bytes, PROT_READ | PROT_WRITE,
                            flags, -1, 0);
        if (probe != MAP_FAILED) {
            ::munmap(probe, (size_t)bytes);
            std::fprintf(stderr, "SS_TAPE_ARENA bytes=%" PRIu64
                         " mechanism=anon fallback=%u role=reservation-probe\n", bytes, fallback);
            return true;
        }
        const int error = errno; // preserve before stdio or /proc reads
        struct rlimit limit{};
        ::getrlimit(RLIMIT_AS, &limit);
        unsigned long long vm_pages = 0;
        if (FILE* f = std::fopen("/proc/self/statm", "r")) {
            if (std::fscanf(f, "%llu", &vm_pages) != 1) vm_pages = 0;
            std::fclose(f);
        }
        std::fprintf(stderr,
            "SS_TAPE_ARENA_FAILED bytes=%" PRIu64
            " mechanism=anon flags=%s errno=%d strerror=%s"
            " rlimit_as_bytes=%llu vm_bytes=%llu\n",
            bytes, fallback ? "MAP_PRIVATE|MAP_ANONYMOUS" :
                "MAP_PRIVATE|MAP_ANONYMOUS|MAP_NORESERVE",
            error, std::strerror(error), (unsigned long long)limit.rlim_cur,
            vm_pages * (unsigned long long)::sysconf(_SC_PAGESIZE));
        if (!fallback) {
            std::fprintf(stderr, "SS_TAPE_ARENA_FALLBACK reason=mmap-noreserve-failed"
                         " bytes=%" PRIu64 " errno=%d\n", bytes, error);
            flags = plain;
        }
    }
    return false;
}

// ---------------------------------------------------------------------------
// LIVE DESCRIPTORS. The scatter holds band-part files and every band worker
// holds the bands it reads; when the count exceeds the limit the failure is a
// std::system_error out of a worker (rc=134), not a bad_alloc - the second
// 100 GB attempt died exactly there. /proc/self/fd is the only honest source
// (a hand counter drifts the moment an open fails), and it is one opendir.
// ---------------------------------------------------------------------------
static std::atomic<u64> FD_PEAK{0};
static u64 liveFdCount() {
    DIR* d = ::opendir("/proc/self/fd");
    if (!d) return 0;
    u64 n = 0;
    while (struct dirent* e = ::readdir(d))
        if (e->d_name[0] != '.') ++n;
    ::closedir(d);
    return n;                        // the opendir's own fd is counted, by one
}
static u64 noteFdPeak() {
    const u64 n = liveFdCount();
    if (n > FD_PEAK.load(std::memory_order_relaxed)) FD_PEAK.store(n);
    return n;
}
// THE PLAN'S CORPUS-READ COUNTER (G9). The plan must answer every class question
// from the survey's prefix cache; only a depth past the cache may fall through to
// a corpus window, and then the bytes are counted here. A zero on a fixture whose
// cache is deep enough is a measurement, not a printout.
static std::atomic<u64> PLAN_CORPUS_BYTES{0};
static std::atomic<u64> PLAN_CORPUS_CALLS{0};

static double now_sec() {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return double(ts.tv_sec) + 1e-9 * double(ts.tv_nsec);
}
static inline u64 bswap64(u64 x) { return __builtin_bswap64(x); }

// One keyed row carries 24 real bytes and a packed position/symbol.
// Finite tails are held separately and never receive a padded key.
struct Row {
    u64 klo, khi, kq, pos;   // 24-byte key (3 big-endian words) + packed pos/sym
};

static const u8* T = nullptr;
// N includes one structural END suffix at FILE_N. Its realization is chosen
// by preflight; comparisons exhaust the finite corpus before accessing END.
// Byte transport cells remain eight bits; position zero identifies the END BWT row.
static u64 N = 0, FILE_N = 0;
static u64 KEY_N = 0; // only positions with 24 real bytes may enter the key sorter
static constexpr u8 SENTINEL_SYMBOL = 0;
static const u8* REMAP = nullptr;   // optional: raw byte -> remapped symbol
// Two raw bytes -> their two remapped bytes, packed big-endian. A tie comparison
// then consumes 2 bytes per table lookup instead of 1.
static uint16_t PAIRMAP[65536];
static bool PAIRMAP_READY = false;
static inline void build_pairmap() {
    for (unsigned a = 0; a < 256; ++a)
        for (unsigned b = 0; b < 256; ++b) {
            const unsigned ma = REMAP ? REMAP[a] : a;
            const unsigned mb = REMAP ? REMAP[b] : b;
            PAIRMAP[(a << 8) | b] = (uint16_t)((ma << 8) | mb);
        }
    PAIRMAP_READY = true;
}
static inline u64 pack_sym(u64 p, u8 sym) { return p | (u64(sym) << 48); }
static inline u64 unpack_pos(u64 v) { return v & ((1ull << 48) - 1); }

// A complete 24-byte key, big-endian packed. Tail positions are forbidden.
static inline void key_at(u64 p, u64& klo, u64& khi, u64& kq) {
    if (p >= KEY_N) die("tail position passed to key_at");
    u8 b[24];
    std::memcpy(b, T + p, 24);
    if (REMAP) for (u64 i = 0; i < 24; ++i) b[i] = REMAP[b[i]];
    u64 lo, hi, q;
    std::memcpy(&lo, b, 8);
    std::memcpy(&hi, b + 8, 8);
    std::memcpy(&q, b + 16, 8);
    klo = bswap64(lo);
    khi = bswap64(hi);
    kq = bswap64(q);
}

// Full suffix comparison in dollar mode (shorter is smaller).
// `from` is safe to pass as 24: the comparator only reaches here when the first
// 24 key bytes are EQUAL, so comparing them again is pure waste (and it is the
// dominant cost of the tie set).
// The same comparison, but it also reports HOW FAR the two suffixes agree. The
// caller is the merge sort, where that number IS the adjacent-rank LCP - the value
// the finish otherwise re-derives later with 1.28e11 random text reads.
static inline int suf_cmp_lcp(u64 a, u64 b, u64 from, u64& lcp) {
    const u64 cap = std::min(FILE_N - a, FILE_N - b);
    lcp = from;
    u64 i = from;
    if (PAIRMAP_READY) {
        while (i + 2 <= cap) {
            const uint16_t x = PAIRMAP[(unsigned(T[a + i]) << 8) | T[a + i + 1]];
            const uint16_t y = PAIRMAP[(unsigned(T[b + i]) << 8) | T[b + i + 1]];
            if (x != y) {
                lcp = i + ((x >> 8) == (y >> 8) ? 1 : 0);
                return ((x >> 8) == (y >> 8)) ? (((x & 0xff) < (y & 0xff)) ? -1 : 1)
                                              : ((x < y) ? -1 : 1);
            }
            i += 2;
        }
        for (; i < cap; ++i) {
            const u8 xb = REMAP ? REMAP[T[a + i]] : T[a + i];
            const u8 yb = REMAP ? REMAP[T[b + i]] : T[b + i];
            if (xb != yb) { lcp = i; return xb < yb ? -1 : 1; }
        }
        lcp = cap;
        if (a == b) return 0;
        return (FILE_N - a) < (FILE_N - b) ? -1 : 1;
    }
    for (; i < cap; ++i) {
        const u8 xb = REMAP ? REMAP[T[a + i]] : T[a + i];
        const u8 yb = REMAP ? REMAP[T[b + i]] : T[b + i];
        if (xb != yb) { lcp = i; return xb < yb ? -1 : 1; }
    }
    lcp = cap;
    if (a == b) return 0;
    return (FILE_N - a) < (FILE_N - b) ? -1 : 1;
}

// THE SAME COMPARISON, counting what it WALKED. The fallback is the one place a
// band still walks the corpus, so it is the one place that needs a budget: on a
// genuinely periodic class the walk is O(corpus) per pair and the sort is
// quadratic, which is indistinguishable from a hang (MEASURED: a 200 KB periodic
// fixture did not finish in 120 s). A walk budget turns that into a loud failure
// with the numbers, in seconds.
static u64 g_wave_fallback_walk_max = 4ull << 30;   // bytes walked per band
static bool g_wave_fallback_walk_set = false;       // the knob overrode the derivation
static inline int suf_cmp_from_counted(u64 a, u64 b, u64 from, u64& walked) {
    const u64 cap = std::min(FILE_N - a, FILE_N - b);
    if (from >= cap) {
        if (a == b) return 0;
        return (FILE_N - a) < (FILE_N - b) ? -1 : 1;
    }
    u64 i = from;
    while (i + 8 <= cap) {
        u64 x, y;
        std::memcpy(&x, T + a + i, 8);
        std::memcpy(&y, T + b + i, 8);
        if (x != y) {
            u8 xs[8], ys[8];
            std::memcpy(xs, &x, 8);
            std::memcpy(ys, &y, 8);
            for (int j = 0; j < 8; ++j) {
                walked += 1;
                if (xs[j] != ys[j]) return xs[j] < ys[j] ? -1 : 1;
            }
        }
        walked += 8;
        i += 8;
    }
    for (; i < cap; ++i) {
        ++walked;
        const u8 xb = REMAP ? REMAP[T[a + i]] : T[a + i];
        const u8 yb = REMAP ? REMAP[T[b + i]] : T[b + i];
        if (xb != yb) return xb < yb ? -1 : 1;
    }
    if (a == b) return 0;
    return (FILE_N - a) < (FILE_N - b) ? -1 : 1;
}

static inline int suf_cmp_from(u64 a, u64 b, u64 from) {
    const u64 cap = std::min(FILE_N - a, FILE_N - b);
    if (from >= cap) {
        if (a == b) return 0;
        return (FILE_N - a) < (FILE_N - b) ? -1 : 1;
    }
    if (PAIRMAP_READY) {
        u64 i = from;
        while (i + 2 <= cap) {
            const uint16_t x = PAIRMAP[(unsigned(T[a + i]) << 8) | T[a + i + 1]];
            const uint16_t y = PAIRMAP[(unsigned(T[b + i]) << 8) | T[b + i + 1]];
            if (x != y) return x < y ? -1 : 1;
            i += 2;
        }
        for (; i < cap; ++i) {
            const u8 xb = REMAP ? REMAP[T[a + i]] : T[a + i];
            const u8 yb = REMAP ? REMAP[T[b + i]] : T[b + i];
            if (xb != yb) return xb < yb ? -1 : 1;
        }
        if (a == b) return 0;
        return (FILE_N - a) < (FILE_N - b) ? -1 : 1;
    }
    const u64 cap0 = cap;
    if (!REMAP) {   // fast path: identity alphabet, 8 bytes at a time
        u64 i = from;
        while (i + 8 <= cap) {
            u64 x, y;
            std::memcpy(&x, T + a + i, 8);
            std::memcpy(&y, T + b + i, 8);
            if (x != y) {
                u8 xs[8], ys[8];
                std::memcpy(xs, &x, 8);
                std::memcpy(ys, &y, 8);
                for (int j = 0; j < 8; ++j)
                    if (xs[j] != ys[j]) return xs[j] < ys[j] ? -1 : 1;
            }
            i += 8;
        }
        for (; i < cap; ++i)
            if (T[a + i] != T[b + i]) return T[a + i] < T[b + i] ? -1 : 1;
    } else {        // product alphabet: compare remapped symbols
        for (u64 i = from; i < cap0; ++i) {
            const u8 xb = REMAP[T[a + i]], yb = REMAP[T[b + i]];
            if (xb != yb) return xb < yb ? -1 : 1;
        }
    }
    if (a == b) return 0;
    return (FILE_N - a) < (FILE_N - b) ? -1 : 1;
}



// ---------------------------------------------------------------------------
// THE POOL: threads and buffers live for the WHOLE run.
//
// The first wave implementation spawned `threads` threads per wave and allocated
// `nparts x nbands` staging buffers per wave. With ~20 waves at the 2n cap that is
// 20 thread-spawn storms and 20 rounds of allocator churn - measured 34% of the
// wall as sys time. A wave should cost its work and nothing else.
// ---------------------------------------------------------------------------
struct Pool {
    std::vector<std::thread> ts;
    std::mutex mu;
    std::condition_variable cv, done;
    std::function<void(unsigned)> fn;
    u64 gen = 0;
    unsigned pending = 0;
    bool stop = false;
    explicit Pool(unsigned n) {
        for (unsigned i = 0; i < n; ++i) ts.emplace_back([this, i] { loop(i); });
    }
    ~Pool() {
        { std::lock_guard<std::mutex> lk(mu); stop = true; }
        cv.notify_all();
        for (auto& t : ts) t.join();
    }
    void run(const std::function<void(unsigned)>& f) {
        {
            std::unique_lock<std::mutex> lk(mu);
            fn = f;
            ++gen;
            pending = (unsigned)ts.size();
        }
        cv.notify_all();
        std::unique_lock<std::mutex> lk(mu);
        done.wait(lk, [&] { return pending == 0; });
    }
    void loop(unsigned i) {
        u64 seen = 0;
        for (;;) {
            std::function<void(unsigned)> f;
            {
                std::unique_lock<std::mutex> lk(mu);
                cv.wait(lk, [&] { return stop || gen != seen; });
                if (stop) return;
                seen = gen;
                f = fn;
            }
            f(i);
            {
                std::lock_guard<std::mutex> lk(mu);
                if (--pending == 0) done.notify_all();
            }
        }
    }
};

// ---------------------------------------------------------------------------
// WAVES: the scratch cap is a DESIGN CONSTRAINT, not a hope.
//
// The first version wrote every band to disc before sorting any of them, so peak
// scratch was the whole intermediate: 32 B x n = 42 TB at pile. Wrong by design.
// Now the work runs in WAVES: each wave owns a contiguous KEY RANGE big enough
// that (rows in wave) x (row bytes) <= scratch_cap, and each wave's rows are
// written, sorted, emitted and DELETED before the next wave is written. Peak
// scratch is therefore one wave, i.e. the cap, and the corpus is re-read once
// per wave (190 s at pile - nothing against the win).
//
// Order is preserved because a wave is a key range and waves run in ascending key
// order, so concatenating the waves' outputs IS suffix order.
// ---------------------------------------------------------------------------
// =========================== THE LCP-CARRYING MERGE ==========================
// Sorting a band with a comparison sort throws away the one thing the finish
// needs: how far each adjacent pair agreed. A bottom-up merge does not - the
// comparison that decides who goes next IS the cross-run LCP, and the classic
// merge identity finishes the job:
//
//   emitting e from run A, having last emitted from B:
//       lcp(e) = min( internal_lcp_of_B_head , cross_lcp )
//
// so the whole adjacent-LCP array costs ONE STORE per element on top of the
// comparisons the sort was making anyway. No inversion, no random scatter, no
// re-derivation: the finish's 1.28e11 random reads become a sequential stream.
//
// v[] is sorted in place; out_lcp[k] = LCP(v[k-1], v[k]) (out_lcp[0] = 0).
// Values >= 255 are recorded in `esc` as (rank, value).
// Exact row comparison that also yields the LCP. The three key words are
// big-endian, so an integer compare IS the byte order, and clz of the xor gives
// the number of leading EQUAL bytes for free. Only a full 24-byte tie falls
// through to the text.
static inline int row_cmp_lcp(const Row& a, const Row& b, u64& lcp) {
    if (a.klo != b.klo) {
        lcp = u64(__builtin_clzll(a.klo ^ b.klo)) >> 3;
        return a.klo < b.klo ? -1 : 1;
    }
    if (a.khi != b.khi) {
        lcp = 8 + (u64(__builtin_clzll(a.khi ^ b.khi)) >> 3);
        return a.khi < b.khi ? -1 : 1;
    }
    if (a.kq != b.kq) {
        lcp = 16 + (u64(__builtin_clzll(a.kq ^ b.kq)) >> 3);
        return a.kq < b.kq ? -1 : 1;
    }
    return suf_cmp_lcp(unpack_pos(a.pos), unpack_pos(b.pos), 24, lcp);
}

static void merge_sort_lcp(std::vector<Row>& v, std::vector<uint8_t>& out_lcp,
                           std::vector<std::pair<u64, u64>>& esc, u64 rank_base) {
    const size_t n = v.size();
    if (n < 2) { out_lcp.assign(n ? n : 0, 0); return; }
    std::vector<Row> buf(n);
    // FULL u64 values are carried through the levels: an element's index in an
    // intermediate buffer is NOT its final rank, so recording escapes at that point
    // attached them to the wrong ranks (measured: rank 279 with an escape of 297
    // against a true value of 14). Convert once, at the end, by final rank.
    std::vector<u64> lcp_a(n, 0), lcp_b(n, 0);
    Row* a = v.data();
    Row* b = buf.data();
    u64* la = lcp_a.data();
    u64* lb = lcp_b.data();
    for (size_t w = 1; w < n; w <<= 1) {
        for (size_t i0 = 0; i0 < n; i0 += 2 * w) {
            const size_t i1 = std::min(i0 + w, n), i2 = std::min(i0 + 2 * w, n);
            if (i1 >= i2) { for (size_t k = i0; k < i2; ++k) { b[k] = a[k]; lb[k] = la[k]; } continue; }
            size_t i = i0, j = i1, k = i0;
            int prev = 0;
            u64 l = 0;   // LCP(last emitted, other run's current head) == last cross
            while (i < i1 && j < i2) {
                u64 cross = 0;
                const int c = row_cmp_lcp(a[i], a[j], cross);
                if (c < 0) {
                    b[k] = a[i];
                    lb[k] = (k == i0 || prev == 1) ? la[i] : l;
                    prev = 1; ++i;
                } else {
                    b[k] = a[j];
                    lb[k] = (k == i0 || prev == 2) ? la[j] : l;
                    prev = 2; ++j;
                }
                l = cross;
                ++k;
            }
            while (i < i1) { b[k] = a[i]; lb[k] = (prev == 1) ? la[i] : l; prev = 1; ++i; ++k; }
            while (j < i2) { b[k] = a[j]; lb[k] = (prev == 2) ? la[j] : l; prev = 2; ++j; ++k; }
        }
        std::swap(a, b);
        std::swap(la, lb);
    }
    if (a != v.data()) {
        std::memcpy(v.data(), a, n * sizeof(Row));
        std::memcpy(lcp_a.data(), la, n * sizeof(u64));
    }
    out_lcp.assign(n, 0);
    for (size_t k = 0; k < n; ++k) {
        const u64 val = lcp_a[k];
        if (val >= 255) { esc.emplace_back(rank_base + k, val); out_lcp[k] = 255; }
        else out_lcp[k] = uint8_t(val);
    }
}

// ===========================================================================
// THE BAND BUDGET (see the call site in main for the reasoning). n appears in no
// numerator: the envelope gives the work unit, and the band count and the wave
// count are OUTPUTS.
// ===========================================================================
static constexpr u64 SS_SAFETY_PCT = 85;          // of the arena left after fixed + stage
static constexpr u64 SS_SCAN_CHUNK = 4u << 20;    // one windowed read buffer per thread
static constexpr u64 SS_CTL_BYTES = 64u << 20;    // paths, per-band bookkeeping, allocator overhead
// THE STAGING IS PROPORTIONAL: a percentage of the envelope with a small floor,
// never a 64 MiB..2 GiB clamp. The clamp is what made an honest small disk
// budget impossible (a 1 GiB envelope paid 64 MiB of staging, 6.25% of itself,
// plus 0.4 GiB of per-thread scan buffers, and the band unit fell under the
// 65,536-row fold floor: a 2 GB DISK budget refused for a RAM reason).
static constexpr u64 SS_STAGE_PCT = 5;           // % of the envelope
static constexpr u64 SS_STAGE_FLOOR = 32u << 20; // the smallest staging that is staging
static constexpr u64 SS_OVERSUBSCRIBE = 4;        // bands per worker per wave (work stealing needs >1)
// THE DISK FOOTPRINT OF ONE ROW IN A LIVE BAND FILE: the wire row (32) + the
// band's LCP slice (8) + its u8 column (1). MEASURED: the 100 GB run's peak live
// scratch (78,880,730,679 B) is exactly bands_per_wave x rows_per_band x 41.
static constexpr u64 SS_DISK_ROW_BYTES = 32 + 8 + 1;
// THE BUDGET SPLIT. Measured on the 10 GB / 6 GiB gate: peak 7.199 GiB =
// 4.5 GiB of band files + 2.7 GiB of emitted pieces (the 1100-piece window x
// 65,536 rows x 41 B). The two terms ADD; nothing else in scratch is n-sized.
static constexpr u64 SS_BAND_SHARE_PCT = 60;
static constexpr u64 SS_PIECE_SHARE_PCT = 40;
static constexpr u64 SS_PIECE_ROWS = 65536;
static constexpr u64 SS_PIECE_WINDOW_MAX = 1100;
static constexpr u64 SS_PIECE_WINDOW_MIN = 64;
// THE WAVE DESCENT. A wave class is a key PREFIX (plus an optional position slice
// for a point mass). Depth is DATA: the plan descends by the next key byte for as
// long as the class's rows exceed the goal, and the prefix path is interned in an
// arena (offset,len) instead of a fixed array. There is NO depth cap: the old
// `SS_WAVE_DEPTH_MAX = 16` plus `unsigned char pre[16]` is what turned the Pile's
// space class into a "point mass" at depth 16 (WAVE_SUBDIVISION.md). The only
// stop is a data one: a class that no key byte splits (every sampled row shares
// the next byte) goes to the point-mass branch, which must prove its order from
// the corpus or refuse.
static constexpr u64 SS_WAVE_TARGET_PCT = 80;     // plan to target x 0.8 (the band planner's rule)
// THE POSITION WINDOW's two constants. SAFETY_PCT plans the window BELOW the
// budget because rowsEst is a sample estimate (G8 measured <= 0.74 % error at 512
// MB): a window planned at 95 % of the budget cannot overrun it on estimate error,
// and the writer still counts bytes and dies past the budget (SS_SUBDIV_POSPEAK).
// MARGIN_BYTES is the statvfs headroom: the sorter never writes a window unless the
// scratch filesystem has the window PLUS this margin free.
static constexpr u64 SS_POS_SAFETY_PCT = 85;
static constexpr u64 SS_SCRATCH_MARGIN_BYTES = 50ull << 30;   // 50 GB
static constexpr u64 SS_ROWS_FLOOR = 65536;       // one fold band: below this the budget is broken
static constexpr u64 SS_BUDGET_RATIO_MAX = 90;    // the exit assertion: owned RSS <= 90% of the envelope

static u64 g_wave_key_bytes = 8;        // K: key bytes captured per row (knob)
static u64 g_wave_key_rounds = 5;       // tie rounds before the LCE fallback
// The key plane of ONE tie round is priced per ROW of the band, so the leaf's
// footprint can never depend on how deeply the DATA ties (a fully tied band gets
// a smaller window and more rounds, never a bigger arena).
// THE RUN-LENGTH DIGIT. A row whose captured key is a run of ONE symbol (the
// shape a space class has at the pile: sigma^L . rest, L in the thousands) ties
// with thousands of its neighbours across the whole window, and byte-extension
// separates them at ONE BYTE PER DOUBLING - log2(L/K) streaming reads per band,
// i.e. the design failing slowly. The ORDER of a run pair is decided by the RUN
// LENGTH, not by its bytes:
//
//   two rows with the same first symbol, L1 > L2: their first differing byte is
//   at d+L2, where row 1 still has sigma and row 2 has its terminator t2. So the
//   LONGER run sorts FIRST if t2 > sigma, and LAST if t2 < sigma. Across the two
//   families, a row whose terminator is BELOW sigma always precedes one whose
//   terminator is ABOVE it (compare at d+min(L): t_low < sigma < t_high).
//
// So the order digit vector is  (sigma, family, L, t, key[1..K))  with family
// 0 = (t < sigma), 1 = (run longer than the cap: t unknown), 2 = (t > sigma);
// within family 0 L ASCENDS, within family 2 L DESCENDS, and the unknown rows -
// which are >= any known L in either family - form the slice BETWEEN them. The
// class then collapses in ONE round instead of log2(L/K).
//
// The sweep computes L and t out of the SAME buffer it already holds: the walk
// is sequential memory inside the read window, capped (a capped row is simply
// "unknown" and takes the old path), and the cap hits are journaled.
// The cap is 64 KB because that is where the SHAPES live: the eofrun fixture's
// tail run is 32 KB and the pile's space runs are thousands of bytes long. The cap
// costs NOTHING in the sweep's walk (the walk stops at the first non-sigma byte)
// and only widens the read window's look-ahead, so a bigger cap is cheap; a row
// whose run outlives it is simply "unknown" and takes the byte-extension path.
static u64 g_wave_run_cap = 65536;      // L's cap (--wave-run-cap / XSA_WAVE_KEY_RUN_CAP)
static std::atomic<u64> RUNKEY_CAPPED{0}, RUNKEY_ROWS{0};
static std::atomic<u64> RUNKEY_FAM[3] = {{0}, {0}, {0}};
static constexpr u64 SS_WAVE_RUN_BYTES = 4 + 2;   // u32 L + u16 terminator, in the record
static inline u64 wavekey_rec_bytes() { return 8 + g_wave_key_bytes + SS_WAVE_RUN_BYTES; }
static constexpr u64 SS_WAVE_KEY_PLANE_BYTES = 32;
static constexpr u64 SS_WAVE_EXTRACT_GAP = 4096;      // merge reads across <= one page
static constexpr u64 SS_WAVE_EXTRACT_WINDOW = 2u << 20;
static u64 SS_WAVE_SMALL_ROWS = 64;                   // direct compare below this (XSA_WAVEKEY_SMALL)
static constexpr unsigned SS_WAVE_BUCKETS = 257;      // 256 symbols + the virtual END
static void read_window(int fd, u64 from, u64 want, std::vector<u8>& buf);


struct TapeBudget {
    u64 envelope = 0;        // the arena envelope this process may commit
    u64 scratch_budget = 0;  // THE DISK BUDGET the work unit is sized from
    u64 bytes_per_row = 0;   // the sort's own footprint of ONE row, term by term
    u64 bands_in_flight = 0; // K: band arenas that can hold rows at the same time
    u64 fixed = 0;           // read windows + the sorted sample + histograms + control
    u64 stage = 0;           // the scatter's append staging
    u64 arena = 0;           // what the band columns may use
    u64 cap_rows = 0;        // rows admitted across all bands at once (= arena / bpr)
    u64 rows_per_band = 0;   // THE WORK UNIT: the budget's band share, capped by the window
    u64 rows_per_band_budget = 0; // the budget's own unit (band share / (disk bpr x oversub x P))
    u64 rows_per_band_wave = 0;   // what the scratch window allows (>= budget -> budget binds)
    u64 arena_planned = 0;   // K bands of the unit: the rows the gate admits at most
    u64 arena_needed = 0;    // rows_per_band x bpr x P: what the unit needs of the arena
    u64 rows_per_wave = 0;   // an OUTPUT
    u64 rows_per_wave_arena = 0; // THE ARENA'S OWN WAVE SIZE (8+K+overhead) - a bound
    u64 rows_per_wave_disk = 0;  // the disk window's wave size (the other bound)
    const char* rows_per_wave_binding = "arena";
    u64 bands_per_wave = 0;  // an OUTPUT
    u64 waves = 0;           // an OUTPUT (n / rows_per_wave)
    u64 band_window = 0;     // bands_per_wave x rows_per_band x 41 B (the disk term)
    u64 piece_window = 0;    // pieces in flight (the other disk term)
    u64 piece_window_bytes = 0;
};

static TapeBudget tape_budget_plan(u64 envelope, u64 threads, u64 k_in_flight, bool lcp_on,
                                   u64 sample_slots, u64 n, u64 disc_cap_bytes, u64 row_bytes,
                                   u64 scratch_budget, u64 override_rows_per_band = 0) {
    TapeBudget b;
    b.envelope = envelope;
    b.scratch_budget = scratch_budget;
    // EVERYTHING the sorter holds per row. row_bytes IS THE WAVE RECORD,
    // 8 + K: the packed position/symbol plus the K key bytes the sweep captured
    // for it. THE KEY IS NOT A SECOND READ - it is carried by the row.
    //
    // The sort alone is 2 row planes (ping-pong) + one u64 LCP plane + the u8
    // column + the escape list + ONE priced key plane (a tie round's extraction)
    // + two u32 slot planes (the window a row is carrying travels with the row).
    // The merge arm's two u64 LCP planes are gone: a radix permutes every row's
    // index, so ONE plane stamped at the bucket boundaries is what carries the
    // column. 2 x (8+K) + 8+1+8+1 + 32 + 8 = 2 x (8+K) + 58 B/row.
    b.bytes_per_row = lcp_on
        ? (2 * row_bytes + 2 * 8 + 1 + 8 + 1 + SS_WAVE_KEY_PLANE_BYTES + 2 * 4 + 4 + 2)
        : (row_bytes + 8 + 1);
    b.bands_in_flight = std::max<u64>(1, k_in_flight);
    // The sample array can never be longer than the corpus, and the control
    // reserve is a function of the envelope (a 50 MB envelope cannot carry a
    // 64 MiB control term - that would price a process nobody runs).
    const u64 sample_bytes = (std::min<u64>(sample_slots, n) + 2) * 8;
    const u64 ctl = std::max<u64>(1u << 20, std::min<u64>(SS_CTL_BYTES, envelope / 64));
    b.fixed = threads * (SS_SCAN_CHUNK + 4096) + threads * 256 * 8 + sample_bytes + ctl;
    b.stage = std::max<u64>(SS_STAGE_FLOOR, envelope / 100 * SS_STAGE_PCT);
    if (b.stage > envelope / 4) b.stage = std::max<u64>(1, envelope / 4);
    const u64 overhead = b.fixed + b.stage;
    const u64 avail = envelope > overhead ? envelope - overhead : 0;
    b.arena = avail / 100 * SS_SAFETY_PCT;
    // THE LAW, ON THE DISK SIDE. Scratch holds the band files being sorted
    // (bands_per_wave x rows x 41 B) and the pieces already emitted
    // (piece_window x 65,536 x 41 B); the two ADD to the measured peak, so the
    // WORK UNIT comes from the DISK budget, not from the envelope. The RAM
    // statement of the same law is rows x 90 B x bands_in_flight <= arena; the
    // disk side is 1.8x stricter (4 bands per worker per wave x 41 B).
    const u64 wave_bands_target = SS_OVERSUBSCRIBE * b.bands_in_flight;
    const u64 band_bytes = scratch_budget / 100 * SS_BAND_SHARE_PCT;
    const u64 budget_rows = std::max<u64>(1, band_bytes / (SS_DISK_ROW_BYTES * wave_bands_target));
    const u64 disc_rows = std::max<u64>(1, (disc_cap_bytes - disc_cap_bytes / 20) / row_bytes);
    const u64 window_rows = std::max<u64>(1, disc_rows / wave_bands_target);
    b.rows_per_band = std::max<u64>(1, std::min(budget_rows, window_rows));
    b.rows_per_band_budget = budget_rows;
    b.rows_per_band_wave = window_rows;
    if (override_rows_per_band) b.rows_per_band = std::min(b.rows_per_band, override_rows_per_band);
    b.arena_needed = b.rows_per_band * b.bytes_per_row * b.bands_in_flight;
    b.cap_rows = std::max<u64>(b.rows_per_band, b.arena / std::max<u64>(1, b.bytes_per_row));
    // THE ARENA AS PLANNED: K bands of the unit (what the gate admits at most).
    const u64 nbands_target = std::max<u64>(1, std::min(disc_rows / b.rows_per_band, wave_bands_target));
    b.arena_planned = std::min(b.bands_in_flight, nbands_target) * b.rows_per_band;
    // ============ THE WAVE IS SIZED FROM THE ARENA, NOT FROM DISK ============
    // A wave's rows AND their captured keys have to fit in memory AT ONCE: the
    // sweep writes them and the leaf then sorts them without touching the corpus.
    // So the wave's row count is arena_bytes / (8 + K + working overhead) - which
    // is exactly cap_rows, the rows the arena holds at the priced bytes_per_row.
    // The disk's own rule (bands_per_wave x rows_per_band inside the scratch
    // share) is kept as the OTHER bound; the wave is the SMALLER of the two, and
    // which one bound it is journaled.
    b.rows_per_wave_arena = std::max<u64>(1, b.arena / std::max<u64>(1, b.bytes_per_row));
    b.rows_per_wave_disk = std::max<u64>(1, std::min(disc_rows, nbands_target * b.rows_per_band));
    b.rows_per_wave = std::max<u64>(1, std::min(b.rows_per_wave_arena, b.rows_per_wave_disk));
    b.rows_per_wave_binding = b.rows_per_wave_arena <= b.rows_per_wave_disk ? "arena" : "disk";
    b.bands_per_wave = std::max<u64>(1, (b.rows_per_wave + b.rows_per_band - 1) / b.rows_per_band);
    b.waves = std::max<u64>(1, (n + b.rows_per_wave - 1) / b.rows_per_wave);
    b.band_window = b.bands_per_wave * b.rows_per_band * SS_DISK_ROW_BYTES;
    b.piece_window = std::min(SS_PIECE_WINDOW_MAX, std::max(SS_PIECE_WINDOW_MIN,
        (scratch_budget / 100 * SS_PIECE_SHARE_PCT) / (SS_PIECE_ROWS * SS_DISK_ROW_BYTES)));
    b.piece_window_bytes = b.piece_window * SS_PIECE_ROWS * SS_DISK_ROW_BYTES;
    return b;
}

// ---------------------------------------------------------------------------
// THE ROW GATE: rows admitted into band arenas at once. This is what makes the
// arena bound hold when the DATA makes one band fatter than the quantile cut
// promised: a worker blocks until its band fits, so an oversize band costs
// concurrency, never budget. A band larger than the whole cap is admitted alone
// (nothing else is live) - the one case where the arena is a band's, not the
// plan's - and `peak` makes that visible.
// ---------------------------------------------------------------------------
struct RowGate {
    std::mutex mu;
    std::condition_variable cv;
    u64 cap, live = 0, peak = 0, waits = 0;
    explicit RowGate(u64 c) : cap(std::max<u64>(1, c)) {}
    void admit(u64 rows) {
        std::unique_lock<std::mutex> lk(mu);
        if (!(live == 0 || live + rows <= cap)) ++waits;
        cv.wait(lk, [&] { return live == 0 || live + rows <= cap; });
        live += rows;
        if (live > peak) peak = live;
    }
    void release(u64 rows) {
        {
            std::lock_guard<std::mutex> lk(mu);
            live -= rows;
        }
        cv.notify_all();
    }
    void shrink_to(u64 new_cap) {
        {
            std::lock_guard<std::mutex> lk(mu);
            cap = std::max<u64>(SS_ROWS_FLOOR, new_cap);
        }
        cv.notify_all();
    }
    u64 cap_now() {
        std::lock_guard<std::mutex> lk(mu);
        return cap;
    }
    u64 wait_count() {
        std::lock_guard<std::mutex> lk(mu);
        return waits;
    }
};

// ---------------------------------------------------------------------------
// THE RSS RECEIPT. ru_maxrss is the peak of EVERYTHING the process has mapped,
// which includes the corpus mapping - clean, reclaimable page cache that can
// never OOM the build but DOES scale with n. The budget assertion is therefore
// stated on the OWNED (anon) bytes, sampled from /proc/self/smaps_rollup, and the
// mapped figure is reported beside it so nothing is hidden.
// ---------------------------------------------------------------------------
struct RssMonitor {
    std::thread th;
    std::atomic<bool> stop{false};
    std::atomic<u64> peak_anon{0}, peak_file{0}, peak_total{0};
    // /proc/self/status carries the split natively (VmRSS / RssAnon / RssFile)
    // and costs a fraction of smaps_rollup's page-table walk on a 100 GB mapping.
    static bool sample(u64& anon, u64& file, u64& total) {
        FILE* f = std::fopen("/proc/self/status", "r");
        if (!f) return false;
        char line[256];
        anon = file = total = 0;
        bool any = false;
        while (std::fgets(line, sizeof line, f)) {
            unsigned long long kb = 0;
            if (std::sscanf(line, "VmRSS: %llu kB", &kb) == 1) { total = kb; any = true; }
            else if (std::sscanf(line, "RssAnon: %llu kB", &kb) == 1) anon = kb;
            else if (std::sscanf(line, "RssFile: %llu kB", &kb) == 1) file = kb;
        }
        std::fclose(f);
        return any;
    }
    void start() {
        th = std::thread([this] {
            while (!stop.load(std::memory_order_relaxed)) {
                u64 a = 0, f = 0, t = 0;
                if (sample(a, f, t)) {
                    if (a > peak_anon.load()) peak_anon.store(a);
                    if (f > peak_file.load()) peak_file.store(f);
                    if (t > peak_total.load()) peak_total.store(t);
                }
                for (int i = 0; i < 5 && !stop.load(std::memory_order_relaxed); ++i) ::usleep(100000);
            }
        });
    }
    void finish() {
        if (!th.joinable()) return;
        stop.store(true);
        th.join();
        u64 a = 0, f = 0, t = 0;   // one last sample: the receipt must include the tail
        if (sample(a, f, t)) {
            if (a > peak_anon.load()) peak_anon.store(a);
            if (f > peak_file.load()) peak_file.store(f);
            if (t > peak_total.load()) peak_total.store(t);
        }
    }
};

// Drop whatever the random tie walks left resident in the corpus mapping. The
// bytes stay in PAGE CACHE (this is MAP_PRIVATE on a clean file: nothing can be
// lost, no writeback happens), so a re-touch is a minor fault, not a read - but
// the pages leave the process's RSS, which is the number the budget is stated in.
static void madv_release(const u8* base, u64 bytes) {
    if (!base || !bytes) return;
    const u64 page = 4096;
    const u64 lo = (u64)(uintptr_t)base;
    if (bytes < page) return;
    const u64 span = bytes / page * page;
    (void)lo;
    ::madvise((void*)base, (size_t)span, MADV_DONTNEED);
}

// Read text bytes through a WINDOW: buffered sequential pread into a reused
// buffer, remapped once in place, so the pages live in PAGE CACHE and not in this
// process's RSS (a mapped sequential walk faults a page every 4 KB: measured
// 19 ns/position against 6.89 GB/s for buffered sequential reads).
static void read_window(int fd, u64 from, u64 want, std::vector<u8>& buf) {
    if (buf.size() < want) buf.resize(size_t(want));
    size_t got = 0;
    while (got < want) {
        ssize_t r = ::pread(fd, buf.data() + got, size_t(want) - got, off_t(from + got));
        if (r <= 0) die("pread text window");
        got += size_t(r);
    }
    if (REMAP) for (u64 i = 0; i < want; ++i) buf[i] = REMAP[buf[i]];
}

// Free a vector WITHOUT asking the allocator for anything (shrink_to_fit may
// reallocate; swap with an empty vector only releases). Used on the shrink path,
// where the process is already out of memory.
template <class V>
static void bswap_release(V& v) {
    V().swap(v);
}

// THE LOW-MEMORY BAND ARM (33 B/row: the rows themselves + the u8 column).
// In-place comparison sort, then the adjacent LCP by DIRECT comparison of the
// two neighbours - no ping-pong buffer, no u64 LCP arrays. It produces exactly
// the slice merge_sort_lcp produces (out_lcp[k] = LCP(v[k-1], v[k]), escapes for
// values >= 255), which the byte-identity gates check: the same run forced onto
// this arm must publish the same container. This is the arm a band falls back to
// when its planned arena cannot be allocated - a slower answer, never an abort.
static void sort_band_inplace(std::vector<Row>& v, std::vector<uint8_t>& out_lcp,
                              std::vector<std::pair<u64, u64>>& esc, u64 rank_base) {
    std::sort(v.begin(), v.end(), [](const Row& a, const Row& b) {
        if (a.klo != b.klo) return a.klo < b.klo;
        if (a.khi != b.khi) return a.khi < b.khi;
        if (a.kq != b.kq) return a.kq < b.kq;
        return suf_cmp_from(unpack_pos(a.pos), unpack_pos(b.pos), 24) < 0;
    });
    out_lcp.assign(v.size(), 0);
    esc.clear();
    for (size_t k = 1; k < v.size(); ++k) {
        u64 lcp = 0;
        suf_cmp_lcp(unpack_pos(v[k - 1].pos), unpack_pos(v[k].pos), 0, lcp);
        if (lcp >= 255) { esc.emplace_back(rank_base + k, lcp); out_lcp[k] = 255; }
        else out_lcp[k] = uint8_t(lcp);
    }
}

// A fence is a finite prefix, never padded with a corpus symbol.
struct TapeFence { u64 pos, depth; bool after=false; };
static int prefix_cmp(u64 a, u64 b, u64 depth) {
    const u64 cap = std::min({depth, FILE_N-a, FILE_N-b});
    for (u64 i=0; i<cap; ++i) {
        unsigned x=REMAP ? REMAP[T[a+i]] : T[a+i];
        unsigned y=REMAP ? REMAP[T[b+i]] : T[b+i];
        if (x != y) return x < y ? -1 : 1;
    }
    if (cap == depth || a == b) return 0;
    return FILE_N-a < FILE_N-b ? -1 : 1;
}
// A leaf's second cost term (WAVE_SUBDIVISION.md §3): the 1 MiB pages its own
// sampled positions occupy, as a fraction of the corpus. `pages` is the count,
// `samples` the leaf's sampled rows - the plan answers both without a corpus read.
struct TapeLeaf { TapeFence first; u64 samples; bool analytic; u64 pages = 0; };
static u64 g_tape_fence_bytes = 0;   // corpus bytes the band plan had to read
// Only oversized equal-prefix nodes descend. Multiplicity is retained: every
// entry is a sampled POSITION, not a distinct key. No runtime subdivision.
// `keycmp(a,b,depth)` compares two SAMPLED positions; the wave loop passes a
// comparator that answers from the survey's prefix cache, so the band plan costs
// zero corpus reads for every depth the cache covers (journaled otherwise).
static std::vector<TapeLeaf> plan_tape(std::vector<u64> positions, u64 stride,
                                     u64 target, u64 wave, u64 trailing,
                                     const std::function<int(u64,u64,u64)>& keycmp,
                                     const std::function<u32(u64)>& pageof,
                                     u64 page_unit, u64 page_n) {
    std::vector<TapeLeaf> leaves;
    const u64 goal=std::max<u64>(1, target*4/5);
    std::function<void(size_t,size_t,u64)> descend;
    descend = [&](size_t lo, size_t hi, u64 depth) {
        std::sort(positions.begin()+lo, positions.begin()+hi,
                  [&](u64 a,u64 b){return keycmp(a,b,depth)<0;});
        size_t pending=lo;
        auto emit = [&](size_t a,size_t b,bool analytic=false) {
            if (a<b) leaves.push_back({{positions[a],depth},u64(b-a),analytic});
        };
        for (size_t a=lo; a<hi;) {
            size_t b=a+1;
            while (b<hi && keycmp(positions[a],positions[b],depth)==0) ++b;
            if ((b-a)*stride > goal) {
                emit(pending,a); pending=b;
                // Prove the whole prefix class from the CORPUS, not samples.
                // A matching internal run disqualifies analytic termination.
                bool analytic=true;
                for (size_t j=a;j<b;++j) analytic &= positions[j]>=trailing;
                if (analytic) {
                        for (u64 p=0;p<trailing;++p) {
                        if (prefix_cmp(p,positions[a],depth)==0) { analytic=false; break; }
                    }
                    g_tape_fence_bytes += trailing;
                }
                if (analytic) {
                    emit(a,b,true);
                    // Close this exact prefix class, including any unsampled
                    // gap before the next sampled key in a normal empty leaf.
                    leaves.push_back({{positions[a],depth,true},0,false});
                }
                else if (depth==192) {
                    if ((b-a)*stride>target) std::fprintf(stderr,"TAPE_LEAF_AT_CAP rows=%llu wave=%llu depth=192\n",
                        (unsigned long long)((b-a)*stride),(unsigned long long)wave);
                    emit(a,b);
                } else descend(a,b,depth+24);
            } else if ((b-pending)*stride > goal) {
                emit(pending,a); pending=a;
            }
            a=b;
        }
        emit(pending,hi);
    };
    if (!positions.empty()) descend(0,positions.size(),24);
    // The first range normally extends below its sampled key. An analytic
    // range must instead start at its proved prefix, leaving unsampled lower
    // keys (and short finite tails) in an ordinary zero-estimate range.
    if (!leaves.empty() && leaves.front().analytic)
        leaves.insert(leaves.begin(),{{0,24},0,false});
    if (leaves.empty()) leaves.push_back({{0,24},0,false});
    u64 histogram[8]={}, largest=0;
    // THE LEAF'S PAGE FOOTPRINT. Every leaf carries a fence at the sampled
    // position where it starts; its own positions are not stored, so the count of
    // pages it touches is estimated from the sample DENSITY of its range - one
    // page per (page_unit / stride) sampled rows, capped by the corpus itself.
    // The number is an ESTIMATE and is journaled as one.
    // EXACT FOR THE SAMPLE: the distinct 1 MiB pages the leaf's own sampled
    // positions occupy (a lower bound on the pages the leaf's real rows touch,
    // and the only page number the plan is allowed to answer - a census costs
    // zero corpus reads).
    {
        std::vector<u32> pg;
        size_t a = 0;
        for (auto& leaf:leaves) {
            const size_t b = a + size_t(leaf.samples);
            pg.clear();
            for (size_t i = a; i < b; ++i) pg.push_back(pageof(positions[i]));
            std::sort(pg.begin(), pg.end());
            leaf.pages = u64(std::unique(pg.begin(), pg.end()) - pg.begin());
            a = b;
        }
    }
    for (const auto& leaf:leaves) {
        ++histogram[leaf.first.depth/24-1];
        largest=std::max(largest,leaf.samples*stride);
    }
    std::fprintf(stderr,"TAPE_DEPTH_HISTOGRAM wave=%llu",(unsigned long long)wave);
    for (unsigned i=0;i<8;++i) std::fprintf(stderr," depth%u=%llu",24*(i+1),(unsigned long long)histogram[i]);
    std::fprintf(stderr," max_estimated_rows=%llu target=%llu plan_target=%llu\n",
        (unsigned long long)largest,(unsigned long long)target,(unsigned long long)goal);
    return leaves;
}
static void sort_tape_keys(std::vector<Row>& rows, u64) {
    std::sort(rows.begin(),rows.end(),[](const Row& a,const Row& b) {
        if (a.klo!=b.klo) return a.klo<b.klo;
        if (a.khi!=b.khi) return a.khi<b.khi;
        if (a.kq!=b.kq) return a.kq<b.kq;
        return suf_cmp_from(unpack_pos(a.pos),unpack_pos(b.pos),24)<0;
    });
}

// ===========================================================================
// THE WAVE KEY: the leaf's keys are captured during the wave's OWN sweep.
//
// THE DEFECT THIS REPLACES. Ordering a band meant READING the corpus for keys
// the sweep had already had in its hands: the local arm walked its class's
// positions through a sliding window (one page touch per row) to rebuild the
// 24-byte key, and the radix leaf then read a second window per tie round. A
// band's rows are spread over the WHOLE corpus (a band is a key range, not a
// position range), so those per-band reads re-read the corpus once PER BAND -
// MEASURED at 3 GB as rchar/row 38.0 -> 184.7 while disc bytes/row stayed at
// 1.0001 -> 1.0002 because the re-reads were page-cache hits. Past the page
// cache that same shape is the 139 k rows/s wall.
//
// THE FIX, AND IT IS THE ONLY HONEST ONE: extract ONCE, during the sweep that
// already visits every position. The record the sweep writes is
//
//     (position | carried symbol, key[K])     = 8 + K bytes
//
// with key[i] = corpus byte at absolute offset kbase+i, kbase = W.preLen (the
// wave's own common prefix: every row of the wave is EQUAL there, so those bytes
// are worthless as digits and are never captured). Zero extra passes, zero
// extra seeks: the bytes are memcpy'd out of the read buffer the predicate just
// matched. The band's sort then needs NO corpus access for the captured window.
//
// THE LEAF IS AN IN-MEMORY MSD RADIX over those K bytes: 8-bit digits, 257
// buckets with bucket 0 = the virtual END (below every symbol, i.e. dollar mode
// exactly), ping-pong row planes. A split at digit g PROVES the LCP of the row
// that opens the new bucket (it is equal to its predecessor on [0,g) by the
// bucket invariant and differs at g), so the column falls out of the sort.
//
// TIES ARE THE ONLY THING THAT MAY COST ANOTHER READ. Rows equal on all K
// captured bytes go to a deeper pass that extracts the next window (K, 2K, 4K,
// CAPPED) for THOSE ROWS ONLY, in ascending position order so consecutive keys
// share a read. Whatever the cap leaves goes to the LCE fallback, walking from
// the depth the windows have already proved (never from byte 0). Both are
// journaled: extra passes and bytes are proportional to TIE ROWS, never to n.
// ===========================================================================

// THE WAVE KEY'S LEDGER. Summed over band workers by main and journaled as
// WAVE_KEY: rounds are bounded by the knob, extra_passes is how many tie rounds
// actually touched the corpus, and bytes_read is what those passes asked for.
struct WaveKeyStats {
    u64 rows = 0, key_bytes = 0, tie_rows = 0, rounds = 0, extra_passes = 0;
    u64 bytes_read = 0, syscalls = 0, fallback_rows = 0, no_shrink = 0;
    double t_radix = 0, t_extract = 0, t_fallback = 0;
};
struct WaveKeyTotals {
    std::atomic<u64> rows{0}, key_bytes{0}, tie_rows{0}, rounds{0}, rounds_max{0},
        extra_passes{0}, bytes_read{0}, syscalls{0}, fallback_rows{0}, no_shrink{0}, bands{0};
    void add(const WaveKeyStats& s) {
        rows += s.rows; key_bytes += s.key_bytes; tie_rows += s.tie_rows;
        rounds += s.rounds; extra_passes += s.extra_passes; bytes_read += s.bytes_read;
        syscalls += s.syscalls; fallback_rows += s.fallback_rows; no_shrink += s.no_shrink;
        bands += 1;
        u64 cur = rounds_max.load();
        while (s.rounds > cur && !rounds_max.compare_exchange_weak(cur, s.rounds)) {}
    }
};
static WaveKeyTotals WAVE_KEY;

// ---- THE RUN DIGIT, computed where the bytes are: the sweep's own buffer ----
// Writes L (the length of the run of `sigma` at [d, d+L)) and t (the terminator
// at d+L: 0 = END, else symbol+1, 257 = the cap was hit and t is UNKNOWN).
// `avail` bounds the walk by the REAL text so the padding past the end can never
// look like a run, and the cap bounds it by the knob (journaled).
static inline void wavekey_run_digit(const u8* q, u64 avail, u64 cap, u32& L, u16& t) {
    const u8 sigma = q[0];
    u64 l = 1;
    const u64 lim = std::min<u64>(avail, cap);
    while (l < lim && q[l] == sigma) ++l;
    L = u32(l);
    if (l >= avail) t = 0;                       // the text ends inside the run
    else if (l >= cap) t = 257;                  // capped: the terminator is unknown
    else t = u16(unsigned(q[l]) + 1u);
}

// One MSD level over [lo,hi): STABLE counting sort on `dig(i)` in [0,nbuckets),
// written to the ping-pong plane. The row payload (8+K bytes) travels with the
// row: after one scatter the index means something else.
static void wk_msd_level(const std::vector<u64>& cur, std::vector<u64>& alt,
                         const std::vector<u8>& curb, std::vector<u8>& altb,
                         const std::vector<u32>* curL, std::vector<u32>* altL,
                         const std::vector<u16>* curT, std::vector<u16>* altT,
                         u64 k, u64 lo, u64 hi,
                         const std::function<unsigned(u64)>& dig,
                         std::vector<u64>& starts) {
    starts.assign(SS_WAVE_BUCKETS + 1, 0);
    for (u64 i = lo; i < hi; ++i) ++starts[size_t(dig(i)) + 1];
    for (unsigned b = 0; b < SS_WAVE_BUCKETS; ++b) starts[b + 1] += starts[b];
    std::vector<u64> cursor(starts.begin(), starts.end() - 1);
    for (u64 i = lo; i < hi; ++i) {
        const unsigned b = dig(i);
        const u64 at = lo + cursor[b]++;
        alt[size_t(at)] = cur[size_t(i)];
        std::memcpy(&altb[size_t(at) * k], &curb[size_t(i) * k], size_t(k));
        // the run digit's own payload rides with the row (round 0's digits read it)
        if (curL) { (*altL)[size_t(at)] = (*curL)[size_t(i)]; (*altT)[size_t(at)] = (*curT)[size_t(i)]; }
    }
    for (unsigned b = 0; b <= SS_WAVE_BUCKETS; ++b) starts[b] += lo;
}

// Extract bytes [off, off+kk) of every row named by `items` (ASCENDING position)
// into `keys`, in ITEM order. ONE forward pass in position space: consecutive
// rows whose windows fit inside one window share one pread (a dense bucket costs
// one sequential read for all of them; a sparse one costs one page per row).
// Rows already past the end get zeros - their digit is the END bucket, decided
// from the position, never from these bytes.
// THE PER-CALL-SITE READ LEDGER. Every corpus read the band sort performs is
// named by the file:line that performed it, with the rows it served, so a
// bytes-per-row regression can be attributed to a SITE instead of a phase.
static std::atomic<u64> EXTRACT_SITE_BYTES[8] = {{0},{0},{0},{0},{0},{0},{0},{0}};
static std::atomic<u64> EXTRACT_SITE_ROWS[8] = {{0},{0},{0},{0},{0},{0},{0},{0}};
static std::atomic<u64> EXTRACT_SITE_CALLS[8] = {{0},{0},{0},{0},{0},{0},{0},{0}};
static void wk_extract(int fd, const std::vector<std::pair<u64, u64>>& items, u64 off, u64 kk,
                       std::vector<u8>& keys, WaveKeyStats& st, int site,
                       u64 bytes_before = 0) {
    keys.assign(items.size() * size_t(kk), 0);
    std::vector<u8> win;
    size_t i = 0;
    while (i < items.size()) {
        const u64 lo = items[i].first + off;
        if (lo >= FILE_N) { ++i; continue; }
        u64 hi = std::min<u64>(FILE_N, lo + kk);
        size_t j = i;
        while (j + 1 < items.size()) {
            const u64 q = items[j + 1].first + off;
            if (q >= FILE_N) break;
            if (q > hi + SS_WAVE_EXTRACT_GAP) break;
            const u64 qhi = std::min<u64>(FILE_N, q + kk);
            if (qhi - lo > SS_WAVE_EXTRACT_WINDOW) break;
            if (qhi > hi) hi = qhi;
            ++j;
        }
        if (hi <= lo)
            die("WAVEKEY_EXTRACT_FAIL: an extraction window of " + std::to_string(hi - lo) +
                " bytes at off=" + std::to_string(off) + " cannot advance (pos=" +
                std::to_string(items[i].first) + " n=" + std::to_string(FILE_N) + ")");
        read_window(fd, lo, hi - lo, win);   // REMAP applied here, once
        ++st.syscalls;
        st.bytes_read += hi - lo;
        for (size_t t = i; t <= j; ++t) {
            const u64 p = items[t].first + off;
            if (p >= FILE_N) continue;
            const u64 want = std::min<u64>(kk, FILE_N - p);
            std::memcpy(&keys[t * size_t(kk)], win.data() + (p - lo), size_t(want));
        }
        i = j + 1;
    }
    ++st.extra_passes;
    if (site >= 0 && site < 8) {
        EXTRACT_SITE_BYTES[site] += st.bytes_read - bytes_before;   // the DELTA this call read
        EXTRACT_SITE_ROWS[site] += items.size();
        EXTRACT_SITE_CALLS[site] += 1;
    }
}

// THE LEAF SORT. rows[] (P = packed position/symbol, Kb = the captured key plane)
// come back in exact suffix order; lcpv[k] = LCP(rows[k-1],rows[k]) (lcpv[0] = 0).
// `kbase` is the wave's common prefix: digit 0 of round 0 is byte kbase.
static void wavekey_sort_band(int fd, std::vector<u64>& P, std::vector<u8>& Kb,
                              std::vector<u32>& Lp, std::vector<u16>& Tp, u64 kbase,
                              u64 band_id, std::vector<u64>& lcpv, WaveKeyStats& st) {
    const u64 n = P.size();
    const u64 K = g_wave_key_bytes;
    std::vector<u64> origP;                     // XSA_WAVEKEY_VERIFY: the pre-sort multiset
    const bool wk_verify = ::getenv("XSA_WAVEKEY_VERIFY") != nullptr;
    if (wk_verify) origP = P;
    u64 perm_s = 0, perm_x = 0;
    if (wk_verify) for (const u64 pk : origP) { perm_s += pk; perm_x ^= pk; }
    auto check_perm = [&](const char* where, u64 a, u64 b) {
        if (!wk_verify) return;
        u64 s1 = 0, x1 = 0;
        for (const u64 pk : P) { s1 += pk; x1 ^= pk; }
        if (s1 != perm_s || x1 != perm_x)
            die(std::string("WAVEKEY_PERM_FAIL ") + where + " a=" + std::to_string(a) +
                " b=" + std::to_string(b) + " (rows lost or duplicated)");
    };
    lcpv.assign(size_t(n), 0);
    st.rows += n;
    st.key_bytes += n * K;
    if (n < 2) return;
    std::vector<u64> P2(n, 0);
    std::vector<u8> Kb2(n * size_t(K), 0);
    std::vector<u32> Lp2(n, 0);
    std::vector<u16> Tp2(n, 0);
    std::vector<u32> slot(n, 0xffffffffu), slot2(n, 0xffffffffu);   // the tie windows
    std::vector<u64> starts;
    std::vector<std::pair<u64, u64>> spans, nxt, small, residual;
    auto rem_of = [](u64 pk) { return FILE_N - unpack_pos(pk); };
    // the digit of ROUND 0: the in-row key plane, bucket 0 = END
    auto dig0 = [&](u64 lvl, u64 g, u64 i) -> unsigned {
        if (rem_of(P[size_t(i)]) <= g) return 0u;
        return unsigned(Kb[size_t(i) * size_t(K) + size_t(lvl)]) + 1u;
    };

    // ---- ROUND 0: THE CAPTURED WINDOW + THE RUN DIGIT. ZERO corpus access. ----
    // The order digit vector is (sigma, family, L, t, key[1..K)) - see the note at
    // g_wave_run_cap for the proof that this is the suffix order restricted to the
    // captured bytes plus the run. It is ordered by the SAME MSD radix as the tie
    // rounds (8-bit digits, 257 buckets, ping-pong planes); the difference is only
    // what a digit IS. Nothing here reads the corpus.
    const u64 t0 = now_sec();
    spans.assign(1, std::make_pair(u64(0), n));
    u64 covered = K;                       // bytes proved by the captured window
    u64 kbase_off = kbase;                 // the CURRENT window's absolute offset
    st.rounds = 1;
    // family: 0 = terminator below sigma, 1 = the run outlived the cap (unknown),
    // 2 = terminator above sigma. Within 0 L ascends, within 2 it descends, and the
    // unknowns are exactly the slice BETWEEN the two - which is where a longer run
    // belongs in both families.
    auto fam_of = [&](u64 i) -> unsigned {
        const u16 t = Tp[size_t(i)];
        if (t == 257) return 1u;
        const unsigned sigma = Kb[size_t(i) * size_t(K)];
        if (t == 0) return 0u;                       // END is below every symbol
        return (unsigned(t) - 1u) < sigma ? 0u : 2u;
    };
    auto dig_order = [&](u64 lvl, u64 i) -> unsigned {
        const u64 rem = rem_of(P[size_t(i)]);
        if (rem <= kbase) return 0u;                 // ends inside the wave prefix
        if (lvl == 0) return unsigned(Kb[size_t(i) * size_t(K)]) + 1u;
        const unsigned fam = fam_of(i);
        if (lvl == 1) return fam;
        if (lvl <= 5) {
            const unsigned shift = 8u * unsigned(5 - lvl);
            const unsigned b = (Lp[size_t(i)] >> shift) & 0xffu;
            return fam == 2u ? (255u - b) : b;
        }
        if (lvl == 6) return fam == 1u ? 0u : unsigned(Tp[size_t(i)]);   // 0..256
        const u64 j = lvl - 6;                       // key[1..K)
        if (rem <= kbase + j) return 0u;
        return unsigned(Kb[size_t(i) * size_t(K) + size_t(j)]) + 1u;
    };
    const u64 DLEV = K + 6;                  // sigma, family, L(4), t, key[1..K)
    // THE PING-PONG INVARIANT, AND THE REGION THAT HAS TO TRAVEL WITH IT. A level
    // scatters its big spans and leaves everything else where it is - but the
    // WRITE buffer is one level older than the read buffer, so every region the
    // previous level touched must be carried across: the previous level's PARENT
    // spans, not just its big ones (a level's scatter also lays out the singleton
    // and small buckets among its children, and carrying only `big` lost exactly
    // those rows - measured as a multiset mismatch at level 2).
    std::vector<std::pair<u64, u64>> prev_parent(1, std::make_pair(u64(0), n));
    for (u64 lvl = 0; lvl < DLEV && !spans.empty(); ++lvl) {
        std::vector<std::pair<u64, u64>> big, parent(spans);
        for (const auto& sp : spans) {
            if (sp.second - sp.first > SS_WAVE_SMALL_ROWS) big.push_back(sp);
            else small.push_back(sp);
        }
        if (big.empty()) { spans.clear(); break; }
        for (const auto& sp : prev_parent) {
            const size_t len = size_t(sp.second - sp.first);
            std::memcpy(&P2[size_t(sp.first)], &P[size_t(sp.first)], len * sizeof(u64));
            std::memcpy(&Kb2[size_t(sp.first) * size_t(K)], &Kb[size_t(sp.first) * size_t(K)],
                        len * size_t(K));
            std::memcpy(&Lp2[size_t(sp.first)], &Lp[size_t(sp.first)], len * sizeof(u32));
            std::memcpy(&Tp2[size_t(sp.first)], &Tp[size_t(sp.first)], len * sizeof(u16));
        }
        nxt.clear();
        for (const auto& sp : big) {
            const u64 lvlc = lvl;
            wk_msd_level(P, P2, Kb, Kb2, &Lp, &Lp2, &Tp, &Tp2, K, sp.first, sp.second,
                         [&](u64 i) { return dig_order(lvlc, i); }, starts);
            for (unsigned b = 0; b < SS_WAVE_BUCKETS; ++b) {
                const u64 s = starts[b], e = starts[b + 1];
                if (e - s > 1) nxt.emplace_back(s, e);
            }
        }
        P.swap(P2); Kb.swap(Kb2); Lp.swap(Lp2); Tp.swap(Tp2);
        check_perm("round0-level", lvl, big.size());
        prev_parent = parent;
        spans.swap(nxt);
    }
    for (const auto& sp : spans) small.push_back(sp);
    spans.clear();
    st.t_radix += now_sec() - t0;

    // THE CURRENT WINDOW, as the direct-comparison helpers see it. Round 0 reads
    // the captured plane (Kb, one row = K contiguous bytes); an extraction round
    // reads the plane its own pass filled, indexed through the u32 SLOT that
    // travelled with the row (a row's window is a row property, not an index).
    std::vector<u8>* wk_keys = nullptr;      // the window being sorted (null = Kb)
    std::vector<u32>* wk_slot = nullptr;     // row -> its slot in that window
    u64 wk_kk = K;
    auto byte_at = [&](u64 i, u64 j) -> u8 {
        if (!wk_keys) return Kb[size_t(i) * size_t(K) + size_t(j)];
        return (*wk_keys)[size_t((*wk_slot)[size_t(i)]) * size_t(wk_kk) + size_t(j)];
    };
    // The first index at which two rows differ INSIDE the current window.
    auto diverge = [&](u64 ia, u64 ib) -> u64 {
        const u64 la = rem_of(P[size_t(ia)]), lb = rem_of(P[size_t(ib)]);
        for (u64 j = 0; j < wk_kk; ++j) {
            const u64 g = kbase_off + j;
            const bool ea = la <= g, eb = lb <= g;
            if (ea || eb) {
                if (ea && eb) return la == lb ? wk_kk : j;   // equal length == same row
                return j;
            }
            if (byte_at(ia, j) != byte_at(ib, j)) return j;
        }
        return wk_kk;
    };
    auto less_at = [&](u64 ia, u64 ib) -> bool {
        const u64 la = rem_of(P[size_t(ia)]), lb = rem_of(P[size_t(ib)]);
        for (u64 j = 0; j < wk_kk; ++j) {
            const u64 g = kbase_off + j;
            const bool ea = la <= g, eb = lb <= g;
            if (ea || eb) return ea && eb ? la < lb : ea;
            const u8 xa = byte_at(ia, j), xb = byte_at(ib, j);
            if (xa != xb) return xa < xb;
        }
        return false;
    };

    // The ORDER-KEY comparison (round 0): the same total order the order digits
    // express, as a comparator, so a small span can be settled without paying for
    // 257-bucket counters per level.
    auto order_less = [&](u64 ia, u64 ib) -> bool {
        const u64 ra = rem_of(P[size_t(ia)]), rb = rem_of(P[size_t(ib)]);
        if (ra <= kbase || rb <= kbase) return ra < rb;
        const size_t ka = size_t(ia) * size_t(K), kb = size_t(ib) * size_t(K);
        if (Kb[ka] != Kb[kb]) return Kb[ka] < Kb[kb];
        const unsigned fa = fam_of(ia), fb = fam_of(ib);
        if (fa != fb) return fa < fb;
        const u32 La = Lp[size_t(ia)], Lb = Lp[size_t(ib)];
        if (La != Lb) return fa == 2u ? (La > Lb) : (La < Lb);
        if (Tp[size_t(ia)] != Tp[size_t(ib)]) return Tp[size_t(ia)] < Tp[size_t(ib)];
        const u64 lo = std::min(ra, rb);
        for (u64 j = 1; j < K; ++j) {
            if (kbase + j >= lo) return ra < rb;
            if (Kb[ka + size_t(j)] != Kb[kb + size_t(j)]) return Kb[ka + size_t(j)] < Kb[kb + size_t(j)];
        }
        return false;                              // equal on the ORDER key: a real tie
    };
    auto lcp_pair = [&](u64 ia, u64 ib) -> u64 {
        const u64 ra = rem_of(P[size_t(ia)]), rb = rem_of(P[size_t(ib)]);
        const u64 lo = std::min(ra, rb);
        if (lo <= kbase) return lo;                     // a suffix ends inside the prefix
        const size_t ka = size_t(ia) * size_t(K), kb = size_t(ib) * size_t(K);
        if (Kb[ka] != Kb[kb]) return kbase;
        const u64 La = Lp[size_t(ia)], Lb = Lp[size_t(ib)];
        if (La != Lb) return kbase + std::min<u64>(La, Lb);
        if (Tp[size_t(ia)] != Tp[size_t(ib)]) return kbase + La;
        for (u64 j = La + 1; j < K; ++j) {
            if (kbase + j >= lo) return lo;             // the shorter suffix ended
            if (Kb[ka + size_t(j)] != Kb[kb + size_t(j)]) return kbase + j;
        }
        return ~0ull;                                   // a genuine tie: rounds or LCE
    };

    // ---- the SMALL spans: direct comparison. mode 0 = the order key (round 0),
    // mode 1 = a byte window (an extraction round, read through the slot plane) ----
    auto settle_small = [&](std::vector<std::pair<u64, u64>>& todo, int mode,
                            std::vector<std::pair<u64, u64>>& carry) {
        std::vector<u64> idx, prow;
        std::vector<u8> kv;
        std::vector<u32> ks;
        for (const auto& sp : todo) {
            const u64 m = sp.second - sp.first;
            if (m < 2) continue;
            prow.assign(P.begin() + ptrdiff_t(sp.first), P.begin() + ptrdiff_t(sp.second));
            idx.resize(size_t(m));
            for (u64 i = 0; i < m; ++i) idx[size_t(i)] = i;
            if (mode == 0) {
                std::sort(idx.begin(), idx.end(), [&](u64 x, u64 y) {
                    return order_less(sp.first + x, sp.first + y);
                });
            } else {
                std::sort(idx.begin(), idx.end(), [&](u64 x, u64 y) {
                    return less_at(sp.first + x, sp.first + y);
                });
            }
            std::vector<u64> sorted(m, 0), slcp(m, 0);
            std::vector<u8> tie(m, 0);
            for (u64 i = 0; i < m; ++i) sorted[size_t(i)] = prow[size_t(idx[size_t(i)])];
            for (u64 i = 1; i < m; ++i) {
                const u64 ia = sp.first + idx[size_t(i - 1)], ib = sp.first + idx[size_t(i)];
                if (mode == 0) {
                    const u64 v = lcp_pair(ia, ib);
                    if (v == ~0ull) tie[size_t(i)] = 1;
                    else slcp[size_t(i)] = v;
                } else {
                    slcp[size_t(i)] = kbase_off + diverge(ia, ib);
                    if (slcp[size_t(i)] >= kbase_off + wk_kk) tie[size_t(i)] = 1;
                }
            }
            // THE PAYLOAD TRAVELS WITH THE ROW. Round 0 owns its keys (they are IN
            // the plane, so they are permuted with the rows); an extraction round
            // owns a slot NUMBER per row, and the key stays where it is - the slot
            // moves.
            std::vector<u32> kl(m, 0);
            std::vector<u16> kt(m, 0);
            if (mode == 0) {
                kv.resize(size_t(m) * size_t(K));
                for (u64 i = 0; i < m; ++i) {
                    const u64 src = sp.first + idx[size_t(i)];
                    std::memcpy(&kv[size_t(i) * size_t(K)], &Kb[size_t(src) * size_t(K)], size_t(K));
                    kl[size_t(i)] = Lp[size_t(src)];
                    kt[size_t(i)] = Tp[size_t(src)];
                }
            } else {
                ks.resize(size_t(m));
                for (u64 i = 0; i < m; ++i) ks[size_t(i)] = (*wk_slot)[size_t(sp.first + idx[size_t(i)])];
            }
            for (u64 i = 0; i < m; ++i) {
                P[size_t(sp.first + i)] = sorted[size_t(i)];
                if (mode == 0) {
                    std::memcpy(&Kb[size_t(sp.first + i) * size_t(K)],
                                &kv[size_t(i) * size_t(K)], size_t(K));
                    Lp[size_t(sp.first + i)] = kl[size_t(i)];
                    Tp[size_t(sp.first + i)] = kt[size_t(i)];
                } else {
                    (*wk_slot)[size_t(sp.first + i)] = ks[size_t(i)];
                }
                if (i) lcpv[size_t(sp.first + i)] = slcp[size_t(i)];
            }
            // runs still equal over the whole key go to the next round
            u64 i = 0;
            while (i < m) {
                u64 j = i + 1;
                while (j < m && tie[size_t(j)]) ++j;
                if (j - i > 1) carry.emplace_back(sp.first + i, sp.first + j);
                i = j;
            }
        }
    };

    std::vector<std::pair<u64, u64>> carry;
    if (!small.empty()) {
        settle_small(small, 0, carry);
        check_perm("round0-settle", 0, small.size());
        small.clear();
    }
    spans.swap(carry);
    carry.clear();

    // ---- THE RUN-AWARE LCP, and why it needs no corpus ----
    // With the run known, the LCP of two rows of one wave is decided by (L, t) in
    // almost every case: differing sigma -> kbase; differing L -> kbase+min(L);
    // equal L with differing t -> kbase+L; only rows equal in BOTH fall back to the
    // captured bytes, and a pair that survives those is a genuine tie (its value
    // comes from the deeper rounds or the LCE fallback).
    // The value every pair OUTSIDE a tie span must carry. Inside a tie span the
    // rounds stamp their own boundaries, and the pair that opens a span is decided
    // by the span's creation digit, i.e. it is the same value for every row of the
    // span - which is exactly what this pass computes.
    for (u64 i = 1; i < n; ++i) {
        const u64 v = lcp_pair(i - 1, i);
        if (v != ~0ull) lcpv[size_t(i)] = v;
    }


    // ---- the EXTRACTION ROUNDS: tie rows only, rising windows (K, 2K, 4K, ...) ----
    u64 woff = kbase + K;      // the absolute offset the next window starts at
    u64 last_woff = kbase;     // THE LOOP INVARIANT: every round starts strictly later
    u64 kk = K;
    u64 round0_tie = 0;
    for (const auto& sp : spans) round0_tie += sp.second - sp.first;
    u64 families[3] = {0, 0, 0};
    {
        u64 lhist[4] = {0, 0, 0, 0};   // L: 1, 2..8, 9..cap-1, capped
        const u64 lv = g_wave_run_cap;
        for (u64 i = 0; i < n; ++i) {
            ++families[fam_of(i)];
            if (Lp[size_t(i)] <= 1) ++lhist[0];
            else if (Lp[size_t(i)] <= 8) ++lhist[1];
            else if (Lp[size_t(i)] < lv) ++lhist[2];
            else ++lhist[3];
        }
        RUNKEY_ROWS += n;
        RUNKEY_FAM[0] += families[0]; RUNKEY_FAM[1] += families[1]; RUNKEY_FAM[2] += families[2];
        RUNKEY_CAPPED += lhist[3];
        std::fprintf(stderr,
            "SORT_RUNKEY band=%" PRIu64 " rows=%" PRIu64 " tie_rows=%" PRIu64
            " families=%" PRIu64 "/%" PRIu64 "/%" PRIu64 " l_hist=%" PRIu64 "/%" PRIu64
            "/%" PRIu64 "/%" PRIu64 " run_cap=%" PRIu64
            " rule=order=(sigma,family,L,t,key[1..K))\n",
            band_id, n, round0_tie, families[0], families[1], families[2],
            lhist[0], lhist[1], lhist[2], lhist[3], lv);
    }
    for (u64 round = 1; !spans.empty(); ++round) {
        if (round > g_wave_key_rounds) { residual.swap(spans); break; }
        u64 tie = 0;
        for (const auto& sp : spans) tie += sp.second - sp.first;
        if (tie < 2) { spans.clear(); break; }
        // THE WINDOW MUST ADVANCE, ALWAYS. A round that recomputed the same offset
        // would spin forever on a corpus it already read; the loop invariant is a
        // strict increase of the covered prefix, so assert it where it is set.
        if (woff <= last_woff) {
            die("WAVEKEY_OFFSET_FAIL: round " + std::to_string(round) + " starts at off=" +
                std::to_string(woff) + " which does not advance past the previous round's " +
                std::to_string(last_woff) + " (band " + std::to_string(band_id) +
                ", kbase " + std::to_string(kbase) + ")");
        }
        last_woff = woff;
        // the key plane is PRICED per row of the band, never per tie row of the data
        if (kk > (SS_WAVE_KEY_PLANE_BYTES * n) / tie) kk = (SS_WAVE_KEY_PLANE_BYTES * n) / tie;
        if (kk < 4) { residual.swap(spans); break; }
        const double tx0 = now_sec();
        std::vector<std::pair<u64, u64>> items;
        items.reserve(size_t(tie));
        for (const auto& sp : spans)
            for (u64 i = sp.first; i < sp.second; ++i)
                items.emplace_back(unpack_pos(P[size_t(i)]), i);
        std::sort(items.begin(), items.end());
        std::vector<u8> keys;
        const u64 bytes0 = st.bytes_read, calls0 = st.syscalls;
        wk_extract(fd, items, woff, kk, keys, st, 0, bytes0);   // site 0: tie round extraction
        const u64 round_bytes = st.bytes_read - bytes0, round_calls = st.syscalls - calls0;
        st.t_extract += now_sec() - tx0;
        st.tie_rows += tie;
        // THE WINDOW IS A ROW PROPERTY (keyradix's lesson): a u32 slot travels with
        // the row through every level, because an index-keyed table is stale after
        // the first scatter.
        // THE SLOT PLANE PING-PONGS EXACTLY LIKE THE ROW PLANES. It travels with
        // the row, so it has to survive the same swaps: a fresh all-0xff plane per
        // level loses the window of every region the level did not write, and the
        // small spans carrying those rows then index 0xffffffff (measured: SEGV).
        std::fill(slot.begin(), slot.end(), 0xffffffffu);
        std::fill(slot2.begin(), slot2.end(), 0xffffffffu);
        for (size_t t = 0; t < items.size(); ++t) slot[size_t(items[t].second)] = u32(t);
        wk_keys = &keys; wk_slot = &slot; wk_kk = kk; kbase_off = woff;
        if (::getenv("XSA_WAVEKEY_VERIFY")) {
            // THE EXTRACTION'S OWN ORACLE: every tie row's window must be the
            // corpus bytes at [woff, woff+kk), reached through its SLOT.
            for (const auto& sp : spans)
                for (u64 i = sp.first; i < sp.second; ++i) {
                    const u64 pp = unpack_pos(P[size_t(i)]);
                    const u8* kb = &keys[size_t(slot[size_t(i)]) * size_t(kk)];
                    const u64 have = FILE_N > pp + woff ? std::min<u64>(kk, FILE_N - pp - woff) : 0;
                    for (u64 j = 0; j < have; ++j) {
                        const unsigned want = REMAP ? REMAP[T[pp + woff + j]] : T[pp + woff + j];
                        if (kb[j] != want) {
                            std::fprintf(stderr,
                                "WAVEKEY_EXTRACT_FAIL band=%" PRIu64 " round=%" PRIu64
                                " pos=%" PRIu64 " off=%" PRIu64 " j=%" PRIu64
                                " got=%u want=%u slot=%u tie=%" PRIu64 "\n",
                                band_id, round, pp, woff, j, unsigned(kb[j]), want,
                                slot[size_t(i)], tie);
                            die("WAVEKEY_EXTRACT_FAIL: the extracted window is not the corpus");
                        }
                    }
                }
        }
        const double tr0 = now_sec();
        std::vector<std::pair<u64, u64>> bigspan;
        prev_parent.assign(1, std::make_pair(u64(0), n));   // full resync per round
        small.clear();   // the round's small spans accumulate across its levels
        for (u64 lvl = 0; lvl < kk && !spans.empty(); ++lvl) {
            const u64 g = woff + lvl;
            bigspan.clear();
            std::vector<std::pair<u64, u64>> parent(spans);
            for (const auto& sp : spans) {
                if (sp.second - sp.first > SS_WAVE_SMALL_ROWS) bigspan.push_back(sp);
                else small.push_back(sp);
            }
            if (bigspan.empty()) { spans.clear(); break; }
            const u64 lvlc = lvl, gc = g;
            auto digk = [&](u64 i) -> unsigned {
                if (rem_of(P[size_t(i)]) <= gc) return 0u;
                return unsigned(keys[size_t(slot[size_t(i)]) * size_t(kk) + size_t(lvlc)]) + 1u;
            };
            for (const auto& sp : prev_parent) {
                std::memcpy(&P2[size_t(sp.first)], &P[size_t(sp.first)],
                            size_t(sp.second - sp.first) * sizeof(u64));
                std::memcpy(&Kb2[size_t(sp.first) * size_t(K)], &Kb[size_t(sp.first) * size_t(K)],
                            size_t(sp.second - sp.first) * size_t(K));
            }
            for (const auto& sp : prev_parent)
                std::memcpy(&slot2[size_t(sp.first)], &slot[size_t(sp.first)],
                            size_t(sp.second - sp.first) * sizeof(u32));
            nxt.clear();
            for (const auto& sp : bigspan) {
                // scatter rows + key plane + slot plane together
                starts.assign(SS_WAVE_BUCKETS + 1, 0);
                for (u64 i = sp.first; i < sp.second; ++i) ++starts[size_t(digk(i)) + 1];
                for (unsigned b = 0; b < SS_WAVE_BUCKETS; ++b) starts[b + 1] += starts[b];
                std::vector<u64> cur(starts.begin(), starts.end() - 1);
                for (u64 i = sp.first; i < sp.second; ++i) {
                    const unsigned b = digk(i);
                    const u64 at = sp.first + cur[b]++;
                    P2[size_t(at)] = P[size_t(i)];
                    std::memcpy(&Kb2[size_t(at) * size_t(K)], &Kb[size_t(i) * size_t(K)], size_t(K));
                    slot2[size_t(at)] = slot[size_t(i)];
                }
                for (unsigned b = 0; b <= SS_WAVE_BUCKETS; ++b) starts[b] += sp.first;
                for (unsigned b = 0; b < SS_WAVE_BUCKETS; ++b) {
                    const u64 s = starts[b], e = starts[b + 1];
                    if (e - s > 1) nxt.emplace_back(s, e);
                    if (s > sp.first && e > s) lcpv[size_t(s)] = g;
                }
            }
            P.swap(P2); Kb.swap(Kb2); slot.swap(slot2);
            check_perm("extract-level", lvl, bigspan.size());
            prev_parent = parent;
            spans.swap(nxt);
        }
        for (const auto& sp : spans) small.push_back(sp);
        spans.clear();
        if (!small.empty()) { settle_small(small, 1, carry); small.clear(); }
        st.t_radix += now_sec() - tr0;
        u64 tie_after = 0;
        for (const auto& sp : carry) tie_after += sp.second - sp.first;
        if (tie_after > tie)
            die("WAVEKEY_TERMINATION_FAIL: band " + std::to_string(band_id) + " round " +
                std::to_string(round) + " GREW the tie set from " + std::to_string(tie) +
                " to " + std::to_string(tie_after) + " rows at off=" + std::to_string(woff) +
                " - a partition is not a partition");
        if (!carry.empty() && tie_after >= tie) {
            // A round that separates NOTHING is not a bug: it means these rows are
            // equal over the whole window, and the NEXT (doubled) window is what
            // separates them. What would be a bug is a loop that cannot end, and
            // that is excluded structurally: every round starts strictly later
            // (asserted above), the round count is capped, and what the cap leaves
            // goes to the LCE fallback under a counted WALK BUDGET. So this is a
            // receipt, not a failure.
            ++st.no_shrink;
            std::fprintf(stderr,
                "SORT_RUNKEY_NOSHRINK band=%" PRIu64 " round=%" PRIu64 " off=%" PRIu64
                " k=%" PRIu64 " rows_in=%" PRIu64 " rows_tied=%" PRIu64
                " note=equal-over-this-window;the-next-doubling-window-decides\n",
                band_id, round, woff, kk, tie, tie_after);
        }
        std::fprintf(stderr,
            "SORT_ROUND band=%" PRIu64 " round=%" PRIu64 " off=%" PRIu64 " k=%" PRIu64
            " rows_in=%" PRIu64 " rows_tied=%" PRIu64 " bytes_read=%" PRIu64
            " syscalls=%" PRIu64 " shrink=%d\n",
            band_id, round, woff, kk, tie, tie_after, round_bytes, round_calls,
            int(tie_after < tie));
        st.rounds = round + 1;
        spans.swap(carry);
        carry.clear();
        woff += kk;
        kk *= 2;
    }

    // ---- THE FALLBACK: the cap's leftovers. Walks from the PROVED depth. ----
    if (!residual.empty()) {
        const double tf0 = now_sec();
        const u64 walk_from = woff;
        u64 walked = 0;                       // bytes this band's fallback has compared
        u64 nextReport = g_wave_fallback_walk_max / 8 + 1;
        for (const auto& sp : residual) {
            st.fallback_rows += sp.second - sp.first;
            if (sp.second - sp.first > 1 && walked > nextReport) {
                nextReport += g_wave_fallback_walk_max / 8 + 1;
                std::fprintf(stderr,
                    "WAVEKEY_FALLBACK_PROGRESS band=%" PRIu64 " rows_so_far=%" PRIu64
                    " walked_bytes=%" PRIu64 " span=[%" PRIu64 ",%" PRIu64 ")"
                    " walk_from=%" PRIu64 " budget=%" PRIu64 "\n",
                    band_id, st.fallback_rows, walked, sp.first, sp.second, walk_from,
                    g_wave_fallback_walk_max);
            }
            std::sort(P.begin() + ptrdiff_t(sp.first), P.begin() + ptrdiff_t(sp.second),
                      [walk_from, &walked](u64 a, u64 b) {
                          int c = suf_cmp_from_counted(unpack_pos(a), unpack_pos(b), walk_from, walked);
                          if (walked > g_wave_fallback_walk_max)
                              die("WAVEKEY_FALLBACK_BUDGET: a band's LCE fallback compared " +
                                  std::to_string(walked) + " corpus bytes (budget " +
                                  std::to_string(g_wave_fallback_walk_max) +
                                  ") - the tie set the round cap left is periodic, not deep:"
                                  " byte-extension will not separate it in a bounded number of"
                                  " rounds. THE LEVERS: raise --wave-key-rounds (more doubling"
                                  " windows), raise --wave-run-cap (a longer run digit), or"
                                  " accept the refusal this shape is supposed to produce");
                          return c < 0;
                      });
            for (u64 i = sp.first + 1; i < sp.second; ++i) {
                u64 lcp = 0;
                suf_cmp_lcp(unpack_pos(P[size_t(i - 1)]), unpack_pos(P[size_t(i)]), walk_from, lcp);
                lcpv[size_t(i)] = lcp;
            }
            if (sp.first) {
                u64 lcp = 0;
                suf_cmp_lcp(unpack_pos(P[size_t(sp.first - 1)]), unpack_pos(P[size_t(sp.first)]),
                            std::min<u64>(lcpv[size_t(sp.first)], walk_from), lcp);
                lcpv[size_t(sp.first)] = lcp;
            }
        }
        st.t_fallback += now_sec() - tf0;
    }
    (void)covered;
    // ---- THE ORACLE GUARD (XSA_WAVEKEY_VERIFY=1) ----
    // A brute-force comparison sort of the SAME rows, through the corpus, on the
    // band that was just ordered. It exists for the tiny-scale pyramid: a
    // mechanism that is wrong says so at the band that is wrong, with the two
    // suffixes and the depth they diverge at, instead of a rank error later.
    if (::getenv("XSA_WAVEKEY_VERIFY")) {
        std::vector<u64> ref = P;
        std::sort(ref.begin(), ref.end(), [](u64 a, u64 b) {
            return suf_cmp_from(unpack_pos(a), unpack_pos(b), 0) < 0;
        });
        for (u64 i = 0; i < n; ++i) {
            if (ref[size_t(i)] != P[size_t(i)]) {
                const u64 a = unpack_pos(P[size_t(i)]), b = unpack_pos(ref[size_t(i)]);
                u64 lcp = 0;
                suf_cmp_lcp(a, b, 0, lcp);
                std::fprintf(stderr,
                    "WAVEKEY_VERIFY_FAIL band=%" PRIu64 " row=%" PRIu64 " kbase=%" PRIu64
                    " k=%" PRIu64 " got_pos=%" PRIu64 " want_pos=%" PRIu64 " lcp=%" PRIu64
                    " got_suffix=%.40s want_suffix=%.40s\n",
                    band_id, i, kbase, K, a, b, lcp,
                    (const char*)(T + a), (const char*)(T + b));
                die("WAVEKEY_VERIFY_FAIL: the band order disagrees with the brute-force suffix order");
            }
        }
        // and the column: every adjacent pair's LCP, brute force
        for (u64 i = 1; i < n; ++i) {
            u64 lcp = 0;
            suf_cmp_lcp(unpack_pos(P[size_t(i - 1)]), unpack_pos(P[size_t(i)]), 0, lcp);
            if (lcpv[size_t(i)] != lcp) {
                std::fprintf(stderr,
                    "WAVEKEY_VERIFY_LCP_FAIL band=%" PRIu64 " row=%" PRIu64
                    " got=%" PRIu64 " want=%" PRIu64 " pos=%" PRIu64 " prev=%" PRIu64 "\n",
                    band_id, i, lcpv[size_t(i)], lcp,
                    unpack_pos(P[size_t(i)]), unpack_pos(P[size_t(i - 1)]));
                die("WAVEKEY_VERIFY_LCP_FAIL: the LCP plane disagrees with a direct walk");
            }
        }
        std::fprintf(stderr, "WAVEKEY_VERIFY_OK band=%" PRIu64 " rows=%" PRIu64 " kbase=%" PRIu64
                     " k=%" PRIu64 "\n", band_id, n, kbase, K);
    }
}

#include "subdiv_survey.h"
#include "subdiv_descent.h"

int main(int argc, char** argv) {
    std::string corpus, out, scratch = "/tmp/ss_scratch", lcpOut, isaOut;
    u64 isaK = 1024;
    double ram_gb = 1.0;
    double scratch_cap_gb = 0.0;      // 0 = 2n (the operator's law)
    u64 threads = 32, par_bands = 0, sample_n = 4000000;
    bool keep_rows = false;
    std::string selftestOracle;
    std::string remapPath, sort_mode = "std", tapeBands, orderSample;
    bool noLcpSlices = false;   // A/B arm: the finish walks text (XSA_LCE_VERIFY=1)
    bool force_inplace = false; // A/B arm: the low-memory (in-place + LCE) band sort
    u64 sampleLo = 0, sampleCount = 4096;
    u64 pendingBands = 8;
    u64 budget_bytes = 0;       // THE ARENA ENVELOPE: what the process may commit
    u64 scratch_budget_bytes = 0; // THE DISK BUDGET the work unit is sized from
    double memory_gb = 0.0;     // the phase's --memory-gb, journaled (not used to size)
    // WAVE_SUBDIVISION.md knobs. --subdiv-strategy is the DEBUG override of the
    // plan's per-class cost decision (it can change what a descent COSTS, never
    // what it produces: both arms compare the same bytes against the same fence
    // prefixes). --subdiv-leaf-coverage-pct is the leaf criterion's second term.
    std::string subdiv_strategy = "auto";
    double leaf_coverage_pct = 5.0;
    u64 pos_budget_bytes = 0;   // the position-column (rolling file) disk budget
    // --subdiv-class=<text>: run ONLY the wave whose key range contains this key.
    // A measurement lever for the read-accounting gates (G3/G4): the same class at
    // two corpus scales, and one class's two strategies at 100 GB, without paying
    // for the other 300-odd waves. It is not a semantic knob - the surviving wave
    // is the same wave the full run would have executed.
    std::string subdiv_class;
    bool subdiv_class_given = false;
    // THE WAVE KEY: K bytes captured per row DURING the sweep (see the leaf sort's
    // note). K is a KNOB because it trades three things at once: the row record
    // (8+K B), the wave's arena (a wave's rows AND keys fit at once) and how many
    // rows a radix round can still tie. 0 = the default.
    u64 wave_key_bytes = 0;
    u64 wave_key_rounds = 0;

    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto nxt = [&]() { if (i + 1 >= argc) die("missing value for " + a); return std::string(argv[++i]); };
        if (a == "--order-sample-out") orderSample = nxt();
        else if (a == "--order-sample-lo") sampleLo = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a == "--order-sample-count") sampleCount = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a == "--tape-bands") tapeBands = nxt();
        else if (a == "--pending-bands") pendingBands = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a == "--selftest") selftestOracle = nxt();
        else if (a == "--corpus") corpus = nxt();
        else if (a == "--out") out = nxt();
        else if (a == "--scratch") scratch = nxt();
        else if (a == "--ram-gb") ram_gb = std::atof(nxt().c_str());
        else if (a == "--budget-bytes") budget_bytes = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a == "--scratch-budget-bytes") scratch_budget_bytes = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a == "--memory-gb") memory_gb = std::atof(nxt().c_str());
        else if (a == "--scratch-cap-gb") scratch_cap_gb = std::atof(nxt().c_str());
        else if (a == "--threads") threads = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a == "--par-bands") par_bands = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a == "--sample") sample_n = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a == "--keep-rows") keep_rows = true;
        else if (a == "--sort") sort_mode = nxt();
        else if (a == "--remap") remapPath = nxt();
        else if (a == "--lcp-out") lcpOut = nxt();
        else if (a == "--no-lcp-slices") noLcpSlices = true;
        else if (a == "--force-inplace-sort") force_inplace = true;
        else if (a == "--isa-sample-out") isaOut = nxt();
        else if (a == "--isa-sample-k") isaK = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a.rfind("--subdiv-strategy=", 0) == 0) subdiv_strategy = a.substr(18);
        else if (a == "--subdiv-strategy") subdiv_strategy = nxt();
        else if (a.rfind("--subdiv-position-budget-bytes=", 0) == 0) pos_budget_bytes = std::strtoull(a.substr(31).c_str(), nullptr, 10);
        else if (a.rfind("--subdiv-leaf-coverage-pct=", 0) == 0) leaf_coverage_pct = std::atof(a.substr(27).c_str());
        else if (a.rfind("--subdiv-class=", 0) == 0) { subdiv_class = a.substr(15); subdiv_class_given = true; }
        else if (a.rfind("--wave-key-bytes=", 0) == 0) wave_key_bytes = std::strtoull(a.substr(17).c_str(), nullptr, 10);
        else if (a == "--wave-key-bytes") wave_key_bytes = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a.rfind("--wave-key-rounds=", 0) == 0) wave_key_rounds = std::strtoull(a.substr(18).c_str(), nullptr, 10);
        else if (a == "--wave-key-rounds") wave_key_rounds = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a.rfind("--wave-run-cap=", 0) == 0) g_wave_run_cap = std::strtoull(a.substr(15).c_str(), nullptr, 10);
        else if (a == "--wave-run-cap") g_wave_run_cap = std::strtoull(nxt().c_str(), nullptr, 10);
        else if (a.rfind("--wave-fallback-walk-max=", 0) == 0) { g_wave_fallback_walk_max = std::strtoull(a.substr(26).c_str(), nullptr, 10); g_wave_fallback_walk_set = true; }
        else if (a == "--wave-fallback-walk-max") { g_wave_fallback_walk_max = std::strtoull(nxt().c_str(), nullptr, 10); g_wave_fallback_walk_set = true; }
        else if (a == "--subdiv-leaf-coverage-pct") leaf_coverage_pct = std::atof(nxt().c_str());
        else if (a == "--subdiv-position-budget-bytes") pos_budget_bytes = std::strtoull(nxt().c_str(), nullptr, 10);
        else die("unknown arg " + a);
    }
    (void)sort_mode;
    // THE SAME THREE KNOBS FOR `xsa build`, WHICH CANNOT PASS THEM AS FLAGS YET:
    // the product route (xsa/src/chain.rs) builds the producer's argv from a fixed
    // list, so a knob that only exists as a CLI flag would be unreachable from the
    // one command the pile run actually uses. The environment is how the existing
    // A/B levers travel too (XSA_LCE_VERIFY). Flags still win, and the source of
    // every value is journaled.
    std::string knob_source = "default";
    if (const char* e = ::getenv("XSA_SUBDIV_POSITION_BUDGET_BYTES")) {
        pos_budget_bytes = std::strtoull(e, nullptr, 10);
        knob_source = "env";
    }
    if (const char* e = ::getenv("XSA_SUBDIV_STRATEGY")) {
        subdiv_strategy = e;
        knob_source = "env";
    }
    if (const char* e = ::getenv("XSA_SUBDIV_LEAF_COVERAGE_PCT")) {
        leaf_coverage_pct = std::atof(e);
        knob_source = "env";
    }
    if (knob_source == "env" && (subdiv_strategy != "auto" || pos_budget_bytes || leaf_coverage_pct != 5.0))
        knob_source = "env+flags(cli wins)";
    std::fprintf(stderr,
        "SS_SUBDIV_KNOBS strategy=%s position_budget_bytes=%" PRIu64
        " leaf_coverage_pct=%.2f source=%s\n",
        subdiv_strategy.c_str(), pos_budget_bytes, leaf_coverage_pct, knob_source.c_str());
    if (subdiv_strategy != "auto" && subdiv_strategy != "local" && subdiv_strategy != "global")
        die("--subdiv-strategy must be auto|local|global (got " + subdiv_strategy + ")");
    if (!(leaf_coverage_pct > 0.0 && leaf_coverage_pct <= 100.0))
        die("--subdiv-leaf-coverage-pct must be in (0,100]");
    // THE WAVE KEY'S KNOBS. The env names exist because `xsa build` builds the
    // producer's argv from a fixed list, so a flag-only knob would be unreachable
    // from the one command the pile run uses. FLAGS WIN over the environment.
    {
        std::string wk_source = "default";
        if (const char* e = ::getenv("XSA_WAVE_KEY_BYTES")) {
            if (!wave_key_bytes) { wave_key_bytes = std::strtoull(e, nullptr, 10); wk_source = "env"; }
        }
        if (const char* e = ::getenv("XSA_WAVE_KEY_ROUNDS")) {
            if (!wave_key_rounds) { wave_key_rounds = std::strtoull(e, nullptr, 10); wk_source = "env"; }
        }
        if (const char* e = ::getenv("XSA_WAVE_KEY_RUN_CAP")) g_wave_run_cap = std::strtoull(e, nullptr, 10);
        if (const char* e = ::getenv("XSA_WAVE_FALLBACK_WALK_MAX")) {
            g_wave_fallback_walk_max = std::strtoull(e, nullptr, 10);
            g_wave_fallback_walk_set = true;
        }
        if (!wave_key_bytes) wave_key_bytes = 8;
        if (!wave_key_rounds) wave_key_rounds = 5;
        if (wave_key_bytes < 1 || wave_key_bytes > 1024)
            die("--wave-key-bytes must be in [1,1024] (got " + std::to_string(wave_key_bytes) + ")");
        if (wave_key_rounds < 1 || wave_key_rounds > 8)
            die("--wave-key-rounds must be in [1,8] (got " + std::to_string(wave_key_rounds) + ")");
        g_wave_key_bytes = wave_key_bytes;
        g_wave_key_rounds = wave_key_rounds;
        if (const char* e = ::getenv("XSA_WAVEKEY_SMALL")) SS_WAVE_SMALL_ROWS = std::strtoull(e, nullptr, 10);
        if (g_wave_run_cap < 2 || g_wave_run_cap > (1u << 22))
            die("--wave-run-cap must be in [2,4194304] (got " + std::to_string(g_wave_run_cap) + ")");
        std::fprintf(stderr,
            "SS_WAVE_KEY_KNOB run_cap=%" PRIu64 " key_bytes=%" PRIu64 " rounds=%" PRIu64
            " covered_bytes=%" PRIu64 " record_bytes=%" PRIu64 " fallback_walk_max=%" PRIu64
            " source=%s"
            " rule=keys-captured-during-the-wave-sweep;ties-get-doubling-windows;residual-to-LCE\n",
            g_wave_run_cap, g_wave_key_bytes, g_wave_key_rounds,
            g_wave_key_bytes * ((u64(1) << g_wave_key_rounds) - 1),
            wavekey_rec_bytes(), g_wave_fallback_walk_max, wk_source.c_str());
    }
    if (corpus.empty() || (out.empty() && tapeBands.empty())) die("--corpus and --out required");

    if (!selftestOracle.empty() && !tapeBands.empty()) die("--selftest requires --out");
    if (!tapeBands.empty() && (!pendingBands || keep_rows))
        die("tape bands require K>0 and no keep-rows");
    // ================= THE DESCRIPTOR ENVELOPE ==============================
    // The second 100 GB attempt died with
    //     terminate called after throwing an instance of 'std::system_error'  (rc=134)
    // while the budget law itself was right (rows_per_band 659,875 came from the
    // envelope): the run was out of DESCRIPTORS, because it held
    // nbands x nparts band-part files open at once (4x K bands x --threads
    // parts) AND K was the thread count. Both halves are fixed here and in the
    // band workers / the scatter (one open part file per scan thread, closed the
    // moment the thread moves to another band).
    //
    // This is the third leg: raise RLIMIT_NOFILE to what the run needs, bounded by
    // the HARD limit and a sane maximum, and journal the three numbers - a soft
    // limit that cannot hold the projection is a CONFIGURATION error, loud here,
    // never a std::system_error out of a worker thread later.
    u64 fd_soft = 0, fd_hard = 0, fd_wanted = 0;
    {
        struct rlimit rl{};
        if (::getrlimit(RLIMIT_NOFILE, &rl) != 0) die("getrlimit(RLIMIT_NOFILE)");
        const u64 soft0 = (u64)rl.rlim_cur, hard = (u64)rl.rlim_max;
        // One descriptor per pool thread (the scan's part file), one per band a
        // worker is reading or publishing, and the long-lived ones (corpus, remap,
        // out, sym, manifest, guides). The wave's band count is at most
        // SS_OVERSUBSCRIBE x K, which is what the second term prices.
        fd_wanted = SS_OVERSUBSCRIBE * std::max<u64>(1, pendingBands) + 2 * std::max<u64>(1, threads) + 64;
        const u64 sane_max = 1u << 20;
        const u64 ceiling = std::min<u64>(hard, sane_max);
        const u64 want = std::min<u64>(std::max<u64>(soft0, fd_wanted), ceiling);
        if (want > soft0) {
            struct rlimit nr = rl;
            nr.rlim_cur = (rlim_t)want;
            if (::setrlimit(RLIMIT_NOFILE, &nr) != 0 && fd_wanted > soft0)
                die("RLIMIT_NOFILE: this run projects " + std::to_string(fd_wanted) +
                    " descriptors, the soft limit is " + std::to_string(soft0) +
                    " and raising it to " + std::to_string(want) + " failed (hard " +
                    std::to_string(hard) + ")");
        }
        struct rlimit got{};
        if (::getrlimit(RLIMIT_NOFILE, &got) != 0) die("getrlimit(RLIMIT_NOFILE) after raise");
        fd_soft = (u64)got.rlim_cur;
        fd_hard = (u64)got.rlim_max;
        std::fprintf(stderr,
            "SS_TAPE_FDS soft=%" PRIu64 " hard=%" PRIu64 " wanted=%" PRIu64
            " soft0=%" PRIu64 " fd_ceiling=%" PRIu64 " rule=raise to wanted, bounded by "
            "min(hard,%" PRIu64 ") bands_per_wave_max=%" PRIu64 " threads=%" PRIu64 "\n",
            fd_soft, fd_hard, fd_wanted, soft0, std::min<u64>(hard, u64(1) << 20), u64(1) << 20,
            SS_OVERSUBSCRIBE * std::max<u64>(1, pendingBands), std::max<u64>(1, threads));
        noteFdPeak();
    }
    int fd = ::open(corpus.c_str(), O_RDONLY);
    struct stat st{};
    if (fd < 0 || ::fstat(fd, &st)) die("cannot open/stat corpus");
    FILE_N = (u64)st.st_size;
    if (!FILE_N) die("empty corpus");
    N = FILE_N + 1; // the END suffix exists in both realizations
    KEY_N = FILE_N >= 24 ? FILE_N - 23 : 0;
    // THE FALLBACK'S WALK BUDGET, in the unit the work is actually done in: the
    // corpus bytes a band's LCE comparisons may walk. Prose needs a few times the
    // corpus per band (MEASURED 4 GiB on a 1.4 M-row band of the 150 MB slice), a
    // periodic class needs O(n^2) and must fail instead of spinning. So: 64x the
    // corpus, floored at 4 GiB; the knob overrides both.
    if (!g_wave_fallback_walk_set)
        g_wave_fallback_walk_max = std::max<u64>(4ull << 30, 64ull * FILE_N);
    T = (const u8*)::mmap(nullptr, (size_t)FILE_N, PROT_READ, MAP_PRIVATE, fd, 0);
    if (T == MAP_FAILED) die("mmap corpus");
    // NO MADV_WILLNEED: it pulls the WHOLE corpus into this process's RSS before a
    // single row is sorted, which is precisely the n-scaling term the budget
    // forbids. Every full-corpus pass below reads through a WINDOW (pread into a
    // reused buffer) and the mapping is only touched by the RANDOM tie walks of
    // the sort, which are followed by madv_release().
    std::vector<u8> remapBuf;
    if (!remapPath.empty()) {
        int rf = ::open(remapPath.c_str(), O_RDONLY);
        if (rf < 0) die("cannot open remap");
        remapBuf.resize(256);
        if (::read(rf, remapBuf.data(), 256) != 256) die("remap short read");
        ::close(rf);
        REMAP = remapBuf.data();
    }
    // END is virtual: byte cells carry only corpus bytes. SA position zero
    // identifies the exceptional BWT row, independently of its transport cell.
    bool used[256]{};
    for (u64 p = 0; p < FILE_N; ++p) used[T[p]] = true;
    unsigned present = 0;
    for (unsigned c = 0; c < 256; ++c) present += used[c];
    if (REMAP) {
        bool seen[256]{};
        int previous = -1;
        for (unsigned c = 0; c < 256; ++c) {
            if (seen[REMAP[c]]) die("remap must be a permutation");
            seen[REMAP[c]] = true;
            if (used[c]) {
                if (int(REMAP[c]) <= previous) die("remap does not preserve byte order");
                previous = REMAP[c];
            }
        }
    }
    // The inherited finisher still interprets cell zero as END. Refuse an
    // ambiguous tape until that consumer supports the structural END row.
    if (!tapeBands.empty())
        for (unsigned c = 0; c < 256; ++c)
            if (used[c] && (REMAP ? REMAP[c] : c) == 0)
                die("tape consumer reserves cell zero; virtual END consumer required");
    if (!tapeBands.empty() && !lcpOut.empty())
        die("--lcp-out is the one-file column (non-tape); tape bands emit per-band slices");
    // THE DEFAULT PATH: the tape route always produces the LCP column, as one
    // slice per band. --no-lcp-slices is the A/B arm that reproduces the old
    // LCE-verify route (the finish then walks the corpus for every endpoint).
    const bool lcpOn = tapeBands.empty() ? !lcpOut.empty() : !noLcpSlices;
    std::fprintf(stderr, "SS_LCP_ARM lcp_source=%s slices=%d\n",
                 lcpOn ? (tapeBands.empty() ? "column-file" : "sorter-bands") : "none",
                 int(lcpOn && !tapeBands.empty()));
    std::fprintf(stderr, "END_SYMBOL mode=virtual position=%" PRIu64 " multiplicity=1 rank=0\n", FILE_N);
    std::fprintf(stderr, "END_FORMAT k=%u ends_in_sentinel=1 end_code=none\nTAIL_GROUP rows=%" PRIu64 "\n", present, N - KEY_N);
    build_pairmap();
    // SYMBOL ACCESS ON THE SENTINEL-TERMINATED TEXT: the corpus bytes through the
    // product remap, and index FILE_N = the sentinel symbol 0.
    auto sym_at = [](u64 p) -> unsigned {
        if (p >= FILE_N) return SENTINEL_SYMBOL;
        return REMAP ? REMAP[T[p]] : T[p];
    };

    // THE WIRE ROW: (position|carried symbol, key[K], run length L, terminator t).
    // The 24-byte in-row key that a comparison sort needed is GONE - the radix
    // leaf never compares 24-byte keys, and everything it does order is what the
    // sweep captured: the K bytes, and the RUN the row starts with.
    const u64 row_bytes = wavekey_rec_bytes();
    // THE SCRATCH LAW: default cap is 2n bytes.
    const u64 cap_bytes = scratch_cap_gb > 0.0 ? (u64)(scratch_cap_gb * 1e9) : 2 * N;
    if (!tapeBands.empty() && (cap_bytes > 2 * N || N >= (1ull << 48)))
        die("tape bands require wave cap <= 2n and n < 2^48");
    // ===================== THE BAND BUDGET ==================================
    // THE WORK UNIT COMES FROM THE ENVELOPE, NEVER FROM THE DATA.
    //
    // The 100 GB run died on
    //     SS_TAPE_CREDIT sa_window=8 rows_per_band=185,721,167
    // with a bad_alloc inside the unwind (rc=134). 185,721,167 was not a memory
    // figure: it was rows_per_wave/(4*par_bands) = 0.95 x 2n / 32 / 32, i.e. the
    // band size was DERIVED FROM THE CORPUS. It grew 10x when the corpus grew
    // 10x while --memory-gb stayed 96, the arena it asked for (rows x 32 B x the
    // 32 bands a wave carried) outgrew the envelope, and the sorter ABORTED
    // instead of shrinking the unit.
    //
    // The rule that replaces it, and the one thing this section implements:
    //     rows_per_band = (envelope - fixed - stage) x SAFETY / (bpr x K)
    // n appears in NO numerator. Everything else is an OUTPUT of the plan:
    //     bands_per_wave = ceil(rows_per_wave / rows_per_band)
    //     waves          = ceil(n / rows_per_wave)
    // so a bigger corpus buys MORE BANDS AND MORE WAVES, never a bigger arena.
    //
    // bytes_per_row is what the sorter actually holds per row, term by term:
    //   rows 32 | ping-pong 32 | lcp_a 8 | lcp_b 8 | slice column 1 | ob 8 | sb 1
    // LCP arm = 90 B/row; the wire row is 32 and the sort alone is 81. Pricing
    // either of those two numbers is exactly how the model ran 2.8x short.
    //
    // THE ENVELOPE is the arena this process may commit, given by the front door
    // (--budget-bytes; --ram-gb is the legacy decimal-GB spelling). fixed and
    // stage are the terms that are NOT the band arena and MUST be paid first:
    //   fixed = one windowed read buffer per thread + the sorted sample array
    //           (8 B x --sample) + the per-thread byte histograms + control
    //   stage = the scatter's per-(thread,band) append buffers, a fixed FRACTION
    //           of the envelope (the same fraction the scatter allocates)
    const bool plan_lcp = lcpOn;
    const u64 envelope_bytes = budget_bytes ? budget_bytes : (u64)(ram_gb * 1e9);
    if (!envelope_bytes) die("--budget-bytes (or --ram-gb) must be positive");
    // THE PARALLELISM P, AND WHY IT IS THE THREAD COUNT.
    // Two numbers were confused and they are NOT the same thing:
    //   P = bands LIVE at once (parallelism). The band sort is single-threaded, so
    //       P is what keeps the pool busy: P band arenas are admitted at a time and
    //       each is sorted by one worker.
    //   K = the band WINDOW of the tape handshake (--pending-bands: one band per
    //       slot, consumed before the next is published). K bounds how many band
    //       FILES are outstanding, never how many hold rows in RAM.
    // The first 100 GB attempt did not die of P=96: it priced rows_per_band=185M
    // (from the CORPUS) WITH P=96, i.e. 96 x 185M x 41 B = 728 GB. The budget law
    // below is the fix - rows_per_band = arena/(bpr x P) - and it is memory-legal
    // for ANY P, so P stays the thread count. The second attempt died of
    // DESCRIPTORS (nbands x nparts part files held open at once), which is fixed in
    // the scatter and with RLIMIT_NOFILE, independently of P.
    // --par-bands stays as the explicit override it always was.
    const u64 k_in_flight = par_bands ? par_bands
                                      : std::max<u64>(1, threads);
    const char* k_source = par_bands ? "operator --par-bands"
                                     : "thread count (P = --threads; K=--pending-bands is the tape window)";
    TapeBudget budget = tape_budget_plan(envelope_bytes, std::max<u64>(1, threads), k_in_flight,
                                         plan_lcp, sample_n, N, cap_bytes, row_bytes,
                                         scratch_budget_bytes);
    // THE PLAN IS PRE-FLIGHTED AGAINST THE PROCESS'S OWN ADDRESS SPACE: a reserve
    // of the whole arena (never touched, so it costs nothing) fails HERE, at plan
    // time, if RLIMIT_AS cannot hold it - and then the unit SHRINKS instead of the
    // run dying with a bad_alloc in a worker thread. Bounded, journaled halvings;
    // only a unit below the floor is a real configuration error.
    const u64 floor_rows = std::min<u64>(SS_ROWS_FLOOR, std::max<u64>(1, N));
    for (unsigned attempt = 0;; ++attempt) {
        if (budget.rows_per_band < floor_rows) {
            std::fprintf(stderr,
                "SS_TAPE_CONFIG per_band_rows=%" PRIu64 " < floor=%" PRIu64
                " budget_bytes=%" PRIu64 " bytes_per_row=%" PRIu64 " bands_in_flight=%" PRIu64
                " attempt=%u\n",
                budget.rows_per_band, floor_rows, envelope_bytes, budget.bytes_per_row,
                budget.bands_in_flight, attempt);
            die("TAPE_BUDGET_TOO_SMALL: the scratch budget cannot hold one band of " +
                std::to_string(floor_rows) + " rows at " + std::to_string(SS_DISK_ROW_BYTES) +
                " B/disk-row x " + std::to_string(SS_OVERSUBSCRIBE) + " x K=" +
                std::to_string(budget.bands_in_flight) + " in flight. This is a CONFIGURATION "
                "error, not a data-dependent shrink: raise --scratch-budget-gb (the unit is a "
                "percentage of it), lower --threads (K is the in-flight band count), or shard "
                "the corpus");
        }
        const u64 arena_bytes = budget.bands_in_flight * budget.rows_per_band * budget.bytes_per_row;
        if (tape_arena_reserve(arena_bytes)) break;
        if (attempt >= 24) die("SS_TAPE_SHRINK exhausted after 24 halvings: the arena cannot be reserved");
        std::fprintf(stderr,
            "SS_TAPE_SHRINK why=arena-reserve-failed rows_per_band=%" PRIu64 " -> %" PRIu64
            " arena_bytes=%" PRIu64 " budget_bytes=%" PRIu64 " attempt=%u (halving the work unit; "
            "the band plan is recomputed, nothing has been written)\n",
            budget.rows_per_band, std::max<u64>(1, budget.rows_per_band / 2), arena_bytes,
            envelope_bytes, attempt);
        budget = tape_budget_plan(envelope_bytes, std::max<u64>(1, threads), k_in_flight,
                                  plan_lcp, sample_n, N, cap_bytes, row_bytes,
                                  scratch_budget_bytes,
                                  /*override_rows_per_band=*/std::max<u64>(1, budget.rows_per_band / 2));
    }
    // THE WAVE MUST FIT THE ARENA, AND THAT IS A PLAN-TIME REFUSAL, not a crash:
    // a wave's rows AND their captured keys have to be in memory at once. If the
    // arena cannot hold even the floor, the knob is wrong (too little memory, too
    // many in-flight bands, or a K that prices its own plane out of the budget)
    // and the answer is to name the numbers, not to shrink K silently.
    if (budget.rows_per_wave < SS_ROWS_FLOOR)
        die("WAVE_ARENA_TOO_SMALL: rows_per_wave=" + std::to_string(budget.rows_per_wave) +
            " < floor=" + std::to_string(SS_ROWS_FLOOR) + " (arena_bytes=" +
            std::to_string(budget.arena) + " / bytes_per_row=" +
            std::to_string(budget.bytes_per_row) + " = " +
            std::to_string(budget.rows_per_wave_arena) + ", disk window " +
            std::to_string(budget.rows_per_wave_disk) + "). One wave cannot be held, so no"
            " wave can be swept: raise --memory-gb, lower --wave-key-bytes/"
            " --wave-run-cap, or lower the in-flight band count");
    std::fprintf(stderr,
        "SS_WAVE_ARENA rows_per_wave=%" PRIu64 " arena_bytes=%" PRIu64
        " bytes_per_row=%" PRIu64 " record_bytes=%" PRIu64
        " arena_rule=%" PRIu64 " disk_rule=%" PRIu64 " binding=%s waves=%" PRIu64
        " rule=arena/(8+K+work):a_wave's_rows_and_keys_fit_in_memory_at_once\n",
        budget.rows_per_wave, budget.arena, budget.bytes_per_row, row_bytes,
        budget.rows_per_wave_arena, budget.rows_per_wave_disk, budget.rows_per_wave_binding,
        budget.waves);
    const u64 sort_row_bytes = budget.bytes_per_row;
    // THE LIVE WORK UNIT. A band that cannot be allocated at the planned unit
    // HALVES it for every later wave (the wave's band plan is recomputed from this
    // number at the top of each wave), which is the "halve per_band_rows, recompute
    // the band plan, retry" rule - applied where it is legal: a wave already
    // scattered cannot be re-cut (its rank offsets are fixed), so the wave in
    // flight finishes on the low-memory arm below and the NEXT one is planned
    // smaller. Bounded by SS_ROWS_FLOOR, and journaled on every step.
    u64 rows_per_band = budget.rows_per_band;
    std::mutex shrink_mu;
    std::atomic<bool> prefer_inplace{force_inplace};
    const u64 rows_per_wave = budget.rows_per_wave;
    u64 waves = budget.waves;
    // THE ROW GATE: the rows admitted into band arenas at once. Admission
    // control - not the band count - is what keeps the arena inside the plan when
    // the DATA makes a band fatter than the quantile cut promised: a worker waits
    // until its band fits, and a band larger than the whole cap still goes alone
    // (nothing else is live), which is the only case where the arena is the
    // band's and not the plan's.
    RowGate gate(budget.cap_rows);
    // THE TEXT RESIDENCY: the corpus mapping is the only per-process footprint
    // that can scale with n. Its pages are CLEAN page cache (the kernel reclaims
    // them under pressure, so they can never OOM this process), but a peak-RSS
    // receipt that is supposed to be a function of the budget must not silently
    // carry them. Every full-corpus pass therefore reads through a WINDOW
    // (pread into a reused buffer) and drops the mapping afterwards; the RSS
    // receipt reports the anon (owned) and file (mapped, reclaimable) peaks
    // separately, and the BUDGET ASSERTION is on the owned arena.
    RssMonitor rss;
    rss.start();

    std::fprintf(stderr,
        "SS_START n=%" PRIu64 " row_bytes=%zu sort_row_bytes=%" PRIu64 " cap_bytes=%" PRIu64
        " (%.2fn) rows_per_wave=%" PRIu64 " waves=%" PRIu64 " ram_gb=%.2f rows_per_band=%" PRIu64
        " par_bands=%" PRIu64 " threads=%" PRIu64 " in_band_arena_bytes=%" PRIu64 " (%.3fn)\n",
        N, row_bytes, sort_row_bytes, cap_bytes, double(cap_bytes) / double(N), rows_per_wave,
        waves, ram_gb, rows_per_band, budget.bands_in_flight, threads,
        budget.bands_in_flight * rows_per_band * sort_row_bytes,
        double(budget.bands_in_flight * rows_per_band * sort_row_bytes) / double(N));
    std::fprintf(stderr,
        "SS_TAPE_BUDGET memory_gb=%.2f budget_bytes=%" PRIu64 " scratch_budget_bytes=%" PRIu64
        " bytes_per_row=%" PRIu64
        " bpr_terms=rows:%zu+pingpong:%zu+lcp:%u+slice:%u+stage:%u safety=%.2f"
        " disk_row_bytes=%" PRIu64 " band_share_pct=%" PRIu64 " piece_share_pct=%" PRIu64
        " bands_in_flight=%" PRIu64 " rows_per_band=%" PRIu64 " rows_per_band_budget=%" PRIu64
        " rows_per_band_window=%" PRIu64 " binding=%s bands=%" PRIu64
        " waves=%" PRIu64 " rows_per_wave=%" PRIu64 " rows_per_wave_arena=%" PRIu64
        " rows_per_wave_disk=%" PRIu64 " rows_per_wave_binding=%s"
        " wave_derivation=arena/(8+K+work)  arena_bytes=%" PRIu64
        " arena_planned_rows=%" PRIu64 " arena_needed_bytes=%" PRIu64
        " band_window_bytes=%" PRIu64 " piece_window=%" PRIu64 " piece_window_bytes=%" PRIu64
        " cap_rows=%" PRIu64 " fixed_bytes=%" PRIu64
        " stage_bytes=%" PRIu64
        " source=%s k_source=%s fd_soft=%" PRIu64 " fd_hard=%" PRIu64
        " parallel_bands=%" PRIu64 " live_rows=%" PRIu64 " budget_rows=%" PRIu64
        " ratio=%.4f\n"
        " (rows_per_band = min(band_share_pct * scratch_budget/(disk_row_bytes x oversub x parallel_bands),"
        " (2n window)/oversub): the work unit is derived from the DISK BUDGET, n is in NO numerator;"
        " parallel_bands is the count of bands LIVE at once - the tape window K (--pending-bands)"
        " bounds band FILES, never live arenas; band_window + piece_window are the two in-flight"
        " DISK terms and they add to the measured peak)\n",
        (memory_gb > 0 ? memory_gb : ram_gb), envelope_bytes, scratch_budget_bytes,
        budget.bytes_per_row,
        row_bytes, plan_lcp ? row_bytes : 0, plan_lcp ? 16u : 0u, plan_lcp ? 1u : 0u, 9u,
        double(SS_SAFETY_PCT) / 100.0,
        SS_DISK_ROW_BYTES, SS_BAND_SHARE_PCT, SS_PIECE_SHARE_PCT,
        budget.bands_in_flight, rows_per_band, budget.rows_per_band_budget,
        budget.rows_per_band_wave,
        rows_per_band == budget.rows_per_band_budget ? "budget" : "scratch-window",
        budget.bands_per_wave, waves, rows_per_wave,
        budget.rows_per_wave_arena, budget.rows_per_wave_disk, budget.rows_per_wave_binding,
        budget.arena, budget.arena_planned, budget.arena_needed,
        budget.band_window, budget.piece_window, budget.piece_window_bytes,
        budget.cap_rows, budget.fixed, budget.stage,
        budget_bytes ? "operator --budget-bytes" : "legacy --ram-gb", k_source, fd_soft, fd_hard,
        budget.bands_in_flight, budget.bands_in_flight * budget.rows_per_band,
        envelope_bytes / std::max<u64>(1, budget.bytes_per_row),
        double(budget.bands_in_flight) * double(budget.rows_per_band) * double(budget.bytes_per_row)
            / double(envelope_bytes));

    // ================= THE SURVEY (WAVE_SUBDIVISION.md §1) ======================
    // ONE pass, and it is the only global corpus scan the planning will ever make.
    // It replaces the separate first-byte histogram pass: the exact per-chunk
    // counts it collects SUM to that histogram, and it also collects everything
    // the plan will ask for (prefix cache, run-length column, 1 MiB page column).
    // Nothing it says is exact except the chunk counts; it is a SAMPLE, labelled
    // as one, and exactness comes from the descent's own collection.
    Survey S;
    survey_run(S, fd, FILE_N, sample_n, std::max<u64>(1, threads));
    std::vector<u64> hist(256, 0);
    for (u64 c = 0; c < S.chunks; ++c)
        for (unsigned b = 0; b < 256; ++b) hist[b] += S.cbin[size_t(c) * 256 + b];
    {
        u64 total = 0;
        for (unsigned b = 0; b < 256; ++b) total += hist[b];
        // The virtual END suffix (position FILE_N) is symbol 0 and is counted here
        // so the root census is a partition of N, not of FILE_N.
        ++hist[SENTINEL_SYMBOL];
        if (total + 1 != N)
            die("SS_SURVEY_COUNT: the survey's exact chunk counts sum to " +
                std::to_string(total + 1) + " against N=" + std::to_string(N));
        std::fprintf(stderr,
            "SS_SURVEY_COUNTS sum=%" PRIu64 " n=%" PRIu64 " chunks=%" PRIu64
            " rule=exact_per_chunk_per_top_level_bin\n", total + 1, N, S.chunks);
    }
    // Whatever this pass faulted in leaves the process's RSS: the receipt is a
    // function of the budget, not of n (see RssMonitor).
    madv_release(T, FILE_N);
    // ================= THE SAMPLE (band edges AND the wave descent) ============
    // One positional stride sample serves BOTH layers: the band plan's fences and
    // the wave descent's class census. It is built here, before the wave list,
    // because the wave layer now needs it.
    const double t0 = now_sec();
    // The sample the plan works on IS the survey's sample: position i is
    // i * stride, so every census question about a sampled position is answered
    // from the prefix cache instead of from a fresh corpus page.
    const u64 stride = S.stride;
    std::vector<u64> sk;
    sk.reserve(N / stride + 2);
    for (u64 p=0; p<KEY_N; p+=stride) sk.push_back(p);
    if (sk.size() > S.samples) die("SS_SURVEY_SAMPLE: the stride sample is longer than the survey's");
    // Direct corpus proof of the maximal single-symbol suffix. Samples cannot
    // establish this property ("az" and "aa" agree on their first byte).
    u64 trailing=FILE_N;
    if (FILE_N) {
        const unsigned last=REMAP ? REMAP[T[FILE_N-1]] : T[FILE_N-1];
        while (trailing && unsigned(REMAP ? REMAP[T[trailing-1]] : T[trailing-1])==last) --trailing;
    }
    const double t_sample = now_sec() - t0;
    std::fprintf(stderr, "SS_SAMPLE samples=%zu stride=%" PRIu64 " wall=%.2f\n",
                 sk.size(), stride, t_sample);

    // ================= THE WAVE LIST: A RECURSIVE PREFIX DESCENT ================
    // THE BAND PLANNER'S RULE, APPLIED TO WAVE ASSIGNMENT. The first version of this
    // layer classed positions by FIRST BYTE and then, for one over-cap byte, by
    // BYTE PAIR, and then gave up:
    //     scatter_sort: byte-pair class exceeds wave cap
    // which is enough for encyclopedic text and dies on the Pile, where one byte
    // class (space) holds more rows than a wave may carry AND so does the biggest
    // pair inside it. Depth is an OUTPUT of the census here, exactly as it is in
    // plan_tape: a class is split by the NEXT byte for as long as its row count
    // exceeds the wave goal (rows_per_wave x 0.8), and only a class that no key byte
    // can split is handled as a point mass.
    //
    // A class is a PREFIX, and its byte at offset k is sym_at(p+k) - the corpus
    // symbol, or SENTINEL_SYMBOL past the end of the text. That keeps the predicate
    // TOTAL: every position of 0..n-1 (the virtual END included, at symbol 0)
    // matches exactly one wave, so the wave list is an exact PARTITION in ascending
    // key order and concatenating the waves' outputs is suffix order.
    //
    // COST: the descent reads NO corpus bytes it does not already have - it walks
    // the one positional sample (256-counter censuses over <= 4M positions, sorted
    // subranges, O(sample x depth) sym_at calls). The per-wave SCAN still passes
    // over the corpus once, which is the only pass this layer ever costs.
    struct Wave {
        u64 depth;                    // key-prefix length D (>= 1)
        u32 preOff, preLen;           // preArena[preOff..+preLen) = key bytes 0..D-2
        unsigned bLo, bHi;            // byte at offset D-1 is in [bLo,bHi)
        u64 posLo, posHi;             // point-mass slice; the whole range otherwise
        bool sliced;
        u64 rowsEst;                  // the plan's row estimate for this class
        double cov;                   // the spec's coverage number (journaled)
        double pageFrac;              // the same pages as a fraction of the corpus (the DECISION)
        unsigned strat;               // SS_STRAT_LOCAL / SS_STRAT_GLOBAL
        bool leaf;
    };
    std::vector<Wave> wl;
    // THE DIGIT PATHS. The prefix of a class is DATA, not a fixed array: the old
    // `unsigned char pre[SS_WAVE_DEPTH_MAX]` was the implementation constant that
    // turned the Pile's space class into a "point mass" at depth 16. Paths are
    // interned in one arena (offset,len); nothing here is capped by a constant.
    std::vector<u8> preArena;
    u64 pointMassSplits = 0, maxClassRows = 0;
    u64 planCacheMisses = 0, planStalls = 0;
    std::map<u64, u64> depthHist;
    // THE BORROW (option 2): a point-mass class the DISK budget cannot hold as one
    // wave may still be ONE WAVE if its rows fit the operator's RAM promise. It is
    // not free and it is not silent: one such wave means one band arena of the
    // class's size (the row gate admits it alone), and one band FILE of
    // class_rows x 41 B on disk - which is how a point mass can exceed the scratch
    // budget by up to one class. Every borrow is journaled, and the two budget
    // assertions below carry an EXPLICIT exemption for exactly these bands.
    u64 borrowWaves = 0, borrowMaxRows = 0, borrowRows = 0;
    const u64 memCapBytes = (u64)((memory_gb > 0 ? memory_gb : ram_gb) * 1e9);
    // ============ FIX #2: THE POSITION BUDGET CAPS A WAVE, NOT JUST A WINDOW ============
    // A local wave's positions are written as ONE list of 8 B per row, so a wave is
    // the smallest thing the position column can hold. A budget smaller than one wave
    // would therefore be unenforceable - the window loop would have to write past it.
    // The plan is where that is decided: capping waveGoal at posBudget/8 makes every
    // local wave fit a window BY CONSTRUCTION, and the descent below refuses (dies)
    // rather than write a window past the budget. The cost is honest and already the
    // documented one: a smaller budget means MORE waves and more corpus passes
    // (ceil(local_rows x 8 / budget)), never a different band stream - the plan's
    // children are consecutive in key order, so splitting a class finer changes how
    // the same bytes are cut, not their order (G6 measures exactly that).
    const u64 posBudgetPlan = pos_budget_bytes ? pos_budget_bytes
                            : std::max<u64>(256ull << 20, scratch_budget_bytes / 5);
    const u64 waveGoalPos = std::max<u64>(1, (posBudgetPlan * SS_POS_SAFETY_PCT / 100) / wavekey_rec_bytes());
    const u64 waveGoal = std::min(std::max<u64>(1, rows_per_wave * SS_WAVE_TARGET_PCT / 100), waveGoalPos);
    std::fprintf(stderr,
        "SS_SUBDIV_WAVEGOAL wave_goal=%" PRIu64 " band_goal=%" PRIu64
        " position_budget_bytes=%" PRIu64 " position_goal_rows=%" PRIu64 " binding=%s"
        " rule=no_local_wave_may_carry_more_positions_than_one_window_holds\n",
        waveGoal, std::max<u64>(1, rows_per_wave * SS_WAVE_TARGET_PCT / 100), posBudgetPlan,
        waveGoalPos, waveGoal == waveGoalPos ? "position-budget" : "band-plan");
    // THE LEAF CRITERION'S SECOND TERM (spec §3): coverage <= small_fraction.
    const double leafCovCap = double(leaf_coverage_pct) / 100.0;
    // THE PLAN, in memory, zero corpus reads for depths <= the prefix cache.
    Plan plan;
    plan.s = &S;
    plan.perm.resize(S.samples);
    for (u64 i = 0; i < S.samples; ++i) plan.perm[i] = u32(i);
    u64 subdivLocal = 0, subdivGlobal = 0, subdivLeaves = 0, subdivLocalRows = 0;
    u64 subdivSaturated = 0;
    {
        auto intern = [&](const std::vector<u8>& pre) -> Wave {
            Wave W{};
            W.preOff = u32(preArena.size());
            W.preLen = u32(pre.size());
            preArena.insert(preArena.end(), pre.begin(), pre.end());
            W.depth = u64(pre.size()) + 1;
            W.bLo = 0; W.bHi = 256; W.posLo = 0; W.posHi = N; W.sliced = false;
            W.rowsEst = 0; W.cov = 0.0; W.pageFrac = 0.0; W.strat = SS_STRAT_LOCAL; W.leaf = false;
            return W;
        };
        // THE STRATEGY LINE (spec §3): coverage < 0.25 -> local, else global.
        // It is a COST decision and the two arms are byte-identical by
        // construction (the same bytes against the same fence prefixes), so the
        // override can never change what is produced - only what it costs.
        auto emitWave = [&](const std::vector<u8>& pre, unsigned b0, unsigned b1, u64 rows,
                            size_t lo, size_t hi, double curParentCov) {
            Wave W = intern(pre);
            W.bLo = b0; W.bHi = b1;
            W.rowsEst = rows;
            W.cov = plan.coverage(lo, hi);
            W.pageFrac = plan.page_fraction(lo, hi);
            W.strat = (subdiv_strategy == "local") ? unsigned(SS_STRAT_LOCAL)
                    : (subdiv_strategy == "global") ? unsigned(SS_STRAT_GLOBAL)
                    : (W.pageFrac < SS_COVERAGE_LOCAL_BELOW ? unsigned(SS_STRAT_LOCAL)
                                                            : unsigned(SS_STRAT_GLOBAL));
            wl.push_back(W);
            maxClassRows = std::max(maxClassRows, rows);
            ++depthHist[W.depth];
            if (W.strat == SS_STRAT_LOCAL) { ++subdivLocal; subdivLocalRows += rows; }
            else ++subdivGlobal;
            // THE STALL DETECTOR (spec §3): coverage that refuses to fall as the
            // prefix deepens. The response is the cheap pricing lever - one
            // sequential pass for this class - never more passes per level, never
            // a merge.
            // TWO NUMBERS, TWO LINES. A saturated footprint (>= 0.9 of the corpus)
            // is journaled for every wave, because at pile density it is the normal
            // case and hiding it would be the lie. The STALL - the shape the spec
            // names, "coverage refuses to FALL as the prefix deepens" - is only
            // claimed when the descent has actually taken steps (depth >= 3) and the
            // footprint did not fall across them.
            if (W.pageFrac >= 0.9) {
                ++subdivSaturated;
                std::fprintf(stderr,
                    "SS_SUBDIV_COVERAGE_SATURATED wave=%zu depth=%" PRIu64 " page_fraction=%.4f"
                    " rows=%" PRIu64 " class=%s note=the_class_footprint_is_the_corpus\n",
                    wl.size() - 1, W.depth, W.pageFrac, rows,
                    prefix_label(preArena.data() + W.preOff, W.preLen).c_str());
            }
            const bool stalled = W.depth >= 3 && curParentCov >= 0.9 && W.pageFrac >= 0.9;
            if (stalled) {
                ++planStalls;
                std::fprintf(stderr,
                    "SS_SUBDIV_COVERAGE_STALL passes=%" PRIu64 " coverage=%.4f page_fraction=%.4f"
                    " rows=%" PRIu64 " parent_coverage=%.4f class=%s lever=global-pricing"
                    " note=never_more_passes_never_a_merge\n",
                    W.depth, W.cov, W.pageFrac, rows, curParentCov,
                    prefix_label(preArena.data() + W.preOff, W.preLen).c_str());
                wl.back().strat = SS_STRAT_GLOBAL;
                if (W.strat == SS_STRAT_LOCAL) { --subdivLocal; --subdivLocalRows; subdivLocalRows += rows; ++subdivGlobal; }
            }
            std::fprintf(stderr,
                "SS_WAVE_PLAN wave=%zu depth=%" PRIu64 " bytes=[%u,%u) rows=%" PRIu64
                " coverage=%.6f page_fraction=%.4f strategy=%s leaf=0 class=%s\n",
                wl.size() - 1, W.depth, b0, b1, rows, W.cov, W.pageFrac,
                W.strat == SS_STRAT_LOCAL ? "local" : "global",
                prefix_label(preArena.data() + W.preOff, W.preLen).c_str());
        };
        // ---- THE POINT-MASS BRANCH, and why it is ORDER-SAFE ----
        // A class whose prefix is longer than the survey's prefix cache and whose
        // rows all share that prefix has no cached key byte left to split on. The
        // only discriminator left is POSITION, and a position slice is only a valid
        // wave if position order IS key order inside the class - otherwise two
        // sorted runs would be concatenated out of order and the container's BWT
        // would be wrong with no gate to catch it. That property is PROVED here from
        // the corpus, not assumed: the class must be exactly the maximal
        // single-symbol tail run, where suffix p is a suffix of suffix p+k, so
        // ascending key order is DESCENDING position and contiguous position slices
        // may be emitted highest-first.
        // Anything else fails loud (raise the wave budget, or make the prefix cache
        // wider - never publish an unproved order).
        auto emitPointMass = [&](const std::vector<u8>& pre, unsigned c, u64 depth, u64 rows,
                                 size_t lo, size_t hi) {
            auto match_off = [&](u64 p, u64 k) -> unsigned {
                if (p + k >= FILE_N) return SENTINEL_SYMBOL;
                return REMAP ? REMAP[T[p + k]] : T[p + k];
            };
            auto in_class = [&](u64 p) -> bool {
                for (size_t i = 0; i < pre.size(); ++i) if (match_off(p, i) != pre[i]) return false;
                return match_off(p, depth - 1) == c;
            };
            // The class is the rows of the tail run that still have `depth` bytes of
            // corpus left: a position within depth-1 bytes of the end has a SENTINEL at
            // some offset below depth and is a different (tiny) class, already emitted as
            // its own sibling above.
            const u64 runLo0 = trailing;
            const u64 runHi0 = FILE_N > depth - 1 ? FILE_N - (depth - 1) : 0;
            const u64 runRows = runHi0 > runLo0 ? runHi0 - runLo0 : 0;
            // PROOF BY CORPUS, one journaled pass: every position of 0..n-1 is in this
            // class IFF it lies in that slice of the tail run. (The sample estimate is
            // only a hint here - it cannot even see the last 23 positions.)
            const double tpm = now_sec();
            const u64 nt = std::max<u64>(1, threads);
            std::atomic<u64> bad{0};
            std::vector<std::thread> ts3;
            for (u64 t = 0; t < nt; ++t)
                ts3.emplace_back([&, t]() {
                    const u64 lo2 = N * t / nt, hi2 = N * (t + 1) / nt;
                    for (u64 p = lo2; p < hi2; ++p)
                        if (in_class(p) != (p >= runLo0 && p < runHi0)) { bad.fetch_add(1); return; }
                });
            for (auto& th : ts3) th.join();
            const bool exactlyRun = bad.load() == 0;
            std::fprintf(stderr,
                "SS_WAVE_POINT_MASS_PROOF depth=%" PRIu64 " class_rows_sampled=%" PRIu64
                " tail_slice_rows=%" PRIu64 " mismatches=%" PRIu64 " wall=%.2f"
                " (one corpus pass, the only one this branch ever costs)\n",
                depth, rows, runRows, bad.load(), now_sec() - tpm);
            if (!exactlyRun) {
                // WHAT THIS CLASS ACTUALLY IS, and whether a DEEPER KEY would split it.
                // Without this the refusal is a number with no content; with it the next
                // lane knows whether the answer is "use the key's remaining bytes" or
                // "this needs a chunked sort+merge". The split table is measured on the
                // SAME positional sample the descent used (scaled by `stride`), so it
                // costs nothing and it is a census of the class's own shape.
                {
                    // The symbols above are REMAPPED codes: print the CORPUS bytes too, or
                    // the diagnostic lies (space is symbol 33 here, and printing 33 as a
                    // character reads as '!'). The inverse table is built once, here.
                    std::string hex, esc;
                    auto corpus_byte = [&](unsigned sym) -> unsigned {
                        if (!REMAP) return sym;
                        for (unsigned b = 0; b < 256; ++b) if (REMAP[b] == sym) return b;
                        return sym;
                    };
                    for (size_t i = 0; i < pre.size() && i < 24; ++i)
                        hex += " " + std::to_string(unsigned(pre[i]));
                    hex += " " + std::to_string(c);
                    esc += "'";
                    for (size_t i = 0; i < pre.size() && i < 24; ++i) {
                        const unsigned b = corpus_byte(pre[i]);
                        esc += (b >= 32 && b < 127) ? char(b) : '.';
                    }
                    {
                        const unsigned cb = corpus_byte(c);
                        esc += (cb >= 32 && cb < 127) ? char(cb) : '.';
                    }
                    esc += "'";
                    std::fprintf(stderr,
                        "SS_WAVE_POINT_MASS_CLASS depth=%" PRIu64 " rows=%" PRIu64
                        " prefix_symbols=%s prefix_text=%s\n",
                        depth, rows, hex.c_str(), esc.c_str());
                    std::vector<u64> inClass;
                    for (u64 p2 : sk) {
                        bool hit = true;
                        for (size_t i = 0; i < pre.size() && hit; ++i)
                            if (sym_at(p2 + i) != pre[i]) hit = false;
                        if (hit && sym_at(p2 + depth - 1) == c) inClass.push_back(p2);
                    }
                    if (!inClass.empty()) {
                        // ONE MEMBER, 64 CORPUS BYTES, escaped: the content of the class.
                        const u64 p2 = inClass[inClass.size() / 2];
                        std::string w64;
                        for (u64 k = 0; k < 64; ++k) {
                            const unsigned b = corpus_byte(sym_at(p2 + k));
                            if (b == 32) w64 += ' ';
                            else if (b >= 33 && b < 127) w64 += char(b);
                            else { char tmp[8]; std::snprintf(tmp, sizeof tmp, "\\x%02x", b); w64 += tmp; }
                        }
                        std::fprintf(stderr,
                            "SS_WAVE_POINT_MASS_MEMBER position=%" PRIu64 " text64='%s'\n",
                            p2, w64.c_str());
                    }
                    for (u64 extra = 1; extra <= 12 && !inClass.empty(); ++extra) {
                        std::map<unsigned, u64> h2;
                        for (u64 p2 : inClass) h2[sym_at(p2 + depth + extra - 1)]++;
                        u64 big = 0;
                        unsigned bigC = 0;
                        for (auto& kv : h2) if (kv.second > big) { big = kv.second; bigC = kv.first; }
                        std::fprintf(stderr,
                            "SS_WAVE_POINT_MASS_SPLIT depth=%" PRIu64 " largest_child_rows=%" PRIu64
                            " largest_child_symbol=%u children=%zu sampled_in_class=%zu\n",
                            depth + extra, u64(big * stride), bigC, h2.size(),
                            inClass.size());
                        if (h2.size() == 1) break;
                    }
                }
                std::fprintf(stderr,
                    "SS_WAVE_POINT_MASS depth=%" PRIu64 " class_rows=%" PRIu64
                    " wave_goal=%" PRIu64 " trailing_run_rows=%" PRIu64 " provable=0\n",
                    depth, rows, waveGoal, runRows);
                // ---- OPTION 2: BORROW AN ARENA FOR THIS ONE CLASS -------------
                // The class cannot be split by a key byte and cannot be sliced by
                // position (that would publish an unproved order), so the ONLY
                // order-safe shape is ONE wave carrying the whole class: every row
                // routes to one band, the row gate admits that band alone, and the
                // band is sorted against the corpus with suf_cmp when the 24-byte
                // keys tie. That is correct by construction - what it costs is RAM
                // (class_rows x bytes_per_row) and one band file on disk.
                //
                // The cap is the OPERATOR'S RAM PROMISE (--memory-gb), not the band
                // plan: the plan was derived from the DISK budget, and a point mass
                // is exactly the case where the disk budget cannot shape the work.
                // If the class does not fit even there, refuse: chunk+merge inside
                // one class is the only remaining option and it is NOT implemented.
                const u64 needBytes = rows * budget.bytes_per_row;
                const u64 diskBytes = rows * SS_DISK_ROW_BYTES;
                if (needBytes <= memCapBytes) {
                    ++borrowWaves;
                    borrowRows += rows;
                    borrowMaxRows = std::max(borrowMaxRows, rows);
                    std::fprintf(stderr,
                        "SS_WAVE_BORROW class_rows=%" PRIu64 " bytes_per_row=%" PRIu64
                        " arena_gb=%.3f disk_gb=%.3f mem_cap_gb=%.3f wave_goal=%" PRIu64
                        " path=borrow-one-wave reason=point_mass_no_key_byte_splits_it_no_position_slice_is_sound"
                        " order_proof=one-band-sorted-with-suf_cmp-tiebreak"
                        " note=a point mass may exceed the scratch budget by up to one class\n",
                        rows, budget.bytes_per_row,
                        double(needBytes) / double(1u << 30), double(diskBytes) / double(1u << 30),
                        double(memCapBytes) / double(1u << 30), waveGoal);
                    emitWave(pre, c, c + 1, rows, lo, hi, 0.0);
                    return;
                }
                std::fprintf(stderr,
                    "SS_WAVE_BORROW class_rows=%" PRIu64 " bytes_per_row=%" PRIu64
                    " arena_gb=%.3f disk_gb=%.3f mem_cap_gb=%.3f path=refuse\n",
                    rows, budget.bytes_per_row, double(needBytes) / double(1u << 30),
                    double(diskBytes) / double(1u << 30), double(memCapBytes) / double(1u << 30));
                die("SS_WAVE_POINT_MASS: a key-prefix class of " + std::to_string(rows) +
                    " rows at depth " + std::to_string(depth) + " exceeds the wave goal " +
                    std::to_string(waveGoal) + " and is NOT the single-symbol tail run, and it"
                    " does not fit one borrowed arena (" + std::to_string(needBytes) +
                    " B at " + std::to_string(budget.bytes_per_row) + " B/row) inside --memory-gb (" +
                    std::to_string(memCapBytes) + " B). No key byte splits it (the class's"
                    " sampled rows all share the next byte) and no position slice of it would"
                    " order correctly. THE LEVERS, in order: (1) raise --memory-gb so the one"
                    " wave fits its arena, (2) raise the survey's prefix cache depth for this"
                    " corpus - the class is only unsplittable past it, and a deeper cache is a"
                    " wider key, not a different algorithm. NO MERGE is a path here: this build"
                    " does not merge, and an unproved order is never published");
            }
            // the run, as slices of <= waveGoal rows, HIGHEST position first
            const u64 nslices = (runRows + waveGoal - 1) / waveGoal;
            std::fprintf(stderr,
                "SS_WAVE_POINT_MASS depth=%" PRIu64 " class_rows=%" PRIu64 " wave_goal=%" PRIu64
                " trailing_run_rows=%" PRIu64 " provable=1 slices=%" PRIu64
                " rule=tail-run: ascending key order is DESCENDING position\n",
                depth, rows, waveGoal, runRows, nslices);
            for (u64 i = 0; i < nslices; ++i) {                 // i = 0 is the TOP slice
                const u64 hi2 = runLo0 + runRows - i * waveGoal;
                const u64 lo2 = hi2 - std::min<u64>(waveGoal, hi2 - runLo0);
                Wave W = intern(pre);
                W.bLo = c; W.bHi = c + 1;
                W.posLo = lo2; W.posHi = hi2; W.sliced = true;
                W.rowsEst = hi2 - lo2;
                W.cov = plan.coverage(lo, hi);
                W.pageFrac = plan.page_fraction(lo, hi);
                W.strat = SS_STRAT_GLOBAL;   // a slice has no position file: one sweep
                wl.push_back(W);
                maxClassRows = std::max(maxClassRows, hi2 - lo2);
                ++depthHist[W.depth];
                ++pointMassSplits;
                ++subdivGlobal;
                std::fprintf(stderr, "SS_WAVE_PLAN wave=%zu depth=%" PRIu64
                             " bytes=[%u,%u) slice=[%" PRIu64 ",%" PRIu64 ") strategy=global\n",
                             wl.size() - 1, W.depth, c, c + 1, lo2, hi2);
            }
        };
        // ---- the descent itself: children in ASCENDING byte order, so the wave
        // list comes out in ascending key order. `exact` is true only at the root,
        // where the survey's chunk counts counted every first symbol exactly;
        // below it the census is the sample scaled by the stride (the band plan's
        // own estimator, with the same x 0.8 target), read from the PREFIX CACHE -
        // this is what makes a census free (G9: zero corpus reads in PLAN).
        std::function<void(size_t,size_t,std::vector<u8>&,bool,double)> descend;
        descend = [&](size_t lo, size_t hi, std::vector<u8>& pre, bool exact, double parentCov) {
            const u64 off = u64(pre.size());
            const bool cached = off < S.P;
            if (!cached) {
                ++planCacheMisses;
                std::fprintf(stderr,
                    "SS_PLAN_CACHE_MISS depth=%" PRIu64 " class_rows=%" PRIu64 " samples=%zu"
                    " cache_depth=%u rule=fall_through_to_corpus_windows\n",
                    off, u64(hi - lo) * stride, hi - lo, S.P);
            }
            // The children of THIS node are distinguished by the symbol at offset
            // off, read from the cache (zero corpus reads) or, past its depth, from
            // the corpus.
            auto byte_at = [&](u32 i) -> unsigned {
                if (cached) return S.sym(i, off);
                PLAN_CORPUS_CALLS.fetch_add(1, std::memory_order_relaxed);
                PLAN_CORPUS_BYTES.fetch_add(1, std::memory_order_relaxed);
                return sym_at(S.pos(i) + off);
            };
            std::sort(plan.perm.begin() + lo, plan.perm.begin() + hi, [&](u32 a, u32 b) {
                const unsigned x = byte_at(a), y = byte_at(b);
                return x != y ? x < y : a < b;
            });
            // THE CHILDREN's stall reference is THIS node's page fraction (not the
            // grandparent's): "coverage refuses to fall" is a statement about a step.
            // It is passed EXPLICITLY: capturing it by reference looked right and was
            // not - the recursive call overwrote it and the detector never fired.
            const double nodeFrac = plan.page_fraction(lo, hi);
            // THE NODE'S OWN ROW COUNT, from the same census the children come from:
            // this is what makes "does the next byte make progress?" answerable.
            u64 nodeRows = 0;
            for (size_t i = lo; i < hi; ++i) nodeRows += stride;
            if (exact) {
                nodeRows = 0;
                for (size_t i = lo; i < hi; ++i) nodeRows += hist[byte_at(plan.perm[i])];
            }
            bool runOpen = true;      // the run of NOT-over-budget siblings below c
            unsigned runLo = 0;       // starts at 0: absent bytes are covered, never dropped
            u64 runRows = 0;
            size_t runIdx = lo;       // the sample index the run started at
            size_t a = lo;
            while (a < hi) {
                const unsigned c = byte_at(plan.perm[a]);
                size_t b = a + 1;
                while (b < hi && byte_at(plan.perm[b]) == c) ++b;
                const u64 rows = exact ? hist[c] : u64(b - a) * stride;
                if (rows > waveGoal) {
                    // The run STOPS AT c, not after the last sampled sibling: a byte with
                    // no sampled position still owns rows, and a range that skipped it
                    // would drop them ("scatter row coverage != n" - the first version
                    // of this recursion did exactly that).
                    if (runOpen && runLo < c) emitWave(pre, runLo, c, runRows, runIdx, a, nodeFrac);
                    runOpen = false; runRows = 0;
                    // NO DEPTH CAP, AND NO INFINITE DESCENT EITHER. The descent
                    // stops for a DATA reason, never an implementation constant:
                    //   * a class whose sampled rows ALL share the next byte has no
                    //     key byte left to split on (single child), and
                    //   * a class where one child holds >= 99.9% of the rows is not
                    //     being DIVIDED by this byte at all - it is being shaved. A
                    //     maximal run of one symbol does exactly that: every level
                    //     peels off the one or two positions whose suffix ends, so the
                    //     descent would walk one level per byte of the run and each
                    //     level costs a pass. Measured before this rule: a 6 MB
                    //     all-'Z' tail descended 1290 levels. Both cases belong to the
                    //     point-mass branch, which proves its order or refuses.
                    if (a == lo && b == hi || rows * 1000 > nodeRows * 999) {
                        emitPointMass(pre, c, off + 1, rows, a, b);
                    } else {
                        pre.push_back(u8(c));
                        descend(a, b, pre, false, nodeFrac);
                        pre.pop_back();
                    }
                    runOpen = true; runLo = c + 1; runIdx = b;
                } else {
                    if (runOpen && runRows + rows > waveGoal) {
                        if (runLo < c) emitWave(pre, runLo, c, runRows, runIdx, a, nodeFrac);   // never above the goal
                        runLo = c; runRows = 0; runIdx = a;
                    }
                    runOpen = true;
                    runRows += rows;
                }
                a = b;
            }
            if (runOpen && runLo < 256) emitWave(pre, runLo, 256, runRows, runIdx, hi, nodeFrac);
        };
        std::vector<u8> rootPre;
        if (!plan.perm.empty()) descend(0, plan.perm.size(), rootPre, true, 0.0);
        else emitWave(rootPre, 0, 256, 0, 0, 0, 0.0);
    }
    waves = wl.size();
    if (subdiv_class_given) {
        // The class is the wave whose KEY RANGE contains the requested key. The
        // wave list is an exact partition of the key space, so exactly one wave
        // owns any key. A wave's range is [pre+(bLo), pre+(bHi)) under the
        // dollar rule (a key that ends inside the range is smaller than it).
        std::vector<u8> key(subdiv_class.begin(), subdiv_class.end());
        if (REMAP) for (auto& b : key) b = REMAP[b];
        auto cmp_marker = [&](const Wave& W, unsigned b) -> int {
            const u8* pre = W.preLen ? preArena.data() + W.preOff : nullptr;
            for (u32 i = 0; i < W.preLen; ++i) {
                if (i >= key.size()) return -1;             // key ends inside a longer prefix
                if (key[i] != pre[i]) return key[i] < pre[i] ? -1 : 1;
            }
            if (b < 256) {
                if (key.size() <= W.preLen) return -1;      // shorter is smaller
                const unsigned kb = key[W.preLen];
                if (kb != b) return kb < b ? -1 : 1;
                return 0;
            }
            return -1;                                      // below the unbounded end
        };
        long long keep = -1;
        for (size_t i = 0; i < wl.size() && keep < 0; ++i) {
            const Wave& W = wl[i];
            if (cmp_marker(W, W.bLo) < 0) continue;                       // key below this wave
            if (cmp_marker(W, W.bHi) >= 0) continue;                      // key at/above its end
            keep = (long long)i;
        }
        if (keep < 0) die("--subdiv-class: no wave of the plan owns key '" + subdiv_class + "'");
        Wave W = wl[size_t(keep)];
        wl.assign(1, W);
        waves = 1;
        std::fprintf(stderr,
            "SS_SUBDIV_CLASS_ONLY key='%s' wave_depth=%" PRIu64 " bytes=[%u,%u) rows_est=%" PRIu64
            " coverage=%.6f page_fraction=%.4f strategy=%s note=emitted_stream_covers_this_class_only\n",
            subdiv_class.c_str(), W.depth, W.bLo, W.bHi, W.rowsEst, W.cov, W.pageFrac,
            W.strat == SS_STRAT_LOCAL ? "local" : "global");
    }
    std::fprintf(stderr,
        "SS_PLAN waves=%" PRIu64 " local=%" PRIu64 " global=%" PRIu64 " cache_depth=%u"
        " cache_misses=%" PRIu64 " stalls=%" PRIu64 " saturated=%" PRIu64
        " samples=%zu stride=%" PRIu64
        " corpus_reads=%" PRIu64 " corpus_read_calls=%" PRIu64
        " rule=answer_from_prefix_cache\n",
        waves, subdivLocal, subdivGlobal, S.P, planCacheMisses, planStalls, subdivSaturated,
        S.samples, stride,
        PLAN_CORPUS_BYTES.load(), PLAN_CORPUS_CALLS.load());
    std::fprintf(stderr, "SS_WAVES count=%" PRIu64 " (recursive prefix-class waves)\n", waves);

    // ================= THE SCATTER PASS: the position window ====================
    // THE POSITIONS. A local descent walks its class's positions in ascending
    // order, so a class needs a POSITION LIST before it can be descended locally.
    // The list comes from this pass: one sweep over the corpus that routes the
    // positions of a WINDOW of consecutive plan waves into their rolling files.
    //
    // THE WINDOW IS THE DISK BUDGET, and that is the one honest cost statement in
    // this file: 8 B of position per row, so ceil(rows_in_flight x 8 /
    // pos_budget) sweeps are needed to seed every local class, and NOTHING else in
    // the descent costs a global pass (G3). The budget is a knob
    // (--subdiv-position-budget-bytes, default a fifth of the scratch budget)
    // because it trades exactly one thing for another: disk for corpus passes.
    const std::string posDir = scratch + "/subdiv_pos";
    {
        const std::string cmd = "mkdir -p '" + posDir + "'";
        if (std::system(cmd.c_str()) != 0) die("subdiv position dir prep failed");
    }
    // THE ONE DEFINITION OF THE POSITION BUDGET, and the plan already used it:
    // `waveGoal` above is capped at posBudget/8, so no single local wave can carry
    // more positions than one window may hold (a wave that big is split into
    // key-ordered children by the plan - the only order-safe shrink).
    u64 posBudget = pos_budget_bytes ? pos_budget_bytes
                        : std::max<u64>(256ull << 20, scratch_budget_bytes / 5);
    const u64 posBudgetDeclared = posBudget;   // the plan's number, for the journal
    u64 scatterPasses = 0, scatterBytes = 0, scatterRows = 0;
    u64 localClasses = 0, globalClasses = 0, localBytes = 0, globalBytes = 0, globalPasses = 0;
    u64 classLocalBytes = 0, classGlobalBytes = 0;
    // ============ THE PEAK, MEASURED, AND THE TWO GUARDS ============
    // THE DEFECT THIS REPLACES (measured at the pile, 2026-11: FOUR windows of 2 TB
    // each held 7.6 TB and the filesystem hit 100 % after 2 h): the scatter loop
    // used to write EVERY window's position files before the wave loop descended
    // the FIRST one, so the peak was localRows x 8 B = 10.5 TB - a corpus number,
    // not a budget number. Now a window's positions are written immediately before
    // that window's waves are descended and unlinked right after the window's last
    // wave, so what is live is ONE window. The peak is therefore an ASSERTION, not
    // a hope, and it has two hard stops:
    //   * POSITION BUDGET: the window's position bytes may not exceed posBudget. The
    //     window is built from rowsEst to SS_POS_SAFETY_PCT of the budget and the
    //     writer counts the bytes it actually wrote and DIES past posBudget;
    //   * FILESYSTEM: statvfs on the scratch filesystem before every window, and the
    //     run DIES with the numbers rather than filling a shared box's disc.
    u64 windowRows = std::max<u64>(1, (posBudget * SS_POS_SAFETY_PCT / 100) / wavekey_rec_bytes());
    // THE STATVFS MARGIN IS A KNOB because on a real build the CONTAINER grows
    // while the windows are written: the pile relaunch sets 200 GB so the sorter
    // never eats the headroom the finish needs. Default 50 GB.
    const u64 posMarginBytes = [&] {
        const char* e = ::getenv("XSA_SUBDIV_SCRATCH_MARGIN_BYTES");
        return (e && *e) ? std::strtoull(e, nullptr, 10) : SS_SCRATCH_MARGIN_BYTES;
    }();   // statvfs headroom, journaled
    u64 posWinWritten = 0;         // bytes THIS window's scatter wrote
    u64 posWinWa = 0, posWinWb = 0;  // the window currently on disc
    u64 posPeakTotal = 0;          // max bytes EVER live in subdiv_pos
    u64 posPeakWindow = 0;         // the wave that window's peak belonged to
    u64 posAtDescent = 0;          // live bytes when the window's first wave descended
    u64 posWindowsDrained = 0;
    // P3: corpus-wide sweeps INSIDE a window. A wave of a window whose position
    // files exist must be descended from them (the local arm); a wave that falls
    // back to the global arm costs a whole corpus sweep, so it is counted and
    // journaled rather than hidden in the pass total.
    u64 posFallbackSweeps = 0;
    // THE SCATTER's window opener, defined with the scatter lambda below and CALLED
    // by the wave loop (see the interleave note there). posWindowEnd is the first
    // wave whose positions are NOT on disc: waves < posWindowEnd belong to the
    // window that is live now.
    std::function<size_t(size_t)> posOpenWindow;
    u64 posWindowEnd = 0;
    bool posWindowOpen = false;
    // THE CLASS'S EXACT CENSUS, collected BY THE SWEEP (it is the pass that sees
    // every one of the class's positions in ascending order, so pages are exact).
    std::vector<u64> wExactRows(size_t(waves), 0), wExactPages(size_t(waves), 0);
    // EXACT, and cheap: one stat per part file (a window holds at most
    // waves x scan-threads of them). Used for the accounting so no counter can
    // drift away from the disc it claims to describe.
    auto posDirBytes = [&]() -> u64 {
        DIR* d = ::opendir(posDir.c_str());
        if (!d) die("opendir " + posDir);
        u64 bytes = 0;
        struct dirent* e;
        while ((e = ::readdir(d)) != nullptr) {
            if (e->d_name[0] == '.' && (e->d_name[1] == 0 ||
                (e->d_name[1] == '.' && e->d_name[2] == 0))) continue;
            struct stat st{};
            const std::string p = posDir + "/" + e->d_name;
            if (::stat(p.c_str(), &st) == 0 && S_ISREG(st.st_mode)) bytes += u64(st.st_size);
        }
        ::closedir(d);
        return bytes;
    };
    auto posUnlinkWindow = [&](size_t wa, size_t wb) {
        u64 gone = 0, held = 0;
        for (size_t i = wa; i < wb; ++i)
            for (u64 t = 0; t < std::max<u64>(1, threads); ++t) {
                char name[512];
                std::snprintf(name, sizeof name, "%s/w%zu.p%05" PRIu64, posDir.c_str(), i, t);
                struct stat st{};
                if (::stat(name, &st) != 0) continue;
                held += u64(st.st_size);
                if (::unlink(name) == 0) gone += u64(st.st_size);
                else die(std::string("unlink position part ") + name);
            }
        return std::pair<u64,u64>(gone, held);
    };
    // THE BUDGET AS A HARD GUARD, not a target: rowsEst is a SAMPLE estimate, so the
    // window is planned to SS_POS_SAFETY_PCT and the bytes are counted as written.
    auto pos_budget_die = [&](const char* what, u64 actual) {
        die(std::string("position window exceeded --subdiv-position-budget-bytes (") + what +
            "): window=[" + std::to_string(posWinWa) + "," + std::to_string(posWinWb) +
            ") position_bytes=" + std::to_string(actual) + " budget_bytes=" + std::to_string(posBudget) +
            " target_bytes=" + std::to_string(posBudget * SS_POS_SAFETY_PCT / 100) +
            " (window_rows=" + std::to_string(windowRows) +
            "). The plan's rowsEst underestimated the window by more than " +
            std::to_string(100 - int(SS_POS_SAFETY_PCT)) +
            "%: lower XSA_SUBDIV_POSITION_BUDGET_BYTES is not the lever (it is already the cap),"
            " raise it so the window has room, or lower --budget-bytes so the wave goal shrinks"
            " and the plan cuts smaller waves. Nothing is written past the cap");
    };
    // ============ THE WAVE'S BAND PLAN, COMPUTED BEFORE ITS SWEEP =============
    // THE ONE STRUCTURAL CONSEQUENCE OF EXTRACTING AT SWEEP TIME. A wave's band
    // FENCES have to exist before the sweep that carries the wave's rows, because
    // the sweep now ROUTES each position into the band it belongs to (it has the
    // corpus window in its hands, so routing costs no corpus access and has no
    // look-ahead limit - a fence may be 24, 48, ... 192 bytes deep).
    //
    // The plan itself costs the corpus NOTHING for every depth the survey's
    // prefix cache covers (SS_PLAN's corpus_reads); computing a whole window's
    // plans up front is therefore the same work the wave loop used to do one wave
    // at a time, moved ahead of the sweep that needs it. Each plan is computed
    // ONCE and reused by the wave loop (that is where the band plan's receipts are
    // printed, so a wave is priced exactly once).
    struct WavePlan {
        std::vector<TapeLeaf> plan;
        std::vector<TapeFence> bounds;
        std::vector<FencePfx> fences;
        u64 maxFenceDepth = 24;
        u64 nbands = 0;
    };
    std::vector<std::unique_ptr<WavePlan>> wplans;
    wplans.resize(size_t(waves));
    auto planWave = [&](size_t wi) -> WavePlan& {
        if (wplans[wi]) return *wplans[wi];
        std::unique_ptr<WavePlan> wp(new WavePlan());
        const Wave& W = wl[wi];
        const u8* Wpre = W.preLen ? preArena.data() + W.preOff : nullptr;
        // THE WAVE PREDICATE, on bytes the caller already holds (`q`). One
        // definition, three callers: this census, the sweep and the tail loop.
        auto wave_match_q = [&](const u8* q, u64 p) -> bool {
            for (u64 i = 0; i + 1 < W.depth; ++i) if (q[i] != Wpre[i]) return false;
            const unsigned cE = q[W.depth - 1];
            if (cE < W.bLo || cE >= W.bHi) return false;
            return !W.sliced || (p >= W.posLo && p < W.posHi);
        };
        auto wave_match = [&](u64 p) -> bool {
            // The plan and sweep use remapped symbols, including finite tails.
            // Mixing raw bytes with padded symbols can admit one tail twice.
            const u64 avail = p < FILE_N ? FILE_N - p : 0;
            auto symbol = [&](u64 i) -> unsigned {
                return i < avail ? (REMAP ? REMAP[T[p + i]] : T[p + i])
                                 : SENTINEL_SYMBOL;
            };
            for (u64 i = 0; i + 1 < W.depth; ++i)
                if (symbol(i) != Wpre[i]) return false;
            const unsigned c = symbol(W.depth - 1);
            return c >= W.bLo && c < W.bHi &&
                   (!W.sliced || (p >= W.posLo && p < W.posHi));
        };
        // THE CENSUS IS FREE: the wave's sampled positions are answered from the
        // survey's prefix cache, never from a fresh 4 KB page per sample (the
        // measured defect: ~4 M scattered reads per level).
        std::vector<u64> waveSample;
        {
            bool censused = false;
            if (W.depth <= S.P) {
                censused = true;
                for (u64 i = 0; i < S.samples; ++i) {
                    const u64 p = S.pos(i);
                    if (p >= KEY_N) continue;
                    if (wave_match_q(&S.pre[size_t(i) * S.P], p)) waveSample.push_back(p);
                }
            }
            if (!censused) {  // deeper than the cache: the text, journaled
                PLAN_CORPUS_CALLS.fetch_add(1, std::memory_order_relaxed);
                PLAN_CORPUS_BYTES.fetch_add(u64(sk.size()) * W.depth, std::memory_order_relaxed);
                for (u64 p : sk) if (wave_match(p)) waveSample.push_back(p);
            }
        }
        // The band plan compares SAMPLED positions: from the cache when it covers
        // the depth, from the text only if it does not.
        auto keycmp = [&](u64 a, u64 b, u64 depth) -> int {
            const u64 ia = a / stride, ib = b / stride;
            if (depth <= S.P && a % stride == 0 && b % stride == 0 &&
                ia < S.samples && ib < S.samples) {
                const u8* pa = &S.pre[size_t(ia) * S.P];
                const u8* pb = &S.pre[size_t(ib) * S.P];
                const u64 cap = std::min<u64>(depth, std::min(FILE_N - a, FILE_N - b));
                for (u64 i = 0; i < cap; ++i)
                    if (pa[i] != pb[i]) return pa[i] < pb[i] ? -1 : 1;
                if (cap == depth || a == b) return 0;
                return FILE_N - a < FILE_N - b ? -1 : 1;
            }
            const u64 bytes = std::min<u64>(depth, 2 * 24);
            g_tape_fence_bytes += bytes;
            PLAN_CORPUS_CALLS.fetch_add(1, std::memory_order_relaxed);
            PLAN_CORPUS_BYTES.fetch_add(bytes, std::memory_order_relaxed);
            return prefix_cmp(a, b, depth);
        };
        auto pageof = [&](u64 p) -> u32 {
            const u64 i = p / stride;
            if (p % stride == 0 && i < S.samples) return S.page[size_t(i)];
            return u32(p / SS_SURVEY_PAGE);
        };
        // THE PLAN IS CUT AT THE CURRENT WORK UNIT. A band that cannot be
        // allocated halves rows_per_band; a wave already SWEPT cannot be re-cut
        // (its rows are already in band parts), so the shrink applies from the
        // next WINDOW. Journaled where it happens.
        wp->plan = plan_tape(std::move(waveSample), stride, rows_per_band, wi, trailing,
                             keycmp, pageof, SS_SURVEY_PAGE, FILE_N);
        const u64 nbands = wp->plan.size();
        for (size_t i = 1; i < wp->plan.size(); ++i) wp->bounds.push_back(wp->plan[i].first);
        // THE FENCES, RESOLVED ONCE. Routing a position against a fence needs the
        // fence's PREFIX BYTES; reading them per position would put a corpus read
        // back in the descent. They are resolved here, from the prefix cache when
        // the fence position is a sample (zero corpus reads), from the text
        // otherwise, and every routing arm compares against the SAME bytes.
        wp->fences.reserve(wp->bounds.size());
        for (const TapeFence& f : wp->bounds) {
            FencePfx fp;
            fp.pos = f.pos; fp.depth = f.depth; fp.after = f.after;
            fp.flen = f.pos >= FILE_N ? 0 : std::min<u64>(f.depth, FILE_N - f.pos);
            fp.pfx.resize(size_t(fp.flen));
            const u64 i = f.pos / stride;
            if (f.pos % stride == 0 && i < S.samples && fp.flen <= S.P) {
                std::memcpy(fp.pfx.data(), &S.pre[size_t(i) * S.P], size_t(fp.flen));
            } else {
                for (u64 k = 0; k < fp.flen; ++k) fp.pfx[size_t(k)] = u8(sym_at(f.pos + k));
                g_tape_fence_bytes += fp.flen;
                PLAN_CORPUS_CALLS.fetch_add(1, std::memory_order_relaxed);
                PLAN_CORPUS_BYTES.fetch_add(fp.flen, std::memory_order_relaxed);
            }
            wp->maxFenceDepth = std::max(wp->maxFenceDepth, fp.flen);
            wp->fences.push_back(std::move(fp));
        }
        // ---- THE LEAF RECEIPT: rows are a proxy, pages are what the leaf sort
        // pays. Every band here IS a leaf of the plan (rows <= rows_per_band from
        // plan_tape's own x0.8 goal), so its expected page footprint is journaled
        // and the second leaf term (coverage <= small_fraction) is checked against
        // it with the number that failed, if it fails.
        for (size_t i = 0; i < wp->plan.size(); ++i) {
            const double bandCov = double(wp->plan[i].pages) * double(stride) / double(FILE_N);
            const double bandPageFrac = double(wp->plan[i].pages) * double(SS_SURVEY_PAGE) /
                                        double(FILE_N);
            const bool covOk = bandPageFrac <= leafCovCap;
            std::fprintf(stderr,
                "SS_SUBDIV_LEAF wave=%zu band=%zu rows_est=%" PRIu64 " samples=%" PRIu64
                " pages=%" PRIu64 " page_footprint_bytes=%" PRIu64 " coverage=%.6f"
                " page_fraction=%.4f cap=%.4f ok=%d depth=%" PRIu64 "\n",
                wi, i, wp->plan[i].samples * stride, wp->plan[i].samples, wp->plan[i].pages,
                wp->plan[i].pages * SS_SURVEY_PAGE, bandCov, bandPageFrac, leafCovCap, int(covOk),
                wp->plan[i].first.depth);
            if (covOk) ++subdivLeaves;
        }
        wp->nbands = nbands;
        WavePlan& out = *wp;
        wplans[wi] = std::move(wp);
        return out;
    };

    // THE SCATTER LAMBDAS ARE MAIN-SCOPE ON PURPOSE (see the note at their end).
    std::fprintf(stderr,
        "SS_SUBDIV_POSBUDGET position_budget_bytes=%" PRIu64 " window_rows=%" PRIu64
            " bytes_per_row=%zu safety_pct=%" PRIu64 " window_target_bytes=%" PRIu64
            " scratch_margin_bytes=%" PRIu64
            " local_waves=%" PRIu64 " global_waves=%" PRIu64
            " local_rows_est=%" PRIu64 " projected_passes=%" PRIu64
            " rule=ceil(local_rows*8/position_budget);peak_is_one_window_not_the_corpus\n",
            posBudget, windowRows, wavekey_rec_bytes(), SS_POS_SAFETY_PCT,
            posBudget * SS_POS_SAFETY_PCT / 100, posMarginBytes,
            subdivLocal, subdivGlobal, subdivLocalRows,
            (subdivLocalRows + windowRows - 1) / std::max<u64>(1, windowRows));
        // ============ THE SWEEP THAT EXTRACTS AND ROUTES ====================
        // One sequential pass over the corpus serves EVERY wave of the window:
        // each position that matches a wave's predicate is ROUTED against that
        // wave's fences (in full depth - the buffer is here) and its K key bytes
        // are captured out of the SAME buffer, into the record the sweep writes:
        //
        //     (position | carried symbol, key[K])     = 8 + K bytes
        //
        // That is the whole point of this shape: the leaf sort never reads the
        // corpus for a key it could have been handed here. The record IS the band
        // row - the descent has nothing left to rebuild.
        auto scatter_window = [&](size_t wa, size_t wb) {
            posWinWa = wa; posWinWb = wb; posWinWritten = 0;
            const u64 K = g_wave_key_bytes;
            const u64 rec = row_bytes;              // 8 + K
            // ---- THE PLANS, THEN GUARD 1: THE FILESYSTEM ----
            const u64 nw = wb - wa;
            std::vector<WavePlan*> wps(nw, nullptr);
            for (u64 i = 0; i < nw; ++i) wps[size_t(i)] = &planWave(wa + size_t(i));
            u64 maxBands = 1;
            for (u64 i = 0; i < nw; ++i) maxBands = std::max(maxBands, wps[size_t(i)]->nbands);
            {
                u64 need = 0;
                for (size_t i = wa; i < wb; ++i) need += std::max<u64>(1, wl[i].rowsEst) * rec;
                struct statvfs vfs{};
                if (::statvfs(posDir.c_str(), &vfs) != 0) die("statvfs " + posDir);
                const u64 freeb = u64(vfs.f_bavail) * u64(vfs.f_frsize);
                std::fprintf(stderr,
                    "SS_SUBDIV_POSSPACE window=[%zu,%zu) free_bytes=%" PRIu64
                    " needed_bytes=%" PRIu64 " row_bytes=%" PRIu64
                    " margin_bytes=%" PRIu64 " budget_bytes=%" PRIu64
                    " ok=%d\n", wa, wb, freeb, need, rec, posMarginBytes, posBudget,
                    int(freeb >= need + posMarginBytes));
                if (freeb < need + posMarginBytes)
                    die("subdiv wave window does not fit the scratch filesystem: free_bytes=" +
                        std::to_string(freeb) + " needed_bytes=" + std::to_string(need) +
                        " (the window's rowsEst x " + std::to_string(rec) +
                        " B = position+symbol+key) margin_bytes=" + std::to_string(posMarginBytes) +
                        " window=[" + std::to_string(wa) + "," + std::to_string(wb) +
                        ") scratch_dir=" + posDir +
                        ". THE KNOBS: free space, or lower --subdiv-position-budget-bytes"
                        " (XSA_SUBDIV_POSITION_BUDGET_BYTES) so each window is smaller"
                        " (more corpus passes), or point --scratch at a filesystem with room."
                        " Refusing to fill the disc");
            }
            const double ts = now_sec();
            // THE FAST FILTER: the union of the window's waves, reduced to the
            // FIRST bytes they can match. A position whose first byte is not in
            // the window costs one table lookup and one branch.
            std::vector<u8> firstOk(256, 0);
            for (size_t i = wa; i < wb; ++i) {
                const Wave& W = wl[i];
                if (W.depth == 1) {
                    for (unsigned c = W.bLo; c < W.bHi; ++c) firstOk[c] = 1;
                } else if (W.preLen) {
                    firstOk[preArena[W.preOff]] = 1;
                }
            }
            const u64 nt = std::max<u64>(1, std::min<u64>(threads, std::max<u64>(1, FILE_N / (1u << 20) + 1)));
            // ONE STAGING BUFFER PER (thread, wave, band). The stage term is the
            // planner's, so the buffer size is DERIVED from it, never a constant:
            // a window of 30 waves x 30 bands must still fit the price the plan paid.
            const u64 nb = nw * maxBands;
            u64 bufsz = 1u << 20;
            while (nb * nt * bufsz > std::max<u64>(1u << 22, budget.stage) && bufsz > (1u << 12))
                bufsz >>= 1;
            std::vector<std::vector<std::vector<u8>>> pb(nt, std::vector<std::vector<u8>>(size_t(nb)));
            for (u64 t = 0; t < nt; ++t)
                for (u64 i = 0; i < nb; ++i) pb[size_t(t)][size_t(i)].reserve(bufsz);
            std::vector<std::vector<u8>> made(nt, std::vector<u8>(size_t(nb), 0));
            std::vector<int> curFd(nt, -1);
            std::vector<u64> curKey(nt, ~0ull);
            std::vector<std::string> err(nt);
            std::mutex exact_mu;
            std::atomic<u64> rowsOut{0};
            // THE BYTES THIS WINDOW HAS WRITTEN, counted at the write itself so the
            // budget check below cannot be fooled by a stat() that has not caught up.
            std::atomic<u64> bytesOut{0};
            auto flushp = [&](u64 t, u64 key) {
                auto& v = pb[size_t(t)][size_t(key)];
                if (v.empty()) return;
                if (curFd[size_t(t)] < 0 || curKey[size_t(t)] != key) {
                    if (curFd[size_t(t)] >= 0) {
                        if (::close(curFd[size_t(t)])) die("close band part");
                        curFd[size_t(t)] = -1;
                    }
                    const u64 i = key / maxBands, b = key % maxBands;
                    char name[512];
                    std::snprintf(name, sizeof name, "%s/w%" PRIu64 ".b%05" PRIu64 ".p%05" PRIu64,
                                  scratch.c_str(), u64(wa + i), b, t);
                    const int f = ::open(name, O_WRONLY | O_CREAT |
                                         (made[size_t(t)][size_t(key)] ? O_APPEND : O_TRUNC), 0666);
                    if (f < 0) die(std::string("create band part ") + name);
                    curFd[size_t(t)] = f; curKey[size_t(t)] = key;
                    made[size_t(t)][size_t(key)] = 1;
                    noteFdPeak();
                }
                // GUARD 2: THE WINDOW BUDGET, on the bytes actually written. A
                // budget that is only a planning target is not a budget.
                const u64 after = bytesOut.fetch_add(u64(v.size())) + u64(v.size());
                if (after > posBudget) pos_budget_die("at write", after);
                {
                    size_t off = 0;
                    while (off < v.size()) {
                        ssize_t wr = ::write(curFd[size_t(t)], v.data() + off, v.size() - off);
                        if (wr <= 0) die("write band part");
                        off += size_t(wr);
                    }
                }
                rowsOut.fetch_add(u64(v.size()) / rec);
                v.clear();
            };
            std::vector<std::thread> ts_;
            for (u64 t = 0; t < nt; ++t)
                ts_.emplace_back([&, t]() {
                    const u64 fileN = FILE_N;
                    const u64 lo = fileN * t / nt, hi = fileN * (t + 1) / nt;
                    // THE LOOK-AHEAD IS DATA: the predicate's depth, the fences'
                    // depth and the key window's end, whichever is deepest.
                    u64 need = 1;
                    for (u64 i = 0; i < nw; ++i) {
                        const Wave& W = wl[wa + size_t(i)];
                        need = std::max<u64>(need, W.depth);
                        need = std::max<u64>(need, wps[size_t(i)]->maxFenceDepth);
                        need = std::max<u64>(need, W.preLen + K);
                        need = std::max<u64>(need, W.preLen + g_wave_run_cap + 1);
                    }
                    std::vector<u8> buf(SS_SCAN_CHUNK + need + 128);
                    std::vector<u8> pad;
                    // THE CLASS'S EXACT CENSUS, per scan thread: the exact row
                    // count and the exact number of 1 MiB pages it occupies (one
                    // page change per ascending position; the scan ranges are
                    // disjoint across threads, so the sums are the corpus's own).
                    std::vector<u64> exRows(nw, 0), exPages(nw, 0), lastPage(nw, ~0ull);
                    for (u64 base = lo; base < hi;) {
                        const u64 chunk = std::min<u64>(SS_SCAN_CHUNK, hi - base);
                        // ONE-BYTE RUN-UP (the symbol byte at p-1), the same
                        // margin the band-part sweep below carries: at a chunk
                        // start q[-1] was buf.data()[-1] - an out-of-bounds
                        // read that (fresh mmap pages being zero) shipped
                        // phantom sentinel-symbol records at chunk starts
                        // (measured on the concresca 30 GB calibration: 9+
                        // c=0 impostors, head==tail==the chunk start).
                        const u64 from = base ? base - 1 : base;
                        const u64 real = std::min<u64>(chunk + need + 1, FILE_N - from);
                        if (real) read_window(fd, from, real, buf);   // remapped in place
                        const u64 joff = base ? 1 : 0;
                        for (u64 j = 0; j < chunk && base + j < KEY_N; ++j) {
                            const u64 p = base + j;
                            if (j + joff >= real) break;       // past the text
                            const u8* q = buf.data() + j + joff;
                            if (!firstOk[q[0]]) continue;
                            const u64 avail = FILE_N - p;
                            if (j + joff + need > real) {
                                if (p + need <= FILE_N) break;   // the run-up: next chunk
                                // THE FILE'S END: pad with the virtual END symbol, which
                                // is what the predicate and the leaf read past the text
                                // anyway (the leaf's END bucket is decided from rem).
                                if (pad.size() < size_t(need)) pad.assign(size_t(need), SENTINEL_SYMBOL);
                                if (avail > need) die("sweep pad overflow");
                                std::memcpy(pad.data(), q, size_t(avail));
                                q = pad.data();
                            }
                            // ---- THE WAVE: a position belongs to exactly one, and
                            // the fast filter has already matched byte 0.
                            u64 hitW = ~0ull;
                            for (u64 i = 0; i < nw; ++i) {
                                const Wave& W = wl[wa + size_t(i)];
                                const u8* Wpre = W.preLen ? preArena.data() + W.preOff : nullptr;
                                bool hit = true;
                                for (u64 k = 0; k + 1 < W.depth; ++k)
                                    if (q[k] != Wpre[k]) { hit = false; break; }
                                if (!hit) continue;
                                const unsigned cE = q[W.depth - 1];
                                if (cE < W.bLo || cE >= W.bHi) continue;
                                if (W.sliced && (p < W.posLo || p >= W.posHi)) continue;
                                hitW = i;
                                break;
                            }
                            if (hitW == ~0ull) continue;
                            const Wave& W = wl[wa + size_t(hitW)];
                            WavePlan& WP = *wps[size_t(hitW)];
                            // ---- THE BAND: the same fence bytes the descent's
                            // local and global arms compare against.
                            const u64 b = WP.fences.empty() ? 0 : route_fences(q, p, avail, WP.fences);
                            const u64 bnd = std::min<u64>(b, WP.nbands ? WP.nbands - 1 : 0);
                            // ---- THE RECORD: position|symbol, then key[K] out of
                            // THIS buffer (no second read, no second seek).
                            const u64 pk = pack_sym(p, p == 0 ? SENTINEL_SYMBOL : q[-1]);
                            auto& v = pb[size_t(t)][size_t(hitW * maxBands + bnd)];
                            v.resize(v.size() + size_t(rec));
                            u8* dst = v.data() + v.size() - size_t(rec);
                            std::memcpy(dst, &pk, 8);
                            std::memcpy(dst + 8, q + W.preLen, size_t(K));
                            // THE RUN DIGIT, out of the SAME buffer the predicate
                            // and the key just used. avail is measured from the
                            // position's first byte, so the walk never reads past
                            // the text and end-of-text IS the terminator.
                            u32 runL = 0; u16 runT = 0;
                            wavekey_run_digit(q + W.preLen, avail - std::min<u64>(avail, W.preLen),
                                              g_wave_run_cap, runL, runT);
                            std::memcpy(dst + 8 + size_t(K), &runL, 4);
                            std::memcpy(dst + 12 + size_t(K), &runT, 2);
                            ++exRows[size_t(hitW)];
                            if (p / SS_SURVEY_PAGE != lastPage[size_t(hitW)]) {
                                lastPage[size_t(hitW)] = p / SS_SURVEY_PAGE;
                                ++exPages[size_t(hitW)];
                            }
                            if (v.size() >= bufsz) flushp(t, hitW * maxBands + bnd);
                        }
                        base += chunk;
                    }
                    for (u64 i = 0; i < nb; ++i) flushp(t, i);
                    if (curFd[size_t(t)] >= 0) { if (::close(curFd[size_t(t)])) die("close band part"); curFd[size_t(t)] = -1; }
                    {
                        std::lock_guard<std::mutex> lk(exact_mu);
                        for (u64 i = 0; i < nw; ++i) {
                            wExactRows[size_t(wa + i)] += exRows[size_t(i)];
                            wExactPages[size_t(wa + i)] += exPages[size_t(i)];
                        }
                    }
                    noteFdPeak();
                });
            for (auto& th : ts_) th.join();
            for (u64 t = 0; t < nt; ++t) if (!err[size_t(t)].empty()) die(err[size_t(t)]);
            u64 bytes = 0;
            for (u64 i = 0; i < nw; ++i) {
                for (u64 bb = 0; bb < wps[size_t(i)]->nbands; ++bb) {
                    for (u64 t = 0; t < nt; ++t) {
                        char name[512];
                        std::snprintf(name, sizeof name, "%s/w%" PRIu64 ".b%05" PRIu64 ".p%05" PRIu64,
                                      scratch.c_str(), u64(wa + i), bb, t);
                        struct stat st{};
                        if (::stat(name, &st) == 0) bytes += u64(st.st_size);
                    }
                }
            }
            ++scatterPasses;
            scatterBytes += FILE_N;
            scatterRows += bytes / rec;
            std::fprintf(stderr,
                "SS_SCATTER pass=%" PRIu64 " waves=[%zu,%zu) waves_n=%" PRIu64
                " bytes_read=%" PRIu64 " rows=%" PRIu64 " row_bytes=%" PRIu64
                " window_bytes=%" PRIu64 " max_bands=%" PRIu64
                " rows_est=%" PRIu64 " wall=%.2f"
                " rule=one_sweep_per_window,keys_extracted_during_it,routed_into_band_parts\n",
                scatterPasses, wa, wb, nw, FILE_N, bytes / rec, rec, bytes, maxBands,
                [&] { u64 r = 0; for (size_t i = wa; i < wb; ++i) r += wl[i].rowsEst; return r; }(),
                now_sec() - ts);
        };
        // ============ THE WINDOW IS SOWN LAZILY, BY THE EMIT LOOP ============
        // The window loop used to live HERE, i.e. every window's positions were
        // written before the wave loop descended the first one. It is now
        // `posOpenWindow`, called from the wave loop the moment it reaches a local
        // wave with no window on disc. Waves are in key order and a window is a
        // consecutive range of them, so the emit order - and therefore the band
        // order, the band numbering, prev_wave_last and the producer-state
        // publication - is IDENTICAL to the un-interleaved one; only the moment the
        // positions are written moved.
        // ---- B. ADAPTIVE GEOMETRY: the governor may SHRINK the next window -----
        // The driver samples live scratch and, when it is over its target, writes
        // `position_budget_bytes=N` into <scratch>/geometry.ctl. The sorter re-reads
        // that file before EVERY window, so the NEXT window is smaller than the
        // last: a control loop on our own sizes (no signals, no process control).
        // The product is unchanged by construction - the window only decides how
        // many consecutive waves are seeded by one sweep; the band stream, its
        // order and its numbering are byte-identical. It never GROWS (the plan's
        // budget is the maximum) and never goes below ONE wave (the plan caps each
        // wave at pos_budget/8, so a window can always hold a single wave).
        const u64 maxLocalWaveRows = [&] {
            u64 m = 1;
            for (size_t i = 0; i < wl.size(); ++i) {
                if (wl[i].strat == SS_STRAT_LOCAL && !wl[i].sliced && wl[i].rowsEst > m) m = wl[i].rowsEst;
            }
            return m;
        }();
        auto refreshGeometry = [&]() {
            const std::string ctl = scratch + "/geometry.ctl";
            int fd = ::open(ctl.c_str(), O_RDONLY | O_CLOEXEC);
            if (fd < 0) return;
            char buf[256];
            const ssize_t got = ::read(fd, buf, sizeof buf - 1);
            ::close(fd);
            if (got <= 0) return;
            buf[got] = 0;
            u64 want = 0;
            const char* k = std::strstr(buf, "position_budget_bytes=");
            if (k) want = std::strtoull(k + 23, nullptr, 10);
            if (want == 0 || want >= posBudget) return;
            // one wave must always fit the window, or the window cannot be opened
            const u64 floorBytes = maxLocalWaveRows * wavekey_rec_bytes() * 100 / SS_POS_SAFETY_PCT;
            const u64 eff = std::max<u64>(want, floorBytes);
            if (eff >= posBudget) return;
            std::fprintf(stderr,
                "SS_GEOMETRY action=shrink source=control_file file=%s declared_bytes=%" PRIu64
                " from_bytes=%" PRIu64 " to_bytes=%" PRIu64 " floor_bytes=%" PRIu64
                " max_wave_rows=%" PRIu64 " rule=next_window_only,product_unchanged\n",
                ctl.c_str(), posBudgetDeclared, posBudget, eff, floorBytes, maxLocalWaveRows);
            posBudget = eff;
            windowRows = std::max<u64>(1, (posBudget * SS_POS_SAFETY_PCT / 100) / wavekey_rec_bytes());
        };
        posOpenWindow = [&](size_t w) -> size_t {
            refreshGeometry();
            size_t w1 = w;
            u64 rows = 0;
            while (w1 < waves && wl[w1].strat == SS_STRAT_LOCAL && !wl[w1].sliced) {
                const u64 add = std::max<u64>(1, wl[w1].rowsEst);
                if (w1 > w && rows + add > windowRows) break;
                rows += add;
                ++w1;
            }
            if (w1 == w) {
                // A single wave that will not fit a window is a PLAN failure: the plan
                // caps every wave's rowsEst at posBudget/8 (waveGoal). Stop here rather
                // than write past the budget.
                die("subdiv: one local wave is larger than the position window: wave=" +
                    std::to_string(w) + " rows_est=" + std::to_string(wl[w].rowsEst) +
                    " window_rows=" + std::to_string(windowRows) +
                    " position_budget_bytes=" + std::to_string(posBudget) +
                    " - the plan should have split it (waveGoal is capped at posBudget/8)");
            }
            scatter_window(w, w1);
            posWinWritten = posDirBytes();
            if (posWinWritten > posBudget) pos_budget_die("at window close", posWinWritten);
            posAtDescent = posWinWritten;
            if (posAtDescent > posPeakTotal) { posPeakTotal = posAtDescent; posPeakWindow = w; }
            return w1;
        };
    // NOTE: both lambdas above live in MAIN's scope (no enclosing block): a
    // posOpenWindow that captured `scatter_window` by reference across a block
    // boundary is a dangling capture, and ASAN caught it as
    // "stack-use-after-scope ... 'scatter_window'" on the `mixed` fixture.

    std::unique_ptr<Pool> pool(new Pool((unsigned)std::max<u64>(1, threads)));
    std::string cmd = "mkdir -p '" + scratch + "'";
    if (std::system(cmd.c_str()) != 0) die("scratch prep failed");

    // SAMPLED INVERSE: ISA[p] for every k-th POSITION. Anchors are keyed by
    // position, which is invariant under the finish's repair (run indices are not,
    // and run lengths change), so an anchor lets the finish RESYNC its rank cursor.
    // 10 GB at pile with k=1024, against 10.5 TB for the full inverse.
    int ifd = -1;
    if (!isaOut.empty()) {
        ifd = ::open(isaOut.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0666);
        if (ifd < 0) die("create sampled ISA");
        u64 ih[4] = {1363761235ull /*'SXIQ'*/, 1ull, N, isaK};
        if (::write(ifd, ih, 32) != 32) die("write ISA header");
        const u64 ne = (N + isaK - 1) / isaK;
        if (::ftruncate(ifd, off_t(32 + ne * 8)) != 0) die("size sampled ISA");
    }
    int sampleFd = -1;
    if (!orderSample.empty()) {
        if (!sampleCount || sampleCount > 1048576 || sampleLo >= N || sampleCount > N - sampleLo)
            die("order sample range invalid (maximum 1048576 rows)");
        sampleFd = ::open(orderSample.c_str(), O_WRONLY | O_CREAT | O_EXCL, 0666);
        if (sampleFd < 0) die("create bounded order sample");
        u64 sh[6] = {0x0000000141535853ull, N, 1, sampleCount, N, 10};
        if (::write(sampleFd, sh, 48) != 48) die("write order sample header");
    }
    u64 globalBand = 0;
    auto bandPath = [&](u64 b, const char* suffix) {
        return tapeBands + "/band_" + std::to_string(b) + suffix;
    };
    auto producerState = [&](u64 band, const char* phase) {
        if (tapeBands.empty()) return;
        const std::string path = bandPath(band, ".producer-state");
        { std::ofstream out(path + ".tmp"); out << phase << "\n";
          if (!out.good()) die("write producer state " + path); }
        if (::rename((path + ".tmp").c_str(), path.c_str())) die("publish producer state " + path);
    };
    const u64 reorderRowCapacity = std::max<u64>(1, budget.stage / 8);
    auto marker = [&](const std::string& path) {
        int f = ::open(path.c_str(), O_WRONLY | O_CREAT | O_EXCL, 0666);
        if (f < 0) die("create tape marker " + path);
        ::close(f);
    };
    // ============ THE TWO CONSUMERS, AND WHY THEIR WINDOWS DIFFER ============
    // band_<i>.sa has ONE consumer: cross_lcp_merge's tape emit absorbs the band,
    // unlinks it and stamps band_<i>.consumed - a per-band handshake at the
    // sorter's own pace, so K=pending_bands bounds it.
    // band_<i>.lcp has a DIFFERENT consumer: xsa_finish's rank-cursor fold. The
    // fold stages ONE PIECE BAND at a time and a piece band is 65536 BWT RUNS -
    // not rows - so it cannot retire its first slice until it owns 65536 runs
    // worth of slice, i.e. 65536 x (rows per run) ROWS. Holding the slice to the
    // SA's K-band handshake deadlocked exactly when K x rows_per_band was smaller
    // than that (measured at 4 MB: 8 x 7421 = 59,368 rows < one fold band): the
    // sorter waited for band_0.lcp.consumed while the finish waited for the piece
    // of a band the sorter had not published. The credit below is MEASURED from
    // the run structure this producer already emits, never assumed.
    std::atomic<u64> lcpRowsSeen{0}, lcpRunsSeen{0};
    auto lcpFoldRows = [&]() -> u64 {                 // ROWS spanned by one 65536-RUN piece band
        const u64 seenRows = lcpRowsSeen.load(std::memory_order_relaxed);
        const u64 seenRuns = std::max<u64>(1, lcpRunsSeen.load(std::memory_order_relaxed));
        const double rowsPerRun = seenRows ? double(seenRows) / double(seenRuns) : 1.0;
        return u64(65536.0 * rowsPerRun) + 1;
    };
    // THE CREDIT IS A ROW BUDGET OF UNCONSUMED SLICE, and it is set from the
    // measured fold-band span. Measured at the 4 MB fixture (rows_per_run 2.48,
    // band 7421 rows): 400,000 rows stalls the ring, 672,000 completes - i.e. the
    // required slack is several fold bands, not one, because the emit absorbs rows
    // into ITS current piece band before the finish can fold and retire. The rule
    // below is 8 fold bands; if that is ever too small the wait GROWS it (doubling,
    // journaled) instead of hanging - the ring always breaks, and LCP_SLICE still
    // reports what was actually live.
    std::atomic<u64> lcpCreditRows{0};
    lcpCreditRows.store([&] {
        const char* e = ::getenv("SS_LCP_CREDIT_ROWS");
        const u64 want = (e && *e) ? std::strtoull(e, nullptr, 10) : 0;
        if (want && want < std::max<u64>(u64(65536), rows_per_band))
            die("SS_LCP_CREDIT_ROWS below one fold band (65536 runs) would deadlock the fold");
        return want ? want : 8 * lcpFoldRows();
    }());
    auto lcpWindowNow = [&]() -> u64 {
        const u64 rows = lcpCreditRows.load(std::memory_order_relaxed);
        const u64 need = (rows + rows_per_band - 1) / rows_per_band + 1;
        return std::max<u64>(pendingBands, need);
    };
    // Band waits diagnose ownership periodically. Diagnostics neither return
    // credits nor terminate the producer; external process ownership handles
    // failed peers. The legacy slice-credit arm below is not covered by this
    // protocol's progress argument (see DEADLOCK_FREEDOM.md).
    const double bandWaitDeadlineS = [] {
        const char* e = ::getenv("XSA_TAPE_WAIT_S");
        if (!e || !*e) e = ::getenv("SS_BAND_WAIT_TIMEOUT_S");
        if (!e || !*e) return 1800.0;
        const double v = std::strtod(e, nullptr);
        if (!(v > 0)) die("XSA_TAPE_WAIT_S / SS_BAND_WAIT_TIMEOUT_S must be positive");
        return v;
    }();
    std::mutex lcpLiveMu;
    std::deque<u64> lcpLive;                       // bytes of each PUBLISHED slice not yet retired
    u64 lcpPublished = 0, lcpLiveBytes = 0, lcpPeakLiveBytes = 0, lcpPeakLiveSlices = 0;
    // Retirement is in RANK ORDER (the finish unlinks slice j only after it folded
    // it), so once band_<back>.lcp.consumed exists every slice <= back is gone:
    // that makes the live figure below exact at the sampling instant, and between
    // two waits live only grows - so the max over waits IS the peak.
    auto retireUpTo = [&](u64 back) {
        std::lock_guard<std::mutex> lk(lcpLiveMu);
        while (lcpPublished - u64(lcpLive.size()) <= back && !lcpLive.empty()) {
            lcpLiveBytes -= lcpLive.front();
            lcpLive.pop_front();
        }
        lcpPeakLiveBytes = std::max(lcpPeakLiveBytes, lcpLiveBytes);
        lcpPeakLiveSlices = std::max<u64>(lcpPeakLiveSlices, u64(lcpLive.size()));
    };
    // Name an engaged wait after two seconds; report every completed duration
    // and periodically dump state without changing scheduling or capacity.
    auto waitMarker = [&](const std::string& path, const char* what, const char* who) {
        const double t0 = now_sec();
        bool said = false;
        double nextDiagnostic = bandWaitDeadlineS;
        while (::access(path.c_str(), F_OK) != 0) {
            // COOPERATIVE STOP inside the WAIT: the driver writes
            // <scratch>/stop.requested, and a wait on a consumer that has itself
            // stopped must end at the next poll rather than at the 6000 s
            // no-progress die. This is the sorter's per-consumer-marker boundary.
            if (!tapeBands.empty() &&
                ::access((tapeBands + "/../stop.requested").c_str(), F_OK) == 0) {
                std::fprintf(stderr, "STOP_OBSERVED phase=order-tape waiting_on=%s wall_s=%.3f\n",
                             what, now_sec() - t0);
                marker(tapeBands + "/producer.interrupted");
                ::_exit(75);
            }
            const double waitedS = now_sec() - t0;
            if (!said && waitedS > 2.0) {
                said = true;
                std::fprintf(stderr,
                    "SS_WAIT producer=scatter_sort blocks_on=%s path=%s writer=%s wall_s=%.1f\n",
                    what, path.c_str(), who, waitedS);
            }
            if (waitedS > nextDiagnostic) {
                nextDiagnostic += bandWaitDeadlineS;
                const std::string stem = path.substr(0, path.size() - std::strlen(".consumed"));
                struct stat st{};
                const bool exists = ::stat((stem + ".sa").c_str(), &st) == 0;
                std::ifstream stateFile(tapeBands + "/merge.state");
                std::string state; std::getline(stateFile, state);
                const bool opened = ::access((stem + ".opened").c_str(), F_OK) == 0;
                std::ifstream producerFile(stem + ".producer-state");
                std::string producerPhase; std::getline(producerFile, producerPhase);
                std::fprintf(stderr, "SS_DIAGNOSTIC path=%s writer=%s band_exists=%d band_bytes=%llu merge_opened=%d producer_phase=%s merge_state={%s}\n",
                    path.c_str(), who, int(exists), (unsigned long long)(exists ? st.st_size : 0),
                    int(opened), producerPhase.empty() ? "unclaimed" : producerPhase.c_str(), state.empty() ? "unavailable" : state.c_str());

            }
            ::usleep(10000);
        }
        std::fprintf(stderr, "SS_WAIT_DONE path=%s wall_s=%.3f\n", path.c_str(), now_sec() - t0);
    };
    // .consumed      <- cross_lcp_merge's tape emit, at READ time (payload in its buffer)
    // .lcp.consumed  <- xsa_finish, immediately after copying a slice into private memory
    auto waitBandConsumed = [&](u64 back) {
        waitMarker(bandPath(back, ".consumed"), "band.consumed", "emit-tape(cross_lcp_merge)");
    };
    // Reservation covers sorting plus publication. Return ANY read credit;
    // serial band-index credits would idle all workers behind one slow sort.
    // Called only while claim_mu is held; workers never need that mutex to
    // finish sorting, publish, or release their arena.
    std::deque<u64> bandReservations;
    auto reserveBand = [&](u64 band) {
        const double started = now_sec();
        double diagnostic = bandWaitDeadlineS;
        bool waiting = false;
        while (bandReservations.size() >= pendingBands) {
            for (auto it = bandReservations.begin(); it != bandReservations.end();) {
                if (::access(bandPath(*it, ".consumed").c_str(), F_OK) == 0)
                    it = bandReservations.erase(it);
                else ++it;
            }
            if (bandReservations.size() < pendingBands) break;
            const double elapsed = now_sec() - started;
            if (!waiting && elapsed >= 2) {
                waiting = true;
                std::fprintf(stderr, "SS_WAIT producer=scatter_sort blocks_on=band.queue band=%llu reservations=%zu wall_s=%.3f\n",
                    (unsigned long long)band, bandReservations.size(), elapsed);
            }
            if (elapsed >= diagnostic) {
                diagnostic += bandWaitDeadlineS;
                std::fprintf(stderr, "SS_DIAGNOSTIC queue=band capacity=%llu reservations=%zu next=%llu wall_s=%.3f\n",
                    (unsigned long long)pendingBands, bandReservations.size(), (unsigned long long)band, elapsed);
                for (u64 held : bandReservations) {
                    std::ifstream pf(bandPath(held, ".producer-state"));
                    std::string phase; std::getline(pf, phase);
                    std::fprintf(stderr, "SS_DIAGNOSTIC_BAND band=%llu phase=%s done=%d consumed=%d\n",
                        (unsigned long long)held, phase.c_str(),
                        int(::access(bandPath(held, ".done").c_str(), F_OK) == 0),
                        int(::access(bandPath(held, ".consumed").c_str(), F_OK) == 0));
                }
                std::ifstream mf(tapeBands + "/merge.state");
                std::string state; std::getline(mf, state);
                std::fprintf(stderr, "SS_DIAGNOSTIC_MERGE state={%s}\n", state.c_str());
            }
            ::usleep(10000);
        }
        std::fprintf(stderr, "SS_WAIT_DONE queue=band band=%llu wall_s=%.6f\n",
            (unsigned long long)band, now_sec() - started);
        bandReservations.push_back(band);
    };
    // The slice credit, with GROWTH instead of a hang: if the fold has not retired
    // the slice this band needs for SS_LCP_GROW_S (default 30 s), the credit
    // doubles and the wait re-targets a later slice. Every growth is journaled.
    const double lcpGrowS = [] {
        const char* e = ::getenv("SS_LCP_GROW_S");
        if (!e || !*e) return 30.0;
        const double v = std::strtod(e, nullptr);
        if (!(v > 0)) die("SS_LCP_GROW_S must be positive");
        return v;
    }();
    auto waitSliceCredit = [&](u64 tapeBand) {
        const double t0 = now_sec();
        for (;;) {
            const u64 lw = lcpWindowNow();
            if (tapeBand < lw) return;                       // inside the credit: go
            const u64 back = tapeBand - lw;
            if (::access(bandPath(back, ".lcp.consumed").c_str(), F_OK) == 0) {
                retireUpTo(back);
                return;
            }
            const double waitedS = now_sec() - t0;
            if (waitedS > lcpGrowS) {
                const u64 was = lcpCreditRows.load();
                if (was < N) {
                    lcpCreditRows.store(std::min<u64>(N, was * 2 + 1));
                    std::fprintf(stderr,
                        "SS_LCP_CREDIT_GROW rows=%llu -> %llu window=%llu waited_s=%.1f "
                        "blocked_on=band_%llu.lcp.consumed writer=finish(xsa_finish fold)\n",
                        (unsigned long long)was, (unsigned long long)lcpCreditRows.load(),
                        (unsigned long long)lcpWindowNow(), waitedS, (unsigned long long)back);
                }
            }
            if (waitedS > bandWaitDeadlineS)
                die("no consumer progress on slice.lcp.consumed band_" + std::to_string(back) +
                    " for " + std::to_string(int(waitedS)) + " s (finish); credit_rows=" +
                    std::to_string(lcpCreditRows.load()) + " of n=" + std::to_string(N));
            ::usleep(10000);
        }
    };
    if (!tapeBands.empty()) {
        struct stat ts{};
        if (::stat(tapeBands.c_str(), &ts) != 0 || !S_ISDIR(ts.st_mode)) die("tape directory must exist and be fresh");
        if (::access((tapeBands + "/manifest").c_str(), F_OK) == 0) die("stale tape manifest");
        int mf = ::open((tapeBands + "/manifest").c_str(), O_WRONLY | O_CREAT | O_EXCL, 0666);
        if (mf < 0) die("create tape manifest");
        std::string meta = std::to_string(N) + (lcpOn ? " 1\n" : " 2 " + std::to_string(pendingBands) + " " + std::to_string(reorderRowCapacity) + "\n");
        if (::write(mf, meta.data(), meta.size()) != (ssize_t)meta.size()) die("write tape manifest");
        ::close(mf);
        marker(tapeBands + "/ready");
        std::fprintf(stderr, "SS_TAPE K=%llu packed_row_bytes=8 wave_cap=%llu\n", (unsigned long long)pendingBands, (unsigned long long)cap_bytes);
        std::fprintf(stderr,
                     "SS_TAPE_CREDIT sa_window=%llu lcp_window0=%llu lcp_credit_rows0=%llu "
                     "rows_per_band=%llu wait_timeout_s=%.0f grow_s=%.0f\n",
                     (unsigned long long)pendingBands, (unsigned long long)lcpWindowNow(),
                     (unsigned long long)lcpCreditRows.load(), (unsigned long long)rows_per_band,
                     bandWaitDeadlineS, lcpGrowS);
    }
    int ofd = tapeBands.empty() ? ::open(out.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0666) : -1;
    if (tapeBands.empty() && ofd < 0) die("create out");
    // THE STREAM IS IN THE PRODUCT'S OWN SAMPLED-SA ANCHOR FORMAT ('SXSA'), so
    // kasai_column and every existing tool can consume it directly. The old header
    // here was 'SXLC' (the COLUMN magic) with n at the wrong offset, which made the
    // LCP column unbuildable from a tape SA - i.e. it silently disabled the Kasai
    // arm of the finish, the one thing that removes the finish's LCE wall.
    {
        u64 h[6];
        const uint32_t magic = 0x41535853u, ver = 1;   // 'SXSA', version 1
        std::memcpy(h, &magic, 4);
        std::memcpy((char*)h + 4, &ver, 4);
        h[1] = N;    // n
        h[2] = 1;    // k (full SA)
        h[3] = N;    // count
        h[4] = N;    // rows
        h[5] = 0;    // SA_ANCHOR_ROW_PAD: no transport frame (sentinel text)
        if (ofd >= 0 && ::write(ofd, h, 48) != 48) die("write header");
    }
    const std::string symPath = out + ".sym";
    int sfd = tapeBands.empty() ? ::open(symPath.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0666) : -1;
    if (tapeBands.empty() && sfd < 0) die("create sym stream");

    // the LCP column: n bytes of adjacent-rank LCP + escapes, in the SXLC format
    // the finish already reads via --lcp-column.
    int lfd = -1;
    if (lcpOn && tapeBands.empty()) {
        lfd = ::open(lcpOut.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0666);
        if (lfd < 0) die("create lcp column");
        std::vector<u8> lh(48, 0);
        const uint32_t magic = 0x434C5853u, ver = 1;
        std::memcpy(lh.data() + 0, &magic, 4);
        std::memcpy(lh.data() + 4, &ver, 4);
        const u64 rows = N, zero = 0, flags = 1;
        std::memcpy(lh.data() + 8, &rows, 8);
        std::memcpy(lh.data() + 16, &rows, 8);
        std::memcpy(lh.data() + 24, &zero, 8);
        std::memcpy(lh.data() + 32, &zero, 8);
        std::memcpy(lh.data() + 40, &flags, 8);
        if (::write(lfd, lh.data(), 48) != 48) die("write lcp header");
        if (::ftruncate(lfd, off_t(48 + N)) != 0) die("size lcp column");
    }
    std::vector<std::pair<u64,u64>> gEsc;
    std::mutex escMu;
    // THE BAND-STREAM RECEIPT: how much LCP slice this run produced and the
    // largest one it ever held (the residency the 2n law is checked against).
    u64 lcpSlices = 0, lcpSliceBytes = 0, lcpRows = 0, lcpEscapes = 0, lcpMaxSliceBytes = 0;
    std::vector<u64> bandFirstPos, bandLastPos;
    std::vector<u8> cat(1u << 22), symcat(1u << 22);
    u64 rows_done = 0, ties_total = 0, emitted = 0, wave_rows = 0;
    u64 prev_wave_last = ~0ull;   // last row position emitted by the previous wave
    const double t1 = now_sec();

    for (u64 w = 0; w < waves; ++w) {
        if (!tapeBands.empty() && ::access((tapeBands + "/../stop.requested").c_str(), F_OK) == 0) {
            marker(tapeBands + "/producer.interrupted");
            ::_exit(75);
        }
        // ================= THE INTERLEAVE =================
        // A LOCAL wave needs its position list on disc, so the scatter pass must run
        // before its descent - and ONLY before it. Sowing the window here, at the
        // wave that needs it, is what bounds the peak to ONE window: the previous
        // window's files were unlinked at the end of its last wave (below), so the
        // live position bytes are this window's and no others'. Waves are in key
        // order and a window is a consecutive run of local waves, so this changes
        // NOTHING about the emitted order: the wave loop, globalBand, prev_wave_last
        // and the producer-state publications all advance exactly as before.
        if (wl[w].strat == SS_STRAT_LOCAL && !wl[w].sliced && w >= posWindowEnd) {
            posWindowEnd = posOpenWindow(size_t(w));
            posWindowOpen = true;
        }

        const double tw = now_sec();
        const Wave& W = wl[w];
        const u8* Wpre = W.preLen ? preArena.data() + W.preOff : nullptr;
        // THE WAVE PREDICATE, on bytes the caller already holds (`q`). One
        // definition, three callers: the sample census (prefix cache), the global
        // sweep (its own window) and the tail loop (the text). A wave is a prefix
        // class, plus - for a point mass - its position slice.
        auto wave_match_q = [&](const u8* q, u64 p) -> bool {
            for (u64 i = 0; i + 1 < W.depth; ++i) if (q[i] != Wpre[i]) return false;
            const unsigned cE = q[W.depth - 1];
            if (cE < W.bLo || cE >= W.bHi) return false;
            return !W.sliced || (p >= W.posLo && p < W.posHi);
        };
        // The finite tails (KEY_N..N, including the virtual END at FILE_N) need the
        // END symbol past the text's end: T + p would read past the mapping.
        auto wave_match = [&](u64 p) -> bool {
            // The plan and sweep use remapped symbols, including finite tails.
            // Mixing raw bytes with padded symbols can admit one tail twice.
            const u64 avail = p < FILE_N ? FILE_N - p : 0;
            auto symbol = [&](u64 i) -> unsigned {
                return i < avail ? (REMAP ? REMAP[T[p + i]] : T[p + i])
                                 : SENTINEL_SYMBOL;
            };
            for (u64 i = 0; i + 1 < W.depth; ++i)
                if (symbol(i) != Wpre[i]) return false;
            const unsigned c = symbol(W.depth - 1);
            return c >= W.bLo && c < W.bHi &&
                   (!W.sliced || (p >= W.posLo && p < W.posHi));
        };
        // ---- THE BAND PLAN FOR THIS WAVE, ALREADY COMPUTED -----------------
        // The window's sweep had to have it BEFORE it routed a single row (see
        // planWave), so this is a LOOKUP, not a computation: the census, the
        // fences and the leaf receipts were priced once, when the sweep was sown.
        WavePlan& WP = planWave(size_t(w));
        const std::vector<TapeLeaf>& plan = WP.plan;
        std::vector<TapeFence>& bounds = WP.bounds;
        std::vector<FencePfx>& fences = WP.fences;
        const u64 nbands = WP.nbands;
        const u64 maxFenceDepth = WP.maxFenceDepth;
        auto route_q = [&](const u8* q, u64 p, u64 avail) -> u64 {
            const u64 b = route_fences(q, p, avail, fences);
            return b < nbands ? b : nbands - 1;
        };
        auto route = [&](u64 p) -> u64 {
            return std::upper_bound(bounds.begin(),bounds.end(),p,
                [](u64 pos,const TapeFence& f){const int c=prefix_cmp(pos,f.pos,f.depth); return c<0 || (c==0 && f.after);})-bounds.begin();
        };

        // ---- scatter this wave only ----
        const u64 nparts = std::max<u64>(1, threads);
        // ONE OPEN PART FILE PER SCAN THREAD, NOT ONE PER (BAND, PART).
        // The scan is sequential in key order, so a thread appends to a few bands
        // in a row and the descriptor it no longer needs goes back IMMEDIATELY: no
        // descriptor is held for a band this thread has left. The 100 GB run held
        // nbands x nparts of them (4 x K bands x --threads parts, K = the thread
        // count) and died with std::system_error (rc=134). `made` records the parts
        // that already exist so the O_TRUNC happens exactly once per part.
        std::vector<std::vector<u8>> made(nparts, std::vector<u8>(nbands, 0));
        std::vector<int> curFd(nparts, -1);
        std::vector<u64> curBand(nparts, ~0ull);
        u64 bufsz = 1u << 20;
        // THE STAGING IS PRICED (budget.stage), so the scatter may not outgrow the
        // number the planner paid for: the cap is the model's, not a constant.
        while (nbands * nparts * bufsz > budget.stage && bufsz > (1u << 12)) bufsz >>= 1;
        std::vector<std::vector<std::vector<u8>>> bufs(nparts, std::vector<std::vector<u8>>(nbands));
        for (u64 t = 0; t < nparts; ++t)
            for (u64 b = 0; b < nbands; ++b) bufs[t][b].reserve(bufsz);
        auto flush_buf = [&](u64 t, u64 b) {
            auto& v = bufs[t][b];
            if (v.empty()) return;
            if (curFd[t] < 0 || curBand[t] != b) {
                if (curFd[t] >= 0) { if (::close(curFd[t])) die("close band part"); curFd[t] = -1; }
                char name[512];
                std::snprintf(name, sizeof name, "%s/w%" PRIu64 ".b%05" PRIu64 ".p%05" PRIu64,
                              scratch.c_str(), w, b, t);
                const int f = ::open(name, O_WRONLY | O_CREAT | (made[t][b] ? O_APPEND : O_TRUNC), 0666);
                if (f < 0) die(std::string("create band part ") + name);
                curFd[t] = f;
                curBand[t] = b;
                made[t][b] = 1;
                noteFdPeak();
            }
            size_t off = 0;
            while (off < v.size()) {
                ssize_t wr = ::write(curFd[t], v.data() + off, v.size() - off);
                if (wr <= 0) die("write band part");
                off += size_t(wr);
            }
            v.clear();
        };
        // THE SCAN USES pread INTO A REUSABLE BUFFER, not a faulting mmap walk.
        // Measured: the mmap scan cost ~19 ns per position per wave (a page fault
        // every 4 KB and a TLB walk), against 6.89 GB/s for buffered sequential
        // reads. The mmap stays for the RANDOM tie comparisons in suf_cmp, where
        // it is the right tool.
        // THE LOOK-AHEAD IS THE WAVE'S OWN DEPTH, not a constant: the predicate
        // compares up to W.depth bytes and a fence up to maxFenceDepth, so the
        // window must carry that many bytes past the position. There is no
        // SS_WAVE_DEPTH_MAX any more - the width is data.
        const u64 look = std::max<u64>(std::max<u64>(24, W.preLen + g_wave_run_cap + 1),
                                      std::max<u64>(W.depth, maxFenceDepth));
        auto worker = [&](u64 t) {
            const u64 lo = N * t / nparts, hi = N * (t + 1) / nparts;
            const u64 CH = 4u << 20;
            std::vector<u8> buf(CH + look + 64);
            for (u64 base = lo; base < hi;) {
                const u64 chunk = std::min<u64>(CH, hi - base);
                // one byte of run-up (the symbol byte at p-1) plus the look-ahead
                const u64 from = (base ? base - 1 : base);
                // Read real bytes only. Tail positions are handled separately
                // and cannot inspect the unfilled part of this buffer.
                const u64 want = std::min<u64>(chunk + 1 + look + 1, FILE_N > from ? FILE_N - from : 0);
                size_t got = 0;
                while (got < want) {
                    ssize_t r = ::pread(fd, buf.data() + got, want - got, off_t(from + got));
                    if (r <= 0) die("pread scan");
                    got += size_t(r);
                }
                // REMAP THE CHUNK ONCE, in place, instead of 24 lookups per row.
                // Per-row key building with byte-by-byte REMAP[] was the real cost:
                // ~400 ns/row for the included rows (~43M per wave at 1 GB), which
                // dominated the whole scan. One sequential pass over the chunk
                // makes every complete key a plain big-endian load.
                if (REMAP)
                    for (u64 i = 0; i < got; ++i) buf[i] = REMAP[buf[i]];
                const u64 off = base - from;   // index in buf of position `base`
                for (u64 j = 0; j < chunk; ++j) {
                    const u64 p = base + j;
                    if (p >= KEY_N) continue; // finite tails never receive a key
                    const u64 bj = off + j;
                    // THE WAVE PREDICATE, on the already-remapped window (one
                    // definition, shared with the census and the tail loop).
                    if (!wave_match_q(buf.data() + bj, p)) continue;
                    // ---- THE RECORD: (position|symbol, key[K]) ----
                    // The carried BWT symbol. Position 0's predecessor is the
                    // appended end-of-text byte: symbol 0, exactly as the
                    // successor rule says (no marker, no rewrite downstream).
                    const u8 sy = p == 0 ? SENTINEL_SYMBOL : buf[bj - 1];
                    const u64 pk = pack_sym(p, sy);
                    // ROUTE FROM THE WINDOW, against the fences' stored prefixes:
                    // no corpus access, and the SAME fence bytes the window sweep
                    // compares. Full depth: the fence may be 192 bytes deep.
                    const u64 b = route_q(buf.data() + bj, p,
                                          std::min<u64>(FILE_N - p, got - bj));
                    auto& v = bufs[t][b];
                    const size_t at = v.size();
                    v.resize(at + size_t(row_bytes));
                    std::memcpy(v.data() + at, &pk, 8);
                    std::memcpy(v.data() + at + 8, buf.data() + bj + W.preLen,
                                size_t(g_wave_key_bytes));
                    {
                        const u64 availp = FILE_N - p;
                        u32 runL = 0; u16 runT = 0;
                        wavekey_run_digit(buf.data() + bj + W.preLen,
                                          availp - std::min<u64>(availp, W.preLen),
                                          g_wave_run_cap, runL, runT);
                        std::memcpy(v.data() + at + 8 + size_t(g_wave_key_bytes), &runL, 4);
                        std::memcpy(v.data() + at + 12 + size_t(g_wave_key_bytes), &runT, 2);
                    }
                    if (v.size() >= bufsz) flush_buf(t, b);
                }
                base += chunk;
            }
            for (u64 b = 0; b < nbands; ++b) flush_buf(t, b);
            if (curFd[t] >= 0) { if (::close(curFd[t])) die("close band part"); curFd[t] = -1; }
            noteFdPeak();
        };
        // ---- THE TWO ARMS (spec §3). They route the same bytes against the same
        // fence prefixes into the same band part files, so the band stream is
        // byte-identical whichever one ran (G6): the strategy is a cost decision,
        // never a semantic one.
        //
        // WHAT CHANGED IN THIS LANE: the LOCAL arm no longer READS anything here.
        // The window's sweep has already routed this wave's rows into its band
        // parts AND captured each row's K key bytes out of the same read buffer.
        // The descent's job is done before it starts - which is exactly the point:
        // a band's rows are spread over the whole corpus, so a per-band read of
        // them is a corpus read per band (MEASURED: rchar/row 38 -> 184.7).
        bool usedLocal = false;
        classLocalBytes = 0;
        classGlobalBytes = 0;
        if (W.strat == SS_STRAT_LOCAL && !W.sliced) {
            // The wave's rows must have been sown by the window's sweep. Their
            // absence is not a fallback: it is a bug, and it names itself.
            if (!posWindowOpen || w < posWinWa || w >= posWindowEnd)
                die("subdiv: local wave " + std::to_string(w) +
                    " was not covered by the window sweep (window=[" +
                    std::to_string(posWinWa) + "," + std::to_string(posWindowEnd) +
                    ") open=" + std::to_string(int(posWindowOpen)) +
                    ") - the descent cannot sort rows nobody extracted");
            usedLocal = true;
            const u64 exactRows = wExactRows[size_t(w)];
            const u64 exactPages = wExactPages[size_t(w)];
            const double exactCov = double(exactPages) * double(stride) / double(FILE_N);
            const double exactPageFrac = double(exactPages) * double(SS_SURVEY_PAGE) /
                                         double(FILE_N);
            std::fprintf(stderr,
                "SS_SUBDIV_EXACT wave=%" PRIu64 " class=%s depth=%" PRIu64
                " rows_exact=%" PRIu64 " rows_est=%" PRIu64 " rows_err=%.4f"
                " pages_exact=%" PRIu64 " coverage_exact=%.6f coverage_est=%.6f"
                " page_fraction_exact=%.4f page_fraction_est=%.4f"
                " bytes_read=0 rule=exact_from_the_class_full_position_list;"
                "the_sweep_counted_it_and_the_descent_read_nothing\n",
                w, prefix_label(W.preLen ? preArena.data() + W.preOff : nullptr, W.preLen).c_str(),
                W.depth, exactRows, W.rowsEst,
                W.rowsEst ? double(exactRows) / double(W.rowsEst) - 1.0 : 0.0,
                exactPages, exactCov, W.cov, exactPageFrac, W.pageFrac);
        }
        if (!usedLocal) {
            pool->run([&](unsigned t) { worker(t); });
            classGlobalBytes = FILE_N;
            ++globalPasses;
        }
        const double tScan = now_sec() - tw;
        if (!usedLocal && posWindowOpen && w < posWindowEnd) ++posFallbackSweeps;
        if (usedLocal) { ++localClasses; localBytes += classLocalBytes; }
        else { ++globalClasses; globalBytes += classGlobalBytes; }
        std::fprintf(stderr,
            "SS_SUBDIV_STRATEGY class=%s wave=%" PRIu64 " depth=%" PRIu64 " rows=%" PRIu64
            " coverage=%.6f page_fraction=%.4f strategy=%s bytes_read=%" PRIu64 " passes=%d bands=%" PRIu64
            " rule=both_arms_route_the_same_bytes_against_the_same_fences\n",
            prefix_label(W.preLen ? preArena.data() + W.preOff : nullptr, W.preLen).c_str(),
            w, W.depth, W.rowsEst, W.cov, W.pageFrac, usedLocal ? "local" : "global",
            usedLocal ? classLocalBytes : classGlobalBytes, usedLocal ? 0 : 1, nbands);

        std::vector<std::vector<Row>> tailBands(nbands);
        for (u64 p = KEY_N; p < N; ++p) {
            if (!wave_match(p)) continue;   // the finite tails use the same predicate
            const u64 b=route(p);
            Row r{};
            r.pos = pack_sym(p, p == 0 ? SENTINEL_SYMBOL : u8(sym_at(p - 1)));
            tailBands[b].push_back(r);
        }
        for (auto& tail : tailBands)
            std::sort(tail.begin(), tail.end(), [](const Row& a, const Row& b) {
                return suf_cmp_from(unpack_pos(a.pos), unpack_pos(b.pos), 0) < 0;
            });

        // band row counts are known BEFORE sorting (file sizes / row bytes), so
        // every band's offset in the global streams is computable up front and
        // each band can write DIRECTLY there. No append copy, no serial tail.
        std::vector<u64> band_rows(nbands, 0), band_off(nbands, 0);
        for (u64 b = 0; b < nbands; ++b) {
            for (u64 t = 0; t < nparts; ++t) {
                char name[512];
                std::snprintf(name, sizeof name, "%s/w%" PRIu64 ".b%05" PRIu64 ".p%05" PRIu64,
                              scratch.c_str(), w, b, t);
                struct stat bs{};
                if (::stat(name, &bs) == 0) band_rows[b] += u64(bs.st_size) / row_bytes;
            }
        }
        {
            for (u64 b = 0; b < nbands; ++b) band_rows[b] += tailBands[b].size();
            for (u64 b=0;b<nbands;++b) {
                const bool ok=band_rows[b]<=rows_per_band+rows_per_band/10;
                std::fprintf(stderr,"TAPE_ROW_BOUND wave=%llu band=%llu rows=%llu target=%llu ok=%d\n",
                    (unsigned long long)w,(unsigned long long)b,(unsigned long long)band_rows[b],
                    (unsigned long long)rows_per_band,int(ok));
                // A rows_per_band TARGET is not an invariant: when many rows share the same
                // 24-byte key prefix there is no finer boundary to cut at, so a completed band
                // can legitimately exceed it. Only a band that cannot be sorted inside the
                // arena is fatal.
                if (!ok) std::fprintf(stderr,
                    "TAPE_ROW_OVER_TARGET band=%llu rows=%llu target=%llu ratio=%.3f\n",
                    (unsigned long long)b,(unsigned long long)band_rows[b],
                    (unsigned long long)rows_per_band,
                    rows_per_band? double(band_rows[b])/double(rows_per_band):0.0);
                if (band_rows[b] * (u64)sort_row_bytes > budget_bytes - budget_bytes/10)
                    die("TAPE_ROW_OVER_MEMORY: a completed band cannot be sorted inside the arena");
            }
            u64 acc = emitted;
            for (u64 b = 0; b < nbands; ++b) { band_off[b] = acc; acc += band_rows[b]; }
            wave_rows = acc - emitted;
        }
        // ---- sort this wave's bands (parallel), writing at their own offsets ----
        std::atomic<u64> next_band{0};
        std::atomic<u64> ties_w{0};
        // Published AFTER a band is sorted: 0 = not published, 1 = empty band,
        // else last-row position + 2. This is what a band needs to compute its own
        // seam without a post-wave patch racing the consumer.
        std::unique_ptr<std::atomic<u64>[]> bandPub;
        if (lcpOn) {
            bandPub.reset(new std::atomic<u64>[nbands]);
            for (u64 b = 0; b < nbands; ++b) bandPub[b].store(0, std::memory_order_relaxed);
        }
        const u64 prevWaveLastLocal = prev_wave_last;
        std::vector<double> tRead(nbands, 0.0), tSort(nbands, 0.0), tWrite(nbands, 0.0);
        bandFirstPos.assign(nbands, 0);
        bandLastPos.assign(nbands, 0);
        // CLAIM ORDER == ADMISSION ORDER. A band computes its seam against EARLIER
        // bands, so a worker that holds arena must never wait on a band that is
        // still waiting for arena: admission therefore follows the claim, and the
        // live set is always a PREFIX of the claimed bands, which is what makes the
        // gate deadlock-free (the head of the prefix always finishes).
        std::mutex claim_mu;
        auto band_worker = [&]() {
            // THE BAND'S ROWS: P = packed (position|symbol), Kb = the K key bytes
            // the sweep captured for each of them (de-interleaved from the record).
            std::vector<u64> P;
            std::vector<u8> Kb;
            std::vector<u32> Lp;    // the run-length digit: L (capped) per row
            std::vector<u16> Tp;    // and its terminator (0 = END, 257 = cap hit)
            std::vector<u64> ob;
            std::vector<u8> sb;
            std::vector<u8> bandLcp;
            std::vector<std::pair<u64, u64>> bandEsc;
            for (;;) {
                u64 b = 0;
                {
                    // Only the next claim waits for disk credit. Future claims
                    // must not time out before their prerequisite is produced,
                    // or reserve arena while blocked behind downstream work.
                    std::lock_guard<std::mutex> lk(claim_mu);
                    b = next_band.fetch_add(1);
                    if (b >= nbands) return;
                    const u64 nextTapeBand = globalBand + b;
                    producerState(nextTapeBand, "credit");
                    if (!tapeBands.empty() && !lcpOn) {
                        reserveBand(nextTapeBand);
                    } else if (!tapeBands.empty() && nextTapeBand >= pendingBands) {
                        waitBandConsumed(nextTapeBand - pendingBands);
                        if (lcpOn) waitSliceCredit(nextTapeBand);
                    }
                    gate.admit(band_rows[b]);
                }
                const u64 admitted = band_rows[b];
                const u64 tapeBand = globalBand + b;
                producerState(tapeBand, "read");
                // ---- THE BAND BODY: EVERYTHING THAT ALLOCATES, AND THE SHRINK ----
                // A std::bad_alloc inside a worker is std::terminate (rc=134, the
                // exact 100 GB signature: "terminate called recursively"), so the
                // allocation path is inside a try and the answer is a SMALLER unit,
                // not a dead process. The leaf needs its own arena (2 row planes +
                // the LCP plane + the priced key plane); a failure halves
                // rows_per_band for every LATER WINDOW, journaled.
                bool have_rows = false;
                for (unsigned attempt = 0; !have_rows; ++attempt) {
                    try {
                        P.clear(); Kb.clear(); Lp.clear(); Tp.clear();
                        std::vector<u8> raw;
                        const double br0 = now_sec();
                        for (u64 t = 0; t < nparts; ++t) {
                            char name[512];
                            std::snprintf(name, sizeof name, "%s/w%" PRIu64 ".b%05" PRIu64 ".p%05" PRIu64,
                                          scratch.c_str(), w, b, t);
                            int f = ::open(name, O_RDONLY);
                            if (f < 0) continue;
                            struct stat fs{};
                            ::fstat(f, &fs);
                            const u64 bytes = (u64)fs.st_size;
                            if (bytes % row_bytes) die("band part is not a whole number of records");
                            if (bytes) {
                                raw.resize(size_t(bytes));
                                size_t off = 0;
                                while (off < bytes) {
                                    ssize_t r = ::read(f, raw.data() + off, bytes - off);
                                    if (r <= 0) die("read band part");
                                    off += size_t(r);
                                }
                                // DE-INTERLEAVE the record into the two planes the
                                // radix scatters: (position|symbol) and key[K].
                                const size_t add = size_t(bytes / row_bytes);
                                const size_t at = P.size();
                                P.resize(at + add);
                                Kb.resize(P.size() * size_t(g_wave_key_bytes));
                                Lp.resize(P.size());
                                Tp.resize(P.size());
                                for (size_t i = 0; i < add; ++i) {
                                    const u8* src = raw.data() + i * size_t(row_bytes);
                                    std::memcpy(&P[at + i], src, 8);
                                    std::memcpy(&Kb[(at + i) * size_t(g_wave_key_bytes)], src + 8,
                                                size_t(g_wave_key_bytes));
                                    std::memcpy(&Lp[at + i], src + 8 + size_t(g_wave_key_bytes), 4);
                                    std::memcpy(&Tp[at + i], src + 12 + size_t(g_wave_key_bytes), 2);
                                }
                            }
                            ::close(f);
                        }
                        tRead[b] = now_sec() - br0;
                        // every part descriptor of this band is closed by now: the
                        // band's files are consumed, so nothing is held for it.
                        noteFdPeak();
                        const double bs0 = now_sec();
                        producerState(tapeBand, "sort");
                        bandLcp.clear();
                        bandEsc.clear();
                        const u64 n = P.size();
                        std::vector<u64> lcpv;
                        if (plan[b].analytic) {
                            for (const u64 pk : P)
                                if (unpack_pos(pk) < trailing) die("analytic candidate not proved from corpus");
                            std::reverse(P.begin(), P.end());
                            std::reverse(Lp.begin(), Lp.end());
                            std::reverse(Tp.begin(), Tp.end());
                            lcpv.assign(size_t(n), 0);
                            for (size_t i = 1; i < n; ++i)
                                lcpv[i] = FILE_N - unpack_pos(P[i - 1]);
                            std::fprintf(stderr, "TAPE_LEAF band=%llu order=analytic rows=%llu\n",
                                (unsigned long long)tapeBand, (unsigned long long)n);
                        } else if (n >= 2) {
                            // ---- THE LEAF: in-memory MSD radix over the keys the
                            // sweep captured. It touches the corpus ONLY for the
                            // rows its captured window could not separate.
                            WaveKeyStats st;
                            const double rs0 = now_sec();
                            wavekey_sort_band(fd, P, Kb, Lp, Tp, W.preLen, tapeBand, lcpv, st);
                            const double rs1 = now_sec();
                            WAVE_KEY.add(st);
                            std::fprintf(stderr,
                                "WAVE_KEY band=%" PRIu64 " rows=%" PRIu64 " key_bytes=%" PRIu64
                                " rounds=%" PRIu64 " tie_rows=%" PRIu64 " extra_passes=%" PRIu64
                                " bytes_read=%" PRIu64 " syscalls=%" PRIu64
                                " fallback_rows=%" PRIu64 " no_shrink=%" PRIu64
                                " sort_s=%.4f radix_s=%.4f ext_s=%.4f fb_s=%.4f\n",
                                tapeBand, st.rows, st.key_bytes, st.rounds, st.tie_rows,
                                st.extra_passes, st.bytes_read, st.syscalls, st.fallback_rows,
                                st.no_shrink, rs1 - rs0, st.t_radix, st.t_extract, st.t_fallback);
                        } else {
                            lcpv.assign(size_t(n), 0);
                        }
                        // Insert the <=24 separately sorted finite suffixes. Only this
                        // cold path uses a full comparison against keyed rows.
                        if (!tailBands[b].empty()) {
                            for (const Row& tail : tailBands[b]) {
                                const u64 tp = unpack_pos(tail.pos);
                                const size_t i = size_t(std::lower_bound(
                                    P.begin(), P.end(), tp, [](u64 a, u64 t) {
                                        return suf_cmp_from(unpack_pos(a), t, 0) < 0;
                                    }) - P.begin());
                                P.insert(P.begin() + ptrdiff_t(i), tail.pos);
                                Lp.insert(Lp.begin() + ptrdiff_t(i), 0);
                                Tp.insert(Tp.begin() + ptrdiff_t(i), 0);
                                Kb.insert(Kb.begin() + ptrdiff_t(i) * ptrdiff_t(g_wave_key_bytes),
                                          g_wave_key_bytes, 0);
                                lcpv.insert(lcpv.begin() + ptrdiff_t(i), 0);
                                u64 lcp = 0;
                                if (i) suf_cmp_lcp(unpack_pos(P[i - 1]), tp, 0, lcp);
                                lcpv[i] = lcp;
                                if (i + 1 < P.size()) {
                                    suf_cmp_lcp(tp, unpack_pos(P[i + 1]), 0, lcp);
                                    lcpv[i + 1] = lcp;
                                }
                                if (i == 0) lcpv[0] = 0;
                            }
                        }
                        // ---- THE COLUMN: the LCP plane becomes the band's slice ----
                        bandLcp.assign(P.size(), 0);
                        bandEsc.clear();
                        for (size_t i = 1; i < lcpv.size(); ++i) {
                            const u64 val = lcpv[i];
                            if (val >= 255) { bandEsc.emplace_back(band_off[b] + i, val); bandLcp[i] = 255; }
                            else bandLcp[i] = uint8_t(val);
                        }
                        // ---- THE COLUMN'S ORACLE (XSA_WAVEKEY_LCP_SAMPLE=N) ----
                        // Every Nth adjacent pair's LCP is re-derived from the corpus.
                        // Cheap enough to ride along a real run, and it names the row,
                        // the depth, the run digits and both byte windows when it
                        // disagrees - which is the only way a 1-in-1e8 column defect is
                        // findable at all.
                        if (const char* e = ::getenv("XSA_WAVEKEY_LCP_SAMPLE")) {
                            const u64 stride = std::max<u64>(1, std::strtoull(e, nullptr, 10));
                            for (size_t i = 1; i < lcpv.size(); i += size_t(stride)) {
                                u64 truth = 0;
                                suf_cmp_lcp(unpack_pos(P[i - 1]), unpack_pos(P[i]), 0, truth);
                                if (lcpv[i] != truth) {
                                    const u64 pa = unpack_pos(P[i - 1]), pb = unpack_pos(P[i]);
                                    std::fprintf(stderr,
                                        "WAVEKEY_LCP_SAMPLE_FAIL band=%" PRIu64 " row=%zu"
                                        " kbase=%" PRIu64 " got=%" PRIu64 " want=%" PRIu64
                                        " prev_pos=%" PRIu64 " pos=%" PRIu64
                                        " La=%u Ta=%u Lb=%u Tb=%u\n",
                                        tapeBand, i, W.preLen, lcpv[i], truth, pa, pb,
                                        unsigned(Lp[i - 1]), unsigned(Tp[i - 1]),
                                        unsigned(Lp[i]), unsigned(Tp[i]));
                                    die("WAVEKEY_LCP_SAMPLE_FAIL: the column disagrees with a direct walk");
                                }
                            }
                        }
                        if (lcpOn) {
                            // ---- THE SEAM --------------------------------------------------
                            // Byte 0 of a band is the LCP with the PREVIOUS row in rank
                            // order, i.e. the last row of the previous non-empty band - a
                            // pair that belongs to neither band's own merge. It is computed
                            // HERE, before the slice is published, because a post-wave patch
                            // would race the consumer that already holds the band.
                            //
                            // The wait is on an EARLIER band (claimed earlier by the ordered
                            // work queue), so the dependency graph is acyclic: with W workers
                            // band b only ever waits for bands < b, and every band's worker
                            // finishes without waiting on a band >= b.
                            if (!P.empty()) {
                                const u64 firstPos = unpack_pos(P.front());
                                u64 prevLast = ~0ull;
                                for (u64 j = b; j-- > 0;) {
                                    u64 v = 0;
                                    for (;;) {
                                        v = bandPub[j].load(std::memory_order_acquire);
                                        if (v) break;
                                        ::usleep(50);
                                    }
                                    if (v > 1) { prevLast = v - 2; break; }
                                }
                                if (prevLast == ~0ull) prevLast = prevWaveLastLocal;
                                if (prevLast != ~0ull) {
                                    u64 cross = 0;
                                    suf_cmp_lcp(prevLast, firstPos, 0, cross);
                                    // the band's own block-start value is replaced, never
                                    // duplicated: the escape list must stay rank-strict.
                                    for (size_t e = bandEsc.size(); e-- > 0;)
                                        if (bandEsc[e].first == band_off[b]) bandEsc.erase(bandEsc.begin() + e);
                                    bandLcp[0] = u8(std::min<u64>(cross, 255));
                                    if (cross >= 255) bandEsc.emplace_back(band_off[b], cross);
                                }
                            }
                            std::sort(bandEsc.begin(), bandEsc.end());
                        }
                        // THE WRITE STAGING IS ALLOCATED HERE, BEFORE ANYTHING IS
                        // PUBLISHED: the publish path below is then allocation-free, so
                        // a refusal can never leave a half-published band on disc.
                        ob.resize(P.size());
                        sb.resize(P.size());
                        tSort[b] += now_sec() - bs0;
                        have_rows = true;
                    } catch (const std::bad_alloc&) {
                        // keep the work unit for the NEXT wave smaller, and redo THIS
                        // band on the low-memory arm (arm 1 needs no second row array)
                        bswap_release(P); bswap_release(Kb); bswap_release(ob); bswap_release(sb);
                        bswap_release(bandLcp); bswap_release(bandEsc);
                        {
                            std::lock_guard<std::mutex> lk(shrink_mu);
                            const u64 was = rows_per_band;
                            rows_per_band = std::max<u64>(floor_rows, was / 2);
                            prefer_inplace.store(true);
                            std::fprintf(stderr,
                                "SS_TAPE_SHRINK why=band-alloc-failed band=%" PRIu64 " rows=%" PRIu64
                                " attempt=%u rows_per_band=%" PRIu64 " -> %" PRIu64
                                " bytes_per_row=%" PRIu64 " (this band retries on the in-place arm; "
                                "every LATER wave is planned at the smaller unit)\n",
                                b, band_rows[b], attempt, was, rows_per_band, budget.bytes_per_row);
                            if (rows_per_band <= floor_rows && attempt >= 1) {
                                std::fprintf(stderr, "SS_TAPE_CONFIG rows_per_band at the floor=%" PRIu64 "\n",
                                             floor_rows);
                                die("TAPE_BAND_ALLOC_FAILED band=" + std::to_string(b) +
                                    " rows=" + std::to_string(band_rows[b]) +
                                    ": the band could not be allocated even on the in-place arm " +
                                    "(32 B/row) after shrinking per_band_rows to the " +
                                    std::to_string(floor_rows) + " floor. This is a "
                                    "CONFIGURATION error: raise --memory-gb or shard the corpus");
                            }
                        }
                    }
                }
                const double bs0 = now_sec();
                        producerState(tapeBand, "sort");
                if (lcpOn) {
                    if (tapeBands.empty()) {
                        // the one-file arm: the band's LCP stream lands at its own
                        // offset (rank order is band order).
                        const u64 at = 48 + band_off[b];
                        size_t off = 0;
                        while (off < bandLcp.size()) {
                            ssize_t wr = ::pwrite(lfd, bandLcp.data() + off, bandLcp.size() - off,
                                                  off_t(at + off));
                            if (wr <= 0) die("pwrite lcp");
                            off += size_t(wr);
                        }
                        if (!bandEsc.empty()) {
                            std::lock_guard<std::mutex> lk(escMu);
                            for (auto& e : bandEsc) gEsc.push_back(e);
                        }
                    } else {
                        // ---- THE SLICE -------------------------------------------------
                        // band_<i>.lcp: 48-byte header {rows, escapes, max_lcp,
                        // rank_base, flags} + rows bytes + escapes*16. Published by
                        // rename, then .lcp.done, and it is consumed (deleted) by the
                        // fold that reads it -> .lcp.consumed, which is this
                        // producer's flow control for the NEXT K bands.
                        u64 maxL = 0;
                        for (u64 i = 0; i < bandLcp.size(); ++i) maxL = std::max<u64>(maxL, bandLcp[i]);
                        for (const auto& e : bandEsc) maxL = std::max(maxL, e.second);
                        const std::string tmp = bandPath(tapeBand, ".lcp.tmp");
                        const std::string dst = bandPath(tapeBand, ".lcp");
                        int lf = ::open(tmp.c_str(), O_WRONLY | O_CREAT | O_EXCL, 0666);
                        if (lf < 0) die("create lcp slice " + tmp);
                        u8 h[48];
                        std::memset(h, 0, sizeof h);
                        const uint32_t magic = 0x534C5853u, ver = 1;   // 'SXLS', v1
                        std::memcpy(h + 0, &magic, 4);
                        std::memcpy(h + 4, &ver, 4);
                        const u64 rowsN = bandLcp.size(), escN = bandEsc.size(), flags = 1;
                        std::memcpy(h + 8, &rowsN, 8);
                        std::memcpy(h + 16, &escN, 8);
                        std::memcpy(h + 24, &maxL, 8);
                        std::memcpy(h + 32, &band_off[b], 8);
                        std::memcpy(h + 40, &flags, 8);
                        auto wf = [&](const void* p, size_t n2) {
                            const char* c = (const char*)p;
                            size_t gone = 0;
                            while (gone < n2) {
                                ssize_t wr = ::write(lf, c + gone, n2 - gone);
                                if (wr <= 0) die("write lcp slice");
                                gone += size_t(wr);
                            }
                        };
                        wf(h, 48);
                        if (!bandLcp.empty()) wf(bandLcp.data(), bandLcp.size());
                        for (const auto& e : bandEsc) {
                            const u64 pair[2] = {e.first, e.second};
                            wf(pair, 16);
                        }
                        if (::close(lf)) die("close lcp slice");
                        if (::rename(tmp.c_str(), dst.c_str()) != 0) die("publish lcp slice");
                        marker(dst + ".done");
                        const u64 sliceBytes = bandLcp.size() + bandEsc.size() * 16;
                        {
                            std::lock_guard<std::mutex> lk(escMu);
                            lcpSlices += 1;
                            lcpSliceBytes += sliceBytes;
                            lcpRows += bandLcp.size();
                            lcpEscapes += bandEsc.size();
                            if (sliceBytes > lcpMaxSliceBytes) lcpMaxSliceBytes = sliceBytes;
                        }
                        {
                            // live = published - retired; the peak is sampled at every
                            // credit wait (see retireUpTo). Exact bytes, not a ratio.
                            std::lock_guard<std::mutex> lk(lcpLiveMu);
                            ++lcpPublished;
                            lcpLive.push_back(sliceBytes);
                            lcpLiveBytes += sliceBytes;
                            lcpPeakLiveBytes = std::max(lcpPeakLiveBytes, lcpLiveBytes);
                            lcpPeakLiveSlices = std::max<u64>(lcpPeakLiveSlices, u64(lcpLive.size()));
                        }
                    }
                    bandFirstPos[b] = P.empty() ? ~0ull : unpack_pos(P.front());
                    bandLastPos[b] = P.empty() ? ~0ull : unpack_pos(P.back());
                }
                // PUBLISH the band's last row for the next band's seam. 1 = empty
                // band, else lastPos + 2 (0 stays "not published").
                if (lcpOn) bandPub[b].store(P.empty() ? 1ull : (unpack_pos(P.back()) + 2),
                                            std::memory_order_release);
                tSort[b] += now_sec() - bs0;
                const double bw0 = now_sec();
                producerState(tapeBand, "publish");
                // A "tie" here is a pair the CAPTURED WINDOW could not separate:
                // the number that matters for the next lane (WAVE_KEY journals the
                // tie stream the leaf actually had to work for).
                u64 ties = 0;
                const size_t kw = size_t(g_wave_key_bytes);
                for (size_t i = 1; i < P.size(); ++i)
                    if (std::memcmp(&Kb[i * kw], &Kb[(i - 1) * kw], kw) == 0) ++ties;
                ties_w.fetch_add(ties);
                // ordered output: positions to the SA stream, symbols alongside.
                // ob/sb were SIZED inside the band body (before any publish), so this
                // fill only stores: the publish path cannot allocate.
                for (size_t ri = 0; ri < P.size(); ++ri) {
                    const u64 pp = unpack_pos(P[ri]);
                    ob[ri] = pp;
                    sb[ri] = (u8)(P[ri] >> 48);
                    if (ifd >= 0 && pp % isaK == 0) {
                        const u64 rk = band_off[b] + (u64)ri;   // this row's global rank
                        if (::pwrite(ifd, &rk, 8, off_t(32 + (pp / isaK) * 8)) != 8)
                            die("pwrite ISA anchor");
                    }
                }
                if (lcpOn && !tapeBands.empty()) {
                    // The slice credit needs rows per BWT run (lcpWindowNow): count
                    // the symbol changes this band publishes. The boundary symbol
                    // between two bands is not counted, so runs are UNDER-counted
                    // and rows/run over-estimated - the safe direction.
                    u64 runsHere = sb.empty() ? 0 : 1;
                    for (size_t i = 1; i < sb.size(); ++i) runsHere += sb[i] != sb[i - 1];
                    lcpRowsSeen.fetch_add(u64(sb.size()), std::memory_order_relaxed);
                    lcpRunsSeen.fetch_add(runsHere, std::memory_order_relaxed);
                }
                if (sampleFd >= 0) {
                    const u64 lo = std::max(sampleLo, band_off[b]);
                    const u64 hi = std::min(sampleLo + sampleCount, band_off[b] + u64(ob.size()));
                    if (lo < hi && ::pwrite(sampleFd, ob.data() + (lo - band_off[b]), (hi - lo) * 8,
                                           off_t(48 + (lo - sampleLo) * 8)) != ssize_t((hi - lo) * 8))
                        die("write bounded order sample");
                }
                if (!tapeBands.empty()) {
                    // Compact wire: low 48 bits position, next 8 bits carried symbol.
                    for (size_t i = 0; i < ob.size(); ++i) ob[i] |= u64(sb[i]) << 48;
                    int bf = ::open(bandPath(tapeBand, ".sa").c_str(), O_WRONLY | O_CREAT | O_EXCL, 0666);
                    if (bf < 0) die("create tape band");
                    size_t off = 0, bytes = ob.size() * 8;
                    while (off < bytes) {
                        ssize_t wr = ::write(bf, (const char*)ob.data() + off, bytes - off);
                        if (wr <= 0) die("write tape band");
                        off += size_t(wr);
                    }
                    if (::close(bf)) die("close tape band");
                    marker(bandPath(tapeBand, ".done"));
                } else {
                // direct write at this band's offset in the global streams
                    const off_t at = off_t(48 + band_off[b] * 8);
                    size_t off = 0;
                    const size_t bytes = ob.size() * 8;
                    while (off < bytes) {
                        ssize_t wr = ::pwrite(ofd, ((const u8*)ob.data()) + off, bytes - off,
                                             at + off_t(off));
                        if (wr <= 0) die("pwrite band out");
                        off += size_t(wr);
                    }
                    size_t soff = 0;
                    while (soff < sb.size()) {
                        ssize_t wr = ::pwrite(sfd, sb.data() + soff, sb.size() - soff,
                                              off_t(band_off[b] + soff));
                        if (wr <= 0) die("pwrite band sym");
                        soff += size_t(wr);
                    }
                }
                tWrite[b] = now_sec() - bw0;
                std::fprintf(stderr, "SS_BAND band=%llu rows=%zu read_s=%.6f sort_s=%.6f write_s=%.6f\n",
                    (unsigned long long)tapeBand, P.size(), tRead[b], tSort[b], tWrite[b]);
                producerState(tapeBand, "published");
                // The band is on disc and published: only NOW may its scatter parts
                // go (a retry after a failed allocation re-reads them).
                if (!keep_rows) {
                    for (u64 t = 0; t < nparts; ++t) {
                        char name[512];
                        std::snprintf(name, sizeof name, "%s/w%" PRIu64 ".b%05" PRIu64 ".p%05" PRIu64,
                                      scratch.c_str(), w, b, t);
                        ::unlink(name);
                    }
                }
                bswap_release(P);
                bswap_release(Kb);
                bswap_release(bandLcp);
                bswap_release(bandEsc);
                bswap_release(ob);
                bswap_release(sb);
                gate.release(admitted);   // the arena this band held goes back
                (void)bs0;
            }
        };
        if (!tapeBands.empty()) {
            if (w + 1 == waves) {
                int ef = ::open((tapeBands + "/end").c_str(), O_WRONLY | O_CREAT | O_EXCL, 0666);
                if (ef < 0) die("create tape end");
                std::string count = std::to_string(globalBand + nbands) + "\n";
                if (::write(ef, count.data(), count.size()) != (ssize_t)count.size()) die("write tape end");
                ::close(ef);
                marker(tapeBands + "/end.ready");
            }
        }
        if (!tapeBands.empty() && !lcpOn) {
            const u64 rowLimit = reorderRowCapacity;
            for (u64 first = 0; first < nbands;) {
                u64 count = 0, rows = 0;
                while (first + count < nbands && count < pendingBands) {
                    const u64 next = band_rows[first + count];
                    if (next > rowLimit) die("band exceeds bounded reorder row budget; reduce work unit");
                    if (next > rowLimit - rows) break;
                    rows += next; ++count;
                }
                const std::string path = tapeBands + "/window_" + std::to_string(globalBand + first);
                { std::ofstream f(path + ".tmp");
                  f << count << "\n";
                  if (!f.good()) die("write tape window"); }
                if (::rename((path + ".tmp").c_str(), path.c_str())) die("publish tape window");
                std::fprintf(stderr, "SS_REORDER_WINDOW first=%llu bands=%llu rows=%llu row_limit=%llu bytes=%llu ratio=%.6f\n",
                    (unsigned long long)(globalBand + first), (unsigned long long)count,
                    (unsigned long long)rows, (unsigned long long)rowLimit,
                    (unsigned long long)(rows * 8), double(rows) / double(rowLimit));
                first += count;
            }
        }
        pool->run([&](unsigned) { band_worker(); });
        // BAND BOUNDARIES are computed INSIDE the band that owns them (each slice
        // is published complete, so no post-wave patch can race a consumer). The
        // only thing the wave must still carry forward is the LAST row position of
        // its last non-empty band: the next wave's first band seams against it
        // (wave seams were not written at all in an earlier version, and 4 of the
        // 22 seams at 150 MB then had a true LCP of 1).
        if (lcpOn)
            for (u64 b = 0; b < nbands; ++b)
                if (bandLastPos[b] != ~0ull) prev_wave_last = bandLastPos[b];
        if (!tapeBands.empty()) {
            // Drain the SA stream before scattering another wave: no cross-wave disk
            // overlap. The LCP slices are NOT drained here: their consumer folds a
            // 65536-RUN piece band, which can be LARGER than one wave of rows (4 MB:
            // 32 x 7421 = 237,500 rows < one fold band's run span), so a wave-aligned
            // drain is the same chicken-and-egg one level up - measured as a full
            // wait cycle with all three tools asleep. The slice stream is bounded by
            // lcpWindowNow() instead, which is measured in rows and is what LCP_SLICE
            // reports.
            for (u64 b = 0; b < nbands; ++b) waitBandConsumed(globalBand + b);
            globalBand += nbands;
        }
        // ============ THE WINDOW IS FREED HERE, AND THE PEAK IS JOURNALED ============
        // The last wave of the window has been emitted, so its position files have no
        // further reader: unlink them and MEASURE what is left. The per-wave unlink in
        // the local arm already frees each wave's parts as it descends; this sweep is
        // the window's own receipt (and it catches a wave that fell back to the global
        // arm and so never unlinked its parts).
        if (posWindowOpen && w + 1 == posWindowEnd) {
            const auto swept = posUnlinkWindow(size_t(posWinWa), size_t(posWinWb));
            const u64 after = posDirBytes();
            ++posWindowsDrained;
            std::fprintf(stderr,
                "SS_SUBDIV_POSPEAK window=[%" PRIu64 ",%" PRIu64 ") waves_n=%" PRIu64
                " bytes_written=%" PRIu64 " bytes_at_descent=%" PRIu64
                " bytes_after_unlink=%" PRIu64 " peak_total=%" PRIu64 " peak_window=%" PRIu64
                " budget_bytes=%" PRIu64 " freed_now=%" PRIu64 " windows_drained=%" PRIu64
                " rule=one_window_live_the_peak_is_the_budget_not_the_corpus\n",
                posWinWa, posWinWb, posWinWb - posWinWa, posWinWritten, posAtDescent,
                after, posPeakTotal, posPeakWindow, posBudget, swept.first,
                posWindowsDrained);
            if (after != 0)
                die("subdiv position window did not drain: window_after_unlink_bytes=" +
                    std::to_string(after) + " dir=" + posDir +
                    " (position files survived their window; the peak would grow with the corpus)");
            if (posAtDescent > posBudget)
                pos_budget_die("at drain", posAtDescent);
            posWindowOpen = false;
        }
        emitted += wave_rows;
        if (false) for (u64 b = 0; b < nbands; ++b) {
            char oname[512];
            std::snprintf(oname, sizeof oname, "%s/w%" PRIu64 ".out%05" PRIu64, scratch.c_str(), w, b);
            int f = ::open(oname, O_RDONLY);
            if (f < 0) die("open band out");
            for (;;) {
                ssize_t r = ::read(f, cat.data(), cat.size());
                if (r < 0) die("read band out");
                if (r == 0) break;
                size_t off = 0;
                while (off < size_t(r)) {
                    ssize_t wr = ::write(ofd, cat.data() + off, size_t(r) - off);
                    if (wr <= 0) die("write out");
                    off += size_t(wr);
                }
            }
            ::close(f);
            ::unlink(oname);
            std::snprintf(oname, sizeof oname, "%s/w%" PRIu64 ".sym%05" PRIu64, scratch.c_str(), w, b);
            int sf = ::open(oname, O_RDONLY);
            if (sf < 0) die("open band sym");
            for (;;) {
                ssize_t r = ::read(sf, symcat.data(), symcat.size());
                if (r < 0) die("read band sym");
                if (r == 0) break;
                size_t off = 0;
                while (off < size_t(r)) {
                    ssize_t wr = ::write(sfd, symcat.data() + off, size_t(r) - off);
                    if (wr <= 0) die("write sym");
                    off += size_t(wr);
                }
            }
            ::close(sf);
            ::unlink(oname);
        }
        rows_done += 0;
        ties_total += ties_w.load();
        {
            double rd = 0, so = 0, wr = 0, rdm = 0, som = 0, wrm = 0;
            for (u64 b = 0; b < nbands; ++b) {
                rd += tRead[b]; so += tSort[b]; wr += tWrite[b];
                rdm = std::max(rdm, tRead[b]); som = std::max(som, tSort[b]); wrm = std::max(wrm, tWrite[b]);
            }
            std::fprintf(stderr,
                "SS_WAVE w=%" PRIu64 "/%" PRIu64 " bands=%" PRIu64 " wall=%.2f"
                " scan=%.2f | band_sum read=%.2f sort=%.2f write=%.2f"
                " | band_max read=%.2f sort=%.2f write=%.2f | fd_live=%" PRIu64
                " fd_peak=%" PRIu64 " depth=%" PRIu64 " sliced=%d\n",
                w + 1, waves, nbands, now_sec() - tw, tScan,
                rd, so, wr, rdm, som, wrm, noteFdPeak(), FD_PEAK.load(),
                W.depth, int(W.sliced));
        }
    }

    // P3: THE SWEEP LEDGER. corpus_sweeps must be exactly (one per window) + (the
    // plan's own global-arm classes), and a wave INSIDE a window must never need a
    // sweep of its own - it has position files, so the local arm answers it.
    std::fprintf(stderr,
        "SS_SUBDIV_SWEEPS corpus_sweeps_scatter=%" PRIu64 " corpus_sweeps_global_arm=%" PRIu64
        " total_corpus_sweeps=%" PRIu64 " windows=%" PRIu64 " window_fallback_sweeps=%" PRIu64
        " local_waves=%" PRIu64 " global_waves=%" PRIu64
        " rule=one_sweep_per_window_plus_the_plan\'s_own_global_classes,none_inside_a_window\n",
        scatterPasses, globalPasses, scatterPasses + globalPasses, posWindowsDrained,
        posFallbackSweeps, localClasses, globalClasses);
    if (scatterPasses != posWindowsDrained)
        die("subdiv sweep ledger disagrees with the window count: scatter_passes=" +
            std::to_string(scatterPasses) + " windows_drained=" + std::to_string(posWindowsDrained) +
            " - a window was swept twice");
    // THE SCATTER'S RECEIPT, now that the emit loop has sown every window. The peak
    // fields are the number the operator sized the disc from: peak_total is the
    // largest ONE window, never the sum over windows.
    std::fprintf(stderr,
        "SS_SUBDIV_SCATTER passes=%" PRIu64 " bytes_read=%" PRIu64 " positions=%" PRIu64
        " position_budget_bytes=%" PRIu64 " window_rows=%" PRIu64
        " windows=%" PRIu64 " peak_total=%" PRIu64 " peak_window=%" PRIu64
        " position_dir_final_bytes=%" PRIu64
        " rule=the_only_repeated_global_pass_and_it_is_the_position_column\n",
        scatterPasses, scatterBytes, scatterRows, posBudget, windowRows,
        posWindowsDrained, posPeakTotal, posPeakWindow, posDirBytes());
    if (emitted != N && !subdiv_class_given) die("scatter row coverage != n");
    if (emitted != N && subdiv_class_given)
        std::fprintf(stderr,
            "SS_SUBDIV_CLASS_ONLY_ROWS emitted=%" PRIu64 " n=%" PRIu64
            " note=partial_by_construction (--subdiv-class)\n", emitted, N);
    if (lfd >= 0) {
        // DEDUPE BY RANK, keeping the LAST value written for a rank: a band's own
        // merge can escape the rank that the seam also escapes (the block-start
        // inheritance), and the finish requires a STRICTLY ordered escape list.
        std::sort(gEsc.begin(), gEsc.end(),
                  [](const std::pair<u64,u64>& a, const std::pair<u64,u64>& b) {
                      return a.first != b.first ? a.first < b.first : a.second < b.second;
                  });
        gEsc.erase(std::unique(gEsc.begin(), gEsc.end(),
                               [](const std::pair<u64,u64>& a, const std::pair<u64,u64>& b) {
                                   return a.first == b.first;
                               }), gEsc.end());
        for (auto& e : gEsc) {
            u64 pair[2] = {e.first, e.second};
            if (::pwrite(lfd, pair, 16, off_t(48 + off_t(N) + off_t(&e - gEsc.data()) * 16)) != 16)
                die("write lcp escape");
        }
        const u64 ne = gEsc.size();
        u64 maxL = 0;
        for (auto& e : gEsc) maxL = std::max(maxL, e.second);
        if (::pwrite(lfd, &ne, 8, 24) != 8) die("patch escapes");
        if (::pwrite(lfd, &maxL, 8, 32) != 8) die("patch maxlcp");
        ::fsync(lfd); ::close(lfd);
    }
    if (sampleFd >= 0) { ::fsync(sampleFd); ::close(sampleFd); }
    if (ofd >= 0) { ::fsync(ofd); ::close(ofd); }
    if (sfd >= 0) { ::fsync(sfd); ::close(sfd); }
    if (!tapeBands.empty()) marker(tapeBands + "/producer.done");
    if (lcpOn && !tapeBands.empty()) {
        // THE RESIDENCY RECEIPT: the largest slice this producer ever held is one
        // band's, and rows must sum to n. Both are gates, not telemetry.
        if (lcpRows != N) die("lcp slices do not cover n");
        std::fprintf(stderr,
            "SS_LCP_STREAM mode=sorter-bands slices=%" PRIu64 " rows=%" PRIu64
            " escapes=%" PRIu64 " bytes=%" PRIu64 " max_live_lcp_slice_bytes=%" PRIu64
            " slice_bytes_per_row=%.6f K=%" PRIu64 "\n",
            lcpSlices, lcpRows, lcpEscapes, lcpSliceBytes, lcpMaxSliceBytes,
            double(lcpSliceBytes) / double(N), pendingBands);
        // THE LCP SLICE FOOTPRINT, in the units the residency law is stated in.
        // live = published-but-not-yet-retired SLICE bytes on disc (the finish
        // unlinks each slice as its rank cursor passes it), sampled at every
        // credit wait - the peak is exact because between two waits live only
        // grows. This is the number that may never approach n: one K-band window
        // of slices, never a resident 1.34n column.
        std::fprintf(stderr,
            "LCP_SLICE max_live_bytes=%" PRIu64 " slices=%" PRIu64 " peak_over_n=%.6f"
            " live_slices_peak=%" PRIu64 " slice_bytes_total=%" PRIu64 " rows=%" PRIu64
            " escapes=%" PRIu64 " rows_per_run=%.4f lcp_window_final=%" PRIu64
            " max_slice_bytes=%" PRIu64 "\n",
            lcpPeakLiveBytes, lcpSlices, double(lcpPeakLiveBytes) / double(N),
            lcpPeakLiveSlices, lcpSliceBytes, lcpRows, lcpEscapes,
            lcpRowsSeen.load() ? double(lcpRowsSeen.load()) / double(std::max<u64>(1, lcpRunsSeen.load())) : 0.0,
            lcpWindowNow(), lcpMaxSliceBytes);
    }
    // ===================== THE BUDGET, PAID =================================
    // The receipt, and the two assertions that keep the model from rotting.
    //   budget_ratio = peak OWNED (anon) RSS / the envelope. It must stay under
    //   SS_BUDGET_RATIO_MAX (0.90); if it does not, the sizer priced a different
    //   process than the one that ran and the build FAILS LOUD instead of printing
    //   a comfortable story.
    //   peak_file_kb is the corpus MAPPING: clean, reclaimable page cache that can
    //   never OOM this process and is not part of the sorter's footprint - reported
    //   beside the anon figure so nothing is hidden, never mixed into the ratio.
    rss.finish();
    const u64 peak_anon_kb = rss.peak_anon.load();
    const u64 peak_file_kb = rss.peak_file.load();
    const u64 peak_total_kb = rss.peak_total.load();
    struct rusage ru{};
    ::getrusage(RUSAGE_SELF, &ru);
    const u64 hwm_kb = (u64)ru.ru_maxrss;
    const double anon_ratio = double(peak_anon_kb) * 1024.0 / double(envelope_bytes);
    // A BORROWED BAND IS THE ONE DOCUMENTED EXCEPTION to the envelope: the arena the
    // model prices is K bands of rows_per_band, and a point mass is one band of
    // borrowMaxRows. The exemption is bounded by that measurement (not by hope):
    // the admitted arena may exceed the envelope only up to the largest borrowed
    // class, and only if the borrow fits --memory-gb (checked at plan time).
    const u64 borrowAllowBytes = borrowMaxRows * budget.bytes_per_row;
    const double total_ratio = double(hwm_kb) * 1024.0 / double(envelope_bytes);
    const u64 arena_peak_rows = gate.peak;
    const u64 arena_peak_bytes = arena_peak_rows * budget.bytes_per_row;
    noteFdPeak();
    const u64 fd_peak = FD_PEAK.load();   // the PEAK, not the count at exit
    std::fprintf(stderr,
        "SS_TAPE_FD_PEAK live_fds_peak=%" PRIu64 " fd_soft=%" PRIu64 " fd_hard=%" PRIu64
        " fd_wanted=%" PRIu64 " bands_in_flight=%" PRIu64 " threads=%" PRIu64
        " (peak of /proc/self/fd: one open part file per scan thread, one band at a"
        " time per worker, no descriptor held for a band already read)\n",
        fd_peak, fd_soft, fd_hard, fd_wanted, budget.bands_in_flight, threads);
    if (fd_peak > fd_soft)
        die("TAPE_FD_OVER_LIMIT: the run reached " + std::to_string(fd_peak) +
            " live descriptors against a soft limit of " + std::to_string(fd_soft) +
            " (hard " + std::to_string(fd_hard) + ") - raise RLIMIT_NOFILE or --par-bands");
    std::fprintf(stderr,
        "SS_TAPE_PEAK peak_rss_kb=%" PRIu64 " budget_ratio=%.4f budget_bytes=%" PRIu64
        " peak_anon_kb=%" PRIu64 " peak_file_kb=%" PRIu64 " peak_total_kb=%" PRIu64
        " total_ratio=%.4f arena_peak_rows=%" PRIu64 " arena_peak_bytes=%" PRIu64
        " arena_model_bytes=%" PRIu64 " cap_rows=%" PRIu64 " rows_per_band=%" PRIu64
        " arena_planned_bytes=%" PRIu64 " bands_in_flight=%" PRIu64 " waves_actual=%" PRIu64
        " gate_waits=%" PRIu64
        " memory_gb=%.2f (budget_ratio = peak OWNED RSS / envelope, asserted <= %.2f; "
        "peak_file_kb is the CLEAN reclaimable corpus mapping, reported, never counted)\n",
        hwm_kb, anon_ratio, envelope_bytes, peak_anon_kb, peak_file_kb, peak_total_kb,
        total_ratio, arena_peak_rows, arena_peak_bytes, budget.arena, budget.cap_rows,
        rows_per_band, budget.arena_planned * budget.bytes_per_row, budget.bands_in_flight, waves,
        gate.wait_count(),
        memory_gb > 0 ? memory_gb : ram_gb, double(SS_BUDGET_RATIO_MAX) / 100.0);
    // The borrow exemption, twice over: the peak must fit --memory-gb (the promise
    // the operator actually made) and the excess over the envelope must be
    // attributable to a borrowed class. Anything else is still a violation.
    if (anon_ratio > double(SS_BUDGET_RATIO_MAX) / 100.0 + double(borrowAllowBytes) / double(envelope_bytes)) {
        std::fprintf(stderr,
            "SS_TAPE_BUDGET_VIOLATION owned_rss=%" PRIu64 " kB = %.4f of the %.3f GiB envelope \n",
            peak_anon_kb, anon_ratio, double(envelope_bytes) / double(1u << 30));
        die("TAPE_BUDGET_VIOLATION: the sorter's OWNED peak RSS exceeded the model "
            "(SS_BUDGET_RATIO_MAX). The band plan no longer prices what the run holds - "
            "fix bytes_per_row or bands_in_flight, do not widen the envelope");
    }
    if (borrowWaves) {
        // THE BORROW'S RECEIPT: what was admitted outside the envelope, and the
        // memory-promise check that bounds it. A borrowed band's arena is real RSS.
        std::fprintf(stderr,
            "SS_WAVE_BORROW_TOTAL waves=%" PRIu64 " rows=%" PRIu64 " max_class_rows=%" PRIu64
            " max_arena_gb=%.3f mem_cap_gb=%.3f envelope_gb=%.3f envelope_exceeded_gb=%.3f"
            " peak_anon_gb=%.3f rule=a_point_mass_may_exceed_the_envelope_and_the_scratch_budget_by_up_to_one_class\n",
            borrowWaves, borrowRows, borrowMaxRows,
            double(borrowAllowBytes) / double(1u << 30), double(memCapBytes) / double(1u << 30),
            double(envelope_bytes) / double(1u << 30),
            double(borrowAllowBytes) / double(1u << 30),
            double(peak_anon_kb) * 1024.0 / double(1u << 30));
        if (peak_anon_kb * 1024ull > memCapBytes)
            die("SS_WAVE_BORROW_OVER_CAP: a borrowed wave pushed OWNED RSS to " +
                std::to_string(peak_anon_kb * 1024ull) + " B, past the operator's --memory-gb (" +
                std::to_string(memCapBytes) + " B)");
    }
    if (arena_peak_bytes > envelope_bytes + borrowAllowBytes) {
        die("TAPE_ARENA_OVER_BUDGET: the admitted band arenas peaked at " +
            std::to_string(arena_peak_bytes) + " B against an envelope of " +
            std::to_string(envelope_bytes) + " B (cap_rows=" + std::to_string(budget.cap_rows) +
            ", rows_per_band=" + std::to_string(rows_per_band) + ")");
    }
    // THE PLAN'S OWN RATIO, ASSERTED EXACTLY (not a monotonic proxy):
    //     live_rows x bpr / envelope  <=  0.90,  live_rows = parallel_bands x rows_per_band
    // This is the memory law the supervisor's mandate names: P live bands of
    // rows_per_band rows at bytes_per_row each, inside the envelope. It is checked
    // BEFORE the RSS receipt is trusted, so a plan that prices more than the
    // envelope can never be reported as a pass.
    {
        const u64 live_rows = budget.bands_in_flight * budget.rows_per_band;
        const double plan_ratio = double(live_rows) * double(budget.bytes_per_row) / double(envelope_bytes);
        const u64 budget_rows_whole = envelope_bytes / std::max<u64>(1, budget.bytes_per_row);
        std::fprintf(stderr,
            "SS_TAPE_PARALLEL parallel_bands=%" PRIu64 " rows_per_band=%" PRIu64
            " live_rows=%" PRIu64 " budget_rows=%" PRIu64 " ratio=%.4f bound=%.2f\n",
            budget.bands_in_flight, rows_per_band, live_rows, budget_rows_whole, plan_ratio,
            double(SS_BUDGET_RATIO_MAX) / 100.0);
        if (plan_ratio > double(SS_BUDGET_RATIO_MAX) / 100.0)
            die("TAPE_PLAN_RATIO: parallel_bands=" + std::to_string(budget.bands_in_flight) +
                " x rows_per_band=" + std::to_string(rows_per_band) + " x " +
                std::to_string(budget.bytes_per_row) + " B = " +
                std::to_string(live_rows * budget.bytes_per_row) + " B of " +
                std::to_string(envelope_bytes) + " B (ratio " + std::to_string(plan_ratio) +
                " > 0.90) - the plan prices more than the envelope it was given");
    }
    {
        // THE WAVE RECURSION'S RECEIPT: how deep the census had to go before every
        // class fit a wave, the largest class it accepted, the budget it planned
        // against, and how many classes had to be sliced by position instead.
        std::string histStr;
        for (const auto& kv : depthHist) {
            if (!kv.second) continue;
            if (!histStr.empty()) histStr += ",";
            histStr += std::to_string(kv.first) + ":" + std::to_string(kv.second);
        }
        std::fprintf(stderr,
            "SS_WAVE_DEPTH depth_hist=%s max_class_rows=%" PRIu64 " wave_budget_rows=%" PRIu64
            " point_mass_splits=%" PRIu64 " wave_goal_rows=%" PRIu64
            " depth_cap=none cache_depth=%u samples=%zu stride=%" PRIu64
            " corpus_passes=%" PRIu64 " (the descent censuses the prefix cache, not the"
            " corpus; the only global passes are the survey and the position window)\n",
            histStr.c_str(), maxClassRows, rows_per_wave, pointMassSplits, waveGoal,
            S.P, sk.size(), stride, scatterPasses);
    }
    // THE PROCESS'S OWN I/O RECEIPT: what the kernel says this run asked for
    // (rchar) and what it actually pulled from the device (read_bytes). The two
    // numbers are the W1 gate, so the binary prints them itself instead of leaving
    // them to a sampler that can miss the last read.
    {
        unsigned long long rchar = 0, rb = 0, syscr = 0, syscw = 0, wchar = 0, wb = 0;
        if (FILE* f = std::fopen("/proc/self/io", "r")) {
            char line[256];
            while (std::fgets(line, sizeof line, f)) {
                unsigned long long v = 0;
                if (std::sscanf(line, "rchar: %llu", &v) == 1) rchar = v;
                else if (std::sscanf(line, "read_bytes: %llu", &v) == 1) rb = v;
                else if (std::sscanf(line, "syscr: %llu", &v) == 1) syscr = v;
                else if (std::sscanf(line, "syscw: %llu", &v) == 1) syscw = v;
                else if (std::sscanf(line, "wchar: %llu", &v) == 1) wchar = v;
                else if (std::sscanf(line, "write_bytes: %llu", &v) == 1) wb = v;
            }
            std::fclose(f);
        }
        std::fprintf(stderr,
            "SS_IO rchar=%llu read_bytes=%llu syscr=%llu wchar=%llu write_bytes=%llu syscw=%llu"
            " corpus_bytes=%" PRIu64 " rows=%" PRIu64
            " rchar_per_row=%.6f read_bytes_per_row=%.6f"
            " rule=rchar_asked;read_bytes_from_the_device;both_over_the_rows_this_run_emitted\n",
            rchar, rb, syscr, wchar, wb, syscw, FILE_N, N,
            N ? double(rchar) / double(N) : 0.0, N ? double(rb) / double(N) : 0.0);
    }
    for (int site = 0; site < 8; ++site) {
        if (!EXTRACT_SITE_CALLS[site].load()) continue;
        std::fprintf(stderr,
            "EXTRACT_BYTES_READ site=%d file=scatter_sort.cpp:wk_extract unit=band_tie_round"
            " calls=%" PRIu64 " rows=%" PRIu64 " bytes=%" PRIu64
            " bytes_per_row=%.4f corpus_x=%.4f"
            " rule=one_ascending_window_scan_per_(band,round)_over_its_tie_rows\n",
            site, EXTRACT_SITE_CALLS[site].load(), EXTRACT_SITE_ROWS[site].load(),
            EXTRACT_SITE_BYTES[site].load(),
            EXTRACT_SITE_ROWS[site].load()
                ? double(EXTRACT_SITE_BYTES[site].load()) / double(EXTRACT_SITE_ROWS[site].load()) : 0.0,
            FILE_N ? double(EXTRACT_SITE_BYTES[site].load()) / double(FILE_N) : 0.0);
    }
    std::fprintf(stderr,
        "WAVE_KEY totals rows=%" PRIu64 " key_bytes=%" PRIu64 " tie_rows=%" PRIu64
        " rounds=%" PRIu64 " rounds_max=%" PRIu64 " extra_passes=%" PRIu64
        " bytes_read=%" PRIu64 " syscalls=%" PRIu64 " fallback_rows=%" PRIu64
        " no_shrink=%" PRIu64 " bands=%" PRIu64
        " run_family0=%" PRIu64 " run_family_unknown=%" PRIu64 " run_family1=%" PRIu64
        " run_capped=%" PRIu64 " run_cap=%" PRIu64
        " bytes_read_per_row=%.4f tie_rows_per_row=%.4f"
        " rule=extra_passes_are_proportional_to_tie_rows_never_to_n\n",
        WAVE_KEY.rows.load(), WAVE_KEY.key_bytes.load(), WAVE_KEY.tie_rows.load(),
        WAVE_KEY.rounds.load(), WAVE_KEY.rounds_max.load(), WAVE_KEY.extra_passes.load(),
        WAVE_KEY.bytes_read.load(), WAVE_KEY.syscalls.load(), WAVE_KEY.fallback_rows.load(),
        WAVE_KEY.no_shrink.load(), WAVE_KEY.bands.load(),
        RUNKEY_FAM[0].load(), RUNKEY_FAM[1].load(), RUNKEY_FAM[2].load(),
        RUNKEY_CAPPED.load(), g_wave_run_cap,
        N ? double(WAVE_KEY.bytes_read.load()) / double(N) : 0.0,
        N ? double(WAVE_KEY.tie_rows.load()) / double(N) : 0.0);
    std::fprintf(stderr,
        "SS_DONE n=%" PRIu64 " waves=%" PRIu64 " ties=%" PRIu64
        " sample_s=%.2f waves_s=%.2f total_s=%.2f\n",
        N, waves, ties_total, t_sample, now_sec() - t1, now_sec() - t0);
    if (!selftestOracle.empty()) {
        std::ifstream oracle(selftestOracle), sa(out, std::ios::binary), symbols(symPath, std::ios::binary);
        if (!oracle || !sa || !symbols) die("selftest open oracle/output");
        sa.seekg(48);
        u8 inverse[256];
        for (unsigned c = 0; c < 256; ++c) inverse[REMAP ? REMAP[c] : c] = u8(c);
        std::string line;
        u64 rank = 0;
        while (std::getline(oracle, line)) {
            if (line.empty() || line[0] == '#') continue;
            std::istringstream fields(line);
            u64 expectedRank, expectedPos, expectedSymbol, p;
            unsigned char carried;
            if (!(fields >> expectedRank >> expectedPos >> std::hex >> expectedSymbol))
                die("selftest malformed oracle");
            if (!sa.read(reinterpret_cast<char*>(&p), 8) ||
                !symbols.read(reinterpret_cast<char*>(&carried), 1)) die("selftest truncated output");
            if (p == 0 && carried != SENTINEL_SYMBOL) die("selftest END carry");
            const unsigned symbol = p == 0 ? 0 : inverse[carried];
            if (expectedRank != rank || expectedPos != p || expectedSymbol != symbol)
                die("G6 disagreement rank=" + std::to_string(rank) + " position=" + std::to_string(p));
            ++rank;
        }
        if (rank != N || sa.peek() != EOF || symbols.peek() != EOF) die("selftest row coverage");
        std::printf("G6_PASS mode=%s rows=%" PRIu64 " mismatches=0\n",
                    "virtual", rank);
    }
    return 0;
}
