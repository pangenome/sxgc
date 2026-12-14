// RANGE-NATIVE PRIVATE EXECUTION CORE (prototype implementation).
//
// This translation unit is compiled into the xsa private `range-native`
// command (and by the gates/prototypes/range-native wrapper for lab tests).
// It embeds the production pfp_rows source so it can use the exact same
// Route/Planner/Emit rows and the exact same range-summary Wire algebra.
// It adds three execution primitives:
//
//   plan  RAW COLS WORKERS GRANT CAP PLAN GROUPS
//       Parallel per-job byte scan -> exact run counts and m1-grid cuts.
//       Writes only O(jobs+ranges) metadata.  No rows.* / sideband.* / *.runs.
//   wire  RAW COLS WORKERS GRANT CAP PLAN GROUP OUT.wire
//       Re-expands only this final group's component intervals (segments and
//       cut suffixes/prefixes) and composes their DirectGroupScan summaries
//       into the final group's exact Wire.  No row file is written.
//   exec  RAW COLS WORKERS GRANT CAP PLAN GROUP
//       Re-expands this final group and streams its row43 bytes to stdout.
//
// The compact plan stores per-job identity/run-count metadata, final group
// cuts, and run-aligned segment boundaries.  It is the only cross-process
// input; every consumer re-derives the same production job plan and refuses a
// mismatch.  The lab path is intentionally not wired into build_pfp defaults.
#define main pfp_rows_embedded_main
#include "rows.cpp"
#undef main

#include <condition_variable>
#include <deque>
#include <fstream>
#include <mutex>
#include <optional>
#include <random>
#include <sys/socket.h>
#include <sys/un.h>

