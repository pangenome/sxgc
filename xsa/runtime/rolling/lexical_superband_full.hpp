#pragma once
// W33 private full-corpus multi-superband prototype header.
//
// Partitions the complete complete-finite-key interval [empty, empty) into
// ordered closed superbands using the W30 shape-radix directory census
// (1-byte/2-byte exact census plus one streaming pass per refinement level for
// oversized prefix blocks), then runs ONE shared sequential vocab/phrases.ref
// pass to build every band's exact selection/manifest input without rescanning
// the vocabulary per band.  This is the private prototype only; no default
// product build includes this header.
#ifndef PFP_LEXICAL_SUPERBAND
#error "lexical_superband_full.hpp is private to the gated PFP_LEXICAL_SUPERBAND prototype"
#endif
#ifndef PFP_SHAPE_RADIX_DIRECTORY
#error "lexical_superband_full.hpp requires the gated PFP_SHAPE_RADIX_DIRECTORY prototype"
#endif
#ifndef PFP_LEXICAL_SUPERBAND_FULL
#error "lexical_superband_full.hpp is private to the gated PFP_LEXICAL_SUPERBAND_FULL prototype"
#endif

#include "lexical_superband.hpp"
#include "shape_radix_directory.hpp"
#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdio>
#include <cstring>
#include <map>
#include <memory>
#include <string>
#include <utility>
#include <vector>

