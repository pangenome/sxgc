#!/usr/bin/env python3
"""Tiny range gate: independent whole-job ranges, all row classes.

Every fixture is compared with brute-force Python suffix rows.  The production
job_dump supplies the same bounded job contract as the 100 MB gate.  For each
fixture range_driver runs a sequential reference and independent range processes,
requires exact summary equality, concatenates the fragments, and checks every
row through test_row_stream's independent p/h/b oracle.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_row_stream import brute_rows, check_lcp_predecessor, columns
from pfp_parse import trigger


def check(driver, job_dump, row_ranges, text, label, grant, ranges):
    with tempfile.TemporaryDirectory(prefix='row-ranges-tiny-') as td:
        d = Path(td)
        raw = d / 'raw'
        raw.write_bytes(text)
        cols = d / 'columns'
        cols.mkdir()
        for name, data in columns(text).items():
            (cols / name).write_bytes(data)
        jobs = d / 'jobs.bin'
        env = dict(os.environ, OMP_NUM_THREADS='1')
        jd = subprocess.run([job_dump, raw, cols, '1', str(grant), str(grant), jobs],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert jd.returncode == 0, jd.stderr.decode()
        expected = brute_rows(text)
        check_lcp_predecessor(text, expected, label + ' expected')
        out = d / 'work'
        cmd = [sys.executable, driver, '--raw', str(raw), '--columns', str(cols),
               '--jobs', str(jobs), '--row-ranges', str(row_ranges),
               '--workers', '4', '--ranges', str(ranges),
               '--work-dir', str(out), '--expected-sha', hashlib.sha256(expected).hexdigest(),
               '--vm-gib', '1', '--cpus', '']
        p = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert p.returncode == 0, (label, p.stdout.decode(), p.stderr.decode())
        result = json.loads((out / 'result.json').read_text())
        assert result['rows'] == len(text) + 1
        assert result['row_bytes'] == 12 * (len(text) + 1)
        assert result['sha256'] == hashlib.sha256(expected).hexdigest()
        assert result['extra_row_spool_bytes'] == 0
        assert all(s['sha256'] for s in result['worker_summaries'])
        assert all(s['carry_out_key'] == s['last_group_key']
                   for s in result['worker_summaries'])
        jobs_line = next(x for x in jd.stderr.decode().splitlines()
                         if x.startswith('JOB_DUMP '))
        print(f'PASS {label} ranges={result["ranges"]} workers=4 rows={result["rows"]} '
              f'runs={result["global_runs"]} sha256={result["sha256"]}')
        print('  ' + jobs_line)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--row-ranges', type=Path, required=True)
    ap.add_argument('--job-dump', type=Path, required=True)
    a = ap.parse_args()
    cases = [
        ('one', b'x', 64 << 20),
        ('nul-high', bytes([255, 0, 30]), 64 << 20),
        ('dense-a', b'a' * 129, 64 << 20),
        ('dense-comma', b',' * 135, 64 << 20),
        ('overlap', (b'a' + b'b' * 15) * 5 + b'Z', 64 << 20),
        ('random', random.Random(733).randbytes(8192).replace(b'\xff', b'\x00'), 64 << 20),
    ]
    tr = next(i.to_bytes(8, 'big') for i in range(1000) if trigger(i.to_bytes(8, 'big')))
    cases.append(('shared-representatives',
                  b''.join(tr + bytes([i]) + b'common-tail!' for i in range(1, 64)) + tr,
                  64 << 20))
    cases.append(('equality-window',
                  b''.join(tr + i.to_bytes(3, 'big') + b'common-tail!'
                           for i in range(1, 513)) + tr,
                  2_987_000))
    tail = bytes(random.Random(83).choice(b'jklmnop') for _ in range(3500))
    cases.append(('dense-ties', b'aaacdbbe' + tail + b'aaacdbbe' + tail[200:600] + b'aaa',
                  64 << 20))
    for label, text, grant in cases:
        check(HERE / 'range_driver.py', a.job_dump, a.row_ranges, text, label,
              grant, 12 if label == 'equality-window' else 5)
    print(f'PASS all {len(cases)} tiny range fixtures (workers=4, independent references)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
