// One trigger scan. External naming sorts finite phrase occurrences, never
// corpus suffixes. The durable columns are IDs and references. Only ambiguous
// tails that exceed their arena use a temporary byte spill. The ranker consumes
// parse.u64 directly; phrases.ref is its lexical alphabet with exact counts.
#include "pages.hpp"
#include <sys/mman.h>
#include <tuple>
#include <type_traits>
#include "../rolling/pfp_trigger.hpp"
#include <omp.h>
#include <queue>

namespace pfp {
constexpr U W = xsa_pfp::width, BLOCK = 65536, FETCH = 128;
// One phrase occurrence. k1/k2 are the first two eight-byte words of the
// finite window [pos, pos+stride+W) (the first two symbols at an ID level),
// big-endian and zero-padded past the window or past the end of the file. A
// proper prefix therefore compares smaller unless the longer window continues
// with zero bytes, and that tie falls through to the exact comparator. After
// the prefix pass the same two slots hold its ordered group tag and tail offset.
struct Occ { U pos, stride, ordinal, k1, k2; };
static_assert(sizeof(Occ) == 40);

// The source is read-only. Only an oversized ambiguous-tail spill is mapped
// writable; it is populated sequentially and is never a copy of whole pages.
struct Map {
    void* ptr=MAP_FAILED; U size=0;
    Map()=default; Map(const Map&)=delete;
    void close(){ if(ptr!=MAP_FAILED) {munmap(ptr,size); ptr=MAP_FAILED;} }
    ~Map(){close();}
    void open(const File& f,U bytes,bool write=false){ size=bytes; ptr=mmap(nullptr,size,write?PROT_READ|PROT_WRITE:PROT_READ,write?MAP_SHARED:MAP_PRIVATE,f.fd,0); check(ptr!=MAP_FAILED,"map input");
        // Only the corpus has a guaranteed forward access schedule.
        if (!write && ::madvise(ptr,size,MADV_SEQUENTIAL))
            std::fprintf(stderr,"pfp: PFP_ADVISE madvise(MADV_SEQUENTIAL) failed: %s (continuing)\n",std::strerror(errno)); }
    const uint8_t* bytes()const{return (const uint8_t*)ptr;}
};

// Pass one sorts only the two finite-window key words. Equal keys are refined
// with the same byte (or native-symbol) comparison as before, never a hash.
struct Prefix {
    bool before(Occ a,Occ b) const {return std::tie(a.k1,a.k2,a.ordinal)<std::tie(b.k1,b.k2,b.ordinal);}
    static bool equal(Occ a,Occ b) {return a.k1==b.k1 && a.k2==b.k2;}
};
constexpr U NEED=1, UNKEYED=2;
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

// A lane owns window STARTS, not windows contained by its byte range. Read
// through the right edge for the W-1 symbols of lookahead. Only the bitmap
// for this wave is resident, even if every position is a trigger. occ.ends
// omits the implicit start 0 and includes n exactly once.
constexpr U KEY_BLOCK=1024;
struct CutBlock {
    std::array<U,BLOCK/64> bits;
    std::array<U,256> hist{};
    U max_id=0, count=0, out=0;
};
template<class Symbol> U scan_cuts(const Symbol* text,U n,U workers,const File& ends,
                                    std::array<U,256>& hist,U& max_id) {
    constexpr U chunk=BLOCK/sizeof(Symbol);
    U slots=std::min(workers,ceildiv(n,chunk)),m=0;
    std::vector<CutBlock> lane(slots);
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
            const auto& l=lane[t];U lo=wave+t*chunk,hi=std::min(n,lo+chunk);
            Writer<U,KEY_BLOCK> out{ends,{}};out.pos=8*l.out;
            for(U base=lo;base<hi;base+=64) {
                U mask=l.bits[(base-lo)/64];
                while(mask) {out.put(base+std::countr_zero(mask));mask&=mask-1;}
            }
            out.flush();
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
// ID, including its trigger overlap (except the terminal word). Walk the tape
// in occurrence order; only the representative named in phrases.ref requests
// source pages. Destination writes scatter by type, never by occurrence.
void materialize_vocab(const fs::path& path,const fs::path& dir) {
    File raw(path),refs(dir/"phrases.ref"),ids(dir/"parse.u64"),out(dir/"vocab",true);
    U n=raw.size(),k=refs.size()/sizeof(Phrase),m=ids.size()/sizeof(U);
    check(n && n<(U(1)<<43) && k && k<=m && m<=n && refs.size()==k*sizeof(Phrase) && ids.size()==8*m,"vocab geometry");
    Map source,dict,tape;source.open(raw,n);dict.open(refs,refs.size());tape.open(ids,ids.size());
    const Phrase* ref=static_cast<const Phrase*>(dict.ptr);
    const U* parse=static_cast<const U*>(tape.ptr);
    U size=8*(k+1);Writer<U> offsets{out,{}};
    for(U id=0;id<k;++id){auto [p,width,count]=ref[id];
        check(p<n && width && width<=n-p && count,"vocab reference");
        U overlap=width==n-p?0:W;check(overlap<=n-p-width && size<=INT64_MAX-width-overlap,"vocab word extent");
        offsets.put(size);size+=width+overlap;
    }
    offsets.put(size);offsets.flush();
    check(!posix_fallocate(out.fd,0,off_t(size)),"reserve vocab extent");
    Map vocab;vocab.open(out,size,true);auto* dst=static_cast<uint8_t*>(vocab.ptr);
    const U* at=static_cast<const U*>(vocab.ptr);
    PositionGather gather{source,{}};U pos=0;
    for(U j=0;j<m;++j){U id=parse[j];check(id<k,"vocab parse ID");auto [p,width,count]=ref[id];
        check(width<=n-pos,"vocab occurrence extent");
        if(p==pos)gather.copy(p,at[id+1]-at[id],dst+at[id]);
        pos+=width;
    }
    check(pos==n && gather.occurrences==k,"incomplete vocab gather");
    check(!fdatasync(out.fd),"sync vocab");
    std::fprintf(stderr,"PFP_VOCAB_GATHER k=%" PRIu64 " bytes=%" PRIu64 " pages=%" PRIu64 " source_bytes=%" PRIu64 "\n",
        k,size,gather.pages,gather.bytes);
}
// A run is an extent in a single temporary file, or an extent of the resident
// tail of the batch. No file descriptor or resident table per input run.
// `mem_base` is the batch index the memory run starts at, so a merge can read
// the spilled prefix from the file and the resident tail from memory.
struct Cursor {
    const File* file; const Occ* memory; U mem_base,at,end,base=0,fill=0;
    std::vector<Occ> buf;
    Cursor(const File* f,const Occ* mem,U mb,U lo,U hi):file(f),memory(mem),mem_base(mb),at(lo),end(hi),buf(f?FETCH:0) { load(); }
    void load() {
        if (file && at!=end && (!fill || at==base+fill)) {
            fill=std::min(FETCH,end-at); base=at; file->read(at*sizeof(Occ),buf.data(),fill*sizeof(Occ));
        }
    }
    const Occ& value() const { return file ? buf[at-base] : memory[at-mem_base]; }
    bool advance() { ++at; load(); return at<end; }
};
// `file` covers records [lo, file_end); when mem_base < mem_end, the resident
// batch tail [mem_base, mem_end) is merged as one further run. The caller keeps
// every run boundary on the same grid, so no run straddles the two sources.
template<class Comparator,class Emit> void merge(const File* file,U lo,U file_end,const Occ* mem,U mem_base,U mem_end,U stride,Comparator& cmp,Emit emit) {
    std::vector<Cursor> runs; runs.reserve(ceildiv(file_end-lo,stride)+(mem_base<mem_end));
    for (U i=lo;i<file_end;i+=stride) runs.emplace_back(file,nullptr,0,i,std::min(file_end,i+stride));
    if (mem && mem_base<mem_end) runs.emplace_back(nullptr,mem,mem_base,mem_base,mem_end);
    auto after=[&](size_t a,size_t b){ return cmp.before(runs[b].value(),runs[a].value()); };
    std::priority_queue<size_t,std::vector<size_t>,decltype(after)> q(after);
    for (size_t i=0;i<runs.size();++i) q.push(i);
    while (!q.empty()) { auto i=q.top(); q.pop(); emit(runs[i].value()); if (runs[i].advance()) q.push(i); }
}

template<class Symbol> void parse(const fs::path& path,const fs::path& dir,U workers,U memory,U cap) {
    constexpr bool ids_level=std::is_same_v<Symbol,U>;
    File raw(path); U bytes=raw.size(),n=bytes/sizeof(Symbol);
    check(bytes%sizeof(Symbol)==0,"partial input symbol");
    check(n && n < (U(1)<<43),"input must be nonempty and fit row43");
    check(fs::is_directory(dir) && fs::is_empty(dir),"expected fresh empty scratch directory");
    check(workers && workers<=U(omp_get_num_procs()),"invalid worker count");
    // The naming scatter is a random permutation write of the whole ID tape.
    // Size the page slab from the grant (and the tape) instead of a 16 MiB cap:
    // a cap smaller than the tape turns every few records into a pread/pwrite.
    U ip=std::min(ceildiv(8*n,PAGE),memory/(8*sizeof(IdPage)));
    U fan=std::min<U>(32,memory/(8*(FETCH*sizeof(Occ)+128)));
    // memory prices RESIDENT structures only: the page slab, the scan and merge
    // buffers, and the record batch with its sort target. The input mapping is
    // NOT charged here: it is read-only, file-backed page cache that the kernel
    // reclaims, never sort arena. Spilled runs are priced against the scratch
    // cap below, where they are actually written.
    U fixed=(32<<10)+workers*(sizeof(CutBlock)+KEY_BLOCK*8+2*sizeof(Page)+256)+ip*sizeof(IdPage)+fan*(FETCH*sizeof(Occ)+256);
    check(ip && fan>=2 && memory>fixed && (memory-fixed)/sizeof(Occ)/2>=workers,"insufficient PFP naming workspace");
    U span=std::min(ceildiv(n,workers),(memory-fixed)/sizeof(Occ)/workers/2),batch=span*workers;
    Map mapped; mapped.open(raw,bytes);
    std::array<fs::path,2> names{dir/"naming.0",dir/"naming.1"}; int src=0; File spilled;
    Scratch scratch{cap}; U passes=0,sort_calls=0; double sort_s=0,part_s=0,level_s=0,merge_s=0,scan_s=0,name_s=0;
    U io_start=proc_io("read_bytes"), io_write_start=proc_io("write_bytes"), maj_start=major_faults();
    std::array<U,256> hist{}; U max_id=0;
    double t0=omp_get_wtime();
    U keep=0,spilled_rows=0,original_runs=0;
    File ends(dir/"occ.ends",true), ids(dir/"parse.u64",true), dict(dir/"phrases.ref",true);
    const Symbol* text=static_cast<const Symbol*>(mapped.ptr);
    U m=scan_cuts(text,n,workers,ends,hist,max_id); scratch.take(8*m);
    U cols=m*8+(ids_level?sizeof(Census):sizeof(hist));
    if(cols+sizeof(Occ)+sizeof(Phrase)>cap) {
        std::fprintf(stderr,"pfp: naming floor needs %" PRIu64 " scratch bytes: granted=%" PRIu64 "\n",cols+sizeof(Occ)+sizeof(Phrase),cap);
        fail("insufficient PFP naming scratch");
    }
    scratch.take(cols);ids.resize(m*8);
    if constexpr(!ids_level) {
        check(std::find(hist.begin(),hist.end(),0)!=hist.end(),"all 256 bytes are present: v10 needs an absent END code");
        File(dir/"histogram",true).write(0,hist.data(),sizeof(hist));
    }
    scan_s=omp_get_wtime()-t0;
    // Fill resident runs at their known cut ordinals. The two sort arrays are
    // also the output and staging buffers for the final external merge.
    auto ordered_pass=[&](auto& cmp,auto input,auto finish_input,auto emit){
        U capacity=std::min(batch,m),disk_rows=0;
        auto records=std::make_unique_for_overwrite<Occ[]>(capacity);
        auto sorted=std::make_unique_for_overwrite<Occ[]>(capacity);
        auto order=[&](U count){
            double started=omp_get_wtime(); ++sort_calls;
            U parts=std::min<U>(4*workers,count), step=ceildiv(count,parts);
            parts=ceildiv(count,step);
            double mid=omp_get_wtime();
            #pragma omp parallel for schedule(static) num_threads(workers) if(parts>1)
            for (U j=0;j<parts;++j) {
                auto lo=records.get()+j*step;
                std::sort(lo,lo+std::min(step,count-j*step),[&](Occ a,Occ b){return cmp.before(a,b);});
            }
            part_s+=omp_get_wtime()-mid; mid=omp_get_wtime();
            for (U width=step;width<count;width*=2) {
                U pairs=ceildiv(count,2*width);
                #pragma omp parallel for schedule(static) num_threads(workers) if(pairs>1)
                for (U k=0;k<pairs;++k) {
                    U lo=k*2*width, mi=lo+std::min(width,count-lo), hi=mi+std::min(width,count-mi);
                    std::merge(records.get()+lo,records.get()+mi,records.get()+mi,records.get()+hi,sorted.get()+lo,[&](Occ a,Occ b){return cmp.before(a,b);});
                }
                std::swap(records,sorted);
            }
            level_s+=omp_get_wtime()-mid; sort_s+=omp_get_wtime()-started;
        };
        for(U i=0;i<m;i+=batch) {
            U take=std::min(batch,m-i); input(i,take,records.get());
            if(i+take==m) finish_input();
            order(take);
            if(i+take==m) {keep=take;break;}
            if(spilled.fd<0) spilled=File(names[src],true);
            U bytes=take*sizeof(Occ); scratch.take(bytes);
            spilled.write(disk_rows*sizeof(Occ),records.get(),bytes); disk_rows+=take;
        }
        spilled_rows=disk_rows;original_runs=ceildiv(m,batch);
        if(!disk_rows) {emit(records.get(),keep);return;}
        U run=batch;
        double merge_start=omp_get_wtime();
        while (ceildiv(spilled_rows,run)>fan) {
            File dest(names[1-src],true); scratch.take(spilled_rows*sizeof(Occ)); Writer<Occ> out{dest,{}};
            U step=run*fan;
            for (U i=0;i<spilled_rows;i+=step)
                merge(&spilled,i,std::min(spilled_rows,i+step),nullptr,0,0,run,cmp,[&](Occ x){out.put(x);});
            out.flush(); check(out.pos==spilled_rows*sizeof(Occ),"short merge pass"); scratch.retire(names[src],spilled);
            src=1-src; spilled=std::move(dest); run=step; ++passes;
        }
        merge_s+=omp_get_wtime()-merge_start;
        U used=0;
        merge(&spilled,0,disk_rows,records.get(),spilled_rows,m,run,cmp,[&](Occ x){
            sorted[used++]=x;if(used==capacity) {emit(sorted.get(),used);used=0;}
        });
        if(used) emit(sorted.get(),used);
        scratch.retire(names[src],spilled);
    };
    auto prefix_input=[&](U first,U count,Occ* out){
        #pragma omp parallel for schedule(static) num_threads(workers) if(count>KEY_BLOCK)
        for(U i=0;i<count;i+=KEY_BLOCK) {
            visit_ends(ends,first+i,first+std::min(count,i+KEY_BLOCK),[&](U at,U take,U pos,const U* stop){
                for(U j=0;j<take;++j) {out[i+j]=prefix_occurrence(text,n,pos,stop[j],at+j);pos=stop[j];}
            });
        }
    };
    auto plan=std::make_unique<Scatter>(ids,m,std::vector<IdPage>(std::min(ip,ceildiv(8*m,PAGE))));
    Prefix prefix; Tails<Symbol> tails{n};
    U groups=0,tied_keys=0,tied_occ=0,volume=0; Occ prev{}; bool previous_tie=false;
    auto mark=[&](bool tied){
        U tag=(groups<<2)|(prev.k1==~U(0)?UNKEYED:0)|(tied?NEED:0);
        plan->set(prev.ordinal,tag); Occ x=prev;x.k1=tag;volume+=tails.size(x);tied_occ+=tied;
    };
    ordered_pass(prefix,prefix_input,[]{},[&](const Occ* block,U count){
        for(U i=0;i<count;++i) {
            Occ x=block[i];bool same=groups && Prefix::equal(prev,x);
            if(groups) mark(previous_tie || same);
            if(same && !previous_tie) ++tied_keys;
            if(!same) ++groups;
            prev=x;previous_tie=same;
        }
    });
    mark(previous_tie);plan->finish();plan.reset();
    // Rank codes have been scattered to original ordinal, so reading this
    // tape and the ends in lockstep IS the sorted pending-position list. No
    // per-bucket list has to fit: even a dense bucket streams one request at
    // a time. The two sort arrays can shrink to keep the measured tails hot.
    U arena=memory-fixed, min_sort=2*sizeof(Occ)*workers;
    U tail_budget=arena-min_sort;
    bool on_disk=volume>tail_budget;
    std::vector<SpillOperands> spill_operands(on_disk?workers:0);
    if(!on_disk) batch=std::min(batch,(arena-volume)/(2*sizeof(Occ)));
    std::unique_ptr<uint8_t[]> resident;
    File tail_file; Map tail_map;
    if(on_disk) {
        tail_file=File(dir/"ambiguous.tails",true);tail_file.resize(volume);scratch.take(volume);
        tail_map.open(tail_file,volume,true);tails.data=tail_map.bytes();tails.spill_operands=spill_operands.data();
    } else if(volume) {resident=std::make_unique_for_overwrite<uint8_t[]>(volume);tails.data=resident.get();}
    U gathered_pages=0,gathered_bytes=0,gathered_occ=0,offset=0;
    auto gather_input=[&](U first,U count,Occ* out){
        U step=ceildiv(count,workers),parts=ceildiv(count,step);
        std::vector<U> offsets(parts);
        #pragma omp parallel for schedule(static) num_threads(parts) if(parts>1)
        for(U t=0;t<parts;++t) {
            U total=0;
            visit_ends(ends,first+t*step,first+std::min(count,(t+1)*step),[&](U at,U take,U pos,const U* stop){
                std::array<U,KEY_BLOCK> tags;ids.read(8*at,tags.data(),8*take);
                for(U j=0;j<take;++j) {
                    Occ& x=out[at-first+j];x={pos,stop[j]-pos,at+j,tags[j],total};
                    total+=tails.size(x);pos=stop[j];
                }
            });
            offsets[t]=total;
        }
        for(U& extent:offsets) {U base=offset;offset+=extent;extent=base;}
        #pragma omp parallel for schedule(static) num_threads(parts) if(parts>1) reduction(+:gathered_pages,gathered_bytes,gathered_occ)
        for(U t=0;t<parts;++t) {
            PositionGather gather{mapped,{}};
            for(U j=t*step;j<std::min(count,(t+1)*step);++j) {
                Occ& x=out[j];x.k2+=offsets[t];U amount=tails.size(x);
                if(amount) gather.copy(sizeof(Symbol)*x.pos+tails.skip_bytes(x.k1),amount,
                    (on_disk?static_cast<uint8_t*>(tail_map.ptr):resident.get())+x.k2);
            }
            gathered_pages+=gather.pages;gathered_bytes+=gather.bytes;gathered_occ+=gather.occurrences;
        }
    };
    auto finish_gather=[&]{
        check(offset==volume,"incomplete position gather");scratch.retire(dir/"occ.ends",ends);
        mapped.close();raw.drop_cache(0,0,"input");
    };
    Scatter tape{ids,m,std::vector<IdPage>(std::min(ip,ceildiv(8*m,PAGE)))};
    // In a complete slab the page-to-slot map is fixed. Distinct ordinals can
    // then be written concurrently without ever mutating a shared page tag.
    if(tape.complete) for(U j=0;j<tape.pages.size();++j) tape.pages[j].key=j;
    Writer<Phrase> refs{dict,{}}; Occ head{}; U k=0,count=0,owned=0,coverage=0,terms=0,placed=0;
    auto finish_word=[&]{ if (count) { refs.put({head.pos,head.stride,count}); owned+=head.stride; coverage+=head.stride*count; terms+=(head.pos+head.stride==n); } };
    double name_start=omp_get_wtime();
    // Local dictionaries are runs of equal finite words in the lexical merge
    // stream. A seam can split a word any number of times: add its partial
    // counts and keep the earliest ordinal (the sort's last tie-breaker).
    constexpr U slice=4096;
    std::vector<uint16_t> lengths(std::min(m,slice*workers));std::vector<U> bases(workers);
    ordered_pass(tails,gather_input,finish_gather,[&](const Occ* block,U size){
        for(U at=0;at<size;at+=slice*workers) {
            U take=std::min(size-at,slice*workers),parts=ceildiv(take,slice),before=k;const Occ* p=block+at;
            #pragma omp parallel for schedule(static) num_threads(parts) if(parts>1)
            for(U t=0;t<parts;++t) {
                U hi=std::min(take,(t+1)*slice);
                for(U i=t*slice;i<hi;) {
                    U j=i+1;while(j<hi && !tails.word(p[i],p[j])) ++j;
                    lengths[i]=uint16_t(j-i);i=j;
                }
            }
            for(U t=0;t<parts;++t) {
                U lo=t*slice,hi=std::min(take,lo+slice);
                for(U i=lo;i<hi;i+=lengths[i]) {
                    if(i!=lo || !count || tails.word(head,p[i])) {finish_word();head=p[i];++k;count=0;}
                    if(i==lo) bases[t]=k-1;
                    count+=lengths[i];
                }
            }
            // An undersized slab evicts/reloads pages, so the bounded scatter
            // remains ordered there. It uses the very same lexical ID bases.
            #pragma omp parallel for schedule(static) num_threads(parts) if(parts>1 && tape.complete)
            for(U t=0;t<parts;++t) {
                U id=bases[t];
                for(U i=t*slice;i<std::min(take,(t+1)*slice);++id) {
                    U end=i+lengths[i];for(;i<end;++i) tape.set(p[i].ordinal,id);
                }
            }
            scratch.take((k-before)*sizeof(Phrase));placed+=take;
        }
    });
    finish_word(); refs.flush(); tape.finish();
    name_s=omp_get_wtime()-name_start;
    check(terms==1 && placed==m && coverage==n && refs.pos==k*sizeof(Phrase),"PFP naming coverage");
    if(on_disk) {tail_map.close();scratch.retire(dir/"ambiguous.tails",tail_file);}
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
        volume,tail_budget,on_disk?volume:0,spill_total.accesses,spill_total.bytes,gathered_occ,gathered_bytes,
        io_start,io_end,wrote,bytes,bytes?double(io)/double(bytes):0.0);
    if constexpr (ids_level) { Census c{n,m,k,owned,max_id}; File(dir/"census",true).write(0,&c,sizeof(c)); }
    std::fprintf(stderr,"%s=%" PRIu64 " count_passes=1 trigger_scans=1 occurrences=%" PRIu64 " words=%" PRIu64
        " owned_offsets=%" PRIu64 " initial_phrase_runs=%" PRIu64 " external_merge_passes=%" PRIu64
        " resident_occurrences=%" PRIu64 " spilled_occurrences=%" PRIu64
        " sort_calls=%" PRIu64 " scan_s=%.6f sort_s=%.6f(part=%.6f level=%.6f) merge_s=%.6f name_s=%.6f"
        " scratch_peak=%" PRIu64 " scratch_final=%" PRIu64 " scratch_over=%" PRIu64 "\n",ids_level?"PFP_ID_PARSE symbols":"PFP_PARSE bytes",n,m,k,owned,original_runs,passes,keep,spilled_rows,sort_calls,scan_s,sort_s,part_s,level_s,merge_s,name_s,scratch.peak,scratch.live,scratch.over);
}
} // namespace pfp
int main(int argc,char** argv) try {
    using namespace pfp;
    if(argc==4 && std::string_view(argv[1])=="vocab") { materialize_vocab(argv[2],argv[3]); return 0; }
    bool ids=argc==7 && std::string_view(argv[1])=="ids";
    check(argc==6 || ids,"usage: pfp_parse [ids] INPUT EMPTY_DIR WORKERS SORT_BYTES SCRATCH_BYTES");
    if (ids) { ++argv; parse<U>(argv[1],argv[2],number(argv[3]),number(argv[4]),number(argv[5])); }
    else parse<uint8_t>(argv[1],argv[2],number(argv[3]),number(argv[4]),number(argv[5]));
    return 0;
} catch (const std::exception& e) { pfp::fail(e.what()); }
