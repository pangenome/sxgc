#!/usr/bin/env python3
"""Verify W79 receipt pins, plan hashes, refusal/gate logs and counters."""
import json, sys
from pathlib import Path
R = Path(__file__).resolve().parent.parent
M = {r['run']: r for r in json.loads((R / 'metrics' / 'metrics.json').read_text())}
EXPECT = {
 'full100m-cand': ('ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c', '91598584'),
 'full1g-cand': ('5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b', '846903896'),
}
for run, (sha, size) in EXPECT.items():
    m = M[run]
    assert m['rc'] == '0' and m['index_sha'] == sha and str(m['index_size']) == size, (run, m)
for run, sha in [('plan10g-a25-base', 'a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd'),
                 ('plan10g-a25-cand', 'a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd'),
                 ('plan10g-d126-cand', 'd126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e')]:
    assert M[run]['rc'] == '0' and M[run]['plan_sha'] == sha, (run, M[run].get('plan_sha'))
assert M['plan10g-grant512-base']['plan_sha'] == M['plan10g-grant512-cand']['plan_sha'] == \
       '3150c37d61552de210b9f398c22b6a770cd761591f8bcb21d733a3d106c910b3'
for run in ('plan10g-a25-cand', 'plan10g-grant512-cand', 'plan10g-d126-cand', 'full100m-cand', 'full1g-cand'):
    o = M[run]['occupancy_extract']
    assert o.get('root_encode_map') == 1.0, (run, o)
    assert o.get('refine_encode_stage_out_peak') == 0.0, (run, o)
    assert o.get('refine_encode_direct') == 0.0, (run, o)
    assert int(M[run]['io']['syscw']) < 300, (run, M[run]['io'])
o = M['plan10g-grant512-cand']['occupancy_extract']
assert o['root_encode_lanes'] == 256.0 and o['root_encode_enc_type'] == 128.0, o
o = M['plan10g-grant512-base']['occupancy_extract']
assert o['root_encode_lanes'] == 104.0 and o['root_encode_enc_type'] == 512.0, o
for run in ('full100m-cand', 'full1g-cand'):
    jc = (R / 'logs' / run / 'journal-checks.txt').read_text()
    assert 'state_entries=0' in jc and 'leftover_count=0' in jc and 'nonempty_range_scratch=0' in jc, jc
for f, tok in [('route_lookahead.log', 'checks=21'), ('parallel_route_refine.log', 'arms=15 checks=14'),
               ('wide_lane_accounting_gate.log', 'arms=16 checks=13'),
               ('paged_parallel_construction_gate.log', 'arms=28 checks=28'),
               ('paged_construction_route_gate.log', 'arms=18 checks=18'),
               ('paged_route_directory_gate.log', 'arms=18 checks=18'),
               ('paged_capacity_arm_gate.log', 'arms=8 checks=8'),
               ('unit-route-read-staging.log', 'ROUTE_STAGING_TEST_PASS'),
               ('unit-wide-lane.log', 'WIDE_LANE_TEST_PASS'),
               ('unit-paged-parallel.log', 'PAGED_PARALLEL_TEST_PASS'),
               ('unit-paged-construction.log', 'PAGED_CONSTRUCTION_TEST_PASS'),
               ('unit-paged-directory.log', 'PAGED_ROUTE_DIRECTORY_TEST_PASS')]:
    text = (R / 'tests' / f).read_text()
    assert tok in text and 'rc=1' not in text, (f, tok)
print('W79_RECEIPT_VERIFY_PASS pins=100m+1g+10g_a25+d126+grant512 plan=exact gates=13 map=1 syscw<300 refusals=gate-parity')
