#pragma once
#include <cinttypes>
#include <memory>
#include <map>
#include "finite_route_bits.hpp"
namespace route64 {
struct Load {U d=0,rows=0;};
// A tuple of seven-digit u64 words, most significant word first. All words
// before the last are common: keep them by reference to one immutable
// dictionary representative, not a variable-length key per posting. [lo,hi)
// bounds the last word; all unexamined less significant words are unrestricted.
struct Band {U lo=0,hi=0; Load load;unsigned depth=0,width=0;U prefix_at=0;};
struct Stripe {U lo=0,hi=0,base=0,pages=0,longest=0,counted=0,routed=0;}; // rank-1 slices; virtual coordinates concatenated in same order
// Same packed EF offsets on either backing. Keep the already-unlinked scratch
// fd for fallback: a larger refinement or a tighter metadata floor can move
// the live extent there once, before any concurrent readers/writers start.
struct PostingRam {
 int scratch=-1; U limit=0;
 ~PostingRam(){if(scratch>=0)close(scratch);}
 U charge(U bytes)const{return scratch<0?0:divup(bytes,4096)*4096;}
 void open(int& fd,U bytes,U cap){
  if(divup(bytes,4096)*4096>cap)return;
  int ram=memfd_create("pfp-postings",MFD_CLOEXEC);
  if(ram<0)return;
  if(ftruncate(ram,off_t(bytes))){close(ram);return;}
  scratch=fd;fd=ram;limit=cap;
 }
 void spill(int& fd){if(scratch<0)return;
  struct stat st{};need(!fstat(fd,&st) && st.st_size>=0,"resident posting extent");
  U bytes=U(st.st_size);need(!ftruncate(scratch,st.st_size),"spill posting extent");
  std::array<char,65536> buf;
  for(U at=0;at<bytes;){U n=std::min<U>(buf.size(),bytes-at);
   transfer(fd,false,at,buf.data(),n);transfer(scratch,true,at,buf.data(),n);at+=n;}
  close(fd);fd=scratch;scratch=-1;
  std::fprintf(stderr,"PFP_POSTING_SPILL bytes=%" PRIu64 " limit=%" PRIu64 "\n",bytes,limit);
 }
};
struct Route {
 const rawview::View& v;const uint8_t* text;U n,m;int team;rawview::Stop stop;
 std::vector<Stripe> stripe;std::vector<Band> bands;std::vector<Layout> slices;Pages pages;
 PostingRam resident;
 int fd=-1;U active_lo=0,active_hi=UINT64_MAX,wire=0,transferred=0,array_bound=0;double census_s=0,plan_s=0,encode_s=0,fsync_s=0;
#ifdef XSA_ROUTE_PROFILE
 bool prof_in_refine=false;int prof_mode=0;
 double prof_init=0,prof_dist=0,prof_hist_scan=0,prof_hist_merge=0,prof_layout=0,prof_release=0;
 double prof_init_lane_sum=0,prof_init_lane_max=0,prof_dist_lane_sum=0,prof_dist_lane_max=0,prof_hist_lane_sum=0,prof_hist_lane_max=0;
 double prof_init_cpu=0,prof_dist_cpu=0,prof_hist_cpu=0,prof_diag=0,prof_diag_cpu=0;
 U prof_init_lanes=0,prof_dist_lanes=0,prof_init_ranges=0,prof_dist_ranges=0,prof_parents=0,prof_children=0,prof_encode_calls=0;
 U prof_scan_visits=0,prof_word_loads=0,prof_after_head_calls=0;
#endif
 Route(const rawview::View& view,const uint8_t* src,U len,U ranks,int workers,rawview::Stop guard):v(view),text(src),n(len),m(ranks),team(workers),stop(guard){}
 int scratch_fd()const{return resident.scratch>=0?resident.scratch:fd;}
 Route(const Route&)=delete;~Route(){if(fd!=-1)close(fd);}
 static constexpr unsigned DIGITS=257,WORD_DIGITS=7,ROOT_WIDTH=2;
 static constexpr unsigned local_width(unsigned w){return (w-1)%WORD_DIGITS+1;}
 static constexpr unsigned word_number(unsigned w){return (w-1)/WORD_DIGITS+1;}
 static constexpr U unit(unsigned width){return U(1)<<(9*(WORD_DIGITS-width));}
 // Level 1: the 256 text bytes plus smaller END require 9 bits at ANY scale.
 // A future u64 phrase-ID alphabet needs MSB-first digit runs (8 x 9 bits
 // per ID), not the little-endian bytes of the ID. Only digit COUNT grows here.
 static unsigned digit(const uint8_t* raw,U len,U off,U at){return at<len-off?1u+raw[off+at]:0;}
 static U key_word(const uint8_t* raw,U len,U off,U start){U k=0;for(unsigned i=0;i<WORD_DIGITS;++i)k+=U(digit(raw,len,off,start+i))*unit(i+1);return k;}
 static U root_key(unsigned c){return (1+c/DIGITS)*unit(1)+(c%DIGITS)*unit(2);}
 static unsigned common_depth(U lo,U hi,unsigned width){unsigned i=0;while(i<width && lo/unit(i+1)==(hi-1)/unit(i+1) && ((lo/unit(i+1))&511))++i;return i;}
 // Full tuple comparison for qualification. In construction the same order is
 // factored: visit parents in order, then digits 0..256 WITHIN that parent.
 bool contains(const Band& b,U pos,U len)const{
  U start=b.width-local_width(b.width);
  for(U j=0;j<start;j+=WORD_DIGITS)if(key_word(text,n,b.prefix_at,j)!=key_word(text,pos+len,pos,j))return false;
  U k=key_word(text,pos+len,pos,start);return b.lo<=k && k<b.hi;
 }
 // Legacy sampled pivots use dense two-symbol ordinals, not our aligned keys.
 static unsigned prefix_ordinal(const uint8_t* raw,U len,U off){return raw[off]*257u+(off+1<len?1u+raw[off+1]:0u);}
 template<class F>void heads(const Stripe& s,F visit)const{
  for(U r=s.lo+1;r<=s.hi;++r){if(!(r%8192))stop.check();if(v.is_head(r)){auto w=v.word(r);U owned=w.len-(w.next?8:0);need(owned,"empty representative");visit(r,w,owned);}}}
 template<class F>void offsets(rawview::Word w,U owned,F visit)const{
  const auto* p=text+w.p;
  for(U base=0;base<owned;){U last=base+std::min<U>(owned-base,65536);if(base)stop.check();
   for(U o=base;o<last;++o)visit(o,prefix_ordinal(p,w.len,o));
   base=last;}}
 // Sparse two-digit root census. Allocate a second-digit page only for a
 // leading byte actually seen in this stripe; it is a histogram, never an
 // indivisible routing or admission unit.
 struct RootCounts {
  using Page=std::array<Load,DIGITS>;
  std::array<std::unique_ptr<Page>,256> pages;
  Load& add(unsigned c){auto& p=pages[c/DIGITS];if(!p)p=std::make_unique<Page>();return (*p)[c%DIGITS];}
  Load get(unsigned c)const{auto& p=pages[c/DIGITS];return p?(*p)[c%DIGITS]:Load{};}
 };
 static Big census_arrays(U n,U m,U team){return Big(rawview::budget(n,m,team))+team*sizeof(Stripe)+(1<<20);}
 // Non-PFP routes still use the original resident rank-view census budget.
 Big route_base(U pg)const{return v.scratch_dir?v.control_bytes()+team*sizeof(Stripe):census_arrays(n,m,team)+Pages::bytes(pg);}
 U route_floor=0;
 void record_rows_floor(U band_bytes,U layout_bytes,U hist_bytes,U extent_map_bytes,U grant){
  if(!v.scratch_dir)return;
  U unit=sizeof(PostingEncoder<1>)+2*sizeof(InBuf),fixed=narrow(route_base(0));
  U floor=narrow(Big(fixed)+band_bytes+layout_bytes+hist_bytes+extent_map_bytes+unit);
  if(floor<=route_floor)return;
  route_floor=floor;
  std::fprintf(stderr,"PFP_ROWS_FLOOR phase=route anonymous_bytes=%" PRIu64 " view_controls=%" PRIu64 " stripes=%zu bands=%" PRIu64 " layouts=%" PRIu64 " histogram=%" PRIu64 " extent_map=%" PRIu64 " encoder_decode=%" PRIu64 " grant=%" PRIu64 "\n",
   floor,v.control_bytes(),team*sizeof(Stripe),band_bytes,layout_bytes,hist_bytes,extent_map_bytes,unit,grant);
 }
 static Big encoder_bytes(U team,U active_bands){return Big(active_bands)*team*sizeof(Encoder);}
 static Big build_arrays(U n,U m,U team,U nb,U pg,U active_bands){need(active_bands<=nb,"too many active encoders");return census_arrays(n,m,team)+Pages::bytes(pg)+Big(nb)*(team*sizeof(Layout)+sizeof(Band))+encoder_bytes(team,active_bands)+Big(team)*sizeof(InBuf)*2;}
 static Big build_arrays(U n,U m,U team,U nb,U pg){return build_arrays(n,m,team,nb,pg,nb);}
 // For the PFP handoff, partition by exact dictionary-offset counts and
 // admit only ranges that can be consumed ONCE. No epoch or replay path.
 struct Disjoint {U posting_cap,slots,resident_limit=0;};
 // Close only between occupied prefixes. An over-target prefix occupies its own
 // range, which is the only posting stream examined at the next digit.
 static void add_prefix(std::vector<Band>& dst,U k,unsigned width,Load z,U target,bool by_slots,U prefix_at=0){
  U weight=by_slots?z.d:z.rows,prev=dst.empty()?0:(by_slots?dst.back().load.d:dst.back().load.rows);
  if(dst.empty() || prev>target || weight>target-prev)dst.push_back({k,k,{}});
  auto& b=dst.back();unsigned local=local_width(width);b.hi=k+unit(local);b.load.d+=z.d;b.load.rows+=z.rows;
  b.width=width;b.prefix_at=prefix_at;b.depth=width-local+common_depth(b.lo,b.hi,local);
 }
 struct Census {U buckets=0,max_bucket=0,bytes=0,visits=0,posting_read=0,multiword_buckets=0,peak_wire=0;unsigned width=ROOT_WIDTH;double seconds=0,root_s=0;};
 // A parent remains readable until all its child streams close. Reuse retired
 // extents before extending the file, coalescing adjacent holes. Each level
 // handles disjoint parents (no raw text, key, or per-occurrence row spools).
 struct PostingSpace {
  std::map<U,U> free; // start -> exclusive end
  void release(U lo,U hi,U& extent){if(lo==hi)return;auto it=free.lower_bound(lo);
   if(it!=free.begin()){auto prev=std::prev(it);if(prev->second==lo){lo=prev->first;free.erase(prev);}}
   if(it!=free.end() && hi==it->first){hi=it->second;free.erase(it);}
   if(hi==extent)extent=lo;else free.emplace(lo,hi);}
  void place(Layout& s,U universe,U& extent){s.place(0,universe);U len=s.end();if(!len)return;
   for(auto i=free.begin();i!=free.end();++i){U at=i->first,end=i->second;if(end-at<len)continue;
    free.erase(i);if(at+len<end)free.emplace(at+len,end);s.low_at=at;s.high_at+=at;return;}
   s.low_at=extent;s.high_at+=extent;extent=s.end();}
 };
 // The byte grant buys concurrent encoding stripes, not permanently live
 // 4 KiB buffers for every (range,stripe). Short-buffer mode has exactly the
 // same contiguous bit streams. Sampled/fragmented files retain BUF writers.
 template<class Work>void encode_stripes(int& writer,U ranges,Big fixed,U grant,Big scratch_limit,U& peak,Work work){
  if(fixed+sizeof(PostingEncoder<1>)+2*sizeof(InBuf)+resident.charge(wire)>grant)resident.spill(writer);
  fixed+=resident.charge(wire);
  auto run=[&]<unsigned N>(){using E=PostingEncoder<N>;Big per=Big(ranges)*sizeof(E)+2*sizeof(InBuf);
   if(fixed+per>grant)return false;
   int lanes=int(std::min<Big>(team,(grant-fixed)/per));array_bound=std::max(array_bound,narrow(fixed+lanes*per));
#ifdef XSA_ROUTE_PROFILE
   double pw=omp_get_wtime();std::vector<double> prof_lane(team,0.0),prof_cpu(team,0.0);
#endif
#pragma omp parallel for num_threads(lanes) schedule(static)
   for(int lane=0;lane<team;++lane){
#ifdef XSA_ROUTE_PROFILE
    double lt=omp_get_wtime();timespec cpu0{},cpu1{};clock_gettime(CLOCK_THREAD_CPUTIME_ID,&cpu0);
#endif
    std::vector<E> enc(ranges);work(lane,enc);
#ifdef XSA_ROUTE_PROFILE
    clock_gettime(CLOCK_THREAD_CPUTIME_ID,&cpu1);prof_lane[lane]=omp_get_wtime()-lt;
    prof_cpu[lane]=(cpu1.tv_sec-cpu0.tv_sec)+1e-9*(cpu1.tv_nsec-cpu0.tv_nsec);
#endif
   }
#ifdef XSA_ROUTE_PROFILE
   double sum=0,mx=0,cpu=0;for(int i=0;i<team;++i){sum+=prof_lane[i];mx=std::max(mx,prof_lane[i]);cpu+=prof_cpu[i];}++prof_encode_calls;
   if(prof_in_refine){prof_dist+=omp_get_wtime()-pw;prof_dist_lanes=std::max<U>(prof_dist_lanes,lanes);prof_dist_ranges=std::max<U>(prof_dist_ranges,ranges);prof_dist_lane_sum+=sum;prof_dist_lane_max=std::max(prof_dist_lane_max,mx);prof_dist_cpu+=cpu;}
   else{prof_init+=omp_get_wtime()-pw;prof_init_lanes=std::max<U>(prof_init_lanes,lanes);prof_init_ranges=std::max<U>(prof_init_ranges,ranges);prof_init_lane_sum+=sum;prof_init_lane_max=std::max(prof_init_lane_max,mx);prof_init_cpu+=cpu;}
#endif
   return true;};
  if(run.template operator()<BUF>() || run.template operator()<8>() || run.template operator()<1>())return;
  // At the last rung only ONE compact encoder must fit, not one per
  // range. A stripe's other cursors live in a sparse, private scratch tail;
  // reset it to zeros between stripes. No key, text, or output row is spilled.
  using E=PostingEncoder<1>;static_assert(std::is_trivially_copyable_v<E>);
  Big floor=fixed+sizeof(E)+2*sizeof(InBuf);
  if(floor>grant){std::fprintf(stderr,"PFP_RADIX_FLOOR fixed=%" PRIu64 " unit=%zu grant=%" PRIu64 "\n",narrow(fixed),sizeof(E)+2*sizeof(InBuf),grant);
   rawview::refuse("single posting cursor and decode buffers exceed remaining grant");}
  struct Cursor {int fd;U start,id=UINT64_MAX;E state{};
   E& operator[](U i){if(i!=id){if(id!=UINT64_MAX)transfer(fd,true,start+id*sizeof(E),&state,sizeof(E));
     transfer(fd,false,start+i*sizeof(E),&state,sizeof(E));id=i;}return state;}};
  resident.spill(writer); // cursor tails are sparse disk workspace, never unpriced RAM
  U end=narrow(Big(wire)+Big(ranges)*sizeof(E));need(end<=INT64_MAX && end<=scratch_limit,"posting cursor scratch extent");
  array_bound=std::max(array_bound,narrow(floor));peak=std::max(peak,end);
  for(int lane=0;lane<team;++lane){need(!ftruncate(writer,wire) && !ftruncate(writer,end),"new posting cursor tail");Cursor cursor{writer,wire};work(lane,cursor);}
  need(!ftruncate(writer,wire),"retire posting cursor tail");
 }
 // Repartition just a heavy parent's monotone posting streams. Two bounded
 // sequential decodes: count the next digit, then distribute to the new EF
 // intervals. No scan of unrelated dictionary offsets, even at mixed depths.
 void refine(int& writer,U target,bool by_slots,U arrays,U other_files,Census& c){
  PostingSpace space;c.peak_wire=std::max(c.peak_wire,wire);
  auto weight=[&](Load z){return by_slots?z.d:z.rows;};
  if(std::none_of(bands.begin(),bands.end(),[&](const Band& b){return weight(b.load)>target;}))return;
  // Drain one root at a time, children pushed in reverse digit order. A unary
  // non-END step advances through a FINITE key without growing the stack or
  // rewriting postings. A split shrinks the heavy child; END proves equality.
  std::vector<Band> leaves,pending;std::vector<Layout> layouts,todo,src(team);
  auto finish=[&](const Band& b,const Layout* s){leaves.push_back(b);layouts.insert(layouts.end(),s,s+team);};
  for(U i=0;i<bands.size();++i){auto root=slices.data()+i*team;
   if(weight(bands[i].load)<=target){finish(bands[i],root);continue;}
   pending.push_back(bands[i]);todo.insert(todo.end(),root,root+team);
   while(!pending.empty()){
    const Band parent=pending.back();pending.pop_back();std::copy(todo.end()-team,todo.end(),src.begin());todo.resize(todo.size()-team);
    if(weight(parent.load)<=target){finish(parent,src.data());continue;}
    const unsigned previous=parent.width;
    need(parent.hi-parent.lo==unit(local_width(previous)),"over-target range is not one radix prefix");
    if(parent.depth<previous || previous==UINT_MAX){
     bool equal=parent.depth<previous; // END is followed by implicit zeros forever.
     if(!equal){ // At the journal limit distinguish exhausted keys from a real unexamined tail.
      equal=true;for(int lane=0;lane<team && equal;++lane){auto& s=stripe[lane];decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){
       auto [r,off]=pages.locate(s.base*PAGE+rel);if(v.word(r).len-off>previous)equal=false;});}}
     std::fprintf(stderr,"PFP_RADIX_NOTE w=%u word=%u lo=%" PRIu64 " hi=%" PRIu64 " bucket=%" PRIu64 " target=%" PRIu64 " action=keep_whole reason=%s\n",
      previous,word_number(previous),parent.lo,parent.hi,weight(parent.load),target,equal?"identical_complete_finite_keys resolution=successor_rank":"representation_limit unexamined_digits=1 limit=journal_unsigned_depth");
     c.max_bucket=std::max(c.max_bucket,weight(parent.load));finish(parent,src.data());continue;
    }
    unsigned width=previous+1,local=local_width(width);c.width=std::max(c.width,width);
    auto scan=[&](int lane,auto visit){auto& s=stripe[lane];U cached_rank=0;rawview::Word w{};decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){
     auto [rank,off]=pages.locate(s.base*PAGE+rel);
#ifdef XSA_ROUTE_PROFILE
     ++prof_scan_visits;
#endif
     if(rank!=cached_rank){w=v.word(rank);cached_rank=rank;
#ifdef XSA_ROUTE_PROFILE
      ++prof_word_loads;
#endif
     }
     visit(rel,rank,digit(text+w.p,w.len,off,previous),w.p+off);});};
#ifdef XSA_ROUTE_PROFILE
    auto prof_scan=[&](int lane,auto visit){auto& s=stripe[lane];
     if(prof_mode==1){decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){auto [rank,off]=pages.locate(s.base*PAGE+rel);(void)rank;(void)off;});return;}
     if(prof_mode==2){decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){auto [rank,off]=pages.locate(s.base*PAGE+rel);auto w=v.word(rank);(void)off;(void)w;});return;}
     if(prof_mode==3){decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){auto [rank,off]=pages.locate(s.base*PAGE+rel);auto w=v.word(rank);visit(rel,rank,digit(text+w.p,w.len,off,previous),w.p+off);});return;}
     scan(lane,visit);};
    auto prof_diag_scan=[&](int lane){auto& s=stripe[lane];
     if(prof_mode==5){scan(lane,[&](U,U,unsigned,U){});return;}
     if(prof_mode==6){std::array<Load,DIGITS> dh{};U rr=0,rv=0;scan(lane,[&](U,U r,unsigned d,U pos){auto& z=dh[d];++z.d;if(r!=rr){rr=r;rv=v.after_head(r)-r;}z.rows+=rv;(void)pos;});return;}
     if(prof_mode==1){decode(writer,src[lane],s.pages*PAGE,stop,[&](U){});return;}
     if(prof_mode==2){decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){auto [rank,off]=pages.locate(s.base*PAGE+rel);(void)rank;(void)off;});return;}
     if(prof_mode==3){decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){auto [rank,off]=pages.locate(s.base*PAGE+rel);auto w=v.word(rank);(void)off;(void)w;});return;}
     decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){auto [rank,off]=pages.locate(s.base*PAGE+rel);auto w=v.word(rank);(void)digit(text+w.p,w.len,off,previous);});};
