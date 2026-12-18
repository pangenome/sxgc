#pragma once
// Private W24 prototype: bounded, exact construction-time Route metadata
// pages.  During Route refinement the transient band/layout vectors and the
// DFS parent/child frontier live in a private, immediately unlinked page file
// instead of flat std::vector storage.  One fd serves all pread/pwrite access;
// a fixed LRU page window and a fixed active working allowance are declared,
// checked and refused by name.  Default builds do not compile this header.
#ifdef PFP_PAGED_ROUTE_DIRECTORY
#include <algorithm>
#include <array>
#include <cerrno>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <vector>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
namespace paged {
static constexpr char CONS_MAGIC[8] = {'X','R','C','O','N','S','0','1'};
static constexpr char CONS_PAGE_MAGIC[8] = {'X','R','C','O','N','P','0','1'};
static constexpr U CONS_VERSION = 1;
static constexpr U CONS_PAGE_BANDS = 64;
static constexpr U CONS_MAX_CACHE_PAGES = 64;
static constexpr U CONS_DEFAULT_CACHE_PAGES = 8;
static constexpr U CONS_MAX_FRONTIER_FRAMES = 65536;
static constexpr U CONS_DEFAULT_FRONTIER_FRAMES = 1024;
static constexpr U CONS_DIGIT_BUCKETS = 257;
static constexpr U CONS_LOOKAHEAD_MAX = 256;
static constexpr U CONS_LOOKAHEAD_BINS = 2 * CONS_LOOKAHEAD_MAX + 1;
// Bounded per-stripe lookahead lane state: hist1, lower/higher bins, four
// digit min/max arrays, match and two positions.  Kept as a byte formula here
// so the construction store does not depend on Route::LookLaneState.
static constexpr U CONS_LOOK_LANE_BYTES =
 U(CONS_DIGIT_BUCKETS) * 16 + U(2) * U(CONS_LOOKAHEAD_MAX) * 16 +
 U(4) * U(CONS_LOOKAHEAD_MAX) * 2 + U(2) * 16;
static constexpr U CONS_WAVE_WINDOW = 8;
static constexpr U CONS_REGION_INPUT = 0;
static constexpr U CONS_REGION_FRONTIER = 1;
static constexpr U CONS_REGION_OUTPUT = 2;
// The wave/lookahead construction path keeps an ordered list of live leaves
// plus frontier nodes.  Leaf links live in the 64-slot padding area of each
// output page (at least 960 bytes of padding at every team>=1, space for 512 B
// of links); frontier links live in a bounded per-slot array.  A reference is
// either a leaf frame index (bit 63 clear) or a frontier slot index (bit 63
// set); UINT64_MAX terminates the list.
static constexpr U CONS_REF_NONE = UINT64_MAX;
static constexpr U CONS_FRONT_BIT = U(1) << 63;
static constexpr U CONS_LINK_AREA = CONS_PAGE_BANDS * sizeof(U);
inline U cons_front_ref(U slot) { return CONS_FRONT_BIT | slot; }
inline bool cons_is_front_ref(U r) { return r != CONS_REF_NONE && (r & CONS_FRONT_BIT); }

struct ConsHeader {
 char magic[8]; U version, team, page_bands;
 U page_bytes, payload_bytes, header_bytes;
 U input_bands, input_pages, input_base;
 U frontier_frames, frontier_pages, frontier_base, frontier_used;
 U output_bands, output_pages, output_base;
 U input_digest, output_digest, checksum;
 // Appended after the W24 fields so the first 160 bytes keep their layout.
 U wave_mode, wave_peak, order_head, order_digest, max_children;
};
struct ConsPageHeader {
 char magic[8];
 U region, page_index, band_lo, band_count, team, payload_bytes, checksum;
};
static_assert(sizeof(ConsHeader) == 200, "paged construction header layout");
static_assert(sizeof(ConsPageHeader) == 64, "paged construction page header layout");

[[noreturn]] inline void refuse_construction(const char* kind, const char* detail) {
 std::fprintf(stderr, "PFP_ROUTE_CONSTRUCTION_REFUSED kind=%s %s\n", kind, detail);
 rawview::refuse("paged route construction refused");
}
inline U cons_mul(U a, U b, const char* term) {
 const Big p = Big(a) * Big(b);
 if (p > Big(UINT64_MAX)) {
  char s[192]; std::snprintf(s, sizeof s, "term=%s a=%" PRIu64 " b=%" PRIu64, term, a, b);
  refuse_construction("overflow", s);
 }
 return U(p);
}
inline U cons_add(U a, U b, const char* term) {
 if (a > UINT64_MAX - b) {
  char s[192]; std::snprintf(s, sizeof s, "term=%s a=%" PRIu64 " b=%" PRIu64, term, a, b);
  refuse_construction("overflow", s);
 }
 return a + b;
}
inline U cons_ceil_div(U a, U b, const char* term) {
 if (!b) {
  char s[128]; std::snprintf(s, sizeof s, "term=%s divisor=0", term);
  refuse_construction("geometry", s);
 }
 U q = a / b;
 if (a % b) q = cons_add(q, U(1), term);
 return q;
}
inline U cons_page_payload_bytes(U page_bands, U team) {
 return cons_mul(page_bands, cons_add(U(sizeof(DirBand)), cons_mul(team, U(sizeof(DirLayout)), "layout_payload"), "slot_payload"), "page_payload");
}
inline U cons_page_stride(U page_bands, U team) {
 return align_up(cons_add(U(sizeof(ConsPageHeader)), cons_page_payload_bytes(page_bands, team), "page_stride"), 4096);
}
inline U cons_header_sum(const ConsHeader& h) { ConsHeader c = h; c.checksum = 0; return fnv1a(&c, sizeof c); }
inline U cons_page_sum(const ConsPageHeader& p, const void* payload, size_t n) {
 ConsPageHeader c = p; c.checksum = 0; U h = fnv1a(&c, sizeof c); return fnv1a(payload, n, h);
}
inline U cons_work_required(U team, U page_bytes, bool wave_mode, U frontier_frames, U max_children) {
 Big w = Big(CONS_DIGIT_BUCKETS) * Big(sizeof(Band));
 w += Big(CONS_DIGIT_BUCKETS) * Big(team) * Big(sizeof(Layout));
 w += Big(team) * Big(CONS_DIGIT_BUCKETS) * Big(sizeof(Load));
 w += Big(2) * Big(team) * Big(sizeof(Layout));
 w += Big(2) * Big(page_bytes);
 if (wave_mode) {
  // Wave/lookahead window working set: up to CONS_WAVE_WINDOW splits, each
  // holding up to `max_children` child bands and `max_children * team`
  // destination layouts (257 for the one-digit wave path, the configured bin
  // cap up to 513 for lookahead), plus the per-stripe histograms, bounded
  // lookahead lane state, window parent source layouts, per-split index
  // vectors, bounded frontier link/gen/wave/free arrays and small scratch.
  const Big ch = Big(max_children);
  // The runtime window stops before its cumulative child capacity exceeds
  // `max_children` (see PARALLEL_WINDOW_CHILD_BUDGET), so the processed
  // window plus one trailing parent is at most 3*max_children children.
  // Band/layout storage is bounded by that rather than window*max_children.
  const Big wch = Big(3) * ch;
  w += wch * Big(sizeof(Band));
  w += wch * Big(team) * Big(sizeof(Layout));
  w += Big(3) * Big(team) * Big(CONS_DIGIT_BUCKETS) * Big(sizeof(Load));
  w += Big(team) * Big(CONS_LOOK_LANE_BYTES);
  w += Big(CONS_WAVE_WINDOW + 4) * Big(team) * Big(sizeof(Layout));
  w += Big(CONS_WAVE_WINDOW) * ch * Big(sizeof(U));
  w += Big(8) * Big(team) * Big(sizeof(U));
  w += Big(frontier_frames) * Big(6) * Big(sizeof(U));
  w += Big(8) * Big(4096);
 }
 if (w > Big(UINT64_MAX)) refuse_construction("overflow", "term=work_required");
 return U(w);
}

struct ConstructionConfig {
 U cache_pages = CONS_DEFAULT_CACHE_PAGES;
 bool cache_set = false;
 U credit_bytes = 0; bool credit_set = false;
 U work_credit_bytes = 0; bool work_credit_set = false;
 U frontier_frames = CONS_DEFAULT_FRONTIER_FRAMES;
 bool frontier_set = false;
 bool wide_lane = false;
 bool wave_mode = false;
 U max_children = CONS_DIGIT_BUCKETS;
};
inline void parse_construction_u(const char* kind, const char* s, U& out, U maxv) {
 if (!s || !*s) refuse_construction("invalid_control", "empty private control");
 U x = 0;
 for (const char* p = s; *p; ++p) {
  if (*p < '0' || *p > '9') {
   char b[224]; std::snprintf(b, sizeof b, "control=%s value=%s max=%" PRIu64, kind, s, maxv);
   refuse_construction("invalid_control", b);
  }
  const U d = U(*p - '0');
  if (x > (UINT64_MAX - d) / 10) {
   char b[224]; std::snprintf(b, sizeof b, "control=%s value=%s max=%" PRIu64, kind, s, maxv);
   refuse_construction("invalid_control", b);
  }
  x = x * 10 + d;
 }
 if (!x || x > maxv) {
  char b[224]; std::snprintf(b, sizeof b, "control=%s value=%s max=%" PRIu64, kind, s, maxv);
  refuse_construction("invalid_control", b);
 }
 out = x;
}
inline ConstructionConfig construction_config() {
 ConstructionConfig c;
 if (const char* s = std::getenv("PFP_ROUTE_CONSTRUCTION_PAGES")) {
  parse_construction_u("pages", s, c.cache_pages, CONS_MAX_CACHE_PAGES); c.cache_set = true;
 }
 if (const char* s = std::getenv("PFP_ROUTE_CONSTRUCTION_CREDIT")) {
  parse_construction_u("credit", s, c.credit_bytes, UINT64_MAX); c.credit_set = true;
 }
 if (const char* s = std::getenv("PFP_ROUTE_CONSTRUCTION_WORK_CREDIT")) {
  parse_construction_u("work_credit", s, c.work_credit_bytes, UINT64_MAX); c.work_credit_set = true;
 }
 if (const char* s = std::getenv("PFP_ROUTE_CONSTRUCTION_FRONTIER")) {
  parse_construction_u("frontier", s, c.frontier_frames, CONS_MAX_FRONTIER_FRAMES); c.frontier_set = true;
 }
#ifdef PFP_WIDE_LANE_ACCOUNTING
 c.wide_lane = route64::wide_lane_accounting_enabled();
#endif
 return c;
}

struct ConsPage {
 ConsPageHeader head{};
 std::unique_ptr<char[]> payload;
 bool dirty = false;
 U used = 0;
 U global_index = 0;
};
struct PinnedConsPage {
 std::shared_ptr<const ConsPage> page;
};
struct ConstructionStats {
 U lookups = 0, page_hits = 0, page_loads = 0, evictions = 0;
 U page_read_bytes = 0, page_write_bytes = 0, pages_written = 0;
 U max_cached_pages = 0, cached_peak_bytes = 0, pinned_peak_bytes = 0;
 U verify_pages = 0, verify_read_bytes = 0;
 U frontier_peak_frames = 0;
};

class PagedConstructionRoute {
 public:
 static constexpr U FDS_USED = 1, FDS_PEAK = 1;
 private:
 int fd_ = -1;
 ConsHeader h_{};
 U cache_pages_ = 0, credit_bytes_ = 0, window_credit_bytes_ = 0;
 U work_credit_bytes_ = 0, work_required_bytes_ = 0;
 U input_bands_ = 0, frontier_used_ = 0, output_bands_ = 0, wave_peak_ = 0;
 U input_pages_materialized_ = 0, frontier_pages_materialized_ = 0, output_pages_materialized_ = 0;
 U leaf_cursor_ = CONS_REF_NONE;
 bool finalized_ = false;
 mutable std::mutex mu_;
 mutable U tick_ = 0;
 struct Entry { std::shared_ptr<ConsPage> page; U used = 0; };
 mutable std::vector<Entry> cache_;
 mutable ConstructionStats st_{};
 std::vector<char> write_buf_;

