#!/usr/bin/env python3
"""Exact-chi carry-dependence census (M3 proof experiment).

SweepImpl (xsa/runtime/bit6/xsa_finish.cpp) emits a witness when a per-symbol
threshold raised at an earlier run boundary is later clamped below it.  This
reimplementation of the same state machine on maximal run streams measures how
much a range's witness set depends on the incoming carry:

  * cold local sweep vs exact carried state over the same range;
  * identical m1-visible (code, length) streams with different LCP/positions.

It also records the measured structure used for the blocker argument: the
symmetric difference is bounded by two positions per column, but the positions
and their emitting boundaries are not derivable from a fragment m1 payload or
from the compact state-transition summary alone.
"""
import collections
import random

IINF = (1 << 63) - 1
INF = (1 << 64) - 1
COLS = 256


class Sweep:
    def __init__(self, n):
        self.n = n
        self.rr_len = [-1] * COLS
        self.rr_pos = [0] * COLS
        self.rr_act = [False] * COLS
        self.m = IINF
        self.p = -1
        self.p_sa_last = 0
        self.previous_interior = INF
        self.first = True
        self.out = []

    def witness(self, pos):
        return 0 if pos == 0 else self.n - pos

    def reset(self, m3):
        for cc in range(COLS):
            if self.rr_len[cc] > m3:
                if self.rr_act[cc]:
                    self.out.append((cc, self.rr_pos[cc]))
                self.rr_len[cc] = m3
                self.rr_pos[cc] = 0
                self.rr_act[cc] = False

    def advance(self, c, h, t, top, interior):
        lcp_b = top
        if self.first:
            self.p = c
            self.p_sa_last = t
            self.previous_interior = interior
            self.m = IINF
            self.first = False
            return
        m2 = IINF if self.previous_interior == INF else self.previous_interior
        self.previous_interior = interior
        mm = min(self.m, m2)
        if c != self.p:
            m3 = min(mm, lcp_b)
            self.reset(m3)
            if lcp_b > self.rr_len[self.p]:
                self.rr_len[self.p] = lcp_b
                self.rr_pos[self.p] = self.witness(self.p_sa_last)
                self.rr_act[self.p] = True
            if lcp_b > self.rr_len[c]:
                self.rr_len[c] = lcp_b
                self.rr_pos[c] = self.witness(h)
                self.rr_act[c] = True
            self.m = IINF
        else:
            self.m = min(mm, lcp_b)
        self.p = c
        self.p_sa_last = t

    def finish(self):
        self.reset(-1)


def rand_runs(rng, count, n, ncols, lnmax=4):
    runs = []
    prev = None
    for _ in range(count):
        c = rng.randrange(ncols)
        while c == prev:
            c = rng.randrange(ncols)
        prev = c
        ln = rng.randint(1, lnmax)
        runs.append((c, rng.randrange(1, n - 1), rng.randrange(1, n - 1),
                     rng.choice([0, 1, 2, 3, 5, 8, 20]),
                     rng.choice([INF, 0, 1, 2, 4, 10]) if ln > 1 else INF))
    return runs


def main():
    rng = random.Random(20261217)
    n = 10000
    trials = 2000
    diffs = 0
    total_sym = 0
    max_sym = 0
    max_col_diff = 0
    col_hist = collections.Counter()
    for _ in range(trials):
        runs = rand_runs(rng, rng.randint(1, 40), n, rng.choice([8, 64, 256]))
        prefix = rand_runs(rng, rng.randint(0, 30), n, 8)
        seed = Sweep(n)
        for r in prefix:
            seed.advance(*r)
        exact = Sweep(n)
        exact.rr_len, exact.rr_pos, exact.rr_act = (
            seed.rr_len[:], seed.rr_pos[:], seed.rr_act[:])
        exact.m, exact.p, exact.p_sa_last = seed.m, seed.p, seed.p_sa_last
        exact.previous_interior, exact.first = seed.previous_interior, seed.first
        for r in runs:
            exact.advance(*r)
        exact.finish()
        cold = Sweep(n)
        for r in runs:
            cold.advance(*r)
        cold.finish()
        e = set(p for _, p in exact.out)
        c = set(p for _, p in cold.out)
        sym = len(e ^ c)
        if sym:
            diffs += 1
        total_sym += sym
        max_sym = max(max_sym, sym)
        ec = collections.Counter(col for col, _ in exact.out)
        cc = collections.Counter(col for col, _ in cold.out)
        for col in set(ec) | set(cc):
            d = ec[col] - cc[col]
            col_hist[d] += 1
            max_col_diff = max(max_col_diff, abs(d))
    print(f"trials={trials} differing={diffs} mean_symdiff={total_sym / trials:.3f} "
          f"max_symdiff={max_sym} max_per_column_count_diff={max_col_diff} "
          f"per_column_count_diff_hist={dict(sorted(col_hist.items()))}")
    # Same m1-visible (code, length) stream, different LCP/positions.
    def emit(lcp_scale):
        s = Sweep(n)
        runs = [(1, 10 * lcp_scale, 11 * lcp_scale), (2, 20 * lcp_scale, 21 * lcp_scale),
                (3, 30 * lcp_scale, 31 * lcp_scale)]
        tops = (2, 9, 4)
        for (c, h, t), top in zip(runs, tops):
            s.advance(c, h, t, top, INF)
        s.finish()
        return set(p for _, p in s.out)
    a, b = emit(1), emit(2)
    print(f"same_m1_different_chi={int(a != b)} a={sorted(a)} b={sorted(b)}")
    assert max_col_diff <= 2, "carry dependence exceeded two positions per column"
    assert a != b, "m1-only runs must not determine chi"


if __name__ == "__main__":
    main()