namespace superbandfull {

using superband::U;
using superband::Big;
using superband::require;
using superband::refuse_band;
using superband::key_cmp;
using superband::hex_prefix;

struct Atom {
    std::vector<uint8_t> lo;       // lower bound of the atom interval
    uint64_t rows = 0, desc = 0;
    bool exact = false;            // exact complete key atom (indivisible for equal-key closure)
};

struct PlanBand {
    std::vector<uint8_t> lo, hi;
    uint64_t rows = 0, desc = 0;
};

struct Plan {
    uint64_t n = 0, m = 0, k = 0, descriptors = 0, terminal_type = 0;
    uint64_t target_rows = 0;
    std::vector<PlanBand> bands;
};

inline std::string json_escape_hex(const std::vector<uint8_t>& v) {
    return hex_prefix(v, size_t(-1));
}

inline std::vector<Atom> directory_atoms(srdir::Directory& dir, uint64_t target_rows,
                                         std::vector<Atom>& over) {
    std::vector<Atom> atoms;
    over.clear();
    for (unsigned b = 0; b < 256; ++b) {
        const srdir::FirstNode& n = dir.first(b);
        if (n.rows == 0 && n.desc == 0) continue;
        require(n.rows > 0 && n.desc > 0, "directory first-node census");
        uint64_t child_rows = 0, child_desc = 0;
        std::vector<std::pair<unsigned, srdir::ChildEntry>> kids;
        for (U j = 0; j < n.pair_count; ++j) {
            const srdir::ChildEntry e = dir.child_entry(n.pair_first + j);
            require((e.key >> 8) == b, "directory child key base");
            const unsigned b2 = unsigned(e.key & 255);
            kids.push_back({b2, e});
            child_rows += e.rows;
            child_desc += e.desc;
        }
        require(child_rows <= n.rows && child_desc <= n.desc, "directory child census overrun");
        const uint64_t short_rows = n.rows - child_rows;
        const uint64_t short_desc = n.desc - child_desc;
        auto add_prefix = [&](const std::vector<uint8_t>& p, uint64_t rows, uint64_t desc) {
            std::vector<uint8_t> lo, hi;
            srdir::prefix_interval(p, lo, hi);
            Atom a;
            a.lo = std::move(lo);
            a.rows = rows; a.desc = desc; a.exact = false;
            atoms.push_back(std::move(a));
        };
        auto add_exact = [&](const std::vector<uint8_t>& key, uint64_t rows, uint64_t desc) {
            Atom a;
            a.lo = key;
            a.rows = rows; a.desc = desc; a.exact = true;
            atoms.push_back(std::move(a));
        };
        if (n.rows <= target_rows) {
            add_prefix(std::vector<uint8_t>{uint8_t(b)}, n.rows, n.desc);
            continue;
        }
        if (short_desc || short_rows) {
            std::vector<uint8_t> k{uint8_t(b)};
            add_exact(k, short_rows, short_desc);
        }
        for (const auto& kv : kids) {
            const unsigned b2 = kv.first;
            const srdir::ChildEntry& e = kv.second;
            std::vector<uint8_t> p{uint8_t(b), uint8_t(b2)};
            if (e.rows <= target_rows) add_prefix(p, e.rows, e.desc);
            else {
                Atom a;
                a.lo = std::move(p);
                a.rows = e.rows; a.desc = e.desc; a.exact = false;
                over.push_back(std::move(a));
            }
        }
    }
    return atoms;
}

// One exact streaming split pass for a prefix-free set of over-target prefix
// atoms.  Every owned shape is classified by the longest matching target
// prefix and its next byte (or as the exact key when the key ends at the
// prefix).  Returns the replacement atoms; any child still larger than the
// target is appended to `next_over`.
inline std::vector<Atom> split_over_target(const std::string& cols,
                                           const srdir::DirHeader& hdr,
                                           const std::vector<Atom>& targets,
                                           uint64_t target_rows,
                                           std::vector<Atom>& next_over) {
    require(!targets.empty(), "split_over_target called with no targets");
    next_over.clear();
    std::vector<Atom> out;
    struct TrieNode {
        std::array<int, 256> ch;
        int target = -1;
        TrieNode() { ch.fill(-1); }
    };
    std::vector<TrieNode> trie(1);
    std::vector<int> node_of(targets.size(), -1);
    for (size_t ti = 0; ti < targets.size(); ++ti) {
        const auto& p = targets[ti].lo;
        require(!p.empty(), "split target prefix is empty");
        int node = 0;
        for (uint8_t b : p) {
            int nx = trie[node].ch[b];
            if (nx < 0) {
                nx = int(trie.size());
                trie[node].ch[b] = nx;
                trie.emplace_back();
            }
            node = nx;
            require(trie[node].target < 0, "split targets are not prefix-free");
        }
        require(trie[node].target < 0, "duplicate split target prefix");
        trie[node].target = int(ti);
        node_of[ti] = node;
    }
    const size_t T = targets.size();
    std::vector<uint64_t> self_rows(T, 0), self_desc(T, 0);
    std::vector<std::array<uint64_t, 256>> child_rows(T), child_desc(T);
    for (auto& a : child_rows) a.fill(0);
    for (auto& a : child_desc) a.fill(0);
    srdir::SelectStats st;
    srdir::ColumnStream cs;
    cs.open(cols, hdr, st);
    srdir::RefRec r;
    const uint8_t* payload = nullptr;
    U plen = 0, t = 0;
    while (cs.next(r, payload, plen, t)) {
        require(r.width > 0 && r.freq > 0, "split columns refs");
        for (U off = 0; off < r.width; ++off) {
            const uint8_t* kp = payload + off;
            const U klen = plen - off;
            require(klen >= 1, "split key length");
            int node = 0;
            for (U i = 0; i < klen; ++i) {
                const int nx = trie[node].ch[kp[i]];
                if (nx < 0) { node = -1; break; }
                node = nx;
                const int tgt = trie[node].target;
                if (tgt >= 0) {
                    if (i + 1 == klen) {
                        self_desc[size_t(tgt)]++;
                        self_rows[size_t(tgt)] += r.freq;
                    } else {
                        const unsigned c = kp[i + 1];
                        child_desc[size_t(tgt)][c]++;
                        child_rows[size_t(tgt)][c] += r.freq;
                    }
                    node = -1;
                    break;
                }
            }
        }
    }
    cs.finish();
    for (size_t ti = 0; ti < T; ++ti) {
        uint64_t rt = 0, dt = 0;
        if (self_desc[ti] || self_rows[ti]) {
            require(self_rows[ti] > 0 && self_desc[ti] > 0, "split self census");
            Atom a;
            a.lo = targets[ti].lo;
            a.rows = self_rows[ti]; a.desc = self_desc[ti]; a.exact = true;
            out.push_back(std::move(a));
            rt += self_rows[ti]; dt += self_desc[ti];
        }
        for (unsigned c = 0; c < 256; ++c) {
            if (!child_desc[ti][c] && !child_rows[ti][c]) continue;
            require(child_rows[ti][c] > 0 && child_desc[ti][c] > 0, "split child census");
            std::vector<uint8_t> p = targets[ti].lo;
            p.push_back(uint8_t(c));
            if (child_rows[ti][c] <= target_rows) {
                std::vector<uint8_t> lo, hi;
                srdir::prefix_interval(p, lo, hi);
                Atom a;
                a.lo = std::move(lo);
                a.rows = child_rows[ti][c]; a.desc = child_desc[ti][c]; a.exact = false;
                out.push_back(std::move(a));
            } else {
                Atom a;
                a.lo = std::move(p);
                a.rows = child_rows[ti][c]; a.desc = child_desc[ti][c]; a.exact = false;
                next_over.push_back(std::move(a));
            }
            rt += child_rows[ti][c]; dt += child_desc[ti][c];
        }
        require(rt == targets[ti].rows && dt == targets[ti].desc,
             "split prefix row/descriptor census disagrees with directory");
    }
    return out;
}

inline Plan plan_bands(srdir::Directory& dir, const std::string& cols,
                       uint64_t n_raw, uint64_t target_rows,
                       std::vector<std::string>& trace) {
    const srdir::DirHeader& h = dir.header();
    require(h.n == n_raw, "directory corpus extent differs from raw size");
    require(target_rows > 0, "partition target rows must be positive");
    std::vector<Atom> over;
    std::vector<Atom> atoms = directory_atoms(dir, target_rows, over);
    int depth_level = 0;
    while (!over.empty()) {
        if (++depth_level > 64) break;
        uint64_t over_rows = 0;
        for (const auto& a : over) over_rows += a.rows;
        char buf[192];
        std::snprintf(buf, sizeof buf, "refine level=%d over_target_prefixes=%zu over_target_rows=%" PRIu64,
                      depth_level, over.size(), over_rows);
        trace.emplace_back(buf);
        std::vector<Atom> next_over;
        std::vector<Atom> added = split_over_target(cols, h, over, target_rows, next_over);
        atoms.insert(atoms.end(), added.begin(), added.end());
        over.swap(next_over);
    }
    // Prefix atoms that could not be split further stay as oversized atoms.
    for (auto& a : over) atoms.push_back(std::move(a));
    std::sort(atoms.begin(), atoms.end(), [](const Atom& a, const Atom& b) {
        return std::lexicographical_compare(a.lo.begin(), a.lo.end(), b.lo.begin(), b.lo.end());
    });
    for (size_t i = 1; i < atoms.size(); ++i)
        require(atoms[i].lo != atoms[i - 1].lo, "partition atom lower bounds are not unique");
    Plan plan;
    plan.n = h.n; plan.m = h.m; plan.k = h.k;
    plan.descriptors = h.descriptors; plan.terminal_type = h.terminal_type;
    plan.target_rows = target_rows;
    std::vector<PlanBand> bands;
    PlanBand cur;
    uint64_t cur_rows = 0;
    bool have = false;
    for (const Atom& a : atoms) {
        require(a.rows > 0 && a.desc > 0, "partition atom is empty");
        if (have && cur_rows + a.rows > target_rows) {
            bands.push_back(cur);
            cur = PlanBand{};
            cur_rows = 0;
            have = false;
        }
        if (!have) {
            cur.lo = a.lo;
            have = true;
        }
        cur.rows += a.rows;
        cur.desc += a.desc;
        cur_rows += a.rows;
    }
    if (have) bands.push_back(cur);
    require(!bands.empty(), "partition produced no bands");
    for (size_t i = 0; i + 1 < bands.size(); ++i) bands[i].hi = bands[i + 1].lo;
    bands.back().hi.clear();
    bands[0].lo.clear();
    uint64_t rows_sum = 0, desc_sum = 0;
    for (size_t i = 0; i < bands.size(); ++i) {
        rows_sum += bands[i].rows;
        desc_sum += bands[i].desc;
        require(bands[i].rows > 0 && bands[i].desc > 0, "partition band is empty");
        if (!bands[i].hi.empty())
            require(key_cmp(bands[i].lo.data(), U(bands[i].lo.size()),
                         bands[i].hi.data(), U(bands[i].hi.size())) < 0,
                 "partition band bounds are not increasing");
        if (i > 0)
            require(key_cmp(bands[i - 1].lo.data(), U(bands[i - 1].lo.size()),
                         bands[i].lo.data(), U(bands[i].lo.size())) < 0,
                 "partition band lower bounds are not increasing");
    }
    require(rows_sum == h.n, "partition row total differs from corpus n");
    require(desc_sum == h.descriptors, "partition descriptor total differs from corpus");
    plan.bands = std::move(bands);
    return plan;
}

// ---- shared multi-band exact selection pass -------------------------------

struct BandAcc {
    uint64_t desc_count = 0, desc_rows = 0;
    uint64_t type_count = 0, type_lo = ~U(0), type_hi = 0;
    uint64_t rank_lo = ~U(0), rank_hi = 0, rank_count = 0, head_group_count = 0;
    bool have_sel = false;
    std::vector<uint8_t> first_key, last_key, last_excluded_left_key, first_excluded_key;
    bool first_term = false, last_term = false, left_term = false, right_term = false;
    uint64_t first_type = ~U(0), first_off = 0, last_type = ~U(0), last_off = 0;
    uint64_t last_excluded_left_type = ~U(0), last_excluded_left_off = 0;
    uint64_t first_excluded_type = ~U(0), first_excluded_off = 0;
    std::vector<superband::GroupDesc> min_group, max_group, first_exc_group;
    int type_tmp_fd = -1;
    std::vector<uint8_t> type_tmp_buf;
    uint64_t type_records = 0;
};

struct SelectSummary {
    uint64_t n = 0, m = 0, k = 0, descriptors = 0, terminal_type = 0;
    uint64_t bands = 0, selected_type_band_pairs = 0, selected_type_records = 0;
    uint64_t census_desc = 0, census_rows = 0;
    uint64_t selection_file_bytes = 0;
    bool compact_selection = false;
    double scan_s = 0, finalize_s = 0;
    std::vector<std::string> messages;
};

inline void acc_type_record(BandAcc& a, const superband::TypeSel& rec) {
    static_assert(sizeof(superband::TypeSel) == 7 * 8, "TypeSel wire size");
    const uint8_t* p = reinterpret_cast<const uint8_t*>(&rec);
    a.type_tmp_buf.insert(a.type_tmp_buf.end(), p, p + sizeof(rec));
    ++a.type_records;
    if (a.type_tmp_buf.size() >= (1u << 20)) {
        superband::selection_write_all(a.type_tmp_fd, a.type_tmp_buf.data(),
                                       a.type_tmp_buf.size(), "type temp");
        a.type_tmp_buf.clear();
    }
}

inline SelectSummary select_all(const std::string& raw_path, const std::string& cols,
                                const Plan& plan, const std::string& outdir,
                                srdir::Directory* parity_dir,
                                bool compact_selection = false) {
    const double t0 = superband::SuperbandView::now_s();
    const size_t B = plan.bands.size();
    require(B > 0, "select_all needs a nonempty plan");
    superband::MapFile raw_map, vocab_map, refs_map;
    raw_map.open(raw_path, "full selection raw input");
    vocab_map.open(cols + "/vocab", "full selection vocab input");
    refs_map.open(cols + "/phrases.ref", "full selection refs input");
    const U n = raw_map.size;
    const U vocab_bytes = vocab_map.size, refs_bytes = refs_map.size;
    const uint8_t* vocab = vocab_map.bytes();
    const U* vox = reinterpret_cast<const U*>(vocab_map.ptr);
    const U* refs = reinterpret_cast<const U*>(refs_map.ptr);
    require(n && !(refs_bytes % 24), "full selection column extents");
    const U k = refs_bytes / 24;
    U parse_bytes = 0, inv_bytes = 0;
    {
        struct stat st {};
        const std::string pp = cols + "/parse.u64", ip = cols + "/inverse";
        int fd = ::open(pp.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        require(fd >= 0 && ::fstat(fd, &st) == 0 && S_ISREG(st.st_mode), "full selection parse input");
        parse_bytes = U(st.st_size); ::close(fd);
        fd = ::open(ip.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        require(fd >= 0 && ::fstat(fd, &st) == 0 && S_ISREG(st.st_mode), "full selection inverse input");
        inv_bytes = U(st.st_size); ::close(fd);
    }
    require(parse_bytes && !(parse_bytes % 8) && inv_bytes == parse_bytes, "full selection parse/inverse extents");
    const U m = parse_bytes / 8;
    require(vocab_bytes >= 8 * (k + 1), "full selection vocab offset header");
    require(vox[0] == 8 * (k + 1) && vox[k] == vocab_bytes, "full selection vocab extents");
    require(k && k <= m && m <= n, "full selection geometry");
    require(plan.n == n && plan.m == m && plan.k == k,
         "plan geometry disagrees with columns");
    std::vector<BandAcc> acc(B);
    uint64_t radix_desc[256] = {};
    uint64_t radix_rows[256] = {};
    for (size_t i = 0; i < B; ++i) {
        char tag[64];
        std::snprintf(tag, sizeof tag, "types-%zu.tmp", i);
        const std::string p = outdir + "/" + tag;
        acc[i].type_tmp_fd = ::open(p.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        require(acc[i].type_tmp_fd >= 0, "create selection type temp " + p);
    }
    auto band_of = [&](const uint8_t* kp, U klen) -> size_t {
        size_t lo = 0, hi = B;
        while (lo + 1 < hi) {
            const size_t mid = lo + (hi - lo) / 2;
            const auto& bl = plan.bands[mid].lo;
            if (key_cmp(kp, klen, bl.data(), U(bl.size())) >= 0) lo = mid;
            else hi = mid;
        }
        return lo;
    };
    auto cmp_full = [&](const uint8_t* ap, U al, bool at, const uint8_t* bp, U bl, bool bt) {
        const int c = key_cmp(ap, al, bp, bl);
        if (c) return c;
        if (at != bt) return at ? 1 : -1;
        return 0;
    };
    U eof = k, slot = 0;
    Big owned_bytes = 0;
    uint64_t total_descriptors = 0;
    bool have_eof = false;
    std::vector<std::pair<size_t, uint64_t>> touched;
    for (U id = 0; id < k; ++id) {
        const U p = refs[3 * id], width = refs[3 * id + 1], freq = refs[3 * id + 2];
        require(p < n && width && width <= n - p && freq && freq <= m - slot,
              "full selection reference extent");
        const bool last = (width == n - p);
        if (last) {
            require(!have_eof && freq == 1, "full selection nonunique terminal phrase");
            eof = id; have_eof = true;
        } else {
            require(n - p - width >= 8, "full selection truncated overlap");
        }
        const U payload_off = vox[id], payload_end = vox[id + 1];
        require(payload_end >= payload_off && payload_end <= vocab_bytes, "full selection vocab offsets");
        const U payload_len = payload_end - payload_off;
        require(payload_len == width + (last ? 0 : 8), "full selection vocab stride/overlap");
        owned_bytes += Big(width) * freq;
        total_descriptors += width;
        const U head = slot + 1;
        const uint8_t* payload = vocab + payload_off;
        const bool term = (id == eof) && last;
        touched.clear();
        for (U off = 0; off < width; ++off) {
            const uint8_t* kp = payload + off;
            const U klen = payload_len - off;
            require(klen >= 1, "full selection key length");
            ++radix_desc[kp[0]];
            radix_rows[kp[0]] += freq;
            const size_t bi = band_of(kp, klen);
            BandAcc& a = acc[bi];
            ++a.desc_count;
            a.desc_rows += freq;
            bool found = false;
            for (auto& kv : touched) if (kv.first == bi) { ++kv.second; found = true; break; }
            if (!found) touched.push_back({bi, 1});
            if (!a.have_sel) {
                a.have_sel = true;
                a.first_key.assign(kp, kp + klen);
                a.first_term = term; a.first_type = id; a.first_off = off;
                a.last_key.assign(kp, kp + klen);
                a.last_term = term; a.last_type = id; a.last_off = off;
                a.min_group.clear(); a.max_group.clear();
                a.min_group.push_back({id, off, head, freq});
                a.max_group.push_back({id, off, head, freq});
            } else {
                const int cmin = cmp_full(kp, klen, term,
                    a.first_key.data(), U(a.first_key.size()), a.first_term);
                if (cmin < 0) {
                    a.first_key.assign(kp, kp + klen);
                    a.first_term = term; a.first_type = id; a.first_off = off;
                    a.min_group.clear();
                    a.min_group.push_back({id, off, head, freq});
                } else if (cmin == 0) {
                    a.min_group.push_back({id, off, head, freq});
                }
                const int cmax = cmp_full(kp, klen, term,
                    a.last_key.data(), U(a.last_key.size()), a.last_term);
                if (cmax > 0) {
                    a.last_key.assign(kp, kp + klen);
                    a.last_term = term; a.last_type = id; a.last_off = off;
                    a.max_group.clear();
                    a.max_group.push_back({id, off, head, freq});
                } else if (cmax == 0) {
                    a.max_group.push_back({id, off, head, freq});
                }
            }
        }
        for (const auto& kv : touched) {
            BandAcc& a = acc[kv.first];
            superband::TypeSel rec;
            rec.id = id; rec.head = head; rec.freq = freq; rec.payload_off = payload_off;
            rec.word_len = payload_len; rec.width = width; rec.selected_offsets = kv.second;
            acc_type_record(a, rec);
            ++a.type_count;
            a.head_group_count = a.type_count;
            a.type_lo = std::min(a.type_lo, id);
            a.type_hi = std::max(a.type_hi, id);
            if (a.rank_lo == ~U(0)) a.rank_lo = head;
            a.rank_lo = std::min(a.rank_lo, head);
            a.rank_hi = std::max(a.rank_hi, head + freq - 1);
            a.rank_count += freq;
        }
        slot += freq;
    }
    require(have_eof && eof < k && slot == m && owned_bytes == Big(n), "full selection dictionary census");
    require(total_descriptors == plan.descriptors, "full selection descriptor total");
    const double t_scan = superband::SuperbandView::now_s() - t0;

    // Latin/first-byte census partition checks.
    uint64_t census_desc = 0, census_rows = 0;
    for (unsigned b = 0; b < 256; ++b) {
        census_desc += radix_desc[b];
        census_rows += radix_rows[b];
    }
    require(census_desc == total_descriptors && census_rows == n, "full selection radix census partition");
    if (parity_dir) {
        const srdir::DirHeader& h = parity_dir->header();
        require(h.n == n && h.m == m && h.k == k && h.descriptors == total_descriptors,
             "W30 directory geometry disagrees with shared selection pass");
        require(h.terminal_type == eof, "W30 directory terminal type disagrees with shared selection pass");
        for (unsigned b = 0; b < 256; ++b) {
            require(parity_dir->first(b).desc == radix_desc[b] &&
                 parity_dir->first(b).rows == radix_rows[b],
                 "W30 directory first-byte census disagrees with shared selection pass");
        }
    }
    const uint64_t row0_b = (eof < k && vox[eof + 1] > vox[eof]) ? vocab[vox[eof + 1] - 1] : 0;

    // Derive cross-band boundary fields and write one selection file per band.
    SelectSummary sum;
    sum.n = n; sum.m = m; sum.k = k; sum.descriptors = total_descriptors;
    sum.terminal_type = eof; sum.bands = B;
    sum.census_desc = census_desc; sum.census_rows = census_rows;
    uint64_t cum_rows = 0, cum_desc = 0;
    uint64_t total_type_records = 0;
    for (size_t i = 0; i < B; ++i) {
        BandAcc& a = acc[i];
        require(a.have_sel && a.desc_count > 0 && a.desc_rows > 0, "selection band is empty");
        require(a.type_count > 0 && a.rank_count > 0, "selection band has no selected types");
        a.last_excluded_left_key = (i > 0) ? acc[i - 1].last_key : std::vector<uint8_t>{};
        a.last_excluded_left_type = (i > 0) ? acc[i - 1].last_type : ~U(0);
        a.last_excluded_left_off = (i > 0) ? acc[i - 1].last_off : 0;
        a.left_term = (i > 0) ? acc[i - 1].last_term : false;
        a.first_excluded_key = (i + 1 < B) ? acc[i + 1].first_key : std::vector<uint8_t>{};
        a.first_excluded_type = (i + 1 < B) ? acc[i + 1].first_type : ~U(0);
        a.first_excluded_off = (i + 1 < B) ? acc[i + 1].first_off : 0;
        a.right_term = (i + 1 < B) ? acc[i + 1].first_term : false;
        if (i + 1 < B) a.first_exc_group = acc[i + 1].min_group;
        else a.first_exc_group.clear();
        const bool have_left = (i > 0), have_right = (i + 1 < B);
        const auto& lo = plan.bands[i].lo;
        const auto& hi = plan.bands[i].hi;
        bool left_ok = true, right_ok = true;
        if (lo.empty()) {
            require(!have_left, "prefix band has left-excluded descriptors");
        } else {
            left_ok = key_cmp(lo.data(), U(lo.size()), a.first_key.data(), U(a.first_key.size())) <= 0;
            if (have_left)
                left_ok = left_ok && cmp_full(a.last_excluded_left_key.data(),
                    U(a.last_excluded_left_key.size()), a.left_term,
                    a.first_key.data(), U(a.first_key.size()), a.first_term) < 0;
        }
        if (hi.empty()) {
            require(!have_right, "unbounded band has right-excluded descriptors");
        } else if (have_right) {
            right_ok = cmp_full(a.last_key.data(), U(a.last_key.size()), a.last_term,
                a.first_excluded_key.data(), U(a.first_excluded_key.size()), a.right_term) < 0;
            right_ok = right_ok && key_cmp(hi.data(), U(hi.size()),
                a.first_excluded_key.data(), U(a.first_excluded_key.size())) <= 0;
        }
        require(left_ok && right_ok, "shared selection boundary is not closed");
        const uint64_t excl_left_desc = cum_desc, excl_left_rows = cum_rows;
        const uint64_t excl_right_desc = total_descriptors - cum_desc - a.desc_count;
        const uint64_t excl_right_rows = n - cum_rows - a.desc_rows;
        superband::SelectionInput in;
        in.valid = true;
        in.key_lo = lo; in.key_hi = hi;
        superband::Manifest& mf = in.mf;
        mf.n = n; mf.m = m; mf.k = k; mf.terminal_type = eof;
        mf.schema_version = superband::BOUNDARY_SCHEMA_VERSION;
        mf.key_lo_hex = hex_prefix(lo, 128);
        mf.key_hi_hex = hex_prefix(hi, 128);
        mf.row0_included = (i == 0);
        mf.row_base = (i == 0) ? 0 : (cum_rows + 1);
        mf.rows = a.desc_rows + (i == 0 ? 1 : 0);
        mf.row_end = mf.row_base + mf.rows;
        mf.run_base = 0;
        mf.rows_before = cum_rows;
        mf.rows_after = n - cum_rows - a.desc_rows;
        mf.descriptor_count = a.desc_count;
        mf.descriptor_rows = a.desc_rows;
        mf.type_count = a.type_count;
        mf.type_lo = a.type_lo; mf.type_hi = a.type_hi;
        mf.rank_lo = a.rank_lo; mf.rank_hi = a.rank_hi; mf.rank_count = a.rank_count;
        mf.head_group_count = a.head_group_count;
        mf.excluded_left_descriptors = excl_left_desc; mf.excluded_left_rows = excl_left_rows;
        mf.excluded_right_descriptors = excl_right_desc; mf.excluded_right_rows = excl_right_rows;
        mf.excluded_descriptors = excl_left_desc + excl_right_desc;
        mf.excluded_rows = excl_left_rows + excl_right_rows;
        mf.total_descriptors = total_descriptors; mf.total_rows = n;
        mf.have_left_excluded = have_left; mf.have_right_excluded = have_right;
        mf.left_strict = left_ok; mf.right_strict = right_ok;
        mf.closure_ok = left_ok && right_ok; mf.equal_split = false;
        mf.first_included_key = a.first_key;
        mf.last_included_key = a.last_key;
        mf.last_excluded_left_key = a.last_excluded_left_key;
        mf.first_excluded_key = a.first_excluded_key;
        mf.first_included_type = a.first_type; mf.first_included_off = a.first_off;
        mf.last_included_type = a.last_type; mf.last_included_off = a.last_off;
        mf.last_excluded_left_type = a.last_excluded_left_type;
        mf.last_excluded_left_off = a.last_excluded_left_off;
        mf.first_excluded_type = a.first_excluded_type;
        mf.first_excluded_off = a.first_excluded_off;
        mf.row0_p = n; mf.row0_h = 0; mf.row0_b = row0_b;
        for (unsigned b = 0; b < 256; ++b) {
            mf.radix_descriptors[b] = radix_desc[b];
            mf.radix_rows[b] = radix_rows[b];
        }
        in.min_group = a.min_group; in.max_group = a.max_group;
        in.first_exc_group = a.first_exc_group;
        in.scanned_shapes = 0; in.scanned_types = 0; in.scanned_bytes = 0;
        // Flush and load this band's type records.
        if (!a.type_tmp_buf.empty()) {
            superband::selection_write_all(a.type_tmp_fd, a.type_tmp_buf.data(),
                                           a.type_tmp_buf.size(), "type temp");
            a.type_tmp_buf.clear();
        }
        ::close(a.type_tmp_fd); a.type_tmp_fd = -1;
        char tag[64];
        std::snprintf(tag, sizeof tag, "types-%zu.tmp", i);
        const std::string tp = outdir + "/" + tag;
        char fn[64];
        std::snprintf(fn, sizeof fn, "selection-%zu.bin", i);
        if (compact_selection) {
            superband::save_selection_file_compact_from_temp(outdir + "/" + fn, in, tp,
                                                             a.type_records);
            ::unlink(tp.c_str());
        } else {
            struct stat st {};
            int tfd = ::open(tp.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
            require(tfd >= 0 && ::fstat(tfd, &st) == 0, "open selection type temp");
            require(U(st.st_size) == a.type_records * sizeof(superband::TypeSel),
                    "selection type temp extent");
            in.types.resize(size_t(a.type_records));
            if (st.st_size)
                superband::selection_read_all(tfd, in.types.data(), size_t(st.st_size), "type temp");
            ::close(tfd);
            ::unlink(tp.c_str());
            superband::save_selection_file(outdir + "/" + fn, in);
        }
        struct stat ss {};
        const std::string sp = outdir + "/" + fn;
        require(::stat(sp.c_str(), &ss) == 0, "stat selection file");
        sum.selection_file_bytes += U(ss.st_size);
        total_type_records += a.type_records;
        cum_rows += a.desc_rows;
        cum_desc += a.desc_count;
    }
    require(cum_rows == n && cum_desc == total_descriptors, "selection cumulative partition");
    sum.selected_type_records = total_type_records;
    sum.selected_type_band_pairs = total_type_records;
    sum.compact_selection = compact_selection;
    sum.scan_s = t_scan;
    sum.finalize_s = superband::SuperbandView::now_s() - t0 - t_scan;
    return sum;
}

} // namespace superbandfull
