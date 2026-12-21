#!/usr/bin/env python3
"""Build W116 failure-receipt metrics: measured prep/View/Route-partial timings,
resources, disk, exact W114 tag_credit refusal arithmetic, and honest
comparisons vs W113 (7,761 s) / W109 (7,839 s) / W92 (8,549 s) / budget 6,606 s.

The combined gate did NOT complete: the ordinary-default run aborted during
Route refine with the W114 hard refusal `kind=tag_credit`.  No output pin,
cmp, chi, contexts, journal, m1, Wires+Run or W115 marker measurement exists.
"""
import csv, json, re
from pathlib import Path

R = Path(__file__).resolve().parents[1]
ROOT = R.parents[3]
W = Path('/mnt/nvme1n1/erikg/w116/100g-default')
D = sorted((W / 'scratch').glob('.xsa-pfp-*'))[0]
RF = D / 'range-fragment-work' / 'range-fragment'
L = W / 'logs'


def fields(line):
    return dict(t.split('=', 1) for t in line.split()[1:] if '=' in t)


def pref(lines, p):
    return [fields(l) for l in lines if l.startswith(p + ' ')]


def single(lines, p):
    xs = pref(lines, p)
    assert len(xs) == 1, (p, len(xs))
    return xs[0]


time_txt = (L / 'arm-time.txt').read_text()
m = re.search(r'Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([\d:.]+)', time_txt)
gnu_wall = 0.0
for part in m.group(1).split(':'):
    gnu_wall = gnu_wall * 60 + float(part)
user = float(re.search(r'User time \(seconds\): ([\d.]+)', time_txt).group(1))
sys_t = float(re.search(r'System time \(seconds\): ([\d.]+)', time_txt).group(1))
maxrss = int(re.search(r'Maximum resident set size \(kbytes\): (\d+)', time_txt).group(1))
major = int(re.search(r'Major \(requiring I/O\) page faults: (\d+)', time_txt).group(1))
minor = int(re.search(r'Minor \(reclaiming a frame\) page faults: (\d+)', time_txt).group(1))
fsin = int(re.search(r'File system inputs: (\d+)', time_txt).group(1))
fsout = int(re.search(r'File system outputs: (\d+)', time_txt).group(1))
exit_status = int(re.search(r'Exit status: (\d+)', time_txt).group(1))
nonzero = 'Command exited with non-zero status' in time_txt

start_utc = (L / 'start-utc-arm.txt').read_text().strip()
end_utc = (L / 'end-utc-arm.txt').read_text().strip()
start_epoch = int((L / 'start-epoch.txt').read_text())
end_epoch = int((L / 'end-epoch.txt').read_text())
wall_epoch = end_epoch - start_epoch

samples = list(csv.DictReader(open(L / 'samples.tsv'), delimiter='\t'))
loads = [float(r['load'].split()[0]) for r in samples]
fr1 = [int(r['free_nvme1n1']) for r in samples]
fr2 = [int(r['free_nvme2n1']) for r in samples]
pss_rows = list(csv.DictReader(open(L / 'pss-samples.tsv'), delimiter='\t'))
pss_peak = max([int(r['pss_kib']) for r in pss_rows] or [0])
pss_anon = max([int(r['pss_anon_kib']) for r in pss_rows] or [0])
pss_file = max([int(r['pss_file_kib']) for r in pss_rows] or [0])
pss_vmhwm = max([int(r['vmhwm_kib']) for r in pss_rows] or [0])
threads_peak = max([int(r['threads']) for r in pss_rows] or [0])
children_peak = max([int(r['children']) for r in pss_rows] or [0])
child_rss_peak = max([int(r['sum_children_rss_kib']) for r in pss_rows] or [0])
prep_peak_by_comm = {}
for r in samples:
    if r['prep_comm'] and r['prep_rss_kib'].isdigit():
        c = r['prep_comm']
        prep_peak_by_comm[c] = max(prep_peak_by_comm.get(c, 0), int(r['prep_rss_kib']))
