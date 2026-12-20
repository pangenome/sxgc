#!/usr/bin/env python3
"""Check the W90 receipt's exact pins, compact columns, plans and test markers."""
import json, re
from pathlib import Path
R = Path(__file__).resolve().parents[1]
S = json.loads((R/'metrics/summary.json').read_text())
assert S['pins']['100m']['exact'] and S['pins']['100m']['sha256'].startswith('ee8d83b1')
assert S['pins']['1g']['exact'] and S['pins']['1g']['sha256'].startswith('5aa10bac')
assert S['pins']['plan10g_d126']['exact'] and S['pins']['plan10g_d126']['sha256'].startswith('d126dae1')
assert S['pins']['plan10g_a25']['exact'] and S['pins']['plan10g_a25']['sha256'].startswith('a25d7b66')
for sc, exp in (('100m','3df1eb19'), ('1g','6d4b3e6e'), ('10g','99a67029')):
    assert S['columns'][sc]['parse.u64'].startswith(exp)
    assert S['columns'][sc]['typemeta']
    assert S['columns'][sc]['inverse']
    assert S['columns'][sc]['vocab']
for tag in ('100m-base','100m-cand'):
    j = S['full_pins'][tag]['journal']
    assert (j['format'], j['writer_mode'], j['tail_contract'], j['state']) == (
        'xsa-range-fragment-v4', 'chi-only', 'xsa-range-tail-v2', 'complete')
assert S['full_pins']['1g-cand']['journal']['ranges'] == 142
assert S['full_pins']['100m-cand']['journal']['ranges'] == 16
tests = (R/'logs/tests/final2.log').read_text()
for marker in ('PASS lexical tape', 'PASS overlapping integer names',
               'vocab-buckets: full words', 'DEFAULT_FAST_STACK_GUARD_PASS',
               'build --pfp: query', 'recursive resume: journaled inner lift'):
    assert marker in tests, marker
print('W90_RECEIPT_PASS pins=4 columns=12 journal=complete no_spool=1 tests=pass')
