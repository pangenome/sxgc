#!/usr/bin/env python3
import hashlib, struct, sys
from pathlib import Path

def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()

def artifacts(base):
    base = Path(base)
    out = {}
    for p in sorted(base.rglob('*')):
        if not p.is_file():
            continue
        rel = p.relative_to(base).as_posix()
        if rel.startswith(('fragments/', 'logs/', 'state/')):
            continue
        if rel.endswith(('.stderr', '.stdout', '.log')):
            continue
        if rel in ('journal.json', 'groups.ndjson'):
            continue
        out[rel] = p
    return out

def members(path):
    b = Path(path).read_bytes()
    assert b[:4] == b'SXI2', path
    version = struct.unpack_from('<I', b, 4)[0]
    assert version == 10, (path, version)
    count, hs = struct.unpack_from('<II', b, 32)
    length, flags = struct.unpack_from('<QQ', b, 40)
    assert hs == 64 + 40 * count and length == len(b), path
    dir_at = len(b) - 40 * count
    out = {}
    for i in range(count):
        mid, codec, off, nbytes, ncount = struct.unpack_from('<IIQQQ', b, dir_at + 40 * i)
        payload = b[off:off + nbytes]
        out[mid] = {'codec': codec, 'bytes': nbytes, 'count': ncount,
                    'sha256': hashlib.sha256(payload).hexdigest()}
    return out

def compare(label, a, b):
    aa, bb = artifacts(a), artifacts(b)
    common = sorted(set(aa) & set(bb))
    diffs = [rel for rel in common if sha(aa[rel]) != sha(bb[rel])]
    only_a = sorted(set(aa) - set(bb))
    only_b = sorted(set(bb) - set(aa))
    print(f'{label}\tartifacts_a={len(aa)}\tartifacts_b={len(bb)}\tcommon={len(common)}'
          f'\tidentical={len(common)-len(diffs)}\tdiff={len(diffs)}'
          f'\tonly_a={len(only_a)}\tonly_b={len(only_b)}')
    if diffs: print('DIFF', diffs[:10])
    if only_a: print('ONLY_A', only_a[:10])
    if only_b: print('ONLY_B', only_b[:10])
    assert not diffs and not only_a and not only_b, label
    ma, mb = members(Path(a) / 'index'), members(Path(b) / 'index')
    assert sorted(ma) == sorted(mb), (label, sorted(ma), sorted(mb))
    for mid in sorted(ma):
        same = ma[mid]['sha256'] == mb[mid]['sha256']
        print(f'{label}\tm{mid}\tbytes={ma[mid]["bytes"]}\tcount={ma[mid]["count"]}\t'
              f'sha256={ma[mid]["sha256"]}\tbase_equal={same}')
        assert same, (label, mid)

if __name__ == '__main__':
    compare(sys.argv[1], sys.argv[2], sys.argv[3])
