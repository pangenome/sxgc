// Private W21 paged Route directory unit tests.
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
 if (!ok) { std::fprintf(stderr, "PAGED_ROUTE_DIRECTORY_TEST_FAIL %s\n", what); ++failures; }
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

static std::string read_file(const std::string& p) {
 std::ifstream f(p, std::ios::binary); return std::string((std::istreambuf_iterator<char>(f)), {});
}
static void write_file(const std::string& p, const std::string& d) {
 std::ofstream f(p, std::ios::binary | std::ios::trunc); f.write(d.data(), std::streamsize(d.size()));
}

// Expect a named refusal in a forked child: refusal exits 75 and must write the token.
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
  std::fprintf(stderr, "PAGED_ROUTE_DIRECTORY_TEST_FAIL refusal %s rc=%d token=%s stderr=%s\n",
               label, WIFEXITED(status) ? WEXITSTATUS(status) : -1, token.c_str(), err.c_str());
  ++failures;
 }
 ::unlink(log.c_str());
}

static void refuse_open_magic(const std::string& p) { (void)PagedRouteDirectory::open_existing(p.c_str(), 2, 0, 16); }
static void refuse_open_version(const std::string& p) { (void)PagedRouteDirectory::open_existing(p.c_str(), 2, 0, 16); }
static void refuse_open_corrupt(const std::string& p) { (void)PagedRouteDirectory::open_existing(p.c_str(), 2, 0, 16); }
static void refuse_open_truncated(const std::string& p) { (void)PagedRouteDirectory::open_existing(p.c_str(), 2, 0, 16); }
static void refuse_page_corrupt(const std::string& p) {
 auto d = PagedRouteDirectory::open_existing(p.c_str(), 2, 0, 16);
 (void)d->band(PAGE_BANDS); // page 1
}
static void refuse_verify_corrupt(const std::string& p) {
 auto d = PagedRouteDirectory::open_existing(p.c_str(), 2, 0, 16);
 (void)d->verify_all();
}
static void refuse_credit(const std::string& p) {
 auto d = PagedRouteDirectory::open_existing(p.c_str(), 8, 4096, 16);
 (void)d;
}
static void refuse_page_credit_pinned(const std::string& p) {
 auto d = PagedRouteDirectory::open_existing(p.c_str(), 1, 0, 16);
 auto p0 = d->pin(0); auto p1 = d->pin(PAGE_BANDS);
 (void)p0; (void)p1;
}
static void refuse_env_gate(const std::string&) { (void)paged_route_directory_enabled(); }
static void refuse_env_pages(const std::string&) { (void)directory_config(); }
static void refuse_env_credit(const std::string&) { (void)directory_config(); }
static void refuse_env_plan_cache(const std::string&) { (void)directory_config(); }
static void refuse_credit_over(const std::string& p) {
 auto clean = PagedRouteDirectory::open_existing(p.c_str(), 8, 0, 16);
 const U required = narrow(Big(clean->page_bytes()) * 8);
 auto d = PagedRouteDirectory::open_existing(p.c_str(), 8, required + 1, 16);
 (void)bounded_capacity_credits(*d, 96, 96);
}
static void refuse_credit_overflow(const std::string& p) {
 auto d = PagedRouteDirectory::open_existing(p.c_str(), 8, 0, 16);
 (void)bounded_capacity_credits(*d, UINT64_MAX, 96);
}
static void refuse_credit_zero_record(const std::string& p) {
 auto d = PagedRouteDirectory::open_existing(p.c_str(), 8, 0, 16);
 (void)bounded_capacity_credits(*d, 0, 96);
}

static void sizing(U bands, U team) {
 std::vector<Band> bs; std::vector<Layout> ls; fill_data(bands, team, bs, ls);
 std::string tmpl = "/tmp/xsa-paged-sizing-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 auto d = PagedRouteDirectory::create_named(tmpl.c_str(), bs, ls, team, DEFAULT_CACHE_PAGES, 0,
                                            DEFAULT_PLAN_CACHE_JOBS);
 for (U b = 0; b < bands; ++b) { (void)d->band(b); for (U lane = 0; lane < team; ++lane) (void)d->layout(b, int(lane)); }
 const auto st = d->stats();
 const U flat = narrow(Big(bands) * Big(sizeof(Band) + Big(team) * sizeof(Layout)));
 std::printf("SIZING bands=%" PRIu64 " team=%" PRIu64 " pages=%" PRIu64 " page_bytes=%" PRIu64
             " file_bytes=%" PRIu64 " flat_metadata_bytes=%" PRIu64 " cache_pages=%" PRIu64
             " credit_bytes=%" PRIu64 " pinned_peak_bytes=%" PRIu64 " page_loads=%" PRIu64
             " page_read_bytes=%" PRIu64 " lookups=%" PRIu64 " page_hits=%" PRIu64 " evictions=%" PRIu64
             " saved_vs_flat=%" PRIu64 " window_ratio=%.4f\n",
             bands, team, d->page_count(), d->page_bytes(), d->file_bytes(), flat,
             d->cache_pages(), d->credit_bytes(), st.pinned_peak_bytes, st.page_loads,
             st.page_read_bytes, st.lookups, st.page_hits, st.evictions,
             flat > d->credit_bytes() ? flat - d->credit_bytes() : 0,
             double(d->credit_bytes()) / double(flat));
 ::unlink(tmpl.c_str());
}

