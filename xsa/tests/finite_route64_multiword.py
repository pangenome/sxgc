#!/usr/bin/env python3
"""Check multiword PFP routing, not a build-time scan. Usage: finite_route64_multiword.py XSA [OLD_XSA]."""
import hashlib
import itertools
from pathlib import Path
import struct
import subprocess as sp
import sys
import tempfile
import time
from pfp_parse import unpack_ids, unpack_type


# Pins from the pre-multiword release, not from the new router.
PERIODIC = b''.join(b'A'*23 + bytes(tag) for tag in itertools.product(b'\0BC\xff', repeat=3)) + b'A'*15
TRIGGER = bytes.fromhex('2700000000000000')
EQUAL = b''.join(TRIGGER + bytes((j, 33)) for j in range(1, 30)) + TRIGGER
CASES = [(PERIODIC, 'f421e0c38b0e296936cd96590d80ddd7af7c4e70e9e497defa0548a98849dd27'),
         (EQUAL, '166c1583b54e93e6138c3c8cc5e2cb35a3603e387c2776c356c7e0e28f0ddc36')]


def report(log, name):
    line, = (s for s in log.splitlines() if s.startswith(name + ' '))
    return dict(f.split('=', 1) for f in line.split()[1:])


def oracle(raw, columns, target):
    # No packed keys, postings or C++ range metadata. Group finite byte strings
    # directly and measure every range, including underfull ends of siblings.
    keys = []
    ids = unpack_ids((columns/'parse.u64').read_bytes())
    k, m, n, terminal, strides, freqs = unpack_type((columns/'typemeta').read_bytes())
    starts = [None] * k
    pos = 0
    for id in ids:
        if starts[id] is None: starts[id] = pos
        pos += strides[id]
    assert pos == len(raw)
    for id in range(k):
        p, stride, frequency = starts[id], strides[id], freqs[id]
        assert frequency == 1  # here descriptor mass = occurrence mass
        assert p is not None
        end = min(len(raw), p + stride + 8)
        keys.extend(raw[p+i:end] for i in range(stride))
    ranges, leaves, equal = [], [], []
    depth, visits, multi = 2, 0, 0

    def cut(items, w):
        nonlocal depth, visits, multi
        depth = max(depth, w)
        pack = 0
        for prefix, members in itertools.groupby(items, key=lambda k: k[:w]):
            group = list(members)
            mass = len(group)
            if pack and pack + mass > target:
                ranges.append(pack)
                pack = 0
            if mass > target and len(prefix) == w:
                visits += mass
                multi += w == 7
                cut(group, w+1)
            else:
                leaves.append(mass)
                if mass > target:
                    equal.append((w, mass))  # all ended; no further visits
                pack += mass
        if pack:
            ranges.append(pack)

    cut(sorted(keys), 2)
    assert sum(ranges) == len(keys) == len(raw)
    return dict(ranges=len(ranges), buckets=len(leaves), max_bucket=max(leaves),
                max_depth_used=depth, multiword_buckets=multi, refined_offsets=visits), ranges, equal


def run(d, raw, pin, xsa, old, proof):
    d.mkdir()
    (d/'raw').write_bytes(raw)
    (d/'seps.bin').write_bytes(struct.pack('<4sIII4QIQ', b'XSEP', 1, 0, 1, 1, len(raw), 1, 0, 0, 0))

    def build(exe, arm):
        out = d/(arm + '.sxi2')
        r = sp.run([exe, 'build', '--pfp', d/'raw', '--docs-map', d, '-j', '8', '-m', '1G',
                    '--consumers', '1', '--shards', '1', '-T', d/arm, '-o', out, '-v'],
                   capture_output=True, text=True, timeout=30, check=True)
        data = out.read_bytes()
        assert hashlib.sha256(data).hexdigest() == pin
        return data, r.stderr

    data, log = build(xsa, 'new')
    radix = report(log, 'PFP_RADIX')
    target = int(radix['target'])
    columns, = (d/'new').glob('.xsa-pfp-*/columns')
    expected, ranges, equal = oracle(raw, columns, target)
    assert {k: int(radix[k]) for k in expected} == expected, (radix, expected)
    assert int(radix['w']) == expected['max_depth_used']
    notes = [dict(f.split('=', 1) for f in s.split()[1:]) for s in log.splitlines() if s.startswith('PFP_RADIX_NOTE ')]
    assert sorted((int(n['w']), int(n['bucket'])) for n in notes) == sorted(equal)
    assert all(n['reason'] == 'identical_complete_finite_keys' and n['resolution'] == 'successor_rank' and
               int(n['word']) == 1 + (int(n['w'])-1)//7 for n in notes)
    if raw == PERIODIC:
        assert not equal and expected['max_depth_used'] > 21 and max(ranges) <= target
        assert all(f'word={i} next_word={i+1}' in log for i in (1, 2, 3))
        # Actual independently decoded EF postings must lie inside their full
        # multiword half-open bounds. Check the largest *packed range*, not merely
        # the largest final prefix bucket, against the string oracle above.
        inv = columns/'inverse'
        p = sp.run([proof, d/'raw', inv, d/'proof.ef', '1', str(64 << 20), str(inv.stat().st_size),
                    str(target), d/'stop', str(int(time.time()) + 30)], capture_output=True, text=True, timeout=30, check=True)
        attested = report(p.stdout, 'FINITE_ROUTE')
        assert int(attested['max_band_descriptors']) == max(ranges)
        assert int(attested['oversize_buckets']) == len(equal)
    else:
        assert equal == [(10, 29)]
    if old:
        baseline, before = build(old, 'old')
        assert baseline == data and 'action=keep_whole' in before and report(before, 'PFP_RADIX')['w'] == '7'
    print(f'PASS n={len(raw)} w={radix["w"]} ranges={len(ranges)} max_range={max(ranges)} target={target} '
          f'equal={equal} pin={pin} old_binary_compared={bool(old)}')


if __name__ == '__main__':
    xsa = Path(sys.argv[1]).resolve()
    old = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
    source = Path(__file__).resolve().parents[1]/'runtime/rolling/finite_route64.cpp'
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        proof = root/'finite_route64'
        sp.run(['g++', '-std=c++20', '-O2', '-fopenmp', source, '-lcrypto', '-o', proof], check=True, timeout=60)
        for raw, pin in CASES:
            run(root/str(len(raw)), raw, pin, xsa, old, proof)
