# Spec traceability — the five proven PFP modules against the code they are meant to justify

Scope: `lean/PfpKeyFilter.lean`, `lean/PfpRangeDecomp.lean`, `lean/PfpRunConcat.lean`,
`lean/PfpWindowOrder.lean`, `lean/PfpAssembly.lean` (99 theorems) against
`xsa/runtime/pfp/{parse.cpp,rows.cpp,lift.cpp,io.hpp,pages.hpp}`,
`xsa/runtime/rolling/{finite_emit64.hpp,finite_route64.hpp,finite_route_bits.hpp,raw_rank_view64.hpp}`,
`xsa/runtime/bit6/{stream_finish.hpp,xsa_finish.cpp}` and `xsa/src/{build_pfp.rs,ctx.rs}`.

**How to read this document.** It is NOT a refinement proof. It records (i) which theorem a code
site *relies on*, (ii) what that site does to establish the theorem's hypothesis, and (iii) either
"established" or "GAP" — where the code does not establish it. Column *Lean model does not cover*
names what the theorem is silent about, so no row can be read as covering it. The last two sections
are a gap register and a scoped assessment of a Rust rewrite to this spec; no rewrite was started.

Regenerate the check: `python3 -B gates/spec_trace_check.py` (add `--list` to print the matrix).
Every row's *Code site* column holds one or more `file:line`, paired positionally with the
backticked symbols in *Symbol*; the checker fails the row if the line no longer contains its symbol.

