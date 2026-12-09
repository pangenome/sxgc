#pragma once
#include <sched.h>
#include <fstream>
#include <string>
// A user systemd manager can accept AllowedCPUs even without cpuset delegation.
inline void check_study_affinity(){
    cpu_set_t cpus;CPU_ZERO(&cpus);pfp::check(!sched_getaffinity(0,sizeof cpus,&cpus),"read affinity");
    for(int i=0;i<CPU_SETSIZE;++i)pfp::check(!CPU_ISSET(i,&cpus)||(i>=48 && i<=63),"pin study with taskset -c 48-63");
    std::ifstream cgroup("/proc/self/cgroup");std::string line,cap="unknown";
    while(std::getline(cgroup,line))if(line.starts_with("0::")){std::ifstream f("/sys/fs/cgroup"+line.substr(3)+"/memory.max");f>>cap;}
    printf("affinity_checked=48-63 permitted_cpus=%d memory_max=%s\n",CPU_COUNT(&cpus),cap.c_str());
}
