#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fcntl.h>
#include <omp.h>
#include <unistd.h>
#include <sys/mman.h>
#include <vector>
static double pcpu(){timespec t{};clock_gettime(CLOCK_PROCESS_CPUTIME_ID,&t);return t.tv_sec+t.tv_nsec*1e-9;}
static double now(){timespec t{};clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
int main(int argc,char**argv){const char* path=argv[1];int threads=atoi(argv[2]);long writes=atol(argv[3]);int chunk=atoi(argv[4]);int mode=atoi(argv[5]);
 size_t span=(size_t)writes*threads*chunk;int f=open(path,O_RDWR|O_CREAT|O_TRUNC,0600);if(f<0){perror("open");return 1;}
 if(ftruncate(f,span)){perror("ftruncate");return 1;}
 if(mode==1){if(fallocate(f,0,0,span)){perror("fallocate");return 1;}}
 char* p=(char*)mmap(nullptr,span,PROT_READ|PROT_WRITE,MAP_SHARED,f,0);if(p==MAP_FAILED){perror("mmap");return 1;}
 std::vector<char> buf(chunk);memset(buf.data(),7,chunk);
 double c0=pcpu(),w0=now();
#pragma omp parallel num_threads(threads)
 {int t=omp_get_thread_num();size_t base=(size_t)t*writes*chunk;
  for(long i=0;i<writes;i++)memcpy(p+base+(size_t)i*chunk,buf.data(),chunk);}
 double wall=now()-w0,cpu=pcpu()-c0;
 printf("mode=%d threads=%d writes=%ld chunk=%d wall=%.3f cpu=%.1f avg_cores=%.1f MBps=%.1f\n",mode,threads,writes,chunk,wall,cpu,cpu/wall,span/1e6/wall);
 munmap(p,span);close(f);return 0;}
