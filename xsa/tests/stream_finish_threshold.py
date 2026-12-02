#!/usr/bin/env python3
"""Can a predicate on one run select the v10 witnesses and directory samples?

Qualification only: python3 xsa/tests/stream_finish_threshold.py PATH/TO/xsa
No implementation of the sweep in the test: read the public builder's members.
"""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from stream_finish_seam import finite_rows


def members(index):
    assert index[:8] == b'SXI2\x0a\0\0\0'
    return {mid: (offset, index[offset:offset+size], count)
            for mid, _, offset, size, count, _ in struct.iter_unpack('<IIQQQQ', index[-400:])}


def build(xsa, directory, text):
    directory.mkdir()
    (directory / 'raw').write_bytes(text)
    (directory / 'seps.bin').write_bytes(struct.pack('<4sIII4QIQ', b'XSEP', 1, 0, 1,
                                                     1, len(text), 1, 0, 0, 0))
    subprocess.run([xsa, 'build', '--pfp', 'raw', '--docs-map', '.', '-T', 'scratch',
                    '-o', 'index', '-m', '256M', '-j', '1'], cwd=directory, check=True, timeout=30)
    return members((directory / 'index').read_bytes())


def witnesses(member):
    _, payload, count = member
    width, low_bits, high_bits = struct.unpack_from('<3Q', payload)
    assert low_bits == count * width
    split = 24 + (low_bits + 7) // 8
    low = int.from_bytes(payload[24:split], 'little')
    high = int.from_bytes(payload[split:], 'little')
    ones = [k for k in range(high_bits) if high & (1 << k)]
    assert len(ones) == count
    return [((k - i) << width) | ((low >> (i * width)) & ((1 << width) - 1))
            for i, k in enumerate(ones)]


def rows(text):
    return [(p, h, tag & 511) for p, h, tag in (struct.unpack('<III', f) for f in finite_rows(text))]


def witness_case(xsa, root):
    texts = (b'abcbaab', b'abcbbaa')
    assert sorted(texts[0]) == sorted(texts[1])
    a, b = map(rows, texts)
    # Cut at rank 6. Even its left neighbour (run 4) and the ENTIRE right
    # (runs 5 and 6) agree, and each is a singleton. Only row p=1 names
    # witness n-p=7; no run on the left can contribute that endpoint.
    assert a[5:] == b[5:] == [(3, 1, ord('c')), (1, 1, ord('a')), (2, 0, ord('b'))]
    for stream in (a, b):
        assert stream[4][2] != stream[5][2] and all(p != 1 for p, _, _ in stream[:6])
        assert sum(x[2] != y[2] for x, y in zip(stream[:6], stream[1:6])) == 4
    left, right = [build(xsa, root / text.decode(), text)[5] for text in texts]
    sets = witnesses(left), witnesses(right)
    assert sets == ([2, 3, 4, 5], [2, 3, 4, 5, 7]), sets
    # Any one-run predicate must either keep 7 in both or drop it in both.
    # All OTHER witnesses agree, so the two real m5 payloads are exactly the
    # two possible encodings of this forced decision (holding the rest correct).
    off = next(i for i, (x, y) in enumerate(zip(left[1], right[1])) if x != y)
    print(f'RUN_LOCAL_M5 texts=abcbaab:abcbbaa rank=6 run=5 p=1 len=1 lcp=1 '
          f'identical_right=1 only_on_right=7 witnesses={sets[0]}:{sets[1]} '
          f'member_offset={off} file_offsets={left[0]+off}:{right[0]+off} '
          f'bytes={left[1][off]:02x}:{right[1][off]:02x}')


def sample_case(xsa, root):
    texts = (b'babbcac', b'babbcca')
    a, b = map(rows, texts)
    assert sorted(texts[0]) == sorted(texts[1])
    assert all(x[2] != y[2] for stream in (a, b) for x, y in zip(stream, stream[1:]))
    assert a[3:6] == b[3:6] == [(0, 0, 256), (2, 1, ord('a')), (3, 1, ord('b'))]
    products = [build(xsa, root / text.decode(), text) for text in texts]
    assert products[0][5] == products[1][5]  # m5 can't explain this decision
    entries = []
    for product in products:
        _, m13, _ = product[13]
        code = product[7][1][ord('a')]
        counts = struct.unpack_from('<256Q', m13, 72)
        entry_base = struct.unpack_from('<Q', m13, 7 * 8)[0]
        assert counts[code] == 1
        entries.append(struct.unpack_from('<3Q', m13, entry_base + 24 * sum(counts[:code])))
    assert entries == [(0, 4, 2), (0, 0, 2)], entries  # (cum, sampled run, stride)
    print(f'RUN_LOCAL_M13 texts=babbcac:babbcca rank=4 run=4 p=2 len=1 lcp=1 '
          f'identical_neighbours=1 m5_equal=1 symbol=a entries={entries}')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        xsa = Path(sys.argv[1]).resolve()
        sample_case(xsa, Path(tmp))
        witness_case(xsa, Path(tmp))
