#pragma once
#include "io.hpp"
#include <atomic>
#include <omp.h>

namespace pfp {
// Phase one: two big-endian prefix words (two whole numeric IDs at an ID
// level). Phase two reuses them for the ordered prefix tag and tail offset.
struct Occ { U pos,stride,ordinal,k1,k2; };
static_assert(sizeof(Occ)==40);
struct Prefix {
    static bool before(const Occ& a,const Occ& b) {return a.k1!=b.k1?a.k1<b.k1:a.k2<b.k2;}
    static bool equal(const Occ& a,const Occ& b) {return a.k1==b.k1 && a.k2==b.k2;}
};
using DigitCounts=std::array<U,256>;
template<class Symbol> unsigned first_digit(Symbol s) {return unsigned(s>>(8*(sizeof(Symbol)-1)));}

// In-place American-flag MSD on the single occurrence extent. After counting,
// each cursor advances only inside its own digit interval. A unary digit need
// not move a record; the OR of differences skips any further common bytes.
// The ordinal is NOT a prefix digit: only the later exact tie sort needs it.
class NamingRadix {
    Occ* records; U target;
    std::atomic<int> tickets; // bound queued work independently of m / target
    static unsigned digit(const Occ& x,unsigned d) {
        return unsigned(((d<8?x.k1:x.k2)>>(8*(7-d%8)))&255);
    }
    bool claim() {
        int n=tickets.load(std::memory_order_relaxed);
        while(n>0 && !tickets.compare_exchange_weak(n,n-1,std::memory_order_relaxed)) {}
        return n>0;
    }
    void order(U lo,U hi,unsigned depth) {
        if(hi-lo<=1 || depth==16)return;
        if(hi-lo<=24) { // avoid a 256-counter census for a handful of keys
            for(U i=lo+1;i<hi;++i) {
                Occ x=records[i];U j=i;
                while(j>lo && Prefix::before(x,records[j-1])) {records[j]=records[j-1];--j;}
                if(j!=i)records[j]=x;
            }
            return;
        }
        DigitCounts end{},next;
        for(;;) {
            U diff1=0,diff2=0;const Occ first=records[lo];
            for(U i=lo;i<hi;++i) {
                const Occ& x=records[i];++end[digit(x,depth)];
                diff1|=x.k1^first.k1;diff2|=x.k2^first.k2;
            }
            unsigned d=digit(first,depth);
            if(end[d]!=hi-lo)break;
            if(!(diff1|diff2))return;
            end[d]=0;depth=diff1?std::countl_zero(diff1)/8:8+std::countl_zero(diff2)/8;
        }
        U at=lo;
        for(unsigned b=0;b<256;++b) {next[b]=at;at+=end[b];end[b]=at;}
        for(unsigned b=0;b<256;++b) while(next[b]<end[b]) {
            U i=next[b]++;Occ x=records[i];unsigned d=digit(x,depth);
            if(d==b)continue;
            do {std::swap(x,records[next[d]++]);d=digit(x,depth);} while(d!=b);
            records[i]=x;
        }
        if(++depth==16)return;
        for(unsigned b=0;b<256;++b) {
            U a=b?end[b-1]:lo,z=end[b];if(z-a<=1)continue;
            if(hi-lo>target && z-a>std::max<U>(24,target/8) && claim()) {
                #pragma omp task firstprivate(a,z,depth)
                {order(a,z,depth);tickets.fetch_add(1,std::memory_order_relaxed);}
            } else order(a,z,depth);
        }
    }
public:
    NamingRadix(Occ* p,U t,U team):records(p),target(t),tickets(int(2*(team-1))) {}
    void sort(const DigitCounts& root_end,U workers) {
        #pragma omp parallel for schedule(dynamic,1) num_threads(workers)
        for(unsigned d=0;d<256;++d)order(d?root_end[d-1]:0,root_end[d],1);
        // The parallel region barrier also joins all descendant digit tasks.
    }
};
}
