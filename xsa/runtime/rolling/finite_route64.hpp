#pragma once
#include <cinttypes>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <memory>
#include <map>
#include <type_traits>
#ifdef PFP_PAGED_ROUTE_DIRECTORY
namespace finiteemit { struct SharedPlanData; }
#include <algorithm>
#include <cerrno>
#include <cstdint>
#include <cstdio>
#include <mutex>
#include <string>
#include <vector>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#endif
#include "finite_route_bits.hpp"
#include "wide_lane_accounting.hpp"
namespace route64 {
struct Load {U d=0,rows=0;};
// Process-wide CPU clock (all threads) for additive occupancy accounting.
inline double process_cpu_seconds(){timespec t{};if(clock_gettime(CLOCK_PROCESS_CPUTIME_ID,&t))return 0;return double(t.tv_sec)+double(t.tv_nsec)*1e-9;}
// Exact first-divergence digit comparison for lookahead decode. `wb` holds the
// witness's raw bytes at [previous, wlen); a digit is 1+byte, or 0 at/after
// wlen. `common_digits` returns the first unequal byte below min(limit, avail,
// wb_len); equal 8-byte blocks are skipped with one XOR/countr_zero.
static inline U common_digits(const uint8_t* tp,U avail,const uint8_t* wb,U wb_len,U limit){
 const U common=std::min(limit,std::min(avail,wb_len));
 U k=0;
 while(k+8<=common){U a,b;std::memcpy(&a,tp+k,8);std::memcpy(&b,wb+k,8);const U x=a^b;
  if(x)return k+U(std::countr_zero(x))/8;k+=8;}
 while(k<common && tp[k]==wb[k])++k;
 return k;
}
// Result of classifying one posting against the lookahead witness: `divk` is
// the divergence digit position (leff for a full match), `divx` the posting
// digit there (0 on full match), `first` the posting's first digit, `added`
// the exact count of examined non-END digits (the existing `bytes` counter).
static inline void lookahead_main_digits(const uint8_t* tp,U avail,U leff,const uint8_t* wb,U wb_len,
                                         U& divk,unsigned& divx,unsigned& first,U& added){
 first=avail?1u+tp[0]:0u;
 const U common=std::min(leff,std::min(avail,wb_len));
 const U k=common_digits(tp,avail,wb,wb_len,leff);
 if(k<common){divk=k;divx=1u+tp[k];added=k+1;return;}
 if(leff<=common){divk=leff;divx=0;added=std::min(leff,wb_len);return;}
 const unsigned dx=common<avail?1u+tp[common]:0u;
 const unsigned dw=common<wb_len?1u+wb[common]:0u;
 if(dx==dw){divk=leff;divx=0;added=std::min(leff,wb_len);return;}
 divk=common;divx=dx;added=common+(dx?1u:0u);
}
// Result of the stopped-window extra decode: `m` is whether the posting matches
// the witness for all k<kstop, `d` its digit at kstop when matched, `added` the
// exact examined non-END digit count.
static inline void lookahead_stop_digits(const uint8_t* tp,U avail,U kstop,const uint8_t* wb,U wb_len,
                                         unsigned& m,unsigned& d,U& added){
 const U common=std::min(kstop,std::min(avail,wb_len));
 const U k=common_digits(tp,avail,wb,wb_len,kstop);
 if(k<common){m=0;d=0;added=k+1;return;}
 if(kstop<=common){m=1;d=kstop<avail?1u+tp[kstop]:0u;added=kstop+(d?1u:0u);return;}
 const unsigned dx=common<avail?1u+tp[common]:0u;
 const unsigned dw=common<wb_len?1u+wb[common]:0u;
 if(dx!=dw){m=0;d=0;added=common+(dx?1u:0u);return;}
 m=1;d=0;added=common;
}
// A tuple of seven-digit u64 words, most significant word first. All words
// before the last are common: keep them by reference to one immutable
// dictionary representative, not a variable-length key per posting. [lo,hi)
// bounds the last word; all unexamined less significant words are unrestricted.
struct Band {U lo=0,hi=0; Load load;unsigned depth=0,width=0;U prefix_at=0;};
#ifdef PFP_PAGED_ROUTE_DIRECTORY
#include "paged_route_directory.hpp"
#include "paged_construction_route.hpp"
#endif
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
template<class ViewT>
struct BasicRoute {
 const ViewT& v;const uint8_t* text;U n,m;int team;rawview::Stop stop;
 U row_total; // total ordered rows of this route's descriptor set (default n)
 std::vector<Stripe> stripe;std::vector<Band> bands;std::vector<Layout> slices;Pages pages;
#ifdef PFP_PAGED_ROUTE_DIRECTORY
 std::unique_ptr<paged::PagedRouteDirectory> directory;
 std::unique_ptr<paged::PagedConstructionRoute> construction;
 U published_band_capacity=0,published_layout_capacity=0,flat_band_bytes=0,flat_layout_bytes=0;
 double directory_publish_s=0;
 mutable U plan_builds=0,plan_adopts=0;
 U shared_plan_jobs=0,shared_plan_resident_bytes=0;bool shared_plan_from_bands=false;
 std::shared_ptr<const finiteemit::SharedPlanData> shared_plan;
#endif
 U band_count()const{
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(directory)return directory->bands();
  if(construction)return construction->output_bands();
#endif
  return U(bands.size());
 }
 U band_capacity()const{
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(directory)return published_band_capacity;
#endif
  return U(bands.capacity());
 }
 U layout_capacity()const{
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(directory)return published_layout_capacity;
#endif
  return U(slices.capacity());
 }
 Band band(U b)const{
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(directory)return directory->band(b);
#endif
  need(b<bands.size(),"route band bounds");return bands[size_t(b)];
 }
 Layout layout(U b,int lane)const{
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(directory)return directory->layout(b,lane);
#endif
  need(b<bands.size() && lane>=0 && U(lane)<U(team),"route layout bounds");return slices[size_t(b)*team+size_t(lane)];
 }
#ifdef PFP_PAGED_ROUTE_DIRECTORY
 void report_paged_construction()const{
  if(!construction)return;
  const auto st=construction->stats();
  const U hist_b=U(team)*DIGITS*sizeof(Load);
  const U unit=sizeof(PostingEncoder<1>)+2*sizeof(InBuf);
  const U bounded_floor=narrow(Big(route_base(0))+construction->window_credit_bytes()+
   construction->work_credit_bytes()+hist_b+unit);
  std::fprintf(stderr,"PFP_ROUTE_CONSTRUCTION phase=final version=%" PRIu64 " magic=%.8s mode=%s bands_in=%" PRIu64 " bands_out=%" PRIu64 " team=%" PRIu64 " page_bands=%" PRIu64 " pages_in=%" PRIu64 " pages_frontier=%" PRIu64 " pages_out=%" PRIu64 " page_bytes=%" PRIu64 " payload_bytes=%" PRIu64 " file_extent_bytes=%" PRIu64 " touched_bytes=%" PRIu64 " cache_pages=%" PRIu64 " credit_bytes=%" PRIu64 " window_credit_bytes=%" PRIu64 " work_credit_bytes=%" PRIu64 " work_required_bytes=%" PRIu64 " frontier_reserved=%" PRIu64 " frontier_peak=%" PRIu64 " wave_peak=%" PRIu64 " lookups=%" PRIu64 " page_hits=%" PRIu64 " page_loads=%" PRIu64 " evictions=%" PRIu64 " page_read_bytes=%" PRIu64 " page_write_bytes=%" PRIu64 " pages_written=%" PRIu64 " max_cached_pages=%" PRIu64 " cached_peak_bytes=%" PRIu64 " pinned_peak_bytes=%" PRIu64 " fd_used=%" PRIu64 " fd_peak=%" PRIu64 " input_digest=%016" PRIx64 " output_digest=%016" PRIx64 " order_digest=%016" PRIx64 " bounded_floor_bytes=%" PRIu64 " lexical_order=1\n",
   construction->version(),paged::CONS_MAGIC,construction->wave_mode()?"wave":"serial",
   construction->input_bands(),construction->output_bands(),
   construction->team(),construction->page_bands(),construction->input_pages(),
   construction->frontier_pages(),construction->output_pages(),construction->page_bytes(),
   construction->payload_bytes(),construction->file_extent_bytes(),construction->touched_bytes(),
   construction->cache_pages(),construction->credit_bytes(),construction->window_credit_bytes(),
   construction->work_credit_bytes(),construction->work_required_bytes(),construction->frontier_capacity(),
   st.frontier_peak_frames,construction->wave_peak(),st.lookups,st.page_hits,st.page_loads,st.evictions,st.page_read_bytes,
   st.page_write_bytes,st.pages_written,st.max_cached_pages,st.cached_peak_bytes,
   st.pinned_peak_bytes,paged::PagedConstructionRoute::FDS_USED,paged::PagedConstructionRoute::FDS_PEAK,
   construction->input_digest(),construction->output_digest(),construction->order_digest(),bounded_floor);
 }
 void publish_paged_directory(const char* path){
  need(!directory,"duplicate paged route directory publication");
  const double t0=omp_get_wtime();
  const paged::DirectoryConfig cfg=paged::directory_config();
  std::string dir=path?path:"";
  const auto slash=dir.rfind('/');
  const std::string prefix=slash==std::string::npos?std::string():(slash?dir.substr(0,slash+1):std::string("/"));
  const std::string tmpl=prefix+".route-dir-XXXXXX";
  const U nb=band_count();
  if(construction){
   const U out_bands=construction->output_bands();
   need(out_bands==nb,"paged route construction output bands");
   flat_band_bytes=narrow(Big(out_bands)*sizeof(Band));
   flat_layout_bytes=narrow(Big(out_bands)*U(team)*sizeof(Layout));
   published_band_capacity=out_bands;published_layout_capacity=narrow(Big(out_bands)*U(team));
   report_paged_construction();
   if(construction->wave_mode()){
    construction->begin_leaf_stream();
    directory=paged::PagedRouteDirectory::create_scratch_stream(tmpl.c_str(),out_bands,U(team),
     cfg.cache_pages,cfg.credit_bytes,cfg.plan_cache_jobs,
     [&](U pi,char* payloadp,U count){
      (void)pi;
      construction->gather_leaf_page(payloadp,count);
     });
    need(construction->leaf_stream_complete(),"paged route construction leaf stream coverage");
   }else{
    directory=paged::PagedRouteDirectory::create_scratch_stream(tmpl.c_str(),out_bands,U(team),
     cfg.cache_pages,cfg.credit_bytes,cfg.plan_cache_jobs,
     [&](U pi,char* payloadp,U count){
      (void)count;
      construction->copy_output_page_payload(pi,payloadp);
     });
   }
   construction.reset();
  }else{
   const U ns=U(slices.size());
   need(ns==nb*U(team),"paged route directory layout coverage");
   flat_band_bytes=narrow(Big(bands.capacity())*sizeof(Band));
   flat_layout_bytes=narrow(Big(slices.capacity())*sizeof(Layout));
   published_band_capacity=U(bands.capacity());published_layout_capacity=U(slices.capacity());
   directory=paged::PagedRouteDirectory::create_scratch(tmpl.c_str(),bands,slices,U(team),cfg.cache_pages,cfg.credit_bytes,cfg.plan_cache_jobs);
   std::vector<Band>().swap(bands);std::vector<Layout>().swap(slices);
  }
  directory_publish_s=omp_get_wtime()-t0;
  std::fprintf(stderr,"PFP_ROUTE_DIRECTORY phase=publish version=%" PRIu64 " magic=%.8s bands=%" PRIu64 " team=%d page_bands=%" PRIu64 " pages=%" PRIu64 " page_bytes=%" PRIu64 " file_bytes=%" PRIu64 " flat_band_bytes=%" PRIu64 " flat_layout_bytes=%" PRIu64 " flat_metadata_bytes=%" PRIu64 " cache_pages=%" PRIu64 " credit_bytes=%" PRIu64 " plan_cache_jobs=%" PRIu64 " fd_used=%" PRIu64 " fd_peak=%" PRIu64 " digest=%016" PRIx64 " lexical_order=1 publish_s=%.6f released_bytes=%" PRIu64 "\n",
   directory->version(),paged::DIR_MAGIC,nb,team,directory->page_bands(),directory->page_count(),directory->page_bytes(),directory->file_bytes(),flat_band_bytes,flat_layout_bytes,narrow(Big(flat_band_bytes)+flat_layout_bytes),cfg.cache_pages,directory->credit_bytes(),cfg.plan_cache_jobs,paged::PagedRouteDirectory::FDS_USED,paged::PagedRouteDirectory::FDS_PEAK,directory->digest(),directory_publish_s,narrow(Big(flat_band_bytes)+flat_layout_bytes));
 }
 void report_paged_directory()const{
  if(!directory)return;
  const auto st=directory->stats();
  std::fprintf(stderr,"PFP_ROUTE_DIRECTORY phase=final version=%" PRIu64 " bands=%" PRIu64 " pages=%" PRIu64 " page_bytes=%" PRIu64 " file_bytes=%" PRIu64 " flat_metadata_bytes=%" PRIu64 " cache_pages=%" PRIu64 " credit_bytes=%" PRIu64 " lookups=%" PRIu64 " page_hits=%" PRIu64 " page_loads=%" PRIu64 " evictions=%" PRIu64 " page_read_bytes=%" PRIu64 " max_cached_pages=%" PRIu64 " pinned_peak_bytes=%" PRIu64 " verify_pages=%" PRIu64 " fd_used=%" PRIu64 " fd_peak=%" PRIu64 " plan_builds=%" PRIu64 " plan_adopts=%" PRIu64 " plan_jobs=%" PRIu64 " plan_resident_bytes=%" PRIu64 " plan_from_bands=%u digest=%016" PRIx64 "\n",
   directory->version(),directory->bands(),directory->page_count(),directory->page_bytes(),directory->file_bytes(),narrow(Big(flat_band_bytes)+flat_layout_bytes),directory->cache_pages(),directory->credit_bytes(),st.lookups,st.page_hits,st.page_loads,st.evictions,st.page_read_bytes,st.max_cached_pages,st.pinned_peak_bytes,st.verify_pages,paged::PagedRouteDirectory::FDS_USED,paged::PagedRouteDirectory::FDS_PEAK,plan_builds,plan_adopts,shared_plan_jobs,shared_plan_resident_bytes,unsigned(shared_plan_from_bands),directory->digest());
 }
#endif
 PostingRam resident;
 int fd=-1;U active_lo=0,active_hi=UINT64_MAX,wire=0,transferred=0,array_bound=0;double census_s=0,plan_s=0,encode_s=0,fsync_s=0;
 // Exact Route phase split (additive instrumentation; no algorithm change).
 double root_census_s=0,root_plan_s=0,root_encode_s=0,refine_s=0,refine_decode_s=0,refine_encode_s=0,refine_space_s=0;
 U refine_parents=0,refine_steps=0,refine_splits=0,refine_unary=0,refine_keep=0,refine_write_offsets=0;
 // Additive occupancy counters: CPU per phase, effective encoder lanes and
 // root lane work spread. No algorithm or output change.
 double root_encode_cpu_s=0;
 int root_encode_lanes=0,encode_lanes_last=0;unsigned root_encode_enc_type=0,encode_type_last=0;
 unsigned root_encode_map=0,encode_map_last=0;
 U root_counted_lane_min=0,root_counted_lane_max=0,root_routed_lane_min=0,root_routed_lane_max=0;
 U root_buckets=0,final_bands=0,max_depth_used=0,refined_offsets=0,root_offsets=0,census_bytes=0,posting_read=0,posting_extent=0,posting_peak=0;
 BasicRoute(const ViewT& view,const uint8_t* src,U len,U ranks,int workers,rawview::Stop guard):v(view),text(src),n(len),m(ranks),team(workers),stop(guard),row_total(len){}
 int scratch_fd()const{return resident.scratch>=0?resident.scratch:fd;}
 BasicRoute(const BasicRoute&)=delete;~BasicRoute(){
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  report_paged_directory();
#endif
  if(fd!=-1)close(fd);}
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
  if constexpr(requires{ v.for_heads(s.lo,s.hi,visit); }){ v.for_heads(s.lo,s.hi,visit); return; }
  for(U r=s.lo+1;r<=s.hi;++r){if(!(r%8192))stop.check();if(v.is_head(r)){auto w=v.word(r);U owned=w.len-(w.next?8:0);need(owned,"empty representative");visit(r,w,owned);}}}
 template<class F>void offsets(rawview::Word w,U owned,F visit)const{
  const auto* p=text+w.p;
  for(U base=0;base<owned;){U last=base+std::min<U>(owned-base,65536);if(base)stop.check();
   for(U o=base;o<last;++o){
    if constexpr (requires(const ViewT& vv, rawview::Word ww, U oo) { vv.offset_selected(ww,oo); }) {
     if(!v.offset_selected(w,o))continue;
    }
    visit(o,prefix_ordinal(p,w.len,o));}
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
 void record_rows_floor(U band_bytes,U layout_bytes,U hist_bytes,U extent_map_bytes,U grant,
                        U construction_window=0,U construction_working=0){
  if(!v.scratch_dir)return;
  U unit=sizeof(PostingEncoder<1>)+2*sizeof(InBuf),fixed=narrow(route_base(0));
  U floor=narrow(Big(fixed)+band_bytes+layout_bytes+hist_bytes+extent_map_bytes+
                 construction_window+construction_working+unit);
  if(floor<=route_floor)return;
  route_floor=floor;
  if(construction_window||construction_working)
   std::fprintf(stderr,"PFP_ROWS_FLOOR phase=route anonymous_bytes=%" PRIu64 " view_controls=%" PRIu64 " stripes=%zu bands=%" PRIu64 " layouts=%" PRIu64 " histogram=%" PRIu64 " extent_map=%" PRIu64 " encoder_decode=%" PRIu64 " grant=%" PRIu64 " construction_window=%" PRIu64 " construction_working=%" PRIu64 "\n",
    floor,v.control_bytes(),team*sizeof(Stripe),band_bytes,layout_bytes,hist_bytes,extent_map_bytes,unit,grant,construction_window,construction_working);
  else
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
 struct Census {U buckets=0,root_buckets=0,max_bucket=0,bytes=0,visits=0,posting_read=0,multiword_buckets=0,peak_wire=0;unsigned width=ROOT_WIDTH;double seconds=0,root_s=0,root_plan_s=0,root_encode_s=0,refine_s=0,encode_seconds=0,space_seconds=0;
  U refine_parents=0,refine_steps=0,refine_splits=0,refine_unary=0,refine_keep=0,refine_write_offsets=0;
  double decode_cpu=0,encode_cpu=0,witness_s=0,witness_cpu=0;
  U encode_batches=0,encode_threads_min=UINT64_MAX,wave_min=UINT64_MAX,wave_singletons=0,encode_direct=0;
  U decode_chunk_passes=0,decode_chunk_tasks=0,encode_stage_batches=0,encode_stage_out_peak=0;
  U encode_map_batches=0,encode_map_out_peak=0;};
 // A parent remains readable until all its child streams close. Reuse retired
 // extents before extending the file, coalescing adjacent holes. Each level
 // handles disjoint parents (no raw text, key, or per-occurrence row spools).
 struct PostingSpace {
  std::map<U,U> free; // start -> exclusive end
  void release(U lo,U hi,U& extent){if(lo==hi)return;auto it=free.lower_bound(lo);
   if(it!=free.begin()){auto prev=std::prev(it);if(prev->second==lo){lo=prev->first;free.erase(prev);}}
   if(it!=free.end() && hi==it->first){hi=it->second;free.erase(it);}
   if(hi==extent)extent=lo;else free.emplace(lo,hi);}
  U place(Layout& s,U universe,U& extent){s.place(0,universe);U len=s.end();if(!len)return 0;
   for(auto i=free.begin();i!=free.end();++i){U at=i->first,end=i->second;if(end-at<len)continue;
    free.erase(i);if(at+len<end)free.emplace(at+len,end);s.low_at=at;s.high_at+=at;return len;}
   s.low_at=extent;s.high_at+=extent;extent=s.end();return len;}
 };
 // The byte grant buys concurrent encoding stripes, not permanently live
 // 4 KiB buffers for every (range,stripe). Short-buffer mode has exactly the
 // same contiguous bit streams. Sampled/fragmented files retain BUF writers.
 template<class Work>void encode_stripes(int& writer,U ranges,Big fixed,U grant,Big scratch_limit,U& peak,Work work){
  if(fixed+sizeof(PostingEncoder<1>)+2*sizeof(InBuf)+resident.charge(wire)>grant)resident.spill(writer);
  fixed+=resident.charge(wire);
  const EncoderRungChoice choice=choose_encoder_rung(ENCODER_RUNGS.data(),ENCODER_RUNGS.size(),team,ranges,fixed,grant);
  // Map the already-extended payload for this encode pass. MAP_SHARED writes
  // into disjoint extents replace per-flush same-inode pwrite syscalls with
  // page-cache stores; the fallback sink keeps the exact fd path otherwise.
  U* mapped=nullptr;U mapped_bytes=0;
  if(choice.lanes){
   struct stat st{};
   if(!fstat(writer,&st) && st.st_size>0 && U(st.st_size)<=PTRDIFF_MAX){
    const U bytes=U(st.st_size);
    void* p=mmap(nullptr,bytes,PROT_READ|PROT_WRITE,MAP_SHARED,writer,0);
    if(p!=MAP_FAILED){mapped=static_cast<U*>(p);mapped_bytes=bytes;}
   }
  }
  auto unmap=[&](){if(mapped){need(!munmap(mapped,mapped_bytes),"unmap posting payload");mapped=nullptr;mapped_bytes=0;}};
  // Keep a bounded resident window on very large mapped payloads: release the
  // mapping's PTEs periodically while MAP_SHARED page-cache bytes stay intact.
  static constexpr U PAYLOAD_MAP_RELEASE_BUDGET=U(2)<<30;
  PayloadRelease release_state;
  PayloadSink sink{mapped,writer};
  if(mapped && mapped_bytes>PAYLOAD_MAP_RELEASE_BUDGET){
   release_state.base=mapped;release_state.bytes=mapped_bytes;
   release_state.local_budget=std::max<U>(4096,PAYLOAD_MAP_RELEASE_BUDGET/U(team));
   sink.release=&release_state;
  }
  auto launch=[&]<unsigned N>()->bool{
   using E=PostingEncoder<N>;Big per=Big(ranges)*sizeof(E)+2*sizeof(InBuf);
   if(fixed+per>grant)return false;
   int lanes=int(std::min<Big>(team,(grant-fixed)/per));
   array_bound=std::max(array_bound,narrow(fixed+lanes*per));
   encode_lanes_last=lanes;encode_type_last=unsigned(N);encode_map_last=mapped?1u:0u;
#pragma omp parallel for num_threads(lanes) schedule(dynamic,1)
   for(int lane=0;lane<team;++lane){std::vector<E> enc(ranges);PayloadSink local=sink;work(lane,enc,local);}
   return true;
  };
  bool ran=false;
  if(choice.words==BUF)ran=launch.template operator()<BUF>();
  else if(choice.words==256)ran=launch.template operator()<256>();
  else if(choice.words==128)ran=launch.template operator()<128>();
  else if(choice.words==64)ran=launch.template operator()<64>();
  else if(choice.words==32)ran=launch.template operator()<32>();
  else if(choice.words==8)ran=launch.template operator()<8>();
  else if(choice.words==1)ran=launch.template operator()<1>();
  if(ran){unmap();return;}
  unmap();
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
  encode_map_last=0;
  PayloadSink cursor_sink{nullptr,writer};
  for(int lane=0;lane<team;++lane){need(!ftruncate(writer,wire) && !ftruncate(writer,end),"new posting cursor tail");Cursor cursor{writer,wire};work(lane,cursor,cursor_sink);}
  need(!ftruncate(writer,wire),"retire posting cursor tail");
 }
 // Repartition just a heavy parent's monotone posting streams. Two bounded
 // sequential decodes: count the next digit, then distribute to the new EF
 // intervals. No scan of unrelated dictionary offsets, even at mixed depths.
 void refine(int& writer,U target,bool by_slots,U arrays,U other_files,Census& c){
  PostingSpace space;c.peak_wire=std::max(c.peak_wire,wire);
  auto weight=[&](Load z){return by_slots?z.d:z.rows;};
  if(std::none_of(bands.begin(),bands.end(),[&](const Band& b){return weight(b.load)>target;}))return;
#ifdef PFP_PARALLEL_ROUTE_REFINE
  if(refine_parallel(writer,target,by_slots,arrays,other_files,c))return;
#endif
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
    ++c.refine_steps;
    if(weight(parent.load)<=target){finish(parent,src.data());continue;}
    ++c.refine_parents;
    const unsigned previous=parent.width;
    need(parent.hi-parent.lo==unit(local_width(previous)),"over-target range is not one radix prefix");
    if(parent.depth<previous || previous==UINT_MAX){
     bool equal=parent.depth<previous; // END is followed by implicit zeros forever.
     if(!equal){ // At the journal limit distinguish exhausted keys from a real unexamined tail.
      equal=true;for(int lane=0;lane<team && equal;++lane){auto& s=stripe[lane];decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){
       auto [r,off]=pages.locate(s.base*PAGE+rel);if(v.word(r).len-off>previous)equal=false;});}}
     std::fprintf(stderr,"PFP_RADIX_NOTE w=%u word=%u lo=%" PRIu64 " hi=%" PRIu64 " bucket=%" PRIu64 " target=%" PRIu64 " action=keep_whole reason=%s\n",
      previous,word_number(previous),parent.lo,parent.hi,weight(parent.load),target,equal?"identical_complete_finite_keys resolution=successor_rank":"representation_limit unexamined_digits=1 limit=journal_unsigned_depth");
     ++c.refine_keep;c.max_bucket=std::max(c.max_bucket,weight(parent.load));finish(parent,src.data());continue;
    }
    unsigned width=previous+1,local=local_width(width);c.width=std::max(c.width,width);
    auto scan=[&](int lane,auto visit){auto& s=stripe[lane];decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){
     auto [rank,off]=pages.locate(s.base*PAGE+rel);auto w=v.word(rank);visit(rel,rank,digit(text+w.p,w.len,off,previous),w.p+off);});};
    double t=omp_get_wtime();std::vector<std::array<Load,DIGITS>> hist(team);U bytes=0,witness=UINT64_MAX;
#pragma omp parallel for num_threads(team) reduction(+:bytes) reduction(min:witness)
    for(int lane=0;lane<team;++lane){scan(lane,[&](U,U r,unsigned d,U pos){auto& z=hist[lane][d];++z.d;z.rows+=v.after_head(r)-r;bytes+=d!=0;
      if(local==1)witness=std::min(witness,pos);});}
    c.seconds+=omp_get_wtime()-t;c.bytes+=bytes;c.visits+=parent.load.d;
    for(int lane=0;lane<team;++lane)c.posting_read+=8*(src[lane].fmt.low+src[lane].used_high);
    // Opening a new word fixes the entire tuple of preceding words. Save one
    // witness for that prefix; no key extension or comparison in other buckets.
    U base=local==1?0:parent.lo,prefix_at=local==1?witness:parent.prefix_at;
    std::vector<Band> children;std::array<unsigned,DIGITS> child{};Load total;--c.buckets;U max_child=0;
    for(unsigned d=0;d<DIGITS;++d){Load z;for(auto& h:hist){z.d+=h[d].d;z.rows+=h[d].rows;}if(!z.d)continue;
     add_prefix(children,base+U(d)*unit(local),width,z,target,by_slots,prefix_at);child[d]=children.size()-1;
     total.d+=z.d;total.rows+=z.rows;++c.buckets;max_child=std::max(max_child,weight(z));if(weight(z)<=target)c.max_bucket=std::max(c.max_bucket,weight(z));}
    need(total.d==parent.load.d && total.rows==parent.load.rows,"radix child coverage");
    if(local==1){c.multiword_buckets+=previous==WORD_DIGITS;
     std::fprintf(stderr,"PFP_RADIX_EXTEND w=%u word=%u next_word=%u bucket=%" PRIu64 " target=%" PRIu64 " max_child=%" PRIu64 " child_ranges=%zu\n",
      previous,word_number(previous),word_number(width),weight(parent.load),target,max_child,children.size());}
    std::vector<Layout> dest(children.size()*team);
    if(children.size()==1){++c.refine_unary;std::copy(src.begin(),src.end(),dest.begin());}else{
     ++c.refine_splits;c.refine_write_offsets+=total.d;
     double tsp=omp_get_wtime();
     for(int lane=0;lane<team;++lane)for(unsigned d=0;d<DIGITS;++d){auto& z=dest[child[d]*team+lane];z.count+=hist[lane][d].d;z.rows+=hist[lane][d].rows;}
     for(U j=0;j<children.size();++j)for(int lane=0;lane<team;++lane){auto& z=dest[j*team+lane];space.place(z,stripe[lane].pages*PAGE,wire);}
     c.space_seconds+=omp_get_wtime()-tsp;
     need(wire<=INT64_MAX && (by_slots || Big(other_files)+wire<=2*Big(n)),"refined posting scratch extent");
     if(resident.charge(wire)>resident.limit)resident.spill(writer);
     c.peak_wire=std::max(c.peak_wire,wire);need(!ftruncate(writer,off_t(wire)),"extend refined posting payload");
     U band_bytes=(bands.capacity()+leaves.capacity()+pending.capacity()+children.capacity())*sizeof(Band);
     U layout_bytes=(slices.capacity()+layouts.capacity()+todo.capacity()+src.capacity()+dest.capacity())*sizeof(Layout);
     U hist_bytes=team*DIGITS*sizeof(Load),extent_map_bytes=space.free.size()*64;
     Big fixed=route_base(pages.count)+band_bytes+layout_bytes+hist_bytes+extent_map_bytes;
     record_rows_floor(band_bytes,layout_bytes,hist_bytes,extent_map_bytes,arrays);
     double tenc=omp_get_wtime();
     encode_stripes(writer,children.size(),fixed,arrays,by_slots?Big(INT64_MAX):2*Big(n)-other_files,c.peak_wire,[&](int lane,auto& enc,auto& sink){scan(lane,[&](U rel,U,unsigned d,U){U j=child[d];enc[j].put_sink(sink,dest[j*team+lane],stripe[lane].pages*PAGE,rel,stop);});
      for(U j=0;j<children.size();++j)enc[j].finish_sink(sink,dest[j*team+lane]);});
     c.encode_seconds+=omp_get_wtime()-tenc;
     double tsr=omp_get_wtime();
     for(int lane=0;lane<team;++lane)space.release(src[lane].low_at,src[lane].end(),wire);
     c.space_seconds+=omp_get_wtime()-tsr;
    }
    for(U j=children.size();j--;){pending.push_back(children[j]);todo.insert(todo.end(),dest.begin()+j*team,dest.begin()+(j+1)*team);}
   }
  }
  bands.swap(leaves);slices.swap(layouts);
  need(!ftruncate(writer,off_t(wire)),"trim retired radix postings");
  bands.shrink_to_fit();slices.shrink_to_fit();
 }
