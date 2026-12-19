// W58 online PFP lab: sequential raw PFP event stream -> dictionary -> radix-key stream.
// Receipt-only prototype; not a product builder.
#include <openssl/sha.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <string>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <thread>
#include <unistd.h>
#include <vector>

using U = uint64_t;
using Big = __uint128_t;

static void die(const std::string& s) {
    std::fprintf(stderr, "online_pfp_lab refused: %s\n", s.c_str());
    std::exit(2);
}

struct Sha {
    SHA256_CTX c;
    Sha() { SHA256_Init(&c); }
    void add(const void* p, size_t n) { if (n) SHA256_Update(&c, p, n); }
    std::string hex() {
        unsigned char d[SHA256_DIGEST_LENGTH];
        SHA256_Final(d, &c);
        static const char* x = "0123456789abcdef";
        std::string s(64, '0');
        for (int i = 0; i < 32; ++i) { s[2*i] = x[d[i] >> 4]; s[2*i+1] = x[d[i] & 15]; }
        return s;
    }
};

static double now_s() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}
static double cpu_s() {
    rusage r{};
    getrusage(RUSAGE_SELF, &r);
    return double(r.ru_utime.tv_sec + r.ru_stime.tv_sec) +
           double(r.ru_utime.tv_usec + r.ru_stime.tv_usec) * 1e-6;
}

struct ProcIo { U rchar=0,wchar=0,read_bytes=0,write_bytes=0; };
static ProcIo proc_io() {
    ProcIo p{};
    if (FILE* f = std::fopen("/proc/self/io", "r")) {
        char k[64]; unsigned long long v;
        while (std::fscanf(f, "%63s %llu", k, &v) == 2) {
            if (!std::strcmp(k, "rchar:")) p.rchar = v;
            else if (!std::strcmp(k, "wchar:")) p.wchar = v;
            else if (!std::strcmp(k, "read_bytes:")) p.read_bytes = v;
            else if (!std::strcmp(k, "write_bytes:")) p.write_bytes = v;
        }
        std::fclose(f);
    }
    return p;
}
struct ProcMem { U rss=0, anon=0, file=0, hwm=0; };
static ProcMem proc_mem() {
    ProcMem m{};
    if (FILE* f = std::fopen("/proc/self/smaps_rollup", "r")) {
        char line[256];
        while (std::fgets(line, sizeof line, f)) {
            unsigned long long v = 0;
            if (std::sscanf(line, "Rss: %llu kB", &v) == 1) m.rss = v;
            else if (std::sscanf(line, "Anonymous: %llu kB", &v) == 1) m.anon = v;
            else if (std::sscanf(line, "Pss_File: %llu kB", &v) == 1) m.file = v;
        }
        std::fclose(f);
    }
    if (FILE* f = std::fopen("/proc/self/status", "r")) {
        char line[256];
        while (std::fgets(line, sizeof line, f)) {
            unsigned long long v = 0;
            if (std::sscanf(line, "VmHWM: %llu kB", &v) == 1) { m.hwm = v; break; }
        }
        std::fclose(f);
    }
    return m;
}

struct PeakMonitor {
    std::atomic<bool> stop{false};
    std::atomic<U> max_rss{0}, max_anon{0}, max_file{0}, max_hwm{0};
    std::thread th;
    void start() {
        th = std::thread([this] {
            while (!stop.load(std::memory_order_relaxed)) {
                ProcMem m = proc_mem();
                auto mx = [](std::atomic<U>& a, U v) { U o = a.load(); while (v > o && !a.compare_exchange_weak(o, v)) {} };
                mx(max_rss, m.rss); mx(max_anon, m.anon); mx(max_file, m.file); mx(max_hwm, m.hwm);
                std::this_thread::sleep_for(std::chrono::milliseconds(10));
            }
        });
    }
    void finish() {
        stop.store(true);
        if (th.joinable()) th.join();
    }
};

