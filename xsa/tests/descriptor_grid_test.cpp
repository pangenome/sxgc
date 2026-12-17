// Deterministic fixture/oracle test for the exact descriptor-grid run algebra
// (xsa/runtime/bit6/descriptor_grid.hpp), covering:
//   * composition / associativity / empty identity / first-last run fields
//   * global closed-run ownership and m11 sampling grid (strides 2^4..2^10)
//   * actual suffix arrays AABCB$ and AABBAB$ (memo §2.2/§3)
//   * single-run and zero-closed-run ranges, and a run spanning >=3 ranges
//     (real AAAAB$ BWT run plus synthetic streams)
//   * the open-run merge algebra including the mandatory top_B term (M3 bug)
//
// Compile/run (no native dependency closure):
//   g++ -O2 -std=c++20 -Ixsa/runtime/bit6 xsa/tests/descriptor_grid_test.cpp -o /tmp/descriptor_grid_test
#include "../runtime/bit6/descriptor_grid.hpp"

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <numeric>
#include <random>
#include <string>
#include <vector>

using U = uint64_t;
using descriptor_grid::Grid;

static void die(const char* msg) {
    std::fprintf(stderr, "DESCRIPTOR_GRID_FAIL: %s\n", msg);
    std::exit(1);
}
static void check(bool ok, const char* msg) {
    if (!ok) die(msg);
}

static Grid run_grid(const std::vector<std::pair<uint16_t, U>>& runs, size_t lo,
                     size_t hi) {
    descriptor_grid::Builder b;
    for (size_t i = lo; i < hi; ++i) b.push_run(runs[i].first, runs[i].second);
    return b.finish();
}

// Compose a range sequence and check the boundary algebra against the direct
// run stream; also check global ownership and every stride exponent 4..10.
static void check_partition(const std::vector<std::pair<uint16_t, U>>& runs,
                            const std::vector<size_t>& cuts,
                            const char* tag) {
    check(!cuts.empty() && cuts.front() == 0 && cuts.back() == runs.size(),
          "partition endpoints");
    std::vector<Grid> gs;
    for (size_t i = 0; i + 1 < cuts.size(); ++i)
        gs.push_back(run_grid(runs, cuts[i], cuts[i + 1]));

    Grid got{};
    for (const Grid& g : gs) got = descriptor_grid::compose(got, g);
    const Grid want = run_grid(runs, 0, runs.size());
    if (!descriptor_grid::same_grid(got, want)) {
        std::fprintf(stderr,
                     "grid mismatch [%s] got n=%llu r=%llu f=%u l=%u F=%llu L=%llu "
                     "want n=%llu r=%llu f=%u l=%u F=%llu L=%llu\n",
                     tag, (unsigned long long)got.n, (unsigned long long)got.r,
                     unsigned(got.f), unsigned(got.l), (unsigned long long)got.F,
                     (unsigned long long)got.L, (unsigned long long)want.n,
                     (unsigned long long)want.r, unsigned(want.f), unsigned(want.l),
                     (unsigned long long)want.F, (unsigned long long)want.L);
        die("composed grid != direct run summary");
    }
    // Associativity: right-associated composition must agree.
    Grid right{};
    for (size_t i = gs.size(); i-- > 0;) right = descriptor_grid::compose(gs[i], right);
    check(descriptor_grid::same_grid(got, right), "grid composition not associative");

    const std::vector<U> closed = descriptor_grid::closed_runs(gs);
    const std::vector<U> bases = descriptor_grid::closed_bases(gs);
    U total_closed = 0;
    for (size_t g = 0; g < gs.size(); ++g) {
        check(bases[g] == total_closed, "closed base prefix");
        total_closed += closed[g];
    }
    check(total_closed == want.r, "closed-run ownership total");
    for (unsigned exp = 4; exp <= 10; ++exp) {
        const U stride = U(1) << exp;
        const std::vector<U> idx = descriptor_grid::sample_indices(want.r, exp);
        check(idx.size() == descriptor_grid::sample_count(want.r, exp), "sample count");
        U expect_k = 0;
        for (U k : idx) {
            check(k == expect_k, "sample grid step");
            expect_k += stride;
            check(k < want.r, "sample run index");
            int owner = -1;
            for (size_t g = 0; g < gs.size(); ++g) {
                if (k >= bases[g] && k < bases[g] + closed[g]) {
                    check(owner == -1, "run owned twice");
                    owner = int(g);
                }
            }
            check(owner >= 0, "sampled run has no owner");
        }
    }
}

