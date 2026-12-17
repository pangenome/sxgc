#pragma once
// Private W21 prototype: immutable, file-backed Route job/band/per-stripe
// layout directory with page/superband lookup and a bounded active page window.
//
// Format (one private, unlinked scratch file, one bounded fd):
//   offset 0             DirHeader (versioned, checksummed, 4 KiB padded)
//   header_bytes + i*page_bytes   page i, in lexical band order
// Each page stores PAGE_BANDS fixed DirBand slots followed by
// PAGE_BANDS * team DirLayout slots, band-major then source-stripe.  A page is
// validated (magic, geometry, checksum) whenever it enters the bounded LRU
// page cache; readers never write the file.  Publication writes every page in
// lexical band order and records one deterministic FNV-1a digest over the
// complete page sequence.  Default builds do not compile this header.
#ifdef PFP_PAGED_ROUTE_DIRECTORY
#include <algorithm>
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
using U = route64::U; using Big = route64::Big;

static constexpr char DIR_MAGIC[8] = {'X','R','P','A','G','E','D','1'};
static constexpr char PAGE_MAGIC[8] = {'X','R','P','A','G','E','0','1'};
static constexpr U DIR_VERSION = 1;
static constexpr U PAGE_BANDS = 64;          // one lexical superband page
static constexpr U MAX_CACHE_PAGES = 64;
static constexpr U DEFAULT_CACHE_PAGES = 8;
static constexpr U MAX_PLAN_CACHE_JOBS = 16384;
static constexpr U DEFAULT_PLAN_CACHE_JOBS = 4096;

struct DirHeader {
 char magic[8]; U version, team, bands, page_bands, page_count;
 U page_bytes, payload_bytes, header_bytes, file_bytes, digest, checksum;
};
struct PageHeader {
 char magic[8]; U page_index, band_lo, band_count, team, payload_bytes, checksum;
};
struct DirBand { U lo, hi, d, rows, prefix_at, flags; };
struct DirLayout {
 U count, rows, low_at, high_at, used_high;
 U fmt_l, fmt_low, fmt_high, low_tail, high_tail;
};
static_assert(sizeof(DirHeader) == 96, "paged route directory header layout");
static_assert(sizeof(PageHeader) == 56, "paged route directory page header layout");
static_assert(sizeof(DirBand) == 48, "paged route directory band layout");
static_assert(sizeof(DirLayout) == 80, "paged route directory layout layout");

inline U fnv1a(const void* p, size_t n, U h = 1469598103934665603ULL) {
 const uint8_t* b = static_cast<const uint8_t*>(p);
 for (size_t i = 0; i < n; ++i) { h ^= b[i]; h *= 1099511628211ULL; }
 return h;
}
inline U align_up(U v, U a) { return narrow((Big(v) + a - 1) / a * a); }
inline U page_payload_bytes(U page_bands, U team) {
 return narrow(Big(page_bands) * Big(sizeof(DirBand) + Big(team) * sizeof(DirLayout)));
}
inline U page_stride(U page_bands, U team) {
 return align_up(narrow(Big(sizeof(PageHeader)) + page_payload_bytes(page_bands, team)), 4096);
}
inline DirBand encode_band(const Band& b) {
 need(b.depth <= UINT32_MAX && b.width <= UINT32_MAX, "paged route directory band depth/width overflow");
 DirBand d{}; d.lo = b.lo; d.hi = b.hi; d.d = b.load.d; d.rows = b.load.rows;
 d.prefix_at = b.prefix_at; d.flags = U(b.depth) | (U(b.width) << 32); return d;
}
inline Band decode_band(const DirBand& d) {
 Band b; b.lo = d.lo; b.hi = d.hi; b.load = Load{d.d, d.rows};
 b.depth = unsigned(d.flags & 0xFFFFFFFFu); b.width = unsigned(d.flags >> 32);
 b.prefix_at = d.prefix_at; return b;
}
inline DirLayout encode_layout(const Layout& s) {
 need(s.fmt.l <= 64, "paged route directory layout low-bit width overflow");
 DirLayout d{}; d.count = s.count; d.rows = s.rows; d.low_at = s.low_at; d.high_at = s.high_at;
 d.used_high = s.used_high; d.fmt_l = U(s.fmt.l); d.fmt_low = s.fmt.low; d.fmt_high = s.fmt.high;
 d.low_tail = s.low_tail; d.high_tail = s.high_tail; return d;
}
inline Layout decode_layout(const DirLayout& d) {
 need(d.fmt_l <= 64, "paged route directory layout low-bit width overflow");
 Layout s; s.count = d.count; s.rows = d.rows; s.low_at = d.low_at; s.high_at = d.high_at;
 s.used_high = d.used_high; s.fmt.l = unsigned(d.fmt_l); s.fmt.low = d.fmt_low;
 s.fmt.high = d.fmt_high; s.low_tail = d.low_tail; s.high_tail = d.high_tail; return s;
}
inline U header_sum(const DirHeader& h) { DirHeader c = h; c.checksum = 0; return fnv1a(&c, sizeof c); }
inline U page_sum(const PageHeader& p, const void* payload, size_t n) {
 PageHeader c = p; c.checksum = 0; U h = fnv1a(&c, sizeof c); return fnv1a(payload, n, h);
}

