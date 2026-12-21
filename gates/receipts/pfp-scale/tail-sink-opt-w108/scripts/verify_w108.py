#!/usr/bin/env python3
"""Verify the W108 tail/sink receipt's deterministic evidence and exact pins."""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = {
    '100m': 'ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c',
    '1g': '5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b',
    '10g': '5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7',
}
SIZES = {'100m': 91598584, '1g': 846903896, '10g': 7780454408}
checks = []
def ok(name, cond, detail=''):
    checks.append((name, bool(cond), detail))
    if not cond:
        print(f'FAIL {name} {detail}')

for fam in ('100m', '1g', '10g'):
    for side in ('base', 'cand'):
        d = ROOT / 'logs' / 'default' / f'{side}-{fam}'
        sha = (d / 'index.sha256').read_text().split()[0]
        size = int((d / 'index-size.txt').read_text().strip())
        cmp_rc = int((d / 'cmp-rc.txt').read_text().strip())
        ok(f'default-{fam}-{side}-pin', sha == PINS[fam], sha)
        ok(f'default-{fam}-{side}-size', size == SIZES[fam], str(size))
        ok(f'default-{fam}-{side}-cmp', cmp_rc == 0, str(cmp_rc))
        stderr = (d / 'stderr.log').read_text()
        ok(f'default-{fam}-{side}-coord', 'RANGE_FRAG_COORDINATOR' in stderr)
        asm = (d / 'range-fragment-logs' / 'assemble.stderr').read_text()
        fold = (d / 'range-fragment-logs' / 'fold.stderr').read_text()
        bf = [l for l in fold.splitlines() if 'BALANCED_FOLD' in l]
        ok(f'default-{fam}-{side}-balanced', len(bf) == 1, str(bf[:1]))
        if bf:
            f = dict(tok.split('=', 1) for tok in bf[0].split() if '=' in tok)
            ok(f'default-{fam}-{side}-workers', f['workers_cap'] == '16' and int(f['workers_used']) <= 16, bf[0])
            ok(f'default-{fam}-{side}-credit', int(f['resident_peak_bytes']) <= int(f['credit_bytes']), bf[0])
            ok(f'default-{fam}-{side}-spill', f['spill_files'] == f['spill_files_deleted'] == '0', bf[0])
        rf = [l for l in fold.splitlines() if l.startswith('RANGE_FOLD ')]
        ok(f'default-{fam}-{side}-fold-v2', len(rf) == 1 and 'contract=xsa-range-tail-v2' in rf[0], str(rf[:1]))
        ok(f'default-{fam}-{side}-chi', 'XSA_CHI_UNION_' in asm and 'BOUNDARY_ASSEMBLE_PROFILE' in asm)

# base vs candidate BALANCED_FOLD deterministic fields identical
for fam in ('100m', '1g', '10g'):
    vals = []
    for side in ('base', 'cand'):
        fold = (ROOT / 'logs' / 'default' / f'{side}-{fam}' / 'range-fragment-logs' / 'fold.stderr').read_text()
        bf = [l for l in fold.splitlines() if 'BALANCED_FOLD' in l][0]
        f = dict(tok.split('=', 1) for tok in bf.split() if '=' in tok)
        vals.append(f)
    for k in ('shards', 'merges', 'rows', 'acc_bytes', 'acc_sha256', 'workers_cap',
              'workers_used', 'acc_heap_bytes', 'resident_peak_bytes', 'spill_files',
              'spill_bytes'):
        ok(f'fold-{fam}-{k}-identical', vals[0][k] == vals[1][k], f'{vals[0][k]} vs {vals[1][k]}')

# isolated fold trailers exact and faster
for fam, pref in (('10g', 'tr'), ('1g', 'tr1g')):
    shas = {}
    for side in ('base', 'cand'):
        for rnd in (1, 2):
            p = ROOT / 'logs' / 'fold-isolated' / f'{pref}-{side}-{rnd}.sha256'
            shas.setdefault(side, set()).add(p.read_text().split()[0])
    ok(f'fold-isolated-{fam}-exact', len(shas['base']) == 1 and shas['base'] == shas['cand'],
       f'{shas}')

for f in sorted((ROOT / 'logs').glob('artifact-parity-*.log')):
    m = re.search(r'mismatches=(\d+)', f.read_text())
    ok(f'parity-{f.stem}', m and int(m.group(1)) == 0, f.read_text().strip())

