"""Whole-builder regression for aligned u64 tails. Usage: python3 -B parse_id_tails_test.py XSA"""
from array import array
from hashlib import shake_256
from pathlib import Path
import os
import re
import struct
import subprocess
import sys
import tempfile


def corpus():
    # The low alphabet gives exactly 65519 distinct names below the word
    # comma^9. Both comma^8 in RAW and [65519]^8 on P1 are trigger windows.
    # At either side of each branch the upper phrases agree through the keys
    # and overlap, but the next IDs can cross 65536 (low 16 bits wrap).
    pad = shake_256(b'aligned-id-pad').digest(2039225).translate(bytes(i % 32 for i in range(256)))
    variants = shake_256(b'aligned-id-variants').digest(32 * 128).translate(bytes(45 + i % 200 for i in range(256)))
    block = b''.join(b',' * 19 + variants[i:i+32] + b'a' * 512 for i in range(0, len(variants), 32))
    return pad + block * 16


def check(xsa):
    with tempfile.TemporaryDirectory(prefix='pfp-id-tails-') as tmp:
        d = Path(tmp)
        text = corpus()
        (d / 'raw').write_bytes(text)
        (d / 'seps.bin').write_bytes(struct.pack('<4sIII4QIQ', b'XSEP', 1, 1, 64, 1, len(text), 1, 0, 0, 0))
        scratch = d / 'scratch'
        scratch.mkdir()
        workers = min(2, len(os.sched_getaffinity(0)))
        p = subprocess.run([xsa, 'build', '--pfp', d / 'raw', '--docs-map', d, '-T', scratch,
                            '-o', d / 'index', '-m', '1G', '-j', str(workers), '--shards', '1', '-v'],
                           capture_output=True, timeout=90)
        assert p.returncode == 0, p.stderr[-3000:]
        assert re.search(rb'^PFP_CENSUS level=1 .* descend=1$', p.stderr, re.M), 'did not exercise the lift'
        cols, = scratch.glob('.xsa-pfp-*/columns')
        at, stride, count = struct.unpack_from('<3Q', (cols / 'phrases.ref').read_bytes(), 24 * 65519)
        assert count > 1 and text[at:at+stride+8] == b',' * 9

        # Independent certificate for the entire lifted inverse: a permutation
        # whose (first ID, successor rank) keys strictly increase is the SA.
        assert sys.byteorder == 'little' and array('Q').itemsize == 8
        ids = array('Q', (cols / 'parse.u64').read_bytes())
        ranks = array('Q', (cols / 'inverse').read_bytes())
        assert len(ranks) == len(ids)
        keys = [None] * len(ids)
        for i, rank in enumerate(ranks):
            assert 0 < rank <= len(ids) and keys[rank-1] is None
            keys[rank-1] = (ids[i], ranks[i+1] if i+1 < len(ids) else 0)
        assert all(a < b for a, b in zip(keys, keys[1:]))
        print(f'PASS {len(text)} raw bytes, {len(ranks)} lifted ranks, full v10 emission')


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())
