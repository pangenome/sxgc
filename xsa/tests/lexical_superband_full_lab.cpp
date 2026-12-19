// Private W33 full-corpus multi-superband lab.
// Compile with -DPFP_LEXICAL_SUPERBAND -DPFP_SHAPE_RADIX_DIRECTORY
// -DPFP_LEXICAL_SUPERBAND_FULL.  Not part of the product build.
//
// Commands:
//   plan RAW COLS --directory DIR --target-rows N [--out PATH] [--plan-bin PATH]
//   select-all RAW COLS --plan-bin PATH --outdir DIR [--directory DIR]
//              [--compact-selection]
//   convert-selection IN OUT [--compact]
//   build-rank-cache-from-selection RAW COLS OUT SEL0 [SEL1 ...]
//   shared-rank-probe RAW COLS CACHE [--shared-cache-pages N] SEL0 [SEL1 ...]
//   stitch-groups OUT GROUP0 [GROUP1 ...] --carry-final PATH --rows N
//                 [--carry-out PATH]
#include "rolling/lexical_superband_full.hpp"
#include "bit6/sxi_format.hpp"
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

using superband::U;
using superband::Big;

static double now_s() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}
static std::string arg_after(int argc, char** argv, const std::string& name, const std::string& def = "") {
    for (int i = 1; i + 1 < argc; ++i) if (argv[i] == name) return argv[i + 1];
    return def;
}
static std::string arg_ref(int argc, char** argv, const std::string& name) {
    for (int i = 1; i + 1 < argc; ++i) if (argv[i] == name) return argv[i + 1];
    return {};
}
static bool has_arg(int argc, char** argv, const std::string& name) {
    for (int i = 1; i < argc; ++i) if (argv[i] == name) return true;
    return false;
}
static void write_all(int fd, const void* p, size_t n) {
    const uint8_t* b = static_cast<const uint8_t*>(p);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::write(fd, b + at, n - at);
        if (z < 0 && errno == EINTR) continue;
        if (z <= 0) throw std::runtime_error("write failed");
        at += size_t(z);
    }
}
static void pwrite_all(int fd, const void* p, size_t n, U off) {
    const uint8_t* b = static_cast<const uint8_t*>(p);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::pwrite(fd, b + at, n - at, off_t(off + at));
        if (z < 0 && errno == EINTR) continue;
        if (z <= 0) throw std::runtime_error("pwrite failed");
        at += size_t(z);
    }
}
static void pread_all(int fd, void* p, size_t n, U off) {
    uint8_t* b = static_cast<uint8_t*>(p);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::pread(fd, b + at, n - at, off_t(off + at));
        if (z < 0 && errno == EINTR) continue;
        if (z <= 0) throw std::runtime_error("pread failed");
        at += size_t(z);
    }
}
static std::string read_text(const std::string& path) {
    int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) throw std::runtime_error("open " + path);
    std::string out;
    char buf[65536];
    for (;;) {
        ssize_t z = ::read(fd, buf, sizeof buf);
        if (z < 0 && errno == EINTR) continue;
        if (z < 0) { ::close(fd); throw std::runtime_error("read " + path); }
        if (!z) break;
        out.append(buf, size_t(z));
    }
    ::close(fd);
    return out;
}

// ---- plan binary serialization -------------------------------------------
static void save_plan_bin(const std::string& path, const superbandfull::Plan& p) {
    int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    superband::require(fd >= 0, "create plan bin " + path);
    superband::selection_write_all(fd, "XSBPLAN1", 8, "plan magic");
    auto put = [&](U v) { superband::selection_write_all(fd, &v, 8, "plan u64"); };
    auto putv = [&](const std::vector<uint8_t>& v) {
        put(v.size()); if (!v.empty()) superband::selection_write_all(fd, v.data(), v.size(), "plan key");
    };
    put(1);
    put(p.n); put(p.m); put(p.k); put(p.descriptors); put(p.terminal_type); put(p.target_rows);
    put(p.bands.size());
    for (const auto& b : p.bands) {
        putv(b.lo); putv(b.hi); put(b.rows); put(b.desc);
    }
    ::close(fd);
}
static superbandfull::Plan load_plan_bin(const std::string& path) {
    int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    superband::require(fd >= 0, "open plan bin " + path);
    char magic[8] = {};
    superband::selection_read_all(fd, magic, 8, "plan magic");
    superband::require(std::memcmp(magic, "XSBPLAN1", 8) == 0, "plan bin magic");
    auto get = [&]() -> U { U v = 0; superband::selection_read_all(fd, &v, 8, "plan u64"); return v; };
    superband::require(get() == 1, "plan bin version");
    superbandfull::Plan p;
    p.n = get(); p.m = get(); p.k = get(); p.descriptors = get(); p.terminal_type = get();
    p.target_rows = get();
    auto getv = [&]() {
        const U n = get();
        std::vector<uint8_t> v(static_cast<size_t>(n));
        if (n) superband::selection_read_all(fd, v.data(), v.size(), "plan key");
        return v;
    };
    const U nb = get();
    p.bands.resize(size_t(nb));
    for (auto& b : p.bands) { b.lo = getv(); b.hi = getv(); b.rows = get(); b.desc = get(); }
    char extra = 0;
    superband::require(::read(fd, &extra, 1) == 0, "plan bin trailing bytes");
    ::close(fd);
    return p;
}
static std::string plan_json(const superbandfull::Plan& p, const std::vector<std::string>& trace) {
    std::string j;
    j += "{\n  \"lane\":\"W33 full-corpus multi-superband plan\",\n";
    j += "  \"n\":" + std::to_string(p.n) + ", \"m\":" + std::to_string(p.m) +
         ", \"k\":" + std::to_string(p.k) + ", \"descriptors\":" + std::to_string(p.descriptors) +
         ", \"terminal_type\":" + std::to_string(p.terminal_type) +
         ", \"target_rows\":" + std::to_string(p.target_rows) + ",\n";
    j += "  \"bands\":[\n";
    for (size_t i = 0; i < p.bands.size(); ++i) {
        const auto& b = p.bands[i];
        j += "    {\"index\":" + std::to_string(i) +
             ", \"lo_hex\":\"" + superband::hex_prefix(b.lo, size_t(-1)) +
             "\", \"hi_hex\":\"" + superband::hex_prefix(b.hi, size_t(-1)) +
             "\", \"planned_rows\":" + std::to_string(b.rows) +
             ", \"planned_descriptors\":" + std::to_string(b.desc) + "}" +
             (i + 1 < p.bands.size() ? "," : "") + "\n";
    }
    j += "  ],\n  \"trace\":[";
    for (size_t i = 0; i < trace.size(); ++i)
        j += (i ? "," : "") + std::string("\"") + trace[i] + "\"";
    j += "]\n}\n";
    return j;
}

