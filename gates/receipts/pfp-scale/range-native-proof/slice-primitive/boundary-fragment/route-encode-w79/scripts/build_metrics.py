#!/usr/bin/env python3
"""Extract W79 Route encode occupancy/IO metrics from receipt logs."""
import csv, json, re
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / 'logs'
RUNS = ['plan10g-a25-base', 'plan10g-a25-cand', 'plan10g-grant512-base',
        'plan10g-grant512-cand', 'plan10g-d126-cand', 'full100m-cand', 'full1g-cand']
PREFIXES = {
    'radix': 'PFP_RADIX ',
    'radix_phases': 'PFP_RADIX_PHASES ',
    'route_parallel': 'PFP_ROUTE_PARALLEL ',
    'occupancy': 'PFP_ROUTE_OCCUPANCY ',
    'route_phases': 'RANGE_FRAG_ROUTE_PHASES ',
    'route_build': 'RANGE_FRAG_ROUTE_BUILD ',
    'lookahead': 'PFP_ROUTE_LOOKAHEAD ',
    'fallback': 'PFP_ROUTE_PARALLEL_FALLBACK ',
    'plan': 'RANGE_FRAG_PLAN ',
}
def fields(line):
    return dict(tok.split('=', 1) for tok in line.split()[1:] if '=' in tok)
def last_line(text, prefix):
    found = [s for s in text.splitlines() if s.startswith(prefix)]
    return fields(found[-1]) if found else {}
def time_fields(path):
    out = {}
    if not path.is_file():
        return out
    for line in path.read_text(errors='replace').splitlines():
        if 'Elapsed (wall clock)' in line:
            val = line.rsplit('):', 1)[-1].strip()
            parts = [float(x) for x in val.split(':')]
            out['wall_s'] = (parts[0] * 3600 + parts[1] * 60 + parts[2]
                             if len(parts) == 3 else parts[0] * 60 + parts[1])
        elif ':' in line:
            k, v = line.split(':', 1); k = k.strip(); v = v.strip()
            if k == 'User time (seconds)': out['user_s'] = float(v)
            elif k == 'System time (seconds)': out['sys_s'] = float(v)
            elif k == 'Maximum resident set size (kbytes)': out['maxrss_kib'] = int(v)
    if 'user_s' in out and 'sys_s' in out:
        out['cpu_s'] = out['user_s'] + out['sys_s']
        if out.get('wall_s'):
            out['avg_cores'] = out['cpu_s'] / out['wall_s']
    return out
def run_metrics(name):
    d = LOGS / name
    stages = (d / 'stages.stderr').read_text(errors='replace') if (d / 'stages.stderr').is_file() else ''
    m = {'run': name}
    m.update(time_fields(d / 'time.txt'))
    for f, k in [('load-before.txt', 'load_before'), ('load-after.txt', 'load_after'),
                 ('rc.txt', 'rc'), ('index.sha256', 'index_sha'),
                 ('index.size', 'index_size'), ('plan.sha256', 'plan_sha')]:
        if (d / f).is_file():
            m[k] = (d / f).read_text().strip()
    m['index_sha'] = m.get('index_sha', '').split()[0] if m.get('index_sha') else ''
    m['plan_sha'] = m.get('plan_sha', '').split()[0] if m.get('plan_sha') else ''
    for key, prefix in PREFIXES.items():
        v = last_line(stages, prefix)
        if v:
            m[key] = v
    rp = m.get('route_phases', {})
    if rp:
        m['route_wall_s'] = float(rp.get('route_wall_s', 0))
        m['route_cpu_s'] = float(rp.get('route_cpu_s', 0))
        if m['route_wall_s']:
            m['route_avg_cores'] = m['route_cpu_s'] / m['route_wall_s']
    occ = m.get('occupancy', {})
    if occ:
        keys = ['root_encode_wall_s', 'root_encode_cpu_s', 'root_encode_avg_cores',
                'root_encode_lanes', 'root_encode_enc_type', 'root_encode_map',
                'refine_decode_wall_s', 'refine_decode_cpu_s', 'refine_decode_avg_cores',
                'refine_encode_wall_s', 'refine_encode_cpu_s', 'refine_encode_avg_cores',
                'refine_witness_s', 'refine_encode_batches', 'refine_encode_threads_min',
                'refine_encode_direct', 'refine_decode_chunk_passes',
                'refine_decode_chunk_tasks', 'refine_encode_stage_batches',
                'refine_encode_stage_out_peak', 'refine_encode_map_batches',
                'refine_encode_map_out_peak']
        m['occupancy_extract'] = {k: float(occ[k]) for k in keys if k in occ}
    ih = m.get('radix_phases', {})
    for k in ('syscw', 'wchar', 'minflt', 'majflt', 'maxrss_kib', 'posting_extent',
              'write_bytes', 'root_encode_s', 'refine_encode_s'):
        if k in ih:
            m.setdefault('io', {})[k] = ih[k]
    return m