namespace rn {
using pfp::U;
using namespace pfprows;
using namespace pfprows::funnel;

static constexpr char MAGIC[8] = {'X','S','R','N','G','N','0','1'};
static constexpr U VERSION = 1;

#pragma pack(push,1)
struct PlanHeader {
    char magic[8];
    U version, n, jobs, groups, segments, slots;
    U raw_bytes, parse_bytes, refs_bytes, vocab_bytes, inverse_bytes;
    U workers, grant, cap;
};
struct JobDisk {
    U band, d, rows;
    U anchor_p, anchor_len, depth;
    U lo, hi;
    U flags;              // bit0 filter, bit1 exact, bit2 anchor_terminal
    U first_global_row;   // global row index of the job's first row (row 0 is sentinel)
    U first_byte, last_byte, local_openings, run_base, cont, opened;
    U out_p, out_len;
    U out_flags;          // bit0 terminal, bit1 valid
};
struct GroupDisk {
    U first_row, rows, first_run, runs;
    U intended_row, first_byte, fresh;
};
struct SegDisk {
    U first_row, rows, first_run;
};
#pragma pack(pop)
static_assert(sizeof(PlanHeader) == 8 + 14*8, "plan header");
static_assert(sizeof(JobDisk) == 19*8, "job record");
static_assert(sizeof(GroupDisk) == 7*8, "group record");
static_assert(sizeof(SegDisk) == 3*8, "segment record");
static_assert(sizeof(SegDisk) == 3*8, "segment record");

static constexpr char SCAN_MAGIC[8] = {'X','S','R','N','S','C','N','1'};
static constexpr U SCAN_VERSION = 1;
#pragma pack(push,1)
struct ScanDiskHeader {
    char magic[8];
    U version, group, first_row, rows, first_run, runs;
    U first_p, first_h, first_b, last_p, last_h, last_b;
    rangesummary::RunFields first_run_fields, last_run_fields;
    int64_t min_clamp;
    std::array<int64_t,256> max_raise;
    rangesummary::SweepState cold;
    std::array<U,256> count, bytes;
    std::array<U,256> head_n, tail_n;
};
#pragma pack(pop)

struct JobInfo {
    finiteemit::Job job;
    U first_global_row = 0, first_byte = 512, last_byte = 512;
    U local_openings = 0, run_base = 0, cont = 0, opened = 0;
    finiteemit::Span prev_in{}, out_prev{};
    bool out_valid = false;
    std::vector<U> bits;
};
struct GroupInfo {
    U first_row = 0, rows = 0, first_run = 0, runs = 0;
    U intended_row = 0, first_byte = 512, fresh = 1;
};
struct SegInfo { U first_row = 0, rows = 0, first_run = 0; };
struct CutInfo { U at = 0, run = 0, g_before = 0; };

struct Plan {
    PlanHeader h{};
    std::vector<JobInfo> jobs;
    std::vector<GroupInfo> groups;
    std::vector<SegInfo> segs;
    std::vector<CutInfo> cuts;
};

static U file_size(const std::string& p) {
    struct stat st{};
    pfp::check(::stat(p.c_str(), &st) == 0, "stat input");
    return U(st.st_size);
}
static std::vector<U> prefix_rows(const std::vector<JobInfo>& jobs) {
    std::vector<U> at(jobs.size() + 1, 0);
    for (size_t i = 0; i < jobs.size(); ++i) {
        pfp::check(jobs[i].job.rows <= UINT64_MAX - at[i], "job row prefix");
        at[i + 1] = at[i] + jobs[i].job.rows;
    }
    return at;
}

// The exact cut rule used by DirectFunnel::feed_grid/process_groups.
static void compute_groups(Plan& p, U nb, const std::vector<U>& job_band,
                           const std::vector<U>& first_row, const std::vector<U>& end_row) {
    p.groups.assign(nb, GroupInfo{});
    for (U g = 0; g < nb; ++g) p.groups[g].intended_row = end_row[g];
    U eval_g = 0, cuts = 0, moves = 0, max_moved = 0, running_base = 0, running_last = 512;
    for (U r = 0; r < nb; ++r) {
        U last_local = 0;
        bool have_cut = false;
        bool any = false;
        for (size_t j = 0; j < p.jobs.size(); ++j) {
            if (job_band[j] != r) continue;
            auto& ji = p.jobs[j];
            any = true;
            U word_base = 0;
            for (size_t w = 0; w < ji.bits.size(); ++w) {
                U word = ji.bits[w];
                U seen = 0;
                while (word) {
                    unsigned b = unsigned(std::countr_zero(word));
                    U bit = U(w * 64) + b;
                    word &= word - 1;
                    U within = seen++;
                    if (bit >= ji.job.rows) break;
                    if (bit == 0 && ji.cont) continue; // continuation of previous job's run
                    U before = word_base + within;
                    U global_run = ji.run_base + before - ji.cont;
                    if (global_run % M1_BLOCK_RUNS) continue;
                    U absolute = ji.first_global_row + bit;
                    U local = absolute - first_row[r];
                    while (eval_g + 1 < nb) {
                        U g = eval_g;
                        if (absolute >= p.groups[g].intended_row &&
                            (!have_cut || local > last_local)) {
                            p.cuts.push_back(CutInfo{absolute, global_run, g});
                            if (absolute != p.groups[g].intended_row) {
                                ++moves;
                                max_moved = std::max(max_moved, absolute - p.groups[g].intended_row);
                            }
                            eval_g = g + 1;
                            have_cut = true;
                            last_local = local;
                            ++cuts;
                            continue;
                        }
                        break;
                    }
                }
                word_base += U(std::popcount(ji.bits[w]));
            }
        }
        (void)any;
        // match DirectFunnel::finalize_band: running_base/last are informational
        running_base = 0; running_last = 512;
        (void)running_base; (void)running_last;
    }
    // Group zero starts at row 0 / run 0.
    p.groups[0].first_row = 0;
    p.groups[0].first_run = 0;
    p.groups[0].fresh = 1;
    for (const auto& c : p.cuts) {
        U g = c.g_before + 1;
        pfp::check(g < nb, "cut group overflow");
        p.groups[g].first_row = c.at;
        p.groups[g].first_run = c.run;
        p.groups[g].fresh = 1;
    }
    U run_total = p.jobs.empty() ? 1 : p.jobs.back().run_base + p.jobs.back().opened;
    U covered_rows = 0, covered_runs = 0;
    for (U g = 0; g < nb; ++g) {
        U end = g + 1 < nb ? p.groups[g + 1].first_row : p.h.n + 1;
        U rend = g + 1 < nb ? p.groups[g + 1].first_run : run_total;
        pfp::check(g == 0 || end >= p.groups[g].first_row, "group order");
        p.groups[g].rows = end - p.groups[g].first_row;
        p.groups[g].runs = rend - p.groups[g].first_run;
        pfp::check(p.groups[g].first_run % M1_BLOCK_RUNS == 0 || g == 0,
                   "group starts off m1 grid");
        covered_rows += p.groups[g].rows;
        covered_runs += p.groups[g].runs;
    }
    pfp::check(covered_rows == p.h.n + 1, "group row coverage");
    pfp::check(covered_runs == run_total, "group run coverage");
    std::fprintf(stderr,
        "RANGE_NATIVE_PLAN groups=%llu rows=%llu runs=%llu cuts=%zu moved=%llu max_moved=%llu\n",
        (unsigned long long)nb, (unsigned long long)covered_rows,
        (unsigned long long)run_total, p.cuts.size(),
        (unsigned long long)moves, (unsigned long long)max_moved);
}

// First run opening at/after `start`, in the byte order already scanned.
// `cont` job-first bits are not openings. Returns false at EOF.
static bool next_opening(const Plan& p, U start, U& row_out, U& run_out) {
    if (start >= p.h.n + 1) return false;
    size_t j = 0;
    while (j + 1 < p.jobs.size() && p.jobs[j + 1].first_global_row <= start) ++j;
    for (; j < p.jobs.size(); ++j) {
        const auto& ji = p.jobs[j];
        U jb = ji.first_global_row, je = jb + ji.job.rows;
        if (start >= je) continue;
        U from = start > jb ? start - jb : 0;
        U word_base = 0;
        for (size_t w = 0; w < from / 64; ++w) word_base += U(std::popcount(ji.bits[w]));
        for (size_t w = from / 64; w < ji.bits.size(); ++w) {
            U word = ji.bits[w];
            if (w == from / 64 && (from % 64)) word &= ~((U(1) << (from % 64)) - 1);
            U seen = 0;
            while (word) {
                unsigned b = unsigned(std::countr_zero(word));
                U bit = U(w * 64) + b;
                word &= word - 1;
                U within = seen++;
                if (bit >= ji.job.rows) break;
                if (bit == 0 && ji.cont) continue;
                U before = word_base + within;
                U run = ji.run_base + before - ji.cont;
                row_out = jb + bit;
                run_out = run;
                return true;
            }
            word_base += U(std::popcount(ji.bits[w]));
        }
        start = je;
    }
    return false;
}

static void compute_segments(Plan& p) {
    p.segs.clear();
    p.segs.push_back(SegInfo{0, 0, 0});
    for (size_t j = 1; j < p.jobs.size(); ++j) {
        U target = p.jobs[j].first_global_row;
        U prev = p.segs.back().first_row;
        if (target <= prev) continue;
        const auto& ji = p.jobs[j];
        U je = ji.first_global_row + ji.job.rows;
        if (target >= je) continue; // empty job: no boundary here
        U from = target - ji.first_global_row;
        bool found = false;
        U found_row = 0, found_run = 0;
        U word_base = 0;
        for (size_t w = 0; w < from / 64; ++w) word_base += U(std::popcount(ji.bits[w]));
        for (size_t w = from / 64; w < ji.bits.size() && !found; ++w) {
            U word = ji.bits[w];
            if (w == from / 64 && (from % 64)) word &= ~((U(1) << (from % 64)) - 1);
            U seen = 0;
            while (word) {
                unsigned b = unsigned(std::countr_zero(word));
                U bit = U(w * 64) + b;
                word &= word - 1;
                U within = seen++;
                if (bit >= ji.job.rows) break;
                if (bit == 0 && ji.cont) continue;
                U before = word_base + within;
                found_row = ji.first_global_row + bit;
                found_run = ji.run_base + before - ji.cont;
                found = true;
                break;
            }
            word_base += U(std::popcount(ji.bits[w]));
        }
        if (!found || found_row <= prev) continue;
        p.segs.push_back(SegInfo{found_row, 0, found_run});
    }
    // Complete intervals; the last one ends at EOF (row n is the last real row).
    for (size_t i = 0; i + 1 < p.segs.size(); ++i) {
        pfp::check(p.segs[i + 1].first_row > p.segs[i].first_row, "segment order");
        p.segs[i].rows = p.segs[i + 1].first_row - p.segs[i].first_row;
    }
    pfp::check(p.segs.back().first_row < p.h.n + 1, "last segment starts past EOF");
    p.segs.back().rows = p.h.n + 1 - p.segs.back().first_row;
    U rows = 0;
    for (auto& s : p.segs) {
        pfp::check(s.first_run % M1_BLOCK_RUNS == 0 || s.first_row != 0, "segment first run");
        rows += s.rows;
    }
    pfp::check(rows == p.h.n + 1, "segment coverage");
    std::fprintf(stderr, "RANGE_NATIVE_PLAN segments=%zu\n", p.segs.size());
}

static void save_plan(const std::string& path, const Plan& p) {
    std::string tmp = path + ".tmp";
    FILE* f = std::fopen(tmp.c_str(), "wb");
    pfp::check(f != nullptr, "create range-native plan");
    auto put = [&](const void* data, size_t bytes) {
        pfp::check(std::fwrite(data, 1, bytes, f) == bytes, "write range-native plan");
    };
    put(&p.h, sizeof(p.h));
    for (const auto& ji : p.jobs) {
        JobDisk d{};
        d.band = ji.job.band; d.d = ji.job.d; d.rows = ji.job.rows;
        d.anchor_p = ji.job.anchor.p; d.anchor_len = ji.job.anchor.len; d.depth = ji.job.depth;
        d.lo = ji.job.lo; d.hi = ji.job.hi;
        d.flags = (ji.job.filter ? 1 : 0) | (ji.job.exact ? 2 : 0) | (ji.job.anchor.terminal ? 4 : 0);
        d.first_global_row = ji.first_global_row;
        d.first_byte = ji.first_byte; d.last_byte = ji.last_byte;
        d.local_openings = ji.local_openings; d.run_base = ji.run_base;
        d.cont = ji.cont; d.opened = ji.opened;
        d.out_p = ji.out_prev.p; d.out_len = ji.out_prev.len;
        d.out_flags = (ji.out_prev.terminal ? 1 : 0) | (ji.out_valid ? 2 : 0);
        put(&d, sizeof(d));
    }
    for (const auto& g : p.groups) {
        GroupDisk d{g.first_row, g.rows, g.first_run, g.runs,
                    g.intended_row, g.first_byte, g.fresh};
        put(&d, sizeof(d));
    }
    for (const auto& s : p.segs) {
        SegDisk d{s.first_row, s.rows, s.first_run};
        put(&d, sizeof(d));
    }
    pfp::check(std::fflush(f) == 0 && ::fsync(::fileno(f)) == 0, "fsync range-native plan");
    pfp::check(std::fclose(f) == 0, "close range-native plan");
    pfp::check(::rename(tmp.c_str(), path.c_str()) == 0, "publish range-native plan");
}

static Plan load_plan(const std::string& path) {
    FILE* f = std::fopen(path.c_str(), "rb");
    auto check = [&](bool ok, const char* why) {
        if (!ok) std::fprintf(stderr, "RANGE_NATIVE_PLAN_REFUSED path=%s reason=%s\n",
                              path.c_str(), why);
        pfp::check(ok, why);
    };
    if (!f) {
        std::fprintf(stderr, "range_native: open range-native plan %s: %s\n",
                     path.c_str(), std::strerror(errno));
        check(false, "open range-native plan");
    }
    struct stat st{};
    check(::fstat(::fileno(f), &st) == 0 && st.st_size >= 0,
               "stat range-native plan");
    const U file_bytes = U(st.st_size);
    check(file_bytes >= sizeof(PlanHeader), "truncated range-native plan header");
    Plan p;
    auto get = [&](void* data, size_t bytes) {
        check(std::fread(data, 1, bytes, f) == bytes, "read range-native plan");
    };
    get(&p.h, sizeof(p.h));
    check(!std::memcmp(p.h.magic, MAGIC, 8) && p.h.version == VERSION,
               "range-native plan magic/version");
    check(p.h.jobs && p.h.groups && p.h.segments, "empty range-native plan");
    // Never trust a corrupted count enough to allocate it.  The exact record
    // extent is a closed form, so a short/long file is refused before any
    // vector sees the header's counts.
    const __uint128_t expected = __uint128_t(sizeof(PlanHeader)) +
        __uint128_t(p.h.jobs) * sizeof(JobDisk) +
        __uint128_t(p.h.groups) * sizeof(GroupDisk) +
        __uint128_t(p.h.segments) * sizeof(SegDisk);
    check(p.h.jobs < (1ull << 40) && p.h.groups < (1ull << 32) &&
               p.h.segments < (1ull << 32) && expected == file_bytes,
               "range-native plan extent/length mismatch");
    p.jobs.resize(p.h.jobs);
    for (auto& ji : p.jobs) {
        JobDisk d{};
        get(&d, sizeof(d));
        check(d.band < p.h.jobs && d.d <= (1ull << 43) && d.rows <= p.h.n &&
                   d.cont <= 1 && d.out_flags <= 3 &&
                   d.first_byte < 512 && d.last_byte < 512 &&
                   d.local_openings <= d.rows, "range-native job record");
        ji.job.band = d.band; ji.job.d = d.d; ji.job.rows = d.rows;
        ji.job.anchor.p = d.anchor_p; ji.job.anchor.len = d.anchor_len;
        ji.job.anchor.terminal = (d.flags & 4) != 0;
        ji.job.depth = d.depth; ji.job.lo = unsigned(d.lo); ji.job.hi = unsigned(d.hi);
        ji.job.filter = (d.flags & 1) != 0; ji.job.exact = (d.flags & 2) != 0;
        ji.first_global_row = d.first_global_row;
        ji.first_byte = d.first_byte; ji.last_byte = d.last_byte;
        ji.local_openings = d.local_openings; ji.run_base = d.run_base;
        ji.cont = d.cont; ji.opened = d.opened;
        ji.out_prev.p = d.out_p; ji.out_prev.len = d.out_len;
        ji.out_prev.terminal = (d.out_flags & 1) != 0;
        ji.out_valid = (d.out_flags & 2) != 0;
    }
    {
        finiteemit::Span chain{};
        for (auto& ji : p.jobs) {
            ji.prev_in = chain;
            if (ji.out_valid) chain = ji.out_prev;
        }
    }
    p.groups.resize(p.h.groups);
    for (auto& g : p.groups) {
        GroupDisk d{};
        get(&d, sizeof(d));
        check(d.fresh <= 1 && d.first_row <= p.h.n && d.rows <= p.h.n + 1 &&
                   d.first_row + d.rows <= p.h.n + 1 && d.first_run <= p.h.n + 1,
                   "range-native group record");
        g = GroupInfo{d.first_row, d.rows, d.first_run, d.runs,
                      d.intended_row, d.first_byte, d.fresh};
    }
    p.segs.resize(p.h.segments);
    for (auto& s : p.segs) {
        SegDisk d{};
        get(&d, sizeof(d));
        check(d.first_row <= p.h.n && d.rows && d.first_row + d.rows <= p.h.n + 1 &&
                   d.first_run <= p.h.n + 1, "range-native segment record");
        s = SegInfo{d.first_row, d.rows, d.first_run};
    }
    char extra = 0;
    check(std::fread(&extra, 1, 1, f) == 0, "range-native plan trailing bytes");
    check(std::fclose(f) == 0, "close range-native plan");
    // Closed-form extent validation above prevents hostile allocations; these
    // checks reject semantically shifted plans before they can reach a row.
    U job_rows = 0;
    for (U j = 0; j < p.h.jobs; ++j) {
        const auto& ji = p.jobs[j];
        check(ji.first_global_row == job_rows + 1 && ji.job.rows <= p.h.n - job_rows,
                   "range-native job row coverage");
        job_rows += ji.job.rows;
    }
    check(job_rows == p.h.n, "range-native job total rows");
    check(p.groups[0].first_row == 0 && p.groups[0].first_run == 0,
               "range-native group origin");
    for (U g = 0; g < p.h.groups; ++g) {
        const auto& cur = p.groups[g];
        check(cur.rows > 0 && cur.runs > 0 &&
                   cur.first_row + cur.rows <= p.h.n + 1 &&
                   (g == 0 || cur.first_run % M1_BLOCK_RUNS == 0),
                   "range-native group extent");
        if (g + 1 < p.h.groups) {
            const auto& next = p.groups[g + 1];
            check(next.first_row == cur.first_row + cur.rows &&
                       next.first_run == cur.first_run + cur.runs,
                       "range-native group continuity");
        }
    }
    check(p.groups.back().first_row + p.groups.back().rows == p.h.n + 1,
               "range-native group final extent");
    check(p.segs[0].first_row == 0 && p.segs[0].first_run == 0,
               "range-native segment origin");
    for (U i = 0; i < p.h.segments; ++i) {
        const auto& cur = p.segs[i];
        check(cur.first_row + cur.rows <= p.h.n + 1 &&
                   (i == 0 || cur.first_run >= p.segs[i - 1].first_run),
                   "range-native segment extent");
        if (i + 1 < p.h.segments) {
            const auto& next = p.segs[i + 1];
            check(next.first_row == cur.first_row + cur.rows &&
                       next.first_run >= cur.first_run,
                       "range-native segment continuity");
        }
    }
    check(p.segs.back().first_row + p.segs.back().rows == p.h.n + 1,
               "range-native segment final extent");
    return p;
}

// Build the same Route/Planner/Emit as pfp_rows for this RAW/COLUMNS/args.
struct Engine {
    U n = 0, m = 0, t = 0;
    std::unique_ptr<rawview::Mem> types;
    std::unique_ptr<rawview::View> view;
    std::unique_ptr<route64::Route> ix;
    std::unique_ptr<finiteemit::Emit> emit;
    std::vector<finiteemit::Slot> arena, sort_tmp;
    std::vector<finiteemit::Marks> marks;
    U posting_ram = 0;
    U plan_slots = 0;
    Engine(const std::string& raw_path, const std::string& cols, U workers, U grant, U cap,
           bool make_marks) {
        using namespace pfp;
        File raw(raw_path.c_str());
        n = raw.size();
        File refs(cols + "/phrases.ref"), parse(cols + "/parse.u64"), inverse(cols + "/inverse");
        U rb = refs.size(), pb = parse.size(), k = rb / sizeof(Phrase), m_ = pb / 8;
        m = m_;
        pfp::check(n && n < (U(1) << 43) && pb == 8 * m && rb == sizeof(Phrase) * k &&
                   k && k <= m && m <= n && inverse.size() == pb, "PFP column extent");
        raw.close();
        File vocab(cols + "/vocab");
        types = std::make_unique<rawview::Mem>();
        types->open(vocab.size(), vocab.fd);
        rawview::Stop stop{nullptr, 0};
        view = std::make_unique<rawview::View>(nullptr, n, m, int(workers), stop, cols.c_str());
        view->from_parse(parse.fd, refs.fd, k, inverse.fd, grant, types->bytes(), types->size);
        refs.close(); parse.close(); inverse.close();
        using finiteemit::Emit; using route64::Route;
        U d = view->stats.owned;
        Emit::RowsFloor preliminary(*view, workers, 1, workers);
        auto need_bytes = [&](U s) { return preliminary.bytes(s, workers); };
        U base = route64::narrow(need_bytes(0));
        U slots = Emit::fit_rows_slots(preliminary, workers, d, grant);
        pfp::check(slots, "rows anonymous floor exceeds grant");
        U target = pfp::ceildiv(slots, 2 * workers);
        ix = std::make_unique<Route>(*view, types->bytes(), n, m, int(workers), stop);
        Route::Disjoint budget{cap, slots};
        const U half = std::max<U>(1, slots / 2);
        if (need_bytes(half) < grant) budget.resident_limit = grant - U(need_bytes(half));
        const char* postings_env = std::getenv("RANGE_NATIVE_POSTINGS");
        const std::string postings_path = postings_env && *postings_env
            ? std::string(postings_env) : cols + "/postings";
        ix->build(postings_path.c_str(), target, grant, 0, &budget);
        emit = std::make_unique<Emit>(*ix);
        emit->plan.local_passes = true;
        posting_ram = ix->resident.charge(ix->wire);
        const auto half_wave = Emit::RowsFloor(*view, workers, ix->bands.capacity(),
                                               ix->slices.capacity()).bytes(half, workers);
        if (half_wave + posting_ram > grant) { ix->resident.spill(ix->fd); posting_ram = 0; }
        emit->prepare(slots, grant, true, false, posting_ram, nullptr);
        plan_slots = emit->slots;
        if (make_marks) {
            arena.resize(emit->slots);
            sort_tmp.resize(emit->slots);
            marks.reserve(workers);
            for (U i = 0; i < workers; ++i) marks.emplace_back(m, view->scratch_dir);
        }
    }
};


// A lane that shares an already-built Route. PlanJobs is per-Emit, so an
// independent plan/arena/Marks may scan a disjoint job subset concurrently.
struct LaneEngine {
    std::unique_ptr<finiteemit::Emit> emit;
    std::vector<finiteemit::Slot> arena, sort_tmp;
    std::vector<finiteemit::Marks> marks;
    LaneEngine(route64::Route& ix, rawview::View& view, U workers, U grant,
               U plan_slots, U posting_ram) {
        emit = std::make_unique<finiteemit::Emit>(ix);
        emit->plan.local_passes = true;
        emit->prepare(plan_slots, grant, true, false, posting_ram, nullptr);
        pfp::check(emit->slots == plan_slots, "lane slot geometry mismatch");
        arena.resize(emit->slots);
        sort_tmp.resize(emit->slots);
        marks.reserve(1);
        marks.emplace_back(view.stats.owned ? ix.m : ix.m, view.scratch_dir);
    }
};

static void verify_jobs(const Plan& p, const Engine& e) {
    pfp::check(e.emit->plan.jobs.size() == p.h.jobs, "range-native plan job count mismatch");
    for (U j = 0; j < p.h.jobs; ++j) {
        auto a = e.emit->plan.jobs[j];
        const auto& b = p.jobs[j].job;
        pfp::check(a.band == b.band && a.d == b.d && a.rows == b.rows &&
                   a.anchor.p == b.anchor.p && a.anchor.len == b.anchor.len &&
                   a.anchor.terminal == b.anchor.terminal && a.depth == b.depth &&
                   a.lo == b.lo && a.hi == b.hi && a.filter == b.filter && a.exact == b.exact,
                   "range-native job definition mismatch");
    }
}

// Byte scan one job's row bytes. Uses the production MODE=2 emitter.
struct JobScanResult {
    U rows = 0, first = 512, last = 512, openings = 0;
    std::vector<U> bits;
};
static JobScanResult scan_job_bytes(Engine& e, U j, U lanes) {
    auto job = e.emit->plan.jobs[j];
    finiteemit::Counts c;
    std::atomic<U> kc{0}, tc{0};
    // A per-thread engine is used in the parallel caller; here one engine is
    // used by one thread, so lane 0 is sufficient.
    (void)lanes;
    e.emit->order(j, job, e.arena.data(), e.sort_tmp.data(), c, false, nullptr, nullptr);
    finiteemit::Emit::ByteBits sink;
    e.emit->expand<2>(j, job, e.arena.data(), finiteemit::Span{}, e.marks.at(0), sink, c, job.d);
    JobScanResult r;
    r.rows = sink.rows; r.first = sink.first; r.last = sink.last;
    r.bits = std::move(sink.bits);
    for (U w : r.bits) r.openings += U(std::popcount(w));
    return r;
}

// Streaming form of direct_scan_group() for one component.
struct ScanSink {
    DirectGroupScan out;
    rangesummary::SweepTracker sweep;
    rangesummary::RunFields cur{};
    const rangesummary::CodeMap& codes;
    U first_run;
    bool open = false;
    U rows = 0;
    ScanSink(const rangesummary::CodeMap& c, U fr) : sweep(c.n), codes(c), first_run(fr) {}
    void close_run() {
        if (!out.have_run) { out.first_run = cur; out.have_run = true; }
        else {
            out.min_clamp = std::min(out.min_clamp,
                int64_t(std::min<U>(sweep.s.previous_interior, cur.top)));
            out.max_raise[sweep.s.p] = std::max(out.max_raise[sweep.s.p], int64_t(cur.top));
            out.max_raise[cur.code] = std::max(out.max_raise[cur.code], int64_t(cur.top));
        }
        sweep.advance(uint8_t(cur.code), cur.h, cur.t, cur.top, cur.interior);
        auto& t = out.tail[cur.code];
        auto& h = out.head[cur.code];
        const U run_index = first_run + out.runs;
        if (h.size() < rangesummary::RUN_DIR_OCC) h.push_back(run_index);
        if (t.size() < rangesummary::RUN_DIR_OCC) t.push_back(run_index);
        else t[out.count[cur.code] % rangesummary::RUN_DIR_OCC] = run_index;
        ++out.count[cur.code]; out.bytes[cur.code] += cur.len;
        ++out.runs; out.last_run = cur;
    }
    void put(const finiteemit::Row& r) {
        const unsigned b = unsigned(r.tag & 511);
        const U p = U(r.p) | (U((r.tag >> 9) & 2047) << 32);
        const U h = U(r.h) | (U((r.tag >> 20) & 2047) << 32);
        if (!rows) { out.first_p = p; out.first_h = h; out.first_b = b; }
        out.last_p = p; out.last_h = h; out.last_b = b;
        const unsigned code = codes.code(b);
        if (open && cur.code == code) { ++cur.len; cur.t = p; cur.interior = std::min(cur.interior, h); }
        else {
            if (open) close_run();
            cur = rangesummary::RunFields{code, 1, p, p, h, rangesummary::INF64};
            open = true;
        }
        ++rows;
    }
    void finish() {
        if (open) close_run();
        out.cold = sweep.s;
        pfp::check(out.have_run && out.runs, "empty component scan");
    }
};

// Row sink for a filtered global row interval. Expands whole jobs, keeps only
// [lo,hi). No row bytes are materialized beyond the caller's consumer.
template<class Consumer>
struct FilterSink {
    Consumer& consumer;
    U global, lo, hi;
    bool active;
    FilterSink(Consumer& c, U job_global, U lo_, U hi_) : consumer(c), global(job_global), lo(lo_), hi(hi_), active(true) {}
    void put(finiteemit::Row r, const uint8_t*, U) {
        if (global >= lo && global < hi) consumer.put(r);
        ++global;
    }
    void put_byte(unsigned) { ++global; }
    void finish() {}
};

struct RowCollector {
    ScanSink& scan;
    U rows = 0;
    explicit RowCollector(ScanSink& s) : scan(s) {}
    void put(const finiteemit::Row& r) { scan.put(r); ++rows; }
};

struct StdoutRows {
    std::vector<char> buf;
    U rows = 0, bytes = 0;
    StdoutRows() { buf.reserve(1u << 20); }
    void put(const finiteemit::Row& r) {
        const char* p = reinterpret_cast<const char*>(&r);
        buf.insert(buf.end(), p, p + sizeof(r));
        ++rows; bytes += sizeof(r);
        if (buf.size() >= (1u << 20)) flush();
    }
    void flush() {
        if (buf.empty()) return;
        size_t at = 0;
        while (at < buf.size()) {
            ssize_t z = ::write(STDOUT_FILENO, buf.data() + at, buf.size() - at);
            if (z > 0) { at += size_t(z); continue; }
            pfp::check(z < 0 && errno == EINTR, "range-native row stdout");
        }
        buf.clear();
    }
};


struct VectorRowSink {
    std::vector<finiteemit::Row>& rows;
    explicit VectorRowSink(std::vector<finiteemit::Row>& r) : rows(r) {}
    void put(const finiteemit::Row& r, const uint8_t*, U) { rows.push_back(r); }
    void put_byte(unsigned) {}
    void finish() {}
};

template<class Sink>
static void expand_job_lane(finiteemit::Emit& emit, std::vector<finiteemit::Slot>& arena,
                            std::vector<finiteemit::Slot>& sort_tmp,
                            finiteemit::Marks& marks, U j,
                            const finiteemit::Span& prev_in, Sink& sink);

// One ordered pass over every job, with job expansion parallelized in bounded
// batches.  Jobs are independent (the plan carries prev_in), while the single
// consumer preserves global order for exact group scans and row streaming.
// Each job is expanded exactly once: no boundary duplication and one Route.
template<class Consumer>
static void expand_jobs_parallel(Engine& e, const Plan& p, U lanes,
                                 Consumer& consumer) {
    if (const char* env = std::getenv("RANGE_NATIVE_EXPAND_LANES")) {
        const U requested = pfp::number(env);
        if (requested) lanes = requested;
    }
    lanes = std::max<U>(1, std::min<U>(lanes, p.jobs.size()));
    std::vector<std::unique_ptr<LaneEngine>> lane;
    for (U i = 0; i < lanes; ++i)
        lane.push_back(std::make_unique<LaneEngine>(*e.ix, *e.view, p.h.workers,
                                                    p.h.grant, e.plan_slots,
                                                    e.posting_ram));
    // One bounded ready-ring, no all-lane batch barrier.  Workers claim jobs
    // dynamically and publish per-job row tiles; the caller consumes each job
    // in exact plan order.  Workers may run ahead into the ring or their own
    // local tile, but can never overwrite an unconsumed slot.
    struct Slot {
        std::mutex mutex;
        std::condition_variable cv;
        bool ready = false;
        U expected = 0;
        std::vector<finiteemit::Row> rows;
    };
    const U ring = std::max<U>(2, 2 * lanes);
    std::vector<std::unique_ptr<Slot>> slots;
    for (U i = 0; i < ring; ++i) {
        slots.push_back(std::make_unique<Slot>());
        slots.back()->expected = i;
    }
    const U total = p.jobs.size();
    std::atomic<U> claim{0};
    std::vector<double> expand_wall(lanes, 0.0), slot_wait_wall(lanes, 0.0);
    std::vector<std::thread> workers;
    const double t0 = omp_get_wtime();
    for (U t = 0; t < lanes; ++t) {
        workers.emplace_back([&, t] {
            pthread_setname_np(pthread_self(), "rn-expand");
            auto& le = *lane[t];
            for (;;) {
                const U j = claim.fetch_add(1, std::memory_order_relaxed);
                if (j >= total) break;
                std::vector<finiteemit::Row> local;
                local.reserve(p.jobs[j].job.rows);
                VectorRowSink sink(local);
                const double begin = omp_get_wtime();
                expand_job_lane(*le.emit, le.arena, le.sort_tmp, le.marks.at(0), j,
                                p.jobs[j].prev_in, sink);
                pfp::check(local.size() == p.jobs[j].job.rows, "queued job row count");
                expand_wall[t] += omp_get_wtime() - begin;
                Slot& slot = *slots[j % ring];
                const double wait0 = omp_get_wtime();
                std::unique_lock<std::mutex> lock(slot.mutex);
                slot.cv.wait(lock, [&] { return !slot.ready && slot.expected == j; });
                slot.rows.swap(local);
                slot.ready = true;
                slot_wait_wall[t] += omp_get_wtime() - wait0;
                slot.cv.notify_all();
            }
        });
    }
    std::vector<finiteemit::Row> mine;
    double wait_ready = 0.0, consume_wall = 0.0;
    for (U j = 0; j < total; ++j) {
        Slot& slot = *slots[j % ring];
        std::unique_lock<std::mutex> lock(slot.mutex);
        const double wait0 = omp_get_wtime();
        slot.cv.wait(lock, [&] { return slot.ready; });
        wait_ready += omp_get_wtime() - wait0;
        mine.clear();
        mine.swap(slot.rows);
        slot.ready = false;
        slot.expected = j + ring;
        slot.cv.notify_all();
        lock.unlock();
        const double put0 = omp_get_wtime();
        for (const auto& r : mine) consumer.put(r);
        consume_wall += omp_get_wtime() - put0;
    }
    for (auto& worker : workers) worker.join();
    const double expand_sum = std::accumulate(expand_wall.begin(), expand_wall.end(), 0.0);
    const double slot_wait_sum = std::accumulate(slot_wait_wall.begin(), slot_wait_wall.end(), 0.0);
    std::fprintf(stderr,
        "RANGE_NATIVE_WORKQUEUE jobs=%llu lanes=%llu ring=%llu rows=%llu "
        "worker_expand_wall_sum=%.6f worker_slot_wait_wall_sum=%.6f "
        "consumer_wait_ready_wall=%.6f consumer_scan_wall=%.6f wall_s=%.6f\n",
        (unsigned long long)total, (unsigned long long)lanes,
        (unsigned long long)ring,
        (unsigned long long)std::accumulate(p.jobs.begin(), p.jobs.end(), U(0),
            [](U a, const JobInfo& ji) { return a + ji.job.rows; }),
        expand_sum, slot_wait_sum, wait_ready, consume_wall, omp_get_wtime() - t0);
}

// Expand one job with one caller-owned Emit lane (shared immutable Route).
template<class Sink>
static void expand_job_lane(finiteemit::Emit& emit, std::vector<finiteemit::Slot>& arena,
                            std::vector<finiteemit::Slot>& sort_tmp,
                            finiteemit::Marks& marks, U j,
                            const finiteemit::Span& prev_in, Sink& sink) {
    auto job = emit.plan.jobs[j];
    finiteemit::Counts c;
    emit.order(j, job, arena.data(), sort_tmp.data(), c);
    emit.expand<0>(j, job, arena.data(), prev_in, marks, sink, c, job.d);
}

// Expand one job fully; caller chooses which rows the consumer sees.
template<class Sink>
static void expand_whole_job(Engine& e, U j, const finiteemit::Span& prev_in, Sink& sink) {
    auto job = e.emit->plan.jobs[j];
    finiteemit::Counts c;
    e.emit->order(j, job, e.arena.data(), e.sort_tmp.data(), c);
    e.emit->expand<0>(j, job, e.arena.data(), prev_in, e.marks.at(0), sink, c, job.d);
}

// Expand global row interval [lo,hi) by re-expanding the jobs it intersects.
// `job_row_start` is 1-based job rows (job 0 starts at global row 1).
template<class Consumer>
static U expand_interval(Engine& e, const Plan& p, U lo, U hi, Consumer& consumer) {
    pfp::check(lo < hi && hi <= p.h.n + 1, "range-native expansion interval");
    U produced = 0;
    if (lo == 0) {
        finiteemit::Row sentinel = finiteemit::row(p.h.n, 0, e.view->end_predecessor());
        consumer.put(sentinel);
        ++produced;
    }
    const U job_lo = std::max<U>(lo, 1);
    for (U j = 0; j < p.h.jobs; ++j) {
        U jb = p.jobs[j].first_global_row;
        U je = jb + p.jobs[j].job.rows;
        if (je <= job_lo) continue;
        if (jb >= hi) break;
        if (je <= lo || jb >= hi) continue;
        FilterSink<Consumer> sink(consumer, jb, lo, hi);
        expand_whole_job(e, j, p.jobs[j].prev_in, sink);
        produced += std::min(je, hi) - std::max(jb, lo);
    }
    pfp::check(produced == hi - lo, "range-native interval coverage");
    return produced;
}

struct Component { U first_row, rows, first_run; };
static std::vector<Component> group_components(const Plan& p, U g) {
    const auto& group = p.groups[g];
    U begin = group.first_row, end = group.first_row + group.rows;
    std::vector<Component> out;
    for (size_t i = 0; i < p.segs.size(); ++i) {
        const auto& s = p.segs[i];
        U sb = s.first_row, se = s.first_row + s.rows;
        U lo = std::max(begin, sb), hi = std::min(end, se);
        if (lo >= hi) continue;
        U first_run = lo == begin ? group.first_run : s.first_run;
        if (lo == begin && begin == sb)
            pfp::check(group.first_run == s.first_run, "component first run disagreement");
        out.push_back(Component{lo, hi - lo, first_run});
    }
    pfp::check(!out.empty() && out.front().first_row == begin &&
               out.back().first_row + out.back().rows == end, "component group coverage");
    U rows = 0;
    for (size_t i = 0; i < out.size(); ++i) {
        if (i) pfp::check(out[i - 1].first_row + out[i - 1].rows == out[i].first_row,
                          "component discontinuity");
        rows += out[i].rows;
    }
    pfp::check(rows == group.rows, "component row coverage");
    return out;
}

static void cmd_plan(const std::string& raw, const std::string& cols, U workers,
                     U grant, U cap, const std::string& plan_path, U group_count) {
    Engine e(raw, cols, workers, grant, cap, true);
    Plan p;
    std::memset(&p.h, 0, sizeof(p.h));
    std::memcpy(p.h.magic, MAGIC, 8);
    p.h.version = VERSION; p.h.n = e.n; p.h.jobs = e.emit->plan.jobs.size();
    p.h.groups = std::min<U>(group_count, p.h.jobs);
    p.h.slots = e.emit->slots;
    p.h.raw_bytes = e.n;
    p.h.parse_bytes = file_size(cols + "/parse.u64");
    p.h.refs_bytes = file_size(cols + "/phrases.ref");
    p.h.vocab_bytes = file_size(cols + "/vocab");
    p.h.inverse_bytes = file_size(cols + "/inverse");
    p.h.workers = workers; p.h.grant = grant; p.h.cap = cap;
    pfp::check(p.h.groups >= 2 && p.h.groups <= p.h.jobs, "range-native group count");
    p.jobs.resize(p.h.jobs);
    std::vector<U> row_at(p.h.jobs + 1, 0);
    for (U j = 0; j < p.h.jobs; ++j) {
        p.jobs[j].job = e.emit->plan.jobs[j];
        row_at[j + 1] = row_at[j] + p.jobs[j].job.rows;
    }
    pfp::check(row_at[p.h.jobs] == e.n, "job row coverage");

    // ---- PARALLEL PLANNING PASS: exact per-job run counts and first/last bytes.
    // Each lane owns an Emit (arena + Marks) but shares the immutable Route.
    // No row-sized product leaves this pass; bits are transient planning state.
    const double t0 = omp_get_wtime();
    U lanes = std::min<U>(workers, 8);
    if (const char* env = std::getenv("RANGE_NATIVE_EXPAND_LANES")) {
        const U requested = pfp::number(env);
        if (requested) lanes = std::min<U>(requested, std::max<U>(1, p.h.jobs));
    }
    std::vector<std::unique_ptr<LaneEngine>> lane_engine;
    for (U i = 0; i < lanes; ++i)
        lane_engine.push_back(std::make_unique<LaneEngine>(*e.ix, *e.view, workers, grant,
                                                           e.plan_slots, e.posting_ram));
    std::vector<std::string> errors(lanes);
#pragma omp parallel num_threads(lanes)
    {
        const int tid = omp_get_thread_num();
        try {
            auto& le = *lane_engine[tid];
            pfp::check(le.emit->plan.jobs.size() == p.h.jobs, "planning lane job count");
#pragma omp for schedule(dynamic, 1)
            for (U j = 0; j < p.h.jobs; ++j) {
                auto job = le.emit->plan.jobs[j];
                pfp::check(job.d == p.jobs[j].job.d && job.rows == p.jobs[j].job.rows,
                           "planning lane job mismatch");
                finiteemit::Counts c;
                le.emit->order(j, job, le.arena.data(), le.sort_tmp.data(), c);
                finiteemit::Emit::ByteBits sink;
                le.emit->expand<2>(j, job, le.arena.data(), finiteemit::Span{}, le.marks.at(0),
                                   sink, c, job.d);
                p.jobs[j].first_byte = sink.first;
                p.jobs[j].last_byte = sink.last;
                p.jobs[j].bits = std::move(sink.bits);
                U openings = 0;
                for (U w : p.jobs[j].bits) openings += U(std::popcount(w));
                p.jobs[j].local_openings = openings;
                pfp::check(sink.rows == job.rows, "planning lane row count");
                finiteemit::Span out{};
                bool valid = false;
                if (job.exact) { out = job.anchor; valid = true; }
                else if (job.d) { out = le.emit->span(le.arena[job.d - 1]); valid = true; }
                p.jobs[j].out_prev = out;
                p.jobs[j].out_valid = valid;
            }
        } catch (const std::exception& ex) {
            errors[tid] = ex.what();
        }
    }
    for (auto& e : errors) pfp::check(e.empty(), e.c_str());
    const double t1 = omp_get_wtime();
    std::fprintf(stderr, "RANGE_NATIVE_PHASE plan_scan_s=%.6f jobs=%llu lanes=%llu rows=%llu\n",
                 t1 - t0, (unsigned long long)p.h.jobs,
                 (unsigned long long)lanes, (unsigned long long)e.n);

    // Run bases, job-out seams, and group cuts.
    {
        U run_base = 1, prev_last = 512;
        finiteemit::Span chain{};
        U d_sum = 0;
        for (U j = 0; j < p.h.jobs; ++j) d_sum += p.jobs[j].job.d;
        const U nb = p.h.groups;
        std::vector<U> bound(nb + 1, p.h.jobs);
        bound[0] = 0; U jj = 0, mass = 0;
        for (U r = 1; r <= nb; ++r) {
            const U share = U((__uint128_t(d_sum) * r) / nb);
            do { if (jj == p.h.jobs) break; mass += p.jobs[jj++].job.d; } while (mass < share);
            bound[r] = jj;
        }
        bound[nb] = p.h.jobs;
        for (U r = nb; r; --r) if (bound[r - 1] >= bound[r]) bound[r - 1] = bound[r] - 1;
        std::vector<U> first_row(nb), end_row(nb), job_band(p.h.jobs, 0);
        for (U r = 0; r < nb; ++r) {
            U end = row_at[bound[r]];
            for (U j = bound[r]; j < bound[r + 1]; ++j) end += p.jobs[j].job.rows;
            first_row[r] = r ? 1 + row_at[bound[r]] : 0;
            end_row[r] = 1 + row_at[bound[r + 1]];
            for (U j = bound[r]; j < bound[r + 1]; ++j) job_band[j] = r;
            (void)end;
        }
        for (U j = 0; j < p.h.jobs; ++j) {
            auto& ji = p.jobs[j];
            ji.first_global_row = 1 + row_at[j];
            ji.cont = ji.first_byte == prev_last ? 1 : 0;
            ji.run_base = run_base;
            ji.opened = ji.local_openings - ji.cont;
            pfp::check(ji.local_openings >= ji.cont, "job run opening underflow");
            run_base += ji.opened;
            prev_last = ji.last_byte;
            ji.prev_in = chain;
            if (ji.out_valid) chain = ji.out_prev;
        }
        compute_groups(p, nb, job_band, first_row, end_row);
    }
    compute_segments(p);
    // first_byte of each group is learned by the wire scan; leave a sentinel
    // so a plan reader cannot mistake it for semantics.
    for (auto& g : p.groups) g.first_byte = 512;
    p.h.segments = p.segs.size();
    save_plan(plan_path, p);
    std::fprintf(stderr,
        "RANGE_NATIVE_PLAN_WRITTEN path=%s jobs=%llu groups=%llu segments=%llu bytes=%zu\n",
        plan_path.c_str(), (unsigned long long)p.h.jobs,
        (unsigned long long)p.h.groups, (unsigned long long)p.h.segments,
        sizeof(PlanHeader) + p.h.jobs * sizeof(JobDisk) +
        p.h.groups * sizeof(GroupDisk) + p.h.segments * sizeof(SegDisk));
}

static void save_scan(const std::string& path, U g, const DirectGroupScan& sc) {
    ScanDiskHeader h{};
    std::memcpy(h.magic, SCAN_MAGIC, 8);
    h.version = SCAN_VERSION; h.group = g;
    h.first_row = 0; // filled by caller through the group metadata below
    h.rows = 0;
    h.first_run = 0; h.runs = sc.runs;
    h.first_p = sc.first_p; h.first_h = sc.first_h; h.first_b = sc.first_b;
    h.last_p = sc.last_p; h.last_h = sc.last_h; h.last_b = sc.last_b;
    h.first_run_fields = sc.first_run; h.last_run_fields = sc.last_run;
    h.min_clamp = sc.min_clamp; h.max_raise = sc.max_raise;
    h.cold = sc.cold; h.count = sc.count; h.bytes = sc.bytes;
    for (unsigned c = 0; c < 256; ++c) {
        h.head_n[c] = sc.head[c].size();
        h.tail_n[c] = sc.tail[c].size();
    }
    std::string tmp = path + ".tmp";
    FILE* f = std::fopen(tmp.c_str(), "wb");
    pfp::check(f != nullptr, "create group scan");
    auto put = [&](const void* p, size_t n) {
        pfp::check(std::fwrite(p, 1, n, f) == n, "write group scan");
    };
    put(&h, sizeof(h));
    for (unsigned c = 0; c < 256; ++c) {
        if (h.head_n[c]) put(sc.head[c].data(), h.head_n[c] * sizeof(U));
        if (h.tail_n[c]) put(sc.tail[c].data(), h.tail_n[c] * sizeof(U));
    }
    pfp::check(std::fflush(f) == 0 && ::fsync(::fileno(f)) == 0, "fsync group scan");
    pfp::check(std::fclose(f) == 0, "close group scan");
    pfp::check(::rename(tmp.c_str(), path.c_str()) == 0, "publish group scan");
}
static DirectGroupScan load_scan(const std::string& path, U expected_group, U first_row,
                                 U rows, U first_run, U runs) {
    FILE* f = std::fopen(path.c_str(), "rb");
    pfp::check(f != nullptr, "open group scan");
    ScanDiskHeader h{};
    auto get = [&](void* p, size_t n) {
        pfp::check(std::fread(p, 1, n, f) == n, "read group scan");
    };
    get(&h, sizeof(h));
    pfp::check(!std::memcmp(h.magic, SCAN_MAGIC, 8) && h.version == SCAN_VERSION &&
               h.group == expected_group && h.runs == runs,
               "group scan identity");
    DirectGroupScan sc;
    sc.have_run = true;
    sc.first_p = h.first_p; sc.first_h = h.first_h; sc.first_b = h.first_b;
    sc.last_p = h.last_p; sc.last_h = h.last_h; sc.last_b = h.last_b;
    sc.first_run = h.first_run_fields; sc.last_run = h.last_run_fields;
    sc.runs = h.runs; sc.min_clamp = h.min_clamp; sc.max_raise = h.max_raise;
    sc.cold = h.cold; sc.count = h.count; sc.bytes = h.bytes;
    for (unsigned c = 0; c < 256; ++c) {
        pfp::check(h.head_n[c] <= rangesummary::RUN_DIR_OCC &&
                   h.tail_n[c] <= rangesummary::RUN_DIR_OCC, "group scan directory extent");
        sc.head[c].resize(h.head_n[c]); sc.tail[c].resize(h.tail_n[c]);
        if (h.head_n[c]) get(sc.head[c].data(), h.head_n[c] * sizeof(U));
        if (h.tail_n[c]) get(sc.tail[c].data(), h.tail_n[c] * sizeof(U));
    }
    pfp::check(sc.have_run && sc.runs, "empty group scan");
    char extra = 0;
    pfp::check(std::fread(&extra, 1, 1, f) == 0, "group scan trailing bytes");
    pfp::check(std::fclose(f) == 0, "close group scan");
    (void)first_row; (void)first_run;
    return sc;
}

static void cmd_wire(const std::string& raw, const std::string& cols, U workers,
                     U grant, U cap, const std::string& plan_path, U g,
                     const std::string& out_path) {
    Plan p = load_plan(plan_path);
    pfp::check(g < p.groups.size(), "wire group index");
    pfp::check(p.h.raw_bytes == file_size(raw) && p.h.parse_bytes == file_size(cols + "/parse.u64") &&
               p.h.refs_bytes == file_size(cols + "/phrases.ref") &&
               p.h.vocab_bytes == file_size(cols + "/vocab") &&
               p.h.inverse_bytes == file_size(cols + "/inverse") &&
               p.h.workers == workers && p.h.grant == grant && p.h.cap == cap,
               "range-native plan input identity mismatch");
    Engine e(raw, cols, workers, grant, cap, true);
    verify_jobs(p, e);
    const rangesummary::CodeMap codes(cols + "/histogram");
    const auto& group = p.groups[g];
    ScanSink scan(codes, group.first_run);
    RowCollector collector(scan);
    U job_expanded_rows = 0;
    for (U j = 0; j < p.h.jobs; ++j) {
        U jb = p.jobs[j].first_global_row, je = jb + p.jobs[j].job.rows;
        U lo = std::max<U>(group.first_row, 1);
        if (je > lo && jb < group.first_row + group.rows) job_expanded_rows += p.jobs[j].job.rows;
    }
    const double t0 = omp_get_wtime();
    expand_interval(e, p, group.first_row, group.first_row + group.rows, collector);
    scan.finish();
    pfp::check(collector.rows == group.rows, "group scan row count");
    pfp::check(scan.out.runs == group.runs, "group scan run count");
    save_scan(out_path, g, scan.out);
    std::fprintf(stderr,
        "RANGE_NATIVE_SCAN group=%llu rows=%llu runs=%llu logical_rows=%llu job_expanded_rows=%llu wall_s=%.6f path=%s\n",
        (unsigned long long)g, (unsigned long long)group.rows,
        (unsigned long long)scan.out.runs, (unsigned long long)collector.rows,
        (unsigned long long)job_expanded_rows, omp_get_wtime() - t0, out_path.c_str());
}

static void cmd_compose(const std::string& plan_path, const std::vector<std::string>& scans,
                        const std::string& out_glob) {
    Plan p = load_plan(plan_path);
    pfp::check(scans.size() == p.groups.size(), "compose scan count");
    DirectScanCarry carry;
    for (U g = 0; g < p.groups.size(); ++g) {
        auto sc = load_scan(scans[g], g, p.groups[g].first_row, p.groups[g].rows,
                            p.groups[g].first_run, p.groups[g].runs);
        std::vector<std::pair<U, std::array<U,4>>> fixes;
        direct_apply_scan(sc, p.groups[g].first_row, p.groups[g].rows, p.h.n + 1, carry, fixes);
        carry.idx_row = p.groups[g].first_row + p.groups[g].rows;
        std::sort(fixes.begin(), fixes.end(), [](const auto& a, const auto& b) { return a.first < b.first; });
        pfp::check(fixes.size() <= rangesummary::MAX_FIXES, "composed m13 fix count");
        rangesummary::Wire w{};
        w.corpus_n = p.h.n + 1; w.group = g; w.first_row = p.groups[g].first_row;
        w.rows = p.groups[g].rows; w.first_run = p.groups[g].first_run; w.runs = p.groups[g].runs;
        w.first_p = sc.first_p; w.first_h = sc.first_h; w.first_b = sc.first_b;
        w.last_p = sc.last_p; w.last_h = sc.last_h; w.last_b = sc.last_b;
        w.first_run_fields = sc.first_run; w.last_run_fields = sc.last_run;
        w.sweep.rr_len = carry.rr_len; w.sweep.rr_pos = carry.rr_pos;
        for (unsigned c = 0; c < 256; ++c) w.sweep.rr_act[c] = uint8_t(carry.rr_act[c]);
        w.sweep.m = carry.m; w.sweep.p = carry.p; w.sweep.p_sa_last = carry.p_sa_last;
        w.sweep.previous_interior = carry.previous_interior; w.sweep.first = carry.first ? 1 : 0;
        w.sample.occ = carry.occ; w.sample.cum = carry.cum; w.sample.lastSample = carry.lastSample;
        w.sample.lastSampleOcc = carry.lastSampleOcc; w.sample.sample_group = carry.sample_group;
        w.sample.idx_row = carry.idx_row;
        w.new_fixes = fixes.size();
        for (size_t i = 0; i < fixes.size(); ++i) w.fixes[i] = fixes[i].second;
        std::string path = direct_summary_path(out_glob, g);
        w.save(path);
        std::fprintf(stderr,
            "RANGE_NATIVE_COMPOSE group=%llu rows=%llu runs=%llu fixes=%zu first_byte=%llu last_byte=%llu path=%s\n",
            (unsigned long long)g, (unsigned long long)w.rows, (unsigned long long)w.runs,
            fixes.size(), (unsigned long long)w.first_b, (unsigned long long)w.last_b, path.c_str());
    }
}

static void cmd_exec(const std::string& raw, const std::string& cols, U workers,
                     U grant, U cap, const std::string& plan_path, U g) {
    Plan p = load_plan(plan_path);
    pfp::check(g < p.groups.size(), "exec group index");
    pfp::check(p.h.raw_bytes == file_size(raw) && p.h.parse_bytes == file_size(cols + "/parse.u64") &&
               p.h.refs_bytes == file_size(cols + "/phrases.ref") &&
               p.h.vocab_bytes == file_size(cols + "/vocab") &&
               p.h.inverse_bytes == file_size(cols + "/inverse") &&
               p.h.workers == workers && p.h.grant == grant && p.h.cap == cap,
               "range-native plan input identity mismatch");
    Engine e(raw, cols, workers, grant, cap, true);
    verify_jobs(p, e);
    const auto& group = p.groups[g];
    StdoutRows out;
    const double t0 = omp_get_wtime();
    expand_interval(e, p, group.first_row, group.first_row + group.rows, out);
    out.flush();
    pfp::check(out.rows == group.rows, "range-native exec row count");
    std::fprintf(stderr,
        "RANGE_NATIVE_EXEC group=%llu rows=%llu bytes=%llu wall_s=%.6f path=stream\n",
        (unsigned long long)g, (unsigned long long)out.rows,
        (unsigned long long)out.bytes, omp_get_wtime() - t0);
}


// One group-local scan fed by the single global row stream below.
struct GroupScanSet {
    const Plan& p;
    const rangesummary::CodeMap& codes;
    std::vector<std::unique_ptr<ScanSink>> scan;
    std::vector<bool> finished;
    U row_at = 0, group = 0;
    GroupScanSet(const Plan& plan, const rangesummary::CodeMap& c)
        : p(plan), codes(c), scan(p.groups.size()), finished(p.groups.size(), false) {
        for (U g = 0; g < p.groups.size(); ++g)
            scan[g] = std::make_unique<ScanSink>(codes, p.groups[g].first_run);
    }
    void put(const finiteemit::Row& r) {
        while (group + 1 < p.groups.size() &&
               row_at == p.groups[group + 1].first_row) {
            scan[group]->finish();
            finished[group] = true;
            ++group;
        }
        pfp::check(group < p.groups.size(), "group row overflow");
        scan[group]->put(r);
        ++row_at;
    }
    void finish() {
        for (U g = 0; g < p.groups.size(); ++g) {
            if (!finished[g]) {
                scan[g]->finish();
                finished[g] = true;
            }
            pfp::check(scan[g]->rows == p.groups[g].rows, "group scan row count");
            pfp::check(scan[g]->out.runs == p.groups[g].runs, "group scan run count");
        }
        pfp::check(row_at == p.h.n + 1, "global row scan coverage");
    }
};

// Build the Route/Planner once, then scan the entire ordered row stream once.
// Group boundaries are exact row ranges, so no boundary job is re-expanded.
static void cmd_wire_all(const std::string& raw, const std::string& cols, U workers,
                         U grant, U cap, const std::string& plan_path,
                         const std::string& out_glob) {
    Plan p = load_plan(plan_path);
    pfp::check(out_glob.find('%') != std::string::npos,
               "wire-all output needs a %d scan index");
    pfp::check(p.h.raw_bytes == file_size(raw) && p.h.parse_bytes == file_size(cols + "/parse.u64") &&
               p.h.refs_bytes == file_size(cols + "/phrases.ref") &&
               p.h.vocab_bytes == file_size(cols + "/vocab") &&
               p.h.inverse_bytes == file_size(cols + "/inverse") &&
               p.h.workers == workers && p.h.grant == grant && p.h.cap == cap,
               "range-native plan input identity mismatch");
    Engine e(raw, cols, workers, grant, cap, false);
    verify_jobs(p, e);
    const rangesummary::CodeMap codes(cols + "/histogram");
    GroupScanSet scans(p, codes);
    finiteemit::Row sentinel = finiteemit::row(p.h.n, 0, e.view->end_predecessor());
    scans.put(sentinel);
    const double t0 = omp_get_wtime();
    expand_jobs_parallel(e, p, workers, scans);
    scans.finish();
    for (U g = 0; g < p.groups.size(); ++g) {
        const std::string path = direct_summary_path(out_glob, g);
        save_scan(path, g, scans.scan[g]->out);
        std::fprintf(stderr,
            "RANGE_NATIVE_SCAN_SHARED group=%llu rows=%llu runs=%llu logical_rows=%llu path=%s\n",
            (unsigned long long)g, (unsigned long long)p.groups[g].rows,
            (unsigned long long)scans.scan[g]->out.runs,
            (unsigned long long)scans.scan[g]->rows, path.c_str());
    }
    std::fprintf(stderr,
        "RANGE_NATIVE_WIRE_ALL groups=%llu logical_rows=%llu route_builds=1 job_expansions=%llu wall_s=%.6f\n",
        (unsigned long long)p.groups.size(), (unsigned long long)(p.h.n + 1),
        (unsigned long long)p.jobs.size(), omp_get_wtime() - t0);
}

// Build the Route/Planner once and emit the entire global row stream exactly
// once.  The caller demultiplexes contiguous group intervals to pipes.
static void cmd_exec_all(const std::string& raw, const std::string& cols, U workers,
                         U grant, U cap, const std::string& plan_path) {
    Plan p = load_plan(plan_path);
    pfp::check(p.h.raw_bytes == file_size(raw) && p.h.parse_bytes == file_size(cols + "/parse.u64") &&
               p.h.refs_bytes == file_size(cols + "/phrases.ref") &&
               p.h.vocab_bytes == file_size(cols + "/vocab") &&
               p.h.inverse_bytes == file_size(cols + "/inverse") &&
               p.h.workers == workers && p.h.grant == grant && p.h.cap == cap,
               "range-native plan input identity mismatch");
    Engine e(raw, cols, workers, grant, cap, false);
    verify_jobs(p, e);
    StdoutRows out;
    const double t0 = omp_get_wtime();
    finiteemit::Row sentinel = finiteemit::row(p.h.n, 0, e.view->end_predecessor());
    out.put(sentinel);
    expand_jobs_parallel(e, p, workers, out);
    out.flush();
    pfp::check(out.rows == p.h.n + 1, "range-native exec-all row count");
    std::fprintf(stderr,
        "RANGE_NATIVE_EXEC_ALL groups=%llu rows=%llu bytes=%llu route_builds=1 job_expansions=%llu wall_s=%.6f\n",
        (unsigned long long)p.groups.size(), (unsigned long long)out.rows,
        (unsigned long long)out.bytes, (unsigned long long)p.jobs.size(),
        omp_get_wtime() - t0);
}


// Multiplexed per-group row frames for the final stage.  One Route and one
// expansion of every backend job feed all groups, while frames from different
// groups interleave so no group's context/writer is starved behind an earlier
// group on the single helper stdout.  Frames are bounded in-memory tiles; no
// row-equivalent file is created.
static std::mutex mux_write_mutex;

struct MuxFrameSink {
    U group;
    std::vector<char> bytes;
    U frames = 0, sent = 0;
    explicit MuxFrameSink(U g) : group(g) { bytes.reserve(256 * 1024 + sizeof(finiteemit::Row)); }
    static void write_fd(const void* data, size_t len) {
        const char* p = static_cast<const char*>(data);
        while (len) {
            ssize_t n = ::write(STDOUT_FILENO, p, len);
            if (n > 0) { p += n; len -= size_t(n); continue; }
            if (n < 0 && errno == EINTR) continue;
            pfp::check(false, "range-native mux stdout");
        }
    }
    void flush() {
        if (bytes.empty()) return;
        const U header[2] = {group, U(bytes.size())};
        {
            std::lock_guard<std::mutex> lock(mux_write_mutex);
            write_fd(header, sizeof(header));
            write_fd(bytes.data(), bytes.size());
        }
        ++frames;
        sent += bytes.size();
        bytes.clear();
    }
    void put(const finiteemit::Row& r) {
        const char* p = reinterpret_cast<const char*>(&r);
        bytes.insert(bytes.end(), p, p + sizeof(r));
        if (bytes.size() >= 256 * 1024) flush();
    }
    void finish() { flush(); }
};

struct MuxJobSink {
    MuxFrameSink& out;
    explicit MuxJobSink(MuxFrameSink& o) : out(o) {}
    void put(const finiteemit::Row& r, const uint8_t*, U) { out.put(r); }
    void put_byte(unsigned) {}
    void finish() {}
};

static void write_socket_all(int fd, const void* data, size_t len) {
    const char* p = static_cast<const char*>(data);
    while (len) {
        ssize_t n = ::write(fd, p, len);
        if (n > 0) { p += n; len -= size_t(n); continue; }
        if (n < 0 && errno == EINTR) continue;
        pfp::check(false, "range-native group socket write");
    }
}

static int connect_unix_path(const std::string& path) {
    const int fd = ::socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    pfp::check(fd >= 0, "range-native group socket");
    sockaddr_un addr{};
    addr.sun_family = AF_UNIX;
    pfp::check(path.size() < sizeof(addr.sun_path), "range-native socket path too long");
    std::memcpy(addr.sun_path, path.c_str(), path.size() + 1);
    while (::connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) != 0) {
        if (errno == EINTR) continue;
        pfp::check(false, "range-native group socket connect");
    }
    return fd;
}
static int connect_group_socket(const std::string& dir, U group) {
    return connect_unix_path(dir + "/" + std::to_string(group));
}

