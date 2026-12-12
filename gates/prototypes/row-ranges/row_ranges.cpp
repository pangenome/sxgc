// Reference row-former (Step 1b): production-shaped LCP for every row class.
//
// Reads the builder's derived columns (parse.u64, phrases.ref, inverse,
// vocab) and forms final byte rows in rank order by the same lift ordering
// as pfp/lift.cpp's View::expand.  Rows are emitted as (p,h,b); this module
// never writes a corpus-sized inverse.
//
// The LCP is now the PRODUCTION mechanism, not a direct suffix comparison:
//   * aligned[rank] is the adjacent upper-rank LCP (previous_lcp);
//   * lce(a,b) is an exact block/RMQ minimum over aligned(a,b];
//   * a singleton group uses h=previous_lcp(z)-off (direct previous_lcp
//     semantics), after h0=seam(previous_key,key) on its first row;
//   * a union group uses h=h0 on its first row and
//     h=left+previous_lcp(s) / left+lce(previous,s) afterwards, with its own
//     previous=0 reset at group entry;
//   * the exact-window path repeats the same formulas over increasing rank
//     windows with first_lcp=seam(prev,key), exactly as exact_windows does.
//
// A per-group forward cursor is also maintained.  It is exact because all
// successor ranks handed to emit in one union/exact call are strictly
// increasing (the input lists are successor-sorted, the small path merges
// their heads, and the Marks drain is rank ordered).  The cursor result is
// asserted against the independent block/RMQ result for every row, so the
// monotone-cursor optimization cannot silently approximate.
//
// Bounded-order mode (step 1b-bounded): ROW_STREAM_JOBS names a deterministic
// production PlanJobs fixture.  Jobs are consumed in range order and only one
// job's descriptor slice is resident; the old all-descriptor std::sort remains
// only as the default exactness-harness mode.  The scalable replacement for
// the fixture is the in-process route/PlanJobs feed described in
// gates/receipts/machine-law/row-stream-bounded.md.
//
// Independent direct suffix LCPs and predecessor bytes are still checked on
// every emitted row (unless ROW_STREAM_NO_CERTIFY=1 for the large run).  The
// tiny gate compares complete bytes against a Python suffix sort and against
// current production pfp_rows; the direct checks localize any future mismatch
// to a formula/RMQ bug.
#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <limits>
#include <numeric>
#include <string>
#include <vector>
#include <sstream>
#include <openssl/sha.h>

