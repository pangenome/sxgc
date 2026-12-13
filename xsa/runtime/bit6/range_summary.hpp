// First-class, bounded range checkpoints emitted BY the ordered row producer.
//
// A RangeSummary is the state the writer before this range would have left,
// plus the range's own boundary rows/runs and the m13 repairs it caused.  The
// producer already walks every row while it splits the stream, so maintaining
// this checkpoint costs no extra row read.  A summary-only prepass can then
// materialize the carry at the next range in O(ranges), instead of replaying
// the 12-byte row stream.
//
// The run symbol space here is the v10 CORPUS CODE space (0 is the virtual
// END), so the sweep/sample arrays can be copied directly into GroupCarry.
// The histogram is an input because its nonzero-byte census defines that map.
#pragma once
#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace rangesummary {

static constexpr uint64_t MAGIC = 0x314d555352585358ull; // "XS RUM1", little endian
static constexpr uint64_t VERSION = 1;
static constexpr uint64_t INF64 = UINT64_MAX;
static constexpr int64_t IINF = INT64_MAX;
static constexpr uint64_t NO_GROUP = ~0ull;
static constexpr uint64_t RUN_DIR_OCC = 256;
static constexpr uint64_t RUN_DIR_GAP = 1024;
static constexpr size_t MAX_FIXES = 256; // one first sample per symbol per range

inline void need(bool ok, const char* what) {
    if (!ok) throw std::runtime_error(std::string("range summary: ") + what);
}

struct CodeMap {
    std::array<uint64_t,256> hist{};
    std::array<uint64_t,256> freq{};
    std::array<uint8_t,256> map{};
    uint64_t n = 1;
    CodeMap() = default;
    explicit CodeMap(const std::string& path) {
        std::FILE* f = std::fopen(path.c_str(), "rb");
        need(f != nullptr, "open corpus byte histogram");
        need(std::fread(hist.data(), sizeof(hist), 1, f) == 1, "read corpus byte histogram");
        need(std::fclose(f) == 0, "close corpus byte histogram");
        unsigned code = 1;
        for (unsigned b = 0; b < 256; ++b) if (hist[b]) {
            need(code < 256 && hist[b] < (1ull << 43) && n <= (1ull << 43) - hist[b],
                 "v10 corpus extent/alphabet");
            map[b] = uint8_t(code); freq[code++] = hist[b]; n += hist[b];
        }
        for (unsigned b = 0; b < 256; ++b) if (!hist[b]) map[b] = uint8_t(code++);
        freq[0] = 1;
        need(n > 1, "empty corpus");
    }
    unsigned code(unsigned byte) const { return byte == 256 ? 0u : unsigned(map[byte]); }
};

struct SweepState {
    std::array<int64_t,256> rr_len{};
    std::array<uint64_t,256> rr_pos{};
    std::array<uint8_t,256> rr_act{};
    int64_t m = IINF;
    int32_t p = -1;
    uint64_t p_sa_last = 0;
    uint64_t previous_interior = INF64;
    uint8_t first = 1;
};

struct SampleState {
    std::array<uint64_t,256> occ{}, cum{}, lastSample{}, lastSampleOcc{}, sample_group{};
    uint64_t idx_row = 0;
};

struct RunFields {
    uint64_t code = 0, len = 0, h = 0, t = 0, top = 0, interior = INF64;
};

struct Fix { std::array<uint64_t,4> v{}; };

