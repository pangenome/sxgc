// Private W25 wave/lookahead construction paging unit tests.
// Compile with -DPFP_PAGED_ROUTE_DIRECTORY -DPFP_PARALLEL_ROUTE_REFINE -fopenmp
// and the worktree runtime.
#include "rolling/finite_route64.hpp"
#include <algorithm>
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
 if (!ok) { std::fprintf(stderr, "PAGED_PARALLEL_TEST_FAIL %s\n", what); ++failures; }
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
 std::ifstream f(p, std::ios::binary);
 return std::string((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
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
  std::fprintf(stderr, "PAGED_PARALLEL_TEST_FAIL refusal %s rc=%d token=%s stderr=%s\n",
               label, WIFEXITED(status) ? WEXITSTATUS(status) : -1, token.c_str(), err.c_str());
  ++failures;
 }
 ::unlink(log.c_str());
}

static void refuse_frontier_credit(const std::string& p) {
 std::vector<Band> bs; std::vector<Layout> ls;
 fill_data(4, 4, bs, ls);
 auto d = PagedConstructionRoute::open_existing(p.c_str(), 2, 0, 0);
 d->frontier_slot_write(d->frontier_capacity(), bs[0], ls.data());
}
static void refuse_append_serial(const std::string&) {
 std::vector<Band> bs; std::vector<Layout> ls; fill_data(4, 4, bs, ls);
 ConstructionConfig cfg; cfg.cache_pages = 2; cfg.frontier_frames = 8; cfg.wave_mode = false;
 std::string tmpl = "/tmp/xsa-cons-serial-leaf-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 auto d = PagedConstructionRoute::create_named(tmpl.c_str(), bs, ls, 4, cfg);
 d->append_leaf_group(bs[0], ls.data());
}
static void refuse_leaf_range(const std::string& p) {
 auto d = PagedConstructionRoute::open_existing(p.c_str(), 2, 0, 0);
 d->leaf_set_next(d->output_bands(), 0);
}
static void refuse_wave_geometry(const std::string& p) {
 auto d = PagedConstructionRoute::open_existing(p.c_str(), 2, 0, 0);
 (void)d;
}
static void refuse_verify_all(const std::string& p) {
 auto d = PagedConstructionRoute::open_existing(p.c_str(), 2, 0, 0);
 (void)d->verify_all();
}
static void refuse_finalize_cycle(const std::string&) {
 std::vector<Band> bs, empty; std::vector<Layout> ls, empty_l; fill_data(3, 4, bs, ls);
 ConstructionConfig cfg; cfg.cache_pages = 2; cfg.frontier_frames = 8; cfg.wave_mode = true;
 std::string tmpl = "/tmp/xsa-cons-wave-cycle-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 auto d = PagedConstructionRoute::create_named(tmpl.c_str(), empty, empty_l, 4, cfg);
 for (U b = 0; b < 3; ++b) (void)d->append_leaf_group(bs[b], ls.data() + size_t(b * 4));
 d->leaf_set_next(0, 1); d->leaf_set_next(1, 2); d->leaf_set_next(2, 0);
 d->set_order_head(0);
 d->finalize_output();
}
static void refuse_finalize_missing(const std::string&) {
 std::vector<Band> bs, empty; std::vector<Layout> ls, empty_l; fill_data(3, 4, bs, ls);
 ConstructionConfig cfg; cfg.cache_pages = 2; cfg.frontier_frames = 8; cfg.wave_mode = true;
 std::string tmpl = "/tmp/xsa-cons-wave-miss-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 auto d = PagedConstructionRoute::create_named(tmpl.c_str(), empty, empty_l, 4, cfg);
 for (U b = 0; b < 3; ++b) (void)d->append_leaf_group(bs[b], ls.data() + size_t(b * 4));
 d->leaf_set_next(0, 1);
 d->set_order_head(0);
 d->finalize_output();
}
static void refuse_finalize_front_ref(const std::string&) {
 std::vector<Band> bs, empty; std::vector<Layout> ls, empty_l; fill_data(2, 4, bs, ls);
 ConstructionConfig cfg; cfg.cache_pages = 2; cfg.frontier_frames = 8; cfg.wave_mode = true;
 std::string tmpl = "/tmp/xsa-cons-wave-front-XXXXXX";
 int fd = ::mkstemp(tmpl.data()); ::close(fd);
 auto d = PagedConstructionRoute::create_named(tmpl.c_str(), empty, empty_l, 4, cfg);
 (void)d->append_leaf_group(bs[0], ls.data());
 d->set_order_head(cons_front_ref(0));
 d->finalize_output();
}
static void refuse_header_geometry_mode(const std::string& p) {
 std::string d = read_file(p);
 ConsHeader h{}; std::memcpy(&h, d.data(), sizeof h);
 h.wave_mode = 2; h.checksum = 0; h.checksum = cons_header_sum(h);
 std::memcpy(d.data(), &h, sizeof h); write_file(p, d);
}
static void refuse_header_wave_peak(const std::string& p) {
 std::string d = read_file(p);
 ConsHeader h{}; std::memcpy(&h, d.data(), sizeof h);
 h.wave_peak = h.frontier_frames + 1; h.checksum = 0; h.checksum = cons_header_sum(h);
 std::memcpy(d.data(), &h, sizeof h); write_file(p, d);
}
static void refuse_order_head_range(const std::string& p) {
 std::string d = read_file(p);
 ConsHeader h{}; std::memcpy(&h, d.data(), sizeof h);
 h.order_head = h.output_bands + 5; h.checksum = 0; h.checksum = cons_header_sum(h);
 std::memcpy(d.data(), &h, sizeof h); write_file(p, d);
}
static void refuse_order_digest(const std::string& p) {
 std::string d = read_file(p);
 ConsHeader h{}; std::memcpy(&h, d.data(), sizeof h);
 h.order_digest ^= 0x5a5a5a5a5a5a5a5aULL; h.checksum = 0; h.checksum = cons_header_sum(h);
 std::memcpy(d.data(), &h, sizeof h); write_file(p, d);
}

