#pragma once
// W28/W29 private lexical-superband vertical slice.
//
// A lexical superband is a contiguous complete-finite-key interval
// [key_lo,key_hi) closed under equal complete finite keys.  W29 adds
// non-prefix (middle) intervals that consume the previous superband's exact
// boundary state and ROWGRP01 v2 GroupCarry at row_base/run_base, produce an
// exact exit state, and detect end_boundary (fresh vs continued open run) from
// the boundary key groups.  This header builds the manifest v2 / boundary
// schema and an exact local rawview::View surface over the sparse global
// occurrence/head-rank groups needed by the selected descriptors.  It uses the
// input columns only (no global View scratch and no global Route or postings).
// The public/default path never includes this file.
#ifndef PFP_LEXICAL_SUPERBAND
#error "lexical_superband.hpp is private to the gated PFP_LEXICAL_SUPERBAND prototype"
#endif

#include "raw_rank_view64.hpp"
#ifdef PFP_SHAPE_RADIX_DIRECTORY
#include "shape_radix_directory.hpp"
#endif
#ifdef PFP_RANK_METADATA_CACHE
#include "occurrence_rank_cache.hpp"
#endif
#include <algorithm>
#include <array>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <cstring>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace superband {
using rawview::U;
using rawview::Big;
using rawview::need;
using rawview::refuse;
using rawview::divup;

struct MapFile {
    int fd = -1;
    void* ptr = MAP_FAILED;
    size_t size = 0;
    MapFile() = default;
    MapFile(const MapFile&) = delete;
    MapFile& operator=(const MapFile&) = delete;
    ~MapFile() { drop(); }
    void drop() {
        if (ptr != MAP_FAILED) { ::munmap(ptr, size); ptr = MAP_FAILED; size = 0; }
        if (fd >= 0) { ::close(fd); fd = -1; }
    }
    void open(const std::string& path, const char* what) {
        fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        struct stat st {};
        need(fd >= 0 && ::fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0, what);
        size = size_t(st.st_size);
        ptr = ::mmap(nullptr, size, PROT_READ, MAP_PRIVATE, fd, 0);
        need(ptr != MAP_FAILED, what);
        ::close(fd); fd = -1;
    }
    const uint8_t* bytes() const { return static_cast<const uint8_t*>(ptr); }
};

inline int key_cmp(const uint8_t* a, U alen, const uint8_t* b, U blen) {
    const U common = std::min(alen, blen);
    int c = common ? std::memcmp(a, b, size_t(common)) : 0;
    if (c) return c < 0 ? -1 : 1;
    return alen < blen ? -1 : (alen > blen ? 1 : 0);
}

inline uint64_t fnv64(const uint8_t* p, U len) {
    uint64_t h = 1469598103934665603ull;
    for (U i = 0; i < len; ++i) { h ^= p[i]; h *= 1099511628211ull; }
    return h;
}

inline std::string hex_prefix(const std::vector<uint8_t>& v, size_t cap = 64) {
    static const char* d = "0123456789abcdef";
    std::string s;
    const size_t take = std::min<size_t>(v.size(), cap);
    for (size_t i = 0; i < take; ++i) { s.push_back(d[v[i] >> 4]); s.push_back(d[v[i] & 15]); }
    return s;
}

inline std::vector<uint8_t> parse_hex(const std::string& s) {
    need(!(s.size() % 2), "superband key bound hex length");
    auto nib = [](char c) -> unsigned {
        if (c >= '0' && c <= '9') return unsigned(c - '0');
        if (c >= 'a' && c <= 'f') return unsigned(c - 'a' + 10);
        if (c >= 'A' && c <= 'F') return unsigned(c - 'A' + 10);
        refuse("superband key bound hex digit");
    };
    std::vector<uint8_t> out;
    for (size_t i = 0; i < s.size(); i += 2) out.push_back(uint8_t((nib(s[i]) << 4) | nib(s[i + 1])));
    return out;
}

struct TypeSel {
    U id = 0, head = 0, freq = 0, payload_off = 0, word_len = 0, width = 0;
    U selected_offsets = 0;
};

struct RankRec {
    U rank = 0;
    U ordinal = 0;
    U pos = 0;
    U succ = 0;
    U type_id = 0;
    U group_head = 0, group_end = 0;
    U type_index = ~U(0);
    U sel_index = ~U(0);
    U plcp = 0;
    bool selected = false;
    bool plcp_known = false;
};

// Private W29 manifest v2 / boundary / carry schema.  Incompatible versions are
// refused by name, never guessed at.
static constexpr const char* MANIFEST_MAGIC = "XSBANDM2";
static constexpr U MANIFEST_VERSION = 2;
static constexpr U BOUNDARY_SCHEMA_VERSION = 2;
static constexpr const char* STATE_MAGIC = "XSBANDB2";
static constexpr U STATE_VERSION = 2;
static constexpr uint64_t CARRY_ROWGRP_MAGIC = 0x3130505247574f52ull;  // "ROWGRP01"
static constexpr uint64_t CARRY_ROWGRP_VERSION = 2;
static constexpr uint64_t CARRY_ROWLEDG_MAGIC = 0x314744454c574f52ull; // "ROWLEDG1"

[[noreturn]] inline void refuse_band(const std::string& msg) {
    std::fprintf(stderr, "lexical_superband refused: %s\n", msg.c_str());
    std::_Exit(75);
}
inline void require(bool ok, const std::string& msg) { if (!ok) refuse_band(msg); }
inline void require(bool ok, const char* msg) { if (!ok) refuse_band(msg); }

// The production ROWGRP01 v2 GroupCarry header and its exact sampling/sweep
// arrays.  A middle superband consumes this state at row_base/run_base and the
// production writer produces its exit state.
struct CarryHeader {
    uint64_t magic = 0, version = 0, n = 0, row_base = 0, run_base = 0, prev = 0;
    bool open = false, boundary_fresh = false, first = false;
    uint64_t c = 0, len = 0, h = 0, t = 0, top = 0, interior = 0;
    int64_t m = 0;
    int32_t p = -1;
    uint64_t p_sa_last = 0, previous_interior = 0, idx_row = 0, fixes_count = 0;
    std::array<uint64_t, 256> occ{}, cum{}, lastSample{}, lastSampleOcc{}, sample_group{};
    std::vector<std::array<uint64_t, 4>> fixes;
};

inline std::vector<uint64_t> read_u64_file(const std::string& path, const char* what) {
    int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    require(fd >= 0, std::string(what) + " open " + path + ": " + std::strerror(errno));
    struct stat st {};
    require(::fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_size >= 0,
            std::string(what) + " stat " + path);
    require(uint64_t(st.st_size) % 8 == 0, std::string(what) + " size is not u64-aligned: " + path);
    std::vector<uint64_t> w(size_t(st.st_size) / 8);
    size_t at = 0;
    while (at < w.size() * 8) {
        ssize_t z = ::read(fd, reinterpret_cast<uint8_t*>(w.data()) + at, w.size() * 8 - at);
        if (z < 0 && errno == EINTR) continue;
        require(z > 0, std::string(what) + " short read " + path);
        at += size_t(z);
    }
    char extra = 0;
    ssize_t more = ::read(fd, &extra, 1);
    require(more == 0, std::string(what) + " trailing bytes " + path);
    ::close(fd);
    return w;
}

inline CarryHeader load_carry_header(const std::string& path, bool allow_terminal = false) {
    const std::vector<uint64_t> w = read_u64_file(path, "row-range carry");
    require(w.size() >= 21, "row-range carry " + path + " is shorter than its header");
    const uint64_t magic = w[0], version = w[1];
    if (magic == CARRY_ROWLEDG_MAGIC)
        refuse_band("row-range repair-ledger carry ROWLEDG1 v" + std::to_string(version) +
                    " is incompatible with the lexical-superband boundary stitch; ROWGRP01 v2 is required (" + path + ")");
    require(magic == CARRY_ROWGRP_MAGIC,
            "row-range carry magic " + std::to_string(magic) + " is incompatible; expected ROWGRP01 v2 (" + path + ")");
    require(version == CARRY_ROWGRP_VERSION,
            "row-range carry version " + std::to_string(version) +
            " is incompatible; this boundary stitch reads ROWGRP01 version " +
            std::to_string(CARRY_ROWGRP_VERSION) + " (" + path + ")");
    CarryHeader g;
    g.magic = magic; g.version = version;
    g.n = w[2]; g.row_base = w[3]; g.run_base = w[4]; g.prev = w[5];
    g.open = w[6] != 0; g.c = w[7];
    g.len = w[8]; g.h = w[9]; g.t = w[10]; g.top = w[11]; g.interior = w[12];
    g.first = w[13] != 0; g.m = int64_t(w[14]); g.p = int32_t(int64_t(w[15]));
    g.p_sa_last = w[16]; g.previous_interior = w[17]; g.idx_row = w[18];
    g.fixes_count = w[19]; g.boundary_fresh = w[20] != 0;
    require(w.size() >= 21 + 8 * 256, "row-range carry length " + std::to_string(w.size()) +
            " is shorter than the header and eight arrays (" + path + ")");
    require(g.fixes_count <= (w.size() - 21 - 8 * 256) / 4 + 1, "row-range carry fix count extent " + path);
    const size_t expect = 21 + 8 * 256 + 4 * size_t(g.fixes_count);
    require(w.size() == expect,
            "row-range carry length " + std::to_string(w.size()) + " is not " +
            std::to_string(expect) + " words for " + std::to_string(g.fixes_count) + " m13 repairs (" + path + ")");
    size_t at = 21;
    auto take = [&](std::array<uint64_t, 256>& a) { for (auto& v : a) v = w[at++]; };
    at += 3 * 256; // rr_len/rr_pos/rr_act are sweep-local checks
    take(g.occ); take(g.cum); take(g.lastSample); take(g.lastSampleOcc); take(g.sample_group);
    for (uint64_t k = 0; k < g.fixes_count; ++k) {
        g.fixes.push_back({w[at], w[at + 1], w[at + 2], w[at + 3]});
        at += 4;
    }
    require(at == w.size(), "row-range carry parser extent " + path);
    require(g.open == (g.len != 0), "row-range carry " + path + " declares open=" +
            std::to_string(int(g.open)) + " with a run of " + std::to_string(g.len) + " rows");
    if (!allow_terminal)
        require(!(g.boundary_fresh && g.open),
                "row-range carry " + path + " claims a fresh run boundary AND an open run");
    return g;
}

struct BoundaryInput {
    bool have_prev = false;
    std::string prev_magic;
    U prev_version = 0;
    std::vector<uint8_t> prev_key_lo, prev_key_hi;
    std::vector<uint8_t> prev_first_included_key, prev_last_included_key;
    std::vector<uint8_t> prev_first_excluded_key, prev_last_excluded_left_key;
    U prev_row_base = 0, prev_rows = 0, prev_descriptor_rows = 0;
    U prev_first_included_type = ~U(0), prev_first_included_off = 0;
    U prev_last_included_type = ~U(0), prev_last_included_off = 0;
    U prev_first_excluded_type = ~U(0), prev_first_excluded_off = 0;
    U prev_last_excluded_left_type = ~U(0), prev_last_excluded_left_off = 0;
    U prev_last_row_pred = 0;
    bool have_prev_end = false;
    bool prev_end_continue = false;
    bool have_carry = false;
    CarryHeader carry;
};

struct GroupDesc {
    U type_id = 0, off = 0, head = 0, freq = 0;
};

struct Manifest {
    U n = 0, m = 0, k = 0, terminal_type = 0;
    U schema_version = BOUNDARY_SCHEMA_VERSION;
    std::string key_lo_hex;
    std::string key_hi_hex;
    U row_base = 0, rows = 0, run_base = 0, row_end = 0;
    bool row0_included = false;
    U descriptor_count = 0, descriptor_rows = 0;
    U type_count = 0, type_lo = ~U(0), type_hi = 0;
    U rank_lo = ~U(0), rank_hi = 0, rank_count = 0;
    U head_group_count = 0;
    U excluded_descriptors = 0, excluded_rows = 0;
    U excluded_left_descriptors = 0, excluded_left_rows = 0;
    U excluded_right_descriptors = 0, excluded_right_rows = 0;
    U rows_before = 0, rows_after = 0;
    U total_descriptors = 0, total_rows = 0;
    bool closure_ok = false, equal_split = false;
    bool have_left_excluded = false, have_right_excluded = false;
    bool left_strict = false, right_strict = false;
    std::vector<uint8_t> left_included_key, last_included_key, first_excluded_key, last_excluded_left_key;
    std::vector<uint8_t> first_included_key;
    std::array<U, 256> radix_descriptors{}, radix_rows{};
    U first_included_type = ~U(0), first_included_off = 0;
    U last_included_type = ~U(0), last_included_off = 0;
    U first_excluded_type = ~U(0), first_excluded_off = 0;
    U last_excluded_left_type = ~U(0), last_excluded_left_off = 0;
    U row0_p = 0, row0_h = 0, row0_b = 0;
    U metadata_bytes = 0;
    // W29 boundary / entry / exit state.
    bool have_first_row = false, have_last_row = false, have_next_row = false;
    U first_descriptor_row_pred = 0, last_row_pred = 0, next_first_pred = 0;
    bool end_continue = false;
    std::string end_boundary = "pending";
    bool prev_present = false, carry_in_present = false;
    std::string prev_magic;
    U prev_version = 0, prev_row_base = 0, prev_rows = 0, prev_run_base = 0;
    bool entry_continuation_ok = false, entry_first_key_ok = false, entry_last_key_ok = false;
    U carry_in_magic = 0, carry_in_version = 0, carry_in_n = 0;
    U carry_in_row_base = 0, carry_in_run_base = 0, carry_in_prev = 0, carry_in_idx_row = 0;
    bool carry_in_open = false, carry_in_boundary_fresh = false;
    U carry_in_code = 0, carry_in_len = 0, carry_in_h = 0, carry_in_t = 0;
    U carry_in_top = 0, carry_in_interior = 0, carry_in_fixes = 0;
    bool carry_in_consumed = false;
    std::string selection_mode = "scan";
};

// W33 precomputed selection produced by the shared multi-band selector pass.
// It carries the exact manifest fields and selected type list for one band so
// SuperbandView can skip the per-band vocab/phrases.ref scan.  The left/right
// boundary keys and groups are derived from adjacent bands of the same
// complete interval partition.
struct SelectionInput {
    bool valid = false;
    std::vector<uint8_t> key_lo, key_hi;
    Manifest mf;
    std::vector<TypeSel> types;
    std::vector<GroupDesc> min_group, max_group, first_exc_group;
    U scanned_shapes = 0, scanned_types = 0, scanned_bytes = 0;
};

// Binary selection file shared by the multi-band selector and the per-band
// emit lab: exact manifest/type/group data for one band, no scan required.
static constexpr const char* SELECTION_MAGIC = "XSBANDS1";
static constexpr U SELECTION_VERSION = 1;
// Private W39 delta/varint selection storage: same exact manifest header and
// group records, with per-type records encoded as unsigned delta varints
// (id, head, payload offset deltas; freq, word_len, selected_offsets raw) and
// width derived exactly from word_len/terminal_type.  XSBANDS1 remains the
// default; both formats decode to the identical SelectionInput.
static constexpr const char* SELECTION_COMPACT_MAGIC = "XSBANDS2";
static constexpr U SELECTION_COMPACT_VERSION = 1;