#pragma pack(push, 1)
struct Wire {
    uint64_t magic = MAGIC, version = VERSION;
    uint64_t corpus_n = 0;
    uint64_t group = 0, first_row = 0, rows = 0, first_run = 0, runs = 0;
    uint64_t first_p = 0, first_h = 0, first_b = 0;
    uint64_t last_p = 0, last_h = 0, last_b = 0;
    RunFields first_run_fields{}, last_run_fields{};
    SweepState sweep{};
    SampleState sample{};
    uint64_t new_fixes = 0;
    std::array<std::array<uint64_t,4>,MAX_FIXES> fixes{};
    void save(const std::string& path) const {
        std::FILE* f = std::fopen(path.c_str(), "wb");
        need(f != nullptr, "create range summary");
        need(std::fwrite(this, sizeof(*this), 1, f) == 1, "write range summary");
        need(std::fclose(f) == 0, "close range summary");
    }
    static Wire load(const std::string& path) {
        std::FILE* f = std::fopen(path.c_str(), "rb");
        need(f != nullptr, "open range summary");
        Wire w;
        need(std::fread(&w, sizeof(w), 1, f) == 1, "read range summary");
        char extra = 0;
        need(std::fread(&extra, 1, 1, f) == 0, "range summary has trailing bytes");
        need(std::fclose(f) == 0, "close range summary");
        need(w.magic == MAGIC && w.version == VERSION, "range summary magic/version");
        need(w.new_fixes <= MAX_FIXES, "range summary m13 repair count");
        return w;
    }
};
#pragma pack(pop)
static_assert(sizeof(Wire) > 16 * 1024 && sizeof(Wire) < 32 * 1024,
              "range summary stays a bounded O(1)-per-range checkpoint");

// The exact state transition of SweepImpl::advance with a null witness sink.
// Only the cross-run state matters to the next writer, so threshold_reset's
// emission order is irrelevant (the seeded writer replay reproduces it).
struct SweepTracker {
    SweepState s;
    uint64_t n_;
    // A max-heap over the 256 rr_len entries. The scalar version of `advance`
    // scanned all 256 entries on every run to find the ones above m3; in the
    // measured row stream that is almost always zero, one or two entries. The
    // heap visits exactly those entries, preserving the same array updates.
    int heap_[256];
    int hpos_[256];
    explicit SweepTracker(uint64_t n = 0) : n_(n) {
        s.rr_len.fill(-1);
        for (int i = 0; i < 256; ++i) { heap_[i] = i; hpos_[i] = i; }
        for (int i = 127; i >= 0; --i) down(i);
    }
    // Restore an exact checkpoint (a range summary's post-state) and rebuild
    // the max-heap index from its rr_len.  The heap is derived state; only the
    // arrays are part of the summary wire format.
    void set_state(const SweepState& state) {
        s = state;
        for (int i = 0; i < 256; ++i) { heap_[i] = i; hpos_[i] = i; }
        for (int i = 127; i >= 0; --i) down(i);
    }
    uint64_t witness(uint64_t pos) const { return pos == 0 ? 0 : n_ - pos; }
    bool before(int a, int b) const { return s.rr_len[heap_[a]] > s.rr_len[heap_[b]]; }
    void swap_at(int a, int b) {
        const int x = heap_[a], y = heap_[b];
        heap_[a] = y; heap_[b] = x; hpos_[y] = a; hpos_[x] = b;
    }
    void down(int i) {
        for (;;) {
            int best = i;
            const int l = 2 * i + 1, r = l + 1;
            if (l < 256 && before(l, best)) best = l;
            if (r < 256 && before(r, best)) best = r;
            if (best == i) break;
            swap_at(i, best);
            i = best;
        }
    }
    void up(int i) {
        while (i > 0) {
            const int parent = (i - 1) / 2;
            if (!before(i, parent)) break;
            swap_at(i, parent);
            i = parent;
        }
    }
    void advance(uint8_t c, uint64_t h, uint64_t t, uint64_t top, uint64_t interior) {
        const int64_t lcp_b = int64_t(top);
        if (s.first) {
            s.p = c; s.p_sa_last = t; s.previous_interior = interior;
            s.m = IINF; s.first = 0; return;
        }
        const int64_t m2 = s.previous_interior == INF64 ? IINF : int64_t(s.previous_interior);
        s.previous_interior = interior;
        const int64_t mm = std::min(s.m, m2);
        if (c != s.p) {
            const int64_t m3 = std::min(mm, lcp_b);
            // Replace the old 256-entry scan with the heap's exact set of
            // rr_len > m3. Setting the root to m3 and sifting restores the
            // max-heap; no entry outside that set changes.
            while (s.rr_len[heap_[0]] > m3) {
                const int cc = heap_[0];
                s.rr_len[cc] = m3;
                if (cc) { s.rr_pos[cc] = 0; s.rr_act[cc] = 0; }
                down(0);
            }
            if (lcp_b > s.rr_len[s.p]) {
                s.rr_len[s.p] = lcp_b; s.rr_pos[s.p] = witness(s.p_sa_last); s.rr_act[s.p] = 1;
                up(hpos_[s.p]);
            }
            if (lcp_b > s.rr_len[c]) {
                s.rr_len[c] = lcp_b; s.rr_pos[c] = witness(h); s.rr_act[c] = 1;
                up(hpos_[c]);
            }
            s.m = IINF;
        } else {
            s.m = std::min(mm, lcp_b);
        }
        s.p = c; s.p_sa_last = t;
    }
};
// Online, whole-stream sample state.  This is the exact carry_prepass update:
// a sample's owner is the range whose rows contained its run, and a sample
// taken in a later range repairs the previous owner's m13 tail stride.
struct SampleTracker {
    SampleState s;
    uint64_t group = 0;
    std::vector<std::array<uint64_t,4>> fixes;
    SampleTracker() { s.sample_group.fill(NO_GROUP); }
    void observe(uint64_t run_index, unsigned c, uint64_t len) {
        const uint64_t previous_occ = s.lastSampleOcc[c];
        const uint64_t previous_group = s.sample_group[c];
        const uint64_t previous_run = s.lastSample[c];
        if (s.occ[c] % RUN_DIR_OCC == 0 || run_index - s.lastSample[c] >= RUN_DIR_GAP) {
            s.lastSample[c] = run_index;
            s.lastSampleOcc[c] = s.occ[c];
        }
        s.idx_row += len;
        s.cum[c] += len;
        ++s.occ[c];
        if (s.lastSample[c] == run_index) {
            if (previous_group != NO_GROUP && previous_group != group)
                fixes.push_back({previous_group, previous_run, c, s.lastSampleOcc[c] - previous_occ});
            s.sample_group[c] = group;
        }
    }
};

