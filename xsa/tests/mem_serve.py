#!/usr/bin/env python3
"""MEM serve wire parity. Usage: mem_serve.py PATH/TO/xsa [BASELINE_XSA]"""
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


def check_rungs(cmd, queries, corpus, doc1_start):
    # File mode supplies the independent suffix scan. A naive suffix array of
    # this tiny ASCII tape (virtual END first) gives the actual interval bounds.
    sa = sorted(range(len(corpus) + 1), key=lambda p: corpus[p:])
    k = 3
    depths = [6, 80, 10, 1, 8, 10, 9]  # unsorted, clamped and repeated
    ladder = ['--rungs', ','.join(map(str, depths))]
    for minimum in [4, 8]:
        flags = ['--min-len', str(minimum)]
        for query in queries:
            def hit(depth):
                suffix = query[-depth:]
                data = sp.check_output([*cmd, suffix, *flags, '-k', str(k), '--limit', str(k),
                                        '--jsonl'], stderr=sp.PIPE)
                if not data:
                    return len(suffix), 0, 0, 0, 0, 0, []
                obj = json.loads(data)
                start, size = obj['query_start'], obj['query_len']
                pattern = suffix[start:start + size]
                rows = [i for i, p in enumerate(sa) if corpus.startswith(pattern, p)]
                l, r = rows[0], rows[-1] + 1
                assert obj['occurrences'] == r - l and obj['positions'] == sa[l:min(l + k, r)]
                return len(suffix), start + len(query) - len(suffix), size, l, r, r - l, obj['positions']

            full = hit(len(query))
            entries = [hit(depth) for depth in depths]
            for pos, v2, docs in [(False, False, False), (True, False, False),
                                  (True, True, False), (True, True, True)]:
                def positions(offsets):
                    n = len(offsets)
                    fields = U32.pack(n) + (U32.pack(0) if v2 else b'')
                    fields += struct.pack(f'<{n}Q', *offsets)
                    if docs:
                        fields += struct.pack(f'<{n}Q', *(p >= doc1_start for p in offsets))
                    return fields

                expected = LEGACY.pack(full[2], full[1], full[5])
                if pos:
                    expected += positions(full[-1])
                expected += U32.pack(len(entries))
                for entry in entries:
                    expected += struct.pack('<IIIQQQ', *entry[:-1])
                    expected += positions(entry[-1]) if pos else U32.pack(0)
                opts = (['--positions', '-k', str(k)] if pos else [])
                if v2:
                    opts.append('--positions-v2')
                if docs:
                    opts.append('--with-docs')
                reply, = serve(cmd, [query], *flags, *ladder, *opts)
                assert reply == expected, (query, minimum, opts, entries, reply, expected)


def check_filters(cmd, doc1_start):
    q = b'??sunlight'
    base = ['--positions', '--positions-v2']
    # Derive the per-row LF eligibility independently from the shipped v1 lane.
    # Compare exact bytes for the full window and a rung, including filter
    # counts *up to the Kth surviving offset*, not over the whole interval.
    for budget in [None, 31, 1, 0]:
        lf = [] if budget is None else ['--positions-lf-budget', str(budget)]
        ref, = serve(cmd, [q], '--positions', '-k', '100', *lf)
        n, = U32.unpack_from(ref, 16)
        eligible = struct.unpack(f'<{n}Q', ref[20:])
        if budget is None:
            assert len(eligible) == 11 and eligible[-1] >= doc1_start  # doc 0 first
        for opts, reject, k in [
            (['--exclude-doc', '0'], lambda p: p < doc1_start, 1),
            (['--exclude-doc', '0', '--exclude-doc', '1'], lambda p: True, 2),
            (['--exclude-radius-pos', '20:10'], lambda p: 10 <= p <= 30, 3),
            (['--exclude-radius-pos', '0:20'], lambda p: p <= 20, 3),
            (['--exclude-radius-pos', f'{2**64-1}:{2**64-1}'], lambda p: True, 3),
            (['--exclude-doc', '1', '--exclude-radius-pos', '20:0'],
             lambda p: p >= doc1_start or p == 20, 9),
            (['--exclude-doc', '0', '--exclude-radius-pos', '20:0'],
             lambda p: p < doc1_start or p == 20, 2),
        ]:
            kept = []
            filtered = 0
            for p in eligible:
                if reject(p):
                    filtered += 1
                else:
                    kept.append(p)
                    if len(kept) == k:
                        break
            # Exercise v2 filters with and without the independent docs column.
            for docs in [False, True]:
                args = ['--with-docs'] if docs else []
                reply, = serve(cmd, [q], *base, '-k', str(k), *args, *opts, *lf, '--rungs', '8')
                n = len(kept)
                block = struct.pack(f'<II{n}Q', n, filtered, *kept)
                if docs:
                    block += struct.pack(f'<{n}Q', *(p >= doc1_start for p in kept))
                expected = ref[:16] + block + U32.pack(1)
                assert reply.startswith(expected)
                depth, start, size, l, r, width = struct.unpack_from('<IIIQQQ', reply, len(expected))
                assert (depth, start, size, r - l, width) == (8, 2, 8, 11, 11)
                assert reply[len(expected) + 36:] == block