namespace {
using U = uint64_t;
struct Phrase { U p, stride, freq; };
struct Word { U p, stride, begin; };
struct RankRow { U start = 0, next = 0, pred = 256; }; // pred at this occurrence's first byte
struct Item { U id, off; };
struct Row { uint32_t p, h, tag; };
struct RunAcc {
    U rows = 0, byte = 0, head = 0, tail = 0, top = 0, interior = std::numeric_limits<U>::max();
};
struct BoundaryKey { bool valid = false; U id = 0, off = 0; };
// Deterministic bounded-order fixture emitted by job_dump.cpp (test only).
struct JobDisk {
    U band, d, rows;
    U anchor_p, anchor_len, depth;
    uint32_t lo, hi;
    uint8_t filter, exact, pad[6];
};
struct DescDisk { uint32_t rank, off; };
struct JobFileHeader { char magic[8]; U jobs, descriptors, n, m, k; };
static_assert(sizeof(Phrase) == 24 && sizeof(Row) == 12);
static_assert(sizeof(JobDisk) == 64 && sizeof(DescDisk) == 8 && sizeof(JobFileHeader) == 48);
constexpr U INF = std::numeric_limits<U>::max();
constexpr U WINDOW = 64; // reference exact-window width; parity holds for any width

[[noreturn]] void die(const char* what) {
    std::fprintf(stderr, "row_stream: %s\n", what);
    std::exit(1);
}
void check(bool ok, const char* what) { if (!ok) die(what); }

template<class T>
std::vector<T> load(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) die(("open " + path).c_str());
    std::vector<unsigned char> bytes((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    check(bytes.size() % sizeof(T) == 0, "partial column");
    std::vector<T> out(bytes.size() / sizeof(T));
    if (!bytes.empty()) std::memcpy(out.data(), bytes.data(), bytes.size());
    return out;
}

Row row(U p, U h, unsigned b) {
    check(p < (U(1) << 43) && h < (U(1) << 43) && b <= 256, "row43 extent");
    return {uint32_t(p), uint32_t(h),
            0x80000000u | (uint32_t(h >> 32) << 20) | (uint32_t(p >> 32) << 9) | b};
}

// Exact adjacent-LCP column plus a two-level block range-min structure.
// `adj[z]` is production aligned.get(z): previous_lcp(z+1), i.e. the LCP of
// the upper suffixes at one-based ranks z+1 and z.  Thus
// previous_lcp(s)=adj[s-1] and lce(a,b)=min adj[min(a,b),max(a,b)).
struct Lcp {
    static constexpr U B = 64;
    U n = 0, m = 0;
    const std::vector<RankRow>* rr = nullptr;
    std::vector<U> adj, block, lg;
    std::vector<std::vector<U>> sparse;

    U position(U rank) const { return (*rr)[rank - 1].start; } // one-based rank
    U previous_lcp(U rank) const { return adj.at(rank - 1); } // one-based rank

    void build(U n_, const std::vector<RankRow>& rows) {
        n = n_; m = rows.size(); rr = &rows;
        adj.assign(m, 0);
        for (U z = 1; z < m; ++z) {
            const U a = rows[z].start, b = rows[z - 1].start;
            U h = 0;
            while (a + h < n && b + h < n && text_byte(a + h) == text_byte(b + h)) ++h;
            adj[z] = h;
        }
        const U nb = (m + B - 1) / B;
        block.assign(nb, INF);
        for (U i = 0; i < m; ++i) block[i / B] = std::min(block[i / B], adj[i]);
        lg.assign(nb + 1, 0);
        for (U i = 2; i <= nb; ++i) lg[i] = lg[i / 2] + 1;
        sparse.push_back(block);
        for (U j = 1; (U(1) << j) <= nb; ++j) {
            const auto& prev = sparse.back();
            std::vector<U> cur(nb - (U(1) << j) + 1);
            for (U i = 0; i < cur.size(); ++i) cur[i] = std::min(prev[i], prev[i + (U(1) << (j - 1))]);
            sparse.push_back(std::move(cur));
        }
    }

    const uint8_t* text = nullptr;
    uint8_t text_byte(U p) const { return text[p]; }

    // Exact minimum of adj[l,r).  Partial edge blocks are scanned; complete
    // blocks use an O(1) sparse-table minimum over block minima.
    U range_min(U l, U r) const {
        check(l <= r && r <= m, "RMQ range");
        U h = INF;
        while (l < r && l % B) h = std::min(h, adj[l++]);
        while (l < r && r % B) h = std::min(h, adj[--r]);
        if (l < r) {
            const U bl = l / B, br = r / B, len = br - bl, j = lg[len];
            h = std::min(h, std::min(sparse[j][bl], sparse[j][br - (U(1) << j)]));
        }
        check(h != INF, "empty RMQ");
        return h;
    }
    U lce(U a, U b) const {
        if (!a || !b) return 0;
        if (a == b) return n - position(a);
        const U l = std::min(a, b), r = std::max(a, b);
        return range_min(l, r);
    }
};

struct Cursor {
    bool started = false;
    U next = 0, last = 0, run = INF;
    void first(U s) { started = true; last = s; next = s; run = INF; }
    // Query (last,s].  Valid only for strictly increasing s within one
    // production group/call, which is the invariant being cross-checked.
    U advance(const Lcp& lcp, U s) {
        check(started && s > last, "cursor out of order");
        while (next < s) { run = std::min(run, lcp.adj[next]); ++next; }
        check(next == s && run != INF, "cursor range");
        const U h = run;
        run = INF; // the next query starts at s, not at the old last
        last = s;
        return h;
    }
};

struct Stats {
    U singleton_groups = 0, shared_groups = 0, singleton_rows = 0, shared_rows = 0;
    U successor_backsteps = 0, union_successor_backsteps = 0;
    U within_group_backsteps = 0, cross_group_backsteps = 0;
    U within_union_backsteps = 0, cross_union_backsteps = 0;
    U rmq_queries = 0, cursor_checks = 0, formula_rows = 0;
    U window_paths = 0, window_passes = 0, window_rows = 0;
};

struct Former {
    std::vector<uint8_t> text;
    std::vector<U> ids, inv;
    std::vector<Phrase> refs;
    std::vector<U> vo;
    const uint8_t* vocab = nullptr;
    U n = 0, m = 0, k = 0;
    std::vector<Word> words;
    std::vector<RankRow> rr;
    Lcp lcp;
    Stats st;
    U last_successor = 0, last_union_successor = 0;
    bool have_successor = false, have_union_successor = false;
    U previous_pos = 0;
    U group_serial = 0;
    FILE* trace = nullptr;
    std::string job_file;
    bool certify = true;
    std::vector<uint32_t> rank_id;
    U jobs_done = 0, max_job_descriptors = 0, descriptors_seen = 0, end_pred = 0, exact_jobs = 0;
    U descriptor_bytes_report = 0;
    U previous_key = 0; // 0 = no predecessor; seam is zero
    Item previous_item{};

    // ---- step 2 range state.  Only previous_key/previous_item, the previous
    // row position (for the independent certificate), and the successor
    // high-water marks cross a job boundary.  Everything below is per-range
    // accounting and is reset at a range boundary; the ordered finite-key
    // stream itself is independent of wave/lane composition.
    bool metadata = false;          // discard row bytes; recover exact boundary state
    bool carry_known = true;        // false only for metadata's first group
    bool range_active = false;
    bool range_has_sentinel = false;
    U range_job_begin = 0, range_job_end = 0, range_row_base = 0;
    U range_expected_rows = 0, range_metadata_rows = 0;
    bool recovered_carry = false;
    U recovered_job = 0;
    BoundaryKey carry_in_key, carry_out_key;
    U carry_in_pos = 0, carry_out_pos = 0;
    Item first_group_item{}, last_group_item{};
    bool have_group = false;
    U first_p = 0, first_h = 0, first_b = 0;
    U last_p = 0, last_h = 0, last_b = 0;
    RunAcc run_current, run_first;
    U range_runs = 0;
    SHA256_CTX row_sha;
    std::string fragment_path, summary_path;
    bool hash_started = false;

    Former(const std::string& raw, const std::string& cols, FILE* trace_out = nullptr) : trace(trace_out) {
        text = load<uint8_t>(raw);
        n = text.size();
        check(n > 0, "empty raw");
        ids = load<U>(cols + "/parse.u64");
        inv = load<U>(cols + "/inverse");
        refs = load<Phrase>(cols + "/phrases.ref");
        auto vb = load<uint8_t>(cols + "/vocab");
        m = ids.size(); k = refs.size();
        check(m && k && k <= m && m <= n && inv.size() == m, "column geometry");
        check(vb.size() >= 8 * (k + 1), "short vocab");
        vo.resize(k + 1);
        std::memcpy(vo.data(), vb.data(), 8 * (k + 1));
        check(vo[0] == 8 * (k + 1) && vo[k] == vb.size(), "vocab extent");
        vocab_storage = std::move(vb);
        vocab = vocab_storage.data();
        build_words_and_rows();
        lcp.text = text.data();
        lcp.build(n, rr);
        // rank -> phrase id, used only to translate production (head rank,off)
        // descriptors into the reference's (id,off) descriptors.  This is a
        // 4-byte rank column, not a descriptor materialization.
        rank_id.resize(m);
        for (U j = 0; j < m; ++j) {
            const U r = inv[j];
            check(r >= 1 && r <= m, "rank map inverse");
            rank_id[r - 1] = uint32_t(ids[j]);
        }
        end_pred = vocab[vo[ids[m - 1]] + refs[ids[m - 1]].stride - 1];
        std::vector<U>().swap(ids);
        std::vector<U>().swap(inv);
        // Words carries everything the row formulas need from refs.  Drop the
        // 24-byte phrase records; they are a builder column, not a descriptor
        // materialization.  The raw byte mapping is only needed to build the
        // exact adjacent-LCP column when per-row direct certification is off.
        std::vector<Phrase>().swap(refs);
        const char* no_certify = std::getenv("ROW_STREAM_NO_CERTIFY");
        if (no_certify && *no_certify == '1') certify = false;
        if (!certify) std::vector<uint8_t>().swap(text);
    }
    std::vector<uint8_t> vocab_storage;

    U stride(U id) const { return words[id].stride; }
    bool terminal(U id) const { return words[id].p + words[id].stride == n; }
    U key_len(U id, U off) const { return words[id].stride - off + (terminal(id) ? 0 : 8); }
    const uint8_t* key(U id, U off) const { return vocab + vo[id] + off; }

    void build_words_and_rows() {
        words.assign(k + 1, {});
        U total = 0, owned = 0, terminal_id = k;
        for (U id = 0; id < k; ++id) {
            auto [p, s, f] = refs[id];
            check(p < n && s && s <= n - p && f && f <= m - total, "phrase ref extent");
            const bool term = p + s == n;
            if (term) { check(terminal_id == k && f == 1, "unique terminal phrase"); terminal_id = id; }
            else check(s + 8 <= n - p, "phrase overlap extent");
            check(vo[id + 1] - vo[id] == s + (term ? 0 : 8), "vocab word width");
            words[id] = {p, s, total};
            total += f; owned += s;
        }
        check(terminal_id < k && total == m, "dictionary census");
        words[k] = {n, 0, total};
        check(owned <= n, "owned census");
        rr.assign(m, {});
        std::vector<unsigned char> seen(m, 0);
        U p = 0, prev = 0;
        for (U j = 0; j < m; ++j) {
            const U id = ids[j], r = inv[j];
            check(id < k && r >= 1 && r <= m && !seen[r - 1], "inverse permutation");
            seen[r - 1] = 1;
            check(refs[id].stride <= n - p, "text position overflow");
            rr[r - 1].start = p;
            rr[r - 1].pred = j ? vocab[vo[ids[j - 1]] + refs[ids[j - 1]].stride - 1] : 256;
            if (prev) rr[prev - 1].next = r;
            prev = r;
            p += refs[id].stride;
        }
        check(p == n && !rr[prev - 1].next, "text coverage/END");
    }

    // Same finite-reference order as lift.cpp View::compare.
    int compare(const Item& a, const Item& b) const {
        if (a.id == b.id && a.off == b.off) return 0;
        const U la = key_len(a.id, a.off), lb = key_len(b.id, b.off);
        const U common = std::min(la, lb);
        int c = common ? std::memcmp(key(a.id, a.off), key(b.id, b.off), common) : 0;
        if (c) return c;
        if (la != lb) return la < lb ? -1 : 1;
        const bool ta = terminal(a.id), tb = terminal(b.id);
        if (ta != tb) return int(ta) - int(tb);
        return 0;
    }

    U direct_lcp(U a, U b) const {
        check(a <= n && b <= n, "lcp position");
        U h = 0;
        while (a + h < n && b + h < n && text[a + h] == text[b + h]) ++h;
        return h;
    }

    // finite_emit64.hpp:58-61.  prev/key are finite spans; the proper-PREFIX
    // case is legal only for the terminal EOF suffix, exactly as production.
    U seam(const Item* prev, const Item& cur) const {
        if (!prev) return 0;
        const U la = key_len(prev->id, prev->off), lb = key_len(cur.id, cur.off);
        if (!la) return 0;
        const uint8_t* a = key(prev->id, prev->off);
        const uint8_t* b = key(cur.id, cur.off);
        U h = 0, len = std::min(la, lb);
        while (h < len && a[h] == b[h]) ++h;
        check((h == la && terminal(prev->id) && h < lb) || (h < len && a[h] < b[h]),
              "unordered/split finite key seam");
        return h;
    }

    void trace_row(U group, const char* kind, U call, U seq, U s, U local_previous,
                   U p, U h, U b) {
        if (!trace) return;
        std::fprintf(trace, "%llu\t%s\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\t%llu\n",
                     (unsigned long long)group, kind, (unsigned long long)call,
                     (unsigned long long)seq, (unsigned long long)s,
                     (unsigned long long)local_previous, (unsigned long long)p,
                     (unsigned long long)h, (unsigned long long)b);
    }

    // Emits one already-computed row and independently certifies its
    // production-formula h and predecessor against direct text semantics.
    void note_output_row(U p, U h, U b, const Row& encoded) {
        if (!rows) {
            first_p = p; first_h = h; first_b = b;
            run_current = RunAcc{1, b, p, p, h, INF};
            run_first = run_current;
            range_runs = 1;
        } else if (b == run_current.byte) {
            ++run_current.rows;
            run_current.tail = p;
            run_current.interior = std::min(run_current.interior, h);
            if (range_runs == 1) run_first = run_current;
        } else {
            run_current = RunAcc{1, b, p, p, h, INF};
            ++range_runs;
        }
        last_p = p; last_h = h; last_b = b;
        if (hash_started) SHA256_Update(&row_sha, &encoded, sizeof(encoded));
        if (out_file) check(std::fwrite(&encoded, sizeof(encoded), 1, out_file) == 1, "row write");
    }

    void put(U p, U h, U b, U s, U group, const char* kind, U call, U seq, U local_previous) {
        check(p < n, "real row position");
        if (metadata) {
            // Row bytes/hashes are not needed for a seam recovery scan.  The
            // final key is recorded by emit_items; the final row position is
            // independent of the unknown incoming h0.
            ++rows;
            previous_pos = p;
            return;
        }
        if (certify) {
            const U want_h = direct_lcp(previous_pos, p);
            const U want_b = p ? text[p - 1] : 256;
            if (h != want_h || b != want_b) {
                std::fprintf(stderr, "row_stream: formula mismatch group=%llu kind=%s seq=%llu p=%llu h=%llu want_h=%llu b=%llu want_b=%llu previous_pos=%llu s=%llu\n",
                             (unsigned long long)group, kind, (unsigned long long)seq,
                             (unsigned long long)p, (unsigned long long)h,
                             (unsigned long long)want_h, (unsigned long long)b,
                             (unsigned long long)want_b, (unsigned long long)previous_pos,
                             (unsigned long long)s);
                die("production LCP/predecessor formula differs from direct text");
            }
            ++st.formula_rows;
        }
        Row r = row(p, h, unsigned(b));
        note_output_row(p, h, b, r);
        ++rows;
        previous_pos = p;
        trace_row(group, kind, call, seq, s, local_previous, p, h, b);
    }

    void emit_sentinel(U end_pred) {
        Row first = row(n, 0, end_pred);
        note_output_row(n, 0, end_pred, first);
        ++rows;
        previous_pos = n;
    }

    FILE* out_file = nullptr;
    U rows = 0;

    // All shared-class occurrences, in the production order (small head
    // merge at <=16 occurrences, Marks rank drain above that).
    struct Occ { U s, at, id, off; };
    std::vector<Occ> shared_order(const std::vector<Item>& items, U i, U j) const {
        struct Cur { U id, off, at, end; };
        std::vector<Cur> cur;
        cur.reserve(j - i);
        U num = 0;
        for (U t = i; t < j; ++t) {
            auto [id, off] = items[t];
            cur.push_back({id, off, words[id].begin, words[id + 1].begin});
            num += words[id + 1].begin - words[id].begin;
        }
        std::vector<Occ> out;
        out.reserve(num);
        if (num <= 16) {
            while (!cur.empty()) {
                U best = 0;
                for (U t = 1; t < cur.size(); ++t)
                    if (rr[cur[t].at].next < rr[cur[best].at].next) best = t;
                auto& c = cur[best];
                out.push_back({rr[c.at].next, c.at, c.id, c.off});
                if (++c.at == c.end) cur.erase(cur.begin() + best);
            }
        } else {
            for (auto& c : cur)
                for (U at = c.at; at < c.end; ++at) out.push_back({rr[at].next, at, c.id, c.off});
            std::sort(out.begin(), out.end(), [](const Occ& a, const Occ& b) { return a.s < b.s; });
        }
        for (U t = 1; t < out.size(); ++t) check(out[t - 1].s < out[t].s, "duplicate/unordered successor in union");
        return out;
    }

    // Production union_group/exact_windows formulas.  When window is true the
    // same occurrences are visited in [lo,hi) rank passes and first_lcp is
    // carried across passes, as exact_windows does.  Both modes must produce
    // identical rows; the caller compares them.
    std::vector<Row> shared_rows(const std::vector<Occ>& occ, const Item& key_item,
                                 U h0, bool window, U& passes) {
        const U left = key_len(key_item.id, key_item.off) - 8;
        std::vector<Row> out;
        out.reserve(occ.size());
        U previous = 0, first_lcp = h0;
        Cursor cursor;
        bool have_first = false;
        passes = 0;
        auto emit_one = [&](const Occ& o) {
            U h = first_lcp;
            if (previous) {
                const U aligned = o.s == previous + 1 ? lcp.previous_lcp(o.s) : lcp.lce(previous, o.s);
                ++st.rmq_queries;
                check(cursor.started, "cursor start");
                const U swept = cursor.advance(lcp, o.s);
                check(swept == aligned, "per-group cursor differs from exact RMQ");
                ++st.cursor_checks;
                check(aligned >= 8, "tie continuations miss trigger");
                h = left + aligned;
            }
            const U p = rr[o.at].start + o.off;
            const U b = o.off ? key(o.id, o.off)[-1] : rr[o.at].pred;
            out.push_back(row(p, h, unsigned(b)));
            if (!have_first) { cursor.first(o.s); have_first = true; }
            previous = o.s;
        };
        if (!window) {
            ++passes;
            for (const auto& o : occ) emit_one(o);
            return out;
        }
        U at = 0, lo = 1;
        while (at < occ.size()) {
            check(lo && lo <= m, "window bounds");
            const U hi = std::min(m + 1, lo + WINDOW);
            U end = at;
            while (end < occ.size() && occ[end].s < hi) ++end;
            if (end == at) { // production scans the descriptors, then jumps lo to next
                lo = occ[at].s;
                ++passes;
                continue;
            }
            for (U t = at; t < end; ++t) emit_one(occ[t]);
            ++passes;
            at = end;
            if (at < occ.size()) lo = occ[at].s;
        }
        return out;
    }

    // Emit one bounded descriptor slice.  Items must already be in the exact
    // production order; equality classes never cross a job boundary, so the
    // per-job sort plus this loop is the same total order as the old global
    // std::sort.  previous_item/previous_key carry the seam across jobs.
    void emit_items(std::vector<Item>& items, bool exact_job) {
        if (exact_job) {
            for (U t = 1; t < items.size(); ++t)
                check(!compare(items[0], items[t]) && !compare(items[t], items[0]),
                      "exact job contains a different finite key");
        }
        auto cmp = [&](const Item& a, const Item& b) { return compare(a, b) < 0; };
        std::sort(items.begin(), items.end(), cmp);
        for (U i = 0; i < items.size();) {
            U j = i + 1;
            while (j < items.size() && !compare(items[i], items[j])) ++j;
            const U group = ++group_serial;
            const U call = group;
            // A metadata scan starts one job before the range to recover the
            // predecessor key/position.  Its first group's incoming seam is
            // unknown and irrelevant to the LAST row's position/key, so use a
            // neutral h0 there; every later group has its real predecessor.
            const U h0 = carry_known ? seam(previous_key ? &previous_item : nullptr, items[i]) : 0;
            carry_known = true;
            previous_key = 1;
            previous_item = items[i];
            if (!have_group) { first_group_item = items[i]; have_group = true; }
            last_group_item = items[i];
            if (j == i + 1) {
                ++st.singleton_groups;
                const auto [id, off] = items[i];
                const U begin = words[id].begin, end = words[id + 1].begin;
                U local_previous = 0;
                bool have_local = false;
                U seq = 0;
                for (U at = begin; at < end; ++at, ++seq) {
                    const U rank = at + 1;
                    const U s = rr[at].next;
                    if (have_successor && s < last_successor) ++st.successor_backsteps;
                    if (!seq && have_successor && s < last_successor) ++st.cross_group_backsteps;
                    if (seq && have_local && s < local_previous) ++st.within_group_backsteps;
                    have_successor = true; last_successor = s;
                    const U prior_s = have_local ? local_previous : 0;
                    have_local = true; local_previous = s;
                    const U p = rr[at].start + off;
                    const U b = off ? key(id, off)[-1] : rr[at].pred;
                    U h = h0;
                    if (rank > begin + 1) {
                        const U aligned = lcp.previous_lcp(rank); // direct adjacent upper LCP
                        check(aligned >= off, "unmatched singleton prefix");
                        h = aligned - off;
                        ++st.rmq_queries;
                    }
                    put(p, h, b, s, group, "singleton", call, seq, prior_s);
                    ++st.singleton_rows;
                }
            } else {
                ++st.shared_groups;
                const std::vector<Occ> occ = shared_order(items, i, j);
                U passes = 0;
                std::vector<Row> union_rows = shared_rows(occ, items[i], h0, false, passes);
                U window_passes = 0;
                std::vector<Row> window_rows = shared_rows(occ, items[i], h0, true, window_passes);
                check(union_rows.size() == window_rows.size() &&
                      !std::memcmp(union_rows.data(), window_rows.data(), union_rows.size() * sizeof(Row)),
                      "exact-window path differs from union path");
                ++st.window_paths;
                st.window_passes += window_passes;
                st.window_rows += window_rows.size();
                U local_previous = 0;
                bool have_local = false;
                for (U t = 0; t < occ.size(); ++t) {
                    const U s = occ[t].s;
                    if (have_successor && s < last_successor) ++st.successor_backsteps;
                    if (!t && have_successor && s < last_successor) ++st.cross_group_backsteps;
                    if (t && have_local && s < local_previous) ++st.within_group_backsteps;
                    if (have_union_successor && s < last_union_successor) ++st.union_successor_backsteps;
                    if (!t && have_union_successor && s < last_union_successor) ++st.cross_union_backsteps;
                    if (t && have_local && s < local_previous) ++st.within_union_backsteps;
                    have_successor = true; last_successor = s;
                    have_union_successor = true; last_union_successor = s;
                    const U prior_s = have_local ? local_previous : 0;
                    have_local = true; local_previous = s;
                    const Row r = union_rows[t];
                    put(r.p, r.h, r.tag & 511, s, group, "union", call, t, prior_s);
                    ++st.shared_rows;
                }
            }
            i = j;
        }
    }

    void open_output(const std::string& output, U end_pred) {
        out_file = std::fopen(output.c_str(), "wb");
        check(out_file != nullptr, "create output");
        // Sentinel first, exactly like finite_emit64.hpp: row(n,0,end_predecessor).
        Row first = row(n, 0, end_pred);
        check(std::fwrite(&first, sizeof(first), 1, out_file) == 1, "sentinel write");
        ++rows;
        previous_pos = n;
    }

    void close_output() {
        check(std::fclose(out_file) == 0, "close output");
        out_file = nullptr;
        check(rows == n + 1, "row census");
        check(st.singleton_rows + st.shared_rows == n, "class coverage");
        check(st.within_group_backsteps == 0 && st.within_union_backsteps == 0,
              "successor ranks are not monotone within a production group");
    }

    void report(U descriptors_total) {
        std::fprintf(stderr,
            "ROW_STREAM n=%" PRIu64 " parse_occurrences=%" PRIu64 " types=%" PRIu64
            " descriptors=%" PRIu64 " jobs=%" PRIu64 " max_job_descriptors=%" PRIu64
            " exact_jobs=%" PRIu64 " singleton_groups=%" PRIu64 " shared_groups=%" PRIu64
            " singleton_rows=%" PRIu64 " shared_rows=%" PRIu64 " rows=%" PRIu64
            " successor_backsteps=%" PRIu64 " union_successor_backsteps=%" PRIu64
            " within_group_backsteps=%" PRIu64 " cross_group_backsteps=%" PRIu64
            " within_union_backsteps=%" PRIu64 " cross_union_backsteps=%" PRIu64
            " rmq_queries=%" PRIu64 " cursor_checks=%" PRIu64
            " formula_rows=%" PRIu64 " formula_mismatch=0"
            " exact_window_paths=%" PRIu64 " exact_window_passes=%" PRIu64
            " exact_window_rows=%" PRIu64
            " inverse_writes=0 row_bytes=%" PRIu64 " descriptor_bytes=%" PRIu64 "\n",
            n, m, k, descriptors_total, jobs_done, max_job_descriptors, exact_jobs,
            st.singleton_groups, st.shared_groups,
            st.singleton_rows, st.shared_rows, rows,
            st.successor_backsteps, st.union_successor_backsteps,
            st.within_group_backsteps, st.cross_group_backsteps,
            st.within_union_backsteps, st.cross_union_backsteps,
            st.rmq_queries, st.cursor_checks,
            st.formula_rows, st.window_paths, st.window_passes,
            st.window_rows, rows * sizeof(Row), descriptor_bytes_report);
    }

    // ------------------------------------------------------------- job index
    // Metadata only: byte offset and exact row mass of each job.  It is
    // O(jobs), never a descriptor or row spool.
    struct JobEntry { U offset, d, rows; uint8_t exact; };
    std::vector<JobEntry> job_entries;

    void index_jobs(std::ifstream& in, const JobFileHeader& h) {
        job_entries.clear();
        for (U ji = 0; ji < h.jobs; ++ji) {
            const U offset = static_cast<U>(in.tellg());
            JobDisk jd{};
            in.read(reinterpret_cast<char*>(&jd), sizeof(jd));
            check(in && jd.d <= (U(1) << 40), "job index header");
            job_entries.push_back({offset, jd.d, jd.rows, jd.exact});
            in.seekg(static_cast<std::streamoff>(jd.d * sizeof(DescDisk)), std::ios::cur);
            check(bool(in), "job index descriptor skip");
        }
        char extra;
        check(!in.read(&extra, 1), "trailing job dump bytes");
    }

    void load_job(std::ifstream& in, U ji, const JobFileHeader& h, JobDisk& jd,
                  std::vector<Item>& items) {
        check(ji < job_entries.size(), "job index range");
        const auto& e = job_entries[ji];
        in.clear();
        in.seekg(static_cast<std::streamoff>(e.offset), std::ios::beg);
        in.read(reinterpret_cast<char*>(&jd), sizeof(jd));
        check(in && jd.d == e.d && jd.rows == e.rows && jd.exact == e.exact, "job index identity");
        items.resize(jd.d);
        for (U t = 0; t < jd.d; ++t) {
            DescDisk rec{};
            in.read(reinterpret_cast<char*>(&rec), sizeof(rec));
            check(in && rec.rank >= 1 && rec.rank <= m, "descriptor rank");
            const U id = rank_id[rec.rank - 1];
            check(id < k && words[id].begin + 1 == rec.rank, "descriptor head rank");
            check(rec.off < words[id].stride, "descriptor offset");
            items[t] = {id, rec.off};
        }
    }

    void reset_range_accounting() {
        rows = 0;
        st = Stats{};
        group_serial = 0;
        jobs_done = max_job_descriptors = descriptors_seen = exact_jobs = 0;
        descriptor_bytes_report = 0;
        first_p = first_h = first_b = last_p = last_h = last_b = 0;
        run_current = RunAcc{};
        run_first = RunAcc{};
        range_runs = 0;
        have_group = false;
        first_group_item = Item{};
        last_group_item = Item{};
        SHA256_Init(&row_sha);
        hash_started = true;
        carry_known = true;
    }

    void begin_range(const std::string& fragment, bool sentinel, U lo, U hi,
                     U row_base, U expected_rows) {
        reset_range_accounting();
        metadata = false;
        range_active = true;
        range_has_sentinel = sentinel;
        range_job_begin = lo;
        range_job_end = hi;
        range_row_base = row_base;
        range_expected_rows = expected_rows;
        fragment_path = fragment;
        out_file = nullptr;
        if (!fragment.empty()) {
            out_file = std::fopen(fragment.c_str(), "wb");
            check(out_file != nullptr, "create range fragment");
        }
        if (sentinel) {
            previous_key = 0;
            previous_item = Item{};
            previous_pos = n;
            have_successor = false;
            last_successor = 0;
        }
        // The union high-water mark is a diagnostics counter, not row state.
        // Normalize it at every range so the summary is a pure function of
        // the range's own jobs (a shared group may be many jobs back).
        have_union_successor = false;
        last_union_successor = 0;
        carry_in_key = BoundaryKey{previous_key != 0, previous_item.id, previous_item.off};
        carry_in_pos = previous_pos;
        if (sentinel) emit_sentinel(end_pred);
    }

    static void json_run(FILE* f, const char* name, const RunAcc& r) {
        if (!r.rows) {
            std::fprintf(f, "\"%s\":null", name);
            return;
        }
        const bool iv = r.interior != INF;
        std::fprintf(f,
            "\"%s\":{\"rows\":%llu,\"byte\":%llu,\"head_position\":%llu,"
            "\"tail_position\":%llu,\"top_lcp\":%llu,\"interior_valid\":%s,"
            "\"interior_lcp\":%llu}",
            name, (unsigned long long)r.rows, (unsigned long long)r.byte,
            (unsigned long long)r.head, (unsigned long long)r.tail,
            (unsigned long long)r.top, iv ? "true" : "false",
            (unsigned long long)(iv ? r.interior : 0));
    }

    static void json_key(FILE* f, const char* name, const BoundaryKey& key) {
        if (!key.valid) std::fprintf(f, "\"%s\":null", name);
        else std::fprintf(f, "\"%s\":{\"id\":%llu,\"off\":%llu}",
                          name, (unsigned long long)key.id, (unsigned long long)key.off);
    }

    std::string finish_row_hash() {
        unsigned char digest[SHA256_DIGEST_LENGTH];
        SHA256_Final(digest, &row_sha);
        static const char hex[] = "0123456789abcdef";
        std::string out;
        out.reserve(SHA256_DIGEST_LENGTH * 2);
        for (unsigned char c : digest) { out.push_back(hex[c >> 4]); out.push_back(hex[c & 15]); }
        return out;
    }

    void write_summary(const std::string& path) {
        check(rows > 0, "empty range has no boundary state");
        check(rows == range_expected_rows, "range row census");
        check(st.singleton_rows + st.shared_rows + (range_has_sentinel ? 1 : 0) == rows,
              "range class coverage");
        check(st.within_group_backsteps == 0 && st.within_union_backsteps == 0,
              "successor ranks are not monotone within a production group");
        carry_out_key = BoundaryKey{previous_key != 0, previous_item.id, previous_item.off};
        carry_out_pos = previous_pos;
        const std::string digest = finish_row_hash();
        FILE* f = std::fopen(path.c_str(), "w");
        check(f != nullptr, "create range summary");
        std::fprintf(f, "{\"job_begin\":%llu,\"job_end\":%llu,\"row_base\":%llu,"
                        "\"rows\":%llu,\"row_end\":%llu,\"row_bytes\":%llu,"
                        "\"sha256\":\"%s\",\"sentinel\":%s,",
                     (unsigned long long)range_job_begin, (unsigned long long)range_job_end,
                     (unsigned long long)range_row_base, (unsigned long long)rows,
                     (unsigned long long)(range_row_base + rows),
                     (unsigned long long)(rows * sizeof(Row)), digest.c_str(),
                     range_has_sentinel ? "true" : "false");
        std::fprintf(f, "\"first_row\":{\"p\":%llu,\"h\":%llu,\"b\":%llu},"
                        "\"last_row\":{\"p\":%llu,\"h\":%llu,\"b\":%llu},"
                        "\"first_byte\":%llu,\"last_byte\":%llu,\"runs_local\":%llu,",
                     (unsigned long long)first_p, (unsigned long long)first_h,
                     (unsigned long long)first_b, (unsigned long long)last_p,
                     (unsigned long long)last_h, (unsigned long long)last_b,
                     (unsigned long long)first_b, (unsigned long long)last_b,
                     (unsigned long long)range_runs);
        json_run(f, "first_run", run_first);
        std::fprintf(f, ",");
        json_run(f, "last_run", run_current);
        std::fprintf(f, ",");
        json_key(f, "carry_in_key", carry_in_key);
        std::fprintf(f, ",\"carry_in_position\":%llu,", (unsigned long long)carry_in_pos);
        json_key(f, "carry_out_key", carry_out_key);
        std::fprintf(f, ",\"carry_out_position\":%llu,", (unsigned long long)carry_out_pos);
        json_key(f, "first_group_key", BoundaryKey{have_group, first_group_item.id, first_group_item.off});
        std::fprintf(f, ",");
        json_key(f, "last_group_key", BoundaryKey{have_group, last_group_item.id, last_group_item.off});
        std::fprintf(f,
            ",\"groups\":%llu,\"singleton_groups\":%llu,\"shared_groups\":%llu,"
            "\"singleton_rows\":%llu,\"shared_rows\":%llu,\"descriptors\":%llu,"
            "\"jobs\":%llu,\"exact_jobs\":%llu,\"max_job_descriptors\":%llu,"
            "\"successor_backsteps\":%llu,\"union_successor_backsteps\":%llu,"
            "\"within_group_backsteps\":%llu,\"cross_group_backsteps\":%llu,"
            "\"within_union_backsteps\":%llu,\"cross_union_backsteps\":%llu,"
            "\"rmq_queries\":%llu,\"cursor_checks\":%llu,\"formula_rows\":%llu,"
            "\"exact_window_paths\":%llu,\"exact_window_passes\":%llu,"
            "\"exact_window_rows\":%llu,\"metadata_previous_job\":%lld,"
            "\"metadata_previous_rows\":%llu}\n",
            (unsigned long long)group_serial,
            (unsigned long long)st.singleton_groups, (unsigned long long)st.shared_groups,
            (unsigned long long)st.singleton_rows, (unsigned long long)st.shared_rows,
            (unsigned long long)descriptors_seen, (unsigned long long)jobs_done,
            (unsigned long long)exact_jobs, (unsigned long long)max_job_descriptors,
            (unsigned long long)st.successor_backsteps,
            (unsigned long long)st.union_successor_backsteps,
            (unsigned long long)st.within_group_backsteps,
            (unsigned long long)st.cross_group_backsteps,
            (unsigned long long)st.within_union_backsteps,
            (unsigned long long)st.cross_union_backsteps,
            (unsigned long long)st.rmq_queries, (unsigned long long)st.cursor_checks,
            (unsigned long long)st.formula_rows, (unsigned long long)st.window_paths,
            (unsigned long long)st.window_passes, (unsigned long long)st.window_rows,
            recovered_carry ? (long long)recovered_job : -1LL,
            (unsigned long long)range_metadata_rows);
        check(std::fclose(f) == 0, "close range summary");
        if (out_file) check(std::fclose(out_file) == 0, "close range fragment");
        out_file = nullptr;
        range_active = false;
        std::fprintf(stderr,
            "ROW_RANGE jobs=%llu..%llu rows=%llu row_base=%llu row_bytes=%llu "
            "runs=%llu first_byte=%llu last_byte=%llu sha256=%s summary=%s\n",
            (unsigned long long)range_job_begin, (unsigned long long)range_job_end,
            (unsigned long long)rows, (unsigned long long)range_row_base,
            (unsigned long long)(rows * sizeof(Row)), (unsigned long long)range_runs,
            (unsigned long long)first_b, (unsigned long long)last_b,
            digest.c_str(), path.c_str());
    }

    void process_jobs(std::ifstream& in, const JobFileHeader& h, U lo, U hi,
                      std::vector<Item>& items) {
        for (U ji = lo; ji < hi; ++ji) {
            JobDisk jd{};
            load_job(in, ji, h, jd, items);
            descriptors_seen += jd.d;
            max_job_descriptors = std::max(max_job_descriptors, jd.d);
            if (jd.exact) ++exact_jobs;
            ++jobs_done;
            emit_items(items, jd.exact != 0);
        }
    }

    void prepare_job_input(std::ifstream& in, JobFileHeader& h) {
        in.read(reinterpret_cast<char*>(&h), sizeof(h));
        check(in && !std::memcmp(h.magic, "RSJOBS1\0", 8), "job dump magic");
        check(h.n == n && h.m == m && h.k == k, "job dump corpus identity");
        index_jobs(in, h);
    }

    // Recover the exact state after job begin-1 with a bounded metadata scan.
    // Only that one job's descriptors are replayed; row bytes, row hashes and
    // summary vectors are not produced.  The last finite key and last row
    // position are independent of the unknown earlier seam, so this recovers
    // precisely what range `begin` needs.
    void recover_boundary(std::ifstream& in, const JobFileHeader& h, U begin,
                          std::vector<Item>& items) {
        check(begin > 0 && begin <= job_entries.size(), "metadata boundary range");
        reset_range_accounting();
        metadata = true;
        carry_known = false;
        previous_key = 0;
        previous_item = Item{};
        previous_pos = 0;
        have_successor = have_union_successor = false;
        last_successor = last_union_successor = 0;
        JobDisk jd{};
        load_job(in, begin - 1, h, jd, items);
        if (jd.exact) ++exact_jobs;
        ++jobs_done;
        descriptors_seen += jd.d;
        max_job_descriptors = jd.d;
        emit_items(items, jd.exact != 0);
        check(rows == jd.rows, "metadata job row census");
        check(previous_key == 1, "metadata job has no final finite key");
        range_metadata_rows = rows;
        recovered_carry = true;
        recovered_job = begin - 1;
        metadata = false;
        // begin_range() preserves these semantic carry fields.
        previous_item = last_group_item;
        previous_key = 1;
    }

    void form_range(const std::string& output, const std::string& summary, U lo, U hi) {
        std::ifstream in(job_file, std::ios::binary);
        check(bool(in), "open job dump");
        JobFileHeader h{};
        prepare_job_input(in, h);
        check(lo < hi && hi <= h.jobs, "range job bounds");
        std::vector<Item> items;
        if (lo) recover_boundary(in, h, lo, items);
        U prefix_rows = 0;
        for (U j = 0; j < lo; ++j) prefix_rows += job_entries[j].rows;
        U own_rows = 0;
        for (U j = lo; j < hi; ++j) own_rows += job_entries[j].rows;
        const bool sentinel = lo == 0;
        const U row_base = prefix_rows + (sentinel ? 0 : 1);
        begin_range(output, sentinel, lo, hi, row_base, own_rows + (sentinel ? 1 : 0));
        process_jobs(in, h, lo, hi, items);
        check(descriptors_seen == std::accumulate(job_entries.begin() + lo, job_entries.begin() + hi,
              U(0), [](U a, const JobEntry& e) { return a + e.d; }), "range descriptor census");
        descriptor_bytes_report = descriptors_seen * sizeof(DescDisk);
        write_summary(summary);
    }

    static std::vector<std::pair<U, U>> parse_range_spec(const std::string& spec) {
        std::vector<std::pair<U, U>> ranges;
        std::stringstream ss(spec);
        std::string part;
        while (std::getline(ss, part, ',')) {
            if (part.empty()) continue;
            const size_t colon = part.find(':');
            const size_t dash = part.find('-');
            const size_t at = colon != std::string::npos ? colon : dash;
            check(at != std::string::npos && at > 0 && at + 1 < part.size(), "range spec syntax");
            const U lo = std::strtoull(part.c_str(), nullptr, 10);
            const U hi = std::strtoull(part.c_str() + at + 1, nullptr, 10);
            check(lo < hi, "range spec order");
            ranges.push_back({lo, hi});
        }
        check(!ranges.empty(), "empty range spec");
        return ranges;
    }

    // Sequential reference for one partition.  It walks the stream once,
    // resets only per-range accounting at each boundary, and carries the true
    // previous key/position/successor state straight through.
    void form_ranges_sequential(const std::string& spec, const std::string& prefix,
                                bool write_fragments) {
        std::ifstream in(job_file, std::ios::binary);
        check(bool(in), "open job dump");
        JobFileHeader h{};
        prepare_job_input(in, h);
        const auto ranges = parse_range_spec(spec);
        U prefix_rows = 0, total_rows = 0;
        check(ranges.front().first == 0 && ranges.back().second == h.jobs,
              "sequential ranges do not cover the job stream");
        std::vector<Item> items;
        for (size_t i = 0; i < ranges.size(); ++i) {
            const auto [lo, hi] = ranges[i];
            check(lo == (i ? ranges[i - 1].second : 0), "sequential ranges are not contiguous");
            check(hi <= h.jobs, "sequential range job bounds");
            U own_rows = 0;
            for (U j = lo; j < hi; ++j) own_rows += job_entries[j].rows;
            const bool sentinel = lo == 0;
            const U row_base = prefix_rows + (sentinel ? 0 : 1);
            const std::string frag = write_fragments
                ? prefix + "." + std::to_string(i) + ".row43" : std::string();
            begin_range(frag, sentinel, lo, hi, row_base,
                        own_rows + (sentinel ? 1 : 0));
            process_jobs(in, h, lo, hi, items);
            descriptor_bytes_report = descriptors_seen * sizeof(DescDisk);
            char suffix[64];
            std::snprintf(suffix, sizeof(suffix), ".%zu.json", i);
            write_summary(prefix + suffix);
            prefix_rows += own_rows;
            total_rows += rows;
        }
        check(prefix_rows == n && total_rows == n + 1, "sequential range stream census");
    }

    void form_bounded(const std::string& output) {
        std::ifstream in(job_file, std::ios::binary);
        check(bool(in), "open job dump");
        JobFileHeader h{};
        in.read(reinterpret_cast<char*>(&h), sizeof(h));
        check(in && !std::memcmp(h.magic, "RSJOBS1\0", 8), "job dump magic");
        check(h.n == n && h.m == m && h.k == k, "job dump corpus identity");
        open_output(output, end_pred);
        std::vector<Item> items;
        for (U ji = 0; ji < h.jobs; ++ji) {
            JobDisk jd{};
            in.read(reinterpret_cast<char*>(&jd), sizeof(jd));
            check(in && jd.d <= (U(1) << 40), "job header");
            items.resize(jd.d);
            for (U t = 0; t < jd.d; ++t) {
                DescDisk rec{};
                in.read(reinterpret_cast<char*>(&rec), sizeof(rec));
                check(in && rec.rank >= 1 && rec.rank <= m, "descriptor rank");
                const U id = rank_id[rec.rank - 1];
                check(id < k && words[id].begin + 1 == rec.rank, "descriptor head rank");
                check(rec.off < words[id].stride, "descriptor offset");
                items[t] = {id, rec.off};
            }
            descriptors_seen += jd.d;
            max_job_descriptors = std::max(max_job_descriptors, jd.d);
            if (jd.exact) ++exact_jobs;
            ++jobs_done;
            emit_items(items, jd.exact != 0);
        }
        check(jobs_done == h.jobs && descriptors_seen == h.descriptors, "job dump coverage");
        descriptor_bytes_report = descriptors_seen * sizeof(DescDisk);
        char extra;
        check(!in.read(&extra, 1), "trailing job dump bytes");
        close_output();
        report(descriptors_seen);
    }

    void form(const std::string& output) {
        open_output(output, end_pred);
        std::vector<Item> items;
        for (U id = 0; id < k; ++id) {
            for (U off = 0; off < words[id].stride; ++off) items.push_back({id, off});
        }
        descriptors_seen = items.size();
        jobs_done = 1;
        max_job_descriptors = items.size();
        emit_items(items, false);
        close_output();
        report(items.size());
    }
};
}

int main(int argc, char** argv) {
    const char* job_env = std::getenv("ROW_STREAM_JOBS");
    const bool bounded = job_env && *job_env;
    if (argc != 4 && argc != 5) {
        std::fprintf(stderr,
            "usage: row_stream RAW PRIVATE_COLUMNS OUTPUT.row43 [TRACE.tsv]\n"
            "       ROW_STREAM_JOBS=jobs.bin row_stream RAW PRIVATE_COLUMNS OUTPUT.row43 [TRACE.tsv]\n");
        return 2;
    }
    FILE* trace = nullptr;
    if (argc == 5) {
        trace = std::fopen(argv[4], "w");
        if (!trace) return 2;
        std::fprintf(trace, "group\tkind\tcall\tseq\ts\tlocal_previous\tp\th\tb\n");
    }
    Former f(argv[1], argv[2], trace);
    const char* no_certify = std::getenv("ROW_STREAM_NO_CERTIFY");
    if (no_certify && *no_certify == '1') f.certify = false;
    const char* one_range = std::getenv("ROW_STREAM_JOB_RANGE");
    const char* many_ranges = std::getenv("ROW_STREAM_JOB_RANGES");
    if (bounded && one_range && *one_range) {
        check(!many_ranges || !*many_ranges, "both range modes requested");
        const auto ranges = Former::parse_range_spec(one_range);
        check(ranges.size() == 1, "ROW_STREAM_JOB_RANGE needs exactly one range");
        const char* summary = std::getenv("ROW_STREAM_SUMMARY");
        check(summary && *summary, "ROW_STREAM_JOB_RANGE needs ROW_STREAM_SUMMARY");
        f.job_file = job_env;
        f.form_range(argv[3], summary, ranges[0].first, ranges[0].second);
    } else if (bounded && many_ranges && *many_ranges) {
        const char* prefix = std::getenv("ROW_STREAM_SUMMARY_PREFIX");
        check(prefix && *prefix, "ROW_STREAM_JOB_RANGES needs ROW_STREAM_SUMMARY_PREFIX");
        const char* write_ref = std::getenv("ROW_STREAM_WRITE_REFERENCE");
        f.job_file = job_env;
        f.form_ranges_sequential(many_ranges, prefix,
                                 write_ref && *write_ref == '1');
    } else if (bounded) {
        f.job_file = job_env;
        f.form_bounded(argv[3]);
    } else {
        f.form(argv[3]);
    }
    if (trace) std::fclose(trace);
    return 0;
}
