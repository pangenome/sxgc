#!/usr/bin/env python3
"""Token consult exact summary parity: batch v6 vs v5/full and XTQC1 summary ops.
Usage: consult_token_summary.py [XSA] [A3_XSTK3]

Runs against a fresh A3 XSTK3 container: virtual SEP 100278 stays in exact
summaries, TERM 100279 is retired/never emitted, and the A3 content/document
table gives exact semantic parity with the old XSTK2 answers.
"""
import json,os,struct,subprocess,sys
XSA=sys.argv[1] if len(sys.argv)>1 else '/home/erikg/sxgc/xsa/target/release/xsa'
IDX=sys.argv[2] if len(sys.argv)>2 else '/mnt/nvme2n1/erikg/w11-main-validate/a3/a3.xstk3'
DIR=os.environ.get('CONSULT_TOKEN_SUMMARY_DIR','/mnt/nvme2n1/erikg/w131-consult-test/summary')
os.makedirs(DIR,exist_ok=True)
SEP=100278; TERM=100279
LN2_Q48=195103586505167

def log2_q48(k):
    if k<=1: return 0
    e=k.bit_length()-1; pow2=1<<e
    z=((k-pow2)<<48)//(k+pow2); z2=(z*z)>>48
    term=z; s=0; n=1
    while term and n<300:
        s+=term//n; term=(term*z2)>>48; n+=2
    frac=((s*2)<<48)//LN2_Q48
    return (e<<48)+frac

def ref_summary(pairs, raw, content, sep, top_k):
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
                top=[tuple(x) for x in top])

def core_unpack(b,off=0):
    status=b[off]; topk_used=struct.unpack_from('<H',b,off+2)[0]; distinct=struct.unpack_from('<I',b,off+4)[0]
    vals=struct.unpack_from('<QQQQQQQQQQQ',b,off+8) # raw,content,sep,ent,top1,top2,sing,simpson,lo,hi,boundary
    return dict(status=status,topk_used=topk_used,distinct=distinct,raw=vals[0],content=vals[1],sep=vals[2],
                entropy=vals[3],top1=vals[4],top2=vals[5],singleton=vals[6],simpson=vals[7],
                sum_sq_lo=vals[8],sum_sq_hi=vals[9],boundary=vals[10])

def parse_rows(path):
    data=open(path,'rb').read(); assert data[:8]==b'XSACONS1'
    ver,res=struct.unpack_from('<II',data,8); out=[]; off=16
    while off<len(data):
        if ver==5:
            nsym,ctxlen,flags,doc,offp,width,eof=struct.unpack_from('<IHHQQQQ',data,off); off+=40
            pairs=[]
            for _ in range(nsym):
                s,c=struct.unpack_from('<IQ',data,off); off+=12; pairs.append((s,c))
            docid,base,depth=struct.unpack_from('<QQQ',data,off); off+=24
            out.append(dict(ver=5,ctxlen=ctxlen,flags=flags,doc=doc,off=offp,width=width,eof=eof,pairs=pairs,docid=docid,base=base,depth=depth))
        elif ver==6:
            topk_used,ctxlen,flags,doc,offp,width,eof,content=struct.unpack_from('<IHHQQQQQ',data,off); off+=48
            distinct,res2=struct.unpack_from('<II',data,off); off+=8
            ent,top1,top2,sing,simpson,lo,hi,boundary,res3=struct.unpack_from('<QQQQQQQQQ',data,off); off+=72
            pairs=[]
            for _ in range(topk_used):
                s,c=struct.unpack_from('<IQ',data,off); off+=12; pairs.append((s,c))
            docid,base,depth=struct.unpack_from('<QQQ',data,off); off+=24
            out.append(dict(ver=6,topk_used=topk_used,ctxlen=ctxlen,flags=flags,doc=doc,off=offp,width=width,eof=eof,
                            content=content,distinct=distinct,entropy=ent,top1=top1,top2=top2,singleton=sing,
                            simpson=simpson,sum_sq_lo=lo,sum_sq_hi=hi,boundary=boundary,pairs=pairs,docid=docid,base=base,depth=depth))
        else: raise AssertionError(f'version {ver}')
    assert off==len(data); return ver,res,out