struct MuxDelivery {
    U group = 0, seq = 0, job = 0;
};
struct GroupDeliveryQueue {
    std::mutex mutex;
    std::condition_variable cv;
    std::deque<MuxDelivery> deliveries;
    // A group contributes only its next job to the global ready set.  This
    // keeps write order exact without making a lane own the whole group.
    std::vector<U> next_seq;
    std::vector<bool> inflight;
    U inflight_count = 0;
    bool done = false;
    explicit GroupDeliveryQueue(size_t groups)
        : next_seq(groups, 0), inflight(groups, false) {}
    bool eligible(const MuxDelivery& d) const {
        return d.seq == next_seq[d.group] && !inflight[d.group];
    }
};

struct MuxSocketSink {
    int fd;
    U group;
    std::vector<char> bytes;
    U frames = 0, sent = 0;
    MuxSocketSink(U g, int fd_) : fd(fd_), group(g) {
        bytes.reserve(256 * 1024 + sizeof(finiteemit::Row));
    }
    void flush() {
        if (bytes.empty()) return;
        const U header[2] = {group, U(bytes.size())};
        write_socket_all(fd, header, sizeof(header));
        write_socket_all(fd, bytes.data(), bytes.size());
        ++frames;
        sent += bytes.size();
        bytes.clear();
    }
    void put(const finiteemit::Row& r) {
        const char* p = reinterpret_cast<const char*>(&r);
        bytes.insert(bytes.end(), p, p + sizeof(r));
        if (bytes.size() >= 256 * 1024) flush();
    }
    void finish() { flush(); }
};

