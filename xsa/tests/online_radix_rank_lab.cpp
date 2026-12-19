// Private W59 online radix-bin/superband and occurrence-rank metadata lab.
// Compile with -DPFP_ONLINE_RADIX_RANK -DPFP_RANK_METADATA_CACHE.
// Not part of the product build.
#include "rolling/online_radix_rank.hpp"
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include <dirent.h>
#include <algorithm>

using online59::U;
using online59::Big;

static std::string arg_after(int argc, char** argv, const std::string& name,
                             const std::string& def = "") {
    for (int i = 1; i + 1 < argc; ++i) if (argv[i] == name) return argv[i + 1];
    return def;
}
static bool has_arg(int argc, char** argv, const std::string& name) {
    for (int i = 1; i < argc; ++i) if (argv[i] == name) return true;
    return false;
}
static std::vector<std::string> args_after(int argc, char** argv, const std::string& name) {
    std::vector<std::string> out;
    for (int i = 1; i < argc; ++i)
        if (argv[i] == name)
            for (int j = i + 1; j < argc && argv[j][0] != '-'; ++j)
                out.push_back(argv[j]);
    return out;
}
static U parse_u(const std::string& s, const char* what) {
    online59::need(!s.empty(), "invalid_control", what);
    U x = 0;
    for (char c : s) {
        online59::need(c >= '0' && c <= '9', "invalid_control", what);
        const U d = U(c - '0');
        online59::need(x <= (UINT64_MAX - d) / 10, "invalid_control", what);
        x = x * 10 + d;
    }
    return x;
}
static std::vector<uint8_t> parse_hex(const std::string& s) {
    online59::need(s.size() % 2 == 0, "invalid_hex", "odd length");
    auto nib = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        online59::refuse("invalid_hex", "bad digit");
    };
    std::vector<uint8_t> out;
    out.reserve(s.size() / 2);
    for (size_t i = 0; i < s.size(); i += 2)
        out.push_back(uint8_t((nib(s[i]) << 4) | nib(s[i + 1])));
    return out;
}
static void print_rss(const char* tag) {
    struct rusage ru {};
    unsigned long long vmhwm = 0, vmrss = 0;
    if (FILE* f = std::fopen("/proc/self/status", "r")) {
        char line[160];
        while (std::fgets(line, sizeof line, f)) {
            unsigned long long v = 0;
            if (std::sscanf(line, "VmHWM: %llu kB", &v) == 1) vmhwm = v;
            else if (std::sscanf(line, "VmRSS: %llu kB", &v) == 1) vmrss = v;
        }
        std::fclose(f);
    }
    if (!getrusage(RUSAGE_SELF, &ru))
        std::fprintf(stderr,
                     "%s maxrss_kib=%llu vmhwm_kib=%llu vmrss_kib=%llu minflt=%llu majflt=%llu "
                     "user_s=%.6f sys_s=%.6f\n",
                     tag, (unsigned long long)ru.ru_maxrss, vmhwm, vmrss,
                     (unsigned long long)ru.ru_minflt,
                     (unsigned long long)ru.ru_majflt,
                     double(ru.ru_utime.tv_sec) + double(ru.ru_utime.tv_usec) * 1e-6,
                     double(ru.ru_stime.tv_sec) + double(ru.ru_stime.tv_usec) * 1e-6);
}
static void write_census_bin(const std::string& path, const online59::ShapeCensus59& c) {
    int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    online59::need(fd >= 0, "census_bin_create", path.c_str());
    std::vector<U> buf(2 * (256 + 65536));
    for (unsigned b = 0; b < 256; ++b) {
        buf[2 * b] = c.first[b].desc;
        buf[2 * b + 1] = c.first[b].rows;
    }
    for (unsigned i = 0; i < 65536; ++i) {
        buf[512 + 2 * i] = c.pair[i].desc;
        buf[512 + 2 * i + 1] = c.pair[i].rows;
    }
    online59::write_all_fd(fd, buf.data(), buf.size() * sizeof(U), "census_bin_write");
    ::fsync(fd);
    ::close(fd);
}
static void print_census(const online59::ShapeCensus59& c) {
    std::fprintf(stderr,
        "ONLINE_CENSUS n=%" PRIu64 " m=%" PRIu64 " k=%" PRIu64 " descriptors=%" PRIu64
        " terminal_type=%" PRIu64 " terminal_width=%" PRIu64 " end_pred_byte=%" PRIu64
        " short_key_desc=%" PRIu64 " short_key_rows=%" PRIu64 " nonempty_pairs=%" PRIu64
        " types=%" PRIu64 " shapes=%" PRIu64 " bytes_read=%" PRIu64 " bucket_bytes=%" PRIu64
        " mapping_checked_types=%" PRIu64 " mapping_checked_bytes=%" PRIu64
        " mapping_mismatches=%" PRIu64 " scan_s=%.6f\n",
        c.n, c.m, c.k, c.descriptors, c.terminal_type, c.terminal_width,
        c.end_pred_byte, c.short_key_desc, c.short_key_rows, c.nonempty_pairs,
        c.types, c.shapes, c.bytes_read, c.bucket_bytes, c.mapping_checked_types,
        c.mapping_checked_bytes, c.mapping_mismatches, c.scan_s);
}
static void print_plan(const online59::OnlinePlan& p, const online59::RefineStats59& rs) {
    std::fprintf(stderr,
        "ONLINE_REFINE passes=%" PRIu64 " over_targets=%" PRIu64 " over_rows=%" PRIu64
        " peak_bucket_bytes=%" PRIu64 " total_bucket_bytes=%" PRIu64
        " stream_bytes=%" PRIu64 " max_level=%" PRIu64 "\n",
        rs.passes, rs.over_targets, rs.over_rows, rs.peak_bucket_bytes,
        rs.total_bucket_bytes, rs.stream_bytes, rs.max_level);
    std::fprintf(stderr,
        "ONLINE_PLAN n=%" PRIu64 " m=%" PRIu64 " k=%" PRIu64 " descriptors=%" PRIu64
        " terminal_type=%" PRIu64 " target_rows=%" PRIu64 " bands=%zu\n",
        p.n, p.m, p.k, p.descriptors, p.terminal_type, p.target_rows, p.bands.size());
}
static void print_select(const online59::SelectionSummary59& s) {
    std::fprintf(stderr,
        "ONLINE_SELECT n=%" PRIu64 " m=%" PRIu64 " k=%" PRIu64 " descriptors=%" PRIu64
        " terminal_type=%" PRIu64 " bands=%" PRIu64 " selected_type_records=%" PRIu64
        " census_desc=%" PRIu64 " census_rows=%" PRIu64
        " selection_file_bytes=%" PRIu64 " temp_bytes_peak=%" PRIu64
        " temp_bytes_total=%" PRIu64 " band_buffer_bytes=%" PRIu64
        " scan_bytes=%" PRIu64 " scan_s=%.6f finalize_s=%.6f\n",
        s.n, s.m, s.k, s.descriptors, s.terminal_type, s.bands,
        s.selected_type_records, s.census_desc, s.census_rows,
        s.selection_file_bytes, s.temp_bytes_peak, s.temp_bytes_total,
        s.band_buffer_bytes, s.scan_bytes, s.scan_s, s.finalize_s);
}
static void print_rank(const char* tag, const online59::RankClosureStats59& st) {
    std::fprintf(stderr,
        "%s selected_ranks=%" PRIu64 " base_ranks=%" PRIu64 " extra_only_ranks=%" PRIu64
        " need_ranks=%" PRIu64 " records=%" PRIu64 " groups=%" PRIu64 " rmq_values=%" PRIu64
        " passes=%" PRIu64 " events=%" PRIu64 " stream_bytes=%" PRIu64
        " raw_lce_calls=%" PRIu64 " raw_lce_bytes=%" PRIu64 " field_bytes=%" PRIu64
        " w52_record_bytes=%" PRIu64 " min_record_bytes=%" PRIu64
        " w52_group_bytes=%" PRIu64 " min_group_bytes=%" PRIu64 " rmq_bytes=%" PRIu64
        " peak_bitset_bytes=%" PRIu64 " peak_need_bytes=%" PRIu64
        " peak_record_bytes=%" PRIu64 " rank_slot_bytes=%" PRIu64
        " pass1_s=%.6f pass2_s=%.6f plcp_s=%.6f group_s=%.6f\n",
        tag, st.selected_ranks, st.base_ranks, st.extra_only_ranks, st.need_ranks,
        st.records, st.groups, st.rmq_values, st.passes, st.events, st.stream_bytes,
        st.raw_lce_calls, st.raw_lce_bytes, st.field_bytes,
        st.w52_record_bytes, st.min_record_bytes, st.w52_group_bytes,
        st.min_group_bytes, st.rmq_bytes, st.peak_bitset_bytes, st.peak_need_bytes,
        st.peak_record_bytes, st.rank_slot_bytes, st.pass1_s, st.pass2_s,
        st.plcp_s, st.group_s);
}
static void print_build(const char* tag, const rankcache::BuildStats& b) {
    std::fprintf(stderr,
        "%s records=%" PRIu64 " groups=%" PRIu64 " rmq_values=%" PRIu64
        " file_bytes=%" PRIu64 " record_pages=%" PRIu64 " group_pages=%" PRIu64
        " group_payload_bytes=%" PRIu64 " field_bytes=%" PRIu64
        " index_stride=%" PRIu64 " index_field_bytes=%" PRIu64
        " record_index_entries=%" PRIu64 " group_index_entries=%" PRIu64
        " index_bytes=%" PRIu64 " digest=%" PRIu64 "\n",
        tag, b.records, b.groups, b.rmq_values, b.file_bytes, b.record_pages,
        b.group_pages, b.group_payload_bytes, b.field_bytes, b.index_stride,
        b.index_field_bytes, b.record_index_entries, b.group_index_entries,
        b.index_bytes, b.digest);
}

