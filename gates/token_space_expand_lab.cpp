// W102 lab prototype: generic symbol-PFP -> full global owned-offset
// suffix-order expansion and one global BWT/wavelet/FM index, for any integer
// symbol alphabet parameterized only by word width/range and the boundary
// policy (content range, SEP, TERM, one global terminator, SEP after every
// document including empty documents).
//
// Deliberately standalone from xsa/src: this is a lab/design prototype, not a
// product stage and not called by any build or product gate. It contains:
//   * a generic SymbolTape/DocumentTable/boundary-policy loader and validator;
//   * an independent direct suffix-array oracle (prefix doubling, radix),
//     oracle only, never called by the expansion builder;
//   * the generic owned-offset expansion: from PFP parse.u64 + typemeta +
//     inverse (the phrase-boundary suffix ranks produced by generic recursive
//     PFP + lift), sort all owned offsets by (finite representative window,
//     then successor phrase rank) in declared lexical symbol slices with
//     global rank bases/carry, and emit the full global suffix permutation;
//   * one global reversed-cyclic BWT/wavelet/FM index built in declared
//     execution rank ranges with global rank/run bases and carry/stitch,
//     plus range-size invariance and global query/oracle;
//   * an independent direct-scan query oracle.
//
// No semantic sharding, no index-boundary size cap, no per-range terminator,
// no per-range independent index, and no query aggregation of range-local
// results. Execution lexical/rank ranges are declared execution-only credits
// and are output-invariant.

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <numeric>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

using std::string;
using std::vector;
using u32 = uint32_t;
using u64 = uint64_t;

static constexpr u32 PFP_W = 8;
static constexpr u32 RANK_BLOCK = 512;
static constexpr u32 SA_STRIDE = 64;

static void need(bool ok, const string& why) {
    if (!ok) throw std::runtime_error(why);
}

// --------------------------------------------------------------- file I/O

static vector<uint8_t> read_bytes(const string& path) {
    std::ifstream f(path, std::ios::binary);
    need(bool(f), "open failed: " + path);
    f.seekg(0, std::ios::end);
    auto n = static_cast<size_t>(f.tellg());
    f.seekg(0, std::ios::beg);
    vector<uint8_t> out(n);
    if (n) f.read(reinterpret_cast<char*>(out.data()), static_cast<std::streamsize>(n));
    need(bool(f) || f.eof(), "read failed: " + path);
    return out;
}

// ------------------------------------------------------- generic alphabet

struct Alphabet {
    string name;
    u32 sigma = 0;        // symbol range 0..sigma-1
    u32 content_max = 0;  // largest content symbol
    u32 sep = 0;          // boundary symbol after every document
    u32 term = 0;         // one global terminator symbol
    u32 levels = 0;       // wavelet levels for this symbol range
    u32 word_bits = 0;    // declared word width parameter (evidence only)
};

static string json_str(const string& text, const string& key) {
    string pat = "\"" + key + "\"";
    auto p = text.find(pat);
    need(p != string::npos, "alphabet json missing key " + key);
    auto q = text.find(':', p);
    need(q != string::npos, "alphabet json malformed key " + key);
    auto a = text.find('"', q);
    need(a != string::npos, "alphabet json malformed string " + key);
    auto b = text.find('"', a + 1);
    need(b != string::npos, "alphabet json malformed string " + key);
    return text.substr(a + 1, b - a - 1);
}

static u64 json_u64(const string& text, const string& key) {
    string pat = "\"" + key + "\"";
    auto p = text.find(pat);
    need(p != string::npos, "alphabet json missing key " + key);
    auto q = text.find(':', p);
    need(q != string::npos, "alphabet json malformed key " + key);
    const char* s = text.c_str() + q + 1;
    while (*s == ' ' || *s == '\t' || *s == '\r' || *s == '\n') ++s;
    char* end = nullptr;
    unsigned long long v = std::strtoull(s, &end, 10);
    need(end != s, "alphabet json bad integer " + key);
    return v;
}

static Alphabet load_alphabet(const string& path) {
    auto b = read_bytes(path);
    string t(b.begin(), b.end());
    Alphabet a;
    a.name = json_str(t, "name");
    a.sigma = static_cast<u32>(json_u64(t, "sigma"));
    a.content_max = static_cast<u32>(json_u64(t, "content_max"));
    a.sep = static_cast<u32>(json_u64(t, "sep"));
    a.term = static_cast<u32>(json_u64(t, "term"));
    a.levels = static_cast<u32>(json_u64(t, "levels"));
    a.word_bits = static_cast<u32>(json_u64(t, "word_bits"));
    need(a.sigma >= 3 && a.content_max < a.sigma && a.sep < a.sigma && a.term < a.sigma,
         "bad alphabet symbol range");
    need(a.content_max < a.sep && a.sep < a.term && a.term + 1 == a.sigma,
         "bad alphabet boundary ordering");
    need(a.levels >= 1 && a.levels <= 31, "bad alphabet wavelet levels");
    need((u64(1) << a.levels) >= a.sigma, "wavelet levels too small for symbol range");
    if (a.levels > 1) need((u64(1) << (a.levels - 1)) < a.sigma, "wavelet levels too large for symbol range");
    need(a.word_bits >= 1 && a.word_bits <= 64, "bad word_bits");
    return a;
}


static vector<u32> read_u32(const string& path) {
    auto b = read_bytes(path);
    need(b.size() % 4 == 0, "not u32 multiple: " + path);
    vector<u32> out(b.size() / 4);
    if (!out.empty()) std::memcpy(out.data(), b.data(), b.size());
    return out;
}

static void write_bytes(const string& path, const void* data, size_t n) {
    std::ofstream f(path, std::ios::binary);
    need(bool(f), "create failed: " + path);
    if (n) f.write(reinterpret_cast<const char*>(data), static_cast<std::streamsize>(n));
    need(bool(f), "write failed: " + path);
}

static void write_u32(const string& path, const vector<u32>& v) {
    write_bytes(path, v.data(), v.size() * 4);
}

static void append_bytes(vector<uint8_t>& out, const void* p, size_t n) {
    const auto* b = reinterpret_cast<const uint8_t*>(p);
    out.insert(out.end(), b, b + n);
}
static void append_u32(vector<uint8_t>& out, u32 v) { append_bytes(out, &v, 4); }
static void append_u64(vector<uint8_t>& out, u64 v) { append_bytes(out, &v, 8); }

static const char* status_for(u64 support, size_t distinct) {
    if (support == 0) return "OFF_CORPUS";
    if (distinct == 1) return "FORCED";
    return "FORK";
}

// ------------------------------------------------------- SymbolTape/DocumentTable

struct DocRow {
    u64 content_start = 0;
    u64 content_end = 0;
    u64 sep_pos = 0;
    u64 token_first = 0;
    u64 token_count = 0;
    u64 empty = 0;
};

struct Tape {
    u64 N = 0, symbols = 0, docs = 0, seps = 0, terms = 0;
    u64 empty_docs = 0;
    vector<u32> S;
    vector<DocRow> rows;
};

static Tape load_tape(const string& path, const string& counts_path, const Alphabet& a) {
    Tape t;
    t.S = read_u32(path);
    t.N = t.S.size();
    need(t.N > 1, "tape too short");
    need(t.S.back() == a.term, "tape must end with one global TERM");
    u64 ds = 0;
    u64 token_first = 0;
    for (u64 p = 0; p < t.N; ++p) {
        u32 v = t.S[p];
        if (v == a.sep) {
            DocRow r;
            r.content_start = ds;
            r.content_end = p;
            r.sep_pos = p;
            r.token_first = token_first;
            r.token_count = p - ds;
            r.empty = (r.token_count == 0) ? 1 : 0;
            t.empty_docs += r.empty;
            token_first += r.token_count;
            t.seps++;
            t.rows.push_back(r);
            ds = p + 1;
        } else if (v == a.term) {
            need(p + 1 == t.N, "TERM must be the single final symbol");
            need(p > 0 && t.S[p - 1] == a.sep, "TERM must follow the final document SEP");
            need(ds == p, "dangling content after final SEP before TERM");
            t.terms++;
        } else {
            need(v <= a.content_max, "invalid content symbol " + std::to_string(v) +
                 " at " + std::to_string(p));
        }
    }
    need(t.terms == 1, "expected exactly one global TERM");
    t.docs = t.rows.size();
    t.seps = t.docs;
    t.symbols = token_first;
    need(t.N == t.symbols + t.docs + 1, "tape length accounting mismatch");
    for (const auto& r : t.rows) {
        need(r.content_end <= t.N && r.token_count == r.content_end - r.content_start, "bad doc row");
    }
    if (!counts_path.empty()) {
        auto counts = read_u32(counts_path);
        need(counts.size() == t.docs, "document counts length mismatch");
        for (size_t i = 0; i < counts.size(); ++i) {
            need(counts[i] == t.rows[i].token_count, "document count mismatch at " + std::to_string(i));
        }
    }
    return t;
}

static void save_docs(const string& path, const Tape& t) {
    vector<uint8_t> out;
    append_bytes(out, "XSTGDOC1", 8);
    append_u64(out, t.docs);
    append_u64(out, t.symbols);
    append_u64(out, t.N);
    for (const auto& r : t.rows) {
        append_u64(out, r.content_start);
        append_u64(out, r.content_end);
        append_u64(out, r.sep_pos);
        append_u64(out, r.token_first);
        append_u64(out, r.token_count);
        append_u64(out, r.empty);
    }
    write_bytes(path, out.data(), out.size());
}

