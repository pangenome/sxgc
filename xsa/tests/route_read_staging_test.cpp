// W48 Route occupancy staging unit test.
//
// Compile with -DPFP_PARALLEL_ROUTE_REFINE -DPFP_PAGED_ROUTE_DIRECTORY
// -DPFP_WIDE_LANE_ACCOUNTING -fopenmp and the worktree runtime.
//
// Pins the exact read-staging equivalence used by the parallel/lookahead Route
// encode phase: copying a Layout's exact EF ranges (low main/tail, high
// main/tail) into a packed memory buffer and decoding from memory must yield
// the same token sequence as decoding that Layout from the scratch payload fd.
// Also checks the staged-word count and the append-only event heuristic that
// bounds the undeclared state an encode batch may hold, and exercises the
// empty-layout and tail-fragment shapes.
#include "rolling/finite_route64.hpp"
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <string>
#include <unistd.h>
#include <vector>
using namespace route64;
using rawview::Stop;
using rawview::U;

static int failures = 0;
static void check(bool ok, const char* what) {
 if (!ok) { std::fprintf(stderr, "ROUTE_STAGING_TEST_FAIL %s\n", what); ++failures; }
}

static std::vector<U> gen_tokens(U universe, U count, U seed) {
 std::vector<U> t(static_cast<size_t>(count));
 if (!count) return t;
 if (count > universe) count = universe;
 t.resize(static_cast<size_t>(count));
 U x = seed % (universe / (count + 1) + 1);
 for (U i = 0; i < count; ++i) {
  const U gap = 1 + ((seed * 131 + i * 17) % std::max<U>(1, universe / (count + 1)));
  x = (i == 0) ? std::min<U>(x, universe - 1) : std::min<U>(x + gap, universe - 1);
  if (i && x <= t[static_cast<size_t>(i - 1)]) x = t[static_cast<size_t>(i - 1)] + 1;
  if (x >= universe) return {};
  t[static_cast<size_t>(i)] = x;
 }
 return t;
}

