// Fast pure test for the W7 one-expansion gate contract:
//   * descriptor-grid global ownership and m11 seed indices (W7 Phase A);
//   * bounded summary capsule round-trip and refusal shapes (Phase B);
//   * append-only deferred witness path (no O_TRUNC);
//   * terminal finish clamp code-zero semantics.
//
// Build:
//   g++ -O2 -std=c++20 -Ixsa/runtime/bit6 xsa/tests/one_expansion_test.cpp -o /tmp/one_expansion_test
#include "../runtime/bit6/chi_transducer.hpp"
#include "../runtime/bit6/descriptor_grid.hpp"
#include "../runtime/bit6/one_expansion_capsule.hpp"

#include <cinttypes>
#include <cstdio>
#include <functional>
#include <cstring>
#include <fcntl.h>
#include <stdexcept>
#include <string>
#include <unistd.h>
#include <vector>

using U = uint64_t;

static void check(bool ok, const char* what) {
    if (!ok) throw std::runtime_error(std::string("one-expansion test: ") + what);
}
static void expect_throw(const char* what, const std::function<void()>& fn) {
    bool threw = false;
    try { fn(); } catch (const std::exception&) { threw = true; }
    check(threw, what);
}

static void test_grid_ownership() {
    using namespace descriptor_grid;
    // Three ranges; the first run spans all three, the last continues out of
    // range 1 into range 2.  This exercises ownership C_g = R_g - e_g and the
    // global closed-run bases.
    std::vector<Grid> gs;
    gs.push_back(single_run(5, 3));                         // range 0: one run, continues
    gs.push_back(compose(single_run(5, 2), single_run(6, 1))); // range 1: 2 runs, last continues
    gs.push_back(compose(single_run(6, 4), single_run(7, 2))); // range 2: closes 2
    const auto closed = closed_runs(gs);
    const auto bases = closed_bases(gs);
    check(closed.size() == 3 && closed[0] == 0 && closed[1] == 1 && closed[2] == 2,
          "closed-run ownership");
    check(bases[0] == 0 && bases[1] == 0 && bases[2] == 1, "closed bases");
    check(gs[0].n == 3 && gs[1].n == 3 && gs[2].n == 6, "row mass composition");
    check(gs[0].r == 1 && gs[1].r == 2 && gs[2].r == 2, "local run counts");
    U total = 0;
    for (U c : closed) total += c;
    check(total == 3, "global closed run total");
    for (unsigned exp = 4; exp <= 10; ++exp) {
        const U stride = U(1) << exp;
        U owned = 0;
        for (U k = 0; k < total; k += stride) {
            bool found = false;
            for (size_t g = 0; g < gs.size(); ++g)
                if (k >= bases[g] && k < bases[g] + closed[g]) found = true;
            check(found, "m11 sample ownership");
            ++owned;
        }
        check(owned == sample_count(total, exp), "m11 sample count");
        check(sample_indices(total, exp).size() == sample_count(total, exp),
              "m11 sample index list");
    }
}

static void test_local_sample_phase() {
    using namespace descriptor_grid;
    // A run crossing three range seams plus one continuing out of range 2:
    // global sample indices must equal each range's locally closed run indices
    // tested with that range's global base phase.
    std::vector<Grid> gs;
    gs.push_back(single_run(5, 2));
    gs.push_back(compose(single_run(5, 3), single_run(6, 1)));
    gs.push_back(compose(single_run(6, 2), single_run(7, 3)));
    gs.push_back(single_run(7, 1));
    const auto closed = closed_runs(gs);
    const auto bases = closed_bases(gs);
    U total = 0;
    for (U c : closed) total += c;
    check(total == 3, "phase fixture closed total");
    check(gs[1].F == 3 && gs[1].L == 1 && gs[2].F == 2 && gs[2].L == 3,
          "open-run first/last length composition");
    for (unsigned exp = 4; exp <= 10; ++exp) {
        const U stride = U(1) << exp;
        std::vector<U> local;
        for (size_t g = 0; g < gs.size(); ++g)
            for (U j = 0; j < closed[g]; ++j)
                if ((bases[g] + j) % stride == 0) local.push_back(bases[g] + j);
        check(local == sample_indices(total, exp), "local phase sample indices");
    }
}

