/* Measurement harness, not an xsa stage. Import the *actual* LSM fixture and
 * static width implementation, without changing that study or product code. */
#define main lsm_study_main
#include "../lsm-session-study/study.c"
#undef main
#include <rope.h>

enum { GROUPS = (256+4)/5, TOKENS = TAIL/4, K = 1024 };
typedef struct {
    rope_t *group[GROUPS]; /* projections of identical BWT rows, NOT text partitions */
    int n, primary, c[256]; /* implicit END row; c[] excludes END */
} Session;
typedef struct { int lo, hi; } Interval;
static int project(unsigned ch, int g) { return (int)(ch/5)==g ? 1+ch%5 : 0; }
static rope_t *new_rope(void) { return rope_init(ROPE_DEF_MAX_NODES, ROPE_DEF_BLOCK_LEN); }
static Session seed_session(const uint8_t *t, int n) {
    Session s = {.n=n};
    if (!n) return s;
    uint8_t *rev=malloc(n); assert(rev);
    for (int i=0;i<n;++i) rev[i]=t[n-1-i];
    int32_t freq[256]; s.primary=transform(rev,n,freq); free(rev);
    for (int ch=0,sum=0;ch<256;++ch) {
        s.c[ch]=sum; sum+=freq[ch];
        if (freq[ch] && !s.group[ch/5]) s.group[ch/5]=new_rope();
    }
    for (int g=0;g<GROUPS;++g) if (s.group[g]) {
        int j=0;
        while (j<n) {
            int a=project(bwt[j],g), end=j+1;
            while (end<n && project(bwt[end],g)==a) ++end;
            rope_insert_run(s.group[g],j,a,end-j,NULL); j=end;
        }
    }
    return s;
}
static void drop_session(Session *s) {
    for (int g=0;g<GROUPS;++g) if(s->group[g]) rope_destroy(s->group[g]);
}
static void append_byte(Session *s, unsigned ch) {
    int target=ch/5;
    if (!s->group[target]) {
        s->group[target]=new_rope();
        if (s->n) rope_insert_run(s->group[target],0,0,s->n,NULL);
    }
    int primary=-1;
    for (int g=0;g<GROUPS;++g) if(s->group[g]) {
        int64_t rank=rope_insert_run(s->group[g],s->primary,project(ch,g),1,NULL);
        if (g==target) primary=1+s->c[ch]+rank;
    }
    s->primary=primary; ++s->n;
    for (int i=ch+1;i<256;++i) ++s->c[i];
}
static Interval search(const Session *s,const uint8_t *q,int k) {
    Interval a={0,s->n+1};
    for (int i=0;i<k && a.lo<a.hi;++i) {
        unsigned ch=q[i]; rope_t *r=s->group[ch/5];
        if (!r) return (Interval){0,0};
        int64_t l[6],h[6]; int sym=1+ch%5;
        rope_rank2a(r,a.lo-(a.lo>s->primary),a.hi-(a.hi>s->primary),l,h);
        a=(Interval){1+s->c[ch]+l[sym],1+s->c[ch]+h[sym]};
    }
    return a;
}
static unsigned hist(const Session *s,Interval a,unsigned out[256]) {
    memset(out,0,256*sizeof(*out));
    if (a.lo==a.hi) return 0;
    for (int g=0;g<GROUPS;++g) if(s->group[g]) {
        int64_t l[6],h[6];
        rope_rank2a(s->group[g],a.lo-(a.lo>s->primary),a.hi-(a.hi>s->primary),l,h);
        for (int j=0;j<5 && 5*g+j<256;++j) out[5*g+j]=h[j+1]-l[j+1];
    }
    return a.lo<=s->primary && s->primary<a.hi;
}
static int count(const Session *s,const uint8_t *q,int k) {
    Interval a=search(s,q,k); return a.hi-a.lo;
}
static void tiny(void) {
    const uint8_t *t=(const uint8_t *)"abcd";
    Session s=seed_session(t,2); append_byte(&s,'c'); append_byte(&s,'d');
    assert(count(&s,t+1,2)==1); drop_session(&s);
    t=(const uint8_t *)"abaa"; s=seed_session(t,3);
    assert(count(&s,t,1)==2 && count(&s,t+2,2)==0); append_byte(&s,'a');
    assert(count(&s,t,1)==3 && count(&s,t+2,2)==1); drop_session(&s);
    s=seed_session(NULL,0);
    for (int j=0;j<256;++j) append_byte(&s,(uint8_t)j);
    for (int j=0;j<256;++j) {
        uint8_t q[]={j,(j+1)%256}; unsigned h[256];
        assert(count(&s,q,1)==1 && count(&s,q,2)==(j<255));
        assert(hist(&s,search(&s,q,1),h)==(j==255));
        for (int c=0;c<256;++c) assert(h[c]==(c==j+1));
    }
    drop_session(&s);
    puts("ab|cd:bc=1 aba+a:a=2->3 aa=0->1; byte values 0..255 including dynamic first appearance and terminal EOF: PASS");
}
static void seam_suite(const uint8_t *t,int parts) {
    int size=TAIL/parts;
    Session s=seed_session(t,size); Block whole=build(t,TAIL);
    for (int b=1;b<parts;++b) for (int j=0;j<size;++j) append_byte(&s,t[b*size+j]);
    uint32_t seed=3191; int unequal=0,hist_bad=0,positive=0,explicit_seam=0;
    for (int i=0;i<1024;++i) { /* RNG order and cuts: lsm study.c:check_seams */
        uint8_t c=(uint8_t)i;
        int k=1+(int)(random32(&seed)%1024), pos=random32(&seed)%(TAIL-k+1);
        if(i<256) k=1;
        if(i>=512 && parts>1) {
            if(k==1) k=2;
            int cut=(1+(int)(random32(&seed)%(parts-1)))*size;
            pos=cut-1-(int)(random32(&seed)%(k-1)); ++explicit_seam;
        }
        const uint8_t *q=i<256?&c:t+pos;
        unsigned h[256],ref[256]={0},eof=0,w=0;
        for(int j=0;j+k<=TAIL;++j) if(t[j]==q[0] && !memcmp(t+j,q,k)) {
            ++w; if(j+k==TAIL) ++eof; else ++ref[t[j+k]];
        }
        Interval a=search(&s,q,k); positive+=w>0; assert(width(&whole,q,k)==w);
        unequal+=a.hi-a.lo!=(int)w; hist_bad+=hist(&s,a,h)!=eof || memcmp(h,ref,sizeof(h))!=0;
    }
    printf("oracle parts=%d contexts=1024 explicit_seam=%d positive=%d unequal=%d branch_eof_unequal=%d\n",parts,explicit_seam,positive,unequal,hist_bad);
    assert(!unequal && !hist_bad); drop_session(&s); free(whole.words);
}
/* Independent prefix oracle: group equal K-byte windows via a *forward* SA
 * and literal memcmp, then activate starts in arrival order. No hash collisions
 * or lookahead counts. These arrays are freed before the timed session. */