#ifdef PFP_PARALLEL_ROUTE_REFINE
 // Exact parallel parent-local refinement across independent heavy prefixes.
 // Deterministic wave order, fixed task pool, byte credits, lexical result
 // assembly. Falls back to the serial DFS when the resident posting memfd is
 // active, because its charge sizes the Emit arena. Output bands, posting token
 // streams, plan and output bytes are exact; the unlinked scratch extent
 // placement is deterministic per wave order and may differ from serial DFS
 // placement. Unconditional default production path since W56; a stale
 // disable/invalid env value is refused by name.
 static bool parallel_route_refine_enabled(){
  const char* s=std::getenv("PFP_PARALLEL_ROUTE_REFINE");
  if(s && *s && std::strcmp(s,"1")!=0){
   std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=gate name=PFP_PARALLEL_ROUTE_REFINE value=%s expected=1\n",s);
   rawview::refuse("parallel route refine: PFP_PARALLEL_ROUTE_REFINE is no longer an opt-in/disable gate");
  }
  return true;
 }
 static bool parallel_route_u(const char* s,U& v){
  if(!s||!*s)return false;U x=0;
  for(;*s;++s){if(*s<'0'||*s>'9')return false;U d=U(*s-'0');if(x>(UINT64_MAX-d)/10)return false;x=x*10+d;}
  v=x;return true;
 }
 struct ParallelEvent {U lo=0,hi=0,bucket=0,target=0,max_child=0;unsigned w=0,word=0,next_word=0;size_t children=0;bool note=false,equal=false;};
 struct ParallelPlan {enum Kind:unsigned char{Keep,Unary,Split};Kind kind=Keep;Band band;std::vector<Band> children;U split=UINT64_MAX;};
 struct ParallelSplit {U node=0;std::array<unsigned,DIGITS> child{};U nchild=0;std::vector<Layout> dest;unsigned enc_type=0;U per=0;};
 struct ParallelJob {unsigned split;int lane;U words=0,out=0,src=0;};
 // Bounded first-divergence lookahead constants and controls (W14). The
 // lookahead length, lookahead generations per descriptor and per-parent bin
 // fan-out are hard-capped here; over-cap runtime controls refuse explicitly.
 static constexpr unsigned PARALLEL_LOOKAHEAD_MAX=256,PARALLEL_LOOKAHEAD_BINS=513,PARALLEL_LOOKAHEAD_GENERATIONS=16;
 static unsigned digit_suffix(const uint8_t* raw,U pos,U len,U at){return at<len?1u+raw[pos+at]:0u;}
 static U prefix_word_at_digits(const uint8_t* raw,U pos,U len,U digits){
  unsigned local=local_width(unsigned(digits));U start=digits-local,k=0;
  for(unsigned i=0;i<local;++i)k+=U(digit_suffix(raw,pos,len,start+i))*unit(i+1);
  return k;
 }
 static Band single_band(U key,unsigned width,Load z,U prefix_at){
  Band b;b.lo=key;b.hi=key+unit(local_width(width));b.load=z;b.width=width;b.prefix_at=prefix_at;
  unsigned local=local_width(width);b.depth=width-local+common_depth(b.lo,b.hi,local);return b;
 }
 static Band range_band(U lo,U hi,unsigned width,Load z,U prefix_at){
  Band b;b.lo=lo;b.hi=hi;b.load=z;b.width=width;b.prefix_at=prefix_at;
  unsigned local=local_width(width);b.depth=width-local+common_depth(b.lo,b.hi,local);return b;
 }
 // Fixed per-lane posting batch for the gated parallel/lookahead refinement
 // paths. Decoding a short run before resolving its spans lets each lane
 // overlap the independent ordinal/phrase/offset/head loads of several
 // postings instead of serialising one dependent lookup chain per posting.
 // The batch size is a compile-time constant (independent of pool, credit and
 // window), so exact outputs and work counters are unchanged.
 static constexpr U REFINE_SPAN_BATCH=32;
 template<class Run>
 void decode_span_batch(int fd,const Layout& s,U universe,Run&& run)const{
  std::array<U,REFINE_SPAN_BATCH> tokens;U used=0;
  decode(fd,s,universe,stop,[&](U rel){tokens[size_t(used++)]=rel;
   if(used==REFINE_SPAN_BATCH){run(tokens.data(),used);used=0;}});
  if(used)run(tokens.data(),used);
 }
 // Decode a pre-staged copy of the same EF words (main extent then tail
 // fragment) in memory. Produces exactly the same token sequence as
 // decode_span_batch on the payload fd.
 template<class Run>
 void decode_span_batch_mem(const U* low_words,U low_count,const U* high_words,U high_count,
                            const Layout& s,U universe,Run&& run)const{
  std::array<U,REFINE_SPAN_BATCH> tokens;U used=0;
  MemBuf low(low_words,low_count),high(high_words,high_count);
  decode_with(s,universe,stop,low,high,[&](U rel){tokens[size_t(used++)]=rel;
   if(used==REFINE_SPAN_BATCH){run(tokens.data(),used);used=0;}});
  if(used)run(tokens.data(),used);
 }
 // Decode the same EF words directly from a MAP_SHARED payload mapping (main
 // extent then tail fragment per Layout). Disjoint child destinations are
 // written into the same mapping; no staged read arena or fd read is needed.
 template<class Run>
 void decode_span_batch_map(const U* base,const Layout& s,U universe,Run&& run)const{
  std::array<U,REFINE_SPAN_BATCH> tokens;U used=0;
  decode_mapped(base,s,universe,stop,[&](U rel){tokens[size_t(used++)]=rel;
   if(used==REFINE_SPAN_BATCH){run(tokens.data(),used);used=0;}});
  if(used)run(tokens.data(),used);
 }
 // Bounded per-stream resolve memo for resolve_spans. Posting tokens inside a
 // lane/task are strictly increasing, and pages.locate is a pure function of
 // token/PAGE, so a repeated page reuses the previous (rank, offsets base) and
 // a repeated rank (the next page of the same phrase occurrence) reuses the
 // previous span/frequency. Only the immediately preceding page/rank is held
 // (O(1) per lane/task); every other token runs the unchanged live lookup.
 struct SpanMemo {U page=UINT64_MAX,rank=0,base=0,p=0,len=0,rows=0;};
 void resolve_spans(U stripe_base,const U* tokens,U n,U* ranks,U* offs,
                    rawview::WordSpan* spans,U* rows,SpanMemo& memo)const{
  need(n<=REFINE_SPAN_BATCH,"resolve batch too large");
  if(!n)return;
  const U first_rank=memo.rank;
  U cur_rank=first_rank,cur_page=memo.page,cur_base=memo.base;
  const bool dense=pages.base_ranks.empty();
  U miss_rank[REFINE_SPAN_BATCH];U nm=0;
  for(U i=0;i<n;++i){
   const U tok=tokens[i],page=tok/PAGE;
   if(page==cur_page){ranks[i]=cur_rank;offs[i]=PAGE*(page-cur_base)+(tok%PAGE);}
   else if(dense && cur_page!=UINT64_MAX && page==cur_page+1 && stripe_base+page<pages.count){
    // Monotone stripe tokens usually advance exactly one page: an extra page
    // continues the previous rank, a base page starts the next rank. Same
    // (rank,offset) as pages.locate without the anchor popcount walk.
    if(pages.extra_page(stripe_base+page)){ranks[i]=cur_rank;offs[i]=PAGE*(page-cur_base)+(tok%PAGE);}
    else{ranks[i]=cur_rank+1;offs[i]=tok%PAGE;cur_base=page;}
    cur_page=page;cur_rank=ranks[i];
   }
   else{
    auto [rank,off]=pages.locate(stripe_base*PAGE+tok);
    ranks[i]=rank;offs[i]=off;
    cur_page=page;cur_base=page-off/PAGE;cur_rank=rank;
   }
   if(ranks[i]!=(i?ranks[i-1]:first_rank))miss_rank[nm++]=ranks[i];
  }
  if(nm){
   rawview::WordSpan ms[REFINE_SPAN_BATCH];U mf[REFINE_SPAN_BATCH];
   v.spans(miss_rank,ms,nm);
   if(rows)v.after_heads(miss_rank,mf,nm);
   U k=0;
   for(U i=0;i<n;++i){
    if(ranks[i]!=(i?ranks[i-1]:first_rank)){spans[i]=ms[k];if(rows)rows[i]=mf[k];++k;}
    else{spans[i]=i?spans[i-1]:rawview::WordSpan{memo.p,memo.len};
     if(rows)rows[i]=i?rows[i-1]:memo.rows;}
   }
   memo.p=spans[n-1].p;memo.len=spans[n-1].len;if(rows)memo.rows=rows[n-1];
  }else{
   for(U i=0;i<n;++i){spans[i]=rawview::WordSpan{memo.p,memo.len};if(rows)rows[i]=memo.rows;}
  }
  memo.page=cur_page;memo.rank=cur_rank;memo.base=cur_base;
 }
 static U first_posting_rel(int fd,const Layout& s,const rawview::Stop& stop){
  need(s.count,"lookahead witness on empty posting stream");
  InBuf high(fd,s.high_at,s.used_high,s.fmt.high,s.high_tail);
  unsigned l=s.fmt.l;U lowbits=0;bool loaded=false;
  for(U w=0;w<s.used_high;++w){
   if(!(w%65536))stop.check();
   U m=high.get();
   if(!m)continue;
   U select=narrow(Big(w)*64+Big(std::countr_zero(m)));
   if(l && !loaded){InBuf low(fd,s.low_at,s.fmt.low,s.fmt.low,s.low_tail);lowbits=low.get();loaded=true;}
   return narrow((Big(select)<<l)|(lowbits&mask(l)));
  }
  need(false,"lookahead witness missing from posting stream");return 0;
 }
 static void lookahead_control(const char* kind,const char* s,U& v,U maxv){
  U x=0;
  if(!s||!parallel_route_u(s,x)||!x||x>maxv){
   std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=%s value=%s max=%" PRIu64 "\n",kind,s?s:"",maxv);
   rawview::refuse("parallel route lookahead: invalid or over-cap private control");
  }
  v=x;
 }
 // First-divergence lookahead is the production default at L=128 with
 // generations=3 and bin_cap=513.  Explicit bounded tuning controls may still
 // override L/G/bin_cap; zero or over-cap values refuse rather than disable.
 static constexpr unsigned PARALLEL_LOOKAHEAD_DEFAULT=128;
 static bool lookahead_env(U& L,U& G,U& bins){
  L=PARALLEL_LOOKAHEAD_DEFAULT;G=3;bins=PARALLEL_LOOKAHEAD_BINS;
  if(const char* s=std::getenv("PFP_ROUTE_LOOKAHEAD"))lookahead_control("lookahead",s,L,PARALLEL_LOOKAHEAD_MAX);
  if(const char* g=std::getenv("PFP_ROUTE_LOOKAHEAD_GENERATIONS"))lookahead_control("lookahead_generations",g,G,PARALLEL_LOOKAHEAD_GENERATIONS);
  if(const char* b=std::getenv("PFP_ROUTE_LOOKAHEAD_BINS"))lookahead_control("lookahead_bins",b,bins,PARALLEL_LOOKAHEAD_BINS);
  return true;
 }
 // Fixed lexical window size for allocation/encode/release; a constant, not
 // derived from pool/credit, so scratch extent placement is deterministic.
 static constexpr U PARALLEL_ROUTE_WINDOW=8;
 // W114 approved bounded credits. Stop divergence histograms: K=3 exact Load
 // tables per lane (kstop 1..3) reconstructed from the main lookahead decode
 // instead of a second stop decode. Routing side array: one 2-byte tag per
 // posting for the fixed-constant bounded window (see ROUTE_TAG_WINDOW_BYTES).
 static constexpr unsigned STOP_HIST_K=3;
 static constexpr U ROUTE_TAG_WINDOW_BYTES=U(384)<<20;
 static constexpr U ROUTE_TAG_MAX_LEFF=255; // dk*257+dx fits a 16-bit tag below 256
 struct StopLaneHist {
  std::array<std::array<Load,DIGITS>,STOP_HIST_K> div{};
  void clear(){std::memset(div.data(),0,sizeof(div));}
 };
 struct LookLaneState {
  std::array<Load,DIGITS> hist1{};
  std::array<Load,PARALLEL_LOOKAHEAD_MAX> lower{},higher{};
  std::array<uint16_t,PARALLEL_LOOKAHEAD_MAX> lmin{},lmax{},hmin{},hmax{};
  Load match{};U minpos=UINT64_MAX,bytes=0;
  LookLaneState(){lmin.fill(0xFFFF);lmax.fill(0);hmin.fill(0xFFFF);hmax.fill(0);}
  // Reuse a pooled lane state: identical zeroed state for every level below
  // `leff` (entries at/above leff are never read before the next reset).
  void reset(U leff){hist1.fill(Load{});match=Load{};minpos=UINT64_MAX;bytes=0;
   if(leff>PARALLEL_LOOKAHEAD_MAX)leff=PARALLEL_LOOKAHEAD_MAX;
   for(U k=0;k<leff;++k){lower[size_t(k)]=Load{};higher[size_t(k)]=Load{};
    lmin[size_t(k)]=0xFFFF;lmax[size_t(k)]=0;hmin[size_t(k)]=0xFFFF;hmax[size_t(k)]=0;}}
 };
 struct LPlan {enum Kind:unsigned char{Keep,Unary,Split};Kind kind=Keep;Band band;std::vector<Band> children;U split=UINT64_MAX,next_gen=0;};
 struct LSplit {
  U node=0,nchild=0;std::vector<Layout> dest;unsigned enc_words=0;U per=0;
  unsigned mode=0; // 0 digit_at_pos, 1 lookahead open window, 2 lookahead stopped window
  U digit_pos=0,base_width=0,split_pos=0,kstop=0,leff=0,wpos=0,wlen=0;
  std::array<unsigned,DIGITS> child{},level_child{};
  std::vector<unsigned> lower_idx,higher_idx;
  std::vector<uint16_t> wdigits;
  unsigned tag_kind=2; // 2 none, 1 (divk,divx) tag, 0 digit-at-digit_pos tag
  unsigned tag_w0digit=0;
 };
 struct WaveNode {Band band;U gen=0;};
 struct ParallelControls { int pool=0; U credit=0,extent=0,lookL=0,lookG=0,lookBins=0; bool credit_set=false,extent_set=false,lookahead=false; };
 bool parallel_route_precheck(int& pool,U& configured_credit,bool& credit_set){
  if(!parallel_route_refine_enabled())return false;
  pool=int(team);
  if(const char* s=std::getenv("PFP_ROUTE_POOL")){
   U v=0;if(!parallel_route_u(s,v)||!v){std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=pool value=%s team=%d\n",s,team);rawview::refuse("parallel route refine: invalid PFP_ROUTE_POOL");}
   pool=int(std::min<U>(v,U(team)));
  }
  if(const char* s=std::getenv("PFP_ROUTE_CREDIT")){
   U v=0;if(!parallel_route_u(s,v)||!v){std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=credit value=%s\n",s);rawview::refuse("parallel route refine: invalid PFP_ROUTE_CREDIT");}
   configured_credit=v;credit_set=true;
  }
  if(resident.scratch>=0){
   std::fprintf(stderr,"PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings wire=%" PRIu64 " limit=%" PRIu64 "\n",U(wire),U(resident.limit));
   return false;
  }
  return true;
 }
 bool parallel_route_controls(ParallelControls& pc){
  if(!parallel_route_precheck(pc.pool,pc.credit,pc.credit_set))return false;
  pc.extent=0;pc.extent_set=false;
  if(const char* s=std::getenv("PFP_ROUTE_EXTENT_CREDIT")){
   U v=0;if(!parallel_route_u(s,v)||!v){std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=extent_credit value=%s\n",s);rawview::refuse("parallel route refine: invalid PFP_ROUTE_EXTENT_CREDIT");}
   pc.extent=v;pc.extent_set=true;
  }
  pc.lookahead=lookahead_env(pc.lookL,pc.lookG,pc.lookBins);
  return true;
 }
 void emit_parallel_event(const ParallelEvent& e) const {
  if(e.note)std::fprintf(stderr,"PFP_RADIX_NOTE w=%u word=%u lo=%" PRIu64 " hi=%" PRIu64 " bucket=%" PRIu64 " target=%" PRIu64 " action=keep_whole reason=%s\n",e.w,e.word,e.lo,e.hi,e.bucket,e.target,e.equal?"identical_complete_finite_keys resolution=successor_rank":"representation_limit unexamined_digits=1 limit=journal_unsigned_depth");
  else std::fprintf(stderr,"PFP_RADIX_EXTEND w=%u word=%u next_word=%u bucket=%" PRIu64 " target=%" PRIu64 " max_child=%" PRIu64 " child_ranges=%zu\n",e.w,e.word,e.next_word,e.bucket,e.target,e.max_child,e.children);
 }
 int band_order_cmp(const Band& a,const Band& b) const {
  auto complete_word=[&](const Band& x,U j){return key_word(text,n,x.prefix_at,j);};
  const U sa=a.width-local_width(a.width),sb=b.width-local_width(b.width);
  const U common=std::min(sa,sb);
  for(U j=0;j<common;j+=WORD_DIGITS){const U x=complete_word(a,j),y=complete_word(b,j);if(x!=y)return x<y?-1:1;}
  if(sa==sb){
   if(a.hi<=b.lo)return -1;if(b.hi<=a.lo)return 1;
   if(a.lo!=b.lo)return a.lo<b.lo?-1:1;return a.hi<b.hi?-1:(a.hi>b.hi?1:0);
  }
  if(sa<sb){const U wb=complete_word(b,sa);if(a.hi<=wb)return -1;if(wb<a.lo)return 1;return a.lo<=wb?-1:1;}
  const U wa=complete_word(a,sb);if(wa<b.lo)return -1;if(b.hi<=wa)return 1;return wa<=b.lo?-1:1;
 }
 // Flat (W13/W14) pipeline backend: keeps the original vector storage and
 // exact floor accounting; the same algorithm template drives the paged
 // construction backend below.
 template<class WaveT>
 struct FlatPipelineBackend {
  BasicRoute& r; int team; U teamu;
  std::vector<Band> leaves; std::vector<Layout> leaf_layouts;
  std::vector<WaveT> wave; std::vector<Layout> wave_layouts;
  std::vector<WaveT> next_w; std::vector<Layout> next_layouts;
  std::vector<ParallelEvent> events;
  FlatPipelineBackend(BasicRoute& route,int t):r(route),team(t),teamu(U(t)){}
  static Band item_band(const WaveT& x){if constexpr(std::is_same_v<WaveT,Band>)return x;else return x.band;}
  static U item_gen(const WaveT& x){if constexpr(std::is_same_v<WaveT,Band>)return 0;else return x.gen;}
  static WaveT make_item(const Band& b,U gen){if constexpr(std::is_same_v<WaveT,Band>){return b;}else{return WaveT{b,gen};}}
  U root_count() const {return U(r.bands.size());}
  void root_group(U i,Band& b,Layout* layouts) const {b=r.bands[size_t(i)];for(int lane=0;lane<team;++lane)layouts[lane]=r.slices[size_t(i)*size_t(team)+size_t(lane)];}
  void init_leaf(const Band& b,const Layout* src){leaves.push_back(b);leaf_layouts.insert(leaf_layouts.end(),src,src+team);}
  void init_heavy(const Band& b,const Layout* src,U gen){wave.push_back(make_item(b,gen));wave_layouts.insert(wave_layouts.end(),src,src+team);}
  U wave_size() const {return U(wave.size());}
  void load_window(U w0,U win,std::vector<Band>& wb,std::vector<Layout>& wl,std::vector<U>& wg) const {
   wb.resize(size_t(win));wl.resize(size_t(win)*size_t(team));wg.resize(size_t(win));
   for(U li=0;li<win;++li){const WaveT& it=wave[size_t(w0+li)];wb[size_t(li)]=item_band(it);wg[size_t(li)]=item_gen(it);
    for(int lane=0;lane<team;++lane)wl[size_t(li)*size_t(team)+size_t(lane)]=wave_layouts[size_t(w0+li)*size_t(team)+size_t(lane)];}
  }
  void begin_replace(U){} void end_replace(){}
  void collect_leaf(const Band& b,const Layout* src){leaves.push_back(b);leaf_layouts.insert(leaf_layouts.end(),src,src+team);}
  void collect_heavy(const Band& b,const Layout* src,U gen){next_w.push_back(make_item(b,gen));next_layouts.insert(next_layouts.end(),src,src+team);}
  void swap_wave(){wave.swap(next_w);wave_layouts.swap(next_layouts);std::vector<WaveT>().swap(next_w);std::vector<Layout>().swap(next_layouts);}
  template<class PL,class SP> void measure(const std::vector<PL>& pl,const std::vector<SP>& spv,U map_bytes,U arrays,bool credit_set,U configured_credit,U win_bytes,U& fixed_out,U& credit_out,U& band_bytes_out,U& layout_bytes_out) const {
   Big bb=Big(r.bands.capacity()+leaves.capacity())*sizeof(Band);
   if constexpr(std::is_same_v<WaveT,Band>)bb+=Big(wave.capacity()+next_w.capacity())*sizeof(Band);
   else bb+=Big(wave.capacity()+next_w.capacity())*sizeof(WaveT);
   for(const auto& p:pl)bb+=Big(p.children.capacity())*sizeof(Band);
   Big lb=Big(r.slices.capacity()+leaf_layouts.capacity()+wave_layouts.capacity()+next_layouts.capacity())*sizeof(Layout);
   for(const auto& sp:spv)lb+=Big(sp.dest.capacity())*sizeof(Layout);
   lb+=Big(win_bytes);
   band_bytes_out=narrow(bb);layout_bytes_out=narrow(lb);
   Big fixed=Big(r.route_base(r.pages.count))+bb+lb+map_bytes;
   need(fixed<=Big(UINT64_MAX),"parallel route refine: fixed floor overflow");
   fixed_out=U(fixed);
   U cap=fixed_out<arrays?arrays-fixed_out:0;
   if(credit_set)cap=std::min(cap,configured_credit);
   credit_out=cap;
  }
  void record_floor(U bb,U lb,U hist_bytes,U map_bytes,U arrays){r.record_rows_floor(bb,lb,hist_bytes,map_bytes,arrays);}
  void event_push(const ParallelEvent& e){events.push_back(e);}
  U event_count() const {return U(events.size());}
  void emit_events(){
   std::sort(events.begin(),events.end(),[](const ParallelEvent&a,const ParallelEvent&b){if(a.lo!=b.lo)return a.lo<b.lo;if(a.hi!=b.hi)return a.hi>b.hi;return a.note<b.note;});
   for(const auto& e:events)r.emit_parallel_event(e);
  }
  U finish(const char* order_msg,const char* coverage_msg){
   const U nl=U(leaves.size());
   std::vector<U> dest(static_cast<size_t>(nl));
   for(U i=0;i<nl;++i)dest[size_t(i)]=i;
   std::sort(dest.begin(),dest.end(),[&](U a,U b){const int c=r.band_order_cmp(leaves[size_t(a)],leaves[size_t(b)]);return c!=0?c<0:a<b;});
   std::vector<U> pos(static_cast<size_t>(nl));
   for(U k=0;k<nl;++k)pos[size_t(dest[size_t(k)])]=k;
   std::vector<Layout> tmp(static_cast<size_t>(team));
   for(U i=0;i<nl;++i)while(pos[size_t(i)]!=i){
    const U j=pos[size_t(i)];
    std::swap(leaves[size_t(i)],leaves[size_t(j)]);
    std::copy(leaf_layouts.begin()+size_t(i)*team,leaf_layouts.begin()+size_t(i+1)*team,tmp.begin());
    std::copy(leaf_layouts.begin()+size_t(j)*team,leaf_layouts.begin()+size_t(j+1)*team,leaf_layouts.begin()+size_t(i)*team);
    std::copy(tmp.begin(),tmp.end(),leaf_layouts.begin()+size_t(j)*team);
    std::swap(pos[size_t(i)],pos[size_t(j)]);
   }
   for(U i=1;i<nl;++i)if(r.band_order_cmp(leaves[size_t(i-1)],leaves[size_t(i)])>=0){
    std::fprintf(stderr,"PFP_ROUTE_ORDER_BAD i=%" PRIu64 " prev_lo=%" PRIu64 " prev_w=%u lo=%" PRIu64 " w=%u leaves=%" PRIu64 "\n",
     i,leaves[size_t(i-1)].lo,leaves[size_t(i-1)].width,leaves[size_t(i)].lo,leaves[size_t(i)].width,nl);
    rawview::refuse(order_msg);
   }
   if(coverage_msg){U dsum=0,rsum=0;for(const auto& b:leaves){dsum+=b.load.d;rsum+=b.load.rows;}need(dsum==r.v.stats.owned && rsum==r.row_total,coverage_msg);}
   r.bands.swap(leaves);r.slices.swap(leaf_layouts);
   return nl;
  }
  void shrink(){r.bands.shrink_to_fit();r.slices.shrink_to_fit();}
 };
#ifdef PFP_PAGED_ROUTE_DIRECTORY
 // Paged pipeline backend: bands/layouts live in the construction page store;
 // the current/next wave lists, frontier links and leaf order are bounded.
 struct PagedWaveBackend {
  BasicRoute& r; paged::PagedConstructionRoute& store; int team; U teamu;
  std::vector<U> wave_cur,wave_next,free_slots,front_next,front_prev,front_gen;
  U head=paged::CONS_REF_NONE,tail=paged::CONS_REF_NONE,wave_peak=0;
  U rep_parent_slot=0,rep_prev=paged::CONS_REF_NONE,rep_next=paged::CONS_REF_NONE,rep_last=paged::CONS_REF_NONE,rep_first=paged::CONS_REF_NONE;
  U events_total=0;
  PagedWaveBackend(BasicRoute& route,paged::PagedConstructionRoute& st,int t):r(route),store(st),team(t),teamu(U(t)){
   const U cap=store.frontier_capacity();
   wave_cur.reserve(size_t(cap));wave_next.reserve(size_t(cap));
   free_slots.resize(size_t(cap));for(U i=0;i<cap;++i)free_slots[size_t(i)]=cap-1-i;
   front_next.assign(size_t(cap),paged::CONS_REF_NONE);
   front_prev.assign(size_t(cap),paged::CONS_REF_NONE);
   front_gen.assign(size_t(cap),0);
  }
  static bool is_front(U ref){return paged::cons_is_front_ref(ref);}
  U ref_slot(U ref) const {return ref & ~paged::CONS_FRONT_BIT;}
  U ref_next(U ref) const {if(ref==paged::CONS_REF_NONE)return ref;if(is_front(ref))return front_next[size_t(ref_slot(ref))];return store.leaf_next(ref);}
  void set_ref_next(U ref,U next){if(ref==paged::CONS_REF_NONE)return;if(is_front(ref))front_next[size_t(ref_slot(ref))]=next;else store.leaf_set_next(ref,next);}
  U ref_prev(U ref) const {if(ref==paged::CONS_REF_NONE)return ref;if(is_front(ref))return front_prev[size_t(ref_slot(ref))];return paged::CONS_REF_NONE;}
  void set_ref_prev(U ref,U prev){if(ref==paged::CONS_REF_NONE)return;if(is_front(ref))front_prev[size_t(ref_slot(ref))]=prev;}
  U alloc_slot(){
   if(free_slots.empty()){
    const U cap=store.frontier_capacity();
    char b[192];std::snprintf(b,sizeof b,"required=%" PRIu64 " budget=%" PRIu64 " live=%" PRIu64,cap+1,cap,cap);
    paged::refuse_construction("frontier_credit",b);
   }
   const U slot=free_slots.back();free_slots.pop_back();
   const U live=store.frontier_capacity()-U(free_slots.size());
   wave_peak=std::max(wave_peak,live);store.note_frontier_peak(live);
   front_next[size_t(slot)]=paged::CONS_REF_NONE;front_prev[size_t(slot)]=paged::CONS_REF_NONE;front_gen[size_t(slot)]=0;
   return slot;
  }
  void free_slot(U slot){front_next[size_t(slot)]=paged::CONS_REF_NONE;front_prev[size_t(slot)]=paged::CONS_REF_NONE;free_slots.push_back(slot);}
  void append_tail(U ref){if(head==paged::CONS_REF_NONE)head=ref;else set_ref_next(tail,ref);tail=ref;}
  U root_count() const {return store.input_bands();}
  void root_group(U i,Band& b,Layout* layouts) const {store.input_group(i,b,layouts);}
  void init_leaf(const Band& b,const Layout* src){U id=store.append_leaf_group(b,src);append_tail(id);}
  void init_heavy(const Band& b,const Layout* src,U gen){U slot=alloc_slot();store.frontier_slot_write(slot,b,src);front_gen[size_t(slot)]=gen;
   set_ref_prev(paged::cons_front_ref(slot),tail);append_tail(paged::cons_front_ref(slot));wave_cur.push_back(slot);}
  U wave_size() const {return U(wave_cur.size());}
  void load_window(U w0,U win,std::vector<Band>& wb,std::vector<Layout>& wl,std::vector<U>& wg) const {
   wb.resize(size_t(win));wl.resize(size_t(win)*size_t(team));wg.resize(size_t(win));
   for(U li=0;li<win;++li){const U slot=wave_cur[size_t(w0+li)];store.frontier_slot_read(slot,wb[size_t(li)],wl.data()+size_t(li)*size_t(team));wg[size_t(li)]=front_gen[size_t(slot)];}
  }
  void add_child(U ref){
   if(rep_first==paged::CONS_REF_NONE){rep_first=ref;if(rep_prev==paged::CONS_REF_NONE)head=ref;else set_ref_next(rep_prev,ref);}
   else set_ref_next(rep_last,ref);
   set_ref_prev(ref,rep_last==paged::CONS_REF_NONE?rep_prev:rep_last);
   set_ref_next(ref,paged::CONS_REF_NONE);
   rep_last=ref;
  }
  void begin_replace(U wi){rep_parent_slot=wave_cur[size_t(wi)];const U pref=paged::cons_front_ref(rep_parent_slot);
   rep_prev=ref_prev(pref);rep_next=ref_next(pref);rep_first=rep_last=paged::CONS_REF_NONE;}
  void collect_leaf(const Band& b,const Layout* src){U id=store.append_leaf_group(b,src);add_child(id);}
  void collect_heavy(const Band& b,const Layout* src,U gen){U slot=alloc_slot();store.frontier_slot_write(slot,b,src);front_gen[size_t(slot)]=gen;wave_next.push_back(slot);add_child(paged::cons_front_ref(slot));}
  void end_replace(){
   if(rep_last==paged::CONS_REF_NONE)paged::refuse_construction("geometry","empty child replacement");
   set_ref_next(rep_last,rep_next);
   if(rep_next!=paged::CONS_REF_NONE)set_ref_prev(rep_next,rep_last);else tail=rep_last;
   free_slot(rep_parent_slot);
  }
  void swap_wave(){wave_cur.swap(wave_next);wave_next.clear();}
  template<class PL,class SP> void measure(const std::vector<PL>&,const std::vector<SP>&,U map_bytes,U arrays,bool credit_set,U configured_credit,U,U& fixed_out,U& credit_out,U& band_bytes_out,U& layout_bytes_out) const {
   const U bounded=paged::cons_add(store.window_credit_bytes(),store.work_credit_bytes(),"wave_floor");
   Big fixed=Big(r.route_base(r.pages.count))+Big(bounded)+Big(map_bytes);
   need(fixed<=Big(UINT64_MAX),"paged wave route refine: fixed floor overflow");
   fixed_out=U(fixed);
   U cap=fixed_out<arrays?arrays-fixed_out:0;
   if(credit_set)cap=std::min(cap,configured_credit);
   credit_out=cap;band_bytes_out=0;layout_bytes_out=0;
  }
  void record_floor(U bb,U lb,U hist_bytes,U map_bytes,U arrays){r.record_rows_floor(bb,lb,hist_bytes,map_bytes,arrays,store.window_credit_bytes(),store.work_credit_bytes());}
  void event_push(const ParallelEvent& e){r.emit_parallel_event(e);++events_total;}
  U event_count() const {return events_total;}
  void emit_events(){}
  U finish(const char* order_msg,const char* coverage_msg){
   store.set_order_head(head);
   U cur=head,n=0,dsum=0,rsum=0;bool have_prev=false;Band prev;
   while(cur!=paged::CONS_REF_NONE){
    if(is_front(cur))paged::refuse_construction("geometry","frontier node remained in final leaf order");
    const Band b=store.output_band(cur);
    if(have_prev && r.band_order_cmp(prev,b)>=0){
     std::fprintf(stderr,"PFP_ROUTE_ORDER_BAD i=%" PRIu64 " prev_lo=%" PRIu64 " prev_w=%u lo=%" PRIu64 " w=%u leaves=%" PRIu64 "\n",
      n,prev.lo,prev.width,b.lo,b.width,store.output_bands());
     rawview::refuse(order_msg);
    }
    dsum+=b.load.d;rsum+=b.load.rows;prev=b;have_prev=true;++n;
    if(n>store.output_bands())paged::refuse_construction("corrupt","leaf order cycle or duplicate");
    cur=store.leaf_next(cur);
   }
   if(n!=store.output_bands()){
    char b[160];std::snprintf(b,sizeof b,"listed=%" PRIu64 " bands=%" PRIu64,n,store.output_bands());
    paged::refuse_construction("geometry",b);
   }
   if(coverage_msg)need(dsum==r.v.stats.owned && rsum==r.row_total,coverage_msg);
   store.finalize_output();
   return n;
  }
  void shrink(){}
 };
#endif
 // Exact bounded first-divergence lookahead for heavy single-prefix parents.
 // Every emitted band is a lexically exact prefix/range of the same finite-key
 // order as the one-digit tree; side bins that exceed target fall back to a
 // same-width one-digit repartition and complete-key ties keep the established
 // successor-rank path. State is bounded by team*one lane histogram and the
 // fixed lexical window.
 template<class WS>
 void refine_lookahead_impl(int& writer,U target,bool by_slots,U arrays,U other_files,Census& c,
                            WS& ws,const ParallelControls& pc){
  const int pool=pc.pool;
  const U configured_credit=pc.credit;const bool credit_set=pc.credit_set;
  const U configured_extent=pc.extent;const bool extent_set=pc.extent_set;
  const U L=pc.lookL,G=pc.lookG,bincap=pc.lookBins;
  auto weight=[&](Load z){return by_slots?z.d:z.rows;};
  PostingSpace space;c.peak_wire=std::max(c.peak_wire,wire);
  {
   std::vector<Layout> rsrc(static_cast<size_t>(team));
   for(U i=0;i<ws.root_count();++i){
    Band b;ws.root_group(i,b,rsrc.data());
    if(weight(b.load)<=target)ws.init_leaf(b,rsrc.data());
    else{ws.init_heavy(b,rsrc.data(),0);++c.refine_steps;++c.refine_parents;}
   }
  }
  const U hist_unit=U(team)*DIGITS*sizeof(Load),look_unit=U(team)*sizeof(LookLaneState);
  const U stop_unit=U(team)*STOP_HIST_K*DIGITS*sizeof(Load);
  const U look_stop_unit=narrow(Big(look_unit)+Big(stop_unit));
  // The routing side array is used only when its 2 B/posting arena fits the
  // credit left after look+stop, the worst-case window plan/split fixed
  // growth, and the minimum encoder rung share.  The window plan/split bound
  // is the window_children guard (sum of child-vector capacities <= bincap
  // before the last parent plus one parent's <= 2*bincap capacity) and the
  // matching split destination vectors, with a 2x capacity safety factor.
  const U encoder_floor=narrow(Big(bincap)*Big(sizeof(PostingEncoder<1>))+Big(2)*Big(sizeof(InBuf)));
  const U window_growth_floor=narrow(Big(3)*Big(bincap)*Big(sizeof(Band))+Big(6)*Big(bincap)*Big(team)*Big(sizeof(Layout)));
  const U tag_reserve=narrow(Big(encoder_floor)+Big(window_growth_floor));
  U wave_no=0,max_wave=0,peak_credit=0,jobs_total=0,splits_total=0,credit_budget_min=UINT64_MAX,credit_seen=0;
  U windows_total=0,max_window=0,extent_reserve_peak=0;
  U look_parents=0,look_passes=0,look_stops=0,look_open=0,look_gen_fb=0,look_digit_fb=0,look_extra_dec=0,look_max_children=0;
  U look_stop_hist=0,tag_peak_bytes=0,tag_parents=0,fallback_parents=0,tag_windows=0,fallback_windows=0;
  auto check_bins=[&](size_t n,const Band& p,unsigned mode){
   if(n>bincap){
    std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=lookahead_bins required=%zu budget=%" PRIu64 " mode=%u w=%u lo=%" PRIu64 " hi=%" PRIu64 " descriptors=%" PRIu64 " rows=%" PRIu64 "\n",
     n,bincap,mode,p.width,p.lo,p.hi,p.load.d,p.load.rows);
    rawview::refuse("parallel route lookahead: per-parent bin/fan-out cap exceeded");
   }
  };
  std::vector<Band> win_bands;std::vector<Layout> win_layouts;std::vector<U> win_gen;
  // Reusable bounded lookahead scratch. LookLaneState is ~14 KiB and a digit
  // histogram is ~4 KiB per task; rebuilding them per decode pass (2,790
  // chunked passes at 100 GB) allocated, page-faulted and unmapped gigabytes
  // of fresh mapping. The pools hold the deterministic pass high-water mark
  // (O(pool) tasks, bounded by make_decode_plan) and every pass resets the
  // entries it uses in parallel inside its own parallel region, so the values
  // are identical to freshly constructed local vectors.
  std::vector<LookLaneState> look_lane_pool,look_task_pool;
  std::vector<std::array<Load,DIGITS>> hist_lane_pool,hist_task_pool;
  // Approved stop-histogram unit: exactly one K=3 Load table per lane
  // (stop_unit bytes), accumulated during the main lookahead decode and
  // charged/refused against the configured credit.
  std::vector<StopLaneHist> stop_lane_pool;
  if(stop_lane_pool.size()<size_t(team))stop_lane_pool.resize(static_cast<size_t>(team));
  // Approved routing side array: two-byte tags in one bounded per-window arena,
  // with per-parent/per-lane posting offsets for the tagged parent prefix.
  std::vector<uint16_t> tag_arena;
  std::vector<U> win_tag_off,win_tag_lane_off;
  std::vector<char> win_tag_enabled;
  // One bounded source-staging arena reused across encode batches/windows so
  // page faults are paid once at the high-water mark, not once per batch.
  std::unique_ptr<U[]> src_arena;U src_arena_cap=0;
  // Bounded chunk plan for a lookahead parent decode pass. Parent postings
  // cluster in few rank lanes; splitting each lane's EF posting range into
  // deterministic balanced chunks lets the team share the work. Empty-plan
  // (no lane split) callers keep the original lane-static loop.
  struct DecodeTask {int lane=0;U k0=0,k1=0;size_t ci=0;};
  struct DecodePlan {std::vector<int> active;std::vector<std::vector<U>> marks;std::vector<std::vector<ChunkBound>> bounds;std::vector<DecodeTask> tasks;std::vector<size_t> task_start;
   bool split()const{return tasks.size()>active.size();}};
  auto make_decode_plan=[&](U wi,U w0,U total){
   DecodePlan p;p.marks.resize(static_cast<size_t>(team));p.bounds.resize(static_cast<size_t>(team));
   p.task_start.assign(static_cast<size_t>(team),0);
   const U target_tasks=U(pool)*4;
   U csize=total?std::max<U>(4096,(total+target_tasks-1)/target_tasks):0;
   for(int lane=0;lane<team;++lane){
    const Layout& src=win_layouts[size_t(wi-w0)*size_t(team)+size_t(lane)];
    if(!src.count)continue;
    p.active.push_back(lane);
    p.task_start[size_t(lane)]=p.tasks.size();
    U ch=csize?std::max<U>(1,(src.count+csize-1)/csize):1;
    auto& mk=p.marks[size_t(lane)];mk.resize(static_cast<size_t>(ch+1));
    for(U t=0;t<=ch;++t)mk[size_t(t)]=narrow((Big(t)*Big(src.count))/Big(ch));
    p.bounds[size_t(lane)].resize(static_cast<size_t>(ch));
    for(U t=0;t<ch;++t)p.tasks.push_back(DecodeTask{lane,mk[size_t(t)],mk[size_t(t+1)],size_t(t)});
   }
   return p;};
  while(ws.wave_size()){
   ++wave_no;max_wave=std::max<U>(max_wave,ws.wave_size());
   c.wave_min=std::min(c.wave_min,ws.wave_size());
   if(ws.wave_size()==1)++c.wave_singletons;
   for(U w0=0;w0<ws.wave_size();){
    const U max_load=std::min<U>(ws.wave_size()-w0,U(PARALLEL_ROUTE_WINDOW));
    ws.load_window(w0,max_load,win_bands,win_layouts,win_gen);
    const U win_bytes=narrow(Big(win_bands.capacity())*sizeof(Band)+Big(win_layouts.capacity())*sizeof(Layout)+Big(win_gen.capacity())*sizeof(U));
    // Bounded-window subdivision for the 2-byte routing side array: cut the
    // loaded window to the longest parent prefix whose tag arena fits the
    // fixed window tag budget (always at least one parent). The rule depends
    // only on the loaded parent posting counts, never on pool/credit, so
    // window geometry and scratch placement stay deterministic across arms.
    U win_load=max_load;
    {
     U acc=0,take=0;
     for(;take<max_load;++take){
      const U need=narrow(Big(2)*Big(win_bands[size_t(take)].load.d));
      if(take && Big(acc)+Big(need)>Big(ROUTE_TAG_WINDOW_BYTES))break;
      acc=narrow(Big(acc)+Big(need));
     }
     win_load=take;
    }
    std::vector<LPlan> plans(static_cast<size_t>(win_load));
    std::vector<LSplit> splits;
    U win=win_load,window_children=0;
    // Window tag arena offsets (posting counts) for this loaded prefix; each
    // processed parent decides below whether its tags fit the available credit.
    win_tag_off.assign(static_cast<size_t>(win_load),0);
    win_tag_lane_off.assign(static_cast<size_t>(win_load)*static_cast<size_t>(team+1),0);
    win_tag_enabled.assign(static_cast<size_t>(win_load),0);
    U tag_used_posts=0,win_tag_bytes=0,win_fallback_parents=0,tag_budget=0;
    {
     U fixed_w=0,cap_w=0,bb_w=0,lb_w=0;
     ws.measure(plans,splits,U(space.free.size())*64,arrays,credit_set,configured_credit,win_bytes,fixed_w,cap_w,bb_w,lb_w);
     credit_budget_min=std::min(credit_budget_min,cap_w);credit_seen=cap_w;
     if(cap_w<look_unit){
      std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=lookahead_credit required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " team=%d look=%" PRIu64 "\n",look_unit,cap_w,fixed_w,arrays,team,L);
      rawview::refuse("parallel route lookahead: lookahead credit budget too small");
     }
     if(cap_w<look_stop_unit){
      std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=stop_hist_credit required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " team=%d look=%" PRIu64 " stop=%" PRIu64 "\n",stop_unit,cap_w-look_unit,fixed_w,arrays,team,look_unit,stop_unit);
      rawview::refuse("parallel route lookahead: stop divergence histogram credit budget too small");
     }
     const U tag_avail=cap_w-look_stop_unit;
     tag_budget=tag_avail>tag_reserve?tag_avail-tag_reserve:0;
     peak_credit=std::max(peak_credit,look_stop_unit);
     array_bound=std::max(array_bound,narrow(Big(fixed_w)+Big(look_stop_unit)));
    }
    // Decide the routing side array once per loaded window prefix so the arena
    // is allocated at its exact high-water mark (no per-parent reallocations).
    // Parents whose 2 B/posting tags no longer fit the remaining charged tag
    // budget take the exact pre-W114 resolve_spans+witness encode path.
    for(U li=0;li<win_load;++li){
     U lane_acc=0;
     for(int lane=0;lane<team;++lane){
      win_tag_lane_off[size_t(li)*size_t(team+1)+size_t(lane)]=lane_acc;
      lane_acc+=win_layouts[size_t(li)*size_t(team)+size_t(lane)].count;
     }
     win_tag_lane_off[size_t(li)*size_t(team+1)+size_t(team)]=lane_acc;
     need(lane_acc==win_bands[size_t(li)].load.d,"lookahead window lane posting coverage");
     const U parent_tag_bytes=narrow(Big(2)*Big(lane_acc));
     if(Big(win_tag_bytes)+Big(parent_tag_bytes)<=Big(tag_budget)){
      win_tag_enabled[size_t(li)]=1;
      win_tag_off[size_t(li)]=tag_used_posts;
      tag_used_posts=narrow(Big(tag_used_posts)+Big(lane_acc));
      win_tag_bytes=narrow(Big(win_tag_bytes)+Big(parent_tag_bytes));
     }else{
      win_tag_enabled[size_t(li)]=0;win_tag_off[size_t(li)]=0;
     }
    }
    if(tag_arena.size()<static_cast<size_t>(tag_used_posts))tag_arena.resize(static_cast<size_t>(tag_used_posts));
    const U child_budget=bincap;
    auto classify_digit=[&](U wi,U digit_pos,const Band& parent,U& minpos_out,std::array<Load,DIGITS>& h){
     auto& hist=hist_lane_pool;
     if(hist.size()<size_t(team))hist.resize(size_t(team));
     const bool tag_ok=win_tag_enabled[size_t(wi-w0)]!=0;
     uint16_t* ptags=tag_ok?tag_arena.data()+win_tag_off[size_t(wi-w0)]:nullptr;
     const U* loff=&win_tag_lane_off[size_t(wi-w0)*size_t(team+1)];
     std::vector<U> lbytes(static_cast<size_t>(team),0),lmin(static_cast<size_t>(team),UINT64_MAX);
     const int threads=int(std::min<U>(U(pool),U(team)));
     const double t=omp_get_wtime();
     const double cpuc=process_cpu_seconds();
     DecodePlan plan=make_decode_plan(wi,w0,parent.load.d);
     if(plan.split()){
      ++c.decode_chunk_passes;c.decode_chunk_tasks+=plan.tasks.size();
      auto& th=hist_task_pool;
      if(th.size()<plan.tasks.size())th.resize(plan.tasks.size());
      std::vector<U> tbytes(plan.tasks.size(),0),tmn(plan.tasks.size(),UINT64_MAX);
#pragma omp parallel num_threads(threads)
      {
#pragma omp for schedule(dynamic,1)
       for(int lane=0;lane<team;++lane){
        const Layout& src=win_layouts[size_t(wi-w0)*size_t(team)+size_t(lane)];
        auto& hl=hist[size_t(lane)];hl.fill(Load{});
        if(!src.count)continue;
        for(size_t t=plan.task_start[size_t(lane)];t<plan.task_start[size_t(lane)]+plan.bounds[size_t(lane)].size();++t)th[t].fill(Load{});
        layout_chunk_bounds(writer,src,plan.marks[size_t(lane)].data(),plan.bounds[size_t(lane)].size(),plan.bounds[size_t(lane)].data(),stop);
       }
#pragma omp for schedule(dynamic,1)
       for(size_t ti=0;ti<plan.tasks.size();++ti){
        const DecodeTask& tk=plan.tasks[ti];
        const Layout& src=win_layouts[size_t(wi-w0)*size_t(team)+size_t(tk.lane)];
        auto& st=stripe[tk.lane];auto& hh=th[ti];U bytes=0,mn=UINT64_MAX;
        std::array<rawview::WordSpan,REFINE_SPAN_BATCH> spb;
        std::array<U,REFINE_SPAN_BATCH> rb,ob,fb,posb,xlenb;
        std::array<unsigned,REFINE_SPAN_BATCH> db;
        SpanMemo memo;U tidx=tk.k0;
        decode_chunk_batch<REFINE_SPAN_BATCH>(writer,src,plan.bounds[size_t(tk.lane)][tk.ci],tk.k0,tk.k1,st.pages*PAGE,stop,[&](const U* rels,U n){
         resolve_spans(st.base,rels,n,rb.data(),ob.data(),spb.data(),fb.data(),memo);
         for(U i=0;i<n;++i){posb[i]=spb[i].p+ob[i];xlenb[i]=spb[i].len-ob[i];db[i]=digit_suffix(text,posb[i],xlenb[i],digit_pos);}
         for(U i=0;i<n;++i){const U pos=posb[i];if(pos<mn)mn=pos;
          const unsigned d=db[i];auto& z=hh[d];++z.d;z.rows+=fb[i];if(d)++bytes;
          if(tag_ok)ptags[loff[tk.lane]+tidx+i]=uint16_t(d);}
         tidx+=n;
        });
        tbytes[ti]=bytes;tmn[ti]=mn;
       }
      }
      for(size_t ti=0;ti<plan.tasks.size();++ti){
       const int lane=plan.tasks[ti].lane;auto& dst=hist[size_t(lane)];const auto& z=th[ti];
       for(unsigned d=0;d<DIGITS;++d)if(z[d].d){dst[d].d+=z[d].d;dst[d].rows+=z[d].rows;}
       lbytes[size_t(lane)]+=tbytes[ti];lmin[size_t(lane)]=std::min(lmin[size_t(lane)],tmn[ti]);
      }
     }else{
#pragma omp parallel for num_threads(threads) schedule(static)
      for(int lane=0;lane<team;++lane){
       const Layout& src=win_layouts[size_t(wi-w0)*size_t(team)+size_t(lane)];auto& st=stripe[lane];
       auto& hh=hist[static_cast<size_t>(lane)];hh.fill(Load{});U bytes=0,mn=UINT64_MAX;
       std::array<rawview::WordSpan,REFINE_SPAN_BATCH> spb;
       std::array<U,REFINE_SPAN_BATCH> rb,ob,fb,posb,xlenb;
       std::array<unsigned,REFINE_SPAN_BATCH> db;
       SpanMemo memo;U tidx=0;
       decode_span_batch(writer,src,st.pages*PAGE,[&](const U* rels,U n){
        resolve_spans(st.base,rels,n,rb.data(),ob.data(),spb.data(),fb.data(),memo);
        for(U i=0;i<n;++i){posb[i]=spb[i].p+ob[i];xlenb[i]=spb[i].len-ob[i];db[i]=digit_suffix(text,posb[i],xlenb[i],digit_pos);}
        for(U i=0;i<n;++i){const U pos=posb[i];if(pos<mn)mn=pos;
         const unsigned d=db[i];auto& z=hh[d];++z.d;z.rows+=fb[i];if(d)++bytes;
         if(tag_ok)ptags[loff[lane]+tidx+i]=uint16_t(d);}
        tidx+=n;
       });
       lbytes[static_cast<size_t>(lane)]=bytes;lmin[static_cast<size_t>(lane)]=mn;
      }
     }
     c.seconds+=omp_get_wtime()-t;
     c.decode_cpu+=process_cpu_seconds()-cpuc;
     h.fill({});minpos_out=UINT64_MAX;U bytes_sum=0;
     for(int lane=0;lane<team;++lane){
      for(unsigned d=0;d<DIGITS;++d){const auto& z=hist[static_cast<size_t>(lane)][d];if(!z.d)continue;h[d].d+=z.d;h[d].rows+=z.rows;}
      bytes_sum+=lbytes[static_cast<size_t>(lane)];minpos_out=std::min(minpos_out,lmin[static_cast<size_t>(lane)]);
      const Layout& src=win_layouts[size_t(wi-w0)*size_t(team)+size_t(lane)];
      c.posting_read+=8*(src.fmt.low+src.used_high);
     }
     c.bytes+=bytes_sum;c.visits+=parent.load.d;
    };
    auto build_digit_plan=[&](U li,const Band& parent,const std::array<Load,DIGITS>& h,U wit,U next_gen,bool emit_event,const std::vector<std::array<Load,DIGITS>>* perlan){
     const unsigned previous=parent.width,width=previous+1,local=local_width(width);
     const U base=local==1?0:parent.lo,prefix_at=local==1?wit:parent.prefix_at;
     std::vector<Band> children;std::array<unsigned,DIGITS> child{};Load total;U max_child=0;
     --c.buckets;
     for(unsigned d=0;d<DIGITS;++d){
      const Load z=h[d];if(!z.d)continue;
      add_prefix(children,base+U(d)*unit(local),width,z,target,by_slots,prefix_at);
      child[d]=unsigned(children.size()-1);total.d+=z.d;total.rows+=z.rows;++c.buckets;
      max_child=std::max(max_child,weight(z));if(weight(z)<=target)c.max_bucket=std::max(c.max_bucket,weight(z));
     }
     need(total.d==parent.load.d && total.rows==parent.load.rows,"lookahead digit child coverage");
     c.width=std::max(c.width,width);
     if(local==1){
      ParallelEvent e{};e.lo=parent.lo;e.hi=parent.hi;e.w=previous;e.word=word_number(previous);e.next_word=word_number(width);e.bucket=weight(parent.load);e.target=target;e.max_child=max_child;e.children=children.size();
      if(emit_event)ws.event_push(e);
     }
     c.refine_steps+=children.size();
     plans[li].next_gen=next_gen;
     if(children.size()==1){
      ++c.refine_unary;plans[li].kind=LPlan::Unary;plans[li].children=std::move(children);
     }else{
      ++c.refine_splits;++splits_total;c.refine_write_offsets+=parent.load.d;
      plans[li].kind=LPlan::Split;plans[li].children=std::move(children);
      LSplit sp;sp.node=w0+li;sp.nchild=plans[li].children.size();sp.mode=0;sp.digit_pos=previous;sp.base_width=previous;sp.child=child;
      sp.dest.resize(size_t(sp.nchild)*size_t(team));
      if(perlan)for(int lane=0;lane<team;++lane)for(unsigned d=0;d<DIGITS;++d){
       const Load z=(*perlan)[static_cast<size_t>(lane)][d];if(!z.d)continue;
       auto& dest=sp.dest[size_t(child[d])*size_t(team)+size_t(lane)];dest.count+=z.d;dest.rows+=z.rows;
      }
      plans[li].split=splits.size();splits.push_back(std::move(sp));
     }
     for(const auto& ch:plans[li].children)if(weight(ch.load)>target)++c.refine_parents;
    };
    for(U li=0;li<win_load;++li){
     if(li && window_children>child_budget){win=li;break;}
     struct WindowChildren{U& total;const std::vector<Band>& ch;
      ~WindowChildren(){total+=ch.capacity();}};
     WindowChildren window_children_guard{window_children,plans[size_t(li)].children};
     const U wi=w0+li;const U node_gen=win_gen[size_t(li)];const Band parent=win_bands[size_t(li)];const unsigned previous=parent.width;
     const bool parent_tag_enabled=win_tag_enabled[size_t(li)]!=0;
     if(parent_tag_enabled)++tag_parents;
     else{
      ++win_fallback_parents;++fallback_parents;
      std::fprintf(stderr,"PFP_ROUTE_TAG_FALLBACK parent=%" PRIu64 " postings=%" PRIu64 " tag_bytes=%" PRIu64 " used=%" PRIu64 " budget=%" PRIu64 " window=%" PRIu64 " action=exact\n",
       wi,parent.load.d,narrow(Big(2)*Big(parent.load.d)),win_tag_bytes,tag_budget,win);
     }
     U fixed=0,cap=0,bb=0,lb=0;ws.measure(plans,splits,U(space.free.size())*64,arrays,credit_set,configured_credit,win_bytes,fixed,cap,bb,lb);
     credit_budget_min=std::min(credit_budget_min,cap);credit_seen=cap;
     const bool is_range=parent.hi-parent.lo>unit(local_width(previous));
     if(!is_range)need(parent.hi-parent.lo==unit(local_width(previous)),"over-target range is not one radix prefix");
     if(!is_range && (parent.depth<previous || previous==UINT_MAX)){
      bool equal=parent.depth<previous;
      if(!equal)for(int lane=0;lane<team && equal;++lane){
       const Layout& src=win_layouts[size_t(li)*size_t(team)+size_t(lane)];auto& s=stripe[lane];
       decode(writer,src,s.pages*PAGE,stop,[&](U rel){auto [r,off]=pages.locate(s.base*PAGE+rel);if(v.word(r).len-off>previous)equal=false;});
      }
      ParallelEvent e{};e.note=true;e.lo=parent.lo;e.hi=parent.hi;e.w=previous;e.word=word_number(previous);e.bucket=weight(parent.load);e.target=target;e.equal=equal;
      ws.event_push(e);
      ++c.refine_keep;c.max_bucket=std::max(c.max_bucket,weight(parent.load));
      plans[li].kind=LPlan::Keep;plans[li].band=parent;
      continue;
     }
     if(is_range){
      if(cap<hist_unit){
       std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=classify_credit required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " team=%d\n",hist_unit,cap,fixed,arrays,team);
       rawview::refuse("parallel route lookahead: classify credit budget too small");
      }
      U minpos=UINT64_MAX;std::array<Load,DIGITS> h{};
      classify_digit(wi,previous-1,parent,minpos,h);
      const unsigned width=previous,local=local_width(width);const U unitv=unit(local);
      const U base=parent.lo & ~(U(511)*unitv);
      std::vector<Band> children;std::array<unsigned,DIGITS> child{};Load total;U max_child=0;
      --c.buckets;
      for(unsigned d=0;d<DIGITS;++d){
       const Load z=h[d];if(!z.d)continue;
       add_prefix(children,base+U(d)*unitv,width,z,target,by_slots,parent.prefix_at);
       child[d]=unsigned(children.size()-1);total.d+=z.d;total.rows+=z.rows;++c.buckets;
       max_child=std::max(max_child,weight(z));if(weight(z)<=target)c.max_bucket=std::max(c.max_bucket,weight(z));
      }
      need(total.d==parent.load.d && total.rows==parent.load.rows,"lookahead range repartition coverage");
      check_bins(children.size(),parent,0);
      c.width=std::max<U>(c.width,width);plans[li].next_gen=node_gen;
      c.refine_steps+=children.size();
      if(children.size()==1){++c.refine_unary;plans[li].kind=LPlan::Unary;plans[li].children=std::move(children);}
      else{
       ++c.refine_splits;++splits_total;c.refine_write_offsets+=parent.load.d;
       plans[li].kind=LPlan::Split;plans[li].children=std::move(children);
       LSplit sp;sp.node=wi;sp.nchild=plans[li].children.size();sp.mode=0;sp.digit_pos=previous-1;sp.base_width=previous;sp.child=child;sp.tag_kind=parent_tag_enabled?0u:2u;
       sp.dest.resize(size_t(sp.nchild)*size_t(team));
       for(int lane=0;lane<team;++lane)for(unsigned d=0;d<DIGITS;++d){
        const Load z=hist_lane_pool[static_cast<size_t>(lane)][d];if(!z.d)continue;
        auto& dest=sp.dest[size_t(child[d])*size_t(team)+size_t(lane)];dest.count+=z.d;dest.rows+=z.rows;
       }
       plans[li].split=splits.size();splits.push_back(std::move(sp));
      }
      for(const auto& ch:plans[li].children)if(weight(ch.load)>target)++c.refine_parents;
      continue;
     }
     if(node_gen>=G){
      ++look_gen_fb;
      if(cap<hist_unit){
       std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=classify_credit required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " team=%d\n",hist_unit,cap,fixed,arrays,team);
       rawview::refuse("parallel route lookahead: classify credit budget too small");
      }
      U minpos=UINT64_MAX;std::array<Load,DIGITS> h{};
      classify_digit(wi,previous,parent,minpos,h);
      build_digit_plan(li,parent,h,minpos,node_gen,true,&hist_lane_pool);
      if(plans[li].kind==LPlan::Split)splits[plans[li].split].tag_kind=parent_tag_enabled?0u:2u;
      continue;
     }
     ++look_parents;
     if(cap<look_unit){
      std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=lookahead_credit required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " team=%d look=%" PRIu64 "\n",look_unit,cap,fixed,arrays,team,L);
      rawview::refuse("parallel route lookahead: lookahead credit budget too small");
     }
     if(cap<look_stop_unit){
      std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=stop_hist_credit required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " team=%d look=%" PRIu64 " stop=%" PRIu64 "\n",stop_unit,cap-look_unit,fixed,arrays,team,look_unit,stop_unit);
      rawview::refuse("parallel route lookahead: stop divergence histogram credit budget too small");
     }
     peak_credit=std::max(peak_credit,look_stop_unit);
     array_bound=std::max(array_bound,narrow(Big(fixed)+Big(look_stop_unit)));
     // Deterministic witness sample: one descriptor per non-empty stripe, mode
     // of the first bounded signature (ties by lane order).
     const double twitness=omp_get_wtime(),twitness_cpu=process_cpu_seconds();
     std::vector<U> samppos,samplen,samphash;
     const U siglen=std::min<U>(L,64);
     for(int lane=0;lane<team;++lane){
      const Layout& src=win_layouts[size_t(li)*size_t(team)+size_t(lane)];if(!src.count)continue;
      U rel=first_posting_rel(writer,src,stop);
      auto [rank,off]=pages.locate(stripe[lane].base*PAGE+rel);auto w=v.span(rank);
      U pos=w.p+off,len=w.len-off,hash=1469598103934665603ULL;
      for(U k=0;k<siglen;++k){hash^=U(digit_suffix(text,pos,len,previous+k))+1;hash*=1099511628211ULL;}
      samppos.push_back(pos);samplen.push_back(len);samphash.push_back(hash);
     }
     need(!samppos.empty(),"lookahead witness sample");
     size_t best=0,bestcount=0;
     for(size_t i=0;i<samppos.size();++i){size_t cnt=0;for(size_t j=0;j<samppos.size();++j)if(samphash[j]==samphash[i])++cnt;if(cnt>bestcount){bestcount=cnt;best=i;}}
     const U wpos=samppos[best],wlen=samplen[best];
     c.witness_s+=omp_get_wtime()-twitness;
     c.witness_cpu+=process_cpu_seconds()-twitness_cpu;
     need(wlen>=previous,"lookahead witness shorter than prefix");
     U leff=std::min<U>(L,wlen-previous+1);
     if(leff<1)leff=1;
     if(U(previous)+leff>U(UINT_MAX))leff=U(UINT_MAX)-U(previous);
     if(!leff){
      if(cap<hist_unit){
       std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=classify_credit required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " team=%d\n",hist_unit,cap,fixed,arrays,team);
       rawview::refuse("parallel route lookahead: classify credit budget too small");
      }
      U minpos=UINT64_MAX;std::array<Load,DIGITS> h{};classify_digit(wi,previous,parent,minpos,h);
      build_digit_plan(li,parent,h,minpos,node_gen,true,&hist_lane_pool);
      if(plans[li].kind==LPlan::Split)splits[plans[li].split].tag_kind=parent_tag_enabled?0u:2u;continue;
     }
     std::vector<uint16_t> wdigits(static_cast<size_t>(leff));
     for(U k=0;k<leff;++k)wdigits[size_t(k)]=uint16_t(digit_suffix(text,wpos,wlen,previous+k));
     const uint8_t* wb=text+wpos+previous;const U wb_len=wlen-previous;
     const bool tag_ok=parent_tag_enabled && leff<=ROUTE_TAG_MAX_LEFF;
     uint16_t* const ptags=tag_ok?tag_arena.data()+win_tag_off[size_t(li)]:nullptr;
     const U* const loff=&win_tag_lane_off[size_t(li)*size_t(team+1)];
     auto& ls=look_lane_pool;
     if(ls.size()<size_t(team))ls.resize(size_t(team));
     DecodePlan main_plan;bool main_chunked=false;
     {
      const int threads=int(std::min<U>(U(pool),U(team)));
      const double tcls=omp_get_wtime();
      const double cpuc=process_cpu_seconds();
      main_plan=make_decode_plan(wi,w0,parent.load.d);
      main_chunked=main_plan.split();
      if(main_chunked){
       ++c.decode_chunk_passes;c.decode_chunk_tasks+=main_plan.tasks.size();
       auto& tls=look_task_pool;
       if(tls.size()<main_plan.tasks.size())tls.resize(main_plan.tasks.size());
#pragma omp parallel num_threads(threads)
       {
#pragma omp for schedule(dynamic,1)
        for(int lane=0;lane<team;++lane){
         const Layout& src=win_layouts[size_t(wi-w0)*size_t(team)+size_t(lane)];
         ls[size_t(lane)].reset(leff);
         stop_lane_pool[size_t(lane)].clear();
         if(!src.count)continue;
         for(size_t t=main_plan.task_start[size_t(lane)];t<main_plan.task_start[size_t(lane)]+main_plan.bounds[size_t(lane)].size();++t)tls[t].reset(leff);
         layout_chunk_bounds(writer,src,main_plan.marks[size_t(lane)].data(),main_plan.bounds[size_t(lane)].size(),main_plan.bounds[size_t(lane)].data(),stop);
        }
#pragma omp for schedule(dynamic,1)
        for(size_t ti=0;ti<main_plan.tasks.size();++ti){
         const DecodeTask& tk=main_plan.tasks[ti];
         const Layout& src=win_layouts[size_t(wi-w0)*size_t(team)+size_t(tk.lane)];
         auto& st=stripe[tk.lane];auto& h=tls[ti];
         std::array<rawview::WordSpan,REFINE_SPAN_BATCH> spb;
         std::array<U,REFINE_SPAN_BATCH> rb,ob,fb,posb,xlenb;
         std::array<unsigned,REFINE_SPAN_BATCH> d1b;
         std::array<U,REFINE_SPAN_BATCH> divk;
         std::array<unsigned,REFINE_SPAN_BATCH> divxb_u;
         SpanMemo memo;U tidx=tk.k0;
         const bool stop_atomic=main_plan.bounds[size_t(tk.lane)].size()>1;
         decode_chunk_batch<REFINE_SPAN_BATCH>(writer,src,main_plan.bounds[size_t(tk.lane)][tk.ci],tk.k0,tk.k1,st.pages*PAGE,stop,[&](const U* rels,U n){
          resolve_spans(st.base,rels,n,rb.data(),ob.data(),spb.data(),fb.data(),memo);
          for(U i=0;i<n;++i){posb[i]=spb[i].p+ob[i];xlenb[i]=spb[i].len-ob[i];}
          for(U i=0;i<n;++i){
           const U pos=posb[i],xlen=xlenb[i];
           const U avail=xlen>previous?xlen-previous:0;
           const uint8_t* tp=text+pos+previous;
           U dk=0,added=0;unsigned dxo=0,first=0;
           lookahead_main_digits(tp,avail,leff,wb,wb_len,dk,dxo,first,added);
           d1b[i]=first;h.bytes+=added;divk[i]=dk;divxb_u[i]=dxo;
          }
          for(U i=0;i<n;++i){
           const U pos=posb[i],freq=fb[i];
           if(pos<h.minpos)h.minpos=pos;
           const unsigned d1=d1b[i];auto& z1=h.hist1[d1];++z1.d;z1.rows+=freq;
           const U k=divk[i];
           if(tag_ok)ptags[loff[tk.lane]+tidx+i]=uint16_t(k*257+divxb_u[i]);
           if(k>=1 && k<leff && k<=STOP_HIST_K){
            auto& zs=stop_lane_pool[size_t(tk.lane)].div[size_t(k-1)][divxb_u[i]];
            if(stop_atomic){__atomic_fetch_add(&zs.d,U(1),__ATOMIC_RELAXED);__atomic_fetch_add(&zs.rows,freq,__ATOMIC_RELAXED);}
            else{++zs.d;zs.rows+=freq;}
           }
           if(k==leff){auto& zm=h.match;++zm.d;zm.rows+=freq;}
           else{
            const unsigned dx=divxb_u[i],dw=wdigits[size_t(k)];
            if(dx<dw){auto& z=h.lower[size_t(k)];++z.d;z.rows+=freq;if(dx<h.lmin[size_t(k)])h.lmin[size_t(k)]=uint16_t(dx);if(dx>h.lmax[size_t(k)])h.lmax[size_t(k)]=uint16_t(dx);}
            else{auto& z=h.higher[size_t(k)];++z.d;z.rows+=freq;if(dx<h.hmin[size_t(k)])h.hmin[size_t(k)]=uint16_t(dx);if(dx>h.hmax[size_t(k)])h.hmax[size_t(k)]=uint16_t(dx);}
           }
          }
          tidx+=n;
         });
        }
       }
       for(size_t ti=0;ti<main_plan.tasks.size();++ti){
        const auto& h=tls[ti];auto& d=ls[size_t(main_plan.tasks[ti].lane)];
        for(unsigned k=0;k<DIGITS;++k)if(h.hist1[k].d){d.hist1[k].d+=h.hist1[k].d;d.hist1[k].rows+=h.hist1[k].rows;}
        for(U k=0;k<leff;++k){
         const auto& zl=h.lower[size_t(k)];if(zl.d){d.lower[size_t(k)].d+=zl.d;d.lower[size_t(k)].rows+=zl.rows;d.lmin[size_t(k)]=std::min(d.lmin[size_t(k)],h.lmin[size_t(k)]);d.lmax[size_t(k)]=std::max(d.lmax[size_t(k)],h.lmax[size_t(k)]);}
         const auto& zh=h.higher[size_t(k)];if(zh.d){d.higher[size_t(k)].d+=zh.d;d.higher[size_t(k)].rows+=zh.rows;d.hmin[size_t(k)]=std::min(d.hmin[size_t(k)],h.hmin[size_t(k)]);d.hmax[size_t(k)]=std::max(d.hmax[size_t(k)],h.hmax[size_t(k)]);}
        }
        if(h.match.d){d.match.d+=h.match.d;d.match.rows+=h.match.rows;}
        d.minpos=std::min(d.minpos,h.minpos);d.bytes+=h.bytes;
       }
      }else{
#pragma omp parallel for num_threads(threads) schedule(static)
       for(int lane=0;lane<team;++lane){
        const Layout& src=win_layouts[size_t(wi-w0)*size_t(team)+size_t(lane)];auto& st=stripe[lane];auto& h=ls[size_t(lane)];
        h.reset(leff);
        stop_lane_pool[size_t(lane)].clear();
        std::array<rawview::WordSpan,REFINE_SPAN_BATCH> spb;
        std::array<U,REFINE_SPAN_BATCH> rb,ob,fb,posb,xlenb;
        std::array<unsigned,REFINE_SPAN_BATCH> d1b;
        std::array<U,REFINE_SPAN_BATCH> divk;
        std::array<unsigned,REFINE_SPAN_BATCH> divxb_u;
        SpanMemo memo;U tidx=0;
        decode_span_batch(writer,src,st.pages*PAGE,[&](const U* rels,U n){
         resolve_spans(st.base,rels,n,rb.data(),ob.data(),spb.data(),fb.data(),memo);
         for(U i=0;i<n;++i){posb[i]=spb[i].p+ob[i];xlenb[i]=spb[i].len-ob[i];}
         for(U i=0;i<n;++i){
          const U pos=posb[i],xlen=xlenb[i];
          const U avail=xlen>previous?xlen-previous:0;
          const uint8_t* tp=text+pos+previous;
          U dk=0,added=0;unsigned dxo=0,first=0;
          lookahead_main_digits(tp,avail,leff,wb,wb_len,dk,dxo,first,added);
          d1b[i]=first;h.bytes+=added;divk[i]=dk;divxb_u[i]=dxo;
         }
         for(U i=0;i<n;++i){
          const U pos=posb[i],freq=fb[i];
          if(pos<h.minpos)h.minpos=pos;
          const unsigned d1=d1b[i];auto& z1=h.hist1[d1];++z1.d;z1.rows+=freq;
          const U k=divk[i];
          if(tag_ok)ptags[loff[lane]+tidx+i]=uint16_t(k*257+divxb_u[i]);
          if(k>=1 && k<leff && k<=STOP_HIST_K){
           auto& zs=stop_lane_pool[size_t(lane)].div[size_t(k-1)][divxb_u[i]];
           ++zs.d;zs.rows+=freq;
          }
          if(k==leff){auto& zm=h.match;++zm.d;zm.rows+=freq;}
          else{
           const unsigned dx=divxb_u[i],dw=wdigits[size_t(k)];
           if(dx<dw){auto& z=h.lower[size_t(k)];++z.d;z.rows+=freq;if(dx<h.lmin[size_t(k)])h.lmin[size_t(k)]=uint16_t(dx);if(dx>h.lmax[size_t(k)])h.lmax[size_t(k)]=uint16_t(dx);}
           else{auto& z=h.higher[size_t(k)];++z.d;z.rows+=freq;if(dx<h.hmin[size_t(k)])h.hmin[size_t(k)]=uint16_t(dx);if(dx>h.hmax[size_t(k)])h.hmax[size_t(k)]=uint16_t(dx);}
          }
         }
         tidx+=n;
        });
       }
      }
      c.seconds+=omp_get_wtime()-tcls;
      c.decode_cpu+=process_cpu_seconds()-cpuc;
     }
     std::array<Load,DIGITS> h1{};std::vector<Load> lower(static_cast<size_t>(leff)),higher(static_cast<size_t>(leff));
     std::vector<uint16_t> lmin(static_cast<size_t>(leff),0xFFFF),lmax(static_cast<size_t>(leff),0),hmin(static_cast<size_t>(leff),0xFFFF),hmax(static_cast<size_t>(leff),0);
     Load match;U minpos=UINT64_MAX,bytes_sum=0;
     for(int lane=0;lane<team;++lane){
      auto& h=ls[size_t(lane)];
      for(unsigned d=0;d<DIGITS;++d){const auto& z=h.hist1[d];if(!z.d)continue;h1[d].d+=z.d;h1[d].rows+=z.rows;}
      for(U k=0;k<leff;++k){
       const auto& zl=h.lower[size_t(k)];if(zl.d){lower[size_t(k)].d+=zl.d;lower[size_t(k)].rows+=zl.rows;lmin[size_t(k)]=std::min(lmin[size_t(k)],h.lmin[size_t(k)]);lmax[size_t(k)]=std::max(lmax[size_t(k)],h.lmax[size_t(k)]);}
       const auto& zh=h.higher[size_t(k)];if(zh.d){higher[size_t(k)].d+=zh.d;higher[size_t(k)].rows+=zh.rows;hmin[size_t(k)]=std::min(hmin[size_t(k)],h.hmin[size_t(k)]);hmax[size_t(k)]=std::max(hmax[size_t(k)],h.hmax[size_t(k)]);}
      }
      match.d+=h.match.d;match.rows+=h.match.rows;minpos=std::min(minpos,h.minpos);bytes_sum+=h.bytes;
      const Layout& src=win_layouts[size_t(wi-w0)*size_t(team)+size_t(lane)];
      c.posting_read+=8*(src.fmt.low+src.used_high);
     }
     c.bytes+=bytes_sum;c.visits+=parent.load.d;++look_passes;
     Load bins_total;for(U k=0;k<leff;++k){bins_total.d+=lower[size_t(k)].d+higher[size_t(k)].d;bins_total.rows+=lower[size_t(k)].rows+higher[size_t(k)].rows;}
     bins_total.d+=match.d;bins_total.rows+=match.rows;
     need(bins_total.d==parent.load.d && bins_total.rows==parent.load.rows,"lookahead first-divergence coverage");
     // Find the shallowest level where the central child stays inside target.
     U kstop=UINT64_MAX;Load suffix=match;
     for(U idx=leff;idx-->0;){
      if(weight(suffix)<=target)kstop=idx;
      suffix.d+=lower[size_t(idx)].d+higher[size_t(idx)].d;suffix.rows+=lower[size_t(idx)].rows+higher[size_t(idx)].rows;
     }
     if(kstop==0){
      ++look_digit_fb;
      Load ht;for(unsigned d=0;d<DIGITS;++d){ht.d+=h1[d].d;ht.rows+=h1[d].rows;}
      need(ht.d==parent.load.d && ht.rows==parent.load.rows,"lookahead next-digit coverage");
      std::vector<std::array<Load,DIGITS>> perlan(static_cast<size_t>(team));
      for(int lane=0;lane<team;++lane)perlan[static_cast<size_t>(lane)]=ls[static_cast<size_t>(lane)].hist1;
      build_digit_plan(li,parent,h1,minpos,node_gen,true,&perlan);
      if(plans[li].kind==LPlan::Split){
       LSplit& sp=splits[plans[li].split];
       sp.tag_kind=parent_tag_enabled && leff<=ROUTE_TAG_MAX_LEFF?1u:2u;
       sp.tag_w0digit=wdigits[0];
      }
      continue;
     }
     std::vector<Band> children;std::vector<unsigned> lower_idx(static_cast<size_t>(leff),UINT_MAX),higher_idx(static_cast<size_t>(leff),UINT_MAX);
     std::array<unsigned,DIGITS> level_child{};U match_idx=UINT_MAX;
     auto& lh=hist_lane_pool;
     if(lh.size()<size_t(team))lh.resize(size_t(team));
     auto side_band=[&](U k,bool high,const Load& z){
      const U p=U(previous)+k;const unsigned width=unsigned(p+1),local=local_width(width);
      const U base=local==1?0:prefix_word_at_digits(text,wpos,wlen,p);
      const U lo=base+U(high?hmin[size_t(k)]:lmin[size_t(k)])*unit(local);
      const U hi=base+(U(high?hmax[size_t(k)]:lmax[size_t(k)])+1)*unit(local);
      return range_band(lo,hi,width,z,wpos);
     };
     if(kstop!=UINT64_MAX){
      ++look_stops;
      const U split_pos=U(previous)+kstop;
      std::array<Load,DIGITS> level_hist{};
      if(kstop<=STOP_HIST_K){
       // Approved bounded stop histograms: reconstruct the stopped level's
       // per-lane digit histogram from the main pass's divk==kstop tables and
       // the existing side-bin totals, removing the second stop decode.
       ++look_stop_hist;
       for(int lane=0;lane<team;++lane){
        const auto& h=ls[size_t(lane)];
        const Layout& src=win_layouts[size_t(li)*size_t(team)+size_t(lane)];
        Load lt;for(unsigned d=0;d<DIGITS;++d){lt.d+=h.hist1[d].d;lt.rows+=h.hist1[d].rows;}
        need(lt.d==src.count,"stop hist lane coverage");
        Load cut;for(U k=0;k<=kstop;++k){cut.d+=h.lower[size_t(k)].d+h.higher[size_t(k)].d;cut.rows+=h.lower[size_t(k)].rows+h.higher[size_t(k)].rows;}
        need(cut.d<=lt.d && cut.rows<=lt.rows,"stop hist lane side coverage");
        Load rem;rem.d=lt.d-cut.d;rem.rows=lt.rows-cut.rows;
        auto& out=lh[size_t(lane)];
        const auto& dl=stop_lane_pool[size_t(lane)].div[size_t(kstop-1)];
        for(unsigned d=0;d<DIGITS;++d){
         Load z=dl[d];
         if(d==wdigits[size_t(kstop)]){z.d+=rem.d;z.rows+=rem.rows;}
         out[d]=z;
         level_hist[d].d+=z.d;level_hist[d].rows+=z.rows;
        }
       }
      }else{
      {
       std::vector<U> lbytes(static_cast<size_t>(team),0);
       const int threads=int(std::min<U>(U(pool),U(team)));
       const double t2=omp_get_wtime();
       const double cpuc2=process_cpu_seconds();
       if(main_chunked){
        ++c.decode_chunk_passes;c.decode_chunk_tasks+=main_plan.tasks.size();
        auto& tlh=hist_task_pool;
        if(tlh.size()<main_plan.tasks.size())tlh.resize(main_plan.tasks.size());
        std::vector<U> tbytes(main_plan.tasks.size(),0);
#pragma omp parallel for num_threads(threads) schedule(dynamic,1)
        for(size_t ti=0;ti<main_plan.tasks.size();++ti){
         const DecodeTask& tk=main_plan.tasks[ti];
         const Layout& src=win_layouts[size_t(wi-w0)*size_t(team)+size_t(tk.lane)];auto& st=stripe[tk.lane];auto& hh=tlh[ti];hh.fill(Load{});U bytes=0;
          std::array<rawview::WordSpan,REFINE_SPAN_BATCH> spb;
          std::array<U,REFINE_SPAN_BATCH> rb,ob,fb,posb,xlenb;
          std::array<unsigned,REFINE_SPAN_BATCH> dash,matchb;
          SpanMemo memo;
          decode_chunk_batch<REFINE_SPAN_BATCH>(writer,src,main_plan.bounds[size_t(tk.lane)][tk.ci],tk.k0,tk.k1,st.pages*PAGE,stop,[&](const U* rels,U n){
           resolve_spans(st.base,rels,n,rb.data(),ob.data(),spb.data(),fb.data(),memo);
           for(U i=0;i<n;++i){posb[i]=spb[i].p+ob[i];xlenb[i]=spb[i].len-ob[i];}
           for(U i=0;i<n;++i){
            const U pos=posb[i],xlen=xlenb[i];
            const U avail=xlen>previous?xlen-previous:0;
            const uint8_t* tp=text+pos+previous;
            unsigned m=0,d=0;U added=0;
            lookahead_stop_digits(tp,avail,kstop,wb,wb_len,m,d,added);
            bytes+=added;matchb[i]=m;dash[i]=d;
           }
           for(U i=0;i<n;++i)if(matchb[i]){auto& z=hh[dash[i]];++z.d;z.rows+=fb[i];}
          });
         tbytes[ti]=bytes;
        }
        for(int lane=0;lane<team;++lane)lh[size_t(lane)].fill(Load{});
        for(size_t ti=0;ti<main_plan.tasks.size();++ti){
         const int lane=main_plan.tasks[ti].lane;auto& dst=lh[size_t(lane)];
         for(unsigned d=0;d<DIGITS;++d)if(tlh[ti][d].d){dst[d].d+=tlh[ti][d].d;dst[d].rows+=tlh[ti][d].rows;}
         lbytes[size_t(lane)]+=tbytes[ti];
        }
       }else{
#pragma omp parallel for num_threads(threads) schedule(static)
        for(int lane=0;lane<team;++lane){
         const Layout& src=win_layouts[size_t(wi-w0)*size_t(team)+size_t(lane)];auto& st=stripe[lane];auto& hh=lh[size_t(lane)];hh.fill(Load{});U bytes=0;
         std::array<rawview::WordSpan,REFINE_SPAN_BATCH> spb;
         std::array<U,REFINE_SPAN_BATCH> rb,ob,fb,posb,xlenb;
         std::array<unsigned,REFINE_SPAN_BATCH> dash,matchb;
         SpanMemo memo;
         decode_span_batch(writer,src,st.pages*PAGE,[&](const U* rels,U n){
          resolve_spans(st.base,rels,n,rb.data(),ob.data(),spb.data(),fb.data(),memo);
          for(U i=0;i<n;++i){posb[i]=spb[i].p+ob[i];xlenb[i]=spb[i].len-ob[i];}
          for(U i=0;i<n;++i){
           const U pos=posb[i],xlen=xlenb[i];
           const U avail=xlen>previous?xlen-previous:0;
           const uint8_t* tp=text+pos+previous;
           unsigned m=0,d=0;U added=0;
           lookahead_stop_digits(tp,avail,kstop,wb,wb_len,m,d,added);
           bytes+=added;matchb[i]=m;dash[i]=d;
          }
          for(U i=0;i<n;++i)if(matchb[i]){auto& z=hh[dash[i]];++z.d;z.rows+=fb[i];}
         });
         lbytes[size_t(lane)]=bytes;
        }
       }
       c.seconds+=omp_get_wtime()-t2;++look_extra_dec;
       c.decode_cpu+=process_cpu_seconds()-cpuc2;
       U b2=0;for(int lane=0;lane<team;++lane){
        for(unsigned d=0;d<DIGITS;++d){const auto& z=lh[size_t(lane)][d];if(!z.d)continue;level_hist[d].d+=z.d;level_hist[d].rows+=z.rows;}
        b2+=lbytes[size_t(lane)];
        const Layout& src=win_layouts[size_t(li)*size_t(team)+size_t(lane)];c.posting_read+=8*(src.fmt.low+src.used_high);
       }
       c.bytes+=b2;
      }
      }
      Load level_total;for(unsigned d=0;d<DIGITS;++d){level_total.d+=level_hist[d].d;level_total.rows+=level_hist[d].rows;}
      Load side_lo;for(U k=0;k<kstop;++k){side_lo.d+=lower[size_t(k)].d+higher[size_t(k)].d;side_lo.rows+=lower[size_t(k)].rows+higher[size_t(k)].rows;}
      need(side_lo.d+level_total.d==parent.load.d && side_lo.rows+level_total.rows==parent.load.rows,"lookahead stop coverage");
      for(U k=0;k<kstop;++k){
       if(lower[size_t(k)].d){lower_idx[size_t(k)]=unsigned(children.size());children.push_back(side_band(k,false,lower[size_t(k)]));}
      }
      const unsigned width_level=unsigned(split_pos+1),local_level=local_width(width_level);
      const U base_level=local_level==1?0:prefix_word_at_digits(text,wpos,wlen,split_pos);
      std::vector<Band> level_children;std::array<unsigned,DIGITS> level_local{};
      for(unsigned d=0;d<DIGITS;++d){
       const Load z=level_hist[d];if(!z.d)continue;
       add_prefix(level_children,base_level+U(d)*unit(local_level),width_level,z,target,by_slots,wpos);
       level_local[d]=unsigned(level_children.size()-1);
       if(weight(z)<=target)c.max_bucket=std::max(c.max_bucket,weight(z));
      }
      const U level_base=children.size();
      for(const auto& ch:level_children)children.push_back(ch);
      for(unsigned d=0;d<DIGITS;++d)if(level_hist[d].d)level_child[d]=unsigned(level_base)+level_local[d];
      for(U k=kstop;k-->0;){
       if(higher[size_t(k)].d){higher_idx[size_t(k)]=unsigned(children.size());children.push_back(side_band(k,true,higher[size_t(k)]));}
      }
      c.width=std::max<U>(c.width,width_level);
      for(const auto& ch:children)c.width=std::max<U>(c.width,ch.width);
     }else{
      ++look_open;
      for(U k=0;k<leff;++k){
       if(lower[size_t(k)].d){lower_idx[size_t(k)]=unsigned(children.size());children.push_back(side_band(k,false,lower[size_t(k)]));}
      }
      const unsigned width_match=unsigned(U(previous)+leff),local_match=local_width(width_match);
      const U key=prefix_word_at_digits(text,wpos,wlen,U(width_match));
      match_idx=unsigned(children.size());children.push_back(single_band(key,width_match,match,wpos));
      for(U k=leff;k-->0;){
       if(higher[size_t(k)].d){higher_idx[size_t(k)]=unsigned(children.size());children.push_back(side_band(k,true,higher[size_t(k)]));}
      }
      c.width=std::max<U>(c.width,width_match);
      for(const auto& ch:children)c.width=std::max<U>(c.width,ch.width);
      (void)local_match;
     }
     Load ct;for(const auto& ch:children){ct.d+=ch.load.d;ct.rows+=ch.load.rows;}
     need(ct.d==parent.load.d && ct.rows==parent.load.rows,"lookahead child band coverage");
     check_bins(children.size(),parent,kstop==UINT64_MAX?1:2);
     look_max_children=std::max<U>(look_max_children,children.size());
     --c.buckets;c.buckets+=children.size();
     c.refine_steps+=children.size();
     plans[li].next_gen=node_gen+1;
     if(children.size()==1){
      ++c.refine_unary;plans[li].kind=LPlan::Unary;plans[li].children=std::move(children);
     }else{
      ++c.refine_splits;++splits_total;c.refine_write_offsets+=parent.load.d;
      plans[li].kind=LPlan::Split;plans[li].children=std::move(children);
      LSplit sp;sp.node=wi;sp.nchild=plans[li].children.size();
      sp.mode=kstop==UINT64_MAX?1:2;sp.base_width=previous;sp.wpos=wpos;sp.wlen=wlen;sp.leff=leff;sp.wdigits=wdigits;
      sp.tag_kind=parent_tag_enabled && leff<=ROUTE_TAG_MAX_LEFF?1u:2u;sp.tag_w0digit=wdigits[0];
      if(sp.mode==1){sp.lower_idx=lower_idx;sp.higher_idx=higher_idx;sp.child.fill(0);sp.child[0]=match_idx;}
      else{sp.kstop=kstop;sp.split_pos=U(previous)+kstop;sp.lower_idx.assign(lower_idx.begin(),lower_idx.begin()+size_t(kstop));sp.higher_idx.assign(higher_idx.begin(),higher_idx.begin()+size_t(kstop));sp.level_child=level_child;}
      sp.dest.resize(size_t(sp.nchild)*size_t(team));
      if(sp.mode==1){
       for(int lane=0;lane<team;++lane){
        const auto& h=ls[static_cast<size_t>(lane)];
        for(U k=0;k<leff;++k){
         if(lower_idx[size_t(k)]!=UINT_MAX && h.lower[size_t(k)].d){auto& dest=sp.dest[size_t(lower_idx[size_t(k)])*size_t(team)+size_t(lane)];dest.count+=h.lower[size_t(k)].d;dest.rows+=h.lower[size_t(k)].rows;}
         if(higher_idx[size_t(k)]!=UINT_MAX && h.higher[size_t(k)].d){auto& dest=sp.dest[size_t(higher_idx[size_t(k)])*size_t(team)+size_t(lane)];dest.count+=h.higher[size_t(k)].d;dest.rows+=h.higher[size_t(k)].rows;}
        }
        if(h.match.d){auto& dest=sp.dest[size_t(match_idx)*size_t(team)+size_t(lane)];dest.count+=h.match.d;dest.rows+=h.match.rows;}
       }
      }else{
       for(int lane=0;lane<team;++lane){
        const auto& h=ls[static_cast<size_t>(lane)];
        for(U k=0;k<sp.kstop;++k){
         if(lower_idx[size_t(k)]!=UINT_MAX && h.lower[size_t(k)].d){auto& dest=sp.dest[size_t(lower_idx[size_t(k)])*size_t(team)+size_t(lane)];dest.count+=h.lower[size_t(k)].d;dest.rows+=h.lower[size_t(k)].rows;}
         if(higher_idx[size_t(k)]!=UINT_MAX && h.higher[size_t(k)].d){auto& dest=sp.dest[size_t(higher_idx[size_t(k)])*size_t(team)+size_t(lane)];dest.count+=h.higher[size_t(k)].d;dest.rows+=h.higher[size_t(k)].rows;}
        }
        for(unsigned d=0;d<DIGITS;++d){const Load z=lh[static_cast<size_t>(lane)][d];if(!z.d)continue;auto& dest=sp.dest[size_t(level_child[d])*size_t(team)+size_t(lane)];dest.count+=z.d;dest.rows+=z.rows;}
       }
      }
      plans[li].split=splits.size();splits.push_back(std::move(sp));
     }
     for(const auto& ch:plans[li].children)if(weight(ch.load)>target)++c.refine_parents;
    }
    ++windows_total;max_window=std::max(max_window,win);
    if(win_tag_bytes)++tag_windows;
    if(win_fallback_parents)++fallback_windows;
    tag_peak_bytes=std::max(tag_peak_bytes,win_tag_bytes);
    U fixed=0,cap=0,bb=0,lb=0;ws.measure(plans,splits,U(space.free.size())*64,arrays,credit_set,configured_credit,win_bytes,fixed,cap,bb,lb);
    credit_budget_min=std::min(credit_budget_min,cap);credit_seen=cap;
    // Approved charged units live for this window: look/stop tables and the
    // 2-byte routing tag arena actually enabled for this window's parents.
    // The encoder share is the remainder of the same configured credit
    // ceiling (cap), so the summed units never exceed it.
    const U base_charge=narrow(Big(look_stop_unit)+Big(win_tag_bytes));
    if(cap<look_stop_unit){
     std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=stop_hist_credit required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " team=%d look=%" PRIu64 " stop=%" PRIu64 "\n",stop_unit,cap>look_unit?cap-look_unit:U(0),fixed,arrays,team,look_unit,stop_unit);
     rawview::refuse("parallel route lookahead: stop divergence histogram credit budget too small");
    }
    if(cap<base_charge){
     std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=tag_credit required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " team=%d tag=%" PRIu64 " look_stop=%" PRIu64 " window=%" PRIu64 "\n",base_charge,cap,fixed,arrays,team,win_tag_bytes,look_stop_unit,win);
     rawview::refuse("parallel route lookahead: routing side array credit budget too small");
    }
    const U enc_cap=cap-base_charge;
    peak_credit=std::max(peak_credit,base_charge);
    array_bound=std::max(array_bound,narrow(Big(fixed)+Big(base_charge)));
    const double tsp=omp_get_wtime();
    Big reserve_big=0;
    for(U li=0;li<win;++li){
     if(plans[li].kind!=LPlan::Split)continue;
     LSplit& sp=splits[size_t(plans[li].split)];
     for(U j=0;j<sp.nchild;++j)for(int lane=0;lane<team;++lane)
      reserve_big+=Big(space.place(sp.dest[size_t(j)*team+size_t(lane)],stripe[lane].pages*PAGE,wire));
     need(wire<=INT64_MAX && (by_slots || Big(other_files)+Big(wire)<=2*Big(n)),"refined posting scratch extent");
     c.peak_wire=std::max(c.peak_wire,wire);
    }
    need(reserve_big<=Big(UINT64_MAX),"lookahead route refine: extent reservation overflow");
    const U reserve=U(reserve_big);extent_reserve_peak=std::max(extent_reserve_peak,reserve);
    if(extent_set && reserve>configured_extent){
     std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=extent_credit required=%" PRIu64 " budget=%" PRIu64 " wave=%" PRIu64 " window=%" PRIu64 "\n",reserve,configured_extent,wave_no,win);
     rawview::refuse("parallel route refine: window extent reservation exceeds PFP_ROUTE_EXTENT_CREDIT");
    }
    need(!ftruncate(writer,off_t(wire)),"extend refined posting payload");
    c.space_seconds+=omp_get_wtime()-tsp;
    ws.record_floor(bb,lb,narrow(Big(hist_unit)+Big(stop_unit)),U(space.free.size())*64,arrays);
    for(auto& sp:splits){
     const U n=sp.nchild;
     // Choose the largest encoder rung whose per-lane allocation for the whole
     // team fits within half the encode credit; the remaining half stays
     // available for staged parent words. If even the smallest rung cannot give
     // every lane a half-credit share, use the full credit for rung selection.
     const int rung_team=std::min(team,pool);
     EncoderRungChoice ch=choose_encoder_rung(ENCODER_RUNGS.data(),ENCODER_RUNGS.size(),rung_team,n,Big(0),Big(enc_cap)/2);
     if(!ch.lanes)ch=choose_encoder_rung(ENCODER_RUNGS.data(),ENCODER_RUNGS.size(),rung_team,n,Big(0),Big(enc_cap));
     if(!ch.lanes){
      const U p1=n*U(sizeof(PostingEncoder<1>))+U(2)*sizeof(InBuf);
      std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=encode_credit node=%" PRIu64 " children=%" PRIu64 " required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " mode=%u tag=%" PRIu64 "\n",U(sp.node),n,p1,enc_cap,fixed,arrays,sp.mode,win_tag_bytes);
      rawview::refuse("parallel route lookahead: encoder credit budget too small");
     }
     sp.enc_words=ch.words;sp.per=narrow(ch.per);
    }
    std::vector<ParallelJob> jobs;jobs.reserve(splits.size()*size_t(team));
    // Split-major job order lets one dynamic parallel region load-balance the
    // whole window's splits and lanes; the credit cap (not the thread count)
    // bounds the batch, so a single heavy stripe no longer serialises the
    // other lanes' splits into successive 64-job batches.
    for(unsigned si=0;si<splits.size();++si)for(int lane=0;lane<team;++lane){
     ParallelJob job{si,lane};
     const LSplit& sp0=splits[size_t(si)];
     job.words=layout_read_words(win_layouts[size_t(sp0.node-w0)*size_t(team)+size_t(lane)]);
     Big out=0;
     for(U j=0;j<sp0.nchild;++j){const Layout& d=sp0.dest[size_t(j)*team+size_t(lane)];
      out+=d.fmt.low+d.fmt.high;}
     job.out=narrow(out);
     job.src=win_layouts[size_t(sp0.node-w0)*size_t(team)+size_t(lane)].count;
     jobs.push_back(job);
    }
    // Largest source posting counts first: every job is one (split, lane)
    // stream whose cost scales with its source count, and the dynamic schedule
    // then starts the heavy streams before the small tail, instead of leaving
    // one long stripe as the last batch straggler. Equal work keeps the
    // deterministic split-major order (stable sort), so the job sequence is
    // independent of pool, credit and window geometry.
    std::stable_sort(jobs.begin(),jobs.end(),[](const ParallelJob& a,const ParallelJob& b){return a.src>b.src;});
    jobs_total+=jobs.size();
    const double tenc=omp_get_wtime();
    const double cpuc_enc=process_cpu_seconds();
    // Map this already-extended payload window once. Child extents are disjoint
    // and each worker writes directly into MAP_SHARED page-cache memory, so the
    // shared inode is not serialised by per-stream pwrite syscalls and no
    // per-job output arena is charged. If mmap fails the sink keeps the exact
    // fd path.
    U* map_base=nullptr;U map_bytes=0;
    if(!jobs.empty()){
     struct stat mst{};
     if(!fstat(writer,&mst) && mst.st_size>0 && U(mst.st_size)<=PTRDIFF_MAX){
      const U bytes=U(mst.st_size);
      void* p=mmap(nullptr,bytes,PROT_READ|PROT_WRITE,MAP_SHARED,writer,0);
      if(p!=MAP_FAILED){map_base=static_cast<U*>(p);map_bytes=bytes;}
     }
    }
    PayloadSink out_sink{map_base,writer};
    auto encode_job=[&](const ParallelJob& job,const U* mem,PayloadSink& sink){
     LSplit& sp=splits[size_t(job.split)];
     const Band& parent=win_bands[size_t(sp.node-w0)];
     const unsigned previous=parent.width;
     const Layout& src=win_layouts[size_t(sp.node-w0)*size_t(team)+size_t(job.lane)];auto& st=stripe[job.lane];
     const bool use_tags=sp.tag_kind!=2;
     const uint16_t* ltags=use_tags?tag_arena.data()+win_tag_off[size_t(sp.node-w0)]+
      win_tag_lane_off[size_t(sp.node-w0)*size_t(team+1)+size_t(job.lane)]:nullptr;
     U tidx=0;
     SpanMemo memo;
     // O(1) child index from the approved 2-byte posting tag (or digit tag for
     // classify paths); removes the encode resolve_spans + witness compare.
     auto route_tag=[&](uint16_t t)->unsigned{
      if(sp.tag_kind==0){need(t<DIGITS,"lookahead digit tag range");return sp.child[t];}
      const U dk=U(t)/257;const unsigned dx=unsigned(U(t)-dk*257);
      if(sp.mode==0){const unsigned first=dk==0?dx:sp.tag_w0digit;return sp.child[first];}
      if(sp.mode==1){
       if(dk==sp.leff)return sp.child[0];
       return dx<sp.wdigits[size_t(dk)]?sp.lower_idx[size_t(dk)]:sp.higher_idx[size_t(dk)];
      }
      if(dk<sp.kstop)return dx<sp.wdigits[size_t(dk)]?sp.lower_idx[size_t(dk)]:sp.higher_idx[size_t(dk)];
      if(dk==sp.kstop)return sp.level_child[dx];
      return sp.level_child[sp.wdigits[size_t(sp.kstop)]];
     };
     auto run=[&]<unsigned N>(){
      using E=PostingEncoder<N>;
      std::unique_ptr<E[]> enc(new E[static_cast<size_t>(sp.nchild)]);
      std::array<rawview::WordSpan,REFINE_SPAN_BATCH> spb;
      std::array<U,REFINE_SPAN_BATCH> rb,ob;
      std::array<unsigned,REFINE_SPAN_BATCH> jb;
      auto visit=[&](const U* rels,U n){
       if(use_tags){
        for(U i=0;i<n;++i){
         const unsigned j=route_tag(ltags[tidx+i]);
         need(U(j)<sp.nchild,"lookahead child routing index");
         jb[i]=j;
        }
        tidx+=n;
       }else{
        resolve_spans(st.base,rels,n,rb.data(),ob.data(),spb.data(),nullptr,memo);
        for(U i=0;i<n;++i){
         const U dpos=spb[i].p+ob[i],xlen=spb[i].len-ob[i];
         const U avail=xlen>previous?xlen-previous:0;
         const uint8_t* tp=text+dpos+previous;
         unsigned j=0;
         if(sp.mode==0)j=sp.child[digit_suffix(text,dpos,xlen,sp.digit_pos)];
         else if(sp.mode==1){
          U k=0;for(;k<sp.leff;++k){const unsigned dx=k<avail?1u+tp[k]:0u;if(dx!=sp.wdigits[size_t(k)]){j=dx<sp.wdigits[size_t(k)]?sp.lower_idx[size_t(k)]:sp.higher_idx[size_t(k)];break;}}
          if(k==sp.leff)j=sp.child[0];
         }else{
          U k=0;for(;k<sp.kstop;++k){const unsigned dx=k<avail?1u+tp[k]:0u;if(dx!=sp.wdigits[size_t(k)]){j=dx<sp.wdigits[size_t(k)]?sp.lower_idx[size_t(k)]:sp.higher_idx[size_t(k)];break;}}
          if(k==sp.kstop){const unsigned d=sp.kstop<avail?1u+tp[sp.kstop]:0u;j=sp.level_child[d];}
         }
         need(U(j)<sp.nchild,"lookahead child routing index");
         jb[i]=j;
        }
       }
       for(U i=0;i<n;++i){const unsigned j=jb[i];
        enc[size_t(j)].put_sink(sink,sp.dest[size_t(j)*team+size_t(job.lane)],st.pages*PAGE,rels[i],stop);}
      };
      if(mem)decode_span_batch_mem(mem,src.fmt.low,mem+src.fmt.low,src.used_high,src,st.pages*PAGE,visit);
      else if(map_base)decode_span_batch_map(map_base,src,st.pages*PAGE,visit);
      else decode_span_batch(writer,src,st.pages*PAGE,visit);
      for(U j=0;j<sp.nchild;++j)enc[size_t(j)].finish_sink(sink,sp.dest[size_t(j)*team+size_t(job.lane)]);
     };
     if(sp.enc_words==BUF)run.template operator()<BUF>();
     else if(sp.enc_words==256)run.template operator()<256>();
     else if(sp.enc_words==128)run.template operator()<128>();
     else if(sp.enc_words==64)run.template operator()<64>();
     else if(sp.enc_words==32)run.template operator()<32>();
     else if(sp.enc_words==8)run.template operator()<8>();
     else run.template operator()<1>();
    };
    auto job_need=[&](const ParallelJob& jb)->Big{
     return Big(splits[size_t(jb.split)].per)+(map_base?Big(0):Big(jb.words)*8);};
    std::vector<Big> job_needs;job_needs.reserve(jobs.size());
    for(const auto& jb:jobs)job_needs.push_back(job_need(jb));
    U pos=0;
    while(pos<jobs.size()){
     U end=pos;Big batch=0;
     if(job_needs[size_t(pos)]>Big(enc_cap)){
      const U req=narrow(Big(base_charge)+job_needs[size_t(pos)]);
      std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=encode_credit node=%" PRIu64 " children=%" PRIu64 " required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " mode=%u tag=%" PRIu64 "\n",U(splits[size_t(jobs[size_t(pos)].split)].node),splits[size_t(jobs[size_t(pos)].split)].nchild,req,cap,fixed,arrays,splits[size_t(jobs[size_t(pos)].split)].mode,win_tag_bytes);
      rawview::refuse("parallel route lookahead: encoder credit budget too small");
     }
     {
      Big remaining=0;for(U i=pos;i<jobs.size();++i)remaining+=job_needs[size_t(i)];
      U nb=U((remaining+Big(enc_cap)-1)/Big(enc_cap));if(!nb)nb=1;
      const Big target=(remaining+U(nb)-1)/U(nb);
      while(end<jobs.size()){
       const Big need=job_needs[size_t(end)];
       if(end>pos && (batch+need>Big(enc_cap) || batch>=target))break;
       batch+=need;++end;
      }
     }
     const U count=end-pos;
     const U enc_batch=narrow(batch);
     peak_credit=std::max(peak_credit,narrow(Big(base_charge)+Big(enc_batch)));
     array_bound=std::max(array_bound,narrow(Big(fixed)+Big(base_charge)+Big(enc_batch)));
     const int threads=int(std::min<U>(U(pool),count));
     ++c.encode_batches;if(U(threads)<c.encode_threads_min)c.encode_threads_min=U(threads);
     std::vector<U> off(static_cast<size_t>(count+1),0);
     U total_out=0;
     for(U qi=0;qi<count;++qi){const ParallelJob& jb=jobs[size_t(pos+qi)];
      off[size_t(qi+1)]=off[size_t(qi)]+jb.words;total_out+=jb.out;}
     const U total_words=off[size_t(count)];
     ++c.encode_stage_batches;
     U* arena=nullptr;
     if(map_base){
      ++c.encode_map_batches;
      c.encode_map_out_peak=std::max(c.encode_map_out_peak,total_out*8);
     }else{
      if(total_words>src_arena_cap){src_arena.reset(new U[static_cast<size_t>(total_words)]);src_arena_cap=total_words;}
      if(!src_arena){src_arena.reset(new U[1]);src_arena_cap=1;}
      arena=src_arena.get();
      // Phase R (unmapped fd fallback only): stage every job's exact source EF
      // ranges from the payload into bounded memory; all threads only read here.
#pragma omp parallel for num_threads(threads) schedule(dynamic,1)
      for(U qi=0;qi<count;++qi){
       const ParallelJob job=jobs[size_t(pos+qi)];
       const LSplit& sp=splits[size_t(job.split)];
       const Layout& src=win_layouts[size_t(sp.node-w0)*size_t(team)+size_t(job.lane)];
       U roff[4],rw[4];const int rn=layout_read_ranges(src,roff,rw);
       U* dst=arena+off[size_t(qi)];
       for(int r=0;r<rn;++r)if(rw[r]){transfer(writer,false,roff[r],dst,rw[r]*8);dst+=rw[r];}
      }
     }
     // Phase W: decode the source EF words (from the MAP_SHARED payload when
     // mapped, else the fd-staged arena) and write child streams into the same
     // mapped payload or the exact fd fallback.
