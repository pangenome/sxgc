#pragma once
#include "io.hpp"
#include "../shape_residency.hpp"
#include "../rolling/pfp_trigger.hpp"
#include "columns.hpp"
#include <atomic>
#include <omp.h>

namespace pfp {
// Each spool is one forward writer followed by one forward reader. Unlink on
// open: an interrupted materialization never leaves bucket names to adopt.
struct VocabBucket {
    // One explicit forward buffer over a raw descriptor replaces stdio's
    // per-record fwrite_unlocked call: at 100 GB the request spool is billions
    // of 24-byte puts, and the stage already prices this exact block.
    int fd=-1;
    std::vector<char> buffer;
    U bytes=0,used=0,written=0,read_at=0,read_pos=0,read_len=0;
    VocabBucket()=default;
    VocabBucket(const VocabBucket&)=delete;
    bool is_open() const { return fd>=0; }
    void flush() {
        if(used) {
            check(xsacol::pwrite_all(fd,written,buffer.data(),used),"write vocab bucket");
            written+=used; used=0;
        }
    }
    void close() {
        if(fd>=0) { flush(); check(!::close(fd),"close vocab bucket"); fd=-1; }
        std::vector<char>().swap(buffer);
    }
    ~VocabBucket() { close(); }
    void open(const fs::path& dir,U block) {
        auto name=(dir/".vocab.XXXXXX").string();
        int raw=::mkstemp(name.data());
        check(raw>=0 && !::unlink(name.c_str()),"open temporary vocab bucket");
        fd=raw; bytes=used=written=read_at=read_pos=read_len=0;
        buffer.resize(block);
    }
    void put(const void* src,U len) {
        const char* p=static_cast<const char*>(src);
        bytes+=len;
        while(len) {
            if(used==buffer.size()) flush();
            U take=std::min<U>(len,buffer.size()-used);
            std::memcpy(buffer.data()+used,p,take);
            used+=take; p+=take; len-=take;
        }
    }
    void rewind() { flush(); read_at=0; read_pos=read_len=0; }
    void get(void* dst,U len) {
        char* out=static_cast<char*>(dst);
        while(len) {
            if(read_pos<read_len) {
                U take=std::min<U>(len,read_len-read_pos);
                std::memcpy(out,buffer.data()+read_pos,take);
                out+=take; read_pos+=take; len-=take;
                continue;
            }
            U avail=bytes-read_at;
            if(len>=buffer.size() || len>=avail) {
                check(len<=avail && xsacol::pread_all(fd,read_at,out,len),"read vocab bucket");
                read_at+=len; read_len=read_pos=0;
                return;
            }
            U take=std::min<U>(buffer.size(),avail);
            check(take && xsacol::pread_all(fd,read_at,buffer.data(),take),"read vocab bucket");
            read_at+=take; read_len=take; read_pos=0;
        }
    }
};

struct VocabRequest { U pos, stride, target; }; // target relative to payload start
struct VocabFragment { U offset, length; };     // offset relative to destination range
static_assert(sizeof(VocabRequest)==24 && sizeof(VocabFragment)==16);

// Lower bound: at least one tag per word. Splits across windows add tags.
// Requests alone equal the refs extent; the tags cost >= the offset header.
inline void journal_vocab_shape(U k,U payload,U grant,bool forced_buckets,U meta_bytes=0) {
    const U requests=k*sizeof(VocabRequest), tagged=payload+k*sizeof(VocabFragment);
    const U resident=meta_bytes+8*(k+1)+payload, sequential=requests+tagged;
    const U margin=grant-shape_residency::usable(grant);
    auto shape=shape_residency::choose(resident,grant,margin,forced_buckets ? std::optional<bool>(true) : std::nullopt);
    if (!forced_buckets && shape.buckets && sequential>=resident)
        shape={false,"sequential_footprint_exceeds_resident"};
    shape_residency::journal("vocab",shape,resident,grant,margin,sequential,
        "request_bytes="+std::to_string(requests)+" tagged_payload_min="+std::to_string(tagged));
}

template<class Gather> void materialize_bucket_vocab(const fs::path& dir,const uint8_t* starts,unsigned start_w,
        const uint8_t* meta,U k,unsigned fw,unsigned sw,U terminal,
        const File& out,U n,U m,U memory,Gather& gather,U workers) {
    check(workers && workers<=U(omp_get_num_procs()),"invalid vocab worker count");
    check(memory>=(2<<20),"bucket vocab needs at least 2 MiB workspace");
    const U window=(memory/8)*5, max_targets=ceildiv(n+xsa_pfp::width*k,window);
    struct rlimit fds{};
    const U mem_span=std::max<U>(1,window/sizeof(VocabRequest));
    const U base_sources=ceildiv(n,mem_span);
    check(!getrlimit(RLIMIT_NOFILE,&fds) && base_sources+max_targets+16<=fds.rlim_cur,"bucket vocab fanout exceeds descriptor limit; increase workspace");
    // Price the buffer and FILE/control state of every live stream, not just
    // the final assembly window. Refuse a too-wide one-level partition.
    check(base_sources+max_targets<=(memory/8-(192<<10))/4096,"bucket vocab fanout exceeds workspace; increase workspace");
    const U fd_cap = U(fds.rlim_cur) > 16 ? U(fds.rlim_cur) - 16 : 0;
    const U mem_cap = memory/8 > (192<<10) ? (memory/8 - (192<<10))/4096 : 0;
    const U max_streams = std::min(fd_cap, mem_cap);
    // One source range per worker (within the priced stream/extent budget) so a
    // single target window still gives its sort/gather the whole team, not one
    // lane. Memory-sized spans stay the upper bound when a tight grant needs
    // more than one range per worker.
    const U max_sources = max_streams > max_targets ? max_streams - max_targets : base_sources;
    const U wanted = std::min<U>(workers, std::max<U>(1, n));
    const U source_span = std::max<U>(1, ceildiv(n, std::min(std::max(base_sources, wanted), max_sources)));
    const U sources = ceildiv(n, source_span);
    const U max_groups = max_targets && max_streams > sources ? (max_streams - sources)/max_targets : 1;
    U groups = std::min({workers, sources, std::max<U>(1, max_groups)});
    if (groups < 1) groups = 1;
    const U header=8*(k+1);
    const U stride_base=xsacol::type_stride_offset(k,fw);
    // Phase A (type offsets + request spool) is a per-type prefix scan. Split
    // the type IDs into contiguous chunks so it runs on the team: chunk totals
    // give the exact global offset prefix, and each chunk writes its own
    // disjoint offsets slice and its own per-source request runs.
    const U reserve_streams=std::min<U>(max_streams,U(groups)*max_targets);
    const U room_streams=max_streams>reserve_streams?max_streams-reserve_streams:0;
    const U parts=std::max<U>(1,std::min({workers,k,room_streams/sources}));
    const U step=ceildiv(k,parts);
    const U chunks=ceildiv(k,step);
    std::vector<U> chunk_occ(chunks),chunk_owned(chunks),chunk_term(chunks),chunk_payload(chunks);
    std::vector<U> source_counts(chunks*sources,0);
    #pragma omp parallel for schedule(static) num_threads(chunks) if(chunks>1)
    for(U c=0;c<chunks;++c) {
        U lo=c*step,hi=std::min(k,lo+step),occ=0,owned=0,term=0,added=0;
        U* counts_row=source_counts.data()+c*sources;
        for(U id=lo;id<hi;++id) {
            U p=xsacol::load(starts+id*U(start_w),start_w);
            U width=xsacol::load(meta+stride_base+id*U(sw),sw);
            U count=xsacol::load(meta+xsacol::HEADER+id*U(fw),fw);
            check(p<n && width && width<=n-p && count && count<=m-occ && width<=(n-owned)/count,"vocab reference");
            U overlap=id==terminal?0:xsa_pfp::width;
            check(overlap<=n-p-width,"vocab word extent");
            if(id==terminal) term+=count;
            occ+=count; owned+=width*count; added+=width+overlap;
            ++counts_row[p/source_span];
        }
        chunk_occ[c]=occ; chunk_owned[c]=owned; chunk_term[c]=term; chunk_payload[c]=added;
    }
    U occurrences=0,owned=0,terminal_count=0;
    std::vector<U> prefix(chunks+1,0);
    for(U c=0;c<chunks;++c) {
        check(chunk_occ[c]<=m-occurrences && chunk_owned[c]<=n-owned && chunk_payload[c]<=UINT64_MAX-prefix[c],"incomplete vocab references");
        occurrences+=chunk_occ[c]; owned+=chunk_owned[c]; terminal_count+=chunk_term[c];
        prefix[c+1]=prefix[c]+chunk_payload[c];
    }
    check(occurrences==m && owned==n && terminal_count==1,"incomplete vocab references");
    const U payload=prefix[chunks];
    // A worker group holds one sorted request run at a time; cap the group
    // count so all concurrent runs stay inside a quarter of the grant.
    {
        U max_run=0;
        for(U s=0;s<sources;++s) {
            U total=0;
            for(U c=0;c<chunks;++c) total+=source_counts[c*sources+s]*sizeof(VocabRequest);
            max_run=std::max(max_run,total);
        }
        if(max_run) groups=std::min(groups,std::max<U>(1,(memory/4)/max_run));
    }
    journal_vocab_shape(k,payload,memory,true,xsacol::type_size(k,fw,sw));
    check(!posix_fallocate(out.fd,0,header+payload),"reserve vocab extent");

    const U targets=ceildiv(payload,window);
    // One target window holds the whole payload: write each gathered word into
    // the reserved output mapping instead of spooling and copying it again.
    const bool direct=targets==1 && header+payload<=memory;
    const U streams=chunks*sources+(direct?0:groups*targets);
    check(streams+16<=fd_cap,"bucket vocab fanout exceeds descriptor limit; increase workspace");
    check(streams<=mem_cap,"bucket vocab fanout exceeds workspace; increase workspace");
    const U block=std::min<U>(1<<20,memory/4/std::max<U>(1,streams));
    std::vector<VocabBucket> requests(chunks*sources);
    std::vector<U> first_at(chunks*sources,UINT64_MAX),last_at(chunks*sources,UINT64_MAX),lastend_at(chunks*sources,0);
    #pragma omp parallel num_threads(chunks) if(chunks>1)
    {
        std::vector<U> offbuf;
        #pragma omp for schedule(static)
        for(U c=0;c<chunks;++c) {
            U lo=c*step,hi=std::min(k,lo+step),at=prefix[c];
            offbuf.resize(hi>lo?hi-lo:0);
            for(U id=lo;id<hi;++id) {
                U p=xsacol::load(starts+id*U(start_w),start_w);
                U width=xsacol::load(meta+stride_base+id*U(sw),sw);
                U overlap=id==terminal?0:xsa_pfp::width;
                offbuf[id-lo]=header+at;
                VocabRequest request{p,width,at};
                U si=p/source_span,slot=c*sources+si;
                auto& dst=requests[slot];
                if(!dst.is_open()) dst.open(dir,block);
                dst.put(&request,sizeof request);
                if(first_at[slot]==UINT64_MAX || p<first_at[slot]) first_at[slot]=p;
                if(last_at[slot]==UINT64_MAX || p>=last_at[slot]) {last_at[slot]=p;lastend_at[slot]=p+width;}
                at+=width+overlap;
            }
            check(at==prefix[c+1],"incomplete vocab references");
            if(hi>lo) out.write(8*lo,offbuf.data(),8*(hi-lo));
        }
    }
    {
        U sentinel=header+payload;
        out.write(8*k,&sentinel,8);
    }
    std::vector<U> first_pos(sources,UINT64_MAX),last_pos(sources,UINT64_MAX),last_end(sources,0);
    for(U s=0;s<sources;++s) {
        U fp=UINT64_MAX,lp=UINT64_MAX,le=0;
        for(U c=0;c<chunks;++c) {
            U cf=first_at[c*sources+s],cl=last_at[c*sources+s],ce=lastend_at[c*sources+s];
            if(cf!=UINT64_MAX && cf<fp) fp=cf;
            if(cl!=UINT64_MAX && (lp==UINT64_MAX || cl>=lp)) {lp=cl;le=ce;}
        }
        first_pos[s]=fp;last_pos[s]=lp;last_end[s]=le;
    }
    // Source ranges partition representative starts, so their sorted
    // concatenation is the global order. Validate the seam between ranges up
    // front: the worker groups below then only need the intra-range check.
    {
        U end=0;
        for(U s=0;s<sources;++s) if(first_pos[s]!=UINT64_MAX) {
            check(first_pos[s]>=end,"overlapping vocab representatives");
            end=last_end[s];
        }
    }

    std::vector<VocabBucket> buckets(direct?0:groups*targets);
    uint8_t* outmap=nullptr;
    if(direct){
        outmap=static_cast<uint8_t*>(::mmap(nullptr,header+payload,PROT_READ|PROT_WRITE,MAP_SHARED,out.fd,0));
        check(outmap!=MAP_FAILED,"map vocab output");
    }
    std::atomic<U> fragments{0},pages{0},bytes{0},occ{0},covered{0};
    #pragma omp parallel num_threads(int(groups)) if(groups>1)
    {
        Gather local=gather;
        U group_fragments=0,group_covered=0;
        std::array<uint8_t,64<<10> chunk;
        #pragma omp for schedule(dynamic,1)
        for(U g=0;g<groups;++g) {
            for(U s=g;s<sources;s+=groups) {
                // Each id chunk appended its own run for this source; their
                // concatenation is the source's complete request set.
                U run_bytes=0;
                for(U c=0;c<chunks;++c) {
                    auto& part=requests[c*sources+s];
                    if(!part.is_open()) continue;
                    check(part.bytes<=window-run_bytes,"too many representatives in vocab source range");
                    run_bytes+=part.bytes;
                }
                if(!run_bytes) continue;
                // Unique representative byte starts: even maximum trigger density
                // in this range cannot exceed the priced resident sort window.
                check(run_bytes<=window,"too many representatives in vocab source range");
                std::vector<VocabRequest> sorted(run_bytes/sizeof(VocabRequest));
                U filled=0;
                for(U c=0;c<chunks;++c) {
                    auto& part=requests[c*sources+s];
                    if(!part.is_open()) continue;
                    part.rewind(); part.get(reinterpret_cast<uint8_t*>(sorted.data())+filled,part.bytes);
                    filled+=part.bytes; part.close();
                }
                check(filled==run_bytes,"vocab request extent");
                std::sort(sorted.begin(),sorted.end(),[](const auto& a,const auto& b){return a.pos<b.pos;});
                U end=0;
                for(auto [p,width,target]:sorted) {
                    check(p>=end,"overlapping vocab representatives"); end=p+width;
                    U left=width+(end==n?0:xsa_pfp::width);
                    if(direct){
                        check(target<=payload && left<=payload-target,"vocab target extent");
                        U at=target;
                        while(left) {
                            U take=std::min<U>(left,chunk.size());
                            local.copy(p,take,outmap+header+at);
                            p+=take; at+=take; left-=take;
                        }
                        ++group_fragments; group_covered+=width+(end==n?0:xsa_pfp::width);
                    } else while(left) {
                        U at=target%window,len=std::min(left,window-at);
                        auto& dst=buckets[g*targets+target/window]; if(!dst.is_open()) dst.open(dir,block);
                        VocabFragment frag{at,len}; dst.put(&frag,sizeof frag); ++group_fragments;
                        left-=len; target+=len;
                        while(len) {
                            U take=std::min<U>(len,chunk.size());
                            local.copy(p,take,chunk.data()); dst.put(chunk.data(),take);
                            p+=take; len-=take;
                        }
                    }
                }
            }
        }
        fragments.fetch_add(group_fragments,std::memory_order_relaxed);
        covered.fetch_add(group_covered,std::memory_order_relaxed);
        pages.fetch_add(local.pages,std::memory_order_relaxed);
        bytes.fetch_add(local.bytes,std::memory_order_relaxed);
        occ.fetch_add(local.occurrences,std::memory_order_relaxed);
    }
    gather.pages+=pages.load(); gather.bytes+=bytes.load(); gather.occurrences+=occ.load();
    if(direct){
        check(covered.load()==payload,"incomplete vocab target range");
        check(!::munmap(outmap,header+payload),"unmap vocab output");
    }
    for(U b=0;!direct && b<targets;++b) {
        U length=std::min(window,payload-b*window),copied=0;
        std::vector<uint8_t> tile(length);
        for(U g=0;g<groups;++g) {
            auto& src=buckets[g*targets+b];
            if(!src.is_open()) continue;
            src.rewind();
            for(U consumed=0;consumed<src.bytes;) {
                VocabFragment frag; src.get(&frag,sizeof frag);
                check(frag.length && frag.offset<length && frag.length<=length-frag.offset,"vocab fragment extent");
                src.get(tile.data()+frag.offset,frag.length);
                copied+=frag.length; consumed+=sizeof frag+frag.length;
            }
            src.close();
        }
        check(copied==length,"incomplete vocab target range");
        out.write(header+b*window,tile.data(),length);
    }
    std::fprintf(stderr,"PFP_VOCAB_BUCKETS k=%" PRIu64 " bytes=%" PRIu64 " source_ranges=%" PRIu64
        " target_ranges=%" PRIu64 " source_pages=%" PRIu64 " source_bytes=%" PRIu64 " fragments=%" PRIu64
        " request_spool=%" PRIu64 " payload_spool=%" PRIu64 " block=%" PRIu64 " workers=%" PRIu64
        " groups=%" PRIu64 "\n",
        k,header+payload,sources,targets,gather.pages,gather.bytes,fragments.load(),
        k*sizeof(VocabRequest),direct?0:payload+fragments.load()*sizeof(VocabFragment),block,workers,groups);
}
} // namespace pfp