static int cmd_plan(int argc, char** argv) {
    if (argc < 3) {
        std::fprintf(stderr, "plan RAW COLS --directory DIR --target-rows N [--out PATH] [--plan-bin PATH]\n");
        return 2;
    }
    const std::string raw = argv[1], cols = argv[2];
    const std::string dirp = arg_after(argc, argv, "--directory");
    superband::require(!dirp.empty(), "plan needs --directory");
    const U target = std::strtoull(arg_after(argc, argv, "--target-rows").c_str(), nullptr, 10);
    superband::require(target > 0, "plan needs a positive --target-rows");
    struct stat st {};
    superband::require(::stat(raw.c_str(), &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0,
                       "plan raw stat");
    const U n_raw = U(st.st_size);
    srdir::Config cfg;
    cfg.cache_pages = 8;
    const double t0 = now_s();
    srdir::Directory dir(dirp, cfg);
    if (has_arg(argc, argv, "--verify-digest")) dir.verify_all(true);
    std::vector<std::string> trace;
    const superbandfull::Plan plan = superbandfull::plan_bands(dir, cols, n_raw, target, trace);
    const std::string out = arg_after(argc, argv, "--out");
    const std::string j = plan_json(plan, trace);
    if (!out.empty()) {
        int fd = ::open(out.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        superband::require(fd >= 0, "create plan json " + out);
        write_all(fd, j.data(), j.size()); ::close(fd);
    } else {
        write_all(STDOUT_FILENO, j.data(), j.size());
    }
    const std::string bin = arg_after(argc, argv, "--plan-bin");
    if (!bin.empty()) save_plan_bin(bin, plan);
    std::fprintf(stderr, "XSBPLAN bands=%zu target_rows=%" PRIu64 " n=%" PRIu64 " desc=%" PRIu64
        " max_band_rows=%" PRIu64 " min_band_rows=%" PRIu64 " wall_s=%.6f\n",
        plan.bands.size(), target, plan.n, plan.descriptors,
        [&] { U m = 0; for (auto& b : plan.bands) m = std::max(m, b.rows); return m; }(),
        [&] { U m = ~U(0); for (auto& b : plan.bands) m = std::min(m, b.rows); return m; }(),
        now_s() - t0);
    return 0;
}

static int cmd_select_all(int argc, char** argv) {
    if (argc < 3) {
        std::fprintf(stderr, "select-all RAW COLS --plan-bin PATH --outdir DIR [--directory DIR] [--summary PATH]\n");
        return 2;
    }
    const std::string raw = argv[1], cols = argv[2];
    const superbandfull::Plan plan = load_plan_bin(arg_after(argc, argv, "--plan-bin"));
    const std::string outdir = arg_after(argc, argv, "--outdir");
    superband::require(!outdir.empty(), "select-all needs --outdir");
    const std::string dirp = arg_after(argc, argv, "--directory");
    std::unique_ptr<srdir::Directory> dirp_ptr;
    if (!dirp.empty()) dirp_ptr = std::make_unique<srdir::Directory>(dirp, srdir::Config{});
    const bool compact = has_arg(argc, argv, "--compact-selection");
    const superbandfull::SelectSummary s =
        superbandfull::select_all(raw, cols, plan, outdir, dirp_ptr.get(), compact);
    std::string j;
    j += "{\n  \"n\":" + std::to_string(s.n) + ", \"m\":" + std::to_string(s.m) +
         ", \"k\":" + std::to_string(s.k) + ", \"descriptors\":" + std::to_string(s.descriptors) +
         ", \"terminal_type\":" + std::to_string(s.terminal_type) +
         ", \"bands\":" + std::to_string(s.bands) +
         ", \"selected_type_records\":" + std::to_string(s.selected_type_records) +
         ", \"selection_file_bytes\":" + std::to_string(s.selection_file_bytes) +
         ", \"compact_selection\":" + std::string(s.compact_selection ? "true" : "false") +
         ", \"census_descriptors\":" + std::to_string(s.census_desc) +
         ", \"census_rows\":" + std::to_string(s.census_rows) +
         ", \"scan_s\":" + std::to_string(s.scan_s) +
         ", \"finalize_s\":" + std::to_string(s.finalize_s) + "\n}\n";
    const std::string sump = arg_after(argc, argv, "--summary");
    if (!sump.empty()) {
        int fd = ::open(sump.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        superband::require(fd >= 0, "create selection summary");
        write_all(fd, j.data(), j.size()); ::close(fd);
    }
    std::fprintf(stderr, "XSB_SELECT_ALL bands=%" PRIu64 " n=%" PRIu64 " descriptors=%" PRIu64
        " type_records=%" PRIu64 " selection_bytes=%" PRIu64 " compact=%d"
        " scan_s=%.6f finalize_s=%.6f\n",
        s.bands, s.n, s.descriptors, s.selected_type_records, s.selection_file_bytes,
        int(s.compact_selection), s.scan_s, s.finalize_s);
    return 0;
}

static int cmd_convert_selection(int argc, char** argv) {
    std::vector<std::string> pos;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--compact" || a == "--raw") continue;
        pos.push_back(a);
    }
    if (pos.size() != 2) {
        std::fprintf(stderr, "convert-selection IN OUT [--compact]\n");
        return 2;
    }
    const bool compact = has_arg(argc, argv, "--compact");
    const superband::SelectionInput in = superband::load_selection_file(pos[0]);
    if (compact) superband::save_selection_file_compact(pos[1], in);
    else superband::save_selection_file(pos[1], in);
    struct stat st {};
    superband::require(::stat(pos[1].c_str(), &st) == 0, "stat converted selection");
    std::fprintf(stderr, "XSB_CONVERT_SELECTION types=%zu compact=%d out_bytes=%" PRIu64 "\n",
                 in.types.size(), int(compact), U(st.st_size));
    return 0;
}

#ifdef PFP_RANK_METADATA_CACHE
static rankcache::Config full_rank_cache_config(int argc, char** argv) {
    rankcache::Config cfg;
    if (const char* c = std::getenv("PFP_RANK_CACHE_PAGES"))
        cfg.cache_pages = std::strtoull(c, nullptr, 10);
    if (const char* c = std::getenv("PFP_RANK_CACHE_CREDIT")) {
        cfg.credit_set = true;
        cfg.credit_bytes = std::strtoull(c, nullptr, 10);
    }
    if (const char* c = std::getenv("PFP_RANK_CACHE_VERIFY"))
        cfg.verify_digest = std::strcmp(c, "1") == 0;
    if (const char* c = std::getenv("PFP_RANK_CACHE_CAP"))
        cfg.max_bytes = std::strtoull(c, nullptr, 10);
    if (has_arg(argc, argv, "--cache-pages"))
        cfg.cache_pages = std::strtoull(arg_ref(argc, argv, "--cache-pages").c_str(), nullptr, 10);
    if (has_arg(argc, argv, "--shared-cache-pages")) {
        cfg.shared_mode = true;
        cfg.cache_pages = std::strtoull(arg_ref(argc, argv, "--shared-cache-pages").c_str(),
                                        nullptr, 10);
    }
    if (has_arg(argc, argv, "--credit")) {
        cfg.credit_set = true;
        cfg.credit_bytes = std::strtoull(arg_ref(argc, argv, "--credit").c_str(), nullptr, 10);
    }
    if (has_arg(argc, argv, "--max-cache-bytes"))
        cfg.max_bytes = std::strtoull(arg_ref(argc, argv, "--max-cache-bytes").c_str(), nullptr, 10);
    if (has_arg(argc, argv, "--verify-cache")) cfg.verify_digest = true;
    return cfg;
}

static int cmd_build_rank_cache_from_selection(int argc, char** argv) {
    std::vector<std::string> pos;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--verify-cache") continue;
        if (a == "--cache-pages" || a == "--shared-cache-pages" || a == "--credit" ||
            a == "--max-cache-bytes") { ++i; continue; }
        if (a.rfind("--", 0) == 0) {
            std::fprintf(stderr, "build-rank-cache-from-selection unknown flag %s\n", a.c_str());
            return 2;
        }
        pos.push_back(a);
    }
    if (pos.size() < 4) {
        std::fprintf(stderr, "build-rank-cache-from-selection RAW COLS OUT SEL0 [SEL1 ...]\n");
        return 2;
    }
    const std::string raw = pos[0], cols = pos[1], out_path = pos[2];
    const rankcache::Config cfg = full_rank_cache_config(argc, argv);
    const double t0 = now_s();
    superband::SelectionStream first(pos[3]);
    const superband::Manifest& fm = first.header.mf;
    const U n = fm.n, m = fm.m, k = fm.k, term = fm.terminal_type;
    superband::require(n > 0 && m > 0 && k > 0 && term < k, "cache selection geometry");
    auto view = superband::SuperbandView::open_columns(raw, cols, rawview::Stop{nullptr, 0});
    superband::require(view->n == n && view->m == m && view->k == k,
                       "cache selection geometry disagrees with columns");
    view->terminal_type = term;
    std::vector<U> head(size_t(k), 0), freq(size_t(k), 0);
    auto ingest = [&](superband::SelectionStream& st) {
        U tp = 0;
        superband::TypeSel t;
        while (st.next(t)) {
            superband::require(t.id < k && t.freq > 0 && t.head >= 1 &&
                               t.head + t.freq - 1 <= m, "cache selection type extent");
            const size_t id = size_t(t.id);
            if (!head[id]) { head[id] = t.head; freq[id] = t.freq; }
            else superband::require(head[id] == t.head && freq[id] == t.freq,
                                    "cache selection inconsistent type head/freq");
            ++tp;
        }
        superband::require(tp == st.type_count(), "cache selection type count");
        st.finish();
    };
    ingest(first);
    for (size_t si = 4; si < pos.size(); ++si) {
        superband::SelectionStream st(pos[si]);
        const auto& mf = st.header.mf;
        superband::require(mf.n == n && mf.m == m && mf.k == k &&
                           mf.terminal_type == term,
                           "cache selection geometry differs across selections");
        ingest(st);
    }
    std::vector<superband::TypeSel> merged;
    for (U id = 0; id < k; ++id) {
        if (!head[size_t(id)]) continue;
        superband::TypeSel t;
        t.id = id; t.head = head[size_t(id)]; t.freq = freq[size_t(id)];
        merged.push_back(t);
    }
    head.clear(); head.shrink_to_fit();
    freq.clear(); freq.shrink_to_fit();
    const double t_sel = now_s();
    std::vector<rankcache::Record> recs;
    std::vector<rankcache::Group> groups;
    U lce_calls = 0, lce_bytes = 0;
    view->compute_rank_closure(merged, recs, groups, lce_calls, lce_bytes);
    const double t_closure = now_s();
    const rankcache::BuildStats bs = rankcache::build(out_path, n, m, k, term,
                                                      recs, groups, cfg);
    const double t_end = now_s();
    std::fprintf(stderr,
        "SUPERBAND_RANK_CACHE_BUILD records=%" PRIu64 " groups=%" PRIu64
        " rmq_values=%" PRIu64 " file_bytes=%" PRIu64 " record_pages=%" PRIu64
        " group_pages=%" PRIu64 " group_payload_bytes=%" PRIu64
        " field_bytes=%" PRIu64 " index_stride=%" PRIu64
        " index_field_bytes=%" PRIu64 " record_index_entries=%" PRIu64
        " group_index_entries=%" PRIu64 " index_bytes=%" PRIu64
        " digest=%" PRIu64 " n=%" PRIu64 " m=%" PRIu64 " k=%" PRIu64
        " terminal_type=%" PRIu64 " selections=%zu union_types=%zu"
        " raw_lce_calls=%" PRIu64 " raw_lce_bytes=%" PRIu64
        " selection_s=%.6f closure_s=%.6f write_s=%.6f total_s=%.6f\n",
        bs.records, bs.groups, bs.rmq_values, bs.file_bytes, bs.record_pages,
        bs.group_pages, bs.group_payload_bytes, bs.field_bytes, bs.index_stride,
        bs.index_field_bytes, bs.record_index_entries, bs.group_index_entries,
        bs.index_bytes, bs.digest, bs.n, bs.m, bs.k, bs.terminal_type,
        pos.size() - 3, merged.size(), lce_calls, lce_bytes,
        t_sel - t0, t_closure - t_sel, t_end - t_closure, t_end - t0);
    if (cfg.verify_digest) {
        rankcache::Config vcfg = cfg;
        vcfg.verify_digest = false;
        rankcache::Reader vr(out_path, vcfg);
        vr.verify_all();
        const auto& h = vr.header();
        std::fprintf(stderr,
            "SUPERBAND_RANK_CACHE_VERIFY_PASS records=%" PRIu64 " groups=%" PRIu64
            " file_bytes=%" PRIu64 " field_bytes=%" PRIu64
            " record_pages=%" PRIu64 " group_pages=%" PRIu64
            " index_stride=%" PRIu64 " record_index_entries=%" PRIu64
            " group_index_entries=%" PRIu64 " index_bytes=%" PRIu64
            " page_loads=%" PRIu64 " page_bytes=%" PRIu64 " digest=%" PRIu64 "\n",
            h.records, h.groups, vr.file_bytes(), h.field_bytes, h.record_pages,
            h.group_pages, h.index_stride, h.record_index_entries,
            h.group_index_entries, vr.index_bytes(), vr.page_loads(),
            vr.page_bytes_read(), h.digest);
    }
    return 0;
}

static int cmd_shared_rank_probe(int argc, char** argv) {
    std::vector<std::string> pos;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--shared-cache-pages" || a == "--cache-pages" || a == "--credit" ||
            a == "--max-cache-bytes") { ++i; continue; }
        pos.push_back(a);
    }
    if (pos.size() < 4) {
        std::fprintf(stderr, "shared-rank-probe RAW COLS CACHE SEL0 [SEL1 ...]\n");
        return 2;
    }
    const std::string raw = pos[0], cols = pos[1], cache_path = pos[2];
    rankcache::Config cfg = full_rank_cache_config(argc, argv);
    if (!cfg.shared_mode) cfg.shared_mode = true;
    rankcache::Reader rc(cache_path, cfg);
    const double t0 = now_s();
    const U pl0 = rc.page_loads(), pb0 = rc.page_bytes_read();
    U hits = 0, misses = 0, records_cached = 0, records_computed = 0, groups_cached = 0;
    double view_s = 0, rank_s = 0;
    U store_bytes = 0, retained_sum = 0, head_bytes_sum = 0, closure_bytes_sum = 0;
    // A dense full-partition union cache (records == m, ranks 1..m) decodes one
    // compact in-process SharedStore reused across every band; each band keeps
    // only bounded head_ranks/head_end + closure bitset metadata.  Sparse or
    // partial caches keep the streaming Reader path unchanged.
    if (rc.header().records == rc.header().m) {
        const double ts0 = now_s();
        rankcache::SharedStore store(rc);
        store_bytes = store.bytes();
        for (size_t si = 3; si < pos.size(); ++si) {
            superband::SelectionStream st(pos[si]);
            const superband::SuperbandView v(raw, cols, st, rawview::Stop{nullptr, 0},
                                             nullptr, nullptr, false, true, &store);
            view_s += v.open_s + v.edge_s + v.boundary_s + v.rank_s;
            rank_s += v.rank_s;
            hits += v.rank_cache_hits;
            misses += v.rank_cache_misses;
            records_cached += v.rank_cache_records_cached;
            records_computed += v.rank_cache_records_computed;
            groups_cached += v.rank_cache_groups_cached;
            const U head_b = v.head_ranks.capacity() * sizeof(U) +
                           v.head_ranks32.capacity() * sizeof(uint32_t) +
                           v.head_end32.capacity() * sizeof(uint32_t);
            const U closure_b = v.closure_bits.capacity() * sizeof(uint64_t);
            retained_sum += v.metadata_bytes();
            head_bytes_sum += head_b;
            closure_bytes_sum += closure_b;
            std::fprintf(stderr,
                "PFP_SUPERBAND_SHARED_STORE_BAND index=%zu rows=%" PRIu64 " types=%zu"
                " ranks=%" PRIu64 " metadata_bytes=%" PRIu64 " head_bytes=%" PRIu64
                " closure_bytes=%" PRIu64 " rank_s=%.6f view_s=%.6f\n",
                si - 3, v.manifest().rows, v.head_count(), v.manifest().rank_count,
                v.metadata_bytes(), head_b, closure_b, v.rank_s,
                v.open_s + v.edge_s + v.boundary_s + v.rank_s);
        }
        const double t_end = now_s();
        std::fprintf(stderr,
            "PFP_SUPERBAND_SHARED_PROBE bands=%zu entries=%" PRIu64 " records=%" PRIu64
            " groups=%" PRIu64 " cache_pages=%" PRIu64 " page_loads=%" PRIu64
            " page_bytes=%" PRIu64 " hits=%" PRIu64 " misses=%" PRIu64
            " records_cached=%" PRIu64 " records_computed=%" PRIu64
            " groups_cached=%" PRIu64 " view_s=%.6f rank_s=%.6f total_s=%.6f"
            " store_bytes=%" PRIu64 " retained_metadata_bytes_sum=%" PRIu64
            " head_bytes_sum=%" PRIu64 " closure_bytes_sum=%" PRIu64
            " store_load_page_loads=%" PRIu64 " store_load_page_bytes=%" PRIu64 "\n",
            pos.size() - 3, rc.header().record_index_entries + rc.header().group_index_entries,
            rc.header().records, rc.header().groups, cfg.cache_pages,
            rc.page_loads() - pl0, rc.page_bytes_read() - pb0, hits, misses,
            records_cached, records_computed, groups_cached, view_s, rank_s, t_end - ts0,
            store_bytes, retained_sum, head_bytes_sum, closure_bytes_sum,
            store.stats().load_page_loads, store.stats().load_page_bytes);
        return 0;
    }
    for (size_t si = 3; si < pos.size(); ++si) {
        const superband::SelectionInput sel = superband::load_selection_file(pos[si]);
        const superband::SuperbandView v(raw, cols, sel, rawview::Stop{nullptr, 0},
                                         nullptr, nullptr, false, true, &rc);
        view_s += v.open_s + v.edge_s + v.boundary_s + v.rank_s;
        rank_s += v.rank_s;
        hits += v.rank_cache_hits; misses += v.rank_cache_misses;
        records_cached += v.rank_cache_records_cached;
        records_computed += v.rank_cache_records_computed;
        groups_cached += v.rank_cache_groups_cached;
    }
    const double t_end = now_s();
    std::fprintf(stderr,
        "PFP_SUPERBAND_SHARED_PROBE bands=%zu entries=%" PRIu64 " records=%" PRIu64
        " groups=%" PRIu64 " cache_pages=%" PRIu64 " page_loads=%" PRIu64
        " page_bytes=%" PRIu64 " hits=%" PRIu64 " misses=%" PRIu64
        " records_cached=%" PRIu64 " records_computed=%" PRIu64
        " groups_cached=%" PRIu64 " view_s=%.6f rank_s=%.6f total_s=%.6f\n",
        pos.size() - 3, rc.header().record_index_entries + rc.header().group_index_entries,
        rc.header().records, rc.header().groups, cfg.cache_pages,
        rc.page_loads() - pl0, rc.page_bytes_read() - pb0, hits, misses,
        records_cached, records_computed, groups_cached, view_s, rank_s, t_end - t0);
    return 0;
}
#endif

