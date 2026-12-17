// Private tests and conversion tool for the compressed chi witness chunks
// prototype.  Compiled only by the gate test script with
// -DPFP_COMPRESSED_CHI_CHUNKS; not part of the product bundle.
#include "chi_witness_chunks.hpp"

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <set>
#include <sstream>
#include <string>
#include <vector>

namespace fs = std::filesystem;
using chi_chunks::Entry;
using chi_chunks::Metadata;
using chi_chunks::Reader;
using chi_chunks::ReaderConfig;
using chi_chunks::ReaderPool;
using chi_chunks::Writer;
using chi_chunks::WriterConfig;
using u64 = uint64_t;
using u8 = uint8_t;

[[noreturn]] static void fatal(const std::string& msg) {
    std::fprintf(stderr, "CHI_CHUNKS_TEST_FAIL: %s\n", msg.c_str());
    throw std::runtime_error(msg);
}
static void require(bool ok, const std::string& what) { if (!ok) fatal(what); }

static u64 rng_state = 0x9e3779b97f4a7c15ULL;
static u64 rng() {
    rng_state ^= rng_state << 7;
    rng_state ^= rng_state >> 9;
    rng_state ^= rng_state << 8;
    return rng_state;
}

static void write_raw(const std::string& path, const std::vector<u64>& vals) {
    FILE* f = std::fopen(path.c_str(), "wb");
    require(f != nullptr, "open raw " + path);
    if (!vals.empty())
        require(std::fwrite(vals.data(), sizeof(u64), vals.size(), f) == vals.size(),
                "write raw " + path);
    require(std::fclose(f) == 0, "close raw " + path);
}

static std::vector<u8> read_bytes(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    require(in.good(), "read " + path);
    return std::vector<u8>((std::istreambuf_iterator<char>(in)),
                           std::istreambuf_iterator<char>());
}
static void write_bytes(const std::string& path, const std::vector<u8>& bytes) {
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    require(out.good(), "write " + path);
    if (!bytes.empty()) out.write(reinterpret_cast<const char*>(bytes.data()), bytes.size());
    require(out.good(), "write complete " + path);
}

static std::vector<u64> unique_sorted(const std::vector<u64>& vals) {
    std::vector<u64> u = vals;
    std::sort(u.begin(), u.end());
    u.erase(std::unique(u.begin(), u.end()), u.end());
    return u;
}

static std::string refusal(const std::function<void()>& fn, const std::string& needle) {
    try {
        fn();
    } catch (const std::exception& e) {
        const std::string msg = e.what();
        if (msg.find(needle) == std::string::npos)
            fatal("refusal message '" + msg + "' does not name '" + needle + "'");
        return msg;
    }
    fatal("expected refusal naming '" + needle + "'");
}

static void fix_header_checksum(std::vector<u8>& b) {
    require(b.size() >= chi_chunks::HEADER_BYTES, "header size");
    chi_chunks::put_u64(b.data() + chi_chunks::HDR_HEADER_CHECKSUM, 0);
    const u64 sum = chi_chunks::fnv1a_bytes(chi_chunks::FNV_OFFSET, b.data(),
                                            chi_chunks::HEADER_BYTES);
    chi_chunks::put_u64(b.data() + chi_chunks::HDR_HEADER_CHECKSUM, sum);
}

