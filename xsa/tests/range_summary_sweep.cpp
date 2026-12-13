#include "range_summary.hpp"
#include <cstdio>
#include <cstdlib>
#include <random>

using namespace rangesummary;

// The original scalar transition, kept as an independent oracle.
struct ScalarSweep {
    SweepState s;
    uint64_t n_;
    explicit ScalarSweep(uint64_t n = 0) : n_(n) { s.rr_len.fill(-1); }
    uint64_t witness(uint64_t pos) const { return pos == 0 ? 0 : n_ - pos; }
    void advance(uint8_t c, uint64_t h, uint64_t t, uint64_t top, uint64_t interior) {
        const int64_t lcp_b = int64_t(top);
        if (s.first) {
            s.p = c; s.p_sa_last = t; s.previous_interior = interior;
            s.m = IINF; s.first = 0; return;
        }
        const int64_t m2 = s.previous_interior == INF64 ? IINF : int64_t(s.previous_interior);
        s.previous_interior = interior;
        const int64_t mm = std::min(s.m, m2);
        if (c != s.p) {
            const int64_t m3 = std::min(mm, lcp_b);
            for (unsigned cc = 0; cc < 256; ++cc) {
                if (m3 >= s.rr_len[cc]) continue;
                s.rr_len[cc] = m3;
                if (cc) { s.rr_pos[cc] = 0; s.rr_act[cc] = 0; }
            }
            if (lcp_b > s.rr_len[s.p]) {
                s.rr_len[s.p] = lcp_b; s.rr_pos[s.p] = witness(s.p_sa_last); s.rr_act[s.p] = 1;
            }
            if (lcp_b > s.rr_len[c]) {
                s.rr_len[c] = lcp_b; s.rr_pos[c] = witness(h); s.rr_act[c] = 1;
            }
            s.m = IINF;
        } else {
            s.m = std::min(mm, lcp_b);
        }
        s.p = c; s.p_sa_last = t;
    }
};

static bool same(const SweepState& a, const SweepState& b) {
    return a.rr_len == b.rr_len && a.rr_pos == b.rr_pos && a.rr_act == b.rr_act &&
           a.m == b.m && a.p == b.p && a.p_sa_last == b.p_sa_last &&
           a.previous_interior == b.previous_interior && a.first == b.first;
}

int main() {
    std::mt19937_64 rng(0x5eed1234);
    for (int trial = 0; trial < 8; ++trial) {
        const uint64_t n = 1'000'000'000;
        SweepTracker fast(n);
        ScalarSweep slow(n);
        uint8_t previous = 0;
        for (int step = 0; step < 300000; ++step) {
            // Production runs alternate codes, but exercise the same-code branch
            // too so the affected state machine is not just the common case.
            uint8_t c = uint8_t(rng() & 255);
            if ((step & 3) != 0 && c == previous) c ^= 1;
            const uint64_t h = rng() % 2'000'000;
            const uint64_t t = rng() % n;
            const uint64_t top = (rng() & 15) == 0 ? (rng() % 100) : (rng() % 2'000'000);
            const uint64_t interior = (rng() & 31) == 0 ? INF64 : (rng() % 2'000'000);
            fast.advance(c, h, t, top, interior);
            slow.advance(c, h, t, top, interior);
            if (!same(fast.s, slow.s)) {
                std::fprintf(stderr,
                    "MISMATCH trial=%d step=%d c=%u h=%llu t=%llu top=%llu int=%llu\n",
                    trial, step, unsigned(c),
                    (unsigned long long)h, (unsigned long long)t,
                    (unsigned long long)top, (unsigned long long)interior);
                return 1;
            }
            previous = c;
        }
    }
    std::puts("PASS range-summary sweep heap equals scalar transition for 2,400,000 advances");
    return 0;
}