prep_rss_peak = max(prep_peak_by_comm.values() or [0])
rf_rss_peak = max([int(r['rf_rss_kib']) for r in samples if r['rf_rss_kib'].isdigit()] or [0])
xsa_rss_peak = max([int(r['xsa_rss_kib']) for r in samples if r['xsa_rss_kib'].isdigit()] or [0])
xsa_threads_peak = max([int(r['xsa_threads']) for r in samples if r['xsa_threads'].isdigit()] or [0])
rf_threads_peak = max([int(r['rf_threads']) for r in samples if r['rf_threads'].isdigit()] or [0])

stages = (RF / 'logs' / 'stages.stderr').read_text(errors='replace').splitlines()
errors = (D / 'errors.log').read_text(errors='replace').splitlines()
ckpt = (D / 'checkpoint.journal').read_text(errors='replace').splitlines()
err_txt = (L / 'arm-stderr.log').read_text(errors='replace')

rf_line = next(l for l in err_txt.splitlines() if 'PFP_ROUTE_REFINE_REFUSED' in l)
rf = fields(rf_line)
xsa_err = next(l for l in err_txt.splitlines() if l.startswith('xsa: error:'))
helper_exit_status = 75
if 'exit status: 75' not in xsa_err:
    mm = re.search(r'exit status: (\d+)', xsa_err)
    helper_exit_status = int(mm.group(1)) if mm else None

view = single(stages, 'PFP_VIEW_PHASES')
view_scratch = single(stages, 'PFP_VIEW_SCRATCH')
pcap = single(stages, 'RANGE_NATIVE_PLAN_CAPACITY')
wide = single(stages, 'PFP_WIDE_LANE_POLICY')
cpol = single(stages, 'PFP_ROUTE_CONSTRUCTION_POLICY')
posting_note = single(stages, 'PFP_POSTING_NOTE')
pfp_parse = single(errors, 'PFP_PARSE')
pfp_id_parses = pref(errors, 'PFP_ID_PARSE')
lift_time = single(errors, 'PFP_LIFT_TIME')
lift = single(errors, 'PFP_LIFT')
lift_lanes = pref(errors, 'PFP_LIFT_LANES')
vocab_buckets = single(errors, 'PFP_VOCAB_BUCKETS')
shape_lift = pref(errors, 'XSA_SHAPE site=lift')
shape_vocab = pref(errors, 'XSA_SHAPE site=vocab')
vocab_line = next(l for l in ckpt if l.startswith('PFP_VOCAB '))
vocab = fields(vocab_line)

# prep/tail timings from file mtimes (epoch seconds); helper_start is the
# checkpoint.journal / range-fragment-work creation epoch (22:24:42).
parse_done = int(max((D / 'columns' / 'parse.u64').stat().st_mtime,
                     (D / 'columns' / 'typemeta').stat().st_mtime))
inverse_done = int((D / 'columns' / 'inverse').stat().st_mtime)
vocab_done = int((D / 'errors.log').stat().st_mtime)
helper_start_epoch = int((D / 'checkpoint.journal').stat().st_mtime)
refusal_log_epoch = int((RF / 'logs' / 'stages.stderr').stat().st_mtime)
prep_wall = helper_start_epoch - start_epoch
parse_columns = parse_done - start_epoch
id_lift_inverse = inverse_done - parse_done
vocab_s = vocab_done - inverse_done
post_vocab_finalize = helper_start_epoch - vocab_done
range_frag_wall = end_epoch - helper_start_epoch
view_total = float(view['total_s'])
helper_exit_lag = end_epoch - refusal_log_epoch
view_end_epoch = helper_start_epoch + view_total
route_until_refusal = refusal_log_epoch - view_end_epoch

look_unit = 3682304
stop_hist_unit = int(rf['look_stop']) - look_unit
tag = int(rf['tag'])
required = int(rf['required'])
budget = int(rf['budget'])
postings = tag // 2
over_budget = required - budget
max_postings = (budget - int(rf['look_stop'])) // 2
over_postings = postings - max_postings
approved = 1017904976

disk = {}
for line in (R / 'logs' / 'disk-usage.txt').read_text().splitlines() if (R / 'logs' / 'disk-usage.txt').exists() else []:
    k, v = line.split()
    disk[k] = int(v)

