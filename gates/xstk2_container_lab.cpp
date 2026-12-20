// W103 lab-only XSTK2 v2 global token-space index container reader/writer/query.
//
// Deliberately standalone from xsa/src: this is a bounded lab/prototype around
// the W100/W101 global model, not a product format/stage and not called by any
// build or product gate. It implements:
//   * XSTK2 v2 container: 560 B header, 72 B member directory entries, 72 B
//     footer, SHA-256 member/identity hashes, 8-byte aligned members;
//   * global SymbolTape model: one global sequence tokens + SEP per document
//     including empty documents + ONE global TERM at complete-corpus end,
//     separator_count == doc_count, global_terminator_count == 1,
//     N == token_count + doc_count + 1;
//   * global members: manifest (canonical JSON), docs, token_starts, one global
//     C table, one global wavelet, one global SA sample array; optional
//     exec_range_dir carrying only global row/base/run/carry metadata (excluded
//     from logical_index_sha256 and never consulted by query); optional
//     direct-tokenizer span_binding;
//   * fail-closed refusal of sharded XSTK1 by name, SXI2 mutual refusal,
//     version/header/corruption/hash/identity/tiling/policy refusals;
//   * global-only query (next-token/count/branch/query) in the frozen
//     sxgc-arch-b-token-view-next-token-schema-v1 JSONL field set/order with
//     full ascending histogram/status/support/SEP/no-TERM accounting,
//     deterministic lines/jsonl batch, sidecar-free direct tokenizer span
//     mapping default and optional read-only Tier-1 stand-in verification;
//   * independent direct-scan query oracle and lab invalid-container fixtures.
//
// No semantic sharding, no 2^30 index boundary, no per-shard TERM, no per-shard
// independent index, and no query aggregation exist in this prototype.
// Execution range size is an explicitly declared execution-only credit and is
// output-invariant (see canonical logical_index_sha256).

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <numeric>
#include <optional>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include <openssl/evp.h>

using std::array;
using std::string;
using std::vector;
using u8 = uint8_t;
using u32 = uint32_t;
using u64 = uint64_t;

static constexpr u32 W = 8;
static constexpr u32 CONTENT_MIN = 0;
static constexpr u32 CONTENT_MAX = 100277;
static constexpr u32 SEP = 100278;
static constexpr u32 TERM = 100279;
static constexpr u32 ALPHABET = 100280;
static constexpr u32 VOCAB_SIZE = 100278;
static constexpr u32 LEVELS = 17;
static constexpr u32 RANK_BLOCK = 512;
static constexpr u32 SA_STRIDE = 64;
static constexpr u32 HEADER_BYTES = 560;
static constexpr u32 MEMBER_ENTRY_BYTES = 72;
static constexpr u32 FOOTER_BYTES = 72;
static constexpr u32 SPAN_BINDING_BYTES = 248; // field list of W101 3.7 (216 in schema is arithmetic slip)
static constexpr u32 FORMAT_VERSION = 2;
static constexpr u32 GLOBAL_SUFFIX_CODEC_ID = 1;
static constexpr u32 HASH_ID_SHA256 = 1;
static constexpr u32 MEMBER_ID_MANIFEST = 1;
static constexpr u32 MEMBER_ID_DOCS = 2;
static constexpr u32 MEMBER_ID_TOKEN_STARTS = 3;
static constexpr u32 MEMBER_ID_EXEC_RANGE_DIR = 4;
static constexpr u32 MEMBER_ID_SPAN_BINDING = 5;
static constexpr u32 MEMBER_ID_GLOBAL_C_TABLE = 32;
static constexpr u32 MEMBER_ID_GLOBAL_WAVELET = 33;
static constexpr u32 MEMBER_ID_GLOBAL_SA_SAMPLES = 34;
static constexpr u32 CODEC_MANIFEST = 1;
static constexpr u32 CODEC_DOCS = 2;
static constexpr u32 CODEC_TOKEN_STARTS = 3;
static constexpr u32 CODEC_EXEC_RANGE_DIR = 4;
static constexpr u32 CODEC_SPAN_BINDING = 5;
static constexpr u32 CODEC_GLOBAL_C_TABLE = 6;
static constexpr u32 CODEC_GLOBAL_WAVELET = 7;
static constexpr u32 CODEC_GLOBAL_SA_SAMPLES = 8;

static const char MAGIC_XSTK2[8] = {'X', 'S', 'T', 'K', '2', 0, 0, 0};
static const char MAGIC_XSTK1[8] = {'X', 'S', 'T', 'K', '1', 0, 0, 0};
static const char MAGIC_DOCS[8] = {'X', 'S', 'T', 'D', '2', 0, 0, 0};
static const char MAGIC_TOKEN_STARTS[8] = {'X', 'S', 'T', 'T', '2', 0, 0, 0};
static const char MAGIC_EXEC_RANGE_DIR[8] = {'X', 'S', 'R', 'D', '2', 0, 0, 0};
static const char MAGIC_SPAN_BINDING[8] = {'X', 'S', 'P', 'B', '2', 0, 0, 0};
static const char MAGIC_C_TABLE[8] = {'X', 'G', 'T', 'C', '2', 0, 0, 0};
static const char MAGIC_WAVELET[8] = {'X', 'G', 'W', 'V', '2', 0, 0, 0};
static const char MAGIC_SA_SAMPLES[8] = {'X', 'G', 'S', 'A', '2', 0, 0, 0};
static const char MAGIC_SPAN_BINDING_OLD[8] = {'X', 'S', 'P', 'B', '1', 0, 0, 0};

// Refusal codes (W101 named refusals plus existing container corruption names).
static const char* R_SHARDED_XSTK1 = "TOKEN_INDEX_SHARDED_XSTK1_REFUSED";
static const char* R_SHARD_STRUCTURE = "TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN";
static const char* R_VERSION = "TOKEN_INDEX_VERSION_UNSUPPORTED";
static const char* R_UNSUPPORTED_MEMBER = "TOKEN_INDEX_UNSUPPORTED_MEMBER";
static const char* R_TERM_POLICY = "TOKEN_INDEX_TERM_POLICY_INVALID";
static const char* R_SEP_POLICY = "TOKEN_INDEX_SEP_POLICY_INVALID";
static const char* R_GLOBAL_TABLE = "TOKEN_INDEX_GLOBAL_TABLE_INVALID";
static const char* R_RANGE_DIR = "TOKEN_INDEX_RANGE_DIR_INVALID";
static const char* R_LOGICAL_DIGEST = "TOKEN_INDEX_LOGICAL_DIGEST_MISMATCH";
static const char* R_QUERY_INCONSISTENT = "TOKEN_INDEX_QUERY_INCONSISTENT";
static const char* R_SPAN_SOURCE_REQUIRED = "TOKEN_INDEX_SPAN_SOURCE_REQUIRED";
static const char* R_INVALID_PATTERN = "INVALID_PATTERN";
static const char* R_EXACT_BUDGET = "EXACT_BUDGET_EXCEEDED";
static const char* R_FORMAT_REFUSED = "TOKEN_INDEX_FORMAT_REFUSED";
static const char* R_MEMBER_SHA = "TOKEN_INDEX_MEMBER_SHA_MISMATCH";
static const char* R_FOOTER = "TOKEN_INDEX_FOOTER_MISMATCH";
static const char* R_HEADER = "TOKEN_INDEX_HEADER_MISMATCH";
static const char* R_TRUNCATED = "TOKEN_INDEX_TRUNCATED";
static const char* R_C_TABLE = "TOKEN_INDEX_C_TABLE_MISMATCH";
static const char* R_WAVELET = "TOKEN_INDEX_WAVELET_INVALID";
static const char* R_SA_SAMPLE = "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE";
static const char* R_MANIFEST = "TOKEN_INDEX_MANIFEST_MISMATCH";
static const char* R_IDENTITY = "TOKEN_INDEX_IDENTITY_MISMATCH";
static const char* R_DIRECT_BINDING = "TOKEN_INDEX_DIRECT_BINDING_MISMATCH";
static const char* R_DIRECT_SPAN = "TOKEN_INDEX_DIRECT_SPAN_MISMATCH";
static const char* R_RAW_REQUIRED = "TOKEN_INDEX_RAW_CORPUS_REQUIRED";

[[noreturn]] static void refuse(const char* code, const string& detail) {
    throw std::runtime_error(string(code) + ": " + detail);
}

static void need(bool ok, const string& why) {
    if (!ok) throw std::runtime_error("xstk2_lab_error: " + why);
}

// ------------------------------------------------------------------ SHA-256

static array<u8, 32> sha256_bytes(const void* data, size_t n) {
    EVP_MD_CTX* ctx = EVP_MD_CTX_new();
    need(ctx != nullptr, "sha256 ctx alloc");
    need(EVP_DigestInit_ex(ctx, EVP_sha256(), nullptr) == 1, "sha256 init");
    if (n) need(EVP_DigestUpdate(ctx, data, n) == 1, "sha256 update");
    array<u8, 32> out{};
    unsigned len = 0;
    need(EVP_DigestFinal_ex(ctx, out.data(), &len) == 1 && len == 32, "sha256 final");
    EVP_MD_CTX_free(ctx);
    return out;
}
static array<u8, 32> sha256_vec(const vector<u8>& v) { return sha256_bytes(v.data(), v.size()); }
static array<u8, 32> sha256_str(const string& s) { return sha256_bytes(s.data(), s.size()); }
static bool zero32(const array<u8, 32>& a) {
    for (u8 b : a) if (b != 0) return false;
    return true;
}
static string hex32(const array<u8, 32>& a) {
    static const char* H = "0123456789abcdef";
    string s(64, '0');
    for (size_t i = 0; i < 32; ++i) {
        s[2 * i] = H[a[i] >> 4];
        s[2 * i + 1] = H[a[i] & 15];
    }
    return s;
}
static array<u8, 32> unhex32(const string& s) {
    need(s.size() == 64, "hash hex length");
    auto val = [&](char c) -> u8 {
        if (c >= '0' && c <= '9') return static_cast<u8>(c - '0');
        if (c >= 'a' && c <= 'f') return static_cast<u8>(c - 'a' + 10);
        if (c >= 'A' && c <= 'F') return static_cast<u8>(c - 'A' + 10);
        refuse(R_MANIFEST, "bad hash hex char");
    };
    array<u8, 32> out{};
    for (size_t i = 0; i < 32; ++i) out[i] = static_cast<u8>((val(s[2 * i]) << 4) | val(s[2 * i + 1]));
    return out;
}

// ------------------------------------------------------------------ byte I/O

