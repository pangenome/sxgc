#!/usr/bin/env python3
"""Compare the two fresh 100 MB SXI2s, boundaries and pin, in one data pass."""
import hashlib
from pathlib import Path
import re
import struct
import sys


def verify(default, buckets):
    pin_file = Path(__file__).resolve().parents[2]/'pfp-scale'/'PINS.md'
    pin, = re.findall(r'\bee8d83b1[0-9a-f]{56}\b', pin_file.read_text())
    size = default.stat().st_size
    assert buckets.stat().st_size == size == 91_598_584
    whole = hashlib.sha256()
    with default.open('rb') as a, buckets.open('rb') as b:
        a.seek(-400, 2)
        b.seek(-400, 2)
        directory = a.read()
        assert directory == b.read()
        records = list(struct.iter_unpack('<IIQQQQ', directory))
        assert [r[0] for r in records] == [1, 4, 5, 7, 10, 11, 12, 13, 15, 20]
        a.seek(0)
        b.seek(0)

        def compare(length, member=None):
            digest = hashlib.sha256()
            while length:
                n = min(length, 1<<20)
                x, y = a.read(n), b.read(n)
                assert len(x) == n and x == y, (member, a.tell())
                whole.update(y)
                if member is not None:
                    digest.update(y)
                length -= n
            return digest.hexdigest()

        for member, _, offset, length, _, _ in sorted(records, key=lambda r: r[2]):
            assert a.tell() <= offset <= size-400-length
            compare(offset-a.tell())
            print(f'member=m{member} cmp=equal bytes={length} sha256={compare(length,member)}')
        compare(size-a.tell())
    assert whole.hexdigest() == pin
    print(f'container cmp=equal bytes={size} sha256={pin} pin=exact')


if __name__ == '__main__':
    verify(*map(Path, sys.argv[1:]))
