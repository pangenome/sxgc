#pragma once
#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include "../shape_residency.hpp"

namespace chi_witness {
inline uint64_t bucket_count(uint64_t n) {
    // Pile: 512 ranges, averaging 0.53-1.11 GB at 2.6-5.4% density.
    uint64_t b = 1;
    while ((b < 16 && n / b > (1u << 20)) || (b < 512 && n / b > (1ull << 32))) b *= 2;
    return b;
}
inline constexpr uint64_t buffer_values = 8192;
inline uint64_t buffer_length(uint64_t n) { return std::min(buffer_values,n); }
inline uint64_t reservation(uint64_t n,bool buckets) {
    return buckets ? bucket_count(n)*buffer_length(n)*8 : n/8+(n%8!=0);
}
// The producer communicates the decision even when the backing reservation is zero.
struct Reservation { uint64_t buckets, bytes; };
inline bool select(uint64_t n,uint64_t grant,uint64_t occupied) {
    const auto margin=grant-shape_residency::usable(grant-std::min(grant,occupied));
    const auto bitmap=reservation(n,false), buffers=reservation(n,true);
    auto shape=shape_residency::choose(bitmap,grant,margin,shape_residency::forced("XSA_FINISH_CHI_BUCKETS"));
    // A density scenario, not measured scratch or an upper bound on skew/replay.
    const auto spool=(n/10*3 + ((n%10)*3+9)/10)*8;
    shape_residency::journal("chi",shape,bitmap,grant,margin,buffers+spool,
        "buffer_bytes="+std::to_string(buffers)+" spool_estimate="+std::to_string(spool)+" density_percent=30");
    return shape.buckets;
}
} // namespace chi_witness
