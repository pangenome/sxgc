#pragma once
#include <sys/wait.h>
// Run the *whole* file-backed A sort in a fresh bounded sibling. The caller
// has already closed the root-scatter mapping, so its page cache can be evicted.
inline void headroom(const char* phase,U required_bytes){std::ifstream f("/proc/meminfo");std::string name,unit;U kb,free=0,available=0;
    while(f>>name>>kb>>unit){if(name=="MemFree:")free=kb;if(name=="MemAvailable:")available=kb;if(free && available)break;}
    printf("headroom=%s free_KiB=%lu available_KiB=%lu\n",phase,free,available);check(available*1024>required_bytes,"insufficient host headroom");}
inline void cold_handoff(const char* raw,const fs::path& dir,U n){
    auto binary=fs::read_symlink("/proc/self/exe").parent_path()/"cold";
    auto name="sxgc-hashsplit-A-"+std::to_string(getpid())+".service",size=std::to_string(n);
    printf("cold_unit=%s\n",name.c_str());fflush(stdout);pid_t p=fork();check(p>=0,"fork cold kernel launcher");
    if(p==0){execlp("systemd-run","systemd-run","--user","--quiet","--wait","--pipe","--collect","--unit",name.c_str(),
        "-p","MemoryMax=480M","-p","MemorySwapMax=0","-p","RuntimeMaxSec=300","taskset","-c","48-63","env","OMP_WAIT_POLICY=PASSIVE",
        binary.c_str(),"join",raw,dir.c_str(),size.c_str(),(char*)nullptr);_exit(127);}
    int status;check(waitpid(p,&status,0)==p && WIFEXITED(status) && !WEXITSTATUS(status),"cold kernel failed");
    std::ifstream f(dir/"cold-cgroup");std::string group;std::getline(f,group);check(group.ends_with("/"+name),"cold unit identity");
    fs::path cg="/sys/fs/cgroup"+group;for(int i=0;i<200 && fs::exists(cg);++i)usleep(10000);
    check(!fs::exists(cg),"transient cold cgroup not removed");printf("cold_cgroup_removed=%s\n",cg.c_str());}