[[noreturn]] inline void refuse_directory(const char* kind, const char* detail) {
 std::fprintf(stderr, "PFP_ROUTE_DIRECTORY_REFUSED kind=%s %s\n", kind, detail);
 rawview::refuse("paged route directory refused");
}

struct DirectoryConfig {
 U page_bands = PAGE_BANDS;
 U cache_pages = DEFAULT_CACHE_PAGES;
 U credit_bytes = 0;
 bool credit_set = false;
 U plan_cache_jobs = DEFAULT_PLAN_CACHE_JOBS;
 bool plan_cache_set = false;
};
inline bool parse_control_u(const char* kind, const char* s, U& out, U maxv) {
 if (!s || !*s) refuse_directory("invalid_control", "empty private control");
 U x = 0;
 for (const char* p = s; *p; ++p) {
  if (*p < '0' || *p > '9') {
   char b[256]; std::snprintf(b, sizeof b, "control=%s value=%s max=%" PRIu64, kind, s, maxv);
   refuse_directory("invalid_control", b);
  }
  const U d = U(*p - '0');
  if (x > (UINT64_MAX - d) / 10) {
   char b[256]; std::snprintf(b, sizeof b, "control=%s value=%s max=%" PRIu64, kind, s, maxv);
   refuse_directory("invalid_control", b);
  }
  x = x * 10 + d;
 }
 if (!x || x > maxv) {
  char b[256]; std::snprintf(b, sizeof b, "control=%s value=%s max=%" PRIu64, kind, s, maxv);
  refuse_directory("invalid_control", b);
 }
 out = x; return true;
}
inline bool paged_route_directory_enabled() {
 const char* s = std::getenv("PFP_PAGED_ROUTE_DIRECTORY");
 if (!s || !*s || !std::strcmp(s, "0")) return false;
 if (std::strcmp(s, "1")) {
  char b[160]; std::snprintf(b, sizeof b, "gate=PFP_PAGED_ROUTE_DIRECTORY value=%s expected=1", s);
  refuse_directory("invalid_control", b);
 }
 return true;
}
inline DirectoryConfig directory_config() {
 DirectoryConfig c;
 if (const char* s = std::getenv("PFP_ROUTE_DIRECTORY_PAGES"))
  parse_control_u("pages", s, c.cache_pages, MAX_CACHE_PAGES);
 if (const char* s = std::getenv("PFP_ROUTE_DIRECTORY_CREDIT")) {
  parse_control_u("credit", s, c.credit_bytes, UINT64_MAX); c.credit_set = true;
 }
 if (const char* s = std::getenv("PFP_ROUTE_DIRECTORY_PLAN_CACHE")) {
  parse_control_u("plan_cache", s, c.plan_cache_jobs, MAX_PLAN_CACHE_JOBS);
  c.plan_cache_set = true;
 }
 return c;
}

// One loaded page. The payload is fixed-size: page_bands DirBand slots then
// page_bands*team DirLayout slots, in band-major lexical order.
struct DirPage {
 PageHeader head{};
 std::unique_ptr<char[]> payload;
 U used_bytes = 0;
 DirBand band_record(U within) const {
  DirBand d{}; std::memcpy(&d, payload.get() + within * sizeof(DirBand), sizeof d); return d;
 }
 DirLayout layout_record(U within, U lane, U page_bands, U team) const {
  const U base = page_bands * U(sizeof(DirBand));
  const U at = base + (within * team + lane) * U(sizeof(DirLayout));
  DirLayout d{}; std::memcpy(&d, payload.get() + at, sizeof d); return d;
 }
};

struct PinnedBand {
 std::shared_ptr<const DirPage> page;
 U within = 0, page_bands = 0, team = 0;
 Band band() const { return decode_band(page->band_record(within)); }
 Layout layout(int lane) const {
  need(lane >= 0 && U(lane) < team, "paged route directory lane bounds");
  return decode_layout(page->layout_record(within, U(lane), page_bands, team));
 }
};