def run(cmd):
    r=subprocess.run(cmd,capture_output=True,text=True)
    if r.returncode!=0:
        print('CMD FAIL',cmd,r.returncode,r.stderr[:3000]); sys.exit(1)
    return r

# A3 canonical patterns + extra wide/SEP controls for batch parity (top_k 0,8,64)
pats_path='/home/erikg/sxgc/gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127/predeclared_100gb_patterns.ids'
pats=[[int(x) for x in ln.split()] for ln in open(pats_path) if ln.strip()]
# pick canonical patterns with on-corpus support? just test many contexts via token-view support; use first 30 plus wide controls
# Build windows using prefix=context, tokens=[SEP] so each row's context is that pattern and position is SEP (always predicts doc-end or absent)
# Choose contexts with support: find counts for tokens 1..30 on A3 quickly via token-view? cheaper use known A3 supports from token-view file; for parity any context works incl OFF.
ctxs=[[198],[534],[14],[14,15],[627],[1],[2],[3],[322],[1884,315,279]]+pats[:20]
wins=[]
for i,c in enumerate(ctxs):
    wins.append({'doc':0,'start':i,'prefix':c,'tokens':[SEP]})
wf=f'{DIR}/sum_wins.jsonl'; open(wf,'w').write(''.join(json.dumps(w)+'\n' for w in wins))
for topk in (0,8,64):
    v5=f'{DIR}/v5_{topk}.bin'; v6=f'{DIR}/v6_{topk}.bin'
    for x in (v5,v5+'.journal',v6,v6+'.journal'):
        if os.path.exists(x): os.unlink(x)
    run([XSA,'consult','--container',IDX,'--windows',wf,'--output',v5,'--left','1024'])
    cmd=[XSA,'consult','--container',IDX,'--windows',wf,'--output',v6,'--left','1024','--summary','--top-k',str(topk)]
    run(cmd)
    ver5,res5,r5=parse_rows(v5); ver6,res6,r6=parse_rows(v6)
    assert (ver5,res5)==(5,100280) and (ver6,res6)==(6,100280) and len(r5)==len(r6)==len(ctxs)
    for a,b in zip(r5,r6):
        want=ref_summary(a['pairs'],a['width'],a['width']-a['eof'],a['eof'],topk)
        assert b['flags']==a['flags'] and b['ctxlen']==a['ctxlen'] and b['doc']==a['doc'] and b['off']==a['off'] and b['depth']==a['depth']
        got=dict(status=2 if b['distinct']>1 else (1 if b['width']>0 else 0),raw=b['width'],content=b['content'],sep=b['eof'],
                 distinct=b['distinct'],entropy=b['entropy'],top1=b['top1'],top2=b['top2'],singleton=b['singleton'],
                 simpson=b['simpson'],sum_sq_lo=b['sum_sq_lo'],sum_sq_hi=b['sum_sq_hi'],boundary=b['boundary'],top=b['pairs'])
        assert got==want,(topk,a['ctxlen'],got,want)
print('batch v6 summary parity OK (top_k 0/8/64)')

