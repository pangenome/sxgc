// Qualification: sensitivity of the three packed loads in View::word, not a replay of suffix order.
#include "raw_rank_view64.hpp"
#include <vector>
using rawview::U;
__attribute__((noinline,noipa)) U word3(const rawview::Column& pos,const rawview::Column& psi,U rank){U p=pos.get(rank-1),next=psi.get(rank-1),q=next?pos.get(next-1):1000000665;return p+next+q;}
int main(int argc,char** argv){if(argc!=4 || std::string(argv[1])!="-m"||std::string(argv[2])!="48G")return 2;rawview::Input inv(argv[3]);U m=inv.size/8,n=1000000665,Q=8388608,hot=2048;
 rawview::Mem ranks;ranks.open(inv.size,inv.fd);const U* r=(U*)ranks.ptr;rawview::Column pos,psi,hp,hs;pos.open(m,n);psi.open(m,m);hp.open(hot,n);hs.open(hot,m);
 std::vector<uint32_t> wide(Q),small(Q);for(U i=0;i<m;++i){U next=i+1==m?0:r[i+1];pos.set(r[i]-1,i);psi.set(r[i]-1,next);if(r[i]<=hot){hp.set(r[i]-1,i);hs.set(r[i]-1,next?1+(next-1)%hot:0);}}
 // Real permutation in text order, evenly sampled throughout the entire tape. No text reads.
 for(U j=0;j<Q;++j){wide[j]=r[j*m/Q];small[j]=1+(wide[j]-1)%hot;}
 for(int rep=0;rep<3;++rep)for(int threads:{1,4})for(int h:{int(rep%2),int(1-rep%2)}){auto& p=h?hp:pos;auto& s=h?hs:psi;auto& v=h?small:wide;U check=0;auto t=omp_get_wtime();
#pragma omp parallel for num_threads(threads) reduction(+:check) schedule(static)
 for(U j=0;j<Q;++j)check+=word3(p,s,v[j]);double d=omp_get_wtime()-t;printf("lookup rep=%d hot=%d threads=%d ns_per_query=%.3f queries=%lu check=%lu bytes=%lu\n",rep,h,threads,d*1e9/Q,Q,check,(h?hot:m)*8);fflush(stdout);}}