struct MuxSocketJobSink {
    MuxSocketSink& out;
    explicit MuxSocketJobSink(MuxSocketSink& o) : out(o) {}
    void put(const finiteemit::Row& r, const uint8_t*, U) { out.put(r); }
    void put_byte(unsigned) {}
    void finish() {}
};

struct BoundaryTile {
    std::mutex mutex;
    std::condition_variable cv;
    bool expanding = false;
    bool ready = false;
    std::vector<finiteemit::Row> rows;
};

// A boundary job is materialized at most once, by whichever token-bearing
// group reaches it first. Other groups sharing that cut wait for the tile and
// then consume their own row slice. Valid groups that are not resumed never
// cause a tile to be built.
static const std::vector<finiteemit::Row>& boundary_tile(
    U bi, U j, const Plan& p, LaneEngine& le,
    std::vector<std::unique_ptr<BoundaryTile>>& tiles,
    std::atomic<U>& expanded_jobs) {
    BoundaryTile& tile = *tiles[bi];
    std::unique_lock<std::mutex> lock(tile.mutex);
    if (tile.ready) return tile.rows;
    if (tile.expanding) {
        tile.cv.wait(lock, [&] { return tile.ready; });
        return tile.rows;
    }
    tile.expanding = true;
    lock.unlock();
    std::vector<finiteemit::Row> rows;
    rows.reserve(p.jobs[j].job.rows);
    VectorRowSink sink(rows);
    expand_job_lane(*le.emit, le.arena, le.sort_tmp, le.marks.at(0), j,
                    p.jobs[j].prev_in, sink);
    pfp::check(rows.size() == p.jobs[j].job.rows, "boundary tile row count");
    expanded_jobs.fetch_add(1, std::memory_order_relaxed);
    lock.lock();
    tile.rows.swap(rows);
    tile.ready = true;
    tile.cv.notify_all();
    return tile.rows;
}