inline void selection_write_all(int fd, const void* p, size_t n, const char* what) {
    const uint8_t* b = static_cast<const uint8_t*>(p);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::write(fd, b + at, n - at);
        if (z < 0 && errno == EINTR) continue;
        require(z > 0, std::string("selection write ") + what);
        at += size_t(z);
    }
}
inline void selection_read_all(int fd, void* p, size_t n, const char* what) {
    uint8_t* b = static_cast<uint8_t*>(p);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::read(fd, b + at, n - at);
        if (z < 0 && errno == EINTR) continue;
        require(z > 0, std::string("selection read ") + what);
        at += size_t(z);
    }
}
struct SelectionWriter {
    int fd = -1;
    std::string what;
    std::vector<uint8_t> buf;
    U off = 0;
    SelectionWriter(int f, size_t cap = (1u << 20)) : fd(f), buf(cap), off(0) {}
    void raw(const void* p, size_t n) {
        const uint8_t* b = static_cast<const uint8_t*>(p);
        size_t at = 0;
        while (at < n) {
            if (off == buf.size()) flush();
            const size_t take = std::min(n - at, buf.size() - size_t(off));
            std::memcpy(buf.data() + off, b + at, take);
            off += take; at += take;
        }
    }
    void flush() {
        if (!off) return;
        selection_write_all(fd, buf.data(), size_t(off), what.c_str());
        off = 0;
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
};
struct SelectionReader {
    int fd = -1;
    std::string what;
    std::vector<uint8_t> buf;
    size_t bpos = 0, blen = 0;
    bool eof = false;
    SelectionReader(int f, size_t cap = (1u << 20)) : fd(f), buf(cap) {}
    void fill() {
        for (;;) {
            const ssize_t z = ::read(fd, buf.data(), buf.size());
            if (z < 0 && errno == EINTR) continue;
            require(z >= 0, "selection read " + what);
            bpos = 0; blen = size_t(z); eof = (z == 0);
            return;
        }
    }
    void raw(void* p, size_t n) {
        uint8_t* b = static_cast<uint8_t*>(p);
        size_t at = 0;
        while (at < n) {
            if (bpos == blen) {
                fill();
                require(!eof, "selection short read " + what);
            }
            const size_t take = std::min(n - at, blen - bpos);
            std::memcpy(b + at, buf.data() + bpos, take);
            bpos += take; at += take;
        }
    }
    U get() { U v = 0; raw(&v, 8); return v; }
    U get_varint() {
        U v = 0;
        unsigned shift = 0;
        for (unsigned i = 0; i < 10; ++i) {
            if (bpos == blen) {
                fill();
                require(!eof, "selection short read " + what);
            }
            const uint8_t b = buf[bpos++];
            const U part = U(b & 0x7fu);
            if (shift == 63) require(part <= 1, "selection varint overflow");
            v |= part << shift;
            if (!(b & 0x80u)) return v;
            shift += 7;
        }
        require(false, "selection varint overflow");
        return 0;
    }
    std::vector<uint8_t> get_vec() {
        const U n = get();
        require(n <= (U(1) << 20), "selection key bytes extent");
        std::vector<uint8_t> v(static_cast<size_t>(n));
        if (n) raw(v.data(), v.size());
        return v;
    }
};
inline void selection_write_header_body(SelectionWriter& w, const SelectionInput& in,
                                        U type_count) {
    const Manifest& m = in.mf;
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
    w.put_vec(in.key_lo); w.put_vec(in.key_hi);
    w.put_vec(m.first_included_key); w.put_vec(m.last_included_key);
    w.put_vec(m.last_excluded_left_key); w.put_vec(m.first_excluded_key);
    w.put(m.metadata_bytes);
    w.put(in.scanned_shapes); w.put(in.scanned_types); w.put(in.scanned_bytes);
    for (unsigned b = 0; b < 256; ++b) w.put(m.radix_descriptors[b]);
    for (unsigned b = 0; b < 256; ++b) w.put(m.radix_rows[b]);
    auto put_group = [&](const std::vector<GroupDesc>& g) {
        w.put(g.size());
        for (const auto& d : g) { w.put(d.type_id); w.put(d.off); w.put(d.head); w.put(d.freq); }
    };
    put_group(in.min_group); put_group(in.max_group); put_group(in.first_exc_group);
    w.put(type_count);
}

inline void selection_read_header_body(SelectionReader& r, SelectionInput& in, U& type_count) {
    Manifest& m = in.mf;
    m.n = r.get(); m.m = r.get(); m.k = r.get(); m.terminal_type = r.get();
    m.row_base = r.get(); m.rows = r.get(); m.run_base = r.get(); m.row_end = r.get();
    m.rows_before = r.get(); m.rows_after = r.get();
    m.descriptor_count = r.get(); m.descriptor_rows = r.get();
    m.type_count = r.get(); m.type_lo = r.get(); m.type_hi = r.get();
    m.rank_lo = r.get(); m.rank_hi = r.get(); m.rank_count = r.get(); m.head_group_count = r.get();
    m.excluded_left_descriptors = r.get(); m.excluded_left_rows = r.get();
    m.excluded_right_descriptors = r.get(); m.excluded_right_rows = r.get();
    m.excluded_descriptors = r.get(); m.excluded_rows = r.get();
    m.total_descriptors = r.get(); m.total_rows = r.get();
    m.row0_included = r.get() != 0; m.row0_p = r.get(); m.row0_h = r.get(); m.row0_b = r.get();
    m.closure_ok = r.get() != 0; m.equal_split = r.get() != 0;
    m.left_strict = r.get() != 0; m.right_strict = r.get() != 0;
    m.have_left_excluded = r.get() != 0; m.have_right_excluded = r.get() != 0;
    m.first_included_type = r.get(); m.first_included_off = r.get();
    m.last_included_type = r.get(); m.last_included_off = r.get();
    m.last_excluded_left_type = r.get(); m.last_excluded_left_off = r.get();
    m.first_excluded_type = r.get(); m.first_excluded_off = r.get();
    in.key_lo = r.get_vec(); in.key_hi = r.get_vec();
    m.first_included_key = r.get_vec(); m.last_included_key = r.get_vec();
    m.last_excluded_left_key = r.get_vec(); m.first_excluded_key = r.get_vec();
    m.metadata_bytes = r.get();
    in.scanned_shapes = r.get(); in.scanned_types = r.get(); in.scanned_bytes = r.get();
    for (unsigned b = 0; b < 256; ++b) m.radix_descriptors[b] = r.get();
    for (unsigned b = 0; b < 256; ++b) m.radix_rows[b] = r.get();
    auto get_group = [&]() {
        std::vector<GroupDesc> g(static_cast<size_t>(r.get()));
        for (auto& d : g) { d.type_id = r.get(); d.off = r.get(); d.head = r.get(); d.freq = r.get(); }
        return g;
    };
    in.min_group = get_group(); in.max_group = get_group(); in.first_exc_group = get_group();
    type_count = r.get();
}

inline void selection_write_compact_types(SelectionWriter& w, const std::vector<TypeSel>& types) {
    U prev_id = 0, prev_head = 0, prev_po = 0;
    for (size_t i = 0; i < types.size(); ++i) {
        const TypeSel& t = types[i];
        require(t.id >= prev_id && t.head >= prev_head && t.payload_off >= prev_po &&
                t.freq > 0 && t.word_len > 0,
                "selection compact type fields");
        w.put_varint(t.id - prev_id);
        w.put_varint(t.head - prev_head);
        w.put_varint(t.freq);
        w.put_varint(t.payload_off - prev_po);
        w.put_varint(t.word_len);
        w.put_varint(t.selected_offsets);
        prev_id = t.id; prev_head = t.head; prev_po = t.payload_off;
    }
}

inline void save_selection_file(const std::string& path, const SelectionInput& in) {
    int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    require(fd >= 0, "create selection " + path + ": " + std::strerror(errno));
    SelectionWriter w(fd);
    w.what = path;
    w.raw(SELECTION_MAGIC, 8);
    w.put(SELECTION_VERSION);
    selection_write_header_body(w, in, in.types.size());
    for (const auto& t : in.types) {
        w.put(t.id); w.put(t.head); w.put(t.freq); w.put(t.payload_off);
        w.put(t.word_len); w.put(t.width); w.put(t.selected_offsets);
    }
    w.flush();
    ::fsync(fd);
    ::close(fd);
}

inline void save_selection_file_compact(const std::string& path, const SelectionInput& in) {
    int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    require(fd >= 0, "create selection " + path + ": " + std::strerror(errno));
    SelectionWriter w(fd);
    w.what = path;
    w.raw(SELECTION_COMPACT_MAGIC, 8);
    w.put(SELECTION_COMPACT_VERSION);
    selection_write_header_body(w, in, in.types.size());
    selection_write_compact_types(w, in.types);
    w.flush();
    ::fsync(fd);
    ::close(fd);
}

// Streamed compact writer from select-all's per-band TypeSel temp file: writes
// the exact manifest header and delta-varint types without materialising the
// whole band type list.
inline void save_selection_file_compact_from_temp(const std::string& path,
                                                  const SelectionInput& in,
                                                  const std::string& temp_path,
                                                  U type_count) {
    int tfd = ::open(temp_path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    require(tfd >= 0, "open selection type temp " + temp_path);
    struct stat st {};
    require(::fstat(tfd, &st) == 0 &&
            U(st.st_size) == type_count * sizeof(TypeSel),
            "selection type temp extent");
    int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    require(fd >= 0, "create selection " + path + ": " + std::strerror(errno));
    SelectionWriter w(fd);
    w.what = path;
    w.raw(SELECTION_COMPACT_MAGIC, 8);
    w.put(SELECTION_COMPACT_VERSION);
    selection_write_header_body(w, in, type_count);
    std::vector<TypeSel> chunk(4096);
    U done = 0, prev_id = 0, prev_head = 0, prev_po = 0;
    while (done < type_count) {
        const U take = std::min<U>(type_count - done, chunk.size());
        selection_read_all(tfd, chunk.data(), size_t(take) * sizeof(TypeSel),
                           "selection type temp");
        for (U i = 0; i < take; ++i) {
            const TypeSel& t = chunk[size_t(i)];
            require(t.id >= prev_id && t.head >= prev_head && t.payload_off >= prev_po &&
                    t.freq > 0, "selection compact type fields");
            w.put_varint(t.id - prev_id);
            w.put_varint(t.head - prev_head);
            w.put_varint(t.freq);
            w.put_varint(t.payload_off - prev_po);
            w.put_varint(t.word_len);
            w.put_varint(t.selected_offsets);
            prev_id = t.id; prev_head = t.head; prev_po = t.payload_off;
        }
        done += take;
    }
    ::close(tfd);
    w.flush();
    ::fsync(fd);
    ::close(fd);
}

struct SelectionStream {
    int fd = -1;
    std::string path, what;
    SelectionReader r;
    bool compact = false;
    SelectionInput header;
    U count = 0, at = 0;
    U prev_id = 0, prev_head = 0, prev_po = 0;
    static int open_fd(const std::string& p) {
        int f = ::open(p.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        require(f >= 0, "open selection " + p + ": " + std::strerror(errno));
        return f;
    }
    explicit SelectionStream(const std::string& p)
        : fd(open_fd(p)), path(p), what(p), r(fd) {
        char magic[8] = {};
        r.raw(magic, 8);
        if (std::memcmp(magic, SELECTION_MAGIC, 8) == 0) compact = false;
        else if (std::memcmp(magic, SELECTION_COMPACT_MAGIC, 8) == 0) compact = true;
        else refuse_band("selection magic '" + std::string(magic, 8) +
            "' is incompatible; expected " + std::string(SELECTION_MAGIC) +
            " version " + std::to_string(SELECTION_VERSION) + " (" + path + ")");
        const U expected = compact ? SELECTION_COMPACT_VERSION : SELECTION_VERSION;
        const U version = r.get();
        require(version == expected, "selection version " + std::to_string(version) +
                " is incompatible; expected " + std::to_string(expected));
        selection_read_header_body(r, header, count);
        require(count <= (U(1) << 32), "selection type count extent");
        header.mf.key_lo_hex = hex_prefix(header.key_lo, 128);
        header.mf.key_hi_hex = hex_prefix(header.key_hi, 128);
        header.mf.selection_mode = "precomputed";
        header.valid = true;
    }
    ~SelectionStream() { if (fd >= 0) ::close(fd); }
    SelectionStream(const SelectionStream&) = delete;
    SelectionStream& operator=(const SelectionStream&) = delete;
    U type_count() const { return count; }
    bool next(TypeSel& t) {
        if (at >= count) return false;
        if (!compact) {
            t.id = r.get(); t.head = r.get(); t.freq = r.get(); t.payload_off = r.get();
            t.word_len = r.get(); t.width = r.get(); t.selected_offsets = r.get();
        } else {
            const U did = r.get_varint();
            const U dh = r.get_varint();
            const U freq = r.get_varint();
            const U dpo = r.get_varint();
            const U wl = r.get_varint();
            const U sel = r.get_varint();
            require(prev_id <= UINT64_MAX - did, "selection compact id overflow");
            require(prev_head <= UINT64_MAX - dh, "selection compact head overflow");
            require(prev_po <= UINT64_MAX - dpo, "selection compact payload overflow");
            t.id = prev_id + did;
            t.head = prev_head + dh;
            t.freq = freq;
            t.payload_off = prev_po + dpo;
            t.word_len = wl;
            t.selected_offsets = sel;
            require(at == 0 || t.id > prev_id, "selection compact type order");
            require(t.id < header.mf.k, "selection compact type id extent");
            require(t.freq > 0 && t.head >= 1 && t.head + t.freq - 1 <= header.mf.m,
                    "selection compact type rank extent");
            const U hdr = (t.id == header.mf.terminal_type) ? 0 : 8;
            require(t.word_len >= 1 + hdr, "selection compact word length");
            t.width = t.word_len - hdr;
            prev_id = t.id; prev_head = t.head; prev_po = t.payload_off;
        }
        ++at;
        return true;
    }
    void finish() {
        require(at == count, "selection short type count");
        if (r.bpos < r.blen) require(false, "selection file has trailing bytes: " + path);
        char extra = 0;
        const ssize_t more = ::read(fd, &extra, 1);
        require(more == 0, "selection file has trailing bytes: " + path);
        ::close(fd);
        fd = -1;
    }
};

inline SelectionInput load_selection_file(const std::string& path) {
    SelectionStream st(path);
    SelectionInput in = st.header;
    const U nt = st.type_count();
    in.types.resize(static_cast<size_t>(nt));
    for (U i = 0; i < nt; ++i)
        require(st.next(in.types[size_t(i)]), "selection short type count");
    st.finish();
    return in;
}

struct SuperbandView {
    MapFile raw_map, vocab_map, refs_map, parse_map, inv_map;
    const uint8_t* raw = nullptr;
    const uint8_t* vocab = nullptr;
    const U* vox = nullptr;
    const U* refs = nullptr;
    const U* parse_ids = nullptr;
    const U* inverse_ranks = nullptr;
    U n = 0, m = 0, k = 0;
    U vocab_bytes = 0, refs_bytes = 0, parse_bytes = 0, inv_bytes = 0;
    U terminal_type = 0;
    std::vector<uint8_t> key_lo, key_hi;
    Manifest mf;
    std::vector<GroupDesc> min_group, max_group, first_exc_group;
    double open_s = 0, scan_s = 0, boundary_s = 0, rank_s = 0, edge_s = 0;
    U scanned_shapes = 0, scanned_types = 0, scanned_bytes = 0;
    bool have_boundary_input = false;
    std::vector<TypeSel> types;
    std::vector<RankRec> ranks;              // all local/needed global ranks, sorted by rank
    std::vector<U> sel_ranks;                // selected occurrence ranks, sorted
    // Per-selected-type-group RMQ segment trees over the group's PLCP values
    // (same-group LCE queries never cross a head group).
    struct GroupRmqRef { U base = 0, off = 0; };
    std::vector<GroupRmqRef> group_rmq_refs; // aligned with types
    std::vector<U> group_rmq_data;           // concatenated 2*base trees
    std::vector<U> head_ranks;               // selected heads, sorted, aligned with types
#ifdef PFP_RANK_METADATA_CACHE
    rankcache::Reader* rank_cache = nullptr;
    bool rank_cache_used = false;
    U rank_cache_hits = 0;               // selected ranks served from cache
    U rank_cache_misses = 0;             // selected ranks computed via closure
    U rank_cache_records_cached = 0;     // final needed ranks loaded from cache
    U rank_cache_records_computed = 0;   // final needed ranks computed via closure
    U rank_cache_groups_cached = 0;      // type RMQ groups loaded from cache
    U rank_cache_page_loads = 0;
    U rank_cache_page_bytes = 0;
    // W52 private prototype: bounded per-band metadata over one decoded,
    // compact, shared rank store.  Retained state is head_ranks/head_end plus a
    // closure membership bitset; no per-band RankRec/RMQ/TypeSel vectors.
    rankcache::SharedStore* shared_store = nullptr;
    bool shared_store_used = false;
    U shared_store_bytes = 0;
    std::vector<uint32_t> head_ranks32;      // selected heads (m < 2^32), aligned with head_end32
    std::vector<uint32_t> head_end32;        // selected type end rank (m < 2^32), aligned with head_ranks
    std::vector<uint64_t> closure_bits;      // per-band closure rank membership over global ranks
#endif
    const char* const scratch_dir;
#ifdef PFP_SHAPE_RADIX_DIRECTORY
    std::unique_ptr<srdir::Directory> dir;
    srdir::SelectStats sel_stats_;
    bool used_directory = false;
#endif
    rawview::Stats stats;
    rawview::Stop stop;
    U local_control_bytes = 0, local_scratch_bytes = 0;
    mutable U raw_lce_calls = 0, raw_lce_bytes = 0, local_lce_calls = 0;
    mutable U outside_position_reads = 0, outside_prev_lcp_calls = 0;

    static double now_s() {
        return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
    }
    struct ColumnsOnlyTag {};
    SuperbandView(ColumnsOnlyTag, const std::string& raw_path, const std::string& cols,
                  rawview::Stop guard)
        : scratch_dir(nullptr), stop(guard) {
        open_inputs(raw_path, cols);
    }
    // Column-only view used by the selection-driven cache builder to run the
    // exact closure without scanning vocab/refs or building a band manifest.
    static std::unique_ptr<SuperbandView> open_columns(const std::string& raw_path,
                                                       const std::string& cols,
                                                       rawview::Stop guard) {
        return std::unique_ptr<SuperbandView>(
            new SuperbandView(ColumnsOnlyTag{}, raw_path, cols, guard));
    }
    SuperbandView(const std::string& raw_path, const std::string& cols,
                  const std::vector<uint8_t>& key_hi_, rawview::Stop guard,
                  const char* scratch = nullptr,
                  const std::string& dir_path = std::string(),
                  bool boundary_probe = true
#ifdef PFP_RANK_METADATA_CACHE
                  , rankcache::Reader* rank_cache_ = nullptr
                  , rankcache::SharedStore* shared_store_ = nullptr
#endif
                  )
        : SuperbandView(raw_path, cols, {}, key_hi_, guard, scratch, nullptr, false, true,
                        dir_path, boundary_probe
#ifdef PFP_RANK_METADATA_CACHE
                        , rank_cache_
                        , shared_store_
#endif
                        ) {}
    void open_inputs(const std::string& raw_path, const std::string& cols) {
        const double t0 = now_s();
        raw_map.open(raw_path, "superband raw input");
        vocab_map.open(cols + "/vocab", "superband vocab input");
        refs_map.open(cols + "/phrases.ref", "superband refs input");
        parse_map.open(cols + "/parse.u64", "superband parse input");
        inv_map.open(cols + "/inverse", "superband inverse input");
        raw = raw_map.bytes(); n = raw_map.size;
        vocab = vocab_map.bytes(); vocab_bytes = vocab_map.size;
        refs_bytes = refs_map.size; parse_bytes = parse_map.size; inv_bytes = inv_map.size;
        need(n && !(refs_bytes % 24) && !(parse_bytes % 8) && inv_bytes == parse_bytes,
              "superband column extents");
        k = refs_bytes / 24; m = parse_bytes / 8;
        refs = reinterpret_cast<const U*>(refs_map.ptr);
        parse_ids = reinterpret_cast<const U*>(parse_map.ptr);
        inverse_ranks = reinterpret_cast<const U*>(inv_map.ptr);
        need(vocab_bytes >= 8 * (k + 1), "superband vocab offset header");
        vox = reinterpret_cast<const U*>(vocab_map.ptr);
        need(vox[0] == 8 * (k + 1) && vox[k] == vocab_bytes, "superband vocab extents");
        need(k && k <= m && m <= n, "superband geometry");
        open_s = now_s() - t0;
    }
    SuperbandView(const std::string& raw_path, const std::string& cols,
                  const std::vector<uint8_t>& key_lo_, const std::vector<uint8_t>& key_hi_,
                  rawview::Stop guard, const char* scratch = nullptr,
                  const BoundaryInput* incoming = nullptr, bool require_incoming = false,
                  bool build_maps = true, const std::string& dir_path = std::string(),
                  bool boundary_probe = true
#ifdef PFP_RANK_METADATA_CACHE
                  , rankcache::Reader* rank_cache_ = nullptr
                  , rankcache::SharedStore* shared_store_ = nullptr
#endif
                  )
        : key_lo(key_lo_), key_hi(key_hi_), have_boundary_input(incoming != nullptr),
          scratch_dir(scratch), stop(guard)
#ifdef PFP_RANK_METADATA_CACHE
          , rank_cache(rank_cache_)
          , shared_store(shared_store_)
#endif
        {
        if (!key_hi.empty() && !key_lo.empty())
            require(key_cmp(key_lo.data(), U(key_lo.size()), key_hi.data(), U(key_hi.size())) < 0,
                    "superband key interval [key_lo,key_hi) is empty or reversed");
        open_inputs(raw_path, cols);
        const double ts = now_s();
        if (!dir_path.empty()) {
#ifdef PFP_SHAPE_RADIX_DIRECTORY
            scan_manifest_dir(cols, dir_path, boundary_probe);
            used_directory = true;
#else
            (void)boundary_probe;
            need(false, "shape radix directory selector requires PFP_SHAPE_RADIX_DIRECTORY");
#endif
        } else {
            (void)boundary_probe;
            scan_manifest();
        }
        scan_s = now_s() - ts;
        const double te = now_s();
        compute_edges();
        edge_s = now_s() - te;
        const double tb = now_s();
        if (incoming) apply_boundary_input(*incoming);
        else if (require_incoming && !key_lo.empty())
            refuse_band("a non-prefix lexical superband needs the previous superband boundary/carry state");
        boundary_s = now_s() - tb;
#ifdef PFP_RANK_METADATA_CACHE
        if (rank_cache && build_maps)
            rank_cache->require_geometry(n, m, k, terminal_type);
        if (shared_store && build_maps)
            shared_store->require_geometry(n, m, k, terminal_type);
#endif
        if (build_maps) {
            const double tr = now_s();
#ifdef PFP_RANK_METADATA_CACHE
            if (shared_store) need(false, "shared-store view requires a precomputed selection");
            if (rank_cache) build_rank_maps_cached();
            else
#endif
            build_rank_maps();
            rank_s = now_s() - tr;
        }
        fill_stats();
    }
    // W33 precomputed-selection constructor: skip scan_manifest() entirely.
    // Its exact manifest/type/group data is self-contained; an optional W35
    // rank cache supplies the rank metadata for those same selected types.
    SuperbandView(const std::string& raw_path, const std::string& cols,
                  const SelectionInput& sel, rawview::Stop guard, const char* scratch = nullptr,
                  const BoundaryInput* incoming = nullptr, bool require_incoming = false,
                  bool build_maps = true
#ifdef PFP_RANK_METADATA_CACHE
                  , rankcache::Reader* rank_cache_ = nullptr
                  , rankcache::SharedStore* shared_store_ = nullptr
#endif
                  )
        : key_lo(sel.key_lo), key_hi(sel.key_hi), have_boundary_input(incoming != nullptr),
          scratch_dir(scratch), stop(guard)
#ifdef PFP_RANK_METADATA_CACHE
          , rank_cache(rank_cache_)
          , shared_store(shared_store_)
#endif
        {
        require(sel.valid, "precomputed superband selection is not valid");
        open_inputs(raw_path, cols);
        if (!key_hi.empty() && !key_lo.empty())
            require(key_cmp(key_lo.data(), U(key_lo.size()), key_hi.data(), U(key_hi.size())) < 0,
                    "superband key interval [key_lo,key_hi) is empty or reversed");
        mf = sel.mf;
        require(mf.n == n && mf.m == m && mf.k == k && mf.terminal_type < k,
                "precomputed selection geometry disagrees with columns");
        require(mf.key_lo_hex == hex_prefix(key_lo, 128) &&
                mf.key_hi_hex == hex_prefix(key_hi, 128),
                "precomputed selection key bounds disagree with manifest");
        require(mf.closure_ok && !mf.equal_split, "precomputed selection boundary is not closed");
        terminal_type = mf.terminal_type;
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store)
            shared_store_used = true;
        else
#endif
        types = sel.types;
        min_group = sel.min_group;
        max_group = sel.max_group;
        first_exc_group = sel.first_exc_group;
#ifdef PFP_RANK_METADATA_CACHE
        require(shared_store ? !sel.types.empty() : !types.empty(),
                "precomputed selection has no selected types");
#else
        require(!types.empty(), "precomputed selection has no selected types");
#endif
        const double te = now_s();
        compute_edges();
        edge_s = now_s() - te;
        const double tb = now_s();
        if (incoming) apply_boundary_input(*incoming);
        else if (require_incoming && !key_lo.empty())
            refuse_band("a non-prefix lexical superband needs the previous superband boundary/carry state");
        boundary_s = now_s() - tb;
#ifdef PFP_RANK_METADATA_CACHE
        if (rank_cache && build_maps)
            rank_cache->require_geometry(n, m, k, terminal_type);
        if (shared_store && build_maps)
            shared_store->require_geometry(n, m, k, terminal_type);
#endif
        if (build_maps) {
            const double tr = now_s();
#ifdef PFP_RANK_METADATA_CACHE
            if (shared_store) {
                size_t si = 0;
                build_rank_maps_shared([&](TypeSel& t) {
                    if (si >= sel.types.size()) return false;
                    t = sel.types[si++];
                    return true;
                }, U(sel.types.size()));
            } else
            if (rank_cache) build_rank_maps_cached();
            else
#endif
            build_rank_maps();
            rank_s = now_s() - tr;
        }
        mf.selection_mode = "precomputed";
        scanned_shapes = sel.scanned_shapes;
        scanned_types = sel.scanned_types;
        scanned_bytes = sel.scanned_bytes;
        fill_stats();
    }
#ifdef PFP_RANK_METADATA_CACHE
    // Shared-store selection-stream constructor: consumes the exact
    // XSBANDS1/XSBANDS2 selection header and delta-varint type records without
    // materialising a per-band TypeSel vector.
    SuperbandView(const std::string& raw_path, const std::string& cols,
                  SelectionStream& st, rawview::Stop guard, const char* scratch = nullptr,
                  const BoundaryInput* incoming = nullptr, bool require_incoming = false,
                  bool build_maps = true, rankcache::SharedStore* shared_store_ = nullptr)
        : key_lo(st.header.key_lo), key_hi(st.header.key_hi),
          have_boundary_input(incoming != nullptr), scratch_dir(scratch), stop(guard) {
        require(shared_store_ != nullptr,
                "shared-store selection stream needs a shared rank store");
        shared_store = shared_store_;
        shared_store_used = true;
        require(st.header.valid, "precomputed superband selection is not valid");
        open_inputs(raw_path, cols);
        if (!key_hi.empty() && !key_lo.empty())
            require(key_cmp(key_lo.data(), U(key_lo.size()), key_hi.data(), U(key_hi.size())) < 0,
                    "superband key interval [key_lo,key_hi) is empty or reversed");
        mf = st.header.mf;
        require(mf.n == n && mf.m == m && mf.k == k && mf.terminal_type < k,
                "precomputed selection geometry disagrees with columns");
        require(mf.key_lo_hex == hex_prefix(key_lo, 128) &&
                mf.key_hi_hex == hex_prefix(key_hi, 128),
                "precomputed selection key bounds disagree with manifest");
        require(mf.closure_ok && !mf.equal_split, "precomputed selection boundary is not closed");
        terminal_type = mf.terminal_type;
        min_group = st.header.min_group;
        max_group = st.header.max_group;
        first_exc_group = st.header.first_exc_group;
        require(st.type_count() > 0, "precomputed selection has no selected types");
        const double te = now_s();
        compute_edges();
        edge_s = now_s() - te;
        const double tb = now_s();
        if (incoming) apply_boundary_input(*incoming);
        else if (require_incoming && !key_lo.empty())
            refuse_band("a non-prefix lexical superband needs the previous superband boundary/carry state");
        boundary_s = now_s() - tb;
        if (build_maps) {
            shared_store->require_geometry(n, m, k, terminal_type);
            const double tr = now_s();
            build_rank_maps_shared([&](TypeSel& t) { return st.next(t); }, st.type_count());
            st.finish();
            rank_s = now_s() - tr;
        }
        mf.selection_mode = "precomputed";
        scanned_shapes = st.header.scanned_shapes;
        scanned_types = st.header.scanned_types;
        scanned_bytes = st.header.scanned_bytes;
        fill_stats();
    }
#endif

    void scan_manifest() {
        mf.n = n; mf.m = m; mf.k = k;
        mf.key_lo_hex = hex_prefix(key_lo, 128);
        mf.key_hi_hex = hex_prefix(key_hi, 128);
        // Locate the unique EOF phrase first so every finite key comparison can
        // include the terminal flag exactly as finiteemit::cmp does.
        U eof = k;
        for (U id = 0; id < k; ++id) {
            const U p = refs[3 * id], width = refs[3 * id + 1], freq = refs[3 * id + 2];
            if (width == n - p) {
                need(eof == k && freq == 1, "nonunique terminal phrase");
                eof = id;
            }
        }
        require(eof < k, "terminal phrase missing");
        terminal_type = eof;
        mf.terminal_type = eof;
        U slot = 0;
        Big owned_bytes = 0;
        U excl_left_descriptors = 0, excl_left_rows = 0;
        U excl_right_descriptors = 0, excl_right_rows = 0;
        bool have_sel = false, have_left = false, have_right = false;
        const uint8_t *min_sel_p = nullptr, *max_sel_p = nullptr;
        U min_sel_len = 0, max_sel_len = 0;
        bool min_sel_term = false, max_sel_term = false;
        const uint8_t *max_left_p = nullptr, *first_right_p = nullptr;
        U max_left_len = 0, first_right_len = 0;
        bool max_left_term = false, first_right_term = false;
        U min_sel_type = 0, min_sel_off = 0, max_sel_type = 0, max_sel_off = 0;
        U max_left_type = 0, max_left_off = 0, first_right_type = 0, first_right_off = 0;
        auto cmp_full = [&](const uint8_t* ap, U al, bool at, const uint8_t* bp, U bl, bool bt) {
            const int c = key_cmp(ap, al, bp, bl);
            if (c) return c;
            if (at != bt) return at ? 1 : -1;
            return 0;
        };
        auto push_group = [](std::vector<GroupDesc>& g, U id, U off, U head, U freq) {
            g.push_back(GroupDesc{id, off, head, freq});
        };
        auto consider_sel = [&](U id, U off, const uint8_t* p, U len, bool term, U head, U freq) {
            if (!have_sel) {
                have_sel = true; min_sel_p = max_sel_p = p; min_sel_len = max_sel_len = len;
                min_sel_term = max_sel_term = term; min_sel_type = max_sel_type = id;
                min_sel_off = max_sel_off = off;
                min_group.clear(); max_group.clear();
                push_group(min_group, id, off, head, freq); push_group(max_group, id, off, head, freq);
                return;
            }
            const int lo = cmp_full(p, len, term, min_sel_p, min_sel_len, min_sel_term);
            if (lo < 0) {
                min_sel_p = p; min_sel_len = len; min_sel_term = term;
                min_sel_type = id; min_sel_off = off; min_group.clear();
                push_group(min_group, id, off, head, freq);
            } else if (lo == 0) push_group(min_group, id, off, head, freq);
            const int hi = cmp_full(p, len, term, max_sel_p, max_sel_len, max_sel_term);
            if (hi > 0) {
                max_sel_p = p; max_sel_len = len; max_sel_term = term;
                max_sel_type = id; max_sel_off = off; max_group.clear();
                push_group(max_group, id, off, head, freq);
            } else if (hi == 0) push_group(max_group, id, off, head, freq);
        };
        auto consider_left = [&](U id, U off, const uint8_t* p, U len, bool term) {
            ++excl_left_descriptors; excl_left_rows += refs[3 * id + 2];
            if (!have_left || cmp_full(p, len, term, max_left_p, max_left_len, max_left_term) > 0) {
                have_left = true; max_left_p = p; max_left_len = len; max_left_term = term;
                max_left_type = id; max_left_off = off;
            }
        };
        auto consider_right = [&](U id, U off, const uint8_t* p, U len, bool term, U head, U freq) {
            ++excl_right_descriptors; excl_right_rows += freq;
            if (!have_right || cmp_full(p, len, term, first_right_p, first_right_len, first_right_term) < 0) {
                have_right = true; first_right_p = p; first_right_len = len; first_right_term = term;
                first_right_type = id; first_right_off = off; first_exc_group.clear();
                push_group(first_exc_group, id, off, head, freq);
            } else if (cmp_full(p, len, term, first_right_p, first_right_len, first_right_term) == 0)
                push_group(first_exc_group, id, off, head, freq);
        };
        auto select_one = [&](U id, U off, const uint8_t* payload, U payload_len,
                              bool term, U head, U freq, bool fast) -> U
        {
            const uint8_t* kp = payload + off;
            const U klen = payload_len - off;
            const bool ge_lo = fast || key_lo.empty() ||
                key_cmp(kp, klen, key_lo.data(), U(key_lo.size())) >= 0;
            const bool lt_hi = key_hi.empty() ? true
                : fast ? (kp[0] < key_hi[0])
                : key_cmp(kp, klen, key_hi.data(), U(key_hi.size())) < 0;
            if (ge_lo && lt_hi) { consider_sel(id, off, kp, klen, term, head, freq); return 1; }
            if (!ge_lo) consider_left(id, off, kp, klen, term);
            else consider_right(id, off, kp, klen, term, head, freq);
            return 0;
        };
        for (U id = 0; id < k; ++id) {
            const U p = refs[3 * id], width = refs[3 * id + 1], freq = refs[3 * id + 2];
            require(p < n && width && width <= n - p && freq && freq <= m - slot,
                    "superband reference extent");
            const bool last = width == n - p;
            if (last) require(id == eof && freq == 1, "nonunique terminal phrase");
            else require(n - p - width >= 8, "truncated overlap");
            const U payload_off = vox[id], payload_end = vox[id + 1];
            require(payload_end >= payload_off && payload_end <= vocab_bytes, "superband vocab offsets");
            const U payload_len = payload_end - payload_off;
            require(payload_len == width + (last ? 0 : 8), "superband vocab stride/overlap");
            owned_bytes += Big(width) * freq;
            const U head = slot + 1;
            U selected = 0;
            const uint8_t* payload = vocab + payload_off;
            const bool term = (id == eof);
            const bool fast = key_lo.empty() && key_hi.size() == 1;
            for (U off = 0; off < width; ++off) {
                const uint8_t b = payload[off];
                ++mf.radix_descriptors[b]; mf.radix_rows[b] += freq;
                selected += select_one(id, off, payload, payload_len, term, head, freq, fast);
            }
            if (selected) {
                TypeSel t;
                t.id = id; t.head = head; t.freq = freq; t.payload_off = payload_off;
                t.word_len = payload_len; t.width = width; t.selected_offsets = selected;
                types.push_back(t);
                ++mf.type_count;
                mf.type_lo = std::min(mf.type_lo, id);
                mf.type_hi = std::max(mf.type_hi, id);
                mf.rank_lo = std::min(mf.rank_lo, head);
                mf.rank_hi = std::max(mf.rank_hi, head + freq - 1);
                mf.rank_count += freq;
                mf.descriptor_count += selected;
                mf.descriptor_rows += selected * freq;
                ++mf.head_group_count;
            }
            slot += freq;
        }
        require(eof < k && slot == m && owned_bytes == Big(n), "superband dictionary census");
        mf.total_descriptors = U(0);
        for (U id = 0; id < k; ++id) mf.total_descriptors += refs[3 * id + 1];
        mf.total_rows = n;
        mf.excluded_left_descriptors = excl_left_descriptors;
        mf.excluded_left_rows = excl_left_rows;
        mf.excluded_right_descriptors = excl_right_descriptors;
        mf.excluded_right_rows = excl_right_rows;
        mf.excluded_descriptors = excl_left_descriptors + excl_right_descriptors;
        mf.excluded_rows = excl_left_rows + excl_right_rows;
        require(mf.descriptor_count + mf.excluded_descriptors == mf.total_descriptors,
                "superband descriptor partition");
        require(mf.excluded_rows == mf.total_rows - mf.descriptor_rows,
                "superband row partition");
        require(have_sel && min_sel_p && max_sel_p, "superband interval selects no descriptor");
        mf.have_left_excluded = have_left;
        mf.have_right_excluded = have_right;
        bool left_ok = true, right_ok = true;
        if (!key_lo.empty()) {
            left_ok = key_cmp(key_lo.data(), U(key_lo.size()), min_sel_p, min_sel_len) <= 0;
            if (have_left)
                left_ok = left_ok && cmp_full(max_left_p, max_left_len, max_left_term,
                                              min_sel_p, min_sel_len, min_sel_term) < 0;
        } else require(!have_left, "prefix interval has left-excluded descriptors");
        if (key_hi.empty()) {
            require(!have_right, "unbounded upper key bound has right-excluded descriptors");
        } else if (have_right) {
            right_ok = cmp_full(max_sel_p, max_sel_len, max_sel_term,
                                first_right_p, first_right_len, first_right_term) < 0;
            right_ok = right_ok && key_cmp(key_hi.data(), U(key_hi.size()), first_right_p, first_right_len) <= 0;
        }
        require(left_ok, "superband left key boundary is not closed");
        require(right_ok, "superband right key boundary is not closed");
        mf.left_strict = left_ok; mf.right_strict = right_ok;
        mf.closure_ok = left_ok && right_ok;
        mf.equal_split = false;
        mf.first_included_key.assign(min_sel_p, min_sel_p + min_sel_len);
        mf.last_included_key.assign(max_sel_p, max_sel_p + max_sel_len);
        mf.first_included_type = min_sel_type; mf.first_included_off = min_sel_off;
        mf.last_included_type = max_sel_type; mf.last_included_off = max_sel_off;
        if (have_left) {
            mf.last_excluded_left_key.assign(max_left_p, max_left_p + max_left_len);
            mf.last_excluded_left_type = max_left_type; mf.last_excluded_left_off = max_left_off;
        }
        if (have_right) {
            mf.first_excluded_key.assign(first_right_p, first_right_p + first_right_len);
            mf.first_excluded_type = first_right_type; mf.first_excluded_off = first_right_off;
        }
        mf.row0_included = key_lo.empty();
        mf.row_base = mf.row0_included ? 0 : (excl_left_rows + 1);
        mf.rows_before = excl_left_rows;
        mf.rows_after = excl_right_rows;
        mf.rows = mf.descriptor_rows + (mf.row0_included ? 1 : 0);
        mf.row_end = mf.row_base + mf.rows;
        mf.run_base = 0;
        mf.row0_p = n; mf.row0_h = 0;
        mf.row0_b = vocab_pred(m, 0);
        scanned_types = k;
        scanned_shapes = mf.total_descriptors;
        scanned_bytes = refs_bytes + vocab_bytes;
        require(types.size() <= k && mf.rank_count <= m, "superband selection extent");
    }

    U edge_pred(const std::vector<GroupDesc>& g, bool first) const {
        require(!g.empty(), "superband key group edge requested on an empty group");
        if (g.size() == 1) {
            const GroupDesc& d = g[0];
            require(d.head && d.freq && d.head + d.freq - 1 <= m, "superband group edge rank extent");
            const U r = first ? d.head : d.head + d.freq - 1;
            U j = ~U(0);
            for (U q = 0; q < m; ++q) if (inverse_ranks[q] == r) { j = q; break; }
            require(j != ~U(0), "superband group edge rank missing from inverse");
            return vocab_pred(j, d.off);
        }
        std::vector<std::pair<U, unsigned>> targets;
        size_t total = 0;
        for (const auto& d : g) {
            require(d.head && d.freq && d.head + d.freq - 1 <= m, "superband tie group extent");
            total += size_t(d.freq);
        }
        targets.reserve(total);
        for (unsigned di = 0; di < g.size(); ++di)
            for (U r = g[di].head; r < g[di].head + g[di].freq; ++r)
                targets.push_back({r, di});
        std::sort(targets.begin(), targets.end(),
                  [](const std::pair<U, unsigned>& a, const std::pair<U, unsigned>& b) {
                      return a.first < b.first;
                  });
        for (size_t i = 1; i < targets.size(); ++i)
            require(targets[i].first != targets[i - 1].first, "superband tie group rank overlap");
        U best_succ = first ? UINT64_MAX : 0;
        unsigned best_desc = 0; U best_ord = 0; bool found = false;
        for (U j = 0; j < m; ++j) {
            const U r = inverse_ranks[j];
            auto it = std::lower_bound(targets.begin(), targets.end(), r,
                [](const std::pair<U, unsigned>& a, U x) { return a.first < x; });
            if (it == targets.end() || it->first != r) continue;
            const U succ = (j + 1 < m) ? inverse_ranks[j + 1] : 0;
            const bool better = first ? (succ < best_succ) : (succ > best_succ);
            if (!found || better) { found = true; best_succ = succ; best_desc = it->second; best_ord = j; }
        }
        require(found, "superband tie group occurrence missing from inverse");
        return vocab_pred(best_ord, g[best_desc].off);
    }

    void compute_edges() {
        mf.have_first_row = !min_group.empty();
        mf.have_last_row = !max_group.empty();
        mf.have_next_row = !first_exc_group.empty();
        if (mf.have_first_row) mf.first_descriptor_row_pred = edge_pred(min_group, true);
        if (mf.have_last_row) mf.last_row_pred = edge_pred(max_group, false);
        if (mf.have_next_row) {
            mf.next_first_pred = edge_pred(first_exc_group, true);
            mf.end_continue = (mf.next_first_pred == mf.last_row_pred);
            mf.end_boundary = mf.end_continue ? "continue" : "fresh";
        } else {
            mf.end_continue = false;
            mf.end_boundary = "terminal";
        }
    }

    void apply_boundary_input(const BoundaryInput& in) {
        if (!in.have_prev) {
            require(key_lo.empty(), "a non-prefix lexical superband needs the previous superband boundary/carry state");
            require(mf.row_base == 0, "prefix superband row_base must be zero");
            require(!in.have_carry, "a prefix superband must not consume a carry-in");
            mf.prev_present = false; mf.run_base = 0;
            return;
        }
        require(in.prev_magic == STATE_MAGIC,
                "previous boundary state magic '" + in.prev_magic + "' is incompatible; expected XSBANDB2 v2");
        require(in.prev_version == STATE_VERSION,
                "previous boundary state version " + std::to_string(in.prev_version) +
                " is incompatible; expected XSBANDB2 version " + std::to_string(STATE_VERSION));
        require(key_cmp(in.prev_key_hi.data(), U(in.prev_key_hi.size()),
                        key_lo.data(), U(key_lo.size())) == 0,
                "previous key_hi is not equal to this key_lo: superbands are not adjacent");
        require(in.prev_row_base + in.prev_rows == mf.row_base,
                "previous row range [" + std::to_string(in.prev_row_base) + "," +
                std::to_string(in.prev_row_base + in.prev_rows) + ") does not end at this row_base " +
                std::to_string(mf.row_base));
        require(in.prev_first_excluded_key == mf.first_included_key,
                "previous first-excluded key differs from this first-included key");
        require(in.prev_first_excluded_type == mf.first_included_type &&
                in.prev_first_excluded_off == mf.first_included_off,
                "previous first-excluded descriptor differs from this first-included descriptor");
        require(in.prev_last_included_key == mf.last_excluded_left_key,
                "previous last-included key differs from this last-left-excluded key");
        require(in.prev_last_included_type == mf.last_excluded_left_type &&
                in.prev_last_included_off == mf.last_excluded_left_off,
                "previous last-included descriptor differs from this last-left-excluded descriptor");
        require(in.have_prev_end, "previous boundary state lacks end_boundary");
        const bool actual_continue = (mf.first_descriptor_row_pred == in.prev_last_row_pred);
        require(actual_continue == in.prev_end_continue,
                "previous end_boundary " + std::string(in.prev_end_continue ? "continue" : "fresh") +
                " disagrees with this slice's first row predecessor");
        require(in.have_carry, "a non-prefix lexical superband needs the previous superband's GroupCarry");
        const CarryHeader& c = in.carry;
        require(c.magic == CARRY_ROWGRP_MAGIC && c.version == CARRY_ROWGRP_VERSION,
                "carry header is not ROWGRP01 v2");
        require(c.n == mf.n + 1, "carry corpus extent " + std::to_string(c.n) +
                " is not n+1=" + std::to_string(mf.n + 1));
        require(c.row_base == mf.row_base, "carry row_base " + std::to_string(c.row_base) +
                " != superband row_base " + std::to_string(mf.row_base));
        require(c.open == in.prev_end_continue, "carry open=" + std::to_string(int(c.open)) +
                " disagrees with previous end_boundary");
        require(c.boundary_fresh == !in.prev_end_continue,
                "carry boundary_fresh=" + std::to_string(int(c.boundary_fresh)) +
                " disagrees with previous end_boundary");
        mf.prev_present = true; mf.prev_magic = in.prev_magic; mf.prev_version = in.prev_version;
        mf.prev_row_base = in.prev_row_base; mf.prev_rows = in.prev_rows;
        mf.prev_run_base = c.run_base;
        mf.entry_continuation_ok = true; mf.entry_first_key_ok = true; mf.entry_last_key_ok = true;
        mf.carry_in_present = true; mf.carry_in_consumed = true;
        mf.carry_in_magic = c.magic; mf.carry_in_version = c.version; mf.carry_in_n = c.n;
        mf.carry_in_row_base = c.row_base; mf.carry_in_run_base = c.run_base;
        mf.carry_in_prev = c.prev; mf.carry_in_idx_row = c.idx_row;
        mf.carry_in_open = c.open; mf.carry_in_boundary_fresh = c.boundary_fresh;
        mf.carry_in_code = c.c; mf.carry_in_len = c.len; mf.carry_in_h = c.h; mf.carry_in_t = c.t;
        mf.carry_in_top = c.top; mf.carry_in_interior = c.interior; mf.carry_in_fixes = c.fixes_count;
        mf.run_base = c.run_base;
    }

#ifdef PFP_SHAPE_RADIX_DIRECTORY
    static int shape_cmp_full(const uint8_t* ap, U al, bool at,
                              const uint8_t* bp, U bl, bool bt) {
        const int c = key_cmp(ap, al, bp, bl);
        if (c) return c;
        if (at != bt) return at ? 1 : -1;
        return 0;
    }
    bool type_is_terminal(U t) const { return t == terminal_type; }
    U head_of_type_dir(U t) const {
        const auto& h = dir->header();
        need(t < h.k, "superband directory head type extent");
        const U B = h.block_types;
        const U block = t / B;
        const srdir::BlockEntry be = dir->block_entry(block);
        U head = be.head_base;
        const U start = block * B;
        for (U q = start; q < t; ++q) head += refs[3 * q + 2];
        return head;
    }
    // Visit every owned descriptor whose key starts with the two-byte pattern
    // (b0,b2), in ascending (type,offset) order, without reading columns from
    // disk beyond the already mapped vocab/refs arrays.
    template <class F>
    void for_vocab_pair(unsigned b0, unsigned b2, F&& visit) const {
        const uint8_t* base = vocab + vox[0];
        const U total = vocab_bytes - vox[0];
        U cur = 0;
        const uint8_t* p = base;
        const uint8_t* e = base + total;
        while (p + 1 < e) {
            const void* hit = std::memchr(p, int(b0), size_t(e - p - 1));
            if (!hit) break;
            const uint8_t* q = static_cast<const uint8_t*>(hit);
            if (q[1] == uint8_t(b2)) {
                const U foff = U(q - vocab);
                while (cur + 1 < k && vox[cur + 1] <= foff) ++cur;
                need(vox[cur] <= foff && foff < vox[cur + 1], "superband boundary probe owner");
                const U plen = vox[cur + 1] - vox[cur];
                const U width = plen - (type_is_terminal(cur) ? 0 : 8);
                const U off = foff - vox[cur];
                if (off < width)
                    visit(cur, off, q, plen - off, type_is_terminal(cur));
            }
            p = q + 1;
        }
    }
    void probe_bucket_min(unsigned b, std::vector<uint8_t>& key, U& out_type, U& out_off,
                          bool& out_term, std::vector<GroupDesc>& group) const {
        const auto& h = dir->header();
        const srdir::FirstNode& node = dir->first(b);
        need(node.desc > 0, "superband boundary probe bucket empty");
        if (b == h.end_pred_byte && h.short_key_desc > 0) {
            const uint8_t* kp = vocab + vox[terminal_type + 1] - 1;
            key.assign(kp, kp + 1);
            out_type = terminal_type;
            out_off = h.terminal_width - 1;
            out_term = true;
            group.clear();
            group.push_back(GroupDesc{terminal_type, out_off,
                                      head_of_type_dir(terminal_type), refs[3 * terminal_type + 2]});
            return;
        }
        need(node.pair_count > 0, "superband boundary probe child");
        const srdir::ChildEntry ce = dir->child_entry(node.pair_first);
        need((ce.key >> 8) == b && ce.desc > 0, "superband boundary probe child key");
        const unsigned b2 = unsigned(ce.key & 255);
        bool have = false;
        for_vocab_pair(b, b2, [&](U t, U o, const uint8_t* kp, U klen, bool kterm) {
            if (!have || shape_cmp_full(kp, klen, kterm, key.data(), U(key.size()), out_term) < 0) {
                have = true;
                key.assign(kp, kp + klen);
                out_type = t; out_off = o; out_term = kterm;
                group.clear();
                group.push_back(GroupDesc{t, o, head_of_type_dir(t), refs[3 * t + 2]});
            } else if (shape_cmp_full(kp, klen, kterm, key.data(), U(key.size()), out_term) == 0) {
                group.push_back(GroupDesc{t, o, head_of_type_dir(t), refs[3 * t + 2]});
            }
        });
        need(have, "superband boundary probe no excluded key");
    }
    void probe_bucket_max(unsigned b, std::vector<uint8_t>& key, U& out_type, U& out_off,
                          bool& out_term) const {
        const auto& h = dir->header();
        const srdir::FirstNode& node = dir->first(b);
        need(node.desc > 0, "superband boundary probe bucket empty");
        if (node.pair_count == 0) {
            need(b == h.end_pred_byte && h.short_key_desc > 0,
                 "superband boundary probe missing child");
            const uint8_t* kp = vocab + vox[terminal_type + 1] - 1;
            key.assign(kp, kp + 1);
            out_type = terminal_type;
            out_off = h.terminal_width - 1;
            out_term = true;
            return;
        }
        const srdir::ChildEntry ce = dir->child_entry(node.pair_first + node.pair_count - 1);
        need((ce.key >> 8) == b && ce.desc > 0, "superband boundary probe child key");
        const unsigned b2 = unsigned(ce.key & 255);
        bool have = false;
        for_vocab_pair(b, b2, [&](U t, U o, const uint8_t* kp, U klen, bool kterm) {
            if (!have || shape_cmp_full(kp, klen, kterm, key.data(), U(key.size()), out_term) > 0) {
                have = true;
                key.assign(kp, kp + klen);
                out_type = t; out_off = o; out_term = kterm;
            }
        });
        need(have, "superband boundary probe no left-excluded key");
    }

    // Exact W30 directory selector path: selection and type head-rank groups
    // come from the shared shape<->radix directory; only selected types and
    // shapes are visited.  W29 boundary/edge fields are populated exactly:
    // candidate buckets come from selection, unvisited boundary buckets are
    // probed against the directory census and mapped vocab payloads.
    void scan_manifest_dir(const std::string& cols, const std::string& dir_path,
                           bool boundary_probe) {
        srdir::Config cfg;
        if (const char* c = std::getenv("PFP_SRDIR_CACHE_PAGES")) {
            cfg.cache_pages = std::strtoull(c, nullptr, 10);
        }
        if (const char* c = std::getenv("PFP_SRDIR_CREDIT")) {
            cfg.credit_set = true;
            cfg.credit_bytes = std::strtoull(c, nullptr, 10);
        }
        dir = std::make_unique<srdir::Directory>(dir_path, cfg);
        const auto& h = dir->header();
        need(h.n == n && h.m == m && h.k == k, "superband directory geometry");
        need(h.terminal_type < k, "superband directory terminal type");
        terminal_type = h.terminal_type;
        mf = Manifest{};
        mf.n = n; mf.m = m; mf.k = k; mf.terminal_type = terminal_type;
        mf.key_lo_hex = hex_prefix(key_lo, 128);
        mf.key_hi_hex = hex_prefix(key_hi, 128);
        srdir::Selector sel(*dir, cols);
        auto push_group = [](std::vector<GroupDesc>& g, U t, U off, U head, U freq) {
            g.push_back(GroupDesc{t, off, head, freq});
        };
        bool have_sel = false;
        const uint8_t *min_p = nullptr, *max_p = nullptr;
        U min_len = 0, max_len = 0;
        bool min_term = false, max_term = false;
        U min_type = 0, min_off = 0, max_type = 0, max_off = 0;
        auto consider_sel = [&](U t, U off, U freq, U head, const uint8_t* kp, U klen, bool term) {
            if (!have_sel) {
                have_sel = true;
                min_p = max_p = kp; min_len = max_len = klen;
                min_term = max_term = term;
                min_type = max_type = t; min_off = max_off = off;
                min_group.clear(); max_group.clear();
                push_group(min_group, t, off, head, freq);
                push_group(max_group, t, off, head, freq);
                return;
            }
            const int lo = shape_cmp_full(kp, klen, term, min_p, min_len, min_term);
            if (lo < 0) {
                min_p = kp; min_len = klen; min_term = term;
                min_type = t; min_off = off; min_group.clear();
                push_group(min_group, t, off, head, freq);
            } else if (lo == 0) push_group(min_group, t, off, head, freq);
            const int hi = shape_cmp_full(kp, klen, term, max_p, max_len, max_term);
            if (hi > 0) {
                max_p = kp; max_len = klen; max_term = term;
                max_type = t; max_off = off; max_group.clear();
                push_group(max_group, t, off, head, freq);
            } else if (hi == 0) push_group(max_group, t, off, head, freq);
        };
        auto sink = [&](U t, U off, U freq, U head, U head_end) {
            need(head && head_end == head + freq && head_end - 1 <= m,
                 "superband directory head group extent");
            if (types.empty() || types.back().id != t) {
                need(types.empty() || t > types.back().id, "superband directory type order");
                TypeSel ts;
                ts.id = t; ts.head = head; ts.freq = freq;
                const U plen = vox[t + 1] - vox[t];
                ts.payload_off = vox[t];
                ts.word_len = plen;
                ts.width = plen - (t == terminal_type ? 0 : 8);
                need(ts.width && refs[3 * t + 1] == ts.width && refs[3 * t + 2] == freq,
                     "superband directory refs parity");
                ts.selected_offsets = 0;
                types.push_back(ts);
            } else {
                need(types.back().head == head && types.back().freq == freq,
                     "superband directory repeated head group");
            }
            need(off < types.back().width, "superband directory descriptor offset");
            ++types.back().selected_offsets;
            const uint8_t* kp = vocab + vox[t] + off;
            const U klen = vox[t + 1] - (vox[t] + off);
            consider_sel(t, off, freq, head, kp, klen, type_is_terminal(t));
        };
        sel.run(key_lo, key_hi, sink, sel_stats_);
        need(!types.empty() && have_sel, "superband directory selected no types");
        need(sel_stats_.descriptors > 0, "superband directory selected no descriptors");
        mf.descriptor_count = sel_stats_.descriptors;
        mf.descriptor_rows = sel_stats_.rows;
        mf.type_count = U(types.size());
        mf.head_group_count = U(types.size());
        mf.type_lo = ~U(0); mf.type_hi = 0;
        mf.rank_lo = ~U(0); mf.rank_hi = 0; mf.rank_count = 0;
        U selected_offsets = 0;
        for (const auto& t : types) {
            mf.type_lo = std::min(mf.type_lo, t.id);
            mf.type_hi = std::max(mf.type_hi, t.id);
            mf.rank_lo = std::min(mf.rank_lo, t.head);
            mf.rank_hi = std::max(mf.rank_hi, t.head + t.freq - 1);
            mf.rank_count += t.freq;
            selected_offsets += t.selected_offsets;
        }
        need(mf.type_lo == sel_stats_.type_lo && mf.type_hi == sel_stats_.type_hi &&
             mf.rank_lo == sel_stats_.rank_lo && mf.rank_hi == sel_stats_.rank_hi &&
             mf.rank_count == sel_stats_.rank_count &&
             selected_offsets == mf.descriptor_count,
             "superband directory manifest parity");
        mf.total_descriptors = h.descriptors;
        mf.total_rows = n;
        mf.excluded_descriptors = h.descriptors - mf.descriptor_count;
        mf.excluded_rows = n - mf.descriptor_rows;
        need(mf.excluded_descriptors == sel_stats_.excluded_descriptors &&
             mf.excluded_rows == sel_stats_.excluded_rows,
             "superband directory excluded parity");
        need(mf.descriptor_count + mf.excluded_descriptors == mf.total_descriptors,
             "superband directory descriptor partition");
        U cdesc = 0, crows = 0;
        for (unsigned b = 0; b < 256; ++b) {
            mf.radix_descriptors[b] = dir->first(b).desc;
            mf.radix_rows[b] = dir->first(b).rows;
            cdesc += mf.radix_descriptors[b];
            crows += mf.radix_rows[b];
        }
        need(cdesc == mf.total_descriptors && crows == n, "superband directory census partition");
        mf.excluded_left_descriptors = sel_stats_.excluded_left_descriptors;
        mf.excluded_left_rows = sel_stats_.excluded_left_rows;
        mf.excluded_right_descriptors = sel_stats_.excluded_right_descriptors;
        mf.excluded_right_rows = sel_stats_.excluded_right_rows;
        need(mf.excluded_left_descriptors + mf.excluded_right_descriptors == mf.excluded_descriptors &&
             mf.excluded_left_rows + mf.excluded_right_rows == mf.excluded_rows,
             "superband directory excluded split parity");
        mf.first_included_key.assign(min_p, min_p + min_len);
        mf.last_included_key.assign(max_p, max_p + max_len);
        mf.first_included_type = min_type; mf.first_included_off = min_off;
        mf.last_included_type = max_type; mf.last_included_off = max_off;
        // Left-excluded maximum: selection observes the lo_b bucket when it has
        // left shapes; otherwise the largest unvisited bucket below lo_b is
        // probed exactly.
        bool have_left = false;
        if (sel_stats_.last_excluded_left_key_len > 0) {
            have_left = true;
            mf.last_excluded_left_key = sel_stats_.last_excluded_left_key;
            mf.last_excluded_left_type = sel_stats_.last_excluded_left_type;
            mf.last_excluded_left_off = sel_stats_.last_excluded_left_off;
        } else if (!key_lo.empty()) {
            const unsigned lo_b = key_lo[0];
            for (unsigned b = lo_b; b-- > 0;) {
                if (!dir->first(b).desc) continue;
                std::vector<uint8_t> lk;
                U lt = 0, loff = 0; bool lterm = false;
                probe_bucket_max(b, lk, lt, loff, lterm);
                require(key_cmp(lk.data(), U(lk.size()), key_lo.data(), U(key_lo.size())) < 0,
                        "superband left boundary probe is not below key_lo");
                mf.last_excluded_left_key = lk;
                mf.last_excluded_left_type = lt;
                mf.last_excluded_left_off = loff;
                have_left = true;
                break;
            }
        }
        mf.have_left_excluded = have_left;
        // Right-excluded minimum: selection observes the hi_b bucket when it
        // has right shapes; otherwise the smallest unvisited bucket above hi_b
        // is probed exactly (boundary_probe=false keeps W32's lazy arm).
        if (sel_stats_.first_excluded_key_len > 0) {
            mf.first_excluded_key = sel_stats_.first_excluded_key;
            mf.first_excluded_type = sel_stats_.first_excluded_type;
            mf.first_excluded_off = sel_stats_.first_excluded_off;
            first_exc_group.clear();
            for (const auto& r : sel_stats_.first_excluded_group)
                first_exc_group.push_back(GroupDesc{r.type, r.off, r.head, r.freq});
        } else if (boundary_probe) {
            probe_first_excluded();
            if (sel_stats_.first_excluded_key_len > 0) {
                need(key_cmp(mf.first_excluded_key.data(), U(mf.first_excluded_key.size()),
                             sel_stats_.first_excluded_key.data(),
                             U(sel_stats_.first_excluded_key.size())) <= 0,
                     "superband boundary probe exceeds observed first excluded key");
            }
        }
        mf.have_right_excluded = !mf.first_excluded_key.empty();
        bool left_ok = true, right_ok = true;
        if (!key_lo.empty()) {
            left_ok = key_cmp(key_lo.data(), U(key_lo.size()), min_p, min_len) <= 0;
            if (have_left)
                left_ok = left_ok &&
                    shape_cmp_full(mf.last_excluded_left_key.data(),
                                   U(mf.last_excluded_left_key.size()),
                                   type_is_terminal(mf.last_excluded_left_type),
                                   min_p, min_len, min_term) < 0;
        } else {
            require(!have_left, "prefix interval has left-excluded descriptors");
        }
        if (mf.have_right_excluded) {
            right_ok = shape_cmp_full(max_p, max_len, max_term,
                                      mf.first_excluded_key.data(),
                                      U(mf.first_excluded_key.size()),
                                      type_is_terminal(mf.first_excluded_type)) < 0;
            right_ok = right_ok &&
                key_cmp(key_hi.data(), U(key_hi.size()),
                        mf.first_excluded_key.data(), U(mf.first_excluded_key.size())) <= 0;
        }
        require(left_ok, "superband left key boundary is not closed");
        require(right_ok, "superband right key boundary is not closed");
        mf.left_strict = left_ok; mf.right_strict = right_ok;
        mf.closure_ok = left_ok && right_ok;
        mf.equal_split = false;
        mf.row0_included = key_lo.empty();
        mf.row_base = mf.row0_included ? 0 : (mf.excluded_left_rows + 1);
        mf.rows_before = mf.excluded_left_rows;
        mf.rows_after = mf.excluded_right_rows;
        mf.rows = mf.descriptor_rows + (mf.row0_included ? 1 : 0);
        mf.row_end = mf.row_base + mf.rows;
        mf.run_base = 0;
        mf.row0_p = n; mf.row0_h = 0;
        mf.row0_b = vocab_pred(m, 0);
        scanned_types = k;
        scanned_shapes = mf.total_descriptors;
        scanned_bytes = refs_bytes + vocab_bytes;
        need(mf.radix_rows[h.end_pred_byte] >= 1, "superband directory terminal end byte");
    }

    // Exact minimum excluded complete finite key at or above key_hi, using
    // selection-observed boundary shapes when available and otherwise the
    // directory census plus a sequential mapped-vocab scan of the first
    // unvisited right-excluded bucket.
    void probe_first_excluded() {
        const auto& h = dir->header();
        unsigned start = key_hi.empty() ? 0 : key_hi[0];
        if (key_hi.size() == 1) {
            // The boundary first-byte bucket was outside the dispatch range.
        } else if (!key_hi.empty()) {
            // key_hi[0] lies in the visited candidate range and produced no
            // right-excluded shape; the next nonempty bucket is the minimum.
            start = start + 1;
        }
        unsigned b0 = 256;
        for (unsigned b = start; b < 256; ++b)
            if (dir->first(b).desc) { b0 = b; break; }
        need(b0 < 256, "superband boundary probe no excluded key");
        std::vector<uint8_t> key;
        U best_type = 0, best_off = 0; bool best_term = false;
        std::vector<GroupDesc> group;
        probe_bucket_min(b0, key, best_type, best_off, best_term, group);
        if (!key_hi.empty())
            need(key_cmp(key.data(), U(key.size()), key_hi.data(), U(key_hi.size())) >= 0,
                 "superband boundary probe below key_hi");
        (void)h;
        mf.first_excluded_key = key;
        mf.first_excluded_type = best_type;
        mf.first_excluded_off = best_off;
        first_exc_group = group;
    }

    const srdir::SelectStats& select_stats() const { return sel_stats_; }
    bool directory_used() const { return used_directory; }
#endif

    U ordinal_of(U rank) const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) {
            RankRec r;
            need(fetch_rank(rank, r), "superband rank outside local map");
            if (!r.selected) ++outside_position_reads;
            return r.ordinal;
        }
#endif
        const auto it = lookup(rank);
        need(it != nullptr, "superband rank outside local map");
        if (!it->selected) ++outside_position_reads;
        return it->ordinal;
    }
    // Shared-store rank record fetch: rank membership is the band's closure
    // bitset; fields come from the compact shared store and selected/group
    // coordinates from the band's head_ranks/head_end arrays.
    bool fetch_rank(U rank, RankRec& rec) const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) {
            if (!rank || rank > m) return false;
            if (!((closure_bits[size_t(rank >> 6)] >> (rank & 63)) & 1)) return false;
            const rankcache::Record r = shared_store->record(rank);
            rec = RankRec{};
            rec.rank = rank;
            rec.ordinal = r.ordinal;
            rec.pos = r.position;
            rec.type_id = r.type_id;
            rec.succ = r.successor;
            rec.plcp = r.plcp_valid ? r.plcp : 0;
            rec.plcp_known = r.plcp_valid;
            auto it = std::upper_bound(head_ranks32.begin(), head_ranks32.end(), uint32_t(rank));
            if (it != head_ranks32.begin()) {
                const size_t ti = size_t(it - head_ranks32.begin() - 1);
                if (ti < head_end32.size() && rank < U(head_end32[ti])) {
                    rec.selected = true;
                    rec.type_index = ti;
                    rec.group_head = U(head_ranks32[ti]);
                    rec.group_end = U(head_end32[ti]);
                }
            }
            return true;
        }