static U selection_index(const std::string& n) {
    const size_t a = n.find("selection-");
    if (a != 0) return ~U(0);
    const size_t b = n.find(".bin", 10);
    if (b == std::string::npos) return ~U(0);
    return parse_u(n.substr(10, b - 10), "selection_index");
}
static std::vector<std::string> selection_files(const std::string& dir) {
    std::vector<std::pair<U, std::string>> found;
    DIR* d = ::opendir(dir.c_str());
    online59::need(d != nullptr, "selection_dir_open", dir.c_str());
    while (dirent* e = ::readdir(d)) {
        std::string n = e->d_name;
        if (n.rfind("selection-", 0) == 0 && n.size() > 4 &&
            n.substr(n.size() - 4) == ".bin") {
            const U idx = selection_index(n);
            online59::need(idx != ~U(0), "selection_file_name", n.c_str());
            found.push_back({idx, dir + "/" + n});
        }
    }
    ::closedir(d);
    std::sort(found.begin(), found.end());
    std::vector<std::string> out;
    out.reserve(found.size());
    for (auto& kv : found) out.push_back(kv.second);
    online59::need(!out.empty(), "selection_dir_empty", dir.c_str());
    return out;
}

static int cmd_census_plan(int argc, char** argv) {
    if (argc < 4) {
        std::fprintf(stderr, "census-plan COLS --n N --target-rows T [--raw PATH] "
                             "[--mapping-stride S] [--census-bin PATH] [--plan-out PATH]\n");
        return 2;
    }
    const std::string cols = argv[1];
    const U n = parse_u(arg_after(argc, argv, "--n"), "n");
    const U target = parse_u(arg_after(argc, argv, "--target-rows"), "target_rows");
    const std::string raw = arg_after(argc, argv, "--raw");
    const U stride = has_arg(argc, argv, "--mapping-stride")
        ? parse_u(arg_after(argc, argv, "--mapping-stride"), "mapping_stride") : 0;
    const double t0 = online59::now_s();
    online59::ShapeCensus59 c = online59::run_shape_census(cols, n, raw, stride);
    print_census(c);
    if (has_arg(argc, argv, "--census-bin"))
        write_census_bin(arg_after(argc, argv, "--census-bin"), c);
    const double tp = online59::now_s();
    online59::RefineStats59 rs;
    online59::OnlinePlan plan = online59::plan_from_census(c, cols, target, rs);
    print_plan(plan, rs);
    if (has_arg(argc, argv, "--plan-out"))
        online59::write_plan_json(arg_after(argc, argv, "--plan-out"), plan);
    std::fprintf(stderr, "ONLINE_PHASE census_s=%.6f plan_s=%.6f total_s=%.6f\n",
                 c.scan_s, online59::now_s() - tp, online59::now_s() - t0);
    print_rss("ONLINE_RSS");
    return 0;
}