 static void pread_full(int fd, U at, void* buf, size_t n) {
  char* p = static_cast<char*>(buf); size_t done = 0;
  while (done < n) {
   ssize_t z = ::pread(fd, p + done, n - done, off_t(at + done));
   if (z < 0 && errno == EINTR) continue;
   if (z <= 0) {
    char b[224]; std::snprintf(b, sizeof b, "offset=%" PRIu64 " requested=%zu read=%zu errno=%d", at, n, done, errno);
    refuse_construction("truncated", b);
   }
   done += size_t(z);
  }
 }
 static void pwrite_full(int fd, U at, const void* buf, size_t n) {
  const char* p = static_cast<const char*>(buf); size_t done = 0;
  while (done < n) {
   ssize_t z = ::pwrite(fd, p + done, n - done, off_t(at + done));
   if (z < 0 && errno == EINTR) continue;
   if (z <= 0) {
    char b[224]; std::snprintf(b, sizeof b, "offset=%" PRIu64 " requested=%zu wrote=%zu errno=%d", at, n, done, errno);
    refuse_construction("io", b);
   }
   done += size_t(z);
  }
 }
 static U page_payload_size(U page_bands, U team) { return page_payload_bytes(page_bands, team); }
 static U page_stride_size(U page_bands, U team) { return cons_page_stride(page_bands, team); }
 U page_checksum_len(U region) const {
  return h_.payload_bytes + (h_.wave_mode && region == CONS_REGION_OUTPUT ? CONS_LINK_AREA : 0);
 }
 U page_alloc_len(U region) const { return page_checksum_len(region); }
 U abs_page(U region_base, U page_index) const { return cons_add(region_base, page_index, "region_base"); }
 U page_offset(U abs) const {
  const Big off = Big(h_.header_bytes) + Big(abs) * Big(h_.page_bytes);
  if (off > Big(INT64_MAX)) refuse_construction("overflow", "term=page_offset");
  return U(off);
 }
 Big extent_bytes(U pages) const {
  const Big ext = Big(h_.header_bytes) + Big(cons_add(h_.output_base, pages, "extent_pages")) * Big(h_.page_bytes);
  if (ext > Big(INT64_MAX)) refuse_construction("overflow", "term=extent_bytes");
  return ext;
 }
 static U expected_page_count(U count, U page_bands) {
  return count ? ((count + page_bands - 1) / page_bands) : 0;
 }
 void validate_header(const ConsHeader& h) const {
  if (std::memcmp(h.magic, CONS_MAGIC, 8) != 0) {
   char b[160]; std::snprintf(b, sizeof b, "magic=%.8s expected=%.8s", h.magic, CONS_MAGIC);
   refuse_construction("magic", b);
  }
  if (h.version != CONS_VERSION) {
   char b[160]; std::snprintf(b, sizeof b, "found=%" PRIu64 " expected=%" PRIu64, h.version, CONS_VERSION);
   refuse_construction("version", b);
  }
  if (cons_header_sum(h) != h.checksum) refuse_construction("corrupt", "header checksum mismatch");
  if (h.wave_mode > 1) {
   char b[160]; std::snprintf(b, sizeof b, "info=wave_mode=%" PRIu64, h.wave_mode);
   refuse_construction("geometry", b);
  }
  if (h.wave_mode && (!h.max_children || h.max_children > CONS_LOOKAHEAD_BINS)) {
   char b[160]; std::snprintf(b, sizeof b, "info=max_children=%" PRIu64, h.max_children);
   refuse_construction("geometry", b);
  }
  if (!h.team || h.team > UINT32_MAX || h.page_bands != CONS_PAGE_BANDS) {
   char b[192]; std::snprintf(b, sizeof b, "info=header_geometry team=%" PRIu64 " page_bands=%" PRIu64, h.team, h.page_bands);
   refuse_construction("geometry", b);
  }
  const U payload = page_payload_size(h.page_bands, h.team);
  const U stride = page_stride_size(h.page_bands, h.team);
  if (h.wave_mode && Big(sizeof(ConsPageHeader)) + Big(payload) + Big(CONS_LINK_AREA) > Big(stride)) {
   char b[224]; std::snprintf(b, sizeof b, "info=wave_link_padding payload=%" PRIu64 " stride=%" PRIu64 " links=%" PRIu64,
    payload, stride, U(CONS_LINK_AREA));
   refuse_construction("geometry", b);
  }
  const U in_pages = expected_page_count(h.input_bands, h.page_bands);
  const U fr_pages = expected_page_count(h.frontier_frames, h.page_bands);
  const U out_pages = expected_page_count(h.output_bands, h.page_bands);
  const U in_base = 0;
  const U fr_base = in_pages;
  const U out_base = cons_add(fr_base, fr_pages, "geometry");
  if (h.payload_bytes != payload || h.page_bytes != stride || h.header_bytes != 4096 ||
      h.input_pages != in_pages || h.frontier_pages != fr_pages || h.output_pages != out_pages ||
      h.input_base != in_base || h.frontier_base != fr_base || h.output_base != out_base ||
      h.frontier_used > h.frontier_frames || h.wave_peak > h.frontier_frames) {
   char b[288];
   std::snprintf(b, sizeof b,
     "info=header_geometry in=%" PRIu64 " in_pages=%" PRIu64 " fr=%" PRIu64 " fr_pages=%" PRIu64
     " used=%" PRIu64 " out=%" PRIu64 " out_pages=%" PRIu64 " page_bytes=%" PRIu64 " payload=%" PRIu64
     " stride=%" PRIu64 " header=%" PRIu64 " wave=%" PRIu64 " wave_peak=%" PRIu64,
     h.input_bands, h.input_pages, h.frontier_frames, h.frontier_pages, h.frontier_used,
     h.output_bands, h.output_pages, h.page_bytes, h.payload_bytes, stride, h.header_bytes,
     h.wave_mode, h.wave_peak);
   refuse_construction("geometry", b);
  }
 }
 ConsHeader read_header(int fd) const {
  ConsHeader h{};
  pread_full(fd, 0, &h, sizeof h);
  validate_header(h);
  struct stat sb{};
  if (::fstat(fd, &sb) != 0 || sb.st_size < 0) refuse_construction("io", "fstat failed");
  const Big expected = Big(h.header_bytes) + Big(cons_add(h.output_base, h.output_pages, "extent_pages")) * Big(h.page_bytes);
  if (expected > Big(INT64_MAX)) refuse_construction("overflow", "term=file_extent");
  if (Big(sb.st_size) != expected) {
   char b[192]; std::snprintf(b, sizeof b, "size=%" PRIu64 " expected=%" PRIu64, U(sb.st_size), U(expected));
   refuse_construction("truncated", b);
  }
  return h;
 }
 void check_credit(U stride, U cache_pages, U credit_bytes, bool credit_set) {
  window_credit_bytes_ = cons_mul(stride, cache_pages, "window_credit");
  if (credit_set && credit_bytes < window_credit_bytes_) {
   char b[224]; std::snprintf(b, sizeof b, "term=window_credit required=%" PRIu64 " budget=%" PRIu64 " page_bytes=%" PRIu64 " pages=%" PRIu64,
    window_credit_bytes_, credit_bytes, stride, cache_pages);
   refuse_construction("construction_credit", b);
  }
  if (credit_set && credit_bytes > window_credit_bytes_) {
   char b[224]; std::snprintf(b, sizeof b, "term=window_credit over_credit=1 declared=%" PRIu64 " bounded=%" PRIu64,
    credit_bytes, window_credit_bytes_);
   refuse_construction("construction_over_credit", b);
  }
  credit_bytes_ = credit_set ? credit_bytes : window_credit_bytes_;
 }
 void check_work(U work_required, U work_credit, bool work_set) {
  work_required_bytes_ = work_required;
  if (work_set && work_credit < work_required) {
   char b[224]; std::snprintf(b, sizeof b, "term=working_credit required=%" PRIu64 " budget=%" PRIu64,
    work_required, work_credit);
   refuse_construction("working_credit", b);
  }
  if (work_set && work_credit > work_required) {
   char b[224]; std::snprintf(b, sizeof b, "term=working_credit over_credit=1 declared=%" PRIu64 " bounded=%" PRIu64,
    work_credit, work_required);
   refuse_construction("working_over_credit", b);
  }
  work_credit_bytes_ = work_set ? work_credit : work_required;
 }
 void write_header_locked() {
  ConsHeader h = h_;
  h.checksum = cons_header_sum(h);
  std::vector<char> buf(size_t(h.header_bytes), 0);
  std::memcpy(buf.data(), &h, sizeof h);
  pwrite_full(fd_, 0, buf.data(), buf.size());
  h_.checksum = h.checksum;
 }
 void write_page_locked(ConsPage& page) {
  ConsPageHeader ph = page.head;
  const U sum_len = page_checksum_len(page.head.region);
  ph.checksum = cons_page_sum(ph, page.payload.get(), size_t(sum_len));
  page.head.checksum = ph.checksum;
  std::fill(write_buf_.begin(), write_buf_.end(), 0);
  std::memcpy(write_buf_.data(), &ph, sizeof ph);
  std::memcpy(write_buf_.data() + sizeof(ph), page.payload.get(), size_t(sum_len));
  pwrite_full(fd_, page_offset(page.global_index), write_buf_.data(), write_buf_.size());
  page.dirty = false;
  ++st_.pages_written;
  st_.page_write_bytes = cons_add(st_.page_write_bytes, h_.page_bytes, "page_write_bytes");
  if (page.head.region == CONS_REGION_OUTPUT)
   output_pages_materialized_ = std::max(output_pages_materialized_, page.head.page_index + 1);
  else if (page.head.region == CONS_REGION_FRONTIER)
   frontier_pages_materialized_ = std::max(frontier_pages_materialized_, page.head.page_index + 1);
  else
   input_pages_materialized_ = std::max(input_pages_materialized_, page.head.page_index + 1);
 }
 void validate_page_parts(const ConsPageHeader& ph, const char* payload, U region, U page_index) const {
  if (std::memcmp(ph.magic, CONS_PAGE_MAGIC, 8) != 0) {
   char b[192]; std::snprintf(b, sizeof b, "region=%" PRIu64 " page=%" PRIu64 " magic=%.8s expected=%.8s",
    region, page_index, ph.magic, CONS_PAGE_MAGIC);
   refuse_construction("corrupt", b);
  }
  const U expect_lo = cons_mul(page_index, h_.page_bands, "page_band_lo");
  const U expect_count = region == CONS_REGION_INPUT && expect_lo < h_.input_bands
    ? std::min<U>(h_.page_bands, h_.input_bands - expect_lo) : h_.page_bands;
  if (ph.region != region || ph.page_index != page_index || ph.band_lo != expect_lo ||
      ph.band_count != expect_count || ph.team != h_.team || ph.payload_bytes != h_.payload_bytes) {
   char b[256];
   std::snprintf(b, sizeof b,
    "region=%" PRIu64 " page=%" PRIu64 " got_region=%" PRIu64 " index=%" PRIu64 " band_lo=%" PRIu64
    " band_count=%" PRIu64 " team=%" PRIu64 " expected_lo=%" PRIu64 " expected_count=%" PRIu64,
    region, page_index, ph.region, ph.page_index, ph.band_lo, ph.band_count, ph.team, expect_lo, expect_count);
   refuse_construction("geometry", b);
  }
  if (cons_page_sum(ph, payload, size_t(page_checksum_len(region))) != ph.checksum) {
   char b[192]; std::snprintf(b, sizeof b, "region=%" PRIu64 " page=%" PRIu64 " checksum mismatch", region, page_index);
   refuse_construction("corrupt", b);
  }
 }
 void validate_page_locked(const ConsPage& p, U region, U page_index) const {
  validate_page_parts(p.head, p.payload.get(), region, page_index);
 }
 bool page_materialized_locked(U region, U page_index) const {
  if (region == CONS_REGION_INPUT) return page_index < input_pages_materialized_;
  if (region == CONS_REGION_FRONTIER) return page_index < frontier_pages_materialized_;
  return page_index < output_pages_materialized_;
 }
 std::shared_ptr<ConsPage> get_page_locked(U region, U region_base, U page_index) {
  ++st_.lookups;
  const U abs = abs_page(region_base, page_index);
  for (auto& e : cache_) {
   if (e.page->global_index == abs) {
    e.used = ++tick_; ++st_.page_hits; return e.page;
   }
  }
  if (cache_.size() >= cache_pages_) {
   size_t victim = cache_.size(); U oldest = UINT64_MAX;
   for (size_t i = 0; i < cache_.size(); ++i)
    if (cache_[i].page.use_count() == 1 && cache_[i].used < oldest) { oldest = cache_[i].used; victim = i; }
   if (victim == cache_.size()) {
    char b[192]; std::snprintf(b, sizeof b, "required=%" PRIu64 " budget=%" PRIu64 " all_pages_pinned=%zu",
     cache_pages_ + 1, cache_pages_, cache_.size());
    refuse_construction("page_credit", b);
   }
   if (cache_[victim].page->dirty) write_page_locked(*cache_[victim].page);
   cache_.erase(cache_.begin() + std::ptrdiff_t(victim));
   ++st_.evictions;
  }
  auto p = std::make_shared<ConsPage>();
  p->global_index = abs;
  const U alloc_len = page_alloc_len(region);
  p->payload = std::unique_ptr<char[]>(new char[size_t(alloc_len)]);
  std::memset(p->payload.get(), 0, size_t(alloc_len));
  if (h_.wave_mode && region == CONS_REGION_OUTPUT)
   std::memset(p->payload.get() + h_.payload_bytes, 0xFF, size_t(CONS_LINK_AREA));
  const bool materialized = page_materialized_locked(region, page_index);
  if (materialized) {
   ConsPageHeader ph{};
   pread_full(fd_, page_offset(abs), &ph, sizeof ph);
   p->head = ph;
   pread_full(fd_, page_offset(abs) + sizeof(ConsPageHeader), p->payload.get(), size_t(alloc_len));
   validate_page_locked(*p, region, page_index);
   ++st_.page_loads;
   st_.page_read_bytes = cons_add(st_.page_read_bytes, h_.page_bytes, "page_read_bytes");
  } else {
   std::memcpy(p->head.magic, CONS_PAGE_MAGIC, 8);
   p->head.region = region;
   p->head.page_index = page_index;
   p->head.band_lo = cons_mul(page_index, h_.page_bands, "page_band_lo");
   p->head.band_count = region == CONS_REGION_INPUT
    ? std::min<U>(h_.page_bands, h_.input_bands - p->head.band_lo) : h_.page_bands;
   p->head.team = h_.team;
   p->head.payload_bytes = h_.payload_bytes;
   p->head.checksum = 0;
   p->dirty = true;
  }
  p->used = ++tick_;
  cache_.push_back(Entry{p, p->used});
  st_.max_cached_pages = std::max<U>(st_.max_cached_pages, U(cache_.size()));
  st_.cached_peak_bytes = std::max<U>(st_.cached_peak_bytes,
   cons_mul(U(cache_.size()), h_.page_bytes, "cached_peak_bytes"));
  return p;
 }
 U record_layout_offset(U page_bands, U team, U within, U lane) const {
  const Big off = Big(page_bands) * Big(sizeof(DirBand)) +
                  (Big(within) * Big(team) + Big(lane)) * Big(sizeof(DirLayout));
  if (off > Big(UINT64_MAX)) refuse_construction("overflow", "term=layout_offset");
  return U(off);
 }
 void write_group_locked(ConsPage& page, U within, const Band& b, const Layout* layouts) {
  const DirBand d = encode_band(b);
  std::memcpy(page.payload.get() + within * sizeof(DirBand), &d, sizeof d);
  for (U lane = 0; lane < h_.team; ++lane) {
   const DirLayout l = encode_layout(layouts[lane]);
   const U at = record_layout_offset(h_.page_bands, h_.team, within, lane);
   std::memcpy(page.payload.get() + at, &l, sizeof l);
  }
  page.dirty = true;
 }
 void read_group_locked(const ConsPage& page, U within, Band& b, Layout* layouts) const {
  DirBand d{};
  std::memcpy(&d, page.payload.get() + within * sizeof(DirBand), sizeof d);
  b = decode_band(d);
  for (U lane = 0; lane < h_.team; ++lane) {
   DirLayout l{};
   const U at = record_layout_offset(h_.page_bands, h_.team, within, lane);
   std::memcpy(&l, page.payload.get() + at, sizeof l);
   layouts[lane] = decode_layout(l);
  }
 }
 U input_region_base() const { return h_.input_base; }
 U frontier_region_base() const { return h_.frontier_base; }
 U output_region_base() const { return h_.output_base; }
 U output_pages_expected() const { return expected_page_count(output_bands_, h_.page_bands); }

