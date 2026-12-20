#!/usr/bin/env python3
"""Differential fixture gate for the parallel View::from_parse scatter.

Usage: python3 -B xsa/tests/raw_rank_view64_scatter.py [CXX]

Compiles xsa/tests/raw_rank_view64_scatter_test.cpp and runs:
  * exhaustive small inverse/parse permutations and repeated/wide fixtures at
    1..16 workers (anonymous and file-backed scratch),
  * corrupt inverse/parse/width fixtures, each in its own process, expecting
    the exact refusal cause and exit 75.
"""
from pathlib import Path
import subprocess as sp
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(__file__).resolve().with_name('raw_rank_view64_scatter_test.cpp')
REFUSALS = {
    'duplicate-inverse': 'raw_rank_view64 refused: PFP inverse permutation',
    'zero-inverse': 'raw_rank_view64 refused: PFP text-order token or rank',
    'large-inverse': 'raw_rank_view64 refused: PFP text-order token or rank',
    'eof-early': 'raw_rank_view64 refused: PFP text-order token or rank',
    'id-out-of-range': 'raw_rank_view64 refused: PFP text-order token or rank',
    'incomplete-tape': 'raw_rank_view64 refused: incomplete PFP tape',
    'typemeta-zero-freq': 'raw_rank_view64 refused: PFP typemeta extent',
    'typemeta-overflow': 'raw_rank_view64 refused: PFP typemeta extent',
    'typemeta-terminal': 'raw_rank_view64 refused: nonunique terminal phrase',
    'vocab-stride': 'raw_rank_view64 refused: vocab stride/overlap',
    'dictionary-census': 'raw_rank_view64 refused: PFP dictionary census',
}


def main():
    cxx = sys.argv[1] if len(sys.argv) > 1 else 'g++'
    with tempfile.TemporaryDirectory(prefix='raw-view64-scatter-') as tmp:
        exe = Path(tmp) / 'raw_rank_view64_scatter_test'
        sp.run([cxx, '-O2', '-std=c++20', '-fopenmp', '-I', str(ROOT),
                str(SOURCE), '-o', str(exe)], check=True, cwd=ROOT)
        valid = sp.run([str(exe)], capture_output=True, text=True, timeout=120)
        assert valid.returncode == 0, (valid.returncode, valid.stdout, valid.stderr)
        assert 'PASS exhaustive inverse/parse permutations' in valid.stdout, valid.stdout
        for name, needle in REFUSALS.items():
            p = sp.run([str(exe), 'corrupt', name], capture_output=True, text=True, timeout=30)
            assert p.returncode == 75, (name, p.returncode, p.stderr)
            assert needle in p.stderr, (name, p.stderr)
        for leftover in ('/tmp/scatter-parse.u64', '/tmp/scatter-phrases.ref',
                         '/tmp/scatter-inverse'):
            assert not Path(leftover).exists(), leftover
        print(f'PASS parallel View::from_parse scatter: exhaustive fixtures + {len(REFUSALS)} refusals')


if __name__ == '__main__':
    main()
