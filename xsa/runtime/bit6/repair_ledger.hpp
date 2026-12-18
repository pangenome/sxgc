// Private W19/W36 repair-ledger prototype: one append-only m13 repair history
// with prefix endpoints (offset/count/digest), shared by the range-native
// helper and its chi-only writer child.  The default GroupCarry v2 wire format
// is unchanged; a gated compact carry stores only a bounded local repair slice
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

// The existing GroupCarry::load cap for a cumulative repair list.  ROWGRP01 v2
// and ROWLEDG1 v1 both apply it to their cumulative repair count; compact
// carries always keep it as the local slice guard.
static constexpr uint64_t REPAIR_CARRY_CAP = 1ull << 20;
// ROWLEDG1 carry versions: v1 kept the legacy cumulative cap; v2 is the
// explicit compact chi-only policy.  A compact carry stores only a bounded
// local repair slice plus a u64 cumulative cursor and FNV-1a digest, so its
// body size and load work depend on `local`, not on the cumulative count.
// ROWLEDG1 v2 therefore allows the cumulative cursor to pass the legacy
// 1,048,576 cap up to the declared maximum below (449x the W19 65k-range Pile
// projection of 9,564,613 repairs) while keeping the local slice bounded.
static constexpr uint64_t REPAIR_LEDGER_LEGACY_VERSION = 1;
static constexpr uint64_t REPAIR_LEDGER_COMPACT_VERSION = 2;
static constexpr uint64_t REPAIR_LEDGER_COMPACT_PREFIX_CAP = 1ull << 32;
static constexpr uint64_t REPAIR_LEDGER_FNV_OFFSET = 1469598103934665603ULL;
static constexpr uint64_t REPAIR_LEDGER_FNV_PRIME = 1099511628211ULL;
// Little-endian bytes "ROWLEDG1": the private compact carry vector.
static constexpr uint64_t REPAIR_LEDGER_MAGIC = 0x314744454c574f52ULL;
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

// Cumulative-repair policy for one ledger/carry version.  LegacyCap is the
// default ROWGRP01 v2 / ROWLEDG1 v1 policy and is also the only policy Memory
// mode can use because it materializes cumulative ROWGRP01 v2 carries.
// CompactChiOnly is ROWLEDG1 v2: cumulative count may reach the declared
// maximum, local slices remain bounded by REPAIR_CARRY_CAP.
enum class RepairLedgerPolicy { LegacyCap, CompactChiOnly };

inline const char* repair_ledger_policy_name(RepairLedgerPolicy p) {
    switch (p) {
        case RepairLedgerPolicy::LegacyCap: return "ROWLEDG1 v1 legacy-cap";
        case RepairLedgerPolicy::CompactChiOnly: return "ROWLEDG1 v2 compact-chi-only";
    }
    return "ROWLEDG1 v1 legacy-cap";
}

inline const char* repair_ledger_policy_tag(RepairLedgerPolicy p) {
    return p == RepairLedgerPolicy::CompactChiOnly ? "compact-chi-only" : "legacy-cap";
}

inline uint64_t repair_ledger_policy_prefix_cap(RepairLedgerPolicy p) {
    return p == RepairLedgerPolicy::CompactChiOnly ? REPAIR_LEDGER_COMPACT_PREFIX_CAP
                                                   : REPAIR_CARRY_CAP;
}

inline uint64_t repair_ledger_policy_local_cap(RepairLedgerPolicy) {
    return REPAIR_CARRY_CAP;
}

inline uint64_t repair_ledger_policy_carry_version(RepairLedgerPolicy p) {
    return p == RepairLedgerPolicy::CompactChiOnly ? REPAIR_LEDGER_COMPACT_VERSION
                                                   : REPAIR_LEDGER_LEGACY_VERSION;
}

inline RepairLedgerPolicy repair_ledger_policy_for_mode(RepairLedgerMode m) {
    return m == RepairLedgerMode::Compact ? RepairLedgerPolicy::CompactChiOnly
                                          : RepairLedgerPolicy::LegacyCap;
}

inline RepairLedgerPolicy repair_ledger_policy_for_carry_version(uint64_t version) {
    if (version == REPAIR_LEDGER_LEGACY_VERSION) return RepairLedgerPolicy::LegacyCap;
    if (version == REPAIR_LEDGER_COMPACT_VERSION) return RepairLedgerPolicy::CompactChiOnly;
    throw std::runtime_error("row-range repair-ledger carry is version " + std::to_string(version) +
                             ", this writer reads versions " +
                             std::to_string(REPAIR_LEDGER_LEGACY_VERSION) + " and " +
                             std::to_string(REPAIR_LEDGER_COMPACT_VERSION));
}

// The local slice is always bounded, independent of the cumulative cursor.
inline void repair_ledger_check_local_slice(uint64_t local, RepairLedgerPolicy policy) {
    const uint64_t cap = repair_ledger_policy_local_cap(policy);
    if (local > cap)
        throw std::runtime_error("repair ledger local repair slice " + std::to_string(local) +
                                 " exceeds required cap " + std::to_string(cap));
}

// Compute the new cumulative count for an append, refusing u64 overflow and
// the policy maximum by name before any ledger mutation.
inline uint64_t repair_ledger_checked_prefix_count(uint64_t offset, uint64_t local,
                                                   RepairLedgerPolicy policy) {
    const uint64_t cap = repair_ledger_policy_prefix_cap(policy);
    if (local > ~uint64_t(0) - offset)
        throw std::runtime_error("repair ledger prefix count overflows u64 cursor (offset " +
                                 std::to_string(offset) + ", local " + std::to_string(local) +
                                 ", cap " + std::to_string(cap) + ")");
    const uint64_t count = offset + local;
    if (count > cap) {
        if (policy == RepairLedgerPolicy::LegacyCap)
            throw std::runtime_error("repair ledger prefix count " + std::to_string(count) +
                                     " exceeds required cap " + std::to_string(cap));
        throw std::runtime_error("repair ledger prefix count " + std::to_string(count) +
                                 " exceeds " + repair_ledger_policy_name(policy) +
                                 " policy maximum " + std::to_string(cap));
    }
    return count;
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
    RepairLedgerPolicy policy = RepairLedgerPolicy::LegacyCap;
    std::vector<std::array<uint64_t, 4>> entries;
    std::vector<RepairPrefix> prefixes;
    uint64_t digest = REPAIR_LEDGER_FNV_OFFSET;
    uint64_t max_local = 0;

    RepairLedger() = default;
    explicit RepairLedger(RepairLedgerPolicy p) : policy(p) {}

    static uint64_t extend_digest(uint64_t h, const std::vector<std::array<uint64_t, 4>>& fixes) {
        for (const auto& f : fixes) h = repair_ledger_fnv1a(h, f.data(), sizeof(f));
        return h;
    }

    RepairPrefix append(const std::vector<std::array<uint64_t, 4>>& fixes) {
        const uint64_t offset = entries.size();
        repair_ledger_check_local_slice(fixes.size(), policy);
        const uint64_t count = repair_ledger_checked_prefix_count(offset, fixes.size(), policy);
        if (count > entries.capacity()) {
            size_t want = entries.capacity() ? entries.capacity() : 64;
            while (want < count) {
                const size_t next = want > ~size_t(0) / 2 ? ~size_t(0) : want * 2;
                if (next <= want) { want = size_t(count); break; }
                want = next;
            }
            entries.reserve(want);
        }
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
