#pragma once
#include "io.hpp"
#include "../shape_residency.hpp"
#include "../rolling/pfp_trigger.hpp"
#include "columns.hpp"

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
        const File& out,U n,U m,U memory,Gather& gather) {
    check(memory>=(2<<20),"bucket vocab needs at least 2 MiB workspace");
    const U window=(memory/8)*5, source_span=window/sizeof(VocabRequest);
    const U sources=ceildiv(n,source_span), max_targets=ceildiv(n+xsa_pfp::width*k,window);
    const U streams=sources+max_targets;
    struct rlimit fds{};
    check(!getrlimit(RLIMIT_NOFILE,&fds) && streams+16<=fds.rlim_cur,"bucket vocab fanout exceeds descriptor limit; increase workspace");
    // Price the buffer and FILE/control state of every live stream, not just
    // the final assembly window. Refuse a too-wide one-level partition.
    check(streams<=(memory/8-(192<<10))/4096,"bucket vocab fanout exceeds workspace; increase workspace");
    U block=std::min<U>(1<<20,memory/4/streams);
    std::vector<VocabBucket> requests(sources);
    const U header=8*(k+1);
    Writer<U,8192> offsets{out,{}};
    U payload=0,occurrences=0,owned=0,terminal_count=0;
    const U stride_base=xsacol::type_stride_offset(k,fw);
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
        auto& dst=requests[p/source_span]; if(!dst.stream) dst.open(dir,block);
        dst.put(&request,sizeof request); payload+=width+overlap;
    }
    check(occurrences==m && owned==n && terminal_count==1,"incomplete vocab references");
    journal_vocab_shape(k,payload,memory,true,xsacol::type_size(k,fw,sw));
    offsets.put(header+payload); offsets.flush();
    check(!posix_fallocate(out.fd,0,header+payload),"reserve vocab extent");

    const U targets=ceildiv(payload,window);
    std::vector<VocabBucket> buckets(targets);
    std::array<uint8_t,64<<10> chunk;
    U end=0,fragments=0;
    for(auto& run:requests) {
        if(!run.stream) continue;
        // Unique representative byte starts: even maximum trigger density
        // in this range cannot exceed the priced resident sort window.
        check(run.bytes<=window,"too many representatives in vocab source range");
        std::vector<VocabRequest> sorted(run.bytes/sizeof(VocabRequest));
        run.rewind(); run.get(sorted.data(),run.bytes); run.close();
        std::sort(sorted.begin(),sorted.end(),[](const auto& a,const auto& b){return a.pos<b.pos;});
        for(auto [p,width,target]:sorted) {
            check(p>=end,"overlapping vocab representatives"); end=p+width;
            U left=width+(end==n?0:xsa_pfp::width);
            while(left) {
                U at=target%window,len=std::min(left,window-at);
                auto& dst=buckets[target/window]; if(!dst.stream) dst.open(dir,block);
                VocabFragment frag{at,len}; dst.put(&frag,sizeof frag); ++fragments;
                left-=len; target+=len;
                while(len) {
                    U take=std::min<U>(len,chunk.size());
                    gather.copy(p,take,chunk.data()); dst.put(chunk.data(),take);
                    p+=take; len-=take;
                }
            }
        }
    }
    for(U b=0;b<targets;++b) {
        auto& src=buckets[b]; U length=std::min(window,payload-b*window),copied=0;
        std::vector<uint8_t> tile(length);
        check(src.stream,"empty vocab target range"); src.rewind();
        for(U consumed=0;consumed<src.bytes;) {
            VocabFragment frag; src.get(&frag,sizeof frag);
            check(frag.length && frag.offset<length && frag.length<=length-frag.offset,"vocab fragment extent");
            src.get(tile.data()+frag.offset,frag.length);
            copied+=frag.length; consumed+=sizeof frag+frag.length;
        }
        check(copied==length,"incomplete vocab target range"); src.close();
        out.write(header+b*window,tile.data(),length);
    }
    check(!fdatasync(out.fd),"sync vocab");
    std::fprintf(stderr,"PFP_VOCAB_BUCKETS k=%" PRIu64 " bytes=%" PRIu64 " source_ranges=%" PRIu64
        " target_ranges=%" PRIu64 " source_pages=%" PRIu64 " source_bytes=%" PRIu64 " fragments=%" PRIu64
        " request_spool=%" PRIu64 " payload_spool=%" PRIu64 " block=%" PRIu64 "\n",
        k,header+payload,sources,targets,gather.pages,gather.bytes,fragments,
        k*sizeof(VocabRequest),payload+fragments*sizeof(VocabFragment),block);
}
} // namespace pfp
