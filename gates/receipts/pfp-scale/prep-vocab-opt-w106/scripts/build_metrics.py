#!/usr/bin/env python3
"""Collect W106 paired measurements into metrics/metrics.json (no benchmarks run)."""
import json, re
from pathlib import Path

R = Path(__file__).resolve().parents[1]

def time_fields(path):
    s = Path(path).read_text()
    def f(label, default=None):
        m = re.search(rf'{re.escape(label)}: ([0-9.,]+)', s)
        return float(m.group(1).replace(',', '')) if m else default
    m = re.search(r'Elapsed \(wall clock\) time.*?:\s*([0-9:.]+)', s)
    wall = None
    if m:
        wall = 0.0
        for p in m.group(1).split(':'):
            wall = wall * 60 + float(p)
    def i(label):
        mm = re.search(rf'{re.escape(label)}: ([0-9]+)', s)
        return int(mm.group(1)) if mm else None
    user = f('User time (seconds)'); sys_ = f('System time (seconds)')
    return {
        'wall_s': wall, 'user_s': user, 'sys_s': sys_,
        'cpu_s': (user + sys_) if (user is not None and sys_ is not None) else None,
        'avg_cores': ((user + sys_) / wall) if (wall and user is not None and sys_ is not None) else None,
        'cpu_pct': f('Percent of CPU this job got'),
        'maxrss_kib': i('Maximum resident set size (kbytes)'),
        'fs_inputs': i('File system inputs'), 'fs_outputs': i('File system outputs'),
    }

def kv(line):
    return dict(part.split('=', 1) for part in line.split()[1:] if '=' in part)

def find_line(path, prefix):
    for line in Path(path).read_text().splitlines():
        if line.startswith(prefix):
            return line
    return None

def prep_from_stderr(path):
    s = Path(path).read_text()
    out = {}
    for name in ('parse', 'parse P1', 'rank P1', 'vocab'):
        m = re.search(rf'build --pfp: {re.escape(name)} ([0-9.]+)s', s)
        out[name] = float(m.group(1)) if m else None
    m = re.search(r'raw-to-prepared ([0-9.]+)s', s)
    out['raw_to_prepared_s'] = float(m.group(1)) if m else None
    vals = [out[k] for k in ('parse', 'parse P1', 'rank P1', 'vocab') if out[k] is not None]
    out['phase_sum_s'] = sum(vals) if vals else None
    return out

def loadavg(path):
    s = Path(path).read_text()
    m = re.search(r'load average:\s*([0-9.]+),?\s*([0-9.]+),?\s*([0-9.]+)', s)
    return [float(x) for x in m.groups()] if m else None

def stage_summary(log):
    t = time_fields(Path(str(log) + '.time'))
    data = Path(log).read_text()
    out = {'time': t}
    for prefix, key in (('PFP_PARSE ', 'parse'), ('PFP_ID_PARSE ', 'idparse'),
                        ('PFP_LIFT_TIME ', 'lift_time'), ('PFP_LIFT lower=', 'lift'),
                        ('PFP_VOCAB_GATHER ', 'vocab'), ('PFP_VOCAB_BUCKETS ', 'vocab_buckets'),
                        ('XSA_SHAPE ', 'shape')):
        line = find_line(log, prefix)
        if line:
            if key == 'parse' and 'PFP_PARSE ' not in line: continue
            out[key] = kv(line)
    return out

def ratio(a, b):
    return (a / b) if (a is not None and b) else None

M = {'receipt': 'prep-vocab-opt-w106', 'base_git': '073c8eab', 'pins': {}, 'full_default': {}}
for scale in ('100m', '1g', '10g'):
    arms = {}
    for arm in ('base', 'cand'):
        a = f'{arm}-{scale}'
        d = R / 'logs' / 'full'
        arms[arm] = {
            'time': time_fields(d / f'{a}.time.txt'),
            'load_before': loadavg(d / f'{a}.load-before.txt'),
            'load_after': loadavg(d / f'{a}.load-after.txt'),
            'sha256': (d / f'{a}.index.sha256').read_text().split()[0],
            'bytes': int((d / f'{a}.index-size.txt').read_text().strip()),
            'cmp_rc': int((d / f'{a}.cmp-rc.txt').read_text().strip()),
            'rc': (d / f'{a}.rc.txt').read_text().strip(),
            'scratch_bytes': int((d / f'{a}.scratch-bytes.txt').read_text().split()[0]),
            'prep': prep_from_stderr(d / f'{a}.stderr.log'),
        }
    M['pins'][scale] = arms['cand']['sha256']
    M['full_default'][scale] = {
        'base': arms['base'], 'cand': arms['cand'],
        'ratios': {
            'wall': ratio(arms['cand']['time']['wall_s'], arms['base']['time']['wall_s']),
            'cpu': ratio(arms['cand']['time']['cpu_s'], arms['base']['time']['cpu_s']),
            'prep_raw_to_prepared': ratio(arms['cand']['prep']['raw_to_prepared_s'], arms['base']['prep']['raw_to_prepared_s']),
            'prep_phase_sum': ratio(arms['cand']['prep']['phase_sum_s'], arms['base']['prep']['phase_sum_s']),
            'vocab_stage': ratio(arms['cand']['prep']['vocab'], arms['base']['prep']['vocab']),
        },
    }