static void selftest(const std::string& dir) {
    size_t roundtrips = 0, refusals = 0, query_checks = 0, determinism = 0;
    // zero-witness representation
    {
        const std::string p = dir + "/zero.chi";
        Writer w(p, 1000);
        w.finish();
        Reader rd(p);
        require(rd.meta().zero_witness && rd.meta().raw_count == 0 &&
                rd.meta().unique_count == 0 && rd.meta().chunk_count == 0,
                "zero-witness metadata");
        size_t seen = 0;
        rd.for_each([&](u64) { ++seen; });
        require(seen == 0 && !rd.lookup(0) && rd.count_range(0, 1000) == 0,
                "zero-witness queries");
        rd.verify_full();
        const std::string raw = dir + "/zero.raw";
        write_raw(raw, {});
        rd.verify_against_raw(raw, 0);
        ++roundtrips;
    }
    // single / dense / sparse
    for (const auto& vals : std::vector<std::vector<u64>>{
             {0}, {999}, {0, 1, 2, 3, 4}, {0, 500, 999}, {999, 0, 500, 0, 999}}) {
        const std::string p = dir + "/case.chi";
        const std::string raw = dir + "/case.raw";
        WriterConfig cfg;
        cfg.chunk_values = 2;
        cfg.buffer_values = 3;
        cfg.max_open_runs = 2;
        Writer w(p, 1000, cfg);
        for (u64 v : vals) w.add(v);
        w.finish();
        Reader rd(p);
        const auto u = unique_sorted(vals);
        std::vector<u64> got;
        rd.for_each([&](u64 v) { got.push_back(v); });
        require(got == u, "small multiset roundtrip");
        require(rd.meta().raw_count == vals.size() && rd.meta().unique_count == u.size(),
                "small multiset counts");
        write_raw(raw, vals);
        rd.verify_against_raw(raw, vals.size() * 8);
        ++roundtrips;
    }
    // deterministic multiset seeds, chunk-boundary independence, exact queries
    for (u64 seed = 1; seed <= 8; ++seed) {
        rng_state = seed * 0x9e3779b97f4a7c15ULL + 17;
        const u64 n = 5000 + seed * 1234;
        const size_t raw_n = size_t(50 + seed * 1331);
        std::vector<u64> vals;
        vals.reserve(raw_n);
        for (size_t i = 0; i < raw_n; ++i) {
            const u64 r = rng() % 100;
            // include duplicates, dense pockets, extremes and sparse positions
            u64 v;
            if (r < 8) v = 0;
            else if (r < 16) v = n - 1;
            else if (r < 35) v = (rng() % 32);
            else if (r < 55) v = (rng() % 4096) + n - 4096;
            else v = rng() % n;
            vals.push_back(v);
        }
        const std::string raw = dir + "/seed.raw";
        write_raw(raw, vals);
        const auto expect = unique_sorted(vals);
        const u64 chunk_values = 17 + seed * 13;
        const std::string first_path = dir + "/seed-first.chi";
        std::vector<u8> first_bytes;
        for (u64 buffer : {u64(5), u64(37), u64(4096), u64(100000)}) {
            for (size_t fanin : {size_t(2), size_t(4), size_t(32)}) {
                WriterConfig cfg;
                cfg.chunk_values = chunk_values;
                cfg.buffer_values = buffer;
                cfg.max_open_runs = fanin;
                const std::string p = first_bytes.empty() ? first_path : (dir + "/seed-can.chi");
                Writer w(p, n, cfg);
                // vary arrival chunking: feed in blocks whose boundaries move
                size_t at = 0, step = 1 + (buffer % 97);
                while (at < vals.size()) {
                    const size_t take = std::min(step, vals.size() - at);
                    for (size_t j = 0; j < take; ++j) w.add(vals[at + j]);
                    at += take;
                    step += 3;
                }
                w.finish();
                Reader rd(p);
                require(rd.meta().raw_count == vals.size() &&
                        rd.meta().unique_count == expect.size(), "seed metadata counts");
                require(rd.meta().first == expect.front() && rd.meta().last == expect.back(),
                        "seed first/last");
                std::vector<u64> got;
                rd.for_each([&](u64 v) { got.push_back(v); });
                require(got == expect, "seed decoded sequence");
                rd.verify_against_raw(raw, vals.size() * 8);
                const auto bytes = read_bytes(p);
                if (first_bytes.empty()) { first_bytes = bytes; }
                else require(bytes == first_bytes,
                             "chunk output depends on buffer/fanin/arrival boundaries");
                ++determinism;
                ++roundtrips;
            }
        }
        // chunk boundary variations: same set, different partition sizes
        for (u64 cv : {u64(1), u64(2), u64(3), u64(31), u64(100000)}) {
            WriterConfig cfg;
            cfg.chunk_values = cv;
            cfg.buffer_values = 43;
            cfg.max_open_runs = 3;
            const std::string p = dir + "/seed-cv.chi";
            Writer w(p, n, cfg);
            for (u64 v : vals) w.add(v);
            w.finish();
            Reader rd(p);
            std::vector<u64> got;
            rd.for_each([&](u64 v) { got.push_back(v); });
            require(got == expect, "chunk_values variation changed decoded set");
            rd.verify_full();
            ++determinism;
        }
        // searchable partitions and queries (avoid assuming fragment disjointness)
        Reader rd(first_path);
        const u64 span = n;
        for (int q = 0; q < 300; ++q) {
            const u64 v = (rng() % (span + 2));
            const bool want = std::binary_search(expect.begin(), expect.end(), v);
            require(rd.lookup(v) == want, "lookup mismatch at " + std::to_string(v));
            const u64 lo = rng() % (span + 1);
            const u64 hi = (lo + (rng() % 777)) % (span + 1);
            const u64 a = std::min(lo, hi), b = std::max(lo, hi);
            std::vector<u64> got;
            rd.for_each_range(a, b, [&](u64 x) { got.push_back(x); });
            std::vector<u64> want_range;
            for (u64 x : expect) if (x >= a && x < b) want_range.push_back(x);
            require(got == want_range, "range partition mismatch");
            require(rd.count_range(a, b) == want_range.size(), "count_range mismatch");
            ++query_checks;
        }
    }
    // union exactness across overlapping fragments (avoid disjointness assumption)
    {
        const u64 n = 4096;
        const std::vector<std::vector<u64>> frags = {
            {5, 1, 5, 9, 0, 9, 5, 4095}, {1, 7, 7, 100, 4095}, {}, {0, 2, 4, 100, 4094}};
        std::vector<u64> all;
        u64 raw_total = 0;
        std::set<u64> join;
        for (size_t i = 0; i < frags.size(); ++i) {
            const std::string p = dir + "/union-" + std::to_string(i) + ".chi";
            WriterConfig cfg; cfg.chunk_values = 2; cfg.buffer_values = 3; cfg.max_open_runs = 2;
            Writer w(p, n, cfg);
            for (u64 v : frags[i]) w.add(v);
            w.finish();
            Reader rd(p);
            require(rd.meta().raw_count == frags[i].size(), "union fragment raw count");
            raw_total += rd.meta().raw_count;
            rd.for_each([&](u64 v) { join.insert(v); });
            all.insert(all.end(), frags[i].begin(), frags[i].end());
        }
        const auto expect = unique_sorted(all);
        require(std::vector<u64>(join.begin(), join.end()) == expect, "fragment union exactness");
        require(raw_total == all.size(), "fragment union raw sum");
    }
    // bounded reader FD cache
    {
        ReaderPool pool(3);
        std::vector<std::vector<u64>> expected_sets(12);
        for (size_t i = 0; i < 12; ++i) {
            const std::string p = dir + "/pool-" + std::to_string(i) + ".chi";
            WriterConfig cfg; cfg.chunk_values = 4; cfg.buffer_values = 4; cfg.max_open_runs = 2;
            Writer w(p, 10000, cfg);
            std::vector<u64> raw_vals;
            for (u64 j = 0; j < 200; ++j) {
                const u64 v = (j * 37 + i * 11) % 10000;
                raw_vals.push_back(v);
                w.add(v);
            }
            w.finish();
            expected_sets[i] = unique_sorted(raw_vals);
        }
        u64 checks = 0;
        for (size_t r = 0; r < 4; ++r) {
            for (size_t i = 0; i < 12; ++i) {
                const std::string p = dir + "/pool-" + std::to_string(i) + ".chi";
                Reader& rd = pool.get(p);
                require(pool.open_count() <= 3, "ReaderPool open bound exceeded");
                const u64 v = (r * 1000 + i * 37) % 10000;
                const bool want = std::binary_search(expected_sets[i].begin(),
                                                     expected_sets[i].end(), v);
                require(rd.lookup(v) == want, "ReaderPool lookup mismatch");
                require(rd.count_range(0, 10000) == expected_sets[i].size(),
                        "ReaderPool count mismatch");
                ++checks;
            }
        }
        require(checks > 0, "ReaderPool queries");
    }
    // corruption / truncation / version / magic / checksum refusals by name
    {
        const u64 n = 8192;
        std::vector<u64> vals;
        for (u64 i = 0; i < 1500; ++i) vals.push_back((i * 5) % n);
        const std::string good = dir + "/corrupt-good.chi";
        WriterConfig cfg; cfg.chunk_values = 23; cfg.buffer_values = 31; cfg.max_open_runs = 3;
        Writer w(good, n, cfg);
        for (u64 v : vals) w.add(v);
        w.finish();
        Reader proof(good);
        proof.verify_full();
        const auto bytes = read_bytes(good);

        auto expect_refusal_file = [&](const std::string& name, const std::vector<u8>& data,
                                       const std::string& needle) {
            const std::string p = dir + "/corrupt-" + name + ".chi";
            write_bytes(p, data);
            const std::string msg = refusal([&] {
                Reader rd(p);
                rd.verify_full();
            }, needle);
            std::printf("REFUSAL_PASS case=%s message=%s\n", name.c_str(), msg.c_str());
            ++refusals;
        };
        {
            auto b = bytes; b[0] ^= 1;
            expect_refusal_file("magic", b, "magic mismatch");
        }
        {
            auto b = bytes; chi_chunks::put_u64(b.data() + chi_chunks::HDR_VERSION, 2);
            expect_refusal_file("version", b, "version mismatch");
        }
        {
            auto b = bytes; chi_chunks::put_u64(b.data() + chi_chunks::HDR_HEADER_BYTES, 200);
            expect_refusal_file("header-length", b, "header length mismatch");
        }
        {
            auto b = bytes; b[chi_chunks::HDR_RAW_COUNT] ^= 1;
            expect_refusal_file("header-checksum", b, "header checksum mismatch");
        }
        {
            auto b = bytes; b.resize(chi_chunks::HEADER_BYTES - 7);
            expect_refusal_file("truncated-header", b, "truncated header");
        }
        {
            auto b = bytes; b.resize(bytes.size() - 5);
            expect_refusal_file("truncated-tail", b, "truncated");
        }
        {
            auto b = bytes; b.push_back(0);
            expect_refusal_file("trailing", b, "trailing bytes");
        }
        {
            auto b = bytes;
            // flip a byte in the index region
            b[b.size() - 1] ^= 1;
            expect_refusal_file("index-checksum", b, "index checksum mismatch");
        }
        {
            auto b = bytes;
            // flip a byte in the first chunk payload (after the 192-byte header)
            b[chi_chunks::HEADER_BYTES] ^= 1;
            expect_refusal_file("chunk-checksum", b, "checksum mismatch");
        }
        {
            auto b = bytes;
            chi_chunks::put_u64(b.data() + chi_chunks::HDR_FLAGS,
                                (8ull << chi_chunks::CODEC_SHIFT));
            fix_header_checksum(b);
            expect_refusal_file("codec", b, "codec unsupported");
        }
        {
            auto b = bytes;
            const u64 flags = chi_chunks::get_u64(b.data() + chi_chunks::HDR_FLAGS) |
                              chi_chunks::FLAG_ZERO;
            chi_chunks::put_u64(b.data() + chi_chunks::HDR_FLAGS, flags);
            fix_header_checksum(b);
            expect_refusal_file("zero-flag", b, "zero-witness flag inconsistent");
        }
        {
            auto b = bytes;
            chi_chunks::put_u64(b.data() + chi_chunks::HDR_RESERVED, 1);
            fix_header_checksum(b);
            expect_refusal_file("reserved", b, "reserved header fields nonzero");
        }
    }
    std::printf("CHI_CHUNKS_SELFTEST_PASS roundtrips=%zu determinism=%zu queries=%zu "
                "refusals=%zu pool_fd_bound=3 zero_witness=1 union=1\n",
                roundtrips, determinism, query_checks, refusals);
}

