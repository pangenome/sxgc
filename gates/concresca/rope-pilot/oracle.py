#!/usr/bin/env python3
"""Whole wire stream differential: no production code used on the pilot side."""
import csv
import hashlib
import json
from pathlib import Path
import random
import struct
import subprocess as sp
import sys
import time

BASE = 2_500_000
TAIL = 65_536
DEPTHS = {64: (1, 2, 4, 8, 16, 32, 48, 64),
          192: (1, 4, 8, 16, 32, 64, 128, 192),
          256: (1, 4, 8, 16, 32, 64, 128, 256),
          1024: (1, 8, 16, 32, 64, 128, 512, 1024)}


def request(q, depths, mask):
    body = struct.pack('<BB', len(depths), int(mask is not None))
    body += struct.pack(f'<{len(depths)}I', *depths)
    if mask is not None:
        body += struct.pack('<Q', mask)
    body += q
    return struct.pack('<I', 0x80000000 | len(body)) + body


def decode(payload):
    rid, lo, hi, w, eof, other, nb = struct.unpack_from('<6QH', payload)
    offset = 50 + 9 * nb
    assert payload[offset:offset+1] == b'\t'
    branches = [dict(zip(('byte', 'count'), bc)) for bc in struct.iter_unpack('<BQ', payload[50:offset])]
    return rid, dict(l=lo, r=hi, width=w, eof=eof, other=other, branches=branches), json.loads(payload[offset+1:])['ladder']


def check_row(row):
    assert row['width'] == row['r'] - row['l']
    if 'branches' not in row:
        assert set(row) == {'d', 'l', 'r', 'width'}
        return
    b = row['branches']
    assert b == sorted(b, key=lambda v: (-v['count'], v['byte']))
    assert all(v['count'] > 0 for v in b)
    assert row['width'] == sum(v['count'] for v in b) + row['other'] + row['eof']


def cases(t):
    yield 'empty', b'', [0], None
    yield 'absent', b'\x00T\xff', [1, 2], None
    yield 'one-absent', b'\x00', [0, 1], 3
    yield 'valid-suffix', b'\xff' + t[-63:], [1, 4, 8, 31, 63, 64], None
    # Leading bytes must NOT change the frozen nonzero empty SA coordinate.
    yield 'in-alphabet-miss', b'Our teacherTTT', [0, 1, 2, 4, 8, 14], 63
    yield 'absent-before-miss', b'\xffOur teacherTTT', [1, 2, 14, 15], 15
    yield 'absent-within', t[-64:-32] + b'\x00' + t[-31:], [0, 1, 31, 32, 63, 64], 63
    q = bytearray(t[-1024:]); q[15] = ord('T') if q[15] != ord('T') else ord('A')
    yield 'long-supported-suffix-miss', bytes(q), (1,8,64,128,256,512,1008,1024), None
    yield 'tie-at-cut', t[644923:644923+22], [1, 4, 22], 7
    for k, ds in DEPTHS.items():
        for mask in (None, 0, 0x55, 255):
            yield 'live-end', t[-k:], ds, mask
        yield 'base-tail-cross', t[BASE-k+2:BASE+2], ds[:-1], 127
        yield 'append-cross', t[-k-1:-1], ds, 255
        yield 'shared', t[12:12+k], ds, 255
    rng = random.Random(1281)
    for i in range(64):
        k = rng.randrange(4, 513); p = rng.randrange(len(t)-k+1)
        q = bytearray(t[p:p+k]); m = rng.randrange(1, min(8, k+1)+1)
        ds = sorted(rng.sample(range(k+1), m))
        if i % 3:
            q[rng.randrange(k)] = rng.choice(t) if i % 3 == 1 else 255
        yield 'sampled', bytes(q), ds, rng.choice((None, 0, (1 << m)-1, rng.randrange(1 << m)))


def price_static_pipe(xsa, text, ix):
    """Price the rejected second-pipe option against an ALREADY built snapshot."""
    cmd = ['taskset','-c','34', xsa,'branches',ix,'--cross-doc','--serve','-j','1','-k','2','--docs-sample','1']
    with open('static-extra-pipe.csv','w') as csv, open('serve-extra-pipe.log','wb') as err, sp.Popen(
            cmd, stdin=sp.PIPE, stdout=sp.PIPE, stderr=err) as p:
        print('id,kind,rtt_us,width,eof,lf_steps,mode',file=csv)
        try:
            for i in range(-1,128):
                start = 8*(i%32) if i%2 else len(text)-64-4*i
                q = text[start:start+64]; wire = request(q, DEPTHS[64], None)
                t = time.perf_counter_ns(); p.stdin.write(wire); p.stdin.flush()
                n, = struct.unpack('<I',p.stdout.read(4)); payload = p.stdout.read(n); elapsed=(time.perf_counter_ns()-t)/1000
                rid, full, _ = decode(payload); assert rid == i+1 and full['width']>0
                extra = json.loads(payload[51+9*len(full['branches']):]); assert extra['sampled']==1
                if i>=0: print(i,'shared' if i%2 else 'recent',f'{elapsed:.3f}',full['width'],full['eof'],extra['docs_sample_lf_steps'],extra['docs_sample_mode'],sep=',',file=csv)
            p.stdin.close(); assert p.wait(timeout=10)==0
        finally:
            if p.poll() is None: p.kill()


