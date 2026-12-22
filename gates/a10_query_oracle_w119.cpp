// W119 exact direct-scan query oracle over the accepted A10 Tier-1 token stream.
//
// Gate-only independent oracle (not product code; read-only inputs).  Streams
// the accepted 17-bit content-token stream document by document (using the
// accepted per-document u32 token counts) and computes for every predeclared
// pattern:
//   * exact support, content_support, sep_count and next-symbol histogram
//     (content next token or SEP at document end; no TERM);
//   * exact token-level occurrence coordinates for patterns with support <=
//     max_occ (document order): doc_id, token_index_local, token_global_index,
//     next_symbol, end_is_doc_end.
//
// The scan is parallel over document chunks; each thread reads the read-only
// mmap token stream at its chunk's exact bit offset.  No index/container/Tier2
// data is read here.
//
// Build: g++ -O3 -std=c++20 gates/a10_query_oracle_w119.cpp -pthread -o oracle

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <map>
#include <mutex>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/mman.h>
#include <sys/stat.h>
#include <thread>
#include <unistd.h>
#include <unordered_map>
#include <vector>

using std::string;
using std::vector;
using u8 = uint8_t;
using u32 = uint32_t;
using u64 = uint64_t;

static constexpr u32 CONTENT_MAX = 100277;
static constexpr u32 SEP = 100278;
static constexpr u32 ALPHABET = 100280;

static void need(bool ok, const string& why) {
    if (!ok) throw std::runtime_error(why);
}
static double now_s() {
    using namespace std::chrono;
    return duration_cast<duration<double>>(steady_clock::now().time_since_epoch()).count();
}
static u64 proc_status_kb(const char* key) {
    std::ifstream f("/proc/self/status");
    string line;
    size_t klen = std::strlen(key);
    while (std::getline(f, line)) {
        if (line.compare(0, klen, key) == 0) {
            const char* p = line.c_str() + klen;
            while (*p == ' ' || *p == '\t') ++p;
            return std::strtoull(p, nullptr, 10);
        }
    }
    return 0;
}

struct Mapped {
    int fd = -1;
    u8* p = nullptr;
    size_t len = 0;
    explicit Mapped(const string& path) {
        fd = ::open(path.c_str(), O_RDONLY);
        need(fd >= 0, "open failed: " + path);
        struct stat st {};
        need(::fstat(fd, &st) == 0, "fstat failed");
        len = static_cast<size_t>(st.st_size);
        if (len > 0) {
            void* m = ::mmap(nullptr, len, PROT_READ, MAP_SHARED, fd, 0);
            need(m != MAP_FAILED, "mmap failed: " + path);
            p = static_cast<u8*>(m);
        }
    }
    ~Mapped() {
        if (p && len) ::munmap(p, len);
        if (fd >= 0) ::close(fd);
    }
    Mapped(const Mapped&) = delete;
    Mapped& operator=(const Mapped&) = delete;
};

static inline u32 ld32(const u8* p) {
    u32 v;
    std::memcpy(&v, p, 4);
    return v;
}
static inline u32 read17(const u8* base, u64 len, u64 bitpos) {
    u64 byte = bitpos >> 3;
    u32 off = static_cast<u32>(bitpos & 7);
    u64 acc = 0;
    if (byte + 8 <= len) {
        std::memcpy(&acc, base + byte, 8);
    } else {
        u32 nb = static_cast<u32>(std::min<u64>(8, len - byte));
        for (u32 i = 0; i < nb; ++i) acc |= u64(base[byte + i]) << (8 * i);
    }
    return static_cast<u32>((acc >> off) & 0x1FFFFu);
}

struct Node {
    std::unordered_map<u32, int> child;
    int pat_id = -1;
};

struct Occ {
    u64 doc_id;
    u64 token_index_local;
    u64 token_global_index;
    u32 next_symbol;
    bool end_is_doc_end;
};

struct ThreadResult {
    vector<u64> support;
    vector<std::map<u32, u64>> hist;
    vector<vector<Occ>> occ;
    vector<u8> occ_overflow;
};

