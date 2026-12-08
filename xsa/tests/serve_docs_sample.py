#!/usr/bin/env python3
"""Long-lived branches --serve placement oracle. Usage: serve_docs_sample.py PATH/TO/xsa"""
import bisect
from collections import Counter
from contextlib import contextmanager
import json
import math
from pathlib import Path
import random
import signal
import statistics
import struct
import subprocess as sp
import sys
import tempfile
import time

xsa = Path(sys.argv[1]).resolve()
signal.alarm(150)  # also bound a stalled interactive pipe


def run(*args):
    return sp.run([xsa, *args], capture_output=True, check=True, timeout=90).stdout


@contextmanager
def server(index, *flags):
    with sp.Popen([xsa, 'branches', index, '--serve', *flags], stdin=sp.PIPE,
                  stdout=sp.PIPE, stderr=sp.PIPE) as p:
        def request(pattern):
            p.stdin.write(struct.pack('<I', len(pattern)) + pattern)
            p.stdin.flush()
            size, = struct.unpack('<I', p.stdout.read(4))
            frame = p.stdout.read(size)
            assert len(frame) == size
            return frame
        try:
            yield request
        finally:
            p.stdin.close()
            assert p.wait(timeout=10) == 0, p.stderr.read()


def legacy(frame):
    # Old parser: reads the outer length, decodes prefix and the counted pairs.
    header = struct.unpack_from('<6QH', frame)
    end = 50 + 9 * header[-1]
    return (header, list(struct.iter_unpack('<BQ', frame[50:end]))), end


def suffix(frame):
    _, end = legacy(frame)
    assert frame[end:end+2] == b'\t{'
    return json.loads(frame[end+1:])