static void write_json(const std::string& path, const std::vector<std::pair<std::string, std::string>>& kv) {
    FILE* f = std::fopen(path.c_str(), "w");
    if (!f) die("open stats json " + path);
    std::fprintf(f, "{\n");
    for (size_t i = 0; i < kv.size(); ++i)
        std::fprintf(f, "  \"%s\": %s%s\n", kv[i].first.c_str(), kv[i].second.c_str(), i + 1 == kv.size() ? "" : ",");
    std::fprintf(f, "}\n");
    std::fclose(f);
}
static std::string q(const std::string& s) { return "\"" + s + "\""; }
static std::string nq(U v) { return std::to_string(v); }
static std::string fq(double v) { char b[64]; std::snprintf(b, sizeof b, "%.6f", v); return b; }

struct RawMap {
    int fd = -1; const uint8_t* p = nullptr; U n = 0;
    explicit RawMap(const std::string& path) {
        fd = open(path.c_str(), O_RDONLY | O_CLOEXEC);
        struct stat st{};
        if (fd < 0 || fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size <= 0) die("raw input " + path);
        n = U(st.st_size);
        p = static_cast<const uint8_t*>(mmap(nullptr, n, PROT_READ, MAP_PRIVATE, fd, 0));
        if (p == MAP_FAILED) die("mmap raw");
    }
    ~RawMap() { if (p && p != MAP_FAILED) munmap(const_cast<uint8_t*>(p), n); if (fd >= 0) close(fd); }
};

// Logical page coverage tracker for raw mmap reads.
struct PageTouch {
    U n, pages, count = 0;
    std::vector<U> bits;
    explicit PageTouch(U bytes) : n(bytes), pages((bytes + 4095) / 4096), bits((pages + 63) / 64, 0) {}
    inline void mark(U off, U len) {
        if (!len) return;
        U a = off >> 12, b = (off + len - 1) >> 12;
        for (U pg = a; pg <= b; ++pg) {
            U w = pg >> 6, m = U(1) << (pg & 63);
            if (!(bits[w] & m)) { bits[w] |= m; ++count; }
        }
    }
    U bytes() const { return count * 4096; }
};

static U trigger8(const uint8_t* p) {
    U h = 1469598103934665603ULL;
    for (unsigned j = 0; j < 8; ++j) h = (h ^ U(p[j])) * 1099511628211ULL;
    return h % 31 == 0;
}
static U trigger_ids(const U* p) {
    U h = 1469598103934665603ULL;
    for (unsigned j = 0; j < 8; ++j) h = (h ^ p[j]) * 1099511628211ULL;
    return h % 31 == 0;
}

static std::vector<U> read_u64_file(const std::string& path) {
    int fd = open(path.c_str(), O_RDONLY | O_CLOEXEC);
    struct stat st{};
    if (fd < 0 || fstat(fd, &st) || st.st_size <= 0 || st.st_size % 8) die("starts file " + path);
    std::vector<U> v(size_t(st.st_size / 8));
    size_t done = 0, want = size_t(st.st_size);
    while (done < want) {
        ssize_t z = read(fd, reinterpret_cast<uint8_t*>(v.data()) + done, want - done);
        if (z <= 0) die("read starts");
        done += size_t(z);
    }
    close(fd);
    return v;
}

struct Ref { U start, stride, count; };
static_assert(sizeof(Ref) == 24);

