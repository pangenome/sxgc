#!/usr/bin/env python3
"""Token consult batch + online XTQC1 parity test on a fresh A3 XSTK3 fixture.
Usage: consult_token.py [XSA] [A3_XSTK3]

XSTK3 stores no SEP/TERM symbols: virtual SEP 100278 is synthesized from the
DocumentTable and TERM 100279 is retired (the XTQC1 HELLO terminator slot is a
frozen marker only; stored separator/terminator counts derive zero). Semantic
parity is against the same A3 content/document table.
"""
import json,os,struct,subprocess,sys
XSA=sys.argv[1] if len(sys.argv)>1 else '/home/erikg/sxgc/xsa/target/release/xsa'
IDX=sys.argv[2] if len(sys.argv)>2 else '/mnt/nvme2n1/erikg/w11-main-validate/a3/a3.xstk3'
DIR=os.environ.get('CONSULT_TOKEN_TEST_DIR','/mnt/nvme2n1/erikg/w131-consult-test')
os.makedirs(DIR,exist_ok=True)
SEP=100278; TERM=100279
def run(cmd):
    r=subprocess.run(cmd,capture_output=True,text=True)
    if r.returncode!=0:
        print('CMD FAIL',cmd,r.returncode,r.stderr[:2000]); sys.exit(1)
    return r
def tv(pattern):
    p=f'{DIR}/one.ids'; open(p,'w').write(' '.join(map(str,pattern))+'\n')
    return json.loads(run([XSA,'token-view','--token-index',IDX,'--patterns',p,'--op','next-token','--exact-budget','0','-j','1']).stdout.splitlines()[0])
def parse_rows(path):
    data=open(path,'rb').read(); assert data[:8]==b'XSACONS1'; ver,res=struct.unpack_from('<II',data,8); assert (ver,res)==(5,100280)
    out=[]; off=16
    while off<len(data):
        nsym,ctxlen,flags,doc,offp,width,eof=struct.unpack_from('<IHHQQQQ',data,off); off+=40
        pairs=[]
        for _ in range(nsym):
            sym,cnt=struct.unpack_from('<IQ',data,off); off+=12; pairs.append((sym,cnt))
        docid,base,depth=struct.unpack_from('<QQQ',data,off); off+=24
        out.append(dict(nsym=nsym,ctxlen=ctxlen,flags=flags,doc=doc,off=offp,width=width,eof=eof,pairs=pairs,docid=docid,base=base,depth=depth))
    assert off==len(data); return out
wins=[{'doc':0,'start':0,'prefix':[198],'tokens':[SEP]},{'doc':0,'start':0,'prefix':[534],'tokens':[SEP]},
      {'doc':1,'start':0,'prefix':[14],'tokens':[15,SEP]},{'doc':0,'start':0,'prefix':[198],'tokens':[15]}]
wf=f'{DIR}/wins.jsonl'; open(wf,'w').write(''.join(json.dumps(w)+'\n' for w in wins))
of=f'{DIR}/rows.bin'
for x in (of,of+'.journal'):
    if os.path.exists(x): os.unlink(x)
run([XSA,'consult','--container',IDX,'--windows',wf,'--output',of,'--left','1024'])
rows=parse_rows(of); assert len(rows)==5
t=tv([198]); assert rows[0]['width']==t['raw_support'] and rows[0]['eof']==t['sep_count'] and dict(rows[0]['pairs'])=={int(k):v for k,v in t['next_symbol_histogram'].items()} and dict(rows[0]['pairs'])[SEP]==101
t=tv([534]); assert rows[1]['width']==1 and rows[1]['eof']==1 and rows[1]['pairs']==[(SEP,1)]
t=tv([14]); assert rows[2]['width']==t['raw_support'] and dict(rows[2]['pairs'])=={int(k):v for k,v in t['next_symbol_histogram'].items()}
t=tv([14,15]); assert rows[3]['width']==t['raw_support'] and rows[3]['eof']==t['sep_count'] and dict(rows[3]['pairs'])=={int(k):v for k,v in t['next_symbol_histogram'].items()}
t=tv([198]); assert rows[4]['width']==t['raw_support'] and dict(rows[4]['pairs'])=={int(k):v for k,v in t['next_symbol_histogram'].items()}
# exclusions + left truncation
wins2=[{'doc':0,'start':0,'prefix':[198],'tokens':[15]},{'doc':0,'start':0,'left':1,'prefix':[14],'tokens':[15,16]}]
wf2=f'{DIR}/wins2.jsonl'; open(wf2,'w').write(''.join(json.dumps(w)+'\n' for w in wins2)); of2=f'{DIR}/rows2.bin'
for x in (of2,of2+'.journal'):
    if os.path.exists(x): os.unlink(x)
