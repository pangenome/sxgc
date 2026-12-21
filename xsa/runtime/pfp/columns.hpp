#pragma once
// Versioned compact PFP columns: packed ID tape (width(k)), compact type
// metadata (terminal id + packed width(n)/frequency(m)) and packed inverse
// (width(m)). Every file starts with a 64-byte magic header so a legacy
// headerless column is refused by name instead of mis-decoded.
#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <string>
#include <vector>
#include <unistd.h>
#include <fcntl.h>

namespace xsacol {
using U = std::uint64_t;
constexpr U HEADER = 64;
constexpr char TYPE_MAGIC[9] = "XSCTYP01";
constexpr char IDS_MAGIC[9]  = "XSCIDS01";
constexpr char INV_MAGIC[9]  = "XSCINV01";

inline unsigned col_width(U max_value) {
    if (max_value <= 0xffULL) return 1;
    if (max_value <= 0xffffULL) return 2;
    if (max_value <= 0xffffffffULL) return 4;
    if (max_value <= ((1ULL << 40) - 1)) return 5;
    return 8;
}
inline bool legal_width(unsigned w) { return w == 1 || w == 2 || w == 4 || w == 5 || w == 8; }
inline U load(const uint8_t* p, unsigned w) {
    // Fixed-width cases inline as single loads; other widths keep the exact
    // little-endian byte copy for rare page-crossing fragments.
    switch (w) {
        case 1: return *p;
        case 2: { uint16_t v; std::memcpy(&v, p, 2); return v; }
        case 4: { uint32_t v; std::memcpy(&v, p, 4); return v; }
        case 5: { U v = 0; std::memcpy(&v, p, 5); return v; }
        case 8: { U v; std::memcpy(&v, p, 8); return v; }
        default: { U v = 0; std::memcpy(&v, p, w); return v; }
    }
}
inline void store(uint8_t* p, U v, unsigned w) {
    switch (w) {
        case 1: *p = uint8_t(v); return;
        case 2: { uint16_t x = uint16_t(v); std::memcpy(p, &x, 2); return; }
        case 4: { uint32_t x = uint32_t(v); std::memcpy(p, &x, 4); return; }
        case 5: std::memcpy(p, &v, 5); return;
        case 8: std::memcpy(p, &v, 8); return;
        default: std::memcpy(p, &v, w); return;
    }
}
inline U load64(const uint8_t* p) { U v; std::memcpy(&v, p, 8); return v; }
inline void store64(uint8_t* p, U v) { std::memcpy(p, &v, 8); }

inline bool pwrite_all(int fd, U pos, const void* src, U len) {
    const uint8_t* p = static_cast<const uint8_t*>(src);
    while (len) {
        U take = std::min<U>(len, 1 << 26);
        ssize_t z = ::pwrite(fd, p, take, off_t(pos));
        if (z < 0 && errno == EINTR) continue;
        if (z <= 0) return false;
        pos += U(z); p += z; len -= U(z);
    }
    return true;
}
inline bool pread_all(int fd, U pos, void* dst, U len) {
    uint8_t* p = static_cast<uint8_t*>(dst);
    while (len) {
        U take = std::min<U>(len, 1 << 26);
        ssize_t z = ::pread(fd, p, take, off_t(pos));
        if (z < 0 && errno == EINTR) continue;
        if (z <= 0) return false;
        pos += U(z); p += z; len -= U(z);
    }
    return true;
}

inline void ids_header(uint8_t* out, U m, U k, unsigned w) {
    std::memset(out, 0, HEADER);
    std::memcpy(out, IDS_MAGIC, 8);
    store64(out + 8, m); store64(out + 16, k); store64(out + 24, w);
}
inline bool parse_ids_header(const uint8_t* h, U& m, U& k, unsigned& w) {
    if (std::memcmp(h, IDS_MAGIC, 8) != 0) return false;
    m = load64(h + 8); k = load64(h + 16); w = unsigned(load64(h + 24));
    return legal_width(w) && m && k && w == col_width(k - 1);
}
inline void type_header(uint8_t* out, U k, U m, U n, U terminal, unsigned fw, unsigned sw) {
    std::memset(out, 0, HEADER);
    std::memcpy(out, TYPE_MAGIC, 8);
    store64(out + 8, k); store64(out + 16, m); store64(out + 24, n);
    store64(out + 32, terminal); store64(out + 40, fw); store64(out + 48, sw);
}
inline bool parse_type_header(const uint8_t* h, U& k, U& m, U& n, U& terminal, unsigned& fw, unsigned& sw) {
    if (std::memcmp(h, TYPE_MAGIC, 8) != 0) return false;
    k = load64(h + 8); m = load64(h + 16); n = load64(h + 24);
    terminal = load64(h + 32); fw = unsigned(load64(h + 40)); sw = unsigned(load64(h + 48));
    return k && m && n && terminal < k && legal_width(fw) && legal_width(sw)
        && fw == col_width(m) && sw == col_width(n);
}
inline void inv_header(uint8_t* out, U m, unsigned w) {
    std::memset(out, 0, HEADER);
    std::memcpy(out, INV_MAGIC, 8);
    store64(out + 8, m); store64(out + 16, w);
}
inline bool parse_inv_header(const uint8_t* h, U& m, unsigned& w) {
    if (std::memcmp(h, INV_MAGIC, 8) != 0) return false;
    m = load64(h + 8); w = unsigned(load64(h + 16));
    return m && legal_width(w) && w == col_width(m);
}
inline U type_size(U k, unsigned fw, unsigned sw) { return HEADER + k * (U(fw) + U(sw)); }
inline U ids_freq_offset() { return HEADER; }
inline U type_stride_offset(U k, unsigned fw) { return HEADER + k * U(fw); }

struct ChunkPacker {
    int fd;
    U base, next_id, end_id;
    unsigned w;
    std::vector<uint8_t> buf;
    ChunkPacker(int fd_, U base_, unsigned w_, U first, U end)
        : fd(fd_), base(base_), next_id(first), end_id(end), w(w_) { buf.reserve(1 << 20); }
    void put(U v) {
        uint8_t tmp[8];
        store(tmp, v, w);
        buf.insert(buf.end(), tmp, tmp + w);
        if (buf.size() >= (1 << 20)) flush();
    }
    void flush() {
        if (buf.empty()) return;
        U n = U(buf.size()) / w;
        if (!pwrite_all(fd, base + next_id * U(w), buf.data(), buf.size())) {
            std::perror("compact column write"); std::exit(1);
        }
        next_id += n; buf.clear();
    }
    void finish() { flush(); }
};

// Sequential packed scalar reader (buffered pread), for one forward pass.
struct SeqPacked {
    int fd;
    U offset, count, base = 0, loaded = 0;
    unsigned w;
    std::array<U, 1024> vals{};
    SeqPacked(int fd_, U offset_, U count_, unsigned w_) : fd(fd_), offset(offset_), count(count_), w(w_) {}
    void reload(U i) {
        base = i; loaded = std::min<U>(vals.size(), count - i);
        std::array<uint8_t, 1024 * 8> raw{};
        if (!pread_all(fd, offset + i * U(w), raw.data(), loaded * U(w))) {
            std::perror("compact column read"); std::exit(1);
        }
        for (U j = 0; j < loaded; ++j) vals[size_t(j)] = load(raw.data() + j * w, w);
    }
    U get(U i) {
        if (i < base || i >= base + loaded) reload(i);
        return vals[size_t(i - base)];
    }
};
} // namespace xsacol
