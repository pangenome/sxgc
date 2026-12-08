/* Private, bounded replay of stock ladder requests. No append opcode: the
 * replay schedule supplies commits, not the client. No product linkage. */
#define ROPE_STUDY_ENTRY rope_study_main
#include "../rope-session-study/rope.c"
#include <stdarg.h>

enum { MAX_RUNGS=8, MAX_PACKET=128*1024, N=BASE+TAIL };
typedef struct { int k, m, depths[MAX_RUNGS], mask; uint8_t q[K]; } Request;
typedef struct { int byte, count; } Branch;
typedef struct {
    Interval rev;
    int lo, width, eof, other, nb;
    Branch branches[256];
} Row;
typedef struct {
    double append, walk, histogram, pack, local;
    int target_calls, side_calls, size;
} Stats;
typedef struct { int id[GROUPS], ord[GROUPS], n; } ActiveGroups;
typedef struct { int n; uint8_t b[MAX_PACKET]; } Packet;

/* Little endian, unaligned (wire). */
static uint64_t get(const uint8_t *p,int n) {
    uint64_t v=0; for (int i=0;i<n;++i) v|=(uint64_t)p[i]<<(8*i); return v;
}
static void put(uint8_t *p,int n,uint64_t v) {
    for (int i=0;i<n;++i) { p[i]=v; v>>=8; }
}
static void field(Packet *p,int n,uint64_t v) {
    assert(p->n+n<=MAX_PACKET); put(p->b+p->n,n,v); p->n+=n;
}
static void json(Packet *p,const char *fmt,...) {
    va_list ap; va_start(ap,fmt);
    int n=vsnprintf((char*)p->b+p->n, MAX_PACKET-p->n, fmt, ap);
    va_end(ap); assert(n>=0 && n<MAX_PACKET-p->n); p->n+=n;
}
static int read_request(Request *r) {
    uint8_t tag[4], body[2+4*MAX_RUNGS+8+K];
    size_t n=fread(tag,1,4,stdin); if(!n && feof(stdin)) return 0;
    assert(n==4 && (tag[3]&128)); tag[3]&=127; n=get(tag,4);
    assert(n>=2 && n<=sizeof(body) && fread(body,1,n,stdin)==n);
    r->m=body[0]; int masked=body[1];
    assert(r->m>=1 && r->m<=MAX_RUNGS && masked<=1);
    int header=2+4*r->m+8*masked;
    assert((size_t)header<=n && n-header<=K); r->k=n-header;
    for(int i=0;i<r->m;++i) {
        uint64_t d=get(body+2+4*i,4);
        assert(d<=(unsigned)r->k && (!i || d>(unsigned)r->depths[i-1]));
        r->depths[i]=d;
    }
    r->mask=-1;
    if(masked) { uint64_t m=get(body+header-8,8); assert(m<(1u<<r->m)); r->mask=m; }
    memcpy(r->q,body+header,r->k); return 1;
}

/* Lexicographic insertion point on a miss; actual forward interval on a hit.
 * END sorts before c. If choosing c retains the entire interval, no lower
 * bucket (including END) exists. Skip their projections, not any field. */
