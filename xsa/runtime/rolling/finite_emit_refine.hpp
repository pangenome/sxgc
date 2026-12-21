#pragma once
#include "finite_emit_rows.hpp"
namespace finiteemit {
struct Span {U p=0,len=0;bool terminal=false;};
struct Job {U band=0,d=0,rows=0;Span anchor{};U depth=0;unsigned lo=0,hi=256;bool filter=false,exact=false;unsigned passes=0;};
#ifdef PFP_PAGED_ROUTE_DIRECTORY
// Immutable plan shared by every Emit lane for one Route. Fit-only plans read
// the paged band directory directly (no per-lane job copy); refined plans keep
// at most plan_cache_jobs records resident and spill the tail beside the
// postings. All fields are read-only after publication.
struct SharedPlanData {
 const Route* route=nullptr;bool from_bands=false;
 U count=0,slots=0,scans=0,exact=0,decodes=0,max_stack=0,plan_cache_jobs=0;
 double seconds=0;
 std::vector<Job> prefix;int fd=-1;
 ~SharedPlanData(){if(fd>=0)::close(fd);}
 Job at(U i)const{need(i<count,"shared planner job index");
  if(from_bands){const auto load=route->band(i).load;return {i,load.d,load.rows};}
  if(i<prefix.size())return prefix[size_t(i)];
  need(fd>=0,"shared planner tail missing");Job j;
  transfer(fd,false,narrow(Big(i-prefix.size())*sizeof(Job)),&j,sizeof j);return j;}
 U size()const{return count;}
 U resident_bytes()const{return narrow(Big(prefix.size())*sizeof(Job));}
};
#endif
// Fit-only plans are already indexed by the route. For a refined plan keep a
// bounded resident prefix; excess leaves (or DFS stack entries) are metadata,
// not keys or rows. Spill them beside the postings, never into a global /tmp.
template<class RouteT>
class PlanJobsT {
 const RouteT& ix;std::vector<Job> prefix;U count=0;int fd=-1;bool from_bands=false;
#ifdef PFP_PAGED_ROUTE_DIRECTORY
 std::shared_ptr<const SharedPlanData> shared;
#endif
 void open_tail(){char link[64],path[PATH_MAX];std::snprintf(link,sizeof link,"/proc/self/fd/%d",ix.scratch_fd());
  ssize_t len=readlink(link,path,sizeof(path)-1);need(len>0 && size_t(len)<sizeof(path)-1,"locate planner scratch next to posting file");path[len]=0;
  std::string name(path);name.resize(name.rfind('/')+1);name+=".emit-plan-XXXXXX";
  fd=mkostemp(name.data(),O_CLOEXEC);if(fd<0)rawview::refuse_file("create planner overflow metadata",name.c_str(),errno,sizeof(Job),"one job per excess leaf");
  need(!unlink(name.c_str()),"unlink private planner metadata");}
 public:
 static constexpr U RESIDENT=16384;
 explicit PlanJobsT(const RouteT& i):ix(i){} ~PlanJobsT(){if(fd>=0)close(fd);} PlanJobsT(const PlanJobsT&)=delete;
 void use_bands(){from_bands=true;count=ix.band_count();}
 U size()const{
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(shared)return shared->size();
#endif
  return count;}
 Job operator[](U i)const{
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(shared)return shared->at(i);
#endif
  need(i<count,"planner job index");if(from_bands){auto load=ix.band(i).load;return {i,load.d,load.rows};}
  if(i<RESIDENT)return prefix[i];Job j;transfer(fd,false,narrow(Big(i-RESIDENT)*sizeof(Job)),&j,sizeof j);return j;}
#ifdef PFP_PAGED_ROUTE_DIRECTORY
 bool shared_mode()const{return bool(shared);}
 bool from_band_mode()const{return from_bands;}
 void adopt(std::shared_ptr<const SharedPlanData> s){
  if(fd>=0){::close(fd);fd=-1;}prefix.clear();from_bands=false;count=0;shared=std::move(s);}
 // Freeze this built plan into an immutable shared object. A smaller plan
 // cache spills the excess prefix into a private unlinked tail file beside the
 // postings; the source records are exact and the tail record order is lexical.
 std::shared_ptr<const SharedPlanData> freeze(U cache_jobs,U slots_used,U scans,U exact,U decodes,
                                              U max_stack,double seconds){
  need(!shared && count,"freeze empty or already-shared planner");
  auto d=std::make_shared<SharedPlanData>();
  d->route=&ix;d->from_bands=from_bands;d->count=count;d->slots=slots_used;
  d->scans=scans;d->exact=exact;d->decodes=decodes;d->max_stack=max_stack;d->seconds=seconds;
  d->plan_cache_jobs=cache_jobs;
  if(from_bands){return d;}
  const U keep=std::min<U>(cache_jobs,count);
  auto source=[&](U i)->Job{if(i<prefix.size())return prefix[size_t(i)];
   need(fd>=0,"planner tail source missing");Job j;
   transfer(fd,false,narrow(Big(i-RESIDENT)*sizeof(Job)),&j,sizeof j);return j;};
  if(count<=keep){
   d->prefix=std::move(prefix);d->fd=fd;fd=-1;prefix.clear();
   need(d->prefix.size()==count,"planner resident prefix coverage");
   return d;
  }
  // Either keep the existing resident prefix + tail, or spill from `keep`.
  if(keep==prefix.size() && fd>=0){
   d->prefix=std::move(prefix);d->fd=fd;fd=-1;prefix.clear();return d;
  }
  if(prefix.size()<=keep && fd>=0){
   // keep at most prefix.size() resident; tail already starts at RESIDENT==prefix.size().
   d->prefix=std::move(prefix);d->fd=fd;fd=-1;prefix.clear();return d;
  }
  char link[64],path[PATH_MAX];std::snprintf(link,sizeof link,"/proc/self/fd/%d",ix.scratch_fd());
  ssize_t len=readlink(link,path,sizeof(path)-1);
  need(len>0 && size_t(len)<sizeof(path)-1,"locate shared planner scratch next to posting file");path[len]=0;
  std::string name(path);name.resize(name.rfind('/')+1);name+=".emit-shared-plan-XXXXXX";
  int tail=mkstemp(name.data());if(tail<0)rawview::refuse_file("create shared planner tail",name.c_str(),errno,sizeof(Job),"one job per excess leaf");
  (void)fcntl(tail,F_SETFD,FD_CLOEXEC);
  need(!unlink(name.c_str()),"unlink private shared planner tail");
  for(U i=keep;i<count;++i){Job j=source(i);transfer(tail,true,narrow(Big(i-keep)*sizeof(Job)),&j,sizeof j);}
  if(fd>=0){::close(fd);fd=-1;}
  prefix.resize(size_t(keep));d->prefix=std::move(prefix);prefix.clear();d->fd=tail;
  return d;
 }
#endif
 void push_back(Job j){if(count<RESIDENT){if(prefix.empty())prefix.reserve(RESIDENT);prefix.push_back(j);}else{
   if(fd<0)open_tail();transfer(fd,true,narrow(Big(count-RESIDENT)*sizeof(Job)),&j,sizeof j);}++count;}
 Job pop(){Job j=(*this)[count-1];if(--count<RESIDENT)prefix.pop_back();return j;}
};
// Split ONLY the deficient coarse posting stream. A child is a full shared byte prefix
// plus a closed next-code interval. Code 0 = finite exhaustion (not a raw NUL).
template<class RouteT>
struct PlannerT {
 // The legacy sampled epoch estimator charges this resident cache size.
 static constexpr U LIMIT=PlanJobsT<RouteT>::RESIDENT,WORK=16;
 // Bounded fallback: a non-exact band over the lane slot capacity may split at
 // most this many times along one path; the default route clamps the Route
 // target below slot capacity so this path is only a deterministic guard.
 static constexpr unsigned REFINE_PASSES=2;
 const RouteT& ix;PlanJobsT<RouteT> jobs;bool local_passes=false;U scans=0,exact=0,decodes=0,max_stack=0;double seconds=0;
 explicit PlannerT(const RouteT& i):ix(i),jobs(i){}
#ifdef PFP_PAGED_ROUTE_DIRECTORY
 std::shared_ptr<const SharedPlanData> shared_plan;
 void publish_shared(U cache_jobs,U slots_used){need(!shared_plan,"shared plan already published");
  shared_plan=jobs.freeze(cache_jobs,slots_used,scans,exact,decodes,max_stack,seconds);jobs.adopt(shared_plan);}
 void adopt_shared(std::shared_ptr<const SharedPlanData> s){need(s && s->count,"empty shared plan adoption");
  shared_plan=std::move(s);jobs.adopt(shared_plan);scans=shared_plan->scans;exact=shared_plan->exact;
  decodes=shared_plan->decodes;max_stack=shared_plan->max_stack;seconds=shared_plan->seconds;}
#endif
 Span span(U r,U off)const{rawview::Word w;if constexpr(requires{ix.v.word_for_span(r);})w=ix.v.word_for_span(r);else w=ix.v.word(r);need(off<w.len-(w.next?8:0),"finite offset exceeds owned stride");return {w.p+off,w.len-off,!w.next};}
 // W105: batched form of span() for independent (rank, offset) pairs.  Exact
 // same fields/assertions; a lane overlaps the ordinal/id/offset load latency.
 void span_batch(const U* ranks,const U* offs,U n,Span* out)const{
  for(U b=0;b<n;b+=64){const U m=std::min<U>(64,n-b);
   U p[64],l[64],nx[64];
   if constexpr(requires(const U* rr,const U* oo,U* pp,U* ll,U* nn,U mm){ix.v.span_batch_offsets(rr,oo,pp,ll,nn,mm);}){
    ix.v.span_batch_offsets(ranks+b,offs+b,p,l,nx,m);
   }else{
    for(U i=0;i<m;++i){Span s=span(ranks[b+i],offs[b+i]);p[i]=s.p;l[i]=s.len;nx[i]=s.terminal?U(0):U(1);}
   }
   for(U i=0;i<m;++i)out[b+i]={p[i],l[i],nx[i]==0};
  }
 }
 unsigned code(Span s,U h)const{need(h<=s.len,"split depth exceeds key");return h==s.len?0:1u+ix.text[s.p+h];}
 U prefix(Span a,Span b,U limit)const{U h=0,n=std::min({a.len,b.len,limit});if(a.p==b.p)return n;while(n-h>=8){U x,y;std::memcpy(&x,ix.text+a.p+h,8);std::memcpy(&y,ix.text+b.p+h,8);
   if(x!=y)return h+std::countr_zero(x^y)/8;
   h+=8;if(!(h%65536))ix.stop.check();}while(h<n && ix.text[a.p+h]==ix.text[b.p+h])++h;return h;}
 template<class F>void visit(const Job& j,F action)const{U got=0;ix.visit(j.band,[&](U r,U off,U token){auto s=span(r,off);
   if(j.filter){if(s.len<j.depth || prefix(s,j.anchor,j.depth)!=j.depth)return;unsigned c=code(s,j.depth);if(c<j.lo || c>j.hi)return;}++got;action(r,off,token,s);});need(got==j.d,"local descriptor interval coverage");}
 template<class F>void visit_batched(const Job& j,F action)const{
  U got=0;U br[64],bo[64],bt[64];U bn=0;
  auto flush=[&](){if(!bn)return;Span sp[64];span_batch(br,bo,bn,sp);
   for(U k=0;k<bn;++k){const Span& s=sp[k];
    if(j.filter){if(s.len<j.depth || prefix(s,j.anchor,j.depth)!=j.depth)continue;unsigned c=code(s,j.depth);if(c<j.lo || c>j.hi)continue;}
    ++got;action(br[k],bo[k],bt[k],s);}
   bn=0;};
  ix.visit(j.band,[&](U r,U off,U token){br[bn]=r;bo[bn]=off;bt[bn]=token;++bn;if(bn==64)flush();});
  flush();need(got==j.d,"local descriptor interval coverage");
 }
 void charge(U d){Big sum=Big(decodes)+d;
  // The sampled-route qualification has a separate replay-work contract. PFP
  // allows passes over the deficient posting, not over the dictionary.
  if(!local_passes)need(sum<=Big(WORK)*ix.v.stats.owned,"local replay work bound");
  if(sum>UINT64_MAX && decodes!=UINT64_MAX)std::fprintf(stderr,"PFP_PLAN_NOTE decoded counter saturated\n");
  decodes=U(std::min<Big>(UINT64_MAX,sum));}
 void build(U slots){double t=omp_get_wtime();need(slots,"empty planner arena");PlanJobsT<RouteT> pending(ix);
  bool fit=true;for(U b=0;b<ix.band_count();++b)if(ix.band(b).load.d>slots){fit=false;break;}
  if(fit){
   jobs.use_bands();charge(ix.v.stats.owned);
  }else
  for(U b=0;b<ix.band_count();++b){const Band coarse=ix.band(b);pending.push_back({b,coarse.load.d,coarse.load.rows});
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
   }}U d=0,rows=0;for(U i=0;i<jobs.size();++i){auto j=jobs[i];d+=j.d;rows+=j.rows;}need(d==ix.v.stats.owned && rows==ix.row_total,"refined coverage");seconds=omp_get_wtime()-t;}
};
using PlanJobs = PlanJobsT<route64::Route>;
using Planner = PlannerT<route64::Route>;
}
