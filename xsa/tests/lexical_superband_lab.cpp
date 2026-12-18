// Private W28 lexical-superband vertical-slice lab.
// Compile with -DPFP_LEXICAL_SUPERBAND.  Not part of the product build.
#include "rolling/lexical_superband.hpp"
#include "rolling/finite_emit64.hpp"
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

using rawview::U;
using rawview::Big;

static double now_s() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}
static std::string arg_after(int argc, char** argv, const std::string& name, const std::string& def = "") {
    for (int i = 1; i + 1 < argc; ++i) if (argv[i] == name) return argv[i + 1];
    return def;
}
static void write_all(int fd, const void* p, size_t n) {
    const char* c = static_cast<const char*>(p);
    size_t at = 0;
    while (at < n) {
        ssize_t z = ::write(fd, c + at, n - at);
        if (z < 0 && errno == EINTR) continue;
        if (z <= 0) throw std::runtime_error("stdout write failed");
        at += size_t(z);
    }
}
static void emit_manifest_json(const superband::Manifest& m, const std::string& path) {
    std::string j =
        "{\n"
        "  \"magic\":\"XSBANDM1\", \"version\":1,\n"
        "  \"contract\":\"contiguous complete-finite-key interval [key_lo,key_hi), closed under equal complete finite keys\",\n"
        "  \"key_lo_hex\":\"" + m.key_lo_hex + "\", \"key_hi_hex\":\"" + m.key_hi_hex + "\",\n"
        "  \"row_base\":" + std::to_string(m.row_base) + ", \"rows\":" + std::to_string(m.rows) +
        ", \"run_base\":" + std::to_string(m.run_base) + ",\n"
        "  \"descriptor_count\":" + std::to_string(m.descriptor_count) +
        ", \"descriptor_rows\":" + std::to_string(m.descriptor_rows) + ",\n"
        "  \"type_count\":" + std::to_string(m.type_count) +
        ", \"type_lo\":" + std::to_string(m.type_lo) + ", \"type_hi\":" + std::to_string(m.type_hi) + ",\n"
        "  \"rank_lo\":" + std::to_string(m.rank_lo) + ", \"rank_hi\":" + std::to_string(m.rank_hi) +
        ", \"rank_count\":" + std::to_string(m.rank_count) +
        ", \"head_group_count\":" + std::to_string(m.head_group_count) + ",\n"
        "  \"prev_defaults\":{\"incoming_key_hex\":\"\", \"incoming_rank\":0, \"row0_p\":" +
        std::to_string(m.row0_p) + ", \"row0_h\":" + std::to_string(m.row0_h) +
        ", \"row0_b\":" + std::to_string(m.row0_b) + ", \"end_boundary\":\"fresh\"},\n"
        "  \"boundary\":{\"left\":\"empty\", \"closure_ok\":" + std::string(m.closure_ok ? "true" : "false") +
        ", \"equal_split\":" + std::string(m.equal_split ? "true" : "false") +
        ", \"last_included_key_len\":" + std::to_string(m.last_included_key.size()) +
        ", \"last_included_key_hex\":\"" + superband::hex_prefix(m.last_included_key) + "\"" +
        ", \"last_included_key_fnv64\":" + std::to_string(superband::fnv64(m.last_included_key.data(), U(m.last_included_key.size()))) +
        ", \"last_included_type\":" + std::to_string(m.last_included_type) +
        ", \"last_included_off\":" + std::to_string(m.last_included_off) +
        ", \"first_excluded_key_len\":" + std::to_string(m.first_excluded_key.size()) +
        ", \"first_excluded_key_hex\":\"" + superband::hex_prefix(m.first_excluded_key) + "\"" +
        ", \"first_excluded_key_fnv64\":" + std::to_string(superband::fnv64(m.first_excluded_key.data(), U(m.first_excluded_key.size()))) +
        ", \"first_excluded_type\":" + std::to_string(m.first_excluded_type) +
        ", \"first_excluded_off\":" + std::to_string(m.first_excluded_off) +
        ", \"excluded_descriptors\":" + std::to_string(m.excluded_descriptors) +
        ", \"excluded_rows\":" + std::to_string(m.excluded_rows) +
        ", \"rows_after\":" + std::to_string(m.total_rows - m.descriptor_rows) + "},\n"
        "  \"shape_census\":[";
    for (unsigned b = 0; b < 256; ++b) if (m.radix_descriptors[b] || m.radix_rows[b]) {
        j += (j.back() == '[' ? "\n    " : ",\n    ");
        j += "{\"radix\":" + std::to_string(b) + ",\"descriptors\":" +
             std::to_string(m.radix_descriptors[b]) + ",\"rows\":" +
             std::to_string(m.radix_rows[b]) + "}";
    }
    j += "\n  ],\n";
    j +=
        "  \"total\":{\"n\":" + std::to_string(m.n) + ", \"m\":" + std::to_string(m.m) +
        ", \"k\":" + std::to_string(m.k) + ", \"terminal_type\":" + std::to_string(m.terminal_type) +
        ", \"total_descriptors\":" + std::to_string(m.total_descriptors) + "},\n"
        "  \"scratch\":{\"local_metadata_bytes\":" + std::to_string(m.metadata_bytes) + "}\n"
        "}\n";
    if (!path.empty()) {
        int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        if (fd < 0) throw std::runtime_error("create manifest");
        write_all(fd, j.data(), j.size()); ::close(fd);
    } else {
        write_all(STDOUT_FILENO, j.data(), j.size());
    }
}

