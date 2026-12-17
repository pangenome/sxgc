// Standalone unit checks for the private W19 repair ledger and compact carry
// prefix accounting.  Build:
//   g++ -O2 -std=c++20 -DXSA_BUILD_REPAIR_LEDGER \
//       -Ixsa/runtime/bit6 xsa/tests/repair_ledger_test.cpp -o /tmp/repair_ledger_test
#include "../runtime/bit6/repair_ledger.hpp"
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

using rowfinish::RepairLedger;
using rowfinish::RepairPrefix;
using U = uint64_t;
using Fix = std::array<U, 4>;

static void require(bool ok, const std::string& what) {
    if (!ok) throw std::runtime_error("repair-ledger test: " + what);
}

static std::vector<Fix> local_fixes(U seed, size_t n) {
    std::vector<Fix> out;
    out.reserve(n);
    for (size_t i = 0; i < n; ++i)
        out.push_back({seed, seed + i, i % 256, seed ^ i});
    return out;
}

int main() {
    // Prefix offsets/counts/digests: each append is a contiguous slice of the
    // one ledger, and the chain digest equals FNV-1a over the flat prefix.
    RepairLedger a;
    std::vector<Fix> flat;
    std::vector<RepairPrefix> ends;
    for (U g = 0; g < 7; ++g) {
        auto fixes = local_fixes(1000 + g, (g % 3) + 1);
        const U before = a.entries.size();
        const RepairPrefix p = a.append(fixes);
        require(p.offset == before, "prefix offset");
        require(p.count == before + fixes.size(), "prefix count");
        require(p.count - p.offset == fixes.size(), "local slice length");
        U h = rowfinish::REPAIR_LEDGER_FNV_OFFSET;
        flat.insert(flat.end(), fixes.begin(), fixes.end());
        for (const auto& f : flat) h = rowfinish::repair_ledger_fnv1a(h, f.data(), sizeof(f));
        require(p.digest == h, "prefix digest chain");
        require(a.entries == flat, "ledger entries equal flat prefix");
        ends.push_back(p);
    }
    require(a.prefixes.size() == ends.size(), "recorded prefix endpoint count");
    for (size_t i = 0; i < ends.size(); ++i)
        require(a.prefixes[i].offset == ends[i].offset &&
                a.prefixes[i].count == ends[i].count &&
                a.prefixes[i].digest == ends[i].digest, "recorded prefix endpoint");
    require(a.max_local == 3, "max local repairs");
    require(a.entries.size() == 13, "total repairs");

    // The digest is independent of how the flat history is split into ranges.
    RepairLedger split;
    RepairPrefix last{};
    for (auto& f : flat) { std::vector<Fix> one{f}; last = split.append(one); }
    require(last.digest == ends.back().digest, "digest independent of range split");
    require(split.ledger_bytes() > a.ledger_bytes(), "one-prefix-per-repair ledger larger");

    // Synthetic >1M repair-heavy history: 8192 ranges * 128 repairs = 1,048,576.
    RepairLedger heavy;
    const U ranges = 8192;
    const U local = 128;
    const auto sample = local_fixes(7, local);
    for (U g = 0; g < ranges; ++g) {
        const RepairPrefix p = heavy.append(sample);
        require(p.offset == g * local && p.count == (g + 1) * local, "heavy prefix cursor");
    }
    require(heavy.entries.size() == rowfinish::REPAIR_CARRY_CAP, "heavy total at cap");
    const U ledger_bytes = heavy.ledger_bytes();
    const U naive_bytes = heavy.naive_prefix_fix_bytes();
    require(naive_bytes > ledger_bytes * 100ull, "quadratic prefix copies dominate ledger");
    require(ledger_bytes < 40ull * 1024ull * 1024ull, "heavy ledger bounded");
    bool refused = false;
    try {
        heavy.append(local_fixes(9, 1));
    } catch (const std::exception& e) {
        const std::string m = e.what();
        refused = m.find("1048577") != std::string::npos &&
                  m.find("required cap 1048576") != std::string::npos;
        if (!refused) throw std::runtime_error(std::string("over-cap message: ") + m);
    }
    require(refused, "over-cap append refuses naming count and cap");

    // An individual oversized local slice refuses before mutating the ledger.
    RepairLedger over;
    bool oversized = false;
    std::vector<Fix> too_many(rowfinish::REPAIR_CARRY_CAP + 1, Fix{1, 2, 3, 4});
    try {
        over.append(too_many);
    } catch (const std::exception& e) {
        oversized = std::string(e.what()).find("required cap 1048576") != std::string::npos;
    }
    require(oversized && over.entries.empty() && over.prefixes.empty(),
            "oversized local slice refuses without mutation");

    std::printf("REPAIR_LEDGER_TEST_PASS ranges=%llu repairs=%llu local=%llu "
                "ledger_bytes=%llu local_slice_bytes=%llu naive_prefix_bytes=%llu "
                "digest=%016llx over_cap_refusal=1 bounded_ratio=%.1f\n",
                (unsigned long long)ranges,
                (unsigned long long)heavy.entries.size(),
                (unsigned long long)local,
                (unsigned long long)ledger_bytes,
                (unsigned long long)heavy.local_slice_fix_bytes(),
                (unsigned long long)naive_bytes,
                (unsigned long long)heavy.digest,
                double(naive_bytes) / double(ledger_bytes));
    return 0;
}
