#!/usr/bin/env python3
"""Verify W107 Route optimization receipt: exact pins, plan parity, gates."""
import json, re, sys
from pathlib import Path

R = Path(__file__).resolve().parents[1]
L = R / 'logs'
failures = []


def read(p):
    return Path(p).read_text(errors='replace')


def check(ok, label):
    if not ok:
        failures.append(label)
    print(('ok   ' if ok else 'FAIL ') + label)


pins = {
    '100m': ('ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c', 91598584),
    '1g': ('5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b', 846903896),
    '10g': ('5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7', 7780454408),
}
for scale, (sha, size) in pins.items():
    for arm in ('base', 'cand'):
        tag = f'{arm}-{scale}'
        d = L / 'full' / tag
        got = read(d / 'index.sha256').split()[0]
        check(got == sha, f'{tag} pin exact')
        check(int(read(d / 'index-size.txt').strip()) == size, f'{tag} size exact')
        check(read(d / 'cmp-rc.txt').strip() == '0', f'{tag} external cmp_rc=0')
        check(read(d / 'rc.txt').strip() == 'rc=0', f'{tag} build rc=0')
        ph = read(d / 'route-phases.txt')
        check('RANGE_FRAG_ROUTE_PHASES' in ph and 'PFP_RADIX_PHASES' in ph,
              f'{tag} Route phases present')
    b = read(L / 'full' / f'base-{scale}' / 'plan.sha256').strip() \
        if (L / 'full' / f'base-{scale}' / 'plan.sha256').exists() else None
    c = read(L / 'full' / f'cand-{scale}' / 'plan.sha256').strip() \
        if (L / 'full' / f'cand-{scale}' / 'plan.sha256').exists() else None
    if b and c:
        check(b == c, f'{scale} range-plan byte-identical base vs cand')

PLAN10 = 'a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd'
PLAN1 = '2cafff0fb902cac74e8c72f444650a99aed8c1bc3c37ad960f64c6146a0877f8'
for scale, want in (('1g', PLAN1), ('10g', PLAN10)):
    for arm in ('base', 'cand'):
        p = L / 'full' / f'{arm}-{scale}' / 'plan.sha256'
        check(p.exists() and read(p).strip() == want, f'full {arm}-{scale} plan exact')
for tag in ('base-1', 'cand-1', 'base-2', 'cand-2'):
    r = read(L / 'plan-1g' / tag / 'result.txt')
    m = re.search(r'plan=([0-9a-f]+)', r)
    check(bool(m) and m.group(1) == PLAN1[:16], f'plan-1g {tag} plan prefix {PLAN1[:16]}')
shas = []
for tag in ('base-1', 'cand2-1', 'base-2', 'cand2-2'):
    r = read(L / 'plan-10g' / tag / 'result.txt')
    m = re.search(r'plan=([0-9a-f]+)', r)
    check(bool(m) and m.group(1) == PLAN10[:16], f'plan-10g {tag} plan prefix {PLAN10[:16]}')
    p = L / 'plan-10g' / tag / 'plan.sha256'
    if p.exists():
        shas.append(read(p).split()[0])
if shas:
    check(all(s == PLAN10 for s in shas), 'plan-10g plan sha exact base/cand')

# Default geometry and credit/plan counters must match between base and cand.
def fields(text, prefix):
    out = [s for s in text.splitlines() if s.startswith(prefix + ' ')]
    return dict(tok.split('=', 1) for tok in out[-1].split()[1:]) if out else {}


for tag in ('base-1', 'cand2-1', 'base-2', 'cand2-2'):
    st = read(L / 'plan-10g' / tag / 'stderr.log')
    par = fields(st, 'PFP_ROUTE_PARALLEL')
    check(par.get('mode') == 'lookahead' and par.get('fallback', '0') == '0',
          f'plan-10g {tag} lookahead default active')
    check(par.get('splits') == '173' and par.get('jobs') == '44288',
          f'plan-10g {tag} splits/jobs unchanged')
base_par = fields(read(L / 'plan-10g' / 'base-1' / 'stderr.log'), 'PFP_ROUTE_PARALLEL')
cand_par = fields(read(L / 'plan-10g' / 'cand2-1' / 'stderr.log'), 'PFP_ROUTE_PARALLEL')
for k in ('credit_budget_min', 'credit_peak', 'window', 'windows', 'waves', 'splits', 'jobs'):
    check(base_par.get(k) == cand_par.get(k), f'credit/plan geometry {k} identical')

# Gates
gates = {
    'route_lookahead.log': 'PASS route lookahead: plan_sha=c2811632afe97df19cde2368fdba438280eb62368bf1c876a509fd53fa172aa7',
    'parallel_route_refine.log': 'PASS parallel route refine gate: arms=15 checks=14 plan_sha=c2811632afe97df19cde2368fdba438280eb62368bf1c876a509fd53fa172aa7',
    'wide_lane_accounting_gate.log': 'PASS wide lane accounting gate: arms=16 checks=13 plan_sha=d7a7c4f02f503102c83644d90c18cc8cf7ded52d8c58e1b3fc78db6216ec75f0',
    'paged_parallel_construction_gate.log': 'PASS paged parallel construction gate: arms=28 checks=28 plan_sha=c2811632afe97df19cde2368fdba438280eb62368bf1c876a509fd53fa172aa7',
    'paged_construction_route_gate.log': 'PASS paged construction route gate: arms=18 checks=18 plan_sha=84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2',
    'paged_route_directory_gate.log': 'PASS paged route directory gate: arms=18 checks=18 plan_sha=84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2',
    'paged_capacity_arm_gate.log': 'PASS paged capacity arm gate: arms=8 checks=8 plan_sha=84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2',
    'default_fast_stack_guard.log': 'DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0',
}
for name, needle in gates.items():
    t = read(L / 'gates' / name)
    check(needle in t and 'rc=0' in t, f'gate {name}')

units = {
    'unit-route-read-staging.log': 'ROUTE_STAGING_TEST_PASS cases=8 batch_credit=ok tails=ok mapped=ok digits=ok memo=ok failures=0',
    'unit-wide-lane.log': 'WIDE_LANE_TEST_PASS comparisons=ok refusals=ok failures=0',
    'unit-paged-parallel.log': 'PAGED_PARALLEL_TEST_PASS checks=ok failures=0',
    'unit-paged-construction.log': 'PAGED_CONSTRUCTION_TEST_PASS bands=347 pages=6 checks=ok failures=0',
    'unit-paged-directory.log': 'PAGED_ROUTE_DIRECTORY_TEST_PASS bands=1247 pages=20 checks=ok failures=0',
}
for name, needle in units.items():
    t = read(L / 'gates' / name)
    check(needle in t and 'rc=0' in t, f'unit {name}')

# candidate source diff is limited to the Route header and its unit test
diff = read(R / 'identity' / 'source-diff.patch')
files = re.findall(r'^diff --git a/(\S+) b/', diff, re.M)
check(sorted(files) == ['xsa/runtime/rolling/finite_route64.hpp', 'xsa/tests/route_read_staging_test.cpp'],
      f'candidate diff files {files}')

if failures:
    print(f'W107_VERIFY_FAIL failures={len(failures)}')
    sys.exit(1)
print('W107_VERIFY_PASS pins=100m/1g/10g_exact plan_10g=exact gates=ok units=ok memo=ok')