static void load_docs(const string& path, vector<DocRow>& rows, u64& docs, u64& symbols, u64& N) {
    auto b = read_bytes(path);
    need(b.size() >= 32 && std::memcmp(b.data(), "XSTGDOC1", 8) == 0, "bad docs magic");
    std::memcpy(&docs, b.data() + 8, 8);
    std::memcpy(&symbols, b.data() + 16, 8);
    std::memcpy(&N, b.data() + 24, 8);
    need(b.size() == 32 + docs * 48, "bad docs extent");
    rows.resize(docs);
    for (u64 i = 0; i < docs; ++i) {
        const uint8_t* p = b.data() + 32 + i * 48;
        std::memcpy(&rows[i].content_start, p + 0, 8);
        std::memcpy(&rows[i].content_end, p + 8, 8);
        std::memcpy(&rows[i].sep_pos, p + 16, 8);
        std::memcpy(&rows[i].token_first, p + 24, 8);
        std::memcpy(&rows[i].token_count, p + 32, 8);
        std::memcpy(&rows[i].empty, p + 40, 8);
    }
}

// ----------------------------------------------- independent direct SA oracle

static vector<u32> direct_sa_oracle(const vector<u32>& s) {
    const size_t n = s.size();
    vector<u32> sa(n), rnk(n), tmp(n), sa2(n);
    need(n > 0, "empty tape for SA oracle");
    u32 maxv = 0;
    for (u32 v : s) maxv = std::max(maxv, v);
    vector<u32> cnt(std::max<size_t>(size_t(maxv) + 2, n + 2), 0);
    for (u32 v : s) cnt[v + 1]++;
    for (u32 i = 0; i <= maxv; ++i) cnt[i + 1] += cnt[i];
    for (u32 i = 0; i < n; ++i) sa[cnt[s[i]]++] = i;
    u32 classes = 0;
    rnk[sa[0]] = 0;
    for (size_t i = 1; i < n; ++i) {
        if (s[sa[i]] != s[sa[i - 1]]) classes++;
        rnk[sa[i]] = classes;
    }
    classes++;
    for (u64 k = 1; k < n && classes < n; k <<= 1) {
        std::fill(cnt.begin(), cnt.begin() + classes + 2, 0);
        for (u64 i = 0; i < n; ++i) {
            u32 key = (i + k < n) ? rnk[i + k] + 1 : 0;
            cnt[key]++;
        }
        u32 sum = 0;
        for (u32 key = 0; key <= classes; ++key) {
            u32 c = cnt[key];
            cnt[key] = sum;
            sum += c;
        }
        for (u64 i = 0; i < n; ++i) {
            u32 key = (i + k < n) ? rnk[i + k] + 1 : 0;
            sa2[cnt[key]++] = static_cast<u32>(i);
        }
        std::fill(cnt.begin(), cnt.begin() + classes + 2, 0);
        for (u64 idx = 0; idx < n; ++idx) {
            u32 key = rnk[sa2[idx]] + 1;
            cnt[key]++;
        }
        sum = 0;
        for (u32 key = 0; key <= classes + 1; ++key) {
            u32 c = cnt[key];
            cnt[key] = sum;
            sum += c;
        }
        for (u64 idx = 0; idx < n; ++idx) {
            u32 i = sa2[idx];
            u32 key = rnk[i] + 1;
            sa[cnt[key]++] = i;
        }
        tmp[sa[0]] = 0;
        u32 nclasses = 1;
        for (size_t i = 1; i < n; ++i) {
            u32 a = sa[i - 1], b = sa[i];
            u32 a2 = (a + k < n) ? rnk[a + k] : UINT32_MAX;
            u32 b2 = (b + k < n) ? rnk[b + k] : UINT32_MAX;
            if (rnk[a] != rnk[b] || a2 != b2) nclasses++;
            tmp[b] = nclasses - 1;
        }
        rnk.swap(tmp);
        classes = nclasses;
    }
    return sa;
}

static vector<u32> inverse_ranks(const vector<u32>& sa) {
    vector<u32> inv(sa.size());
    for (u32 r = 0; r < sa.size(); ++r) inv[sa[r]] = r + 1;
    return inv;
}

static void save_inv(const string& path, const vector<u32>& inv) {
    u64 m = inv.size();
    unsigned w = (m <= 0xffULL) ? 1 : (m <= 0xffffULL) ? 2 : (m <= 0xffffffffULL) ? 4
               : (m <= ((1ULL << 40) - 1)) ? 5 : 8;
    vector<uint8_t> out(64, 0);
    std::memcpy(out.data(), "XSCINV01", 8);
    std::memcpy(out.data() + 8, &m, 8);
    u64 ww = w;
    std::memcpy(out.data() + 16, &ww, 8);
    for (u32 v : inv) {
        for (unsigned j = 0; j < w; ++j) out.push_back(static_cast<uint8_t>((u64(v) >> (8 * j)) & 0xff));
    }
    write_bytes(path, out.data(), out.size());
}

struct InvTape {
    u64 m = 0;
    vector<u32> a;
};
static InvTape read_inv(const string& path) {
    auto b = read_bytes(path);
    need(b.size() >= 64 && std::memcmp(b.data(), "XSCINV01", 8) == 0, "bad XSCINV01 " + path);
    u64 m, w;
    std::memcpy(&m, b.data() + 8, 8);
    std::memcpy(&w, b.data() + 16, 8);
    need(w >= 1 && w <= 8 && b.size() == 64 + m * w, "bad XSCINV01 extent " + path);
    InvTape t;
    t.m = m;
    t.a.resize(m);
    for (u64 i = 0; i < m; ++i) {
        u64 v = 0;
        std::memcpy(&v, b.data() + 64 + i * w, w);
        t.a[i] = static_cast<u32>(v);
    }
    return t;
}

// --------------------------------------------------------------- PFP parse IO

struct PfpTape {
    u64 m = 0, k = 0;
    vector<u32> ids;
};
static PfpTape read_pfp_ids(const string& path) {
    auto b = read_bytes(path);
    need(b.size() >= 64 && std::memcmp(b.data(), "XSCIDS01", 8) == 0, "bad XSCIDS01 " + path);
    u64 m, k, w;
    std::memcpy(&m, b.data() + 8, 8);
    std::memcpy(&k, b.data() + 16, 8);
    std::memcpy(&w, b.data() + 24, 8);
    need(w >= 1 && w <= 8 && b.size() == 64 + m * w, "bad XSCIDS01 extent " + path);
    PfpTape t;
    t.m = m;
    t.k = k;
    t.ids.resize(m);
    for (u64 i = 0; i < m; ++i) {
        u64 v = 0;
        std::memcpy(&v, b.data() + 64 + i * w, w);
        t.ids[i] = static_cast<u32>(v);
    }
    return t;
}

struct PfpType {
    u64 k = 0, m = 0, n = 0, terminal = 0;
    u64 fw = 0, sw = 0;
    vector<u64> freqs, strides;
};
static PfpType read_pfp_type(const string& path) {
    auto b = read_bytes(path);
    need(b.size() >= 64 && std::memcmp(b.data(), "XSCTYP01", 8) == 0, "bad XSCTYP01 " + path);
    PfpType t;
    std::memcpy(&t.k, b.data() + 8, 8);
    std::memcpy(&t.m, b.data() + 16, 8);
    std::memcpy(&t.n, b.data() + 24, 8);
    std::memcpy(&t.terminal, b.data() + 32, 8);
    std::memcpy(&t.fw, b.data() + 40, 8);
    std::memcpy(&t.sw, b.data() + 48, 8);
    need(t.fw >= 1 && t.fw <= 8 && t.sw >= 1 && t.sw <= 8 && b.size() == 64 + t.k * (t.fw + t.sw),
         "bad XSCTYP01 extent");
    t.freqs.resize(t.k);
    t.strides.resize(t.k);
    for (u64 i = 0; i < t.k; ++i) {
        u64 v = 0;
        std::memcpy(&v, b.data() + 64 + i * t.fw, t.fw);
        t.freqs[i] = v;
    }
    u64 off = 64 + t.k * t.fw;
    for (u64 i = 0; i < t.k; ++i) {
        u64 v = 0;
        std::memcpy(&v, b.data() + off + i * t.sw, t.sw);
        t.strides[i] = v;
    }
    return t;
}

// -------------------------------------------------- generic owned-offset expansion

struct ExpCtx {
    const u32* S = nullptr;
    const u32* occ_of_pos = nullptr;
    const u32* occ_start = nullptr;
    const u32* rep_len = nullptr;
    const u32* succ = nullptr;
    mutable u64 cmp_calls = 0;
    mutable u64 cmp_symbol_steps = 0;
    mutable u64 symbol_decided = 0;
    mutable u64 length_decided = 0;
    mutable u64 equal_window_ties = 0;
    mutable u64 succ_rank_ties = 0;

