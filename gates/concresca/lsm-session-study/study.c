/* Standalone width/cost experiment. Build with run.sh; not an xsa builder. */
#define _POSIX_C_SOURCE 200809L
#include "libsais.h"
#include <assert.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

enum { PAGE = 4096, TAIL = 65536, BASE = 2500000, R = 9, Q = 256 };
static uint8_t *text, *bwt, concat[TAIL];
static int32_t *sa;
static volatile uint64_t sink;

static double us(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC_RAW, &ts)) abort();
    return ts.tv_sec * 1e6 + ts.tv_nsec * .001;
}
static uint32_t random32(uint32_t *s) {
    *s ^= *s << 13; *s ^= *s >> 17; *s ^= *s << 5; return *s;
}
static void generate(uint8_t *t, int n, uint32_t seed, const uint8_t *motif) {
    static const char *const words[][8] = {
        {"The", "My", "Every", "Our", "One", "That", "Another", "Each"},
        {"reader", "pilot", "teacher", "baker", "poet", "keeper", "driver", "visitor"},
        {"recorded", "remembered", "found", "marked", "described", "wanted", "lost", "chose"},
        {"the", "a", "my", "your", "that", "one", "our", "this"},
        {"bright", "red", "quiet", "old", "small", "missing", "shiny", "last"},
        {"key", "line", "chapter", "signal", "letter", "station", "clock", "page"}
    };
    for (int i = 0, j = 0; i < n; j = (j + 1) % 6) {
        const char *word = words[j][random32(&seed) % 8];
        for (; *word && i < n; ) t[i++] = (uint8_t)*word++;
        if (j == 5 && i < n) t[i++] = '.';
        if (i < n) t[i++] = ' ';
    }
    /* A known long hit in every page (including the active page). */
    if (motif) for (int pos = 0; pos + 1280 <= n; pos += PAGE) memcpy(t + pos, motif, 1280);
}
static int transform(const uint8_t *t, int n, int32_t freq[256]) {
    int primary = libsais_bwt(t, bwt, sa, n, 0, freq);
    assert(primary > 0 && primary <= n);
    return primary;
}