static vector<u8> read_bytes(const string& path) {
    std::ifstream f(path, std::ios::binary);
    need(bool(f), "open failed: " + path);
    f.seekg(0, std::ios::end);
    auto n = static_cast<size_t>(f.tellg());
    f.seekg(0, std::ios::beg);
    vector<u8> out(n);
    if (n) f.read(reinterpret_cast<char*>(out.data()), static_cast<std::streamsize>(n));
    need(bool(f) || f.eof(), "read failed: " + path);
    return out;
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
static void write_vec(const string& path, const vector<u8>& v) { write_bytes(path, v.data(), v.size()); }

static void append_bytes(vector<u8>& out, const void* p, size_t n) {
    const auto* b = reinterpret_cast<const u8*>(p);
    out.insert(out.end(), b, b + n);
}
static void append_u32(vector<u8>& out, u32 v) { append_bytes(out, &v, 4); }
static void append_u64(vector<u8>& out, u64 v) { append_bytes(out, &v, 8); }
static u32 get_u32(const vector<u8>& b, size_t off) {
    need(off + 4 <= b.size(), "u32 read out of bounds");
    u32 v = 0;
    std::memcpy(&v, b.data() + off, 4);
    return v;
}
static u64 get_u64(const vector<u8>& b, size_t off) {
    need(off + 8 <= b.size(), "u64 read out of bounds");
    u64 v = 0;
    std::memcpy(&v, b.data() + off, 8);
    return v;
}
static void put_u32(vector<u8>& b, size_t off, u32 v) {
    need(off + 4 <= b.size(), "u32 put out of bounds");
    std::memcpy(b.data() + off, &v, 4);
}
static void put_u64(vector<u8>& b, size_t off, u64 v) {
    need(off + 8 <= b.size(), "u64 put out of bounds");
    std::memcpy(b.data() + off, &v, 8);
}

// ------------------------------------------------------------------ JSON parse/serialize

struct Json {
    enum Kind { NUL, BOOL, NUM, STR, ARR, OBJ } kind = NUL;
    bool b = false;
    string raw_num;
    string str;
    vector<Json> arr;
    std::map<string, Json> obj;

    bool is_obj() const { return kind == OBJ; }
    bool is_arr() const { return kind == ARR; }
    bool is_str() const { return kind == STR; }
    const Json* get(const string& k) const {
        if (kind != OBJ) return nullptr;
        auto it = obj.find(k);
        return it == obj.end() ? nullptr : &it->second;
    }
    Json* get_mut(const string& k) {
        if (kind != OBJ) return nullptr;
        auto it = obj.find(k);
        return it == obj.end() ? nullptr : &it->second;
    }
};

struct JsonParser {
    const string& s;
    size_t i = 0;
    explicit JsonParser(const string& text) : s(text) {}
    void ws() {
        while (i < s.size() && (s[i] == ' ' || s[i] == '\t' || s[i] == '\r' || s[i] == '\n')) ++i;
    }
    [[noreturn]] void bad(const string& why) { refuse(R_MANIFEST, "malformed JSON: " + why); }
    string parse_string() {
        need(i < s.size() && s[i] == '"', "json string open");
        ++i;
        string out;
        while (i < s.size()) {
            char c = s[i++];
            if (c == '"') return out;
            if (static_cast<unsigned char>(c) < 0x20) bad("control char");
            if (c == '\\') {
                need(i < s.size(), "json escape eof");
                char e = s[i++];
                switch (e) {
                    case '"': out.push_back('"'); break;
                    case '\\': out.push_back('\\'); break;
                    case '/': out.push_back('/'); break;
                    case 'b': out.push_back('\b'); break;
                    case 'f': out.push_back('\f'); break;
                    case 'n': out.push_back('\n'); break;
                    case 'r': out.push_back('\r'); break;
                    case 't': out.push_back('\t'); break;
                    case 'u': {
                        need(i + 4 <= s.size(), "json unicode escape eof");
                        unsigned v = 0;
                        for (int k = 0; k < 4; ++k) {
                            char h = s[i++];
                            v <<= 4;
                            if (h >= '0' && h <= '9') v |= static_cast<unsigned>(h - '0');
                            else if (h >= 'a' && h <= 'f') v |= static_cast<unsigned>(h - 'a' + 10);
                            else if (h >= 'A' && h <= 'F') v |= static_cast<unsigned>(h - 'A' + 10);
                            else bad("unicode hex");
                        }
                        if (v < 0x80) out.push_back(static_cast<char>(v));
                        else out.push_back('?');
                        break;
                    }
                    default: bad("escape");
                }
            } else {
                out.push_back(c);
            }
        }
        bad("unterminated string");
    }
    Json parse() {
        ws();
        need(i < s.size(), "json eof");
        Json j;
        char c = s[i];
        if (c == '{') {
            j.kind = Json::OBJ;
            ++i;
            ws();
            if (i < s.size() && s[i] == '}') { ++i; return j; }
            while (true) {
                ws();
                string k = parse_string();
                ws();
                need(i < s.size() && s[i] == ':', "json colon");
                ++i;
                Json v = parse();
                j.obj[k] = std::move(v);
                ws();
                need(i < s.size(), "json obj eof");
                if (s[i] == ',') { ++i; continue; }
                if (s[i] == '}') { ++i; break; }
                bad("obj sep");
            }
        } else if (c == '[') {
            j.kind = Json::ARR;
            ++i;
            ws();
            if (i < s.size() && s[i] == ']') { ++i; return j; }
            while (true) {
                j.arr.push_back(parse());
                ws();
                need(i < s.size(), "json arr eof");
                if (s[i] == ',') { ++i; continue; }
                if (s[i] == ']') { ++i; break; }
                bad("arr sep");
            }
        } else if (c == '"') {
            j.kind = Json::STR;
            j.str = parse_string();
        } else if (c == 't' && s.compare(i, 4, "true") == 0) {
            j.kind = Json::BOOL; j.b = true; i += 4;
        } else if (c == 'f' && s.compare(i, 5, "false") == 0) {
            j.kind = Json::BOOL; j.b = false; i += 5;
        } else if (c == 'n' && s.compare(i, 4, "null") == 0) {
            j.kind = Json::NUL; i += 4;
        } else if (c == '-' || (c >= '0' && c <= '9')) {
            j.kind = Json::NUM;
            size_t st = i;
            if (s[i] == '-') ++i;
            while (i < s.size() && ((s[i] >= '0' && s[i] <= '9') || s[i] == '.' || s[i] == 'e' || s[i] == 'E' || s[i] == '+' || s[i] == '-')) ++i;
            j.raw_num = s.substr(st, i - st);
        } else {
            bad("token");
        }
        return j;
    }
};

static string json_escape(const string& s) {
    string o = "\"";
    for (char c : s) {
        switch (c) {
            case '"': o += "\\\""; break;
            case '\\': o += "\\\\"; break;
            case '\n': o += "\\n"; break;
            case '\r': o += "\\r"; break;
            case '\t': o += "\\t"; break;
            default:
                if (static_cast<unsigned char>(c) < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", static_cast<unsigned char>(c));
                    o += buf;
                } else o.push_back(c);
        }
    }
    o += "\"";
    return o;
}
static string json_canon(const Json& j) {
    switch (j.kind) {
        case Json::NUL: return "null";
        case Json::BOOL: return j.b ? "true" : "false";
        case Json::NUM: return j.raw_num;
        case Json::STR: return json_escape(j.str);
        case Json::ARR: {
            string o = "[";
            for (size_t k = 0; k < j.arr.size(); ++k) {
                if (k) o += ",";
                o += json_canon(j.arr[k]);
            }
            return o + "]";
        }
        case Json::OBJ: {
            string o = "{";
            bool first = true;
            for (const auto& [k, v] : j.obj) { // std::map = lexicographic key order
                if (!first) o += ",";
                first = false;
                o += json_escape(k) + ":" + json_canon(v);
            }
            return o + "}";
        }
    }
    return "null";
}
static Json json_str(const string& v) { Json j; j.kind = Json::STR; j.str = v; return j; }
static Json json_num(u64 v) { Json j; j.kind = Json::NUM; j.raw_num = std::to_string(v); return j; }
static Json json_bool(bool v) { Json j; j.kind = Json::BOOL; j.b = v; return j; }
static Json json_obj(std::initializer_list<std::pair<string, Json>> kv) {
    Json j; j.kind = Json::OBJ;
    for (auto& [k, v] : kv) j.obj[k] = v;
    return j;
}

// ------------------------------------------------------------------ SymbolTape

struct DocRow {
    u64 content_start = 0; // virtual global position in S
    u64 content_end = 0;
    u64 sep_pos = 0;
    u64 token_first = 0;
    u64 token_count = 0;
    u64 empty = 0;
};

struct Tape {
    u64 N = 0, tokens = 0, docs = 0, seps = 0, terms = 0, empty_docs = 0;
    vector<u32> S;
    vector<DocRow> rows;
    vector<u32> counts;
};

static Tape load_tape(const string& path, const string& counts_path) {
    Tape t;
    t.S = read_u32(path);
    t.N = t.S.size();
    need(t.N > 1, "tape too short");
    need(t.S.back() == TERM, "tape must end with one global TERM");
    u64 ds = 0, token_first = 0;
    for (u64 p = 0; p < t.N; ++p) {
        u32 v = t.S[p];
        if (v == SEP) {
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
            t.counts.push_back(static_cast<u32>(r.token_count));
            ds = p + 1;
        } else if (v == TERM) {
            need(p + 1 == t.N, "TERM must be the single final symbol");
            need(p > 0 && t.S[p - 1] == SEP, "TERM must follow the final document SEP");
            need(ds == p, "dangling tokens after final SEP before TERM");
            t.terms++;
        } else {
            need(v <= CONTENT_MAX, "invalid token id at " + std::to_string(p));
        }
    }
    need(t.terms == 1, "expected exactly one global TERM");
    t.docs = t.rows.size();
    t.seps = t.docs;
    t.tokens = token_first;
    need(t.N == t.tokens + t.docs + 1, "tape length accounting mismatch");
    if (!counts_path.empty()) {
        auto counts = read_u32(counts_path);
        need(counts.size() == t.docs, "document counts length mismatch");
        for (size_t i = 0; i < counts.size(); ++i)
            need(counts[i] == t.rows[i].token_count, "document count mismatch at " + std::to_string(i));
    }
    return t;
}

static vector<u32> derive_q(const vector<u32>& S) {
    // Q = rotate_left(reverse(S), 1); unique global TERM at Q[N-1].
    vector<u32> Q;
    Q.reserve(S.size());
    for (size_t i = S.size() - 1; i-- > 0;) Q.push_back(S[i]);
    Q.push_back(TERM);
    return Q;
}

// ------------------------------------------------------------------ Wavelet

struct WaveletGlobal {
    u64 n = 0;
    u32 sigma = ALPHABET, levels = LEVELS;
    array<u64, LEVELS> zeros{};
    vector<vector<u8>> packed;
    vector<vector<u64>> rb;
    u64 nbytes = 0, nblocks = 0;

    inline u8 bit_at_level(u32 lv, u64 idx) const {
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
        const u8* p = packed[lv].data();
        u64 w0 = start >> 6;
        u64 w1 = pos >> 6;
        u64 ones = 0;
        for (u64 w = w0; w < w1; ++w) {
            u64 v = 0;
            std::memcpy(&v, p + w * 8, 8);
            ones += static_cast<u64>(__builtin_popcountll(v));
        }
        u32 rem_bits = pos & 63;
        if (rem_bits != 0) {
            u64 v = 0;
            std::memcpy(&v, p + w1 * 8, 8);
            ones += static_cast<u64>(__builtin_popcountll(v & ((1ULL << rem_bits) - 1ULL)));
        }
        return base + ones;
    }

    u64 rank_symbol(u32 sym, u64 pos, u64* steps = nullptr) const {
        if (pos == 0 || sym >= sigma) return 0;
        if (pos > n) pos = n;
        u64 l = 0, r = pos;
        for (u32 lv = 0; lv < LEVELS; ++lv) {
            u32 bit = (sym >> (LEVELS - 1 - lv)) & 1u;
            u64 ol = rank1(lv, l, steps);
            u64 orr = rank1(lv, r, steps);
            if (bit) { l = zeros[lv] + ol; r = zeros[lv] + orr; }
            else { l -= ol; r -= orr; }
        }
        return r - l;
    }

    u32 access(u64 idx, u64* steps = nullptr) const {
        u64 pos = idx;
        u32 val = 0;
        for (u32 lv = 0; lv < LEVELS; ++lv) {
            u32 bit = bit_at_level(lv, pos);
            val |= bit << (LEVELS - 1 - lv);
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
            if (lv == LEVELS) { out[val] += r - l; continue; }
            u64 ol = rank1(lv, l, steps);
            u64 orr = rank1(lv, r, steps);
            u64 zl = l - ol, zr = r - orr;
            u32 bitpos = LEVELS - 1 - lv;
            if (zr > zl) stack.emplace_back(lv + 1, zl, zr, val);
            if (orr > ol) stack.emplace_back(lv + 1, zeros[lv] + ol, zeros[lv] + orr, val | (1u << bitpos));
        }
        return out;
    }

    bool validate_invariants(u64& bad, u64& checks) const {
        bad = 0;
        checks = 0;
        for (u32 lv = 0; lv < LEVELS; ++lv) {
            if (zeros[lv] > n) { bad++; continue; }
            if (packed[lv].size() < ((nbytes + 7) / 8) * 8) { bad++; continue; }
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
                u8 mask = static_cast<u8>(~((1u << (n % 8)) - 1u));
                if (packed[lv][nbytes - 1] & mask) bad++;
            }
        }
        return bad == 0;
    }

    static WaveletGlobal build(const vector<u32>& bwt, const vector<std::pair<u64, u64>>& ranges,
                               vector<array<u8, 32>>& carry_digests, u64& chunks_total) {
        const u64 n = bwt.size();
        WaveletGlobal w;
        w.n = n;
        w.nbytes = (n + 7) / 8;
        w.nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
        w.packed.resize(LEVELS);
        w.rb.resize(LEVELS);
        const u64 nbytes = w.nbytes, nblocks = w.nblocks;
        vector<u32> cur = bwt, next(n);
        vector<vector<u64>> all_zbase(LEVELS), all_obase(LEVELS), all_lz(LEVELS), all_lo(LEVELS);
        chunks_total = 0;
        for (u32 lv = 0; lv < LEVELS; ++lv) {
            const u32 bitpos = LEVELS - 1 - lv;
            chunks_total += ranges.size();
            vector<u64> local_zeros(ranges.size(), 0);
            u64 total_zeros = 0;
            for (size_t c = 0; c < ranges.size(); ++c) {
                auto [lo, hi] = ranges[c];
                u64 z = 0;
                for (u64 p = lo; p < hi; ++p) if (((cur[p] >> bitpos) & 1u) == 0) ++z;
                local_zeros[c] = z;
                total_zeros += z;
            }
            vector<u64> zbase(ranges.size()), obase(ranges.size());
            vector<u64> lz(ranges.size()), lo_v(ranges.size());
            u64 cz = 0, co = 0;
            for (size_t c = 0; c < ranges.size(); ++c) {
                zbase[c] = cz;
                obase[c] = total_zeros + co;
                u64 rows = ranges[c].second - ranges[c].first;
                u64 z = local_zeros[c];
                lz[c] = z;
                lo_v[c] = rows - z;
                cz += z;
                co += rows - z;
            }
            need(cz == total_zeros && co == n - total_zeros, "range carry accounting mismatch");
            w.zeros[lv] = total_zeros;
            all_zbase[lv] = zbase;
            all_obase[lv] = obase;
            all_lz[lv] = lz;
            all_lo[lv] = lo_v;
            vector<u8> packed(((nbytes + 7) / 8) * 8, 0);
            vector<u64> rb(nblocks, 0);
            u64 running_ones = 0;
            for (size_t c = 0; c < ranges.size(); ++c) {
                auto [lo, hi] = ranges[c];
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
                        packed[p >> 3] |= static_cast<u8>(1u << (p & 7));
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
        carry_digests.clear();
        carry_digests.resize(ranges.size(), array<u8, 32>{});
        for (size_t c = 0; c < ranges.size(); ++c) {
            vector<u8> buf;
            append_bytes(buf, "XSTK2-RANGE-CARRY-V2", 20);
            for (u32 lv = 0; lv < LEVELS; ++lv) {
                append_u64(buf, all_zbase[lv][c]);
                append_u64(buf, all_obase[lv][c]);
                append_u64(buf, all_lz[lv][c]);
                append_u64(buf, all_lo[lv][c]);
            }
            carry_digests[c] = sha256_vec(buf);
        }
        return w;
    }

    vector<u8> to_member() const {
        vector<u8> out;
        out.reserve(168 + LEVELS * (nbytes + nblocks * 8));
        append_bytes(out, MAGIC_WAVELET, 8);
        append_u32(out, FORMAT_VERSION);
        append_u32(out, levels);
        append_u32(out, sigma);
        append_u32(out, RANK_BLOCK);
        append_u64(out, n);
        for (u32 lv = 0; lv < LEVELS; ++lv) append_u64(out, zeros[lv]);
        for (u32 lv = 0; lv < LEVELS; ++lv) {
            append_bytes(out, packed[lv].data(), nbytes);
            append_bytes(out, rb[lv].data(), nblocks * 8);
        }
        return out;
    }

    static WaveletGlobal from_member(const vector<u8>& b) {
        if (b.size() >= 8 && std::memcmp(b.data(), MAGIC_SPAN_BINDING_OLD, 8) == 0)
            refuse(R_SHARD_STRUCTURE, "legacy wavelet member magic");
        need(b.size() >= 168, "wavelet member too short");
        if (std::memcmp(b.data(), MAGIC_WAVELET, 8) != 0) refuse(R_MANIFEST, "bad wavelet magic");
        u32 ver = get_u32(b, 8), lv = get_u32(b, 12), sig = get_u32(b, 16), rbb = get_u32(b, 20);
        if (ver != FORMAT_VERSION) refuse(R_VERSION, "wavelet member version");
        if (lv != LEVELS || sig != ALPHABET || rbb != RANK_BLOCK) refuse(R_WAVELET, "wavelet schema parameters");
        WaveletGlobal w;
        w.n = get_u64(b, 24);
        w.sigma = sig;
        w.levels = lv;
        for (u32 i = 0; i < LEVELS; ++i) w.zeros[i] = get_u64(b, 32 + 8 * i);
        w.nbytes = (w.n + 7) / 8;
        w.nblocks = (w.n + RANK_BLOCK - 1) / RANK_BLOCK;
        u64 expected = 168 + static_cast<u64>(LEVELS) * (w.nbytes + w.nblocks * 8);
        if (b.size() != expected) refuse(R_WAVELET, "wavelet member extent");
        size_t off = 168;
        w.packed.resize(LEVELS);
        w.rb.resize(LEVELS);
        for (u32 i = 0; i < LEVELS; ++i) {
            w.packed[i].assign(b.begin() + off, b.begin() + off + w.nbytes);
            u64 padded = ((w.nbytes + 7) / 8) * 8;
            w.packed[i].resize(padded, 0);
            off += w.nbytes;
            w.rb[i].resize(w.nblocks);
            if (w.nblocks) std::memcpy(w.rb[i].data(), b.data() + off, w.nblocks * 8);
            off += w.nblocks * 8;
        }
        u64 bad = 0, checks = 0;
        if (!w.validate_invariants(bad, checks) || bad != 0) refuse(R_WAVELET, "wavelet invariants");
        return w;
    }
};

// ------------------------------------------------------------------ container structs

struct Header {
    u32 format_version = FORMAT_VERSION;
    u32 flags = 0;
    u32 header_bytes = HEADER_BYTES;
    u32 member_entry_bytes = MEMBER_ENTRY_BYTES;
    u64 file_bytes = 0;
    u64 member_directory_offset = 0;
    u32 member_count = 0;
    u32 reserved0 = 0;
    u32 vocab_size = VOCAB_SIZE;
    u32 content_min = CONTENT_MIN;
    u32 content_max = CONTENT_MAX;
    u32 sep_id = SEP;
    u32 term_id = TERM;
    u32 alphabet = ALPHABET;
    u32 wavelet_levels = LEVELS;
    u32 rank_block_bits = RANK_BLOCK;
    u32 sa_stride = SA_STRIDE;
    u32 policy_id = 1;
    u32 orientation_id = 1;
    u32 hash_id = HASH_ID_SHA256;
    u32 input_mode_id = 2;
    u64 doc_count = 0;
    u64 token_count = 0;
    u64 symbol_count = 0;
    u64 separator_count = 0;
    u64 global_terminator_count = 1;
    u64 execution_range_count = 0;
    array<array<u8, 32>, 11> id{};
    u64 manifest_member_offset = 0;
    u64 manifest_member_bytes = 0;
    array<u8, 32> manifest_member_sha{};
    u32 reserved2 = 0;
    u32 global_suffix_codec_id = GLOBAL_SUFFIX_CODEC_ID;
    u32 reserved3 = 0;
};

enum IdIndex {
    ID_TIER1_MANIFEST = 0,
    ID_TOKENIZER = 1,
    ID_CONTAINER = 2,
    ID_RAW = 3,
    ID_M15 = 4,
    ID_SEPS = 5,
    ID_META = 6,
    ID_TOKEN_ID_STREAM = 7,
    ID_DOCS = 8,
    ID_TOKEN_COUNTS = 9,
    ID_LOGICAL_INDEX = 10,
};

struct DirEntry {
    u32 member_id = 0, codec = 0, flags = 0, reserved = 0;
    u64 offset = 0, bytes = 0, count = 0;
    array<u8, 32> sha{};
};

struct Member {
    u32 id = 0, codec = 0, flags = 0, reserved = 0;
    u64 count = 0;
    vector<u8> bytes;
};

static void put_header(vector<u8>& out, const Header& h) {
    out.assign(HEADER_BYTES, 0);
    std::memcpy(out.data() + 0, MAGIC_XSTK2, 8);
    put_u32(out, 8, h.format_version);
    put_u32(out, 12, h.flags);
    put_u32(out, 16, h.header_bytes);
    put_u32(out, 20, h.member_entry_bytes);
    put_u64(out, 24, h.file_bytes);
    put_u64(out, 32, h.member_directory_offset);
    put_u32(out, 40, h.member_count);
    put_u32(out, 44, h.reserved0);
    put_u32(out, 48, h.vocab_size);
    put_u32(out, 52, h.content_min);
    put_u32(out, 56, h.content_max);
    put_u32(out, 60, h.sep_id);
    put_u32(out, 64, h.term_id);
    put_u32(out, 68, h.alphabet);
    put_u32(out, 72, h.wavelet_levels);
    put_u32(out, 76, h.rank_block_bits);
    put_u32(out, 80, h.sa_stride);
    put_u32(out, 84, h.policy_id);
    put_u32(out, 88, h.orientation_id);
    put_u32(out, 92, h.hash_id);
    put_u32(out, 96, h.input_mode_id);
    put_u64(out, 100, h.doc_count);
    put_u64(out, 108, h.token_count);
    put_u64(out, 116, h.symbol_count);
    put_u64(out, 124, h.separator_count);
    put_u64(out, 132, h.global_terminator_count);
    put_u64(out, 140, h.execution_range_count);
    for (int i = 0; i < 11; ++i) std::memcpy(out.data() + 148 + 32 * i, h.id[i].data(), 32);
    put_u64(out, 500, h.manifest_member_offset);
    put_u64(out, 508, h.manifest_member_bytes);
    std::memcpy(out.data() + 516, h.manifest_member_sha.data(), 32);
    put_u32(out, 548, h.reserved2);
    put_u32(out, 552, h.global_suffix_codec_id);
    put_u32(out, 556, h.reserved3);
}

static void put_dir_entry(vector<u8>& out, const DirEntry& e) {
    append_u32(out, e.member_id);
    append_u32(out, e.codec);
    append_u32(out, e.flags);
    append_u32(out, e.reserved);
    append_u64(out, e.offset);
    append_u64(out, e.bytes);
    append_u64(out, e.count);
    append_bytes(out, e.sha.data(), 32);
}

static void repack_container(Header h, vector<Member> members, vector<u8>& out) {
    std::sort(members.begin(), members.end(), [](const Member& a, const Member& b) { return a.id < b.id; });
    u64 off = HEADER_BYTES;
    vector<DirEntry> dir;
    dir.reserve(members.size());
    for (const auto& m : members) {
        DirEntry e;
        e.member_id = m.id;
        e.codec = m.codec;
        e.flags = m.flags;
        e.reserved = m.reserved;
        e.offset = off;
        e.bytes = m.bytes.size();
        e.count = m.count;
        e.sha = sha256_vec(m.bytes);
        dir.push_back(e);
        off += e.bytes;
        u64 pad = (8 - (off % 8)) % 8;
        off += pad;
    }
    h.member_count = static_cast<u32>(dir.size());
    h.member_directory_offset = off;
    u64 dir_bytes = static_cast<u64>(dir.size()) * MEMBER_ENTRY_BYTES;
    h.file_bytes = off + dir_bytes + FOOTER_BYTES;
    // member 1 (manifest) header receipt
    bool have_manifest = false;
    for (size_t i = 0; i < dir.size(); ++i) {
        if (dir[i].member_id == MEMBER_ID_MANIFEST) {
            h.manifest_member_offset = dir[i].offset;
            h.manifest_member_bytes = dir[i].bytes;
            h.manifest_member_sha = dir[i].sha;
            have_manifest = true;
        }
    }
    need(have_manifest, "manifest member missing in repack");
    vector<u8> header;
    put_header(header, h);
    vector<u8> dir_raw;
    dir_raw.reserve(dir.size() * MEMBER_ENTRY_BYTES);
    for (const auto& e : dir) put_dir_entry(dir_raw, e);
    auto payload_checksum = sha256_vec(dir_raw);
    out.clear();
    out.reserve(h.file_bytes);
    append_bytes(out, header.data(), header.size());
    for (size_t i = 0; i < members.size(); ++i) {
        need(out.size() == dir[i].offset, "repack offset mismatch");
        append_bytes(out, members[i].bytes.data(), members[i].bytes.size());
        while (out.size() % 8 != 0) out.push_back(0);
    }
    need(out.size() == h.member_directory_offset, "repack directory offset mismatch");
    append_bytes(out, dir_raw.data(), dir_raw.size());
    append_bytes(out, MAGIC_XSTK2, 8);
    append_u64(out, h.member_directory_offset);
    append_u64(out, dir_bytes);
    append_u32(out, h.member_count);
    append_u32(out, 0);
    append_bytes(out, payload_checksum.data(), 32);
    append_u64(out, h.file_bytes);
    need(out.size() == h.file_bytes, "repack file_bytes mismatch");
}

static Header parse_header(const vector<u8>& b) {
    Header h;
    h.format_version = get_u32(b, 8);
    h.flags = get_u32(b, 12);
    h.header_bytes = get_u32(b, 16);
    h.member_entry_bytes = get_u32(b, 20);
    h.file_bytes = get_u64(b, 24);
    h.member_directory_offset = get_u64(b, 32);
    h.member_count = get_u32(b, 40);
    h.reserved0 = get_u32(b, 44);
    h.vocab_size = get_u32(b, 48);
    h.content_min = get_u32(b, 52);
    h.content_max = get_u32(b, 56);
    h.sep_id = get_u32(b, 60);
    h.term_id = get_u32(b, 64);
    h.alphabet = get_u32(b, 68);
    h.wavelet_levels = get_u32(b, 72);
    h.rank_block_bits = get_u32(b, 76);
    h.sa_stride = get_u32(b, 80);
    h.policy_id = get_u32(b, 84);
    h.orientation_id = get_u32(b, 88);
    h.hash_id = get_u32(b, 92);
    h.input_mode_id = get_u32(b, 96);
    h.doc_count = get_u64(b, 100);
    h.token_count = get_u64(b, 108);
    h.symbol_count = get_u64(b, 116);
    h.separator_count = get_u64(b, 124);
    h.global_terminator_count = get_u64(b, 132);
    h.execution_range_count = get_u64(b, 140);
    for (int i = 0; i < 11; ++i) std::memcpy(h.id[i].data(), b.data() + 148 + 32 * i, 32);
    h.manifest_member_offset = get_u64(b, 500);
    h.manifest_member_bytes = get_u64(b, 508);
    std::memcpy(h.manifest_member_sha.data(), b.data() + 516, 32);
    h.reserved2 = get_u32(b, 548);
    h.global_suffix_codec_id = get_u32(b, 552);
    h.reserved3 = get_u32(b, 556);
    return h;
}

// ------------------------------------------------------------------ built member helpers

struct DocEntryX {
    u64 token_first = 0;
    u32 token_count = 0;
    u32 flags = 0;
};
struct TokenStartRow {
    u64 token_first = 0;
    u64 virtual_start = 0;
};
struct RangeRow {
    u64 range_index = 0;
    u64 global_row_start = 0;
    u64 global_row_end = 0;
    u64 global_base = 0;
    u64 global_run_base = 0;
    u64 reserved0 = 0;
    array<u8, 32> carry_sha{};
    u32 flags = 0;
    u32 reserved1 = 0;
};

static vector<u8> make_docs_member(const Tape& t) {
    vector<u8> out;
    append_bytes(out, MAGIC_DOCS, 8);
    append_u32(out, FORMAT_VERSION);
    append_u32(out, 16);
    append_u64(out, t.docs);
    append_u64(out, t.tokens);
    for (const auto& r : t.rows) {
        append_u64(out, r.token_first);
        append_u32(out, static_cast<u32>(r.token_count));
        append_u32(out, r.empty ? 1u : 0u);
    }
    return out;
}
static vector<u8> make_token_starts_member(const Tape& t) {
    vector<u8> out;
    append_bytes(out, MAGIC_TOKEN_STARTS, 8);
    append_u32(out, FORMAT_VERSION);
    append_u32(out, 16);
    append_u64(out, t.docs);
    append_u64(out, t.tokens);
    for (u64 d = 0; d < t.docs; ++d) {
        const auto& r = t.rows[d];
        append_u64(out, r.token_first);
        append_u64(out, r.token_first + d);
    }
    return out;
}
static vector<u8> make_c_table_member(const vector<u64>& C, u64 N) {
    vector<u8> out;
    append_bytes(out, MAGIC_C_TABLE, 8);
    append_u32(out, FORMAT_VERSION);
    append_u32(out, ALPHABET);
    append_u64(out, N);
    append_bytes(out, C.data(), (ALPHABET + 1) * 8);
    return out;
}
static vector<u8> make_sa_member(const vector<u64>& samples, u64 N) {
    vector<u8> out;
    append_bytes(out, MAGIC_SA_SAMPLES, 8);
    append_u32(out, FORMAT_VERSION);
    append_u32(out, SA_STRIDE);
    append_u64(out, N);
    append_u64(out, samples.size());
    append_bytes(out, samples.data(), samples.size() * 8);
    return out;
}
static vector<u8> make_range_dir_member(const vector<RangeRow>& rows, u64 N) {
    vector<u8> out;
    append_bytes(out, MAGIC_EXEC_RANGE_DIR, 8);
    append_u32(out, FORMAT_VERSION);
    append_u32(out, 88);
    append_u64(out, rows.size());
    append_u64(out, N);
    for (const auto& r : rows) {
        append_u64(out, r.range_index);
        append_u64(out, r.global_row_start);
        append_u64(out, r.global_row_end);
        append_u64(out, r.global_base);
        append_u64(out, r.global_run_base);
        append_u64(out, r.reserved0);
        append_bytes(out, r.carry_sha.data(), 32);
        append_u32(out, r.flags);
        append_u32(out, r.reserved1);
    }
    return out;
}
static vector<u8> make_span_binding_member(u32 span_policy_id, u64 doc_count,
                                           const array<array<u8, 32>, 6>& spans,
                                           const array<u8, 32>& tier1_manifest) {
    vector<u8> out;
    append_bytes(out, MAGIC_SPAN_BINDING, 8);
    append_u32(out, FORMAT_VERSION);
    append_u32(out, span_policy_id);
    append_u64(out, doc_count);
    for (int i = 0; i < 6; ++i) append_bytes(out, spans[i].data(), 32);
    append_bytes(out, tier1_manifest.data(), 32);
    need(out.size() == SPAN_BINDING_BYTES, "span_binding size");
    return out;
}

// ------------------------------------------------------------------ logical digest

static array<u8, 32> compute_logical_digest(const Header& h, const std::map<u32, DirEntry>& dir) {
    vector<u8> buf;
    append_bytes(buf, "XSTK2-LOGICAL-V2", 16);
    append_u32(buf, h.vocab_size);
    append_u32(buf, h.content_min);
    append_u32(buf, h.content_max);
    append_u32(buf, h.sep_id);
    append_u32(buf, h.term_id);
    append_u32(buf, h.alphabet);
    append_u32(buf, h.policy_id);
    append_u32(buf, h.orientation_id);
    append_u32(buf, h.global_suffix_codec_id);
    append_u64(buf, h.doc_count);
    append_u64(buf, h.token_count);
    append_u64(buf, h.symbol_count);
    append_u64(buf, h.separator_count);
    append_u64(buf, h.global_terminator_count);
    for (int idx : {static_cast<int>(ID_TOKENIZER), static_cast<int>(ID_RAW), static_cast<int>(ID_SEPS),
                    static_cast<int>(ID_TOKEN_ID_STREAM), static_cast<int>(ID_DOCS), static_cast<int>(ID_TOKEN_COUNTS)}) {
        append_bytes(buf, h.id[idx].data(), 32);
    }
    for (u32 mid : {MEMBER_ID_DOCS, MEMBER_ID_TOKEN_STARTS, MEMBER_ID_GLOBAL_C_TABLE,
                    MEMBER_ID_GLOBAL_WAVELET, MEMBER_ID_GLOBAL_SA_SAMPLES}) {
        auto it = dir.find(mid);
        need(it != dir.end(), "logical member missing");
        append_u32(buf, mid);
        append_u64(buf, it->second.bytes);
        append_bytes(buf, it->second.sha.data(), 32);
    }
    return sha256_vec(buf);
}

// ------------------------------------------------------------------ manifest builder

static string policy_name(u32 id) {
    if (id == 1) return "xsep_v1_flags1_last_partial_tail";
    if (id == 2) return "xpm1_pile_seps_meta_v1";
    refuse(R_VERSION, "policy_id must be 1 or 2");
}
static string input_mode_name(u32 id) {
    if (id == 1) return "tier1_sidecar_local";
    if (id == 2) return "builtin_tokenizer_local_direct_sidecar_free";
    if (id == 3) return "builtin_tokenizer_local_direct_validated_against_tier1";
    refuse(R_VERSION, "input_mode_id must be 1, 2 or 3");
}
static string span_policy_name(u32 id) {
    if (id == 1) return "direct_bound_tokenizer";
    if (id == 2) return "optional_tier1_sidecar";
    if (id == 3 || id == 0) return "none";
    refuse(R_UNSUPPORTED_MEMBER, "span_policy_id must be 1, 2 or 3");
}
static const char* IDENTITY_NAMES[11] = {
    "tier1_manifest_sha256", "tokenizer_sha256", "container_sha256", "raw_sha256",
    "m15_sha256", "seps_sha256", "meta_sha256", "token_id_stream_sha256",
    "docs_sha256", "token_counts_sha256", "logical_index_sha256"};

static vector<u8> make_manifest_member(const Header& h, const vector<Member>& members,
                                       u32 range_ranks, u32 span_policy_id) {
    Json ids; ids.kind = Json::OBJ;
    for (int i = 0; i < 11; ++i) ids.obj[IDENTITY_NAMES[i]] = json_str(hex32(h.id[i]));
    Json receipts; receipts.kind = Json::OBJ;
    for (const auto& m : members) {
        Json r = json_obj({{"bytes", json_num(m.bytes.size())},
                           {"codec", json_num(m.codec)},
                           {"count", json_num(m.count)},
                           {"sha256", json_str(hex32(sha256_vec(m.bytes)))}});
        receipts.obj[std::to_string(m.id)] = r;
    }
    Json root; root.kind = Json::OBJ;
    root.obj["manifest_schema"] = json_str("xsa-token-space-index-manifest-v2");
    root.obj["format_version"] = json_num(FORMAT_VERSION);
    root.obj["build_tool"] = json_str("xstk2-container-lab-w103-v1");
    root.obj["lab_scope"] = json_str("W103 bounded lab/prototype; not a product format");
    root.obj["global_suffix_codec_id"] = json_num(h.global_suffix_codec_id);
    root.obj["global_suffix_codec"] = json_str("global_bwt_wavelet_fm_v1");
    root.obj["policy_id"] = json_num(h.policy_id);
    root.obj["policy"] = json_str(policy_name(h.policy_id));
    root.obj["orientation_id"] = json_num(h.orientation_id);
    root.obj["orientation"] = json_str("global_reversed_complete_corpus_cyclic_bwt");
    root.obj["input_mode_id"] = json_num(h.input_mode_id);
    root.obj["input_mode"] = json_str(input_mode_name(h.input_mode_id));
    root.obj["hash_id"] = json_num(h.hash_id);
    root.obj["vocab_size"] = json_num(h.vocab_size);
    root.obj["content_min"] = json_num(h.content_min);
    root.obj["content_max"] = json_num(h.content_max);
    root.obj["sep_id"] = json_num(h.sep_id);
    root.obj["term_id"] = json_num(h.term_id);
    root.obj["alphabet"] = json_num(h.alphabet);
    root.obj["wavelet_levels"] = json_num(h.wavelet_levels);
    root.obj["rank_block_bits"] = json_num(h.rank_block_bits);
    root.obj["sa_stride"] = json_num(h.sa_stride);
    root.obj["doc_count"] = json_num(h.doc_count);
    root.obj["token_count"] = json_num(h.token_count);
    root.obj["symbol_count"] = json_num(h.symbol_count);
    root.obj["separator_count"] = json_num(h.separator_count);
    root.obj["global_terminator_count"] = json_num(h.global_terminator_count);
    root.obj["execution_range_count"] = json_num(h.execution_range_count);
    root.obj["identity_hashes"] = ids;
    root.obj["logical_index_sha256"] = json_str(hex32(h.id[ID_LOGICAL_INDEX]));
    root.obj["member_receipts"] = receipts;
    root.obj["span_source_policy"] = json_str(span_policy_name(span_policy_id));
    if (h.execution_range_count > 0) {
        root.obj["execution_range_policy"] = json_obj({
            {"execution_only", json_bool(true)},
            {"output_invariant", json_bool(true)},
            {"semantic_shards", json_bool(false)},
            {"per_range_indexes", json_bool(false)},
            {"per_range_terminators", json_num(0)},
            {"kind", json_str("contiguous_global_rank_interval_credit")},
            {"range_ranks", json_num(range_ranks)},
        });
    }
    root.obj["lab_tokenizer"] = json_str("lab_framed_u32_tokenizer_v1");
    string s = json_canon(root);
    return vector<u8>(s.begin(), s.end());
}

// ------------------------------------------------------------------ builder

struct BuildOptions {
    u64 range_ranks = 0;
    u32 policy_id = 1;
    u32 input_mode_id = 2;
    u32 span_policy = 1; // 0=none, 1=direct, 2=optional sidecar
    string tokenizer, config, vocab, raw, tier1_manifest;
};

static vector<u8> build_container_bytes(const string& s_path, const string& sa_q_path,
                                        const string& counts_path, const BuildOptions& opt,
                                        string& summary) {
    Tape t = load_tape(s_path, counts_path);
    vector<u32> saq = read_u32(sa_q_path);
    need(saq.size() == t.N, "SA_Q length mismatch");
    vector<u8> seen_sa(t.N, 0);
    for (u32 p : saq) {
        if (p >= t.N || seen_sa[p]) refuse(R_SA_SAMPLE, "SA_Q is not a permutation");
        seen_sa[p] = 1;
    }
    vector<u32> Q = derive_q(t.S);

    // Global BWT over Q in contiguous global-rank execution ranges.
    vector<u32> bwt(t.N);
    vector<std::pair<u64, u64>> ranges;
    vector<u64> range_sa_base;
    if (opt.range_ranks == 0) {
        ranges.push_back({0, t.N});
        range_sa_base.push_back(0);
    } else {
        for (u64 lo = 0; lo < t.N; lo += opt.range_ranks) {
            u64 hi = std::min<u64>(t.N, lo + opt.range_ranks);
            ranges.push_back({lo, hi});
            range_sa_base.push_back((lo + SA_STRIDE - 1) / SA_STRIDE);
        }
    }
    for (auto [lo, hi] : ranges) {
        for (u64 r = lo; r < hi; ++r) {
            u32 s = saq[r];
            u32 prev = (s == 0) ? static_cast<u32>(t.N - 1) : s - 1;
            bwt[r] = Q[prev];
        }
    }
    vector<u64> counts(ALPHABET, 0);
    for (u64 r = 0; r < t.N; ++r) {
        need(bwt[r] < ALPHABET, "BWT symbol outside alphabet");
        counts[bwt[r]]++;
    }
    if (counts[TERM] != 1) refuse(R_TERM_POLICY, "BWT must carry exactly one global TERM");
    if (counts[SEP] != t.docs) refuse(R_SEP_POLICY, "BWT SEP frequency must equal doc_count");
    vector<u64> C(ALPHABET + 1, 0);
    for (u32 i = 0; i < ALPHABET; ++i) C[i + 1] = C[i] + counts[i];
    need(C[ALPHABET] == t.N, "C table total mismatch");
    need(C[SEP] != C[SEP + 1] && counts[SEP] == t.docs, "SEP policy mismatch");
    // Verify cyclic BWT inversion reproduces S exactly.
    {
        vector<u64> seen_sym(ALPHABET, 0);
        vector<u64> lf(t.N);
        for (u64 r = 0; r < t.N; ++r) {
            u32 sym = bwt[r];
            lf[r] = C[sym] + seen_sym[sym];
            seen_sym[sym]++;
        }
        u64 row = C[TERM];
        vector<u32> R(t.N);
        R[0] = TERM;
        for (u64 i = t.N - 1; i >= 1; --i) {
            R[i] = bwt[row];
            row = lf[row];
        }
        for (u64 i = 0; i < t.N; ++i) need(R[i] == t.S[t.N - 1 - i], "global BWT inversion failed");
    }

    vector<array<u8, 32>> carry_digests;
    u64 chunks_total = 0;
    WaveletGlobal w = WaveletGlobal::build(bwt, ranges, carry_digests, chunks_total);
    u64 bad = 0, checks = 0;
    need(w.validate_invariants(bad, checks) && bad == 0, "wavelet invariants failed");
    vector<u64> samples((t.N + SA_STRIDE - 1) / SA_STRIDE, 0);
    for (u64 r = 0; r < t.N; ++r) {
        if (r % SA_STRIDE == 0) {
            u64 sa_r = (static_cast<u64>(saq[r]) + 1) % t.N;
            need(sa_r < t.N, "SA_R out of range");
            samples[r / SA_STRIDE] = sa_r;
        }
    }

    vector<u8> m_docs = make_docs_member(t);
    vector<u8> m_tstr = make_token_starts_member(t);
    vector<u8> m_c = make_c_table_member(C, t.N);
    vector<u8> m_w = w.to_member();
    vector<u8> m_sa = make_sa_member(samples, t.N);
    vector<Member> members;
    members.push_back({MEMBER_ID_DOCS, CODEC_DOCS, 0, 0, t.docs, m_docs});
    members.push_back({MEMBER_ID_TOKEN_STARTS, CODEC_TOKEN_STARTS, 0, 0, t.docs, m_tstr});
    members.push_back({MEMBER_ID_GLOBAL_C_TABLE, CODEC_GLOBAL_C_TABLE, 0, 0, ALPHABET + 1, m_c});
    members.push_back({MEMBER_ID_GLOBAL_WAVELET, CODEC_GLOBAL_WAVELET, 0, 0, LEVELS, m_w});
    members.push_back({MEMBER_ID_GLOBAL_SA_SAMPLES, CODEC_GLOBAL_SA_SAMPLES, 0, 0, samples.size(), m_sa});

    // Optional execution range directory: global base/run/carry metadata only.
    u64 exec_range_count = 0;
    if (opt.range_ranks > 0) {
        vector<RangeRow> rows;
        for (size_t i = 0; i < ranges.size(); ++i) {
            RangeRow r;
            r.range_index = i;
            r.global_row_start = ranges[i].first;
            r.global_row_end = ranges[i].second;
            r.global_base = ranges[i].first;
            r.global_run_base = range_sa_base[i];
            r.reserved0 = 0;
            r.carry_sha = carry_digests[i];
            r.flags = 0;
            r.reserved1 = 0;
            rows.push_back(r);
        }
        vector<u8> m_rd = make_range_dir_member(rows, t.N);
        members.push_back({MEMBER_ID_EXEC_RANGE_DIR, CODEC_EXEC_RANGE_DIR, 0, 0, rows.size(), m_rd});
        exec_range_count = rows.size();
    }

    Header h;
    h.policy_id = opt.policy_id;
    h.input_mode_id = opt.input_mode_id;
    h.orientation_id = 1;
    h.global_suffix_codec_id = GLOBAL_SUFFIX_CODEC_ID;
    h.doc_count = t.docs;
    h.token_count = t.tokens;
    h.symbol_count = t.N;
    h.separator_count = t.docs;
    h.global_terminator_count = 1;
    h.execution_range_count = exec_range_count;

    // Identity hashes (lab bindings; optional ones zero where absent).
    vector<u8> counts_bytes;
    for (u32 c : t.counts) append_u32(counts_bytes, c);
    vector<u8> content_stream;
    content_stream.reserve(t.tokens * 4);
    for (u32 v : t.S) if (v <= CONTENT_MAX) append_u32(content_stream, v);
    vector<u8> seps_bytes;
    for (const auto& r : t.rows) append_u64(seps_bytes, r.content_end);
    h.id[ID_DOCS] = sha256_vec(m_docs);
    h.id[ID_TOKEN_COUNTS] = sha256_vec(counts_bytes);
    h.id[ID_TOKEN_ID_STREAM] = sha256_vec(content_stream);
    h.id[ID_SEPS] = sha256_vec(seps_bytes);
    h.id[ID_META] = array<u8, 32>{};
    h.id[ID_CONTAINER] = array<u8, 32>{};
    h.id[ID_M15] = array<u8, 32>{};
    if (!opt.tokenizer.empty()) h.id[ID_TOKENIZER] = sha256_vec(read_bytes(opt.tokenizer));
    else h.id[ID_TOKENIZER] = sha256_str("lab_framed_u32_tokenizer_v1");
    if (!opt.raw.empty()) {
        auto rawb = read_bytes(opt.raw);
        need(rawb.size() == content_stream.size() && rawb == content_stream,
             "lab raw corpus must equal framed content token stream");
        h.id[ID_RAW] = sha256_vec(rawb);
    } else {
        h.id[ID_RAW] = h.id[ID_TOKEN_ID_STREAM];
    }
    if (!opt.tier1_manifest.empty()) {
        h.id[ID_TIER1_MANIFEST] = sha256_vec(read_bytes(opt.tier1_manifest));
    } else {
        h.id[ID_TIER1_MANIFEST] = array<u8, 32>{};
    }
    if (opt.input_mode_id == 3 && zero32(h.id[ID_TIER1_MANIFEST]))
        refuse(R_IDENTITY, "input_mode 3 requires a tier1 manifest reference");
    if (opt.input_mode_id == 1 && zero32(h.id[ID_TIER1_MANIFEST]))
        refuse(R_IDENTITY, "input_mode 1 requires a tier1 manifest reference");

    // Optional direct tokenizer span_binding member.
    if (opt.span_policy != 0) {
        need(!opt.tokenizer.empty() && !opt.config.empty() && !opt.vocab.empty() && !opt.raw.empty(),
             "span_policy needs --tokenizer --config --vocab --raw");
        array<array<u8, 32>, 6> sp{};
        sp[0] = h.id[ID_TOKENIZER];
        sp[1] = sha256_vec(read_bytes(opt.config));
        sp[2] = sha256_vec(read_bytes(opt.vocab));
        sp[3] = h.id[ID_RAW];
        sp[4] = h.id[ID_SEPS];
        sp[5] = h.id[ID_META];
        array<u8, 32> t1 = h.id[ID_TIER1_MANIFEST];
        vector<u8> m_sb = make_span_binding_member(opt.span_policy, t.docs, sp, t1);
        members.push_back({MEMBER_ID_SPAN_BINDING, CODEC_SPAN_BINDING, 0, 0, 0, m_sb});
    }

    // Directory receipts map before manifest creation (manifest excluded from its own receipts).
    std::map<u32, DirEntry> dmap;
    for (const auto& m : members) {
        DirEntry e;
        e.member_id = m.id;
        e.codec = m.codec;
        e.flags = m.flags;
        e.reserved = m.reserved;
        e.bytes = m.bytes.size();
        e.count = m.count;
        e.sha = sha256_vec(m.bytes);
        dmap[m.id] = e;
    }
    h.id[ID_LOGICAL_INDEX] = compute_logical_digest(h, dmap);
    vector<u8> m_manifest = make_manifest_member(h, members, static_cast<u32>(opt.range_ranks), opt.span_policy);
    members.push_back({MEMBER_ID_MANIFEST, CODEC_MANIFEST, 0, 0, 0, m_manifest});
    vector<u8> out;
    repack_container(h, members, out);
    std::ostringstream oss;
    oss << "BUILD_XSTK2 N=" << t.N << " docs=" << t.docs << " tokens=" << t.tokens
        << " seps=" << t.seps << " terms=" << t.terms << " range_ranks=" << opt.range_ranks
        << " ranges=" << exec_range_count << " wavelet_chunks=" << chunks_total
        << " file_bytes=" << out.size() << " logical_sha256=" << hex32(h.id[ID_LOGICAL_INDEX]);
    summary = oss.str();
    return out;
}

static int cmd_build(const vector<string>& args) {
    // build-xstk2 S.u32 SA_Q.u32 OUT.xstk2 RANGE_RANKS [COUNTS.u32|-] [options]
    need(args.size() >= 4, "usage: build-xstk2 S.u32 SA_Q.u32 OUT.xstk2 RANGE_RANKS [COUNTS|-] [options]");
    string s_path = args[0], sa_path = args[1], out_path = args[2];
    BuildOptions opt;
    opt.range_ranks = std::stoull(args[3]);
    string counts_path = "-";
    size_t i = 4;
    if (i < args.size() && args[i].rfind("--", 0) != 0) counts_path = args[i++];
    if (counts_path == "-") counts_path.clear();
    while (i < args.size()) {
        string a = args[i++];
        auto next = [&]() -> string {
            need(i < args.size(), "missing value for " + a);
            return args[i++];
        };
        if (a == "--policy-id") opt.policy_id = static_cast<u32>(std::stoul(next()));
        else if (a == "--input-mode") opt.input_mode_id = static_cast<u32>(std::stoul(next()));
        else if (a == "--span-policy") opt.span_policy = static_cast<u32>(std::stoul(next()));
        else if (a == "--tokenizer") opt.tokenizer = next();
        else if (a == "--config") opt.config = next();
        else if (a == "--vocab") opt.vocab = next();
        else if (a == "--raw") opt.raw = next();
        else if (a == "--tier1-manifest") opt.tier1_manifest = next();
        else refuse(R_UNSUPPORTED_MEMBER, "unknown build option " + a);
    }
    string summary;
    auto bytes = build_container_bytes(s_path, sa_path, counts_path, opt, summary);
    write_vec(out_path, bytes);
    std::cout << summary << "\n";
    return 0;
}

// ------------------------------------------------------------------ reader / validator

struct Xstk2Index {
    Header h;
    std::map<u32, DirEntry> dir;
    vector<Member> members;
    vector<DocRow> drows;
    vector<TokenStartRow> tstarts;
    vector<u64> C;
    WaveletGlobal w;
    vector<u64> samples;
    vector<RangeRow> range_rows;
    bool has_span_binding = false;
    u32 span_policy = 3;
    array<array<u8, 32>, 6> span_hashes{};
    array<u8, 32> span_tier1{};
    Json manifest;
    u64 sa_samples_used = 0;
    u64 wavelet_rank_steps = 0;

    const Member& member(u32 id) const {
        for (const auto& m : members) if (m.id == id) return m;
        refuse(R_UNSUPPORTED_MEMBER, "missing member " + std::to_string(id));
    }
    bool has_member(u32 id) const { return dir.count(id) != 0; }

    static void check_legacy_member_magic(const vector<u8>& b) {
        if (b.size() < 8) return;
        static const char* legacy[] = {"XSTW1\0\0", "XSTS1\0\0", "XSTC1\0\0", "XSTD1\0\0", "XSHD1\0\0", "XSTK1\0\0\0"};
        for (const char* m : legacy) {
            if (std::memcmp(b.data(), m, 7) == 0) refuse(R_SHARD_STRUCTURE, "legacy sharded member magic");
        }
    }

    void load(const string& path) {
        vector<u8> raw = read_bytes(path);
        if (raw.size() >= 4 && std::memcmp(raw.data(), "SXI2", 4) == 0)
            refuse(R_FORMAT_REFUSED, "SXI2 is a byte container, not an XSTK2 global token index");
        if (raw.size() >= 8 && std::memcmp(raw.data(), MAGIC_XSTK1, 8) == 0)
            refuse(R_SHARDED_XSTK1, "legacy sharded XSTK1 magic refused; no read/migration/fallback");
        if (raw.size() < HEADER_BYTES) refuse(R_TRUNCATED, "container shorter than 560 B header");
        if (std::memcmp(raw.data(), MAGIC_XSTK2, 8) != 0) refuse(R_VERSION, "bad magic; expected XSTK2");
        u32 ver = get_u32(raw, 8);
        if (ver == 1) refuse(R_SHARDED_XSTK1, "format_version 1 is sharded XSTK1; refused");
        if (ver != FORMAT_VERSION) refuse(R_VERSION, "format_version must be 2");
        if (get_u32(raw, 12) != 0) refuse(R_VERSION, "flags must be 0 in v2");
        if (get_u32(raw, 16) != HEADER_BYTES) refuse(R_VERSION, "header_bytes must be 560");
        if (get_u32(raw, 20) != MEMBER_ENTRY_BYTES) refuse(R_VERSION, "member_entry_bytes must be 72");
        h = parse_header(raw);
        if (h.reserved0 || h.reserved2 || h.reserved3) refuse(R_HEADER, "reserved header field nonzero");
        if (h.vocab_size != VOCAB_SIZE || h.content_min != CONTENT_MIN || h.content_max != CONTENT_MAX ||
            h.sep_id != SEP || h.term_id != TERM || h.alphabet != ALPHABET)
            refuse(R_HEADER, "alphabet/symbol policy fields disagree with XSTK2 v2");
        if (h.wavelet_levels != LEVELS || h.rank_block_bits != RANK_BLOCK || h.sa_stride != SA_STRIDE)
            refuse(R_HEADER, "wavelet/codec schema parameters disagree");
        if (h.policy_id != 1 && h.policy_id != 2) refuse(R_VERSION, "policy_id must be 1 or 2");
        if (h.hash_id != HASH_ID_SHA256) refuse(R_VERSION, "hash_id must be SHA-256 (1)");
        if (h.input_mode_id < 1 || h.input_mode_id > 3) refuse(R_VERSION, "input_mode_id must be 1,2,3");
        if (h.global_suffix_codec_id == 2)
            refuse(R_UNSUPPORTED_MEMBER, "global_suffix_codec_id=2 is a candidate not enabled in W103 lab");
        if (h.global_suffix_codec_id != GLOBAL_SUFFIX_CODEC_ID)
            refuse(R_VERSION, "global_suffix_codec_id must be 1");
        if (h.orientation_id != 1) refuse(R_HEADER, "orientation_id must match codec 1 global reversed cyclic");
        if (h.global_terminator_count != 1)
            refuse(R_TERM_POLICY, "global_terminator_count must be exactly 1");
        if (h.separator_count != h.doc_count)
            refuse(R_SEP_POLICY, "separator_count must equal doc_count");
        if (h.doc_count == 0) refuse(R_GLOBAL_TABLE, "doc_count must be nonzero");
        if (h.symbol_count != h.token_count + h.doc_count + 1)
            refuse(R_GLOBAL_TABLE, "symbol_count != token_count + doc_count + 1");
        if (h.file_bytes != raw.size()) refuse(R_HEADER, "file_bytes disagrees with actual file size");
        u64 dir_off = h.member_directory_offset;
        u64 dir_bytes = static_cast<u64>(h.member_count) * MEMBER_ENTRY_BYTES;
        if (h.member_count == 0 || h.member_count > 64) refuse(R_FOOTER, "member_count out of range");
        if (dir_off < HEADER_BYTES || dir_off + dir_bytes + FOOTER_BYTES != h.file_bytes)
            refuse(R_FOOTER, "directory/footer extent disagrees with header");
        size_t foff = static_cast<size_t>(h.file_bytes - FOOTER_BYTES);
        if (std::memcmp(raw.data() + foff, MAGIC_XSTK2, 8) != 0) refuse(R_FOOTER, "footer magic mismatch");
        if (get_u64(raw, foff + 8) != dir_off) refuse(R_FOOTER, "footer directory_offset mismatch");
        if (get_u64(raw, foff + 16) != dir_bytes) refuse(R_FOOTER, "footer directory_bytes mismatch");
        if (get_u32(raw, foff + 24) != h.member_count) refuse(R_FOOTER, "footer member_count mismatch");
        if (get_u32(raw, foff + 28) != 0) refuse(R_FOOTER, "footer reserved nonzero");
        if (get_u64(raw, foff + 64) != h.file_bytes) refuse(R_FOOTER, "footer file_bytes mismatch");
        vector<u8> dir_raw(raw.begin() + dir_off, raw.begin() + dir_off + dir_bytes);
        auto checksum = sha256_vec(dir_raw);
        if (std::memcmp(checksum.data(), raw.data() + foff + 32, 32) != 0)
            refuse(R_FOOTER, "payload checksum over member receipts mismatch");

        // Parse directory entries.
        u64 prev_end = HEADER_BYTES;
        u32 prev_id = 0;
        bool first = true;
        for (u32 i = 0; i < h.member_count; ++i) {
            size_t o = static_cast<size_t>(dir_off + static_cast<u64>(i) * MEMBER_ENTRY_BYTES);
            DirEntry e;
            e.member_id = get_u32(raw, o);
            e.codec = get_u32(raw, o + 4);
            e.flags = get_u32(raw, o + 8);
            e.reserved = get_u32(raw, o + 12);
            e.offset = get_u64(raw, o + 16);
            e.bytes = get_u64(raw, o + 24);
            e.count = get_u64(raw, o + 32);
            std::memcpy(e.sha.data(), raw.data() + o + 40, 32);
            if (!first && e.member_id <= prev_id) refuse(R_FOOTER, "directory not strictly sorted by member_id");
            first = false;
            prev_id = e.member_id;
            if (e.member_id >= 16 && e.member_id <= 31)
                refuse(R_SHARD_STRUCTURE, "legacy sharded member id range 16..31 refused");
            if (e.reserved != 0 || e.flags != 0) refuse(R_UNSUPPORTED_MEMBER, "member entry flags/reserved nonzero");
            u32 want_codec = 0;
            switch (e.member_id) {
                case MEMBER_ID_MANIFEST: want_codec = CODEC_MANIFEST; break;
                case MEMBER_ID_DOCS: want_codec = CODEC_DOCS; break;
                case MEMBER_ID_TOKEN_STARTS: want_codec = CODEC_TOKEN_STARTS; break;
                case MEMBER_ID_EXEC_RANGE_DIR: want_codec = CODEC_EXEC_RANGE_DIR; break;
                case MEMBER_ID_SPAN_BINDING: want_codec = CODEC_SPAN_BINDING; break;
                case MEMBER_ID_GLOBAL_C_TABLE: want_codec = CODEC_GLOBAL_C_TABLE; break;
                case MEMBER_ID_GLOBAL_WAVELET: want_codec = CODEC_GLOBAL_WAVELET; break;
                case MEMBER_ID_GLOBAL_SA_SAMPLES: want_codec = CODEC_GLOBAL_SA_SAMPLES; break;
                default: refuse(R_UNSUPPORTED_MEMBER, "unknown member id " + std::to_string(e.member_id));
            }
            if (e.codec != want_codec) refuse(R_UNSUPPORTED_MEMBER, "member codec mismatch for id " + std::to_string(e.member_id));
            u64 aligned_prev = (prev_end + 7) / 8 * 8;
            if (e.offset != aligned_prev) refuse(R_FOOTER, "member offset not packed/aligned ascending");
            if (e.offset + e.bytes > dir_off) refuse(R_TRUNCATED, "member extends past payload region");
            for (u64 p = prev_end; p < e.offset; ++p) if (raw[p] != 0) refuse(R_FOOTER, "nonzero member alignment padding");
            prev_end = e.offset + e.bytes;
            dir[e.member_id] = e;
        }
        if ((prev_end + 7) / 8 * 8 != dir_off) refuse(R_FOOTER, "trailing unlisted payload bytes");
        for (u64 p = prev_end; p < dir_off; ++p) if (raw[p] != 0) refuse(R_FOOTER, "nonzero trailing padding");

        // Verify member hashes and collect raw member bytes.
        for (const auto& [id, e] : dir) {
            vector<u8> mb(raw.begin() + e.offset, raw.begin() + e.offset + e.bytes);
            auto sha = sha256_vec(mb);
            if (std::memcmp(sha.data(), e.sha.data(), 32) != 0)
                refuse(R_MEMBER_SHA, "member sha256 mismatch id " + std::to_string(id));
            check_legacy_member_magic(mb);
            Member m;
            m.id = id;
            m.codec = e.codec;
            m.flags = e.flags;
            m.reserved = e.reserved;
            m.count = e.count;
            m.bytes = std::move(mb);
            members.push_back(std::move(m));
        }
        std::sort(members.begin(), members.end(), [](const Member& a, const Member& b) { return a.id < b.id; });

        // Required/optional member set for codec 1.
        auto require_member = [&](u32 id) {
            if (!has_member(id)) refuse(R_UNSUPPORTED_MEMBER, "required member missing id " + std::to_string(id));
        };
        for (u32 id : {MEMBER_ID_MANIFEST, MEMBER_ID_DOCS, MEMBER_ID_TOKEN_STARTS,
                       MEMBER_ID_GLOBAL_C_TABLE, MEMBER_ID_GLOBAL_WAVELET, MEMBER_ID_GLOBAL_SA_SAMPLES})
            require_member(id);
        if (h.execution_range_count > 0) require_member(MEMBER_ID_EXEC_RANGE_DIR);
        else if (has_member(MEMBER_ID_EXEC_RANGE_DIR))
            refuse(R_RANGE_DIR, "exec_range_dir present but execution_range_count == 0");
        if (has_member(MEMBER_ID_EXEC_RANGE_DIR) && !has_member(MEMBER_ID_MANIFEST)) require_member(MEMBER_ID_MANIFEST);
        auto me1 = dir.find(MEMBER_ID_MANIFEST);
        if (me1 == dir.end() || h.manifest_member_offset != me1->second.offset ||
            h.manifest_member_bytes != me1->second.bytes ||
            std::memcmp(h.manifest_member_sha.data(), me1->second.sha.data(), 32) != 0)
            refuse(R_MANIFEST, "header manifest receipt disagrees with directory");
        if (h.id[ID_DOCS] != dir[MEMBER_ID_DOCS].sha)
            refuse(R_IDENTITY, "header docs_sha256 disagrees with docs member sha256");

        // ---- docs member (global token-start table)
        {
            const auto& b = member(MEMBER_ID_DOCS).bytes;
            if (b.size() < 32) refuse(R_GLOBAL_TABLE, "docs member too short");
            if (std::memcmp(b.data(), MAGIC_DOCS, 8) != 0) refuse(R_GLOBAL_TABLE, "bad docs member magic");
            u32 v = get_u32(b, 8), rb = get_u32(b, 12);
            if (v == 1) refuse(R_SHARDED_XSTK1, "docs member version 1 is sharded XSTK1");
            if (v != FORMAT_VERSION) refuse(R_VERSION, "docs member version");
            if (rb != 16) refuse(R_GLOBAL_TABLE, "docs row_bytes must be 16");
            u64 dc = get_u64(b, 16), tc = get_u64(b, 24);
            if (dc != h.doc_count || tc != h.token_count) refuse(R_GLOBAL_TABLE, "docs header counts mismatch");
            if (b.size() != 32 + dc * 16) refuse(R_GLOBAL_TABLE, "docs member extent");
            drows.resize(dc);
            u64 expect_first = 0, sum = 0;
            vector<u8> counts_bytes;
            for (u64 d = 0; d < dc; ++d) {
                size_t o = 32 + d * 16;
                DocRow r;
                r.token_first = get_u64(b, o);
                u32 cnt = get_u32(b, o + 8);
                u32 fl = get_u32(b, o + 12);
                if (r.token_first != expect_first) refuse(R_GLOBAL_TABLE, "docs token_first not tiled");
                if (fl & ~1u) refuse(R_GLOBAL_TABLE, "docs flags other bits nonzero");
                if (((fl & 1u) != 0) != (cnt == 0)) refuse(R_GLOBAL_TABLE, "docs empty flag disagrees with count");
                r.token_count = cnt;
                r.empty = (cnt == 0) ? 1 : 0;
                r.content_start = 0;
                r.content_end = 0;
                r.sep_pos = 0;
                drows[d] = r;
                counts_bytes.resize(counts_bytes.size() + 4);
                put_u32(counts_bytes, counts_bytes.size() - 4, cnt);
                expect_first += cnt;
                sum += cnt;
            }
            if (sum != h.token_count) refuse(R_GLOBAL_TABLE, "docs token sum != token_count");
            if (sha256_vec(counts_bytes) != h.id[ID_TOKEN_COUNTS])
                refuse(R_IDENTITY, "token_counts_sha256 disagrees with docs token counts");
        }

        // ---- token_starts member (global virtual starts)
        {
            const auto& b = member(MEMBER_ID_TOKEN_STARTS).bytes;
            if (b.size() < 32) refuse(R_GLOBAL_TABLE, "token_starts member too short");
            if (std::memcmp(b.data(), MAGIC_EXEC_RANGE_DIR, 8) == 0 || std::memcmp(b.data(), "XSHD1\0\0", 7) == 0)
                refuse(R_SHARD_STRUCTURE, "shard directory magic where token_starts belongs");
            if (std::memcmp(b.data(), MAGIC_TOKEN_STARTS, 8) != 0) refuse(R_GLOBAL_TABLE, "bad token_starts magic");
            u32 v = get_u32(b, 8), rb = get_u32(b, 12);
            if (v == 1) refuse(R_SHARDED_XSTK1, "token_starts version 1");
            if (v != FORMAT_VERSION) refuse(R_VERSION, "token_starts member version");
            if (rb != 16) refuse(R_GLOBAL_TABLE, "token_starts row_bytes must be 16");
            u64 dc = get_u64(b, 16), tc = get_u64(b, 24);
            if (dc != h.doc_count || tc != h.token_count) refuse(R_GLOBAL_TABLE, "token_starts header counts mismatch");
            if (b.size() != 32 + dc * 16) refuse(R_GLOBAL_TABLE, "token_starts member extent");
            tstarts.resize(dc);
            u64 expect_v = 0;
            vector<u8> seps_bytes;
            for (u64 d = 0; d < dc; ++d) {
                size_t o = 32 + d * 16;
                u64 tf = get_u64(b, o), vs = get_u64(b, o + 8);
                if (tf != drows[d].token_first) refuse(R_GLOBAL_TABLE, "token_starts token_first disagrees with docs");
                if (vs != tf + d) refuse(R_GLOBAL_TABLE, "virtual_start_global != token_first_global + doc_id");
                if (vs != expect_v) refuse(R_GLOBAL_TABLE, "token_starts rows do not tile virtual axis");
                u64 cnt = drows[d].token_count;
                if (vs + cnt + 1 > h.symbol_count) refuse(R_GLOBAL_TABLE, "token_starts overruns symbol_count");
                drows[d].content_start = vs;
                drows[d].content_end = vs + cnt;
                drows[d].sep_pos = vs + cnt;
                tstarts[d] = {tf, vs};
                expect_v = vs + cnt + 1;
                append_u64(seps_bytes, vs + cnt);
            }
            // final doc SEP at N-2 and single TERM at N-1; expect_v is N-1.
            if (expect_v != h.symbol_count - 1)
                refuse(R_GLOBAL_TABLE, "token_starts final virtual position != TERM position");
            if (drows.back().content_end != h.symbol_count - 2)
                refuse(R_TERM_POLICY, "final SEP/TERM placement invalid");
            if (sha256_vec(seps_bytes) != h.id[ID_SEPS])
                refuse(R_IDENTITY, "seps_sha256 disagrees with global SEP positions");
        }

        // ---- global C table
        {
            const auto& b = member(MEMBER_ID_GLOBAL_C_TABLE).bytes;
            if (b.size() < 24) refuse(R_C_TABLE, "C table member too short");
            if (std::memcmp(b.data(), MAGIC_C_TABLE, 8) != 0) refuse(R_C_TABLE, "bad C table magic");
            u32 v = get_u32(b, 8), sig = get_u32(b, 12);
            if (v == 1) refuse(R_SHARDED_XSTK1, "C table version 1");
            if (v != FORMAT_VERSION) refuse(R_VERSION, "C table member version");
            if (sig != ALPHABET) refuse(R_C_TABLE, "C table sigma must be 100280");
            if (get_u64(b, 16) != h.symbol_count) refuse(R_C_TABLE, "C table symbol_count mismatch");
            if (b.size() != 24 + (ALPHABET + 1) * 8) refuse(R_C_TABLE, "C table extent");
            C.resize(ALPHABET + 1);
            std::memcpy(C.data(), b.data() + 24, (ALPHABET + 1) * 8);
            if (C[0] != 0 || C[ALPHABET] != h.symbol_count) refuse(R_C_TABLE, "C table bounds");
            for (u32 s = 0; s < ALPHABET; ++s) if (C[s] > C[s + 1]) refuse(R_C_TABLE, "C table not monotone");
            if (C[TERM + 1] - C[TERM] != 1) refuse(R_TERM_POLICY, "C table TERM frequency != 1");
            if (C[SEP + 1] - C[SEP] != h.doc_count) refuse(R_SEP_POLICY, "C table SEP frequency != doc_count");
            u64 content_freq = C[CONTENT_MAX + 1] - C[0];
            if (content_freq != h.token_count) refuse(R_C_TABLE, "C table content frequency != token_count");
        }

        // ---- global wavelet
        w = WaveletGlobal::from_member(member(MEMBER_ID_GLOBAL_WAVELET).bytes);
        if (w.n != h.symbol_count) refuse(R_WAVELET, "wavelet symbol_count mismatch");
        {
            auto hist = w.histogram(0, h.symbol_count, nullptr);
            u64 hist_sum = 0;
            for (const auto& [sym, cnt] : hist) {
                if (sym >= ALPHABET) refuse(R_WAVELET, "wavelet histogram symbol outside alphabet");
                if (C[sym + 1] - C[sym] != cnt)
                    refuse(R_C_TABLE, "C table disagrees with global BWT frequencies");
                hist_sum += cnt;
            }
            if (hist_sum != h.symbol_count)
                refuse(R_C_TABLE, "wavelet histogram total != symbol_count");
        }

        // ---- global SA samples
        {
            const auto& b = member(MEMBER_ID_GLOBAL_SA_SAMPLES).bytes;
            if (b.size() < 32) refuse(R_SA_SAMPLE, "SA samples member too short");
            if (std::memcmp(b.data(), MAGIC_SA_SAMPLES, 8) != 0) refuse(R_SA_SAMPLE, "bad SA samples magic");
            u32 v = get_u32(b, 8), st = get_u32(b, 12);
            if (v == 1) refuse(R_SHARDED_XSTK1, "SA samples version 1");
            if (v != FORMAT_VERSION) refuse(R_VERSION, "SA samples member version");
            if (st != SA_STRIDE) refuse(R_SA_SAMPLE, "SA stride must be 64");
            u64 n = get_u64(b, 16), cnt = get_u64(b, 24);
            u64 want_cnt = (h.symbol_count + SA_STRIDE - 1) / SA_STRIDE;
            if (n != h.symbol_count || cnt != want_cnt) refuse(R_SA_SAMPLE, "SA samples count/symbol mismatch");
            if (b.size() != 32 + cnt * 8) refuse(R_SA_SAMPLE, "SA samples extent");
            samples.resize(cnt);
            std::memcpy(samples.data(), b.data() + 32, cnt * 8);
            for (u64 s : samples) if (s >= h.symbol_count) refuse(R_SA_SAMPLE, "SA sample >= symbol_count");
            // Uniqueness of sampled rows (distinct suffixes => distinct SA_R values).
            u64 nbits = h.symbol_count;
            vector<u8> seen_bits((nbits + 7) / 8, 0);
            for (u64 s : samples) {
                u8& byte = seen_bits[s >> 3];
                u8 mask = static_cast<u8>(1u << (s & 7));
                if (byte & mask) refuse(R_SA_SAMPLE, "duplicate SA sample position");
                byte |= mask;
            }
        }

        // ---- optional exec_range_dir (global base/carry only; never used for query)
        if (has_member(MEMBER_ID_EXEC_RANGE_DIR)) {
            const auto& b = member(MEMBER_ID_EXEC_RANGE_DIR).bytes;
            if (b.size() < 32) refuse(R_RANGE_DIR, "exec_range_dir too short");
            if (std::memcmp(b.data(), MAGIC_EXEC_RANGE_DIR, 8) != 0) refuse(R_RANGE_DIR, "bad exec_range_dir magic");
            u32 v = get_u32(b, 8), rb = get_u32(b, 12);
            if (v == 1) refuse(R_SHARDED_XSTK1, "exec_range_dir version 1");
            if (v != FORMAT_VERSION) refuse(R_VERSION, "exec_range_dir version");
            if (rb != 88) refuse(R_RANGE_DIR, "exec_range_dir row_bytes must be 88");
            u64 rc = get_u64(b, 16), n = get_u64(b, 24);
            if (rc != h.execution_range_count || n != h.symbol_count)
                refuse(R_RANGE_DIR, "exec_range_dir count/symbol mismatch");
            if (b.size() != 32 + rc * 88) refuse(R_RANGE_DIR, "exec_range_dir extent");
            range_rows.resize(rc);
            u64 expect = 0;
            for (u64 r = 0; r < rc; ++r) {
                size_t o = 32 + r * 88;
                RangeRow row;
                row.range_index = get_u64(b, o);
                row.global_row_start = get_u64(b, o + 8);
                row.global_row_end = get_u64(b, o + 16);
                row.global_base = get_u64(b, o + 24);
                row.global_run_base = get_u64(b, o + 32);
                row.reserved0 = get_u64(b, o + 40);
                std::memcpy(row.carry_sha.data(), b.data() + o + 48, 32);
                row.flags = get_u32(b, o + 80);
                row.reserved1 = get_u32(b, o + 84);
                if (row.range_index != r) refuse(R_RANGE_DIR, "range_index not sequential");
                if (row.global_row_start != expect) refuse(R_RANGE_DIR, "ranges do not tile globally from 0");
                if (row.global_row_end <= row.global_row_start) refuse(R_RANGE_DIR, "empty/inverted range");
                if (row.global_row_end > h.symbol_count) refuse(R_RANGE_DIR, "range end past symbol_count");
                if (row.global_base != row.global_row_start) refuse(R_RANGE_DIR, "global_base != global_row_start");
                u64 want_run = (row.global_row_start + SA_STRIDE - 1) / SA_STRIDE;
                if (row.global_run_base != want_run) refuse(R_RANGE_DIR, "global_run_base != global SA sample base");
                if (row.reserved0 != 0 || row.flags != 0 || row.reserved1 != 0)
                    refuse(R_RANGE_DIR, "range row flags/reserved nonzero");
                if (zero32(row.carry_sha)) refuse(R_RANGE_DIR, "range carry digest zero");
                expect = row.global_row_end;
                range_rows[r] = row;
            }
            if (expect != h.symbol_count) refuse(R_RANGE_DIR, "ranges do not cover [0,symbol_count)");
        }

        // ---- optional span_binding
        if (has_member(MEMBER_ID_SPAN_BINDING)) {
            const auto& b = member(MEMBER_ID_SPAN_BINDING).bytes;
            if (b.size() >= 8 && std::memcmp(b.data(), MAGIC_SPAN_BINDING_OLD, 8) == 0)
                refuse(R_VERSION, "span_binding version 1");
            if (b.size() < SPAN_BINDING_BYTES) refuse(R_UNSUPPORTED_MEMBER, "span_binding member too short");
            if (std::memcmp(b.data(), MAGIC_SPAN_BINDING, 8) != 0) refuse(R_UNSUPPORTED_MEMBER, "bad span_binding magic");
            if (get_u32(b, 8) != FORMAT_VERSION) refuse(R_VERSION, "span_binding version");
            if (b.size() != SPAN_BINDING_BYTES)
                refuse(R_UNSUPPORTED_MEMBER, "span_binding extent (field list requires 248 B)");
            span_policy = get_u32(b, 12);
            if (span_policy < 1 || span_policy > 3) refuse(R_UNSUPPORTED_MEMBER, "span_policy_id invalid");
            if (get_u64(b, 16) != h.doc_count) refuse(R_UNSUPPORTED_MEMBER, "span_binding doc_count mismatch");
            for (int i = 0; i < 6; ++i) std::memcpy(span_hashes[i].data(), b.data() + 24 + 32 * i, 32);
            std::memcpy(span_tier1.data(), b.data() + 24 + 6 * 32, 32);
            has_span_binding = true;
            if (span_policy == 1 || span_policy == 2) {
                if (span_hashes[0] != h.id[ID_TOKENIZER]) refuse(R_IDENTITY, "span_binding tokenizer hash mismatch");
                if (span_hashes[3] != h.id[ID_RAW]) refuse(R_IDENTITY, "span_binding raw hash mismatch");
                if (span_hashes[4] != h.id[ID_SEPS]) refuse(R_IDENTITY, "span_binding seps hash mismatch");
                if (zero32(span_hashes[1]) || zero32(span_hashes[2]) || zero32(span_hashes[0]) || zero32(span_hashes[3]))
                    refuse(R_IDENTITY, "span_binding required hash is zero");
            }
            if (span_policy == 2 && !zero32(span_tier1) && !zero32(h.id[ID_TIER1_MANIFEST]) &&
                span_tier1 != h.id[ID_TIER1_MANIFEST])
                refuse(R_IDENTITY, "span_binding tier1 manifest hash mismatch");
        } else {
            span_policy = 3;
        }

        // ---- manifest member (canonical JSON) agreement
        {
            const auto& b = member(MEMBER_ID_MANIFEST).bytes;
            string text(b.begin(), b.end());
            try {
                JsonParser jp(text);
                manifest = jp.parse();
                jp.ws();
                if (jp.i != text.size()) refuse(R_MANIFEST, "trailing bytes after manifest JSON");
            } catch (const std::exception& e) {
                refuse(R_MANIFEST, string("manifest parse: ") + e.what());
            }
            if (!manifest.is_obj()) refuse(R_MANIFEST, "manifest is not an object");
            auto need_str = [&](const char* k) -> string {
                auto* v = manifest.get(k);
                if (!v || !v->is_str()) refuse(R_MANIFEST, string("manifest missing string ") + k);
                return v->str;
            };
            auto need_num = [&](const char* k) -> u64 {
                auto* v = manifest.get(k);
                if (!v || v->kind != Json::NUM) refuse(R_MANIFEST, string("manifest missing number ") + k);
                return std::stoull(v->raw_num);
            };
            if (need_str("manifest_schema") != "xsa-token-space-index-manifest-v2")
                refuse(R_MANIFEST, "manifest_schema must be xsa-token-space-index-manifest-v2");
            if (need_num("format_version") != FORMAT_VERSION) refuse(R_MANIFEST, "manifest format_version");
            if (need_num("global_suffix_codec_id") != h.global_suffix_codec_id) refuse(R_MANIFEST, "manifest codec");
            if (need_num("policy_id") != h.policy_id) refuse(R_MANIFEST, "manifest policy_id");
            if (need_num("orientation_id") != h.orientation_id) refuse(R_MANIFEST, "manifest orientation_id");
            if (need_num("input_mode_id") != h.input_mode_id) refuse(R_MANIFEST, "manifest input_mode_id");
            if (need_num("hash_id") != h.hash_id) refuse(R_MANIFEST, "manifest hash_id");
            if (need_num("vocab_size") != h.vocab_size || need_num("content_min") != h.content_min ||
                need_num("content_max") != h.content_max || need_num("sep_id") != h.sep_id ||
                need_num("term_id") != h.term_id || need_num("alphabet") != h.alphabet)
                refuse(R_MANIFEST, "manifest symbol policy disagrees with header");
            if (need_num("wavelet_levels") != h.wavelet_levels ||
                need_num("rank_block_bits") != h.rank_block_bits || need_num("sa_stride") != h.sa_stride)
                refuse(R_MANIFEST, "manifest codec parameters disagree with header");
            if (need_num("doc_count") != h.doc_count || need_num("token_count") != h.token_count ||
                need_num("symbol_count") != h.symbol_count || need_num("separator_count") != h.separator_count ||
                need_num("global_terminator_count") != h.global_terminator_count ||
                need_num("execution_range_count") != h.execution_range_count)
                refuse(R_MANIFEST, "manifest counts disagree with header");
            if (need_str("span_source_policy") != span_policy_name(span_policy))
                refuse(R_MANIFEST, "manifest span_source_policy disagrees with span_binding");
            // Forbidden sharded fields/keys by name.
            for (const auto& [k, v] : manifest.obj) {
                string lk = k;
                std::transform(lk.begin(), lk.end(), lk.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
                if (lk == "shard_count" || lk == "shard_dir" || lk == "virtual_base" ||
                    lk == "shard_plan" || lk == "per_shard_term" || lk == "shard_cap" ||
                    lk == "terminator_count" || lk == "shards") {
                    refuse(R_SHARD_STRUCTURE, "forbidden sharded manifest field: " + k);
                }
                (void)v;
            }
            if (h.execution_range_count > 0) {
                auto* erp = manifest.get("execution_range_policy");
                if (!erp || !erp->is_obj()) refuse(R_RANGE_DIR, "manifest execution_range_policy missing");
                auto get_bool = [&](const char* k) -> bool {
                    auto* v = erp->get(k);
                    if (!v || v->kind != Json::BOOL) refuse(R_RANGE_DIR, string("execution_range_policy missing ") + k);
                    return v->b;
                };
                if (!get_bool("execution_only") || !get_bool("output_invariant") ||
                    get_bool("semantic_shards") || get_bool("per_range_indexes"))
                    refuse(R_RANGE_DIR, "manifest execution_range_policy violates execution-only global rules");
                auto* prt = erp->get("per_range_terminators");
                if (!prt || prt->kind != Json::NUM || prt->raw_num != "0")
                    refuse(R_RANGE_DIR, "manifest per_range_terminators must be 0");
            } else if (manifest.get("execution_range_policy") != nullptr) {
                refuse(R_RANGE_DIR, "execution_range_policy present without exec_range_dir");
            }
            auto* ids = manifest.get("identity_hashes");
            if (!ids || !ids->is_obj()) refuse(R_MANIFEST, "manifest identity_hashes missing");
            for (int i = 0; i < 11; ++i) {
                auto* v = ids->get(IDENTITY_NAMES[i]);
                if (!v || !v->is_str()) refuse(R_MANIFEST, string("manifest identity missing ") + IDENTITY_NAMES[i]);
                auto got = unhex32(v->str);
                if (got != h.id[i])
                    refuse(R_IDENTITY, string("manifest identity_hashes.") + IDENTITY_NAMES[i] + " disagrees with header");
            }
            auto* lid = manifest.get("logical_index_sha256");
            if (!lid || !lid->is_str() || unhex32(lid->str) != h.id[ID_LOGICAL_INDEX])
                refuse(R_IDENTITY, "manifest logical_index_sha256 disagrees with header");
            auto* receipts = manifest.get("member_receipts");
            if (!receipts || !receipts->is_obj()) refuse(R_MANIFEST, "manifest member_receipts missing");
            if (receipts->obj.size() != dir.size() - 1)
                refuse(R_MANIFEST, "manifest member_receipts count must exclude manifest itself");
            for (const auto& [id, e] : dir) {
                if (id == MEMBER_ID_MANIFEST) continue;
                auto* r = receipts->get(std::to_string(id));
                if (!r || !r->is_obj()) refuse(R_MANIFEST, "manifest missing receipt for member " + std::to_string(id));
                auto* rb = r->get("bytes");
                auto* rc = r->get("codec");
                auto* rn = r->get("count");
                auto* rs = r->get("sha256");
                if (!rb || rb->kind != Json::NUM || std::stoull(rb->raw_num) != e.bytes ||
                    !rc || rc->kind != Json::NUM || std::stoull(rc->raw_num) != e.codec ||
                    !rn || rn->kind != Json::NUM || std::stoull(rn->raw_num) != e.count ||
                    !rs || !rs->is_str() || unhex32(rs->str) != e.sha)
                    refuse(R_MANIFEST, "manifest receipt disagrees with directory for member " + std::to_string(id));
            }
        }

        // ---- canonical logical index digest
        auto logical = compute_logical_digest(h, dir);
        if (logical != h.id[ID_LOGICAL_INDEX])
            refuse(R_LOGICAL_DIGEST, "computed logical_index_sha256 disagrees with header");
    }

    // Reconstruct every SA sample from the global BWT via LF (used as a bounded
    // reader determinism check on fixture/A3; not run on every open).
    u64 validate_all_sa_samples() const {
        if (h.symbol_count > 2'000'000) refuse(R_SA_SAMPLE, "full SA sample reconstruction bounded to N<=2M in lab");
        vector<u64> lf(h.symbol_count);
        vector<u64> seen(ALPHABET, 0);
        for (u64 r = 0; r < h.symbol_count; ++r) {
            u32 sym = w.access(r, nullptr);
            lf[r] = C[sym] + seen[sym];
            seen[sym]++;
        }
        // Row N-1 is the unique lexicographically largest suffix [TERM] with
        // SA_Q[N-1]=N-1, so SA_R[N-1]=0. LF(row) decrements SA_R by one (mod N):
        // walk the single LF cycle to reconstruct exact SA_R for every row.
        vector<u64> sa_of_row(h.symbol_count);
        u64 row = h.symbol_count - 1, sa = 0;
        sa_of_row[row] = 0;
        for (u64 i = 1; i < h.symbol_count; ++i) {
            row = lf[row];
            sa = (sa + h.symbol_count - 1) % h.symbol_count;
            sa_of_row[row] = sa;
        }
        u64 bad = 0;
        for (u64 k = 0; k < samples.size(); ++k) {
            if (sa_of_row[k * SA_STRIDE] != samples[k]) bad++;
        }
        return bad;
    }
};

// ------------------------------------------------------------------ global query engine

struct QueryStats {
    string status;
    u64 raw_support = 0, content_support = 0, sep_count = 0;
    std::map<u32, u64> hist;
    u64 lo = 0, hi = 0;
    u64 wavelet_rank_steps = 0, lf_steps = 0, max_lf_steps = 0, rows_located = 0, sa_samples_used = 0;
    u64 query_us_cold = 0, query_us_warm = 0;
    u64 sidecar_rank_calls = 0, sidecar_token_reads = 0;
    struct Occ {
        u64 pos = 0;      // byte span start (exact schema v1 field)
        u64 end = 0;      // byte span end
        u64 doc_id = 0;
        u64 token_global_index = 0;
        u64 token_index_local = 0;
        u32 next_symbol = 0;
        bool end_is_doc_end = false;
    };
    vector<Occ> occs;
    bool truncated = false;
    vector<std::pair<u32, u64>> branch_items;
    u64 other = 0;
    bool branch_truncated = false;
    u64 distinct_symbols = 0;
};

static const char* status_for(u64 support, size_t distinct) {
    if (support == 0) return "OFF_CORPUS";
    if (distinct == 1) return "FORCED";
    return "FORK";
}

static void search_global(const Xstk2Index& idx, const vector<u32>& pat, QueryStats& qs, u64* steps) {
    u64 lo = 0, hi = idx.h.symbol_count;
    for (u32 t : pat) {
        if (t >= ALPHABET) { lo = hi = 0; break; }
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
    if (support == 0) qs.hist.clear();
    else qs.hist = idx.w.histogram(lo, hi, steps);
    u64 hist_sum = 0;
    qs.content_support = 0;
    qs.sep_count = 0;
    for (auto& [sym, cnt] : qs.hist) {
        if (cnt == 0) refuse(R_QUERY_INCONSISTENT, "zero histogram count");
        if (sym == TERM) refuse(R_QUERY_INCONSISTENT, "TERM leaked into next-symbol histogram");
        if (sym >= ALPHABET) refuse(R_QUERY_INCONSISTENT, "histogram symbol outside alphabet");
        hist_sum += cnt;
        if (sym == SEP) qs.sep_count += cnt;
        else {
            if (sym > CONTENT_MAX) refuse(R_QUERY_INCONSISTENT, "non-content non-SEP next symbol");
            qs.content_support += cnt;
        }
    }
    if (hist_sum != support || qs.content_support + qs.sep_count != support)
        refuse(R_QUERY_INCONSISTENT, "histogram accounting mismatch");
    qs.distinct_symbols = qs.hist.size();
    qs.status = status_for(support, qs.distinct_symbols);
}

static void locate_occurrences(const Xstk2Index& idx, const vector<u32>& pat, QueryStats& qs, u64 limit, u64* steps) {
    u64 depth = pat.size();
    for (u64 row = qs.lo; row < qs.hi; ++row) {
        if (qs.rows_located >= limit) { qs.truncated = true; break; }
        u64 cur = row, steps_lf = 0;
        while (cur % SA_STRIDE != 0) {
            u32 sym = idx.w.access(cur, steps);
            if (sym >= ALPHABET) refuse(R_QUERY_INCONSISTENT, "LF access symbol outside alphabet");
            u64 lf = idx.C[sym] + idx.w.rank_symbol(sym, cur, steps);
            if (lf >= idx.h.symbol_count) refuse(R_QUERY_INCONSISTENT, "LF out of range");
            cur = lf;
            steps_lf++;
            if (steps_lf > idx.h.symbol_count) refuse(R_QUERY_INCONSISTENT, "LF walk did not reach sample");
        }
        u64 sample = idx.samples[cur / SA_STRIDE];
        qs.sa_samples_used++;
        if (sample >= idx.h.symbol_count) refuse(R_SA_SAMPLE, "SA sample out of range");
        u64 sa_r = (sample + steps_lf) % idx.h.symbol_count;
        if (sa_r + depth > idx.h.symbol_count) refuse(R_QUERY_INCONSISTENT, "SA_R + depth overflow");
        u64 p = idx.h.symbol_count - sa_r - depth;
        // Global docs table mapped from token_starts: content interval [content_start, content_end).
        u64 dlo = 0, dhi = idx.drows.size();
        while (dlo + 1 < dhi) {
            u64 mid = (dlo + dhi) / 2;
            if (idx.drows[mid].content_start <= p) dlo = mid; else dhi = mid;
        }
        const DocRow& d = idx.drows[dlo];
        if (p < d.content_start || p >= d.content_end)
            refuse(R_QUERY_INCONSISTENT, "occurrence outside document content");
        if (p + depth > d.content_end)
            refuse(R_QUERY_INCONSISTENT, "occurrence crosses document boundary");
        u32 next_symbol = idx.w.access(row, steps);
        if (next_symbol == TERM) refuse(R_QUERY_INCONSISTENT, "TERM next symbol in occurrence");
        bool ends = (p + depth == d.content_end);
        if ((next_symbol == SEP) != ends)
            refuse(R_QUERY_INCONSISTENT, "next symbol disagrees with document end");
        if (!ends && next_symbol > CONTENT_MAX)
            refuse(R_QUERY_INCONSISTENT, "non-SEP non-content next symbol");
        QueryStats::Occ o;
        o.doc_id = dlo;
        o.token_global_index = d.token_first + (p - d.content_start);
        o.token_index_local = p - d.content_start;
        o.next_symbol = next_symbol;
        o.end_is_doc_end = ends;
        qs.occs.push_back(o);
        qs.lf_steps += steps_lf;
        qs.max_lf_steps = std::max(qs.max_lf_steps, steps_lf);
        qs.rows_located++;
    }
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

// ------------------------------------------------------------------ byte span mapping

struct DirectSpanMapper {
    const Xstk2Index* idx = nullptr;
    vector<u8> raw;
    u64 content_tokens = 0;
    mutable u64 cached_doc = UINT64_MAX;
    mutable vector<u32> cached_tokens;

    void open(const Xstk2Index& ix, const string& corpus, const string& tokenizer,
              const string& config, const string& vocab) {
        idx = &ix;
        if (corpus.empty()) refuse(R_RAW_REQUIRED, "direct tokenizer span mapping needs --corpus");
        if (tokenizer.empty() || config.empty() || vocab.empty())
            refuse(R_SPAN_SOURCE_REQUIRED, "direct tokenizer span mapping needs tokenizer/config/vocab");
        auto tok_b = read_bytes(tokenizer);
        auto cfg_b = read_bytes(config);
        auto voc_b = read_bytes(vocab);
        auto tok = JsonParser(string(tok_b.begin(), tok_b.end())).parse();
        auto cfg = JsonParser(string(cfg_b.begin(), cfg_b.end())).parse();
        auto voc = JsonParser(string(voc_b.begin(), voc_b.end())).parse();
        auto* impl = tok.get("impl");
        auto* tver = tok.get("version");
        if (!impl || !impl->is_str() || impl->str != "lab_framed_u32_tokenizer_v1" || !tver ||
            tver->kind != Json::NUM || std::stoull(tver->raw_num) != 1)
            refuse(R_IDENTITY, "unsupported lab direct tokenizer impl/version");
        auto* w = cfg.get("width_bytes");
        auto* en = cfg.get("endian");
        if (!w || w->kind != Json::NUM || std::stoull(w->raw_num) != 4 || !en || !en->is_str() ||
            en->str != "little")
            refuse(R_IDENTITY, "lab direct tokenizer config mismatch");
        auto* vmax = voc.get("content_max");
        auto* vmin = voc.get("content_min");
        auto* vsz = voc.get("vocab_size");
        auto* vsep = voc.get("sep");
        auto* vterm = voc.get("term");
        if (!vmax || !vmin || !vsz || !vsep || !vterm || vmax->kind != Json::NUM || vmin->kind != Json::NUM ||
            vsz->kind != Json::NUM || vsep->kind != Json::NUM || vterm->kind != Json::NUM ||
            std::stoull(vmax->raw_num) != CONTENT_MAX || std::stoull(vmin->raw_num) != CONTENT_MIN ||
            std::stoull(vsz->raw_num) != VOCAB_SIZE || std::stoull(vsep->raw_num) != SEP ||
            std::stoull(vterm->raw_num) != TERM)
            refuse(R_IDENTITY, "lab direct tokenizer vocab mismatch");
        if (sha256_vec(tok_b) != ix.h.id[ID_TOKENIZER])
            refuse(R_DIRECT_BINDING, "tokenizer_sha256 mismatch");
        if (sha256_vec(cfg_b) != ix.span_hashes[1])
            refuse(R_DIRECT_BINDING, "config_sha256 mismatch");
        if (sha256_vec(voc_b) != ix.span_hashes[2])
            refuse(R_DIRECT_BINDING, "vocab_sha256 mismatch");
        raw = read_bytes(corpus);
        if (sha256_vec(raw) != ix.h.id[ID_RAW])
            refuse(R_DIRECT_BINDING, "raw_sha256 mismatch");
        content_tokens = ix.h.token_count;
        if (raw.size() != content_tokens * 4)
            refuse(R_DIRECT_BINDING, "raw corpus size != 4 * token_count");
    }

    void map_occurrence(const vector<u32>& pattern, QueryStats::Occ& o) const {
        const DocRow& d = idx->drows[o.doc_id];
        u64 count = d.token_count;
        u64 local = o.token_index_local;
        u64 depth = pattern.size();
        if (local >= count || local + depth > count)
            refuse(R_QUERY_INCONSISTENT, "direct span local offset outside document");
        if (o.token_global_index != d.token_first + local)
            refuse(R_QUERY_INCONSISTENT, "direct span token_global_index disagrees with docs");
        u64 doc_byte_start = d.token_first * 4;
        u64 doc_byte_end = (d.token_first + count) * 4;
        if (doc_byte_end > raw.size()) refuse(R_DIRECT_SPAN, "document byte interval past raw corpus");
        // Re-tokenize only touched documents via the lab framed-u32 tokenizer.
        if (cached_doc != o.doc_id) {
            cached_tokens.resize(count);
            std::memcpy(cached_tokens.data(), raw.data() + doc_byte_start, count * 4);
            for (u32 t : cached_tokens) {
                if (t > CONTENT_MAX) refuse(R_DIRECT_SPAN, "raw token outside content range");
            }
            cached_doc = o.doc_id;
        }
        for (u64 j = 0; j < depth; ++j) {
            if (cached_tokens[local + j] != pattern[j])
                refuse(R_DIRECT_SPAN, "direct re-tokenized token mismatch");
        }
        u64 pos = doc_byte_start + local * 4;
        u64 end = pos + depth * 4;
        if (o.end_is_doc_end) {
            if (end != doc_byte_end) refuse(R_DIRECT_SPAN, "end_is_doc_end span != document byte end");
        } else {
            if (end >= doc_byte_end) refuse(R_DIRECT_SPAN, "span end outside document interval");
            u32 next_tok = cached_tokens[local + depth];
            if (next_tok != o.next_symbol) refuse(R_DIRECT_SPAN, "direct next token disagrees with index");
        }
        o.pos = pos;
        o.end = end;
    }
};

struct SidecarSpanMapper {
    const Xstk2Index* idx = nullptr;
    u64 doc_count = 0, token_count = 0;
    vector<u8> bits;
    u64 bits_length = 0;
    vector<u64> block_prefix;
    u64 block_bits = 4096;
    vector<u8> token_ids;

    static u64 popcount_word(u64 v) { return static_cast<u64>(__builtin_popcountll(v)); }
    u64 raw_word(u64 wi) const {
        u64 v = 0;
        if ((wi + 1) * 8 <= bits.size()) std::memcpy(&v, bits.data() + wi * 8, 8);
        else {
            for (u64 j = 0; j < 8 && wi * 8 + j < bits.size(); ++j)
                v |= static_cast<u64>(bits[wi * 8 + j]) << (8 * j);
        }
        return v;
    }
    bool bit_at(u64 pos, u64& calls) const {
        calls++;
        if (pos >= bits_length) refuse(R_QUERY_INCONSISTENT, "sidecar bit_at out of range");
        return (bits[pos >> 3] >> (pos & 7)) & 1u;
    }
    u64 rank1_before(u64 pos, u64& calls) const {
        calls++;
        if (pos > bits_length) pos = bits_length;
        u64 block = pos / block_bits;
        u64 base = (block < block_prefix.size()) ? block_prefix[block] : block_prefix.back();
        u64 start = block * block_bits;
        u64 ones = 0;
        for (u64 w = start / 64; w < pos / 64; ++w) ones += popcount_word(raw_word(w));
        u64 rem = pos & 63;
        if (rem) {
            u64 v = raw_word(pos / 64);
            ones += popcount_word(v & ((1ULL << rem) - 1ULL));
        }
        return base + ones;
    }
    u64 select1(u64 g, u64& calls) const {
        calls++;
        // find block whose prefix <= g < next prefix (prefix[b] = ones before block b)
        u64 lo = 0, hi = block_prefix.size();
        while (lo + 1 < hi) {
            u64 mid = (lo + hi) / 2;
            if (block_prefix[mid] <= g) lo = mid; else hi = mid;
        }
        u64 start = lo * block_bits;
        u64 end = std::min(bits_length, start + block_bits);
        u64 seen = block_prefix[lo];
        for (u64 p = start; p < end; ++p) {
            if ((bits[p >> 3] >> (p & 7)) & 1u) {
                if (seen == g) return p;
                seen++;
            }
        }
        refuse(R_QUERY_INCONSISTENT, "sidecar select1 not found");
    }

    void open(const Xstk2Index& ix, const string& manifest_path) {
        idx = &ix;
        auto mb = read_bytes(manifest_path);
        string text(mb.begin(), mb.end());
        Json m = JsonParser(text).parse();
        if (!m.is_obj()) refuse(R_IDENTITY, "sidecar manifest not object");
        auto* sch = m.get("schema");
        if (!sch || !sch->is_str() || sch->str != "lab-tier1-sidecar-v1")
            refuse(R_IDENTITY, "sidecar schema must be lab-tier1-sidecar-v1");
        auto get_num = [&](const char* k) -> u64 {
            auto* v = m.get(k);
            if (!v || v->kind != Json::NUM) refuse(R_IDENTITY, string("sidecar missing ") + k);
            return std::stoull(v->raw_num);
        };
        auto get_str = [&](const char* k) -> string {
            auto* v = m.get(k);
            if (!v || !v->is_str()) refuse(R_IDENTITY, string("sidecar missing ") + k);
            return v->str;
        };
        doc_count = get_num("doc_count");
        token_count = get_num("token_count");
        if (doc_count != ix.h.doc_count || token_count != ix.h.token_count)
            refuse(R_IDENTITY, "sidecar doc/token counts disagree with XSTK2 index");
        if (get_num("content_min") != CONTENT_MIN || get_num("content_max") != CONTENT_MAX ||
            get_num("vocab_size") != VOCAB_SIZE)
            refuse(R_IDENTITY, "sidecar vocab/range mismatch");
        if (unhex32(get_str("raw_sha256")) != ix.h.id[ID_RAW])
            refuse(R_IDENTITY, "sidecar raw_sha256 disagrees with index");
        auto bits_b = read_bytes(get_str("boundary_bits_path"));
        if (sha256_vec(bits_b) != unhex32(get_str("boundary_bits_sha256")))
            refuse(R_IDENTITY, "sidecar boundary_bits sha mismatch");
        auto ids_b = read_bytes(get_str("token_ids_path"));
        if (sha256_vec(ids_b) != unhex32(get_str("token_ids_sha256")))
            refuse(R_IDENTITY, "sidecar token_ids sha mismatch");
        if (ids_b.size() != token_count * 4) refuse(R_IDENTITY, "sidecar token_ids extent");
        bits_length = (get_num("boundary_bits_length"));
        if (bits_length != token_count * 4) refuse(R_IDENTITY, "sidecar boundary bits length");
        if (bits_b.size() != (bits_length + 7) / 8) refuse(R_IDENTITY, "sidecar boundary bits extent");
        bits = std::move(bits_b);
        token_ids = std::move(ids_b);
        u64 nb = (bits_length + block_bits - 1) / block_bits;
        block_prefix.assign(nb, 0);
        u64 ones = 0;
        for (u64 b = 0; b < nb; ++b) {
            block_prefix[b] = ones;
            u64 start = b * block_bits;
            u64 end = std::min(bits_length, start + block_bits);
            for (u64 w = start / 64; w < (end + 63) / 64; ++w) {
                u64 v = raw_word(w);
                u64 wb = w * 64;
                if (end - wb < 64) v &= (1ULL << (end - wb)) - 1ULL;
                if (start > wb) v &= ~((1ULL << (start - wb)) - 1ULL);
                ones += popcount_word(v);
            }
        }
        if (ones != token_count) refuse(R_IDENTITY, "sidecar boundary bits ones != token_count");
    }

    void map_occurrence(const vector<u32>& pattern, QueryStats::Occ& o, u64& rank_calls, u64& token_reads) const {
        const DocRow& d = idx->drows[o.doc_id];
        u64 count = d.token_count;
        u64 local = o.token_index_local;
        u64 depth = pattern.size();
        if (local >= count || local + depth > count)
            refuse(R_QUERY_INCONSISTENT, "sidecar local offset outside document");
        u64 g = o.token_global_index;
        if (g < d.token_first || g - d.token_first != local)
            refuse(R_QUERY_INCONSISTENT, "sidecar token_global_index disagrees with docs");
        u64 pos = select1(g, rank_calls);
        if (!bit_at(pos, rank_calls)) refuse(R_QUERY_INCONSISTENT, "sidecar select1 pos not boundary bit");
        u64 rank = rank1_before(pos, rank_calls);
        if (rank != g) refuse(R_QUERY_INCONSISTENT, "sidecar rank1(select1(g)) != g");
        u64 doc_start = d.token_first * 4;
        u64 doc_end = (d.token_first + count) * 4;
        if (pos < doc_start || pos >= doc_end)
            refuse(R_QUERY_INCONSISTENT, "sidecar span start outside document");
        u64 end = o.end_is_doc_end ? doc_end : select1(g + depth, rank_calls);
        if (!(pos < end && end <= doc_end))
            refuse(R_QUERY_INCONSISTENT, "sidecar byte span outside document interval");
        vector<u32> ids(depth);
        std::memcpy(ids.data(), token_ids.data() + g * 4, depth * 4);
        token_reads += depth;
        if (ids != pattern) refuse(R_QUERY_INCONSISTENT, "sidecar token ids disagree with pattern");
        o.pos = pos;
        o.end = end;
    }
};

// ------------------------------------------------------------------ patterns / JSONL output

static vector<u32> tokenize_pattern_line(const string& line) {
    vector<u32> p;
    const char* s = line.c_str();
    while (*s) {
        while (*s == ' ' || *s == '\t' || *s == '\r' || *s == '\n') ++s;
        if (!*s) break;
        char* end = nullptr;
        unsigned long v = std::strtoul(s, &end, 10);
        if (end == s) refuse(R_INVALID_PATTERN, "malformed pattern integer");
        if (v > UINT32_MAX) refuse(R_INVALID_PATTERN, "pattern token overflow");
        p.push_back(static_cast<u32>(v));
        s = end;
    }
    return p;
}

static vector<u32> parse_pattern_json(const string& line) {
    Json j;
    try {
        JsonParser jp(line);
        j = jp.parse();
        jp.ws();
        if (jp.i != line.size()) refuse(R_INVALID_PATTERN, "trailing bytes in jsonl pattern");
    } catch (const std::exception&) {
        refuse(R_INVALID_PATTERN, "malformed jsonl pattern");
    }
    const Json* arr = nullptr;
    if (j.is_arr()) arr = &j;
    else if (j.is_obj()) {
        auto* v = j.get("pattern");
        if (v && v->is_arr()) arr = v;
    }
    if (!arr) refuse(R_INVALID_PATTERN, "jsonl pattern must be array or {\"pattern\":[...]}");
    vector<u32> p;
    for (const auto& e : arr->arr) {
        if (e.kind != Json::NUM) refuse(R_INVALID_PATTERN, "pattern element not integer");
        if (!e.raw_num.empty() && e.raw_num[0] == '-') refuse(R_INVALID_PATTERN, "negative pattern token");
        unsigned long long v = 0;
        try { v = std::stoull(e.raw_num); } catch (...) { refuse(R_INVALID_PATTERN, "pattern integer parse"); }
        if (v > UINT32_MAX) refuse(R_INVALID_PATTERN, "pattern token overflow");
        p.push_back(static_cast<u32>(v));
    }
    return p;
}

static void validate_pattern(const vector<u32>& p) {
    if (p.empty()) refuse(R_INVALID_PATTERN, "empty pattern refused");
    for (u32 t : p) {
        if (t == SEP || t == TERM || t > CONTENT_MAX)
            refuse(R_INVALID_PATTERN, "token id " + std::to_string(t) + " is not a content token");
    }
}

static vector<vector<u32>> load_patterns(const string& path, const string& format) {
    std::ifstream f(path);
    if (!f) refuse(R_INVALID_PATTERN, "open patterns failed: " + path);
    vector<vector<u32>> pats;
    string line;
    while (std::getline(f, line)) {
        bool blank = true;
        for (char c : line) if (!(c == ' ' || c == '\t' || c == '\r' || c == '\n')) { blank = false; break; }
        if (blank) continue;
        vector<u32> p = (format == "jsonl") ? parse_pattern_json(line) : tokenize_pattern_line(line);
        validate_pattern(p);
        pats.push_back(std::move(p));
    }
    if (pats.empty()) refuse(R_INVALID_PATTERN, "patterns file empty");
    return pats;
}

static void emit_record(std::ostream& out, size_t pid, const vector<u32>& pat, const string& op,
                        const QueryStats& qs, u64 topk) {
    (void)topk;
    out << "{\"type\":\"token_view\",\"op\":\"" << op << "\",\"pattern_id\":" << pid << ",\"pattern\":[";
    for (size_t i = 0; i < pat.size(); ++i) out << (i ? "," : "") << pat[i];
    out << "],\"status\":\"" << qs.status << "\",\"raw_support\":" << qs.raw_support
        << ",\"content_support\":" << qs.content_support << ",\"sep_count\":" << qs.sep_count
        << ",\"vocab_size\":" << VOCAB_SIZE
        << ",\"byte_interval_width\":0,\"byte_spelling_len\":0"
        << ",\"rows_located\":" << qs.rows_located
        << ",\"lf_steps\":0,\"max_lf_steps\":0"
        << ",\"rejected_start\":0,\"rejected_end\":0,\"rejected_token_mismatch\":0"
        << ",\"rejected_cross_doc\":0,\"rejected_out_of_range\":0"
        << ",\"sidecar_rank_calls\":" << qs.sidecar_rank_calls
        << ",\"sidecar_token_reads\":" << qs.sidecar_token_reads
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
            out << "{\"pos\":" << o.pos << ",\"end\":" << o.end
                << ",\"doc_id\":" << o.doc_id
                << ",\"token_global_index\":" << o.token_global_index
                << ",\"token_index_local\":" << o.token_index_local
                << ",\"next_symbol\":" << o.next_symbol
                << ",\"end_is_doc_end\":" << (o.end_is_doc_end ? "true" : "false") << "}";
        }
        out << "],\"taken\":" << qs.occs.size() << ",\"truncated\":" << (qs.truncated ? "true" : "false");
    }
    out << "}\n";
}

static int cmd_query(const vector<string>& args) {
    // query-xstk2 IN.xstk2 PATTERNS OP TOPK LIMIT OUT.jsonl [options]
    need(args.size() >= 6, "usage: query-xstk2 IN PATTERNS OP TOPK LIMIT OUT [options]");
    string in_path = args[0], pat_path = args[1], op = args[2];
    u64 topk = std::stoull(args[3]);
    u64 limit = std::stoull(args[4]);
    string out_path = args[5];
    string patterns_format = "lines";
    u64 exact_budget = 0;
    string corpus, tokenizer, config, vocab, sidecar;
    for (size_t i = 6; i < args.size(); ++i) {
        string a = args[i];
        auto next = [&]() -> string {
            need(i + 1 < args.size(), "missing value for " + a);
            return args[++i];
        };
        if (a == "--patterns-format") patterns_format = next();
        else if (a == "--exact-budget") exact_budget = std::stoull(next());
        else if (a == "--corpus") corpus = next();
        else if (a == "--tokenizer") tokenizer = next();
        else if (a == "--tokenizer-config") config = next();
        else if (a == "--vocab") vocab = next();
        else if (a == "--tokenizer-sidecar") sidecar = next();
        else refuse(R_UNSUPPORTED_MEMBER, "unknown query option " + a);
    }
    if (op != "next-token" && op != "count" && op != "branch" && op != "query")
        refuse(R_UNSUPPORTED_MEMBER, "unsupported op " + op);
    if (patterns_format != "lines" && patterns_format != "jsonl")
        refuse(R_UNSUPPORTED_MEMBER, "patterns-format must be lines or jsonl");

    Xstk2Index idx;
    idx.load(in_path);
    auto pats = load_patterns(pat_path, patterns_format);

    std::optional<DirectSpanMapper> direct;
    std::optional<SidecarSpanMapper> side;
    string span_label = "none";
    if (op == "query") {
        if (!sidecar.empty()) {
            side.emplace();
            side->open(idx, sidecar);
            span_label = "tier1_sidecar";
        } else if (idx.has_span_binding && (idx.span_policy == 1 || idx.span_policy == 2)) {
            if (corpus.empty() && tokenizer.empty() && config.empty() && vocab.empty())
                refuse(R_SPAN_SOURCE_REQUIRED, "--op query needs a bound direct tokenizer or optional sidecar");
            direct.emplace();
            direct->open(idx, corpus, tokenizer, config, vocab);
            span_label = "direct_tokenizer";
        } else {
            refuse(R_SPAN_SOURCE_REQUIRED, "--op query needs a bound direct tokenizer or optional sidecar");
        }
    } else if (!sidecar.empty()) {
        // Sidecar is only used by query; validating read-only here is unnecessary.
        refuse(R_UNSUPPORTED_MEMBER, "--tokenizer-sidecar is only valid with --op query");
    }

    vector<string> lines;
    lines.reserve(pats.size());
    u64 total_rank_steps = 0, total_lf_steps = 0, total_max_lf = 0, total_global_rows = 0;
    u64 total_sa_samples = 0;
    for (size_t pid = 0; pid < pats.size(); ++pid) {
        QueryStats qs;
        u64 steps = 0;
        auto t0 = std::chrono::steady_clock::now();
        search_global(idx, pats[pid], qs, &steps);
        if (op == "query" && exact_budget > 0 && qs.raw_support > exact_budget)
            refuse(R_EXACT_BUDGET, "support=" + std::to_string(qs.raw_support) +
                                       " exact_budget=" + std::to_string(exact_budget));
        if (op == "query") {
            locate_occurrences(idx, pats[pid], qs, limit, &steps);
            for (auto& o : qs.occs) {
                if (direct) direct->map_occurrence(pats[pid], o);
                else if (side) side->map_occurrence(pats[pid], o, qs.sidecar_rank_calls, qs.sidecar_token_reads);
                if (o.next_symbol == TERM) refuse(R_QUERY_INCONSISTENT, "TERM next symbol in occurrence");
                if ((o.next_symbol == SEP) != o.end_is_doc_end)
                    refuse(R_QUERY_INCONSISTENT, "next symbol disagrees with end_is_doc_end");
                if (!(o.pos < o.end)) refuse(R_QUERY_INCONSISTENT, "empty/inverted byte span");
            }
        }
        auto t1 = std::chrono::steady_clock::now();
        qs.query_us_cold = std::chrono::duration_cast<std::chrono::microseconds>(t1 - t0).count();
        qs.query_us_warm = qs.query_us_cold;
        qs.wavelet_rank_steps = steps;
        total_rank_steps += steps;
        total_lf_steps += qs.lf_steps;
        total_max_lf = std::max(total_max_lf, qs.max_lf_steps);
        total_global_rows += qs.raw_support;
        total_sa_samples += qs.sa_samples_used;
        if (op == "branch") branch_entries(qs, topk);
        std::ostringstream oss;
        emit_record(oss, pid, pats[pid], op, qs, topk);
        lines.push_back(oss.str());
    }
    {
        std::ofstream out(out_path);
        need(bool(out), "create " + out_path);
        for (const auto& l : lines) out << l;
    }
    std::cerr << "XSTK2_QUERY patterns=" << pats.size() << " op=" << op
              << " global_index_queries=" << pats.size()
              << " global_interval_rows=" << total_global_rows
              << " wavelet_rank_steps=" << total_rank_steps
              << " sa_samples_used=" << total_sa_samples
              << " lf_steps=" << total_lf_steps << " max_lf_steps=" << total_max_lf
              << " range_dir_consulted=false global_search=true span_source=" << span_label << "\n";
    return 0;
}

// ------------------------------------------------------------------ independent direct-scan oracle

static int cmd_query_oracle(const vector<string>& args) {
    // query-oracle S.u32 COUNTS|- PATTERNS OP TOPK LIMIT OUT.jsonl [--patterns-format lines|jsonl]
    need(args.size() >= 7, "usage: query-oracle S.u32 COUNTS|- PATTERNS OP TOPK LIMIT OUT [--patterns-format lines|jsonl]");
    string s_path = args[0], counts_path = (args[1] == "-") ? "" : args[1];
    string pat_path = args[2], op = args[3], out_path = args[6];
    u64 topk = std::stoull(args[4]);
    u64 limit = std::stoull(args[5]);
    string patterns_format = "lines";
    for (size_t i = 7; i < args.size(); ++i) {
        if (args[i] == "--patterns-format" && i + 1 < args.size()) patterns_format = args[++i];
    }
    if (op != "next-token" && op != "count" && op != "branch" && op != "query")
        refuse(R_UNSUPPORTED_MEMBER, "unsupported op " + op);
    Tape t = load_tape(s_path, counts_path);
    auto pats = load_patterns(pat_path, patterns_format);
    vector<string> lines;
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
                u32 next = (local + depth < d.token_count) ? t.S[d.content_start + local + depth] : SEP;
                qs.hist[next]++;
                qs.raw_support++;
                if (op == "query" && qs.occs.size() < limit) {
                    QueryStats::Occ o;
                    o.doc_id = di;
                    o.token_global_index = d.token_first + local;
                    o.token_index_local = local;
                    o.next_symbol = next;
                    o.end_is_doc_end = (local + depth == d.token_count);
                    // Independent lab byte-span framing: 4-byte content tokens.
                    o.pos = o.token_global_index * 4;
                    o.end = o.pos + depth * 4;
                    qs.occs.push_back(o);
                }
            }
        }
        if (op == "query") {
            qs.rows_located = qs.occs.size();
            if (qs.raw_support > limit) qs.truncated = true;
        }
        auto t1 = std::chrono::steady_clock::now();
        qs.content_support = 0;
        qs.sep_count = 0;
        u64 hist_sum = 0;
        for (auto& [sym, cnt] : qs.hist) {
            hist_sum += cnt;
            if (sym == TERM) refuse(R_QUERY_INCONSISTENT, "oracle TERM in histogram");
            if (sym == SEP) qs.sep_count += cnt;
            else {
                if (sym > CONTENT_MAX) refuse(R_QUERY_INCONSISTENT, "oracle invalid next symbol");
                qs.content_support += cnt;
            }
        }
        if (hist_sum != qs.raw_support || qs.content_support + qs.sep_count != qs.raw_support)
            refuse(R_QUERY_INCONSISTENT, "oracle accounting mismatch");
        qs.distinct_symbols = qs.hist.size();
        qs.status = status_for(qs.raw_support, qs.distinct_symbols);
        qs.query_us_cold = std::chrono::duration_cast<std::chrono::microseconds>(t1 - t0).count();
        qs.query_us_warm = qs.query_us_cold;
        if (op == "branch") branch_entries(qs, topk);
        std::ostringstream oss;
        emit_record(oss, pid, pat, op, qs, topk);
        lines.push_back(oss.str());
    }
    {
        std::ofstream out(out_path);
        need(bool(out), "create " + out_path);
        for (const auto& l : lines) out << l;
    }
    std::cerr << "XSTK2_ORACLE mode=direct_scan patterns=" << pats.size() << " op=" << op << "\n";
    return 0;
}

