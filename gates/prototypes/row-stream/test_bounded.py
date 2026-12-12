#!/usr/bin/env python3
"""Bounded-order gate: production job slices feed the exact row former.

For every tiny fixture this builds the production radix plan with job_dump,
runs row_stream in ROW_STREAM_JOBS mode (one descriptor slice resident at a
time) and compares every byte with the independent Python suffix oracle.
"""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_row_stream import brute_rows, check_lcp_predecessor, check_trace, columns, run
from pfp_parse import trigger


def check(job_dump, row_stream, tools, text, label, grant):
    with tempfile.TemporaryDirectory(prefix='row-stream-bounded-') as td:
        d = Path(td)
        raw = d / 'raw'
        raw.write_bytes(text)
        cols = d / 'columns'
        cols.mkdir()
        for name, data in columns(text).items():
            (cols / name).write_bytes(data)
        env = dict(os.environ, OMP_NUM_THREADS='1')
        jobs = d / 'jobs.bin'
        jd = run([job_dump, raw, cols, '1', str(grant), str(grant), jobs], env=env)
        out = d / 'bounded.row43'
        trace = d / 'bounded.trace.tsv'
        env = dict(os.environ, ROW_STREAM_JOBS=str(jobs))
        got_log = run([row_stream, raw, cols, out, trace], env=env).stderr
        got = out.read_bytes()
        expected = brute_rows(text)
        assert got == expected, f'{label}: bounded rows differ from independent suffix oracle'
        check_lcp_predecessor(text, got, label + ' bounded')
        fields = {}
        for key in (b'descriptors', b'jobs', b'max_job_descriptors', b'exact_jobs',
                    b'singleton_groups', b'shared_groups', b'singleton_rows', b'shared_rows',
                    b'formula_rows', b'formula_mismatch', b'exact_window_paths',
                    b'exact_window_passes', b'exact_window_rows', b'inverse_writes',
                    b'descriptor_bytes', b'successor_backsteps', b'union_successor_backsteps',
                    b'within_group_backsteps', b'within_union_backsteps'):
            fields[key.decode()] = int(got_log.split(key + b'=')[1].split()[0])
        assert fields['descriptors'] > 0
        assert fields['formula_rows'] == len(text) and fields['formula_mismatch'] == 0
        assert fields['inverse_writes'] == 0
        assert fields['jobs'] >= 1 and fields['max_job_descriptors'] <= fields['descriptors']
        assert fields['descriptor_bytes'] == 8 * fields['descriptors']
        assert fields['within_group_backsteps'] == 0
        assert fields['within_union_backsteps'] == 0
        check_trace(trace, fields['successor_backsteps'],
                    fields['union_successor_backsteps'], label + ' bounded')
        if tools:
            prod_cols = d / 'prod-columns'
            prod_cols.mkdir()
            for f in ('parse.u64', 'phrases.ref', 'inverse', 'vocab'):
                os.link(cols / f, prod_cols / f)
            penv = dict(os.environ, XSA_PFP_KEEP_COLUMNS='1', OMP_NUM_THREADS='1')
            p = run([tools / 'pfp_rows', raw, prod_cols, '1', str(grant), str(grant)], env=penv)
            assert p.stdout == expected, f'{label}: production differs'
            print(f'PASS {label} production pfp_rows exact')
        line = next(x for x in jd.stderr.splitlines() if x.startswith(b'JOB_DUMP ')).decode()
        print(f'PASS {label} bounded bytes={len(text)} rows={len(text)+1} '
              f'sha256={hashlib.sha256(got).hexdigest()} jobs={fields["jobs"]} '
              f'max_job_descriptors={fields["max_job_descriptors"]} exact_jobs={fields["exact_jobs"]}')
        print('  ' + line)
        return fields, jd.stderr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--row-stream', type=Path, required=True)
    ap.add_argument('--job-dump', type=Path, required=True)
    ap.add_argument('--tools', type=Path, help='optional directory containing production pfp_rows')
    a = ap.parse_args()
    rng_cases = [
        ('one', b'x'),
        ('nul-high', bytes([255, 0, 30])),
        ('dense-a', b'a' * 129),
        ('dense-comma', b',' * 135),
        ('overlap', (b'a' + b'b' * 15) * 5 + b'Z'),
        ('random', __import__('random').Random(733).randbytes(8192).replace(b'\xff', b'\x00')),
    ]
    total_desc = total_jobs = 0
    for label, text in rng_cases:
        f, _ = check(a.job_dump, a.row_stream, a.tools, text, label, 64 << 20)
        total_desc += f['descriptors']
        total_jobs += f['jobs']
    tr = next(i.to_bytes(8, 'big') for i in range(1000) if trigger(i.to_bytes(8, 'big')))
    text = b''.join(tr + bytes([i]) + b'common-tail!' for i in range(1, 64)) + tr
    f, _ = check(a.job_dump, a.row_stream, a.tools, text, 'shared-representatives', 64 << 20)
    total_desc += f['descriptors']
    total_jobs += f['jobs']
    assert f['shared_groups'] >= 2 and f['union_successor_backsteps'] > 0
    # At this grant the 498 identical finite-key descriptors become exact jobs;
    # the bounded former must consume that plan, not the default-grant plan.
    text = b''.join(tr + i.to_bytes(3, 'big') + b'common-tail!' for i in range(1, 513)) + tr
    f, jd_log = check(a.job_dump, a.row_stream, a.tools, text, 'equality-window', 2987000)
    total_desc += f['descriptors']
    total_jobs += f['jobs']
    assert f['exact_jobs'] > 0, f
    assert f['exact_window_rows'] == f['shared_rows'], f
    assert b'plan_exact=12' in jd_log, jd_log[-2000:]
    tail = bytes(__import__('random').Random(83).choice(b'jklmnop') for _ in range(3500))
    text = b'aaacdbbe' + tail + b'aaacdbbe' + tail[200:600] + b'aaa'
    f, _ = check(a.job_dump, a.row_stream, a.tools, text, 'dense-ties', 64 << 20)
    total_desc += f['descriptors']
    total_jobs += f['jobs']
    print(f'PASS all bounded fixtures descriptors={total_desc} jobs={total_jobs}')


if __name__ == '__main__':
    main()