gates = ROOT / 'logs' / 'gates'
ok('guard', 'DEFAULT_FAST_STACK_GUARD_PASS' in (gates / 'guard.log').read_text())
ok('selftest', 'BOUNDARY_SELFTEST_PASS' in (gates / 'selftest.log').read_text())
ok('fold-bounded', 'RANGE_FOLD_BOUNDED_PASS' in (gates / 'fold-bounded.log').read_text())
ok('range-fragment', 'PASS range-fragment journal: exact=ee8d83b1' in
   (gates / 'range-fragment-journal.log').read_text())
w62 = (gates / 'w62-gate-1g-pipe256.log').read_text()
ok('w62', 'SINGLE_ORDER_PHASE_W62_GATE_PASS' in w62 and 'baseline_artifacts=identical' in w62, w62.strip())
cargo = (ROOT / 'logs' / 'tests' / 'cargo-test.log').read_text()
ok('cargo-counts', '145 passed; 5 failed; 2 ignored' in cargo,
   cargo.strip().splitlines()[-1] if cargo.strip() else '')
for name in ('build_pfp::forward::tests::forward_dense_starts_giant_and_end',
             'chain::tests::finish_as_gb_parses_and_defaults',
             'chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias',
             'chain::tests::wit_ram_over_the_memory_cap_is_refused',
             'qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2'):
    ok(f'cargo-known-failure-{name.split("::")[-1]}', name in cargo)

metrics = json.loads((ROOT / 'metrics' / 'metrics.json').read_text())
for fam in ('100m', '1g', '10g'):
    b, c = metrics['default'][f'{fam}-base'], metrics['default'][f'{fam}-cand']
    ok(f'{fam}-fold-win', float(c['coordinator']['fold_wall_s']) < float(b['coordinator']['fold_wall_s']),
       f"{b['coordinator']['fold_wall_s']} -> {c['coordinator']['fold_wall_s']}")
    ok(f'{fam}-assemble-win', float(c['coordinator']['assemble_wall_s']) < float(b['coordinator']['assemble_wall_s']),
       f"{b['coordinator']['assemble_wall_s']} -> {c['coordinator']['assemble_wall_s']}")
    ok(f'{fam}-post-tail-win', float(c['coordinator']['post_helper_tail_s']) < float(b['coordinator']['post_helper_tail_s']),
       f"{b['coordinator']['post_helper_tail_s']} -> {c['coordinator']['post_helper_tail_s']}")
for fam in ('10g', '1g'):
    s = metrics['fold_isolated'][fam]['summary']
    ok(f'isolated-fold-{fam}-ratio', s['cand']['elapsed_mean_s'] < 0.8 * s['base']['elapsed_mean_s'],
       f"{s['base']['elapsed_mean_s']} -> {s['cand']['elapsed_mean_s']}")
wb, wc = metrics['wires_arms']['base'], metrics['wires_arms']['cand']
ok('wires-pin', wc['index_sha256'] == PINS['1g'], wc['index_sha256'])
ok('wires-pipe-block', float(wc['job_pipeline']['pipe_block_s']) < float(wb['job_pipeline']['pipe_block_s']),
   f"{wb['job_pipeline']['pipe_block_s']} -> {wc['job_pipeline']['pipe_block_s']}")
for k in ('order_calls', 'order_desc', 'expand_rows', 'rows', 'jobs', 'ranges', 'phase_jobs', 'phase_m11'):
    ok(f'wires-{k}-identical', wb['job_pipeline'][k] == wc['job_pipeline'][k],
       f"{wb['job_pipeline'][k]} vs {wc['job_pipeline'][k]}")

vb = json.loads((ROOT / 'identity' / 'version-base.json').read_text())
vc = json.loads((ROOT / 'identity' / 'version-cand.json').read_text())
ok('version-base-git', vb['git']['sha'] == 'a96b70e312edc93bd4bf32f64382bcf616e4312c' and not vb['git']['dirty'])
ok('version-cand-git', vc['git']['sha'] == 'a96b70e312edc93bd4bf32f64382bcf616e4312c' and vc['git']['dirty'])
ok('version-stages', vb['stage_hash_count'] == vc['stage_hash_count'] == 12)

bad = [c for c in checks if not c[1]]
print(f'W108_RECEIPT_VERIFY checks={len(checks)} failures={len(bad)}')
sys.exit(1 if bad else 0)
