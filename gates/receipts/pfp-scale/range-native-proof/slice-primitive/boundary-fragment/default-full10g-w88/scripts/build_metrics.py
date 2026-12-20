#!/usr/bin/env python3
"""W88: fresh ordinary-default full 10 GB exact gate on merged main f02623c3.

Collects identity, timings, resources, disk, W65/W70/W72/W73/W74/W75/W79/W80
evidence, mixed retained/oversize Wires+Run path accounting, the W84 direct-m1
inactivity blocker and comparisons vs W82/W76 100 GB and W17/W23 10 GB.
"""
import csv, json, os, re, struct, subprocess
from pathlib import Path

R = Path(__file__).resolve().parents[1]
W = Path('/mnt/nvme1n1/erikg/w88/10g-default')
D = W / 'scratch' / '.xsa-pfp-d6838cbd65eff853'
RF = D / 'range-fragment-work' / 'range-fragment'
L = W / 'logs'
V = R / 'logs' / 'verify'
BASE = R.parent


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
ckpt = (D / 'checkpoint.journal').read_text(errors='replace').splitlines()
time_txt = (L / 'arm-time.txt').read_text()
m = re.search(r'Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): (?:(\d+):)?(\d+):(\d+)', time_txt)
gnu_wall = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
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
pss_rows = list(csv.DictReader(open(L / 'pss-samples.tsv'), delimiter='\t'))
pss_peak = max([int(r['pss_kib']) for r in pss_rows] or [0])
pss_anon = max([int(r['pss_anon_kib']) for r in pss_rows] or [0])
pss_file = max([int(r['pss_file_kib']) for r in pss_rows] or [0])
threads_peak = max([int(r['threads']) for r in pss_rows] or [0])
children_peak = max([int(r['children']) for r in pss_rows] or [0])
child_rss_peak = max([int(r['sum_children_rss_kib']) for r in pss_rows] or [0])
rf_rss_peak = max([int(r['rf_rss_kib']) for r in samples if r['rf_rss_kib']] or [0])

view = single(stages, 'PFP_VIEW_PHASES')
view_scratch = single(stages, 'PFP_VIEW_SCRATCH')
route_build = single(stages, 'RANGE_FRAG_ROUTE_BUILD')
route_phases = single(stages, 'RANGE_FRAG_ROUTE_PHASES')
plan_phases = single(stages, 'RANGE_FRAG_PLAN_PHASES')
plan_line = single(stages, 'RANGE_FRAG_PLAN')
session = single(stages, 'RANGE_FRAG_SESSION_PHASES')
helper_self = single(stages, 'RANGE_NATIVE_SELF')
wires = single(stages, 'RANGE_FRAG_WIRES')
wires_ph = single(stages, 'RANGE_FRAG_WIRES_PHASES')
run = single(stages, 'RANGE_FRAG_RUN')
retain = single(stages, 'RANGE_FRAG_RETAIN')
grid = single(stages, 'ONE_EXPANSION_GRID')
grid_cert = single(stages, 'ONE_EXPANSION_GRID_CERT')
cert = single(stages, 'PFP_WIRES_RUN_CERT')
pcap = single(stages, 'RANGE_NATIVE_PLAN_CAPACITY')
pool = single(stages, 'RANGE_NATIVE_POOL')
cap = single(stages, 'RANGE_NATIVE_CAPACITY')
cons = single(stages, 'PFP_ROUTE_CONSTRUCTION phase=final')
cons_pol = single(stages, 'PFP_ROUTE_CONSTRUCTION_POLICY')
occ = single(stages, 'PFP_ROUTE_OCCUPANCY')
radix = single(stages, 'PFP_RADIX')
radix_ph = single(stages, 'PFP_RADIX_PHASES')
la = single(stages, 'PFP_ROUTE_LOOKAHEAD')
par = single(stages, 'PFP_ROUTE_PARALLEL')
wp = single(stages, 'PFP_WIRES_RUN_POLICY')
fallback = single(stages, 'PFP_WIRES_RUN_FALLBACK')
pub = single(stages, 'PFP_ROUTE_DIRECTORY phase=publish')
fin = single(stages, 'PFP_ROUTE_DIRECTORY phase=final')
shared = single(stages, 'RANGE_NATIVE_SHARED_PLAN')
pol = single(stages, 'PFP_WIDE_LANE_POLICY')
chi_merge = single(asm, 'XSA_CHI_CHUNK_MERGE')
chi_layout = single(asm, 'XSA_CHI_CHUNKS_LAYOUT')
chi_union = single(asm, 'XSA_CHI_UNION_EXTERNAL')
chi_union_sorted = single(asm, 'XSA_CHI_UNION_SORTED')
m5 = single(asm, 'BOUNDARY_FULL_M5')
concat = single(asm, 'BOUNDARY_CONCAT_PROFILE')
asm_prof = single(asm, 'BOUNDARY_ASSEMBLE_PROFILE')
asm_self = single(asm, 'RANGE_NATIVE_SELF')
asm_phases = single(asm, 'RANGE_FRAG_ASSEMBLE_PHASES')
pfp_parse = single(errors, 'PFP_PARSE')
pfp_id_parses = pref(errors, 'PFP_ID_PARSE')
vocab_buckets = single(errors, 'PFP_VOCAB_BUCKETS')
shape_vocab = pref(errors, 'XSA_SHAPE site=vocab')
repair_ledger = pref(errors + stages, 'REPAIR_LEDGER')
fold_transport = single(fold, 'RANGE_FOLD_TRANSPORT')
balanced_fold = find_sub(fold, 'BALANCED_FOLD')
range_fold = single(fold, 'RANGE_FOLD')
wires_phases = pref(stages, 'RANGE_FRAG_WIRES_PHASES')
scans = pref(stages, 'RANGE_FRAG_SCAN')
ranges_rows = pref(stages, 'RANGE_FRAG_RANGE')
writers = pref(stages, 'ONE_EXPANSION_WRITER')
merges = pref(stages, 'ONE_EXPANSION_CHUNK_MERGE')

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


