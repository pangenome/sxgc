#!/usr/bin/env python3
"""Collect W116 combined 100 GB gate evidence after the W114 tag-credit refusal.

The run aborted during Route refine with PFP_ROUTE_REFINE_REFUSED kind=tag_credit
before plan/artifact production.  This collector copies the run/build logs and
records the exact refusal arithmetic, the produced prep columns, the absent
output/artifact inventory and the partial disk usage.  No relaxation.
"""
import json, re, struct, subprocess
from pathlib import Path

R = Path(__file__).resolve().parents[1]
ROOT = R.parents[3]
W = Path('/mnt/nvme1n1/erikg/w116/100g-default')
scratch_dirs = sorted((W / 'scratch').glob('.xsa-pfp-*'))
assert len(scratch_dirs) == 1, scratch_dirs
D = scratch_dirs[0]
RF = D / 'range-fragment-work' / 'range-fragment'
L = R / 'logs'
for p in (L, L / 'verify'):
    p.mkdir(parents=True, exist_ok=True)


def du(p):
    return int(subprocess.check_output(['du', '-sb', str(p)]).split()[0])


def col_line(rel):
    p = D / 'columns' / rel
    h = open(p, 'rb').read(64)
    magic = h[:8].decode('latin1')
    if rel == 'parse.u64':
        m, k, w = struct.unpack_from('<QQQ', h, 8)
        return f"columns/{rel}\t{p.stat().st_size}\tmagic={magic} m={m} k={k} width={w}"
    if rel == 'typemeta':
        k, m, n, tid, fw, sw = struct.unpack_from('<QQQQQQ', h, 8)
        return (f"columns/{rel}\t{p.stat().st_size}\tmagic={magic} k={k} m={m} n={n} "
                f"terminal_id={tid} freq_width={fw} stride_width={sw}")
    if rel == 'inverse':
        m, w = struct.unpack_from('<QQ', h, 8)
        return f"columns/{rel}\t{p.stat().st_size}\tmagic={magic} m={m} width={w}"
    return f"columns/{rel}\t{p.stat().st_size}"


lines = [col_line(r) for r in ('parse.u64', 'typemeta', 'inverse', 'vocab', 'histogram')]
(L / 'columns.txt').write_text('\n'.join(lines) + '\n')

# columns identity from checkpoint.journal vs W113/W92 records
W113R = ROOT / 'gates/receipts/pfp-scale/one-day-combined-100g-w113'
w113_cols = json.loads((W113R / 'logs' / 'journal.json').read_text())['identity']['columns']
ck = (D / 'checkpoint.journal').read_text(errors='replace')
stage_cols = {}
for line in ck.splitlines():
    if line.startswith('PFP_STAGE\t'):
        parts = line.split('\t')
        if parts[1] in ('parse', 'leaf.2', 'lift.1', 'rank', 'vocab'):
            stage_cols[parts[1]] = line
col_checks = {
    'parse.u64': {'sha256': '0c8ee022df709f35b46e6c1c5d4e82950c844919b98f4ad20a4c7b6345f79e74', 'bytes': 12725338016},
    'typemeta': {'sha256': '6858f6286d8b3241bc534ab6dfb84c16603a0b88f0c87b06922d18baf571e5da', 'bytes': 18563165389},
    'inverse': {'sha256': '30ae91c288d26d944b0d95befe70f5d818638292811f99a55a2c85c98196d880', 'bytes': 12725338016},
    'histogram': {'sha256': 'd8bd9ad36d4a847bb71fcf807cd5c094a700dded03eb8618e63325f6f9e264b9', 'bytes': 2048},
    'vocab': {'sha256': '64bfd881efb63686c22709ac62ec63172de7dd58a7f7aa84fa43c1101706975b', 'bytes': 117967420633},
}
cc_lines = []
for name, want in col_checks.items():
    p = D / 'columns' / name
    got_bytes = p.stat().st_size
    ref = w113_cols.get(name)
    ok = (got_bytes == want['bytes'] and ref and ref.get('sha256') == want['sha256'])
    cc_lines.append(f"column={name} bytes={got_bytes} expected_bytes={want['bytes']} "
                    f"w113_sha256={ref.get('sha256') if ref else None} "
                    f"checkpoint_sha256={want['sha256']} bytes_exact={int(got_bytes==want['bytes'])} "
                    f"sha_recorded_in_checkpoint={int(want['sha256'] in ck)} w113_match={int(ok)}")