static void walk(const Session *s,const uint8_t *q,int k,int shortcut,const ActiveGroups *groups,Row *r,Stats *st) {
    Interval a={0,s->n+1}; r->lo=0; int i=0;
    if(shortcut>=2 && k) {
        /* At depth one both directions have the same global byte bucket. */
        int c=q[i++]; r->lo=1+s->c[c];
        a=(Interval){r->lo,1+(c==255?s->n:s->c[c+1])};
    }
    for(;i<k && a.lo<a.hi;++i) {
        int ch=q[i], target=ch/5, sym=1+ch%5;
        int x=a.lo-(a.lo>s->primary), y=a.hi-(a.hi>s->primary);
        int64_t l[6],h[6]; assert(s->group[target]);
        rope_rank2a(s->group[target],x,y,l,h); ++st->target_calls;
        if (!shortcut || h[sym]-l[sym]!=a.hi-a.lo) {
            int oi=groups->ord[target];
            int upper=shortcut>=2 && groups->n-1-oi<oi;
            int shift=upper ? a.hi-a.lo-(h[sym]-l[sym]) : (a.lo<=s->primary && s->primary<a.hi);
            if(upper) { for(int j=sym+1;j<=5;++j) shift-=h[j]-l[j]; }
            else { for(int j=1;j<sym;++j) shift+=h[j]-l[j]; }
            /* lower + END = width - equal - greater. Rank the cheaper side. */
            for(int z=upper?oi+1:0; z<(upper?groups->n:oi); ++z) {
                int64_t gl[6],gh[6]; rope_rank2a(s->group[groups->id[z]],x,y,gl,gh);
                ++st->side_calls; int mass=y-x-(gh[0]-gl[0]); shift+=upper?-mass:mass;
            }
            r->lo+=shift;
        }
        a=(Interval){1+s->c[ch]+l[sym],1+s->c[ch]+h[sym]};
    }
    r->rev=a; r->width=a.hi-a.lo;
}
static void endpoints(const Session *s,const uint8_t *q,int k,int shortcut,const ActiveGroups *groups,Row *r,Stats *st) {
    for(int i=0;i<k;++i) {
        int c=q[i]; if((c==255?s->n:s->c[c+1])==s->c[c]) {
            r->lo=r->width=0; r->rev=(Interval){0,0}; return;
        }
    }
    walk(s,q,k,shortcut,groups,r,st);
    if (!r->width) {
        /* Static walks RIGHT-to-left, freezing the first empty endpoints.
         * Recover that shortest missing suffix's insertion point; a longer
         * missing prefix can have a completely different insertion point. */
        int hit=0,miss=k;
        while(miss-hit>1) {
            int d=(hit+miss)/2;
            if(count(s,q+k-d,d)) hit=d; else miss=d;
        }
        if(miss<k) walk(s,q+k-miss,miss,shortcut,groups,r,st);
        assert(!r->width);
    }
}
static int by_count(const void *p,const void *q) {
    const Branch *a=p,*b=q; return a->count==b->count?a->byte-b->byte:b->count-a->count;
}
static void partition(const Session *s,Row *r,int top,int shortcut) {
    if(shortcut>=2 && r->width==1 && r->rev.lo==s->primary) {
        r->eof=1; r->other=r->nb=0; return;
    }
    unsigned h[256]; r->eof=hist(s,r->rev,h); r->nb=0; int sum=r->eof;
    for(int c=0;c<256;++c) if(h[c]) {
        r->branches[r->nb++]=(Branch){c,h[c]}; sum+=h[c];
    }
    assert(sum==r->width);
    if(r->nb>1) qsort(r->branches,r->nb,sizeof(Branch),by_count);
    if(r->nb>top) r->nb=top;
    r->other=r->width-r->eof; for(int j=0;j<r->nb;++j) r->other-=r->branches[j].count;
}
static void pack(Packet *p,int id,const Request *req,int mask,Row rows[],const Row *f) {
    p->n=4;
    field(p,8,id); field(p,8,f->lo); field(p,8,f->lo+f->width); field(p,8,f->width);
    field(p,8,f->eof); field(p,8,f->other); field(p,2,f->nb);
    for(int j=0;j<f->nb;++j) { field(p,1,f->branches[j].byte); field(p,8,f->branches[j].count); }
    json(p,"\t{\"ladder\":[");
    for(int i=0;i<req->m;++i) {
        const Row *r=rows+i; json(p,"%s{",i?",":"");
        if(mask&(1<<i)) {
            json(p,"\"branches\":[");
            for(int j=0;j<r->nb;++j) json(p,"%s{\"byte\":%d,\"count\":%d}",j?",":"",r->branches[j].byte,r->branches[j].count);
            json(p,"],\"d\":%d,\"eof\":%d,\"l\":%d,\"other\":%d,",req->depths[i],r->eof,r->lo,r->other);
        } else json(p,"\"d\":%d,\"l\":%d,",req->depths[i],r->lo);
        json(p,"\"r\":%d,\"width\":%d}",r->lo+r->width,r->width);
    }
    json(p,"]}"); put(p->b,4,p->n-4);
}
static void answer(const Session *s,const Request *req,int id,int top,int shortcut,Packet *p,Stats *st) {
    Row rows[MAX_RUNGS+1]; int m=req->m, deepest=-1, same=req->depths[m-1]==req->k;
    double a=us(); ActiveGroups groups={0};
    for(int g=0;g<GROUPS;++g) if(s->group[g]) { groups.ord[g]=groups.n; groups.id[groups.n++]=g; }
    for(int i=0;i<m;++i) {
        int d=req->depths[i]; endpoints(s,req->q+req->k-d,d,shortcut,&groups,rows+i,st);
        if(rows[i].width) deepest=i;
    }
    Row *full=rows+(same?m-1:m);
    if(!same) endpoints(s,req->q,req->k,shortcut,&groups,full,st);
    double b=us(); int mask=req->mask<0?(deepest<0?0:1<<deepest):req->mask;
    partition(s,full,top,shortcut);
    for(int i=0;i<m;++i) if((mask&(1<<i)) && rows+i!=full) partition(s,rows+i,top,shortcut);
    double c=us(); pack(p,id,req,mask,rows,full);
    st->walk=b-a; st->histogram=c-b; st->pack=us()-c; st->size=p->n;
}

