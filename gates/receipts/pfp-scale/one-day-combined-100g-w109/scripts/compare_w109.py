#!/usr/bin/env python3
"""Compare W109 deterministic counters/artifacts to W92, report exact changes."""
import json, pathlib

R = pathlib.Path(__file__).resolve().parents[1]
ROOT = R.parents[3]
W92R = ROOT / 'gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/default-combined-full100g-w92'
m109 = json.loads((R / 'metrics' / 'metrics.json').read_text())
m92 = json.loads((W92R / 'metrics' / 'metrics.json').read_text())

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
    'fold_transport': ['tails','source','argv_tail_paths','argv_bytes'],
    'balanced_fold': ['shards','merges','rows','acc_bytes','acc_sha256','workers_cap','spill_files',
                      'spill_files_deleted','spill_bytes','spill_bytes_read','spill_peak_bytes'],
    'range_fold': ['tails','bytes','contract','workers_used','spill_files','spill_files_deleted','spill_bytes','spill_peak_bytes'],
    'chi_union': ['reason','fragments','ranges','raw','distinct','duplicates','chunk_values','generation_workers'],
    'chi_layout': ['fragments','raw','fragment_unique_sum','chunks','chunk_bytes','raw_bytes','saved_bytes'],
    'fanin': ['fragments','chunks','ranges','windows','max_active','max_block_bytes','cursor_buffer_credit_bytes',
              'budget_bytes','reader_files','reader_fds','fd_cache_max','fanin_limit','max_tree_fanin','max_tree_depth'],
    'job_pipeline': ['jobs','ranges','order_calls','order_desc','expand_rows','rows','tiles','pool_cap',
                     'boundary_probes','boundary_desc','phase_jobs','phase_m11','peak_retained_slots'],
    'job_boundary': ['ranges','probes','descriptors'],
    'overlap_base': ['ranges','lanes','scans','emits','rows','order_calls','order_desc','expand_rows',
                     'order_pass_calls','order_pass_desc','job_pipeline'],
    'overlap_phases': ['schedule','credit_hits','ready_credit','scan_window','job_pipeline','order_workers',
                       'expand_threads','active_range_cap','pool_cap','peak_retained_slots'],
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
             'posting_bytes','array_bound','lower_resident_bytes','slab_pages','slab_pages_needed',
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

# list-valued checks
def compare_list(name, a, b, keys):
    out=[]
    if len(a)!=len(b):
        return [{'path':f'{name}.len','w92':len(a),'w109':len(b)}]
    for i,(x,y) in enumerate(zip(a,b)):
        for k in keys:
            if x.get(k)!=y.get(k):
                out.append({'path':f'{name}.{i}.{k}','w92':x.get(k),'w109':y.get(k)})
    return out

diffs=[]
for sec, keys in paths.items():
    for k in keys:
        a=get(m92, f'{sec}.{k}'); b=get(m109, f'{sec}.{k}')
        if a!=b:
            diffs.append({'path':f'{sec}.{k}','w92':a,'w109':b})
diffs += compare_list('prep_id_parses', m92['prep_id_parses'], m109['prep_id_parses'],
                      ['symbols','occurrences','words','owned_offsets','naming','record_bytes','target_records',
                       'max_residual','external_merge_passes','workers','root_workers'])
diffs += compare_list('lift_lanes', m92['lift_lanes'], m109['lift_lanes'],
                      ['wave','requested','lanes','units','slots','ranges','wave_units','nonempty_lanes',
                       'expand_lanes','expand_team'])
# columns: compare W109 journal identity columns to W92 journal identity columns
c92 = json.loads((W92R/'logs/journal.json').read_text())['identity']['columns']
c109 = json.loads((R/'logs/journal.json').read_text())['identity']['columns']
for k in sorted(set(c92)|set(c109)):
    if c92.get(k)!=c109.get(k):
        diffs.append({'path':f'columns.{k}','w92':c92.get(k),'w109':c109.get(k)})

expected_changes = {
    'vocab_buckets.source_ranges': {'w92': int(m92['vocab_buckets']['source_ranges']),
                                    'w109': int(m109['vocab_buckets']['source_ranges']),
                                    'reason': 'W106 worker-sized vocab source ranges (6 -> 32)'},
    'vocab_buckets.groups': {'w92': int(m92['vocab_buckets']['groups']),
                             'w109': int(m109['vocab_buckets']['groups']),
                             'reason': 'W106 worker-sized vocab groups follow source ranges (6 -> 32)'},
}
known_dynamic = {
    'fold_transport.argv_bytes': 'scratch path string length differs (w92 vs w109; same 512 tail list, argv_tail_paths=0)',
    'job_pipeline.peak_retained_slots': 'dynamic peak retained slots under schedule (within pool_cap; output/ranges exact)',
    'overlap_phases.peak_retained_slots': 'dynamic peak retained slots under schedule (within pool_cap; output/ranges exact)',
    'lift_shape.grant': 'host MemAvailable-derived grant (W92 659,826,232,320 vs W109 651,558,441,984)',
    'lift_shape.margin': 'host MemAvailable-derived grant margin',
    'vocab_shape.grant': 'host MemAvailable-derived grant (W92 660,200,862,720 vs W109 652,170,894,336)',
    'vocab_shape.margin': 'host MemAvailable-derived grant margin',
    'radix.root_census_s': 'timing (shared host observation)',
}
known_paths = {}
remaining=[]
for d in diffs:
    if d['path'] in expected_changes:
        continue
    if d['path'].startswith('columns.'):
        a, b = d['w92'], d['w109']
        if isinstance(a, dict) and isinstance(b, dict) and a.get('sha256') == b.get('sha256') and a.get('bytes') == b.get('bytes'):
            known_paths[d['path']] = 'only scratch path differs; bytes/sha256 identical'
            continue
    if d['path'] in known_dynamic:
        known_paths[d['path']] = known_dynamic[d['path']]
        continue
    remaining.append(d)
out={'w92_receipt': str(W92R.relative_to(ROOT)),
     'deterministic_fields_checked': sum(len(v) for v in paths.values()),
     'expected_changes': expected_changes,
     'known_dynamic_or_path_differences': known_paths,
     'unexpected_differences': remaining,
     'all_differences': diffs}
(R/'metrics'/'compare-w92.json').write_text(json.dumps(out, indent=2, sort_keys=True)+'\n')
print('checked', out['deterministic_fields_checked'], 'unexpected', len(remaining))
for d in remaining[:200]:
    print('UNEXPECTED', d['path'], 'w92=', d['w92'], 'w109=', d['w109'])
