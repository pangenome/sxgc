#!/usr/bin/env python3
"""Canonical 100 MB row-stream gate (no row spool).

The independent libdivsufsort+Kasai oracle and the production pfp_rows
stream are hashed while streaming.  With --tools they must have the same
SHA-256 and exact 12*(N+1) byte extent; with no --tools this reduces to the
independent oracle and its frozen digest.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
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


def run_capture(cmd, log_path, time_path=None):
    if time_path:
        cmd = ['/usr/bin/time', '-f', 'wall=%e user=%U system=%S maxrss_KiB=%M',
               '-o', str(time_path), *map(str, cmd)]
    with open(log_path, 'wb') as log:
        p = subprocess.run(list(map(str, cmd)), stdout=subprocess.PIPE, stderr=log)
    if p.returncode:
        raise SystemExit(f'command failed rc={p.returncode}: {cmd}\nsee {log_path}')
    return p.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--raw', type=Path, required=True)
    ap.add_argument('--columns', type=Path, required=True,
                    help='retained builder columns: parse.u64 phrases.ref inverse vocab')
    ap.add_argument('--oracle', type=Path, required=True)
    ap.add_argument('--tools', type=Path, help='directory containing production pfp_rows')
    ap.add_argument('--cpus', default='44-47')
    ap.add_argument('--workers', default='2')
    ap.add_argument('--grant', default=str(256 << 20))
    ap.add_argument('--cap', default='200001006')
    ap.add_argument('--receipt-dir', type=Path)
    a = ap.parse_args()
    assert a.raw.stat().st_size == N, a.raw.stat().st_size
    assert sha_file(a.raw) == RAW_SHA
    for name, want in COL_SHA.items():
        assert sha_file(a.columns / name) == want, name
    work = Path(tempfile.mkdtemp(prefix='row-stream-100m-'))
    try:
        oracle_log = work / 'oracle.log'
        oracle_time = work / 'oracle.time'
        oracle_stdout = run_capture([a.oracle, a.raw], oracle_log, oracle_time)
        (work / 'oracle.stdout').write_bytes(oracle_stdout)
        line = oracle_stdout.decode().strip()
        fields = dict(re.findall(r'(\w+)=([^\s]+)', line))
        assert int(fields['rows']) == N + 1 and int(fields['row_bytes']) == 12 * (N + 1), line
        assert fields['sha256'] == ROW_SHA, line
        print(f'PASS independent 100MB oracle {line}', flush=True)
        result = {'raw_sha256': RAW_SHA, 'n': N, 'rows': N + 1,
                  'row_bytes': 12 * (N + 1), 'oracle_row43_sha256': fields['sha256'],
                  'oracle_time': oracle_time.read_text().strip(), 'columns': COL_SHA}
        if a.tools:
            cols = work / 'columns'
            cols.mkdir()
            for name in COL_SHA:
                shutil.copyfile(a.columns / name, cols / name)
            cmd = [a.tools / 'pfp_rows', a.raw, cols, a.workers, a.grant, a.cap]
            if a.cpus:
                cmd = ['taskset', '-c', a.cpus, *cmd]
            prod_log = work / 'pfp_rows.log'
            prod_time = work / 'pfp_rows.time'
            env = dict(os.environ, XSA_PFP_KEEP_COLUMNS='1', OMP_NUM_THREADS=a.workers)
            with open(prod_log, 'wb') as log:
                full = ['/usr/bin/time', '-f', 'wall=%e user=%U system=%S maxrss_KiB=%M',
                        '-o', str(prod_time), *map(str, cmd)]
                p = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=log, env=env)
                h = hashlib.sha256()
                size = 0
                while chunk := p.stdout.read(1 << 20):
                    h.update(chunk)
                    size += len(chunk)
                p.stdout.close()
                assert p.wait() == 0, prod_log.read_text()[-4000:]
            digest = h.hexdigest()
            assert size == 12 * (N + 1), size
            assert digest == fields['sha256'], (digest, fields['sha256'])
            assert sorted(x.name for x in cols.iterdir()) == sorted(COL_SHA), 'row stream consumed its resume columns'
            tail = prod_log.read_text(errors='replace').splitlines()
            rows_line = next(x for x in tail if x.startswith('PFP_ROWS '))
            assert f'rows={N + 1} ' in rows_line, rows_line
            result.update(production_row43_sha256=digest, production_time=prod_time.read_text().strip(),
                           production_counters=rows_line)
            print(f'PASS production 100MB pfp_rows sha256={digest} bytes={size} exact', flush=True)
            print(rows_line, flush=True)
        print('PASS 100MB row digest gate (no row file written)', flush=True)
        if a.receipt_dir:
            a.receipt_dir.mkdir(parents=True, exist_ok=True)
            for p in work.iterdir():
                if p.is_file():
                    shutil.copyfile(p, a.receipt_dir / p.name)
            (a.receipt_dir / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    finally:
        shutil.rmtree(work)


if __name__ == '__main__':
    main()
