// Private W28/W29 lexical-superband vertical-slice lab.
// Compile with -DPFP_LEXICAL_SUPERBAND.  Not part of the product build.
// W29 adds interval [key_lo,key_hi) manifests (v2), previous boundary/state
// and ROWGRP01 v2 carry consumption, exact end_boundary detection, and
// manifest/carry refusal by named version/magic.
#include "rolling/lexical_superband.hpp"
#ifdef PFP_RANK_METADATA_CACHE
#include "rolling/occurrence_rank_cache.hpp"
#endif
#include "rolling/finite_emit64.hpp"
#include <chrono>
#include <cmath>
#include <memory>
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
static std::string read_text_file(const std::string& path) {
    int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) throw std::runtime_error("open " + path + ": " + std::strerror(errno));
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

static std::string arg_ref(int argc, char** argv, const std::string& name) {
    for (int i = 1; i + 1 < argc; ++i) if (argv[i] == name) return argv[i + 1];
    return {};
}
static bool has_arg(int argc, char** argv, const std::string& name) {
    for (int i = 1; i < argc; ++i) if (argv[i] == name) return true;
    return false;
}

#ifdef PFP_RANK_METADATA_CACHE
static rankcache::Config rank_cache_config(int argc, char** argv) {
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
    if (has_arg(argc, argv, "--credit")) {
        cfg.credit_set = true;
        cfg.credit_bytes = std::strtoull(arg_ref(argc, argv, "--credit").c_str(), nullptr, 10);
    }
    if (has_arg(argc, argv, "--max-cache-bytes"))
        cfg.max_bytes = std::strtoull(arg_ref(argc, argv, "--max-cache-bytes").c_str(), nullptr, 10);
    if (has_arg(argc, argv, "--verify-cache")) cfg.verify_digest = true;
    return cfg;
}
static void print_rank_cache_line(const char* tag, const superband::SuperbandView& v,
                                  const rankcache::Reader* rc) {
    if (!rc) return;
    const auto& cfg = rc->config();
    std::fprintf(stderr,
        "%s used=%d hits=%" PRIu64 " misses=%" PRIu64
        " records_cached=%" PRIu64 " records_computed=%" PRIu64
        " groups_cached=%" PRIu64 " page_loads=%" PRIu64 " page_bytes=%" PRIu64
        " file_bytes=%" PRIu64 " records=%" PRIu64 " groups=%" PRIu64
        " cache_pages=%" PRIu64 " credit_set=%d credit_bytes=%" PRIu64 "\n",
        tag, int(v.rank_cache_used), v.rank_cache_hits, v.rank_cache_misses,
        v.rank_cache_records_cached, v.rank_cache_records_computed,
        v.rank_cache_groups_cached, v.rank_cache_page_loads, v.rank_cache_page_bytes,
        rc->file_bytes(), rc->header().records, rc->header().groups,
        cfg.cache_pages, int(cfg.credit_set), cfg.credit_bytes);
}
#endif
#ifdef PFP_RANK_METADATA_CACHE
static void print_shared_store_line(const char* tag, const superband::SuperbandView& v,
                                    const rankcache::SharedStore& sh) {
    const auto s = sh.stats();
    std::fprintf(stderr,
        "%s used=%d records=%" PRIu64 " groups=%" PRIu64 " file_bytes=%" PRIu64
        " store_bytes=%" PRIu64 " records_bytes=%" PRIu64 " group_meta_bytes=%" PRIu64
        " group_tree_bytes=%" PRIu64 " rmq_values=%" PRIu64
        " retained_metadata_bytes=%" PRIu64 " head_types=%zu head_rank_bytes=%" PRIu64
        " head_end_bytes=%" PRIu64 " closure_bits_bytes=%" PRIu64
        " load_page_loads=%" PRIu64 " load_page_bytes=%" PRIu64 "\n",
        tag, int(v.shared_store_used), s.records, s.groups, s.file_bytes, s.store_bytes,
        s.record_bytes * s.records, s.group_bytes, s.group_tree_bytes, s.rmq_values,
        v.metadata_bytes(), v.head_count(),
        U(v.head_ranks.capacity()) * sizeof(U) + U(v.head_ranks32.capacity()) * sizeof(uint32_t),
        U(v.head_end32.capacity()) * sizeof(uint32_t),
        U(v.closure_bits.capacity()) * sizeof(uint64_t), s.load_page_loads, s.load_page_bytes);
}
#endif

static std::map<std::string, std::string> parse_kv_file(const std::string& path) {
    const std::string text = read_text_file(path);
    std::map<std::string, std::string> kv;
    size_t at = 0;
    while (at < text.size()) {
        size_t eol = text.find('\n', at);
        if (eol == std::string::npos) eol = text.size();
        std::string line = text.substr(at, eol - at);
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (!line.empty()) {
            const size_t eq = line.find('=');
            if (eq == std::string::npos) throw std::runtime_error("state line missing '=': " + line);
            const std::string key = line.substr(0, eq);
            if (kv.count(key)) throw std::runtime_error("duplicate state key: " + key);
            kv[key] = line.substr(eq + 1);
        }
        at = eol + 1;
    }
    return kv;
}
static std::string kv_get(const std::map<std::string, std::string>& kv, const std::string& key) {
    const auto it = kv.find(key);
    if (it == kv.end()) throw std::runtime_error("state missing key " + key);
    return it->second;
}
static superband::U kv_u64(const std::map<std::string, std::string>& kv, const std::string& key) {
    const std::string v = kv_get(kv, key);
    char* end = nullptr;
    const unsigned long long x = std::strtoull(v.c_str(), &end, 10);
    if (v.empty() || !end || *end != '\0') throw std::runtime_error("state key " + key + " is not decimal: " + v);
    return superband::U(x);
}
static bool kv_bool(const std::map<std::string, std::string>& kv, const std::string& key) {
    const std::string v = kv_get(kv, key);
    if (v == "1" || v == "true") return true;
    if (v == "0" || v == "false") return false;
    throw std::runtime_error("state key " + key + " is not boolean: " + v);
}

struct ParsedState {
    std::map<std::string, std::string> kv;
    bool have_prev = false;
    superband::BoundaryInput in;
    std::string key_lo_hex, key_hi_hex;
    std::string first_included_key_hex, last_included_key_hex;
    std::string first_excluded_key_hex, last_excluded_left_key_hex;
    superband::U n = 0, row_base = 0, rows = 0, descriptor_rows = 0, descriptor_count = 0;
    superband::U run_base = 0, last_row_pred = 0, next_first_pred = 0;
    std::string end_boundary;
};