static int cmd_scan(const vector<string>& args) {
    need(args.size() >= 8,
         "usage: scan STREAM17 COUNTS DOCS PATTERNS MAX_OCC THREADS OUT.jsonl [--max-occ-cap N]");
    const string stream_path = args[1];
    const string counts_path = args[2];
    const u64 doc_count = std::stoull(args[3]);
    const string pat_path = args[4];
    const u64 max_occ = std::stoull(args[5]);
    const int threads = std::stoi(args[6]);
    const string out_path = args[7];
    need(threads >= 1 && threads <= 256, "threads 1..256");
    const double t_all = now_s();

    Mapped sm(stream_path);
    Mapped cm(counts_path);
    need(cm.len == doc_count * 4, "token_counts size mismatch");
    const u8* counts = cm.p;
    vector<u64> pref(doc_count + 1, 0);
    for (u64 d = 0; d < doc_count; ++d) pref[d + 1] = pref[d] + ld32(counts + 4 * d);
    const u64 token_count = pref[doc_count];
    std::cerr << "[oracle] docs=" << doc_count << " tokens=" << token_count << " stream_bytes=" << sm.len
              << " threads=" << threads << " max_occ=" << max_occ << "\n";

    vector<vector<u32>> patterns;
    {
        std::ifstream f(pat_path);
        need(bool(f), "cannot open patterns " + pat_path);
        string line;
        while (std::getline(f, line)) {
            std::istringstream ss(line);
            vector<u32> p;
            u64 v;
            while (ss >> v) {
                need(v <= CONTENT_MAX, "pattern token outside content range");
                p.push_back(static_cast<u32>(v));
            }
            if (!p.empty()) patterns.push_back(p);
        }
    }
    const size_t P = patterns.size();
    need(P > 0 && P <= 4096, "pattern count 1..4096");
    vector<Node> trie(1);
    vector<int32_t> root_child(ALPHABET, -1);
    for (size_t pi = 0; pi < P; ++pi) {
        int node = 0;
        for (size_t j = 0; j < patterns[pi].size(); ++j) {
            u32 t = patterns[pi][j];
            if (j == 0) {
                if (root_child[t] == -1) {
                    int nn = static_cast<int>(trie.size());
                    trie.push_back(Node{});
                    root_child[t] = nn;
                }
                node = root_child[t];
            } else {
                auto it = trie[node].child.find(t);
                if (it == trie[node].child.end()) {
                    int nn = static_cast<int>(trie.size());
                    trie.push_back(Node{});
                    trie[node].child[t] = nn;
                    node = nn;
                } else {
                    node = it->second;
                }
            }
        }
        need(trie[node].pat_id == -1, "duplicate pattern in input");
        trie[node].pat_id = static_cast<int>(pi);
    }
    const size_t maxlen = [&]() {
        size_t m = 0;
        for (auto& p : patterns) m = std::max(m, p.size());
        return m;
    }();

    vector<ThreadResult> trs(threads);
    for (int t = 0; t < threads; ++t) {
        trs[t].support.assign(P, 0);
        trs[t].hist.resize(P);
        trs[t].occ.resize(P);
        trs[t].occ_overflow.assign(P, 0);
    }
    std::atomic<u64> next_doc{0};
    const u64 chunk_docs = 1024;
    auto worker = [&](int tid) {
        ThreadResult& tr = trs[tid];
        vector<u32> doc;
        while (true) {
            u64 d0 = next_doc.fetch_add(chunk_docs);
            if (d0 >= doc_count) break;
            u64 d1 = std::min(doc_count, d0 + chunk_docs);
            for (u64 d = d0; d < d1; ++d) {
                u64 cnt = ld32(counts + 4 * d);
                doc.resize(cnt);
                u64 bp = pref[d] * 17;
                for (u64 i = 0; i < cnt; ++i) {
                    doc[i] = read17(sm.p, sm.len, bp + i * 17);
                    need(doc[i] <= CONTENT_MAX, "non-content token in stream");
                }
                for (u64 i = 0; i < cnt; ++i) {
                    int node = root_child[doc[i]];
                    if (node < 0) continue;
                    u64 lim = std::min<u64>(maxlen, cnt - i);
                    for (u64 j = 0; j < lim; ++j) {
                        if (j > 0) {
                            auto it = trie[node].child.find(doc[i + j]);
                            if (it == trie[node].child.end()) break;
                            node = it->second;
                        }
                        int pid = trie[node].pat_id;
                        if (pid >= 0) {
                            u64 pidx = static_cast<u64>(pid);
                            tr.support[pidx]++;
                            bool end = (i + j + 1 == cnt);
                            u32 nxt = end ? SEP : doc[i + j + 1];
                            tr.hist[pidx][nxt]++;
                            if (tr.occ[pidx].size() < max_occ) {
                                tr.occ[pidx].push_back(Occ{
                                    d, i, pref[d] + i, nxt, end,
                                });
                            } else {
                                tr.occ_overflow[pidx] = 1;
                            }
                        }
                    }
                }
            }
        }
    };
    {
        vector<std::thread> pool;
        for (int t = 0; t < threads; ++t) pool.emplace_back(worker, t);
        for (auto& th : pool) th.join();
    }
    // Merge
    vector<u64> support(P, 0);
    vector<std::map<u32, u64>> hist(P);
    vector<vector<Occ>> occs(P);
    vector<u8> occ_complete(P, 1);
    for (size_t pi = 0; pi < P; ++pi) {
        u64 tot = 0;
        for (int t = 0; t < threads; ++t) {
            tot += trs[t].support[pi];
            for (auto& [sym, cnt] : trs[t].hist[pi]) hist[pi][sym] += cnt;
            if (trs[t].occ_overflow[pi]) occ_complete[pi] = 0;
        }
        support[pi] = tot;
        if (tot > max_occ) {
            occ_complete[pi] = 0;
        } else {
            for (int t = 0; t < threads; ++t) {
                occs[pi].insert(occs[pi].end(), trs[t].occ[pi].begin(), trs[t].occ[pi].end());
            }
            if (occs[pi].size() != tot) occ_complete[pi] = 0;
        }
        // Keep occurrences only when complete and bounded by max_occ.
        if (!occ_complete[pi]) occs[pi].clear();
    }
    // Output JSONL (one object per pattern) with canonical ordering of histogram.
    std::ofstream out(out_path);
    need(bool(out), "cannot create " + out_path);
    for (size_t pi = 0; pi < P; ++pi) {
        u64 sep_cnt = 0;
        auto it = hist[pi].find(SEP);
        if (it != hist[pi].end()) sep_cnt = it->second;
        u64 content_support = support[pi] - sep_cnt;
        out << "{\"pattern\":[";
        for (size_t i = 0; i < patterns[pi].size(); ++i) {
            if (i) out << ",";
            out << patterns[pi][i];
        }
        out << "],\"support\":" << support[pi] << ",\"content_support\":" << content_support
            << ",\"sep_count\":" << sep_cnt << ",\"next_symbol_histogram\":[";
        bool first = true;
        for (auto& [sym, cnt] : hist[pi]) {
            if (!first) out << ",";
            first = false;
            out << "[" << sym << "," << cnt << "]";
        }
        out << "],\"occurrences_complete\":" << (occ_complete[pi] ? "true" : "false")
            << ",\"occurrences\":[";
        for (size_t i = 0; i < occs[pi].size(); ++i) {
            if (i) out << ",";
            const auto& o = occs[pi][i];
            out << "[" << o.doc_id << "," << o.token_index_local << "," << o.token_global_index << ","
                << o.next_symbol << "," << (o.end_is_doc_end ? 1 : 0) << "]";
        }
        out << "]}\n";
    }
    std::cerr << "[oracle] done wall=" << (now_s() - t_all) << "s peak_rss_kb=" << proc_status_kb("VmHWM:") << "\n";
    return 0;
}

int main(int argc, char** argv) {
    try {
        if (argc < 2) {
            std::cerr << "usage: oracle scan ...\n";
            return 2;
        }
        string mode = argv[1];
        vector<string> args;
        args.emplace_back(mode);
        for (int i = 2; i < argc; ++i) args.emplace_back(argv[i]);
        if (mode == "scan") return cmd_scan(args);
        std::cerr << "unknown mode " << mode << "\n";
        return 2;
    } catch (const std::exception& e) {
        std::cerr << "ORACLE FAILED: " << e.what() << "\n";
        return 1;
    }
}
