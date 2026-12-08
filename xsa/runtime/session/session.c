/* One serialized owner. No static mutable state and no private copy of the
 * stream after seed. Rope projections partition the alphabet, NOT the text. */
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "rope.h"
#include "libsais.h"

enum { MAX_TEXT = 4*1024*1024, GROUPS = (256+4)/5,
       LEAF = 1024, SEED_FILL = 960, DIR = MAX_TEXT/(LEAF/2)+8 };
#include "rows.h"

typedef struct {
    rope_t *group[GROUPS];
    int n, primary, c[256]; /* implicit END; c[] excludes END */
    RowSA rows;
} Session;

uint32_t xsa_session_capacity(void) { return MAX_TEXT; }

static int project(int ch, int group) {
    return ch/5 == group ? 1 + ch%5 : 0;
}

static rope_t *new_rope(void) {
    return rope_init(ROPE_DEF_MAX_NODES, ROPE_DEF_BLOCK_LEN);
}

Session *xsa_session_open(const uint8_t *text, uint32_t len) {
    assert(len <= MAX_TEXT);
    Session *s = calloc(1, sizeof(*s));
    assert(s);
    int n = s->n = (int)len;
    uint8_t *rev = NULL, *bwt = NULL;
    int32_t *sa = NULL, freq[256] = {0};
    if (n) {
        rev = malloc(n); bwt = malloc(n); sa = malloc(n * sizeof(*sa));
        assert(rev && bwt && sa);
        for (int j = 0; j < n; ++j) rev[j] = text[n-1-j];
        if (libsais(rev, sa, n, 0, freq) != 0) abort();
    }
    /* One SA pass seeds both the dense row ends and the BWT. The empty
     * suffix sorts first. Omit the virtual END at the primary BWT row. */
    RowSA *d = &s->rows;
    d->rows = n+1;
    int written = 0;
    for (int row = 0; row < d->rows;) {
        RowBlock *b = &d->b[d->nb++];
        b->n = d->rows-row < SEED_FILL ? d->rows-row : SEED_FILL;
        reserve(b, b->n);
        for (int j = 0; j < b->n; ++j, ++row) {
            int suffix = row ? sa[row-1] : n;
            b->end[j] = n-suffix;
            if (suffix) bwt[written++] = rev[suffix-1];
            else s->primary = row;
        }
    }
    assert(written == n);
    free(rev); free(sa);
    directory(d);
    for (int ch=0, sum=0; ch<256; ++ch) {
        s->c[ch]=sum; sum+=freq[ch];
        if (freq[ch] && !s->group[ch/5]) s->group[ch/5]=new_rope();
    }
    for (int g=0; g<GROUPS; ++g) if (s->group[g]) {
        for (int j=0; j<n;) {
            int sym=project(bwt[j],g), end=j+1;
            while (end<n && project(bwt[end],g)==sym) ++end;
            rope_insert_run(s->group[g],j,sym,end-j,NULL);
            j=end;
        }
    }
    free(bwt);
    return s;
}

void xsa_session_append(Session *s, const uint8_t *text, uint32_t len) {
    assert(len <= (unsigned)(MAX_TEXT - s->n));
    for (uint32_t j=0; j<len; ++j) {
        int ch=text[j], target=ch/5;
        if (!s->group[target]) {
            s->group[target]=new_rope();
            if (s->n) rope_insert_run(s->group[target],0,0,s->n,NULL);
        }
        int primary=-1;
        for (int g=0; g<GROUPS; ++g) if (s->group[g]) {
            int64_t rank=rope_insert_run(s->group[g],s->primary,project(ch,g),1,NULL);
            if (g==target) primary=1+s->c[ch]+rank;
        }
        s->primary=primary; ++s->n;
        for (int i=ch+1; i<256; ++i) ++s->c[i];
        insert_row(&s->rows,primary,s->n);
    }
}

static int cmp_pos(const void *a, const void *b) {
    uint32_t x=*(const uint32_t *)a, y=*(const uint32_t *)b;
    return (x>y)-(x<y);
}

/* Return full count. Caller provides at least limit writable uint32_t slots. */
uint32_t xsa_session_query(const Session *s, const uint8_t *q, uint32_t len,
                           uint32_t limit, uint32_t *out) {
    assert(len && limit <= 12);
    int lo=0, hi=s->n+1;
    for (uint32_t i=0; i<len && lo<hi; ++i) {
        int ch=q[i], sym=1+ch%5;
        rope_t *r=s->group[ch/5];
        if (!r) return 0;
        int64_t l[6],h[6];
        rope_rank2a(r,lo-(lo>s->primary),hi-(hi>s->primary),l,h);
        lo=1+s->c[ch]+l[sym]; hi=1+s->c[ch]+h[sym];
    }
    uint32_t count=hi-lo;
    if (!count || !limit) return count;
    uint32_t *p=count>limit ? malloc(count*sizeof(*p)) : out;
    assert(p);
    int off=lo, i=row_block(&s->rows,&off);
    for (uint32_t j=0; j<count; ++j) {
        const RowBlock *b=&s->rows.b[i];
        assert(b->end[off] >= len);
        p[j]=b->end[off++]-len;
        if (off==b->n) { ++i; off=0; }
    }
    if (count>limit) {
        qsort(p,count,sizeof(*p),cmp_pos);
        for (uint32_t j=0; j<limit; ++j)
            out[j]=p[limit==1 ? (count-1)/2 : j*(count-1)/(limit-1)];
        free(p);
    }
    return count;
}

void xsa_session_close(Session *s) {
    fprintf(stderr,"SESSION_CLOSE bytes=%d row_splits=%d row_merges=%d\n",
            s->n,s->rows.splits,s->rows.merges);
    for (int i=0; i<s->rows.nb; ++i) free(s->rows.b[i].end);
    for (int g=0; g<GROUPS; ++g) if (s->group[g]) rope_destroy(s->group[g]);
    free(s);
}
