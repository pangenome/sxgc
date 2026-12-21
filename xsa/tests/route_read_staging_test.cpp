// W48/W65/W79 Route occupancy staging unit test.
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
// empty-layout and tail-fragment shapes. W79 adds exact MAP_SHARED payload
// sink, adaptive encoder-rung selection, and source-only batch credit checks.
#include "rolling/finite_route64.hpp"
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <string>
#include <sys/mman.h>
#include <sys/stat.h>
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

 // W65: staged output encoder writes the exact same bitstream into a bounded
 // memory arena; compare against the payload fd bytes and used_high shape.
 {
  Layout st;
  st.count = U(toks.size());
  st.place(0, universe);
  st.low_tail = UINT64_MAX;
  st.high_tail = UINT64_MAX;
  std::vector<U> mem(static_cast<size_t>(st.fmt.low + st.fmt.high), 0xA5A5A5A5A5A5A5A5ULL);
  Layout lm = st;
  lm.low_at = 0;
  lm.high_at = 8 * st.fmt.low;
  MemSink sink{mem.data()};
  PostingEncoder<N> menc;
  for (U x : toks) menc.put_sink(sink, lm, universe, x, stop);
  menc.finish_sink(sink, lm);
  check(lm.used_high == s.used_high, "staged sink used_high");
  std::vector<U> low(static_cast<size_t>(s.fmt.low)), high(static_cast<size_t>(s.used_high));
  if (!low.empty()) transfer(fd, false, s.low_at, low.data(), low.size() * 8);
  if (!high.empty()) transfer(fd, false, s.high_at, high.data(), high.size() * 8);
  const bool low_ok = low.empty() || std::memcmp(low.data(), mem.data(), low.size() * 8) == 0;
  const bool high_ok = high.empty() || std::memcmp(high.data(), mem.data() + st.fmt.low, high.size() * 8) == 0;
  check(low_ok && high_ok, "staged sink exact bytes");
 }

 // W79: PayloadSink writes the same exact stream into a MAP_SHARED payload
 // extent (and falls back to the fd path when no mapping is supplied).
 {
  const char* mpath = "/tmp/w79-route-payload-map.bin";
  const int mfd = ::open(mpath, O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
  check(mfd >= 0, "open mapped payload");
  if (mfd >= 0) {
   Layout mt;
   mt.count = U(toks.size());
   mt.place(4096, universe);
   mt.low_tail = UINT64_MAX;
   mt.high_tail = UINT64_MAX;
   const U extent = mt.end();
   check(!ftruncate(mfd, off_t(extent)), "extend mapped payload");
   void* mp = extent ? mmap(nullptr, extent, PROT_READ | PROT_WRITE, MAP_SHARED, mfd, 0) : MAP_FAILED;
   check(mp != MAP_FAILED, "map payload");
   if (mp != MAP_FAILED) {
    PayloadSink mapped{static_cast<U*>(mp), mfd};
    PostingEncoder<N> menc;
    for (U x : toks) menc.put_sink(mapped, mt, universe, x, stop);
    menc.finish_sink(mapped, mt);
    check(mt.used_high == s.used_high, "mapped sink used_high");
    check(!munmap(mp, extent), "unmap payload");
    std::vector<U> mlow(static_cast<size_t>(s.fmt.low)), mhigh(static_cast<size_t>(s.used_high));
    std::vector<U> rlow(static_cast<size_t>(s.fmt.low)), rhigh(static_cast<size_t>(s.used_high));
    if (!mlow.empty()) transfer(mfd, false, mt.low_at, mlow.data(), mlow.size() * 8);
    if (!mhigh.empty()) transfer(mfd, false, mt.high_at, mhigh.data(), mhigh.size() * 8);
    if (!rlow.empty()) transfer(fd, false, s.low_at, rlow.data(), rlow.size() * 8);
    if (!rhigh.empty()) transfer(fd, false, s.high_at, rhigh.data(), rhigh.size() * 8);
    check(mlow == rlow && mhigh == rhigh, "mapped sink exact bytes");
   }
   // No mapping: PayloadSink falls back to the same fd write path.
   {
    Layout ft;
    ft.count = U(toks.size());
    ft.place(4096, universe);
    ft.low_tail = UINT64_MAX;
    ft.high_tail = UINT64_MAX;
    PayloadSink fd_sink{nullptr, mfd};
    PostingEncoder<N> fenc;
    for (U x : toks) fenc.put_sink(fd_sink, ft, universe, x, stop);
    fenc.finish_sink(fd_sink, ft);
    check(ft.used_high == s.used_high, "fd sink fallback used_high");
   }
   ::close(mfd);
   ::unlink(mpath);
  }
 }

 // W65: chunked EF subrange decode matches the full decode exactly.
 {
  const U cnt = U(toks.size());
  auto chunk_check = [&](const std::vector<U>& marks, const char* what) {
   std::vector<ChunkBound> bounds(marks.size());
   layout_chunk_bounds(fd, s, marks.data(), marks.size(), bounds.data(), stop);
   std::vector<U> out;
   out.reserve(static_cast<size_t>(cnt));
   for (size_t t = 0; t < marks.size(); ++t) {
    const U k1 = (t + 1 < marks.size()) ? marks[t + 1] : cnt;
    decode_chunk_batch<32>(fd, s, bounds[t], marks[t], k1, universe, stop,
      [&](const U* rels, U n) { out.insert(out.end(), rels, rels + n); });
   }
   check(out == toks, what);
  };
  if (cnt) chunk_check({0}, "chunk whole");
  if (cnt >= 2) {
   chunk_check({0, 1}, "chunk split 1");
   chunk_check({0, cnt - 1}, "chunk split last");
  }
  if (cnt >= 3) chunk_check({0, cnt / 2}, "chunk split half");
  if (cnt >= 4) chunk_check({0, cnt / 3, 2 * cnt / 3}, "chunk split three");
  if (cnt <= 128) for (U k = 1; k < cnt; ++k) chunk_check({0, k}, "chunk all single splits");
 }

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
 // W85: decoding the same words straight from a read-only payload mapping
 // yields the identical token stream (contiguous and tail-fragment layouts).
 {
  struct stat st{};
  check(!fstat(fd, &st), "decode fstat payload");
  if (st.st_size > 0) {
   void* mp = mmap(nullptr, size_t(st.st_size), PROT_READ, MAP_SHARED, fd, 0);
   check(mp != MAP_FAILED, "map decode payload");
   if (mp != MAP_FAILED) {
    std::vector<U> from_map;
    decode_mapped(static_cast<const U*>(mp), s, universe, stop, [&](U rel) { from_map.push_back(rel); });
    check(from_map == toks, "mapped decode exact");
    check(!munmap(mp, size_t(st.st_size)), "unmap decode payload");
   }
  }
 }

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
  {
   struct stat fst{};
   check(!fstat(ffd, &fst), "fragment decode fstat");
   if (fst.st_size > 0) {
    void* mp = mmap(nullptr, size_t(fst.st_size), PROT_READ, MAP_SHARED, ffd, 0);
    check(mp != MAP_FAILED, "map fragment decode");
    if (mp != MAP_FAILED) {
     std::vector<U> frag_map;
     decode_mapped(static_cast<const U*>(mp), t, universe, stop, [&](U rel) { frag_map.push_back(rel); });
     check(frag_map == toks, "fragment mapped decode exact");
     check(!munmap(mp, size_t(fst.st_size)), "unmap fragment decode");
    }
   }
  }
  ::close(ffd);
  ::unlink(fpath);
 }
 ::close(fd);
 ::unlink(path);
}

