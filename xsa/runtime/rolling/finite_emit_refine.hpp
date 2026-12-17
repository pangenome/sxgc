#pragma once
#include "finite_emit_rows.hpp"
namespace finiteemit {
struct Span {U p=0,len=0;bool terminal=false;};
struct Job {U band=0,d=0,rows=0;Span anchor{};U depth=0;unsigned lo=0,hi=256;bool filter=false,exact=false;unsigned passes=0;};
// Fit-only plans are already indexed by the route. For a refined plan keep a
// bounded resident prefix; excess leaves (or DFS stack entries) are metadata,
// not keys or rows. Spill them beside the postings, never into a global /tmp.
class PlanJobs {
 const Route& ix;std::vector<Job> prefix;U count=0;int fd=-1;bool from_bands=false;
 void open_tail(){char link[64],path[PATH_MAX];std::snprintf(link,sizeof link,"/proc/self/fd/%d",ix.scratch_fd());
  ssize_t len=readlink(link,path,sizeof(path)-1);need(len>0 && size_t(len)<sizeof(path)-1,"locate planner scratch next to posting file");path[len]=0;
  std::string name(path);name.resize(name.rfind('/')+1);name+=".emit-plan-XXXXXX";
  fd=mkostemp(name.data(),O_CLOEXEC);if(fd<0)rawview::refuse_file("create planner overflow metadata",name.c_str(),errno,sizeof(Job),"one job per excess leaf");
  need(!unlink(name.c_str()),"unlink private planner metadata");}
 public:
 static constexpr U RESIDENT=16384;
 explicit PlanJobs(const Route& i):ix(i){} ~PlanJobs(){if(fd>=0)close(fd);} PlanJobs(const PlanJobs&)=delete;
 void use_bands(){from_bands=true;count=ix.bands.size();}
 U size()const{return count;}
 Job operator[](U i)const{need(i<count,"planner job index");if(from_bands){auto load=ix.bands[i].load;return {i,load.d,load.rows};}
  if(i<RESIDENT)return prefix[i];Job j;transfer(fd,false,narrow(Big(i-RESIDENT)*sizeof(Job)),&j,sizeof j);return j;}
 void push_back(Job j){if(count<RESIDENT){if(prefix.empty())prefix.reserve(RESIDENT);prefix.push_back(j);}else{
   if(fd<0)open_tail();transfer(fd,true,narrow(Big(count-RESIDENT)*sizeof(Job)),&j,sizeof j);}++count;}
 Job pop(){Job j=(*this)[count-1];if(--count<RESIDENT)prefix.pop_back();return j;}
};
// Split ONLY the deficient coarse posting stream. A child is a full shared byte prefix
// plus a closed next-code interval. Code 0 = finite exhaustion (not a raw NUL).
struct Planner {
 // The legacy sampled epoch estimator charges this resident cache size.
 static constexpr U LIMIT=PlanJobs::RESIDENT,WORK=16;
 // Bounded fallback: a non-exact band over the lane slot capacity may split at
 // most this many times along one path; the default route clamps the Route
 // target below slot capacity so this path is only a deterministic guard.
 static constexpr unsigned REFINE_PASSES=2;
 const Route& ix;PlanJobs jobs;bool local_passes=false;U scans=0,exact=0,decodes=0,max_stack=0;double seconds=0;
 explicit Planner(const Route& i):ix(i),jobs(i){}
 Span span(U r,U off)const{auto w=ix.v.word(r);need(off<w.len-(w.next?8:0),"finite offset exceeds owned stride");return {w.p+off,w.len-off,!w.next};}
 unsigned code(Span s,U h)const{need(h<=s.len,"split depth exceeds key");return h==s.len?0:1u+ix.text[s.p+h];}
 U prefix(Span a,Span b,U limit)const{U h=0,n=std::min({a.len,b.len,limit});if(a.p==b.p)return n;while(n-h>=8){U x,y;std::memcpy(&x,ix.text+a.p+h,8);std::memcpy(&y,ix.text+b.p+h,8);
   if(x!=y)return h+std::countr_zero(x^y)/8;
   h+=8;if(!(h%65536))ix.stop.check();}while(h<n && ix.text[a.p+h]==ix.text[b.p+h])++h;return h;}
 template<class F>void visit(const Job& j,F action)const{U got=0;ix.visit(j.band,[&](U r,U off,U token){auto s=span(r,off);
   if(j.filter){if(s.len<j.depth || prefix(s,j.anchor,j.depth)!=j.depth)return;unsigned c=code(s,j.depth);if(c<j.lo || c>j.hi)return;}++got;action(r,off,token,s);});need(got==j.d,"local descriptor interval coverage");}
 void charge(U d){Big sum=Big(decodes)+d;
  // The sampled-route qualification has a separate replay-work contract. PFP
  // allows passes over the deficient posting, not over the dictionary.
  if(!local_passes)need(sum<=Big(WORK)*ix.v.stats.owned,"local replay work bound");
  if(sum>UINT64_MAX && decodes!=UINT64_MAX)std::fprintf(stderr,"PFP_PLAN_NOTE decoded counter saturated\n");
  decodes=U(std::min<Big>(UINT64_MAX,sum));}
 void build(U slots){double t=omp_get_wtime();need(slots,"empty planner arena");PlanJobs pending(ix);
  if(std::all_of(ix.bands.begin(),ix.bands.end(),[&](const Band& b){return b.load.d<=slots;})){
   jobs.use_bands();charge(ix.v.stats.owned);
  }else
  for(U b=0;b<ix.bands.size();++b){const auto& coarse=ix.bands[b];pending.push_back({b,coarse.load.d,coarse.load.rows});
   while(pending.size()){ix.stop.check();Job j=pending.pop();
    if(j.d<=slots){charge(coarse.load.d);jobs.push_back(j);continue;}
    if(j.passes>=REFINE_PASSES){std::fprintf(stderr,"PFP_PLAN_REFINE_REFUSED band=%" PRIu64 " descriptors=%" PRIu64 " slots=%" PRIu64 " passes=%u action=refuse\n",j.band,j.d,slots,j.passes);
     rawview::refuse("planner local refinement exceeds bounded capacity (raise grant or lower target)");}
    ++scans;charge(coarse.load.d);std::array<Load,257> hist{};Span witness{};U h=0,seen=0,mass=0;
    visit(j,[&](U r,U,U,Span s){if(!seen){witness=s;h=s.len;}else{U z=prefix(witness,s,h);if(z<h){h=z;hist.fill({});hist[code(witness,h)]={seen,mass};}}
     U freq=ix.v.after_head(r)-r;auto& c=hist[code(s,h)];++c.d;c.rows+=freq;++seen;mass+=freq;});need(mass==j.rows && (!j.filter || h>=j.depth),"refinement prefix/mass");
    if(hist[0].d==j.d){j.exact=true;j.passes=0;
     // Preserve the input predicate: witness of equality may differ from the ancestor anchor
     // but shares its entire prefix, so substituting it leaves membership unchanged.
     j.anchor=witness;charge(coarse.load.d);jobs.push_back(j);++exact;continue;}
    std::array<Job,257> children;unsigned count=0;for(unsigned i=0;i<hist.size();++i){auto c=hist[i];if(!c.d)continue;
     if(!count || children[count-1].d>slots || c.d>slots-children[count-1].d){children[count++]={b,0,0,witness,h,i,i,true,false};}
     auto& z=children[count-1];z.hi=i;z.d+=c.d;z.rows+=c.rows;}
    need(count>=2,"nonprogressing local split");
    while(count){auto z=children[--count];need(z.d<j.d,"nonshrinking cell");z.passes=j.passes+1;pending.push_back(z);}max_stack=std::max<U>(max_stack,pending.size());
   }}U d=0,rows=0;for(U i=0;i<jobs.size();++i){auto j=jobs[i];d+=j.d;rows+=j.rows;}need(d==ix.v.stats.owned && rows==ix.n,"refined coverage");seconds=omp_get_wtime()-t;}
};
}
