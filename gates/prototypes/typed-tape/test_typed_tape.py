"""Usage: python3 -B test_typed_tape.py TYPED_TAPE PFP_PARSE"""
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from bridge import MEMBERS, project
from run import build
from test_bridge import difference

BIN, ORACLE = (Path(p).resolve() for p in sys.argv[1:3])
del sys.argv[1:3]
FIELDS = struct.Struct('<BIHII')


def packed(kind, rows):
    b = bytearray(b'SXGCTT01'+bytes([kind])+bytes(7))
    for ordinal, word, flags in rows:
        b.extend(FIELDS.pack(flags, len(word), int.from_bytes(word[:2].ljust(2, b'\0'), 'big'),
                             ordinal & 0xffffffff, ordinal >> 32))
        b.extend(word)
    return b + struct.pack('<BQQI', 0, len(rows), sum(len(r[1]) for r in rows), zlib.crc32(b))


class TypedTape(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.d = Path(self.temp.name)

    def stage(self, stage, src, check=True):
        with tempfile.TemporaryDirectory(dir=self.d) as work:
            return subprocess.run([BIN, stage, src, self.d/'output', work, '1024'],
                                  check=check, capture_output=True, text=True)

    def test_skew_prefix_tails_terminal_ordinal(self):
        # Exact overflow (same word, >1 segment), proper prefixes containing NUL,
        # length-17 ties, distinct terminal type, bit 32 of global occurrence order.
        common = b'\xff\0long-key-prefix' * 4
        words = ([common+b'b', common, common+b'a', common+b'\0', b'\0']*130
                 + [b'z'*4097, common])
        rows = [((1 << 32) + i, word, 1 | (4 if len(word)>16 else 0) | (2 if i==len(words)-1 else 0))
                for i, word in enumerate(words)]
        src = self.d/'scan'
        src.write_bytes(packed(1, rows))
        proc = self.stage('name', src)
        self.assertNotIn('exact_runs=0 ', proc.stderr)
        self.assertIn('max_segment_bytes=4112', proc.stdout)
        order = sorted(rows, key=lambda r: (r[1], r[2] & 2, r[0]))
        expected = []
        last = None
        for j, word, flags in order:
            key = word, flags & 2
            expected.append((j, word, flags | (8 if key != last else 16)))
            last = key
        self.assertEqual((self.d/'output').read_bytes(), packed(2, expected))

    def test_reject_crc_truncation_and_extra(self):
        src = self.d/'bad'
        valid = packed(1, [(0, b'abcdef', 3)])
        damaged = valid.copy()
        damaged[16+15+4] ^= 1
        for b in (damaged, valid[:-1], valid+b'x'):
            src.write_bytes(b)
            self.assertNotEqual(self.stage('name', src, check=False).returncode, 0)

    def test_single_nonseekable_raw(self):
        # This upstream has no second writer and does not support seek or mmap.
        fifo = self.d/'fifo'
        os.mkfifo(fifo)
        private = self.d/'private'
        private.mkdir()
        with subprocess.Popen([BIN, 'scan', fifo, self.d/'output', private, '1024']) as child:
            with fifo.open('wb') as feed:
                feed.write(b'banana')
            self.assertEqual(child.wait(timeout=5), 0)
        self.assertEqual((self.d/'output').read_bytes(), packed(1, [(0, b'banana', 3)]))

    def test_failed_scan_never_commits(self):
        raw, out = self.d/'invalid', self.d/'out'
        raw.write_bytes(bytes(range(256)))
        with self.assertRaises(subprocess.CalledProcessError):
            build(BIN, raw, out, 1024)
        self.assertEqual(list(out.iterdir()), [])

    def test_bridge_empty_does_not_publish(self):
        raw, out = self.d/'empty', self.d/'out'
        raw.touch()
        with self.assertRaises(subprocess.CalledProcessError):
            project(BIN, raw, out, 1024)
        self.assertEqual(list(self.d.iterdir()), [raw])

    def test_bridge_field_diagnostic(self):
        oracle, projected = self.d/'oracle', self.d/'projected'
        oracle.write_bytes(struct.pack('<6Q', 0, 1, 2, 10, 15, 1))
        projected.write_bytes(struct.pack('<6Q', 0, 1, 2, 10, 16, 1))
        self.assertEqual(difference('phrases.ref', oracle, projected),
                         'phrases.ref byte 32 (zero-based), ID 1 stride: oracle=15 projected=16')
        projected.write_bytes(oracle.read_bytes()[:-1])
        self.assertIn('byte 47 (zero-based), ID 1 count:', difference('phrases.ref', oracle, projected))

    def test_native_and_stage_resume(self):
        raw, oracle, out = self.d/'raw', self.d/'oracle', self.d/'out'
        # Crosses 64 KiB reader seams and forces >256 ordinal tiles at 1 KiB.
        # 'G'*8 is not assumed to trigger: choose one trigger byte explicitly.
        def trigger(byte):
            h = 1469598103934665603
            for _ in range(8):
                h = ((h ^ byte)*1099511628211) % (1 << 64)
            return h % 31 == 0
        repeated = next(bytes([b]) for b in range(256) if trigger(b))
        raw.write_bytes(repeated*40001 + b'banana banana\0' * 4000 + b'zzzzzzzz')
        oracle.mkdir()
        workers = str(min(4, len(os.sched_getaffinity(0))))
        subprocess.run([ORACLE, raw, oracle, workers, '67108864', '134217728'], check=True)
        subprocess.run([ORACLE, 'vocab', raw, oracle], check=True)
        projected = self.d/'projected'
        project(BIN, raw, projected, 1024)
        for member in MEMBERS:
            self.assertEqual((projected/member).read_bytes(), (oracle/member).read_bytes())
        build(BIN, raw, out, 1024)
        for member in ('vocab', 'parse.u64'):
            self.assertEqual((out/member).read_bytes(), (oracle/member).read_bytes())
        receipt = lambda: {p.name: hashlib.sha256(p.read_bytes()).digest() for p in out.glob('*.json')}
        before = receipt()
        build(BIN, raw, out, 1024)
        self.assertEqual(receipt(), before)
        (out/'vocab').unlink()
        build(BIN, raw, out, 1024)
        self.assertEqual({k for k, v in receipt().items() if before[k] != v}, {'vocab.json'})
        self.assertEqual((out/'vocab').read_bytes(), (oracle/'vocab').read_bytes())
        self.assertEqual(int(json.loads((out/'scan.json').read_text())['counters']['logical_read']), raw.stat().st_size)


if __name__ == '__main__':
    unittest.main()