#else
#define prof_scan scan
#endif
    double t=omp_get_wtime();std::vector<std::array<Load,DIGITS>> hist(team);U bytes=0,witness=UINT64_MAX;
#ifdef XSA_ROUTE_PROFILE
    std::vector<double> prof_lane(team,0.0),prof_cpu(team,0.0);
#endif
#pragma omp parallel for num_threads(team) reduction(+:bytes) reduction(min:witness)
    for(int lane=0;lane<team;++lane){
#ifdef XSA_ROUTE_PROFILE
     double lt=omp_get_wtime();timespec cpu0{},cpu1{};clock_gettime(CLOCK_THREAD_CPUTIME_ID,&cpu0);
#endif
     U rows_rank=0,rows_value=0;
     scan(lane,[&](U,U r,unsigned d,U pos){auto& z=hist[lane][d];++z.d;if(r!=rows_rank){rows_rank=r;rows_value=v.after_head(r)-r;
#ifdef XSA_ROUTE_PROFILE
      ++prof_after_head_calls;
#endif
     }z.rows+=rows_value;bytes+=d!=0;
      if(local==1)witness=std::min(witness,pos);});
#ifdef XSA_ROUTE_PROFILE
     clock_gettime(CLOCK_THREAD_CPUTIME_ID,&cpu1);prof_lane[lane]=omp_get_wtime()-lt;
     prof_cpu[lane]=(cpu1.tv_sec-cpu0.tv_sec)+1e-9*(cpu1.tv_nsec-cpu0.tv_nsec);
#endif
    }