M['stage'] = {}
for scale in ('1g', '10g'):
    M['stage'][scale] = {}
    for arm in ('base', 'cand'):
        tag = f'{arm}-{scale}'
        M['stage'][scale][arm] = {
            s: stage_summary(R / 'logs' / 'stage' / f'{tag}-{s}.log')
            for s in ('parse', 'idparse', 'rank', 'vocab')
        }
    pb = sum(M['stage'][scale]['base'][s]['time']['wall_s'] for s in ('parse', 'idparse', 'rank', 'vocab'))
    pc = sum(M['stage'][scale]['cand'][s]['time']['wall_s'] for s in ('parse', 'idparse', 'rank', 'vocab'))
    cb = sum(M['stage'][scale]['base'][s]['time']['cpu_s'] for s in ('parse', 'idparse', 'rank', 'vocab'))
    cc = sum(M['stage'][scale]['cand'][s]['time']['cpu_s'] for s in ('parse', 'idparse', 'rank', 'vocab'))
    M['stage'][scale]['summary'] = {
        'base_wall_sum_s': pb, 'cand_wall_sum_s': pc, 'wall_ratio': ratio(pc, pb),
        'base_cpu_sum_s': cb, 'cand_cpu_sum_s': cc, 'cpu_ratio': ratio(cc, cb),
    }

M['vocab_68g_shape'] = {}
for a in ('base', 'cand', 'base2', 'cand2'):
    log = R / 'logs' / 'stage' / f'{a}-10g-vocab68.log'
    M['vocab_68g_shape'][a] = stage_summary(log)
M['lift_10g'] = {}
for arm in ('base', 'cand'):
    M['lift_10g'][arm] = stage_summary(R / 'logs' / 'stage' / f'{arm}-10g-lift.log')
lb = M['lift_10g']['base']; lc = M['lift_10g']['cand']
M['lift_10g']['ratios'] = {
    'wall': ratio(lc['time']['wall_s'], lb['time']['wall_s']),
    'total_time': ratio(float(lc['lift_time']['total']), float(lb['lift_time']['total'])),
    'phases': {k: ratio(float(lc['lift_time'][k]), float(lb['lift_time'][k]))
               for k in ('view', 'count', 'route', 'sort', 'expand', 'finish') if k in lb['lift_time']},
}

# Honest 100 GB projections (no 100 GB run). W92 base prep:
W92 = {
    'prep_s': 1632.807, 'parse_columns_s': 400.173, 'id_lift_inverse_s': 477.258,
    'vocab_s': 662.121, 'finalize_s': 93.255,
    'lift_time_total_s': 384.674,
}
v_wall = M['vocab_68g_shape']['cand']['time']['wall_s'] / M['vocab_68g_shape']['base']['time']['wall_s']
v_wall2 = M['vocab_68g_shape']['cand2']['time']['wall_s'] / M['vocab_68g_shape']['base2']['time']['wall_s']
v_cpu = M['vocab_68g_shape']['cand']['time']['cpu_s'] / M['vocab_68g_shape']['base']['time']['cpu_s']
v_cpu2 = M['vocab_68g_shape']['cand2']['time']['cpu_s'] / M['vocab_68g_shape']['base2']['time']['cpu_s']
lift_ratio = M['lift_10g']['ratios']['total_time']
# Conservative 100 GB projection: same-shape wall ratios observed are 0.624-0.682 for vocab
# and 0.668 for lift, but 100 GB adds unchanged 118 GB sync/writeback and serial Phase A floors.
v_cons = (0.70, 0.85)
l_cons = (0.70, 0.85)
vocab_proj = [v_cons[0] * W92['vocab_s'], v_cons[1] * W92['vocab_s']]
lift_proj = [l_cons[0] * W92['lift_time_total_s'], l_cons[1] * W92['lift_time_total_s']]
prep_proj = [
    W92['prep_s'] - (W92['vocab_s'] - vocab_proj[0]) - (W92['lift_time_total_s'] - lift_proj[0]),
    W92['prep_s'] - (W92['vocab_s'] - vocab_proj[1]) - (W92['lift_time_total_s'] - lift_proj[1]),
]
optimistic_vocab = min(v_wall, v_wall2) * W92['vocab_s']
optimistic_lift = lift_ratio * W92['lift_time_total_s']
optimistic_prep = W92['prep_s'] - (W92['vocab_s'] - optimistic_vocab) - (W92['lift_time_total_s'] - optimistic_lift)
M['projection_100g'] = {
    'note': 'directional; no 100 GB run. Base W92 ordinary-default 100 GB prep 1,632.807 s = parse 400.173 + id/lift/inverse 477.258 + vocab 662.121 + finalize 93.255.',
    'vocab_10g_68g_shape_wall_ratios': [v_wall, v_wall2],
    'vocab_10g_68g_shape_cpu_ratios': [v_cpu, v_cpu2],
    'lift_10g_total_phase_ratio': lift_ratio,
    'conservative_assumed_ratios': {'vocab': list(v_cons), 'lift': list(l_cons)},
    'vocab_projected_s': vocab_proj,
    'lift_projected_s': lift_proj,
    'prep_projected_s': prep_proj,
    'prep_projected_central_s': 0.5 * (prep_proj[0] + prep_proj[1]),
    'optimistic_same_shape_linear': {
        'vocab_projected_s': optimistic_vocab,
        'lift_projected_s': optimistic_lift,
        'prep_projected_s': optimistic_prep,
    },
    'unchanged': {'parse_columns_s': W92['parse_columns_s'], 'finalize_s': W92['finalize_s']},
}
(R / 'metrics').mkdir(exist_ok=True)
(R / 'metrics' / 'metrics.json').write_text(json.dumps(M, indent=2, sort_keys=True) + '\n')
print('wrote', R / 'metrics' / 'metrics.json')