static void test_window_child_credit() {
 // W27 tightening: the wave/lookahead work credit bounds the processed window
 // plus at most one trailing parent at 3*max_children children instead of
 // CONS_WAVE_WINDOW*max_children. Each extra `max_children` costs exactly
 // 3*(Band + team*Layout) + CONS_WAVE_WINDOW*U (the kept per-split index
 // vector allowance).
 const U team = 4, stride = cons_page_stride(CONS_PAGE_BANDS, team), frontier = 64;
 for (U ch : {U(CONS_DIGIT_BUCKETS), U(CONS_LOOKAHEAD_BINS)}) {
  const U r0 = cons_work_required(team, stride, true, frontier, ch);
  const U r1 = cons_work_required(team, stride, true, frontier, ch + 1);
  const U per_child = 3 * (U(sizeof(Band)) + team * U(sizeof(Layout))) +
                      CONS_WAVE_WINDOW * U(sizeof(U));
  check(r1 - r0 == per_child, "window child credit coefficient");
  std::vector<Band> bs; std::vector<Layout> ls; fill_data(4, team, bs, ls);
  ConstructionConfig cfg; cfg.cache_pages = 2; cfg.frontier_frames = frontier;
  cfg.wave_mode = true; cfg.max_children = ch;
  std::string tmpl = "/tmp/xsa-cons-credit-XXXXXX";
  int fd = ::mkstemp(tmpl.data()); ::close(fd);
  auto d = PagedConstructionRoute::create_named(tmpl.c_str(), bs, ls, team, cfg);
  check(d->work_required_bytes() == r0, "window child work credit matches formula");
  check(d->work_credit_bytes() == r0, "window child work credit default");
  ::unlink(tmpl.c_str());
 }
}

