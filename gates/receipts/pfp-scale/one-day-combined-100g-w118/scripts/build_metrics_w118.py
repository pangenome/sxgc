#!/usr/bin/env python3
"""W118: fresh ordinary-default full 100 GB exact gate on merged main 98e291a1 (after W117 fallback + W115 marker + W114 credit).

Collects identity, phase timings, resource usage, disk, retained W70-W76
evidence, W79/W80/W81 baseline evidence (W82), and the newly merged lanes:
  * W84/W91 direct final m1 emitter-to-container streaming (all-oversize
    default shape: mode=direct, block_count 0 in every fragment, 96 B
    checkpoint + 16 B/block directory stage, peak reorder accounting)
  * W85 bounded mapped Route payload release window (Route RSS) and mapped
    refine source decode
  * W87 band-local fold prototype receipt (lab-only; product byte unchanged)
  * W89 Wires+Run compute/occupancy (fastkey metadata, active slots 32,
    512 KiB child pipes, checkpoint overload)
  * W90 prep reductions (hash fusion, parallel lift count/route/finish,
    wave-parallel pack, raw-fd vocab bucket buffer)
  * W78/W87 token-space prototype presence (byte SXI2 unchanged)
plus the merged lanes W110 (Wires+Run GridAccum/seam/sink/occupancy),
W111 (Route refine scratch pools/dense page) and W112 (prep residual), and
honest comparisons vs W109 (7,839 s), W92 (8,549 s), W82 (11,102 s), W76, W69
and the 6,606 s one-day budget.
"""
import csv, json, re, struct, subprocess
from pathlib import Path

R = Path(__file__).resolve().parents[1]
W = Path('/mnt/nvme1n1/erikg/w118/100g-default')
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


def find_sub(lines, sub):
    xs = [l for l in lines if sub in l]
    assert len(xs) == 1, (sub, len(xs))
    return fields(xs[0].split(':', 1)[1] if xs[0].startswith('build --pfp:') else xs[0])


stages = (RF / 'logs' / 'stages.stderr').read_text(errors='replace').splitlines()
asm = (RF / 'logs' / 'assemble.stderr').read_text(errors='replace').splitlines()
fold = (RF / 'logs' / 'fold.stderr').read_text(errors='replace').splitlines()
errors = (D / 'errors.log').read_text(errors='replace').splitlines()
time_txt = (L / 'arm-time.txt').read_text()
m = re.search(r'Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): (\d+):(\d+):(\d+)', time_txt)
gnu_wall = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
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
prep_rss = [int(r['prep_rss_kib']) for r in samples if r.get('prep_rss_kib')]
pss_rows = list(csv.DictReader(open(L / 'pss-samples.tsv'), delimiter='\t'))
rss_samples = [int(r['rf_rss_kib']) for r in samples if r.get('rf_rss_kib')]
pss_peak = max([int(r['pss_kib']) for r in pss_rows] or [0])
pss_anon = max([int(r['pss_anon_kib']) for r in pss_rows] or [0])
pss_file = max([int(r['pss_file_kib']) for r in pss_rows] or [0])
threads_peak = max([int(r['rf_threads']) for r in samples if r.get('rf_threads')] or [0])
children_peak = max([int(r['children']) for r in pss_rows] or [0])
child_rss_peak = max([int(r['sum_children_rss_kib']) for r in pss_rows] or [0])

route_build = single(stages, 'RANGE_FRAG_ROUTE_BUILD')
route_phases = single(stages, 'RANGE_FRAG_ROUTE_PHASES')
view = single(stages, 'PFP_VIEW_PHASES')
view_scratch = single(stages, 'PFP_VIEW_SCRATCH')
plan_phases = single(stages, 'RANGE_FRAG_PLAN_PHASES')
session = single(stages, 'RANGE_FRAG_SESSION_PHASES')
helper_self = single(stages, 'RANGE_NATIVE_SELF')
overlap = single(stages, 'RANGE_FRAG_OVERLAP_PHASES')
overlap_base = single(stages, 'RANGE_FRAG_OVERLAP')
job_pipe = single(stages, 'RANGE_FRAG_JOB_PIPELINE')
job_bnd = single(stages, 'RANGE_FRAG_JOB_BOUNDARY')
wires = single(stages, 'RANGE_FRAG_WIRES')
wires_ph = single(stages, 'RANGE_FRAG_WIRES_PHASES')
run = single(stages, 'RANGE_FRAG_RUN')
grid = single(stages, 'ONE_EXPANSION_GRID')
grid_cert = single(stages, 'ONE_EXPANSION_GRID_CERT')
cert = single(stages, 'PFP_WIRES_RUN_CERT')
pcap = single(stages, 'RANGE_NATIVE_PLAN_CAPACITY')
pool = single(stages, 'RANGE_NATIVE_POOL')
cons = single(stages, 'PFP_ROUTE_CONSTRUCTION phase=final')
occ = single(stages, 'PFP_ROUTE_OCCUPANCY')
radix = single(stages, 'PFP_RADIX')
la = single(stages, 'PFP_ROUTE_LOOKAHEAD')
par = single(stages, 'PFP_ROUTE_PARALLEL')
tag_fallback_lines = [fields(l) for l in stages if l.startswith('PFP_ROUTE_TAG_FALLBACK ')]
marker_lines = [fields(l) for l in stages if l.startswith('KEY_GROUP_MARKER ')]
marker_pool = [m for m in marker_lines if m.get('path') == 'pool']
marker_tags = [m for m in marker_lines if 'tag' in m]
refusal_lines = [l for l in stages if 'REFUSED' in l or 'REFUSAL' in l]
retain = single(stages, 'RANGE_FRAG_RETAIN')
wp = single(stages, 'PFP_WIRES_RUN_POLICY')
m1_direct = single(stages, 'RANGE_FRAG_M1_DIRECT')
m1_adopt = single(asm, 'RANGE_FRAG_M1_ADOPT')
chi_merge = single(asm, 'XSA_CHI_CHUNK_MERGE')
chi_layout = single(asm, 'XSA_CHI_CHUNKS_LAYOUT')
chi_union = single(asm, 'XSA_CHI_UNION_EXTERNAL')
chi_union_sorted = single(asm, 'XSA_CHI_UNION_SORTED')
m5 = single(asm, 'BOUNDARY_FULL_M5')
concat = single(asm, 'BOUNDARY_CONCAT_PROFILE')
asm_prof = single(asm, 'BOUNDARY_ASSEMBLE_PROFILE')
asm_self = single(asm, 'RANGE_NATIVE_SELF')
pfp_parse = single(errors, 'PFP_PARSE')
pfp_id_parses = pref(errors, 'PFP_ID_PARSE')
lift_time = single(errors, 'PFP_LIFT_TIME')
lift = single(errors, 'PFP_LIFT')
lift_lanes = pref(errors, 'PFP_LIFT_LANES')
vocab_buckets = single(errors, 'PFP_VOCAB_BUCKETS')
shape_lift = pref(errors, 'XSA_SHAPE site=lift')
shape_vocab = pref(errors, 'XSA_SHAPE site=vocab')
repair_ledger = pref(errors + stages, 'REPAIR_LEDGER')
fold_transport = single(fold, 'RANGE_FOLD_TRANSPORT')
balanced_fold = find_sub(fold, 'BALANCED_FOLD')
range_fold = single(fold, 'RANGE_FOLD')

