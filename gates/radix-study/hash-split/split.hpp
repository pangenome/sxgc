#pragma once
// Standalone resident naming study. No production path reads these tables.
#define main pfp_parse_program
#include "../../../xsa/runtime/pfp/parse.cpp"
#undef main
#include "../limits.hpp"
#include <ips4o.hpp>
using namespace pfp;
struct Cell64 { U hash,ord; };
struct __attribute__((packed)) Cell32 { uint32_t hash; U ord; };
// In native FastGA layout the high key byte is last in the record.
struct Lex { U rank,k2,k1; };
struct Type { U hash,ord,count,id,next; };
static_assert(sizeof(Cell64)==16 && sizeof(Cell32)==12 && sizeof(Lex)==24 && sizeof(Type)==40);
U high(Cell64 x){return x.hash;} U high(Cell32 x){return U(x.hash)<<32;}
U high(Lex x){return x.k1;} U low(Lex x){return x.k2;}
template<class C> U low(C x){return x.ord;}
template<class C> bool before(const C& a,const C& b){return high(a)!=high(b)?high(a)<high(b):low(a)<low(b);}
#include "split_radix.hpp"
struct FastRange {int beg,end;long long off;};
extern "C" int rmsd_sort(unsigned char*,long long,int,int,int,long long*,int,FastRange*);
template<class C> auto alloc(U n){return std::make_unique_for_overwrite<C[]>(n);}
struct Clock {
    double start=omp_get_wtime(),prev=start; U r=proc_io("read_bytes"),w=proc_io("write_bytes"),f=major_faults();
    void mark(const char* phase){double now=omp_get_wtime();U rr=proc_io("read_bytes"),ww=proc_io("write_bytes"),ff=major_faults();
        printf("phase=%s sec=%.6f elapsed=%.6f procR=%lu procW=%lu major=%lu\n",phase,now-prev,now-start,rr-r,ww-w,ff-f);fflush(stdout);prev=now;r=rr;w=ww;f=ff;}
};
struct Words {
    const uint8_t* text; const U* end; U n;
    U pos(U i) const{return i?end[i-1]:0;}
    U len(U i) const{return end[i]-pos(i)+(end[i]==n?0:W);}
    int compare(U a,U b,U skip,U& bytes) const{
        U al=len(a),bl=len(b),common=std::min(al,bl);
        if(common>skip){bytes+=2*(common-skip);int c=memcmp(text+pos(a)+skip,text+pos(b)+skip,common-skip);if(c)return c;}
        return al==bl?int(end[a]==n)-int(end[b]==n):(al<bl?-1:1);
    }
    U hash(U i) const{
        U h=1469598103934665603ULL,p=pos(i),l=len(i);
        for(U k=0;k<l;++k)h=(h^text[p+k])*1099511628211ULL;
        h=(h^(end[i]==n))*1099511628211ULL;h^=h>>30;h*=0xbf58476d1ce4e5b9ULL;
        h^=h>>27;h*=0x94d049bb133111ebULL;return h^(h>>31);
    }
};
// Mutate counts to private advancing cursors for the parallel first-digit scatter.
template<class L> DigitCounts starts(L& lanes){DigitCounts stops;U at=0;
    for(int d=0;d<256;++d){for(auto& l:lanes){U n=l[d];l[d]=at;at+=n;}stops[d]=at;}return stops;}
U begin_root(const DigitCounts& r,int d){return d?r[d-1]:0;}
struct Mass { U census=0,shuffle=0,leaf=0; };
template<class C> void replay(const C* a,U n,int d,std::array<Mass,16>& mass){
    if(n<2 || d==16)return;
    if(n<=24){mass[d].leaf+=n;return;}mass[d].census+=n;
    auto digit=[&](C x){return ((d<8?high(x):low(x))>>(8*(7-d%8)))&255;};
    if(digit(a[0])==digit(a[n-1])){U h=high(a[0])^high(a[n-1]),l=low(a[0])^low(a[n-1]);
        if(h||l)replay(a,n,h?std::countl_zero(h)/8:8+std::countl_zero(l)/8,mass);return;}
    mass[d].shuffle+=n;
    for(U i=0,z;i<n;i=z){z=i+1;while(z<n && digit(a[z])==digit(a[i]))++z;replay(a+i,z-i,d+1,mass);}
}
template<class C> void profile(const char* stage,const C* a,const DigitCounts& roots,U j){std::array<std::array<Mass,16>,256> mass{};
    #pragma omp parallel for schedule(dynamic,1) num_threads(j)
    for(int d=0;d<256;++d){U lo=begin_root(roots,d);replay(a+lo,roots[d]-lo,1,mass[d]);}
    for(int i=1;i<16;++i){Mass t{};for(auto& m:mass){t.census+=m[i].census;t.shuffle+=m[i].shuffle;t.leaf+=m[i].leaf;}
        printf("tree=%s depth=%d census=%lu shuffle=%lu leaf=%lu\n",stage,i,t.census,t.shuffle,t.leaf);}
}
void lexical_kernel(std::string_view op,Lex* a,const DigitCounts& roots,U j){U k=roots.back();
    if(op=="thin")SplitRadix<Lex>(a,std::max<U>(24,ceildiv(k,8*j)),j).sort(roots,j);
    else if(op=="ips4o")ips4o::parallel::sort(a,a+k,before<Lex>,int(j));
    else {check(op=="fastga","unknown lexical kernel");std::array<long long,256> sizes;std::vector<FastRange> ranges(j);
        for(int d=0;d<256;++d)sizes[d]=(roots[d]-begin_root(roots,d))*sizeof(Lex);
        rmsd_sort((unsigned char*)a,k,24,16,256,sizes.data(),j,ranges.data());}
}
