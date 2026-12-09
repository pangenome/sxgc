#include "common.hpp"

// Probe text order within an output window, then put answers in rank order.
// Only the window (not the full inverse permutation) is resident.
struct Request { U idx, offset; };
constexpr U block=1<<20;
template<class Row,class V,class Wanted,class Emit>
U gather_windows(const Row* rows,U n,const V* meta,bool ram,Wanted want,Emit emit) {
    U fetched=0;
    if(ram){
        #pragma omp parallel for num_threads(8) reduction(+:fetched) schedule(static)
        for(U i=0;i<n;++i){bool hit=want(i);V v{};if(hit){v=meta[rows[i].idx];++fetched;}emit(i,v);}
        return fetched;
    }
    std::vector<Request> req;req.reserve(block);std::vector<V> vals(block);
    for(U lo=0;lo<n;lo+=block){U len=std::min(block,n-lo);req.clear();
        for(U k=0;k<len;++k)if(want(lo+k))req.push_back({rows[lo+k].idx,k});else vals[k]={};
        std::sort(req.begin(),req.end(),[](auto a,auto b){return a.idx<b.idx;});fetched+=req.size();
        for(auto q:req)vals[q.offset]=meta[q.idx];
        for(U k=0;k<len;++k)emit(lo+k,vals[k]);
    }
    return fetched;
}
void gather(fs::path dir,U n,bool ram){
    Table<Thin24> rows(dir/"thin24",n,ram);Table<Payload> meta(dir/"payload",n,ram),out(dir/"joined",n,ram,true);
    rows.residency("sorted24");meta.residency("payload");out.residency("out");auto s=begin();
    auto count=gather_windows(rows.p,n,meta.p,ram,[](U){return true;},[&](U i,Payload v){out.p[i]=v;});
    double kernel=omp_get_wtime()-s.t;out.sync_cold();finish("gather",s,kernel);
    Finger f;for(U i=0;i<n;++i)f.add(row_hash(out.p[i],rows.p[i]));f.print("fingerprint");printf("payload_lookups=%lu\n",count);
}
void probe(fs::path dir,U n,bool ram,U windows,U span){
    Table<Thin24> rows(dir/"thin24",n,ram);Table<Meta32> meta(dir/"meta32",n,ram);
    check(windows && windows<=n && (!span || windows<=n/span),"nonoverlapping windows");
    U lookups=span?windows*span:n;
    // Sorted rows are streamed. Do not speculatively read a large adjacent extent on a random fault.
    if(!ram)check(!madvise(meta.p,meta.bytes,MADV_RANDOM),"random page advice");
    rows.residency("sorted24");meta.residency("meta32");
    U sum=0,x=0,same_page=0,adj=0;auto s=begin();
    #pragma omp parallel for schedule(static) num_threads(8) reduction(+:sum,same_page,adj) reduction(^:x)
    for(U w=0;w<windows;++w){U start=n*w/windows,len=n*(w+1)/windows-start;
        U lo=span?start+(len-span)/2:start,hi=lo+(span?span:len),prev=n;
        for(U i=lo;i<hi;++i){U idx=rows.p[i].idx;Meta32 v=meta.p[idx];check(v.ordinal==idx,"probe pointer");
            U h=mix(v.pos+mix(v.stride+mix(v.ordinal+mix(v.k2))));sum+=h;x^=h;
            same_page+=i!=lo && idx/128==prev/128;adj+=i!=lo && idx==prev+1;prev=idx;}
    }
    double kernel=omp_get_wtime()-s.t;finish("probe32",s,kernel);Finger{sum,x}.print("meta32");
    printf("windows=%lu span=%lu lookups=%lu same_4k_page=%lu forward_adjacent=%lu adjacent_pairs=%lu\n",windows,span,lookups,same_page,adj,lookups-windows);
}
void fallback(fs::path dir,const DigitCounts& roots,bool ram){
    U n=roots.back();
    Table<Thin24> out(dir/"decorated",n,ram,true);
    U count=0,groups=0,compares=0;Snap s("nvme0n1");double gather_sec=0;
    {
        Table<Thin16> rows(dir/"thin16",n,ram);Table<U> side(dir/"k2",n,ram);
        rows.residency("sorted16");side.residency("k2");out.residency("decorated");s=begin();
        auto tied=[&](U i){U k=rows.p[i].k1;return (i && rows.p[i-1].k1==k)||(i+1<n && rows.p[i+1].k1==k);};
        count=gather_windows(rows.p,n,side.p,ram,tied,[&](U i,U k2){auto r=rows.p[i];out.p[i]={r.k1,k2,r.idx};});
        gather_sec=omp_get_wtime()-s.t;
    }
    // Prefix-only: sort each non-singleton k1 run on the copied k2, never phrase text.
    #pragma omp parallel for schedule(dynamic,1) num_threads(8) reduction(+:groups,compares)
    for(int d=0;d<256;++d){U end=roots[d];for(U i=d?roots[d-1]:0,j;i<end;i=j){
        j=i+1;while(j<end && out.p[i].k1==out.p[j].k1)++j;
        if(j-i>1){++groups;std::sort(out.p+i,out.p+j,[&](const Thin24& a,const Thin24& b){++compares;return a.k2<b.k2;});}
    }}
    double kernel=omp_get_wtime()-s.t;out.sync_cold();finish("fallback",s,kernel);
    printf("gather_sec=%.6f k2_lookups=%lu tied_groups=%lu k2_comparisons=%lu\n",gather_sec,count,groups,compares);
    // Independent primary-arm oracle. Singleton k2 is not needed for ordering: restore it
    // ONLY for the untimed fingerprint after checking the singleton pointer against B.
    Table<Thin24> ref(dir/"thin24",n,ram);Finger f;
    for(U i=0;i<n;++i){auto r=out.p[i],b=ref.p[i];check(r.k1==b.k1,"fallback k1 order");
        if((i && ref.p[i-1].k1==b.k1)||(i+1<n && ref.p[i+1].k1==b.k1)){check(r.k2==b.k2,"fallback k2 order");}
        else {check(r.idx==b.idx,"singleton identity");r.k2=b.k2;}
        f.add(key_hash(r));} f.print("thin24");
}
int main(int argc,char** argv){check_study_affinity();check(argc>=4,"thin-reunion DIR gather|probe|fallback cold|ram [windows span]");
    fs::path dir=argv[1];Mode op=argv[2];bool ram=Mode(argv[3])=="ram";check(ram || Mode(argv[3])=="cold","regime");
    DigitCounts roots;File(dir/"roots").read(0,&roots,sizeof roots);U n=roots.back();printf("records=%lu regime=%s window_rows=%lu\n",n,argv[3],block);
    if(op=="probe"){check(argc==6,"window count and span");probe(dir,n,ram,number(argv[4]),number(argv[5]));}
    else if(op=="fallback")fallback(dir,roots,ram);else {check(op=="gather","mode");gather(dir,n,ram);}
}