W113R = R.parent / 'one-day-combined-100g-w113'
W109R = R.parent / 'one-day-combined-100g-w109'
W92R = R.parent / 'range-native-proof' / 'slice-primitive' / 'boundary-fragment' / 'default-combined-full100g-w92'
w113 = json.loads((W113R / 'metrics' / 'metrics.json').read_text())
w109 = json.loads((W109R / 'metrics' / 'metrics.json').read_text())
w92 = json.loads((W92R / 'metrics' / 'metrics.json').read_text())


def ratio(a, b):
    return a / b if b else None


metrics = {
    'run': 'W116 combined ordinary-default full 100 GB gate (base bf730027, after W114/W115) — FAILED: W114 tag_credit refusal (no relaxation)',
    'gate_status': 'FAILED',
    'gate_failed': True,
    'failure_stage': 'range-fragment Route refine (Route build before plan stage)',
    'failure': {
        'refusal_kind': rf['kind'],
        'refusal_line': rf_line,
        'required': required, 'budget': budget, 'fixed': int(rf['fixed']), 'arrays': int(rf['arrays']),
        'team': int(rf['team']), 'tag': tag, 'look_stop': int(rf['look_stop']),
        'window': int(rf['window']),
        'look_unit': look_unit,
        'stop_hist_unit_derived': stop_hist_unit,
        'stop_hist_unit_cap': 3158016,
        'stop_hist_unit_ok': stop_hist_unit <= 3158016,
        'stop_hist_credit_refused': 'kind=stop_hist_credit' in err_txt,
        'tag_credit_refused': 'kind=tag_credit' in err_txt,
        'single_parent_postings': postings,
        'single_parent_tag_bytes': tag,
        'tag_window_budget_constant': 384 << 20,
        'max_single_parent_postings_fitting_budget': max_postings,
        'postings_over_budget_cap': over_postings,
        'postings_over_cap_ratio': postings / max_postings,
        'required_over_budget_bytes': over_budget,
        'credit_budget_le_approved_1017904976': budget <= approved,
        'approved_minus_budget': approved - budget,
        'tag_plus_look_stop_eq_required': tag + int(rf['look_stop']) == required,
        'w114_predicted_largest_parent_postings': 389000000,
        'actual_over_w114_predicted': postings / 389000000,
        'w114_pre_gate_refusal_threshold_postings': 505398824,
        'actual_over_pre_gate_threshold': postings / 505398824,
        'w113_mean_split_postings': 173378553358 / 2315,
        'actual_over_w113_mean_split': postings / (173378553358 / 2315),
        'helper_exit_status': helper_exit_status,
        'xsa_error': xsa_err,
        'relaxation': 'none',
    },
    'identity': json.loads((R / 'identity' / 'version.json').read_text()),
    'pin': None, 'size': 0, 'cmp_rc': None,
    'output_produced': False,
    'rc': int((L / 'arm-rc.txt').read_text().strip()),
    'exit_status': exit_status,
    'nonzero_status_line': nonzero,
    'start_utc': start_utc, 'end_utc': end_utc,
    'wall_epoch_s': wall_epoch, 'wall_gnu_s': gnu_wall,
    'cpu_user_s': user, 'cpu_sys_s': sys_t, 'cpu_total_s': user + sys_t,
    'avg_cores': (user + sys_t) / wall_epoch,
    'avg_cores_gnu_percent': user + sys_t,
    'maxrss_kib': maxrss,
    'pss_peak_kib': pss_peak, 'pss_anon_peak_kib': pss_anon, 'pss_file_peak_kib': pss_file,
    'pss_vmhwm_peak_kib': pss_vmhwm,
    'threads_peak': threads_peak, 'children_peak': children_peak,
    'sum_children_rss_peak_kib': child_rss_peak,
    'prep_child_rss_peak_kib': prep_rss_peak,
    'prep_child_rss_peak_by_comm': prep_peak_by_comm,
    'range_fragment_rss_peak_kib': rf_rss_peak,
    'xsa_rss_peak_kib': xsa_rss_peak,
    'xsa_threads_peak': xsa_threads_peak, 'range_fragment_threads_peak': rf_threads_peak,
    'major_faults': major, 'minor_faults': minor, 'fs_input_blocks': fsin, 'fs_output_blocks': fsout,
    'prep_wall_s': prep_wall,
    'prep_breakdown_s': {
        'parse_columns': parse_columns,
        'id_lift_inverse': id_lift_inverse,
        'vocab': vocab_s,
        'post_vocab_finalize': post_vocab_finalize,
    },
    'prep_internal_s': {
        'PFP_PARSE_phase_sum': sum(float(pfp_parse[k]) for k in ('scan_s', 'root_s', 'radix_s', 'gather_s', 'name_s')),
        'PFP_ID_PARSE_phase_sums': [sum(float(x[k]) for k in ('scan_s', 'root_s', 'radix_s', 'gather_s', 'name_s')) for x in pfp_id_parses],
        'PFP_LIFT_TIME': {k: float(lift_time[k]) for k in ('view', 'count', 'plan', 'route', 'sort', 'expand', 'finish', 'total')},
        'PFP_LIFT_time_workers': int(lift_time['workers']),
        'PFP_LIFT_time_waves': int(lift_time['waves']),
        'PFP_LIFT_time_expand_team_sum': int(lift_time['expand_team_sum']),
        'PFP_LIFT_time_expand_lanes_max': int(lift_time['expand_lanes_max']),
        'PFP_PARSE_workers': int(pfp_parse['workers']),
        'PFP_PARSE_root_workers': int(pfp_parse['root_workers']),
        'PFP_ID_PARSE_workers': [int(x['workers']) for x in pfp_id_parses],
        'PFP_VOCAB_BUCKETS_workers': int(vocab_buckets['workers']),
        'PFP_VOCAB_BUCKETS_groups': int(vocab_buckets['groups']),
        'PFP_VOCAB_BUCKETS_source_ranges': int(vocab_buckets['source_ranges']),
        'PFP_VOCAB_BUCKETS_target_ranges': int(vocab_buckets['target_ranges']),
        'PFP_VOCAB_BUCKETS_payload_spool': int(vocab_buckets['payload_spool']),
    },
    'helper_start_epoch': helper_start_epoch,
    'refusal_log_epoch': refusal_log_epoch,
    'view_end_epoch': view_end_epoch,
    'range_fragment_portion_wall_s': range_frag_wall,
    'view_total_s': view_total,
    'route_until_refusal_s': route_until_refusal,
    'helper_exit_lag_s': helper_exit_lag,
    'view': {k: float(view[k]) for k in ('total_s', 'census_s', 'scatter_s', 'plcp_s', 'rmq_s')},
    'view_scratch_bytes': int(view_scratch['scratch_bytes']),
    'view_input_parse_bytes': int(view_scratch['input_parse_bytes']),
    'view_stride_bytes': int(view_scratch['stride_bytes']),
    'geometry': {'workers': int(pcap['workers']), 'slots': int(pcap['slots']),
                 'target': int(pcap['target']), 'capacity_target': int(pcap['capacity_target']),
                 'requested_target': int(pcap['requested_target']), 'grant': int(pcap['grant'])},
    'wide_lane_policy': wide,
    'route_construction_policy': cpol,
    'posting_note': posting_note,
    'prep_parse': pfp_parse,
    'prep_id_parses': pfp_id_parses,
    'lift': lift,
    'lift_time': lift_time,
    'lift_lanes': lift_lanes,
    'lift_shape': shape_lift[0] if shape_lift else None,
    'vocab_shape': shape_vocab[0] if shape_vocab else None,
    'vocab_buckets': vocab_buckets,
    'vocab': vocab,
    'columns': json.loads((W113R / 'logs' / 'journal.json').read_text())['identity']['columns'],
    'disk': disk,
    'load': {'first': loads[0], 'peak': max(loads), 'last': loads[-1]},
    'free_nvme1n1': {'first': fr1[0], 'min': min(fr1), 'last': fr1[-1]},
    'free_nvme2n1': {'first': fr2[0], 'min': min(fr2), 'last': fr2[-1]},
    'monitor': {'samples': len(samples), 'pss_samples': len(pss_rows),
                'first_sample_utc': samples[0]['utc'], 'last_sample_utc': samples[-1]['utc'],
                'first_pss_utc': pss_rows[0]['utc'] if pss_rows else None,
                'last_pss_utc': pss_rows[-1]['utc'] if pss_rows else None},
    'not_reached': {
        'route_build_complete': False, 'route_phases': False, 'route_occupancy': False,
        'route_lookahead_line': False, 'route_parallel_line': False,
        'plan': False, 'wires_run': False, 'grid': False, 'job_pipeline': False,
        'w115_marker': False, 'key_group_marker_lines': 0,
        'fold': False, 'assembly': False, 'post_helper_tail': False,
        'output_index': False, 'journal': False, 'groups': False,
        'plan_ranges_trailer': False, 'chi_files': 0, 'contexts': 0, 'fragments': 0,
        'm1_direct': False, 'carries': 0, 'block_count': None,
    },
    'references': {
        'w113_wall_epoch_s': w113['wall_epoch_s'], 'w113_wall_gnu_s': w113['wall_gnu_s'],
        'w109_wall_epoch_s': w109['wall_epoch_s'], 'w92_wall_epoch_s': w92['wall_epoch_s'],
        'one_day_budget_s': 6606,
    },
}