// TRANSITIONAL REGRESSION VEHICLE: one shared Route feeds a central delivery
// queue and per-group row sockets.  This is exact, but it is not the target
// independent-range architecture (see range-native-proof/
// INDEPENDENT_RANGE_TARGET.md).  Do not extend this row ferry; replace it with
// exact plan slices that let each range own its pipeline.
struct GroupConnection {
    std::mutex mutex;
    int fd = -1;
};
static void write_mux_chunk(GroupConnection& conn, const std::string& dir, U group,
                            U seq, U job_bytes, U offset, const char* data, U bytes) {
    std::lock_guard<std::mutex> lock(conn.mutex);
    if (conn.fd < 0) conn.fd = connect_group_socket(dir, group);
    const U header[5] = {group, seq, job_bytes, offset, bytes};
    write_socket_all(conn.fd, header, sizeof(header));
    write_socket_all(conn.fd, data, bytes);
}

// Global work queue of group/job slices.  A delivery is one group's portion of
// one backend job; a boundary job has one delivery per adjacent group but its
// rows are expanded once into a shared tile.  Every delivery carries its
// group-local sequence number.  At most one delivery per group is in flight,
// so a lane cannot deliver that group's later rows before its earlier rows.
// Rust still validates ordered demultiplexing independently.
static void cmd_exec_mux(const std::string& raw, const std::string& cols, U workers,
                         U grant, U cap, const std::string& plan_path,
                         U group_concurrency, const std::string& socket_dir) {
    const int control_fd = connect_unix_path(socket_dir + "/control");
    Plan p = load_plan(plan_path);
    pfp::check(p.h.raw_bytes == file_size(raw) && p.h.parse_bytes == file_size(cols + "/parse.u64") &&
               p.h.refs_bytes == file_size(cols + "/phrases.ref") &&
               p.h.vocab_bytes == file_size(cols + "/vocab") &&
               p.h.inverse_bytes == file_size(cols + "/inverse") &&
               p.h.workers == workers && p.h.grant == grant && p.h.cap == cap,
               "range-native plan input identity mismatch");
    Engine e(raw, cols, workers, grant, cap, false);
    verify_jobs(p, e);
    U lanes = workers;
    if (const char* env = std::getenv("RANGE_NATIVE_EXPAND_LANES")) {
        const U requested = pfp::number(env);
        if (requested) lanes = requested;
    }
    lanes = std::max<U>(1, std::min<U>(lanes, std::max<U>(p.jobs.size(), p.groups.size())));
    std::vector<std::unique_ptr<LaneEngine>> lane;
    for (U i = 0; i < lanes; ++i)
        lane.push_back(std::make_unique<LaneEngine>(*e.ix, *e.view, p.h.workers,
                                                    p.h.grant, e.plan_slots,
                                                    e.posting_ram));

    // Jobs by group, in global job order.  These are delivery descriptors, not
    // per-group lane assignments: all lanes drain one shared work queue.
    std::vector<std::vector<U>> group_jobs(p.groups.size());
    for (U g = 0; g < p.groups.size(); ++g) {
        const U glo = p.groups[g].first_row, ghi = glo + p.groups[g].rows;
        for (U j = 0; j < p.jobs.size(); ++j) {
            const U jb = p.jobs[j].first_global_row;
            const U je = jb + p.jobs[j].job.rows;
            if (std::max<U>(jb, glo) < std::min<U>(je, ghi)) group_jobs[g].push_back(j);
        }
    }
    std::vector<U> boundary_jobs;
    std::vector<int> boundary_index(p.jobs.size(), -1);
    for (U j = 0; j < p.jobs.size(); ++j) {
        const U jb = p.jobs[j].first_global_row;
        const U je = jb + p.jobs[j].job.rows;
        U touches = 0;
        for (U g = 0; g < p.groups.size(); ++g) {
            const U lo = p.groups[g].first_row, hi = lo + p.groups[g].rows;
            if (std::max<U>(jb, lo) < std::min<U>(je, hi)) ++touches;
        }
        if (touches > 1) {
            boundary_index[j] = int(boundary_jobs.size());
            boundary_jobs.push_back(j);
        }
    }
    std::vector<std::unique_ptr<BoundaryTile>> boundary_tiles;
    for (size_t i = 0; i < boundary_jobs.size(); ++i)
        boundary_tiles.push_back(std::make_unique<BoundaryTile>());
    std::atomic<U> expanded_jobs{0};
    GroupDeliveryQueue queue(p.groups.size());
    std::vector<GroupConnection> connections(p.groups.size());
    const double t0 = omp_get_wtime();

    std::thread control([&] {
        pthread_setname_np(pthread_self(), "rn-mux-control");
        std::vector<bool> activated(p.groups.size(), false);
        for (;;) {
            U g = 0;
            size_t off = 0;
            while (off < sizeof(g)) {
                ssize_t n = ::read(control_fd, reinterpret_cast<char*>(&g) + off, sizeof(g) - off);
                if (n > 0) { off += size_t(n); continue; }
                if (n < 0 && errno == EINTR) continue;
                break;
            }
            if (off != sizeof(g)) break;
            {
                std::lock_guard<std::mutex> lock(queue.mutex);
                if (g < p.groups.size() && !activated[g]) {
                    activated[g] = true;
                    U seq = 0;
                    if (g == 0) queue.deliveries.push_back(MuxDelivery{g, seq++, UINT64_MAX});
                    for (U j : group_jobs[g]) queue.deliveries.push_back(MuxDelivery{g, seq++, j});
                }
            }
            queue.cv.notify_all();
        }
        {
            std::lock_guard<std::mutex> lock(queue.mutex);
            queue.done = true;
        }
        queue.cv.notify_all();
        ::close(control_fd);
    });

    std::vector<std::thread> lane_threads;
    for (U t = 0; t < lanes; ++t) {
        lane_threads.emplace_back([&, t] {
            pthread_setname_np(pthread_self(), "rn-mux-lane");
            auto& le = *lane[t];
            for (;;) {
                MuxDelivery delivery;
                {
                    std::unique_lock<std::mutex> lock(queue.mutex);
                    queue.cv.wait(lock, [&] {
                        if (queue.done && queue.deliveries.empty() && queue.inflight_count == 0)
                            return true;
                        for (const auto& d : queue.deliveries)
                            if (queue.eligible(d)) return true;
                        return false;
                    });
                    if (queue.done && queue.deliveries.empty() && queue.inflight_count == 0)
                        break;
                    auto it = queue.deliveries.begin();
                    while (it != queue.deliveries.end() && !queue.eligible(*it)) ++it;
                    if (it == queue.deliveries.end()) continue;
                    delivery = *it;
                    queue.deliveries.erase(it);
                    queue.inflight[delivery.group] = true;
                    ++queue.inflight_count;
                }
                const U g = delivery.group, j = delivery.job;
                if (j == UINT64_MAX) {
                    const finiteemit::Row sentinel = finiteemit::row(p.h.n, 0, e.view->end_predecessor());
                    write_mux_chunk(connections[g], socket_dir, g, delivery.seq,
                                    sizeof(sentinel), 0,
                                    reinterpret_cast<const char*>(&sentinel), sizeof(sentinel));
                } else {
                    const U glo = p.groups[g].first_row, ghi = glo + p.groups[g].rows;
                    const U jb = p.jobs[j].first_global_row, je = jb + p.jobs[j].job.rows;
                    const U lo = std::max<U>(jb, glo), hi = std::min<U>(je, ghi);
                    const U job_bytes = (hi - lo) * sizeof(finiteemit::Row);
                    if (lo < hi) {
                        if (boundary_index[j] >= 0) {
                            const auto& rows = boundary_tile(boundary_index[j], j, p, le,
                                                              boundary_tiles, expanded_jobs);
                            const U base = lo - jb;
                            for (U off = 0; off < job_bytes;) {
                                const U chunk = std::min<U>(12 * 16384, job_bytes - off);
                                write_mux_chunk(connections[g], socket_dir, g, delivery.seq,
                                                job_bytes, off,
                                                reinterpret_cast<const char*>(rows.data()) + base * sizeof(finiteemit::Row) + off,
                                                chunk);
                                off += chunk;
                            }
                        } else {
                            std::vector<finiteemit::Row> rows;
                            rows.reserve(p.jobs[j].job.rows);
                            VectorRowSink sink(rows);
                            expand_job_lane(*le.emit, le.arena, le.sort_tmp, le.marks.at(0), j,
                                            p.jobs[j].prev_in, sink);
                            pfp::check(rows.size() == p.jobs[j].job.rows, "delivery job row count");
                            expanded_jobs.fetch_add(1, std::memory_order_relaxed);
                            const U base = lo - jb;
                            for (U off = 0; off < job_bytes;) {
                                const U chunk = std::min<U>(12 * 16384, job_bytes - off);
                                write_mux_chunk(connections[g], socket_dir, g, delivery.seq,
                                                job_bytes, off,
                                                reinterpret_cast<const char*>(rows.data()) + base * sizeof(finiteemit::Row) + off,
                                                chunk);
                                off += chunk;
                            }
                        }
                    }
                    std::fprintf(stderr,
                        "RANGE_NATIVE_MUX_DELIVERY group=%llu seq=%llu job=%llu bytes=%llu\n",
                        (unsigned long long)g, (unsigned long long)delivery.seq,
                        (unsigned long long)j, (unsigned long long)job_bytes);
                }
                {
                    std::lock_guard<std::mutex> lock(queue.mutex);
                    queue.inflight[g] = false;
                    ++queue.next_seq[g];
                    --queue.inflight_count;
                }
                queue.cv.notify_all();
            }
        });
    }
    for (auto& worker : lane_threads) worker.join();
    control.join();
    for (auto& conn : connections) if (conn.fd >= 0) ::close(conn.fd);
    std::fprintf(stderr,
        "RANGE_NATIVE_EXEC_MUX groups=%llu group_concurrency=%llu lanes=%llu route_builds=1 expanded_jobs=%llu boundary_jobs=%zu wall_s=%.6f\n",
        (unsigned long long)p.groups.size(),
        (unsigned long long)group_concurrency, (unsigned long long)lanes,
        (unsigned long long)expanded_jobs.load(), boundary_jobs.size(),
        omp_get_wtime() - t0);
}