def main():
    (ROOT / 'metrics').mkdir(exist_ok=True)
    runs = [run_metrics(n) for n in RUNS]
    (ROOT / 'metrics' / 'metrics.json').write_text(json.dumps(runs, indent=2, sort_keys=True) + '\n')
    cols = ['run', 'rc', 'load_before', 'load_after', 'wall_s', 'cpu_s', 'avg_cores',
            'maxrss_kib', 'route_wall_s', 'route_cpu_s', 'route_avg_cores',
            'root_encode_lanes', 'root_encode_enc_type', 'root_encode_map',
            'root_encode_wall_s', 'root_encode_cpu_s', 'root_encode_avg_cores',
            'refine_decode_wall_s', 'refine_decode_avg_cores', 'refine_encode_wall_s',
            'refine_encode_cpu_s', 'refine_encode_avg_cores', 'refine_encode_batches',
            'refine_encode_threads_min', 'refine_encode_direct',
            'refine_encode_stage_batches', 'refine_encode_stage_out_peak',
            'refine_encode_map_batches', 'refine_encode_map_out_peak',
            'credit_peak', 'credit_budget_min', 'syscw', 'wchar', 'minflt', 'majflt',
            'posting_extent', 'plan_sha', 'index_sha', 'index_size']
    with open(ROOT / 'metrics' / 'metrics.tsv', 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter='\t', extrasaction='ignore')
        w.writeheader()
        for r in runs:
            rp = r.get('route_phases', {}); occ = r.get('occupancy_extract', {})
            par = r.get('route_parallel', {}); io = r.get('io', {})
            row = {'run': r['run'], 'rc': r.get('rc', ''),
                   'load_before': r.get('load_before', ''), 'load_after': r.get('load_after', ''),
                   'wall_s': r.get('wall_s', ''),
                   'cpu_s': round(r.get('cpu_s', 0), 2) if r.get('cpu_s') else '',
                   'avg_cores': round(r.get('avg_cores', 0), 2) if r.get('avg_cores') else '',
                   'maxrss_kib': r.get('maxrss_kib', '')}
            for k in cols[8:]:
                if k in ('run', 'rc', 'load_before', 'load_after', 'wall_s', 'cpu_s', 'avg_cores', 'maxrss_kib'):
                    continue
                if k in r:
                    row[k] = r[k]
            row.update({k: occ.get(k, '') for k in cols if k in occ})
            row['route_wall_s'] = r.get('route_wall_s', '')
            row['route_cpu_s'] = r.get('route_cpu_s', '')
            row['route_avg_cores'] = round(r.get('route_avg_cores', 0), 2) if r.get('route_avg_cores') else ''
            row['credit_peak'] = par.get('credit_peak', '')
            row['credit_budget_min'] = par.get('credit_budget_min', '')
            for k in ('syscw', 'wchar', 'minflt', 'majflt', 'posting_extent'):
                row[k] = io.get(k, '')
            w.writerow(row)
if __name__ == '__main__':
    main()
