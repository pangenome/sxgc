#pragma once
// Private W46 wide-lane accounting prototype.
//
// The W44 full-100GB width-256 receipt showed that the two-pass lane pool's
// slot capacity collapsed as the configured team grew: RowsFloor charged a
// per-lane budget as if every lane ran the whole OpenMP team of Marks windows,
// TilePipes and radix counters, and as if every lane repeated the process-wide
// View/Route/plan/paged-directory structures.  This header declares the private
// wide-lane policy used by range-native lane pools when BOTH the compile gate
// `PFP_WIDE_LANE_ACCOUNTING` and runtime env `PFP_WIDE_LANE_ACCOUNTING=1` are
// set.  The default build and the default runtime path never activate it.
//
// Declared policy (version 1):
// * each two-pass lane engine runs one emitter thread at a time, so its private
//   Marks window, radix counter and TilePipe are charged once per lane rather
//   than `team` times;
// * View controls, Route stripes, the bounded plan/plan cache and the shared
//   paged directory window are charged once across the declared team-width pool
//   (`ceil(shared_once / pool_lanes)` per lane), conserving the pool total;
// * paged construction frontier credit is adaptive to root bands/team/max fan-out,
//   bounded by the existing declared frame cap; page cache credit is adaptive to
//   root bands and bounded by a declared page-credit cap; working credit keeps
//   the existing declared formula evaluated on those resolved credits;
// * the parallel Route pool already defaults to `team` and only honours an
//   explicit lower `PFP_ROUTE_POOL` cap; fused intra-range team parallelism is
//   refused under this one-thread-per-lane policy rather than under-accounted.
// * default activation remains NO-GO; the policy is a private declared
//   prototype until a full wide gate is measured and accepted separately.
namespace route64 {
inline constexpr U WIDE_LANE_POLICY_VERSION=1;
inline constexpr U WIDE_LANE_EMITTER_THREADS=1;
inline constexpr U WIDE_FRONTIER_ROOT_MULT=4;
inline constexpr U WIDE_FRONTIER_CHILD_MULT=2;
inline constexpr U WIDE_FRONTIER_TEAM_MULT=1;
inline constexpr U WIDE_PAGE_CREDIT_CAP=8u<<20;
inline constexpr U WIDE_PAGE_MIN_CACHE=2;

struct WideLaneDecl {
 bool active=false;
 U lane_threads=WIDE_LANE_EMITTER_THREADS;
 U pool_lanes=1;
};

[[noreturn]] inline void refuse_wide_lane(const char* kind,const char* detail){
 std::fprintf(stderr,"PFP_WIDE_LANE_REFUSED kind=%s %s\n",kind,detail);
 rawview::refuse("wide-lane accounting refused");
}

#ifdef PFP_WIDE_LANE_ACCOUNTING
inline bool wide_lane_accounting_enabled(){
 const char* s=std::getenv("PFP_WIDE_LANE_ACCOUNTING");
 if(!s||!*s||!std::strcmp(s,"0"))return false;
 if(std::strcmp(s,"1")){
  char b[192];std::snprintf(b,sizeof b,"gate=PFP_WIDE_LANE_ACCOUNTING value=%s expected=1",s);
  refuse_wide_lane("invalid_control",b);
 }
 return true;
}
inline WideLaneDecl wide_lane_decl(U team){
 WideLaneDecl d;
 if(!wide_lane_accounting_enabled())return d;
 const char* fused_m=std::getenv("ONE_EXPANSION_FUSED_MULTIRANGE");
 const char* fused_o=std::getenv("ONE_EXPANSION_FUSED_OVERSIZE");
 if((fused_m&&*fused_m=='1')||(fused_o&&*fused_o=='1'))
  refuse_wide_lane("policy_conflict","term=fused_intra_range_team_supported=0");
 d.active=true;
 d.lane_threads=WIDE_LANE_EMITTER_THREADS;
 d.pool_lanes=team?team:1;
 return d;
}
#else
inline bool wide_lane_accounting_enabled(){ return false; }
inline WideLaneDecl wide_lane_decl(U){ return WideLaneDecl{}; }
#endif

// Charge a process-wide structure once across the declared team-width pool.
// Rounding up conserves the pool total (pool_lanes * share >= total).
inline U wide_shared_lane(U total,U pool_lanes){
 if(!pool_lanes)refuse_wide_lane("invalid_policy","term=pool_lanes_zero");
 if(!total)return 0;
 if(pool_lanes==1)return total;
 const U q=total/pool_lanes;
 if(total%pool_lanes){
  if(q==UINT64_MAX)refuse_wide_lane("overflow","term=shared_lane");
  return q+1;
 }
 return q;
}

inline U wide_shared_total(U view,U stripes,U bands,U layouts,U planner,
                           U directory_window,U shared_plan_cache,U shared_plan_tail){
 const Big total=Big(view)+Big(stripes)+Big(bands)+Big(layouts)+Big(planner)+
  Big(directory_window)+Big(shared_plan_cache)+Big(shared_plan_tail);
 if(total>Big(UINT64_MAX))refuse_wide_lane("overflow","term=shared_once");
 return U(total);
}

// Adaptive paged-construction frontier capacity: a declared factor over the
// root band count plus the maximum child fan-out and team width, clamped to
// the existing default floor and hard cap.  Explicit PFP_ROUTE_CONSTRUCTION_FRONTIER
// still wins and preserves the named frontier_credit refusal.
inline U wide_construction_frontier_frames(U root_bands,U team,U max_children,
                                           U default_frames,U max_frames){
 const Big raw=Big(WIDE_FRONTIER_ROOT_MULT)*Big(root_bands)+
  Big(WIDE_FRONTIER_CHILD_MULT)*Big(max_children)+
  Big(WIDE_FRONTIER_TEAM_MULT)*Big(team);
 if(raw>Big(UINT64_MAX))refuse_wide_lane("overflow","term=wide_frontier_frames");
 U frames=U(raw);
 if(frames<default_frames)frames=default_frames;
 if(frames>max_frames)frames=max_frames;
 return frames;
}

// Adaptive paged-construction page cache: enough pages to cover the root input
// window bounded by the default page count and a declared page-credit cap
// (page_bytes grows with team because each page stores team layouts).
inline U wide_construction_cache_pages(U root_bands,U page_bands,U page_bytes,
                                       U default_pages,U max_pages){
 if(!page_bands)refuse_wide_lane("invalid_policy","term=page_bands_zero");
 if(!page_bytes)refuse_wide_lane("invalid_policy","term=page_bytes_zero");
 U root_pages=root_bands/page_bands;
 if(root_bands%page_bands){
  if(root_pages==UINT64_MAX)refuse_wide_lane("overflow","term=root_pages");
  ++root_pages;
 }
 U pages=root_pages>WIDE_PAGE_MIN_CACHE?root_pages:WIDE_PAGE_MIN_CACHE;
 if(pages>default_pages)pages=default_pages;
 if(pages>max_pages)pages=max_pages;
 U cap_pages=WIDE_PAGE_CREDIT_CAP/page_bytes;
 if(!cap_pages)cap_pages=1;
 if(pages>cap_pages)pages=cap_pages;
 if(!pages)pages=1;
 return pages;
}
}