 U digest_pages_direct(U region, U base, U pages) const {
  U digest = 1469598103934665603ULL;
  const U alloc_len = page_alloc_len(region);
  std::vector<char> payload(static_cast<size_t>(alloc_len));
  for (U pi = 0; pi < pages; ++pi) {
   const U abs = cons_add(base, pi, "digest_page");
   ConsPageHeader ph{};
   pread_full(fd_, page_offset(abs), &ph, sizeof ph);
   pread_full(fd_, page_offset(abs) + sizeof(ConsPageHeader), payload.data(), payload.size());
   validate_page_parts(ph, payload.data(), region, pi);
   digest = fnv1a(&ph, sizeof ph, digest);
   digest = fnv1a(payload.data(), payload.size(), digest);
  }
  return digest;
 }
 void flush_all_dirty_locked() {
  for (auto& e : cache_) if (e.page->dirty) write_page_locked(*e.page);
 }

 // Common initialisation after fd creation. Input pages are written in lexical
 // band order with one bounded page buffer; output/frontier pages are created
 // lazily and stay sparse in the reserved region.
 void init_store(int fd, const std::vector<Band>& bands, const std::vector<Layout>& layouts,
                 U team, const ConstructionConfig& cfg) {
  fd_ = fd;
  if (!team || team > UINT32_MAX) refuse_construction("geometry", "team bounds");
  const U nb = U(bands.size());
  if (Big(nb) * Big(team) != Big(layouts.size())) {
   char b[192]; std::snprintf(b, sizeof b, "bands=%" PRIu64 " layouts=%zu team=%" PRIu64, nb, layouts.size(), team);
   refuse_construction("geometry", b);
  }
  const U page_bands = CONS_PAGE_BANDS;
  const U payload = page_payload_size(page_bands, team);
  const U stride = page_stride_size(page_bands, team);
  const U header_bytes = 4096;
  const U in_pages = expected_page_count(nb, page_bands);
  U cache_pages = cfg.cache_pages;
  U fr_frames = cfg.frontier_frames;
  bool cache_auto = false, frontier_auto = false;
  if (cfg.wave_mode && (!cfg.max_children || cfg.max_children > CONS_LOOKAHEAD_BINS))
   refuse_construction("geometry", "wave max_children out of range");
  if (cfg.wide_lane) {
   const U wide_children = cfg.wave_mode ? cfg.max_children : U(CONS_DIGIT_BUCKETS);
   if (!cfg.frontier_set) {
    fr_frames = wide_construction_frontier_frames(nb, team, wide_children,
     CONS_DEFAULT_FRONTIER_FRAMES, CONS_MAX_FRONTIER_FRAMES);
    frontier_auto = true;
   }
   if (!cfg.cache_set) {
    cache_pages = wide_construction_cache_pages(nb, page_bands, stride,
     CONS_DEFAULT_CACHE_PAGES, CONS_MAX_CACHE_PAGES);
    cache_auto = true;
   }
  }
  const U fr_pages = expected_page_count(fr_frames, page_bands);
  const U in_base = 0;
  const U fr_base = in_pages;
  const U out_base = cons_add(fr_base, fr_pages, "geometry");
  if (!cache_pages || cache_pages > CONS_MAX_CACHE_PAGES)
   refuse_construction("invalid_control", "pages out of range");
  if (!fr_frames || fr_frames > CONS_MAX_FRONTIER_FRAMES)
   refuse_construction("invalid_control", "frontier out of range");
  check_credit(stride, cache_pages, cfg.credit_bytes, cfg.credit_set);
  const U work_req = cons_work_required(team, stride, cfg.wave_mode, fr_frames, cfg.max_children);
  check_work(work_req, cfg.work_credit_bytes, cfg.work_credit_set);
  if (cfg.wide_lane) {
   std::fprintf(stderr,
    "PFP_ROUTE_CONSTRUCTION_POLICY version=%" PRIu64 " wide_lane=1 root_bands=%" PRIu64
    " team=%" PRIu64 " wave_mode=%u max_children=%" PRIu64
    " frontier_source=%s frontier_frames=%" PRIu64
    " page_source=%s cache_pages=%" PRIu64 " page_bytes=%" PRIu64
    " window_credit_bytes=%" PRIu64 " work_required_bytes=%" PRIu64
    " frontier_root_mult=%" PRIu64 " frontier_child_mult=%" PRIu64
    " frontier_team_mult=%" PRIu64 " page_credit_cap_bytes=%" PRIu64 "\n",
    WIDE_LANE_POLICY_VERSION, nb, team, unsigned(cfg.wave_mode),
    cfg.wave_mode ? cfg.max_children : U(CONS_DIGIT_BUCKETS),
    frontier_auto ? "adaptive" : "explicit", fr_frames,
    cache_auto ? "adaptive" : "explicit", cache_pages, stride,
    window_credit_bytes_, work_req, WIDE_FRONTIER_ROOT_MULT,
    WIDE_FRONTIER_CHILD_MULT, WIDE_FRONTIER_TEAM_MULT, WIDE_PAGE_CREDIT_CAP);
  }
  cache_pages_ = cache_pages;
  cache_.reserve(size_t(cache_pages_));
  write_buf_.assign(size_t(stride), 0);
  h_ = ConsHeader{};
  std::memcpy(h_.magic, CONS_MAGIC, 8);
  h_.version = CONS_VERSION; h_.team = team; h_.page_bands = page_bands;
  h_.page_bytes = stride; h_.payload_bytes = payload; h_.header_bytes = header_bytes;
  h_.input_bands = nb; h_.input_pages = in_pages; h_.input_base = in_base;
  h_.frontier_frames = fr_frames; h_.frontier_pages = fr_pages; h_.frontier_base = fr_base;
  h_.frontier_used = 0;
  h_.output_bands = 0; h_.output_pages = 0; h_.output_base = out_base;
  h_.input_digest = 1469598103934665603ULL;
  h_.output_digest = 1469598103934665603ULL;
  h_.wave_mode = cfg.wave_mode ? 1 : 0;
  h_.wave_peak = 0;
  h_.order_head = cfg.wave_mode ? CONS_REF_NONE : 0;
  h_.order_digest = 0;
  h_.max_children = cfg.wave_mode ? cfg.max_children : 0;
  if (cfg.wave_mode && Big(sizeof(ConsPageHeader)) + Big(payload) + Big(CONS_LINK_AREA) > Big(stride)) {
   char b[224]; std::snprintf(b, sizeof b, "info=wave_link_padding payload=%" PRIu64 " stride=%" PRIu64, payload, stride);
   refuse_construction("geometry", b);
  }
  input_bands_ = nb; frontier_used_ = 0; output_bands_ = 0; wave_peak_ = 0;
  input_pages_materialized_ = 0; frontier_pages_materialized_ = 0; output_pages_materialized_ = 0;
  leaf_cursor_ = CONS_REF_NONE;
  // Write input pages in lexical order, one bounded page buffer at a time.
  U in_digest = 1469598103934665603ULL;
  std::vector<char> page(size_t(stride), 0);
  for (U pi = 0; pi < in_pages; ++pi) {
   std::fill(page.begin(), page.end(), 0);
   const U band_lo = cons_mul(pi, page_bands, "input_band_lo");
   const U count = std::min<U>(page_bands, nb - band_lo);
   ConsPageHeader ph{};
   std::memcpy(ph.magic, CONS_PAGE_MAGIC, 8);
   ph.region = CONS_REGION_INPUT; ph.page_index = pi; ph.band_lo = band_lo; ph.band_count = count;
   ph.team = team; ph.payload_bytes = payload; ph.checksum = 0;
   char* payloadp = page.data() + sizeof(ConsPageHeader);
   for (U i = 0; i < count; ++i) {
    const U b = band_lo + i;
    const DirBand d = encode_band(bands[size_t(b)]);
    std::memcpy(payloadp + i * sizeof(DirBand), &d, sizeof d);
    for (U lane = 0; lane < team; ++lane) {
     const DirLayout l = encode_layout(layouts[size_t(b * team + lane)]);
     const U at = record_layout_offset(page_bands, team, i, lane);
     std::memcpy(payloadp + at, &l, sizeof l);
    }
   }
   ph.checksum = cons_page_sum(ph, payloadp, size_t(payload));
   std::memcpy(page.data(), &ph, sizeof ph);
   pwrite_full(fd_, cons_add(header_bytes, cons_mul(pi, stride, "input_page_offset"), "input_page_offset"), page.data(), page.size());
   in_digest = fnv1a(&ph, sizeof ph, in_digest);
   in_digest = fnv1a(payloadp, size_t(payload), in_digest);
   ++st_.pages_written;
   st_.page_write_bytes = cons_add(st_.page_write_bytes, stride, "page_write_bytes");
  }
  input_pages_materialized_ = in_pages;
  h_.input_digest = in_digest;
  write_header_locked();
 }