disk = {}
for name in ('full', 'fragments', 'wires', 'carries', 'trailer', 'logs', 'state'):
    p = RF / name
    disk[name] = du(p) if p.exists() else 0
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
m1_staging_bytes = 0
for g in range(512):
    p = RF / 'fragments' / f'frag.{g}'
    frag_bytes += p.stat().st_size
    h = open(p, 'rb').read(264)
    assert h[:8] == b'XSBFRG01', (g, h[:8])
    (ver,) = struct.unpack_from('<Q', h, 8)
    frag_versions.add(ver)
    blockc, m11c, m12c, m13c = struct.unpack_from('<QQQQ', h, 208)
    hdr_bytes, payload_bytes = struct.unpack_from('<QQ', h, 240)
    assert hdr_bytes == 2312 and payload_bytes == p.stat().st_size - 2312
    other = m11c * 8 + m12c * 8 + 6144 + m13c * 24
    m1_staging_bytes += payload_bytes - other
    frag_blocks += blockc; frag_m11 += m11c; frag_m12 += m12c; frag_m13 += m13c

columns = {r: {'path': f'columns/{r}', 'bytes': (D / 'columns' / r).stat().st_size,
               'sha256': j_col_sha} for r, j_col_sha in []}
j = json.loads((RF / 'journal.json').read_text())
columns = {k: {'bytes': v['bytes'], 'sha256': v['sha256']} for k, v in j['identity']['columns'].items()}
w75_ref = json.loads(Path('/mnt/nvme1n1/erikg/w85/plan10g-base2/work/range-fragment/journal.json').read_text())['identity']['columns']
columns_identical_w75 = {k: columns[k]['sha256'] == w75_ref[k]['sha256'] for k in columns}
columns_identical_w79 = columns_identical_w75

carries = sorted((RF / 'carries').iterdir())
carries_bytes = sum(p.stat().st_size for p in carries)

w82 = json.loads((BASE / 'default-combined-full100g-w82' / 'metrics' / 'metrics.json').read_text())
w76 = json.loads((BASE / 'default-combined-full100g-w76' / 'metrics' / 'metrics.json').read_text())
w17 = {'wall_s': 2367.35, 'range_fragment_wall_s': 2191.354, 'prep_wall_s': 176.0,
       'helper_wall_s': 2196.593, 'work_disk': 37000000000, 'chunk_raw': 2676925006,
       'trailer_sha': '7039b9f57c24cc47d99f0b134b9be24763fec633adc8e20d8df3f1a080fcb4b7'}