static int cmd_run(int argc, char** argv) {
    if (argc < 4) {
        std::fprintf(stderr, "run COLS --n N --target-rows T --outdir DIR [--raw PATH] "
                             "[--mapping-stride S] [--census-bin PATH] [--plan-out PATH]\n");
        return 2;
    }
    const std::string cols = argv[1];
    const U n = parse_u(arg_after(argc, argv, "--n"), "n");
    const U target = parse_u(arg_after(argc, argv, "--target-rows"), "target_rows");
    const std::string outdir = arg_after(argc, argv, "--outdir");
    const std::string raw = arg_after(argc, argv, "--raw");
    const U stride = has_arg(argc, argv, "--mapping-stride")
        ? parse_u(arg_after(argc, argv, "--mapping-stride"), "mapping_stride") : 0;
    const double t0 = online59::now_s();
    online59::ShapeCensus59 c = online59::run_shape_census(cols, n, raw, stride);
    print_census(c);
    if (has_arg(argc, argv, "--census-bin"))
        write_census_bin(arg_after(argc, argv, "--census-bin"), c);
    const double tp = online59::now_s();
    online59::RefineStats59 rs;
    online59::OnlinePlan plan = online59::plan_from_census(c, cols, target, rs);
    print_plan(plan, rs);
    if (has_arg(argc, argv, "--plan-out"))
        online59::write_plan_json(arg_after(argc, argv, "--plan-out"), plan);
    const double ts = online59::now_s();
    online59::SelectionSummary59 sum = online59::select_bands_online(cols, n, plan, outdir, &c);
    print_select(sum);
    std::fprintf(stderr, "ONLINE_PHASE census_s=%.6f plan_s=%.6f select_s=%.6f total_s=%.6f\n",
                 c.scan_s, ts - tp, online59::now_s() - ts, online59::now_s() - t0);
    print_rss("ONLINE_RSS");
    return 0;
}

