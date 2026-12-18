// Private W30 shape<->radix directory lab.
// Compile with -DPFP_SHAPE_RADIX_DIRECTORY.  Not part of the product build.
#include "rolling/shape_radix_directory.hpp"
#include <chrono>
#include <cinttypes>
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <string>
#include <vector>

using srdir::U;
using srdir::Big;

static double now_s() {
    struct timespec ts {};
    ::clock_gettime(CLOCK_MONOTONIC, &ts);
    return double(ts.tv_sec) + double(ts.tv_nsec) * 1e-9;
}

static std::string arg_after(int argc, char** argv, const std::string& name,
                             const std::string& def = "") {
    for (int i = 1; i + 1 < argc; ++i)
        if (argv[i] == name) return argv[i + 1];
    return def;
}
static bool has_arg(int argc, char** argv, const std::string& name) {
    for (int i = 1; i < argc; ++i)
        if (argv[i] == name) return true;
    return false;
}
static U parse_u(const std::string& s, const char* what) {
    srdir::need(!s.empty(), "invalid_control", what);
    U x = 0;
    for (char c : s) {
        srdir::need(c >= '0' && c <= '9', "invalid_control", what);
        const U d = U(c - '0');
        srdir::need(x <= (UINT64_MAX - d) / 10, "invalid_control", what);
        x = x * 10 + d;
    }
    return x;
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

// Sequential vocab/phrases.ref stream: yields one type's payload, refs and the
// exact head-rank group base.  Used by both the builder and the W28-equivalent
// full-vocab reference selector.
template <class Fn>
static void stream_columns(const std::string& cols, U n, Fn&& fn) {
    int vfd = ::open((cols + "/vocab").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    srdir::need(vfd >= 0, "columns_vocab_hostile", "open failed");
    int rfd = ::open((cols + "/phrases.ref").c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    srdir::need(rfd >= 0, "columns_refs_hostile", "open failed");
    struct stat vs {}, rs {};
    srdir::need(::fstat(vfd, &vs) == 0 && S_ISREG(vs.st_mode), "columns_vocab_stat");
    srdir::need(::fstat(rfd, &rs) == 0 && S_ISREG(rs.st_mode), "columns_refs_stat");
    const U vbytes = U(vs.st_size), rbytes = U(rs.st_size);
    srdir::need(rbytes % 24 == 0, "columns_refs_geometry");
    const U k = rbytes / 24;
    srdir::need(k > 0, "columns_k");
    srdir::need(vbytes >= 8 * (k + 1), "columns_vocab_geometry");
    U vox0 = 0, voxk = 0;
    srdir::pread_exact(vfd, &vox0, 8, 0, "columns_vox0");
    srdir::pread_exact(vfd, &voxk, 8, 8 * k, "columns_voxk");
    srdir::need(vox0 == 8 * (k + 1), "columns_vox_header");
    srdir::need(voxk == vbytes, "columns_vocab_extent");
    srdir::SeqReader refs_r, vox_r, pay_r;
    refs_r.begin(rfd, 0, rbytes);
    vox_r.begin(vfd, 0, 8 * (k + 1));
    pay_r.begin(vfd, vox0, voxk - vox0);
    U vox_cur = 0, vox_next = 0;
    vox_r.read(&vox_cur, 8, "columns_vox_stream");
    vox_r.read(&vox_next, 8, "columns_vox_stream");
    U payload_pos = vox0;
    U payload_got = 0;
    std::vector<uint8_t> payload;
    U slot = 0;
    for (U t = 0; t < k; ++t) {
        U rec[3] = {0, 0, 0};
        refs_r.read(rec, 24, "columns_refs_stream");
        srdir::need(vox_cur == payload_pos, "columns_vocab_contiguity");
        srdir::need(vox_next >= vox_cur, "columns_vocab_order");
        const U plen = vox_next - vox_cur;
        payload.resize(size_t(plen));
        if (plen) pay_r.read(payload.data(), size_t(plen), "columns_payload_stream");
        payload_pos += plen;
        payload_got += plen;
        fn(t, payload.data(), plen, rec[0], rec[1], rec[2], slot, n);
        slot += rec[2];
        vox_cur = vox_next;
        if (t + 1 < k) vox_r.read(&vox_next, 8, "columns_vox_stream");
    }
    srdir::need(payload_got == voxk - vox0 && payload_pos == voxk, "columns_payload_total");
    srdir::need(refs_r.remaining() == 0, "columns_refs_total");
    ::close(vfd);
    ::close(rfd);
}

static int cmd_build(int argc, char** argv) {
    if (argc < 4) {
        std::fprintf(stderr, "build COLS OUT --n N [--temp DIR] [--cache-pages N] [--credit N] "
                             "[--block-types N] [--list-cap N] [--max-dir-bytes N] [--build-credit N]\n");
        return 2;
    }
    const std::string cols = argv[1], out = argv[2];
    const U n = parse_u(arg_after(argc, argv, "--n"), "n");
    const std::string temp = arg_after(argc, argv, "--temp", "/tmp");
    srdir::Config cfg;
    cfg.cache_pages = parse_u(arg_after(argc, argv, "--cache-pages", "8"), "cache_pages");
    if (has_arg(argc, argv, "--credit")) {
        cfg.credit_set = true;
        cfg.credit_bytes = parse_u(arg_after(argc, argv, "--credit"), "credit");
    }
    cfg.block_types = parse_u(arg_after(argc, argv, "--block-types", "16"), "block_types");
    cfg.list_cap = parse_u(arg_after(argc, argv, "--list-cap", "0"), "list_cap");
    cfg.max_dir_bytes = parse_u(arg_after(argc, argv, "--max-dir-bytes", "0"), "max_dir_bytes");
    if (has_arg(argc, argv, "--build-credit")) {
        cfg.build_credit_set = true;
        cfg.build_credit = parse_u(arg_after(argc, argv, "--build-credit"), "build_credit");
    }
    const double t0 = now_s();
    srdir::Builder b(cfg, out, temp);
    b.begin_pass();
    const double t_pass0 = now_s();
    U types = 0;
    stream_columns(cols, n, [&](U t, const uint8_t* payload, U plen, U p, U width, U freq, U, U) {
        b.add_type(t, payload, plen, p, width, freq, n);
        ++types;
    });
    const double t_pass1 = now_s();
    b.set_pass_s(t_pass1 - t_pass0);
    srdir::BuildStats s = b.finish(n);
    const double t1 = now_s();
    srdir::need(types == s.k, "build_type_count");
    std::fprintf(stderr,
        "SRDIR_BUILD n=%" PRIu64 " m=%" PRIu64 " k=%" PRIu64 " descriptors=%" PRIu64
        " terminal_type=%" PRIu64 " terminal_width=%" PRIu64 " end_pred_byte=%" PRIu64
        " pair_entries=%" PRIu64 " short_key_desc=%" PRIu64 " short_key_rows=%" PRIu64
        " block_count=%" PRIu64 " block_pages=%" PRIu64 " child_pages=%" PRIu64
        " dispatch_bytes=%" PRIu64 " dispatch_pages=%" PRIu64 " list_entries=%" PRIu64
        " broad_lists=%" PRIu64 " list_cap=%" PRIu64 " file_bytes=%" PRIu64
        " header_bytes=%" PRIu64 " temp_bytes=%" PRIu64 " build_working_bytes=%" PRIu64
        " digest=%" PRIu64 " pass_s=%.6f finalize_s=%.6f total_s=%.6f\n",
        s.n, s.m, s.k, s.descriptors, s.terminal_type, s.terminal_width, s.end_pred_byte,
        s.pair_entries, s.short_key_desc, s.short_key_rows, s.block_count, s.block_pages,
        s.child_pages, s.dispatch_bytes, s.dispatch_pages, s.list_entries, s.broad_lists,
        s.list_cap, s.file_bytes, s.header_bytes, s.temp_bytes, s.build_working_bytes,
        s.digest, t_pass1 - t_pass0, s.finalize_s, t1 - t0);
    return 0;
}

struct PairHasher {
    U h = 1469598103934665603ull;
    U h2 = 14695981039346656037ull;
    void feed(U v) {
        for (int i = 0; i < 8; ++i) {
            const U b = (v >> (8 * i)) & 255u;
            h ^= b; h *= 1099511628211ull;
            h2 ^= b; h2 *= 1099511628211ull;
            h2 ^= b << 1; h2 *= 1099511628211ull;
        }
    }
};

static void print_select(const char* tag, const srdir::SelectStats& s, U pairs_fnv, U pairs_fnv2,
                         double wall_s, const std::string& extra = "") {
    std::fprintf(stderr,
        "%s mode=%s candidate_first_bytes=%" PRIu64 " candidate_lists=%" PRIu64
        " candidate_types=%" PRIu64 " types_scanned=%" PRIu64 " types_selected=%" PRIu64
        " shapes_scanned=%" PRIu64 " shapes_selected=%" PRIu64 " descriptors=%" PRIu64
        " rows=%" PRIu64 " type_count=%" PRIu64 " type_lo=%" PRIu64 " type_hi=%" PRIu64
        " rank_lo=%" PRIu64 " rank_hi=%" PRIu64 " rank_count=%" PRIu64
        " excluded_descriptors=%" PRIu64 " excluded_rows=%" PRIu64
        " page_loads=%" PRIu64 " page_bytes=%" PRIu64 " dispatch_bytes_logical=%" PRIu64
        " blocks_read=%" PRIu64 " ref_bytes_read=%" PRIu64 " vox_bytes_read=%" PRIu64
        " payload_bytes_read=%" PRIu64 " total_col_bytes=%" PRIu64
        " last_included_key_len=%" PRIu64 " last_included_key_hex=%s"
        " broad_fallback=%d pairs_fnv64=%" PRIu64 " pairs_fnv2=%" PRIu64 " wall_s=%.6f%s\n",
        tag, s.mode.c_str(), s.candidate_first_bytes, s.candidate_lists, s.candidate_types,
        s.types_scanned, s.types_selected, s.shapes_scanned, s.shapes_selected, s.descriptors,
        s.rows, s.types_selected, s.type_lo, s.type_hi, s.rank_lo, s.rank_hi, s.rank_count,
        s.excluded_descriptors, s.excluded_rows, s.page_loads, s.page_bytes,
        s.dispatch_bytes_logical, s.blocks_read, s.ref_bytes_read, s.vox_bytes_read,
        s.payload_bytes_read, s.total_col_bytes(), s.last_included_key_len,
        srdir::hex_prefix(s.last_included_key).c_str(), int(s.broad_fallback), pairs_fnv,
        pairs_fnv2, wall_s, extra.c_str());
}

static int cmd_select(int argc, char** argv, bool prefix_mode) {
    if (argc < 4) {
        std::fprintf(stderr, "%s COLS DIR %s [--cache-pages N] [--credit N] [--verify-digest] "
                             "[--expect-n N] [--dump-pairs PATH]\n",
                     prefix_mode ? "select-prefix" : "select",
                     prefix_mode ? "PREFIX_HEX" : "LO_HEX HI_HEX");
        return 2;
    }
    const std::string cols = argv[1], dir = argv[2];
    std::vector<uint8_t> lo, hi;
    if (prefix_mode) {
        const auto prefix = srdir::parse_hex(argv[3], "prefix_hex");
        srdir::need(!prefix.empty(), "prefix_empty");
        srdir::prefix_interval(prefix, lo, hi);
    } else {
        if (argc < 5) { std::fprintf(stderr, "select needs LO_HEX HI_HEX\n"); return 2; }
        lo = srdir::parse_hex(argv[3], "lo_hex");
        hi = srdir::parse_hex(argv[4], "hi_hex");
    }
    srdir::Config cfg;
    cfg.cache_pages = parse_u(arg_after(argc, argv, "--cache-pages", "8"), "cache_pages");
    if (has_arg(argc, argv, "--credit")) {
        cfg.credit_set = true;
        cfg.credit_bytes = parse_u(arg_after(argc, argv, "--credit"), "credit");
    }
    cfg.verify_digest = has_arg(argc, argv, "--verify-digest");
    const std::string dump = arg_after(argc, argv, "--dump-pairs", "");
    const std::string expect_n_s = arg_after(argc, argv, "--expect-n", "");
    const double t0 = now_s();
    srdir::Directory d(dir, cfg);
    if (cfg.verify_digest) d.verify_all(true);
    if (!expect_n_s.empty()) {
        const U en = parse_u(expect_n_s, "expect_n");
        srdir::need(d.header().n == en, "geometry_n");
    }
    srdir::Selector sel(d, cols);
    int dfd = -1;
    if (!dump.empty()) {
        dfd = ::open(dump.c_str(), O_CREAT | O_WRONLY | O_TRUNC | O_CLOEXEC, 0600);
        srdir::need(dfd >= 0, "dump_create", dump.c_str());
    }
    PairHasher ph2;
    struct RawSink {
        PairHasher* ph;
        int fd;
        void operator()(U type, U off, U, U, U) {
            ph->feed(type); ph->feed(off);
            if (fd >= 0) { U p[2] = {type, off}; write_all(fd, p, sizeof(p)); }
        }
    } rs{&ph2, dfd};
    srdir::SelectStats st;
    sel.run(lo, hi, rs, st);
    const double t1 = now_s();
    if (dfd >= 0) ::close(dfd);
    std::string extra;
    if (prefix_mode) {
        char b[128];
        std::snprintf(b, sizeof b, " lo_hex=%s hi_hex=%s", srdir::hex_prefix(lo).c_str(),
                      srdir::hex_prefix(hi).c_str());
        extra = b;
    }
    print_select("SRDIR_SELECT", st, ph2.h, ph2.h2, t1 - t0, extra);
    return 0;
}

static int cmd_reference(int argc, char** argv, bool prefix_mode) {
    if (argc < 4) {
        std::fprintf(stderr, "%s COLS N %s [--dump-pairs PATH]\n",
                     prefix_mode ? "reference-prefix" : "reference",
                     prefix_mode ? "PREFIX_HEX" : "LO_HEX HI_HEX");
        return 2;
    }
    const std::string cols = argv[1];
    const U n = parse_u(argv[2], "n");
    std::vector<uint8_t> lo, hi;
    if (prefix_mode) {
        const auto prefix = srdir::parse_hex(argv[3], "prefix_hex");
        srdir::need(!prefix.empty(), "prefix_empty");
        srdir::prefix_interval(prefix, lo, hi);
    } else {
        if (argc < 5) { std::fprintf(stderr, "reference needs LO_HEX HI_HEX\n"); return 2; }
        lo = srdir::parse_hex(argv[3], "lo_hex");
        hi = srdir::parse_hex(argv[4], "hi_hex");
    }
    const std::string dump = arg_after(argc, argv, "--dump-pairs", "");
    int dfd = -1;
    if (!dump.empty()) {
        dfd = ::open(dump.c_str(), O_CREAT | O_WRONLY | O_TRUNC | O_CLOEXEC, 0600);
        srdir::need(dfd >= 0, "dump_create", dump.c_str());
    }
    const double t0 = now_s();
    srdir::SelectStats st;
    st.mode = "reference";
    U total_desc = 0, total_rows = 0;
    PairHasher ph;
    bool have_terminal = false;
    std::vector<uint8_t> payload;
    stream_columns(cols, n, [&](U t, const uint8_t* p, U plen, U pos, U width, U freq, U slot, U nn) {
        srdir::need(width > 0 && freq > 0, "reference_type_extent");
        srdir::need(pos < nn && width <= nn - pos, "reference_ref_extent");
        const bool last = (width == nn - pos);
        if (last) {
            srdir::need(!have_terminal && freq == 1, "reference_terminal");
            have_terminal = true;
            srdir::need(plen == width, "reference_terminal_stride");
        } else {
            srdir::need(plen == width + 8, "reference_payload_stride");
        }
        total_desc += width;
        total_rows += width * freq;
        const U head = slot + 1;
        bool sel_type = false;
        for (U o = 0; o < width; ++o) {
            const uint8_t* kp = p + o;
            const U klen = plen - o;
            if (!lo.empty() && srdir::key_cmp(kp, klen, lo.data(), U(lo.size())) < 0) continue;
            if (!hi.empty() && srdir::key_cmp(kp, klen, hi.data(), U(hi.size())) >= 0) continue;
            if (!sel_type) {
                sel_type = true;
                ++st.types_selected;
                st.type_lo = std::min(st.type_lo, t);
                st.type_hi = std::max(st.type_hi, t);
                st.rank_lo = std::min(st.rank_lo, head);
                st.rank_hi = std::max(st.rank_hi, head + freq - 1);
                st.rank_count += freq;
            }
            ++st.shapes_selected;
            ++st.descriptors;
            st.rows += freq;
            if (st.last_included_key_len == 0 ||
                srdir::key_cmp(kp, klen, st.last_included_key.data(),
                               U(st.last_included_key.size())) > 0) {
                st.last_included_key.assign(kp, kp + klen);
                st.last_included_key_len = klen;
            }
            ph.feed(t); ph.feed(o);
            if (dfd >= 0) { U pair[2] = {t, o}; write_all(dfd, pair, sizeof(pair)); }
        }
        ++st.types_scanned;
        st.shapes_scanned += width;
        st.candidate_types = st.types_scanned;
    });
    srdir::need(total_rows == n, "reference_rows_total");
    const double t1 = now_s();
    if (dfd >= 0) ::close(dfd);
    st.excluded_descriptors = total_desc - st.descriptors;
    st.excluded_rows = n - st.rows;
    st.page_loads = st.page_bytes = 0;
    // The reference scan read every owned byte and all refs/header entries.
    {
        struct stat rs {}, vs {};
        const std::string rp_ = cols + "/phrases.ref", vp_ = cols + "/vocab";
        const int rfd = ::open(rp_.c_str(), O_RDONLY | O_CLOEXEC);
        const int vfd = ::open(vp_.c_str(), O_RDONLY | O_CLOEXEC);
        srdir::need(rfd >= 0 && vfd >= 0, "reference_columns");
        srdir::need(::fstat(rfd, &rs) == 0 && ::fstat(vfd, &vs) == 0, "reference_stat");
        st.ref_bytes_read = U(rs.st_size);
        const U k = U(rs.st_size) / 24;
        st.vox_bytes_read = 8 * (k + 1);
        st.payload_bytes_read = U(vs.st_size) - st.vox_bytes_read;
        ::close(rfd); ::close(vfd);
    }
    if (st.type_lo == ~U(0)) { st.type_lo = 0; st.type_hi = 0; }
    if (st.rank_lo == ~U(0)) { st.rank_lo = 0; st.rank_hi = 0; }
    print_select("SRDIR_REFERENCE", st, ph.h, ph.h2, t1 - t0);
    return 0;
}

static int cmd_verify(int argc, char** argv) {
    if (argc < 2) { std::fprintf(stderr, "verify DIR [--cache-pages N] [--credit N]\n"); return 2; }
    const std::string dir = argv[1];
    srdir::Config cfg;
    cfg.cache_pages = parse_u(arg_after(argc, argv, "--cache-pages", "8"), "cache_pages");
    if (has_arg(argc, argv, "--credit")) {
        cfg.credit_set = true;
        cfg.credit_bytes = parse_u(arg_after(argc, argv, "--credit"), "credit");
    }
    const double t0 = now_s();
    srdir::Directory d(dir, cfg);
    d.verify_all(true);
    const double t1 = now_s();
    const auto& h = d.header();
    std::fprintf(stderr,
        "SRDIR_VERIFY PASS n=%" PRIu64 " m=%" PRIu64 " k=%" PRIu64 " descriptors=%" PRIu64
        " pair_entries=%" PRIu64 " block_count=%" PRIu64 " dispatch_bytes=%" PRIu64
        " list_entries=%" PRIu64 " broad_lists=%" PRIu64 " digest=%" PRIu64
        " page_loads=%" PRIu64 " page_bytes=%" PRIu64 " wall_s=%.6f\n",
        h.n, h.m, h.k, h.descriptors, h.pair_entries, h.block_count, h.dispatch_bytes,
        h.list_entries, h.broad_lists, h.digest, d.page_loads(), d.page_bytes_read(), t1 - t0);
    return 0;
}

static int cmd_lookup(int argc, char** argv) {
    if (argc < 3) { std::fprintf(stderr, "lookup DIR PREFIX_HEX [PREFIX_HEX...] [--iters N]\n"); return 2; }
    const std::string dir = argv[1];
    std::vector<std::vector<uint8_t>> prefixes;
    for (int i = 2; i < argc; ++i) {
        if (argv[i][0] == '-' && argv[i][1] == '-') { ++i; continue; }
        prefixes.push_back(srdir::parse_hex(argv[i], "prefix_hex"));
    }
    srdir::need(!prefixes.empty(), "lookup_prefixes");
    const U iters = parse_u(arg_after(argc, argv, "--iters", "100000"), "iters");
    srdir::Config cfg;
    srdir::Directory d(dir, cfg);
    // Warm the page cache with one pass first.
    U desc = 0, rows = 0;
    std::vector<unsigned> exact(prefixes.size(), 0);
    for (size_t i = 0; i < prefixes.size(); ++i)
        exact[i] = d.radix_count(prefixes[i], desc, rows) ? 1 : 0;
    const double t0 = now_s();
    for (U it = 0; it < iters; ++it) {
        const size_t i = size_t(it % prefixes.size());
        const bool ok = d.radix_count(prefixes[i], desc, rows);
        if (!ok) { desc = 0; rows = 0; }
    }
    const double t1 = now_s();
    for (size_t i = 0; i < prefixes.size(); ++i) {
        const bool ok = d.radix_count(prefixes[i], desc, rows);
        if (!ok) { desc = rows = 0; }
        std::fprintf(stderr, "SRDIR_LOOKUP prefix_hex=%s len=%zu exact=%d descriptors=%" PRIu64
                             " rows=%" PRIu64 "\n",
                     srdir::hex_prefix(prefixes[i]).c_str(), prefixes[i].size(), int(ok), desc, rows);
    }
    std::fprintf(stderr, "SRDIR_LOOKUP_BENCH iters=%" PRIu64 " prefixes=%zu total_s=%.6f ns_per_op=%.3f"
                         " page_loads=%" PRIu64 "\n",
                 iters, prefixes.size(), t1 - t0, (t1 - t0) * 1e9 / double(iters),
                 d.page_loads());
    return 0;
}

int main(int argc, char** argv) {
    const char* gate = std::getenv("PFP_SHAPE_RADIX_DIRECTORY");
    if (!gate || std::strcmp(gate, "1") != 0) {
        std::fprintf(stderr, "shape_radix_directory_lab refused: runtime gate "
                             "PFP_SHAPE_RADIX_DIRECTORY=1 required\n");
        return 75;
    }
    if (argc < 2) {
        std::fprintf(stderr, "usage: shape_radix_directory_lab "
                             "build|select|select-prefix|reference|reference-prefix|verify|lookup ...\n");
        return 2;
    }
    const std::string cmd = argv[1];
    try {
        if (cmd == "build") return cmd_build(argc - 1, argv + 1);
        if (cmd == "select") return cmd_select(argc - 1, argv + 1, false);
        if (cmd == "select-prefix") return cmd_select(argc - 1, argv + 1, true);
        if (cmd == "reference") return cmd_reference(argc - 1, argv + 1, false);
        if (cmd == "reference-prefix") return cmd_reference(argc - 1, argv + 1, true);
        if (cmd == "verify") return cmd_verify(argc - 1, argv + 1);
        if (cmd == "lookup") return cmd_lookup(argc - 1, argv + 1);
        std::fprintf(stderr, "unknown command %s\n", cmd.c_str());
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "SRDIR_LAB_ERROR %s\n", e.what());
        return 1;
    }
}
