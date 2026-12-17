// Independent C++ oracle/test for the Astra first-touch chi multiset transducer
// prototype (xsa/runtime/bit6/chi_transducer.hpp).
//
// The oracle is an independent scalar transcription of SweepImpl::advance /
// finish with the production heap-path semantics, including the code-zero rule
// (threshold clamped, rr_pos/rr_act never cleared, never emitted).  It is not
// the prototype's code path.
#include "../runtime/bit6/chi_transducer.hpp"

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iterator>
#include <numeric>
#include <random>
#include <string>
#include <vector>

namespace ct = chi_transducer;
using ct::INF64;
using ct::IINF;

struct Oracle {
    ct::State s;
    uint64_t n = 0;
    bool cyclic = true;
    std::vector<int>* cols = nullptr;
    uint64_t witness(uint64_t pos) const { return cyclic ? (pos == 0 ? 0 : n - pos) : (n - pos); }
    void reset(std::vector<uint64_t>& out, int64_t m3) {
        for (int cc = 0; cc < ct::COLS; ++cc) {
            if (s.rr_len[cc] > m3) {
                if (cc != 0) {
                    if (s.rr_act[cc]) {
                        out.push_back(s.rr_pos[cc]);
                        if (cols) cols->push_back(cc);
                    }
                    s.rr_pos[cc] = 0;
                    s.rr_act[cc] = 0;
                }
                s.rr_len[cc] = m3;
            }
        }
    }
    void advance(const ct::Event& e, std::vector<uint64_t>& out) {
        const int64_t lcp_b = int64_t(e.top);
        if (s.first) {
            s.p = e.code;
            s.p_sa_last = e.t;
            s.previous_interior = e.interior;
            s.m = ct::IINF;
            s.first = 0;
            return;
        }
        const int64_t m2 = s.previous_interior == ct::INF64 ? ct::IINF
                                                             : int64_t(s.previous_interior);
        s.previous_interior = e.interior;
        const int64_t mm = std::min(s.m, m2);
        if (int(e.code) != s.p) {
            const int64_t m3 = std::min(mm, lcp_b);
            reset(out, m3);
            if (lcp_b > s.rr_len[s.p]) {
                s.rr_len[s.p] = lcp_b;
                s.rr_pos[s.p] = witness(s.p_sa_last);
                s.rr_act[s.p] = 1;
            }
            if (lcp_b > s.rr_len[e.code]) {
                s.rr_len[e.code] = lcp_b;
                s.rr_pos[e.code] = witness(e.h);
                s.rr_act[e.code] = 1;
            }
            s.m = ct::IINF;
        } else {
            s.m = std::min(mm, lcp_b);
        }
        s.p = e.code;
        s.p_sa_last = e.t;
    }
    void finish(std::vector<uint64_t>& out) { reset(out, -1); }
};

static void die(const char* msg) {
    std::fprintf(stderr, "FAIL: %s\n", msg);
    std::exit(1);
}
static void check(bool ok, const char* msg) {
    if (!ok) die(msg);
}

struct Stats {
    uint64_t cases = 0;
    uint64_t failures = 0;
    uint64_t max_deferred = 0;
    uint64_t deferred_total = 0;
    uint64_t cases_with_incoming = 0;
    uint64_t cases_with_candidate = 0;
    uint64_t cases_code0 = 0;
    uint64_t summary_words = 0;
};

static std::vector<uint64_t> sorted_copy(std::vector<uint64_t> v) {
    std::sort(v.begin(), v.end());
    return v;
}

struct Tr {
    uint64_t n;
    bool cyclic;
    ct::Transducer t;
    Tr(uint64_t n_, bool c = true) : n(n_), cyclic(c), t(n_, c) {}
};