# helper start from stages.stderr mtime minus helper run-native wall
st_mtime = (RF / 'logs' / 'stages.stderr').stat().st_mtime
helper_wall = float(helper_self['wall_s'])
helper_start_epoch = st_mtime - helper_wall
range_frag_wall = end_epoch - helper_start_epoch
prep_wall = helper_start_epoch - start_epoch
helper_end_epoch = helper_start_epoch + helper_wall
tail_wall = end_epoch - helper_end_epoch
fold_start = (RF / 'logs' / 'fold.stdout').stat().st_mtime
fold_end = (RF / 'logs' / 'fold.stderr').stat().st_mtime
asm_start = (RF / 'logs' / 'assemble.stdout').stat().st_mtime
asm_end = (RF / 'logs' / 'assemble.stderr').stat().st_mtime
journal_mtime = (RF / 'journal.json').stat().st_mtime
checkpoint_mtime = (D / 'checkpoint.journal').stat().st_mtime
parse_done = max((D / 'columns' / 'parse.u64').stat().st_mtime,
                 (D / 'columns' / 'typemeta').stat().st_mtime)
inverse_done = (D / 'columns' / 'inverse').stat().st_mtime
vocab_done = (D / 'errors.log').stat().st_mtime


def du(p):
    return int(subprocess.check_output(['du', '-sb', str(p)]).split()[0])


def w109_grid_field(name):
    for line in (R.parent / 'one-day-combined-100g-w109' / 'logs' / 'stages.stderr').read_text().splitlines():
        if line.startswith('ONE_EXPANSION_GRID '):
            f = dict(t.split('=', 1) for t in line.split()[1:] if '=' in t)
            return int(f[name]) if name in f else None
    return None


disk = {}
for name in ('full', 'fragments', 'wires', 'carries', 'trailer', 'logs', 'state'):
    p = RF / name
    if p.exists():
        disk[name] = du(p)
disk['work_total'] = du(RF)
disk['output'] = (W / 'out' / 'index').stat().st_size
disk['columns_total'] = du(D / 'columns')
disk['scratch_total'] = du(D)
disk['retained_work_plus_output'] = disk['work_total'] + disk['output']

chi_chunks = chi_bytes = chi_raw = chi_unique = 0
for g in range(512):
    p = RF / 'full' / f'range.{g}' / 'chi'
    h = open(p, 'rb').read(192)
    raw, uniq = struct.unpack_from('<QQ', h, 40)
    (ch,) = struct.unpack_from('<Q', h, 72)
    chi_raw += raw; chi_unique += uniq; chi_chunks += ch; chi_bytes += p.stat().st_size

frag_bytes = frag_m11 = frag_m12 = frag_m13 = frag_blocks = 0
frag_versions = set()
for g in range(512):
    p = RF / 'fragments' / f'frag.{g}'
    frag_bytes += p.stat().st_size
    h = open(p, 'rb').read(264)
    assert h[:8] == b'XSBFRG01', (g, h[:8])
    (ver,) = struct.unpack_from('<Q', h, 8)
    frag_versions.add(ver)
    blockc, m11c, m12c, m13c = struct.unpack_from('<QQQQ', h, 208)
    frag_blocks += blockc; frag_m11 += m11c; frag_m12 += m12c; frag_m13 += m13c


def col_header(rel):
    p = D / 'columns' / rel
    h = open(p, 'rb').read(64)
    return {
        'path': f'columns/{rel}', 'bytes': p.stat().st_size,
        'magic': h[:8].decode('latin1'),
        'header_u64': list(struct.unpack_from('<QQQQQQQ', h, 8)),
    }


columns = {r: col_header(r) for r in ('parse.u64', 'typemeta', 'inverse', 'histogram', 'vocab')}
j = json.loads((RF / 'journal.json').read_text())

RFP = R.parent / 'range-native-proof' / 'slice-primitive' / 'boundary-fragment'

def cols_of(receipt_name):
    return json.loads((RFP / receipt_name / 'logs' / 'journal.json').read_text())['identity']['columns']


w92cols = cols_of('default-combined-full100g-w92')
w82cols = cols_of('default-combined-full100g-w82')
w76cols = cols_of('default-combined-full100g-w76')
w69cols = cols_of('default-combined-full100g-w69')
columns_identical_w92 = {k: v['sha256'] == w92cols[k]['sha256'] for k, v in j['identity']['columns'].items()}
columns_identical_w82 = {k: v['sha256'] == w82cols[k]['sha256'] for k, v in j['identity']['columns'].items()}
columns_identical_w76 = {k: v['sha256'] == w76cols[k]['sha256'] for k, v in j['identity']['columns'].items()}
columns_identical_w69 = {k: v['sha256'] == w69cols[k]['sha256'] for k, v in j['identity']['columns'].items()}

carries = sorted((RF / 'carries').iterdir())
carries_bytes = sum(p.stat().st_size for p in carries)

w92 = json.loads((RFP / 'default-combined-full100g-w92' / 'metrics' / 'metrics.json').read_text())
w82 = json.loads((RFP / 'default-combined-full100g-w82' / 'metrics' / 'metrics.json').read_text())
w76 = json.loads((RFP / 'default-combined-full100g-w76' / 'metrics' / 'metrics.json').read_text())
w109 = json.loads((R.parent / 'one-day-combined-100g-w109' / 'metrics' / 'metrics.json').read_text())
w113 = json.loads((R.parent / 'one-day-combined-100g-w113' / 'metrics' / 'metrics.json').read_text())
w69 = {
    'full_wall_s': 13517.0, 'prep_wall_s': 3704.473986,
    'range_fragment_s': 9812.526014,
    'route_build_s': 2124.385308, 'wires_run_s': 5752.096042,
    'fold_s': 275.344090, 'assemble_s': 1394.413577,
    'post_helper_tail_s': 1854.299038,
    'cpu_total_s': 873282.87, 'avg_cores': 64.606,
    'maxrss_kib': 450737616, 'pss_peak_kib': 451061480,
    'work_total': 110145026412,
}


def ratio(a, b):
    return a / b if b else None


ckpt_path = RF / 'state' / 'm1-direct.ckpt'
dir_path = RF / 'state' / 'm1-direct.dir'
ckpt = {}
if ckpt_path.is_file():
    b = ckpt_path.read_bytes()
    vals = struct.unpack('<8sQQQQQQQQQQQ', b)
    keys = ('version', 'range_count', 'runs_total', 'block_count', 'payload_bytes',
            'directory_bytes', 'direct_blocks', 'seam_blocks', 'm1_crc', 'directory_fnv')
    ckpt = dict(zip(keys, vals[1:11]))
    ckpt['bytes'] = len(b)
    ckpt['magic'] = vals[0].decode('latin1')