// ------------------------------------------------------------------ inspect / extract / rewrite

static int cmd_inspect(const vector<string>& args) {
    need(args.size() >= 1, "usage: inspect-xstk2 IN.xstk2 [--json OUT]");
    Xstk2Index idx;
    idx.load(args[0]);
    Json members; members.kind = Json::OBJ;
    u64 total_file = idx.h.file_bytes;
    u64 logical_bytes = 0;
    for (const auto& [id, e] : idx.dir) {
        members.obj[std::to_string(id)] = json_obj({
            {"bytes", json_num(e.bytes)}, {"codec", json_num(e.codec)}, {"count", json_num(e.count)},
            {"offset", json_num(e.offset)}, {"sha256", json_str(hex32(e.sha))}});
        if (id == MEMBER_ID_DOCS || id == MEMBER_ID_TOKEN_STARTS || id == MEMBER_ID_GLOBAL_C_TABLE ||
            id == MEMBER_ID_GLOBAL_WAVELET || id == MEMBER_ID_GLOBAL_SA_SAMPLES)
            logical_bytes += e.bytes;
    }
    Json j = json_obj({
        {"schema", json_str("sxgc-xstk2-container-inspect-w103-v1")},
        {"magic", json_str("XSTK2")},
        {"format_version", json_num(idx.h.format_version)},
        {"header_bytes", json_num(idx.h.header_bytes)},
        {"file_bytes", json_num(total_file)},
        {"vocab_size", json_num(idx.h.vocab_size)},
        {"content_min", json_num(idx.h.content_min)},
        {"content_max", json_num(idx.h.content_max)},
        {"sep_id", json_num(idx.h.sep_id)},
        {"term_id", json_num(idx.h.term_id)},
        {"alphabet", json_num(idx.h.alphabet)},
        {"wavelet_levels", json_num(idx.h.wavelet_levels)},
        {"rank_block_bits", json_num(idx.h.rank_block_bits)},
        {"sa_stride", json_num(idx.h.sa_stride)},
        {"policy_id", json_num(idx.h.policy_id)},
        {"orientation_id", json_num(idx.h.orientation_id)},
        {"hash_id", json_num(idx.h.hash_id)},
        {"input_mode_id", json_num(idx.h.input_mode_id)},
        {"global_suffix_codec_id", json_num(idx.h.global_suffix_codec_id)},
        {"doc_count", json_num(idx.h.doc_count)},
        {"token_count", json_num(idx.h.token_count)},
        {"symbol_count", json_num(idx.h.symbol_count)},
        {"separator_count", json_num(idx.h.separator_count)},
        {"global_terminator_count", json_num(idx.h.global_terminator_count)},
        {"execution_range_count", json_num(idx.h.execution_range_count)},
        {"span_policy", json_num(idx.span_policy)},
        {"has_span_binding", json_bool(idx.has_span_binding)},
        {"member_count", json_num(idx.dir.size())},
        {"logical_index_sha256", json_str(hex32(idx.h.id[ID_LOGICAL_INDEX]))},
        {"docs_sha256", json_str(hex32(idx.h.id[ID_DOCS]))},
        {"token_counts_sha256", json_str(hex32(idx.h.id[ID_TOKEN_COUNTS]))},
        {"seps_sha256", json_str(hex32(idx.h.id[ID_SEPS]))},
        {"raw_sha256", json_str(hex32(idx.h.id[ID_RAW]))},
        {"tokenizer_sha256", json_str(hex32(idx.h.id[ID_TOKENIZER]))},
        {"tier1_manifest_sha256", json_str(hex32(idx.h.id[ID_TIER1_MANIFEST]))},
        {"logical_members_bytes", json_num(logical_bytes)},
        {"members", members},
    });
    string s = json_canon(j);
    if (args.size() >= 3 && args[1] == "--json") write_bytes(args[2], s.data(), s.size());
    std::cout << "XSTK2_INSPECT file_bytes=" << total_file << " docs=" << idx.h.doc_count
              << " tokens=" << idx.h.token_count << " symbols=" << idx.h.symbol_count
              << " ranges=" << idx.h.execution_range_count << " codec=" << idx.h.global_suffix_codec_id
              << " logical_sha256=" << hex32(idx.h.id[ID_LOGICAL_INDEX])
              << " logical_members_bytes=" << logical_bytes << "\n";
    return 0;
}