// ---- N-way group stitch ---------------------------------------------------

struct MemberRef {
    unsigned id = 0, codec = 0;
    U off = 0, bytes = 0, count = 0;
    uint32_t checksum = 0;
};
struct GroupFile {
    std::string path;
    int fd = -1;
    U n = 0, k = 0, r = 0, count = 0, flags = 0, length = 0;
    std::vector<MemberRef> ms;
    ~GroupFile() { if (fd >= 0) ::close(fd); }
    const MemberRef* find(unsigned id) const {
        for (const auto& m : ms) if (m.id == id) return &m;
        return nullptr;
    }
    const MemberRef& at(unsigned id) const {
        const MemberRef* m = find(id);
        superband::require(m != nullptr, "group " + path + " lacks m" + std::to_string(id));
        return *m;
    }
    std::vector<uint8_t> bytes(const MemberRef& m) const {
        std::vector<uint8_t> b(static_cast<size_t>(m.bytes));
        if (m.bytes) pread_all(fd, b.data(), b.size(), m.off);
        return b;
    }
};

static void open_group(GroupFile& g, const std::string& path) {
    g.path = path;
    g.fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    superband::require(g.fd >= 0, "open group " + path);
    struct stat st {};
    superband::require(::fstat(g.fd, &st) == 0 && S_ISREG(st.st_mode), "stat group " + path);
    g.length = U(st.st_size);
    unsigned char h[64];
    superband::require(g.length >= 64 + 40 * 7, "group too short");
    pread_all(g.fd, h, 64, 0);
    superband::require(std::memcmp(h, "SXI2", 4) == 0, "group not SXI2");
    g.k = sxi::get(h + 16);
    g.r = sxi::get(h + 24);
    g.n = sxi::get(h + 8);
    g.count = sxi::get(h + 32, 4);
    const U hs = sxi::get(h + 36, 4);
    g.length = sxi::get(h + 40);
    g.flags = sxi::get(h + 48);
    superband::require(sxi::get(h + 4, 4) == 10, "group not SXI2 v10");
    superband::require(g.count == 7 && hs == 64 + 40 * g.count, "group member count/header size");
    superband::require(sxi::get(h + 60, 4) == 0, "group header reserve nonzero");
    std::vector<unsigned char> dir(40 * size_t(g.count));
    pread_all(g.fd, dir.data(), dir.size(), g.length - dir.size());
    uint32_t want = sxi::get(h + 56, 4);
    sxi::put(h + 56, 0, 4);
    uint32_t cs = sxi::crc(~0u, h, 64);
    cs = sxi::crc(cs, dir.data(), dir.size());
    superband::require(~cs == want, "group header CRC mismatch");
    for (U i = 0; i < g.count; ++i) {
        const unsigned char* d = dir.data() + 40 * i;
        MemberRef m;
        m.id = unsigned(sxi::get(d, 4));
        m.codec = unsigned(sxi::get(d + 4, 4));
        m.off = sxi::get(d + 8);
        m.bytes = sxi::get(d + 16);
        m.count = sxi::get(d + 24);
        m.checksum = uint32_t(sxi::get(d + 32, 4));
        superband::require(m.off + m.bytes <= g.length, "group member outside container");
        g.ms.push_back(m);
    }
    const std::vector<unsigned> ids = g.ms[0].id == 1
        ? std::vector<unsigned>{1, 4, 7, 10, 11, 12, 13}
        : std::vector<unsigned>{};
    superband::require(g.ms.size() == 7 && ids.size() == 7, "group member set");
    for (size_t i = 0; i < 7; ++i) superband::require(g.ms[i].id == ids[i], "group member id order");
}

