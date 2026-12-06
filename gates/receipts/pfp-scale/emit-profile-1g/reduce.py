"""Summarize only this qualification run's binary traces and logs."""
from collections import Counter,defaultdict
from pathlib import Path
import sys,subprocess as sp,json,struct,re
work=Path(sys.argv[1]);arm=sys.argv[2];a=work/arm
log=(work/'null.log' if arm=='null' else a/'build.log').read_text()

def kv(s):
 def conv(x):
  try:return int(x)
  except ValueError:
   try:return float(x)
   except ValueError:return x
 return {k:conv(v) for k,v in re.findall(r'(\w+)=([^ ]+)',s.strip())}

def sym(exe,pcs,inlines=True):
 inp=''.join(f'{pc:#x}\n' for pc in sorted(pcs));cmd=['llvm-symbolizer-18','--inlines' if inlines else '--no-inlines','--output-style=JSON','--obj='+str(exe)]
 p=sp.run(cmd,input=inp,text=True,check=True,stdout=sp.PIPE,timeout=50)
 return {int(z['Address'],16):z['Symbol'] for z in map(json.loads,p.stdout.splitlines())}

def classify(k,f):
 frames=[(x['FileName'].split('/')[-1],x['Line'],x['FunctionName']) for x in f];frames=[x for x in frames if x[0] in ('raw_rank_view64.hpp','finite_emit64.hpp','finite_emit_rows.hpp','finite_emit_refine.hpp','finite_tile_pipe64.hpp','finite_route64.hpp','finite_route_bits.hpp','measure.hpp') and x[2] not in ('rawview::need(bool, char const*)','rawview::Stop::check() const')]
 if not frames:return 'other/unresolved'
 file,line,fn=frames[0]
 if k==1:
  if file=='finite_route_bits.hpp':return 'token -> head/offset' if line>=77 else 'EF refill/decode'
  if file=='measure.hpp':return 'probe'
  if file=='finite_route64.hpp':return 'route/validate head'
  if file=='raw_rank_view64.hpp' or 'Planner::span' in fn:return 'rank columns / representative span'
  if file=='finite_emit64.hpp':return 'gather/pack projected key'
  return 'gather control'
 if k==2:
  if file=='raw_rank_view64.hpp' or file=='finite_emit_refine.hpp':return 'rank columns / representative span'
  if 'Emit::cmp' in fn:return 'compare representative bytes'
  if file=='finite_emit64.hpp' and 70<=line<=77:return 'four digit passes'
  if file=='finite_emit64.hpp':return 'residual sort / slot operations'
  return 'other sort'
 if k==3:
  if file=='finite_emit_rows.hpp' and 'finiteemit::row(' in fn:return 'row encode / packet store'
  if file=='finite_tile_pipe64.hpp':return 'row encode / packet store' if line in (13,15) else 'packet / lane control'
  if file=='raw_rank_view64.hpp':
   if 'predecessor' in fn:return 'predecessor byte'
   if any('View::lce(' in n or 'View::previous_lcp' in n for _,_,n in frames):return 'aligned LCP / rank RMQ'
   return 'rank navigation / span'
  if file=='finite_emit_refine.hpp':return 'rank navigation / span'
  if 'Emit::seam' in fn:return 'adjacent representative LCP'
  if 'Emit::cmp' in fn:return 'representative equality'
  if 'SliceQueue' in fn or file=='measure.hpp':return 'packet / lane control'
  if file=='finite_emit64.hpp' and line in (45,46):return 'rank navigation / span'
  return 'group logic / expansion other'
 return 'send' if 'send' in fn or file=='finite_emit_rows.hpp' else 'ordered drain / control'