#endif
        const RankRec* p = lookup(rank);
        if (!p) return false;
        rec = *p;
        return true;
    }
    const RankRec* lookup(U rank) const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used)
            need(false, "shared-store view does not materialise a local rank table");
#endif
        if (!rank || rank > m) return nullptr;
        auto it = std::lower_bound(ranks.begin(), ranks.end(), rank,
            [](const RankRec& r, U x) { return r.rank < x; });
        if (it == ranks.end() || it->rank != rank) return nullptr;
        return &*it;
    }
    RankRec* lookup_mut(U rank) {
        if (!rank || rank > m) return nullptr;
        auto it = std::lower_bound(ranks.begin(), ranks.end(), rank,
            [](const RankRec& r, U x) { return r.rank < x; });
        if (it == ranks.end() || it->rank != rank) return nullptr;
        return &*it;
    }
    U width_of_type(U id) const {
        need(id < k, "superband type id extent");
        const U len = vox[id + 1] - vox[id];
        return len - (id == terminal_type ? 0 : 8);
    }
    uint16_t vocab_pred(U j, U off) const {
        if (!off) { if (!j) return 256; --j; off = width_of_type(parse_ids[j]); }
        const U id = parse_ids[j];
        need(id < k && off >= 1 && off <= vox[id + 1] - vox[id], "superband predecessor offset");
        return vocab[vox[id] + off - 1];
    }
    static U raw_lce_pos(const uint8_t* raw, U n, U a, U b, U& calls, U& bytes) {
        ++calls;
        U h = 0; const U len = n - std::max(a, b);
        while (len - h >= 8) {
            U x, y; std::memcpy(&x, raw + a + h, 8); std::memcpy(&y, raw + b + h, 8);
            if (x != y) { bytes += 8; return h + U(std::countr_zero(x ^ y)) / 8; }
            h += 8; bytes += 8;
        }
        while (h < len && raw[a + h] == raw[b + h]) { ++h; ++bytes; }
        return h;
    }

    void build_rank_maps() {
        need(!types.empty(), "superband has no selected types");
        // Required ranks: selected occurrence ranks, their previous global rank
        // (for previous_lcp/head-boundary comparisons), their successors, and the
        // successors' previous rank.  No dense global rank/position column.
        std::vector<U> need_ranks;
        need_ranks.reserve(size_t(mf.rank_count * 2));
        sel_ranks.reserve(size_t(mf.rank_count));
        for (const auto& t : types) {
            need(t.head && t.head + t.freq - 1 <= m, "superband selected head group extent");
            for (U r = t.head; r < t.head + t.freq; ++r) {
                sel_ranks.push_back(r);
                need_ranks.push_back(r);
                if (r > 1) need_ranks.push_back(r - 1);
            }
        }
        std::sort(need_ranks.begin(), need_ranks.end());
        need_ranks.erase(std::unique(need_ranks.begin(), need_ranks.end()), need_ranks.end());
        auto assign_ordinals = [&](std::vector<U>& ord) {
            ord.assign(need_ranks.size(), ~U(0));
            for (U j = 0; j < m; ++j) {
                const U r = inverse_ranks[j];
                need(r && r <= m, "superband inverse rank extent");
                if (r == 1 || r == m || true) {}
                auto it = std::lower_bound(need_ranks.begin(), need_ranks.end(), r);
                if (it != need_ranks.end() && *it == r)
                    ord[size_t(it - need_ranks.begin())] = j;
            }
        };
        std::vector<U> ord;
        assign_ordinals(ord);
        std::vector<U> extra;
        for (U r : sel_ranks) {
            auto it = std::lower_bound(need_ranks.begin(), need_ranks.end(), r);
            need(it != need_ranks.end() && *it == r, "superband selected rank ordinal");
            const U j = ord[size_t(it - need_ranks.begin())];
            need(j != ~U(0), "superband selected occurrence missing from inverse");
            const U succ = (j + 1 < m) ? inverse_ranks[j + 1] : 0;
            need(succ <= m, "superband successor rank extent");
            if (succ) { extra.push_back(succ); if (succ > 1) extra.push_back(succ - 1); }
        }
        if (!extra.empty()) {
            need_ranks.insert(need_ranks.end(), extra.begin(), extra.end());
            std::sort(need_ranks.begin(), need_ranks.end());
            need_ranks.erase(std::unique(need_ranks.begin(), need_ranks.end()), need_ranks.end());
            assign_ordinals(ord);
        }
        for (size_t i = 0; i < need_ranks.size(); ++i)
            need(ord[i] != ~U(0), "superband needed rank missing from inverse");
        // Positions of needed ranks from one sequential occurrence-stride scan.
        struct OR { U ord, rank; };
        std::vector<OR> ors; ors.reserve(need_ranks.size());
        for (size_t i = 0; i < need_ranks.size(); ++i) ors.push_back({ord[i], need_ranks[i]});
        std::sort(ors.begin(), ors.end(), [](const OR& a, const OR& b) { return a.ord < b.ord; });
        std::vector<U> pos_of(need_ranks.size(), ~U(0));
        std::vector<std::pair<U,U>> rank_pos; rank_pos.reserve(need_ranks.size());
        size_t op = 0; U pos = 0;
        for (U j = 0; j < m; ++j) {
            while (op < ors.size() && ors[op].ord == j) {
                rank_pos.push_back({ors[op].rank, pos});
                ++op;
            }
            const U id = parse_ids[j];
            need(id < k, "superband parse type extent");
            pos += width_of_type(id);
        }
        need(op == ors.size() && pos == n, "superband position stride coverage");
        std::sort(rank_pos.begin(), rank_pos.end());
        need(rank_pos.size() == need_ranks.size(), "superband rank position cardinality");
        ranks.resize(need_ranks.size());
        for (size_t i = 0; i < need_ranks.size(); ++i) {
            const U r = need_ranks[i], j = ord[i];
            RankRec rec;
            rec.rank = r; rec.ordinal = j; rec.pos = rank_pos[i].second;
            rec.type_id = parse_ids[j];
            rec.succ = (j + 1 < m) ? inverse_ranks[j + 1] : 0;
            ranks[i] = rec;
        }
        // Selected-rank flags, type/group coordinates, and local PLCP.
        head_ranks.clear();
        size_t ti = 0;
        for (size_t i = 0; i < ranks.size(); ++i) {
            RankRec& rec = ranks[i];
            while (ti < types.size() && rec.rank >= types[ti].head + types[ti].freq) ++ti;
            if (ti < types.size() && rec.rank >= types[ti].head) {
                need(rec.rank < types[ti].head + types[ti].freq, "superband group split");
                rec.selected = true;
                rec.type_index = ti;
                rec.group_head = types[ti].head;
                rec.group_end = types[ti].head + types[ti].freq;
            }
        }
        for (size_t i = 0; i < types.size(); ++i) {
            const U h = types[i].head;
            need(head_ranks.empty() || head_ranks.back() < h, "superband head order");
            head_ranks.push_back(h);
        }
        // Select ranks are already sorted; assign their local indices.
        size_t si = 0;
        for (size_t i = 0; i < ranks.size(); ++i)
            if (ranks[i].selected) ranks[i].sel_index = si++;
        need(si == sel_ranks.size(), "superband selected rank count");
        // Selected-rank PLCP (rank 1 -> 0); used by previous_lcp and the local
        // per-group RMQ trees below.
        for (U r : sel_ranks) {
            RankRec* cur = lookup_mut(r);
            need(cur != nullptr, "superband selected PLCP rank missing");
            U val = 0;
            if (r > 1) {
                const RankRec* prev = lookup(r - 1);
                need(prev != nullptr, "superband local PLCP predecessor missing");
                val = (cur->pos == prev->pos) ? n - cur->pos
                    : raw_lce_pos(raw, n, cur->pos, prev->pos, raw_lce_calls, raw_lce_bytes);
            }
            cur->plcp = val;
            cur->plcp_known = true;
        }
        // Per-group RMQ segment trees over the group's PLCP values.  Same-group
        // LCE queries never cross a head group and use these trees; cross-group
        // LCE uses exact raw-text fallback.
        build_all_group_rmq();
        local_control_bytes = narrow_bytes();
    }
    U append_group_rmq_tree(U base, const U* plcp, U freq) {
        need(base && base >= freq, "superband group rmq base");
        const U off = group_rmq_data.size();
        group_rmq_data.resize(size_t(off + 2 * base), UINT64_MAX);
        for (U i = 0; i < freq; ++i)
            group_rmq_data[size_t(off + base + i)] = plcp[i];
        for (U i = base; i-- > 1;)
            group_rmq_data[size_t(off + i)] =
                std::min(group_rmq_data[size_t(off + i * 2)],
                         group_rmq_data[size_t(off + i * 2 + 1)]);
        return off;
    }
    void append_group_rmq_for_type(size_t ti, U base) {
        const TypeSel& t = types[ti];
        std::vector<U> plcp(size_t(t.freq), 0);
        auto it = std::lower_bound(ranks.begin(), ranks.end(), t.head,
            [](const RankRec& rec, U x) { return rec.rank < x; });
        need(it != ranks.end() && it->rank == t.head, "superband group rmq head missing");
        for (U i = 0; i < t.freq; ++i) {
            need(it + i < ranks.end() && (it + i)->rank == t.head + i,
                 "superband group rmq rank order");
            need((it + i)->plcp_known, "superband group rmq PLCP missing");
            plcp[size_t(i)] = (it + i)->plcp;
        }
        group_rmq_refs[ti].base = base;
        group_rmq_refs[ti].off = append_group_rmq_tree(base, plcp.data(), t.freq);
    }
    U total_group_rmq_values() const {
        U total = 0;
        for (const auto& t : types) {
            U base = 1;
            while (base < t.freq) base <<= 1;
            total += 2 * base;
        }
        return total;
    }
    void build_all_group_rmq() {
        group_rmq_refs.assign(types.size(), GroupRmqRef{});
        group_rmq_data.clear();
        group_rmq_data.reserve(size_t(total_group_rmq_values()));
        for (size_t ti = 0; ti < types.size(); ++ti) {
            U base = 1;
            while (base < types[ti].freq) base <<= 1;
            append_group_rmq_for_type(ti, base);
        }
    }
