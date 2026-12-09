// Replay the checked NamingRadix decision tree on sorted keys, independent of timing.
// For each depth count records, not groups. Partition mass is a full-record pass
// equivalent, not an assertion that every record is actually dirtied.
struct Level {U scan=0,partition=0,unary=0,leaf=0,leaf_groups=0,groups=0,largest=0;};
using Profile=std::array<Level,16>;
void profile_group(Profile& prof,const Occ* p,U n,int d){
    if(n<2 || d==16)return;
    auto& s=prof[d];s.largest=std::max(s.largest,n);
    if(n<=24){s.leaf+=n;s.leaf_groups++;return;}
    s.scan+=n;
    U diff1=p[0].k1^p[n-1].k1,diff2=p[0].k2^p[n-1].k2;
    if(digit(p[0],d)==digit(p[n-1],d)){
        s.unary+=n;if(diff1||diff2)profile_group(prof,p,n,diff1?std::countl_zero(diff1)/8:8+std::countl_zero(diff2)/8);return;
    }
    s.partition+=n;s.groups++;U lo=0;
    while(lo<n){unsigned v=digit(p[lo],d);U hi=lo+1;while(hi<n && digit(p[hi],d)==v)++hi;
        profile_group(prof,p+lo,hi-lo,d+1);lo=hi;}
}
void profile(const Occ* p,const DigitCounts& roots,U j){
    std::array<Profile,256> by_root{};
    #pragma omp parallel for schedule(dynamic,1) num_threads(j)
    for(int r=0;r<256;++r){U lo=r?roots[r-1]:0;profile_group(by_root[r],p+lo,roots[r]-lo,1);}
    for(int d=1;d<16;++d){Level t{};for(auto& b:by_root){auto& s=b[d];t.scan+=s.scan;t.partition+=s.partition;t.unary+=s.unary;t.leaf+=s.leaf;t.leaf_groups+=s.leaf_groups;t.groups+=s.groups;t.largest=std::max(t.largest,s.largest);}
        printf("depth=%d census=%lu shuffle=%lu unary=%lu leaf=%lu split_nodes=%lu largest=%lu\n",d,t.scan,t.partition,t.unary,t.leaf,t.groups,t.largest);}
}