static ParsedState load_state(const std::string& path, bool allow_terminal = false) {
    ParsedState ps;
    ps.kv = parse_kv_file(path);
    const std::string magic = kv_get(ps.kv, "magic");
    const superband::U version = kv_u64(ps.kv, "version");
    if (magic != superband::STATE_MAGIC)
        superband::refuse_band("superband boundary state magic '" + magic + "' version " +
                               std::to_string(version) + " is incompatible; expected " +
                               superband::STATE_MAGIC + " version " +
                               std::to_string(superband::STATE_VERSION));
    if (version != superband::STATE_VERSION)
        superband::refuse_band("superband boundary state version " + std::to_string(version) +
                               " is incompatible; expected " + superband::STATE_MAGIC + " version " +
                               std::to_string(superband::STATE_VERSION) + " (" + path + ")");
    auto hex_of = [&](const std::string& k) { return superband::parse_hex(kv_get(ps.kv, k)); };
    ps.key_lo_hex = kv_get(ps.kv, "key_lo_hex");
    ps.key_hi_hex = kv_get(ps.kv, "key_hi_hex");
    ps.first_included_key_hex = kv_get(ps.kv, "first_included_key_hex");
    ps.last_included_key_hex = kv_get(ps.kv, "last_included_key_hex");
    ps.first_excluded_key_hex = kv_get(ps.kv, "first_excluded_key_hex");
    ps.last_excluded_left_key_hex = kv_get(ps.kv, "last_excluded_left_key_hex");
    ps.n = kv_u64(ps.kv, "n");
    ps.row_base = kv_u64(ps.kv, "row_base");
    ps.rows = kv_u64(ps.kv, "rows");
    ps.descriptor_rows = kv_u64(ps.kv, "descriptor_rows");
    ps.descriptor_count = kv_u64(ps.kv, "descriptor_count");
    ps.run_base = kv_u64(ps.kv, "run_base");
    ps.last_row_pred = kv_u64(ps.kv, "last_row_pred");
    ps.next_first_pred = kv_u64(ps.kv, "next_first_pred");
    ps.end_boundary = kv_get(ps.kv, "end_boundary");
    ps.in.have_prev = true;
    ps.in.prev_magic = magic;
    ps.in.prev_version = version;
    ps.in.prev_key_lo = hex_of("key_lo_hex");
    ps.in.prev_key_hi = hex_of("key_hi_hex");
    ps.in.prev_first_included_key = hex_of("first_included_key_hex");
    ps.in.prev_last_included_key = hex_of("last_included_key_hex");
    ps.in.prev_first_excluded_key = hex_of("first_excluded_key_hex");
    ps.in.prev_last_excluded_left_key = hex_of("last_excluded_left_key_hex");
    ps.in.prev_row_base = ps.row_base;
    ps.in.prev_rows = ps.rows;
    ps.in.prev_descriptor_rows = ps.descriptor_rows;
    ps.in.prev_first_included_type = kv_u64(ps.kv, "first_included_type");
    ps.in.prev_first_included_off = kv_u64(ps.kv, "first_included_off");
    ps.in.prev_last_included_type = kv_u64(ps.kv, "last_included_type");
    ps.in.prev_last_included_off = kv_u64(ps.kv, "last_included_off");
    ps.in.prev_first_excluded_type = kv_u64(ps.kv, "first_excluded_type");
    ps.in.prev_first_excluded_off = kv_u64(ps.kv, "first_excluded_off");
    ps.in.prev_last_excluded_left_type = kv_u64(ps.kv, "last_excluded_left_type");
    ps.in.prev_last_excluded_left_off = kv_u64(ps.kv, "last_excluded_left_off");
    ps.in.prev_last_row_pred = ps.last_row_pred;
    if (ps.end_boundary != "fresh" && ps.end_boundary != "continue" &&
        !(allow_terminal && ps.end_boundary == "terminal"))
        superband::refuse_band("superband boundary state end_boundary '" + ps.end_boundary +
                               "' is not fresh or continue; terminal/pending states cannot seed a middle superband");
    ps.in.have_prev_end = true;
    ps.in.prev_end_continue = (ps.end_boundary == "continue");
    return ps;
}

static superband::BoundaryInput boundary_input_from_args(int argc, char** argv) {
    superband::BoundaryInput in;
    if (has_arg(argc, argv, "--prev-state")) {
        ParsedState ps = load_state(arg_ref(argc, argv, "--prev-state"));
        in = ps.in;
    }
    if (has_arg(argc, argv, "--carry-in")) {
        in.have_carry = true;
        in.carry = superband::load_carry_header(arg_ref(argc, argv, "--carry-in"));
    }
    return in;
}

static std::array<uint8_t, 257> load_code_map(const std::string& histogram_path) {
    std::vector<uint64_t> hist(256, 0);
    int fd = ::open(histogram_path.c_str(), O_RDONLY | O_CLOEXEC);
    if (fd < 0) throw std::runtime_error("open histogram " + histogram_path);
    const size_t bytes = 256 * 8;
    size_t at = 0;
    while (at < bytes) {
        ssize_t z = ::read(fd, reinterpret_cast<uint8_t*>(hist.data()) + at, bytes - at);
        if (z < 0 && errno == EINTR) continue;
        if (z <= 0) { ::close(fd); throw std::runtime_error("short histogram"); }
        at += size_t(z);
    }
    ::close(fd);
    std::array<uint8_t, 257> map{};
    unsigned code = 1;
    for (unsigned b = 0; b < 256; ++b) if (hist[b]) map[b] = uint8_t(code++);
    for (unsigned b = 0; b < 256; ++b) if (!hist[b]) map[b] = uint8_t(code++);
    map[256] = 0;
    return map;
}

static void write_state_file(const std::string& path, const superband::Manifest& m,
                             const superband::SuperbandView& v) {
    std::string s;
    auto add = [&](const std::string& k, const std::string& val) { s += k + "=" + val + "\n"; };
    auto num = [](superband::U x) { return std::to_string(x); };
    add("magic", superband::STATE_MAGIC);
    add("version", std::to_string(superband::STATE_VERSION));
    add("boundary_schema_version", std::to_string(superband::BOUNDARY_SCHEMA_VERSION));
    add("n", num(m.n));
    add("key_lo_hex", superband::hex_prefix(v.key_lo, size_t(-1)));
    add("key_hi_hex", superband::hex_prefix(v.key_hi, size_t(-1)));
    add("first_included_key_hex", superband::hex_prefix(m.first_included_key, size_t(-1)));
    add("last_included_key_hex", superband::hex_prefix(m.last_included_key, size_t(-1)));
    add("first_excluded_key_hex", superband::hex_prefix(m.first_excluded_key, size_t(-1)));
    add("last_excluded_left_key_hex", superband::hex_prefix(m.last_excluded_left_key, size_t(-1)));
    add("first_included_type", num(m.first_included_type));
    add("first_included_off", num(m.first_included_off));
    add("last_included_type", num(m.last_included_type));
    add("last_included_off", num(m.last_included_off));
    add("first_excluded_type", num(m.first_excluded_type));
    add("first_excluded_off", num(m.first_excluded_off));
    add("last_excluded_left_type", num(m.last_excluded_left_type));
    add("last_excluded_left_off", num(m.last_excluded_left_off));
    add("row0_included", m.row0_included ? "1" : "0");
    add("row_base", num(m.row_base));
    add("rows", num(m.rows));
    add("descriptor_rows", num(m.descriptor_rows));
    add("descriptor_count", num(m.descriptor_count));
    add("run_base", num(m.run_base));
    add("first_descriptor_row_pred", num(m.first_descriptor_row_pred));
    add("last_row_pred", num(m.last_row_pred));
    add("next_first_pred", num(m.next_first_pred));
    add("end_boundary", m.end_boundary);
    if (!path.empty()) {
        int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        if (fd < 0) throw std::runtime_error("create state " + path);
        write_all(fd, s.data(), s.size());
        ::close(fd);
    }
}

