// Name finite phrase occurrences in one shared scratch extent, never corpus suffixes.
#include "pages.hpp"
#include <sys/mman.h>
#include "naming_radix.hpp"
#include "hash_split.hpp"
#include "vocab_buckets.hpp"
#include "columns.hpp"
#include <type_traits>
#include <atomic>
#include "../rolling/pfp_trigger.hpp"
#include <omp.h>

namespace pfp {
constexpr U W=xsa_pfp::width, BLOCK=65536;
struct Map {
    void* ptr=MAP_FAILED; U size=0; bool mmap_owned=true;
    Map()=default; Map(const Map&)=delete;
    void adopt(void* p,U bytes){ptr=p;size=bytes;mmap_owned=false;}
    void close(){ if(ptr!=MAP_FAILED && mmap_owned) munmap(ptr,size); ptr=MAP_FAILED;size=0; }
    ~Map(){close();}
    void open(const File& f,U bytes,bool write=false){ size=bytes; ptr=mmap(nullptr,size,write?PROT_READ|PROT_WRITE:PROT_READ,write?MAP_SHARED:MAP_PRIVATE,f.fd,0); check(ptr!=MAP_FAILED,"map input");
        // Only the corpus has a guaranteed forward access schedule.
        if (!write && ::madvise(ptr,size,MADV_SEQUENTIAL))
            std::fprintf(stderr,"pfp: PFP_ADVISE madvise(MADV_SEQUENTIAL) failed: %s (continuing)\n",std::strerror(errno)); }
    const uint8_t* bytes()const{return (const uint8_t*)ptr;}
    uint8_t* data(){return (uint8_t*)ptr;}
};

constexpr U NEED=1, UNKEYED=2;
// Root scatter writes one stream per first-digit bucket for each lane into a
// fresh MAP_SHARED records extent. Page-generation faults serialize on the
// filesystem inode lock, so 32 concurrent lanes were 4x slower than 8 on
// 10 GB (11.93 s vs 3.02 s); other phases keep the full worker team.
constexpr U ROOT_SCATTER_WORKERS=8;
struct alignas(64) SpillOperands { U accesses=0, bytes=0; };
template<class Symbol> struct Tails {
    U n; const uint8_t* data=nullptr; SpillOperands* spill_operands=nullptr;
    bool terminal(Occ x) const {return x.pos+x.stride==n;}
    U length(Occ x) const {return x.stride+(terminal(x)?0:W);}
    // The prefix is two eight-byte words: 16 bytes at BOTH levels. At the
    // ID level it covers two whole symbols, not two bytes of the first ID.
    U skip_bytes(U tag) const {return tag&UNKEYED?0:2*W;}
    U size(Occ x) const {
        U end=length(x)*sizeof(Symbol),skip=skip_bytes(x.k1);
        return !(x.k1&NEED) || end<=skip?0:end-skip;
    }
    int word(Occ a,Occ b) const {
        if (a.k1!=b.k1) return a.k1<b.k1?-1:1;
        if (a.pos==b.pos) return 0;
        U al=length(a),bl=length(b);
        if (!(a.k1&UNKEYED) && terminal(a)==terminal(b) && al==bl && al<=2*W/sizeof(Symbol)) return 0;
        U common=std::min(size(a),size(b));
        if (common) {
            // Logical operand extents, not storage reads: memcmp may decide
            // early and the page cache may serve even a full comparison.
            if (spill_operands) {
                auto& r=spill_operands[omp_get_thread_num()]; r.accesses+=2; r.bytes+=2*common;
            }
            const auto* p=data+a.k2; const auto* q=data+b.k2;
            if constexpr (sizeof(Symbol)==1) {int c=std::memcmp(p,q,common); if(c)return c;}
            else for(U j=0;j<common;j+=sizeof(Symbol)) {Symbol v,w; std::memcpy(&v,p+j,sizeof v); std::memcpy(&w,q+j,sizeof w); if(v!=w)return v<w?-1:1;}
        }
        return al!=bl?(al<bl?-1:1):int(terminal(a))-int(terminal(b));
    }
    bool before(Occ a,Occ b) const {int c=word(a,b);return c?c<0:a.ordinal<b.ordinal;}
};
// Expand a packed tail extent into the aligned numeric-symbol arena used by
// the exact finite comparator. Widths 1/2/4/5/8 are hoisted out of the loop;
// every decoded value is identical to xsacol::load.
inline void gather_tail_symbols(const uint8_t* src,unsigned iw,uint8_t* dst,U count) {
    switch(iw) {
        case 1:
            for(U q=0;q<count;++q){U v=src[q];std::memcpy(dst+q*sizeof(U),&v,sizeof(U));}
            return;
        case 2:
            for(U q=0;q<count;++q){uint16_t x;std::memcpy(&x,src+q*2,2);U v=x;std::memcpy(dst+q*sizeof(U),&v,sizeof(U));}
            return;
        case 4:
            for(U q=0;q<count;++q){uint32_t x;std::memcpy(&x,src+q*4,4);U v=x;std::memcpy(dst+q*sizeof(U),&v,sizeof(U));}
            return;
        case 5:
            for(U q=0;q<count;++q){U v=0;std::memcpy(&v,src+q*5,5);std::memcpy(dst+q*sizeof(U),&v,sizeof(U));}
            return;
        case 8:
            std::memcpy(dst,src,count*sizeof(U));
            return;
        default:
            for(U q=0;q<count;++q){U v=xsacol::load(src+q*U(iw),iw);std::memcpy(dst+q*sizeof(U),&v,sizeof(U));}
            return;
    }
}

// A lane owns window STARTS, not windows contained by its byte range. Read
// through the right edge for the W-1 symbols of lookahead. Only the bitmap
// for this wave is resident, even if every position is a trigger. occ.ends
// omits the implicit start 0 and includes n exactly once.
constexpr U KEY_BLOCK=1024;
struct CutBlock {
    std::array<U,BLOCK/64> bits;
    std::array<U,256> hist{};
    DigitCounts roots{};
    U max_id=0, count=0, out=0;
};
template<class Symbol> U scan_cuts(const Symbol* text,U n,U workers,const File& ends,
                                    std::array<U,256>& hist,U& max_id,std::vector<DigitCounts>& roots) {
    constexpr U chunk=BLOCK/sizeof(Symbol);
    U slots=std::min(workers,ceildiv(n,chunk)),m=0;
    std::vector<CutBlock> lane(slots);
    U stripe=ceildiv(ceildiv(n,chunk),workers)*chunk;
    ++roots[0][first_digit(text[0])]; // implicit occurrence at zero
    for(U wave=0;wave<n;wave+=slots*chunk) {
        U active=std::min(slots,ceildiv(n-wave,chunk));
        #pragma omp parallel for schedule(static) num_threads(active) if(active>1)
        for(U t=0;t<active;++t) {
            auto& l=lane[t]; U lo=wave+t*chunk,hi=std::min(n,lo+chunk);l.count=0;
            for(U base=lo;base<hi;base+=64) {
                U mask=0;
                for(U j=0;j<std::min<U>(64,hi-base);++j) {
                    U pos=base+j;
                    if constexpr(sizeof(Symbol)==1) ++l.hist[text[pos]];
                    else l.max_id=std::max(l.max_id,text[pos]);
                    if(pos && n-pos>=W && xsa_pfp::trigger(text+pos)) mask|=U(1)<<j;
                }
                l.bits[(base-lo)/64]=mask;l.count+=std::popcount(mask);
            }
        }
        for(U t=0;t<active;++t) {lane[t].out=m; m+=lane[t].count;}
        #pragma omp parallel for schedule(static) num_threads(active) if(active>1)
        for(U t=0;t<active;++t) {
            auto& l=lane[t];l.roots.fill(0);U lo=wave+t*chunk,hi=std::min(n,lo+chunk);
            Writer<U,KEY_BLOCK> out{ends,{}};out.pos=8*l.out;
            for(U base=lo;base<hi;base+=64) {
                U mask=l.bits[(base-lo)/64];
                while(mask) {U pos=base+std::countr_zero(mask);out.put(pos);++l.roots[first_digit(text[pos])];mask&=mask-1;}
            }
            out.flush();
        }
        for(U t=0;t<active;++t) {
            auto& r=roots[(wave+t*chunk)/stripe];
            for(unsigned d=0;d<256;++d)r[d]+=lane[t].roots[d];
        }
    }
    for(const auto& l:lane) {for(U c=0;c<hist.size();++c) hist[c]+=l.hist[c];max_id=std::max(max_id,l.max_id);}
    ends.write(8*m,&n,8);return m+1;
}

// Disjoint ordinal ranges: even a phrase longer than a whole scan wave has
// exactly one owner. The first ordinal borrows its predecessor cut, not any
// preceding trigger state. Source prefixes are visited in position order.
template<class F> void visit_ends(const File& ends,U lo,U hi,F visit) {
    U pos=0;if(lo) ends.read(8*(lo-1),&pos,8);
    std::array<U,KEY_BLOCK> stop;
    for(U i=lo;i<hi;i+=KEY_BLOCK) {
        U take=std::min(KEY_BLOCK,hi-i);ends.read(8*i,stop.data(),8*take);
        visit(i,take,pos,stop.data());pos=stop[take-1];
    }
}
template<class Symbol> Occ prefix_occurrence(const Symbol* text,U n,U pos,U end,U ordinal) {
    U length=end-pos+(end==n?0:W),a=0,b=0;
    if constexpr(sizeof(Symbol)==8) {a=text[pos];if(length>1)b=text[pos+1];}
    else {
        std::memcpy(&a,text+pos,std::min<U>(8,length));a=__builtin_bswap64(a);
        if(length>8) {std::memcpy(&b,text+pos+8,std::min<U>(8,length-8));b=__builtin_bswap64(b);}
    }
    return {pos,end-pos,ordinal,a,b};
}

// Streaming trigger scan over the packed lower tape.  Each lane decodes only
// its chunk plus the W-1 trigger lookahead into a small local buffer, so no
// whole-N u64 array is materialised (S2 design: MACHINE_LAW bounded stripes
// and carry).  Chunk geometry, wave scheduling, histogram/max_id accounting,
// root first-digit counts and the trigger predicate match scan_cuts exactly;
// every decoded symbol is validated against the alphabet.
U scan_cuts_packed(const uint8_t* pdata,unsigned iw,U alphabet,U n,U workers,const File& ends,
                   std::array<U,256>& hist,U& max_id,std::vector<DigitCounts>& roots) {
    constexpr U chunk=BLOCK/sizeof(U);
    U slots=std::min(workers,ceildiv(n,chunk)),m=0;
    std::vector<CutBlock> lane(slots);
    U stripe=ceildiv(ceildiv(n,chunk),workers)*chunk;
    auto sym=[&](U i)->U {
        U v=xsacol::load(pdata+xsacol::HEADER+i*U(iw),iw);
        check(v<alphabet,"packed lower ID outside alphabet");
        return v;
    };
    ++roots[0][first_digit(sym(0))]; // implicit occurrence at zero
    std::vector<std::vector<U>> look(slots);
    for(U t=0;t<slots;++t) look[t].resize(chunk+xsa_pfp::width);
    for(U wave=0;wave<n;wave+=slots*chunk) {
        U active=std::min(slots,ceildiv(n-wave,chunk));
        #pragma omp parallel for schedule(static) num_threads(active) if(active>1)
        for(U t=0;t<active;++t) {
            auto& l=lane[t]; U lo=wave+t*chunk,hi=std::min(n,lo+chunk);l.count=0;
            U span=std::min<U>(n-lo,chunk+xsa_pfp::width);
            U* b=look[t].data();
            for(U j=0;j<span;++j) b[j]=sym(lo+j);
            for(U base=lo;base<hi;base+=64) {
                U mask=0;
                for(U j=0;j<std::min<U>(64,hi-base);++j) {
                    U pos=base+j;
                    l.max_id=std::max(l.max_id,b[pos-lo]);
                    if(pos && n-pos>=W && xsa_pfp::trigger(b+pos-lo)) mask|=U(1)<<j;
                }
                l.bits[(base-lo)/64]=mask;l.count+=std::popcount(mask);
            }
        }
        for(U t=0;t<active;++t) {lane[t].out=m; m+=lane[t].count;}
        #pragma omp parallel for schedule(static) num_threads(active) if(active>1)
        for(U t=0;t<active;++t) {
            auto& l=lane[t];l.roots.fill(0);U lo=wave+t*chunk,hi=std::min(n,lo+chunk);
            const U* b=look[t].data();
            Writer<U,KEY_BLOCK> out{ends,{}};out.pos=8*l.out;
            for(U base=lo;base<hi;base+=64) {
                U mask=l.bits[(base-lo)/64];
                while(mask) {U pos=base+std::countr_zero(mask);out.put(pos);++l.roots[first_digit(b[pos-lo])];mask&=mask-1;}
            }
            out.flush();
        }
        for(U t=0;t<active;++t) {
            auto& r=roots[(wave+t*chunk)/stripe];
            for(unsigned d=0;d<256;++d)r[d]+=lane[t].roots[d];
        }
    }
    for(const auto& l:lane) {for(U c=0;c<hist.size();++c) hist[c]+=l.hist[c];max_id=std::max(max_id,l.max_id);}
    ends.write(8*m,&n,8);return m+1;
}

// First two prefix symbols read directly from the packed lower tape (ids
// level only); identical k1/k2 to prefix_occurrence<U> on the decoded array.
Occ prefix_occurrence_packed(const uint8_t* pdata,unsigned iw,U n,U pos,U end,U ordinal) {
    U length=end-pos+(end==n?0:W),a=xsacol::load(pdata+xsacol::HEADER+pos*U(iw),iw),b=0;
    if(length>1) b=xsacol::load(pdata+xsacol::HEADER+(pos+1)*U(iw),iw);
    return {pos,end-pos,ordinal,a,b};
}

// Raw-Q input mode for the byte virtual-END adapter: the read-only raw file
// is the only text copy. Raw byte b maps through the dense present-byte table
// (ascending raw order -> 1..h) and the single virtual END sits at n-1.
inline U raw_q_symbol(const uint8_t* raw,const std::array<uint8_t,256>& code,U n,U i) {
    check(i<n,"raw Q index outside tape");
    return i+1==n?0:U(code[raw[i]]);
}

// Streaming trigger scan over the raw byte file under the same chunk geometry,
// histogram/max_id accounting, root first-digit counts and trigger predicate as
// scan_cuts_packed on the equivalent dense Q column.
U scan_cuts_raw(const uint8_t* raw,const std::array<uint8_t,256>& code,U raw_len,U workers,
                const File& ends,std::array<U,256>& hist,U& max_id,std::vector<DigitCounts>& roots) {
    constexpr U chunk=BLOCK/sizeof(U);
    const U n=raw_len+1;
    U slots=std::min(workers,ceildiv(n,chunk)),m=0;
    std::vector<CutBlock> lane(slots);
    U stripe=ceildiv(ceildiv(n,chunk),workers)*chunk;
    auto sym=[&](U i)->U { return raw_q_symbol(raw,code,n,i); };
    ++roots[0][first_digit(sym(0))]; // implicit occurrence at zero
    std::vector<std::vector<U>> look(slots);
    for(U t=0;t<slots;++t) look[t].resize(chunk+xsa_pfp::width);
    for(U wave=0;wave<n;wave+=slots*chunk) {
        U active=std::min(slots,ceildiv(n-wave,chunk));
        #pragma omp parallel for schedule(static) num_threads(active) if(active>1)
        for(U t=0;t<active;++t) {
            auto& l=lane[t]; U lo=wave+t*chunk,hi=std::min(n,lo+chunk);l.count=0;
            U span=std::min<U>(n-lo,chunk+xsa_pfp::width);
            U* b=look[t].data();
            for(U j=0;j<span;++j) b[j]=sym(lo+j);
            for(U base=lo;base<hi;base+=64) {
                U mask=0;
                for(U j=0;j<std::min<U>(64,hi-base);++j) {
                    U pos=base+j;
                    l.max_id=std::max(l.max_id,b[pos-lo]);
                    if(pos && n-pos>=W && xsa_pfp::trigger(b+pos-lo)) mask|=U(1)<<j;
                }
                l.bits[(base-lo)/64]=mask;l.count+=std::popcount(mask);
            }
        }
        for(U t=0;t<active;++t) {lane[t].out=m; m+=lane[t].count;}
        #pragma omp parallel for schedule(static) num_threads(active) if(active>1)
        for(U t=0;t<active;++t) {
            auto& l=lane[t];l.roots.fill(0);U lo=wave+t*chunk,hi=std::min(n,lo+chunk);
            const U* b=look[t].data();
            Writer<U,KEY_BLOCK> out{ends,{}};out.pos=8*l.out;
            for(U base=lo;base<hi;base+=64) {
                U mask=l.bits[(base-lo)/64];
                while(mask) {U pos=base+std::countr_zero(mask);out.put(pos);++l.roots[first_digit(b[pos-lo])];mask&=mask-1;}
            }
            out.flush();
        }
        for(U t=0;t<active;++t) {
            auto& r=roots[(wave+t*chunk)/stripe];
            for(unsigned d=0;d<256;++d)r[d]+=lane[t].roots[d];
        }
    }
    for(const auto& l:lane) {for(U c=0;c<hist.size();++c) hist[c]+=l.hist[c];max_id=std::max(max_id,l.max_id);}
    ends.write(8*m,&n,8);return m+1;
}

Occ prefix_occurrence_raw(const uint8_t* raw,const std::array<uint8_t,256>& code,U n,U pos,U end,U ordinal) {
    U length=end-pos+(end==n?0:W),a=raw_q_symbol(raw,code,n,pos),b=0;
    if(length>1) b=raw_q_symbol(raw,code,n,pos+1);
    return {pos,end-pos,ordinal,a,b};
}

void gather_tail_symbols_raw(const uint8_t* raw,const std::array<uint8_t,256>& code,U n,U at,U count,uint8_t* dst) {
    for(U q=0;q<count;++q) {
        U v=raw_q_symbol(raw,code,n,at+q);
        std::memcpy(dst+q*sizeof(U),&v,sizeof(U));
    }
}

std::array<uint8_t,256> raw_q_code_map(const uint8_t* raw,U raw_len,U end_byte) {
    check(end_byte<256,"raw Q unused END byte outside 0..255");
    std::array<bool,256> present{};
    for(U i=0;i<raw_len;++i) present[raw[i]]=true;
    check(!present[end_byte],"raw Q unused END byte occurs in raw text");
    std::array<uint8_t,256> code{};
    U next=1,count=0;
    for(U b=0;b<256;++b) if(present[b]) {
        check(next<256,"all 256 raw byte values present: v10 needs an absent END code");
        code[b]=uint8_t(next++);++count;
    }
    check(count>0 && count<256,"raw Q present-byte alphabet invalid");
    return code;
}

// Rewrite resolved ordinal->ID slots in place into the packed width(k) tape.
// Slot j's packed bytes end before byte 8*(j+1), so a chunk's writes can only
// cover words of earlier chunks. One barrier per wave of workers chunks lets
// every read in the wave finish before its writes, and each wave's writes stay
// below the next wave's first read byte. Width 8 is already the packed column.
void pack_resolved_tape(U* tape,uint8_t* dest,U m,unsigned iw,U workers) {
    if (iw==sizeof(U)) return;
    constexpr U chunk=8192;
    if (workers<=1) {
        for(U j=0;j<m;++j) xsacol::store(dest+j*U(iw),tape[j],iw);
        return;
    }
    const U wave=chunk*workers;
    #pragma omp parallel num_threads(int(workers))
    {
        std::vector<uint8_t> buf(chunk*U(iw));
        const U tid=U(omp_get_thread_num());
        for(U base=0;base<m;base+=wave) {
            const U lo=base+tid*chunk;
            const U count=lo<m?std::min<U>(chunk,m-lo):0;
            for(U j=0;j<count;++j) xsacol::store(buf.data()+j*U(iw),tape[lo+j],iw);
            #pragma omp barrier
            if(count) std::memcpy(dest+lo*U(iw),buf.data(),count*U(iw));
            #pragma omp barrier
        }
    }
}

// First-occurrence claims over a k-bit map. A relaxed probe skips the atomic
// OR for repeated IDs; the total is recovered once after the parallel pass
// instead of hammering one shared counter per type.
inline bool claim_bit(std::vector<U>& bits,U id) {
    U bit=U(1)<<(id&63);
    if(__atomic_load_n(&bits[id>>6],__ATOMIC_RELAXED)&bit) return false;
    return !(__atomic_fetch_or(&bits[id>>6],bit,__ATOMIC_RELAXED)&bit);
}
inline U popcount_bits(const std::vector<U>& bits) {
    U count=0;
    for(U word:bits) count+=U(__builtin_popcountll(word));
    return count;
}

// Requests arrive in original occurrence order. Fetch each requested source
// page once. Two adjacent pages suffice for the trigger overlap, even for a
// giant phrase. A tail ends at the finite word boundary, not in the next ID.
struct PositionGather {
    const Map& map; std::array<Page,2> hot; U next=0,pages=0,bytes=0,occurrences=0;
    void copy(U at,U count,uint8_t* dst) {
        check(at<=map.size && count<=map.size-at,"phrase tail outside input");
        if(count) ++occurrences;
        while(count) {
            U key=at/PAGE,base=key*PAGE,used=std::min(PAGE,map.size-base);
            Page& page=hot[key%hot.size()];
            if(page.key!=key) {
                check(key>=next,"non-monotone position gather"); next=key+1;
                std::memcpy(page.bytes.data(),map.bytes()+base,used); page.key=key; ++pages; bytes+=used;
            }
            U take=std::min(count,used-(at-base)); std::memcpy(dst,page.bytes.data()+at-base,take);
            dst+=take; at+=take; count-=take;
        }
    }
};
// File-relative u64 offsets [0..k], then one complete finite word per lexical
// ID, including its trigger overlap (except the terminal word). Walk the packed
// tape in occurrence order; only the representative of each lexical ID requests
// source pages. Destination writes scatter by type, never by occurrence.
void materialize_vocab(const fs::path& path,const fs::path& dir,U grant=0,bool forced_buckets=false,U workers=1) {
    check(workers && workers<=U(omp_get_num_procs()),"invalid vocab worker count");
    File raw(path),meta(dir/"typemeta"),ids(dir/"parse.u64"),out(dir/"vocab",true);
    U n=raw.size();
    uint8_t mh[xsacol::HEADER],ih[xsacol::HEADER];
    check(xsacol::pread_all(meta.fd,0,mh,xsacol::HEADER),"read typemeta header");
    U k,m,mn,terminal;unsigned fw,sw;
    check(xsacol::parse_type_header(mh,k,m,mn,terminal,fw,sw) && mn==n && k<=m && m<=n,"typemeta format/extent");
    check(meta.size()==xsacol::type_size(k,fw,sw),"typemeta extent");
    check(xsacol::pread_all(ids.fd,0,ih,xsacol::HEADER),"read parse header");
    U im,ik;unsigned iw;
    check(xsacol::parse_ids_header(ih,im,ik,iw) && im==m && ik==k,"parse.u64 format/extent");
    check(ids.size()==xsacol::HEADER+im*U(iw),"parse.u64 extent");
    Map source,meta_map,id_map;source.open(raw,n);meta_map.open(meta,meta.size());id_map.open(ids,ids.size());
    const uint8_t* md=meta_map.bytes();const uint8_t* idp=id_map.bytes();
    auto stride_of=[&](U id){return xsacol::load(md+xsacol::type_stride_offset(k,fw)+id*sw,sw);};
    auto freq_of=[&](U id){return xsacol::load(md+xsacol::HEADER+id*fw,fw);};
    if(forced_buckets) {
        // The bucket writer validates every word while building its request
        // spool, so this path derives only each type's representative start.
        std::string name=(dir/".vocab-starts-XXXXXX").string();
        int sfd=::mkstemp(name.data());check(sfd>=0 && !::unlink(name.c_str()),"open vocab start scratch");
        U starts_size=k*U(sw);
        check(!posix_fallocate(sfd,0,off_t(starts_size)),"reserve vocab start scratch");
        auto* smap=static_cast<uint8_t*>(::mmap(nullptr,starts_size,PROT_READ|PROT_WRITE,MAP_SHARED,sfd,0));
        check(smap!=MAP_FAILED,"map vocab start scratch");
        std::vector<uint8_t> seen((k+7)/8,0);
        U pos=0,seen_count=0;
        if (workers>1) {
            // Same bounded prefix as the resident gather: the packed widths
            // give each chunk its exact start, then every type's chosen start
            // (any occurrence has the identical finite word) is stored once.
            U chunks=std::min<U>(m,workers*16),step=ceildiv(m,chunks);
            chunks=ceildiv(m,step);
            std::vector<U> prefix(chunks+1,0);
            #pragma omp parallel for schedule(static) num_threads(workers)
            for(U c=0;c<chunks;++c) {
                U lo=c*step,hi=std::min(m,lo+step),sum=0;
                for(U j=lo;j<hi;++j) {
                    U id=xsacol::load(idp+xsacol::HEADER+j*iw,iw);check(id<k,"vocab parse ID");
                    U width=stride_of(id);check(width && width<=n,"vocab reference");
                    check((id==terminal)==(j+1==m),"vocab terminal placement");
                    sum+=width;
                }
                prefix[c+1]=sum;
            }
            for(U c=0;c<chunks;++c) prefix[c+1]+=prefix[c];
            pos=prefix[chunks];
            std::vector<U> seen_bits((k+63)/64,0);
            #pragma omp parallel for schedule(dynamic,1) num_threads(workers)
            for(U c=0;c<chunks;++c) {
                U p=prefix[c],lo=c*step,hi=std::min(m,lo+step);
                for(U j=lo;j<hi;++j) {
                    U id=xsacol::load(idp+xsacol::HEADER+j*iw,iw);
                    U width=stride_of(id);check(width && width<=n,"vocab reference");check(width<=n-p,"vocab occurrence extent");
                    if(claim_bit(seen_bits,id)) xsacol::store(smap+id*sw,p,sw);
                    p+=width;
                }
                check(p==prefix[c+1],"incomplete vocab occurrences");
            }
            seen_count=popcount_bits(seen_bits);
        } else {
            for(U j=0;j<m;++j) {
                U id=xsacol::load(idp+xsacol::HEADER+j*iw,iw);check(id<k,"vocab parse ID");
                U width=stride_of(id);check(width && width<=n,"vocab reference");check(width<=n-pos,"vocab occurrence extent");
                check((id==terminal)==(j+1==m),"vocab terminal placement");
                if(!(seen[id>>3]&(1u<<(id&7)))){seen[id>>3]|=uint8_t(1u<<(id&7));++seen_count;xsacol::store(smap+id*sw,pos,sw);}
                pos+=width;
            }
        }
        check(pos==n && seen_count==k,"incomplete vocab occurrences");
        PositionGather gather{source,{}};
        materialize_bucket_vocab(dir,smap,sw,md,k,fw,sw,terminal,out,n,m, grant,gather,workers);
        ::munmap(smap,starts_size);::close(sfd);
        return;
    }
    U size=8*(k+1),occurrences=0,owned=0,terms=0;Writer<U> offsets{out,{}};
    for(U id=0;id<k;++id) {
        U width=stride_of(id),count=freq_of(id);
        check(width && width<=n && count && count<=m-occurrences && width<=(n-owned)/count,"vocab reference");
        U overlap=id==terminal?0:W;
        check(overlap<=n-width && size<=INT64_MAX-width-overlap,"vocab word extent");
        if(id==terminal){check(count==1,"terminal frequency");++terms;}
        offsets.put(size);size+=width+overlap;occurrences+=count;owned+=width*count;
    }
    check(occurrences==m && owned==n && terms==1,"incomplete vocab references");
    offsets.put(size);offsets.flush();
    check(!posix_fallocate(out.fd,0,off_t(size)),"reserve vocab extent");
    Map vocab;vocab.open(out,size,true);auto* dst=static_cast<uint8_t*>(vocab.ptr);
    const U* at=static_cast<const U*>(vocab.ptr);
    std::vector<uint8_t> seen((k+7)/8,0);
    U pos=0,seen_count=0;
    journal_vocab_shape(k,size-8*(k+1),grant,false,xsacol::type_size(k,fw,sw));
    PositionGather gather{source,{}};
    if (workers>1) {
        // Widths only need a bounded prefix over the packed tape, then each
        // chunk gathers its own source pages and claims each type's first
        // occurrence atomically. Destination words are disjoint by ID, so
        // any occurrence of an ID writes the identical finite word.
        U chunks=std::min<U>(m,workers*16),step=ceildiv(m,chunks);
        chunks=ceildiv(m,step);
        std::vector<U> prefix(chunks+1,0);
        #pragma omp parallel for schedule(static) num_threads(workers)
        for(U c=0;c<chunks;++c) {
            U lo=c*step,hi=std::min(m,lo+step),sum=0;
            for(U j=lo;j<hi;++j) {
                U id=xsacol::load(idp+xsacol::HEADER+j*iw,iw);check(id<k,"vocab parse ID");
                U width=stride_of(id);check(width && width<=n,"vocab occurrence extent");
                check((id==terminal)==(j+1==m),"vocab terminal placement");
                sum+=width;
            }
            prefix[c+1]=sum;
        }
        for(U c=0;c<chunks;++c) prefix[c+1]+=prefix[c];
        pos=prefix[chunks];
        std::vector<U> seen_bits((k+63)/64,0);
        std::atomic<U> pages{0},bytes{0},occ{0};
        #pragma omp parallel for schedule(dynamic,1) num_threads(workers)
        for(U c=0;c<chunks;++c) {
            PositionGather local{source,{}};U p=prefix[c];U lo=c*step,hi=std::min(m,lo+step);
            for(U j=lo;j<hi;++j) {
                U id=xsacol::load(idp+xsacol::HEADER+j*iw,iw);
                U width=stride_of(id);check(width && width<=n-p,"vocab occurrence extent");
                if(claim_bit(seen_bits,id)) local.copy(p,at[id+1]-at[id],dst+at[id]);
                p+=width;
            }
            check(p==prefix[c+1],"incomplete vocab gather");
            pages.fetch_add(local.pages,std::memory_order_relaxed);
            bytes.fetch_add(local.bytes,std::memory_order_relaxed);
            occ.fetch_add(local.occurrences,std::memory_order_relaxed);
        }
        gather.pages=pages.load();gather.bytes=bytes.load();gather.occurrences=occ.load();
        seen_count=popcount_bits(seen_bits);
    } else {
        for(U j=0;j<m;++j) {
            U id=xsacol::load(idp+xsacol::HEADER+j*iw,iw);check(id<k,"vocab parse ID");
            U width=stride_of(id);check(width && width<=n-pos,"vocab occurrence extent");
            check((id==terminal)==(j+1==m),"vocab terminal placement");
            if(!(seen[id>>3]&(1u<<(id&7)))){seen[id>>3]|=uint8_t(1u<<(id&7));++seen_count;gather.copy(pos,at[id+1]-at[id],dst+at[id]);}
            pos+=width;
        }
    }
    check(pos==n && seen_count==k && gather.occurrences==k,"incomplete vocab gather");
    std::fprintf(stderr,"PFP_VOCAB_GATHER k=%" PRIu64 " bytes=%" PRIu64 " pages=%" PRIu64 " source_bytes=%" PRIu64 " workers=%" PRIu64 "\n",
        k,size,gather.pages,gather.bytes,workers);
}
// Reserve disk blocks before the first writable fault. A short filesystem must
// fail here with the requested extent, not signal SIGBUS in a parallel sort.
void reserve(const File& f,const char* name,U bytes) {
    if(int e=posix_fallocate(f.fd,0,off_t(bytes))) {
        std::fprintf(stderr,"pfp: reserve %s bytes=%" PRIu64 ": %s\n",name,bytes,std::strerror(e));
        fail("insufficient naming storage");
    }
}

template<class Symbol> void parse(const fs::path& path,const fs::path& dir,U workers,U memory,U cap,bool split=false,int raw_end_byte=-1) {
    constexpr bool ids_level=std::is_same_v<Symbol,U>;
    File raw(path);
    check(fs::is_directory(dir) && fs::is_empty(dir),"expected fresh empty scratch directory");
    check(workers && workers<=U(omp_get_num_procs()),"invalid worker count");
    U bytes=0,n=0;
    // Price bounded anonymous controls, including the two 256-entry cursor
    // arrays per active radix depth and outstanding task. All m-sized columns
    // are regular-file mappings: their page-cache residency is not this grant.
    U fixed=(32<<10)+workers*(sizeof(CutBlock)+KEY_BLOCK*8+2*sizeof(Page)+
        3*16*2*sizeof(DigitCounts)+2*sizeof(DigitCounts)+1024+workers*sizeof(U));
    check(memory>fixed+workers*sizeof(Occ),"insufficient PFP naming workspace");
    Map mapped;Map packed_map;Map raw_map;unsigned packed_iw=0;U packed_alphabet=0;
    bool raw_q=false;U raw_len=0;std::array<uint8_t,256> raw_code{};
    if constexpr(ids_level) {
        if(raw_end_byte>=0) {
            raw_q=true;
            check(raw_end_byte<=255,"raw Q unused END byte outside 0..255");
            U L=raw.size();
            check(L>0 && L<(U(1)<<43)-1,"raw Q input must be nonempty and fit row43");
            raw_len=L;n=L+1;bytes=L;packed_iw=1;packed_alphabet=256;
            raw_map.open(raw,L);
            raw_code=raw_q_code_map(raw_map.bytes(),raw_len,U(raw_end_byte));
        } else {
            U file_size=raw.size();
            uint8_t ih[xsacol::HEADER];
            check(xsacol::pread_all(raw.fd,0,ih,xsacol::HEADER),"read lower parse header");
            U im,ik;unsigned iw;
            check(xsacol::parse_ids_header(ih,im,ik,iw),
                  "pfp_parse ids input format: expected XSCIDS01 packed header (legacy u64 tape refused)");
            check(file_size==xsacol::HEADER+im*U(iw) && im && im<(U(1)<<43),"packed lower tape extent");
            n=im;bytes=n*sizeof(U);packed_iw=iw;packed_alphabet=ik;
            // Streaming decode: keep the packed column mapped instead of
            // materialising the whole-N u64 array (8n).
            packed_map.open(raw,file_size);
        }
    } else {
        bytes=raw.size();n=bytes/sizeof(Symbol);
        check(bytes%sizeof(Symbol)==0,"partial input symbol");
        check(n && n < (U(1)<<43),"input must be nonempty and fit row43");
        mapped.open(raw,bytes);
    }
    check(n && n < (U(1)<<43),"input must be nonempty and fit row43");
    Scratch scratch{cap};
    U io_start=proc_io("read_bytes"), io_write_start=proc_io("write_bytes"), maj_start=major_faults();
    std::array<U,256> hist{}; U max_id=0;
    double t0=omp_get_wtime();
    File ends(dir/"occ.ends",true), ids(dir/"parse.u64",true), dict(dir/"typemeta",true);
    const Symbol* text=static_cast<const Symbol*>(mapped.ptr);
    std::vector<DigitCounts> roots(workers);
    U m=0;
    if constexpr(ids_level) {
        if(raw_q) {
            m=scan_cuts_raw(raw_map.bytes(),raw_code,raw_len,workers,ends,hist,max_id,roots);
        } else {
            if(::madvise(packed_map.ptr,packed_map.size,MADV_NORMAL))
                std::fprintf(stderr,"pfp: PFP_ADVISE MADV_NORMAL: %s (continuing)\n",std::strerror(errno));
            m=scan_cuts_packed(packed_map.bytes(),packed_iw,packed_alphabet,n,workers,ends,hist,max_id,roots);
        }
    } else {
        m=scan_cuts(text,n,workers,ends,hist,max_id,roots);
    }
    scratch.take(8*m);
    U cols=m*8+xsacol::HEADER+(ids_level?sizeof(Census):sizeof(hist));
    if(cols+sizeof(Occ)>cap) {
        std::fprintf(stderr,"pfp: naming floor needs %" PRIu64 " scratch bytes: granted=%" PRIu64 "\n",cols+sizeof(Occ),cap);
        fail("insufficient PFP naming scratch");
    }
    scratch.take(cols);reserve(ids,"parse.u64",xsacol::HEADER+m*8);
    if constexpr(!ids_level) {
        check(std::find(hist.begin(),hist.end(),0)!=hist.end(),"all 256 bytes are present: v10 needs an absent END code");
        File(dir/"histogram",true).write(0,hist.data(),sizeof(hist));
    }
    double scan_s=omp_get_wtime()-t0,t=omp_get_wtime();
    if constexpr(!ids_level) if(split) {
        Map cuts,tape; cuts.open(ends,8*m); tape.open(ids,xsacol::HEADER+8*m,true);
        auto* tape_data=reinterpret_cast<U*>(tape.data()+xsacol::HEADER);
        // Discovery and lexical tail refinement no longer walk text or ends
        // in position order. Do not discard their pages behind that walk.
        for(Map* map:{&mapped,&cuts})if(::madvise(map->ptr,map->size,MADV_NORMAL))
            std::fprintf(stderr,"pfp: PFP_ADVISE MADV_NORMAL: %s (continuing)\n",std::strerror(errno));
        const hash_split::Words words{text,static_cast<const U*>(cuts.ptr),n};
        auto result=hash_split::name(words,m,dir,dict,n,tape_data,workers,memory-fixed,scratch);
        unsigned iw=xsacol::col_width(result.k-1);
        pack_resolved_tape(tape_data,tape.data()+xsacol::HEADER,m,iw,workers);
        tape.close();ids.resize(xsacol::HEADER+m*U(iw));
        uint8_t ih[xsacol::HEADER];xsacol::ids_header(ih,m,result.k,iw);
        check(xsacol::pwrite_all(ids.fd,0,ih,xsacol::HEADER),"write parse header");
        cuts.close(); scratch.retire(dir/"occ.ends",ends);
        std::fprintf(stderr,"PFP_PARSE bytes=%lu count_passes=1 trigger_scans=1 occurrences=%lu words=%lu owned_offsets=%lu "
            "naming=hash-split scan_s=%.6f scratch_peak=%lu scratch_final=%lu scratch_over=%lu\n",
            n,m,result.k,result.owned,scan_s,scratch.peak,scratch.live,scratch.over);
        return;
    }
    // The trigger scan counted first digits in contiguous TEXT stripes. Each
    // stripe now appends to its private slice of each root bucket: root scatter
    // and key extraction are the same pass, with no spare occurrence array.
    DigitCounts root_end{};std::vector<U> ord(workers+1);
    U at=0;
    for(unsigned d=0;d<256;++d) {
        for(U lane=0;lane<workers;++lane) {
            U count=roots[lane][d];roots[lane][d]=at;at+=count;ord[lane+1]+=count;
        }
        root_end[d]=at;
    }
    check(at==m,"radix root coverage");
    for(U lane=0;lane<workers;++lane)ord[lane+1]+=ord[lane];
    Map records_map;
    {
        fs::path name=dir/"naming.records";File f(name,true);
        check(!::unlink(name.c_str()),"unlink naming extent");
        scratch.take(m*sizeof(Occ));reserve(f,"naming.records",m*sizeof(Occ));
        records_map.open(f,m*sizeof(Occ),true);
    }
    auto* records=static_cast<Occ*>(records_map.ptr);
    const U root_team=std::min<U>(workers,ROOT_SCATTER_WORKERS);
    #pragma omp parallel for schedule(static) num_threads(int(root_team))
    for(U lane=0;lane<workers;++lane) {
        auto& cursor=roots[lane];
        visit_ends(ends,ord[lane],ord[lane+1],[&](U start,U count,U pos,const U* stop){
            for(U j=0;j<count;++j) {
                Occ x;
                if constexpr(ids_level) {
                    if(raw_q) x=prefix_occurrence_raw(raw_map.bytes(),raw_code,n,pos,stop[j],start+j);
                    else x=prefix_occurrence_packed(packed_map.bytes(),packed_iw,n,pos,stop[j],start+j);
                } else x=prefix_occurrence(text,n,pos,stop[j],start+j);
                pos=stop[j];
                records[cursor[x.k1>>56]++]=x;
            }
        });
    }
    scratch.retire(dir/"occ.ends",ends);
    double root_s=omp_get_wtime()-t;t=omp_get_wtime();
    U arena=memory-fixed;
    U target=std::max<U>(24,std::min(ceildiv(m,8*workers),arena/(sizeof(Occ)*workers)));
    NamingRadix(records,target,workers).sort(root_end,workers);
    double radix_s=omp_get_wtime()-t;t=omp_get_wtime();
    // Equal-count lexical shards, advanced to the end of a prefix tie. In
    // particular one giant residual belongs to one shard, never two writers.
    U parts=std::min(m,4*workers),step=ceildiv(m,workers);
    std::vector<U> cuts(parts+1);cuts.back()=m;
    for(U h=1;h<parts;++h) {
        U i=m*h/parts;
        cuts[h]=std::upper_bound(records+i,records+m,records[i-1],Prefix::before)-records;
    }
    Map tape_map;tape_map.open(ids,xsacol::HEADER+8*m,true);auto* tape=reinterpret_cast<U*>(tape_map.data()+xsacol::HEADER);
    Tails<Symbol> tails{n};U tied_keys=0,tied_occ=0,max_residual=0;
    U volume=0,tail_budget=0,spill_bytes=0;
    U gathered_pages=0,gathered_bytes=0,gathered_occ=0;
    std::vector<SpillOperands> spill_operands;
    std::vector<U> bases(parts+1);
    std::unique_ptr<uint8_t[]> resident;
    File tail_file;Map tail_map;
    if constexpr(ids_level) {
        // S2 bounded/streamed ambiguous tails: a tied prefix group keeps its
        // position-order gather only inside the group, one group at a time,
        // reusing one arena.  Resident tail credit is fixed at 4 GiB; a single
        // group over it spills to one reused extent capped at the declared
        // 24 GB ceiling.  The whole-volume gather that no longer fits the A10
        // scratch cap is gone; only the largest single prefix group is live.
        std::vector<U> part_max(parts,0);
        #pragma omp parallel for schedule(static) num_threads(workers) reduction(+:tied_keys,tied_occ,volume) reduction(max:max_residual,spill_bytes)
        for(U h=0;h<parts;++h) {
            U local=0;
            for(U i=cuts[h];i<cuts[h+1];) {
                U j=i+1;while(j<cuts[h+1] && Prefix::equal(records[i],records[j]))++j;
                bool tied=j-i>1;U tag=((i+1)<<2)|(records[i].k1==~U(0)?UNKEYED:0)|(tied?NEED:0);
                if(tied){++tied_keys;tied_occ+=j-i;max_residual=std::max(max_residual,j-i);}
                U run_bytes=0;
                for(U t=i;t<j;++t) {
                    Occ& x=records[t];x.k1=tag;
                    if(tied) run_bytes+=tails.size(x);
                }
                if(tied && run_bytes){volume+=run_bytes;spill_bytes=std::max(spill_bytes,run_bytes);local=std::max(local,run_bytes);}
                i=j;
            }
            part_max[h]=local;
        }
        U max_run=spill_bytes;
        const U resident_cap=U(4)<<30, ceiling=U(24000000000ULL);
        check(max_run<=ceiling,"ambiguous tail group exceeds declared 24 GB scratch ceiling");
        bool on_disk=max_run>resident_cap;
        spill_bytes=on_disk?max_run:0;
        tail_budget=resident_cap;
        auto gather_ids_tail=[&](const Occ& x,U skip_syms,U sym_count,uint8_t* dst) {
            if(raw_q) gather_tail_symbols_raw(raw_map.bytes(),raw_code,n,x.pos+skip_syms,sym_count,dst);
            else {
                const uint8_t* src=packed_map.bytes()+xsacol::HEADER+(x.pos+skip_syms)*U(packed_iw);
                gather_tail_symbols(src,packed_iw,dst,sym_count);
            }
        };
        if(on_disk) {
            tail_file=File(dir/"ambiguous.tails",true);scratch.take(max_run);reserve(tail_file,"ambiguous.tails",max_run);
            tail_map.open(tail_file,max_run,true);tails.data=tail_map.bytes();
            for(U h=0;h<parts;++h) {
                U words=0;
                for(U i=cuts[h];i<cuts[h+1];) {
                    U j=i+1;
                    if(records[i].k1&NEED) {
                        while(j<cuts[h+1] && records[j].k1==records[i].k1)++j;
                        U off=0;
                        uint8_t* arena_dst=static_cast<uint8_t*>(tail_map.ptr);
                        for(U t=i;t<j;++t) {
                            Occ& x=records[t];U amount=tails.size(x);
                            if(!amount) continue;
                            x.k2=off;
                            U skip_syms=tails.skip_bytes(x.k1)/sizeof(U);
                            U sym_count=amount/sizeof(U);
                            gather_ids_tail(x,skip_syms,sym_count,arena_dst+off);
                            ++gathered_occ;gathered_bytes+=amount;off+=amount;
                        }
                        check(off<=max_run,"ambiguous tail group extent overflow");
                        std::sort(records+i,records+j,[&](const Occ& a,const Occ& b){return tails.before(a,b);});
                    }
                    while(i<j) { U z=i+1;while(z<j && !tails.word(records[i],records[z]))++z; records[i].k2=z-i;++words;i=z; }
                }
                bases[h+1]=words;
            }
        } else {
            // Parallel bounded gather/refine over the same disjoint lexical
            // shards: each lane owns a contiguous shard range and a disjoint
            // slice of one resident allocation whose summed maxima fit the
            // fixed 4 GiB resident tail credit.  The largest lane count that
            // fits is chosen; every group and sort stays exact and independent.
            U lanes=std::min<U>(workers,parts);
            std::vector<U> lane_cap;
            for(;lanes>1;--lanes) {
                lane_cap.assign(lanes,0);
                for(U h=0;h<parts;++h) {
                    U l=h*lanes/parts;
                    lane_cap[l]=std::max(lane_cap[l],part_max[h]);
                }
                U total=0;for(U c:lane_cap)total+=c;
                if(total<=resident_cap)break;
            }
            if(lanes==1) lane_cap.assign(1,max_run);
            U total=0;for(U c:lane_cap)total+=c;
            std::unique_ptr<uint8_t[]> lanes_buf;
            if(total) lanes_buf=std::make_unique_for_overwrite<uint8_t[]>(total);
            std::vector<U> lane_off(lanes+1,0);
            for(U l=0;l<lanes;++l)lane_off[l+1]=lane_off[l]+lane_cap[l];
            #pragma omp parallel for schedule(static,1) num_threads(int(lanes)) reduction(+:gathered_occ,gathered_bytes)
            for(U l=0;l<lanes;++l) {
                Tails<Symbol> lt{n};
                uint8_t* arena_dst=total?lanes_buf.get()+lane_off[l]:nullptr;
                lt.data=arena_dst;
                for(U h=0;h<parts;++h) {
                    if(h*lanes/parts!=l)continue;
                    U words=0;
                    for(U i=cuts[h];i<cuts[h+1];) {
                        U j=i+1;
                        if(records[i].k1&NEED) {
                            while(j<cuts[h+1] && records[j].k1==records[i].k1)++j;
                            U off=0;
                            for(U t=i;t<j;++t) {
                                Occ& x=records[t];U amount=lt.size(x);
                                if(!amount) continue;
                                x.k2=off;
                                U skip_syms=lt.skip_bytes(x.k1)/sizeof(U);
                                U sym_count=amount/sizeof(U);
                                gather_ids_tail(x,skip_syms,sym_count,arena_dst+off);
                                ++gathered_occ;gathered_bytes+=amount;off+=amount;
                            }
                            check(off<=lane_cap[l],"ambiguous tail group extent overflow");
                            std::sort(records+i,records+j,[&](const Occ& a,const Occ& b){return lt.before(a,b);});
                        }
                        while(i<j) { U z=i+1;while(z<j && !lt.word(records[i],records[z]))++z; records[i].k2=z-i;++words;i=z; }
                    }
                    bases[h+1]=words;
                }
            }
            lanes_buf.reset();
        }
        tails.data=nullptr;resident.reset();
        if(on_disk) {tail_map.close();scratch.retire(dir/"ambiguous.tails",tail_file);}
        packed_map.close();raw_map.close();
        raw.drop_cache(0,0,raw_q?"raw input":"packed lower");
    } else {
    // The NEW, zero-filled output tape doubles as the pending-position list:
    // ordinal -> 1 + sorted slot only for records needing actual tail bytes.
    // A bounded lane-by-lane census gives the position gather disjoint, linear
    // tail extents. No second occurrence population or permutation file.
    std::vector<U> extent(workers*workers);
    #pragma omp parallel for schedule(dynamic,1) num_threads(workers) reduction(+:tied_keys,tied_occ) reduction(max:max_residual)
    for(U h=0;h<parts;++h) {
        U* sizes=extent.data()+omp_get_thread_num()*workers;
        for(U i=cuts[h];i<cuts[h+1];) {
            U j=i+1;while(j<cuts[h+1] && Prefix::equal(records[i],records[j]))++j;
            bool tied=j-i>1;U tag=((i+1)<<2)|(records[i].k1==~U(0)?UNKEYED:0)|(tied?NEED:0);
            if(tied){++tied_keys;tied_occ+=j-i;max_residual=std::max(max_residual,j-i);}
            for(;i<j;++i) {
                Occ& x=records[i];x.k1=tag;
                if(U size=tails.size(x)) {tape[x.ordinal]=i+1;sizes[x.ordinal/step]+=size;}
            }
        }
    }
    std::vector<U> offsets(workers+1);
    for(U lane=0;lane<workers;++lane) {
        for(U w=0;w<workers;++w)volume+=extent[w*workers+lane];
        offsets[lane+1]=volume;
    }
    tail_budget=arena/2;bool on_disk=volume>tail_budget;
    spill_operands.assign(on_disk?workers:0,{});
    if(on_disk) {
        tail_file=File(dir/"ambiguous.tails",true);scratch.take(volume);reserve(tail_file,"ambiguous.tails",volume);
        tail_map.open(tail_file,volume,true);tails.data=tail_map.bytes();tails.spill_operands=spill_operands.data();
        spill_bytes=volume;
    } else if(volume) {resident=std::make_unique_for_overwrite<uint8_t[]>(volume);tails.data=resident.get();}
    #pragma omp parallel for schedule(static) num_threads(workers) reduction(+:gathered_pages,gathered_bytes,gathered_occ)
    for(U lane=0;lane<workers;++lane) {
        PositionGather gather{mapped,{}};U off=offsets[lane];
        if(off!=offsets[lane+1])for(U j=lane*step;j<std::min(m,(lane+1)*step);++j)if(tape[j]) {
            Occ& x=records[tape[j]-1];U amount=tails.size(x);x.k2=off;
            gather.copy(sizeof(Symbol)*x.pos+tails.skip_bytes(x.k1),amount,
                (on_disk?static_cast<uint8_t*>(tail_map.ptr):resident.get())+off);off+=amount;
        }
        check(off==offsets[lane+1],"incomplete position gather");
        gathered_pages+=gather.pages;gathered_bytes+=gather.bytes;gathered_occ+=gather.occurrences;
    }
    mapped.close();raw.drop_cache(0,0,"input");
    // Refine ONLY equal-(k1,k2) groups with the existing finite-word comparator
    // and ordinal tie-break. Once compared, a head's tail offset is dead: store
    // its exact multiplicity there for the final parallel reference writers.
    #pragma omp parallel for schedule(dynamic,1) num_threads(workers)
    for(U h=0;h<parts;++h) {
        U words=0;
        for(U i=cuts[h];i<cuts[h+1];) {
            U j=i+1;
            if(records[i].k1&NEED) {
                while(j<cuts[h+1] && records[j].k1==records[i].k1)++j;
                std::sort(records+i,records+j,[&](const Occ& a,const Occ& b){return tails.before(a,b);});
            }
            while(i<j) {
                U z=i+1;while(z<j && !tails.word(records[i],records[z]))++z;
                records[i].k2=z-i;++words;i=z;
            }
        }
        bases[h+1]=words;
    }
    // The head multiplicities have replaced the tail offsets. Do not keep a
    // dead spill (or resident tail arena) live beside the growing reference file.
    tails.data=nullptr;resident.reset();
    if(on_disk) {tail_map.close();scratch.retire(dir/"ambiguous.tails",tail_file);}
    }
    double gather_s=omp_get_wtime()-t;t=omp_get_wtime();
    for(U h=0;h<parts;++h)bases[h+1]+=bases[h];
    U k=bases.back(),owned=0,coverage=0,terms=0,placed=0;
    const unsigned fw=xsacol::col_width(m),sw=xsacol::col_width(n);
    const U meta_size=xsacol::type_size(k,fw,sw);
    scratch.take(meta_size);
    dict.resize(meta_size);
    std::atomic<U> terminal_id{UINT64_MAX};
    #pragma omp parallel for schedule(static) num_threads(workers) reduction(+:owned,coverage,terms,placed)
    for(U h=0;h<parts;++h) {
        U id=bases[h];
        xsacol::ChunkPacker freq{dict.fd,xsacol::HEADER,fw,id,bases[h+1]};
        xsacol::ChunkPacker stride_out{dict.fd,xsacol::type_stride_offset(k,fw),sw,id,bases[h+1]};
        for(U i=cuts[h];i<cuts[h+1];++id) {
            const Occ head=records[i];U count=head.k2;
            freq.put(count);stride_out.put(head.stride);
            owned+=head.stride;coverage+=head.stride*count;
            bool term=tails.terminal(head);terms+=term;if(term)terminal_id.store(id,std::memory_order_relaxed);
            placed+=count;
            U end=i+count;for(;i<end;++i)tape[records[i].ordinal]=id;
        }
        freq.finish();stride_out.finish();check(id==bases[h+1],"incomplete lexical shard");
    }
    // records is no longer read after naming; release the mapping before the
    // final packed-tape rewrite and header writes.
    records_map.close();scratch.live-=m*sizeof(Occ);
    double name_s=omp_get_wtime()-t;
    check(terms==1 && placed==m && coverage==n && terminal_id.load()<k,"PFP naming coverage");
    {
        uint8_t h[xsacol::HEADER];xsacol::type_header(h,k,m,n,terminal_id.load(),fw,sw);
        check(xsacol::pwrite_all(dict.fd,0,h,xsacol::HEADER),"write typemeta header");
    }
    check(dict.size()==meta_size,"typemeta extent");
    unsigned iw=xsacol::col_width(k-1);
    uint8_t* idbytes=tape_map.data()+xsacol::HEADER;
    pack_resolved_tape(tape,idbytes,m,iw,workers);
    tape_map.close();ids.resize(xsacol::HEADER+m*U(iw));
    {
        uint8_t h[xsacol::HEADER];xsacol::ids_header(h,m,k,iw);
        check(xsacol::pwrite_all(ids.fd,0,h,xsacol::HEADER),"write parse header");
    }
    SpillOperands spill_total;
    for(const auto& r:spill_operands) {spill_total.accesses+=r.accesses;spill_total.bytes+=r.bytes;}
    U io_end=proc_io("read_bytes"), io_write_end=proc_io("write_bytes");
    U io=io_end>io_start?io_end-io_start:0, wrote=io_write_end>io_write_start?io_write_end-io_write_start:0;
    std::fprintf(stderr,"PFP_GATHER pages_touched=%" PRIu64 " page_faults_maj=%" PRIu64
        " text_accesses=%" PRIu64 " corpus_sweeps=%u tied_keys=%" PRIu64 " tied_occurrences=%" PRIu64
        " tail_bytes=%" PRIu64 " tail_budget=%" PRIu64 " tail_spill_bytes=%" PRIu64
        " spill_operand_accesses=%" PRIu64 " spill_operand_bytes=%" PRIu64
        " occurrences_gathered=%" PRIu64 " gathered_bytes=%" PRIu64
        " bytes_read_at_start=%" PRIu64 " bytes_read_at_end=%" PRIu64 " bytes_written=%" PRIu64
        " corpus_bytes=%" PRIu64 " amplification=%.3f\n",gathered_pages,major_faults()-maj_start,gathered_pages,2+unsigned(gathered_pages!=0),tied_keys,tied_occ,
        volume,tail_budget,spill_bytes,spill_total.accesses,spill_total.bytes,gathered_occ,gathered_bytes,
        io_start,io_end,wrote,bytes,bytes?double(io)/double(bytes):0.0);
    if constexpr (ids_level) { Census c{n,m,k,owned,max_id}; File(dir/"census",true).write(0,&c,sizeof(c)); }
    std::fprintf(stderr,"%s=%" PRIu64 " count_passes=1 trigger_scans=1 occurrences=%" PRIu64 " words=%" PRIu64
        " owned_offsets=%" PRIu64 " naming=msd_radix record_bytes=%" PRIu64 " target_records=%" PRIu64
        " max_residual=%" PRIu64 " external_merge_passes=0 scan_s=%.6f root_s=%.6f radix_s=%.6f gather_s=%.6f name_s=%.6f"
        " scratch_peak=%" PRIu64 " scratch_final=%" PRIu64 " scratch_over=%" PRIu64 " workers=%" PRIu64 " root_workers=%" PRIu64 "\n",ids_level?"PFP_ID_PARSE symbols":"PFP_PARSE bytes",n,m,k,owned,m*sizeof(Occ),target,max_residual,scan_s,root_s,radix_s,gather_s,name_s,scratch.peak,scratch.live,scratch.over,workers,root_team);
}
} // namespace pfp
int main(int argc,char** argv) try {
    using namespace pfp;
    if((argc>=4 && argc<=6) && std::string_view(argv[1])=="vocab") {
        U grant=argc>=5?number(argv[4]):0;
        U workers=argc==6?number(argv[5]):1;
        materialize_vocab(argv[2],argv[3],grant,false,workers); return 0;
    }
    if((argc==5 || argc==6) && std::string_view(argv[1])=="vocab-buckets") {
        U memory=number(argv[4]); check(memory,"missing bucket vocab workspace");
        U workers=argc==6?number(argv[5]):1;
        materialize_vocab(argv[2],argv[3],memory,true,workers); return 0;
    }
    bool ids=argc==7 && std::string_view(argv[1])=="ids";
    bool ids_raw=argc==8 && std::string_view(argv[1])=="ids-raw";
    bool split=argc==7 && std::string_view(argv[1])=="--naming=hash-split";
    if (ids_raw) {
        U end_byte=number(argv[7]); check(end_byte<=255,"raw Q unused END byte outside 0..255");
        parse<U>(argv[2],argv[3],number(argv[4]),number(argv[5]),number(argv[6]),false,int(end_byte));
        return 0;
    }
    check(argc==6 || ids || split,"usage: pfp_parse [ids|--naming=hash-split] INPUT EMPTY_DIR WORKERS SORT_BYTES SCRATCH_BYTES");
    if (ids) { ++argv; parse<U>(argv[1],argv[2],number(argv[3]),number(argv[4]),number(argv[5])); }
    else { if(split)++argv; parse<uint8_t>(argv[1],argv[2],number(argv[3]),number(argv[4]),number(argv[5]),split); }
    return 0;
} catch (const std::exception& e) { pfp::fail(e.what()); }
