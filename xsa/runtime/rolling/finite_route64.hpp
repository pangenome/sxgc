#pragma once
#include "finite_route_bits.hpp"
namespace route64 {
struct Load {U d=0,rows=0;};
struct Band {unsigned lo,hi; Load load;};
struct Stripe {U lo=0,hi=0,base=0,pages=0,longest=0,counted=0,routed=0;}; // rank-1 slices; virtual coordinates concatenated in same order
struct Route {
 const rawview::View& v;const uint8_t* text;U n,m;int team;rawview::Stop stop;
 std::vector<Stripe> stripe;std::vector<unsigned> band_for;std::vector<Band> bands;std::vector<Layout> slices;Pages pages;
 int fd=-1;U active_lo=0,active_hi=UINT64_MAX,wire=0,transferred=0,array_bound=0;double census_s=0,plan_s=0,encode_s=0,fsync_s=0;
 Route(const rawview::View& view,const uint8_t* src,U len,U ranks,int workers,rawview::Stop guard):v(view),text(src),n(len),m(ranks),team(workers),stop(guard){}
 Route(const Route&)=delete;~Route(){if(fd!=-1)close(fd);}
 static unsigned cell_at(const uint8_t* raw,U len,U off){return raw[off]*257u+(off+1<len?1u+raw[off+1]:0u);}
 template<class F>void heads(const Stripe& s,F visit)const{
  for(U r=s.lo+1;r<=s.hi;++r){if(!(r%8192))stop.check();if(v.is_head(r)){auto w=v.word(r);U owned=w.len-(w.next?8:0);need(owned,"empty representative");visit(r,w,owned);}}}
 template<class F>void offsets(rawview::Word w,U owned,F visit)const{
  const auto* p=text+w.p;
  for(U base=0;base<owned;){U last=base+std::min<U>(owned-base,65536);if(base)stop.check();
   for(U o=base;o<last;++o)visit(o,cell_at(p,w.len,o));
   base=last;}}
 static Big census_arrays(U n,U m,U team){return Big(rawview::budget(n,m,team))+Big(team)*CELL*sizeof(Load)+Big(CELL)*(sizeof(unsigned)+sizeof(Band))+team*sizeof(Stripe)+(1<<20);}
 static Big encoder_bytes(U team,U active_bands){return Big(active_bands)*team*sizeof(Encoder);}
 static Big build_arrays(U n,U m,U team,U nb,U pg,U active_bands){need(active_bands<=nb,"too many active encoders");return census_arrays(n,m,team)+Pages::bytes(pg)+Big(nb)*team*sizeof(Layout)+encoder_bytes(team,active_bands)+Big(team)*sizeof(InBuf)*2;}
 static Big build_arrays(U n,U m,U team,U nb,U pg){return build_arrays(n,m,team,nb,pg,nb);}
 // For the PFP handoff, partition by exact dictionary-offset counts and
 // admit only ranges that can be consumed ONCE. No epoch or replay path.
 struct Disjoint {U posting_cap,slots;};
 void build(const char* newfile,U target,U arrays,U other_files,const Disjoint* disjoint=nullptr){
  stop.check();need(target && (disjoint ? disjoint->posting_cap && disjoint->slots : other_files>=8*m && Big(other_files)<=2*Big(n)),"route target/other scratch");
  Big base=census_arrays(n,m,team);
  need(base<=arrays,"routing census array grant");double t=omp_get_wtime();
  std::vector<Load> counts(CELL*team);stripe.resize(team);band_for.resize(CELL);bands.reserve(CELL);
#pragma omp parallel num_threads(team)
  {int lane=omp_get_thread_num();need(omp_get_num_threads()==team,"route team");auto& s=stripe[lane];s.lo=rawview::cut(m,lane,team);s.hi=rawview::cut(m,lane+1,team);s.pages=s.hi-s.lo;
   auto c=counts.data()+CELL*lane;
   heads(s,[&](U r,auto w,U owned){U freq=v.after_head(r)-r;s.pages+=(owned-1)/PAGE;s.longest=std::max(s.longest,owned);
    offsets(w,owned,[&](U,unsigned key){++s.counted;++c[key].d;c[key].rows+=freq;});});}
  double tc=omp_get_wtime();U page_count=0;for(auto& s:stripe){s.base=page_count;page_count=narrow(Big(page_count)+s.pages);}
  need(Big(page_count)*PAGE<=UINT64_MAX,"route token extent");
  Band band{0,0,{}};U all=0,mass=0;
  for(unsigned i=0;i<CELL;++i){Load cell;for(int lane=0;lane<team;++lane){auto c=counts[CELL*lane+i];cell.d+=c.d;cell.rows+=c.rows;}
   // Never cut a cell. A single over-target cell is a real oversize band, not proof of fit.
   U load=disjoint?band.load.d:band.load.rows,addition=disjoint?cell.d:cell.rows;
   if(disjoint && cell.d>disjoint->slots){std::fprintf(stderr,"pfp: exact two-symbol cell needs %llu dictionary slots, have %llu\n",(unsigned long long)cell.d,(unsigned long long)disjoint->slots);rawview::refuse("increase --sort-memory for the indivisible cell");}
   if(load && addition && (load>target || addition>target-load)){
    band.hi=i;bands.push_back(band);band={i,0,{}};}
   band_for[i]=unsigned(bands.size());band.load.d+=cell.d;band.load.rows+=cell.rows;all+=cell.d;mass+=cell.rows;}
  band.hi=CELL;bands.push_back(band);need(all==v.stats.owned && mass==n && band.load.d,"route census coverage");
  U nb=bands.size(),ns=nb*team;array_bound=narrow(build_arrays(n,m,team,nb,page_count));
  need(array_bound<=arrays,"routing index array grant");slices.resize(ns);pages.allocate(page_count);
  for(int lane=0;lane<team;++lane){for(unsigned i=0;i<CELL;++i){auto& b=slices[band_for[i]*team+lane];auto c=counts[CELL*lane+i];b.count+=c.d;b.rows+=c.rows;}}
  std::vector<Load>().swap(counts);
  for(U b=0;b<nb;++b){if(!(b%1024))stop.check();for(int lane=0;lane<team;++lane){auto& s=slices[b*team+lane];s.place(wire,stripe[lane].pages*PAGE);wire=s.end();}}
  // The posting payload is a temporary in the scratch tree. The cap it is
  // compared against is a LOGICAL budget, not the filesystem, so overshooting
  // it is reported and never refused: what actually bounds the write is the
  // filesystem itself (a short write/ENOSPC below), and every consumer reads
  // the extent this file was ftruncated to.
  need(wire<=INT64_MAX,"descriptor posting extent");
  if(disjoint && wire>disjoint->posting_cap) std::fprintf(stderr,"PFP_POSTING_NOTE wire=%" PRIu64 " posting_cap=%" PRIu64 " over=%" PRIu64 "\n",U(wire),disjoint->posting_cap,U(wire)-disjoint->posting_cap);
  if(!disjoint) need(Big(other_files)+wire<=Big(n)*2,"descriptor postings exceed scratch grant");
  stop.check();
  // Named, fresh scratch, NOT a suffix-row spool. Never open an old output for update.
  // The name carries THIS attempt: the scratch tree is keyed by corpus and map alone, so a
  // retry re-enters it, and a payload left by an interrupted attempt must never collide with
  // O_EXCL. The base name is tried first (it diagnoses the leftover); a stale file is
  // REPORTED and the attempt continues under ".a<pid>_<open-time-ns>", re-stamped on any
  // further collision. Each attempt therefore writes a name no earlier attempt can hold.
  rawview::raise_fd_limit(65536);
  char budget[320],payload[PATH_MAX];int writer=-1,oerr=0;const U requested=U(wire);bool renamed=false;
  std::snprintf(budget,sizeof budget,"wire=%" PRIu64 " posting_cap=%" PRIu64 " other_files=%" PRIu64 " soft_fd_limit=%" PRIu64,
   U(wire),disjoint?disjoint->posting_cap:U(0),other_files,U(rawview::fd_state().soft));
  { // ftruncate only makes the extent sparse: a filesystem without room fails later as an
    // ENOSPC inside a write, far from this open. Refuse capacity HERE, by its own name.
    const rawview::FsFree f=rawview::fs_free(newfile);
    if(f.known && f.free_bytes<requested)
     rawview::refuse_file("posting payload does not fit the filesystem (capacity, not descriptors)",newfile,ENOSPC,requested,budget);}
  for(unsigned attempt=0;attempt<4 && writer<0;++attempt){
   if(!attempt)std::snprintf(payload,sizeof payload,"%s",newfile);
   else {timespec now{};clock_gettime(CLOCK_REALTIME,&now);
    if(std::snprintf(payload,sizeof payload,"%s.a%u_%ld%09ld",newfile,unsigned(getpid()),long(now.tv_sec),long(now.tv_nsec))>=int(sizeof payload))
     rawview::refuse_file("posting payload name too long for PATH_MAX",newfile,ENAMETOOLONG,requested,budget);
    renamed=true;}
   writer=open(payload,O_CLOEXEC|O_EXCL|O_NOFOLLOW|O_RDWR|O_CREAT,0600);oerr=errno;
   if(writer>=0)break;
   if(oerr!=EEXIST)rawview::refuse_file("create new posting payload",payload,oerr,requested,budget);
   std::fprintf(stderr,"PFP_PAYLOAD_STALE attempt=%u action=fresh_name\n",attempt);
   rawview::note_file("create new posting payload",payload,oerr,requested,budget);}
  if(writer<0)rawview::refuse_file("create new posting payload: no fresh name after 4 attempts",payload,oerr,requested,budget);
  if(ftruncate(writer,off_t(wire))!=0){const int e=errno;::close(writer);(void)::unlink(payload);
   rawview::refuse_file("set posting payload extent",payload,e,requested,budget);}
  std::fprintf(stderr,"PFP_PAYLOAD path=%s fresh_name=%u extent=%" PRIu64 "\n",payload,unsigned(renamed),requested);
  // Nothing but this process's descriptor names the private scratch payload, so unlink it
  // now: the extent stays readable through the fd, and an interrupted attempt leaves no
  // file behind for a retry to meet.
  if(disjoint && ::unlink(payload))std::fprintf(stderr,"PFP_PAYLOAD_NOTE unlink failed errno=%d: %s (extent still held by fd)\n",errno,std::strerror(errno));
  double tp=omp_get_wtime();
#pragma omp parallel num_threads(team)
  {int lane=omp_get_thread_num();auto& s=stripe[lane];std::vector<Encoder> enc(nb);U extra=0;
   heads(s,[&](U r,auto w,U owned){U page=s.base+(r-1-s.lo)+extra,more=(owned-1)/PAGE;pages.extras(page+1,more,stop);extra+=more;
    U rel=PAGE*(page-s.base);offsets(w,owned,[&](U off,unsigned key){++s.routed;U b=band_for[key];enc[b].put(writer,slices[b*team+lane],s.pages*PAGE,rel+off,stop);});});
   need(s.hi-s.lo+extra==s.pages,"stripe extra-page total");for(U b=0;b<nb;++b)enc[b].finish(writer,slices[b*team+lane]);}
  pages.finish(m,stop);for(const auto& s:slices)transferred+=8*(s.fmt.low+s.used_high);
  double te=omp_get_wtime();stop.check();
  if(disjoint){fd=writer;census_s=tc-t;plan_s=tp-tc;encode_s=te-tp;return;} // private scratch; no fsync or reopen
  if(fsync(writer)!=0)rawview::refuse_file("sync posting payload",payload,errno,requested,budget);
  struct stat a{},b{};
  if(fstat(writer,&a)!=0 || U(a.st_size)!=wire || a.st_nlink!=1)
   rawview::refuse_file("posting output shape after fsync (size/link count)",payload,errno,requested,budget);
  fd=open(payload,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
  if(fd<0)rawview::refuse_file("reopen posting payload for the handoff",payload,errno,requested,budget);
  if(fstat(fd,&b)!=0 || a.st_dev!=b.st_dev || a.st_ino!=b.st_ino || a.st_size!=b.st_size || b.st_nlink!=1 || close(writer)!=0)
   rawview::refuse_file("posting handoff: reopened file is not the one written",payload,errno,requested,budget);
  stop.check();census_s=tc-t;plan_s=tp-tc;encode_s=te-tp;fsync_s=omp_get_wtime()-te;
 }
 template<class Visit>void visit(U b,Visit action)const{need(b>=active_lo && b<active_hi && b<bands.size() && fd>=0,"route band bounds");stop.check();
  for(int lane=0;lane<team;++lane){auto& s=slices[b*team+lane];auto& span=stripe[lane];
   decode(fd,s,span.pages*PAGE,stop,[&](U rel){U token=span.base*PAGE+rel;auto [rank,off]=pages.locate(token);
    need(rank>span.lo && rank<=span.hi && v.is_head(rank),"posting does not name a head");action(rank,off,token);});}}
};
}
