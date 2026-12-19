// Unconditional default production path since W56 (compiled under -DONE_EXPANSION_PROTOTYPE in every ordinary build).
//
// Bounded result capsule between the chi-only writer child and the range
// helper (W7 Phase B; unconditional production path since W56).  The child streams ordinary first-touch witnesses
// directly to its sparse chi fragment and returns this capsule; the helper
// resolves the deferred witnesses against the exact incoming sweep carry and
// appends them to the same fragment without reopening with O_TRUNC (the raw
// path; under the compressed chunk gate the sealed phase-1 file is atomically
// replaced through chi_chunks::merge_sealed_chunk_atomic).
#pragma once
#include "chi_transducer.hpp"

#include <cerrno>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <unistd.h>
#include <vector>

namespace one_expansion {

static constexpr char CAPSULE_MAGIC[8] = {'X', 'S', 'O', 'E', 'C', 'A', 'P', '1'};
static constexpr uint64_t CAPSULE_VERSION = 1;

struct CapsuleHeader {
    char magic[8];
    uint64_t version;
    uint64_t range_id, range_from, range_to, corpus_n;
    uint64_t events, ordinary, ref_chi;
    uint64_t summary_bytes, state_bytes;
    uint64_t checksum;
};
static_assert(sizeof(CapsuleHeader) == 96, "capsule header must stay fixed");

static_assert(std::is_trivially_copyable_v<chi_transducer::Summary>,
              "transducer summary must serialize as plain bytes");
static_assert(std::is_trivially_copyable_v<chi_transducer::State>,
              "transducer state must serialize as plain bytes");

struct Capsule {
    CapsuleHeader header{};
    chi_transducer::Summary summary{};
    chi_transducer::State ref_state{};
    uint64_t ordinary_count() const { return header.ordinary; }
    uint64_t ref_chi() const { return header.ref_chi; }
};

inline uint64_t fnv1a(const void* data, size_t n, uint64_t h = 1469598103934665603ULL) {
    const uint8_t* p = static_cast<const uint8_t*>(data);
    for (size_t i = 0; i < n; ++i) {
        h ^= p[i];
        h *= 1099511628211ULL;
    }
    return h;
}

inline bool env_enabled(const char* name) {
    const char* e = std::getenv(name);
    return e && *e == '1';
}

inline std::vector<uint8_t> serialize_capsule(uint64_t range_id, uint64_t range_from,
                                              uint64_t range_to, uint64_t corpus_n,
                                              uint64_t events, uint64_t ordinary,
                                              uint64_t ref_chi,
                                              const chi_transducer::Summary& summary,
                                              const chi_transducer::State& ref_state) {
    CapsuleHeader h{};
    std::memcpy(h.magic, CAPSULE_MAGIC, sizeof(h.magic));
    h.version = CAPSULE_VERSION;
    h.range_id = range_id;
    h.range_from = range_from;
    h.range_to = range_to;
    h.corpus_n = corpus_n;
    h.events = events;
    h.ordinary = ordinary;
    h.ref_chi = ref_chi;
    h.summary_bytes = sizeof(chi_transducer::Summary);
    h.state_bytes = sizeof(chi_transducer::State);
    h.checksum = 0;
    uint64_t sum = fnv1a(&h, sizeof(h));
    sum = fnv1a(&summary, sizeof(summary), sum);
    sum = fnv1a(&ref_state, sizeof(ref_state), sum);
    h.checksum = sum;
    std::vector<uint8_t> out(sizeof(h) + sizeof(summary) + sizeof(ref_state));
    size_t at = 0;
    std::memcpy(out.data() + at, &h, sizeof(h)); at += sizeof(h);
    std::memcpy(out.data() + at, &summary, sizeof(summary)); at += sizeof(summary);
    std::memcpy(out.data() + at, &ref_state, sizeof(ref_state)); at += sizeof(ref_state);
    return out;
}

inline Capsule parse_capsule(const std::vector<uint8_t>& bytes) {
    if (bytes.size() < sizeof(CapsuleHeader))
        throw std::runtime_error("one-expansion capsule shorter than its header");
    Capsule out;
    std::memcpy(&out.header, bytes.data(), sizeof(CapsuleHeader));
    if (std::memcmp(out.header.magic, CAPSULE_MAGIC, sizeof(CAPSULE_MAGIC)) != 0)
        throw std::runtime_error("one-expansion capsule magic mismatch");
    if (out.header.version != CAPSULE_VERSION)
        throw std::runtime_error("one-expansion capsule version mismatch");
    if (out.header.summary_bytes != sizeof(chi_transducer::Summary) ||
        out.header.state_bytes != sizeof(chi_transducer::State))
        throw std::runtime_error("one-expansion capsule payload size mismatch");
    const uint64_t want = sizeof(CapsuleHeader) + out.header.summary_bytes + out.header.state_bytes;
    if (bytes.size() != want)
        throw std::runtime_error("one-expansion capsule length mismatch (short/truncated/trailing)");
    CapsuleHeader h = out.header;
    h.checksum = 0;
    size_t at = sizeof(CapsuleHeader);
    std::memcpy(&out.summary, bytes.data() + at, sizeof(out.summary)); at += sizeof(out.summary);
    std::memcpy(&out.ref_state, bytes.data() + at, sizeof(out.ref_state));
    uint64_t sum = fnv1a(&h, sizeof(h));
    sum = fnv1a(&out.summary, sizeof(out.summary), sum);
    sum = fnv1a(&out.ref_state, sizeof(out.ref_state), sum);
    if (sum != out.header.checksum)
        throw std::runtime_error("one-expansion capsule checksum mismatch");
    return out;
}

inline void check_capsule_identity(const Capsule& c, uint64_t range_id,
                                   uint64_t range_from, uint64_t range_to,
                                   uint64_t corpus_n) {
    if (c.header.range_id != range_id || c.header.range_from != range_from ||
        c.header.range_to != range_to || c.header.corpus_n != corpus_n)
        throw std::runtime_error("one-expansion capsule range/corpus identity mismatch");
}

inline uint64_t append_u64s(const std::string& path, const std::vector<uint64_t>& values) {
    if (values.empty()) return 0;
    int fd = ::open(path.c_str(), O_WRONLY | O_APPEND | O_CLOEXEC);
    if (fd < 0) throw std::runtime_error("open chi fragment for append: " + path);
    const uint8_t* p = reinterpret_cast<const uint8_t*>(values.data());
    size_t left = values.size() * sizeof(uint64_t);
    while (left) {
        ssize_t z = ::write(fd, p, left);
        if (z > 0) { p += z; left -= size_t(z); continue; }
        if (z < 0 && errno == EINTR) continue;
        ::close(fd);
        throw std::runtime_error("write deferred chi witnesses: " + path);
    }
    if (::close(fd) != 0) throw std::runtime_error("close chi fragment append: " + path);
    return values.size() * sizeof(uint64_t);
}

}  // namespace one_expansion