static std::string json_scalar(const std::string& js, const std::string& key) {
    const std::string pat = "\"" + key + "\"";
    size_t at = js.find(pat);
    if (at == std::string::npos) throw std::runtime_error("manifest missing " + pat);
    at = js.find(':', at + pat.size());
    if (at == std::string::npos) throw std::runtime_error("manifest lacks ':' after " + pat);
    ++at;
    while (at < js.size() && (js[at] == ' ' || js[at] == '\t' || js[at] == '\n')) ++at;
    if (at < js.size() && js[at] == '"') {
        const size_t end = js.find('"', at + 1);
        if (end == std::string::npos) throw std::runtime_error("manifest unterminated string " + pat);
        return js.substr(at + 1, end - at - 1);
    }
    size_t end = at;
    while (end < js.size() && (std::isalnum(static_cast<unsigned char>(js[end])) || js[end] == '.' || js[end] == '-'))
        ++end;
    return js.substr(at, end - at);
}

static void emit_manifest_json(const superband::Manifest& m, const superband::SuperbandView& v,
                               const std::string& path) {
    auto hex_field = [](const char* name, const std::vector<uint8_t>& k) {
        return std::string(name) + "_len\":" + std::to_string(k.size()) +
               ", \"" + name + "_hex\":\"" + superband::hex_prefix(k, 128) + "\"" +
               ", \"" + name + "_fnv64\":" +
               std::to_string(superband::fnv64(k.empty() ? U(0) : k.data(), U(k.size())));
    };
    std::string j;
    j += "{\n";
    j += "  \"magic\":\"" + std::string(superband::MANIFEST_MAGIC) + "\", \"version\":" +
         std::to_string(superband::MANIFEST_VERSION) + ", \"boundary_schema_version\":" +
         std::to_string(superband::BOUNDARY_SCHEMA_VERSION) + ",\n";
    j += "  \"contract\":\"contiguous complete-finite-key interval [key_lo,key_hi), closed under equal complete finite keys\",\n";
    j += "  \"key_lo_hex\":\"" + m.key_lo_hex + "\", \"key_hi_hex\":\"" + m.key_hi_hex + "\",\n";
    j += "  \"row0_included\":" + std::string(m.row0_included ? "true" : "false") +
         ", \"row_base\":" + std::to_string(m.row_base) + ", \"rows\":" + std::to_string(m.rows) +
         ", \"row_end\":" + std::to_string(m.row_end) +
         ", \"run_base\":" + std::to_string(m.run_base) + ",\n";
    j += "  \"descriptor_count\":" + std::to_string(m.descriptor_count) +
         ", \"descriptor_rows\":" + std::to_string(m.descriptor_rows) + ",\n";
    j += "  \"type_count\":" + std::to_string(m.type_count) +
         ", \"type_lo\":" + std::to_string(m.type_lo) + ", \"type_hi\":" + std::to_string(m.type_hi) + ",\n";
    j += "  \"rank_lo\":" + std::to_string(m.rank_lo) + ", \"rank_hi\":" + std::to_string(m.rank_hi) +
         ", \"rank_count\":" + std::to_string(m.rank_count) +
         ", \"head_group_count\":" + std::to_string(m.head_group_count) + ",\n";
    j += "  \"prev_defaults\":{\"incoming_key_hex\":\"" +
         superband::hex_prefix(m.prev_present ? m.last_excluded_left_key : std::vector<uint8_t>{}) +
         "\", \"incoming_rank\":0, \"row0_p\":" + std::to_string(m.row0_p) +
         ", \"row0_h\":" + std::to_string(m.row0_h) + ", \"row0_b\":" + std::to_string(m.row0_b) +
         ", \"end_boundary\":\"" + m.end_boundary + "\"},\n";
    j += "  \"entry\":{\"left_boundary\":\"" + std::string(m.row0_included ? "empty" : "state") +
         "\", \"prev_present\":" + std::string(m.prev_present ? "true" : "false") +
         ", \"prev_magic\":\"" + m.prev_magic + "\", \"prev_version\":" + std::to_string(m.prev_version) +
         ", \"prev_row_base\":" + std::to_string(m.prev_row_base) +
         ", \"prev_rows\":" + std::to_string(m.prev_rows) +
         ", \"prev_run_base\":" + std::to_string(m.prev_run_base) +
         ", \"entry_continuation_ok\":" + std::string(m.entry_continuation_ok ? "true" : "false") +
         ", \"entry_first_key_ok\":" + std::string(m.entry_first_key_ok ? "true" : "false") +
         ", \"entry_last_key_ok\":" + std::string(m.entry_last_key_ok ? "true" : "false") +
         ", \"carry_in_present\":" + std::string(m.carry_in_present ? "true" : "false") +
         ", \"carry_in_magic\":" + std::to_string(m.carry_in_magic) +
         ", \"carry_in_version\":" + std::to_string(m.carry_in_version) +
         ", \"carry_in_n\":" + std::to_string(m.carry_in_n) +
         ", \"carry_in_row_base\":" + std::to_string(m.carry_in_row_base) +
         ", \"carry_in_run_base\":" + std::to_string(m.carry_in_run_base) +
         ", \"carry_in_prev\":" + std::to_string(m.carry_in_prev) +
         ", \"carry_in_idx_row\":" + std::to_string(m.carry_in_idx_row) +
         ", \"carry_in_open\":" + std::string(m.carry_in_open ? "true" : "false") +
         ", \"carry_in_boundary_fresh\":" + std::string(m.carry_in_boundary_fresh ? "true" : "false") +
         ", \"carry_in_code\":" + std::to_string(m.carry_in_code) +
         ", \"carry_in_len\":" + std::to_string(m.carry_in_len) +
         ", \"carry_in_h\":" + std::to_string(m.carry_in_h) +
         ", \"carry_in_t\":" + std::to_string(m.carry_in_t) +
         ", \"carry_in_top\":" + std::to_string(m.carry_in_top) +
         ", \"carry_in_interior\":" + std::to_string(m.carry_in_interior) +
         ", \"carry_in_fixes\":" + std::to_string(m.carry_in_fixes) +
         ", \"carry_in_consumed\":" + std::string(m.carry_in_consumed ? "true" : "false") + "},\n";
    j += "  \"boundary\":{\"left\":\"" + std::string(m.row0_included ? "empty" : "state") +
         "\", \"closure_ok\":" + std::string(m.closure_ok ? "true" : "false") +
         ", \"equal_split\":" + std::string(m.equal_split ? "true" : "false") +
         ", \"left_strict\":" + std::string(m.left_strict ? "true" : "false") +
         ", \"right_strict\":" + std::string(m.right_strict ? "true" : "false") +
         ", \"" + hex_field("first_included_key", m.first_included_key) +
         ", \"first_included_type\":" + std::to_string(m.first_included_type) +
         ", \"first_included_off\":" + std::to_string(m.first_included_off) +
         ", \"" + hex_field("last_included_key", m.last_included_key) +
         ", \"last_included_type\":" + std::to_string(m.last_included_type) +
         ", \"last_included_off\":" + std::to_string(m.last_included_off) +
         ", \"" + hex_field("last_excluded_left_key", m.last_excluded_left_key) +
         ", \"last_excluded_left_type\":" + std::to_string(m.last_excluded_left_type) +
         ", \"last_excluded_left_off\":" + std::to_string(m.last_excluded_left_off) +
         ", \"" + hex_field("first_excluded_key", m.first_excluded_key) +
         ", \"first_excluded_type\":" + std::to_string(m.first_excluded_type) +
         ", \"first_excluded_off\":" + std::to_string(m.first_excluded_off) +
         ", \"excluded_left_descriptors\":" + std::to_string(m.excluded_left_descriptors) +
         ", \"excluded_left_rows\":" + std::to_string(m.excluded_left_rows) +
         ", \"excluded_right_descriptors\":" + std::to_string(m.excluded_right_descriptors) +
         ", \"excluded_right_rows\":" + std::to_string(m.excluded_right_rows) +
         ", \"excluded_descriptors\":" + std::to_string(m.excluded_descriptors) +
         ", \"excluded_rows\":" + std::to_string(m.excluded_rows) +
         ", \"rows_before\":" + std::to_string(m.rows_before) +
         ", \"rows_after\":" + std::to_string(m.rows_after) + "},\n";
    j += "  \"exit\":{\"first_descriptor_row_pred\":" + std::to_string(m.first_descriptor_row_pred) +
         ", \"last_row_pred\":" + std::to_string(m.last_row_pred) +
         ", \"next_first_pred\":" + std::to_string(m.next_first_pred) +
         ", \"have_next_row\":" + std::string(m.have_next_row ? "true" : "false") +
         ", \"end_boundary\":\"" + m.end_boundary + "\"},\n";
    j += "  \"shape_census\":[";
    for (unsigned b = 0; b < 256; ++b) if (m.radix_descriptors[b] || m.radix_rows[b]) {
        j += (j.back() == '[' ? "\n    " : ",\n    ");
        j += "{\"radix\":" + std::to_string(b) + ",\"descriptors\":" +
             std::to_string(m.radix_descriptors[b]) + ",\"rows\":" +
             std::to_string(m.radix_rows[b]) + "}";
    }
    j += "\n  ],\n";
    j += "  \"total\":{\"n\":" + std::to_string(m.n) + ", \"m\":" + std::to_string(m.m) +
         ", \"k\":" + std::to_string(m.k) + ", \"terminal_type\":" + std::to_string(m.terminal_type) +
         ", \"total_descriptors\":" + std::to_string(m.total_descriptors) + "},\n";
    j += "  \"scratch\":{\"local_metadata_bytes\":" + std::to_string(m.metadata_bytes) +
         ", \"open_s\":" + std::to_string(v.open_s) + ", \"scan_s\":" + std::to_string(v.scan_s) +
         ", \"boundary_s\":" + std::to_string(v.boundary_s) + ", \"rank_map_s\":" + std::to_string(v.rank_s) +
         ", \"edge_s\":" + std::to_string(v.edge_s) +
         ", \"scanned_shapes\":" + std::to_string(v.scanned_shapes) +
         ", \"scanned_types\":" + std::to_string(v.scanned_types) +
         ", \"scanned_bytes\":" + std::to_string(v.scanned_bytes) + "}\n";
    j += "}\n";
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
        " excluded_left_descriptors=%" PRIu64 " excluded_left_rows=%" PRIu64
        " excluded_right_descriptors=%" PRIu64 " excluded_right_rows=%" PRIu64
        " page_loads=%" PRIu64 " page_bytes=%" PRIu64 " dispatch_bytes_logical=%" PRIu64
        " blocks_read=%" PRIu64 " ref_bytes_read=%" PRIu64 " vox_bytes_read=%" PRIu64
        " payload_bytes_read=%" PRIu64 " total_col_bytes=%" PRIu64 " broad_fallback=%d"
        " first_excluded_key_len=%" PRIu64 " first_excluded_key_hex=%s"
        " last_excluded_left_key_len=%" PRIu64 " last_excluded_left_key_hex=%s\n",
        tag, s.mode.c_str(), s.candidate_first_bytes, s.candidate_types, s.types_scanned,
        s.types_selected, s.shapes_scanned, s.shapes_selected, s.descriptors, s.rows,
        s.excluded_descriptors, s.excluded_rows,
        s.excluded_left_descriptors, s.excluded_left_rows,
        s.excluded_right_descriptors, s.excluded_right_rows,
        s.page_loads, s.page_bytes,
        s.dispatch_bytes_logical, s.blocks_read, s.ref_bytes_read, s.vox_bytes_read,
        s.payload_bytes_read, s.total_col_bytes(), int(s.broad_fallback),
        s.first_excluded_key_len, srdir::hex_prefix(s.first_excluded_key).c_str(),
        s.last_excluded_left_key_len, srdir::hex_prefix(s.last_excluded_left_key).c_str());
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