static void suffix_expectations(int *expected) {
    const int n=BASE+TAIL; int *cls=calloc(n,sizeof(int)), *freq=calloc(n+1,sizeof(int));
    assert(cls && freq && libsais(text,sa,n,0,NULL)==0);
    for(int i=0,prev=-1,id=0;i<n;++i) {
        int j=sa[i]; if(j+K>n) continue;
        if(prev<0 || memcmp(text+j,text+prev,K)) ++id;
        cls[j]=id; prev=j;
    }
    for(int end=K;end<=n;++end) {
        int w=++freq[cls[end-K]];
        if(end>BASE && !((end-BASE)%4)) expected[(end-BASE)/4-1]=w;
    }
    free(cls); free(freq);
}
/* Forward SA interval for a HIT, without building a second index. The
 * matching forward suffixes partition by their next byte (END first).
 * Accumulate the size of buckets preceding the chosen byte at each step. */
typedef struct { int lo,hi,eof,other,nb,byte[2],freq[2]; } HitFields;
static HitFields hit_fields(const Session *s,const uint8_t *q,int k) {
    HitFields f={0}; Interval a={0,s->n+1};
    for (int i=0;i<k;++i) {
        int ch=q[i], target=ch/5, sym=1+ch%5;
        int x=a.lo-(a.lo>s->primary), y=a.hi-(a.hi>s->primary);
        f.lo+=a.lo<=s->primary && s->primary<a.hi;
        for(int g=0;g<=target;++g) if (s->group[g]) {
            int64_t l[6],h[6]; rope_rank2a(s->group[g],x,y,l,h);
            if (g<target) f.lo+=(y-x)-(h[0]-l[0]);
            else {
                for(int j=1;j<sym;++j) f.lo+=h[j]-l[j];
                a=(Interval){1+s->c[ch]+l[sym],1+s->c[ch]+h[sym]};
            }
        }
        assert(s->group[target] && a.hi>a.lo);
    }
    f.hi=f.lo+a.hi-a.lo;
    unsigned counts[256]; f.eof=hist(s,a,counts); f.other=f.hi-f.lo-f.eof;
    for (int j=0;j<2;++j) {
        int best=0;
        for(int c=1;c<256;++c) if(counts[c]>counts[best]) best=c;
        if (!counts[best]) break;
        f.byte[j]=best; f.freq[j]=counts[best]; f.other-=counts[best];
        ++f.nb; counts[best]=0;
    }
    assert(f.other>=0); return f;
}
static void record_fields(Session *s,int tail,int pos,int k,FILE *frames) {
    double t=us(); HitFields f=hit_fields(s,text+pos,k); double elapsed=us()-t;
    fprintf(frames,"%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%.3f\n",tail,pos,k,f.lo,f.hi,f.eof,f.other,f.nb,f.byte[0],f.freq[0],f.byte[1],f.freq[1],elapsed);
}
static void checkpoint(Session *s,int tail,FILE *manifest,FILE *frames) {
    Block ctrl=build(text,BASE+tail); uint32_t seed=1223;
    const char *kind[]={"sampled","shared","recent"};
    for (int shape=0;shape<3;++shape) {
        const uint8_t *q[64]; int ref[64]; double dyn[6],flat[6];
        for(int j=0;j<64;++j) {
            int pos=shape==2 ? BASE+tail-K-4*j : shape==1 ? (int)(random32(&seed)%257) : BASE+tail-K-(int)(random32(&seed)%65536);
            q[j]=text+pos; ref[j]=width(&ctrl,q[j],K); assert(count(s,q[j],K)==ref[j]);
            fprintf(manifest,"%d,%s,%d,%d\n",tail,kind[shape],pos,ref[j]);
        }
        for(int rope=0;rope<2;++rope) for(int r=0;r<6;++r) {
            uint64_t sum=0; double t=us();
            for(int j=0;j<64;++j) sum+=rope?count(s,q[j],K):(int)width(&ctrl,q[j],K);
            double elapsed=(us()-t)/64; sink+=sum;
            (rope?dyn:flat)[r]=elapsed;
        }
        printf("checkpoint tail=%d kind=%s k=1024 batch=64",tail,kind[shape]);
        for(int r=0;r<6;++r) printf(" rope/flat_us=%.3f/%.3f",dyn[r],flat[r]);
        puts("");
    }
    for(int j=0;j<16;++j) {
        record_fields(s,tail,BASE+tail-K-4*j,K,frames);
        record_fields(s,tail,random32(&seed)%257,K,frames);
    }
    const int depths[]={0,1,2,8,16,128,512};
    for(unsigned j=0;j<sizeof(depths)/sizeof(*depths);++j)
        record_fields(s,tail,BASE+tail-depths[j],depths[j],frames);
    free(ctrl.words);
}
static int expected[TOKENS];
#ifndef ROPE_STUDY_ENTRY
#define ROPE_STUDY_ENTRY main
#endif
int ROPE_STUDY_ENTRY(void) {
    enum {CAP=2621440}; text=malloc(CAP); bwt=malloc(CAP); sa=malloc(CAP*sizeof(*sa)); assert(text&&bwt&&sa);
    uint8_t motif[1280]; generate(motif,sizeof(motif),4719,NULL);
    generate(text,BASE,7499,motif); generate(text+BASE,CAP-BASE,1997,motif);
    FILE *data=fopen("session.bin","wb"); assert(data && fwrite(text,1,BASE+TAIL,data)==BASE+TAIL && !fclose(data));
    tiny(); for(int l=1;l<=4;l*=2) seam_suite(text+BASE,l);
    suffix_expectations(expected);
    double start=us(); Session s=seed_session(text,BASE);
    printf("seed n=%d elapsed_us=%.3f groups=",BASE,us()-start);
    for(int g=0;g<GROUPS;++g) if(s.group[g]) printf(" %d",g);
    puts("");
    FILE *tokens=fopen("tokens.csv","w"), *manifest=fopen("checkpoints.csv","w"); assert(tokens&&manifest);
    fprintf(tokens,"token,nqueries,append_us,width1024_us,hist1024_us,append_through_width_us,fresh_width\n");
    fprintf(manifest,"tail,kind,pos,width\n");
    FILE *frames=fopen("hit-fields.csv","w"); assert(frames);
    fprintf(frames,"tail,pos,k,l,r,eof,other,nb,b0,c0,b1,c1,fields_us\n");
    int ks[]={K,1,8,16,32,64,128,512};
    for(int i=0;i<TOKENS;++i) {
        int end=BASE+4*(i+1), nqueries=1+i%8; unsigned h[256];
        start=us(); for(int j=end-4;j<end;++j) append_byte(&s,text[j]);
        double inserted=us(); Interval a=search(&s,text+end-K,K); double found=us();
        unsigned eof=hist(&s,a,h); double branched=us(); int w=a.hi-a.lo;
        assert(w==expected[i] && eof==1);
        unsigned sum=eof;
        for(int c=0;c<256;++c) sum+=h[c];
        assert((int)sum==w);
        for(int j=1;j<nqueries;++j) {
            Interval b=search(&s,text+end-ks[j],ks[j]); sum=hist(&s,b,h);
            for(int c=0;c<256;++c) sum+=h[c];
            assert((int)sum==b.hi-b.lo); sink+=sum;
        }
        fprintf(tokens,"%d,%d,%.3f,%.3f,%.3f,%.3f,%d\n",i+1,nqueries,inserted-start,found-inserted,branched-found,found-start,w);
        int tail=end-BASE; if(tail==4 || tail==4096 || tail==32768 || tail==TAIL) checkpoint(&s,tail,manifest,frames);
    }
    assert(!fclose(tokens) && !fclose(manifest) && !fclose(frames));
    printf("fresh_prefix_widths=%d all_exact=1 eof=1 each; sink=%"PRIu64"\n",TOKENS,sink);
    drop_session(&s); free(text); free(bwt); free(sa); return 0;
}
