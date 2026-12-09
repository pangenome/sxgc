// Build in a separate scratch directory; run with ../run.sh just like the incumbent.
#include "../extent.hpp"
#include "../limits.hpp"
#ifdef COUNT_IPS4O
#include "counts.hpp"
#include "../profile.hpp"
#endif
#include <ips4o.hpp>

int main(int argc, char** argv) {
    check_study_affinity();
    check(argc == 8, "arm MODE DATA_DIR WORK_A UNUSED WORKERS UNUSED DEVICE");
    Mode mode = argv[1];
    bool ram = mode == "ram-ips4o";
    check(ram || mode == "ips4o", "unknown IPS4o mode");
    U workers = number(argv[5]);
    check(workers == 1 || workers == 8 || workers == 16 || workers == 32, "invalid team");
    DigitCounts roots;
    File(fs::path(argv[2])/"roots").read(0, &roots, sizeof roots);
    U n = roots.back();
    static_assert(sizeof(Occ) == 40);
    Region a(argv[3], n*sizeof(Occ), false, ram);
    if (ram) check(!madvise(a.a, a.bytes, MADV_POPULATE_WRITE), "prefault");
    std::vector<unsigned char> resident(ceildiv(a.bytes, sysconf(_SC_PAGESIZE)));
    check(!mincore(a.a, a.bytes, resident.data()), "mincore");
    printf("resident_pages=%zu total_pages=%zu\n", std::count_if(resident.begin(), resident.end(),
        [](auto v){return v&1;}), resident.size());
    auto less = [](const Occ& x, const Occ& y){
#ifdef COUNT_IPS4O
        ++ips_counts().compares;
        ips_counts().ties += Prefix::equal(x,y);
#endif
        return Prefix::before(x,y);
    };
    printf("begin_epoch=%ld records=%lu workers=%lu block_records=%td\n", time(nullptr), n, workers,
        ips4o::ExtendedConfig<Occ*,decltype(less)>::kBlockSize);
    fflush(stdout);
    Snap start(argv[7]);
    if (workers == 1) ips4o::sort(a.a, a.a+n, less);
    else ips4o::parallel::sort(a.a, a.a+n, less, int(workers));
    double kernel = omp_get_wtime()-start.t;
    if (!ram) check(!fdatasync(a.fd), "sync A");
    Snap stop(argv[7]); result(mode,start,stop,kernel);
    printf("end_epoch=%ld\n", time(nullptr)); fflush(stdout);
#ifdef COUNT_IPS4O
    print_ips_counts();
#endif
    digest(a.a,n,true);
#ifdef COUNT_IPS4O
    // Same radix tree replay as the previous study; both trees now on this population.
    profile(a.a,roots,std::min<U>(workers,8));
#endif
    U grouped = 0, groups = 0;
    for (U i=0, j; i<n; i=j) {
        j=i+1; while (j<n && Prefix::equal(a.a[i],a.a[j])) ++j;
        if (j-i>1) {grouped+=j-i; ++groups;}
    }
    printf("equal16_records=%lu equal16_groups=%lu\n",grouped,groups);
}
