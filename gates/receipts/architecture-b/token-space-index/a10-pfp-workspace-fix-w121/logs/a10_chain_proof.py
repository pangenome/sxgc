import subprocess, struct, os, shutil, time, hashlib, json, threading
ROOT='/tmp/w121-proof/a10_chain_final'
QIDS='/tmp/w119-a10/run1/scratch/k1048576_direct_mode2/symbol-expansion/Q.ids'
PARSE='/tmp/w121-bin/pfp_parse'
LIFT='/tmp/w121-bin/pfp_lift'
WORKERS='16'
def sha(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for b in iter(lambda:f.read(1<<20), b''): h.update(b)
    return h.hexdigest()
def census(d):
    return struct.unpack('<QQQQQ', open(d+'/census','rb').read())
def budgets(n):
    ws=max(n*24, 1<<30)
    sc=max(n*8, 1<<32)
    return ws, sc
if os.path.exists(ROOT): shutil.rmtree(ROOT)
os.makedirs(ROOT)
qsize=os.path.getsize(QIDS)
stop=False; peak=[qsize]
def mon():
    while not stop:
        total=qsize
        for base,dirs,files in os.walk(ROOT):
            for fn in files:
                try: total+=os.path.getsize(os.path.join(base,fn))
                except FileNotFoundError: pass
        peak[0]=max(peak[0],total)
        time.sleep(0.25)
t=threading.Thread(target=mon,daemon=True); t.start()
result={'schema':'sxgc-w121-a10-pfp-chain-proof-v1','qids':{'path':QIDS,'bytes':qsize,'sha256':sha(QIDS)},'stages':[]}
try:
    l1=ROOT+'/l1'; os.makedirs(l1)
    n=struct.unpack('<QQQQ', open(QIDS,'rb').read()[8:40])[0]
    ws,sc=budgets(n)
    t0=time.time(); r=subprocess.run([PARSE,'ids',QIDS,l1,WORKERS,str(ws),str(sc)],capture_output=True,text=True)
    dt=time.time()-t0
    open(ROOT+'/P1.stderr.log','w').write(r.stderr)
    result['stages'].append({'stage':'pfp_parse P1','rc':r.returncode,'wall_s':round(dt,3),'n':n,'workspace_bytes':ws,'scratch_cap_bytes':sc,'stderr':r.stderr.strip().splitlines()})
    levels=[l1]; level=1
    while True:
        c=census(levels[-1]); result.setdefault('census',{})[f'l{level}']=list(c)
        if c[1]==1: break
        assert level<20
        nxt=f'{ROOT}/l{level+1}'; os.makedirs(nxt)
        ws,sc=budgets(c[1])
        t0=time.time(); r=subprocess.run([PARSE,'ids',levels[-1]+'/parse.u64',nxt,WORKERS,str(ws),str(sc)],capture_output=True,text=True); dt=time.time()-t0
        open(f'{ROOT}/P{level+1}.stderr.log','w').write(r.stderr)
        result['stages'].append({'stage':f'pfp_parse P{level+1}','rc':r.returncode,'wall_s':round(dt,3),'n':c[1],'workspace_bytes':ws,'scratch_cap_bytes':sc,'stderr':r.stderr.strip().splitlines()})
        if r.returncode!=0: raise SystemExit('parse failed')
        levels.append(nxt); level+=1
    leaf=levels[-1]
    h=bytearray(64); h[0:8]=b'XSCINV01'; h[8:16]=struct.pack('<Q',1); h[16:24]=struct.pack('<Q',1)
    open(leaf+'/inverse','wb').write(bytes(h)+b'\x01')
    for i in range(len(levels)-2,-1,-1):
        lower=levels[i]+'/parse.u64'; child=levels[i+1]; out=levels[i]+'/inverse'
        t0=time.time(); r=subprocess.run([LIFT,lower,child,out,WORKERS,str(1<<31),str(1<<31)],capture_output=True,text=True); dt=time.time()-t0
        open(f'{ROOT}/lift_P{i+2}_P{i+1}.stderr.log','w').write(r.stderr)
        result['stages'].append({'stage':f'pfp_lift P{i+2}->P{i+1}','rc':r.returncode,'wall_s':round(dt,3),'sort_bytes':1<<31,'free_bytes':1<<31,'stderr':r.stderr.strip().splitlines()})
        if r.returncode!=0: raise SystemExit('lift failed')
    result['l1_files']={fn:{'bytes':os.path.getsize(l1+'/'+fn),'sha256':sha(l1+'/'+fn)} for fn in sorted(os.listdir(l1))}
finally:
    stop=True; t.join(timeout=1)
    result['total_scratch_peak_bytes']=peak[0]
    result['scratch_total_limit_bytes']=32_000_000_000
    result['scratch_peak_within_cap']=peak[0] <= result['scratch_total_limit_bytes']
    open(ROOT+'/../a10_chain_proof.json','w').write(json.dumps(result,indent=1,sort_keys=True)+'\n')
print(json.dumps({k:result[k] for k in ('qids','census','l1_files','total_scratch_peak_bytes','scratch_peak_within_cap')},indent=1))
for s in result['stages']:
    print(s['stage'],'rc',s['rc'],'wall',s['wall_s'],'n',s.get('n'),'ws',s.get('workspace_bytes'),'sc',s.get('scratch_cap_bytes'))