struct BitWriter {
    std::vector<uint8_t> buf;
    uint64_t nbits = 0;
    void ensure() {
        const size_t need = size_t((nbits >> 3) + 1);
        if (buf.size() < need) buf.resize(need, 0);
    }
    void putbit(unsigned b) {
        if (b) { ensure(); buf[size_t(nbits >> 3)] |= uint8_t(1u << (nbits & 7)); }
        ++nbits;
    }
    void msb(uint64_t v, unsigned w) {
        for (int i = int(w) - 1; i >= 0; --i) putbit(unsigned((v >> i) & 1));
    }
    void zeros(uint64_t k) { nbits += k; }
    std::vector<uint8_t> bytes() {
        const size_t n = size_t((nbits + 7) >> 3);
        if (buf.size() < n) buf.resize(n, 0);
        buf.resize(n);
        return buf;
    }
};
struct BitReader {
    const uint8_t* data = nullptr;
    uint64_t nbits = 0, pos = 0;
    unsigned bit() {
        superband::require(pos < nbits, "m1 bitstream exhausted");
        const unsigned v = (data[pos >> 3] >> (pos & 7)) & 1u;
        ++pos;
        return v;
    }
};

struct M1Code {
    std::array<uint8_t, 256> lens{};
    std::array<uint64_t, 256> codes{};
    std::array<uint64_t, 64> first_code{};
    std::array<int, 64> first_index{};
    std::array<int, 64> count{};
    std::array<int, 256> sorted_syms{};
    unsigned max_len = 0;
    void build(const uint8_t* lp) {
        lens.fill(0);
        for (unsigned s = 0; s < 256; ++s) {
            lens[s] = lp[s];
            superband::require(lens[s] >= 1 && lens[s] <= 63, "m1 codebook not total");
            max_len = std::max<unsigned>(max_len, lens[s]);
        }
        std::array<int, 256> order{};
        for (unsigned s = 0; s < 256; ++s) order[s] = int(s);
        std::sort(order.begin(), order.end(), [&](int a, int b) {
            if (lens[size_t(a)] != lens[size_t(b)]) return lens[size_t(a)] < lens[size_t(b)];
            return a < b;
        });
        first_code.fill(0); first_index.fill(0); count.fill(0);
        uint64_t code = 0; unsigned prev = 0;
        for (int i = 0; i < 256; ++i) {
            const unsigned s = unsigned(order[size_t(i)]);
            const unsigned ln = lens[s];
            code <<= (ln - prev);
            superband::require(code < (uint64_t(1) << ln), "m1 canonical code oversubscribed");
            codes[s] = code;
            sorted_syms[size_t(i)] = int(s);
            if (!count[ln]) { first_code[ln] = code; first_index[ln] = i; }
            ++count[ln];
            ++code; prev = ln;
        }
    }
};