template <unsigned N>
static void roundtrip(const char* label, const std::vector<U>& toks, U universe, bool tail_fragments) {
 const char* path = "/tmp/w48-route-staging.bin";
 const char* fpath = "/tmp/w48-route-staging-frag.bin";
 const int fd = ::open(path, O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
 check(fd >= 0, "open payload");
 if (fd < 0) return;
 Layout s;
 s.count = U(toks.size());
 s.place(4096, universe);
 s.low_tail = UINT64_MAX;
 s.high_tail = UINT64_MAX;
 const Stop stop{nullptr, 0};
 PostingEncoder<N> enc;
 for (U x : toks) enc.put(fd, s, universe, x, stop);
 enc.finish(fd, s);
 check(s.used_high <= s.fmt.high, "layout extents");
 std::vector<U> from_fd;
 decode(fd, s, universe, stop, [&](U rel) { from_fd.push_back(rel); });
 check(from_fd == toks, label);

 // Stage the exact ranges into a packed memory buffer and decode from memory.
 U roff[4], rw[4];
 const int rn = layout_read_ranges(s, roff, rw);
 U total = 0;
 for (int i = 0; i < rn; ++i) total += rw[i];
 check(total == layout_read_words(s), "staged word count");
 check(total == s.fmt.low + s.used_high, "staged words equal low+used_high");
 std::vector<U> arena(static_cast<size_t>(total));
 U* dst = arena.data();
 for (int i = 0; i < rn; ++i) {
  if (!rw[i]) continue;
  transfer(fd, false, roff[i], dst, rw[i] * 8);
  dst += rw[i];
 }
 std::vector<U> from_mem;
 MemBuf low(arena.data(), s.fmt.low);
 MemBuf high(arena.data() + s.fmt.low, s.used_high);
 decode_with(s, universe, stop, low, high, [&](U rel) { from_mem.push_back(rel); });
 check(from_mem == toks, label);
 check(from_mem == from_fd, label);

 if (tail_fragments && !toks.empty()) {
  const int ffd = ::open(fpath, O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
  check(ffd >= 0, "open fragment payload");
  if (ffd < 0) { ::close(fd); return; }
  Layout t = s;
  std::vector<U> low_words(static_cast<size_t>(s.fmt.low));
  std::vector<U> high_words(static_cast<size_t>(s.used_high));
  transfer(fd, false, s.low_at, low_words.data(), low_words.size() * 8);
  transfer(fd, false, s.high_at, high_words.data(), high_words.size() * 8);
  const U low_main = (s.fmt.low / BUF) * BUF;
  const U low_tail_w = s.fmt.low - low_main;
  const U high_full = (s.fmt.high / BUF) * BUF;
  const U high_main = std::min<U>(s.used_high, high_full);
  const U high_tail_w = s.used_high - high_main;
  U at = 0;
  t.low_at = at;
  if (low_main) { transfer(ffd, true, at, low_words.data(), low_main * 8); at += low_main * 8; }
  t.low_tail = low_tail_w ? at : UINT64_MAX;
  if (low_tail_w) { transfer(ffd, true, at, low_words.data() + low_main, low_tail_w * 8); at += low_tail_w * 8; }
  t.high_at = at;
  if (high_main) { transfer(ffd, true, at, high_words.data(), high_main * 8); at += high_main * 8; }
  t.high_tail = high_tail_w ? at : UINT64_MAX;
  if (high_tail_w) { transfer(ffd, true, at, high_words.data() + high_main, high_tail_w * 8); at += high_tail_w * 8; }
  std::vector<U> frag_fd;
  decode(ffd, t, universe, stop, [&](U rel) { frag_fd.push_back(rel); });
  check(frag_fd == toks, label);
  U foff[4], fw[4];
  const int frn = layout_read_ranges(t, foff, fw);
  U ftotal = 0;
  for (int i = 0; i < frn; ++i) ftotal += fw[i];
  std::vector<U> farena(static_cast<size_t>(ftotal));
  U* fdst = farena.data();
  for (int i = 0; i < frn; ++i) {
   if (!fw[i]) continue;
   transfer(ffd, false, foff[i], fdst, fw[i] * 8);
   fdst += fw[i];
  }
  std::vector<U> frag_mem;
  MemBuf flow(farena.data(), t.fmt.low);
  MemBuf fhigh(farena.data() + t.fmt.low, t.used_high);
  decode_with(t, universe, stop, flow, fhigh, [&](U rel) { frag_mem.push_back(rel); });
  check(frag_mem == toks, label);
  check(ftotal == t.fmt.low + t.used_high, "fragment staged words");
  ::close(ffd);
  ::unlink(fpath);
 }
 ::close(fd);
 ::unlink(path);
}

// Batch read-staging arithmetic: encoder bytes plus staged source bytes stay
// within the declared encode credit cap; the batch end is monotone in cap.
static U stage_batch_end(U jobs_enc[], U jobs_src[], U n, U cap, bool* direct) {
 U end = 0;
 Big batch = 0;
 *direct = false;
 while (end < n) {
  const Big need = Big(jobs_enc[end]) + Big(jobs_src[end]) * 8;
  if (end > 0 && batch + need > Big(cap)) break;
  if (end == 0 && need > Big(cap)) { *direct = true; ++end; break; }
  batch += need;
  ++end;
 }
 return end;
}

static void batch_credit_checks() {
 U enc[4] = {100, 100, 100, 100};
 U src[4] = {10, 10, 10, 10};
 bool direct = false;
 U cap_zero = stage_batch_end(enc, src, 4, 80, &direct);
 check(cap_zero == 1 && direct, "batch: below-first-job direct fallback");
 U cap0 = 100 + 80;  // exactly one job (100 + 10*8 = 180)
 check(stage_batch_end(enc, src, 4, cap0, &direct) == 1, "batch: exact single job");
 check(stage_batch_end(enc, src, 4, cap0 * 2, &direct) == 2, "batch: two jobs");
 check(!direct, "batch: not direct within cap");
 U end = stage_batch_end(enc, src, 4, 1, &direct);
 check(end == 1 && direct, "batch: oversized single job falls back");
}

int main() {
 batch_credit_checks();
 const struct { U universe, count; } cases[] = {
  {1, 0}, {2, 1}, {257, 1}, {1000, 7}, {1u << 12, 100}, {1u << 20, 1000}, {1u << 24, 5000},
 };
 int ci = 0;
 for (const auto& c : cases) {
  std::vector<U> toks = gen_tokens(c.universe, c.count, U(97 + ci * 13));
  if (toks.size() != c.count) { ++ci; continue; }
  char label[64];
  std::snprintf(label, sizeof label, "case%u-%zu", unsigned(c.universe), toks.size());
  roundtrip<BUF>(label, toks, c.universe, true);
  roundtrip<8>(label, toks, c.universe, false);
  roundtrip<1>(label, toks, c.universe, false);
  ++ci;
 }
 if (failures) { std::fprintf(stderr, "ROUTE_STAGING_TEST_FAIL failures=%d\n", failures); return 1; }
 std::printf("ROUTE_STAGING_TEST_PASS cases=%d batch_credit=ok tails=ok failures=0\n", ci);
 return 0;
}
