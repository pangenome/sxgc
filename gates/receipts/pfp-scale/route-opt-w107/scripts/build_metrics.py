#!/usr/bin/env python3
"""Collect W107 Route paired-measurement metrics from the receipt logs."""
import json, re
from pathlib import Path

R = Path(__file__).resolve().parents[1]
L = R / 'logs'


def read(p):
    return Path(p).read_text(errors='replace')


def gnu_time(path):
    s = read(path)
    wall = None
    m = re.search(r'Elapsed \(wall clock\) time.*?:\s*([0-9:.]+)', s)
    if m:
        wall = 0.0
        for x in m.group(1).split(':'):
            wall = wall * 60 + float(x)
    def f(key):
        mm = re.search(rf'{re.escape(key)}: ([0-9.,]+)', s)
        return float(mm.group(1).replace(',', '')) if mm else None
    rss = re.search(r'Maximum resident set size \(kbytes\): ([0-9]+)', s)
    return {
        'wall_s': wall,
        'user_s': f('User time (seconds)'),
        'sys_s': f('System time (seconds)'),
        'cpu_s': (f('User time (seconds)') + f('System time (seconds)'))
        if f('User time (seconds)') is not None and f('System time (seconds)') is not None else None,
        'maxrss_kib': int(rss.group(1)) if rss else None,
    }


def fields(line):
    return dict(tok.split('=', 1) for tok in line.split()[1:])


def find_line(text, prefix):
    out = [s for s in text.splitlines() if s.startswith(prefix + ' ')]
    return fields(out[-1]) if out else {}


def route_of(tag):
    p = L / 'full' / tag / 'route-phases.txt'
    if not p.exists():
        return {}
    t = read(p)
    ph = find_line(t, 'RANGE_FRAG_ROUTE_PHASES')
    rad = find_line(t, 'PFP_RADIX_PHASES')
    occ = find_line(t, 'PFP_ROUTE_OCCUPANCY')
    par = find_line(t, 'PFP_ROUTE_PARALLEL')
    look = find_line(t, 'PFP_ROUTE_LOOKAHEAD')
    keep_ph = ('view_s', 'route_s', 'root_census_s', 'root_plan_s', 'root_encode_s',
               'refine_s', 'refine_decode_s', 'refine_encode_s', 'refine_space_s',
               'refine_parents', 'refine_splits', 'refine_write_offsets', 'route_wall_s',
               'route_cpu_s')
    keep_occ = ('team', 'root_encode_lanes', 'root_encode_enc_type', 'root_encode_cpu_s',
                'root_encode_avg_cores', 'refine_decode_cpu_s', 'refine_decode_avg_cores',
                'refine_encode_cpu_s', 'refine_encode_avg_cores', 'refine_encode_batches',
                'refine_encode_threads_min', 'refine_encode_map_batches',
                'refine_decode_chunk_passes', 'refine_decode_chunk_tasks')
    keep_par = ('mode', 'team', 'pool', 'credit_budget_min', 'credit_peak', 'waves',
                'window', 'windows', 'splits', 'jobs')
    keep_look = ('mode', 'L', 'generations', 'bin_cap', 'parents', 'stops',
                 'digit_fallbacks', 'extra_decodes', 'max_children')
    return {
        'route_phases': {k: ph[k] for k in keep_ph if k in ph},
        'occupancy': {k: occ[k] for k in keep_occ if k in occ},
        'parallel': {k: par[k] for k in keep_par if k in par},
        'lookahead': {k: look[k] for k in keep_look if k in look},
        'refine': {k: rad[k] for k in ('root_buckets', 'final_bands', 'max_depth',
                                       'refined_offsets') if k in rad},
    }


def plan_arm(tag):
    d = L / 'plan-10g' / tag
    out = {'gnu': gnu_time(d / 'time.txt')}
    st = read(d / 'stderr.log')
    out.update(route_of_dir(st))
    return out


def plan_arm_dir(d):
    out = {'gnu': gnu_time(d / 'time.txt')}
    st = read(d / 'stderr.log')
    out.update(route_of_dir(st))
    return out


def route_of_dir(text):
    ph = find_line(text, 'PFP_RADIX_PHASES')
    occ = find_line(text, 'PFP_ROUTE_OCCUPANCY')
    par = find_line(text, 'PFP_ROUTE_PARALLEL')
    keep_ph = ('root_census_s', 'root_plan_s', 'root_encode_s', 'refine_s',
               'refine_decode_s', 'refine_encode_s', 'refine_space_s', 'route_cpu_s')
    keep_occ = ('team', 'root_encode_lanes', 'root_encode_enc_type', 'root_encode_cpu_s',
                'root_encode_avg_cores', 'refine_decode_cpu_s', 'refine_decode_avg_cores',
                'refine_encode_cpu_s', 'refine_encode_avg_cores', 'refine_encode_batches',
                'refine_encode_threads_min', 'refine_encode_map_batches',
                'refine_decode_chunk_passes', 'refine_decode_chunk_tasks')
    keep_par = ('mode', 'team', 'pool', 'credit_budget_min', 'credit_peak', 'waves',
                'window', 'windows', 'splits', 'jobs')
    return {
        'route_phases': {k: ph[k] for k in keep_ph if k in ph},
        'occupancy': {k: occ[k] for k in keep_occ if k in occ},
        'parallel': {k: par[k] for k in keep_par if k in par},
    }


def loadline(path):
    return read(path).strip().split('load average: ')[-1] if path.exists() else ''


metrics = {'plan_10g': {}, 'plan_1g': {}, 'full': {}}
for tag in ('base-1', 'cand2-1', 'base-2', 'cand2-2'):
    m = plan_arm(tag)
    m['load_before'] = loadline(L / 'plan-10g' / tag / 'load-before.txt')
    m['load_after'] = loadline(L / 'plan-10g' / tag / 'load-after.txt')
    m['plan_sha'] = read(L / 'plan-10g' / tag / 'result.txt').strip()
    metrics['plan_10g'][tag] = m

for tag in ('base-1', 'cand-1', 'base-2', 'cand-2'):
    m = plan_arm_dir(L / 'plan-1g' / tag)
    m['load_before'] = loadline(L / 'plan-1g' / tag / 'load-before.txt')
    m['load_after'] = loadline(L / 'plan-1g' / tag / 'load-after.txt')
    m['result'] = read(L / 'plan-1g' / tag / 'result.txt').strip()
    metrics['plan_1g'][tag] = m

for tag in ('base-100m', 'cand-100m', 'base-1g', 'cand-1g', 'base-10g', 'cand-10g'):
    d = L / 'full' / tag
    if not (d / 'time.txt').exists():
        continue
    m = {'gnu': gnu_time(d / 'time.txt')}
    m.update(route_of(tag))
    m['load_before'] = loadline(d / 'load-before.txt')
    m['load_after'] = loadline(d / 'load-after.txt')
    for f in ('index.sha256', 'index-size.txt', 'cmp-rc.txt', 'rc.txt', 'scratch-bytes.txt'):
        if (d / f).exists():
            m[f.replace('.txt', '').replace('.sha256', '_sha256')] = read(d / f).strip()
    metrics['full'][tag] = m

out = R / 'metrics' / 'metrics.json'
out.write_text(json.dumps(metrics, indent=1, sort_keys=True) + '\n')
print(f'wrote {out}')