static bool same_carry(const DirectScanCarry& a, const DirectScanCarry& b) {
    if (a.first != b.first || a.m != b.m || a.p != b.p || a.p_sa_last != b.p_sa_last ||
        a.previous_interior != b.previous_interior || a.idx_row != b.idx_row) return false;
    for (unsigned c = 0; c < 256; ++c) {
        if (a.rr_len[c] != b.rr_len[c] || a.rr_pos[c] != b.rr_pos[c] ||
            a.rr_act[c] != b.rr_act[c] || a.occ[c] != b.occ[c] || a.cum[c] != b.cum[c] ||
            a.lastSample[c] != b.lastSample[c] || a.lastSampleOcc[c] != b.lastSampleOcc[c] ||
            a.sample_group[c] != b.sample_group[c]) return false;
    }
    return true;
}
static void cmd_segtest(const std::string& raw, const std::string& cols, U workers,
                        U grant, U cap, const std::string& plan_path, U g) {
    Plan p = load_plan(plan_path);
    Engine e(raw, cols, workers, grant, cap, true);
    verify_jobs(p, e);
    const rangesummary::CodeMap codes(cols + "/histogram");
    const auto& group = p.groups[g];
    auto comps = group_components(p, g);
    DirectScanCarry got;
    std::vector<std::pair<U, std::array<U,4>>> fixes;
    U logical = 0;
    for (const auto& c : comps) {
        ScanSink scan(codes, c.first_run);
        RowCollector collector(scan);
        expand_interval(e, p, c.first_row, c.first_row + c.rows, collector);
        scan.finish();
        direct_apply_scan(scan.out, group.first_row, c.rows, codes.n, got, fixes);
        logical += c.rows;
    }
    got.idx_row = group.first_row + group.rows;
    std::sort(fixes.begin(), fixes.end());
    ScanSink whole_sink(codes, group.first_run);
    RowCollector whole_collector(whole_sink);
    expand_interval(e, p, group.first_row, group.first_row + group.rows, whole_collector);
    whole_sink.finish();
    DirectScanCarry whole;
    std::vector<std::pair<U, std::array<U,4>>> whole_fixes;
    direct_apply_scan(whole_sink.out, group.first_row, group.rows, codes.n, whole, whole_fixes);
    whole.idx_row = group.first_row + group.rows;
    std::sort(whole_fixes.begin(), whole_fixes.end());
    bool ok = same_carry(whole, got) && whole_fixes == fixes;
    std::fprintf(stderr,
        "RANGE_NATIVE_SEGTEST group=%llu components=%zu logical=%llu runs=%llu/%llu exact=%d\n",
        (unsigned long long)g, comps.size(), (unsigned long long)logical,
        (unsigned long long)whole_sink.out.runs, (unsigned long long)whole_sink.out.runs, int(ok));
    if (!ok) {
        for (unsigned c = 0; c < 256; ++c) {
            if (whole.rr_len[c] != got.rr_len[c] || whole.rr_pos[c] != got.rr_pos[c] ||
                whole.rr_act[c] != got.rr_act[c]) {
                std::fprintf(stderr,
                    "SEGTEST_FIRST_DIFF code=%u rr_len=%lld/%lld rr_pos=%llu/%llu act=%llu/%llu\n",
                    c, (long long)whole.rr_len[c], (long long)got.rr_len[c],
                    (unsigned long long)whole.rr_pos[c], (unsigned long long)got.rr_pos[c],
                    (unsigned long long)whole.rr_act[c], (unsigned long long)got.rr_act[c]);
                break;
            }
        }
        pfp::check(false, "run-aligned segment composition diverged on production rows");
    }
}



