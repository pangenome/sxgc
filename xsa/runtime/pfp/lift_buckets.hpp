#pragma once
#include "io.hpp"

namespace pfp {
// Every target occurs once: a block of B targets needs exactly B records,
// so its temporary bucket fits in the block's own final file extent.
class LiftBuckets {
    static constexpr unsigned offset_bits = 20; // rank < 2^43, local ordinal < 2^20
    const File& inverse;
    const U n, block, buckets, batch;
    const unsigned block_shift;
    std::vector<U> counts, buffers, dense;

    static U batch_size(U budget, U block, U buckets) {
        // One cursor and one append buffer per bucket, plus one dense drain block.
        U per = (budget / sizeof(U) - block) / buckets;
        if (per < 2) return 0;
        return std::bit_floor(std::min({U(8192), block, per - 1}));
    }
    U length(U b) const { return std::min(block, n - b * block); }
    void flush(U b, U used) {
        inverse.write((b * block + counts[b] - used) * sizeof(U), &buffers[b * batch], used * sizeof(U));
    }
public:
    struct Layout {
        U block,buckets,batch;
        U bytes() const { return (block+buckets*(1+batch))*sizeof(U); }
    };
    static Layout layout(U n,U budget) {
        U block=std::bit_floor(std::min({U(1)<<offset_bits,n,budget/(2*sizeof(U))}));
        U buckets=ceildiv(n,block);
        return {block,buckets,batch_size(budget,block,buckets)};
    }
    LiftBuckets(const File& file,U count,Layout plan): inverse(file), n(count),
        block(plan.block), buckets(plan.buckets), batch(plan.batch),
        block_shift(std::countr_zero(block)), counts(buckets), buffers(buckets*batch), dense(block) {}

    void set(U target, U rank) {
        U b = target >> block_shift, used = counts[b] & (batch - 1);
        check(counts[b] < length(b), "overfilled destination bucket");
        buffers[b * batch + used] = (rank << offset_bits) | (target & (block - 1));
        ++counts[b];
        if (used + 1 == batch) flush(b, batch);
    }
    void finish() {
        for (U b = 0; b < buckets; ++b) {
            check(counts[b] == length(b), "short destination bucket");
            flush(b, counts[b] & (batch - 1));
        }
        for (U b = 0; b < buckets; ++b) {
            U base = b * block, len = length(b);
            std::fill_n(dense.data(), len, 0);
            for (U i = 0; i < len;) {
                U take = std::min(len - i, U(buffers.size()));
                inverse.read((base + i) * sizeof(U), buffers.data(), take * sizeof(U));
                for (U j = 0; j < take; ++j) {
                    U off = buffers[j] & ((U(1) << offset_bits) - 1), rank = buffers[j] >> offset_bits;
                    check(off < len && !dense[off] && rank && rank <= n, "invalid destination placement");
                    dense[off] = rank;
                }
                i += take;
            }
            // All records in this extent have been read; later buckets are disjoint.
            inverse.write(base * sizeof(U), dense.data(), len * sizeof(U));
        }
        std::fprintf(stderr, "PFP_LIFT_BUCKETS buckets=%" PRIu64 " block_slots=%" PRIu64 " batch_slots=%" PRIu64
            " placement_bytes=%" PRIu64 " buffer_bytes=%" PRIu64 "\n", buckets, block, batch, n * sizeof(U),
            (counts.size() + buffers.size() + dense.size()) * sizeof(U));
    }
};
}
