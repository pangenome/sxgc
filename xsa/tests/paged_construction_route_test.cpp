// Private W24 construction-time paged Route metadata unit tests.
// Compile with -DPFP_PAGED_ROUTE_DIRECTORY -fopenmp and the worktree runtime.
#include "rolling/finite_route64.hpp"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <string>
#include <sys/wait.h>
#include <unistd.h>
using namespace route64;
using namespace route64::paged;

static int failures = 0;
static void check(bool ok, const char* what) {
 if (!ok) { std::fprintf(stderr, "PAGED_CONSTRUCTION_TEST_FAIL %s\n", what); ++failures; }
}

static void fill_data(U bands, U team, std::vector<Band>& bs, std::vector<Layout>& ls) {
 bs.resize(size_t(bands)); ls.resize(size_t(bands * team));
 for (U b = 0; b < bands; ++b) {
  Band x; x.lo = b * 4096 + 7; x.hi = x.lo + 2048; x.load.d = 1000 + b * 3;
  x.load.rows = 5000 + b * 7; x.depth = unsigned(1 + (b % 17)); x.width = unsigned(2 + (b % 19));
  x.prefix_at = 900000 + b; bs[size_t(b)] = x;
  for (U lane = 0; lane < team; ++lane) {
   Layout s; U k = b * team + lane;
   s.count = 10 + k; s.rows = 20 + k * 2; s.low_at = 4096 + k * 13; s.high_at = 8192 + k * 17;
   s.used_high = 3 + (k % 5); s.fmt.l = unsigned(k % 40); s.fmt.low = 100 + k;
   s.fmt.high = 200 + k; s.low_tail = k % 3 == 0 ? UINT64_MAX : 700000 + k;
   s.high_tail = k % 5 == 0 ? UINT64_MAX : 800000 + k; ls[size_t(k)] = s;
  }
 }
}

static bool same_band(const Band& a, const Band& b) {
 return a.lo == b.lo && a.hi == b.hi && a.load.d == b.load.d && a.load.rows == b.load.rows &&
        a.depth == b.depth && a.width == b.width && a.prefix_at == b.prefix_at;
}
static bool same_layout(const Layout& a, const Layout& b) {
 return a.count == b.count && a.rows == b.rows && a.low_at == b.low_at && a.high_at == b.high_at &&
        a.used_high == b.used_high && a.fmt.l == b.fmt.l && a.fmt.low == b.fmt.low &&
        a.fmt.high == b.fmt.high && a.low_tail == b.low_tail && a.high_tail == b.high_tail;
}

static std::string read_file(const std::string& p) {
 std::ifstream f(p, std::ios::binary); return std::string((std::istreambuf_iterator<char>(f)), {});
}
static void write_file(const std::string& p, const std::string& d) {
 std::ofstream f(p, std::ios::binary | std::ios::trunc); f.write(d.data(), std::streamsize(d.size()));
}

