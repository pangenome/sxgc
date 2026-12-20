// Small exhaustive differential test for rawview::View::from_parse.
// The source-stripe scatter must reproduce the serial projection of
// parse.u64/inverse into pos/psi/ordinal/starts, and the same PLCP/head/word
// columns. Corrupt fixtures are run in a child process by the python wrapper.
#include "../runtime/rolling/raw_rank_view64.hpp"

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <string>
#include <unistd.h>
#include <vector>

using namespace rawview;

namespace {

[[noreturn]] void fail(const char* what) {
    std::fprintf(stderr, "raw_rank_view64_scatter_test failed: %s\n", what);
    std::_Exit(1);
}
void check(bool ok, const char* what) {
    if (!ok) fail(what);
}

struct Fixture {
    std::vector<uint8_t> raw;
    std::vector<U> refs;    // p, width, freq per lexical ID
    std::vector<U> parse;   // token ID in text order
    std::vector<U> inverse; // one-based suffix rank per occurrence
    U k = 0;
    U n() const { return raw.size(); }
    U m() const { return parse.size(); }
};

struct Expected {
    std::vector<U> pos, psi, ordinal, lcp, offsets;
    std::vector<uint8_t> head;
    U eof = 0;
};

std::vector<U> make_offsets(const Fixture& fx) {
    std::vector<U> off(fx.k + 1);
    off[0] = 8 * (fx.k + 1);
    for (U id = 0; id < fx.k; ++id) {
        U p = fx.refs[3 * id], width = fx.refs[3 * id + 1];
        bool last = width == fx.n() - p;
        off[id + 1] = off[id] + width + (last ? 0 : xsa_pfp::width);
    }
    return off;
}

std::vector<uint8_t> make_vocab(const Fixture& fx, const std::vector<U>& off) {
    std::vector<uint8_t> v(off[fx.k]);
    for (U id = 0; id <= fx.k; ++id) std::memcpy(v.data() + 8 * id, &off[id], 8);
    for (U id = 0; id < fx.k; ++id) {
        U p = fx.refs[3 * id], len = off[id + 1] - off[id];
        check(p + len <= fx.n(), "fixture vocab reference extent");
        std::memcpy(v.data() + off[id], fx.raw.data() + p, len);
    }
    return v;
}

// Serial semantics (the pre-parallel from_parse loop) plus the adjacent PLCP
// that finish_aligned computes over the owned token bytes. The fixtures below
// guarantee owned token bytes equal the raw slice at every occurrence.
Expected reference(const Fixture& fx, const std::vector<U>& off) {
    Expected e;
    const U n = fx.n(), m = fx.m(), k = fx.k;
    e.offsets = off;
    std::vector<U> stride(k), freq(k);
    e.eof = k;
    for (U id = 0; id < k; ++id) {
        U p = fx.refs[3 * id], width = fx.refs[3 * id + 1];
        freq[id] = fx.refs[3 * id + 2];
        check(p < n && width && width <= n - p && freq[id], "fixture ref extent");
        if (width == n - p) {
            check(e.eof == k && freq[id] == 1, "fixture terminal phrase");
            e.eof = id;
        }
        stride[id] = width;
    }
    check(e.eof < k, "fixture missing terminal phrase");
    e.pos.assign(m, 0);
    e.psi.assign(m, 0);
    e.ordinal.assign(m, 0);
    e.head.assign(m, 0);
    U slot = 0;
    for (U id = 0; id < k; ++id) {
        check(freq[id] <= m - slot, "fixture census");
        e.head[slot] = 1;
        slot += freq[id];
    }
    check(slot == m, "fixture frequency coverage");
    U p = 0;
    for (U j = 0; j < m; ++j) {
        U id = fx.parse[j], r = fx.inverse[j];
        U next = j + 1 < m ? fx.inverse[j + 1] : 0;
        check(id < k && (id == e.eof) == (j + 1 == m) && r && r <= m && next <= m,
              "fixture token/rank");
        check(stride[id] <= n - p, "fixture width overflow");
        e.pos[r - 1] = p;
        e.psi[r - 1] = next;
        e.ordinal[r - 1] = j;
        p += stride[id];
    }
    check(p == n, "fixture width total");
    e.lcp.assign(m, 0);
    for (U r = 2; r <= m; ++r) {
        U a = e.pos[r - 1], b = e.pos[r - 2];
        U h = 0, limit = n - std::max(a, b);
        while (h < limit && fx.raw[a + h] == fx.raw[b + h]) ++h;
        e.lcp[r - 1] = h;
    }
    return e;
}

std::vector<uint8_t> pack_ids_for(const Fixture& fx) {
    const U m = fx.parse.size(), k = fx.k;
    const unsigned w = xsacol::col_width(k - 1);
    std::vector<uint8_t> out(xsacol::HEADER + m * U(w), 0);
    xsacol::ids_header(out.data(), m, k, w);
    for (U i = 0; i < m; ++i) {
        check(fx.parse[i] < (w == 8 ? UINT64_MAX : (U(1) << (8 * w))), "fixture id width");
        xsacol::store(out.data() + xsacol::HEADER + i * U(w), fx.parse[i], w);
    }
    return out;
}

std::vector<uint8_t> pack_typemeta_for(const Fixture& fx) {
    const U k = fx.k, m = fx.m(), n = fx.n();
    const unsigned fw = xsacol::col_width(m), sw = xsacol::col_width(n);
    U terminal = UINT64_MAX;
    std::vector<U> stride(k), freq(k);
    for (U id = 0; id < k; ++id) {
        U p = fx.refs[3 * id], width = fx.refs[3 * id + 1];
        stride[id] = width; freq[id] = fx.refs[3 * id + 2];
        if (width == n - p) {
            check(terminal == UINT64_MAX, "fixture duplicate terminal");
            terminal = id;
        }
    }
    if (terminal == UINT64_MAX) terminal = k - 1; // corrupt incomplete-tape fixture
    std::vector<uint8_t> out(xsacol::type_size(k, fw, sw), 0);
    xsacol::type_header(out.data(), k, m, n, terminal, fw, sw);
    for (U id = 0; id < k; ++id) {
        xsacol::store(out.data() + xsacol::HEADER + id * fw, freq[id], fw);
        xsacol::store(out.data() + xsacol::type_stride_offset(k, fw) + id * sw, stride[id], sw);
    }
    return out;
}

std::vector<uint8_t> pack_inv_for(const Fixture& fx) {
    const U m = fx.m();
    const unsigned w = xsacol::col_width(m);
    std::vector<uint8_t> out(xsacol::HEADER + m * U(w), 0);
    xsacol::inv_header(out.data(), m, w);
    for (U i = 0; i < m; ++i) xsacol::store(out.data() + xsacol::HEADER + i * U(w), fx.inverse[i], w);
    return out;
}

int write_file(const std::string& path, const void* data, size_t bytes) {
    int fd = ::open(path.c_str(), O_CREAT | O_TRUNC | O_RDWR | O_CLOEXEC, 0600);
    check(fd >= 0, path.c_str());
    const uint8_t* p = static_cast<const uint8_t*>(data);
    while (bytes) {
        ssize_t z = ::write(fd, p, std::min<size_t>(bytes, 1 << 20));
        check(z > 0, path.c_str());
        p += z;
        bytes -= size_t(z);
    }
    check(!::lseek(fd, 0, SEEK_SET), "fixture rewind");
    return fd;
}

void run_view(const Fixture& fx, const Expected& exp, int workers, const char* dir) {
    const U k = fx.k, m = fx.m(), n = fx.n();
    auto vocab = make_vocab(fx, exp.offsets);
    std::string base = dir ? std::string(dir) : std::string("/tmp");
    std::string tag = std::to_string(::getpid());
    std::string ids_path = base + "/scatter-" + tag + "-parse.u64";
    std::string refs_path = base + "/scatter-" + tag + "-phrases.ref";
    std::string inv_path = base + "/scatter-" + tag + "-inverse";
    auto ids_b = pack_ids_for(fx);
    auto refs_b = pack_typemeta_for(fx);
    auto inv_b = pack_inv_for(fx);
    int ids = write_file(ids_path, ids_b.data(), ids_b.size());
    int refs = write_file(refs_path, refs_b.data(), refs_b.size());
    int inv = write_file(inv_path, inv_b.data(), inv_b.size());
    // The fds remain valid after unlink; no fixture name can survive a refusal.
    ::unlink(ids_path.c_str());
    ::unlink(refs_path.c_str());
    ::unlink(inv_path.c_str());
    {
        Stop stop{nullptr, 0};
        View v(nullptr, n, m, workers, stop, dir);
        v.from_parse(ids, refs, k, inv, 1 << 30, vocab.data(), vocab.size());
        check(v.stats.groups == k, "View groups");
        for (U r = 1; r <= m; ++r) {
            check(v.position(r) == exp.pos[r - 1], "View position");
            check(v.successor(r) == exp.psi[r - 1], "View successor");
            check(v.previous_lcp(r) == exp.lcp[r - 1], "View previous_lcp");
            check(v.is_head(r) == bool(exp.head[r - 1]), "View group head");
            Word w = v.word(r);
            U id = fx.parse[exp.ordinal[r - 1]];
            check(w.p == exp.offsets[id] && w.len == exp.offsets[id + 1] - exp.offsets[id] &&
                      w.next == exp.psi[r - 1],
                  "View word/ordinal");
        }
        for (U r = 1; r < m; ++r) check(v.lce(r, r + 1) == exp.lcp[r], "View adjacent LCE");
        for (U r = 1; r <= m; ++r) {
            if (!exp.head[r - 1]) continue;
            U next = m + 1;
            for (U q = r + 1; q <= m; ++q)
                if (exp.head[q - 1]) { next = q; break; }
            check(v.after_head(r) == next, "View after_head");
        }
    }
    ::close(ids);
    ::close(refs);
    ::close(inv);
}

// All-distinct tokens: every ID occurs once, so the ID permutation and the
// inverse rank permutation are independent. Distinct first bytes at the token
// starts make the requested inverse the exact suffix order.
Fixture all_distinct(const std::vector<U>& widths, const std::vector<U>& parse,
                     const std::vector<U>& rank_of_j) {
    Fixture fx;
    const U k = widths.size(), m = parse.size();
    check(m == k && rank_of_j.size() == m, "all_distinct dimensions");
    fx.k = k;
    fx.parse = parse;
    fx.inverse = rank_of_j;
    std::vector<U> p(m);
    U at = 0;
    for (U j = 0; j < m; ++j) { p[j] = at; at += widths[parse[j]]; }
    fx.raw.assign(at, uint8_t(200));
    for (U j = 0; j < m; ++j) fx.raw[p[j]] = uint8_t(rank_of_j[j]);
    fx.refs.assign(3 * k, 0);
    for (U j = 0; j < m; ++j) {
        U id = parse[j];
        fx.refs[3 * id] = p[j];
        fx.refs[3 * id + 1] = widths[id];
        fx.refs[3 * id + 2] = 1;
    }
    return fx;
}

// Repeated nonterminal IDs of width 1, dense-ID remapped, terminal width 8,
// with the inverse computed from the actual byte-suffix order.
Fixture repeated_unit(const std::vector<U>& raw_ids, U terminal_width = 8) {
    Fixture fx;
    const U m = raw_ids.size() + 1;
    std::vector<U> map(raw_ids.size());
    U next_id = 0;
    for (U j = 0; j < raw_ids.size(); ++j) {
        U id = raw_ids[j];
        bool seen = false;
        for (U q = 0; q < j; ++q)
            if (raw_ids[q] == id) { map[j] = map[q]; seen = true; break; }
        if (!seen) map[j] = next_id++;
    }
    fx.k = next_id + 1;
    fx.parse = map;
    fx.parse.push_back(next_id);
    fx.raw.assign(m - 1 + terminal_width, 0);
    for (U j = 0; j + 1 < m; ++j) fx.raw[j] = uint8_t(map[j] + 1);
    for (U j = 0; j < terminal_width; ++j) fx.raw[m - 1 + j] = uint8_t(32 + j);
    fx.refs.assign(3 * fx.k, 0);
    for (U j = 0; j + 1 < m; ++j) {
        U id = map[j];
        if (!fx.refs[3 * id + 2]) fx.refs[3 * id] = j;
        fx.refs[3 * id + 1] = 1;
        fx.refs[3 * id + 2] += 1;
    }
    fx.refs[3 * next_id] = m - 1;
    fx.refs[3 * next_id + 1] = terminal_width;
    fx.refs[3 * next_id + 2] = 1;
    std::vector<U> order(m);
    for (U j = 0; j < m; ++j) order[j] = j;
    std::sort(order.begin(), order.end(), [&](U a, U b) {
        U lim = std::min(fx.n() - a, fx.n() - b);
        int c = lim ? std::memcmp(fx.raw.data() + a, fx.raw.data() + b, lim) : 0;
        if (c) return c < 0;
        return fx.n() - a < fx.n() - b;
    });
    fx.inverse.assign(m, 0);
    for (U r = 0; r < m; ++r) fx.inverse[order[r]] = r + 1;
    return fx;
}

Fixture wide_fixture() {
    Fixture fx;
    fx.k = 3;
    fx.parse = {0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 2};
    const U m = fx.parse.size(), w0 = 20, w1 = 20, wt = 60;
    fx.raw.assign(5 * w0 + 5 * w1 + wt, 0);
    U p = 0;
    for (U j = 0; j + 1 < m; ++j) {
        std::memset(fx.raw.data() + p, fx.parse[j] ? 'B' : 'A', 20);
        p += 20;
    }
    fx.refs.assign(3 * fx.k, 0);
    fx.refs[3 * 0] = 0;   fx.refs[3 * 0 + 1] = w0; fx.refs[3 * 0 + 2] = 5;
    fx.refs[3 * 1] = 20;  fx.refs[3 * 1 + 1] = w1; fx.refs[3 * 1 + 2] = 5;
    std::memset(fx.raw.data() + p, 'T', wt);
    fx.refs[3 * 2] = p;   fx.refs[3 * 2 + 1] = wt; fx.refs[3 * 2 + 2] = 1;
    check(p + wt == fx.n(), "wide extent");
    std::vector<U> order(m);
    for (U j = 0; j < m; ++j) order[j] = j;
    auto pos_of = [&](U j) { return j < 10 ? j * 20 : 200; };
    std::sort(order.begin(), order.end(), [&](U a, U b) {
        U pa = pos_of(a), pb = pos_of(b);
        U lim = std::min(fx.n() - pa, fx.n() - pb);
        int c = lim ? std::memcmp(fx.raw.data() + pa, fx.raw.data() + pb, lim) : 0;
        if (c) return c < 0;
        return fx.n() - pa < fx.n() - pb;
    });
    fx.inverse.assign(m, 0);
    for (U r = 0; r < m; ++r) fx.inverse[order[r]] = r + 1;
    return fx;
}

void check_fixture(const Fixture& fx, int workers, const char* dir) {
    auto off = make_offsets(fx);
    Expected exp = reference(fx, off);
    run_view(fx, exp, workers, dir);
}

void valid_suite() {
    omp_set_dynamic(0);
    // m=4 exhaustive: 24 inverse permutations x 6 token-ID permutations.
    std::array<U, 4> inv{1, 2, 3, 4};
    const std::vector<U> widths{1, 2, 1, 8};
    do {
        std::vector<U> base{0, 1, 2};
        do {
            std::vector<U> parse = base;
            parse.push_back(3);
            std::vector<U> rank(inv.begin(), inv.end());
            Fixture fx = all_distinct(widths, parse, rank);
            for (int workers : {1, 2, 4}) check_fixture(fx, workers, nullptr);
        } while (std::next_permutation(base.begin(), base.end()));
    } while (std::next_permutation(inv.begin(), inv.end()));

    // Representative cases on the file-backed scratch path and >m workers.
    {
        Fixture fx = all_distinct({1, 1, 1, 8}, {0, 1, 2, 3}, {4, 2, 1, 3});
        for (int workers : {1, 2, 4, 8}) check_fixture(fx, workers, "/tmp");
    }
    for (unsigned mask = 0; mask < 32; ++mask) {
        std::vector<U> ids(5);
        for (unsigned j = 0; j < 5; ++j) ids[j] = (mask >> j) & 1u;
        Fixture fx = repeated_unit(ids);
        for (int workers : {1, 2, 4}) check_fixture(fx, workers, nullptr);
        if (mask == 0 || mask == 31) check_fixture(fx, 8, nullptr);
    }
    {
        Fixture fx;
        fx.k = 1;
        fx.parse = {0};
        fx.inverse = {1};
        fx.raw = {uint8_t(7)};
        fx.refs = {0, 1, 1};
        for (int workers : {1, 2, 4}) check_fixture(fx, workers, nullptr);
    }
    {
        Fixture fx = wide_fixture();
        for (int workers : {1, 2, 4, 8, 16}) check_fixture(fx, workers, nullptr);
        check_fixture(fx, 4, "/tmp");
    }
    std::printf("PASS exhaustive inverse/parse permutations and repeated/wide fixtures across workers\n");
}

Fixture corrupt_fixture(const std::string& name) {
    if (name == "typemeta-terminal") {
        Fixture fx = repeated_unit(std::vector<U>(5, 0));
        std::swap_ranges(fx.refs.begin(), fx.refs.begin() + 3, fx.refs.begin() + 3);
        for (U& v : fx.parse) v = 1 - v;
        fx.refs[3 * 0 + 2] = 2; // terminal ID 0 is not unique
        return fx;
    }
    if (name == "typemeta-overflow") {
        Fixture fx = all_distinct({1, 1, 1, 8}, {0, 1, 2, 3}, {4, 2, 1, 3});
        fx.refs[3 * 0 + 2] = 2; // individual frequencies fit m; prefix exceeds m
        return fx;
    }
    if (name == "dictionary-census") {
        Fixture fx = repeated_unit(std::vector<U>(5, 0));
        fx.refs[3 * 0 + 2] -= 1; // all local checks pass, frequencies miss m
        return fx;
    }
    if (name == "incomplete-tape") {
        Fixture fx;
        fx.k = 3;
        fx.raw.assign(17, 'x');
        // census: 2*4 + 1*1 + 8*1 = 17 bytes, 4 occurrences; parse uses id1
        // twice and id0 once, so the serial sum of occurrence widths is 14.
        fx.refs = {0, 4, 2, 0, 1, 1, 9, 8, 1};
        fx.parse = {0, 1, 1, 2};
        fx.inverse = {1, 2, 3, 4};
        return fx;
    }
    std::vector<U> ids(5);
    for (unsigned j = 0; j < 5; ++j) ids[j] = j & 1u;
    Fixture fx = repeated_unit(ids);
    if (name == "duplicate-inverse") fx.inverse[1] = fx.inverse[0];
    else if (name == "zero-inverse") fx.inverse[2] = 0;
    else if (name == "large-inverse") fx.inverse[2] = fx.m() + 1;
    else if (name == "eof-early") {
        fx.parse[1] = fx.k - 1;
        fx.parse.back() = 0;
    } else if (name == "id-out-of-range") fx.parse[2] = fx.k;
    else if (name == "typemeta-zero-freq") fx.refs[3 * 0 + 2] = 0;
    else if (name == "vocab-stride") {} // patched into packed typemeta below
    else {
        std::fprintf(stderr, "unknown corrupt case %s\n", name.c_str());
        std::_Exit(2);
    }
    return fx;
}

} // namespace

