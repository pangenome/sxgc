#!/usr/bin/env python3
"""Verify the W116 failure receipt: exact W114 tag_credit refusal, exit chain,
stop-hist credit pass, no relaxation, no output claim, no W115 marker measurement."""
import argparse, json, re
from pathlib import Path

PIN = "312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542"
LOOK_UNIT = 3682304
STOP_CAP = 3158016
APPROVED = 1017904976
MARKER_CAP = 707355168


def fields(line):
    return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--arm', type=Path, default=Path('/mnt/nvme1n1/erikg/w116/100g-default'))
    ap.add_argument('--receipt', type=Path)
    a = ap.parse_args()
    W = a.arm
    R = a.receipt if a.receipt else Path(__file__).resolve().parents[1]
    D = sorted((W / 'scratch').glob('.xsa-pfp-*'))[0]
    RF = D / 'range-fragment-work' / 'range-fragment'

    # identity / build
    ident = json.loads((R / 'identity' / 'version.json').read_text())
    assert ident['git']['sha'] == 'bf730027815649061da47563b5e54abb0794d927'
    assert ident['git']['dirty'] is False
    assert ident['bundle'] == '03d778df6076b5cca036f7debcf67278b67a4c4c9968fdd6698ae1d9cac04954'
    assert ident['source_sha256'] == 'c1908f6422ad96474e3ad2193a3668b79b4936dca8eb2444a67655a2364b1db5'
    assert (R / 'identity' / 'xsa.sha256').read_text().split()[0] == 'f316be77ec8e10be1874bbd56edcdfe086e9fc4a4ed600d79d5a14066ab0f318'
    assert 'files_checked 49' in (R / 'identity' / 'bundle-verify-default.txt').read_text()
    assert 'manifest_matches_expected True' in (R / 'identity' / 'bundle-verify-default.txt').read_text()
    assert (R / 'identity' / 'default-fast-stack-guard.log').read_text().startswith('DEFAULT_FAST_STACK_GUARD_PASS')
    assert (R / 'identity' / 'build-default.rc').read_text().strip() == '0'
    assert 'Exit status: 0' in (R / 'identity' / 'build-default.time.txt').read_text()
    cmd = (R / 'logs' / 'command.sh').read_text()
    for off in ('XSA_BUILD_', 'PFP_', 'ONE_EXPANSION_', '--pfp', '--range-native', '--expected-sha', '--expected-size'):
        assert off not in cmd, off
    for need in ('env -i PATH=/usr/bin:/bin HOME=/home/erikg', 'taskset -c 0-255', '/usr/bin/time -v',
                 '/tmp/w116-target-default/release/xsa build', '/mnt/nvme2n1/erikg/pile-head100.txt',
                 '--docs-map /mnt/nvme2n1/erikg/pilemap100', '-T $W/scratch', '-o $W/out/index'):
        assert need in cmd, need

    # run exit chain and exact refusal
    assert (R / 'logs' / 'arm-rc.txt').read_text().strip() == '1'
    tt = (R / 'logs' / 'arm-time.txt').read_text()
    assert 'Command exited with non-zero status 1' in tt and 'Exit status: 1' in tt
    err = (R / 'logs' / 'arm-stderr.log').read_text()
    assert 'helper session ended before plan stage (exit status: 75)' in err
    rf_line = next(l for l in err.splitlines() if 'PFP_ROUTE_REFINE_REFUSED' in l)
    rf = fields(rf_line)
    assert rf['kind'] == 'tag_credit', rf
    assert rf['team'] == '256'
    assert rf['window'] == '1'
    assert rf['budget'] == '1017719312'
    assert rf['fixed'] == '56022512'
    assert rf['arrays'] == '1073741824'
    tag = int(rf['tag']); look_stop = int(rf['look_stop']); req = int(rf['required']); bud = int(rf['budget'])
    assert tag % 2 == 0
    postings = tag // 2
    assert postings == 1804343303
    assert look_stop == LOOK_UNIT + STOP_CAP == 6840320
    assert tag + look_stop == req == 3615526926
    assert req - bud == 2597807614
    assert (bud - look_stop) // 2 == 505439496
    assert postings - 505439496 == 1298903807
    assert bud <= APPROVED
    assert 'kind=stop_hist_credit' not in err
    assert 'KEY_GROUP_MARKER_REFUSED' not in err
    assert 'KEY_GROUP_MARKER' not in err

    # absence of all completed-gate artifacts
    assert not (W / 'out' / 'index').exists()
    assert not (RF / 'journal.json').exists()
    assert not (RF / 'groups.ndjson').exists()
    assert not (RF / 'range-plan.txt').exists()
    assert not (RF / 'ranges.txt').exists()
    assert not (RF / 'trailer').exists()
    assert not list(RF.glob('full/range.*/chi'))
    assert not list((RF / 'fragments').glob('frag.*'))
    assert not list(RF.glob('full/range.*/context.stderr'))
    assert not (RF / 'state' / 'm1-direct.ckpt').exists()
    assert not (RF / 'state' / 'm1-direct.dir').exists()
    ab = (R / 'logs' / 'absence-inventory.txt').read_text()
    for token in ('out/index exists=0', 'chi_files=0', 'fragment_files=0', 'context_files=0',
                  'range-fragment/full files=0', 'range-fragment/fragments files=0',
                  'range-fragment/carries files=0', 'range-fragment/wires files=0'):
        assert token in ab, token
    for line in (R / 'logs' / 'columns-check.txt').read_text().splitlines():
        assert 'bytes_exact=1' in line and 'sha_recorded_in_checkpoint=1' in line and 'w113_match=1' in line, line
    # columns sizes on disk
    for rel, size in (('parse.u64', 12725338016), ('typemeta', 18563165389), ('inverse', 12725338016),
                      ('vocab', 117967420633), ('histogram', 2048)):
        assert (D / 'columns' / rel).stat().st_size == size, rel

    # metrics / checks / compare / refusal analysis
    m = json.loads((R / 'metrics' / 'metrics.json').read_text())
    c = json.loads((R / 'metrics' / 'checks.json').read_text()) if (R / 'metrics' / 'checks.json').is_file() else None
    for ref in ('w113', 'w109', 'w92'):
        cj = json.loads((R / 'metrics' / f'compare-{ref}.json').read_text())
        assert cj['w116_status'] == 'FAILED'
        assert cj['deterministic_artifacts']['comparable'] is False
        assert cj['deterministic_artifacts']['unexpected_differences'] is None
        assert cj['budget']['one_day_claimed'] is False
        assert cj['budget']['one_day_gap_s'] is None
    assert m['gate_status'] == 'FAILED' and m['gate_failed'] is True
    assert m['pin'] is None and m['size'] == 0 and m['cmp_rc'] is None and m['output_produced'] is False
    assert m['rc'] == 1 and m['exit_status'] == 1 and m['nonzero_status_line'] is True
    assert m['failure']['helper_exit_status'] == 75
    assert m['failure']['stop_hist_unit_ok'] is True
    assert m['failure']['stop_hist_credit_refused'] is False
    assert m['failure']['tag_credit_refused'] is True
    assert m['failure']['relaxation'] == 'none'
    assert m['not_reached']['w115_marker'] is False and m['not_reached']['key_group_marker_lines'] == 0
    if c is not None:
        assert c['gate_status'] == 'FAILED' and c['passed'] is False and c['no_claim'] is True
        assert c['one_day_claimed'] is False and c['one_day_gap_s'] is None
        assert c['w114_credit_validation']['stop_hist_unit'] == STOP_CAP
        assert c['w114_credit_validation']['stop_hist_unit_ok'] is True
        assert c['w114_credit_validation']['tag_credit_refused'] is True
        assert c['w115_marker_validation']['reached'] is False
        assert c['output_artifacts']['output_index_exists'] is False
        assert c['identity']['build_rc'] == 0 and c['identity']['guard_pass'] is True
    ra = (R / 'logs' / 'refusal-analysis.txt').read_text()
    for token in ('refusal_kind=tag_credit', 'relaxation=none', 'stop_hist_credit_refused=0',
                  'tag_credit_refused=1', 'single_parent_postings=1804343303',
                  'max_single_parent_postings_fitting_budget=505439496',
                  'required_over_budget_bytes=2597807614'):
        assert token in ra, token
    # bound inputs unchanged
    b = (R / 'identity' / 'bound-inputs-before.txt').read_text()
    af = (R / 'identity' / 'bound-inputs-after.txt').read_text()
    assert b == af, 'bound inputs changed'
    # no leftover live processes claim
    assert (R / 'logs' / 'waiter.log').read_text().splitlines()[1] == 'arm_rc 1'
    print('W116_DEFAULT_FULL_100G_GATE_FAILED_TAG_CREDIT_REFUSAL '
          'identity=gitbf730027+dirtyfalse+bundle03d778df+binf316be77 '
          'command=ordinary_default_no_private_env_flags single_run=1 relaxation=none '
          'build_rc=0 guard=PASS run_rc=1 gnu_exit_status=1 helper_exit_status=75 '
          'refusal_kind=tag_credit required=3615526926 budget=1017719312 '
          'tag=3608686606 look_stop=6840320 window=1 single_parent_postings=1804343303 '
          'max_postings_fitting_budget=505439496 over_budget_bytes=2597807614 '
          'stop_hist_unit=3158016 stop_hist_unit_ok=1 stop_hist_credit_refused=0 '
          'credit_budget_le_approved=1 output_produced=0 pin=NONE cmp=NONE '
          'contexts=0/512 not_produced journal=absent m1=absent '
          'wires_run=not_reached w115_marker=not_reached(peak=None) '
          f"partial_wall_s={m['wall_epoch_s']} prep_s={m['prep_wall_s']} "
          f"view_s={m['view_total_s']:.3f} route_until_refusal_s={m['route_until_refusal_s']:.3f} "
          f"cpu_total_s={m['cpu_total_s']:.2f} avg_cores={m['avg_cores']:.2f} "
          f"maxrss_kib={m['maxrss_kib']} pss_peak_kib={m['pss_peak_kib']} "
          f"load_first_peak_last={m['load']['first']:.2f}/{m['load']['peak']:.2f}/{m['load']['last']:.2f} "
          'one_day_claimed=0 one_day_gap_s=NA '
          'gate=FAILED no_claim')


if __name__ == '__main__':
    main()
