#!/usr/bin/env python3
"""XSS1 black-box client and independent byte-scan oracles. Usage: serve_session.py XSA"""
from functools import cmp_to_key
from pathlib import Path
import random
import re
import struct
import subprocess as sp
import sys


def frame(body):
    return struct.pack('<I', len(body)) + body


def opening(seed, tokens=8, nbytes=32):
    return struct.pack('<4sBI', b'XSS1', tokens, nbytes) + seed


def append(data):
    return 1, data


def query(term, limit=12):
    return 2, bytes([limit]) + term


def step(expected, ops):
    return (struct.pack('<IB', expected, len(ops)) +
            b''.join(struct.pack('<BH', kind, len(body)) + body for kind, body in ops))


def decode(raw):
    committed, n = struct.unpack_from('<IB', raw)
    answers, off = [], 5
    for _ in range(n):
        visible, count, got = struct.unpack_from('<IIB', raw, off)
        off += 9
        pos = struct.unpack_from(f'<{got}I', raw, off)
        off += 4*got
        answers.append((visible, count, pos))
    assert off == len(raw)
    return committed, answers


class Pipe:
    def __init__(self, cmd, seed, tokens=8, nbytes=32):
        self.p = sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE)
        self.committed = len(seed)
        body = opening(seed, tokens, nbytes)
        assert self.call(body) == body[:9] + struct.pack('<I', len(seed))
        self.journal = self.p.stderr.readline()
        assert (f'SESSION_OPEN protocol=XSS1 max_lag_tokens={tokens} max_lag_bytes={nbytes} '
                f'seed_bytes={len(seed)}\n').encode() == self.journal

    def call(self, body):
        self.p.stdin.write(frame(body))
        self.p.stdin.flush()
        size, = struct.unpack('<I', self.p.stdout.read(4))
        raw = self.p.stdout.read(size)
        assert len(raw) == size
        return raw

    def apply(self, *ops):
        n, answers = decode(self.call(step(self.committed, ops)))
        assert n == self.committed + sum(len(b) for k, b in ops if k == 1)
        assert len(answers) == sum(k == 2 for k, _ in ops)
        self.committed = n
        return answers

    def close(self):
        self.p.stdin.close()
        assert self.p.wait(timeout=10) == 0, self.p.stderr.read()
        assert not self.p.stdout.read()
        return self.p.stderr.read()