struct RowEdges {
    bool have_desc_first = false, have_last = false;
    U first_desc_p = 0, first_desc_b = 0;
    U last_p = 0, last_b = 0;
};

struct RowStreamSink {
    U& rows;
    U limit;
    RowEdges* edges = nullptr;
    bool sentinel_done = false;
    RowStreamSink(U& r, U lim, RowEdges* e = nullptr) : rows(r), limit(lim), edges(e) {}
    static void unpack(const finiteemit::Row& r, U& p, U& h, unsigned& b) {
        p = U(r.p) | (U((r.tag >> 9) & 2047) << 32);
        h = U(r.h) | (U((r.tag >> 20) & 2047) << 32);
        b = unsigned(r.tag & 511);
        (void)h;
    }
    void put(const finiteemit::Row& r, const uint8_t*, U) {
        U p = 0, h = 0; unsigned b = 0;
        unpack(r, p, h, b);
        if (edges) {
            if (!edges->have_desc_first) {
                edges->have_desc_first = true; edges->first_desc_p = p; edges->first_desc_b = b;
            }
            edges->have_last = true; edges->last_p = p; edges->last_b = b;
        }
        if (rows < limit) write_all(STDOUT_FILENO, &r, sizeof(r));
        ++rows;
    }
    void put(const finiteemit::Row& r) { put(r, nullptr, 0); }
    void put_sentinel(const finiteemit::Row& r) {
        if (rows < limit) write_all(STDOUT_FILENO, &r, sizeof(r));
        ++rows;
        sentinel_done = true;
    }
    void put_byte(unsigned) { ++rows; }
    void finish() {}
};

