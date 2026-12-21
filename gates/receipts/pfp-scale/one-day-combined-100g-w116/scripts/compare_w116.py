#!/usr/bin/env python3
"""Compare W116 (FAILED: W114 tag_credit refusal) partial measurements with W113,
W109 and W92, and record the exact credit/projection gap.  No output artifact
was produced, so deterministic artifact comparison is not applicable."""
import json, pathlib

R = pathlib.Path(__file__).resolve().parents[1]
ROOT = R.parents[3]
W113R = ROOT / 'gates/receipts/pfp-scale/one-day-combined-100g-w113'
W109R = ROOT / 'gates/receipts/pfp-scale/one-day-combined-100g-w109'
W92R = ROOT / 'gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/default-combined-full100g-w92'
m = json.loads((R / 'metrics' / 'metrics.json').read_text())
refs = {
    'w113': json.loads((W113R / 'metrics' / 'metrics.json').read_text()),
    'w109': json.loads((W109R / 'metrics' / 'metrics.json').read_text()),
    'w92': json.loads((W92R / 'metrics' / 'metrics.json').read_text()),
}
f = m['failure']
look_unit = f['look_unit']
stop_unit = f['stop_hist_unit_derived']
tag = f['tag']
req = f['required']
bud = f['budget']
postings = f['single_parent_postings']
maxp = f['max_single_parent_postings_fitting_budget']


def ratio(a, b):
    return a / b if b else None


for name, ref in refs.items():
    pb = ref['prep_breakdown_s']
    timing = {
        'gate_completed': False,
        'not_comparable': ['full wall', 'route build/refine (aborted at refusal)', 'wires+run', 'fold',
                           'assembly', 'output pin/cmp', 'chi/contexts/journal/m1', 'W115 marker'],
        'partial': {
            'prep_wall_s': {'w116': m['prep_wall_s'], name: ref['prep_wall_s'],
                            'ratio': ratio(m['prep_wall_s'], ref['prep_wall_s']),
                            'delta': m['prep_wall_s'] - ref['prep_wall_s']},
            'parse_columns_s': {'w116': m['prep_breakdown_s']['parse_columns'], name: pb['parse_columns'],
                                'ratio': ratio(m['prep_breakdown_s']['parse_columns'], pb['parse_columns']),
                                'delta': m['prep_breakdown_s']['parse_columns'] - pb['parse_columns']},
            'id_lift_inverse_s': {'w116': m['prep_breakdown_s']['id_lift_inverse'], name: pb['id_lift_inverse'],
                                  'ratio': ratio(m['prep_breakdown_s']['id_lift_inverse'], pb['id_lift_inverse']),
                                  'delta': m['prep_breakdown_s']['id_lift_inverse'] - pb['id_lift_inverse']},
            'vocab_s': {'w116': m['prep_breakdown_s']['vocab'], name: pb['vocab'],
                        'ratio': ratio(m['prep_breakdown_s']['vocab'], pb['vocab']),
                        'delta': m['prep_breakdown_s']['vocab'] - pb['vocab']},
            'post_vocab_finalize_s': {'w116': m['prep_breakdown_s']['post_vocab_finalize'],
                                      'ratio': ratio(m['prep_breakdown_s']['post_vocab_finalize'], pb['post_vocab_finalize']),
                                      'delta': m['prep_breakdown_s']['post_vocab_finalize'] - pb['post_vocab_finalize']},
            'view_total_s': {'w116': m['view_total_s'], name: float(ref['view']['total_s']),
                             'ratio': ratio(m['view_total_s'], float(ref['view']['total_s'])),
                             'delta': m['view_total_s'] - float(ref['view']['total_s'])},
            'route_partial_until_refusal_s': {'w116': m['route_until_refusal_s'],
                                              name: ref['route_build']['wall_s'],
                                              'note': 'W116 aborted inside Route refine; not comparable to a completed Route build'},
            'total_elapsed_until_abort_s': {'w116': m['wall_epoch_s'], name: ref['wall_epoch_s'],
                                            'note': 'W116 aborted early; not a completed-gate wall'},
        },
        'budget': {'one_day_budget_s': 6606, 'one_day_claimed': False,
                   'one_day_gap_s': None,
                   'gap_note': 'not measurable: no completed gate wall'},
        'deterministic_artifacts': {
            'comparable': False,
            'reason': 'run aborted before plan stage; no plan/ranges/trailer/chi/columns-journal/contexts/m1/output produced',
            'deterministic_fields_checked': 0,
            'unexpected_differences': None,
        },
        'credit_analysis': {
            'w116_look_unit': look_unit,
            'w116_stop_hist_unit': stop_unit,
            'w116_refusal_budget': bud,
            'w116_required': req,
            'w116_tag': tag,
            'w116_window': f['window'],
            'w116_single_parent_postings': postings,
            'w116_max_postings_fitting_budget': maxp,
            'w116_required_over_budget_bytes': f['required_over_budget_bytes'],
            'w116_credit_budget_le_approved_1017904976': f['credit_budget_le_approved_1017904976'],
            'w116_stop_hist_credit_refused': f['stop_hist_credit_refused'],
            'w116_tag_credit_refused': f['tag_credit_refused'],
            'ref_wall_epoch_s': ref['wall_epoch_s'],
            'ref_prep_wall_s': ref['prep_wall_s'],
            'ref_view_total_s': float(ref['view']['total_s']),
            'ref_route_build_wall_s': ref['route_build']['wall_s'],
        },
        'w114_projection': {
            'predicted_largest_parent_postings': 389000000,
            'predicted_tag_bytes_at_2B': 778000000,
            'actual_single_parent_postings': postings,
            'actual_tag_bytes': tag,
            'actual_over_predicted': postings / 389000000,
            'w114_refusal_threshold_postings': 505398824,
            'actual_over_threshold': postings / 505398824,
            'w113_mean_split_postings': 173378553358 / 2315,
            'actual_over_w113_mean_split': postings / (173378553358 / 2315),
            'tag_over_384MiB': tag - (384 << 20),
            'status': 'W114 100 GB projection invalidated by measured 1,804,343,303-posting parent; hard refusal triggered as designed; no relaxation',
        },
    }
    out = {'reference': name, 'reference_receipt': str((W113R if name == 'w113' else W109R if name == 'w109' else W92R).relative_to(ROOT)),
           'w116_status': 'FAILED', 'w116_failure': f['refusal_line'], **timing}
    (R / 'metrics' / f'compare-{name}.json').write_text(json.dumps(out, indent=2, sort_keys=True) + '\n')
    print(f'compare vs {name}: prep ratio', timing['partial']['prep_wall_s']['ratio'],
          'view ratio', timing['partial']['view_total_s']['ratio'], 'gate completed False')
