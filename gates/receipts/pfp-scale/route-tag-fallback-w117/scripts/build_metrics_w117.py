#!/usr/bin/env python3
import json, hashlib, re, os
from pathlib import Path

ROOT = Path('/home/erikg/worktrees/sxgc/pi-worktree-993b9275-5a08-4649-9c27-c50c90e5c943-s0-0')
R = ROOT / 'gates/receipts/pfp-scale/route-tag-fallback-w117'
W117 = Path('/mnt/nvme1n1/erikg/w117')

def fields(line):
    return dict(tok.split('=', 1) for tok in line.split()[1:])

def line(log, prefix):
    ls=[s for s in log.splitlines() if s.startswith(prefix+' ')]
    return fields(ls[-1]) if ls else {}

def sha_of_file(p):
    if not Path(p).is_file(): return None
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def default_arm(tag):
    d = W117 / tag
    stages = (d / 'stages.stderr').read_text(errors='replace') if (d/'stages.stderr').is_file() else ''
    la = line(stages, 'PFP_ROUTE_LOOKAHEAD')
    pa = line(stages, 'PFP_ROUTE_PARALLEL')
    time_txt = (d/'time.txt').read_text(errors='replace') if (d/'time.txt').is_file() else ''
    def tv(name):
        m = re.search(rf'{name}[^\n]*?: ([0-9:.]+)', time_txt)
        return m.group(1) if m else None
    def hashfile(name):
        p=d/name
        return p.read_text().split()[0] if p.is_file() and p.read_text().split() else None
    def col_hashes():
        p=d/'columns.sha256'
        if not p.is_file(): return {}
        out={}
        for ln in p.read_text().splitlines():
            h,path=ln.split(None,1)
            out[Path(path).name]=h
        return out
    return {
        'rc': int((d/'rc.txt').read_text().split('rc=')[1].split()[0]) if (d/'rc.txt').is_file() else None,
        'index_sha256': hashfile('index.sha256'),
        'index_size': int((d/'index-size.txt').read_text().strip()) if (d/'index-size.txt').is_file() else None,
        'cmp_rc': int((d/'cmp-rc.txt').read_text().strip()) if (d/'cmp-rc.txt').is_file() else None,
        'plan_sha256': hashfile('plan.sha256'),
        'ranges_sha256': hashfile('ranges.sha256'),
        'trailer_sha256': hashfile('trailer.sha256'),
        'columns_sha256': col_hashes(),
        'scratch_bytes': int((d/'scratch-bytes.txt').read_text().split()[0]) if (d/'scratch-bytes.txt').is_file() else None,
        'wall': tv('Elapsed \\(wall clock\\) time \\(h:mm:ss or m:ss\\)'),
        'user_s': tv('User time \\(seconds\\)'),
        'sys_s': tv('System time \\(seconds\\)'),
        'load_before': (d/'load-before.txt').read_text().strip() if (d/'load-before.txt').is_file() else None,
        'load_after': (d/'load-after.txt').read_text().strip() if (d/'load-after.txt').is_file() else None,
        'lookahead': la,
        'parallel': pa,
        'resident_fallback': 'PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings' in stages,
        'fallback_lines': [s for s in stages.splitlines() if s.startswith('PFP_ROUTE_TAG_FALLBACK ')],
    }

def plan_arm(d):
    d=Path(d)
    stages=(d/'stderr.log').read_text(errors='replace') if (d/'stderr.log').is_file() else ''
    time_txt=(d/'time.txt').read_text(errors='replace') if (d/'time.txt').is_file() else ''
    m=re.search(r'Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([0-9:.]+)', time_txt)
    ph=line(stages,'PFP_RADIX_PHASES'); la=line(stages,'PFP_ROUTE_LOOKAHEAD'); pa=line(stages,'PFP_ROUTE_PARALLEL'); occ=line(stages,'PFP_ROUTE_OCCUPANCY'); nat=line(stages,'RANGE_NATIVE_SELF'); pl=line(stages,'RANGE_FRAG_PLAN')
    plan_sha=(d/'plan.sha256').read_text().split()[0] if (d/'plan.sha256').is_file() else None
    return {
        'rc': int((d/'rc.txt').read_text().split('rc=')[1].split()[0]) if (d/'rc.txt').is_file() else None,
        'plan_sha256': plan_sha,
        'plan_ranges': pl.get('ranges'), 'requested': pl.get('requested'), 'jobs': pl.get('jobs'),
        'wall': m.group(1) if m else None, 'wall_s': nat.get('wall_s'),
        'refine_s': ph.get('refine_s'), 'decode_s': ph.get('refine_decode_s'), 'encode_s': ph.get('refine_encode_s'),
        'decode_cpu_s': occ.get('refine_decode_cpu_s'), 'encode_cpu_s': occ.get('refine_encode_cpu_s'),
        'tag_peak': la.get('tag_peak'), 'tag_parents': la.get('tag_parents'), 'fallback_parents': la.get('fallback_parents'),
        'tag_windows': la.get('tag_windows'), 'fallback_windows': la.get('fallback_windows'),
        'credit_peak': pa.get('credit_peak'), 'credit_budget_min': pa.get('credit_budget_min'),
        'windows': pa.get('windows'), 'splits': pa.get('splits'),
        'load_before': (d/'load-before.txt').read_text().strip() if (d/'load-before.txt').is_file() else None,
        'load_after': (d/'load-after.txt').read_text().strip() if (d/'load-after.txt').is_file() else None,
    }

