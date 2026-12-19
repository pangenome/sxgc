#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fcntl.h>
#include <omp.h>
#include <unistd.h>
#include <vector>
#include <linux/falloc.h>
static double pcpu(){timespec t{};clock_gettime(CLOCK_PROCESS_CPUTIME_ID,&t);return t.tv_sec+t.tv_nsec*1e-9;}
static double now(){timespec t{};clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
int main(int argc,char**argv){
  const char* path=argv[1]; int threads=atoi(argv[2]); long writes=atol(argv[3]); int chunk=atoi(argv[4]); int mode=atoi(argv[5]);
  // mode 0 ftruncate sparse; 1 fallocate keep_size; 2 pre-materialize zeros via pwrite; 3 same but each thread random-ish offset
  size_t span=(size_t)writes*threads*chunk;
  int f=open(path,O_RDWR|O_CREAT|O_TRUNC,0600); if(f<0){perror("open");return 1;}
  if(ftruncate(f,span)){perror("ftruncate");return 1;}
  if(mode==1){ if(fallocate(f,0,0,span)){perror("fallocate");return 1;} }
  if(mode==2){ std::vector<char> z(1<<20,0); for(size_t off=0;off<span;off+=z.size()){size_t n=std::min(z.size(),span-off); if(pwrite(f,z.data(),n,off)!=ssize_t(n)){perror("fill");return 1;} } }
  std::vector<char> buf(chunk); memset(buf.data(),7,chunk);
  double c0=pcpu(), w0=now();
#pragma omp parallel num_threads(threads)
  {
    int t=omp_get_thread_num();
    size_t base=(size_t)t*writes*chunk;
    for(long i=0;i<writes;i++){
      size_t off=(mode==3)? ((size_t)((i*2654435761u + t*40503u) % (writes*threads)) * chunk) : (base+(size_t)i*chunk);
      if(pwrite(f,buf.data(),chunk,off)!=chunk){perror("pwrite");break;}
    }
  }
  double wall=now()-w0, cpu=pcpu()-c0;
  printf("mode=%d threads=%d writes=%ld chunk=%d wall=%.3f cpu=%.1f avg_cores=%.1f MBps=%.1f\n",mode,threads,writes,chunk,wall,cpu,cpu/wall,span/1e6/wall);
  close(f); return 0;
}