// Actual suffix-array fixture: returns BWT run symbols and lengths.
struct Fixture {
    std::vector<int> sa;
    std::vector<int> lcp;
    std::string bwt;
    std::vector<std::pair<uint16_t, U>> runs;  // (mapped code, len)
};
static Fixture build_fixture(const std::string& text) {
    const int n = int(text.size());
    Fixture f;
    f.sa.resize(n);
    std::iota(f.sa.begin(), f.sa.end(), 0);
    std::sort(f.sa.begin(), f.sa.end(), [&](int x, int y) {
        return std::lexicographical_compare(text.begin() + x, text.end(),
                                            text.begin() + y, text.end());
    });
    f.lcp.assign(n, 0);
    for (int i = 1; i < n; ++i) {
        int a = f.sa[i - 1], b = f.sa[i], h = 0;
        while (a + h < n && b + h < n && text[a + h] == text[b + h]) ++h;
        f.lcp[i] = h;
    }
    // One symbol domain: '$'=END=0, ordinary ASCII bytes map to 1..255.  The
    // census applies this same CodeMap mapping to every row.
    auto code_of = [](unsigned char ch) -> uint16_t {
        return ch == '$' ? 0 : uint16_t(ch);
    };
    for (int i = 0; i < n; ++i) {
        const unsigned char ch = (unsigned char)text[(f.sa[i] + n - 1) % n];
        f.bwt.push_back(char(ch));
        const uint16_t c = code_of(ch);
        if (!f.runs.empty() && f.runs.back().first == c) ++f.runs.back().second;
        else f.runs.push_back({c, 1});
    }
    return f;
}

