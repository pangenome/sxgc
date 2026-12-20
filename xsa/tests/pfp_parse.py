"""Independent column and parse-rank oracle: pfp_parse.py PFP_PARSE STREAM_RANK."""
from collections import Counter
import os
from pathlib import Path
import random
import re
import struct
import subprocess as sp
import sys
import tempfile

W = 8
HEADER = 64
IDS_MAGIC = b'XSCIDS01'
TYPE_MAGIC = b'XSCTYP01'
INV_MAGIC = b'XSCINV01'


def col_width(max_value):
    if max_value <= 0xff: return 1
    if max_value <= 0xffff: return 2
    if max_value <= 0xffffffff: return 4
    if max_value <= (1 << 40) - 1: return 5
    return 8


def _pack_header(magic, fields):
    h = magic + b''.join(struct.pack('<Q', x) for x in fields)
    return h + b'\0' * (HEADER - len(h))


def pack_ids(ids, k=None):
    ids = list(ids)
    if k is None: k = max(ids) + 1
    w = col_width(k - 1)
    body = b''.join(int(v).to_bytes(w, 'little') for v in ids)
    return _pack_header(IDS_MAGIC, (len(ids), k, w)) + body


def unpack_ids(data):
    assert data[:8] == IDS_MAGIC and len(data) >= HEADER, data[:8]
    m, k, w = struct.unpack_from('<3Q', data, 8)
    assert w == col_width(k - 1) and m and k and len(data) == HEADER + m * w
    return [int.from_bytes(data[HEADER + i*w:HEADER + (i+1)*w], 'little') for i in range(m)]


def pack_type(k, m, n, terminal, strides, freqs):
    fw, sw = col_width(m), col_width(n)
    assert len(strides) == k and len(freqs) == k
    body = b''.join(int(v).to_bytes(fw, 'little') for v in freqs)
    body += b''.join(int(v).to_bytes(sw, 'little') for v in strides)
    return _pack_header(TYPE_MAGIC, (k, m, n, terminal, fw, sw)) + body


def unpack_type(data):
    assert data[:8] == TYPE_MAGIC and len(data) >= HEADER
    k, m, n, terminal, fw, sw = struct.unpack_from('<6Q', data, 8)
    assert (fw, sw) == (col_width(m), col_width(n)) and len(data) == HEADER + k * (fw + sw)
    off = HEADER
    freqs = [int.from_bytes(data[off+i*fw:off+(i+1)*fw], 'little') for i in range(k)]
    off += k * fw
    strides = [int.from_bytes(data[off+i*sw:off+(i+1)*sw], 'little') for i in range(k)]
    return k, m, n, terminal, strides, freqs


def pack_inv(ranks):
    m = len(ranks); w = col_width(m)
    body = b''.join(int(v).to_bytes(w, 'little') for v in ranks)
    return _pack_header(INV_MAGIC, (m, w)) + body


def unpack_inv(data):
    assert data[:8] == INV_MAGIC and len(data) >= HEADER
    m, w = struct.unpack_from('<2Q', data, 8)
    assert w == col_width(m) and len(data) == HEADER + m * w
    return [int.from_bytes(data[HEADER + i*w:HEADER + (i+1)*w], 'little') for i in range(m)]


def trigger(word):
    h = 1469598103934665603
    for b in word:
        h = ((h ^ b) * 1099511628211) & ((1 << 64) - 1)
    return h % 31 == 0


def model(text):
    starts = [0] + [i for i in range(1, len(text)-W+1) if trigger(text[i:i+W])]
    words = [(text[a:b+W], False) for a, b in zip(starts, starts[1:])] + [(text[starts[-1]:], True)]
    lex = sorted(set(words)); ids = {word: i for i, word in enumerate(lex)}
    tape = [ids[w] for w in words]; counts = Counter(tape)
    first = dict(zip(reversed(tape), reversed(starts)))
    refs = [(first[i], len(w) if eof else len(w)-W, counts[i]) for i, (w, eof) in enumerate(lex)]
    return tape, refs


def run(cmd, ok=True):
    p = sp.run(list(map(str, cmd)), capture_output=True, timeout=60)
    assert (p.returncode == 0) == ok, (cmd, p.stderr[-2000:])
    return p.stderr


