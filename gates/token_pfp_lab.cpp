// W95 lab-only token-PFP census parser (design/lab prototype; not a product
// stage or gate). Reads a token tape S.u32 (u32 LE virtual shard sequence with
// SEP=100278 after every document and TERM=100279 at shard end), applies the
// exact generic symbol-PFP rules (W=8 whole-token FNV-1a mod 31 trigger;
// overlapping phrases; deterministic lexical phrase IDs; terminal flag), and
// writes parse.u64 (XSCIDS01), typemeta (XSCTYP01), rep_len.bin and census.
// Modes: `full` (standard PFP over the whole virtual tape, including SEP/TERM
// as symbols) and `doclocal` (strict no-cross-doc phrase variant: triggers
// only inside document content windows, doc-final phrase ends with SEP, TERM is
// its own terminal phrase). It is intentionally standalone from xsa/src.
#include <bits/stdc++.h>
#include <sys/stat.h>
using namespace std;
static const uint32_t W=8, SEP=100278, TERM=100279;
static vector<uint8_t> readfile(const string&p){ifstream f(p,ios::binary); if(!f){cerr<<"missing "<<p<<"\n";exit(1);} return vector<uint8_t>((istreambuf_iterator<char>(f)),{});}
static void writefile(const string&p,const void*data,size_t n){ofstream f(p,ios::binary); f.write((const char*)data,n); if(!f){cerr<<"write fail "<<p<<"\n";exit(1);}}
static bool trigger(const uint32_t* p){uint64_t h=1469598103934665603ULL; for(uint32_t j=0;j<W;j++) h=(h ^ (uint64_t)p[j]) * 1099511628211ULL; return h%31==0;}
static unsigned col_width(uint64_t maxv){ if(maxv<=0xff) return 1; if(maxv<=0xffff) return 2; if(maxv<=0xffffffffULL) return 4; if(maxv<=((1ULL<<40)-1)) return 5; return 8;}
struct Occ{uint32_t start,stride,rep_start,rep_len; bool terminal;};
int main(int ac,char**av) try {
    if(ac<4){cerr<<"usage: lab MODE S.u32 OUTDIR [W]\n";return 2;}
    string mode=av[1], Sp=av[2], outdir=av[3];
    if(ac>=5){cerr<<"W fixed at 8 in this build\n";return 2;}
    auto sb=readfile(Sp); if(sb.size()%4){cerr<<"S.u32 not multiple of 4\n";return 1;}
    size_t N=sb.size()/4; const uint32_t* S=(const uint32_t*)sb.data();
    vector<Occ> occ; occ.reserve(N/16+16);
    if(mode=="full"){
        vector<uint32_t> starts; starts.push_back(0);
        for(uint32_t p=1;p+W<=N;p++) if(trigger(S+p)) starts.push_back(p);
        for(size_t i=0;i<starts.size();i++){
            uint32_t a=starts[i]; bool last=(i+1==starts.size());
            if(!last){uint32_t b=starts[i+1]; occ.push_back({a,b-a,a,(b-a)+W,false});}
            else {uint32_t stride=(uint32_t)N-a; occ.push_back({a,stride,a,stride,true});}
        }
    } else if(mode=="doclocal"){
        size_t ds=0; bool saw_term=false;
        for(size_t p=0;p<N;p++){
            uint32_t v=S[p];
            if(v==SEP){
                size_t de=p; size_t L=de-ds;
                vector<uint32_t> starts_rel; starts_rel.push_back(0);
                for(size_t q=1;q+W<=L;q++) if(trigger(S+ds+q)) starts_rel.push_back((uint32_t)q);
                for(size_t i=0;i<starts_rel.size();i++){
                    uint32_t a=(uint32_t)(ds+starts_rel[i]);
                    if(i+1<starts_rel.size()){
                        uint32_t b=(uint32_t)(ds+starts_rel[i+1]);
                        occ.push_back({a,b-a,a,(b-a)+W,false});
                    } else {
                        uint32_t stride=(uint32_t)((de+1)-a);
                        occ.push_back({a,stride,a,stride,false});
                    }
                }
                ds=de+1;
            } else if(v==TERM){
                if(p!=N-1 || saw_term){cerr<<"bad TERM placement at "<<p<<" N="<<N<<"\n";return 1;}
                saw_term=true;
                if(ds!=N-1){cerr<<"TERM not immediately after last SEP ds="<<ds<<" N="<<N<<"\n";return 1;}
                occ.push_back({(uint32_t)(N-1),1,(uint32_t)(N-1),1,true});
            } else if(v>100277){cerr<<"invalid token id "<<v<<" at "<<p<<"\n";return 1;}
        }
        if(!saw_term){cerr<<"no TERM\n";return 1;}
    } else {cerr<<"unknown mode\n";return 2;}
    size_t m=occ.size();
    // coverage check
    uint64_t pos=0; for(auto&o:occ){ if(o.start!=pos){cerr<<"start gap/overlap at "<<o.start<<" expected "<<pos<<"\n";return 1;} pos+=o.stride; }
    if(pos!=N){cerr<<"coverage "<<pos<<" != N "<<N<<"\n";return 1;}
    // sort occurrence indices by rep content lex shorter-is-smaller then terminal flag
    vector<uint32_t> idx(m); iota(idx.begin(),idx.end(),0);
    auto cmp_word=[&](uint32_t ia,uint32_t ib){
        const Occ&A=occ[ia],&B=occ[ib];
        uint32_t mn=min(A.rep_len,B.rep_len);
        const uint32_t* pa=S+A.rep_start; const uint32_t* pb=S+B.rep_start;
        for(uint32_t k=0;k<mn;k++) if(pa[k]!=pb[k]) return pa[k]<pb[k];
        if(A.rep_len!=B.rep_len) return A.rep_len<B.rep_len;
        if(A.terminal!=B.terminal) return A.terminal<B.terminal;
        return false;
    };
    auto same_word=[&](uint32_t ia,uint32_t ib){
        const Occ&A=occ[ia],&B=occ[ib];
        if(A.rep_len!=B.rep_len||A.terminal!=B.terminal) return false;
        return equal(S+A.rep_start,S+A.rep_start+A.rep_len,S+B.rep_start);
    };
    stable_sort(idx.begin(),idx.end(),cmp_word);
    vector<uint32_t> word_of_occ(m,0); // lexical ID per occurrence
    vector<uint32_t> rep_start_of_type, rep_len_of_type, stride_of_type, freq_of_type;
    vector<bool> term_of_type;
    uint32_t k=0; uint64_t owned=0; uint32_t terminal_type=UINT32_MAX; uint64_t sep_occ=0, sep_types=0, term_occ=0;
    for(size_t i=0;i<idx.size();){
        size_t j=i+1; while(j<idx.size() && same_word(idx[i],idx[j])) j++;
        const Occ& head=occ[idx[i]];
        uint32_t id=k++;
        rep_start_of_type.push_back(head.rep_start);
        rep_len_of_type.push_back(head.rep_len);
        stride_of_type.push_back(head.stride);
        term_of_type.push_back(head.terminal);
        freq_of_type.push_back((uint32_t)(j-i));
        owned += head.stride;
        if(head.terminal) terminal_type=id;
        // verify all occurrences in group have same stride and rep_len
        for(size_t q=i;q<j;q++){ const Occ&o=occ[idx[q]]; if(o.stride!=head.stride||o.rep_len!=head.rep_len||o.terminal!=head.terminal){cerr<<"inconsistent equal word at id "<<id<<"\n";return 1;} word_of_occ[idx[q]]=id; }
        // check SEP/TERM stats
        bool has_sep=false, has_term=false;
        for(uint32_t t=0;t<head.rep_len;t++){uint32_t v=S[head.rep_start+t]; if(v==SEP)has_sep=true; if(v==TERM)has_term=true;}
        if(has_sep){sep_types++; sep_occ += (j-i);} if(has_term) term_occ += (j-i);
        i=j;
    }
    if(terminal_type==UINT32_MAX){cerr<<"no terminal type\n";return 1;}
    // verify lexical IDs strictly increasing under comparator (idx sorted; groups distinct)
    // verify prefix-free of type words (content proper prefix)
    uint64_t prefix_bad=0; uint64_t prefix_bad_with_flag=0;
    for(uint32_t id=0;id+1<k;id++){
        uint32_t la=rep_len_of_type[id], lb=rep_len_of_type[id+1];
        const uint32_t* pa=S+rep_start_of_type[id]; const uint32_t* pb=S+rep_start_of_type[id+1];
        if(la<lb && equal(pa,pa+la,pb)) prefix_bad++;
    }
    // sanity: recompute start pos and validate frequencies/coverage
    uint64_t coverage=0; for(uint32_t id=0;id<k;id++) coverage += (uint64_t)stride_of_type[id]*freq_of_type[id];
    if(coverage!=N){cerr<<"coverage mismatch id sum "<<coverage<<" N "<<N<<"\n";return 1;}
    // write outputs: parse.u64 XSCIDS01, typemeta XSCTYP01, rep_len.bin, census (40), and stats
    mkdir(outdir.c_str(),0777);
    {
        unsigned w=col_width(k-1);
        vector<uint8_t> buf(64 + m*w, 0);
        memcpy(buf.data(),"XSCIDS01",8);
        uint64_t mm=m,kk=k,ww=w; memcpy(buf.data()+8,&mm,8); memcpy(buf.data()+16,&kk,8); memcpy(buf.data()+24,&ww,8);
        for(size_t i=0;i<m;i++){uint64_t v=word_of_occ[i]; memcpy(buf.data()+64+i*w,&v,w);}
        writefile(outdir+"/parse.u64",buf.data(),buf.size());
    }
    {
        uint64_t n=N; unsigned fw=col_width(m), sw=col_width(N);
        vector<uint8_t> buf(64 + (size_t)k*(fw+sw), 0);
        memcpy(buf.data(),"XSCTYP01",8);
        uint64_t kk=k,mm=m,nn=N,tt=terminal_type; uint64_t f64=fw,s64=sw;
        memcpy(buf.data()+8,&kk,8); memcpy(buf.data()+16,&mm,8); memcpy(buf.data()+24,&nn,8); memcpy(buf.data()+32,&tt,8); memcpy(buf.data()+40,&f64,8); memcpy(buf.data()+48,&s64,8);
        size_t off=64;
        for(uint32_t id=0;id<k;id++){uint64_t v=freq_of_type[id]; memcpy(buf.data()+off+id*fw,&v,fw);} off+=(size_t)k*fw;
        for(uint32_t id=0;id<k;id++){uint64_t v=stride_of_type[id]; memcpy(buf.data()+off+id*sw,&v,sw);}
        writefile(outdir+"/typemeta",buf.data(),buf.size());
    }
    // rep_len per type
    writefile(outdir+"/rep_len.bin",rep_len_of_type.data(),(size_t)k*4);
    // census 40 bytes: n,m,k,owned,max_id
    {uint64_t c[5]={(uint64_t)N,(uint64_t)m,(uint64_t)k,(uint64_t)owned,(uint64_t)(TERM)}; writefile(outdir+"/census",c,40);}
    // stats JSON-ish to stdout
    uint64_t parse_bytes=64+(uint64_t)m*col_width(k-1);
    uint64_t type_bytes=64+(uint64_t)k*(col_width(m)+col_width(N));
    cout<<"mode="<<mode<<" N="<<N<<" occurrences="<<m<<" types="<<k<<" owned_offsets="<<owned
        <<" expansion="<<(double)N/m<<" types_per_occ="<<(double)k/m
        <<" parse_bytes="<<parse_bytes<<" typemeta_bytes="<<type_bytes
        <<" metadata_bytes="<<(parse_bytes+type_bytes+40)
        <<" sep_occ="<<sep_occ<<" sep_types="<<sep_types<<" term_occ="<<term_occ
        <<" prefix_bad="<<prefix_bad<<" terminal_type="<<terminal_type<<"\n";
    return 0;
} catch(const exception&e){cerr<<"error "<<e.what()<<"\n";return 1;}