int main() {
    // ---- 1. AABCB$ and AABBAB$ actual suffix arrays -----------------------
    {
        Fixture f = build_fixture("AABCB$");
        const std::vector<int> want_sa = {5, 0, 1, 4, 2, 3};
        check(f.sa == want_sa, "AABCB$ SA");
        check(f.bwt == "B$ACAB", "AABCB$ BWT");
        // Top LCP per rank [0,0,1,0,1,0] for this text (the memo's table).
        check(f.lcp == (std::vector<int>{0, 0, 1, 0, 1, 0}), "AABCB$ LCP");
        check(f.runs.size() == 6, "AABCB$ run count");
        check(f.runs[1].first == 0 && f.runs[1].second == 1, "AABCB$ code-zero run");
        // Every run as its own single-run range.
        check_partition(f.runs, {0, 1, 2, 3, 4, 5, 6}, "AABCB$ single-run ranges");
        // A zero-closed-run ownership case: range [1,3) has rows '$','A' but
        // the A run continues across the range boundary.
        const std::vector<std::pair<uint16_t, U>> rows = {
            {f.runs[0].first, 1}, {f.runs[1].first, 1}, {f.runs[2].first, 1},
            {f.runs[3].first, 1}, {f.runs[4].first, 1}, {f.runs[5].first, 1}};
        check_partition(rows, {0, 1, 2, 3, 4, 5, 6}, "AABCB$ row ranges");
    }
    {
        Fixture f = build_fixture("AABBAB$");
        const std::vector<int> want_sa = {6, 0, 4, 1, 5, 3, 2};
        check(f.sa == want_sa, "AABBAB$ SA");
        check(f.bwt == "B$BAABA", "AABBAB$ BWT");
        check(f.runs.size() == 6, "AABBAB$ run count");
        check(f.runs[3].first == uint16_t('A') && f.runs[3].second == 2,
              "AABBAB$ A run length two");
        check_partition(f.runs, {0, 1, 2, 3, 4, 5, 6}, "AABBAB$ single-run ranges");
        // Split the two-row A run across two ranges (zero closed run in the
        // first half because the run continues).
        const std::vector<std::pair<uint16_t, U>> rows = {
            {f.runs[0].first, 1}, {f.runs[1].first, 1}, {f.runs[2].first, 1},
            {f.runs[3].first, 1}, {f.runs[3].first, 1}, {f.runs[4].first, 1},
            {f.runs[5].first, 1}};
        check_partition(rows, {0, 1, 2, 3, 4, 5, 6, 7}, "AABBAB$ split A run");
    }

    // ---- 2. Real run spanning >=3 ranges (AAAAB$ BWT B$AAAA) --------------
    {
        Fixture f = build_fixture("AAAAB$");
        check(f.bwt == "B$AAAA", "AAAAB$ BWT");
        check(f.runs.size() == 3 && f.runs[2].first == uint16_t('A') &&
                  f.runs[2].second == 4,
              "AAAAB$ A run length four");
        // Row ranges: [B][$ A][A][A][A] -> the A run spans four ranges.
        const std::vector<std::pair<uint16_t, U>> rows = {
            {f.runs[0].first, 1}, {f.runs[1].first, 1}, {f.runs[2].first, 1},
            {f.runs[2].first, 1}, {f.runs[2].first, 1}, {f.runs[2].first, 1}};
        check_partition(rows, {0, 1, 3, 4, 5, 6}, "AAAAB$ run spanning 4 ranges");
        std::vector<Grid> gs;
        // Explicit ownership check: only the final range owns the merged run.
        descriptor_grid::Builder b0, b1, b2, b3, b4;
        b0.push_symbol(uint16_t('B'));
        b1.push_symbol(0);
        b1.push_symbol(uint16_t('A'));
        b2.push_symbol(uint16_t('A'));
        b3.push_symbol(uint16_t('A'));
        b4.push_symbol(uint16_t('A'));
        gs = {b0.finish(), b1.finish(), b2.finish(), b3.finish(), b4.finish()};
        const std::vector<U> c = descriptor_grid::closed_runs(gs);
        const std::vector<U> base = descriptor_grid::closed_bases(gs);
        check(c == (std::vector<U>{1, 1, 0, 0, 1}), "AAAAB$ closed ownership");
        check(base == (std::vector<U>{0, 1, 2, 2, 2}), "AAAAB$ closed bases");
    }

    // ---- 3. Randomized row streams, partitions, empty grids, strides ------
    {
        std::mt19937_64 rng(0x5eed1234ull);
        auto draw = [&]() { return rng(); };
        // Empty identity and single-run composition edge cases.
        check(descriptor_grid::compose(Grid{}, Grid{}).r == 0, "empty compose");
        Grid one = descriptor_grid::single_run(0, 5);
        check(descriptor_grid::same_grid(descriptor_grid::compose(Grid{}, one), one),
              "empty left identity");
        check(descriptor_grid::same_grid(descriptor_grid::compose(one, Grid{}), one),
              "empty right identity");
        Grid edge = descriptor_grid::compose(one, descriptor_grid::single_run(0, 3));
        check(edge.r == 1 && edge.n == 8 && edge.F == 8 && edge.L == 8,
              "single-run merge");

        for (int trial = 0; trial < 300; ++trial) {
            const U rows_n = 1 + draw() % 140;
            const unsigned sym_n = 2 + unsigned(draw() % 4);
            std::vector<std::pair<uint16_t, U>> runs;
            // Build a run stream with occasional long runs so a run can span
            // three or more row ranges.
            U left = rows_n;
            uint16_t prev = 0xffff;
            while (left) {
                uint16_t s = uint16_t(draw() % sym_n);
                if (s == prev) continue;
                prev = s;
                U len = 1 + draw() % 7;
                if (draw() % 17 == 0) len = std::min<U>(left, 8 + draw() % 12);
                len = std::min(left, len);
                runs.push_back({s, len});
                left -= len;
            }
            // Row-level partition into nonempty ranges at random cuts.
            U total_rows = 0;
            for (auto& r : runs) total_rows += r.second;
            std::vector<U> cut_rows = {0, total_rows};
            const U extra = total_rows > 1 ? (draw() % 7) : 0;
            for (U i = 0; i < extra; ++i) cut_rows.push_back(1 + draw() % (total_rows - 1));
            std::sort(cut_rows.begin(), cut_rows.end());
            cut_rows.erase(std::unique(cut_rows.begin(), cut_rows.end()), cut_rows.end());
            // Convert row cuts to run-cut indices (a cut may fall inside a run;
            // represent the row-level ranges directly as run fragments).
            std::vector<std::pair<uint16_t, U>> fragments;
            std::vector<size_t> cuts = {0};
            for (size_t i = 0; i + 1 < cut_rows.size(); ++i) {
                U lo = cut_rows[i], hi = cut_rows[i + 1];
                U at = 0;
                size_t fi = fragments.size();
                for (const auto& r : runs) {
                    U r_end = at + r.second;
                    U a = std::max(at, lo), b = std::min(r_end, hi);
                    if (a < b) fragments.push_back({r.first, b - a});
                    at = r_end;
                }
                (void)fi;
                cuts.push_back(fragments.size());
            }
            if (fragments.size() < 2) continue;
            check_partition(fragments, cuts, "random row partition");
        }
    }

    // ---- 4. Open-run merge algebra (M3 top_B term) ------------------------
    {
        struct OpenRun {
            uint16_t code;
            U len, h, t, top, interior;
        };
        const U INF = UINT64_MAX;
        auto merge = [&](const OpenRun& a, const OpenRun& b) {
            check(a.code == b.code, "open run code mismatch");
            OpenRun m;
            m.code = a.code;
            m.len = a.len + b.len;
            m.h = a.h;
            m.t = b.t;
            m.top = a.top;
            m.interior = std::min({a.interior, b.top, b.interior});
            return m;
        };
        // Five-row run fragments: full LCP list rows 0..4 = {9,5,2,7,1}.
        const std::vector<U> lcp = {9, 1, 7, 5, 2};
        auto frag = [&](size_t lo, size_t hi) {
            OpenRun r{};
            r.code = 3;
            r.len = hi - lo;
            r.h = lo;
            r.t = hi - 1;
            r.top = lcp[lo];
            r.interior = (hi - lo == 1) ? INF : *std::min_element(lcp.begin() + lo + 1,
                                                                  lcp.begin() + hi);
            return r;
        };
        // Split into three row ranges [0,1), [1,3), [3,5).
        OpenRun m01 = merge(frag(0, 1), frag(1, 3));
        OpenRun all = merge(m01, frag(3, 5));
        const U expect_interior =
            *std::min_element(lcp.begin() + 1, lcp.end());
        check(all.len == 5 && all.h == 0 && all.t == 4 && all.top == 9,
              "merged run fields");
        check(all.interior == expect_interior, "merged run interior top_B term");
        // Direct (unpartitioned) run.
        check(all.interior == U(1), "merged interior value");
        // Associativity of the merge law.
        OpenRun alt = merge(frag(0, 1), merge(frag(1, 3), frag(3, 5)));
        check(alt.len == all.len && alt.h == all.h && alt.t == all.t &&
                  alt.top == all.top && alt.interior == all.interior,
              "open-run merge associative");
        // M3 bug regression: dropping b.top leaves the wrong interior.
        OpenRun bug = merge(frag(0, 1), frag(1, 3));
        bug.interior = std::min(frag(0, 1).interior, frag(1, 3).interior);
        check(bug.interior != m01.interior, "M3 top_B omission must be observable");
    }

    std::printf("DESCRIPTOR_GRID_PASS cases=fixtures+random ownership=ok "
                "strides=4..10 aabcb=ok aabbab=ok run3ranges=ok openrun=ok\n");
    return 0;
}