 explicit PagedConstructionRoute(int fd) : fd_(fd) {}
 public:
 PagedConstructionRoute() = default;
 PagedConstructionRoute(const PagedConstructionRoute&) = delete;
 PagedConstructionRoute& operator=(const PagedConstructionRoute&) = delete;
 ~PagedConstructionRoute() { if (fd_ >= 0) ::close(fd_); }

 static std::unique_ptr<PagedConstructionRoute> create_scratch(const char* path_template,
   const std::vector<Band>& bands, const std::vector<Layout>& layouts, U team, const ConstructionConfig& cfg) {
  std::string name(path_template ? path_template : "");
  if (name.empty() || name.find("XXXXXX") == std::string::npos)
   refuse_construction("invalid_path", "scratch template requires XXXXXX");
  int wfd = ::mkstemp(name.data());
  if (wfd < 0) {
   char b[224]; std::snprintf(b, sizeof b, "template=%s errno=%d", path_template, errno);
   refuse_construction("create", b);
  }
  (void)::fcntl(wfd, F_SETFD, FD_CLOEXEC);
  auto store = std::unique_ptr<PagedConstructionRoute>(new PagedConstructionRoute(wfd));
  store->init_store(wfd, bands, layouts, team, cfg);
  if (::unlink(name.c_str()) != 0) {
   char b[224]; std::snprintf(b, sizeof b, "path=%s errno=%d", name.c_str(), errno);
   refuse_construction("io", b);
  }
  return store;
 }

