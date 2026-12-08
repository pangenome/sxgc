#!/usr/bin/env python3
"""Reduce a run's individual token samples and the matched-width cells."""
import csv
import gzip
import math
from pathlib import Path
import re
import statistics as st
import sys

root = Path(sys.argv[1])
with gzip.open(root/'tokens.csv.gz', 'rt') as f:
    rows = list(csv.DictReader(f))
assert len(rows) == 16384 and [int(r['token']) for r in rows] == list(range(1, 16385))
print('tokens', len(rows), 'next_byte_queries', sum(int(r['nqueries']) for r in rows))
print('metric mean_us median_us p99_nearest_rank_us max_us')
for name in ['append_us', 'width1024_us', 'hist1024_us', 'append_through_width_us']:
    t = sorted(float(row[name]) for row in rows)
    print(name, *(f'{x:.3f}' for x in (st.mean(t), st.median(t), t[math.ceil(.99*len(t))-1], t[-1])))
print('tail_B kind flat_width_us rope_width_us serve_width_us rope/serve warm_serve_rtt_us')
measurements = (root/'measurement.log').read_text().splitlines()
serve = (root/'static-serve.log').read_text()
for line in measurements:
    if not line.startswith('checkpoint '):
        continue
    tail, kind = re.search(r'tail=(\d+) kind=(\w+)', line).groups()
    pairs = re.findall(r'rope/flat_us=([\d.]+)/([\d.]+)', line)
    rope, flat = (st.mean(map(float, v)) for v in zip(*pairs))
    kernel, rtt = map(float, re.search(rf'serve tail={tail} kind={kind} .*?width_kernel_us=([\d.]+) warm_rtt_us=([\d.]+)', serve).groups())
    print(tail, kind, *(f'{x:.3f}' for x in (flat, rope, kernel, rope/kernel, rtt)))
