#!/usr/bin/env python3
"""Compare the two ABI payload borrows with stream-context's native trailer.

Usage: stream_finish_ffi.py XSA XSA_FINISH [C ...]
"""
import os
from pathlib import Path
import random
import re
import struct
import subprocess
import sys
import tempfile

from stream_finish_seam import finite_rows


def member(container, number):
    for codec, _, offset, length, _, _ in struct.iter_unpack('<IIQQQQ', container[-400:]):
        if codec == number:
            return container[offset:offset+length]
    raise AssertionError(number)


def check(root, text, frames, stride, chains):
    n = len(text)
    (root/'raw').write_bytes(text)
    (root/'hist').write_bytes(struct.pack('<256Q', *(text.count(c) for c in range(256))))
    starts = [0, n//2]
    (root/'seps.bin').write_bytes(struct.pack('<4sIII4Q2I2Q', b'XSEP', 1, 0, 1, 2, n, 2, 0, *starts, *starts))
    (root/'reserve').write_bytes(struct.pack('<Q', 0))

    def run(args, data, inherited):
        return subprocess.run(args, input=data, cwd=root, env={**os.environ, 'XSA_SA_STRIDE': str(inherited)},
                              capture_output=True, check=True, timeout=30)
    stream = run([XSA, 'stream-context', 'raw', '.'], frames, stride).stdout
    assert stream[:len(frames)] == frames
    trailer = stream[len(frames):]
    m20len, = struct.unpack_from('<Q', trailer)
    m20 = trailer[8:8+m20len]
    docs, m15len = struct.unpack_from('<2Q', trailer, 8+m20len)
    m15 = trailer[24+m20len:]
    assert docs == 2 and len(m15) == m15len
    run([FINISH, '--from-rows', 'hist', 'plain.scratch', 'plain'], stream, stride)
    for c in chains:
        result = run([XSA, 'stream-finish', 'raw', '.', 'hist', 'fused.scratch', 'fused', 'reserve', c, str(stride)],
            frames, 6 if stride == 10 else 10)  # argv, never inherited product configuration
        if c != '1' and text == b'a'*n:
            log = result.stderr.decode()
            assert re.search(r'XSA_RUN_ENCODERS .* runs=2 ', log), log
            assert int(re.search(r'row_cap_jobs=(\d+)', log)[1]) >= 2, log
        fused = (root/'fused').read_bytes()
        assert member(fused, 20) == m20 and member(fused, 15) == m15, 'FFI trailer borrow differs'
        assert struct.unpack_from('<Q', member(fused, 11)) == (stride,)
        assert fused == (root/'plain').read_bytes(), 'native and fused container differ'
        (root/'fused').unlink()
    (root/'plain').unlink()


if __name__ == '__main__':
    XSA, FINISH = map(lambda p: str(Path(p).resolve()), sys.argv[1:3])
    chains = sys.argv[3:] or ['1']
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        rng = random.Random(42)
        text = bytes(rng.choices(b'abcdef', k=7000))
        check(root, text, b''.join(finite_rows(text)), 10, chains)
        # One true BWT run crosses two row callback boundaries including the
        # reserved first frame. Finite suffix order for a^n is n,n-1,...,0.
        n = 131200
        frames = b''.join(struct.pack('<III', n-i, max(i-1, 0), 1<<31 | (97 if i<n else 256)) for i in range(n+1))
        check(root, b'a'*n, frames, 6, chains)
    print('stream-finish ABI: borrowed batches, retained trailer bytes, m11 argv stride and both products matched')
