#pragma once
#include "io.hpp"
#include "columns.hpp"
#include <memory>

namespace pfp {
constexpr U PAGE = 4096;
struct Page { U key = UINT64_MAX; std::array<uint8_t,PAGE> bytes; };
// If the shared lower tape fits, no private pages are allocated. Otherwise
// a page pointer lasts only until this lane's next cache access. The tape is
// the versioned packed width(k) column (header included in the byte position).
struct Cache {
    const File& f; U n; unsigned w; U header; std::vector<Page> pages; const uint8_t* packed;
    const Page* load_page(U key) {
        Page& page = pages[key % pages.size()];
        if (key != page.key) {
            U at = key * PAGE, total = n * U(w);
            U take = at < total ? std::min<U>(PAGE, total - at) : 0;
            page.bytes.fill(0);
            if (take) f.read(header + at, page.bytes.data(), take);
            page.key = key;
        }
        return &page;
    }
    U token(U i) {
        if (packed) return xsacol::load(packed + i * U(w), w);
        U pos = i * U(w), key = pos / PAGE, off = pos % PAGE;
        const Page* page = load_page(key);
        if (off + w <= PAGE) return xsacol::load(page->bytes.data() + off, w);
        U lo = PAGE - off;
        U v = xsacol::load(page->bytes.data() + off, lo);
        const Page* next = load_page(key + 1);
        U hi = xsacol::load(next->bytes.data(), w - lo);
        return v | (hi << (8 * lo));
    }
};

// Scatter packed values by original symbol/occurrence ordinal. Bounded
// write-back pages, including the short last page; no extra ordinal sort.
struct IdPage { U key=UINT64_MAX; std::array<U,PAGE/8> ids; };
struct Scatter {
    const File& f; U m; unsigned w; U header; bool complete; std::unique_ptr<IdPage[]> pages; U page_count;
    U evictions=0, reloads=0; // diagnostics: replaced pages during set, old-page reads
    // The caller hands over default-initialized storage: a complete slab writes
    // every entry exactly once in set(), so only page keys need initial values
    // and the corpus-sized value array is never zero-filled.
    Scatter(const File& file,U count,unsigned width,U hdr,std::unique_ptr<IdPage[]> slab,U n_pages)
        :f(file),m(count),w(width),header(hdr),
         complete(n_pages>=ceildiv(count,U(PAGE/8))),pages(std::move(slab)),page_count(n_pages) {}
    void flush_at(U key,const IdPage& b) const {
        U base=key*(PAGE/8), count=std::min<U>(PAGE/8,m-base);
        std::array<uint8_t,PAGE> out{};
        for(U i=0;i<count;++i) xsacol::store(out.data()+i*U(w),b.ids[size_t(i)],w);
        f.write(header+base*U(w),out.data(),count*U(w));
    }
    void flush(IdPage& b) const { if (b.key!=UINT64_MAX) flush_at(b.key,b); }
    // Every ordinal is set exactly once. When the slab covers the whole tape
    // there is no reload at all (no eviction, no read of an unset page); the
    // page index is the key, so disjoint ordinals can be stored concurrently.
    void set(U i,U id) {
        if (complete) { pages[i/(PAGE/8)].ids[i%(PAGE/8)] = id; return; }
        U key=i/(PAGE/8); IdPage& b=pages[key%page_count];
        if (b.key!=key) {
            if (b.key!=UINT64_MAX) ++evictions;
            flush(b); b.key=key; U base=key*(PAGE/8);
            ++reloads;
            U count=std::min<U>(PAGE/8,m-base);
            std::array<uint8_t,PAGE> raw{};
            f.read(header+base*U(w),raw.data(),count*U(w));
            for(U j=0;j<count;++j)b.ids[size_t(j)]=xsacol::load(raw.data()+j*U(w),w);
        }
        b.ids[i%(PAGE/8)] = id;
    }
    void finish() {
        if (complete) {
            // Consecutive pages cover consecutive ordinals. Pack a bounded
            // 64 KiB run of pages and issue one pwrite instead of 6M 2-4 KiB
            // pwrites; bytes at every offset are identical to flush_at.
            const U count=std::min<U>(page_count,ceildiv(m,U(PAGE/8)));
            const U per_page=(PAGE/8)*U(w);
            const U batch_pages=std::max<U>(1,(64<<10)/per_page);
            std::vector<uint8_t> out;
            out.reserve(batch_pages*per_page);
            for (U k=0;k<count;) {
                U take=std::min<U>(batch_pages,count-k);
                out.resize(take*per_page);
                for (U j=0;j<take;++j) {
                    const IdPage& b=pages[k+j];
                    const U base=(k+j)*(PAGE/8), n=std::min<U>(PAGE/8,m-base);
                    for (U i=0;i<n;++i) xsacol::store(out.data()+j*per_page+i*U(w),b.ids[size_t(i)],w);
                }
                f.write(header+(k*(PAGE/8))*U(w),out.data(),take*per_page);
                k+=take;
            }
            return;
        }
        for (U k=0;k<page_count;++k) flush(pages[k]);
    }
};
}
