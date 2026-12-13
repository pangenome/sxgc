#pragma once
#include "finite_emit_refine.hpp"
#include "finite_tile_pipe64.hpp"
#include "finite_cache_order64.hpp"
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <memory>
namespace finiteemit {
// One arena record: the representative's first bytes past the band's known
// prefix (big-endian, zero-padded) and the packed dictionary code. Sixteen
// bytes is what the row planner already reserves per descriptor slot.
struct Slot {U k1=0,k2=0,code=0;};   // 16 bytes of representative key + the code
struct Counts {U rows=0,groups=0,multi=0,bitmaps=0,max_tie=0,max_mass=0,loaded=0,keycmp=0,textcmp=0;
 // LCP sideband byte provenance. slot = already materialized in the sort key;
 // common = the job's one shared prefix; key = an additional vocab-key byte.
 U side_rows=0,side_bytes=0,side_slot=0,side_common=0,side_key=0;
 double sort=0,gather=0,produce=0;finitecache::Stats order;};
struct Emit {
 const Route& ix;const std::vector<U>* learned;Planner plan;const rawview::View& v;const uint8_t* text;U n,m;int team;rawview::Stop stop;
 unsigned ob=0,payload=0;bool pair=false,cached=false;U value_mask=0,arrays=0,packets=0,waves=0;double sort_wall=0,stream_wall=0,queue_blocked=0,tile_plan_s=0;Counts totals;Sink sink_stats;
 // Opt-in exact LCP-delta sideband. side_fd receives the raw missing-byte
 // stream in rank order (a small header is written by the caller).
 bool sideband=false;int side_fd=-1;Sink side_stats;
 // One copy of each job's known common prefix (<=9 bytes), read once in order().
 mutable std::vector<std::array<uint8_t,9>> job_prefix;mutable std::vector<uint8_t> job_common_len;
 static constexpr U GRAIN=1536;
 struct Tile {U job,start,len;Span prev;bool last;};
 // I1 per-band sinks: the cat hands each tile's rows to the sink of the tile's
 // JOB's band instead of one shared fd, and asks this hook, once per tile, which
 // sink the next tile takes. The hook owns the band boundaries -- it closes a
 // band's sink at that band's last tile, so no two bands share an open fd and
 // each band's forwarder sees EOF at its own boundary.
 // `observe`, when present, is the opt-in transport observer: the same ordered
 // packet bytes cat is about to write to the current band sink. It is used by
 // the parallel row funnel to build per-band compact run tables while transport
 // is already happening; it never sees completion order or another band's rows.
 struct BandTap {
   std::function<int(U job,U rows)>* tile=nullptr;
   std::function<void(U job,const Row*,U,const uint8_t*,U)>* observe=nullptr;
   int fd=STDOUT_FILENO;
 };
 BandTap band;
 // MID-STAGE RESUME OF EMIT. The stage's products are the ordered row stream, and
 // the checkpoint of that stream is a POSITION IN THE EMITTED SEQUENCE: rows in the
 // sink, the sink's byte offset and the last emitted key (the seam the next range's
 // expansion starts from), never a wave index -- wave composition depends on the
 // grant and on the slot count, so a wave index would make a reissue at another -m
 // resume in the wrong place. `adopted` is the number of rows already in the sink
 // when this attempt starts, `seam_pending` says the sink was truncated back to a
 // range start whose seam this attempt must re-derive (by ordering the range before
 // it), and `checkpoint` is asked, after each fully written range boundary, to make
 // the sink prefix durable and record what it certifies.
 U adopted=0;bool seam_pending=false;
 std::function<void(U rows,U bytes,U ranges,Span seam)> checkpoint;
 U tiles=0,extended_cuts=0,max_piece=0,max_piece_rows=0,over_queue=0,slots=0,next_job=0;Span prev{};
 static Big tile_bytes(U slots,U team){return Big(divup(slots,GRAIN)+team)*sizeof(Tile)+team*(sizeof(TilePipe)>sizeof(Pipe)?sizeof(TilePipe)-sizeof(Pipe):0);}
 explicit Emit(const Route& index,const std::vector<U>* prefixes=nullptr):ix(index),learned(prefixes),plan(index),v(index.v),text(index.text),n(index.n),m(index.m),team(index.team),stop(index.stop){
  U longest=0;for(auto& s:ix.stripe)longest=std::max(longest,s.longest);need(longest,"no owned words");ob=std::bit_width(longest-1);unsigned rb=std::bit_width(m-1);
  pair=rb+ob<=64;payload=pair?rb+ob:std::bit_width(ix.pages.count*PAGE-1);value_mask=mask(payload);
 }
 std::pair<U,U> unpack(const Slot& s)const{U x=s.code&value_mask;if(!pair)return ix.pages.locate(x);return {1+(x>>ob),x&mask(ob)};}
 Span span(U r,U off)const{return plan.span(r,off);}
 Span span(const Slot& s)const{auto [r,off]=unpack(s);return span(r,off);}
 // Bytes [known,known+16) of a key, as materialized by pack() in big-endian
 // left-aligned form. These are the only per-row sideband bytes the slot owns.
 static uint8_t slot_byte(const Slot& s,U at){U i=at;U v=i<8?s.k1:s.k2;return uint8_t(v>>(56-8*(i&7)));}
 // Exact missing suffix bytes for this row: the previous row's prefix supplies
 // min(h,m), so only p+shared..p+m is emitted. No raw-text access occurs here:
 // vocab-key spans are already live in the row producer.
 U side_for(U job,const Slot* slot,Span key,U known,U p,U h,uint8_t* out,Counts& c)const{
  need(p<=n,"sideband row position");U m=std::min<U>(n-p,9);if(h>=m)return 0;
  U at=h;c.side_rows+=1;c.side_bytes+=m-at;U common=std::min<U>(known,9);
  for(;at<m;++at){uint8_t b;
   if(slot && at>=known){b=slot_byte(*slot,at-known);++c.side_slot;}
   else if(at<common && job<job_prefix.size() && at<job_common_len[job]){b=job_prefix[job][at];++c.side_common;}
   else {need(at<key.len,"sideband key underrun");b=text[key.p+at];++c.side_key;}
   out[at-h]=b;}
  return m-h;
 }
 Slot pack(U r,U off,U tok,U skip,Span key)const{U code=pair?((r-1)<<ob)|off:tok;need(!(code&~value_mask) && skip<=key.len,"slot packing");
  // Sixteen bytes past the known prefix, big-endian and left-aligned. A span
  // shorter than that is zero-padded: a proper prefix then compares smaller
  // unless the longer one also continues with zero bytes, and that tie falls
  // through to the exact comparator.
  U h1=0,h2=0;const U rest=key.len-skip;
  const unsigned b1=unsigned(std::min<U>(8,rest));std::memcpy(&h1,text+key.p+skip,b1);
  if(rest>8){const unsigned b2=unsigned(std::min<U>(8,rest-8));std::memcpy(&h2,text+key.p+skip+8,b2);}
  return {__builtin_bswap64(h1),__builtin_bswap64(h2),code};}
 int cmp(Span a,Span b)const{U len=std::min(a.len,b.len),h=0;while(len-h>65536){int z=std::memcmp(text+a.p+h,text+b.p+h,65536);if(z)return z;h+=65536;stop.check();}
  int z=std::memcmp(text+a.p+h,text+b.p+h,len-h);if(z)return z;if(a.len!=b.len)return a.len<b.len?-1:1;return int(a.terminal)-int(b.terminal);}
 // Exact order after a prefix that is already known to be shared. `known` must be
 // a common prefix length of both spans (and therefore <= both lengths): then the
 // suffix comparison is exactly cmp's order, without re-reading the prefix.
 int cmp_from(Span a,Span b,U known)const{need(known<=a.len && known<=b.len,"suffix compare beyond key");
  U len=std::min(a.len,b.len)-known,h=0;while(len-h>65536){int z=std::memcmp(text+a.p+known+h,text+b.p+known+h,65536);if(z)return z;h+=65536;stop.check();}
  int z=std::memcmp(text+a.p+known+h,text+b.p+known+h,len-h);if(z)return z;if(a.len!=b.len)return a.len<b.len?-1:1;return int(a.terminal)-int(b.terminal);}
 static bool suffix_check(){static const bool on=[](){const char* s=std::getenv("XSA_PFP_SUFFIX_CHECK");return s&&*s=='1';}();return on;}
 // Test-only cross-check: the suffix order must be the full-span order.
 bool suffix_less(Span a,Span b,U known)const{int z=cmp_from(a,b,known);
  if(suffix_check()){int full=cmp(a,b);need((z<0)==(full<0) && (z>0)==(full>0),"suffix comparison changed order");}return z<0;}
 bool text_less(Span a,Span b,U known,Counts& c)const{++c.textcmp;return suffix_less(a,b,known);}
 U seam(Span a,Span b)const{if(!a.len)return 0;U h=0,len=std::min(a.len,b.len);while(len-h>=8){U x,y;std::memcpy(&x,text+a.p+h,8);std::memcpy(&y,text+b.p+h,8);if(x!=y){h+=std::countr_zero(x^y)/8;break;}h+=8;if(!(h%65536))stop.check();}
  while(h<len && text[a.p+h]==text[b.p+h])++h;
  // Proper-prefix exhaustion between DIFFERENT finite keys can only be the EOF suffix.
  need((h==a.len && a.terminal && h<b.len) || (h<len && text[a.p+h]<text[b.p+h]),"unordered/split finite key seam");return h;}
 U skip(U b)const{if(learned)return learned->at(b);return ix.bands[b].depth;}
 // Rank by the 8-byte slot key with a counting sort (four 16-bit digits, LSD),
 // then break the remaining equal-key runs with the exact comparator. The key is
 // an unsigned 64-bit word, so this replaces ~2.7e11 comparison calls on the
 // 10 GB tape with four streaming passes over 16-byte slots.
 void sort_slots(Slot* a,U d,Slot* tmp,Counts& c,U known)const{need(!cached,"slot arena has no cached-order path");
  auto exact=[&](const Slot& x,const Slot& y){++c.keycmp;if(x.k1!=y.k1)return x.k1<y.k1;if(x.k2!=y.k2)return x.k2<y.k2;return text_less(span(x),span(y),known,c);};
  if(d<2048 || !tmp){U compares=0;std::sort(a,a+d,[&](const Slot& x,const Slot& y){if(!(++compares%32768))stop.check();return exact(x,y);});return;}
  static thread_local std::vector<U> cnt;cnt.assign(65536,0);
  Slot* src=a;Slot* dst=tmp;
  for(unsigned pass=0;pass<4;++pass){const unsigned shift=16*pass;
   std::fill(cnt.begin(),cnt.end(),0);
   for(U i=0;i<d;++i) ++cnt[(src[i].k1>>shift)&0xFFFFu];
   U sum=0;for(U& v:cnt){U k=v;v=sum;sum+=k;}
   for(U i=0;i<d;++i) dst[cnt[(src[i].k1>>shift)&0xFFFFu]++]=src[i];
   std::swap(src,dst);}
  need(src==a,"radix pass parity");
  for(U i=0;i<d;){U j=i+1;while(j<d && a[j].k1==a[i].k1)++j;if(j-i>1) std::sort(a+i,a+j,exact);i=j;}}
 void order(U job_index,const Job& j,Slot* a,Slot* tmp,Counts& c)const{
  const U known=std::max<U>(skip(j.band),j.depth);
  if(j.exact){if(known && job_index<job_prefix.size()){U take=std::min<U>(known,9);std::memcpy(job_prefix[job_index].data(),text+j.anchor.p,take);job_common_len[job_index]=uint8_t(take);}return;}
  double ts=omp_get_wtime();const U d=j.d;U i=0;bool first=true;
  // The suffix comparator is only valid if every key in this job really has
  // `known` as a common prefix. Check the premise, not just the ordering.
  if(suffix_check()){Span first_span{};U seen=0;plan.visit(j,[&](U,U,U,Span s){need(s.len>=known,"job span shorter than known prefix");
    if(!seen)first_span=s;else need(!known || !std::memcmp(text+first_span.p,text+s.p,known),"job spans differ inside known prefix");++seen;});need(seen==d,"suffix check job coverage");}
  plan.visit(j,[&](U r,U off,U tok,Span s){if(first){first=false;if(known && job_index<job_prefix.size()){U take=std::min<U>(known,9);std::memcpy(job_prefix[job_index].data(),text+s.p,take);job_common_len[job_index]=uint8_t(take);}}
    need(i<d,"sort arena overrun");a[i++]=pack(r,off,tok,known,s);++c.loaded;});need(i==d,"sort arena underflow");
  c.gather=omp_get_wtime()-ts;sort_slots(a,d,tmp,c,known);c.sort=omp_get_wtime()-ts;}
 template<int MODE=0,class Out,class Feed>void union_group(U job_index,Span key,U h0,U known,const Slot* slot,Marks& marks,Out& out,Counts& c,Feed feed)const{
  need(!key.terminal && key.len>8,"shared EOF/short ordinary key");++c.multi;std::array<U,16> small;std::array<unsigned,16> begin{},end_at{};unsigned streams=0;U num=0,start=c.rows;
  feed([&](U head){U first=num,end=v.after_head(head);for(U r=head;r<end;++r){if(!(num%16384))stop.check();U s=v.successor(r);
    if(num<small.size())small[num]=s;else{if(num==small.size())for(U t:small)marks.add(t);marks.add(s);}++num;}
   if(num<=small.size()){begin[streams]=unsigned(first);end_at[streams++]=unsigned(num);}});
  U left=key.len-8,previous=0;auto emit=[&](U s){if(!(c.rows%16384))stop.check();need(s>previous && s<=m && v.position(s)>=left,"tie successor order");U p=v.position(s)-left;
   if constexpr(MODE==2){out.put_byte(v.before_successor(s,left,p));previous=s;++c.rows;return;}
   U h=h0;
   if(previous){U aligned=s==previous+1?v.previous_lcp(s):v.lce(previous,s);need(aligned>=8,"tie continuations miss trigger");h=left+aligned;}
   if constexpr(MODE==1){out.put(row(p,h,v.before_successor(s,left,p)),nullptr,0);previous=s;++c.rows;return;}
   uint8_t side[9];U len=side_for(job_index,slot,key,known,p,h,side,c);out.put(row(p,h,v.before_successor(s,left,p)),side,len);previous=s;++c.rows;};
  // Each input list already follows successor rank. Merge its heads, don't
  // sort the occurrences again. A larger union selects set ranks in order.
  if(num<=small.size()){for(U i=0;i<num;++i){unsigned best=streams;for(unsigned j=0;j<streams;++j){
    if(begin[j]<end_at[j] && (best==streams || small[begin[j]]<small[begin[best]]))best=j;
   }need(best!=streams,"short continuation lists");emit(small[begin[best]++]);}}else{++c.bitmaps;marks.drain(emit);}need(c.rows-start==num,"lost tie occurrences");}
 // Equal representatives cannot be cut in descriptor order: their occurrence
 // lists interleave. Split in *successor rank* order instead. Each pass visits
 // only this coarse posting, marks at most `slots` ranks, and resumes at the
 // smallest remaining rank. Carry previous across passes for the seam LCP.
 template<int MODE=0,class Out>void exact_windows(U job_index,const Job& job,U known,Span prev,Marks& marks,Out& out,Counts& c)const{
  const Span key=job.anchor;need(!key.terminal && key.len>8,"shared EOF/short ordinary key");
  U previous=0,left=key.len-8,passes=0,peak=0;U first_lcp=0;if constexpr(MODE!=2)first_lcp=seam(prev,key);
  for(U lo=1;lo<=m;){U hi=std::min(m+1,lo+slots),next=m+1,start=c.rows;
   plan.visit(job,[&](U head,U,U,Span s){need(!cmp(s,key),"nonuniform rank-window class");
    U end=v.after_head(head),a=head,b=end;while(a<b){U mid=a+(b-a)/2;if(v.successor(mid)<lo)a=mid+1;else b=mid;}
    for(U r=a;r<end;++r){if(!(r%16384))stop.check();U rank=v.successor(r);if(rank>=hi){next=std::min(next,rank);break;}marks.add(rank);}});
   marks.drain([&](U rank){if(!(c.rows%16384))stop.check();need(rank>previous && v.position(rank)>=left,"rank-window successor order");
    U p=v.position(rank)-left;
    if constexpr(MODE==2){out.put_byte(v.before_successor(rank,left,p));++c.rows;previous=rank;return;}
    U h=first_lcp;if(previous){U aligned=rank==previous+1?v.previous_lcp(rank):v.lce(previous,rank);
     need(aligned>=8,"rank-window continuations miss trigger");h=left+aligned;}
    if constexpr(MODE==1){out.put(row(p,h,v.before_successor(rank,left,p)),nullptr,0);++c.rows;previous=rank;return;}
    uint8_t side[9];U len=side_for(job_index,nullptr,key,known,p,h,side,c);
    out.put(row(p,h,v.before_successor(rank,left,p)),side,len);++c.rows;previous=rank;});
   ++passes;peak=std::max(peak,c.rows-start);lo=next;
  }
  c.loaded+=job.d;++c.multi;++c.bitmaps;
  if constexpr(MODE!=2)std::fprintf(stderr,"PFP_EQUALITY_SPLIT band=%" PRIu64 " descriptors=%" PRIu64 " rows=%" PRIu64 " slots=%" PRIu64 " rank_passes=%" PRIu64 " max_pass_rows=%" PRIu64 "\n",job.band,job.d,c.rows,slots,passes,peak);
 }
 template<int MODE=0,class Out>void expand(U job_index,const Job& job,const Slot* a,Span prev,Marks& marks,Out& out,Counts& c,U count)const{double start=omp_get_wtime();U d=count;need(d && d<=job.d && (!job.exact || d==job.d),"invalid expansion subrange");
  const U known=std::max<U>(skip(job.band),job.depth);
  if(job.exact){auto key=job.anchor;
   if(plan.local_passes)exact_windows<MODE>(job_index,job,known,prev,marks,out,c);
   else if constexpr(MODE==2)union_group<2>(job_index,key,0,known,nullptr,marks,out,c,[&](auto add){plan.visit(job,[&](U r,U,U,Span s){need(!cmp(s,key),"nonuniform bypass class");add(r);});});
   else union_group<MODE>(job_index,key,seam(prev,key),known,nullptr,marks,out,c,[&](auto add){plan.visit(job,[&](U r,U,U,Span s){need(!cmp(s,key),"nonuniform bypass class");add(r);});});
   c.groups=1;c.max_tie=d;c.max_mass=c.rows;d=0;}
  for(U i=0,j=0;i<d;i=j){auto key=span(a[i]);U h0=0;if constexpr(MODE!=2)h0=seam(prev,key);prev=key;j=i+1;
   while(j<d && a[j].k1==a[i].k1 && a[j].k2==a[i].k2 && !suffix_less(key,span(a[j]),known)){if(!(j%16384))stop.check();++j;}
   U mass0=c.rows;++c.groups;c.max_tie=std::max(c.max_tie,j-i);
   if(j==i+1){auto [r,off]=unpack(a[i]);U hi=v.after_head(r);
    for(U z=r;z<hi;++z){if(!(c.rows%16384))stop.check();U p=v.position(z)+off;
     if constexpr(MODE==2){out.put_byte(v.at_offset(z,off,p));++c.rows;continue;}
     U h=h0;if(z>r){U aligned=v.previous_lcp(z);need(aligned>=off,"unmatched singleton prefix");h=aligned-off;}
     if constexpr(MODE==1){out.put(row(p,h,v.at_offset(z,off,p)),nullptr,0);++c.rows;continue;}
     uint8_t side[9];U len=side_for(job_index,&a[i],key,known,p,h,side,c);
     out.put(row(p,h,v.at_offset(z,off,p)),side,len);++c.rows;}}
   else if constexpr(MODE==2)union_group<2>(job_index,key,0,known,&a[i],marks,out,c,[&](auto add){for(U k=i;k<j;++k)add(unpack(a[k]).first);});
   else union_group<MODE>(job_index,key,h0,known,&a[i],marks,out,c,[&](auto add){for(U k=i;k<j;++k)add(unpack(a[k]).first);});
   c.max_mass=std::max(c.max_mass,c.rows-mass0);
  }
  need(count==job.d?c.rows==job.rows:(c.rows>=count && c.rows<=job.rows),"range row coverage");out.finish();c.produce=omp_get_wtime()-start;
 }
 static Big emit_arrays(U n,U m,U team,U nb,U pg,U slots){Big live=Big(rawview::budget(n,m,team))+Pages::bytes(pg)+Big(team)*nb*sizeof(Layout)+Big(nb)*sizeof(Band)+team*sizeof(Stripe);
  return live+2*sizeof(Slot)*Big(slots)+team*(Marks::bytes(m)+sizeof(Pipe)+(256<<10))+2*Big(PlanJobs::RESIDENT)*sizeof(Job)+(2<<20);}
 // PFP rows: the rank view, page locator and tie bitmap are regular file
 // mappings. Only reserve the wave, controls and retained route metadata.
 struct RowsFloor {
  U view,stripes,bands,layouts,planner,pipes,radix;
  RowsFloor(const rawview::View& v,U team,U nb,U ns):view(v.control_bytes()),stripes(team*sizeof(Stripe)),bands(nb*sizeof(Band)),layouts(ns*sizeof(Layout)),
    planner(2*PlanJobs::RESIDENT*sizeof(Job)),pipes(team*sizeof(TilePipe)),radix(team*65536*sizeof(U)){}
  U fixed()const{return view+stripes+bands+layouts+planner+pipes+radix;}
  static U tile_controls(U s,U t){return (divup(s,GRAIN)+t)*(sizeof(Tile)+sizeof(unsigned));}
  Big bytes(U s,U t)const{return fixed()+2*sizeof(Slot)*Big(s)+tile_controls(s,t);}
  void report(const char* phase,U t,U grant)const{
   std::fprintf(stderr,"PFP_ROWS_FLOOR phase=%s anonymous_bytes=%" PRIu64 " view_controls=%" PRIu64 " stripes=%" PRIu64 " bands=%" PRIu64 " layouts=%" PRIu64 " planner=%" PRIu64 " pipes=%" PRIu64 " radix=%" PRIu64 " minimum_slots=%zu tile_controls=%" PRIu64 " grant=%" PRIu64 "\n",
    phase,narrow(bytes(1,t)),view,stripes,bands,layouts,planner,pipes,radix,2*sizeof(Slot),tile_controls(1,t),grant);
  }
 };
 static U fit_rows_slots(const RowsFloor& floor,U team,U max,U grant,Big extra=0){
  U lo=0,hi=max;while(lo<hi){U mid=lo+(hi-lo+1)/2;if(floor.bytes(mid,team)+extra<=grant)lo=mid;else hi=mid-1;}return lo;
 }
 static void add(Counts& dst,const Counts& c){dst.order.add(c.order);dst.rows+=c.rows;dst.loaded+=c.loaded;dst.groups+=c.groups;dst.multi+=c.multi;dst.bitmaps+=c.bitmaps;dst.keycmp+=c.keycmp;dst.textcmp+=c.textcmp;dst.side_rows+=c.side_rows;dst.side_bytes+=c.side_bytes;dst.side_slot+=c.side_slot;dst.side_common+=c.side_common;dst.side_key+=c.side_key;dst.sort+=c.sort;dst.gather+=c.gather;dst.produce+=c.produce;dst.max_tie=std::max(dst.max_tie,c.max_tie);dst.max_mass=std::max(dst.max_mass,c.max_mass);}
 // Flattened slice queue. A wave's slices are claimed by whichever lane is free,
 // so a lane that drew cheap work comes back for more instead of idling behind
 // a static modulo lane. Cost skew inside a full wave is per unit, not per
 // range, so the queue is over slices and the ranges themselves are untouched.
 // The queue decides WHO expands a slice, never WHEN its rows leave: the cat
 // asks for slice i's pipe, drains it to its last packet, and only then asks
 // for slice i+1, so the stream is in slice index order, not completion order.
 struct SliceQueue {
  std::mutex mu;std::condition_variable cv;std::vector<unsigned> owner;U next=0;unsigned refused=0;
  explicit SliceQueue(U slices):owner(slices,~0u){}
  U claim(unsigned lane){std::lock_guard<std::mutex> lock(mu);if(next==owner.size()){++refused;return next;}U i=next++;owner[i]=lane;cv.notify_all();return i;}
  // Owner of slice i, waited for (never guessed): a lane can only be asked for a
  // slice it actually claimed, and a blocked lane is always blocked on the head
  // of its own pipe, which is the cat's next slice.
  unsigned hold(U i,double& wait,rawview::Stop st){std::unique_lock<std::mutex> lock(mu);const double t=omp_get_wtime();
   while(owner[i]==~0u){st.check();cv.wait_for(lock,std::chrono::milliseconds(50));}wait+=omp_get_wtime()-t;return owner[i];}
 };
 void order_wave(int sink,U lo,int lanes,const std::vector<U>& at,const Slot* arena,Span& prev,std::vector<Marks>& marks){
  need(at.size()==U(lanes)+1,"wave lane prefix size");
  double start=omp_get_wtime();std::vector<Tile> work;U bound=divup(at[lanes],GRAIN)+U(lanes);work.reserve(bound);
  for(int j=0;j<lanes;++j){const auto& job=plan.jobs[lo+j];if(job.exact){work.push_back({lo+j,at[j],job.d,prev,true});prev=job.anchor;continue;}
   const U known=std::max<U>(skip(job.band),job.depth);
   for(U a=at[j],end=at[j+1];a<end;){stop.check();U b=a+std::min(GRAIN,end-a),wanted=b;Span last=span(arena[b-1]);
    // Extend right, never cut a finite equality class. Same-projection test is only a filter.
    while(b<end && arena[b].k1==arena[b-1].k1 && arena[b].k2==arena[b-1].k2 && !suffix_less(last,span(arena[b]),known)){++b;if(!(b%16384))stop.check();}
    extended_cuts+=b-wanted;work.push_back({lo+j,a,b-a,prev,b==end});prev=last;a=b;}}
  need(!work.empty() && work.size()<=bound,"tile plan reservation");tiles+=work.size();for(auto& tile:work)max_piece=std::max(max_piece,tile.len);tile_plan_s+=omp_get_wtime()-start;
  const double wave_start=omp_get_wtime();
  int w=int(std::min<U>(team,work.size()));std::vector<std::unique_ptr<TilePipe>> pipes;std::vector<Counts> results(w);std::vector<U> drawn(w,0);for(int j=0;j<w;++j)pipes.emplace_back(std::make_unique<TilePipe>(stop,sideband));
  SliceQueue queue(work.size());double cat_wait=0;
  // Slice index order is enforced HERE: the cat walks slice i in index order, reads
  // only the claiming lane's pipe, and TilePipe::cat rejects any packet whose header
  // is not slice i, returning after that slice's last packet. Completion order cannot
  // reach the sink, however the queue hands the slices out.
  std::thread cat([&](){U emitted=0;for(U i=0;i<work.size();++i){const auto& z=work[i];U mass=plan.jobs[z.job].rows;need(emitted<mass,"overrun before last tile");const unsigned lane=queue.hold(i,cat_wait,stop);
    TilePipe::PacketObserver observe;
    if(band.observe){const U job=z.job;observe=[this,job](const Row* r,U n,const uint8_t* side,U side_bytes){(*band.observe)(job,r,n,side,side_bytes);};}
    U rows=pipes[lane]->cat(band.tile?band.fd:sink,i,mass-emitted,sink_stats,packets,side_fd,&side_stats,band.observe?&observe:nullptr);
    need(rows>=z.len,"short tile");max_piece_rows=std::max(max_piece_rows,rows);over_queue+=rows>3*2048;emitted+=rows;if(z.last){need(emitted==mass,"tiled range mass mismatch");emitted=0;}
    if(band.tile) band.fd=(*band.tile)(z.job,rows);}need(!emitted,"incomplete last range");});
#pragma omp parallel num_threads(w)
  {int j=omp_get_thread_num();need(omp_get_num_threads()==w,"missing tile lane");auto& q=*pipes[j];
   for(U i=queue.claim(unsigned(j));i<work.size();i=queue.claim(unsigned(j))){auto& z=work[i];Counts c;q.begin(i);expand(z.job,plan.jobs[z.job],arena+z.start,z.prev,marks[j],q,c,z.len);add(results[j],c);drawn[j]+=z.len;}q.close();}
  cat.join();for(int j=0;j<w;++j){pipes[j]->drained();queue_blocked+=pipes[j]->blocked;add(totals,results[j]);}
  // Per-wave imbalance, visible whether the queue balanced the wave or not.
  {U units=0,max_drawn=0;for(auto& z:work)units+=z.len;for(int j=0;j<w;++j)max_drawn=std::max(max_drawn,drawn[j]);
   std::fprintf(stderr,"PFP_ORDER_WAVE wave=%llu waves=%llu ranges=%u slices=%zu lanes=%d units=%llu units_per_lane_mean=%.2f units_per_lane_max=%llu wave_wall=%.6f cat_wait=%.6f refused_job=%u\n",
    (unsigned long long)waves,(unsigned long long)waves,unsigned(lanes),work.size(),w,(unsigned long long)units,double(units)/double(w),(unsigned long long)max_drawn,omp_get_wtime()-wave_start,cat_wait,queue.refused);}}
 void prepare(U max_slots,U grant,bool tiled,bool cache_order,Big extra=0,U* witness_reserve=nullptr){cached=cache_order;need(n<(U(1)<<43) && max_slots && !slots,"row ABI, repeated or empty arena");stop.check();slots=std::min(max_slots,v.stats.owned);

  // The per-band layouts, the tile bookkeeping and the arena all scale with the
  // REAL range count and slot count, which the caller's pre-plan cannot know.
  // Fit them exactly: if the caller's slot count overshoots, drop slots (the
  // planner then refines an oversized prefix instead of refusing the build).
  const RowsFloor rows(v,team,ix.bands.capacity(),ix.slices.capacity());
  auto need_bytes=[&](U s){if(v.scratch_dir)return rows.bytes(s,team)+extra;
   return std::max<Big>(ix.array_bound,emit_arrays(n,m,team,ix.bands.size(),ix.pages.count,s)+(learned?8*Big(learned->capacity()):0)+Big(ix.bands.capacity()-ix.bands.size())*sizeof(Band)+(tiled?tile_bytes(s,team):0)+(cached?team*finitecache::PER_LANE:0)+extra);};
  // The arena is TWO slot arrays plus the fixed arrays, so one linear drop can
  // undershoot the excess and refuse a wave that does fit. Shrink until it fits:
  // a smaller wave is the adaptation, not an error.
  // The single-stream finisher can use part of this arena for its volatile
  // witness bitmap. Check the REAL layouts, not a forecast. Preserve at
  // least half a wave; if it does not fit, the old file-backed path wins.
  if(witness_reserve){extra+=*witness_reserve;
   if(need_bytes(std::max<U>(1,slots/2))>grant){extra-=*witness_reserve;*witness_reserve=0;}}
  Big want=need_bytes(slots);
  if(v.scratch_dir){rows.report("emit",team,grant);slots=fit_rows_slots(rows,team,slots,grant,extra);want=need_bytes(slots);
   if(!slots){std::fprintf(stderr,"PFP_ROWS_REFUSED fixed_plus_one_slot=%" PRIu64 " optional=%" PRIu64 " grant=%" PRIu64 "\n",narrow(rows.bytes(1,team)),narrow(extra),grant);rawview::refuse("rows anonymous arena");}}
  while (slots && want>grant) { U drop=U((want-grant)/(2*sizeof(Slot)))+1; slots=slots>drop?slots-drop:0; want=need_bytes(slots); }
  need(slots && want<=grant,"ordered stream array grant");arrays=narrow(want);plan.build(slots);
  job_prefix.assign(plan.jobs.size(),{});job_common_len.assign(plan.jobs.size(),0);}
 void emit_to(int sink,U through,bool tiled){const auto& jobs=plan.jobs;need(next_job<through && through<=jobs.size(),"epoch job coverage");stop.check();band.fd=sink;
  std::vector<Slot> arena(slots),sort_tmp(slots);
  // The arena is read and written at random for the whole job; ask for huge
  // pages (the host only grants them on request).
  { uintptr_t lo=(uintptr_t)arena.data(), hi=lo+sizeof(Slot)*slots, pg=4096;
    lo=(lo+pg-1)&~(uintptr_t)(pg-1); hi&=~(uintptr_t)(pg-1);
    if(hi>lo) (void)madvise((void*)lo,size_t(hi-lo),MADV_HUGEPAGE); }
  std::vector<Marks> marks;marks.reserve(team);for(int i=0;i<team;++i)marks.emplace_back(m,v.scratch_dir);
  // A resumed attempt starts at a RANGE boundary: the row-0 sentinel is already in
  // the adopted prefix, and the seam of the range it starts at comes either from the
  // checkpoint (exact boundary) or from ordering the range that ends there.
  const U head=std::max<U>(adopted,1);      // rows in the sink before this run's ranges
  if(next_job && seam_pending){const auto& jb=jobs[next_job-1];Counts c;
   if(jb.exact)prev=jb.anchor;else{need(jb.d<=slots,"resume seam range fits the arena");order(next_job-1,jb,arena.data(),sort_tmp.data(),c);prev=span(arena[jb.d-1]);}
   std::fprintf(stderr,"PFP_EMIT_RESUME_SEAM range=%llu key_p=%llu key_len=%llu\n",(unsigned long long)(next_job-1),(unsigned long long)prev.p,(unsigned long long)prev.len);seam_pending=false;}
  if(!next_job){int flags=fcntl(sink,F_GETFL);need(flags>=0 && !fcntl(sink,F_SETFL,flags|O_NONBLOCK),"nonblocking row sink");Row first=row(n,0,v.end_predecessor());
   if(sideband && side_fd<0){uint32_t frame[2]={1,0};send_bytes(sink,frame,sizeof frame,stop,side_stats);} // END row, no suffix
   send(sink,&first,1,stop,sink_stats);
   // Transport observers need the sentinel row too: it is row 0 of band 0 and
   // can open the first run and the first group.  No bytes are changed.
   if(band.observe)(*band.observe)(0,&first,1,nullptr,0);}
  for(U lo=next_job,hi=lo;lo<through;lo=hi){
   // One job scan sizes this wave's lane prefix. The vector is initially bounded
   // by the team/remaining jobs, then its logical size is the ACTUAL lane count;
   // no per-row allocation and no fixed 64-lane array.
   std::vector<U> at(std::min<U>(team,through-lo)+1,0);U used=0,lane_count=0;
   while(lane_count<U(team) && lo+lane_count<through){U d=jobs[lo+lane_count].exact?0:jobs[lo+lane_count].d;if(d>slots-used)break;used+=d;at[lane_count+1]=used;++lane_count;}
   hi=lo+lane_count;at.resize(lane_count+1);
   int lanes=int(lane_count);need(lanes>0,"empty wave");++waves;std::vector<Counts> stats(lanes);double ts=omp_get_wtime();
#pragma omp parallel for num_threads(lanes) schedule(static,1)
   for(int j=0;j<lanes;++j)order(lo+j,jobs[lo+j],arena.data()+at[j],sort_tmp.data()+at[j],stats[j]);
   sort_wall+=omp_get_wtime()-ts;ts=omp_get_wtime();if(tiled){order_wave(sink,lo,lanes,at,arena.data(),prev,marks);stream_wall+=omp_get_wtime()-ts;for(auto& c:stats)add(totals,c);
    // Every range of this wave is fully written: the sink prefix is complete and its
    // boundaries are known, so this is a checkpoint point (and the only one).
    if(checkpoint)checkpoint(head+totals.rows,sink_stats.bytes,hi,prev);continue;}std::vector<Span> edges(lanes);std::vector<std::unique_ptr<Pipe>> pipes;
   for(int j=0;j<lanes;++j){edges[j]=prev;prev=jobs[lo+j].exact?jobs[lo+j].anchor:span(arena[at[j+1]-1]);pipes.emplace_back(std::make_unique<Pipe>(stop));}
   // All lanes are live (never a pool queued behind a blocked later range). Cat does no suffix comparisons.
   std::thread cat([&](){for(int j=0;j<lanes;++j)packets+=pipes[j]->cat(sink,jobs[lo+j].rows,sink_stats);});
#pragma omp parallel num_threads(lanes)
   {int j=omp_get_thread_num();need(omp_get_num_threads()==lanes,"missing emission lane");expand(lo+j,jobs[lo+j],arena.data()+at[j],edges[j],marks[j],*pipes[j],stats[j],jobs[lo+j].d);}
   cat.join();stream_wall+=omp_get_wtime()-ts;for(auto& p:pipes)queue_blocked+=p->blocked;
   for(auto& c:stats)add(totals,c);if(checkpoint)checkpoint(head+totals.rows,sink_stats.bytes,hi,prev);}
  next_job=through;stop.check();const U done=(adopted?adopted-1:0)+totals.rows;
  need(sink_stats.bytes==12*(totals.rows+(adopted?0:1)) && (through<jobs.size()?done<n:done==n),"incomplete byte rows");}
 void run(int sink,U max_slots,U grant,bool tiled=false,bool cache_order=false){prepare(max_slots,grant,tiled,cache_order);emit_to(sink,plan.jobs.size(),tiled);}
};
}