def check(front, rank, text, workers=1, mem=64<<20):
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp); raw = d/'raw'; out = d/'out'; out.mkdir(); raw.write_bytes(text)
        log = run([front, raw, out, workers, mem, 64<<20])
        assert {p.name for p in out.iterdir()} == {'parse.u64', 'typemeta', 'histogram'}
        tape, refs = model(text); m = len(tape); k = len(refs)
        assert unpack_ids((out/'parse.u64').read_bytes()) == tape
        terminal = next(i for i, (p, s, _) in enumerate(refs) if p + s == len(text))
        strides = [s for _, s, _ in refs]; freqs = [c for _, _, c in refs]
        assert unpack_type((out/'typemeta').read_bytes()) == (k, m, len(text), terminal, strides, freqs)
        freq = Counter(text)
        assert (out/'histogram').read_bytes() == struct.pack('<256Q', *(freq[i] for i in range(256)))
        assert b'naming=msd_radix' in log and b'external_merge_passes=0 ' in log, log
        assert int(re.search(rb'root_workers=(\d+)', log)[1]) == min(workers, 8), log
        assert int(re.search(rb'record_bytes=(\d+)', log)[1]) == 40*m, log
        run([rank, 'inverse', out/'parse.u64', d/'inverse', workers, 64<<20])
        inv = unpack_inv((d/'inverse').read_bytes()); order = sorted(range(m), key=inv.__getitem__)
        # Permutation + strictly increasing (first token, successor rank), END=0,
        # uniquely characterizes suffix order. No quadratic suffix slices on long runs.
        prev = (-1, 0)
        for r, j in enumerate(order, 1):
            key = (tape[j], inv[j+1] if j+1 < m else 0)
            assert inv[j] == r and key > prev; prev = key
        return tape, refs


def main(front, rank):
    witness = ((b'a'+15*b'b')*5)[:70] + b'Z'
    assert model(witness) == ([0,2,2,2,1], [(0,11,1),(59,12,1),(11,16,3)])
    for n in range(1, 8): check(front, rank, b'abcdefg'[:n])
    for text in [witness, 32*b',', b'AB\x00CD\x1eEF\xffGHaaabbbab',
                 random.Random(732).randbytes(8192).replace(b'\xff', b'\x00'), 65537*b'a']:
        check(front, rank, text)
    if len(os.sched_getaffinity(0)) >= 2: check(front, rank, witness, workers=2)
    # ~600 KB of random bytes has ~19k triggers, crossing the 2-worker packed
    # rewrite wave (8192 words/lane) several times.
    check(front, rank, random.Random(901).randbytes(600_000).replace(b'\xff', b'\x00'), workers=2)
    # These distinct 41- and 73-byte words have identical 16-byte prefixes.
    # Repeat each, including nonuniform occurrence gaps: the representative
    # must still be the earliest ordinal after the unstable MSD partition.
    collision = (b','*24 + b'a'*32 + b','*24 + b'a'*64)*2 + b','*24
    _, refs = check(front, rank, collision, workers=min(4, len(os.sched_getaffinity(0))))
    assert {s+W for p,s,c in refs if c==2 and collision[p:p+16]==b','+b'a'*15} == {41,73}
    # Hits on both sides of a 64 KiB scan seam (including cross-seam
    # windows); a run of one repeated type spans nominal lexical shard cuts.
    # No cut may be invented in the long gap.
    block = 1 << 16
    seams = b'a'*(block-4) + b','*(block+17) + b'a'*(5*block+1) + b','*24
    for workers in (1, 4, 16):
        if workers <= len(os.sched_getaffinity(0)):
            check(front, rank, seams, workers=workers, mem=4<<20)
    # Final-window and overlapping triggers; one prefix far exceeds the dial.
    check(front, rank, 320000*b',', mem=512<<10)
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp); raw=d/'raw'; raw.write_bytes(witness); out=d/'a'; out.mkdir()
        assert b'scratch' in run([front,raw,out,1,64<<20,8*5+2048+40+24-1], False)
        raw.write_bytes(bytes(range(256))); out=d/'b'; out.mkdir()
        assert b'256' in run([front,raw,out,1,64<<20,64<<20], False)
    print('PASS lexical tape, first references, census, histogram, parse suffix ranks, MSD naming and refusals')

if __name__ == '__main__': main(*(Path(s).resolve() for s in sys.argv[1:]))