run([XSA,'consult','--container',IDX,'--windows',wf2,'--output',of2,'--left','1024','--exclude-source'])
r2=parse_rows(of2); t=tv([198]); want={int(k):v for k,v in t['next_symbol_histogram'].items()}; want[15]-=1
if want[15]==0: del want[15]
assert dict(r2[0]['pairs'])==want and r2[0]['width']==t['raw_support']-1 and r2[0]['flags']&4==4
t14=tv([14]); t15=tv([15]); assert dict(r2[1]['pairs'])=={int(k):v for k,v in t14['next_symbol_histogram'].items()} and r2[1]['flags']&2==0
assert dict(r2[2]['pairs'])=={int(k):v for k,v in t15['next_symbol_histogram'].items()} and r2[2]['flags']&2==2
# online protocol
p=subprocess.Popen([XSA,'consult','--container',IDX,'--serve'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
def send(b): p.stdin.write(struct.pack('<I',len(b))+b); p.stdin.flush()
def recv():
    h=p.stdout.read(4); assert len(h)==4; n=struct.unpack('<I',h)[0]; b=p.stdout.read(n); assert len(b)==n; return b
send(b'XTQC1'); hello=recv(); assert hello[:5]==b'XTQC1'
alphabet,vocab,sep,term,docs,tokens,symbols,nsep,nterm=struct.unpack_from('<IIIIQQQQQ',hello,5); assert (alphabet,vocab,sep,term)==(100280,100278,100278,100279); assert (nsep,nterm)==(0,0)
maxd,maxl=struct.unpack_from('<II',hello,61+32); root=hello[61+40:61+72]
def q(ctx):
    send(bytes([1])+struct.pack('<I',len(ctx))+b''.join(struct.pack('<I',x) for x in ctx)); r=recv(); assert r[0]==0x81
    st=r[1]; ptr=r[4:36]; raw,cont,sepc,nsym,res,ns=struct.unpack_from('<QQQIIQ',r,36); pairs={}; off=76
    for _ in range(nsym):
        s,c=struct.unpack_from('<IQ',r,off); off+=12; pairs[s]=c
    assert off==len(r); return st,ptr,raw,cont,sepc,pairs,ns
st,p198,raw,cont,sepc,pairs,ns=q([198]); t=tv([198]); assert raw==t['raw_support'] and sepc==t['sep_count'] and pairs=={int(k):v for k,v in t['next_symbol_histogram'].items()}
send(bytes([2])+p198+struct.pack('<I',220)); r=recv(); assert r[0]==0x81
ptr2=r[4:36]; raw2,cont2,sep2,nsym2,_,_=struct.unpack_from('<QQQIIQ',r,36); pairs2={}; off=76
for _ in range(nsym2):
    s,c=struct.unpack_from('<IQ',r,off); off+=12; pairs2[s]=c
t2=tv([198,220]); assert raw2==t2['raw_support'] and sep2==t2['sep_count'] and pairs2=={int(k):v for k,v in t2['next_symbol_histogram'].items()}
send(bytes([3])+ptr2); r=recv(); assert r[0]==0x81 and r[4:36]==ptr2
st,p534,raw,cont,sepc,pairs,ns=q([534]); assert raw==1 and sepc==1 and pairs=={SEP:1}
send(bytes([4])+p534+struct.pack('<I',16)); r=recv(); assert r[0]==0x84
rows_l,raw_s,lf,maxlf,nocc,res=struct.unpack_from('<QQQQII',r,36); assert (rows_l,raw_s,nocc)==(1,1,1)
row,docid,g,l,nxt,fl=struct.unpack_from('<QQQQII',r,76); assert nxt==SEP and fl&1==1 and nxt!=TERM
p.stdin.close(); p.wait(timeout=10); assert p.returncode==0,p.stderr.read().decode()
print('consult_token: batch parity, SEP/no-TERM, exclude-source, truncation, online QUERY/EXTEND/BRANCH/LOCATE passed')