#ifdef PFP_RANK_METADATA_CACHE
    static void rank_bit_set(std::vector<uint64_t>& bits, U r) {
        bits[size_t(r >> 6)] |= U(1) << (r & 63);
    }
    static bool rank_bit_test(const std::vector<uint64_t>& bits, U r) {
        return (bits[size_t(r >> 6)] >> (r & 63)) & 1;
    }
    static U type_width_raw(const uint8_t* voc, const U* vx, U term, U id) {
        const U len = vx[id + 1] - vx[id];
        return len - (id == term ? 0 : 8);
    }
    // Exact closure of occurrence-rank metadata for a set of selected type
    // groups (each group is its full global rank interval head..head+freq):
    // selected ranks, their rank-1 predecessors, every selected rank's
    // successor and successor-1, exact ordinal/position/type/successor fields,
    // PLCP where rank-1 is also in the closure, and per-group RMQ trees.
    void compute_rank_closure(const std::vector<TypeSel>& sel_types,
                              std::vector<rankcache::Record>& out_records,
                              std::vector<rankcache::Group>& out_groups,
                              U& lce_calls, U& lce_bytes) const {
        require(!sel_types.empty(), "rank closure needs selected types");
        out_records.clear(); out_groups.clear();
        lce_calls = 0; lce_bytes = 0;
        U rank_total = 0;
        for (size_t i = 0; i < sel_types.size(); ++i) {
            const TypeSel& t = sel_types[i];
            require(t.freq > 0 && t.head >= 1 && t.head + t.freq - 1 <= m,
                    "rank closure type group extent");
            require(i == 0 || t.id > sel_types[i - 1].id, "rank closure type order");
            require(i == 0 || t.head > sel_types[i - 1].head, "rank closure head order");
            rank_total += t.freq;
        }
        std::vector<U> base;
        base.reserve(size_t(rank_total * 2));
        for (const auto& t : sel_types)
            for (U r = t.head; r < t.head + t.freq; ++r) {
                base.push_back(r);
                if (r > 1) base.push_back(r - 1);
            }
        std::sort(base.begin(), base.end());
        base.erase(std::unique(base.begin(), base.end()), base.end());
        auto scan_ranks = [&](const std::vector<U>& ranks,
                              std::vector<rankcache::Record>& recs) {
            recs.assign(ranks.size(), rankcache::Record{});
            std::vector<uint64_t> bits(size_t(m >> 6) + 2, 0);
            for (U r : ranks) rank_bit_set(bits, r);
            std::vector<char> found(ranks.size(), 0);
            U matched = 0;
            for (U j = 0; j < m; ++j) {
                const U r = inverse_ranks[j];
                require(r >= 1 && r <= m, "rank closure inverse extent");
                if (!rank_bit_test(bits, r)) continue;
                const auto it = std::lower_bound(ranks.begin(), ranks.end(), r);
                require(it != ranks.end() && *it == r, "rank closure bitmap rank missing");
                const size_t idx = size_t(it - ranks.begin());
                require(!found[idx], "rank closure duplicate inverse rank");
                found[idx] = 1;
                ++matched;
                recs[idx].rank = r;
                recs[idx].ordinal = j;
                recs[idx].successor = (j + 1 < m) ? inverse_ranks[j + 1] : 0;
            }
            require(matched == ranks.size(), "rank closure rank missing from inverse");
        };
        std::vector<rankcache::Record> base_rec;
        scan_ranks(base, base_rec);
        std::vector<U> extras;
        extras.reserve(size_t(rank_total * 2));
        for (const auto& t : sel_types) {
            for (U r = t.head; r < t.head + t.freq; ++r) {
                const auto it = std::lower_bound(base.begin(), base.end(), r);
                require(it != base.end() && *it == r, "rank closure selected rank missing");
                const U succ = base_rec[size_t(it - base.begin())].successor;
                require(succ <= m, "rank closure successor extent");
                if (succ) extras.push_back(succ);
                if (succ > 1) extras.push_back(succ - 1);
            }
        }
        std::sort(extras.begin(), extras.end());
        extras.erase(std::unique(extras.begin(), extras.end()), extras.end());
        std::vector<U> extra_only;
        extra_only.reserve(extras.size());
        for (U r : extras)
            if (!std::binary_search(base.begin(), base.end(), r)) extra_only.push_back(r);
        std::vector<rankcache::Record> extra_rec;
        if (!extra_only.empty()) scan_ranks(extra_only, extra_rec);
        out_records.reserve(base_rec.size() + extra_rec.size());
        size_t ai = 0, bi = 0;
        while (ai < base_rec.size() || bi < extra_rec.size()) {
            if (bi == extra_rec.size() ||
                (ai < base_rec.size() && base_rec[ai].rank < extra_rec[bi].rank))
                out_records.push_back(base_rec[ai++]);
            else out_records.push_back(extra_rec[bi++]);
        }
        // Exact text position and type id from one sequential parse stride scan.
        std::vector<std::pair<U, size_t>> by_ord;
        by_ord.reserve(out_records.size());
        for (size_t i = 0; i < out_records.size(); ++i)
            by_ord.push_back({out_records[i].ordinal, i});
        std::sort(by_ord.begin(), by_ord.end());
        for (size_t i = 1; i < by_ord.size(); ++i)
            require(by_ord[i].first != by_ord[i - 1].first, "rank closure duplicate ordinal");
        size_t op = 0;
        U pos = 0;
        for (U j = 0; j < m; ++j) {
            while (op < by_ord.size() && by_ord[op].first == j) {
                out_records[by_ord[op].second].position = pos;
                out_records[by_ord[op].second].type_id = parse_ids[j];
                ++op;
            }
            const U id = parse_ids[j];
            require(id < k, "rank closure parse type extent");
            pos += type_width_raw(vocab, vox, terminal_type, id);
        }
        require(op == by_ord.size() && pos == n, "rank closure position coverage");
        // Exact PLCP whenever rank-1 is also in the closure.
        for (size_t i = 0; i < out_records.size(); ++i) {
            rankcache::Record& r = out_records[i];
            if (r.rank == 1) { r.plcp = 0; r.plcp_valid = true; continue; }
            if (i == 0 || out_records[i - 1].rank != r.rank - 1) {
                r.plcp = 0; r.plcp_valid = false;
                continue;
            }
            const rankcache::Record& p = out_records[i - 1];
            r.plcp = (r.position == p.position) ? (n - r.position)
                   : raw_lce_pos(raw, n, r.position, p.position, lce_calls, lce_bytes);
            r.plcp_valid = true;
        }
        out_groups.reserve(sel_types.size());
        size_t ri = 0;
        for (const auto& t : sel_types) {
            while (ri < out_records.size() && out_records[ri].rank < t.head) ++ri;
            require(ri + size_t(t.freq) <= out_records.size(), "rank closure group extent");
            rankcache::Group g;
            g.type_id = t.id; g.head = t.head; g.freq = t.freq; g.base = 1;
            while (g.base < t.freq) g.base <<= 1;
            const U field_bytes =
                rankcache::field_bytes_for(n, m, k, terminal_type);
            g.tree.assign(size_t(2 * g.base), rankcache::plcp_sentinel(field_bytes));
            for (U i = 0; i < t.freq; ++i) {
                const rankcache::Record& rec = out_records[ri + size_t(i)];
                require(rec.rank == t.head + i, "rank closure group rank order");
                require(rec.plcp_valid, "rank closure group PLCP missing");
                g.tree[size_t(g.base + i)] = rec.plcp;
            }
            for (U i = g.base; i-- > 1;)
                g.tree[size_t(i)] = std::min(g.tree[size_t(i * 2)],
                                             g.tree[size_t(i * 2 + 1)]);
            ri += size_t(t.freq);
            out_groups.push_back(std::move(g));
        }
    }
