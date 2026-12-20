// Temporary W80 profiling harness: build rawview::View::from_parse on compact
// columns and report its phase ledger. Not a product path.
#include "rolling/raw_rank_view64.hpp"
#include <cinttypes>
#include <cstdio>
#include <fcntl.h>
using namespace rawview;
static U number(const char* s) {
    U x = 0;
    while (*s >= '0' && *s <= '9') x = x * 10 + U(*s++ - '0');
    return x;
}
int main(int ac, char** av) try {
    need(ac == 6, "usage: view_census_bench RAW COLUMNS SCRATCH WORKERS GRANT");
    Input raw(av[1]);
    const U n = raw.size;
    std::string cols = av[2];
    const int team = int(number(av[4]));
    const U grant = number(av[5]);
    int parse_fd = ::open((cols + "/parse.u64").c_str(), O_RDONLY | O_CLOEXEC);
    int meta_fd = ::open((cols + "/typemeta").c_str(), O_RDONLY | O_CLOEXEC);
    int inv_fd = ::open((cols + "/inverse").c_str(), O_RDONLY | O_CLOEXEC);
    int vocab_fd = ::open((cols + "/vocab").c_str(), O_RDONLY | O_CLOEXEC);
    need(parse_fd >= 0 && meta_fd >= 0 && inv_fd >= 0 && vocab_fd >= 0, "open columns");
    uint8_t h[xsacol::HEADER];
    need(xsacol::pread_all(parse_fd, 0, h, xsacol::HEADER), "read parse header");
    U m = 0, k = 0; unsigned pw = 0;
    need(xsacol::parse_ids_header(h, m, k, pw), "parse header");
    Mem types;
    struct stat vs{};
    need(!fstat(vocab_fd, &vs) && S_ISREG(vs.st_mode), "vocab stat");
    types.open(U(vs.st_size), vocab_fd);
    Stop stop{nullptr, 0};
    View view(nullptr, n, m, team, stop, av[3]);
    double t0 = omp_get_wtime();
    view.from_parse(parse_fd, meta_fd, k, inv_fd, grant, types.bytes(), types.size);
    double t1 = omp_get_wtime();
    std::fprintf(stderr, "VIEW_BENCH n=%" PRIu64 " m=%" PRIu64 " k=%" PRIu64 " team=%d total_s=%.6f groups=%" PRIu64 " owned=%" PRIu64 "\n",
                 n, m, k, team, t1 - t0, view.stats.groups, view.stats.owned);
    return 0;
} catch (const std::exception& e) {
    std::fprintf(stderr, "view_census_bench exception: %s\n", e.what());
    return 1;
}