#ifdef XSA_ROUTE_PROFILE
    {double sum=0,mx=0,cpu=0;for(int i=0;i<team;++i){sum+=prof_lane[i];mx=std::max(mx,prof_lane[i]);cpu+=prof_cpu[i];}prof_hist_lane_sum+=sum;prof_hist_lane_max=std::max(prof_hist_lane_max,mx);prof_hist_cpu+=cpu;}
    prof_hist_scan+=omp_get_wtime()-t;++prof_parents;
#endif
    c.seconds+=omp_get_wtime()-t;c.bytes+=bytes;c.visits+=parent.load.d;
#ifdef XSA_ROUTE_PROFILE
    if(prof_mode){double dt=omp_get_wtime();std::vector<double> dcpu(team,0.0);
#pragma omp parallel for num_threads(team) schedule(static)
     for(int lane=0;lane<team;++lane){timespec c0{},c1{};clock_gettime(CLOCK_THREAD_CPUTIME_ID,&c0);prof_diag_scan(lane);clock_gettime(CLOCK_THREAD_CPUTIME_ID,&c1);dcpu[lane]=(c1.tv_sec-c0.tv_sec)+1e-9*(c1.tv_nsec-c0.tv_nsec);}
     prof_diag+=omp_get_wtime()-dt;for(double x:dcpu)prof_diag_cpu+=x;}