#ifdef PFP_RANK_METADATA_CACHE
    // W52 private prototype: shared-store metadata build.  Validates every
    // selected type group against one compact in-process SharedStore and
    // retains only bounded per-band state (head_ranks/head_end plus a closure
    // rank bitset).  No per-band RankRec vector, RMQ tree copy or TypeSel
    // vector is materialised.
    template <class F>
    void build_rank_maps_shared(F&& next_type, U type_count) {
        shared_store_used = true;
        require(shared_store != nullptr, "shared-store view has no shared store");
        require(type_count > 0, "shared-store selection has no selected types");
        const rankcache::CacheHeader& sh = shared_store->header();
        require(sh.n == n && sh.m == m && sh.k == k && sh.terminal_type == terminal_type,
                "shared rank store geometry differs from superband geometry");
        require(sh.records == sh.m, "shared rank store is not dense over global ranks");
        require(m < 0xffffffffull, "shared rank store head ranks require 32-bit rank geometry");
        types.clear(); ranks.clear(); sel_ranks.clear();
        group_rmq_refs.clear(); group_rmq_data.clear();
        head_ranks.clear(); head_ranks32.clear(); head_end32.clear();
        head_ranks32.reserve(size_t(type_count));
        head_end32.reserve(size_t(type_count));
        closure_bits.assign(size_t((m >> 6) + 2), 0);
        auto set_bit = [&](U r) {
            closure_bits[size_t(r >> 6)] |= U(1) << (r & 63);
        };
        size_t gi = 0;
        U count = 0, sel_rank_total = 0;
        U prev_id = ~U(0), prev_head = 0;
        TypeSel t;
        while (next_type(t)) {
            require(t.freq > 0 && t.head >= 1 && t.head + t.freq - 1 <= m,
                    "shared-store selected type rank extent");
            require(t.id < k, "shared-store selected type id extent");
            require(count == 0 || (t.id > prev_id && t.head > prev_head),
                    "shared-store selected type order");
            U base = 1;
            while (base < t.freq) base <<= 1;
            while (gi < shared_store->group_count()) {
                U gid = 0, gh = 0, gf = 0, gb = 0;
                shared_store->group_at(gi, gid, gh, gf, gb);
                if (gh < t.head) { ++gi; continue; }
                require(gh == t.head, "shared rank store selected group missing");
                require(gid == t.id && gf == t.freq && gb == base,
                        "shared rank store selected group mismatch");
                break;
            }
            require(gi < shared_store->group_count(), "shared rank store selected group missing");
            for (U r = t.head; r < t.head + t.freq; ++r) {
                const rankcache::Record rec = shared_store->record(r);
                require(rec.type_id == t.id, "shared rank store selected type mismatch");
                require(rec.ordinal < m && rec.position < n && rec.successor <= m,
                        "shared rank store selected record extent");
                require(rec.plcp_valid, "shared rank store selected PLCP missing");
                set_bit(r);
                if (r > 1) set_bit(r - 1);
                if (rec.successor) {
                    set_bit(rec.successor);
                    if (rec.successor > 1) set_bit(rec.successor - 1);
                }
            }
            head_ranks32.push_back(uint32_t(t.head));
            head_end32.push_back(uint32_t(t.head + t.freq));
            sel_rank_total += t.freq;
            prev_id = t.id; prev_head = t.head; ++count;
        }
        require(count == type_count, "shared rank store selection type count");
        require(sel_rank_total == mf.rank_count, "shared rank store selected rank count mismatch");
        U closure_count = 0;
        for (uint64_t w : closure_bits) closure_count += U(__builtin_popcountll(w));
        rank_cache_used = true;
        rank_cache_hits = sel_rank_total;
        rank_cache_misses = 0;
        rank_cache_records_cached = closure_count;
        rank_cache_records_computed = 0;
        rank_cache_groups_cached = count;
        rank_cache_page_loads = shared_store->stats().load_page_loads;
        rank_cache_page_bytes = shared_store->stats().load_page_bytes;
        shared_store_bytes = shared_store->bytes();
        local_control_bytes = narrow_bytes();
    }
