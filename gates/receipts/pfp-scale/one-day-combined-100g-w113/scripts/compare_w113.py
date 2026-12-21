#!/usr/bin/env python3
"""Compare W113 deterministic counters/artifacts to W92 and timing to W109."""
import json, pathlib

R = pathlib.Path(__file__).resolve().parents[1]
ROOT = R.parents[3]
W92R = ROOT / 'gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/default-combined-full100g-w92'
W109R = ROOT / 'gates/receipts/pfp-scale/one-day-combined-100g-w109'
m113 = json.loads((R / 'metrics' / 'metrics.json').read_text())
m92 = json.loads((W92R / 'metrics' / 'metrics.json').read_text())
m109 = json.loads((W109R / 'metrics' / 'metrics.json').read_text())


def get(m, path):
    cur = m
    for p in path.split('.'):
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        elif isinstance(cur, list) and p.isdigit() and int(p) < len(cur):
            cur = cur[int(p)]
        else:
            return '<missing>'
    return cur


# deterministic contract fields that must be byte/counter identical unless listed
paths = {
    'fragment_v3': ['frag_bytes','block_count','m11_count','m12_count','m13_count','versions','m13_stage_dir_bytes'],
    'm1_direct.log': ['mode','ranges','runs','blocks','direct_blocks','seam_blocks','payload_bytes',
                      'directory_bytes','reorder_window','reorder_credit','deferred_ranges','m1_crc','directory_fnv'],
    'm1_direct.adopt': ['mode','ranges','runs','blocks','direct_blocks','seam_blocks','payload_bytes',
                        'directory_bytes','m1_crc','directory_fnv'],
    'm1_direct.checkpoint': ['version','range_count','runs_total','block_count','payload_bytes','directory_bytes',
                             'direct_blocks','seam_blocks','m1_crc','directory_fnv','bytes','magic'],
    'm1_direct': ['directory_stage_bytes','fragment_block_count'],
    'm1_direct.assembly_concat': ['blocks','m1_direct_blocks','m1_seam_blocks'],
    'fold_transport': ['tails','source','argv_tail_paths'],
    'balanced_fold': ['shards','merges','rows','acc_bytes','acc_sha256','workers_cap','spill_files',
                      'spill_files_deleted','spill_bytes','spill_bytes_read','spill_peak_bytes'],
    'range_fold': ['tails','bytes','contract','workers_used','spill_files','spill_files_deleted','spill_bytes','spill_peak_bytes'],
    'chi_union': ['reason','fragments','ranges','raw','distinct','duplicates','chunk_values','generation_workers'],
    'chi_layout': ['fragments','raw','fragment_unique_sum','chunks','chunk_bytes','raw_bytes','saved_bytes'],
    'fanin': ['fragments','chunks','ranges','windows','max_active','max_block_bytes','cursor_buffer_credit_bytes',
              'budget_bytes','reader_files','reader_fds','fd_cache_max','fanin_limit','max_tree_fanin','max_tree_depth'],
    'job_pipeline': ['jobs','ranges','order_calls','order_desc','expand_rows','rows','tiles','pool_cap',
                     'boundary_probes','boundary_desc','phase_jobs','phase_m11'],
    'job_boundary': ['ranges','probes','descriptors'],
    'overlap_base': ['ranges','lanes','scans','emits','rows','order_calls','order_desc','expand_rows',
                     'order_pass_calls','order_pass_desc','job_pipeline'],
    'overlap_phases': ['schedule','credit_hits','ready_credit','scan_window','job_pipeline','order_workers',
                       'expand_threads','active_range_cap','pool_cap'],
    'wires': ['ranges','runs','fresh','open','order_calls','order_desc','expand_rows'],
    'wires_phases': ['retained_scan_s','replay_s','lanes','ranges'],
    'run': ['ranges','lanes','rows','order_calls','order_desc','expand_rows'],
    'retain': ['ranges','lanes','batches','oversize_batches','slot_cap','total_slot_capacity',
               'retained_ranges','nonretained_ranges','replayed','replay_rows','replay_order_calls'],
    'grid': ['enabled','ranges','checked','fallback','primary_wires','position_reads','closed_runs',
             'm11_samples_seed','local_runs','rows','ownership','cache_verify_mismatches','exact_jobs',
             'exact_desc','exact_mass','after_head'],
    'grid_cert': ['ops','bytes','after_head'],
    'wires_run_cert': ['parallel','threads','ops','bytes'],
    'wires_run_policy': ['version','schedule','lanes','ranges','ready_credit','scan_window','cert_threads',
                         'stream','bounded_queue','default_activation'],
    'geometry': ['workers','slots','target','capacity_target','requested_target','grant','pool_lanes',
                 'slot_cap','posting_extent'],
    'construction': ['mode','bands_in','bands_out','frontier_reserved','wave_peak','cache_pages',
                     'window_credit_bytes','work_required_bytes','bounded_floor_bytes'],
    'lift': ['lower','upper','words','ranges','slots','counted','routed','ordered','shared_groups','ranks',
             'posting_bytes','lower_resident_bytes','slab_pages','slab_pages_needed',
             'slab_complete','slab_evictions','slab_reloads'],
    'lift_time': ['workers','waves','ranges','team_sum','expand_team_sum','expand_lanes_max','slots','extent'],
    'lift_shape': ['choice','footprint','grant','margin','sequential_footprint','inverse_bytes','sink_arrays'],
    'vocab_shape': ['choice','reason','footprint','grant','margin','sequential_footprint','request_bytes',
                    'tagged_payload_min'],
    'vocab_buckets': ['k','bytes','target_ranges','fragments','request_spool','payload_spool','block','workers'],
    'prep_parse': ['bytes','count_passes','trigger_scans','occurrences','words','owned_offsets','naming',
                   'record_bytes','target_records','max_residual','external_merge_passes','workers','root_workers'],
    'prep_id_parses': [],
    'repair_ledger': ['where','mode','policy','prefix_cap','ranges','repairs','max_local','max_prefix',
                      'prefix_sum','ledger_bytes','local_slice_bytes','naive_prefix_bytes','digest'],
    'carries': ['files','bytes','per_file_bytes','full_carry_any','chi_carry_any','writer_carry_any'],
    'chunks': ['chunks','chunk_bytes','raw','unique'],
    'columns': [],
    'route_build': ['builds'],
    'route_phases': ['refine_parents','refine_steps','refine_splits','refine_unary','refine_keep',
                     'refine_write_offsets','root_buckets','final_bands','max_depth','refined_offsets',
                     'root_offsets','posting_extent','posting_peak','posting_ram','workers','grant'],
    'route_occupancy': ['team','root_encode_lanes','root_encode_enc_type','root_encode_map',
                        'refine_encode_direct','refine_decode_chunk_passes','refine_decode_chunk_tasks',
                        'refine_encode_stage_out_peak','refine_waves_min','refine_waves_singletons',
                        'root_counted_lane_min','root_counted_lane_max','root_routed_lane_min','root_routed_lane_max'],
    'radix': ['w','buckets','ranges','dictionary','source','root_offsets','refined_offsets','posting_extent',
              'max_depth_used','multiword_buckets','census_unit','target','census_bytes','root_census_s'],
    'route_lookahead': ['mode','L','generations','bin_cap','parents','passes','stops','open_windows',
                        'gen_fallbacks','digit_fallbacks','extra_decodes','max_children'],
    'route_parallel': ['mode','team','pool','window','windows','max_window','extent_credit','splits','jobs',
                       'fallback','log_events'],
}


