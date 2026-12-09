// Same full-phrase A kernel, isolated with the tournament's cold population/grant.
#include "split.hpp"
int main(int argc,char** argv){check_study_affinity();check(argc==4 || argc==5,"cold prepare|sort RAW DIR [BYTES]");
    U n=argc==5?number(argv[4]):1600000000;constexpr U j=8;fs::path dir=argv[3];DigitCounts roots;
    if(std::string_view(argv[1])=="prepare"){
        File raw(argv[2]),ends(dir/"ends",true),seed(dir/"cells",true),rr(dir/"roots",true);check(n<=raw.size(),"short bank");
        Map text,cuts,a;text.open(raw,n);std::vector<DigitCounts> lanes(j);std::array<U,256> hist{};U max_id=0;
        U m=scan_cuts(text.bytes(),n,j,ends,hist,max_id,lanes);cuts.open(ends,8*m);Words words{text.bytes(),static_cast<const U*>(cuts.ptr),n};
        auto temp=alloc<Cell64>(m);lanes.assign(j,{});U step=ceildiv(m,j);
        #pragma omp parallel for num_threads(j)
        for(U t=0;t<j;++t)for(U i=t*step;i<std::min(m,(t+1)*step);++i){U h=words.hash(i);temp[i]={h,i};++lanes[t][h>>56];}
        roots=starts(lanes);rr.write(0,&roots,sizeof roots);reserve(seed,"cold cells",m*16);a.open(seed,16*m,true);auto* p=static_cast<Cell64*>(a.ptr);
        #pragma omp parallel for num_threads(j)
        for(U t=0;t<j;++t)for(U i=t*step;i<std::min(m,(t+1)*step);++i){auto c=temp[i];p[lanes[t][c.hash>>56]++]=c;}
        check(!fdatasync(seed.fd),"sync prepared seed");printf("prepared=%lu\n",m);return 0;
    }
    bool join=std::string_view(argv[1])=="join";check(join || std::string_view(argv[1])=="sort","cold op");
    if(join){std::ifstream self("/proc/self/cgroup");std::string group;std::getline(self,group);check(group.starts_with("0::/"),"unified cgroup");group.erase(0,3);
        std::ofstream(dir/"cold-cgroup")<<group<<'\n';auto path=fs::path("/sys/fs/cgroup"+group);U memory=0,swap=1;std::ifstream(path/"memory.max")>>memory;std::ifstream(path/"memory.swap.max")>>swap;
        check(memory==(U(480)<<20) && !swap,"cold memory limits");printf("cold_memory_max=%lu cold_swap_max=%lu\n",memory,swap);}
    File(dir/"roots").read(0,&roots,sizeof roots);U m=roots.back();
    int fd=open((dir/"cells").c_str(),O_RDWR|O_CLOEXEC|O_NOFOLLOW);check(fd>=0,"private seed");check(!fdatasync(fd) && !posix_fadvise(fd,0,0,POSIX_FADV_DONTNEED),"cold barrier");
    auto* a=static_cast<Cell64*>(mmap(nullptr,16*m,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0));check(a!=MAP_FAILED,"map cells");
    std::vector<unsigned char> resident(ceildiv(m*16,sysconf(_SC_PAGESIZE)));check(!mincore(a,m*16,resident.data()),"mincore");
    U cached=std::count_if(resident.begin(),resident.end(),[](auto v){return v&1;});printf("m=%lu pages=%zu resident=%lu\n",m,resident.size(),cached);
    check(cached<=1+resident.size()/100,"seed not cold");
    Clock c;SplitRadix<Cell64>(a,std::max<U>(24,std::min(ceildiv(m,8*j),((n==1600000000?U(20):U(120))<<20)/(16*j))),j).sort(roots,j);
    check(!fdatasync(fd),"cold sync");c.mark("cold_A_radix_sync");if(join){munmap(a,16*m);close(fd);return 0;}check(std::is_sorted(a,a+m,before<Cell64>),"cold cell order");
    std::vector<uint8_t> seen(ceildiv(m,8));for(U i=0;i<m;++i){auto ord=a[i].ord;check(ord<m && !(seen[ord/8]&(1u<<(ord%8))),"cold ordinal coverage");seen[ord/8]|=1u<<(ord%8);}
    puts("cold_A_sorted_and_ordinal_permutation=1");munmap(a,16*m);close(fd);
}