struct M1Encoder {
    M1Code code;
    std::vector<uint8_t> payload;   // starts with the 2336-byte header
    std::vector<std::pair<uint8_t, uint64_t>> block_runs;
    std::vector<std::array<uint64_t, 2>> directory;
    uint64_t payload_off = 0;
    uint64_t total_runs = 0;
    void begin(const uint8_t* header2336) {
        payload.clear();
        payload.reserve(1 << 20);
        payload.insert(payload.end(), header2336, header2336 + 2336);
        code.build(header2336 + 2048);
        block_runs.clear(); block_runs.reserve(1024);
        directory.clear();
        payload_off = 0;
        total_runs = 0;
    }
    void flush_block() {
        if (block_runs.empty()) return;
        BitWriter hw, lw;
        for (const auto& r : block_runs) {
            hw.msb(code.codes[r.first], code.lens[r.first]);
            const uint64_t v = r.second;
            superband::require(v > 0, "zero run length");
            const unsigned w = unsigned(64 - __builtin_clzll(v));
            lw.zeros(w - 1);
            lw.msb(v, w);
        }
        superband::require(hw.nbits <= 65535 && lw.nbits <= 65535, "m1 block bit count overflow");
        const auto hb = hw.bytes();
        const auto lb = lw.bytes();
        directory.push_back({payload_off, hw.nbits | (lw.nbits << 32)});
        payload.insert(payload.end(), hb.begin(), hb.end());
        payload.insert(payload.end(), lb.begin(), lb.end());
        const size_t pad = (8 - ((hb.size() + lb.size()) & 7)) & 7;
        payload.insert(payload.end(), pad, 0);
        payload_off += hb.size() + lb.size() + pad;
        block_runs.clear();
    }
    void push(uint8_t sym, uint64_t len) {
        block_runs.push_back({sym, len});
        ++total_runs;
        if (block_runs.size() == 1024) flush_block();
    }
    void finish() {
        if (!block_runs.empty()) flush_block();
        for (const auto& d : directory) {
            unsigned char b[16];
            sxi::put(b, d[0]); sxi::put(b + 8, d[1]);
            payload.insert(payload.end(), b, b + 16);
        }
    }
};

struct StitchResult {
    std::vector<uint8_t> m1, m11, m12, m13;
    uint64_t total_runs = 0;
    uint64_t m13_total = 0;
    uint64_t m12_entries = 0;
    uint64_t m11_samples = 0;
    uint64_t fixes_applied = 0;
};

static void decode_m1_into(const GroupFile& g, const MemberRef& m, M1Encoder& enc) {
    const auto m1 = g.bytes(m);
    const uint64_t runs = m.count;
    superband::require(m1.size() >= 2336, "m1 shorter than header");
    superband::require(m1.size() >= 2336 + 16 * ((runs + 1023) / 1024), "m1 directory extent");
    const uint64_t nblocks = (runs + 1023) / 1024;
    const size_t dir_at = m1.size() - 16 * nblocks;
    const size_t payload_end = dir_at - 2336;
    M1Code code;
    code.build(m1.data() + 2048);
    for (uint64_t b = 0; b < nblocks; ++b) {
        uint64_t po = 0, bits = 0;
        {
            unsigned char d[16];
            std::memcpy(d, m1.data() + dir_at + 16 * b, 16);
            po = sxi::get(d); bits = sxi::get(d + 8);
        }
        const uint64_t next_po = (b + 1 < nblocks)
            ? [&] { unsigned char d[16]; std::memcpy(d, m1.data() + dir_at + 16 * (b + 1), 8); return sxi::get(d); }()
            : payload_end;
        superband::require(next_po >= po && next_po <= payload_end, "m1 block payload extent");
        const uint64_t hbits = bits & 0xFFFFFFFFull, lbits = bits >> 32;
        superband::require(hbits <= 65535 && lbits <= 65535, "m1 block bit count overflow");
        const uint64_t hbytes = (hbits + 7) / 8, lbytes = (lbits + 7) / 8;
        superband::require(next_po - po == ((hbytes + lbytes + 7) / 8) * 8, "m1 block byte extent");
        const uint8_t* block = m1.data() + 2336 + po;
        BitReader hr{block, hbits, 0};
        std::vector<std::pair<uint8_t, uint64_t>> rr;
        const uint64_t expected = std::min<uint64_t>(1024, runs - b * 1024);
        rr.reserve(size_t(expected));
        while (hr.pos < hr.nbits) {
            uint64_t codev = 0;
            int sym = -1;
            for (unsigned ln = 1; ln <= code.max_len; ++ln) {
                codev = (codev << 1) | hr.bit();
                if (ln <= 63 && code.count[ln] &&
                    codev >= code.first_code[ln] &&
                    codev - code.first_code[ln] < uint64_t(code.count[ln])) {
                    sym = code.sorted_syms[size_t(code.first_index[ln]) +
                                          size_t(codev - code.first_code[ln])];
                    break;
                }
            }
            superband::require(sym >= 0, "m1 invalid canonical code");
            rr.push_back({uint8_t(sym), 0});
        }
        superband::require(hr.pos == hr.nbits && rr.size() == expected, "m1 block head extent/runs");
        BitReader lr{block + hbytes, lbits, 0};
        for (auto& item : rr) {
            uint64_t z = 0;
            while (lr.bit() == 0) ++z;
            const unsigned w = unsigned(z + 1);
            uint64_t v = 1;
            for (unsigned i = 0; i + 1 < w; ++i) v = (v << 1) | lr.bit();
            item.second = v;
        }
        superband::require(lr.pos == lr.nbits, "m1 block length bit extent");
        for (const auto& r : rr) enc.push(r.first, r.second);
    }
    superband::require(enc.total_runs <= (1ull << 40), "m1 run total overflow");
}

