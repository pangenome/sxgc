import random,time
M64=(1<<64)-1
def trig(b):
    h=1469598103934665603
    for x in b:
        h=((h^x)*1099511628211)&M64
    return h%31==0
# choose 8-byte blocks with desired byte ranges and trigger
def find_block(lo,hi,start=None):
    for i in range(100000):
        b=bytes((start(i,j)%(hi-lo+1))+lo for j in range(8)) if start else bytes([lo+(i*7+j*13)%(hi-lo+1) for j in range(8)])
        if trig(b): return b
    raise RuntimeError
L2=find_block(128,255)
L=find_block(60,90)
M=find_block(60,90,start=lambda i,j: 61+(i*11+j*17)%30)
# ensure distinct and L/M <128
print('L2',L2,'L',L,'M',M, max(L)<128,max(M)<128)
# Y: L + 2 bytes <128; validate Y + M
Y=None
for a in range(60,90):
  for b in range(60,90):
    y=L+bytes([a,b])
    seq=y+M
    if all(not trig(seq[off:off+8]) for off in range(1,len(y))):
      Y=y;break
  if Y: break
print('Y',Y,len(Y))
# Z=M; validate Z + L2 (internal windows offsets 1..7)
seq=M+L2
assert all(not trig(seq[off:off+8]) for off in range(1,len(M))), [off for off in range(1,8) if trig(seq[off:off+8])]
print('Z=M ok')
Q=200
N=20000
blocks=[]; seen=set()
t0=time.time(); trials=0
# iterate m0,m1 combos in [128,255]
for m0 in range(128,256):
  for m1 in range(128,256):
    for m2 in range(128,256):
      p=L2+bytes([m0,m1,m2,Q])
      trials+=1
      if not all(not trig((p+L)[off:off+8]) for off in range(1,len(p))):
        continue
      assert p not in seen
      seen.add(p); blocks.append(p)
      if len(blocks)>=N: break
    if len(blocks)>=N: break
  if len(blocks)>=N: break
print('blocks',len(blocks),'trials',trials,'t',time.time()-t0)
assert len(blocks)==N
parts=[]
for p in blocks:
    parts.extend([p,Y,M])
text=b''.join(parts)
print('raw',len(text),'parts',len(parts))
starts=[];pos=0
for q in parts: starts.append(pos);pos+=len(q)
assert pos==len(text)
trigpos=[p for p in range(1,len(text)-7) if trig(text[p:p+8])]
print('starts-1',len(starts)-1,'trigpos',len(trigpos),'match',trigpos==starts[1:])
if trigpos!=starts[1:]:
    ss=set(starts[1:]);tp=set(trigpos)
    print('extra',sorted(tp-ss)[:5],'miss',sorted(ss-tp)[:5])
else:
    open('/tmp/w12/exact3_raw','wb').write(text)
    print('wrote /tmp/w12/exact3_raw')