static void test_wave_store() {
 const U bands = 347, team = 8;
 std::vector<Band> bs, empty_b; std::vector<Layout> ls, empty_l;
 fill_data(bands, team, bs, ls);
 std::string tmpl = "/tmp/xsa-cons-wave-XXXXXX";
 int tfd = ::mkstemp(tmpl.data()); ::close(tfd);
 const std::string path = tmpl;
 std::string first;
 U ref_order = 0, ref_out_digest = 1, ref_order_digest = 2, ref_dir_digest = 3;
 for (U cap : {U(1), U(2), U(8), U(16)}) {
  ConstructionConfig cfg; cfg.cache_pages = cap; cfg.frontier_frames = 64; cfg.wave_mode = true;
  auto d = PagedConstructionRoute::create_named(path.c_str(), empty_b, empty_l, team, cfg);
  check(d->wave_mode() && d->wave_peak() == 0, "wave mode geometry");
  check(d->page_bytes() == page_stride(CONS_PAGE_BANDS, team), "wave page stride");
  check(d->work_credit_bytes() == d->work_required_bytes(), "wave work credit");
  // Frontier slots round-trip in explicit slot order.
  for (U slot = 0; slot < 24; ++slot) d->frontier_slot_write(slot, bs[size_t(slot)], ls.data() + size_t(slot * team));
  for (U slot = 0; slot < 24; ++slot) {
   Band fb; std::vector<Layout> fl(team); d->frontier_slot_read(slot, fb, fl.data());
   check(same_band(fb, bs[size_t(slot)]), "wave frontier band round trip");
   for (U lane = 0; lane < team; ++lane)
    check(same_layout(fl[size_t(lane)], ls[size_t(slot * team + lane)]), "wave frontier layout round trip");
  }
  d->note_frontier_peak(24);
  // Append leaves in reverse lexical order; link them in lexical order.
  std::vector<U> ids(static_cast<size_t>(bands));
  for (U k = bands; k-- > 0;) ids[size_t(k)] = d->append_leaf_group(bs[size_t(k)], ls.data() + size_t(k * team));
  for (U k = 0; k + 1 < bands; ++k) d->leaf_set_next(ids[size_t(k)], ids[size_t(k + 1)]);
  d->leaf_set_next(ids[size_t(bands - 1)], CONS_REF_NONE);
  d->set_order_head(ids[0]);
  check(d->leaf_next(ids[0]) == ids[1], "leaf link round trip");
  d->finalize_output();
  check(d->output_bands() == bands, "wave output bands");
  check(d->output_pages() == (bands + CONS_PAGE_BANDS - 1) / CONS_PAGE_BANDS, "wave output pages");
  auto st = d->stats();
  check(st.max_cached_pages <= cap, "wave cached pages bounded by window");
  check(st.cached_peak_bytes <= d->credit_bytes(), "wave cached bytes bounded by credit");
  check(st.frontier_peak_frames == 24, "wave frontier peak");
  check(st.page_hits + st.page_loads > 0, "wave page accounting");
  check(d->verify_all() == d->input_pages() + d->output_pages(), "wave verify_all pages");
  if (cap == 1) { ref_out_digest = d->output_digest(); ref_order_digest = d->order_digest(); }
  else {
   check(d->output_digest() == ref_out_digest, "wave output digest deterministic across windows");
   check(d->order_digest() == ref_order_digest, "wave order digest deterministic across windows");
  }
  check(d->order_digest() != 0, "wave order digest nonzero");
  const std::string bytes = read_file(path);
  if (cap == 1) first = bytes; else check(bytes == first, "wave construction file bytes deterministic across windows");
  // Gather lexical leaf pages and compare with the flat W21 directory.
  const std::string d1 = path + ".dir-flat";
  auto dir_flat = PagedRouteDirectory::create_named(d1.c_str(), bs, ls, team, 8, 0, 16);
  auto clean = PagedConstructionRoute::open_existing(path.c_str(), 8, 0, 0);
  clean->begin_leaf_stream();
  const std::string tmpl2 = path + ".dir-stream-XXXXXX";
  auto dir_stream = PagedRouteDirectory::create_scratch_stream(tmpl2.c_str(), bands, team, 8, 0, 16,
   [&](U pi, char* payloadp, U count) {
    (void)count;
    clean->gather_leaf_page(payloadp, (bands - pi * CONS_PAGE_BANDS) < CONS_PAGE_BANDS
     ? (bands - pi * CONS_PAGE_BANDS) : CONS_PAGE_BANDS);
   });
  check(clean->leaf_stream_complete(), "wave leaf stream complete");
  check(dir_flat->digest() == dir_stream->digest(), "wave directory digest parity flat vs gather");
  if (cap == 1) ref_dir_digest = dir_stream->digest();
  else check(dir_stream->digest() == ref_dir_digest, "wave directory digest deterministic across windows");
  ::unlink(d1.c_str());
 }
 (void)ref_order;
 // Refusal arms.
 std::string valid = read_file(path);
 expect_refusal("frontier-credit", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit", refuse_frontier_credit, path);
 expect_refusal("leaf-range", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=band_range", refuse_leaf_range, path);
 expect_refusal("append-serial", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=geometry", refuse_append_serial, path);
 expect_refusal("wave-cycle", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=corrupt", refuse_finalize_cycle, path);
 expect_refusal("wave-missing", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=geometry", refuse_finalize_missing, path);
 expect_refusal("wave-front-ref", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=geometry", refuse_finalize_front_ref, path);
 // Wave header/page corruption.
 write_file(path, valid);
 refuse_header_geometry_mode(path);
 expect_refusal("wave-mode", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=geometry", refuse_wave_geometry, path);
 write_file(path, valid);
 refuse_header_wave_peak(path);
 expect_refusal("wave-peak", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=geometry", refuse_wave_geometry, path);
 write_file(path, valid);
 refuse_order_head_range(path);
 expect_refusal("order-head", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=band_range", refuse_verify_all, path);
 write_file(path, valid);
 refuse_order_digest(path);
 expect_refusal("order-digest", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=corrupt", refuse_verify_all, path);
 {
  // Corrupt the leaf link area inside an output page; the page checksum must catch it.
  std::string d = valid;
  ConsHeader h{}; std::memcpy(&h, d.data(), sizeof h);
  const U off = h.header_bytes + h.output_base * h.page_bytes + sizeof(ConsPageHeader) + h.payload_bytes + 7;
  d[size_t(off)] ^= char(0x11);
  write_file(path, d);
 }
 expect_refusal("link-corrupt", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=corrupt", refuse_verify_all, path);
 {
  // Output page truncation.
  std::string d = valid.substr(0, valid.size() - size_t(page_stride(CONS_PAGE_BANDS, team)));
  write_file(path, d);
 }
 expect_refusal("wave-truncated", "PFP_ROUTE_CONSTRUCTION_REFUSED kind=truncated", refuse_verify_all, path);
 write_file(path, valid);
 ::unlink(path.c_str());
}

int main() {
 test_window_child_credit();
 test_wave_store();
 std::printf("PAGED_PARALLEL_TEST_%s checks=ok failures=%d\n", failures ? "FAIL" : "PASS", failures);
 return failures ? 1 : 0;
}
