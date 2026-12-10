"""Byte comparisons against shipped naming, including a forced hash collision/spill.
Usage: python3 -B xsa/tests/pfp_hash_split.py PATH/TO/pfp_parse
"""
from array import array
from pathlib import Path
import os
import random
import re
import struct
import subprocess
import sys
import tempfile

from pfp_parse import run, trigger


def same(a, b, names):
    for name in names:
        assert (a / name).read_bytes() == (b / name).read_bytes(), name


def main(front):
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        raw = d / 'input'
        team = min(4, len(os.sched_getaffinity(0)))
        # Empty padded prefix words must not erase length, trailing zeroes or
        # the terminal discriminator. Include a single-word, zero-cut input.
        for num, text in enumerate((b'\x00', b'a'*65537, b','*32, (b'a'+b'\x00'*15)*17 + b'Z')):
            raw.write_bytes(text)
            left, right = d/f'edge-{num}-shipped', d/f'edge-{num}-split'
            left.mkdir(); right.mkdir()
            run([front, raw, left, 1, 8 << 20, 64 << 20])
            run([front, '--naming=hash-split', raw, right, 1, 8 << 20, 64 << 20])
            same(left, right, ['parse.u64', 'phrases.ref', 'histogram'])
        shipped, split, forced = [d / name for name in ('shipped', 'split', 'forced')]
        for out in (shipped, split, forced):
            out.mkdir()
        # Later-seen A ranks before Z despite common first 16 bytes. Repeat
        # until the forced zero-hash run crosses both the IO and tile seams.
        rng = random.Random(8989)
        while True:
            head = rng.randbytes(8) + b'a' * 32
            if trigger(head[:8]) and not any(trigger(head[i:i+8]) for i in range(1, 31)):
                break
        raw.write_bytes((head + b'Z' + b'g'*13 + head + b'A' + b'g'*13)*25_000)
        run([front, raw, shipped, team, 64 << 20, 256 << 20])
        log = run([front, '--naming=hash-split', raw, split, team, 64 << 20, 256 << 20])
        assert b'naming=hash-split' in log and b'merge_comparisons=0 ' in log
        for out in (shipped, split):
            run([front, 'vocab', raw, out])
        same(shipped, split, ['parse.u64', 'phrases.ref', 'histogram', 'vocab'])

        refs = list(struct.iter_unpack('<QQQ', (shipped/'phrases.ref').read_bytes()))
        ids = array('Q'); ids.frombytes((shipped/'parse.u64').read_bytes())
        ends = array('Q'); pos = 0
        for i in ids:
            pos += refs[i][1]; ends.append(pos)
        assert pos == raw.stat().st_size and len(ends) > 65536
        assert any(a[0] > b[0] for a, b in zip(refs, refs[1:]))
        cuts = d/'ends'; cuts.write_bytes(ends.tobytes())
        exe = d/'forced-naming'
        subprocess.run(['c++', '-O2', '-std=c++20', '-fopenmp', Path(__file__).with_name('pfp_hash_split_forced.cpp'), '-o', exe], check=True)
        log = run([exe, raw, cuts, forced])
        for key in ('colliding_groups', 'merge_comparisons', 'merge_operand_bytes', 'tail_operand_bytes'):
            assert int(re.search(key.encode() + rb'=(\d+)', log)[1]) > 0, log
        for key in ('dfs_read', 'dfs_written'):
            assert int(re.search(key.encode() + rb'=(\d+)', log)[1]) > 16 * len(ends), log
        same(shipped, forced, ['parse.u64', 'phrases.ref'])
        for line in log.decode().splitlines():
            if line.startswith(('PFP_HASH_SORT ', 'PFP_HASH_SPLIT ')):
                print('forced:', line)

        # A cold-A design still needs K resident types. A dial too small for
        # B must refuse by name, never fall back to the shipped algorithm.
        refused = d/'refused'; refused.mkdir()
        raw.write_bytes(rng.randbytes(1 << 20).replace(b'\xff', b'\x00'))
        log = run([front, '--naming=hash-split', raw, refused, 1, 1 << 20, 256 << 20], False)
        assert b'PFP_HASH_SPLIT_REFUSED phase=resident_types' in log and b'PFP_PARSE bytes' not in log, log
    print('PASS shipped columns/vocab; forced collisions, cross-chunk run, DFS overflow, resident-type refusal')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve())
