#!/usr/bin/env python3
"""Gate the bridge JSON contract against a raw byte scan and a tiny explicit SA.
Usage: python3 xsa/tests/bridge.py PATH/TO/xsa
"""
from bisect import bisect_right
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory


def run(*args, error=None):
    p = subprocess.run(args, capture_output=True, text=True, timeout=90)
    if error is not None:
        assert p.returncode != 0 and not p.stdout and error in p.stderr, (args, p)
        return
    assert p.returncode == 0, (args, p.stderr)
    return p.stdout


def build(xsa, root, docs):
    directory = root / 'input'
    directory.mkdir(parents=True)
    for i, doc in enumerate(docs):
        (directory / str(i)).write_bytes(doc)
    tape = root / 'corpus.bin'
    tape.write_bytes(b''.join(docs))
    index = root / 'index'
    run(xsa, 'build', '--input', directory, '-j', '4', '-m', '256M',
        '--shards', '1', '-T', root / 'scratch', '-o', index)
    return index, tape


def gate(xsa, root):
    phrase = b'long bridge phrase'
    a = b'?' + phrase + b'Z ' + phrase + b'Y ' + b'XYZtail'
    b = b'l! ' + phrase + b'Z. \x00\xff XYZ'
    c = b'tail...\x00\xff end'
    docs = [a, b, c]
    index, tape = build(xsa, root, docs)
    corpus = tape.read_bytes()
    starts = [0, len(a), len(a) + len(b), len(corpus)]

    # In the physical index the lexicographic order is that of m7-remapped
    # bytes; it need not be the raw corpus order (notably on NUL).
    data = index.read_bytes()
    count, = struct.unpack_from('<I', data, 32)
    m7, = [m for m in struct.iter_unpack('<IIQQQII', data[-40*count:]) if m[0] == 7]
    mapped = corpus.translate(data[m7[2]:m7[2] + 256])
    sa = sorted(range(len(corpus) + 1), key=lambda p: mapped[p:])

    def doc(p):
        return bisect_right(starts, p) - 1

    def check(p, excluded, n=None, budget=None, min_len=None):
        query = corpus[p:starts[doc(p) + 1]][:n]
        # Independent reference: byte-by-byte longest common prefix at every
        # eligible starting position, no index and no length-probe strategy.
        longest = 0
        for i in range(len(corpus)):
            if doc(i) == excluded:
                continue
            length = 0
            while length < len(query) and i + length < len(corpus) and query[length] == corpus[i + length]:
                length += 1
            longest = max(length, longest)
        args = [xsa, 'bridge', index, '--corpus', tape, '--from-pos', str(p), '--exclude-doc', str(excluded)]
        if n is not None:
            args.extend(['--max-len', str(n)])
        if budget is not None:
            args.extend(['--row-budget', str(budget)])
        if min_len is not None:
            args.extend(['--min-len', str(min_len)])
        hit = json.loads(run(*args))
        cap = 32 if budget is None else budget
        assert hit['complete'] is (not hit['budget_exhausted'])
        assert hit['rows_examined'] <= cap == hit['row_budget']
        if hit['complete']:
            assert hit['L'] == (longest if longest >= (min_len or 1) else 0), (args, hit, longest)
        else:
            assert hit['rows_examined'] == cap and hit['L'] <= longest
        assert hit['effective_max_len'] == len(query) and hit['source_docid'] == doc(p)
        length = hit['L']
        assert hit['found'] == int(length > 0)
        assert hit['min_len'] == (min_len or 1)
        if length:
            # Exact unfiltered interval AND the first eligible SA row.
            rows = [r for r, i in enumerate(sa) if corpus.startswith(query[:length], i)]
            assert rows == list(range(*hit['interval'])), (hit, rows)
            pos = next(sa[r] for r in rows if doc(sa[r]) != excluded)
            assert hit['position'] == pos and hit['docid'] == doc(pos)
            assert hit['doc_offset'] == pos - starts[doc(pos)]
            assert corpus[pos:pos + length] == query[:length]
        else:
            assert all(hit[key] is None for key in ['position', 'interval', 'docid', 'doc_offset'])
        return hit

    # Same phrase twice in A. The extra Z after the first copy IS in B;
    # the extra Y after the second is not. End of the source doc is default.
    first = check(1, 0)
    second = check(a.rindex(phrase), 0)
    assert first['complete'] and first['L'] == len(phrase) + 1 and first['docid'] == 1
    assert second['complete'] and second['L'] == len(phrase) and second['docid'] == 1
    assert check(1, 0, min_len=first['L'])['L'] == first['L']
    below = check(1, 0, min_len=first['L'] + 1)
    assert below['complete'] and below['found'] == 0 and below['L'] == 0
    assert below['interval'] is None and below['position'] is None
    assert check(1, 0, min_len=1)['min_len'] == 1
    absent = check(0, 0)
    assert absent['complete'] and absent['L'] == 0
    # Nested failure intervals need no second locate. The 47-, 1-, 24-,
    # 12-, 18-, 21-, 19-, 20-byte probes cost 1+1+0+2+2+0+1+0 rows.
    assert first['rows_examined'] == 7
    assert absent['rows_examined'] == 1
    exact = check(1, 0, budget=first['rows_examined'])
    assert exact['complete'] and exact['position'] == first['position']
    partials = [check(1, 0, budget=k) for k in range(first['rows_examined'])]
    assert all(h['budget_exhausted'] for h in partials)
    partial = next(h for h in partials if 0 < h['L'] < first['L'])
    assert partials[0]['rows_examined'] == 0 and partials[0]['L'] == 0
    assert check(1, 0, n=3)['L'] == 3
    # Target start in B, match continues into C. Conversely, query bytes
    # at B's last 3 bytes MUST NOT be extended using C's first bytes.
    cross = check(a.index(b'XYZ'), 0)
    assert cross['L'] == 7 and cross['position'] + 3 == starts[2]
    assert check(starts[2] - 3, 1, n=100)['L'] == 3
    assert check(len(corpus) - 1, 0, n=100)['L'] == 1
    # D need not equal the source document. Includes m7-remapped raw bytes.
    assert check(0, 2)['L'] == len(a)
    assert check(starts[1] + b.index(b'\x00'), 1)['L'] == 3

    for p in range(len(corpus)):
        for excluded in range(len(docs)):
            n = [None, 1, 7][(p + excluded) % 3]
            assert check(p, excluded, n=n, budget=1024)['complete']

    cmd = [xsa, 'bridge', index]
    run(*cmd, '--exclude-doc', '0', '--from-pos', '0', error='--corpus')
    run(*cmd, '--exclude-doc', '0', '--from-pos', str(len(corpus)), '--corpus', tape, error='--from-pos')
    run(*cmd, '--exclude-doc', '3', '--from-pos', '0', '--corpus', tape, error='--exclude-doc')
    for option, value in [('--max-len', '-1'), ('--max-len', '0'), ('--max-len', 'nan'), ('--min-len', '0'), ('--row-budget', '-1')]:
        run(*cmd, '--exclude-doc', '0', '--from-pos', '0', '--corpus', tape, option, value, error=option)
    run(*cmd, '--exclude-doc', '0', '--from-pos', '0', '--corpus', tape, '--min-len', '999999', error='--min-len')
    tape.write_bytes(corpus[:-1])
    run(*cmd, '--exclude-doc', '0', '--from-pos', '0', '--corpus', tape, error='--corpus length')
    # A same-length mismatch at a witness is detectable without a corpus hash.
    changed = bytearray(corpus)
    changed[first['position']] ^= 1
    tape.write_bytes(changed)
    run(*cmd, '--exclude-doc', '0', '--from-pos', '1', '--corpus', tape, error='witness bytes disagree')

    for name, answer in [('longest', first), ('shorter', second), ('partial', partial), ('none', absent), ('cross', cross)]:
        print(f'{name}: {json.dumps(answer, sort_keys=True)}')


def main(xsa):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        gate(xsa, root / 'oracle')
        index, tape = build(xsa, root / 'rank-limit', [b'x' * 4097, b'y'])
        args = [xsa, 'bridge', index, '--corpus', tape, '--exclude-doc', '0', '--from-pos', '0']
        run(*args, error='effective length 4097 exceeds prototype rank-work limit 4096')
        assert json.loads(run(*args, '--max-len', '1', '--row-budget', '1'))['budget_exhausted']
    print('bridge: exact, partial, boundary, raw byte, interval, and refusal checks passed')


if __name__ == '__main__':
    main(str(Path(sys.argv[1]).resolve()))