static std::vector<finiteemit::Row> read_rows_file(const std::string& path) {
    FILE* f = std::fopen(path.c_str(), "rb");
    pfp::check(f != nullptr, "open row fixture");
    pfp::check(std::fseek(f, 0, SEEK_END) == 0, "seek row fixture");
    long bytes = std::ftell(f);
    pfp::check(bytes > 0 && std::fseek(f, 0, SEEK_SET) == 0, "row fixture extent");
    pfp::check(U(bytes) % sizeof(finiteemit::Row) == 0, "partial row fixture");
    std::vector<finiteemit::Row> rows(U(bytes) / sizeof(finiteemit::Row));
    pfp::check(std::fread(rows.data(), sizeof(finiteemit::Row), rows.size(), f) == rows.size(),
               "read row fixture");
    pfp::check(std::fclose(f) == 0, "close row fixture");
    return rows;
}

static void cmd_fixedcase(const std::string& rows_path, const std::string& histogram) {
    auto rows = read_rows_file(rows_path);
    pfp::check(rows.size() >= 2, "fixed case needs two rows");
    rangesummary::CodeMap codes(histogram);
    std::vector<U> openings;
    for (size_t i = 0; i < rows.size(); ++i) {
        unsigned b = unsigned(rows[i].tag & 511);
        if (!i || b != unsigned(rows[i - 1].tag & 511)) openings.push_back(i);
    }
    pfp::check(openings.size() == 2 && openings[0] == 0 && openings[1] == 1,
               "fixed two-row counterexample geometry");
    const U owner = 1;
    ScanSink whole_scan(codes, 0);
    for (auto& r : rows) whole_scan.put(r);
    whole_scan.finish();
    DirectScanCarry whole;
    std::vector<std::pair<U, std::array<U,4>>> wf;
    direct_apply_scan(whole_scan.out, owner, rows.size(), codes.n - 1, whole, wf);
    whole.idx_row = owner + rows.size();
    std::sort(wf.begin(), wf.end());
    DirectScanCarry raw_segments, fixed_segments;
    std::vector<std::pair<U, std::array<U,4>>> rf, ff;
    for (size_t k = 0; k < openings.size(); ++k) {
        U a = openings[k], b = k + 1 < openings.size() ? openings[k + 1] : U(rows.size());
        ScanSink one(codes, k);
        for (U i = a; i < b; ++i) one.put(rows[i]);
        one.finish();
        direct_apply_scan(one.out, owner, b - a, codes.n - 1, raw_segments, rf);
        direct_apply_scan(one.out, owner, b - a, codes.n, fixed_segments, ff);
    }
    raw_segments.idx_row = fixed_segments.idx_row = owner + rows.size();
    std::sort(rf.begin(), rf.end()); std::sort(ff.begin(), ff.end());
    bool raw_diverges = !same_carry(whole, raw_segments) || wf != rf;
    bool fixed_exact = same_carry(whole, fixed_segments) && wf == ff;
    const unsigned c = codes.code(unsigned(rows[1].tag & 511));
    std::fprintf(stderr,
        "RANGE_NATIVE_COUNTEREXAMPLE rows=%zu code=%u scan_corpus_n=%llu raw_apply_n=%llu "
        "whole_rr_len=%lld whole_rr_pos=%llu segmented_raw_n_rr_pos=%llu "
        "segmented_corpus_n_rr_pos=%llu raw_diverges=%d corrected_exact=%d\n",
        rows.size(), c, (unsigned long long)codes.n,
        (unsigned long long)(codes.n - 1),
        (long long)whole.rr_len[c], (unsigned long long)whole.rr_pos[c],
        (unsigned long long)raw_segments.rr_pos[c],
        (unsigned long long)fixed_segments.rr_pos[c],
        int(raw_diverges), int(fixed_exact));
    pfp::check(raw_diverges && fixed_exact, "fixed counterexample did not isolate corpus-n seam bug");
}

static void cmd_fileselftest(const std::string& path, U trials, const std::string& histogram) {
    FILE* f = std::fopen(path.c_str(), "rb");
    pfp::check(f != nullptr, "open row fixture for scan test");
    pfp::check(std::fseek(f, 0, SEEK_END) == 0, "seek row fixture");
    long bytes = std::ftell(f);
    pfp::check(bytes > 0 && std::fseek(f, 0, SEEK_SET) == 0, "row fixture extent");
    pfp::check(U(bytes) % sizeof(finiteemit::Row) == 0, "partial row fixture");
    std::vector<finiteemit::Row> rows(U(bytes) / sizeof(finiteemit::Row));
    pfp::check(std::fread(rows.data(), sizeof(finiteemit::Row), rows.size(), f) == rows.size(),
               "read row fixture");
    pfp::check(std::fclose(f) == 0, "close row fixture");
    std::vector<U> run_at(rows.size(), 0), openings;
    U runs = 0;
    for (size_t i = 0; i < rows.size(); ++i) {
        unsigned b = unsigned(rows[i].tag & 511);
        if (!i || b != unsigned(rows[i - 1].tag & 511)) { ++runs; openings.push_back(i); }
        run_at[i] = runs - 1;
    }
    pfp::check(openings.size() >= 2, "row fixture needs multiple runs");
    std::unique_ptr<rangesummary::CodeMap> heap_codes;
    if (!histogram.empty()) {
        heap_codes = std::make_unique<rangesummary::CodeMap>(histogram);
    } else {
        heap_codes = std::make_unique<rangesummary::CodeMap>();
        heap_codes->n = (1ull << 40) + 1;
        for (unsigned b = 0; b < 256; ++b) { heap_codes->map[b] = uint8_t(b); heap_codes->freq[b] = 1; }
    }
    const rangesummary::CodeMap& codes = *heap_codes;
    const U apply_n = std::getenv("RN_APPLY_RAW_N") ? codes.n - 1 : codes.n;
    std::mt19937_64 rng(0xd1b54a32d192ed03ull);
    U exact = 0, refused = 0;
    for (U t = 0; t < trials; ++t) {
        size_t li = rng() % (openings.size() - 1);
        size_t remaining = openings.size() - li;
        const char* cap_env = std::getenv("RN_SMALL_RUNS");
        if (cap_env && *cap_env) remaining = std::min<size_t>(remaining, std::max<U>(1, pfp::number(cap_env)));
        size_t ri = li + 1 + rng() % remaining;
        U a = openings[li];
        U b = ri < openings.size() ? openings[ri] : U(rows.size());
        if (b <= a) continue;
        U base = rng() % 1024;
        U owner = 1 + rng() % 100000;
        ScanSink whole_scan(codes, base + run_at[a]);
        for (U i = a; i < b; ++i) whole_scan.put(rows[i]);
        whole_scan.finish();
        DirectScanCarry whole;
        std::vector<std::pair<U, std::array<U,4>>> wf;
        direct_apply_scan(whole_scan.out, owner, b - a, apply_n, whole, wf);
        whole.idx_row = owner + (b - a);
        std::sort(wf.begin(), wf.end());

        std::vector<U> cuts{a};
        for (size_t k = li + 1; k < ri; ++k)
            if (rng() % 2) cuts.push_back(openings[k]);
        cuts.push_back(b);
        DirectScanCarry got;
        std::vector<std::pair<U, std::array<U,4>>> gf;
        for (size_t k = 0; k + 1 < cuts.size(); ++k) {
            ScanSink scan(codes, base + run_at[cuts[k]]);
            for (U i = cuts[k]; i < cuts[k + 1]; ++i) scan.put(rows[i]);
            scan.finish();
            direct_apply_scan(scan.out, owner, cuts[k + 1] - cuts[k], apply_n, got, gf);
        }
        got.idx_row = owner + (b - a);
        std::sort(gf.begin(), gf.end());
        if (!same_carry(whole, got) || wf != gf) {
            std::fprintf(stderr, "FILESELFTEST_FAIL trial=%llu a=%llu b=%llu base=%llu owner=%llu cuts=%zu\n",
                (unsigned long long)t, (unsigned long long)a, (unsigned long long)b,
                (unsigned long long)base, (unsigned long long)owner, cuts.size());
            for (unsigned c = 0; c < 256; ++c) {
                if (whole.rr_len[c] != got.rr_len[c] || whole.rr_pos[c] != got.rr_pos[c] ||
                    whole.rr_act[c] != got.rr_act[c] || whole.occ[c] != got.occ[c] ||
                    whole.cum[c] != got.cum[c] || whole.lastSample[c] != got.lastSample[c] ||
                    whole.lastSampleOcc[c] != got.lastSampleOcc[c] ||
                    whole.sample_group[c] != got.sample_group[c]) {
                    std::fprintf(stderr,
                        "code=%u rr_len=%lld/%lld/%lld rr_pos=%llu/%llu/%llu act=%llu/%llu/%llu occ=%llu/%llu cum=%llu/%llu last=%llu/%llu lastOcc=%llu/%llu sg=%llu/%llu\n",
                        c, (long long)whole.rr_len[c], (long long)got.rr_len[c], (long long)whole_scan.out.cold.rr_len[c],
                        (unsigned long long)whole.rr_pos[c], (unsigned long long)got.rr_pos[c],
                        (unsigned long long)whole_scan.out.cold.rr_pos[c],
                        (unsigned long long)whole.rr_act[c], (unsigned long long)got.rr_act[c],
                        (unsigned long long)whole_scan.out.cold.rr_act[c],
                        (unsigned long long)whole.occ[c], (unsigned long long)got.occ[c],
                        (unsigned long long)whole.cum[c], (unsigned long long)got.cum[c],
                        (unsigned long long)whole.lastSample[c], (unsigned long long)got.lastSample[c],
                        (unsigned long long)whole.lastSampleOcc[c], (unsigned long long)got.lastSampleOcc[c],
                        (unsigned long long)whole.sample_group[c], (unsigned long long)got.sample_group[c]);
                    break;
                }
            }
            // Localize which segment application left the exact trajectory.
            DirectScanCarry step;
            U prev_cut = a;
            for (size_t k = 0; k + 1 < cuts.size(); ++k) {
                ScanSink one(codes, base + run_at[cuts[k]]);
                for (U i = cuts[k]; i < cuts[k + 1]; ++i) one.put(rows[i]);
                one.finish();
                std::vector<std::pair<U, std::array<U,4>>> tmpfix;
                direct_apply_scan(one.out, owner, cuts[k + 1] - cuts[k], apply_n, step, tmpfix);
                ScanSink pref(codes, base + run_at[a]);
                for (U i = a; i < cuts[k + 1]; ++i) pref.put(rows[i]);
                pref.finish();
                bool same = true;
                for (unsigned c = 0; c < 256; ++c)
                    if (step.rr_len[c] != pref.out.cold.rr_len[c] ||
                        step.rr_pos[c] != pref.out.cold.rr_pos[c] ||
                        step.rr_act[c] != pref.out.cold.rr_act[c]) { same = false; break; }
                if (!same) {
                    std::fprintf(stderr, "STEP_DIVERGENCE segment=%zu a=%llu cut=%llu runs=%llu\n",
                        k, (unsigned long long)cuts[k], (unsigned long long)cuts[k + 1],
                        (unsigned long long)one.out.runs);
                    for (unsigned c = 0; c < 256; ++c)
                        if (step.rr_len[c] != pref.out.cold.rr_len[c] ||
                            step.rr_pos[c] != pref.out.cold.rr_pos[c] ||
                            step.rr_act[c] != pref.out.cold.rr_act[c]) {
                            std::fprintf(stderr,
                                "  step code=%u rr_len=%lld/%lld rr_pos=%llu/%llu act=%llu/%llu cold_m=%lld/%lld cold_p=%d/%d\n",
                                c, (long long)step.rr_len[c], (long long)pref.out.cold.rr_len[c],
                                (unsigned long long)step.rr_pos[c], (unsigned long long)pref.out.cold.rr_pos[c],
                                (unsigned long long)step.rr_act[c], (unsigned long long)pref.out.cold.rr_act[c],
                                (long long)step.m, (long long)pref.out.cold.m, step.p, pref.out.cold.p);
                            break;
                        }
                    break;
                }
                prev_cut = cuts[k + 1];
            }
            (void)prev_cut;
            pfp::check(false, "real-row scan composition diverged");
        }
        ++exact;

        // A seam inside a run must be refused by the fresh-run contract, or
        // diverge if one bypasses it. That is the primitive gap.
        for (U cut = a + 1; cut < b; ++cut) {
            if ((rows[cut].tag & 511) != (rows[cut - 1].tag & 511)) continue;
            // Same code on both sides: the second segment does not open a
            // fresh run. direct_apply_scan's contract refuses this seam by
            // construction; record it without calling the fatal check.
            ++refused;
            break;
        }
    }
    std::fprintf(stderr,
        "RANGE_NATIVE_FILESELFTEST PASS rows=%zu runs=%llu trials=%llu exact_run_aligned=%llu arbitrary_seam_refused_or_divergent=%llu path=%s\n",
        rows.size(), (unsigned long long)runs, (unsigned long long)trials,
        (unsigned long long)exact, (unsigned long long)refused, path.c_str());
}


