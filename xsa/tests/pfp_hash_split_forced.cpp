// Test-only collision injection at the real naming seam. The driver supplies
// oracle ends reconstructed from the shipped tape and refs; no second parser.
#include "../runtime/pfp/hash_split.hpp"
int main(int argc,char** argv) {
    using namespace pfp;
    check(argc==4,"usage: forced RAW ORACLE_ENDS EMPTY_DIR");
    File raw(argv[1]),cuts(argv[2]); fs::path dir=argv[3]; U m=cuts.size()/8,n=raw.size();
    check(m && m<=n && cuts.size()==8*m && fs::is_empty(dir),"bad forced fixture");
    std::vector<uint8_t> text(n); std::vector<U> end(m),ids(m);
    raw.read(0,text.data(),n); cuts.read(0,end.data(),m*8);
    File refs(dir/"phrases.ref",true); Scratch scratch{256<<20};
    hash_split::name<0>({text.data(),end.data(),n},m,dir,refs,ids.data(),1,(1<<20)+(384<<10),scratch);
    File(dir/"parse.u64",true).write(0,ids.data(),8*m);
}
