#pragma once
#include "hash_split_radix.hpp"
#include "columns.hpp"
#include "../rolling/pfp_trigger.hpp"

namespace pfp::hash_split {
struct Operands { U calls=0,bytes=0; };
struct Words {
    const uint8_t* raw; const U* ends; U n;
    U start(U i) const {return i?ends[i-1]:0;}
    U size(U i) const {return ends[i]-start(i)+(ends[i]==n?0:xsa_pfp::width);}
    U hash(U i) const {
        U h=1469598103934665603ULL; const auto* p=raw+start(i); U len=size(i);
        for(U j=0;j<len;++j)h=(h^p[j])*1099511628211ULL;
        h=(h^(ends[i]==n))*1099511628211ULL;
        h^=h>>30; h*=0xbf58476d1ce4e5b9ULL; h^=h>>27; h*=0x94d049bb133111ebULL;
        return h^(h>>31);
    }
    Lex prefix(U i,U type) const {
        const auto* p=raw+start(i); U len=size(i),a=0,b=0;
        std::memcpy(&a,p,std::min<U>(8,len));
        if(len>8)std::memcpy(&b,p+8,std::min<U>(8,len-8));
        return {__builtin_bswap64(a),__builtin_bswap64(b),type};
    }
    int compare(U a,U b,U skip,Operands& io) const {
        ++io.calls; U al=size(a),bl=size(b),common=std::min(al,bl);
        if(common>skip) {
            io.bytes+=2*(common-skip); // logical operand bounds, not device traffic
            int c=std::memcmp(raw+start(a)+skip,raw+start(b)+skip,common-skip); if(c)return c;
        }
        return al!=bl?(al<bl?-1:1):int(ends[a]==n)-int(ends[b]==n);
    }
};
struct Type { U hash,rep,count,id; };
static_assert(sizeof(Type)==32);
inline File extent(const fs::path& path,U bytes) {
    File f(path,true); check(!::unlink(path.c_str()),"unlink private hash-split extent");
    if(int e=posix_fallocate(f.fd,0,bytes)) {
        std::fprintf(stderr,"hash-split reserve %s bytes=%lu: %s\n",path.c_str(),bytes,std::strerror(e));
        fail("insufficient hash-split storage");
    }
    return f;
}
// Stream sorted cells in order. Equal-hash runs may cross any number of IO
// chunks, and discovery/reunion must carry their group state over that seam.
template<class F> void each_cell(const File& sorted,U m,std::vector<Cell>& block,F visit) {
    for(U lo=0;lo<m;lo+=block.size()) {
        U k=std::min<U>(block.size(),m-lo); sorted.read(lo*sizeof(Cell),block.data(),k*sizeof(Cell));
        for(U i=0;i<k;++i)visit(block[i]);
    }
}
struct Result { U k,owned; };
// hash_mask is a test seam: production always instantiates the full 64 bits.
template<U hash_mask=~U(0)> Result name(Words words,U m,const fs::path& dir,const File& dict,U n,U* tape,
                                         U workers,U arena,Scratch& scratch) {
    const U bytes=m*sizeof(Cell),io_bytes=std::min(m,chunk_rows)*sizeof(Cell);
    check(arena>=io_bytes+std::min<U>(m,256)*sizeof(Cell),"hash-split chunk workspace floor");
    double t=omp_get_wtime();
    File sorted=extent(dir/"hash-split.sorted",bytes); scratch.take(bytes);
    Transfers placement{},dfs{};
    {
        File spool=extent(dir/"hash-split.spool",bytes); scratch.take(bytes);
        Counts roots{};
        std::vector<Counts> lane(workers);
        {
            std::vector<Cell> buf(io_bytes/sizeof(Cell));
            for(U lo=0;lo<m;lo+=buf.size()) {
                U k=std::min<U>(buf.size(),m-lo);
                #pragma omp parallel for schedule(static) num_threads(workers) if(k>1024)
                for(U i=0;i<k;++i) {
                    U h=words.hash(lo+i)&hash_mask; buf[i]={h,lo+i}; ++lane[omp_get_thread_num()][h>>56];
                }
                spool.write(lo*sizeof(Cell),buf.data(),k*sizeof(Cell));
            }
        }
        for(auto& counts:lane)for(unsigned b=0;b<256;++b)roots[b]+=counts[b];
        U largest=*std::max_element(roots.begin(),roots.end());
        U useful=std::max<U>(largest,256*chunk_rows);
        ChunkRadix radix(sorted,spool,workers,m,std::min(arena,io_bytes+useful*sizeof(Cell)));
        radix.scatter(spool,sorted,{0,m},0,roots); placement=radix.io; radix.io={};
        radix.children(sorted,0,roots,1); dfs=radix.io;
        std::fprintf(stderr,"PFP_HASH_SORT cells=%lu record_bytes=16 tile_bytes=%lu largest_root_bytes=%lu "
            "spool_written=%lu placement_read=%lu placement_written=%lu dfs_read=%lu dfs_written=%lu\n",
            m,radix.pool.size()*sizeof(Cell),largest*sizeof(Cell),bytes,placement.read,placement.written,dfs.read,dfs.written);
        scratch.live-=bytes;
    }
    double a_sec=omp_get_wtime()-t; t=omp_get_wtime();
    std::vector<Cell> buf(io_bytes/sizeof(Cell));
    U limit=std::min(m,(arena-io_bytes)/(sizeof(Type)+sizeof(Lex)));
    auto types=std::make_unique_for_overwrite<Type[]>(limit);
    U read_before=proc_io("read_bytes");
    U k=0,head=0; Operands discover{},tails{},reunion{};
    Cell previous{}; bool have=false;
    each_cell(sorted,m,buf,[&](Cell x) {
        check(x.ordinal<m && (!have || previous.hash<x.hash ||
              (previous.hash==x.hash && previous.ordinal<x.ordinal)),"hash-split cell order");
        if(!have || previous.hash!=x.hash)head=k;
        U r=head;
        while(r<k && words.compare(x.ordinal,types[r].rep,0,discover))++r;
        if(r==k) {
            if(k==limit) {
                std::fprintf(stderr,"PFP_HASH_SPLIT_REFUSED phase=resident_types types_fit=%lu occurrences=%lu arena=%lu\n",limit,m,arena);
                fail("hash-split resident type table exceeds grant");
            }
            types[k++]={x.hash,x.ordinal,0,0};
        }
        ++types[r].count; previous=x; have=true;
    });
    U read_after_discovery=proc_io("read_bytes");
    double discovery_sec=omp_get_wtime()-t; t=omp_get_wtime();
    U owned=0,coverage=0,placed=0,terms=0;
    {
        auto lex=std::make_unique_for_overwrite<Lex[]>(k);
        #pragma omp parallel for schedule(static) num_threads(workers)
        for(U r=0;r<k;++r)lex[r]=words.prefix(types[r].rep,r);
        cycle(lex.get(),k,0,workers);
        // Only equal numeric prefixes reach a source-tail comparison. Short
        // words have zero-padded prefixes; length and terminal still matter.
        for(U i=0,z;i<k;i=z) {
            z=i+1; while(z<k && lex[z].k1==lex[i].k1 && lex[z].k2==lex[i].k2)++z;
            if(z>i+1)std::sort(lex.get()+i,lex.get()+z,[&](Lex a,Lex b) {
                return words.compare(types[a.type].rep,types[b.type].rep,16,tails)<0;
            });
        }
        const unsigned fw=xsacol::col_width(m),sw=xsacol::col_width(n);
        const U meta_size=xsacol::type_size(k,fw,sw);
        dict.resize(meta_size);
        xsacol::ChunkPacker freq{dict.fd,xsacol::HEADER,fw,0,k};
        xsacol::ChunkPacker stride_out{dict.fd,xsacol::type_stride_offset(k,fw),sw,0,k};
        U terminal=UINT64_MAX;
        for(U id=0;id<k;++id) {
            Type& v=types[lex[id].type]; v.id=id;
            U p=words.start(v.rep),stride=words.ends[v.rep]-p;
            if(words.ends[v.rep]==words.n) terminal=id;
            freq.put(v.count); stride_out.put(stride);
            owned+=stride; coverage+=stride*v.count; placed+=v.count;
            terms+=(words.ends[v.rep]==words.n);
        }
        freq.finish(); stride_out.finish();
        check(terminal<k,"hash-split missing terminal type");
        uint8_t h[xsacol::HEADER]; xsacol::type_header(h,k,m,n,terminal,fw,sw);
        check(xsacol::pwrite_all(dict.fd,0,h,xsacol::HEADER),"write hash-split typemeta header");
    }
    check(coverage==words.n && placed==m && terms==1 && dict.size()==xsacol::type_size(k,xsacol::col_width(m),xsacol::col_width(words.n)),"hash-split naming coverage");
    U read_after_lex=proc_io("read_bytes");
    double lex_sec=omp_get_wtime()-t; t=omp_get_wtime();
    U first=0,next=0,remaining=0,collision_groups=0;
    each_cell(sorted,m,buf,[&](Cell x) {
        if(!remaining) {
            first=next;
            while(next<k && types[next].hash==x.hash)remaining+=types[next++].count;
            check(next>first,"hash-split reunion group"); collision_groups+=next-first>1;
        }
        U r=first;
        if(next-first>1)while(r<next && words.compare(x.ordinal,types[r].rep,0,reunion))++r;
        check(r<next && types[r].hash==x.hash,"hash-split unknown representative");
        tape[x.ordinal]=types[r].id; --remaining;
    });
    check(next==k && !remaining,"hash-split reunion coverage"); scratch.live-=bytes;
    std::fprintf(stderr,"PFP_HASH_SPLIT types=%lu colliding_groups=%lu discovery_comparisons=%lu discovery_operand_bytes=%lu "
        "tail_comparisons=%lu tail_operand_bytes=%lu merge_comparisons=%lu merge_operand_bytes=%lu "
        "discovery_proc_read=%lu lexical_proc_read=%lu reunion_proc_read=%lu sort_s=%.6f discovery_s=%.6f lexical_s=%.6f reunion_s=%.6f\n",k,collision_groups,discover.calls,discover.bytes,
        tails.calls,tails.bytes,reunion.calls,reunion.bytes,read_after_discovery-read_before,read_after_lex-read_after_discovery,
        proc_io("read_bytes")-read_after_lex,a_sec,discovery_sec,lex_sec,omp_get_wtime()-t);
    return {k,owned};
}
} // namespace pfp::hash_split
