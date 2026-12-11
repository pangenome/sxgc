// Arithmetic-only gate; no corpus allocations. Test the actual rows/union rule.
#include "../runtime/bit6/chi_witness_layout.hpp"
#include <cassert>
int main() {
    unsetenv("XSA_FINISH_CHI_BUCKETS");
    assert(!chi_witness::select(120,32,16)); // 16 B left, 1 B safety, 15 B bitmap
    assert(chi_witness::select(121,32,16));  // next byte no longer fits
    const uint64_t pile=1307910802541;
    assert(chi_witness::select(pile,60ull<<30,30ull<<30));
    assert(!chi_witness::select(pile,380ull<<30,190ull<<30));
    setenv("XSA_FINISH_CHI_BUCKETS","0",1);
    assert(!chi_witness::select(pile,32,32));
    setenv("XSA_FINISH_CHI_BUCKETS","16",1);
    assert(chi_witness::select(120,32,0));
}
