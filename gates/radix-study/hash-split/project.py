"""Print conditional projections from the completed joined cold run (decimal units)."""
import math
import re
from pathlib import Path

L = Path(__file__).parent / 'logs'
text = (L / 'full64-cold.log').read_text()
phase = {name: float(s) for name, s in re.findall(r'^phase=(\w+) sec=([.\d]+)', text, re.M)}
m, k = map(int, re.search(r'^records=(\d+) types=(\d+)', text, re.M).groups())
M, RAW = 40_250_000_000, 1_310_000_000_000


def masses(stage, width):
    rows = [[int(v) for v in x] for x in re.findall(
        rf'^tree={stage} depth=(\d+) census=(\d+) shuffle=(\d+) leaf=(\d+)', text, re.M)]
    assert len(rows) == 15
    print(stage, 'shuffle_GB_by_depth:', *(f'{p*width/1e9:.5f}' for d,c,p,l in rows))
    return [sum(row[i] * width for row in rows) for i in range(1,4)]


a = masses('A', 16)
b = masses('B_radix_equivalent', 24)
print('phase logical principal streams, study GB and Pile TB (4G / 8G types)')
# Logical populations or named streams, not exact DRAM/cache-line/device traffic.
fields = dict(re.findall(r'(\w+)=(\d+)', text))
verify = int(fields['discovery_operand_bytes'])
prefix = int(fields['prefix_bytes'])
tails = int(fields['tail_operand_bytes'])
ledger = [
    ('trigger raw read',lambda n,m,k:n), ('cut writes',lambda n,m,k:8*m),
    ('hash word bytes read',lambda n,m,k:n+8*(m-1)), ('hash staging writes',lambda n,m,k:16*m),
    ('A root reads or writes (each)',lambda n,m,k:16*m),
    ('A census eligible',lambda n,M,K:a[0]*M/m), ('A shuffle eligible',lambda n,M,K:a[1]*M/m),
    ('discover A read',lambda n,m,k:16*m), ('verify operand bounds',lambda n,M,K:verify*(M-K)/(m-k)),
    ('prefix gather useful bytes',lambda n,M,K:prefix*K/k), ('distinct view writes',lambda n,m,k:40*k),
    ('lex stage writes',lambda n,m,k:24*k), ('B root reads or writes (each)',lambda n,m,k:24*k),
    ('B census eligible',lambda n,M,K:b[0]*K/k), ('B shuffle eligible',lambda n,M,K:b[1]*K/k),
    ('B tail operand bounds',lambda n,M,K:tails*K/k),
    ('span lex scans (two)',lambda n,m,k:48*k), ('view id+offset writes',lambda n,m,k:16*k),
    ('ref writes',lambda n,m,k:24*k), ('merge view extents',lambda n,m,k:40*k),
    ('merge A read',lambda n,m,k:16*m), ('merge start offsets',lambda n,m,k:8*(m-1)),
    ('merge tape+lists writes',lambda n,m,k:16*m), ('emit reads or writes (each)',lambda n,m,k:16*m+24*k),
]
for name,f in ledger:
    print(f'{name:<32} {f(10**10,m,k)/1e9:8.4f} {f(RAW,M,4e9)/1e12:8.4f} {f(RAW,M,8e9)/1e12:8.4f}')
print('cold joined wall, conditional local-rate hours:')
for K in [4e9,8e9]:
    ratios = {'raw':RAW/1e10,'word':(RAW+8*(M-1))/(1e10+8*(m-1)), 'N':M/m,'K':K/k,
              'output':(16*M+24*K)/(16*m+24*k),'once':1}
    components=[('trigger_scan','raw'),('hash_gather','word'),('A_root','N'),('A_publish_sync','N'),
                ('cold_A_radix_sync','N'),('launcher_return','once'),('discover_exact_types','N'),
                ('B_root','K'),('B_prefix','K'),('B_exact_tails','K'),('C_lexical_spans','K'),
                ('C_merge','N'),('C_emit_sync','output')]
    phase['launcher_return']=phase['A_bounded_unit_return']-phase['cold_A_radix_sync']
    seconds=hours=0
    for name,r in components:
        t=phase[name];h=t*ratios[r]/3600;hours+=h;seconds+=t
        print(f'K={K/1e9:g}G {name:<23} {r:>6} {t:9.4f} {h:.4f} h')
    print(f'total {seconds:.4f} s -> {hours:.4f} h (not a 60 GiB forecast)')
print('hash incidence iid model; k, expected pairs, entangled type %, excess type %, expected hash64 pairs')
for K in [k,10**9,4*10**9,8*10**9]:
    H=2**32
    print(K, K*(K-1)/(2*H), -100*math.expm1((K-1)*math.log1p(-1/H)),
          100*(1+H*math.expm1(K*math.log1p(-1/H))/K), K*(K-1)/2**65)