 static std::unique_ptr<PagedConstructionRoute> create_named(const char* path,
   const std::vector<Band>& bands, const std::vector<Layout>& layouts, U team, const ConstructionConfig& cfg) {
  if (!path || !*path) refuse_construction("invalid_path", "empty path");
  int wfd = ::open(path, O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
  if (wfd < 0) {
   char b[224]; std::snprintf(b, sizeof b, "path=%s errno=%d", path, errno);
   refuse_construction("create", b);
  }
  auto store = std::unique_ptr<PagedConstructionRoute>(new PagedConstructionRoute(wfd));
  store->init_store(wfd, bands, layouts, team, cfg);
  return store;
 }

 static std::unique_ptr<PagedConstructionRoute> open_existing(const char* path, U cache_pages,
   U credit_bytes, U work_credit_bytes) {
  if (!path || !*path) refuse_construction("invalid_path", "empty path");
  int rfd = ::open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
  if (rfd < 0) {
   char b[224]; std::snprintf(b, sizeof b, "path=%s errno=%d", path, errno);
   refuse_construction("open", b);
  }
  auto store = std::unique_ptr<PagedConstructionRoute>(new PagedConstructionRoute(rfd));
  store->fd_ = rfd;
  if (!cache_pages || cache_pages > CONS_MAX_CACHE_PAGES) refuse_construction("invalid_control", "pages out of range");
  store->h_ = store->read_header(rfd);
  const U work_req = cons_work_required(store->h_.team, store->h_.page_bytes,
   store->h_.wave_mode != 0, store->h_.frontier_frames,
   store->h_.wave_mode ? store->h_.max_children : U(CONS_DIGIT_BUCKETS));
  store->check_credit(store->h_.page_bytes, cache_pages, credit_bytes, credit_bytes != 0);
  store->check_work(work_req, work_credit_bytes, work_credit_bytes != 0);
  store->cache_pages_ = cache_pages;
  store->cache_.reserve(size_t(cache_pages));
  store->write_buf_.assign(size_t(store->h_.page_bytes), 0);
  store->input_bands_ = store->h_.input_bands;
  store->frontier_used_ = store->h_.frontier_used;
  store->output_bands_ = store->h_.output_bands;
  store->wave_peak_ = store->h_.wave_peak;
  store->input_pages_materialized_ = store->h_.input_pages;
  store->output_pages_materialized_ = store->h_.output_pages;
  store->frontier_pages_materialized_ = store->h_.wave_mode
   ? 0 : expected_page_count(store->h_.frontier_used, store->h_.page_bands);
  store->leaf_cursor_ = CONS_REF_NONE;
  store->finalized_ = true;
  return store;
 }

 U version() const { return h_.version; }
 U team() const { return h_.team; }
 U page_bands() const { return h_.page_bands; }
 U page_bytes() const { return h_.page_bytes; }
 U payload_bytes() const { return h_.payload_bytes; }
 U cache_pages() const { return cache_pages_; }
 U credit_bytes() const { return credit_bytes_; }
 U window_credit_bytes() const { return window_credit_bytes_; }
 U work_credit_bytes() const { return work_credit_bytes_; }
 U work_required_bytes() const { return work_required_bytes_; }
 U input_bands() const { return input_bands_; }
 U output_bands() const { return output_bands_; }
 U input_pages() const { return h_.input_pages; }
 U frontier_pages() const { return h_.frontier_pages; }
 U output_pages() const { return output_pages_expected(); }
 U frontier_capacity() const { return h_.frontier_frames; }
 U frontier_size() const { return frontier_used_; }
 U input_digest() const { return h_.input_digest; }
 U output_digest() const { return h_.output_digest; }
 U header_bytes() const { return h_.header_bytes; }
 bool wave_mode() const { return h_.wave_mode != 0; }
 U wave_peak() const { return wave_peak_; }
 U order_digest() const { return h_.order_digest; }
 U order_head() const { return h_.order_head; }
 U file_extent_bytes() const { return U(extent_bytes(output_pages_expected())); }
 U touched_pages() const { return input_pages_materialized_ + frontier_pages_materialized_ + output_pages_materialized_; }
 U touched_bytes() const { return cons_add(h_.header_bytes, cons_mul(touched_pages(), h_.page_bytes, "touched_bytes"), "touched_bytes"); }

 void input_group(U b, Band& band_out, Layout* layouts_out) const {
  if (b >= input_bands_) {
   char s[160]; std::snprintf(s, sizeof s, "band=%" PRIu64 " bands=%" PRIu64, b, input_bands_);
   refuse_construction("band_range", s);
  }
  std::lock_guard<std::mutex> lock(mu_);
  const U pi = b / h_.page_bands, within = b % h_.page_bands;
  auto page = const_cast<PagedConstructionRoute*>(this)->get_page_locked(CONS_REGION_INPUT, h_.input_base, pi);
  read_group_locked(*page, within, band_out, layouts_out);
 }
 Band input_band(U b) const {
  if (b >= input_bands_) {
   char s[160]; std::snprintf(s, sizeof s, "band=%" PRIu64 " bands=%" PRIu64, b, input_bands_);
   refuse_construction("band_range", s);
  }
  std::lock_guard<std::mutex> lock(mu_);
  const U pi = b / h_.page_bands, within = b % h_.page_bands;
  auto page = const_cast<PagedConstructionRoute*>(this)->get_page_locked(CONS_REGION_INPUT, h_.input_base, pi);
  DirBand d{}; std::memcpy(&d, page->payload.get() + within * sizeof(DirBand), sizeof d);
  return decode_band(d);
 }
 void output_group(U b, Band& band_out, Layout* layouts_out) const {
  if (b >= output_bands_) {
   char s[160]; std::snprintf(s, sizeof s, "band=%" PRIu64 " bands=%" PRIu64, b, output_bands_);
   refuse_construction("band_range", s);
  }
  std::lock_guard<std::mutex> lock(mu_);
  const U pi = b / h_.page_bands, within = b % h_.page_bands;
  auto page = const_cast<PagedConstructionRoute*>(this)->get_page_locked(CONS_REGION_OUTPUT, h_.output_base, pi);
  read_group_locked(*page, within, band_out, layouts_out);
 }
 Band output_band(U b) const {
  if (b >= output_bands_) {
   char s[160]; std::snprintf(s, sizeof s, "band=%" PRIu64 " bands=%" PRIu64, b, output_bands_);
   refuse_construction("band_range", s);
  }
  std::lock_guard<std::mutex> lock(mu_);
  const U pi = b / h_.page_bands, within = b % h_.page_bands;
  auto page = const_cast<PagedConstructionRoute*>(this)->get_page_locked(CONS_REGION_OUTPUT, h_.output_base, pi);
  DirBand d{}; std::memcpy(&d, page->payload.get() + within * sizeof(DirBand), sizeof d);
  return decode_band(d);
 }
 void copy_output_layouts(U b, Layout* out) const {
  if (b >= output_bands_) {
   char s[160]; std::snprintf(s, sizeof s, "band=%" PRIu64 " bands=%" PRIu64, b, output_bands_);
   refuse_construction("band_range", s);
  }
  std::lock_guard<std::mutex> lock(mu_);
  const U pi = b / h_.page_bands, within = b % h_.page_bands;
  auto page = const_cast<PagedConstructionRoute*>(this)->get_page_locked(CONS_REGION_OUTPUT, h_.output_base, pi);
  for (U lane = 0; lane < h_.team; ++lane) {
   DirLayout l{};
   const U at = record_layout_offset(h_.page_bands, h_.team, within, lane);
   std::memcpy(&l, page->payload.get() + at, sizeof l);
   out[lane] = decode_layout(l);
  }
 }
 void copy_output_page_payload(U pi, char* out) const {
  const U pages = output_pages_expected();
  if (pi >= pages) {
   char s[160]; std::snprintf(s, sizeof s, "page=%" PRIu64 " pages=%" PRIu64, pi, pages);
   refuse_construction("page_range", s);
  }
  std::lock_guard<std::mutex> lock(mu_);
  auto page = const_cast<PagedConstructionRoute*>(this)->get_page_locked(CONS_REGION_OUTPUT, h_.output_base, pi);
  std::memcpy(out, page->payload.get(), size_t(h_.payload_bytes));
 }
 U leaf_link_offset(U within) const { return h_.payload_bytes + within * sizeof(U); }
 U leaf_next_locked(U leaf_id) const {
  if (leaf_id >= output_bands_) {
   char s[160]; std::snprintf(s, sizeof s, "band=%" PRIu64 " bands=%" PRIu64, leaf_id, output_bands_);
   refuse_construction("band_range", s);
  }
  const U pi = leaf_id / h_.page_bands, within = leaf_id % h_.page_bands;
  auto page = const_cast<PagedConstructionRoute*>(this)->get_page_locked(CONS_REGION_OUTPUT, h_.output_base, pi);
  U next = CONS_REF_NONE;
  std::memcpy(&next, page->payload.get() + leaf_link_offset(within), sizeof next);
  return next;
 }
 void leaf_set_next_locked(U leaf_id, U next) {
  if (leaf_id >= output_bands_) {
   char s[160]; std::snprintf(s, sizeof s, "band=%" PRIu64 " bands=%" PRIu64, leaf_id, output_bands_);
   refuse_construction("band_range", s);
  }
  if (next != CONS_REF_NONE && next >= output_bands_ && !cons_is_front_ref(next)) {
   char s[160]; std::snprintf(s, sizeof s, "next=%" PRIu64 " bands=%" PRIu64, next, output_bands_);
   refuse_construction("band_range", s);
  }
  const U pi = leaf_id / h_.page_bands, within = leaf_id % h_.page_bands;
  auto page = get_page_locked(CONS_REGION_OUTPUT, h_.output_base, pi);
  std::memcpy(page->payload.get() + leaf_link_offset(within), &next, sizeof next);
  page->dirty = true;
 }
 void copy_leaf_group_locked(U leaf_id, char* dest_payload, U dest_within) const {
  if (leaf_id >= output_bands_) {
   char s[160]; std::snprintf(s, sizeof s, "band=%" PRIu64 " bands=%" PRIu64, leaf_id, output_bands_);
   refuse_construction("band_range", s);
  }
  const U pi = leaf_id / h_.page_bands, within = leaf_id % h_.page_bands;
  auto page = const_cast<PagedConstructionRoute*>(this)->get_page_locked(CONS_REGION_OUTPUT, h_.output_base, pi);
  const U band_bytes = U(h_.page_bands) * sizeof(DirBand);
  std::memcpy(dest_payload + dest_within * sizeof(DirBand),
   page->payload.get() + within * sizeof(DirBand), sizeof(DirBand));
  for (U lane = 0; lane < h_.team; ++lane) {
   const U src_at = band_bytes + (within * h_.team + lane) * sizeof(DirLayout);
   const U dst_at = band_bytes + (dest_within * h_.team + lane) * sizeof(DirLayout);
   std::memcpy(dest_payload + dst_at, page->payload.get() + src_at, sizeof(DirLayout));
  }
 }
 U append_leaf_group(const Band& b, const Layout* layouts) {
  std::lock_guard<std::mutex> lock(mu_);
  if (!h_.wave_mode) refuse_construction("geometry", "append_leaf_group requires wave mode");
  if (output_bands_ >= CONS_FRONT_BIT) refuse_construction("overflow", "term=leaf_ref");
  const U id = output_bands_;
  const U pi = id / h_.page_bands, within = id % h_.page_bands;
  auto page = get_page_locked(CONS_REGION_OUTPUT, h_.output_base, pi);
  write_group_locked(*page, within, b, layouts);
  const U none = CONS_REF_NONE;
  std::memcpy(page->payload.get() + leaf_link_offset(within), &none, sizeof none);
  output_bands_ = cons_add(output_bands_, U(1), "leaf_bands");
  return id;
 }
 U leaf_next(U leaf_id) const { std::lock_guard<std::mutex> lock(mu_); return leaf_next_locked(leaf_id); }
 void leaf_set_next(U leaf_id, U next) { std::lock_guard<std::mutex> lock(mu_); leaf_set_next_locked(leaf_id, next); }
 void set_order_head(U r) {
  std::lock_guard<std::mutex> lock(mu_);
  if (!h_.wave_mode) refuse_construction("geometry", "order head requires wave mode");
  h_.order_head = r;
 }
 void note_frontier_peak(U live) {
  std::lock_guard<std::mutex> lock(mu_);
  wave_peak_ = std::max(wave_peak_, live);
  st_.frontier_peak_frames = std::max(st_.frontier_peak_frames, live);
 }
 void frontier_slot_write(U slot, const Band& b, const Layout* layouts) {
  std::lock_guard<std::mutex> lock(mu_);
  if (slot >= h_.frontier_frames) {
   char s[160]; std::snprintf(s, sizeof s, "slot=%" PRIu64 " frames=%" PRIu64, slot, h_.frontier_frames);
   refuse_construction("frontier_credit", s);
  }
  const U pi = slot / h_.page_bands, within = slot % h_.page_bands;
  auto page = get_page_locked(CONS_REGION_FRONTIER, h_.frontier_base, pi);
  write_group_locked(*page, within, b, layouts);
 }
 void frontier_slot_read(U slot, Band& b, Layout* layouts) const {
  if (slot >= h_.frontier_frames) {
   char s[160]; std::snprintf(s, sizeof s, "slot=%" PRIu64 " frames=%" PRIu64, slot, h_.frontier_frames);
   refuse_construction("frontier_credit", s);
  }
  const U pi = slot / h_.page_bands, within = slot % h_.page_bands;
  std::lock_guard<std::mutex> lock(mu_);
  auto page = const_cast<PagedConstructionRoute*>(this)->get_page_locked(CONS_REGION_FRONTIER, h_.frontier_base, pi);
  read_group_locked(*page, within, b, layouts);
 }
 void begin_leaf_stream() {
  std::lock_guard<std::mutex> lock(mu_);
  if (!h_.wave_mode) refuse_construction("geometry", "leaf stream requires wave mode");
  leaf_cursor_ = h_.order_head;
 }
 void gather_leaf_page(char* payload, U count) {
  std::lock_guard<std::mutex> lock(mu_);
  U ref = leaf_cursor_;
  for (U i = 0; i < count; ++i) {
   if (ref == CONS_REF_NONE || cons_is_front_ref(ref) || ref >= output_bands_) {
    char s[192]; std::snprintf(s, sizeof s, "slot=%" PRIu64 " bands=%" PRIu64 " count=%" PRIu64, ref, output_bands_, count);
    refuse_construction("geometry", s);
   }
   copy_leaf_group_locked(ref, payload, i);
   ref = leaf_next_locked(ref);
  }
  leaf_cursor_ = ref;
 }
 bool leaf_stream_complete() const { std::lock_guard<std::mutex> lock(mu_); return leaf_cursor_ == CONS_REF_NONE; }
 void append_output_group(const Band& b, const Layout* layouts) {
  std::lock_guard<std::mutex> lock(mu_);
  const U pi = output_bands_ / h_.page_bands, within = output_bands_ % h_.page_bands;
  auto page = get_page_locked(CONS_REGION_OUTPUT, h_.output_base, pi);
  write_group_locked(*page, within, b, layouts);
  output_bands_ = cons_add(output_bands_, U(1), "output_bands");
 }
 void frontier_push_group(const Band& b, const Layout* layouts) {
  std::lock_guard<std::mutex> lock(mu_);
  if (frontier_used_ >= h_.frontier_frames) {
   char s[192]; std::snprintf(s, sizeof s, "required=%" PRIu64 " budget=%" PRIu64,
    cons_add(frontier_used_, U(1), "frontier_required"), h_.frontier_frames);
   refuse_construction("frontier_credit", s);
  }
  const U pi = frontier_used_ / h_.page_bands, within = frontier_used_ % h_.page_bands;
  auto page = get_page_locked(CONS_REGION_FRONTIER, h_.frontier_base, pi);
  write_group_locked(*page, within, b, layouts);
  frontier_used_ = cons_add(frontier_used_, U(1), "frontier_used");
  st_.frontier_peak_frames = std::max(st_.frontier_peak_frames, frontier_used_);
 }
 void frontier_pop_group(Band& b, Layout* layouts) {
  std::lock_guard<std::mutex> lock(mu_);
  if (!frontier_used_) refuse_construction("frontier_credit", "empty frontier pop");
  frontier_used_ -= 1;
  const U pi = frontier_used_ / h_.page_bands, within = frontier_used_ % h_.page_bands;
  auto page = get_page_locked(CONS_REGION_FRONTIER, h_.frontier_base, pi);
  read_group_locked(*page, within, b, layouts);
 }
 PinnedConsPage pin(U region, U page_index) const {
  if (region > CONS_REGION_OUTPUT) refuse_construction("page_range", "region out of range");
  const U base = region == CONS_REGION_INPUT ? h_.input_base
   : region == CONS_REGION_FRONTIER ? h_.frontier_base : h_.output_base;
  const U pages = region == CONS_REGION_INPUT ? h_.input_pages
   : region == CONS_REGION_FRONTIER ? h_.frontier_pages : output_pages_expected();
  if (page_index >= pages) {
   char s[160]; std::snprintf(s, sizeof s, "page=%" PRIu64 " pages=%" PRIu64, page_index, pages);
   refuse_construction("page_range", s);
  }
  std::lock_guard<std::mutex> lock(mu_);
  if (!page_materialized_locked(region, page_index))
   refuse_construction("page_range", "pin on unmaterialized construction page");
  auto page = const_cast<PagedConstructionRoute*>(this)->get_page_locked(region, base, page_index);
  U count = 0; for (const auto& e : cache_) if (e.page.use_count() > 1) ++count;
  st_.pinned_peak_bytes = std::max<U>(st_.pinned_peak_bytes,
   cons_mul(count, h_.page_bytes, "pinned_peak_bytes"));
  return PinnedConsPage{page};
 }

 U check_leaf_order_locked(const ConsHeader& h, U bands) const {
  U ref = h.order_head, count = 0;
  const U base = 1469598103934665603ULL;
  U digest = base;
  while (ref != CONS_REF_NONE) {
   if (cons_is_front_ref(ref)) {
    char s[160]; std::snprintf(s, sizeof s, "ref=%" PRIu64 " bands=%" PRIu64, ref, bands);
    refuse_construction("geometry", s);
   }
   if (ref >= bands) {
    char s[160]; std::snprintf(s, sizeof s, "band=%" PRIu64 " bands=%" PRIu64, ref, bands);
    refuse_construction("band_range", s);
   }
   if (count >= bands) refuse_construction("corrupt", "leaf order cycle or duplicate");
   digest = fnv1a(&ref, sizeof ref, digest);
   ++count;
   ref = leaf_next_locked(ref);
  }
  if (count != bands) {
   char s[160]; std::snprintf(s, sizeof s, "listed=%" PRIu64 " bands=%" PRIu64, count, bands);
   refuse_construction("geometry", s);
  }
  if (!bands) digest = 0;
  if (h.order_digest && h.order_digest != digest) {
   char s[192]; std::snprintf(s, sizeof s, "listed=%" PRIu64 " stored=%016" PRIx64 " computed=%016" PRIx64,
    count, h.order_digest, digest);
   refuse_construction("corrupt", s);
  }
  return digest;
 }
 void finalize_output() {
  std::lock_guard<std::mutex> lock(mu_);
  if (finalized_) refuse_construction("geometry", "duplicate construction finalization");
  flush_all_dirty_locked();
  const U pages = output_pages_expected();
  if (output_bands_ && pages != output_pages_materialized_) {
   char s[192]; std::snprintf(s, sizeof s, "pages=%" PRIu64 " materialized=%" PRIu64, pages, output_pages_materialized_);
   refuse_construction("geometry", s);
  }
  h_.output_bands = output_bands_;
  h_.output_pages = pages;
  h_.frontier_used = frontier_used_;
  if (h_.wave_mode) {
   h_.wave_peak = wave_peak_;
   h_.order_digest = 0;
   h_.order_digest = check_leaf_order_locked(h_, output_bands_);
  }
  h_.output_digest = digest_pages_direct(CONS_REGION_OUTPUT, h_.output_base, pages);
  write_header_locked();
  const Big ext = extent_bytes(pages);
  if (::ftruncate(fd_, off_t(ext)) != 0) {
   char s[160]; std::snprintf(s, sizeof s, "extent=%" PRIu64 " errno=%d", U(ext), errno);
   refuse_construction("io", s);
  }
  finalized_ = true;
 }
 U verify_all() {
  std::lock_guard<std::mutex> lock(mu_);
  ConsHeader check = read_header(fd_);
  validate_header(check);
  const U pages_in = check.input_pages, pages_out = check.output_pages;
  const U in_digest = digest_pages_direct(CONS_REGION_INPUT, check.input_base, pages_in);
  const U out_digest = digest_pages_direct(CONS_REGION_OUTPUT, check.output_base, pages_out);
  if (in_digest != check.input_digest || out_digest != check.output_digest) {
   char s[192]; std::snprintf(s, sizeof s, "input_digest=%016" PRIx64 "/%016" PRIx64 " output_digest=%016" PRIx64 "/%016" PRIx64,
    in_digest, check.input_digest, out_digest, check.output_digest);
   refuse_construction("corrupt", s);
  }
  if (check.wave_mode) (void)check_leaf_order_locked(check, check.output_bands);
  st_.verify_pages = cons_add(st_.verify_pages, cons_add(pages_in, pages_out, "verify_pages"), "verify_pages");
  st_.verify_read_bytes = cons_add(st_.verify_read_bytes,
   cons_mul(cons_add(pages_in, pages_out, "verify_pages"), check.page_bytes, "verify_read_bytes"), "verify_read_bytes");
  return cons_add(pages_in, pages_out, "verify_pages");
 }
 ConstructionStats stats() const {
  std::lock_guard<std::mutex> lock(mu_);
  ConstructionStats s = st_;
  s.max_cached_pages = std::max<U>(s.max_cached_pages, U(cache_.size()));
  s.cached_peak_bytes = std::max<U>(s.cached_peak_bytes,
   cons_mul(U(cache_.size()), h_.page_bytes, "cached_peak_bytes"));
  return s;
 }
};
}
#endif