dir_bytes = dir_path.stat().st_size if dir_path.is_file() else 0

metrics = {
    'run': 'W118 default full 100 GB exact gate (ordinary default xsa build on merged main 98e291a1 after W117 fallback + W115 marker + W114 credit)',
    'identity': json.loads((R / 'identity' / 'version.json').read_text()),
    'pin': j['index']['sha256'], 'size': j['index']['bytes'],
    'rc': int((L / 'arm-rc.txt').read_text().strip()),
    'cmp_rc': int((R / 'logs' / 'verify' / 'cmp-rc.txt').read_text().split('=')[1].strip()),
    'start_utc': start_utc, 'end_utc': end_utc,
    'wall_epoch_s': wall_epoch, 'wall_gnu_s': gnu_wall,
    'cpu_user_s': user, 'cpu_sys_s': sys_t, 'cpu_total_s': user + sys_t,
    'avg_cores': (user + sys_t) / wall_epoch,
    'maxrss_kib': maxrss, 'pss_peak_kib': pss_peak, 'pss_anon_peak_kib': pss_anon,
    'pss_samples': len(pss_rows), 'rss_peak_sampled_kib': max(rss_samples or [0]),
    'pss_sampler_note': 'PSS sampler exited before wrapper.pid appeared (startup ordering); PSS peak unavailable; GNU max RSS and 60s sampled RSS recorded',
    'pss_file_peak_kib': pss_file, 'threads_peak': threads_peak,
    'children_peak': children_peak, 'sum_children_rss_peak_kib': child_rss_peak,
    'prep_child_rss_peak_kib': max(prep_rss or [0]),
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
        'PFP_PARSE_phase_sum': sum(float(pfp_parse[k]) for k in ('scan_s', 'root_s', 'radix_s', 'gather_s', 'name_s')),
        'PFP_ID_PARSE_phase_sums': [sum(float(x[k]) for k in ('scan_s', 'root_s', 'radix_s', 'gather_s', 'name_s')) for x in pfp_id_parses],
        'PFP_PARSE_root_workers': int(pfp_parse['root_workers']),
        'PFP_ID_PARSE_root_workers': [int(x['root_workers']) for x in pfp_id_parses],
        'PFP_LIFT_TIME': {k: float(lift_time[k]) for k in ('view', 'count', 'plan', 'route', 'sort', 'expand', 'finish', 'total')},
        'PFP_LIFT_time_workers': int(lift_time['workers']),
        'PFP_LIFT_time_waves': int(lift_time['waves']),
        'PFP_LIFT_time_expand_team_sum': int(lift_time['expand_team_sum']),
        'PFP_LIFT_time_expand_lanes_max': int(lift_time['expand_lanes_max']),
        'PFP_PARSE_workers': int(pfp_parse['workers']),
        'PFP_ID_PARSE_workers': [int(x['workers']) for x in pfp_id_parses],
        'PFP_VOCAB_BUCKETS_workers': int(vocab_buckets['workers']),
        'PFP_VOCAB_BUCKETS_groups': int(vocab_buckets['groups']),
        'PFP_VOCAB_BUCKETS_source_ranges': int(vocab_buckets['source_ranges']),
        'PFP_VOCAB_BUCKETS_target_ranges': int(vocab_buckets['target_ranges']),
        'PFP_VOCAB_BUCKETS_payload_spool': int(vocab_buckets['payload_spool']),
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
        'finish': max(0.0, (L / 'arm-rc.txt').stat().st_mtime - checkpoint_mtime),
    },
    'view': {k: float(view[k]) for k in ('total_s', 'census_s', 'scatter_s', 'plcp_s', 'rmq_s')},
    'view_scratch_bytes': int(view_scratch['scratch_bytes']),
    'view_input_parse_bytes': int(view_scratch['input_parse_bytes']),
    'view_stride_bytes': int(view_scratch['stride_bytes']),
    'route_build': {'builds': int(route_build['builds']), 'wall_s': float(route_build['wall_s']),
                    'cpu_s': float(route_build['cpu_s']), 'maxrss_kib': int(route_build['maxrss_kib'])},
    'route_phases': {k: route_phases.get(k) for k in
                     ('view_s', 'route_s', 'root_census_s', 'root_plan_s', 'root_encode_s', 'refine_s',
                      'refine_decode_s', 'refine_encode_s', 'refine_space_s', 'refine_parents', 'refine_steps',
                      'refine_splits', 'refined_offsets', 'root_offsets', 'final_bands', 'max_depth',
                      'posting_extent', 'posting_peak', 'posting_ram', 'grant', 'planner_s', 'prepare_s',
                      'engine_s', 'route_cpu_s', 'posting_read_bytes', 'rchar', 'wchar', 'syscr', 'syscw',
                      'maxrss_kib', 'pss_anon_kib', 'pss_file_kib', 'rss_kib', 'vm_hwm_kib')},
    'route_occupancy': {k: occ.get(k) for k in
                        ('team', 'root_encode_lanes', 'root_encode_enc_type', 'root_encode_map',
                         'root_encode_cpu_s', 'root_encode_wall_s', 'root_encode_avg_cores',
                         'root_counted_lane_min', 'root_counted_lane_max',
                         'root_routed_lane_min', 'root_routed_lane_max',
                         'refine_decode_cpu_s', 'refine_decode_wall_s', 'refine_decode_avg_cores',
                         'refine_encode_cpu_s', 'refine_encode_wall_s', 'refine_encode_avg_cores',
                         'refine_witness_s', 'refine_witness_cpu_s',
                         'refine_encode_batches', 'refine_encode_threads_min',
                         'refine_waves_min', 'refine_waves_singletons',
                         'refine_encode_direct', 'refine_decode_chunk_passes', 'refine_decode_chunk_tasks',
                         'refine_encode_stage_batches', 'refine_encode_stage_out_peak',
                         'refine_encode_map_batches', 'refine_encode_map_out_peak')},
    'radix': {k: radix.get(k) for k in ('w', 'buckets', 'ranges', 'source', 'root_offsets',
                                        'refined_offsets', 'posting_extent', 'max_depth_used',
                                        'census_unit', 'target', 'census_bytes', 'census_posting_bytes',
                                        'census_s', 'root_census_s')},
    'route_lookahead': {k: la.get(k) for k in ('mode', 'L', 'generations', 'bin_cap', 'parents', 'passes',
                                               'stops', 'open_windows', 'gen_fallbacks', 'digit_fallbacks',
                                               'extra_decodes', 'max_children', 'look_bytes', 'stop_hist_unit',
                                               'stop_hist_recon', 'tag_peak', 'tag_parents', 'fallback_parents',
                                               'tag_windows', 'fallback_windows')},
    'w114_stop_hist_credit': {
        'stop_hist_unit': int(la.get('stop_hist_unit', 0) or 0),
        'expected_stop_hist_unit': 256 * 12336,
        'stop_hist_recon': int(la.get('stop_hist_recon', 0) or 0),
        'look_bytes': int(la.get('look_bytes', 0) or 0),
        'look_stop_unit': int(la.get('look_bytes', 0) or 0) + int(la.get('stop_hist_unit', 0) or 0),
        'approved_stop_hist_bound': 3158016,
        'credit_budget_min': int(par.get('credit_budget_min', 0) or 0),
        'credit_configured': int(par.get('credit_configured', 0) or 0),
        'credit_peak': int(par.get('credit_peak', 0) or 0),
        'approved_credit_ceiling': 1017904976,
        'configured_credit_le_ceiling': int(par.get('credit_configured', 0) or 0) <= 1017904976,
        'tag_peak': int(la.get('tag_peak', 0) or 0),
        'tag_parents': int(la.get('tag_parents', 0) or 0),
        'fallback_parents': int(la.get('fallback_parents', 0) or 0),
        'tag_windows': int(la.get('tag_windows', 0) or 0),
        'fallback_windows': int(la.get('fallback_windows', 0) or 0),
        'refusals': refusal_lines,
    },
    'w117_tag_fallback': {
        'tag_reserve_bytes': 63168880,
        'window_tag_bytes_constant': 384 << 20,
        'tag_budget_at_budget_min': int(par.get('credit_budget_min', 0) or 0) - int(la.get('look_bytes', 0) or 0) - int(la.get('stop_hist_unit', 0) or 0) - 63168880,
        'fallback_lines': len(tag_fallback_lines),
        'fallback_lines_all_action_exact': all(x.get('action') == 'exact' for x in tag_fallback_lines),
        'fallback_lines_match_counter': len(tag_fallback_lines) == int(la.get('fallback_parents', 0) or 0),
        'fallback_postings_sum': sum(int(x.get('postings', 0)) for x in tag_fallback_lines),
        'fallback_postings_max': max([int(x.get('postings', 0)) for x in tag_fallback_lines] or [0]),
        'fallback_tag_bytes_max': max([int(x.get('tag_bytes', 0)) for x in tag_fallback_lines] or [0]),
        'fallback_records_sample': tag_fallback_lines[:5],
    },
    'w115_marker': {
        'pool_lines': marker_pool,
        'tag_lines': marker_tags,
        'pool_slots': int(marker_pool[0].get('slots', 0)) if marker_pool else 0,
        'pool_bytes': int(marker_pool[0].get('bytes', 0)) if marker_pool else 0,
        'pool_cap_bytes': int(marker_pool[0].get('cap_bytes', 0)) if marker_pool else 0,
        'pool_cap_slots': int(marker_pool[0].get('cap_slots', 0)) if marker_pool else 0,
        'per_lane_cap_bytes': int(marker_pool[0].get('per_lane_cap_bytes', 0)) if marker_pool else 0,
        'peak_bytes_all_tags': max([int(m.get('peak_bytes', 0)) for m in marker_tags] or [0]),
        'marker_groups': max([int(m.get('marker_groups', 0)) for m in marker_tags] or [0]),
        'boundary_steps_replaced': max([int(m.get('boundary_steps_replaced', 0)) for m in marker_tags] or [0]),
        'seam_fast_jumps': max([int(m.get('seam_fast_jumps', 0)) for m in marker_tags] or [0]),
        'job_pipeline_key_group_marker_pool_bytes': int(job_pipe.get('key_group_marker_pool_bytes', 0) or 0),
        'job_pipeline_key_group_marker_peak_bytes': int(job_pipe.get('key_group_marker_peak_bytes', 0) or 0),
        'approved_cap_bytes': 707355168,
    },
    'route_parallel': {k: par.get(k) for k in ('mode', 'team', 'pool', 'credit_budget_min',
                                               'credit_configured', 'credit_peak', 'waves', 'max_wave',
                                               'window', 'windows', 'max_window', 'extent_credit',
                                               'splits', 'jobs', 'fallback')},
    'w85_route_release': {
        'route_build_maxrss_kib': int(route_build['maxrss_kib']),
        'route_phases_maxrss_kib': int(route_phases.get('maxrss_kib', 0) or 0),
        'route_phases_pss_file_kib': int(route_phases.get('pss_file_kib', 0) or 0),
        'root_encode_map': int(occ['root_encode_map']),
        'root_encode_lanes': int(occ['root_encode_lanes']),
        'root_encode_enc_type': int(occ['root_encode_enc_type']),
        'root_encode_wall_s': float(occ['root_encode_wall_s']),
        'root_encode_cpu_s': float(occ['root_encode_cpu_s']),
        'refine_encode_stage_out_peak': int(occ['refine_encode_stage_out_peak']),
        'refine_encode_map_batches': int(occ['refine_encode_map_batches']),
        'release_budget_bytes': 2 << 30,
    },
    'plan_phases_s': float(plan_phases['plan_s']),
    'session_phases': {k: float(session[k]) for k in ('plan_s', 'wires_s', 'run_s', 'session_wall_s')},
    'job_pipeline': {k: job_pipe.get(k) for k in
                     ('jobs', 'ranges', 'order_calls', 'order_desc', 'expand_rows', 'rows', 'tiles',
                      'order_s', 'grid_s', 'tile_plan_s', 'expand_s', 'sink_s', 'scan_wall_sum',
                      'emit_wall_sum', 'pool_cap', 'peak_retained_slots', 'boundary_probes',
                      'boundary_desc', 'phase_jobs', 'phase_m11', 'pipe_block_s', 'cat_wait_s',
                      'drain_wait_s', 'merge_s')},
    'job_boundary': {k: job_bnd.get(k) for k in ('ranges', 'probes', 'descriptors', 'wall_s')},
    'overlap_base': {k: overlap_base.get(k) for k in
                     ('ranges', 'lanes', 'scans', 'emits', 'rows', 'order_calls', 'order_desc',
                      'expand_rows', 'order_s', 'expand_s', 'order_pass_calls', 'order_pass_desc',
                      'order_pass_s', 'job_pipeline')},
    'overlap_phases': {k: overlap.get(k) for k in
                       ('schedule', 'stream_wall_s', 'lane_occupancy', 'overlap_s',
                        'emit_before_all_scans', 'first_emit_start_s', 'last_scan_end_s',
                        'last_emit_end_s', 'pending_peak', 'ready_queue_peak', 'credit_hits',
                        'scan_inflight_peak', 'ready_credit', 'scan_window', 'job_pipeline',
                        'order_workers', 'expand_threads', 'active_range_cap', 'pool_cap',
                        'peak_retained_slots')},
    'w89_compute': {
        'active_range_cap': int(overlap.get('active_range_cap', 0) or 0),
        'expand_threads': int(overlap.get('expand_threads', 0) or 0),
        'tiles': int(job_pipe.get('tiles', 0)),
        'pipe_block_s': float(job_pipe.get('pipe_block_s', 0) or 0),
        'cat_wait_s': float(job_pipe.get('cat_wait_s', 0) or 0),
        'drain_wait_s': float(job_pipe.get('drain_wait_s', 0) or 0),
        'sink_s': float(job_pipe.get('sink_s', 0) or 0),
        'stream_wall_s': float(overlap.get('stream_wall_s', 0) or 0),
        'lane_occupancy': float(overlap.get('lane_occupancy', 0) or 0),
        'fastkey_metadata': 'KEY_META_MAX_PAYLOAD=50 Slot.code bits; slot_key_* compare fastpath',
        'row_pipe_capacity_bytes': 512 << 10,
    },
    'wires_run_policy': {k: wp.get(k) for k in ('version', 'schedule', 'lanes', 'ranges', 'ready_credit',
                                                'scan_window', 'cert_threads', 'stream', 'bounded_queue',
                                                'default_activation')},
    'wires': {k: wires.get(k) for k in ('ranges', 'runs', 'fresh', 'open', 'wires_s', 'lane_prepare_s',
                                        'order_calls', 'order_desc', 'expand_rows', 'order_s', 'expand_s')},
    'wires_phases': {k: wires_ph.get(k) for k in ('lane_prepare_s', 'oversize_scan_s', 'retained_scan_s',
                                                  'compose_s', 'replay_s', 'save_s', 'wires_s', 'lanes',
                                                  'ranges')},
    'run': {k: run.get(k) for k in ('ranges', 'lanes', 'rows', 'order_calls', 'order_desc',
                                    'expand_rows', 'order_s', 'expand_s', 'wall_s')},
    'retain': {k: retain.get(k) for k in ('ranges', 'lanes', 'batches', 'oversize_batches', 'slot_cap',
                                          'total_slot_capacity', 'retained_ranges', 'nonretained_ranges',
                                          'replayed', 'replay_rows', 'replay_order_calls')},
    'row_expansions': 1,
    'expanded_rows': int(wires['expand_rows']) + int(run['expand_rows']),
    'grid': {k: grid.get(k) for k in ('enabled', 'ranges', 'checked', 'fallback', 'primary_wires',
                                      'position_reads', 'closed_runs', 'm11_samples_seed', 'local_runs',
                                      'rows', 'ownership', 'cache_verify_mismatches', 'grid_cpu_s',
                                      'cert_ops', 'cert_bytes', 'cert_cpu_s', 'after_head', 'order_cached',
                                      'run_position_reads', 'sweep_witness_raises')},
    'w110_wires_run': {
        'run_position_reads': int(grid.get('run_position_reads', 0) or 0),
        'sweep_witness_raises': int(grid.get('sweep_witness_raises', 0) or 0),
        'grid_cpu_s': float(grid.get('grid_cpu_s', 0) or 0),
        'cert_cpu_s': float(grid_cert.get('cpu_s', 0) or 0),
        'row_pipe_q_packets': 8,
        'active_range_cap': int(overlap.get('active_range_cap', 0) or 0),
        'w109_run_position_reads': w109_grid_field('run_position_reads'),
        'w109_sweep_witness_raises': w109_grid_field('sweep_witness_raises'),
    },
    'w111_route_refine': {
        'refine_decode_chunk_passes': int(occ.get('refine_decode_chunk_passes', 0) or 0),
        'refine_decode_chunk_tasks': int(occ.get('refine_decode_chunk_tasks', 0) or 0),
        'refine_decode_s': float(route_phases.get('refine_decode_s', 0) or 0),
        'refine_encode_s': float(route_phases.get('refine_encode_s', 0) or 0),
        'refine_waves_singletons': int(occ.get('refine_waves_singletons', 0) or 0),
        'source': 'look_lane_pool/look_task_pool reset(U leff) + dense extra_page resolve',
    },
    'w112_prep_residual': {
        'lift_ranges': int(lift['ranges']),
        'lift_waves': int(lift_time['waves']),
        'lift_team_sum': int(lift_time['team_sum']),
        'lift_expand_team_sum': int(lift_time['expand_team_sum']),
        'lift_expand_lanes_max': int(lift_time['expand_lanes_max']),
        'lift_lanes_lines': len(lift_lanes),
        'lift_shared_groups': int(lift['shared_groups']),
        'lift_array_bound': int(lift['array_bound']),
        'vocab_source_ranges': int(vocab_buckets['source_ranges']),
        'vocab_groups': int(vocab_buckets['groups']),
        'id_parse_workers': [int(x['workers']) for x in pfp_id_parses],
        'parse_root_workers': int(pfp_parse['root_workers']),
        'source': 'parallel Phase A, raw digest overlap, fresh receipt digest reuse, parallel ID decode, default-init lift slab, parallel lift route, balanced 32 ranges/1 wave',
    },
    'grid_cert': grid_cert,
    'wires_run_cert': cert,
    'geometry': {'workers': int(pcap['workers']), 'slots': int(pcap['slots']),
                 'target': int(pcap['target']), 'capacity_target': int(pcap['capacity_target']),
                 'requested_target': int(pcap['requested_target']), 'grant': int(pcap['grant']),
                 'pool_lanes': int(pool['lanes']), 'slot_cap': int(pool['slot_cap']),
                 'posting_extent': int(pool['posting_extent'])},
    'construction': {k: cons[k] for k in ('mode', 'bands_in', 'bands_out', 'frontier_reserved',
                                          'frontier_peak', 'wave_peak', 'cache_pages',
                                          'window_credit_bytes', 'work_required_bytes',
                                          'file_extent_bytes', 'bounded_floor_bytes')},
    'lift': lift,
    'lift_time': lift_time,
    'lift_lanes': lift_lanes,
    'lift_shape': shape_lift[0] if shape_lift else None,
    'vocab_shape': shape_vocab[0] if shape_vocab else None,
    'vocab_buckets': vocab_buckets,
    'prep_parse': pfp_parse,
    'prep_id_parses': pfp_id_parses,
    'repair_ledger': repair_ledger,
    'carries': {'files': len(carries), 'bytes': carries_bytes, 'per_file_bytes': 8336,
                'names_sample': [p.name for p in carries[:3]],
                'full_carry_any': any(p.name.startswith('full.') for p in carries),
                'chi_carry_any': any('chi-carry' in p.name for p in carries),
                'writer_carry_any': any('writer-carry' in p.name for p in carries)},
    'chunks': {'chunks': chi_chunks, 'chunk_bytes': chi_bytes, 'raw': chi_raw, 'unique': chi_unique},
    'fragment_v3': {'frag_bytes': frag_bytes, 'block_count': frag_blocks, 'm11_count': frag_m11,
                    'm12_count': frag_m12, 'm13_count': frag_m13, 'versions': sorted(frag_versions),
                    'm13_stage_dir_bytes': 512 * 6144},
    'm1_direct': {
        'log': m1_direct,
        'adopt': m1_adopt,
        'checkpoint': ckpt,
        'directory_stage_bytes': dir_bytes,
        'm1_staging_removed_bytes': w82['fragment_v3']['frag_bytes'] - frag_bytes,
        'assembly_concat': {'blocks': int(concat['blocks']),
                            'm1_direct_blocks': int(concat['m1_direct_blocks']),
                            'm1_seam_blocks': int(concat['m1_seam_blocks'])},
        'fragment_block_count': frag_blocks,
        'w88_10g_reference': {'direct_m1_mode': 'mixed', 'deferred_ranges': 117,
                              'block_count': 3393442,
                              'direct_blocks': 3392930, 'seam_blocks': 512,
                              'directory_bytes': 54295072, 'peak_reorder_bytes': 2747915906},
    },
    'fanin': {k: chi_merge.get(k) for k in ('fragments', 'chunks', 'ranges', 'windows', 'max_active',
                                            'max_block_bytes', 'cursor_buffer_credit_bytes', 'budget_bytes',
                                            'reader_files', 'reader_fds', 'fd_cache_max', 'fd_cache_opens',
                                            'fd_cache_evictions', 'fd_cache_hits', 'fanin_limit',
                                            'max_tree_fanin', 'max_tree_depth')},
    'chi_union': {k: chi_union.get(k) for k in ('reason', 'fragments', 'ranges', 'raw', 'distinct', 'duplicates',
                                                'generation_workers', 'generation_s', 'count_s', 'encode_s',
                                                'peak_rss_kb')},
    'chi_layout': {k: chi_layout.get(k) for k in ('fragments', 'raw', 'fragment_unique_sum', 'chunks',
                                                  'chunk_bytes', 'raw_bytes', 'saved_bytes')},
    'assembly_profile': asm_prof,
    'concat_profile': concat,
    'm5_profile': m5,
    'fold_lines': fold,
    'fold_transport': fold_transport,
    'balanced_fold': balanced_fold,
    'range_fold': range_fold,
    'columns': columns,
    'columns_identical_to_w92': columns_identical_w92,
    'columns_identical_to_w82': columns_identical_w82,
    'columns_identical_to_w76': columns_identical_w76,
    'columns_identical_to_w69': columns_identical_w69,
    'disk': disk,
    'load': {'first': loads[0], 'peak': max(loads), 'last': loads[-1]},
    'free_nvme1n1': {'first': fr1[0], 'min': min(fr1), 'last': fr1[-1]},
    'free_nvme2n1': {'first': fr2[0], 'min': min(fr2), 'last': fr2[-1]},
    'w92_reference': {k: w92.get(k) for k in ('wall_epoch_s', 'wall_gnu_s', 'prep_wall_s',
                                              'range_fragment_portion_wall_s', 'helper_run_native_wall_s',
                                              'post_helper_tail_s', 'cpu_total_s', 'avg_cores', 'maxrss_kib',
                                              'pss_peak_kib', 'view', 'route_build', 'session_phases',
                                              'plan_phases_s', 'lift_time', 'disk', 'load',
                                              'route_occupancy', 'job_pipeline', 'overlap_phases',
                                              'prep_breakdown_s', 'tail_breakdown_s', 'assembly_profile',
                                              'fragment_v3', 'comparison')},
    'w82_reference': {k: w82.get(k) for k in ('wall_epoch_s', 'wall_gnu_s', 'prep_wall_s',
                                              'range_fragment_portion_wall_s', 'helper_run_native_wall_s',
                                              'post_helper_tail_s', 'cpu_total_s', 'avg_cores', 'maxrss_kib',
                                              'pss_peak_kib', 'view', 'route_build', 'session_phases',
                                              'plan_phases_s', 'lift_time', 'disk', 'load',
                                              'route_occupancy', 'job_pipeline', 'overlap_phases',
                                              'prep_breakdown_s', 'tail_breakdown_s', 'assembly_profile',
                                              'fragment_v3', 'comparison', 'maxrss_kib')},
    'w76_reference': {k: w76.get(k) for k in ('wall_epoch_s', 'prep_wall_s', 'range_fragment_portion_wall_s',
                                              'helper_run_native_wall_s', 'post_helper_tail_s', 'cpu_total_s',
                                              'avg_cores', 'maxrss_kib', 'pss_peak_kib', 'view', 'route_build',
                                              'session_phases', 'plan_phases_s', 'lift_time', 'disk', 'load',
                                              'route_occupancy', 'job_pipeline', 'overlap_phases',
                                              'prep_breakdown_s', 'tail_breakdown_s', 'comparison')},
    'w69_reference': w69,
    'w109_reference': {k: w109.get(k) for k in ('wall_epoch_s', 'wall_gnu_s', 'prep_wall_s', 'prep_breakdown_s',
                                                'prep_internal_s', 'range_fragment_portion_wall_s',
                                                'helper_run_native_wall_s', 'post_helper_tail_s',
                                                'tail_breakdown_s', 'cpu_total_s', 'avg_cores', 'maxrss_kib',
                                                'pss_peak_kib', 'view', 'route_build', 'route_phases',
                                                'route_occupancy', 'session_phases', 'plan_phases_s',
                                                'lift_time', 'lift', 'lift_lanes', 'vocab_buckets', 'prep_parse',
                                                'prep_id_parses', 'job_pipeline', 'overlap_phases', 'wires',
                                                'wires_phases', 'run', 'grid', 'grid_cert', 'wires_run_cert',
                                                'fold_transport', 'balanced_fold', 'range_fold', 'columns',
                                                'disk', 'load', 'comparison')},
    'w113_reference': {k: w113.get(k) for k in ('wall_epoch_s', 'wall_gnu_s', 'prep_wall_s', 'prep_breakdown_s',
                                                'prep_internal_s', 'range_fragment_portion_wall_s',
                                                'helper_run_native_wall_s', 'post_helper_tail_s',
                                                'tail_breakdown_s', 'cpu_total_s', 'avg_cores', 'maxrss_kib',
                                                'pss_peak_kib', 'view', 'route_build', 'route_phases',
                                                'route_occupancy', 'route_lookahead', 'route_parallel',
                                                'session_phases', 'plan_phases_s', 'lift_time', 'lift',
                                                'lift_lanes', 'vocab_buckets', 'prep_parse', 'prep_id_parses',
                                                'job_pipeline', 'overlap_phases', 'wires', 'wires_phases',
                                                'run', 'grid', 'grid_cert', 'wires_run_cert', 'fold_transport',
                                                'balanced_fold', 'range_fold', 'columns', 'disk', 'load',
                                                'comparison')},
    'comparison': {
        'full_vs_w113': ratio(wall_epoch, w113['wall_epoch_s']),
        'full_delta_vs_w113_s': wall_epoch - w113['wall_epoch_s'],
        'prep_vs_w113': ratio(prep_wall, w113['prep_wall_s']),
        'prep_delta_vs_w113_s': prep_wall - w113['prep_wall_s'],
        'view_total_vs_w113': ratio(float(view['total_s']), w113['view']['total_s']),
        'route_build_vs_w113': ratio(float(route_build['wall_s']), w113['route_build']['wall_s']),
        'route_build_delta_vs_w113_s': float(route_build['wall_s']) - w113['route_build']['wall_s'],
        'wires_run_vs_w113': ratio(float(session['wires_s']), w113['session_phases']['wires_s']),
        'wires_run_delta_vs_w113_s': float(session['wires_s']) - w113['session_phases']['wires_s'],
        'fold_vs_w113': ratio(fold_end - fold_start, w113['tail_breakdown_s']['fold']),
        'assemble_vs_w113': ratio(asm_end - asm_start, w113['tail_breakdown_s']['assemble']),
        'post_tail_vs_w113': ratio(tail_wall, w113['post_helper_tail_s']),
        'full_vs_w92': ratio(wall_epoch, w92['wall_epoch_s']),
        'full_delta_vs_w92_s': wall_epoch - w92['wall_epoch_s'],
        'full_gap_vs_one_day_6606_s': wall_epoch - 6606,
        'prep_vs_w92': ratio(prep_wall, w92['prep_wall_s']),
        'prep_delta_vs_w92_s': prep_wall - w92['prep_wall_s'],
        'parse_vs_w92': ratio(parse_done - start_epoch, w92['prep_breakdown_s']['parse_columns']),
        'parse_delta_vs_w92_s': (parse_done - start_epoch) - w92['prep_breakdown_s']['parse_columns'],
        'id_lift_vs_w92': ratio(inverse_done - parse_done, w92['prep_breakdown_s']['id_lift_inverse']),
        'id_lift_delta_vs_w92_s': (inverse_done - parse_done) - w92['prep_breakdown_s']['id_lift_inverse'],
        'vocab_vs_w92': ratio(vocab_done - inverse_done, w92['prep_breakdown_s']['vocab']),
        'vocab_delta_vs_w92_s': (vocab_done - inverse_done) - w92['prep_breakdown_s']['vocab'],
        'post_vocab_vs_w92': ratio(helper_start_epoch - vocab_done, w92['prep_breakdown_s']['post_vocab_finalize']),
        'post_vocab_delta_vs_w92_s': (helper_start_epoch - vocab_done) - w92['prep_breakdown_s']['post_vocab_finalize'],
        'range_fragment_vs_w92': ratio(range_frag_wall, w92['range_fragment_portion_wall_s']),
        'range_fragment_delta_vs_w92_s': range_frag_wall - w92['range_fragment_portion_wall_s'],
        'helper_vs_w92': ratio(helper_wall, w92['helper_run_native_wall_s']),
        'helper_delta_vs_w92_s': helper_wall - w92['helper_run_native_wall_s'],
        'view_total_vs_w92': ratio(float(view['total_s']), w92['view']['total_s']),
        'view_total_delta_vs_w92_s': float(view['total_s']) - w92['view']['total_s'],
        'route_build_vs_w92': ratio(float(route_build['wall_s']), w92['route_build']['wall_s']),
        'route_build_delta_vs_w92_s': float(route_build['wall_s']) - w92['route_build']['wall_s'],
        'wires_run_vs_w92': ratio(float(session['wires_s']), w92['session_phases']['wires_s']),
        'wires_run_delta_vs_w92_s': float(session['wires_s']) - w92['session_phases']['wires_s'],
        'overlap_stream_vs_w92': ratio(float(overlap['stream_wall_s']), float(w92['overlap_phases']['stream_wall_s'])),
        'fold_vs_w92': ratio(fold_end - fold_start, w92['tail_breakdown_s']['fold']),
        'fold_delta_vs_w92_s': (fold_end - fold_start) - w92['tail_breakdown_s']['fold'],
        'assemble_vs_w92': ratio(asm_end - asm_start, w92['tail_breakdown_s']['assemble']),
        'assemble_delta_vs_w92_s': (asm_end - asm_start) - w92['tail_breakdown_s']['assemble'],
        'post_tail_vs_w92': ratio(tail_wall, w92['post_helper_tail_s']),
        'post_tail_delta_vs_w92_s': tail_wall - w92['post_helper_tail_s'],
        'work_disk_vs_w92': ratio(du(RF), w92['disk']['work_total']),
        'work_disk_delta_vs_w92': du(RF) - w92['disk']['work_total'],
        'full_vs_w82': ratio(wall_epoch, w82['wall_epoch_s']),
        'full_delta_vs_w82_s': wall_epoch - w82['wall_epoch_s'],
        'full_vs_w76': ratio(wall_epoch, w76['wall_epoch_s']),
        'full_delta_vs_w76_s': wall_epoch - w76['wall_epoch_s'],
        'full_vs_w69': ratio(wall_epoch, w69['full_wall_s']),
        'full_delta_vs_w69_s': wall_epoch - w69['full_wall_s'],
        'full_vs_w109': ratio(wall_epoch, w109['wall_epoch_s']),
        'full_delta_vs_w109_s': wall_epoch - w109['wall_epoch_s'],
        'prep_vs_w109': ratio(prep_wall, w109['prep_wall_s']),
        'prep_delta_vs_w109_s': prep_wall - w109['prep_wall_s'],
        'parse_vs_w109': ratio(parse_done - start_epoch, w109['prep_breakdown_s']['parse_columns']),
        'parse_delta_vs_w109_s': (parse_done - start_epoch) - w109['prep_breakdown_s']['parse_columns'],
        'id_lift_vs_w109': ratio(inverse_done - parse_done, w109['prep_breakdown_s']['id_lift_inverse']),
        'id_lift_delta_vs_w109_s': (inverse_done - parse_done) - w109['prep_breakdown_s']['id_lift_inverse'],
        'vocab_vs_w109': ratio(vocab_done - inverse_done, w109['prep_breakdown_s']['vocab']),
        'vocab_delta_vs_w109_s': (vocab_done - inverse_done) - w109['prep_breakdown_s']['vocab'],
        'post_vocab_vs_w109': ratio(helper_start_epoch - vocab_done, w109['prep_breakdown_s']['post_vocab_finalize']),
        'post_vocab_delta_vs_w109_s': (helper_start_epoch - vocab_done) - w109['prep_breakdown_s']['post_vocab_finalize'],
        'range_fragment_vs_w109': ratio(range_frag_wall, w109['range_fragment_portion_wall_s']),
        'range_fragment_delta_vs_w109_s': range_frag_wall - w109['range_fragment_portion_wall_s'],
        'helper_vs_w109': ratio(helper_wall, w109['helper_run_native_wall_s']),
        'helper_delta_vs_w109_s': helper_wall - w109['helper_run_native_wall_s'],
        'view_total_vs_w109': ratio(float(view['total_s']), w109['view']['total_s']),
        'view_total_delta_vs_w109_s': float(view['total_s']) - w109['view']['total_s'],
        'route_build_vs_w109': ratio(float(route_build['wall_s']), w109['route_build']['wall_s']),
        'route_build_delta_vs_w109_s': float(route_build['wall_s']) - w109['route_build']['wall_s'],
        'wires_run_vs_w109': ratio(float(session['wires_s']), w109['session_phases']['wires_s']),
        'wires_run_delta_vs_w109_s': float(session['wires_s']) - w109['session_phases']['wires_s'],
        'overlap_stream_vs_w109': ratio(float(overlap['stream_wall_s']), float(w109['overlap_phases']['stream_wall_s'])),
        'fold_vs_w109': ratio(fold_end - fold_start, w109['tail_breakdown_s']['fold']),
        'fold_delta_vs_w109_s': (fold_end - fold_start) - w109['tail_breakdown_s']['fold'],
        'assemble_vs_w109': ratio(asm_end - asm_start, w109['tail_breakdown_s']['assemble']),
        'assemble_delta_vs_w109_s': (asm_end - asm_start) - w109['tail_breakdown_s']['assemble'],
        'post_tail_vs_w109': ratio(tail_wall, w109['post_helper_tail_s']),
        'post_tail_delta_vs_w109_s': tail_wall - w109['post_helper_tail_s'],
        'work_disk_vs_w109': ratio(du(RF), w109['disk']['work_total']),
        'work_disk_delta_vs_w109': du(RF) - w109['disk']['work_total'],
        'full_vs_one_day_6606': wall_epoch / 6606.0,
        'prep_vs_w82': ratio(prep_wall, w82['prep_wall_s']),
        'prep_delta_vs_w82_s': prep_wall - w82['prep_wall_s'],
        'prep_vs_w76': ratio(prep_wall, w76['prep_wall_s']),
        'prep_vs_w69': ratio(prep_wall, w69['prep_wall_s']),
        'prep_vs_one_day_6606': prep_wall / 6606.0,
        'range_fragment_vs_w82': ratio(range_frag_wall, w82['range_fragment_portion_wall_s']),
        'range_fragment_delta_vs_w82_s': range_frag_wall - w82['range_fragment_portion_wall_s'],
        'range_fragment_vs_w76': ratio(range_frag_wall, w76['range_fragment_portion_wall_s']),
        'range_fragment_vs_w69': ratio(range_frag_wall, w69['range_fragment_s']),
        'range_fragment_vs_one_day_6606': range_frag_wall / 6606.0,
        'helper_vs_w82': ratio(helper_wall, w82['helper_run_native_wall_s']),
        'helper_delta_vs_w82_s': helper_wall - w82['helper_run_native_wall_s'],
        'route_build_vs_w82': ratio(float(route_build['wall_s']), w82['route_build']['wall_s']),
        'route_build_delta_vs_w82_s': float(route_build['wall_s']) - w82['route_build']['wall_s'],
        'route_build_vs_w76': ratio(float(route_build['wall_s']), w76['route_build']['wall_s']),
        'route_build_vs_w69': ratio(float(route_build['wall_s']), w69['route_build_s']),
        'route_maxrss_vs_w82': ratio(int(route_build['maxrss_kib']), w82['route_build']['maxrss_kib']),
        'wires_run_vs_w82': ratio(float(session['wires_s']), w82['session_phases']['wires_s']),
        'wires_run_delta_vs_w82_s': float(session['wires_s']) - w82['session_phases']['wires_s'],
        'wires_run_vs_w76': ratio(float(session['wires_s']), w76['session_phases']['wires_s']),
        'wires_run_vs_w69': ratio(float(session['wires_s']), w69['wires_run_s']),
        'wires_run_vs_one_day_6606': float(session['wires_s']) / 6606.0,
        'overlap_stream_vs_w82': ratio(float(overlap['stream_wall_s']), float(w82['overlap_phases']['stream_wall_s'])),
        'overlap_stream_vs_w76': ratio(float(overlap['stream_wall_s']), float(w76['overlap_phases']['stream_wall_s'])),
        'view_census_vs_w76': ratio(float(view['census_s']), w76['view']['census_s']),
        'view_total_vs_w82': ratio(float(view['total_s']), w82['view']['total_s']),
        'fold_vs_w82': ratio(fold_end - fold_start, w82['tail_breakdown_s']['fold']),
        'fold_vs_w76': ratio(fold_end - fold_start, w76['tail_breakdown_s']['fold']),
        'fold_vs_w69': ratio(fold_end - fold_start, w69['fold_s']),
        'assemble_vs_w82': ratio(asm_end - asm_start, w82['tail_breakdown_s']['assemble']),
        'assemble_delta_vs_w82_s': (asm_end - asm_start) - w82['tail_breakdown_s']['assemble'],
        'assemble_vs_w76': ratio(asm_end - asm_start, w76['tail_breakdown_s']['assemble']),
        'assemble_vs_w69': ratio(asm_end - asm_start, w69['assemble_s']),
        'post_tail_vs_w82': ratio(tail_wall, w82['post_helper_tail_s']),
        'post_tail_vs_w76': ratio(tail_wall, w76['post_helper_tail_s']),
        'post_tail_vs_w69': ratio(tail_wall, w69['post_helper_tail_s']),
        'parse_vs_w82': ratio(parse_done - start_epoch, w82['prep_breakdown_s']['parse_columns']),
        'id_lift_vs_w82': ratio(inverse_done - parse_done, w82['prep_breakdown_s']['id_lift_inverse']),
        'vocab_vs_w82': ratio(vocab_done - inverse_done, w82['prep_breakdown_s']['vocab']),
        'post_vocab_vs_w82': ratio(helper_start_epoch - vocab_done, w82['prep_breakdown_s']['post_vocab_finalize']),
        'lift_vs_w82': ratio(float(lift_time['total']), float(w82['lift_time']['total'])),
        'lift_vs_w76': ratio(float(lift_time['total']), float(w76['lift_time']['total'])),
        'lift_expand_vs_w82': ratio(float(lift_time['expand']), float(w82['lift_time']['expand'])),
        'tiles_vs_w82': ratio(float(job_pipe['tiles']), float(w82['job_pipeline']['tiles'])),
        'tiles_vs_w76': ratio(float(job_pipe['tiles']), float(w76['job_pipeline']['tiles'])),
        'work_disk_vs_w82': ratio(du(RF), w82['disk']['work_total']),
        'work_disk_delta_vs_w82': du(RF) - w82['disk']['work_total'],
        'work_disk_vs_w76': ratio(du(RF), w76['disk']['work_total']),
        'work_disk_vs_w69': ratio(du(RF), w69['work_total']),
        'fragment_bytes_delta_vs_w82': frag_bytes - w82['fragment_v3']['frag_bytes'],
        'scratch_delta_vs_w82': du(D) - w82['disk']['scratch_total'],
    },
    'chunk_selfcheck': 'not_run (W113 compares all 512 chi SHA-256 against W92; no W92-style canonical verify/selfcheck rerun)',
}
(R / 'metrics').mkdir(exist_ok=True)
(R / 'metrics' / 'metrics.json').write_text(json.dumps(metrics, indent=2, sort_keys=True) + '\n')
print(json.dumps({k: metrics[k] for k in ('wall_epoch_s', 'wall_gnu_s', 'cpu_total_s', 'avg_cores',
                                          'maxrss_kib', 'pss_peak_kib', 'prep_wall_s',
                                          'range_fragment_portion_wall_s', 'helper_run_native_wall_s',
                                          'post_helper_tail_s', 'comparison', 'disk', 'load',
                                          'free_nvme1n1', 'chunk_selfcheck')}, indent=2, sort_keys=True))