def spaced(rows, k):
    n = min(k, len(rows))
    return [rows[i * len(rows) // n] for i in range(n)]


def check(sample, counts, mode):
    n = sum(counts.values())
    ordered = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
    assert sample['docs'] == [dict(id=d, count=c, share=c/n) for d, c in ordered[:10]], sample
    assert sample['docs_sample_mode'] == mode and sample['sampled'] == n, sample
    assert sample['occupied_docs_sampled'] == len(counts)
    assert sample['gini_population'] == 'occupied_sampled_bins'
    gini = sum(abs(a-b) for a in counts.values() for b in counts.values()) / (2*n*len(counts)) if n else 0
    assert math.isclose(sample['gini'], gini)
    assert math.isclose(sample['entropy_bits'], -sum(c/n*math.log2(c/n) for c in counts.values()))
    if mode == 'anchored' or not n:
        assert sample['docs_sample_lf_steps'] == 0, sample


with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    rng = random.Random(719)
    text = b''.join(bytes([97+rng.randrange(16), 88, *[97+rng.randrange(16) for _ in range(3)]])
                    + b'Q'*(i % 531 == 0) for i in range(7000))
    cuts = [4308, 21240, 29463]  # fixed so K=64 agrees across both sample spaces
    raw, index, scratch = d/'raw', d/'index', d/'scratch'
    raw.write_bytes(text)
    scratch.mkdir()
    (d/'seps.bin').write_bytes(struct.pack('<4sIII4Q4IQ', b'XSEP', 1, 0, 64, 4, len(text), 1, 0,
                                           0, cuts[0], cuts[1]-cuts[0], cuts[2]-cuts[1], 0))
    run('build', '--pfp', raw, '--docs-map', d, '-T', scratch, '-o', index, '-j', '2', '-m', '256M')

    # Independent suffix order and BWT: distinct prefixes suffice for this fixture.
    keys = [text[p:p+48] for p in range(len(text)+1)]
    assert len(set(keys)) == len(keys)
    sa = sorted(range(len(keys)), key=keys.__getitem__)
    bwt = [text[p-1] if p else -1 for p in sa]
    tails = [r for r in range(len(sa)) if r+1 == len(sa) or bwt[r] != bwt[r+1]]
    anchors = set(tails[::64])

    def rows(pattern):
        return [r for r, p in enumerate(sa) if p < len(text) and text.startswith(pattern, p)]

    def histogram(rows):
        return Counter(bisect.bisect_right(cuts, sa[r]) for r in rows)

    wide, narrow = rows(b'X'), rows(b'Q')
    assert len(anchors.intersection(wide)) == 102 and not anchors.intersection(narrow)
    patterns = d/'patterns'
    patterns.write_bytes(b'X\nQ\n')
    _, *places = map(json.loads, run('places', '--container', index, '--patterns', patterns,
                                     '--sample', '64', '--jsonl').splitlines())
    opts = ['--cross-doc']
    with server(index, *opts) as old, server(index, *opts, '--docs-sample', '64') as new:
        for i, (pattern, matches, mode) in enumerate([(b'X', wide, 'anchored'), (b'Q', narrow, 'located'),
                                                     (b'', rows(b''), 'anchored'), (b'?', [], 'located')]):
            base, frame = old(pattern), new(pattern)
            fields, end = legacy(frame)
            assert legacy(base) == (fields, end) and frame[:end] == base
            (_, l, r, width, *_), _ = fields
            if matches:
                assert (l, r) == (0 if not pattern else matches[0], matches[-1]+1)
            assert width == len(matches) + (not pattern)
            sample = suffix(frame)
            population = sorted(anchors.intersection(matches)) if mode == 'anchored' else matches
            counts = histogram(spaced(population, 64))
            check(sample, counts, mode)
            if i < 2:
                located = json.loads(run('query', index, '--all', '--output', 'jsonl', pattern))['offsets']
                assert located == [sa[r] for r in matches]
                assert counts == [{0: 6, 1: 31, 2: 20, 3: 7}, {0: 2, 1: 6, 2: 4, 3: 2}][i]
                assert sample['docs'] == places[i]['docs'] and places[i]['total_m'] == width
                if mode == 'located':
                    assert sample['docs_sample_lf_steps'] > 0
                    assert sample['docs_sample_lf_steps']/len(matches) == places[i]['walk_steps_mean']
                    narrow_steps = sample['docs_sample_lf_steps']
        # Measure full warm request/reply including worker dispatch + flush, not a process launch.
        warm = []
        for _ in range(31):
            t = time.perf_counter_ns()
            frame = new(b'X')
            warm.append((time.perf_counter_ns()-t)/1e6)
            assert suffix(frame)['docs_sample_lf_steps'] == 0
        median_ms = statistics.median(warm)
        assert median_ms < 50, warm

    # K=63 makes the anchored and occurrence-uniform histograms DIFFER: a
    # silently located answer cannot pass by agreeing with places --sample.
    with server(index, *opts, '--docs-sample', '63') as request:
        counts = histogram(spaced(sorted(anchors.intersection(wide)), 63))
        assert counts == {0: 5, 1: 31, 2: 17, 3: 10} and counts != histogram(spaced(wide, 63))
        check(suffix(request(b'X')), counts, 'anchored')

    # Exact threshold on an intermediate-width interval (just below/at K).
    matches = rows(b'Xa')
    eligible = sorted(anchors.intersection(matches))
    assert 0 < len(eligible) < 64
    for k, mode, pop in [(len(eligible), 'anchored', eligible), (len(eligible)+1, 'located', matches)]:
        with server(index, *opts, '--docs-sample', str(k)) as request:
            check(suffix(request(b'Xa')), histogram(spaced(pop, k)), mode)
    # This interval ends *inside* a stripe-th run, one row before its tail.
    # Counting overlapping runs instead of included tails gives the wrong mode.
    partial = rows(b'akm')
    assert not anchors.intersection(partial) and partial[-1]+1 in anchors
    assert bwt[partial[-1]] == bwt[partial[-1]+1]
    with server(index, *opts, '--docs-sample', '1') as request:
        check(suffix(request(b'akm')), histogram(partial[:1]), 'located')
    with server(index, '--corpus', raw, '--docs-sample', '64') as request:
        check(suffix(request(b'Q')), histogram(narrow), 'located')
    for args in [('--serve', '--docs-sample', '0'), ('--serve', '--docs-sample', '65'),
                 ('--contexts', patterns, '--docs-sample', '1')]:
        bad = sp.run([xsa, 'branches', index, *args], capture_output=True, timeout=5)
        assert bad.returncode and b'--docs-sample' in bad.stderr

print(f'serve docs: wide 7000 rows/102 anchors -> 6/31/20/7, 0 LF; narrow 14 rows/0 anchors '
      f'-> 2/6/4/2, {narrow_steps} LF; K=63 discriminates modes; warm median={median_ms:.4f}ms')
