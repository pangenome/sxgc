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
    FILE* stream=nullptr;
    std::vector<char> buffer;
    U bytes=0;
    VocabBucket()=default;
    VocabBucket(const VocabBucket&)=delete;
    void close() {
        if(stream) check(!std::fclose(std::exchange(stream,nullptr)),"close vocab bucket");
        std::vector<char>().swap(buffer);
    }
    ~VocabBucket() { close(); }
    void open(const fs::path& dir,U block) {
        auto name=(dir/".vocab.XXXXXX").string();
        int fd=::mkstemp(name.data());
        check(fd>=0 && !::unlink(name.c_str()),"open temporary vocab bucket");
        stream=::fdopen(fd,"w+b"); check(stream,"open vocab bucket stream");
        buffer.resize(block);
        check(!std::setvbuf(stream,buffer.data(),_IOFBF,block),"buffer vocab bucket");
    }
    void put(const void* src,U len) {
        check(::fwrite_unlocked(src,1,len,stream)==len,"write vocab bucket"); bytes+=len;
    }
    void rewind() { check(!::fseeko(stream,0,SEEK_SET),"rewind vocab bucket"); }
    void get(void* dst,U len) { check(::fread_unlocked(dst,1,len,stream)==len,"read vocab bucket"); }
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
    const U window=(memory/8)*5, source_span=window/sizeof(VocabRequest);
    const U sources=ceildiv(n,source_span), max_targets=ceildiv(n+xsa_pfp::width*k,window);
    struct rlimit fds{};
    check(!getrlimit(RLIMIT_NOFILE,&fds) && sources+max_targets+16<=fds.rlim_cur,"bucket vocab fanout exceeds descriptor limit; increase workspace");
    // Price the buffer and FILE/control state of every live stream, not just
    // the final assembly window. Refuse a too-wide one-level partition.
    check(sources+max_targets<=(memory/8-(192<<10))/4096,"bucket vocab fanout exceeds workspace; increase workspace");
    const U fd_cap = U(fds.rlim_cur) > 16 ? U(fds.rlim_cur) - 16 : 0;
    const U mem_cap = memory/8 > (192<<10) ? (memory/8 - (192<<10))/4096 : 0;
    const U max_streams = std::min(fd_cap, mem_cap);
    const U max_groups = max_targets && max_streams > sources ? (max_streams - sources)/max_targets : 1;
    U groups = std::min({workers, sources, std::max<U>(1, max_groups)});
    if (groups < 1) groups = 1;
    const U block=std::min<U>(1<<20,memory/4/(sources+groups*max_targets));
    std::vector<VocabBucket> requests(sources);
    const U header=8*(k+1);
    Writer<U,8192> offsets{out,{}};
    U payload=0,occurrences=0,owned=0,terminal_count=0;
    const U stride_base=xsacol::type_stride_offset(k,fw);
    std::vector<U> first_pos(sources,UINT64_MAX),last_pos(sources,UINT64_MAX),last_end(sources,0);
    for(U id=0;id<k;++id) {
        U p=xsacol::load(starts+id*U(start_w),start_w);
        U width=xsacol::load(meta+stride_base+id*U(sw),sw);
        U count=xsacol::load(meta+xsacol::HEADER+id*U(fw),fw);
        check(p<n && width && width<=n-p && count && count<=m-occurrences && width<=(n-owned)/count,"vocab reference");
        U overlap=id==terminal?0:xsa_pfp::width;
        check(overlap<=n-p-width,"vocab word extent");
        occurrences+=count; owned+=width*count; if(id==terminal) terminal_count+=count;
        offsets.put(header+payload);
        VocabRequest request{p,width,payload};
        U si=p/source_span;
        auto& dst=requests[si]; if(!dst.stream) dst.open(dir,block);
        dst.put(&request,sizeof request);
        if(first_pos[si]==UINT64_MAX || p<first_pos[si]) first_pos[si]=p;
        if(last_pos[si]==UINT64_MAX || p>=last_pos[si]) {last_pos[si]=p;last_end[si]=p+width;}
        payload+=width+overlap;
    }
    check(occurrences==m && owned==n && terminal_count==1,"incomplete vocab references");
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
    // A worker group holds one sorted request run at a time; cap the group
    // count so all concurrent runs stay inside a quarter of the grant.
    {
        U max_run=0;
        for(const auto& run:requests) max_run=std::max(max_run,run.bytes);
        if(max_run) groups=std::min(groups,std::max<U>(1,(memory/4)/max_run));
    }
    journal_vocab_shape(k,payload,memory,true,xsacol::type_size(k,fw,sw));
    offsets.put(header+payload); offsets.flush();
    check(!posix_fallocate(out.fd,0,header+payload),"reserve vocab extent");

    const U targets=ceildiv(payload,window);
    // One target window holds the whole payload: write each gathered word into
    // the reserved output mapping instead of spooling and copying it again.
    const bool direct=targets==1 && header+payload<=memory;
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
                auto& run=requests[s];
                if(!run.stream) continue;
                // Unique representative byte starts: even maximum trigger density
                // in this range cannot exceed the priced resident sort window.
                check(run.bytes<=window,"too many representatives in vocab source range");
                std::vector<VocabRequest> sorted(run.bytes/sizeof(VocabRequest));
                run.rewind(); run.get(sorted.data(),run.bytes); run.close();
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
                        auto& dst=buckets[g*targets+target/window]; if(!dst.stream) dst.open(dir,block);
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
            if(!src.stream) continue;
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
    check(!fdatasync(out.fd),"sync vocab");
    std::fprintf(stderr,"PFP_VOCAB_BUCKETS k=%" PRIu64 " bytes=%" PRIu64 " source_ranges=%" PRIu64
        " target_ranges=%" PRIu64 " source_pages=%" PRIu64 " source_bytes=%" PRIu64 " fragments=%" PRIu64
        " request_spool=%" PRIu64 " payload_spool=%" PRIu64 " block=%" PRIu64 " workers=%" PRIu64
        " groups=%" PRIu64 "\n",
        k,header+payload,sources,targets,gather.pages,gather.bytes,fragments.load(),
        k*sizeof(VocabRequest),direct?0:payload+fragments.load()*sizeof(VocabFragment),block,workers,groups);
}
} // namespace pfp