static int convert_main(const std::string& raw_path, const std::string& out_path, u64 n) {
    chi_chunks::WriterConfig cfg;
    chi_chunks::convert_raw_file(raw_path, out_path, n, cfg);
    Reader rd(out_path);
    const auto& m = rd.meta();
    std::printf("CHI_CHUNKS_CONVERT raw=%s out=%s corpus_n=%llu raw_count=%llu "
                "unique_count=%llu first=%llu last=%llu chunks=%llu raw_bytes=%llu "
                "chunk_bytes=%llu saved_bytes=%llu exact=1\n",
                raw_path.c_str(), out_path.c_str(), (unsigned long long)n,
                (unsigned long long)m.raw_count, (unsigned long long)m.unique_count,
                (unsigned long long)m.first, (unsigned long long)m.last,
                (unsigned long long)m.chunk_count,
                (unsigned long long)chi_chunks::file_bytes(raw_path),
                (unsigned long long)chi_chunks::file_bytes(out_path),
                (unsigned long long)(chi_chunks::file_bytes(raw_path) -
                                     chi_chunks::file_bytes(out_path)));
    return 0;
}

static int verify_main(const std::string& chunk_path, const std::string& raw_path, u64 n) {
    Reader rd(chunk_path);
    const auto& m = rd.meta();
    if (m.corpus_n != n) chi_chunks::fail("corpus extent mismatch");
    rd.verify_against_raw(raw_path, chi_chunks::file_bytes(raw_path));
    std::printf("CHI_CHUNKS_VERIFY raw=%s chunk=%s corpus_n=%llu raw_count=%llu "
                "unique_count=%llu raw_bytes=%llu chunk_bytes=%llu exact=1\n",
                raw_path.c_str(), chunk_path.c_str(), (unsigned long long)n,
                (unsigned long long)m.raw_count, (unsigned long long)m.unique_count,
                (unsigned long long)chi_chunks::file_bytes(raw_path),
                (unsigned long long)chi_chunks::file_bytes(chunk_path));
    return 0;
}

