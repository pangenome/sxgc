#pragma once
#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <cstring>

// Producer and finisher exchange this single reservation (in bytes). Zero
// means file backing; the storage shape is identical at either grant.
namespace chi_witness {
inline bool use_buckets() {
    const char* value = std::getenv("XSA_FINISH_CHI_BUCKETS");
    return !value || std::strcmp(value,"0") != 0;
}
inline uint64_t bucket_count(uint64_t n) {
    // Pile: 512 ranges, averaging 0.53-1.11 GB at 2.6-5.4% density.
    uint64_t b = 1;
    while ((b < 16 && n / b > (1u << 20)) || (b < 512 && n / b > (1ull << 32))) b *= 2;
    return b;
}
inline constexpr uint64_t buffer_values = 8192;
inline uint64_t buffer_length(uint64_t n) { return std::min(buffer_values,n); }
inline uint64_t reservation(uint64_t n) {
    return use_buckets() ? bucket_count(n)*buffer_length(n)*8 : n/8+(n%8!=0);
}
} // namespace chi_witness
