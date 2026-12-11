// Out-of-band gate for small fixtures. Replay every trigger in RAW, without
// consuming a typed stream or using any candidate naming/projection code.
#include "../../../xsa/runtime/pfp/io.hpp"
#include "../../../xsa/runtime/rolling/pfp_trigger.hpp"
#include <array>

namespace {
using namespace pfp;
template<class T> std::vector<T> load(const fs::path& path) {
    File f(path); check(f.size()%sizeof(T)==0,"partial verifier input");
    std::vector<T> data(f.size()/sizeof(T)); f.read(0,data.data(),f.size()); return data;
}
}

int main(int argc,char** argv) {
    using namespace pfp;
    check(argc==3,"usage: verify_bridge RAW COLUMNS");
    U n=File(argv[1]).size(); check(n && n<=100000503,"verifier is for <=100000503-byte fixtures");
    auto raw=load<uint8_t>(argv[1]); fs::path dir=argv[2];
    auto tape=load<U>(dir/"parse.u64"); auto refs=load<Phrase>(dir/"phrases.ref");
    auto vocab=load<uint8_t>(dir/"vocab"); auto hist=load<U>(dir/"histogram");
    U k=refs.size(),m=tape.size(),start=0,ordinal=0;
    check(k && k<=m && m<=n && vocab.size()>=8*(k+1) && hist.size()==256,"bad column shape");
    auto offset=[&](U id){U v; std::memcpy(&v,vocab.data()+8*id,8);return v;};
    check(offset(0)==8*(k+1) && offset(k)==vocab.size(),"bad vocab header");
    std::vector<U> counts(k);
    auto occurrence=[&](U end){
        check(ordinal<m && tape[ordinal]<k,"bad ordinal ID"); U id=tape[ordinal++];
        auto [rep,stride,count]=refs[id]; U len=end-start+(end==n?0:xsa_pfp::width);
        check(stride==end-start,"stride differs from trigger distance");
        check(counts[id]++ || rep==start,"head is not first original position");
        U lo=offset(id),hi=offset(id+1);
        check(lo<=hi && hi<=vocab.size() && hi-lo==len,"word extent");
        check(!std::memcmp(raw.data()+start,vocab.data()+lo,len),"ID names wrong payload");
        check((end==n)==(n-rep==stride),"ID names wrong terminal status");
        start=end;
    };
    std::array<U,256> census{};
    for(U pos=0;pos<n;++pos){
        ++census[raw[pos]];
        if(pos && n-pos>=xsa_pfp::width && xsa_pfp::trigger(raw.data()+pos))occurrence(pos);
    }
    occurrence(n); check(ordinal==m,"unconsumed ordinal IDs");
    check(std::equal(hist.begin(),hist.end(),census.begin()),"incorrect raw histogram");
    U total=0,owned=0,duplicates=0,wide=0;
    for(U id=0;id<k;++id){
        check(counts[id] && counts[id]==refs[id].count,"type multiplicity");
        total+=counts[id]; owned+=refs[id].stride; duplicates+=counts[id]>1;
        wide+=offset(id+1)-offset(id)>16;
    }
    check(total==m,"count sum differs from occurrence count");
    printf("n=%lu m=%lu k=%lu count_sum=%lu owned_offsets=%lu duplicate_types=%lu wide_types=%lu\n",
           n,m,k,total,owned,duplicates,wide);
}
