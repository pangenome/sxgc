// Independent conversion of the product's two on-disk columns to the third
// (lexically concatenated raw positions). Does not use any split tables or ends.
#define main pfp_parse_program
#include "../../../xsa/runtime/pfp/parse.cpp"
#undef main
#include "../limits.hpp"
using namespace pfp;
int main(int argc,char** argv){check_study_affinity();check(argc==3,"postings FUSED_DIR RAW_BYTES");fs::path d=argv[1];U n=number(argv[2]);
    File ref(d/"phrases.ref"),ids(d/"parse.u64"),out(d/"lists",true);Map rm,im;rm.open(ref,ref.size());im.open(ids,ids.size());
    U k=ref.size()/sizeof(Phrase),m=ids.size()/8;auto* r=static_cast<const Phrase*>(rm.ptr);auto* tape=static_cast<const U*>(im.ptr);
    check(!madvise(rm.ptr,rm.size,MADV_NORMAL),"random-access references");auto cursor=std::make_unique_for_overwrite<U[]>(k);auto list=std::make_unique_for_overwrite<U[]>(m);
    U at=0;for(U i=0;i<k;++i){cursor[i]=at;at+=r[i].count;}check(at==m,"list coverage");U p=0;
    for(U i=0;i<m;++i){U id=tape[i];check(id<k && cursor[id]<m,"posting bounds");list[cursor[id]++]=p;p+=r[id].stride;}
    check(p==n,"raw coverage");at=0;for(U i=0;i<k;++i){check(list[at]==r[i].start,"posting head");at+=r[i].count;check(cursor[i]==at,"posting count");}
    out.write(0,list.get(),8*m);check(!fdatasync(out.fd),"sync lists");printf("fused_lists=%lu types=%lu positions=%lu\n",out.size(),k,m);
}
