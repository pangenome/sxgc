// Builder-independent byte row43 oracle: libdivsufsort + Kasai, then the
// exact production row wire.  This intentionally knows nothing about PFP,
// phrases, parse ranks, lift, postings, or the container writer.
#include <openssl/sha.h>
#include <algorithm>
#include <array>
#include <cerrno>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>
#include <divsufsort.h>

namespace {
struct Row { uint32_t p, h, tag; };
static_assert(sizeof(Row) == 12);

[[noreturn]] void die(const char* what) {
    std::fprintf(stderr, "row43_oracle: %s\n", what);
    std::exit(1);
}

Row row(uint64_t p, uint64_t h, unsigned b) {
    if (p >= (uint64_t(1) << 43) || h >= (uint64_t(1) << 43) || b > 256)
        die("row43 extent");
    return {uint32_t(p), uint32_t(h),
            0x80000000u | (uint32_t(h >> 32) << 20) | (uint32_t(p >> 32) << 9) | b};
}

struct Digest {
    SHA256_CTX ctx{};
    std::array<unsigned char, SHA256_DIGEST_LENGTH> bytes{};
    Digest() { if (!SHA256_Init(&ctx)) die("SHA256_Init"); }
    void add(const void* p, size_t n) {
        if (n && !SHA256_Update(&ctx, p, n)) die("SHA256_Update");
    }
    void finish() {
        if (!SHA256_Final(bytes.data(), &ctx)) die("SHA256_Final");
    }
    std::string hex() const {
        static constexpr char d[] = "0123456789abcdef";
        std::string s;
        s.reserve(bytes.size() * 2);
        for (unsigned char b : bytes) { s.push_back(d[b >> 4]); s.push_back(d[b & 15]); }
        return s;
    }
};
}

int main(int argc, char** argv) {
    const char* output = nullptr;
    if (argc == 4 && std::string(argv[2]) == "--rows") output = argv[3];
    else if (argc != 2) {
        std::fprintf(stderr, "usage: row43_oracle RAW [--rows ROW43_FILE]\n");
        return 2;
    }
    std::ifstream in(argv[1], std::ios::binary);
    if (!in) die("cannot open RAW");
    std::vector<uint8_t> text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    if (text.empty()) die("empty RAW");
    if (text.size() > uint64_t(INT32_MAX)) die("fixture exceeds 32-bit divsufsort extent");
    const uint64_t n = text.size();
    std::vector<saidx_t> sa(n), rank(n), adjacent(n);
    if (divsufsort(reinterpret_cast<const sauchar_t*>(text.data()), sa.data(), saidx_t(n)) != 0)
        die("divsufsort failed");
    for (uint64_t i = 0; i < n; ++i) rank[sa[i]] = saidx_t(i);
    // Kasai: adjacent[i] = LCP(SA[i], SA[i-1]); adjacent[0] has no left pair.
    for (uint64_t p = 0, h = 0; p < n; ++p) {
        const uint64_t r = rank[p];
        if (!r) { h = 0; continue; }
        const uint64_t q = sa[r - 1];
        while (p + h < n && q + h < n && text[p + h] == text[q + h]) ++h;
        adjacent[r] = saidx_t(h);
        if (h) --h;
    }
    FILE* out = nullptr;
    if (output) {
        out = std::fopen(output, "wb");
        if (!out) die("cannot create row output");
    }
    Digest digest;
    auto emit = [&](Row r) {
        digest.add(&r, sizeof(r));
        if (out && std::fwrite(&r, sizeof(r), 1, out) != 1) die("short row write");
    };
    // The unique empty suffix is production row zero, not a libdivsufsort SA entry.
    emit(row(n, 0, text.back()));
    for (uint64_t i = 0; i < n; ++i) {
        const uint64_t p = sa[i];
        emit(row(p, i ? uint64_t(adjacent[i]) : 0, p ? text[p - 1] : 256));
    }
    if (out && std::fclose(out)) die("close row output");
    digest.finish();
    std::printf("rows=%" PRIu64 " row_bytes=%" PRIu64 " sha256=%s\n",
                n + 1, 12 * (n + 1), digest.hex().c_str());
    return 0;
}