static StitchResult stitch_all(const std::vector<std::string>& group_paths,
                               const std::string& carry_final_path,
                               U expected_rows, U expected_last_row, bool require_end,
                               bool& out_flags_valid, U& out_flags) {
    superband::require(!group_paths.empty(), "stitch needs groups");
    const bool term = true;
    const superband::CarryHeader carry = superband::load_carry_header(carry_final_path, term);
    std::vector<std::unique_ptr<GroupFile>> groups;
    for (const auto& p : group_paths) {
        groups.emplace_back(new GroupFile());
        open_group(*groups.back(), p);
    }
    const U n = groups[0]->n;
    U total_runs = 0;
    std::vector<U> row_base(groups.size()), group_runs(groups.size());
    std::vector<U> group_m12_row(groups.size());
    for (size_t i = 0; i < groups.size(); ++i) {
        const GroupFile& g = *groups[i];
        superband::require(g.n == n && g.k == 1, "group corpus geometry");
        const auto m12 = g.bytes(g.at(12));
        superband::require(m12.size() >= 64, "group m12 header");
        const U m12_runs = sxi::get(m12.data() + 16);
        const U m12_row = sxi::get(m12.data() + 24);
        const U local_runs = g.at(10).count;
        superband::require(m12_runs == local_runs && g.at(1).count == local_runs,
                           "group run totals disagree");
        superband::require(g.r == total_runs + local_runs, "group global run total");
        group_m12_row[i] = m12_row;
        row_base[i] = (i == 0) ? 0 : group_m12_row[i - 1];
        group_runs[i] = local_runs;
        total_runs += local_runs;
    }
    superband::require(group_m12_row.back() == expected_last_row, "group rows total != expected last row");
    superband::require(n == expected_rows, "group header n != expected rows");
    superband::require(carry.n == n, "final carry corpus extent");
    superband::require(carry.row_base == expected_last_row, "final carry row_base");
    superband::require(carry.run_base == total_runs, "final carry run_base");
    out_flags = groups.back()->flags;
    if (require_end) superband::require(out_flags & 1, "last group does not claim end of stream");
    out_flags_valid = true;

    // m1: decode every group's blocks and regroup on the global 1024-run grid.
    M1Encoder enc;
    {
        const auto h0 = groups[0]->bytes(groups[0]->at(1));
        superband::require(h0.size() >= 2336, "group0 m1 header");
        enc.begin(h0.data());
        for (const auto& gp : groups) {
            const auto m1 = gp->bytes(gp->at(1));
            superband::require(m1.size() >= 2336, "group m1 header");
            superband::require(std::memcmp(m1.data(), h0.data(), 2336) == 0,
                               "group m1 codebooks disagree");
            superband::require(gp->at(1).count == gp->at(10).count, "m1 count != m10 count");
            decode_m1_into(*gp, gp->at(1), enc);
        }
        enc.finish();
        superband::require(enc.total_runs == total_runs, "m1 decoded run total");
    }
    StitchResult R;
    R.m1 = std::move(enc.payload);
    R.total_runs = total_runs;

    // m4/m7 constants.
    for (size_t i = 1; i < groups.size(); ++i) {
        for (unsigned id : {4u, 7u}) {
            superband::require(groups[i]->bytes(groups[i]->at(id)) ==
                               groups[0]->bytes(groups[0]->at(id)),
                               "group m4/m7 constants disagree");
        }
    }
    for (const auto& gp : groups) {
        superband::require(gp->at(10).bytes == 0 && gp->at(10).count == gp->at(1).count,
                           "group m10 is not empty/run count");
    }

    // m11: per-group sampled tail positions at one global stride.
    {
        U stride = 0;
        std::vector<uint64_t> vals;
        for (const auto& gp : groups) {
            const auto p = gp->bytes(gp->at(11));
            superband::require(p.size() >= 16, "group m11 header");
            const U st = sxi::get(p.data()), cnt = sxi::get(p.data() + 8);
            superband::require(p.size() == 16 + 8 * cnt, "group m11 length");
            superband::require(st >= 1 && st <= 63, "group m11 stride range");
            if (!stride) stride = st;
            superband::require(st == stride, "group m11 mixed strides");
            for (U j = 0; j < cnt; ++j) vals.push_back(sxi::get(p.data() + 16 + 8 * j));
        }
        const U every = U(1) << stride;
        const U want = (total_runs + every - 1) / every;
        superband::require(vals.size() == want, "m11 sample total != ceil(runs/every)");
        unsigned char h[16];
        sxi::put(h, stride); sxi::put(h + 8, vals.size());
        R.m11.insert(R.m11.end(), h, h + 16);
        for (U v : vals) {
            unsigned char b[8]; sxi::put(b, v);
            R.m11.insert(R.m11.end(), b, b + 8);
        }
        R.m11_samples = vals.size();
    }

    // m12: concatenated run-start rows.
    {
        std::vector<uint64_t> entries;
        for (const auto& gp : groups) {
            const auto p = gp->bytes(gp->at(12));
            const U stride = sxi::get(p.data()), cnt = sxi::get(p.data() + 8);
            const U runs = sxi::get(p.data() + 16), row = sxi::get(p.data() + 24);
            const U l2s = sxi::get(p.data() + 32), l2 = sxi::get(p.data() + 40);
            const U head = sxi::get(p.data() + 48), body = sxi::get(p.data() + 56);
            superband::require(stride == 1024 && l2s == 65536 && head == 64 &&
                body == 64 + 8 * l2 && l2 == (runs + l2s - 1) / l2s,
                "group m12 header geometry");
            superband::require(p.size() == body + 8 * cnt, "group m12 length");
            (void)row;
            for (U j = 0; j < cnt; ++j) entries.push_back(sxi::get(p.data() + body + 8 * j));
        }
        const U want = (total_runs + 1023) / 1024;
        superband::require(entries.size() == want, "m12 run-start count");
        for (size_t i = 1; i < entries.size(); ++i)
            superband::require(entries[i] > entries[i - 1], "m12 run-start rows not ascending");
        const U l2 = (total_runs + 65535) / 65536;
        unsigned char h[64];
        sxi::put(h, 1024); sxi::put(h + 8, entries.size()); sxi::put(h + 16, total_runs);
        sxi::put(h + 24, expected_last_row); sxi::put(h + 32, 65536); sxi::put(h + 40, l2);
        sxi::put(h + 48, 64); sxi::put(h + 56, 64 + 8 * l2);
        R.m12.insert(R.m12.end(), h, h + 64);
        for (U j = 0; j < l2; ++j) {
            unsigned char b[8]; sxi::put(b, entries[size_t(j * 64)]);
            R.m12.insert(R.m12.end(), b, b + 8);
        }
        for (U v : entries) {
            unsigned char b[8]; sxi::put(b, v);
            R.m12.insert(R.m12.end(), b, b + 8);
        }
        R.m12_entries = entries.size();
    }

    // m13: concatenate per-symbol entries, apply the final carry's repairs.
    struct FixKey {
        U owner, run; unsigned sym;
        bool operator<(const FixKey& o) const {
            if (owner != o.owner) return owner < o.owner;
            if (sym != o.sym) return sym < o.sym;
            return run < o.run;
        }
    };
    struct E13 { uint64_t cum, run, stride; bool last_in_group; size_t group; };
    std::array<std::vector<E13>, 256> entries;
    std::array<U, 256> final_occ{};
    for (unsigned c = 0; c < 256; ++c) final_occ[c] = carry.occ[c];
    std::map<FixKey, uint64_t> fixes;
    for (const auto& f : carry.fixes) {
        superband::require(f[2] < 256, "carried repair symbol extent");
        fixes[{f[0], f[1], unsigned(f[2])}] = f[3];
    }
    for (size_t gi = 0; gi < groups.size(); ++gi) {
        const auto p = groups[gi]->bytes(groups[gi]->at(13));
        superband::require(p.size() >= 72 + 8 * (256 + 257), "group m13 header extent");
        const U occ = sxi::get(p.data()), gap = sxi::get(p.data() + 8);
        const U nsym = sxi::get(p.data() + 16), l2s = sxi::get(p.data() + 24);
        const U total = sxi::get(p.data() + 32), row = sxi::get(p.data() + 40);
        const U runs = sxi::get(p.data() + 48), entoff = sxi::get(p.data() + 56);
        const U l2off = sxi::get(p.data() + 64);
        superband::require(occ == 256 && gap == 1024 && nsym == 256 && l2s == 512,
                           "group m13 header constants");
        superband::require(l2off == 72 + 8 * (256 + 257), "group m13 l2 offset");
        superband::require(runs == group_runs[gi] && row == group_m12_row[gi], "group m13 runs/row");
        std::array<U, 256> counts{};
        std::array<U, 257> offs{};
        U sumc = 0;
        for (unsigned c = 0; c < 256; ++c) {
            counts[c] = sxi::get(p.data() + 72 + 8 * c);
            sumc += counts[c];
        }
        for (unsigned c = 0; c < 257; ++c) offs[c] = sxi::get(p.data() + 72 + 8 * (256 + c));
        superband::require(sumc == total && offs[256] == total, "group m13 counts/total");
        for (unsigned c = 0; c < 256; ++c)
            superband::require(offs[c + 1] == offs[c] + counts[c], "group m13 per-symbol offsets");
        U l2total = 0;
        for (unsigned c = 0; c < 256; ++c) l2total += (counts[c] + 511) / 512;
        superband::require(entoff == l2off + 16 * l2total, "group m13 entoff");
        superband::require(p.size() == entoff + 24 * total, "group m13 length");
        for (unsigned c = 0; c < 256; ++c) {
            const U base = entoff + 24 * offs[c];
            for (U j = 0; j < counts[c]; ++j) {
                E13 e;
                e.cum = sxi::get(p.data() + base + 24 * j);
                e.run = sxi::get(p.data() + base + 24 * j + 8);
                e.stride = sxi::get(p.data() + base + 24 * j + 16);
                e.group = gi;
                e.last_in_group = (j + 1 == counts[c]);
                entries[c].push_back(e);
            }
        }
    }
    U fixes_applied = 0;
    for (unsigned c = 0; c < 256; ++c) {
        auto& v = entries[c];
        for (size_t i = 0; i < v.size(); ++i) {
            if (!v[i].last_in_group) continue;
            const size_t gi = v[i].group;
            if (gi + 1 == groups.size()) continue; // final group closes against corpus end
            const FixKey key{row_base[gi], v[i].run, c};
            auto it = fixes.find(key);
            superband::require(it != fixes.end(),
                "missing m13 repair for group " + std::to_string(gi) + " symbol " +
                std::to_string(c) + " run " + std::to_string(v[i].run));
            superband::require(it->second <= 65535, "m13 repair stride overflows uint16");
            v[i].stride = it->second;
            fixes.erase(it);
            ++fixes_applied;
        }
        for (size_t i = 1; i < v.size(); ++i)
            superband::require(v[i - 1].run < v[i].run, "m13 symbol run column not ascending");
        for (const auto& e : v) superband::require(e.stride <= 65535, "m13 stride overflow");
    }
    superband::require(fixes.empty(), "unapplied m13 repairs in final carry");
    R.fixes_applied = fixes_applied;
    U counts_out[256] = {};
    U total_out = 0;
    for (unsigned c = 0; c < 256; ++c) {
        counts_out[c] = entries[c].size();
        total_out += counts_out[c];
    }
    U l2total = 0;
    for (unsigned c = 0; c < 256; ++c) l2total += (counts_out[c] + 511) / 512;
    const U l2off = 72 + 8 * (256 + 257);
    const U entoff = l2off + 16 * l2total;
    {
        unsigned char h[72];
        const U vals[9] = {256, 1024, 256, 512, total_out, expected_last_row, total_runs, entoff, l2off};
        for (int i = 0; i < 9; ++i) sxi::put(h + 8 * i, vals[i]);
        R.m13.insert(R.m13.end(), h, h + 72);
        for (unsigned c = 0; c < 256; ++c) {
            unsigned char b[8]; sxi::put(b, counts_out[c]);
            R.m13.insert(R.m13.end(), b, b + 8);
        }
        U off = 0;
        for (unsigned c = 0; c < 257; ++c) {
            unsigned char b[8]; sxi::put(b, off);
            R.m13.insert(R.m13.end(), b, b + 8);
            if (c < 256) off += counts_out[c];
        }
        for (unsigned c = 0; c < 256; ++c) {
            for (size_t j = 0; j < entries[c].size(); j += 512) {
                unsigned char b[16];
                sxi::put(b, entries[c][j].cum);
                sxi::put(b + 8, entries[c][j].run);
                R.m13.insert(R.m13.end(), b, b + 16);
            }
        }
        for (unsigned c = 0; c < 256; ++c)
            for (const auto& e : entries[c]) {
                unsigned char b[24];
                sxi::put(b, e.cum); sxi::put(b + 8, e.run); sxi::put(b + 16, e.stride);
                R.m13.insert(R.m13.end(), b, b + 24);
            }
        superband::require(R.m13.size() == entoff + 24 * total_out, "stitched m13 length");
    }
    R.m13_total = total_out;
    return R;
}

