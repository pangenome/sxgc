#!/usr/bin/env python3
"""Collect derived W92 gate evidence from the run scratch directory."""
import json, re, struct, subprocess
from pathlib import Path

R = Path(__file__).resolve().parents[1]
W = Path('/mnt/nvme1n1/erikg/w92/100g-default')
D = W / 'scratch' / '.xsa-pfp-9664dd677c7f5b31'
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

ctx = []
for g in range(512):
    t = (RF / 'full' / f'range.{g}' / 'context.stderr').read_text()
    calls = [int(x) for x in re.findall(r'text_at_calls=(\d+)', t)]
    ok = 1 if ('SIDEBAND_TIME' in t and calls and all(c == 0 for c in calls)) else 0
    ctx.append(f"range={g} ok={ok} text_at_calls={calls[0] if calls else 'NA'}")
(L / 'contexts.txt').write_text('\n'.join(ctx) + '\n')

raw = unique = chunks = cbytes = 0
for g in range(512):
    p = RF / 'full' / f'range.{g}' / 'chi'
    h = open(p, 'rb').read(192)
    r, u = struct.unpack_from('<QQ', h, 40)
    (c,) = struct.unpack_from('<Q', h, 72)
    raw += r; unique += u; chunks += c; cbytes += p.stat().st_size
(L / 'chunks.txt').write_text(
    f"ranges=512 raw={raw} unique={unique} chunks={chunks} bytes={cbytes}\n")

carries = sorted((RF / 'carries').iterdir())
cbytes = sum(p.stat().st_size for p in carries)
names = [p.name for p in carries]
non_carry = [n for n in names if not re.fullmatch(r'carry\.\d+', n)]
(L / 'carries.txt').write_text(
    f"carries_files={len(carries)} carries_bytes={cbytes} expected_carry_bytes=4268032 "
    f"non_carry_names={non_carry[:5]} full_carry_any={any(n.startswith('full.') for n in names)} "
    f"chi_carry_any={any('chi-carry' in n for n in names)} "
    f"writer_carry_any={any('writer-carry' in n for n in names)}\n")

fbytes = blocks = m11 = m12 = m13 = 0
vers = {}
for g in range(512):
    p = RF / 'fragments' / f'frag.{g}'
    fbytes += p.stat().st_size
    h = open(p, 'rb').read(264)
    assert h[:8] == b'XSBFRG01', (g, h[:8])
    (ver,) = struct.unpack_from('<Q', h, 8)
    vers[ver] = vers.get(ver, 0) + 1
    b, a, d, e = struct.unpack_from('<QQQQ', h, 208)
    blocks += b; m11 += a; m12 += d; m13 += e
(L / 'fragment-v3.txt').write_text(
    f"fragments=512 version3={vers.get(3,0)} fragment_bytes={fbytes} block_count={blocks} "
    f"m11_count={m11} m12_count={m12} m13_count={m13} m13_stage_dir_bytes={512*6144}\n")

# W84/W91 direct m1 state: 96 B checkpoint + 16 B/block directory stage
ckpt_path = RF / 'state' / 'm1-direct.ckpt'
dir_path = RF / 'state' / 'm1-direct.dir'
state_files = sorted(p.name for p in (RF / 'state').iterdir()) if (RF / 'state').exists() else []
if ckpt_path.is_file():
    b = ckpt_path.read_bytes()
    assert len(b) == 96, len(b)
    vals = struct.unpack('<8sQQQQQQQQQQQ', b)
    magic = vals[0].decode('latin1')
    keys = ('version', 'range_count', 'runs_total', 'block_count', 'payload_bytes',
            'directory_bytes', 'direct_blocks', 'seam_blocks', 'm1_crc', 'directory_fnv')
    fields = dict(zip(keys, vals[1:11]))
    want = vals[11]
    chk = bytearray(b)
    chk[88:96] = b'\0' * 8
    h = 1469598103934665603
    for byte in chk:
        h ^= byte
        h = (h * 1099511628211) & 0xffffffffffffffff
    ckpt_line = (f"direct_m1_ckpt bytes={len(b)} magic={magic} version={fields['version']} "
                 f"range_count={fields['range_count']} runs_total={fields['runs_total']} "
                 f"block_count={fields['block_count']} payload_bytes={fields['payload_bytes']} "
                 f"directory_bytes={fields['directory_bytes']} "
                 f"direct_blocks={fields['direct_blocks']} seam_blocks={fields['seam_blocks']} "
                 f"m1_crc={fields['m1_crc']} directory_fnv={fields['directory_fnv']} "
                 f"checksum_ok={int(h == want)}")