static std::string cmd_scan(const std::string& raw_path, const std::string& starts_path,
                            const std::string& hist_path, const std::string& stats_path) {
    double t0 = now_s(), c0 = cpu_s(); ProcIo io0 = proc_io();
    PeakMonitor pk; pk.start();
    int fd = open(raw_path.c_str(), O_RDONLY | O_CLOEXEC);
    struct stat st{};
    if (fd < 0 || fstat(fd, &st) || st.st_size <= 0) die("scan raw");
    U n = U(st.st_size);
    FILE* sf = std::fopen(starts_path.c_str(), "wb");
    if (!sf) die("open starts out");
    std::array<U, 256> hist{};
    constexpr size_t CHUNK = 4u << 20;
    std::vector<uint8_t> buf(CHUNK + 8);
    std::vector<U> out;
    out.reserve(1 << 20);
    auto flush_out = [&] { if (!out.empty()) { if (fwrite(out.data(), 8, out.size(), sf) != out.size()) die("write starts"); out.clear(); } };
    U m = 1; // implicit start 0
    out.push_back(0);
    for (U off = 0; off < n; off += CHUNK) {
        size_t take = size_t(std::min<U>(CHUNK, n - off));
        size_t need = size_t(std::min<U>(CHUNK + 8, n - off));
        size_t done = 0;
        while (done < need) {
            ssize_t z = pread(fd, buf.data() + done, need - done, off_t(off + done));
            if (z <= 0) die("scan pread");
            done += size_t(z);
        }
        for (size_t j = 0; j < take; ++j) ++hist[buf[j]];
        for (size_t j = 0; j + 8 <= need && j < take; ++j) {
            U pos = off + j;
            if (pos && trigger8(buf.data() + j)) {
                out.push_back(pos);
                ++m;
                if (out.size() == out.capacity()) flush_out();
            }
        }
        if (out.size() >= (1u << 20)) flush_out();
    }
    flush_out();
    std::fclose(sf);
    close(fd);
    U hist_bytes[256]; for (int i = 0; i < 256; ++i) hist_bytes[i] = hist[i];
    FILE* hf = std::fopen(hist_path.c_str(), "wb");
    if (!hf || fwrite(hist_bytes, 8, 256, hf) != 256) die("write histogram");
    std::fclose(hf);
    // SHA of starts file and histogram for comparison.
    Sha hsha; hsha.add(hist_bytes, sizeof hist_bytes);
    Sha ssha; {
        FILE* f = std::fopen(starts_path.c_str(), "rb");
        std::vector<uint8_t> b(1 << 20); size_t z;
        while ((z = std::fread(b.data(), 1, b.size(), f)) > 0) ssha.add(b.data(), z);
        std::fclose(f);
    }
    pk.finish(); ProcIo io1 = proc_io();
    auto kv = std::vector<std::pair<std::string, std::string>>{
        {"mode", q("scan")}, {"raw_bytes", nq(n)}, {"occurrences", nq(m)},
        {"raw_read_logical_bytes", nq(n)}, {"hist_sha256", q(hsha.hex())},
        {"starts_sha256", q(ssha.hex())}, {"starts_bytes_written", nq(m * 8)},
        {"wall_s", fq(now_s() - t0)}, {"cpu_s", fq(cpu_s() - c0)},
        {"rchar_delta", nq(io1.rchar - io0.rchar)}, {"wchar_delta", nq(io1.wchar - io0.wchar)},
        {"read_syscall_bytes_delta", nq(io1.read_bytes - io0.read_bytes)},
        {"write_syscall_bytes_delta", nq(io1.write_bytes - io0.write_bytes)},
        {"peak_rss_kib", nq(pk.max_rss.load())}, {"peak_anon_kib", nq(pk.max_anon.load())},
        {"peak_file_kib", nq(pk.max_file.load())}, {"vm_hwm_kib", nq(pk.max_hwm.load())},
        {"raw_pages_touched", nq((n + 4095) / 4096)},
    };
    write_json(stats_path, kv);
    return stats_path;
}

struct Rec { U pos, stride, ordinal; };
static_assert(sizeof(Rec) == 24);

static inline int compare_word(const Rec& a, const Rec& b, const uint8_t* raw, U m) {
    U la = a.stride + (a.ordinal == m - 1 ? 0 : 8);
    U lb = b.stride + (b.ordinal == m - 1 ? 0 : 8);
    U common = std::min(la, lb);
    if (common) {
        int c = std::memcmp(raw + a.pos, raw + b.pos, common);
        if (c) return c;
    }
    if (la != lb) return la < lb ? -1 : 1;
    bool ta = a.ordinal == m - 1, tb = b.ordinal == m - 1;
    if (ta != tb) return ta < tb ? -1 : 1;
    return 0;
}

