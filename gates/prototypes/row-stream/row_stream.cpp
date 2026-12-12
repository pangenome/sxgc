// Reference row-former (Step 1 prototype, tiny fixtures).
//
// Reads the builder's derived columns (parse.u64, phrases.ref, inverse,
// vocab) and forms final byte rows in rank order by the same lift ordering
// as pfp/lift.cpp's View::expand:
//   * finite phrase-offset keys are sorted exactly once per DISTINCT offset;
//   * an unshared key's occurrences are already in continuation-rank order;
//   * a shared key merges only the sorted occurrence-list heads by Psi;
//   * rows are emitted as (p,h,b), never scattered into a corpus-sized inverse.
//
// Exactness harness, not a scale implementation: the LCP is deliberately
// recomputed from the two adjacent suffixes so this module can falsify the
// production stream instead of copying its aligned/RMQ machinery.  The
// production replacement for that calculation is documented in the receipt.
#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <numeric>
#include <string>
#include <vector>

namespace {
using U = uint64_t;
struct Phrase { U p, stride, freq; };
struct Word { U p, stride, begin; };
struct RankRow { U start = 0, next = 0, pred = 256; }; // pred at this occurrence's first byte
struct Item { U id, off; };
struct Row { uint32_t p, h, tag; };
static_assert(sizeof(Phrase) == 24 && sizeof(Row) == 12);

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

struct Former {
    std::vector<uint8_t> text;
    std::vector<U> ids, inv;
    std::vector<Phrase> refs;
    std::vector<U> vo;
    const uint8_t* vocab = nullptr;
    U n = 0, m = 0, k = 0;
    std::vector<Word> words;
    std::vector<RankRow> rr;
    U singleton_groups = 0, shared_groups = 0, singleton_rows = 0, shared_rows = 0;
    U last_successor = 0, successor_backsteps = 0;
    U last_union_successor = 0, union_successor_backsteps = 0;
    bool have_successor = false, have_union_successor = false;

    Former(const std::string& raw, const std::string& cols) {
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
    }
    std::vector<uint8_t> vocab_storage;

    U stride(U id) const { return refs[id].stride; }
    bool terminal(U id) const { return refs[id].p + refs[id].stride == n; }
    U key_len(U id, U off) const { return refs[id].stride - off + (terminal(id) ? 0 : 8); }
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

    // Same finite-reference order as lift.cpp View::compare.  No lower-level
    // continuation is consulted until equal keys are merged by Psi.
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

    U lcp(U a, U b) const {
        check(a <= n && b <= n, "lcp position");
        U h = 0;
        while (a + h < n && b + h < n && text[a + h] == text[b + h]) ++h;
        return h;
    }

    void form(const std::string& output) {
        std::vector<Item> items;
        for (U id = 0; id < k; ++id) {
            check(words[id + 1].begin - words[id].begin == refs[id].freq, "rank interval");
            for (U off = 0; off < refs[id].stride; ++off) items.push_back({id, off});
        }
        auto cmp = [&](const Item& a, const Item& b) { return compare(a, b) < 0; };
        std::sort(items.begin(), items.end(), cmp);
        FILE* out = std::fopen(output.c_str(), "wb");
        check(out != nullptr, "create output");
        U previous = n, rows = 0;
        auto emit = [&](U p, U h, U b) {
            check(p < n, "real row position");
            Row r = row(p, h, unsigned(b));
            check(std::fwrite(&r, sizeof(r), 1, out) == 1, "row write");
            ++rows;
        };
        // Sentinel first, exactly like finite_emit64.hpp: row(n,0,end_predecessor).
        const U end_pred = vocab[vo[ids[m - 1]] + refs[ids[m - 1]].stride - 1];
        Row first = row(n, 0, end_pred);
        check(std::fwrite(&first, sizeof(first), 1, out) == 1, "sentinel write");
        ++rows;
        for (U i = 0; i < items.size();) {
            U j = i + 1;
            while (j < items.size() && !compare(items[i], items[j])) ++j;
            if (j == i + 1) {
                ++singleton_groups;
                const auto [id, off] = items[i];
                for (U r = words[id].begin; r < words[id + 1].begin; ++r) {
                    const U p = rr[r].start + off;
                    const U b = off ? key(id, off)[-1] : rr[r].pred;
                    const U h = lcp(previous, p);
                    if (have_successor && rr[r].next < last_successor) ++successor_backsteps;
                    have_successor = true; last_successor = rr[r].next;
                    emit(p, h, b);
                    previous = p;
                    ++singleton_rows;
                }
            } else {
                ++shared_groups;
                struct Cursor { U id, off, at, end; };
                std::vector<Cursor> cur;
                cur.reserve(j - i);
                for (U t = i; t < j; ++t) {
                    auto [id, off] = items[t];
                    cur.push_back({id, off, words[id].begin, words[id + 1].begin});
                }
                while (!cur.empty()) {
                    U best = 0;
                    for (U t = 1; t < cur.size(); ++t)
                        if (rr[cur[t].at].next < rr[cur[best].at].next) best = t;
                    auto& c = cur[best];
                    const U r = c.at, p = rr[r].start + c.off;
                    const U b = c.off ? key(c.id, c.off)[-1] : rr[r].pred;
                    const U h = lcp(previous, p);
                    if (have_successor && rr[r].next < last_successor) ++successor_backsteps;
                    have_successor = true; last_successor = rr[r].next;
                    if (have_union_successor && rr[r].next < last_union_successor) ++union_successor_backsteps;
                    have_union_successor = true; last_union_successor = rr[r].next;
                    emit(p, h, b);
                    previous = p;
                    ++shared_rows;
                    if (++c.at == c.end) cur.erase(cur.begin() + best);
                }
            }
            i = j;
        }
        check(std::fclose(out) == 0, "close output");
        check(rows == n + 1, "row census");
        std::fprintf(stderr,
            "ROW_STREAM n=%" PRIu64 " parse_occurrences=%" PRIu64 " types=%" PRIu64
            " descriptors=%zu singleton_groups=%" PRIu64 " shared_groups=%" PRIu64
            " singleton_rows=%" PRIu64 " shared_rows=%" PRIu64 " rows=%" PRIu64
            " successor_backsteps=%" PRIu64 " union_successor_backsteps=%" PRIu64
            " inverse_writes=0 row_bytes=%" PRIu64 "\n",
            n, m, k, items.size(), singleton_groups, shared_groups,
            singleton_rows, shared_rows, rows, successor_backsteps,
            union_successor_backsteps, rows * sizeof(Row));
        check(singleton_rows + shared_rows == n, "class coverage");
    }
};
}

int main(int argc, char** argv) {
    if (argc != 4) {
        std::fprintf(stderr, "usage: row_stream RAW PRIVATE_COLUMNS OUTPUT.row43\n");
        return 2;
    }
    Former f(argv[1], argv[2]);
    f.form(argv[3]);
    return 0;
}