struct DirectoryStats {
 U lookups = 0, page_hits = 0, page_loads = 0, evictions = 0;
 U page_read_bytes = 0, max_cached_pages = 0, pinned_peak_bytes = 0;
 U verify_pages = 0, verify_read_bytes = 0;
};

class PagedRouteDirectory {
 public:
 static constexpr U FDS_USED = 1, FDS_PEAK = 2;
 private:
 int fd_ = -1;
 DirHeader h_{};
 U cache_pages_ = 0, credit_bytes_ = 0, plan_cache_jobs_ = 0;
 mutable std::mutex mu_;
 mutable U tick_ = 0;
 struct Entry { std::shared_ptr<const DirPage> page; U used = 0; };
 mutable std::vector<Entry> cache_;
 mutable DirectoryStats st_{};

 static void pread_full(int fd, U at, void* buf, size_t n) {
  char* p = static_cast<char*>(buf); size_t done = 0;
  while (done < n) {
   ssize_t z = ::pread(fd, p + done, n - done, off_t(at + done));
   if (z < 0 && errno == EINTR) continue;
   if (z <= 0) {
    char b[256];
    std::snprintf(b, sizeof b, "offset=%" PRIu64 " requested=%zu read=%zu errno=%d", at, n, done, errno);
    refuse_directory("truncated", b);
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
    char b[256];
    std::snprintf(b, sizeof b, "offset=%" PRIu64 " requested=%zu wrote=%zu errno=%d", at, n, done, errno);
    refuse_directory("short_write", b);
   }
   done += size_t(z);
  }
 }
 static U expected_page_count(U bands, U page_bands) {
  return bands ? narrow((Big(bands) + page_bands - 1) / page_bands) : 0;
 }
 static void validate_header(const DirHeader& h) {
  if (std::memcmp(h.magic, DIR_MAGIC, 8) != 0) {
   char b[160]; std::snprintf(b, sizeof b, "magic=%.8s expected=%.8s", h.magic, DIR_MAGIC);
   refuse_directory("magic", b);
  }
  if (h.version != DIR_VERSION) {
   char b[160]; std::snprintf(b, sizeof b, "found=%" PRIu64 " expected=%" PRIu64, h.version, DIR_VERSION);
   refuse_directory("version", b);
  }
  if (header_sum(h) != h.checksum) refuse_directory("corrupt", "header checksum mismatch");
  if (!h.team || !h.page_bands) refuse_directory("corrupt", "zero team/page_bands");
  const U pay = page_payload_bytes(h.page_bands, h.team);
  const U stride = page_stride(h.page_bands, h.team);
  const U pages = expected_page_count(h.bands, h.page_bands);
  if (h.payload_bytes != pay || h.page_bytes != stride || h.page_count != pages ||
      h.header_bytes < sizeof(DirHeader) || h.header_bytes > (1u << 20) ||
      h.file_bytes != narrow(Big(h.header_bytes) + Big(pages) * stride)) {
   char b[256];
   std::snprintf(b, sizeof b, "info=header_geometry bands=%" PRIu64 " team=%" PRIu64 " pages=%" PRIu64 " payload=%" PRIu64 " stride=%" PRIu64 " file=%" PRIu64,
    h.bands, h.team, h.page_count, h.payload_bytes, h.page_bytes, h.file_bytes);
   refuse_directory("geometry", b);
  }
 }
 static DirHeader read_header(int fd) {
  DirHeader h{};
  if (::pread(fd, &h, sizeof h, 0) != ssize_t(sizeof h)) refuse_directory("truncated", "short header read");
  validate_header(h);
  struct stat st{};
  if (::fstat(fd, &st) != 0 || st.st_size < 0) refuse_directory("io", "fstat failed");
  if (U(st.st_size) != h.file_bytes) {
   char b[192]; std::snprintf(b, sizeof b, "size=%" PRIu64 " expected=%" PRIu64, U(st.st_size), h.file_bytes);
   refuse_directory("truncated", b);
  }
  return h;
 }
 static void check_credit(U page_bytes, U cache_pages, U credit_bytes) {
  const U required = narrow(Big(page_bytes) * cache_pages);
  if (credit_bytes < required) {
   char b[256];
   std::snprintf(b, sizeof b, "required=%" PRIu64 " budget=%" PRIu64 " page_bytes=%" PRIu64 " pages=%" PRIu64,
    required, credit_bytes, page_bytes, cache_pages);
   refuse_directory("directory_credit", b);
  }
 }
 void validate_page(const DirPage& p, U expect_index) const {
  const PageHeader& ph = p.head;
  if (std::memcmp(ph.magic, PAGE_MAGIC, 8) != 0) {
   char b[160]; std::snprintf(b, sizeof b, "page=%" PRIu64 " magic=%.8s expected=%.8s", expect_index, ph.magic, PAGE_MAGIC);
   refuse_directory("corrupt", b);
  }
  const U expect_lo = expect_index * h_.page_bands;
  const U expect_count = std::min<U>(h_.page_bands, h_.bands - expect_lo);
  if (ph.page_index != expect_index || ph.band_lo != expect_lo || ph.band_count != expect_count ||
      ph.team != h_.team || ph.payload_bytes != h_.payload_bytes) {
   char b[256];
   std::snprintf(b, sizeof b, "page=%" PRIu64 " index=%" PRIu64 " band_lo=%" PRIu64 " band_count=%" PRIu64 " team=%" PRIu64 " expected_lo=%" PRIu64 " expected_count=%" PRIu64 " expected_team=%" PRIu64,
    expect_index, ph.page_index, ph.band_lo, ph.band_count, ph.team, expect_lo, expect_count, h_.team);
   refuse_directory("geometry", b);
  }
  if (page_sum(ph, p.payload.get(), size_t(h_.payload_bytes)) != ph.checksum) {
   char b[160]; std::snprintf(b, sizeof b, "page=%" PRIu64 " checksum mismatch", expect_index);
   refuse_directory("corrupt", b);
  }
 }
 std::shared_ptr<const DirPage> load_page_locked(U pi) const {
  if (pi >= h_.page_count) {
   char b[160]; std::snprintf(b, sizeof b, "page=%" PRIu64 " pages=%" PRIu64, pi, h_.page_count);
   refuse_directory("page_range", b);
  }
  if (cache_.size() >= cache_pages_) {
   size_t victim = cache_.size(); U oldest = UINT64_MAX;
   for (size_t i = 0; i < cache_.size(); ++i)
    if (cache_[i].page.use_count() == 1 && cache_[i].used < oldest) { oldest = cache_[i].used; victim = i; }
   if (victim == cache_.size()) {
    char b[192];
    std::snprintf(b, sizeof b, "required=%" PRIu64 " budget=%" PRIu64 " all_pages_pinned=%zu",
     cache_pages_ + 1, cache_pages_, cache_.size());
    refuse_directory("page_credit", b);
   }
   cache_.erase(cache_.begin() + std::ptrdiff_t(victim));
   ++st_.evictions;
  }
  auto p = std::make_shared<DirPage>();
  p->used_bytes = h_.page_bytes;
  p->payload = std::unique_ptr<char[]>(new char[size_t(h_.payload_bytes)]);
  std::vector<char> head(size_t(sizeof(PageHeader)));
  pread_full(fd_, h_.header_bytes + pi * h_.page_bytes, head.data(), head.size());
  std::memcpy(&p->head, head.data(), sizeof(PageHeader));
  pread_full(fd_, h_.header_bytes + pi * h_.page_bytes + sizeof(PageHeader),
             p->payload.get(), size_t(h_.payload_bytes));
  validate_page(*p, pi);
  st_.page_loads += 1;
  st_.page_read_bytes += h_.page_bytes;
  cache_.push_back(Entry{p, ++tick_});
  st_.max_cached_pages = std::max<U>(st_.max_cached_pages, U(cache_.size()));
  st_.pinned_peak_bytes = std::max<U>(st_.pinned_peak_bytes, narrow(Big(cache_.size()) * h_.page_bytes));
  return p;
 }

