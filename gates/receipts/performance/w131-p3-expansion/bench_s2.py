#!/usr/bin/env python3
import hashlib, os, shutil, struct, subprocess, sys, time
from pathlib import Path

def sha(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for c in iter(lambda:f.read(1<<20), b''): h.update(c)
    return h.hexdigest()

def run(cmd, log):
    t=time.time(); p=subprocess.run(list(map(str,cmd)),capture_output=True)
    log.append((cmd, time.time()-t, p.returncode))
    if p.returncode!=0:
        print(p.stderr.decode()[-3000:]); raise SystemExit(1)
    return p.stderr.decode()

def census(path):
    b=Path(path).read_bytes()
    n,m,k,owned,maxid=struct.unpack('<5Q', b)
    return n,m,k,owned,maxid

def main():
    tools=Path(sys.argv[1]); q=Path(sys.argv[2]); work=Path(sys.argv[3]); workers=int(sys.argv[4])
    if work.exists(): shutil.rmtree(work)
    work.mkdir(parents=True)
    cap=34359738368
    logs=[]; levels=[]
    cur=q
    for level in range(1,20):
        d=work/f'l{level}'; d.mkdir()
        log=run([tools/'pfp_parse','ids',cur,d,workers,cap,cap], logs)
        levels.append((d,log))
        n,m,k,owned,maxid=census(d/'census')
        print(f'P{level}: n={n} m={m} k={k} owned={owned}')
        if m==1: break
        cur=d/'parse.u64'
    # seed inverse for leaf
    leaf=levels[-1][0]
    hdr=b'XSCINV01'+struct.pack('<QQ',1,1)
    hdr+=b'\0'*(64-len(hdr))
    (leaf/'inverse').write_bytes(hdr+b'\x01')
    for i in range(len(levels)-2,-1,-1):
        lower=levels[i][0]/'parse.u64'; child=levels[i+1][0]; out=levels[i][0]/'inverse'
        cn,cm,ck,owned,maxid=census(child/'census')
        inv_w=4 if cn-1<=0xffffffff else 8
        lift_cap=max(1<<31, owned*16+64+cn*inv_w)
        if lift_cap>34359738368: lift_cap=34359738368
        log=run([tools/'pfp_lift',lower,child,out,workers,1<<31,lift_cap], logs)
        levels[i]=(levels[i][0], log)
    for d,log in levels:
        for name in ('parse.u64','typemeta','census','inverse'):
            p=d/name
            if p.exists(): print(name, d.name, sha(p), p.stat().st_size)
    for cmd,dt,rc in logs:
        print('TIME %.3f %s' % (dt, ' '.join(Path(str(x)).name for x in cmd)))
    # print key timing lines
    for d,log in levels:
        for line in log.splitlines():
            if line.startswith(('PFP_ID_PARSE','PFP_GATHER','PFP_LIFT_TIME','PFP_LIFT lower','PFP_LIFT_BUCKETS')):
                print(d.name, line)

if __name__=='__main__': main()