static int cmd_manifest(int argc, char** argv) {
    if (argc < 4) { std::fprintf(stderr, "manifest RAW COLS KEYHI_HEX [--key-lo HEX] [--prev-state P] [--carry-in C] [--out PATH] [--state-out P] [--probe] [--dir SRDIR]\n"); return 2; }
    const std::string raw = argv[1], cols = argv[2];
    auto hi = superband::parse_hex(argv[3]);
    const std::vector<uint8_t> lo = superband::parse_hex(arg_ref(argc, argv, "--key-lo"));
    const bool probe = has_arg(argc, argv, "--probe");
    const std::string dir = arg_after(argc, argv, "--dir", "");
    superband::BoundaryInput in = boundary_input_from_args(argc, argv);
    const bool have_boundary = has_arg(argc, argv, "--prev-state") || has_arg(argc, argv, "--carry-in");
    rawview::Stop stop{nullptr, 0};
    const bool has_selection = has_arg(argc, argv, "--selection");
#ifdef PFP_RANK_METADATA_CACHE
    std::unique_ptr<rankcache::Reader> rc;
    {
        const std::string rc_path = arg_after(argc, argv, "--rank-cache", "");
        if (!rc_path.empty() && !probe)
            rc = std::make_unique<rankcache::Reader>(rc_path, rank_cache_config(argc, argv));
    }
    // A dense full-partition union cache (records == m, ranks 1..m) uses the
    // bounded shared-store metadata path internally; sparse/partial caches
    // keep the streaming Reader path unchanged.
    std::unique_ptr<rankcache::SharedStore> shared_store;
    if (has_selection && rc && rc->header().records == rc->header().m)
        shared_store = std::make_unique<rankcache::SharedStore>(*rc);
#endif
    const double t0 = now_s();
    std::unique_ptr<superband::SuperbandView> vp;
    if (has_selection) {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store) {
            superband::SelectionStream st(arg_ref(argc, argv, "--selection"));
            vp = std::make_unique<superband::SuperbandView>(raw, cols, st, stop, nullptr,
                have_boundary ? &in : nullptr, !probe && !st.header.key_lo.empty(), !probe,
                shared_store.get());
        } else
#endif
        {
            const superband::SelectionInput sel = superband::load_selection_file(arg_ref(argc, argv, "--selection"));
            vp = std::make_unique<superband::SuperbandView>(raw, cols, sel, stop, nullptr,
                have_boundary ? &in : nullptr, !probe && !sel.key_lo.empty(), !probe
#ifdef PFP_RANK_METADATA_CACHE
                , rc.get()
#endif
                );
        }
    } else {
        vp = std::make_unique<superband::SuperbandView>(raw, cols, lo, hi, stop, nullptr,
            have_boundary ? &in : nullptr, !probe && !lo.empty(), !probe, dir, true
#ifdef PFP_RANK_METADATA_CACHE
            , rc.get()
#endif
            );
    }
    superband::SuperbandView& v = *vp;
    const double t1 = now_s();
#ifdef PFP_SHAPE_RADIX_DIRECTORY
    print_select_line("PFP_SUPERBAND_SELECT", v);
#endif
#ifdef PFP_RANK_METADATA_CACHE
    print_rank_cache_line("PFP_SUPERBAND_RANK_CACHE", v, rc.get());
#endif
#ifdef PFP_RANK_METADATA_CACHE
    if (shared_store) print_shared_store_line("PFP_SUPERBAND_SHARED_STORE", v, *shared_store);
#endif
    const std::string out = arg_after(argc, argv, "--out", "");
    emit_manifest_json(v.manifest(), v, out);
    const std::string state_out = arg_after(argc, argv, "--state-out", "");
    if (!state_out.empty()) write_state_file(state_out, v.manifest(), v);
    const auto& m = v.manifest();
    std::fprintf(stderr, "SUPERBAND_MANIFEST rows=%" PRIu64 " row_base=%" PRIu64 " row_end=%" PRIu64
        " descriptors=%" PRIu64 " types=%" PRIu64 " ranks=%" PRIu64 " run_base=%" PRIu64
        " end_boundary=%s first_pred=%" PRIu64 " last_pred=%" PRIu64 " next_pred=%" PRIu64
        " closure_ok=%d metadata_bytes=%" PRIu64 " view_s=%.6f scan_s=%.6f rank_s=%.6f edge_s=%.6f open_s=%.6f\n",
        m.rows, m.row_base, m.row_end, m.descriptor_count, m.type_count, m.rank_count, m.run_base,
        m.end_boundary.c_str(), m.first_descriptor_row_pred, m.last_row_pred, m.next_first_pred,
        int(m.closure_ok), m.metadata_bytes, t1 - t0, v.scan_s, v.rank_s, v.edge_s, v.open_s);
    return 0;
}

static int cmd_check_manifest(int argc, char** argv) {
    if (argc < 2) { std::fprintf(stderr, "check-manifest PATH\n"); return 2; }
    const std::string js = read_text_file(argv[1]);
    const std::string magic = json_scalar(js, "magic");
    const superband::U version = std::strtoull(json_scalar(js, "version").c_str(), nullptr, 10);
    const superband::U schema = std::strtoull(json_scalar(js, "boundary_schema_version").c_str(), nullptr, 10);
    if (magic != superband::MANIFEST_MAGIC)
        superband::refuse_band("superband manifest magic " + magic +
            " is incompatible; this reader requires " + superband::MANIFEST_MAGIC +
            " version " + std::to_string(superband::MANIFEST_VERSION));
    if (version != superband::MANIFEST_VERSION)
        superband::refuse_band("superband manifest version " + std::to_string(version) +
            " is incompatible; this reader requires " + superband::MANIFEST_MAGIC +
            " version " + std::to_string(superband::MANIFEST_VERSION));
    if (schema != superband::BOUNDARY_SCHEMA_VERSION)
        superband::refuse_band("superband boundary schema version " + std::to_string(schema) +
            " is incompatible; this reader requires boundary schema version " +
            std::to_string(superband::BOUNDARY_SCHEMA_VERSION));
    const superband::U row_base = std::strtoull(json_scalar(js, "row_base").c_str(), nullptr, 10);
    const superband::U rows = std::strtoull(json_scalar(js, "rows").c_str(), nullptr, 10);
    const superband::U row_end = std::strtoull(json_scalar(js, "row_end").c_str(), nullptr, 10);
    if (row_base + rows != row_end)
        superband::refuse_band("superband manifest row_base+rows != row_end");
    if (json_scalar(js, "closure_ok") != "true")
        superband::refuse_band("superband manifest boundary is not closed");
    if (json_scalar(js, "equal_split") != "false")
        superband::refuse_band("superband manifest splits an equal complete finite key");
    if (has_arg(argc, argv, "--state")) {
        const std::string st = arg_ref(argc, argv, "--state");
        (void)load_state(st, true); // named version/consistency refusal; terminal is valid for a final band state
    }
    std::fprintf(stderr, "SUPERBAND_MANIFEST_CHECK_PASS magic=%s version=%" PRIu64
        " boundary_schema=%" PRIu64 " row_base=%" PRIu64 " rows=%" PRIu64 " row_end=%" PRIu64 "\n",
        magic.c_str(), version, schema, row_base, rows, row_end);
    return 0;
}

