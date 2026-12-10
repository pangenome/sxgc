#pragma once
#include "io.hpp"

namespace pfp {
constexpr U PAGE = 4096;
struct Page { U key = UINT64_MAX; std::array<uint8_t,PAGE> bytes; };
// If the shared lower tape fits, no private pages are allocated. Otherwise
// a page pointer lasts only until this lane's next cache access.
struct Cache {
    const File& f; U n; std::vector<Page> pages; const U* tape;
    const uint8_t* at(U p) {
        U key = p / PAGE;
        Page& page = pages[key % pages.size()];
        if (key != page.key) {
            f.read(key*PAGE,page.bytes.data(),std::min(PAGE,n-key*PAGE)); page.key = key;
        }
        return page.bytes.data() + p % PAGE;
    }
    U token(U i) {
        if (tape) return tape[i];
        U x; std::memcpy(&x,at(i*sizeof(U)),sizeof(x)); return x;
    }
};

// Scatter u64 values by original symbol/occurrence ordinal. Bounded
// write-back pages, including the short last page; no extra ordinal sort.
struct IdPage { U key=UINT64_MAX; std::array<U,PAGE/8> ids; };
struct Scatter {
    const File& f; U m; bool complete; std::vector<IdPage> pages;
    Scatter(const File& file,U count,std::vector<IdPage> slab)
        :f(file),m(count),complete(slab.size()>=ceildiv(8*count,PAGE)),pages(std::move(slab)) {}
    void flush(IdPage& b) const {
        if (b.key!=UINT64_MAX) { U pos=b.key*PAGE; f.write(pos,b.ids.data(),std::min(PAGE,8*m-pos)); }
    }
    // Every ordinal is set exactly once. When the slab covers the whole tape
    // there is no reload at all (no eviction, no read of an unset page).
    void set(U i,U id) {
        U key=i/(PAGE/8); IdPage& b=pages[key%pages.size()];
        if (b.key!=key) { flush(b); b.key=key; U p=PAGE*key;
            if (complete) b.ids.fill(0); else f.read(p,b.ids.data(),std::min(PAGE,8*m-p)); }
        b.ids[i%(PAGE/8)] = id;
    }
    void finish() { for (auto& b:pages) flush(b); }
};
}
