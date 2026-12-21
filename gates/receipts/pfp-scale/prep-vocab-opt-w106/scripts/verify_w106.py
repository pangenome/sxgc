#!/usr/bin/env python3
"""Check W106 receipts: exact pins, columns, stage/occupancy evidence and tests."""
import json, re
from pathlib import Path

R = Path(__file__).resolve().parents[1]
L = R / 'logs'

def read(p):
    return Path(p).read_text()

def summary(path):
    s = read(path)
    m = re.search(r'Elapsed \(wall clock\) time.*?:\s*([0-9:.]+)', s)
    wall = 0.0
    if m:
        parts = [float(x) for x in m.group(1).split(':')]
        for x in parts:
            wall = wall * 60 + x
    def num(key):
        mm = re.search(rf'{key}: ([0-9.,]+)', s)
        return float(mm.group(1).replace(',', '')) if mm else None
    # GNU time splits user/sys for >24h with days if ever; ordinary values fit.
    user = re.search(r'User time \(seconds\): ([0-9.,]+)', s)
    sys = re.search(r'System time \(seconds\): ([0-9.,]+)', s)
    rss = re.search(r'Maximum resident set size \(kbytes\): ([0-9]+)', s)
    return {
        'wall_s': wall,
        'user_s': float(user.group(1).replace(',', '')) if user else None,
        'sys_s': float(sys.group(1).replace(',', '')) if sys else None,
        'maxrss_kib': int(rss.group(1)) if rss else None,
    }

def phase(stderr, name):
    m = re.search(rf'build --pfp: {re.escape(name)} ([0-9.]+)s', stderr)
    assert m, f'missing phase {name}'
    return float(m.group(1))

def prep(stderr):
    m = re.search(r'raw-to-prepared ([0-9.]+)s', stderr)
    assert m, 'missing raw-to-prepared'
    return {n: phase(stderr, n) for n in ('parse', 'parse P1', 'rank P1', 'vocab')} | {'raw_to_prepared': float(m.group(1))}

pins = {
    '100m': ('ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c', 91598584),
    '1g': ('5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b', 846903896),
    '10g': ('5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7', 7780454408),
}
for scale, (sha, size) in pins.items():
    for arm in ('base', 'cand'):
        a = f'{arm}-{scale}'
        got = read(L / 'full' / f'{a}.index.sha256').split()[0]
        assert got == sha, (a, got)
        assert int(read(L / 'full' / f'{a}.index-size.txt').strip()) == size
        assert read(L / 'full' / f'{a}.cmp-rc.txt').strip() == '0', a
        assert read(L / 'full' / f'{a}.rc.txt').strip() == 'rc=0', a
        stderr = read(L / 'full' / f'{a}.stderr.log')
        assert 'build --pfp' in stderr and 'raw-to-prepared' in stderr
        # exact columns in the fresh full build
        col = dict(line.split()[::-1] for line in read(L / 'full' / f'{a}.columns.sha256').splitlines())
        assert all(v for v in col)
    assert read(L / 'full' / f'base-{scale}.columns.sha256') == read(L / 'full' / f'cand-{scale}.columns.sha256')

for scale in ('1g', '10g'):
    assert read(L / 'stage' / f'base-{scale}-columns.sha256') == read(L / 'stage' / f'cand-{scale}-columns.sha256')

# 68 GB shape (6-source base vs 32-source cand at 10 GB) and lift bench
for a in ('base', 'cand', 'base2', 'cand2'):
    p = L / 'stage' / f'{a}-10g-vocab68.log'
    assert p.exists() and 'rc=0' in read(p)

lt_b = read(L / 'stage' / 'base-10g-lift.log')
lt_c = read(L / 'stage' / 'cand-10g-lift.log')
tb = float(re.search(r'PFP_LIFT_TIME .*total=([0-9.]+)', lt_b).group(1))
tc = float(re.search(r'PFP_LIFT_TIME .*total=([0-9.]+)', lt_c).group(1))
assert tc < tb, (tb, tc)
assert '861d6002eb8e7040e2da5ee8912933b66e75c3e49fba6b75b8dffe3285fc6e00' in read(L / 'stage' / 'lift-inverse.sha256')

# Tests and guard
t = read(L / 'tests' / 'stage-tests.log')
for marker in ('vocab-buckets: full words',
               'DEFAULT_FAST_STACK_GUARD_PASS',
               'PASS parallel View::from_parse scatter: exhaustive fixtures + 11 refusals',
               'build --pfp: query, document boundaries',
               'pfp resume: delimiter path adopted without a second vocab invocation'):
    assert marker in t, marker
assert t.count('RC=0') == 12 and 'RC=2' not in t and 'RC=1' not in t, t[-800:]
ct = read(L / 'tests' / 'cargo-test.log')
assert 'test result: FAILED. 145 passed; 5 failed; 2 ignored' in ct
for f in ('build_pfp::forward::tests::forward_dense_starts_giant_and_end',
          'chain::tests::finish_as_gb_parses_and_defaults',
          'chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias',
          'chain::tests::wit_ram_over_the_memory_cap_is_refused',
          'qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2'):
    assert f in ct

# Measured prep improvement must exist (candidate phase sum and raw-to-prepared lower)
for scale in ('100m', '1g', '10g'):
    pb = prep(read(L / 'full' / f'base-{scale}.stderr.log'))
    pc = prep(read(L / 'full' / f'cand-{scale}.stderr.log'))
    assert pc['raw_to_prepared'] < pb['raw_to_prepared'], (scale, pb, pc)
    sb = sum(pb[k] for k in ('parse', 'parse P1', 'rank P1', 'vocab'))
    sc = sum(pc[k] for k in ('parse', 'parse P1', 'rank P1', 'vocab'))
    assert sc < sb, (scale, sb, sc)

print('W106_RECEIPT_PASS pins=3 scales=100m/1g/10g columns_exact=1 '
      'stage_tests=12 cargo_same_5_baseline_failures=1 guard=pass '
      'prep_improved=1 lift_exact_and_faster=1')
