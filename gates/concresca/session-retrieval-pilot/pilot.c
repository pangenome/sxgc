/* In-process retrieval experiment, NOT a session protocol. */
#define _GNU_SOURCE
#define ROPE_PILOT_ENTRY frame_pilot_main
#include "../rope-pilot/frame.c"
#include "row_sa.h"

enum { FACTS=TAIL/32, SWEEP=5*32 };
typedef struct { int pos,k; } Term;
typedef struct {
    const char *kind;
    int n, id;
    Term term;
    double elapsed;
    Located value;
} Sample;
static Term facts[FACTS], sweep[SWEEP];
static Sample query_samples[20000];
static int ns;
static FILE *open_file(const char *path,const char *mode) {
    FILE *f=fopen(path,mode); assert(f); return f;
}
static void load_text(const char *path) {
    FILE *f=open_file(path,"rb"); assert(fread(text,1,N,f)==N && fgetc(f)==EOF); assert(!fclose(f));
}
static void terms(const char *path,Term *v,int n,int maxpos) {
    FILE *f=open_file(path,"r");
    for(int i=0;i<n;++i) {
        assert(fscanf(f,"%d%d",&v[i].pos,&v[i].k)==2);
        assert(v[i].pos>=0 && v[i].k>0 && v[i].k<=32 && v[i].pos+v[i].k<=maxpos);
    }
    int extra; assert(fscanf(f,"%d",&extra)==EOF); assert(!fclose(f));
}
static int has(const Located *a,unsigned pos) {
    for(int j=0;j<a->got;++j) if(a->pos[j]==pos) return 1;
    return 0;
}
/* Truth is a direct overlapping byte scan, NOT SA order. Check the full
 * width and every returned position against that scan, not just one witness. */
