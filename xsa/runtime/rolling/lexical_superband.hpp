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
#include <algorithm>
#include <array>
#include <chrono>
#include <cinttypes>
#include <cstdio>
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
    std::vector<uint8_t> get_vec() {
        const U n = get();
        require(n <= (U(1) << 20), "selection key bytes extent");
        std::vector<uint8_t> v(static_cast<size_t>(n));
        if (n) raw(v.data(), v.size());
        return v;
    }
};
inline void save_selection_file(const std::string& path, const SelectionInput& in) {
    const Manifest& m = in.mf;
    int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    require(fd >= 0, "create selection " + path + ": " + std::strerror(errno));
    SelectionWriter w(fd);
    w.what = path;
    w.raw(SELECTION_MAGIC, 8);
    w.put(SELECTION_VERSION);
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
    w.put(in.types.size());
    for (const auto& t : in.types) {
        w.put(t.id); w.put(t.head); w.put(t.freq); w.put(t.payload_off);
        w.put(t.word_len); w.put(t.width); w.put(t.selected_offsets);
    }
    w.flush();
    ::fsync(fd);
    ::close(fd);
}

inline SelectionInput load_selection_file(const std::string& path) {
    int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    require(fd >= 0, "open selection " + path + ": " + std::strerror(errno));
    SelectionReader r(fd);
    r.what = path;
    char magic[8] = {};
    r.raw(magic, 8);
    require(std::memcmp(magic, SELECTION_MAGIC, 8) == 0,
            "selection magic '" + std::string(magic, 8) + "' is incompatible; expected " +
            std::string(SELECTION_MAGIC) + " version " + std::to_string(SELECTION_VERSION) +
            " (" + path + ")");
    const U version = r.get();
    require(version == SELECTION_VERSION, "selection version " + std::to_string(version) +
            " is incompatible; expected " + std::to_string(SELECTION_VERSION));
    SelectionInput in;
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
    const U nt = r.get();
    require(nt <= (U(1) << 32), "selection type count extent");
    in.types.resize(static_cast<size_t>(nt));
    for (auto& t : in.types) {
        t.id = r.get(); t.head = r.get(); t.freq = r.get(); t.payload_off = r.get();
        t.word_len = r.get(); t.width = r.get(); t.selected_offsets = r.get();
    }
    if (r.bpos < r.blen) require(false, "selection file has trailing bytes: " + path);
    char extra = 0;
    const ssize_t more = ::read(fd, &extra, 1);
    require(more == 0, "selection file has trailing bytes: " + path);
    ::close(fd);
    m.key_lo_hex = hex_prefix(in.key_lo, 128);
    m.key_hi_hex = hex_prefix(in.key_hi, 128);
    m.selection_mode = "precomputed";
    in.valid = true;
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
    std::vector<U> sel_plcp;                 // previous_lcp for selected ranks (rank 1 -> 0)
    std::vector<U> rmq;                      // segment tree over sel_plcp (same-group queries)
    U rmq_base = 0;
    std::vector<U> head_bits;                // selected head bitset over global ranks
    std::vector<U> head_ranks, head_ends;    // selected heads, aligned
    const char* const scratch_dir;
    rawview::Stats stats;
    rawview::Stop stop;
    U local_control_bytes = 0, local_scratch_bytes = 0;
    mutable U raw_lce_calls = 0, raw_lce_bytes = 0, local_lce_calls = 0;
    mutable U outside_position_reads = 0, outside_prev_lcp_calls = 0;

    static double now_s() {
        return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
    }
    SuperbandView(const std::string& raw_path, const std::string& cols,
                  const std::vector<uint8_t>& key_hi_, rawview::Stop guard,
                  const char* scratch = nullptr)
        : SuperbandView(raw_path, cols, {}, key_hi_, guard, scratch, nullptr, false) {}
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
                  bool build_maps = true)
        : key_lo(key_lo_), key_hi(key_hi_), have_boundary_input(incoming != nullptr),
          scratch_dir(scratch), stop(guard) {
        if (!key_hi.empty() && !key_lo.empty())
            require(key_cmp(key_lo.data(), U(key_lo.size()), key_hi.data(), U(key_hi.size())) < 0,
                    "superband key interval [key_lo,key_hi) is empty or reversed");
        open_inputs(raw_path, cols);
        const double ts = now_s();
        scan_manifest();
        scan_s = now_s() - ts;
        const double te = now_s();
        compute_edges();
        edge_s = now_s() - te;
        const double tb = now_s();
        if (incoming) apply_boundary_input(*incoming);
        else if (require_incoming && !key_lo.empty())
            refuse_band("a non-prefix lexical superband needs the previous superband boundary/carry state");
        boundary_s = now_s() - tb;
        if (build_maps) {
            const double tr = now_s();
            build_rank_maps();
            rank_s = now_s() - tr;
        }
        fill_stats();
    }
    // W33 precomputed-selection constructor: skip scan_manifest() entirely.
    SuperbandView(const std::string& raw_path, const std::string& cols,
                  const SelectionInput& sel, rawview::Stop guard, const char* scratch = nullptr,
                  const BoundaryInput* incoming = nullptr, bool require_incoming = false,
                  bool build_maps = true)
        : key_lo(sel.key_lo), key_hi(sel.key_hi), have_boundary_input(incoming != nullptr),
          scratch_dir(scratch), stop(guard) {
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
        types = sel.types;
        min_group = sel.min_group;
        max_group = sel.max_group;
        first_exc_group = sel.first_exc_group;
        require(!types.empty(), "precomputed selection has no selected types");
        const double te = now_s();
        compute_edges();
        edge_s = now_s() - te;
        const double tb = now_s();
        if (incoming) apply_boundary_input(*incoming);
        else if (require_incoming && !key_lo.empty())
            refuse_band("a non-prefix lexical superband needs the previous superband boundary/carry state");
        boundary_s = now_s() - tb;
        if (build_maps) {
            const double tr = now_s();
            build_rank_maps();
            rank_s = now_s() - tr;
        }
        mf.selection_mode = "precomputed";
        scanned_shapes = sel.scanned_shapes;
        scanned_types = sel.scanned_types;
        scanned_bytes = sel.scanned_bytes;
        fill_stats();
    }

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

    U ordinal_of(U rank) const {
        const auto it = lookup(rank);
        need(it != nullptr, "superband rank outside local map");
        if (!it->selected) ++outside_position_reads;
        return it->ordinal;
    }
    const RankRec* lookup(U rank) const {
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
        head_bits.assign(size_t(divup(m, 64)), 0);
        head_ranks.clear(); head_ends.clear();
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
            head_bits[size_t((h - 1) / 64)] |= U(1) << ((h - 1) % 64);
            head_ranks.push_back(h);
            head_ends.push_back(h + types[i].freq);
        }
        // Select ranks are already sorted; assign their local indices.
        size_t si = 0;
        for (size_t i = 0; i < ranks.size(); ++i)
            if (ranks[i].selected) ranks[i].sel_index = si++;
        need(si == sel_ranks.size(), "superband selected rank count");
        sel_plcp.assign(sel_ranks.size(), 0);
        for (size_t si2 = 0; si2 < sel_ranks.size(); ++si2) {
            const U r = sel_ranks[si2];
            if (r <= 1) { sel_plcp[si2] = 0; continue; }
            const RankRec* cur = lookup(r);
            const RankRec* prev = lookup(r - 1);
            need(cur && prev, "superband local PLCP predecessor missing");
            sel_plcp[si2] = (cur->pos == prev->pos) ? n - cur->pos
                          : raw_lce_pos(raw, n, cur->pos, prev->pos, raw_lce_calls, raw_lce_bytes);
            lookup_mut(r)->plcp = sel_plcp[si2];
        }
        // Local RMQ segment tree over selected-rank PLCP values.  Valid for
        // selected ranks inside one contiguous global head group; cross-group
        // LCE uses exact raw-text fallback because unselected rank gaps are not
        // represented in sel_plcp.
        rmq_base = 1; while (rmq_base < sel_plcp.size()) rmq_base <<= 1;
        rmq.assign(rmq_base * 2, UINT64_MAX);
        for (size_t i = 0; i < sel_plcp.size(); ++i) rmq[rmq_base + i] = sel_plcp[i];
        for (U i = rmq_base; i-- > 1;) rmq[i] = std::min(rmq[i * 2], rmq[i * 2 + 1]);
        local_control_bytes = narrow_bytes();
    }
    U narrow_bytes() const { return sizeof(*this) + Big(types.capacity()) * sizeof(TypeSel)
        + Big(ranks.capacity()) * sizeof(RankRec) + Big(sel_ranks.capacity() + sel_plcp.capacity() + rmq.capacity()) * sizeof(U)
        + Big(head_bits.capacity() + head_ranks.capacity() + head_ends.capacity()) * sizeof(U); }
    void fill_stats() {
        stats.owned = mf.descriptor_count;
        stats.groups = mf.type_count;
        stats.tape = 0;
        stats.high = 0; stats.max_h = 0;
        mf.metadata_bytes = local_control_bytes;
        local_scratch_bytes = narrow_bytes();
    }
    U local_rank_count() const { return U(sel_ranks.size()); }
    U local_rank_lo() const { return sel_ranks.empty() ? 0 : sel_ranks.front(); }
    U local_rank_hi() const { return sel_ranks.empty() ? 0 : sel_ranks.back(); }
    U metadata_bytes() const { return local_control_bytes; }
    const Manifest& manifest() const { return mf; }

    // ---- rawview::View surface -------------------------------------------
    U control_bytes() const { return local_control_bytes; }
    U scratch_bytes() const { return local_scratch_bytes; }
    U scratch_peak_bytes() const { return local_scratch_bytes; }
    U slot(U rank) const { need(rank && rank <= m, "superband rank outside view"); return rank - 1; }
    U position(U rank) const {
        const RankRec* r = lookup(rank);
        need(r != nullptr, "superband position rank outside local map");
        if (!r->selected) ++outside_position_reads;
        return r->pos;
    }
    U successor(U rank) const {
        const RankRec* r = lookup(rank);
        need(r != nullptr, "superband successor rank outside local map");
        return r->succ;
    }
    U previous_lcp(U rank) const {
        need(rank && rank <= m, "superband previous_lcp rank extent");
        if (rank == 1) return 0;
        const RankRec* r = lookup(rank);
        need(r != nullptr, "superband previous_lcp rank outside local map");
        if (r->selected) {
            if (r->sel_index < sel_plcp.size()) return sel_plcp[size_t(r->sel_index)];
        }
        ++outside_prev_lcp_calls;
        const RankRec* p = lookup(rank - 1);
        need(p != nullptr, "superband previous_lcp predecessor outside local map");
        if (p->pos == r->pos) return n - r->pos;
        return raw_lce_pos(raw, n, p->pos, r->pos, raw_lce_calls, raw_lce_bytes);
    }
    rawview::Word word(U rank) const {
        const RankRec* r = lookup(rank);
        need(r != nullptr, "superband word rank outside local map");
        const U id = r->type_id;
        need(id < k, "superband word type id");
        return {vox[id], vox[id + 1] - vox[id], r->succ};
    }
