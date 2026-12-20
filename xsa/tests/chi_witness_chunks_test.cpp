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
    // chunk window cursor and k-way union merge exactness (overlapping
    // fragments, duplicates, multi-chunk windows, tiny read blocks)
    size_t cursor_windows = 0, cursor_merges = 0;
    {
        const u64 n = 6000;
        const size_t frag_count = 6;
        std::vector<std::vector<u64>> frag_vals(frag_count);
        std::vector<std::string> frag_paths;
        for (size_t i = 0; i < frag_count; ++i) {
            rng_state = 0x1234567ULL + i * 977ULL;
            const size_t raw_n = i == 0 ? 0 : size_t(500 + i * 777);
            std::vector<u64> vals;
            vals.reserve(raw_n + 5);
            for (size_t j = 0; j < raw_n; ++j) {
                const u64 r = rng() % 10;
                u64 v;
                if (r < 2) v = 0;
                else if (r < 4) v = n - 1;
                else if (r < 6) v = rng() % 64;
                else v = rng() % n;
                vals.push_back(v);
            }
            if (i > 0 && i % 2 == 0)
                for (u64 v : {u64(0), u64(17), u64(1023), u64(4096), u64(n - 1)})
                    vals.push_back(v);
            frag_vals[i] = unique_sorted(vals);
            const std::string p = dir + "/win-" + std::to_string(i) + ".chi";
            WriterConfig cfg;
            cfg.chunk_values = std::vector<u64>{u64(1), u64(2), u64(5), u64(13),
                                                u64(37), u64(100000)}[i];
            cfg.buffer_values = 7 + i * 11;
            cfg.max_open_runs = 2 + (i % 4);
            Writer w(p, n, cfg);
            for (u64 v : vals) w.add(v);
            w.finish();
            Reader rd(p);
            rd.validate_payload();
            frag_paths.push_back(p);
            ++roundtrips;
        }
        std::vector<std::pair<u64, u64>> windows;
        for (int q = 0; q < 80; ++q) {
            u64 a = rng() % (n + 1), b = rng() % (n + 1);
            if (a > b) std::swap(a, b);
            windows.push_back({a, b});
        }
        for (u64 b : {u64(0), u64(1), u64(63), u64(64), u64(1024), u64(n - 1), u64(n)}) {
            windows.push_back({b, n});
            windows.push_back({0, b});
            windows.push_back({b, b});
        }
        windows.push_back({0, n});
        for (size_t i = 0; i < frag_count; ++i) {
            Reader rd(frag_paths[i]);
            const auto& entries = rd.entries();
            for (const auto& e : entries) {
                windows.push_back({e.first, e.first + 1});
                windows.push_back({e.first, e.last + 1});
                if (e.first > 0) windows.push_back({e.first - 1, e.last});
            }
            for (const auto& win : windows) {
                const u64 lo = win.first, hi = win.second;
                std::vector<u64> want;
                for (u64 v : frag_vals[i]) if (v >= lo && v < hi) want.push_back(v);
                const auto loc = chi_chunks::locate_chunks(rd, lo, hi);
                if (loc.first < loc.second) {
                    require(lo < hi && entries[loc.first].last >= lo &&
                            entries[loc.second - 1].first < hi, "locate window chunk bounds");
                    if (loc.first > 0)
                        require(entries[loc.first - 1].last < lo, "locate left bound");
                    if (loc.second < entries.size())
                        require(entries[loc.second].first >= hi, "locate right bound");
                } else {
                    require(want.empty(), "locate empty window with values");
                }
                for (size_t block : {size_t(1), size_t(3), size_t(7), size_t(64), size_t(4096)}) {
                    chi_chunks::CursorConfig cfg;
                    cfg.block_bytes = block;
                    chi_chunks::WindowCursor c(rd, lo, hi, loc.first, loc.second, cfg);
                    std::vector<u64> got;
                    u64 v = 0;
                    while (c.next(v)) {
                        require(got.empty() || v > got.back(), "window cursor order");
                        require(v >= lo && v < hi, "window cursor bounds");
                        got.push_back(v);
                    }
                    require(got == want, "window cursor values");
                    ++cursor_windows;
                }
            }
        }
        for (const auto& win : windows) {
            const u64 lo = win.first, hi = win.second;
            std::set<u64> expect_set;
            for (size_t i = 0; i < frag_count; ++i)
                for (u64 v : frag_vals[i]) if (v >= lo && v < hi) expect_set.insert(v);
            const std::vector<u64> expect(expect_set.begin(), expect_set.end());
            for (size_t block : {size_t(1), size_t(5), size_t(32), size_t(4096)}) {
                chi_chunks::CursorConfig cfg;
                cfg.block_bytes = block;
                std::vector<std::unique_ptr<Reader>> rd(frag_count);
                std::vector<chi_chunks::WindowCursor> cursors;
                cursors.reserve(frag_count + 1);
                for (size_t i = 0; i < frag_count; ++i) {
                    rd[i] = std::make_unique<Reader>(frag_paths[i]);
                    rd[i]->validate_payload();
                    const auto loc = chi_chunks::locate_chunks(*rd[i], lo, hi);
                    cursors.emplace_back(*rd[i], lo, hi, loc.first, loc.second, cfg);
                }
                // duplicate a fragment cursor to force overlap dedupe
                const auto dup = chi_chunks::locate_chunks(*rd[1], lo, hi);
                cursors.emplace_back(*rd[1], lo, hi, dup.first, dup.second, cfg);
                std::vector<u64> got;
                const u64 count = chi_chunks::merge_windows(cursors,
                    [&](u64 v) { got.push_back(v); });
                require(got == expect && count == expect.size(), "window merge exact union");
                ++cursor_merges;
            }
        }
        for (uint64_t budget : {uint64_t(0), uint64_t(1) << 20, uint64_t(1) << 30,
                                uint64_t(1) << 40}) {
            for (uint64_t jobs : {uint64_t(1), uint64_t(64), uint64_t(256)}) {
                for (size_t active : {size_t(1), size_t(16), size_t(256)}) {
                    const size_t b = chi_chunks::cursor_block_bytes(budget, jobs, active);
                    require(b >= 1 && b <= 8192, "cursor block credit bounds");
                    if (budget) {
                        const uint64_t per_job = budget / jobs / 2;
                        const uint64_t floor = uint64_t(active) * 2;
                        require(uint64_t(active) * 2 * uint64_t(b) <=
                                (per_job >= floor ? per_job : floor),
                                "cursor block credit budget");
                    }
                }
            }
        }
    }
    // bounded-fan-in merge tree + shared bounded reader FD cache over >64
    // synthetic fragments (the W63 >64-band shape).
    size_t fanin_merges = 0, fd_cache_peak = 0, merge_tree_depth = 0;
    size_t synthetic512_windows = 0;
    {
        const u64 n = 20000;
        const size_t frag_count = 150;
        std::vector<std::vector<u64>> frag_vals(frag_count);
        std::vector<std::string> frag_paths;
        rng_state = 0xabcdef987654ULL;
        for (size_t i = 0; i < frag_count; ++i) {
            std::vector<u64> vals;
            const size_t raw_n = 40 + (i % 23) * 17;
            for (size_t j = 0; j < raw_n; ++j) vals.push_back(rng() % n);
            if (i % 5 == 0) for (u64 v : {u64(0), u64(63), u64(4096), u64(n - 1)}) vals.push_back(v);
            frag_vals[i] = unique_sorted(vals);
            const std::string p = dir + "/tree-" + std::to_string(i) + ".chi";
            WriterConfig cfg;
            cfg.chunk_values = 1 + (i % 4);
            cfg.buffer_values = 5 + (i % 7);
            cfg.max_open_runs = 2;
            Writer w(p, n, cfg);
            for (u64 v : vals) w.add(v);
            w.finish();
            frag_paths.push_back(p);
            ++roundtrips;
        }
        std::set<u64> all_set;
        for (const auto& vals : frag_vals) all_set.insert(vals.begin(), vals.end());
        const std::vector<u64> expect(all_set.begin(), all_set.end());
        for (size_t fanin : {size_t(4), size_t(16), size_t(64)}) {
            chi_chunks::FdCache cache(64);
            std::vector<std::unique_ptr<Reader>> readers(frag_count);
            for (size_t i = 0; i < frag_count; ++i) {
                readers[i] = std::make_unique<Reader>(frag_paths[i], ReaderConfig(), &cache);
                readers[i]->validate_payload();
            }
            require(cache.open_count() <= 64, "fd cache open bound exceeded");
            std::vector<std::unique_ptr<chi_chunks::WindowCursor>> leaves;
            chi_chunks::CursorConfig ccfg;
            ccfg.block_bytes = 7;
            for (size_t i = 0; i < frag_count; ++i) {
                const auto loc = chi_chunks::locate_chunks(*readers[i], 0, n);
                auto c = std::make_unique<chi_chunks::WindowCursor>(
                    *readers[i], 0, n, loc.first, loc.second, ccfg);
                if (!c->done()) leaves.push_back(std::move(c));
            }
            chi_chunks::MergeTreeShape shape;
            auto root = chi_chunks::build_merge_tree(std::move(leaves), fanin, &shape);
            require(root != nullptr, "merge tree root");
            require(shape.max_fanin <= fanin && shape.leaves > 64 && shape.depth >= 2,
                    "merge tree shape bound");
            std::vector<u64> got;
            u64 v = 0;
            while (root->next(v)) {
                require(got.empty() || v > got.back(), "merge tree order");
                got.push_back(v);
            }
            require(got == expect, "merge tree exact union");
            require(cache.peak_open() <= 64 && cache.peak_open() > 0,
                    "fd cache bounded peak");
            fd_cache_peak = std::max(fd_cache_peak, cache.peak_open());
            merge_tree_depth = std::max(merge_tree_depth, shape.depth);
            ++fanin_merges;
        }
        // Exact synthetic 512-fragment / 64-window shape (the 100 GB leaf and
        // window counts) on one shared 64-FD cache.
        {
            const size_t nfrag = 512;
            const size_t nwin = 64;
            const u64 wn = u64(nwin) * 4096;
            std::vector<std::vector<u64>> wvals(nfrag);
            std::vector<std::string> wpaths;
            rng_state = 0x512512512ULL;
            for (size_t i = 0; i < nfrag; ++i) {
                std::vector<u64> vals;
                const size_t raw_n = 120 + (i % 17) * 11;
                for (size_t j = 0; j < raw_n; ++j) vals.push_back(rng() % wn);
                for (size_t w = 0; w < nwin; ++w)
                    vals.push_back(u64(w) * 4096 + (rng() % 4096));
                if (i % 8 == 0) for (u64 v : {u64(0), u64(wn - 1)}) vals.push_back(v);
                wvals[i] = unique_sorted(vals);
                const std::string p = dir + "/w512-" + std::to_string(i) + ".chi";
                WriterConfig cfg;
                cfg.chunk_values = 17 + (i % 5) * 7;
                cfg.buffer_values = 13 + (i % 11);
                cfg.max_open_runs = 2 + (i % 3);
                Writer w(p, wn, cfg);
                for (u64 v : vals) w.add(v);
                w.finish();
                wpaths.push_back(p);
                ++roundtrips;
            }
            chi_chunks::FdCache cache(64);
            std::vector<std::unique_ptr<Reader>> readers(nfrag);
            for (size_t i = 0; i < nfrag; ++i) {
                readers[i] = std::make_unique<Reader>(wpaths[i], ReaderConfig(), &cache);
                readers[i]->validate_payload();
            }
            for (size_t r = 0; r < nwin; ++r) {
                const u64 lo = u64((__uint128_t(wn) * r) / nwin);
                const u64 hi = u64((__uint128_t(wn) * (r + 1)) / nwin);
                std::set<u64> expect_set;
                for (size_t i = 0; i < nfrag; ++i)
                    for (u64 v : wvals[i]) if (v >= lo && v < hi) expect_set.insert(v);
                const std::vector<u64> want(expect_set.begin(), expect_set.end());
                std::vector<std::unique_ptr<chi_chunks::WindowCursor>> leaves;
                leaves.reserve(nfrag);
                chi_chunks::CursorConfig ccfg;
                ccfg.block_bytes = 64;
                for (size_t i = 0; i < nfrag; ++i) {
                    const auto loc = chi_chunks::locate_chunks(*readers[i], lo, hi);
                    if (loc.first >= loc.second) continue;
                    auto cur = std::make_unique<chi_chunks::WindowCursor>(
                        *readers[i], lo, hi, loc.first, loc.second, ccfg);
                    if (!cur->done()) leaves.push_back(std::move(cur));
                }
                chi_chunks::MergeTreeShape shape;
                auto root = chi_chunks::build_merge_tree(std::move(leaves), 64, &shape);
                require(root != nullptr, "512 merge tree root");
                require(shape.max_fanin <= 64 && shape.leaves == nfrag &&
                        shape.depth >= 2, "512 merge tree shape bound");
                std::vector<u64> got;
                u64 v = 0;
                while (root->next(v)) got.push_back(v);
                require(got == want, "512 merge tree exact union per window");
                fd_cache_peak = std::max(fd_cache_peak, cache.peak_open());
                merge_tree_depth = std::max(merge_tree_depth, shape.depth);
                ++synthetic512_windows;
            }
            require(cache.peak_open() <= 64 && cache.open_count() <= 64 &&
                    cache.opens() > 64 && cache.evictions() > 0 && cache.hits() > 0,
                    "512 fd cache bound and churn");
        }
        {
            chi_chunks::FdCache cache(2);
            const std::string msg = refusal([&] {
                char b[1];
                cache.pread(dir + "/missing-fd-cache.chi", b, 1, 0, "missing cache read");
            }, "fd cache open");
            std::printf("REFUSAL_PASS case=fd-cache-open message=%s\n", msg.c_str());
            ++refusals;
        }
        {
            const std::string msg = refusal([&] {
                (void)chi_chunks::build_merge_tree({}, 1);
            }, "merge tree fanin must be at least 2");
            std::printf("REFUSAL_PASS case=merge-tree-fanin message=%s\n", msg.c_str());
            ++refusals;
        }
    }
    // sealed chunk append/merge: duplicates, overlap, zero-witness, multiple
    // deferred batches, phase-split determinism, refusals, cursor/merge reuse
    size_t append_merges = 0, append_determinism = 0;
    {
        const u64 n = 20000;
        rng_state = 0xfeedbeef1234ULL;
        std::vector<u64> sealed_vals;
        std::vector<u8> seen(n, 0);
        for (size_t i = 0; i < 4000; ++i) {
            const u64 r = rng() % 100;
            const u64 v = r < 10 ? 0 : r < 20 ? n - 1 : r < 60 ? rng() % 128 : rng() % n;
            if (!seen[size_t(v)]) { seen[size_t(v)] = 1; sealed_vals.push_back(v); }
        }
        std::vector<u64> batch1, batch2;
        for (size_t i = 0; i < 700; ++i) {
            const u64 v = (i % 5 == 0 && !sealed_vals.empty())
                ? sealed_vals[i % sealed_vals.size()] : rng() % n;
            batch1.push_back(v);
            if (i % 3 == 0) batch1.push_back(v);  // duplicates within one batch
        }
        for (size_t i = 0; i < 500; ++i) {
            const u64 v = (i % 4 == 0 && !sealed_vals.empty())
                ? sealed_vals[(i * 7) % sealed_vals.size()] : rng() % n;
            batch2.push_back(v);
            if (i % 5 == 0) batch2.push_back(v);
        }
        std::vector<u64> all = sealed_vals;
        all.insert(all.end(), batch1.begin(), batch1.end());
        all.insert(all.end(), batch2.begin(), batch2.end());
        const std::string raw_all = dir + "/merge-all.raw";
        write_raw(raw_all, all);
        const auto expect = unique_sorted(all);
        for (u64 cv : {u64(1), u64(7), u64(37), u64(100000)}) {
            WriterConfig cfg;
            cfg.chunk_values = cv;
            cfg.buffer_values = 19;
            cfg.max_open_runs = 3;
            const std::string canonical = dir + "/merge-canonical.chi";
            {
                Writer w(canonical, n, cfg);
                for (size_t i = all.size(); i-- > 0;) w.add(all[i]);  // order independent
                w.finish();
            }
            const std::string sealed = dir + "/merge-sealed.chi";
            {
                Writer w(sealed, n, cfg);
                for (size_t i = sealed_vals.size(); i-- > 0;) w.add(sealed_vals[i]);
                w.finish();
            }
            const std::string streamed = dir + "/merge-streamed.chi";
            const auto sr = chi_chunks::merge_sealed_with_extras(sealed, streamed, n,
                [&](auto&& emit) {
                    for (u64 v : batch1) emit(v);
                    for (u64 v : batch2) emit(v);
                }, cfg);
            require(read_bytes(streamed) == read_bytes(canonical),
                    "stream merge differs from single-phase canonical bytes");
            require(sr.raw_count == all.size() &&
                    sr.extra_count == batch1.size() + batch2.size(),
                    "stream merge counts");
            Reader srd(streamed);
            srd.verify_against_raw(raw_all, all.size() * 8);
            std::vector<u64> extras = batch1;
            extras.insert(extras.end(), batch2.begin(), batch2.end());
            const std::string atomic = dir + "/merge-atomic.chi";
            {
                Writer w(atomic, n, cfg);
                for (u64 v : sealed_vals) w.add(v);
                w.finish();
            }
            const auto ar = chi_chunks::merge_sealed_chunk_atomic(atomic, n, extras, cfg);
            require(read_bytes(atomic) == read_bytes(canonical),
                    "atomic merge differs from single-phase canonical bytes");
            require(!ar.adopted_existing && ar.raw_count == all.size() &&
                    ar.extra_count == extras.size(), "atomic merge result");
            require(!fs::exists(atomic + ".merge-tmp"), "merge temp left behind");
            Reader ard(atomic);
            ard.verify_full();
            ard.verify_against_raw(raw_all, all.size() * 8);
            const auto loc = chi_chunks::locate_chunks(ard, 0, n);
            chi_chunks::CursorConfig ccfg;
            ccfg.block_bytes = 13;
            chi_chunks::WindowCursor cur(ard, 0, n, loc.first, loc.second, ccfg);
            std::vector<u64> got;
            u64 v = 0;
            while (cur.next(v)) got.push_back(v);
            require(got == expect, "merged cursor sequence");
            ++append_determinism;
            ++append_merges;
        }
        // zero-witness sealed + empty extras adopts; + non-empty becomes canonical
        {
            WriterConfig cfg;
            cfg.chunk_values = 11;
            cfg.buffer_values = 5;
            cfg.max_open_runs = 2;
            const std::string zero = dir + "/merge-zero.chi";
            {
                Writer w(zero, n, cfg);
                w.finish();
            }
            const auto adopt = chi_chunks::merge_sealed_chunk_atomic(zero, n, {}, cfg);
            require(adopt.adopted_existing && adopt.raw_count == 0 &&
                    adopt.unique_count == 0 && adopt.chunk_count == 0 &&
                    adopt.bytes == chi_chunks::HEADER_BYTES,
                    "zero-witness empty merge adoption");
            Reader zrd(zero);
            require(zrd.meta().zero_witness, "zero-witness preserved");
            const std::vector<u64> extras{7, 3, 7, 0, n - 1};
            const auto zm = chi_chunks::merge_sealed_chunk_atomic(zero, n, extras, cfg);
            require(!zm.adopted_existing && zm.raw_count == extras.size() &&
                    zm.unique_count == 4, "zero-witness merge result");
            Reader mrd(zero);
            mrd.verify_full();
            const std::string raw = dir + "/merge-zero.raw";
            write_raw(raw, extras);
            mrd.verify_against_raw(raw, extras.size() * 8);
            const std::string canon = dir + "/merge-zero-canon.chi";
            {
                Writer w(canon, n, cfg);
                for (u64 x : extras) w.add(x);
                w.finish();
            }
            require(read_bytes(zero) == read_bytes(canon),
                    "zero-witness merge canonical bytes");
            ++append_merges;
        }
        // sequential duplicate-free batch merges + merge refusals
        {
            WriterConfig cfg;
            cfg.chunk_values = 23;
            cfg.buffer_values = 17;
            cfg.max_open_runs = 2;
            const std::string p = dir + "/merge-seq.chi";
            const std::vector<u64> o{5, 100, 1000, 5000, 19999};
            const std::vector<u64> b1{1, 2, 3, 4};
            const std::vector<u64> b2{4, 100, 7, 7, 9};
            {
                Writer w(p, n, cfg);
                for (u64 x : o) w.add(x);
                w.finish();
            }
            const auto r1 = chi_chunks::merge_sealed_chunk_atomic(p, n, b1, cfg);
            require(r1.raw_count == o.size() + b1.size() && !r1.adopted_existing,
                    "sequential batch 1");
            require(!fs::exists(p + ".merge-tmp"), "sequential temp");
            const auto r2 = chi_chunks::merge_sealed_chunk_atomic(p, n, b2, cfg);
            require(r2.raw_count == o.size() + b1.size() + b2.size(), "sequential batch 2");
            std::vector<u64> all = o;
            all.insert(all.end(), b1.begin(), b1.end());
            all.insert(all.end(), b2.begin(), b2.end());
            const std::string canon = dir + "/merge-seq-canon.chi";
            {
                Writer w(canon, n, cfg);
                for (u64 x : all) w.add(x);
                w.finish();
            }
            require(read_bytes(p) == read_bytes(canon), "sequential merge canonical bytes");
            Reader rd(p);
            rd.verify_full();
            const std::string raw = dir + "/merge-seq.raw";
            write_raw(raw, all);
            rd.verify_against_raw(raw, all.size() * 8);
            ++append_merges;
            // refusal: a duplicate-bearing sealed fragment cannot merge another batch
            const std::string dup = dir + "/merge-dup.chi";
            {
                Writer w(dup, n, cfg);
                w.add(5); w.add(5); w.add(9);
                w.finish();
            }
            const auto dup_bytes = read_bytes(dup);
            const std::string dmsg = refusal([&] {
                chi_chunks::merge_sealed_chunk_atomic(dup, n, {7}, cfg);
            }, "duplicate multiplicities");
            std::printf("REFUSAL_PASS case=merge-duplicate-sealed message=%s\n", dmsg.c_str());
            ++refusals;
            require(read_bytes(dup) == dup_bytes, "duplicate sealed changed on refusal");
            require(!fs::exists(dup + ".merge-tmp"), "duplicate refusal left temp");
            const auto da = chi_chunks::merge_sealed_chunk_atomic(dup, n, {}, cfg);
            require(da.adopted_existing && da.raw_count == 3 && da.unique_count == 2,
                    "duplicate sealed adoption");
            require(read_bytes(dup) == dup_bytes, "duplicate sealed adoption changed bytes");
            // refusal: corrupted sealed payload, original bytes intact, no temp
            const std::string good = dir + "/merge-corrupt.chi";
            {
                Writer w(good, n, cfg);
                for (u64 x : o) w.add(x);
                for (u64 x : b1) w.add(x);
                w.finish();
            }
            auto bad = read_bytes(good);
            bad[chi_chunks::HEADER_BYTES] ^= 1;
            write_bytes(good, bad);
            const std::string cmsg = refusal([&] {
                chi_chunks::merge_sealed_chunk_atomic(good, n, {7}, cfg);
            }, "checksum mismatch");
            std::printf("REFUSAL_PASS case=merge-corrupt-sealed message=%s\n", cmsg.c_str());
            ++refusals;
            require(read_bytes(good) == bad, "corrupt sealed rewritten on refusal");
            require(!fs::exists(good + ".merge-tmp"), "corrupt refusal left temp");
            // refusal: extra value out of corpus extent, no temp
            const std::string range = dir + "/merge-range.chi";
            {
                Writer w(range, n, cfg);
                w.add(5); w.finish();
            }
            const auto rbytes = read_bytes(range);
            const std::string omsg = refusal([&] {
                chi_chunks::merge_sealed_chunk_atomic(range, n, {n}, cfg);
            }, "out of corpus extent");
            std::printf("REFUSAL_PASS case=merge-extra-range message=%s\n", omsg.c_str());
            ++refusals;
            require(read_bytes(range) == rbytes, "range refusal changed sealed");
            require(!fs::exists(range + ".merge-tmp"), "range refusal left temp");
            // refusal: core output path must differ from sealed input
            const std::string smsg = refusal([&] {
                chi_chunks::merge_sealed_with_values(range, range, n, {1}, cfg);
            }, "must differ from sealed input");
            std::printf("REFUSAL_PASS case=merge-same-path message=%s\n", smsg.c_str());
            ++refusals;
            require(read_bytes(range) == rbytes, "same-path refusal changed sealed");
        }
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
        {
            Reader rd(good);
            const auto loc = chi_chunks::locate_chunks(rd, 0, n);
            chi_chunks::CursorConfig cfg;
            cfg.block_bytes = 0;
            const std::string msg = refusal([&] {
                chi_chunks::WindowCursor c(rd, 0, n, loc.first, loc.second, cfg);
                (void)c.done();
            }, "cursor block bytes out of range");
            std::printf("REFUSAL_PASS case=cursor-block-credit-zero message=%s\n", msg.c_str());
            ++refusals;
            cfg.block_bytes = (1u << 20) + 1;
            const std::string msg2 = refusal([&] {
                chi_chunks::WindowCursor c(rd, 0, n, loc.first, loc.second, cfg);
                (void)c.done();
            }, "cursor block bytes out of range");
            std::printf("REFUSAL_PASS case=cursor-block-credit-high message=%s\n", msg2.c_str());
            ++refusals;
        }
        {
            auto b = bytes;
            b[chi_chunks::HEADER_BYTES] ^= 1;
            const std::string p = dir + "/corrupt-validate-chunk.chi";
            write_bytes(p, b);
            const std::string msg = refusal([&] {
                Reader rd(p);
                rd.validate_payload();
            }, "checksum mismatch");
            std::printf("REFUSAL_PASS case=validate-chunk message=%s\n", msg.c_str());
            ++refusals;
        }
        {
            ReaderConfig cfg;
            cfg.max_chunk_values = 1;
            const std::string msg = refusal([&] {
                Reader rd(good, cfg);
            }, "chunk value count exceeds reader bound");
            std::printf("REFUSAL_PASS case=reader-credit-values message=%s\n", msg.c_str());
            ++refusals;
            cfg = ReaderConfig();
            cfg.max_chunk_bytes = 1;
            const std::string msg2 = refusal([&] {
                Reader rd(good, cfg);
            }, "index exceeds reader bound");
            std::printf("REFUSAL_PASS case=reader-credit-index message=%s\n", msg2.c_str());
            ++refusals;
            const std::string large = dir + "/credit-large-chunks.chi";
            WriterConfig lcfg;
            lcfg.chunk_values = 1000;
            lcfg.buffer_values = 64;
            lcfg.max_open_runs = 2;
            Writer lw(large, n, lcfg);
            for (u64 i = 0; i < 1500; ++i) lw.add((i * 5) % n);
            lw.finish();
            ReaderConfig bcfg;
            bcfg.max_chunk_bytes = 8;
            const std::string msg3 = refusal([&] {
                Reader rd(large, bcfg);
            }, "chunk data bytes exceed reader bound");
            std::printf("REFUSAL_PASS case=reader-credit-bytes message=%s\n", msg3.c_str());
            ++refusals;
        }
    }
    std::printf("CHI_CHUNKS_SELFTEST_PASS roundtrips=%zu determinism=%zu queries=%zu "
                "refusals=%zu pool_fd_bound=3 zero_witness=1 union=1 "
                "cursor_windows=%zu cursor_merges=%zu append_merges=%zu "
                "append_determinism=%zu fanin_merges=%zu fd_cache_peak=%zu "
                "merge_tree_depth=%zu synthetic512_windows=%zu\n",
                roundtrips, determinism, query_checks, refusals, cursor_windows,
                cursor_merges, append_merges, append_determinism, fanin_merges,
                fd_cache_peak, merge_tree_depth, synthetic512_windows);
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
