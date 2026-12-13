#!/usr/bin/env python3
"""Exact differential tests for the opt-in parallel pfp row funnel.

Usage: pfp_row_funnel.py PATH/TO/TOOLS

TOOLS needs pfp_parse, stream_rank and pfp_rows.  Each case builds private
columns once, then runs the control (XSA_PFP_ROW_FUNNEL unset) and the
candidate on separate hard-linked copies.  The candidate must reproduce the
manifest, every row shard and every sideband byte for the same `-j`/shard
geometry; unsupported modes must fail by name rather than fall back.
"""
import os
from pathlib import Path
import random
import shutil
import subprocess as sp
import sys
import tempfile
from pfp_parse import run


def tree_bytes(root):
    return {p.name: p.read_bytes() for p in Path(root).iterdir() if p.is_file()}


def main(tools):
    tools = Path(tools).resolve()
    lanes = min(4, len(os.sched_getaffinity(0)))
    assert lanes >= 1
    # Random bytes move cuts off the intended row; the repeated prefix/suffix
    # create long runs and shared representatives.  With 4 lanes this fixture
    # exercises all four sideband shards on the reference geometry.
    text = (b'abcde' * 2000 + random.Random(99).randbytes(400000).replace(b'\xff', b'\x00')
            + b'Z' * 10000)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw = root / 'raw'
        raw.write_bytes(text)
        cols = root / 'cols'
        cols.mkdir()
        run([tools / 'pfp_parse', raw, cols, lanes, 128 << 20, 128 << 20])
        run([tools / 'stream_rank', 'inverse', cols / 'parse.u64', cols / 'inverse', lanes, 128 << 20])
        run([tools / 'pfp_parse', 'vocab', raw, cols])

        def arm(name, extra_env, shards=4, sideband=False, extra_args=()):
            work = root / name
            inputs = work / 'columns'
            out = work / 'out'
            inputs.mkdir(parents=True)
            out.mkdir()
            for f in ('parse.u64', 'phrases.ref', 'inverse', 'vocab', 'histogram'):
                os.link(cols / f, inputs / f)
            env = dict(os.environ)
            for name in ('XSA_PFP_ROW_FUNNEL', 'XSA_PFP_CUT_INSIDE_RUN',
                         'XSA_PFP_ROW_FUNNEL_QUEUE', 'XSA_M20_LOOKUPS', 'XSA_PFP_SIDEBAND'):
                env.pop(name, None)
            env.update(extra_env)
            if sideband:
                env['XSA_M20_LOOKUPS'] = 'sideband'
            else:
                env.pop('XSA_M20_LOOKUPS', None)
            cmd = [tools / 'pfp_rows', raw, inputs, lanes, 128 << 20, 128 << 20,
                   '--band-sinks', shards, '--band-sink-glob', out / 'rows.%d',
                   '--band-manifest', out / 'bands.json']
            if sideband:
                cmd += ['--band-sideband-glob', out / 'sideband.%d']
            cmd += list(extra_args)
            p = sp.run([str(x) for x in cmd], capture_output=True, env=env, timeout=180)
            return p, out

        def exact(control, candidate):
            assert control[0].returncode == candidate[0].returncode == 0, (control[0].stderr[-2000:], candidate[0].stderr[-2000:])
            a, b = tree_bytes(control[1]), tree_bytes(candidate[1])
            assert set(a) == set(b), (sorted(a), sorted(b))
            for name in sorted(a):
                assert a[name] == b[name], name
            return len(a)

        # Ordinary direct-lookup route: rows and manifest exact.
        c = arm('control-plain', {})
        p = arm('candidate-plain', {'XSA_PFP_ROW_FUNNEL': 'parallel'})
        files = exact(c, p)
        assert any(n.startswith('rows.') for n in tree_bytes(p[1]))
        assert not any(n.endswith('.transport') or n.endswith('.runs') for n in tree_bytes(p[1]))
        # Final-row direct admission is a separate opt-in.  It must produce the
        # same files without any transport/run-table residue.
        d = arm('direct-plain', {'XSA_PFP_ROW_FUNNEL': 'direct'})
        exact(c, d)
        assert not any(n.endswith('.transport') or n.endswith('.runs') for n in tree_bytes(d[1]))
        # Replaying the same candidate attempt is deterministic and leaves no
        # private transport/grid residue (corruption/resume is the caller's
        # hash-receipt decision; pfp_rows itself must not half-publish files).
        p2 = arm('candidate-replay', {'XSA_PFP_ROW_FUNNEL': 'parallel'})
        assert tree_bytes(p[1]) == tree_bytes(p2[1])

        if lanes >= 4:
            # The default shard context mode is sideband: exact rows, manifest
            # and per-shard sidebands.
            c = arm('control-sideband', {}, sideband=True)
            p = arm('candidate-sideband', {'XSA_PFP_ROW_FUNNEL': '1'}, sideband=True)
            exact(c, p)
            assert len(list(p[1].glob('sideband.*'))) == 4
            d = arm('direct-sideband', {'XSA_PFP_ROW_FUNNEL': 'direct'}, sideband=True)
            exact(c, d)
            assert len(list(d[1].glob('sideband.*'))) == 4

        # Unsupported candidate modes fail closed by name.
        p, _ = arm('candidate-single', {'XSA_PFP_ROW_FUNNEL': 'parallel'}, shards=1)
        assert p.returncode != 0 and b'requires the --band-sinks row route' in p.stderr
        p, _ = arm('candidate-summary', {'XSA_PFP_ROW_FUNNEL': 'parallel'},
                   extra_args=('--band-summary-glob', root / 'summary.%d',
                               '--band-summary-histogram', cols / 'histogram'))
        assert p.returncode != 0 and b'does not support --band-summary-glob' in p.stderr
        p, _ = arm('candidate-cut-hook', {'XSA_PFP_ROW_FUNNEL': 'parallel',
                                          'XSA_PFP_CUT_INSIDE_RUN': '1'})
        assert p.returncode != 0 and b'does not support XSA_PFP_CUT_INSIDE_RUN' in p.stderr
        # Direct range summaries are an exact production route: the direct
        # rows and the per-group summary Wires must both match the control.
        c = arm('control-summary', {},
                extra_args=('--band-summary-glob', root / 'control-summary.%d',
                            '--band-summary-histogram', cols / 'histogram'))
        d = arm('direct-summary', {'XSA_PFP_ROW_FUNNEL': 'direct'},
                extra_args=('--band-summary-glob', root / 'direct-summary.%d',
                            '--band-summary-histogram', cols / 'histogram'))
        exact(c, d)
        cs = sorted(root.glob('control-summary.*'))
        ds = sorted(root.glob('direct-summary.*'))
        assert len(cs) == len(ds) == 4, (cs, ds)
        for a, b in zip(cs, ds):
            assert a.read_bytes() == b.read_bytes(), a.name
        assert len(list(root.glob('direct-summary.*'))) == 4
        if lanes >= 4:
            # Production shard context uses the sideband and range summaries
            # together; both artifact families must be exact.
            c = arm('control-summary-sideband', {}, sideband=True,
                    extra_args=('--band-summary-glob', root / 'control-ss.%d',
                                '--band-summary-histogram', cols / 'histogram'))
            d = arm('direct-summary-sideband', {'XSA_PFP_ROW_FUNNEL': 'direct'},
                    sideband=True,
                    extra_args=('--band-summary-glob', root / 'direct-ss.%d',
                                '--band-summary-histogram', cols / 'histogram'))
            exact(c, d)
            cs = sorted(root.glob('control-ss.*'))
            ds = sorted(root.glob('direct-ss.*'))
            assert len(cs) == len(ds) == 4, (cs, ds)
            for a, b in zip(cs, ds):
                assert a.read_bytes() == b.read_bytes(), a.name
        print(f'PASS parallel row funnel: exact transport and direct rows/manifest '
              f'({files} files), sideband={lanes >= 4}, deterministic replay, '
              f'direct range summaries, fail-closed transport modes')


if __name__ == '__main__':
    main(Path(sys.argv[1]))