static int cmd_extract_members(const vector<string>& args) {
    need(args.size() >= 2, "usage: extract-members IN.xstk2 OUT_DIR");
    Xstk2Index idx;
    idx.load(args[0]);
    std::filesystem::create_directories(args[1]);
    for (const auto& m : idx.members) {
        string name = args[1] + "/" + std::to_string(m.id) + "_" + std::to_string(m.codec) + ".bin";
        write_vec(name, m.bytes);
    }
    std::vector<u8> header_bytes;
    put_header(header_bytes, idx.h);
    write_vec(args[1] + "/header.bin", header_bytes);
    std::cout << "XSTK2_EXTRACT_MEMBERS count=" << idx.members.size() << "\n";
    return 0;
}

static int cmd_rewrite(const vector<string>& args) {
    need(args.size() >= 2, "usage: rewrite-xstk2 IN.xstk2 OUT.xstk2");
    Xstk2Index idx;
    idx.load(args[0]);
    vector<u8> out;
    repack_container(idx.h, idx.members, out);
    write_vec(args[1], out);
    std::cout << "XSTK2_REWRITE bytes=" << out.size() << " logical_sha256=" << hex32(idx.h.id[ID_LOGICAL_INDEX]) << "\n";
    return 0;
}

static int cmd_validate_samples(const vector<string>& args) {
    need(args.size() >= 2, "usage: validate-samples IN.xstk2 OUT.json");
    Xstk2Index idx;
    idx.load(args[0]);
    u64 bad = idx.validate_all_sa_samples();
    Json j = json_obj({
        {"schema", json_str("sxgc-xstk2-sa-sample-validation-w103-v1")},
        {"symbol_count", json_num(idx.h.symbol_count)},
        {"sample_count", json_num(idx.samples.size())},
        {"full_reconstruction_checked", json_bool(true)},
        {"sa_sample_mismatches", json_num(bad)},
    });
    string s = json_canon(j);
    write_bytes(args[1], s.data(), s.size());
    std::cout << "XSTK2_VALIDATE_SAMPLES samples=" << idx.samples.size() << " mismatches=" << bad << "\n";
    return bad == 0 ? 0 : 1;
}