// One instance per row-producer process, fed in rank order.  It owns the
// global sweep/sample state and writes one Wire per completed range.
class Tracker {
public:
    Tracker(const CodeMap& codes, std::string glob)
        : codes_(codes), sweep_(codes.n), glob_(std::move(glob)) {}

    void start_group(uint64_t group, uint64_t first_row, uint64_t first_run) {
        need(!active_, "group started twice");
        need(first_run == runs_opened_, "group starts off the producer's run count");
        group_ = group; first_row_ = first_row; first_run_ = first_run;
        group_start_run_ = runs_opened_; group_fixes_begin_ = sample_.fixes.size();
        w_ = Wire{}; w_.corpus_n = codes_.n; w_.group = group;
        w_.first_row = first_row; w_.first_run = first_run;
        rows_ = 0; have_row_ = false; run_open_ = false;
        sample_.group = first_row;
        active_ = true;
    }

    void row(uint64_t at, uint64_t p, uint64_t h, uint64_t b) {
        need(active_, "row outside a range");
        need(at == first_row_ + rows_, "range rows are not contiguous");
        if (!have_row_) {
            w_.first_p = p; w_.first_h = h; w_.first_b = b;
            have_row_ = true;
        }
        w_.last_p = p; w_.last_h = h; w_.last_b = b;
        const uint64_t c = codes_.code(unsigned(b));
        if (run_open_ && run_.code == c) {
            ++run_.len; run_.t = p; run_.interior = std::min(run_.interior, h);
        } else {
            close_run();
            run_ = RunFields{c, 1, p, p, h, INF64};
            run_open_ = true;
            ++runs_opened_;
        }
        ++rows_;
    }

    // The next row opens a fresh run and starts the next range.  Close the
    // old range's final run, snapshot the global state, then reset only the
    // per-range accounting.
    void cut(uint64_t next_group, uint64_t next_first_row, uint64_t next_first_run) {
        need(active_, "cut outside a range");
        close_run();
        finish_group();
        need(next_first_row == first_row_ + rows_, "next range row base disagrees");
        need(next_first_run == runs_opened_, "next range run base disagrees");
        start_group(next_group, next_first_row, next_first_run);
    }

