#include "common.hpp"
// Untimed replay: count stores back into the compared run, not stack temporaries.
struct Counted {
    Thin24 row;
    static inline thread_local uintptr_t lo,hi;
    static inline thread_local U stores;
    Counted()=default;
    Counted(const Counted& o):row(o.row){}
    Counted& operator=(const Counted& o){auto addr=reinterpret_cast<uintptr_t>(this);
        stores+=addr>=lo && addr<hi;row=o.row;return *this;}
};
static_assert(sizeof(Counted)==sizeof(Thin24));
int main(int argc,char** argv){
    check_study_affinity();check(argc==4 && Mode(argv[2])=="replay" && Mode(argv[3])=="ram","replay DIR replay ram");
    fs::path dir=argv[1];DigitCounts roots;File(dir/"roots").read(0,&roots,sizeof roots);U n=roots.back();
    Table<Thin16> rows(dir/"thin16",n,true);Table<U> side(dir/"k2",n,true);
    U comps=0,stores=0,tied=0;
    #pragma omp parallel for schedule(dynamic,1) num_threads(8) reduction(+:comps,stores,tied)
    for(int d=0;d<256;++d){std::vector<Counted> v;U end=roots[d];for(U i=d?roots[d-1]:0,j;i<end;i=j){
        j=i+1;while(j<end && rows.p[i].k1==rows.p[j].k1)++j;if(j-i<=1)continue;tied+=j-i;
        v.resize(j-i);for(U k=i;k<j;++k){auto r=rows.p[k];v[k-i].row={r.k1,side.p[r.idx],r.idx};}
        Counted::lo=reinterpret_cast<uintptr_t>(v.data());Counted::hi=Counted::lo+(j-i)*sizeof(Counted);Counted::stores=0;
        std::sort(v.begin(),v.end(),[&](const Counted& a,const Counted& b){++comps;return a.row.k2<b.row.k2;});stores+=Counted::stores;
    }}
    printf("records=%lu k2_lookups=%lu k2_comparisons=%lu run_record_stores=%lu\n",n,tied,comps,stores);
}