(L / 'columns-check.txt').write_text('\n'.join(cc_lines) + '\n')

# absence inventory: artifacts expected from a completed gate
absent = []
for rel in ('out/index',
            'journal.json', 'groups.ndjson', 'range-plan.txt', 'ranges.txt', 'trailer',
            'state/m1-direct.ckpt', 'state/m1-direct.dir'):
    if rel == 'out/index':
        p = W / rel
    else:
        p = RF / rel
    absent.append(f"{rel} exists={int(p.exists())} bytes={p.stat().st_size if p.is_file() else 0}")
for d in ('full', 'fragments', 'carries', 'wires'):
    p = RF / d
    n = sum(1 for _ in p.rglob('*') if _.is_file()) if p.exists() else 0
    absent.append(f"range-fragment/{d} files={n}")
chi = len(list(RF.glob('full/range.*/chi'))) if (RF / 'full').exists() else 0
frag = len(list((RF / 'fragments').glob('frag.*'))) if (RF / 'fragments').exists() else 0
ctx = len(list(RF.glob('full/range.*/context.stderr'))) if (RF / 'full').exists() else 0
absent.append(f"chi_files={chi}")
absent.append(f"fragment_files={frag}")
absent.append(f"context_files={ctx}")
(L / 'absence-inventory.txt').write_text('\n'.join(absent) + '\n')

# refusal analysis
err = (L / 'arm-stderr.log').read_text(errors='replace') if (L / 'arm-stderr.log').exists() else ''
if not err:
    err = (W / 'logs' / 'arm-stderr.log').read_text(errors='replace')
rf_line = next(l for l in err.splitlines() if 'PFP_ROUTE_REFINE_REFUSED' in l)
rf = dict(t.split('=', 1) for t in rf_line.split()[1:] if '=' in t)
xsa_err = next(l for l in err.splitlines() if l.startswith('xsa: error:'))
st = (RF / 'logs' / 'stages.stderr').read_text(errors='replace')
vls = next(l for l in st.splitlines() if l.startswith('PFP_VIEW_PHASES '))
v = dict(t.split('=', 1) for t in vls.split()[1:] if '=' in t)
look_unit = 3682304  # PFP_ROUTE_LOOKAHEAD look_bytes (W113 and W116 linear formula team=256)
stop_hist_unit = int(rf['look_stop']) - look_unit
tag = int(rf['tag'])
required = int(rf['required'])
budget = int(rf['budget'])
postings = tag // 2
over_budget = required - budget
max_postings = (budget - int(rf['look_stop'])) // 2
over_postings = postings - max_postings
approved = 1017904976
an = [
    f"refusal_line={rf_line}",
    f"refusal_kind={rf['kind']}",
    f"refusal_required={required}",
    f"refusal_budget={budget}",
    f"refusal_fixed={rf['fixed']}",
    f"refusal_arrays={rf['arrays']}",
    f"refusal_team={rf['team']}",
    f"refusal_tag={tag}",
    f"refusal_look_stop={rf['look_stop']}",
    f"refusal_window={rf['window']} (single-parent window; win_load=1)",
    f"look_unit={look_unit} (team=256 lookahead lane state; == W113 look_bytes=3682304)",
    f"stop_hist_unit_derived={stop_hist_unit} (look_stop {rf['look_stop']} - look_unit {look_unit}); == approved 256*12336=3158016: {int(stop_hist_unit==3158016)}",
    f"tag_window_budget_constant={384<<20} (ROUTE_TAG_WINDOW_BYTES=384 MiB)",
    f"single_parent_postings={postings} (tag/2; tag even={int(tag%2==0)})",
    f"tag_over_384MiB_bytes={tag-(384<<20)}",
    f"max_single_parent_postings_fitting_budget={max_postings} ((budget-look_stop)/2)",
    f"postings_over_budget_cap={over_postings} (single parent / cap = {postings/max_postings:.4f}x)",
    f"required_over_budget_bytes={over_budget}",
    f"tag_plus_look_stop_eq_required={int(tag+int(rf['look_stop'])==required)}",
    f"credit_budget_le_approved_1017904976={int(budget<=approved)} (approved-budget={approved-budget})",
    f"stop_hist_credit_refused={int('kind=stop_hist_credit' in err)}",
    f"tag_credit_refused={int('kind=tag_credit' in err)}",
    f"w114_predicted_largest_parent_postings=389000000 (778 MB) ; actual/predicted={postings/389000000:.4f}x",
    f"w114_pre_gate_refusal_threshold_postings=505398824 (W113 credit 1017637968-look-stop); actual/threshold={postings/505398824:.4f}x",
    f"w113_mean_split_postings={173378553358/2315:.1f}; actual/mean={postings/(173378553358/2315):.4f}x",
    f"view_total_s={v['total_s']}",
    f"xsa_error={xsa_err}",
    "relaxation=none (no code/flag/env/alternate-path change, no credit increase, no rerun)",
]
(L / 'refusal-analysis.txt').write_text('\n'.join(an) + '\n')

