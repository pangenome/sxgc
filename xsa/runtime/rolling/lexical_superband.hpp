#pragma once
// W28 private lexical-superband vertical slice.
//
// A lexical superband is a contiguous complete-finite-key interval
// [key_lo,key_hi) closed under equal complete finite keys.  This header builds
// the prefix manifest and an exact local rawview::View surface over the sparse
// global occurrence/head-rank groups needed by the selected descriptors.  It
// uses the input columns only (no global View scratch and no global Route or
// postings).  The public/default path never includes this file.
#ifndef PFP_LEXICAL_SUPERBAND
#error "lexical_superband.hpp is private to the gated PFP_LEXICAL_SUPERBAND prototype"
#endif

#include "raw_rank_view64.hpp"
#ifdef PFP_SHAPE_RADIX_DIRECTORY
#include "shape_radix_directory.hpp"
#endif
#include <algorithm>
#include <array>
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
};

struct Manifest {
    U n = 0, m = 0, k = 0, terminal_type = 0;
    std::string key_lo_hex;
    std::string key_hi_hex;
    U row_base = 0, rows = 0, run_base = 0;
    U descriptor_count = 0, descriptor_rows = 0;
    U type_count = 0, type_lo = ~U(0), type_hi = 0;
    U rank_lo = ~U(0), rank_hi = 0, rank_count = 0;
    U head_group_count = 0;
    U excluded_descriptors = 0, excluded_rows = 0;
    U total_descriptors = 0, total_rows = 0;
    bool closure_ok = false, equal_split = false;
    std::vector<uint8_t> last_included_key, first_excluded_key;
    std::array<U, 256> radix_descriptors{}, radix_rows{};
    U last_included_type = ~U(0), last_included_off = 0;
    U first_excluded_type = ~U(0), first_excluded_off = 0;
    U row0_p = 0, row0_h = 0, row0_b = 0;
    U metadata_bytes = 0;
};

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
    std::vector<uint8_t> key_hi;
    Manifest mf;
    std::vector<TypeSel> types;
    std::vector<RankRec> ranks;              // all local/needed global ranks, sorted by rank
    std::vector<U> sel_ranks;                // selected occurrence ranks, sorted
    std::vector<U> sel_plcp;                 // previous_lcp for selected ranks (rank 1 -> 0)
    std::vector<U> rmq;                      // segment tree over sel_plcp (same-group queries)
    U rmq_base = 0;
    std::vector<U> head_ranks;               // selected heads, sorted, aligned with types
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

    SuperbandView(const std::string& raw_path, const std::string& cols,
                  const std::vector<uint8_t>& key_hi_, rawview::Stop guard,
                  const char* scratch = nullptr,
                  const std::string& dir_path = std::string(),
                  bool boundary_probe = true)
        : key_hi(key_hi_), scratch_dir(scratch), stop(guard) {
        need(!key_hi.empty(), "superband key_hi must be nonempty");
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
        build_rank_maps();
        fill_stats();
    }

    void scan_manifest() {
        mf.n = n; mf.m = m; mf.k = k;
        mf.key_hi_hex = hex_prefix(key_hi, 128);
        mf.key_lo_hex = "";
        U slot = 0;
        Big owned_bytes = 0;
        U eof = k;
        bool have_sel = false, have_exc = false;
        U last_sel_type = 0, last_sel_off = 0, first_exc_type = 0, first_exc_off = 0;
        const uint8_t* last_sel_p = nullptr; U last_sel_len = 0;
        const uint8_t* first_exc_p = nullptr; U first_exc_len = 0;
        auto consider_sel = [&](U id, U off, const uint8_t* p, U len) {
            if (!have_sel || key_cmp(last_sel_p, last_sel_len, p, len) < 0) {
                have_sel = true; last_sel_p = p; last_sel_len = len;
                last_sel_type = id; last_sel_off = off;
            }
        };
        auto consider_exc = [&](U id, U off, const uint8_t* p, U len) {
            if (!have_exc || key_cmp(p, len, first_exc_p, first_exc_len) < 0) {
                have_exc = true; first_exc_p = p; first_exc_len = len;
                first_exc_type = id; first_exc_off = off;
            }
        };
        for (U id = 0; id < k; ++id) {
            const U p = refs[3 * id], width = refs[3 * id + 1], freq = refs[3 * id + 2];
            need(p < n && width && width <= n - p && freq && freq <= m - slot,
                  "superband reference extent");
            const bool last = width == n - p;
            if (last) { need(eof == k && freq == 1, "nonunique terminal phrase"); eof = id; }
            else need(n - p - width >= 8, "truncated overlap");
            const U payload_off = vox[id], payload_end = vox[id + 1];
            need(payload_end >= payload_off && payload_end <= vocab_bytes, "superband vocab offsets");
            const U payload_len = payload_end - payload_off;
            need(payload_len == width + (last ? 0 : 8), "superband vocab stride/overlap");
            owned_bytes += Big(width) * freq;
            const U head = slot + 1;
            U selected = 0;
            const uint8_t* payload = vocab + payload_off;
            auto select_one = [&](U off) {
                const uint8_t* kp = payload + off;
                const U klen = payload_len - off;
                const bool in = key_cmp(kp, klen, key_hi.data(), U(key_hi.size())) < 0;
                if (in) { ++selected; consider_sel(id, off, kp, klen); }
                else { ++mf.excluded_descriptors; consider_exc(id, off, kp, klen); }
            };
            if (key_hi.size() == 1) {
                const uint8_t th = key_hi[0];
                for (U off = 0; off < width; ++off) {
                    const uint8_t b = payload[off];
                    ++mf.radix_descriptors[b]; mf.radix_rows[b] += freq;
                    if (b < th) { ++selected; consider_sel(id, off, payload + off, payload_len - off); }
                    else { ++mf.excluded_descriptors; consider_exc(id, off, payload + off, payload_len - off); }
                }
            } else {
                for (U off = 0; off < width; ++off) {
                    const uint8_t b = payload[off];
                    ++mf.radix_descriptors[b]; mf.radix_rows[b] += freq;
                    select_one(off);
                }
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
        need(eof < k && slot == m && owned_bytes == Big(n), "superband dictionary census");
        terminal_type = eof;
        mf.terminal_type = eof;
        mf.total_descriptors = U(0);
        for (U id = 0; id < k; ++id) mf.total_descriptors += refs[3 * id + 1];
        mf.total_rows = n;
        mf.excluded_rows = mf.total_rows - mf.descriptor_rows;
        need(mf.descriptor_count + mf.excluded_descriptors == mf.total_descriptors,
              "superband descriptor partition");
        need(have_sel && have_exc, "superband prefix partition needs both sides");
        need(key_cmp(last_sel_p, last_sel_len, first_exc_p, first_exc_len) < 0,
              "superband key boundary is not closed");
        mf.closure_ok = true;
        mf.equal_split = false;
        mf.last_included_key.assign(last_sel_p, last_sel_p + last_sel_len);
        mf.first_excluded_key.assign(first_exc_p, first_exc_p + first_exc_len);
        mf.last_included_type = last_sel_type; mf.last_included_off = last_sel_off;
        mf.first_excluded_type = first_exc_type; mf.first_excluded_off = first_exc_off;
        mf.row_base = 0; mf.run_base = 0;
        mf.rows = mf.descriptor_rows + 1; // row 0 is the END-predecessor sentinel
        mf.row0_p = n; mf.row0_h = 0;
        mf.row0_b = vocab_pred(m, 0);
        need(types.size() <= k && mf.rank_count <= m, "superband selection extent");
    }

#ifdef PFP_SHAPE_RADIX_DIRECTORY
    // Exact W30 directory selector path: selection and type head-rank groups
    // come from the shared shape<->radix directory; only selected types and
    // shapes are visited.  No global vocab/refs rescan for narrow partitions.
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
        mf.key_hi_hex = hex_prefix(key_hi, 128);
        mf.key_lo_hex = "";
        srdir::Selector sel(*dir, cols);
        std::vector<uint8_t> lo;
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
        };
        sel.run(lo, key_hi, sink, sel_stats_);
        need(!types.empty(), "superband directory selected no types");
        need(sel_stats_.descriptors > 0 && sel_stats_.excluded_descriptors > 0,
             "superband directory interval needs both sides");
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
        need(sel_stats_.last_included_key_len > 0, "superband directory last included key");
        mf.last_included_key = sel_stats_.last_included_key;
        mf.last_included_type = sel_stats_.last_included_type;
        mf.last_included_off = sel_stats_.last_included_off;
        if (boundary_probe) {
            probe_first_excluded();
            if (sel_stats_.first_excluded_key_len > 0) {
                need(key_cmp(mf.first_excluded_key.data(), U(mf.first_excluded_key.size()),
                             sel_stats_.first_excluded_key.data(),
                             U(sel_stats_.first_excluded_key.size())) <= 0,
                     "superband boundary probe exceeds observed first excluded key");
            }
        } else if (sel_stats_.first_excluded_key_len > 0) {
            mf.first_excluded_key = sel_stats_.first_excluded_key;
            mf.first_excluded_type = sel_stats_.first_excluded_type;
            mf.first_excluded_off = sel_stats_.first_excluded_off;
        }
        if (!mf.first_excluded_key.empty()) {
            need(key_cmp(mf.last_included_key.data(), U(mf.last_included_key.size()),
                         mf.first_excluded_key.data(), U(mf.first_excluded_key.size())) < 0,
                 "superband directory key boundary is not closed");
        } else {
            need(!boundary_probe, "superband directory missing boundary witness");
        }
        mf.closure_ok = true;
        mf.equal_split = false;
        mf.excluded_rows = mf.total_rows - mf.descriptor_rows;
        mf.row_base = 0; mf.run_base = 0;
        mf.rows = mf.descriptor_rows + 1;
        mf.row0_p = n; mf.row0_h = 0;
        mf.row0_b = vocab_pred(m, 0);
        need(mf.radix_rows[h.end_pred_byte] >= 1, "superband directory terminal end byte");
    }

    // Minimum excluded complete finite key at or above key_hi, for the manifest
    // boundary contract, using the directory census to pick the boundary
    // first/second byte and one sequential vocab payload scan for its shape.
    void probe_first_excluded() {
        const auto& h = dir->header();
        unsigned h0 = key_hi.empty() ? 0 : key_hi[0];
        unsigned b0 = 256;
        if (key_hi.size() <= 1) {
            for (unsigned b = h0; b < 256; ++b)
                if (dir->first(b).desc) { b0 = b; break; }
        } else {
            for (unsigned b = h0 + 1; b < 256; ++b)
                if (dir->first(b).desc) { b0 = b; break; }
        }
        need(b0 < 256, "superband boundary probe first byte");
        U best_type = ~U(0), best_off = 0, best_len = 0;
        const uint8_t* best_p = nullptr;
        auto consider = [&](U t, U off, const uint8_t* kp, U klen) {
            if (!key_hi.empty() &&
                key_cmp(kp, klen, key_hi.data(), U(key_hi.size())) < 0) return;
            if (best_type == ~U(0) ||
                key_cmp(kp, klen, best_p, best_len) < 0) {
                best_type = t; best_off = off; best_p = kp; best_len = klen;
            }
        };
        const srdir::FirstNode& node = dir->first(b0);
        if (b0 == h.end_pred_byte && h.short_key_desc > 0) {
            const uint8_t* kp = vocab + vox[terminal_type + 1] - 1;
            consider(terminal_type, h.terminal_width - 1, kp, 1);
        } else {
            need(node.pair_count > 0, "superband boundary probe child");
            const srdir::ChildEntry ce = dir->child_entry(node.pair_first);
            need((ce.key >> 8) == b0 && ce.desc > 0, "superband boundary probe child key");
            const unsigned b2 = unsigned(ce.key & 255);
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
                    const U width = plen - (cur == terminal_type ? 0 : 8);
                    const U off = foff - vox[cur];
                    if (off < width) consider(cur, off, q, plen - off);
                }
                p = q + 1;
            }
        }
        need(best_type != ~U(0), "superband boundary probe no excluded key");
        mf.first_excluded_key.assign(best_p, best_p + best_len);
        mf.first_excluded_type = best_type;
        mf.first_excluded_off = best_off;
    }

    const srdir::SelectStats& select_stats() const { return sel_stats_; }
    bool directory_used() const { return used_directory; }
#endif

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
        + Big(head_ranks.capacity()) * sizeof(U); }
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
    // Sparse local page universe: the local Route allocates base pages only
    // for selected heads, preserving their global rank values.
    static constexpr bool sparse_rank_pages = true;
    // Selected heads in (lo,hi] in ascending rank order; O(log types + heads)
    // rather than a scan over the global rank universe.
    template <class F>
    void for_heads(U lo, U hi, F&& visit) const {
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
        auto it = std::lower_bound(head_ranks.begin(), head_ranks.end(), r);
        return it != head_ranks.end() && *it == r;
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
        return key_cmp(p, len, key_hi.data(), U(key_hi.size())) < 0;
    }
    const rawview::Shard& shard(unsigned i) const { refuse("superband shard not implemented"); }
    U stripe_count(unsigned) const { return 0; }
    double stripe_plcp_s(unsigned) const { return 0; }
    Big stripe_extended(unsigned) const { return 0; }
};

} // namespace superband
