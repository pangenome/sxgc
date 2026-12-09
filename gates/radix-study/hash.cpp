// Study only. Materialize every finite word sequentially before comparing any of them.
#define main pfp_parse_program
#include "../../xsa/runtime/pfp/parse.cpp"
#undef main
#include <parallel/algorithm>
using namespace pfp;
struct Pair {U pos,hash;};
struct Rep {U k1,k2,lo,num;};
struct Range {int beg,end;long long off;};
extern "C" int rmsd_sort(unsigned char*,long long,int,int,int,long long*,int,Range*);
void hash_depth(const Pair* p,U n,unsigned d,std::array<U,8>& mass){
    if(n<=15 || d==8 || p[0].hash==p[n-1].hash)return;
    unsigned shift=8*(7-d);if((p[0].hash>>shift)==(p[n-1].hash>>shift)){hash_depth(p,n,d+1,mass);return;}
    mass[d]+=n;for(U i=0;i<n;){U z=i+1,key=p[i].hash>>shift;while(z<n && p[z].hash>>shift==key)++z;
        hash_depth(p+i,z-i,d+1,mass);i=z;}
}
struct Word {const uint8_t* p;U n;bool term;};
int cmp(Word a,Word b,U skip=0){
    U common=std::min(a.n,b.n);if(common>skip){int c=memcmp(a.p+skip,b.p+skip,common-skip);if(c)return c;}
    if(a.n!=b.n)return a.n<b.n?-1:1;
    return int(a.term)-int(b.term);
}
#include "limits.hpp"
int main(int argc,char** argv){
    check_study_affinity();
    check(argc==6,"hash RAW PREFIX_BYTES EMPTY_DIR WORKERS HASH_BITS");
    File raw(argv[1]);U n=number(argv[2]),j=number(argv[4]),bits=number(argv[5]);fs::path dir=argv[3];
    check(n>0 && n<=raw.size() && j>0 && j<=8 && bits>0 && bits<=64,"invalid parameters");omp_set_num_threads(j);
    Map text;text.open(raw,n); File cutfile(dir/"ends",true);std::array<U,256> hist{};U max_id=0;
    std::vector<DigitCounts> lanes(j);double start=omp_get_wtime(),last=start;
    U r0=proc_io("read_bytes"),w0=proc_io("write_bytes"),f0=major_faults();
    auto mark=[&](const char* stage){double now=omp_get_wtime();U r=proc_io("read_bytes"),w=proc_io("write_bytes"),f=major_faults();
        printf("stage=%s sec=%.6f elapsed=%.6f procR=%lu procW=%lu major=%lu\n",stage,now-last,now-start,r-r0,w-w0,f-f0);
        fflush(stdout);last=now;r0=r;w0=w;f0=f;};
    U m=scan_cuts(text.bytes(),n,j,cutfile,hist,max_id,lanes);Map cuts;cuts.open(cutfile,8*m);auto* end=static_cast<const U*>(cuts.ptr);mark("scan");
    auto pos=[&](U i){return i?end[i-1]:0;};
    // Raw position is the only payload in a pair. A rank directory maps it back
    // to its ordinal (for address in the copied-word arena and the output tape).
    std::vector<U> marks(ceildiv(n,64)),rank(marks.size());
    for(U i=0;i<m;++i){U p=pos(i);marks[p/64]|=U(1)<<(p%64);}
    U count=0;for(U z=0;z<marks.size();++z){rank[z]=count;count+=std::popcount(marks[z]);}check(count==m,"rank count");
    auto ord=[&](U p){return rank[p/64]+std::popcount(marks[p/64]&((U(1)<<(p%64))-1));};mark("position_rank");
    auto arena=std::make_unique_for_overwrite<uint8_t[]>(n+8*(m-1));
    auto word=[&](U p){U i=ord(p);return Word{arena.get()+p+8*i,end[i]-p+(end[i]==n?0:8),end[i]==n};};
    auto pairs=std::make_unique_for_overwrite<Pair[]>(m),tmp=std::make_unique_for_overwrite<Pair[]>(m);
    lanes.assign(j,{});U step=ceildiv(m,j);
    #pragma omp parallel for num_threads(j)
    for(U t=0;t<j;++t){for(U i=step*t;i<std::min(m,step*(t+1));++i){U p=pos(i),len=end[i]-p+(end[i]==n?0:8);auto* dst=arena.get()+p+8*i;
        memcpy(dst,text.bytes()+p,len);U h=1469598103934665603ULL;
        for(U z=0;z<len;++z)h=(h^dst[z])*1099511628211ULL;h=(h^(end[i]==n))*1099511628211ULL;
        h^=h>>30;h*=0xbf58476d1ce4e5b9ULL;h^=h>>27;h*=0x94d049bb133111ebULL;h^=h>>31;
        if(bits<64)h &= (U(1)<<bits)-1;tmp[i]={p,h};++lanes[t][h>>56];}}
    text.close();mark("gather_hash");
    std::array<long long,256> part{};DigitCounts stops;U at=0;
    for(int h=0;h<256;++h){for(auto& l:lanes){U c=l[h];l[h]=at;at+=c;part[h]+=16*c;}stops[h]=at;}
    #pragma omp parallel for num_threads(j)
    for(U t=0;t<j;++t)for(U i=t*step;i<std::min(m,(t+1)*step);++i)pairs[lanes[t][tmp[i].hash>>56]++]=tmp[i];
    tmp.reset();mark("hash_root");std::vector<Range> ranges(j);rmsd_sort((unsigned char*)pairs.get(),m,16,8,256,part.data(),j,ranges.data());mark("hash_radix");
    // Hash equality never establishes phrase identity. Handle an actual collision
    // by exact-sorting just that hash group, then splitting on full equality.
    std::array<std::vector<Rep>,256> buckets;U collisions=0,checks=0;
    #pragma omp parallel for schedule(dynamic,1) reduction(+:collisions,checks) num_threads(j)
    for(int h=0;h<256;++h){auto& out=buckets[h];U lo=h?stops[h-1]:0;out.reserve(stops[h]-lo);
        while(lo<stops[h]){U hi=lo+1;while(hi<stops[h] && pairs[hi].hash==pairs[lo].hash)++hi;
            check(hi==stops[h] || pairs[hi].hash>pairs[lo].hash,"hash order");
            Word first=word(pairs[lo].pos);bool collision=false;U smallest=lo;
            for(U i=lo+1;i<hi;++i){++checks;if(cmp(first,word(pairs[i].pos))){collision=true;break;}if(pairs[i].pos<pairs[smallest].pos)smallest=i;}
            if(collision){++collisions;std::sort(pairs.get()+lo,pairs.get()+hi,[&](Pair a,Pair b){int c=cmp(word(a.pos),word(b.pos));return c?c<0:a.pos<b.pos;});}
            else std::swap(pairs[smallest],pairs[lo]);
            for(U i=lo;i<hi;){Word w=word(pairs[i].pos);U z=hi;if(collision){z=i+1;while(z<hi && !cmp(w,word(pairs[z].pos)))++z;}
                U a=0,b=0;memcpy(&a,w.p,std::min<U>(8,w.n));if(w.n>8)memcpy(&b,w.p+8,std::min<U>(8,w.n-8));
                out.push_back({__builtin_bswap64(a),__builtin_bswap64(b),i,z-i});i=z;}
            lo=hi;}}
    mark("verify_groups");U k=0;for(auto& b:buckets)k+=b.size();
    std::vector<Rep> reps;reps.reserve(k);for(auto& b:buckets){reps.insert(reps.end(),b.begin(),b.end());std::vector<Rep>().swap(b);}mark("collect_reps");
    #pragma omp parallel for schedule(static) num_threads(j)
    for(U i=0;i<k;++i){auto& r=reps[i];if(r.num>1)std::sort(pairs.get()+r.lo,pairs.get()+r.lo+r.num,[](Pair a,Pair b){return a.pos<b.pos;});}
    mark("within_list_position_order");
    auto less=[&](Rep a,Rep b){if(a.k1!=b.k1)return a.k1<b.k1;if(a.k2!=b.k2)return a.k2<b.k2;
        return cmp(word(pairs[a.lo].pos),word(pairs[b.lo].pos),16)<0;};
    __gnu_parallel::sort(reps.begin(),reps.end(),less);mark("lexical_reps");
    auto tape=std::make_unique_for_overwrite<U[]>(m);
    File listfile(dir/"lists",true),tapefile(dir/"parse",true),reffile(dir/"refs",true);
    step=ceildiv(k,j);std::vector<U> offsets(j+1);
    #pragma omp parallel for num_threads(j)
    for(U t=0;t<j;++t){U s=0;for(U i=t*step;i<std::min(k,(t+1)*step);++i)s+=reps[i].num;offsets[t+1]=s;}
    for(U t=0;t<j;++t)offsets[t+1]+=offsets[t];check(offsets[j]==m,"group coverage");
    #pragma omp parallel for num_threads(j)
    for(U t=0;t<j;++t){Writer<U,1024> lists{listfile,{}};lists.pos=8*offsets[t];Writer<Phrase,1024> refs{reffile,{}};refs.pos=24*t*step;
        for(U i=t*step;i<std::min(k,(t+1)*step);++i){const Rep& r=reps[i];U p=pairs[r.lo].pos;
            refs.put({p,end[ord(p)]-p,r.num});for(U z=0;z<r.num;++z){U q=pairs[r.lo+z].pos;tape[ord(q)]=i;lists.put(q);}}
        refs.flush();lists.flush();}
    tapefile.write(0,tape.get(),8*m);check(!fdatasync(listfile.fd) && !fdatasync(tapefile.fd) && !fdatasync(reffile.fd),"sync output");mark("join_emit_sync");
    // Profile is deliberately outside the stage timers.
    std::array<std::array<U,8>,256> mass{};
    #pragma omp parallel for num_threads(j)
    for(int h=0;h<256;++h){U lo=h?stops[h-1]:0;hash_depth(pairs.get()+lo,stops[h]-lo,1,mass[h]);}
    printf("hash_shuffle_records=%lu",m);for(int d=1;d<8;++d){U total=0;for(auto& a:mass)total+=a[d];printf(",%lu",total);}puts("");
    // Count genuine unresolved *distinct* phrases separately from exact duplicates.
    // The first 16 bytes are already in Rep. Read beyond them from the copied
    // arena only when the 16-byte prefix ties; never reopen the raw corpus.
    struct Ties {U members=0,types=0,ambiguous=0,repeated=0,distinct_tied=0;
        void finish(){if(types>1){ambiguous+=members;distinct_tied+=types;}if(members>1)repeated+=members;members=types=0;}};
    std::array<Ties,3> ties;std::array<U,2> prev{};bool prev_known=false;
    auto tail=[&](const Rep& r){Word w=word(pairs[r.lo].pos);std::array<U,2> v{};
        if(w.n>16)memcpy(v.data(),w.p+16,std::min<U>(16,w.n-16));return v;};
    for(U i=0;i<k;++i){const Rep& r=reps[i];bool same=i && r.k1==reps[i-1].k1 && r.k2==reps[i-1].k2;
        bool same24=false,same32=false;if(same){if(!prev_known)prev=tail(reps[i-1]);auto now=tail(r);same24=prev[0]==now[0];same32=same24 && prev[1]==now[1];prev=now;}prev_known=same;
        for(int z=0;z<3;++z){if(!(z==0?same:z==1?same24:same32))ties[z].finish();ties[z].members+=r.num;++ties[z].types;}}
    for(int z=0;z<3;++z){auto& t=ties[z];t.finish();printf("context=%d repeated_occurrences=%lu distinct_ambiguous_occurrences=%lu tied_types=%lu\n",16+8*z,t.repeated,t.ambiguous,t.distinct_tied);}
    printf("records=%lu types=%lu hash_extent=%lu rep_extent=%lu verified=%lu collision_groups=%lu arena=%lu list_bytes=%lu tape_bytes=%lu ref_bytes=%lu\n",m,k,m*16,k*32,checks,collisions,n+8*(m-1),listfile.size(),tapefile.size(),reffile.size());
}
