// Qualification only. Row43 on stdin; no resume, band products, or row spool.
#define XSA_ROW_LIBRARY
#include "xsa_finish.cpp"

namespace probe {
using U = uint64_t;
// Append in final column order. Each nonempty scratch column is drained once.
struct Column {
    FILE* file = nullptr;
    U bytes = 0;
    Column() = default;
    Column(const Column&) = delete;
    ~Column() { if (file) fclose(file); }
    void add(const void* p, size_t n) {
        if (!file) { file = tmpfile(); pf_check(file != nullptr,"create column"); }
        pf_check(fwrite(p,1,n,file)==n,"append column"); bytes += n;
    }
    void word(U v) { add(&v,8); }
    template<class Emit> void drain(Emit emit) {
        if (!file) return;
        pf_check(!fseek(file,0,SEEK_SET),"rewind column");
        std::array<uint8_t,65536> buf;
        for (U i=0; i<bytes;) {
            size_t z=std::min<U>(buf.size(),bytes-i);
            pf_check(fread(buf.data(),1,z,file)==z,"drain column"); emit(buf.data(),z); i+=z;
        }
        pf_check(!fclose(file),"retire column"); file=nullptr;
    }
    void write(ContainerOut& out) { drain([&](const void* p,size_t z){out.write(p,z);}); }
};

// Delay one still-open m13 sample per symbol, not a random write to its stride.
struct Samples {
    struct Symbol { U occ=0, cum=0, lastRun=0, lastOcc=0, lastCum=0, samples=0; Column l2, entries; };
    std::array<Symbol,256> sym;
    Column anchors, starts, coarse;
    U rows=0, runs=0;
    static void close(Symbol& s) {
        if (!s.samples) return;
        const U record[]={s.lastCum,s.lastRun,s.occ-s.lastOcc}; s.entries.add(record,sizeof record);
    }
    void observe(const NRun& r, unsigned stride) {
        if (!(runs%(1ull<<stride))) anchors.word(r.t);
        if (!(runs%PF_RUNSTART_STRIDE)) starts.word(rows);
        if (!(runs%PF_RUNSTART_L2)) coarse.word(rows);
        auto& s=sym[r.c];
        if (!(s.occ%PF_RUNDIR_OCC) || runs-s.lastRun>=PF_RUNDIR_GAP) {
            close(s);
            if (!(s.samples%PF_RUNDIR_L2)) { s.l2.word(s.cum); s.l2.word(runs); }
            s.lastCum=s.cum; s.lastRun=runs; s.lastOcc=s.occ; ++s.samples;
        }
        ++s.occ; s.cum+=r.len; ++runs; rows+=r.len;
    }
    void write(ContainerOut& out,unsigned stride) {
        out.begin(11,111,anchors.bytes/8); out.num(stride); out.num(anchors.bytes/8); anchors.write(out);
        out.begin(12,112,starts.bytes/8);
        for (U v:std::array<U,8>{PF_RUNSTART_STRIDE,starts.bytes/8,runs,rows,PF_RUNSTART_L2,coarse.bytes/8,64,64+coarse.bytes}) out.num(v);
        coarse.write(out); starts.write(out);
        U total=0,l2off=72+8*(256+257),entoff=l2off;
        for (auto& s:sym) { close(s); total+=s.samples; entoff+=s.l2.bytes; }
        out.begin(13,115,total);
        for (U v:std::array<U,9>{PF_RUNDIR_OCC,PF_RUNDIR_GAP,256,PF_RUNDIR_L2,total,rows,runs,entoff,l2off}) out.num(v);
        for (auto& s:sym) out.num(s.samples);
        U off=0; out.num(off); for (auto& s:sym) { off+=s.samples; out.num(off); }
        for (auto& s:sym) s.l2.write(out);
        for (auto& s:sym) s.entries.write(out);
    }
};

// XSEP gives two monotone cursors: start deltas and their sparse check anchors.
static void docs(ContainerOut& out,const char* path,U text) {
    std::ifstream delta(path,std::ios::binary), anchor(path,std::ios::binary);
    auto read=[](std::istream& in,unsigned bytes) { U v=0; pf_check(bool(in.read((char*)&v,bytes)),"short XSEP"); return v; };
    pf_check(read(delta,4)==0x50455358 && read(delta,4)==1,"XSEP version"); read(delta,4);
    U grid=read(delta,4), count=read(delta,8), extent=read(delta,8), k=read(delta,8);
    pf_check(read(delta,8)==0 && grid && count && count<=UINT32_MAX && extent>=text && k==(count+grid-1)/grid &&
             std::filesystem::file_size(path)==48+count*4+k*8,"XSEP extent");
    anchor.seekg(48+count*4); U p=0, n=0;
    Column samples, offsets, gaps;
    for (U i=0;i<count;++i) {
        U gap=read(delta,4); pf_check((i==0)==(gap==0) && gap<extent-p,"invalid document start"); p+=gap;
        if (!(i%grid)) pf_check(read(anchor,8)==p,"XSEP anchor");
        if (p>=text) break;
        if (!(i%64)) {
            samples.word(p); pf_check(gaps.bytes<=UINT32_MAX,"m15 gap offset"); uint32_t off=gaps.bytes; offsets.add(&off,4);
        }
        do { uint8_t b=(gap&127)|(gap>=128?128:0); gaps.add(&b,1); gap>>=7; } while (gap);
        ++n;
    }
    out.begin(15,15,n); out.write("XDOCST01",8); out.num(1,4); out.num(64,4);
    out.num(n); out.num(text); out.num(samples.bytes/8); out.num(gaps.bytes);
    samples.write(out); offsets.write(out); gaps.write(out);
    U zero=0; out.write(&zero,(-out.ms.back().bytes)&7);
}

struct Chi {
    WitnessBuckets buckets;
    // Sort each bounded packet of witness events before range routing. No local
    // dedup: the global distinct count must equal the number the sweep fired.
    std::array<U,8192> chunk;
    size_t used=0;
    explicit Chi(const std::string& prefix,U n):buckets(prefix,0,n,chi_witness::bucket_count(n)) {}
    void flush() {
        std::sort(chunk.begin(),chunk.begin()+used);
        for (size_t i=0;i<used;++i) buckets.add(chunk[i]);
        used=0;
    }
    void add(U p) { pf_check(p<buckets.width,"witness position"); chunk[used++]=p; if (used==chunk.size()) flush(); }
    void write(ContainerOut& out,U n,U count) {
        flush(); unsigned l=count?unsigned(std::log2(double(n+1)/double(count))):0;
        U bits=count?(n>>l)+count+1:0; out.begin(5,105,count); out.num(l); out.num(count*l); out.num(bits);
        BitsOut low,high; high.fd=chi_temp(buckets.prefix);
        U i=0,prev=0;
        auto drain=[&] { out.write(low.mem.data(),low.mem.size()); low.mem.clear(); };
        auto encode=[&](const U* positions,size_t size) {
            for (size_t j=0;j<size;++j) {
                U p=positions[j], mark=(p>>l)+i;
                pf_check(p<n && (!i || p>prev) && mark<bits,"EF order"); ++i; prev=p;
                low.lsb(p,l); if (low.mem.size()>=65536) drain(); high.putzeros(mark-high.bitPos); high.bit(1);
            }
        };
        pf_check(buckets.drain_sorted(encode,1u<<17)==count && i==count,"duplicate or missing witnesses");
        low.pad(); drain(); high.putzeros(bits-high.bitPos); high.pad(); high.copyTo(out);
    }
};
} // namespace probe

