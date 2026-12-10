#pragma once
#include "io.hpp"
#include <memory>
#include <omp.h>

namespace pfp::hash_split {
struct Cell { U hash, ordinal; };
struct Lex { U k1, k2, type; };
static_assert(sizeof(Cell)==16 && sizeof(Lex)==24);
inline U high(Cell x) { return x.hash; }
inline U low(Cell x) { return x.ordinal; }
inline U high(Lex x) { return x.k1; }
inline U low(Lex x) { return x.k2; }
template<class R> unsigned digit(R x,unsigned d) {
    return ((d<8?high(x):low(x)) >> (8*(7-d%8))) & 255;
}
using Counts = std::array<U,256>;

// The champion's in-place MSD cycle and <=24 insertion leaves, specialized
// on two in-record numeric keys. A sorts (hash,ordinal); B moves a handle
// with the prefix, never using that handle to decide lexical order.
template<class R> void cycle(R* a,U n,unsigned depth,U team=1) {
    if(n<2 || depth==16)return;
    if(n<=24) {
        for(U i=1;i<n;++i) {
            R x=a[i]; U j=i;
            while(j && (high(x)<high(a[j-1]) || (high(x)==high(a[j-1]) && low(x)<low(a[j-1])))) {
                a[j]=a[j-1]; --j;
            }
            a[j]=x;
        }
        return;
    }
    Counts end{},next;
    for(;;) {
        U dh=0,dl=0; R first=a[0];
        for(U i=0;i<n;++i) {
            ++end[digit(a[i],depth)]; dh|=high(first)^high(a[i]); dl|=low(first)^low(a[i]);
        }
        unsigned d=digit(first,depth);
        if(end[d]!=n)break;
        if(!(dh|dl))return;
        end[d]=0; depth=dh?std::countl_zero(dh)/8:8+std::countl_zero(dl)/8;
    }
    U at=0;
    for(unsigned b=0;b<256;++b) {next[b]=at; at+=end[b]; end[b]=at;}
    for(unsigned b=0;b<256;++b)while(next[b]<end[b]) {
        U i=next[b]++; R x=a[i]; unsigned d=digit(x,depth);
        if(d==b)continue;
        do {std::swap(x,a[next[d]++]); d=digit(x,depth);} while(d!=b);
        a[i]=x;
    }
    auto child=[&](unsigned b) {U lo=b?end[b-1]:0; cycle(a+lo,end[b]-lo,depth+1);};
    if(team>1) {
        #pragma omp parallel for schedule(dynamic,1) num_threads(team)
        for(unsigned b=0;b<256;++b)child(b);
    } else for(unsigned b=0;b<256;++b)child(b);
}

constexpr U chunk_rows=(1<<20)/sizeof(Cell);
struct Span { U lo,n; };
struct Transfers { U read=0,written=0; };
// Both extents use the same absolute intervals. Subtrees may alternate sides;
// every fitting tile finishes all remaining digits and writes to 'sorted'.
// Charge the initial hash spool/root placement separately from DFS traffic.
struct ChunkRadix {
    File& sorted; File& spool; U workers;
    std::vector<Cell> chunk,pool;
    Transfers io;
    static constexpr U max_tile_rows=(U(4)<<30)/sizeof(Cell);
    ChunkRadix(File& a,File& b,U team,U m,U arena):sorted(a),spool(b),workers(team),
        chunk(std::min(m,chunk_rows)),pool(std::min({m,(arena-chunk.size()*sizeof(Cell))/sizeof(Cell),max_tile_rows})) {}
    void read(const File& f,U lo,Cell* p,U n) {
        f.read(lo*sizeof(Cell),p,n*sizeof(Cell)); io.read+=n*sizeof(Cell);
    }
    void write(const File& f,U lo,const Cell* p,U n) {
        while(n) {U k=std::min(chunk_rows,n); f.write(lo*sizeof(Cell),p,k*sizeof(Cell));
            io.written+=k*sizeof(Cell); p+=k; lo+=k; n-=k;}
    }
    template<class F> void scan(const File& f,Span s,F visit) {
        for(U i=0;i<s.n;i+=chunk.size()) {
            U k=std::min<U>(s.n-i,chunk.size()); read(f,s.lo+i,chunk.data(),k); visit(chunk.data(),k);
        }
    }
    void scatter(const File& src,const File& dst,Span s,unsigned depth,const Counts& count) {
        Counts offset{},base{},capacity{},used{}; U at=s.lo,allocated=0;
        U active=256-std::count(count.begin(),count.end(),0);
        for(unsigned b=0;b<256;++b) {
            offset[b]=at; at+=count[b]; base[b]=allocated;
            capacity[b]=std::min({count[b],U(pool.size())/active,chunk_rows}); allocated+=capacity[b];
        }
        check(at==s.lo+s.n && pool.size()>=active,"hash-split bucket buffer floor");
        auto flush=[&](unsigned b) {write(dst,offset[b],pool.data()+base[b],used[b]); offset[b]+=used[b]; used[b]=0;};
        scan(src,s,[&](Cell* p,U n) {for(U i=0;i<n;++i) {
            unsigned b=digit(p[i],depth); pool[base[b]+used[b]++]=p[i]; if(used[b]==capacity[b])flush(b);
        }});
        for(unsigned b=0;b<256;++b)if(used[b])flush(b);
    }
    void children(const File& src,U lo,const Counts& counts,unsigned depth) {
        std::array<Span,256> groups; unsigned ng=0;
        for(U n:counts) {if(n)groups[ng++]={lo,n}; lo+=n;}
        for(unsigned i=0;i<ng;) {
            Span g=groups[i];
            if(g.n>pool.size()) {
                check(depth<16,"hash-split duplicate ordinal");
                Counts cnt{}; U dh=0,dl=0; Cell first{}; bool seen=false;
                scan(src,g,[&](Cell* p,U n){
                    if(!seen){first=p[0];seen=true;}
                    for(U z=0;z<n;++z) {
                        ++cnt[digit(p[z],depth)]; dh|=first.hash^p[z].hash; dl|=first.ordinal^p[z].ordinal;
                    }
                });
                if(std::count(cnt.begin(),cnt.end(),0)==255) {
                    check(dh || dl,"hash-split duplicate ordinal");
                    unsigned varying=dh?std::countl_zero(dh)/8:8+std::countl_zero(dl)/8;
                    // A hot phrase can have seven unary hash digits followed
                    // by common ordinal digits. Don't refetch it for each.
                    children(src,g.lo,cnt,varying);
                }
                else {
                    const File& dst=src.fd==sorted.fd?spool:sorted;
                    scatter(src,dst,g,depth,cnt); children(dst,g.lo,cnt,depth+1);
                }
                ++i; continue;
            }
            unsigned last=i+1;
            while(last<ng && groups[last].n<=pool.size()-g.n)g.n+=groups[last++].n;
            for(U z=0;z<g.n;z+=chunk_rows)read(src,g.lo+z,pool.data()+z,std::min(chunk_rows,g.n-z));
            if(last==i+1)cycle(pool.data(),g.n,depth,workers);
            else {
                #pragma omp parallel for schedule(dynamic,1) num_threads(workers)
                for(unsigned j=i;j<last;++j)cycle(pool.data()+(groups[j].lo-g.lo),groups[j].n,depth);
            }
            write(sorted,g.lo,pool.data(),g.n); i=last;
        }
    }
};
} // namespace pfp::hash_split