# disk
disk = {}
for name in ('full', 'fragments', 'wires', 'carries', 'trailer', 'logs', 'state'):
    p = RF / name
    disk[name] = du(p) if p.exists() else 0
disk['work_total'] = du(RF)
disk['output'] = (W / 'out' / 'index').stat().st_size if (W / 'out' / 'index').exists() else 0
disk['columns_total'] = du(D / 'columns')
disk['scratch_total'] = du(D)
disk['retained_work_plus_output'] = disk['work_total'] + disk['output']
(L / 'disk-usage.txt').write_text('\n'.join(f"{k} {v}" for k, v in disk.items()) + '\n')

# copy run/monitor logs and identity guard into the receipt
for name in ('arm-rc.txt','arm-stderr.log','arm-stdout.log','arm-time.txt',
             'start-epoch.txt','end-epoch.txt','start-utc-arm.txt','end-utc-arm.txt',
             'host-before-utc.txt','host-after-utc.txt','load-before-arm.txt','load-after-arm.txt',
             'mem-before-arm.txt','mem-after-arm.txt','free-before-arm.txt','free-after-arm.txt',
             'time-before-arm.txt','time-after-arm.txt','samples.tsv','pss-samples.tsv',
             'processes-before-arm.txt','processes-after-arm.txt','pids-captured.txt',
             'nproc.txt','waiter.log','wrapper.pid','time-taskset.pid','sampler.pid',
             'pss_sampler.pid','waiter.pid','sampler.err','pss_sampler.err','waiter.err',
             'command.sh'):
    src = W / 'logs' / name
    if src.is_file():
        (L / name).write_bytes(src.read_bytes())
if (R / 'identity' / 'default-fast-stack-guard.log').is_file():
    (L / 'default-fast-stack-guard.log').write_bytes((R / 'identity' / 'default-fast-stack-guard.log').read_bytes())

for src, dst in (
    (RF / 'logs' / 'stages.stderr', L / 'stages.stderr'),
    (RF / 'logs' / 'stages.stdout', L / 'stages.stdout'),
    (D / 'errors.log', L / 'errors.log'),
    (D / 'checkpoint.journal', L / 'checkpoint.journal'),
):
    if src.exists():
        dst.write_bytes(src.read_bytes())

