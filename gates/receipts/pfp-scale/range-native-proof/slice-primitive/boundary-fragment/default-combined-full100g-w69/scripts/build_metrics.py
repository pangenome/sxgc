#!/usr/bin/env python3
"""W69: fresh ordinary-default full 100 GB exact gate on merged main 5ee3889a.

Collects identity, phase timings, resource usage, disk, W60/W62/W63/W64/W65/W68
evidence and honest comparisons vs W57 (15,773 s) and the W66 blocker.
"""
import csv, json, re, struct, subprocess
from datetime import datetime, timezone
from pathlib import Path

R = Path(__file__).resolve().parents[1]
W = Path('/mnt/nvme1n1/erikg/w69/100g-default')
D = W / 'scratch' / '.xsa-pfp-9664dd677c7f5b31'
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


def utc_epoch(s):
    return datetime.strptime(s.strip(), '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc).timestamp()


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
pss_peak = max([int(r['pss_kib']) for r in pss_rows] or [0])
pss_anon = max([int(r['pss_anon_kib']) for r in pss_rows] or [0])
pss_file = max([int(r['pss_file_kib']) for r in pss_rows] or [0])
threads_peak = max([int(r['threads']) for r in pss_rows] or [0])
children_peak = max([int(r['children']) for r in pss_rows] or [0])
child_rss_peak = max([int(r['sum_children_rss_kib']) for r in pss_rows] or [0])

route_build = single(stages, 'RANGE_FRAG_ROUTE_BUILD')
route_phases = single(stages, 'RANGE_FRAG_ROUTE_PHASES')
view = single(stages, 'PFP_VIEW_PHASES')
view_scratch = single(stages, 'PFP_VIEW_SCRATCH')
plan_phases = single(stages, 'RANGE_FRAG_PLAN_PHASES')
session = single(stages, 'RANGE_FRAG_SESSION_PHASES')
helper_self = single(stages, 'RANGE_NATIVE_SELF')
asm_self = single(asm, 'RANGE_NATIVE_SELF')
overlap = single(stages, 'RANGE_FRAG_OVERLAP_PHASES')
overlap_base = single(stages, 'RANGE_FRAG_OVERLAP')
job_pipe = single(stages, 'RANGE_FRAG_JOB_PIPELINE')
job_bnd = single(stages, 'RANGE_FRAG_JOB_BOUNDARY')
wires = single(stages, 'RANGE_FRAG_WIRES')
wires_ph = single(stages, 'RANGE_FRAG_WIRES_PHASES')
run = single(stages, 'RANGE_FRAG_RUN')
grid = single(stages, 'ONE_EXPANSION_GRID')
cert = single(stages, 'PFP_WIRES_RUN_CERT')
pcap = single(stages, 'RANGE_NATIVE_PLAN_CAPACITY')
pool = single(stages, 'RANGE_NATIVE_POOL')
cons = single(stages, 'PFP_ROUTE_CONSTRUCTION phase=final')
occ = single(stages, 'PFP_ROUTE_OCCUPANCY')
radix = single(stages, 'PFP_RADIX')
la = single(stages, 'PFP_ROUTE_LOOKAHEAD')
par = single(stages, 'PFP_ROUTE_PARALLEL')
retain = single(stages, 'RANGE_FRAG_RETAIN')
wp = single(stages, 'PFP_WIRES_RUN_POLICY')
chi_merge = single(asm, 'XSA_CHI_CHUNK_MERGE')
chi_layout = single(asm, 'XSA_CHI_CHUNKS_LAYOUT')
pfp_parse = single(errors, 'PFP_PARSE')
pfp_id_parses = pref(errors, 'PFP_ID_PARSE')
lift_time = single(errors, 'PFP_LIFT_TIME')
lift = single(errors, 'PFP_LIFT')
vocab_buckets = single(errors, 'PFP_VOCAB_BUCKETS')
shape_lift = [x for x in pref(errors, 'XSA_SHAPE site=lift')]
shape_vocab = [x for x in pref(errors, 'XSA_SHAPE site=vocab')]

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
vocab_done = (D / 'columns' / 'vocab').stat().st_mtime


def du(p):
    return int(subprocess.check_output(['du', '-sb', str(p)]).split()[0])


def read_disk():
    out = {}
    for name in ('full', 'fragments', 'wires', 'carries', 'trailer', 'logs', 'state'):
        p = RF / name
        if p.exists():
            out[name] = du(p)
    out['work_total'] = du(RF)
    out['output'] = (W / 'out' / 'index').stat().st_size
    out['columns_total'] = du(D / 'columns')
    out['scratch_total'] = du(D)
    out['retained_work_plus_output'] = out['work_total'] + out['output']
    return out


disk = read_disk()

# chunk totals
chi_chunks = chi_bytes = chi_raw = chi_unique = 0
for g in range(512):
    p = RF / 'full' / f'range.{g}' / 'chi'
    h = open(p, 'rb').read(192)
    raw, uniq = struct.unpack_from('<QQ', h, 40)
    (ch,) = struct.unpack_from('<Q', h, 72)
    chi_raw += raw
    chi_unique += uniq
    chi_chunks += ch
    chi_bytes += p.stat().st_size

# fragment v2 census (W63): magic XSBFRG01, version 2, m11/m12 final-format counts
frag_bytes = 0
frag_m11 = frag_m12 = frag_m13 = frag_blocks = 0
frag_versions = set()
for g in range(512):
    p = RF / 'fragments' / f'frag.{g}'
    st = p.stat()
    frag_bytes += st.st_size
    h = open(p, 'rb').read(264)
    assert h[:8] == b'XSBFRG01', (g, h[:8])
    (ver,) = struct.unpack_from('<Q', h, 8)
    frag_versions.add(ver)
    blockc, m11c, m12c, m13c = struct.unpack_from('<QQQQ', h, 208)
    frag_blocks += blockc
    frag_m11 += m11c
    frag_m12 += m12c
    frag_m13 += m13c

# compact column headers (W60)
def col_header(rel):
    p = D / 'columns' / rel
    h = open(p, 'rb').read(64)
    return {
        'path': f'columns/{rel}', 'bytes': p.stat().st_size,
        'magic': h[:8].decode('latin1'),
        'sha256': subprocess.check_output(['sha256sum', str(p)]).split()[0].decode(),
        'header_u64': list(struct.unpack_from('<QQQQQQQ', h, 8)),
    }


columns = {
    'parse.u64': col_header('parse.u64'),
    'typemeta': col_header('typemeta'),
    'inverse': col_header('inverse'),
    'histogram': col_header('histogram'),
    'vocab': col_header('vocab'),
}

# W57 reference numbers (from W57 receipt README)
w57 = {
    'full_wall_s': 15773.0,
    'prep_wall_s': 3957.72,
    'parse_columns_s': 1108.18,
    'id_lift_inverse_s': 1498.54,
    'vocab_s': 986.23,
    'post_vocab_finalize_s': 364.77,
    'range_fragment_s': 11815.28,
    'helper_run_native_s': 10456.826,
    'view_s': 198.971,
    'route_build_s': 2762.964,
    'route_view_s': 203.595,
    'route_route_s': 2558.188,
    'plan_s': 40.785,
    'wires_run_s': 7616.153,
    'overlap_stream_s': 7536.243,
    'fold_s': 321.72,
    'assemble_s': 853.31,
    'hash_s': 51.57,
    'post_helper_tail_s': 1358.45,
    'cpu_total_s': 1589287.89,
    'avg_cores': 100.76,
    'maxrss_kib': 458183784,
    'pss_peak_kib': 458146908,
    'work_total': 114312879793,
    'columns_total': 218370548689,
    'scratch_total': 401830282422,
    'fragments_bytes': 66806580693,
    'parse_u64_bytes': 25450675904,
    'phrases_ref_bytes': 49501774200,
    'inverse_bytes': 25450675904,
    'typemeta_bytes': None,
}
w66 = {
    'arm_wall_s': 5111,
    'parse_columns_s': 1134,
    'lift_s': 3850,
    'lift_waves_completed': 0,
    'lift_wchar': 499219864924,
    'lift_write_bytes': 845403656192,
    'output': None,
}

metrics = {
    'run': 'W69 default full 100 GB exact gate (ordinary default xsa build)',
    'identity': json.loads((R / 'identity' / 'version.json').read_text()),
    'pin': '312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542',
    'size': 69146841904,
    'rc': int((L / 'arm-rc.txt').read_text().strip()),
    'cmp_rc': int((R / 'logs' / 'verify' / 'cmp-rc.txt').read_text().split('=')[1].strip()),
    'start_utc': start_utc, 'end_utc': end_utc,
    'wall_epoch_s': wall_epoch, 'wall_gnu_s': gnu_wall,
    'cpu_user_s': user, 'cpu_sys_s': sys_t, 'cpu_total_s': user + sys_t,
    'avg_cores': (user + sys_t) / wall_epoch,
    'maxrss_kib': maxrss, 'pss_peak_kib': pss_peak, 'pss_anon_peak_kib': pss_anon,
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
        'PFP_PARSE_phase_sum': sum(float(pfp_parse[k]) for k in
                                   ('scan_s', 'root_s', 'radix_s', 'gather_s', 'name_s')),
        'PFP_ID_PARSE_phase_sums': [sum(float(x[k]) for k in
                                       ('scan_s', 'root_s', 'radix_s', 'gather_s', 'name_s'))
                                    for x in pfp_id_parses],
        'PFP_LIFT_TIME': {k: float(lift_time[k]) for k in
                          ('view', 'count', 'plan', 'route', 'sort', 'expand', 'finish', 'total')},
        'PFP_LIFT_time_workers': int(lift_time['workers']),
        'PFP_LIFT_time_waves': int(lift_time['waves']),
        'PFP_PARSE_workers': int(pfp_parse['workers']),
        'PFP_ID_PARSE_workers': [int(x['workers']) for x in pfp_id_parses],
        'PFP_VOCAB_BUCKETS_workers': int(vocab_buckets['workers']),
        'PFP_VOCAB_BUCKETS_groups': int(vocab_buckets['groups']),
        'PFP_VOCAB_BUCKETS_source_ranges': int(vocab_buckets['source_ranges']),
        'PFP_VOCAB_BUCKETS_target_ranges': int(vocab_buckets['target_ranges']),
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
                      'refine_decode_s', 'refine_encode_s', 'refine_parents', 'refine_steps',
                      'refine_splits', 'refined_offsets', 'root_offsets', 'final_bands', 'max_depth',
                      'posting_extent', 'posting_peak')},
    'route_occupancy': {k: occ.get(k) for k in
                        ('team', 'root_encode_lanes', 'root_encode_avg_cores', 'refine_decode_avg_cores',
                         'refine_encode_avg_cores', 'refine_witness_s', 'refine_encode_batches',
                         'refine_encode_threads_min', 'refine_waves_singletons', 'refine_encode_direct',
                         'refine_decode_chunk_passes', 'refine_decode_chunk_tasks',
                         'refine_encode_stage_batches', 'refine_encode_stage_out_peak')},
    'radix': {k: radix.get(k) for k in ('w', 'buckets', 'ranges', 'source', 'root_offsets',
                                        'refined_offsets', 'posting_extent', 'max_depth_used',
                                        'census_unit', 'target', 'census_bytes', 'census_s')},
    'route_lookahead': {k: la.get(k) for k in ('mode', 'L', 'generations', 'bin_cap', 'parents', 'passes',
                                               'stops', 'open_windows', 'gen_fallbacks', 'digit_fallbacks',
                                               'extra_decodes', 'max_children')},
    'route_parallel': {k: par.get(k) for k in ('mode', 'team', 'pool', 'credit_budget_min',
                                               'credit_configured', 'credit_peak', 'waves', 'max_wave',
                                               'window', 'windows', 'max_window', 'extent_credit',
                                               'splits', 'jobs', 'fallback')},
    'plan_phases_s': float(plan_phases['plan_s']),
    'session_phases': {k: float(session[k]) for k in ('plan_s', 'wires_s', 'run_s', 'session_wall_s')},
    'job_pipeline': {k: job_pipe.get(k) for k in
                     ('jobs', 'ranges', 'order_calls', 'order_desc', 'expand_rows', 'rows', 'tiles',
                      'order_s', 'grid_s', 'tile_plan_s', 'expand_s', 'sink_s', 'scan_wall_sum',
                      'emit_wall_sum', 'pool_cap', 'peak_retained_slots', 'boundary_probes',
                      'boundary_desc', 'phase_jobs', 'phase_m11')},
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
                                      'cert_ops', 'cert_bytes', 'cert_cpu_s', 'after_head', 'order_cached')},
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
    'lift_shape': shape_lift[0] if shape_lift else None,
    'vocab_shape': shape_vocab[0] if shape_vocab else None,
    'vocab_buckets': vocab_buckets,
    'prep_parse': pfp_parse,
    'prep_id_parses': pfp_id_parses,
    'chunks': {'chunks': chi_chunks, 'chunk_bytes': chi_bytes, 'raw': chi_raw, 'unique': chi_unique},
    'fragment_v2': {'frag_bytes': frag_bytes, 'block_count': frag_blocks, 'm11_count': frag_m11, 'm12_count': frag_m12,
                    'm13_count': frag_m13, 'versions': sorted(frag_versions)},
    'fanin': {k: chi_merge.get(k) for k in ('fragments', 'chunks', 'ranges', 'windows', 'max_active',
                                            'max_block_bytes', 'cursor_buffer_credit_bytes', 'budget_bytes',
                                            'reader_files', 'reader_fds', 'fd_cache_max', 'fanin_limit',
                                            'max_tree_fanin', 'max_tree_depth')},
    'chi_layout': {k: chi_layout.get(k) for k in ('fragments', 'raw', 'fragment_unique_sum', 'chunks',
                                                  'chunk_bytes', 'raw_bytes', 'saved_bytes')},
    'fold_lines': fold,
    'columns': columns,
    'disk': disk,
    'load': {'first': loads[0], 'peak': max(loads), 'last': loads[-1]},
    'free_nvme1n1': {'first': fr1[0], 'min': min(fr1), 'last': fr1[-1]},
    'free_nvme2n1': {'first': fr2[0], 'min': min(fr2), 'last': fr2[-1]},
    'w57_reference': w57,
    'w66_blocker_reference': w66,
    'comparison': {
        'full_vs_w57': wall_epoch / w57['full_wall_s'],
        'full_delta_vs_w57_s': wall_epoch - w57['full_wall_s'],
        'full_vs_one_day_6606': wall_epoch / 6606.0,
        'prep_vs_w57': prep_wall / w57['prep_wall_s'],
        'prep_delta_vs_w57_s': prep_wall - w57['prep_wall_s'],
        'prep_vs_one_day_6606': prep_wall / 6606.0,
        'range_fragment_vs_w57': range_frag_wall / w57['range_fragment_s'],
        'range_fragment_delta_vs_w57_s': range_frag_wall - w57['range_fragment_s'],
        'range_fragment_vs_one_day_6606': range_frag_wall / 6606.0,
        'route_build_vs_w57': float(route_build['wall_s']) / w57['route_build_s'],
        'wires_run_vs_w57': session['wires_s'] and (float(session['wires_s']) / w57['wires_run_s']),
        'post_tail_vs_w57': tail_wall / w57['post_helper_tail_s'],
        'fold_vs_w57': (fold_end - fold_start) / w57['fold_s'],
        'assemble_vs_w57': (asm_end - asm_start) / w57['assemble_s'],
        'prep_vs_w66_abort_arm': prep_wall / w66['arm_wall_s'],
        'lift_completed_vs_w66_aborted': 'completed waves=3 vs W66 0 waves at 3,850 s',
        'output_vs_w66': 'exact 69,146,841,904 B vs W66 no output',
    },
    'chunk_selfcheck': ((R / 'logs' / 'verify' / 'chunk-selfcheck.txt').read_text().splitlines()[-1]
                        if (R / 'logs' / 'verify' / 'chunk-selfcheck.txt').is_file()
                        and (R / 'logs' / 'verify' / 'chunk-selfcheck.txt').stat().st_size else 'pending'),
}
(R / 'metrics').mkdir(exist_ok=True)
(R / 'metrics' / 'metrics.json').write_text(json.dumps(metrics, indent=2, sort_keys=True) + '\n')
print(json.dumps({k: metrics[k] for k in ('wall_epoch_s', 'wall_gnu_s', 'cpu_total_s', 'avg_cores',
                                          'maxrss_kib', 'pss_peak_kib', 'prep_wall_s',
                                          'range_fragment_portion_wall_s', 'helper_run_native_wall_s',
                                          'post_helper_tail_s', 'comparison', 'disk', 'load',
                                          'free_nvme1n1')}, indent=2, sort_keys=True))
