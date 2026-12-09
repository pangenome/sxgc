#include "split.hpp"
#include "handoff.hpp"

template<class C> int study(const char* input,U n,fs::path dir,U j,U bits,std::string_view op,bool disk){
    if(disk){check(sizeof(C)==16 && j==8 && dir.is_absolute(),"cold handoff geometry");headroom("before_scan",U(52)<<30);}
    check(j && j<=8 && bits<=8*sizeof(C::hash) && fs::is_empty(dir),"size/team/output");
    printf("raw_bytes=%lu bits=%lu cell_bytes=%zu workers=%lu kernel=%.*s\n",n,bits,sizeof(C),j,int(op.size()),op.data());
    Clock time;File raw(input),ends(dir/"ends",true);check(n && n<=raw.size(),"raw length");
    Map text;text.open(raw,n);std::vector<DigitCounts> lanes(j);std::array<U,256> hist{};U max_id=0;
    U m=scan_cuts(text.bytes(),n,j,ends,hist,max_id,lanes);Map cuts;cuts.open(ends,m*8);Words words{text.bytes(),static_cast<const U*>(cuts.ptr),n};
    time.mark("trigger_scan");U step=ceildiv(m,j);auto stage=alloc<C>(m);lanes.assign(j,{});
    #pragma omp parallel for num_threads(j)
    for(U t=0;t<j;++t)for(U i=step*t;i<std::min(m,step*(t+1));++i){U h=words.hash(i);
        if(bits<64)h&=(U(1)<<bits)-1;C c{decltype(C::hash)(h),i};stage[i]=c;++lanes[t][high(c)>>56];}
    time.mark("hash_gather");std::unique_ptr<C[]> storage;File disk_cells;Map mapped;C* cells;
    if(disk){disk_cells=File(dir/"cells",true);reserve(disk_cells,"A cells",m*sizeof(C));mapped.open(disk_cells,m*sizeof(C),true);cells=static_cast<C*>(mapped.ptr);}
    else {storage=alloc<C>(m);cells=storage.get();}auto roots=starts(lanes);
    #pragma omp parallel for num_threads(j)
    for(U t=0;t<j;++t)for(U i=t*step;i<std::min(m,(t+1)*step);++i){C c=stage[i];cells[lanes[t][high(c)>>56]++]=c;}
    stage.reset();time.mark("A_root");
    if(disk){File(dir/"roots",true).write(0,&roots,sizeof roots);mapped.close();check(!fdatasync(disk_cells.fd),"A root sync");disk_cells.drop_cache(0,0,"private A cells");
        time.mark("A_publish_sync");headroom("before_cold_A",U(480)<<20);cold_handoff(input,dir,n);mapped.open(disk_cells,m*sizeof(C));cells=static_cast<C*>(mapped.ptr);
        time.mark("A_bounded_unit_return");headroom("before_B",U(52)<<30);}
    else {SplitRadix<C>(cells,std::max<U>(24,ceildiv(m,8*j)),j).sort(roots,j);time.mark("A_radix");}
    // After the forward passes the two file mappings are random-access resident operands.
    check(!madvise(text.ptr,n,MADV_NORMAL) && !madvise(cuts.ptr,8*m,MADV_NORMAL),"change source advice");
    auto types=alloc<Type>(m);std::array<std::vector<Lex>,256> staged;std::array<DigitCounts,256> lex_counts{};
    DigitCounts type_ends{};U groups=0,entangled=0,pairs=0,coll_groups=0,coll_rows=0,checks=0,verify_bytes=0,prefix_bytes=0;
    #pragma omp parallel for schedule(dynamic,1) num_threads(j) reduction(+:groups,entangled,pairs,coll_groups,coll_rows,checks,verify_bytes,prefix_bytes)
    for(int d=0;d<256;++d){U lo=begin_root(roots,d),nt=lo;auto& out=staged[d];out.reserve(roots[d]-lo);
        for(U i=lo,z;i<roots[d];i=z){U h=cells[i].hash,first=nt;++groups;
            for(z=i;z<roots[d] && cells[z].hash==h;++z){U ord=cells[z].ord;
                check(ord<m && (z==i || ord>cells[z-1].ord),"A ordinal order");U r=first;
                for(;r<nt;++r){++checks;if(!words.compare(ord,types[r].ord,0,verify_bytes))break;}
                if(r==nt){types[nt++]={h,ord,0,0,0};auto p=prefix_occurrence(words.text,n,words.pos(ord),words.end[ord],ord);
                    prefix_bytes+=std::min<U>(16,words.len(ord));out.push_back({r,p.k2,p.k1});++lex_counts[d][p.k1>>56];}++types[r].count;
            }
            check(z==roots[d] || cells[z].hash>h,"A hash order");U distinct=nt-first;
            if(distinct>1){++coll_groups;coll_rows+=z-i;entangled+=distinct;pairs+=distinct*(distinct-1)/2;}
        }type_ends[d]=nt;
    }
    time.mark("discover_exact_types");auto lex_roots=starts(lex_counts);U k=lex_roots.back();auto lex=alloc<Lex>(k);
    #pragma omp parallel for schedule(dynamic,1) num_threads(j)
    for(int d=0;d<256;++d){for(auto x:staged[d])lex[lex_counts[d][x.k1>>56]++]=x;std::vector<Lex>().swap(staged[d]);}
    time.mark("B_root");printf("records=%lu types=%lu hashes=%lu collision_groups=%lu collision_pairs=%lu entangled_types=%lu collision_rows=%lu discovery_comparisons=%lu discovery_operand_bytes=%lu prefix_bytes=%lu\n",m,k,groups,coll_groups,pairs,entangled,coll_rows,checks,verify_bytes,prefix_bytes);
    if(op=="race"){
        auto copy=alloc<Lex>(k);double best=1e100;std::string_view win;
        auto fingerprint=[&](const Lex* rows){U sum=0,xorval=0;
            #pragma omp parallel for reduction(+:sum) reduction(^:xorval) num_threads(j)
            for(U i=0;i<k;++i){auto x=rows[i];U h=x.k1^std::rotl(x.k2,23)^std::rotl(x.rank,41);
                h^=h>>30;h*=0xbf58476d1ce4e5b9ULL;h^=h>>27;h*=0x94d049bb133111ebULL;h^=h>>31;sum+=h;xorval^=h;}
            return std::pair(sum,xorval);};auto expected=fingerprint(lex.get());
        for(auto name:{"thin","ips4o","fastga"}){std::copy_n(lex.get(),k,copy.get());double s=omp_get_wtime();lexical_kernel(name,copy.get(),lex_roots,j);double wall=omp_get_wtime()-s;
            check(fingerprint(copy.get())==expected,"contestant key/handle multiset");printf("contestant=%s sec=%.6f sum=%lu xor=%lu\n",name,wall,expected.first,expected.second);check(std::is_sorted(copy.get(),copy.get()+k,before<Lex>),"contestant prefix order");if(wall<best){win=name;best=wall;}}
        op=win;printf("winner=%.*s\n",int(op.size()),op.data());time.mark("B_race_experiment");
    }
    lexical_kernel(op,lex.get(),lex_roots,j);time.mark("B_prefix");U tied=0,tied_groups=0,tied_rows=0,deep=0,deep_bytes=0,rank_inversions=0;
    #pragma omp parallel for schedule(dynamic,1) num_threads(j) reduction(+:tied,tied_groups,tied_rows,deep,deep_bytes,rank_inversions)
    for(int d=0;d<256;++d){U lo=begin_root(lex_roots,d);for(U i=lo,z;i<lex_roots[d];i=z){z=i+1;
        while(z<lex_roots[d] && lex[z].k1==lex[i].k1 && lex[z].k2==lex[i].k2)++z;
        if(z-i>1){tied+=z-i;++tied_groups;
            std::sort(lex.get()+i,lex.get()+z,[&](Lex a,Lex b){++deep;return words.compare(types[a.rank].ord,types[b.rank].ord,16,deep_bytes)<0;});
            for(U v=i;v<z;++v){tied_rows+=types[lex[v].rank].count;if(v>i && lex[v].rank<lex[v-1].rank)++rank_inversions;}}
    }}
    time.mark("B_exact_tails");printf("prefix_tied_types=%lu prefix_tied_groups=%lu prefix_tied_rows=%lu deep_comparisons=%lu tail_operand_bytes=%lu lexical_rank_inversions=%lu\n",tied,tied_groups,tied_rows,deep,deep_bytes,rank_inversions);
    if(disk)headroom("before_C",U(52)<<30);
    auto offsets=std::vector<U>(j+1);U stride=ceildiv(k,j);auto refs=alloc<Phrase>(k);
    #pragma omp parallel for num_threads(j)
    for(U t=0;t<j;++t){U v=0;for(U i=t*stride;i<std::min(k,(t+1)*stride);++i)v+=types[lex[i].rank].count;offsets[t+1]=v;}
    for(U t=0;t<j;++t)offsets[t+1]+=offsets[t];check(offsets[j]==m,"count coverage");
    #pragma omp parallel for num_threads(j)
    for(U t=0;t<j;++t){U v=offsets[t];for(U i=t*stride;i<std::min(k,(t+1)*stride);++i){auto& r=types[lex[i].rank];r.next=v;r.id=i;v+=r.count;U p=words.pos(r.ord);refs[i]={p,words.end[r.ord]-p,r.count};}}
    time.mark("C_lexical_spans");auto tape=alloc<U>(m),lists=alloc<U>(m);U resolution_calls=0,resolution_bytes=0;double resolution_worker_s=0;
    #pragma omp parallel for schedule(dynamic,1) num_threads(j) reduction(+:resolution_calls,resolution_bytes,resolution_worker_s)
    for(int d=0;d<256;++d){U lo=begin_root(roots,d),i=lo;
        for(U r=lo,z;r<type_ends[d];r=z){U h=types[r].hash;z=r+1;while(z<type_ends[d] && types[z].hash==h)++z;
            check(i<roots[d] && cells[i].hash==h,"merge cursor");
            if(z==r+1){auto& t=types[r];for(U q=0;q<t.count;++q){U ord=cells[i++].ord;tape[ord]=t.id;lists[t.next+q]=words.pos(ord);}}
            else {double s=omp_get_wtime();do {U ord=cells[i++].ord,v=r;for(;v<z;++v){++resolution_calls;if(!words.compare(ord,types[v].ord,0,resolution_bytes))break;}
                check(v<z,"unknown hash mate");auto& t=types[v];tape[ord]=t.id;lists[t.next++]=words.pos(ord);
            }while(i<roots[d] && cells[i].hash==h);resolution_worker_s+=omp_get_wtime()-s;}
        }check(i==roots[d],"merge coverage");}
    time.mark("C_merge");printf("merge_collision_calls=%lu merge_operand_bytes=%lu merge_collision_worker_s=%.6f\n",resolution_calls,resolution_bytes,resolution_worker_s);
    File tf(dir/"parse.u64",true),lf(dir/"lists",true),rf(dir/"phrases.ref",true);
    tf.write(0,tape.get(),8*m);lf.write(0,lists.get(),8*m);rf.write(0,refs.get(),24*k);
    check(!fdatasync(tf.fd) && !fdatasync(lf.fd) && !fdatasync(rf.fd),"sync outputs");time.mark("C_emit_sync");
    // Untimed exact inverse check: lexical spans + monotone raw positions must reconstruct the entire checked tape.
    types.reset();auto cursor=alloc<U>(k);U at=0;for(U id=0;id<k;++id){cursor[id]=at;check(at<m && lists[at]==refs[id].start,"list head");at+=refs[id].count;}check(at==m,"list coverage");
    for(U ord=0;ord<m;++ord){U id=tape[ord];check(id<k && cursor[id]<m && lists[cursor[id]++]==words.pos(ord),"postings vs ordinal tape");}
    at=0;for(U id=0;id<k;++id){at+=refs[id].count;check(at==cursor[id],"list count");}
    puts("all_postings_checked=1");profile("A",cells,roots,j);profile("B_radix_equivalent",lex.get(),lex_roots,j);
    return 0;
}
int main(int argc,char** argv){setvbuf(stdout,nullptr,_IOLBF,0);check_study_affinity();check(argc==7 || (argc==8 && std::string_view(argv[7])=="cold-A"),"split RAW BYTES EMPTY_DIR TEAM HASH_BITS thin|fastga|ips4o|race [cold-A]");
    std::string_view arg=argv[5];bool wide=arg.starts_with("wide:");if(wide)arg.remove_prefix(5);
    U bits=number(arg);return bits<=32 && !wide?study<Cell32>(argv[1],number(argv[2]),argv[3],number(argv[4]),bits,argv[6],argc==8):study<Cell64>(argv[1],number(argv[2]),argv[3],number(argv[4]),bits,argv[6],argc==8);}
