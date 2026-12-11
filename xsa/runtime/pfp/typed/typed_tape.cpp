// Promoted from gates/prototypes/typed-tape at cdb3e8b8 (typed-v1 bridge).
#include "stream.hpp"
#include "../../bit6/durable_piece.h"
#include "../io.hpp"
#include "../../rolling/pfp_trigger.hpp"

namespace tt {
constexpr size_t W=xsa_pfp::width;
void scan(File& raw, Typed& out, File* histogram, const fs::path& dir){
    durable_piece::Sha256 sha;
    std::array<Byte,65536> buf; std::array<U,256> hist{}; Record r;
    U total=0;
    auto emit=[&](bool term){
        size_t len=r.word.size(); U j=out.count;
        r.h={Byte(FINITE|(term?TERM:0)|(len>16?WIDE:0)),uint32_t(len),prefix(r.word),uint32_t(j),uint32_t(j>>32)};
        out.put(r);
    };
    while(size_t n=raw.read(buf.data(),buf.size())) {
        sha.update(buf.data(),n);
        for(size_t i=0;i<n;++i){
            ++hist[buf[i]]; ++total;
            check_phrase_length(r.word.size()+1);
            r.word.push_back(char(buf[i]));
            if(total>W && xsa_pfp::trigger((Byte*)r.word.data()+r.word.size()-W)){
                emit(false);r.word.erase(0,r.word.size()-W);
            }
        }
    }
    require(total && total<(U(1)<<43),"RAW outside row43");
    require(std::find(hist.begin(),hist.end(),0)!=hist.end(),"no absent END byte");
    emit(true);out.finish();
    if(histogram)histogram->put(hist.data(),sizeof hist);
    File digest(dir/"raw.sha256","wb"); digest.put(sha.finish().data(),64); digest.close();
}

// A logical overflow bin may be arbitrarily large. No physical segment exceeds
// the target, except a single indivisible record (at most UINT32_MAX+15 bytes).
struct Segments {
    // This counts live directory entries, not open files. Closed generations
    // still own inodes and partial blocks until a reader retires them. The
    // limit is a resource guard, not a correctness bound: a 10 GB corpus can
    // populate the full 16-bit prefix fanout (65,536 bins) plus active parents.
    // The default leaves several-fold headroom over that space; a fixture may
    // lower it (XSA_TYPED_MAX_LIVE_SEGMENTS) to exercise the refusal cheaply.
    static U live_limit() {
        static const U value=[]() {
            const char* s=std::getenv("XSA_TYPED_MAX_LIVE_SEGMENTS");
            if(!s) return U(262144);
            char* end=nullptr; unsigned long long v=std::strtoull(s,&end,10);
            if(!*s||*end||!v||v>(1u<<30)) throw std::runtime_error("XSA_TYPED_MAX_LIVE_SEGMENTS must be in 1..2^30");
            return U(v);
        }();
        return value;
    }
    static inline U written=0, max_bytes=0, live=0, peak=0;
    static void stats(const fs::path& dir,U attempted=0){
        File f(dir/"segments.stats","wb");
        for(U x:{live_limit(),peak,attempted}) f.put(x);
        f.close();
    }
    fs::path base; U part=0,limit;std::unique_ptr<File> file;
    Segments(fs::path path,U target):base(std::move(path)),limit(target){}
    fs::path path()const{return base.string()+"."+std::to_string(part);}
    void close(){if(file){file->close();file.reset();}}
    File& append(U bytes){
        if(file && file->bytes+bytes>limit){close();++part;}
        if(!file){
            if(live==live_limit()){
                stats(base.parent_path(),live+1);
                throw std::runtime_error("typed live segment paths requested="+std::to_string(live+1)+
                                         " limit="+std::to_string(live_limit()));
            }
            file=std::make_unique<File>(path(),"wb");++written;peak=std::max(peak,++live);
        }
        max_bytes=std::max(max_bytes,file->bytes+bytes);return *file;
    }
    // First byte distinguishes EOF from data; no seek, index or lookbehind.
    Byte first(){
        Byte b;
        if(!file) file=std::make_unique<File>(path(),"rb");
        if(file->read(&b,1))return b;
        retire();++part;file=std::make_unique<File>(path(),"rb");return file->get<Byte>();
    }
    void retire(){close();require(live && fs::remove(path()),"retire live segment");--live;}
    template<class R> void read(R& r){auto flags=first();r.read(*file,flags);}
    template<class T> T value(){T x;*(Byte*)&x=first();file->get((Byte*)&x+1,sizeof x-1);return x;}
};
struct Job {U id,depth,count,charge,exact;};
// Only private radix segments carry the original start; durable typed v1
// records keep their 15-byte header. A type's first ordinal is its head.
struct LocatedRecord : Record {
    U start;
    void write(File& f) const { Record::write(f); f.put(start); }
    void read(File& f,Byte flags) { Record::read(f,flags); start=f.get<U>(); }
};
struct NameOnly {
    using Row=Record;
    static constexpr U extra=0;
    void locate(Row&) {}
    void visit(const Row&,bool) {}
    void finish() {}
};
struct NameRefs {
    using Row=LocatedRecord;
    static constexpr U extra=sizeof(U);
    File& refs;
    pfp::Phrase head{};
    U position=0,occurrences=0,types=0,owned=0,placed=0,coverage=0;
    bool terminal=false;
    static U stride(const Row& r) {
        U overlap=(r.h.flags&TERM)?0:W;
        require(r.h.len>overlap,"empty owned phrase");return r.h.len-overlap;
    }
    void locate(Row& r) {
        require(!terminal && r.ordinal()==occurrences,"scan not in text order");
        r.start=position; position+=stride(r); ++occurrences; terminal=r.h.flags&TERM;
    }
    void flush() {
        if(!head.count)return;
        refs.put(head); ++types; owned+=head.stride;
        coverage+=head.stride*head.count; placed+=head.count;
    }
    void visit(const Row& r,bool first) {
        if(first) { flush(); head={r.start,stride(r),0}; }
        else require(head.count && r.start>head.start && stride(r)==head.stride,"invalid lexical run");
        ++head.count;
    }
    void finish() {
        flush();require(terminal && placed==occurrences && coverage==position &&
            refs.bytes==types*sizeof(pfp::Phrase),"reference coverage");
        printf("occurrences=%lu words=%lu owned_offsets=%lu raw_bytes=%lu ",placed,types,owned,position);
    }
};
template<class Projection> struct Lexical {
    using Row=typename Projection::Row;
    const fs::path dir; const U leaf; Typed& named; Projection& projection;
    U serial=0,partitions=0,leaves=0,exact_runs=0,max_charge=0;
    fs::path bin(U id) const{return dir/std::to_string(id);}
    // The manifest and every child file have one forward writer. No resident directory of leaves.
    template<class Next> void split(Next next,U depth,File& manifest){
        struct Child {Job j{};std::unique_ptr<Segments> out;};
        std::array<Child,258> children{}; Row r; size_t common=0;std::string first;unsigned used=0;
        while(next(r)){
            unsigned digit=depth>=r.h.len?unsigned(bool(r.h.flags&TERM)):2+Byte(r.word[depth]);
            Child& c=children[digit];
            if(!c.out){c.j={++serial,depth+1,0,0,digit<2};c.out=std::make_unique<Segments>(bin(serial),leaf);++used;}
            if(used==1){
                if(!c.j.count){first=r.word;common=r.h.len;}
                else {common=std::min<size_t>(common,r.h.len);size_t p=std::min<size_t>(depth+1,common);
                      while(p<common && first[p]==r.word[p])++p;
                      common=p;}
            }
            ++c.j.count; c.j.charge+=sizeof(Row)+r.h.len+32; r.write(c.out->append(sizeof(Fields)+U(r.h.len)+Projection::extra));
        }
        for(auto& c:children)if(c.out){
            c.out->close(); if(used==1)c.j.depth=std::max<U>(common,c.j.depth);manifest.put(c.j);
        }
        ++partitions;
    }
    void emit(Row& r,bool head){projection.visit(r,head);r.h.flags|=head?HEAD:LOOKUP; named.put(r);}
    void drain(Job j,Segments& f){
        if(j.exact || j.count==1){
            Row r;U last=0;
            for(U i=0;i<j.count;++i){f.read(r);require(!i||r.ordinal()>last,"unstable radix");last=r.ordinal();emit(r,i==0);}
            exact_runs+=j.exact;
        } else {
            require(j.charge<=leaf,"nonresident sort");++leaves;max_charge=std::max(max_charge,j.charge);
            std::vector<Row> v(j.count);
            for(auto& r:v)f.read(r);
            std::sort(v.begin(),v.end(),[](auto& a,auto& b){int c=compare(a,b);return c?c<0:a.ordinal()<b.ordinal();});
            for(size_t i=0;i<v.size();++i)emit(v[i],!i||compare(v[i-1],v[i]));
        }
    }
    void run(Typed& scan){
        auto a=dir/"a",b=dir/"b";
        {File jobs(a,"wb");split([&](Row& r){if(!scan.next(r))return false;projection.locate(r);return true;},0,jobs);jobs.close();}
        bool changed=true;
        while(changed){
            changed=false;File in(a,"rb"),out(b,"wb");Job j;
            while(in.read(&j,sizeof j)==sizeof j){
                if(j.exact||j.count==1||j.charge<=leaf){out.put(j);continue;}
                Segments src(bin(j.id),leaf);U left=j.count;
                split([&](Row& r){if(!left)return false;--left;src.read(r);return true;},j.depth,out);
                src.retire();changed=true;
            }
            out.close();in.close();fs::remove(a);std::swap(a,b);
        }
        File jobs(a,"rb");Job j;while(jobs.read(&j,sizeof j)==sizeof j){
            Segments src(bin(j.id),leaf);drain(j,src);src.retire();
        }
        require(named.count==scan.count && named.payload==scan.payload,"lost records");named.finish();projection.finish();
        fprintf(stderr,"partitions=%lu sorted_leaves=%lu exact_runs=%lu max_sort_charge=%lu\n",partitions,leaves,exact_runs,max_charge);
    }
};
void vocab(Typed& types,File& out,const fs::path& dir){
    // The shipped first offset depends on K. Both spools and their drains are forward.
    File sizes(dir/"sizes","wb"),words(dir/"words","wb");Record r;
    while(types.next(r)){sizes.put(r.h.len);words.put(r.word.data(),r.h.len);}
    sizes.close();words.close();File lens(dir/"sizes","rb"),payload(dir/"words","rb");
    U off=8*(types.count+1); out.put(off);
    for(U i=0;i<types.count;++i){off+=lens.get<uint32_t>();out.put(off);}
    std::array<Byte,65536> buf;
    while(size_t n=payload.read(buf.data(),buf.size()))out.put(buf.data(),n);
    require(out.bytes==off,"incomplete vocab");
}
struct Pair {U ordinal,id;};
struct Ordinals {
    File& out; const fs::path dir; const unsigned bits; U serial=0,emitted=0,tiles=0;
    fs::path bin(U id) const{return dir/std::to_string(id);}
    template<class Next> void route(Next next,unsigned shift){
        std::array<std::unique_ptr<Segments>,256> bins;std::array<U,256> ids{},counts{};Pair p;
        while(next(p)){
            unsigned d=(p.ordinal>>shift)&255;
            if(!bins[d]){ids[d]=++serial;bins[d]=std::make_unique<Segments>(bin(serial),(U(8)<<bits));}
            bins[d]->append(sizeof p).put(p);++counts[d];
        }
        for(auto& f:bins)if(f)f->close();
        for(unsigned d=0;d<256;++d)if(counts[d]){
            Segments src(bin(ids[d]),U(8)<<bits);
            if(shift>bits){U left=counts[d]; route_file(src,left,shift-8);}
            else {
                require(counts[d]<=U(1)<<bits,"oversize ordinal tile");
                std::vector<U> tile(counts[d],UINT64_MAX);
                for(U i=0;i<counts[d];++i){p=src.value<Pair>();U slot=p.ordinal-emitted;
                    require(slot<tile.size()&&tile[slot]==UINT64_MAX,"bad ordinal coverage");tile[slot]=p.id;}
                out.put(tile.data(),8*tile.size());emitted+=tile.size();++tiles;
            }
            src.retire();
        }
    }
    void route_file(Segments& f,U n,unsigned shift){route([&](Pair& p){if(!n)return false;--n;p=f.value<Pair>();return true;},shift);}
    void run(Typed& named,U bound){
        unsigned shift=bits;while((bound>>shift)>=256)shift+=8;
        Record r;U heads=0;
        route([&](Pair& p){if(!named.next(r))return false;if(r.h.flags&HEAD)++heads;
            require(heads && r.ordinal()<bound,"invalid named ordinal");p={r.ordinal(),heads-1};return true;},shift);
        require(emitted==named.count,"incomplete parse.u64");fprintf(stderr,"ordinal_tiles=%lu heads=%lu\n",tiles,heads);
    }
};
}

