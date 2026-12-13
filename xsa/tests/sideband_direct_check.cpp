// Direct, independent checker for the pfp_rows-emitted LCP context sideband.
//
//   sideband_direct_check RAW MAP BANDS_JSON ROWS_GLOB SIDEBAND_GLOB
//
// For every public 12-byte row it reconstructs the shard-local prefix from the
// sideband header + payload, compares it to the raw corpus at the row's exact
// position, verifies the h field against the previous global row's prefix, and
// computes the (prefix, rem, avail, doc) tuple the context builder would feed.
// A second feed digest is computed straight from the raw path; equality plus
// the per-row byte comparison is the direct-feed proof. No production code is
// linked here: this is an independent decoder of XSBAND01 and XSEP v1.
#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <regex>
#include <string>
#include <vector>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

namespace {
using U = uint64_t;
[[noreturn]] void die(const std::string& s) { std::fprintf(stderr, "SIDEBAND_CHECK_FAIL %s\n", s.c_str()); std::exit(1); }
void need(bool ok, const std::string& s) { if (!ok) die(s); }
U u64(const uint8_t* p) { U v; std::memcpy(&v, p, 8); return v; }
uint32_t u32(const uint8_t* p) { uint32_t v; std::memcpy(&v, p, 4); return v; }

struct Mapped {
    int fd = -1; size_t len = 0; const uint8_t* p = nullptr;
    explicit Mapped(const char* path) {
        fd = ::open(path, O_RDONLY | O_CLOEXEC); need(fd >= 0, std::string("open ") + path);
        struct stat st{}; need(::fstat(fd, &st) == 0, "fstat"); len = size_t(st.st_size);
        if (len) { void* m = ::mmap(nullptr, len, PROT_READ, MAP_PRIVATE, fd, 0); need(m != MAP_FAILED, "mmap"); p = (const uint8_t*)m; }
    }
    ~Mapped() { if (p) ::munmap((void*)p, len); if (fd >= 0) ::close(fd); }
};

struct Docs {
    std::vector<U> starts; // includes the exclusive text end
    std::vector<uint32_t> pages;
    static constexpr U PAGE = 16384;
    explicit Docs(const char* map_dir, U n) {
        const std::string path = std::string(map_dir) + "/seps.bin";
        Mapped m(path.c_str());
        need(m.len >= 48 && !std::memcmp(m.p, "XSEP", 4), "not an XSEP v1 map");
        need(u32(m.p + 4) == 1, "XSEP version");
        const U stride = u32(m.p + 12), docs = u64(m.p + 16), anchors = u64(m.p + 32);
        need(stride > 0 && stride <= 4096 && docs > 0, "XSEP header");
        need(anchors == (docs + stride - 1) / stride, "XSEP anchors");
        need(m.len == 48 + 4 * docs + 8 * anchors, "XSEP length");
        need(u64(m.p + 40) == 0, "XSEP base");
        const uint8_t* deltas = m.p + 48;
        starts.reserve(docs + 1);
        U at = 0;
        for (U i = 0; i < docs; ++i) {
            at += u32(deltas + 4 * i);
            if (at >= n) break; // the builder resolves only starts inside the text
            starts.push_back(at);
        }
        need(!starts.empty() && starts.front() == 0, "document map must start at zero");
        U doc = 0;
        for (U base = 0; base < n; base += PAGE) {
            while (doc + 1 < starts.size() && starts[doc + 1] <= base) ++doc;
            pages.push_back(uint32_t(doc));
        }
        pages.push_back(uint32_t(starts.size() - 1));
        starts.push_back(n);
    }
    std::pair<uint32_t, U> at(U p) const {
        const U page = p / PAGE;
        const U lo = pages[page], hi = pages[page + 1];
        const U doc = lo + U(std::upper_bound(starts.begin() + lo + 1, starts.begin() + hi + 1, p) - (starts.begin() + lo + 1));
        return {uint32_t(doc), starts[doc + 1] - p};
    }
};

// Two independent 64-bit accumulators over the exact feed tuple. The per-row
// memcmp is the proof; the digests make the proof comparable between runs.
struct FeedHash {
    U a = 1469598103934665603ULL, b = 0x9e3779b97f4a7c15ULL;
    void byte(uint8_t v) {
        a ^= v; a *= 1099511628211ULL;
        b ^= U(v) + 0x9e3779b97f4a7c15ULL + (b << 6) + (b >> 2); b *= 0x100000001b3ULL;
    }
    void num(U v) { for (int i = 0; i < 8; ++i) byte(uint8_t(v >> (8 * i))); }
    void feed(U p, const uint8_t* prefix, U m, U rem, U avail, uint32_t doc) {
        num(p); byte(uint8_t(m)); for (U i = 0; i < m; ++i) byte(prefix[i]);
        num(rem); num(avail); num(doc);
    }
};

struct SidebandIn {
    Mapped file;
    size_t at = 0;
    explicit SidebandIn(const char* path) : file(path) {}
    void read(uint8_t* out, size_t n) {
        need(at + n <= file.len, "sideband payload underrun");
        if (n) std::memcpy(out, file.p + at, n);
        at += n;
    }
    bool empty() const { return at == file.len; }
};

std::string path_for(const std::string& glob, U k) {
    need(glob.find('%') != std::string::npos, "path glob needs %d");
    char buf[4096];
    int n = std::snprintf(buf, sizeof buf, glob.c_str(), unsigned(k));
    need(n > 0 && size_t(n) < sizeof buf, "path glob too long");
    return buf;
}
} // namespace

