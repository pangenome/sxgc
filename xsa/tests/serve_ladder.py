#!/usr/bin/env python3
"""Rung widths, masked histograms, and old wire identity. Usage: serve_ladder.py XSA PRE_LADDER_XSA"""
from collections import Counter
import json
from pathlib import Path
import re
import signal
import statistics
import struct
import subprocess as sp
import sys
import tempfile
import time

xsa, old_xsa = (Path(arg).resolve() for arg in sys.argv[1:])
signal.alarm(160)


def u32(n):
    return struct.pack('<I', n)


def legacy(p):
    return u32(len(p)) + p


def ladder(p, depths, mask=None):
    spec = bytes((len(depths), mask is not None)) + b''.join(map(u32, depths))
    if mask is not None:
        spec += struct.pack('<Q', mask)
    body = spec + p
    return u32(len(body) | (1 << 31)) + body


def decode(payload):
    i, l, r, width, eof, other, n = struct.unpack_from('<6QH', payload)
    end = 50 + 9*n
    branches = [dict(byte=b, count=c) for b, c in struct.iter_unpack('<BQ', payload[50:end])]
    tail = None
    if end != len(payload):
        assert payload[end:end+1] == b'\t'
        tail = json.loads(payload[end+1:])
    return i, dict(l=l, r=r, width=width, eof=eof, other=other, branches=branches), tail