static int cmd_select_split(int argc, char** argv) {
    if (argc < 5) {
        std::fprintf(stderr, "select-split COLS --n N --split-hex HEX --outdir DIR\n");
        return 2;
    }
    const std::string cols = argv[1];
    const U n = parse_u(arg_after(argc, argv, "--n"), "n");
    const std::string hex = arg_after(argc, argv, "--split-hex");
    const std::string outdir = arg_after(argc, argv, "--outdir");
    const std::vector<uint8_t> split = parse_hex(hex);
    online59::need(!split.empty(), "split_empty");
    online59::ShapeCensus59 c = online59::run_shape_census(cols, n);
    print_census(c);
    online59::OnlinePlan plan;
    plan.n = c.n; plan.m = c.m; plan.k = c.k; plan.descriptors = c.descriptors;
    plan.terminal_type = c.terminal_type; plan.target_rows = 0;
    online59::OnlinePlanBand b0, b1;
    b0.lo.clear(); b0.hi = split;
    b1.lo = split; b1.hi.clear();
    b0.rows = b0.desc = b1.rows = b1.desc = 0;
    plan.bands.push_back(b0);
    plan.bands.push_back(b1);
    online59::SelectionSummary59 sum = online59::select_bands_online(cols, n, plan, outdir, &c);
    print_select(sum);
    print_rss("ONLINE_RSS");
    return 0;
}

static int cmd_rank_cache(int argc, char** argv, bool single) {
    if (argc < 4) {
        std::fprintf(stderr, "rank-cache RAW COLS --out CACHE (--selection-file SEL | "
                             "--selection-dir DIR) [--verify]\n");
        return 2;
    }
    const std::string raw = argv[1], cols = argv[2];
    const std::string out = arg_after(argc, argv, "--out");
    std::vector<std::string> sels;
    if (has_arg(argc, argv, "--selection-file"))
        sels.push_back(arg_after(argc, argv, "--selection-file"));
    else
        sels = selection_files(arg_after(argc, argv, "--selection-dir"));
    online59::need(!out.empty(), "rank_out_required");
    const double t0 = online59::now_s();
    online59::UnionSelection59 u;
    if (single) {
        online59::SelectionHeader59 h;
        u.types = online59::load_selection_types(sels[0], &h);
        u.n = h.n; u.m = h.m; u.k = h.k; u.terminal_type = h.terminal_type;
        u.selection_files = 1; u.type_band_records = u.types.size();
        u.union_types = u.types.size();
        for (const auto& t : u.types) u.selected_rank_total += t.freq;
    } else {
        u = online59::union_selection_files(sels);
    }
    std::fprintf(stderr,
        "ONLINE_UNION selection_files=%" PRIu64 " type_band_records=%" PRIu64
        " union_types=%" PRIu64 " multi_band_types=%" PRIu64
        " selected_rank_total=%" PRIu64 "\n",
        u.selection_files, u.type_band_records, u.union_types,
        u.multi_band_types, u.selected_rank_total);
    online59::WidthIndex59 wi;
    wi.load(cols, u.k, u.terminal_type);
    std::fprintf(stderr, "ONLINE_WIDTH_INDEX bytes=%" PRIu64 " k=%" PRIu64 "\n",
                 wi.bytes(), u.k);
    std::vector<rankcache::Record> recs;
    std::vector<rankcache::Group> groups;
    online59::RankClosureStats59 st;
    const double t1 = online59::now_s();
    online59::rank_closure_online(cols, raw, u.n, u.m, u.k, u.terminal_type, wi,
                                  u.types, true, true, true, recs, groups, st);
    const double t2 = online59::now_s();
    print_rank("ONLINE_RANK", st);
    const bool verify = has_arg(argc, argv, "--verify");
    rankcache::BuildStats bs =
        online59::write_rank_cache59(out, u.n, u.m, u.k, u.terminal_type, recs, groups, verify);
    print_build("ONLINE_CACHE_BUILD", bs);
    std::fprintf(stderr,
        "ONLINE_RANK_PHASE closure_s=%.6f write_s=%.6f total_s=%.6f\n",
        t2 - t1, online59::now_s() - t2, online59::now_s() - t0);
    print_rss("ONLINE_RSS");
    return 0;
}