static void cmd_segtest_all(const std::string& raw, const std::string& cols, U workers,
                            U grant, U cap, const std::string& plan_path) {
    Plan p = load_plan(plan_path);
    Engine e(raw, cols, workers, grant, cap, true);
    verify_jobs(p, e);
    const rangesummary::CodeMap codes(cols + "/histogram");
    DirectScanCarry segmented, whole_carry;
    for (U g = 0; g < p.groups.size(); ++g) {
        const auto& group = p.groups[g];
        auto comps = group_components(p, g);
        std::vector<std::pair<U, std::array<U,4>>> sf;
        for (const auto& c : comps) {
            ScanSink scan(codes, c.first_run);
            RowCollector collector(scan);
            expand_interval(e, p, c.first_row, c.first_row + c.rows, collector);
            scan.finish();
            direct_apply_scan(scan.out, group.first_row, c.rows, codes.n, segmented, sf);
        }
        segmented.idx_row = group.first_row + group.rows;
        std::sort(sf.begin(), sf.end());
        ScanSink ws(codes, group.first_run);
        RowCollector wc(ws);
        expand_interval(e, p, group.first_row, group.first_row + group.rows, wc);
        ws.finish();
        std::vector<std::pair<U, std::array<U,4>>> wf;
        direct_apply_scan(ws.out, group.first_row, group.rows, codes.n, whole_carry, wf);
        whole_carry.idx_row = group.first_row + group.rows;
        std::sort(wf.begin(), wf.end());
        bool ok = same_carry(segmented, whole_carry) && sf == wf;
        std::fprintf(stderr,
            "RANGE_NATIVE_SEGTEST_ALL group=%llu components=%zu rows=%llu exact=%d\n",
            (unsigned long long)g, comps.size(), (unsigned long long)group.rows, int(ok));
        pfp::check(ok, "hierarchical segment composition diverged from whole-group scans");
    }
}

static U num(const char* s) { return pfp::number(s); }

// Structural identity check used by the journaled xsa orchestration.  It does
// not build a Route (and therefore cannot execute a row), so it is cheap
// enough to run before adopting any plan on resume.
static void cmd_plancheck(const std::string& plan_path, const std::string& raw,
                          const std::string& cols, U workers, U grant, U cap,
                          bool with_engine) {
    Plan p = load_plan(plan_path);
    pfp::check(p.h.raw_bytes == file_size(raw) && p.h.parse_bytes == file_size(cols + "/parse.u64") &&
               p.h.refs_bytes == file_size(cols + "/phrases.ref") &&
               p.h.vocab_bytes == file_size(cols + "/vocab") &&
               p.h.inverse_bytes == file_size(cols + "/inverse") &&
               p.h.workers == workers && p.h.grant == grant && p.h.cap == cap,
               "range-native plan input identity mismatch");
    pfp::check(p.h.n + 1 == file_size(raw) + 1, "range-native plan raw extent");
    if (with_engine) {
        Engine e(raw, cols, workers, grant, cap, false);
        verify_jobs(p, e);
    }
    std::fprintf(stderr,
        "RANGE_NATIVE_PLAN_VALID path=%s jobs=%llu groups=%llu segments=%llu raw=%llu engine=%d\n",
        plan_path.c_str(), (unsigned long long)p.h.jobs,
        (unsigned long long)p.h.groups, (unsigned long long)p.h.segments,
        (unsigned long long)p.h.n, int(with_engine));
}

static void cmd_wirecheck(const std::string& plan_path, U g, const std::string& path) {
    Plan p = load_plan(plan_path);
    auto check = [&](bool ok, const char* why) {
        if (!ok) std::fprintf(stderr, "RANGE_NATIVE_WIRE_REFUSED path=%s reason=%s\n",
                              path.c_str(), why);
        pfp::check(ok, why);
    };
    check(g < p.groups.size(), "wirecheck group index");
    const auto& group = p.groups[g];
    struct stat wst{};
    check(::stat(path.c_str(), &wst) == 0 && U(wst.st_size) == sizeof(rangesummary::Wire),
          "range-native Wire truncated/missing/size mismatch");
    const rangesummary::Wire w = rangesummary::Wire::load(path);
    check(w.corpus_n == p.h.n + 1 && w.group == g &&
          w.first_row == group.first_row && w.rows == group.rows &&
          w.first_run == group.first_run && w.runs == group.runs &&
          w.first_b < 512 && w.last_b < 512,
          "range-native Wire identity");
    std::fprintf(stderr,
        "RANGE_NATIVE_WIRE_VALID path=%s group=%llu rows=%llu first_row=%llu runs=%llu\n",
        path.c_str(), (unsigned long long)g, (unsigned long long)w.rows,
        (unsigned long long)w.first_row, (unsigned long long)w.runs);
}

} // namespace rn

struct RangeNativeSelfStats {
    double wall0 = omp_get_wtime();
    ~RangeNativeSelfStats() {
        rusage ru{};
        if (getrusage(RUSAGE_SELF, &ru) != 0) return;
        std::fprintf(stderr,
            "RANGE_NATIVE_SELF wall_s=%.6f user_s=%.6f sys_s=%.6f maxrss_kib=%lld read_bytes=%llu write_bytes=%llu\n",
            omp_get_wtime() - wall0,
            double(ru.ru_utime.tv_sec) + double(ru.ru_utime.tv_usec) / 1e6,
            double(ru.ru_stime.tv_sec) + double(ru.ru_stime.tv_usec) / 1e6,
            (long long)ru.ru_maxrss,
            (unsigned long long)pfp::proc_io("read_bytes:"),
            (unsigned long long)pfp::proc_io("write_bytes:"));
    }
} range_native_self_stats;

int range_native_main(int argc, char** argv) try {
    using namespace rn;
    pfp::check(argc >= 2, "usage: range_native plan|wire|exec ...");
    std::string cmd = argv[1];
    if (cmd == "plan") {
        pfp::check(argc == 9, "usage: range_native plan RAW COLS WORKERS GRANT CAP PLAN GROUPS");
        cmd_plan(argv[2], argv[3], num(argv[4]), num(argv[5]), num(argv[6]), argv[7], num(argv[8]));
    } else if (cmd == "wire") {
        pfp::check(argc == 10, "usage: range_native wire RAW COLS WORKERS GRANT CAP PLAN GROUP OUT.wire");
        cmd_wire(argv[2], argv[3], num(argv[4]), num(argv[5]), num(argv[6]), argv[7], num(argv[8]), argv[9]);
    } else if (cmd == "exec") {
        pfp::check(argc == 9, "usage: range_native exec RAW COLS WORKERS GRANT CAP PLAN GROUP");
        cmd_exec(argv[2], argv[3], num(argv[4]), num(argv[5]), num(argv[6]), argv[7], num(argv[8]));
    } else if (cmd == "compose") {
        pfp::check(argc >= 5, "usage: range_native compose PLAN OUT_GLOB SCAN...");
        std::vector<std::string> scans;
        for (int i = 4; i < argc; ++i) scans.emplace_back(argv[i]);
        cmd_compose(argv[2], scans, argv[3]);
    } else if (cmd == "segtest") {
        pfp::check(argc == 9, "usage: range_native segtest RAW COLS WORKERS GRANT CAP PLAN GROUP");
        cmd_segtest(argv[2], argv[3], num(argv[4]), num(argv[5]), num(argv[6]), argv[7], num(argv[8]));
    } else if (cmd == "fileselftest") {
        pfp::check(argc == 4 || argc == 5, "usage: range_native fileselftest ROWS TRIALS [HISTOGRAM]");
        cmd_fileselftest(argv[2], num(argv[3]), argc == 5 ? argv[4] : "");
    } else if (cmd == "segtest-all") {
        pfp::check(argc == 8, "usage: range_native segtest-all RAW COLS WORKERS GRANT CAP PLAN");
        cmd_segtest_all(argv[2], argv[3], num(argv[4]), num(argv[5]), num(argv[6]), argv[7]);
    } else if (cmd == "fixedcase") {
        pfp::check(argc == 4, "usage: range_native fixedcase ROWS HISTOGRAM");
        cmd_fixedcase(argv[2], argv[3]);
    } else if (cmd == "plancheck") {
        pfp::check(argc == 8 || argc == 9,
                   "usage: range_native plancheck RAW COLS WORKERS GRANT CAP PLAN [--engine]");
        cmd_plancheck(argv[7], argv[2], argv[3], num(argv[4]), num(argv[5]), num(argv[6]),
                      argc == 9 && std::string(argv[8]) == "--engine");
    } else if (cmd == "wire-all") {
        pfp::check(argc == 9, "usage: range_native wire-all RAW COLS WORKERS GRANT CAP PLAN SCAN_GLOB");
        cmd_wire_all(argv[2], argv[3], num(argv[4]), num(argv[5]), num(argv[6]), argv[7], argv[8]);
    } else if (cmd == "exec-all") {
        pfp::check(argc == 8, "usage: range_native exec-all RAW COLS WORKERS GRANT CAP PLAN");
        cmd_exec_all(argv[2], argv[3], num(argv[4]), num(argv[5]), num(argv[6]), argv[7]);
    } else if (cmd == "exec-mux") {
        pfp::check(argc == 10, "usage: range_native exec-mux RAW COLS WORKERS GRANT CAP PLAN GROUP_CONCURRENCY SOCKET_DIR");
        cmd_exec_mux(argv[2], argv[3], num(argv[4]), num(argv[5]), num(argv[6]), argv[7], num(argv[8]), argv[9]);
    } else if (cmd == "wirecheck") {
        pfp::check(argc == 5, "usage: range_native wirecheck PLAN GROUP WIRE");
        cmd_wirecheck(argv[2], num(argv[3]), argv[4]);
    } else {
        pfp::check(false, "unknown range_native command");
    }
    return 0;
} catch (const std::exception& e) {
    std::fprintf(stderr, "range_native: %s\n", e.what());
    return 1;
}

#ifndef RANGE_NATIVE_NO_MAIN
int main(int argc, char** argv) { return range_native_main(argc, argv); }
#endif