def frames(wire):
    while wire:
        size, = struct.unpack_from('<I', wire)
        assert len(wire) >= 4 + size
        yield decode(wire[4:4+size])
        wire = wire[4+size:]


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    raw, index = root/'raw', root/'index'
    pattern = b'abcdefgh'
    # Every suffix has extra occurrences with tied successors; the END is unique.
    text = b''.join((pattern[-d:] + b'X|' + pattern[-d:] + b'Y|') * d
                    for d in range(1, 9)) + b'\x00\t\n' + pattern + b'!'
    raw.write_bytes(text)
    (root/'seps.bin').write_bytes(struct.pack('<4sIII4QIQ', b'XSEP', 1, 0, 64, 1, len(text), 1, 0, 0, 0))
    sp.run([xsa, 'build', '--pfp', raw, '--docs-map', root, '-T', root/'scratch',
            '-o', index, '-j', '2', '-m', '256M'], check=True, timeout=60)

    def command(binary, k=256, flags=('--cross-doc',)):
        return [binary, 'branches', index, '--serve', '-j', '8', '-k', str(k), *flags]

    def batch(requests, binary=xsa, **options):
        proc = sp.run(command(binary, **options), input=b''.join(requests), capture_output=True,
                      check=True, timeout=20)
        return proc.stdout, proc.stderr

    # Catch accidentally comparing the candidate to itself.
    old = sp.run(command(old_xsa), input=ladder(pattern, [1]), capture_output=True, timeout=10)
    assert old.returncode and b'16 MiB' in old.stderr and not old.stdout
    patterns = [b'', b'!', b'not present', b'hh', b'\xffh', b'h', pattern, b'\x00\t\n']
    for flags in [('--cross-doc',), ('--cross-doc', '--docs-sample', '4')]:
        requests = list(map(legacy, patterns))
        assert batch(requests, flags=flags)[0] == batch(requests, old_xsa, flags=flags)[0]

    def brute(p, k):
        ends = [i+len(p) for i in range(len(text)+1) if text.startswith(p, i)]
        hist = Counter(text[e] for e in ends if e < len(text))
        pairs = sorted(hist.items(), key=lambda bc: (-bc[1], bc[0]))[:k]
        return dict(width=len(ends), eof=ends.count(len(text)),
                    other=sum(hist.values())-sum(c for _, c in pairs),
                    branches=[dict(byte=b, count=c) for b, c in pairs])

    def check(p, depths, mask, k, flags=('--cross-doc',)):
        # A single mixed stream checks the JSON boundary, framing and request IDs.
        suffixes = [p[len(p)-d:] for d in depths]
        answers = list(frames(batch([legacy(p), ladder(p, depths, mask), *map(legacy, suffixes)],
                                    k=k, flags=flags)[0]))
        assert [a[0] for a in answers] == list(range(2+len(depths)))
        (_, single, sample), (_, full, trailer), *refs = answers
        assert full == single
        rows = trailer.pop('ladder')
        assert trailer == (sample or {}) and [row['d'] for row in rows] == depths
        if mask is None:
            mask = max((1 << i for i, (_, ref, _) in enumerate(refs) if ref['width']), default=0)
        for i, ((_, ref, _), d, row, suffix) in enumerate(zip(refs, depths, rows, suffixes)):
            expected = brute(suffix, k)
            assert expected == {key: ref[key] for key in expected}
            assert ref['r'] - ref['l'] == ref['width']
            assert sum(b['count'] for b in ref['branches']) + ref['other'] + ref['eof'] == ref['width']
            if mask & (1 << i):
                assert row == dict(d=d, **ref)
            else:
                assert row == dict(d=d, l=ref['l'], r=ref['r'], width=ref['width'])
        return full, rows

    depths = list(range(1, 9))
    check(pattern, depths, None, 256)
    check(pattern, [1, 3, 5], None, 2)  # full window is not itself a requested rung
    check(pattern, [1, 3, 5], 0, 256)
    check(pattern, depths, 0b01010101, 1, ('--cross-doc', '--docs-sample', '4'))
    check(pattern, depths, 255, 0)
    check(b'hh'+pattern, [1, 4, 8, 9, 10], None, 256)  # all bytes present, ordinary zero interval
    for missing in [b'?', b'\xff']:
        full, rows = check(missing+pattern[1:], depths, None, 256)
        assert full['l'] == full['r'] == 0 and rows[-2]['width'] and rows[-2]['branches']
    check(b'?hh', [1, 2, 3], 7, 256)  # failed search followed by absent-byte canonicalization
    check(b'', [0], None, 256)
    check(b'!', [0, 1], None, 256)
    check(b'\xff', [1], None, 256)
    check(b'h'*64, list(range(1, 65)), 1 << 63, 256)

    def reject(request, diagnostic, flags=('--cross-doc',)):
        p = sp.run(command(xsa, flags=flags), input=request, capture_output=True, timeout=10)
        assert p.returncode and diagnostic in p.stderr and not p.stdout, p.stderr

    reject(ladder(pattern, depths), b'ladder requests require --cross-doc', ('--corpus', raw))
    for invalid in [ladder(pattern, []), ladder(pattern, [2, 1]), ladder(pattern, [0, 0]),
                    ladder(pattern, [9]), ladder(pattern, depths, 256), u32(0x80000002)+b'\x01\x01',
                    u32(0x80000002)+b'\x01\x02', ladder(pattern, depths)[:-1]]:
        reject(invalid, b'request frame')
    for tag in (0, 1 << 31):
        reject(u32(tag | (16*1024**2 + 1)), b'16 MiB')

    def ranks(requests):
        return int(re.search(rb'serve_rank_calls=(\d+)', batch(requests)[1]).group(1))

    # Additional selected histograms cost only their extension ranks; bit 7
    # reuses the full-window answer rather than enumerating it a second time.
    mask = 0b10101011
    extra = [legacy(pattern[-d:]) for i, d in enumerate(depths[:-1]) if mask & (1 << i)]
    extra_extensions = int(re.search(rb' rank_steps=(\d+)', batch(extra)[1]).group(1))
    assert ranks([ladder(pattern, depths, mask)]) == ranks([legacy(pattern)]) + extra_extensions

    def latency(p):
        singles = [legacy(p[-d:]) for d in depths]
        one = ladder(p, depths)
        times = [[], []]
        with sp.Popen(command(xsa), stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.PIPE) as proc:
            for trial in range(107):
                for arm in [trial % 2, 1-trial % 2]:
                    t = time.perf_counter_ns()
                    for req in ([one], singles)[arm]:
                        proc.stdin.write(req)
                        proc.stdin.flush()
                        size, = struct.unpack('<I', proc.stdout.read(4))
                        assert len(proc.stdout.read(size)) == size
                    if trial >= 7:
                        times[arm].append((time.perf_counter_ns()-t)/1000)
            proc.stdin.close()
            assert proc.wait(timeout=10) == 0, proc.stderr.read()
        cost, separate = ranks([one]), ranks(singles)
        only_full = ranks([singles[-1]])
        if p == pattern:
            assert cost == only_full
            assert ranks([ladder(p, depths, 0)]) == cost
        else:
            assert only_full == 0 and cost == ranks([singles[-2]])
        assert cost < separate
        print(f'{p!r}: rank calls ladder/eight singles/full only = {cost}/{separate}/{only_full}; '
              f'warm median us/step ladder/eight singles = {statistics.median(times[0]):.1f}/'
              f'{statistics.median(times[1]):.1f}')

    latency(pattern)
    latency(b'?'+pattern[1:])
print('serve ladder: widths, intervals, masked branch order and closure, old frames, guards PASS')