// ------------------------------------------------------------------ invalid container fixtures

static void load_raw_container(const string& path, Header& h, vector<Member>& members) {
    auto raw = read_bytes(path);
    need(raw.size() >= HEADER_BYTES, "raw container too short");
    h = parse_header(raw);
    u64 dir_off = h.member_directory_offset;
    for (u32 i = 0; i < h.member_count; ++i) {
        size_t o = static_cast<size_t>(dir_off + static_cast<u64>(i) * MEMBER_ENTRY_BYTES);
        u32 id = get_u32(raw, o), codec = get_u32(raw, o + 4);
        u64 off = get_u64(raw, o + 16), bytes = get_u64(raw, o + 24), count = get_u64(raw, o + 32);
        Member m;
        m.id = id;
        m.codec = codec;
        m.count = count;
        m.bytes.assign(raw.begin() + off, raw.begin() + off + bytes);
        members.push_back(std::move(m));
    }
}

static Member* find_member(vector<Member>& ms, u32 id) {
    for (auto& m : ms) if (m.id == id) return &m;
    return nullptr;
}

static array<u8, 32> flip_hash(const array<u8, 32>& a) {
    auto b = a;
    b[0] ^= 0xff;
    return b;
}

static void set_manifest_bytes(Header& h, vector<Member>& ms, const Json& j) {
    auto* mm = find_member(ms, MEMBER_ID_MANIFEST);
    need(mm != nullptr, "manifest member missing");
    string s = json_canon(j);
    mm->bytes.assign(s.begin(), s.end());
    (void)h;
}