#endif
    // Cache-backed build_rank_maps: stream cached rank records for the exact
    // needed closure, compute any uncovered type groups normally, and reuse
    // cached per-group RMQ trees.  Every field is validated against the exact
    // closure; misses never change the result.
    void build_rank_maps_cached() {
        rank_cache_used = true;
        rank_cache_hits = rank_cache_misses = 0;
        rank_cache_records_cached = rank_cache_records_computed = 0;
        rank_cache_groups_cached = 0;
        const U rc_pl0 = rank_cache->page_loads();
        const U rc_pb0 = rank_cache->page_bytes_read();
        need(!types.empty(), "superband has no selected types");
        sel_ranks.clear();
        sel_ranks.reserve(size_t(mf.rank_count));
        for (const auto& t : types) {
            need(t.head && t.head + t.freq - 1 <= m, "superband selected head group extent");
            for (U r = t.head; r < t.head + t.freq; ++r) sel_ranks.push_back(r);
        }
        std::vector<U> base;
        base.reserve(sel_ranks.size() * 2);
        for (U r : sel_ranks) {
            base.push_back(r);
            if (r > 1) base.push_back(r - 1);
        }
        std::sort(base.begin(), base.end());
        base.erase(std::unique(base.begin(), base.end()), base.end());
        std::vector<rankcache::Record> base_rec;
        std::vector<char> base_found;
        if (rank_cache->has_sparse_index()) {
            rank_cache->lookup_records(base, base_rec, base_found);
        } else {
            base_rec.assign(base.size(), rankcache::Record{});
            base_found.assign(base.size(), 0);
            size_t bp = 0;
            rank_cache->for_each_record([&](const rankcache::Record& rec, U) {
                while (bp < base.size() && base[bp] < rec.rank) ++bp;
                if (bp < base.size() && base[bp] == rec.rank) {
                    base_rec[bp] = rec;
                    base_found[bp] = 1;
                }
            });
        }
        std::vector<char> type_cached(types.size(), 1);
        std::vector<U> extras;
        extras.reserve(sel_ranks.size() * 2);
        size_t bp = 0;
        for (size_t ti = 0; ti < types.size(); ++ti) {
            const TypeSel& t = types[ti];
            for (U r = t.head; r < t.head + t.freq; ++r) {
                while (bp < base.size() && base[bp] < r) ++bp;
                if (bp >= base.size() || base[bp] != r) {
                    type_cached[ti] = 0;
                    continue;
                }
                const size_t idx = bp;
                if (!base_found[idx] || !base_rec[idx].plcp_valid) {
                    type_cached[ti] = 0;
                } else if (r > 1 && !(idx > 0 && base[idx - 1] == r - 1 && base_found[idx - 1])) {
                    type_cached[ti] = 0;
                }
                const U succ = base_rec[idx].successor;
                need(succ <= m, "rank cache successor extent");
                if (succ) extras.push_back(succ);
                if (succ > 1) extras.push_back(succ - 1);
                ++bp;
            }
        }
        std::sort(extras.begin(), extras.end());
        extras.erase(std::unique(extras.begin(), extras.end()), extras.end());
        std::vector<U> extra_only;
        extra_only.reserve(extras.size());
        for (U r : extras)
            if (!std::binary_search(base.begin(), base.end(), r)) extra_only.push_back(r);
        std::vector<rankcache::Record> extra_rec;
        std::vector<char> extra_found;
        if (extra_only.empty()) {
            extra_rec.clear();
            extra_found.clear();
        } else if (rank_cache->has_sparse_index()) {
            rank_cache->lookup_records(extra_only, extra_rec, extra_found);
        } else {
            extra_rec.assign(extra_only.size(), rankcache::Record{});
            extra_found.assign(extra_only.size(), 0);
            size_t ep = 0;
            rank_cache->for_each_record([&](const rankcache::Record& rec, U) {
                while (ep < extra_only.size() && extra_only[ep] < rec.rank) ++ep;
                if (ep < extra_only.size() && extra_only[ep] == rec.rank) {
                    extra_rec[ep] = rec;
                    extra_found[ep] = 1;
                }
            });
        }
        std::vector<uint64_t> cached_bits(size_t(m >> 6) + 2, 0);
        for (size_t i = 0; i < base.size(); ++i)
            if (base_found[i]) rank_bit_set(cached_bits, base[i]);
        for (size_t i = 0; i < extra_only.size(); ++i)
            if (extra_found[i]) rank_bit_set(cached_bits, extra_only[i]);
        auto rank_found = [&](U rank) -> bool {
            return rank_bit_test(cached_bits, rank);
        };
        size_t bp2 = 0;
        for (size_t ti = 0; ti < types.size(); ++ti) {
            if (!type_cached[ti]) continue;
            const TypeSel& t = types[ti];
            for (U r = t.head; r < t.head + t.freq; ++r) {
                while (bp2 < base.size() && base[bp2] < r) ++bp2;
                need(bp2 < base.size() && base[bp2] == r, "rank cache selected rank missing");
                const U succ = base_rec[bp2].successor;
                if (succ && !rank_found(succ)) { type_cached[ti] = 0; break; }
                if (succ > 1 && !rank_found(succ - 1)) { type_cached[ti] = 0; break; }
                ++bp2;
            }
        }
        std::vector<TypeSel> missing_types;
        for (size_t ti = 0; ti < types.size(); ++ti) {
            if (type_cached[ti]) rank_cache_hits += types[ti].freq;
            else {
                rank_cache_misses += types[ti].freq;
                missing_types.push_back(types[ti]);
            }
        }
        std::vector<rankcache::Record> pool;
        pool.reserve(base.size() + extra_only.size());
        for (size_t i = 0; i < base.size(); ++i) if (base_found[i]) pool.push_back(base_rec[i]);
        for (size_t i = 0; i < extra_only.size(); ++i)
            if (extra_found[i]) pool.push_back(extra_rec[i]);
        std::vector<rankcache::Group> comp_groups;
        if (!missing_types.empty()) {
            std::vector<rankcache::Record> comp_rec;
            U lc = 0, lb = 0;
            compute_rank_closure(missing_types, comp_rec, comp_groups, lc, lb);
            raw_lce_calls += lc;
            raw_lce_bytes += lb;
            for (const auto& r : comp_rec) pool.push_back(r);
        }
        std::sort(pool.begin(), pool.end(),
            [](const rankcache::Record& a, const rankcache::Record& b) { return a.rank < b.rank; });
        std::vector<rankcache::Record> merged;
        merged.reserve(pool.size());
        for (const auto& r : pool) {
            if (!merged.empty() && merged.back().rank == r.rank) {
                const rankcache::Record& b = merged.back();
                need(b.ordinal == r.ordinal && b.position == r.position &&
                     b.successor == r.successor && b.type_id == r.type_id &&
                     (!b.plcp_valid || !r.plcp_valid || b.plcp == r.plcp),
                     "rank cache duplicate record disagreement");
                if (!b.plcp_valid && r.plcp_valid) merged.back() = r;
            } else merged.push_back(r);
        }
        std::vector<U> need_ranks = base;
        size_t mp = 0;
        for (U r : sel_ranks) {
            while (mp < merged.size() && merged[mp].rank < r) ++mp;
            need(mp < merged.size() && merged[mp].rank == r, "rank cache selected rank missing");
            const U succ = merged[mp].successor;
            need(succ <= m, "rank cache successor extent");
            if (succ) {
                need_ranks.push_back(succ);
                if (succ > 1) need_ranks.push_back(succ - 1);
            }
        }
        std::sort(need_ranks.begin(), need_ranks.end());
        need_ranks.erase(std::unique(need_ranks.begin(), need_ranks.end()), need_ranks.end());
        rank_cache_records_cached = 0;
        for (U r : need_ranks)
            if (rank_bit_test(cached_bits, r)) ++rank_cache_records_cached;
        rank_cache_records_computed = need_ranks.size() - rank_cache_records_cached;
        ranks.assign(need_ranks.size(), RankRec{});
        size_t mr = 0;
        for (size_t i = 0; i < need_ranks.size(); ++i) {
            while (mr < merged.size() && merged[mr].rank < need_ranks[i]) ++mr;
            need(mr < merged.size() && merged[mr].rank == need_ranks[i],
                 "rank cache final rank missing");
            const rankcache::Record& r = merged[mr];
            RankRec rec;
            rec.rank = r.rank; rec.ordinal = r.ordinal; rec.pos = r.position;
            rec.type_id = r.type_id; rec.succ = r.successor;
            rec.plcp = r.plcp; rec.plcp_known = r.plcp_valid;
            ranks[i] = rec;
        }
        head_ranks.clear();
        size_t ti = 0;
        for (size_t i = 0; i < ranks.size(); ++i) {
            RankRec& rec = ranks[i];
            while (ti < types.size() && rec.rank >= types[ti].head + types[ti].freq) ++ti;
            if (ti < types.size() && rec.rank >= types[ti].head) {
                need(rec.rank < types[ti].head + types[ti].freq, "superband group split");
                rec.selected = true;
                rec.type_index = ti;
                rec.group_head = types[ti].head;
                rec.group_end = types[ti].head + types[ti].freq;
            }
        }
        for (size_t i = 0; i < types.size(); ++i) {
            const U h = types[i].head;
            need(head_ranks.empty() || head_ranks.back() < h, "superband head order");
            head_ranks.push_back(h);
        }
        size_t si = 0;
        for (size_t i = 0; i < ranks.size(); ++i)
            if (ranks[i].selected) ranks[i].sel_index = si++;
        need(si == sel_ranks.size(), "superband selected rank count");
        for (size_t i = 0; i < ranks.size(); ++i)
            if (ranks[i].selected) need(ranks[i].plcp_known, "rank cache selected PLCP missing");
        // Reuse cached per-group RMQ trees where present, else build locally.
        group_rmq_refs.assign(types.size(), GroupRmqRef{});
        group_rmq_data.clear();
        group_rmq_data.reserve(size_t(total_group_rmq_values()));
        std::vector<rankcache::Group> cached_groups(types.size());
        std::vector<char> have_cached_group(types.size(), 0);
        for (size_t i = 1; i < types.size(); ++i)
            need(types[i - 1].id < types[i].id, "rank cache selected type order");
        if (rank_cache->has_sparse_index()) {
            std::vector<U> type_ids(types.size());
            for (size_t i = 0; i < types.size(); ++i) type_ids[i] = types[i].id;
            size_t tp = 0;
            rank_cache->for_each_group_for_types(type_ids,
                [&](const rankcache::Group& g) {
                    while (tp < types.size() && types[tp].id < g.type_id) ++tp;
                    if (tp < types.size() && types[tp].id == g.type_id &&
                        g.head == types[tp].head && g.freq == types[tp].freq) {
                        cached_groups[tp] = g;
                        have_cached_group[tp] = 1;
                        ++tp;
                    }
                });
        } else {
            size_t tp = 0;
            rank_cache->for_each_group([&](const rankcache::Group& g, U) {
                while (tp < types.size() && types[tp].id < g.type_id) ++tp;
                if (tp < types.size() && types[tp].id == g.type_id &&
                    g.head == types[tp].head && g.freq == types[tp].freq) {
                    cached_groups[tp] = g;
                    have_cached_group[tp] = 1;
                }
            });
        }
        auto comp_group_lookup = [&](U type_id) -> const rankcache::Group* {
            const auto it = std::lower_bound(comp_groups.begin(), comp_groups.end(), type_id,
                [](const rankcache::Group& g, U x) { return g.type_id < x; });
            if (it == comp_groups.end() || it->type_id != type_id) return nullptr;
            return &*it;
        };
        for (size_t i = 0; i < types.size(); ++i) {
            if (have_cached_group[i]) {
                group_rmq_refs[i].base = cached_groups[i].base;
                group_rmq_refs[i].off = group_rmq_data.size();
                group_rmq_data.insert(group_rmq_data.end(),
                                      cached_groups[i].tree.begin(), cached_groups[i].tree.end());
                ++rank_cache_groups_cached;
                continue;
            }
            const rankcache::Group* cg = comp_group_lookup(types[i].id);
            if (cg) {
                need(cg->head == types[i].head && cg->freq == types[i].freq,
                     "rank cache computed group mismatch");
                group_rmq_refs[i].base = cg->base;
                group_rmq_refs[i].off = group_rmq_data.size();
                group_rmq_data.insert(group_rmq_data.end(), cg->tree.begin(), cg->tree.end());
                continue;
            }
            U base = 1;
            while (base < types[i].freq) base <<= 1;
            append_group_rmq_for_type(i, base);
        }
        local_control_bytes = narrow_bytes();
        rank_cache_page_loads = rank_cache->page_loads() - rc_pl0;
        rank_cache_page_bytes = rank_cache->page_bytes_read() - rc_pb0;
    }