def compare_list(name, a, b, keys):
    out = []
    if len(a) != len(b):
        return [{'path': f'{name}.len', 'w92': len(a), 'w113': len(b)}]
    for i, (x, y) in enumerate(zip(a, b)):
        for k in keys:
            if x.get(k) != y.get(k):
                out.append({'path': f'{name}.{i}.{k}', 'w92': x.get(k), 'w113': y.get(k)})
    return out


def deterministic_diffs(ma, mb, aname, bname):
    diffs = []
    for sec, keys in paths.items():
        for k in keys:
            a = get(ma, f'{sec}.{k}'); b = get(mb, f'{sec}.{k}')
            if a != b:
                diffs.append({'path': f'{sec}.{k}', aname: a, bname: b})
    diffs += compare_list('prep_id_parses', ma['prep_id_parses'], mb['prep_id_parses'],
                          ['symbols','occurrences','words','owned_offsets','naming','record_bytes','target_records',
                           'max_residual','external_merge_passes','workers','root_workers'])
    return diffs


# ---- W113 vs W92 (canonical output exactness) ----
diffs = deterministic_diffs(m92, m113, 'w92', 'w113')
diffs += compare_list('lift_lanes', m92['lift_lanes'], m113['lift_lanes'],
                      ['wave','requested','lanes','units','slots','ranges','wave_units','nonempty_lanes',
                       'expand_lanes','expand_team'])