static int cmd_make_invalid(const vector<string>& args) {
    need(args.size() >= 3, "usage: make-invalid SRC.xstk2 OUT.xstk2 KIND");
    string src = args[0], out = args[1], kind = args[2];
    if (kind == "xstk1_magic") {
        vector<u8> b(600, 0);
        std::memcpy(b.data(), MAGIC_XSTK1, 8);
        put_u32(b, 8, 1);
        write_vec(out, b);
        std::cout << "MADE_INVALID kind=" << kind << " expect=" << R_SHARDED_XSTK1 << "\n";
        return 0;
    }
    if (kind == "sxi2_magic") {
        vector<u8> b(600, 0);
        std::memcpy(b.data(), "SXI2", 4);
        put_u32(b, 4, 10);
        write_vec(out, b);
        std::cout << "MADE_INVALID kind=" << kind << " expect=" << R_FORMAT_REFUSED << "\n";
        return 0;
    }
    if (kind == "version3" || kind == "flags1" || kind == "version1" || kind == "header_bytes_bad" ||
        kind == "truncated_head") {
        auto raw = read_bytes(src);
        if (kind == "truncated_head") { raw.resize(100); write_vec(out, raw); std::cout << "MADE_INVALID kind=" << kind << " expect=" << R_TRUNCATED << "\n"; return 0; }
        if (kind == "version3") { put_u32(raw, 8, 3); std::cout << "MADE_INVALID kind=" << kind << " expect=" << R_VERSION << "\n"; }
        if (kind == "version1") { put_u32(raw, 8, 1); std::cout << "MADE_INVALID kind=" << kind << " expect=" << R_SHARDED_XSTK1 << "\n"; }
        if (kind == "flags1") { put_u32(raw, 12, 1); std::cout << "MADE_INVALID kind=" << kind << " expect=" << R_VERSION << "\n"; }
        if (kind == "header_bytes_bad") { put_u32(raw, 16, 559); std::cout << "MADE_INVALID kind=" << kind << " expect=" << R_VERSION << "\n"; }
        write_vec(out, raw);
        return 0;
    }
    if (kind == "footer_checksum_bad") {
        auto raw = read_bytes(src);
        size_t foff = raw.size() - FOOTER_BYTES;
        raw[foff + 32] ^= 0xff;
        write_vec(out, raw);
        std::cout << "MADE_INVALID kind=" << kind << " expect=" << R_FOOTER << "\n";
        return 0;
    }
    if (kind == "member_sha_bad") {
        auto raw = read_bytes(src);
        Header h = parse_header(raw);
        u64 off = h.member_directory_offset;
        u64 target_off = 0;
        for (u32 i = 0; i < h.member_count; ++i) {
            size_t o = static_cast<size_t>(off + static_cast<u64>(i) * MEMBER_ENTRY_BYTES);
            if (get_u32(raw, o) == MEMBER_ID_GLOBAL_WAVELET) target_off = get_u64(raw, o + 16);
        }
        need(target_off != 0, "no wavelet member");
        raw[target_off + 200] ^= 0xff;
        write_vec(out, raw);
        std::cout << "MADE_INVALID kind=" << kind << " expect=" << R_MEMBER_SHA << "\n";
        return 0;
    }
    Header h;
    vector<Member> ms;
    load_raw_container(src, h, ms);
    auto raw = read_bytes(src);
    std::string expect;
    if (kind == "legacy_member_id16") {
        auto* m4 = find_member(ms, MEMBER_ID_EXEC_RANGE_DIR);
        if (m4) m4->id = 16;
        else ms.push_back({16, CODEC_EXEC_RANGE_DIR, 0, 0, 0, vector<u8>(8, 0)});
        expect = R_SHARD_STRUCTURE;
    } else if (kind == "shard_dir_magic") {
        auto* m4 = find_member(ms, MEMBER_ID_EXEC_RANGE_DIR);
        if (!m4) { ms.push_back({MEMBER_ID_EXEC_RANGE_DIR, CODEC_EXEC_RANGE_DIR, 0, 0, 0, vector<u8>(88, 0)}); m4 = &ms.back(); }
        if (m4->bytes.size() < 8) m4->bytes.resize(8, 0);
        std::memcpy(m4->bytes.data(), "XSHD1\0\0", 7);
        expect = R_SHARD_STRUCTURE;
    } else if (kind == "unknown_member6") {
        ms.push_back({6, 99, 0, 0, 0, vector<u8>{1, 2, 3, 4, 5, 6, 7, 8}});
        expect = R_UNSUPPORTED_MEMBER;
    } else if (kind == "codec2") {
        h.global_suffix_codec_id = 2;
        h.orientation_id = 2;
        expect = R_UNSUPPORTED_MEMBER;
    } else if (kind == "term_count2") {
        h.global_terminator_count = 2;
        expect = R_TERM_POLICY;
    } else if (kind == "sep_count_bad") {
        h.separator_count = h.doc_count - 1;
        expect = R_SEP_POLICY;
    } else if (kind == "symbol_count_bad") {
        h.symbol_count += 1;
        expect = R_GLOBAL_TABLE;
    } else if (kind == "docs_tiling_bad") {
        auto* m2 = find_member(ms, MEMBER_ID_DOCS);
        need(m2 != nullptr && m2->bytes.size() >= 48, "docs member");
        u32 cnt = get_u32(m2->bytes, 32 + 8);
        put_u32(m2->bytes, 32 + 8, cnt + 1);
        h.id[ID_DOCS] = sha256_vec(m2->bytes);
        expect = R_GLOBAL_TABLE;
    } else if (kind == "token_starts_bad") {
        auto* m3 = find_member(ms, MEMBER_ID_TOKEN_STARTS);
        need(m3 != nullptr && m3->bytes.size() >= 48, "token_starts member");
        u64 vs = get_u64(m3->bytes, 32 + 8);
        put_u64(m3->bytes, 32 + 8, vs + 1);
        expect = R_GLOBAL_TABLE;
    } else if (kind == "range_dir_bad") {
        auto* m4 = find_member(ms, MEMBER_ID_EXEC_RANGE_DIR);
        need(m4 != nullptr && m4->bytes.size() >= 32 + 88, "exec_range_dir member");
        put_u64(m4->bytes, 32 + 40, 1); // reserved0 nonzero
        expect = R_RANGE_DIR;
    } else if (kind == "sa_sample_bad") {
        auto* m34 = find_member(ms, MEMBER_ID_GLOBAL_SA_SAMPLES);
        need(m34 != nullptr && m34->bytes.size() >= 40, "SA member");
        put_u64(m34->bytes, 32, h.symbol_count + 5); // first sample out of range
        expect = R_SA_SAMPLE;
    } else if (kind == "c_table_bad") {
        auto* m32 = find_member(ms, MEMBER_ID_GLOBAL_C_TABLE);
        need(m32 != nullptr && m32->bytes.size() >= 24 + 8 * 200, "C member");
        u64 v = get_u64(m32->bytes, 24 + 8 * 100);
        put_u64(m32->bytes, 24 + 8 * 100, v + 1);
        expect = R_C_TABLE;
    } else if (kind == "wavelet_bad") {
        auto* m33 = find_member(ms, MEMBER_ID_GLOBAL_WAVELET);
        need(m33 != nullptr && m33->bytes.size() >= 168, "wavelet member");
        u64 z = get_u64(m33->bytes, 32);
        put_u64(m33->bytes, 32, z + 1);
        expect = R_WAVELET;
    } else if (kind == "manifest_identity_bad" || kind == "manifest_shard_field" ||
               kind == "logical_digest_bad") {
        auto* mm = find_member(ms, MEMBER_ID_MANIFEST);
        need(mm != nullptr, "manifest");
        string text(mm->bytes.begin(), mm->bytes.end());
        Json j = JsonParser(text).parse();
        if (kind == "manifest_identity_bad") {
            auto* ids = j.get_mut("identity_hashes");
            need(ids && ids->is_obj(), "manifest identity");
            ids->obj["tokenizer_sha256"] = json_str(hex32(flip_hash(h.id[ID_TOKENIZER])));
            expect = R_IDENTITY;
        } else if (kind == "manifest_shard_field") {
            j.obj["shard_count"] = json_num(1);
            expect = R_SHARD_STRUCTURE;
        } else {
            auto flipped = flip_hash(h.id[ID_LOGICAL_INDEX]);
            h.id[ID_LOGICAL_INDEX] = flipped;
            j.obj["logical_index_sha256"] = json_str(hex32(flipped));
            auto* ids = j.get_mut("identity_hashes");
            need(ids && ids->is_obj(), "manifest identity");
            ids->obj["logical_index_sha256"] = json_str(hex32(flipped));
            expect = R_LOGICAL_DIGEST;
        }
        set_manifest_bytes(h, ms, j);
    } else if (kind == "span_short_bad") {
        auto* m5 = find_member(ms, MEMBER_ID_SPAN_BINDING);
        need(m5 != nullptr && m5->bytes.size() >= 248, "span_binding member");
        m5->bytes.resize(216);
        expect = R_UNSUPPORTED_MEMBER;
    } else {
        refuse(R_UNSUPPORTED_MEMBER, "unknown invalid kind " + kind);
    }
    vector<u8> outb;
    repack_container(h, ms, outb);
    write_vec(out, outb);
    std::cout << "MADE_INVALID kind=" << kind << " expect=" << expect << "\n";
    return 0;
}