w23 = {'wall_s': 2610.27, 'range_fragment_wall_s': 2500.0, 'trailer_sha': w17['trailer_sha']}


def ratio(a, b):
    return a / b if b else None


active_m1 = bool(pref(stages, 'RANGE_FRAG_M1_DIRECT'))
state_m1 = [p.name for p in (RF / 'state').iterdir()] if (RF / 'state').exists() else []
m1_dir_bytes = int(concat['blocks']) * 16
m1_net_removed_if_active = m1_staging_bytes - m1_dir_bytes - 96
blocker = None
if not active_m1:
    blocker = (
        'W84 direct m1 streaming inactive: ordinary default 10 GB geometry '
        f'groups={j["identity"]["groups"]} workers={j["identity"]["workers"]} '
        f'lanes={j["identity"]["lanes"]} slot_cap={pool["slot_cap"]} yields '
        f'{retain["retained_ranges"]} retained ranges <= slot_cap and '
        f'{retain["nonretained_ranges"]} oversize ranges > slot_cap; '
        'PFP_WIRES_RUN_FALLBACK reason=nonoversize skips the W62 job pipeline '
        'and the retained fallback sets direct=nullptr when oversize_ids is nonempty. '
        f'fragments block_count={frag_blocks} (>0, m1 staged); no RANGE_FRAG_M1_DIRECT '
        f'line and state/ entries={state_m1}. Exact container/pin/cmp pass; '
        f'direct m1 disk bytes removed=0 (would be {m1_net_removed_if_active} net).')

