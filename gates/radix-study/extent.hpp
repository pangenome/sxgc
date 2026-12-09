#pragma once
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
