#!/usr/bin/env python3
"""Time the unmodified static server's actual 1024-step width kernel and check each reply."""
import csv
import json
from pathlib import Path
import re
import signal
import statistics
import struct
import subprocess as sp
import sys
import time

xsa = str(Path(sys.argv[1]).resolve())
signal.alarm(480)
root = Path.cwd()  # the run's private scratch
text = Path('session.bin').read_bytes()
assert 0xff not in text and len(text) == 2500000 + 65536
with open('checkpoints.csv') as f:
    rows = list(csv.DictReader(f))
with open('hit-fields.csv') as f:
    hits = list(csv.DictReader(f))
for tail in (4, 4096, 32768, 65536):
    raw, ix = root / f'prefix-{tail}', root / f'index-{tail}.sxi2'
    raw.write_bytes(text[:2500000 + tail])
    build = [xsa, 'build', '--input', str(raw), '-o', str(ix), '-T', str(root/f'build-{tail}'), '-j', '2', '-m', '256M']
    print('BUILD', *build, flush=True)
    with open(f'build-{tail}.log', 'wb') as log:
        sp.run(build, stdout=log, stderr=sp.STDOUT, timeout=100, check=True)
    for kind in ('sampled', 'shared', 'recent'):
        batch = []
        for r in rows:
            if int(r['tail']) != tail or r['kind'] != kind:
                continue
            p = int(r['pos']); q = text[p:p+1024]
            # Only the K-byte rung is valid. Absent leading byte empties the
            # mandatory full histogram *after* the valid suffix has been searched.
            body = struct.pack('<BBIQ', 1, 1, len(q), 0) + b'\xff' + q
            batch.append((struct.pack('<I', 0x80000000 | len(body)) + body, int(r['width'])))
        assert len(batch) == 64
        logname = f'serve-{tail}-{kind}.log'
        with open(logname, 'wb') as log, sp.Popen(
            ['taskset', '-c', '32', xsa, 'branches', str(ix), '--cross-doc', '--serve', '-j', '1', '-k', '8'],
            stdin=sp.PIPE, stdout=sp.PIPE, stderr=log,
        ) as proc:
            times = []; rid = 0
            try:
                for trial in range(6):
                    elapsed = 0
                    for wire, width in batch:
                        start = time.perf_counter_ns()
                        proc.stdin.write(wire); proc.stdin.flush()
                        size, = struct.unpack('<I', proc.stdout.read(4))
                        payload = proc.stdout.read(size)
                        elapsed += time.perf_counter_ns() - start
                        assert len(payload) == size and struct.unpack_from('<6QH', payload) == (rid, 0, 0, 0, 0, 0, 0)
                        assert payload[50:51] == b'\t'
                        rung, = json.loads(payload[51:])['ladder']
                        assert set(rung) == {'d', 'l', 'r', 'width'} and rung['d'] == 1024
                        assert rung['r']-rung['l'] == rung['width'] == width and width > 0
                        rid += 1
                    times.append(elapsed/len(batch)/1000)
                proc.stdin.close(); assert proc.wait(timeout=20) == 0
            finally:
                if proc.poll() is None:
                    proc.kill()
        stats = next(l for l in Path(logname).read_text().splitlines() if l.startswith('BRANCH_STATS '))
        values = dict(re.findall(r'(\w+)=([\d.]+)', stats))
        assert int(values['contexts']) == rid and int(values['rank_steps']) == int(values['lf_steps']) == 0
        assert int(values['serve_rank_calls']) == 2*1024*rid
        print(stats)
        print(f'serve tail={tail} kind={kind} k=1024 responses={rid} width_kernel_us={values["search_us_per_context"]} '
              f'warm_rtt_us={statistics.median(times[1:]):.3f} all_batch_rtt_us=' + ','.join(f'{v:.3f}' for v in times), flush=True)
    # Differential test of actual legacy fields, including the forward row
    # numbers. This is not a timed dynamic server or a miss/ladder adapter.
    wire = bytearray(); expected = bytearray(); long_us = []
    counts = dict(eof=0, other=0, empty_context=0)
    for i, row in enumerate(r for r in hits if int(r['tail']) == tail):
        k, pos, lo, hi, eof, other, nb = (int(row[key]) for key in ('k', 'pos', 'l', 'r', 'eof', 'other', 'nb'))
        wire += struct.pack('<I', k) + text[pos:pos+k]
        expected += struct.pack('<I6QH', 50+9*nb, i, lo, hi, hi-lo, eof, other, nb)
        for j in range(nb):
            expected += struct.pack('<BQ', int(row[f'b{j}']), int(row[f'c{j}']))
        counts['eof'] += eof > 0; counts['other'] += other > 0; counts['empty_context'] += k == 0
        if k == 1024:
            long_us.append(float(row['fields_us']))
    with open(f'serve-{tail}-fields.log', 'wb') as log:
        result = sp.run(['taskset', '-c', '32', xsa, 'branches', str(ix), '--cross-doc', '--serve', '-j', '1', '-k', '2'],
                        input=wire, stdout=sp.PIPE, stderr=log, check=True, timeout=40)
    assert result.stdout == expected and len(long_us) == 32 and all(counts.values())
    print(f'legacy_fields tail={tail} frames={i+1} wire_equal=1 nonzero={counts} '
          f'k1024_rope_fields_median_us={statistics.median(long_us):.3f}', flush=True)