static void expect_refusal(const char* label, const std::string& token, void (*fn)(const std::string&),
                           const std::string& path) {
 std::string log = path + ".stderr." + label;
 pid_t pid = ::fork();
 if (pid == 0) {
  int fd = ::open(log.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
  if (fd >= 0) { ::dup2(fd, STDERR_FILENO); ::close(fd); }
  fn(path);
  std::_Exit(0);
 }
 int status = 0; ::waitpid(pid, &status, 0);
 const bool exited75 = WIFEXITED(status) && WEXITSTATUS(status) == 75;
 const std::string err = read_file(log);
 if (!exited75 || err.find(token) == std::string::npos) {
  std::fprintf(stderr, "PAGED_CONSTRUCTION_TEST_FAIL refusal %s rc=%d token=%s stderr=%s\n",
               label, WIFEXITED(status) ? WEXITSTATUS(status) : -1, token.c_str(), err.c_str());
  ++failures;
 }
 ::unlink(log.c_str());
}

static void refuse_open_magic(const std::string& p) { (void)PagedConstructionRoute::open_existing(p.c_str(), 2, 0, 0); }
static void refuse_open_version(const std::string& p) { (void)PagedConstructionRoute::open_existing(p.c_str(), 2, 0, 0); }
static void refuse_open_corrupt(const std::string& p) { (void)PagedConstructionRoute::open_existing(p.c_str(), 2, 0, 0); }
static void refuse_open_truncated(const std::string& p) { (void)PagedConstructionRoute::open_existing(p.c_str(), 2, 0, 0); }
static void refuse_page_corrupt(const std::string& p) {
 auto d = PagedConstructionRoute::open_existing(p.c_str(), 2, 0, 0);
 Band b; std::vector<Layout> l(8); d->input_group(0, b, l.data());
}
static void refuse_verify_corrupt(const std::string& p) {
 auto d = PagedConstructionRoute::open_existing(p.c_str(), 2, 0, 0);
 (void)d->verify_all();
}
static void refuse_band_range(const std::string& p) {
 auto d = PagedConstructionRoute::open_existing(p.c_str(), 2, 0, 0);
 Band b; std::vector<Layout> l(8); d->input_group(d->input_bands() + 1, b, l.data());
}
static void refuse_credit_env(const std::string& p) {
 auto d = PagedConstructionRoute::open_existing(p.c_str(), 8, 4096, 0);
 (void)d;
}
static void refuse_work_credit(const std::string& p) {
 auto d = PagedConstructionRoute::open_existing(p.c_str(), 8, 0, 1);
 (void)d;
}
static void refuse_work_over(const std::string& p) {
 auto clean = PagedConstructionRoute::open_existing(p.c_str(), 8, 0, 0);
 const U req = clean->work_required_bytes();
 auto d = PagedConstructionRoute::open_existing(p.c_str(), 8, 0, req + 1);
 (void)d;
}
static void refuse_overflow_direct(const std::string&) {
 (void)cons_mul(UINT64_MAX, UINT64_MAX, "overflow_test");
}
static void refuse_page_credit_pinned(const std::string& p) {
 std::vector<Band> bs; std::vector<Layout> ls; fill_data(130, 4, bs, ls);
 ConstructionConfig cfg; cfg.cache_pages = 1; cfg.frontier_frames = 64;
 auto d = PagedConstructionRoute::create_named(p.c_str(), bs, ls, 4, cfg);
 auto p0 = d->pin(CONS_REGION_INPUT, 0);
 auto p1 = d->pin(CONS_REGION_INPUT, 1);
 (void)p0; (void)p1;
}
static void refuse_frontier_credit(const std::string& p) {
 std::vector<Band> bs; std::vector<Layout> ls; fill_data(8, 4, bs, ls);
 ConstructionConfig cfg; cfg.cache_pages = 2; cfg.frontier_frames = 1;
 auto d = PagedConstructionRoute::create_named(p.c_str(), bs, ls, 4, cfg);
 d->frontier_push_group(bs[0], ls.data());
 d->frontier_push_group(bs[1], ls.data() + 4);
}
static void refuse_env_pages(const std::string&) { (void)construction_config(); }
static void refuse_env_credit(const std::string&) { (void)construction_config(); }
static void refuse_env_work(const std::string&) { (void)construction_config(); }
static void refuse_env_frontier(const std::string&) { (void)construction_config(); }

static void sizing(U bands, U team) {
 std::vector<Band> empty; std::vector<Layout> empty_l;
 ConstructionConfig cfg; cfg.cache_pages = CONS_DEFAULT_CACHE_PAGES; cfg.frontier_frames = CONS_DEFAULT_FRONTIER_FRAMES;
 std::string tmpl = "/tmp/xsa-cons-sizing-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 auto d = PagedConstructionRoute::create_named(tmpl.c_str(), empty, empty_l, team, cfg);
 std::vector<Layout> ls;ls.resize(size_t(team));
 for (U lane = 0; lane < team; ++lane) { ls[size_t(lane)].count = 1; ls[size_t(lane)].fmt.l = 1; }
 for (U b = 0; b < bands; ++b) {
  Band x; x.lo = b * 4096 + 7; x.hi = x.lo + 2048; x.load.d = 1000 + b * 3;
  x.load.rows = 5000 + b * 7; x.depth = unsigned(1 + (b % 17)); x.width = unsigned(2 + (b % 19));
  x.prefix_at = 900000 + b;
  d->append_output_group(x, ls.data());
 }
 d->finalize_output();
 const auto st = d->stats();
 const U flat = narrow(Big(bands) * Big(sizeof(Band) + Big(team) * sizeof(Layout)));
 std::printf("CONS_SIZING bands=%" PRIu64 " team=%" PRIu64 " pages_out=%" PRIu64 " page_bytes=%" PRIu64
             " file_extent_bytes=%" PRIu64 " touched_bytes=%" PRIu64 " flat_metadata_bytes=%" PRIu64
             " cache_pages=%" PRIu64 " window_credit_bytes=%" PRIu64 " work_credit_bytes=%" PRIu64
             " bounded_floor_bytes=%" PRIu64 " saved_vs_flat=%" PRIu64 " window_ratio=%.4f\n",
             bands, team, d->output_pages(), d->page_bytes(), d->file_extent_bytes(), d->touched_bytes(),
             flat, d->cache_pages(), d->window_credit_bytes(), d->work_credit_bytes(),
             narrow(Big(d->window_credit_bytes()) + d->work_credit_bytes()),
             flat > d->window_credit_bytes() ? flat - d->window_credit_bytes() : 0,
             double(d->window_credit_bytes()) / double(flat));
 ::unlink(tmpl.c_str());
}

int main(int argc, char** argv) {
 const U team = 16, bands = 347; // 6 lexical pages
 if (argc > 1 && std::strcmp(argv[1], "--sizing") == 0) {
  sizing(1247, 64); sizing(6210, 64); sizing(12420, 64); sizing(162696, 64);
  return failures ? 1 : 0;
 }
 std::vector<Band> bs, out_bs; std::vector<Layout> ls, out_ls;
 fill_data(bands, team, bs, ls);
 std::string tmpl = "/tmp/xsa-cons-test-XXXXXX";
 int tfd = ::mkstemp(tmpl.data()); ::close(tfd);
 const std::string path = tmpl;
 std::string first;
 for (U cap : {U(1), U(2), U(8), U(16)}) {
  ConstructionConfig cfg; cfg.cache_pages = cap; cfg.frontier_frames = 512;
  if (cap == 1) cfg.credit_bytes = 0;
  auto d = PagedConstructionRoute::create_named(path.c_str(), bs, ls, team, cfg);
  check(d->version() == CONS_VERSION && d->team() == team && d->page_bands() == CONS_PAGE_BANDS, "geometry");
  check(d->input_bands() == bands && d->input_pages() == (bands + CONS_PAGE_BANDS - 1) / CONS_PAGE_BANDS, "input pages");
  check(d->window_credit_bytes() == narrow(Big(d->page_bytes()) * cap), "window credit");
  check(d->work_credit_bytes() == d->work_required_bytes(), "default work credit");
  check(d->page_bytes() == page_stride(CONS_PAGE_BANDS, team), "construction page stride matches directory stride");
  std::vector<Band> ib(bands); std::vector<Layout> il(size_t(bands * team));
  for (U b = 0; b < bands; ++b) d->input_group(b, ib[size_t(b)], il.data() + size_t(b * team));
  for (U b = 0; b < bands; ++b) {
   check(same_band(ib[size_t(b)], bs[size_t(b)]), "input band round trip");
   for (U lane = 0; lane < team; ++lane)
    check(same_layout(il[size_t(b * team + lane)], ls[size_t(b * team + lane)]), "input layout round trip");
  }
  // Paged DFS frontier: push all frames in lexical order, pop in reverse.
  for (U b = 0; b < bands; ++b) d->frontier_push_group(bs[size_t(b)], ls.data() + size_t(b * team));
  check(d->frontier_size() == bands, "frontier size after push");
  for (U k = bands; k-- > 0;) {
   Band fb; std::vector<Layout> fl(team); d->frontier_pop_group(fb, fl.data());
   check(same_band(fb, bs[size_t(k)]), "frontier band LIFO");
   for (U lane = 0; lane < team; ++lane)
    check(same_layout(fl[size_t(lane)], ls[size_t(k * team + lane)]), "frontier layout LIFO");
  }
  check(d->frontier_size() == 0, "frontier empty after pop");
  // Append the same bands/layouts to output in lexical order.
  for (U b = 0; b < bands; ++b) d->append_output_group(bs[size_t(b)], ls.data() + size_t(b * team));
  d->finalize_output();
  check(d->output_bands() == bands, "output bands");
  check(d->output_pages() == (bands + CONS_PAGE_BANDS - 1) / CONS_PAGE_BANDS, "output pages");
  auto st = d->stats();
  check(st.max_cached_pages <= cap, "cached pages bounded by window");
  check(st.cached_peak_bytes <= d->credit_bytes(), "cached bytes bounded by credit");
  check(st.frontier_peak_frames == bands, "frontier peak");
  check(st.page_hits > 0 && st.page_loads > 0, "page accounting");
  check(d->verify_all() == d->input_pages() + d->output_pages(), "verify_all pages");
  std::vector<Layout> ol(team);
  for (U b = 0; b < bands; ++b) {
   const Band got = d->output_band(b);
   d->copy_output_layouts(b, ol.data());
   check(same_band(got, bs[size_t(b)]), "output band round trip");
   for (U lane = 0; lane < team; ++lane)
    check(same_layout(ol[size_t(lane)], ls[size_t(b * team + lane)]), "output layout round trip");
  }
  const std::string bytes = read_file(path);
  if (cap == 1) first = bytes; else check(bytes == first, "construction file bytes deterministic across cache sizes");
  const U out_digest = d->output_digest();
  const U in_digest = d->input_digest();
  // W21 directory built from the same flat data and from the construction
  // output pages must be byte-identical.
  const std::string d1 = path + ".dir-flat";
  auto dir_flat = PagedRouteDirectory::create_named(d1.c_str(), bs, ls, team, 8, 0, 16);
  auto clean = PagedConstructionRoute::open_existing(path.c_str(), 8, 0, 0);
  check(clean->input_digest() == in_digest && clean->output_digest() == out_digest, "reopen digest");
  const std::string tmpl2 = path + ".dir-stream-XXXXXX";
  auto dir_stream = PagedRouteDirectory::create_scratch_stream(tmpl2.c_str(), bands, team, 8, 0, 16,
   [&](U pi, char* payloadp, U count) { (void)count; clean->copy_output_page_payload(pi, payloadp); });
  check(dir_flat->digest() == dir_stream->digest(), "directory digest parity flat vs construction stream");
  ::unlink(d1.c_str());
 }
 // Explicit refusals: invalid controls, credits, corruption, geometry/range.
 const std::string valid = read_file(path);
 setenv("PFP_ROUTE_CONSTRUCTION_PAGES", "0", 1);
 expect_refusal("pages0", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=invalid_control", refuse_env_pages, path);
 setenv("PFP_ROUTE_CONSTRUCTION_PAGES", "65", 1);
 expect_refusal("pages65", "kind=invalid_control", refuse_env_pages, path);
 setenv("PFP_ROUTE_CONSTRUCTION_PAGES", "abc", 1);
 expect_refusal("pagesabc", "kind=invalid_control", refuse_env_pages, path);
 unsetenv("PFP_ROUTE_CONSTRUCTION_PAGES");
 setenv("PFP_ROUTE_CONSTRUCTION_CREDIT", "0", 1);
 expect_refusal("credit0", "kind=invalid_control", refuse_env_credit, path);
 unsetenv("PFP_ROUTE_CONSTRUCTION_CREDIT");
 setenv("PFP_ROUTE_CONSTRUCTION_WORK_CREDIT", "0", 1);
 expect_refusal("work0", "kind=invalid_control", refuse_env_work, path);
 unsetenv("PFP_ROUTE_CONSTRUCTION_WORK_CREDIT");
 setenv("PFP_ROUTE_CONSTRUCTION_FRONTIER", "0", 1);
 expect_refusal("frontier0", "kind=invalid_control", refuse_env_frontier, path);
 setenv("PFP_ROUTE_CONSTRUCTION_FRONTIER", "65537", 1);
 expect_refusal("frontierover", "kind=invalid_control", refuse_env_frontier, path);
 unsetenv("PFP_ROUTE_CONSTRUCTION_FRONTIER");
 expect_refusal("credit-under", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=construction_credit", refuse_credit_env, path);
 expect_refusal("work-under", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=working_credit", refuse_work_credit, path);
 expect_refusal("work-over", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=working_over_credit", refuse_work_over, path);
 expect_refusal("overflow", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=overflow", refuse_overflow_direct, path);
 expect_refusal("band-range", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=band_range", refuse_band_range, path);
 expect_refusal("page-credit-pinned", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=page_credit", refuse_page_credit_pinned, path);
 expect_refusal("frontier-credit", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit", refuse_frontier_credit, path);

 // Header/page corruption.
 { std::string d = valid; d[0] = 'Z'; write_file(path, d); }
 expect_refusal("magic", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=magic", refuse_open_magic, path);
 { std::string d = valid; d[8] = char(2); write_file(path, d); }
 expect_refusal("version", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=version", refuse_open_version, path);
 { std::string d = valid; d[48] ^= char(0x5a); write_file(path, d); }
 expect_refusal("header-corrupt", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=corrupt", refuse_open_corrupt, path);
 { write_file(path, valid.substr(0, valid.size() - 4096)); }
 expect_refusal("truncated", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=truncated", refuse_open_truncated, path);
 {
  write_file(path, valid);
  U pb = 0;
  { auto clean = PagedConstructionRoute::open_existing(path.c_str(), 2, 0, 0); pb = clean->page_bytes(); }
  std::string d = valid;
  d[size_t(4096 + sizeof(ConsPageHeader) + 13)] ^= char(0x33);
  write_file(path, d);
  (void)pb;
 }
 expect_refusal("page-corrupt", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=corrupt", refuse_page_corrupt, path);
 expect_refusal("verify-corrupt", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=corrupt", refuse_verify_corrupt, path);
 { std::string d = valid; d[4096] = 'Z'; write_file(path, d); }
 expect_refusal("page-magic", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=corrupt", refuse_page_corrupt, path);

 write_file(path, valid);
 ::unlink(path.c_str());
 std::printf("PAGED_CONSTRUCTION_TEST_%s bands=%" PRIu64 " pages=%" PRIu64 " checks=ok failures=%d\n",
             failures ? "FAIL" : "PASS", bands, (bands + CONS_PAGE_BANDS - 1) / CONS_PAGE_BANDS, failures);
 return failures ? 1 : 0;
}
