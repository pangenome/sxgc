"""Offline receipt check. No bank or runtime checkout is required."""
from pathlib import Path
import re

L=Path(__file__).parent/'logs'
def log(name): return (L/name).read_text()
def number(s,key): return int(re.search(r'(?<!\w)'+key+r'=(\d+)',s)[1])
journal=log('oracle.log').splitlines()[1].split('\t')[4].split(';')
for label in ['full64-race','full64','full32','full64-cold','full64-confirm']:
    text=log(label+'.log'); sha=log(label+'.sha256'); cmp=log(label+'.cmp')
    for f in journal[:2]:
        digest,size,path=f.split('|'); assert f'{digest} {Path(path).name} {size}' in sha
    assert 'banked tape + lexical refs and complete postings: PASS' in sha
    assert all(f'cmp fused/{f} {label}/{f}: PASS' in cmp for f in ['parse.u64','phrases.ref','lists'])
    assert 'permitted_cpus=16 memory_max=55834574848' in text and 'all_postings_checked=1' in text and 'Exit status: 0' in text
    m,k=number(text,'records'),number(text,'types');assert (m,k)==(318164488,234472723)
    assert number(text,'prefix_tied_types')==113435552 and number(text,'prefix_tied_rows')==134245685
    curves=re.findall(r'^tree=(\w+) depth=(\d+) census=(\d+) shuffle=(\d+) leaf=(\d+)',text,re.M)
    assert len(curves)==30 and all(int(c)>=int(s) for _,d,c,s,l in curves)
    if label=='full32':
        assert number(text,'cell_bytes')==12 and number(text,'collision_pairs')==6395524
        assert number(text,'entangled_types')==12447979 and number(text,'merge_collision_calls')>=number(text,'collision_rows')
    else:
        assert number(text,'cell_bytes')==16 and number(text,'collision_pairs')==0 and number(text,'merge_collision_calls')==0
    if label=='full64-cold':
        assert 'cold_memory_max=503316480 cold_swap_max=0' in text
        assert number(text,'resident')<=1+number(text,'pages')//100
        assert 'cold_cgroup_removed=' in text and 'parent_cgroup_removed=' in text
    if label=='full64-confirm':
        entries=re.findall(r'^contestant=(thin|ips4o|fastga) sec=([\d.]+) sum=(\d+) xor=(\d+)',text,re.M)
        assert len(entries)==3 and len(set((s,x) for _,_,s,x in entries))==1
        assert 'winner='+min(entries,key=lambda e:float(e[1]))[0] in text
assert 'forced same hash, same 16-byte prefix, lexical order opposite rank: PASS' in log('smoke-wide.log')
assert 'cold_A_sorted_and_ordinal_permutation=1' in log('cold-A.log')
assert 'memory_max=83886080' in log('cold-A.log') and 'tail_spill_bytes=0' in log('fused-fit.log')
assert len(log('fused-fit.cmp').splitlines())==3
native=log('fused-native.cmp'); checks=log('final-sha256.log'); raw_digest=log('oracle.log').splitlines()[1].split('\t')[3].split('|')[0]
assert f'{raw_digest}  raw' in checks and number(log('fused-native.log'),'buffer_per_shard')==524288
for f in ['parse.u64','phrases.ref','lists']:
    assert f'cmp fused-native/{f} golden-derived/{f}: PASS' in native
    assert all(f'cmp {label}/{f} fused-native/{f}: PASS' in native for label in ['full64','full64-cold'])
for field in journal[:2]:
    digest,size,path=field.split('|');assert f'{digest}  fused-native/{Path(path).name}' in checks
print('PASS: raw identity, full64, packed32, forced collisions, 3-way lexical race, cold A handoff and all three native fused outputs')