def mean(vals):
    xs=[float(v) for v in vals if v is not None]
    return sum(xs)/len(xs) if xs else None

pins = {
    '100m': default_arm('cand-100m'),
    '1g': default_arm('cand-1g'),
    '10g': default_arm('cand-10g'),
    'fallback_1g_credit_8388608': default_arm('fallback-1g'),
}
# attach artifact parity logs lines
for tag in ['100m','1g','10g','fallback-1g']:
    p=R/'logs/default'/f'artifact-parity-{tag}.log'
    if p.is_file():
        key={'fallback-1g':'fallback_1g_artifact_parity'}.get(tag,tag+'_artifact_parity')
        pins[key]=[ln.strip() for ln in p.read_text().splitlines()]

plan_1g = {arm:{str(p):plan_arm(R/'logs/plan-1g-pinned'/f'{arm}-{p}') for p in (1,2,3)} for arm in ('base','cand')}
plan_10g = {arm:{str(p):plan_arm(R/'logs/plan-10g'/f'{arm}-{p}') for p in (1,2)} for arm in ('base','cand')}
plan_fb = {
  '1g_credit_8388608': plan_arm(R/'logs/plan-fallback-1g'),
  '10g_credit_16777216': plan_arm(R/'logs/plan-fallback-10g'),
}

def arm_means(arms):
    out={}
    for k in ['refine_s','decode_s','encode_s','decode_cpu_s','encode_cpu_s','wall_s','credit_peak']:
        out[k]=mean([a[k] for a in arms.values()])
    return out

gates={}
for p in sorted((R/'logs/gates').glob('*.log')):
    gates[p.name]=[ln.strip() for ln in p.read_text(errors='replace').splitlines() if ln.strip()][-3:]

units={}
for p in sorted((R/'logs/units').glob('*.log')):
    lines=[ln.strip() for ln in p.read_text(errors='replace').splitlines() if ln.strip()]
    if p.name=='cargo-test.log':
        tail=[ln for ln in lines if ln.startswith('test result:') or ln.startswith('failures:')]
        tail += [ln.strip() for ln in lines if ln.strip().startswith('build_pfp::forward::tests::') or ln.strip().startswith('chain::tests::') or ln.strip().startswith('qlite::consult_tests::')]
        units[p.name]=tail[-12:]
    else:
        units[p.name]=lines[-2:]

ident={}
for name in ['version-cand.json','version-base-w116.json']:
    p=R/'identity'/name
    if p.is_file(): ident[name]=json.loads(p.read_text())
for name in ['binary.sha256','base-binary.sha256','bundle-cand.sha256','git-head.txt','git-status.txt','bundle-path.txt','load-before-build.txt']:
    p=R/'identity'/name
    if p.is_file() and (name!='version-cand.json'):
        ident[name]=p.read_text().strip()
btime=(R/'identity'/'build-cand.time.txt')
if btime.is_file():
    t=btime.read_text(errors='replace')
    m=re.search(r'Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([0-9:.]+)', t)
    ident['build_elapsed']=m.group(1) if m else None

# 100 GB arithmetic model from W116 failure and W114/W115 sizes
team=256; budget=1017719312; look=3682304; stop=3158016; look_stop=look+stop
encoder_floor=513*96 + 2*4160
window_growth_floor=3*513*48 + 6*513*256*80
tag_reserve=encoder_floor+window_growth_floor
tag_budget=budget-look_stop-tag_reserve
w116_parent=1804343303
metrics={
  'lane':'W117 route tag-array per-parent exact fallback',
  'base_main':'988632c8',
  'identity':ident,
  'pins':pins,
  'route_only_paired_1g_pinned_40cpu':{
    'arms':plan_1g,
    'base_mean':arm_means(plan_1g['base']),
    'cand_mean':arm_means(plan_1g['cand']),
    'plan_sha256_all':sorted({a['plan_sha256'] for arm in plan_1g.values() for a in arm.values()}),
  },
  'route_only_paired_10g_256cpu':{
    'arms':plan_10g,
    'base_mean':arm_means(plan_10g['base']),
    'cand_mean':arm_means(plan_10g['cand']),
    'plan_sha256_all':sorted({a['plan_sha256'] for arm in plan_10g.values() for a in arm.values()}),
  },
  'route_only_fallback_arms':plan_fb,
  'gates':gates,
  'units':units,
  'credit_fit_100gb_model':{
    'w116_refusal_budget':budget,
    'w116_refusal_fixed':56022512,
    'w116_refusal_arrays':1073741824,
    'w116_refusal_look_stop':look_stop,
    'w116_refusal_parent_postings':w116_parent,
    'w116_refusal_tag_bytes':2*w116_parent,
    'team':team,'look_unit':look,'stop_hist_unit':stop,
    'encoder_floor':encoder_floor,
    'window_growth_floor':window_growth_floor,
    'tag_reserve':tag_reserve,
    'tag_budget_at_w116_window':tag_budget,
    'max_single_parent_postings_taggable':tag_budget//2,
    'w116_parent_falls_back': 2*w116_parent > tag_budget,
    'stop_hist_preserved':True,
    'credit_increase':False,
  }
}
(R/'metrics'/'metrics.json').write_text(json.dumps(metrics, indent=1)+'\n')
print('wrote', R/'metrics/metrics.json')