static int cmd_carry_check(int argc, char** argv) {
    if (argc < 3) { std::fprintf(stderr, "carry-check --state STATE --carry CARRY --role in|out [--histogram H]\n"); return 2; }
    const std::string state_path = arg_ref(argc, argv, "--state");
    const std::string carry_path = arg_ref(argc, argv, "--carry");
    const std::string role = arg_ref(argc, argv, "--role");
    if (state_path.empty() || carry_path.empty() || (role != "in" && role != "out"))
        superband::refuse_band("carry-check needs --state, --carry and --role in|out");
    const ParsedState st = load_state(state_path, true);
    const bool terminal = (st.end_boundary == "terminal");
    const superband::CarryHeader c = superband::load_carry_header(carry_path, terminal);
    if (c.n != st.n + 1)
        superband::refuse_band("carry corpus extent " + std::to_string(c.n) + " is not state n+1 " +
                               std::to_string(st.n + 1));
    if (role == "in") {
        if (c.row_base != st.row_base)
            superband::refuse_band("carry-in row_base " + std::to_string(c.row_base) +
                                   " != state row_base " + std::to_string(st.row_base));
        if (c.run_base != st.run_base)
            superband::refuse_band("carry-in run_base " + std::to_string(c.run_base) +
                                   " != state run_base " + std::to_string(st.run_base));
        if (c.boundary_fresh && c.open)
            superband::refuse_band("carry-in claims a fresh boundary and an open run");
    } else {
        if (c.row_base != st.row_base + st.rows)
            superband::refuse_band("carry-out row_base " + std::to_string(c.row_base) +
                                   " != state row_end " + std::to_string(st.row_base + st.rows));
        const bool want_continue = (st.end_boundary == "continue");
        if (terminal) {
            // The product writer's to==n branch closes the last run at the
            // corpus end but leaves the carry's open/boundary_fresh artifact
            // (open=1, boundary_fresh=1, code=0); terminal state has no
            // continuation boundary to enforce.
            if (!c.boundary_fresh)
                superband::refuse_band("carry-out terminal boundary_fresh=" +
                                       std::to_string(int(c.boundary_fresh)) +
                                       " disagrees with state end_boundary terminal");
        } else {
            if (c.open != want_continue)
                superband::refuse_band("carry-out open=" + std::to_string(int(c.open)) +
                                       " disagrees with state end_boundary " + st.end_boundary);
            if (c.boundary_fresh != !want_continue)
                superband::refuse_band("carry-out boundary_fresh=" + std::to_string(int(c.boundary_fresh)) +
                                       " disagrees with state end_boundary " + st.end_boundary);
            const std::string hist = arg_ref(argc, argv, "--histogram");
            if (!hist.empty()) {
                const auto map = load_code_map(hist);
                const unsigned want_code = (st.last_row_pred <= 256) ? map[size_t(st.last_row_pred)] : 0;
                if (c.c != want_code)
                    superband::refuse_band("carry-out open/boundary code " + std::to_string(c.c) +
                                           " disagrees with last row predecessor " +
                                           std::to_string(st.last_row_pred) + " code " +
                                           std::to_string(want_code));
            }
        }
    }
    std::fprintf(stderr, "SUPERBAND_CARRY_CHECK_PASS role=%s path=%s row_base=%" PRIu64
        " run_base=%" PRIu64 " n=%" PRIu64 " open=%d boundary_fresh=%d code=%u len=%" PRIu64
        " idx_row=%" PRIu64 " fixes=%" PRIu64 " end_boundary=%s\n",
        role.c_str(), carry_path.c_str(), c.row_base, c.run_base, c.n, int(c.open),
        int(c.boundary_fresh), unsigned(c.c), c.len, c.idx_row, c.fixes_count, st.end_boundary.c_str());
    return 0;
}