static int query_main(const std::string& chunk_path, u64 v) {
    Reader rd(chunk_path);
    std::printf("CHI_CHUNKS_QUERY path=%s value=%llu present=%d\n", chunk_path.c_str(),
                (unsigned long long)v, int(rd.lookup(v)));
    return 0;
}

int main(int argc, char** argv) {
    try {
        if (argc >= 3 && std::string(argv[1]) == "selftest") {
            selftest(argv[2]);
            return 0;
        }
        if (argc == 5 && std::string(argv[1]) == "convert")
            return convert_main(argv[2], argv[3], std::stoull(argv[4]));
        if (argc == 5 && std::string(argv[1]) == "verify")
            return verify_main(argv[2], argv[3], std::stoull(argv[4]));
        if (argc == 4 && std::string(argv[1]) == "query")
            return query_main(argv[2], std::stoull(argv[3]));
        std::fprintf(stderr,
            "usage: chi_witness_chunks_test selftest DIR\n"
            "       chi_witness_chunks_test convert RAW_CHI OUT_CHUNK CORPUS_N\n"
            "       chi_witness_chunks_test verify CHUNK RAW_CHI CORPUS_N\n"
            "       chi_witness_chunks_test query CHUNK VALUE\n");
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "CHI_CHUNKS_TEST_FATAL: %s\n", e.what());
        return 1;
    }
}
