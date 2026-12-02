// Standalone qualification of the private posting backing and planner overflow.
#include "finite_emit_refine.hpp"

int main() {
    using namespace finiteemit;
    uint8_t text=0;
    rawview::Stop stop{nullptr,0};
    rawview::View view(&text,1,1,1,stop);
    Route route(view,&text,1,1,1,stop);
    char name[]="/tmp/pfp-posting-test-XXXXXX";
    int disk=mkstemp(name);
    need(disk>=0 && !unlink(name),"test scratch");
    route.fd=disk;
    constexpr U n=65536+4091;
    route.resident.open(route.fd,n,65536);
    need(route.fd==disk && !route.resident.charge(n),"short cap stays on disk");
    route.resident.open(route.fd,n,69632);
    need(route.fd!=disk && route.scratch_fd()==disk && route.resident.charge(n)==69632,
         "resident extent charges its short last page and retains scratch location");

    // No directory can be inferred from an anonymous memfd. Job overflow
    // must still open next to the private scratch fd, not at / or in cwd.
    PlanJobs jobs(route);
    for(U i=0;i<PlanJobs::RESIDENT+2;++i) jobs.push_back({i,i+1,i+2});
    while(jobs.size()) {U i=jobs.size()-1; auto job=jobs.pop();
        need(job.band==i && job.d==i+1 && job.rows==i+2,"overflow metadata ordering");}

    std::array<uint8_t,n> expected{},actual{};
    for(U i=0;i<n;++i) expected[i]=i%251;
    transfer(route.fd,true,0,expected.data(),n);
    route.resident.spill(route.fd);
    need(route.fd==disk && !route.resident.charge(n),"spill restores disk and returns RAM");
    transfer(route.fd,false,0,actual.data(),n);
    need(actual==expected,"posting spill preserves partial block");
    route.resident.spill(route.fd); // already on disk
}
