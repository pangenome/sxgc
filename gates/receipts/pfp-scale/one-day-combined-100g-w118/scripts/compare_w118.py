#!/usr/bin/env python3
"""Compare W118 deterministic counters/artifacts to W113 (and columns to W92), plus timing."""
import json, pathlib

R = pathlib.Path(__file__).resolve().parents[1]
ROOT = R.parents[3]
W113R = ROOT / 'gates/receipts/pfp-scale/one-day-combined-100g-w113'
W92R = ROOT / 'gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/default-combined-full100g-w92'
W109R = ROOT / 'gates/receipts/pfp-scale/one-day-combined-100g-w109'
m118 = json.loads((R / 'metrics' / 'metrics.json').read_text())
m113 = json.loads((W113R / 'metrics' / 'metrics.json').read_text())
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
# W114/W115/W117 add new deterministic fields not present in W113 metrics
new_fields = {
    'route_lookahead': ['look_bytes', 'stop_hist_unit', 'stop_hist_recon', 'tag_peak', 'tag_parents',
                        'fallback_parents', 'tag_windows', 'fallback_windows'],
}
paths = {k: list(v) for k, v in paths.items()}
for sec, keys in new_fields.items():
    paths.setdefault(sec, [])
    for k in keys:
        if k not in paths[sec]:
            paths[sec].append(k)


def compare_list(name, a, b, keys):
    out = []
    if len(a) != len(b):
        return [{'path': f'{name}.len', 'w113': len(a), 'w118': len(b)}]
    for i, (x, y) in enumerate(zip(a, b)):
        for k in keys:
            if x.get(k) != y.get(k):
                out.append({'path': f'{name}.{i}.{k}', 'w113': x.get(k), 'w118': y.get(k)})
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


# ---- W118 vs W113 (deterministic contract; same pin) ----
diffs = deterministic_diffs(m113, m118, 'w113', 'w118')
diffs += compare_list('lift_lanes', m113['lift_lanes'], m118['lift_lanes'],
                      ['wave','requested','lanes','units','slots','ranges','wave_units','nonempty_lanes',
                       'expand_lanes','expand_team'])
c113 = json.loads((W113R / 'logs/journal.json').read_text())['identity']['columns']
c118 = json.loads((R / 'logs/journal.json').read_text())['identity']['columns']
for k in sorted(set(c113) | set(c118)):
    if c113.get(k) != c118.get(k):
        diffs.append({'path': f'columns.{k}', 'w113': c113.get(k), 'w118': c118.get(k)})

expected_changes = {
    'geometry.posting_extent': {'w113': 162447153728, 'w118': 162332327000,
                                'reason': 'W117 per-parent exact fallback + W114 bounded-window Route encode layout changes intermediate posting wire extent/peak; final bands/plan/output byte-identical'},
    'radix.posting_extent': {'w113': 162447153728, 'w118': 162332327000,
                             'reason': 'W117 fallback / W114 window subdivision intermediate posting wire extent; final plan/output exact'},
    'route_phases.posting_extent': {'w113': 162447153728, 'w118': 162332327000,
                                    'reason': 'W117 fallback / W114 window subdivision intermediate posting wire extent; final plan/output exact'},
    'route_phases.posting_peak': {'w113': 162447153728, 'w118': 162332327000,
                                  'reason': 'W117 fallback / W114 window subdivision intermediate posting wire peak; final plan/output exact'},
    'route_occupancy.refine_decode_chunk_passes': {'w113': 2790, 'w118': 2341,
                                                   'reason': 'W114 stop-histogram reconstruction removes exactly 449 second stop decodes (stop_hist_recon=449; 2790-2341=449)'},
    'route_occupancy.refine_decode_chunk_tasks': {'w113': 3211566, 'w118': 2695123,
                                                  'reason': 'W114 stop-histogram reconstruction removes the 449 second-stop decode tasks'},
    'radix.census_bytes': {'w113': 625597046982, 'w118': 539841283280,
                           'reason': 'W114 removes the 449 second stop decodes from logical-key-byte census (census_posting_bytes 348821989184->268898534472); exact plan/bands/output unchanged'},
    'route_lookahead.extra_decodes': {'w113': 475, 'w118': 26,
                                      'reason': 'W114 reconstructs 449 stopped-level histograms from the main decode (stop_hist_recon=449); 26 actual extra decodes remain (475=449+26)'},
    'route_parallel.windows': {'w113': 471, 'w118': 986,
                               'reason': 'W114 fixed 384 MiB bounded tag-window subdivision; splits=2315/jobs=592640 unchanged'},
    'vocab_buckets.source_pages': {'w113': int(m113['vocab_buckets'].get('source_pages', -1)),
                                   'w118': int(m118['vocab_buckets'].get('source_pages', -1)),
                                   'reason': 'vocab source page accounting is host/IO dependent (k/bytes/sha/spool exact)'},
    'vocab_buckets.source_bytes': {'w113': int(m113['vocab_buckets'].get('source_bytes', -1)),
                                   'w118': int(m118['vocab_buckets'].get('source_bytes', -1)),
                                   'reason': 'vocab source byte accounting is host/IO dependent (k/bytes/sha/spool exact)'},
}
known_dynamic = {
    'fold_transport.argv_bytes': 'scratch path string length differs (same 512 tail list, argv_tail_paths=0)',
    'job_pipeline.peak_retained_slots': 'dynamic peak retained slots under schedule (within pool_cap; output/ranges exact)',
    'overlap_phases.peak_retained_slots': 'dynamic peak retained slots under schedule (within pool_cap; output/ranges exact)',
    'lift_shape.grant': 'host MemAvailable-derived grant',
    'lift_shape.margin': 'host MemAvailable-derived grant margin',
    'vocab_shape.grant': 'host MemAvailable-derived grant',
    'vocab_shape.margin': 'host MemAvailable-derived grant margin',
    'radix.root_census_s': 'timing (shared host observation)',
}
known_paths = {}
remaining = []
for d in diffs:
    if d['path'] in expected_changes:
        continue
    if d.get('w113') == '<missing>':
        known_paths[d['path']] = 'new field added by W114/W115/W117 (not in W113 metrics)'
        continue
    if d['path'].startswith('columns.'):
        a, b = d['w113'], d['w118']
        if isinstance(a, dict) and isinstance(b, dict) and a.get('sha256') == b.get('sha256') and a.get('bytes') == b.get('bytes'):
            known_paths[d['path']] = 'only scratch path differs; bytes/sha256 identical'
            continue
    if d['path'] in known_dynamic:
        known_paths[d['path']] = known_dynamic[d['path']]
        continue
    remaining.append(d)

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