int main(int argc, char** argv) {
 const U team = 12, bands = 1247; // 20 lexical pages
 if (argc > 1 && std::strcmp(argv[1], "--sizing") == 0) {
  sizing(1247, 64); sizing(6210, 64); sizing(12420, 64); sizing(162696, 64);
  return failures ? 1 : 0;
 }
 std::vector<Band> bs; std::vector<Layout> ls; fill_data(bands, team, bs, ls);
 std::string tmpl = "/tmp/xsa-paged-test-XXXXXX";
 int tfd = ::mkstemp(tmpl.data()); ::close(tfd);
 const std::string path = tmpl;

 // Round trip, deterministic publication, cache-window bounds across cache sizes.
 std::string first;
 for (U cap : {U(1), U(2), U(8), U(16)}) {
  auto d = PagedRouteDirectory::create_named(path.c_str(), bs, ls, team, cap, 0, 16);
  const std::string bytes = read_file(path);
  if (cap == 1) first = bytes; else check(bytes == first, "directory bytes deterministic");
  check(d->version() == DIR_VERSION, "version");
  check(d->bands() == bands && d->team() == team && d->page_bands() == PAGE_BANDS, "geometry");
  check(d->page_count() == (bands + PAGE_BANDS - 1) / PAGE_BANDS, "page count");
  for (U b = 0; b < bands; ++b) {
   const Band got = d->band(b);
   check(got.lo == bs[size_t(b)].lo && got.hi == bs[size_t(b)].hi && got.load.d == bs[size_t(b)].load.d &&
         got.load.rows == bs[size_t(b)].load.rows && got.depth == bs[size_t(b)].depth &&
         got.width == bs[size_t(b)].width && got.prefix_at == bs[size_t(b)].prefix_at, "band round trip");
   for (U lane = 0; lane < team; ++lane) {
    const Layout g = d->layout(b, int(lane)); const Layout& w = ls[size_t(b * team + lane)];
    check(g.count == w.count && g.rows == w.rows && g.low_at == w.low_at && g.high_at == w.high_at &&
          g.used_high == w.used_high && g.fmt.l == w.fmt.l && g.fmt.low == w.fmt.low &&
          g.fmt.high == w.fmt.high && g.low_tail == w.low_tail && g.high_tail == w.high_tail,
          "layout round trip");
   }
  }
  const auto st = d->stats();
  check(st.max_cached_pages <= cap, "cached pages bounded by configured window");
  check(st.pinned_peak_bytes <= d->credit_bytes(), "pinned bytes bounded by credit");
  check(st.page_loads <= d->page_count() || cap < d->page_count(), "page loads bounded");
  check(st.lookups > 0 && st.page_hits > 0, "lookup accounting");
  check(st.page_read_bytes == st.page_loads * d->page_bytes(), "page read bytes");
  // Random order with a tiny window must still be exact and bounded.
  if (cap == 2) {
   for (U k = 0; k < 4 * bands; ++k) {
    const U b = (k * 37 + 11) % bands;
    check(d->band(b).prefix_at == bs[size_t(b)].prefix_at, "random page-window band");
   }
   const auto st2 = d->stats();
   check(st2.max_cached_pages <= 2 && st2.evictions > 0, "random access bounded/evicting");
   check(st2.pinned_peak_bytes <= d->credit_bytes(), "random pinned bounded");
  }
  if (cap == 8) {
   check(d->verify_all() == d->page_count(), "verify_all page count");
  }
 }

 // Explicit refusals: invalid controls, credit, corrupt/version/magic/truncated pages.
 const std::string valid = read_file(path);
 setenv("PFP_PAGED_ROUTE_DIRECTORY", "maybe", 1);
 expect_refusal("gate", "PFP_ROUTE_DIRECTORY_REFUSED kind=invalid_control", refuse_env_gate, path);
 setenv("PFP_PAGED_ROUTE_DIRECTORY", "1", 1);
 setenv("PFP_ROUTE_DIRECTORY_PAGES", "0", 1);
 expect_refusal("pages0", "kind=invalid_control", refuse_env_pages, path);
 setenv("PFP_ROUTE_DIRECTORY_PAGES", "65", 1);
 expect_refusal("pages65", "kind=invalid_control", refuse_env_pages, path);
 setenv("PFP_ROUTE_DIRECTORY_PAGES", "abc", 1);
 expect_refusal("pagesabc", "kind=invalid_control", refuse_env_pages, path);
 unsetenv("PFP_ROUTE_DIRECTORY_PAGES");
 setenv("PFP_ROUTE_DIRECTORY_CREDIT", "0", 1);
 expect_refusal("credit0", "kind=invalid_control", refuse_env_credit, path);
 unsetenv("PFP_ROUTE_DIRECTORY_CREDIT");
 setenv("PFP_ROUTE_DIRECTORY_PLAN_CACHE", "0", 1);
 expect_refusal("plan0", "kind=invalid_control", refuse_env_plan_cache, path);
 setenv("PFP_ROUTE_DIRECTORY_PLAN_CACHE", "16385", 1);
 expect_refusal("plan16385", "kind=invalid_control", refuse_env_plan_cache, path);
 unsetenv("PFP_ROUTE_DIRECTORY_PLAN_CACHE");
 unsetenv("PFP_PAGED_ROUTE_DIRECTORY");
 check(paged_route_directory_enabled(), "gate default on without env");
 setenv("PFP_PAGED_ROUTE_DIRECTORY", "0", 1);
 expect_refusal("gate0", "PFP_ROUTE_DIRECTORY_REFUSED kind=invalid_control", refuse_env_gate, path);
 unsetenv("PFP_PAGED_ROUTE_DIRECTORY");

 expect_refusal("credit", "PFP_ROUTE_DIRECTORY_REFUSED kind=directory_credit", refuse_credit, path);
 expect_refusal("page-credit-pinned", "PFP_ROUTE_DIRECTORY_REFUSED kind=page_credit", refuse_page_credit_pinned, path);
 expect_refusal("capacity-over-credit", "PFP_ROUTE_DIRECTORY_REFUSED kind=capacity_credit", refuse_credit_over, path);
 expect_refusal("capacity-overflow", "PFP_ROUTE_DIRECTORY_REFUSED kind=capacity_credit", refuse_credit_overflow, path);
 expect_refusal("capacity-zero-record", "PFP_ROUTE_DIRECTORY_REFUSED kind=capacity_credit", refuse_credit_zero_record, path);
 {
  auto clean = PagedRouteDirectory::open_existing(path.c_str(), 8, 0, 16);
  const auto c = bounded_capacity_credits(*clean, 96, 96);
  const U pages = clean->page_count() < 8 ? clean->page_count() : 8;
  check(c.directory_window == narrow(Big(pages) * clean->page_bytes()), "bounded window credit");
  check(c.shared_plan_cache == 16 * 96, "bounded plan cache credit");
  check(c.shared_plan_tail == 96, "bounded plan tail credit");
  check(c.total == c.directory_window + c.shared_plan_cache + c.shared_plan_tail, "bounded credit total");
 }

 // Magic corrupt.
 { std::string d = valid; d[0] = 'Z'; write_file(path, d); }
 expect_refusal("magic", "PFP_ROUTE_DIRECTORY_REFUSED kind=magic", refuse_open_magic, path);
 // Version corrupt (u64 little-endian at offset 8).
 { std::string d = valid; d[8] = char(2); write_file(path, d); }
 expect_refusal("version", "PFP_ROUTE_DIRECTORY_REFUSED kind=version", refuse_open_version, path);
 // Header checksum corrupt (flip a byte in the checksum-independent header area).
 { std::string d = valid; d[48] ^= char(0x5a); write_file(path, d); }
 expect_refusal("header-corrupt", "PFP_ROUTE_DIRECTORY_REFUSED kind=corrupt", refuse_open_corrupt, path);
 // Truncated directory.
 { write_file(path, valid.substr(0, valid.size() - 4096)); }
 expect_refusal("truncated", "PFP_ROUTE_DIRECTORY_REFUSED kind=truncated", refuse_open_truncated, path);
 // Page payload corrupt: open succeeds, loading page 1 refuses, verify_all refuses.
 { std::string d = valid; const U hb = 4096; const U stride = U(0);
  // Derive stride from the valid header geometry via a clean open.
  write_file(path, valid);
  { auto clean = PagedRouteDirectory::open_existing(path.c_str(), 2, 0, 16);
    const U pb = clean->page_bytes();
    d[hb + pb + sizeof(PageHeader) + 13] ^= char(0x33); }
  write_file(path, d); }
 expect_refusal("page-corrupt", "PFP_ROUTE_DIRECTORY_REFUSED kind=corrupt", refuse_page_corrupt, path);
 expect_refusal("verify-corrupt", "PFP_ROUTE_DIRECTORY_REFUSED kind=corrupt", refuse_verify_corrupt, path);

 write_file(path, valid);
 ::unlink(path.c_str());
 std::printf("PAGED_ROUTE_DIRECTORY_TEST_%s bands=%" PRIu64 " pages=%" PRIu64 " checks=ok failures=%d\n",
             failures ? "FAIL" : "PASS", bands, (bands + PAGE_BANDS - 1) / PAGE_BANDS, failures);
 return failures ? 1 : 0;
}
