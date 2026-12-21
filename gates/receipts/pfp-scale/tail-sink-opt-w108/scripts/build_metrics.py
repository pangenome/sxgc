#!/usr/bin/env python3
"""Collect the W108 tail/sink receipt metrics from its logs."""
import glob, json, re, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
W = ROOT / 'logs' / 'default'
WIRES = ROOT / 'logs' / 'wires-1g'
FOLD = ROOT / 'logs' / 'fold-isolated'
PINS = {
    '100m': ('ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c', 91598584),
    '1g': ('5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b', 846903896),
    '10g': ('5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7', 7780454408),
}

def parse_time(p):
    txt = Path(p).read_text()
    def secs(name):
        m = re.search(rf'^\s*{re.escape(name)}.*?: ([0-9:.]+)$', txt, re.M)
        if not m: return None
        v = m.group(1)
        if ':' in v:
            parts = [float(x) for x in v.split(':')]
            return sum(x * 60 ** (len(parts) - 1 - i) for i, x in enumerate(parts))
        return float(v)
    def rss():
        m = re.search(r'Maximum resident set size \(kbytes\): (\d+)', txt)
        return int(m.group(1)) if m else None
    def pct():
        m = re.search(r'Percent of CPU this job got: (\d+)%', txt)
        return int(m.group(1)) if m else None
    u, s = secs('User time (seconds)'), secs('System time (seconds)')
    return {'elapsed_s': secs('Elapsed (wall clock) time (h:mm:ss or m:ss)'),
            'user_s': u, 'sys_s': s, 'total_cpu_s': (u or 0) + (s or 0),
            'percent_cpu': pct(), 'maxrss_kib': rss()}

def parse_load(p):
    m = re.search(r'load average: ([0-9.]+), ([0-9.]+), ([0-9.]+)', Path(p).read_text())
    return [float(x) for x in m.groups()] if m else None

def fields(line):
    return dict(tok.split('=', 1) for tok in line.split()[1:] if '=' in tok)

def find_line(text, prefix):
    for l in text.splitlines():
        if l.startswith(prefix + ' '):
            return fields(l)
    return None

def find_sub(text, name):
    for l in text.splitlines():
        if name in l:
            i = l.index(name)
            rest = l[i + len(name):]
            out = {}
            for tok in rest.split():
                if '=' in tok:
                    k, v = tok.split('=', 1)
                    out[k] = v
            return out
    return None

def arm(name, family, ref):
    d = W / name
    t = parse_time(d / 'time.txt')
    rec = {
        'dir': str(d),
        'elapsed_s': t['elapsed_s'], 'user_s': t['user_s'], 'sys_s': t['sys_s'],
        'total_cpu_s': t['total_cpu_s'], 'percent_cpu': t['percent_cpu'],
        'maxrss_kib': t['maxrss_kib'],
        'load_before': parse_load(d / 'load-before.txt'),
        'load_after': parse_load(d / 'load-after.txt'),
        'rc': int((d / 'rc.txt').read_text().strip().split('=')[1]),
        'scratch_bytes': int((d / 'scratch-bytes.txt').read_text().split()[0]) if (d / 'scratch-bytes.txt').exists() else None,
    }
    if (d / 'index.sha256').exists():
        rec['index_sha256'] = (d / 'index.sha256').read_text().split()[0]
        rec['index_size'] = int((d / 'index-size.txt').read_text().strip())
    if (d / 'cmp-rc.txt').exists():
        rec['cmp_rc'] = int((d / 'cmp-rc.txt').read_text().strip())
    stderr = (d / 'stderr.log').read_text() if (d / 'stderr.log').exists() else ''
    rec['coordinator'] = find_line(stderr, 'RANGE_FRAG_COORDINATOR')
    rec['assemble_hash'] = find_line(stderr, 'RANGE_FRAG_ASSEMBLE_HASH')
    rec['session_phases'] = find_line(stderr, 'RANGE_FRAG_SESSION_PHASES')
    rec['wires_phases'] = find_line(stderr, 'RANGE_FRAG_WIRES_PHASES')
    rec['helper_self'] = find_line(stderr, 'RANGE_NATIVE_SELF')
    logs = d / 'range-fragment-logs'
    if logs.is_dir():
        asm = (logs / 'assemble.stderr').read_text() if (logs / 'assemble.stderr').exists() else ''
        fold = (logs / 'fold.stderr').read_text() if (logs / 'fold.stderr').exists() else ''
        rec['assemble_profile'] = find_line(asm, 'BOUNDARY_ASSEMBLE_PROFILE')
        rec['chi_chunks_layout'] = find_line(asm, 'XSA_CHI_CHUNKS_LAYOUT')
        rec['chi_union_external'] = fields([l for l in asm.splitlines() if l.startswith('XSA_CHI_UNION_EXTERNAL ')][0]) if 'XSA_CHI_UNION_EXTERNAL ' in asm else None
        rec['balanced_fold'] = find_sub(fold, 'BALANCED_FOLD')
        rec['range_fold'] = find_line(fold, 'RANGE_FOLD')
    return rec

