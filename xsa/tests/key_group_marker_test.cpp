// W115 bounded 1-bit-per-slot exact key-group marker unit test.
// Compile with:
//   g++ -O2 -std=c++20 -fopenmp -Ixsa/runtime xsa/tests/key_group_marker_test.cpp
#include "rolling/finite_emit64.hpp"

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <fstream>
#include <functional>
#include <iterator>
#include <string>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

using finiteemit::GroupMarker;
using finiteemit::MarkerBuffer;
using finiteemit::MarkerCredit;
using U = uint64_t;

static int failures = 0;
static void check(bool ok, const char* what) {
    if (!ok) { std::fprintf(stderr, "KEY_GROUP_MARKER_TEST_FAIL %s\n", what); ++failures; }
}

static std::string read_file(const std::string& p) {
    std::ifstream f(p, std::ios::binary);
    return std::string((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
}

static void expect_refusal(const char* label, const std::string& token, const std::function<void()>& fn) {
    const std::string log = std::string("/tmp/w115-marker-refuse-") + label + ".log";
    pid_t pid = ::fork();
    if (pid == 0) {
        int fd = ::open(log.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        if (fd >= 0) { ::dup2(fd, STDERR_FILENO); ::close(fd); }
        fn();
        std::_Exit(0);
    }
    int status = 0;
    ::waitpid(pid, &status, 0);
    const bool exited75 = WIFEXITED(status) && WEXITSTATUS(status) == 75;
    const std::string err = read_file(log);
    if (!exited75 || err.find(token) == std::string::npos) {
        std::fprintf(stderr, "KEY_GROUP_MARKER_TEST_FAIL refusal %s rc=%d token=%s stderr=%s\n",
                     label, WIFEXITED(status) ? WEXITSTATUS(status) : -1,
                     token.c_str(), err.c_str());
        ++failures;
    }
    ::unlink(log.c_str());
}

static bool bit_of(const uint8_t* p, U b) { return (p[b >> 3] >> (b & 7)) & 1u; }

static void test_caps() {
    check(finiteemit::GROUP_MARKER_BITS_PER_SLOT == 1, "bits per slot");
    check(finiteemit::GROUP_MARKER_MAX_SLOTS_PER_LANE == 22104849ULL, "per-lane slot cap");
    check(finiteemit::GROUP_MARKER_MAX_BYTES_PER_LANE == 2763107ULL, "per-lane byte cap");
    check(finiteemit::GROUP_MARKER_MAX_SLOTS_POOL == 5658841344ULL, "pool slot cap");
    check(finiteemit::GROUP_MARKER_MAX_BYTES_POOL == 707355168ULL, "pool byte cap");
    check(finiteemit::GROUP_MARKER_MAX_SLOTS_POOL == 256ULL * finiteemit::GROUP_MARKER_MAX_SLOTS_PER_LANE,
          "pool/lane cap ratio");
    check(finiteemit::group_marker_bytes_lane(22104849) == 2763107ULL, "lane byte rounding");
    check(finiteemit::group_marker_bytes_pool(5658841344ULL) == 707355168ULL, "pool byte rounding");
    // Per-lane allocation is clamped to the approved cap; offsets beyond it refuse.
    {
        MarkerBuffer mb;
        mb.allocate_lane(finiteemit::GROUP_MARKER_MAX_SLOTS_PER_LANE + 1000);
        check(mb.ready() && mb.cap_bits == finiteemit::GROUP_MARKER_MAX_SLOTS_PER_LANE,
              "lane allocation clamps to slot cap");
        check(mb.alloc_bytes == finiteemit::GROUP_MARKER_MAX_BYTES_PER_LANE, "lane bytes at cap");
        const GroupMarker gm = mb.view(0, 64);
        check(gm.enabled() && gm.bit_len == 64, "lane view inside cap");
    }
}

static void test_marker_bits_unaligned() {
    uint8_t raw[64];
    std::memset(raw, 0xFF, sizeof(raw));
    GroupMarker gm{raw, 3, 20, 512};
    gm.check();
    gm.clear();
    // Bits outside [3,23) stay untouched, inside are zero.
    for (U b = 0; b < 512; ++b) {
        if (b >= 3 && b < 23) check(!bit_of(raw, b), "clear clears inside");
        else check(bit_of(raw, b), "clear preserves outside");
    }
    gm.set_start(0);
    gm.set_start(5);
    gm.set_start(19);
    check(gm.group_start(0) && !gm.group_start(1) && gm.group_start(5) && !gm.group_start(18) &&
          gm.group_start(19), "set/get group start");
    check(gm.next_start(0) == 0 && gm.next_start(1) == 5 && gm.next_start(6) == 19 &&
          gm.next_start(20) == 20, "next_start within view");
    // Shared-byte jobs: two views in the same byte must preserve each other.
    std::memset(raw, 0xA5, sizeof(raw));
    GroupMarker ga{raw, 1, 6, 512};
    GroupMarker gb{raw, 7, 6, 512};
    ga.clear();
    gb.clear();
    ga.set_start(0);
    ga.set_start(4);
    gb.set_start(1);
    gb.set_start(5);
    check(ga.group_start(0) && !ga.group_start(1) && ga.group_start(4) && !ga.group_start(5),
          "shared byte job A pattern");
    check(gb.group_start(0) == false && gb.group_start(1) && !gb.group_start(4) &&
          gb.group_start(5), "shared byte job B pattern");
    for (U b = 0; b < 512; ++b)
        if (b < 1 || b >= 13) check(bit_of(raw, b) == (((0xA5u >> (b & 7)) & 1u) != 0),
                                    "outside shared views preserved");
    // Long view spanning several bytes.
    uint8_t big[64];
    std::memset(big, 0, sizeof(big));
    GroupMarker gbig{big, 0, 300, 512};
    gbig.check();
    gbig.clear();
    gbig.set_start(0);
    gbig.set_start(64);
    gbig.set_start(200);
    gbig.set_start(299);
    check(gbig.next_start(1) == 64 && gbig.next_start(65) == 200 &&
          gbig.next_start(201) == 299 && gbig.next_start(300) == 300,
          "next_start across bytes");
}

static void test_move_bits_down() {
    MarkerBuffer mb;
    mb.allocate_lane(4096);
    GroupMarker src = mb.view(37, 1000);
    src.clear();
    for (U i = 0; i < 1000; i += 7) src.set_start(i);
    src.set_start(999);
    std::vector<uint8_t> before(1000);
    for (U i = 0; i < 1000; ++i) before[size_t(i)] = src.group_start(i) ? 1 : 0;
    mb.move_bits_down(37, 1000);
    GroupMarker dst = mb.view(0, 1000);
    bool same = true;
    for (U i = 0; i < 1000; ++i)
        if ((dst.group_start(i) ? 1 : 0) != before[size_t(i)]) same = false;
    check(same, "move_bits_down preserves held range pattern");
    // Non-multiple-of-8 shift.
    GroupMarker s2 = mb.view(13, 777);
    s2.clear();
    for (U i = 0; i < 777; i += 5) s2.set_start(i);
    s2.set_start(776);
    std::vector<uint8_t> before2(777);
    for (U i = 0; i < 777; ++i) before2[size_t(i)] = s2.group_start(i) ? 1 : 0;
    mb.move_bits_down(13, 777);
    GroupMarker d2 = mb.view(0, 777);
    bool same2 = true;
    for (U i = 0; i < 777; ++i)
        if ((d2.group_start(i) ? 1 : 0) != before2[size_t(i)]) same2 = false;
    check(same2, "move_bits_down unaligned preserves pattern");
}

static void test_refusals() {
    expect_refusal("pool-slots", "KEY_GROUP_MARKER_REFUSED term=pool_slots",
                   [] { MarkerBuffer mb; mb.allocate_pool(finiteemit::GROUP_MARKER_MAX_SLOTS_POOL + 1); });
    expect_refusal("whole-pool", "KEY_GROUP_MARKER_REFUSED term=whole_pool_bytes", [] {
        MarkerCredit::live_bytes.store(finiteemit::GROUP_MARKER_MAX_BYTES_POOL - 10);
        MarkerBuffer mb;
        mb.allocate_lane(1000);
    });
    expect_refusal("view-extent", "key-group marker view extent", [] {
        MarkerBuffer mb;
        mb.allocate_lane(64);
        (void)mb.view(64, 1);
    });
    expect_refusal("marker-extent", "key-group marker start extent", [] {
        MarkerBuffer mb;
        mb.allocate_lane(64);
        mb.view(0, 64).set_start(64);
    });
}

int main(int argc, char** argv) {
    if (argc > 1) {
        const std::string mode = argv[1];
        if (mode == "refuse-pool-slots") {
            MarkerBuffer mb;
            mb.allocate_pool(finiteemit::GROUP_MARKER_MAX_SLOTS_POOL + 1);
            return 0;
        }
        if (mode == "refuse-whole-pool") {
            MarkerCredit::live_bytes.store(finiteemit::GROUP_MARKER_MAX_BYTES_POOL - 10);
            MarkerBuffer mb;
            mb.allocate_lane(1000);
            return 0;
        }
    }
    try {
        test_caps();
        test_marker_bits_unaligned();
        test_move_bits_down();
        test_refusals();
    } catch (const std::exception& e) {
        std::fprintf(stderr, "KEY_GROUP_MARKER_TEST_FAIL exception %s\n", e.what());
        return 1;
    }
    if (failures) {
        std::fprintf(stderr, "KEY_GROUP_MARKER_TEST_FAIL failures=%d\n", failures);
        return 1;
    }
    std::printf("KEY_GROUP_MARKER_TEST_PASS cases=4 refusals=4 failures=0 "
                "bits_per_slot=%llu cap_per_lane_bytes=%llu cap_pool_bytes=%llu\n",
                (unsigned long long)finiteemit::GROUP_MARKER_BITS_PER_SLOT,
                (unsigned long long)finiteemit::GROUP_MARKER_MAX_BYTES_PER_LANE,
                (unsigned long long)finiteemit::GROUP_MARKER_MAX_BYTES_POOL);
    return 0;
}