    int cmp(u32 p, u32 q) const {
        if (p == q) return 0;
        cmp_calls++;
        u32 ia = occ_of_pos[p], ib = occ_of_pos[q];
        u64 sa = occ_start[ia], sb = occ_start[ib];
        u64 enda = sa + rep_len[ia], endb = sb + rep_len[ib];
        need(enda > p && endb > q, "owned offset extent");
        u32 la = static_cast<u32>(enda - p);
        u32 lb = static_cast<u32>(endb - q);
        u32 mn = std::min(la, lb);
        u32 k = 0;
        const u32* pa = S + p;
        const u32* pb = S + q;
        while (k < mn && pa[k] == pb[k]) ++k;
        cmp_symbol_steps += (k + 1);
        if (k < mn) {
            symbol_decided++;
            return pa[k] < pb[k] ? -1 : 1;
        }
        if (la != lb) {
            length_decided++;
            return la < lb ? -1 : 1;
        }
        equal_window_ties++;
        u32 s1 = succ[ia], s2 = succ[ib];
        if (s1 != s2) {
            succ_rank_ties++;
            return s1 < s2 ? -1 : 1;
        }
        return p < q ? -1 : 1;
    }
};

struct SliceStat {
    u64 slice_id = 0;
    u64 symbol_lo = 0, symbol_hi = 0;
    u64 rank_lo = 0, rank_hi = 0, rows = 0;
    u64 nonempty_symbols = 0;
    u64 carry_checksum = 0;
    u64 order_checksum = 0;
};

static int cmd_expand_order(const vector<string>& args) {
    // expand-order TAPE.u32 ALPHABET_JSON PFP_DIR INVERSE OUT_SA.u32 OUT_STATS.json
    //              [--symbol-slice-width K] [--slices-out PATH]
    need(args.size() >= 6,
         "usage: expand-order TAPE ALPHABET PFP_DIR INVERSE OUT_SA OUT_STATS [--symbol-slice-width K] [--slices-out PATH]");
    string tape_path = args[0], alpha_path = args[1], dir = args[2];
    string inv_path = args[3], out_sa = args[4], out_stats = args[5];
    u64 slice_width = 0;
    string slices_out;
    for (size_t i = 6; i < args.size(); ++i) {
        if (args[i] == "--symbol-slice-width" && i + 1 < args.size()) {
            slice_width = std::stoull(args[++i]);
        } else if (args[i] == "--slices-out" && i + 1 < args.size()) {
            slices_out = args[++i];
        } else {
            throw std::runtime_error("unknown expand-order argument " + args[i]);
        }
    }
    Alphabet alpha = load_alphabet(alpha_path);
    vector<u32> tape = read_u32(tape_path);
    const u64 N = tape.size();
    need(N > 0 && N <= 0xFFFFFFFFULL, "bounded prototype tape must fit u32 positions");
    for (u32 v : tape) need(v < alpha.sigma, "tape symbol outside alphabet range");
    PfpTape parse = read_pfp_ids(dir + "/parse.u64");
    PfpType ty = read_pfp_type(dir + "/typemeta");
    InvTape pinv = read_inv(inv_path);
    need(ty.n == N && ty.m == parse.m && ty.k == parse.k, "PFP geometry mismatch");
    need(ty.terminal < ty.k, "terminal word missing");
    need(pinv.m == parse.m, "P1 inverse length mismatch");
    // Validate the inverse is a permutation of 1..m (END rank 0 only at the end).
    {
        vector<uint8_t> seen(pinv.m, 0);
        for (u32 r : pinv.a) {
            need(r >= 1 && r <= pinv.m, "inverse rank out of range");
            need(!seen[r - 1], "inverse not a permutation");
            seen[r - 1] = 1;
        }
    }
    // Sum word frequencies/owned distinct strides against the census, and
    // check the parse tape's word counts and total owned coverage.
    u64 freq_sum = 0, owned_distinct = 0, total_stride = 0;
    vector<u64> id_seen(ty.k, 0);
    for (u64 id = 0; id < ty.k; ++id) {
        need(ty.freqs[id] >= 1 && ty.strides[id] >= 1, "bad word census entry");
        freq_sum += ty.freqs[id];
        owned_distinct += ty.strides[id];
        total_stride += ty.freqs[id] * ty.strides[id];
    }
    need(ty.freqs[ty.terminal] == 1, "repeated terminal word");
    need(freq_sum == parse.m, "word frequency sum mismatch");
    need(total_stride == N, "owned occurrence stride sum mismatch");
    for (u64 occ = 0; occ < parse.m; ++occ) {
        need(parse.ids[occ] < ty.k, "parse id outside dictionary");
        id_seen[parse.ids[occ]]++;
    }
    for (u64 id = 0; id < ty.k; ++id) need(id_seen[id] == ty.freqs[id], "parse id frequency mismatch");
    // Occurrence starts and owned-offset coverage from the parse tape.
    vector<u32> occ_start(parse.m), rep_len(parse.m), succ(parse.m);
    vector<u32> occ_of_pos(N, UINT32_MAX);
    u64 pos = 0;
    for (u64 occ = 0; occ < parse.m; ++occ) {
        u32 id = parse.ids[occ];
        need(id < ty.k, "parse id outside dictionary");
        u64 stride = ty.strides[id];
        bool term = (id == ty.terminal);
        need(term == (occ + 1 == parse.m), "terminal phrase must be the last occurrence");
        u64 rl = term ? stride : stride + PFP_W;
        need(pos + stride <= N && pos + rl <= N, "occurrence extent overflow");
        occ_start[occ] = static_cast<u32>(pos);
        rep_len[occ] = static_cast<u32>(rl);
        for (u64 d = 0; d < stride; ++d) {
            need(occ_of_pos[pos + d] == UINT32_MAX, "owned-offset overlap");
            occ_of_pos[pos + d] = static_cast<u32>(occ);
        }
        succ[occ] = (occ + 1 < parse.m) ? pinv.a[occ + 1] : 0;
        pos += stride;
    }
    need(pos == N, "owned-offset coverage mismatch");
    for (u64 p = 0; p < N; ++p) need(occ_of_pos[p] != UINT32_MAX, "uncovered owned offset");

    // Counting buckets by leading window symbol: declared lexical slices are
    // contiguous symbol intervals of this one global order; no per-slice TERM
    // and no per-slice independent index.
    vector<u64> sym_count(alpha.sigma, 0);
    for (u64 p = 0; p < N; ++p) sym_count[tape[p]]++;
    vector<u64> sym_base(alpha.sigma + 1, 0);
    for (u32 s = 0; s < alpha.sigma; ++s) sym_base[s + 1] = sym_base[s] + sym_count[s];
    need(sym_base[alpha.sigma] == N, "symbol bucket sum mismatch");
    vector<u32> order(N);
    {
        vector<u64> cursor(sym_base.begin(), sym_base.begin() + alpha.sigma);
        for (u64 p = 0; p < N; ++p) order[cursor[tape[p]]++] = static_cast<u32>(p);
    }
    ExpCtx ctx;
    ctx.S = tape.data();
    ctx.occ_of_pos = occ_of_pos.data();
    ctx.occ_start = occ_start.data();
    ctx.rep_len = rep_len.data();
    ctx.succ = succ.data();

    u64 carry_checksum = 1469598103934665603ULL;
    vector<SliceStat> slices;
    u64 nonempty_slice_count = 0;
    u64 global_rows_done = 0;
    u64 step = (slice_width == 0 || slice_width >= alpha.sigma) ? alpha.sigma : slice_width;
    for (u64 slo = 0; slo < alpha.sigma; slo += step) {
        u64 shi = std::min<u64>(alpha.sigma, slo + step);
        u64 rank_lo = sym_base[slo], rank_hi = sym_base[shi];
        u64 rows = rank_hi - rank_lo;
        need(rank_lo == global_rows_done, "lexical slice rank base carry mismatch");
        SliceStat st;
        st.slice_id = slices.size();
        st.symbol_lo = slo;
        st.symbol_hi = shi;
        st.rank_lo = rank_lo;
        st.rank_hi = rank_hi;
        st.rows = rows;
        u64 nonempty = 0;
        for (u64 s = slo; s < shi; ++s) {
            u64 lo = sym_base[s], hi = sym_base[s + 1];
            if (hi > lo) {
                nonempty++;
                if (hi - lo > 1) {
                    std::sort(order.begin() + lo, order.begin() + hi,
                              [&](u32 x, u32 y) { return ctx.cmp(x, y) < 0; });
                }
            }
        }
        st.nonempty_symbols = nonempty;
        carry_checksum = (carry_checksum ^ rank_lo) * 1099511628211ULL;
        carry_checksum = (carry_checksum ^ rank_hi) * 1099511628211ULL;
        carry_checksum = (carry_checksum ^ rows) * 1099511628211ULL;
        st.carry_checksum = carry_checksum;
        if (rows > 0) nonempty_slice_count++;
        global_rows_done = rank_hi;
        if (slices_out.size() || rows > 0) slices.push_back(st);
    }
    need(global_rows_done == N, "lexical slice coverage mismatch");

    // Verify the emitted permutation is strict increasing under the specific
    // owned-offset key; this is the only order check the builder performs.
    {
        vector<uint8_t> seen(N, 0);
        for (u64 r = 0; r < N; ++r) {
            need(order[r] < N && !seen[order[r]], "expansion not a permutation");
            seen[order[r]] = 1;
            if (r > 0) need(ctx.cmp(order[r - 1], order[r]) < 0, "expansion order not strict");
        }
    }
    write_u32(out_sa, order);

    // Record slice order checksums for nonempty slices.
    for (auto& st : slices) {
        if (st.rows == 0) continue;
        u64 h = 1469598103934665603ULL;
        for (u64 r = st.rank_lo; r < st.rank_hi; ++r) {
            h = (h ^ order[r]) * 1099511628211ULL;
        }
        st.order_checksum = h;
    }
    if (!slices_out.empty()) {
        std::ofstream so(slices_out);
        need(bool(so), "create " + slices_out);
        so << "{\n \"schema\": \"sxgc-token-space-expansion-lexical-slices-w102-v1\",\n"
           << " \"execution_only\": true,\n \"output_invariant\": true,\n"
           << " \"semantic_shards\": false,\n \"per_slice_terminators\": 0,\n"
           << " \"per_slice_indexes\": false,\n"
           << " \"slice_kind\": \"contiguous_symbol_interval\",\n"
           << " \"symbol_slice_width\": " << slice_width << ",\n"
           << " \"sigma\": " << alpha.sigma << ",\n \"n\": " << N << ",\n"
           << " \"global_rank_total\": " << global_rows_done << ",\n"
           << " \"carry_checksum\": " << carry_checksum << ",\n"
           << " \"slices\": [\n";
        bool first = true;
        for (const auto& st : slices) {
            if (st.rows == 0) continue;
            if (!first) so << ",\n";
            first = false;
            so << "  {\"slice_id\": " << st.slice_id
               << ", \"symbol_lo\": " << st.symbol_lo << ", \"symbol_hi\": " << st.symbol_hi
               << ", \"rank_lo\": " << st.rank_lo << ", \"rank_hi\": " << st.rank_hi
               << ", \"rows\": " << st.rows << ", \"rank_base\": " << st.rank_lo
               << ", \"nonempty_symbols\": " << st.nonempty_symbols
               << ", \"carry_checksum\": " << st.carry_checksum
               << ", \"order_checksum\": " << st.order_checksum << "}";
        }
        so << "\n ]\n}\n";
    }
    {
        std::ofstream o(out_stats);
        need(bool(o), "create " + out_stats);
        o << "{\n"
          << " \"schema\": \"sxgc-token-space-expansion-w102-v1\",\n"
          << " \"alphabet_name\": \"" << alpha.name << "\",\n"
          << " \"sigma\": " << alpha.sigma << ",\n"
          << " \"word_bits\": " << alpha.word_bits << ",\n"
          << " \"n\": " << N << ",\n"
          << " \"m\": " << parse.m << ",\n"
          << " \"k\": " << parse.k << ",\n"
          << " \"owned_offsets\": " << N << ",\n"
          << " \"owned_distinct_strides\": " << owned_distinct << ",\n"
          << " \"terminal_id\": " << ty.terminal << ",\n"
          << " \"pfp_word_width\": " << PFP_W << ",\n"
          << " \"symbol_slice_width\": " << slice_width << ",\n"
          << " \"slice_count\": " << slices.size() << ",\n"
          << " \"nonempty_slice_count\": " << nonempty_slice_count << ",\n"
          << " \"global_rank_total\": " << global_rows_done << ",\n"
          << " \"carry_checksum\": " << carry_checksum << ",\n"
          << " \"cmp_calls\": " << ctx.cmp_calls << ",\n"
          << " \"cmp_symbol_steps\": " << ctx.cmp_symbol_steps << ",\n"
          << " \"cmp_symbol_decided\": " << ctx.symbol_decided << ",\n"
          << " \"cmp_length_decided\": " << ctx.length_decided << ",\n"
          << " \"cmp_equal_window_ties\": " << ctx.equal_window_ties << ",\n"
          << " \"cmp_succ_rank_ties\": " << ctx.succ_rank_ties << ",\n"
          << " \"order_permutation\": true,\n"
          << " \"order_strict_increasing\": true,\n"
          << " \"order_bytes\": " << (N * 4) << "\n"
          << "}\n";
    }
    std::cout << "EXPAND_ORDER N=" << N << " m=" << parse.m << " k=" << parse.k
              << " owned=" << N << " owned_distinct=" << owned_distinct << " slice_width=" << slice_width
              << " slices=" << slices.size() << " cmp_calls=" << ctx.cmp_calls
              << " equal_window_ties=" << ctx.equal_window_ties
              << " succ_rank_ties=" << ctx.succ_rank_ties << "\n";
    return 0;
}

