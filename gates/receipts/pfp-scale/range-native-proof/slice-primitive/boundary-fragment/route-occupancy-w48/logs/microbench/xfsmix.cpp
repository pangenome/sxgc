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
  const char* pathA=argv[1]; const char* pathB=argv[2]; int mode=atoi(argv[3]); int threads=atoi(argv[4]); long writes=atol(argv[5]);
  size_t half=(size_t)writes*threads*4096ULL;
  int fa=open(pathA,O_RDWR|O_CREAT|O_TRUNC,0600);
  int fb = strcmp(pathA,pathB)==0 ? fa : open(pathB,O_RDWR|O_CREAT|O_TRUNC,0600);
  if(fa<0||fb<0){perror("open");return 1;}
  if(ftruncate(fa,2*half) || (fb!=fa && ftruncate(fb,2*half))){perror("ftruncate");return 1;}
  std::vector<char> z(1<<20,0);
  // materialize source [0,half)
  for(size_t off=0; off<half; off+=z.size()) if(pwrite(fa,z.data(),z.size(),off)!=ssize_t(z.size())){perror("fillA");return 1;}
  // mode bit0: pre-materialize dest [half,2half) by writes; bit1: use fallocate zero range
  bool materialize = mode & 1, zerorange = mode & 2;
  if(materialize){
    for(size_t off=half; off<2*half; off+=z.size()) if(pwrite(fb,z.data(),z.size(),off)!=ssize_t(z.size())){perror("fillB");return 1;}
  } else if(zerorange){
    if(fallocate(fb,FALLOC_FL_ZERO_RANGE,(off_t)half,(off_t)half)){perror("zerorange");return 1;}
  }
  std::vector<char> buf(4096); memset(buf.data(),7,4096);
  double c0=pcpu(), w0=now();
#pragma omp parallel num_threads(threads)
  {
    int t=omp_get_thread_num();
    std::vector<char> rb(4096);
    for(long i=0;i<writes;i++){
      size_t src=((size_t)t*writes + i)*4096ULL;
      size_t dst=half + ((size_t)t*writes + i)*4096ULL;
      if(pread(fa,rb.data(),4096,src)!=4096){perror("pread");break;}
      if(pwrite(fb,buf.data(),4096,dst)!=4096){perror("pwrite");break;}
    }
  }
  double wall=now()-w0, cpu=pcpu()-c0;
  printf("same=%d mode=%d threads=%d wall=%.3f cpu=%.1f avg_cores=%.1f\n",fb==fa,mode,threads,wall,cpu,cpu/wall);
  if(fb!=fa)close(fb); close(fa); return 0;
}