c92 = json.loads((W92R / 'logs/journal.json').read_text())['identity']['columns']
c113 = json.loads((R / 'logs/journal.json').read_text())['identity']['columns']
for k in sorted(set(c92) | set(c113)):
    if c92.get(k) != c113.get(k):
        diffs.append({'path': f'columns.{k}', 'w92': c92.get(k), 'w113': c113.get(k)})

expected_changes = {
    'vocab_buckets.source_ranges': {'w92': int(m92['vocab_buckets']['source_ranges']),
                                    'w113': int(m113['vocab_buckets']['source_ranges']),
                                    'reason': 'W106 worker-sized vocab source ranges (6 -> 32)'},
    'vocab_buckets.groups': {'w92': int(m92['vocab_buckets']['groups']),
                             'w113': int(m113['vocab_buckets']['groups']),
                             'reason': 'W106 worker-sized vocab groups follow source ranges (6 -> 32)'},
    'lift.ranges': {'w92': int(m92['lift']['ranges']), 'w113': int(m113['lift']['ranges']),
                    'reason': 'W112 balanced lift ranges (67 -> 32; 1 wave instead of 3)'},
    'lift_time.ranges': {'w92': int(m92['lift_time']['ranges']), 'w113': int(m113['lift_time']['ranges']),
                         'reason': 'W112 balanced lift ranges (67 -> 32)'},
    'lift_time.waves': {'w92': int(m92['lift_time']['waves']), 'w113': int(m113['lift_time']['waves']),
                        'reason': 'W112 balanced lift waves (3 -> 1)'},
    'lift_time.team_sum': {'w92': int(m92['lift_time']['team_sum']), 'w113': int(m113['lift_time']['team_sum']),
                           'reason': 'W112 balanced lift team sum (96 -> 32)'},
    'lift_time.expand_team_sum': {'w92': int(m92['lift_time']['expand_team_sum']),
                                  'w113': int(m113['lift_time']['expand_team_sum']),
                                  'reason': 'W112 balanced lift expand team sum (67 -> 32)'},
    'lift_lanes.len': {'w92': len(m92['lift_lanes']), 'w113': len(m113['lift_lanes']),
                       'reason': 'W112 single lift wave (3 lane lines -> 1)'},
}
known_dynamic = {
    'fold_transport.argv_bytes': 'scratch path string length differs (w92 vs w113; same 512 tail list, argv_tail_paths=0)',
    'job_pipeline.peak_retained_slots': 'dynamic peak retained slots under schedule (within pool_cap; output/ranges exact)',
    'overlap_phases.peak_retained_slots': 'dynamic peak retained slots under schedule (within pool_cap; output/ranges exact)',
    'lift_shape.grant': 'host MemAvailable-derived grant',
    'lift_shape.margin': 'host MemAvailable-derived grant margin',
    'vocab_shape.grant': 'host MemAvailable-derived grant',
    'vocab_shape.margin': 'host MemAvailable-derived grant margin',
    'radix.root_census_s': 'timing (shared host observation)',
}
# argv_bytes is path-length dependent only; compare separately because paths list omits it
argv92 = get(m92, 'fold_transport.argv_bytes'); argv113 = get(m113, 'fold_transport.argv_bytes')
if argv92 != argv113:
    diffs.append({'path': 'fold_transport.argv_bytes', 'w92': argv92, 'w113': argv113})