// --------------------------------------------------------------- wavelet

struct WaveletGlobal {
    u64 n = 0;
    u32 sigma = 0, levels = 0;
    vector<u64> zeros;
    vector<vector<uint8_t>> packed;
    vector<vector<u64>> rb;
    u64 nbytes = 0, nblocks = 0;

    void load(const string& path, const Alphabet& a) {
        auto b = read_bytes(path);
        need(b.size() >= 40 && std::memcmp(b.data(), "XSTGW101", 8) == 0, "bad wavelet magic");
        u32 ver = 0, res = 0, rank_block = 0, pad = 0;
        std::memcpy(&ver, b.data() + 8, 4);
        std::memcpy(&res, b.data() + 12, 4);
        std::memcpy(&n, b.data() + 16, 8);
        std::memcpy(&sigma, b.data() + 24, 4);
        std::memcpy(&levels, b.data() + 28, 4);
        std::memcpy(&rank_block, b.data() + 32, 4);
        std::memcpy(&pad, b.data() + 36, 4);
        need(ver == 1 && res == 0 && pad == 0, "bad wavelet header version/reserved");
        need(sigma == a.sigma && levels == a.levels && rank_block == RANK_BLOCK, "bad wavelet schema params");
        need(b.size() >= 40 + 8 * levels, "bad wavelet header extent");
        zeros.resize(levels);
        for (u32 lv = 0; lv < levels; ++lv) std::memcpy(&zeros[lv], b.data() + 40 + 8 * lv, 8);
        nbytes = (n + 7) / 8;
        nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
        size_t off = 40 + 8 * levels;
        packed.resize(levels);
        rb.resize(levels);
        for (u32 lv = 0; lv < levels; ++lv) {
            need(off + nbytes + nblocks * 8 <= b.size(), "bad wavelet level extent");
            packed[lv].assign(b.begin() + off, b.begin() + off + nbytes);
            u64 padded = ((nbytes + 7) / 8) * 8;
            packed[lv].resize(padded, 0);
            off += nbytes;
            rb[lv].resize(nblocks);
            std::memcpy(rb[lv].data(), b.data() + off, nblocks * 8);
            off += nblocks * 8;
        }
        need(off == b.size(), "bad wavelet extent");
    }

    static WaveletGlobal build(const vector<u32>& bwt, const Alphabet& a,
                               u64 range_ranks, u64& carry_checksum, u64& chunks_total) {
        const u64 n = bwt.size();
        WaveletGlobal w;
        w.n = n;
        w.sigma = a.sigma;
        w.levels = a.levels;
        w.nbytes = (n + 7) / 8;
        w.nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
        w.zeros.assign(a.levels, 0);
        w.packed.resize(a.levels);
        w.rb.resize(a.levels);
        const u64 nbytes = w.nbytes, nblocks = w.nblocks;
        vector<u32> cur = bwt, next(n);
        carry_checksum = 1469598103934665603ULL;
        chunks_total = 0;
        for (u32 lv = 0; lv < a.levels; ++lv) {
            const u32 bitpos = a.levels - 1 - lv;
            vector<std::pair<u64, u64>> chunks;
            if (range_ranks == 0 || range_ranks >= n) chunks.push_back({0, n});
            else for (u64 lo = 0; lo < n; lo += range_ranks) chunks.push_back({lo, std::min<u64>(n, lo + range_ranks)});
            chunks_total += chunks.size();
            vector<u64> local_zeros(chunks.size(), 0);
            u64 total_zeros = 0;
            for (size_t c = 0; c < chunks.size(); ++c) {
                auto [lo, hi] = chunks[c];
                u64 z = 0;
                for (u64 p = lo; p < hi; ++p) if (((cur[p] >> bitpos) & 1u) == 0) ++z;
                local_zeros[c] = z;
                total_zeros += z;
            }
            vector<u64> zbase(chunks.size()), obase(chunks.size());
            u64 cz = 0, co = 0;
            for (size_t c = 0; c < chunks.size(); ++c) {
                zbase[c] = cz;
                obase[c] = total_zeros + co;
                u64 rows = chunks[c].second - chunks[c].first;
                u64 z = local_zeros[c];
                cz += z;
                co += rows - z;
                carry_checksum = (carry_checksum ^ zbase[c]) * 1099511628211ULL;
                carry_checksum = (carry_checksum ^ obase[c]) * 1099511628211ULL;
            }
            need(cz == total_zeros && co == n - total_zeros, "range carry accounting mismatch");
            w.zeros[lv] = total_zeros;
            vector<uint8_t> packed(((nbytes + 7) / 8) * 8, 0);
            vector<u64> rb(nblocks, 0);
            u64 running_ones = 0;
            for (size_t c = 0; c < chunks.size(); ++c) {
                auto [lo, hi] = chunks[c];
                u64 z = zbase[c], o = obase[c];
                u64 local_z = 0, local_o = 0;
                for (u64 p = lo; p < hi; ++p) {
                    u32 sym = cur[p];
                    u32 bit = (sym >> bitpos) & 1u;
                    if (p % RANK_BLOCK == 0) {
                        need(p / RANK_BLOCK < w.nblocks, "rank block overflow");
                        rb[p / RANK_BLOCK] = running_ones;
                    }
                    if (bit) {
                        packed[p >> 3] |= static_cast<uint8_t>(1u << (p & 7));
                        next[o++] = sym;
                        local_o++;
                        running_ones++;
                    } else {
                        next[z++] = sym;
                        local_z++;
                    }
                }
                need(local_z == local_zeros[c], "chunk zero count mismatch");
                need(local_o == (hi - lo) - local_zeros[c], "chunk one count mismatch");
            }
            w.packed[lv] = std::move(packed);
            w.rb[lv] = std::move(rb);
            cur.swap(next);
        }
        return w;
    }

