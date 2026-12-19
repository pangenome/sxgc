// Standalone unit checks for the repair ledger, compact carry cap policy and
// prefix accounting.  Build:
//   g++ -O2 -std=c++20 -Ixsa/runtime/bit6 xsa/tests/repair_ledger_test.cpp \
//       -o /tmp/repair_ledger_test
#include "../runtime/bit6/repair_ledger.hpp"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

using rowfinish::RepairLedger;
using rowfinish::RepairLedgerPolicy;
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
    // W72: compact repair-ledger mode is the unconditional default; stale
    // PFP_REPAIR_LEDGER opt-in/opt-out values are refused by name.
    unsetenv("PFP_REPAIR_LEDGER");
    require(rowfinish::repair_ledger_mode() == rowfinish::RepairLedgerMode::Compact,
            "default repair ledger mode is compact");
    setenv("PFP_REPAIR_LEDGER", "compact", 1);
    require(rowfinish::repair_ledger_mode() == rowfinish::RepairLedgerMode::Compact,
            "explicit compact mode remains accepted");
    for (const char* stale : {"0", "off", "1", "memory", "bogus"}) {
        setenv("PFP_REPAIR_LEDGER", stale, 1);
        bool refused = false;
        try {
            (void)rowfinish::repair_ledger_mode();
        } catch (const std::exception& e) {
            const std::string m = e.what();
            refused = m.find("PFP_REPAIR_LEDGER=") != std::string::npos &&
                      m.find(stale) != std::string::npos &&
                      m.find("retired") != std::string::npos;
        }
        require(refused, std::string("stale PFP_REPAIR_LEDGER refuses by name: ") + stale);
    }
    unsetenv("PFP_REPAIR_LEDGER");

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

    // Legacy policy (default ROWGRP01 v2 / ROWLEDG1 v1 / Memory): cumulative
    // cap 1,048,576 is unchanged.  Synthetic 8192 ranges * 128 = 1,048,576.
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
    require(refused, "legacy over-cap append refuses naming count and cap");

    // An individual oversized local slice refuses before mutating the ledger,
    // under both legacy and compact policies (local guard is unchanged).
    std::vector<Fix> too_many(rowfinish::REPAIR_CARRY_CAP + 1, Fix{1, 2, 3, 4});
    RepairLedger over;
    bool oversized = false;
    try {
        over.append(too_many);
    } catch (const std::exception& e) {
        oversized = std::string(e.what()).find("required cap 1048576") != std::string::npos;
    }
    require(oversized && over.entries.empty() && over.prefixes.empty(),
            "legacy oversized local slice refuses without mutation");

    // Explicit compact chi-only policy (ROWLEDG1 v2): local slices stay bounded
    // at 1,048,576, cumulative cursor may pass the legacy cap.
    require(rowfinish::repair_ledger_policy_for_carry_version(1) == RepairLedgerPolicy::LegacyCap,
            "v1 policy is legacy cap");
    require(rowfinish::repair_ledger_policy_for_carry_version(2) == RepairLedgerPolicy::CompactChiOnly,
            "v2 policy is compact chi-only");
    bool bad_version = false;
    try {
        (void)rowfinish::repair_ledger_policy_for_carry_version(3);
    } catch (const std::exception& e) {
        const std::string m = e.what();
        bad_version = m.find("version 3") != std::string::npos &&
                      m.find("reads versions 1 and 2") != std::string::npos;
    }
    require(bad_version, "unknown carry version refuses naming supported versions");
    require(rowfinish::repair_ledger_policy_prefix_cap(RepairLedgerPolicy::LegacyCap) ==
            rowfinish::REPAIR_CARRY_CAP, "legacy prefix cap");
    require(rowfinish::repair_ledger_policy_prefix_cap(RepairLedgerPolicy::CompactChiOnly) ==
            rowfinish::REPAIR_LEDGER_COMPACT_PREFIX_CAP, "compact prefix cap");
    require(rowfinish::repair_ledger_policy_local_cap(RepairLedgerPolicy::CompactChiOnly) ==
            rowfinish::REPAIR_CARRY_CAP, "compact local cap retained");

    RepairLedger compact_over;
    bool compact_oversized = false;
    try {
        compact_over.append(too_many);
    } catch (const std::exception& e) {
        compact_oversized = std::string(e.what()).find("required cap 1048576") != std::string::npos;
    }
    require(compact_oversized && compact_over.entries.empty() && compact_over.prefixes.empty(),
            "compact oversized local slice refuses without mutation");

    // Crossing the legacy cap by one: 1,048,576 + 1 accepted under compact.
    RepairLedger compact(RepairLedgerPolicy::CompactChiOnly);
    for (U g = 0; g < ranges; ++g) {
        const RepairPrefix p = compact.append(sample);
        require(p.count == (g + 1) * local, "compact heavy cursor");
    }
    const RepairPrefix previous = compact.prefixes.back();
    const auto one = local_fixes(99, 1);
    const RepairPrefix past = compact.append(one);
    require(past.offset == rowfinish::REPAIR_CARRY_CAP &&
            past.count == rowfinish::REPAIR_CARRY_CAP + 1, "compact count passes legacy cap");
    require(past.digest == RepairLedger::extend_digest(previous.digest, one),
            "compact digest extends past legacy cap");
    require(past.count <= rowfinish::REPAIR_LEDGER_COMPACT_PREFIX_CAP,
            "compact count inside policy maximum");

    // Pile-scale synthetic history: exactly 9,564,613 repairs across 65,000
    // ranges (55,387 ranges * 147 + 9,613 ranges * 148), the W19 K=65k
    // projection.  One legacy append at this count refuses, compact accepts.
    const auto slice147 = local_fixes(11, 147);
    const auto slice148 = local_fixes(13, 148);
    const U mix_ranges = 55387;
    const U big_ranges = 9613;
    const U pile_expected = mix_ranges * 147 + big_ranges * 148;
    require(pile_expected == 9564613, "pile expected count");
    RepairLedger pile(RepairLedgerPolicy::CompactChiOnly);
    for (U g = 0; g < mix_ranges; ++g) pile.append(slice147);
    for (U g = 0; g < big_ranges; ++g) pile.append(slice148);
    require(pile.prefixes.size() == mix_ranges + big_ranges, "pile prefix endpoint count");
    require(pile.entries.size() == pile_expected, "pile total repairs");
    const RepairPrefix pile_last = pile.prefixes.back();
    const RepairPrefix pile_prev = pile.prefixes[pile.prefixes.size() - 2];
    require(pile_last.offset == pile_prev.count && pile_last.count == pile_expected,
            "pile final cursor");
    require(pile_last.digest == RepairLedger::extend_digest(pile_prev.digest, slice148),
            "pile final digest chain");
    require(pile.max_local == 148, "pile max local");
    require(pile_last.count > rowfinish::REPAIR_CARRY_CAP, "pile count beyond legacy cap");
    require(pile_last.count <= rowfinish::REPAIR_LEDGER_COMPACT_PREFIX_CAP, "pile count in policy");
    const U pile_ledger_bytes = pile.ledger_bytes();
    const U pile_naive_bytes = pile.naive_prefix_fix_bytes();
    require(pile_naive_bytes > pile_ledger_bytes * 1000ull, "pile prefix copies dominated by ledger");
    require(pile_ledger_bytes < 400ull * 1024ull * 1024ull, "pile ledger bounded (~0.31 GB)");

    // Explicit maximum and u64-overflow refusals before any mutation.
    bool compact_max = false;
    try {
        (void)rowfinish::repair_ledger_checked_prefix_count(
            rowfinish::REPAIR_LEDGER_COMPACT_PREFIX_CAP, 1, RepairLedgerPolicy::CompactChiOnly);
    } catch (const std::exception& e) {
        const std::string m = e.what();
        compact_max = m.find("4294967297") != std::string::npos &&
                      m.find("ROWLEDG1 v2 compact-chi-only policy maximum 4294967296") != std::string::npos;
    }
    require(compact_max, "compact policy maximum refuses naming policy and cap");
    bool overflow = false;
    try {
        (void)rowfinish::repair_ledger_checked_prefix_count(
            ~U(0), 2, RepairLedgerPolicy::CompactChiOnly);
    } catch (const std::exception& e) {
        overflow = std::string(e.what()).find("overflows u64 cursor") != std::string::npos;
    }
    require(overflow, "u64 cumulative cursor overflow refuses by name");
    bool legacy_max = false;
    try {
        (void)rowfinish::repair_ledger_checked_prefix_count(
            rowfinish::REPAIR_CARRY_CAP, 1, RepairLedgerPolicy::LegacyCap);
    } catch (const std::exception& e) {
        legacy_max = std::string(e.what()).find("required cap 1048576") != std::string::npos;
    }
    require(legacy_max, "legacy prefix cap unchanged");

    std::printf("REPAIR_LEDGER_TEST_PASS ranges=%llu repairs=%llu local=%llu "
                "ledger_bytes=%llu local_slice_bytes=%llu naive_prefix_bytes=%llu "
                "digest=%016llx over_cap_refusal=1 bounded_ratio=%.1f "
                "compact_crossed=%llu compact_pile_repairs=%llu compact_pile_ranges=%llu "
                "compact_pile_ledger_bytes=%llu compact_pile_naive_bytes=%llu "
                "compact_pile_bounded_ratio=%.1f compact_policy_max=%llu "
                "compact_max_refusal=1 overflow_refusal=1 compact_local_refusal=1 legacy_cap_unchanged=1\n",
                (unsigned long long)ranges,
                (unsigned long long)heavy.entries.size(),
                (unsigned long long)local,
                (unsigned long long)ledger_bytes,
                (unsigned long long)heavy.local_slice_fix_bytes(),
                (unsigned long long)naive_bytes,
                (unsigned long long)heavy.digest,
                double(naive_bytes) / double(ledger_bytes),
                (unsigned long long)past.count,
                (unsigned long long)pile_expected,
                (unsigned long long)pile.prefixes.size(),
                (unsigned long long)pile_ledger_bytes,
                (unsigned long long)pile_naive_bytes,
                double(pile_naive_bytes) / double(pile_ledger_bytes),
                (unsigned long long)rowfinish::REPAIR_LEDGER_COMPACT_PREFIX_CAP);
    return 0;
}
