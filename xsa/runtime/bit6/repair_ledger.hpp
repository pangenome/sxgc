// Private W19 repair-ledger prototype: one append-only m13 repair history with
// prefix endpoints (offset/count/digest), shared by the range-native helper and
// its chi-only writer child.  The default GroupCarry v2 wire format is
// unchanged; a gated compact carry stores only a bounded local repair slice
// plus the cumulative prefix cursor instead of copying the whole prefix.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <stdexcept>
#include <string>
#include <vector>

namespace rowfinish {

// The existing GroupCarry::load cap for a cumulative repair list.  The compact
// form applies the same semantic cap to the cumulative prefix count and names
// the offending count and cap instead of truncating.
static constexpr uint64_t REPAIR_CARRY_CAP = 1ull << 20;
static constexpr uint64_t REPAIR_LEDGER_FNV_OFFSET = 1469598103934665603ULL;
static constexpr uint64_t REPAIR_LEDGER_FNV_PRIME = 1099511628211ULL;
// Little-endian bytes "ROWLEDG1": the private compact carry vector.
static constexpr uint64_t REPAIR_LEDGER_MAGIC = 0x314744454c574f52ULL;
static constexpr uint64_t REPAIR_LEDGER_VERSION = 1;
// magic, version, the 19 GroupCarry header words minus its local-fix count,
// then local fix count, boundary_fresh, prefix offset/count/digest.
static constexpr size_t REPAIR_LEDGER_HEADER_WORDS = 24;

enum class RepairLedgerMode { Off, Memory, Compact };

inline const char* repair_ledger_mode_name(RepairLedgerMode m) {
    switch (m) {
        case RepairLedgerMode::Off: return "off";
        case RepairLedgerMode::Memory: return "memory";
        case RepairLedgerMode::Compact: return "compact";
    }
    return "off";
}

inline RepairLedgerMode repair_ledger_mode() {
    const char* e = std::getenv("PFP_REPAIR_LEDGER");
    if (!e || !*e || std::string(e) == "0" || std::string(e) == "off")
        return RepairLedgerMode::Off;
    if (std::string(e) == "1" || std::string(e) == "memory") {
#ifndef XSA_BUILD_REPAIR_LEDGER
        throw std::runtime_error("PFP_REPAIR_LEDGER=1 requires a binary built with XSA_BUILD_REPAIR_LEDGER=1");
#else
        return RepairLedgerMode::Memory;
#endif
    }
    if (std::string(e) == "compact") {
#ifndef XSA_BUILD_REPAIR_LEDGER
        throw std::runtime_error("PFP_REPAIR_LEDGER=compact requires a binary built with XSA_BUILD_REPAIR_LEDGER=1");
#else
        return RepairLedgerMode::Compact;
#endif
    }
    throw std::runtime_error("PFP_REPAIR_LEDGER has unknown mode " + std::string(e) +
                             " (expected 0, 1, memory or compact)");
}

struct RepairPrefix {
    uint64_t offset = 0;   // global index of the first local repair
    uint64_t count = 0;    // cumulative repairs through this prefix
    uint64_t digest = REPAIR_LEDGER_FNV_OFFSET; // FNV-1a chain of that prefix
};

inline uint64_t repair_ledger_fnv1a(uint64_t h, const void* data, size_t n) {
    const uint8_t* p = static_cast<const uint8_t*>(data);
    for (size_t i = 0; i < n; ++i) {
        h ^= p[i];
        h *= REPAIR_LEDGER_FNV_PRIME;
    }
    return h;
}

struct RepairLedger {
    std::vector<std::array<uint64_t, 4>> entries;
    std::vector<RepairPrefix> prefixes;
    uint64_t digest = REPAIR_LEDGER_FNV_OFFSET;
    uint64_t max_local = 0;

    static uint64_t extend_digest(uint64_t h, const std::vector<std::array<uint64_t, 4>>& fixes) {
        for (const auto& f : fixes) h = repair_ledger_fnv1a(h, f.data(), sizeof(f));
        return h;
    }

    RepairPrefix append(const std::vector<std::array<uint64_t, 4>>& fixes) {
        const uint64_t offset = entries.size();
        const uint64_t count = offset + fixes.size();
        if (count > REPAIR_CARRY_CAP)
            throw std::runtime_error("repair ledger prefix count " + std::to_string(count) +
                " exceeds required cap " + std::to_string(REPAIR_CARRY_CAP));
        entries.reserve(size_t(count));
        digest = extend_digest(digest, fixes);
        for (const auto& f : fixes) entries.push_back(f);
        if (fixes.size() > max_local) max_local = fixes.size();
        prefixes.push_back({offset, count, digest});
        return prefixes.back();
    }

    uint64_t ledger_bytes() const {
        return entries.size() * 32ull + prefixes.size() * 24ull;
    }
    uint64_t local_slice_fix_bytes() const { return entries.size() * 32ull; }
    uint64_t naive_prefix_fix_bytes() const {
        uint64_t sum = 0;
        for (const auto& p : prefixes) sum += p.count * 32ull;
        return sum;
    }
};

} // namespace rowfinish