// Batch read-staging arithmetic: encoder bytes plus staged source bytes stay
// within the declared encode credit cap; the batch end is monotone in cap.
static U stage_batch_end(U jobs_enc[], U jobs_src[], U jobs_out[], U n, U cap, bool* direct) {
 U end = 0;
 Big batch = 0;
 *direct = false;
 while (end < n) {
  const Big need = Big(jobs_enc[end]) + Big(jobs_src[end]) * 8 + Big(jobs_out[end]) * 8;
  if (end > 0 && batch + need > Big(cap)) break;
  if (end == 0 && need > Big(cap)) { *direct = true; ++end; break; }
  batch += need;
  ++end;
 }
 return end;
}

static void digit_compare_checks() {
 U rng = 0x9e3779b97f4a7c15ULL;
 auto rnd = [&]() { rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17; return U(rng); };
 for (int iter = 0; iter < 20000; ++iter) {
  const U avail = rnd() % 20, wb_len = rnd() % 20;
  const U leff = std::max<U>(1, std::min<U>(16, (iter % 7 == 0) ? wb_len : wb_len + 1));
  const U kstop = 1 + rnd() % std::max<U>(1, leff);
  std::vector<uint8_t> tp(20), wb(20);
  for (auto& c : tp) c = uint8_t(rnd() % 4);
  for (auto& c : wb) c = uint8_t(rnd() % 4);
  U ndk = leff; unsigned ndx = 0, nd1 = 0; U nadd = 0;
  for (U k = 0; k < leff; ++k) {
   const unsigned dx = k < avail ? 1u + tp[size_t(k)] : 0u;
   if (k == 0) nd1 = dx;
   if (dx) ++nadd;
   const unsigned dw = k < wb_len ? 1u + wb[size_t(k)] : 0u;
   if (dx != dw) { ndk = k; ndx = dx; break; }
  }
  U dk = 99; unsigned dxo = 7, first = 7; U add = 0;
  route64::lookahead_main_digits(tp.data(), avail, leff, wb.data(), wb_len, dk, dxo, first, add);
  check(dk == ndk && dxo == ndx && first == nd1 && add == nadd, "digit main exact");
  unsigned nm = 1, nd = 0; U nsa = 0;
  for (U k = 0; k < kstop; ++k) {
   const unsigned dx = k < avail ? 1u + tp[size_t(k)] : 0u;
   if (dx) ++nsa;
   const unsigned dw = k < wb_len ? 1u + wb[size_t(k)] : 0u;
   if (dx != dw) { nm = 0; break; }
  }
  if (nm) { nd = kstop < avail ? 1u + tp[size_t(kstop)] : 0u; if (nd) ++nsa; }
  unsigned m = 7, d = 7; U sa = 0;
  route64::lookahead_stop_digits(tp.data(), avail, kstop, wb.data(), wb_len, m, d, sa);
  check(m == nm && d == nd && sa == nsa, "digit stop exact");
 }
}

