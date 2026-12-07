#!/usr/bin/env python3
"""Exercise the public tape build at the old planner's one-thread fold floor."""
import argparse
import os
from pathlib import Path
import random
import struct
import subprocess
import tempfile


def fixture(root, size):
    # One literal RS between spans. It is in the preceding V2 span, not END.
    # Repeat short, distinct blocks: deep enough ties to exercise extraction,
    # but no corpus-long periodic suffixes. Clip to the exact requested size.
    block = 192
    pairs = (size + 2 * block - 1) // (2 * block)
    seed = bytes(65 + b % 16 for b in random.Random(5729).randbytes(pairs * block))
    text = bytearray(b''.join(seed[i:i + block] * 2 for i in range(0, len(seed), block))[:size])
    cut = size // 2
    text[cut - 1] = 30
    (root / 'fixture.txt').write_bytes(text)
    (root / 'fixture.starts').write_bytes(
        struct.pack('<4sIII4QIIQ', b'XCS2', 1, 0, 64, 2, size, 1, 0, 0, cut, 0))
    docs = struct.pack('<4sI6QIQ', b'XPM1', 1, 2, size, 1, 1, 4, 5, 34, 0)
    docs += b'test' + struct.pack('<IH', 0, 4) + b'shard' + struct.pack('<IH', 0, 5)
    for i, (start, length) in enumerate(((0, cut), (cut, size - cut))):
        docs += struct.pack('<QQHIQI', start, length, 0, 0, i, 0)
    (root / 'fixture.docs').write_bytes(docs)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('binary', type=Path)
    ap.add_argument('scratch_parent', type=Path)
    ap.add_argument('--bytes', type=int, default=4415056)
    args = ap.parse_args()
    if not 2 <= args.bytes <= 4500000:
        ap.error('--bytes must be in [2, 4500000]')
    root = Path(tempfile.mkdtemp(prefix='plan-disagree-', dir=args.scratch_parent)).resolve()
    print(root, flush=True)
    fixture(root, args.bytes)
    cmd = ['timeout', '-k', '5s', '180s', args.binary.resolve(), 'build', '--tape',
           '--input', root / 'fixture.txt',
           '--docs-map', root / 'fixture', '--scratch', root / 'scratch',
           '--threads', '1', '--memory-gb', '8']
    env = {k: v for k, v in os.environ.items() if not k.startswith(('XSA_', 'CROSS_', 'CHUNK_', 'SS_'))}
    with (root / 'driver.log').open('wb') as log:
        rc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env).returncode
    print(f'driver exit={rc}; {root}/driver.log')
    lines = (root / 'driver.log').read_text().splitlines()
    for line in lines:
        if any(s in line for s in ('CONTAINER_DOCS_V2', 'CONTAINER_CERTIFIED', 'TAPE_PLAN_DISAGREE')):
            print(line)
    finish = root / 'scratch' / 'finish-v2.log'
    endpoint_pass = finish.exists() and 'ENDPOINT_STREAM_PASS' in finish.read_text()
    reproduced = (rc == 1 and endpoint_pass and any('CONTAINER_DOCS_V2' in s for s in lines) and
                  any('CONTAINER_CERTIFIED' in s for s in lines) and
                  any('TAPE_PLAN_DISAGREE bytes_per_row: the plan priced 90, the sorter ran 116' in s
                      for s in lines))
    raise SystemExit(0 if reproduced else 1)


if __name__ == '__main__':
    main()
