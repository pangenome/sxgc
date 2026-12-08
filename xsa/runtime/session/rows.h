/* Dense forward ends in reverse-SA row order; directory lengths count rows,
 * not bytes of text. Adapted from session-retrieval-pilot/row_sa.h. */
typedef struct { uint32_t *end; int n, cap; } RowBlock;
typedef struct {
    RowBlock b[DIR];
    int bit[DIR+1], nb, rows, splits, merges;
} RowSA;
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
static void merge_blocks(RowSA *d,int i) {
    RowBlock *a=&d->b[i], *b=a+1; assert(a->n+b->n<=LEAF);
    reserve(a,a->n+b->n); memcpy(a->end+a->n,b->end,b->n*sizeof(*b->end));
    a->n+=b->n; free(b->end); memmove(b,b+1,(d->nb-i-2)*sizeof(*b));
    --d->nb; ++d->merges;
}
static void insert_row(RowSA *d,int row,uint32_t end) {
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
    } else directory(d);
}