static int cmd_rank_band_counts(int argc, char** argv) {
    if (argc < 4) {
        std::fprintf(stderr, "rank-band-counts COLS --selection-dir DIR\n");
        return 2;
    }
    const std::string cols = argv[1];
    const std::vector<std::string> sels = selection_files(arg_after(argc, argv, "--selection-dir"));
    online59::SelectionHeader59 h0;
    online59::UnionType59 dummy;
    (void)dummy;
    {
        online59::SelectionCursor59 c;
        c.open(sels[0]);
        h0 = c.header();
    }
    online59::WidthIndex59 wi;
    wi.load(cols, h0.k, h0.terminal_type);
    std::fprintf(stderr, "ONLINE_WIDTH_INDEX bytes=%" PRIu64 " k=%" PRIu64 "\n",
                 wi.bytes(), h0.k);
    online59::RankClosureStats59 tot;
    U type_total = 0, mb_types = 0;
    const double t0 = online59::now_s();
    for (size_t i = 0; i < sels.size(); ++i) {
        online59::SelectionHeader59 h;
        std::vector<online59::UnionType59> types =
            online59::load_selection_types(sels[i], &h);
        online59::need(h.n == h0.n && h.m == h0.m && h.k == h0.k &&
                       h.terminal_type == h0.terminal_type, "band_geometry");
        std::vector<rankcache::Record> recs;
        std::vector<rankcache::Group> groups;
        online59::RankClosureStats59 st;
        online59::rank_closure_online(cols, "", h.n, h.m, h.k, h.terminal_type, wi,
                                      types, false, false, false, recs, groups, st);
        std::fprintf(stderr,
            "ONLINE_BAND index=%zu types=%zu selected_ranks=%" PRIu64
            " base_ranks=%" PRIu64 " extra_only=%" PRIu64 " records=%" PRIu64
            " groups=%" PRIu64 " rmq_values=%" PRIu64 " w52_record_bytes=%" PRIu64
            " min_record_bytes=%" PRIu64 " w52_group_bytes=%" PRIu64
            " min_group_bytes=%" PRIu64 " pass1_s=%.6f\n",
            i, types.size(), st.selected_ranks, st.base_ranks, st.extra_only_ranks,
            st.records, st.groups, st.rmq_values, st.w52_record_bytes,
            st.min_record_bytes, st.w52_group_bytes, st.min_group_bytes,
            st.pass1_s);
        tot.selected_ranks += st.selected_ranks;
        tot.base_ranks += st.base_ranks;
        tot.extra_only_ranks += st.extra_only_ranks;
        tot.need_ranks += st.need_ranks;
        tot.records += st.records;
        tot.groups += st.groups;
        tot.rmq_values += st.rmq_values;
        tot.passes += st.passes;
        tot.events += st.events;
        tot.stream_bytes += st.stream_bytes;
        tot.w52_record_bytes += st.w52_record_bytes;
        tot.min_record_bytes += st.min_record_bytes;
        tot.w52_group_bytes += st.w52_group_bytes;
        tot.min_group_bytes += st.min_group_bytes;
        tot.rmq_bytes += st.rmq_bytes;
        type_total += types.size();
    }
    std::fprintf(stderr,
        "ONLINE_BAND_TOTAL bands=%zu types=%" PRIu64 " selected_ranks=%" PRIu64
        " records=%" PRIu64 " groups=%" PRIu64 " rmq_values=%" PRIu64
        " w52_record_bytes=%" PRIu64 " min_record_bytes=%" PRIu64
        " w52_group_bytes=%" PRIu64 " min_group_bytes=%" PRIu64
        " rmq_bytes=%" PRIu64 " passes=%" PRIu64 " events=%" PRIu64
        " stream_bytes=%" PRIu64 " total_s=%.6f\n",
        sels.size(), type_total, tot.selected_ranks, tot.records, tot.groups,
        tot.rmq_values, tot.w52_record_bytes, tot.min_record_bytes,
        tot.w52_group_bytes, tot.min_group_bytes, tot.rmq_bytes,
        tot.passes, tot.events, tot.stream_bytes, online59::now_s() - t0);
    print_rss("ONLINE_RSS");
    return 0;
}


static U arg_u_or(int argc, char** argv, const std::string& name, U def) {
    if (!has_arg(argc, argv, name)) return def;
    return parse_u(arg_after(argc, argv, name), name.c_str());
}

