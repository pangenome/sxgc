#!/usr/bin/env python3
"""Read-only cost/parity receipt for token consult exact summary/ladder/count ops.
Measures A3/A10 canonical parity and 100MB/1GB/10GB/100GB online + batch cost.
No asset mutation; all outputs under /mnt/nvme2n1/erikg/w132-consult-summary-bench.
"""
import json,os,re,struct,subprocess,sys,time
from pathlib import Path
import numpy as np
XSA='/home/erikg/sxgc/xsa/target/release/xsa'
OUT=Path('/mnt/nvme2n1/erikg/w132-consult-summary-bench')
OUT.mkdir(parents=True,exist_ok=True)
SEP=100278; TERM=100279; LN2_Q48=195103586505167
PATTERNS=Path('/home/erikg/sxgc/gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127/predeclared_100gb_patterns.ids')
DOCS=Path('/mnt/nvme2n1/erikg/emend/natural-lora-v1/scale/out/s3-v2/shard_00002/docs.npz')
SCALES=[('100MB','/mnt/nvme2n1/erikg/w131-int-work/100m/out/t.xstk2'),
        ('1GB','/mnt/nvme2n1/erikg/xstk2-1gb-w131/out/1gb.xstk2'),
        ('10GB','/mnt/nvme2n1/erikg/w131-int-work/a10/out/a10.xstk2'),
        ('100GB','/mnt/nvme2n1/erikg/xstk2-100gb-w131/out/pile-head100.xstk2')]
A3='/mnt/nvme2n1/erikg/xstk2-100gb-gate/a3work_finish/build_k0/a3.xstk2'
A10='/mnt/nvme2n1/erikg/w131-int-work/a10/out/a10.xstk2'
NDOCS=8

def log2_q48(k):
    if k<=1: return 0
    e=k.bit_length()-1; pow2=1<<e
    z=((k-pow2)<<48)//(k+pow2); z2=(z*z)>>48
    term=z; s=0; n=1
    while term and n<300:
        s+=term//n; term=(term*z2)>>48; n+=2
    frac=((s*2)<<48)//LN2_Q48
    return (e<<48)+frac