out = {'receipt': 'tail-sink-opt-w108', 'pins': {k: v[0] for k, v in PINS.items()}, 'default': {}, 'fold_isolated': {}, 'wires_arms': {}}
for fam in ('100m', '1g', '10g'):
    for side in ('base', 'cand'):
        out['default'][f'{fam}-{side}'] = arm(f'{side}-{fam}', fam, None)

# isolated fold 10g and 1g pairs (base/cand rounds 1,2) from /tmp/w108-prof logs
for fam, pref in (('10g', 'tr'), ('1g', 'tr1g')):
    runs = []
    for side in ('base', 'cand'):
        for rnd in (1, 2):
            f = FOLD / f'{pref}-{side}-{rnd}.log'
            if not f.exists():
                continue
            txt = f.read_text()
            wall = re.search(r'Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([0-9:.]+)', txt)
            user = re.search(r'User time \(seconds\): ([0-9.]+)', txt)
            sys_ = re.search(r'System time \(seconds\): ([0-9.]+)', txt)
            rss = re.search(r'Maximum resident set size \(kbytes\): (\d+)', txt)
            sha = (FOLD / f'{pref}-{side}-{rnd}.sha256').read_text().split()[0]
            w = wall.group(1)
            ws = sum(float(x) * 60 ** (len(w.split(':')) - 1 - i) for i, x in enumerate(w.split(':'))) if ':' in w else float(w)
            runs.append({'side': side, 'round': rnd, 'elapsed_s': ws,
                         'user_s': float(user.group(1)), 'sys_s': float(sys_.group(1)),
                         'maxrss_kib': int(rss.group(1)), 'trailer_sha256': sha})
    if runs:
        by = {}
        for side in ('base', 'cand'):
            rs = [r for r in runs if r['side'] == side]
            by[side] = {'elapsed_mean_s': sum(r['elapsed_s'] for r in rs) / len(rs),
                        'user_mean_s': sum(r['user_s'] for r in rs) / len(rs),
                        'sys_mean_s': sum(r['sys_s'] for r in rs) / len(rs),
                        'trailer_sha256': sorted({r['trailer_sha256'] for r in rs})}
        out['fold_isolated'][fam] = {'runs': runs, 'summary': by}

