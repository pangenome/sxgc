// W80 temporary root-scatter microbench: replays pfp_parse's root phase from a
// dumped roots/ord cursor table and the retained occ.ends file. Not a product path.
#include "pfp/io.hpp"
#include "pfp/naming_radix.hpp"
#include "pfp/pages.hpp"
#include "rolling/pfp_trigger.hpp"
#include <omp.h>
#include <sys/mman.h>
#include <array>
#include <cstdio>
#include <cstring>
#include <vector>
using namespace pfp;
constexpr U W = xsa_pfp::width, KEY_BLOCK = 1024;
template<class F> void visit_ends(const File& ends, U lo, U hi, F visit) {
    U pos = 0;
    if (lo) ends.read(8 * (lo - 1), &pos, 8);
    std::array<U, KEY_BLOCK> stop;
    for (U i = lo; i < hi; i += KEY_BLOCK) {
        U take = std::min(KEY_BLOCK, hi - i);
        ends.read(8 * i, stop.data(), 8 * take);
        visit(i, take, pos, stop.data());
        pos = stop[take - 1];
    }
}
static Occ prefix_occurrence(const uint8_t* text, U n, U pos, U end, U ordinal) {
    U length = end - pos + (end == n ? 0 : W), a = 0, b = 0;
    std::memcpy(&a, text + pos, std::min<U>(8, length)); a = __builtin_bswap64(a);
    if (length > 8) { std::memcpy(&b, text + pos + 8, std::min<U>(8, length - 8)); b = __builtin_bswap64(b); }
    return {pos, end - pos, ordinal, a, b};
}
int main(int ac, char** av) try {
    check(ac == 7, "usage: root_bench ROOTDUMP ENDS RAW DIR CAP POPULATE");
    const char* dump = av[1];
    const char* endsp = av[2];
    const char* rawp = av[3];
    const char* dir = av[4];
    const U cap = number(av[5]);
    const bool populate = number(av[6]) != 0;
    FILE* df = std::fopen(dump, "rb");
    check(df != nullptr, "open root dump");
    U meta[3];
    check(std::fread(meta, sizeof(U), 3, df) == 3, "read meta");
    const U n = meta[0], m = meta[1], workers = meta[2];
    std::vector<DigitCounts> roots(static_cast<size_t>(workers));
    std::vector<U> ord(static_cast<size_t>(workers + 1));
    check(std::fread(roots.data(), sizeof(DigitCounts), size_t(workers), df) == size_t(workers), "read roots");
    check(std::fread(ord.data(), sizeof(U), size_t(workers + 1), df) == size_t(workers + 1), "read ord");
    std::fclose(df);
    File raw(rawp);
    check(raw.size() == n, "raw size");
    void* rawmap = ::mmap(nullptr, n, PROT_READ, MAP_PRIVATE, raw.fd, 0);
    check(rawmap != MAP_FAILED, "map raw");
    const uint8_t* text = static_cast<const uint8_t*>(rawmap);
    File ends(endsp);
    double setup0 = omp_get_wtime();
    U records_bytes = m * sizeof(Occ);
    std::string name = std::string(dir) + "/naming.bench";
    File f(name.c_str(), true);
    check(!::unlink(name.c_str()), "unlink records");
    check(!::posix_fallocate(f.fd, 0, off_t(records_bytes)), "reserve records");
    void* map = ::mmap(nullptr, records_bytes, PROT_READ | PROT_WRITE, MAP_SHARED, f.fd, 0);
    check(map != MAP_FAILED, "map records");
    auto* records = static_cast<Occ*>(map);
    double setup_s = omp_get_wtime() - setup0;
    double pop_s = 0;
    if (populate) {
        double p0 = omp_get_wtime();
        int e = ::madvise(map, records_bytes, MADV_POPULATE_WRITE);
        pop_s = omp_get_wtime() - p0;
        if (e) std::fprintf(stderr, "root_bench populate failed: %s\n", std::strerror(errno));
    }
    double write_sum = 0, lane_sum = 0;
    double t0 = omp_get_wtime();
    #pragma omp parallel for schedule(static) num_threads(int(std::min<U>(workers, cap))) reduction(+:write_sum,lane_sum)
    for (U lane = 0; lane < workers; ++lane) {
        auto& cursor = roots[lane];
        double l0 = omp_get_wtime(), wsum = 0;
        visit_ends(ends, ord[lane], ord[lane + 1], [&](U start, U count, U pos, const U* stop) {
            double w0 = omp_get_wtime();
            for (U j = 0; j < count; ++j) {
                Occ x = prefix_occurrence(text, n, pos, stop[j], start + j);
                pos = stop[j];
                records[cursor[x.k1 >> 56]++] = x;
            }
            wsum += omp_get_wtime() - w0;
        });
        write_sum += wsum; lane_sum += omp_get_wtime() - l0;
    }
    double loop_s = omp_get_wtime() - t0;
    std::printf("ROOT_BENCH n=%llu m=%llu workers=%llu cap=%llu populate=%d setup_s=%.6f pop_s=%.6f loop_s=%.6f write_sum_s=%.6f lane_sum_s=%.6f\n",
                (unsigned long long)n, (unsigned long long)m, (unsigned long long)workers,
                (unsigned long long)cap, int(populate), setup_s, pop_s, loop_s, write_sum, lane_sum);
    return 0;
} catch (const std::exception& e) {
    std::fprintf(stderr, "root_bench exception: %s\n", e.what());
    return 1;
}
