// W95 lab-only exact-order verifier (not a product stage/gate). Given S.u32,
// a token-PFP parse directory (parse.u64, typemeta, optional rep_len.bin), the
// direct token suffix ranks S.inv (XSCINV01) and parse-tape ranks, verifies
// that the PFP owned-offset order key (phrase representative suffix lex,
// shorter-is-smaller, successor parse rank only on exact equality) is strictly
// increasing along the direct suffix order of all N positions. Also reports
// adjacent token-unit LCP max/mean on the verified order.
#include <bits/stdc++.h>
using namespace std;
static vector<uint8_t> readfile(const string&p){ifstream f(p,ios::binary); if(!f) {cerr<<"missing "<<p<<"\n"; exit(1);} return vector<uint8_t>((istreambuf_iterator<char>(f)),{});}
static uint64_t u64at(const vector<uint8_t>&b,size_t off){uint64_t v; memcpy(&v,b.data()+off,8); return v;}
struct Tape { uint64_t m,k; uint32_t w; vector<uint32_t> a; };
static Tape read_ids(const string&p){ auto b=readfile(p); if(b.size()<64||memcmp(b.data(),"XSCIDS01",8)) {cerr<<"bad ids";exit(1);} Tape t; t.m=u64at(b,8); t.k=u64at(b,16); t.w=u64at(b,24); t.a.resize(t.m); for(size_t i=0;i<t.m;i++){uint64_t v=0; memcpy(&v,b.data()+64+i*t.w,t.w); t.a[i]=v;} return t; }
struct Type {uint64_t k,m,n,terminal; vector<uint64_t> freqs,strides;};
static Type read_type(const string&p){ auto b=readfile(p); if(b.size()<64||memcmp(b.data(),"XSCTYP01",8)){cerr<<"bad type";exit(1);} Type t; t.k=u64at(b,8);t.m=u64at(b,16);t.n=u64at(b,24);t.terminal=u64at(b,32); auto fw=u64at(b,40), sw=u64at(b,48); t.freqs.resize(t.k);t.strides.resize(t.k); size_t off=64; for(size_t i=0;i<t.k;i++){uint64_t v=0;memcpy(&v,b.data()+off+i*fw,fw);t.freqs[i]=v;} off+=t.k*fw; for(size_t i=0;i<t.k;i++){uint64_t v=0;memcpy(&v,b.data()+off+i*sw,sw);t.strides[i]=v;} return t; }
static vector<uint64_t> read_inv(const string&p){ auto b=readfile(p); if(b.size()<64||memcmp(b.data(),"XSCINV01",8)){cerr<<"bad inv";exit(1);} uint64_t m=u64at(b,8),w=u64at(b,16); vector<uint64_t> r(m); for(size_t i=0;i<m;i++){uint64_t v=0;memcpy(&v,b.data()+64+i*w,w);r[i]=v;} return r; }
int main(int ac,char**av){
 if(ac!=6){cerr<<"usage: S.u32 l1dir S.inv pinv W\n";return 2;}
 string Sp=av[1], dir=av[2], Sinvp=av[3], PInvp=av[4]; uint32_t W=stoul(av[5]);
 auto sb=readfile(Sp); size_t N=sb.size()/4; const uint32_t* S=(const uint32_t*)sb.data();
 auto tape=read_ids(dir+"/parse.u64"); auto ty=read_type(dir+"/typemeta"); auto Sinv=read_inv(Sinvp); auto Pinv=read_inv(PInvp);
 vector<uint32_t> rep_len_by_type; { string rp=dir+"/rep_len.bin"; ifstream rf(rp,ios::binary); if(rf){ rep_len_by_type.resize(ty.k); rf.read((char*)rep_len_by_type.data(),ty.k*4); } }
 size_t m=tape.m,k=tape.k; if(ty.n!=N||ty.m!=m||ty.k!=k||Sinv.size()!=N||Pinv.size()!=m){cerr<<"size mismatch N="<<N<<" m="<<m<<" k="<<k<<" Sinv="<<Sinv.size()<<" Pinv="<<Pinv.size()<<"\n";return 1;}
 // validate direct inv is permutation 1..N
 vector<uint64_t> order(N);
 vector<uint32_t> seen(N+1,0);
 for(size_t i=0;i<N;i++){auto r=Sinv[i]; if(r<1||r>N||seen[r]){cerr<<"bad Sinv at "<<i<<" r="<<r<<" seen="<<seen[r]<<"\n";return 1;} seen[r]=1; order[r-1]=i;}
 // reconstruct occurrences
 vector<uint32_t> occ_start(m), rep_len(m), occ_of_pos(N);
 size_t pos=0;
 for(size_t i=0;i<m;i++){
   uint32_t id=tape.a[i]; if(id>=k){cerr<<"id out of range";return 1;}
   uint32_t stride=ty.strides[id]; bool term=(id==ty.terminal);
   uint32_t rl = rep_len_by_type.empty() ? (term?stride:stride+W) : rep_len_by_type[id]; (void)term;
   occ_start[i]=pos; rep_len[i]=rl;
   if(pos+stride>N){cerr<<"stride overrun at occ "<<i;return 1;}
   for(uint32_t q=0;q<stride;q++) occ_of_pos[pos+q]=i;
   pos+=stride;
 }
 if(pos!=N){cerr<<"coverage mismatch pos="<<pos<<" N="<<N;return 1;}
 auto succ=[&](uint32_t occ)->uint64_t{ return occ+1==m ? 0 : Pinv[occ+1]; };
 auto cmp=[&](uint32_t a,uint32_t b)->int{
   uint32_t ia=occ_of_pos[a], ib=occ_of_pos[b];
   uint32_t enda=occ_start[ia]+rep_len[ia], endb=occ_start[ib]+rep_len[ib];
   uint32_t la=enda-a, lb=endb-b; uint32_t mn=min(la,lb);
   uint32_t k2=0; while(k2<mn && S[a+k2]==S[b+k2]) k2++;
   if(k2<mn) return S[a+k2]<S[b+k2] ? -1 : 1;
   if(la!=lb) return la<lb ? -1 : 1;
   auto sa=succ(ia), sb2=succ(ib);
   if(sa!=sb2) return sa<sb2?-1:1;
   return 0;
 };
 size_t bad=0; uint64_t maxlcp=0; __uint128_t sumlcp=0;
 for(size_t r=0;r+1<N;r++){
   uint32_t a=order[r], b=order[r+1];
   int c=cmp(a,b);
   if(c>=0){ if(bad<5) cerr<<"bad adjacent at rank "<<r+1<<" positions "<<a<<" "<<b<<" cmp "<<c<<"\n"; bad++; }
   // adjacent token LCP for direct order (limited? full)
   uint32_t l=0; while(a+l<N && b+l<N && S[a+l]==S[b+l]) l++;
   if(l>maxlcp) maxlcp=l; sumlcp+=l;
 }
 uint64_t out=0;
 cout<<"N="<<N<<" m="<<m<<" k="<<k<<" rep_order_bad="<<bad<<" max_adj_lcp="<<maxlcp<<" mean_adj_lcp="<<(N>1?(double)sumlcp/(double)(N-1):0.0)<<"\n";
 return bad?1:0;
}