feat_prefixes = (
    'PFP_GATHER', 'PFP_PARSE', 'PFP_ID_PARSE', 'PFP_LIFT', 'PFP_VOCAB', 'XSA_SHAPE',
    'PFP_VIEW_SCRATCH', 'PFP_VIEW_PHASES', 'RANGE_NATIVE_PLAN_CAPACITY',
    'PFP_WIDE_LANE_POLICY', 'PFP_POSTING_NOTE', 'PFP_FD_LIMIT', 'PFP_PAYLOAD',
    'PFP_ROWS_FLOOR', 'PFP_ROUTE_CONSTRUCTION_POLICY', 'PFP_ROUTE_REFINE_REFUSED',
    'PFP_ROUTE_LOOKAHEAD', 'PFP_ROUTE_PARALLEL', 'PFP_ROUTE_OCCUPANCY',
    'PFP_ROUTE_DIRECTORY', 'RANGE_FRAG_ROUTE_BUILD', 'RANGE_FRAG_ROUTE_PHASES',
    'KEY_GROUP_MARKER', 'ONE_EXPANSION_GRID', 'RANGE_FRAG_JOB_PIPELINE',
)
src_lines = []
for name in ('arm-stderr.log', 'stages.stderr', 'errors.log'):
    p = L / name
    if p.is_file():
        src_lines += p.read_text(errors='replace').splitlines()
feat = [l for l in src_lines if any(l == p or l.startswith(p) for p in feat_prefixes)]
(L / 'features-w92-w116.txt').write_text('\n'.join(feat) + '\n')

# source markers (merged lanes + refusing code sites)
markers = [
    ('W114 stop divergence histograms (credit)', 'xsa/runtime/rolling/finite_route64.hpp',
     ['STOP_HIST_K=3', 'StopLaneHist', 'stop_hist_unit=', 'kind=stop_hist_credit']),
    ('W114 bounded-window side array (credit)', 'xsa/runtime/rolling/finite_route64.hpp',
     ['ROUTE_TAG_WINDOW_BYTES=U(384)<<20', 'ROUTE_TAG_MAX_LEFF=255', 'win_tag_bytes',
      'tag_peak=', 'route_tag', 'kind=tag_credit', 'enc_cap', 'PFP_ROUTE_REFINE_REFUSED kind=tag_credit']),
    ('W114 one-parent window rule', 'xsa/runtime/rolling/finite_route64.hpp',
     ['if(take && Big(acc)+Big(need)>Big(ROUTE_TAG_WINDOW_BYTES))break']),
    ('W115 key-group marker credit', 'xsa/runtime/rolling/finite_emit64.hpp',
     ['GROUP_MARKER_BITS_PER_SLOT=1', 'GROUP_MARKER_MAX_BYTES_POOL=707355168',
      'GROUP_MARKER_MAX_BYTES_PER_LANE=2763107', 'struct GroupMarker', 'struct MarkerBuffer',
      'struct MarkerPool', 'struct MarkerCredit', 'KEY_GROUP_MARKER_REFUSED']),
    ('W115 job-pipeline marker pool', 'xsa/runtime/pfp/job_order_pipeline.hpp',
     ['allocate_pool', 'KEY_GROUP_MARKER path=pool', 'key_group_marker_pool_bytes',
      'key_group_marker_peak_bytes']),
    ('W113 baseline default path', 'xsa/runtime/pfp/range_fragment.cpp',
     ['RANGE_FRAG_M1_DIRECT', 'grow_row_pipe', 'defer_witness']),
]
src_out = []
for label, rel, needles in markers:
    q = ROOT / rel
    txt = q.read_text(errors='replace') if q.is_file() else ''
    found = [n for n in needles if n in txt]
    src_out.append(f"{label} file={rel} present={int(bool(found))} "
                   f"markers={','.join(found) if found else 'NONE'}")
rem = ROOT / 'xsa/tests/key_group_marker_test.cpp'
src_out.append(f"W115 marker unit test file=xsa/tests/key_group_marker_test.cpp present={int(rem.is_file())} "
               f"markers={'KEY_GROUP_MARKER_TEST_PASS' if rem.is_file() and 'KEY_GROUP_MARKER_TEST_PASS' in rem.read_text(errors='replace') else 'NONE'}")
(L / 'source-markers-w84-w115.txt').write_text('\n'.join(src_out) + '\n')

print('evidence collected; refusal:', rf_line)
print('\n'.join(an))
print('\n'.join(cc_lines))
print('\n'.join(absent))
print((L / 'disk-usage.txt').read_text().strip())
