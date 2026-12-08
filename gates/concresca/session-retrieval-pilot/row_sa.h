/* Dense samples in the ONE reverse BWT's row order. Each value is a
 * forward exclusive end, independent of subsequent prepends to reverse(T).
 * Pilot bounds (N, one owner); no independent text-partition indexes. */
enum { LEAF = 1024, SEED_FILL = 960, DIR = N/(LEAF/2)+8, LIMIT = 12 };
typedef struct { uint32_t *end; int n, cap; } RowBlock;
typedef struct {
    RowBlock b[DIR];
    int bit[DIR+1], nb, rows, splits, merges;
} RowSA;
typedef struct { Interval interval; int count, got; uint32_t pos[LIMIT]; } Located;

static void reserve(RowBlock *b, int n) {
    if (n <= b->cap) return;
    b->cap = (n+31)/32*32;
    b->end = realloc(b->end, sizeof(*b->end)*b->cap); assert(b->end);
}
static void row_add(RowSA *d,int i,int n) {
    for (++i;i<=d->nb;i+=i&-i) d->bit[i]+=n;
}
static void directory(RowSA *d) {
    /* Linear Fenwick build after a change to the leaf sequence. */
    memset(d->bit,0,(d->nb+1)*sizeof(int));
    for (int i=1;i<=d->nb;++i) {
        d->bit[i]+=d->b[i-1].n;
        int p=i+(i&-i); if(p<=d->nb) d->bit[p]+=d->bit[i];
    }
}
static int row_block(const RowSA *d,int *row) {
    assert(*row>=0 && *row<d->rows);
    int i=0;
    for (int step=1<<(31-__builtin_clz((unsigned)d->nb));step;step>>=1) {
        int p=i+step;
        if(p<=d->nb && d->bit[p]<=*row) { i=p; *row-=d->bit[p]; }
    }
    assert(i<d->nb && *row<d->b[i].n); return i;
}
static RowSA *seed_rows(const uint8_t *t, int n) {
    RowSA *d=calloc(1,sizeof(*d)); assert(d);
    assert(n>=0 && n<=N);
    if(n>0) {
        uint8_t *rev=malloc(n); assert(rev);
        for(int j=0;j<n;++j) rev[j]=t[n-1-j];
        assert(libsais(rev,sa,n,0,NULL)==0); free(rev);
    }
    d->rows=n+1;
    for (int i=0;i<d->rows;) {
        assert(d->nb<DIR); RowBlock *b=&d->b[d->nb++];
        b->n=d->rows-i<SEED_FILL?d->rows-i:SEED_FILL; reserve(b,b->n);
        for(int j=0;j<b->n;++j,++i) b->end[j]=i?(uint32_t)(n-sa[i-1]):0;
    }
    directory(d); return d;
}
static void free_rows(RowSA *d) {
    for(int i=0;i<d->nb;++i) free(d->b[i].end);
    free(d);
}
static Located locate(const Session *s,const RowSA *d,const uint8_t *q,int k) {
    assert(k>0 && d->rows==s->n+1);
    Located a={.interval=search(s,q,k)};
    a.count=a.interval.hi-a.interval.lo; a.got=a.count<LIMIT?a.count:LIMIT;
    if(a.got) {
        int off=a.interval.lo, i=row_block(d,&off);
        for(int j=0;j<a.got;++j) {
            uint32_t end=d->b[i].end[off++]; assert(end>=(unsigned)k && end<=(unsigned)s->n);
            a.pos[j]=end-k;
            if(off==d->b[i].n) { ++i; off=0; }
        }
    }
    return a;
}
/* Concatenate adjacent samples in row order; never recompute or renumber an
 * old text offset. The optional observer runs only in the identity test. */
typedef void (*MergeProbe)(const RowSA *, int, int);
static void merge_blocks(RowSA *d,int i) {
    RowBlock *a=&d->b[i], *b=a+1; assert(a->n+b->n<=LEAF);
    reserve(a,a->n+b->n); memcpy(a->end+a->n,b->end,b->n*sizeof(*b->end));
    a->n+=b->n; free(b->end); memmove(b,b+1,(d->nb-i-2)*sizeof(*b));
    --d->nb; ++d->merges;
}
static void insert_row(RowSA *d,int row,uint32_t end,MergeProbe probe) {
    assert(row>=0 && row<=d->rows);
    int off=row, i;
    if(row==d->rows) { i=d->nb-1; off=d->b[i].n; }
    else i=row_block(d,&off);
    RowBlock *b=&d->b[i]; reserve(b,b->n+1);
    memmove(b->end+off+1,b->end+off,(b->n-off)*sizeof(end));
    b->end[off]=end; ++d->rows;
    ++b->n; row_add(d,i,1);
    if(b->n<=LEAF) return;
    /* Spill up to 64 into a neighbor with room. Otherwise split in half.
     * Non-spill leaves have >=512 rows, except the last seed fragment. */
    int room=i+1<d->nb?LEAF-d->b[i+1].n:0;
    int spill=room>=16?(room<64?room:64):LEAF/2;
    if(room>=16 && probe) probe(d,i,0);
    assert(d->nb<DIR); RowBlock *r=b+1;
    memmove(r+1,r,(d->nb-i-1)*sizeof(*r)); ++d->nb; ++d->splits;
    *r=(RowBlock){0}; reserve(r,spill); b->n-=spill; r->n=spill;
    memcpy(r->end,b->end+b->n,spill*sizeof(end));
    /* Don't retain a half leaf's worth of unused physical slots. */
    b->cap=(b->n+31)/32*32; b->end=realloc(b->end,b->cap*sizeof(end)); assert(b->end);
    if(room>=16) {
        merge_blocks(d,i+1);
        /* The temporary split was never published. The directory still
         * names the original slots; repair two lengths, not every prefix. */
        row_add(d,i,-spill); row_add(d,i+1,spill);
        if(probe) probe(d,i,1);
    } else directory(d);
}
static size_t payload_bytes(const RowSA *d) {
    size_t bytes=0;
    for(int i=0;i<d->nb;++i) bytes+=d->b[i].cap*sizeof(uint32_t);
    return bytes;
}
