#!/usr/bin/env python3
"""Byte-compare all legacy branches modes to a pre-session binary."""
from pathlib import Path
import hashlib
import struct
import subprocess as sp
import sys
import tempfile

candidate, baseline = [Path(p).resolve() for p in sys.argv[1:]]
assert candidate != baseline
old = sp.run([baseline, 'branches', '--session', '--serve', '--cross-doc'],
             input=b'', capture_output=True, timeout=10)
assert old.returncode and b'XSS1' not in old.stderr and b'missing OPEN' not in old.stderr

with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    raw, idx = d/'raw', d/'index'
    text = b'late bytes\t\n\x1e bytes\0 or late bytes again'*17
    raw.write_bytes(text)
    (d/'seps.bin').write_bytes(struct.pack('<4sIII4QIQ', b'XSEP', 1, 0, 64, 1, len(text), 1, 0, 0, 0))
    sp.run([candidate, 'build', '--pfp', raw, '--docs-map', d, '-T', d/'scratch',
            '-o', idx, '-j', '2', '-m', '256M'], check=True, timeout=60)
    for flags in (['--corpus', raw], ['--cross-doc'], ['--cross-doc', '--docs-sample', '4']):
        stream = bytearray()
        for q in [b'late bytes', b'\xff', b'\x00', b'tes', b'\x1e', b'absent', b'\t\n']:
            stream.extend(struct.pack('<I', len(q))+q)
            if '--cross-doc' in flags:
                for masked in (0, 1):
                    body = struct.pack('<BBII', 2, masked, 0, len(q))
                    if masked:
                        body += struct.pack('<Q', 1)
                    body += q
                    stream.extend(struct.pack('<I', len(body) | (1 << 31)) + body)
        outputs = [sp.run([x, 'branches', idx, '--serve', '-j', '2', '-k', '2', *flags],
                          input=stream, capture_output=True, timeout=30, check=True).stdout
                   for x in (candidate, baseline)]
        assert outputs[0] and outputs[0] == outputs[1], flags
        print(flags[0], ' '.join(str(f) for f in flags[1:] if f != raw), len(outputs[0]),
              'bytes IDENTICAL, sha256='+hashlib.sha256(outputs[0]).hexdigest())