int main(int argc,char** argv) try {
    using namespace tt;
    U requested=U(32)<<30;
    if(argc>=3 && std::string_view(argv[1])=="--vm-bytes"){
        requested=std::min(requested,pfp::number(argv[2]));argc-=2;argv+=2;
    }
    rlimit vm; require(!getrlimit(RLIMIT_AS,&vm),"read typed workspace limit");
    vm.rlim_cur=std::min<rlim_t>(vm.rlim_cur,requested);
    require(!setrlimit(RLIMIT_AS,&vm),"clamp typed workspace limit");
    require(argc==6 || argc==7,"usage: typed_tape [--vm-bytes SIZE] STAGE INPUT OUTPUT EMPTY_PRIVATE_DIR LEAF_BYTES [SCAN_HISTOGRAM|NAME_REFS]");
    std::string stage=argv[1]; fs::path dir=argv[4]; U leaf=std::stoull(argv[5]);
    require(leaf>=1024 && leaf<=U(8)<<30,"leaf target outside [1 KiB,8 GiB]");
    require(fs::is_directory(dir)&&fs::is_empty(dir),"expected empty private directory");
    require(argc==6 || stage=="scan" || stage=="name","extra output only for scan/name");
    if(stage=="name" || stage=="tape") {
        // At most 258 fanout streams, ancestors (u64 digits), manifests,
        // standard descriptors and process headroom; NOT one fd per segment.
        constexpr U fd_need=288;
        rlimit fds;require(!getrlimit(RLIMIT_NOFILE,&fds),"read descriptor limit");
        if(fds.rlim_cur<fd_need)throw std::runtime_error("typed RLIMIT_NOFILE need="+
            std::to_string(fd_need)+" limit="+std::to_string(fds.rlim_cur));
    }
    File in(argv[2],"rb",true),out(argv[3],"wb",true);
    auto extra=argc==7?std::make_unique<File>(argv[6],"wb"):nullptr;
    if(stage=="scan"){Typed w(out,1,true);scan(in,w,extra.get(),dir);}
    else if(stage=="name"){Typed s(in,1,false),w(out,2,true);
        if(extra){NameRefs p{*extra};Lexical{dir,leaf,w,p}.run(s);}
        else {NameOnly p;Lexical{dir,leaf,w,p}.run(s);}}
    else if(stage=="types"){Typed s(in,2,false),w(out,3,true);Record r;while(s.next(r))if(r.h.flags&HEAD)w.put(r);w.finish();}
    else if(stage=="vocab"){Typed s(in,3,false);vocab(s,out,dir);}
    else if(stage=="tape"){Typed s(in,2,false);Ordinals{out,dir,unsigned(std::bit_width(leaf/8)-1)}.run(s,fs::file_size(argv[2])/16);}
    else throw std::runtime_error("unknown stage");
    require(!Segments::live,"leaked live segments");
    Segments::stats(dir);
    if(extra)extra->close();
    out.close();fprintf(stdout,"input_bytes=%lu output_bytes=%lu input_crc=%08lx output_crc=%08lx "
        "logical_read=%lu logical_write=%lu segments=%lu max_segment_bytes=%lu\n",
        in.bytes,out.bytes,in.crc,out.crc,File::read_bytes,File::written_bytes,Segments::written,Segments::max_bytes);
} catch(const std::bad_alloc&){
    rlimit vm{}; getrlimit(RLIMIT_AS,&vm);
    fprintf(stderr,"typed tape: allocation refused with VM limit=%lu bytes\n",vm.rlim_cur);return 1;
} catch(const std::exception& e){fprintf(stderr,"typed tape: %s\n",e.what());return 1;}