    void save(const string& path) const {
        vector<uint8_t> out;
        out.reserve(40 + 8 * levels + levels * (nbytes + nblocks * 8));
        append_bytes(out, "XSTGW101", 8);
        append_u32(out, 1);
        append_u32(out, 0);
        append_u64(out, n);
        append_u32(out, sigma);
        append_u32(out, levels);
        append_u32(out, RANK_BLOCK);
        append_u32(out, 0);
        for (u32 lv = 0; lv < levels; ++lv) append_u64(out, zeros[lv]);
        for (u32 lv = 0; lv < levels; ++lv) {
            append_bytes(out, packed[lv].data(), nbytes);
            append_bytes(out, rb[lv].data(), nblocks * 8);
        }
        write_bytes(path, out.data(), out.size());
    }

    inline uint8_t bit_at_level(u32 lv, u64 idx) const {
        return (packed[lv][idx >> 3] >> (idx & 7)) & 1u;
    }

    u64 rank1(u32 lv, u64 pos, u64* steps) const {
        if (steps) (*steps)++;
        if (pos == 0) return 0;
        if (pos > n) pos = n;
        u64 block = pos >> 9;
        u64 start = block << 9;
        if (block >= nblocks) { block = nblocks - 1; start = block << 9; }
        u64 base = rb[lv][block];
        u64 rem = pos - start;
        if (rem == 0) return base;
        const uint8_t* p = packed[lv].data();
        u64 w0 = start >> 6;
        u64 w1 = pos >> 6;
        u64 ones = 0;
        for (u64 w = w0; w < w1; ++w) {
            u64 v = 0;
            std::memcpy(&v, p + w * 8, 8);
            ones += __builtin_popcountll(v);
        }
        u32 rem_bits = pos & 63;
        if (rem_bits != 0) {
            u64 v = 0;
            std::memcpy(&v, p + w1 * 8, 8);
            ones += __builtin_popcountll(v & ((1ULL << rem_bits) - 1ULL));
        }
        return base + ones;
    }

    u64 rank_symbol(u32 sym, u64 pos, u64* steps = nullptr) const {
        if (pos == 0 || sym >= sigma) return 0;
        if (pos > n) pos = n;
        u64 l = 0, r = pos;
        for (u32 lv = 0; lv < levels; ++lv) {
            u32 bit = (sym >> (levels - 1 - lv)) & 1u;
            u64 ol = rank1(lv, l, steps);
            u64 orr = rank1(lv, r, steps);
            if (bit) {
                l = zeros[lv] + ol;
                r = zeros[lv] + orr;
            } else {
                l -= ol;
                r -= orr;
            }
        }
        return r - l;
    }

    u32 access(u64 idx, u64* steps = nullptr) const {
        u64 pos = idx;
        u32 val = 0;
        for (u32 lv = 0; lv < levels; ++lv) {
            u32 bit = bit_at_level(lv, pos);
            val |= bit << (levels - 1 - lv);
            u64 ones = rank1(lv, pos, steps);
            pos = bit ? (zeros[lv] + ones) : (pos - ones);
        }
        return val;
    }

    std::map<u32, u64> histogram(u64 lo, u64 hi, u64* steps = nullptr) const {
        std::map<u32, u64> out;
        if (lo >= hi) return out;
        std::vector<std::tuple<u32, u64, u64, u32>> stack;
        stack.emplace_back(0, lo, hi, 0);
        while (!stack.empty()) {
            auto [lv, l, r, val] = stack.back();
            stack.pop_back();
            if (l >= r) continue;
            if (lv == levels) { out[val] += r - l; continue; }
            u64 ol = rank1(lv, l, steps);
            u64 orr = rank1(lv, r, steps);
            u64 zl = l - ol, zr = r - orr;
            u32 bitpos = levels - 1 - lv;
            if (zr > zl) stack.emplace_back(lv + 1, zl, zr, val);
            if (orr > ol) stack.emplace_back(lv + 1, zeros[lv] + ol, zeros[lv] + orr, val | (1u << bitpos));
        }
        return out;
    }

    bool validate_invariants(u64& bad, u64& checks) const {
        bad = 0;
        checks = 0;
        for (u32 lv = 0; lv < levels; ++lv) {
            if (zeros[lv] > n) { bad++; continue; }
            u64 cum = 0;
            for (u64 b = 0; b < nblocks; ++b) {
                if (rb[lv][b] != cum) bad++;
                u64 start = b * RANK_BLOCK;
                u64 end = std::min<u64>(n, start + RANK_BLOCK);
                u64 ones = 0;
                for (u64 p = start; p < end; ++p) ones += bit_at_level(lv, p);
                cum += ones;
                checks++;
            }
            if (zeros[lv] != n - cum) bad++;
            if (n % 8) {
                uint8_t mask = static_cast<uint8_t>(~((1u << (n % 8)) - 1u));
                if (packed[lv][nbytes - 1] & mask) bad++;
            }
        }
        return bad == 0;
    }
};

// --------------------------------------------------------------- global index

static vector<u32> derive_q(const vector<u32>& S, const Alphabet& a) {
    const u64 n = S.size();
    need(n >= 1 && S[n - 1] == a.term, "derive_q needs the one global TERM at the end");
    vector<u32> Q;
    Q.reserve(n);
    for (u64 i = n - 1; i-- > 0;) Q.push_back(S[i]);
    Q.push_back(a.term);
    return Q;
}

struct GlobalIndex {
    u64 N = 0, symbols = 0, docs = 0;
    Alphabet alpha;
    vector<DocRow> drows;
    vector<u64> C;
    WaveletGlobal w;
    vector<u64> sa_samples;
    u64 stride = SA_STRIDE;

    void load(const string& dir) {
        alpha = load_alphabet(dir + "/alphabet.json");
        load_docs(dir + "/docs.bin", drows, docs, symbols, N);
        auto cb = read_bytes(dir + "/c_table.bin");
        need(cb.size() >= 16 && std::memcmp(cb.data(), "XSTGC101", 8) == 0, "bad C table magic");
        u32 sig = 0, res = 0;
        std::memcpy(&sig, cb.data() + 8, 4);
        std::memcpy(&res, cb.data() + 12, 4);
        need(sig == alpha.sigma && res == 0, "bad C table header");
        need(cb.size() == 16 + (u64(alpha.sigma) + 1) * 8, "bad C table extent");
        C.resize(u64(alpha.sigma) + 1);
        std::memcpy(C.data(), cb.data() + 16, (u64(alpha.sigma) + 1) * 8);
        need(C[0] == 0 && C[alpha.sigma] == N, "bad C table bounds");
        for (u32 i = 0; i < alpha.sigma; ++i) need(C[i] <= C[i + 1], "C table not monotone");
        w.load(dir + "/wavelet.bin", alpha);
        need(w.n == N, "wavelet N mismatch");
        auto sb = read_bytes(dir + "/sa_samples.bin");
        need(sb.size() >= 32 && std::memcmp(sb.data(), "XSTGSA01", 8) == 0, "bad SA samples magic");
        u32 st = 0, res2 = 0;
        u64 cnt = 0, nsa = 0;
        std::memcpy(&nsa, sb.data() + 8, 8);
        std::memcpy(&st, sb.data() + 16, 4);
        std::memcpy(&res2, sb.data() + 20, 4);
        std::memcpy(&cnt, sb.data() + 24, 8);
        need(nsa == N && st == SA_STRIDE && res2 == 0, "bad SA samples header");
        need(cnt == (N + SA_STRIDE - 1) / SA_STRIDE && sb.size() == 32 + cnt * 8, "bad SA samples extent");
        sa_samples.resize(cnt);
        std::memcpy(sa_samples.data(), sb.data() + 32, cnt * 8);
    }
};

// --------------------------------------------------------------- build-index

