#!/usr/bin/env python3
"""The row43 scanner must expose the same closed runs as a finite-suffix oracle."""
from itertools import groupby
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

from stream_finish_seam import finite_rows


def check(finish, directory, text):
    frames = finite_rows(text)
    hist = directory/'hist'
    hist.write_bytes(struct.pack('<256Q', *(text.count(c) for c in range(256))))
    code = {b: i for i, b in enumerate([256, *sorted(set(text))])}
    mask = (1 << 64) - 1
    count = checksum = 0
    for b, rows in groupby((struct.unpack('<III', f) for f in frames), lambda f: f[2] & 511):
        run = list(rows)
        interior = min((f[1] for f in run[1:]), default=mask)
        checksum += run[0][0] + 3*run[-1][0] + 5*run[0][1] + 7*interior + 11*len(run) + 13*code[b]
        count += 1
    r = subprocess.run([finish, '--measure-run-formation', hist], input=b''.join(frames),
                       capture_output=True, check=True)
    got = re.search(rb'rows=(\d+) runs=(\d+) checksum=(\d+)', r.stderr)
    assert got and tuple(map(int, got.groups())) == (len(frames), count, checksum & mask), r.stderr


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        for text in [b'a', b'abcbaab', b'abcbbaa', b'abc'*127 + b'bc', b'\xff\0z'*229]:
            check(Path(sys.argv[1]).resolve(), Path(tmp), text)
    print('run formation matches finite suffix oracle (5 fixtures)')
