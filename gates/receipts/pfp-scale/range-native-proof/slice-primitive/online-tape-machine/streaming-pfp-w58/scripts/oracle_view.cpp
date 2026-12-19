// W58 oracle: validate current columns + View grouping and emit the same root
// census / full-key stream as the online lab, using RAW + columns (not vocab)
// for the representative bytes. Receipt-only.
#include <openssl/sha.h>
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <string>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

using U = uint64_t;
struct Load { U d = 0, rows = 0; };
struct Ref { U start, stride, count; };
static_assert(sizeof(Ref) == 24);

static void die(const std::string& s) { std::fprintf(stderr, "oracle_view refused: %s\n", s.c_str()); std::exit(2); }
struct Sha {
    SHA256_CTX c; Sha() { SHA256_Init(&c); }
    void add(const void* p, size_t n) { if (n) SHA256_Update(&c, p, n); }
    std::string hex() { unsigned char d[32]; SHA256_Final(d, &c); static const char* x="0123456789abcdef"; std::string s(64,'0'); for(int i=0;i<32;++i){s[2*i]=x[d[i]>>4];s[2*i+1]=x[d[i]&15];} return s; }
};
static std::string sha_file(const std::string& path) {
    int fd = open(path.c_str(), O_RDONLY | O_CLOEXEC); if (fd < 0) die("open " + path);
    Sha s; std::vector<uint8_t> b(1 << 20); ssize_t z;
    while ((z = read(fd, b.data(), b.size())) > 0) s.add(b.data(), size_t(z));
    close(fd); return s.hex();
}
static double now_s() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
static double cpu_s() { rusage r{}; getrusage(RUSAGE_SELF, &r); return double(r.ru_utime.tv_sec+r.ru_stime.tv_sec)+double(r.ru_utime.tv_usec+r.ru_stime.tv_usec)*1e-6; }
struct Mapped { int fd=-1; const uint8_t* p=nullptr; U n=0; explicit Mapped(const std::string& path){fd=open(path.c_str(),O_RDONLY|O_CLOEXEC);struct stat st{};if(fd<0||fstat(fd,&st)||!S_ISREG(st.st_mode))die("map "+path);n=U(st.st_size);p=static_cast<const uint8_t*>(mmap(nullptr,n,PROT_READ,MAP_PRIVATE,fd,0));if(p==MAP_FAILED)die("mmap "+path);} ~Mapped(){if(p&&p!=MAP_FAILED)munmap(const_cast<uint8_t*>(p),n);if(fd>=0)close(fd);} };
static std::string q(const std::string& s){return "\""+s+"\"";}
static std::string nq(U v){return std::to_string(v);}
static std::string fq(double v){char b[64];std::snprintf(b,sizeof b,"%.6f",v);return b;}
static void write_json(const std::string& path,const std::vector<std::pair<std::string,std::string>>& kv){FILE*f=std::fopen(path.c_str(),"w");if(!f)die("json");std::fprintf(f,"{\n");for(size_t i=0;i<kv.size();++i)std::fprintf(f,"  \"%s\": %s%s\n",kv[i].first.c_str(),kv[i].second.c_str(),i+1==kv.size()?"":",");std::fprintf(f,"}\n");std::fclose(f);}