typedef struct { uint64_t bits; uint32_t prefix; } RankWord;
typedef struct {
    int n, stride, slot[256];
    uint32_t c[256];
    RankWord *words;
} Block;
static Block build(const uint8_t *t, int n) {
    int32_t freq[256];
    int primary = transform(t, n, freq);
    Block b = { .n = n, .stride = (n + 1) / 64 + 1 };
    int alphabet = 0, sum = 1; /* virtual END sorts before every byte */
    for (int c = 0; c < 256; ++c) {
        b.slot[c] = freq[c] ? alphabet++ : -1;
        b.c[c] = sum; sum += freq[c];
    }
    b.words = calloc((size_t)alphabet * b.stride, sizeof(RankWord)); assert(b.words);
    for (int j = 0; j < n; ++j) {
        /* libsais omits the END symbol at row primary of BWT(text END). */
        int row = j + (j >= primary);
        b.words[b.slot[bwt[j]] * b.stride + row / 64].bits |= UINT64_C(1) << (row % 64);
    }
    for (int c = 0; c < alphabet; ++c) {
        uint32_t count = 0;
        for (int i = 0; i < b.stride; ++i) {
            RankWord *w = &b.words[c * b.stride + i];
            w->prefix = count; count += __builtin_popcountll(w->bits);
        }
    }
    return b;
}
static uint32_t rank_at(const RankWord *w, unsigned pos) {
    RankWord x = w[pos / 64];
    return x.prefix + __builtin_popcountll(x.bits & ((UINT64_C(1) << (pos % 64)) - 1));
}
static unsigned width(const Block *b, const uint8_t *q, int k) {
    unsigned lo = 0, hi = b->n + 1;
    while (k > 0 && lo < hi) {
        uint8_t c = q[--k]; int s = b->slot[c];
        if (s < 0) return 0;
        const RankWord *w = b->words + s * b->stride;
        lo = b->c[c] + rank_at(w, lo); hi = b->c[c] + rank_at(w, hi);
    }
    return hi - lo;
}
static unsigned sum_width(const Block *blocks, int l, const uint8_t *q, int k) {
    unsigned sum = 0;
    for (int i = 0; i < l; ++i) sum += width(&blocks[i], q, k);
    return sum;
}
static unsigned scan(const uint8_t *t, int n, const uint8_t *q, int k) {
    unsigned count = 0;
    for (int i = 0; i + k <= n; ++i) count += t[i] == q[0] && !memcmp(t+i, q, k);
    return count;
}
static int cmp(const void *a, const void *b) {
    return (*(const double *)a > *(const double *)b) - (*(const double *)a < *(const double *)b);
}
static void samples(double v[R]) {
    printf(" trials_us=");
    for (int i=0;i<R;++i) printf("%s%.3f", i ? "," : "", v[i]);
    qsort(v,R,sizeof(*v),cmp); printf(" median_us=%.3f\n", v[R/2]);
}
static void build_costs(void) {
    const int sizes[] = {64, PAGE, 8192, 16384, 32768, TAIL, 262144, BASE, 2621440};
    for (unsigned z=0;z<sizeof(sizes)/sizeof(*sizes);++z) {
        int n=sizes[z], batch=n<1000?128:n<=TAIL?16:1;
        for (int indexed=0;indexed<=1;++indexed) {
            double v[R];
            for (int r=-1;r<R;++r) {
                double start=us();
                for (int j=0;j<batch;++j) {
                    if (indexed) { Block b=build(text,n); sink+=b.words[0].prefix; free(b.words); }
                    else { int32_t f[256]; sink+=transform(text,n,f); }
                }
                if (r>=0) v[r]=(us()-start)/batch;
            }
            printf("build op=%s n=%d batch=%d", indexed?"ranked":"bwt", n,batch); samples(v);
        }
    }
}
static void prepare(const uint8_t *t, int n, int indexed) {
    if (indexed) { Block b=build(t,n); sink+=b.words[0].bits; free(b.words); }
    else { int32_t freq[256]; sink+=transform(t,n,freq); }
}
static void append_costs(const uint8_t *t) {
    for (int mode=0;mode<4;++mode) {
        double v[R];
        for (int r=-1;r<R;++r) {
            double start=us();
            if (mode<=1) { /* binary carries in arrival order */
                for (int end=PAGE;end<=TAIL;end+=PAGE) {
                    prepare(t+end-PAGE,PAGE,mode);
                    for (int n=2*PAGE;end%n==0;n*=2) {
                        memcpy(concat,t+end-n,n/2); memcpy(concat+n/2,t+end-n/2,n/2);
                        prepare(concat,n,mode);
                    }
                }
            } else if (mode==2) { /* full active page build already paid at seal; extra work only */
                for (int n=2*PAGE;n<=TAIL;n+=PAGE) {
                    memcpy(concat,t,n-PAGE); memcpy(concat+n-PAGE,t+n-PAGE,PAGE);
                    prepare(concat,n,1);
                }
            } else { /* average per-token materialization of a growing readable active page */
                for (int n=4;n<=PAGE;n+=4) prepare(t,n,1);
            }
            if (r>=0) v[r]=(us()-start)/(mode==3?PAGE/4:1);
        }
        static const char *const names[]={"binary_bwt", "binary_ranked", "eager_prefix_extra_ranked", "active_ranked_per_token"};
        printf("append op=%s",names[mode]); samples(v);
    }
}
static void check_seams(const uint8_t *t, const Block *whole, const Block *parts, int l) {
    int n=TAIL/l, different=0, crossing=0, positives=0, seam_cases=0;
    uint32_t seed=3191;
    for (int i=0;i<1024;++i) {
        uint8_t c=(uint8_t)i;
        int k=1+(int)(random32(&seed)%1024);
        int pos=random32(&seed)%(TAIL-k+1);
        if (i<256) k=1;
        if (i>=512 && l>1) {
            if (k==1) k=2;
            int cut=(1+(int)(random32(&seed)%(l-1)))*n;
            pos=cut-1-(int)(random32(&seed)%(k-1)); ++seam_cases;
        }
        const uint8_t *q=i<256?&c:t+pos;
        unsigned ref=scan(t,TAIL,q,k), local=0;
        for (int j=0;j<l;++j) {
            unsigned expected=scan(t+j*n,n,q,k);
            assert(width(&parts[j],q,k)==expected); local+=expected;
        }
        assert(width(whole,q,k)==ref && local<=ref);
        different+=(ref!=local); crossing+=ref-local; positives+=(ref>0);
    }
    printf("oracle l=%d contexts=1024 explicit_seam_contexts=%d positive=%d unequal=%d omitted_occurrences=%d\n",
           l,seam_cases,positives,different,crossing);
    assert((l==1 && different==0) || (l>1 && different>=seam_cases));
}
static void tiny_checks(void) {
    const uint8_t *abcd=(const uint8_t *)"abcd", *bc=abcd+1;
    Block halves[]={build(abcd,2),build(abcd+2,2)}, whole=build(abcd,4);
    assert(sum_width(halves,2,bc,2)==0 && width(&whole,bc,2)==1);
    free(halves[0].words); free(halves[1].words); free(whole.words);
    const uint8_t *s=(const uint8_t *)"abaa";
    Block stale=build(s,3), fresh=build(s,4);
    assert(width(&stale,s+3,1)==2 && width(&fresh,s+3,1)==3);
    assert(!width(&stale,s+2,2) && width(&fresh,s+2,2)==1);
    free(stale.words); free(fresh.words);
    puts("witness ab|cd:bc sum=0 whole=1; aba+a:a stale=2 fresh=3; aba+a:aa stale=0 fresh=1");
}
static void bench_queries(const char *shape,const Block *blocks,int l,const uint8_t *t) {
    const int ks[]={1,16,128,512,1024};
    for (int shared=0;shared<=1;++shared) for(unsigned z=0;z<sizeof(ks)/sizeof(*ks);++z) {
        int k=ks[z]; uint32_t seed=1223; const uint8_t *queries[Q];
        for (int i=0;i<Q;++i) queries[i]=t+random32(&seed)%(shared?257:TAIL-k+1);
        double v[R]; uint64_t checksum=0;
        for (int r=-1;r<R;++r) {
            uint64_t batch=0; double start=us();
            for(int i=0;i<Q;++i) batch+=sum_width(blocks,l,queries[i],k);
            double elapsed=us()-start; sink+=batch;
            if(r>=0) { assert(batch==checksum); v[r]=elapsed/Q; } checksum=batch;
        }
        printf("query shape=%s blocks=%d contexts=%s k=%d batch=%d width_sum=%"PRIu64,
               shape,l,shared?"shared":"sampled",k,Q,checksum); samples(v);
    }
}
static void queries(void) {
    const uint8_t *t=text+BASE;
    Block tail=build(t,TAIL), base=build(text,BASE), merged=build(text,BASE+TAIL);
    bench_queries("session_whole",&merged,1,t); free(merged.words);
    for (int l=1;l<=4;l*=2) {
        Block group[5]={base};
        for(int i=0;i<l;++i) group[i+1]=build(t+i*(TAIL/l),TAIL/l);
        check_seams(t,&tail,group+1,l);
        bench_queries("tail_equal",group+1,l,t); bench_queries("session_equal",group,l+1,t);
        for(int i=0;i<l;++i) free(group[i+1].words);
    }
    Block eager[]={base,build(t,TAIL-PAGE),build(t+TAIL-PAGE,PAGE)};
    bench_queries("session_eager",eager,3,t);
    free(eager[1].words); free(eager[2].words); free(base.words); free(tail.words);
}
int main(void) {
    enum { CAP=2621440 }; assert(CAP>=BASE+TAIL);
    text=malloc(CAP); bwt=malloc(CAP); sa=malloc(CAP*sizeof(*sa)); assert(text&&bwt&&sa);
    uint8_t motif[1280]; generate(motif,sizeof(motif),4719,NULL);
    generate(text,BASE,7499,motif); generate(text+BASE,CAP-BASE,1997,motif);
    tiny_checks(); build_costs(); append_costs(text+BASE); queries();
    printf("done sink=%"PRIu64"\n", sink); free(text); free(bwt); free(sa); return 0;
}
