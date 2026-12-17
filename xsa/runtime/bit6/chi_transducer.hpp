// PROTOTYPE / ORACLE ONLY.  Not included by the default production build and
// not wired into the range-fragment writer.
//
// Astra first-touch bounded multiset transducer for SweepImpl
// (xsa/runtime/bit6/xsa_finish.cpp).  Given a block of run events it produces a
// bounded per-range summary and, once the incoming sweep carry is known, the
// exact witness multiset correction and exact outgoing carry state, without
// replaying the event block.
//
// The mathematical argument is astra-stocktake/02_chi_multiset_transducer_theory.md.
// This header models the production SweepImpl semantics exactly for realistic
// LCPs (top values cast to non-negative int64; interior either INF64 or such a
// value), including the heap path's code-zero rule: column 0's threshold is
// clamped by a reset but its retained rr_pos/rr_act are not cleared and it
// never emits.
#pragma once
#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <vector>

namespace chi_transducer {

static constexpr int COLS = 256;
static constexpr int64_t IINF = INT64_MAX;
static constexpr uint64_t INF64 = UINT64_MAX;

struct Event {
    uint8_t code = 0;
    uint64_t h = 0, t = 0;
    uint64_t top = 0, interior = INF64;
};

// The cross-run state of SweepImpl.  rr_pos stores the already-mapped witness
// value, exactly as SweepImpl::advance does.
struct State {
    std::array<int64_t, COLS> rr_len{};
    std::array<uint64_t, COLS> rr_pos{};
    std::array<uint8_t, COLS> rr_act{};
    int64_t m = IINF;
    int32_t p = -1;
    uint64_t p_sa_last = 0;
    uint64_t previous_interior = INF64;
    uint8_t first = 1;
    State() { rr_len.fill(-1); rr_pos.fill(0); rr_act.fill(0); }
};

inline bool same_state(const State& a, const State& b) {
    return a.rr_len == b.rr_len && a.rr_pos == b.rr_pos && a.rr_act == b.rr_act &&
           a.m == b.m && a.p == b.p && a.p_sa_last == b.p_sa_last &&
           a.previous_interior == b.previous_interior && a.first == b.first;
}

enum class Fate : uint8_t { None = 0, Emitted = 1, Overwritten = 2, Live = 3 };

// Summary of a block of events.  The first event is the seam: it is applied
// explicitly against the incoming carry because its character-change decision,
// reset level and previous-code raise depend on incoming p/m/previous_interior/
// p_sa_last.  The remaining events are represented by the first-touch record
// per column plus the whole-block clamp and scalar transition.
struct Summary {
    uint64_t n = 0;
    uint8_t cyclic = 1;
    uint8_t empty = 1;          // no events at all: identity
    uint8_t mid_empty = 1;      // only the seam event
    uint8_t has_char_change = 0;
    int64_t first_reset_const = IINF;  // first reset level = min(m, this)
    int64_t tail_min_clamp = IINF;     // min reset level after the first
    int64_t m_out_fixed = IINF;        // fixed outgoing m when has_char_change
    int64_t m_accum_const = IINF;      // no-char-change outgoing = min(m, this)
    Event first_event{};
    uint8_t last_code = 0;
    uint64_t last_t = 0, last_interior = INF64;

    std::array<int64_t, COLS> p_tail{};   // min reset level from L2..first touch
    std::array<int64_t, COLS> b_first{};  // B_c
    std::array<uint64_t, COLS> w_first{}; // cold first candidate witness value
    std::array<uint8_t, COLS> fate{};     // Fate
    std::array<int64_t, COLS> term_len{};
    std::array<uint64_t, COLS> term_pos{};
    std::array<uint8_t, COLS> term_act{};

    size_t words() const { return (sizeof(Summary) + 7) / 8; }
};

struct Result {
    std::vector<uint64_t> deferred;  // exact multiset correction (selected payloads)
    State out;
    uint64_t incoming_emissions = 0;
    uint64_t candidate_emissions = 0;
    uint64_t deferred_columns = 0;
};

class Transducer {
public:
    explicit Transducer(uint64_t n, bool cyclic = true) : n_(n), cyclic_(cyclic) {}

    uint64_t witness(uint64_t pos) const {
        if (cyclic_) return pos == 0 ? 0 : n_ - pos;
        return n_ - pos;
    }

    class Builder {
    public:
        Builder(uint64_t n, bool cyclic) : n_(n), cyclic_(cyclic) {
            reset_arrays();
            heap_init();
        }

