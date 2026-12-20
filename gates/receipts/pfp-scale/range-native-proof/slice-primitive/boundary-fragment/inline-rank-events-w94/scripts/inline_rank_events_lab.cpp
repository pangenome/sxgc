// W94 private inline rank-event producer + chunked-mask band-local fold lab.
//
// Compile (lab only):
//   g++ -O2 -std=c++20 -fopenmp -pthread -DPFP_LEXICAL_SUPERBAND \
//       -DPFP_RANK_METADATA_CACHE -DPFP_ONLINE_RADIX_RANK \
//       -I xsa/runtime -I xsa/runtime/bit6 inline_rank_events_lab.cpp -o lab
// Runtime gate: PFP_LEXICAL_SUPERBAND=1 PFP_RANK_METADATA_CACHE=1
//               PFP_ONLINE_RADIX_RANK=1 (refuses exit 75 otherwise).
//
// The W94 fold extends W87's rank-chunk direct local View/postings fold.  It
// consumes rank-ordered events from the existing PFP rank stage's rank-indexed
// columns (pos/psi/ordinal, built by rawview::View::from_parse) instead of
// rescanning text-order columns once per rank chunk.  Each fold pass reads each
// rank-indexed column exactly once in bounded rank chunks (2 shared passes),
// with bounded event/mask/inverse-page/type-index credits.  The producer emits
// the exact W87 fields (type_id, ordinal, position, successor, pred_rank,
// pred_type) in rank order; no fold-owned shared rank store, global View,
// postings or spool is created.  Pred membership uses a bounded sampled
// type-id block index and computes each event's pred mask once instead of
// twice.  PLCP is one shared LCE per rank through the bounded raw page cache.
#ifndef PFP_LEXICAL_SUPERBAND
#error "inline_rank_events_lab.cpp is private to the gated PFP_LEXICAL_SUPERBAND prototype"
#endif
#ifndef PFP_RANK_METADATA_CACHE
#error "inline_rank_events_lab.cpp is private to the gated PFP_RANK_METADATA_CACHE prototype"
#endif
#ifndef PFP_ONLINE_RADIX_RANK
#error "inline_rank_events_lab.cpp is private to the gated PFP_ONLINE_RADIX_RANK prototype"
#endif

#include "rolling/lexical_superband.hpp"
#include "rolling/online_radix_rank.hpp"
#include "rolling/finite_emit64.hpp"

#include <algorithm>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <memory>
#include <unordered_map>
#include <string>
#include <vector>
#include <unistd.h>
#include <sys/resource.h>