static void rung_choice_checks() {
 // The root encode at 100 GB (1404 root bands, 1 GiB grant) cannot fit a
 // 512-word encoder for every one of 256 lanes; the adaptive chooser must pick
 // the largest rung that restores the full team (128 words) without exceeding
 // the declared grant. At 10 GB (394 bands) the 512-word rung already fits the
 // team and must be preserved.
 const U fixed100 = 28867888;
 const Big grant = Big(1073741824);
 EncoderRungChoice c = choose_encoder_rung(ENCODER_RUNGS.data(), ENCODER_RUNGS.size(),
                                           256, 1404, Big(fixed100), grant);
 check(c.words == 128 && c.lanes == 256, "rung: 100 GB root fills team with 128");
 check(c.per == Big(1404) * sizeof(PostingEncoder<128>) + 2 * sizeof(InBuf), "rung: 100 GB per");
 c = choose_encoder_rung(ENCODER_RUNGS.data(), ENCODER_RUNGS.size(),
                         256, 394, Big(8138960), grant);
 check(c.words == BUF && c.lanes == 256, "rung: 10 GB root keeps 512");
 c = choose_encoder_rung(ENCODER_RUNGS.data(), ENCODER_RUNGS.size(),
                         256, 1404, Big(fixed100), Big(512) << 20);
 check(c.words == 64 && c.lanes == 256, "rung: tighter grant steps down to fill team");
 c = choose_encoder_rung(ENCODER_RUNGS.data(), ENCODER_RUNGS.size(),
                         1024, 1, Big(0), Big(200000));
 // No rung reaches the whole team here; the chooser must return the maximum
 // lane count under the grant, keeping the larger buffer on equal lanes.
 U best_lanes = 0; unsigned best_words = 0;
 for (const auto& r : ENCODER_RUNGS) {
  const Big per = Big(1) * r.bytes + 2 * sizeof(InBuf);
  if (per > Big(200000)) continue;
  const U lanes = std::min<U>(1024, U(Big(200000) / per));
  if (lanes > best_lanes) { best_lanes = lanes; best_words = r.words; }
 }
 check(c.lanes == best_lanes && c.words == best_words && c.lanes > 0 && c.lanes < 1024,
       "rung: max lanes when team cannot be filled");
 c = choose_encoder_rung(ENCODER_RUNGS.data(), ENCODER_RUNGS.size(),
                         256, 1404, grant, grant);
 check(c.lanes == 0, "rung: no fit returns zero lanes");
}