static int cmd_view_oracle(int argc, char** argv) {
    if (argc < 4) { std::fprintf(stderr, "view-oracle RAW COLS KEYHI_HEX [--key-lo HEX] [--prev-state P] [--carry-in C] [--workers N] [--grant N] [--dir SRDIR]\n"); return 2; }
    const std::string raw = argv[1], cols = argv[2];
    auto hi = superband::parse_hex(argv[3]);
    const std::vector<uint8_t> lo = superband::parse_hex(arg_ref(argc, argv, "--key-lo"));
    superband::BoundaryInput in = boundary_input_from_args(argc, argv);
    const bool have_boundary = has_arg(argc, argv, "--prev-state") || has_arg(argc, argv, "--carry-in");
    int workers = std::max(1, std::atoi(arg_after(argc, argv, "--workers", "4").c_str()));
    U grant = std::strtoull(arg_after(argc, argv, "--grant", std::to_string(U(1) << 30)).c_str(), nullptr, 10);
    const std::string dir = arg_after(argc, argv, "--dir", "");
    const double t0 = now_s();
    rawview::Stop stop{nullptr, 0};
#ifdef PFP_RANK_METADATA_CACHE
    std::unique_ptr<rankcache::Reader> rc;
    {
        const std::string rc_path = arg_after(argc, argv, "--rank-cache", "");
        if (!rc_path.empty())
            rc = std::make_unique<rankcache::Reader>(rc_path, rank_cache_config(argc, argv));
    }
#endif
    std::unique_ptr<superband::SuperbandView> lvp;
    if (has_arg(argc, argv, "--selection")) {
        const superband::SelectionInput sel = superband::load_selection_file(arg_ref(argc, argv, "--selection"));
        lvp = std::make_unique<superband::SuperbandView>(raw, cols, sel, stop, nullptr,
            have_boundary ? &in : nullptr, false, false
#ifdef PFP_RANK_METADATA_CACHE
            , rc.get()
#endif
            );
    } else {
        lvp = std::make_unique<superband::SuperbandView>(raw, cols, lo, hi, stop, nullptr,
            have_boundary ? &in : nullptr, false, true, dir, false
#ifdef PFP_RANK_METADATA_CACHE
            , rc.get()
#endif
            );
    }
    superband::SuperbandView& lv = *lvp;
#ifdef PFP_SHAPE_RADIX_DIRECTORY
    print_select_line("PFP_SUPERBAND_SELECT", lv);
#endif
#ifdef PFP_RANK_METADATA_CACHE
    print_rank_cache_line("PFP_SUPERBAND_RANK_CACHE", lv, rc.get());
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
                               finiteemit::Marks& marks, U limit, U& rows_out,
                               bool emit_sentinel, finiteemit::Span init_prev = {},
                               RowEdges* edges = nullptr) {
    using E = std::remove_reference_t<EmitT>;
    rows_out = 0;
    RowStreamSink sink(rows_out, limit, edges);
    if (emit_sentinel) sink.put_sentinel(finiteemit::row(emit.n, 0, emit.v.end_predecessor()));
    finiteemit::Span chain = init_prev;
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
    if (argc < 4) { std::fprintf(stderr, "emit-local RAW COLS KEYHI_HEX [--key-lo HEX] [--prev-state P] [--carry-in C] [--workers N] [--grant N] [--work DIR] [--dir SRDIR] [--target N] [--emit-slots N]\n"); return 2; }
    const std::string raw = argv[1], cols = argv[2];
    auto hi = superband::parse_hex(argv[3]);
    const std::vector<uint8_t> lo = superband::parse_hex(arg_ref(argc, argv, "--key-lo"));
    superband::BoundaryInput in = boundary_input_from_args(argc, argv);
    const bool have_boundary = has_arg(argc, argv, "--prev-state") || has_arg(argc, argv, "--carry-in");
    int workers = std::max(1, std::atoi(arg_after(argc, argv, "--workers", "4").c_str()));
    U grant = std::strtoull(arg_after(argc, argv, "--grant", std::to_string(U(1) << 30)).c_str(), nullptr, 10);
    const std::string work = arg_after(argc, argv, "--work", "/tmp");
    const std::string dir = arg_after(argc, argv, "--dir", "");
    const std::string target_s = arg_after(argc, argv, "--target", "");
    const std::string slots_s = arg_after(argc, argv, "--emit-slots", "");
    const double t0 = now_s();
    rawview::Stop stop{nullptr, 0};
    const bool has_selection = has_arg(argc, argv, "--selection");
#ifdef PFP_RANK_METADATA_CACHE
    std::unique_ptr<rankcache::Reader> rc;
    {
        const std::string rc_path = arg_after(argc, argv, "--rank-cache", "");
        if (!rc_path.empty())
            rc = std::make_unique<rankcache::Reader>(rc_path, rank_cache_config(argc, argv));
    }
    std::unique_ptr<rankcache::SharedStore> shared_store;
    if (has_selection && rc && rc->header().records == rc->header().m)
        shared_store = std::make_unique<rankcache::SharedStore>(*rc);
#endif
    std::unique_ptr<superband::SuperbandView> lvp;
    if (has_selection) {
#ifdef PFP_RANK_METADATA_CACHE
        if (shared_store) {
            superband::SelectionStream st(arg_ref(argc, argv, "--selection"));
            lvp = std::make_unique<superband::SuperbandView>(raw, cols, st, stop, work.c_str(),
                have_boundary ? &in : nullptr, !st.header.key_lo.empty(), true,
                shared_store.get());
        } else
#endif
        {
            const superband::SelectionInput sel = superband::load_selection_file(arg_ref(argc, argv, "--selection"));
            lvp = std::make_unique<superband::SuperbandView>(raw, cols, sel, stop, work.c_str(),
                have_boundary ? &in : nullptr, !sel.key_lo.empty(), true
#ifdef PFP_RANK_METADATA_CACHE
                , rc.get()
#endif
                );
        }
    } else {
        lvp = std::make_unique<superband::SuperbandView>(raw, cols, lo, hi, stop, work.c_str(),
            have_boundary ? &in : nullptr, !lo.empty(), true, dir, false
#ifdef PFP_RANK_METADATA_CACHE
            , rc.get()
#endif
            );
    }
    superband::SuperbandView& lv = *lvp;
#ifdef PFP_SHAPE_RADIX_DIRECTORY
    print_select_line("PFP_SUPERBAND_SELECT", lv);
#endif
#ifdef PFP_RANK_METADATA_CACHE
    print_rank_cache_line("PFP_SUPERBAND_RANK_CACHE", lv, rc.get());
#endif
#ifdef PFP_RANK_METADATA_CACHE
    if (shared_store) print_shared_store_line("PFP_SUPERBAND_SHARED_STORE", lv, *shared_store);
#endif
    const double t_view_abs = now_s();
    using LocalRoute = route64::BasicRoute<superband::SuperbandView>;
    using LocalEmit = finiteemit::EmitT<LocalRoute, superband::SuperbandView>;
    const auto& mf = lv.manifest();
    finiteemit::Span init_prev{};
    if (!lv.key_lo.empty()) {
        superband::require(in.have_prev, "emit-local middle slice needs --prev-state");
        U koff = 0, klen = 0; bool kterm = false;
        lv.descriptor_span(in.prev_last_included_type, in.prev_last_included_off, koff, klen, kterm);
        superband::require(superband::key_cmp(lv.vocab + koff, klen,
            in.prev_last_included_key.data(), U(in.prev_last_included_key.size())) == 0,
            "previous state's last included key differs from its descriptor span");
        init_prev = finiteemit::Span{koff, klen, kterm};
    }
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
    RowEdges edges;
    expand_emit_stream(emit, arena, sort_tmp, marks, ~U(0), rows, mf.row0_included, init_prev, &edges);
    const double t_end = now_s();
    if (rows != mf.rows) {
        std::fprintf(stderr, "SUPERBAND_EMIT_LOCAL_FAIL rows=%" PRIu64 " expected=%" PRIu64 "\n", rows, mf.rows);
        return 1;
    }
    superband::require(edges.have_desc_first && edges.first_desc_b == mf.first_descriptor_row_pred,
        "emitted first descriptor row predecessor disagrees with manifest edge prediction");
    superband::require(edges.have_last && edges.last_b == mf.last_row_pred,
        "emitted last row predecessor disagrees with manifest edge prediction");
    const U local_base_pages = U(lv.head_count());
    std::fprintf(stderr,
        "SUPERBAND_EMIT_LOCAL rows=%" PRIu64 " descriptors=%" PRIu64 " bands=%" PRIu64 " jobs=%zu slots=%" PRIu64
        " target=%" PRIu64 " planned=%" PRIu64 " pages=%" PRIu64 " local_base_pages=%" PRIu64
        " refine_parents=%" PRIu64 " refine_splits=%" PRIu64 " refine_unary=%" PRIu64 " refine_keep=%" PRIu64
        " row_base=%" PRIu64 " row_end=%" PRIu64 " run_base=%" PRIu64 " row0_included=%d"
        " view_s=%.6f route_s=%.6f prepare_s=%.6f expand_s=%.6f total_s=%.6f"
        " local_metadata_bytes=%" PRIu64 " local_scratch_bytes=%" PRIu64
        " pages_bytes=%" PRIu64 " posting_extent=%" PRIu64 " posting_peak=%" PRIu64 " posting_wire=%" PRIu64
        " arena_bytes=%" PRIu64 " marks_bytes=%" PRIu64 " raw_lce_calls=%" PRIu64 " raw_lce_bytes=%" PRIu64
        " local_lce_calls=%" PRIu64 " outside_position_reads=%" PRIu64 " outside_prev_lcp_calls=%" PRIu64
        " sort_pairs=%" PRIu64 " sort_textcmp=%" PRIu64
        " first_desc_p=%" PRIu64 " first_desc_pred=%" PRIu64 " last_p=%" PRIu64 " last_pred=%" PRIu64
        " scan_s=%.6f rank_map_s=%.6f edge_s=%.6f open_s=%.6f"
        " paged_gate=%d parallel_gate=%d lookahead_env=%d\n",
        rows, mf.descriptor_count, ix.band_count(), emit.plan.jobs.size(), emit.slots,
        target, emit.plan.jobs.size(), ix.pages.count, local_base_pages,
        ix.refine_parents, ix.refine_splits, ix.refine_unary, ix.refine_keep,
        mf.row_base, mf.row_end, mf.run_base, int(mf.row0_included),
        t_view_abs - t0, t_route_abs - t_view_abs, t_prepare_abs - t_route_abs, t_end - t_prepare_abs, t_end - t0,
        lv.metadata_bytes(), lv.scratch_bytes(),
        U(ix.pages.flags_mem.size + ix.pages.dir_mem.size), ix.posting_extent, ix.posting_peak, ix.wire,
        U(2 * sizeof(finiteemit::Slot) * emit.slots), U(finiteemit::Marks::bytes(lv.m)),
        lv.raw_lce_calls, lv.raw_lce_bytes, lv.local_lce_calls, lv.outside_position_reads,
        lv.outside_prev_lcp_calls, emit.totals.keycmp, emit.totals.textcmp,
        edges.first_desc_p, edges.first_desc_b, edges.last_p, edges.last_b,
        lv.scan_s, lv.rank_s, lv.edge_s, lv.open_s,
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
    expand_emit_stream(*gb.emit, gb.arena, gb.sort_tmp, gb.marks[0], limit, rows, true);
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

#ifdef PFP_RANK_METADATA_CACHE
static int cmd_build_rank_cache(int argc, char** argv) {
    std::vector<std::string> pos;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--verify-cache") continue;
        if (a == "--cache-pages" || a == "--credit" || a == "--max-cache-bytes") { ++i; continue; }
        if (a.rfind("--", 0) == 0) {
            std::fprintf(stderr, "build-rank-cache unknown flag %s\n", a.c_str());
            return 2;
        }
        pos.push_back(a);
    }
    if (pos.size() < 6 || ((pos.size() - 4) % 2)) {
        std::fprintf(stderr, "build-rank-cache RAW COLS DIR OUT LO1 HI1 [LO2 HI2 ...]\n");
        return 2;
    }
    const std::string raw = pos[0], cols = pos[1], dir_hex = pos[2], out_path = pos[3];
    const std::string dir = dir_hex == "-" ? std::string() : dir_hex;
    rankcache::Config cfg = rank_cache_config(argc, argv);
    rawview::Stop stop{nullptr, 0};
    const double t0 = now_s();
    std::vector<superband::TypeSel> union_types;
    std::unique_ptr<superband::SuperbandView> base;
    int intervals = 0;
    for (size_t pi = 4; pi + 1 < pos.size(); pi += 2) {
        ++intervals;
        const std::string lo_s = pos[pi] == std::string("-") ? "" : pos[pi];
        const std::string hi_s = pos[pi + 1] == std::string("-") ? "" : pos[pi + 1];
        const auto lo = superband::parse_hex(lo_s);
        const auto hi = superband::parse_hex(hi_s);
        if (!base) {
            base = std::make_unique<superband::SuperbandView>(raw, cols, lo, hi, stop, nullptr,
                                                              nullptr, false, false, dir, false);
            for (const auto& t : base->types) union_types.push_back(t);
        } else {
            superband::SuperbandView tmp(raw, cols, lo, hi, stop, nullptr,
                                         nullptr, false, false, dir, false);
            for (const auto& t : tmp.types) union_types.push_back(t);
        }
    }
    std::sort(union_types.begin(), union_types.end(),
              [](const superband::TypeSel& a, const superband::TypeSel& b) { return a.id < b.id; });
    std::vector<superband::TypeSel> merged;
    for (const auto& t : union_types) {
        if (!merged.empty() && merged.back().id == t.id) {
            superband::require(merged.back().head == t.head && merged.back().freq == t.freq,
                "rank cache build inconsistent type head/freq across intervals");
            merged.back().selected_offsets |= t.selected_offsets;
        } else {
            if (!merged.empty())
                superband::require(merged.back().head < t.head,
                    "rank cache build type/head order");
            merged.push_back(t);
        }
    }
    std::vector<rankcache::Record> recs;
    std::vector<rankcache::Group> groups;
    U lce_calls = 0, lce_bytes = 0;
    base->compute_rank_closure(merged, recs, groups, lce_calls, lce_bytes);
    const double t_closure = now_s();
    const rankcache::BuildStats bs = rankcache::build(out_path, base->n, base->m, base->k,
                                                      base->terminal_type, recs, groups, cfg);
    const double t_end = now_s();
    std::fprintf(stderr,
        "SUPERBAND_RANK_CACHE_BUILD records=%" PRIu64 " groups=%" PRIu64
        " rmq_values=%" PRIu64 " file_bytes=%" PRIu64 " record_pages=%" PRIu64
        " group_pages=%" PRIu64 " group_payload_bytes=%" PRIu64 " field_bytes=%" PRIu64
        " digest=%" PRIu64 " n=%" PRIu64 " m=%" PRIu64 " k=%" PRIu64
        " terminal_type=%" PRIu64 " intervals=%d union_types=%zu raw_lce_calls=%" PRIu64
        " raw_lce_bytes=%" PRIu64 " closure_s=%.6f write_s=%.6f total_s=%.6f\n",
        bs.records, bs.groups, bs.rmq_values, bs.file_bytes, bs.record_pages, bs.group_pages,
        bs.group_payload_bytes, bs.field_bytes, bs.digest, bs.n, bs.m, bs.k, bs.terminal_type,
        intervals, merged.size(), lce_calls, lce_bytes, t_closure - t0, t_end - t_closure,
        t_end - t0);
    if (cfg.verify_digest) {
        rankcache::Config vcfg = cfg;
        vcfg.verify_digest = false;
        rankcache::Reader vr(out_path, vcfg);
        vr.verify_all();
        const auto& h = vr.header();
        std::fprintf(stderr,
            "SUPERBAND_RANK_CACHE_VERIFY_PASS records=%" PRIu64 " groups=%" PRIu64
            " file_bytes=%" PRIu64 " field_bytes=%" PRIu64 " record_pages=%" PRIu64
            " group_pages=%" PRIu64 " page_loads=%" PRIu64 " page_bytes=%" PRIu64
            " digest=%" PRIu64 "\n",
            h.records, h.groups, vr.file_bytes(), h.field_bytes, h.record_pages,
            h.group_pages, vr.page_loads(), vr.page_bytes_read(), h.digest);
    }
    return 0;
}

static int cmd_verify_rank_cache(int argc, char** argv) {
    if (argc < 2) { std::fprintf(stderr, "verify-rank-cache PATH [--cache-pages N] [--credit N]\n"); return 2; }
    rankcache::Config cfg = rank_cache_config(argc, argv);
    cfg.verify_digest = false;
    rankcache::Reader r(argv[1], cfg);
    r.verify_all();
    const auto& h = r.header();
    std::fprintf(stderr,
        "SUPERBAND_RANK_CACHE_VERIFY_PASS records=%" PRIu64 " groups=%" PRIu64
        " file_bytes=%" PRIu64 " field_bytes=%" PRIu64 " record_pages=%" PRIu64
        " group_pages=%" PRIu64 " page_loads=%" PRIu64 " page_bytes=%" PRIu64
        " digest=%" PRIu64 "\n",
        h.records, h.groups, r.file_bytes(), h.field_bytes, h.record_pages,
        h.group_pages, r.page_loads(), r.page_bytes_read(), h.digest);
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
#ifdef PFP_RANK_METADATA_CACHE
    {
        const char* rg = std::getenv("PFP_RANK_METADATA_CACHE");
        if (!rg || std::strcmp(rg, "1") != 0) {
            std::fprintf(stderr, "lexical_superband_lab refused: runtime gate PFP_RANK_METADATA_CACHE=1 required\n");
            return 75;
        }
    }
#endif
    if (argc < 2) { std::fprintf(stderr, "usage: lexical_superband_lab manifest|view-oracle|emit-local|emit-global|select|build-rank-cache|verify-rank-cache ...\n"); return 2; }
    const std::string cmd = argv[1];
    try {
        if (cmd == "manifest") return cmd_manifest(argc - 1, argv + 1);
        if (cmd == "check-manifest") return cmd_check_manifest(argc - 1, argv + 1);
        if (cmd == "carry-check") return cmd_carry_check(argc - 1, argv + 1);
        if (cmd == "view-oracle") return cmd_view_oracle(argc - 1, argv + 1);
        if (cmd == "emit-local") return cmd_emit_local(argc - 1, argv + 1);
        if (cmd == "emit-global") return cmd_emit_global(argc - 1, argv + 1);
#ifdef PFP_SHAPE_RADIX_DIRECTORY
        if (cmd == "select") return cmd_select(argc - 1, argv + 1);
        if (cmd == "multi-select") return cmd_multi_select(argc - 1, argv + 1);
#endif
#ifdef PFP_RANK_METADATA_CACHE
        if (cmd == "build-rank-cache") return cmd_build_rank_cache(argc - 1, argv + 1);
        if (cmd == "verify-rank-cache") return cmd_verify_rank_cache(argc - 1, argv + 1);
#endif
        std::fprintf(stderr, "unknown command %s\n", cmd.c_str());
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "SUPERBAND_LAB_ERROR %s\n", e.what());
        return 1;
    }
}