static std::string cmd_types(const std::string& raw_path, const std::string& starts_path,
                             const std::string& outdir, U grant, U target, bool write_columns,
                             bool write_meta, const std::string& dump_keys, const std::string& stats_path) {
    double t_all0 = now_s(), c_all0 = cpu_s();
    PeakMonitor pk; pk.start();
    RawMap raw(raw_path);
    U n = raw.n;
    double t0 = now_s(); ProcIo io0 = proc_io();
    std::vector<U> starts = read_u64_file(starts_path);
    U m = starts.size();
    if (!m || starts[0] != 0) die("starts must begin at 0");
    for (U i = 1; i < m; ++i) if (starts[i] <= starts[i-1] || starts[i] >= n) die("nonincreasing starts");
    double load_s = now_s() - t0;
    U req = m * sizeof(Rec) + m * 8 + 64;
    if (req > grant) die("required_bytes=" + std::to_string(req) + " grant=" + std::to_string(grant));
    std::vector<Rec> recs; recs.resize(m);
    for (U i = 0; i < m; ++i) {
        U end = (i + 1 < m) ? starts[i + 1] : n;
        recs[size_t(i)] = Rec{starts[i], end - starts[i], i};
    }
    starts.clear(); starts.shrink_to_fit();
    double t_sort0 = now_s(); double c_sort0 = cpu_s();
    PageTouch naming_touch(n);
    auto cmp = [&](const Rec& a, const Rec& b) {
        U la = a.stride + (a.ordinal == m - 1 ? 0 : 8);
        U lb = b.stride + (b.ordinal == m - 1 ? 0 : 8);
        naming_touch.mark(a.pos, la);
        naming_touch.mark(b.pos, lb);
        int c = compare_word(a, b, raw.p, m);
        if (c) return c < 0;
        return a.ordinal < b.ordinal;
    };
    std::sort(recs.begin(), recs.end(), cmp);
    double sort_s = now_s() - t_sort0, sort_cpu = cpu_s() - c_sort0;

    // Group and write dictionary/refs/parse; all in lexical type-ID order.
    double t_grp0 = now_s();
    std::string parse_path = outdir + "/parse.u64";
    std::string refs_path = outdir + "/phrases.ref";
    std::string vocab_path = outdir + "/vocab";
    FILE* pf = write_columns ? std::fopen(parse_path.c_str(), "wb") : nullptr;
    FILE* rf = write_columns ? std::fopen(refs_path.c_str(), "wb") : nullptr;
    std::vector<U> ids(size_t(m), 0);
    std::vector<Ref> refs;
    refs.reserve(size_t(m / 2 + 1));
    std::vector<U> offsets;
    offsets.reserve(size_t(m / 2 + 1));
    offsets.push_back(0);
    Sha refs_sha, parse_sha_later;
    U k = 0, U_owned = 0, terminal_id = UINT64_MAX;
    for (U i = 0; i < m;) {
        U j = i + 1;
        while (j < m && compare_word(recs[size_t(i)], recs[size_t(j)], raw.p, m) == 0) ++j;
        const Rec& head = recs[size_t(i)];
        bool term = head.ordinal == m - 1;
        if (term) terminal_id = k;
        U wordlen = head.stride + (term ? 0 : 8);
        for (U z = i; z < j; ++z) ids[size_t(recs[size_t(z)].ordinal)] = k;
        Ref r{head.pos, head.stride, j - i};
        refs.push_back(r);
        if (rf) { U w[3] = {r.start, r.stride, r.count}; if (fwrite(w, 8, 3, rf) != 3) die("write refs"); }
        refs_sha.add(&r, sizeof r);
        offsets.push_back(offsets.back() + wordlen);
        U_owned += head.stride;
        ++k;
        i = j;
    }
    // offsets base is 8*(k+1)
    U base = 8 * (k + 1);
    for (auto& x : offsets) x += base;
    // Parse tape sha + optional file.
    {
        Sha s;
        for (U i = 0; i < m; ++i) {
            U v = ids[size_t(i)];
            s.add(&v, 8);
            if (pf && fwrite(&v, 8, 1, pf) != 1) die("write parse");
        }
        parse_sha_later = s;
    }
    if (pf) std::fclose(pf);
    // Vocab: offsets then payload copied from raw at each distinct type's representative.
    double t_vocab0 = now_s();
    PageTouch vocab_touch(n);
    Sha vocab_sha;
    FILE* vf = std::fopen(vocab_path.c_str(), "wb");
    if (!vf) die("open vocab");
    if (fwrite(offsets.data(), 8, offsets.size(), vf) != offsets.size()) die("write vocab offsets");
    vocab_sha.add(offsets.data(), offsets.size() * 8);
    for (U id = 0; id < k; ++id) {
        const Ref& r = refs[size_t(id)];
        bool term = r.start + r.stride == n;
        U wordlen = r.stride + (term ? 0 : 8);
        vocab_touch.mark(r.start, wordlen);
        if (fwrite(raw.p + r.start, 1, wordlen, vf) != wordlen) die("write vocab payload");
        vocab_sha.add(raw.p + r.start, wordlen);
    }
    std::fclose(vf);
    double vocab_s = now_s() - t_vocab0;
    if (rf) std::fclose(rf);
    Sha meta_sha;
    if (write_meta) {
        std::string meta_path = outdir + "/typemeta";
        FILE* mf = std::fopen(meta_path.c_str(), "wb");
        if (!mf) die("open typemeta");
        if (terminal_id == UINT64_MAX) die("missing terminal type");
        if (fwrite(&terminal_id, 8, 1, mf) != 1) die("write terminal id");
        meta_sha.add(&terminal_id, 8);
        for (U id = 0; id < k; ++id) {
            U c = refs[size_t(id)].count;
            if (fwrite(&c, 8, 1, mf) != 1) die("write freq");
            meta_sha.add(&c, 8);
        }
        std::fclose(mf);
    }
    double group_s = now_s() - t_grp0;

    // Level-2 online ID-stream trigger scan (does not write any column).
    double t_l20 = now_s(), c_l20 = cpu_s();
    // Hash the sequence of level-2 occurrence starts [0] + positive triggers.
    Sha l2;
    U zero = 0; l2.add(&zero, 8);
    U l2_m = 1;
    for (U pos = 1; pos + 8 <= m; ++pos) {
        if (trigger_ids(ids.data() + pos)) { l2.add(&pos, 8); ++l2_m; }
    }
    double l2_s = now_s() - t_l20, l2_cpu = cpu_s() - c_l20;
    std::string l2_hex = l2.hex();

    // Dump optional full key stream for small fixtures. We keep the canonical
    // order (id, off) and include count, head, id, off, rem, key bytes.
    std::string dump_hex;
    if (!dump_keys.empty()) {
        FILE* df = std::fopen(dump_keys.c_str(), "wb");
        if (!df) die("open dump keys");
        Sha ds;
        U prefix = 0;
        for (U id = 0; id < k; ++id) {
            const Ref& r = refs[size_t(id)];
            bool term = r.start + r.stride == n;
            U wordlen = r.stride + (term ? 0 : 8);
            U head = 1 + prefix; prefix += r.count;
            const uint8_t* word = raw.p + r.start;
            for (U off = 0; off < r.stride; ++off) {
                U hdr[4] = {r.count, head, id, off};
                uint32_t rem = uint32_t(wordlen - off);
                if (fwrite(hdr, 8, 4, df) != 4 || fwrite(&rem, 4, 1, df) != 1 ||
                    fwrite(word + off, 1, rem, df) != rem) die("write dump keys");
                ds.add(hdr, 32); ds.add(&rem, 4); ds.add(word + off, rem);
            }
        }
        std::fclose(df);
        dump_hex = ds.hex();
    }
    pk.finish();
    double wall_all = now_s() - t_all0, cpu_all = cpu_s() - c_all0;
    ProcIo io1 = proc_io();
    auto kv = std::vector<std::pair<std::string, std::string>>{
        {"mode", q("types")}, {"raw_bytes", nq(n)}, {"occurrences", nq(m)}, {"types", nq(k)},
        {"owned_offsets", nq(U_owned)}, {"grant", nq(grant)}, {"required_bytes", nq(req)},
        {"load_s", fq(load_s)}, {"naming_sort_s", fq(sort_s)}, {"naming_sort_cpu_s", fq(sort_cpu)},
        {"group_write_s", fq(group_s)}, {"vocab_gather_s", fq(vocab_s)},
        {"level2_starts", nq(l2_m)}, {"level2_starts_sha256", q(l2_hex)},
        {"level2_scan_s", fq(l2_s)}, {"level2_scan_cpu_s", fq(l2_cpu)},
        {"naming_pages_logical", nq(naming_touch.count)},
        {"naming_bytes_logical", nq(naming_touch.bytes())},
        {"vocab_pages_logical", nq(vocab_touch.count)},
        {"vocab_bytes_logical", nq(vocab_touch.bytes())},
        {"vocab_sha256", q(vocab_sha.hex())}, {"refs_sha256", q(refs_sha.hex())},
        {"typemeta_sha256", q(meta_sha.hex())}, {"typemeta_written", write_meta ? "true" : "false"},
        {"parse_sha256", q(parse_sha_later.hex())},
        {"dump_keys_sha256", q(dump_hex)},
        {"write_columns", write_columns ? "true" : "false"},
        {"wall_s", fq(wall_all)}, {"cpu_s", fq(cpu_all)},
        {"rchar_delta", nq(io1.rchar - io0.rchar)}, {"wchar_delta", nq(io1.wchar - io0.wchar)},
        {"read_syscall_bytes_delta", nq(io1.read_bytes - io0.read_bytes)},
        {"write_syscall_bytes_delta", nq(io1.write_bytes - io0.write_bytes)},
        {"peak_rss_kib", nq(pk.max_rss.load())}, {"peak_anon_kib", nq(pk.max_anon.load())},
        {"peak_file_kib", nq(pk.max_file.load())}, {"vm_hwm_kib", nq(pk.max_hwm.load())},
    };
    write_json(stats_path, kv);
    return stats_path;
}

