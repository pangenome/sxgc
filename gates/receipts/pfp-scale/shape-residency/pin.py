#!/usr/bin/env python3
"""Run on CPUs 48-51: pin.py RELEASE_XSA real-v10-map100-S4bZm0/inputs EMPTY_OUTPUT_DIR."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys

binary, inputs, dest = (Path(p).resolve() for p in sys.argv[1:])
pin = 'ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c'
assert os.sched_getaffinity(0) == set(range(48,52))
assert (inputs/'raw').stat().st_size == 100000503
assert dest.is_dir() and not list(dest.iterdir())
for arm in ('default', 'chi', 'lift', 'vocab', 'resident-lift'):
    root = dest/arm
    root.mkdir()
    scratch, product = root/'scratch', root/'index'
    scratch.mkdir()
    env = {k:v for k,v in os.environ.items() if k not in ('XSA_FINISH_CHI_BUCKETS','XSA_PFP_LIFT_BUCKETS')}
    if arm == 'chi': env['XSA_FINISH_CHI_BUCKETS'] = '1'
    if arm == 'lift': env['XSA_PFP_LIFT_BUCKETS'] = '1'
    def build(memory, stop_at=None):
        argv = [binary, 'build', '--pfp', inputs/'raw', '--docs-map', inputs/'map', '-T', scratch,
                '-o', product, '-v', '-j', '4', '-m', memory, '--consumers', '4']
        if arm == 'vocab': argv.append('--vocab=buckets')
        with (root/'build.log').open('a') as log, subprocess.Popen(argv, env=env, stderr=subprocess.PIPE, text=True) as child:
            stopped = False
            for line in child.stderr:
                log.write(line)
                if stop_at and line.startswith(f'PFP_GRANT stage={stop_at} '):
                    child.terminate()  # only this exact PID; wait before reissue
                    stopped = True
            rc = child.wait()
            assert (stopped,rc) == ((True,143) if stop_at else (False,0)), (root,rc)
    if arm in ('lift','resident-lift'):
        # No recursive-depth switch. The 2G kernel otherwise sorts directly.
        # Adopt the 2G parse, qualify JUST rank at 128M, then adopt rank at 2G.
        build('2G','rank')
        build('128M','vocab')
    build('2G')
    with product.open('rb') as f:
        sha = hashlib.file_digest(f, 'sha256').hexdigest()
    assert sha == pin, (root,sha)
    journal, = scratch.glob('.xsa-pfp-*/checkpoint.journal')
    lines = [s for s in journal.read_text().splitlines() if s.startswith('XSA_SHAPE ')]
    choices = {f[1].split('=')[1]: (f[2].split('=')[1],f[5].split('=')[1]) for f in (s.split() for s in lines)}
    expected = {site: ('buckets','forced_buckets') if site == arm else ('resident','footprint_fits_grant')
                for site in ('vocab','chi')}
    if arm in ('lift','resident-lift'):
        expected['lift'] = ('buckets','forced_buckets') if arm == 'lift' else ('resident','footprint_fits_grant')
    assert choices == expected and len(choices) == len(lines), (arm,choices,expected)
    print(f'{arm}: {sha} ({product.stat().st_size} bytes)\n'+'\n'.join(lines), flush=True)