        template<class Emit>
        void push(const Event& e, Emit&& emit) {
            if (!have_first_) {
                have_first_ = true;
                first_ = e;
                p_prev_ = e.code;
                prev_t_ = e.t;
                prev_interior_ = e.interior;
                m_sim_ = IINF;
                last_code_ = e.code;
                last_t_ = e.t;
                last_interior_ = e.interior;
                return;
            }
            ++mid_count_;
            const int64_t lcp_b = int64_t(e.top);
            const int64_t m2 = prev_interior_ == INF64 ? IINF : int64_t(prev_interior_);
            const int64_t mm = std::min(m_sim_, m2);
            if (e.code != p_prev_) {
                const int64_t m3 = std::min(mm, lcp_b);
                if (!has_char_change_) {
                    has_char_change_ = 1;
                    first_reset_const_ = m3;
                    reset_index_ = 1;
                    tail_min_ = IINF;
                } else {
                    ++reset_index_;
                    tail_min_ = std::min(tail_min_, m3);
                }
                cold_reset(m3, emit);
                raise(p_prev_, lcp_b, witness_pos(prev_t_));
                raise(e.code, lcp_b, witness_pos(e.h));
                m_sim_ = IINF;
            } else {
                m_sim_ = std::min(mm, lcp_b);
            }
            p_prev_ = e.code;
            prev_t_ = e.t;
            prev_interior_ = e.interior;
            last_code_ = e.code;
            last_t_ = e.t;
            last_interior_ = e.interior;
        }

        Summary finish() {
            Summary s;
            s.n = n_;
            s.cyclic = cyclic_ ? 1 : 0;
            s.empty = have_first_ ? 0 : 1;
            s.mid_empty = mid_count_ == 0 ? 1 : 0;
            s.has_char_change = has_char_change_;
            s.first_reset_const = first_reset_const_;
            s.tail_min_clamp = tail_min_;
            if (has_char_change_) s.m_out_fixed = m_sim_;
            else s.m_accum_const = m_sim_;
            s.first_event = first_;
            s.last_code = last_code_;
            s.last_t = last_t_;
            s.last_interior = last_interior_;
            for (int c = 0; c < COLS; ++c) {
                Fate f = Fate(fate_[c]);
                if (phase_[c] == 1) f = Fate::Live;
                s.fate[c] = uint8_t(f);
                s.p_tail[c] = p_tail_[c];
                s.b_first[c] = b_first_[c];
                s.w_first[c] = w_first_[c];
                s.term_len[c] = cold_len_[c];
                s.term_pos[c] = cold_pos_[c];
                s.term_act[c] = cold_act_[c];
            }
            return s;
        }

    private:
        uint64_t n_ = 0;
        bool cyclic_ = true;
        bool have_first_ = false;
        Event first_{};
        uint64_t mid_count_ = 0;
        uint8_t has_char_change_ = 0;
        int64_t m_sim_ = IINF;
        int32_t p_prev_ = 0;
        uint64_t prev_t_ = 0;
        uint64_t prev_interior_ = INF64;
        uint8_t last_code_ = 0;
        uint64_t last_t_ = 0, last_interior_ = INF64;
        int64_t first_reset_const_ = IINF;
        int64_t tail_min_ = IINF;
        uint64_t reset_index_ = 0;

        std::array<int64_t, COLS> cold_len_{};
        std::array<uint64_t, COLS> cold_pos_{};
        std::array<uint8_t, COLS> cold_act_{};
        std::array<uint8_t, COLS> phase_{};   // 0 untouched, 1 candidate-live, 2 synced
        std::array<uint8_t, COLS> fate_{};
        std::array<int64_t, COLS> p_tail_{};
        std::array<int64_t, COLS> b_first_{};
        std::array<uint64_t, COLS> w_first_{};

        int32_t heap_[COLS]{};
        int32_t heap_pos_[COLS]{};

