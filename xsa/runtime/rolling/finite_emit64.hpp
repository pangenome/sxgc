#pragma once
#include "finite_emit_refine.hpp"
#include "finite_tile_pipe64.hpp"
#include "finite_cache_order64.hpp"
#include <cstdio>
#include <cstdlib>
#include <atomic>
#include <bit>
#include <functional>
#include <memory>
#include <mutex>
namespace finiteemit {
// One arena record: the representative's first bytes past the band's known
// prefix (big-endian, zero-padded) and the packed dictionary code. Sixteen
// bytes is what the row planner already reserves per descriptor slot.
struct Slot {U k1,k2,code;};   // 24 bytes: 16 representative key bytes + the code
// W89: exact key metadata carried in the free code bits above the packed value
// (bits payload..payload+5 when payload <= 50; bits 56..63 stay the cached
// symbol byte).  rest = min(key.len-known, 16), terminal = key.terminal.  It
// lets the grid and expansion decide equal-key grouping and consecutive-key
// LCP without re-resolving the word span when the first 16 bytes settle it.
static constexpr U KEY_META_MAX_PAYLOAD = 50;
static inline bool key_meta_available(U payload){return payload<=KEY_META_MAX_PAYLOAD;}
static inline void set_key_meta(Slot& s,U payload,U rest,bool terminal) {
 const U bits=(rest&31u)|(terminal?32u:0u);s.code|=bits<<payload;
}
static inline U slot_key_rest(const Slot& s,U payload){return (s.code>>payload)&31u;}
static inline bool slot_key_terminal(const Slot& s,U payload){return ((s.code>>(payload+5))&1u)!=0;}
static inline U slot_key_diff(const Slot& a,const Slot& b){
 if(a.k1!=b.k1)return U(std::countl_zero(a.k1^b.k1))/8;
 if(a.k2!=b.k2)return 8+U(std::countl_zero(a.k2^b.k2))/8;
 return 16;
}
// Full key comparison from the 16 stored bytes and the exact short-length
// metadata.  Returns -1/0/1, or 2 when both spans extend past known+16 and
// the caller must compare the live spans.
static inline int slot_cmp_known(const Slot& a,const Slot& b,U payload){
 const U ra=slot_key_rest(a,payload),rb=slot_key_rest(b,payload);
 const U diff=slot_key_diff(a,b),minr=std::min(ra,rb);
 if(diff<minr)return (a.k1<b.k1||(a.k1==b.k1&&a.k2<b.k2))?-1:1;
 if(ra<16&&rb<16){
  if(ra!=rb)return ra<rb?-1:1;
  const bool ta=slot_key_terminal(a,payload),tb=slot_key_terminal(b,payload);
  return ta==tb?0:(ta?1:-1);
 }
 if(ra==16&&rb==16)return 2;
 return ra<16?-1:1;
}
// Exact seam LCP of sorted consecutive keys a<b when the stored bytes decide
// it.  False means the live spans (and their assertions) must run.
static inline bool slot_seam_known(const Slot& a,const Slot& b,U known,U payload,U& h){
 const U ra=slot_key_rest(a,payload),rb=slot_key_rest(b,payload);
 const U diff=slot_key_diff(a,b),minr=std::min(ra,rb);
 if(diff<minr){h=known+diff;return true;}
 if(ra<16&&rb==16){
  if(!slot_key_terminal(a,payload))return false;
  h=known+ra;return true;
 }
 if(ra<16&&rb<16&&ra<rb){
  if(!slot_key_terminal(a,payload))return false;
  h=known+ra;return true;
 }
 return false;
}
// Raw uninitialized slot storage: reserving a lane arena must not touch every
// page of the grant when only a batch prefix is live.  order() writes [0,d)
// before any reader or sorter sees the arena.
struct SlotArena {
 std::unique_ptr<Slot[]> p; U n=0;
 SlotArena()=default;
 void resize(U count){if(count<=n)return;p=std::make_unique_for_overwrite<Slot[]>(count);n=count;}
 U size()const{return n;}
 Slot* data(){return p.get();}
 const Slot* data()const{return p.get();}
 Slot& operator[](U i){return p[i];}
 const Slot& operator[](U i)const{return p[i];}
};
// W115: operator-approved bounded 1-bit-per-slot exact key-group marker
// (gates/receipts/pfp-scale/bounded_credit_approval_w114.json).  Bit i of a
// marker view is 1 iff sorted slot i begins a new exact key group (its key
// differs from slot i-1, or it is the first slot of the job/tile).  The array
// is indexed by the same slot offset as the slot array it describes and is
// charged as its own unit: 1 bit per pooled slot, whole-pool cap 707,355,168 B
// (5,658,841,344 slots) and per-lane cap 2,763,107 B (22,104,849 slots, inside
// the declared 8 MiB LANE_MARGIN).  Exceeding either cap refuses by name.
static constexpr U GROUP_MARKER_BITS_PER_SLOT=1;
static constexpr U GROUP_MARKER_MAX_SLOTS_PER_LANE=22104849ULL;
static constexpr U GROUP_MARKER_MAX_BYTES_PER_LANE=2763107ULL;
static constexpr U GROUP_MARKER_MAX_SLOTS_POOL=5658841344ULL;
static constexpr U GROUP_MARKER_MAX_BYTES_POOL=707355168ULL;
static_assert((GROUP_MARKER_MAX_SLOTS_PER_LANE+7)/8==GROUP_MARKER_MAX_BYTES_PER_LANE,"key-group marker per-lane cap");
static_assert(GROUP_MARKER_MAX_SLOTS_POOL/8==GROUP_MARKER_MAX_BYTES_POOL,"key-group marker pool cap");
static_assert(GROUP_MARKER_MAX_SLOTS_POOL==256ULL*GROUP_MARKER_MAX_SLOTS_PER_LANE,"key-group marker cap ratio");
static_assert(GROUP_MARKER_MAX_BYTES_PER_LANE<=(8u<<20),"key-group marker fits the declared 8 MiB lane margin");
static inline U group_marker_bytes_lane(U slots){return (std::min<U>(slots,GROUP_MARKER_MAX_SLOTS_PER_LANE)+7)/8;}
static inline U group_marker_bytes_pool(U slots){return (slots+7)/8;}
[[noreturn]] inline void marker_refuse(const char* term,U want,U cap){
 std::fprintf(stderr,"KEY_GROUP_MARKER_REFUSED term=%s want=%" PRIu64 " cap=%" PRIu64 "\n",term,want,cap);
 rawview::refuse("key-group marker credit cap");}
struct MarkerCredit {
 inline static std::atomic<U> live_bytes{0};
 inline static std::atomic<U> peak_bytes{0};
 inline static std::atomic<U> lane_buffers{0};
 inline static std::atomic<U> pool_buffers{0};
 inline static std::atomic<U> alloc_calls{0};
 inline static std::atomic<U> marker_groups{0};
 inline static std::atomic<U> boundary_steps_replaced{0};
 inline static std::atomic<U> seam_fast_jumps{0};
 static void note_boundary(U groups,U steps){marker_groups.fetch_add(groups,std::memory_order_relaxed);
  boundary_steps_replaced.fetch_add(steps,std::memory_order_relaxed);}
 static void note_seam_fast(U n){seam_fast_jumps.fetch_add(n,std::memory_order_relaxed);}
 static void acquire(U bytes,bool pool){
  const U live=live_bytes.fetch_add(bytes,std::memory_order_relaxed)+bytes;
  if(live>GROUP_MARKER_MAX_BYTES_POOL){live_bytes.fetch_sub(bytes,std::memory_order_relaxed);
   marker_refuse("whole_pool_bytes",live,GROUP_MARKER_MAX_BYTES_POOL);}
  alloc_calls.fetch_add(1,std::memory_order_relaxed);
  U peak=peak_bytes.load(std::memory_order_relaxed);
  while(live>peak && !peak_bytes.compare_exchange_weak(peak,live,std::memory_order_relaxed)){}
  (pool?pool_buffers:lane_buffers).fetch_add(1,std::memory_order_relaxed);}
 static void release(U bytes,bool pool){
  live_bytes.fetch_sub(bytes,std::memory_order_relaxed);
  (pool?pool_buffers:lane_buffers).fetch_sub(1,std::memory_order_relaxed);}
 static void report(const char* tag){
  std::fprintf(stderr,"KEY_GROUP_MARKER tag=%s lane_buffers=%llu pool_buffers=%llu live_bytes=%llu peak_bytes=%llu alloc_calls=%llu marker_groups=%llu boundary_steps_replaced=%llu seam_fast_jumps=%llu cap_per_lane_bytes=%llu cap_pool_bytes=%llu cap_per_lane_slots=%llu cap_pool_slots=%llu bits_per_slot=%llu\n",
   tag,(unsigned long long)lane_buffers.load(std::memory_order_relaxed),
   (unsigned long long)pool_buffers.load(std::memory_order_relaxed),
   (unsigned long long)live_bytes.load(std::memory_order_relaxed),
   (unsigned long long)peak_bytes.load(std::memory_order_relaxed),
   (unsigned long long)alloc_calls.load(std::memory_order_relaxed),
   (unsigned long long)marker_groups.load(std::memory_order_relaxed),
   (unsigned long long)boundary_steps_replaced.load(std::memory_order_relaxed),
   (unsigned long long)seam_fast_jumps.load(std::memory_order_relaxed),
   (unsigned long long)GROUP_MARKER_MAX_BYTES_PER_LANE,
   (unsigned long long)GROUP_MARKER_MAX_BYTES_POOL,
   (unsigned long long)GROUP_MARKER_MAX_SLOTS_PER_LANE,
   (unsigned long long)GROUP_MARKER_MAX_SLOTS_POOL,
   (unsigned long long)GROUP_MARKER_BITS_PER_SLOT);}
};
struct GroupMarker {
 uint8_t* bits=nullptr;U bit_base=0,bit_len=0,cap_bits=0;
 bool enabled()const{return bits!=nullptr;}
 void check()const{rawview::need(bits!=nullptr && bit_base<=cap_bits && bit_len<=cap_bits-bit_base,"key-group marker slot extent");}
 static uint8_t span_mask(unsigned lo,unsigned hi){return uint8_t(((1u<<(hi-lo))-1u)<<lo);}
 // Clear every bit of this view.  Whole bytes owned by the view are written
 // directly; edge bytes that can be shared with an adjacent job block use
 // atomic masked RMW because ordering lanes hold adjacent pool blocks.
 void clear()const{
  check();if(!bit_len)return;
  const U lo=bit_base,hi=bit_base+bit_len;
  const U b0=lo>>3,b1=(hi-1)>>3;
  auto edge=[&](U b,uint8_t mask){uint8_t* p=bits+b;
   uint8_t old=__atomic_load_n(p,__ATOMIC_RELAXED),want;
   do{want=uint8_t(old&~mask);}while(!__atomic_compare_exchange_n(p,&old,want,true,__ATOMIC_RELAXED,__ATOMIC_RELAXED));};
  if(b0==b1){const unsigned lob=unsigned(lo&7),hib=unsigned((hi-1)&7)+1;const uint8_t m=span_mask(lob,hib);
   if(lob==0&&hib==8)bits[b0]=0;else edge(b0,m);return;}
  if((lo&7)==0)bits[b0]=0;else edge(b0,span_mask(unsigned(lo&7),8));
  if(b0+1<b1)std::memset(bits+b0+1,0,size_t(b1-b0-1));
  const unsigned hb=unsigned(hi&7);
  if(hb==0)bits[b1]=0;else edge(b1,span_mask(0,hb));}
 void set_start(U i)const{
  rawview::need(i<bit_len,"key-group marker start extent");
  const U bit=bit_base+i,b=bit>>3;const uint8_t m=uint8_t(1u<<(bit&7));
  if((b<<3)>=bit_base && ((b+1)<<3)<=bit_base+bit_len)bits[b]|=m;
  else __atomic_fetch_or(bits+b,m,__ATOMIC_RELAXED);}
 bool group_start(U i)const{
  rawview::need(i<bit_len,"key-group marker read extent");
  const U bit=bit_base+i;return (bits[bit>>3]>>(bit&7))&1u;}
 // First group start in [from,bit_len), or bit_len when the suffix is one group.
 U next_start(U from)const{
  rawview::need(from<=bit_len,"key-group marker scan extent");
  const U lo=bit_base+from,hi=bit_base+bit_len;
  if(lo>=hi)return bit_len;
  U b=lo>>3,last=(hi-1)>>3;
  uint8_t v=uint8_t(bits[b]&uint8_t(0xFFu<<(lo&7)));
  if(b==last){const unsigned hb=unsigned(hi&7);if(hb)v&=uint8_t((1u<<hb)-1u);
   return v?((b<<3)+unsigned(std::countr_zero(unsigned(v)))-bit_base):bit_len;}
  if(v)return (b<<3)+unsigned(std::countr_zero(unsigned(v)))-bit_base;
  for(++b;b<last;++b){v=bits[b];if(v)return (b<<3)+unsigned(std::countr_zero(unsigned(v)))-bit_base;}
  v=bits[last];const unsigned hb=unsigned(hi&7);if(hb)v&=uint8_t((1u<<hb)-1u);
  return v?((last<<3)+unsigned(std::countr_zero(unsigned(v)))-bit_base):bit_len;}
};
struct MarkerBuffer {
 std::unique_ptr<uint8_t[]> data;U cap_bits=0,alloc_bytes=0;bool pool_credit=false;
 MarkerBuffer()=default;
 MarkerBuffer(const MarkerBuffer&)=delete;
 MarkerBuffer& operator=(const MarkerBuffer&)=delete;
 MarkerBuffer(MarkerBuffer&& o)noexcept:data(std::move(o.data)),cap_bits(o.cap_bits),alloc_bytes(o.alloc_bytes),pool_credit(o.pool_credit){o.cap_bits=0;o.alloc_bytes=0;o.pool_credit=false;}
 MarkerBuffer& operator=(MarkerBuffer&& o)noexcept{if(this!=&o){release();data=std::move(o.data);cap_bits=o.cap_bits;alloc_bytes=o.alloc_bytes;pool_credit=o.pool_credit;o.cap_bits=0;o.alloc_bytes=0;o.pool_credit=false;}return *this;}
 ~MarkerBuffer(){release();}
 bool ready()const{return data!=nullptr;}
 void release(){if(alloc_bytes){MarkerCredit::release(alloc_bytes,pool_credit);data.reset();cap_bits=0;alloc_bytes=0;pool_credit=false;}}
 // Per-lane marker: at most the approved 2,763,107 B/22,104,849 bits inside
 // the declared 8 MiB LANE_MARGIN; a slot offset beyond the cap refuses.
 void allocate_lane(U slots){
  if(data)return;
  const U bits=std::min<U>(slots,GROUP_MARKER_MAX_SLOTS_PER_LANE);
  rawview::need(bits>0,"key-group marker lane extent");
  const U bytes=(bits+7)/8;
  if(bytes>GROUP_MARKER_MAX_BYTES_PER_LANE)marker_refuse("per_lane_bytes",bytes,GROUP_MARKER_MAX_BYTES_PER_LANE);
  if(bytes>(8u<<20))marker_refuse("lane_margin_bytes",bytes,8u<<20);
  const U live=MarkerCredit::live_bytes.load(std::memory_order_relaxed);
  if(live>GROUP_MARKER_MAX_BYTES_POOL-bytes)marker_refuse("whole_pool_bytes",live+bytes,GROUP_MARKER_MAX_BYTES_POOL);
  data=std::make_unique_for_overwrite<uint8_t[]>(size_t(bytes));
  cap_bits=bits;alloc_bytes=bytes;pool_credit=false;
  MarkerCredit::acquire(bytes,false);}
 // Shared job-pipeline pool marker: exactly 1 bit per pooled slot.
 void allocate_pool(U slots){
  if(data)return;
  if(!slots || slots>GROUP_MARKER_MAX_SLOTS_POOL)marker_refuse("pool_slots",slots,GROUP_MARKER_MAX_SLOTS_POOL);
  const U bytes=(slots+7)/8;
  if(bytes>GROUP_MARKER_MAX_BYTES_POOL)marker_refuse("pool_bytes",bytes,GROUP_MARKER_MAX_BYTES_POOL);
  const U live=MarkerCredit::live_bytes.load(std::memory_order_relaxed);
  if(live>GROUP_MARKER_MAX_BYTES_POOL-bytes)marker_refuse("whole_pool_bytes",live+bytes,GROUP_MARKER_MAX_BYTES_POOL);
  data=std::make_unique_for_overwrite<uint8_t[]>(size_t(bytes));
  cap_bits=slots;alloc_bytes=bytes;pool_credit=true;
  MarkerCredit::acquire(bytes,true);}
 GroupMarker view(U bit_base,U bit_len)const{
  rawview::need(data!=nullptr && bit_base<=cap_bits && bit_len<=cap_bits-bit_base,"key-group marker view extent");
  return GroupMarker{data.get(),bit_base,bit_len,cap_bits};}
 // Move a held retained range's marker bits down with its slot arena.
 void move_bits_down(U base,U len){
  if(!data||!len||!base)return;
  rawview::need(base<=cap_bits && len<=cap_bits-base,"key-group marker move extent");
  static constexpr U CHUNK_BITS=1u<<16;
  std::vector<uint8_t> tmp(size_t(CHUNK_BITS/8)+2);
  const U alloc=(cap_bits+7)/8;
  for(U off=0;off<len;off+=CHUNK_BITS){
   const U n=std::min<U>(CHUNK_BITS,len-off);
   const U src_bit=base+off,sb=src_bit>>3;const unsigned sh=unsigned(src_bit&7);
   const U nbytes=(n+7)>>3,need_sbytes=((sh+n-1)>>3)+1;
   rawview::need(sb+need_sbytes<=alloc,"key-group marker move source extent");
   std::memcpy(tmp.data(),data.get()+sb,size_t(need_sbytes));
   if(sh && need_sbytes<nbytes+1)tmp[size_t(need_sbytes)]=0;
   uint8_t* dst=data.get()+(off>>3);
   if(!sh)std::memcpy(dst,tmp.data(),size_t(nbytes));
   else for(U i=0;i<nbytes;++i){const uint8_t hi=(i+1<need_sbytes)?tmp[size_t(i+1)]:uint8_t(0);dst[i]=uint8_t((tmp[size_t(i)]>>sh)|(hi<<(8-sh)));}
   if(n&7)dst[nbytes-1]&=uint8_t((1u<<(n&7))-1u);}}
};
// W115: bit-addressed shared per-lane marker pool.  Lanes get an exact
// lane_bits slice at bit offset lane*lane_bits, so 256 x 22,104,849 bits fit
// the 707,355,168 B whole-pool cap exactly (per-lane byte rounding would add
// 224 B).  Allocated lazily on first use; the job-pipeline pool marker is a
// separate allocation and never coexists with a used lane pool.
struct MarkerPool {
 std::mutex mu;
 std::unique_ptr<uint8_t[]> data;
 U lane_bits=0,nlanes=0,cap_bits=0,alloc_bytes=0;
 bool credited=false;
 MarkerPool(U lane_bits_,U nlanes_):lane_bits(lane_bits_),nlanes(nlanes_){}
 MarkerPool(const MarkerPool&)=delete;
 MarkerPool& operator=(const MarkerPool&)=delete;
 ~MarkerPool(){release();}
 void release(){if(credited){MarkerCredit::release(alloc_bytes,false);credited=false;}data.reset();cap_bits=0;alloc_bytes=0;}
 void ensure(){
  if(data)return;
  if(lane_bits>GROUP_MARKER_MAX_SLOTS_PER_LANE)marker_refuse("per_lane_slots",lane_bits,GROUP_MARKER_MAX_SLOTS_PER_LANE);
  const U lane_bytes=(lane_bits+7)/8;
  if(lane_bytes>GROUP_MARKER_MAX_BYTES_PER_LANE)marker_refuse("per_lane_bytes",lane_bytes,GROUP_MARKER_MAX_BYTES_PER_LANE);
  if(!nlanes || nlanes>GROUP_MARKER_MAX_SLOTS_POOL/lane_bits)marker_refuse("pool_slots",nlanes*lane_bits,GROUP_MARKER_MAX_SLOTS_POOL);
  const U bits=nlanes*lane_bits;
  const U bytes=(bits+7)/8;
  if(bytes>GROUP_MARKER_MAX_BYTES_POOL)marker_refuse("pool_bytes",bytes,GROUP_MARKER_MAX_BYTES_POOL);
  data=std::make_unique_for_overwrite<uint8_t[]>(size_t(bytes));
  cap_bits=bits;alloc_bytes=bytes;credited=true;
  MarkerCredit::acquire(bytes,false);}
 GroupMarker view(U lane,U slot_off,U len){
  std::lock_guard<std::mutex> lk(mu);
  ensure();
  rawview::need(lane<nlanes && slot_off<=lane_bits && len<=lane_bits-slot_off,"key-group marker lane view extent");
  const U lane_base=lane*lane_bits;
  return GroupMarker{data.get(),lane_base+slot_off,len,lane_base+lane_bits};}
 // Shift a held range's bits down with its slot arena (base>0); destination
 // bytes shared with a neighbouring lane slice are updated with masked RMW.
 void move_lane_bits_down(U lane,U base,U len){
  if(!data||!len||!base)return;
  rawview::need(lane<nlanes && base<=lane_bits && len<=lane_bits-base,"key-group marker move extent");
  const U dst_start=lane*lane_bits,src_start=dst_start+base;
  const U first_byte=dst_start>>3,last_byte=(dst_start+len-1)>>3;
  for(U b=first_byte;b<=last_byte;++b){
   const U bit0=b<<3;
   const unsigned lo=bit0<dst_start?unsigned(dst_start-bit0):0;
   const unsigned hi=(bit0+8>dst_start+len)?unsigned(dst_start+len-bit0):8;
   if(lo>=hi)continue;
   const uint8_t mask=GroupMarker::span_mask(lo,hi);
   // Source bit for absolute destination bit bit0 is bit0+base (same lane
   // base cancels); read its 8-bit aligned window before writing this byte.
   const U src_bit=bit0+base,sb=src_bit>>3;const unsigned sh=unsigned(src_bit&7);
   const uint32_t w=uint32_t(data[sb])|
    (uint32_t(sb+1<alloc_bytes?data[sb+1]:0)<<8)|
    (uint32_t(sb+2<alloc_bytes?data[sb+2]:0)<<16);
   const uint8_t cand=uint8_t((w>>sh)&0xFFu);
   uint8_t* p=data.get()+b;
   if(mask==0xFF)*p=cand;
   else{uint8_t old=__atomic_load_n(p,__ATOMIC_RELAXED),want;
    do{want=uint8_t((old&~mask)|(cand&mask));}while(!__atomic_compare_exchange_n(p,&old,want,true,__ATOMIC_RELAXED,__ATOMIC_RELAXED));}}
 }
};
struct Counts {U rows=0,groups=0,multi=0,bitmaps=0,max_tie=0,max_mass=0,loaded=0,keycmp=0,textcmp=0;
 // LCP sideband byte provenance. slot = already materialized in the sort key;
 // common = the job's one shared prefix; key = an additional vocab-key byte.
 U side_rows=0,side_bytes=0,side_slot=0,side_common=0,side_key=0;
 double sort=0,gather=0,produce=0;finitecache::Stats order;};
// Lab row-addressable slice state.  A cut is a position between two output
// rows of one job.  The state is O(1) per cut, but it is deliberately honest
// about the representation it still needs: ordinary jobs need their ordered
// slot array, and exact/rank-window jobs need a candidate descriptor scan or a
// successor-rank select index.  See finite_slice64.hpp.
struct SliceCutState {
 U at=0;                         // local job row offset of the cut
 U group_first=0,group_end=0;    // ordered slot interval of the cut's key group
 U group_row=0,group_rows=0;     // that group's first local row and row count
 U skip=0;                       // rows of the group before the cut
 U kind=0;                       // 0 end, 1 singleton, 2 small union, 3 marks union,
                                 // 4 exact rank-window, 5 exact small union,
                                 // 6 exact marks union
 U known=0;                      // order()'s known prefix length for the job
 Span prev{};                    // key before the group (job prev for group 0)
 Span key{};                     // the cut group's key
 U h0=0;                         // seam(prev,key), i.e. first row's LCP
 U previous_rank=0;              // successor rank of the row before the cut
 U rank_lo=0;                    // successor rank of the row at the cut (0 at job end)
 U desc=0,off=0,z=0;             // singleton descriptor/offset/occurrence at cut
 U streams=0;                    // small-union merge width at the cut
 U run_offset=0,run_count=0;     // SliceRunIndex entry for this group/exact job
 std::array<U,16> small{};       // small-union successor lists
 std::array<unsigned,16> begin{},end{}; // merge cursors at the cut
};
// Compact one-time successor-rank run index for one job.  A run is an
// inclusive interval of successor ranks known to be present in the exact
// sorted union, so querying [lo,hi) never needs to inspect a descriptor whose
// rows are outside the slice.  Runs are sorted and disjoint; production
// Marks/tie semantics already reject duplicate successor ranks.
struct RankRun {U lo=0,hi=0;};
struct SliceRunIndex {
 std::vector<RankRun> runs;
 std::vector<U> group_first,group_offset,group_count;
 U exact_offset=0,exact_count=0;
 U add(const rawview::View& v,const std::vector<U>& heads,Marks& marks,U group,bool exact);
 bool find_group(U group,U& offset,U& count)const{
  U lo=0,hi=group_first.size();
  while(lo<hi){const U mid=lo+(hi-lo)/2;if(group_first[mid]<group)lo=mid+1;else hi=mid;}
  if(lo==group_first.size() || group_first[lo]!=group)return false;
  offset=group_offset[lo];count=group_count[lo];return true;
 }
 template<class F>U visit(U offset,U count,U lo,U hi,F&& f)const{
  if(!count || lo>=hi)return 0;
  U probes=0,l=offset,r=offset+count;
  while(l<r){const U mid=l+(r-l)/2;++probes;if(runs[mid].hi<lo)l=mid+1;else r=mid;}
  for(U i=l;i<offset+count && runs[i].lo<hi;++i){
   ++probes;const U a=std::max(lo,runs[i].lo),b=std::min(hi,runs[i].hi+1);
   for(U rank=a;rank<b;++rank)if(!f(rank))return probes;
  }
  return probes;
 }
};
struct SliceGroup {
 U first=0,end=0,row=0,rows=0,kind=0; // kind 1 singleton, 2 union
 Span key{};
};
struct SliceSeed {
 U job=0;                         // backend job index
 U row_lo=0,row_hi=0;            // local job row interval [lo,hi)
 SliceCutState start{},end{};    // compact continuation state at both cuts
};
template<class RouteT,class ViewT=rawview::View>
struct EmitT {
 const RouteT& ix;const std::vector<U>* learned;PlannerT<RouteT> plan;const ViewT& v;const uint8_t* text;U n,m;int team;WideLaneDecl wide_lane{};rawview::Stop stop;
 unsigned ob=0,payload=0;bool pair=false,cached=false;U value_mask=0,arrays=0,packets=0,waves=0;double sort_wall=0,stream_wall=0,sort_cpu=0,stream_cpu=0,queue_blocked=0,tile_plan_s=0;Counts totals;Sink sink_stats;
 static double cpu_now(){timespec t{};if(clock_gettime(CLOCK_PROCESS_CPUTIME_ID,&t))return 0;return t.tv_sec+t.tv_nsec*1e-9;}
 // Opt-in exact LCP-delta sideband. side_fd receives the raw missing-byte
 // stream in rank order (a small header is written by the caller).
 bool sideband=false;int side_fd=-1;Sink side_stats;
 // One copy of each job's known common prefix (<=9 bytes), read once in order().
 mutable std::vector<std::array<uint8_t,9>> job_prefix;mutable std::vector<uint8_t> job_common_len;
 static constexpr U GRAIN=1536;
 // Exact tie batches are claimed dynamically by the order work queue.  A
 // batch starts and ends on equal-key run boundaries, so a lane can sort its
 // runs without any per-run metadata shared with another lane.
 static constexpr U TIE_BATCH=8192;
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
 // Direct final-row admission.  The emitter still computes exact rows, but the
 // old candidate's full row transport is gone: a wave first makes a compact
 // run-opening bitmap (one bit per row), the caller turns those bits into exact
 // group cuts, and the row pass pwrites final row extents directly.  Sideband
 // bytes are the only per-row payload handed back, in exact row order.
 struct DirectTile {
  U job=0,start=0,len=0;
  Span prev{};
  bool last=false;
  U band=0,row_begin=0,rows=0;
  unsigned first_byte=512,last_byte=512;
  std::vector<U> bits;             // run openings, bit i = local row i
  U writes=0,bytes=0;              // direct row pwrite accounting
 };
 struct DirectHooks {
  virtual ~DirectHooks()=default;
  virtual U band_of_job(U job)const=0;
  virtual bool sideband_mode()const=0;
  // One fused wave: lanes claim order-independent run-opening prepass tiles,
  // publish each band's exact cuts as soon as its tiles are done, then claim
  // final-row tiles whose band has been published.  There is no global
  // prepass join and no global row-pass join before the side writer starts.
  // sentinel_byte is 512 except in the first wave, where row 0 is the END
  // predecessor sentinel.
  virtual void wave_begin(std::vector<DirectTile>& tiles,U wave_base,unsigned sentinel_byte)=0;
  virtual U prep_claim()=0;
  virtual void prep_done(U index)=0;
  virtual bool publish()=0;
  virtual U row_claim(U& count)=0;
  virtual void row_done(U count)=0;
  virtual void write_rows(U lane,U group,U offset,const char* data,U len)=0;
  virtual U starts_end(U tile)const=0;
  virtual const std::pair<U,U>* wave_starts_data()const=0;
  virtual const std::vector<U>& group_first_row()const=0;
  virtual int row_fd(U group)const=0;
  virtual void note_group_first(U group,unsigned byte)=0;
  // Byte-credit backpressure for the exact-order sideband hand-off.  A lane
  // reserves a bounded chunk's bytes before depositing it; the side writer
  // returns the credit after consuming that chunk in row order.  Chunks of
  // one tile stay ordered and a tile is retired only after its last chunk.
  virtual void side_reserve(U lane,U bytes)=0;
  virtual void side_chunk(U index,U lane,U row_begin,U rows,std::vector<uint8_t>&& side,
                          std::vector<uint8_t>&& ms,U reserved,bool last)=0;
  virtual void wave_done()=0;
  virtual bool finished()const=0;
  virtual U wave_rows()const=0;
 };
 // One bit per row: the only durable prepass product.  Bytes are not stored.
 struct ByteBits {
  std::vector<U> bits;U rows=0;unsigned first=512,last=512,prev=512;
  void put_byte(unsigned b){
   if(!rows)first=b;
   if(b!=prev){const U i=rows;if((i>>6)>=bits.size())bits.resize((i>>6)+1,0);bits[i>>6]|=U(1)<<(i&63);}
   prev=b;last=b;++rows;
  }
  void finish(){bits.resize((rows+63)>>6);}
  // Unreachable for MODE=2 (the constexpr branches return/continue first), but
  // the following non-discarded statements still need a valid sink.
  void put(Row,const uint8_t*,U){}
 };
 static void pwrite_full(int fd,const void* data,size_t len,U at){
  const char* p=static_cast<const char*>(data);
  while(len){ssize_t z=::pwrite(fd,p,len,off_t(at));
   if(z>0){p+=z;len-=size_t(z);at+=U(z);continue;}
   need(z<0 && errno==EINTR,"direct row pwrite");}
 }
 // Row-pass sink: resolves each row's final group from the wave's cut table and
 // pwrites the final extent.  Sideband payload is buffered per tile for the
 // exact-order side writer; it is not a row transport.
 struct DirectRows {
  static constexpr U CAP=1u<<20;
  DirectHooks& h;const std::pair<U,U>* starts;U starts_n;const std::vector<U>& first_row;
  U n,at,row_begin,expected,index,lane,rows=0,group=~U(0),base=0;size_t si=0;
  int fd=-1;std::vector<char> buf;std::vector<uint8_t> side,ms;
  U writes=0,bytes=0;
  static constexpr U SIDE_CHUNK=64u<<10;
  U chunk_begin=0,chunk_rows=0;
  DirectRows(DirectHooks& hooks,U at_,U expected_,U n_,U index_,U lane_,
             const std::pair<U,U>* starts_,U starts_n_,const std::vector<U>& first_row_)
   :h(hooks),starts(starts_),starts_n(starts_n_),first_row(first_row_),n(n_),at(at_),row_begin(at_),
    expected(expected_),index(index_),lane(lane_){
   buf.resize(CAP);ms.reserve(SIDE_CHUNK);side.reserve(SIDE_CHUNK);chunk_begin=at_;
   auto it=std::upper_bound(starts,starts+starts_n,at,[](U value,const std::pair<U,U>& p){return value<p.first;});
   need(it!=starts,"direct row before its wave group map");si=size_t(it-starts);
   set_group(starts[si-1].second);
  }
  void flush_rows(){
   if(fill){h.write_rows(lane,group,base,buf.data(),fill);++writes;bytes+=fill;base+=fill;fill=0;}
  }
  void set_group(U g){
   if(fd>=0)flush_rows();
   group=g;fd=h.row_fd(g);need(fd>=0,"direct row group sink");
   need(at>=first_row[g],"direct row precedes group");base=(at-first_row[g])*sizeof(Row);
  }
  U fill=0;
  void put(Row r,const uint8_t* bytes,U len){
   while(si<starts_n && starts[si].first<=at){set_group(starts[si].second);++si;}
   need(group<first_row.size() && at>=first_row[group],"direct row group coverage");
   if(at==first_row[group])h.note_group_first(group,unsigned(r.tag&511));
   if(fill+sizeof(Row)>buf.size())flush_rows();
   std::memcpy(buf.data()+fill,&r,sizeof(Row));fill+=sizeof(Row);
   if(fill==buf.size())flush_rows();
   const U p=U(r.p)|(U((r.tag>>9)&2047)<<32);
   const U hh=U(r.h)|(U((r.tag>>20)&2047)<<32);
   need(p<=n,"direct sideband row position");const U m=std::min<U>(n-p,9),shared=std::min<U>(hh,m);
   need(len==m-shared,"direct sideband length");
   if(h.sideband_mode()){ms.push_back(uint8_t((m<<4)|shared));if(len)side.insert(side.end(),bytes,bytes+len);
    ++chunk_rows;
    if(side.size()+ms.size()>=SIDE_CHUNK)flush_chunk(false);
   }
   ++at;++rows;
  }
  void flush_chunk(bool last){
   if(!h.sideband_mode())return;
   if(!chunk_rows && !last)return;
   const U credit=U(side.size()+ms.size());
   h.side_reserve(lane,credit);
   h.side_chunk(index,lane,chunk_begin,chunk_rows,std::move(side),std::move(ms),credit,last);
   side.clear();ms.clear();chunk_begin+=chunk_rows;chunk_rows=0;
  }
  void finish(){
   flush_rows();
   need(rows==expected,"direct tile row count");
   flush_chunk(true);
  }
 };
 DirectHooks* direct=nullptr;U direct_rows=0;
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
 explicit EmitT(const RouteT& index,const std::vector<U>* prefixes=nullptr):ix(index),learned(prefixes),plan(index),v(index.v),text(index.text),n(index.n),m(index.m),team(index.team),stop(index.stop){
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
 U side_for(U job,const Slot* slot,Span key,U known,U p,U h,uint8_t* out,Counts& c,
            bool key_ready=true)const{
  need(p<=n,"sideband row position");U m=std::min<U>(n-p,9);if(h>=m)return 0;
  U at=h;c.side_rows+=1;c.side_bytes+=m-at;U common=std::min<U>(known,9);
  Span ks=key;bool ready=key_ready;
  for(;at<m;++at){uint8_t b;
   if(slot && at>=known){b=slot_byte(*slot,at-known);++c.side_slot;}
   else if(at<common && job<job_prefix.size() && at<job_common_len[job]){b=job_prefix[job][at];++c.side_common;}
   else {if(!ready){need(slot!=nullptr,"sideband key span without slot");auto [r,off]=unpack(*slot);ks=span(r,off);ready=true;}
    need(at<ks.len,"sideband key underrun");b=text[ks.p+at];++c.side_key;}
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
 // W115: exact seam between two consecutive sorted distinct keys, using the
 // order slot's stored 16 key bytes past `known` as the seam prefix proof.
 // When both spans extend past known+16 and the stored words match, the seam
 // starts at known+16 instead of re-scanning the shared prefix; otherwise the
 // exact full seam runs unchanged (including its ordered-key assertion).
 U seam_slots(const Slot* pa,const Slot& pb,Span a,Span b,U known,bool* fast=nullptr)const{
  if(!pa)return seam(a,b);
  need(known<=a.len && known<=b.len,"cached seam prefix extent");
   const U lim=std::min(a.len,b.len)-known;
   if(pa->k1==pb.k1 && pa->k2==pb.k2 && lim>16){
    if(fast)*fast=true;
    const U start=known+16;
    const Span a2{a.p+start,a.len-start,a.terminal},b2{b.p+start,b.len-start,b.terminal};
    return start+seam(a2,b2);}
   const U take=std::min<U>(lim,16);
   for(U i=0;i<take;++i){
    const uint8_t x=slot_byte(*pa,i),y=slot_byte(pb,i);
    if(x!=y){need(x<y,"unordered/split finite key seam");return known+i;}}
   if(lim<=16){const U h=known+lim;need(h==a.len && a.terminal && h<b.len,"unordered/split finite key seam");return h;}
   const U start=known+16;
   const Span a2{a.p+start,a.len-start,a.terminal},b2{b.p+start,b.len-start,b.terminal};
   return start+seam(a2,b2);
 }
 U skip(U b)const{if(learned)return learned->at(b);return ix.band(b).depth;}
 // Rank by the 8-byte slot key with a counting sort (four 16-bit digits,
 // LSD), then break the remaining equal-key runs with the exact comparator.
 // The direct path claims those runs in contiguous batches on one dynamic
 // order work queue instead of serializing a whole job's ties in one lane.
 bool spans_equal_from(Span a,Span b,U known)const{
  U skip=known;if(known+16<=a.len && known+16<=b.len)skip=known+16;
  return cmp_from(a,b,skip)==0;}
 bool adjacent_new_group(const Slot& x,const Slot& y,U known)const{
  if(x.k1!=y.k1 || x.k2!=y.k2)return true;
  return !spans_equal_from(span(x),span(y),known);}
 // W115: fallback marker fill for the small-job and dynamic-tie sorts (the
 // radix path writes run boundaries directly inside exact_sort_k12).
 void mark_sorted_runs(const Slot* a,U d,U known,const GroupMarker* marker)const{
  if(!marker||!marker->enabled())return;
  marker->clear();if(!d)return;
  marker->set_start(0);
  for(U i=1;i<d;++i)if(adjacent_new_group(a[i-1],a[i],known))marker->set_start(i);}
 static constexpr U LANE_MARGIN=8u<<20; // explicit fixed per-lane reserve for allocator/pipe/control slack
 void exact_tie_sort(Slot* a,U d,U known,std::atomic<U>& keycmp,std::atomic<U>& textcmp,
                     const GroupMarker* marker=nullptr,U base_pos=0)const{
  Counts c;
  auto exact=[&](const Slot& x,const Slot& y){++c.keycmp;if(x.k1!=y.k1)return x.k1<y.k1;if(x.k2!=y.k2)return x.k2<y.k2;
   Span sx=span(x),sy=span(y);U skip=known;
   // The slot key already proved these 16 bytes equal; do not re-read them.
   if(known+16<=sx.len && known+16<=sy.len)skip=known+16;
   return text_less(sx,sy,skip,c);};
  for(U i=0;i<d;){U j=i+1;while(j<d && a[j].k1==a[i].k1)++j;
   if(j-i>1)std::sort(a+i,a+j,exact);
   if(marker&&marker->enabled()){
    marker->set_start(base_pos+i);
    for(U k=i+1;k<j;++k)if(adjacent_new_group(a[k-1],a[k],known))marker->set_start(base_pos+k);
   }
   i=j;}
  keycmp.fetch_add(c.keycmp,std::memory_order_relaxed);
  textcmp.fetch_add(c.textcmp,std::memory_order_relaxed);
 }
 // One batch starts and ends on equal-key run boundaries.  The task scans its
 // own runs, so no per-run metadata is allocated or shared.
 void claim_tie_batch(Slot* a,U len,U known,std::atomic<U>* keycmp,std::atomic<U>* textcmp,
                      const GroupMarker* marker=nullptr,U base_pos=0)const{
#pragma omp task firstprivate(a,len,known,keycmp,textcmp,marker,base_pos)
  { exact_tie_sort(a,len,known,*keycmp,*textcmp,marker,base_pos); }
 }
 // W105: exact sort of an equal-(k1,k2) run.  The run shares the 16 stored
 // key bytes past `known`, so one batched span load per descriptor plus a
 // cached-span memcmp comparator replaces O(log n) live span re-resolutions
 // per comparison.  A bounded per-lane cache covers ordinary runs; larger
 // runs use the live-span comparator unchanged.
 static constexpr U EXACT_CACHE_MAX = 8192;
 void exact_sort_k12(Slot* base,U n,U known,Slot* tmp,Counts& c,
                      const GroupMarker* marker=nullptr,U run_pos=0)const{
  need(n>1 && tmp,"exact sort run extent");
  const bool mk=marker&&marker->enabled();
  auto live=[&](const Slot& x,const Slot& y){++c.keycmp;++c.textcmp;
   Span a=span(x),b=span(y);U skip=known;
   if(known+16<=a.len && known+16<=b.len)skip=known+16;
   return cmp_from(a,b,skip)<0;};
  if(n==2){
   ++c.keycmp;++c.textcmp;Span a=span(base[0]),b=span(base[1]);U skip=known;
   if(known+16<=a.len && known+16<=b.len)skip=known+16;
   if(cmp_from(a,b,skip)>0)std::swap(base[0],base[1]);
   if(mk && !spans_equal_from(a,b,known))marker->set_start(run_pos+1);
   return;
  }
  if(n>EXACT_CACHE_MAX){
   std::sort(base,base+n,live);
   if(mk){
    // Bounded batched span cache for the adjacent equality proof over a run
    // larger than the per-lane cache cap (64 descriptors at a time).
    U ranks[64],offs[64];Span sp[64],prev{};bool have_prev=false;
    for(U i=0;i<n;){
     const U m=std::min<U>(64,n-i);
     for(U k=0;k<m;++k){auto [r,off]=unpack(base[i+k]);ranks[k]=r;offs[k]=off;}
     plan.span_batch(ranks,offs,m,sp);
     for(U k=0;k<m;++k){
      if(k==0&&!have_prev){prev=sp[0];have_prev=true;continue;}
      if(!spans_equal_from(prev,sp[k],known))marker->set_start(run_pos+i+k);
      prev=sp[k];}
     i+=m;}
   }
   return;
  }
  struct Cached{U p,len_term;};
  static thread_local std::vector<Cached> cache;
  static thread_local std::vector<uint32_t> ord;
  cache.resize(size_t(n));ord.resize(size_t(n));
  U ranks[64],offs[64];Span sp[64];
  for(U i=0;i<n;){
   const U m=std::min<U>(64,n-i);
   for(U k=0;k<m;++k){auto [r,off]=unpack(base[i+k]);ranks[k]=r;offs[k]=off;}
   plan.span_batch(ranks,offs,m,sp);
   for(U k=0;k<m;++k){const Span& s=sp[k];
    cache[size_t(i+k)]={s.p,s.len|(s.terminal?(U(1)<<63):U(0))};ord[size_t(i+k)]=uint32_t(i+k);}
   i+=m;
  }
  auto less=[&](uint32_t x,uint32_t y){++c.keycmp;++c.textcmp;
   const Cached& cx=cache[x];const Cached& cy=cache[y];
   const Span a{cx.p,cx.len_term&~(U(1)<<63),(cx.len_term>>63)!=0};
   const Span b{cy.p,cy.len_term&~(U(1)<<63),(cy.len_term>>63)!=0};
   U skip=known;if(known+16<=a.len && known+16<=b.len)skip=known+16;
   return cmp_from(a,b,skip)<0;};
  std::sort(ord.begin(),ord.begin()+size_t(n),less);
  for(U i=0;i<n;++i)tmp[i]=base[ord[size_t(i)]];
  for(U i=0;i<n;++i)base[i]=tmp[i];
  if(mk){
   // W115: the cached spans prove the adjacent sorted key equalities for the
   // exact key-group marker without re-resolving any span.
   for(U k=1;k<n;++k){
    const Cached& cx=cache[ord[size_t(k-1)]];const Cached& cy=cache[ord[size_t(k)]];
    const Span a{cx.p,cx.len_term&~(U(1)<<63),(cx.len_term>>63)!=0};
    const Span b{cy.p,cy.len_term&~(U(1)<<63),(cy.len_term>>63)!=0};
    if(!spans_equal_from(a,b,known))marker->set_start(run_pos+k);}
  }
 }
 void sort_slots(Slot* a,U d,Slot* tmp,Counts& c,U known,bool dynamic_ties=false,
                 std::atomic<U>* tie_keycmp=nullptr,std::atomic<U>* tie_textcmp=nullptr,
                 const GroupMarker* marker=nullptr)const{
  need(!cached,"slot arena has no cached-order path");
  auto exact=[&](const Slot& x,const Slot& y){++c.keycmp;if(x.k1!=y.k1)return x.k1<y.k1;if(x.k2!=y.k2)return x.k2<y.k2;return text_less(span(x),span(y),known,c);};
  const bool mk=marker&&marker->enabled();
  if(d<2048 || !tmp){U compares=0;std::sort(a,a+d,[&](const Slot& x,const Slot& y){if(!(++compares%32768))stop.check();return exact(x,y);});if(mk)mark_sorted_runs(a,d,known,marker);return;}
  static thread_local std::vector<U> cnt;cnt.assign(65536,0);
  Slot* src=a;Slot* dst=tmp;
  for(unsigned pass=0;pass<4;++pass){const unsigned shift=16*pass;
   std::fill(cnt.begin(),cnt.end(),0);
   for(U i=0;i<d;++i) ++cnt[(src[i].k1>>shift)&0xFFFFu];
   U sum=0;for(U& v:cnt){U k=v;v=sum;sum+=k;}
   for(U i=0;i<d;++i) dst[cnt[(src[i].k1>>shift)&0xFFFFu]++]=src[i];
   std::swap(src,dst);}
  need(src==a,"radix pass parity");
  if(mk)marker->clear();
  if(!dynamic_ties){
   for(U i=0;i<d;){U j=i+1;while(j<d && a[j].k1==a[i].k1)++j;
    if(j-i>1){
     // k1 is already equal across this run: order the inline second word first
     // (cheap slot-only compares), then sort the remaining equal-16 groups
     // with exact cached spans.
     std::sort(a+i,a+j,[](const Slot& x,const Slot& y){return x.k2<y.k2;});
     U m=i;
     while(m<j){U e=m+1;while(e<j && a[e].k2==a[m].k2)++e;
      if(mk)marker->set_start(m);
      if(e-m>1)exact_sort_k12(a+m,e-m,known,tmp,c,mk?marker:nullptr,m);
      m=e;}
    } else if(mk) marker->set_start(i);
    i=j;}
   return;
  }
  need(tie_keycmp && tie_textcmp,"direct tie counters");
  // Equal-k1 runs are independent exact-sort problems.  Claim them in
  // contiguous batches; a batch starts and ends on a run boundary, so each
  // lane sorts only its own runs with its own comparator counters.
  U batch_begin=0,batch_elems=0;
  for(U i=0;i<d;){U j=i+1;while(j<d && a[j].k1==a[i].k1)++j;
   if(j-i>1){if(!batch_elems)batch_begin=i;batch_elems+=j-i;
    if(batch_elems>=TIE_BATCH){claim_tie_batch(a+batch_begin,j-batch_begin,known,tie_keycmp,tie_textcmp,mk?marker:nullptr,batch_begin);batch_elems=0;}}
   else if(mk) marker->set_start(i);
   i=j;}
  if(batch_elems)claim_tie_batch(a+batch_begin,d-batch_begin,known,tie_keycmp,tie_textcmp,mk?marker:nullptr,batch_begin);
 }
 void order(U job_index,const Job& j,Slot* a,Slot* tmp,Counts& c,bool dynamic_ties=false,
            std::atomic<U>* tie_keycmp=nullptr,std::atomic<U>* tie_textcmp=nullptr,
            const GroupMarker* marker=nullptr)const{
  const U known=std::max<U>(skip(j.band),j.depth);
  if(j.exact){if(known && job_index<job_prefix.size()){U take=std::min<U>(known,9);std::memcpy(job_prefix[job_index].data(),text+j.anchor.p,take);job_common_len[job_index]=uint8_t(take);}return;}
  double ts=omp_get_wtime();const U d=j.d;U i=0;bool first=true;
  // The suffix comparator is only valid if every key in this job really has
  // `known` as a common prefix. Check the premise, not just the ordering.
  if(suffix_check()){Span first_span{};U seen=0;plan.visit(j,[&](U,U,U,Span s){need(s.len>=known,"job span shorter than known prefix");
    if(!seen)first_span=s;else need(!known || !std::memcmp(text+first_span.p,text+s.p,known),"job spans differ inside known prefix");++seen;});need(seen==d,"suffix check job coverage");}
  plan.visit_batched(j,[&](U r,U off,U tok,Span s){if(first){first=false;if(known && job_index<job_prefix.size()){U take=std::min<U>(known,9);std::memcpy(job_prefix[job_index].data(),text+s.p,take);job_common_len[job_index]=uint8_t(take);}}
    need(i<d,"sort arena overrun");a[i++]=pack(r,off,tok,known,s);++c.loaded;});need(i==d,"sort arena underflow");
  c.gather=omp_get_wtime()-ts;sort_slots(a,d,tmp,c,known,dynamic_ties,tie_keycmp,tie_textcmp,marker);c.sort=omp_get_wtime()-ts;}
 template<int MODE=0,class Out,class Feed>void union_group(U job_index,Span key,U h0,U known,const Slot* slot,Marks& marks,Out& out,Counts& c,Feed feed)const{
  (void)marks;
  need(!key.terminal && key.len>8,"shared EOF/short ordinary key");++c.multi;
  std::array<U,16> small{};std::array<unsigned,16> begin{},end_at{};
  std::array<U,16> stream_head{},stream_end{};unsigned streams=0;U num=0,start=c.rows;bool big=false;
  std::vector<std::pair<U,U>> bstreams;
  auto add_head=[&](U head){
   const U end=v.after_head(head);
   if(big){bstreams.push_back({head,end});return;}
   if(streams<stream_head.size()){
    const U first=num;
    for(U r=head;r<end;++r){
     if(!(num%16384))stop.check();
     const U s=v.successor(r);
     if(num<small.size()){small[num]=s;++num;}
     else{big=true;break;}
    }
    if(big){bstreams.reserve(17);for(unsigned k=0;k<streams;++k)bstreams.push_back({stream_head[k],stream_end[k]});
     bstreams.push_back({head,end});return;}
    stream_head[streams]=head;stream_end[streams]=end;
    begin[streams]=unsigned(first);end_at[streams++]=unsigned(num);
    return;
   }
   big=true;bstreams.reserve(18);for(unsigned k=0;k<stream_head.size();++k)bstreams.push_back({stream_head[k],stream_end[k]});
   bstreams.push_back({head,end});
  };
  feed(add_head);
  U left=key.len-8,previous=0;auto emit=[&](U s){if(!(c.rows%16384))stop.check();need(s>previous && s<=m && v.position(s)>=left,"tie successor order");U p=v.position(s)-left;
   if constexpr(MODE==2){out.put_byte(v.before_successor(s,left,p));previous=s;++c.rows;return;}
   U h=h0;
   if(previous){U aligned=s==previous+1?v.previous_lcp(s):v.lce(previous,s);need(aligned>=8,"tie continuations miss trigger");h=left+aligned;}
   if constexpr(MODE==1){out.put(row(p,h,v.before_successor(s,left,p)),nullptr,0);previous=s;++c.rows;return;}
   uint8_t side[9];U len=side_for(job_index,slot,key,known,p,h,side,c);out.put(row(p,h,v.before_successor(s,left,p)),side,len);previous=s;++c.rows;};
  if(!big){
   // Each input list already follows successor rank. Merge its heads, don't
   // sort the occurrences again.
   for(U i=0;i<num;++i){unsigned best=streams;for(unsigned j=0;j<streams;++j){
     if(begin[j]<end_at[j] && (best==streams || small[begin[j]]<small[begin[best]]))best=j;
    }need(best!=streams,"short continuation lists");emit(small[begin[best]++]);}
  }else{
   // Wide tie: k-way merge over the descriptor streams, bounded by the job's
   // descriptor count instead of a corpus-sized rank bitmap.
   ++c.bitmaps;num=0;for(auto& st:bstreams)num+=st.second-st.first;
   struct Entry{U rank,stream;};
   auto later=[](const Entry& a,const Entry& b){return a.rank>b.rank;};
   std::vector<Entry> heap;heap.reserve(bstreams.size());
   for(U k=0;k<bstreams.size();++k){auto& st=bstreams[k];if(st.first<st.second){U s=v.successor(st.first);heap.push_back({s,k});}}
   std::make_heap(heap.begin(),heap.end(),later);
   while(!heap.empty()){
    std::pop_heap(heap.begin(),heap.end(),later);Entry e=heap.back();heap.pop_back();
    emit(e.rank);
    auto& st=bstreams[e.stream];++st.first;
    if(st.first<st.second){U s=v.successor(st.first);heap.push_back({s,e.stream});std::push_heap(heap.begin(),heap.end(),later);}
   }
  }
  need(c.rows-start==num,"lost tie occurrences");}
 // Equal representatives cannot be cut in descriptor order: their occurrence
 // lists interleave. Split in *successor rank* order instead. Each pass visits
 // only this coarse posting, marks at most `slots` ranks, and resumes at the
 // smallest remaining rank. Carry previous across passes for the seam LCP.
 template<int MODE=0,class Out>void exact_windows(U job_index,const Job& job,U known,Span prev,Marks& marks,Out& out,Counts& c)const{
  const Span key=job.anchor;need(!key.terminal && key.len>8,"shared EOF/short ordinary key");
  U previous=0,left=key.len-8,passes=0,peak=0;U first_lcp=0;if constexpr(MODE!=2)first_lcp=seam(prev,key);
  for(U lo=1;lo<=m;){U hi=std::min(m+1,lo+slots),next=m+1,start=c.rows;
   marks.begin_window(lo,hi-lo);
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
 template<int MODE=0,class Out>void expand(U job_index,const Job& job,const Slot* a,Span prev,Marks& marks,Out& out,Counts& c,U count,bool slot_symbols=false,bool slot_meta=false,const GroupMarker* marker=nullptr)const{double start=omp_get_wtime();U d=count;need(d && d<=job.d && (!job.exact || d==job.d),"invalid expansion subrange");
  const U known=std::max<U>(skip(job.band),job.depth);
  if(job.exact){auto key=job.anchor;
   if(plan.local_passes)exact_windows<MODE>(job_index,job,known,prev,marks,out,c);
   else if constexpr(MODE==2)union_group<2>(job_index,key,0,known,nullptr,marks,out,c,[&](auto add){plan.visit(job,[&](U r,U,U,Span s){need(!cmp(s,key),"nonuniform bypass class");add(r);});});
   else union_group<MODE>(job_index,key,seam(prev,key),known,nullptr,marks,out,c,[&](auto add){plan.visit(job,[&](U r,U,U,Span s){need(!cmp(s,key),"nonuniform bypass class");add(r);});});
   c.groups=1;c.max_tie=d;c.max_mass=c.rows;d=0;}
  finiteemit::Span prev_span=prev;bool prev_span_valid=true;const Slot* prev_slot=nullptr;
  // W110: keep the group key span across boundaries; a fallback boundary
  // comparison resolved the next group's first slot span, so carry it instead
  // of resolving it again in the next group's boundary or seam step.
  // W115: when the charged exact key-group marker is present, the sorted slot
  // group boundary comes from the marker bit instead of re-comparing keys.
  finiteemit::Span key{};bool key_valid=false;
  const bool use_marker=marker&&marker->enabled();
  U marker_groups=0, boundary_steps=0, seam_fast=0;
  for(U i=0,j=0;i<d;i=j){
   auto ensure_key=[&]()->finiteemit::Span&{if(!key_valid){key=span(a[i]);key_valid=true;}return key;};
   U h0=0;
   if constexpr(MODE!=2){
    bool seam_done=false;
    if(slot_meta&&prev_slot)seam_done=slot_seam_known(*prev_slot,a[i],known,payload,h0);
    if(!seam_done){auto& k=ensure_key();Span pv=prev_span_valid?prev_span:span(*prev_slot);bool sf=false;h0=seam_slots(prev_slot,a[i],pv,k,known,&sf);if(sf)++seam_fast;}
   }
   j=i+1;
   bool carry_next=false;finiteemit::Span next_key{};
   if(use_marker){
    marker->check();
    j=marker->next_start(i+1);
    ++marker_groups;
    boundary_steps+=j-i-1;
    if(j<d && a[j].k1==a[i].k1 && a[j].k2==a[i].k2)++boundary_steps;
   } else {
   while(j<d && a[j].k1==a[i].k1 && a[j].k2==a[i].k2){
    const int rel=slot_meta?slot_cmp_known(a[i],a[j],payload):2;
    if(rel==0){if(!(j%16384))stop.check();++j;continue;}
    if(rel==-1)break;
    auto& k=ensure_key();
    auto sj=span(a[j]);
    // rel == 2 proved 16 equal stored bytes past `known` when slot_meta holds.
    const U skip=slot_meta?known+16:known;
    if(!suffix_less(k,sj,skip)){if(!(j%16384))stop.check();++j;}else{next_key=sj;carry_next=true;break;}
   }
   }
   U mass0=c.rows;++c.groups;c.max_tie=std::max(c.max_tie,j-i);
   if(j==i+1){auto [r,off]=unpack(a[i]);U hi=v.after_head(r);
    // W89: an offset descriptor's predecessor byte is inside the word type, so
    // every occurrence in the head interval has the same symbol.  Use the
    // order pass's cached top byte when present, else resolve it once here.
    unsigned const_b=0;bool have_const=false;
    if(off>0){if(slot_symbols){const_b=unsigned(a[i].code>>56);have_const=true;}
     else{const U p0=v.position(r)+off;const_b=unsigned(v.at_offset(r,off,p0));have_const=true;}}
    for(U z=r;z<hi;++z){if(!(c.rows%16384))stop.check();U p=v.position(z)+off;
     const unsigned b=have_const?const_b:unsigned(v.at_offset(z,off,p));
     if constexpr(MODE==2){out.put_byte(b);++c.rows;continue;}
     U h=h0;if(z>r){U aligned=v.previous_lcp(z);need(aligned>=off,"unmatched singleton prefix");h=aligned-off;}
     if constexpr(MODE==1){out.put(row(p,h,b),nullptr,0);++c.rows;continue;}
     uint8_t side[9];U len=side_for(job_index,&a[i],key,known,p,h,side,c,false);
     out.put(row(p,h,b),side,len);++c.rows;}}
   else{
    auto& k=ensure_key();
    if constexpr(MODE==2)union_group<2>(job_index,k,0,known,&a[i],marks,out,c,[&](auto add){for(U q=i;q<j;++q)add(unpack(a[q]).first);});
    else union_group<MODE>(job_index,k,h0,known,&a[i],marks,out,c,[&](auto add){for(U q=i;q<j;++q)add(unpack(a[q]).first);});
   }
   c.max_mass=std::max(c.max_mass,c.rows-mass0);
   if(key_valid){prev_span=key;prev_span_valid=true;}else prev_span_valid=false;
   prev_slot=&a[i];
   if(carry_next){key=next_key;key_valid=true;}else{key=finiteemit::Span{};key_valid=false;}
  }
  if(marker_groups)MarkerCredit::note_boundary(marker_groups,boundary_steps);
  if(seam_fast)MarkerCredit::note_seam_fast(seam_fast);
  need(count==job.d?c.rows==job.rows:(c.rows>=count && c.rows<=job.rows),"range row coverage");out.finish();c.produce=omp_get_wtime()-start;
 }
 // Exact row-addressable slice lab API (definitions in finite_slice64.hpp).
 // slice_cuts builds all requested cut states in one group/rank scan using the
 // caller's already ordered slot array; it never calls order().
 std::vector<SliceGroup> slice_groups(U job_index,const Job& job,const Slot* a)const;
 std::vector<SliceCutState> slice_cuts(U job_index,const Job& job,const Slot* a,Span job_prev,const std::vector<U>& cuts,Marks& marks)const;
 SliceSeed slice_seed(U job_index,const Job& job,const Slot* a,Span job_prev,Marks& marks,U lo,U hi)const;
 template<class Out>void slice_emit(const SliceSeed& seed,const Job& job,const Slot* a,Marks& marks,Out& out,Counts& c,const SliceRunIndex* run_index=nullptr)const;
 template<class Out,class Feed>void slice_union(U job_index,Span key,U h0,U known,const Slot* slot,U take,U previous_rank,U rank_floor,U rank_hi,Marks& marks,Out& out,Counts& c,U& emitted,Feed feed)const;
 template<class Out>void slice_small_state(const SliceCutState& st,U job_index,const Slot* slot,U take,U& previous_rank,Out& out,Counts& c,U& emitted)const;
 template<class Out>void slice_run_emit(U job_index,Span key,U known,U h0,U rank_lo,U rank_hi,U previous_rank,U take,const SliceRunIndex& index,U offset,U count,Out& out,Counts& c,U& emitted)const;
 U side_for_key(Span key,U known,U p,U h,uint8_t* out,Counts& c)const;
 // Lab work accounting: descriptors/successors examined while building seeds
 // or emitting a slice.  Production control/direct paths never update these.
 mutable U slice_work_desc=0,slice_work_marks=0,slice_work_rows=0,slice_work_emit=0;
 mutable U slice_work_successor_probes=0,slice_work_run_probes=0,slice_work_run_ranks=0;
 mutable U slice_seed_rows_scanned=0,slice_seed_desc=0;
 static Big emit_arrays(U n,U m,U team,U nb,U pg,U slots){Big live=Big(rawview::budget(n,m,team))+Pages::bytes(pg)+Big(team)*nb*sizeof(Layout)+Big(nb)*sizeof(Band)+team*sizeof(Stripe);
  return live+2*sizeof(Slot)*Big(slots)+team*(Marks::bytes(m)+sizeof(Pipe)+(256<<10))+2*Big(PlanJobsT<RouteT>::RESIDENT)*sizeof(Job)+(2<<20);}
 // PFP rows: the rank view, page locator and tie bitmap are regular file
 // mappings. Only reserve the wave, controls and retained route metadata.
 struct RowsFloor {
  U view,stripes,bands,layouts,planner,pipes,radix,ranks;
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  // W22 bounded-window capacity arm: when the immutable paged directory and
  // its shared plan are active the flat vectors are already released, so the
  // floor charges the bounded page window and explicit shared-plan credits.
  U directory_window=0,shared_plan_cache=0,shared_plan_tail=0;
  bool bounded_capacity=false;
  RowsFloor(const ViewT& v,const RouteT& ix,U team,U ranks_=0,const WideLaneDecl& wl=WideLaneDecl{})
   :view(v.control_bytes()),stripes(team*sizeof(Stripe)),bands(0),layouts(0),
    planner(2*PlanJobsT<RouteT>::RESIDENT*sizeof(Job)),pipes(team*sizeof(TilePipe)),radix(team*65536*sizeof(U)),ranks(ranks_){
   if(ix.directory && route64::paged::paged_route_directory_enabled()){
    const route64::paged::CapacityCredits c=
     route64::paged::bounded_capacity_credits(*ix.directory,U(sizeof(Job)),U(sizeof(Job)));
    directory_window=c.directory_window;shared_plan_cache=c.shared_plan_cache;
    shared_plan_tail=c.shared_plan_tail;bounded_capacity=true;
   }else{
    bands=narrow(Big(ix.band_capacity())*sizeof(Band));
    layouts=narrow(Big(ix.layout_capacity())*sizeof(Layout));
   }
   declare_wide(wl);
  }
#endif
  // W46 declared wide-lane accounting: unconditional default when a
  // range-native lane engine declares its wide policy (W56).
  bool wide_lane=false;U wide_lane_threads=1,wide_lane_pool=1,shared_once=0,shared_lane=0;
  RowsFloor(const ViewT& v,U team,U nb,U ns,U ranks_=0,const WideLaneDecl& wl=WideLaneDecl{}):view(v.control_bytes()),stripes(team*sizeof(Stripe)),bands(nb*sizeof(Band)),layouts(ns*sizeof(Layout)),
    planner(2*PlanJobsT<RouteT>::RESIDENT*sizeof(Job)),pipes(team*sizeof(TilePipe)),radix(team*65536*sizeof(U)),ranks(ranks_){declare_wide(wl);}
  void declare_wide(const WideLaneDecl& wl){
   if(!wl.active)return;
   wide_lane=true;wide_lane_threads=wl.lane_threads?wl.lane_threads:1;
   wide_lane_pool=wl.pool_lanes?wl.pool_lanes:1;
   pipes=narrow(Big(wide_lane_threads)*sizeof(TilePipe));
   radix=narrow(Big(wide_lane_threads)*65536*sizeof(U));
   shared_once=wide_shared_total(view,stripes,bands,layouts,planner,
#ifdef PFP_PAGED_ROUTE_DIRECTORY
    directory_window,shared_plan_cache,shared_plan_tail
#else
    0,0,0
#endif
   );
   shared_lane=wide_shared_lane(shared_once,wide_lane_pool);
  }
  U threads(U t)const{return wide_lane?wide_lane_threads:t;}
  U tile_controls_charged(U s,U t)const{return tile_controls(s,threads(t));}
  U fixed()const{
   if(wide_lane)return narrow(Big(shared_lane)+pipes+radix);
   Big f=Big(view)+stripes+bands+layouts+planner+pipes+radix;
#ifdef PFP_PAGED_ROUTE_DIRECTORY
   f+=directory_window;f+=shared_plan_cache;f+=shared_plan_tail;
#endif
   return narrow(f);
  }
  bool bounded()const{
#ifdef PFP_PAGED_ROUTE_DIRECTORY
   return bounded_capacity;
#else
   return false;
#endif
  }
  static U tile_controls(U s,U t){return (divup(s,GRAIN)+t)*(sizeof(Tile)+sizeof(unsigned));}
  // Marks is a bounded rank window per lane; exact_windows uses at most one
  // slot-capacity window, so min(ranks,slots) is the per-lane worst case.
  Big marks(U s,U t)const{return Big(threads(t))*Marks::bytes(std::min<U>(ranks,s));}
  Big bytes(U s,U t)const{return fixed()+marks(s,t)+Big(LANE_MARGIN)+2*sizeof(Slot)*Big(s)+tile_controls_charged(s,t);}
  void report(const char* phase,U t,U grant)const{
   char wl[256];wl[0]=0;
   if(wide_lane)std::snprintf(wl,sizeof wl," wide_lane=1 wide_lane_threads=%" PRIu64 " wide_lane_pool=%" PRIu64 " shared_once_bytes=%" PRIu64 " shared_lane_bytes=%" PRIu64,
    wide_lane_threads,wide_lane_pool,shared_once,shared_lane);
#ifdef PFP_PAGED_ROUTE_DIRECTORY
   if(bounded_capacity){
    std::fprintf(stderr,"PFP_ROWS_FLOOR phase=%s anonymous_bytes=%" PRIu64 " view_controls=%" PRIu64 " stripes=%" PRIu64 " bands=%" PRIu64 " layouts=%" PRIu64 " planner=%" PRIu64 " pipes=%" PRIu64 " radix=%" PRIu64 " marks_window=%" PRIu64 " margin=%" PRIu64 " minimum_slots=%zu tile_controls=%" PRIu64 " grant=%" PRIu64 " bounded_capacity=1 directory_window_bytes=%" PRIu64 " shared_plan_cache_bytes=%" PRIu64 " shared_plan_tail_bytes=%" PRIu64 "%s\n",
     phase,narrow(bytes(1,t)),view,stripes,bands,layouts,planner,pipes,radix,narrow(marks(1,t)),LANE_MARGIN,2*sizeof(Slot),tile_controls_charged(1,t),grant,directory_window,shared_plan_cache,shared_plan_tail,wl);
    return;
   }
#endif
   std::fprintf(stderr,"PFP_ROWS_FLOOR phase=%s anonymous_bytes=%" PRIu64 " view_controls=%" PRIu64 " stripes=%" PRIu64 " bands=%" PRIu64 " layouts=%" PRIu64 " planner=%" PRIu64 " pipes=%" PRIu64 " radix=%" PRIu64 " marks_window=%" PRIu64 " margin=%" PRIu64 " minimum_slots=%zu tile_controls=%" PRIu64 " grant=%" PRIu64 "%s\n",
    phase,narrow(bytes(1,t)),view,stripes,bands,layouts,planner,pipes,radix,narrow(marks(1,t)),LANE_MARGIN,2*sizeof(Slot),tile_controls_charged(1,t),grant,wl);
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
 // Per-job tile metadata constructed by the dynamically claimed order task.
 // `out_valid` is false only for an empty non-exact job, whose seam is simply
 // the incoming wave seam.
 struct DirectTilePlan {
  std::vector<DirectTile> tiles;
  Span out_prev{};bool out_valid=false;U extended=0;
 };
 DirectTilePlan plan_direct_tiles(U job_index,const Job& job,U begin,U end,const Slot* arena,U grain=GRAIN,const GroupMarker* marker=nullptr)const{
  DirectTilePlan plan;
  need(grain,"empty tile grain");
  if(job.exact){DirectTile t;t.job=job_index;t.start=begin;t.len=job.d;t.last=true;
   plan.tiles.push_back(std::move(t));plan.out_prev=job.anchor;plan.out_valid=true;return plan;}
  if(begin==end)return plan;
  const U known=std::max<U>(skip(job.band),job.depth);Span prev{};
  plan.tiles.reserve(divup(end-begin,grain)+1);
  const bool use_marker=marker&&marker->enabled() && end==marker->bit_len;
  for(U a=begin;a<end;){stop.check();U b=a+std::min(grain,end-a),wanted=b;Span last=span(arena[b-1]);
   // W115: exact key-group marker proves the equal-key extension without a
   // duplicate suffix comparison; otherwise the exact probe runs unchanged.
   if(use_marker) b=marker->next_start(b);
   else while(b<end && arena[b].k1==arena[b-1].k1 && arena[b].k2==arena[b-1].k2 && !suffix_less(last,span(arena[b]),known)){++b;if(!(b%16384))stop.check();}
   DirectTile t;t.job=job_index;t.start=a;t.len=b-a;t.prev=prev;t.last=(b==end);
   plan.extended+=b-wanted;plan.tiles.push_back(std::move(t));prev=last;a=b;}
  plan.out_prev=prev;plan.out_valid=true;return plan;
 }
 // Direct row admission for one wave.  The ordered slots stay in the arena:
 // a byte/run prepass prices the exact cuts, then the same ordered slots are
 // expanded again into final row extents.  No row transport is written.
 // Direct row admission for one fused wave.  Lanes interleave the exact
 // run-opening prepass with final-row writes: a band becomes row-writable as
 // soon as its own prepass tiles and all earlier bands' cuts are published.
 // There is no prepass join and no second OpenMP row-pass region; the side
 // writer runs concurrently in exact row order with byte-credit backpressure.
 // Tile metadata arrived from the same dynamically claimed order tasks, so
 // there is no serial tile-planning pass in front of the fused body.
 void order_wave_direct(DirectHooks& hooks,U lo,int lanes,const std::vector<U>& at,const Slot* arena,Span& prev,std::vector<Marks>& marks,U& wave_base,
                        std::vector<DirectTilePlan>& plans){
  need(at.size()==U(lanes)+1 && plans.size()==U(lanes),"direct wave lane prefix size");
  const double plan_start=omp_get_wtime();
  std::vector<U> offset(lanes+1,0);std::vector<Span> incoming(lanes);
  Span chain=prev;
  for(int j=0;j<lanes;++j){incoming[j]=chain;if(plans[j].out_valid)chain=plans[j].out_prev;offset[j+1]=offset[j]+plans[j].tiles.size();}
  prev=chain;
  std::vector<DirectTile> work(offset[lanes]);
  need(!work.empty() && work.size()<=divup(at[lanes],GRAIN)+U(lanes),"direct tile plan reservation");
#pragma omp parallel for num_threads(team) schedule(static)
  for(int j=0;j<lanes;++j){auto& src=plans[j].tiles;if(src.empty())continue;src[0].prev=incoming[j];
   const U o=offset[j];for(U k=0;k<src.size();++k)work[o+k]=std::move(src[k]);}
  tiles+=work.size();for(auto& tile:work)max_piece=std::max(max_piece,tile.len);
  tile_plan_s+=omp_get_wtime()-plan_start;
  const double wave_start=omp_get_wtime();
  int w=int(std::min<U>(team,std::max<U>(1,work.size())));
  const unsigned sentinel=wave_base==0?v.end_predecessor():512;
  hooks.wave_begin(work,wave_base,sentinel);
  std::vector<Counts> results(w);
  std::vector<double> prep_s(w,0),row_s(w,0),pub_s(w,0),idle_s(w,0);
#pragma omp parallel num_threads(w)
  {int lane=omp_get_thread_num();need(omp_get_num_threads()==w,"missing direct lane");
   U i=0;
   for(;;){
    U claimed=0;const U first=hooks.row_claim(claimed);
    if(first!=~U(0)){
     const double t0=omp_get_wtime();
     for(U k=0;k<claimed;++k){const U j=first+k;auto& z=work[j];Counts c;
      DirectRows sink(hooks,z.row_begin,z.rows,n,j,lane,hooks.wave_starts_data(),hooks.starts_end(j),
                      hooks.group_first_row());
      expand<0>(z.job,plan.jobs[z.job],arena+z.start,z.prev,marks[lane],sink,c,z.len);
      z.writes=sink.writes;z.bytes=sink.bytes;add(results[lane],c);}
     hooks.row_done(claimed);
     row_s[lane]+=omp_get_wtime()-t0;continue;
    }
    i=hooks.prep_claim();
    if(i!=~U(0)){
     auto& z=work[i];Counts c;ByteBits sink;const double t0=omp_get_wtime();
     expand<2>(z.job,plan.jobs[z.job],arena+z.start,z.prev,marks[lane],sink,c,z.len);
     need(sink.rows==c.rows,"direct prepass row count");
     z.rows=c.rows;z.first_byte=sink.first;z.last_byte=sink.last;z.bits=std::move(sink.bits);
     hooks.prep_done(i);prep_s[lane]+=omp_get_wtime()-t0;
     const double tp=omp_get_wtime();hooks.publish();pub_s[lane]+=omp_get_wtime()-tp;continue;
    }
    const double tp=omp_get_wtime();
    if(hooks.publish()){pub_s[lane]+=omp_get_wtime()-tp;continue;}
    pub_s[lane]+=omp_get_wtime()-tp;
    if(hooks.finished())break;
    const double ti=omp_get_wtime();
    std::this_thread::sleep_for(std::chrono::microseconds(50));
    idle_s[lane]+=omp_get_wtime()-ti;
   }}
  hooks.wave_done();
  const U wave_rows=hooks.wave_rows();
  for(int lane=0;lane<w;++lane)add(totals,results[lane]);
  U writes=0,bytes=0;for(auto& z:work){writes+=z.writes;bytes+=z.bytes;max_piece_rows=std::max(max_piece_rows,z.rows);}
  sink_stats.writes+=writes;sink_stats.bytes+=bytes;direct_rows+=wave_rows;
  if(wave_base==0){
   // Row 0 is the END sentinel.  It is part of band 0's run/cut accounting but
   // is not produced by a job, so write it explicitly into its final group.
   Row first=row(n,0,v.end_predecessor());
   const std::pair<U,U>* starts=hooks.wave_starts_data();
   const U starts_n=hooks.starts_end(0);
   auto it=std::upper_bound(starts,starts+starts_n,U(0),[](U value,const std::pair<U,U>& p){return value<p.first;});
   need(it!=starts,"direct sentinel group");const U g=(it-1)->second;
   const auto& first_row=hooks.group_first_row();
   need(g<first_row.size() && first_row[g]==0,"direct sentinel group origin");
   pwrite_full(hooks.row_fd(g),&first,sizeof(first),0);hooks.note_group_first(g,unsigned(first.tag&511));
   ++sink_stats.writes;sink_stats.bytes+=sizeof(first);
  }
  wave_base+=wave_rows;
  double prep_sum=0,row_sum=0,pub_sum=0,idle_sum=0;
  for(int lane=0;lane<w;++lane){prep_sum+=prep_s[lane];row_sum+=row_s[lane];pub_sum+=pub_s[lane];idle_sum+=idle_s[lane];}
  std::fprintf(stderr,"PFP_DIRECT_WAVE wave=%llu ranges=%u slices=%zu lanes=%d rows=%llu row_writes=%llu row_bytes=%llu wave_wall=%.6f prep_lane_s=%.6f row_lane_s=%.6f publish_lane_s=%.6f idle_lane_s=%.6f\n",
   (unsigned long long)waves,(unsigned(lanes)),work.size(),w,(unsigned long long)wave_rows,
   (unsigned long long)writes,(unsigned long long)bytes,omp_get_wtime()-wave_start,
   prep_sum/w,row_sum/w,pub_sum/w,idle_sum/w);
 }
  void prepare(U max_slots,U grant,bool tiled,bool cache_order,Big extra=0,U* witness_reserve=nullptr){cached=cache_order;need(n<(U(1)<<43) && max_slots && !slots,"row ABI, repeated or empty arena");stop.check();slots=std::min(max_slots,v.stats.owned);

  // The per-band layouts, the tile bookkeeping and the arena all scale with the
  // REAL range count and slot count, which the caller's pre-plan cannot know.
  // Fit them exactly: if the caller's slot count overshoots, drop slots (the
  // planner then refines an oversized prefix instead of refusing the build).
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  const RowsFloor rows(v,ix,team,m,wide_lane);
#else
  const RowsFloor rows(v,team,ix.band_capacity(),ix.layout_capacity(),m,wide_lane);
#endif
  auto need_bytes=[&](U s){if(v.scratch_dir)return rows.bytes(s,team)+extra;
   return std::max<Big>(ix.array_bound,emit_arrays(n,m,team,ix.band_count(),ix.pages.count,s)+(learned?8*Big(learned->capacity()):0)+Big(ix.band_capacity()-ix.band_count())*sizeof(Band)+(tiled?tile_bytes(s,team):0)+(cached?team*finitecache::PER_LANE:0)+extra);};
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
   if(!slots){
#ifdef PFP_PAGED_ROUTE_DIRECTORY
    if(rows.bounded()){
     char msg[224];std::snprintf(msg,sizeof msg,"term=bounded_rows_floor required=%" PRIu64 " optional=%" PRIu64 " grant=%" PRIu64,
      narrow(rows.bytes(1,team)),narrow(extra),grant);
     route64::paged::refuse_directory("capacity_credit",msg);
    }
#endif
    std::fprintf(stderr,"PFP_ROWS_REFUSED fixed_plus_one_slot=%" PRIu64 " optional=%" PRIu64 " grant=%" PRIu64 "\n",narrow(rows.bytes(1,team)),narrow(extra),grant);rawview::refuse("rows anonymous arena");}}
  while (slots && want>grant) { U drop=U((want-grant)/(2*sizeof(Slot)))+1; slots=slots>drop?slots-drop:0; want=need_bytes(slots); }
  need(slots && want<=grant,"ordered stream array grant");arrays=narrow(want);
  if(v.scratch_dir){
   const U marks_b=narrow(rows.marks(slots,team));
   const U fixed_b=rows.fixed(),tile_b=rows.tile_controls_charged(slots,team),arena_b=narrow(2*sizeof(Slot)*Big(slots));
   // W115: the bounded 1-bit key-group marker is charged explicitly within
   // the declared 8 MiB LANE_MARGIN (per-lane worst case 2,763,107 B).
   const U marker_b=group_marker_bytes_lane(slots);
   if(marker_b>GROUP_MARKER_MAX_BYTES_PER_LANE)marker_refuse("per_lane_bytes",marker_b,GROUP_MARKER_MAX_BYTES_PER_LANE);
   if(marker_b>U(LANE_MARGIN))marker_refuse("lane_margin_bytes",marker_b,U(LANE_MARGIN));
   char wl[256];wl[0]=0;
   if(rows.wide_lane)std::snprintf(wl,sizeof wl," wide_lane=1 wide_lane_threads=%" PRIu64 " wide_lane_pool=%" PRIu64 " shared_once_bytes=%" PRIu64 " shared_lane_bytes=%" PRIu64,
    rows.wide_lane_threads,rows.wide_lane_pool,rows.shared_once,rows.shared_lane);
   std::fprintf(stderr,"RANGE_NATIVE_LANE_BUDGET phase=prepare slots=%" PRIu64 " arena_bytes=%" PRIu64 " marks_window_bytes=%" PRIu64 " fixed_bytes=%" PRIu64 " margin_bytes=%" PRIu64 " tile_bytes=%" PRIu64 " total_bytes=%" PRIu64 " grant=%" PRIu64 " key_group_marker_bytes=%" PRIu64 " key_group_marker_margin_slack=%" PRIu64 " key_group_marker_slots=%" PRIu64 " team=%llu%s\n",
    slots,arena_b,marks_b,fixed_b,U(LANE_MARGIN),tile_b,narrow(want),grant,
    marker_b,U(LANE_MARGIN)-marker_b,
    std::min<U>(slots,GROUP_MARKER_MAX_SLOTS_PER_LANE),(unsigned long long)team,wl);
  }
#ifdef PFP_PAGED_ROUTE_DIRECTORY
  if(ix.shared_plan){
   if(ix.shared_plan->slots!=slots){
    std::fprintf(stderr,"PFP_ROUTE_DIRECTORY_REFUSED kind=plan_geometry required=%" PRIu64 " budget=%" PRIu64 "\n",ix.shared_plan->slots,slots);
    rawview::refuse("shared route plan adopted at different slot geometry");}
   plan.adopt_shared(ix.shared_plan);++ix.plan_adopts;
  }else{plan.build(slots);++ix.plan_builds;}
#else
  plan.build(slots);
#endif
  job_prefix.assign(plan.jobs.size(),{});job_common_len.assign(plan.jobs.size(),0);}
 void emit_to(int sink,U through,bool tiled){const auto& jobs=plan.jobs;need(next_job<through && through<=jobs.size(),"epoch job coverage");stop.check();band.fd=sink;
  SlotArena arena,sort_tmp;arena.resize(slots);sort_tmp.resize(slots);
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
  if(!next_job && !direct){int flags=fcntl(sink,F_GETFL);need(flags>=0 && !fcntl(sink,F_SETFL,flags|O_NONBLOCK),"nonblocking row sink");Row first=row(n,0,v.end_predecessor());
   if(sideband && side_fd<0){uint32_t frame[2]={1,0};send_bytes(sink,frame,sizeof frame,stop,side_stats);} // END row, no suffix
   send(sink,&first,1,stop,sink_stats);
   // Transport observers need the sentinel row too: it is row 0 of band 0 and
   // can open the first run and the first group.  No bytes are changed.
   if(band.observe)(*band.observe)(0,&first,1,nullptr,0);}
  need(!direct || (!adopted && !next_job && tiled),"direct row admission starts at the first tiled range");
  U wave_base=0;
  for(U lo=next_job,hi=lo;lo<through;lo=hi){
   // One job scan sizes this wave's lane prefix. The vector is initially bounded
   // by the team/remaining jobs, then its logical size is the ACTUAL lane count;
   // no per-row allocation and no fixed 64-lane array.
   // A wave may contain several jobs per lane.  Ordering is a work queue,
   // so one exact/cheap job does not idle a lane while another lane sorts a
   // large job; the direct prepass/row scheduler already balances tiles.
   const U wave_job_cap=direct?std::max<U>(1,4*U(team)):U(team);
   std::vector<U> at(std::min<U>(wave_job_cap,through-lo)+1,0);U used=0,lane_count=0;
   while(lane_count<wave_job_cap && lo+lane_count<through){U d=jobs[lo+lane_count].exact?0:jobs[lo+lane_count].d;if(d>slots-used)break;used+=d;at[lane_count+1]=used;++lane_count;}
   hi=lo+lane_count;at.resize(lane_count+1);
   int lanes=int(lane_count);need(lanes>0,"empty wave");++waves;std::vector<Counts> stats(lanes);double ts=omp_get_wtime();double tc=cpu_now();
   std::vector<double> job_order_s(lanes,0);
   std::vector<DirectTilePlan> direct_plans(lanes);
   if(direct){
    // One dynamic work queue for the whole direct order stage: a job's
    // gather/radix work, its exact-tie batches (spawned by the job task), and
    // its tile plan are all claimable by any lane.  Exact batches are
    // contiguous run-aligned slices, so no corpus-proportional run metadata
    // exists and a lane's scratch stays inside its job's arena slice.
    std::vector<std::atomic<U>> tie_keycmp(lanes),tie_textcmp(lanes);
    for(int j=0;j<lanes;++j){tie_keycmp[j].store(0,std::memory_order_relaxed);tie_textcmp[j].store(0,std::memory_order_relaxed);}
#pragma omp parallel num_threads(team)
    {
#pragma omp single
     {
      for(int j=0;j<lanes;++j){
#pragma omp task firstprivate(j)
       {
        const double tj=omp_get_wtime();
#pragma omp taskgroup
        {
         order(lo+j,jobs[lo+j],arena.data()+at[j],sort_tmp.data()+at[j],stats[j],
               true,&tie_keycmp[j],&tie_textcmp[j]);
        }
        stats[j].keycmp=tie_keycmp[j].load(std::memory_order_relaxed);
        stats[j].textcmp=tie_textcmp[j].load(std::memory_order_relaxed);
        direct_plans[j]=plan_direct_tiles(lo+j,jobs[lo+j],at[j],at[j+1],arena.data());
        job_order_s[j]=omp_get_wtime()-tj;
       }
      }
     }
    }
    for(int j=0;j<lanes;++j)extended_cuts+=direct_plans[j].extended;
   }else{
#pragma omp parallel for num_threads(lanes) schedule(static,1)
    for(int j=0;j<lanes;++j)order(lo+j,jobs[lo+j],arena.data()+at[j],sort_tmp.data()+at[j],stats[j]);
   }
   sort_wall+=omp_get_wtime()-ts;sort_cpu+=cpu_now()-tc;
   if(direct){double mx=0,sum=0;int mj=0;for(int j=0;j<lanes;++j){sum+=job_order_s[j];if(job_order_s[j]>mx){mx=job_order_s[j];mj=j;}}
    std::fprintf(stderr,"PFP_ORDER_WAVE wave=%llu jobs=%d lanes=%d order_wall=%.6f job_sum=%.6f job_max=%.6f job_max_index=%d job_max_d=%llu job_max_band=%llu job_max_band_d=%llu job_max_gather=%.6f job_max_sort=%.6f\n",
     (unsigned long long)waves,lanes,int(team),omp_get_wtime()-ts,sum,mx,mj,
     (unsigned long long)jobs[lo+mj].d,(unsigned long long)jobs[lo+mj].band,
     (unsigned long long)ix.band(jobs[lo+mj].band).load.d,stats[mj].gather,stats[mj].sort);}
   ts=omp_get_wtime();tc=cpu_now();
   if(tiled){if(direct)order_wave_direct(*direct,lo,lanes,at,arena.data(),prev,marks,wave_base,direct_plans);
    else order_wave(sink,lo,lanes,at,arena.data(),prev,marks);
    stream_wall+=omp_get_wtime()-ts;stream_cpu+=cpu_now()-tc;for(auto& c:stats)add(totals,c);
    // Every range of this wave is fully written: the sink prefix is complete and its
    // boundaries are known, so this is a checkpoint point (and the only one).
    if(checkpoint)checkpoint(head+totals.rows,sink_stats.bytes,hi,prev);continue;}need(!direct,"direct row admission requires tiled emit");std::vector<Span> edges(lanes);std::vector<std::unique_ptr<Pipe>> pipes;
   for(int j=0;j<lanes;++j){edges[j]=prev;prev=jobs[lo+j].exact?jobs[lo+j].anchor:span(arena[at[j+1]-1]);pipes.emplace_back(std::make_unique<Pipe>(stop));}
   // All lanes are live (never a pool queued behind a blocked later range). Cat does no suffix comparisons.
   std::thread cat([&](){for(int j=0;j<lanes;++j)packets+=pipes[j]->cat(sink,jobs[lo+j].rows,sink_stats);});
#pragma omp parallel num_threads(lanes)
   {int j=omp_get_thread_num();need(omp_get_num_threads()==lanes,"missing emission lane");expand(lo+j,jobs[lo+j],arena.data()+at[j],edges[j],marks[j],*pipes[j],stats[j],jobs[lo+j].d);}
   cat.join();stream_wall+=omp_get_wtime()-ts;for(auto& p:pipes)queue_blocked+=p->blocked;
   for(auto& c:stats)add(totals,c);if(checkpoint)checkpoint(head+totals.rows,sink_stats.bytes,hi,prev);}
  next_job=through;stop.check();const U done=(adopted?adopted-1:0)+totals.rows;
  if(direct)need(direct_rows==totals.rows+(adopted?0:1) && (through<jobs.size()?done<n:done==n),"incomplete direct byte rows");
  else need(sink_stats.bytes==12*(totals.rows+(adopted?0:1)) && (through<jobs.size()?done<n:done==n),"incomplete byte rows");}
 void run(int sink,U max_slots,U grant,bool tiled=false,bool cache_order=false){prepare(max_slots,grant,tiled,cache_order);emit_to(sink,plan.jobs.size(),tiled);}
};
using Emit = EmitT<route64::Route,rawview::View>;
}
#include "finite_slice64.hpp"