static void batch_credit_checks() {
 U enc[4] = {100, 100, 100, 100};
 U src[4] = {10, 10, 10, 10};
 U out[4] = {5, 5, 5, 5};
 bool direct = false;
 U cap_zero = stage_batch_end(enc, src, out, 4, 120, &direct);
 check(cap_zero == 1 && direct, "batch: below-first-job direct fallback");
 U cap0 = 100 + 80 + 40;  // exactly one job (100 + 10*8 + 5*8 = 220)
 check(stage_batch_end(enc, src, out, 4, cap0, &direct) == 1, "batch: exact single job");
 check(stage_batch_end(enc, src, out, 4, cap0 * 2, &direct) == 2, "batch: two jobs");
 check(!direct, "batch: not direct within cap");
 U end = stage_batch_end(enc, src, out, 4, 1, &direct);
 check(end == 1 && direct, "batch: oversized single job falls back");
 U src0[4] = {0, 0, 0, 0};
 check(stage_batch_end(enc, src0, out, 4, cap0, &direct) == 1, "batch: output credit binds");
 // W79: mapped output removes the staged-output credit term; only encoder
 // allocation plus staged source words bind the batch.
 auto encoded_end = [](U n, U enc_b, U src_w, U cap) {
  U end = 0; Big batch = 0;
  while (end < n) {
   const Big need = Big(enc_b) + Big(src_w) * 8;
   if (end > 0 && batch + need > Big(cap)) break;
   if (end == 0 && need > Big(cap)) { ++end; break; }
   batch += need; ++end;
  }
  return end;
 };
 check(encoded_end(4, 100, 10, 720) == 4, "batch: mapped output fits four jobs");
 check(encoded_end(4, 100, 10, 360) == 2, "batch: mapped output source binds at two");
 check(encoded_end(3, 1000, 10, 100) == 1, "batch: oversize direct job");
}

// Minimal View surface used only to exercise BasicRoute::resolve_spans and
// its bounded per-stream SpanMemo against the live lookup sequence.
struct MemoView {
 U span_p[9] = {}, span_len[9] = {}, span_rows[9] = {};
 void spans(const U* ranks, rawview::WordSpan* out, U n) const {
  for (U i = 0; i < n; ++i) {
   check(ranks[i] >= 1 && ranks[i] <= 8, "memo: fake span rank");
   out[i] = rawview::WordSpan{span_p[ranks[i]], span_len[ranks[i]]};
  }
 }
 void after_heads(const U* ranks, U* out, U n) const {
  for (U i = 0; i < n; ++i) {
   check(ranks[i] >= 1 && ranks[i] <= 8, "memo: fake head rank");
   out[i] = span_rows[ranks[i]];
  }
 }
};