#endif
    U narrow_bytes() const { return sizeof(*this) + Big(types.capacity()) * sizeof(TypeSel)
        + Big(ranks.capacity()) * sizeof(RankRec)
        + Big(sel_ranks.capacity()) * sizeof(U)
        + Big(group_rmq_refs.capacity()) * sizeof(GroupRmqRef)
        + Big(group_rmq_data.capacity()) * sizeof(U)
        + Big(head_ranks.capacity()) * sizeof(U)
#ifdef PFP_RANK_METADATA_CACHE
        + Big(head_ranks32.capacity()) * sizeof(uint32_t)
        + Big(head_end32.capacity()) * sizeof(uint32_t)
        + Big(closure_bits.capacity()) * sizeof(uint64_t)
#endif
        ; }
    void fill_stats() {
        stats.owned = mf.descriptor_count;
        stats.groups = mf.type_count;
        stats.tape = 0;
        stats.high = 0; stats.max_h = 0;
        mf.metadata_bytes = local_control_bytes;
        local_scratch_bytes = narrow_bytes();
    }
    size_t head_count() const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) return head_ranks32.size();
#endif
        return head_ranks.size();
    }
    U local_rank_count() const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) return mf.rank_count;
#endif
        return U(sel_ranks.size());
    }
    U local_rank_lo() const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) return head_ranks32.empty() ? 0 : U(head_ranks32.front());