def truth(text, visible, q, k):
    hits, start = [], 0
    while (i := text.find(q, start, visible)) >= 0:
        hits.append(i)
        start = i+1  # overlapping matches
    c = len(hits)
    if c > k:
        if k >= 2:
            hits = [hits[i*(c-1)//(k-1)] for i in range(k)]
        else:
            hits = [] if k == 0 else [hits[(c-1)//2]]
    else:
        # All reversed suffixes start with reverse(q). Compare the preceding
        # bytes backwards, then the virtual END. No SA or future prefix needed.
        def compare(a, b):
            while a and b and text[a-1] == text[b-1]:
                a -= 1
                b -= 1
            return (int(text[a-1]) if a else -1) - (int(text[b-1]) if b else -1)
        hits.sort(key=cmp_to_key(compare))
    return visible, c, tuple(hits)


def check(pipe, text, *ops):
    before = len(text)
    answers = iter(pipe.apply(*ops))
    for kind, body in ops:
        if kind == 1:
            text.extend(body)
        else:
            a = next(answers)
            assert a == truth(text, len(text), body[1:], body[0]), (a, before, body)
    assert list(answers) == []


def oracles(cmd):
    text = bytearray(b'ab')
    p = Pipe(cmd, text, tokens=0, nbytes=0)
    check(p, text, query(b'bc'), append(b'cd'), query(b'bc'), append(b'bc'), query(b'bc'))
    check(p, text, append(bytes(range(256))), append(b'\xff\x00\n\x1e'), query(b'\xff\x00\n\x1e'))
    for b in range(256):
        check(p, text, query(bytes([b])))
    check(p, text, append(b'a'*20), query(b'aa', 0), query(b'aa', 1), query(b'aa', 12))
    p.close()

    # Two terms have the same frequency. Their spatial footprints are very
    # different. Preceding bytes make lexicographic rows unlike text order.
    tight, broad = b'cluster elm', b'spread birch'
    text = bytearray(b' '*10000)
    for j in range(16):
        for q, off in [(tight, 3900+18*j), (broad, 100+610*j)]:
            text[off-1:off+len(q)] = bytes([(29*j+7) % 251]) + q
    p = Pipe(cmd, text)
    for k in (0, 1, 2, 7, 12):
        for _ in range(2):
            check(p, text, query(tight, k), query(broad, k))
    ordered = p.apply(query(tight), query(broad))
    ranks = (0,1,2,4,5,6,8,9,10,12,13,15)
    assert ordered == [(10000, 16, tuple(base + stride*i for i in ranks))
                       for base, stride in [(3900,18), (100,610)]]
    print('ordering (cluster, spread), k=12:', ordered)
    p.close()

    # Exactly at the cap is NOT a quantile query. Decreasing preceding
    # symbols reverse the text-order list in increasing reverse-SA order.
    text = bytearray(b''.join(bytes([255-i])+b'needle' for i in range(12)))
    p = Pipe(cmd, text)
    assert p.apply(query(b'needle')) == [(84, 12, tuple(range(78, 0, -7)))]
    p.close()

    # Probe *every* old end that can finish a 17-byte term. A few landmarks
    # might miss a freed right leaf entirely. At this size we can check the
    # dense set across real splits/merges without a test hook in the engine.
    rng = random.Random(719)
    text = bytearray(rng.randbytes(8192))
    terms = [bytes(text[i:i+17]) for i in range(len(text)-16)]
    p = Pipe(cmd, text)
    def identities():
        return [a[1:] for i in range(0, len(terms), 8)
                for a in p.apply(*(query(q) for q in terms[i:i+8]))]
    before = identities()
    for i, (q, a) in enumerate(zip(terms, before)):
        assert a == (1, (i,)) == truth(text, len(text), q, 12)[1:]
    for _ in range(32):
        check(p, text, append(rng.randbytes(256)))
    assert identities() == before
    for q, a in zip(terms, before):
        assert a == truth(text, len(text), q, 12)[1:]
    log = p.close()
    assert re.search(rb'row_splits=[1-9]\d* row_merges=[1-9]', log), log
    print('identity:', len(before), 'phrases unchanged;', log.decode().strip())

    # Distinct process = distinct stream. Unexpected capabilities never
    # silently route to a static index, or change even one byte of the seed.
    a, b = Pipe(cmd, b''), Pipe(cmd, b'')
    check(a, bytearray(), append(b'only on a'), query(b'only on a'))
    check(b, bytearray(), query(b'only on a'))
    a.close(); b.close()
    seed = b'ab'
    head = frame(opening(seed))
    ack = frame(opening(b'') + struct.pack('<I', 2))
    for wire, name in [(step(2, [append(b'cd'), (kind, b'')]), word)
                       for kind, word in [(3,b'locate'),(4,b'anchors'),(5,b'--docs-sample'),(9,b'unknown')]] + [
                           (step(2, [query(b'z')]*9), b'eight queries'),
                           (step(2, [query(b'')]), b'QUERY'), (step(2,[query(b'z',13)]), b'limit'),
                           (step(2, [append(b'')]), b'APPEND'), (step(2,[append(b'x'*4097)]), b'APPEND'),
                           (step(2, [append(b'cd')])+b'z', b'trailing'), (step(1,[append(b'cd')]), b'stale')]:
        r = sp.run(cmd, input=head+frame(wire), capture_output=True, timeout=10)
        assert r.returncode and name in r.stderr and b'SESSION_CLOSE bytes=2 ' in r.stderr and r.stdout == ack, r
    for tail in (b'\x03', frame(b'12345')[:-1], struct.pack('<I', 65537)):
        r = sp.run(cmd, input=head+tail, capture_output=True, timeout=10)
        assert r.returncode and r.stdout == ack and b'SESSION_CLOSE bytes=2 ' in r.stderr
    for head in (opening(b'',9,32), opening(b'',8,4194305), b'XSS2'+b'\0'*5):
        r = sp.run(cmd, input=frame(head), capture_output=True, timeout=10)
        assert r.returncode and b'OPEN' in r.stderr and not r.stdout
    for cap in ('locate','anchors','--docs-sample'):
        r = sp.run(cmd+[cap], input=b'', capture_output=True, timeout=10)
        assert r.returncode and cap.encode() in r.stderr and not r.stdout
    r = sp.run(cmd[:-1], input=b'', capture_output=True, timeout=10)
    assert r.returncode and b'boundary-aware' in r.stderr and not r.stdout
    # Allocation and growth limits; even the leading query must not be emitted
    # when a later append in the same STEP exceeds capacity.
    capacity = 4*1024*1024
    r = sp.run(cmd, input=struct.pack('<I', capacity+10), capture_output=True, timeout=10)
    assert r.returncode and not r.stdout and b'frame cap' in r.stderr
    p = Pipe(cmd, b'x'*capacity)
    p.p.stdin.write(frame(step(capacity, [query(b'absent'), append(b'x')])))
    p.p.stdin.close()
    assert p.p.wait(timeout=10) and not p.p.stdout.read()
    diag = p.p.stderr.read()
    assert b'exceeds session capacity' in diag and b'SESSION_CLOSE bytes=4194304 ' in diag
    # A lost acknowledgement followed by a same-stream replay cannot commit twice.
    op = frame(step(2, [append(b'cd')]))
    r = sp.run(cmd, input=frame(opening(seed))+op+op, capture_output=True, timeout=10)
    assert r.returncode and b'stale' in r.stderr and b'SESSION_CLOSE bytes=4 ' in r.stderr
    assert r.stdout == ack+frame(struct.pack('<IB',4,0))
    print('PASS seam, binary bytes, overlap, cluster/spread, row order, reorganization, isolation, refusals, stale replay')


if __name__ == '__main__':
    oracles([str(Path(sys.argv[1]).resolve()), 'branches','--session','--serve','--cross-doc'])
