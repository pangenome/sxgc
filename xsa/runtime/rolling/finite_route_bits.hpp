#pragma once
// Ephemeral monotone postings for DISTINCT word offsets. Disk offsets are bytes, bit order LE.
#include "raw_rank_view64.hpp"
#include <algorithm>
#include <atomic>
#include <utility>
namespace route64 {
using rawview::U; using rawview::Big; using rawview::need; using rawview::refuse; using rawview::divup;
constexpr U PAGE=32, ANCHOR=512, BUF=512;
inline U narrow(Big x){need(x<=UINT64_MAX,"routing integer overflow");return U(x);}
inline U mask(unsigned b){return b==64?UINT64_MAX:(U(1)<<b)-1;}
inline U words(Big bits){return narrow((bits+63)/64);}
struct Shape { unsigned l=0; U low=0,high=0; }; // u64 words
inline Shape shape(U universe,U count){
 need(count<=universe,"posting count exceeds stripe universe");if(!count)return {};
 unsigned best=0;Big z=Big(count)+universe-1;
 for(unsigned l=1;l<64;++l){Big b=Big(count)*(l+1)+((universe-1)>>l);if(b<z){z=b;best=l;}}
 return {best,words(Big(count)*best),words(Big(count)+((universe-1)>>best))};
}
inline void transfer(int fd,bool wr,U at,void* data,U n){
 need(Big(at)+n<=INT64_MAX,"file offset overflow");
 for(U done=0;done<n;){auto p=(char*)data+done;ssize_t s=wr?pwrite(fd,p,n-done,at+done):pread(fd,p,n-done,at+done);
  if(s<0 && errno==EINTR)continue;
  need(s>0,wr?"short posting write":"short posting read");done+=U(s);}
}
struct Layout {
 U count=0, rows=0, low_at=0,high_at=0,used_high=0; Shape fmt;
 // Optional second extents for the subpage fragments. UINT64_MAX = legacy contiguous column.
 U low_tail=UINT64_MAX,high_tail=UINT64_MAX;
 U end()const{return narrow(Big(high_at)+8*Big(fmt.high));}
 void place(U at,U universe){fmt=shape(universe,count);low_at=at;high_at=narrow(Big(at)+8*Big(fmt.low));}
};
struct FdSink {
 int fd;
 void write(U at,const U* p,U n){if(n)transfer(fd,true,at,const_cast<U*>(p),8*n);}
};
// Bounded memory sink for staging encoded streams before one contiguous write.
struct MemSink {
 U* base;
 void write(U at,const U* p,U n){if(n)std::memcpy((char*)base+at,p,8*n);}
};
// Bounded resident window for a large shared payload mapping: when one lane's
// sink copies exceed local_budget, one thread releases the mapping's page-table
// entries with MADV_DONTNEED; MAP_SHARED dirty page-cache contents (the file
// data) are preserved (write-fault PTEs are dirty, and zap marks the folio
// dirty), and later writes fault the same pages back.
struct PayloadRelease {
 std::atomic<U> epoch{0};
 std::atomic<unsigned> lock{0};
 const void* base=nullptr;
 U bytes=0,local_budget=UINT64_MAX;
};
// Runtime payload sink: writes into a shared payload mapping when present,
// otherwise the exact fd path. Offsets are byte offsets in the payload file.
struct PayloadSink {
 U* base=nullptr;int fd=-1;
 PayloadRelease* release=nullptr;
 mutable U pending=0,seen_epoch=0;
 void write(U at,const U* p,U n)const{
  if(!n)return;
  if(base){
   std::memcpy((char*)base+at,p,8*n);
   if(release){
    pending+=8*n;
    if(pending>=release->local_budget){
     const U e=release->epoch.load(std::memory_order_relaxed);
     if(e!=seen_epoch){pending=0;seen_epoch=e;}
     else if(release->lock.exchange(1,std::memory_order_acquire)==0){
      const U cur=release->epoch.load(std::memory_order_relaxed);
      if(cur==seen_epoch){
       (void)madvise(const_cast<void*>(release->base),size_t(release->bytes),MADV_DONTNEED);
       const U ne=cur+1;
       release->epoch.store(ne,std::memory_order_release);
       release->lock.store(0,std::memory_order_release);
       pending=0;seen_epoch=ne;
      }else{
       release->lock.store(0,std::memory_order_release);
       pending=0;seen_epoch=cur;
      }
     }
    }
   }
  }else transfer(fd,true,at,const_cast<U*>(p),8*n);
 }
};
template<unsigned N> struct PostingBuffer {
 std::array<U,N> buf; U used=0,sent=0;
 template<class Sink> void flush_sink(Sink& sink,U at){if(used){sink.write(at+8*sent,buf.data(),used);sent+=used;used=0;}}
 template<class Sink> void put_sink(Sink& sink,U at,U cap,U x){need(sent+used<cap,"EF slice overflow");buf[used++]=x;if(used==N)flush_sink(sink,at);}
 void flush(int fd,U at){FdSink sink{fd};flush_sink(sink,at);}
 void put(int fd,U at,U cap,U x){need(sent+used<cap,"EF slice overflow");buf[used++]=x;if(used==N)flush(fd,at);}
};
using OutBuf=PostingBuffer<BUF>;
template<unsigned N> struct PostingEncoder {
 PostingBuffer<N> low,high;U seen=0,prev=0,low_word=0,high_word=0,hi_index=0;unsigned filled=0;
 template<class Sink> void put_sink(Sink& sink,const Layout& s,U universe,U x,const rawview::Stop& stop){
  need(x<universe && (!seen || prev<x) && seen<s.count,"posting order/extent");prev=x;
  unsigned l=s.fmt.l;if(l){U v=x&mask(l);unsigned room=64-filled;low_word|=v<<filled;
   if(l>=room){low.put_sink(sink,s.low_at,s.fmt.low,low_word);low_word=l==room?0:v>>room;filled=l-room;}else filled+=l;}
  U bit=narrow(Big(x>>l)+seen),w=bit/64;
  while(hi_index<w){high.put_sink(sink,s.high_at,s.fmt.high,high_word);high_word=0;++hi_index;if(!(hi_index%65536))stop.check();}
  high_word|=U(1)<<(bit%64);++seen;
 }
 template<class Sink> void finish_sink(Sink& sink,Layout& s){need(seen==s.count,"missing postings");if(filled)low.put_sink(sink,s.low_at,s.fmt.low,low_word);
  if(seen)high.put_sink(sink,s.high_at,s.fmt.high,high_word);
  // Whole-page interiors have exclusive file pages. Leave only the packed end fragments
  // for a single sequential writer; a short high stream can also end inside its own interior.
  if(s.low_tail==UINT64_MAX || low.sent<s.fmt.low/BUF*BUF)low.flush_sink(sink,s.low_at);
  if(s.high_tail==UINT64_MAX || high.sent<s.fmt.high/BUF*BUF)high.flush_sink(sink,s.high_at);
  s.used_high=high.sent+high.used;need(low.sent+low.used==s.fmt.low && s.used_high<=s.fmt.high,"EF extents");}
 void put(int fd,const Layout& s,U universe,U x,const rawview::Stop& stop){FdSink sink{fd};put_sink(sink,s,universe,x,stop);}
 void finish(int fd,Layout& s){FdSink sink{fd};finish_sink(sink,s);}
};
using Encoder=PostingEncoder<BUF>;
struct InBuf {
 int fd;U pos=0,end,at,full,tail;std::array<U,BUF> buf;U index=0,size=0;
 InBuf(int file,U start,U used,U capacity,U fragment):fd(file),end(used),at(start),full(fragment==UINT64_MAX?capacity:capacity/BUF*BUF),tail(fragment){need(used<=capacity,"read outside posting slice");}
 U get(){if(index==size){need(pos<end,"truncated posting bits");bool main=pos<full;U edge=main?std::min(full,end):end;size=std::min<U>(BUF,edge-pos);
   transfer(fd,false,main?at+8*pos:tail+8*(pos-full),buf.data(),8*size);pos+=size;index=0;}return buf[index++];}
 bool empty()const{return pos==end && index==size;}
};
// Encoder buffer rung: a larger N batches more EF words per sink write at the
// cost of more per-range memory. Rungs are ordered largest first.
struct EncoderRung { unsigned words; U bytes; };
struct EncoderRungChoice { unsigned words=0; U lanes=0; Big per=0; };
inline constexpr std::array<EncoderRung,7> ENCODER_RUNGS{{
 {BUF,sizeof(PostingEncoder<BUF>)},
 {256,sizeof(PostingEncoder<256>)},
 {128,sizeof(PostingEncoder<128>)},
 {64,sizeof(PostingEncoder<64>)},
 {32,sizeof(PostingEncoder<32>)},
 {8,sizeof(PostingEncoder<8>)},
 {1,sizeof(PostingEncoder<1>)},
}};
// Pick the largest encoder rung that fits `team` lanes inside `grant`; when no
// rung reaches the full team, pick the one with the most lanes (ties keep the
// larger buffer). A zero `lanes` result means not even one encoder fits.
inline EncoderRungChoice choose_encoder_rung(const EncoderRung* rungs,size_t n,int team,U ranges,Big fixed,Big grant){
 EncoderRungChoice best{};
 for(size_t i=0;i<n;++i){
  const Big per=Big(ranges)*rungs[i].bytes+2*sizeof(InBuf);
  if(fixed+per>grant)continue;
  const U lanes=std::min<U>(U(team),U((grant-fixed)/per));
  if(!lanes)continue;
  if(lanes==U(team))return {rungs[i].words,lanes,per};
  if(lanes>best.lanes)best={rungs[i].words,lanes,per};
 }
 return best;
}
// In-memory word source with the same sequential semantics as InBuf. Words are
// stored in one packed run: main extent words then any tail-fragment words.
struct MemBuf {
 const U* words;U pos=0,end;
 MemBuf(const U* w,U n):words(w),end(n){}
 U get(){need(pos<end,"truncated posting bits");return words[pos++];}
 bool empty()const{return pos==end;}
};
// Mapped payload word source with InBuf's main-extent/tail-fragment split.
// `main_at`/`tail_at` are the Layout's byte offsets in the payload file.
struct MapBuf {
 const U* base=nullptr;U main_at=0,main_words=0,tail_at=UINT64_MAX,tail_words=0,pos=0;
 U get(){const U n=main_words+tail_words;need(pos<n,"truncated posting bits");
  const U w=pos<main_words?base[main_at/8+pos]:base[tail_at/8+(pos-main_words)];++pos;return w;}
 bool empty()const{return pos==main_words+tail_words;}
};
inline MapBuf layout_low_source(const U* base,const Layout& s){
 const U full=s.low_tail==UINT64_MAX?s.fmt.low:(s.fmt.low/BUF)*BUF;
 return MapBuf{base,s.low_at,full,s.low_tail,s.fmt.low-full};
}
inline MapBuf layout_high_source(const U* base,const Layout& s){
 const U full=(s.fmt.high/BUF)*BUF;
 const U main=s.high_tail==UINT64_MAX?s.used_high:std::min(s.used_high,full);
 return MapBuf{base,s.high_at,main,s.high_tail,s.used_high-main};
}
// Exact byte ranges a Layout's two EF streams occupy: low main + low tail then
// high main + high tail. InBuf reads the main extent up to a whole-BUF boundary
// when a tail fragment is present; the remainder lives at the tail offset.
inline int layout_read_ranges(const Layout& s,U off[4],U w[4]){
 int n=0;
 const U low_full=s.low_tail==UINT64_MAX?s.fmt.low:(s.fmt.low/BUF)*BUF;
 const U low_tail_words=s.fmt.low-low_full;
 const U high_full=(s.fmt.high/BUF)*BUF;
 const U high_main=s.high_tail==UINT64_MAX?s.used_high:(s.used_high<high_full?s.used_high:high_full);
 const U high_tail_words=s.used_high-high_main;
 if(low_full){off[n]=s.low_at;w[n]=low_full;++n;}
 if(low_tail_words){off[n]=s.low_tail;w[n]=low_tail_words;++n;}
 if(high_main){off[n]=s.high_at;w[n]=high_main;++n;}
 if(high_tail_words){off[n]=s.high_tail;w[n]=high_tail_words;++n;}
 return n;
}
inline U layout_read_words(const Layout& s){U off[4],w[4];const int n=layout_read_ranges(s,off,w);U total=0;for(int i=0;i<n;++i)total+=w[i];return total;}
template<class LowS,class HighS,class Visit> void decode_with(const Layout& s,U universe,const rawview::Stop& stop,LowS& low,HighS& high,Visit visit){
 U bits=0,seen=0,prev=0;unsigned have=0,l=s.fmt.l;
 for(U w=0;w<s.used_high;++w){if(!(w%65536))stop.check();for(U m=high.get();m;m&=m-1){
   if(!(seen%65536))stop.check();
   U select=narrow(Big(w)*64+std::countr_zero(m));need(seen<s.count && select>=seen,"excess high bits");
   U v=bits;if(have<l){unsigned want=l-have;U next=low.get();v|=next<<have;bits=next>>want;have=64-want;}
   else {bits>>=l;have-=l;}
   U x=narrow((Big(select-seen)<<l)|(v&mask(l)));need(x<universe && (!seen || prev<x),"malformed EF position");visit(x);prev=x;++seen;
  }}need(seen==s.count && high.empty() && low.empty() && !bits,"posting count/low padding");
}
template<class Visit> void decode(int fd,const Layout& s,U universe,const rawview::Stop& stop,Visit visit){
 InBuf low(fd,s.low_at,s.fmt.low,s.fmt.low,s.low_tail),high(fd,s.high_at,s.used_high,s.fmt.high,s.high_tail);
 decode_with(s,universe,stop,low,high,visit);
}
template<class Visit> void decode_mapped(const U* base,const Layout& s,U universe,const rawview::Stop& stop,Visit visit){
 MapBuf low=layout_low_source(base,s),high=layout_high_source(base,s);
 decode_with(s,universe,stop,low,high,visit);
}
// Exact subrange decode of a contiguous layout: postings [k0,k1) starting at
// high word `word` with bits below `bit` masked. `marks` are increasing posting
// indices (marks[0]==0) whose high-word/bit positions are computed in one
// sequential high-stream scan. Same token sequence as decode().
struct ChunkBound {U word=0;unsigned bit=0;};
inline void layout_chunk_bounds(int fd,const Layout& s,const U* marks,size_t n,ChunkBound* out,const rawview::Stop& stop){
 need(s.low_tail==UINT64_MAX && s.high_tail==UINT64_MAX,"chunked decode requires contiguous layout");
 need(n>=1 && marks && marks[0]==0 && marks[n-1]<s.count,"chunk boundary marks");
 for(size_t i=1;i<n;++i)need(marks[i]>marks[i-1] && marks[i]<s.count,"chunk boundary order");
 out[0]={0,0};if(n==1)return;
 InBuf high(fd,s.high_at,s.used_high,s.fmt.high,UINT64_MAX);
 U seen=0;size_t ti=1;
 for(U w=0;w<s.used_high && ti<n;++w){
  if(!(w%65536))stop.check();
  U m=high.get();U c=U(std::popcount(m));
  while(ti<n && seen+c>marks[ti]){
   U mm=m;U k=marks[ti]-seen;for(U j=0;j<k;++j)mm&=mm-1;
   out[ti]={w,unsigned(std::countr_zero(mm))};++ti;
  }
  seen+=c;
 }
 need(ti==n,"chunk boundaries present");
}
template<unsigned N,class Visit> inline void decode_chunk_batch(int fd,const Layout& s,ChunkBound b,U k0,U k1,U universe,const rawview::Stop& stop,Visit run){
 need(s.low_tail==UINT64_MAX && s.high_tail==UINT64_MAX,"chunked decode requires contiguous layout");
 need(k0<k1 && k1<=s.count && b.word<s.used_high && b.bit<64,"chunk decode range");
 InBuf high(fd,s.high_at+8*b.word,s.used_high-b.word,s.fmt.high-b.word,UINT64_MAX);
 const unsigned l=s.fmt.l;
 U low_q=0;unsigned low_r=0;U bits=0;unsigned have=0;
 if(l){
  U low_bit=k0*U(l);low_q=low_bit/64;low_r=unsigned(low_bit%64);
  need(low_q<s.fmt.low,"chunk low extent");
  if(low_r){InBuf first(fd,s.low_at+8*low_q,1,1,UINT64_MAX);U word=first.get();bits=word>>low_r;have=64-low_r;}
 }
 U startw=l?(low_r?low_q+1:low_q):0;
 U low_used=(l && startw<s.fmt.low)?s.fmt.low-startw:0;
 InBuf low(fd,(l && startw<s.fmt.low)?s.low_at+8*startw:s.low_at,low_used,low_used,UINT64_MAX);
 std::array<U,N> tokens;U used=0,seen=k0,prev=0,done=0;bool first=true;const U want=k1-k0;
 for(U w=0;w<s.used_high-b.word && done<want;++w){
  if(!(w%65536))stop.check();
  U m=high.get();
  if(w==0 && b.bit)m&=(~U(0)<<b.bit);
  for(;m && done<want;m&=m-1){
   if(!(done%65536))stop.check();
   U select=narrow(Big((b.word+w))*64+Big(std::countr_zero(m)));
   need(select>=seen,"excess high bits");
   U v=0;
   if(l){v=bits;if(have<l){unsigned wantb=l-have;U next=low.get();v|=next<<have;bits=next>>wantb;have=64-wantb;}else{bits>>=l;have-=l;}}
   U x=narrow((Big(select-seen)<<l)|(v&mask(l)));
   need(x<universe && (first || prev<x),"malformed EF position");
   tokens[size_t(used++)]=x;prev=x;first=false;++seen;++done;
   if(used==N){run(tokens.data(),used);used=0;}
  }
 }
 if(used)run(tokens.data(),used);
 need(done==want && seen==k1,"chunk posting count");
}
// Virtual layout: one 32-slot base page PER RANK (even non-heads); an owned stride s
// at a head gets floor((s-1)/32) EXTRA pages. Thus pos -> (rank,offset) without a
// dictionary start vector or a cursor per owned byte. 1=extra, 0=rank's base page.
struct Pages {
 struct Anchor {U extra,base;};rawview::Mem flags_mem,dir_mem;U* flags=nullptr;Anchor* dir=nullptr;U count=0;
 // Sparse local rank universe (lexical superbands): base pages exist only for
 // selected heads.  base_ranks maps the compact base-page ordinal to the
 // unchanged global occurrence rank; empty for the dense global rank view.
 std::vector<U> base_ranks;
 static Big bytes(U p){return Big(8)*divup(p,64)+Big(sizeof(Anchor))*divup(p,ANCHOR);}
 void allocate(U p,const char* scratch=nullptr){need(p && Big(p)*PAGE<=UINT64_MAX,"virtual page universe");count=p;flags_mem.work(Big(8)*divup(p,64),scratch,"page-flags",MADV_SEQUENTIAL);flags=flags_mem.words();
  dir_mem.work(Big(sizeof(Anchor))*divup(p,ANCHOR),scratch,"page-anchors",MADV_SEQUENTIAL);dir=static_cast<Anchor*>(dir_mem.ptr);}
 void extras(U start,U len,const rawview::Stop& stop){need(start<=count && len<=count-start,"extra page bounds");
  for(U end=start+len;start<end;){if(len>65536 && !(start%65536))stop.check();unsigned b=start%64,num=std::min<U>(64-b,end-start);U v=mask(num)<<b;
   need(!(__atomic_fetch_or(&flags[start/64],v,__ATOMIC_RELAXED)&v),"duplicate extra page");start+=num;}}
 void finish(U m,const rawview::Stop& stop){U extras=0,base=0;
  for(U w=0;w<divup(count,64);++w){if(!(w%65536))stop.check();if(w%8==0)dir[w/8]={extras,base};
   U valid=mask(std::min<U>(64,count-64*w)),x=flags[w];need(!(x&~valid),"extra padding");extras+=std::popcount(x);
   if(U bases=(~x)&valid)base=64*w+std::bit_width(bases)-1;}
  const bool sparse=!base_ranks.empty();
  need(!(flags[0]&1) && count-extras==(sparse?U(base_ranks.size()):m),"rank base coverage");
  if(sparse){U prev=0;for(U r:base_ranks){need(r>prev && r<=m,"local base rank order");prev=r;}}
}
 static std::pair<U,U> in_anchor(U token,const U* flags,Anchor anchor,const U* base_ranks=nullptr,U base_count=0){U page=token/PAGE,w=page/64,first=w-w%8;
  U x=flags[w-first],part=mask(unsigned(page%64+1)),extra=anchor.extra,base=anchor.base;
  for(U j=first;j<w;++j){U f=flags[j-first];extra+=std::popcount(f);if(~f)base=64*j+std::bit_width(~f)-1;}
  extra+=std::popcount(x&part);if(U f=(~x)&part)base=64*w+std::bit_width(f)-1;
  need(base<=page && extra<=page,"invalid page anchor");
  if(base_ranks){U idx=page-extra;need(idx<base_count,"local page rank extent");return {base_ranks[idx],PAGE*(page-base)+(token%PAGE)};}
  return {page+1-extra,PAGE*(page-base)+(token%PAGE)};}
 std::pair<U,U> locate(U token)const{U page=token/PAGE;need(page<count,"token outside page index");U z=page/ANCHOR;return in_anchor(token,&flags[8*z],dir[z],base_ranks.empty()?nullptr:base_ranks.data(),U(base_ranks.size()));}
 bool extra_page(U page)const{return (flags[page/64]>>(page%64))&1;}
};
}