#pragma omp parallel for num_threads(threads) schedule(dynamic,1)
     for(U qi=0;qi<count;++qi)encode_job(jobs[size_t(pos+qi)],map_base?nullptr:arena+off[size_t(qi)],out_sink);
     pos=end;
    }
    if(map_base){need(!munmap(map_base,map_bytes),"unmap refined posting payload");map_base=nullptr;map_bytes=0;}
    c.encode_seconds+=omp_get_wtime()-tenc;
    c.encode_cpu+=process_cpu_seconds()-cpuc_enc;
    const double tsr=omp_get_wtime();
    for(U li=0;li<win;++li){
     if(plans[li].kind!=LPlan::Split)continue;
     const U wi=w0+li;
     for(int lane=0;lane<team;++lane){
      const Layout& src=win_layouts[size_t(li)*size_t(team)+size_t(lane)];
      space.release(src.low_at,src.end(),wire);
     }
    }
    need(!ftruncate(writer,off_t(wire)),"trim retired radix postings");
    c.space_seconds+=omp_get_wtime()-tsr;
    for(U li=0;li<win;++li){
     const U wi=w0+li;const LPlan& plan=plans[li];
     const Layout* src=win_layouts.data()+size_t(li)*size_t(team);
     ws.begin_replace(wi);
     if(plan.kind==LPlan::Keep){ws.collect_leaf(plan.band,src);ws.end_replace();continue;}
     if(plan.kind==LPlan::Unary){
      const Band& ch=plan.children[0];
      if(weight(ch.load)<=target)ws.collect_leaf(ch,src);
      else ws.collect_heavy(ch,src,plan.next_gen);
      ws.end_replace();continue;
     }
     const LSplit& sp=splits[size_t(plan.split)];
     for(U j=0;j<sp.nchild;++j){
      const Band& ch=plan.children[size_t(j)];const Layout* dsp=sp.dest.data()+size_t(j)*team;
      if(weight(ch.load)<=target)ws.collect_leaf(ch,dsp);
      else ws.collect_heavy(ch,dsp,plan.next_gen);
     }
     ws.end_replace();
    }
    w0+=win;
   }
   ws.swap_wave();
  }
  const U nl=ws.finish("parallel route lookahead leaf ordering","lookahead final leaf coverage");
  need(!ftruncate(writer,off_t(wire)),"trim retired radix postings");
  ws.shrink();
  ws.emit_events();
  std::fprintf(stderr,"PFP_ROUTE_LOOKAHEAD mode=first_divergence L=%" PRIu64 " generations=%" PRIu64 " bin_cap=%" PRIu64 " parents=%" PRIu64 " passes=%" PRIu64 " stops=%" PRIu64 " open_windows=%" PRIu64 " gen_fallbacks=%" PRIu64 " digit_fallbacks=%" PRIu64 " extra_decodes=%" PRIu64 " max_children=%" PRIu64 " look_bytes=%" PRIu64 " stop_hist_unit=%" PRIu64 " stop_hist_recon=%" PRIu64 " tag_peak=%" PRIu64 " tag_parents=%" PRIu64 " fallback_parents=%" PRIu64 " tag_windows=%" PRIu64 " fallback_windows=%" PRIu64 "\n",
   L,G,bincap,look_parents,look_passes,look_stops,look_open,look_gen_fb,look_digit_fb,look_extra_dec,look_max_children,look_unit,stop_unit,look_stop_hist,tag_peak_bytes,tag_parents,fallback_parents,tag_windows,fallback_windows);
  std::fprintf(stderr,"PFP_ROUTE_PARALLEL mode=lookahead team=%d pool=%d credit_budget_min=%llu credit_configured=%llu credit_peak=%llu waves=%llu max_wave=%llu window=%llu windows=%llu max_window=%llu extent_reserve_peak=%llu extent_credit=%llu splits=%llu jobs=%llu log_events=%zu fallback=0\n",
   team,pool,(unsigned long long)credit_budget_min,(unsigned long long)(credit_set?configured_credit:credit_seen),(unsigned long long)peak_credit,(unsigned long long)wave_no,(unsigned long long)max_wave,(unsigned long long)PARALLEL_ROUTE_WINDOW,(unsigned long long)windows_total,(unsigned long long)max_window,(unsigned long long)extent_reserve_peak,(unsigned long long)(extent_set?configured_extent:0),(unsigned long long)splits_total,(unsigned long long)jobs_total,(size_t)ws.event_count());
 }
 template<class WS>
 void refine_parallel_impl(int& writer,U target,bool by_slots,U arrays,U other_files,Census& c,
                           WS& ws,const ParallelControls& pc){
  const int pool=pc.pool;
  const U configured_credit=pc.credit;const bool credit_set=pc.credit_set;
  const U configured_extent=pc.extent;const bool extent_set=pc.extent_set;
  auto weight=[&](Load z){return by_slots?z.d:z.rows;};
  PostingSpace space;
  c.peak_wire=std::max(c.peak_wire,wire);
  {
   std::vector<Layout> rsrc(static_cast<size_t>(team));
   for(U i=0;i<ws.root_count();++i){
    Band b;ws.root_group(i,b,rsrc.data());
    if(weight(b.load)<=target)ws.init_leaf(b,rsrc.data());
    else{ws.init_heavy(b,rsrc.data(),0);++c.refine_steps;++c.refine_parents;}
   }
  }
  const U hist_unit=U(team)*DIGITS*sizeof(Load);
  U wave_no=0,max_wave=0,peak_credit=0,jobs_total=0,splits_total=0,credit_budget_min=UINT64_MAX,credit_seen=0;
  U windows_total=0,max_window=0,extent_reserve_peak=0;
  std::vector<Band> win_bands;std::vector<Layout> win_layouts;std::vector<U> win_gen;
  while(ws.wave_size()){
   ++wave_no;const U nw=ws.wave_size();max_wave=std::max(max_wave,nw);
   c.wave_min=std::min(c.wave_min,nw);
   if(nw==1)++c.wave_singletons;
   for(U w0=0;w0<nw;){
    const U w1=std::min(nw,w0+PARALLEL_ROUTE_WINDOW),win_load=w1-w0;
    ws.load_window(w0,win_load,win_bands,win_layouts,win_gen);
    const U win_bytes=narrow(Big(win_bands.capacity())*sizeof(Band)+Big(win_layouts.capacity())*sizeof(Layout)+Big(win_gen.capacity())*sizeof(U));
    std::vector<ParallelPlan> plans(static_cast<size_t>(win_load));
    std::vector<ParallelSplit> splits;
    std::vector<char> is_keep(static_cast<size_t>(win_load),0);
    U win=win_load,window_children=0;
    const U child_budget=U(DIGITS);
    bool stop_window=false;
    for(U li=0;li<win_load;++li){
     const U wi=w0+li;
     const Band parent=win_bands[size_t(li)];const unsigned previous=parent.width;
     need(parent.hi-parent.lo==unit(local_width(previous)),"over-target range is not one radix prefix");
     if(parent.depth<previous || previous==UINT_MAX){
      bool equal=parent.depth<previous;
      if(!equal)for(int lane=0;lane<team && equal;++lane){
       const Layout& src=win_layouts[size_t(li)*size_t(team)+size_t(lane)];auto& s=stripe[lane];
       decode(writer,src,s.pages*PAGE,stop,[&](U rel){auto [r,off]=pages.locate(s.base*PAGE+rel);if(v.word(r).len-off>previous)equal=false;});
      }
      ParallelEvent e{};e.note=true;e.lo=parent.lo;e.hi=parent.hi;e.w=previous;e.word=word_number(previous);e.bucket=weight(parent.load);e.target=target;e.equal=equal;
      ws.event_push(e);
      ++c.refine_keep;c.max_bucket=std::max(c.max_bucket,weight(parent.load));
      plans[size_t(li)].kind=ParallelPlan::Keep;plans[size_t(li)].band=parent;is_keep[size_t(li)]=1;
     }
    }
    U at=0;
    while(at<win){
     U fixed=0,cap=0,bb=0,lb=0;ws.measure(plans,splits,U(space.free.size())*64,arrays,credit_set,configured_credit,win_bytes,fixed,cap,bb,lb);
     credit_budget_min=std::min(credit_budget_min,cap);credit_seen=cap;
     bool pending=false;for(U li=at;li<win;++li)if(!is_keep[size_t(li)]){pending=true;break;}
     if(!pending)break;
     if(cap<hist_unit){
      std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=classify_credit required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 " team=%d\n",hist_unit,cap,fixed,arrays,team);
      rawview::refuse("parallel route refine: classify credit budget too small");
     }
     U max_nodes=cap/hist_unit;if(!max_nodes)max_nodes=1;
     U b=at,cnt=0;
     while(b<win){if(!is_keep[size_t(b)]){if(cnt>=max_nodes)break;++cnt;}++b;}
     std::vector<U> cls;cls.reserve(size_t(cnt));
     for(U li=at;li<b;++li)if(!is_keep[size_t(li)])cls.push_back(li);
     at=b;
     if(cls.empty())continue;
     const U ncls=cls.size();
     const U pairs=ncls*U(team);
     std::vector<std::array<Load,DIGITS>> hist(static_cast<size_t>(pairs));
     std::vector<U> lbytes(size_t(pairs),0),lwit(size_t(pairs),UINT64_MAX);
     peak_credit=std::max(peak_credit,ncls*hist_unit);
     const int threads=int(std::min<U>(U(pool),pairs));
     const double tcls=omp_get_wtime();
     const double cpuc=process_cpu_seconds();
#pragma omp parallel for num_threads(threads) schedule(dynamic,1)
     for(U t=0;t<pairs;++t){
      const U ci=t%ncls;const int lane=int(t/ncls);
      const U li=cls[size_t(ci)],wi=w0+li;
      const Band& parent=win_bands[size_t(li)];
      const unsigned previous=parent.width,width=previous+1,local=local_width(width);
      const Layout& src=win_layouts[size_t(li)*size_t(team)+size_t(lane)];
      auto& st=stripe[lane];
      auto& h=hist[size_t(ci)*team+size_t(lane)];
      U bytes=0,wit=UINT64_MAX;
      std::array<rawview::WordSpan,REFINE_SPAN_BATCH> spb;
      std::array<U,REFINE_SPAN_BATCH> rb,ob,fb,posb;
      std::array<unsigned,REFINE_SPAN_BATCH> db;
      SpanMemo memo;
      decode_span_batch(writer,src,st.pages*PAGE,[&](const U* rels,U n){
       resolve_spans(st.base,rels,n,rb.data(),ob.data(),spb.data(),fb.data(),memo);
       for(U i=0;i<n;++i){posb[i]=spb[i].p+ob[i];db[i]=digit(text+spb[i].p,spb[i].len,ob[i],previous);}
       for(U i=0;i<n;++i){
        const unsigned d=db[i];auto& z=h[d];++z.d;z.rows+=fb[i];
        if(d)++bytes;
        if(local==1){const U pos=posb[i];if(pos<wit)wit=pos;}
       }
      });
      lbytes[size_t(ci)*team+size_t(lane)]=bytes;lwit[size_t(ci)*team+size_t(lane)]=wit;
     }
     c.seconds+=omp_get_wtime()-tcls;
     c.decode_cpu+=process_cpu_seconds()-cpuc;
     for(U ci=0;ci<ncls;++ci){
      const U li=cls[size_t(ci)];
      if(window_children>child_budget){win=li;stop_window=true;break;}
      const U wi=w0+li;const Band parent=win_bands[size_t(li)];
      const unsigned previous=parent.width,width=previous+1,local=local_width(width);
      U bytes_sum=0,wit=UINT64_MAX;
      for(int lane=0;lane<team;++lane){
       const size_t idx=size_t(ci)*team+size_t(lane);
       bytes_sum+=lbytes[idx];
       if(local==1)wit=std::min(wit,lwit[idx]);
       const Layout& src=win_layouts[size_t(li)*size_t(team)+size_t(lane)];
       c.posting_read+=8*(src.fmt.low+src.used_high);
      }
      c.bytes+=bytes_sum;c.visits+=parent.load.d;c.width=std::max(c.width,width);
      std::vector<Band> children;std::array<unsigned,DIGITS> child{};Load total;U max_child=0;
      const U base=local==1?0:parent.lo;
      const U prefix_at=local==1?wit:parent.prefix_at;
      --c.buckets;
      for(unsigned d=0;d<DIGITS;++d){
       Load z;
       for(int lane=0;lane<team;++lane){const auto& zz=hist[size_t(ci)*team+size_t(lane)][d];z.d+=zz.d;z.rows+=zz.rows;}
       if(!z.d)continue;
       add_prefix(children,base+U(d)*unit(local),width,z,target,by_slots,prefix_at);
       child[d]=unsigned(children.size()-1);
       total.d+=z.d;total.rows+=z.rows;
       ++c.buckets;
       max_child=std::max(max_child,weight(z));
       if(weight(z)<=target)c.max_bucket=std::max(c.max_bucket,weight(z));
      }
      need(total.d==parent.load.d && total.rows==parent.load.rows,"radix child coverage");
      if(local==1){
       c.multiword_buckets+=previous==WORD_DIGITS;
       ParallelEvent e{};e.lo=parent.lo;e.hi=parent.hi;e.w=previous;e.word=word_number(previous);e.next_word=word_number(width);e.bucket=weight(parent.load);e.target=target;e.max_child=max_child;e.children=children.size();
       ws.event_push(e);
      }
      c.refine_steps+=children.size();
      if(children.size()==1){
       ++c.refine_unary;
       plans[size_t(li)].kind=ParallelPlan::Unary;plans[size_t(li)].children=std::move(children);
      }else{
       ++c.refine_splits;++splits_total;
       c.refine_write_offsets+=total.d;
       plans[size_t(li)].kind=ParallelPlan::Split;plans[size_t(li)].children=std::move(children);
       ParallelSplit sp;sp.node=wi;sp.child=child;sp.nchild=plans[size_t(li)].children.size();
       sp.dest.resize(size_t(sp.nchild)*size_t(team));
       for(int lane=0;lane<team;++lane)for(unsigned d=0;d<DIGITS;++d){
        const U j=child[d];
        auto& z=sp.dest[size_t(j)*team+size_t(lane)];
        const auto& zz=hist[size_t(ci)*team+size_t(lane)][d];
        z.count+=zz.d;z.rows+=zz.rows;
       }
       plans[size_t(li)].split=splits.size();
       splits.push_back(std::move(sp));
      }
      for(const auto& ch:plans[size_t(li)].children)if(weight(ch.load)>target)++c.refine_parents;
      window_children+=plans[size_t(li)].children.capacity();
     }
     if(stop_window)break;
    }
    ++windows_total;max_window=std::max(max_window,win);
    U fixed=0,cap=0,bb=0,lb=0;ws.measure(plans,splits,U(space.free.size())*64,arrays,credit_set,configured_credit,win_bytes,fixed,cap,bb,lb);
    credit_budget_min=std::min(credit_budget_min,cap);credit_seen=cap;
    const double tsp=omp_get_wtime();
    Big reserve_big=0;
    for(U li=0;li<win;++li){
     if(plans[size_t(li)].kind!=ParallelPlan::Split)continue;
     ParallelSplit& sp=splits[size_t(plans[size_t(li)].split)];
     for(U j=0;j<sp.nchild;++j)for(int lane=0;lane<team;++lane)
      reserve_big+=Big(space.place(sp.dest[size_t(j)*team+size_t(lane)],stripe[lane].pages*PAGE,wire));
     need(wire<=INT64_MAX && (by_slots || Big(other_files)+Big(wire)<=2*Big(n)),"refined posting scratch extent");
     c.peak_wire=std::max(c.peak_wire,wire);
    }
    need(reserve_big<=Big(UINT64_MAX),"parallel route refine: extent reservation overflow");
    const U reserve=U(reserve_big);
    extent_reserve_peak=std::max(extent_reserve_peak,reserve);
    if(extent_set && reserve>configured_extent){
     std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=extent_credit required=%" PRIu64 " budget=%" PRIu64 " wave=%" PRIu64 " window=%" PRIu64 "\n",reserve,configured_extent,wave_no,win);
     rawview::refuse("parallel route refine: window extent reservation exceeds PFP_ROUTE_EXTENT_CREDIT");
    }
    need(!ftruncate(writer,off_t(wire)),"extend refined posting payload");
    c.space_seconds+=omp_get_wtime()-tsp;
    ws.record_floor(bb,lb,hist_unit,U(space.free.size())*64,arrays);
    for(auto& sp:splits){
     const U n=sp.nchild;
     const U pb=n*U(sizeof(PostingEncoder<BUF>))+U(2)*sizeof(InBuf);
     const U p8=n*U(sizeof(PostingEncoder<8>))+U(2)*sizeof(InBuf);
     const U p1=n*U(sizeof(PostingEncoder<1>))+U(2)*sizeof(InBuf);
     if(pb<=cap){sp.enc_type=0;sp.per=pb;}
     else if(p8<=cap){sp.enc_type=1;sp.per=p8;}
     else if(p1<=cap){sp.enc_type=2;sp.per=p1;}
     else{
      std::fprintf(stderr,"PFP_ROUTE_REFINE_REFUSED kind=encode_credit node=%" PRIu64 " children=%" PRIu64 " required=%" PRIu64 " budget=%" PRIu64 " fixed=%" PRIu64 " arrays=%" PRIu64 "\n",U(sp.node),U(n),p1,cap,fixed,arrays);
      rawview::refuse("parallel route refine: encoder credit budget too small");
     }
    }
    std::vector<ParallelJob> jobs;jobs.reserve(splits.size()*size_t(team));
    // Split-major job order lets one dynamic parallel region load-balance the
    // whole window's splits and lanes; the credit cap (not the thread count)
    // bounds the batch, so a single heavy stripe no longer serialises the
    // other lanes' splits into successive 64-job batches.
    for(unsigned si=0;si<splits.size();++si)for(int lane=0;lane<team;++lane)jobs.push_back({si,lane});
    jobs_total+=jobs.size();
    const double tenc=omp_get_wtime();
    const double cpuc_enc=process_cpu_seconds();
    U pos=0;
    while(pos<jobs.size()){
     U end=pos,batch=0;
     while(end<jobs.size()){
      const U per=splits[size_t(jobs[size_t(end)].split)].per;
      if(end>pos && per>cap-batch)break;
      batch+=per;++end;
     }
     const U count=end-pos;
     peak_credit=std::max(peak_credit,batch);
     array_bound=std::max(array_bound,narrow(Big(fixed)+Big(batch)));
     const int threads=int(std::min<U>(U(pool),count));
     ++c.encode_batches;if(U(threads)<c.encode_threads_min)c.encode_threads_min=U(threads);
#pragma omp parallel for num_threads(threads) schedule(dynamic,1)
     for(U qi=0;qi<count;++qi){
      const ParallelJob job=jobs[size_t(pos+qi)];
      ParallelSplit& sp=splits[size_t(job.split)];
      const Band& parent=win_bands[size_t(sp.node-w0)];
      const unsigned previous=parent.width;
      const Layout& src=win_layouts[size_t(sp.node-w0)*size_t(team)+size_t(job.lane)];
      auto& st=stripe[job.lane];
      SpanMemo memo;
      auto run=[&]<unsigned N>(){
       using E=PostingEncoder<N>;
       std::vector<E> enc(static_cast<size_t>(sp.nchild));
       std::array<rawview::WordSpan,REFINE_SPAN_BATCH> spb;
       std::array<U,REFINE_SPAN_BATCH> rb,ob;
       std::array<unsigned,REFINE_SPAN_BATCH> jb;
       decode_span_batch(writer,src,st.pages*PAGE,[&](const U* rels,U n){
        resolve_spans(st.base,rels,n,rb.data(),ob.data(),spb.data(),nullptr,memo);
        for(U i=0;i<n;++i){const unsigned d=digit(text+spb[i].p,spb[i].len,ob[i],previous);jb[i]=unsigned(sp.child[d]);}
        for(U i=0;i<n;++i){const U j=jb[i];
         enc[size_t(j)].put(writer,sp.dest[size_t(j)*team+size_t(job.lane)],st.pages*PAGE,rels[i],stop);}
       });
       for(U j=0;j<sp.nchild;++j)enc[size_t(j)].finish(writer,sp.dest[size_t(j)*team+size_t(job.lane)]);
      };
      if(sp.enc_type==0)run.template operator()<BUF>();
      else if(sp.enc_type==1)run.template operator()<8>();
      else run.template operator()<1>();
     }
     pos=end;
    }
    c.encode_seconds+=omp_get_wtime()-tenc;
    c.encode_cpu+=process_cpu_seconds()-cpuc_enc;
    const double tsr=omp_get_wtime();
    for(U li=0;li<win;++li){
     if(plans[size_t(li)].kind!=ParallelPlan::Split)continue;
     const U wi=w0+li;
     for(int lane=0;lane<team;++lane){
      const Layout& src=win_layouts[size_t(li)*size_t(team)+size_t(lane)];
      space.release(src.low_at,src.end(),wire);
     }
    }
    need(!ftruncate(writer,off_t(wire)),"trim retired radix postings");
    c.space_seconds+=omp_get_wtime()-tsr;
    for(U li=0;li<win;++li){
     const U wi=w0+li;
     const ParallelPlan& plan=plans[size_t(li)];
     const Layout* src=win_layouts.data()+size_t(li)*size_t(team);
     ws.begin_replace(wi);
     if(plan.kind==ParallelPlan::Keep){
      ws.collect_leaf(plan.band,src);ws.end_replace();continue;
     }
     if(plan.kind==ParallelPlan::Unary){
      const Band& ch=plan.children[0];
      if(weight(ch.load)<=target)ws.collect_leaf(ch,src);
      else ws.collect_heavy(ch,src,0);
      ws.end_replace();continue;
     }
     const ParallelSplit& sp=splits[size_t(plan.split)];
     for(U j=0;j<sp.nchild;++j){
      const Band& ch=plan.children[size_t(j)];
      const Layout* dsp=sp.dest.data()+size_t(j)*team;
      if(weight(ch.load)<=target)ws.collect_leaf(ch,dsp);
      else ws.collect_heavy(ch,dsp,0);
     }
     ws.end_replace();
    }
    w0+=win;
   }
   ws.swap_wave();
  }
  const U nl=ws.finish("parallel route leaf ordering",nullptr);
  need(!ftruncate(writer,off_t(wire)),"trim retired radix postings");
  ws.shrink();
  ws.emit_events();
  std::fprintf(stderr,"PFP_ROUTE_PARALLEL mode=wave team=%d pool=%d credit_budget_min=%llu credit_configured=%llu credit_peak=%llu waves=%llu max_wave=%llu window=%llu windows=%llu max_window=%llu extent_reserve_peak=%llu extent_credit=%llu splits=%llu jobs=%llu log_events=%llu fallback=0\n",
   team,pool,(unsigned long long)credit_budget_min,(unsigned long long)(credit_set?configured_credit:credit_seen),(unsigned long long)peak_credit,(unsigned long long)wave_no,(unsigned long long)max_wave,(unsigned long long)PARALLEL_ROUTE_WINDOW,(unsigned long long)windows_total,(unsigned long long)max_window,(unsigned long long)extent_reserve_peak,(unsigned long long)(extent_set?configured_extent:0),(unsigned long long)splits_total,(unsigned long long)jobs_total,(unsigned long long)ws.event_count());
  (void)nl;
 }
 bool refine_parallel(int& writer,U target,bool by_slots,U arrays,U other_files,Census& c){
  ParallelControls pc{};
  if(!parallel_route_controls(pc))return false;
  if(pc.lookahead){
#ifdef PFP_PAGED_ROUTE_DIRECTORY
   if(construction && construction->wave_mode()){
    PagedWaveBackend ws(*this,*construction,team);
    refine_lookahead_impl(writer,target,by_slots,arrays,other_files,c,ws,pc);
    return true;
   }
#endif
   FlatPipelineBackend<WaveNode> ws(*this,team);
   refine_lookahead_impl(writer,target,by_slots,arrays,other_files,c,ws,pc);
   return true;
  }
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(construction && construction->wave_mode()){
   PagedWaveBackend ws(*this,*construction,team);
   refine_parallel_impl(writer,target,by_slots,arrays,other_files,c,ws,pc);
   return true;
  }
#endif
  FlatPipelineBackend<Band> ws(*this,team);
  refine_parallel_impl(writer,target,by_slots,arrays,other_files,c,ws,pc);
  return true;
 }