else:
    ckpt_line = 'direct_m1_ckpt missing'
dir_bytes = dir_path.stat().st_size if dir_path.is_file() else 0
(L / 'direct-m1.txt').write_text(
    ckpt_line + '\n' +
    f"direct_m1_dir bytes={dir_bytes} state_files={state_files}\n")

j = json.loads((RF / 'journal.json').read_text())
recs = [json.loads(l) for l in (RF / 'groups.ndjson').read_text().splitlines()]
group_key_any = any('group' in e['record'] for e in recs)
chi_carry_any = any('chi_carry' in e['record'] for e in recs)
group_art = len(list(RF.glob('full/range.*/group')))
spool_bad = []
for pat in ('rows.*', 'sideband.*', '*.transport', '*.runs', '*.chi-*', '*.merge-tmp',
            '*.tmp', '*.temp', '*.tmp-range-fragment', '.route-dir-*', 'fold.spill.*'):
    hits = list(RF.rglob(pat))
    if hits:
        spool_bad.append(pat + ':' + str(len(hits)))
state_extra = [p.name for p in (RF / 'state').rglob('*')
               if p.is_file() and p.name not in ('m1-direct.ckpt', 'm1-direct.dir')] \
    if (RF / 'state').exists() else []
range_scratch_empty = not any(list((RF / 'full' / f'range.{g}' / 'scratch').rglob('*')) for g in range(512))
ctx_zero = sum(1 for l in ctx if l.endswith('text_at_calls=0'))
checks = [
    f"journal.format={j['format']}",
    f"journal.state={j['state']}",
    f"journal.writer_mode={j['writer_mode']}",
    f"journal.tail_contract={j['tail_contract']}",
    f"journal.groups_count={j['groups']['count']}",
    f"groups.ndjson.group_key_any={group_key_any}",
    f"groups.ndjson.chi_carry_any={chi_carry_any}",
    f"group_artifacts={group_art}",
    f"spool_bad={spool_bad}",
    f"state_extra={state_extra}",
    f"range_scratch_empty={range_scratch_empty}",
    f"contexts_text_at_calls_zero={ctx_zero}/512",
]
(L / 'journal-checks.txt').write_text('\n'.join(checks) + '\n')

disk = {}
for name in ('full', 'fragments', 'wires', 'carries', 'trailer', 'logs', 'state'):
    p = RF / name
    disk[name] = du(p) if p.exists() else 0
disk['work_total'] = du(RF)
disk['output'] = (W / 'out' / 'index').stat().st_size
disk['columns_total'] = du(D / 'columns')
disk['scratch_total'] = du(D)
disk['retained_work_plus_output'] = disk['work_total'] + disk['output']
(L / 'disk-usage.txt').write_text('\n'.join(f"{k} {v}" for k, v in disk.items()) + '\n')

# copy key run artifacts into the receipt logs for review
for src, dst in (
    (RF / 'logs' / 'stages.stderr', L / 'stages.stderr'),
    (RF / 'logs' / 'stages.stdout', L / 'stages.stdout'),
    (RF / 'logs' / 'assemble.stderr', L / 'assemble.stderr'),
    (RF / 'logs' / 'assemble.stdout', L / 'assemble.stdout'),
    (RF / 'logs' / 'fold.stderr', L / 'fold.stderr'),
    (RF / 'logs' / 'fold.stdout', L / 'fold.stdout'),
    (D / 'errors.log', L / 'errors.log'),
    (D / 'checkpoint.journal', L / 'checkpoint.journal'),
    (RF / 'journal.json', L / 'journal.json'),
    (RF / 'groups.ndjson', L / 'groups.ndjson'),
    (RF / 'range-plan.txt', L / 'range-plan.txt'),
    (RF / 'ranges.txt', L / 'ranges.txt'),
):
    if src.exists():
        dst.write_bytes(src.read_bytes())

