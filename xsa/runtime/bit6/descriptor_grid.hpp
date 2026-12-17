// PROTOTYPE / ORACLE ONLY.  Not included by the default production build.
//
// Exact descriptor-grid run algebra from
// astra-stocktake/05_m11_one_expansion_memo.md §3:
//
//   G = (N, R, f, l, F, L)
//
// N row mass, R local run count, f/l first/last symbol (one mapped code
// domain), F/L first/last run lengths.  compose() is exactly the projection of
// run-length concatenation and is associative; the empty interval is the
// identity.  closed_runs()/closed_bases() are the global ownership formula
// (a continued outgoing run is not closed by its left range), and
// sample_indices() names the m11 global run grid for any stride exponent.
//
// The dedicated Lean lane formalizes the same composition law; this header is
// the executable prototype/test algebra, not a production activation.
#pragma once
#include <algorithm>
#include <cstdint>
#include <vector>

namespace descriptor_grid {
using U = uint64_t;

struct Grid {
    U n = 0;          // row mass
    U r = 0;          // local run count
    uint16_t f = 0;   // first symbol (mapped code)
    uint16_t l = 0;   // last symbol (mapped code)
    U F = 0;          // first run length
    U L = 0;          // last run length
};

inline Grid empty_grid() { return Grid{}; }

inline Grid single_run(uint16_t sym, U len) {
    if (!len) return Grid{};
    Grid g;
    g.n = len;
    g.r = 1;
    g.f = g.l = sym;
    g.F = g.L = len;
    return g;
}

// Adjoining intervals A, B; delta = [l_A == f_B].
inline Grid compose(const Grid& a, const Grid& b) {
    if (!a.r) return b;
    if (!b.r) return a;
    const bool edge = a.l == b.f;
    Grid g;
    g.n = a.n + b.n;
    g.r = a.r + b.r - (edge ? 1 : 0);
    g.f = a.f;
    g.l = b.l;
    g.F = a.F + ((a.r == 1 && edge) ? b.F : 0);
    g.L = b.L + ((b.r == 1 && edge) ? a.L : 0);
    return g;
}

inline bool same_grid(const Grid& a, const Grid& b) {
    return a.n == b.n && a.r == b.r && a.f == b.f && a.l == b.l &&
           a.F == b.F && a.L == b.L;
}

// For range g: e_g = [g+1<K && l_g == f_{g+1}], C_g = R_g - e_g.
inline std::vector<U> closed_runs(const std::vector<Grid>& gs) {
    std::vector<U> c(gs.size(), 0);
    for (size_t g = 0; g < gs.size(); ++g) {
        const bool edge = (g + 1 < gs.size()) && gs[g].l == gs[g + 1].f;
        c[g] = gs[g].r - (edge ? 1 : 0);
    }
    return c;
}

// B_g = sum_{i<g} C_i; the range owns the globally closed runs [B_g, B_g+C_g).
inline std::vector<U> closed_bases(const std::vector<Grid>& gs) {
    const std::vector<U> c = closed_runs(gs);
    std::vector<U> b(gs.size(), 0);
    U sum = 0;
    for (size_t g = 0; g < gs.size(); ++g) {
        b[g] = sum;
        sum += c[g];
    }
    return b;
}

inline bool sampled_run(U global_run, unsigned exp) {
    return (global_run & ((U(1) << exp) - 1)) == 0;
}

// Samples at global runs 0, S, 2S, ... strictly below total_runs.
inline U sample_count(U total_runs, unsigned exp) {
    if (!total_runs) return 0;
    const U stride = U(1) << exp;
    return (total_runs - 1) / stride + 1;
}

inline std::vector<U> sample_indices(U total_runs, unsigned exp) {
    const U stride = U(1) << exp;
    std::vector<U> out;
    if (!total_runs) return out;
    out.reserve(size_t(sample_count(total_runs, exp)));
    for (U k = 0; k < total_runs; k += stride) out.push_back(k);
    return out;
}

// Streaming builder for one interval/range summary.  push_run() appends a
// constant-symbol block; push_symbol() appends one row.
class Builder {
public:
    void clear() {
        g_ = Grid{};
        open_ = false;
        cur_sym_ = 0;
        cur_len_ = 0;
    }

    void push_run(uint16_t sym, U len) {
        if (!len) return;
        if (open_ && cur_sym_ == sym) {
            cur_len_ += len;
            return;
        }
        flush();
        open_ = true;
        cur_sym_ = sym;
        cur_len_ = len;
    }

    void push_symbol(uint16_t sym) { push_run(sym, 1); }

    Grid finish() {
        flush();
        return g_;
    }

private:
    void flush() {
        if (!open_) return;
        g_ = compose(g_, single_run(cur_sym_, cur_len_));
        open_ = false;
        cur_len_ = 0;
    }

    Grid g_{};
    bool open_ = false;
    uint16_t cur_sym_ = 0;
    U cur_len_ = 0;
};

}  // namespace descriptor_grid