# 1 GB job-pipeline (Wires sink/GridAccum) arms
for side in ('base', 'cand'):
    d = WIRES / side
    t = parse_time(d / 'time.txt')
    st = (d / 'helper-stages.stderr').read_text()
    idx_sha = (d / 'index.sha256').read_text().split()[0]
    out['wires_arms'][side] = {
        'elapsed_s': t['elapsed_s'], 'user_s': t['user_s'], 'sys_s': t['sys_s'],
        'total_cpu_s': t['total_cpu_s'], 'maxrss_kib': t['maxrss_kib'],
        'load_before': parse_load(d / 'load-before.txt'),
        'load_after': parse_load(d / 'load-after.txt'),
        'index_sha256': idx_sha,
        'job_pipeline': find_line(st, 'RANGE_FRAG_JOB_PIPELINE'),
        'overlap_phases': find_line(st, 'RANGE_FRAG_OVERLAP_PHASES'),
        'wires_phases': find_line(st, 'RANGE_FRAG_WIRES_PHASES'),
        'session_phases': find_line(st, 'RANGE_FRAG_SESSION_PHASES'),
        'coordinator': find_line((d / 'stages.stderr').read_text(), 'RANGE_FRAG_COORDINATOR'),
        'balanced_fold': find_sub((d / 'fold.stderr').read_text(), 'BALANCED_FOLD'),
        'assemble_profile': find_line((d / 'assemble.stderr').read_text(), 'BOUNDARY_ASSEMBLE_PROFILE'),
    }

# W92 100 GB ordinary-default baseline ledger (no 100 GB run in this lane)
out['w92_100g'] = {
    'full_wall_s': 8549, 'budget_s': 6606,
    'fold_s': 286.412, 'assemble_s': 361.139, 'post_helper_tail_s': 814.627,
    'tail_breakdown_s': {'helper_exit_wait': 10.678, 'fold': 286.412,
                         'gap_fold_to_assemble': 6.070, 'assemble': 361.139,
                         'hash_wall': 52.752, 'group_journal_rehash': 47.715,
                         'finish_rehash': 49.862},
    'wires_run_session_s': 4271.662, 'stream_wall_s': 4121.631,
    'order_s': 249645.642435, 'grid_s': 161580.097525, 'expand_s': 621417.304012,
    'pipe_block_s': 360119.331965, 'sink_s': 107388.401470,
    'child_cpu_s': 47442.554864, 'total_cpu_s': 588691.826100,
}

# projections (honest arithmetic from measured ratios; no 100 GB run)
d10 = out['default']
fold_ratio = d10['10g-cand']['coordinator']['fold_wall_s'] and float(d10['10g-cand']['coordinator']['fold_wall_s']) / float(d10['10g-base']['coordinator']['fold_wall_s'])
asm_ratio = d10['10g-cand']['coordinator']['assemble_wall_s'] and float(d10['10g-cand']['coordinator']['assemble_wall_s']) / float(d10['10g-base']['coordinator']['assemble_wall_s'])
iso10 = out['fold_isolated'].get('10g', {}).get('summary')
iso_ratio = None
if iso10 and iso10['base']['elapsed_mean_s']:
    iso_ratio = iso10['cand']['elapsed_mean_s'] / iso10['base']['elapsed_mean_s']
fold_proj = [286.412 * r for r in (sorted([x for x in (fold_ratio, iso_ratio) if x]) or [1.0])]
asm_proj = 361.139 * asm_ratio
rehash_saved = 47.715 + 49.862
post_components = 10.678 + 6.070 + 52.752  # helper exit, gap, first hash (unchanged)
post_proj_lo = min(fold_proj) + asm_proj + post_components
post_proj_hi = max(fold_proj) + asm_proj + post_components
out['projection_100g'] = {
    'fold_ratio_10g_full': fold_ratio, 'fold_ratio_10g_isolated': iso_ratio,
    'assemble_ratio_10g_full': asm_ratio,
    'fold_projected_s': fold_proj, 'assemble_projected_s': asm_proj,
    'duplicate_hash_removed_s': rehash_saved,
    'post_helper_tail_projected_s': [post_proj_lo, post_proj_hi],
    'post_helper_tail_w92_s': 814.627,
    'tail_saved_s': [814.627 - post_proj_hi, 814.627 - post_proj_lo],
    'full_w92_plus_w108_projected_s': [8549 - (814.627 - post_proj_lo), 8549 - (814.627 - post_proj_hi)],
}