static int cmd_build_index(const vector<string>& args) {
    // build-index S.u32 ALPHABET_JSON SA_Q.u32 OUT_DIR RANGE_RANKS [COUNTS.u32]
    need(args.size() >= 5,
         "usage: build-index S.u32 ALPHABET_JSON SA_Q.u32 OUT_DIR RANGE_RANKS [COUNTS.u32]");
    string s_path = args[0], alpha_path = args[1], sa_path = args[2], out_dir = args[3];
    u64 range_ranks = std::stoull(args[4]);
    string counts_path = args.size() >= 6 ? args[5] : "";
    Alphabet alpha = load_alphabet(alpha_path);
    Tape t = load_tape(s_path, counts_path, alpha);
    vector<u32> saq = read_u32(sa_path);
    need(saq.size() == t.N, "SA_Q length mismatch");
    {
        vector<uint8_t> seen(t.N, 0);
        for (u32 p : saq) { need(p < t.N && !seen[p], "SA_Q not a permutation"); seen[p] = 1; }
    }
    vector<u32> Q = derive_q(t.S, alpha);
    vector<u32> bwt(t.N);
    u64 range_count = 0;
    vector<std::array<u64, 4>> ranges;
    u64 pos = 0;
    while (pos < t.N) {
        u64 hi = (range_ranks == 0 || range_ranks >= t.N) ? t.N : std::min<u64>(t.N, pos + range_ranks);
        for (u64 r = pos; r < hi; ++r) {
            u32 s = saq[r];
            u32 prev = (s == 0) ? static_cast<u32>(t.N - 1) : s - 1;
            bwt[r] = Q[prev];
        }
        ranges.push_back({pos, hi, hi - pos, (pos + SA_STRIDE - 1) / SA_STRIDE});
        range_count++;
        pos = hi;
    }
    vector<u64> counts(alpha.sigma, 0);
    for (u64 r = 0; r < t.N; ++r) {
        need(bwt[r] < alpha.sigma, "BWT symbol outside alphabet");
        counts[bwt[r]]++;
    }
    need(counts[alpha.term] == 1, "BWT must carry exactly one global TERM");
    vector<u64> C(u64(alpha.sigma) + 1, 0);
    for (u32 i = 0; i < alpha.sigma; ++i) C[i + 1] = C[i] + counts[i];
    need(C[alpha.sigma] == t.N, "C table total mismatch");
    // BWT inversion reproduces S exactly.
    {
        vector<u64> seen_sym(alpha.sigma, 0);
        vector<u64> lf(t.N);
        for (u64 r = 0; r < t.N; ++r) {
            u32 sym = bwt[r];
            lf[r] = C[sym] + seen_sym[sym];
            seen_sym[sym]++;
        }
        u64 row = C[alpha.term];
        vector<u32> R(t.N);
        R[0] = alpha.term;
        for (u64 i = t.N - 1; i >= 1; --i) {
            R[i] = bwt[row];
            row = lf[row];
        }
        for (u64 i = 0; i < t.N; ++i) {
            need(R[i] == t.S[t.N - 1 - i], "global BWT inversion failed at " + std::to_string(i));
        }
    }
    u64 carry_checksum = 0, chunks_total = 0;
    WaveletGlobal w = WaveletGlobal::build(
        bwt, alpha, static_cast<u32>(std::min<u64>(range_ranks, UINT32_MAX)), carry_checksum, chunks_total);
    u64 bad = 0, checks = 0;
    need(w.validate_invariants(bad, checks) && bad == 0, "wavelet invariants failed");
    vector<u64> samples((t.N + SA_STRIDE - 1) / SA_STRIDE, 0);
    for (auto& rg : ranges) {
        u64 lo = rg[0], hi = rg[1];
        for (u64 r = lo; r < hi; ++r) {
            if (r % SA_STRIDE == 0) {
                u64 sa_r = (u64(saq[r]) + 1) % t.N;
                need(sa_r < t.N, "SA_R out of range");
                samples[r / SA_STRIDE] = sa_r;
            }
        }
    }
    save_docs(out_dir + "/docs.bin", t);
    {
        auto ab = read_bytes(alpha_path);
        write_bytes(out_dir + "/alphabet.json", ab.data(), ab.size());
    }
    {
        vector<uint8_t> cb;
        append_bytes(cb, "XSTGC101", 8);
        append_u32(cb, alpha.sigma);
        append_u32(cb, 0);
        append_bytes(cb, C.data(), (u64(alpha.sigma) + 1) * 8);
        write_bytes(out_dir + "/c_table.bin", cb.data(), cb.size());
    }
    w.save(out_dir + "/wavelet.bin");
    {
        vector<uint8_t> sb;
        append_bytes(sb, "XSTGSA01", 8);
        append_u64(sb, t.N);
        append_u32(sb, SA_STRIDE);
        append_u32(sb, 0);
        u64 cnt = samples.size();
        append_u64(sb, cnt);
        append_bytes(sb, samples.data(), cnt * 8);
        write_bytes(out_dir + "/sa_samples.bin", sb.data(), sb.size());
    }
    write_u32(out_dir + "/debug_bwt.u32", bwt);
    {
        std::ofstream rd(out_dir + "/range_dir.json");
        need(bool(rd), "create range_dir.json");
        rd << "{\n \"schema\": \"sxgc-token-space-global-range-directory-w102-v1\",\n"
           << " \"execution_only\": true,\n"
           << " \"output_invariant\": true,\n"
           << " \"semantic_shards\": false,\n"
           << " \"per_range_terminators\": 0,\n"
           << " \"per_range_indexes\": false,\n"
           << " \"range_policy\": {\"kind\": \"contiguous_rank_interval_credit\", \"range_ranks\": "
           << range_ranks << "},\n"
           << " \"n_symbols\": " << t.N << ",\n"
           << " \"range_count\": " << range_count << ",\n"
           << " \"ranges\": [\n";
        for (size_t i = 0; i < ranges.size(); ++i) {
            rd << "  {\"range_id\": " << i << ", \"rank_lo\": " << ranges[i][0]
               << ", \"rank_hi\": " << ranges[i][1] << ", \"rows\": " << ranges[i][2]
               << ", \"rank_base\": " << ranges[i][0]
               << ", \"sa_sample_base\": " << ranges[i][3] << "}"
               << (i + 1 < ranges.size() ? "," : "") << "\n";
        }
        rd << " ]\n}\n";
    }
    {
        std::ofstream bs(out_dir + "/build_stats.json");
        need(bool(bs), "create build_stats.json");
        bs << "{\n"
           << " \"alphabet_name\": \"" << alpha.name << "\",\n"
           << " \"sigma\": " << alpha.sigma << ",\n"
           << " \"wavelet_levels\": " << alpha.levels << ",\n"
           << " \"n_symbols\": " << t.N << ",\n"
           << " \"docs\": " << t.docs << ",\n"
           << " \"symbols\": " << t.symbols << ",\n"
           << " \"empty_docs\": " << t.empty_docs << ",\n"
           << " \"separator_count\": " << t.seps << ",\n"
           << " \"terminator_count\": " << t.terms << ",\n"
           << " \"terminator_position\": " << (t.N - 1) << ",\n"
           << " \"range_ranks\": " << range_ranks << ",\n"
           << " \"range_count\": " << range_count << ",\n"
           << " \"wavelet_chunks_total\": " << chunks_total << ",\n"
           << " \"wavelet_carry_checksum\": " << carry_checksum << ",\n"
           << " \"wavelet_rank_block_checks\": " << checks << ",\n"
           << " \"wavelet_invariants_bad\": " << bad << ",\n"
           << " \"sa_samples_count\": " << samples.size() << ",\n"
           << " \"c_table_entries\": " << (u64(alpha.sigma) + 1) << ",\n"
           << " \"wavelet_bytes\": " << (40 + 8 * u64(alpha.levels) + u64(alpha.levels) * (w.nbytes + w.nblocks * 8)) << ",\n"
           << " \"c_table_bytes\": " << (16 + (u64(alpha.sigma) + 1) * 8) << ",\n"
           << " \"sa_samples_bytes\": " << (32 + samples.size() * 8) << ",\n"
           << " \"docs_bytes\": " << (32 + t.docs * 48) << "\n"
           << "}\n";
    }
    std::cout << "BUILD_GLOBAL_INDEX alphabet=" << alpha.name << " N=" << t.N << " docs=" << t.docs
              << " symbols=" << t.symbols << " seps=" << t.seps << " terms=" << t.terms
              << " range_ranks=" << range_ranks << " ranges=" << range_count
              << " wavelet_chunks=" << chunks_total << " carry_checksum=" << carry_checksum << "\n";
    return 0;
}

// --------------------------------------------------------------- query engine

struct QueryStats {
    string status;
    u64 raw_support = 0, content_support = 0, sep_count = 0;
    std::map<u32, u64> hist;
    u64 lo = 0, hi = 0;
    u64 wavelet_rank_steps = 0, lf_steps = 0, max_lf_steps = 0, rows_located = 0;
    u64 query_us_cold = 0, query_us_warm = 0;
    struct Occ {
        u64 token_virtual_pos = 0, doc_id = 0, token_global_index = 0, token_index_local = 0;
        u32 next_symbol = 0;
        bool end_is_doc_end = false;
    };
    vector<Occ> occs;
    bool truncated = false;
    u64 taken = 0;
    vector<std::pair<u32, u64>> branch_items;
    u64 other = 0;
    bool branch_truncated = false;
    u64 distinct_symbols = 0;
};

static void search_global(const GlobalIndex& idx, const vector<u32>& pat, QueryStats& qs, u64* steps) {
    const Alphabet& a = idx.alpha;
    u64 lo = 0, hi = idx.N;
    for (u32 t : pat) {
        need(t <= a.content_max, "invalid pattern symbol " + std::to_string(t));
        if (t >= a.sigma) { lo = hi = 0; break; }
        u64 c = idx.C[t];
        u64 rlo = idx.w.rank_symbol(t, lo, steps);
        u64 rhi = idx.w.rank_symbol(t, hi, steps);
        lo = c + rlo;
        hi = c + rhi;
        if (lo >= hi) { lo = hi = 0; break; }
    }
    qs.lo = lo;
    qs.hi = hi;
    u64 support = hi - lo;
    qs.raw_support = support;
    if (support == 0) {
        qs.hist.clear();
    } else {
        qs.hist = idx.w.histogram(lo, hi, steps);
    }
    u64 hist_sum = 0;
    qs.content_support = 0;
    qs.sep_count = 0;
    for (auto& [sym, cnt] : qs.hist) {
        need(cnt > 0, "zero histogram count");
        need(sym != a.term, "TERM leaked into next-symbol histogram");
        need(sym < a.sigma, "histogram symbol outside alphabet");
        hist_sum += cnt;
        if (sym == a.sep) qs.sep_count += cnt;
        else {
            need(sym <= a.content_max, "non-content non-SEP next symbol");
            qs.content_support += cnt;
        }
    }
    need(hist_sum == support && qs.content_support + qs.sep_count == support, "histogram accounting mismatch");
    qs.distinct_symbols = qs.hist.size();
    qs.status = status_for(support, qs.distinct_symbols);
}

