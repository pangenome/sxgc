#pragma once
#include "../extent.hpp"
#include "../limits.hpp"
#include <memory>
struct Thin16 { U k1, idx; };
struct Thin24 { U k1, k2, idx; };
struct Payload { U pos, stride; };
struct Meta32 { U pos, stride, ordinal, k2; };
static_assert(sizeof(Thin16)==16 && sizeof(Thin24)==24 && sizeof(Payload)==16 && sizeof(Meta32)==32 && sizeof(U)==8);
inline U second(Thin16) {return 0;}
inline U second(const Thin24& x) {return x.k2;}
template<class T> bool before(const T& a,const T& b) {return a.k1!=b.k1 ? a.k1<b.k1 : second(a)<second(b);}
struct Finger { U sum=0, x=0;
    void add(U h) { sum+=h; x^=h; }
    void print(const char* name) const {printf("%s=%016lx:%016lx\n", name,sum,x);}
};
inline U row_hash(Payload p, Thin24 t) {return mix(p.pos+mix(p.stride+mix(t.idx+mix(t.k1+mix(t.k2)))));}
template<class T> U key_hash(const T& t) {return mix(t.idx+mix(t.k1+mix(second(t))));}
// In resident tests use an anonymous copy, as for the incumbent. Flush only cold outputs.
template<class T> struct Table {
    int fd; T* p; U bytes; bool ram;
    Table(fs::path path,U n,bool resident,bool create=false):bytes(n*sizeof(T)),ram(resident) {
        fd=open(path.c_str(),O_RDWR|O_NOFOLLOW|(create?O_CREAT|O_EXCL:0),0600);check(fd>=0,"open private table");
        if(create)check(!posix_fallocate(fd,0,bytes),"allocate private table");
        struct stat st{};check(!fstat(fd,&st)&&U(st.st_size)==bytes,"table size");
        if(!ram)check(!fdatasync(fd)&&!posix_fadvise(fd,0,0,POSIX_FADV_DONTNEED),"cold barrier");
        p=(T*)mmap(nullptr,bytes,PROT_READ|PROT_WRITE,ram?MAP_PRIVATE|MAP_ANONYMOUS:MAP_SHARED,ram?-1:fd,0);
        check(p!=MAP_FAILED,"map table");
        if(ram){if(!create){File f(path);f.read(0,p,bytes);}check(!madvise(p,bytes,MADV_POPULATE_WRITE),"prefault");}
    }
    Table(const Table&)=delete;
    void sync_cold(){if(!ram) check(!fdatasync(fd),"sync output");}
    void save_ram(){if(ram){for(U off=0;off<bytes;){auto rc=pwrite(fd,(char*)p+off,std::min<U>(8<<20,bytes-off),off);check(rc>0,"persist checked stage");off+=rc;}
        check(!fdatasync(fd),"sync saved stage");}}
    void residency(const char* name) {std::vector<unsigned char> v(ceildiv(bytes,sysconf(_SC_PAGESIZE)));
        check(!mincore(p,bytes,v.data()),"mincore");printf("table=%s bytes=%lu resident_pages=%zu total_pages=%zu\n",name,bytes,std::count_if(v.begin(),v.end(),[](auto x){return x&1;}),v.size());}
    ~Table(){munmap(p,bytes);close(fd);}
};
inline Snap begin(){printf("begin_epoch=%ld\n",time(nullptr));fflush(stdout);return Snap("nvme0n1");}
inline void finish(Mode mode,const Snap& s,double kernel){Snap stop("nvme0n1");result(mode,s,stop,kernel);printf("end_epoch=%ld\n",time(nullptr));fflush(stdout);}
