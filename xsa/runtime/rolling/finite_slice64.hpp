#pragma once
// Exact row-addressable slice lab primitive.
//
// The compact cut state is built in ONE planning pass over a job whose ordered
// slots were already produced by order().  It is not a new order format: the
// slot array is borrowed, never copied.  slice_emit() needs that ordered array
// for an ordinary job, and needs to scan candidate descriptors for an exact
// job.  The measured consequence is documented in
// gates/receipts/pfp-scale/range-native-proof/slice-primitive/.
#include "finite_emit64.hpp"
namespace finiteemit {

// Exact successor-span lookup used by the range-restricted primitives.  The
// production exact_windows() path already relies on this orientation:
// v.successor(r) is strictly increasing over a descriptor's [head,end).
inline U successor_lower_bound(const rawview::View& v,U head,U end,U rank,U* probes=nullptr){
 U lo=head,hi=end,steps=0;
 while(lo<hi){const U mid=lo+(hi-lo)/2;++steps;if(v.successor(mid)<rank)lo=mid+1;else hi=mid;}
 if(probes)*probes+=steps;
 return lo;
}

// Build a compact sorted union-run list from a descriptor set.  This is a
// one-time planning operation: it examines each descriptor occurrence once,
// then drains the same Marks union production uses.  Query slices only touch
// the selected rank runs.
inline U SliceRunIndex::add(const rawview::View& v,const std::vector<U>& heads,Marks& marks,U group,bool exact){
 const U offset=runs.size();U previous=0;bool first=true;
 for(U head:heads){const U end=v.after_head(head);for(U r=head;r<end;++r)marks.add(v.successor(r));}
 if(offset==runs.size()){
  // Do not call drain on an empty Marks: non-empty groups always insert below.
  // A group with zero successors has an empty run list.
  bool any=false;for(U head:heads){if(v.after_head(head)>head){any=true;break;}}
  if(!any){if(exact){exact_offset=offset;exact_count=0;}else{group_first.push_back(group);group_offset.push_back(offset);group_count.push_back(0);}return 0;}
 }
 marks.drain([&](U rank){
  if(first || rank!=previous+1){runs.push_back(RankRun{rank,rank});first=false;}
  else runs.back().hi=rank;
  previous=rank;
 });
 const U count=U(runs.size())-offset;
 if(exact){exact_offset=offset;exact_count=count;}
 else{group_first.push_back(group);group_offset.push_back(offset);group_count.push_back(count);}
 return count;
}

template<class RouteT,class ViewT>
inline std::vector<SliceGroup> EmitT<RouteT,ViewT>::slice_groups(U job_index,const Job& job,const Slot* a)const{
 (void)job_index;
 std::vector<SliceGroup> out;
 if(job.exact || !job.d)return out;
 need(a,"ordinary slice needs ordered slots");
 const U known=std::max<U>(skip(job.band),job.depth);
 U row=0;
 for(U i=0;i<job.d;){
  Span key=span(a[i]);U j=i+1;
  while(j<job.d && a[j].k1==a[i].k1 && a[j].k2==a[i].k2 && !suffix_less(key,span(a[j]),known))++j;
  U rows=0;
  if(j==i+1){const U r=unpack(a[i]).first;rows=v.after_head(r)-r;}
  else for(U k=i;k<j;++k){const U r=unpack(a[k]).first;rows+=v.after_head(r)-r;}
  out.push_back(SliceGroup{i,j,row,rows,j==i+1?1u:2u,key});
  row+=rows;i=j;
 }
 need(row==job.rows,"slice group row coverage");
 return out;
}

// Build the compact state at every requested local row offset.  `cuts` must be
// sorted.  For ordinary jobs the caller supplies the one order() result; for
// exact jobs `a` is unused.  The function never calls order().
template<class RouteT,class ViewT>
inline std::vector<SliceCutState> EmitT<RouteT,ViewT>::slice_cuts(U job_index,const Job& job,const Slot* a,
    Span job_prev,const std::vector<U>& cuts,Marks& marks)const{
 std::vector<SliceCutState> out(cuts.size());
 if(cuts.empty())return out;
 for(size_t i=0;i<cuts.size();++i){
  need(cuts[i]<=job.rows,"slice cut beyond job");
  if(i)need(cuts[i-1]<=cuts[i],"slice cuts must be sorted");
 }
 const U known=std::max<U>(skip(job.band),job.depth);
 if(job.exact){
  const Span key=job.anchor;
  need(!key.terminal && key.len>8,"shared EOF/short exact key");
  const U left=key.len-8;
  for(size_t i=0;i<cuts.size();++i){
   SliceCutState st;st.at=cuts[i];st.skip=cuts[i];st.key=key;st.prev=job_prev;
   st.known=known;st.h0=seam(job_prev,key);st.group_row=0;st.group_rows=job.rows;
   st.kind=plan.local_passes?4:0;st.rank_lo=0;st.previous_rank=0;st.desc=0;st.off=0;st.z=0;
   out[i]=st;
  }
  if(plan.local_passes){
   // One ranks-window pass: Marks is the same union exact_windows() builds
   // window by window.  We record the successor rank at each selected cut.
   U num=0;
   plan.visit(job,[&](U head,U,U,Span s){need(!cmp(s,key),"nonuniform rank-window class");
    const U end=v.after_head(head);++slice_seed_desc;
    for(U r=head;r<end;++r){const U rank=v.successor(r);marks.add(rank);++num;++slice_seed_rows_scanned;}});
   need(num==job.rows,"exact rank-window row coverage");
   size_t ci=0;U idx=0,previous=0;
   marks.drain([&](U rank){
    while(ci<cuts.size() && cuts[ci]==idx){out[ci].rank_lo=rank;out[ci].previous_rank=previous;++ci;}
    previous=rank;++idx;
   });
   while(ci<cuts.size() && cuts[ci]==job.rows){out[ci].rank_lo=0;out[ci].previous_rank=previous;++ci;}
   need(ci==cuts.size() && idx==job.rows,"exact rank-window cut coverage");
   for(auto& st:out)st.kind=4;
   return out;
  }
  // plan.local_passes=false: exact jobs use union_group semantics.  Reproduce
  // its small-list/Marks split in plan.visit order.
  std::array<U,16> small{};std::array<unsigned,16> begin{},end_at{};unsigned streams=0;U num=0;
  auto feed=[&](auto add){plan.visit(job,[&](U head,U,U,Span s){need(!cmp(s,key),"nonuniform bypass class");add(head);});};
  feed([&](U head){
   const U first=num,end=v.after_head(head);++slice_seed_desc;
   for(U r=head;r<end;++r){const U s=v.successor(r);++slice_seed_rows_scanned;
    if(num<small.size())small[num]=s;
    else{if(num==small.size())for(U t:small){marks.add(t);++slice_work_marks;}marks.add(s);++slice_work_marks;}++num;}
   if(num<=small.size()){begin[streams]=unsigned(first);end_at[streams]=unsigned(num);++streams;}
  });
  need(num==job.rows,"exact union row coverage");
  if(num<=small.size()){
   U cur=0,previous=0;size_t ci=0;
   while(ci<cuts.size()){
    const U target=cuts[ci];
    while(cur<target){unsigned best=streams;for(unsigned j=0;j<streams;++j)
     if(begin[j]<end_at[j] && (best==streams || small[begin[j]]<small[begin[best]]))best=j;
     need(best!=streams,"short exact small union");previous=small[begin[best]++];++cur;}
    out[ci].kind=5;out[ci].streams=streams;out[ci].small=small;out[ci].begin=begin;out[ci].end=end_at;
    out[ci].previous_rank=previous;out[ci].skip=cur;
    if(cur<num){unsigned best=streams;for(unsigned j=0;j<streams;++j)
     if(begin[j]<end_at[j] && (best==streams || small[begin[j]]<small[begin[best]]))best=j;
     need(best!=streams,"short exact small union");out[ci].rank_lo=small[begin[best]];}
    else out[ci].rank_lo=0;
    ++ci;
   }
   return out;
  }
  size_t ci=0;U idx=0,previous=0;
  marks.drain([&](U rank){
   while(ci<cuts.size() && cuts[ci]==idx){out[ci].kind=6;out[ci].rank_lo=rank;out[ci].previous_rank=previous;++ci;}
   previous=rank;++idx;
  });
  while(ci<cuts.size() && cuts[ci]==job.rows){out[ci].kind=6;out[ci].rank_lo=0;out[ci].previous_rank=previous;++ci;}
  need(ci==cuts.size() && idx==job.rows,"exact marks cut coverage");
  return out;
 }

 need(a,"ordinary slice needs ordered slots");
 const auto groups=slice_groups(job_index,job,a);
 if(groups.empty()){
  for(auto& st:out){st.kind=0;st.at=0;st.skip=0;st.prev=job_prev;st.key=Span{};}
  return out;
 }
 size_t ci=0;Span prev_key=job_prev;
 for(size_t gi=0;gi<groups.size();++gi){
  const SliceGroup& g=groups[gi];
  const U group_end=g.row+g.rows;
  const size_t first_cut=ci;
  while(ci<cuts.size() && cuts[ci]<group_end)++ci;
  const size_t end_cut=ci;
  if(first_cut<end_cut){
   const U known_group=known;
   for(size_t k=first_cut;k<end_cut;++k){
    SliceCutState st;st.at=cuts[k];st.group_first=g.first;st.group_end=g.end;
    st.group_row=g.row;st.group_rows=g.rows;st.skip=cuts[k]-g.row;
    st.known=known_group;st.prev=prev_key;st.key=g.key;st.h0=seam(prev_key,g.key);
    out[k]=st;
   }
   if(g.kind==1){
    const U r=unpack(a[g.first]).first,off=unpack(a[g.first]).second;
    for(size_t k=first_cut;k<end_cut;++k){
     out[k].kind=1;out[k].desc=r;out[k].off=off;out[k].z=r+out[k].skip;
     out[k].previous_rank=0;out[k].rank_lo=0;
    }
   }else if(g.rows<=16){
    // Small ordinary tie: rebuild the <=16-way merge once and record the
    // exact per-stream cursor at every cut in this group.
    std::array<U,16> small{};std::array<unsigned,16> begin{},end_at{};unsigned streams=0;U num=0;
    for(U k=g.first;k<g.end;++k){
     const U head=unpack(a[k]).first,first=num,end=v.after_head(head);++slice_seed_desc;
     for(U r=head;r<end;++r){const U s=v.successor(r);need(num<small.size(),"small ordinary union overflow");
      small[num]=s;++num;++slice_seed_rows_scanned;}
     begin[streams]=unsigned(first);end_at[streams]=unsigned(num);++streams;
    }
    need(num==g.rows,"small ordinary group rows");
    U cur=0,previous=0;size_t k=first_cut;
    while(k<end_cut){
     const U target=out[k].skip;
     while(cur<target){unsigned best=streams;for(unsigned j=0;j<streams;++j)
      if(begin[j]<end_at[j] && (best==streams || small[begin[j]]<small[begin[best]]))best=j;
      need(best!=streams,"short ordinary small union");previous=small[begin[best]++];++cur;}
     U next_rank=0;
     if(cur<num){unsigned best=streams;for(unsigned j=0;j<streams;++j)
      if(begin[j]<end_at[j] && (best==streams || small[begin[j]]<small[begin[best]]))best=j;
      need(best!=streams,"short ordinary small union");next_rank=small[begin[best]];}
     for(;k<end_cut && out[k].skip==cur;++k){
      out[k].kind=2;out[k].streams=streams;out[k].small=small;out[k].begin=begin;out[k].end=end_at;
      out[k].previous_rank=previous;out[k].rank_lo=next_rank;
     }
     // One simulated row advances all cuts that name the next row.
     if(k<end_cut){unsigned best=streams;for(unsigned j=0;j<streams;++j)
      if(begin[j]<end_at[j] && (best==streams || small[begin[j]]<small[begin[best]]))best=j;
      need(best!=streams,"short ordinary small union");previous=small[begin[best]++];++cur;}
    }
   }else{
    // Large ordinary tie: the compact state is the next successor rank.  A
    // worker must still rebuild the group's Marks set to enumerate the rows
    // after it; that missing select index is the measured blocker.
    U num=0;
    for(U k=g.first;k<g.end;++k){
     const U head=unpack(a[k]).first,end=v.after_head(head);++slice_seed_desc;
     for(U r=head;r<end;++r){marks.add(v.successor(r));++num;++slice_seed_rows_scanned;++slice_work_marks;}
    }
    need(num==g.rows,"large ordinary group rows");
    size_t k=first_cut;U idx=0,previous=0;
    marks.drain([&](U rank){
     while(k<end_cut && out[k].skip==idx){out[k].kind=3;out[k].rank_lo=rank;out[k].previous_rank=previous;++k;}
     previous=rank;++idx;
    });
    while(k<end_cut && out[k].skip==idx){out[k].kind=3;out[k].rank_lo=0;out[k].previous_rank=previous;++k;}
    need(k==end_cut && idx==g.rows,"large ordinary cut coverage");
   }
  }
  prev_key=g.key;
 }
 // The only remaining cut is job.rows (a boundary cut is owned by the group
 // that starts there, not by the group that ends there).
 if(ci<cuts.size()){
  need(ci+1==cuts.size() && cuts[ci]==job.rows,"slice cut coverage");
  const SliceGroup& g=groups.back();
  SliceCutState st;st.at=job.rows;st.group_first=g.first;st.group_end=g.end;
  st.group_row=g.row;st.group_rows=g.rows;st.skip=g.rows;st.known=known;
  st.prev=groups.size()>1?groups[groups.size()-2].key:job_prev;st.key=g.key;
  st.h0=seam(st.prev,g.key);st.rank_lo=0;
  if(g.kind==1){
   const U r=unpack(a[g.first]).first,off=unpack(a[g.first]).second;
   st.kind=1;st.desc=r;st.off=off;st.z=r+g.rows;st.previous_rank=0;
  }else if(g.rows<=16){
   std::array<U,16> small{};std::array<unsigned,16> begin{},end_at{};unsigned streams=0;U num=0;
   for(U k=g.first;k<g.end;++k){
    const U head=unpack(a[k]).first,first=num,end=v.after_head(head);++slice_seed_desc;
    for(U r=head;r<end;++r){small[num]=v.successor(r);++num;++slice_seed_rows_scanned;}
    begin[streams]=unsigned(first);end_at[streams]=unsigned(num);++streams;
   }
   U previous=0;
   for(U cur=0;cur<num;++cur){unsigned best=streams;for(unsigned j=0;j<streams;++j)
    if(begin[j]<end_at[j] && (best==streams || small[begin[j]]<small[begin[best]]))best=j;
    need(best!=streams,"short ordinary small union");previous=small[begin[best]++];}
   st.kind=2;st.streams=streams;st.small=small;st.begin=begin;st.end=end_at;st.previous_rank=previous;
  }else{
   U num=0,previous=0;
   for(U k=g.first;k<g.end;++k){
    const U head=unpack(a[k]).first,end=v.after_head(head);++slice_seed_desc;
    for(U r=head;r<end;++r){marks.add(v.successor(r));++num;++slice_seed_rows_scanned;++slice_work_marks;}
   }
   U idx=0;marks.drain([&](U rank){previous=rank;++idx;});
   need(num==g.rows && idx==g.rows,"large ordinary end rows");
   st.kind=3;st.previous_rank=previous;
  }
  while(ci<cuts.size() && cuts[ci]==job.rows){out[ci]=st;++ci;}
 }
 need(ci==cuts.size(),"slice cut final coverage");
 return out;
}

template<class RouteT,class ViewT>
inline SliceSeed EmitT<RouteT,ViewT>::slice_seed(U job_index,const Job& job,const Slot* a,Span job_prev,
    Marks& marks,U lo,U hi)const{
 need(lo<hi && hi<=job.rows,"slice seed interval");
 const std::vector<U> cuts{lo,hi};
 auto st=slice_cuts(job_index,job,a,job_prev,cuts,marks);
 return SliceSeed{job_index,lo,hi,st[0],st[1]};
}

// Sideband bytes for a union/exact key without relying on a Slot or the job's
// cached prefix.  The key span contains the same bytes the production slot or
// job_prefix paths materialize, so this is byte-identical and lets a run-index
// slice execute without the ordered slot array.
template<class RouteT,class ViewT>
inline U EmitT<RouteT,ViewT>::side_for_key(Span key,U known,U p,U h,uint8_t* out,Counts& c)const{
 (void)known;
 need(p<=n,"sideband row position");const U m=std::min<U>(n-p,9);if(h>=m)return 0;
 c.side_rows+=1;c.side_bytes+=m-h;
 for(U at=h;at<m;++at){need(at<key.len,"run sideband key underrun");out[at-h]=text[key.p+at];++c.side_key;}
 return m-h;
}

// Emit exactly the union ranks in [rank_lo,rank_hi) from a prebuilt disjoint
// run index.  No descriptor is visited and no Marks set is rebuilt; work is
// proportional to the rows in the requested rank interval.
template<class RouteT,class ViewT>
template<class Out>
inline void EmitT<RouteT,ViewT>::slice_run_emit(U job_index,Span key,U known,U h0,U rank_lo,U rank_hi,
    U previous_rank,U take,const SliceRunIndex& index,U offset,U count,Out& out,Counts& c,U& emitted)const{
 need(!key.terminal && key.len>8,"shared EOF/short run key");
 const U left=key.len-8;U made=0;
 const U probes=index.visit(offset,count,rank_lo,rank_hi,[&](U rank)->bool{
  if(made>=take)return false;
  need(rank>previous_rank && rank<=m && v.position(rank)>=left,"slice run successor order");
  const U p=v.position(rank)-left;U h=h0;
  if(previous_rank){const U aligned=rank==previous_rank+1?v.previous_lcp(rank):v.lce(previous_rank,rank);
   need(aligned>=8,"slice run continuation misses trigger");h=left+aligned;}
  uint8_t side[9];const U len=side_for_key(key,known,p,h,side,c);
  out.put(row(p,h,v.before_successor(rank,left,p)),side,len);
  previous_rank=rank;++made;++emitted;++c.rows;++slice_work_emit;++slice_work_run_ranks;
  return true;
 });
 slice_work_run_probes+=probes;
 need(made==take,"slice run short rows");
}

// Emit a small union from a previously recorded merge cursor.  The caller's
// marks/output state is not consulted, which is what makes a cut inside a
// <=16-way tie a genuinely compact O(16) continuation.
template<class RouteT,class ViewT>
template<class Out>
inline void EmitT<RouteT,ViewT>::slice_small_state(const SliceCutState& st,U job_index,const Slot* slot,
    U take,U& previous_rank,Out& out,Counts& c,U& emitted)const{
 need(!st.key.terminal && st.key.len>8,"shared EOF/short small key");
 auto small=st.small;auto begin=st.begin;const auto end=st.end;const unsigned streams=st.streams;
 const U left=st.key.len-8;
 for(U t=0;t<take;++t){
  unsigned best=streams;
  for(unsigned j=0;j<streams;++j)
   if(begin[j]<end[j] && (best==streams || small[begin[j]]<small[begin[best]]))best=j;
  need(best!=streams,"short small slice continuation");
  const U rank=small[begin[best]++];
  need(rank>previous_rank && rank<=m && v.position(rank)>=left,"small slice successor order");
  const U p=v.position(rank)-left;
  U h=st.h0;
  if(previous_rank){const U aligned=rank==previous_rank+1?v.previous_lcp(rank):v.lce(previous_rank,rank);
   need(aligned>=8,"small slice continuation misses trigger");h=left+aligned;}
  uint8_t side[9];const U len=side_for(job_index,slot,st.key,st.known,p,h,side,c);
  out.put(row(p,h,v.before_successor(rank,left,p)),side,len);
  previous_rank=rank;++emitted;++c.rows;++slice_work_emit;
 }
}

// Emit up to `take` rows of an ordinary/exact union group.  `feed` presents
// descriptor heads in production order; rank_floor restricts a partial large
// group to the not-yet-emitted successor ranks.
template<class RouteT,class ViewT>
template<class Out,class Feed>
inline void EmitT<RouteT,ViewT>::slice_union(U job_index,Span key,U h0,U known,const Slot* slot,U take,
    U previous_rank,U rank_floor,U rank_hi,Marks& marks,Out& out,Counts& c,U& emitted,Feed feed)const{
 need(!key.terminal && key.len>8,"shared EOF/short union key");
 const U left=key.len-8;
 std::array<U,16> small{};std::array<unsigned,16> begin{},end_at{};unsigned streams=0;U num=0;
 feed([&](U head){
  const U first=num,end=v.after_head(head);++slice_work_desc;
  if(end<=head)return;
  const U min_rank=v.successor(head),max_rank=v.successor(end-1);
  if(max_rank<rank_floor || min_rank>=rank_hi)return;
  U r=head;
  if(min_rank<rank_floor)r=successor_lower_bound(v,head,end,rank_floor,&slice_work_successor_probes);
  for(;r<end;++r){const U s=v.successor(r);if(s>=rank_hi)break;++slice_work_rows;
   if(num<small.size())small[num]=s;
   else{if(num==small.size())for(U t:small){marks.add(t);++slice_work_marks;}marks.add(s);++slice_work_marks;}++num;}
  // rank_floor can leave a descriptor with no remaining successors.  Do not
  // open an empty merge stream for it: the fixed 16 stream slots are bounded
  // by the number of *nonempty* filtered lists, exactly as in production.
  if(num<=small.size() && num>first){begin[streams]=unsigned(first);end_at[streams]=unsigned(num);++streams;}
 });
 U made=0;
 auto emit_rank=[&](U rank){
  need(rank>previous_rank && rank<=m && v.position(rank)>=left,"slice union successor order");
  const U p=v.position(rank)-left;U h=h0;
  if(previous_rank){const U aligned=rank==previous_rank+1?v.previous_lcp(rank):v.lce(previous_rank,rank);
   need(aligned>=8,"slice union continuation misses trigger");h=left+aligned;}
  uint8_t side[9];const U len=side_for(job_index,slot,key,known,p,h,side,c);
  out.put(row(p,h,v.before_successor(rank,left,p)),side,len);
  previous_rank=rank;++made;++emitted;++c.rows;++slice_work_emit;
 };
 if(num<=small.size()){
  for(U t=0;t<take;++t){unsigned best=streams;for(unsigned j=0;j<streams;++j)
   if(begin[j]<end_at[j] && (best==streams || small[begin[j]]<small[begin[best]]))best=j;
   need(best!=streams,"short slice union");emit_rank(small[begin[best]++]);}
 }else{
  U idx=0;marks.drain([&](U rank){if(idx<take)emit_rank(rank);++idx;});
  need(idx==num,"slice union Marks coverage");
 }
 need(made==take,"slice union short rows");
}

template<class RouteT,class ViewT>
template<class Out>
inline void EmitT<RouteT,ViewT>::slice_emit(const SliceSeed& seed,const Job& job,const Slot* a,Marks& marks,
    Out& out,Counts& c,const SliceRunIndex* run_index)const{
 need(seed.job<plan.jobs.size(),"slice job index");
 need(seed.row_lo<seed.row_hi && seed.row_hi<=job.rows,"slice interval");
 const U total=seed.row_hi-seed.row_lo;U emitted=0;
 const SliceCutState& st=seed.start;
 const U known=st.known;
 if(job.exact){
  const Span key=job.anchor;const U left=key.len-8;
  const U rank_hi=total==job.rows-st.skip?m+1:seed.end.rank_lo;
  if(run_index && st.run_count){
   need(st.rank_lo,"exact run slice starts at job end");
   slice_run_emit(seed.job,key,known,st.h0,st.rank_lo,rank_hi,st.previous_rank,
                  total,*run_index,st.run_offset,st.run_count,out,c,emitted);
   out.finish();
   return;
  }
  if(plan.local_passes){
   need(st.kind==4 && st.rank_lo,"exact slice starts at job end");
   U previous=st.previous_rank,selected=0;
   // Range-restricted descriptor walk.  plan.visit still visits every
   // candidate descriptor; the difference is that only successor entries in
   // [rank_lo,rank_hi) are probed/inserted.
   plan.visit(job,[&](U head,U,U,Span s){need(!cmp(s,key),"nonuniform rank-window class");
    const U end=v.after_head(head);++slice_work_desc;if(end<=head)return;
    const U min_rank=v.successor(head),max_rank=v.successor(end-1);
    if(max_rank<st.rank_lo || min_rank>=rank_hi)return;
    U r=head;
    if(min_rank<st.rank_lo)r=successor_lower_bound(v,head,end,st.rank_lo,&slice_work_successor_probes);
    for(;r<end;++r){const U rank=v.successor(r);if(rank>=rank_hi)break;
     marks.add(rank);++selected;++slice_work_rows;++slice_work_marks;}});
   need(selected==total,"exact rank-window restricted coverage");
   U idx=0;
   marks.drain([&](U rank){if(idx<total){
     need(rank>previous && rank<=m && v.position(rank)>=left,"exact slice successor order");
     const U p=v.position(rank)-left;U h=st.h0;
     if(previous){const U aligned=rank==previous+1?v.previous_lcp(rank):v.lce(previous,rank);
      need(aligned>=8,"exact slice continuation misses trigger");h=left+aligned;}
     uint8_t side[9];const U len=side_for(seed.job,nullptr,key,known,p,h,side,c);
     out.put(row(p,h,v.before_successor(rank,left,p)),side,len);
     previous=rank;++emitted;++c.rows;++slice_work_emit;}++idx;});
   need(emitted==total,"exact rank-window slice short rows");
  }else if(st.kind==5){
   need(st.rank_lo,"exact small slice starts at job end");
   U previous=st.previous_rank;const U take=total;
   slice_small_state(st,seed.job,nullptr,take,previous,out,c,emitted);
  }else{
   need(st.kind==6,"exact union slice state");
   if(total){
    need(st.rank_lo,"exact marks slice starts at job end");
    U previous=st.previous_rank;
    auto feed=[&](auto add){plan.visit(job,[&](U head,U,U,Span s){need(!cmp(s,key),"nonuniform bypass class");add(head);});};
    slice_union(seed.job,key,st.h0,known,nullptr,total,previous,st.rank_lo,rank_hi,marks,out,c,emitted,feed);
   }
  }
  out.finish();
  return;
 }

 if(!a){
  // A run-indexed dense group is self-describing from the cut state: the
  // seed already carries key, h0, known prefix and rank coordinates.
  need(run_index && st.run_count && st.kind==3,
       "ordinary slice without slots needs a run-covered dense group");
  need(total<=st.group_rows-st.skip,
       "run-only ordinary slice crosses a group boundary");
 }else{
  need(a,"ordinary slice needs ordered slots");
 }
 U i=st.group_first;
 Span prev=st.prev;
 if(st.skip){
  need(st.group_rows>st.skip && st.group_first<st.group_end,"partial slice group");
  const U take=std::min<U>(total,st.group_rows-st.skip);
  if(st.kind==1){
   need(a,"singleton slice needs ordered slots");
   const U r=st.desc,off=st.off,hi=v.after_head(r);U z=st.z;
   need(z>=r && z<hi && take<=hi-z,"singleton slice occurrence range");
   for(U k=0;k<take;++k,++z){const U p=v.position(z)+off;
    U h=st.h0;if(z>r){const U aligned=v.previous_lcp(z);need(aligned>=off,"unmatched singleton prefix");h=aligned-off;}
    uint8_t side[9];const U len=side_for(seed.job,&a[st.group_first],st.key,known,p,h,side,c);
    out.put(row(p,h,v.at_offset(z,off,p)),side,len);++emitted;++c.rows;++slice_work_emit;}
  }else if(st.kind==2){
   need(a && st.rank_lo,"small ordinary slice starts at group end");
   U previous=st.previous_rank;
   slice_small_state(st,seed.job,&a[st.group_first],take,previous,out,c,emitted);
  }else{
   need(st.kind==3 && st.rank_lo,"large ordinary slice starts at group end");
   U previous=st.previous_rank;
   const U remaining_group=st.group_rows-st.skip;
   const U rank_hi=total<remaining_group?seed.end.rank_lo:m+1;
   if(run_index && st.run_count){
    slice_run_emit(seed.job,st.key,known,st.h0,st.rank_lo,rank_hi,previous,take,
                   *run_index,st.run_offset,st.run_count,out,c,emitted);
   }else{
    auto feed=[&](auto add){for(U k=st.group_first;k<st.group_end;++k)add(unpack(a[k]).first);};
    slice_union(seed.job,st.key,st.h0,known,&a[st.group_first],take,previous,st.rank_lo,rank_hi,marks,out,c,emitted,feed);
   }
  }
  prev=st.key;i=st.group_end;
 }
 while(emitted<total && i<job.d){
  const Span key=span(a[i]);U j=i+1;
  while(j<job.d && a[j].k1==a[i].k1 && a[j].k2==a[i].k2 && !suffix_less(key,span(a[j]),known))++j;
  const U h0=seam(prev,key),available=total-emitted;
  if(j==i+1){
   const auto [r,off]=unpack(a[i]);const U hi=v.after_head(r),rows=hi-r,take=std::min(rows,available);
   for(U z=r;z<r+take;++z){const U p=v.position(z)+off;U h=h0;
    if(z>r){const U aligned=v.previous_lcp(z);need(aligned>=off,"unmatched singleton prefix");h=aligned-off;}
    uint8_t side[9];const U len=side_for(seed.job,&a[i],key,known,p,h,side,c);
    out.put(row(p,h,v.at_offset(z,off,p)),side,len);++emitted;++c.rows;++slice_work_emit;}
  }else{
   U rows=0;for(U k=i;k<j;++k){const U r=unpack(a[k]).first;rows+=v.after_head(r)-r;}
   const U take=std::min(rows,available);U previous=0;
   const U rank_hi=take==rows?m+1:seed.end.rank_lo;
   U run_offset=0,run_count=0;
   if(run_index && run_index->find_group(i,run_offset,run_count) && run_count){
    slice_run_emit(seed.job,key,known,h0,0,rank_hi,0,take,*run_index,run_offset,run_count,out,c,emitted);
   }else{
    auto feed=[&](auto add){for(U k=i;k<j;++k)add(unpack(a[k]).first);};
    slice_union(seed.job,key,h0,known,&a[i],take,previous,0,rank_hi,marks,out,c,emitted,feed);
   }
  }
  prev=key;i=j;
 }
 need(emitted==total,"ordinary slice short rows");
 out.finish();
}

} // namespace finiteemit