#endif
    for(int lane=0;lane<team;++lane)c.posting_read+=8*(src[lane].fmt.low+src[lane].used_high);
    // Opening a new word fixes the entire tuple of preceding words. Save one
    // witness for that prefix; no key extension or comparison in other buckets.
    U base=local==1?0:parent.lo,prefix_at=local==1?witness:parent.prefix_at;
    std::vector<Band> children;std::array<unsigned,DIGITS> child{};Load total;
#ifdef XSA_ROUTE_PROFILE
    double tm=omp_get_wtime();
#endif
    --c.buckets;U max_child=0;
    for(unsigned d=0;d<DIGITS;++d){Load z;for(auto& h:hist){z.d+=h[d].d;z.rows+=h[d].rows;}if(!z.d)continue;
     add_prefix(children,base+U(d)*unit(local),width,z,target,by_slots,prefix_at);child[d]=children.size()-1;
     total.d+=z.d;total.rows+=z.rows;++c.buckets;max_child=std::max(max_child,weight(z));if(weight(z)<=target)c.max_bucket=std::max(c.max_bucket,weight(z));}
    need(total.d==parent.load.d && total.rows==parent.load.rows,"radix child coverage");
#ifdef XSA_ROUTE_PROFILE
    prof_hist_merge+=omp_get_wtime()-tm;tm=omp_get_wtime();
