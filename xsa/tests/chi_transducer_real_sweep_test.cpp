// Differential test: prototype transducer vs the actual production SweepImpl in
// xsa/runtime/bit6/xsa_finish.cpp.  This TU is compiled against the same native
// dependency closure build_tools.py prepares for row_finish.o.  It is not part
// of the default product build.
#define XSA_ROW_LIBRARY
#include "../runtime/bit6/xsa_finish.cpp"
#undef XSA_ROW_LIBRARY

#include "../runtime/bit6/chi_transducer.hpp"

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <fcntl.h>
#include <numeric>
#include <random>
#include <string>
#include <unistd.h>
#include <vector>

namespace ct = chi_transducer;
using ct::INF64;
using ct::IINF;

struct RealRun {
    std::vector<uint64_t> out;
    ChiSweepState state{};
};

static RealRun run_real(const std::vector<ct::Event>& ev, const ct::State& inc,
                        uint64_t n, bool finish) {
    using Sink = std::function<void(uint64_t)>;
    SweepImpl<Sink> s(n, [](uint64_t) {}, false);
    s.emitWitness = [&](uint64_t v) { /* filled below */ };
    std::vector<uint64_t> out;
    s.emitWitness = [&out](uint64_t v) { out.push_back(v); };
    for (int c = 0; c < 256; ++c) {
        s.rr_len[c] = inc.rr_len[c];
        s.rr_pos[c] = inc.rr_pos[c];
        s.rr_act[c] = inc.rr_act[c] != 0;
    }
    s.m = inc.m;
    s.p = inc.p;
    s.p_sa_last = inc.p_sa_last;
    s.previous_interior = inc.previous_interior;
    s.first = inc.first != 0;
    s.heapInit();
    for (const auto& e : ev) s.advance(NRun{e.code, 1, e.h, e.t}, e.top, e.interior);
    if (finish) {
        // finish() prints SWEEP_STATS; silence it for the batch.
        const int saved = ::dup(STDERR_FILENO);
        const int devnull = ::open("/dev/null", O_WRONLY);
        if (saved >= 0 && devnull >= 0) ::dup2(devnull, STDERR_FILENO);
        s.finish();
        if (saved >= 0) {
            ::dup2(saved, STDERR_FILENO);
            ::close(saved);
        }
        if (devnull >= 0) ::close(devnull);
    }
    RealRun r;
    r.out = std::move(out);
    s.saveState(r.state);
    return r;
}

static ct::State to_ct(const ChiSweepState& s) {
    ct::State o;
    for (int c = 0; c < 256; ++c) {
        o.rr_len[c] = s.rr_len[c];
        o.rr_pos[c] = s.rr_pos[c];
        o.rr_act[c] = s.rr_act[c] != 0;
    }
    o.m = s.m;
    o.p = s.p;
    o.p_sa_last = s.p_sa_last;
    o.previous_interior = s.previous_interior;
    o.first = s.first != 0;
    return o;
}

static std::vector<uint64_t> sorted_copy(std::vector<uint64_t> v) {
    std::sort(v.begin(), v.end());
    return v;
}

static void die(const char* msg) {
    std::fprintf(stderr, "REAL_SWEEP_FAIL: %s\n", msg);
    std::exit(1);
}