static void test_capsule() {
    chi_transducer::Summary sum;
    sum.n = 1234567;
    sum.cyclic = 1;
    sum.empty = 0;
    sum.mid_empty = 0;
    sum.first_event = {7, 11, 13, 17, 19};
    sum.fate[3] = uint8_t(chi_transducer::Fate::Emitted);
    sum.b_first[3] = 99;
    sum.w_first[3] = 0x123456789ULL;
    chi_transducer::State ref;
    ref.rr_len[1] = 42;
    ref.rr_pos[1] = 7;
    ref.rr_act[1] = 1;
    ref.m = 11;
    ref.p = 3;
    ref.p_sa_last = 999;
    ref.previous_interior = 5;
    ref.first = 0;
    const auto bytes = one_expansion::serialize_capsule(
        4, 100, 200, 1000, 55, 44, 46, sum, ref);
    auto cap = one_expansion::parse_capsule(bytes);
    check(cap.header.range_id == 4 && cap.header.range_from == 100 &&
          cap.header.range_to == 200 && cap.header.corpus_n == 1000,
          "capsule identity");
    check(cap.header.events == 55 && cap.header.ordinary == 44 && cap.header.ref_chi == 46,
          "capsule counts");
    check(cap.summary.n == sum.n && cap.summary.b_first[3] == 99 &&
          cap.summary.w_first[3] == sum.w_first[3], "capsule summary payload");
    check(chi_transducer::same_state(cap.ref_state, ref), "capsule state payload");
    one_expansion::check_capsule_identity(cap, 4, 100, 200, 1000);
    expect_throw("capsule range identity mismatch", [&] {
        one_expansion::check_capsule_identity(cap, 5, 100, 200, 1000);
    });
    expect_throw("capsule corpus identity mismatch", [&] {
        one_expansion::check_capsule_identity(cap, 4, 100, 200, 1001);
    });
    {
        auto bad = bytes; bad[0] ^= 1;
        expect_throw("capsule magic refusal", [&] { one_expansion::parse_capsule(bad); });
    }
    {
        auto bad = bytes; std::memset(bad.data() + 8, 0, 8);
        expect_throw("capsule version refusal", [&] { one_expansion::parse_capsule(bad); });
    }
    {
        auto bad = bytes; bad.pop_back();
        expect_throw("capsule truncation refusal", [&] { one_expansion::parse_capsule(bad); });
    }
    {
        auto bad = bytes; bad.push_back(0);
        expect_throw("capsule trailing refusal", [&] { one_expansion::parse_capsule(bad); });
    }
    {
        auto bad = bytes; bad[sizeof(one_expansion::CapsuleHeader) + 3] ^= 1;
        expect_throw("capsule checksum refusal", [&] { one_expansion::parse_capsule(bad); });
    }
}

static void test_append_only() {
    char path[] = "/tmp/xsa-oe-append-XXXXXX";
    int fd = ::mkstemp(path);
    check(fd >= 0, "mkstemp");
    const std::vector<U> initial{11, 22, 33};
    check(::write(fd, initial.data(), initial.size() * sizeof(U)) ==
              ssize_t(initial.size() * sizeof(U)), "initial fragment write");
    check(::close(fd) == 0, "close initial fragment");
    const std::vector<U> extra{44, 55};
    check(one_expansion::append_u64s(path, extra) == extra.size() * sizeof(U),
          "append return size");
    std::vector<U> got(5);
    fd = ::open(path, O_RDONLY);
    check(fd >= 0, "open appended fragment");
    check(::read(fd, got.data(), got.size() * sizeof(U)) ==
              ssize_t(got.size() * sizeof(U)), "read appended fragment");
    check(::close(fd) == 0, "close appended fragment");
    const std::vector<U> want{11, 22, 33, 44, 55};
    check(got == want, "append preserved existing bytes and order");
    check(one_expansion::append_u64s(path, {}) == 0, "empty append");
    check(::unlink(path) == 0, "unlink temp fragment");
    expect_throw("append missing file refusal", [&] {
        one_expansion::append_u64s("/tmp/xsa-oe-definitely-missing", extra);
    });
}

static void test_finish_clamp_code_zero() {
    chi_transducer::State s;
    s.rr_len[0] = 5; s.rr_pos[0] = 42; s.rr_act[0] = 1;
    s.rr_len[1] = 3; s.rr_pos[1] = 7; s.rr_act[1] = 1;
    s.rr_len[2] = -1; s.rr_pos[2] = 9; s.rr_act[2] = 0;
    auto out = chi_transducer::finish_clamp(s, 100, true);
    check(out.size() == 1 && out[0] == 7, "finish clamp emits active non-zero column");
    check(s.rr_len[0] == -1 && s.rr_pos[0] == 42 && s.rr_act[0] == 1,
          "code zero retains payload after clamp");
    check(s.rr_len[1] == -1 && s.rr_pos[1] == 0 && s.rr_act[1] == 0,
          "non-zero column cleared");
}

int main() {
    try {
        test_grid_ownership();
        test_local_sample_phase();
        test_capsule();
        test_append_only();
        test_finish_clamp_code_zero();
        std::printf("ONE_EXPANSION_TEST_PASS cases=5 failures=0\n");
        return 0;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "ONE_EXPANSION_TEST_FAIL: %s\n", e.what());
        return 1;
    }
}
