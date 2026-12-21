#pragma once
// Parse-start navigation with a one-based inverse. Rolling reads immutable
// RAW; PFP rows reads the lexical type file and parse instead. No byte SA spool.
#include "view64_proof.hpp"
#include "pfp_trigger.hpp"
#include "../pfp/columns.hpp"
#include "../lane_limit.hpp"
#include <array>
#include <bit>
#include <cerrno>
#include <cinttypes>
#include <climits>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <limits>
#include <string>
#include <vector>
#include <dirent.h>
#include <fcntl.h>
#include <omp.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/types.h>
#include <unistd.h>
namespace rawview {
using U=uint64_t;using Big=__uint128_t;constexpr U W=xsa_pfp::width,B=64;
static_assert(sizeof(size_t)==8 && sizeof(off_t)==8 && std::endian::native==std::endian::little);
[[noreturn]] inline void refuse(const char* s){std::fprintf(stderr,"raw_rank_view64 refused: %s\n",s);std::_Exit(75);}
inline void need(bool x,const char* s){if(!x)refuse(s);}
// A scratch-file refusal must name its own cause: a rerun of a large cell costs most of
// an hour, so the message has to separate EMFILE from ENOSPC, EEXIST and ENOENT without
// another run. These gather what a bare open() message cannot: the fd limit, how many
// descriptors this process already holds, and the free space under the path.
inline const char* io_cause(int e){
 switch(e){case EMFILE:case ENFILE:return "descriptor exhaustion, not space";
  case ENOSPC:case EDQUOT:return "filesystem full, not descriptors";
  case EEXIST:return "a stale file holds the name (O_EXCL)";
  case ENOENT:return "missing directory component";
  case EACCES:case EPERM:return "permission";
  case EROFS:return "read-only filesystem";
  case EFBIG:case EOVERFLOW:return "extent beyond the filesystem/file limit";
  default:return "uncategorized io error";}}
struct FdState {U soft=0,hard=0,live=0;};
inline FdState fd_state(){
 FdState s{};struct rlimit r{};
 if(!getrlimit(RLIMIT_NOFILE,&r)){s.soft=U(r.rlim_cur==RLIM_INFINITY?~U(0):r.rlim_cur);s.hard=U(r.rlim_max==RLIM_INFINITY?~U(0):r.rlim_max);}
 if(DIR* d=opendir("/proc/self/fd")){while(dirent* e=readdir(d))if(e->d_name[0]!='.')++s.live;closedir(d);}
 return s;}
// Raise THIS process's soft descriptor limit toward the hard one; children inherit it.
// A payload open that lands on the limit is reported, never guessed at.
inline FdState raise_fd_limit(U want){
 FdState before=fd_state();struct rlimit r{};
 if(!getrlimit(RLIMIT_NOFILE,&r) && r.rlim_cur!=RLIM_INFINITY && (r.rlim_max==RLIM_INFINITY || U(r.rlim_cur)<want)){
  struct rlimit set=r;U top=(r.rlim_max==RLIM_INFINITY)?want:std::min<U>(U(r.rlim_max),want);set.rlim_cur=rlim_t(top);
  if(setrlimit(RLIMIT_NOFILE,&set))std::fprintf(stderr,"PFP_FD_LIMIT setrlimit failed errno=%d: %s (soft=%llu)\n",errno,std::strerror(errno),(unsigned long long)before.soft);}
 FdState after=fd_state();
 std::fprintf(stderr,"PFP_FD_LIMIT soft_before=%llu soft_after=%llu hard=%llu live_fds=%llu want=%llu\n",
  (unsigned long long)before.soft,(unsigned long long)after.soft,(unsigned long long)after.hard,(unsigned long long)after.live,(unsigned long long)want);
 return after;}
struct FsFree {bool known=false;U free_bytes=0,total_bytes=0;};
inline FsFree fs_free(const char* path){ // statvfs of the DIRECTORY the path lands in
 FsFree f{};std::string dir(path?path:"");auto slash=dir.rfind('/');
 dir=slash==std::string::npos?std::string("."):(slash?dir.substr(0,slash):std::string("/"));
 struct statvfs v{};if(!statvfs(dir.c_str(),&v)){f.known=true;f.free_bytes=U(v.f_bavail)*U(v.f_frsize);f.total_bytes=U(v.f_blocks)*U(v.f_frsize);}
 return f;}
// Low-overhead process accounting read only at phase boundaries: logical IO
// calls, block IO, page faults and peak RSS. Temporary scratch is unlinked, so
// /proc/self/io is the only cumulative device counter available in-process.
struct ProcIo {U rchar=0,wchar=0,syscr=0,syscw=0,read_bytes=0,write_bytes=0;
 U minflt=0,majflt=0,inblock=0,oublock=0,maxrss_kib=0;};
inline ProcIo proc_io(){
 ProcIo p{};if(FILE* f=std::fopen("/proc/self/io","r")){char line[128];
  while(std::fgets(line,sizeof line,f)){char key[32]={};unsigned long long v=0;
   if(std::sscanf(line,"%31s %llu",key,&v)==2){
    if(!std::strcmp(key,"rchar:"))p.rchar=v;else if(!std::strcmp(key,"wchar:"))p.wchar=v;
    else if(!std::strcmp(key,"syscr:"))p.syscr=v;else if(!std::strcmp(key,"syscw:"))p.syscw=v;
    else if(!std::strcmp(key,"read_bytes:"))p.read_bytes=v;else if(!std::strcmp(key,"write_bytes:"))p.write_bytes=v;
   }}std::fclose(f);}
 struct rusage ru{};if(!getrusage(RUSAGE_SELF,&ru)){p.minflt=U(ru.ru_minflt);p.majflt=U(ru.ru_majflt);
  p.inblock=U(ru.ru_inblock);p.oublock=U(ru.ru_oublock);p.maxrss_kib=U(ru.ru_maxrss);}
 return p;}
struct ProcMem {U pss_anon=0,pss_file=0,pss_shmem=0,rss=0,anon=0,vm_hwm=0;};
inline ProcMem proc_mem(){
 ProcMem m{};if(FILE* f=std::fopen("/proc/self/smaps_rollup","r")){char line[160];
  while(std::fgets(line,sizeof line,f)){char key[48]={};unsigned long long v=0;char unit[8]={};
   if(std::sscanf(line,"%47[^:]: %llu %7s",key,&v,unit)>=2){
    if(!std::strcmp(key,"Pss_Anon"))m.pss_anon=v;else if(!std::strcmp(key,"Pss_File"))m.pss_file=v;
    else if(!std::strcmp(key,"Pss_Shmem"))m.pss_shmem=v;else if(!std::strcmp(key,"Rss"))m.rss=v;
    else if(!std::strcmp(key,"Anonymous"))m.anon=v;
   }}std::fclose(f);}
 if(FILE* f=std::fopen("/proc/self/status","r")){char line[160];
  while(std::fgets(line,sizeof line,f)){char key[48]={};unsigned long long v=0;
   if(std::sscanf(line,"%47[^:]: %llu",key,&v)==2 && !std::strcmp(key,"VmHWM"))m.vm_hwm=v;
  }std::fclose(f);}
 return m;}
inline void io_fields(const char* path,int err,U requested,const char* budget){
 FdState f=fd_state();FsFree s=fs_free(path);std::string dir(path?path:"");auto slash=dir.rfind('/');
 dir=slash==std::string::npos?std::string("."):(slash?dir.substr(0,slash):std::string("/"));
 std::fprintf(stderr,"  cause=%s errno=%d (%s)\n",io_cause(err),err,std::strerror(err));
 std::fprintf(stderr,"  path=%s\n  scratch_dir=%s\n",path?path:"(null)",dir.c_str());
 {struct stat p{},q{};const bool d=!stat(dir.c_str(),&p);const bool e=path && !stat(path,&q);
  std::fprintf(stderr,"  parent_exists=%u parent_is_dir=%u file_already_exists=%u",unsigned(d),unsigned(d&&S_ISDIR(p.st_mode)),unsigned(e));
  if(e)std::fprintf(stderr," stale_bytes=%llu",(unsigned long long)U(q.st_size));
  std::fprintf(stderr,"\n");}
 std::fprintf(stderr,"  fds: rlimit_nofile soft=%llu hard=%llu live=%llu counted=/proc/self/fd\n",
  (unsigned long long)f.soft,(unsigned long long)f.hard,(unsigned long long)f.live);
 if(s.known)std::fprintf(stderr,"  space: free=%llu total=%llu bytes at the path's directory (statvfs), requested extent=%llu\n",
  (unsigned long long)s.free_bytes,(unsigned long long)s.total_bytes,(unsigned long long)requested);
 else std::fprintf(stderr,"  space: statvfs of the path's directory failed, requested extent=%llu\n",(unsigned long long)requested);
 std::fprintf(stderr,"  budget: %s\n",budget?budget:"(none)");}
[[noreturn]] inline void refuse_file(const char* what,const char* path,int err,U requested,const char* budget){
 std::fprintf(stderr,"raw_rank_view64 refused: %s\n",what);io_fields(path,err,requested,budget);std::_Exit(75);}
inline void note_file(const char* what,const char* path,int err,U requested,const char* budget){
 std::fprintf(stderr,"raw_rank_view64 note: %s\n",what);io_fields(path,err,requested,budget);}
inline U divup(U n,U d){return n/d+U(n%d!=0);}
inline U cut(U n,U i,U t){return U(Big(n)*i/t);}
inline unsigned width(U max){return std::max(1u,unsigned(divup(std::bit_width(max),8)));}
inline U extent(Big n){need(n>0 && n<=PTRDIFF_MAX,"address extent");return U(n);}
inline U budget(U n,U m,U team){need(n && m && m<=n && team && team<=xsa_limits::WORKERS && Big(m)*8<=INT64_MAX,"invalid geometry");
 Big p=width(n),r=width(m),blocks=divup(m,B);
 return extent(n+(p+r)*m+8*blocks+std::max(8*Big(divup(n,64)),p*m+16*blocks)+(4<<20)+team*(2<<20));}
struct Stop {const char* path;U end;void check()const{if(!path)return;if(std::time(nullptr)>=time_t(end)||access(path,F_OK)==0||errno!=ENOENT)refuse("deadline/stop");}};
struct Mem {
 void* ptr=MAP_FAILED;U size=0;
 Mem()=default;Mem(const Mem&)=delete;Mem(Mem&& o) noexcept:ptr(o.ptr),size(o.size){o.ptr=MAP_FAILED;o.size=0;}~Mem(){drop();}
 void drop(){if(ptr!=MAP_FAILED){need(!munmap(ptr,size),"unmap");ptr=MAP_FAILED;size=0;}}
 void open(Big bytes,int fd=-1){need(ptr==MAP_FAILED,"map lifetime");size=extent(bytes);ptr=mmap(nullptr,size,fd<0?PROT_READ|PROT_WRITE:PROT_READ,MAP_PRIVATE|(fd<0?MAP_ANONYMOUS:0),fd,0);need(ptr!=MAP_FAILED,"mapping");
  // Anonymous scratch is read at random over gigabytes. This host only grants
  // huge pages on request, so an unadvised mapping stays on 4 KiB pages and
  // every row misses the TLB; ask for huge pages for anonymous mappings.
  if(fd<0) (void)madvise(ptr,size,MADV_HUGEPAGE);}
 // Only the PFP rows path supplies a scratch directory. A shared, regular
 // file can be written back and reclaimed without swap (unlike a memfd).
 void work(Big bytes,const char* dir,const char* column,int advice){
  if(!dir){open(bytes);return;}
  need(ptr==MAP_FAILED,"scratch map lifetime");size=extent(bytes);
  std::string path=std::string(dir)+"/.rows-"+column+"-XXXXXX";
  int fd=mkostemp(path.data(),O_CLOEXEC);
  if(fd<0)refuse_file("create rows column",path.c_str(),errno,size,column);
  if(unlink(path.c_str()))refuse_file("unlink rows column",path.c_str(),errno,size,column);
  int e=posix_fallocate(fd,0,off_t(size)); // refuse ENOSPC now, not SIGBUS mid-scatter
  if(e)refuse_file("reserve rows column",path.c_str(),e,size,column);
  ptr=mmap(nullptr,size,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
  if(ptr==MAP_FAILED)refuse_file("map rows column",path.c_str(),errno,size,column);
  need(!close(fd),"close mapped rows column");advise(advice);
 }
 void advise(int how){need(!madvise(ptr,size,how),"rows mapping advice");}
 U* words(){return (U*)ptr;}const uint8_t* bytes()const{return (const uint8_t*)ptr;}
};
struct Input {
 int fd;U size;
 explicit Input(const char* path):fd(::open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK)){struct stat s{};need(fd>=0 && !fstat(fd,&s) && S_ISREG(s.st_mode) && s.st_size>0,"nonempty regular input");size=U(s.st_size);}
 Input(const Input&)=delete;~Input(){close(fd);}
};
// Each slot owns exactly w bytes, so distinct slots can be filled simultaneously even when unaligned.
// Do not over-read a final slot or store a padded eight-byte word over a neighboring field.
struct Column {
 Mem mem;unsigned w=0;U limit=0;
 void open(U n,U max,const char* dir=nullptr,const char* name=nullptr){w=width(max);limit=max;mem.work(Big(n)*w,dir,name,MADV_RANDOM);}
 // W110: fixed-width column loads/stores use the inline xsacol::load/store width
 // switch (single inline load for the common 4/5-byte widths) instead of a
 // runtime-length std::memcpy; identical little-endian bytes.
 U get(U i)const{return xsacol::load(mem.bytes()+i*w,w);}
 void set(U i,U v){need(v<=limit,"column value outside universe");xsacol::store((uint8_t*)mem.ptr+i*w,v,w);}
};
struct Reader {
 int fd;U pos,end,cursor=0,len=0;std::array<U,8192> buf;
 U get(){if(cursor==len){need(pos<end,"rank read overrun");len=std::min<U>(end-pos,buf.size());cursor=0;
   for(U done=0;done<8*len;){auto z=pread(fd,(uint8_t*)buf.data()+done,8*len-done,8*pos+done);if(z<0 && errno==EINTR)continue;need(z>0,"short rank input");done+=z;}pos+=len;}
  return buf[cursor++];}
};
struct RankReader {
 int fd;U offset,pos,end,cursor=0,len=0;unsigned w;std::array<U,8192> buf;std::array<uint8_t,8192*8> raw;
 RankReader(int fd_,U offset_,U begin,U end_,unsigned w_):fd(fd_),offset(offset_),pos(begin),end(end_),w(w_){}
 U get(){if(cursor==len){need(pos<end,"rank read overrun");len=std::min<U>(end-pos,buf.size());cursor=0;
   need(xsacol::pread_all(fd,offset+pos*U(w),raw.data(),len*U(w)),"short rank input");
   for(U i=0;i<len;++i)buf[size_t(i)]=xsacol::load(raw.data()+i*w,w);pos+=len;}
  return buf[cursor++];}
};
using xsa_pfp::trigger;
struct Stats {
 U groups=0,owned=0,tape=0,high=0,max_h=0;Big extended=0,carried=0;
 double scan=0,scatter=0,groups_s=0,plcp=0,minima=0,build=0;
};
// Local from_parse() subphase ledger, kept off View so control_bytes()/slot
// capacity accounting cannot change with logging.
struct ViewPhaseTimes {double vocab_open=0,columns_open=0,census=0,scatter=0,aligned_open=0,plcp=0,rmq=0;};
struct Shard {U group_count=0,owned=0,bytes=0,last_width=0,begin_key=0,carry_key=0;};
struct Word {U p,len,next;};
#ifdef PFP_PARALLEL_ROUTE_REFINE
// The refinement paths need only the owned text span, never the successor rank.
struct WordSpan {U p=0,len=0;};
#endif
// Byte-level rows navigation. Ordinals follow the parse (not suffix rank).
// The starts column permits a carried PLCP to skip directly into a later
// occurrence without walking a long shared prefix again. All variable-size
// columns here are regular file mappings under the stage scratch.
struct TypeTape {
 const U* offsets=nullptr;const uint8_t* bytes=nullptr;
 Mem parse,meta;Column ordinal,starts;U m=0,terminal=0,k=0;unsigned pw=0,fw=0,sw=0;
 U id(U j)const{return xsacol::load(parse.bytes()+xsacol::HEADER+j*U(pw),pw);}
 void open(const uint8_t* file,U size,U k,U n,U count,int fd,const char* dir){
  need(size>=8*(k+1),"short vocab offsets");offsets=reinterpret_cast<const U*>(file);bytes=file;
  need(offsets[0]==8*(k+1) && offsets[k]==size,"vocab extent");
  m=count;
  struct stat st{};need(!fstat(fd,&st) && S_ISREG(st.st_mode) && st.st_size>0,"expected regular parse input");
  uint8_t h[xsacol::HEADER];need(xsacol::pread_all(fd,0,h,xsacol::HEADER),"read parse header");
  U im,ik;unsigned iw;
  need(xsacol::parse_ids_header(h,im,ik,iw),"PFP parse.u64 format: expected XSCIDS01 packed header (legacy u64 tape refused)");
  need(im==count && ik==k && U(st.st_size)==xsacol::HEADER+im*U(iw),"PFP parse.u64 packed geometry");
  pw=iw;parse.open(Big(st.st_size),fd);
  ordinal.open(m,m-1,dir,"ordinal");starts.open(m+1,n,dir,"starts");starts.set(m,n);
 }
 U width(U id)const{return offsets[id+1]-offsets[id]-(id==terminal?0:W);}
 uint16_t pred(U j,U off)const{
  if(!off){if(!j)return 256;--j;off=width(id(j));}
  return bytes[offsets[id(j)]+off-1];
 }
 U owner(U p,U lo)const{ // lo is a known earlier occurrence, often the owner itself
  U hi=m;if(p<starts.get(lo+1))return lo;
  while(lo+1<hi){U mid=lo+(hi-lo)/2;if(starts.get(mid)<=p)lo=mid;else hi=mid;}return lo;
 }
 // Compare bounded chunks of OWNED bytes. The trigger overlap must not be
 // counted twice as either cursor moves to its next tape position.
 U extend(U p,U q,U h,U a,U b,U n,int& order)const{
  U limit=n-std::max(p,q);need(h<=limit,"impossible vocab PLCP carry");
  if(h<limit){a=owner(p+h,a);b=owner(q+h,b);}
  while(h<limit){U ae=starts.get(a+1),be=starts.get(b+1);
   U len=std::min(ae-(p+h),be-(q+h));
   const uint8_t* x=bytes+offsets[id(a)]+(p+h-starts.get(a));
   const uint8_t* y=bytes+offsets[id(b)]+(q+h-starts.get(b));
   if(int c=std::memcmp(x,y,len)){order=c;U i=0;while(x[i]==y[i])++i;return h+i;}
   h+=len;a+=p+h==ae;b+=q+h==be;
  }
  order=int(q>p)-int(q<p);return h;
 }
};
class View {
 const uint8_t* text;const U n,m;const int team;Stop stop;
 TypeTape vocab;
 Column pos,psi,aligned;Mem head_mem,tree_mem;U* head=nullptr;U* tree=nullptr;const U blocks;U scratch_peak=0;
 struct Stripe {U count=0,ord=0,first=0,high=0,max_h=0;Big extended=0,carried=0;double plcp_s=0;};
 std::vector<Stripe> stripe;
 std::array<Shard,viewproof::shards> shards{};
 int compare(Word a,Word b)const{U common=std::min(a.len,b.len),done=0;
  while(common-done>65536){int c=std::memcmp(text+a.p+done,text+b.p+done,65536);if(c)return c;done+=65536;stop.check();}
  int c=std::memcmp(text+a.p+done,text+b.p+done,common-done);if(c)return c;
  if(a.len!=b.len){return a.len<b.len?-1:1;}
  return int(a.next==0)-int(b.next==0);}
 U extend(U p,U q,U h)const{U len=n-std::max(p,q);need(h<=len,"impossible PLCP carry");
  while(len-h>=8){U a,b;std::memcpy(&a,text+p+h,8);std::memcpy(&b,text+q+h,8);U x=a^b;if(x)return h+std::countr_zero(x)/8;h+=8;if((h&65535)<8)stop.check();}
  while(h<len && text[p+h]==text[q+h])++h;
  return h;}
 public:
 const char* const scratch_dir; // null for the original resident rolling view
 Stats stats;
 View(const uint8_t* raw,U size,U count,int workers,Stop guard,const char* dir=nullptr):text(raw),n(size),m(count),team(workers),stop(guard),blocks(divup(m,B)),stripe(workers),scratch_dir(dir){}
 U control_bytes()const{return sizeof(*this)+stripe.capacity()*sizeof(Stripe);}
 // File-backed scratch columns created by this View in scratch_dir, plus the
 // transient stride column live during from_parse.  Input parse/vocab mappings
 // and the read-only raw text are reported separately by the caller.
 U scratch_bytes()const{return U(vocab.ordinal.mem.size+vocab.starts.mem.size+pos.mem.size+psi.mem.size+head_mem.size+aligned.mem.size+tree_mem.size);}
 U scratch_peak_bytes()const{return scratch_peak;}
 bool dictionary_available()const{return vocab.k>0;}
 U dictionary_types()const{return vocab.k;}
 U dictionary_frequency(U id)const{
  need(id<vocab.k,"dictionary type outside view");
  unsigned fw=vocab.fw,sw=vocab.sw;U k=vocab.k;
  need(fw&&sw&&vocab.meta.size==xsacol::type_size(k,fw,sw),"unmapped dictionary typemeta");
  return xsacol::load(vocab.meta.bytes()+xsacol::HEADER+id*U(fw),fw);
 }
 void dictionary_word(U id,U& p,U& len,U& owned,U& freq)const{
  need(id<vocab.k,"dictionary type outside view");
  p=vocab.offsets[id];len=vocab.offsets[id+1]-p;
  owned=len-(id==vocab.terminal?0:W);
  freq=dictionary_frequency(id);
 }
 U slot(U rank)const{need(rank && rank<=m,"rank outside view");return rank-1;}
 U position(U r)const{return pos.get(slot(r));}U successor(U r)const{return psi.get(slot(r));}U previous_lcp(U r)const{return aligned.get(slot(r));}
 // W94 rank-order event fields already present in the rank-indexed stage output.
 U event_ordinal(U r)const{return vocab.ordinal.get(slot(r));}
 U event_type_of_ordinal(U j)const{need(j<m,"ordinal outside view");return vocab.id(j);}
 U event_type(U r)const{return event_type_of_ordinal(event_ordinal(r));}
 Word word(U r)const{
  if(vocab.offsets){U id=vocab.id(vocab.ordinal.get(slot(r)));
   return {vocab.offsets[id],vocab.offsets[id+1]-vocab.offsets[id],successor(r)};}
  U p=position(r),next=successor(r),q=next?position(next):n;
  need(p<q && q<=n && (!next || n-q>=W),"invalid owned span");return {p,q-p+(next?W:0),next};}
 // W89: span lookup for the planner/emitter key path.  Only whether the word
 // has a successor matters there, and in the PFP dictionary view the unique
 // terminal dictionary type is exactly the text-order final token, so that
 // flag needs no random psi-column read.
 Word word_for_span(U r)const{
  if(vocab.offsets){U id=vocab.id(vocab.ordinal.get(slot(r)));
   return {vocab.offsets[id],vocab.offsets[id+1]-vocab.offsets[id],
           id==vocab.terminal?U(0):U(1)};}
  return word(r);}
 // W105: staged batched span lookup for descriptor keys (rank, offset).  The
 // independent ordinal, phrase-id and offset loads are grouped so one lane
 // overlaps their latency instead of serializing four dependent reads per
 // descriptor.  Exactly the word_for_span/plan.span fields and assertions.
 void span_batch_offsets(const U* ranks,const U* offs,U* out_p,U* out_len,
                         U* out_next,U n)const{
  need(n<=64,"span batch too large");
  if(vocab.offsets){
   std::array<U,64> ids{};
   for(U i=0;i<n;++i)ids[i]=vocab.ordinal.get(slot(ranks[i]));
   for(U i=0;i<n;++i)ids[i]=vocab.id(ids[i]);
   for(U i=0;i<n;++i){const U id=ids[i];const U p=vocab.offsets[id];
    const U l=vocab.offsets[id+1]-p;const U nx=id==vocab.terminal?U(0):U(1);
    need(offs[i]<l-(nx?8:0),"finite offset exceeds owned stride");
    out_p[i]=p+offs[i];out_len[i]=l-offs[i];out_next[i]=nx;}
   return;
  }
  for(U i=0;i<n;++i){Word w=word(ranks[i]);
   need(offs[i]<w.len-(w.next?8:0),"finite offset exceeds owned stride");
   out_p[i]=w.p+offs[i];out_len[i]=w.len-offs[i];out_next[i]=w.next;}
 }
#ifdef PFP_PARALLEL_ROUTE_REFINE
 // Span lookup without the successor column. Batched `spans` issues the
 // independent ordinal, phrase-id and offset loads in stages so a caller that
 // resolves a fixed run of postings can overlap their memory latency.
 WordSpan span(U r)const{
  if(vocab.offsets){U id=vocab.id(vocab.ordinal.get(slot(r)));U p=vocab.offsets[id];return {p,vocab.offsets[id+1]-p};}
  Word w=word(r);return {w.p,w.len};}
 void spans(const U* ranks,WordSpan* out,U n)const{
  need(n<=32,"span batch too large");
  if(!vocab.offsets){for(U i=0;i<n;++i){Word w=word(ranks[i]);out[i]={w.p,w.len};}return;}
  std::array<U,32> ids;
  for(U i=0;i<n;++i)ids[i]=vocab.ordinal.get(slot(ranks[i]));
  for(U i=0;i<n;++i)ids[i]=vocab.id(ids[i]);
  for(U i=0;i<n;++i){const U id=ids[i];const U p=vocab.offsets[id];out[i]={p,vocab.offsets[id+1]-p};}
 }
 void after_heads(const U* ranks,U* out,U n)const{for(U i=0;i<n;++i)out[i]=after_head(ranks[i])-ranks[i];}
#endif
 uint16_t predecessor(U p)const{need(p<n,"not a text start");return p?text[p-1]:256;}
 uint16_t at_offset(U rank,U off,U p)const{return vocab.offsets?vocab.pred(vocab.ordinal.get(slot(rank)),off):predecessor(p);}
 uint16_t before_successor(U rank,U left,U p)const{
  if(!vocab.offsets)return predecessor(p);
  U j=vocab.ordinal.get(slot(rank));need(j,"tie before first occurrence");--j;
  U stride=vocab.width(vocab.id(j));need(left<=stride,"tie outside previous occurrence");return vocab.pred(j,stride-left);
 }
 uint16_t end_predecessor()const{return vocab.offsets?vocab.pred(m,0):text[n-1];}
 bool is_head(U r)const{U i=slot(r);return (head[i/B]>>(i%B))&1;}
 U after_head(U r)const{need(r && r<=m && is_head(r),"not a group start");U w=(r-1)/B,x=head[w]&((UINT64_MAX<<((r-1)%B))<<1);
  if(x)return w*B+std::countr_zero(x)+1;
  while(++w<blocks){if(head[w])return w*B+std::countr_zero(head[w])+1;if(!(w%65536))stop.check();}
  return m+1;}
 U lce(U a,U b)const{need(std::max(a,b)<=m,"LCE outside ranks");if(!a||!b)return 0;if(a==b)return n-position(a);
  U l=std::min(a,b),r=std::max(a,b),h=UINT64_MAX;
  while(l<r && l%B)h=std::min(h,aligned.get(l++));
  while(l<r && r%B)h=std::min(h,aligned.get(--r));
  for(l=l/B+blocks,r=r/B+blocks;l<r;l/=2,r/=2){if(l%2)h=std::min(h,tree[l++]);if(r%2)h=std::min(h,tree[--r]);}return h;}
 const Shard& shard(unsigned i)const{need(i<shards.size(),"shard outside view");return shards[i];}
 U stripe_count(unsigned i)const{return stripe.at(i).count;}
 double stripe_plcp_s(unsigned i)const{return stripe.at(i).plcp_s;}
 Big stripe_extended(unsigned i)const{return stripe.at(i).extended;}
 // `grant` sizes the ARENA (emit_arrays); the raw text mapping is read-only
 // page cache, so it never refuses a build.
 void build(int inverse,U grant){(void)grant;stop.check();double start=omp_get_wtime();
  Mem marked;U nw=divup(n,64);marked.open(8*Big(nw));U* bits=marked.words();
#pragma omp parallel num_threads(team)
  {int t=omp_get_thread_num();need(omp_get_num_threads()==team,"runtime team");U c=0;
   for(U w=cut(nw,t,team),e=cut(nw,t+1,team);w<e;++w){if(!(w%16384))stop.check();U mask=0;
    for(U p=w*64,last=std::min(n,(w+1)*64);p<last;++p){if(!p || (n-p>=W && trigger(text+p)))mask|=U(1)<<(p%64);}
    bits[w]=mask;c+=std::popcount(mask);
   }stripe[t].count=c;}
  U found=0;for(auto& s:stripe){s.ord=found;found+=s.count;}need(found==m,"cut/rank count mismatch");
  double scanned=omp_get_wtime();pos.open(m,n);psi.open(m,m);head_mem.open(8*Big(blocks));head=head_mem.words();
#pragma omp parallel num_threads(team)
  {int t=omp_get_thread_num();auto& s=stripe[t];
   if(s.count){U last=s.ord+s.count,j=s.ord;Reader input{inverse,j,last+U(last<m),0,0,{}};U rank=input.get();s.first=rank;
    for(U w=cut(nw,t,team),e=cut(nw,t+1,team);w<e;++w){if(!(w%16384))stop.check();
     for(U x=bits[w];x;x&=x-1){U p=w*64+std::countr_zero(x),next=j+1<m?input.get():0;
      need(rank && rank<=m && next<=m && bool(next)==(j+1<m),"noncanonical rank");U at=rank-1,bit=U(1)<<(at%B);
      // A corrupt permutation must not induce a data race. Claim each destination before either packed write.
      need(!(__atomic_fetch_or(head+at/B,bit,__ATOMIC_RELAXED)&bit),"duplicate rank");
      pos.set(at,p);psi.set(at,next);s.high+=p>UINT32_MAX;rank=next;++j;
     }}need(j==last,"stripe rows");}}
  marked.drop();for(const auto& s:stripe)stats.high+=s.high;double scattered=omp_get_wtime();
  // Reuse the permutation bitmap. Shard cuts are between complete bitmap words, not necessarily between heads.
#pragma omp parallel for schedule(static) num_threads(team)
  for(unsigned i=0;i<viewproof::shards;++i){auto& s=shards[i];U lo=viewproof::boundary(m,i),hi=viewproof::boundary(m,i+1);
   Word prev{};if(lo && lo<hi)prev=word(lo);
   for(U w=lo/B;w<divup(hi,B) && lo<hi;++w){if(!(w%1024))stop.check();U last=std::min(m,(w+1)*B);U expect=last%B?(U(1)<<(last%B))-1:UINT64_MAX;
    need(head[w]==expect,"missing permutation slots");U mask=0;
    for(U slot=w*B;slot<last;++slot){Word curr=word(slot+1);int c=slot?compare(prev,curr):-1;
     need(c<0 || (c==0 && prev.next<curr.next),"invalid raw-word successor recurrence");
     if(c<0){mask|=U(1)<<(slot%B);++s.group_count;s.last_width=8+curr.len;need(s.last_width<=INT64_MAX && s.bytes<=U(INT64_MAX)-s.last_width,"lexical shard extent");s.bytes+=s.last_width;s.owned+=curr.len-(curr.next?W:0);}
     prev=curr;
    }head[w]=mask;
   }}
  Big sum=0;U carry=0;for(auto& s:shards){s.begin_key=U(sum);s.carry_key=carry;sum+=s.bytes;need(sum<=INT64_MAX,"dictionary extent");if(s.group_count)carry=U(sum)-s.last_width;stats.groups+=s.group_count;stats.owned+=s.owned;}
  need(sum==Big(stats.owned)+16*Big(stats.groups)-8,"canonical dictionary coverage");stats.tape=U(sum);double grouped=omp_get_wtime();
  stats.scan=scanned-start;stats.scatter=scattered-scanned;stats.groups_s=grouped-scattered;
  finish_aligned(start,grouped);
 }
 // PFP path: IDs supply text order and strides; frequencies supply the exact
 // lexical intervals of equal first tokens in the parse SA. Within each such
 // interval rank order already IS successor order. Never find triggers again.
 // W94: rank_events_only builds only the rank-indexed event columns
 // (pos/psi/ordinal) from the compact PFP columns and skips PLCP/RMQ and the
 // byte-adjacent suffix check; the bounded event producer consumes them
 // directly.  Default false keeps the product View path unchanged.
 void from_parse(int ids,int meta_fd,U k,int inverse,U grant,const uint8_t* types,U bytes,bool rank_events_only=false){
  (void)grant;   // sizes the arena elsewhere; the mapping is page cache
  need(k && k<=m,"PFP column/view grant");double start=omp_get_wtime();
  ViewPhaseTimes pt{};
  struct stat mst{};need(!fstat(meta_fd,&mst) && S_ISREG(mst.st_mode) && mst.st_size>0,"expected regular typemeta input");
  const U msize=U(mst.st_size);uint8_t th[xsacol::HEADER];
  need(xsacol::pread_all(meta_fd,0,th,xsacol::HEADER),"read typemeta header");
  U tk,tm,tn,tterm;unsigned fw,sw;
  need(xsacol::parse_type_header(th,tk,tm,tn,tterm,fw,sw),"PFP typemeta format: expected XSCTYP01 packed header (legacy phrases.ref refused)");
  need(tk==k && tm==m && tn==n && msize==xsacol::type_size(k,fw,sw),"PFP typemeta geometry");
  struct stat ist{};need(!fstat(inverse,&ist) && S_ISREG(ist.st_mode) && ist.st_size>0,"expected regular inverse input");
  const U isize=U(ist.st_size);uint8_t ih[xsacol::HEADER];
  need(xsacol::pread_all(inverse,0,ih,xsacol::HEADER),"read inverse header");
  U im,iw_;unsigned iw;
  need(xsacol::parse_inv_header(ih,im,iw) && im==m && isize==xsacol::HEADER+im*U(iw),"PFP inverse format: expected XSCINV01 packed header (legacy u64 inverse refused)");
  (void)iw_; (void)im;
  vocab.open(types,bytes,k,n,m,ids,scratch_dir);vocab.terminal=tterm;
  vocab.meta.open(msize,meta_fd);vocab.k=k;vocab.fw=fw;vocab.sw=sw;
  const uint8_t* meta=vocab.meta.bytes();
  const U stride_base=xsacol::type_stride_offset(k,fw);
  auto stride_of=[&](U id){return xsacol::load(meta+stride_base+id*U(sw),sw);};
  double t_vocab=omp_get_wtime();
  pos.open(m,n,scratch_dir,"position");psi.open(m,m,scratch_dir,"psi");
  head_mem.work(8*Big(blocks),scratch_dir,"heads",MADV_SEQUENTIAL);head=head_mem.words();
  U stride_bytes=0;
  {
   double t_cols=omp_get_wtime();
   // Per-type widths/frequencies and the vocab stride check are independent of
   // lexical slot; only the head bitmap needs the frequency prefix. Chunk sums
   // give that prefix in O(team) memory, then one pass per chunk sets its head
   // words (fully owned words stored once, boundary words atomically ORed).
   // Any refusal is resolved in lexical ID order after the join, matching the
   // serial first-failure cause exactly.
   U census_width=0;
   {
    constexpr uint8_t E_EXTENT=1,E_TERMINAL=2,E_STRIDE=3;
    U chunks=std::min<U>(k,U(std::max(1,team)));
    const U per=divup(k,chunks);chunks=divup(k,per);
    std::vector<U> chunk_freq(chunks,0),chunk_width(chunks,0),chunk_bad(chunks,UINT64_MAX);
    std::vector<Big> chunk_owned(chunks,0);std::vector<uint8_t> chunk_code(chunks,0);
    #pragma omp parallel for schedule(static) num_threads(team)
    for(U c=0;c<chunks;++c){
     const U lo=c*per,hi=std::min(k,lo+per);
     U freq_sum=0,width_sum=0,bad=UINT64_MAX;Big owned_sum=0;uint8_t code=0;
     for(U id=lo;id<hi;++id){
      U width=stride_of(id),freq=xsacol::load(meta+xsacol::HEADER+id*U(fw),fw);
      if(!(width && width<=n && freq && freq<=m)){bad=id;code=E_EXTENT;break;}
      bool last=id==tterm;
      if(last && freq!=1){bad=id;code=E_TERMINAL;break;}
      if(!(vocab.offsets[id]<=vocab.offsets[id+1] && vocab.offsets[id+1]-vocab.offsets[id]==width+(last?0:W))){bad=id;code=E_STRIDE;break;}
      freq_sum+=freq;width_sum+=width;owned_sum+=Big(width)*freq;
     }
     chunk_freq[c]=freq_sum;chunk_width[c]=width_sum;chunk_owned[c]=owned_sum;
     chunk_bad[c]=bad;chunk_code[c]=code;
    }
    U first_bad=UINT64_MAX;uint8_t first_code=0;
    for(U c=0;c<chunks;++c)if(chunk_bad[c]<first_bad){first_bad=chunk_bad[c];first_code=chunk_code[c];}
    // Accumulate frequencies in ID order until the first local failure. A
    // chunk before that failure has exact sums; the failing chunk is scanned
    // serially only up to its first bad ID to preserve the serial cause.
    const U stop_id=first_bad==UINT64_MAX?k:first_bad;
    Big acc=0;U overflow=UINT64_MAX;
    for(U c=0;c<chunks && overflow==UINT64_MAX;++c){
     const U lo=c*per,hi=std::min(k,lo+per);
     if(lo>=stop_id)break;
     if(hi<=stop_id && chunk_bad[c]==UINT64_MAX){
      if(acc+Big(chunk_freq[c])<=Big(m)){acc+=Big(chunk_freq[c]);continue;}
     }
     U at=U(acc),end=std::min(hi,stop_id);
     for(U id=lo;id<end;++id){
      U freq=xsacol::load(meta+xsacol::HEADER+id*U(fw),fw);
      if(freq>m-at){overflow=id;break;}
      at+=freq;
     }
     acc=Big(at);
    }
    if(overflow!=UINT64_MAX)refuse("PFP typemeta extent");
    if(first_bad!=UINT64_MAX){
     if(first_code!=E_EXTENT){
      U freq=xsacol::load(meta+xsacol::HEADER+first_bad*U(fw),fw);
      if(freq>m-U(acc))refuse("PFP typemeta extent");
     }
     refuse(first_code==E_EXTENT?"PFP typemeta extent":first_code==E_TERMINAL?"nonunique terminal phrase":"vocab stride/overlap");
    }
    Big owned=0;
    for(U c=0;c<chunks;++c){owned+=chunk_owned[c];census_width+=chunk_width[c];}
    need(tterm<k && acc==Big(m) && owned==Big(n),"PFP dictionary census");
    std::vector<U> prefix(chunks+1,0);
    for(U c=0;c<chunks;++c)prefix[c+1]=prefix[c]+chunk_freq[c];
    need(prefix[chunks]==m,"PFP dictionary census");
    #pragma omp parallel for schedule(static) num_threads(team)
    for(U c=0;c<chunks;++c){
     const U lo=c*per,hi=std::min(k,lo+per),begin=prefix[c],end=prefix[c+1];
     if(begin==end)continue;
     U w=begin/B,mask=0,at=begin;
     auto flush=[&](U word,U bits){
      if(!bits)return;
      const U base=word*B;
      if(base>=begin && base+B<=end)head[word]=bits;
      else __atomic_fetch_or(head+word,bits,__ATOMIC_RELAXED);
     };
     for(U id=lo;id<hi;++id){
      U freq=xsacol::load(meta+xsacol::HEADER+id*U(fw),fw);
      const U nw=at/B;
      if(nw!=w){flush(w,mask);w=nw;mask=0;}
      mask|=U(1)<<(at%B);
      at+=freq;
     }
     flush(w,mask);
     need(at==end,"PFP dictionary census");
    }
   }
   stats.owned+=census_width;stats.groups=k;
   double t_census=omp_get_wtime();
   // Source stripes make the parse/inverse projection parallel without a spool:
   // pass 1 validates the inverse permutation and writes each occurrence width
   // into starts (the exact width(n) column), pass 2 turns that into the prefix
   // position and scatters the rank-indexed columns. The claim bitmap reuses pos
   // memory until the permutation is proven, so no column or RAM is added.
   for(int t=0;t<team;++t){auto& s=stripe[t];s.ord=cut(m,t,team);s.count=cut(m,t+1,team)-s.ord;s.first=0;}
   const U claim_words=blocks;
   const bool reuse_pos=pos.mem.size>=claim_words*8;
   std::vector<U> claim_small;
   U* claim=nullptr;
   if(reuse_pos)claim=reinterpret_cast<U*>(pos.mem.ptr);
   else{claim_small.assign(claim_words,0);claim=claim_small.data();}
   std::vector<Big> width_sum(team,0),base(team,0);
   int duplicate=0;
   if(scratch_dir)vocab.starts.mem.advise(MADV_SEQUENTIAL);
#pragma omp parallel num_threads(team)
   {
    need(omp_get_num_threads()==team,"runtime team");
    const int t=omp_get_thread_num();auto& s=stripe[t];const U last=s.ord+s.count;
    {
     RankReader ranks{inverse,xsacol::HEADER,s.ord,last+U(last<m),iw};U r=s.count?ranks.get():0;s.first=r;Big sum=0;
     for(U j=s.ord;j<last;++j){if(!((j-s.ord)%16384))stop.check();
      U next=j+1<m?ranks.get():0,id=vocab.id(j);
      need(id<k && (id==tterm)==(j+1==m) && r && r<=m && next<=m,"PFP text-order token or rank");
      U at=r-1,bit=U(1)<<(at%B);
      if(__atomic_fetch_or(claim+at/B,bit,__ATOMIC_RELAXED)&bit)__atomic_store_n(&duplicate,1,__ATOMIC_RELAXED);
      U width=stride_of(id);need(width && width<=n,"PFP position overflow");
      vocab.starts.set(j,width);sum+=width;r=next;
     }
     width_sum[t]=sum;
    }
#pragma omp barrier
#pragma omp single
    {
     Big sum=0;for(int q=0;q<team;++q){base[q]=sum;sum+=width_sum[q];}
     if(__atomic_load_n(&duplicate,__ATOMIC_RELAXED))refuse("PFP inverse permutation");
     if(sum!=n)refuse("incomplete PFP tape");
    }
    if(reuse_pos){const U w0=cut(claim_words,t,team),w1=cut(claim_words,t+1,team);
     for(U w=w0;w<w1;++w){if(!((w-w0)%16384))stop.check();claim[w]=0;}}
#pragma omp barrier
    {
     RankReader ranks{inverse,xsacol::HEADER,s.ord,last+U(last<m),iw};U r=s.count?ranks.get():0,p=U(base[t]);
     for(U j=s.ord;j<last;++j){if(!((j-s.ord)%16384))stop.check();
      U width=vocab.starts.get(j),next=j+1<m?ranks.get():0;
      need(width<=n-p,"PFP position overflow");const U at=r-1;
      pos.set(at,p);psi.set(at,next);vocab.ordinal.set(at,j);vocab.starts.set(j,p);p+=width;r=next;
     }
     need(p==U(base[t]+width_sum[t]),"incomplete PFP stripe");
    }
   }
   if(scratch_dir)vocab.starts.mem.advise(MADV_RANDOM);
   pt.vocab_open=t_vocab-start;pt.columns_open=t_cols-t_vocab;
   pt.census=t_census-t_cols;pt.scatter=omp_get_wtime()-t_census;
  } // Drop text-order stride lookup before allocating aligned LCP.
  if(rank_events_only){
   scratch_peak=std::max<U>(scratch_peak,scratch_bytes());
   vocab.starts.mem.drop();head_mem.drop();head=nullptr;
   stats.scatter=omp_get_wtime()-start;stats.build=stats.scatter;return;
  }
  const U base_cols=U(vocab.ordinal.mem.size+vocab.starts.mem.size+pos.mem.size+psi.mem.size+head_mem.size);
  double grouped=omp_get_wtime();stats.scatter=grouped-start;finish_aligned(start,grouped,&pt);
  if(scratch_dir){
   scratch_peak=std::max(scratch_peak,scratch_bytes());
   std::fprintf(stderr,
    "PFP_VIEW_SCRATCH scratch_bytes=%" PRIu64 " peak_bytes=%" PRIu64 " ordinal_bytes=%" PRIu64
    " starts_bytes=%" PRIu64 " position_bytes=%" PRIu64 " psi_bytes=%" PRIu64
    " heads_bytes=%" PRIu64 " stride_bytes=%" PRIu64 " aligned_bytes=%" PRIu64
    " rmq_bytes=%" PRIu64 " input_parse_bytes=%" PRIu64 " input_vocab_bytes=%" PRIu64 "\n",
    scratch_bytes(),scratch_peak,U(vocab.ordinal.mem.size),U(vocab.starts.mem.size),
    U(pos.mem.size),U(psi.mem.size),U(head_mem.size),stride_bytes,U(aligned.mem.size),
    U(tree_mem.size),U(vocab.parse.size),U(bytes));
   const ProcIo io=proc_io();const ProcMem mem=proc_mem();
   std::fprintf(stderr,
    "PFP_VIEW_PHASES vocab_open_s=%.6f columns_open_s=%.6f census_s=%.6f scatter_s=%.6f"
    " aligned_open_s=%.6f plcp_s=%.6f rmq_s=%.6f total_s=%.6f scratch_bytes=%" PRIu64
    " scratch_peak_bytes=%" PRIu64 " rchar=%" PRIu64 " wchar=%" PRIu64 " syscr=%" PRIu64
    " syscw=%" PRIu64 " read_bytes=%" PRIu64 " write_bytes=%" PRIu64 " minflt=%" PRIu64
    " majflt=%" PRIu64 " inblock=%" PRIu64 " oublock=%" PRIu64 " maxrss_kib=%" PRIu64
    " pss_anon_kib=%" PRIu64 " pss_file_kib=%" PRIu64 " rss_kib=%" PRIu64 " vm_hwm_kib=%" PRIu64 "\n",
    pt.vocab_open,pt.columns_open,pt.census,pt.scatter,
    pt.aligned_open,pt.plcp,pt.rmq,stats.build,scratch_bytes(),scratch_peak,
    io.rchar,io.wchar,io.syscr,io.syscw,io.read_bytes,io.write_bytes,io.minflt,io.majflt,
    io.inblock,io.oublock,io.maxrss_kib,mem.pss_anon,mem.pss_file,mem.rss,mem.vm_hwm);
  }
 }
 private:
 // This check runs BEFORE the byte radix planner. The slices that exist here
 // are the text-order PLCP stripes, not ordered byte-row ranges.
 [[noreturn]] void adjacent_mismatch(U rank,U p,U q,U carry,U h)const{
  struct Slice {int id;U lo,hi;};
  auto slice=[&](U at){Slice s{-1,0,n};for(int i=0;i<team;++i)if(stripe[i].count){
   U lo=position(stripe[i].first);if(lo>at){s.hi=lo;break;}s={i,lo,n};}return s;};
  auto left=slice(q),right=slice(p);
  // A bad inverse can invalidate the PLCP carry itself. Report the actual
  // first difference independently; -1 denotes the finite end, not a byte.
  int order;U diff=vocab.offsets?vocab.extend(p,q,0,0,0,n,order):extend(p,q,0);
  auto byte=[&](U at,U off){if(off==n-at)return -1;if(!vocab.offsets)return int(text[at+off]);
   U j=vocab.owner(at+off,0);return int(vocab.bytes[vocab.offsets[vocab.id(j)]+at+off-vocab.starts.get(j)]);};
  std::string boundary="none";
  if(left.id!=right.id)boundary=std::to_string(q<p?left.hi:left.lo);
  std::fprintf(stderr,"raw_rank_view64 refused: raw adjacent suffix mismatch stage=aligned_plcp emit_range=not_planned"
   " prev_rank=%" PRIu64 " prev_pos=%" PRIu64 " rank=%" PRIu64 " pos=%" PRIu64
   " carry=%" PRIu64 " checked_lcp=%" PRIu64 " checked_prev=%d checked_curr=%d"
   " raw_lcp=%" PRIu64 " first_diff=%s prev_byte=%d curr_byte=%d end_code=-1"
   " prev_slice=%d:[%" PRIu64 ",%" PRIu64 ") curr_slice=%d:[%" PRIu64 ",%" PRIu64 ") first_crossed_slice_boundary=%s\n",
   rank-1,q,rank,p,carry,h,byte(q,h),byte(p,h),diff,p==q?"none":std::to_string(diff).c_str(),byte(q,diff),byte(p,diff),
   left.id,left.lo,left.hi,right.id,right.lo,right.hi,boundary.c_str());std::_Exit(75);
 }
 void finish_aligned(double start,double grouped,ViewPhaseTimes* pt=nullptr){
  aligned.open(m,n,scratch_dir,"aligned"); // PLCP follows Psi, scattering LCP by rank
  double t_aligned=omp_get_wtime();
#pragma omp parallel for schedule(static,1) num_threads(team)
  for(int t=0;t<team;++t){auto& s=stripe[t];U rank=s.first,h=0;double lane_start=omp_get_wtime();
   for(U j=0;j<s.count;++j){if(!(j%16384))stop.check();U p=position(rank),next=successor(rank);
    if(rank==1){need(!h,"carry on first rank");}else{U q=position(rank-1),prior=h;int order;
     if(vocab.offsets)h=vocab.extend(p,q,h,s.ord+j,vocab.ordinal.get(rank-2),n,order);
     else{h=extend(p,q,h);order=q+h==n?1:(p+h<n?int(text[p+h])-int(text[q+h]):-1);}
     s.extended+=h-prior;s.carried+=prior;
     if(!(p!=q && order>0))adjacent_mismatch(rank,p,q,prior,h);}
    aligned.set(rank-1,h);s.max_h=std::max(s.max_h,h);
    if(next){U stride=position(next)-p;h=(h>=stride && h-stride>=W)?h-stride:0;}rank=next;
   }
   U a=t+1;while(a<U(team) && !stripe[a].count)++a;if(s.count)need(rank==(a==U(team)?0:stripe[a].first),"Psi crossed wrong stripe seam");s.plcp_s=omp_get_wtime()-lane_start;}
  for(const auto& s:stripe){stats.extended+=s.extended;stats.carried+=s.carried;stats.max_h=std::max(stats.max_h,s.max_h);}
  need(stats.extended<=Big(n)*(team+1)+Big(W)*m,"sparse PLCP extension bound");double plcp=omp_get_wtime();
  if(pt){pt->aligned_open=t_aligned-grouped;pt->plcp=plcp-t_aligned;}
  if(scratch_dir)aligned.mem.advise(MADV_SEQUENTIAL); // block-minimum scan
  tree_mem.work(16*Big(blocks),scratch_dir,"rmq",MADV_SEQUENTIAL);tree=tree_mem.words();
#pragma omp parallel for schedule(static) num_threads(team)
  for(U b=0;b<blocks;++b){if(!(b%1024))stop.check();U h=UINT64_MAX;for(U j=b*B;j<std::min(m,(b+1)*B);++j)h=std::min(h,aligned.get(j));tree[blocks+b]=h;}
  for(U b=blocks-1;b;--b){if(!(b%65536))stop.check();tree[b]=std::min(tree[2*b],tree[2*b+1]);}stop.check();double end=omp_get_wtime();
  if(scratch_dir){aligned.mem.advise(MADV_RANDOM);tree_mem.advise(MADV_RANDOM);} // RMQ endpoints and ancestors
  stats.plcp=plcp-grouped;stats.minima=end-plcp;stats.build=end-start;if(pt)pt->rmq=end-plcp;
 }
};
} // namespace rawview
