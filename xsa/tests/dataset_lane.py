#!/usr/bin/env python3
"""THE DATASET LANE GATES (a)-(d): degenerate inputs and --dataset.

The manual nameless XSEP reference must have exactly the same base members;
file/directory/dataset sources add m16. Check the names independently from the
writer, the public matches output, and a count disagreement with valid CRCs.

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
import zlib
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


def members(data):
    count, = struct.unpack_from('<I', data, 32)
    return {m[0]: m for m in struct.iter_unpack('<IIQQQII', data[-40 * count:])}


def check_additive(named, raw, names):
    new, old = named.read_bytes(), raw.read_bytes()
    nm, om = members(new), members(old)
    assert set(nm) - {16} == set(om) and 16 not in om
    # All base directory fields (including offsets, codec and checksum), all
    # bytes including inter-member padding, and all fixed header fields.
    assert all(nm[k] == om[k] for k in om)
    end = len(old) - 40 * len(om)
    assert new[64:end] == old[64:end]
    assert new[:32] == old[:32] and new[48:56] == old[48:56] and new[60:64] == old[60:64]
    _, codec, at, size, docs, crc, reserved = nm[16]
    assert codec == 16 and at == end and docs == len(names) and reserved == 0
    blob = new[at:at+size]
    count, = struct.unpack_from('<Q', blob)
    assert count == docs and zlib.crc32(blob) == crc
    offsets = struct.unpack_from(f'<{count+1}Q', blob, 8)
    payload = blob[16 + count*8:]
    assert offsets[0] == 0 and [payload[a:b] for a, b in zip(offsets, offsets[1:])] == names
    assert payload[offsets[-1]:] == bytes((-offsets[-1]) % 8)
    assert len(new) - len(old) == 40 + size
    print(f'{named.name} names={names!r} bytes={size} named={sha(named)} raw={sha(raw)}')


# ---------------------------------------------------------------- gate (a)
single = WORK / 'single.txt'
single.write_bytes(b'hello world, hello tape reader\n' * 7)
a_out = WORK / 'a.sxi2'
run([XSA, 'build', '--input', single, '-T', WORK / 'a-scratch', '-o', a_out, *OPTS])
ref_map = hand_map(WORK / 'a-map', [0], single.stat().st_size)
ref_a = WORK / 'a-ref.sxi2'
run([XSA, 'build', '--pfp', single, '--docs-map', ref_map,
     '-T', WORK / 'a-ref-scratch', '-o', ref_a, *OPTS])
check_additive(a_out, ref_a, [os.fsencode(single.name)])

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
check_additive(b_out, ref_b, [os.fsencode(n) for n in order])
stats = run([XSA, 'stats', '--sxi', b_out]).stdout
assert 'member=16 count=3 bytes=56 ' in stats and 'document_names=3 bytes=56' in stats
journal, = (WORK / 'b-scratch').glob('.xsa-pfp-*/checkpoint.journal')
assert 'names_count=3;names_bytes=56' in journal.read_text()
for ix, want in [(ref_b, 'doc 1, +0'), (b_out, '2.txt:0')]:
    matches = run([XSA, 'matches', ix, '--doc', '1', '--corpus', WORK/'b-corpus.bin']).stdout
    assert any(line.startswith('MATCH ') and f'location={want}' in line for line in matches.splitlines()), matches

# Lie in both count fields and repair the checksums: this must be a named
# semantic refusal, not a CRC failure (in both the query and the stats reader).
broken = bytearray(b_out.read_bytes())
entries = members(broken)
_, _, at, size, _, _, _ = entries[16]
dir_start = len(broken) - 40 * len(entries)
entry_at = dir_start + 40 * list(entries).index(16)
struct.pack_into('<Q', broken, at, 2)
struct.pack_into('<Q', broken, entry_at+24, 2)
struct.pack_into('<I', broken, entry_at+32, zlib.crc32(broken[at:at+size]))
struct.pack_into('<I', broken, 56, 0)
struct.pack_into('<I', broken, 56, zlib.crc32(broken[:64] + broken[dir_start:]))
bad_names = WORK/'bad-names.sxi2'
bad_names.write_bytes(broken)
for cmd in [['stats', '--sxi', bad_names], ['query', bad_names, '--count', 'first']]:
    msg = run([XSA, *cmd], ok=False).stderr
    assert 'm16 names count 2' in msg and 'm15 document count 3' in msg, msg
# A mismatched source must not be published either. A refusal reached after
# emission cannot modify the previous output inode in the reused scratch.
(b_map/'names.tsv').write_bytes(b'0\tfirst\n1\tsecond\n')
wrong = WORK/'wrong-count.sxi2'
msg = run([XSA, 'build', '--pfp', WORK/'b-corpus.bin', '--docs-map', b_map,
           '-T', WORK/'b-ref-scratch', '-o', wrong, *OPTS], ok=False).stderr
assert 'm16 names count 2' in msg and 'm15 document count 3' in msg, msg
assert not wrong.exists()
check_additive(b_out, ref_b, [os.fsencode(n) for n in order])
(b_map/'names.tsv').unlink()
print('stats, journal, named/unnamed matches and valid-CRC count tamper OK')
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

# An external dataset's names are byte strings, not UTF-8 text. Preserve
# empty names, extra TAB, CR and non-UTF8 bytes after the indexed TSV prefix.
raw_names = [b'', b'chr\xff\t', b' spaced \r']
(ds/'names.tsv').write_bytes(b''.join(str(i).encode() + b'\t' + name + b'\n'
                                   for i, name in enumerate(raw_names)))
new_out = WORK/'raw-names.sxi2'
cmd = [XSA, 'build', '--dataset', ds, '-T', WORK/'c-scratch', '-o', new_out, *OPTS]
assert 'RESUME_INPUT_CHANGED stage=emit' in run(cmd, ok=False).stderr
run([*cmd, '--no-resume'])
check_additive(new_out, ref_b, raw_names)
check('published old inode unchanged after rename', c_out, b_out)

print(f'dataset lane gates (a)-(d) passed; wall_s={time.monotonic() - start:.3f}')
