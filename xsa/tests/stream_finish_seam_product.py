#!/usr/bin/env python3
"""Isolate the product-byte effect of reusing the other grid range's m5 output.

Usage: python3 xsa/tests/stream_finish_seam_product.py PATH/TO/xsa PATH/TO/xsa_finish
This is a qualification control using existing per-owner fragments, not a builder.
"""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from stream_finish_seam import CUT, finite_rows, seam_texts
from stream_finish_threshold import build, members, witnesses


def write_groups(finish, directory, text, frames, product):
    (directory / 'hist').write_bytes(struct.pack('<256Q', *(text.count(c) for c in range(256))))
    ctx, docs = product[20][1], product[15][1]
    (directory / 'trailer').write_bytes(struct.pack('<Q', len(ctx)) + ctx
                                       + struct.pack('<QQ', product[15][2], len(docs)) + docs)
    for i, (lo, hi) in enumerate(((0, CUT), (CUT, len(frames)))):
        argv = [finish, '--from-rows', 'hist', f'scratch{i}', f'group{i}', '--rows', f'{lo}:{hi}',
                '--carry-out', f'carry{i}', '--chi-fragment', f'chi{i}']
        if i:
            argv += ['--carry-in', 'carry0']
        subprocess.run(argv, cwd=directory, input=b''.join(frames[lo:hi]), check=True, timeout=10)


def assemble(finish, directory, right_chi, name):
    subprocess.run([finish, '--assemble', name, 'group0', 'group1', '--carry', 'carry0',
                    '--carry', 'carry1', '--chi', 'chi0', '--chi', right_chi,
                    '--chi-union', 'union', '--trailer', 'trailer'], cwd=directory, check=True, timeout=10)
    return (directory / name).read_bytes()


def main(xsa, finish, root):
    texts = seam_texts()
    frames = [finite_rows(text) for text in texts]
    assert frames[0][CUT-1:] == frames[1][CUT-1:]
    dirs = [root / label for label in ('A', 'B')]
    for d, text, f in zip(dirs, texts, frames):
        product = build(xsa, d, text)
        write_groups(finish, d, text, f, product)
        assert assemble(finish, d, d / 'chi1', 'control') == (d / 'index').read_bytes()
    for d, other in zip(dirs, reversed(dirs)):
        # Same corpus, groups, carries, context and left chi. The only input
        # that changes is which owner's output is used for the identical right.
        original = (d / 'index').read_bytes()
        borrowed = assemble(finish, d, other / 'chi1', 'borrowed')
        if original == borrowed:
            print(f'SEAM_PRODUCT {d.name} identical_after_substitution=1')
            continue
        ref, alt = members(original), members(borrowed)
        assert ref.keys() == alt.keys() and all(ref[m][1:] == alt[m][1:] for m in ref if m != 5)
        a, b = ref[5][1], alt[5][1]
        i = next((k for k, pair in enumerate(zip(a, b)) if pair[0] != pair[1]), min(len(a), len(b)))
        before, after = set(witnesses(ref[5])), set(witnesses(alt[5]))
        first = next(k for k, pair in enumerate(zip(original, borrowed)) if pair[0] != pair[1])
        print(f'SEAM_PRODUCT {d.name} first_file_byte={first} first_member=5 member_byte={i} '
              f'file_byte={ref[5][0]+i} bytes={a[i:i+1].hex()}:{b[i:i+1].hex()} '
              f'chi={len(before)}:{len(after)} lost={sorted(before-after)} gained={sorted(after-before)}')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(tmp))
