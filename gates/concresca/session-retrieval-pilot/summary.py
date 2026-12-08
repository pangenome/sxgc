"""Reduce checked individual samples. All latency columns are microseconds."""
import csv
import gzip
import math
from pathlib import Path
import statistics as st
import sys

root = Path(sys.argv[1])


def rows(name):
    with gzip.open(root / (name+'.csv.gz'), 'rt') as f:
        return list(csv.DictReader(f))


def stats(label, a):
    a = sorted(a)
    print(f'{label}: n={len(a)} mean={st.mean(a):.3f} p50={st.median(a):.3f} '
          f'p99={a[math.ceil(.99*len(a))-1]:.3f} min={a[0]:.3f} max={a[-1]:.3f}')


steps, queries = rows('steps'), rows('queries')
assert len(steps) == 16384
for col in ('append_us', 'sidecar_us', 'frame_us', 'term_us'):
    stats(col, [float(x[col]) for x in steps if float(x[col])>0])
stats('split_tokens_append_us', [float(x['append_us']) for x in steps if int(x['splits'])])
stats('merge_tokens_append_us', [float(x['append_us']) for x in steps if int(x['merges'])])
stats('aged_query_age_tokens', [int(x['age_tokens']) for x in steps if int(x['age_tokens'])>=0])
for k in (8, 16, 20, 28, 32):
    q = [x for x in queries if x['kind']=='full12' and int(x['k'])==k]
    assert len(q)==256 and all(int(x['got'])==12 for x in q)
    stats(f'full12_{k}B_us', [float(x['us']) for x in q])
pipe = rows('pipe')
for k in (8, 16, 20, 28, 32):
    q = [x for x in pipe if x['kind']=='full12' and int(x['k'])==k]
    assert len(q)==256 and all(int(x['got'])==12 for x in q)
    stats(f'pipe_full12_{k}B_rtt_us', [float(x['rtt_us']) for x in q])
pq = rows('pipe-questions')
for kind in ('question', 'saturated'):
    cases = [x for x in pq if x['kind']==kind]
    assert len(cases)==128 and (kind=='question' or all(int(x['positions'])==96 for x in cases))
    stats('pipe_'+kind+'_us', [float(x['us']) for x in cases])
    stats('pipe_'+kind+'_positions', [int(x['positions']) for x in cases])
q = [x for x in queries if x['kind']=='aged']
stats('aged_positions', [int(x['got']) for x in q])
stats('aged_term_bytes', [int(x['k']) for x in q])
qs = rows('questions')
stats('eight_query_us', [float(x['us']) for x in qs])
stats('eight_query_positions', [int(x['positions']) for x in qs])
fresh = rows('fresh')
assert len(fresh)==2048
stats('visibility_tokens', [int(x['latency_tokens']) for x in fresh])
dense = rows('dense')
for col in ('append_us', 'walk_us', 'hist_us', 'pack_us', 'local_us', 'target', 'side'):
    stats('dense256_'+col, [float(x[col]) for x in dense])
print('dense256_fraction_walk_total:', sum(float(x['walk_us']) for x in dense)/sum(float(x['local_us']) for x in dense))
print('append_with_sidecar_over_40us:', sum(float(x['append_us'])>40 for x in steps))
print('counts_by_role:', {k:sum(x['kind']==k for x in queries) for k in sorted({x['kind'] for x in queries})})
