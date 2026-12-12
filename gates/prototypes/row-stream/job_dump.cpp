// Test-only deterministic dump of the production bounded job plan.
//
// This is NOT a production route and writes no rows.  It constructs the same
// rawview::View, route64::Route and finiteemit::Planner as pfp_rows, then
// streams each job's descriptor slice in plan order.  The reference bounded
// former consumes one job at a time, so this fixture lets the prototype prove
// bounded descriptor residency without yet reimplementing the radix planner.
//
// The scalable replacement for this file is: keep the planner in-process and
// feed the same (job header, descriptor slice) contract directly to the row
// former, with the existing PlanJobs::RESIDENT/disk-tail metadata bound.
#include "xsa/runtime/pfp/io.hpp"
#include "xsa/runtime/bit6/chi_witness_layout.hpp"
#include "xsa/runtime/rolling/finite_emit64.hpp"
#include <cstdio>
#include <cstring>

namespace {
using pfp::U;
struct Header {
    char magic[8];
    U jobs, descriptors, n, m, k;
};
struct JobDisk {
    U band, d, rows;
    U anchor_p, anchor_len, depth;
    uint32_t lo, hi;
    uint8_t filter, exact, pad[6];
};
struct DescDisk { uint32_t rank, off; };
static_assert(sizeof(Header) == 48 && sizeof(JobDisk) == 64 && sizeof(DescDisk) == 8);
constexpr char MAGIC[8] = {'R','S','J','O','B','S','1',0};

template<class T>
void put(std::FILE* f, const T& v) {
    if (std::fwrite(&v, sizeof(T), 1, f) != 1) pfp::check(false, "job dump write");
}
}

int main(int argc, char** argv) try {
    using namespace pfp;
    using pfp::fs::path;
    check(argc == 7,
          "usage: job_dump RAW PRIVATE_COLUMNS WORKERS SORT_BYTES POSTING_BYTES OUTPUT.jobs");
    path dir = argv[2];
    U t = number(argv[3]), grant = number(argv[4]), cap = number(argv[5]);
    File raw(argv[1]);
    U n = raw.size();
    File refs(dir / "phrases.ref"), parse(dir / "parse.u64"), inverse(dir / "inverse");
    U rb = refs.size(), pb = parse.size(), k = rb / sizeof(Phrase), m = pb / 8;
    check(n && n < (U(1) << 43) && pb == 8 * m && rb == sizeof(Phrase) * k && k && k <= m && m <= n &&
              inverse.size() == pb,
          "PFP column extent");
    raw.close();
    File vocab(dir / "vocab");
    rawview::Mem types;
    types.open(vocab.size(), vocab.fd);
    rawview::Stop stop{nullptr, 0};
    rawview::View view(nullptr, n, m, int(t), stop, dir.c_str());
    view.from_parse(parse.fd, refs.fd, k, inverse.fd, grant, types.bytes(), types.size);
    refs.close();
    parse.close();
    inverse.close();

    using finiteemit::Emit;
    using route64::Route;
    U d = view.stats.owned;
    Emit::RowsFloor preliminary(view, t, 1, t);
    U base = route64::narrow(preliminary.bytes(0,t)), slots = Emit::fit_rows_slots(preliminary, t, d, grant);
    check(slots, "rows anonymous floor exceeds grant");
    U target = ceildiv(slots, 2 * t);
    Route ix(view, types.bytes(), n, m, int(t), stop);
    Route::Disjoint budget{cap, slots};
    const U half = std::max<U>(1, slots / 2);
    if (preliminary.bytes(half,t) < grant) budget.resident_limit = grant - U(preliminary.bytes(half,t));
    ix.build((dir / "postings").c_str(), target, grant, 0, &budget);
    Emit e(ix);
    e.plan.local_passes = true;
    U posting_ram = ix.resident.charge(ix.wire);
    const auto half_wave = Emit::RowsFloor(view, t, ix.bands.capacity(), ix.slices.capacity()).bytes(half, t);
    if (half_wave + posting_ram > grant) {
        ix.resident.spill(ix.fd);
        posting_ram = 0;
    }
    // pfp_rows passes &witness_bytes (not the selected witness) even when no
    // witness budget file was requested; match that exact plan input.
    U witness_bytes = chi_witness::reservation(n + 1, false);
    e.prepare(slots, grant, true, false, posting_ram, &witness_bytes);

    std::FILE* f = std::fopen(argv[6], "wb");
    check(f != nullptr, "create job dump");
    Header h{};
    std::memcpy(h.magic, MAGIC, 8);
    h.jobs = e.plan.jobs.size();
    h.descriptors = d;
    h.n = n;
    h.m = m;
    h.k = k;
    put(f, h);
    U seen = 0, exact_jobs = 0;
    for (U i = 0; i < e.plan.jobs.size(); ++i) {
        const auto j = e.plan.jobs[i];
        JobDisk jd{};
        jd.band = j.band;
        jd.d = j.d;
        jd.rows = j.rows;
        jd.anchor_p = j.anchor.p;
        jd.anchor_len = j.anchor.len;
        jd.depth = j.depth;
        jd.lo = j.lo;
        jd.hi = j.hi;
        jd.filter = j.filter;
        jd.exact = j.exact;
        if (j.exact) ++exact_jobs;
        put(f, jd);
        U got = 0;
        e.plan.visit(j, [&](U r, U off, U, finiteemit::Span) {
            check(r <= UINT32_MAX && off <= UINT32_MAX, "job dump descriptor extent");
            DescDisk rec{uint32_t(r), uint32_t(off)};
            put(f, rec);
            ++got;
        });
        check(got == j.d, "job dump descriptor coverage");
        seen += j.d;
    }
    check(seen == d, "job dump total coverage");
    check(std::fclose(f) == 0, "close job dump");
    std::fprintf(stderr,
                 "JOB_DUMP path=%s jobs=%llu descriptors=%llu n=%llu m=%llu k=%llu slots=%llu bands=%zu"
                 " descriptor_bytes=%llu job_header_bytes=%llu exact_jobs=%llu scans=%llu plan_exact=%llu\n",
                 argv[6], (unsigned long long)h.jobs, (unsigned long long)seen,
                 (unsigned long long)n, (unsigned long long)m, (unsigned long long)k,
                 (unsigned long long)e.slots, ix.bands.size(),
                 (unsigned long long)(sizeof(DescDisk) * seen),
                 (unsigned long long)(sizeof(JobDisk) * h.jobs),
                 (unsigned long long)exact_jobs, (unsigned long long)e.plan.scans,
                 (unsigned long long)e.plan.exact);
    return 0;
} catch (const std::exception& e) {
    pfp::fail(e.what());
}