static void oracle(const uint8_t *t,int n,const uint8_t *q,int k,const Located *a) {
    int start=0,counted=0; unsigned seen=0;
    while(start+k<=n) {
        const uint8_t *hit=memmem(t+start,n-start,q,k); if(!hit) break;
        unsigned p=hit-t; ++counted;
        for(int j=0;j<a->got;++j) if(a->pos[j]==p) seen|=1u<<j;
        start=p+1;
    }
    assert(counted==a->count && counted==a->interval.hi-a->interval.lo);
    assert(a->got==(counted<LIMIT?counted:LIMIT) && seen==(1u<<a->got)-1);
    for(int j=0;j<a->got;++j) for(int h=0;h<j;++h) assert(a->pos[j]!=a->pos[h]);
}
static Sample *sample(const Session *s,const RowSA *d,const char *kind,int id,Term term) {
    assert(ns<(int)(sizeof(query_samples)/sizeof(*query_samples)));
    Sample *p=&query_samples[ns++]; *p=(Sample){.kind=kind,.id=id,.n=s->n,.term=term};
    double t=us(); p->value=locate(s,d,text+term.pos,term.k); p->elapsed=us()-t; return p;
}
static void check_log(FILE *f) {
    for(int i=0;i<ns;++i) {
        Sample *p=query_samples+i; Located *a=&p->value;
        oracle(text,p->n,text+p->term.pos,p->term.k,a);
        fprintf(f,"%s,%d,%d,%d,%d,%.3f,%d,%d,%d,%d,",p->kind,p->id,p->n,p->term.pos,p->term.k,p->elapsed,a->interval.lo,a->interval.hi,a->count,a->got);
        for(int j=0;j<a->got;++j) fprintf(f,"%s%u",j?";":"",a->pos[j]);
        fputc(',',f); for(int j=0;j<p->term.k;++j) fprintf(f,"%02x",text[p->term.pos+j]);
        fputc('\n',f);
    }
    printf("direct scan PASS query_samples=%d\n",ns); ns=0;
}
static Session *probe_session;
static const uint8_t *probe_text;
static Located premerge;
static unsigned witness;
static int probes;
static void identity_probe(const RowSA *d,int left,int after) {
    /* Track a row of the RIGHT leaf, which is freed during this merge. */
    if(!after) witness=d->b[left+1].end[0];
    int k=witness<20?(int)witness:20; assert(k>0);
    const uint8_t *q=probe_text+witness-k;
    Located a=locate(probe_session,d,q,k);
    oracle(probe_text,probe_session->n,q,k,&a); assert(has(&a,witness-k));
    if(!after) premerge=a;
    else {
        assert(a.got==premerge.got && a.count==premerge.count &&
               !memcmp(a.pos,premerge.pos,a.got*sizeof(uint32_t)));
        if(!probes) printf("merge identity: absolute start=%u k=%d count=%d before and after freeing right leaf\n",witness-k,k,a.count);
        ++probes;
    }
}
static void selftest(void) {
    const uint8_t *t=(const uint8_t *)"abcd";
    Session s=seed_session(t,2); RowSA *d=seed_rows(t,2);
    for(int i=2;i<4;++i) { append_byte(&s,t[i]); insert_row(d,s.primary,s.n,NULL); }
    Located a=locate(&s,d,t+1,2); oracle(t,4,t+1,2,&a); assert(a.count==1 && a.pos[0]==1);
    free_rows(d); drop_session(&s);
    uint8_t z[12000]; uint32_t seed=13471; for(unsigned i=0;i<sizeof(z);++i) z[i]=random32(&seed);
    s=seed_session(z,4*SEED_FILL); d=seed_rows(z,s.n); probe_session=&s; probe_text=z;
    a=locate(&s,d,z+192,20); oracle(z,s.n,z+192,20,&a); assert(a.count==1 && a.pos[0]==192);
    while(s.n<(int)sizeof(z)) { append_byte(&s,z[s.n]); insert_row(d,s.primary,s.n,identity_probe); }
    a=locate(&s,d,z+192,20); oracle(z,s.n,z+192,20,&a); assert(a.count==1 && a.pos[0]==192);
    assert(d->merges==probes && probes>0);
    printf("ab|cd -> bc @1; old offset @192 unchanged through appends; %d real before/after merge probes PASS\n",probes);
    /* Include misses, high bytes, and near-boundary overlapping phrases. */
    for(int k=1;k<=32;++k) for(int j=1;j<=k;++j) {
        const uint8_t *q=z+4*SEED_FILL-j; a=locate(&s,d,q,k); oracle(z,s.n,q,k,&a);
    }
    free_rows(d); drop_session(&s);
    t=(const uint8_t *)"aaaaaaaaaaaaaaa"; s=seed_session(NULL,0); d=seed_rows(NULL,0);
    for(int i=0;i<15;++i) { append_byte(&s,t[i]); insert_row(d,s.primary,s.n,NULL); }
    a=locate(&s,d,t,2); oracle(t,15,t,2,&a); assert(a.count==14 && a.got==12);
    a=locate(&s,d,(const uint8_t *)"ab",2); oracle(t,15,(const uint8_t *)"ab",2,&a); assert(!a.count);
    free_rows(d); drop_session(&s);
}
static RowSA *seed_both(Session *s,FILE *receipt) {
    double t=us(); *s=seed_session(text,BASE); double b=us(); RowSA *d=seed_rows(text,BASE);
    fprintf(receipt,"seed rope_us=%.3f additional_sa_us=%.3f seed_blocks=%d directory_bytes=%zu payload_bytes=%zu\n",b-t,us()-b,d->nb,sizeof(*d),payload_bytes(d));
    return d;
}
static void commit(Session *s,RowSA *d) {
    for(int j=0;j<4;++j) { append_byte(s,text[s->n]); insert_row(d,s->primary,s->n,NULL); }
}
static void cadence(FILE *queries) {
    Session s; RowSA *d=seed_both(&s,stdout);
    FILE *steps=open_file("steps.csv","w");
    fputs("token,append_us,sidecar_us,splits,merges,frame_us,term_us,age_tokens\n",steps);
    Packet p; Request r={.m=8,.k=64,.depths={1,2,4,8,16,32,48,64},.mask=255};
    for(int token=1;token<=TOKENS;++token) {
        int split=d->splits,merge=d->merges,age=-1;
        double start=us(),side=0,frame=0,term=0;
        for(int j=0;j<4;++j) {
            append_byte(&s,text[s.n]); double before=us(); insert_row(d,s.primary,s.n,NULL); side+=us()-before;
        }
        double append=us()-start;
        if(token%3==0) {
            Stats st={0}; start=us(); memcpy(r.q,text+s.n-r.k,r.k); answer(&s,&r,token,2,2,&p,&st); frame=us()-start;
            assert(get(p.b+28,8)>0 && get(p.b+36,8)==1);
        }
        int slot=token/8-1;
        if(token%8==0 && slot>=1) {
            int lag=1+((slot/32)%2); Term q=facts[slot-lag];
            age=(s.n-q.pos-q.k)/4; assert(age>=8 && age<=20);
            Sample *a=sample(&s,d,"aged",token,q); term=a->elapsed; assert(has(&a->value,q.pos));
        }
        fprintf(steps,"%d,%.3f,%.3f,%d,%d,%.3f,%.3f,%d\n",token,append,side,d->splits-split,d->merges-merge,frame,term,age);
    }
    assert(!fclose(steps));
    printf("grown rows=%d leaves=%d splits=%d merges=%d used_bytes=%zu allocated_payload_bytes=%zu\n",d->rows,d->nb,d->splits,d->merges,sizeof(uint32_t)*d->rows,payload_bytes(d));
    assert(d->splits && d->merges);
    uint32_t rng=95143;
    /* Shuffle a balanced sweep (256 queries/length) across lengths. */
    int order[SWEEP*8];
    for(int i=0;i<SWEEP*8;++i) { int j=random32(&rng)%(i+1); if(i!=j) order[i]=order[j]; order[j]=i%SWEEP; }
    for(int i=0;i<SWEEP*8;++i) {
        Sample *a=sample(&s,d,"full12",i,sweep[order[i]]); assert(a->value.got==LIMIT);
    }
    FILE *groups=open_file("questions.csv","w"); fputs("id,us,positions\n",groups);
    for(int g=0;g<128;++g) {
        Term q[8]; Located answers[8];
        for(int j=0;j<8;) {
            Term next=facts[random32(&rng)%FACTS]; int h=0;
            while(h<j && (q[h].k!=next.k || memcmp(text+q[h].pos,text+next.pos,next.k))) ++h;
            if(h==j) q[j++]=next;
        }
        double t=us(); for(int j=0;j<8;++j) answers[j]=locate(&s,d,text+q[j].pos,q[j].k);
        double took=us()-t; int returned=0;
        for(int j=0;j<8;++j) {
            assert(ns<(int)(sizeof(query_samples)/sizeof(*query_samples)));
            query_samples[ns++]=(Sample){.kind="question",.id=g,.n=s.n,.term=q[j],.value=answers[j]}; returned+=answers[j].got;
        }
        fprintf(groups,"%d,%.3f,%d\n",g,took,returned);
    }
    assert(!fclose(groups));
    for(int k=8;k<=32;++k) for(int j=1;j<k;++j) sample(&s,d,"base-seam",j,(Term){BASE-j,k});
    check_log(queries); free_rows(d); drop_session(&s);
}
static void freshness(FILE *queries) {
    Session s; RowSA *d=seed_both(&s,stdout); FILE *f=open_file("fresh.csv","w");
    fputs("slot,pos,k,completion_token,first_visible_token,latency_tokens\n",f);
    int seen=0;
    for(int token=1;token<=TOKENS;++token) {
        int slot=(token-1)/8; Term q=facts[slot]; int end=q.pos+q.k;
        if(s.n+4==end) {
            Sample *a=sample(&s,d,"pre-completion",token,q); assert(!has(&a->value,q.pos));
        }
        commit(&s,d);
        /* Poll every token starting at completion, not just once eight tokens later. */
        while(seen<=slot && facts[seen].pos+facts[seen].k<=s.n) {
            Term ready=facts[seen]; int completed=(ready.pos+ready.k-BASE)/4;
            Sample *a=sample(&s,d,"visibility",token,ready); int latency=token-completed;
            assert(latency<=8);
            if(!has(&a->value,ready.pos)) { assert(latency<8); break; }
            fprintf(f,"%d,%d,%d,%d,%d,%d\n",seen,ready.pos,ready.k,completed,token,latency); ++seen;
        }
    }
    assert(seen==FACTS && !fclose(f)); check_log(queries); free_rows(d); drop_session(&s);
}
static void dense_profile(void) {
    load_text("source.bin"); Session s; RowSA *d=seed_both(&s,stdout); Packet p;
    Request r={.k=256,.m=8,.mask=255}; for(int j=0;j<8;++j) r.depths[j]=248+j;
    FILE *f=open_file("dense.csv","w"); fputs("token,append_us,walk_us,hist_us,pack_us,local_us,target,side,bytes\n",f);
    for(int i=1;i<=2000;++i) {
        double t=us(); commit(&s,d); double b=us(); memcpy(r.q,text+s.n-256,256); Stats st={0};
        answer(&s,&r,i,2,2,&p,&st); double done=us(); assert(get(p.b+36,8)==1);
        fprintf(f,"%d,%.3f,%.3f,%.3f,%.3f,%.3f,%d,%d,%d\n",i,b-t,st.walk,st.histogram,st.pack,done-t,st.target_calls,st.side_calls,p.n);
    }
    assert(!fclose(f)); free_rows(d); drop_session(&s);
}
/* Test-only line driver for the generated ASCII terms: open at a specified
 * fixture, serve at +64 KiB. No append command, session ID or product codec. */