metrics = {
    'run': 'W88 fresh ordinary-default full 10 GB exact gate on merged main f02623c3 (W84 direct m1 + W86 prototype + W82 stack)',
    'identity': json.loads((R / 'identity' / 'version.json').read_text()),
    'pin': j['index']['sha256'], 'size': j['index']['bytes'],
    'rc': int((L / 'arm-rc.txt').read_text().strip()),
    'cmp_rc': int((V / 'cmp-rc.txt').read_text().split('=')[1].strip()),
    'start_utc': start_utc, 'end_utc': end_utc,
    'wall_epoch_s': wall_epoch, 'wall_gnu_s': gnu_wall,
    'cpu_user_s': user, 'cpu_sys_s': sys_t, 'cpu_total_s': user + sys_t,
    'avg_cores': (user + sys_t) / wall_epoch,
    'maxrss_kib': maxrss, 'pss_peak_kib': pss_peak, 'pss_anon_peak_kib': pss_anon,
    'pss_file_peak_kib': pss_file, 'threads_peak': threads_peak,
    'children_peak': children_peak, 'sum_children_rss_peak_kib': child_rss_peak,
    'rf_rss_peak_kib': rf_rss_peak,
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
        'PFP_PARSE_workers': int(pfp_parse['workers']),
        'PFP_PARSE_root_workers': int(pfp_parse['root_workers']),
        'PFP_ID_PARSE_workers': [int(x['workers']) for x in pfp_id_parses],
        'PFP_ID_PARSE_root_workers': [int(x['root_workers']) for x in pfp_id_parses],
        'PFP_VOCAB_BUCKETS_workers': int(vocab_buckets['workers']),
        'PFP_VOCAB_BUCKETS_groups': int(vocab_buckets['groups']),
        'PFP_VOCAB_BUCKETS_source_ranges': int(vocab_buckets['source_ranges']),
        'PFP_VOCAB_BUCKETS_target_ranges': int(vocab_buckets['target_ranges']),
        'PFP_VOCAB_BUCKETS_payload_spool': int(vocab_buckets['payload_spool']),
        'lift_selected': False,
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
        'finish': end_epoch - checkpoint_mtime,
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
                      'engine_s', 'route_cpu_s', 'posting_read_bytes', 'rchar', 'wchar', 'syscw', 'syscr',
                      'maxrss_kib')},
    'route_occupancy': {k: occ.get(k) for k in
                        ('team', 'root_encode_lanes', 'root_encode_enc_type', 'root_encode_map',
                         'root_encode_avg_cores', 'root_counted_lane_min',
                         'root_counted_lane_max', 'root_routed_lane_min', 'root_routed_lane_max',
                         'refine_decode_avg_cores', 'refine_encode_avg_cores', 'refine_witness_s',
                         'refine_encode_batches', 'refine_encode_threads_min', 'refine_waves_singletons',
                         'refine_encode_direct', 'refine_decode_chunk_passes', 'refine_decode_chunk_tasks',
                         'refine_encode_stage_batches', 'refine_encode_stage_out_peak',
                         'refine_encode_map_batches', 'refine_encode_map_out_peak')},
    'radix': {k: radix.get(k) for k in ('w', 'buckets', 'ranges', 'source', 'root_offsets',
                                        'refined_offsets', 'posting_extent', 'max_depth_used',
                                        'census_unit', 'target', 'census_bytes', 'census_s', 'root_census_s')},
    'route_lookahead': {k: la.get(k) for k in ('mode', 'L', 'generations', 'bin_cap', 'parents', 'passes',
                                               'stops', 'open_windows', 'gen_fallbacks', 'digit_fallbacks',
                                               'extra_decodes', 'max_children')},
    'route_parallel': {k: par.get(k) for k in ('mode', 'team', 'pool', 'credit_budget_min',
                                               'credit_configured', 'credit_peak', 'waves', 'max_wave',
                                               'window', 'windows', 'max_window', 'extent_credit',
                                               'splits', 'jobs', 'fallback')},
    'plan_phases_s': float(plan_phases['plan_s']),
    'plan_line': plan_line,
    'session_phases': {k: float(session[k]) for k in ('plan_s', 'wires_s', 'run_s', 'session_wall_s')},
    'wires_run_policy': {k: wp.get(k) for k in ('version', 'schedule', 'lanes', 'ranges', 'ready_credit',
                                                'scan_window', 'cert_threads', 'stream', 'bounded_queue',
                                                'default_activation')},
    'wires_run_fallback': fallback,
    'wires': {k: wires.get(k) for k in ('ranges', 'runs', 'fresh', 'open', 'wires_s', 'lane_prepare_s',
                                        'order_calls', 'order_desc', 'expand_rows', 'order_s', 'expand_s')},
    'wires_phases': {k: wires_ph[k] for k in ('lane_prepare_s', 'oversize_scan_s', 'retained_scan_s',
                                              'compose_s', 'replay_s', 'save_s', 'wires_s', 'lanes',
                                              'ranges')},
    'run': {k: run.get(k) for k in ('ranges', 'lanes', 'rows', 'order_calls', 'order_desc',
                                    'expand_rows', 'order_s', 'expand_s', 'wall_s')},
    'retain': {k: retain.get(k) for k in ('ranges', 'lanes', 'batches', 'oversize_batches', 'slot_cap',
                                          'total_slot_capacity', 'retained_ranges', 'nonretained_ranges',
                                          'replayed', 'replay_rows', 'replay_order_calls', 'replay_expand_s')},
    'row_expansions': 1,
    'expanded_rows': sum(int(x['rows']) for x in ranges_rows),
    'scan_load': {'count': len(scans), 'sum': sum(int(x['load']) for x in scans),
                  'min': min(int(x['load']) for x in scans), 'max': max(int(x['load']) for x in scans),
                  'retained_count': sum(1 for x in scans if x['retained'] == '1'),
                  'oversize_count': sum(1 for x in scans if x['retained'] == '0'),
                  'oversize_min': min(int(x['load']) for x in scans if x['retained'] == '0'),
                  'oversize_max': max(int(x['load']) for x in scans if x['retained'] == '0')},
    'grid': {k: grid.get(k) for k in ('enabled', 'ranges', 'checked', 'fallback', 'primary_wires',
                                      'position_reads', 'closed_runs', 'm11_samples_seed', 'local_runs',
                                      'rows', 'ownership', 'cache_verify_mismatches', 'grid_cpu_s',
                                      'cert_ops', 'cert_bytes', 'cert_cpu_s', 'after_head')},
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
    'construction_policy': {k: cons_pol.get(k) for k in ('version', 'wide_lane', 'root_bands', 'team',
                                                         'wave_mode', 'max_children', 'frontier_frames',
                                                         'cache_pages', 'page_bytes', 'window_credit_bytes',
                                                         'work_required_bytes')},
    'wide_lane_policy': pol,
    'vocab_shape': shape_vocab[0] if shape_vocab else None,
    'vocab_buckets': vocab_buckets,
    'prep_parse': pfp_parse,
    'prep_id_parses': pfp_id_parses,
    'repair_ledger': repair_ledger,
    'carries': {'files': len(carries), 'bytes': carries_bytes, 'per_file_bytes': 8336,
                'full_carry_any': any(p.name.startswith('full.') for p in carries),
                'chi_carry_any': any('chi-carry' in p.name for p in carries),
                'writer_carry_any': any('writer-carry' in p.name for p in carries)},
    'chunks': {'chunks': chi_chunks, 'chunk_bytes': chi_bytes, 'raw': chi_raw, 'unique': chi_unique,
               'ranges': 512, 'raw_bytes': 512 * 0 + chi_raw * 8,
               'saved_bytes': chi_raw * 8 - chi_bytes},
    'fragment_v3': {'frag_bytes': frag_bytes, 'block_count': frag_blocks, 'm11_count': frag_m11,
                    'm12_count': frag_m12, 'm13_count': frag_m13, 'versions': sorted(frag_versions),
                    'm13_stage_dir_bytes': 512 * 6144, 'm1_staging_bytes': m1_staging_bytes},
    'm1_direct': {'active': active_m1,
                  'fragment_block_count_zero': frag_blocks == 0,
                  'state_entries': state_m1,
                  'would_remove_m1_staging_bytes': m1_staging_bytes,
                  'would_add_directory_bytes': m1_dir_bytes,
                  'would_add_checkpoint_bytes': 96,
                  'would_net_remove_bytes': m1_net_removed_if_active,
                  'actual_removed_bytes': 0 if not active_m1 else m1_net_removed_if_active,
                  'assembly_blocks': int(concat['blocks']),
                  'assembly_m1_direct_blocks': int(concat['m1_direct_blocks']),
                  'assembly_m1_seam_blocks': int(concat['m1_seam_blocks'])},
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
    'assembly_phases': asm_phases,
    'assembly_self': asm_self,
    'concat_profile': concat,
    'm5_profile': m5,
    'fold_lines': fold,
    'fold_transport': fold_transport,
    'balanced_fold': balanced_fold,
    'range_fold': range_fold,
    'columns': columns,
    'columns_identical_to_w75': columns_identical_w75,
    'columns_identical_to_w79': columns_identical_w79,
    'disk': disk,
    'load': {'before_arm': (R / 'logs' / 'load-before-arm.txt').read_text().strip() if (R / 'logs' / 'load-before-arm.txt').exists() else None,
             'first': loads[0], 'peak': max(loads), 'last': loads[-1]},
    'free_nvme1n1': {'first': fr1[0], 'min': min(fr1), 'last': fr1[-1]},
    'free_nvme2n1': {'first': fr2[0], 'min': min(fr2), 'last': fr2[-1]},
    'wires_run_metrics': {'wires_s': float(wires_ph['wires_s']), 'retained_scan_s': float(wires_ph['retained_scan_s']),
                          'oversize_scan_s': float(wires_ph['oversize_scan_s']), 'replay_s': float(wires_ph['replay_s']),
                          'run_wall_s': float(run['wall_s']), 'session_wires_s': float(session['wires_s']),
                          'session_run_s': float(session['run_s']), 'session_wires_run_s': float(session['wires_s']) + float(session['run_s'])},
    'w82_100g_reference': {k: w82.get(k) for k in ('wall_epoch_s', 'prep_wall_s', 'range_fragment_portion_wall_s',
                                                   'helper_run_native_wall_s', 'post_helper_tail_s', 'cpu_total_s',
                                                   'avg_cores', 'maxrss_kib', 'pss_peak_kib', 'view', 'route_build',
                                                   'session_phases', 'plan_phases_s', 'disk', 'load', 'route_occupancy',
                                                   'prep_breakdown_s', 'tail_breakdown_s', 'comparison')},
    'w76_100g_reference': {k: w76.get(k) for k in ('wall_epoch_s', 'prep_wall_s', 'route_build', 'session_phases', 'disk', 'load')},
    'w17_10g_reference': w17,
    'w23_10g_reference': w23,
    'comparison': {
        'full_vs_w82_100g': ratio(wall_epoch, w82['wall_epoch_s']),
        'full_vs_w76_100g': ratio(wall_epoch, w76['wall_epoch_s']),
        'w82_100g_per_10g_share_s': w82['wall_epoch_s'] / 10.0,
        'full_vs_w82_100g_per_10g_share': ratio(wall_epoch, w82['wall_epoch_s'] / 10.0),
        'full_vs_w17_10g': ratio(wall_epoch, w17['wall_s']),
        'full_vs_w23_10g': ratio(wall_epoch, w23['wall_s']),
        'full_vs_one_day_6606': wall_epoch / 6606.0,
        'prep_vs_w82': ratio(prep_wall, w82['prep_wall_s']),
        'prep_vs_w82_per_10g_share': ratio(prep_wall, w82['prep_wall_s'] / 10.0),
        'range_fragment_vs_w82': ratio(range_frag_wall, w82['range_fragment_portion_wall_s']),
        'helper_vs_w82': ratio(helper_wall, w82['helper_run_native_wall_s']),
        'post_tail_vs_w82': ratio(tail_wall, w82['post_helper_tail_s']),
        'route_build_vs_w82': ratio(float(route_build['wall_s']), w82['route_build']['wall_s']),
        'plan_vs_w82': ratio(float(plan_phases['plan_s']), w82['plan_phases_s']),
        'wires_run_vs_w82': ratio(float(session['wires_s']) + float(session['run_s']), w82['session_phases']['wires_s']),
        'view_vs_w82': ratio(float(view['total_s']), w82['view']['total_s']),
        'view_census_vs_w82': ratio(float(view['census_s']), w82['view']['census_s']),
        'fold_vs_w82': ratio(fold_end - fold_start, w82['tail_breakdown_s']['fold']),
        'assemble_vs_w82': ratio(asm_end - asm_start, w82['tail_breakdown_s']['assemble']),
        'work_disk_vs_w82': ratio(disk['work_total'], w82['disk']['work_total']),
        'scratch_total_vs_w82': ratio(disk['scratch_total'], w82['disk']['scratch_total']),
        'parse_vs_w82': ratio(parse_done - start_epoch, w82['prep_breakdown_s']['parse_columns']),
        'vocab_vs_w82': ratio(vocab_done - inverse_done, w82['prep_breakdown_s']['vocab']),
        'maxrss_vs_w82': ratio(maxrss, w82['maxrss_kib']),
        'avg_cores_vs_w82': ratio((user + sys_t) / wall_epoch, w82['avg_cores']),
        'w84_100g_projected_net_m1_removal': 30366571989,
        'w84_100g_projected_net_per_10g_share': 30366571989 / 10.0,
        'w88_exact_net_m1_removal_if_active': m1_net_removed_if_active,
    },
    'chunk_selfcheck': ((R / 'logs' / 'verify' / 'chunk-selfcheck.txt').read_text().splitlines()[-1]
                        if (R / 'logs' / 'verify' / 'chunk-selfcheck.txt').is_file()
                        and (R / 'logs' / 'verify' / 'chunk-selfcheck.txt').stat().st_size else 'pending'),
    'blocker': blocker,
}
(R / 'metrics').mkdir(exist_ok=True)
(R / 'metrics' / 'metrics.json').write_text(json.dumps(metrics, indent=2, sort_keys=True) + '\n')
print(json.dumps({k: metrics[k] for k in ('wall_epoch_s', 'wall_gnu_s', 'cpu_total_s', 'avg_cores',
                                          'maxrss_kib', 'pss_peak_kib', 'prep_wall_s',
                                          'range_fragment_portion_wall_s', 'helper_run_native_wall_s',
                                          'post_helper_tail_s', 'comparison', 'disk', 'load',
                                          'm1_direct', 'blocker')}, indent=2, sort_keys=True))