#ifdef PFP_SHAPE_RADIX_DIRECTORY
static void print_select_line(const char* tag, const superband::SuperbandView& v) {
    if (!v.directory_used()) return;
    const auto& s = v.select_stats();
    std::fprintf(stderr,
        "%s mode=%s candidate_first_bytes=%" PRIu64 " candidate_types=%" PRIu64
        " types_scanned=%" PRIu64 " types_selected=%" PRIu64 " shapes_scanned=%" PRIu64
        " shapes_selected=%" PRIu64 " descriptors=%" PRIu64 " rows=%" PRIu64
        " excluded_descriptors=%" PRIu64 " excluded_rows=%" PRIu64
        " page_loads=%" PRIu64 " page_bytes=%" PRIu64 " dispatch_bytes_logical=%" PRIu64
        " blocks_read=%" PRIu64 " ref_bytes_read=%" PRIu64 " vox_bytes_read=%" PRIu64
        " payload_bytes_read=%" PRIu64 " total_col_bytes=%" PRIu64 " broad_fallback=%d"
        " first_excluded_key_len=%" PRIu64 " first_excluded_key_hex=%s\n",
        tag, s.mode.c_str(), s.candidate_first_bytes, s.candidate_types, s.types_scanned,
        s.types_selected, s.shapes_scanned, s.shapes_selected, s.descriptors, s.rows,
        s.excluded_descriptors, s.excluded_rows, s.page_loads, s.page_bytes,
        s.dispatch_bytes_logical, s.blocks_read, s.ref_bytes_read, s.vox_bytes_read,
        s.payload_bytes_read, s.total_col_bytes(), int(s.broad_fallback),
        s.first_excluded_key_len, srdir::hex_prefix(s.first_excluded_key).c_str());
}
#endif