t118 = stage_times(m118); t113 = stage_times(m113); t109 = stage_times(m109); t92 = stage_times(m92)
timing = {}
for k in t118:
    a, b = t113[k], t118[k]
    timing[k] = {'w113': a, 'w118': b, 'ratio': (b / a if a else None), 'delta': b - a,
                 'w109': t109[k], 'w92': t92[k]}

def digest_fields(receipt):
    txt = (receipt / 'logs' / 'stages.stderr').read_text(errors='replace').splitlines()
    def find(pre):
        for l in txt:
            if l.startswith(pre + ' '):
                return dict(t.split('=', 1) for t in l.split()[1:] if '=' in t)
        return {}
    cons = find('PFP_ROUTE_CONSTRUCTION phase=final')
    pub = find('PFP_ROUTE_DIRECTORY phase=publish')
    fin = find('PFP_ROUTE_DIRECTORY phase=final')
    return {
        'construction_input_digest': cons.get('input_digest'),
        'construction_output_digest': cons.get('output_digest'),
        'construction_order_digest': cons.get('order_digest'),
        'directory_digest_publish': pub.get('digest'),
        'directory_digest_final': fin.get('digest'),
    }
dg113 = digest_fields(W113R); dg118 = digest_fields(R)
layout_digest_changes = {}
for k in sorted(set(dg113) | set(dg118)):
    if dg113.get(k) != dg118.get(k):
        layout_digest_changes[k] = {'w113': dg113.get(k), 'w118': dg118.get(k)}
unexpected_digest = {k: v for k, v in layout_digest_changes.items()
                     if k not in ('construction_output_digest', 'directory_digest_publish', 'directory_digest_final')}
out = {
    'baseline_receipt': str(W113R.relative_to(ROOT)),
    'internal_route_layout_digests': {
        'note': 'W114 bounded-window tag arena + W117 exact fallback change internal Route scratch Layout offsets (directory page payload/construction output digest) while the final plan, ranges, trailer and output pin are byte-identical',
        'w113': dg113, 'w118': dg118,
        'changed': layout_digest_changes,
        'unexpected_digest_changes': unexpected_digest,
    },
    'deterministic_fields_checked': sum(len(v) for v in paths.values()),
    'expected_changes': expected_changes,
    'known_dynamic_or_path_differences': known_paths,
    'new_w114_w115_w117_fields': {
        'stop_hist_unit': m118['route_lookahead']['stop_hist_unit'],
        'look_bytes': m118['route_lookahead']['look_bytes'],
        'tag_peak': m118['route_lookahead']['tag_peak'],
        'tag_parents': m118['route_lookahead']['tag_parents'],
        'fallback_parents': m118['route_lookahead']['fallback_parents'],
        'tag_windows': m118['route_lookahead']['tag_windows'],
        'fallback_windows': m118['route_lookahead']['fallback_windows'],
        'marker_peak_bytes': m118['w115_marker']['peak_bytes_all_tags'],
        'marker_pool_bytes': m118['w115_marker']['pool_bytes'],
    },
    'unexpected_differences': remaining,
    'all_differences': diffs,
    'timing': timing,
    'one_day_budget_s': 6606,
    'w118_vs_one_day_ratio': m118['wall_epoch_s'] / 6606.0,
    'w118_gap_vs_one_day_s': m118['wall_epoch_s'] - 6606,
    'w118_vs_w113_ratio': m118['wall_epoch_s'] / m113['wall_epoch_s'],
    'w118_gap_vs_w113_s': m118['wall_epoch_s'] - m113['wall_epoch_s'],
    'columns_identical_w113': {k: (v.get('sha256') == c113[k].get('sha256') and v.get('bytes') == c113[k].get('bytes'))
                               for k, v in c118.items()},
}
(R / 'metrics' / 'compare-w113.json').write_text(json.dumps(out, indent=2, sort_keys=True) + '\n')
print('vs w113 checked', out['deterministic_fields_checked'], 'unexpected', len(remaining))
for d in remaining[:200]:
    print('UNEXPECTED', d['path'], 'w113=', d.get('w113'), 'w118=', d.get('w118'))
print('timing w113 vs w118:', {k: (round(v['w113'], 3), round(v['w118'], 3), None if v['ratio'] is None else round(v['ratio'], 4)) for k, v in timing.items()})