 public:
 PagedRouteDirectory() = default;
 PagedRouteDirectory(const PagedRouteDirectory&) = delete;
 PagedRouteDirectory& operator=(const PagedRouteDirectory&) = delete;
 ~PagedRouteDirectory() { if (fd_ >= 0) ::close(fd_); }

 static std::unique_ptr<PagedRouteDirectory> open_existing(const char* path, U cache_pages,
                                                           U credit_bytes, U plan_cache_jobs) {
  if (!path || !*path) refuse_directory("invalid_path", "empty path");
  int rfd = ::open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
  if (rfd < 0) {
   char b[256]; std::snprintf(b, sizeof b, "path=%s errno=%d", path, errno);
   refuse_directory("open", b);
  }
  auto dir = std::unique_ptr<PagedRouteDirectory>(new PagedRouteDirectory());
  dir->fd_ = rfd;
  dir->h_ = read_header(rfd);
  if (!cache_pages || cache_pages > MAX_CACHE_PAGES) refuse_directory("invalid_control", "cache_pages out of range");
  if (!plan_cache_jobs || plan_cache_jobs > MAX_PLAN_CACHE_JOBS) refuse_directory("invalid_control", "plan_cache out of range");
  const U required_credit = narrow(Big(dir->h_.page_bytes) * cache_pages);
  const U credit = credit_bytes ? credit_bytes : required_credit;
  check_credit(dir->h_.page_bytes, cache_pages, credit);
  dir->cache_pages_ = cache_pages;
  dir->credit_bytes_ = credit;
  dir->plan_cache_jobs_ = plan_cache_jobs;
  dir->cache_.reserve(size_t(cache_pages));
  return dir;
 }