int main(int argc, char** argv) {
    need(argc == 6, "usage: sideband_direct_check RAW MAP BANDS_JSON ROWS_GLOB SIDEBAND_GLOB");
    Mapped raw(argv[1]);
    const U n = raw.len;
    Docs docs(argv[2], n);
    Mapped manifest(argv[3]);
    const std::string text((const char*)manifest.p, manifest.len);
    const std::regex group_re("\\\"first_row\\\":([0-9]+),\\\"rows\\\":([0-9]+)");
    std::vector<std::pair<U, U>> groups; // first_row, rows
    for (std::sregex_iterator i(text.begin(), text.end(), group_re), end; i != end; ++i)
        groups.push_back({std::stoull((*i)[1]), std::stoull((*i)[2])});
    need(!groups.empty(), "no groups in band manifest");

    U total_rows = 0, total_payload = 0, end_rows = 0, shard_first = 0, doc_boundary = 0, doc_start = 0;
    std::array<uint8_t, 9> previous{}; U previous_len = 0;
    FeedHash side_hash, direct_hash;
    for (size_t g = 0; g < groups.size(); ++g) {
        const auto [first_row, count] = groups[g];
        const std::string row_path = path_for(argv[4], g), side_path = path_for(argv[5], g);
        Mapped rows(row_path.c_str());
        need(rows.len == count * 12, "row file size != manifest group rows for shard " + std::to_string(g));
        SidebandIn side(side_path.c_str());
        uint8_t header[32];
        side.read(header, sizeof header);
        need(!std::memcmp(header, "XSBAND01", 8), "bad sideband magic in shard " + std::to_string(g));
        need(header[18] == 0, "document-elided sideband is not in this gate (flags must be need9)");
        need(header[8] <= 9, "sideband carry length");
        need(header[8] == previous_len && !std::memcmp(header + 9, previous.data(), previous_len),
             "shard header carry does not match previous global row at shard " + std::to_string(g));
        std::array<uint8_t, 9> carry{}; U carry_len = header[8];
        std::memcpy(carry.data(), header + 9, carry_len);
        for (U i = 0; i < count; ++i) {
            const uint8_t* r = rows.p + i * 12;
            const U p = u32(r) | (U((u32(r + 8) >> 9) & 2047) << 32);
            const U h = u32(r + 4) | (U((u32(r + 8) >> 20) & 2047) << 32);
            need(p <= n, "row position beyond corpus");
            const U m = std::min<U>(n - p, 9), shared = std::min<U>(h, m), need_bytes = m - shared;
            uint8_t payload[9];
            side.read(payload, need_bytes);
            need(shared <= carry_len, "LCP exceeds shard carry");
            std::array<uint8_t, 9> prefix{};
            if (shared) std::memcpy(prefix.data(), carry.data(), shared);
            if (need_bytes) std::memcpy(prefix.data() + shared, payload, need_bytes);
            if (m && std::memcmp(prefix.data(), raw.p + p, m)) {
                char detail[256];
                std::snprintf(detail, sizeof detail,
                              "shard=%zu row=%llu p=%llu h=%llu m=%llu shared=%llu: reconstructed prefix != raw",
                              g, (unsigned long long)i, (unsigned long long)p, (unsigned long long)h,
                              (unsigned long long)m, (unsigned long long)shared);
                die(detail);
            }
            U lcp = 0;
            while (lcp < m && lcp < carry_len && carry[lcp] == prefix[lcp]) ++lcp;
            need(lcp == shared, "row h does not match previous-prefix LCP at shard " + std::to_string(g) +
                                 " row " + std::to_string(i));
            const U rem = n - p;
            const auto [doc, avail] = rem == 0 ? std::pair<uint32_t, U>{0, ~U(0)} : docs.at(p);
            side_hash.feed(p, prefix.data(), m, rem, avail, doc);
            direct_hash.feed(p, raw.p + p, m, rem, avail, doc);
            if (rem == 0) ++end_rows;
            if (rem && avail <= 8) ++doc_boundary;
            if (rem && doc < docs.starts.size() - 1 && docs.starts[doc] == p) ++doc_start;
            carry = prefix; carry_len = m;
            ++total_rows;
        }
        need(side.empty(), "unconsumed sideband payload in shard " + std::to_string(g));
        total_payload += side.at - 32;
        ++shard_first;
        previous = carry; previous_len = carry_len;
        (void)first_row;
    }
    need(total_rows == n + 1, "checked rows != n+1");
    need(shard_first == groups.size(), "shard-first coverage");
    need(side_hash.a == direct_hash.a && side_hash.b == direct_hash.b, "feed digest mismatch");
    std::printf("SIDEBAND_DIRECT_OK shards=%zu rows=%llu payload_bytes=%llu end_rows=%llu shard_first=%llu "
                "doc_boundary=%llu doc_start=%llu feed_a=%016llx feed_b=%016llx\n",
                groups.size(), (unsigned long long)total_rows, (unsigned long long)total_payload,
                (unsigned long long)end_rows, (unsigned long long)shard_first,
                (unsigned long long)doc_boundary, (unsigned long long)doc_start,
                (unsigned long long)side_hash.a, (unsigned long long)side_hash.b);
    return 0;
}