#endif
#ifdef PFP_PAGED_ROUTE_DIRECTORY
 // W24 private construction paging: exact serial refinement over the
 // page-backed band/layout input and output stores and a paged DFS frontier.
 // Only one split's children/dest/histogram stay in the declared bounded
 // working buffer; the transient root/frontier/leaf metadata never occupies
 // flat vectors during refinement.
 void refine_paged(int& writer,U target,bool by_slots,U arrays,U other_files,Census& c,
                   paged::PagedConstructionRoute& store,U page_window_bytes,U work_bytes){
  static_assert(DIGITS==paged::CONS_DIGIT_BUCKETS,"construction page digit buckets");
  PostingSpace space;c.peak_wire=std::max(c.peak_wire,wire);
  auto weight=[&](Load z){return by_slots?z.d:z.rows;};
  std::vector<Band> children;children.reserve(DIGITS);
  std::vector<Layout> dest,src(team),input_layouts(team);dest.reserve(DIGITS*size_t(team));
  std::vector<std::array<Load,DIGITS>> hist(team);
  auto finish=[&](const Band& b,const Layout* s){store.append_output_group(b,s);};
  for(U i=0;i<store.input_bands();++i){
   Band root;store.input_group(i,root,input_layouts.data());
   if(weight(root.load)<=target){finish(root,input_layouts.data());continue;}
   store.frontier_push_group(root,input_layouts.data());
   while(store.frontier_size()){
    Band parent;store.frontier_pop_group(parent,src.data());
    ++c.refine_steps;
    if(weight(parent.load)<=target){finish(parent,src.data());continue;}
    ++c.refine_parents;
    const unsigned previous=parent.width;
    need(parent.hi-parent.lo==unit(local_width(previous)),"over-target range is not one radix prefix");
    if(parent.depth<previous || previous==UINT_MAX){
     bool equal=parent.depth<previous; // END is followed by implicit zeros forever.
     if(!equal){ // At the journal limit distinguish exhausted keys from a real unexamined tail.
      equal=true;for(int lane=0;lane<team && equal;++lane){auto& s=stripe[lane];decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){
       auto [r,off]=pages.locate(s.base*PAGE+rel);if(v.word(r).len-off>previous)equal=false;});}}
     std::fprintf(stderr,"PFP_RADIX_NOTE w=%u word=%u lo=%" PRIu64 " hi=%" PRIu64 " bucket=%" PRIu64 " target=%" PRIu64 " action=keep_whole reason=%s\n",
      previous,word_number(previous),parent.lo,parent.hi,weight(parent.load),target,equal?"identical_complete_finite_keys resolution=successor_rank":"representation_limit unexamined_digits=1 limit=journal_unsigned_depth");
     ++c.refine_keep;c.max_bucket=std::max(c.max_bucket,weight(parent.load));finish(parent,src.data());continue;
    }
    unsigned width=previous+1,local=local_width(width);c.width=std::max(c.width,width);
    auto scan=[&](int lane,auto visit){auto& s=stripe[lane];decode(writer,src[lane],s.pages*PAGE,stop,[&](U rel){
     auto [rank,off]=pages.locate(s.base*PAGE+rel);auto w=v.word(rank);visit(rel,rank,digit(text+w.p,w.len,off,previous),w.p+off);});};
    double t=omp_get_wtime();for(auto& h:hist)h.fill(Load{});U bytes=0,witness=UINT64_MAX;
#pragma omp parallel for num_threads(team) reduction(+:bytes) reduction(min:witness)
    for(int lane=0;lane<team;++lane){scan(lane,[&](U,U r,unsigned d,U pos){auto& z=hist[lane][d];++z.d;z.rows+=v.after_head(r)-r;bytes+=d!=0;
      if(local==1)witness=std::min(witness,pos);});}
    c.seconds+=omp_get_wtime()-t;c.bytes+=bytes;c.visits+=parent.load.d;
    for(int lane=0;lane<team;++lane)c.posting_read+=8*(src[lane].fmt.low+src[lane].used_high);
    U base=local==1?0:parent.lo,prefix_at=local==1?witness:parent.prefix_at;
    children.clear();std::array<unsigned,DIGITS> child{};Load total;--c.buckets;U max_child=0;
    for(unsigned d=0;d<DIGITS;++d){Load z;for(auto& h:hist){z.d+=h[d].d;z.rows+=h[d].rows;}if(!z.d)continue;
     add_prefix(children,base+U(d)*unit(local),width,z,target,by_slots,prefix_at);child[d]=children.size()-1;
     total.d+=z.d;total.rows+=z.rows;++c.buckets;max_child=std::max(max_child,weight(z));if(weight(z)<=target)c.max_bucket=std::max(c.max_bucket,weight(z));}
    need(total.d==parent.load.d && total.rows==parent.load.rows,"radix child coverage");
    if(local==1){c.multiword_buckets+=previous==WORD_DIGITS;
     std::fprintf(stderr,"PFP_RADIX_EXTEND w=%u word=%u next_word=%u bucket=%" PRIu64 " target=%" PRIu64 " max_child=%" PRIu64 " child_ranges=%zu\n",
      previous,word_number(previous),word_number(width),weight(parent.load),target,max_child,children.size());}
    dest.assign(children.size()*size_t(team),Layout{});
    if(children.size()==1){++c.refine_unary;std::copy(src.begin(),src.end(),dest.begin());}else{
     ++c.refine_splits;c.refine_write_offsets+=total.d;
     double tsp=omp_get_wtime();
     for(int lane=0;lane<team;++lane)for(unsigned d=0;d<DIGITS;++d){auto& z=dest[size_t(child[d])*team+lane];z.count+=hist[lane][d].d;z.rows+=hist[lane][d].rows;}
     for(U j=0;j<children.size();++j)for(int lane=0;lane<team;++lane){auto& z=dest[size_t(j)*team+lane];space.place(z,stripe[lane].pages*PAGE,wire);}
     c.space_seconds+=omp_get_wtime()-tsp;
     need(wire<=INT64_MAX && (by_slots || Big(other_files)+wire<=2*Big(n)),"refined posting scratch extent");
     if(resident.charge(wire)>resident.limit)resident.spill(writer);
     c.peak_wire=std::max(c.peak_wire,wire);need(!ftruncate(writer,off_t(wire)),"extend refined posting payload");
     U hist_bytes=team*DIGITS*sizeof(Load),extent_map_bytes=space.free.size()*64;
     Big fixed=Big(route_base(pages.count))+hist_bytes+extent_map_bytes+page_window_bytes+work_bytes;
     record_rows_floor(0,0,hist_bytes,extent_map_bytes,arrays,page_window_bytes,work_bytes);
     double tenc=omp_get_wtime();
     encode_stripes(writer,children.size(),fixed,arrays,by_slots?Big(INT64_MAX):2*Big(n)-other_files,c.peak_wire,[&](int lane,auto& enc,auto& sink){scan(lane,[&](U rel,U,unsigned d,U){U j=child[d];enc[j].put_sink(sink,dest[size_t(j)*team+lane],stripe[lane].pages*PAGE,rel,stop);});
      for(U j=0;j<children.size();++j)enc[j].finish_sink(sink,dest[size_t(j)*team+lane]);});
     c.encode_seconds+=omp_get_wtime()-tenc;
     double tsr=omp_get_wtime();
     for(int lane=0;lane<team;++lane)space.release(src[lane].low_at,src[lane].end(),wire);
     c.space_seconds+=omp_get_wtime()-tsr;
    }
    for(U j=children.size();j--;)store.frontier_push_group(children[j],dest.data()+size_t(j)*team);
   }
  }
  store.finalize_output();
  need(!ftruncate(writer,off_t(wire)),"trim retired radix postings");
 }