struct Load { U d = 0, rows = 0; };
static std::string cmd_keys(const std::string& raw_path, const std::string& vocab_path,
                            const std::string& refs_path, const std::string& meta_path, U target,
                            const std::string& root_out, const std::string& dump_keys,
                            bool do_digest, const std::string& stats_path) {
    double t_all0 = now_s(), c_all0 = cpu_s(); ProcIo io0 = proc_io();
    PeakMonitor pk; pk.start();
    struct stat st{};
    if (stat(raw_path.c_str(), &st)) die("stat raw");
    U n = U(st.st_size);
    RawMap vocab(vocab_path);
    // offsets base
    if (vocab.n < 16) die("short vocab");
    const U* offsets = reinterpret_cast<const U*>(vocab.p);
    if (offsets[0] % 8 || offsets[0] < 16) die("bad vocab offsets base");
    U k = offsets[0] / 8 - 1;
    if (U(k + 1) * 8 > vocab.n || offsets[k] != vocab.n) die("vocab extent");
    int rfd = -1; const Ref* refs = nullptr; U* meta = nullptr; U meta_terminal = 0; bool using_meta = !meta_path.empty();
    int mfd = -1;
    if (using_meta) {
        mfd = open(meta_path.c_str(), O_RDONLY | O_CLOEXEC);
        if (mfd < 0 || fstat(mfd, &st) || st.st_size != off_t((k + 1) * 8)) die("typemeta extent");
        meta = static_cast<U*>(mmap(nullptr, (k + 1) * 8, PROT_READ, MAP_PRIVATE, mfd, 0));
        if (meta == MAP_FAILED) die("mmap typemeta");
        meta_terminal = meta[0];
        if (meta_terminal >= k) die("typemeta terminal id");
    } else {
        rfd = open(refs_path.c_str(), O_RDONLY | O_CLOEXEC);
        if (rfd < 0 || fstat(rfd, &st) || st.st_size != off_t(k * 24)) die("refs extent");
        refs = static_cast<const Ref*>(mmap(nullptr, k * 24, PROT_READ, MAP_PRIVATE, rfd, 0));
        if (refs == MAP_FAILED) die("mmap refs");
    }
    std::vector<Load> roots(256 * 257);
    Sha digest;
    FILE* df = nullptr;
    if (!dump_keys.empty()) { df = std::fopen(dump_keys.c_str(), "wb"); if (!df) die("open dump keys"); }

    double t_census0 = now_s(), c_census0 = cpu_s();
    U U_off = 0, mass = 0;
    for (U id = 0; id < k; ++id) {
        U wordlen = offsets[id + 1] - offsets[id];
        bool term = using_meta ? (id == meta_terminal) : (refs[id].start + refs[id].stride == n);
        U stride = using_meta ? wordlen - (term ? 0 : 8) : refs[id].stride;
        U count = using_meta ? meta[id + 1] : refs[id].count;
        if (!term && !using_meta && wordlen != refs[id].stride + 8) die("vocab/ref width mismatch");
        if (!term && using_meta && wordlen < 8) die("typemeta width");
        const uint8_t* word = vocab.p + offsets[id];
        for (U off = 0; off < stride; ++off) {
            unsigned d1 = word[off];
            unsigned d2 = (off + 1 < wordlen) ? 1u + word[off + 1] : 0u;
            Load& z = roots[d1 * 257 + d2];
            ++z.d; z.rows += count;
            ++U_off; mass += count;
        }
    }
    double census_s = now_s() - t_census0, census_cpu = cpu_s() - c_census0;
    double t_digest0 = now_s(), c_digest0 = cpu_s();
    if (do_digest || !dump_keys.empty()) {
        // Full-key stream digest: count, head, id, off, rem, key bytes.
        U prefix = 0;
        for (U id = 0; id < k; ++id) {
            U wordlen = offsets[id + 1] - offsets[id];
            bool term = using_meta ? (id == meta_terminal) : (refs[id].start + refs[id].stride == n);
            U stride = using_meta ? wordlen - (term ? 0 : 8) : refs[id].stride;
            U count = using_meta ? meta[id + 1] : refs[id].count;
            U head = 1 + prefix; prefix += count;
            const uint8_t* word = vocab.p + offsets[id];
            for (U off = 0; off < stride; ++off) {
                U hdr[4] = {count, head, id, off};
                uint32_t rem = uint32_t(wordlen - off);
                digest.add(hdr, 32); digest.add(&rem, 4); digest.add(word + off, rem);
                if (df) {
                    if (fwrite(hdr, 8, 4, df) != 4 || fwrite(&rem, 4, 1, df) != 1 ||
                        fwrite(word + off, 1, rem, df) != rem) die("write dump keys");
                }
            }
        }
    }
    double digest_s = now_s() - t_digest0, digest_cpu = cpu_s() - c_digest0;
    if (df) std::fclose(df);
    if (using_meta) { munmap(meta, (k + 1) * 8); close(mfd); }
    else { munmap(const_cast<Ref*>(refs), k * 24); close(rfd); }
    // Root histogram binary + packed band count with Route add_prefix semantics.
    FILE* hf = std::fopen(root_out.c_str(), "wb");
    if (!hf || fwrite(roots.data(), sizeof(Load), roots.size(), hf) != roots.size()) die("write root hist");
    std::fclose(hf);
    U nonempty = 0, max_d = 0, max_rows = 0;
    for (const auto& z : roots) if (z.d) { ++nonempty; max_d = std::max(max_d, z.d); max_rows = std::max(max_rows, z.rows); }
    U bands = 0, band_d = 0, band_prev = 0;
    for (U i = 0; i < roots.size(); ++i) {
        const Load& z = roots[i];
        if (!z.d) continue;
        if (bands == 0 || band_prev > target || z.d > target - band_prev) {
            ++bands; band_d = 0; band_prev = 0;
        }
        band_d += z.d; band_prev = band_d;
    }
    pk.finish(); ProcIo io1 = proc_io();
    auto kv = std::vector<std::pair<std::string, std::string>>{
        {"mode", q("keys")}, {"metadata_source", q(using_meta ? "typemeta_freq_terminal" : "phrases_ref")},
        {"raw_bytes", nq(n)}, {"types", nq(k)}, {"owned_offsets", nq(U_off)},
        {"row_mass", nq(mass)}, {"target", nq(target)}, {"root_buckets_nonempty", nq(nonempty)},
        {"root_max_d", nq(max_d)}, {"root_max_rows", nq(max_rows)}, {"root_bands", nq(bands)},
        {"root_census_s", fq(census_s)}, {"root_census_cpu_s", fq(census_cpu)},
        {"root_census_logical_bytes", nq(2 * U_off - 1)},
        {"key_digest_s", fq(digest_s)}, {"key_digest_cpu_s", fq(digest_cpu)},
        {"key_digest_performed", do_digest ? "true" : "false"},
        {"key_digest_sha256", q(do_digest ? digest.hex() : "")},
        {"wall_s", fq(now_s() - t_all0)}, {"cpu_s", fq(cpu_s() - c_all0)},
        {"rchar_delta", nq(io1.rchar - io0.rchar)}, {"wchar_delta", nq(io1.wchar - io0.wchar)},
        {"peak_rss_kib", nq(pk.max_rss.load())}, {"peak_anon_kib", nq(pk.max_anon.load())},
        {"peak_file_kib", nq(pk.max_file.load())}, {"vm_hwm_kib", nq(pk.max_hwm.load())},
    };
    write_json(stats_path, kv);
    return stats_path;
}