// ------------------------------------------------------------------ self-test / main

static int cmd_self_test() {
    auto h = sha256_str("abc");
    need(hex32(h) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", "sha256 vector");
    // JSON parse/canonical roundtrip.
    Json j = JsonParser("{\"b\":[1,2,{\"x\":\"y\"}],\"a\":true} ").parse();
    need(json_canon(j) == "{\"a\":true,\"b\":[1,2,{\"x\":\"y\"}]}", "json canonicalization");
    // Wavelet roundtrip against raw sequence for deterministic random cases.
    u64 state = 0x9E3779B997E42495ULL;
    auto lcg = [&]() { state = state * 6364136223846793005ULL + 1442695040888963407ULL; return static_cast<u32>(state >> 33); };
    for (int trial = 0; trial < 6; ++trial) {
        size_t n = 50 + (lcg() % 3000);
        vector<u32> bwt(n);
        for (auto& v : bwt) v = lcg() % ALPHABET;
        for (u64 k : {0ULL, 1ULL, 7ULL, 64ULL, 513ULL}) {
            vector<std::pair<u64, u64>> ranges;
            if (k == 0 || k >= n) ranges.push_back({0, n});
            else for (u64 lo = 0; lo < n; lo += k) ranges.push_back({lo, std::min<u64>(n, lo + k)});
            vector<array<u8, 32>> cd;
            u64 chunks = 0;
            WaveletGlobal w = WaveletGlobal::build(bwt, ranges, cd, chunks);
            u64 bad = 0, checks = 0;
            need(w.validate_invariants(bad, checks) && bad == 0, "self-test wavelet invariants");
            auto rebuilt = WaveletGlobal::from_member(w.to_member());
            auto hb = w.histogram(0, n, nullptr);
            std::map<u32, u64> want;
            for (u32 v : bwt) want[v]++;
            need(hb == want, "self-test wavelet histogram mismatch");
            for (u64 i = 0; i < n; i += std::max<u64>(1, n / 17)) {
                need(rebuilt.access(i, nullptr) == bwt[i], "self-test wavelet access mismatch");
            }
        }
    }
    std::cout << "XSTK2_SELF_TEST PASS\n";
    return 0;
}

int main(int argc, char** argv) try {
    need(argc >= 2, "usage: xstk2_container_lab <mode> ...");
    string mode = argv[1];
    vector<string> args;
    for (int i = 2; i < argc; ++i) args.push_back(argv[i]);
    if (mode == "self-test") return cmd_self_test();
    if (mode == "build-xstk2") return cmd_build(args);
    if (mode == "inspect-xstk2") return cmd_inspect(args);
    if (mode == "extract-members") return cmd_extract_members(args);
    if (mode == "rewrite-xstk2") return cmd_rewrite(args);
    if (mode == "validate-samples") return cmd_validate_samples(args);
    if (mode == "query-xstk2") return cmd_query(args);
    if (mode == "query-oracle") return cmd_query_oracle(args);
    if (mode == "make-invalid") return cmd_make_invalid(args);
    refuse(R_UNSUPPORTED_MEMBER, "unknown mode " + mode);
} catch (const std::exception& e) {
    std::cerr << e.what() << "\n";
    return 1;
}
