// Reuse the real byte trigger scan and finite-word prefix extraction, not a random-key model.
#define main pfp_parse_program
#include "../../xsa/runtime/pfp/parse.cpp"
#undef main
#include "limits.hpp"
int main(int argc,char** argv) {
    check_study_affinity();
    using namespace pfp;
    check(argc==5,"prepare RAW PREFIX_BYTES EMPTY_DIR WORKERS");
    File raw(argv[1]); U n=number(argv[2]),j=number(argv[4]);
    check(n && n<=raw.size() && j>=1 && j<=8,"invalid size/team");
    Map text; text.open(raw,n); auto* bytes=text.bytes(); fs::path dir=argv[3];
    File cuts(dir/"cuts",true), seed(dir/"seed",true), meta(dir/"roots",true);
    std::array<U,256> hist{}; U max_id=0; std::vector<DigitCounts> roots(j);
    U m=scan_cuts(bytes,n,j,cuts,hist,max_id,roots);
    DigitCounts end{}; std::vector<U> ord(j+1); U at=0;
    for(unsigned b=0;b<256;++b) {
        for(U t=0;t<j;++t) {U c=roots[t][b];ord[t+1]+=c;roots[t][b]=at;at+=c;}
        end[b]=at;
    }
    for(U t=0;t<j;++t)ord[t+1]+=ord[t];
    check(m==at,"root coverage"); meta.write(0,&end,sizeof end);
    check(!posix_fallocate(seed.fd,0,40*m),"preallocate seed"); Map mapping; mapping.open(seed,40*m,true);
    auto* a=static_cast<Occ*>(mapping.ptr);
    #pragma omp parallel for num_threads(j)
    for(U t=0;t<j;++t) visit_ends(cuts,ord[t],ord[t+1],[&](U start,U count,U p,const U* stop){
        for(U i=0;i<count;++i) {auto x=prefix_occurrence(bytes,n,p,stop[i],start+i);p=stop[i];a[roots[t][x.k1>>56]++]=x;}
    });
    check(!fdatasync(seed.fd),"sync seed"); fs::remove(dir/"cuts");
    printf("input_bytes=%lu records=%lu extent_bytes=%lu\n",n,m,m*40);
}
