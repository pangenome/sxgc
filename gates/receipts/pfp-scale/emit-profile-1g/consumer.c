#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <link.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <time.h>
#include <ucontext.h>
#include <unistd.h>
// Only the two single-threaded consumers in a private profiling run. CPU service
// excludes blocking. No PMU privileges, per-row hook or dropped output.
static int active,fd=-1; static const char *label; static uintptr_t base,lo,hi,lbase,lhi;
struct counts {uint64_t calls,bytes,cpu,wall;} in,out;
static ssize_t (*rfn)(int,void*,size_t);static ssize_t (*wfn)(int,const void*,size_t);
static uint64_t ns(int clock){struct timespec t;clock_gettime(clock,&t);return 1000000000ULL*t.tv_sec+t.tv_nsec;}
static int exe(struct dl_phdr_info *d,size_t z,void *x){for(int i=0;i<d->dlpi_phnum;i++){const ElfW(Phdr) *p=d->dlpi_phdr+i;if(p->p_type==PT_LOAD&&(p->p_flags&PF_X)){if(!*d->dlpi_name){base=d->dlpi_addr;lo=base+p->p_vaddr;hi=lo+p->p_memsz;}else if(strstr(d->dlpi_name,"/libc.so")){lbase=d->dlpi_addr;lhi=lbase+p->p_vaddr+p->p_memsz;}}}return 0;}
static volatile sig_atomic_t used;static uint32_t buf[512];
static void flush(){if(used){size_t bytes=used*sizeof(*buf);if(syscall(SYS_write,fd,buf,bytes)!=(ssize_t)bytes)_exit(85);used=0;}}
static void hit(int s,siginfo_t *i,void *v){int saved=errno;if(active){greg_t *r=((ucontext_t*)v)->uc_mcontext.gregs;uintptr_t p=r[REG_RIP],sp=r[REG_RSP],ret=p;uint32_t ext=0;if(p<lo||p>=hi){ret=0;ext=p>=lbase&&p<lhi?(uint32_t)(p-lbase):UINT32_MAX;for(int j=0;j<12&&(sp%4096+8*(j+1)<=4096);j++){uintptr_t q=((uintptr_t*)sp)[j];if(q>lo&&q<hi){ret=q-1;break;}}}buf[used++]=ret?(uint32_t)(ret-base):0;buf[used++]=ext;if(used==512)flush();}errno=saved;}
__attribute__((constructor))static void init(){rfn=dlsym(RTLD_NEXT,"read");wfn=dlsym(RTLD_NEXT,"write");const char *prefix=getenv("EP_CONSUMERS");if(!prefix)return;int f=open("/proc/self/cmdline",O_RDONLY|O_CLOEXEC);char argv[4096]={0};if(f<0)return;ssize_t n=syscall(SYS_read,f,argv,sizeof(argv)-1);close(f);size_t len=strnlen(argv,sizeof(argv));if(n<=0||len+1>=(size_t)n)return;const char *arg=argv+len+1;if(!strcmp(arg,"stream-context"))label="context";else if(!strcmp(arg,"--from-rows"))label="finish";else return;
 char path[4096];if(snprintf(path,sizeof(path),"%s.%s.pc",prefix,label)>=(int)sizeof(path))_exit(80);fd=open(path,O_CREAT|O_EXCL|O_WRONLY|O_CLOEXEC,0600);if(fd<0)_exit(81);dl_iterate_phdr(exe,0);
 struct sigaction a={0};a.sa_sigaction=hit;a.sa_flags=SA_SIGINFO|SA_RESTART;sigemptyset(&a.sa_mask);if(!hi||sigaction(SIGUSR2,&a,0))_exit(82);struct sigevent e={0};e.sigev_notify=SIGEV_THREAD_ID;e.sigev_signo=SIGUSR2;e._sigev_un._tid=syscall(SYS_gettid);timer_t timer;struct itimerspec t={{0,4999000},{0,3271000}};if(timer_create(CLOCK_THREAD_CPUTIME_ID,&e,&timer)||timer_settime(timer,0,&t,0))_exit(83);active=1;}
static void add(struct counts *c,uint64_t a,uint64_t b,ssize_t n){c->cpu+=ns(CLOCK_THREAD_CPUTIME_ID)-b;c->wall+=ns(CLOCK_MONOTONIC)-a;c->calls++;if(n>0)c->bytes+=n;}
ssize_t read(int fd,void *p,size_t n){if(!rfn)return syscall(SYS_read,fd,p,n);if(!active||fd!=0)return rfn(fd,p,n);uint64_t a=ns(CLOCK_MONOTONIC),b=ns(CLOCK_THREAD_CPUTIME_ID);ssize_t z=rfn(fd,p,n);int save=errno;add(&in,a,b,z);errno=save;return z;}
ssize_t write(int fd,const void *p,size_t n){if(!wfn)return syscall(SYS_write,fd,p,n);if(!active||fd!=1)return wfn(fd,p,n);uint64_t a=ns(CLOCK_MONOTONIC),b=ns(CLOCK_THREAD_CPUTIME_ID);ssize_t z=wfn(fd,p,n);int save=errno;add(&out,a,b,z);errno=save;return z;}
__attribute__((destructor))static void end(){if(!active)return;active=0;flush();close(fd);struct rusage r;getrusage(RUSAGE_SELF,&r);fprintf(stderr,"ECONS name=%s cpu=%.6f minor=%ld major=%ld r_calls=%lu r_bytes=%lu r_wall=%.6f r_cpu=%.6f w_calls=%lu w_bytes=%lu w_wall=%.6f w_cpu=%.6f\n",label,r.ru_utime.tv_sec+r.ru_stime.tv_sec+1e-6*(r.ru_utime.tv_usec+r.ru_stime.tv_usec),r.ru_minflt,r.ru_majflt,in.calls,in.bytes,in.wall*1e-9,in.cpu*1e-9,out.calls,out.bytes,out.wall*1e-9,out.cpu*1e-9);}
