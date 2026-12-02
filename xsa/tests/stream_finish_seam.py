#!/usr/bin/env python3
"""Qualification only: can adjacent posting positions seed a v10 row writer?

Usage: python3 xsa/tests/stream_finish_seam.py PATH/TO/xsa_finish
"""
import json
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile


CUT = 1201  # fresh global run 1024, zero-based SA ranks including virtual END


def finite_rows(text):
    # Independent finite suffix oracle for these small qualification fixtures.
    order = sorted(range(len(text) + 1), key=lambda p: text[p:])
    rows = []
    previous = len(text)
    for p in order:
        h = 0
        while max(previous, p) + h < len(text) and text[previous + h] == text[p + h]:
            h += 1
        rows.append(struct.pack('<III', p, h, 1 << 31 | (text[p - 1] if p else 256)))
        previous = p
    return rows


def carry(finish, directory, text):
    rows = finite_rows(text)
    directory.mkdir()
    histogram = struct.pack('<256Q', *(text.count(c) for c in range(256)))
    (directory / 'hist').write_bytes(histogram)
    plan = [{'first_row': 0, 'rows': CUT, 'first_run': 0, 'fresh': True},
            {'first_row': CUT, 'rows': len(rows) - CUT, 'first_run': 1024, 'fresh': True}]
    (directory / 'plan').write_text(json.dumps({'groups': plan}, separators=(',', ':')))
    # The native qualification prepass counts exactly the declared rows on each
    # input. Both opens consume the same pipe; no fixture or product row spill.
    subprocess.run([finish, '--carry-prepass', 'plan', '/dev/stdin', '/dev/stdin',
                    '--carries-out', '.', '--histogram', 'hist'], cwd=directory,
                   input=b''.join(rows), check=True, timeout=10)
    words = [v for v, in struct.iter_unpack('<Q', (directory / 'carry.1').read_bytes())]
    # GroupCarry::pack v2: 21 words, 8 columns of 256, then 4 words per fix.
    assert words[:5] == [0x3130505247574F52, 2, 3509, CUT, 1024]
    assert words[6] == 0 and words[19:21] == [0, 1]  # no open run, fixes, or grid ambiguity
    assert len(words) == 21 + 8 * 256
    rr_len, rr_pos, rr_act, _, _, last_sample, _, _ = [
        words[i:i + 256] for i in range(21, len(words), 256)
    ]
    codes = [256, *sorted(set(text))]  # v10 maps present bytes in lexical order, END=0
    pending = {chr(codes[i]): (rr_len[i], rr_pos[i]) for i in range(1, len(codes)) if rr_act[i]}
    return histogram, rows, words[:21], pending, last_sample[codes.index(ord('d'))]


def seam_texts():
    rng = random.Random(83)
    tail = bytes(rng.choice(b'jklmnop') for _ in range(3500))
    return b'aaacdbbe' + tail, b'aababcde' + tail


def main(finish):
    with tempfile.TemporaryDirectory() as tmp:
        a, b = [carry(finish, Path(tmp) / label, text)
                for label, text in zip(('A', 'B'), seam_texts())]
    assert a[0] == b[0] and a[2] == b[2]  # histogram and ALL scalar carry fields
    assert a[1][CUT - 1:] == b[1][CUT - 1:]  # entire right segment and its left neighbour
    frames = [(p, h, tag & 511) for p, h, tag in map(lambda r: struct.unpack('<III', r), a[1][CUT-1:CUT+1])]
    assert frames == [(1917, 4, ord('l')), (2763, 4, ord('n'))]  # both complete suffixes in shared tail
    # These codes never return. A length-zero requirement cannot fire at any
    # later nonnegative m3 (an LCP minimum); only finish uses -1. Report the
    # measured carry, not a golden state: the contract is the output bytes.
    assert not any((struct.unpack('<III', r)[2] & 511) in b'cd' for r in a[1][CUT:])
    print('SEAM_CARRY n=3509 ranks=1200:1201 positions=1917:2763 lcp=4 '
          'first_run=1024 fresh=1 identical_right=1 '
          f'pending_A={a[3]} pending_B={b[3]} lastSample_d={a[4]}:{b[4]} '
          f'pending_equal={int(a[3] == b[3])} lastSample_equal={int(a[4] == b[4])} '
          'required_for_requested_gate=both_equal')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