/* Independent offline recurrence in START order, after grouping equal byte
 * strings by forward suffix array + memcmp. Only prefixes already visible
 * contribute. Export expected widths, not a second index in the timed loop. */
static void fixture(void) {
    uint8_t motif[1280]; generate(motif,sizeof(motif),4719,NULL);
    generate(text,BASE,7499,motif); generate(text+BASE,TAIL,1997,motif);
    FILE *f=fopen("session.bin","wb"); assert(f && fwrite(text,1,N,f)==N && !fclose(f));
    tiny(); for(int l=1;l<=4;l*=2) seam_suite(text+BASE,l);
    assert(libsais(text,sa,N,0,NULL)==0);
    const int ks[]={64,192,256,1024}; int *cls=calloc(N,sizeof(int)), *freq=calloc(N+1,sizeof(int));
    assert(cls && freq); f=fopen("expected.csv","w"); assert(f); fputs("k,end,width\n",f);
    for(int col=0;col<4;++col) {
        int k=ks[col]; memset(freq,0,(N+1)*sizeof(int));
        for(int i=0,prev=-1,id=0;i<N;++i) {
            int j=sa[i]; if(j+k>N) continue;
            if(prev<0 || memcmp(text+j,text+prev,k)) ++id;
            cls[j]=id; prev=j;
        }
        for(int end=k;end<=N;++end) {
            int w=++freq[cls[end-k]];
            if(end>BASE && !((end-BASE)%4)) fprintf(f,"%d,%d,%d\n",k,end,w);
        }
    }
    assert(!fclose(f)); free(cls); free(freq);
}
/* Matched one-window control for the previous study's quoted cost. Do not
 * instrument inside rope_rank2a: read the clock at operation boundaries. */
