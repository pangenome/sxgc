#!/usr/bin/env python3
"""Through the actual xsa binary on CPU 32, client on 33. Use the pilot fixture.
Usage: protocol_gate.py PATH/TO/xsa PILOT_FIXTURE_DIR NEW_OUTPUT_DIR
"""
import csv
import hashlib
import math
from pathlib import Path
import random
from statistics import median
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'xsa/tests'))
from serve_session import Pipe, append, decode, query, step, truth

binary, fixture, out = [Path(x).resolve() for x in sys.argv[1:]]
out.mkdir()
text = (fixture/'session.bin').read_bytes()
assert hashlib.sha256(text).hexdigest() == '5a83937fa146b15d75136b063cb62e722cffe1043365f4c6670dd89f71c38a8c'
base = 2_500_000

def terms(path):
    for line in (fixture/path).read_text().splitlines():
        pos, n = map(int, line.split())
        yield pos, text[pos:pos+n]

def quantiles(vals):
    return median(vals), sorted(vals)[math.ceil(.99*len(vals))-1], max(vals)

facts = list(terms('facts.txt'))
completion = {p+len(q): (p,q) for p,q in facts}
sweep = [q for _,q in terms('sweep.txt')]
assert len(completion) == 2048 and len(sweep) == 160
cmd = ['taskset','-c','32',str(binary),'branches','--session','--serve','--cross-doc']
pipe = Pipe(cmd, text[:base])
latency, pending, pure_append = [], [], []
for end in range(base+4, len(text)+1, 4):
    t = (end-base)//4
    ops = [append(text[end-4:end])]
    new = completion.get(end)
    if new:
        pos, q = new
        ops.insert(0, query(q))
        pending.append((t, pos, q))
    ops += [query(q) for _, _, q in pending]
    start = perf_counter_ns()
    answers = pipe.apply(*ops)
    elapsed = (perf_counter_ns()-start)/1000
    if len(ops)==1:
        pure_append.append(elapsed)
    if new:
        visible, c, positions = answers.pop(0)
        assert pos not in positions and c <= 12
        assert end-4-32 <= visible <= end-4 and (visible,c,positions) == truth(text,visible,q,12)
    waiting = []
    for (completed, pos, q), a in zip(pending, answers, strict=True):
        visible, count, positions = a
        assert end-32 <= visible <= end
        assert a == truth(text,visible,q,12) and count <= 12
        if pos in positions:
            latency.append((completed,t-completed,pos,visible))
        else:
            assert t-completed < 8, (t, pos, a)
            waiting.append((completed,pos,q))
    pending = waiting
assert len(latency)==len(facts) and not pending
with (out/'freshness.csv').open('w') as f:
    w=csv.writer(f); w.writerow(['completed_token','first_visible_delay_tokens','start','visible_bytes']); w.writerows(latency)
print('full protocol 4 B/token appends:', (len(text)-base)//4, 'append-only RTT+decode us p50/p99/max',quantiles(pure_append))
print('new absolute starts:',len(latency),'completion-to-first-visible tokens p50/p99/max',quantiles([l[1] for l in latency]))
# Explicit base/growth and 4 B seams. Independent truth for every response.
for cut in [base, base+4]:
    for n in range(8,33):
        for start in range(cut+1-n,cut):
            q = text[start:start+n]
            assert pipe.apply(query(q))[0] == truth(text,len(text),q,12)

# Same term/order schedule as the pilot; additionally batch each 8-term question
# into ONE STEP. Single-query RTT includes request construction, excludes decode.
rng = random.Random(491)
solo = sweep*8
rng.shuffle(solo)
groups = [('full12',[q]) for q in solo]
unique = list(dict.fromkeys(q for _,q in facts))
groups += [('question',rng.sample(unique,8)) for _ in range(128)]
groups += [('saturated',rng.sample([q for q in sweep if len(q)==32],8)) for _ in range(128)]
records = []
for kind, qs in groups:
    for batch in ([False,True] if len(qs)>1 else [False]):
        t0 = perf_counter_ns(); replies = []
        for g in ([qs] if batch else [[q] for q in qs]):
            start = perf_counter_ns()
            raw = pipe.call(step(len(text), [query(q) for q in g]))
            rx = perf_counter_ns()
            committed, answers = decode(raw)
            assert committed == len(text) and len(answers)==len(g)
            replies.extend((q,(rx-start)/1000,a) for q,a in zip(g,answers))
        group_us = (perf_counter_ns()-t0)/1000
        records.append((kind,batch,group_us,replies))
# Also price the mixed operation itself: a four-byte token and the same
# typical eight queries, one reply, immediately after the frozen sweep.
# NUL is a literal; none of the selected content phrases contain it.
stream = bytearray(text)
mixed = []
for kind, qs in groups:
    if kind != 'question':
        continue
    t0 = perf_counter_ns()
    answers = pipe.apply(append(b'\0'*4), *(query(q) for q in qs))
    us = (perf_counter_ns()-t0)/1000
    stream.extend(b'\0'*4)
    for q,a in zip(qs,answers,strict=True):
        assert a == truth(stream,len(stream),q,12)
    mixed.append((pipe.committed,us,sum(len(a[2]) for a in answers)))
with (out/'mixed.csv').open('w') as f:
    w=csv.writer(f); w.writerow(['committed','append_plus_question_us','positions']); w.writerows(mixed)
print('4 B APPEND + 8 typical QUERYs, one STEP through decode us p50/p99/max:',
      quantiles([us for _,us,_ in mixed]), 'n=',len(mixed))
print(pipe.close().decode().strip())
# Never scan the source inside either timing interval. Retain per-reply bytes,
# positions and elapsed times so the reduction and truth can be checked separately.
expected = {q:truth(text,len(text),q,12) for q in set(solo+unique)}
with (out/'queries.csv').open('w') as f:
    w=csv.writer(f); w.writerow('group kind batched question_us frame_us term_hex visible count positions'.split())
    for i,(kind,batch,us,replies) in enumerate(records):
        got = 0
        for q,rtt,a in replies:
            assert a == expected[q], (q,a,expected[q])
            assert kind=='question' or len(a[2])==12
            got += len(a[2]); w.writerow([i,kind,int(batch),round(us,3),round(rtt,3),q.hex(),a[0],a[1],' '.join(map(str,a[2]))])
        assert got<=96
for n in (8,16,20,28,32):
    vals = [rtt for kind,_,_,r in records if kind=='full12' for q,rtt,_ in r if len(q)==n]
    times = quantiles(vals)
    print(f'full12 {n} B n={len(vals)} RTT us p50/p99/max: {times}')
    assert times[0]<500
for kind in ('question','saturated'):
    for batch in (False,True):
        groups=[(us,sum(len(a[2]) for _,_,a in r)) for k,b,us,r in records if (k,b)==(kind,batch)]
        print(f'{kind} batched={batch} n={len(groups)} through decode us p50/p99/max:',
              quantiles([us for us,_ in groups]),'offsets min/max',min(n for _,n in groups),max(n for _,n in groups))
print('PASS grown-session full-count, ordered absolute starts, freshness and 0.5 ms median gate')
