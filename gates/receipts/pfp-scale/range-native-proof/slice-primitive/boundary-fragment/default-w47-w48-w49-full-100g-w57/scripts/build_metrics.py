#!/usr/bin/env python3
import csv, json, re, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

R = Path('/home/erikg/worktrees/sxgc/pi-worktree-4dcf3bf9-0702-4ed8-9c78-0636a9001655-s0-0/gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/default-w47-w48-w49-full-100g-w57')
W = Path('/mnt/nvme1n1/erikg/w57/100g-default')
D = W / 'scratch' / '.xsa-pfp-9664dd677c7f5b31'
RF = D / 'range-fragment-work' / 'range-fragment'
L = W / 'logs'

def fields(line):
    return dict(t.split('=', 1) for t in line.split()[1:] if '=' in t)
def pref(lines, p):
    return [fields(l) for l in lines if l.startswith(p + ' ')]
def single(lines, p):
    xs = pref(lines, p); assert len(xs) == 1, (p, len(xs)); return xs[0]
def utc_epoch(s):
    return datetime.strptime(s.strip(), '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc).timestamp()

stages = (RF / 'logs' / 'stages.stderr').read_text(errors='replace').splitlines()
asm = (RF / 'logs' / 'assemble.stderr').read_text(errors='replace').splitlines()
fold = (RF / 'logs' / 'fold.stderr').read_text(errors='replace').splitlines()
time_txt = (L / 'arm-time.txt').read_text()
m = re.search(r'Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): (\d+):(\d+):(\d+)', time_txt)
gnu_wall = int(m.group(1))*3600 + int(m.group(2))*60 + int(m.group(3))
user = float(re.search(r'User time \(seconds\): ([\d.]+)', time_txt).group(1))
sys_t = float(re.search(r'System time \(seconds\): ([\d.]+)', time_txt).group(1))
maxrss = int(re.search(r'Maximum resident set size \(kbytes\): (\d+)', time_txt).group(1))
major = int(re.search(r'Major \(requiring I/O\) page faults: (\d+)', time_txt).group(1))
minor = int(re.search(r'Minor \(reclaiming a frame\) page faults: (\d+)', time_txt).group(1))
fsin = int(re.search(r'File system inputs: (\d+)', time_txt).group(1))
fsout = int(re.search(r'File system outputs: (\d+)', time_txt).group(1))
exit_status = int(re.search(r'Exit status: (\d+)', time_txt).group(1))

start_utc = (L / 'start-utc-arm.txt').read_text().strip()
end_utc = (L / 'end-utc-arm.txt').read_text().strip()
start_epoch = int((L / 'start-epoch.txt').read_text())
end_epoch = int((L / 'end-epoch.txt').read_text())
wall_epoch = end_epoch - start_epoch

samples = list(csv.DictReader(open(L / 'samples.tsv'), delimiter='\t'))
loads = [float(r['load'].split()[0]) for r in samples]
fr1 = [int(r['free_nvme1n1']) for r in samples]
fr2 = [int(r['free_nvme2n1']) for r in samples]
pss = list(csv.DictReader(open(L / 'pss-samples.tsv'), delimiter='\t'))
pss_peak = max(int(r['pss_kib']) for r in pss)
pss_anon = max(int(r['pss_anon_kib']) for r in pss)
pss_file = max(int(r['pss_file_kib']) for r in pss)
threads_peak = max(int(r['threads']) for r in pss)
children_peak = max(int(r['children']) for r in pss)
child_rss_peak = max(int(r['sum_children_rss_kib']) for r in pss)

route_build = single(stages, 'RANGE_FRAG_ROUTE_BUILD')
route_phases = single(stages, 'RANGE_FRAG_ROUTE_PHASES')
view = single(stages, 'PFP_VIEW_PHASES')
plan_phases = single(stages, 'RANGE_FRAG_PLAN_PHASES')
session = single(stages, 'RANGE_FRAG_SESSION_PHASES')
helper_self = single(stages, 'RANGE_NATIVE_SELF')
asm_self = single(asm, 'RANGE_NATIVE_SELF')
overlap = single(stages, 'RANGE_FRAG_OVERLAP_PHASES')
wires = single(stages, 'RANGE_FRAG_WIRES')
run = single(stages, 'RANGE_FRAG_RUN')
grid = single(stages, 'ONE_EXPANSION_GRID')
cert = single(stages, 'PFP_WIRES_RUN_CERT')
pcap = single(stages, 'RANGE_NATIVE_PLAN_CAPACITY')
pool = single(stages, 'RANGE_NATIVE_POOL')
cons = single(stages, 'PFP_ROUTE_CONSTRUCTION phase=final')

# helper start from stages.stderr mtime minus helper run-native wall
st_mtime = (RF / 'logs' / 'stages.stderr').stat().st_mtime
helper_wall = float(helper_self['wall_s'])
helper_start_epoch = st_mtime - helper_wall
end_epoch_real = end_epoch
range_frag_wall = end_epoch_real - helper_start_epoch
prep_wall = helper_start_epoch - start_epoch
helper_end_epoch = helper_start_epoch + helper_wall
tail_wall = end_epoch_real - helper_end_epoch
fold_start = (RF / 'logs' / 'fold.stdout').stat().st_mtime
fold_end = (RF / 'logs' / 'fold.stderr').stat().st_mtime
asm_start = (RF / 'logs' / 'assemble.stdout').stat().st_mtime
asm_end = (RF / 'logs' / 'assemble.stderr').stat().st_mtime
journal_mtime = (RF / 'journal.json').stat().st_mtime
checkpoint_mtime = (D / 'checkpoint.journal').stat().st_mtime
parse_done = max((D/'columns'/'parse.u64').stat().st_mtime, (D/'columns'/'phrases.ref').stat().st_mtime)
inverse_done = (D/'columns'/'inverse').stat().st_mtime
vocab_done = (D/'columns'/'vocab').stat().st_mtime

def read_disk():
    out = {}
    for name in ('full','fragments','wires','carries','trailer','logs','state'):
        p = RF / name
        if p.exists():
            out[name] = int(subprocess.check_output(['du','-sb',str(p)]).split()[0])
    out['work_total'] = int(subprocess.check_output(['du','-sb',str(RF)]).split()[0])
    out['output'] = (W/'out'/'index').stat().st_size
    out['columns_total'] = int(subprocess.check_output(['du','-sb',str(D/'columns')]).split()[0])
    out['scratch_total'] = int(subprocess.check_output(['du','-sb',str(D)]).split()[0])
    out['retained_work_plus_output'] = out['work_total'] + out['output']
    return out
disk = read_disk()

# chunk totals
import struct
chi_chunks = chi_bytes = chi_raw = chi_unique = 0
for g in range(512):
    p = RF/'full'/f'range.{g}'/'chi'
    h = open(p,'rb').read(192)
    raw, uniq = struct.unpack_from('<QQ', h, 40)
    (ch,) = struct.unpack_from('<Q', h, 72)
    chi_raw += raw; chi_unique += uniq; chi_chunks += ch; chi_bytes += p.stat().st_size

# W47 reference numbers (from W47 receipt README)
w47 = {
    'range_only_wall_s': 12145.520379,
    'helper_session_wall_s': 10775.461192,
    'route_build_wall_s': 2969.347960,
    'wires_s': 4205.450186,
    'run_wall_s': 3461.098321,
    'wires_run_s': 7666.548507,
    'fold_wall_s': 305.314940,
    'assemble_wall_s': 717.906247,
    'hash_wall_s': 48.215878,
    'post_helper_tail_s': 1087.215341,
    'maxrss_kib': 445751884,
    'pss_peak_kib': 445813416,
    'work_total': 114312836871,
    'output_bytes': 69146841904,
    'cpu_s': 1368192.70,
    'avg_cores': 112.65,
}
metrics = {
    'run': 'W57 default full 100 GB exact gate (ordinary default xsa build)',
    'identity': json.loads((R/'identity'/'version.json').read_text()),
    'pin': '312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542',
    'size': 69146841904,
    'rc': int((L/'arm-rc.txt').read_text().strip()),
    'cmp_rc': int((R/'logs'/'verify'/'cmp-rc.txt').read_text().split('=')[1].strip()),
    'start_utc': start_utc, 'end_utc': end_utc,
    'wall_epoch_s': wall_epoch, 'wall_gnu_s': gnu_wall,
    'cpu_user_s': user, 'cpu_sys_s': sys_t, 'cpu_total_s': user+sys_t,
    'avg_cores': (user+sys_t)/wall_epoch,
    'maxrss_kib': maxrss, 'pss_peak_kib': pss_peak, 'pss_anon_peak_kib': pss_anon,
    'pss_file_peak_kib': pss_file, 'threads_peak': threads_peak,
    'children_peak': children_peak, 'sum_children_rss_peak_kib': child_rss_peak,
    'major_faults': major, 'minor_faults': minor, 'fs_input_blocks': fsin, 'fs_output_blocks': fsout,
    'exit_status': exit_status,
    'prep_wall_s': prep_wall,
    'prep_breakdown_s': {
        'parse_columns': parse_done - start_epoch,
        'id_lift_inverse': inverse_done - parse_done,
        'vocab': vocab_done - inverse_done,
        'post_vocab_finalize': helper_start_epoch - vocab_done,
    },
    'prep_internal_s': {
        'PFP_PARSE_phase_sum': 139.845975+60.777766+163.923526+299.212982+356.593551,
        'PFP_LIFT_TIME_total': 1307.386,
    },
    'helper_start_epoch': helper_start_epoch,
    'range_fragment_portion_wall_s': range_frag_wall,
    'helper_run_native_wall_s': helper_wall,
    'post_helper_tail_s': tail_wall,
    'tail_breakdown_s': {
        'helper_exit_wait': fold_start - helper_end_epoch,
        'fold': fold_end - fold_start,
        'gap_fold_to_assemble': asm_start - fold_end,
        'assemble': asm_end - asm_start,
        'hash': journal_mtime - asm_end,
        'group_journal': checkpoint_mtime - journal_mtime,
        'finish': end_epoch_real - checkpoint_mtime,
    },
    'view': {k: float(view[k]) for k in ('total_s','census_s','scatter_s','plcp_s','rmq_s')},
    'view_scratch_bytes': int(single(stages,'PFP_VIEW_SCRATCH')['scratch_bytes']),
    'route_build': {'builds': int(route_build['builds']), 'wall_s': float(route_build['wall_s']),
                    'cpu_s': float(route_build['cpu_s']), 'maxrss_kib': int(route_build['maxrss_kib'])},
    'route_phases': {k: route_phases.get(k) for k in ('view_s','route_s','root_census_s','root_plan_s','root_encode_s','refine_s','refine_decode_s','refine_encode_s','refine_parents','refine_steps','refine_splits','refined_offsets','root_offsets','final_bands','max_depth','posting_extent','posting_peak')},
    'plan_phases_s': float(plan_phases['plan_s']),
    'session_phases': {k: float(session[k]) for k in ('plan_s','wires_s','run_s','session_wall_s')},
    'overlap_phases': {k: overlap[k] for k in ('stream_wall_s','lane_occupancy','overlap_s','emit_before_all_scans','first_emit_start_s','last_scan_end_s','last_emit_end_s','pending_peak','ready_queue_peak','credit_hits','scan_inflight_peak','ready_credit','scan_window')},
    'wires': {'wires_s': float(wires['wires_s']), 'order_s': float(wires['order_s']), 'runs': int(wires['runs']), 'expand_rows': int(wires['expand_rows']), 'fresh': int(wires['fresh']), 'open': int(wires['open'])},
    'run': {'wall_s': float(run['wall_s']), 'order_s': float(run['order_s']), 'expand_s': float(run['expand_s']), 'rows': int(run['rows']), 'expand_rows': int(run['expand_rows'])},
    'row_expansions': 1,
    'expanded_rows': int(wires['expand_rows']) + int(run['expand_rows']),
    'grid': {k: grid[k] for k in ('enabled','ranges','checked','fallback','primary_wires','position_reads','closed_runs','m11_samples_seed','local_runs','rows','ownership','cache_verify_mismatches','grid_cpu_s','cert_ops','cert_bytes','cert_cpu_s')},
    'wires_run_cert': cert,
    'geometry': {'workers': int(pcap['workers']), 'slots': int(pcap['slots']), 'target': int(pcap['target']), 'capacity_target': int(pcap['capacity_target']), 'requested_target': int(pcap['requested_target']), 'grant': int(pcap['grant']), 'pool_lanes': int(pool['lanes']), 'slot_cap': int(pool['slot_cap']), 'posting_extent': int(pool['posting_extent'])},
    'construction': {k: cons[k] for k in ('mode','bands_in','bands_out','frontier_reserved','frontier_peak','wave_peak','cache_pages','window_credit_bytes','work_required_bytes','file_extent_bytes','bounded_floor_bytes')},
    'chunks': {'chunks': chi_chunks, 'chunk_bytes': chi_bytes, 'raw': chi_raw, 'unique': chi_unique},
    'disk': disk,
    'load': {'first': loads[0], 'peak': max(loads), 'last': loads[-1]},
    'free_nvme1n1': {'first': fr1[0], 'min': min(fr1), 'last': fr1[-1]},
    'free_nvme2n1': {'first': fr2[0], 'min': min(fr2), 'last': fr2[-1]},
    'w47_reference': w47,
    'comparison': {
        'range_fragment_portion_vs_w47': range_frag_wall / w47['range_only_wall_s'],
        'range_fragment_portion_delta_s': range_frag_wall - w47['range_only_wall_s'],
        'full_pipeline_vs_w47_range_only': wall_epoch / w47['range_only_wall_s'],
        'full_pipeline_vs_one_day_6606': wall_epoch / 6606.0,
        'range_fragment_portion_vs_one_day_6606': range_frag_wall / 6606.0,
        'prep_vs_one_day_6606': prep_wall / 6606.0,
    },
    'chunk_selfcheck': (R/'logs'/'verify'/'chunk-selfcheck.txt').read_text().splitlines()[-1] if (R/'logs'/'verify'/'chunk-selfcheck.txt').is_file() and (R/'logs'/'verify'/'chunk-selfcheck.txt').stat().st_size else 'pending',
}
(R/'metrics').mkdir(exist_ok=True)
(R/'metrics'/'metrics.json').write_text(json.dumps(metrics, indent=2, sort_keys=True) + '\n')
print(json.dumps({k: metrics[k] for k in ('wall_epoch_s','wall_gnu_s','cpu_total_s','avg_cores','maxrss_kib','pss_peak_kib','prep_wall_s','range_fragment_portion_wall_s','helper_run_native_wall_s','post_helper_tail_s','comparison','disk','load','free_nvme1n1')}, indent=2, sort_keys=True))
