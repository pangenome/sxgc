#!/usr/bin/env python3
"""One stock ladder pipe request / one flushed response. Commit schedule private to child."""
import csv
import math
from pathlib import Path
import statistics as st
import struct
import subprocess as sp
import sys
import time

from oracle import BASE, TAIL, DEPTHS, request, decode, check_row


def run_cell(pilot, text, expected, out, k, mode, shortcut, initial, burst, steps, top=2):
    name = f'k{k}-{mode}-opt{shortcut}-tail{initial}-burst{burst}-n{steps}-top{top}'
    # Components and wire sizes stay in memory on the server until EOF. No
    # per-frame log write, batch, next request, or timed consumer assertion.
    cmd = ['taskset', '-c', '32', pilot, 'replay', str(initial), str(burst), str(shortcut), str(top), 'local.csv']
    ds = tuple(range(k-8,k)) if mode == 'dense' else ((k,) if mode == 'single' else DEPTHS[k])
    mask = None if mode == 'deepest' else (1 << len(ds))-1
    times = []
    with sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE) as p:
        try:
            seed = p.stderr.readline().decode().strip(); assert p.stderr.readline() == b'READY\n', seed
            for i in range(steps):
                end = BASE + initial + (i+1)*4*burst
                pos = end-k if burst else end-k-4*(steps-1-i)
                start = time.perf_counter_ns()
                wire = request(text[pos:pos+k], ds, mask)
                p.stdin.write(wire); p.stdin.flush()
                size, = struct.unpack('<I', p.stdout.read(4)); payload = p.stdout.read(size)
                arrival = time.perf_counter_ns()
                rid, full, rows = decode(payload)
                decoded = time.perf_counter_ns()
                assert len(payload) == size and rid == i and [row['d'] for row in rows] == list(ds)
                check_row(full)
                for j, r in enumerate(rows):
                    check_row(r)
                    assert ('branches' in r) == (mask is not None or j == len(ds)-1)
                    if burst and 'branches' in r:
                        assert r['eof'] == 1
                if ds[-1] == k:
                    assert {n:v for n,v in rows[-1].items() if n!='d'} == full
                if burst:
                    assert full['width'] == expected[k, end] and full['eof'] == 1
                times.append(((arrival-start)/1000, (decoded-start)/1000, full['width'], full['eof'], size+4))
            p.stdin.close(); assert p.wait(timeout=10) == 0, p.stderr.read()
        finally:
            if p.poll() is None:
                p.kill()
    with open('local.csv') as f:
        local = list(csv.DictReader(f)); assert len(local) == steps
    for i,(r,(rtt, decoded, width, eof, size)) in enumerate(zip(local,times)):
        assert int(r['id']) == i and int(r['wire_bytes']) == size
        out.writerow(dict(cell=name, k=k, mode=mode, opt=shortcut, initial=initial, burst=burst,
                          top=top, **r, rtt_us=f'{rtt:.3f}', decoded_us=f'{decoded:.3f}', width=width, eof=eof))
    print(f'CELL {name} {seed}; frames={steps} fresh_exact={steps if burst else "not-applicable"}', flush=True)


def summarize(path):
    import gzip
    from itertools import groupby
    with (gzip.open(path,'rt') if str(path).endswith('.gz') else open(path)) as f:
        for cell, it in groupby(csv.DictReader(f),key=lambda r:r['cell']):
            rows = list(it)
            def vals(key):
                if key=='frame_us': return [sum(float(r[x]) for x in ('walk_us','hist_us','pack_us')) for r in rows]
                return [float(r[key]) for r in rows]
            print('CELL', cell, 'count',len(rows), 'metric mean p50 p95 p99 max')
            for key in ('rtt_us','decoded_us','append_frame_us','frame_us','append_us','walk_us','hist_us','pack_us','target_calls','side_calls','wire_bytes'):
                vs=sorted(vals(key)); ps=[vs[math.ceil(p*len(vs))-1] for p in (.95,.99)]
                print(key,*(f'{n:.3f}' for n in [st.mean(vs),st.median(vs),*ps,vs[-1]]))
            k=int(rows[0]['k']); budget={64:300,256:1000,1024:5000}.get(k)
            if budget:
                print('over_us', budget, 'counts', *(f'{key}={sum(x>budget for x in vals(key))}' for key in ('frame_us','append_frame_us','rtt_us')))


def run(pilot):
    text=Path('session.bin').read_bytes()
    with open('expected.csv') as f:
        expected={(int(r['k']),int(r['end'])):int(r['width']) for r in csv.DictReader(f)}
    fields='cell k mode opt initial burst top id append_us walk_us hist_us pack_us append_frame_us target_calls side_calls wire_bytes rtt_us decoded_us width eof'.split()
    with open('steps.csv','w') as f:
        out=csv.DictWriter(f,fields); out.writeheader()
        def cell(k,mode='all',opt=2,initial=0,burst=1,n=2000,top=2):
            run_cell(pilot,text,expected,out,k,mode,opt,initial,burst,n,top); f.flush()
        for k in DEPTHS:
            # Grow the WHOLE tail. Includes the first 2,000 uninterrupted steps.
            cell(k,n=TAIL//4)
            cell(k,initial=TAIL,burst=0)   # pipe/frame alone, last 2,000 recent windows
            cell(k,opt=0)                 # two intermediate cost controls, same first 2,000 commits
            cell(k,opt=1)
            cell(k,mode='dense')           # eight near-full suffixes PLUS distinct full answer
        for k in (64,192):
            cell(k,mode='single')
            cell(k,mode='deepest')
            cell(k,burst=8,n=TAIL//32)
            cell(k,mode='deepest',burst=8,n=TAIL//32)
        cell(64,top=256)


if __name__ == '__main__':
    if sys.argv[1]=='summary': summarize(sys.argv[2])
    else: run(sys.argv[1])