static void print_stream_write(const online59::StreamWriteStats61& s) {
    std::fprintf(stderr,
        "ONLINE_STREAM_WRITE selected_ranks=%" PRIu64 " base_ranks=%" PRIu64
        " extra_only_ranks=%" PRIu64 " need_ranks=%" PRIu64 " records=%" PRIu64
        " groups=%" PRIu64 " rmq_values=%" PRIu64 " passes=%" PRIu64
        " events=%" PRIu64 " stream_bytes=%" PRIu64 " raw_lce_calls=%" PRIu64
        " raw_lce_bytes=%" PRIu64 " field_bytes=%" PRIu64 " record_bytes=%" PRIu64
        " w52_record_bytes=%" PRIu64 " min_record_bytes=%" PRIu64
        " w52_group_bytes=%" PRIu64 " min_group_bytes=%" PRIu64
        " rmq_bytes=%" PRIu64 " record_pages=%" PRIu64 " group_pages=%" PRIu64
        " total_pages=%" PRIu64 " group_payload_bytes=%" PRIu64
        " file_bytes=%" PRIu64 " digest=%" PRIu64 " index_stride=%" PRIu64
        " index_field_bytes=%" PRIu64 " record_index_entries=%" PRIu64
        " group_index_entries=%" PRIu64 " index_bytes=%" PRIu64
        " bitmap_bytes=%" PRIu64 " bitmap_credit_bytes=%" PRIu64
        " root_buckets=%" PRIu64 " bucket_fanout=%" PRIu64
        " bucket_buffer_bytes=%" PRIu64 " bucket_buffer_total_bytes=%" PRIu64
        " bucket_peak_buffer_bytes=%" PRIu64 " bucket_credit_bytes=%" PRIu64
        " leaf_span_target=%" PRIu64 " leaf_windows=%" PRIu64
        " leaf_max_span=%" PRIu64 " leaf_peak_bytes=%" PRIu64
        " leaf_credit_bytes=%" PRIu64 " group_tree_peak_bytes=%" PRIu64
        " group_tree_credit_bytes=%" PRIu64 " raw_page_bytes=%" PRIu64
        " raw_page_loads=%" PRIu64 " raw_page_hits=%" PRIu64
        " raw_page_load_bytes=%" PRIu64 " raw_cache_credit_bytes=%" PRIu64
        " temp_files_created=%" PRIu64 " temp_bytes_written=%" PRIu64
        " temp_bytes_read=%" PRIu64 " temp_peak_bytes=%" PRIu64
        " temp_cap_bytes=%" PRIu64 " finalize_read_bytes=%" PRIu64
        " finalize_verified_pages=%" PRIu64 " geometry_s=%.6f pass1_s=%.6f"
        " pass2_s=%.6f emit_s=%.6f finalize_s=%.6f\n",
        s.selected_ranks, s.base_ranks, s.extra_only_ranks, s.need_ranks,
        s.records, s.groups, s.rmq_values, s.passes, s.events, s.stream_bytes,
        s.raw_lce_calls, s.raw_lce_bytes, s.field_bytes, s.record_bytes,
        s.w52_record_bytes, s.min_record_bytes, s.w52_group_bytes,
        s.min_group_bytes, s.rmq_bytes, s.record_pages, s.group_pages,
        s.total_pages, s.group_payload_bytes, s.file_bytes, s.digest,
        s.index_stride, s.index_field_bytes, s.record_index_entries,
        s.group_index_entries, s.index_bytes, s.bitmap_bytes,
        s.bitmap_credit_bytes, s.root_buckets, s.bucket_fanout,
        s.bucket_buffer_bytes, s.bucket_buffer_total_bytes,
        s.bucket_peak_buffer_bytes, s.bucket_credit_bytes, s.leaf_span_target,
        s.leaf_windows, s.leaf_max_span, s.leaf_peak_bytes, s.leaf_credit_bytes,
        s.group_tree_peak_bytes, s.group_tree_credit_bytes, s.raw_page_bytes,
        s.raw_page_loads, s.raw_page_hits, s.raw_page_load_bytes,
        s.raw_cache_credit_bytes, s.temp_files_created, s.temp_bytes_written,
        s.temp_bytes_read, s.temp_peak_bytes, s.temp_cap_bytes,
        s.finalize_read_bytes, s.finalize_verified_pages, s.geometry_s,
        s.pass1_s, s.pass2_s, s.emit_s, s.finalize_s);
}

