#pragma once
// Profiling binary only. One writer per slot, including nested sample sorts.
struct alignas(64) IpsCounts {
    U compares=0, ties=0, nodes=0, partition=0, leaf=0, samples=0, flushed=0;
    U read_blocks=0, write_blocks=0, adjacent_read=0, adjacent_write=0;
    const Occ *next_read=nullptr, *next_write=nullptr;
    void block(const Occ* p, U size, bool write) {
        auto& next = write ? next_write : next_read;
        (write ? adjacent_write : adjacent_read) += p == next;
        ++(write ? write_blocks : read_blocks);
        next = p + size;
    }
};
inline IpsCounts ips_slots[256];
inline std::atomic<unsigned> ips_used{0};
inline IpsCounts& ips_counts() {
    static thread_local IpsCounts* slot = [] {
        unsigned i=ips_used.fetch_add(1); check(i<std::size(ips_slots), "too many profile threads");
        return &ips_slots[i];
    }();
    return *slot;
}
inline void print_ips_counts() {
    auto total=[](U IpsCounts::*field){U sum=0; for(auto& s:ips_slots) sum+=s.*field; return sum;};
    printf("profile compares=%lu tied_compares=%lu partitions=%lu partition_records=%lu leaf_records=%lu sample_records=%lu flushed_records=%lu\n",
        total(&IpsCounts::compares), total(&IpsCounts::ties), total(&IpsCounts::nodes), total(&IpsCounts::partition),
        total(&IpsCounts::leaf), total(&IpsCounts::samples), total(&IpsCounts::flushed));
    printf("permutation read_blocks=%lu forward_adjacent_reads=%lu write_blocks=%lu forward_adjacent_writes=%lu\n",
        total(&IpsCounts::read_blocks), total(&IpsCounts::adjacent_read), total(&IpsCounts::write_blocks), total(&IpsCounts::adjacent_write));
}
