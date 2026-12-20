#include "chi_witness_chunks.hpp"
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

using namespace chi_chunks;
using u64 = uint64_t;

static constexpr size_t NFRAG = 512;
static constexpr u64 NWIN = 64;
static constexpr u64 CHUNK_VALUES = 256;
static constexpr u64 CHUNKS_PER_FRAG = 721;   // 100 GB: 369,287 chunks / 512 bands
static constexpr u64 VALUES_PER_FRAG = CHUNKS_PER_FRAG * CHUNK_VALUES;
static constexpr u64 CORPUS_N = 400000000ULL;  // > sum of disjoint values
static constexpr size_t BLOCK_BYTES = 31;      // 7680 B / ~248 (same refills/chunk)

static std::string fpath(const std::string& dir, size_t i) {
    return dir + "/s512." + std::to_string(i) + ".chi";
}

static int gen(const std::string& dir) {
    std::filesystem::create_directories(dir);
    u64 raw_total = 0, chunk_total = 0, bytes_total = 0;
    for (size_t i = 0; i < NFRAG; ++i) {
        WriterConfig cfg;
        cfg.chunk_values = CHUNK_VALUES;
        cfg.buffer_values = 1u << 21;
        cfg.max_open_runs = 32;
        Writer w(fpath(dir, i), CORPUS_N, cfg);
        // Disjoint across fragments, sorted increasing, uniformly spread over
        // the corpus: fragment i owns global slots g % NFRAG == i.
        const u64 step = CORPUS_N / (VALUES_PER_FRAG * NFRAG);
        for (u64 j = 0; j < VALUES_PER_FRAG; ++j) {
            const u64 v = (j * NFRAG + i) * step + ((j * 131 + i * 17) % step);
            w.add(v);
        }
        w.finish();
        Reader rd(fpath(dir, i));
        raw_total += rd.meta().raw_count;
        chunk_total += rd.meta().chunk_count;
        bytes_total += file_bytes(fpath(dir, i));
    }
    std::fprintf(stderr,
        "SYNTH512_GEN fragments=%zu windows=%llu chunks=%llu raw=%llu bytes=%llu "
        "chunk_values=%llu corpus_n=%llu\n",
        NFRAG, (unsigned long long)NWIN, (unsigned long long)chunk_total,
        (unsigned long long)raw_total, (unsigned long long)bytes_total,
        (unsigned long long)CHUNK_VALUES, (unsigned long long)CORPUS_N);
    return 0;
}

static int run(const std::string& dir, int threads, int passes) {
    auto t0 = std::chrono::steady_clock::now();
    FdCache cache(64);
    std::vector<std::unique_ptr<Reader>> readers(NFRAG);
    for (size_t i = 0; i < NFRAG; ++i) {
        readers[i] = std::make_unique<Reader>(fpath(dir, i), ReaderConfig(), &cache);
        readers[i]->validate_payload();
    }
    const size_t nwin = size_t(NWIN);
    std::vector<u64> counts(nwin, 0);
    std::vector<std::thread> ths;
    std::atomic<size_t> next{0};
    std::exception_ptr err;
    std::mutex emu;
    for (int t = 0; t < threads; ++t) ths.emplace_back([&] {
        try {
            for (;;) {
                const size_t r = next.fetch_add(1, std::memory_order_relaxed);
                if (r >= nwin) break;
                const u64 lo = u64((__uint128_t(CORPUS_N) * r) / nwin);
                const u64 hi = u64((__uint128_t(CORPUS_N) * (r + 1)) / nwin);
                std::vector<std::pair<uint32_t, std::pair<size_t, size_t>>> slices;
                slices.reserve(NFRAG);
                for (size_t i = 0; i < NFRAG; ++i) {
                    const auto loc = locate_chunks(*readers[i], lo, hi);
                    if (loc.first < loc.second)
                        slices.push_back({uint32_t(i), loc});
                }
                u64 total = 0;
                for (int pass = 0; pass < passes; ++pass) {
                    std::vector<std::unique_ptr<WindowCursor>> leaves;
                    leaves.reserve(slices.size());
                    CursorConfig cfg;
                    cfg.block_bytes = BLOCK_BYTES;
                    for (const auto& s : slices) {
                        auto c = std::make_unique<WindowCursor>(
                            *readers[s.first], lo, hi, s.second.first, s.second.second, cfg);
                        if (!c->done()) leaves.push_back(std::move(c));
                    }
                    MergeTreeShape shape;
                    auto root = build_merge_tree(std::move(leaves), 64, &shape);
                    if (!root) continue;
                    u64 v = 0, c = 0, sum = 0;
                    while (root->next(v)) { ++c; sum += v; }
                    if (pass == 0) total = c + (sum & 1);
                    else if (total != c + (sum & 1)) {
                        std::lock_guard<std::mutex> lk(emu);
                        err = std::make_exception_ptr(std::runtime_error("pass mismatch"));
                    }
                }
                counts[r] = total;
            }
        } catch (...) {
            std::lock_guard<std::mutex> lk(emu);
            err = std::current_exception();
        }
    });
    for (auto& th : ths) th.join();
    if (err) std::rethrow_exception(err);
    auto t1 = std::chrono::steady_clock::now();
    double s = std::chrono::duration<double>(t1 - t0).count();
    u64 total = 0;
    for (u64 c : counts) total += c;
    std::printf("SYNTH512_RUN fragments=%zu windows=%llu threads=%d passes=%d "
                "distinct=%llu block_bytes=%zu wall=%.6f",
                NFRAG, (unsigned long long)NWIN, threads, passes,
                (unsigned long long)total, BLOCK_BYTES, s);
#ifndef OLD_HEADER
    std::printf(" fd_open_peak=%zu fd_opens=%zu fd_evictions=%zu fd_hits=%zu fd_misses=%zu",
                cache.peak_open(), cache.opens(), cache.evictions(),
                cache.hits(), cache.misses());
#endif
    std::printf("\n");
    return 0;
}

int main(int argc, char** argv) {
    if (argc < 3) return 2;
    try {
        if (std::string(argv[1]) == "gen") return gen(argv[2]);
        if (std::string(argv[1]) == "run") {
            const int threads = argc > 3 ? std::atoi(argv[3]) : 64;
            const int passes = argc > 4 ? std::atoi(argv[4]) : 2;
            return run(argv[2], threads, passes);
        }
    } catch (const std::exception& e) {
        std::fprintf(stderr, "SYNTH512_FAIL: %s\n", e.what());
        return 1;
    }
    return 2;
}