static void locate_occurrences(const GlobalIndex& idx, const vector<u32>& pat, QueryStats& qs, u64 limit, u64* steps) {
    const Alphabet& a = idx.alpha;
    u64 depth = pat.size();
    u64 taken = 0;
    for (u64 row = qs.lo; row < qs.hi; ++row) {
        if (taken >= limit) { qs.truncated = true; break; }
        u64 cur = row, steps_lf = 0;
        while (cur % SA_STRIDE != 0) {
            u32 sym = idx.w.access(cur, steps);
            need(sym < a.sigma, "LF access symbol outside alphabet");
            u64 lf = idx.C[sym] + idx.w.rank_symbol(sym, cur, steps);
            need(lf < idx.N, "LF out of range");
            cur = lf;
            steps_lf++;
            need(steps_lf <= idx.N, "LF walk did not reach sample");
        }
        u64 sample = idx.sa_samples[cur / SA_STRIDE];
        need(sample < idx.N, "SA sample out of range");
        u64 sa_r = (sample + steps_lf) % idx.N;
        need(sa_r + depth <= idx.N, "SA_R + depth overflow");
        u64 p = idx.N - sa_r - depth;
        u64 lo = 0, hi = idx.drows.size();
        while (lo + 1 < hi) {
            u64 mid = (lo + hi) / 2;
            if (idx.drows[mid].content_start <= p) lo = mid; else hi = mid;
        }
        need(lo < idx.drows.size(), "occurrence doc lookup failed");
        const DocRow& d = idx.drows[lo];
        need(p >= d.content_start && p < d.content_end, "occurrence outside document content");
        need(p + depth <= d.content_end, "occurrence crosses document boundary");
        u32 next_symbol = idx.w.access(row, steps);
        need(next_symbol != a.term, "TERM next symbol in occurrence");
        bool ends = (p + depth == d.content_end);
        need((next_symbol == a.sep) == ends, "next symbol disagrees with document end");
        if (!ends) need(next_symbol <= a.content_max, "non-SEP non-content next symbol");
        QueryStats::Occ o;
        o.token_virtual_pos = p;
        o.doc_id = lo;
        o.token_global_index = d.token_first + (p - d.content_start);
        o.token_index_local = p - d.content_start;
        o.next_symbol = next_symbol;
        o.end_is_doc_end = ends;
        qs.occs.push_back(o);
        qs.lf_steps += steps_lf;
        qs.max_lf_steps = std::max(qs.max_lf_steps, steps_lf);
        qs.rows_located++;
        taken++;
    }
    qs.taken = taken;
    if (qs.rows_located < qs.raw_support) qs.truncated = true;
}

static void branch_entries(QueryStats& qs, u64 topk) {
    vector<std::pair<u32, u64>> e;
    for (auto& kv : qs.hist) e.push_back({kv.first, kv.second});
    std::sort(e.begin(), e.end(), [](auto& a, auto& b) {
        if (a.second != b.second) return a.second > b.second;
        return a.first < b.first;
    });
    u64 take = (topk == 0) ? e.size() : std::min<u64>(topk, e.size());
    u64 emitted_sum = 0;
    for (u64 i = 0; i < take; ++i) { qs.branch_items.push_back(e[i]); emitted_sum += e[i].second; }
    qs.other = qs.raw_support - emitted_sum;
    qs.branch_truncated = (take < e.size());
}

static vector<vector<u32>> load_patterns(const string& path, const Alphabet& a) {
    std::ifstream f(path);
    need(bool(f), "open patterns failed: " + path);
    vector<vector<u32>> pats;
    string line;
    while (std::getline(f, line)) {
        std::vector<u32> p;
        const char* s = line.c_str();
        while (*s) {
            while (*s == ' ' || *s == '\t' || *s == '\r' || *s == '\n') ++s;
            if (!*s) break;
            char* end = nullptr;
            unsigned long v = std::strtoul(s, &end, 10);
            need(end != s, "bad pattern integer");
            p.push_back(static_cast<u32>(v));
            s = end;
        }
        if (!p.empty()) pats.push_back(p);
    }
    need(!pats.empty(), "patterns file empty");
    for (auto& p : pats) for (u32 t : p) need(t <= a.content_max, "pattern symbol must be content");
    return pats;
}

static void emit_record(std::ostream& out, size_t pid, const vector<u32>& pat, const string& op,
                        const QueryStats& qs, const Alphabet& a, u64 /*topk*/) {
    out << "{\"type\":\"token_view\",\"op\":\"" << op << "\",\"pattern_id\":" << pid << ",\"pattern\":[";
    for (size_t i = 0; i < pat.size(); ++i) out << (i ? "," : "") << pat[i];
    out << "],\"status\":\"" << qs.status << "\",\"raw_support\":" << qs.raw_support
        << ",\"content_support\":" << qs.content_support << ",\"sep_count\":" << qs.sep_count
        << ",\"vocab_size\":" << (u64(a.content_max) + 1)
        << ",\"byte_interval_width\":0,\"byte_spelling_len\":0"
        << ",\"rows_located\":" << qs.rows_located << ",\"lf_steps\":" << qs.lf_steps
        << ",\"max_lf_steps\":" << qs.max_lf_steps
        << ",\"rejected_start\":0,\"rejected_end\":0,\"rejected_token_mismatch\":0"
        << ",\"rejected_cross_doc\":0,\"rejected_out_of_range\":0"
        << ",\"sidecar_rank_calls\":0,\"sidecar_token_reads\":0"
        << ",\"query_us_cold\":" << qs.query_us_cold << ",\"query_us_warm\":" << qs.query_us_warm;
    if (op == "next-token") {
        out << ",\"next_symbol_histogram\":{";
        bool first = true;
        for (auto& [sym, cnt] : qs.hist) {
            if (!first) out << ",";
            first = false;
            out << "\"" << sym << "\":" << cnt;
        }
        out << "}";
    } else if (op == "branch") {
        out << ",\"branches\":[";
        for (size_t i = 0; i < qs.branch_items.size(); ++i) {
            if (i) out << ",";
            out << "{\"token\":" << qs.branch_items[i].first << ",\"count\":" << qs.branch_items[i].second << "}";
        }
        out << "],\"other\":" << qs.other << ",\"truncated\":" << (qs.branch_truncated ? "true" : "false");
    } else if (op == "query") {
        out << ",\"occurrences\":[";
        for (size_t i = 0; i < qs.occs.size(); ++i) {
            if (i) out << ",";
            auto& o = qs.occs[i];
            out << "{\"token_virtual_pos\":" << o.token_virtual_pos << ",\"doc_id\":" << o.doc_id
                << ",\"token_global_index\":" << o.token_global_index
                << ",\"token_index_local\":" << o.token_index_local
                << ",\"next_symbol\":" << o.next_symbol
                << ",\"end_is_doc_end\":" << (o.end_is_doc_end ? "true" : "false") << "}";
        }
        out << "],\"taken\":" << qs.occs.size() << ",\"truncated\":" << (qs.truncated ? "true" : "false");
    }
    out << "}\n";
}

static int cmd_query_index(const vector<string>& args) {
    need(args.size() >= 6, "usage: query-index INDEX_DIR PATTERNS OP TOPK LIMIT OUT.jsonl");
    string dir = args[0], pat_path = args[1], op = args[2], out_path = args[5];
    u64 topk = std::stoull(args[3]);
    u64 limit = std::stoull(args[4]);
    GlobalIndex idx;
    idx.load(dir);
    auto pats = load_patterns(pat_path, idx.alpha);
    std::ofstream out(out_path);
    need(bool(out), "create " + out_path);
    for (size_t pid = 0; pid < pats.size(); ++pid) {
        QueryStats qs;
        u64 steps = 0;
        auto t0 = std::chrono::steady_clock::now();
        search_global(idx, pats[pid], qs, &steps);
        if (op == "query") locate_occurrences(idx, pats[pid], qs, limit, &steps);
        auto t1 = std::chrono::steady_clock::now();
        QueryStats qs2;
        u64 steps2 = 0;
        auto t2 = std::chrono::steady_clock::now();
        search_global(idx, pats[pid], qs2, &steps2);
        if (op == "query") {
            u64 lim2 = limit;
            locate_occurrences(idx, pats[pid], qs2, lim2, &steps2);
        }
        auto t3 = std::chrono::steady_clock::now();
        need(qs.hist == qs2.hist && qs.raw_support == qs2.raw_support, "cold/warm query mismatch");
        qs.query_us_cold = std::chrono::duration_cast<std::chrono::microseconds>(t1 - t0).count();
        qs.query_us_warm = std::chrono::duration_cast<std::chrono::microseconds>(t3 - t2).count();
        qs.wavelet_rank_steps = steps;
        if (op == "branch") branch_entries(qs, topk);
        emit_record(out, pid, pats[pid], op, qs, idx.alpha, topk);
    }
    std::cerr << "TOKEN_SPACE_GLOBAL_QUERY alphabet=" << idx.alpha.name << " patterns=" << pats.size()
              << " op=" << op << " global_search=true range_aggregation=false range_dir_consulted=false\n";
    return 0;
}

