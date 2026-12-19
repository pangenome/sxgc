#!/usr/bin/env python3
"""Check the lab's online level-2 trigger starts against pfp_parse ids columns."""
import hashlib, json, struct, sys
from pathlib import Path

def main(level2_dir, lab_stats):
    d = Path(level2_dir)
    q = (d / 'parse.u64').read_bytes()
    r = (d / 'phrases.ref').read_bytes()
    m2 = len(q) // 8
    k2 = len(r) // 24
    ids = struct.unpack(f'<{m2}Q', q)
    strides = [struct.unpack_from('<QQQ', r, 24 * i)[1] for i in range(k2)]
    h = hashlib.sha256()
    p = 0
    h.update(struct.pack('<Q', 0))
    for j, tid in enumerate(ids):
        if tid >= k2:
            raise SystemExit(f'bad level-2 id {tid}')
        p += strides[tid]
        if j + 1 < m2:
            h.update(struct.pack('<Q', p))
    stats = json.loads(Path(lab_stats).read_text())
    ok_count = stats['level2_starts'] == m2
    ok_hash = stats['level2_starts_sha256'] == h.hexdigest()
    out = {
        'level2_occurrences': m2,
        'level2_types': k2,
        'reconstructed_starts_sha256': h.hexdigest(),
        'lab_starts_sha256': stats['level2_starts_sha256'],
        'count_match': ok_count,
        'hash_match': ok_hash,
    }
    print(json.dumps(out, indent=2))
    if not (ok_count and ok_hash):
        raise SystemExit(1)

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
