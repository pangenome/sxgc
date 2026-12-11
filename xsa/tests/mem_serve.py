#!/usr/bin/env python3
"""MEM legacy and v1 positions wire parity. Usage: mem_serve.py PATH/TO/xsa"""
import json
from pathlib import Path
import struct
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

U32 = struct.Struct('<I')
LEGACY = struct.Struct('<IIQ')


def serve(cmd, queries, *options):
    replies = []
    with sp.Popen([*cmd, '--serve', '-j', '4', *options], stdin=sp.PIPE, stdout=sp.PIPE,
                  stderr=sp.PIPE) as proc:
        for query in queries:
            proc.stdin.write(U32.pack(len(query)) + query)
            proc.stdin.flush()
            # Read the reply before sending the next frame or EOF (generation loop).
            header = proc.stdout.read(4)
            assert len(header) == 4, header
            size, = U32.unpack(header)
            reply = proc.stdout.read(size)
            assert len(reply) == size
            replies.append(reply)
        proc.stdin.close()
        assert not proc.stdout.read(), 'unexpected extra response'
        assert proc.wait() == 0, proc.stderr.read()
    return replies


def main(xsa):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        docs = root / 'input'
        docs.mkdir()
        first = b'sunlightA sunlightB ' * 5
        second = b'only-here! sunlightC'
        (docs / 'a').write_bytes(first)
        (docs / 'b').write_bytes(second)
        corpus = first + second
        index = root / 'index'
        sp.run([xsa, 'build', '--input', docs, '-o', index, '-T', root / 'scratch', '-j', '4'],
               check=True)
        cmd = [xsa, 'mem', index]
        # Truncated width, unique match in the second document, miss, and a tie.
        queries = [b'??sunlight?', b'only-here', b'?????????', b'sunlight?only-her']
        base = serve(cmd, queries)
        assert [LEGACY.unpack(b) for b in base] == [(8, 2, 11), (9, 0, 1), (0, 0, 0), (8, 0, 11)]
        for k, options in [(3, ['-k', '3']), (8, [])]:
            extended = serve(cmd, queries, '--positions', *options)
            for q, legacy, reply in zip(queries, base, extended):
                assert reply[:16] == legacy
                length, start, width = LEGACY.unpack(legacy)
                count, = U32.unpack_from(reply, 16)
                assert count == min(k, width) and len(reply) == 20 + 8 * count
                offsets = struct.unpack_from(f'<{count}Q', reply, 20)
                # File mode's --limit bounds offsets; -k bounds the number of MEMs.
                one = sp.run([*cmd, q, '-k', str(k), '--limit', str(k), '--jsonl'],
                             capture_output=True, check=True).stdout
                if not width:
                    assert not one and not offsets
                    continue
                hit = json.loads(one)
                assert (hit['query_len'], hit['query_start'], hit['occurrences']) == (length, start, width)
                assert list(offsets) == hit['positions'] and len(set(offsets)) == count
                assert all(corpus[p:p + length] == q[start:start + length] for p in offsets)

        for options, data, error in [
            (['--serve', '--positions'], U32.pack(0), b'zero-length query frame'),
            (['--serve', '--positions', '-k', '0'], b'', b'-k >= 1'),
            (['--serve', '-k', '1'], b'', b'requires --positions'),
            (['--serve', '--positions', '--jsonl'], b'', b'--jsonl'),
            (['--serve', '--positions', '--all-mems'], b'', b'--all-mems'),
        ]:
            p = sp.run([*cmd, *options], input=data, capture_output=True)
            assert p.returncode != 0 and not p.stdout and error in p.stderr, p
    print('mem --serve: legacy prefixes, v1 positions (K=3, default 8), absolute offsets and refusals passed')


if __name__ == '__main__':
    main(str(Path(sys.argv[1]).resolve()))