#ifdef PFP_PARALLEL_ROUTE_REFINE
    rawview::WordSpan span(U rank) const {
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
    bool is_head(U r) const {
        if (!r || r > m) return false;
        return (head_bits[size_t((r - 1) / 64)] >> ((r - 1) % 64)) & 1;
    }
    U after_head(U r) const {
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
        const RankRec* ra = lookup(a); const RankRec* rb = lookup(b);
        need(ra && rb, "superband LCE rank outside local map");
        if (a == b) return n - ra->pos;
        U l = std::min(a, b), r = std::max(a, b);
        const RankRec* rl = lookup(l); const RankRec* rr = lookup(r);
        need(rl && rr, "superband LCE endpoint rank outside local map");
        if (rl->selected && rr->selected && rl->group_head == rr->group_head &&
            rl->sel_index != ~U(0) && rr->sel_index != ~U(0)) {
            ++local_lce_calls;
            U lo = rl->sel_index + 1, hi = rr->sel_index + 1; // min sel_plcp[lo..hi)
            U ans = UINT64_MAX;
            for (lo += rmq_base, hi += rmq_base; lo < hi; lo >>= 1, hi >>= 1) {
                if (lo & 1) ans = std::min(ans, rmq[lo++]);
                if (hi & 1) ans = std::min(ans, rmq[--hi]);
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