 // Write a complete directory at a named path (tests and retained evidence)
 // and reopen it read-only. The file is not unlinked.
 static std::unique_ptr<PagedRouteDirectory> create_named(const char* path, const std::vector<Band>& bands,
                                                          const std::vector<Layout>& layouts, U team,
                                                          U cache_pages, U credit_bytes, U plan_cache_jobs) {
  int wfd = ::open(path, O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
  if (wfd < 0) {
   char b[256]; std::snprintf(b, sizeof b, "path=%s errno=%d", path, errno);
   refuse_directory("create", b);
  }
  write_directory(wfd, bands, layouts, team, cache_pages, credit_bytes);
  if (::close(wfd) != 0) refuse_directory("io", "close writer failed");
  return open_existing(path, cache_pages, credit_bytes ? credit_bytes : 0, plan_cache_jobs);
 }

 // Create, write, reopen read-only and immediately unlink a private scratch
 // file named from a mkstemp template such as "<dir>/.route-dir-XXXXXX".
 static std::unique_ptr<PagedRouteDirectory> create_scratch(const char* path_template,
                                                             const std::vector<Band>& bands,
                                                             const std::vector<Layout>& layouts, U team,
                                                             U cache_pages, U credit_bytes, U plan_cache_jobs) {
  std::string name(path_template ? path_template : "");
  if (name.empty() || name.find("XXXXXX") == std::string::npos)
   refuse_directory("invalid_path", "scratch template requires XXXXXX");
  int wfd = ::mkstemp(name.data());
  if (wfd < 0) {
   char b[256]; std::snprintf(b, sizeof b, "template=%s errno=%d", path_template, errno);
   refuse_directory("create", b);
  }
  (void)::fcntl(wfd, F_SETFD, FD_CLOEXEC);
  write_directory(wfd, bands, layouts, team, cache_pages, credit_bytes);
  int rfd = ::open(name.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
  if (rfd < 0) {
   const int e = errno; ::close(wfd); (void)::unlink(name.c_str());
   char b[256]; std::snprintf(b, sizeof b, "template=%s errno=%d", name.c_str(), e);
   refuse_directory("open", b);
  }
  if (::close(wfd) != 0) { ::close(rfd); (void)::unlink(name.c_str()); refuse_directory("io", "close writer failed"); }
  if (::unlink(name.c_str()) != 0) { ::close(rfd); refuse_directory("io", "unlink private directory failed"); }
  auto dir = std::unique_ptr<PagedRouteDirectory>(new PagedRouteDirectory());
  dir->fd_ = rfd;
  dir->h_ = read_header(rfd);
  if (!cache_pages || cache_pages > MAX_CACHE_PAGES) refuse_directory("invalid_control", "cache_pages out of range");
  if (!plan_cache_jobs || plan_cache_jobs > MAX_PLAN_CACHE_JOBS) refuse_directory("invalid_control", "plan_cache out of range");
  const U required_credit = narrow(Big(dir->h_.page_bytes) * cache_pages);
  const U credit = credit_bytes ? credit_bytes : required_credit;
  check_credit(dir->h_.page_bytes, cache_pages, credit);
  dir->cache_pages_ = cache_pages; dir->credit_bytes_ = credit; dir->plan_cache_jobs_ = plan_cache_jobs;
  dir->cache_.reserve(size_t(cache_pages));
  return dir;
 }

 template<class Fill>
 static void write_directory_pages(int fd, U nb, U team, U cache_pages, U credit_bytes, Fill fill) {
  need(team && team <= UINT32_MAX, "paged route directory team bounds");
  const U payload = page_payload_bytes(PAGE_BANDS, team);
  const U stride = page_stride(PAGE_BANDS, team);
  const U pages = expected_page_count(nb, PAGE_BANDS);
  const U header_bytes = 4096;
  const U file_bytes = narrow(Big(header_bytes) + Big(pages) * stride);
  const U required_credit = narrow(Big(stride) * cache_pages);
  const U credit = credit_bytes ? credit_bytes : required_credit;
  check_credit(stride, cache_pages, credit);
  if (::ftruncate(fd, off_t(file_bytes)) != 0) refuse_directory("io", "ftruncate failed");
  std::vector<char> buf(size_t(stride), 0);
  U digest = 1469598103934665603ULL;
  for (U pi = 0; pi < pages; ++pi) {
   std::fill(buf.begin(), buf.end(), 0);
   const U band_lo = pi * PAGE_BANDS;
   const U count = std::min<U>(PAGE_BANDS, nb - band_lo);
   PageHeader ph{};
   std::memcpy(ph.magic, PAGE_MAGIC, 8);
   ph.page_index = pi; ph.band_lo = band_lo; ph.band_count = count; ph.team = team;
   ph.payload_bytes = payload; ph.checksum = 0;
   char* payloadp = buf.data() + sizeof(PageHeader);
   fill(pi, payloadp, count);
   ph.checksum = page_sum(ph, payloadp, size_t(payload));
   std::memcpy(buf.data(), &ph, sizeof ph);
   pwrite_full(fd, header_bytes + pi * stride, buf.data(), size_t(stride));
   digest = fnv1a(&ph, sizeof ph, digest);
   digest = fnv1a(payloadp, size_t(payload), digest);
  }
  DirHeader h{};
  std::memcpy(h.magic, DIR_MAGIC, 8);
  h.version = DIR_VERSION; h.team = team; h.bands = nb; h.page_bands = PAGE_BANDS;
  h.page_count = pages; h.page_bytes = stride; h.payload_bytes = payload;
  h.header_bytes = header_bytes; h.file_bytes = file_bytes; h.digest = digest; h.checksum = 0;
  h.checksum = header_sum(h);
  std::vector<char> hbuf(size_t(header_bytes), 0);
  std::memcpy(hbuf.data(), &h, sizeof h);
  pwrite_full(fd, 0, hbuf.data(), hbuf.size());
 }

 static void write_directory(int fd, const std::vector<Band>& bands, const std::vector<Layout>& layouts,
                             U team, U cache_pages, U credit_bytes) {
  need(team && team <= UINT32_MAX, "paged route directory team bounds");
  need(layouts.size() == bands.size() * team, "paged route directory band/layout coverage");
  const U nb = U(bands.size());
  write_directory_pages(fd, nb, team, cache_pages, credit_bytes,
   [&](U pi, char* payloadp, U count) {
    const U band_lo = pi * PAGE_BANDS;
    for (U i = 0; i < count; ++i) {
     const U b = band_lo + i;
     const DirBand d = encode_band(bands[size_t(b)]);
     std::memcpy(payloadp + i * sizeof(DirBand), &d, sizeof d);
     for (U lane = 0; lane < team; ++lane) {
      const DirLayout l = encode_layout(layouts[size_t(b * team + lane)]);
      const U at = PAGE_BANDS * U(sizeof(DirBand)) + (i * team + lane) * U(sizeof(DirLayout));
      std::memcpy(payloadp + at, &l, sizeof l);
     }
    }
   });
 }

 // Publish a W21 directory from a page-backed construction source. The
 // callback fills one page payload in the exact W21 lexical band-major layout;
 // the page-payload bytes and the digest are identical to write_directory()
 // over the same bands and layouts.
 template<class Fill>
 static std::unique_ptr<PagedRouteDirectory> create_scratch_stream(const char* path_template,
   U nb, U team, U cache_pages, U credit_bytes, U plan_cache_jobs, Fill fill) {
  std::string name(path_template ? path_template : "");
  if (name.empty() || name.find("XXXXXX") == std::string::npos)
   refuse_directory("invalid_path", "scratch template requires XXXXXX");
  int wfd = ::mkstemp(name.data());
  if (wfd < 0) {
   char b[256]; std::snprintf(b, sizeof b, "template=%s errno=%d", path_template, errno);
   refuse_directory("create", b);
  }
  (void)::fcntl(wfd, F_SETFD, FD_CLOEXEC);
  write_directory_pages(wfd, nb, team, cache_pages, credit_bytes, fill);
  int rfd = ::open(name.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
  if (rfd < 0) {
   const int e = errno; ::close(wfd); (void)::unlink(name.c_str());
   char b[256]; std::snprintf(b, sizeof b, "template=%s errno=%d", name.c_str(), e);
   refuse_directory("open", b);
  }
  if (::close(wfd) != 0) { ::close(rfd); (void)::unlink(name.c_str()); refuse_directory("io", "close writer failed"); }
  if (::unlink(name.c_str()) != 0) { ::close(rfd); refuse_directory("io", "unlink private directory failed"); }
  auto dir = std::unique_ptr<PagedRouteDirectory>(new PagedRouteDirectory());
  dir->fd_ = rfd;
  dir->h_ = read_header(rfd);
  if (!cache_pages || cache_pages > MAX_CACHE_PAGES) refuse_directory("invalid_control", "cache_pages out of range");
  if (!plan_cache_jobs || plan_cache_jobs > MAX_PLAN_CACHE_JOBS) refuse_directory("invalid_control", "plan_cache out of range");
  const U required_credit = narrow(Big(dir->h_.page_bytes) * cache_pages);
  const U credit = credit_bytes ? credit_bytes : required_credit;
  check_credit(dir->h_.page_bytes, cache_pages, credit);
  dir->cache_pages_ = cache_pages; dir->credit_bytes_ = credit; dir->plan_cache_jobs_ = plan_cache_jobs;
  dir->cache_.reserve(size_t(cache_pages));
  return dir;
 }

 U version() const { return h_.version; }
 U bands() const { return h_.bands; }
 U team() const { return h_.team; }
 U page_bands() const { return h_.page_bands; }
 U page_count() const { return h_.page_count; }
 U page_bytes() const { return h_.page_bytes; }
 U payload_bytes() const { return h_.payload_bytes; }
 U header_bytes() const { return h_.header_bytes; }
 U file_bytes() const { return h_.file_bytes; }
 U digest() const { return h_.digest; }
 U cache_pages() const { return cache_pages_; }
 U credit_bytes() const { return credit_bytes_; }
 U plan_cache_jobs() const { return plan_cache_jobs_; }
 U fd() const { return U(fd_); }
 bool owns_fd(U f) const { return fd_ >= 0 && U(fd_) == f; }

 std::shared_ptr<const DirPage> get_page_locked(U pi) const {
  for (auto& e : cache_) {
   if (e.page->head.page_index == pi) {
    e.used = ++tick_; ++st_.page_hits; return e.page;
   }
  }
  return load_page_locked(pi);
 }
 void check_band(U b) const {
  if (b >= h_.bands) {
   char s[160]; std::snprintf(s, sizeof s, "band=%" PRIu64 " bands=%" PRIu64, b, h_.bands);
   refuse_directory("band_range", s);
  }
 }
 PinnedBand pin(U b) const {
  check_band(b);
  std::lock_guard<std::mutex> lock(mu_);
  ++st_.lookups;
  auto page = get_page_locked(b / h_.page_bands);
  PinnedBand out; out.page = std::move(page); out.within = b % h_.page_bands;
  out.page_bands = h_.page_bands; out.team = h_.team; return out;
 }
 // Internal Route/planner reads copy records under the cache lock and never
 // expose a pinned page, so concurrent lanes share the bounded LRU window
 // without pinning distinct pages simultaneously (explicit pin() callers can
 // still exhaust the window and receive a named page_credit refusal).
 Band band(U b) const {
  check_band(b);
  std::lock_guard<std::mutex> lock(mu_);
  ++st_.lookups;
  auto page = get_page_locked(b / h_.page_bands);
  const U within = b % h_.page_bands;
  return decode_band(page->band_record(within));
 }
 Layout layout(U b, int lane) const {
  check_band(b);
  if (lane < 0 || U(lane) >= h_.team) refuse_directory("lane_range", "layout lane outside team");
  std::lock_guard<std::mutex> lock(mu_);
  ++st_.lookups;
  auto page = get_page_locked(b / h_.page_bands);
  const U within = b % h_.page_bands;
  return decode_layout(page->layout_record(within, U(lane), h_.page_bands, h_.team));
 }
 void copy_layouts(U b, Layout* out) const {
  check_band(b);
  std::lock_guard<std::mutex> lock(mu_);
  ++st_.lookups;
  auto page = get_page_locked(b / h_.page_bands);
  const U within = b % h_.page_bands;
  for (U lane = 0; lane < h_.team; ++lane)
   out[lane] = decode_layout(page->layout_record(within, lane, h_.page_bands, h_.team));
 }
 // Read and validate every page directly (no cache mutation), recomputing the
 // independent lexical page-sequence digest.
 U verify_all() const {
  std::vector<char> buf(size_t(h_.payload_bytes));
  DirPage p; p.payload = std::unique_ptr<char[]>(new char[size_t(h_.payload_bytes)]);
  U digest = 1469598103934665603ULL;
  U pages = 0;
  for (U pi = 0; pi < h_.page_count; ++pi) {
   pread_full(fd_, h_.header_bytes + pi * h_.page_bytes, &p.head, sizeof p.head);
   pread_full(fd_, h_.header_bytes + pi * h_.page_bytes + sizeof(PageHeader), p.payload.get(), size_t(h_.payload_bytes));
   validate_page(p, pi);
   digest = fnv1a(&p.head, sizeof p.head, digest);
   digest = fnv1a(p.payload.get(), size_t(h_.payload_bytes), digest);
   ++pages;
  }
  if (digest != h_.digest) {
   char s[160]; std::snprintf(s, sizeof s, "digest=%016" PRIx64 " expected=%016" PRIx64, digest, h_.digest);
   refuse_directory("corrupt", s);
  }
  std::lock_guard<std::mutex> lock(mu_);
  st_.verify_pages += pages;
  st_.verify_read_bytes += narrow(Big(pages) * h_.page_bytes);
  return pages;
 }
 DirectoryStats stats() const {
  std::lock_guard<std::mutex> lock(mu_);
  DirectoryStats s = st_;
  s.max_cached_pages = std::max<U>(s.max_cached_pages, U(cache_.size()));
  s.pinned_peak_bytes = std::max<U>(s.pinned_peak_bytes, narrow(Big(cache_.size()) * h_.page_bytes));
  return s;
 }
};

// Bounded-window RowsFloor capacity credits (W22). When the immutable
// directory and one shared plan are active the flat Band/Layout vectors have
// been released; the floor charges the declared bounded directory page window
// plus explicit shared-plan cache/tail credits instead. Every term is checked
// 128-bit arithmetic; an overflowing term or a declared directory credit above
// the bounded window refuses explicitly as kind=capacity_credit.
struct CapacityCredits {
 U directory_window = 0, shared_plan_cache = 0, shared_plan_tail = 0, total = 0;
};
inline U capacity_credit_mul(U a, U b, const char* term) {
 const Big p = Big(a) * Big(b);
 if (p > Big(UINT64_MAX)) {
  char s[192]; std::snprintf(s, sizeof s, "term=%s a=%" PRIu64 " b=%" PRIu64, term, a, b);
  refuse_directory("capacity_credit", s);
 }
 return U(p);
}
inline U capacity_credit_add(U a, U b, const char* term) {
 if (a > UINT64_MAX - b) {
  char s[192]; std::snprintf(s, sizeof s, "term=%s a=%" PRIu64 " b=%" PRIu64, term, a, b);
  refuse_directory("capacity_credit", s);
 }
 return a + b;
}
inline CapacityCredits bounded_capacity_credits(const PagedRouteDirectory& d,
                                                U plan_job_bytes, U tail_record_bytes) {
 const U required = capacity_credit_mul(d.page_bytes(), d.cache_pages(), "directory_window");
 if (d.credit_bytes() < required) {
  char s[224]; std::snprintf(s, sizeof s, "term=directory_window declared=%" PRIu64 " required=%" PRIu64,
                             d.credit_bytes(), required);
  refuse_directory("directory_credit", s);
 }
 if (d.credit_bytes() > required) {
  char s[224]; std::snprintf(s, sizeof s, "term=directory_window over_credit=1 declared=%" PRIu64 " bounded=%" PRIu64,
                             d.credit_bytes(), required);
  refuse_directory("capacity_credit", s);
 }
 if (!plan_job_bytes || !tail_record_bytes) refuse_directory("capacity_credit", "term=shared_plan zero_record_bytes");
 const U pages = d.page_count() < d.cache_pages() ? d.page_count() : d.cache_pages();
 CapacityCredits c;
 c.directory_window = capacity_credit_mul(pages, d.page_bytes(), "directory_window_charged");
 c.shared_plan_cache = capacity_credit_mul(d.plan_cache_jobs(), plan_job_bytes, "shared_plan_cache");
 c.shared_plan_tail = capacity_credit_mul(U(1), tail_record_bytes, "shared_plan_tail");
 c.total = capacity_credit_add(capacity_credit_add(c.directory_window, c.shared_plan_cache, "bounded_total"),
                               c.shared_plan_tail, "bounded_total");
 return c;
}
}
#endif
