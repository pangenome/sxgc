#!/usr/bin/env python3
"""Real gate: XSA real-v10-map100-S4bZm0/inputs fresh-result-directory."""
import hashlib
import json
from pathlib import Path
import os
import shlex
import subprocess
import sys

repo = Path(__file__).resolve().parents[2]
xsa, inputs, out = map(lambda s: Path(s).resolve(), sys.argv[1:])
assert inputs.name == 'inputs' and inputs.parent.name == 'real-v10-map100-S4bZm0'
full = inputs/'raw'
assert full.stat().st_size == 100_000_503
oracle = json.loads((repo/'gates/receipts/machine-law/typed-tape-bridge-proof.json').read_text())['cases']
pin = subprocess.check_output(['git','grep','-h','-oE','ee8d83b1[0-9a-f]{56}','--','gates/receipts/pfp-scale/PINS.md'],cwd=repo,text=True).strip()
assert len(pin) == 64
out.mkdir()
env = dict(os.environ, XDG_CACHE_HOME=str(out/'cache'))
env.pop('XSA_PFP_TOOLS',None)
env.pop('XSA_SA_STRIDE',None)

def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def build(raw, case, knobs, ok):
    run = out/case; run.mkdir()
    args = [xsa,'build','--pfp',raw,'--docs-map',inputs/'map','-o',run/'index','-T',run/'scratch',
            '-j',min(2,len(os.sched_getaffinity(0))),'-v','--naming=typed', *knobs]
    with (run/'build.log').open('w') as log:
        log.write(shlex.join(list(map(str,args)))+'\n'); log.flush()
        p = subprocess.run(list(map(str,args)), env=env, stdout=log,stderr=subprocess.STDOUT,timeout=450)
    assert (p.returncode == 0) == ok, (run/'build.log').read_text()[-5000:]
    return run

# A grant smaller than both the canonical and the prefix high-water cannot
# start naming. A refusal is not a skipped or accidentally shipped build.
tight = build(full,'refuse-100000503',['--typed-scratch','200000000','-m','256M'],False)
log = (tight/'build.log').read_text()
assert 'typed naming does not fit scratch filesystem' in log and 'grant=200000000' in log
assert 'PFP_TYPED_SEGMENTS' not in log and not (tight/'index').exists()
assert 'need=' in log and 'memory_need=' in log and 'free=' in log
assert 'PFP_TYPED_PLAN phase=scan' in next((tight/'scratch').glob('*/checkpoint.journal')).read_text()
print('PASS refused undersized 100,000,503-byte build before scan',flush=True)

for key,n in [('full-100000503',100_000_503),('prefix-100000000',100_000_000)]:
    raw = full
    if key.startswith('prefix'):
        raw = out/'raw-prefix-100000000'
        with full.open('rb') as src, raw.open('xb') as dst:
            left = n
            while left:
                part = src.read(min(left,1<<20)); assert part
                dst.write(part); left -= len(part)
    expected = oracle[key]
    assert raw.stat().st_size == n and sha(raw) == expected['raw']['sha256']
    run = build(raw,key,['--typed-scratch','3G','-m','1G'],True)
    cols, = (run/'scratch').glob('*/columns')
    for f,binding in expected['comparisons'].items():
        assert (cols/f).stat().st_size == binding['bytes'] and sha(cols/f) == binding['oracle_sha256'], (key,f)
    product = sha(run/'index')
    if key == 'full-100000503':
        assert product == pin and (run/'index').stat().st_size == 91_598_584, product
    log = (run/'build.log').read_text()
    assert 'PFP_VOCAB_GATHER ' not in log
    assert all(log.count(f'build --pfp: typed {stage} ') == 1 for stage in ('scan','name','types','tape','vocab'))
    print(f'PASS {key}: all four shipped column hashes; container bytes={(run/"index").stat().st_size} sha256={product}',flush=True)
