"""Check the PLCP refusal on a known bad inverse. Usage: python3 -B raw_rank_view64_test.py PFP_ROWS"""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def header(magic, fields):
    h = magic + b''.join(struct.pack('<Q', x) for x in fields)
    return h + b'\0' * (64 - len(h))


def check(rows):
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        # Ten commas have three parse starts, at 0, 1 and 2. The terminal
        # word is eight commas; the other two finite words are nine commas.
        # Give them ranks in ascending POSITION instead of suffix order.
        raw = d / 'raw'
        raw.write_bytes(b',' * 10)
        (d / 'typemeta').write_bytes(header(b'XSCTYP01', (2, 3, 10, 0, 1, 1)) + bytes([1, 2, 8, 1]))
        (d / 'parse.u64').write_bytes(header(b'XSCIDS01', (3, 2, 1)) + bytes([1, 1, 0]))
        (d / 'inverse').write_bytes(header(b'XSCINV01', (3, 1)) + bytes([1, 2, 3]))
        (d / 'vocab').write_bytes(struct.pack('<3Q', 24, 32, 41) + b',' * 8 + b',' * 9)
        workers = min(2, len(os.sched_getaffinity(0)))
        p = subprocess.run([rows, raw, d, str(workers), '67108864', '67108864'], capture_output=True, timeout=10)
        assert p.returncode == 75 and not p.stdout, (p.returncode, p.stderr)
        message = p.stderr.decode()
        for part in ('raw adjacent suffix mismatch stage=aligned_plcp emit_range=not_planned',
                     'prev_rank=1 prev_pos=0 rank=2 pos=1', 'carry=0 checked_lcp=9 checked_prev=44 checked_curr=-1',
                     'raw_lcp=9 first_diff=9 prev_byte=44 curr_byte=-1 end_code=-1',
                     ('prev_slice=0:[0,1) curr_slice=1:[1,10) first_crossed_slice_boundary=1' if workers == 2 else
                      'prev_slice=0:[0,10) curr_slice=0:[0,10) first_crossed_slice_boundary=none')):
            assert part in message, message
        print('PASS bad parse order refuses before any emitted row, with the exact END and PLCP slices')


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())