static void resolve_memo_checks() {
 // Seven ranks of owned width 40 each own one base page plus one extra page:
 // page 2*(r-1) is the base of rank r and a token is 32*base_page + offset.
 using MemoRoute = BasicRoute<MemoView>;
 MemoView view;
 for (U r = 1; r <= 7; ++r) {
  view.span_p[r] = 1000 * r + 7;
  view.span_len[r] = 40 + 8 - r;
  view.span_rows[r] = 3 + r;
 }
 rawview::Stop stop{nullptr, 0};
 MemoRoute route(view, nullptr, 0, 7, 1, stop);
 route.pages.allocate(14, nullptr);
 for (U r = 1; r <= 7; ++r) route.pages.extras(2 * (r - 1) + 1, 1, stop);
 route.pages.finish(7, stop);
 // Increasing tokens: consecutive offsets, a page/rank crossing inside a rank
 // (offset 31 -> 33 spans both pages of the same occurrence) and rank changes.
 std::vector<U> toks;
 for (U r = 1; r <= 7; ++r) {
  for (U off : {U(0), U(1), U(2), U(30), U(31), U(32), U(33), U(39)}) {
   toks.push_back(64 * (r - 1) + off);
  }
 }
 const U n = U(toks.size());
 auto check_batch = [&](const char* label, U step) {
  std::vector<U> ranks(n), offs(n), rows(n);
  std::vector<rawview::WordSpan> spans(n);
  MemoRoute::SpanMemo memo;
  for (U at = 0; at < n; at += step) {
   const U len = std::min<U>(step, n - at);
   route.resolve_spans(0, toks.data() + at, len, ranks.data() + at, offs.data() + at,
                       spans.data() + at, rows.data() + at, memo);
  }
  for (U i = 0; i < n; ++i) {
   const U tok = toks[i];
   auto [rank, off] = route.pages.locate(tok);
   check(ranks[i] == rank && offs[i] == off, label);
   check(spans[i].p == view.span_p[rank] && spans[i].len == view.span_len[rank], label);
   check(rows[i] == view.span_rows[rank], label);
  }
  // Same tokens with no rows buffer (the encode path) are identical.
  std::vector<rawview::WordSpan> enc_spans(n);
  std::vector<U> enc_ranks(n), enc_offs(n);
  MemoRoute::SpanMemo encode_memo;
  for (U at = 0; at < n; at += step) {
   const U len = std::min<U>(step, n - at);
   route.resolve_spans(0, toks.data() + at, len, enc_ranks.data() + at, enc_offs.data() + at,
                       enc_spans.data() + at, nullptr, encode_memo);
  }
  for (U i = 0; i < n; ++i) {
   check(enc_ranks[i] == ranks[i] && enc_offs[i] == offs[i], label);
   check(enc_spans[i].p == spans[i].p && enc_spans[i].len == spans[i].len, label);
  }
 };
 check_batch("memo: full batch", 32);
 check_batch("memo: crowded boundaries", 7);
 check_batch("memo: single-token stream", 1);
 // Non-zero stripe base: the same dense page map one page later (rank 1 owns
 // the prefix base page; ranks 2..8 own a base page plus one extra page each),
 // so every token's absolute page is stripe_base + local page. Checks the
 // dense next-page path against pages.locate at the shifted coordinates.
 {
  const U STRIPE = 1;
  MemoView sview;
  for (U r = 2; r <= 8; ++r) {
   sview.span_p[r] = 1000 * r + 7;
   sview.span_len[r] = 40 + 8 - r;
   sview.span_rows[r] = 3 + r;
  }
  MemoRoute sroute(sview, nullptr, 0, 8, 1, stop);
  sroute.pages.allocate(15, nullptr);
  for (U r = 2; r <= 8; ++r) sroute.pages.extras(STRIPE + 2 * (r - 2) + 1, 1, stop);
  sroute.pages.finish(8, stop);
  std::vector<U> stoks;
  for (U r = 2; r <= 8; ++r) {
   const U base = 32 * (2 * (r - 2));
   for (U off : {U(0), U(1), U(30), U(31), U(32), U(33), U(39)}) stoks.push_back(base + off);
  }
  const U sn = U(stoks.size());
  std::vector<U> sranks(sn), soffs(sn), srows(sn);
  std::vector<rawview::WordSpan> sspans(sn);
  MemoRoute::SpanMemo smemo;
  for (U at = 0; at < sn; at += 7) {
   const U len = std::min<U>(7, sn - at);
   sroute.resolve_spans(STRIPE, stoks.data() + at, len, sranks.data() + at, soffs.data() + at,
                        sspans.data() + at, srows.data() + at, smemo);
  }
  for (U i = 0; i < sn; ++i) {
   auto [rank, off] = sroute.pages.locate(STRIPE * 32 + stoks[i]);
   check(sranks[i] == rank && soffs[i] == off, "memo: stripe page/rank");
   check(sspans[i].p == sview.span_p[rank] && sspans[i].len == sview.span_len[rank], "memo: stripe span");
   check(srows[i] == sview.span_rows[rank], "memo: stripe rows");
  }
 }
}

int main() {
 digit_compare_checks();
 rung_choice_checks();
 batch_credit_checks();
 resolve_memo_checks();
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
  roundtrip<256>(label, toks, c.universe, false);
  roundtrip<128>(label, toks, c.universe, false);
  roundtrip<64>(label, toks, c.universe, false);
  roundtrip<8>(label, toks, c.universe, false);
  roundtrip<1>(label, toks, c.universe, false);
  ++ci;
 }
 std::vector<U> dense(1000);
 for (U i = 0; i < dense.size(); ++i) dense[static_cast<size_t>(i)] = i;
 roundtrip<BUF>("dense-l0", dense, 1000, false);
 roundtrip<8>("dense-l0", dense, 1000, false);
 roundtrip<1>("dense-l0", dense, 1000, false);
 ++ci;
 if (failures) { std::fprintf(stderr, "ROUTE_STAGING_TEST_FAIL failures=%d\n", failures); return 1; }
 std::printf("ROUTE_STAGING_TEST_PASS cases=%d batch_credit=ok tails=ok mapped=ok digits=ok memo=ok failures=0\n", ci);
 return 0;
}
