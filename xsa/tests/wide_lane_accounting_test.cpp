// Private W46 wide-lane accounting unit tests.
// Compile with -DPFP_PAGED_ROUTE_DIRECTORY -DPFP_WIDE_LANE_ACCOUNTING -fopenmp
// and the worktree runtime.
#include "rolling/finite_route64.hpp"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>
using namespace route64;
using namespace route64::paged;

static int failures = 0;
static void check(bool ok, const char* what) {
 if (!ok) { std::fprintf(stderr, "WIDE_LANE_TEST_FAIL %s\n", what); ++failures; }
}

static std::string read_file(const std::string& p) {
 std::ifstream f(p, std::ios::binary);
 return std::string((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
}

static void expect_refusal(const char* label, const std::string& token, void (*fn)()) {
 const std::string log = std::string("/tmp/w46-wide-refuse-") + label + ".log";
 pid_t pid = ::fork();
 if (pid == 0) {
  int fd = ::open(log.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
  if (fd >= 0) { ::dup2(fd, STDERR_FILENO); ::close(fd); }
  fn();
  std::_Exit(0);
 }
 int status = 0; ::waitpid(pid, &status, 0);
 const bool exited75 = WIFEXITED(status) && WEXITSTATUS(status) == 75;
 const std::string err = read_file(log);
 if (!exited75 || err.find(token) == std::string::npos) {
  std::fprintf(stderr, "WIDE_LANE_TEST_FAIL refusal %s rc=%d token=%s stderr=%s\n",
               label, WIFEXITED(status) ? WEXITSTATUS(status) : -1, token.c_str(), err.c_str());
  ++failures;
 }
 ::unlink(log.c_str());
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

static void refuse_env_invalid() { (void)construction_config(); }
static void refuse_env_disable() { (void)wide_lane_accounting_enabled(); }
static void refuse_fused_conflict() {
 setenv("PFP_WIDE_LANE_ACCOUNTING", "1", 1);
 setenv("ONE_EXPANSION_FUSED_MULTIRANGE", "1", 1);
 (void)wide_lane_decl(256);
}
static void refuse_shared_total_overflow() {
 (void)wide_shared_total(UINT64_MAX, UINT64_MAX, 0, 0, 0, 0, 0, 0);
}
static void refuse_shared_lane_zero_pool() { (void)wide_shared_lane(10, 0); }
static void refuse_frontier_overflow() {
 (void)wide_construction_frontier_frames(UINT64_MAX, 256, 513, 1024, 65536);
}
static void refuse_cache_geometry() {
 (void)wide_construction_cache_pages(10, 0, 4096, 8, 64);
}
static void refuse_frontier_explicit(const std::string& path) {
 std::vector<Band> bs; std::vector<Layout> ls; fill_data(8, 16, bs, ls);
 (void)path;
 ConstructionConfig cfg; cfg.cache_pages = 4; cfg.frontier_frames = 1024;
 cfg.frontier_set = true; cfg.wide_lane = true; cfg.wave_mode = true; cfg.max_children = 511;
 std::string tmpl = "/tmp/w46-cons-frontier-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 auto d = PagedConstructionRoute::create_named(tmpl.c_str(), bs, ls, 16, cfg);
 for (U i = 0; i < 1025; ++i) {
  const U src = i % bs.size();
  d->frontier_push_group(bs[size_t(src)], ls.data() + size_t(src * 16));
 }
 ::unlink(tmpl.c_str());
}
static void refuse_credit_under(const std::string& path) {
 std::vector<Band> bs; std::vector<Layout> ls; fill_data(8, 16, bs, ls);
 (void)path;
 ConstructionConfig cfg; cfg.wide_lane = true; cfg.wave_mode = true; cfg.max_children = 511;
 // Resolve the adaptive geometry first, then declare one byte below its window.
 std::string probe = "/tmp/w46-cons-probe-XXXXXX";
 int pfd = ::mkstemp(probe.data()); ::close(pfd);
 auto first = PagedConstructionRoute::create_named(probe.c_str(), bs, ls, 16, cfg);
 cfg.credit_bytes = first->window_credit_bytes() - 1; cfg.credit_set = true;
 ::unlink(probe.c_str());
 std::string tmpl = "/tmp/w46-cons-credit-under-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 (void)PagedConstructionRoute::create_named(tmpl.c_str(), bs, ls, 16, cfg);
 ::unlink(tmpl.c_str());
}
static void refuse_credit_over(const std::string& path) {
 std::vector<Band> bs; std::vector<Layout> ls; fill_data(8, 16, bs, ls);
 (void)path;
 ConstructionConfig cfg; cfg.wide_lane = true; cfg.wave_mode = true; cfg.max_children = 511;
 std::string probe = "/tmp/w46-cons-probe2-XXXXXX";
 int pfd = ::mkstemp(probe.data()); ::close(pfd);
 auto first = PagedConstructionRoute::create_named(probe.c_str(), bs, ls, 16, cfg);
 cfg.credit_bytes = first->window_credit_bytes() + 1; cfg.credit_set = true;
 ::unlink(probe.c_str());
 std::string tmpl = "/tmp/w46-cons-credit-over-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 (void)PagedConstructionRoute::create_named(tmpl.c_str(), bs, ls, 16, cfg);
 ::unlink(tmpl.c_str());
}
static void refuse_work_under(const std::string& path) {
 std::vector<Band> bs; std::vector<Layout> ls; fill_data(8, 16, bs, ls);
 (void)path;
 ConstructionConfig cfg; cfg.wide_lane = true; cfg.wave_mode = true; cfg.max_children = 511;
 std::string probe = "/tmp/w46-cons-probew-XXXXXX";
 int pfd = ::mkstemp(probe.data()); ::close(pfd);
 auto first = PagedConstructionRoute::create_named(probe.c_str(), bs, ls, 16, cfg);
 cfg.work_credit_bytes = first->work_required_bytes() - 1; cfg.work_credit_set = true;
 ::unlink(probe.c_str());
 std::string tmpl = "/tmp/w46-cons-work-under-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 (void)PagedConstructionRoute::create_named(tmpl.c_str(), bs, ls, 16, cfg);
 ::unlink(tmpl.c_str());
}
static void refuse_work_over(const std::string& path) {
 std::vector<Band> bs; std::vector<Layout> ls; fill_data(8, 16, bs, ls);
 (void)path;
 ConstructionConfig cfg; cfg.wide_lane = true; cfg.wave_mode = true; cfg.max_children = 511;
 std::string probe = "/tmp/w46-cons-probew2-XXXXXX";
 int pfd = ::mkstemp(probe.data()); ::close(pfd);
 auto first = PagedConstructionRoute::create_named(probe.c_str(), bs, ls, 16, cfg);
 cfg.work_credit_bytes = first->work_required_bytes() + 1; cfg.work_credit_set = true;
 ::unlink(probe.c_str());
 std::string tmpl = "/tmp/w46-cons-work-over-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 (void)PagedConstructionRoute::create_named(tmpl.c_str(), bs, ls, 16, cfg);
 ::unlink(tmpl.c_str());
}

static void test_helpers() {
 unsetenv("PFP_WIDE_LANE_ACCOUNTING");
 check(wide_lane_accounting_enabled(), "gate default on when env unset");
 check(wide_lane_decl(64).active, "decl active by default");
 setenv("PFP_WIDE_LANE_ACCOUNTING", "1", 1);
 unsetenv("ONE_EXPANSION_FUSED_MULTIRANGE");
 unsetenv("ONE_EXPANSION_FUSED_OVERSIZE");
 const WideLaneDecl d = wide_lane_decl(256);
 check(d.active && d.lane_threads == 1 && d.pool_lanes == 256, "wide decl 256");
 check(wide_lane_decl(0).pool_lanes == 1, "wide decl zero team falls back to 1");
 unsetenv("PFP_WIDE_LANE_ACCOUNTING");
 check(wide_shared_lane(10, 3) == 4, "wide share ceil 10/3");
 check(wide_shared_lane(9, 3) == 3, "wide share exact 9/3");
 check(wide_shared_lane(0, 3) == 0, "wide share zero");
 check(wide_shared_lane(7, 1) == 7, "wide share pool 1");
 check(wide_shared_total(1, 2, 3, 4, 5, 6, 7, 8) == 36, "wide shared total sum");
 const U frames = wide_construction_frontier_frames(2058, 256, 513, 1024, 65536);
 check(frames == 9514, "wide adaptive frontier 2058/256/513");
 check(wide_construction_frontier_frames(0, 1, 1, 1024, 65536) == 1024, "wide adaptive frontier default floor");
 check(wide_construction_frontier_frames(30000, 256, 513, 1024, 65536) == 65536, "wide adaptive frontier hard cap");
 const U p256 = wide_construction_cache_pages(2058, 64, 1314816, 8, 64);
 check(p256 == 6, "wide adaptive pages 256 cap");
 const U p230 = wide_construction_cache_pages(230, 64, 1314816, 8, 64);
 check(p230 == 4, "wide adaptive pages root bound");
 const U p0 = wide_construction_cache_pages(0, 64, 4096, 8, 64);
 check(p0 == 2, "wide adaptive pages minimum");
 const U phuge = wide_construction_cache_pages(1000, 64, 64u << 20, 8, 64);
 check(phuge == 1, "wide adaptive pages credit floor");
}

static void test_adaptive_store() {
 std::vector<Band> bs; std::vector<Layout> ls;
 fill_data(400, 256, bs, ls);
 ConstructionConfig cfg;
 cfg.wide_lane = true; cfg.wave_mode = true; cfg.max_children = 513;
 std::string tmpl = "/tmp/w46-cons-adaptive-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 auto d = PagedConstructionRoute::create_named(tmpl.c_str(), bs, ls, 256, cfg);
 const U want_frames = wide_construction_frontier_frames(400, 256, 513, CONS_DEFAULT_FRONTIER_FRAMES, CONS_MAX_FRONTIER_FRAMES);
 const U want_pages = wide_construction_cache_pages(400, CONS_PAGE_BANDS, d->page_bytes(), CONS_DEFAULT_CACHE_PAGES, CONS_MAX_CACHE_PAGES);
 check(d->frontier_capacity() == want_frames, "store adaptive frontier resolved");
 check(d->cache_pages() == want_pages, "store adaptive cache resolved");
 check(d->window_credit_bytes() == narrow(Big(d->page_bytes()) * want_pages), "store adaptive window credit");
 check(d->work_credit_bytes() == d->work_required_bytes(), "store adaptive work credit");
 check(d->frontier_capacity() > 1025, "adaptive frontier admits about-root heavy set");
 for (U i = 0; i < 1025; ++i) {
  const U src = i % bs.size();
  d->frontier_push_group(bs[size_t(src)], ls.data() + size_t(src * 256));
 }
 check(d->frontier_size() == 1025, "adaptive frontier pushed 1025");
 const auto st = d->stats();
 check(st.frontier_peak_frames == 1025, "adaptive frontier peak 1025");
 ::unlink(tmpl.c_str());

 // Explicit page/frontier controls override the adaptive default.
 ConstructionConfig ex;
 ex.wide_lane = true; ex.wave_mode = true; ex.max_children = 513;
 ex.cache_set = true; ex.cache_pages = 8;
 ex.frontier_set = true; ex.frontier_frames = 1024;
 std::string tmpl2 = "/tmp/w46-cons-explicit-XXXXXX";
 int fd2 = ::mkstemp(tmpl2.data()); ::close(fd2);
 auto e = PagedConstructionRoute::create_named(tmpl2.c_str(), bs, ls, 256, ex);
 check(e->cache_pages() == 8, "explicit cache override preserved");
 check(e->frontier_capacity() == 1024, "explicit frontier override preserved");
 ::unlink(tmpl2.c_str());
}

int main() {
 test_helpers();
 test_adaptive_store();

 setenv("PFP_WIDE_LANE_ACCOUNTING", "0", 1);
 expect_refusal("env-disable", "PFP_WIDE_LANE_REFUSED kind=invalid_control", refuse_env_disable);
 unsetenv("PFP_WIDE_LANE_ACCOUNTING");
 setenv("PFP_WIDE_LANE_ACCOUNTING", "2", 1);
 expect_refusal("env-invalid", "PFP_WIDE_LANE_REFUSED kind=invalid_control", refuse_env_invalid);
 unsetenv("PFP_WIDE_LANE_ACCOUNTING");
 expect_refusal("fused-conflict", "PFP_WIDE_LANE_REFUSED kind=policy_conflict", refuse_fused_conflict);
 unsetenv("ONE_EXPANSION_FUSED_MULTIRANGE");
 unsetenv("ONE_EXPANSION_FUSED_OVERSIZE");
 expect_refusal("shared-overflow", "PFP_WIDE_LANE_REFUSED kind=overflow term=shared_once", refuse_shared_total_overflow);
 expect_refusal("share-pool-zero", "PFP_WIDE_LANE_REFUSED kind=invalid_policy term=pool_lanes_zero", refuse_shared_lane_zero_pool);
 expect_refusal("frontier-overflow", "PFP_WIDE_LANE_REFUSED kind=overflow term=wide_frontier_frames", refuse_frontier_overflow);
 expect_refusal("cache-geometry", "PFP_WIDE_LANE_REFUSED kind=invalid_policy term=page_bands_zero", refuse_cache_geometry);
 expect_refusal("frontier-explicit", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit", [](){ refuse_frontier_explicit(""); });
 expect_refusal("credit-under", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=construction_credit", [](){ refuse_credit_under(""); });
 expect_refusal("credit-over", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=construction_over_credit", [](){ refuse_credit_over(""); });
 expect_refusal("work-under", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=working_credit", [](){ refuse_work_under(""); });
 expect_refusal("work-over", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=working_over_credit", [](){ refuse_work_over(""); });

 if (failures) { std::fprintf(stderr, "WIDE_LANE_TEST_FAIL failures=%d\n", failures); return 1; }
 std::printf("WIDE_LANE_TEST_PASS comparisons=ok refusals=ok failures=0\n");
 return 0;
}