namespace w94 {

using U = uint64_t;
using Big = unsigned __int128;
using online59::need;

static double now_s() {
    return std::chrono::duration<double>(
        std::chrono::steady_clock::now().time_since_epoch()).count();
}

struct FoldEvent {
    U type_id = 0, ordinal = 0, pos = 0, succ = 0, pred_rank = 0, pred_type = 0;
    uint8_t present = 0;
};

struct FoldConfig {
    U chunk_ranks = 262144;
    U chunk_credit_bytes = 64ull << 20;
    U raw_lce_page_bytes = 4096;
    U raw_lce_credit_bytes = 64ull << 20;
    U max_active_bands = 64;
    U metadata_credit_bytes = 192ull << 30;
    U inverse_page_bytes = 4096;
    U inverse_credit_bytes = 64ull << 20;
    U type_index_credit_bytes = 64ull << 20;
};

struct ProducerConfig {
    U inverse_page_bytes = 4096;
    U inverse_credit_bytes = 64ull << 20;
};

struct ProducerStats {
    U passes = 0, chunks = 0, events = 0;
    U rank_pos_bytes = 0, rank_successor_bytes = 0, rank_ordinal_bytes = 0;
    U parse_bytes = 0, inverse_value_bytes = 0;
    U column_bytes = 0, type_loads = 0, inverse_lookups = 0;
    U inverse_page_loads = 0, inverse_page_bytes = 0;
    U inverse_cache_bytes = 0, inverse_cache_cap_bytes = 0;
    U inverse_page_bytes_cfg = 0, inverse_credit_bytes_cfg = 0;
};

struct FoldStats {
    U bands = 0, chunk_ranks = 0, chunk_count = 0, chunks_processed = 0;
    U event_passes = 0, stream_scans = 0, stream_events = 0, stream_bytes = 0;
    U chunk_event_bytes_peak = 0, chunk_mask_bytes_peak = 0, chunk_bytes_peak = 0;
    U chunk_credit_bytes = 0, chunk_event_size = 0;
    U selected_ranks = 0, base_ranks = 0, extra_only_ranks = 0;
    U records = 0, groups = 0, rmq_values = 0;
    U metadata_bytes = 0, metadata_reserved = 0;
    U lce_calls = 0, lce_bytes = 0;
    U raw_page_loads = 0, raw_page_bytes = 0, raw_cache_bytes = 0;
    U raw_page_bytes_cfg = 0, raw_credit_bytes_cfg = 0;
    U pred_membership_probes = 0, pred_mask_lookups = 0, need_bits = 0, base_bits = 0;
    U type_index_bytes = 0, type_index_credit_bytes = 0, type_index_block = 0;
    U type_index_bsearch_comparisons = 0;
    ProducerStats prod;
    double pass1_s = 0, pass2_s = 0, build_s = 0, total_s = 0;
};

struct BandTarget {
    superband::SuperbandView* lv = nullptr;
    U selected_ranks = 0, base_ranks = 0, extra_only = 0;
    U groups = 0, rmq_values = 0, records = 0;
    size_t cursor = 0;
    std::vector<U> type_index;
    unsigned type_block_shift = 0;
};

static inline bool selected_type(const std::vector<superband::TypeSel>& types, U id) {
    auto it = std::lower_bound(types.begin(), types.end(), id,
        [](const superband::TypeSel& t, U x) { return t.id < x; });
    return it != types.end() && it->id == id;
}

static U mask_for_type_indexed(const std::vector<BandTarget>& targets, U id,
                               FoldStats& st) {
    U mask = 0;
    for (size_t b = 0; b < targets.size(); ++b) {
        const BandTarget& bt = targets[b];
        const auto& types = bt.lv->types;
        ++st.pred_membership_probes;
        const U block = id >> bt.type_block_shift;
        online59::need(block + 1 < bt.type_index.size(), "fold_type_index_extent");
        size_t lo = size_t(bt.type_index[size_t(block)]);
        size_t hi = size_t(bt.type_index[size_t(block + 1)]);
        bool found = false;
        while (lo < hi) {
            ++st.type_index_bsearch_comparisons;
            const size_t mid = lo + (hi - lo) / 2;
            if (types[mid].id < id) lo = mid + 1;
            else { hi = mid; }
        }
        if (lo < types.size() && types[lo].id == id) found = true;
        if (found) mask |= U(1) << b;
    }
    return mask;
}

static U mask_for_rank_or_type(const std::vector<BandTarget>& targets,
                               U rank, U type_id, U lo, U hi_eff,
                               const std::vector<U>& rank_mask, FoldStats& st) {
    if (!rank) return 0;
    if (rank >= lo && rank <= hi_eff) return rank_mask[size_t(rank - lo)];
    return mask_for_type_indexed(targets, type_id, st);
}

// ---- W94 rank-ordered event producer over the existing PFP rank stage ----
//
// The production rank/lift stage already builds rank-indexed fields
// (rawview::View pos/psi/ordinal columns and the compact inverse column).  The
// producer reads each column exactly once per linear rank pass in bounded
// chunks; no per-chunk full-column rescans, temp file or fold-owned shared
// rank store is used.  `pred_rank` is the compact inverse entry at ordinal-1
// through a bounded 4 KiB page cache with an explicit credit.

class InversePageCache {
public:
    InversePageCache() = default;
    InversePageCache(const InversePageCache&) = delete;
    ~InversePageCache() { if (fd_ >= 0) ::close(fd_); }
    void open(const std::string& path, U count, U width, U page_bytes, U credit) {
        if (fd_ >= 0) { ::close(fd_); fd_ = -1; }
        page_bytes_ = page_bytes;
        credit_ = credit;
        need(width > 0 && count > 0, "inverse_cache_geometry");
        need(page_bytes >= width, "inverse_cache_credit");
        need(credit >= page_bytes, "inverse_cache_credit");
        width_ = width;
        count_ = count;
        fd_ = ::open(path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        need(fd_ >= 0, "inverse_cache_open");
        struct stat st {};
        need(::fstat(fd_, &st) == 0 && S_ISREG(st.st_mode), "inverse_cache_stat");
        size_ = U(st.st_size);
        need(size_ >= xsacol::HEADER + count_ * width_, "inverse_cache_extent");
        const U pages = (size_ + page_bytes_ - 1) / page_bytes_;
        cap_ = std::min<U>(pages, credit / page_bytes_);
        need(cap_ >= 1, "inverse_cache_credit");
        slots_.assign(size_t(cap_), Slot{});
        index_.reserve(size_t(std::min<U>(cap_, 1 << 20)));
        hand_ = 0;
        used_ = 0;
    }
    U get(U ordinal, ProducerStats& st) {
        need(ordinal < count_, "inverse_cache_ordinal");
        const U off = xsacol::HEADER + ordinal * width_;
        const U page = off / page_bytes_;
        const U within = off - page * page_bytes_;
        auto it = index_.find(page);
        size_t slot = 0;
        if (it != index_.end()) {
            slot = it->second;
            slots_[slot].used = 1;
        } else {
            if (used_ < slots_.size()) {
                while (slots_[hand_].key != ~U(0)) hand_ = (hand_ + 1) % slots_.size();
                slot = hand_;
                hand_ = (hand_ + 1) % slots_.size();
                ++used_;
            } else {
                while (slots_[hand_].used != 0) {
                    slots_[hand_].used = 0;
                    hand_ = (hand_ + 1) % slots_.size();
                }
                slot = hand_;
                hand_ = (hand_ + 1) % slots_.size();
                index_.erase(slots_[slot].key);
            }
            Slot& s = slots_[slot];
            s.key = page;
            s.used = 1;
            if (s.bytes.empty()) s.bytes.assign(size_t(page_bytes_), 0);
            const U at = page * page_bytes_;
            const U len = std::min<U>(page_bytes_, size_ - at);
            need(xsacol::pread_all(fd_, at, s.bytes.data(), len), "inverse_cache_read");
            ++st.inverse_page_loads;
            st.inverse_page_bytes += len;
            index_[page] = slot;
            st.inverse_cache_bytes = U(used_) * page_bytes_;
        }
        const Slot& s = slots_[slot];
        need(within + width_ <= s.bytes.size(), "inverse_cache_page_extent");
        ++st.inverse_lookups;
        st.inverse_value_bytes += width_;
        return xsacol::load(s.bytes.data() + within, width_);
    }
    U cap_bytes() const { return U(slots_.size()) * page_bytes_; }
private:
    struct Slot { U key = ~U(0), used = 0; std::vector<uint8_t> bytes; };
    int fd_ = -1;
    U size_ = 0, count_ = 0, width_ = 0, page_bytes_ = 4096, credit_ = 0, cap_ = 0;
    U hand_ = 0, used_ = 0;
    std::vector<Slot> slots_;
    std::unordered_map<U, size_t> index_;
};

class RankEventProducer {
public:
    RankEventProducer() = default;
    void open(rawview::View& view, const std::string& inverse_path,
              U n, U m, U k, const ProducerConfig& cfg) {
        view_ = &view;
        n_ = n; m_ = m; k_ = k;
        pos_width_ = xsacol::col_width(n);
        psi_width_ = xsacol::col_width(m);
        ordinal_width_ = xsacol::col_width(m - 1);
        parse_width_ = xsacol::col_width(k - 1);
        inv_width_ = xsacol::col_width(m);
        cfg_ = cfg;
        inv_.open(inverse_path, m, inv_width_, cfg.inverse_page_bytes,
                  cfg.inverse_credit_bytes);
        st_ = ProducerStats{};
        st_.inverse_page_bytes_cfg = cfg.inverse_page_bytes;
        st_.inverse_credit_bytes_cfg = cfg.inverse_credit_bytes;
        st_.inverse_cache_cap_bytes = inv_.cap_bytes();
    }
    void begin_pass() { ++st_.passes; }
    void produce_chunk(U lo, U hi_eff, std::vector<FoldEvent>& ev) {
        online59::need(view_ != nullptr && lo >= 1 && lo <= hi_eff && hi_eff <= m_,
                       "rank_event_chunk");
        const U span = hi_eff - lo + 1;
        ev.assign(size_t(span), FoldEvent{});
        for (U i = 0; i < span; ++i) {
            const U r = lo + i;
            FoldEvent& e = ev[size_t(i)];
            e.ordinal = view_->event_ordinal(r);
            online59::need(e.ordinal < m_, "fold_event_ordinal");
            e.type_id = view_->event_type_of_ordinal(e.ordinal);
            e.pos = view_->position(r);
            e.succ = view_->successor(r);
            if (e.ordinal) {
                e.pred_rank = inv_.get(e.ordinal - 1, st_);
                e.pred_type = view_->event_type_of_ordinal(e.ordinal - 1);
            } else {
                e.pred_rank = 0;
                e.pred_type = 0;
            }
            e.present = 1;
            ++st_.events;
            st_.rank_pos_bytes += pos_width_;
            st_.rank_successor_bytes += psi_width_;
            st_.rank_ordinal_bytes += ordinal_width_;
            st_.column_bytes += pos_width_ + psi_width_ + ordinal_width_;
            st_.parse_bytes += parse_width_ + (e.ordinal ? parse_width_ : 0);
            st_.type_loads += 1 + (e.ordinal ? 1 : 0);
        }
        ++st_.chunks;
    }
    const ProducerStats& stats() const { return st_; }
private:
    rawview::View* view_ = nullptr;
    U n_ = 0, m_ = 0, k_ = 0;
    U pos_width_ = 0, psi_width_ = 0, ordinal_width_ = 0;
    U parse_width_ = 0, inv_width_ = 0;
    ProducerConfig cfg_;
    InversePageCache inv_;
    ProducerStats st_;
};

// Build the production PFP rank-stage output once from the compact columns:
// rawview::View::from_parse constructs the rank-indexed pos/psi/ordinal
// columns and the compact inverse is the rank/lift output consumed by the
// producer.  The fold creates no additional shared rank store or postings.
struct RankEventStage {
    std::string scratch_dir;
    rawview::Mem vocab_mem;
    std::unique_ptr<rawview::View> view;
    RankEventProducer producer;
    double view_s = 0;
    U view_scratch_bytes = 0, view_scratch_peak_bytes = 0;
};

static std::unique_ptr<RankEventStage> open_rank_event_stage(
        const std::string& compact_cols, const std::string& scratch_dir,
        U n, U m, U k, int workers, const ProducerConfig& cfg) {
    auto stage = std::make_unique<RankEventStage>();
    stage->scratch_dir = scratch_dir;
    const std::string vocab_path = compact_cols + "/vocab";
    const std::string parse_path = compact_cols + "/parse.u64";
    const std::string meta_path = compact_cols + "/typemeta";
    const std::string inverse_path = compact_cols + "/inverse";
    int vfd = ::open(vocab_path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    online59::need(vfd >= 0, "rank_stage_vocab_open");
    struct stat vst {};
    online59::need(::fstat(vfd, &vst) == 0 && S_ISREG(vst.st_mode) && vst.st_size > 0,
                   "rank_stage_vocab_stat");
    stage->vocab_mem.open(U(vst.st_size), vfd);
    ::close(vfd);
    int pfd = ::open(parse_path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    int mfd = ::open(meta_path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    int ifd = ::open(inverse_path.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    online59::need(pfd >= 0 && mfd >= 0 && ifd >= 0, "rank_stage_column_open");
    rawview::Stop stop{nullptr, 0};
    stage->view = std::make_unique<rawview::View>(
        nullptr, n, m, workers, stop,
        stage->scratch_dir.empty() ? nullptr : stage->scratch_dir.c_str());
    const double t0 = now_s();
    stage->view->from_parse(pfd, mfd, k, ifd, 1ull << 30,
                            stage->vocab_mem.bytes(), U(stage->vocab_mem.size), true);
    stage->view_s = now_s() - t0;
    ::close(pfd); ::close(mfd); ::close(ifd);
    stage->view_scratch_bytes = stage->view->scratch_bytes();
    stage->view_scratch_peak_bytes = stage->view->scratch_peak_bytes();
    stage->producer.open(*stage->view, inverse_path, n, m, k, cfg);
    return stage;
}

struct EventOracleStats {
    U checked = 0, mismatches = 0;
    ProducerStats producer;
};

static std::vector<FoldEvent> build_legacy_event_oracle(
        const std::string& cols, const online59::WidthIndex59& wi,
        U n, U m, U k) {
    std::vector<FoldEvent> oracle(size_t(m + 1));
    online59::RankStream59 rs;
    rs.open(cols, wi, n, m, k);
    bool have_prev = false;
    U prev_rank = 0, prev_id = 0, ev_i = 0, id = 0, r = 0, pos = 0;
    while (rs.next(id, r, pos)) {
        online59::need(r >= 1 && r <= m && !oracle[size_t(r)].present,
                       "event_oracle_rank");
        FoldEvent& e = oracle[size_t(r)];
        e.type_id = id; e.ordinal = ev_i; e.pos = pos; e.succ = 0;
        e.pred_rank = have_prev ? prev_rank : 0;
        e.pred_type = have_prev ? prev_id : 0;
        e.present = 1;
        if (have_prev) {
            FoldEvent& pe = oracle[size_t(prev_rank)];
            online59::need(pe.present, "event_oracle_successor");
            pe.succ = r;
        }
        prev_rank = r; prev_id = id; have_prev = true; ++ev_i;
    }
    rs.finish();
    online59::need(ev_i == m, "event_oracle_count");
    for (U r = 1; r <= m; ++r)
        online59::need(oracle[size_t(r)].present, "event_oracle_missing");
    return oracle;
}

static EventOracleStats verify_producer_events(
        RankEventProducer& producer, const std::vector<FoldEvent>& oracle,
        U m, U chunk_ranks) {
    EventOracleStats st;
    std::vector<FoldEvent> ev;
    const U chunk = chunk_ranks ? chunk_ranks : m;
    for (U lo = 1; lo <= m; lo += chunk) {
        const U hi = std::min<U>(m, lo + chunk - 1);
        producer.produce_chunk(lo, hi, ev);
        for (U r = lo; r <= hi; ++r) {
            const FoldEvent& a = ev[size_t(r - lo)];
            const FoldEvent& b = oracle[size_t(r)];
            ++st.checked;
            if (a.type_id != b.type_id || a.ordinal != b.ordinal ||
                a.pos != b.pos || a.succ != b.succ ||
                a.pred_rank != b.pred_rank || a.pred_type != b.pred_type ||
                a.present != b.present) {
                ++st.mismatches;
                if (st.mismatches <= 4)
                    std::fprintf(stderr,
                        "W94_EVENT_ORACLE_MISMATCH rank=%" PRIu64
                        " got=(id=%" PRIu64 " ord=%" PRIu64 " pos=%" PRIu64
                        " succ=%" PRIu64 " pred=%" PRIu64 " pred_id=%" PRIu64 ")"
                        " want=(id=%" PRIu64 " ord=%" PRIu64 " pos=%" PRIu64
                        " succ=%" PRIu64 " pred=%" PRIu64 " pred_id=%" PRIu64 ")\n",
                        r, a.type_id, a.ordinal, a.pos, a.succ, a.pred_rank,
                        a.pred_type, b.type_id, b.ordinal, b.pos, b.succ,
                        b.pred_rank, b.pred_type);
            }
        }
    }
    st.producer = producer.stats();
    return st;
}

// Fill the current chunk's rank-major active-band selected mask from each
// band's sorted selected type intervals.  Bounded by chunk_ranks * 8 B.
static void mark_band_chunk(const BandTarget& bt, size_t& cursor, unsigned b,
                            U lo, U hi_eff, std::vector<U>& rank_mask) {
    const auto& types = bt.lv->types;
    while (cursor < types.size() &&
           types[cursor].head + types[cursor].freq <= lo) ++cursor;
    size_t j = cursor;
    const U bit = U(1) << b;
    while (j < types.size() && types[j].head <= hi_eff) {
        const auto& t = types[j];
        const U end = t.head + t.freq;
        const U s = std::max(lo, t.head);
        const U e = std::min(hi_eff + 1, end);
        if (e > s) {
            for (U rr = s; rr < e; ++rr)
                rank_mask[size_t(rr - lo)] |= bit;
        }
        // Keep an interval that still covers the lookahead rank `hi_eff` so
        // the next chunk (whose lo == hi_eff) can mark it as a processed rank.
        if (end <= hi_eff) ++j;
        else break;
    }
    cursor = j;
}

// Fused rank-ordered fold into the active-band local View ring.  Pass 1 counts
// the exact closure per band without storing masks/records; pass 2 fills each
// band-local SuperbandView directly in rank order and computes PLCP once per
// rank through the bounded raw page cache.
static FoldStats run_fold(RankEventProducer& producer,
                          const std::string& cols, const std::string& raw,
                          U n, U m, U k, U terminal_type,
                          const FoldConfig& cfg, std::vector<BandTarget>& targets) {
    (void)cols;
    const double t_all = now_s();
    FoldStats st;
    const size_t B = targets.size();
    online59::need(B >= 1 && B <= cfg.max_active_bands, "fold_band_count_budget");
    online59::need(m > 0 && k > 0 && terminal_type < k, "fold_geometry");
    online59::need(cfg.chunk_ranks > 0 && cfg.chunk_ranks <= (U(1) << 40),
                   "fold_chunk_geometry");
    st.bands = B;
    st.chunk_ranks = cfg.chunk_ranks;
    st.chunk_count = m / cfg.chunk_ranks + (m % cfg.chunk_ranks ? 1 : 0);
    st.chunk_credit_bytes = cfg.chunk_credit_bytes;
    st.chunk_event_size = sizeof(FoldEvent);
    st.metadata_reserved = 0;

    std::vector<U> sel_counts(B, 0), base_counts(B, 0), extra_counts(B, 0),
                   rec_counts(B, 0);
    for (size_t b = 0; b < B; ++b) {
        BandTarget& bt = targets[b];
        online59::need(bt.lv != nullptr, "fold_view_missing");
        auto& types = bt.lv->types;
        online59::need(!types.empty(), "fold_empty_selection");
        U selected = 0, groups = 0, rmqv = 0;
        U prev_id = 0, prev_head = 0;
        for (size_t ti = 0; ti < types.size(); ++ti) {
            const auto& t = types[ti];
            online59::need(t.id < k && t.freq > 0 && t.head >= 1 &&
                           t.head + t.freq - 1 <= m, "fold_type_extent");
            online59::need(ti == 0 || (t.id > prev_id && t.head > prev_head),
                           "fold_type_order");
            selected += t.freq;
            groups += 1;
            rmqv += 2 * online59::next_pow2_59(t.freq);
            prev_id = t.id;
            prev_head = t.head;
        }
        bt.selected_ranks = selected;
        bt.groups = groups;
        bt.rmq_values = rmqv;
        bt.base_ranks = bt.extra_only = bt.records = 0;
        bt.cursor = 0;
        sel_counts[b] = selected;
        st.selected_ranks += selected;
        st.groups += groups;
        st.rmq_values += rmqv;
    }

    // Bounded sampled type-id block index for pred membership.  The block
    // width is chosen from the total active-band index credit; each block
    // slice is an exact lower-bound range in the band's sorted types.
    U max_types = 0;
    for (const auto& bt : targets) max_types = std::max<U>(max_types, U(bt.lv->types.size()));
    const U idx_width = max_types <= 0xffffffffull ? 4 : 8;
    U idx_block = 1;
    unsigned idx_shift = 0;
    auto total_index_bytes = [&](U blk) -> Big {
        const U blocks = (k + blk - 1) / blk;
        return Big(B) * Big(blocks + 1) * Big(idx_width);
    };
    while (total_index_bytes(idx_block) > Big(cfg.type_index_credit_bytes) &&
           idx_block < (U(1) << 40)) {
        idx_block <<= 1;
        ++idx_shift;
    }
    online59::need(total_index_bytes(idx_block) <= Big(cfg.type_index_credit_bytes),
                   "fold_type_index_credit");
    st.type_index_credit_bytes = cfg.type_index_credit_bytes;
    st.type_index_block = idx_block;
    st.type_index_bytes = 0;
    for (size_t b = 0; b < B; ++b) {
        BandTarget& bt = targets[b];
        const auto& types = bt.lv->types;
        const U blocks = (k + idx_block - 1) / idx_block;
        bt.type_index.resize(size_t(blocks + 1));
        bt.type_block_shift = idx_shift;
        size_t ti = 0;
        for (U blk = 0; blk <= blocks; ++blk) {
            const U bound = blk * idx_block;
            while (ti < types.size() && types[ti].id < bound) ++ti;
            bt.type_index[size_t(blk)] = U(ti);
        }
        bt.type_index.shrink_to_fit();
        st.type_index_bytes += U(bt.type_index.size()) * idx_width;
    }
    online59::need(st.type_index_bytes <= cfg.type_index_credit_bytes,
                   "fold_type_index_credit");

    std::vector<FoldEvent> ev;
    std::vector<U> rank_mask;

    auto describe_chunk = [&](U c, U& lo, U& hi_excl, U& hi_eff,
                              U& nranks, U& span) {
        lo = c * cfg.chunk_ranks + 1;
        hi_excl = std::min<U>(m + 1, lo + cfg.chunk_ranks);
        nranks = hi_excl - lo;
        hi_eff = (hi_excl <= m) ? hi_excl : m;
        span = hi_eff - lo + 1;
    };

    auto check_credit = [&](U span) {
        const Big need = Big(span) * sizeof(FoldEvent) + Big(span) * sizeof(U);
        online59::need(need <= Big(cfg.chunk_credit_bytes), "rank_chunk_credit");
        st.chunk_event_bytes_peak = std::max<U>(st.chunk_event_bytes_peak,
                                                U(span) * sizeof(FoldEvent));
        st.chunk_mask_bytes_peak = std::max<U>(st.chunk_mask_bytes_peak,
                                               U(span) * sizeof(U));
        st.chunk_bytes_peak = std::max<U>(st.chunk_bytes_peak,
            U(span) * sizeof(FoldEvent) + U(span) * sizeof(U));
    };

    auto pred_mask_for = [&](const FoldEvent& e, U lo, U hi_eff,
                             const std::vector<U>& mask) -> U {
        ++st.pred_mask_lookups;
        return mask_for_rank_or_type(targets, e.pred_rank, e.pred_type,
                                     lo, hi_eff, mask, st);
    };
    auto compute_need = [&](size_t i, U span, const std::vector<U>& mask,
                            U pred, U pred_next, U& need, U& base) {
        const U cur = mask[i];
        const bool has_next = (i + 1 < size_t(span));
        const U nxt = has_next ? mask[i + 1] : 0;
        need = cur | nxt | pred | (has_next ? pred_next : 0);
        base = cur | nxt;
    };

    // ---- pass 1: exact per-band closure counts, no record/mask retention ----
    const double t1 = now_s();
    st.event_passes = 1;
    producer.begin_pass();
    std::vector<size_t> mask_cursor(B, 0);
    for (U c = 0; c < st.chunk_count; ++c) {
        U lo = 0, hi_excl = 0, hi_eff = 0, nranks = 0, span = 0;
        describe_chunk(c, lo, hi_excl, hi_eff, nranks, span);
        check_credit(span);
        producer.produce_chunk(lo, hi_eff, ev);
        rank_mask.assign(size_t(span), 0);
        for (size_t b = 0; b < B; ++b)
            mark_band_chunk(targets[b], mask_cursor[b], unsigned(b),
                            lo, hi_eff, rank_mask);
        U pred_cur = span ? pred_mask_for(ev[0], lo, hi_eff, rank_mask) : 0;
        for (U i = 0; i < nranks; ++i) {
            U pred_next = 0;
            if (i + 1 < span)
                pred_next = pred_mask_for(ev[size_t(i + 1)], lo, hi_eff, rank_mask);
            U need = 0, base = 0;
            compute_need(size_t(i), span, rank_mask, pred_cur, pred_next,
                         need, base);
            st.need_bits += U(__builtin_popcountll(need));
            st.base_bits += U(__builtin_popcountll(base));
            U x = need;
            while (x) {
                const unsigned b = unsigned(__builtin_ctzll(x));
                ++rec_counts[b];
                if ((base >> b) & 1) ++base_counts[b];
                else ++extra_counts[b];
                x &= x - 1;
            }
            pred_cur = pred_next;
        }
        ++st.chunks_processed;
    }
    st.pass1_s = now_s() - t1;

    for (size_t b = 0; b < B; ++b) {
        targets[b].records = rec_counts[b];
        targets[b].base_ranks = base_counts[b];
        targets[b].extra_only = extra_counts[b];
        st.records += rec_counts[b];
        st.base_ranks += base_counts[b];
        st.extra_only_ranks += extra_counts[b];
        online59::need(sel_counts[b] <= base_counts[b] &&
                       base_counts[b] + extra_counts[b] == rec_counts[b],
                       "fold_count_partition");
    }

    // Reserve the exact band-local View capacities (no closure vector).
    for (size_t b = 0; b < B; ++b) {
        BandTarget& bt = targets[b];
        auto& lv = *bt.lv;
        lv.ranks.clear();
        lv.sel_ranks.clear();
        lv.head_ranks.clear();
        lv.group_rmq_refs.clear();
        lv.group_rmq_data.clear();
        lv.ranks.reserve(size_t(bt.records));
        lv.sel_ranks.reserve(size_t(bt.selected_ranks));
        lv.head_ranks.reserve(lv.types.size());
        for (const auto& t : lv.types) lv.head_ranks.push_back(t.head);
        const U rmqv = lv.total_group_rmq_values();
        online59::need(rmqv == bt.rmq_values, "fold_rmq_total");
        lv.group_rmq_refs.assign(lv.types.size(), superband::SuperbandView::GroupRmqRef{});
        lv.group_rmq_data.reserve(size_t(rmqv));
        bt.cursor = 0;
        const U meta = lv.narrow_bytes();
        bt.lv->local_control_bytes = meta;
        st.metadata_reserved += meta;
        online59::need(st.metadata_reserved <= cfg.metadata_credit_bytes,
                       "fold_metadata_credit");
    }

    // ---- pass 2: route directly into each band-local View in rank order ----
    const double t2 = now_s();
    st.event_passes = 2;
    producer.begin_pass();
    online59::StreamWriteStats61 rawst;
    online59::RawPageCache61 cache;
    cache.open(raw, n, cfg.raw_lce_page_bytes, cfg.raw_lce_credit_bytes, rawst);
    U prev_need = 0, prev_pos = 0, prev_rank = 0;
    std::fill(mask_cursor.begin(), mask_cursor.end(), 0);
    for (U c = 0; c < st.chunk_count; ++c) {
        U lo = 0, hi_excl = 0, hi_eff = 0, nranks = 0, span = 0;
        describe_chunk(c, lo, hi_excl, hi_eff, nranks, span);
        check_credit(span);
        producer.produce_chunk(lo, hi_eff, ev);
        rank_mask.assign(size_t(span), 0);
        for (size_t b = 0; b < B; ++b)
            mark_band_chunk(targets[b], mask_cursor[b], unsigned(b),
                            lo, hi_eff, rank_mask);
        U pred_cur = span ? pred_mask_for(ev[0], lo, hi_eff, rank_mask) : 0;
        for (U i = 0; i < nranks; ++i) {
            const U r = lo + i;
            const FoldEvent& e = ev[size_t(i)];
            U pred_next = 0;
            if (i + 1 < span)
                pred_next = pred_mask_for(ev[size_t(i + 1)], lo, hi_eff, rank_mask);
            U need = 0, base = 0;
            compute_need(size_t(i), span, rank_mask, pred_cur, pred_next,
                         need, base);
            pred_cur = pred_next;
            const bool pair = r > 1 && (need & prev_need) != 0;
            U plcp_val = 0;
            if (pair) {
                if (prev_pos == e.pos) plcp_val = n - e.pos;
                else plcp_val = cache.lce(e.pos, prev_pos, st.lce_calls, st.lce_bytes);
                online59::need(plcp_val <= n, "fold_plcp_extent");
            }
            const U selected_mask = rank_mask[size_t(i)];
            U x = need;
            while (x) {
                const unsigned b = unsigned(__builtin_ctzll(x));
                const U bit = U(1) << b;
                BandTarget& bt = targets[b];
                auto& lv = *bt.lv;
                const bool sel = (selected_mask & bit) != 0;
                auto& types = lv.types;
                size_t& ci = bt.cursor;
                while (ci < types.size() &&
                       types[ci].head + types[ci].freq <= r) ++ci;
                superband::RankRec rec;
                rec.rank = r;
                rec.ordinal = e.ordinal;
                rec.pos = e.pos;
                rec.succ = e.succ;
                rec.type_id = e.type_id;
                const bool known = (r == 1) || ((prev_need & bit) != 0);
                if (sel) {
                    online59::need(ci < types.size() && types[ci].head <= r &&
                                   r < types[ci].head + types[ci].freq,
                                   "fold_selected_group_missing");
                    online59::need(types[ci].id == e.type_id,
                                   "fold_selected_type_mismatch");
                    rec.selected = true;
                    rec.type_index = ci;
                    rec.group_head = types[ci].head;
                    rec.group_end = types[ci].head + types[ci].freq;
                    rec.sel_index = lv.sel_ranks.size();
                    lv.sel_ranks.push_back(r);
                    online59::need(known, "fold_selected_plcp_missing");
                    rec.plcp = plcp_val;
                    rec.plcp_known = true;
                } else if (known) {
                    rec.plcp = plcp_val;
                    rec.plcp_known = true;
                }
                lv.ranks.push_back(rec);
                x &= x - 1;
            }
            prev_need = need;
            prev_pos = e.pos;
            prev_rank = r;
        }
        ++st.chunks_processed;
    }
    (void)prev_rank;
    st.pass2_s = now_s() - t2;
    st.raw_page_loads = cache.page_loads();
    st.raw_page_bytes = cache.page_bytes_read();
    st.raw_cache_bytes = cache.cache_bytes();
    st.raw_page_bytes_cfg = cfg.raw_lce_page_bytes;
    st.raw_credit_bytes_cfg = cfg.raw_lce_credit_bytes;

    // ---- finalize each local View: exact group RMQ, metadata bytes ----
    const double tb = now_s();
    st.metadata_bytes = 0;
    for (size_t b = 0; b < B; ++b) {
        BandTarget& bt = targets[b];
        auto& lv = *bt.lv;
        online59::need(lv.ranks.size() == bt.records, "fold_record_count");
        if (lv.sel_ranks.size() != bt.selected_ranks) {
            char detail[128];
            std::snprintf(detail, sizeof detail, "band=%zu got=%zu want=%" PRIu64,
                          b, lv.sel_ranks.size(), bt.selected_ranks);
            online59::need(false, "fold_selected_rank_count", detail);
        }
        for (size_t i = 0; i < lv.ranks.size(); ++i) {
            const auto& rec = lv.ranks[i];
            online59::need(rec.rank >= 1 && rec.rank <= m &&
                           rec.ordinal < m && rec.pos < n && rec.succ <= m &&
                           rec.type_id < k, "fold_record_extent");
            online59::need(i == 0 || lv.ranks[i - 1].rank < rec.rank,
                           "fold_record_rank_order");
        }
        lv.build_all_group_rmq();
        online59::need(lv.group_rmq_data.size() == bt.rmq_values,
                       "fold_group_rmq_values");
        lv.local_control_bytes = lv.narrow_bytes();
        lv.fill_stats();
        st.metadata_bytes += lv.local_control_bytes;
    }
    st.build_s = now_s() - tb;
    st.prod = producer.stats();
    st.stream_scans = st.prod.passes;
    st.stream_events = st.prod.events;
    st.stream_bytes = st.prod.column_bytes + st.prod.parse_bytes +
                      st.prod.inverse_value_bytes;
    st.total_s = now_s() - t_all;
    return st;
}

struct OracleCompare {
    bool counts_equal = false, records_equal = false, groups_equal = false;
    U oracle_records = 0, oracle_groups = 0, oracle_rmq_values = 0;
    U oracle_raw_lce_calls = 0, oracle_raw_lce_bytes = 0;
};

static OracleCompare compare_view_with_oracle(
    const std::string& cols, const std::string& raw, U n, U m, U k,
    U terminal_type, const online59::WidthIndex59& wi,
    const BandTarget& bt) {
    const auto& lv = *bt.lv;
    std::vector<online59::UnionType59> utypes;
    utypes.reserve(lv.types.size());
    for (const auto& t : lv.types) utypes.push_back({t.id, t.head, t.freq});
    std::vector<rankcache::Record> orecs;
    std::vector<rankcache::Group> ogroups;
    online59::RankClosureStats59 ost;
    online59::rank_closure_online(cols, raw, n, m, k, terminal_type, wi, utypes,
                                  true, true, true, orecs, ogroups, ost);
    OracleCompare oc;
    oc.oracle_records = ost.records;
    oc.oracle_groups = ost.groups;
    oc.oracle_rmq_values = ost.rmq_values;
    oc.oracle_raw_lce_calls = ost.raw_lce_calls;
    oc.oracle_raw_lce_bytes = ost.raw_lce_bytes;
    oc.counts_equal =
        bt.selected_ranks == ost.selected_ranks &&
        bt.base_ranks == ost.base_ranks &&
        bt.extra_only == ost.extra_only_ranks &&
        bt.records == ost.records && lv.ranks.size() == ost.records &&
        bt.groups == ost.groups && bt.rmq_values == ost.rmq_values;
    oc.records_equal = orecs.size() == lv.ranks.size();
    if (oc.records_equal) {
        for (size_t i = 0; i < orecs.size(); ++i) {
            const auto& a = orecs[i];
            const auto& v = lv.ranks[i];
            if (a.rank != v.rank || a.ordinal != v.ordinal ||
                a.position != v.pos || a.successor != v.succ ||
                a.type_id != v.type_id || a.plcp_valid != v.plcp_known ||
                (a.plcp_valid && a.plcp != v.plcp)) {
                oc.records_equal = false;
                break;
            }
        }
    }
    const U fb = rankcache::field_bytes_for(n, m, k, terminal_type);
    const U oracle_sentinel = rankcache::plcp_sentinel(fb);
    oc.groups_equal = ogroups.size() == lv.types.size() &&
                      lv.group_rmq_refs.size() == lv.types.size();
    if (oc.groups_equal) {
        for (size_t ti = 0; ti < lv.types.size(); ++ti) {
            const auto& t = lv.types[ti];
            const auto& g = ogroups[ti];
            if (g.type_id != t.id || g.head != t.head || g.freq != t.freq) {
                oc.groups_equal = false;
                break;
            }
            const auto& ref = lv.group_rmq_refs[ti];
            if (!ref.base || ref.off + 2 * ref.base > lv.group_rmq_data.size() ||
                g.tree.size() != 2 * ref.base) {
                oc.groups_equal = false;
                break;
            }
            for (size_t q = 0; q < g.tree.size(); ++q) {
                const U want = g.tree[q] == oracle_sentinel ? UINT64_MAX : g.tree[q];
                if (lv.group_rmq_data[size_t(ref.off) + q] != want) {
                    oc.groups_equal = false;
                    break;
                }
            }
            if (!oc.groups_equal) break;
        }
    }
    return oc;
}

static void print_rss(const char* tag) {
    struct rusage ru {};
    unsigned long long vmhwm = 0, vmrss = 0;
    if (FILE* f = std::fopen("/proc/self/status", "r")) {
        char line[160];
        while (std::fgets(line, sizeof line, f)) {
            unsigned long long v = 0;
            if (std::sscanf(line, "VmHWM: %llu kB", &v) == 1) vmhwm = v;
            else if (std::sscanf(line, "VmRSS: %llu kB", &v) == 1) vmrss = v;
        }
        std::fclose(f);
    }
    if (!getrusage(RUSAGE_SELF, &ru))
        std::fprintf(stderr,
            "%s maxrss_kib=%llu vmhwm_kib=%llu vmrss_kib=%llu minflt=%llu majflt=%llu "
            "user_s=%.6f sys_s=%.6f\n",
            tag, (unsigned long long)ru.ru_maxrss, vmhwm, vmrss,
            (unsigned long long)ru.ru_minflt, (unsigned long long)ru.ru_majflt,
            double(ru.ru_utime.tv_sec) + double(ru.ru_utime.tv_usec) * 1e-6,
            double(ru.ru_stime.tv_sec) + double(ru.ru_stime.tv_usec) * 1e-6);
}

static void print_fold_line(const char* tag, const FoldStats& st) {
    std::fprintf(stderr,
        "%s bands=%" PRIu64 " chunk_ranks=%" PRIu64 " chunk_count=%" PRIu64
        " chunks_processed=%" PRIu64 " event_passes=%" PRIu64 " stream_scans=%" PRIu64
        " stream_events=%" PRIu64 " stream_bytes=%" PRIu64
        " chunk_event_bytes_peak=%" PRIu64 " chunk_mask_bytes_peak=%" PRIu64
        " chunk_bytes_peak=%" PRIu64 " chunk_credit_bytes=%" PRIu64
        " chunk_event_size=%" PRIu64
        " selected_ranks=%" PRIu64 " base_ranks=%" PRIu64 " extra_only=%" PRIu64
        " records=%" PRIu64 " groups=%" PRIu64 " rmq_values=%" PRIu64
        " metadata_bytes=%" PRIu64 " metadata_reserved=%" PRIu64
        " lce_calls=%" PRIu64 " lce_bytes=%" PRIu64
        " raw_page_loads=%" PRIu64 " raw_page_bytes=%" PRIu64
        " raw_cache_bytes=%" PRIu64 " raw_page_bytes_cfg=%" PRIu64
        " raw_credit_bytes_cfg=%" PRIu64
        " pred_membership_probes=%" PRIu64 " pred_mask_lookups=%" PRIu64
        " type_index_bytes=%" PRIu64 " type_index_credit_bytes=%" PRIu64
        " type_index_block=%" PRIu64 " type_index_bsearch_comparisons=%" PRIu64
        " need_bits=%" PRIu64 " base_bits=%" PRIu64
        " prod_rank_pos_bytes=%" PRIu64 " prod_rank_successor_bytes=%" PRIu64
        " prod_rank_ordinal_bytes=%" PRIu64 " prod_parse_bytes=%" PRIu64
        " prod_inverse_value_bytes=%" PRIu64 " prod_inverse_lookups=%" PRIu64
        " prod_inverse_page_loads=%" PRIu64 " prod_inverse_page_bytes=%" PRIu64
        " prod_inverse_cache_bytes=%" PRIu64 " prod_inverse_cache_cap_bytes=%" PRIu64
        " prod_inverse_page_bytes_cfg=%" PRIu64 " prod_inverse_credit_bytes_cfg=%" PRIu64
        " pass1_s=%.6f pass2_s=%.6f build_s=%.6f total_s=%.6f\n",
        tag, st.bands, st.chunk_ranks, st.chunk_count, st.chunks_processed,
        st.event_passes, st.stream_scans, st.stream_events, st.stream_bytes,
        st.chunk_event_bytes_peak, st.chunk_mask_bytes_peak, st.chunk_bytes_peak,
        st.chunk_credit_bytes, st.chunk_event_size, st.selected_ranks,
        st.base_ranks, st.extra_only_ranks, st.records, st.groups, st.rmq_values,
        st.metadata_bytes, st.metadata_reserved, st.lce_calls, st.lce_bytes,
        st.raw_page_loads, st.raw_page_bytes, st.raw_cache_bytes,
        st.raw_page_bytes_cfg, st.raw_credit_bytes_cfg,
        st.pred_membership_probes, st.pred_mask_lookups,
        st.type_index_bytes, st.type_index_credit_bytes,
        st.type_index_block, st.type_index_bsearch_comparisons,
        st.need_bits, st.base_bits,
        st.prod.rank_pos_bytes, st.prod.rank_successor_bytes,
        st.prod.rank_ordinal_bytes, st.prod.parse_bytes,
        st.prod.inverse_value_bytes, st.prod.inverse_lookups,
        st.prod.inverse_page_loads, st.prod.inverse_page_bytes,
        st.prod.inverse_cache_bytes, st.prod.inverse_cache_cap_bytes,
        st.prod.inverse_page_bytes_cfg, st.prod.inverse_credit_bytes_cfg,
        st.pass1_s, st.pass2_s, st.build_s, st.total_s);
}

} // namespace w94

static std::string arg_after(int argc, char** argv, const std::string& name,
                             const std::string& def = "") {
    for (int i = 1; i + 1 < argc; ++i) if (argv[i] == name) return argv[i + 1];
    return def;
}
static bool has_arg(int argc, char** argv, const std::string& name) {
    for (int i = 1; i < argc; ++i) if (argv[i] == name) return true;
    return false;
}
static std::vector<std::string> args_after(int argc, char** argv, const std::string& name) {
    std::vector<std::string> out;
    for (int i = 1; i < argc; ++i)
        if (argv[i] == name)
            for (int j = i + 1; j < argc && argv[j][0] != '-'; ++j)
                out.push_back(argv[j]);
    return out;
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
            if (eq == std::string::npos)
                throw std::runtime_error("state line missing '=': " + line);
            const std::string key = line.substr(0, eq);
            if (kv.count(key)) throw std::runtime_error("duplicate state key: " + key);
            kv[key] = line.substr(eq + 1);
        }
        at = eol + 1;
    }
    return kv;
}
static std::string kv_get(const std::map<std::string, std::string>& kv,
                          const std::string& key) {
    const auto it = kv.find(key);
    if (it == kv.end()) throw std::runtime_error("state missing key " + key);
    return it->second;
}
static superband::U kv_u64(const std::map<std::string, std::string>& kv,
                           const std::string& key) {
    const std::string v = kv_get(kv, key);
    char* end = nullptr;
    const unsigned long long x = std::strtoull(v.c_str(), &end, 10);
    if (v.empty() || !end || *end != '\0')
        throw std::runtime_error("state key " + key + " is not decimal: " + v);
    return superband::U(x);
}
static superband::BoundaryInput load_state_boundary(const std::string& path) {
    superband::BoundaryInput in;
    const std::map<std::string, std::string> kv = parse_kv_file(path);
    const std::string magic = kv_get(kv, "magic");
    const superband::U version = kv_u64(kv, "version");
    if (magic != superband::STATE_MAGIC)
        superband::refuse_band("superband boundary state magic '" + magic + "' version " +
            std::to_string(version) + " is incompatible; expected " +
            superband::STATE_MAGIC + " version " + std::to_string(superband::STATE_VERSION));
    if (version != superband::STATE_VERSION)
        superband::refuse_band("superband boundary state version " + std::to_string(version) +
            " is incompatible; expected " + superband::STATE_MAGIC + " version " +
            std::to_string(superband::STATE_VERSION) + " (" + path + ")");
    auto hex_of = [&](const std::string& k) { return superband::parse_hex(kv_get(kv, k)); };
    in.have_prev = true;
    in.prev_magic = magic;
    in.prev_version = version;
    in.prev_key_lo = hex_of("key_lo_hex");
    in.prev_key_hi = hex_of("key_hi_hex");
    in.prev_first_included_key = hex_of("first_included_key_hex");
    in.prev_last_included_key = hex_of("last_included_key_hex");
    in.prev_first_excluded_key = hex_of("first_excluded_key_hex");
    in.prev_last_excluded_left_key = hex_of("last_excluded_left_key_hex");
    in.prev_row_base = kv_u64(kv, "row_base");
    in.prev_rows = kv_u64(kv, "rows");
    in.prev_descriptor_rows = kv_u64(kv, "descriptor_rows");
    in.prev_first_included_type = kv_u64(kv, "first_included_type");
    in.prev_first_included_off = kv_u64(kv, "first_included_off");
    in.prev_last_included_type = kv_u64(kv, "last_included_type");
    in.prev_last_included_off = kv_u64(kv, "last_included_off");
    in.prev_first_excluded_type = kv_u64(kv, "first_excluded_type");
    in.prev_first_excluded_off = kv_u64(kv, "first_excluded_off");
    in.prev_last_excluded_left_type = kv_u64(kv, "last_excluded_left_type");
    in.prev_last_excluded_left_off = kv_u64(kv, "last_excluded_left_off");
    in.prev_last_row_pred = kv_u64(kv, "last_row_pred");
    const std::string end_boundary = kv_get(kv, "end_boundary");
    if (end_boundary != "fresh" && end_boundary != "continue")
        superband::refuse_band("superband boundary state end_boundary '" + end_boundary +
            "' is not fresh or continue; terminal/pending states cannot seed a middle superband");
    in.have_prev_end = true;
    in.prev_end_continue = (end_boundary == "continue");
    return in;
}
static superband::BoundaryInput boundary_input_from_args(int argc, char** argv) {
    superband::BoundaryInput in;
    if (has_arg(argc, argv, "--prev-state"))
        in = load_state_boundary(arg_after(argc, argv, "--prev-state"));
    if (has_arg(argc, argv, "--carry-in")) {
        in.have_carry = true;
        in.carry = superband::load_carry_header(arg_after(argc, argv, "--carry-in"));
    }
    return in;
}
static w94::U parse_u(const std::string& s, const char* what) {
    online59::need(!s.empty(), "invalid_control", what);
    w94::U x = 0;
    for (char c : s) {
        online59::need(c >= '0' && c <= '9', "invalid_control", what);
        const w94::U d = w94::U(c - '0');
        online59::need(x <= (UINT64_MAX - d) / 10, "invalid_control", what);
        x = x * 10 + d;
    }
    return x;
}

static w94::FoldConfig parse_fold_cfg(int argc, char** argv) {
    w94::FoldConfig cfg;
    if (has_arg(argc, argv, "--chunk-ranks"))
        cfg.chunk_ranks = parse_u(arg_after(argc, argv, "--chunk-ranks"), "chunk_ranks");
    if (has_arg(argc, argv, "--chunk-credit"))
        cfg.chunk_credit_bytes = parse_u(arg_after(argc, argv, "--chunk-credit"), "chunk_credit");
    if (has_arg(argc, argv, "--lce-page-bytes"))
        cfg.raw_lce_page_bytes = parse_u(arg_after(argc, argv, "--lce-page-bytes"), "lce_page_bytes");
    if (has_arg(argc, argv, "--lce-credit"))
        cfg.raw_lce_credit_bytes = parse_u(arg_after(argc, argv, "--lce-credit"), "lce_credit");
    if (has_arg(argc, argv, "--max-bands"))
        cfg.max_active_bands = parse_u(arg_after(argc, argv, "--max-bands"), "max_bands");
    if (has_arg(argc, argv, "--metadata-credit"))
        cfg.metadata_credit_bytes = parse_u(arg_after(argc, argv, "--metadata-credit"), "metadata_credit");
    if (has_arg(argc, argv, "--inverse-page-bytes"))
        cfg.inverse_page_bytes = parse_u(arg_after(argc, argv, "--inverse-page-bytes"), "inverse_page_bytes");
    if (has_arg(argc, argv, "--inverse-credit"))
        cfg.inverse_credit_bytes = parse_u(arg_after(argc, argv, "--inverse-credit"), "inverse_credit");
    if (has_arg(argc, argv, "--type-index-credit"))
        cfg.type_index_credit_bytes = parse_u(arg_after(argc, argv, "--type-index-credit"), "type_index_credit");
    return cfg;
}

struct BandGeometry {
    w94::U n = 0, m = 0, k = 0, terminal_type = 0;
};

static int cmd_route_fold(int argc, char** argv) {
    if (argc < 4) {
        std::fprintf(stderr,
            "route-fold COLS --raw RAW --compact-cols DIR --selection SEL [SEL ...] "
            "[--oracle] [--event-oracle] [--chunk-ranks N] [--chunk-credit N] "
            "[--lce-page-bytes N] [--lce-credit N] [--max-bands N] "
            "[--metadata-credit N] [--inverse-page-bytes N] [--inverse-credit N] "
            "[--type-index-credit N] [--view-scratch DIR] [--view-workers N] "
            "[--work DIR]\n");
        return 2;
    }
    const std::string cols = argv[1];
    const std::string raw = arg_after(argc, argv, "--raw");
    online59::need(!raw.empty(), "fold_raw_required");
    const std::vector<std::string> sels = args_after(argc, argv, "--selection");
    online59::need(!sels.empty(), "fold_selection_required");
    const std::string work = arg_after(argc, argv, "--work", "/tmp");
    const std::string compact_cols = arg_after(argc, argv, "--compact-cols");
    online59::need(!compact_cols.empty(), "fold_compact_cols_required");
    const std::string view_scratch = arg_after(argc, argv, "--view-scratch");
    const int view_workers = std::max(1, std::atoi(
        arg_after(argc, argv, "--view-workers", "4").c_str()));
    w94::FoldConfig cfg = parse_fold_cfg(argc, argv);
    rawview::Stop stop{nullptr, 0};
    std::vector<std::unique_ptr<superband::SuperbandView>> views;
    std::vector<w94::BandTarget> targets;
    BandGeometry geo;
    for (size_t i = 0; i < sels.size(); ++i) {
        superband::SelectionInput sel = superband::load_selection_file(sels[i]);
        online59::need(sel.valid && !sel.types.empty(), "fold_selection_invalid");
        if (i == 0) {
            geo.n = sel.mf.n; geo.m = sel.mf.m; geo.k = sel.mf.k;
            geo.terminal_type = sel.mf.terminal_type;
        } else {
            online59::need(sel.mf.n == geo.n && sel.mf.m == geo.m &&
                           sel.mf.k == geo.k &&
                           sel.mf.terminal_type == geo.terminal_type,
                           "fold_selection_geometry");
        }
        auto lv = std::make_unique<superband::SuperbandView>(
            raw, cols, sel, stop, work.c_str(), nullptr, false, false
#ifdef PFP_RANK_METADATA_CACHE
            , nullptr, nullptr
#endif
            );
        w94::BandTarget bt;
        bt.lv = lv.get();
        views.push_back(std::move(lv));
        targets.push_back(bt);
    }
    w94::ProducerConfig pcfg{cfg.inverse_page_bytes, cfg.inverse_credit_bytes};
    auto stage = w94::open_rank_event_stage(
        compact_cols, view_scratch, geo.n, geo.m, geo.k, view_workers, pcfg);
    std::fprintf(stderr,
        "W94_RANK_STAGE view_s=%.6f view_scratch_bytes=%" PRIu64
        " view_scratch_peak_bytes=%" PRIu64 " inverse_page_bytes=%" PRIu64
        " inverse_credit_bytes=%" PRIu64 " view_workers=%d\n",
        stage->view_s, stage->view_scratch_bytes,
        stage->view_scratch_peak_bytes, cfg.inverse_page_bytes,
        cfg.inverse_credit_bytes, view_workers);
    const w94::FoldStats st = w94::run_fold(
        stage->producer, cols, raw, geo.n, geo.m, geo.k,
        geo.terminal_type, cfg, targets);
    w94::print_fold_line("W94_FOLD_TOTAL", st);
    for (size_t b = 0; b < targets.size(); ++b) {
        const w94::BandTarget& bt = targets[b];
        std::fprintf(stderr,
            "W94_FOLD_BAND index=%zu types=%zu selected_ranks=%" PRIu64
            " base_ranks=%" PRIu64 " extra_only=%" PRIu64 " records=%" PRIu64
            " groups=%" PRIu64 " rmq_values=%" PRIu64 " metadata_bytes=%" PRIu64 "\n",
            b, bt.lv->types.size(), bt.selected_ranks, bt.base_ranks,
            bt.extra_only, bt.records, bt.groups, bt.rmq_values,
            bt.lv->local_control_bytes);
    }
    bool all_exact = true;
    if (has_arg(argc, argv, "--oracle")) {
        online59::WidthIndex59 wi;
        wi.load(cols, geo.k, geo.terminal_type);
        for (size_t b = 0; b < targets.size(); ++b) {
            const w94::OracleCompare oc = w94::compare_view_with_oracle(
                cols, raw, geo.n, geo.m, geo.k, geo.terminal_type, wi, targets[b]);
            const bool exact = oc.counts_equal && oc.records_equal && oc.groups_equal;
            all_exact = all_exact && exact;
            std::fprintf(stderr,
                "W94_FOLD_ORACLE_BAND index=%zu types=%zu selected_ranks=%" PRIu64
                " base_ranks=%" PRIu64 " extra_only=%" PRIu64 " records=%" PRIu64
                " groups=%" PRIu64 " rmq_values=%" PRIu64
                " oracle_records=%" PRIu64 " oracle_groups=%" PRIu64
                " oracle_rmq_values=%" PRIu64
                " oracle_raw_lce_calls=%" PRIu64 " oracle_raw_lce_bytes=%" PRIu64
                " counts_equal=%d records_equal=%d groups_equal=%d exact=%d\n",
                b, targets[b].lv->types.size(), targets[b].selected_ranks,
                targets[b].base_ranks, targets[b].extra_only, targets[b].records,
                targets[b].groups, targets[b].rmq_values, oc.oracle_records,
                oc.oracle_groups, oc.oracle_rmq_values, oc.oracle_raw_lce_calls,
                oc.oracle_raw_lce_bytes, int(oc.counts_equal),
                int(oc.records_equal), int(oc.groups_equal), int(exact));
        }
        std::fprintf(stderr, "W94_FOLD_ORACLE all_exact=%d bands=%zu\n",
                     int(all_exact), targets.size());
    }
    if (has_arg(argc, argv, "--event-oracle")) {
        online59::WidthIndex59 wi;
        wi.load(cols, geo.k, geo.terminal_type);
        const std::vector<w94::FoldEvent> oracle =
            w94::build_legacy_event_oracle(cols, wi, geo.n, geo.m, geo.k);
        const w94::EventOracleStats es =
            w94::verify_producer_events(stage->producer, oracle, geo.m, cfg.chunk_ranks);
        std::fprintf(stderr,
            "W94_EVENT_ORACLE checked=%" PRIu64 " mismatches=%" PRIu64
            " exact=%d events=%" PRIu64 " passes_including_oracle=%" PRIu64
            " column_bytes=%" PRIu64 " parse_bytes=%" PRIu64
            " inverse_page_loads=%" PRIu64 " inverse_page_bytes=%" PRIu64 "\n",
            es.checked, es.mismatches, int(es.mismatches == 0 && es.checked == geo.m),
            es.checked, es.producer.passes, es.producer.column_bytes,
            es.producer.parse_bytes, es.producer.inverse_page_loads,
            es.producer.inverse_page_bytes);
        all_exact = all_exact && es.mismatches == 0 && es.checked == geo.m;
    }
    w94::print_rss("W94_FOLD_RSS");
    return ((has_arg(argc, argv, "--oracle") || has_arg(argc, argv, "--event-oracle")) && !all_exact) ? 1 : 0;
}

// ---- band-local emit over the directly folded View ------------------------

struct RowEdges {
    bool have_desc_first = false, have_last = false;
    w94::U first_desc_p = 0, first_desc_b = 0;
    w94::U last_p = 0, last_b = 0;
};

struct RowStreamSink {
    w94::U& rows;
    w94::U limit;
    RowEdges* edges = nullptr;
    RowStreamSink(w94::U& r, w94::U lim, RowEdges* e = nullptr) : rows(r), limit(lim), edges(e) {}
    static void unpack(const finiteemit::Row& r, w94::U& p, w94::U& h, unsigned& b) {
        p = w94::U(r.p) | (w94::U((r.tag >> 9) & 2047) << 32);
        h = w94::U(r.h) | (w94::U((r.tag >> 20) & 2047) << 32);
        b = unsigned(r.tag & 511);
        (void)h;
    }
    void put(const finiteemit::Row& r, const uint8_t*, w94::U) {
        w94::U p = 0, h = 0; unsigned b = 0;
        unpack(r, p, h, b);
        if (edges) {
            if (!edges->have_desc_first) {
                edges->have_desc_first = true; edges->first_desc_p = p; edges->first_desc_b = b;
            }
            edges->have_last = true; edges->last_p = p; edges->last_b = b;
        }
        if (rows < limit) {
            const ssize_t z = ::write(STDOUT_FILENO, &r, sizeof(r));
            if (z != ssize_t(sizeof(r))) { std::perror("write rows"); std::_Exit(1); }
        }
        ++rows;
    }
    void put(const finiteemit::Row& r) { put(r, nullptr, 0); }
    void put_sentinel(const finiteemit::Row& r) {
        if (rows < limit) {
            const ssize_t z = ::write(STDOUT_FILENO, &r, sizeof(r));
            if (z != ssize_t(sizeof(r))) { std::perror("write sentinel"); std::_Exit(1); }
        }
        ++rows;
    }
    void put_byte(unsigned) { ++rows; }
    void finish() {}
};

template<class EmitT>
static void expand_emit_stream(EmitT& emit, finiteemit::SlotArena& arena,
                               finiteemit::SlotArena& sort_tmp,
                               finiteemit::Marks& marks, w94::U limit,
                               w94::U& rows_out, bool emit_sentinel,
                               finiteemit::Span init_prev = {},
                               RowEdges* edges = nullptr) {
    using E = std::remove_reference_t<EmitT>;
    rows_out = 0;
    RowStreamSink sink(rows_out, limit, edges);
    if (emit_sentinel) sink.put_sentinel(finiteemit::row(emit.n, 0, emit.v.end_predecessor()));
    finiteemit::Span chain = init_prev;
    finiteemit::Counts total;
    for (w94::U j = 0; j < emit.plan.jobs.size() && rows_out < limit; ++j) {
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

static int cmd_emit_fold(int argc, char** argv) {
    if (argc < 5) {
        std::fprintf(stderr,
            "emit-fold RAW COLS KEYHI_HEX --selection SEL --compact-cols DIR "
            "[--key-lo HEX] [--prev-state P] [--carry-in C] [--workers N] [--grant N] "
            "[--work DIR] [--chunk-ranks N] [--chunk-credit N] "
            "[--lce-page-bytes N] [--lce-credit N] [--metadata-credit N] "
            "[--inverse-page-bytes N] [--inverse-credit N] [--type-index-credit N] "
            "[--view-scratch DIR] [--view-workers N] [--event-oracle]\n");
        return 2;
    }
    const std::string raw = argv[1], cols = argv[2];
    const std::vector<uint8_t> hi = superband::parse_hex(argv[3]);
    const std::string sel_path = arg_after(argc, argv, "--selection");
    online59::need(!sel_path.empty(), "fold_selection_required");
    const int workers = std::max(1, std::atoi(arg_after(argc, argv, "--workers", "4").c_str()));
    const w94::U grant = std::strtoull(
        arg_after(argc, argv, "--grant", std::to_string(w94::U(1) << 30)).c_str(),
        nullptr, 10);
    const std::string work = arg_after(argc, argv, "--work", "/tmp");
    const std::string compact_cols = arg_after(argc, argv, "--compact-cols");
    online59::need(!compact_cols.empty(), "fold_compact_cols_required");
    const std::string view_scratch = arg_after(argc, argv, "--view-scratch");
    const int view_workers = std::max(1, std::atoi(
        arg_after(argc, argv, "--view-workers", "4").c_str()));
    w94::FoldConfig cfg = parse_fold_cfg(argc, argv);
    const double t0 = w94::now_s();
    superband::SelectionInput sel = superband::load_selection_file(sel_path);
    online59::need(sel.valid && !sel.types.empty(), "fold_selection_invalid");
    superband::BoundaryInput in = boundary_input_from_args(argc, argv);
    const bool have_boundary = has_arg(argc, argv, "--prev-state") ||
                               has_arg(argc, argv, "--carry-in");
    online59::need(sel.key_lo.empty() || have_boundary,
                   "fold_middle_band_requires_boundary_state");
    (void)hi;
    rawview::Stop stop{nullptr, 0};
    // Open the band view WITHOUT the legacy rank-map build; the direct fold
    // fills the exact band-local rank metadata in rank order.
    auto lvp = std::make_unique<superband::SuperbandView>(
        raw, cols, sel, stop, work.c_str(),
        have_boundary ? &in : nullptr, !sel.key_lo.empty(), false
#ifdef PFP_RANK_METADATA_CACHE
        , nullptr, nullptr
#endif
        );
    superband::SuperbandView& lv = *lvp;
    std::vector<w94::BandTarget> targets(1);
    targets[0].lv = lvp.get();
    w94::ProducerConfig pcfg{cfg.inverse_page_bytes, cfg.inverse_credit_bytes};
    auto stage = w94::open_rank_event_stage(
        compact_cols, view_scratch, sel.mf.n, sel.mf.m, sel.mf.k,
        view_workers, pcfg);
    std::fprintf(stderr,
        "W94_RANK_STAGE view_s=%.6f view_scratch_bytes=%" PRIu64
        " view_scratch_peak_bytes=%" PRIu64 " inverse_page_bytes=%" PRIu64
        " inverse_credit_bytes=%" PRIu64 " view_workers=%d\n",
        stage->view_s, stage->view_scratch_bytes,
        stage->view_scratch_peak_bytes, cfg.inverse_page_bytes,
        cfg.inverse_credit_bytes, view_workers);
    const w94::FoldStats fst = w94::run_fold(
        stage->producer, cols, raw, sel.mf.n, sel.mf.m, sel.mf.k,
        sel.mf.terminal_type, cfg, targets);
    w94::print_fold_line("W94_EMIT_FOLD", fst);
    if (has_arg(argc, argv, "--event-oracle")) {
        online59::WidthIndex59 wi;
        wi.load(cols, sel.mf.k, sel.mf.terminal_type);
        const std::vector<w94::FoldEvent> oracle =
            w94::build_legacy_event_oracle(cols, wi, sel.mf.n, sel.mf.m, sel.mf.k);
        const w94::EventOracleStats es = w94::verify_producer_events(
            stage->producer, oracle, sel.mf.m, cfg.chunk_ranks);
        std::fprintf(stderr,
            "W94_EVENT_ORACLE checked=%" PRIu64 " mismatches=%" PRIu64
            " exact=%d events=%" PRIu64 " passes_including_oracle=%" PRIu64
            " column_bytes=%" PRIu64 " parse_bytes=%" PRIu64
            " inverse_page_loads=%" PRIu64 " inverse_page_bytes=%" PRIu64 "\n",
            es.checked, es.mismatches, int(es.mismatches == 0 && es.checked == sel.mf.m),
            es.checked, es.producer.passes, es.producer.column_bytes,
            es.producer.parse_bytes, es.producer.inverse_page_loads,
            es.producer.inverse_page_bytes);
        if (es.mismatches || es.checked != sel.mf.m) return 1;
    }
    const double t_route = w94::now_s();
    using LocalRoute = route64::BasicRoute<superband::SuperbandView>;
    using LocalEmit = finiteemit::EmitT<LocalRoute, superband::SuperbandView>;
    const auto& mf = lv.manifest();
    finiteemit::Span init_prev{};
    if (!sel.key_lo.empty()) {
        superband::require(in.have_prev,
                           "emit-fold middle slice needs --prev-state");
        w94::U koff = 0, klen = 0; bool kterm = false;
        lv.descriptor_span(in.prev_last_included_type, in.prev_last_included_off,
                           koff, klen, kterm);
        superband::require(superband::key_cmp(lv.vocab + koff, klen,
            in.prev_last_included_key.data(),
            w94::U(in.prev_last_included_key.size())) == 0,
            "previous state's last included key differs from its descriptor span");
        init_prev = finiteemit::Span{koff, klen, kterm};
    }
    LocalRoute ix(lv, lv.vocab, mf.n, mf.m, workers, stop);
    ix.row_total = mf.descriptor_rows;
    const w94::U budget_slots = std::max<w94::U>(1, mf.descriptor_count);
    const w94::U target = budget_slots;
    const w94::U max_slots = budget_slots;
    LocalRoute::Disjoint budget{grant, budget_slots};
    const std::string ppath = work + "/band-local-postings";
    ix.build(ppath.c_str(), target, grant, 0, &budget);
    const double t_routephase = w94::now_s();
    LocalEmit emit(ix);
    emit.plan.local_passes = true;
    emit.prepare(max_slots, grant, true, false, 0, nullptr);
    finiteemit::SlotArena arena, sort_tmp;
    arena.resize(emit.slots); sort_tmp.resize(emit.slots);
    finiteemit::Marks marks(lv.m, work.c_str());
    const double t_prepare = w94::now_s();
    w94::U rows = 0;
    RowEdges edges;
    expand_emit_stream(emit, arena, sort_tmp, marks, ~w94::U(0), rows,
                       mf.row0_included, init_prev, &edges);
    const double t_end = w94::now_s();
    if (rows != mf.rows) {
        std::fprintf(stderr, "W94_EMIT_FOLD_FAIL rows=%" PRIu64 " expected=%" PRIu64 "\n",
                     rows, mf.rows);
        return 1;
    }
    superband::require(edges.have_desc_first && edges.first_desc_b == mf.first_descriptor_row_pred,
        "emitted first descriptor row predecessor disagrees with manifest edge prediction");
    superband::require(edges.have_last && edges.last_b == mf.last_row_pred,
        "emitted last row predecessor disagrees with manifest edge prediction");
    std::fprintf(stderr,
        "SUPERBAND_EMIT_LOCAL rows=%" PRIu64 " descriptors=%" PRIu64 " bands=%" PRIu64
        " jobs=%zu slots=%" PRIu64 " target=%" PRIu64 " planned=%" PRIu64 " pages=%" PRIu64
        " local_base_pages=%" PRIu64 " refine_parents=%" PRIu64 " refine_splits=%" PRIu64
        " refine_unary=%" PRIu64 " refine_keep=%" PRIu64
        " row_base=%" PRIu64 " row_end=%" PRIu64 " run_base=%" PRIu64 " row0_included=%d"
        " view_s=%.6f route_s=%.6f prepare_s=%.6f expand_s=%.6f total_s=%.6f"
        " local_metadata_bytes=%" PRIu64 " local_scratch_bytes=%" PRIu64
        " pages_bytes=%" PRIu64 " posting_extent=%" PRIu64 " posting_peak=%" PRIu64
        " posting_wire=%" PRIu64 " arena_bytes=%" PRIu64 " marks_bytes=%" PRIu64
        " raw_lce_calls=%" PRIu64 " raw_lce_bytes=%" PRIu64 " local_lce_calls=%" PRIu64
        " outside_position_reads=%" PRIu64 " outside_prev_lcp_calls=%" PRIu64
        " sort_pairs=%" PRIu64 " sort_textcmp=%" PRIu64
        " first_desc_p=%" PRIu64 " first_desc_pred=%" PRIu64
        " last_p=%" PRIu64 " last_pred=%" PRIu64
        " scan_s=%.6f rank_map_s=%.6f edge_s=%.6f open_s=%.6f"
        " fold_total_s=%.6f fold_pass1_s=%.6f fold_pass2_s=%.6f"
        " fold_chunk_bytes_peak=%" PRIu64 " fold_stream_scans=%" PRIu64
        " fold_lce_calls=%" PRIu64 " fold_lce_bytes=%" PRIu64
        " fold_lce_credit=%" PRIu64 " paged_gate=0 parallel_gate=0 lookahead_env=0\n",
        rows, mf.descriptor_count, ix.band_count(), emit.plan.jobs.size(), emit.slots,
        target, emit.plan.jobs.size(), ix.pages.count, w94::U(lv.head_count()),
        ix.refine_parents, ix.refine_splits, ix.refine_unary, ix.refine_keep,
        mf.row_base, mf.row_end, mf.run_base, int(mf.row0_included),
        t_route - t0, t_routephase - t_route, t_prepare - t_routephase,
        t_end - t_prepare, t_end - t0,
        lv.metadata_bytes(), lv.scratch_bytes(),
        w94::U(ix.pages.flags_mem.size + ix.pages.dir_mem.size),
        ix.posting_extent, ix.posting_peak, ix.wire,
        w94::U(2 * sizeof(finiteemit::Slot) * emit.slots),
        w94::U(finiteemit::Marks::bytes(lv.m)),
        lv.raw_lce_calls, lv.raw_lce_bytes, lv.local_lce_calls, lv.outside_position_reads,
        lv.outside_prev_lcp_calls, emit.totals.keycmp, emit.totals.textcmp,
        edges.first_desc_p, edges.first_desc_b, edges.last_p, edges.last_b,
        lv.scan_s, lv.rank_s, lv.edge_s, lv.open_s,
        fst.total_s, fst.pass1_s, fst.pass2_s, fst.chunk_bytes_peak,
        fst.stream_scans, fst.lce_calls, fst.lce_bytes, fst.raw_credit_bytes_cfg);
    w94::print_rss("W94_EMIT_RSS");
    return 0;
}

int main(int argc, char** argv) {
    const char* g1 = std::getenv("PFP_LEXICAL_SUPERBAND");
    if (!g1 || g1[0] != '1') {
        std::fprintf(stderr, "band_local_fold_lab refused: runtime gate PFP_LEXICAL_SUPERBAND=1 required\n");
        return 75;
    }
    const char* g2 = std::getenv("PFP_RANK_METADATA_CACHE");
    if (!g2 || g2[0] != '1') {
        std::fprintf(stderr, "band_local_fold_lab refused: runtime gate PFP_RANK_METADATA_CACHE=1 required\n");
        return 75;
    }
    const char* g3 = std::getenv("PFP_ONLINE_RADIX_RANK");
    if (!g3 || g3[0] != '1') {
        std::fprintf(stderr, "band_local_fold_lab refused: runtime gate PFP_ONLINE_RADIX_RANK=1 required\n");
        return 75;
    }
    if (argc < 2) {
        std::fprintf(stderr, "usage: band_local_fold_lab route-fold|emit-fold ...\n");
        return 2;
    }
    try {
        const std::string cmd = argv[1];
        if (cmd == "route-fold") return cmd_route_fold(argc - 1, argv + 1);
        if (cmd == "emit-fold") return cmd_emit_fold(argc - 1, argv + 1);
        std::fprintf(stderr, "unknown command %s\n", cmd.c_str());
        return 2;
    } catch (const std::exception& e) {
        std::fprintf(stderr, "band_local_fold_lab exception: %s\n", e.what());
        return 75;
    }
}
