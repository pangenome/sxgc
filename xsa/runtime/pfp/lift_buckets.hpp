#pragma once
#include "io.hpp"
#include "columns.hpp"

namespace pfp {
// Every target occurs once: a block of B targets needs exactly B records,
// so its temporary bucket fits in the block's own final file extent.
class LiftBuckets {
    static constexpr unsigned offset_bits = 20; // rank < 2^43, local ordinal < 2^20
    const File& inverse;
    const U n, block, buckets, batch;
    const unsigned block_shift, w;
    const U header;
    std::vector<U> counts, buffers, dense;
    std::vector<uint8_t> packed;

    static U batch_size(U budget, U block, U buckets, unsigned width) {
        // One cursor and one append buffer per bucket, one dense drain block,
        // and the packed write block. Price all of them against the budget.
        U fixed = (block + buckets) * sizeof(U);
        if (budget <= fixed) return 0;
        U per_bucket = buckets * sizeof(U) + width;
        U max_batch = (budget - fixed) / per_bucket;
        if (max_batch < 1) return 0;
        return std::bit_floor(std::min({U(8192), block, max_batch}));
    }
    U length(U b) const { return std::min(block, n - b * block); }
    void flush(U b, U used) {
        U base = b * block + counts[b] - used;
        inverse.write(header + base * sizeof(U), &buffers[b * batch], used * sizeof(U));
    }
public:
    struct Layout {
        U block,buckets,batch;
        unsigned width;
        U bytes() const { return (block+buckets*(1+batch))*sizeof(U)+batch*U(width); }
    };
    static Layout layout(U n,U budget,unsigned width) {
        U block=std::bit_floor(std::min({U(1)<<offset_bits,n,budget/(2*sizeof(U))}));
        U buckets=ceildiv(n,block);
        return {block,buckets,batch_size(budget,block,buckets,width),width};
    }
    LiftBuckets(const File& file,U count,Layout plan,unsigned width,U hdr_): inverse(file), n(count),
        block(plan.block), buckets(plan.buckets), batch(plan.batch),
        block_shift(std::countr_zero(block)), w(width), header(hdr_), counts(buckets),
        buffers(buckets*batch), dense(block), packed(batch * U(width)) {}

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
                inverse.read(header + (base + i) * sizeof(U), buffers.data(), take * sizeof(U));
                for (U j = 0; j < take; ++j) {
                    U v = buffers[j];
                    U off = v & ((U(1) << offset_bits) - 1), rank = v >> offset_bits;
                    check(off < len && !dense[off] && rank && rank <= n, "invalid destination placement");
                    dense[off] = rank;
                }
                i += take;
            }
            // All records in this extent have been read; later buckets are disjoint.
            // Pack each block in place (w <= 8): its destination ends before the
            // next block's encoded extent begins.
            for (U i = 0; i < len;) {
                U take = std::min(len - i, batch);
                for (U j = 0; j < take; ++j) xsacol::store(packed.data() + j * w, dense[i + j], w);
                inverse.write(header + (base + i) * U(w), packed.data(), take * U(w));
                i += take;
            }
        }
        std::fprintf(stderr, "PFP_LIFT_BUCKETS buckets=%" PRIu64 " block_slots=%" PRIu64 " batch_slots=%" PRIu64
            " placement_bytes=%" PRIu64 " buffer_bytes=%" PRIu64 " packed_bytes=%" PRIu64 "\n", buckets, block, batch, n * U(w),
            U((counts.size() + buffers.size() + dense.size()) * sizeof(U)), U(packed.size()));
    }
};
}