static int cmd_query_oracle(const vector<string>& args) {
    // query-oracle S.u32 ALPHABET_JSON COUNTS|- PATTERNS OP TOPK LIMIT OUT.jsonl
    need(args.size() >= 8,
         "usage: query-oracle S.u32 ALPHABET COUNTS|- PATTERNS OP TOPK LIMIT OUT.jsonl");
    string s_path = args[0], alpha_path = args[1];
    string counts_path = (args[2] == "-") ? "" : args[2];
    string pat_path = args[3], op = args[4], out_path = args[7];
    u64 topk = std::stoull(args[5]);
    u64 limit = std::stoull(args[6]);
    Alphabet a = load_alphabet(alpha_path);
    Tape t = load_tape(s_path, counts_path, a);
    auto pats = load_patterns(pat_path, a);
    std::ofstream out(out_path);
    need(bool(out), "create " + out_path);
    for (size_t pid = 0; pid < pats.size(); ++pid) {
        const auto& pat = pats[pid];
        const u64 depth = pat.size();
        QueryStats qs;
        auto t0 = std::chrono::steady_clock::now();
        for (u64 di = 0; di < t.docs; ++di) {
            const auto& d = t.rows[di];
            if (d.token_count < depth) continue;
            for (u64 local = 0; local + depth <= d.token_count; ++local) {
                const u32* p = t.S.data() + d.content_start + local;
                bool match = true;
                for (u64 j = 0; j < depth; ++j) {
                    if (p[j] != pat[j]) { match = false; break; }
                }
                if (!match) continue;
                u32 next = (local + depth < d.token_count) ? t.S[d.content_start + local + depth] : a.sep;
                qs.hist[next]++;
                qs.raw_support++;
                if (op == "query" && qs.occs.size() < limit) {
                    QueryStats::Occ o;
                    o.token_virtual_pos = d.content_start + local;
                    o.doc_id = di;
                    o.token_global_index = d.token_first + local;
                    o.token_index_local = local;
                    o.next_symbol = next;
                    o.end_is_doc_end = (local + depth == d.token_count);
                    qs.occs.push_back(o);
                }
            }
        }
        if (op == "query" && qs.raw_support > limit) qs.truncated = true;
        auto t1 = std::chrono::steady_clock::now();
        qs.content_support = 0;
        qs.sep_count = 0;
        u64 hist_sum = 0;
        for (auto& [sym, cnt] : qs.hist) {
            hist_sum += cnt;
            need(sym != a.term, "oracle TERM in histogram");
            if (sym == a.sep) qs.sep_count += cnt;
            else {
                need(sym <= a.content_max, "oracle invalid next symbol");
                qs.content_support += cnt;
            }
        }
        need(hist_sum == qs.raw_support && qs.content_support + qs.sep_count == qs.raw_support, "oracle accounting mismatch");
        qs.distinct_symbols = qs.hist.size();
        qs.status = status_for(qs.raw_support, qs.distinct_symbols);
        qs.query_us_cold = std::chrono::duration_cast<std::chrono::microseconds>(t1 - t0).count();
        qs.query_us_warm = qs.query_us_cold;
        if (op == "branch") branch_entries(qs, topk);
        emit_record(out, pid, pat, op, qs, a, topk);
    }
    std::cerr << "TOKEN_SPACE_GLOBAL_ORACLE mode=direct_scan alphabet=" << a.name
              << " patterns=" << pats.size() << " op=" << op << "\n";
    return 0;
}

// --------------------------------------------------------------- self-test

static int cmd_self_test() {
    u64 state = 0x9E3779B997E42495ULL;
    auto lcg = [&]() { state = state * 6364136223846793005ULL + 1442695040888963407ULL; return static_cast<u32>(state >> 33); };
    for (int trial = 0; trial < 40; ++trial) {
        size_t n = 2 + (lcg() % 300);
        vector<u32> s(n);
        u32 sigma = (trial % 5 == 0) ? (200000u + (lcg() % 1000)) : (1 + (lcg() % 12));
        for (auto& v : s) v = (lcg() % sigma);
        if (trial % 3 == 0) for (size_t i = 1; i < n; i += 5) s[i] = s[i - 1];
        auto sa = direct_sa_oracle(s);
        vector<u32> naive(n);
        std::iota(naive.begin(), naive.end(), 0);
        std::sort(naive.begin(), naive.end(), [&](u32 a, u32 b) {
            return std::lexicographical_compare(s.begin() + a, s.end(), s.begin() + b, s.end());
        });
        need(sa == naive, "direct_sa_oracle self-test mismatch");
    }
    Alphabet alphs[2] = {
        {"byte", 256, 253, 254, 255, 8, 8},
        {"token", 100280, 100277, 100278, 100279, 17, 17},
    };
    for (const auto& a : alphs) {
        for (int trial = 0; trial < 4; ++trial) {
            size_t n = 40 + (lcg() % 2000);
            vector<u32> bwt(n);
            for (auto& v : bwt) v = lcg() % a.sigma;
            u64 cc = 0, chunks = 0;
            for (u32 k : {0u, 1u, 7u, 64u, 513u}) {
                WaveletGlobal w = WaveletGlobal::build(bwt, a, k, cc, chunks);
                u64 bad = 0, checks = 0;
                need(w.validate_invariants(bad, checks) && bad == 0, "self-test wavelet invariants");
                for (int q = 0; q < 4; ++q) {
                    u64 lo = lcg() % n, hi = lcg() % n;
                    if (lo > hi) std::swap(lo, hi);
                    auto h = w.histogram(lo, hi, nullptr);
                    std::map<u32, u64> want;
                    for (u64 i = lo; i < hi; ++i) want[bwt[i]]++;
                    need(h == want, "self-test wavelet histogram mismatch");
                }
                for (u64 i = 0; i < n; i += std::max<u64>(1, n / 11)) {
                    need(w.access(i, nullptr) == bwt[i], "self-test wavelet access mismatch");
                    for (u32 sym : {bwt[i], 0u, 1u, a.sep, a.term, a.sigma - 1}) {
                        u64 got = w.rank_symbol(sym, i, nullptr);
                        u64 want = 0;
                        for (u64 j = 0; j < i; ++j) if (bwt[j] == sym) want++;
                        need(got == want, "self-test wavelet rank mismatch");
                    }
                }
            }
        }
    }
    std::cout << "SELF_TEST PASS\n";
    return 0;
}

int main(int argc, char** argv) try {
    need(argc >= 2, "usage: token_space_expand_lab <mode> ...");
    string mode = argv[1];
    vector<string> args;
    for (int i = 2; i < argc; ++i) args.push_back(argv[i]);
    if (mode == "self-test") return cmd_self_test();
    if (mode == "tape-schema") {
        // tape-schema S.u32 ALPHABET_JSON COUNTS|- OUT.json [OUT_DOCS.bin]
        need(args.size() >= 4,
             "usage: tape-schema S.u32 ALPHABET COUNTS|- OUT.json [OUT_DOCS.bin]");
        Alphabet a = load_alphabet(args[1]);
        string counts_path = (args[2] == "-") ? "" : args[2];
        Tape t = load_tape(args[0], counts_path, a);
        if (args.size() >= 5) save_docs(args[4], t);
        std::ofstream o(args[3]);
        need(bool(o), "create " + args[3]);
        o << "{\n \"alphabet_name\": \"" << a.name << "\",\n \"sigma\": " << a.sigma
          << ",\n \"content_min\": 0,\n \"content_max\": " << a.content_max
          << ",\n \"sep_id\": " << a.sep << ",\n \"term_id\": " << a.term
          << ",\n \"word_bits\": " << a.word_bits << ",\n \"wavelet_levels\": " << a.levels
          << ",\n \"N\": " << t.N << ",\n \"docs\": " << t.docs << ",\n \"tokens\": " << t.symbols
          << ",\n \"seps\": " << t.seps << ",\n \"terms\": " << t.terms
          << ",\n \"empty_docs\": " << t.empty_docs
          << ",\n \"terminator_position\": " << (t.N - 1)
          << ",\n \"terminator_count\": " << t.terms
          << ",\n \"sep_after_every_doc_including_empty\": true,\n"
          << " \"per_shard_terminators\": 0,\n \"semantic_shards\": 0\n}\n";
        std::cout << "TAPE_SCHEMA alphabet=" << a.name << " N=" << t.N << " docs=" << t.docs
                  << " symbols=" << t.symbols << " seps=" << t.seps << " terms=" << t.terms
                  << " empty_docs=" << t.empty_docs << "\n";
        return 0;
    }
    if (mode == "direct-sa") {
        need(args.size() >= 2, "usage: direct-sa TAPE.u32 OUT.sa.u32 [OUT.inv]");
        vector<u32> S = read_u32(args[0]);
        auto sa = direct_sa_oracle(S);
        write_u32(args[1], sa);
        if (args.size() >= 3) save_inv(args[2], inverse_ranks(sa));
        std::cout << "DIRECT_SA N=" << S.size() << "\n";
        return 0;
    }
    if (mode == "expand-order") return cmd_expand_order(args);
    if (mode == "build-index") return cmd_build_index(args);
    if (mode == "query-index") return cmd_query_index(args);
    if (mode == "query-oracle") return cmd_query_oracle(args);
    throw std::runtime_error("unknown mode " + mode);
} catch (const std::exception& e) {
    std::cerr << "token_space_expand_lab error: " << e.what() << "\n";
    return 1;
}
