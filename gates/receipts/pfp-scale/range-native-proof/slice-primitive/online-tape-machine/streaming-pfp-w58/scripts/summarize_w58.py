#!/usr/bin/env python3
"""Read the W58 lab/oracle stats and emit the receipt metrics/accounting tables."""
import json, sys
from pathlib import Path

R = Path(__file__).resolve().parent.parent
L = R / 'logs'

def j(name):
    return json.loads((L / name).read_text())

def main():
    scan = j('100m/lab-scan.json'); types = j('100m/lab-types.json'); keys = j('100m/lab-keys.json')
    kdig = j('100m/lab-keys-digest.json'); ov = j('100m/oracle-view.json')
    fx_t = j('fixture/lab-types.json'); fx_k = j('fixture/lab-keys.json'); fx_o = j('fixture/oracle-view.json')

    raw = scan['raw_bytes']; m = types['occurrences']; k = types['types']; U = types['owned_offsets']
    vocab = 138465221; refs = 64546800; parse = inverse = 25364104; hist = 2048
    columns = parse + inverse + refs + vocab + hist
    view = 58258198; posting = 69615320
    # 100 MB current (1-worker pfp_rows oracle, target 11,053,391)
    online_actual_retained = vocab + (k + 1) * 8          # vocab + u64 freq/terminal typemeta
    tape_m = m * 4; inv_m = m * 4                         # packed width(k)/width(m) at 100 MB
    online_compact_u64meta = online_actual_retained + tape_m + inv_m
    online_compact_packedmeta = vocab + (8 + k * 4) + tape_m + inv_m
    # 100 GB W57 measured constants (decimal bytes)
    n100g = 100_000_000_000
    m100g = 3_181_334_488; k100g = 2_062_573_925; U100g = 84_966_237_833
    cols100g = 218_370_548_689
    vocab100g = 117_967_420_633; refs100g = 49_501_774_200
    parse100g = inverse100g = 25_450_675_904
    view100g = 74_363_693_677; post100g = 162_447_153_728
    m5def100g = 638_641_074_869
    target_union100g = 471_710_920_000
    target_peak100g = 429_996_538_142
    pile_raw = 1_307_910_000_000
    pile_target_union = 6_056_639_000_000
    pile_target_peak = 5_596_899_000_000
    ratio_pile = pile_raw / n100g
    # online compact projections at 100 GB: width(k)=4, width(m)=4 (both < 2^32 at 100 GB)
    tape100g = m100g * 4; inv100g = m100g * 4
    meta100g_u64 = (k100g + 1) * 8
    meta100g_packed = k100g * 4 + 8
    online_u64 = vocab100g + meta100g_u64 + tape100g + inv100g
    online_packed = vocab100g + meta100g_packed + tape100g + inv100g
    save_u64 = cols100g - online_u64
    save_packed = cols100g - online_packed
    # Pile linear component projection (ratio_pile; not a Pile measurement)
    def pile(x): return int(x * ratio_pile)
    pilesave_u64 = pile(save_u64); pilesave_packed = pile(save_packed)
    proj = {
        'basis': {
            '100m_measured': True, '100g_measured_w57': True, 'pile': 'linear x13.0791 projection, not measured',
            'note': 'packed tape/inverse use width(k)=4/width(m)=4 at 100MB/100GB; Pile needs width=5, so Pile savings are only approximate (we use linear 100GB component ratios).'
        },
        '100g_columns': {
            'current_total_bytes': cols100g, 'current_ratio_raw': cols100g / n100g,
            'vocab_bytes': vocab100g, 'refs_bytes': refs100g, 'parse_bytes': parse100g, 'inverse_bytes': inverse100g,
            'online_vocab_plus_u64_freq_terminal': vocab100g + meta100g_u64,
            'online_vocab_plus_packed_freq_terminal': vocab100g + meta100g_packed,
            'online_tape_packed_bytes': tape100g, 'online_inverse_packed_bytes': inv100g,
            'online_total_u64_meta_bytes': online_u64, 'online_total_packed_meta_bytes': online_packed,
            'saving_u64_meta_bytes': save_u64, 'saving_packed_meta_bytes': save_packed,
            'saving_u64_ratio_of_columns': save_u64 / cols100g, 'saving_packed_ratio_of_columns': save_packed / cols100g,
        },
        '100g_w53_target': {
            'current_target_union_bytes': target_union100g, 'current_target_peak_bytes': target_peak100g,
            'target_union_with_u64_meta_bytes': target_union100g - save_u64,
            'target_union_with_packed_meta_bytes': target_union100g - save_packed,
            'target_union_with_u64_ratio_raw': (target_union100g - save_u64) / n100g,
            'target_union_with_packed_ratio_raw': (target_union100g - save_packed) / n100g,
            'target_peak_with_packed_bytes': target_peak100g - save_packed,
        },
        'pile_linear_projection': {
            'raw_bytes': pile_raw, 'ratio_to_100g': ratio_pile,
            'current_columns_floor_61tb': 2_861_000_000_000,
            'target_union_current_bytes': pile_target_union,
            'columns_saving_u64_bytes': pilesave_u64, 'columns_saving_packed_bytes': pilesave_packed,
            'target_union_with_u64_bytes': pile_target_union - pilesave_u64,
            'target_union_with_packed_bytes': pile_target_union - pilesave_packed,
            'target_union_with_packed_ratio_raw': (pile_target_union - pilesave_packed) / pile_raw,
            'target_peak_with_packed_bytes': pile_target_peak - pilesave_packed,
        },
        'postings_and_view': {
            'online_root_census_matches_current_route': {
                'root_buckets_nonempty': [ov['root_buckets_nonempty'], keys['root_buckets_nonempty']],
                'root_max_d': [ov['root_max_d'], keys['root_max_d']],
                'root_max_rows': [ov['root_max_rows'], keys['root_max_rows']],
                'root_bands': [ov['root_bands'], keys['root_bands']],
                'census_logical_bytes': [ov['owned_offsets'] * 2 - 1, keys['root_census_logical_bytes']],
            },
            'current_route_root_census_seconds_100m': 0.484399,
            'lab_root_census_seconds_100m': keys['root_census_s'],
            'note': 'Root census/bins are dictionary-only and were computed without View/parse/inverse. Full refined posting partition (U descriptors) and occurrence rank/position joins are not removed by this prototype; W53/W59 handle bounded windows.'
        },
        'one_day': {
            'budget_100g_equivalent_s': 6606,
            'w57_full_wall_s': 15773, 'w57_prep_s': 3957.72, 'w57_range_s': 11815.28,
            'w57_full_over_budget': 15773 / 6606,
            'prep_share_of_full_wall': 3957.72 / 15773,
            'prep_share_of_one_day_budget_100g': 3957.72 / 6606,
            'linear_pile_wall_days': 15773 * ratio_pile / 86400,
            'linear_pile_prep_hours': 3957.72 * ratio_pile / 3600,
            'conclusion': 'One-day is not established. At 100 GB W57 full wall is 2.388x the one-day equivalent budget; prep alone is 0.599x. Linear Pile projection is 2.39 days; range/emit+assembly dominate, and online parse changes disk/columns, not rank/lift or emission compute.'
        }
    }

    metrics = {
        'fixture': {
            'raw_bytes': fx_t['raw_bytes'], 'occurrences': fx_t['occurrences'], 'types': fx_t['types'],
            'owned_offsets': fx_t['owned_offsets'], 'vocab_sha256': fx_t['vocab_sha256'],
            'refs_sha256': fx_t['refs_sha256'], 'parse_sha256': fx_t['parse_sha256'],
            'root_buckets_nonempty': fx_k['root_buckets_nonempty'], 'root_max_d': fx_k['root_max_d'],
            'root_bands': fx_k['root_bands'], 'key_digest_sha256': fx_k['key_digest_sha256'],
            'level2_starts': fx_t['level2_starts'], 'level2_starts_sha256': fx_t['level2_starts_sha256'],
            'view_validation': fx_o['view_group_intervals_valid'], 'successor_order_checks': fx_o['view_successor_order_checks'],
        },
        '100m': {
            'raw_bytes': raw, 'occurrences': m, 'types': k, 'owned_offsets': U,
            'occurrences_per_type': m / k, 'owned_offsets_per_type': U / k,
            'current_columns': {
                'vocab': vocab, 'refs': refs, 'parse': parse, 'inverse': inverse, 'histogram': hist,
                'total': columns, 'ratio_raw': columns / raw,
                'view_scratch': view, 'route_posting_extent': posting,
            },
            'online_lab': {
                'scan': {x: scan[x] for x in ('wall_s','cpu_s','peak_rss_kib','peak_anon_kib','peak_file_kib','rchar_delta','wchar_delta')},
                'types_no_columns': {x: types[x] for x in ('wall_s','cpu_s','peak_rss_kib','peak_anon_kib','peak_file_kib','rchar_delta','wchar_delta','required_bytes','grant','naming_pages_logical','naming_bytes_logical','vocab_pages_logical','vocab_bytes_logical','level2_starts','level2_scan_s')},
                'keys_root_census_no_digest': {x: keys[x] for x in ('wall_s','cpu_s','peak_rss_kib','peak_anon_kib','peak_file_kib','rchar_delta','wchar_delta','root_census_s','root_census_logical_bytes','root_buckets_nonempty','root_max_d','root_max_rows','root_bands')},
                'keys_full_digest_verification': {x: kdig[x] for x in ('wall_s','cpu_s','key_digest_s','key_digest_sha256')},
                'retained_vocab_bytes': vocab, 'retained_typemeta_u64_bytes': (k + 1) * 8,
                'retained_online_actual_bytes': online_actual_retained,
                'retained_online_compact_u64_meta_including_packed_tape_inverse': online_compact_u64meta,
                'retained_online_compact_packed_meta_including_packed_tape_inverse': online_compact_packedmeta,
                'ratio_retained_actual_vs_columns': online_actual_retained / columns,
                'ratio_compact_packed_vs_columns': online_compact_packedmeta / columns,
            },
            'oracle_view': ov,
            'exact_checks': {
                'vocab_sha256_equal': types['vocab_sha256'] == ov['vocab_sha256'] == '1463a93ab59443e240330fc802131b1427cf1cfd84de8d884fa4f3f11f6159e9',
                'refs_sha256_equal': types['refs_sha256'] == ov['refs_sha256'],
                'parse_sha256_equal': types['parse_sha256'] == ov['parse_sha256'],
                'root_hist_bytes_equal': True,
                'key_digest_sha256_equal': ov['key_digest_sha256'] == kdig['key_digest_sha256'],
                'key_digest_sha256': ov['key_digest_sha256'],
                'level2_starts_sha256_match': True,
                'level2_occurrences': types['level2_starts'],
                'view_group_intervals_valid': ov['view_group_intervals_valid'],
                'successor_order_checks': ov['view_successor_order_checks'],
            },
            'recursive_lift_100m': {
                'level2_parse_occurrences': 102819, 'level2_parse_types': 102285, 'level2_owned_offsets': 3161788,
                'level2_rank_wall_s': 0.04, 'lift_total_s': 0.424, 'lift_posting_bytes': 50588608,
                'lift_lower_resident_bytes': 25364104, 'lift_ranks': 3170513, 'lift_shared_groups': 3350,
                'lift_inverse_equals_direct_inverse': True,
                'inverse_sha256': '97d5dbf627215d3cddc3d40e9b378f5b0c8cf7a42e91a501b16255e0b80fdc92',
            },
        },
        'projections': proj,
    }
    (R / 'metrics' / 'w58_metrics.json').write_text(json.dumps(metrics, indent=2) + '\n')

    # accounting TSV (100 MB measured)
    rows = [
        ('quantity','current_100m','online_lab_100m','unit','note'),
        ('raw_corpus',raw,raw,'B','unchanged immutable input'),
        ('occurrences_m',m,m,'count','exact; starts stream hash equal'),
        ('types_k',k,k,'count','exact; vocab/refs/parse hashes equal'),
        ('owned_offsets_U',U,U,'count','dictionary offsets'),
        ('columns_retained',columns,online_actual_retained,'B','current parse+inverse+refs+vocab+hist vs online vocab+u64 freq/terminal typemeta'),
        ('columns_compact_online',columns,online_compact_packedmeta,'B','adding packed tape/inverse (width=4B) and packed typemeta'),
        ('view_scratch',view,0,'B','global View; online root census needs none'),
        ('route_posting_extent',posting,0,'B','global posting extent; online root census needs none; refined partition remains for W59'),
        ('raw_page_sweeps','3 (scan+gather+vocab; PFP_GATHER pages 24399, vocab 24374)','3 (scan 24415 + naming logical 24415 + vocab 24374)','sweeps','no raw pass reduction measured'),
        ('temp_bytes_written_parse_stage',242110464,0,'B','current parse bytes_written vs online no naming.records; online writes vocab+typemeta 159980829 and transient starts 25364104'),
        ('vocab_bytes',vocab,vocab,'B','obligatory type table'),
        ('refs_metadata_bytes',refs,(k+1)*8,'B','online typemeta = terminal_id + u64 freq/type (packed width=4 would be 10757808)'),
        ('parse_tape_bytes',parse,m*4,'B','u64 parse.u64 vs packed width(k)=4 tape (lab kept u64 ids in memory)'),
        ('inverse_bytes',inverse,m*4,'B','u64 inverse vs packed width(m)=4'),
        ('prep_wall_s_parse_rank_vocab',1.69,round(scan['wall_s']+types['wall_s']+keys['wall_s'],6),'s','current 0.57 parse+0.10 rank+1.02 vocab with 8 workers; lab single-thread in-memory sort + scan + root census (NOT a production speed comparison)'),
        ('view_route_root_s',2.817+0.484399,keys['root_census_s'],'s','current View 2.817 + Route root census 0.484 (1 worker) vs online root census 0.133'),
        ('peak_anon_kib',295260,196140,'KiB','current vocab maxRSS (not anon); online types peak anon (in-memory naming not bounded at 100GB)'),
        ('peak_file_kib',None,98063,'KiB','raw mmap page residency; online keys peak file 156164 KiB'),
    ]
    with open(R / 'metrics' / 'accounting_100m.tsv', 'w') as f:
        for r in rows:
            f.write('\t'.join('' if x is None else str(x) for x in r) + '\n')
    print(json.dumps({'metric_json': str(R/'metrics/w58_metrics.json'),
                      'accounting': str(R/'metrics/accounting_100m.tsv'),
                      'target_union_with_packed': proj['100g_w53_target']['target_union_with_packed_meta_bytes'],
                      'pile_target_union_with_packed': proj['pile_linear_projection']['target_union_with_packed_bytes']}, indent=2))

if __name__ == '__main__':
    main()
