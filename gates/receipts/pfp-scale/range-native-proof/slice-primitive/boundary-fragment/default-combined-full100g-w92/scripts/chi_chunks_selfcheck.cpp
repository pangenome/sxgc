#include "chi_witness_chunks.hpp"
#include <cstdio>
#include <string>
int main(int argc, char** argv) {
    if (argc != 3) { std::fprintf(stderr, "usage: chi_chunks_selfcheck WORK_RANGE_FRAGMENT CORPUS_N\n"); return 2; }
    const std::string root = argv[1];
    const uint64_t corpus_n = std::stoull(argv[2]);
    uint64_t total_raw = 0, total_unique = 0, total_chunks = 0, total_bytes = 0;
    int checked = 0;
    for (int g = 0; g < 512; ++g) {
        const std::string path = root + "/full/range." + std::to_string(g) + "/chi";
        chi_chunks::Reader rd(path);
        const auto& m = rd.meta();
        if (m.corpus_n != corpus_n) chi_chunks::fail("corpus extent mismatch (" + path + ")");
        if (m.raw_count != m.unique_count) chi_chunks::fail("raw != unique (" + path + ")");
        if (m.zero_witness) chi_chunks::fail("zero witness on product range (" + path + ")");
        rd.verify_full();
        const uint64_t bytes = chi_chunks::file_bytes(path);
        total_raw += m.raw_count; total_unique += m.unique_count;
        total_chunks += m.chunk_count; total_bytes += bytes; ++checked;
        std::printf("range=%d raw=%llu unique=%llu chunks=%llu bytes=%llu ok=1\n",
                    g, (unsigned long long)m.raw_count, (unsigned long long)m.unique_count,
                    (unsigned long long)m.chunk_count, (unsigned long long)bytes);
    }
    std::printf("CHUNK_SELFCHECK_PASS ranges=%d raw=%llu unique=%llu chunks=%llu bytes=%llu\n",
                checked, (unsigned long long)total_raw, (unsigned long long)total_unique,
                (unsigned long long)total_chunks, (unsigned long long)total_bytes);
    return 0;
}