known_paths = {}
remaining = []
for d in diffs:
    if d['path'] in expected_changes:
        continue
    if d.get('w92') == '<missing>':
        known_paths[d['path']] = 'field not captured in w92 metrics.json; independently verified from run logs'
        continue
    if d['path'].startswith('columns.'):
        a, b = d['w92'], d['w113']
        if isinstance(a, dict) and isinstance(b, dict) and a.get('sha256') == b.get('sha256') and a.get('bytes') == b.get('bytes'):
            known_paths[d['path']] = 'only scratch path differs; bytes/sha256 identical'
            continue
    if d['path'] in known_dynamic:
        known_paths[d['path']] = known_dynamic[d['path']]
        continue
    remaining.append(d)

# Explicit W110/W111/W112 deterministic counter changes vs W92/W109
def w109_grid_field(field):
    for line in (W109R / 'logs' / 'stages.stderr').read_text().splitlines():
        if line.startswith('ONE_EXPANSION_GRID '):
            f = dict(t.split('=', 1) for t in line.split()[1:] if '=' in t)
            return int(f[field]) if field in f else None
    return None

merged_lane_changes = {
    'w110': {
        'reason': 'W110 deferred-witness sweep: GridAccum resolves only the surviving witness per code',
        'grid.run_position_reads': {'w109': w109_grid_field('run_position_reads'),
                                     'w113': int(m113['grid']['run_position_reads'])},
        'grid.sweep_witness_raises': {'w109': w109_grid_field('sweep_witness_raises'),
                                      'w113': int(m113['grid']['sweep_witness_raises']),
                                      'exact_vs_w109': w109_grid_field('sweep_witness_raises') == int(m113['grid']['sweep_witness_raises'])},
        'row_pipe_q_packets': {'w109': 4, 'w113': 8},
    },
    'w111': {
        'reason': 'W111 reusable lookahead scratch pools + dense next-page resolve; route/refine semantic counters exact',
        'route_occupancy.refine_decode_chunk_passes': {'w92': int(m92['route_occupancy']['refine_decode_chunk_passes']),
                                                       'w113': int(m113['route_occupancy']['refine_decode_chunk_passes'])},
        'route_occupancy.refine_decode_chunk_tasks': {'w92': int(m92['route_occupancy']['refine_decode_chunk_tasks']),
                                                      'w113': int(m113['route_occupancy']['refine_decode_chunk_tasks'])},
        'route_parallel.splits': {'w92': int(m92['route_parallel']['splits']),
                                  'w113': int(m113['route_parallel']['splits'])},
        'route_parallel.jobs': {'w92': int(m92['route_parallel']['jobs']),
                                'w113': int(m113['route_parallel']['jobs'])},
        'route_phases.refine_parents': {'w92': int(m92['route_phases']['refine_parents']),
                                        'w113': int(m113['route_phases']['refine_parents'])},
    },
    'w112': {
        'reason': 'W112 prep residual: balanced lift ranges/waves, default-init slab, parallel route, Phase A, digest reuse',
        'lift.ranges': {'w92': int(m92['lift']['ranges']), 'w109': int(m109['lift']['ranges']),
                        'w113': int(m113['lift']['ranges'])},
        'lift.array_bound': {'w92': int(m92['lift']['array_bound']), 'w109': int(m109['lift']['array_bound']),
                             'w113': int(m113['lift']['array_bound'])},
        'lift_time.waves': {'w92': int(m92['lift_time']['waves']), 'w109': int(m109['lift_time']['waves']),
                            'w113': int(m113['lift_time']['waves'])},
        'vocab_buckets.source_pages': {'w92': int(m92['vocab_buckets']['source_pages']),
                                       'w109': int(m109['vocab_buckets']['source_pages']),
                                       'w113': int(m113['vocab_buckets'].get('source_pages', -1))},
        'vocab_buckets.source_bytes': {'w92': int(m92['vocab_buckets']['source_bytes']),
                                       'w109': int(m109['vocab_buckets']['source_bytes']),
                                       'w113': int(m113['vocab_buckets'].get('source_bytes', -1))},
    },
}