def main(xsa, baseline=None):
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

        k = 3
        options = ['--positions', '-k', str(k)]
        v1 = serve(cmd, queries, *options)

        def bounded(budget):
            return serve(cmd, queries, *options, '--positions-lf-budget', str(budget))

        assert bounded(len(corpus) + 1) == v1  # identical full frames, even the miss
        capped = bounded(1)
        for q, legacy, reply in zip(queries, base, capped):
            assert reply[:16] == legacy
            length, start, width = LEGACY.unpack(legacy)
            count, = U32.unpack_from(reply, 16)
            offsets = struct.unpack(f'<{count}Q', reply[20:])  # exact size, no trailing bytes
            assert count <= min(k, width) and len(set(offsets)) == count
            assert all(corpus[p:p + length] == q[start:start + length] for p in offsets)
        # S=0 is legal and means anchor-only rows: every returned offset is
        # still a valid occurrence, but the producer may find none.
        unwalked = bounded(0)
        for q, legacy, reply in zip(queries, base, unwalked):
            assert reply[:16] == legacy
            length, start, width = LEGACY.unpack(legacy)
            count, = U32.unpack_from(reply, 16)
            offsets = struct.unpack_from(f'<{count}Q', reply[20:])
            assert count <= min(k, width) and len(set(offsets)) == count
            assert all(corpus[p:p + length] == q[start:start + length] for p in offsets)
        # Only the END row is anchored in this tiny index. Offset 0 reaches
        # that anchor in exactly one LF move, but is not among the first K
        # sunlight rows. Stopping on a skip or after K attempts would lose it.
        assert 0 not in struct.unpack('<3Q', v1[0][20:])
        assert capped[0][16:] == struct.pack('<IQ', 1, 0)
        # Four offsets qualify with S=31: fill K after skips, preserving row
        # order rather than sorting the offsets or taking the whole interval.
        assert bounded(31)[0] == base[0] + struct.pack('<I3Q', k, 20, 0, 30)
        # A unique hit can have zero returned positions (distinct from a miss).
        assert capped[1] == base[1] + U32.pack(0)

        if baseline:
            old_cmd = [baseline, 'mem', index]
            for flags in [[], options, [*options, '--positions-lf-budget', '0'],
                          [*options, '--positions-lf-budget', '31']]:
                assert serve(old_cmd, queries, *flags) == serve(cmd, queries, *flags)

        check_rungs(cmd, queries, corpus, len(first))
        check_filters(cmd, len(first))

        for options, data, error in [
            (['--serve', '--rungs', '8,0'], b'', b'positive byte depths'),
            (['--serve', '--rungs', '3,'], b'', b'positive byte depths'),
            (['sunlight', '--rungs', '1'], b'', b'requires --serve'),
            (['--serve', '--positions-v2'], b'', b'requires --serve --positions'),
            (['--serve', '--positions', '--with-docs'], b'', b'--positions-v2'),
            (['--serve', '--positions', '--exclude-doc', '0'], b'', b'--positions-v2'),
            (['--serve', '--positions', '--positions-lf-budget', '0', '--exclude-radius-pos', '1:1'],
             b'', b'--positions-v2'),
            (['--serve', '--positions', '--positions-v2', '--exclude-radius-pos', '1:-1'], b'', b'P:R'),
            (['--serve', '--positions'], U32.pack(0), b'zero-length query frame'),
            (['--serve', '--positions', '-k', '0'], b'', b'-k >= 1'),
            (['--serve', '-k', '1'], b'', b'requires --positions'),
            (['--serve', '--positions', '--jsonl'], b'', b'--jsonl'),
            (['--serve', '--positions', '--all-mems'], b'', b'--all-mems'),
            (['--serve', '--positions', '--positions-lf-budget', '-1'], b'', b'non-negative integer'),
            (['--serve', '--positions', '--positions-lf-budget', 'x'], b'', b'non-negative integer'),
            (['--serve', '--positions', '--positions-lf-budget'], b'', b'missing option value'),
            (['--serve', '--positions-lf-budget', '1'], b'', b'requires --serve --positions'),
            (['sunlight', '--positions', '--positions-lf-budget', '1'], b'', b'requires --serve --positions'),
        ]:
            p = sp.run([*cmd, *options], input=data, capture_output=True)
            assert p.returncode != 0 and not p.stdout and error in p.stderr, p
    print('mem --serve: legacy/v1 parity, suffix rungs, v2 m15 docids, bounded-LF exclusion and refusals passed')


if __name__ == '__main__':
    main(*(str(Path(binary).resolve()) for binary in sys.argv[1:]))