def ref_summary(pairs,raw,content,sep,top_k):
    pm=dict(pairs)
    assert sum(pm.values())==raw and pm.get(SEP,0)==sep and raw==content+sep
    assert TERM not in pm
    distinct=len(pm); top1=top2=singleton=0; sum_sq=0; ent_sum=0
    for sym,c in pm.items():
        assert c>0 and (sym==SEP or sym<=100277)
        if c==1: singleton+=1
        if c>top1: top2=top1; top1=c
        elif c>top2: top2=c
        sum_sq+=c*c; ent_sum+=c*log2_q48(c)
    if raw==0:
        ent=simpson=boundary=0; status=0
    else:
        ent=(log2_q48(raw)-ent_sum//raw)>>16
        simpson=((sum_sq<<32)//(raw*raw))&((1<<64)-1)
        boundary=((sep<<32)//raw)&((1<<64)-1)
        status=1 if distinct==1 else 2
    top=sorted(pm.items(),key=lambda kv:(-kv[1],kv[0]))[:top_k]
    return dict(status=status,raw=raw,content=content,sep=sep,distinct=distinct,
                entropy=ent,top1=top1,top2=top2,singleton=singleton,simpson=simpson,
                sum_sq_lo=sum_sq&((1<<64)-1),sum_sq_hi=sum_sq>>64,boundary=boundary,
                top=[list(x) for x in top])

def core_unpack(b,off=0):
    status=b[off]; topk_used=struct.unpack_from('<H',b,off+2)[0]; distinct=struct.unpack_from('<I',b,off+4)[0]
    vals=struct.unpack_from('<QQQQQQQQQQQ',b,off+8)
    return dict(status=status,topk_used=topk_used,distinct=distinct,raw=vals[0],content=vals[1],sep=vals[2],
                entropy=vals[3],top1=vals[4],top2=vals[5],singleton=vals[6],simpson=vals[7],
                sum_sq_lo=vals[8],sum_sq_hi=vals[9],boundary=vals[10],query_ns=struct.unpack_from('<Q',b,off+96)[0])

def summary_get(core,pairs):
    return dict(status=core['status'],raw=core['raw'],content=core['content'],sep=core['sep'],distinct=core['distinct'],
                entropy=core['entropy'],top1=core['top1'],top2=core['top2'],singleton=core['singleton'],
                simpson=core['simpson'],sum_sq_lo=core['sum_sq_lo'],sum_sq_hi=core['sum_sq_hi'],
                boundary=core['boundary'],top=[list(x) for x in pairs])

def parse_rows(path):
    data=Path(path).read_bytes(); assert data[:8]==b'XSACONS1'; ver,res=struct.unpack_from('<II',data,8)
    out=[]; off=16
    while off<len(data):
        if ver==5:
            nsym,ctxlen,flags,doc,offp,width,eof=struct.unpack_from('<IHHQQQQ',data,off); off+=40
            pairs=[]
            for _ in range(nsym):
                s,c=struct.unpack_from('<IQ',data,off); off+=12; pairs.append((s,c))
            docid,base,depth=struct.unpack_from('<QQQ',data,off); off+=24
            out.append(dict(ver=5,pairs=pairs,width=width,eof=eof,flags=flags,ctxlen=ctxlen,doc=doc,off=offp,
                            docid=docid,base=base,depth=depth))
        elif ver==6:
            topk_used,ctxlen,flags,doc,offp,width,eof,content=struct.unpack_from('<IHHQQQQQ',data,off); off+=48
            distinct,res2=struct.unpack_from('<II',data,off); off+=8
            ent,top1,top2,sing,simpson,lo,hi,boundary,res3=struct.unpack_from('<QQQQQQQQQ',data,off); off+=72
            pairs=[]
            for _ in range(topk_used):
                s,c=struct.unpack_from('<IQ',data,off); off+=12; pairs.append((s,c))
            docid,base,depth=struct.unpack_from('<QQQ',data,off); off+=24
            out.append(dict(ver=6,pairs=pairs,width=width,eof=eof,content=content,distinct=distinct,entropy=ent,
                            top1=top1,top2=top2,singleton=sing,simpson=simpson,sum_sq_lo=lo,sum_sq_hi=hi,boundary=boundary,
                            flags=flags,ctxlen=ctxlen,doc=doc,off=offp,docid=docid,base=base,depth=depth))
        else: raise AssertionError(ver)
    assert off==len(data)
    return ver,res,out

def run_batch_timed(idx, windows, outbin, summary, topk, journal=False):
    cmd=['/usr/bin/time','-v',XSA,'consult','--container',idx,'--windows',str(windows),'--output',str(outbin),'--left','1024']
    if summary:
        cmd += ['--summary','--top-k',str(topk)]
    la0=loadavg(); t0=time.perf_counter(); r=subprocess.run(cmd,capture_output=True,text=True); wall=time.perf_counter()-t0
    if r.returncode!=0:
        raise RuntimeError(f'batch failed rc={r.returncode} stderr={r.stderr[:2000]}')
    rss_kb=None; m=re.search(r'Maximum resident set size \(kbytes\):\s*(\d+)',r.stderr)
    if m: rss_kb=int(m.group(1))
    return dict(wall_s=round(wall,4),max_rss_kb=rss_kb,out_bytes=Path(outbin).stat().st_size,loadavg_start=la0,loadavg_end=loadavg(),stderr_tail=r.stderr[-500:])

def loadavg():
    try: return [float(x) for x in Path('/proc/loadavg').read_text().split()[:3]]
    except Exception: return []

def process_rss_kb(pid):
    try:
        txt=Path(f'/proc/{pid}/status').read_text()
        rss=hwm=0
        for ln in txt.splitlines():
            if ln.startswith('VmRSS:'): rss=int(ln.split()[1])
            if ln.startswith('VmHWM:'): hwm=int(ln.split()[1])
        return rss,hwm
    except Exception: return 0,0

def online_scale(name,idx,docs,pats):
    la0=loadavg()
    t_open=time.perf_counter()
    p=subprocess.Popen([XSA,'consult','--container',idx,'--serve'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    def send(b): p.stdin.write(struct.pack('<I',len(b))+b); p.stdin.flush()
    def recv():
        h=p.stdout.read(4)
        if len(h)!=4: raise RuntimeError('EOF server stderr='+p.stderr.read().decode()[:2000])
        n=struct.unpack('<I',h)[0]; b=p.stdout.read(n)
        if len(b)!=n: raise RuntimeError('short reply')
        return b
    send(b'XTQC1'); hello=recv(); open_s=time.perf_counter()-t_open
    rss_open,hwm_open=process_rss_kb(p.pid)
    assert hello[:5]==b'XTQC1'
    # full QUERY parsing
    def full_query(ctx):
        t0=time.perf_counter_ns()
        send(bytes([1])+struct.pack('<I',len(ctx))+b''.join(struct.pack('<I',x) for x in ctx))
        r=recv(); wall=time.perf_counter_ns()-t0
        assert r[0]==0x81
        raw,cont,sep,nsym,res,ns=struct.unpack_from('<QQQIIQ',r,36); pairs={}; off=76
        for _ in range(nsym): s,c=struct.unpack_from('<IQ',r,off); off+=12; pairs[s]=c
        assert off==len(r)
        return dict(ptr=r[4:36],raw=raw,content=cont,sep=sep,pairs=pairs,server_ns=ns,wall_ns=wall,reply_bytes=len(r),nsym=nsym)
    def summary_query(ctx,topk):
        t0=time.perf_counter_ns()
        send(bytes([6])+struct.pack('<I',len(ctx))+b''.join(struct.pack('<I',x) for x in ctx)+bytes([topk]))
        r=recv(); wall=time.perf_counter_ns()-t0
        assert r[0]==0x85 and r[1]==1
        ptr=r[4:36]; core=core_unpack(r,36); k=core['topk_used']; off=140; pairs=[]
        for _ in range(k): s,c=struct.unpack_from('<IQ',r,off); off+=12; pairs.append((s,c))
        assert off==len(r)
        return dict(ptr=ptr,core=core,pairs=pairs,wall_ns=wall,reply_bytes=len(r),server_ns=core['query_ns'])
    def count_ptr(ptr,sym):
        t0=time.perf_counter_ns()
        send(bytes([9])+ptr+struct.pack('<I',sym))
        r=recv(); wall=time.perf_counter_ns()-t0
        assert r[0]==0x89 and r[1]==1
        rsym,res=struct.unpack_from('<II',r,36); cnt,raws,ns=struct.unpack_from('<QQQ',r,44)
        assert rsym==sym
        return dict(count=cnt,raw=raws,server_ns=ns,wall_ns=wall,reply_bytes=len(r))
    def ladder(ctx,depths,topk):
        t0=time.perf_counter_ns()
        payload=bytes([8])+struct.pack('<I',len(ctx))+b''.join(struct.pack('<I',x) for x in ctx)+struct.pack('<I',len(depths))+b''.join(struct.pack('<I',d) for d in depths)+bytes([topk])
        send(payload); r=recv(); wall=time.perf_counter_ns()-t0
        assert r[0]==0x86 and r[1]==1
        nd=struct.unpack_from('<H',r,2)[0]; tk=struct.unpack_from('<H',r,4)[0]; assert nd==len(depths) and tk==topk
        entries=[]; off=8
        for d in depths:
            gotd=struct.unpack_from('<I',r,off)[0]; ptr=r[off+4:off+36]; core=core_unpack(r,off+36); k=core['topk_used']; off2=off+140; pairs=[]
            for _ in range(k): s,c=struct.unpack_from('<IQ',r,off2); off2+=12; pairs.append((s,c))
            assert gotd==d; entries.append(dict(depth=d,ptr=ptr,core=core,pairs=pairs)); off=off2
        assert off==len(r)
        return dict(entries=entries,wall_ns=wall,reply_bytes=len(r))
    # real docs contexts
    full_stats=[]; sum_stats=[]; cnt_stats=[]; ladder_stats=[]; parity_bad=0
    per_depth={str(d):{'n':0,'nsym_sum':0,'nsym_max':0,'full_reply_sum':0,'full_wall_ns_sum':0,'full_server_ns_sum':0,'summary_reply_sum':0,'summary_wall_ns_sum':0,'summary_server_ns_sum':0} for d in range(1,17)}
    for di,seq in enumerate(docs):
        seq=[int(x) for x in seq]
        for d in range(1,17):
            ctx=seq[16-d:16]
            f=full_query(ctx)
            s=summary_query(ctx,8)
            ref=ref_summary(list(f['pairs'].items()),f['raw'],f['content'],f['sep'],8)
            got=summary_get(s['core'],s['pairs'])
            if got!=ref: parity_bad+=1; print('PARITY BAD',name,di,d,got,ref); sys.exit(2)
            full_stats.append(f); sum_stats.append(s)
            pd=per_depth[str(d)]; pd['n']+=1; pd['nsym_sum']+=f['nsym']; pd['nsym_max']=max(pd['nsym_max'],f['nsym'])
            pd['full_reply_sum']+=f['reply_bytes']; pd['full_wall_ns_sum']+=f['wall_ns']; pd['full_server_ns_sum']+=f['server_ns']
            pd['summary_reply_sum']+=s['reply_bytes']; pd['summary_wall_ns_sum']+=s['wall_ns']; pd['summary_server_ns_sum']+=s['server_ns']
            if d<16:
                sym=seq[15]
                c=count_ptr(f['ptr'],sym)
                if c['count']!=f['pairs'].get(sym,0) or c['raw']!=f['raw']: parity_bad+=1; print('COUNT BAD',name,di,d,sym,c,f['pairs'].get(sym,0)); sys.exit(2)
                cnt_stats.append(c)
        l=ladder(seq,list(range(1,17)),8)
        # compare ladder entries against the full queries we just did (need recompute reference or store; redo full? store per doc map)
        # store full hist per depth in this doc
        # we didn't store; redo full queries would double cost; instead we stored full_stats order = doc*16+(d-1)
        base_idx=di*16
        for ei,e in enumerate(l['entries']):
            f=full_stats[base_idx+ei]
            ref=ref_summary(list(f['pairs'].items()),f['raw'],f['content'],f['sep'],8)
            got=summary_get(e['core'],e['pairs'])
            if got!=ref: parity_bad+=1; print('LADDER BAD',name,di,ei+1); sys.exit(2)
        ladder_stats.append(l)
    rss_end,hwm_end=process_rss_kb(p.pid)
    p.stdin.close(); p.wait(timeout=30); rc=p.returncode; err=p.stderr.read().decode(errors='replace')[-1000:]
    if rc!=0: raise RuntimeError(f'server rc={rc} {err}')
    def sum_q(lst,key): return sum(x[key] for x in lst)
    result={
      'name':name,'index':idx,'loadavg_start':la0,'loadavg_end':loadavg(),'open_s':round(open_s,4),'rss_open_kb':rss_open,'hwm_open_kb':hwm_open,'hwm_end_kb':hwm_end,
      'docs':len(docs),'depths':16,'full_queries':len(full_stats),'summary_queries':len(sum_stats),'counts':len(cnt_stats),'ladders':len(ladder_stats),
      'full_total_wall_s':round(sum_q(full_stats,'wall_ns')/1e9,4),
      'full_total_server_s':round(sum_q(full_stats,'server_ns')/1e9,4),
      'full_total_reply_bytes':sum_q(full_stats,'reply_bytes'),
      'summary_total_wall_s':round(sum_q(sum_stats,'wall_ns')/1e9,4),
      'summary_total_server_s':round(sum_q(sum_stats,'server_ns')/1e9,4),
      'summary_total_reply_bytes':sum_q(sum_stats,'reply_bytes'),
      'count_total_wall_s':round(sum_q(cnt_stats,'wall_ns')/1e9,4) if cnt_stats else 0,
      'count_total_server_s':round(sum_q(cnt_stats,'server_ns')/1e9,4) if cnt_stats else 0,
      'count_total_reply_bytes':sum_q(cnt_stats,'reply_bytes') if cnt_stats else 0,
      'ladder_requests':len(ladder_stats),
      'ladder_total_wall_s':round(sum_q(ladder_stats,'wall_ns')/1e9,4),
      'ladder_total_reply_bytes':sum_q(ladder_stats,'reply_bytes'),
      'ladder_entries':sum(len(x['entries']) for x in ladder_stats),
      'ladder_server_ns_sum':sum(e['core']['query_ns'] for x in ladder_stats for e in x['entries']),
      'parity_bad':parity_bad,
      'per_depth':{}
    }
    for d,pd in per_depth.items():
        n=pd['n']
        result['per_depth'][d]={'nsym_mean':round(pd['nsym_sum']/n,2),'nsym_max':pd['nsym_max'],
            'full_reply_mean':round(pd['full_reply_sum']/n,1),'full_wall_us_mean':round(pd['full_wall_ns_sum']/n/1e3,1),'full_server_us_mean':round(pd['full_server_ns_sum']/n/1e3,1),
            'summary_reply_mean':round(pd['summary_reply_sum']/n,1),'summary_wall_us_mean':round(pd['summary_wall_ns_sum']/n/1e3,1),'summary_server_us_mean':round(pd['summary_server_ns_sum']/n/1e3,1)}
    return result

def main():
    z=np.load(DOCS,allow_pickle=False); prefix=z['prefix_tokens']; target=z['target_tokens']
    docs=[[int(x) for x in prefix[i]]+[int(x) for x in target[i]] for i in range(NDOCS)]
    pats=[[int(x) for x in ln.split()] for ln in PATTERNS.read_text().splitlines() if ln.strip()]
    report={'schema':'sxgc-w132-consult-summary-bench-v1','binary':XSA,'binary_sha256':subprocess.check_output(['sha256sum',XSA],text=True).split()[0],
            'canonical_patterns':{'count':len(pats)},'scales':{},'canonical_parity':{},'batch':{}}
    # canonical parity on A3 and A10 via batch v5 vs v6 topk8
    for tag,idx in [('A3',A3),('A10',A10)]:
        wf=OUT/f'{tag}_canon_windows.jsonl'
        with open(wf,'w') as f:
            for i,p in enumerate(pats):
                f.write(json.dumps({'doc':0,'start':i,'prefix':p,'tokens':[SEP]})+'\n')
        v5=OUT/f'{tag}_canon_v5.bin'; v6=OUT/f'{tag}_canon_v6.bin'
        for x in (v5,Path(str(v5)+'.journal'),v6,Path(str(v6)+'.journal')):
            if x.exists(): x.unlink()
        m5=run_batch_timed(idx,wf,v5,False,0); m6=run_batch_timed(idx,wf,v6,True,8)
        _,_,r5=parse_rows(v5); ver6,res6,r6=parse_rows(v6); assert (ver6,res6)==(6,100280) and len(r5)==len(r6)==len(pats)
        bad=0
        for a,b in zip(r5,r6):
            ref=ref_summary(a['pairs'],a['width'],a['width']-a['eof'],a['eof'],8)
            got=dict(status=2 if b['distinct']>1 else (1 if b['width']>0 else 0),raw=b['width'],content=b['content'],sep=b['eof'],
                     distinct=b['distinct'],entropy=b['entropy'],top1=b['top1'],top2=b['top2'],singleton=b['singleton'],
                     simpson=b['simpson'],sum_sq_lo=b['sum_sq_lo'],sum_sq_hi=b['sum_sq_hi'],boundary=b['boundary'],top=[list(x) for x in b['pairs']])
            if got!=ref: bad+=1
        report['canonical_parity'][tag]={'patterns':len(pats),'v5':m5,'v6':m6,'parity_bad':bad}
    # online scales
    for name,idx in SCALES:
        print('ONLINE',name,flush=True)
        report['scales'][name]=online_scale(name,idx,docs,pats)
        print('done',name,report['scales'][name]['open_s'],report['scales'][name]['full_total_wall_s'],report['scales'][name]['ladder_total_wall_s'],flush=True)
    # batch v5/v6 on 120 real windows per scale
    wf=OUT/'real_windows.jsonl'
    with open(wf,'w') as f:
        for seq in docs:
            for d in range(1,16):
                f.write(json.dumps({'doc':0,'start':0,'prefix':seq[16-d:16],'tokens':[seq[15]]})+'\n')
    for name,idx in SCALES:
        print('BATCH',name,flush=True)
        v5=OUT/f'{name}_batch_v5.bin'; v6=OUT/f'{name}_batch_v6.bin'
        for x in (v5,Path(str(v5)+'.journal'),v6,Path(str(v6)+'.journal')):
            if x.exists(): x.unlink()
        m5=run_batch_timed(idx,wf,v5,False,0); m6=run_batch_timed(idx,wf,v6,True,8)
        _,_,r5=parse_rows(v5); ver6,res6,r6=parse_rows(v6); assert (ver6,res6)==(6,100280) and len(r5)==len(r6)==len(docs)*15
        bad=0
        for a,b in zip(r5,r6):
            ref=ref_summary(a['pairs'],a['width'],a['width']-a['eof'],a['eof'],8)
            got=dict(status=2 if b['distinct']>1 else (1 if b['width']>0 else 0),raw=b['width'],content=b['content'],sep=b['eof'],
                     distinct=b['distinct'],entropy=b['entropy'],top1=b['top1'],top2=b['top2'],singleton=b['singleton'],
                     simpson=b['simpson'],sum_sq_lo=b['sum_sq_lo'],sum_sq_hi=b['sum_sq_hi'],boundary=b['boundary'],top=[list(x) for x in b['pairs']])
            if got!=ref: bad+=1
        report['batch'][name]={'windows':len(docs)*15,'v5':m5,'v6':m6,'parity_bad':bad}
        print('batch done',name,m5['wall_s'],m6['wall_s'],m5['out_bytes'],m6['out_bytes'],flush=True)
        (OUT/'bench_report.json').write_text(json.dumps(report,indent=1,sort_keys=True)+'\n')
    (OUT/'bench_report.json').write_text(json.dumps(report,indent=1,sort_keys=True)+'\n')
    print('ALL DONE',flush=True)
if __name__=='__main__': main()