// Compare one transducer block against the independent oracle with the same
// incoming state; optionally finish both terminal states too.
static void compare_with(const Tr& tr, const std::vector<ct::Event>& events,
                         const ct::State& incoming, Stats& st, const char* tag,
                         bool do_finish, bool do_state_pre = true) {
    Oracle o;
    o.n = tr.n;
    o.cyclic = tr.cyclic;
    o.s = incoming;
    std::vector<uint64_t> want;
    for (const auto& e : events) o.advance(e, want);
    if (do_finish) o.finish(want);

    std::vector<uint64_t> ordinary;
    auto sum = tr.t.build(events, &ordinary);
    auto res = tr.t.resolve(sum, incoming);
    std::vector<uint64_t> got = ordinary;
    got.insert(got.end(), res.deferred.begin(), res.deferred.end());
    ct::State got_state = res.out;
    if (do_finish) {
        auto extra = ct::finish_clamp(got_state, tr.n, tr.cyclic);
        got.insert(got.end(), extra.begin(), extra.end());
    }
    const auto ws = sorted_copy(want);
    const auto gs = sorted_copy(got);
    const ct::State& wstate = o.s;
    const bool state_ok = ct::same_state(wstate, got_state);
    if (ws != gs || !state_ok) {
        ++st.failures;
        std::fprintf(stderr, "MISMATCH [%s] events=%zu want=%zu got=%zu state_equal=%d\n",
                     tag, events.size(), ws.size(), gs.size(), int(state_ok));
        if (ws != gs) {
            size_t i = 0;
            while (i < ws.size() && i < gs.size() && ws[i] == gs[i]) ++i;
            std::fprintf(stderr, "  first diff at %zu want=%llu got=%llu\n", i,
                         i < ws.size() ? (unsigned long long)ws[i] : 0ull,
                         i < gs.size() ? (unsigned long long)gs[i] : 0ull);
        }
        for (int c = 0; c < ct::COLS; ++c) {
            if (wstate.rr_len[c] != got_state.rr_len[c] ||
                wstate.rr_pos[c] != got_state.rr_pos[c] ||
                wstate.rr_act[c] != got_state.rr_act[c]) {
                std::fprintf(stderr,
                    "  column %d want len=%lld pos=%llu act=%u got len=%lld pos=%llu act=%u\n",
                    c, (long long)wstate.rr_len[c], (unsigned long long)wstate.rr_pos[c],
                    unsigned(wstate.rr_act[c]), (long long)got_state.rr_len[c],
                    (unsigned long long)got_state.rr_pos[c], unsigned(got_state.rr_act[c]));
                break;
            }
        }
        if (wstate.m != got_state.m || wstate.p != got_state.p ||
            wstate.p_sa_last != got_state.p_sa_last ||
            wstate.previous_interior != got_state.previous_interior ||
            wstate.first != got_state.first) {
            std::fprintf(stderr, "  scalar want m=%lld p=%d t=%llu pi=%llu first=%u "
                                 "got m=%lld p=%d t=%llu pi=%llu first=%u\n",
                (long long)wstate.m, wstate.p, (unsigned long long)wstate.p_sa_last,
                (unsigned long long)wstate.previous_interior, unsigned(wstate.first),
                (long long)got_state.m, got_state.p,
                (unsigned long long)got_state.p_sa_last,
                (unsigned long long)got_state.previous_interior,
                unsigned(got_state.first));
        }
        die("transducer/oracle mismatch");
    }
    (void)do_state_pre;
    ++st.cases;
    st.max_deferred = std::max<uint64_t>(st.max_deferred, res.deferred.size());
    st.deferred_total += res.deferred.size();
    if (res.incoming_emissions) ++st.cases_with_incoming;
    if (res.candidate_emissions) ++st.cases_with_candidate;
    for (const auto& e : events)
        if (e.code == 0) { ++st.cases_code0; break; }
    st.summary_words = sum.words();
}