    void finish() {
        need(active_, "empty summary stream");
        close_run();
        finish_group();
        active_ = false;
    }

    const Wire& last() const { return w_; }
    uint64_t runs_opened() const { return runs_opened_; }

private:
    CodeMap codes_;
    SweepTracker sweep_;
    SampleTracker sample_;
    std::string glob_;
    Wire w_{};
    RunFields run_{}, first_run_fields_{}, last_run_fields_{};
    bool active_ = false, have_row_ = false, run_open_ = false;
    uint64_t group_ = 0, first_row_ = 0, first_run_ = 0, group_start_run_ = 0;
    uint64_t rows_ = 0, runs_opened_ = 0, runs_closed_ = 0;
    size_t group_fixes_begin_ = 0;

    static std::string path(const std::string& glob, uint64_t k) {
        need(glob.find('%') != std::string::npos, "--band-summary-glob needs a %d range index");
        char name[4096];
        int n = std::snprintf(name, sizeof(name), glob.c_str(), int(k));
        need(n > 0 && size_t(n) < sizeof(name), "summary path too long");
        return name;
    }
    void close_run() {
        if (!run_open_) return;
        // The run index is its position in the global stream of opened runs.
        const uint64_t run_index = runs_closed_++;
        need(run_index < runs_opened_, "closed run was not opened");
        sweep_.advance(uint8_t(run_.code), run_.h, run_.t, run_.top, run_.interior);
        sample_.observe(run_index, unsigned(run_.code), run_.len);
        if (run_index == group_start_run_) first_run_fields_ = run_;
        last_run_fields_ = run_;
        run_open_ = false;
    }
    void finish_group() {
        need(have_row_ && rows_ > 0, "empty range has no summary");
        need(runs_closed_ == runs_opened_, "unclosed run at range boundary");
        w_.rows = rows_; w_.runs = runs_opened_ - group_start_run_;
        w_.first_run_fields = first_run_fields_; w_.last_run_fields = last_run_fields_;
        // Canonicalize the derived state's padding.  SweepState has alignment
        // padding after `p` (and tail padding); copying the tracker's live
        // struct would leak uninitialized bytes into a packed Wire and make
        // two exact producers disagree byte-for-byte for no semantic reason.
        SweepState sweep_out{};
        sweep_out.rr_len = sweep_.s.rr_len; sweep_out.rr_pos = sweep_.s.rr_pos;
        sweep_out.rr_act = sweep_.s.rr_act; sweep_out.m = sweep_.s.m;
        sweep_out.p = sweep_.s.p; sweep_out.p_sa_last = sweep_.s.p_sa_last;
        sweep_out.previous_interior = sweep_.s.previous_interior;
        sweep_out.first = sweep_.s.first;
        w_.sweep = sweep_out; w_.sample = sample_.s;
        const size_t nf = sample_.fixes.size() - group_fixes_begin_;
        need(nf <= MAX_FIXES, "too many m13 repairs in one range");
        w_.new_fixes = nf;
        for (size_t i = 0; i < nf; ++i) w_.fixes[i] = sample_.fixes[group_fixes_begin_ + i];
        w_.save(path(glob_, group_));
        active_ = false;
        std::fprintf(stderr,
            "RANGE_SUMMARY group=%llu rows=%llu first_row=%llu first_run=%llu runs=%llu "
            "first_byte=%llu last_byte=%llu m13_fixes=%zu bytes=%zu path=%s\n",
            (unsigned long long)group_, (unsigned long long)rows_,
            (unsigned long long)first_row_, (unsigned long long)first_run_,
            (unsigned long long)w_.runs, (unsigned long long)w_.first_b,
            (unsigned long long)w_.last_b, nf, sizeof(Wire), path(glob_, group_).c_str());
    }
};

} // namespace rangesummary