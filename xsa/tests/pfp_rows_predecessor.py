"""Qualification only: pfp_rows RAW COLS ... | python3 pfp_rows_predecessor.py RAW COLS

Use XSA_PFP_KEEP_COLUMNS=1. Reconstruct the owner of p-1 independently of
rank, Psi and the producer's expansion. At a boundary this is the previous
occurrence's last OWNED byte, not the last byte of its trigger overlap.
Also check the finisher's forward slice on sampled wire rows and every row
within nine bytes of END. Unlike the predecessor this uses the overlap.
"""
from pathlib import Path
import sys
import numpy as np
from pfp_parse import unpack_ids, unpack_type


def check(raw, columns):
    text = np.memmap(raw, 'u1', 'r')
    ids = np.array(unpack_ids((columns / 'parse.u64').read_bytes()), dtype=np.int64)
    k, m, n, terminal, stride_list, freqs = unpack_type((columns / 'typemeta').read_bytes())
    vocab = np.memmap(columns / 'vocab', 'u1', 'r')
    at = vocab[:8*(k+1)].view('<u8')
    stride = np.array(stride_list, dtype=np.int64)
    starts = np.empty(len(ids)+1, dtype=np.int64)
    starts[0] = 0
    np.cumsum(stride[ids], out=starts[1:])
    if (starts[-1] != len(text) or at[0] != at.nbytes or at[-1] != len(vocab)
            or not np.array_equal(np.diff(at), stride + 8*(terminal != np.arange(k)))):
        sys.exit('invalid parse or vocab extent')
    sampled = crosses = edge = 0
    seen = 0
    covered = np.zeros(len(text)+1, dtype=bool)
    while data := sys.stdin.buffer.read(12*65536):
        wire = np.frombuffer(data, '<u4').reshape(-1, 3)
        tag = wire[:, 2].astype(np.int64)
        p = wire[:, 0] | (((tag >> 9) & 2047) << 32)
        if np.any(p > len(text)):
            sys.exit('position outside raw')
        prev = np.maximum(p-1, 0)
        owner = np.searchsorted(starts, prev, side='right')-1
        phrase = ids[owner]
        off = prev-starts[owner]
        descent = np.where(p, vocab[at[phrase].astype(np.int64)+off], 256)
        expected = np.where(p, text[prev], 256)
        bad = np.flatnonzero((descent != expected) | ((tag & 511) != expected))
        if bad.size:
            i = bad[0]
            sys.exit(f'FAIL row={seen+i} p={p[i]} owner={owner[i]} id={phrase[i]} '
                     f'offset={off[i]} vocab={descent[i]} raw={expected[i]} wire={tag[i]&511}')
        selected = ((p % 257) == 0) | (p >= len(text)-9)
        q = p[selected]
        # END has an empty prefix and no owning occurrence.
        edge += np.count_nonzero(q == len(text))
        sampled += len(q)
        q = q[q < len(text)]
        j = np.searchsorted(starts, q, side='right')-1
        start = at[ids[j]].astype(np.int64) + q-starts[j]
        take = np.minimum(9, len(text)-q)
        if np.any(start+take > at[ids[j]+1]):
            sys.exit('forward slice runs off owner type')
        crosses += np.count_nonzero(q+take > starts[j+1])
        for i in range(9):
            use = i < take
            if not np.array_equal(vocab[start[use]+i], text[q[use]+i]):
                sys.exit(f'forward byte {i} differs in row batch {seen}')
        covered[p] = True
        seen += len(p)
    if seen != len(text)+1 or not covered.all():
        sys.exit(f'incomplete row stream: rows={seen} positions={covered.sum()}')
    print(f'PASS forward rows={sampled} crossing_owner={crosses} END={edge}')
    print(f'PASS rows={seen} all positions: vocab == raw predecessor == wire (including END)')


if __name__ == '__main__':
    check(Path(sys.argv[1]), Path(sys.argv[2]))