int main(int argc,char** argv) {
    using namespace probe;
    pf_check(argc==7,"emit HIST XSEP M20 SCRATCH_PREFIX OUT PACKET_ROWS");
    const auto packet=strtoul(argv[6],nullptr,10); pf_check(packet>=1 && packet<=65536,"packet extent");
    rowfinish::CorpusCodes codes(argv[1]); const U n=codes.n; const unsigned stride=pf_sa_stride();
    ContainerOut out(argv[5],10,true); out.hashDiagnostics=false;
    rowfinish::Blocks m1(out,codes.freq,stride); Column directory;
    auto block=[&] { m1.block(); directory.add(m1.directory.back().data(),16); m1.directory.clear(); };
    Samples samples; Chi chi(argv[4],n); auto place=[&](U p){chi.add(p);}; SweepImpl<decltype(place)> sweep(n,place,false);
    rowfinish::RunScanner scan(n-1);
    auto close=[&](const NRun& r,U top,U interior) {
        samples.observe(r,stride); rowfinish::Blocks::encode_run(m1.code,m1.heads,m1.lengths,r.c,r.len);
        if (!(samples.runs%M1_BLOCK_RUNS)) block();
        sweep.advance(r,top,interior);
    };
    std::vector<rowfinish::Frame> frames(packet);
    double start=tnow(),read_s=0;
    for (U i=0;i<n;) {
        size_t z=std::min<U>(packet,n-i); double a=tnow(); pf_read_full(0,frames.data(),z*sizeof(frames[0]),"row43 input"); read_s+=tnow()-a;
        for (size_t j=0;j<z;++j) scan.push(frames[j],i++,codes,close);
    }
    char extra; pf_check(::read(0,&extra,1)==0,"bytes after row stream");
    close(scan.run,scan.top,scan.interior); sweep.finish();
    for (unsigned c=0;c<256;++c) pf_check(samples.sym[c].cum==codes.freq[c],"histogram differs");
    if (samples.runs%M1_BLOCK_RUNS) block();
    m1.flush(); directory.drain([&](const void* p,size_t z){out.append(p,z);}); out.ms[0].count=samples.runs;
    double folded=tnow(); chi.write(out,n,sweep.chi); double placed=tnow();
    out.begin(4,4,0); out.num(0x434e4158,4); out.num(0); out.begin(7,7,256); out.write(codes.map,256); out.begin(10,110,samples.runs);
    samples.write(out,stride);
    // m20 is an explicit side input, not a member derivable from bounded LCPs.
    out.begin(20,20,n-1); std::ifstream ctx(argv[3],std::ios::binary); std::array<char,65536> buf;
    while (ctx.read(buf.data(),buf.size()) || ctx.gcount()) out.write(buf.data(),ctx.gcount());
    pf_check(ctx.eof() && out.ms.back().bytes,"missing m20"); docs(out,argv[2],n-1);
    out.writeVersion=10; out.finish(n,1,samples.runs,1|8|16|PF_FLAG_M1_BLOCKED|256|512);
    fprintf(stderr,"STREAM_EMIT rows=%llu runs=%llu chi=%llu read_s=%.3f fold_ex_read_s=%.3f m5_finish_s=%.3f tail_s=%.3f\n",
        (unsigned long long)n,(unsigned long long)samples.runs,(unsigned long long)sweep.chi,read_s,folded-start-read_s,placed-folded,tnow()-placed);
}