out['gates'] = {}
for f in sorted((ROOT / 'logs' / 'gates').glob('*.log')):
    out['gates'][f.stem] = f.read_text().strip().splitlines()[-1] if f.read_text().strip() else ''
out['parity'] = {}
for f in sorted((ROOT / 'logs').glob('artifact-parity-*.log')):
    out['parity'][f.stem] = f.read_text().strip()

(ROOT / 'metrics').mkdir(exist_ok=True)
(ROOT / 'metrics' / 'metrics.json').write_text(json.dumps(out, indent=1) + '\n')
lines = []
lines.append('W108 metrics summary (shared host; loadavg recorded per arm)')
lines.append('')
lines.append('default arms:')
for fam in ('100m', '1g', '10g'):
    b, c = out['default'][f'{fam}-base'], out['default'][f'{fam}-cand']
    lines.append(f'  {fam}: wall {b["elapsed_s"]:.2f} -> {c["elapsed_s"]:.2f} s ({c["elapsed_s"]/b["elapsed_s"]:.3f}x); '
                 f'cpu {b["total_cpu_s"]:.1f} -> {c["total_cpu_s"]:.1f} s; '
                 f'fold {b["coordinator"]["fold_wall_s"]} -> {c["coordinator"]["fold_wall_s"]}; '
                 f'assemble {b["coordinator"]["assemble_wall_s"]} -> {c["coordinator"]["assemble_wall_s"]}; '
                 f'post_helper_tail {b["coordinator"]["post_helper_tail_s"]} -> {c["coordinator"]["post_helper_tail_s"]}; '
                 f'pin={c.get("index_sha256","")[:16]} cmp={c.get("cmp_rc")}')
lines.append('')
for fam in ('10g', '1g'):
    if fam in out['fold_isolated']:
        s = out['fold_isolated'][fam]['summary']
        lines.append(f'isolated fold {fam}: base {s["base"]["elapsed_mean_s"]:.2f} s -> cand {s["cand"]["elapsed_mean_s"]:.2f} s '
                     f'({s["cand"]["elapsed_mean_s"]/s["base"]["elapsed_mean_s"]:.3f}x); trailer sha exact={s["base"]["trailer_sha256"]==s["cand"]["trailer_sha256"]}')
lines.append('')
wb, wc = out['wires_arms']['base'], out['wires_arms']['cand']
lines.append(f'wires 1g job-pipeline: stream_wall {wb["overlap_phases"]["stream_wall_s"]} -> {wc["overlap_phases"]["stream_wall_s"]}; '
             f'pipe_block_s {wb["job_pipeline"]["pipe_block_s"]} -> {wc["job_pipeline"]["pipe_block_s"]}; '
             f'sink_s {wb["job_pipeline"]["sink_s"]} -> {wc["job_pipeline"]["sink_s"]}; '
             f'grid_s {wb["job_pipeline"]["grid_s"]} -> {wc["job_pipeline"]["grid_s"]}; '
             f'pin={wc["index_sha256"][:16]}')
lines.append('')
p = out['projection_100g']
lines.append(f'100 GB projection: fold ratio {p["fold_ratio_10g_full"]:.3f} (10g full) / {p["fold_ratio_10g_isolated"]:.3f} (isolated); '
             f'assemble ratio {p["assemble_ratio_10g_full"]:.3f}; '
             f'post-helper tail {p["post_helper_tail_w92_s"]:.1f} -> {p["post_helper_tail_projected_s"][0]:.1f}-{p["post_helper_tail_projected_s"][1]:.1f} s '
             f'(saved {p["tail_saved_s"][0]:.1f}-{p["tail_saved_s"][1]:.1f} s); '
             f'full W92+W108 ~{p["full_w92_plus_w108_projected_s"][0]:.0f}-{p["full_w92_plus_w108_projected_s"][1]:.0f} s')
(ROOT / 'metrics' / 'metrics-summary.txt').write_text('\n'.join(lines) + '\n')
print('\n'.join(lines))