int main() {
    const uint64_t N = 10000;
    {
        ct::Summary s;
        std::printf("SUMMARY_WORDS sizeof=%zu words=%zu\n", sizeof(ct::Summary), s.words());
    }

    Stats st;
    std::mt19937_64 rng(0x5eedc0de1234ull);
    auto draw = [&]() { return rng(); };

    // ---- 1. Handcrafted adversarial cases --------------------------------
    // (a) M3 state-only cold summary counterexample shape, plus warm states.
    {
        Tr tr(10000, true);
        std::vector<ct::Event> ev = {
            {5, 9, 10, 1, INF64}, {6, 11, 11, 1, INF64}, {5, 12, 12, 0, INF64}};
        ct::State cold;
        compare_with(tr, ev, cold, st, "selftest-shape-cold", true);
        ct::State warm;
        warm.first = 0;
        warm.p = 8;
        warm.p_sa_last = 21;
        warm.previous_interior = INF64;
        warm.m = ct::IINF;
        warm.rr_len[7] = 0;
        warm.rr_pos[7] = tr.t.witness(20);
        warm.rr_act[7] = 1;
        warm.rr_len[8] = 1;
        warm.rr_pos[8] = tr.t.witness(21);
        warm.rr_act[8] = 1;
        compare_with(tr, ev, warm, st, "selftest-shape-warm", true);
    }
    // (b) Ordered output differs while multiset matches: alternating codes with
    // decreasing boundary levels.  Both orders carry the same multiset.
    {
        Tr tr(1000, true);
        std::vector<ct::Event> ev;
        for (int i = 0; i < 12; ++i) {
            uint8_t c = uint8_t(1 + (i % 2));
            ev.push_back({c, uint64_t(10 + i), uint64_t(11 + i), uint64_t(20 - i), INF64});
        }
        ct::State inc;
        inc.first = 0;
        inc.p = 3;
        inc.p_sa_last = 500;
        inc.previous_interior = INF64;
        inc.m = ct::IINF;
        inc.rr_len[4] = 25;
        inc.rr_pos[4] = tr.t.witness(600);
        inc.rr_act[4] = 1;
        compare_with(tr, ev, inc, st, "alternating-decreasing", true);
    }
    // (c) Code zero first-touch and stale payload parity.
    {
        Tr tr(500, true);
        std::vector<ct::Event> ev = {
            {0, 3, 4, 5, INF64}, {1, 7, 8, 2, INF64}, {0, 9, 10, 9, INF64},
            {2, 11, 12, 1, INF64}, {0, 13, 14, 0, INF64}};
        ct::State inc;
        inc.first = 0;
        inc.p = 2;
        inc.p_sa_last = 20;
        inc.previous_interior = INF64;
        inc.m = ct::IINF;
        inc.rr_len[0] = 7;
        inc.rr_pos[0] = 333;
        inc.rr_act[0] = 1;
        inc.rr_len[5] = 4;
        inc.rr_pos[5] = 444;
        inc.rr_act[5] = 0;  // stale pos with act=0 must survive a non-firing reset
        compare_with(tr, ev, inc, st, "code0-stale", true);
        ct::State inc2 = inc;
        inc2.rr_len[5] = 9;  // a firing reset clears pos even when act=0
        compare_with(tr, ev, inc2, st, "code0-stale-cleared", true);
    }
    // (d) Empty and single-event blocks.
    {
        Tr tr(50, true);
        ct::State s;
        compare_with(tr, {}, s, st, "empty-block", true);
        compare_with(tr, {{4, 1, 2, 7, INF64}}, s, st, "single-event", true);
    }

    // ---- 2. Exhaustive small alphabet / states ----------------------------
    // Event sequence enumeration over codes {0,1,2}, tops {0,1,2},
    // interiors {0,1,INF64}.  Incoming states cover cold, prefixed and
    // arbitrary variants (including first=true and first=false).
    {
        const uint8_t codes[] = {0, 1, 2};
        const uint64_t tops[] = {0, 1, 2};
        const uint64_t ints[] = {0, 1, INF64};
        const uint64_t posv[] = {0, 1, 3, 7};
        auto make_state = [&](int variant) {
            ct::State s;
            s.first = variant & 1;
            s.p = int(variant % 4);  // includes p=3 outside the alphabet
            s.p_sa_last = posv[variant % 4];
            s.previous_interior = ints[(variant / 2) % 3];
            s.m = (variant % 3 == 0) ? ct::IINF : int64_t(variant % 3);
            for (int c = 0; c < 3; ++c) {
                s.rr_len[c] = int64_t((variant + c) % 4) - 1;  // -1,0,1,2
                s.rr_pos[c] = posv[(variant + 2 * c) % 4];
                s.rr_act[c] = uint8_t((variant + c) % 2);
            }
            // Also exercise a few other columns.
            s.rr_len[17] = int64_t(variant % 3);
            s.rr_pos[17] = posv[(variant + 1) % 4];
            s.rr_act[17] = uint8_t(variant % 2);
            s.rr_len[255] = int64_t((variant + 1) % 3) - 1;
            s.rr_pos[255] = posv[(variant + 3) % 4];
            s.rr_act[255] = uint8_t((variant / 2) % 2);
            return s;
        };
        ct::Transducer tr(N, true);
        Tr wtr(N, true);
        uint64_t maxlen = 4;
        for (uint64_t len = 0; len <= maxlen; ++len) {
            uint64_t total = 1;
            for (uint64_t i = 0; i < len; ++i) total *= 3 * 3 * 3;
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
                if (len <= 3) {
                    for (int variant = 0; variant < 8; ++variant) {
                        compare_with(wtr, ev, make_state(variant), st, "exhaustive", true);
                    }
                } else {
                    // Length 4 is fully enumerated with four incoming-state
                    // variants.
                    for (int variant : {0, 1, 2, 5}) {
                        compare_with(wtr, ev, make_state(variant), st, "exhaustive4", true);
                    }
                }
            }
        }
        std::printf("EXHAUSTIVE_SMALL cases=%" PRIu64 "\n", st.cases);
    }

    // ---- 3. Exhaustive single-column incoming state grid ------------------
    // A family of event sequences touches: first participation at reset 1/2/3,
    // emission, overwrite, live-at-end, ties, same-code m accumulation, code 0.
    {
        std::vector<std::vector<ct::Event>> seqs = {
            {{1, 1, 2, 3, INF64}},
            {{1, 1, 2, 3, INF64}, {2, 4, 5, 1, INF64}},
            {{1, 1, 2, 5, INF64}, {2, 4, 5, 5, INF64}, {1, 6, 7, 2, INF64}},
            {{1, 1, 2, 5, INF64}, {2, 4, 5, 2, INF64}, {1, 6, 7, 1, INF64}},
            {{1, 1, 2, 5, INF64}, {2, 4, 5, 2, INF64}, {1, 6, 7, 9, INF64}},
            {{0, 1, 2, 5, INF64}, {1, 4, 5, 2, INF64}, {0, 6, 7, 9, INF64}},
            {{0, 1, 2, 5, INF64}, {1, 4, 5, 2, INF64}, {2, 6, 7, 1, INF64}},
            {{1, 1, 2, 3, INF64}, {1, 4, 5, 2, INF64}, {2, 6, 7, 7, INF64}},
            {{1, 1, 2, 3, 1}, {2, 4, 5, 2, 2}, {1, 6, 7, 0, INF64}},
            {{1, 1, 2, 4, INF64}, {2, 4, 5, 4, INF64}, {3, 6, 7, 4, INF64}, {1, 8, 9, 0, INF64}},
        };
        Tr tr(100, true);
        const uint64_t posv[] = {0, 1, 5};
        for (size_t si = 0; si < seqs.size(); ++si) {
            for (int col : {0, 1, 2, 3}) {
                for (int x = -1; x <= 4; ++x) {
                    for (int act = 0; act < 2; ++act) {
                        for (int pi = 0; pi < 3; ++pi) {
                            for (int mcase = 0; mcase < 4; ++mcase) {
                                for (int pcase = 0; pcase < 4; ++pcase) {
                                    for (int first = 0; first < 2; ++first) {
                                        for (int psacase = 0; psacase < 3; ++psacase) {
                                            ct::State inc;
                                            inc.first = uint8_t(first);
                                            inc.p = pcase;
                                            inc.p_sa_last = posv[psacase];
                                            inc.previous_interior =
                                                mcase == 0 ? INF64 : uint64_t(mcase);
                                            inc.m = (mcase == 3) ? ct::IINF : int64_t(mcase);
                                            inc.rr_len[col] = x;
                                            inc.rr_pos[col] = posv[pi];
                                            inc.rr_act[col] = uint8_t(act);
                                            compare_with(tr, seqs[si], inc, st,
                                                         "single-column-grid", false);
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        std::printf("EXHAUSTIVE_SINGLE_COLUMN_GRID cases=%" PRIu64 "\n", st.cases);
    }

    // ---- 4. Random arbitrary incoming states and random event streams -----
    {
        Tr tr(100000, true);
        for (int trial = 0; trial < 50000; ++trial) {
            ct::State inc;
            inc.first = uint8_t(draw() % 2);
            inc.p = int(draw() % 256);
            inc.p_sa_last = draw() % 99999;
            inc.previous_interior = (draw() % 5 == 0) ? INF64 : draw() % 5;
            inc.m = (draw() % 4 == 0) ? ct::IINF : int64_t(draw() % 5) - 1;
            const int ncols = 1 + int(draw() % 6);
            for (int k = 0; k < ncols; ++k) {
                const int c = int(draw() % 8);
                inc.rr_len[c] = int64_t(draw() % 7) - 1;
                inc.rr_pos[c] = draw() % 99999;
                inc.rr_act[c] = uint8_t(draw() % 2);
            }
            const size_t len = draw() % 10;
            std::vector<ct::Event> ev(len);
            for (size_t i = 0; i < len; ++i) {
                ev[i].code = uint8_t(draw() % 6);
                ev[i].h = draw() % 99999;
                ev[i].t = draw() % 99999;
                ev[i].top = draw() % 8;
                ev[i].interior = (draw() % 5 == 0) ? INF64 : draw() % 8;
            }
            compare_with(tr, ev, inc, st, "random-arbitrary", true);
        }
        std::printf("RANDOM_ABSOLUTE cases=%" PRIu64 "\n", st.cases);
    }
    // Non-cyclic witness mapping (bigN - pos) parity on a smaller random set.
    {
        Tr tr(100000, false);
        for (int trial = 0; trial < 5000; ++trial) {
            ct::State inc;
            inc.first = uint8_t(draw() % 2);
            inc.p = int(draw() % 8);
            inc.p_sa_last = draw() % 99999;
            inc.previous_interior = (draw() % 5 == 0) ? INF64 : draw() % 5;
            inc.m = (draw() % 4 == 0) ? IINF : int64_t(draw() % 5) - 1;
            for (int k = 0; k < 6; ++k) {
                const int c = int(draw() % 8);
                inc.rr_len[c] = int64_t(draw() % 7) - 1;
                inc.rr_pos[c] = draw() % 99999;
                inc.rr_act[c] = uint8_t(draw() % 2);
            }
            const size_t len = draw() % 8;
            std::vector<ct::Event> ev(len);
            for (size_t i = 0; i < len; ++i) {
                ev[i].code = uint8_t(draw() % 6);
                ev[i].h = draw() % 99999;
                ev[i].t = draw() % 99999;
                ev[i].top = draw() % 8;
                ev[i].interior = (draw() % 5 == 0) ? INF64 : draw() % 8;
            }
            compare_with(tr, ev, inc, st, "random-noncyclic", true);
        }
        std::printf("RANDOM_NONCYCLIC cases=%" PRIu64 "\n", st.cases);
    }

    // ---- 5. Composition / open-seam splits --------------------------------
    // For random event streams split at every boundary (including empty
    // blocks), resolve the left block, feed its outgoing state into the right
    // block, and require the concatenated ordinary+deferred multiset and final
    // state to equal the oracle on the whole stream.
    {
        Tr tr(50000, true);
        uint64_t splits = 0;
        for (int trial = 0; trial < 2000; ++trial) {
            const size_t len = 1 + draw() % 8;
            std::vector<ct::Event> ev(len);
            for (size_t i = 0; i < len; ++i) {
                ev[i].code = uint8_t(draw() % 4);
                ev[i].h = draw() % 49999;
                ev[i].t = draw() % 49999;
                ev[i].top = draw() % 7;
                ev[i].interior = (draw() % 4 == 0) ? INF64 : draw() % 7;
            }
            ct::State inc;
            inc.first = uint8_t(draw() % 2);
            inc.p = int(draw() % 4);
            inc.p_sa_last = draw() % 49999;
            inc.previous_interior = (draw() % 4 == 0) ? INF64 : draw() % 7;
            inc.m = (draw() % 3 == 0) ? ct::IINF : int64_t(draw() % 5);
            for (int c = 0; c < 4; ++c) {
                inc.rr_len[c] = int64_t(draw() % 6) - 1;
                inc.rr_pos[c] = draw() % 49999;
                inc.rr_act[c] = uint8_t(draw() % 2);
            }
            Oracle o;
            o.n = tr.n;
            o.cyclic = tr.cyclic;
            o.s = inc;
            std::vector<uint64_t> want_all;
            for (const auto& e : ev) o.advance(e, want_all);
            o.finish(want_all);
            for (size_t cut = 0; cut <= len; ++cut) {
                std::vector<ct::Event> left(ev.begin(), ev.begin() + cut);
                std::vector<ct::Event> right(ev.begin() + cut, ev.end());
                std::vector<uint64_t> ordL, ordR;
                auto sumL = tr.t.build(left, &ordL);
                auto sumR = tr.t.build(right, &ordR);
                auto resL = tr.t.resolve(sumL, inc);
                auto resR = tr.t.resolve(sumR, resL.out);
                std::vector<uint64_t> got = ordL;
                got.insert(got.end(), resL.deferred.begin(), resL.deferred.end());
                got.insert(got.end(), ordR.begin(), ordR.end());
                got.insert(got.end(), resR.deferred.begin(), resR.deferred.end());
                auto extra = ct::finish_clamp(resR.out, tr.n, tr.cyclic);
                got.insert(got.end(), extra.begin(), extra.end());
                const auto ws = sorted_copy(want_all);
                const auto gs = sorted_copy(got);
                if (ws != gs || !ct::same_state(o.s, resR.out)) {
                    std::fprintf(stderr, "SPLIT MISMATCH trial=%d len=%zu cut=%zu\n",
                                 trial, len, cut);
                    die("split/composition mismatch");
                }
                ++st.cases;
                ++splits;
            }
        }
        std::printf("COMPOSITION_SPLITS=%" PRIu64 " total_cases=%" PRIu64 "\n", splits, st.cases);
    }

    // ---- 6. M3 carry probe, same-m1 example, and code-zero note ------------
    {
        Tr tr(10000, true);
        auto local = [&]() {
            return std::vector<ct::Event>{
                {1, 10, 11, 5, INF64}, {2, 20, 21, 3, INF64}, {3, 30, 31, 1, INF64}};
        };
        const auto ev = local();
        ct::State cold;
        Oracle oc;
        oc.n = tr.n;
        oc.cyclic = tr.cyclic;
        oc.s = cold;
        std::vector<uint64_t> cold_out;
        for (const auto& e : ev) oc.advance(e, cold_out);
        oc.finish(cold_out);
        ct::State hot;
        hot.first = 0;
        hot.p = 9;
        hot.p_sa_last = 401;
        hot.previous_interior = INF64;
        hot.m = ct::IINF;
        hot.rr_len[4] = 10;
        hot.rr_pos[4] = tr.t.witness(500);
        hot.rr_act[4] = 1;
        Oracle oh;
        oh.n = tr.n;
        oh.cyclic = tr.cyclic;
        oh.s = hot;
        std::vector<uint64_t> hot_out;
        for (const auto& e : ev) oh.advance(e, hot_out);
        oh.finish(hot_out);
        std::printf("M3_PROBE cold=%zu hot=%zu cold_first=%llu hot_first=%llu\n",
                    cold_out.size(), hot_out.size(),
                    (unsigned long long)(cold_out.empty() ? 0 : cold_out.front()),
                    (unsigned long long)(hot_out.empty() ? 0 : hot_out.front()));
        check(cold_out.size() == 3 && hot_out.size() == 5, "M3 carry probe counts");
        compare_with(tr, ev, cold, st, "m3-probe-cold", true);
        compare_with(tr, ev, hot, st, "m3-probe-hot", true);

        // Same m1-visible (code,length) with different LCP/positions.
        std::vector<ct::Event> a = {{1, 100, 101, 2, INF64}, {2, 200, 201, 9, INF64},
                                    {3, 300, 301, 4, INF64}};
        std::vector<ct::Event> b = {{1, 150, 151, 2, INF64}, {2, 250, 251, 9, INF64},
                                    {3, 350, 351, 4, INF64}};
        Oracle oa, ob;
        oa.n = ob.n = tr.n;
        oa.cyclic = ob.cyclic = tr.cyclic;
        std::vector<uint64_t> ao, bo;
        for (const auto& e : a) oa.advance(e, ao);
        oa.finish(ao);
        for (const auto& e : b) ob.advance(e, bo);
        ob.finish(bo);
        check(ao != bo, "same m1 should differ");
        compare_with(tr, a, ct::State(), st, "same-m1-a", true);
        compare_with(tr, b, ct::State(), st, "same-m1-b", true);
    }

    // ---- 7. Actual suffix arrays and the M3 AABBAB$ counterexample --------
    {
        // AABBAB$ -> SA [6,0,4,1,5,3,2], BWT "B$BAABA".
        std::vector<uint8_t> text = {'A', 'A', 'B', 'B', 'A', 'B', '$'};
        auto code_of = [](uint8_t ch) -> uint8_t {
            if (ch == '$') return 0;
            if (ch == 'A') return 1;
            if (ch == 'B') return 2;
            return 3;
        };
        auto build_rows = [&](const std::vector<uint8_t>& t, std::vector<int>& sa,
                              std::vector<int>& lcp, std::vector<uint8_t>& bwt_code) {
            const int n = int(t.size());
            sa.resize(n);
            std::iota(sa.begin(), sa.end(), 0);
            std::sort(sa.begin(), sa.end(), [&](int x, int y) {
                return std::lexicographical_compare(t.begin() + x, t.end(), t.begin() + y,
                                                    t.end());
            });
            lcp.assign(n, 0);
            for (int i = 1; i < n; ++i) {
                int a = sa[i - 1], b = sa[i], h = 0;
                while (a + h < n && b + h < n && t[a + h] == t[b + h]) ++h;
                lcp[i] = h;
            }
            bwt_code.resize(n);
            for (int i = 0; i < n; ++i) {
                const int p = sa[i];
                bwt_code[i] = code_of(t[(p + n - 1) % n]);
            }
        };
        auto runs_from_rows = [](const std::vector<int>& sa, const std::vector<int>& lcp,
                                 const std::vector<uint8_t>& bwt) {
            std::vector<ct::Event> ev;
            for (size_t i = 0; i < sa.size();) {
                size_t j = i + 1;
                uint64_t interior = INF64;
                while (j < sa.size() && bwt[j] == bwt[i]) {
                    interior = std::min(interior, uint64_t(lcp[j]));
                    ++j;
                }
                ev.push_back({bwt[i], uint64_t(sa[i]), uint64_t(sa[j - 1]),
                              uint64_t(lcp[i]), interior});
                i = j;
            }
            return ev;
        };
        std::vector<int> sa, lcp;
        std::vector<uint8_t> bwt;
        build_rows(text, sa, lcp, bwt);
        const std::vector<int> want_sa = {6, 0, 4, 1, 5, 3, 2};
        check(sa == want_sa, "AABBAB$ SA mismatch");
        std::string bwt_str;
        for (size_t i = 0; i < sa.size(); ++i) {
            const int p = sa[i];
            bwt_str.push_back(text[(p + int(text.size()) - 1) % int(text.size())]);
        }
        check(bwt_str == "B$BAABA", "AABBAB$ BWT mismatch");
        auto ev = runs_from_rows(sa, lcp, bwt);
        Tr tr(text.size(), true);
        // Oracle whole stream.
        Oracle o;
        o.n = tr.n;
        o.cyclic = tr.cyclic;
        std::vector<uint64_t> full;
        for (const auto& e : ev) o.advance(e, full);
        o.finish(full);
        // Cut before rank 5: rank 5 starts a fresh run in this example.
        const size_t cut = 3;  // runs: rows0(B),1($),2(B),3-4(A),5(B),6(A)
        std::vector<ct::Event> left(ev.begin(), ev.begin() + cut);
        std::vector<ct::Event> right(ev.begin() + cut, ev.end());
        Oracle ol;
        ol.n = tr.n;
        ol.cyclic = tr.cyclic;
        std::vector<uint64_t> left_out;
        for (const auto& e : left) ol.advance(e, left_out);
        Oracle oc = ol;  // carried after cut
        std::vector<uint64_t> cold_suffix, carried_suffix;
        // cold local sweep on right events (starts first=true)
        Oracle coldr;
        coldr.n = tr.n;
        coldr.cyclic = tr.cyclic;
        for (const auto& e : right) coldr.advance(e, cold_suffix);
        coldr.finish(cold_suffix);
        for (const auto& e : right) oc.advance(e, carried_suffix);
        oc.finish(carried_suffix);
        std::printf("AABBAB_CUT cut_rank=5 cold_suffix=%zu carried_suffix=%zu\n",
                    cold_suffix.size(), carried_suffix.size());
        compare_with(tr, ev, ct::State(), st, "aabbab-full", true);
        compare_with(tr, right, ol.s, st, "aabbab-carried-suffix", true);
        // Composition check.
        std::vector<uint64_t> ordL, ordR;
        auto sumL = tr.t.build(left, &ordL);
        auto sumR = tr.t.build(right, &ordR);
        auto resL = tr.t.resolve(sumL, ct::State());
        auto resR = tr.t.resolve(sumR, resL.out);
        std::vector<uint64_t> got = ordL;
        got.insert(got.end(), resL.deferred.begin(), resL.deferred.end());
        got.insert(got.end(), ordR.begin(), ordR.end());
        got.insert(got.end(), resR.deferred.begin(), resR.deferred.end());
        auto extra = ct::finish_clamp(resR.out, tr.n, tr.cyclic);
        got.insert(got.end(), extra.begin(), extra.end());
        check(sorted_copy(got) == sorted_copy(full), "AABBAB composition mismatch");
        check(ct::same_state(resR.out, o.s), "AABBAB terminal state mismatch");
    }

    // ---- 8. Random actual suffix arrays, every prefix split ---------------
    {
        uint64_t sa_cases = 0;
        uint64_t prefix_comparisons = 0;
        for (int trial = 0; trial < 1400; ++trial) {
            const int k = 2 + int(draw() % 4);        // alphabet 1..k plus sentinel 0
            const int body = 4 + int(draw() % 44);
            std::vector<uint8_t> text(body + 1);
            for (int i = 0; i < body; ++i) text[i] = uint8_t(1 + (draw() % k));
            text[body] = 0;  // unique smallest sentinel
            const int n = int(text.size());
            std::vector<int> sa(n);
            std::iota(sa.begin(), sa.end(), 0);
            std::sort(sa.begin(), sa.end(), [&](int x, int y) {
                return std::lexicographical_compare(text.begin() + x, text.end(),
                                                    text.begin() + y, text.end());
            });
            std::vector<int> lcp(n, 0);
            for (int i = 1; i < n; ++i) {
                int a = sa[i - 1], b = sa[i], h = 0;
                while (a + h < n && b + h < n && text[a + h] == text[b + h]) ++h;
                lcp[i] = h;
            }
            std::vector<uint8_t> bwt(n);
            for (int i = 0; i < n; ++i) {
                const int p = sa[i];
                bwt[i] = text[(p + n - 1) % n];
            }
            std::vector<ct::Event> ev;
            for (int i = 0; i < n;) {
                int j = i + 1;
                uint64_t interior = INF64;
                while (j < n && bwt[j] == bwt[i]) {
                    interior = std::min(interior, uint64_t(lcp[j]));
                    ++j;
                }
                ev.push_back({bwt[i], uint64_t(sa[i]), uint64_t(sa[j - 1]),
                              uint64_t(lcp[i]), interior});
                i = j;
            }
            Tr tr(n, true);
            Oracle full;
            full.n = tr.n;
            full.cyclic = tr.cyclic;
            std::vector<uint64_t> full_out;
            for (const auto& e : ev) full.advance(e, full_out);
            full.finish(full_out);
            compare_with(tr, ev, ct::State(), st, "sa-full", true);
            ++sa_cases;
            for (size_t cut = 0; cut <= ev.size(); ++cut) {
                std::vector<ct::Event> left(ev.begin(), ev.begin() + cut);
                std::vector<ct::Event> right(ev.begin() + cut, ev.end());
                Oracle ol;
                ol.n = tr.n;
                ol.cyclic = tr.cyclic;
                std::vector<uint64_t> left_out;
                for (const auto& e : left) ol.advance(e, left_out);
                compare_with(tr, right, ol.s, st, "sa-suffix", true);
                // Composition across the cut.
                std::vector<uint64_t> ordL, ordR;
                auto sumL = tr.t.build(left, &ordL);
                auto sumR = tr.t.build(right, &ordR);
                auto resL = tr.t.resolve(sumL, ct::State());
                auto resR = tr.t.resolve(sumR, resL.out);
                std::vector<uint64_t> got = ordL;
                got.insert(got.end(), resL.deferred.begin(), resL.deferred.end());
                got.insert(got.end(), ordR.begin(), ordR.end());
                got.insert(got.end(), resR.deferred.begin(), resR.deferred.end());
                auto extra = ct::finish_clamp(resR.out, tr.n, tr.cyclic);
                got.insert(got.end(), extra.begin(), extra.end());
                check(sorted_copy(got) == sorted_copy(full_out), "SA split composition emissions");
                check(ct::same_state(resR.out, full.s), "SA split composition state");
                ++prefix_comparisons;
                ++st.cases;
            }
        }
        std::printf("ACTUAL_SA cases=%" PRIu64 " prefixes=%" PRIu64 "\n",
                    sa_cases, prefix_comparisons);
    }

    // ---- 9. M3 census-style random trials (production semantics) ----------
    {
        Tr tr(N, true);
        uint64_t trials = 2000, differing = 0, total_sym = 0, max_sym = 0;
        uint64_t max_col_diff = 0;
        auto rand_runs = [&](int count, int ncols, std::vector<ct::Event>& runs) {
            uint8_t prev = 255;
            for (int i = 0; i < count; ++i) {
                uint8_t c = uint8_t(draw() % ncols);
                while (c == prev) c = uint8_t(draw() % ncols);
                prev = c;
                const uint64_t ln = 1 + draw() % 4;
                const uint64_t h = 1 + draw() % (N - 2);
                const uint64_t t = 1 + draw() % (N - 2);
                static const uint64_t tops[] = {0, 1, 2, 3, 5, 8, 20};
                static const uint64_t ints[] = {INF64, 0, 1, 2, 4, 10};
                runs.push_back({c, h, t, tops[draw() % 7],
                                ln > 1 ? ints[draw() % 6] : INF64});
            }
        };
        for (uint64_t trial = 0; trial < trials; ++trial) {
            const int ncols = (draw() % 3 == 0) ? 8 : ((draw() % 2) ? 64 : 256);
            std::vector<ct::Event> runs;
            rand_runs(1 + int(draw() % 40), ncols, runs);
            std::vector<ct::Event> prefix;
            rand_runs(int(draw() % 30), 8, prefix);
            Oracle seed;
            seed.n = N;
            seed.cyclic = true;
            std::vector<uint64_t> seed_out;
            for (const auto& e : prefix) seed.advance(e, seed_out);
            Oracle exact = seed;
            std::vector<uint64_t> exact_out;
            std::vector<int> exact_cols;
            exact.cols = &exact_cols;
            for (const auto& e : runs) exact.advance(e, exact_out);
            exact.finish(exact_out);
            Oracle cold;
            cold.n = N;
            cold.cyclic = true;
            std::vector<uint64_t> cold_out;
            std::vector<int> cold_cols;
            cold.cols = &cold_cols;
            for (const auto& e : runs) cold.advance(e, cold_out);
            cold.finish(cold_out);
            auto set_of = [](const std::vector<uint64_t>& v) {
                auto s = v;
                std::sort(s.begin(), s.end());
                s.erase(std::unique(s.begin(), s.end()), s.end());
                return s;
            };
            auto es = set_of(exact_out), cs = set_of(cold_out);
            std::vector<uint64_t> sym;
            std::set_symmetric_difference(es.begin(), es.end(), cs.begin(), cs.end(),
                                          std::back_inserter(sym));
            const uint64_t sym_n = sym.size();
            if (sym_n) ++differing;
            total_sym += sym_n;
            max_sym = std::max(max_sym, sym_n);
            std::array<int64_t, ct::COLS> ec{}, cc{};
            for (int c : exact_cols) ++ec[c];
            for (int c : cold_cols) ++cc[c];
            for (int c = 0; c < ct::COLS; ++c)
                max_col_diff = std::max<uint64_t>(max_col_diff,
                    uint64_t(std::llabs(ec[c] - cc[c])));
            // Exactness against the transducer.
            std::vector<uint64_t> ord;
            auto sum = tr.t.build(runs, &ord);
            auto res = tr.t.resolve(sum, seed.s);
            std::vector<uint64_t> got = ord;
            got.insert(got.end(), res.deferred.begin(), res.deferred.end());
            auto extra = ct::finish_clamp(res.out, N, true);
            got.insert(got.end(), extra.begin(), extra.end());
            auto want = exact_out;
            std::sort(want.begin(), want.end());
            std::sort(got.begin(), got.end());
            if (want != got || !ct::same_state(res.out, exact.s)) {
                std::fprintf(stderr, "CENSUS MISMATCH trial=%llu\n",
                             (unsigned long long)trial);
                die("M3 census exactness failure");
            }
            ++st.cases;
            st.max_deferred = std::max<uint64_t>(st.max_deferred, res.deferred.size());
            st.deferred_total += res.deferred.size();
        }
        std::printf("M3_CENSUS_PRODUCTION trials=%" PRIu64 " differing=%" PRIu64
                    " mean_symdiff=%.3f max_symdiff=%" PRIu64
                    " max_per_column_count_diff=%" PRIu64 "\n",
                    trials, differing, double(total_sym) / double(trials), max_sym,
                    max_col_diff);
        check(max_col_diff <= 2, "production census per-column count difference > 2");
    }

    std::printf("CHI_TRANSDUCER_ORACLE_PASS cases=%" PRIu64 " failures=%" PRIu64
                " summary_bytes=%zu summary_words=%zu max_deferred=%" PRIu64
                " deferred_total=%" PRIu64 " cases_incoming=%" PRIu64
                " cases_candidate=%" PRIu64 " cases_code0=%" PRIu64 "\n",
                st.cases, st.failures, sizeof(ct::Summary), st.summary_words,
                st.max_deferred, st.deferred_total, st.cases_with_incoming,
                st.cases_with_candidate, st.cases_code0);
    return 0;
}