#endif
    if(local==1){c.multiword_buckets+=previous==WORD_DIGITS;
     std::fprintf(stderr,"PFP_RADIX_EXTEND w=%u word=%u next_word=%u bucket=%" PRIu64 " target=%" PRIu64 " max_child=%" PRIu64 " child_ranges=%zu\n",
      previous,word_number(previous),word_number(width),weight(parent.load),target,max_child,children.size());}
    std::vector<Layout> dest(children.size()*team);
    if(children.size()==1){std::copy(src.begin(),src.end(),dest.begin());}else{
     for(int lane=0;lane<team;++lane)for(unsigned d=0;d<DIGITS;++d){auto& z=dest[child[d]*team+lane];z.count+=hist[lane][d].d;z.rows+=hist[lane][d].rows;}
     for(U j=0;j<children.size();++j)for(int lane=0;lane<team;++lane){auto& z=dest[j*team+lane];space.place(z,stripe[lane].pages*PAGE,wire);}
     need(wire<=INT64_MAX && (by_slots || Big(other_files)+wire<=2*Big(n)),"refined posting scratch extent");
     if(resident.charge(wire)>resident.limit)resident.spill(writer);
     c.peak_wire=std::max(c.peak_wire,wire);need(!ftruncate(writer,off_t(wire)),"extend refined posting payload");
     U band_bytes=(bands.capacity()+leaves.capacity()+pending.capacity()+children.capacity())*sizeof(Band);
     U layout_bytes=(slices.capacity()+layouts.capacity()+todo.capacity()+src.capacity()+dest.capacity())*sizeof(Layout);
     U hist_bytes=team*DIGITS*sizeof(Load),extent_map_bytes=space.free.size()*64;
     Big fixed=route_base(pages.count)+band_bytes+layout_bytes+hist_bytes+extent_map_bytes;
     record_rows_floor(band_bytes,layout_bytes,hist_bytes,extent_map_bytes,arrays);
#ifdef XSA_ROUTE_PROFILE
     prof_layout+=omp_get_wtime()-tm;prof_children+=children.size();prof_in_refine=true;
#endif
     encode_stripes(writer,children.size(),fixed,arrays,by_slots?Big(INT64_MAX):2*Big(n)-other_files,c.peak_wire,[&](int lane,auto& enc){scan(lane,[&](U rel,U,unsigned d,U){U j=child[d];enc[j].put(writer,dest[j*team+lane],stripe[lane].pages*PAGE,rel,stop);});
      for(U j=0;j<children.size();++j)enc[j].finish(writer,dest[j*team+lane]);});
#ifdef XSA_ROUTE_PROFILE
     prof_in_refine=false;tm=omp_get_wtime();
#endif
     for(int lane=0;lane<team;++lane)space.release(src[lane].low_at,src[lane].end(),wire);
#ifdef XSA_ROUTE_PROFILE
     prof_release+=omp_get_wtime()-tm;
#endif
    }
    for(U j=children.size();j--;){pending.push_back(children[j]);todo.insert(todo.end(),dest.begin()+j*team,dest.begin()+(j+1)*team);}
   }
  }
  bands.swap(leaves);slices.swap(layouts);
  need(!ftruncate(writer,off_t(wire)),"trim retired radix postings");
  bands.shrink_to_fit();slices.shrink_to_fit();
 }
 void build(const char* newfile,U target,U arrays,U other_files,const Disjoint* disjoint=nullptr){
  stop.check();need(target && (disjoint ? disjoint->posting_cap && disjoint->slots : other_files>=8*m && Big(other_files)<=2*Big(n)),"route target/other scratch");
  double t=omp_get_wtime();
#ifdef XSA_ROUTE_PROFILE
  if(const char* e=std::getenv("XSA_ROUTE_PROF_MODE"))prof_mode=std::atoi(e);
#endif
  std::vector<RootCounts> counts(team);stripe.resize(team);
#pragma omp parallel num_threads(team)
  {int lane=omp_get_thread_num();need(omp_get_num_threads()==team,"route team");auto& s=stripe[lane];s.lo=rawview::cut(m,lane,team);s.hi=rawview::cut(m,lane+1,team);s.pages=s.hi-s.lo;
   auto& c=counts[lane];
   heads(s,[&](U r,auto w,U owned){U freq=v.after_head(r)-r;s.pages+=(owned-1)/PAGE;s.longest=std::max(s.longest,owned);
    offsets(w,owned,[&](U,unsigned key){++s.counted;auto& z=c.add(key);++z.d;z.rows+=freq;});});}
  double tc=omp_get_wtime();U page_count=0;for(auto& s:stripe){s.base=page_count;page_count=narrow(Big(page_count)+s.pages);}
  need(Big(page_count)*PAGE<=UINT64_MAX,"route token extent");
  // Logical source bytes, not mmap faults: every root reads two bytes except
  // the final byte of the unique terminal phrase, whose second digit is END.
  Census census;census.seconds=census.root_s=tc-t;census.bytes=2*v.stats.owned-1;U all=0,mass=0;
  for(unsigned i=0;i<256*DIGITS;++i){Load z;for(int lane=0;lane<team;++lane){auto c=counts[lane].get(i);z.d+=c.d;z.rows+=c.rows;}
   if(!z.d)continue;
   add_prefix(bands,root_key(i),ROOT_WIDTH,z,target,disjoint);++census.buckets;
   U weight=disjoint?z.d:z.rows;if(weight<=target)census.max_bucket=std::max(census.max_bucket,weight);all+=z.d;mass+=z.rows;}
  need(all==v.stats.owned && mass==n && !bands.empty(),"route census coverage");
  bands.shrink_to_fit();
  U nb=bands.size(),ns=nb*team;slices.resize(ns);pages.allocate(page_count,v.scratch_dir);
  // One root-key -> band lookup for the encoder hot path. Bands are whole
  // two-digit root prefixes, so the binary search the first encode used is
  // just a 65792-entry table.
  std::vector<uint32_t> root_band(256*DIGITS);
  {U j=0;for(unsigned i=0;i<256*DIGITS;++i){U k=root_key(i);while(j<nb && k>=bands[j].hi)++j;
    root_band[i]=j;}}
  for(int lane=0;lane<team;++lane){U j=0;for(unsigned i=0;i<256*DIGITS;++i){auto c=counts[lane].get(i);if(!c.d)continue;
   while(root_key(i)>=bands[j].hi)++j;
   auto& b=slices[j*team+lane];b.count+=c.d;b.rows+=c.rows;}}
  std::vector<RootCounts>().swap(counts);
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
  if(disjoint && disjoint->resident_limit)resident.open(writer,wire,disjoint->resident_limit);
  double tp=omp_get_wtime();Big fixed=route_base(page_count)+Big(nb)*sizeof(Band)+Big(ns)*sizeof(Layout);
  record_rows_floor(nb*sizeof(Band),ns*sizeof(Layout),0,0,arrays);
  encode_stripes(writer,nb,fixed,arrays,disjoint?Big(INT64_MAX):2*Big(n)-other_files,census.peak_wire,[&](int lane,auto& enc){auto& s=stripe[lane];U extra=0;
   heads(s,[&](U r,auto w,U owned){U page=s.base+(r-1-s.lo)+extra,more=(owned-1)/PAGE;pages.extras(page+1,more,stop);extra+=more;
    U rel=PAGE*(page-s.base);offsets(w,owned,[&](U off,unsigned key){++s.routed;U b=root_band[key];enc[b].put(writer,slices[b*team+lane],s.pages*PAGE,rel+off,stop);});});
   need(s.hi-s.lo+extra==s.pages,"stripe extra-page total");for(U b=0;b<nb;++b)enc[b].finish(writer,slices[b*team+lane]);});
  pages.finish(m,stop);if(v.scratch_dir){pages.flags_mem.advise(MADV_RANDOM);pages.dir_mem.advise(MADV_RANDOM);}
  refine(writer,target,disjoint,arrays,other_files,census);
  if(disjoint && census.peak_wire>disjoint->posting_cap)std::fprintf(stderr,"PFP_POSTING_NOTE peak=%" PRIu64 " posting_cap=%" PRIu64 "\n",census.peak_wire,disjoint->posting_cap);
  std::fprintf(stderr,"PFP_RADIX w=%u buckets=%" PRIu64 " ranges=%zu max_bucket=%" PRIu64 " depth_passes=%u grant=%" PRIu64 " dictionary=%" PRIu64 " census_bytes=%" PRIu64 " census_s=%.6f refined_offsets=%" PRIu64 " census_posting_bytes=%" PRIu64 " posting_extent=%" PRIu64 " posting_peak=%" PRIu64 " source=rank_view_heads root_offsets=%" PRIu64 " root_census_s=%.6f census_unit=logical_key_bytes max_depth_used=%u multiword_buckets=%" PRIu64 " target=%" PRIu64 "\n",
   census.width,census.buckets,bands.size(),census.max_bucket,census.width-1,arrays,v.stats.groups,census.bytes,census.seconds,census.visits,census.posting_read,wire,census.peak_wire,v.stats.owned,census.root_s,census.width,census.multiword_buckets,target);
  for(const auto& s:slices)transferred+=8*(s.fmt.low+s.used_high);
  double te=omp_get_wtime();stop.check();
  if(disjoint){fd=writer;census_s=tc-t;plan_s=tp-tc;encode_s=te-tp;
#ifdef XSA_ROUTE_PROFILE
   std::fprintf(stderr,"PFP_ROUTE_PROFILE init=%.6f init_lane_sum=%.6f init_cpu=%.6f init_lane_max=%.6f init_lanes=%" PRIu64 " init_ranges=%" PRIu64 " refine_hist_scan=%.6f hist_lane_sum=%.6f hist_cpu=%.6f hist_lane_max=%.6f hist_merge=%.6f layout=%.6f dist=%.6f dist_lane_sum=%.6f dist_cpu=%.6f dist_lane_max=%.6f dist_lanes=%" PRIu64 " dist_ranges=%" PRIu64 " release=%.6f parents=%" PRIu64 " children=%" PRIu64 " encode_calls=%" PRIu64 "\n",
    prof_init,prof_init_lane_sum,prof_init_cpu,prof_init_lane_max,prof_init_lanes,prof_init_ranges,prof_hist_scan,prof_hist_lane_sum,prof_hist_cpu,prof_hist_lane_max,prof_hist_merge,prof_layout,prof_dist,prof_dist_lane_sum,prof_dist_cpu,prof_dist_lane_max,prof_dist_lanes,prof_dist_ranges,prof_release,prof_parents,prof_children,prof_encode_calls);
   std::fprintf(stderr,"PFP_ROUTE_COUNTS scan_visits=%" PRIu64 " word_loads=%" PRIu64 " after_head_calls=%" PRIu64 "\n",prof_scan_visits,prof_word_loads,prof_after_head_calls);
   std::fprintf(stderr,"PFP_ROUTE_DIAG mode=%d diag_wall=%.6f diag_cpu=%.6f\n",prof_mode,prof_diag,prof_diag_cpu);
#endif
   return;} // private scratch; no fsync or reopen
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
