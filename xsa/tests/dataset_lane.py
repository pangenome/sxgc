#!/usr/bin/env python3
"""THE DATASET LANE GATES (a)-(d): degenerate inputs and --dataset.

Byte identity is the gate everywhere: each lane must produce the SAME
container sha as the manual reference (a hand-written XSEP map built through
the explicit --pfp RAW --docs-map contract, which gate (e) separately pins).

  (a) --input FILE == hand-written single-doc XSEP build of the same bytes
  (b) --input DIR  == manual cat-in-sorted-order + hand-written XSEP build;
      names.tsv matches the filenames in order
  (c) --dataset DIR (hand-built for the same fixture) == (b)
  (d) a tampered MANIFEST (corpus sha flipped) is REFUSED naming both the
      recorded and the actual sha

Usage: dataset_lane.py PATH/TO/xsa
"""
import hashlib
import json
import os
import struct
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

XSA = Path(sys.argv[1]).resolve()
ENV = os.environ.copy()
ENV.pop('XSA_SA_STRIDE', None)  # the default stride, the one the pins encode
WORK = Path(tempfile.mkdtemp(prefix='xsa-dataset-gate-'))
OPTS = ['-j', '1', '-m', '256M', '--shards', '1']
start = time.monotonic()


def run(argv, *, ok=True, timeout=180):
    r = sp.run(argv, capture_output=True, text=True, env=ENV, timeout=timeout)
    assert (r.returncode == 0) == ok, (argv, r.returncode, r.stdout, r.stderr)
    return r


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def xsep(starts, corpus_bytes, stride=1):
    """The hand-written reference map: XSEP v1, one absolute anchor per
    stride-th document."""
    docs = len(starts)
    anchors = [s for i, s in enumerate(starts) if i % stride == 0]
    b = struct.pack('<4sIII4Q', b'XSEP', 1, 0, stride, docs, corpus_bytes,
                    len(anchors), 0)
    prev = 0
    for s in starts:
        b += struct.pack('<I', s - prev)
        prev = s
    for s in anchors:
        b += struct.pack('<Q', s)
    return b


def hand_map(d, starts, corpus_bytes):
    d.mkdir(parents=True, exist_ok=True)
    (d / 'seps.bin').write_bytes(xsep(starts, corpus_bytes))
    return d


def check(tag, a, b):
    assert sha(a) == sha(b), f'{tag}: {sha(a)} != {sha(b)} ({a} vs {b})'
    print(f'{tag}: sha256={sha(a)} OK')


# ---------------------------------------------------------------- gate (a)
single = WORK / 'single.txt'
single.write_bytes(b'hello world, hello tape reader\n' * 7)
a_out = WORK / 'a.sxi2'
run([XSA, 'build', '--input', single, '-T', WORK / 'a-scratch', '-o', a_out, *OPTS])
ref_map = hand_map(WORK / 'a-map', [0], single.stat().st_size)
ref_a = WORK / 'a-ref.sxi2'
run([XSA, 'build', '--pfp', single, '--docs-map', ref_map,
     '-T', WORK / 'a-ref-scratch', '-o', ref_a, *OPTS])
check('gate-a single-file == hand-written single-doc XSEP', a_out, ref_a)

# ---------------------------------------------------------------- gate (b)
files = WORK / 'three'
files.mkdir()
# file-name BYTE order: '10.txt' < '2.txt' < 'a.txt' (not numeric, not locale)
(files / '2.txt').write_bytes(b'second document bytes\n' * 3)
(files / 'a.txt').write_bytes(b'third: the a-file\n')
(files / '10.txt').write_bytes(b'first by byte order: one zero\n' * 2)
order = sorted(p.name for p in files.iterdir())
assert order == ['10.txt', '2.txt', 'a.txt'], order
b_out = WORK / 'b.sxi2'
run([XSA, 'build', '--input', files, '-T', WORK / 'b-scratch', '-o', b_out, *OPTS])
corpus = b''.join((files / n).read_bytes() for n in order)
starts, off = [], 0
for n in order:
    starts.append(off)
    off += (files / n).stat().st_size
