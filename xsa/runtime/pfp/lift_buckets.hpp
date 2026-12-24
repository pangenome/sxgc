#pragma once
#include "io.hpp"
#include "columns.hpp"

namespace pfp {
// Every target occurs once: a block of B targets needs exactly B records,
// so its temporary bucket fits in the block's own final file extent.  A wave
// of independent range expansions may write disjoint bucket reservations
// concurrently: per-lane append buffers reserve a contiguous slot range at
// flush time with an atomic count; placement record order inside a bucket is
// immaterial because finish() scatters by the target offset recorded in each.
class LiftBuckets {
    static constexpr unsigned offset_bits = 20; // rank < 2^43, local ordinal < 2^20
    const File& inverse;
    const U n, block, buckets, batch, lanes;
    const unsigned block_shift, w;
    const U header;
    std::vector<U> counts, used, buffers, dense;
    std::vector<uint8_t> packed;

    static U batch_size(U budget, U block, U buckets, unsigned width, U lanes) {
        // One cursor per (lane,bucket), one lane-bucket buffer, one dense
        // drain block, and one packed write block.
        U fixed = (block + buckets + lanes*buckets) * sizeof(U);
        if (budget <= fixed) return 0;
        U per_bucket = lanes*buckets*sizeof(U) + width;
        U max_batch = (budget - fixed) / per_bucket;
        if (max_batch < 1) return 0;
        return std::bit_floor(std::min({U(8192), block, max_batch}));
    }
    U length(U b) const { return std::min(block, n - b * block); }
    void flush(U lane, U b, U count) {
        U at = __atomic_fetch_add(&counts[b], count, __ATOMIC_RELAXED);
        check(at + count <= length(b), "overfilled destination bucket");
        inverse.write(header + (b * block + at) * sizeof(U),
                      &buffers[(lane*buckets + b) * batch], count * sizeof(U));
    }
public:
    struct Layout {
        U block,buckets,batch,lanes;
        unsigned width;
        U bytes() const {
            return (block + buckets + lanes*buckets + lanes*buckets*batch) * sizeof(U)
                + batch * U(width);
        }
    };
    static Layout layout(U n, U budget, unsigned width, U max_lanes) {
        U lanes = max_lanes ? max_lanes : 1;
        U block = std::bit_floor(std::min({U(1)<<offset_bits, n, budget/(2*sizeof(U))}));
        U buckets = ceildiv(n, block);
        return {block, buckets, batch_size(budget, block, buckets, width, lanes), lanes, width};
    }
    LiftBuckets(const File& file, U count, Layout plan, unsigned width, U hdr_): inverse(file), n(count),
        block(plan.block), buckets(plan.buckets), batch(plan.batch), lanes(plan.lanes),
        block_shift(std::countr_zero(block)), w(width), header(hdr_), counts(buckets),
        used(lanes*buckets, 0), buffers(lanes*buckets*batch), dense(block), packed(batch * U(width)) {}

    void set(U target, U rank, U lane = 0) {
        U b = target >> block_shift, ui = lane*buckets + b, at = used[ui];
        check(b < buckets, "overfilled destination bucket");
        check(at < batch, "invalid destination bucket buffer");
        buffers[ui*batch + at] = (rank << offset_bits) | (target & (block - 1));
        ++at;
        if (at == batch) { flush(lane, b, batch); at = 0; }
        used[ui] = at;
    }
    // Flush the partial lane-bucket buffers after a wave of concurrent lane
    // expansions.  Slots are reserved atomically; bucket record order is
    // immaterial to the dense scatter in finish().
    void flush_partial(U used_lanes) {
        for (U lane = 0; lane < used_lanes && lane < lanes; ++lane)
            for (U b = 0; b < buckets; ++b) {
                U ui = lane*buckets + b, at = used[ui];
                if (at) { flush(lane, b, at); used[ui] = 0; }
            }
    }
    void finish() {
        for (U u: used) check(u == 0, "unflushed destination bucket buffer");
        for (U b = 0; b < buckets; ++b) {
            check(counts[b] == length(b), "short destination bucket");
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
            " lanes=%" PRIu64 " placement_bytes=%" PRIu64 " buffer_bytes=%" PRIu64 " packed_bytes=%" PRIu64 "\n",
            buckets, block, batch, lanes, n * U(w),
            U((counts.size() + used.size() + buffers.size() + dense.size()) * sizeof(U)), U(packed.size()));
    }
};
}
