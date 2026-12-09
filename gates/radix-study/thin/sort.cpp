#include "common.hpp"
#include "thin_radix.hpp"

void control(fs::path dir,const DigitCounts& roots,bool ram,U budget){
    U n=roots.back();Table<Occ> t(dir/"seed",n,ram);t.residency("fat40");auto s=begin();
    NamingRadix(t.p,std::max<U>(24,std::min(ceildiv(n,64),budget/(40*8))),8).sort(roots,8);
    double kernel=omp_get_wtime()-s.t;t.sync_cold();finish("control40",s,kernel);digest(t.p,n,true);
}

void split(fs::path dir,U n) {
    // Original seed has text-order members within first-digit roots. Scatter only at setup.
    Table<Occ> src(dir/"seed",n,false);
    Table<Thin24> b(dir/"thin24",n,false,true); Table<Thin16> a(dir/"thin16",n,false,true);
    Table<Payload> payload(dir/"payload",n,false,true); Table<U> side(dir/"k2",n,false,true);
    Table<Meta32> meta(dir/"meta32",n,false,true);
    std::vector<unsigned char> root(n); DigitCounts cur{};
    Finger f,g,h,pm;
    for(U i=0;i<n;++i){auto [pos,stride,idx,k1,k2]=src.p[i];check(idx<n,"seed ordinal");
        a.p[i]={k1,idx}; b.p[i]={k1,k2,idx};root[idx]=first_digit(k1);++cur[root[idx]];
        f.add(row_hash({pos,stride},b.p[i]));g.add(key_hash(a.p[i]));h.add(key_hash(b.p[i]));pm.add(mix(pos+mix(stride+mix(idx+mix(k2)))));
    }
    U at=0;for(auto& v:cur){U size=v;v=at;at+=size;}
    for(U idx=0;idx<n;++idx){auto [pos,stride,ord,k1,k2]=src.p[cur[root[idx]]++];
        check(ord==idx,"root seed not in text order");payload.p[idx]={pos,stride};meta.p[idx]={pos,stride,idx,k2};side.p[idx]=k2;}
    a.sync_cold();b.sync_cold();payload.sync_cold();side.sync_cold();meta.sync_cold();
    f.print("fingerprint");g.print("thin16");h.print("thin24");pm.print("meta32");
}
template<class T> void sort(fs::path dir,const DigitCounts& roots,bool ram,U budget) {
    U n=roots.back();const char* name=sizeof(T)==16?"thin16":"thin24";
    Table<T> t(dir/name,n,ram);t.residency(name);
    Snap start=begin();ThinRadix<T>(t.p,std::max<U>(24,std::min(ceildiv(n,64),budget/(sizeof(T)*8))),8).sort(roots,8);
    double kernel=omp_get_wtime()-start.t;t.sync_cold();finish(name,start,kernel);
    Finger f; U groups=0,tied=0;
    for(U i=0,j;i<n;i=j){auto x=t.p[i];j=i+1;
        while(j<n && !before(x,t.p[j])){check(!before(t.p[j],x),"prefix order");++j;}
        for(U k=i;k<j;++k){check(t.p[k].idx<n,"index bounds");f.add(key_hash(t.p[k]));}
        if(j-i>1){++groups;tied+=j-i;}
    }
    f.print(name);printf("key_bytes=%zu tied_groups=%lu tied_records=%lu\n",sizeof(T)-8,groups,tied);
    t.save_ram();
}
int main(int argc,char**argv){check_study_affinity();check(argc==4,"thin-sort DIR split|sort16|sort24 cold|ram");
    fs::path dir=argv[1];Mode op=argv[2],regime=argv[3];bool ram=regime=="ram";check(ram||regime=="cold","regime");
    DigitCounts roots;File(dir/"roots").read(0,&roots,sizeof roots);
    printf("records=%lu workers=8 regime=%s\n",roots.back(),argv[3]);U budget=ram?U(4)<<30:U(20)<<20;
    if(op=="control40")control(dir,roots,ram,budget);else if(op=="split")split(dir,roots.back());else if(op=="sort16")sort<Thin16>(dir,roots,ram,budget);
    else {check(op=="sort24","mode");sort<Thin24>(dir,roots,ram,budget);}
}