#endif
 void build(const char* newfile,U target,U arrays,U other_files,const Disjoint* disjoint=nullptr){
  stop.check();need(target && (disjoint ? disjoint->posting_cap && disjoint->slots : other_files>=8*m && Big(other_files)<=2*Big(n)),"route target/other scratch");
  double t=omp_get_wtime();
  constexpr bool sparse=requires{ ViewT::sparse_rank_pages; };
  std::vector<RootCounts> counts(team);stripe.resize(team);
  std::vector<U> head_counts(sparse?size_t(team):size_t(0),0),head_base(sparse?size_t(team):size_t(0),0);
  auto view_heads_census=[&](){
#pragma omp parallel num_threads(team)
   {int lane=omp_get_thread_num();need(omp_get_num_threads()==team,"route team");auto& s=stripe[lane];s.lo=rawview::cut(m,lane,team);s.hi=rawview::cut(m,lane+1,team);s.pages=sparse?0:s.hi-s.lo;
    auto& c=counts[lane];U hc=0;
    heads(s,[&](U r,auto w,U owned){U freq=v.after_head(r)-r;if(sparse){++hc;s.pages+=1+(owned-1)/PAGE;}else s.pages+=(owned-1)/PAGE;s.longest=std::max(s.longest,owned);
     offsets(w,owned,[&](U,unsigned key){++s.counted;auto& z=c.add(key);++z.d;z.rows+=freq;});});
    if(sparse)head_counts[size_t(lane)]=hc;}
  };
  bool dictionary_census_used=false;
  if constexpr (requires(const ViewT& vv){ vv.dictionary_available(); }) {
   if (!sparse && v.dictionary_available()) {
    dictionary_census_used=true;
    const U types=v.dictionary_types();
    std::vector<U> type_begin(static_cast<size_t>(team)+1,0);
    // The stripe thresholds cut(m,lane,team) fall on cumulative frequencies in
    // lexical ID order. Sum per-chunk frequencies in parallel, then let each
    // chunk scan its own types once to place every threshold it contains.
    {
     const int chunks=std::max(1,team);
     const U per=divup(types,U(chunks));
     std::vector<U> chunk_sum(U(chunks),0),prefix(U(chunks)+1,0);
     #pragma omp parallel for schedule(static) num_threads(team)
     for(int c=0;c<chunks;++c){
      U lo=U(c)*per,hi=std::min(types,lo+per),sum=0;
      for(U t=lo;t<hi;++t)sum+=v.dictionary_frequency(t);
      chunk_sum[U(c)]=sum;
     }
     for(int c=0;c<chunks;++c)prefix[U(c)+1]=prefix[U(c)]+chunk_sum[U(c)];
     need(prefix[U(chunks)]==m,"dictionary root census frequency coverage");
     type_begin[U(team)]=types;
     #pragma omp parallel num_threads(team)
     {
      const int c=omp_get_thread_num();need(omp_get_num_threads()==chunks,"route census chunks");
      const U lo=U(c)*per,hi=std::min(types,lo+per);
      int lane=1;while(lane<team && rawview::cut(m,U(lane),team)<=prefix[U(c)])++lane;
      if(lane<team){
       U acc=prefix[U(c)],t=lo;
       for(;lane<team;++lane){
        const U hi_rank=rawview::cut(m,U(lane),team);
        if(hi_rank>prefix[U(c)+1])break;
        while(t<hi && acc<hi_rank){acc+=v.dictionary_frequency(t);++t;}
        type_begin[U(lane)]=t;
       }
      }
     }
    }
#pragma omp parallel num_threads(team)
    {int lane=omp_get_thread_num();need(omp_get_num_threads()==team,"route team");
     auto& s=stripe[lane];auto& c=counts[lane];
     s.lo=rawview::cut(m,lane,team);s.hi=rawview::cut(m,lane+1,team);s.pages=s.hi-s.lo;
     for(U t=type_begin[U(lane)];t<type_begin[U(lane)+1];++t){
      U p,len,owned,freq;v.dictionary_word(t,p,len,owned,freq);
      need(owned && freq,"empty dictionary word");
      s.pages+=(owned-1)/PAGE;s.longest=std::max(s.longest,owned);
      const auto* ptr=text+p;
      for(U o=0;o<owned;++o){++s.counted;auto key=prefix_ordinal(ptr,len,o);auto& z=c.add(key);++z.d;z.rows+=freq;}
     }
    }
   } else view_heads_census();
  } else view_heads_census();
  {U mn=UINT64_MAX,mx=0;for(int lane=0;lane<team;++lane){const U z=stripe[lane].counted;mn=std::min(mn,z);mx=std::max(mx,z);}root_counted_lane_min=mn;root_counted_lane_max=mx;}
  double tc=omp_get_wtime();U page_count=0,total_heads=0;
  for(int lane=0;lane<team;++lane){auto& s=stripe[lane];s.base=page_count;page_count=narrow(Big(page_count)+s.pages);
   if(sparse){head_base[size_t(lane)]=total_heads;total_heads+=head_counts[size_t(lane)];}}
  need(Big(page_count)*PAGE<=UINT64_MAX,"route token extent");
  // Logical source bytes, not mmap faults: every root reads two bytes except
  // the final byte of the unique terminal phrase, whose second digit is END.
  Census census;census.seconds=census.root_s=tc-t;census.bytes=2*v.stats.owned-1;U all=0,mass=0;
  for(unsigned i=0;i<256*DIGITS;++i){Load z;for(int lane=0;lane<team;++lane){auto c=counts[lane].get(i);z.d+=c.d;z.rows+=c.rows;}
   if(!z.d)continue;
   add_prefix(bands,root_key(i),ROOT_WIDTH,z,target,disjoint);++census.buckets;
   U weight=disjoint?z.d:z.rows;if(weight<=target)census.max_bucket=std::max(census.max_bucket,weight);all+=z.d;mass+=z.rows;}
  need(all==v.stats.owned && mass==row_total && !bands.empty(),"route census coverage");
  census.root_buckets=census.buckets;
  bands.shrink_to_fit();
  U nb=bands.size(),ns=nb*team;slices.resize(ns);pages.allocate(page_count,v.scratch_dir);
  if(sparse){pages.base_ranks.assign(size_t(total_heads),0);
#pragma omp parallel num_threads(team)
   for(int lane=0;lane<team;++lane){U j=0;heads(stripe[lane],[&](U r,auto,U){pages.base_ranks[size_t(head_base[size_t(lane)]+j++)]=r;});
    need(j==head_counts[size_t(lane)],"local head page coverage");}}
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
  census.root_plan_s=tp-tc;
#ifdef PFP_PARALLEL_ROUTE_REFINE
  // Per-leading-byte band ranges narrow the root encode binary search: all
  // root keys in a leading byte are contiguous and occupy a small band slice.
  std::array<U,256> root_start{},root_stop{};
  {U j=0;for(unsigned c=0;c<256;++c){
    const U first=root_key(c*DIGITS),last=root_key(c*DIGITS+DIGITS-1);
    while(j<nb && bands[j].hi<=first)++j;
    root_start[c]=j;
    U e=j;while(e<nb && bands[e].hi<=last)++e;
    root_stop[c]=std::min<U>(nb,e+1);}}
  const Big root_fixed=fixed+2*256*sizeof(U);
#else
  const Big root_fixed=fixed;
#endif
  double tenroot=omp_get_wtime();
  const double cpuroot=process_cpu_seconds();
  encode_stripes(writer,nb,root_fixed,arrays,disjoint?Big(INT64_MAX):2*Big(n)-other_files,census.peak_wire,[&](int lane,auto& enc,auto& sink){auto& s=stripe[lane];U extra=0,jh=0;
   heads(s,[&](U r,auto w,U owned){U page=sparse?s.base+jh+extra:s.base+(r-1-s.lo)+extra;if(sparse)++jh;U more=(owned-1)/PAGE;pages.extras(page+1,more,stop);extra+=more;
    U rel=PAGE*(page-s.base);offsets(w,owned,[&](U off,unsigned key){++s.routed;
#ifdef PFP_PARALLEL_ROUTE_REFINE
     const U k=root_key(key);const unsigned c=key/DIGITS;
     U b=std::lower_bound(bands.begin()+root_start[c],bands.begin()+root_stop[c],k,[](const Band& z,U q){return z.hi<=q;})-bands.begin();
#else
     U b=std::lower_bound(bands.begin(),bands.end(),root_key(key),[](const Band& z,U q){return z.hi<=q;})-bands.begin();
#endif
     enc[b].put_sink(sink,slices[b*team+lane],s.pages*PAGE,rel+off,stop);});});
   if(sparse)need(jh==head_counts[size_t(lane)] && jh+extra==s.pages,"stripe local page total");
   else need(s.hi-s.lo+extra==s.pages,"stripe extra-page total");
   for(U b=0;b<nb;++b)enc[b].finish_sink(sink,slices[b*team+lane]);});
  census.root_encode_s=omp_get_wtime()-tenroot;
  root_encode_cpu_s=process_cpu_seconds()-cpuroot;
  root_encode_lanes=encode_lanes_last;root_encode_enc_type=encode_type_last;root_encode_map=encode_map_last;
  {U mn=UINT64_MAX,mx=0;for(int lane=0;lane<team;++lane){const U z=stripe[lane].routed;mn=std::min(mn,z);mx=std::max(mx,z);}root_routed_lane_min=mn;root_routed_lane_max=mx;}
  pages.finish(m,stop);if(v.scratch_dir){pages.flags_mem.advise(MADV_RANDOM);pages.dir_mem.advise(MADV_RANDOM);}
  double tref=omp_get_wtime();
  bool used_construction=false;
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(disjoint && paged::paged_route_directory_enabled()){
#ifdef PFP_PARALLEL_ROUTE_REFINE
   ParallelControls pc{};
   const bool parallel_wave=parallel_route_controls(pc);
#else
   const bool parallel_wave=false;
#endif
   paged::ConstructionConfig ccfg=paged::construction_config();
   ccfg.wave_mode=parallel_wave;
#ifdef PFP_PARALLEL_ROUTE_REFINE
   ccfg.max_children=parallel_wave?(pc.lookahead?pc.lookBins:U(DIGITS)):U(DIGITS);
#endif
   std::string cdir=payload;
   const auto cslash=cdir.rfind('/');
   const std::string cprefix=cslash==std::string::npos?std::string():(cslash?cdir.substr(0,cslash+1):std::string("/"));
   const std::string ctmpl=cprefix+".route-cons-XXXXXX";
   construction=paged::PagedConstructionRoute::create_scratch(ctmpl.c_str(),bands,slices,U(team),ccfg);
   const U cwin=construction->window_credit_bytes(),cwork=construction->work_credit_bytes();
   std::vector<Band>().swap(bands);std::vector<Layout>().swap(slices);
#ifdef PFP_PARALLEL_ROUTE_REFINE
   if(parallel_wave){
    if(pc.lookahead){
     PagedWaveBackend ws(*this,*construction,team);
     refine_lookahead_impl(writer,target,disjoint,arrays,other_files,census,ws,pc);
    }else{
     PagedWaveBackend ws(*this,*construction,team);
     refine_parallel_impl(writer,target,disjoint,arrays,other_files,census,ws,pc);
    }
   }else
#endif
   refine_paged(writer,target,disjoint,arrays,other_files,census,*construction,cwin,cwork);
   used_construction=true;
  }
#endif
  if(!used_construction)refine(writer,target,disjoint,arrays,other_files,census);
  census.refine_s=omp_get_wtime()-tref;
  const size_t range_count=
#ifdef PFP_PAGED_ROUTE_DIRECTORY
   construction?size_t(construction->output_bands()):
#endif
   bands.size();
  if(disjoint && census.peak_wire>disjoint->posting_cap)std::fprintf(stderr,"PFP_POSTING_NOTE peak=%" PRIu64 " posting_cap=%" PRIu64 "\n",census.peak_wire,disjoint->posting_cap);
  std::fprintf(stderr,"PFP_RADIX w=%u buckets=%" PRIu64 " ranges=%zu max_bucket=%" PRIu64 " depth_passes=%u grant=%" PRIu64 " dictionary=%" PRIu64 " census_bytes=%" PRIu64 " census_s=%.6f refined_offsets=%" PRIu64 " census_posting_bytes=%" PRIu64 " posting_extent=%" PRIu64 " posting_peak=%" PRIu64 " source=%s root_offsets=%" PRIu64 " root_census_s=%.6f census_unit=logical_key_bytes max_depth_used=%u multiword_buckets=%" PRIu64 " target=%" PRIu64 "\n",
   census.width,census.buckets,range_count,census.max_bucket,census.width-1,arrays,v.stats.groups,census.bytes,census.seconds,census.visits,census.posting_read,wire,census.peak_wire,dictionary_census_used?"dictionary_typemeta":"rank_view_heads",v.stats.owned,census.root_s,census.width,census.multiword_buckets,target);
  const double decode_s = census.seconds > census.root_s ? census.seconds - census.root_s : 0;
  root_census_s=census.root_s;root_plan_s=census.root_plan_s;root_encode_s=census.root_encode_s;
  refine_s=census.refine_s;refine_decode_s=decode_s;refine_encode_s=census.encode_seconds;refine_space_s=census.space_seconds;
  refine_parents=census.refine_parents;refine_steps=census.refine_steps;refine_splits=census.refine_splits;
  refine_unary=census.refine_unary;refine_keep=census.refine_keep;refine_write_offsets=census.refine_write_offsets;
  root_buckets=census.root_buckets;final_bands=U(range_count);max_depth_used=census.width;
  refined_offsets=census.visits;root_offsets=v.stats.owned;census_bytes=census.bytes;posting_read=census.posting_read;
  posting_extent=wire;posting_peak=census.peak_wire;
  {const rawview::ProcIo io=rawview::proc_io();const rawview::ProcMem mem=rawview::proc_mem();
   std::fprintf(stderr,"PFP_RADIX_PHASES root_census_s=%.6f root_plan_s=%.6f root_encode_s=%.6f refine_s=%.6f refine_decode_s=%.6f refine_encode_s=%.6f refine_space_s=%.6f refine_parents=%llu refine_steps=%llu refine_splits=%llu refine_unary=%llu refine_keep=%llu refine_write_offsets=%llu root_buckets=%llu final_bands=%zu max_depth=%u refined_offsets=%llu root_offsets=%llu census_bytes=%llu posting_read_bytes=%llu posting_extent=%llu posting_peak=%llu rchar=%llu wchar=%llu syscr=%llu syscw=%llu read_bytes=%llu write_bytes=%llu minflt=%llu majflt=%llu inblock=%llu oublock=%llu maxrss_kib=%llu pss_anon_kib=%llu pss_file_kib=%llu rss_kib=%llu vm_hwm_kib=%llu\n",
    census.root_s,census.root_plan_s,census.root_encode_s,census.refine_s,decode_s,census.encode_seconds,census.space_seconds,
    (unsigned long long)census.refine_parents,(unsigned long long)census.refine_steps,(unsigned long long)census.refine_splits,
    (unsigned long long)census.refine_unary,(unsigned long long)census.refine_keep,(unsigned long long)census.refine_write_offsets,
    (unsigned long long)census.root_buckets,range_count,census.width,(unsigned long long)census.visits,(unsigned long long)v.stats.owned,
    (unsigned long long)census.bytes,(unsigned long long)census.posting_read,(unsigned long long)wire,(unsigned long long)census.peak_wire,
    (unsigned long long)io.rchar,(unsigned long long)io.wchar,(unsigned long long)io.syscr,(unsigned long long)io.syscw,
    (unsigned long long)io.read_bytes,(unsigned long long)io.write_bytes,(unsigned long long)io.minflt,(unsigned long long)io.majflt,
    (unsigned long long)io.inblock,(unsigned long long)io.oublock,(unsigned long long)io.maxrss_kib,(unsigned long long)mem.pss_anon,
    (unsigned long long)mem.pss_file,(unsigned long long)mem.rss,(unsigned long long)mem.vm_hwm);}
  {const double dec_w=decode_s,enc_w=census.encode_seconds;
   std::fprintf(stderr,"PFP_ROUTE_OCCUPANCY team=%d root_encode_lanes=%d root_encode_enc_type=%u root_encode_cpu_s=%.6f root_encode_wall_s=%.6f root_encode_avg_cores=%.2f root_counted_lane_min=%llu root_counted_lane_max=%llu root_routed_lane_min=%llu root_routed_lane_max=%llu refine_decode_cpu_s=%.6f refine_decode_wall_s=%.6f refine_decode_avg_cores=%.2f refine_encode_cpu_s=%.6f refine_encode_wall_s=%.6f refine_encode_avg_cores=%.2f refine_witness_s=%.6f refine_witness_cpu_s=%.6f refine_encode_batches=%llu refine_encode_threads_min=%llu refine_waves_min=%llu refine_waves_singletons=%llu refine_encode_direct=%llu refine_decode_chunk_passes=%llu refine_decode_chunk_tasks=%llu refine_encode_stage_batches=%llu refine_encode_stage_out_peak=%llu root_encode_map=%u refine_encode_map_batches=%llu refine_encode_map_out_peak=%llu\n",
    team,root_encode_lanes,root_encode_enc_type,root_encode_cpu_s,census.root_encode_s,
    census.root_encode_s>0?root_encode_cpu_s/census.root_encode_s:0.0,
    (unsigned long long)root_counted_lane_min,(unsigned long long)root_counted_lane_max,
    (unsigned long long)root_routed_lane_min,(unsigned long long)root_routed_lane_max,
    census.decode_cpu,dec_w,dec_w>0?census.decode_cpu/dec_w:0.0,
    census.encode_cpu,enc_w,enc_w>0?census.encode_cpu/enc_w:0.0,
    census.witness_s,census.witness_cpu,(unsigned long long)census.encode_batches,
    (unsigned long long)(census.encode_threads_min==UINT64_MAX?0:census.encode_threads_min),
    (unsigned long long)(census.wave_min==UINT64_MAX?0:census.wave_min),
    (unsigned long long)census.wave_singletons,(unsigned long long)census.encode_direct,
    (unsigned long long)census.decode_chunk_passes,(unsigned long long)census.decode_chunk_tasks,
    (unsigned long long)census.encode_stage_batches,(unsigned long long)census.encode_stage_out_peak,
    root_encode_map,(unsigned long long)census.encode_map_batches,(unsigned long long)census.encode_map_out_peak);}
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(construction){
   std::vector<Layout> snap;snap.resize(size_t(team));
   for(U b=0;b<construction->output_bands();++b){construction->copy_output_layouts(b,snap.data());
    for(int lane=0;lane<team;++lane){const Layout& s=snap[size_t(lane)];transferred+=8*(s.fmt.low+s.used_high);}}
  }else
#endif
  for(const auto& s:slices)transferred+=8*(s.fmt.low+s.used_high);
  double te=omp_get_wtime();stop.check();
  if(disjoint){fd=writer;census_s=tc-t;plan_s=tp-tc;encode_s=te-tp;
#ifdef PFP_PAGED_ROUTE_DIRECTORY
   if(paged::paged_route_directory_enabled())publish_paged_directory(payload);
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
 template<class Visit>void visit(U b,Visit action)const{need(b>=active_lo && b<active_hi && b<band_count() && fd>=0,"route band bounds");stop.check();
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(directory){thread_local std::vector<Layout> snapshot;snapshot.resize(size_t(team));
   directory->copy_layouts(b,snapshot.data());
   for(int lane=0;lane<team;++lane){const Layout& s=snapshot[size_t(lane)];auto& span=stripe[lane];
    decode(fd,s,span.pages*PAGE,stop,[&](U rel){U token=span.base*PAGE+rel;auto [rank,off]=pages.locate(token);
     need(rank>span.lo && rank<=span.hi && v.is_head(rank),"posting does not name a head");action(rank,off,token);});}return;}
#endif
  for(int lane=0;lane<team;++lane){auto& s=slices[b*team+lane];auto& span=stripe[lane];
   decode(fd,s,span.pages*PAGE,stop,[&](U rel){U token=span.base*PAGE+rel;auto [rank,off]=pages.locate(token);
    need(rank>span.lo && rank<=span.hi && v.is_head(rank),"posting does not name a head");action(rank,off,token);});}}
};
using Route = BasicRoute<rawview::View>;
}