# W84/W85/W87/W89/W90/W91 feature lines
feat_prefixes = (
    'RANGE_FRAG_M1_DEFER', 'RANGE_FRAG_M1_HOLD', 'RANGE_FRAG_M1_DIRECT',
    'RANGE_FRAG_M1_ADOPT', 'RANGE_FRAG_M1_REBUILD',
    'RANGE_FRAG_ROUTE_BUILD', 'RANGE_FRAG_ROUTE_PHASES', 'PFP_RADIX_PHASES',
    'PFP_RADIX ', 'PFP_ROUTE_OCCUPANCY', 'PFP_VIEW_PHASES', 'PFP_VIEW_SCRATCH',
    'RANGE_FRAG_JOB_PIPELINE', 'RANGE_FRAG_OVERLAP ', 'RANGE_FRAG_OVERLAP_PHASES',
    'RANGE_FRAG_WIRES ', 'RANGE_FRAG_WIRES_PHASES', 'RANGE_FRAG_RUN ',
    'RANGE_FRAG_SESSION_PHASES', 'PFP_WIRES_RUN_POLICY', 'PFP_WIRES_RUN_CERT',
    'ONE_EXPANSION_GRID ', 'ONE_EXPANSION_GRID_CERT',
    'RANGE_NATIVE_SELF', 'RANGE_NATIVE_SHARED_PLAN', 'RANGE_NATIVE_POOL',
    'RANGE_NATIVE_CAPACITY', 'RANGE_NATIVE_PLAN_CAPACITY',
    'BOUNDARY_CONCAT_PROFILE', 'BOUNDARY_ASSEMBLE_PROFILE',
)
src_lines = []
for name in ('arm-stderr.log', 'stages.stderr', 'assemble.stderr'):
    p = L / name
    if p.is_file():
        src_lines += p.read_text(errors='replace').splitlines()
for name in ('errors.log',):
    p = L / name
    if p.is_file():
        src_lines += p.read_text(errors='replace').splitlines()
feat = [l for l in src_lines if any(l == p or l.startswith(p) for p in feat_prefixes)]
(L / 'features-w84-w91.txt').write_text('\n'.join(feat) + '\n')


# source-level markers for the merged lanes (W84/W85/W87/W89/W90/W91 + W78/W87)
ROOT = R.parents[6]
markers = [
    ('W84/W91 direct m1 emitter', 'xsa/runtime/pfp/range_fragment.cpp',
     ['RANGE_FRAG_M1_DIRECT', 'DirectM1Stream', 'release_deferred', 'DIRECT_M1_REORDER_CREDIT']),
    ('W85 Route release window', 'xsa/runtime/rolling/finite_route64.hpp',
     ['PAYLOAD_MAP_RELEASE_BUDGET', 'decode_span_batch_map']),
    ('W85 release MADV_DONTNEED', 'xsa/runtime/rolling/finite_route_bits.hpp', ['MADV_DONTNEED']),
    ('W89 fastkey metadata', 'xsa/runtime/rolling/finite_emit64.hpp',
     ['KEY_META_MAX_PAYLOAD = 50', 'slot_cmp_known', 'slot_seam_known']),
    ('W89 word_for_span', 'xsa/runtime/rolling/raw_rank_view64.hpp', ['word_for_span']),
    ('W89 occupancy slot32', 'xsa/runtime/pfp/job_order_pipeline.hpp',
     ['std::min<U>(std::min<U>(nlanes, K), 32)']),
    ('W89 child pipe', 'xsa/runtime/pfp/range_fragment.cpp',
     ['grow_row_pipe', 'F_SETPIPE_SZ']),
    ('W90 packed rewrite', 'xsa/runtime/pfp/parse.cpp', ['pack_resolved_tape']),
    ('W90 lift count/route/finish', 'xsa/runtime/pfp/lift.cpp', ['offsets_range']),
    ('W90 batched finish', 'xsa/runtime/pfp/pages.hpp', ['finish']),
    ('W90 vocab raw-fd buffer', 'xsa/runtime/pfp/vocab_buckets.hpp', ['VocabBucket']),
    ('W90 hash fusion', 'xsa/src/build_pfp.rs', ['receipt_output_sha', 'VerifiedInputs']),
    ('W87 band-local fold lab', 'lean/BandLocalFold.lean', ['BandLocalFold']),
    ('W78 token prototype', 'xsa/src/token_build.rs', ['token-build']),
]
src_out = []
for label, rel, needles in markers:
    q = ROOT / rel
    txt = q.read_text(errors='replace') if q.is_file() else ''
    found = [n for n in needles if n in txt]
    src_out.append(f"{label} file={rel} present={int(bool(found))} "
                   f"markers={','.join(found) if found else 'NONE'}")
(L / 'source-markers-w84-w91.txt').write_text('\n'.join(src_out) + '\n')

print('evidence collected:', len(lines), 'columns', 'contexts_ok', ctx_zero)
print('\n'.join(checks))
print((L / 'fragment-v3.txt').read_text().strip())
print((L / 'chunks.txt').read_text().strip())
print((L / 'direct-m1.txt').read_text().strip())