comp = {
    'gate_completed': False,
    'one_day_claimed': False,
    'one_day_ratio': None,
    'one_day_gap_s': None,
    'full_vs_w113': None, 'full_vs_w109': None, 'full_vs_w92': None,
    'partial_elapsed_s': wall_epoch,
    'partial_elapsed_note': 'aborted at Route refine; not a completed-gate wall and not comparable to 7,761 s / 6,606 s',
}
for label, ref in (('w113', w113), ('w109', w109), ('w92', w92)):
    pb = ref['prep_breakdown_s']
    comp[f'prep_vs_{label}'] = ratio(prep_wall, ref['prep_wall_s'])
    comp[f'prep_delta_vs_{label}_s'] = prep_wall - ref['prep_wall_s']
    comp[f'parse_vs_{label}'] = ratio(parse_columns, pb['parse_columns'])
    comp[f'parse_delta_vs_{label}_s'] = parse_columns - pb['parse_columns']
    comp[f'id_lift_vs_{label}'] = ratio(id_lift_inverse, pb['id_lift_inverse'])
    comp[f'id_lift_delta_vs_{label}_s'] = id_lift_inverse - pb['id_lift_inverse']
    comp[f'vocab_vs_{label}'] = ratio(vocab_s, pb['vocab'])
    comp[f'vocab_delta_vs_{label}_s'] = vocab_s - pb['vocab']
    comp[f'post_vocab_vs_{label}'] = ratio(post_vocab_finalize, pb['post_vocab_finalize'])
    comp[f'post_vocab_delta_vs_{label}_s'] = post_vocab_finalize - pb['post_vocab_finalize']
    comp[f'view_total_vs_{label}'] = ratio(view_total, float(ref['view']['total_s']))
    comp[f'view_total_delta_vs_{label}_s'] = view_total - float(ref['view']['total_s'])