static void profile(void) {
    FILE *f=fopen("session.bin","rb"); assert(f && fread(text,1,N,f)==N && !fclose(f));
    Session s=seed_session(text,BASE);
    for(int j=BASE;j<N;++j) append_byte(&s,text[j]);
    Request r={.k=K,.m=1,.depths={K},.mask=1}; Packet p; uint32_t seed=1223;
    f=fopen("profile.csv","w"); assert(f);
    fputs("shape,id,opt,width,width_only_us,study_fields_us,walk_us,hist_us,pack_us,target_calls,side_calls\n",f);
    for(int i=0;i<256;++i) {
        int pos=i%2?(int)(random32(&seed)%257):N-K-4*i;
        memcpy(r.q,text+pos,K);
        double a=us(); int w=count(&s,r.q,K); double b=us();
        HitFields fields=hit_fields(&s,r.q,K); double c=us(); assert(fields.hi-fields.lo==w);
        for(int order=0;order<3;++order) {
            int opt=(i+order)%3; Stats st={0}; answer(&s,&r,i,2,opt,&p,&st);
            assert((int)get(p.b+12,8)==fields.lo && (int)get(p.b+20,8)==fields.hi);
            assert((int)get(p.b+36,8)==fields.eof && (int)get(p.b+44,8)==fields.other);
            fprintf(f,"%s,%d,%d,%d,%.3f,%.3f,%.3f,%.3f,%.3f,%d,%d\n",i%2?"shared":"recent",i,opt,w,b-a,c-b,st.walk,st.histogram,st.pack,st.target_calls,st.side_calls);
        }
    }
    assert(!fclose(f)); drop_session(&s);
}
static int number(const char *v,int lo,int hi) {
    char *end=NULL; long n=strtol(v,&end,10); assert(end!=v && !*end && n>=lo && n<=hi); return n;
}
static void replay(int initial,int burst,int shortcut,int top,const char *statsfile) {
    FILE *f=fopen("session.bin","rb"); assert(f && fread(text,1,N,f)==N && !fclose(f));
    double start=us(); Session s=seed_session(text,BASE);
    fprintf(stderr,"seed bytes=%d us=%.3f\n",BASE,us()-start);
    for(int j=BASE;j<BASE+initial;++j) append_byte(&s,text[j]);
    Stats *stats=calloc(TOKENS+1,sizeof(Stats)); assert(stats);
    Request req; Packet response; int n=0;
    fputs("READY\n",stderr); fflush(stderr);
    while(read_request(&req)) {
        assert(n<TOKENS && s.n+4*burst<=N); Stats *st=stats+n;
        start=us(); for(int j=0;j<4*burst;++j) append_byte(&s,text[s.n]);
        st->append=us()-start;
        answer(&s,&req,n,top,shortcut,&response,st);
        st->local=us()-start;
        assert(fwrite(response.b,1,response.n,stdout)==(size_t)response.n && !fflush(stdout)); ++n;
    }
    f=fopen(statsfile,"w"); assert(f);
    fputs("id,append_us,walk_us,hist_us,pack_us,append_frame_us,target_calls,side_calls,wire_bytes\n",f);
    for(int i=0;i<n;++i) {
        Stats *a=stats+i;
        fprintf(f,"%d,%.3f,%.3f,%.3f,%.3f,%.3f,%d,%d,%d\n",i,a->append,a->walk,a->histogram,a->pack,a->local,a->target_calls,a->side_calls,a->size);
    }
    assert(!fclose(f)); free(stats); drop_session(&s);
}
#ifndef ROPE_PILOT_ENTRY
#define ROPE_PILOT_ENTRY main
#endif
int ROPE_PILOT_ENTRY(int argc,char **argv) {
    if(argc<2) return 2;
    for(int i=1;i<argc;++i) {
        const char *unavailable[]={"locate","anchors","--docs-sample","--boundary-aware"};
        for(unsigned j=0;j<sizeof(unavailable)/sizeof(*unavailable);++j) if(!strcmp(argv[i],unavailable[j])) {
            fprintf(stderr,"session pilot refuses %s: only cross-doc branches and widths on one continuous text\n",argv[i]); return 2;
        }
    }
    text=malloc(N); bwt=malloc(N); sa=malloc(N*sizeof(*sa)); assert(text&&bwt&&sa);
    if(argc==2 && !strcmp(argv[1],"fixture")) fixture();
    else if(argc==2 && !strcmp(argv[1],"profile")) profile();
    else if(argc==7 && !strcmp(argv[1],"replay"))
        replay(number(argv[2],0,TAIL),number(argv[3],0,8),number(argv[4],0,2),number(argv[5],0,256),argv[6]);
    else { fputs("usage: pilot fixture | profile | replay INITIAL_TAIL_BYTES TOKENS_PER_REQUEST COORD_OPT TOP_K STATS_CSV\n",stderr); return 2; }
    free(text); free(bwt); free(sa); return 0;
}
