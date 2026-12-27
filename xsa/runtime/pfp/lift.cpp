// P (integer symbols), Q = PFP(P), inverse(Q) -> inverse(P).
// No RAW argument, SA(P) sort, or LCP required. Only dictionary offsets enter
// the finite-key sort. Occurrences are already ordered within each Q word.
#include "pages.hpp"
#include "lift_buckets.hpp"
#include "../shape_residency.hpp"
#include <optional>
#include "../rolling/pfp_trigger.hpp"
#include <omp.h>
#include <chrono>
#include <memory>

namespace pfp {
namespace {
constexpr U W=xsa_pfp::width;
struct Word { U start, stride, begin; }; // begin: first zero-based row of Q for this ID
struct Aligned { U start, next; };       // indexed by rank(Q)-1; next=0 is END
struct Offset { U word, off; };
struct Item { Offset at; U first; };    // first ID; reused as a list cursor *after* sorting
struct Cell { U count=0, mass=0, range=0; };
struct Range { U start, count=0, mass=0; };
struct Batch { std::vector<Offset> data; U used=0, sent=0; };
static_assert(sizeof(Offset)==16 && sizeof(Item)==24);
static_assert(sizeof(Word)==24 && sizeof(Aligned)==16 && sizeof(Cell)==24 && sizeof(Range)==24 && sizeof(Batch)==40);
// Per-lane destination sink for the parallel range expansion into the shared
// bounded destination buckets; the bucket layer reserves disjoint slots
// atomically and finish() scatters by target offset (order-independent).
struct BucketLane {
    LiftBuckets& b; U lane;
    void set(U target,U rank){ b.set(target,rank,lane); }
};

void fits(U required,U available,const char* what) {
    if (required>available) {
        std::fprintf(stderr,"pfp lift: %s required=%" PRIu64 " available=%" PRIu64 "\n",what,required,available);
        fail("insufficient ID lift budget");
    }
}
template<class T> struct Sequential {
    const File& f; U size; std::array<T,256> buf;
    T get(U i) {
        if (i%buf.size()==0) f.read(i*sizeof(T),buf.data(),std::min<U>(size-i,buf.size())*sizeof(T));
        return buf[i%buf.size()];
    }
};
struct View {
    const Census c;
    std::vector<Word> words;
    std::vector<Aligned> rows;
    unsigned qw=0,iw=0,fw=0,sw=0;U terminal=0;
    View(Census census,const File& refs,const File& q,const File& inv):
        c(census),words(c.k+1),rows(c.m,{c.n,0}) {
        struct stat st{};
        check(!fstat(refs.fd,&st) && S_ISREG(st.st_mode) && st.st_size>0,"expected regular typemeta input");
        uint8_t th[xsacol::HEADER];check(xsacol::pread_all(refs.fd,0,th,xsacol::HEADER),"read typemeta header");
        U tk,tm,tn,term;unsigned mfw,msw;
        check(xsacol::parse_type_header(th,tk,tm,tn,term,mfw,msw),
              "ID typemeta format: expected XSCTYP01 packed header (legacy phrases.ref refused)");
        check(tk==c.k && tm==c.m && tn==c.n && U(st.st_size)==xsacol::type_size(c.k,mfw,msw),"ID typemeta geometry");
        struct stat qst{};check(!fstat(q.fd,&qst) && S_ISREG(qst.st_mode) && qst.st_size>0,"expected regular ID tape input");
        uint8_t qh[xsacol::HEADER];check(xsacol::pread_all(q.fd,0,qh,xsacol::HEADER),"read ID tape header");
        U qm,qk;unsigned mqw;check(xsacol::parse_ids_header(qh,qm,qk,mqw),
              "ID parse.u64 format: expected XSCIDS01 packed header (legacy u64 tape refused)");
        check(qm==c.m && qk==c.k && U(qst.st_size)==xsacol::HEADER+c.m*U(mqw),"ID tape geometry");
        struct stat ist{};check(!fstat(inv.fd,&ist) && S_ISREG(ist.st_mode) && ist.st_size>0,"expected regular inverse input");
        uint8_t ih[xsacol::HEADER];check(xsacol::pread_all(inv.fd,0,ih,xsacol::HEADER),"read inverse header");
        U im;unsigned miw;check(xsacol::parse_inv_header(ih,im,miw),
              "ID inverse format: expected XSCINV01 packed header (legacy u64 inverse refused)");
        check(im==c.m && U(ist.st_size)==xsacol::HEADER+c.m*U(miw),"ID inverse geometry");
        qw=mqw;iw=miw;fw=mfw;sw=msw;terminal=term;
        xsacol::SeqPacked freq{refs.fd,xsacol::HEADER,c.k,fw};
        xsacol::SeqPacked stride{refs.fd,xsacol::type_stride_offset(c.k,fw),c.k,sw};
        U total=0,owned=0;
        for (U i=0;i<c.k;++i) {
            U s=stride.get(i),f=freq.get(i);
            check(s && s<=c.n && f && f<=c.m-total && s<=(c.n-owned)/f,"ID dictionary extent");
            bool term_i=(i==terminal);
            if (term_i) check(f==1,"repeated terminal word");
            else check(c.n>=s+W,"short ID overlap");
            words[i]={0,s,total};total+=f;owned+=s;
        }
        check(terminal<c.k && total==c.m && owned==c.owned,"ID dictionary census");
        words.back()={c.n,0,total};
        // Lexical names + exact frequencies give contiguous intervals. Scatter
        // the occurrence starts into the supplied ranks; do NOT sort them.
        xsacol::SeqPacked tape{q.fd,xsacol::HEADER,c.m,qw},rank{inv.fd,xsacol::HEADER,c.m,iw};
        U p=0,prev=0;
        for (U i=0;i<c.m;++i) {
            U id=tape.get(i),r=rank.get(i);check(id<c.k,"upper ID outside dictionary");
            auto w=words[id];
            check(r>w.begin && r<=words[id+1].begin && rows[r-1].start==c.n,"upper rank outside phrase interval or repeated");
            check(w.stride<=c.n-p && (id==terminal)==(i+1==c.m),"upper tape coverage/END");
            rows[r-1].start=p;if(prev)rows[prev-1].next=r;prev=r;p+=w.stride;
        }
        check(p==c.n,"short upper tape");
        for (U id=0;id<c.k;++id) {
            check(words[id].begin<c.m,"empty ID word interval");
            U start=rows[words[id].begin].start;
            words[id].start=start;
            if (id==terminal) check(start+words[id].stride==c.n,"terminal ID word extent");
            else check(start+words[id].stride<=c.n && c.n-start-words[id].stride>=W,"short ID overlap");
        }
    }
    template<class Visit> void offsets_range(Cache& ids,U lo,U hi,Visit visit) const {
        for (U id=lo;id<hi;++id) {
            auto w=words[id]; U mass=words[id+1].begin-w.begin;
            for (U off=0;off<w.stride;++off) visit(Offset{id,off},ids.token(w.start+off),mass);
        }
    }
    int compare(const Item& a,const Item& b,Cache& ids) const {
        if (a.first!=b.first) return a.first<b.first?-1:1;
        auto [i,x]=a.at; auto [j,y]=b.at; if (i==j && x==y) return 0;
        auto u=words[i],v=words[j]; bool ue=u.start+u.stride==c.n,ve=v.start+v.stride==c.n;
        U lu=u.stride-x+(ue?0:W),lv=v.stride-y+(ve?0:W);
        // Compare finite references in NUMERIC symbol order. Never read a
        // lower-level continuation here. A strict prefix can end at END.
        for (U h=1,common=std::min(lu,lv);h<common;++h) {
            U left=ids.token(u.start+x+h),right=ids.token(v.start+y+h);
            if (left!=right) return left<right?-1:1;
        }
        if (lu!=lv) return lu<lv?-1:1;
        return int(ue)-int(ve);
    }
    template<class Sink>
    bool expand(Item* a,Item* end,Cache& ids,Sink& out,U& rank,U& shared) const {
        while (a!=end) {
            Item* b=a+1;
            while (b!=end && !compare(*a,*b,ids)) ++b;
            if (b==a+1) {
                // One offset, possibly MANY occurrences, all already in order.
                auto [id,off]=a->at;
                for (U r=words[id].begin;r<words[id+1].begin;++r) out.set(rows[r].start+off,++rank);
            } else {
                // Same representative in different words. Destructively merge
                // just their sorted list heads, not a sort of their occurrences.
                ++shared;
                for (auto t=a;t!=b;++t) t->first=words[t->at.word].begin;
                auto later=[&](const Item& x,const Item& y){return rows[x.first].next>rows[y.first].next;};
                std::make_heap(a,b,later); U last=0;
                for (auto hi=b;hi!=a;) {
                    std::pop_heap(a,hi,later); auto& t=hi[-1]; auto row=rows[t.first];
                    if (row.next<=last) return false;
                    last=row.next;
                    out.set(row.start+t.at.off,++rank);
                    if (++t.first==words[t.at.word+1].begin) --hi;
                    else std::push_heap(a,hi,later);
                }
            }
            a=b;
        }
        return true;
    }
};

// Wall clock per phase. Lanes and units are reported from INSIDE the region:
// a stage that is handed 32 workers but runs a 2-lane team is slower, not
// parallel, and only the team size shows it.
struct Ticker {
    std::chrono::steady_clock::time_point t{std::chrono::steady_clock::now()};
    double lap() {
        auto now = std::chrono::steady_clock::now();
        double s = std::chrono::duration<double>(now - t).count();
        t = now; return s;
    }
};

void lift(const fs::path& input,const fs::path& child,const fs::path& dest,U workers,U memory,U cap) {
    File lower(input),q(child/"parse.u64"),refs(child/"typemeta"),inv(child/"inverse"),meta(child/"census");
    Ticker clock; double t_view=0,t_count=0,t_plan=0,t_route=0,t_sort=0,t_expand=0,t_finish=0;
    Census c{}; check(meta.size()==sizeof(c),"bad ID census wire"); meta.read(0,&c,sizeof(c));
    check(c.n && c.n<(U(1)<<43) && c.m && c.m<=c.n && c.k && c.k<=c.m && c.k<=c.owned && c.owned<=c.n,"bad ID census");
    struct stat lst{};check(!fstat(lower.fd,&lst) && S_ISREG(lst.st_mode) && lst.st_size>0,"expected regular lower tape input");
    uint8_t lh[xsacol::HEADER];check(xsacol::pread_all(lower.fd,0,lh,xsacol::HEADER),"read lower tape header");
    U lm,lk;unsigned lw;check(xsacol::parse_ids_header(lh,lm,lk,lw),
        "lower parse.u64 format: expected XSCIDS01 packed header (legacy u64 tape refused)");
    check(lm==c.n && U(lst.st_size)==xsacol::HEADER+c.n*U(lw),"ID lower tape geometry");
    unsigned inv_w=xsacol::col_width(c.n);U inv_bytes=xsacol::HEADER+c.n*U(inv_w);
    check(q.size()>=xsacol::HEADER && inv.size()>=xsacol::HEADER && refs.size()>=xsacol::HEADER,"ID column lengths");
    check(workers && workers<=U(omp_get_num_procs()) && workers<=xsa_limits::WORKERS,"invalid lift workers");
    // All live ancestors/child columns have ALREADY been deducted from cap.
    U wire=c.owned*sizeof(Offset); fits(wire+inv_bytes,cap,"postings + lower inverse bytes");
    unsigned bits=std::bit_width(c.max_id), cellbits=std::min(10u,bits);
    // Route write batches: 64 slots is the historical minimum and keeps tight
    // tests unchanged; larger grants amortize the per-range pwrite syscalls
    // (up to 4096 offsets = 64 KiB per batch) without changing offset order.
    U batch_items=std::clamp<U>(memory/(32*U(1024)*sizeof(Offset)),64,4096);
    U per_cell=sizeof(Cell)+sizeof(Range)+sizeof(Batch)+batch_items*sizeof(Offset);
    while (cellbits && (U(1)<<cellbits)*per_cell>memory/32) --cellbits;
    U ncells=U(1)<<cellbits;
    auto bin=[&](U id){check(id<=c.max_id,"invalid ID census maximum");return ncells==1?0:id>>(bits-cellbits);};
    // Charge upper navigation, routing/IO controls (incl. maximum #ranges and
    // the route batches), per-lane cell counts, caches and all sort slots
    // BEFORE allocating. This is the array dial, not an OS cache or OpenMP
    // stack limit.
    // Per-lane posting buffers write each range's exact extent in large
    // batches: one buffer set per lane inside a bounded fixed allowance.
    U route_buf=std::min<U>(64<<20,memory/16);
    U base=(64<<10)+workers*(16<<10)+ncells*per_cell
          +U(workers)*ncells*sizeof(Cell)+std::max(route_buf,U(workers)*ncells*sizeof(Offset))
          +(c.k+1)*sizeof(Word)+c.m*sizeof(Aligned);
    fits(base,memory,"upper navigation + controls"); U room=memory-base;
    // Cache pages hold the packed lower tape (lw bytes per symbol); Scatter
    // IdPages hold one U target per ordinal (PAGE/8 targets per page).
    // Compact tapes need a larger destination slab than their byte extent.
    U lower_pages=ceildiv(c.n*U(lw),PAGE);
    U id_pages=ceildiv(c.n,U(PAGE/8));
    U cp=std::min(lower_pages,std::max<U>(1,room/(3*workers*sizeof(Page))));
    U ip=std::min(id_pages,std::max<U>(1,room/(3*sizeof(IdPage))));
    // Spend the private read caches' combined grant on a single immutable P
    // when it fits. All lanes then read IDs directly, including during expand.
    U read_budget=workers*cp*sizeof(Page);
    U lower_bytes=xsacol::HEADER+c.n*U(lw);
    U resident_bytes=lower_bytes<=read_budget?lower_bytes:0;
    U fixed=base+(resident_bytes?resident_bytes:read_budget)+ip*sizeof(IdPage);
    fits(fixed+sizeof(Item),memory,"page caches + one slot");
    U slots=std::min(c.owned,(memory-fixed)/sizeof(Item));
    std::optional<Scatter> scatter;
    std::optional<LiftBuckets> buckets;
    // The resident Scatter slab needs one U per ordinal (8L bytes of payload)
    // regardless of the packed inverse width. Price that whole slab against
    // the room-third allowance BEFORE the id_pages cap, so a small, complete
    // slab is not misclassified as out of core. An incomplete slab would
    // evict and reload pages on every collision; use buckets when the whole
    // slab does not fit, and refuse a forced resident that cannot complete.
    U slab_bytes=8*c.n;
    U margin=memory-(shape_residency::usable(room/3)/sizeof(IdPage))*PAGE;
    auto shape=shape_residency::choose(slab_bytes,memory,margin,shape_residency::forced("XSA_PFP_LIFT_BUCKETS"));
    auto sink=LiftBuckets::layout(c.n,ip*sizeof(IdPage),inv_w,workers);
    if (shape.buckets) check(sink.batch,"insufficient destination bucket budget");
    else check(ip==id_pages,"incomplete ID inverse scatter slab (insufficient ID lift budget)");
    View view(c,refs,q,inv); t_view=clock.lap();
    // View consumed the child tape/typemeta/inverse exactly once (header and
    // sequential column reads); drop their page cache and descriptors before
    // the lower postings/sort working set grows.
    refs.drop_cache(0,0,"child typemeta"); q.drop_cache(0,0,"child parse"); inv.drop_cache(0,0,"child inverse");
    refs.close(); q.close(); inv.close();
    std::unique_ptr<uint8_t[]> tape;
    if (resident_bytes) {
        tape=std::make_unique_for_overwrite<uint8_t[]>(c.n*U(lw));
        lower.read(xsacol::HEADER,tape.get(),c.n*U(lw));
    }
    std::vector<Cache> caches; caches.reserve(workers);
    for (U j=0;j<workers;++j) caches.push_back({lower,c.n,lw,xsacol::HEADER,std::vector<Page>(resident_bytes?0:cp),tape.get()});
    std::vector<Cell> cells(ncells),lane_cells(U(workers)*ncells); U counted=0,routed=0,loaded=0;
    // Balanced word-ID cuts by owned offset mass, then per-lane cell sums.
    // Integer count/mass addition is order-independent; the plan and every
    // later route/sort order stay exactly the serial one.
    std::vector<U> cuts(U(workers)+1,0);
    {
        U cum=0,lane=1;
        for (U id=0;id<c.k && lane<U(workers);++id) {
            cum+=view.words[id].stride;
            while (lane<U(workers) && cum>=c.owned*lane/U(workers)) {cuts[lane]=id+1;++lane;}
        }
        for (U j=lane;j<U(workers);++j) cuts[j]=c.k;
        cuts[U(workers)]=c.k;
        #pragma omp parallel for schedule(static) num_threads(workers) if(workers>1)
        for (U j=0;j<U(workers);++j) {
            Cell* local=lane_cells.data()+j*ncells;
            view.offsets_range(caches[j],cuts[j],cuts[j+1],[&](Offset,U token,U f){
                auto& cell=local[bin(token)];++cell.count;cell.mass+=f;
            });
        }
        for (U j=0;j<U(workers);++j) {
            const Cell* local=lane_cells.data()+j*ncells;
            for (U c=0;c<ncells;++c) {
                cells[c].count+=local[c].count; cells[c].mass+=local[c].mass;
                counted+=local[c].count;
            }
        }
    }
    t_count=clock.lap();
    // Ranges are contiguous cell groups that own at least a goal share of the
    // posting extent and at most one wave's slots. A wave takes up to the full
    // team of ranges, so every range expands on its own lane; the balanced goal
    // keeps the last wave from collapsing to a single serial range.
    std::vector<Range> ranges; ranges.reserve(ncells); U extent=0,mass=0,nonzero=0;
    for (const auto& cell:cells) if (cell.count) ++nonzero;
    {
        const U waves=ceildiv(c.owned,slots);
        const U per_wave=ceildiv(nonzero,U(workers));
        const U want=waves>=per_wave?nonzero:std::max<U>(1,waves*U(workers));
        const U goal=std::max<U>(1,ceildiv(c.owned,want));
        for (auto& cell:cells) if (cell.count) {
            fits(cell.count,slots,"largest ID cell (descriptor slots)");
            if (ranges.empty() || ranges.back().count>=goal || ranges.back().count+cell.count>slots)
                ranges.push_back({extent});
            cell.range=ranges.size()-1; ranges.back().count+=cell.count; ranges.back().mass+=cell.mass;
            extent+=cell.count; mass+=cell.mass;
        }
    }
    t_plan=clock.lap();
    check(extent==c.owned && counted==extent && mass==c.n,"ID range census");
    // Every lane routes its contiguous ID slice straight into its own disjoint
    // extent of each range; lane order is ID order, so the posting file bytes
    // are the serial lane's exact order.
    File post(child/"lift.offsets",true);
    {
        const U nr=ranges.size();
        std::vector<U> lane_range(U(workers)*nr,0),lane_at(U(workers)*nr,0);
        for (U j=0;j<U(workers);++j) {
            const Cell* local=lane_cells.data()+j*ncells;
            for (U c=0;c<ncells;++c) if (local[c].count)
                lane_range[j*nr+cells[c].range]+=local[c].count;
        }
        for (U i=0;i<nr;++i) {
            U acc=0;
            for (U j=0;j<U(workers);++j) { lane_at[j*nr+i]=acc; acc+=lane_range[j*nr+i]; }
            check(acc==ranges[i].count,"short ID range");
        }
        const U lane_buf=std::max<U>(1,route_buf/(U(workers)*nr*sizeof(Offset)));
        std::vector<U> lane_routed(U(workers),0);
        #pragma omp parallel for schedule(static) num_threads(workers) if(workers>1)
        for (U j=0;j<U(workers);++j) {
            std::vector<Offset> buf(nr*lane_buf);
            std::vector<U> cursor(nr),used(nr,0);
            for (U i=0;i<nr;++i) cursor[i]=lane_at[j*nr+i];
            U seen=0;
            auto flush=[&](U i){
                if(used[i]) {
                    post.write((ranges[i].start+cursor[i])*sizeof(Offset),buf.data()+i*lane_buf,used[i]*sizeof(Offset));
                    cursor[i]+=used[i]; used[i]=0;
                }
            };
            view.offsets_range(caches[j],cuts[j],cuts[j+1],[&](Offset x,U token,U){
                U i=cells[bin(token)].range; auto* b=buf.data()+i*lane_buf;
                b[used[i]++]=x; ++seen;
                if(used[i]==lane_buf) flush(i);
            });
            for (U i=0;i<nr;++i) {
                flush(i);
                check(cursor[i]==lane_at[j*nr+i]+lane_range[j*nr+i],"short ID range");
            }
            lane_routed[j]=seen;
        }
        for (U j=0;j<U(workers);++j) routed+=lane_routed[j];
    }
    t_route=clock.lap();
    check(routed==extent && post.size()==wire,"ID posting extent");
    shape_residency::journal("lift",shape,slab_bytes,memory,margin,inv_bytes+sink.bytes(),
        "inverse_bytes="+std::to_string(inv_bytes)+" sink_arrays="+std::to_string(sink.bytes()));
    File inverse(dest,true); inverse.resize(xsacol::HEADER+8*c.n);
    {
        uint8_t ih[xsacol::HEADER];xsacol::inv_header(ih,c.n,inv_w);
        check(xsacol::pwrite_all(inverse.fd,0,ih,xsacol::HEADER),"write inverse header");
    }
    if (shape.buckets) buckets.emplace(inverse,c.n,sink,inv_w,xsacol::HEADER);
    else {
        // The slab holds one value per ordinal and set() writes every one
        // exactly once; default-initialized storage avoids zero-filling it.
        std::unique_ptr<IdPage[]> slab(new IdPage[ip]);
        scatter.emplace(inverse,c.n,inv_w,xsacol::HEADER,std::move(slab),ip);
    }
    U rank=0,shared=0; std::unique_ptr<Item[]> arena(new Item[slots]); omp_set_dynamic(0);
    std::vector<double> lane_wall(workers); U waves=0,team_seen=0,expand_team_seen=0; int expand_lanes_max=0;
    for (U lo=0,hi=lo;lo<ranges.size();lo=hi) {
        // Per-wave lane prefix: one scan, dynamic size = actual ranges this wave.
        std::vector<U> at(workers+1,0);U used=0;int nr=0;hi=lo;
        while (hi<ranges.size() && U(nr)<workers) {
            U count=ranges[hi].count;if (count>slots-used) break;
            used+=count;at[nr+1]=used;++nr;++hi;
        }
        at.resize(U(nr)+1);check(nr>0,"empty ID range wave");
        // A range is no longer one lane's private work. Every range in the wave
        // takes at least one lane, then the remaining lanes go to the ranges with
        // the largest mass per lane, so one oversized range cannot idle the team.
        // Each lane sorts a CONTIGUOUS slice; the owner merges the slices back in
        // lane order below, which is the same total order one lane produced.
        std::vector<U> per(nr,1);
        for (U spare=workers>U(nr)?workers-U(nr):0;spare;--spare) {
            int worst=-1;double best=0;
            for (int i=0;i<nr;++i) { double m=double(ranges[lo+i].count)/double(per[i]);
                if (m>best && per[i]<ranges[lo+i].count) {best=m;worst=i;} }
            if (worst<0) break;
            ++per[worst];
        }
        U total_lanes=0;for (int i=0;i<nr;++i) total_lanes+=per[i];
        std::vector<std::array<U,3>> plan(total_lanes);std::vector<U> first(nr);int lanes=0;
        for (int i=0;i<nr;++i) { first[i]=U(lanes);U c=ranges[lo+i].count;
            for (U k=0;k<per[i];++k) { U b=c*k/per[i],e=c*(k+1)/per[i]; plan[lanes++]={U(i),b,e-b}; } }
        check(U(lanes)==total_lanes && total_lanes<=workers,"ID lane plan extent");
        double t_lane=0;
        std::fill(lane_wall.begin(),lane_wall.end(),0.0);
        #pragma omp parallel for num_threads(lanes) schedule(static,1) if(lanes>1)
        for (int j=0;j<lanes;++j) {
            auto t0=std::chrono::steady_clock::now();
            auto [ri,from,take_all]=plan[j];
            auto r=ranges[lo+ri];auto& cache=caches[j];auto* work=arena.get()+at[ri]+from;std::array<Offset,256> buf;
            for (U i=0;i<take_all;) {
                U take=std::min<U>(buf.size(),take_all-i);post.read((r.start+from+i)*sizeof(Offset),buf.data(),take*sizeof(Offset));
                for (U z=0;z<take;++z) {auto x=buf[z];work[i++]={x,cache.token(view.words[x.word].start+x.off)};}
            }
            std::sort(work,work+take_all,[&](const Item& a,const Item& b){return view.compare(a,b,cache)<0;});
            lane_wall[j]=std::chrono::duration<double>(std::chrono::steady_clock::now()-t0).count();
            if (j==0) team_seen+=U(omp_get_num_threads());
        }
        t_lane=clock.lap(); t_sort+=t_lane; ++waves;
        // This wave's posting slice is consumed exactly once by the arena
        // load; release its page cache before the next wave's sort/expand.
        {
            U from=ranges[lo].start;
            U count=ranges[hi-1].start+ranges[hi-1].count-from;
            post.drop_cache(from*sizeof(Offset),count*sizeof(Offset),"lift postings wave");
        }
        loaded+=at[nr];
        // Slices of one range are adjacent in the arena, so merging them in lane
        // order restores exactly the single-lane sorted range. Equal representatives
        // are resolved by next rank inside expand(), never by their incoming order.
        // Ranges are independent: merge them concurrently with their own caches.
        std::vector<std::vector<U>> edges(nr);
        for (int i=0;i<nr;++i) {
            edges[i].assign(per[i]+1,0);
            for (U k=0;k<per[i];++k) edges[i][k+1]=edges[i][k]+plan[first[i]+k][2];
        }
        #pragma omp parallel for num_threads(nr) schedule(static,1) if(nr>1)
        for (int i=0;i<nr;++i) {
            Cache& cache=caches[i];
            auto cmp=[&](const Item& a,const Item& b){return view.compare(a,b,cache)<0;};
            auto& edge=edges[i];
            // Bottom-up merge of the sorted slices: O(n log lanes) comparisons,
            // not the O(n lanes) a left fold would pay on the hot range.
            for (U step=1;step<per[i];step*=2) for (U k=0;k<per[i];k+=2*step) {
                U mid=edge[k+step],end=edge[std::min<U>(k+2*step,per[i])];
                if (edge[k]<mid && mid<end)
                    std::inplace_merge(arena.get()+at[i]+edge[k],arena.get()+at[i]+mid,arena.get()+at[i]+end,cmp);
            }
        }
        // Single owner of destination ordering. Adjacent ranges never split a
        // first ID, hence never split an equality group; no cross-range merge.
        // Each range emits exactly ranges[i].mass ranks, so its starting rank is
        // a fixed prefix of earlier ranges. Both the complete resident slab and
        // the bounded per-lane bucket reservations store every ordinal once, so
        // ranges in a wave scatter concurrently with the same sorted order and
        // the same tie/merge semantics.
        int expand_lanes=1, expand_team=1;
        if (!buckets) check(scatter && scatter->complete,"incomplete ID inverse scatter slab (insufficient ID lift budget)");
        std::vector<U> base(nr+1,0);
        for (int i=0;i<nr;++i) base[i+1]=base[i]+ranges[lo+i].mass;
        U wave_before=rank;
        std::vector<U> shared_at(nr,0);
        std::vector<uint8_t> bad(nr,0);
        expand_lanes=expand_team=nr>1?nr:1;
        #pragma omp parallel for num_threads(expand_lanes) schedule(static,1) if(expand_lanes>1)
        for (int i=0;i<nr;++i) {
            if (i==0) expand_team=omp_get_num_threads();
            U local=wave_before+base[i], local_shared=0;
            bool ok;
            if (buckets) {
                BucketLane sink{*buckets,U(i)};
                ok=view.expand(arena.get()+at[i],arena.get()+at[i+1],caches[i],sink,local,local_shared);
            } else {
                ok=view.expand(arena.get()+at[i],arena.get()+at[i+1],caches[i],*scatter,local,local_shared);
            }
            if (!ok) bad[i]=1;
            else if (local-(wave_before+base[i])!=ranges[lo+i].mass) bad[i]=2;
            shared_at[i]=local_shared;
        }
        for (int i=0;i<nr;++i) {
            check(bad[i]!=1,"unordered or duplicate continuation rank");
            check(bad[i]!=2,"wrong induced ID range mass");
            shared+=shared_at[i];
        }
        rank=wave_before+base[nr];
        if (buckets) buckets->flush_partial(U(nr));
        expand_team_seen+=U(expand_team);
        expand_lanes_max=std::max(expand_lanes_max,expand_lanes);
        double t_exp=clock.lap(); t_expand+=t_exp;
        {   double worst=0,sum=0; U nonempty=0,units=0;
            std::fprintf(stderr,"PFP_LIFT_LANES wave=%" PRIu64 " requested=%" PRIu64 " lanes=%d units=",waves,workers,lanes);
            for (int j=0;j<lanes;++j) {
                std::fprintf(stderr,"%s%" PRIu64,j?",":"",plan[j][2]);
                if (plan[j][2]) ++nonempty;
                units+=plan[j][2]; worst=std::max(worst,lane_wall[j]); sum+=lane_wall[j];
            }
            std::fprintf(stderr," slots=%" PRIu64 " ranges=%d wave_units=%" PRIu64 " nonempty_lanes=%" PRIu64
                " lane_wall_max=%.3f lane_wall_mean=%.3f sort_wall=%.3f expand_wall=%.3f"
                " expand_lanes=%d expand_team=%d\n",
                slots,nr,units,nonempty,worst,lanes?sum/lanes:0.0,t_lane,t_exp,expand_lanes,expand_team);
        }
    }
    if (buckets) buckets->finish(); else scatter->finish();
    lower.drop_cache(0,0,"lower tape");
    inverse.resize(inv_bytes);
    t_finish=clock.lap(); check(loaded==extent && rank==c.n,"ID lift coverage");
    post.close();check(fs::remove(child/"lift.offsets"),"retire ID postings");
    std::fprintf(stderr,"PFP_LIFT_TIME view=%.3f count=%.3f plan=%.3f route=%.3f sort=%.3f expand=%.3f finish=%.3f"
        " total=%.3f waves=%" PRIu64 " team_sum=%" PRIu64 " expand_team_sum=%" PRIu64
        " expand_lanes_max=%d ranges=%zu slots=%" PRIu64 " extent=%" PRIu64 " workers=%" PRIu64 "\n",
        t_view,t_count,t_plan,t_route,t_sort,t_expand,t_finish,
        t_view+t_count+t_plan+t_route+t_sort+t_expand+t_finish,waves,team_seen,expand_team_seen,expand_lanes_max,
        ranges.size(),slots,extent,workers);
    std::fprintf(stderr,"PFP_LIFT lower=%" PRIu64 " upper=%" PRIu64 " words=%" PRIu64 " ranges=%zu slots=%" PRIu64
        " counted=%" PRIu64 " routed=%" PRIu64 " ordered=%" PRIu64 " shared_groups=%" PRIu64 " ranks=%" PRIu64
        " posting_bytes=%" PRIu64 " array_bound=%" PRIu64 " base=%" PRIu64 " memory=%" PRIu64
        " lower_resident_bytes=%" PRIu64
        " slab_pages=%" PRIu64 " slab_pages_needed=%" PRIu64 " slab_complete=%u"
        " slab_evictions=%" PRIu64 " slab_reloads=%" PRIu64 "\n",
        c.n,c.m,c.k,ranges.size(),slots,counted,routed,loaded,shared,rank,wire,fixed+slots*sizeof(Item),base,memory,resident_bytes,
        scatter?scatter->page_count:U(0),id_pages,unsigned(scatter&&scatter->complete),
        scatter?scatter->evictions:U(0),scatter?scatter->reloads:U(0));
}
}
}
int main(int argc,char** argv) try {
    using namespace pfp;
    check(argc==7,"usage: pfp_lift LOWER.u64 UPPER_COLUMNS NEW_INVERSE WORKERS SORT_BYTES FREE_SCRATCH_BYTES");
    lift(argv[1],argv[2],argv[3],number(argv[4]),number(argv[5]),number(argv[6]));return 0;
} catch (const std::exception& e) { pfp::fail(e.what()); }