def top(c):return dict(c.most_common())
R={}; rows=[];summed=defaultdict(Counter);waves=[];pending=defaultdict(dict)
for line in log.splitlines():
 if line.startswith('EPHASE '):
  z=kv(line);name=z.pop('name');summed[name].update(z);rows.append((name,z));
  if name in ('gather_thread','radix4_thread','keyties_thread'):pending[z['units']][name]=z['wall']
  if name=='order_process':
   w=max(pending.values(),key=lambda t:sum(t.values()),default={});waves.append(dict(w,units=z['units'],order=z['wall'],all_lanes=len(pending)));pending.clear()
 for prefix in ('PFP_ROW_TIME','PFP_ROWS','PFP_RADIX','PFP_POSTING_RAM','PFP_WITNESS_RESERVE','EPIPE','STREAM_CONTEXT_TIME','XSA_FINISH_TIME'):
  if line.startswith(prefix+' '):R[prefix]=kv(line)
 if line.startswith('ECONS '):z=kv(line);R['ECONS_'+z.pop('name')]=z
 if line.startswith('EINDIRECT '):summed['adjacent_address_sample'].update(kv(line))
R['phase_totals']=summed;R['critical_lane_by_wave']=waves
pc=a/'pc'
if pc.exists():
 counts=Counter(struct.iter_unpack('<III',pc.read_bytes())); lookup=sym(work/'tools/pfp_rows',{p for _,p,_ in counts});groups=defaultdict(Counter);toph=defaultdict(Counter)
 for (k,p,ext),n in counts.items():
  f=lookup[p];groups[k][classify(k,f)]+=n
  if f:
   x=next((q for q in f if q['FileName'].endswith('.hpp')),f[0]);fn=x['FunctionName'].split('(')[0];toph[k][x['FileName'].split('/')[-1]+':'+str(x['Line'])+' '+fn[:90]]+=n
 R['producer_pc_counts']={k:top(v) for k,v in groups.items()};R['producer_pc_source_top12']={k:dict(v.most_common(12)) for k,v in toph.items()};R['producer_pc_fallback_samples']=sum(n for (k,p,e),n in counts.items() if e);R['producer_pc_unmapped_samples']=sum(n for (k,p,e),n in counts.items() if not p)
for name,exe in [('context',Path.cwd()/'xsa/target/release/xsa'),('finish',work/'tools/xsa_finish')]:
 p=a/f'samples.{name}.pc'
 if not p.exists() or not p.stat().st_size:continue
 cs=Counter(struct.iter_unpack('<II',p.read_bytes()));names=sym(exe,{pc for pc,x in cs},False);symbols=Counter()
 for (pc,ext),n in cs.items():
  s=names[pc][0]['FunctionName'] or '(unmapped)';symbols[s]+=n
 R[name+'_samples']=sum(cs.values());R[name+'_symbols']=top(symbols)
pe=a/'ef'
if pe.exists():
 seq=defaultdict(list);pages=set();total=Counter();prevstream={};bandpages=defaultdict(set);pext=defaultdict(lambda:[1<<63,-1]);
 for off,size,band,stream,_ in struct.iter_unpack('<QIIII',pe.read_bytes()):
  total['bytes']+=size;total['reads']+=1;pg=range(off//4096,(off+size-1)//4096+1);pages.update(pg);bandpages[band].update(pg);total['page_intersections']+=len(pg);seq[band].append((off,size));key=(band,stream)
  if key in prevstream:total['within_stream_transitions']+=1;total['within_stream_exact_adjacent']+=prevstream[key]==off
  prevstream[key]=off+size;pext[band][0]=min(pext[band][0],off);pext[band][1]=max(pext[band][1],off+size)
 for band,rr in seq.items():
  for (p,n),(q,m) in zip(rr,rr[1:]):
   total['within_band_transitions']+=1;total['within_band_exact_adjacent']+=q==p+n;total['within_band_backward']+=q<p;total['within_band_same_or_next_page']+=q//4096 in ((p+n-1)//4096,(p+n-1)//4096+1)
 total['unique_4K_pages']=len(pages);total['range_page_counts_sum']=sum(map(len,bandpages.values()));total['streams']=len(prevstream);R['posting_access']=dict(total);R['posting_bands']=[{'band':b,'reads':len(seq[b]),'bytes':sum(n for _,n in seq[b]),'pages':len(pages),'first_byte':pext[b][0],'end_byte':pext[b][1]} for b,pages in sorted(bandpages.items())]
print(json.dumps(R,indent=2))