metrics['comparison'] = comp
metrics['credit_analysis'] = {
    'stop_hist_unit_ok': stop_hist_unit == 3158016,
    'stop_hist_credit_refused': False,
    'tag_credit_refused': True,
    'tag_credit_required': required,
    'tag_credit_budget': budget,
    'tag_credit_tag_bytes': tag,
    'single_parent_postings': postings,
    'single_parent_tag_bytes_over_384MiB': tag - (384 << 20),
    'max_single_parent_postings_fitting_budget': max_postings,
    'required_over_budget_bytes': over_budget,
    'credit_budget_le_approved': budget <= approved,
    'w113_projection_invalidated': True,
    'note': 'W114 assumed 100 GB largest single parent ~389 M postings; measured at least 1,804,343,303 postings (tag 3.61 GB) -> hard refusal per approved design; no relaxation',
}
(R / 'metrics').mkdir(exist_ok=True)
(R / 'metrics' / 'metrics.json').write_text(json.dumps(metrics, indent=2, sort_keys=True) + '\n')
print(json.dumps({k: metrics[k] for k in ('gate_status', 'rc', 'exit_status', 'wall_epoch_s', 'wall_gnu_s',
                                          'cpu_total_s', 'avg_cores', 'maxrss_kib', 'pss_peak_kib',
                                          'prep_wall_s', 'prep_breakdown_s', 'view_total_s',
                                          'route_until_refusal_s', 'failure', 'comparison', 'disk', 'load')},
                 indent=2, sort_keys=True))
