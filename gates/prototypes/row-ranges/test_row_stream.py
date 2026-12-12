#!/usr/bin/env python3
"""Tiny gates for the row-stream reference module.

The expected wire is a Python brute-force suffix sort, independent of the
builder and of row_stream.cpp.  No XSA binary is needed.  If --tools and/or
--oracle are supplied, the production pfp_rows stream and the independent
C++ divsufsort stream must also be byte-identical.
"""
import argparse
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'xsa/tests'))
from pfp_parse import model, trigger  # independent PFP model

W = 8


def brute_rows(text):
    """The exact row43 wire from the definition, including virtual row zero."""
    n = len(text)
    order = sorted(range(n + 1), key=lambda p: text[p:])
    out = bytearray()
    previous = n
    for rank, p in enumerate(order):
        h = 0
        if rank:
            while max(previous, p) + h < n and text[previous + h] == text[p + h]:
                h += 1
        b = text[p - 1] if p else 256
        tag = (1 << 31) | ((h >> 32) << 20) | ((p >> 32) << 9) | b
        out += struct.pack('<III', p, h, tag)
        previous = p
    assert len(out) == 12 * (n + 1)
    return bytes(out)


def columns(text):
    tape, refs = model(text)
    m = len(tape)
    ranks = [0] * m
    for rank, j in enumerate(sorted(range(m), key=lambda j: tape[j:]), 1):
        ranks[j] = rank
    widths = [s for _, s, _ in refs]
    offsets = [8 * (len(refs) + 1)]
    words = []
    for p, stride, freq in refs:
        terminal = p + stride == len(text)
        words.append(text[p:p + stride + (0 if terminal else W)])
        offsets.append(offsets[-1] + len(words[-1]))
    return {
        'parse.u64': struct.pack(f'<{m}Q', *tape),
        'phrases.ref': b''.join(struct.pack('<3Q', *r) for r in refs),
        'inverse': struct.pack(f'<{m}Q', *ranks),
        'vocab': struct.pack(f'<{len(offsets)}Q', *offsets) + b''.join(words),
        'histogram': struct.pack('<256Q', *(text.count(c) for c in range(256))),
    }


def run(cmd, **kw):
    p = subprocess.run(list(map(str, cmd)), capture_output=True, timeout=120, **kw)
    assert p.returncode == 0, (cmd, p.returncode, p.stderr[-4000:])
    return p


def decode_wire(data):
    rows = []
    for p, h, tag in struct.iter_unpack('<III', data):
        assert tag >> 31 == 1
        rows.append((p | ((tag >> 9) & 2047) << 32,
                     h | ((tag >> 20) & 2047) << 32, tag & 511))
    return rows


def check_lcp_predecessor(text, data, label):
    """Explicitly check every row's p, h and predecessor from the definition."""
    n = len(text)
    rows = decode_wire(data)
    assert len(rows) == n + 1
    previous = n
    for rank, (p, h, b) in enumerate(rows):
        assert 0 <= p <= n, (label, rank, p)
        if rank == 0:
            assert (p, h, b) == (n, 0, text[-1]), (label, rank, p, h, b)
        else:
            want_h = 0
            while max(previous, p) + want_h < n and text[previous + want_h] == text[p + want_h]:
                want_h += 1
            want_b = text[p - 1] if p else 256
            assert h == want_h, (label, rank, p, h, want_h, previous)
            assert b == want_b, (label, rank, p, b, want_b)
        previous = p
    print(f'PASS {label} per-row p/h/b and predecessor/LCP exact rows={len(rows)}')


def check_trace(path, expected_backsteps, expected_union_backsteps, label):
    """The optional reference trace is an independent group/call s audit."""
    groups = {}
    order = []
    with open(path) as f:
        header = f.readline().rstrip('\n').split('\t')
        assert header == ['group', 'kind', 'call', 'seq', 's', 'local_previous', 'p', 'h', 'b']
        for line in f:
            fields = line.rstrip('\n').split('\t')
            group, kind, call, seq, s = int(fields[0]), fields[1], int(fields[2]), int(fields[3]), int(fields[4])
            assert seq == len(groups.get((group, kind, call), ())), (label, group, kind, call, seq)
            groups.setdefault((group, kind, call), []).append(s)
            order.append((group, kind, call, s))
    within_union = 0
    for (group, kind, call), seq in groups.items():
        if kind != 'union':
            continue
        assert all(a < b for a, b in zip(seq, seq[1:])), (label, group, call, seq)
        within_union += sum(b < a for a, b in zip(seq, seq[1:]))
    assert within_union == 0
    cross = sum(b[3] < a[3] for a, b in zip(order, order[1:]) if a[0] != b[0])
    within = sum(b[3] < a[3] for a, b in zip(order, order[1:]) if a[0] == b[0])
    assert within == 0, (label, within)
    assert cross == expected_backsteps, (label, cross, expected_backsteps)
    union = [x for x in order if x[1] == 'union']
    union_cross = sum(b[3] < a[3] for a, b in zip(union, union[1:]) if a[0] != b[0])
    assert union_cross == expected_union_backsteps, (label, union_cross, expected_union_backsteps)
    print(f'PASS {label} trace: per-group s strictly increasing; all {cross} backsteps cross group boundaries '
          f'({union_cross} in the union-only subsequence)')