b_map = hand_map(WORK / 'b-map', starts, len(corpus))
(WORK / 'b-corpus.bin').write_bytes(corpus)
ref_b = WORK / 'b-ref.sxi2'
run([XSA, 'build', '--pfp', WORK / 'b-corpus.bin', '--docs-map', b_map,
     '-T', WORK / 'b-ref-scratch', '-o', ref_b, *OPTS])
check('gate-b dir == cat-in-sorted-order + hand-written XSEP', b_out, ref_b)
# names.tsv matches the filenames in order
b_ds = next((WORK / 'b-scratch').glob('.xsa-dataset-*'))
names = (b_ds / 'names.tsv').read_text().splitlines()
assert names == [f'{i}\t{n}' for i, n in enumerate(order)], names
print(f'gate-b names.tsv: {names} OK')
assert (b_ds / 'corpus.bin').read_bytes() == corpus

# ---------------------------------------------------------------- gate (c)
ds = WORK / 'hand-dataset'
ds.mkdir()
(ds / 'corpus.bin').write_bytes(corpus)
(ds / 'seps.bin').write_bytes(xsep(starts, len(corpus), stride=64))
(ds / 'names.tsv').write_text(''.join(f'{i}\t{n}\n' for i, n in enumerate(order)))
manifest = {
    'tool': 'hand-built fixture',
    'manifest_version': 1,
    'kind': 'directory',
    'sources': [{'path': str(files / n), 'sha256': sha(files / n),
                 'bytes': (files / n).stat().st_size} for n in order],
    'doc_count': 3,
    'names_count': 3,
    'corpus_bin': {'bytes': len(corpus), 'sha256': sha(WORK / 'b-corpus.bin')},
}
(ds / 'MANIFEST.json').write_text(json.dumps(manifest, indent=2) + '\n')
c_out = WORK / 'c.sxi2'
run([XSA, 'build', '--dataset', ds, '-T', WORK / 'c-scratch', '-o', c_out, *OPTS])
check('gate-c --dataset == (b)', c_out, b_out)

# ---------------------------------------------------------------- gate (d)
tam = WORK / 'tampered-dataset'
tam.mkdir()
for piece in ['corpus.bin', 'seps.bin', 'names.tsv', 'MANIFEST.json']:
    (tam / piece).write_bytes((ds / piece).read_bytes())
bad = json.loads((tam / 'MANIFEST.json').read_text())
actual = sha(ds / 'corpus.bin')
assert actual == bad['corpus_bin']['sha256']
bad['corpus_bin']['sha256'] = ('0' if actual[0] != '0' else '1') + actual[1:]
(tam / 'MANIFEST.json').write_text(json.dumps(bad, indent=2) + '\n')
refusal = run([XSA, 'build', '--dataset', tam, '-T', WORK / 'd-scratch',
               '-o', WORK / 'd.sxi2', *OPTS], ok=False).stderr
assert actual in refusal and bad['corpus_bin']['sha256'] in refusal, refusal
assert 'corpus.bin' in refusal and 'MANIFEST.json' in refusal, refusal
print(f'gate-d tamper refusal names both shas: OK')
assert not (WORK / 'd.sxi2').exists()

# Missing piece refused BY NAME (the contract's other half).
miss = WORK / 'missing-piece'
miss.mkdir()
for piece in ['corpus.bin', 'seps.bin', 'names.tsv']:
    (miss / piece).write_bytes((ds / piece).read_bytes())
r = run([XSA, 'build', '--dataset', miss, '-T', WORK / 'd-scratch',
         '-o', WORK / 'd2.sxi2', *OPTS], ok=False).stderr
assert 'MANIFEST.json' in r and 'missing' in r, r
print('gate-d missing MANIFEST.json refused by name: OK')

# The two-sources refusals name both flags.
r = run([XSA, 'build', '--input', files, '--docs-map', b_map,
         '-T', WORK / 'd-scratch', '-o', WORK / 'd3.sxi2', *OPTS], ok=False).stderr
assert '--input' in r and '--docs-map' in r, r
r = run([XSA, 'build', '--dataset', ds, '--docs-map', b_map,
         '-T', WORK / 'd-scratch', '-o', WORK / 'd4.sxi2', *OPTS], ok=False).stderr
assert '--dataset' in r and '--docs-map' in r, r
print('two-sources refusals name both flags: OK')

print(f'dataset lane gates (a)-(d) passed; wall_s={time.monotonic() - start:.3f}')