#endif
        return sel_ranks.empty() ? 0 : sel_ranks.front();
    }
    U local_rank_hi() const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) return head_end32.empty() ? 0 : U(head_end32.back()) - 1;
#endif
        return sel_ranks.empty() ? 0 : sel_ranks.back();
    }
    U metadata_bytes() const { return local_control_bytes; }
    const Manifest& manifest() const { return mf; }

    // ---- rawview::View surface -------------------------------------------
    U control_bytes() const { return local_control_bytes; }
    U scratch_bytes() const { return local_scratch_bytes; }
    U scratch_peak_bytes() const { return local_scratch_bytes; }
    U slot(U rank) const { need(rank && rank <= m, "superband rank outside view"); return rank - 1; }
    U position(U rank) const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) {
            RankRec r;
            need(fetch_rank(rank, r), "superband position rank outside local map");
            if (!r.selected) ++outside_position_reads;
            return r.pos;
        }
#endif
        const RankRec* r = lookup(rank);
        need(r != nullptr, "superband position rank outside local map");
        if (!r->selected) ++outside_position_reads;
        return r->pos;
    }
    U successor(U rank) const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) {
            RankRec r;
            need(fetch_rank(rank, r), "superband successor rank outside local map");
            return r.succ;
        }
#endif
        const RankRec* r = lookup(rank);
        need(r != nullptr, "superband successor rank outside local map");
        return r->succ;
    }
    U previous_lcp(U rank) const {
        need(rank && rank <= m, "superband previous_lcp rank extent");
        if (rank == 1) return 0;
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) {
            RankRec r;
            need(fetch_rank(rank, r), "superband previous_lcp rank outside local map");
            if (r.selected) {
                need(r.plcp_known, "superband selected previous_lcp missing");
                return r.plcp;
            }
            RankRec p;
            need(fetch_rank(rank - 1, p), "superband previous_lcp predecessor outside local map");
            if (r.plcp_known) return r.plcp;
            ++outside_prev_lcp_calls;
            if (p.pos == r.pos) return n - r.pos;
            return raw_lce_pos(raw, n, p.pos, r.pos, raw_lce_calls, raw_lce_bytes);
        }
#endif
        const RankRec* r = lookup(rank);
        need(r != nullptr, "superband previous_lcp rank outside local map");
        if (r->selected) {
            need(r->plcp_known, "superband selected previous_lcp missing");
            return r->plcp;
        }
        const RankRec* p = lookup(rank - 1);
        need(p != nullptr, "superband previous_lcp predecessor outside local map");
        if (r->plcp_known) return r->plcp;
        ++outside_prev_lcp_calls;
        if (p->pos == r->pos) return n - r->pos;
        return raw_lce_pos(raw, n, p->pos, r->pos, raw_lce_calls, raw_lce_bytes);
    }
    rawview::Word word(U rank) const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) {
            RankRec r;
            need(fetch_rank(rank, r), "superband word rank outside local map");
            const U id = r.type_id;
            need(id < k, "superband word type id");
            return {vox[id], vox[id + 1] - vox[id], r.succ};
        }
#endif
        const RankRec* r = lookup(rank);
        need(r != nullptr, "superband word rank outside local map");
        const U id = r->type_id;
        need(id < k, "superband word type id");
        return {vox[id], vox[id + 1] - vox[id], r->succ};
    }
#ifdef PFP_PARALLEL_ROUTE_REFINE
    rawview::WordSpan span(U rank) const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) {
            RankRec r;
            need(fetch_rank(rank, r), "superband span rank outside local map");
            const U id = r.type_id;
            need(id < k, "superband span type id");
            const U p = vox[id];
            return {p, vox[id + 1] - p};
        }
#endif
        const RankRec* r = lookup(rank);
        need(r != nullptr, "superband span rank outside local map");
        const U id = r->type_id;
        need(id < k, "superband span type id");
        const U p = vox[id];
        return {p, vox[id + 1] - p};
    }
    void spans(const U* rs, rawview::WordSpan* out, U count) const {
        need(count <= 32, "span batch too large");
        for (U i = 0; i < count; ++i) out[i] = span(rs[i]);
    }
#endif
    void after_heads(const U* rs, U* out, U count) const {
        for (U i = 0; i < count; ++i) out[i] = after_head(rs[i]) - rs[i];
    }
    uint16_t predecessor(U p) const { need(p <= n, "not a text start"); return p ? raw[p - 1] : 256; }
    uint16_t at_offset(U rank, U off, U) const {
        const U j = ordinal_of(rank);
        return vocab_pred(j, off);
    }
    uint16_t before_successor(U rank, U left, U) const {
        const U j0 = ordinal_of(rank);
        need(j0, "tie before first occurrence");
        const U j = j0 - 1;
        const U stride = width_of_type(parse_ids[j]);
        need(left <= stride, "tie outside previous occurrence");
        return vocab_pred(j, stride - left);
    }
    uint16_t end_predecessor() const { return vocab_pred(m, 0); }
    // Sparse local page universe: the local Route allocates base pages only
    // for selected heads, preserving their global rank values.
    static constexpr bool sparse_rank_pages = true;
    // Selected heads in (lo,hi] in ascending rank order; O(log types + heads)
    // rather than a scan over the global rank universe.
    template <class F>
    void for_heads(U lo, U hi, F&& visit) const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) {
            auto it = std::upper_bound(head_ranks32.begin(), head_ranks32.end(), uint32_t(lo));
            size_t i = size_t(it - head_ranks32.begin());
            for (; i < head_ranks32.size() && U(head_ranks32[i]) <= hi; ++i) {
                const U r = U(head_ranks32[i]);
                auto w = word(r);
                const U owned = w.len - (w.next ? 8 : 0);
                need(owned, "superband empty representative");
                visit(r, w, owned);
            }
            return;
        }
#endif
        auto it = std::upper_bound(head_ranks.begin(), head_ranks.end(), lo);
        size_t i = size_t(it - head_ranks.begin());
        for (; i < head_ranks.size() && head_ranks[i] <= hi; ++i) {
            const U r = head_ranks[i];
            auto w = word(r);
            const U owned = w.len - (w.next ? 8 : 0);
            need(owned, "superband empty representative");
            visit(r, w, owned);
        }
    }
    bool is_head(U r) const {
        if (!r || r > m) return false;
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) {
            auto it = std::lower_bound(head_ranks32.begin(), head_ranks32.end(), uint32_t(r));
            return it != head_ranks32.end() && U(*it) == r;
        }
#endif
        auto it = std::lower_bound(head_ranks.begin(), head_ranks.end(), r);
        return it != head_ranks.end() && *it == r;
    }
    U after_head(U r) const {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) {
            RankRec rec;
            need(fetch_rank(r, rec) && rec.selected && rec.group_head && r < rec.group_end,
                 "not a group start");
            return rec.group_end;
        }
#endif
        const RankRec* rec = lookup(r);
        need(rec && rec->selected && rec->group_head && r < rec->group_end,
             "not a group start");
        // Global after_head returns the next head after r; selected groups are
        // contiguous global head groups, so for a selected rank r the next head
        // is its group end.
        return rec->group_end;
    }
    U lce(U a, U b) const {
        need(std::max(a, b) <= m, "LCE outside ranks");
        if (!a || !b) return 0;
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store_used) {
            RankRec ra, rb;
            need(fetch_rank(a, ra) && fetch_rank(b, rb),
                 "superband LCE rank outside local map");
            if (a == b) return n - ra.pos;
            const U l = std::min(a, b), r = std::max(a, b);
            RankRec rl, rr;
            need(fetch_rank(l, rl) && fetch_rank(r, rr),
                 "superband LCE endpoint rank outside local map");
            if (rl.selected && rr.selected && rl.group_head == rr.group_head &&
                rl.type_index != ~U(0) && rr.type_index != ~U(0) &&
                rl.type_index == rr.type_index) {
                ++local_lce_calls;
                U ans = 0;
                const bool ok = shared_store->group_rmq(
                    rl.group_head, rl.group_end - rl.group_head,
                    (l - rl.group_head) + 1, (r - rl.group_head) + 1, ans);
                need(ok, "superband shared group rmq extent");
                return ans == UINT64_MAX ? 0 : ans;
            }
            if (rl.pos == rr.pos) return n - rl.pos;
            return raw_lce_pos(raw, n, rl.pos, rr.pos, raw_lce_calls, raw_lce_bytes);
        }
#endif
        const RankRec* ra = lookup(a); const RankRec* rb = lookup(b);
        need(ra && rb, "superband LCE rank outside local map");
        if (a == b) return n - ra->pos;
        U l = std::min(a, b), r = std::max(a, b);
        const RankRec* rl = lookup(l); const RankRec* rr = lookup(r);
        need(rl && rr, "superband LCE endpoint rank outside local map");
        if (rl->selected && rr->selected && rl->group_head == rr->group_head &&
            rl->type_index != ~U(0) && rr->type_index != ~U(0) &&
            rl->type_index == rr->type_index) {
            need(rl->type_index < group_rmq_refs.size(), "superband group rmq index");
            const GroupRmqRef& ref = group_rmq_refs[rl->type_index];
            need(ref.base && ref.off + 2 * ref.base <= group_rmq_data.size(),
                 "superband group rmq extent");
            ++local_lce_calls;
            // Group-local PLCP range (a, b] inside one contiguous head group.
            U lo = (l - rl->group_head) + 1;
            U hi = (r - rl->group_head) + 1;
            U ans = UINT64_MAX;
            for (lo += ref.base, hi += ref.base; lo < hi; lo >>= 1, hi >>= 1) {
                if (lo & 1) ans = std::min(ans, group_rmq_data[size_t(ref.off + lo++)]);
                if (hi & 1) ans = std::min(ans, group_rmq_data[size_t(ref.off + --hi)]);
            }
            return ans == UINT64_MAX ? 0 : ans;
        }
        if (rl->pos == rr->pos) return n - rl->pos;
        return raw_lce_pos(raw, n, rl->pos, rr->pos, raw_lce_calls, raw_lce_bytes);
    }
    // Superband-local descriptor selector: true iff this owned offset's complete
    // finite key is inside [key_lo,key_hi).  Route::offsets consults this under
    // the private gate so the local Route carries only selected descriptors.
    bool offset_selected(rawview::Word w, U off) const {
        need(off < w.len, "superband descriptor offset extent");
        const uint8_t* p = vocab + w.p + off;
        const U len = w.len - off;
        if (!key_lo.empty() &&
            key_cmp(p, len, key_lo.data(), U(key_lo.size())) < 0) return false;
        if (key_hi.empty()) return true;
        return key_cmp(p, len, key_hi.data(), U(key_hi.size())) < 0;
    }
    // Exact finite key span of a descriptor (type,offset) in the vocabulary
    // buffer used as the Route/Emit text.  Used to seed the next superband's
    // first seam from the previous superband's last included key.
    void descriptor_span(U type_id, U off, U& p, U& len, bool& terminal) const {
        require(type_id < k, "superband incoming key type id extent");
        const U payload_off = vox[type_id], payload_len = vox[type_id + 1] - vox[type_id];
        require(off < payload_len, "superband incoming key offset extent");
        p = payload_off + off; len = payload_len - off; terminal = (type_id == terminal_type);
    }
    const rawview::Shard& shard(unsigned) const { refuse("superband shard not implemented"); }
    U stripe_count(unsigned) const { return 0; }
    double stripe_plcp_s(unsigned) const { return 0; }
    Big stripe_extended(unsigned) const { return 0; }
};

} // namespace superband
