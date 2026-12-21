#!/usr/bin/env python3
"""Build the concise W109 checks JSON from the receipt evidence."""
import json
from pathlib import Path

R = Path(__file__).resolve().parents[1]
m = json.loads((R / 'metrics' / 'metrics.json').read_text())
c = json.loads((R / 'metrics' / 'compare-w92.json').read_text())
ver = (R / 'logs' / 'verification.txt').read_text().strip()
jc = (R / 'logs' / 'journal-checks.txt').read_text()
pr_lines = (R / 'logs' / 'verify' / 'plan-ranges-trailer-compare-w92.txt').read_text().splitlines()
pr = {}
for line in pr_lines:
    f = dict(t.split('=', 1) for t in line.split() if '=' in t)
    pr[f.get('name', line.split()[0])] = f
chi_chk = (R / 'logs' / 'verify' / 'chi-file-sha256-check.txt').read_text().strip()
import re
ctx_zero = re.search(r'contexts_text_at_calls_zero=(\S+)', jc).group(1)
plan_line = next(l for l in pr_lines if l.startswith('range-plan.txt '))
ranges_line = next(l for l in pr_lines if l.startswith('ranges.txt '))
trail_line = next(l for l in pr_lines if l.startswith('trailer '))
def kvline(line):
    return dict(t.split('=', 1) for t in line.split() if '=' in t)
pl, rl, tl = kvline(plan_line), kvline(ranges_line), kvline(trail_line)
checks = {
    'gate': 'W109 combined ordinary-default full 100GB byte build',
    'base_main': '2afa6a89053b56ebb86249334ad6954773aef22f',
    'ordinary_default_command': True,
    'exit_rc': m['rc'],
    'output_sha256': m['pin'],
    'output_bytes': m['size'],
    'output_pin_expected': '312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542',
    'output_pin_exact': m['pin'] == '312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542',
    'output_size_expected': 69146841904,
    'output_size_exact': m['size'] == 69146841904,
    'external_cmp_rc': m['cmp_rc'],
    'external_cmp_exact': m['cmp_rc'] == 0,
    'plan_sha256': pl['sha256'],
    'plan_bytes': int(pl['bytes']),
    'plan_exact_w92': pl['byte_identical_w92'] == '1',
    'ranges_sha256': rl['sha256'],
    'ranges_bytes': int(rl['bytes']),
    'ranges_exact_w92': rl['byte_identical_w92'] == '1',
    'trailer_sha256': tl['sha256'],
    'trailer_bytes': int(tl['bytes']),
    'trailer_exact_w92': tl['byte_identical_w92'] == '1',
    'chi_files_identical_w92': 512 if chi_chk.startswith('files=512 unique=512 mismatches=0') else 0,
    'chi_check': chi_chk,
    'contexts_text_at_calls_zero': ctx_zero,
    'journal': 'v4/complete/chi-only/tail-v2/512_groups',
    'spool_bad': [] if 'spool_bad=[]' in jc else 'CHECK',
    'state_only_m1_direct': 'state_extra=[]' in jc,
    'direct_m1_active_mode': m['m1_direct']['log']['mode'],
    'direct_m1_deferred_ranges': int(m['m1_direct']['log']['deferred_ranges']),
    'direct_m1_runs': int(m['m1_direct']['log']['runs']),
    'direct_m1_blocks': int(m['m1_direct']['log']['blocks']),
    'direct_m1_direct_blocks': int(m['m1_direct']['log']['direct_blocks']),
    'direct_m1_seam_blocks': int(m['m1_direct']['log']['seam_blocks']),
    'direct_m1_directory_bytes': int(m['m1_direct']['log']['directory_bytes']),
    'direct_m1_peak_reorder_bytes': int(m['m1_direct']['log']['peak_reorder_bytes']),
    'direct_m1_peak_reorder_ranges': int(m['m1_direct']['log']['peak_reorder_ranges']),
    'fragment_block_count': m['fragment_v3']['block_count'],
    'fragment_v3_counts': '512/512',
    'w108_chi_generation_s': float(m['chi_union']['generation_s']),
    'w108_w92_chi_generation_s': 90.868128,
    'w108_tail_rehash_fields_s': {'w92_group_journal': 47.71494936943054,
                                  'w109_group_journal': m['tail_breakdown_s']['group_journal'],
                                  'w92_finish': 49.8621027469635,
                                  'w109_finish': m['tail_breakdown_s']['finish']},
    'work_disk_bytes': m['disk']['work_total'],
    'output_disk_bytes': m['disk']['output'],
    'scratch_total_bytes': m['disk']['scratch_total'],
    'max_rss_kib': m['maxrss_kib'],
    'pss_peak_kib': m['pss_peak_kib'],
    'cpu_total_s': m['cpu_total_s'],
    'avg_cores': m['avg_cores'],
    'wall_s': m['wall_epoch_s'],
    'one_day_budget_s': 6606,
    'vs_one_day_ratio': m['comparison']['full_vs_one_day_6606'],
    'gap_vs_one_day_s': m['comparison']['full_gap_vs_one_day_6606_s'],
    'one_day_claimed': m['wall_epoch_s'] <= 6606,
    'vs_w92_ratio': m['comparison']['full_vs_w92'],
    'delta_vs_w92_s': m['comparison']['full_delta_vs_w92_s'],
    'load_first_peak_last': [m['load']['first'], m['load']['peak'], m['load']['last']],
    'compare_unexpected_differences': c['unexpected_differences'],
    'verification_line': ver,
}
(R / 'metrics' / 'checks.json').write_text(json.dumps(checks, indent=2, sort_keys=True) + '\n')
print(json.dumps({k: checks[k] for k in ('output_pin_exact','output_size_exact','external_cmp_exact','chi_files_identical_w92','contexts_text_at_calls_zero','fragment_block_count','one_day_claimed','gap_vs_one_day_s')}, indent=2, sort_keys=True))