int main(int argc, char** argv) {
    // oracle_view RAW PARSE INVERSE REFS VOCAB TARGET ROOT_OUT DUMP_KEYS STATS
    if (argc != 10) die("usage: oracle_view RAW PARSE INVERSE REFS VOCAB TARGET ROOT_OUT DUMP_KEYS STATS");
    double t0 = now_s(), c0 = cpu_s();
    Mapped raw(argv[1]), parse(argv[2]), inverse(argv[3]), refs(argv[4]), vocab(argv[5]);
    U n = raw.n;
    if (parse.n % 8 || inverse.n != parse.n) die("parse/inverse extent");
    U m = parse.n / 8;
    if (refs.n % 24) die("refs extent");
    U k = refs.n / 24;
    const U* qparse = reinterpret_cast<const U*>(parse.p);
    const U* qinv = reinterpret_cast<const U*>(inverse.p);
    const Ref* qrefs = reinterpret_cast<const Ref*>(refs.p);
    if (vocab.n < 16) die("vocab short");
    const U* voffs = reinterpret_cast<const U*>(vocab.p);
    if (voffs[0] != 8 * (k + 1) || voffs[k] != vocab.n) die("vocab extent");

    // View grouping: cumulative frequencies give contiguous rank intervals.
    std::vector<U> head(k + 1, 0);
    U sum = 0;
    for (U id = 0; id < k; ++id) {
        if (!qrefs[id].count) die("zero count");
        head[id] = 1 + sum;
        sum += qrefs[id].count;
    }
    if (sum != m) die("frequency sum != m");
    head[k] = 1 + m;
    // Validate parse/inverse permutation + interval membership, and successor-rank
    // strictly increasing inside each type group (the PFP ordering invariant).
    std::vector<U> succ_by_rank(m, 0);
    std::vector<uint8_t> seen((m + 7) / 8, 0);
    for (U j = 0; j < m; ++j) {
        U id = qparse[j], r = qinv[j];
        if (id >= k || r < 1 || r > m) die("parse/inverse range");
        if (head[id] > r || r >= head[id + 1]) die("rank outside lexical group interval");
        U bit = r - 1;
        if (seen[bit >> 3] & (uint8_t(1) << (bit & 7))) die("duplicate inverse rank");
        seen[bit >> 3] |= uint8_t(1) << (bit & 7);
        succ_by_rank[bit] = (j + 1 < m) ? qinv[j + 1] : 0;
    }
    U order_checks = 0;
    for (U id = 0; id < k; ++id) {
        for (U r = head[id] - 1; r + 1 < head[id + 1] - 1; ++r) {
            if (!(succ_by_rank[r] < succ_by_rank[r + 1])) die("successor rank order violation in type group");
            ++order_checks;
        }
    }
    seen.clear(); seen.shrink_to_fit();
    // Representative enumeration from RAW (View heads): one per lexical type,
    // weight = count, head = interval start; compare vocab payload to raw.
    std::vector<Load> roots(256 * 257);
    Sha digest; FILE* df = nullptr;
    if (std::string(argv[8]) != "-") { df = std::fopen(argv[8], "wb"); if (!df) die("dump"); }
    U U_off = 0, mass = 0, term_types = 0, vocab_bytes_compared = 0;
    U prefix = 0;
    for (U id = 0; id < k; ++id) {
        const Ref& r = qrefs[id];
        if (r.start + r.stride > n) die("ref outside raw");
        bool term = r.start + r.stride == n;
        U wordlen = r.stride + (term ? 0 : 8);
        if (r.start + wordlen > n) die("word outside raw");
        if (voffs[id + 1] - voffs[id] != wordlen) die("vocab width vs ref");
        if (std::memcmp(raw.p + r.start, vocab.p + voffs[id], wordlen) != 0) die("vocab bytes differ from raw representative");
        vocab_bytes_compared += wordlen;
        U h = 1 + prefix; prefix += r.count;
        if (term) ++term_types;
        const uint8_t* word = raw.p + r.start;
        for (U off = 0; off < r.stride; ++off) {
            unsigned d1 = word[off];
            unsigned d2 = (off + 1 < wordlen) ? 1u + word[off + 1] : 0u;
            Load& z = roots[d1 * 257 + d2];
            ++z.d; z.rows += r.count;
            ++U_off; mass += r.count;
            U hdr[4] = {r.count, h, id, off};
            uint32_t rem = uint32_t(wordlen - off);
            digest.add(hdr, 32); digest.add(&rem, 4); digest.add(word + off, rem);
            if (df && (fwrite(hdr, 8, 4, df) != 4 || fwrite(&rem, 4, 1, df) != 1 || fwrite(word + off, 1, rem, df) != rem)) die("dump");
        }
    }
    if (df) std::fclose(df);
    if (term_types != 1) die("terminal type count");
    FILE* hf = std::fopen(argv[7], "wb");
    if (!hf || fwrite(roots.data(), sizeof(Load), roots.size(), hf) != roots.size()) die("root hist out");
    std::fclose(hf);
    U nonempty = 0, max_d = 0, max_rows = 0;
    for (const auto& z : roots) if (z.d) { ++nonempty; max_d = std::max(max_d, z.d); max_rows = std::max(max_rows, z.rows); }
    U target = std::strtoull(argv[6], nullptr, 10);
    U bands = 0, band_d = 0, band_prev = 0;
    for (const auto& z : roots) {
        if (!z.d) continue;
        if (bands == 0 || band_prev > target || z.d > target - band_prev) { ++bands; band_d = 0; band_prev = 0; }
        band_d += z.d; band_prev = band_d;
    }
    auto kv = std::vector<std::pair<std::string, std::string>>{
        {"mode", q("oracle_view")}, {"raw_bytes", nq(n)}, {"occurrences", nq(m)}, {"types", nq(k)},
        {"owned_offsets", nq(U_off)}, {"row_mass", nq(mass)}, {"target", nq(target)},
        {"view_group_intervals_valid", "true"}, {"view_successor_order_checks", nq(order_checks)},
        {"vocab_bytes_compared_to_raw", nq(vocab_bytes_compared)},
        {"root_buckets_nonempty", nq(nonempty)}, {"root_max_d", nq(max_d)}, {"root_max_rows", nq(max_rows)},
        {"root_bands", nq(bands)}, {"key_digest_sha256", q(digest.hex())},
        {"vocab_sha256", q(sha_file(argv[5]))}, {"refs_sha256", q(sha_file(argv[4]))},
        {"parse_sha256", q(sha_file(argv[2]))}, {"inverse_sha256", q(sha_file(argv[3]))},
        {"wall_s", fq(now_s() - t0)}, {"cpu_s", fq(cpu_s() - c0)},
    };
    write_json(argv[9], kv);
    return 0;
}