int main(int argc, char** argv) {
    if (argc < 2) die("usage: online_pfp_lab scan|types|keys ...");
    std::string mode = argv[1];
    if (mode == "scan" && argc == 6) {
        cmd_scan(argv[2], argv[3], argv[4], argv[5]); return 0;
    }
    if (mode == "types" && argc >= 8) {
        // types RAW STARTS OUTDIR GRANT TARGET STATS [--write-columns] [--dump-keys PATH]
        bool wc = false, wm = false; std::string dump;
        for (int i = 8; i < argc; ++i) {
            std::string a = argv[i];
            if (a == "--write-columns") wc = true;
            else if (a == "--write-meta") wm = true;
            else if (a == "--dump-keys" && i + 1 < argc) dump = argv[++i];
            else die("unknown types option " + a);
        }
        cmd_types(argv[2], argv[3], argv[4], std::strtoull(argv[5], nullptr, 10),
                  std::strtoull(argv[6], nullptr, 10), wc, wm, dump, argv[7]);
        return 0;
    }
    if (mode == "keys" && argc >= 8) {
        // keys RAW VOCAB REFS TARGET ROOT_OUT STATS [--dump-keys PATH] [--no-digest]
        std::string dump, meta; bool digest = true;
        for (int i = 8; i < argc; ++i) {
            std::string a = argv[i];
            if (a == "--dump-keys" && i + 1 < argc) dump = argv[++i];
            else if (a == "--meta" && i + 1 < argc) meta = argv[++i];
            else if (a == "--no-digest") digest = false;
            else die("unknown keys option " + a);
        }
        cmd_keys(argv[2], argv[3], argv[4], meta, std::strtoull(argv[5], nullptr, 10),
                 argv[6], dump, digest, argv[7]);
        return 0;
    }
    die("bad arguments");
}