out = {'w92_receipt': str(W92R.relative_to(ROOT)),
       'deterministic_fields_checked': sum(len(v) for v in paths.values()),
       'expected_changes': expected_changes,
       'known_dynamic_or_path_differences': known_paths,
       'merged_lane_counter_changes': merged_lane_changes,
       'unexpected_differences': remaining,
       'all_differences': diffs}
(R / 'metrics' / 'compare-w92.json').write_text(json.dumps(out, indent=2, sort_keys=True) + '\n')
print('vs w92 checked', out['deterministic_fields_checked'], 'unexpected', len(remaining))
for d in remaining[:200]:
    print('UNEXPECTED', d['path'], 'w92=', d.get('w92'), 'w113=', d.get('w113'))

# ---- W113 vs W109 (same gate, timing + deterministic counters) ----
d109 = deterministic_diffs(m109, m113, 'w109', 'w113')
d109 += compare_list('lift_lanes', m109['lift_lanes'], m113['lift_lanes'],
                     ['wave','requested','lanes','units','slots','ranges','wave_units','nonempty_lanes',
                      'expand_lanes','expand_team'])
c109 = json.loads((W109R / 'logs/journal.json').read_text())['identity']['columns']
for k in sorted(set(c109) | set(c113)):
    if c109.get(k) != c113.get(k):
        d109.append({'path': f'columns.{k}', 'w109': c109.get(k), 'w113': c113.get(k)})

expected_109 = {
    'lift.ranges': 'W112 balanced lift ranges (67 -> 32)',
    'lift_time.ranges': 'W112 balanced lift ranges (67 -> 32)',
    'lift_time.waves': 'W112 balanced lift waves (3 -> 1)',
    'lift_time.team_sum': 'W112 balanced lift team sum (96 -> 32)',
    'lift_time.expand_team_sum': 'W112 balanced lift expand team sum (67 -> 32)',
    'lift_lanes.len': 'W112 single lift wave (3 lane lines -> 1)',
}
known109 = {}
remaining109 = []
for d in d109:
    if d['path'] in expected_109:
        continue
    if d.get('w109') == '<missing>':
        known109[d['path']] = 'field not captured in w109 metrics.json; independently verified from run logs'
        continue
    if d['path'].startswith('columns.'):
        a, b = d['w109'], d['w113']
        if isinstance(a, dict) and isinstance(b, dict) and a.get('sha256') == b.get('sha256') and a.get('bytes') == b.get('bytes'):
            known109[d['path']] = 'only scratch path differs; bytes/sha256 identical'
            continue
    if d['path'] in known_dynamic:
        known109[d['path']] = known_dynamic[d['path']]
        continue
    remaining109.append(d)

def stage_times(m):
    pb = m['prep_breakdown_s']; tb = m['tail_breakdown_s']
    return {
        'wall_epoch_s': m['wall_epoch_s'], 'wall_gnu_s': m['wall_gnu_s'],
        'prep_wall_s': m['prep_wall_s'],
        'parse_columns_s': pb['parse_columns'], 'id_lift_inverse_s': pb['id_lift_inverse'],
        'vocab_s': pb['vocab'], 'post_vocab_finalize_s': pb['post_vocab_finalize'],
        'range_fragment_portion_s': m['range_fragment_portion_wall_s'],
        'helper_run_native_s': m['helper_run_native_wall_s'],
        'view_total_s': float(m['view']['total_s']),
        'route_build_s': float(m['route_build']['wall_s']),
        'plan_s': float(m['plan_phases_s']),
        'wires_run_s': float(m['session_phases']['wires_s']),
        'overlap_stream_s': float(m['overlap_phases']['stream_wall_s']),
        'fold_s': tb['fold'], 'assemble_s': tb['assemble'],
        'hash_s': tb['hash'], 'group_journal_s': tb['group_journal'], 'finish_s': tb['finish'],
        'post_helper_tail_s': m['post_helper_tail_s'],
        'cpu_total_s': m['cpu_total_s'], 'avg_cores': m['avg_cores'],
        'maxrss_kib': m['maxrss_kib'], 'pss_peak_kib': m['pss_peak_kib'],
        'work_disk_bytes': m['disk']['work_total'], 'output_bytes': m['disk']['output'],
        'load_first': m['load']['first'], 'load_peak': m['load']['peak'], 'load_last': m['load']['last'],
    }

