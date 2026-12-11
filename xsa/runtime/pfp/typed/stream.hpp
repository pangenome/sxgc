// Promoted from gates/prototypes/typed-tape at cdb3e8b8 (typed-v1 bridge).
#pragma once
#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>
#include <zlib.h>

namespace tt {
namespace fs = std::filesystem;
using U = uint64_t;
using Byte = uint8_t;
static_assert(std::endian::native == std::endian::little);
inline void require(bool ok, const char* msg) { if (!ok) throw std::runtime_error(msg); }
struct File {
    static inline U read_bytes=0, written_bytes=0;
    FILE* f;
    U crc=0, bytes=0;
    bool checked=false;
    File(fs::path p,const char* mode,bool sum=false): f(fopen(p.c_str(),mode)), checked(sum) {
        if (!f) throw std::runtime_error("open: "+p.string());
    }
    File(const File&)=delete;
    ~File(){ if(f) fclose(f); }
    void close(){ auto* save=f; f=nullptr; require(!fclose(save),"close"); }
    void account(const void* p,size_t n){bytes+=n; if(checked) crc=crc32_z(crc,(const Byte*)p,n);}
    size_t read(void* p,size_t n){size_t got=fread(p,1,n,f); require(!ferror(f),"read");account(p,got);read_bytes+=got;return got;}
    void get(void* p,size_t n){require(read(p,n)==n,"truncated input");}
    void put(const void* p,size_t n){require(fwrite(p,1,n,f)==n,"write");account(p,n);written_bytes+=n;}
    template<class T> T get(){T v;get(&v,sizeof v);return v;}
    template<class T> void put(T v){put(&v,sizeof v);}
};
constexpr Byte FINITE=1,TERM=2,WIDE=4,HEAD=8,LOOKUP=16;
constexpr U max_phrase=std::numeric_limits<uint32_t>::max();
inline void check_phrase_length(U length){
    if(length>max_phrase)throw std::runtime_error("phrase_len "+std::to_string(length)+" exceeds cap "+std::to_string(max_phrase));
}
struct __attribute__((packed)) Fields {Byte flags; uint32_t len; uint16_t prefix; uint32_t ordinal,block;};
static_assert(sizeof(Fields)==15);
inline uint16_t prefix(const std::string& s){return (Byte(s[0])<<8)|(s.size()>1?Byte(s[1]):0);}
struct Record {
    Fields h{};
    std::string word;
    U ordinal() const{return U(h.block)<<32|h.ordinal;}
    void write(File& f) const{f.put(h); f.put(word.data(),h.len);}
    void read(File& f,Byte flags){
        h.flags=flags;f.get((Byte*)&h+1,sizeof h-1);
        require(h.len && (flags&FINITE) && !(flags&~31) && bool(flags&WIDE)==(h.len>16),"invalid fields");
        word.resize(h.len); f.get(word.data(),h.len); require(h.prefix==prefix(word),"bad prefix");
    }
};
inline int compare(const Record& a,const Record& b){
    size_t n=std::min(a.word.size(),b.word.size()), k=std::min<size_t>(16,n);
    int c=memcmp(a.word.data(),b.word.data(),k);
    if(!c && n>16)c=memcmp(a.word.data()+16,b.word.data()+16,n-16);
    if(c)return c;
    if(a.h.len!=b.h.len)return a.h.len<b.h.len?-1:1;
    return (a.h.flags&TERM)-(b.h.flags&TERM);
}
struct Typed {
    File& f; Byte kind;
    U count=0, payload=0;
    Typed(File& file,Byte k,bool writer): f(file),kind(k) {
        f.checked=true;
        Byte header[16]={'S','X','G','C','T','T','0','1',k};
        if(writer) f.put(header,16); else {Byte actual[16]; f.get(actual,16);require(!memcmp(actual,header,16),"wrong stream header");}
    }
    void tally(const Record& r){
        auto role=r.h.flags&(HEAD|LOOKUP);
        require(kind==1?role==0:kind==3?role==HEAD:role==HEAD||role==LOOKUP,"invalid role");
        ++count;payload+=r.h.len;
    }
    void put(const Record& r){tally(r);r.write(f);}
    void finish(){uint32_t crc=f.crc; f.put(Byte(0));f.put(count);f.put(payload);f.put(crc);}
    bool next(Record& r){
        uint32_t crc=f.crc; Byte flags=f.get<Byte>();
        if(flags){r.read(f,flags);tally(r);return true;}

        require(f.get<U>()==count && f.get<U>()==payload && f.get<uint32_t>()==crc,"bad stream footer/CRC");
        require(!f.read(&flags,1),"trailing stream bytes");return false;
    }
};
}
