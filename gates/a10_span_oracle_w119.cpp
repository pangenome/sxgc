// W119 independent byte-span oracle over the accepted A10 Tier-1 boundary bitvector.
//
// Gate-only read-only helper (not product code).  Builds a 512-bit block rank
// directory over the read-only boundary bitvector (1 bit per raw corpus byte,
// LSB-first) and answers select1(g) requests for global token indices:
// the exact raw-corpus byte start of token g.  Used to verify product direct
// tokenizer byte spans independently.
//
// Build: g++ -O3 -std=c++20 gates/a10_span_oracle_w119.cpp -o span_oracle

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <vector>

using std::string;
using std::vector;
using u8 = uint8_t;
using u32 = uint32_t;
using u64 = uint64_t;

static void need(bool ok, const string& why) {
    if (!ok) throw std::runtime_error(why);
}
static inline u64 ld64(const u8* p) {
    u64 v;
    std::memcpy(&v, p, 8);
    return v;
}
static inline u64 pc64(u64 x) { return static_cast<u64>(__builtin_popcountll(x)); }

int main(int argc, char** argv) {
    try {
        need(argc >= 4, "usage: span_oracle BITS.bin REQUESTS.txt OUT.txt");
        const string bits_path = argv[1];
        const string req_path = argv[2];
        const string out_path = argv[3];
        int fd = ::open(bits_path.c_str(), O_RDONLY);
        need(fd >= 0, "open bits failed");
        struct stat st {};
        need(::fstat(fd, &st) == 0, "fstat failed");
        const u64 len = static_cast<u64>(st.st_size);
        void* m = ::mmap(nullptr, len, PROT_READ, MAP_SHARED, fd, 0);
        need(m != MAP_FAILED, "mmap bits failed");
        const u8* bits = static_cast<const u8*>(m);
        const u64 nbits = len * 8;
        const u64 BLOCK = 512;
        const u64 nblocks = (nbits + BLOCK - 1) / BLOCK;
        const u64 bytes_per_block = BLOCK / 8;  // 64
        vector<u64> prefix(nblocks + 1, 0);
        u64 run = 0;
        for (u64 b = 0; b < nblocks; ++b) {
            prefix[b] = run;
            const u8* p = bits + b * bytes_per_block;
            u64 ones = 0;
            if ((b + 1) * bytes_per_block <= len) {
                for (u64 w = 0; w < 8; ++w) ones += pc64(ld64(p + 8 * w));
            } else {
                u64 rem_bytes = len - b * bytes_per_block;
                for (u64 j = 0; j < rem_bytes; ++j) ones += pc64(u64(p[j]));
            }
            run += ones;
        }
        prefix[nblocks] = run;
        std::cerr << "[span_oracle] bytes=" << len << " nbits=" << nbits << " blocks=" << nblocks
                  << " ones=" << run << "\n";

        auto select1 = [&](u64 g) -> u64 {
            need(g < run, "requested token g >= boundary ones");
            // locate block with prefix[b] <= g < prefix[b+1]
            u64 lo = 0, hi = nblocks;
            while (lo + 1 < hi) {
                u64 mid = (lo + hi) / 2;
                if (prefix[mid] <= g) lo = mid;
                else hi = mid;
            }
            u64 b = lo;
            need(prefix[b] <= g && (b + 1 >= nblocks || g < prefix[b + 1]), "block search failed");
            u64 remaining = g - prefix[b];
            const u8* p = bits + b * bytes_per_block;
            u64 rem_bytes = std::min<u64>(bytes_per_block, len - b * bytes_per_block);
            for (u64 byte = 0; byte < rem_bytes; ++byte) {
                u32 v = p[byte];
                u64 c = pc64(v);
                if (remaining < c) {
                    // find remaining-th set bit in this byte
                    for (u32 bit = 0; bit < 8; ++bit) {
                        if (v & (1u << bit)) {
                            if (remaining == 0) return b * BLOCK + byte * 8 + bit;
                            --remaining;
                        }
                    }
                    need(false, "select1 bit scan failed");
                }
                remaining -= c;
            }
            need(false, "select1 exhausted block");
            return 0;
        };

        std::ifstream in(req_path);
        need(bool(in), "cannot open requests");
        std::ofstream out(out_path);
        need(bool(out), "cannot create output");
        u64 g;
        u64 count = 0;
        while (in >> g) {
            u64 pos = select1(g);
            need((bits[pos >> 3] >> (pos & 7)) & 1u, "select1 returned non-boundary bit");
            out << pos << "\n";
            ++count;
        }
        std::cerr << "[span_oracle] answered " << count << " select1 requests\n";
        ::munmap(m, len);
        ::close(fd);
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "SPAN ORACLE FAILED: " << e.what() << "\n";
        return 1;
    }
}