struct GlobalBuilder {
    rawview::Mem types_mem;
    std::unique_ptr<rawview::View> view;
    std::unique_ptr<route64::Route> ix;
    std::unique_ptr<finiteemit::Emit> emit;
    finiteemit::SlotArena arena, sort_tmp;
    std::vector<finiteemit::Marks> marks;
    U n = 0, m = 0, k = 0, slots = 0, posting_ram = 0;
    const uint8_t* text = nullptr;
    GlobalBuilder(const std::string& raw_path, const std::string& cols, int workers, U grant,
                  U target, const std::string& postings_path, bool make_marks) {
        using namespace rawview;
        auto open_ro = [&](const std::string& p) {
            int fd = ::open(p.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
            struct stat st {};
            if (fd < 0 || ::fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size <= 0)
                refuse("global oracle input");
            return std::pair<int,U>{fd,U(st.st_size)};
        };
        auto rawf = open_ro(raw_path); n = rawf.second; ::close(rawf.first);
        auto parsef = open_ro(cols + "/parse.u64");
        auto refsf = open_ro(cols + "/phrases.ref");
        auto invf = open_ro(cols + "/inverse");
        auto vocabf = open_ro(cols + "/vocab");
        k = refsf.second / sizeof(U) / 3; m = parsef.second / 8;
        types_mem.open(vocabf.second, vocabf.first);
        Stop stop{nullptr, 0};
        view = std::make_unique<View>(nullptr, n, m, workers, stop, nullptr);
        view->from_parse(parsef.first, refsf.first, k, invf.first, grant, types_mem.bytes(), types_mem.size);
        ::close(parsef.first); ::close(refsf.first); ::close(invf.first); ::close(vocabf.first);
        text = types_mem.bytes();
        U d = view->stats.owned;
        finiteemit::Emit::RowsFloor preliminary(*view, workers, 1, workers, m);
        slots = finiteemit::Emit::fit_rows_slots(preliminary, workers, d, grant);
        need(slots, "global oracle slot floor");
        U req = std::min<U>(target, std::max<U>(1, (slots * 3) / 4));
        ix = std::make_unique<route64::Route>(*view, text, n, m, workers, stop);
        route64::Route::Disjoint budget{grant, slots};
        ix->build(postings_path.c_str(), req, grant, 0, &budget);
        emit = std::make_unique<finiteemit::Emit>(*ix);
        emit->plan.local_passes = true;
        posting_ram = ix->resident.charge(ix->wire);
        const U emit_max_slots = std::min<U>(slots, 2000000);
        emit->prepare(emit_max_slots, grant, true, false, posting_ram, nullptr);
        if (make_marks) {
            arena.resize(emit->slots); sort_tmp.resize(emit->slots);
            marks.emplace_back(m, nullptr);
        }
    }
};

struct RowStreamSink {
    U& rows;
    U limit;
    RowStreamSink(U& r, U lim) : rows(r), limit(lim) {}
    void put(const finiteemit::Row& r, const uint8_t*, U) {
        if (rows < limit) write_all(STDOUT_FILENO, &r, sizeof(r));
        ++rows;
    }
    void put(const finiteemit::Row& r) { put(r, nullptr, 0); }
    void put_byte(unsigned) { ++rows; }
    void finish() {}
};

static int cmd_manifest(int argc, char** argv) {
    if (argc < 4) { std::fprintf(stderr, "manifest RAW COLS KEYHI_HEX [--out PATH] [--dir SRDIR]\n"); return 2; }
    const std::string raw = argv[1], cols = argv[2];
    auto hi = superband::parse_hex(argv[3]);
    const std::string dir = arg_after(argc, argv, "--dir", "");
    rawview::Stop stop{nullptr, 0};
    const double t0 = now_s();
    superband::SuperbandView v(raw, cols, hi, stop, nullptr, dir, true);
    const double t1 = now_s();
#ifdef PFP_SHAPE_RADIX_DIRECTORY
    print_select_line("PFP_SUPERBAND_SELECT", v);
#endif
    const std::string out = arg_after(argc, argv, "--out", "");
    emit_manifest_json(v.manifest(), out);
    std::fprintf(stderr, "SUPERBAND_MANIFEST rows=%" PRIu64 " descriptors=%" PRIu64 " types=%" PRIu64
        " ranks=%" PRIu64 " metadata_bytes=%" PRIu64 " closure_ok=%d view_s=%.6f\n",
        v.manifest().rows, v.manifest().descriptor_count, v.manifest().type_count,
        v.manifest().rank_count, v.manifest().metadata_bytes, int(v.manifest().closure_ok),
        t1 - t0);
    return 0;
}

static int cmd_view_oracle(int argc, char** argv) {
    if (argc < 4) { std::fprintf(stderr, "view-oracle RAW COLS KEYHI_HEX [--workers N] [--grant N] [--dir SRDIR]\n"); return 2; }
    const std::string raw = argv[1], cols = argv[2];
    auto hi = superband::parse_hex(argv[3]);
    int workers = std::max(1, std::atoi(arg_after(argc, argv, "--workers", "4").c_str()));
    U grant = std::strtoull(arg_after(argc, argv, "--grant", std::to_string(U(1) << 30)).c_str(), nullptr, 10);
    const std::string dir = arg_after(argc, argv, "--dir", "");
    const double t0 = now_s();
    rawview::Stop stop{nullptr, 0};
    superband::SuperbandView lv(raw, cols, hi, stop, nullptr, dir, false);
#ifdef PFP_SHAPE_RADIX_DIRECTORY
    print_select_line("PFP_SUPERBAND_SELECT", lv);
#endif
    const double t_local = now_s() - t0;
    GlobalBuilder gb(raw, cols, workers, grant, 1000000, cols + "/.oracle-postings", false);
    rawview::View& gv = *gb.view;
    U checked = 0, outside_checked = 0, lce_checked = 0, mismatches = 0;
    auto fail = [&](const char* what, U rank, U a, U b) {
        if (mismatches++ < 20)
            std::fprintf(stderr, "SUPERBAND_VIEW_MISMATCH %s rank=%" PRIu64 " a=%" PRIu64 " b=%" PRIu64 "\n",
                         what, rank, a, b);
    };
    if (lv.end_predecessor() != gv.end_predecessor()) fail("end_predecessor", 0, lv.end_predecessor(), gv.end_predecessor());
    // Exhaustive per-selected-rank surface (the complete local-rank universe).
    for (U r : lv.sel_ranks) {
        const auto wl = lv.word(r), wg = gv.word(r);
        if (wl.p != wg.p || wl.len != wg.len || wl.next != wg.next) fail("word", r, wl.p, wg.p);
        if (lv.position(r) != gv.position(r)) fail("position", r, lv.position(r), gv.position(r));
        if (lv.successor(r) != gv.successor(r)) fail("successor", r, lv.successor(r), gv.successor(r));
        if (lv.is_head(r) != gv.is_head(r)) fail("is_head", r, lv.is_head(r), gv.is_head(r));
        if (lv.is_head(r) && lv.after_head(r) != gv.after_head(r))
            fail("after_head", r, lv.after_head(r), gv.after_head(r));
        const U pl = lv.previous_lcp(r), pg = gv.previous_lcp(r);
        if (pl != pg) fail("previous_lcp", r, pl, pg);
        const auto rec = *lv.lookup(r);
        const U wid = lv.width_of_type(rec.type_id);
        for (U off = 0; off < wid; ++off) {
            const U p = lv.position(r) + off;
            const auto a = lv.at_offset(r, off, p), b = gv.at_offset(r, off, p);
            if (a != b) fail("at_offset", r, off, a);
        }
        if (rec.ordinal > 0) {
            const U prev_id = lv.parse_ids[rec.ordinal - 1];
            const U stride = lv.width_of_type(prev_id);
            for (U left : {U(0), std::min<U>(1, stride), stride}) {
                const U p = lv.position(r);
                const auto a = lv.before_successor(r, left, p), b = gv.before_successor(r, left, p);
                if (a != b) fail("before_successor", r, left, a);
            }
        }
        ++checked;
    }
    // Outside-map / successor ranks: cheap methods exhaustive; LCE/PLCP exhaustive too
    // (the map is bounded by the selected slice).
    for (const auto& rec : lv.ranks) {
        if (rec.selected) continue;
        const U r = rec.rank;
        const auto wl = lv.word(r), wg = gv.word(r);
        if (wl.p != wg.p || wl.len != wg.len || wl.next != wg.next) fail("outside_word", r, wl.p, wg.p);
        if (lv.position(r) != gv.position(r)) fail("outside_position", r, lv.position(r), gv.position(r));
        if (lv.successor(r) != gv.successor(r)) fail("outside_successor", r, lv.successor(r), gv.successor(r));
        if (r > 1 && lv.lookup(r - 1)) {
            const U pl = lv.previous_lcp(r), pg = gv.previous_lcp(r);
            if (pl != pg) fail("outside_previous_lcp", r, pl, pg);
        }
        const U wid = lv.width_of_type(rec.type_id);
        for (U off = 0; off < wid; ++off) {
            const U p = lv.position(r) + off;
            const auto a = lv.at_offset(r, off, p), b = gv.at_offset(r, off, p);
            if (a != b) fail("outside_at_offset", r, off, a);
        }
        if (rec.ordinal > 0) {
            const U prev_id = lv.parse_ids[rec.ordinal - 1];
            const U stride = lv.width_of_type(prev_id);
            for (U left : {U(0), stride}) {
                const U p = lv.position(r);
                const auto a = lv.before_successor(r, left, p), b = gv.before_successor(r, left, p);
                if (a != b) fail("outside_before_successor", r, left, a);
            }
        }
        ++outside_checked;
    }
    // LCE pairs: adjacent selected ranks, every outside rank against a selected
    // neighbor/successor, and deterministic random pairs over the full map.
    auto check_lce = [&](U a, U b) {
        const U x = lv.lce(a, b), y = gv.lce(a, b);
        if (x != y) fail("lce", a, b, x);
        ++lce_checked;
    };
    for (size_t i = 1; i < lv.sel_ranks.size(); ++i) check_lce(lv.sel_ranks[i - 1], lv.sel_ranks[i]);
    for (const auto& rec : lv.ranks) if (!rec.selected) {
        if (rec.rank > 1 && lv.lookup(rec.rank - 1)) check_lce(rec.rank - 1, rec.rank);
        if (rec.succ && lv.lookup(rec.succ)) check_lce(rec.rank, rec.succ);
    }
    uint64_t seed = 0x9e3779b97f4a7c15ull;
    auto rnd = [&]() { seed ^= seed << 7; seed ^= seed >> 9; return seed; };
    for (U k = 0; k < 2048 && lv.ranks.size() > 1; ++k) {
        const U i = rnd() % lv.ranks.size(), j = rnd() % lv.ranks.size();
        check_lce(lv.ranks[size_t(i)].rank, lv.ranks[size_t(j)].rank);
    }
    std::fprintf(stderr, "SUPERBAND_VIEW_ORACLE %s selected=%" PRIu64 " outside=%" PRIu64
        " lce=%" PRIu64 " mismatches=%" PRIu64 " local_build_s=%.6f local_metadata_bytes=%" PRIu64
        " local_scratch_bytes=%" PRIu64 " raw_lce_calls=%" PRIu64 " raw_lce_bytes=%" PRIu64
        " local_lce_calls=%" PRIu64 " outside_position_reads=%" PRIu64 " outside_prev_lcp_calls=%" PRIu64
        " global_view_scratch_bytes=%" PRIu64 " global_view_scratch_peak=%" PRIu64 " global_slots=%" PRIu64 "\n",
        mismatches ? "FAIL" : "PASS", checked, outside_checked, lce_checked, mismatches,
        t_local, lv.metadata_bytes(), lv.scratch_bytes(), lv.raw_lce_calls, lv.raw_lce_bytes,
        lv.local_lce_calls, lv.outside_position_reads, lv.outside_prev_lcp_calls,
        gb.view->scratch_bytes(), gb.view->scratch_peak_bytes(), gb.slots);
    return mismatches ? 1 : 0;
}

template<class EmitT>
static void expand_emit_stream(EmitT& emit, finiteemit::SlotArena& arena,
                               finiteemit::SlotArena& sort_tmp,
                               finiteemit::Marks& marks, U limit, U& rows_out) {
    using E = std::remove_reference_t<EmitT>;
    rows_out = 0;
    finiteemit::Row sentinel = finiteemit::row(emit.n, 0, emit.v.end_predecessor());
    RowStreamSink sink(rows_out, limit);
    sink.put(sentinel);
    finiteemit::Span chain{};
    finiteemit::Counts total;
    for (U j = 0; j < emit.plan.jobs.size() && rows_out < limit; ++j) {
        auto job = emit.plan.jobs[j];
        finiteemit::Counts c;
        emit.template order(j, job, arena.data(), sort_tmp.data(), c);
        emit.template expand<1>(j, job, arena.data(), chain, marks, sink, c, job.d);
        E::add(total, c);
        if (job.exact) chain = job.anchor;
        else if (job.d) chain = emit.span(arena[job.d - 1]);
    }
    emit.totals = total;
}

static int cmd_emit_local(int argc, char** argv) {
    if (argc < 4) { std::fprintf(stderr, "emit-local RAW COLS KEYHI_HEX [--workers N] [--grant N] [--work DIR] [--dir SRDIR] [--target N] [--emit-slots N]\n"); return 2; }
    const std::string raw = argv[1], cols = argv[2];
    auto hi = superband::parse_hex(argv[3]);
    int workers = std::max(1, std::atoi(arg_after(argc, argv, "--workers", "4").c_str()));
    U grant = std::strtoull(arg_after(argc, argv, "--grant", std::to_string(U(1) << 30)).c_str(), nullptr, 10);
    const std::string work = arg_after(argc, argv, "--work", "/tmp");
    const std::string dir = arg_after(argc, argv, "--dir", "");
    const std::string target_s = arg_after(argc, argv, "--target", "");
    const std::string slots_s = arg_after(argc, argv, "--emit-slots", "");
    const double t0 = now_s();
    rawview::Stop stop{nullptr, 0};
    superband::SuperbandView lv(raw, cols, hi, stop, work.c_str(), dir, false);
#ifdef PFP_SHAPE_RADIX_DIRECTORY
    print_select_line("PFP_SUPERBAND_SELECT", lv);
#endif
    const double t_view_abs = now_s();
    using LocalRoute = route64::BasicRoute<superband::SuperbandView>;
    using LocalEmit = finiteemit::EmitT<LocalRoute, superband::SuperbandView>;
    const auto& mf = lv.manifest();
    LocalRoute ix(lv, lv.vocab, mf.n, mf.m, workers, stop);
    ix.row_total = mf.descriptor_rows;
    const U budget_slots = std::max<U>(1, mf.descriptor_count);
    const U target = target_s.empty() ? budget_slots : std::max<U>(1, std::strtoull(target_s.c_str(), nullptr, 10));
    const U max_slots = slots_s.empty() ? budget_slots : std::max<U>(1, std::strtoull(slots_s.c_str(), nullptr, 10));
    LocalRoute::Disjoint budget{grant, budget_slots};
    const std::string postings = work + "/lexical-superband-postings";
    const char* post_env = std::getenv("RANGE_NATIVE_POSTINGS");
    const std::string ppath = post_env && *post_env ? std::string(post_env) : postings;
    ix.build(ppath.c_str(), target, grant, 0, &budget);
    const double t_route_abs = now_s();
    LocalEmit emit(ix);
    emit.plan.local_passes = true;
    emit.prepare(max_slots, grant, true, false, 0, nullptr);
    finiteemit::SlotArena arena, sort_tmp;
    arena.resize(emit.slots); sort_tmp.resize(emit.slots);
    finiteemit::Marks marks(lv.m, work.c_str());
    const double t_prepare_abs = now_s();
    U rows = 0;
    expand_emit_stream(emit, arena, sort_tmp, marks, ~U(0), rows);
    const double t_end = now_s();
    if (rows != mf.rows) {
        std::fprintf(stderr, "SUPERBAND_EMIT_LOCAL_FAIL rows=%" PRIu64 " expected=%" PRIu64 "\n", rows, mf.rows);
        return 1;
    }
    const U local_base_pages = U(lv.head_ranks.size());
    std::fprintf(stderr,
        "SUPERBAND_EMIT_LOCAL rows=%" PRIu64 " descriptors=%" PRIu64 " bands=%" PRIu64 " jobs=%zu slots=%" PRIu64
        " target=%" PRIu64 " planned=%" PRIu64 " pages=%" PRIu64 " local_base_pages=%" PRIu64
        " refine_parents=%" PRIu64 " refine_splits=%" PRIu64 " refine_unary=%" PRIu64 " refine_keep=%" PRIu64
        " view_s=%.6f route_s=%.6f prepare_s=%.6f expand_s=%.6f total_s=%.6f"
        " local_metadata_bytes=%" PRIu64 " local_scratch_bytes=%" PRIu64
        " pages_bytes=%" PRIu64 " posting_extent=%" PRIu64 " posting_peak=%" PRIu64 " posting_wire=%" PRIu64
        " arena_bytes=%" PRIu64 " marks_bytes=%" PRIu64 " raw_lce_calls=%" PRIu64 " raw_lce_bytes=%" PRIu64
        " local_lce_calls=%" PRIu64 " outside_position_reads=%" PRIu64 " outside_prev_lcp_calls=%" PRIu64
        " sort_pairs=%" PRIu64 " sort_textcmp=%" PRIu64 " paged_gate=%d parallel_gate=%d lookahead_env=%d\n",
        rows, mf.descriptor_count, ix.band_count(), emit.plan.jobs.size(), emit.slots,
        target, emit.plan.jobs.size(), ix.pages.count, local_base_pages,
        ix.refine_parents, ix.refine_splits, ix.refine_unary, ix.refine_keep,
        t_view_abs - t0, t_route_abs - t_view_abs, t_prepare_abs - t_route_abs, t_end - t_prepare_abs, t_end - t0,
        lv.metadata_bytes(), lv.scratch_bytes(),
        U(ix.pages.flags_mem.size + ix.pages.dir_mem.size), ix.posting_extent, ix.posting_peak, ix.wire,
        U(2 * sizeof(finiteemit::Slot) * emit.slots), U(finiteemit::Marks::bytes(lv.m)),
        lv.raw_lce_calls, lv.raw_lce_bytes, lv.local_lce_calls, lv.outside_position_reads,
        lv.outside_prev_lcp_calls, emit.totals.keycmp, emit.totals.textcmp,
#ifdef PFP_PAGED_ROUTE_DIRECTORY
        1,
#else
        0,
#endif
#ifdef PFP_PARALLEL_ROUTE_REFINE
        1,
#else
        0,
#endif
        std::getenv("PFP_ROUTE_LOOKAHEAD") ? 1 : 0);
    return 0;
}

static int cmd_emit_global(int argc, char** argv) {
    if (argc < 5) { std::fprintf(stderr, "emit-global RAW COLS KEYHI_HEX ROWS [--workers N] [--grant N] [--work DIR] [--dir SRDIR]\n"); return 2; }
    const std::string raw = argv[1], cols = argv[2];
    auto hi = superband::parse_hex(argv[3]);
    const U limit = std::strtoull(argv[4], nullptr, 10);
    int workers = std::max(1, std::atoi(arg_after(argc, argv, "--workers", "4").c_str()));
    U grant = std::strtoull(arg_after(argc, argv, "--grant", std::to_string(U(1) << 30)).c_str(), nullptr, 10);
    const std::string work = arg_after(argc, argv, "--work", "/tmp");
    const double t0 = now_s();
    GlobalBuilder gb(raw, cols, workers, grant, 1000000, work + "/lexical-superband-global-postings", true);
    const double t_engine_abs = now_s();
    U rows = 0;
    expand_emit_stream(*gb.emit, gb.arena, gb.sort_tmp, gb.marks[0], limit, rows);
    const double t_end = now_s();
    if (rows < limit) {
        std::fprintf(stderr, "SUPERBAND_EMIT_GLOBAL_FAIL rows=%" PRIu64 " expected=%" PRIu64 "\n", rows, limit);
        return 1;
    }
    std::fprintf(stderr,
        "SUPERBAND_EMIT_GLOBAL limit_rows=%" PRIu64 " expanded_rows=%" PRIu64 " bands=%" PRIu64 " jobs=%zu slots=%" PRIu64
        " engine_s=%.6f expand_s=%.6f total_s=%.6f"
        " view_scratch_bytes=%" PRIu64 " view_scratch_peak=%" PRIu64
        " pages_bytes=%" PRIu64 " posting_extent=%" PRIu64 " posting_peak=%" PRIu64 " posting_wire=%" PRIu64
        " arena_bytes=%" PRIu64 " marks_bytes=%" PRIu64 " sort_pairs=%" PRIu64 " sort_textcmp=%" PRIu64 "\n",
        limit, rows, gb.ix->band_count(), gb.emit->plan.jobs.size(), gb.emit->slots,
        t_engine_abs - t0, t_end - t_engine_abs, t_end - t0,
        gb.view->scratch_bytes(), gb.view->scratch_peak_bytes(),
        U(gb.ix->pages.flags_mem.size + gb.ix->pages.dir_mem.size),
        gb.ix->posting_extent, gb.ix->posting_peak, gb.ix->wire,
        U(2 * sizeof(finiteemit::Slot) * gb.emit->slots), U(finiteemit::Marks::bytes(gb.m)),
        gb.emit->totals.keycmp, gb.emit->totals.textcmp);
    return 0;
}

#ifdef PFP_SHAPE_RADIX_DIRECTORY
static int cmd_multi_select(int argc, char** argv) {
    if (argc < 6 || ((argc - 3) % 2)) {
        std::fprintf(stderr, "multi-select COLS DIR LO1 HI1 [LO2 HI2 ...]\n");
        return 2;
    }
    const std::string cols = argv[1], dir_path = argv[2];
    srdir::Config cfg;
    if (const char* cp = std::getenv("PFP_SRDIR_CACHE_PAGES")) cfg.cache_pages = std::strtoull(cp, nullptr, 10);
    if (const char* cr = std::getenv("PFP_SRDIR_CREDIT")) { cfg.credit_set = true; cfg.credit_bytes = std::strtoull(cr, nullptr, 10); }
    srdir::Directory d(dir_path, cfg);
    srdir::Selector sel(d, cols);
    U slices = 0, total_desc = 0, total_rows = 0, total_pages = 0, total_page_bytes = 0, total_col = 0;
    for (int i = 3; i + 1 < argc; i += 2) {
        const std::string lo_s = argv[i] == std::string("-") ? "" : argv[i];
        const std::string hi_s = argv[i + 1] == std::string("-") ? "" : argv[i + 1];
        const auto lo = srdir::parse_hex(lo_s, "lo_hex");
        const auto hi = srdir::parse_hex(hi_s, "hi_hex");
        srdir::SelectStats st;
        sel.run(lo, hi, [](U, U, U, U, U) {}, st);
        ++slices; total_desc += st.descriptors; total_rows += st.rows;
        total_pages += st.page_loads; total_page_bytes += st.page_bytes;
        total_col += st.total_col_bytes();
        std::fprintf(stderr, "SUPERBAND_MULTI_SELECT slice=%" PRIu64 " lo_len=%zu hi_len=%zu mode=%s descriptors=%" PRIu64
            " rows=%" PRIu64 " types=%" PRIu64 " page_loads=%" PRIu64 " page_bytes=%" PRIu64
            " total_col_bytes=%" PRIu64 "\n", slices, lo.size(), hi.size(), st.mode.c_str(),
            st.descriptors, st.rows, st.types_selected, st.page_loads, st.page_bytes, st.total_col_bytes());
    }
    std::fprintf(stderr, "SUPERBAND_MULTI_SELECT_SUMMARY slices=%" PRIu64 " descriptors=%" PRIu64 " rows=%" PRIu64
        " page_loads=%" PRIu64 " page_bytes=%" PRIu64 " total_col_bytes=%" PRIu64 " cache_pages=%" PRIu64
        " credit_set=%d credit_bytes=%" PRIu64 " file_bytes=%" PRIu64 "\n",
        slices, total_desc, total_rows, total_pages, total_page_bytes, total_col,
        cfg.cache_pages, int(cfg.credit_set), cfg.credit_bytes, d.file_bytes());
    return 0;
}

static int cmd_select(int argc, char** argv) {
    if (argc < 5) { std::fprintf(stderr, "select COLS DIR LO_HEX HI_HEX [--cache-pages N] [--credit N]\n"); return 2; }
    const std::string cols = argv[1], dir_path = argv[2];
    const std::string lo_hex = argv[3] == std::string("-") ? "" : argv[3];
    const std::string hi_hex = argv[4] == std::string("-") ? "" : argv[4];
    srdir::Config cfg;
    if (const char* cp = std::getenv("PFP_SRDIR_CACHE_PAGES")) cfg.cache_pages = std::strtoull(cp, nullptr, 10);
    if (const char* cr = std::getenv("PFP_SRDIR_CREDIT")) { cfg.credit_set = true; cfg.credit_bytes = std::strtoull(cr, nullptr, 10); }
    const auto lo = srdir::parse_hex(lo_hex, "lo_hex");
    const auto hi = srdir::parse_hex(hi_hex, "hi_hex");
    srdir::Directory d(dir_path, cfg);
    const auto& h = d.header();
    srdir::Selector sel(d, cols);
    srdir::SelectStats st;
    U terminal_short = 0, first_type = ~U(0), last_type = 0;
    auto sink = [&](U t, U off, U, U, U) {
        first_type = std::min(first_type, t);
        last_type = std::max(last_type, t);
        if (t == h.terminal_type && off == h.terminal_width - 1) ++terminal_short;
    };
    const double t0 = now_s();
    sel.run(lo, hi, sink, st);
    const double t1 = now_s();
    if (first_type == ~U(0)) { first_type = 0; last_type = 0; }
    std::fprintf(stderr,
        "SUPERBAND_SELECT mode=%s descriptors=%" PRIu64 " rows=%" PRIu64 " type_count=%" PRIu64
        " type_lo=%" PRIu64 " type_hi=%" PRIu64 " rank_lo=%" PRIu64 " rank_hi=%" PRIu64
        " rank_count=%" PRIu64 " excluded_descriptors=%" PRIu64 " excluded_rows=%" PRIu64
        " terminal_short_selected=%" PRIu64 " page_loads=%" PRIu64 " page_bytes=%" PRIu64
        " total_col_bytes=%" PRIu64 " broad_fallback=%d candidate_first_bytes=%" PRIu64
        " first_excluded_key_len=%" PRIu64 " first_excluded_key_hex=%s"
        " last_included_key_len=%" PRIu64 " last_included_key_hex=%s wall_s=%.6f\n",
        st.mode.c_str(), st.descriptors, st.rows, st.types_selected, st.type_lo, st.type_hi,
        st.rank_lo, st.rank_hi, st.rank_count, st.excluded_descriptors, st.excluded_rows,
        terminal_short, st.page_loads, st.page_bytes, st.total_col_bytes(),
        int(st.broad_fallback), st.candidate_first_bytes, st.first_excluded_key_len,
        srdir::hex_prefix(st.first_excluded_key).c_str(), st.last_included_key_len,
        srdir::hex_prefix(st.last_included_key).c_str(), t1 - t0);
    return 0;
}
#endif

int main(int argc, char** argv) {
    const char* gate = std::getenv("PFP_LEXICAL_SUPERBAND");
    if (!gate || std::strcmp(gate, "1") != 0) {
        std::fprintf(stderr, "lexical_superband_lab refused: runtime gate PFP_LEXICAL_SUPERBAND=1 required\n");
        return 75;
    }
#ifdef PFP_SHAPE_RADIX_DIRECTORY
    {
        const char* sg = std::getenv("PFP_SHAPE_RADIX_DIRECTORY");
        if (!sg || std::strcmp(sg, "1") != 0) {
            std::fprintf(stderr, "lexical_superband_lab refused: runtime gate PFP_SHAPE_RADIX_DIRECTORY=1 required\n");
            return 75;
        }
    }
#endif
    if (argc < 2) { std::fprintf(stderr, "usage: lexical_superband_lab manifest|view-oracle|emit-local|emit-global|select ...\n"); return 2; }
    const std::string cmd = argv[1];
    try {
        if (cmd == "manifest") return cmd_manifest(argc - 1, argv + 1);
        if (cmd == "view-oracle") return cmd_view_oracle(argc - 1, argv + 1);
        if (cmd == "emit-local") return cmd_emit_local(argc - 1, argv + 1);
        if (cmd == "emit-global") return cmd_emit_global(argc - 1, argv + 1);
#ifdef PFP_SHAPE_RADIX_DIRECTORY
        if (cmd == "select") return cmd_select(argc - 1, argv + 1);
        if (cmd == "multi-select") return cmd_multi_select(argc - 1, argv + 1);
#endif
        std::fprintf(stderr, "unknown command %s\n", cmd.c_str());
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "SUPERBAND_LAB_ERROR %s\n", e.what());
        return 1;
    }
}