static void term_pipe(void) {
    load_text("session.bin"); Session s; RowSA *d=seed_both(&s,stderr);
    while(s.n<N) commit(&s,d);
    puts("READY"); assert(!fflush(stdout));
    char q[34];
    while(fgets(q,sizeof(q),stdin)) {
        int k=(int)strlen(q)-1; assert(k>=1 && k<=32 && q[k]=='\n');
        Located a=locate(&s,d,(const uint8_t *)q,k);
        printf("%d %d %d",a.interval.lo,a.interval.hi,a.count);
        for(int j=0;j<a.got;++j) printf(" %u",a.pos[j]);
        putchar('\n'); assert(!fflush(stdout));
    }
    assert(feof(stdin)); free_rows(d); drop_session(&s);
}
int main(int argc,char **argv) {
    text=malloc(N); bwt=malloc(N); sa=malloc(sizeof(*sa)*N); assert(text && bwt && sa);
    if(argc==2 && !strcmp(argv[1],"source")) {
        uint8_t motif[1280]; generate(motif,sizeof(motif),4719,NULL);
        generate(text,BASE,7499,motif); generate(text+BASE,TAIL,1997,motif);
        FILE *f=open_file("source.bin","wb"); assert(fwrite(text,1,N,f)==N && !fclose(f));
    } else if(argc==2 && !strcmp(argv[1],"term-pipe")) term_pipe();
    else if(argc==1) {
        selftest(); load_text("session.bin"); terms("facts.txt",facts,FACTS,N); terms("sweep.txt",sweep,SWEEP,BASE);
        FILE *f=open_file("queries.csv","w"); fputs("kind,id,n,source_pos,k,us,lo,hi,count,got,absolute_positions,phrase_hex\n",f);
        cadence(f); freshness(f); assert(!fclose(f)); dense_profile(); puts("PASS");
    } else return 2;
    free(text); free(bwt); free(sa); return 0;
}
