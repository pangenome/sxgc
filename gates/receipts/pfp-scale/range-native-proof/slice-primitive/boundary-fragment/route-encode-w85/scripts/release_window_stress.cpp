#include "rolling/finite_route_bits.hpp"
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <omp.h>
#include <unistd.h>
#include <sys/mman.h>
#include <vector>
using namespace route64; using rawview::U;
int main(){
 const char* path="/tmp/w85-release-stress.bin";
 const int team=8; const U chunk=1024, per_thread=4u<<20, span=U(team)*per_thread;
 int fd=open(path,O_RDWR|O_CREAT|O_TRUNC|O_CLOEXEC,0600); if(fd<0){perror("open");return 1;}
 if(ftruncate(fd,off_t(span))){perror("ftruncate");return 1;}
 U* base=static_cast<U*>(mmap(nullptr,span,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0));
 if(base==MAP_FAILED){perror("mmap");return 1;}
 PayloadRelease rel; rel.base=base; rel.bytes=span; rel.local_budget=(64u<<10)/team;
 #pragma omp parallel num_threads(team)
 {
  const int t=omp_get_thread_num();
  std::vector<unsigned char> buf(chunk);
  PayloadSink s{base,fd}; s.release=&rel;
  for(U off=0;off<per_thread;off+=chunk){
   const U at=U(t)*per_thread+off;
   const unsigned v=unsigned((at>>10)&0xFF);
   memset(buf.data(),v,chunk);
   s.write(at,reinterpret_cast<const U*>(buf.data()),chunk/8);
  }
 }
 const U epoch=rel.epoch.load();
 if(munmap(base,span)){perror("munmap");return 1;}
 std::vector<unsigned char> rbuf(chunk); size_t bad=0,checked=0;
 for(int t=0;t<team;t++)for(U off=0;off<per_thread;off+=chunk){
  const U at=U(t)*per_thread+off; const unsigned v=unsigned((at>>10)&0xFF);
  ssize_t got=pread(fd,rbuf.data(),chunk,off_t(at));
  if(got!=(ssize_t)chunk){++bad;} else for(size_t j=0;j<chunk;j+=4096) if(rbuf[j]!=v){++bad;break;}
  ++checked;
 }
 printf("RELEASE_STRESS %s checked=%zu bad=%zu releases=%llu\n", bad?"FAIL":"PASS", checked, bad, (unsigned long long)epoch);
 close(fd); unlink(path); return bad?1:0;
}
