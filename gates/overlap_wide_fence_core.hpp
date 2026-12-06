#pragma once
// Independent raw proof, not a producer/finish header. One cache per immutable
// byte sequence. The wide fields are decoded BEFORE any bounds or raw access.
#include "overlap_raw_prefix_intervals.hpp"
#include <bit>
#include <limits>

namespace widefence {
using Q = std::uint64_t;
using Word = std::uint32_t;
using Bytes = std::span<const std::uint8_t>;
using prefixproof::require;
constexpr Q Limit = Q(1) << 43;
struct Frame { Word p,h,t; };
struct Row { Q p,h; Word b; };
static_assert(std::endian::native==std::endian::little && sizeof(Frame)==12 && sizeof(size_t)==8);
inline Row decode(Frame w) {
    require((w.t>>31)==1 && (w.t&511)<=256,"bad row43 tag/predecessor");
    return {Q(w.p)|(Q((w.t>>9)&2047)<<32), Q(w.h)|(Q((w.t>>20)&2047)<<32), w.t&511};
}

struct Maximum { Q pos, pairs; };
// Rank of a purported LAST row needs only the independent maximum, not the
// relative rank of an arbitrary candidate. Unsigned byte order, END least.
// Invariant: among starts below j, only i can still be greatest. A mismatch
// after k equal bytes eliminates *all shifts 0..k* of the smaller suffix.
// When j+k=end its remaining shifts are proper prefixes of earlier shifts.
template<class Guard> Maximum greatest(Bytes text,Q first,Q end,Guard guard) {
    require(first<end && end<=text.size() && end<Limit,"maximum extent");
    Q i=first, j=first+1, k=0, pairs=0;
    while(k<end-j) {
        if(!(pairs%16384))guard();
        const auto a=text[i+k], b=text[j+k]; ++pairs;
        if(a==b)++k;
        else if(a>b){ j+=k+1; k=0; }
        else { i=std::max(i+k+1,j); j=i+1; k=0; }
    }
    // i+j+k rises at each pair; i<end and j+k<=end. No pairwise LCP cost.
    require(pairs<2*(end-first),"maximum pair budget"); guard(); return {i,pairs};
}

template<class Guard> Maximum confirm_last(Bytes text,Q claimed,Guard guard) {
    auto m=greatest(text,0,text.size(),guard);
    require(m.pos==claimed,"last suffix is not global raw maximum"); return m;
}

class Edges {
    Bytes text;
    Q high,work;
    prefixproof::Verified<256,4,1024> equal;
public:
    static constexpr Q table_bytes=decltype(equal)::table_bytes;
    Edges(Bytes bytes,Q hcap,Q cap):text(bytes),high(hcap),work(cap),equal(bytes){
        require(!text.empty() && text.size()<Limit && high<=text.size(),"raw/cap extent");
    }
    const auto& counts() const {return equal.counts();}
    template<class Guard> Row check(Q prev,Frame wire,bool first,Guard guard) {
        Row r=decode(wire); const Q n=text.size();
        require(prev<=n && (first?(prev==n && r.p==n):r.p<n) && r.h<=n-std::max(prev,r.p),"row extent/END");
        const Q used=counts().asked;
        require(r.h<=high && used<=work && r.h<=work-used,"prefix work limit");
        require(r.b==(r.p?text[r.p-1]:256u),"raw predecessor");
        require(first || r.p!=prev,"duplicate suffix");
        require(equal.equal(prev,r.p,r.h,guard),"false raw equality");
        require(first || prev+r.h==n || (r.p+r.h<n && text[prev+r.h]<text[r.p+r.h]),"adjacent raw order or LCP");
        return r;
    }
};
static_assert(Edges::table_bytes==24832);
}