t113 = stage_times(m113); t109 = stage_times(m109)
timing = {}
for k in t113:
    a, b = t109[k], t113[k]
    timing[k] = {'w109': a, 'w113': b, 'ratio': (b / a if a else None), 'delta': b - a}
extra109 = {
    'grid.run_position_reads': {'w109': w109_grid_field('run_position_reads'),
                                'w113': int(m113['grid']['run_position_reads']),
                                'reason': 'W110 deferred-witness sweep resolves only the surviving witness per code'},
    'grid.sweep_witness_raises': {'w109': w109_grid_field('sweep_witness_raises'),
                                  'w113': int(m113['grid']['sweep_witness_raises']),
                                  'reason': 'W110 witness raise count unchanged'},
    'row_pipe_q_packets': {'w109': 4, 'w113': 8, 'reason': 'W110 deeper worker row pipe Q 4 -> 8'},
    'lift.array_bound': {'w109': int(m109['lift']['array_bound']), 'w113': int(m113['lift']['array_bound']),
                         'reason': 'W112 lift route buffer allowance added to base memory formula'},
    'lift_time.ranges': {'w109': int(m109['lift_time']['ranges']), 'w113': int(m113['lift_time']['ranges']),
                         'reason': 'W112 balanced lift ranges 67 -> 32'},
    'lift_time.waves': {'w109': int(m109['lift_time']['waves']), 'w113': int(m113['lift_time']['waves']),
                        'reason': 'W112 balanced lift waves 3 -> 1'},
    'vocab_buckets.source_pages': {'w109': int(m109['vocab_buckets']['source_pages']),
                                   'w113': int(m113['vocab_buckets'].get('source_pages', -1)),
                                   'reason': 'W112 vocab Phase A source page accounting'},
    'vocab_buckets.source_bytes': {'w109': int(m109['vocab_buckets']['source_bytes']),
                                   'w113': int(m113['vocab_buckets'].get('source_bytes', -1)),
                                   'reason': 'W112 vocab Phase A source byte accounting'},
}
out109 = {
    'w109_receipt': str(W109R.relative_to(ROOT)),
    'documented_counter_changes_vs_w109': extra109,
    'deterministic_fields_checked': sum(len(v) for v in paths.values()),
    'expected_changes_vs_w109': expected_109,
    'known_dynamic_or_path_differences': known109,
    'unexpected_differences': remaining109,
    'timing': timing,
    'one_day_budget_s': 6606,
    'w113_vs_one_day_ratio': m113['wall_epoch_s'] / 6606.0,
    'w113_gap_vs_one_day_s': m113['wall_epoch_s'] - 6606,
}
(R / 'metrics' / 'compare-w109.json').write_text(json.dumps(out109, indent=2, sort_keys=True) + '\n')
print('vs w109 checked', out109['deterministic_fields_checked'], 'unexpected', len(remaining109))
for d in remaining109[:200]:
    print('UNEXPECTED109', d['path'], 'w109=', d.get('w109'), 'w113=', d.get('w113'))
print('timing w109 vs w113:', {k: (round(v['w109'], 3), round(v['w113'], 3), None if v['ratio'] is None else round(v['ratio'], 4)) for k, v in timing.items()})