int main(int ac, char** av) {
    try {
        if (ac == 1) {
            valid_suite();
            return 0;
        }
        if (ac == 3 && std::string(av[1]) == "corrupt") {
            const int workers = 4;
            Fixture fx = corrupt_fixture(av[2]);
            auto off = make_offsets(fx);
            auto vocab = make_vocab(fx, off);
            std::string tag = std::to_string(::getpid());
            std::string ids_path = "/tmp/scatter-" + tag + "-parse.u64";
            std::string refs_path = "/tmp/scatter-" + tag + "-phrases.ref";
            std::string inv_path = "/tmp/scatter-" + tag + "-inverse";
            auto ids_b = pack_ids_for(fx);
            auto refs_b = pack_typemeta_for(fx);
            auto inv_b = pack_inv_for(fx);
            if (std::string(av[2]) == "vocab-stride") {
                U tk = 0, tm = 0, tn = 0, tterm = 0; unsigned fw = 0, sw = 0;
                check(xsacol::parse_type_header(refs_b.data(), tk, tm, tn, tterm, fw, sw),
                      "fixture typemeta header");
                const U at = xsacol::type_stride_offset(tk, fw);
                xsacol::store(refs_b.data() + at, xsacol::load(refs_b.data() + at, sw) + 1, sw);
            }
            int ids_fd = write_file(ids_path, ids_b.data(), ids_b.size());
            int refs_fd = write_file(refs_path, refs_b.data(), refs_b.size());
            int inv_fd = write_file(inv_path, inv_b.data(), inv_b.size());
            ::unlink(ids_path.c_str());
            ::unlink(refs_path.c_str());
            ::unlink(inv_path.c_str());
            Stop stop{nullptr, 0};
            View v(nullptr, fx.n(), fx.m(), workers, stop, nullptr);
            v.from_parse(ids_fd, refs_fd, fx.k, inv_fd, 1 << 30, vocab.data(), vocab.size());
            (void)ids_fd; (void)refs_fd; (void)inv_fd;
            std::fprintf(stderr, "corrupt case %s was accepted\n", av[2]);
            return 1;
        }
        std::fprintf(stderr, "usage: %s [corrupt NAME]\n", av[0]);
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "raw_rank_view64_scatter_test exception: %s\n", e.what());
        return 1;
    }
}