        void reset_arrays() {
            cold_len_.fill(-1);
            cold_pos_.fill(0);
            cold_act_.fill(0);
            phase_.fill(0);
            fate_.fill(0);
            p_tail_.fill(IINF);
            b_first_.fill(0);
            w_first_.fill(0);
        }
        uint64_t witness_pos(uint64_t pos) const {
            if (cyclic_) return pos == 0 ? 0 : n_ - pos;
            return n_ - pos;
        }
        void heap_swap(int32_t a, int32_t b) {
            std::swap(heap_[a], heap_[b]);
            heap_pos_[heap_[a]] = a;
            heap_pos_[heap_[b]] = b;
        }
        void heap_down(int32_t i) {
            for (;;) {
                const int32_t l = 2 * i + 1, r = l + 1;
                int32_t best = i;
                if (l < COLS && cold_len_[heap_[l]] > cold_len_[heap_[best]]) best = l;
                if (r < COLS && cold_len_[heap_[r]] > cold_len_[heap_[best]]) best = r;
                if (best == i) break;
                heap_swap(i, best);
                i = best;
            }
        }
        void heap_up(int32_t i) {
            while (i > 0) {
                const int32_t par = (i - 1) / 2;
                if (cold_len_[heap_[i]] > cold_len_[heap_[par]]) {
                    heap_swap(i, par);
                    i = par;
                } else break;
            }
        }
        void heap_init() {
            for (int c = 0; c < COLS; ++c) {
                heap_[c] = c;
                heap_pos_[c] = c;
            }
            for (int i = COLS / 2; i >= 0; --i) heap_down(i);
        }
        void heap_raise(int cc, int64_t v) {
            cold_len_[cc] = v;
            heap_up(heap_pos_[cc]);
        }
        template<class Emit>
        void cold_reset(int64_t m3, Emit&& emit) {
            while (cold_len_[heap_[0]] > m3) {
                const int cc = heap_[0];
                cold_len_[cc] = m3;
                if (cc == 0) {
                    // Production heap path clamps rr_len[0] but skips emit and
                    // pos/act clearing; the phase is unchanged.
                } else if (phase_[cc] == 1) {
                    // The first candidate's fate is EMITTED.  It is deferred,
                    // not streamed in the ordinary cold output.
                    fate_[cc] = uint8_t(Fate::Emitted);
                    phase_[cc] = 2;
                    cold_pos_[cc] = 0;
                    cold_act_[cc] = 0;
                } else {
                    if (cold_act_[cc]) emit(cold_pos_[cc]);
                    cold_pos_[cc] = 0;
                    cold_act_[cc] = 0;
                }
                heap_down(0);
            }
        }
        void raise(int cc, int64_t b, uint64_t w) {
            if (b > cold_len_[cc]) {
                if (phase_[cc] == 0) {
                    phase_[cc] = 1;
                    p_tail_[cc] = (reset_index_ == 1) ? IINF : tail_min_;
                    b_first_[cc] = b;
                    w_first_[cc] = w;
                } else if (phase_[cc] == 1) {
                    fate_[cc] = uint8_t(Fate::Overwritten);
                    phase_[cc] = 2;
                }
                heap_raise(cc, b);
                cold_pos_[cc] = w;
                cold_act_[cc] = 1;
            }
        }
    };

    template<class Emit>
    Summary build_stream(const Event* events, size_t count, Emit&& emit) const {
        Builder b(n_, cyclic_);
        for (size_t i = 0; i < count; ++i) b.push(events[i], emit);
        return b.finish();
    }

    Summary build(const std::vector<Event>& events, std::vector<uint64_t>* ordinary = nullptr) const {
        Builder b(n_, cyclic_);
        if (ordinary) {
            auto emit = [&](uint64_t w) { ordinary->push_back(w); };
            for (const auto& e : events) b.push(e, emit);
        } else {
            auto emit = [](uint64_t) {};
            for (const auto& e : events) b.push(e, emit);
        }
        return b.finish();
    }