def check(row_stream, oracle, tools, text, label, production_grant=64 << 20, expect_log=None):
    with tempfile.TemporaryDirectory(prefix='row-stream-') as td:
        d = Path(td)
        raw = d / 'raw'
        raw.write_bytes(text)
        cols = d / 'columns'
        cols.mkdir()
        cols_data = columns(text)
        for name, data in cols_data.items():
            (cols / name).write_bytes(data)
        expected = brute_rows(text)
        out = d / 'prototype.row43'
        trace = d / 'prototype.trace.tsv'
        log = run([row_stream, raw, cols, out, trace]).stderr
        got = out.read_bytes()
        assert got == expected, f'{label}: prototype differs from independent suffix oracle'
        assert len(got) == 12 * (len(text) + 1)
        check_lcp_predecessor(text, got, label)
        sha = hashlib.sha256(got).hexdigest()
        classes = {}
        for key in (b'singleton_groups', b'shared_groups', b'singleton_rows', b'shared_rows',
                    b'successor_backsteps', b'union_successor_backsteps',
                    b'within_group_backsteps', b'cross_group_backsteps',
                    b'within_union_backsteps', b'cross_union_backsteps',
                    b'rmq_queries', b'cursor_checks', b'formula_rows', b'formula_mismatch',
                    b'exact_window_paths', b'exact_window_passes', b'exact_window_rows',
                    b'inverse_writes'):
            token = key + b'='
            classes[key.decode()] = int(log.split(token)[1].split()[0])
        assert classes['inverse_writes'] == 0
        assert classes['formula_mismatch'] == 0
        assert classes['formula_rows'] == len(text), classes
        assert classes['within_group_backsteps'] == 0, classes
        assert classes['within_union_backsteps'] == 0, classes
        assert classes['cross_group_backsteps'] == classes['successor_backsteps'], classes
        assert classes['cross_union_backsteps'] == classes['union_successor_backsteps'], classes
        assert classes['exact_window_paths'] == classes['shared_groups'], classes
        assert classes['exact_window_rows'] == classes['shared_rows'], classes
        check_trace(trace, classes['successor_backsteps'],
                    classes['union_successor_backsteps'], label)
        print(f'PASS {label} bytes={len(text)} rows={len(text)+1} sha256={sha} '
              + ' '.join(f'{k}={v}' for k, v in classes.items()))
        if oracle:
            oracle_out = d / 'oracle.row43'
            first = run([oracle, raw, '--rows', oracle_out]).stdout.decode().strip()
            assert oracle_out.read_bytes() == expected, f'{label}: C++ oracle differs'
            assert f'sha256={sha}' in first, (first, sha)
            print(f'PASS {label} independent divsufsort oracle: exact')
        if tools:
            tools = Path(tools)
            for f in ('parse.u64', 'phrases.ref', 'inverse', 'vocab'):
                os.link(cols / f, d / ('prod-' + f))
            # pfp_rows consumes a private directory, never the fixture columns.
            prod_cols = d / 'prod-columns'
            prod_cols.mkdir()
            for f in ('parse.u64', 'phrases.ref', 'inverse', 'vocab'):
                os.link(cols / f, prod_cols / f)
            env = dict(os.environ, XSA_PFP_KEEP_COLUMNS='1', OMP_NUM_THREADS='2')
            p = run([tools / 'pfp_rows', raw, prod_cols, '1', str(production_grant), str(production_grant)], env=env)
            assert p.stdout == expected, f'{label}: production pfp_rows differs'
            assert len(list(prod_cols.iterdir())) == 4
            if expect_log:
                assert expect_log in p.stderr, (label, expect_log, p.stderr[-4000:])
                line = next(x for x in p.stderr.splitlines() if expect_log in x)
                print(f'PASS {label} production path: {line.decode()}')
            print(f'PASS {label} production pfp_rows: exact')
        return classes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--row-stream', type=Path, default=HERE / 'row_stream')
    ap.add_argument('--oracle', type=Path, help='optional independent C++ oracle')
    ap.add_argument('--tools', type=Path, help='optional bundle with pfp_rows')
    a = ap.parse_args()
    build_dir = None
    if not a.row_stream.exists():
        # The tiny gate needs only a C++ compiler, not an XSA/product binary.
        # Build our own reference module if the caller did not supply it.
        if a.row_stream != HERE / 'row_stream':
            raise SystemExit(f'missing prototype binary: {a.row_stream}')
        build_dir = tempfile.TemporaryDirectory(prefix='row-stream-build-')
        a.row_stream = Path(build_dir.name) / 'row_stream'
        run([os.environ.get('CXX', 'g++'), '-O2', '-std=c++20',
             HERE / 'row_stream.cpp', '-o', a.row_stream])
    rng_cases = [
        ('one', b'x'),
        ('nul-high', bytes([255, 0, 30])),
        ('dense-a', b'a' * 129),
        ('dense-comma', b',' * 135),
        ('overlap', (b'a' + b'b' * 15) * 5 + b'Z'),
        ('random', __import__('random').Random(733).randbytes(8192).replace(b'\xff', b'\x00')),
    ]
    totals = dict(singleton_groups=0, shared_groups=0, singleton_rows=0, shared_rows=0,
                  successor_backsteps=0, union_successor_backsteps=0,
                  within_group_backsteps=0, cross_group_backsteps=0,
                  within_union_backsteps=0, cross_union_backsteps=0,
                  rmq_queries=0, cursor_checks=0, formula_rows=0, formula_mismatch=0,
                  exact_window_paths=0, exact_window_passes=0, exact_window_rows=0,
                  inverse_writes=0)
    for label, text in rng_cases:
        c = check(a.row_stream, a.oracle, a.tools, text, label)
        for k in totals:
            totals[k] += c[k]
    # Equal complete representatives in different words must be ordered by
    # successor rank, not by occurrence ordinal.  This is the production
    # suite's shared-representative construction.
    tr = next(i.to_bytes(8, 'big') for i in range(1000) if trigger(i.to_bytes(8, 'big')))
    text = b''.join(tr + bytes([i]) + b'common-tail!' for i in range(1, 64)) + tr
    c = check(a.row_stream, a.oracle, a.tools, text, 'shared-representatives')
    for k in totals:
        totals[k] += c[k]
    assert c['shared_groups'] >= 2 and c['union_successor_backsteps'] > 0, c
    # Force the production planner's exact class (PFP_EQUALITY_SPLIT): at this
    # grant the 498 identical finite-key descriptors cannot fit in `slots`, so
    # exact_windows drains them in two successor-rank passes.  Without --tools
    # the reference still exercises its exact-window twin on every union group.
    text = b''.join(tr + i.to_bytes(3, 'big') + b'common-tail!' for i in range(1, 513)) + tr
    c = check(a.row_stream, a.oracle, a.tools, text, 'equality-window',
              production_grant=2987000, expect_log=b'PFP_EQUALITY_SPLIT')
    for k in totals:
        totals[k] += c[k]
    assert c['shared_groups'] >= 2 and c['union_successor_backsteps'] > 0, c
    assert c['exact_window_rows'] == c['shared_rows'], c
    # The seam text has long common tails and forces additional duplicates.
    tail = bytes(__import__('random').Random(83).choice(b'jklmnop') for _ in range(3500))
    text = b'aaacdbbe' + tail + b'aaacdbbe' + tail[200:600] + b'aaa'
    c = check(a.row_stream, a.oracle, a.tools, text, 'dense-ties')
    for k in totals:
        totals[k] += c[k]
    assert totals['shared_groups'] and totals['shared_rows'], totals
    assert totals['singleton_rows'], totals
    assert totals['within_group_backsteps'] == 0, totals
    assert totals['within_union_backsteps'] == 0, totals
    print('PASS all row classes exercised; aggregate ' +
          ' '.join(f'{k}={v}' for k, v in totals.items()))


if __name__ == '__main__':
    main()