static int cmd_rank_cache_stream(int argc, char** argv) {
    if (argc < 3) {
        std::fprintf(stderr, "rank-cache-stream RAW COLS --out CACHE (--full | "
                             "--selection-file SEL) [--n N] [--temp DIR] [--verify] "
                             "[--leaf-span N] [--bucket-fanout N] [--bucket-buffer N] "
                             "[--bucket-credit N] [--leaf-credit N] "
                             "[--group-tree-credit N] [--raw-page-bytes N] "
                             "[--raw-credit N] [--bitmap-credit N] [--temp-cap N] "
                             "[--max-bytes N]\n");
        return 2;
    }
    const std::string raw = argv[1], cols = argv[2];
    const std::string out = arg_after(argc, argv, "--out");
    online59::need(!out.empty(), "rank_out_required");
    const bool full = has_arg(argc, argv, "--full");
    const std::string sel = arg_after(argc, argv, "--selection-file");
    online59::need(full != !sel.empty(), "stream_source_required");
    const double t0 = online59::now_s();
    U n = 0, m = 0, k = 0, terminal_type = 0;
    online59::TypeSource61 src;
    if (full) {
        n = parse_u(arg_after(argc, argv, "--n"), "n");
        online59::ColumnsGeometry61 g = online59::detect_columns_geometry61(cols, n);
        m = g.m; k = g.k; terminal_type = g.terminal_type;
        std::fprintf(stderr,
            "ONLINE_COLUMNS_GEOMETRY n=%" PRIu64 " m=%" PRIu64 " k=%" PRIu64
            " terminal_type=%" PRIu64 " terminal_width=%" PRIu64 "\n",
            g.n, g.m, g.k, g.terminal_type, g.terminal_width);
        src.columns_full = true;
        src.path = cols;
    } else {
        online59::SelectionCursor59 c;
        c.open(sel);
        const online59::SelectionHeader59& h = c.header();
        n = h.n; m = h.m; k = h.k; terminal_type = h.terminal_type;
        std::fprintf(stderr,
            "ONLINE_SELECTION_GEOMETRY n=%" PRIu64 " m=%" PRIu64 " k=%" PRIu64
            " terminal_type=%" PRIu64 " type_count=%" PRIu64 "\n",
            h.n, h.m, h.k, h.terminal_type, h.type_count);
        src.columns_full = false;
        src.path = sel;
    }
    online59::WidthIndex59 wi;
    wi.load(cols, k, terminal_type);
    std::fprintf(stderr, "ONLINE_WIDTH_INDEX bytes=%" PRIu64 " k=%" PRIu64 "\n",
                 wi.bytes(), k);
    online59::StreamWriteConfig61 cfg;
    if (has_arg(argc, argv, "--temp")) cfg.temp_dir = arg_after(argc, argv, "--temp");
    cfg.leaf_span_target = arg_u_or(argc, argv, "--leaf-span", cfg.leaf_span_target);
    cfg.bucket_fanout = arg_u_or(argc, argv, "--bucket-fanout", cfg.bucket_fanout);
    cfg.bucket_buffer_bytes = arg_u_or(argc, argv, "--bucket-buffer", cfg.bucket_buffer_bytes);
    cfg.bucket_credit_bytes = arg_u_or(argc, argv, "--bucket-credit", cfg.bucket_credit_bytes);
    cfg.leaf_credit_bytes = arg_u_or(argc, argv, "--leaf-credit", cfg.leaf_credit_bytes);
    cfg.group_tree_credit_bytes = arg_u_or(argc, argv, "--group-tree-credit", cfg.group_tree_credit_bytes);
    cfg.raw_page_bytes = arg_u_or(argc, argv, "--raw-page-bytes", cfg.raw_page_bytes);
    cfg.raw_credit_bytes = arg_u_or(argc, argv, "--raw-credit", cfg.raw_credit_bytes);
    cfg.bitmap_credit_bytes = arg_u_or(argc, argv, "--bitmap-credit", cfg.bitmap_credit_bytes);
    cfg.temp_cap_bytes = arg_u_or(argc, argv, "--temp-cap", cfg.temp_cap_bytes);
    cfg.max_bytes = arg_u_or(argc, argv, "--max-bytes", cfg.max_bytes);
    const bool verify = has_arg(argc, argv, "--verify");
    online59::StreamedRankWriter61 w;
    online59::StreamWriteStats61 st =
        w.run(cols, raw, n, m, k, terminal_type, wi, src, out, cfg, verify);
    print_stream_write(st);
    std::fprintf(stderr, "ONLINE_STREAM_PHASE geometry_s=%.6f pass1_s=%.6f "
                 "pass2_s=%.6f emit_s=%.6f finalize_s=%.6f total_s=%.6f\n",
                 st.geometry_s, st.pass1_s, st.pass2_s, st.emit_s, st.finalize_s,
                 online59::now_s() - t0);
    print_rss("ONLINE_RSS");
    return 0;
}

static int cmd_rank_window(int argc, char** argv) {
    if (argc < 2) {
        std::fprintf(stderr, "rank-window CACHE [--cache-pages P] [--credit C] "
                             "[--count N] [--stride S] [--start-rank R]\n");
        return 2;
    }
    const std::string path = argv[1];
    const U pages = arg_u_or(argc, argv, "--cache-pages", 8);
    const U credit = arg_u_or(argc, argv, "--credit", 65536);
    const U count = arg_u_or(argc, argv, "--count", 4096);
    const U stride = arg_u_or(argc, argv, "--stride", 1);
    const U start_rank = arg_u_or(argc, argv, "--start-rank", 1);
    rankcache::Config cfg;
    cfg.cache_pages = pages;
    cfg.shared_mode = true;
    cfg.credit_bytes = credit;
    cfg.credit_set = true;
    rankcache::Reader rd(path, cfg);
    const auto& h = rd.header();
    std::vector<U> ranks;
    ranks.reserve(size_t(count));
    U r = start_rank;
    for (U i = 0; i < count && r <= h.m; ++i) {
        ranks.push_back(r);
        if (stride > h.m - r) break;
        r += stride;
    }
    std::vector<rankcache::Record> out;
    std::vector<char> found;
    rd.reset_counters();
    rd.lookup_records(ranks, out, found);
    U got = 0;
    for (U i = 0; i < ranks.size(); ++i) {
        if (found[size_t(i)]) {
            ++got;
            online59::need(out[size_t(i)].rank == ranks[size_t(i)], "rank_window_rank");
        }
    }
    online59::need(got == ranks.size(), "rank_window_missing");
    std::fprintf(stderr,
        "ONLINE_RANK_WINDOW file_bytes=%" PRIu64 " records=%" PRIu64
        " groups=%" PRIu64 " requested=%" PRIu64 " found=%" PRIu64
        " cache_pages=%" PRIu64 " credit_bytes=%" PRIu64
        " page_loads=%" PRIu64 " page_bytes=%" PRIu64 " index_stride=%" PRIu64
        "\n",
        rd.file_bytes(), h.records, h.groups, U(ranks.size()), got,
        cfg.cache_pages, cfg.credit_bytes, rd.page_loads(), rd.page_bytes_read(),
        h.index_stride);
    print_rss("ONLINE_RSS");
    return 0;
}