| Theorem | Hypothesis | Code site | Symbol | Established? | Lean model does not cover |
|---|---|---|---|---|---|
| PfpKeyFilter.perm_insert | none (insert r x l permutes to x::l) | `xsa/runtime/pfp/parse.cpp:184` | `cmp.before(a,b)` | partly — the production sort is `std::sort` over `before`, whose permutation guarantee is libstdc++'s, not this lemma's; Lean models `insertionSort` only | comparator well-definedness, stability, libstdc++ introsort |
| PfpKeyFilter.mem_insert | none | `xsa/runtime/pfp/parse.cpp:184` | `std::sort(lo` | partly — membership preservation is asserted for the model sort; the code's membership comes from the `merge` walk that re-reads every `Occ` once | the merge `Cursor`/`priority_queue` machinery (parse.cpp:140-147) |
| PfpKeyFilter.perm_insertionSort | none | `xsa/runtime/pfp/parse.cpp:196` | `std::merge` | partly — the level merge is proven a permutation by construction (`check(out.pos==m*sizeof(Occ))`), not by this lemma | multi-pass external merge (parse.cpp:218-225) |
| PfpKeyFilter.sorted_insert | r transitive, r total | `xsa/runtime/rolling/finite_emit64.hpp:55` | `if(x.k1!=y.k1)return x.k1<y.k1;` | established — the router's packed comparator is total and transitive on `(k1,k2,span,cmp)` | that `k1/k2` order is *the* text order (that is `keyThenExact_iff_le`, below) |
| PfpKeyFilter.sorted_insertionSort | r transitive, r total | `xsa/runtime/rolling/finite_emit64.hpp:55` | `if(x.k2!=y.k2)return x.k2<y.k2;` | established — transitivity is inherited from the two 64-bit words then `cmp` | tie-break stability across equal spans (the code sorts equal slots arbitrarily) |
| PfpKeyFilter.insert_congr | r₁ a b ↔ r₂ a b pointwise | `xsa/runtime/rolling/finite_emit64.hpp:56` | `std::sort(a,a+d,[&](const Slot& x,const Slot& y)` | established — one comparator serves the small-arena `std::sort` and the radix+exact path | that both paths see the same records (radix pass parity: `need(src==a,"radix pass parity")`) |
| PfpKeyFilter.insertionSort_congr | pointwise-equal comparators | `xsa/runtime/rolling/finite_emit64.hpp:66` | `std::sort(a+i,a+j,exact)` | established — the equal-key run is re-sorted with `exact`, the same predicate the LSD passes approximated | LSD digit order vs full-key order (only equal-key runs are re-examined) |
| PfpKeyFilter.keyThenExact_iff_le | `PackedKey le key klt` (structures at PfpKeyFilter.lean:139) | `xsa/runtime/pfp/parse.cpp:45` | `if (a.k1!=BAD && b.k1!=BAD)` | GAP — the code's filter has a third state: an unkeyed window (`k1=BAD`, parse.cpp:83) always takes the exact comparator, and keys are only defined per `Compare` instance | the `BAD` escape (EOF-straddling phrases), and the `ordinal` refinement |
| PfpKeyFilter.packed_sort_eq_exact_sort | `PackedKey` + decidable `le`, `keyThenExact` | `xsa/runtime/pfp/parse.cpp:42` | `int word(Occ a,Occ b)` | established — `word` is exactly `klt(key a,key b) ∨ (¬klt both ∧ le a b)` on `(k1,k2)` then the exact span comparison | that the key is a *prefix filter* of the true PFP order — assumed, and argued only by the byte-wise key construction at parse.cpp:99-104 |
| PfpKeyFilter.packed_sort_sorted_and_perm | `PackedKey` | `xsa/runtime/pfp/parse.cpp:65` | `a.ordinal<b.ordinal` | established in a weaker form — `before` resolves zero comparisons by occurrence ordinal, so the item order is strict, not the non-strict `le` of the model | that ordinal is the *intended* final tie-break rather than an artefact (Lean's `le` is antisymmetric, so equal items must be `a = b`) |
| PfpKeyFilter.key_decides_of_key_ne | `PackedKey`, `key a ≠ key b` | `xsa/runtime/pfp/parse.cpp:46` | `a.k1<b.k1` | established — different first words decide with no text access | nothing (this is the whole point), but see the `BAD` row above |
| PfpKeyFilter.keyThenExact_iff_key_lt_of_key_ne | `PackedKey`, keys differ | `xsa/runtime/pfp/parse.cpp:47` | `a.k2<b.k2` | established — the second word decides before any `memcmp` | key width (16 B) vs phrase length; long phrases rely on the fallback |
| PfpKeyFilter.lexPair_total | none | `xsa/runtime/pfp/parse.cpp:61` | `if (al!=bl) return al<bl ? -1:1;` | established — length then END decide the residual | nothing |
| PfpKeyFilter.lexPair_trans | none | `xsa/runtime/pfp/parse.cpp:62` | `return int(ae)-int(be)` | established — END (`ae`,`be`) is the last discriminator | that a finite word and its END-extension never both occur (PFP convention) |
| PfpKeyFilter.lexPair_antisymm | none | `xsa/runtime/pfp/parse.cpp:55` | `int c=std::memcmp(text+pa,text+pb,inside)` | established — equal words and equal length fall through to `memcmp`, which returns 0 only on equal bytes | zero-byte padding of the mapped tail (Map comment, parse.cpp:21-25) |
| PfpKeyFilter.packedKeyNatPair | the instance is inhabited (`Key = Nat`) | `xsa/runtime/rolling/finite_emit64.hpp:11` | `struct Slot` | established — the router's real instance is `Key = (k1,k2) : U×U`, `le` = `cmp` | that `U×U` with `cmp` satisfies `le_total`/`le_antisymm` for *spans*, not just for numbers |
| PfpRangeDecomp.lex_cons_cons | none | `xsa/runtime/rolling/finite_emit64.hpp:44` | `if(a.len!=b.len)return a.len<b.len?-1:1;` | established — `Emit::cmp` is a byte-wise `Lex` with shorter-is-smaller at the first difference | symbol type (byte vs big-endian u64 at an ID level) |
| PfpRangeDecomp.lex_nil_cons | none | `xsa/runtime/rolling/finite_emit64.hpp:44` | `int z=std::memcmp(text+a.p+h,text+b.p+h,len-h);` | established — an exhausted span compares smaller by length | — |
| PfpRangeDecomp.not_lex_cons_nil | none | `xsa/runtime/rolling/finite_emit64.hpp:44` | `return int(a.terminal)-int(b.terminal);` | established — the terminal flag is the empty-vs-nonempty discriminator | virtual END handling in the writer |
| PfpRangeDecomp.lex_irrefl | none | `xsa/runtime/rolling/finite_emit64.hpp:43` | `int cmp(Span a,Span b)const{` | established — `cmp(a,a)==0` is not reachable as a strict comparison in the grouping test at :86 | — |
| PfpRangeDecomp.lex_trans | none | `xsa/runtime/rolling/finite_emit64.hpp:43` | `while(len-h>65536)` | established — chunked `memcmp` is still one lexicographic comparison | the 64 KiB chunking and its `Stop` checks |
| PfpRangeDecomp.lex_trichotomy | none | `xsa/runtime/rolling/raw_rank_view64.hpp:76` | `int c=std::memcmp(text+a.p+done,text+b.p+done,common-done);` | established — the rank view's `compare` is the same trichotomy | the successor tie-break `a.next` at :78 |
| PfpRangeDecomp.pairwise_lex_pair | none (a two-element sorted list) | `xsa/runtime/rolling/finite_route_bits.hpp:40` | `need(x<universe && (!seen \|\| prev<x) && seen<s.count,"posting order/extent")` | established — `Encoder::put` refuses a non-increasing posting, so each posting run is strictly sorted | that the *union* of stripes is sorted (that is `Route::visit`'s band filter) |
| PfpRangeDecomp.isPrefix_nil | none | `xsa/runtime/rolling/finite_emit64.hpp:49` | `U skip(U b)const{` | partly — the empty prefix is the `skip==0` band case (a band spanning several cells) | which prefix a job actually knows (`learned` vs `bands[b]`) |
| PfpRangeDecomp.isPrefix_refl | none | `xsa/runtime/rolling/finite_emit64.hpp:49` | `return z.hi==z.lo+1 && z.lo%257!=0?2:(z.lo/257==(z.hi-1)/257?1:0);` | established — the 2/1/0-symbol known prefix of a band | that the band's members really share those symbols (census, `.d>0` per cell) |
| PfpRangeDecomp.isPrefix_cons | none | `xsa/runtime/rolling/finite_route64.hpp:13` | `static unsigned cell_at` | established — a cell key extends its first symbol by its second (`raw[off]*257u+...`) | the third and later symbols — the cell is only two wide |
| PfpRangeDecomp.prefixFree_symm | `PrefixFree p q` | `xsa/runtime/rolling/finite_route64.hpp:47` | `band_for[i]=unsigned(bands.size());` | established — the prefix-free relation is asserted of *cells*, which are keyed symmetrically | — |
| PfpRangeDecomp.prefixFree_ne | `PrefixFree p q` | `xsa/runtime/rolling/finite_route64.hpp:41` | `for(unsigned i=0;i<CELL;++i){Load cell;` | established — distinct cells have distinct two-symbol keys by construction of `cell_at` | collisions in `cell_at` (none: 257 is prime and the map is injective on two bytes) |
| PfpRangeDecomp.prefixFree_cons | `PrefixFree (a::as) (b::bs)` | `xsa/runtime/rolling/finite_route64.hpp:13` | `raw[off]*257u+(off+1<len?1u+raw[off+1]:0u)` | established — the last symbol of a phrase is encoded as `0` (END), never as `1+byte` | END-vs-NUL distinction (byte `255` maps to `256`, END to `0`) |
| PfpRangeDecomp.length_le_of_isPrefix | `IsPrefix p q` | `xsa/runtime/pfp/lift.cpp:78` | `if (lu!=lv) return lu<lv?-1:1;` | established — the ID-level comparator applies the same shorter-is-smaller rule | that `lu/lv` are symbol counts, not byte counts |
| PfpRangeDecomp.eq_of_isPrefix_of_length_le | both prefixes, first at least as long | `xsa/runtime/pfp/lift.cpp:74` | `for (U h=1,common=std::min(lu,lv);h<common;++h) {` | established — equal length plus prefix implies equality, walked symbol by symbol | the `+W` overlap term in `lu` |
| PfpRangeDecomp.prefixFree_of_ne_of_length_eq | `p ≠ q`, equal widths | `xsa/runtime/rolling/finite_route64.hpp:13` | `static unsigned cell_at(const uint8_t* raw,U len,U off){` | established — a **fixed-width** key is prefix-free *only because* two distinct equal-width keys cannot be prefixes; the code therefore never cuts inside a cell | the width of the key at an ID level (2 whole u64 symbols, parse.cpp:86 `KS=2*W/S`) |
| PfpRangeDecomp.lex_append_iff_of_prefixFree | `PrefixFree p q` | `xsa/runtime/rolling/finite_emit64.hpp:49` | `if(learned)return learned->at(b);` | GAP — the discardable shared prefix is the *band's* known prefix; inside a band the sort sees a truncated key from `depth`, so the cancelled prefix differs per job and is never proved equal to the band's | the relation between `j.depth` and `skip(b)` (`known=std::max` at finite_emit64.hpp:67) |
| PfpRangeDecomp.prefixFree_ranges_separated | `PrefixFree p q` | `xsa/runtime/rolling/finite_route64.hpp:42` | `// Never cut a cell.` | established — bands are unions of whole cells, so no cell straddles a cut; the cut test at :45 only closes a band at a cell boundary | that a *multi-cell* band is itself prefix-free: it is not, and `skip` drops to 0 for it |
| PfpRangeDecomp.range_below_of_key_lex | `PrefixFree k₁ k₂`, `Lex k₁ k₂` | `xsa/runtime/rolling/finite_route64.hpp:48` | `need(all==v.stats.owned && mass==n && band.load.d,"route census coverage")` | established — every owned offset lands in exactly one band, counted from an exact census, so the ranges partition | the posting file order vs band order (`slices[b*team+lane]` placement at :53) |
| PfpRangeDecomp.pairwise_concat | each piece sorted, pieces pairwise below | `xsa/runtime/rolling/finite_emit64.hpp:141` | `pipes[j]->cat(sink,jobs[lo+j].rows,sink_stats)` | established — the cat thread drains lane pipes in job order, so the emitted stream is the concatenation in job order | that `jobs` is in ascending key order — that is `Planner::build`'s stack discipline, not this lemma |
| PfpRangeDecomp.perm_filter_append_filter_not | none | `xsa/runtime/rolling/finite_emit_refine.hpp:32` | `children[count++]={b,0,0,witness,h,i,i,true,false};` | established — the code/`filter` partition of a job into `children` is by next-symbol code, exhaustive over `hist` | that the child intervals are disjoint *and* ascending (they are, by the `for i<hist.size()` walk) |
| PfpRangeDecomp.concat_sorts_union | sorted pieces below each other + permutation | `xsa/runtime/rolling/finite_emit64.hpp:143` | `expand(jobs[lo+j],arena.data()+at[j],edges[j],marks[j],*pipes[j],stats[j],jobs[lo+j].d)` | established in structure — each lane expands one job into its own pipe, cat concatenates | the seam LCP `edges[j]` handed from the previous job (`prev`) |
| PfpRangeDecomp.exRange₁_val | worked instance | `xsa/runtime/rolling/finite_route64.hpp:13` | `cell_at` | example only — no code relies on it | — |
| PfpRangeDecomp.exRange₂_val | worked instance | `xsa/runtime/rolling/finite_route64.hpp:13` | `cell_at` | example only | — |
| PfpRangeDecomp.exRange₂_is_prefix_range | worked instance | `xsa/runtime/rolling/finite_route64.hpp:13` | `cell_at` | example only | — |
| PfpRangeDecomp.lex_zero_two | worked instance | `xsa/runtime/rolling/finite_route64.hpp:13` | `cell_at` | example only | — |
| PfpRangeDecomp.lex_10_12 | worked instance | `xsa/runtime/rolling/finite_route64.hpp:13` | `cell_at` | example only | — |
| PfpRangeDecomp.exKey_lt | worked instance | `xsa/runtime/rolling/finite_route64.hpp:13` | `cell_at` | example only | — |
| PfpRangeDecomp.exKey_distinct | worked instance | `xsa/runtime/rolling/finite_route64.hpp:13` | `cell_at` | example only | — |
| PfpRangeDecomp.exKey_prefixFree | worked instance | `xsa/runtime/rolling/finite_route64.hpp:13` | `cell_at` | example only | — |
| PfpRangeDecomp.exRange₁_below_exRange₂ | worked instance | `xsa/runtime/rolling/finite_route64.hpp:47` | `band_for` | example only | — |
| PfpRangeDecomp.example_two_ranges | worked instance | `xsa/runtime/rolling/finite_route64.hpp:47` | `band_for` | example only | — |
| PfpRunConcat.isRunBoundary_iff | none (`IsRunBoundary` ⇔ last≠first) | `xsa/runtime/pfp/rows.cpp:261` | `const bool opens = byte != prev;` | established — "opens" *is* the run-boundary test, on `tag & 511` | the row `tag` encoding (byte in 9 bits, position and LCP packed, `xsa/runtime/rolling/finite_emit_rows.hpp`), and code 256 = END |
| PfpRunConcat.push_append | front merge only, `u ≠ []` | `xsa/runtime/bit6/stream_finish.hpp:218` | `if (!(++runs%M1_BLOCK_RUNS)) block();` | GAP — the writer does not merge runs a cut left open; it *carries* them (`next.open`), so `push`'s front-merge is not the mechanism used | the m1 block grid, its padded bit streams, and the carry handoff |
| PfpRunConcat.expand_append | none | `xsa/runtime/bit6/stream_finish.hpp:345` | `bands.push_back({first_row.first, rows.first, first_run.first, fresh});` | established — the manifest carries `(first_row, rows, first_run, fresh)` per band, which is exactly the cut list the model needs | manifest provenance (produced by `pfp_rows`, consumed again by `build_pfp.rs:752`) |
| PfpRunConcat.expand_push | none | `xsa/runtime/bit6/stream_finish.hpp:633` | `} else if (boundary_fresh) {` | established — a fresh boundary closes the open run (`close_run()` at :632) before the next band starts | what a *continued* boundary does instead |
| PfpRunConcat.expand_runs | none (`expand ∘ runs = id`) | `xsa/runtime/bit6/stream_finish.hpp:628` | `bool boundary_fresh=range.end_fresh;` | partly — decode-back is checked by `xsa_finish`'s own verification pass, not derived from this theorem | the container format check (`SS_DONE` / rebuild-compare) |
| PfpRunConcat.runs_cons_ne_nil | none | `xsa/runtime/pfp/rows.cpp:89` | `const unsigned byte = unsigned(r[i].tag & 511);` | established — a nonempty row stream always opens a run (row 0 opens run 0) | the sentinel row 0 (`row(n,0,text[n-1])`, finite_emit64.hpp:133) |
| PfpRunConcat.runs_head | none | `xsa/runtime/pfp/rows.cpp:123` | `group.back().runs = (runs + 1) - group.back().first_run;` | established — the open run is attributed to the last group | that the attribution matches the writer's count (writer recomputes independently) |
| PfpRunConcat.runs_append_of_boundary | `IsRunBoundary ys zs` | `xsa/runtime/bit6/stream_finish.hpp:475` | `if (bands[band].fresh) close_run();` | GAP — the producer does not guarantee a boundary at every cut. `BandFold` cuts at the first row at or past the intended row whose run index is on the m1 grid (rows.cpp:266) and that row **need not open a run** (`fresh=false`). The theorem covers only the `fresh` branch; the continued branch is handled by the carry, which has no Lean model | the carry protocol (open run handed over with length, top, interior), which is the actual mechanism |
| PfpRunConcat.runs_append_merge | equal boundary symbols | `xsa/runtime/bit6/stream_finish.hpp:414` | `next.open = !bands[k].fresh;` | established as the *model of the continued case* — instead of merging two entries, the open run is handed on with `len/h/t` and closed by the next band | that exactly two entries merge; the code merges by carrying one whole run, and the merge point is the writer, not the band |
| PfpRunConcat.expand_runs_append_of_boundary | `IsRunBoundary ys zs` | `xsa/runtime/bit6/stream_finish.hpp:419` | `next.top = top; next.interior = interior; next.boundary_fresh = bands[k].fresh;` | GAP — same split as `runs_append_of_boundary`: decode-back across a *continued* cut is the carry's job (`carry.len/h/t` at :414-419) and is proved nowhere in Lean | interior-minimum and top bookkeeping of a run split across bands, and the m13 sample-repair list |
| PfpRunConcat.demo_runs | worked instance | `xsa/runtime/pfp/rows.cpp:91` | `else if (byte != prev_byte) {` | example only — but note the demo's `[1,1,2,2,2,3]` is exactly the `Router`'s run walk | — |
| PfpRunConcat.demo_boundary | worked instance | `xsa/runtime/pfp/rows.cpp:93` | `!(runs % M1_BLOCK_RUNS)` | example only | — |
| PfpRunConcat.demo_boundary_decode | worked instance | `xsa/runtime/pfp/rows.cpp:94` | `write(r + from, i - from); from = i;` | example only — the `Router` writes up to the cut row so *no* run spans it (the strict case) | — |
| PfpRunConcat.demo_merge | worked instance | `xsa/runtime/pfp/rows.cpp:266` | `!(cur % M1_BLOCK_RUNS)` | example only — `BandFold` is the code that *moves* the cut onto the grid, i.e. the case the demo describes | — |
| PfpRunConcat.demo_merge_exists | worked instance | `xsa/runtime/pfp/rows.cpp:267` | `(!cut_inside \|\| !opens)` | example only — `cut_inside` is the switch that deliberately puts the cut inside a run | — |
| PfpRunConcat.demo_merge_decomposition | worked instance | `xsa/runtime/pfp/rows.cpp:281` | `start(gi, at, cur, byte, opens);` | example only — the group's first row, first run and `fresh` flag are recorded here | — |
| PfpWindowOrder.lexLt_cons_iff | none | `xsa/runtime/rolling/finite_emit64.hpp:44` | `if(a.len!=b.len)` | established — one symbol then recurse is exactly the chunked `memcmp` | — |
| PfpWindowOrder.key_order_cancel | none (left cancellation over any shared prefix) | `xsa/runtime/rolling/finite_emit64.hpp:49` | `U skip(U b)const` | GAP — the code cancels a prefix it *believes* every member of the band shares (census) and hands the rest of the key to `pack` (`skip=key.len-skip`); it never checks the cancelled symbols are equal on the two items being compared | the trigger argument that would justify a band's shared prefix |
| PfpWindowOrder.key_eq_cancel | none | `xsa/runtime/rolling/finite_emit64.hpp:40` | `std::memcpy(&h1,text+key.p+skip,b1)` | established — both sides of a comparison start at the same `skip` because `known` is per job | that `known` is the same for two slots from *different* jobs (they are never compared: jobs sort separately) |
| PfpWindowOrder.key_order_key | none | `xsa/runtime/rolling/finite_emit64.hpp:55` | `return cmp(span(x),span(y))<0;` | established — `succ` (the continuation rank) is consulted only after `k1`,`k2` tie *and* `cmp` is asked | — |
| PfpWindowOrder.lexLt_self_append | none (`s ≠ []`) | `xsa/runtime/rolling/finite_emit64.hpp:44` | `return a.len<b.len?-1:1;` | established — a proper prefix sorts lower, which is what makes the counterexample's true order length-decided | — |
| PfpWindowOrder.lexLt_irrefl | none | `xsa/runtime/rolling/finite_emit64.hpp:43` | `U len=std::min(a.len,b.len),h=0;` | established | — |
| PfpWindowOrder.rep_decomp | none (`rep = take w ++ drop w`) | `xsa/runtime/rolling/finite_emit64.hpp:39` | `U h1=0,h2=0;const U rest=key.len-skip;` | established — the representative is split into the known prefix and the `rest` bytes actually packed into the slot | that 16 bytes suffice (`if(rest>8)` at :41 takes at most 16) |
| PfpWindowOrder.pfp_window_order | shared `w`-prefix | `xsa/runtime/rolling/finite_emit64.hpp:86` | `while(j<d && a[j].k1==a[i].k1 && a[j].k2==a[i].k2 && !cmp(key,span(a[j]))){` | established *because* the code requires full `cmp` equality, not a `w`-prefix match, before grouping | — |
| PfpWindowOrder.counterexample_pfp_fails | the window model alone is insufficient | `xsa/runtime/rolling/finite_emit64.hpp:71` | `need(!key.terminal && key.len>8,"shared EOF/short ordinary key")` | established as a *guard* — the rank merge refuses a tie group whose representative is terminal or ≤8 bytes, i.e. exactly the short/overlapping cases | that a longer representative pair cannot be prefix-related — **not** covered: a proper prefix among long representatives would be grouped by `cmp` as unequal and never rank-merged, so the code is right, but for a reason Lean states only for `rep` of the toy window |
| PfpWindowOrder.counterexample_true_order | the demo text's true order | `xsa/runtime/rolling/finite_emit64.hpp:44` | `if(a.len!=b.len)return a.len<b.len?-1:1;` | established — `cmp` applies shorter-is-smaller before any rank | — |
| PfpWindowOrder.succ_only_rule_wrong | a rank-only tie-break is unsound | `xsa/runtime/rolling/finite_emit64.hpp:70` | `template<class Out,class Feed>void union_group(Span key,U h0,Marks& marks,Out& out,Counts& c,Feed feed)const{` | established — `union_group` is only entered for a group whose members are `cmp`-equal (callers at :86 and :91), so the rank merge is never the sole decision | that `cmp` equality of two spans implies byte equality of the whole suffix behind them (it does: `cmp` reads `min(a.len,b.len)` bytes then length then terminal) |
| PfpAssembly.tieBreakNatLt | `Nat.lt` is a strict total order | `xsa/runtime/rolling/finite_emit64.hpp:80` | `small[begin[j]]<small[begin[best]]` | established — continuation ranks are merged by `<` on the rank value | that `v.successor` order is the parse order (it is `psi`, raw_rank_view64.hpp:87) |
| PfpAssembly.byRep_refl | none | `xsa/runtime/rolling/finite_emit64.hpp:86` | `!cmp(key,span(a[j]))` | established — an item is `≤` itself by the `cmp==0` disjunct | — |
| PfpAssembly.rank_le_trans | `TieBreak succ` | `xsa/runtime/rolling/finite_emit64.hpp:75` | `need(s>previous && s<=m && v.position(s)>=left,"tie successor order")` | established — the merge pops non-decreasing ranks and refuses anything else | the bitmap `Marks` drain path (:81) which emits from a set, not from the merge |
| PfpAssembly.rank_eq_of_le_le | `TieBreak succ` | `xsa/runtime/rolling/finite_emit64.hpp:81` | `need(c.rows-start==num,"lost tie occurrences")` | established — every occurrence of the tie group is accounted for exactly once | — |
| PfpAssembly.lex_or_eq_trans | none | `xsa/runtime/rolling/finite_emit64.hpp:44` | `int z=std::memcmp(text+a.p+h,text+b.p+h,len-h);` | established | — |
| PfpAssembly.byRep_trans | `TieBreak succ` | `xsa/runtime/rolling/finite_emit64.hpp:55` | `++c.textcmp;` | established — the composite `(k1,k2,cmp)` order is transitive | the `keycmp/textcmp` counters are instrumentation, not proof |
| PfpAssembly.byRep_total | `TieBreak succ` | `xsa/runtime/rolling/finite_emit64.hpp:43` | `stop.check();}` | established — `cmp` is total on spans | — |
| PfpAssembly.prefixFree_of_length_eq | `p ≠ q`, equal widths | `xsa/runtime/rolling/finite_route64.hpp:13` | `cell_at` | established — the two-symbol cell key is fixed width | — |
| PfpAssembly.key_length_take | bucket key is `take w` and has length `w` | `xsa/runtime/rolling/finite_emit64.hpp:40` | `std::min<U>(8,rest)` | GAP — the slot key is a **truncated, zero-padded 16-byte** prefix, so it is fixed width only in the packed form; `pack` explicitly relies on a short span padding with zeros and on the tie falling to `cmp` (`:36-38` comment) | the zero-padding tie (a real key that continues with zero bytes) |
| PfpAssembly.lexLt_cons_cons | none | `xsa/runtime/rolling/finite_emit64.hpp:46` | `while(h<len && text[a.p+h]==text[b.p+h])++h;` | established | — |
| PfpAssembly.lex_iff_lexLt | none (the two files' `Lex` agree) | `xsa/runtime/rolling/finite_emit64.hpp:43` | `U len=std::min(a.len,b.len),h=0;while(len-h>65536)` | established — one definition of lex order underlies both modules | — |
| PfpAssembly.rest_order_cancel | shared prefix `k` | `xsa/runtime/rolling/finite_emit64.hpp:49` | `const auto& z=ix.bands[b];` | GAP — as `key_order_cancel`: the cancelled prefix is inferred from the band's cell span, and the *learned* prefix vector (`learned->at(b)`) is supplied by the caller, never checked | the `learned` prefix source (who fills it, and whether it equals the band's true shared prefix) |
| PfpAssembly.byRep_iff_lex_key_of_key_ne | distinct keys of width `w` decide | `xsa/runtime/rolling/finite_emit64.hpp:67` | `known=std::max<U>(skip(j.band),j.depth)` | GAP — the sort key starts at `max(skip(band), depth)`, so the "bucket key" that decides two different buckets is the *band's* two-symbol cell, while within a band the deciding prefix is the job depth. Lean's single `w` does not describe this two-level key | the job-level refinement depth and its interaction with `skip` |
| PfpAssembly.bucket_contiguous | distinct equal-width keys, `k₁ ≠ k₂` | `xsa/runtime/rolling/finite_route64.hpp:47` | `band_for[i]=unsigned(bands.size());` | established — no cell is split (`:42`) and each offset gets exactly one `band_for` | that cutting only at cell boundaries keeps bands *contiguous in key order*, true because `i` runs 0..CELL ascending |
| PfpAssembly.rows_below_of_key_lex | width-`w` keys, `Lex k₁ k₂` | `xsa/runtime/rolling/finite_route_bits.hpp:40` | `need(x<universe && (!seen` | established — within a posting run the offsets are strictly increasing in cell key | — |
| PfpAssembly.mem_insertionSort | none | `xsa/runtime/rolling/finite_emit_refine.hpp:18` | `need(got==j.d,"local descriptor interval coverage")` | established — `Planner::visit` re-walks the band's postings and refuses if the job's descriptor count changed, so a split loses no row | the `filter`/`prefix` replication (`ix.visit` re-reads the whole band per job) |
| PfpAssembly.pairwise_concat_gen | sorted pieces pairwise below | `xsa/runtime/rolling/finite_emit64.hpp:141` | `std::thread cat([&](){for(int j=0;j<lanes;++j)packets+=` | established — the cat drains lanes in job order | interleaving with the wave scheduler (lanes are `hi-lo` jobs, all live) |
| PfpAssembly.flatten_map_perm | `f` a permutation on each element | `xsa/runtime/rolling/finite_emit64.hpp:144` | `cat.join();stream_wall+=omp_get_wtime()-ts;` | established — total row count is checked at :146 (`sink_stats.bytes==12*(totals.rows+1)`) | — |
| PfpAssembly.bucket_sort_assembled | bucket widths, `hrow`, `horder`, `hpart` | `xsa/runtime/rolling/finite_emit_refine.hpp:36` | `need(d==ix.v.stats.owned && rows==ix.n,"refined coverage")` | established end to end: `Route::build` (bands) → `Planner::build` (jobs, ascending code) → `Emit::order`/`sort_slots` (PfpKeyFilter) → `Emit::expand` (PfpWindowOrder) → pipe cat (flatten) | the `exact` bypass job (`j.exact` at :27, expanded by `union_group` without a sort), and the seam LCPs at job edges |
| PfpAssembly.split_partition | none | `xsa/runtime/rolling/finite_emit_refine.hpp:32` | `if(!count \|\| children[count-1].d>slots \|\| c.d>slots-children[count-1].d){` | established — the children list is a partition of the parent's descriptors into ascending code intervals | that the code intervals stay ≤ `slots` (checked, and merged when too small) |
| PfpAssembly.runs_flatten_cons | `IsRunBoundary b rest.flatten` | `xsa/runtime/pfp/rows.cpp:281` | `start(gi, at, cur, byte, opens);` | GAP — this is the same hypothesis gap as `runs_append_of_boundary`: `BandFold` records `fresh = opens`, and `opens` is *false* whenever the grid moved the cut inside a run (rows.cpp:266-271) | the moved-cut accounting (`moved`, `max_rows_moved`) and why a moved cut is still product-identical |
| PfpAssembly.runs_flatten_of_bands | every non-final band cut is a run boundary | `xsa/runtime/pfp/rows.cpp:266` | `if (gi + 1 < out.size() && at >= group[gi].intended_row && !(cur % M1_BLOCK_RUNS) &&` | GAP — the producer's own checks for a bad band split are `PFP_BAND_NOTE` lines on stderr (rows.cpp:484-488), **not refusals**; the hard refusal lives in the writer (`stream_finish.hpp:467`,`:480`). Nothing in Lean covers the grid or the note-vs-refuse asymmetry | the m1 1024-run grid, `first_run%M1_BLOCK_RUNS`, and the `PFP_BAND_NOTE` soft failures |
| PfpAssembly.expand_runs_flatten_of_bands | `BandBoundaries bands` | `xsa/runtime/bit6/stream_finish.hpp:639` | `pf_check((blocks.run_base+blocks.runs)%M1_BLOCK_RUNS==0,` | partly — decode-back of the concatenation is enforced by the writer's own grid and carry checks, with numbers; the theorem's hypothesis is only true on the `fresh` cuts | the carry file format and the `--carry-prepass` two-pass protocol |
| PfpAssembly.runs_two_bands | one cut at a symbol change | `xsa/runtime/bit6/stream_finish.hpp:634` | `close_run();boundary_code=run.c;run={};` | established — a fresh end boundary closes the run and records its code | the `end_fresh=false` continuation branch (:634-660) |

## Gap register (what the five modules do NOT establish or cover)

1. **The trigger predicate.** Lean's `Trig t s := t s = 1 ∧ t (s+1) = 1` is a toy stand-in. The
   code's trigger is `xsa/runtime/rolling/pfp_trigger.hpp:10-14`, an FNV-style hash over 8 symbols
   with `h % 31 == 0` (plus `n-p>=W` in `raw_rank_view64.hpp:110`). No theorem states that this
   predicate yields prefix-free representatives; `PfpWindowOrder.counterexample_pfp_fails` exists
   precisely because the window model does not.
2. **The continued (mid-run) band cut.** `PfpRunConcat.runs_append_of_boundary` and
   `PfpAssembly.runs_flatten_of_bands` both require a symbol-change cut. `BandFold` (rows.cpp:240-315)
   is allowed to cut *inside* a run and hands the open run to the next writer through `save_carry`
   (stream_finish.hpp:405-443). That carry protocol — open flag, code, length, top, interior, m13
   sample repairs — is proved nowhere in Lean.
3. **The m1 block grid.** `M1_BLOCK_RUNS = 1024` (rows.cpp:24, stream_finish.hpp:174/218/226) is the
   condition that makes per-band m1 payloads concatenable. Lean models runs, never blocks, never the
   padded bit streams, never the grid.
4. **The LCP / seam layer.** `Emit::seam` (finite_emit64.hpp:45-48), `Emit::cmp`'s chunking,
   `rawview::View::extend`/`lce` (raw_rank_view64.hpp:79-100), `previous_lcp`, and the
   `(pos, lcp, predecessor)` row tuple are entirely unmodelled. `Emit::seam`'s own `need(...)` is the
   only statement of the invariant: a proper-prefix exhaustion between different finite keys can only
   be the EOF suffix.
5. **The m20 document accumulator.** `ctx.rs:539 DocAcc`, `doc_summary` (ctx.rs:909),
   `finish_slice` (ctx.rs:986) and the band-order merge `merge_slices` (ctx.rs:1467), plus
   `build_pfp.rs:807 merge_trailers`, which refuses when two bands disagree on the document count or
   the map. Every m20/m15 claim is outside all five Lean files.
6. **The packed key itself.** `PfpKeyFilter` assumes a prefix filter exists; it does not prove that
   `(k1,k2)` from `parse.cpp:79-105` (or `Slot.k1/k2` from `finite_emit64.hpp:34-42`) is one. The
   `BAD`/unkeyed-window escape (parse.cpp:83) means the comparator has a third branch the model has
   no syntax for.
7. **The posting encoding.** `Encoder`/`decode` (finite_route_bits.hpp:37-71), the `Layout` EF shape,
   and `Pages::locate`'s virtual-page arithmetic, with their own `need(...)` obligations, are not
   modelled; they are what `Route::visit` trusts when it says a posting names a head.
8. **Refusal discipline.** Sage's law is "refusals die with numbers". The writer obeys
   (stream_finish.hpp:467-484, :612-616, :639-643 all interpolate the offending rows/runs/codes).
   The producer's band diagnostics at rows.cpp:484-488 do **not** — they print `PFP_BAND_NOTE` and
   continue. That asymmetry is invisible to the Lean spec.

## Scoped assessment: a full Rust rewrite to the Lean spec

**What would have to be reimplemented** (the spec-bearing surface, ~4 kLOC of the named files plus
their load-bearing neighbours): the trigger scan and `Occ` naming/merge (`parse.cpp`), the upper ID
walker and induction (`lift.cpp` + `raw_rank_view64.hpp:from_parse`), the two-symbol cell census,
band formation and posting encode/decode (`finite_route64.hpp`, `finite_route_bits.hpp`), the
job planner (`finite_emit_refine.hpp`), the packed-key sort and tie merge (`finite_emit64.hpp`), the
run/router/band-fold and manifests (`rows.cpp`), the band writer's carry protocol and grid checks
(`stream_finish.hpp` — though the v10 container writer itself, `xsa_finish.cpp`, is 8.8 kLOC and is
*not* spec-bearing in Lean at all), and the orchestration + m20 merge (`build_pfp.rs`, `ctx.rs`).
The Lean spec would justify, at best, three of those components: the packed-key sort order, the
range partition, and the fresh-cut run concatenation.

**Invariants Lean does not yet model, which a rewrite would have to state first** (all eight items
of the gap register above, in this order of necessity): the prefix-freeness produced by the modulo-31
trigger; the mid-run cut and its carry (or a decision to forbid it); the m1 1024-run grid; the
LCP/seam contract including `Emit::seam`'s EOF-only rule; the m20 accumulator's band-order merge and
its equality refusal; the packed-key construction as an actual instance of `PackedKey`; the posting
EF encode/decode round trip; and the refusal-with-numbers discipline for the producer as well as the
writer.

**Risk to the existing pins.** The evidence inventory is a set of *byte-identity* pins: the v10
container compared against the trusted machine at 3 GB, the band-size invariance SHAs, dial
invariance, and the m20 trailer merge. A rewrite that reimplements the producer but reuses the
container writer keeps the strongest pin (product bytes) and loses only intermediate observables;
a rewrite that also touches the writer discards every pin at once. The tolerance-free seams are
`Emit::seam`'s LCP carry, `cmp`'s terminal rule, `Planner`'s anchored `exact` bypass, and the
carry's `top`/`interior` — each is a place where a plausible-looking Rust port is byte-wrong at a
small number of rows. The sort unit itself (PFP dictionary representatives), the PFP/order invariant
and the public entry point (`xsa build --pfp`) are unchanged by any rewrite, so a rewrite is a
*reimplementation*, not a design change — and TAPE_VISION.md forbids changing those regardless.

**Recommendation.** Do not rewrite to the spec. The spec is narrower than the machine by the eight
gaps above, so "rewrite to the Lean spec" would either silently drop the carry, the m1 grid and the
m20 merge (a product change, not a port) or require writing roughly as much new Lean as Rust. If the
goal is trust in the current path, the cheaper and higher-value step is to close the two gaps the
code's own `need(...)` checks already state — the `fresh`/continued cut and the m1 grid — in Lean,
then re-derive `PfpAssembly.runs_flatten_of_bands` with the carry as a hypothesis. If a rewrite is
nevertheless wanted, scope it to **one** component with an existing byte-identity pin and no carry
interaction (the cell census + posting encode/decode in `finite_route64.hpp`/`finite_route_bits.hpp`),
which is where a port can be proven byte-identical on fixtures.

**Effort range.** A spec-faithful rewrite of the whole producer + orchestrator (excluding the
8.8 kLOC container writer, which would have to be reused as-is): **2.5–4 engineer-months** for a
compiling, fixture-verified port, plus **1–2 months** of qualification to recover the 3 GB and
invariance pins — with a substantial chance (in my reading, >50 %) of losing at least one seam pin on
the first attempt because the carry and the m1 grid have no written contract. A single-component
rewrite with an existing pin: **1–2 engineer-weeks**. Closing the carry and m1-grid gaps in Lean
instead: **1–2 engineer-weeks**, and it is the prerequisite for either of the other two.
