#pragma once
#include "finite_emit_rows.hpp"
#include <functional>
namespace finiteemit {
// One ordered stream of tiles per lane, bounded independently of the number/size of tiles.
// Packet storage is exactly the same 3 x 2048 row capacity as the full-band Pipe.
class TilePipe {
 public:
 // Transport observer: exactly the ordered packet bytes cat writes to the
 // current sink.  Null leaves the default path byte-identical.
 using PacketObserver = std::function<void(const Row*,U,const uint8_t*,U)>;
 private:
 static constexpr U Q=3,K=2048,MAX_SIDE=9;
 struct Header{U tile,size;bool last;};
 std::array<std::array<Row,K>,Q> data;std::array<Header,Q> headers;
 // Present only in the sideband path. The bytes are already ordered by row.
 // In the shard route cat FRAMES them with the rows into the private band pipe:
 //   u32 rows, u32 side_bytes, side_bytes, 12*rows row bytes.
 // The forwarder strips the frame and writes public 12-byte rows plus the
 // per-shard sideband artifact. A single unframed sideband file is used for the
 // one-stream route, where there is no forwarder.
 bool with_side=false;
 std::unique_ptr<std::array<std::array<uint8_t,K*MAX_SIDE>,Q>> side;
 std::unique_ptr<std::array<std::array<uint8_t,K>,Q>> side_len;
 std::mutex mu;std::condition_variable cv;U made=0,used=0,fill=0,id=0;bool active=false,done=false;rawview::Stop stop;
 void publish(bool last){need(fill && active,"empty tile packet");std::lock_guard<std::mutex> lock(mu);headers[made%Q]={id,fill,last};++made;fill=0;cv.notify_all();}
 public:
 double blocked=0;explicit TilePipe(rawview::Stop s,bool sideband=false):with_side(sideband),stop(s){
  if(with_side){side=std::make_unique<std::array<std::array<uint8_t,K*MAX_SIDE>,Q>>();side_len=std::make_unique<std::array<std::array<uint8_t,K>,Q>>();}}
 void begin(U i){need(!active && !fill && !done,"overlapping tile writer");active=true;id=i;}
 void put(Row r){put(r,nullptr,0);}
 void put(Row r,const uint8_t* bytes,U len){need(active && len<=MAX_SIDE,"row/side extent");if(fill==K)publish(false);if(!fill){std::unique_lock<std::mutex> lock(mu);
   if(made-used==Q){double t=omp_get_wtime();do{stop.check();cv.wait_for(lock,std::chrono::milliseconds(50));}while(made-used==Q);blocked+=omp_get_wtime()-t;}}
  if(with_side){(*side_len)[made%Q][fill]=uint8_t(len);if(len)std::memcpy(&(*side)[made%Q][fill*MAX_SIDE],bytes,len);}
  data[made%Q][fill++]=r;}
 void finish(){publish(true);active=false;}
 void close(){std::lock_guard<std::mutex> lock(mu);need(!active && !fill,"incomplete tile");done=true;cv.notify_all();}
 U cat(int fd,U wanted,U remaining,Sink& sink,U& packets,int side_fd=-1,Sink* side_sink=nullptr,
        const PacketObserver* observe=nullptr){
  std::vector<uint8_t> packed;if(with_side)packed.reserve(K*MAX_SIDE);
  U rows=0;for(;;){std::unique_lock<std::mutex> lock(mu);
   if(used==made && !done){double t=omp_get_wtime();do{stop.check();cv.wait_for(lock,std::chrono::milliseconds(50));}while(used==made && !done);sink.wait+=omp_get_wtime()-t;}
   need(used<made,"tile stream ended early");U q=used%Q;Header h=headers[q];need(h.tile==wanted && h.size && h.size<=K && rows<=remaining && h.size<=remaining-rows,"wrong tile/row count");lock.unlock();
   if(with_side){packed.clear();for(U i=0;i<h.size;++i){U n=(*side_len)[q][i];const uint8_t* p=&(*side)[q][i*MAX_SIDE];packed.insert(packed.end(),p,p+n);}
     if(side_fd>=0){if(side_sink && !packed.empty())send_bytes(side_fd,packed.data(),packed.size(),stop,*side_sink);}
     else{ // shard route: frame sideband and rows into the private band pipe.
       need(side_sink,"inline sideband needs a byte sink");uint32_t frame[2]={uint32_t(h.size),uint32_t(packed.size())};
       send_bytes(fd,frame,sizeof frame,stop,*side_sink);
       if(!packed.empty())send_bytes(fd,packed.data(),packed.size(),stop,*side_sink);
     }}
   send(fd,data[q].data(),h.size,stop,sink);++packets;rows+=h.size;
   if(observe)(*observe)(data[q].data(),h.size,with_side?packed.data():nullptr,with_side?packed.size():0);
   lock.lock();++used;cv.notify_all();if(h.last)return rows;}}
 void drained()const{need(done && !active && !fill && used==made,"undrained tiles");}
};
}