static int cmd_sizing(int argc, char** argv) {
    (void)argv;
    const U records = arg_u_or(argc, argv, "--records", 0);
    const U groups = arg_u_or(argc, argv, "--groups", 0);
    const U rmq = arg_u_or(argc, argv, "--rmq-values", 0);
    const U fb = arg_u_or(argc, argv, "--field-bytes", 4);
    online59::need(records > 0 && groups > 0 && rmq > 0 && (fb == 4 || fb == 8),
                   "sizing_args");
    const U data = online59::minimal_store_data_bytes61(records, groups, rmq, fb);
    const U file = online59::minimal_store_file_bytes61(records, groups, rmq, fb);
    U mixed = 0;
    if (has_arg(argc, argv, "--m") && has_arg(argc, argv, "--n"))
        mixed = online59::mixed_minimal_record_bytes61(
            arg_u_or(argc, argv, "--m", 0), arg_u_or(argc, argv, "--n", 0));
    std::fprintf(stderr,
        "ONLINE_SIZING records=%" PRIu64 " groups=%" PRIu64 " rmq_values=%" PRIu64
        " field_bytes=%" PRIu64 " min_data_bytes=%" PRIu64
        " min_file_bytes=%" PRIu64 " mixed_record_bytes=%" PRIu64 "\n",
        records, groups, rmq, fb, data, file, mixed);
    if (has_arg(argc, argv, "--chunk-ranks")) {
        const U m = arg_u_or(argc, argv, "--m", 0);
        const U cr = arg_u_or(argc, argv, "--chunk-ranks", 0);
        online59::RankChunkPlan61 p = online59::rank_chunk_plan61(m, cr, fb);
        std::fprintf(stderr,
            "ONLINE_RANK_CHUNK m=%" PRIu64 " chunk_ranks=%" PRIu64
            " chunk_count=%" PRIu64 " entry_fields=%" PRIu64
            " index_field_bytes=%" PRIu64 " index_bytes=%" PRIu64
            " rank_bits=%" PRIu64 " leaf_window_bytes=%" PRIu64 "\n",
            p.m, p.chunk_ranks, p.chunk_count, p.entry_fields,
            p.index_field_bytes, p.index_bytes, p.rank_bits,
            cr * sizeof(online59::LeafRec61));
    }
    return 0;
}

static int cmd_union_audit(int argc, char** argv) {
    if (argc < 3) {
        std::fprintf(stderr, "union-audit SEL0 [SEL1 ...]\n");
        return 2;
    }
    std::vector<std::string> sels;
    for (int i = 1; i < argc; ++i)
        if (argv[i][0] != '-') sels.push_back(argv[i]);
    online59::UnionSelection59 u = online59::union_selection_files(sels);
    std::fprintf(stderr,
        "ONLINE_UNION_AUDIT selection_files=%" PRIu64 " type_band_records=%" PRIu64
        " union_types=%" PRIu64 " multi_band_types=%" PRIu64
        " selected_rank_total=%" PRIu64 "\n",
        u.selection_files, u.type_band_records, u.union_types,
        u.multi_band_types, u.selected_rank_total);
    print_rss("ONLINE_RSS");
    return 0;
}

int main(int argc, char** argv) {
    const char* gate = std::getenv("PFP_ONLINE_RADIX_RANK");
    if (!gate || std::strcmp(gate, "1") != 0) {
        std::fprintf(stderr,
            "online_radix_rank_lab refused: runtime gate PFP_ONLINE_RADIX_RANK=1 required\n");
        return 75;
    }
    if (argc < 2) {
        std::fprintf(stderr,
            "commands: census-plan | run | select-split | rank-cache | rank-cache-single | "
            "rank-band-counts\n");
        return 2;
    }
    const std::string cmd = argv[1];
    try {
        if (cmd == "census-plan") return cmd_census_plan(argc - 1, argv + 1);
        if (cmd == "run") return cmd_run(argc - 1, argv + 1);
        if (cmd == "select-split") return cmd_select_split(argc - 1, argv + 1);
        if (cmd == "rank-cache") return cmd_rank_cache(argc - 1, argv + 1, false);
        if (cmd == "rank-cache-single") return cmd_rank_cache(argc - 1, argv + 1, true);
        if (cmd == "rank-band-counts") return cmd_rank_band_counts(argc - 1, argv + 1);
        if (cmd == "union-audit") return cmd_union_audit(argc - 1, argv + 1);
        if (cmd == "rank-cache-stream") return cmd_rank_cache_stream(argc - 1, argv + 1);
        if (cmd == "rank-window") return cmd_rank_window(argc - 1, argv + 1);
        if (cmd == "sizing") return cmd_sizing(argc - 1, argv + 1);
        std::fprintf(stderr, "unknown command %s\n", cmd.c_str());
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "online_radix_rank_lab failed: %s\n", e.what());
        return 1;
    }
}
