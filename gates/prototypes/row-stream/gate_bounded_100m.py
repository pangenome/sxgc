#!/usr/bin/env python3
"""Canonical 100 MB bounded-order gate (no row spool).

The production planner (job_dump, a test-only fixture stage) writes one
(job header, descriptor slice) record per range.  row_stream consumes the
ranges in that order and keeps only one job's descriptors resident.  The
1.2 GB row stream is hashed through a pipe; no row file is written.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

N = 100_000_503
RAW_SHA = '3c965f581b46ba72abfd7fee7a0ce2efac5a61cd4dc5725e9253dcebcccc2383'
ROW_SHA = 'a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3'
COL_SHA = {
    'parse.u64': 'b4bcc90bfd6be0d4101e0229642c629f0bbccd254b02a71b402fac3383ed6c9e',
    'phrases.ref': '0cf9e7a604dbd066e187181fa445c6874d2d7cac7594f34c18773b4021fd72fc',
    'inverse': 'afc938c0a1e96a62a2a6159fa119546a919b3042f8820847c207890bc9cafe67',
    'vocab': '4c1799b57441ca9e9c81a7375238d7caeabee9ed26a1d6e79e4a2411630abb19',
}


def sha_file(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def run_timed(cmd, log_path, time_path, env=None, stdout=None):
    with open(log_path, 'wb') as log:
        full = ['/usr/bin/time', '-f', 'wall=%e user=%U system=%S maxrss_KiB=%M',
                '-o', str(time_path), *map(str, cmd)]
        p = subprocess.run(full, stdout=stdout, stderr=log, env=env)
    if p.returncode:
        raise SystemExit(f'command failed rc={p.returncode}: {cmd}\nsee {log_path}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--raw', type=Path, required=True)
    ap.add_argument('--columns', type=Path, required=True)
    ap.add_argument('--job-dump', type=Path, required=True)
    ap.add_argument('--row-stream', type=Path, required=True)
    ap.add_argument('--jobs', type=Path, help='reuse an existing /tmp job fixture')
    ap.add_argument('--cpus', default='44-47')
    ap.add_argument('--workers', default='2')
    ap.add_argument('--grant', default=str(256 << 20))
    ap.add_argument('--cap', default='200001006')
    ap.add_argument('--receipt-dir', type=Path)
    a = ap.parse_args()
    assert a.raw.stat().st_size == N
    assert sha_file(a.raw) == RAW_SHA
    for name, want in COL_SHA.items():
        assert sha_file(a.columns / name) == want, name
    work = Path(tempfile.mkdtemp(prefix='row-stream-bounded-100m-'))
    try:
        cols = work / 'columns'
        cols.mkdir()
        for name in COL_SHA:
            shutil.copyfile(a.columns / name, cols / name)
        jobs = a.jobs or work / 'jobs.bin'
        job_time = work / 'job_dump.time'
        if not a.jobs:
            cmd = [a.job_dump, a.raw, cols, a.workers, a.grant, a.cap, jobs]
            if a.cpus:
                cmd = ['taskset', '-c', a.cpus, *cmd]
            env = dict(os.environ, OMP_NUM_THREADS=a.workers)
            run_timed(cmd, work / 'job_dump.log', job_time, env=env)
        # The row stream is never spooled.  stdout is a pipe into SHA-256.
        env = dict(os.environ, ROW_STREAM_JOBS=str(jobs), ROW_STREAM_NO_CERTIFY='1')
        cmd = [a.row_stream, a.raw, cols, '/dev/stdout']
        if a.cpus:
            cmd = ['taskset', '-c', a.cpus.split('-')[0], *cmd]
        h = hashlib.sha256()
        size = 0
        with open(work / 'bounded.log', 'wb') as log:
            full = ['/usr/bin/time', '-f', 'wall=%e user=%U system=%S maxrss_KiB=%M',
                    '-o', str(work / 'bounded.time'), *map(str, cmd)]
            p = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=log, env=env)
            while chunk := p.stdout.read(1 << 20):
                h.update(chunk)
                size += len(chunk)
            p.stdout.close()
            assert p.wait() == 0, (work / 'bounded.log').read_text()[-4000:]
        digest = h.hexdigest()
        assert size == 12 * (N + 1), size
        assert digest == ROW_SHA, (digest, ROW_SHA)
        line = next(x for x in (work / 'bounded.log').read_text().splitlines()
                    if x.startswith('ROW_STREAM '))
        fields = dict(re.findall(r'(\w+)=([^\s]+)', line))
        assert int(fields['rows']) == N + 1
        assert int(fields['descriptors']) == 95_434_516
        assert int(fields['jobs']) == 96
        assert int(fields['exact_jobs']) == 0
        assert int(fields['formula_mismatch']) == 0
        assert int(fields['inverse_writes']) == 0
        assert int(fields['row_bytes']) == 12 * (N + 1)
        assert int(fields['within_group_backsteps']) == 0
        assert int(fields['within_union_backsteps']) == 0
        jd = (work / 'job_dump.log').read_text() if not a.jobs else ''
        if jd:
            jline = next(x for x in jd.splitlines() if x.startswith('JOB_DUMP '))
            assert 'descriptors=95434516' in jline and 'jobs=96' in jline, jline
            assert 'exact_jobs=0' in jline and 'scans=0' in jline, jline
        else:
            jline = 'reused fixture: ' + str(a.jobs)
        print(f'PASS bounded 100MB sha256={digest} bytes={size} rows={N + 1} exact', flush=True)
        print(line, flush=True)
        result = {
            'raw_sha256': RAW_SHA, 'n': N, 'rows': N + 1, 'row_bytes': size,
            'bounded_row43_sha256': digest, 'oracle_row43_sha256': ROW_SHA,
            'bounded_time': (work / 'bounded.time').read_text().strip(),
            'job_dump_time': job_time.read_text().strip() if job_time.exists() else 'reused fixture',
            'job_dump': jline,
            'bounded_counters': line,
            'jobs_fixture_bytes': jobs.stat().st_size,
            'jobs_fixture_sha256': sha_file(jobs),
            'descriptors_resident_bound': int(fields['max_job_descriptors']),
            'descriptor_slice_bytes_bound': 16 * int(fields['max_job_descriptors']),
            'descriptor_fixture_bytes': int(fields['descriptor_bytes']),
            'columns': COL_SHA,
        }
        if a.receipt_dir:
            a.receipt_dir.mkdir(parents=True, exist_ok=True)
            for name in ('job_dump.log', 'job_dump.time', 'bounded.log', 'bounded.time'):
                p = work / name
                if p.exists():
                    shutil.copyfile(p, a.receipt_dir / name)
            (a.receipt_dir / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    finally:
        shutil.rmtree(work)


if __name__ == '__main__':
    main()