// Build the maximal-run sweep event stream from a small text's actual suffix
// array.  One symbol domain: '$' (END) maps to code 0, A..Z to 1..26.
struct FixtureEvents {
    std::vector<ct::Event> ev;
    int n = 0;
};
static FixtureEvents events_from_text(const std::string& text) {
    FixtureEvents out;
    const int tn = int(text.size());
    out.n = tn;
    std::vector<int> sa(tn);
    std::iota(sa.begin(), sa.end(), 0);
    std::sort(sa.begin(), sa.end(), [&](int x, int y) {
        return std::lexicographical_compare(text.begin() + x, text.end(),
                                            text.begin() + y, text.end());
    });
    std::vector<int> lcp(tn, 0);
    for (int i = 1; i < tn; ++i) {
        int a = sa[i - 1], b = sa[i], h = 0;
        while (a + h < tn && b + h < tn && text[a + h] == text[b + h]) ++h;
        lcp[i] = h;
    }
    auto code_of = [](unsigned char ch) -> uint8_t {
        if (ch == '$') return 0;
        return uint8_t(ch - 'A' + 1);
    };
    std::vector<uint8_t> bwt(tn);
    for (int i = 0; i < tn; ++i)
        bwt[i] = code_of((unsigned char)text[(sa[i] + tn - 1) % tn]);
    for (int i = 0; i < tn;) {
        int j = i + 1;
        uint64_t interior = INF64;
        while (j < tn && bwt[j] == bwt[i]) {
            interior = std::min(interior, uint64_t(lcp[j]));
            ++j;
        }
        out.ev.push_back({bwt[i], uint64_t(sa[i]), uint64_t(sa[j - 1]),
                          uint64_t(lcp[i]), interior});
        i = j;
    }
    return out;
}