    Result resolve(const Summary& s, const State& in) const {
        Result r;
        r.out = in;
        if (s.empty) return r;

        std::array<int64_t, COLS> clen = in.rr_len;
        std::array<uint64_t, COLS> cpos = in.rr_pos;
        std::array<uint8_t, COLS> cact = in.rr_act;

        int64_t m_after = IINF;
        const Event& e0 = s.first_event;
        if (in.first) {
            m_after = IINF;
            // e0 is swallowed by SweepImpl::advance.
        } else {
            const int64_t m2 = in.previous_interior == INF64 ? IINF : int64_t(in.previous_interior);
            const int64_t mm = std::min(in.m, m2);
            const int64_t lcp_b = int64_t(e0.top);
            if (e0.code != in.p) {
                const int64_t m3 = std::min(mm, lcp_b);
                for (int cc = 0; cc < COLS; ++cc) {
                    if (clen[cc] > m3) {
                        if (cc != 0) {
                            if (cact[cc]) {
                                r.deferred.push_back(cpos[cc]);
                                ++r.incoming_emissions;
                            }
                            cpos[cc] = 0;
                            cact[cc] = 0;
                        }
                        clen[cc] = m3;
                    }
                }
                if (lcp_b > clen[in.p]) {
                    clen[in.p] = lcp_b;
                    cpos[in.p] = witness(in.p_sa_last);
                    cact[in.p] = 1;
                }
                if (lcp_b > clen[e0.code]) {
                    clen[e0.code] = lcp_b;
                    cpos[e0.code] = witness(e0.h);
                    cact[e0.code] = 1;
                }
                m_after = IINF;
            } else {
                m_after = std::min(mm, lcp_b);
            }
        }

        if (!s.mid_empty) {
            if (s.has_char_change) {
                const int64_t a0 = std::min(m_after, s.first_reset_const);
                for (int cc = 0; cc < COLS; ++cc) {
                    const bool code0 = (cc == 0);
                    if (s.fate[cc] != uint8_t(Fate::None)) {
                        const size_t deferred_before = r.deferred.size();
                        const int64_t P = std::min(a0, s.p_tail[cc]);
                        const int64_t B = s.b_first[cc];
                        const uint64_t W = s.w_first[cc];
                        const int64_t x = clen[cc];
                        uint64_t pos = cpos[cc];
                        bool act = cact[cc] != 0;
                        const bool fired = !code0 && x > P;
                        if (fired) {
                            if (act) {
                                r.deferred.push_back(pos);
                                ++r.incoming_emissions;
                            }
                            pos = 0;
                            act = false;
                        }
                        const int64_t pre = std::min(x, P);
                        uint64_t sel_pos = pos;
                        bool sel_act = act;
                        if (pre < B) {
                            sel_pos = W;
                            sel_act = true;
                        } else {
                            // pre == B; payload survives unless a normal reset cleared it
                            sel_pos = pos;
                            sel_act = act;
                        }
                        const Fate f = Fate(s.fate[cc]);
                        if (f == Fate::Emitted) {
                            if (!code0 && sel_act) {
                                r.deferred.push_back(sel_pos);
                                ++r.candidate_emissions;
                            }
                            clen[cc] = s.term_len[cc];
                            cpos[cc] = s.term_pos[cc];
                            cact[cc] = s.term_act[cc];
                        } else if (f == Fate::Overwritten) {
                            clen[cc] = s.term_len[cc];
                            cpos[cc] = s.term_pos[cc];
                            cact[cc] = s.term_act[cc];
                        } else if (f == Fate::Live) {
                            clen[cc] = s.term_len[cc];
                            cpos[cc] = sel_pos;
                            cact[cc] = sel_act ? 1 : 0;
                        }
                        if (r.deferred.size() > deferred_before) ++r.deferred_columns;
                    } else {
                        const size_t deferred_before = r.deferred.size();
                        const int64_t mc = std::min(a0, s.tail_min_clamp);
                        const int64_t x = clen[cc];
                        if (x > mc) {
                            if (cc != 0) {
                                if (cact[cc]) {
                                    r.deferred.push_back(cpos[cc]);
                                    ++r.incoming_emissions;
                                }
                                cpos[cc] = 0;
                                cact[cc] = 0;
                            }
                            clen[cc] = mc;
                        }
                        if (r.deferred.size() > deferred_before) ++r.deferred_columns;
                    }
                }
                m_after = s.m_out_fixed;
            } else {
                m_after = std::min(m_after, s.m_accum_const);
            }
        }

        r.out.rr_len = clen;
        r.out.rr_pos = cpos;
        r.out.rr_act = cact;
        r.out.p = s.last_code;
        r.out.p_sa_last = s.last_t;
        r.out.previous_interior = s.last_interior;
        r.out.m = m_after;
        r.out.first = 0;
        return r;
    }

private:
    uint64_t n_ = 0;
    bool cyclic_ = true;
};

// Convenience: apply SweepImpl's finish() clamp (-1) to a state, returning the
// emitted witnesses (production heap semantics), for whole-corpus comparison.
inline std::vector<uint64_t> finish_clamp(State& s, uint64_t n, bool cyclic = true) {
    std::vector<uint64_t> out;
    for (int cc = 1; cc < COLS; ++cc) {
        if (s.rr_len[cc] > -1) {
            if (s.rr_act[cc]) out.push_back(s.rr_pos[cc]);
            s.rr_pos[cc] = 0;
            s.rr_act[cc] = 0;
            s.rr_len[cc] = -1;
        }
    }
    if (s.rr_len[0] > -1) s.rr_len[0] = -1;  // code zero: no emit, no clear
    (void)n;
    (void)cyclic;
    return out;
}

}  // namespace chi_transducer
