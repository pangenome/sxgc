#include "../../xsa/runtime/pfp/naming_radix.hpp"
#include <sys/mman.h>
#include <fstream>
#include <numeric>
#include <ctime>
using namespace pfp;
using Mode=std::string_view;
struct Region {
    int fd; U bytes; Occ* a;
    Region(fs::path path,U size,bool create,bool in_ram=false): bytes(size) {
        fd=open(path.c_str(),(in_ram?O_RDONLY:O_RDWR)|O_NOFOLLOW|(create?(O_CREAT|O_EXCL):0),0600);check(fd>=0,"open work extent");
        if(create) check(!posix_fallocate(fd,0,size),"allocate second extent");
        struct stat s{};check(!fstat(fd,&s) && U(s.st_size)==size,"work size mismatch");
        if(in_ram){a=(Occ*)mmap(nullptr,size,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);check(a!=MAP_FAILED,"anonymous resident extent");
            for(U off=0;off<size;){U take=std::min<U>(size-off,8<<20);ssize_t got=pread(fd,(char*)a+off,take,off);check(got>0,"load resident extent");off+=got;}return;}
        check(!fdatasync(fd) && !posix_fadvise(fd,0,0,POSIX_FADV_DONTNEED),"cold barrier");
        a=(Occ*)mmap(nullptr,size,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);check(a!=MAP_FAILED,"map");
    }
    ~Region(){munmap(a,bytes);close(fd);}
};
unsigned digit(const Occ& x,int d) {return ((d<8?x.k1:x.k2)>>(8*(7-d%8)))&255;}
U mix(U x) {x^=x>>30;x*=0xbf58476d1ce4e5b9ULL;x^=x>>27;x*=0x94d049bb133111ebULL;return x^(x>>31);}
void digest(const Occ* a,U n,bool sorted) {
    U sum=0,xorhash=0;
    for(U i=0;i<n;++i) {
        if(sorted && i)check(!Prefix::before(a[i],a[i-1]),"out of order");
        auto x=a[i];U h=mix(x.pos+mix(x.stride+mix(x.ordinal+mix(x.k1+mix(x.k2)))));sum+=h;xorhash^=h;
    }
    printf("fingerprint=%016lx:%016lx\n",sum,xorhash);
}
struct Snap {double t,cpu;U maj,minor,r,w,ri,rs,wi,ws;
    Snap(const char* device){rusage u{};getrusage(RUSAGE_SELF,&u);maj=u.ru_majflt;minor=u.ru_minflt;
        cpu=u.ru_utime.tv_sec+u.ru_stime.tv_sec+(u.ru_utime.tv_usec+u.ru_stime.tv_usec)*1e-6;
        r=proc_io("read_bytes");w=proc_io("write_bytes");std::ifstream in(std::string("/sys/block/")+device+"/stat");U skip;
        check(bool(in>>ri>>skip>>rs>>skip>>wi>>skip>>ws),"device counters"); t=omp_get_wtime();}
};
void result(Mode mode,Snap a,Snap b,double kernel) {
    printf("mode=%.*s wall=%.6f kernel=%.6f cpu=%.6f major=%lu minor=%lu procR=%lu procW=%lu devR=%lu devW=%lu rios=%lu wios=%lu\n",
        int(mode.size()),mode.data(),b.t-a.t,kernel,b.cpu-a.cpu,b.maj-a.maj,b.minor-a.minor,b.r-a.r,b.w-a.w,(b.rs-a.rs)*512,(b.ws-a.ws)*512,b.ri-a.ri,b.wi-a.wi);
}
void bit_sort(Occ* p,U n,unsigned bit) {
    if(n<=24){std::sort(p,p+n,Prefix::before);return;} if(bit==128)return;
    U mask=U(1)<<(63-(bit%64));auto* m=std::partition(p,p+n,[&](const Occ& x){return !((bit<64?x.k1:x.k2)&mask);});
    bit_sort(p,m-p,bit+1);bit_sort(m,n-(m-p),bit+1);
}
struct FastRange {int beg,end;long long off;};
extern "C" int rmsd_sort(unsigned char*,long long,int,int,int,long long*,int,FastRange*);
void reverse_words(Occ* p,U n,U workers){
    #pragma omp parallel for num_threads(workers)
    for(U i=0;i<n;++i)std::swap(p[i].k1,p[i].k2);
}
void sort_variant(Mode mode,Occ* a,Occ* b,const DigitCounts& roots,U j,U budget);
#include "profile.hpp"
#include "level.hpp"
#include "limits.hpp"
int main(int argc,char** argv){
    check_study_affinity();
    check(argc==8,"study MODE DATA_DIR WORK_A WORK_B WORKERS BUDGET_BYTES DEVICE");
    Mode mode=argv[1]; U j=number(argv[5]),budget=number(argv[6]);check(j && j<=8,"invalid team");
    DigitCounts roots;File(fs::path(argv[2])/"roots").read(0,&roots,sizeof roots);U n=roots.back();
    bool ram=mode.starts_with("ram");Region a(argv[3],40*n,false,ram); bool top=mode.starts_with("top");bool scratch=top||mode.starts_with("ping")||mode.starts_with("hybrid");
    std::unique_ptr<Region> b;if(scratch)b=std::make_unique<Region>(argv[4],40*n,true);
    if(mode=="seed"){digest(a.a,n,false);return 0;}
    if(ram){check(!madvise(a.a,40*n,MADV_POPULATE_WRITE),"prefault");}
    if(mode=="ram-gene")reverse_words(a.a,n,j); // native little-endian contiguous high word at record end
    {size_t pages=ceildiv(n*40,sysconf(_SC_PAGESIZE));std::vector<unsigned char> resident(pages);
        check(!mincore(a.a,n*40,resident.data()),"residency");printf("resident_pages=%lu total_pages=%lu\n",U(std::count_if(resident.begin(),resident.end(),[](auto v){return v&1;})),U(pages));}
    printf("begin_epoch=%ld records=%lu workers=%lu budget=%lu\n",time(nullptr),n,j,budget);fflush(stdout);
    Snap start(argv[7]);
    if(mode=="base" || mode=="ram-base")NamingRadix(a.a,std::max<U>(24,std::min(ceildiv(n,8*j),budget/(40*j))),j).sort(roots,j);
    else if(mode=="ram-gene") {
        std::array<long long,256> parts;std::vector<FastRange> ranges(j);
        for(int i=0;i<256;++i)parts[i]=40*(roots[i]-(i?roots[i-1]:0));
        rmsd_sort((unsigned char*)a.a,n,40,16,256,parts.data(),j,ranges.data());
    } else if(mode=="ram-bit") {
        #pragma omp parallel for schedule(dynamic) num_threads(j)
        for(int d=0;d<256;++d){U lo=d?roots[d-1]:0;bit_sort(a.a+lo,roots[d]-lo,8);}
    } else sort_variant(mode,a.a,b?b->a:nullptr,roots,j,budget);
    double kernel=omp_get_wtime()-start.t;
    if(!ram){check(!fdatasync(a.fd),"sync A");if(b)check(!fdatasync(b->fd),"sync B");}
    Snap stop(argv[7]);result(mode,start,stop,kernel);printf("end_epoch=%ld\n",time(nullptr));fflush(stdout);
    if(mode=="ram-gene")reverse_words(a.a,n,j);
    if(top){unsigned shift=mode=="top8"?48:40;for(U i=1;i<n;++i)check((b->a[i-1].k1>>shift)<=(b->a[i].k1>>shift),"top-level order");digest(b->a,n,false);}
    else digest(a.a,n,true);
    if(mode=="ram-base")profile(a.a,roots,j);
}
// Sparse touched-symbol list avoids 65536-counter clears for tiny 16-bit nodes.
struct Scatter {
    std::vector<U> count,next;std::vector<unsigned> touched;
    unsigned width; U ram_leaf;Occ* a;Occ* b;
    Scatter(unsigned w,U ram,Occ* x,Occ* y):count(1u<<(8*w)),next(count.size()),width(w),ram_leaf(ram),a(x),b(y){}
    void order(U lo,U hi,unsigned d,bool in_a){
        Occ* src=in_a?a:b;Occ* dst=in_a?b:a;U n=hi-lo;if(!n)return;
        if(d==16 || n<=24 || (ram_leaf && n<=ram_leaf)){
            if(d<16 && n>1){
                if(n<=24)std::sort(src+lo,src+hi,Prefix::before);
                else {std::vector<Occ> buf(src+lo,src+hi);DigitCounts end;end.fill(n);
                    NamingRadix(buf.data(),n,1).sort(end,1);std::copy(buf.begin(),buf.end(),a+lo);return;}
            }
            if(!in_a)std::copy(src+lo,src+hi,a+lo);return;
        }
        unsigned k=std::min(16-d,width);auto key=[&](const Occ& x){unsigned v=digit(x,d);return k==2?v*256+digit(x,d+1):v;};
        U diff1=0,diff2=0;Occ first=src[lo];touched.clear();
        for(U i=lo;i<hi;++i){auto& x=src[i];unsigned v=key(x);if(!count[v]++)touched.push_back(v);diff1|=x.k1^first.k1;diff2|=x.k2^first.k2;}
        if(touched.size()==1){count[touched[0]]=0;unsigned jump=diff1?std::countl_zero(diff1)/8:8+std::countl_zero(diff2)/8;
            order(lo,hi,jump,in_a);return;}
        std::sort(touched.begin(),touched.end());std::vector<U> ends;ends.reserve(touched.size());U at=lo;
        for(unsigned v:touched){next[v]=at;at+=count[v];ends.push_back(at);count[v]=0;}
        for(U i=lo;i<hi;++i){const Occ x=src[i];dst[next[key(x)]++]=x;}
        U start=lo;for(U end:ends){order(start,end,d+k,!in_a);start=end;}
    }
};
void sort_variant(Mode mode,Occ* a,Occ* b,const DigitCounts& roots,U j,U budget){
    check(mode=="top8" || mode=="top16" || mode=="ping8" || mode=="ping16" || mode=="hybrid8" || mode=="hybrid16","unknown mode");
    if(mode.starts_with("ping") || mode.starts_with("top")){level_sort(a,b,roots,j,mode.ends_with("8")?1:2,mode.starts_with("top"));return;}
    #pragma omp parallel num_threads(j)
    {
        Scatter scatter(mode.ends_with("16")?2:1,mode.starts_with("hybrid")?budget/(40*j):0,a,b);
        #pragma omp for schedule(dynamic,1)
        for(int d=0;d<256;++d)scatter.order(d?roots[d-1]:0,roots[d],1,true);
    }
}