def run(xsa, pilot):
    text = Path('session.bin').read_bytes()
    for feature in ('locate', 'anchors', '--docs-sample', '--boundary-aware'):
        r = sp.run([pilot, feature], capture_output=True, timeout=5)
        assert r.returncode == 2 and not r.stdout and b'refuses '+feature.encode()+b':' in r.stderr
        print('REFUSAL', r.returncode, r.stderr.decode().strip())
    with open('oracle-frames.tsv', 'w') as log:
        print('tail\ttop\tid\tcase\tlen\tdepths\tmask\tquery_sha256\tpayload_sha256\topt2_local_us', file=log)
        for tail in (4, 8000, TAIL):
            t = text[:BASE+tail]; prefix = Path(f'prefix-{tail}.bin'); prefix.write_bytes(t)
            ix = str(prefix.with_suffix('.sxi2'))
            cmd = [xsa, 'build', '--input', str(prefix), '-o', ix, '-T', f'tmp-{tail}', '-m', '256M', '-j', '2']
            print('BUILD', *cmd, flush=True)
            start = time.perf_counter()
            with open(f'build-{tail}.log', 'wb') as b:
                sp.run(cmd, stdout=b, stderr=sp.STDOUT, check=True, timeout=100)
            print(f'STATIC_BUILD tail={tail} elapsed_ms={(time.perf_counter()-start)*1000:.3f}',flush=True)
            if tail==TAIL:
                price_static_pipe(xsa,t,ix)
            manifest = list(cases(t)); wire = b''.join(request(q,d,m) for _,q,d,m in manifest)
            for top in (0, 2, 256):
                cmd = [xsa, 'branches', ix, '--cross-doc', '--serve', '-j', '1', '-k', str(top)]
                with open(f'serve-{tail}-{top}.log', 'wb') as f:
                    static = sp.run(cmd, input=wire, stdout=sp.PIPE, stderr=f, timeout=60, check=True).stdout
                offset = 0
                for shortcut in (0, 1, 2):
                    rope = sp.run([pilot, 'replay', str(tail), '0', str(shortcut), str(top), 'oracle-local.csv'],
                                  input=wire, stdout=sp.PIPE, timeout=60, check=True).stdout
                    if rope != static:
                        for i, case in enumerate(manifest):
                            n, = struct.unpack_from('<I', static, offset); size = n+4
                            if rope[offset:offset+size] != static[offset:offset+size]:
                                raise AssertionError((tail, top, shortcut, i, case, rope[offset:offset+size], static[offset:offset+size]))
                            offset += size
                        raise AssertionError('extra output')
                with open('oracle-local.csv') as f:
                    local = list(csv.DictReader(f)); assert len(local) == len(manifest)
                coverage = dict(eof_only=0, other=0, nonzero_empty=0, zero_empty=0, masked_width=0)
                for rid, (kind, q, ds, mask) in enumerate(manifest):
                    n, = struct.unpack_from('<I', static, offset); payload = static[offset+4:offset+4+n]; offset += n+4
                    i, full, rungs = decode(payload)
                    assert i == rid and [r['d'] for r in rungs] == list(ds)
                    check_row(full)
                    for row in rungs:
                        check_row(row)
                        coverage['masked_width'] += 'branches' not in row
                    coverage['other'] += full['other'] > 0
                    coverage['eof_only'] += full['width'] == full['eof'] == 1
                    coverage['nonzero_empty'] += full['l'] == full['r'] != 0
                    coverage['zero_empty'] += full['l'] == full['r'] == 0
                    if top and tail == 4 and kind == 'tie-at-cut':
                        assert full['branches'][:2] == [{'byte':84, 'count':3}, {'byte':65, 'count':2}]
                        assert top != 2 or full['other'] == 4
                    if kind == 'long-supported-suffix-miss':
                        assert full['l'] == full['r'] > 0 and rungs[-2]['width'] > 0 and 'branches' in rungs[-2]
                    if kind == 'in-alphabet-miss':
                        assert full['l'] == full['r'] > 0 and rungs[2]['l'] == full['l']
                    print(tail, top, rid, kind, len(q), ','.join(map(str,ds)), mask,
                          hashlib.sha256(q).hexdigest(), hashlib.sha256(payload).hexdigest(), local[rid]['append_frame_us'], sep='\t', file=log)
                assert offset == len(static) and all(coverage[k] for k in coverage if k != 'other' or top == 2)
                print(f'ORACLE tail={tail} top={top} frames={len(manifest)} opt0=opt1=opt2=static byte_equal=1 {coverage}', flush=True)


if __name__ == '__main__':
    run(*sys.argv[1:])
