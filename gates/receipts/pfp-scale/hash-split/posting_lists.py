"""Offline gate only: expose the implicit lexical occurrence lists as raw LE u64s."""
from pathlib import Path
import sys

import numpy as np


def write(columns, output, n):
    assert 0 < n <= 2**30  # this gate is only for the two small rungs
    ids = np.memmap(columns/'parse.u64', '<u8', 'r')
    refs = np.memmap(columns/'phrases.ref', '<u8', 'r').reshape(-1, 3)
    assert 0 < len(refs) <= len(ids) <= n
    # Raw start of ordinal j is the sum of all preceding strides. Stable
    # grouping by lexical ID preserves ascending position within every list.
    pos = np.empty(len(ids), dtype='<u8'); pos[0] = 0
    np.cumsum(refs[ids[:-1], 1], out=pos[1:])
    assert int(pos[-1]) + int(refs[ids[-1], 1]) == n
    ords = np.argsort(ids, kind='stable')
    starts = refs[:, 2].cumsum() - refs[:, 2]
    assert np.array_equal(pos[ords[starts]], refs[:, 0])
    with output.open('xb') as f:
        for i in range(0, len(ords), 1 << 17):
            pos[ords[i:i+(1 << 17)]].tofile(f)


if __name__ == '__main__':
    write(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