static void write_group_container(const std::string& out_path,
                                  const std::vector<std::pair<unsigned, std::pair<unsigned, std::vector<uint8_t>>>>& members,
                                  const std::vector<U>& counts, U n_rows, U total_runs, U flags) {
    superband::require(members.size() == 7, "synthetic group member count");
    struct MO { unsigned id, codec; U off, bytes, count, checksum; std::vector<uint8_t> payload; };
    std::vector<MO> ms;
    U cursor = 64;
    for (size_t i = 0; i < members.size(); ++i) {
        MO m;
        m.id = members[i].first;
        m.codec = members[i].second.first;
        m.payload = members[i].second.second;
        m.off = (cursor + 7) / 8 * 8;
        m.bytes = m.payload.size();
        m.count = counts[i];
        uint32_t c = sxi::crc(~0u, m.payload.data(), m.payload.size());
        m.checksum = ~c;
        cursor = m.off + m.bytes;
        ms.push_back(std::move(m));
    }
    const U dir_off = (cursor + 7) / 8 * 8;
    const U length = dir_off + 40 * 7;
    std::vector<unsigned char> dir(40 * 7, 0);
    for (size_t i = 0; i < 7; ++i) {
        unsigned char* d = dir.data() + 40 * i;
        sxi::put(d, ms[i].id, 4);
        sxi::put(d + 4, ms[i].codec, 4);
        sxi::put(d + 8, ms[i].off);
        sxi::put(d + 16, ms[i].bytes);
        sxi::put(d + 24, ms[i].count);
        sxi::put(d + 32, ms[i].checksum, 4);
    }
    unsigned char h[64] = {};
    std::memcpy(h, "SXI2", 4);
    sxi::put(h + 4, 10, 4);
    sxi::put(h + 8, n_rows);
    sxi::put(h + 16, 1);
    sxi::put(h + 24, total_runs);
    sxi::put(h + 32, 7, 4);
    sxi::put(h + 36, 64 + 40 * 7, 4);
    sxi::put(h + 40, length);
    sxi::put(h + 48, flags);
    sxi::put(h + 56, 0, 4);
    uint32_t cs = sxi::crc(~0u, h, 64);
    cs = sxi::crc(cs, dir.data(), dir.size());
    sxi::put(h + 56, ~cs, 4);
    int fd = ::open(out_path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    superband::require(fd >= 0, "create stitched group " + out_path);
    pwrite_all(fd, h, 64, 0);
    std::vector<uint8_t> zeros(64, 0);
    auto put_zeros = [&](U from, U to) {
        while (from < to) {
            const size_t z = size_t(std::min<U>(to - from, zeros.size()));
            pwrite_all(fd, zeros.data(), z, from);
            from += z;
        }
    };
    U at = 64;
    for (const auto& m : ms) {
        if (m.off > at) { put_zeros(at, m.off); at = m.off; }
        if (!m.payload.empty()) pwrite_all(fd, m.payload.data(), m.payload.size(), m.off);
        at = m.off + m.bytes;
    }
    if (dir_off > at) { put_zeros(at, dir_off); at = dir_off; }
    pwrite_all(fd, dir.data(), dir.size(), dir_off);
    ::fsync(fd);
    ::close(fd);
}

static void write_empty_fix_carry(const std::string& path, const superband::CarryHeader& c) {
    std::vector<uint64_t> w;
    w.push_back(superband::CARRY_ROWGRP_MAGIC);
    w.push_back(superband::CARRY_ROWGRP_VERSION);
    w.push_back(c.n); w.push_back(c.row_base); w.push_back(c.run_base); w.push_back(c.prev);
    w.push_back(c.open ? 1 : 0); w.push_back(c.c);
    w.push_back(c.len); w.push_back(c.h); w.push_back(c.t); w.push_back(c.top); w.push_back(c.interior);
    w.push_back(c.first ? 1 : 0); w.push_back(uint64_t(c.m)); w.push_back(uint64_t(int64_t(c.p)));
    w.push_back(c.p_sa_last); w.push_back(c.previous_interior); w.push_back(c.idx_row);
    w.push_back(0); // empty fixes
    w.push_back(c.boundary_fresh ? 1 : 0);
    w.resize(21 + 8 * 256, 0);
    int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    superband::require(fd >= 0, "create empty-fix carry " + path);
    write_all(fd, w.data(), w.size() * 8);
    ::close(fd);
}

static int cmd_stitch_groups(int argc, char** argv) {
    if (argc < 3) {
        std::fprintf(stderr, "stitch-groups OUT GROUP0 [GROUP1 ...] --carry-final PATH --rows N [--carry-out PATH]\n");
        return 2;
    }
    const std::string out = argv[1];
    std::vector<std::string> groups;
    for (int i = 2; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--partial") continue;
        if (a.size() >= 2 && a[0] == '-' && a[1] == '-') { ++i; continue; } // option + value
        groups.push_back(a);
    }
    const std::string carry_final = arg_after(argc, argv, "--carry-final");
    const U rows = std::strtoull(arg_after(argc, argv, "--rows").c_str(), nullptr, 10);
    const std::string last_s = arg_after(argc, argv, "--last-row");
    const U last_row = last_s.empty() ? rows : std::strtoull(last_s.c_str(), nullptr, 10);
    superband::require(!carry_final.empty() && rows > 0 && last_row > 0,
                       "stitch-groups needs --carry-final and --rows");
    const double t0 = now_s();
    bool flags_valid = false;
    U flags = 0;
    const bool partial = has_arg(argc, argv, "--partial");
    const StitchResult R = stitch_all(groups, carry_final, rows, last_row, !partial, flags_valid, flags);
    superband::require(flags_valid, "stitch flags");
    const superband::CarryHeader carry = superband::load_carry_header(carry_final, true);
    // Read m4/m7 from group0 through the first opened group again.
    GroupFile g0;
    open_group(g0, groups[0]);
    auto m4 = g0.bytes(g0.at(4));
    auto m7 = g0.bytes(g0.at(7));
    std::vector<std::pair<unsigned, std::pair<unsigned, std::vector<uint8_t>>>> members;
    members.push_back({1, {116, R.m1}});
    members.push_back({4, {4, m4}});
    members.push_back({7, {7, m7}});
    members.push_back({10, {110, {}}});
    members.push_back({11, {111, R.m11}});
    members.push_back({12, {112, R.m12}});
    members.push_back({13, {115, R.m13}});
    std::vector<U> counts = {R.total_runs, 0, 256, R.total_runs, R.m11_samples, R.m12_entries, R.m13_total};
    write_group_container(out, members, counts, rows, R.total_runs, flags);
    const std::string carry_out = arg_after(argc, argv, "--carry-out");
    if (!carry_out.empty()) write_empty_fix_carry(carry_out, carry);
    struct stat st {};
    ::stat(out.c_str(), &st);
    std::fprintf(stderr, "XSB_STITCH groups=%zu rows=%" PRIu64 " runs=%" PRIu64
        " m1_bytes=%zu m4_bytes=%zu m7_bytes=%zu m11_bytes=%zu/%" PRIu64
        " m12_bytes=%zu/%" PRIu64 " m13_bytes=%zu/%" PRIu64
        " fixes_applied=%" PRIu64 " flags=%" PRIu64 " out_bytes=%" PRIu64 " wall_s=%.6f\n",
        groups.size(), rows, R.total_runs, R.m1.size(), m4.size(), m7.size(),
        R.m11.size(), R.m11_samples, R.m12.size(), R.m12_entries,
        R.m13.size(), R.m13_total, R.fixes_applied, flags, U(st.st_size), now_s() - t0);
    return 0;
}

int main(int argc, char** argv) {
    const char* gate = std::getenv("PFP_LEXICAL_SUPERBAND");
    if (!gate || std::strcmp(gate, "1") != 0) {
        std::fprintf(stderr, "lexical_superband_full_lab refused: runtime gate PFP_LEXICAL_SUPERBAND=1 required\n");
        return 75;
    }
    const char* dgate = std::getenv("PFP_SHAPE_RADIX_DIRECTORY");
    if (!dgate || std::strcmp(dgate, "1") != 0) {
        std::fprintf(stderr, "lexical_superband_full_lab refused: runtime gate PFP_SHAPE_RADIX_DIRECTORY=1 required\n");
        return 75;
    }
#ifdef PFP_RANK_METADATA_CACHE
    {
        const char* rg = std::getenv("PFP_RANK_METADATA_CACHE");
        if (!rg || std::strcmp(rg, "1") != 0) {
            std::fprintf(stderr, "lexical_superband_full_lab refused: runtime gate PFP_RANK_METADATA_CACHE=1 required\n");
            return 75;
        }
    }
#endif
    if (argc < 2) {
        std::fprintf(stderr, "usage: lexical_superband_full_lab plan|select-all|stitch-groups ...\n");
        return 2;
    }
    const std::string cmd = argv[1];
    try {
        if (cmd == "plan") return cmd_plan(argc - 1, argv + 1);
        if (cmd == "select-all") return cmd_select_all(argc - 1, argv + 1);
        if (cmd == "convert-selection") return cmd_convert_selection(argc - 1, argv + 1);
#ifdef PFP_RANK_METADATA_CACHE
        if (cmd == "build-rank-cache-from-selection")
            return cmd_build_rank_cache_from_selection(argc - 1, argv + 1);
        if (cmd == "shared-rank-probe") return cmd_shared_rank_probe(argc - 1, argv + 1);
#endif
        if (cmd == "stitch-groups") return cmd_stitch_groups(argc - 1, argv + 1);
        std::fprintf(stderr, "unknown command %s\n", cmd.c_str());
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "XSB_FULL_LAB_ERROR %s\n", e.what());
        return 1;
    }
}