int main() {
    uint64_t cases = 0, finish_cases = 0;
    uint64_t max_deferred = 0, deferred_total = 0;
    std::mt19937_64 rng(0xabcdef012345ull);
    auto draw = [&]() { return rng(); };
    const uint64_t n = 100000;

    auto check = [&](const std::vector<ct::Event>& ev, const ct::State& inc,
                     bool do_finish, const char* tag) {
        RealRun real = run_real(ev, inc, n, do_finish);
        ct::Transducer tr(n, true);
        std::vector<uint64_t> ordinary;
        auto sum = tr.build(ev, &ordinary);
        auto res = tr.resolve(sum, inc);
        std::vector<uint64_t> got = ordinary;
        got.insert(got.end(), res.deferred.begin(), res.deferred.end());
        ct::State got_state = res.out;
        if (do_finish) {
            auto extra = ct::finish_clamp(got_state, n, true);
            got.insert(got.end(), extra.begin(), extra.end());
        }
        const auto rw = sorted_copy(real.out);
        const auto gw = sorted_copy(got);
        const ct::State rst = to_ct(real.state);
        if (rw != gw || !ct::same_state(rst, got_state)) {
            std::fprintf(stderr, "REAL MISMATCH [%s] final=%d events=%zu real=%zu proto=%zu state=%d\n",
                         tag, int(do_finish), ev.size(), rw.size(), gw.size(),
                         int(ct::same_state(rst, got_state)));
            if (rw != gw) {
                size_t i = 0;
                while (i < rw.size() && i < gw.size() && rw[i] == gw[i]) ++i;
                std::fprintf(stderr, "  first diff %zu real=%llu proto=%llu\n", i,
                             i < rw.size() ? (unsigned long long)rw[i] : 0ull,
                             i < gw.size() ? (unsigned long long)gw[i] : 0ull);
            }
            for (int c = 0; c < 256; ++c) {
                if (rst.rr_len[c] != got_state.rr_len[c] ||
                    rst.rr_pos[c] != got_state.rr_pos[c] ||
                    rst.rr_act[c] != got_state.rr_act[c]) {
                    std::fprintf(stderr, "  col %d real len=%lld pos=%llu act=%u proto len=%lld pos=%llu act=%u\n",
                                 c, (long long)rst.rr_len[c], (unsigned long long)rst.rr_pos[c],
                                 unsigned(rst.rr_act[c]), (long long)got_state.rr_len[c],
                                 (unsigned long long)got_state.rr_pos[c],
                                 unsigned(got_state.rr_act[c]));
                    break;
                }
            }
            if (rst.m != got_state.m || rst.p != got_state.p ||
                rst.p_sa_last != got_state.p_sa_last ||
                rst.previous_interior != got_state.previous_interior ||
                rst.first != got_state.first) {
                std::fprintf(stderr, "  scalar real m=%lld p=%d t=%llu pi=%llu f=%u proto m=%lld p=%d t=%llu pi=%llu f=%u\n",
                             (long long)rst.m, rst.p, (unsigned long long)rst.p_sa_last,
                             (unsigned long long)rst.previous_interior, unsigned(rst.first),
                             (long long)got_state.m, got_state.p,
                             (unsigned long long)got_state.p_sa_last,
                             (unsigned long long)got_state.previous_interior,
                             unsigned(got_state.first));
            }
            die("actual SweepImpl mismatch");
        }
        ++cases;
        if (do_finish) ++finish_cases;
        max_deferred = std::max<uint64_t>(max_deferred, res.deferred.size());
        deferred_total += res.deferred.size();
    };

    // Exhaustive length <= 3 over small codes/tops/interiors with several
    // incoming states, compared directly against the production SweepImpl.
    {
        const uint8_t codes[] = {0, 1, 2};
        const uint64_t tops[] = {0, 1, 2};
        const uint64_t ints[] = {0, 1, INF64};
        const uint64_t posv[] = {0, 1, 3, 7};
        auto mk = [&](int v) {
            ct::State s;
            s.first = uint8_t(v & 1);
            s.p = v % 4;
            s.p_sa_last = posv[v % 4];
            s.previous_interior = ints[(v / 2) % 3];
            s.m = (v % 3 == 0) ? IINF : int64_t(v % 3);
            for (int c = 0; c < 4; ++c) {
                s.rr_len[c] = int64_t((v + c) % 4) - 1;
                s.rr_pos[c] = posv[(v + 2 * c) % 4];
                s.rr_act[c] = uint8_t((v + c) % 2);
            }
            s.rr_len[0] = int64_t(v % 4) - 1;  // exercise code zero explicitly
            s.rr_pos[0] = posv[v % 4];
            s.rr_act[0] = uint8_t(v % 2);
            return s;
        };
        for (uint64_t len = 0; len <= 3; ++len) {
            uint64_t total = 1;
            for (uint64_t i = 0; i < len; ++i) total *= 27;
            for (uint64_t idx = 0; idx < total; ++idx) {
                uint64_t x = idx;
                std::vector<ct::Event> ev(len);
                for (uint64_t i = 0; i < len; ++i) {
                    const unsigned c = unsigned(x % 3); x /= 3;
                    const unsigned t = unsigned(x % 3); x /= 3;
                    const unsigned in = unsigned(x % 3); x /= 3;
                    ev[i].code = codes[c];
                    ev[i].h = posv[(i + c) % 4];
                    ev[i].t = posv[(i + 2 * c + t) % 4];
                    ev[i].top = tops[t];
                    ev[i].interior = ints[in];
                }
                for (int v = 0; v < 8; ++v) check(ev, mk(v), false, "real-exhaustive");
                if (idx % 211 == 0) check(ev, mk(int(idx % 8)), true, "real-exhaustive-finish");
            }
        }
    }

    // Randomized arbitrary incoming states and event streams.
    for (int trial = 0; trial < 20000; ++trial) {
        ct::State inc;
        inc.first = uint8_t(draw() % 2);
        inc.p = int(draw() % 256);
        inc.p_sa_last = draw() % (n - 1);
        inc.previous_interior = (draw() % 5 == 0) ? INF64 : draw() % 9;
        inc.m = (draw() % 4 == 0) ? IINF : int64_t(draw() % 9) - 1;
        for (int k = 0; k < 8; ++k) {
            const int c = int(draw() % 10);
            inc.rr_len[c] = int64_t(draw() % 9) - 1;
            inc.rr_pos[c] = draw() % (n - 1);
            inc.rr_act[c] = uint8_t(draw() % 2);
        }
        const size_t len = draw() % 10;
        std::vector<ct::Event> ev(len);
        for (size_t i = 0; i < len; ++i) {
            ev[i].code = uint8_t(draw() % 7);  // includes code zero
            ev[i].h = draw() % n;
            ev[i].t = draw() % n;
            ev[i].top = draw() % 10;
            ev[i].interior = (draw() % 5 == 0) ? INF64 : draw() % 10;
        }
        const bool fin = (trial % 7 == 0);
        check(ev, inc, fin, fin ? "real-random-finish" : "real-random");
    }

    // M3 carry probe against the actual SweepImpl.
    {
        std::vector<ct::Event> ev = {
            {1, 10, 11, 5, INF64}, {2, 20, 21, 3, INF64}, {3, 30, 31, 1, INF64}};
        ct::State cold;
        RealRun rc = run_real(ev, cold, 10000, true);
        ct::State hot;
        hot.first = 0;
        hot.p = 9;
        hot.p_sa_last = 401;
        hot.previous_interior = INF64;
        hot.m = IINF;
        hot.rr_len[4] = 10;
        hot.rr_pos[4] = 10000 - 500;
        hot.rr_act[4] = 1;
        RealRun rh = run_real(ev, hot, 10000, true);
        std::printf("REAL_M3_PROBE cold=%zu hot=%zu cold_first=%llu hot_first=%llu\n",
                    rc.out.size(), rh.out.size(),
                    (unsigned long long)(rc.out.empty() ? 0 : rc.out.front()),
                    (unsigned long long)(rh.out.empty() ? 0 : rh.out.front()));
        if (rc.out.size() != 3 || rh.out.size() != 5) die("real M3 probe counts");
        check(ev, cold, true, "real-m3-cold");
        check(ev, hot, true, "real-m3-hot");
    }

    // AABBAB$ run stream from its actual suffix array.
    {
        std::vector<uint8_t> text = {'A', 'A', 'B', 'B', 'A', 'B', '$'};
        const int tn = int(text.size());
        std::vector<int> sa(tn);
        std::iota(sa.begin(), sa.end(), 0);
        std::sort(sa.begin(), sa.end(), [&](int x, int y) {
            return std::lexicographical_compare(text.begin() + x, text.end(),
                                                text.begin() + y, text.end());
        });
        std::vector<int> lcp(tn, 0);
        for (int i = 1; i < tn; ++i) {
            int a = sa[i - 1], b = sa[i], h = 0;
            while (a + h < tn && b + h < tn && text[a + h] == text[b + h]) ++h;
            lcp[i] = h;
        }
        auto code_of = [](uint8_t ch) -> uint8_t {
            if (ch == '$') return 0;
            if (ch == 'A') return 1;
            if (ch == 'B') return 2;
            return 3;
        };
        std::vector<uint8_t> bwt(tn);
        for (int i = 0; i < tn; ++i) bwt[i] = code_of(text[(sa[i] + tn - 1) % tn]);
        std::vector<ct::Event> ev;
        for (int i = 0; i < tn;) {
            int j = i + 1;
            uint64_t interior = INF64;
            while (j < tn && bwt[j] == bwt[i]) {
                interior = std::min(interior, uint64_t(lcp[j]));
                ++j;
            }
            ev.push_back({bwt[i], uint64_t(sa[i]), uint64_t(sa[j - 1]),
                          uint64_t(lcp[i]), interior});
            i = j;
        }
        ct::State cold;
        // n=7, cyclic witness.  Timing: use n=7 by temporarily calling with 7.
        RealRun r = run_real(ev, cold, tn, true);
        ct::Transducer tr(tn, true);
        std::vector<uint64_t> ordinary;
        auto sum = tr.build(ev, &ordinary);
        auto res = tr.resolve(sum, cold);
        std::vector<uint64_t> got = ordinary;
        got.insert(got.end(), res.deferred.begin(), res.deferred.end());
        ct::State gs = res.out;
        auto extra = ct::finish_clamp(gs, tn, true);
        got.insert(got.end(), extra.begin(), extra.end());
        if (sorted_copy(got) != sorted_copy(r.out) || !ct::same_state(to_ct(r.state), gs))
            die("real AABBAB mismatch");
        ++cases;
    }


    // AABCB$ actual suffix array, code-zero payload parity, and composed
    // multi-range parity with empty/single-run ranges.
    {
        FixtureEvents fx = events_from_text("AABCB$");
        if (fx.ev.size() != 6) die("AABCB$ event count");
        ct::State cold;
        RealRun real = run_real(fx.ev, cold, fx.n, true);
        // Prefix B,$,A,C leaves column zero clamped to 0 with retained active
        // payload on production SweepImpl (memo §2.2); the transducer must
        // reproduce the same threshold, position and active flag.
        std::vector<ct::Event> prefix(fx.ev.begin(), fx.ev.begin() + 4);
        RealRun rp = run_real(prefix, cold, fx.n, false);
        if (rp.state.rr_len[0] != 0 || rp.state.rr_act[0] != 1)
            die("AABCB$ production code-zero payload not retained");
        ct::Transducer tr(fx.n, true);
        std::vector<uint64_t> ord;
        auto sum = tr.build(prefix, &ord);
        auto res = tr.resolve(sum, cold);
        ct::State gs = res.out;
        if (!ct::same_state(to_ct(rp.state), gs) ||
            gs.rr_len[0] != 0 || gs.rr_act[0] != 1)
            die("AABCB$ transducer code-zero payload mismatch");
        std::printf("AABCB_CODE0 len0=%lld act0=%u pos0=%llu\n",
                    (long long)rp.state.rr_len[0], unsigned(rp.state.rr_act[0]),
                    (unsigned long long)rp.state.rr_pos[0]);
        if (sorted_copy(rp.out) != sorted_copy(res.deferred))
            die("AABCB$ prefix emission mismatch");
        // Full block against the real SweepImpl.
        auto sum_full = tr.build(fx.ev, &ord);
        auto res_full = tr.resolve(sum_full, cold);
        std::vector<uint64_t> got_full = ord;
        got_full.insert(got_full.end(), res_full.deferred.begin(), res_full.deferred.end());
        ct::State gsf = res_full.out;
        auto extra = ct::finish_clamp(gsf, fx.n, true);
        got_full.insert(got_full.end(), extra.begin(), extra.end());
        if (sorted_copy(got_full) != sorted_copy(real.out) ||
            !ct::same_state(to_ct(real.state), gsf))
            die("AABCB$ full block mismatch");
        ++cases;
        // Every 3-range partition, including empty (zero-run) and single-run
        // ranges; compare carried composition with the uninterrupted real run.
        const size_t m = fx.ev.size();
        for (size_t i = 0; i <= m; ++i)
            for (size_t j = i; j <= m; ++j) {
                std::array<std::pair<size_t, size_t>, 3> parts = {
                    std::pair<size_t, size_t>{0, i},
                    std::pair<size_t, size_t>{i, j},
                    std::pair<size_t, size_t>{j, m}};
                ct::State carry;
                std::vector<uint64_t> got;
                for (const auto& p : parts) {
                    std::vector<ct::Event> slice(fx.ev.begin() + p.first,
                                                 fx.ev.begin() + p.second);
                    std::vector<uint64_t> o;
                    auto s = tr.build(slice, &o);
                    auto r = tr.resolve(s, carry);
                    got.insert(got.end(), o.begin(), o.end());
                    got.insert(got.end(), r.deferred.begin(), r.deferred.end());
                    carry = r.out;
                }
                auto fin = ct::finish_clamp(carry, fx.n, true);
                got.insert(got.end(), fin.begin(), fin.end());
                if (sorted_copy(got) != sorted_copy(real.out) ||
                    !ct::same_state(to_ct(real.state), carry))
                    die("AABCB$ 3-range composition mismatch");
                ++cases;
            }
    }
    // AABBAB$ composed ranges against the real SweepImpl (including empty
    // and single-run ranges).
    {
        FixtureEvents fx = events_from_text("AABBAB$");
        ct::State cold;
        RealRun real = run_real(fx.ev, cold, fx.n, true);
        ct::Transducer tr(fx.n, true);
        const size_t m = fx.ev.size();
        for (size_t i = 0; i <= m; ++i)
            for (size_t j = i; j <= m; ++j) {
                std::array<std::pair<size_t, size_t>, 3> parts = {
                    std::pair<size_t, size_t>{0, i},
                    std::pair<size_t, size_t>{i, j},
                    std::pair<size_t, size_t>{j, m}};
                ct::State carry;
                std::vector<uint64_t> got;
                for (const auto& p : parts) {
                    std::vector<ct::Event> slice(fx.ev.begin() + p.first,
                                                 fx.ev.begin() + p.second);
                    std::vector<uint64_t> o;
                    auto s = tr.build(slice, &o);
                    auto r = tr.resolve(s, carry);
                    got.insert(got.end(), o.begin(), o.end());
                    got.insert(got.end(), r.deferred.begin(), r.deferred.end());
                    carry = r.out;
                }
                auto fin = ct::finish_clamp(carry, fx.n, true);
                got.insert(got.end(), fin.begin(), fin.end());
                if (sorted_copy(got) != sorted_copy(real.out) ||
                    !ct::same_state(to_ct(real.state), carry))
                    die("AABBAB$ 3-range composition mismatch");
                ++cases;
            }
    }
    // A run spanning three row ranges: row-level fragment merge must fold the
    // first continued row's LCP (top_B) into the merged interior before the
    // sweep, matching an uninterrupted run event.
    {
        const uint64_t lcp[5] = {9, 1, 7, 5, 2};
        auto frag = [&](size_t lo, size_t hi) {
            ct::Event e{};
            e.code = 3;
            e.h = lo;
            e.t = hi - 1;
            e.top = lcp[lo];
            e.interior = (hi - lo == 1) ? INF64
                : *std::min_element(&lcp[lo + 1], &lcp[hi]);
            return e;
        };
        auto merge = [](const ct::Event& a, const ct::Event& b) {
            ct::Event m{};
            m.code = a.code;
            m.h = a.h;
            m.t = b.t;
            m.top = a.top;
            m.interior = std::min({a.interior, b.top, b.interior});
            return m;
        };
        ct::Event direct{};
        direct.code = 3; direct.h = 0; direct.t = 4; direct.top = lcp[0];
        direct.interior = *std::min_element(&lcp[1], &lcp[5]);
        ct::Event merged = merge(merge(frag(0, 1), frag(1, 3)), frag(3, 5));
        if (merged.top != direct.top || merged.interior != direct.interior ||
            merged.h != direct.h || merged.t != direct.t)
            die("run spanning three ranges merge");
        std::vector<ct::Event> ev_direct = {direct,
            {1, 10, 11, 2, INF64}, {2, 20, 21, 0, INF64}};
        std::vector<ct::Event> ev_merged = {merged,
            {1, 10, 11, 2, INF64}, {2, 20, 21, 0, INF64}};
        ct::State cold;
        RealRun rd = run_real(ev_direct, cold, 100, true);
        RealRun rm = run_real(ev_merged, cold, 100, true);
        if (sorted_copy(rd.out) != sorted_copy(rm.out) ||
            !ct::same_state(to_ct(rd.state), to_ct(rm.state)))
            die("merged run sweep mismatch");
        ++cases;
    }

    std::printf("CHI_TRANSDUCER_REAL_SWEEP_PASS cases=%" PRIu64 " finish_cases=%" PRIu64
                " max_deferred=%" PRIu64 " deferred_total=%" PRIu64 "\n",
                cases, finish_cases, max_deferred, deferred_total);
    return 0;
}