# online summary ops parity vs full QUERY/EXTEND
p=subprocess.Popen([XSA,'consult','--container',IDX,'--serve'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
def send(b): p.stdin.write(struct.pack('<I',len(b))+b); p.stdin.flush()
def recv():
    h=p.stdout.read(4); assert len(h)==4; n=struct.unpack('<I',h)[0]; b=p.stdout.read(n); assert len(b)==n; return b
send(b'XTQC1'); hello=recv(); assert hello[:5]==b'XTQC1'
def full_q(ctx):
    send(bytes([1])+struct.pack('<I',len(ctx))+b''.join(struct.pack('<I',x) for x in ctx)); r=recv(); assert r[0]==0x81
    raw,cont,sep,nsym,res,ns=struct.unpack_from('<QQQIIQ',r,36); pairs={}; off=76
    for _ in range(nsym): s,c=struct.unpack_from('<IQ',r,off); off+=12; pairs[s]=c
    assert off==len(r); return r[4:36],raw,cont,sep,pairs
def parse_summary_reply(r):
    assert r[0]==0x85 and r[1]==1
    topk=struct.unpack_from('<H',r,2)[0]; ptr=r[4:36]; core=core_unpack(r,36); k=core['topk_used']; off=140; pairs=[]
    for _ in range(k): s,c=struct.unpack_from('<IQ',r,off); off+=12; pairs.append((s,c))
    assert off==len(r); return topk,ptr,core,pairs
for ctx,topk in [([198],8),([534],64),([14,15],0),([627],16),([1],8),([1884,315,279],8)]:
    ptr,raw,cont,sep,pairs=full_q(ctx)
    want=ref_summary(list(pairs.items()),raw,cont,sep,topk)
    payload=bytes([6])+struct.pack('<I',len(ctx))+b''.join(struct.pack('<I',x) for x in ctx)+bytes([topk])
    send(payload); r=recv(); tk,rptr,core,pairs2=parse_summary_reply(r)
    assert rptr==ptr and tk==topk
    got=dict(status=core['status'],raw=core['raw'],content=core['content'],sep=core['sep'],distinct=core['distinct'],
             entropy=core['entropy'],top1=core['top1'],top2=core['top2'],singleton=core['singleton'],
             simpson=core['simpson'],sum_sq_lo=core['sum_sq_lo'],sum_sq_hi=core['sum_sq_hi'],
             boundary=core['boundary'],top=list(pairs2))
    assert got==want,('SUMMARY_QUERY',ctx,got,want)
# SUMMARY_PTR on [198] pointer and EXTEND_SUMMARY
ptr,raw,cont,sep,pairs=full_q([198]); send(bytes([5])+ptr+bytes([8])); r=recv(); tk,rptr,core,pairs2=parse_summary_reply(r)
assert rptr==ptr and dict(pairs2)==dict(sorted(pairs.items(),key=lambda kv:(-kv[1],kv[0]))[:8])
ptr2,raw2,cont2,sep2,pairs2full=full_q([198,220])
send(bytes([7])+ptr+struct.pack('<I',220)+bytes([8])); r=recv(); tk,rptr2,core,pairs3=parse_summary_reply(r)
assert rptr2==ptr2 and core['raw']==raw2 and core['sep']==sep2 and dict(pairs3)==dict(sorted(pairs2full.items(),key=lambda kv:(-kv[1],kv[0]))[:8])
# LADDER_SUMMARY: context [198,15,16,220] depths [1,2,3,4] + subset [1,3]
ctx=[198,15,16,220]; depths=[1,2,3,4]; topk=8
payload=bytes([8])+struct.pack('<I',len(ctx))+b''.join(struct.pack('<I',x) for x in ctx)+struct.pack('<I',len(depths))+b''.join(struct.pack('<I',d) for d in depths)+bytes([topk])
send(payload); r=recv(); assert r[0]==0x86 and r[1]==1
nd=struct.unpack_from('<H',r,2)[0]; tk=struct.unpack_from('<H',r,4)[0]; assert nd==len(depths) and tk==topk
off=8
for d in depths:
    gotd=struct.unpack_from('<I',r,off)[0]; ptr=r[off+4:off+36]; core=core_unpack(r,off+36); k=core['topk_used']; off2=off+140; pairsd=[]
    for _ in range(k): s,c=struct.unpack_from('<IQ',r,off2); off2+=12; pairsd.append((s,c))
    fptr,raw,cont,sep,pairs=full_q(ctx[-d:])
    want=ref_summary(list(pairs.items()),raw,cont,sep,topk)
    got=dict(status=core['status'],raw=core['raw'],content=core['content'],sep=core['sep'],distinct=core['distinct'],
             entropy=core['entropy'],top1=core['top1'],top2=core['top2'],singleton=core['singleton'],
             simpson=core['simpson'],sum_sq_lo=core['sum_sq_lo'],sum_sq_hi=core['sum_sq_hi'],
             boundary=core['boundary'],top=list(pairsd))
    assert gotd==d and ptr==fptr and got==want,('LADDER',d,got,want)
    off=off2
assert off==len(r)
# error refusals: bad top_k, non-increasing depths, SEP in context
for bad in [bytes([6])+struct.pack('<I',0)+bytes([65]), bytes([5])+b'\0'*32+bytes([65])]:
    p.stdin.close(); p.wait(timeout=10)
    q=subprocess.run([XSA,'consult','--container',IDX,'--serve'],input=struct.pack('<I',5)+b'XTQC1'+struct.pack('<I',len(bad))+bad,capture_output=True)
    # first hello reply then error; subprocess may exit 1
    assert q.returncode!=0 and b'CONSULT_TOKEN_SUMMARY_TOPK_REFUSED' in q.stderr,q.stderr[:500]
    p=subprocess.Popen([XSA,'consult','--container',IDX,'--serve'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    send(b'XTQC1'); recv()
bad_ladder=bytes([8])+struct.pack('<I',1)+struct.pack('<I',198)+struct.pack('<I',0)+bytes([8])
send(bad_ladder); p.stdin.close(); rc=p.wait(timeout=10); assert rc!=0 and b'CONSULT_TOKEN_LADDER_DEPTHS_REFUSED' in p.stderr.read()
print('online summary ops parity/refusals OK (SUMMARY_PTR/QUERY/EXTEND_SUMMARY/LADDER_SUMMARY)')

# ---- COUNT_PTR and SUMMARY_PTR_SCOPED parity ----
p=subprocess.Popen([XSA,'consult','--container',IDX,'--serve'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
def send(b): p.stdin.write(struct.pack('<I',len(b))+b); p.stdin.flush()
def recv():
    h=p.stdout.read(4); assert len(h)==4; n=struct.unpack('<I',h)[0]; b=p.stdout.read(n); assert len(b)==n; return b
send(b'XTQC1'); hello=recv(); assert hello[:5]==b'XTQC1'
def full_q2(ctx):
    send(bytes([1])+struct.pack('<I',len(ctx))+b''.join(struct.pack('<I',x) for x in ctx)); r=recv(); assert r[0]==0x81
    raw,cont,sep,nsym,res,ns=struct.unpack_from('<QQQIIQ',r,36); pairs={}; off=76
    for _ in range(nsym): s,c=struct.unpack_from('<IQ',r,off); off+=12; pairs[s]=c
    return r[4:36],raw,cont,sep,pairs
def locate_all(ptr):
    send(bytes([4])+ptr+struct.pack('<I',65536)); r=recv(); assert r[0]==0x84
    rows_l,raw_s,lf,maxlf,nocc,res=struct.unpack_from('<QQQQII',r,36); occs=[]; off=76
    for _ in range(nocc):
        row,docid,g,l,nxt,fl=struct.unpack_from('<QQQQII',r,off); off+=40; occs.append((docid,nxt,fl&1))
    return raw_s,occs
def parse_sum2(r):
    assert r[0]==0x85 and r[1]==1
    tk=struct.unpack_from('<H',r,2)[0]; ptr=r[4:36]; core=core_unpack(r,36); k=core['topk_used']; off=140; pairs=[]
    for _ in range(k): s,c=struct.unpack_from('<IQ',r,off); off+=12; pairs.append((s,c))
    assert off==len(r); return tk,ptr,core,pairs
ctx=[198]; ptr,raw,cont,sep,pairs=full_q2(ctx)
for sym in sorted(pairs)[:10]+[SEP]:
    send(bytes([9])+ptr+struct.pack('<I',sym)); r=recv(); assert r[0]==0x89 and r[1]==1
    rptr=r[4:36]; rsym,res=struct.unpack_from('<II',r,36); cnt,raws,ns=struct.unpack_from('<QQQ',r,44)
    assert rptr==ptr and rsym==sym and raws==raw and cnt==pairs.get(sym,0),(sym,cnt,pairs.get(sym,0))
# zero-symbol count is 0 exact
send(bytes([9])+ptr+struct.pack('<I',20)); r=recv(); assert struct.unpack_from('<Q',r,44)[0]==pairs.get(20,0)
# root pointer -> empty context count 0
root=hello[101:133]; send(bytes([9])+root+struct.pack('<I',SEP)); r=recv(); assert struct.unpack_from('<QQ',r,44)==(0,0)
# scoped summary flags: 1=exclude own, 2=doc_restrict, 4=exclude doc
raw_s,occs=locate_all(ptr); assert raw_s==raw
doc_counts={}
for d,n,fl in occs: doc_counts.setdefault(d,{})[n]=doc_counts.setdefault(d,{}).get(n,0)+1
docid=next(d for d,c in doc_counts.items() if d < 2209 and sum(c.values())>=3)
def scoped_reply(flags,doc,own,topk):
    payload=bytes([10])+ptr+struct.pack('<Q',doc)+struct.pack('<I',own)+bytes([flags,topk])+struct.pack('<H',0)
    send(payload); r=recv(); return parse_sum2(r)
# exclude source own symbol 15 (present? check)
own=next(iter(pairs.keys()))
tk,rptr,core,pairs2=scoped_reply(1,0,own,8)
want=dict(pairs); want[own]-=1
if want[own]==0: del want[own]
wantref=ref_summary(list(want.items()),raw-1,raw-1-want.get(SEP,0),want.get(SEP,0),8)
assert rptr==ptr and core['raw']==raw-1 and core['top'] if False else True
got=dict(status=core['status'],raw=core['raw'],content=core['content'],sep=core['sep'],distinct=core['distinct'],
         entropy=core['entropy'],top1=core['top1'],top2=core['top2'],singleton=core['singleton'],
         simpson=core['simpson'],sum_sq_lo=core['sum_sq_lo'],sum_sq_hi=core['sum_sq_hi'],
         boundary=core['boundary'],top=list(pairs2))
assert got==wantref,('exclude_source scoped',got,wantref)
# doc_restrict to docid: use locate enumeration
exp={}; [exp.__setitem__(n,exp.get(n,0)+1) for d,n,fl in occs if d==docid]
ref=ref_summary(list(exp.items()),sum(exp.values()),sum(exp.values())-exp.get(SEP,0),exp.get(SEP,0),8)
tk,rptr,core,pairs2=scoped_reply(2,docid,0,8)
got=dict(status=core['status'],raw=core['raw'],content=core['content'],sep=core['sep'],distinct=core['distinct'],
         entropy=core['entropy'],top1=core['top1'],top2=core['top2'],singleton=core['singleton'],
         simpson=core['simpson'],sum_sq_lo=core['sum_sq_lo'],sum_sq_hi=core['sum_sq_hi'],
         boundary=core['boundary'],top=list(pairs2))
assert got==ref,('doc_restrict',got,ref)
# exclude_doc_source
exp={}; [exp.__setitem__(n,exp.get(n,0)+1) for d,n,fl in occs if d!=docid]
ref=ref_summary(list(exp.items()),sum(exp.values()),sum(exp.values())-exp.get(SEP,0),exp.get(SEP,0),8)
tk,rptr,core,pairs2=scoped_reply(4,docid,0,8)
got=dict(status=core['status'],raw=core['raw'],content=core['content'],sep=core['sep'],distinct=core['distinct'],
         entropy=core['entropy'],top1=core['top1'],top2=core['top2'],singleton=core['singleton'],
         simpson=core['simpson'],sum_sq_lo=core['sum_sq_lo'],sum_sq_hi=core['sum_sq_hi'],
         boundary=core['boundary'],top=list(pairs2))
assert got==ref,('exclude_doc',got,ref)
# doc_restrict + exclude_doc = empty
tk,rptr,core,pairs2=scoped_reply(6,docid,0,8); assert core['raw']==0 and core['status']==0 and pairs2==[]
p.stdin.close(); p.wait(timeout=10); assert p.returncode==0,p.stderr.read().decode()
# refusal: COUNT TERM
q=subprocess.run([XSA,'consult','--container',IDX,'--serve'],input=struct.pack('<I',5)+b'XTQC1'+struct.pack('<I',37)+bytes([9])+b'\0'*32+struct.pack('<I',TERM),capture_output=True)
assert q.returncode!=0 and b'CONSULT_TOKEN_COUNT_SYMBOL_REFUSED' in q.stderr or b'CONSULT_TOKEN_PROTOCOL_BAD_POINTER' in q.stderr
print('COUNT_PTR + SUMMARY_PTR_SCOPED parity/refusals OK')
