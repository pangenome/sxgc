#!/usr/bin/env python3
"""W88: collect derived evidence from the 10 GB ordinary-default gate workdir."""
import glob, json, os, re, struct, subprocess
from pathlib import Path

R = Path(__file__).resolve().parents[1]
W = Path('/mnt/nvme1n1/erikg/w88/10g-default')
D = W / 'scratch' / '.xsa-pfp-d6838cbd65eff853'
RF = D / 'range-fragment-work' / 'range-fragment'
L = R / 'logs'
N = 512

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
for g in range(N):
    t = (RF / 'full' / f'range.{g}' / 'context.stderr').read_text()
    calls = [int(x) for x in re.findall(r'text_at_calls=(\d+)', t)]
    ok = 1 if ('SIDEBAND_TIME' in t and calls and all(c == 0 for c in calls)) else 0
    ctx.append(f"range={g} ok={ok} text_at_calls={calls[0] if calls else 'NA'}")
(L / 'contexts.txt').write_text('\n'.join(ctx) + '\n')

raw = unique = chunks = cbytes = 0
for g in range(N):
    p = RF / 'full' / f'range.{g}' / 'chi'
    h = open(p, 'rb').read(192)
    r, u = struct.unpack_from('<QQ', h, 40)
    (c,) = struct.unpack_from('<Q', h, 72)
    raw += r; unique += u; chunks += c; cbytes += p.stat().st_size
(L / 'chunks.txt').write_text(
    f"ranges={N} raw={raw} unique={unique} chunks={chunks} bytes={cbytes}\n")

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
for g in range(N):
    p = RF / 'fragments' / f'frag.{g}'
    fbytes += p.stat().st_size
    h = open(p, 'rb').read(264)
    assert h[:8] == b'XSBFRG01', (g, h[:8])
    (ver,) = struct.unpack_from('<Q', h, 8)
    vers[ver] = vers.get(ver, 0) + 1
    b, a, d, e = struct.unpack_from('<QQQQ', h, 208)
    blocks += b; m11 += a; m12 += d; m13 += e
(L / 'fragment-v3.txt').write_text(
    f"fragments={N} version3={vers.get(3,0)} fragment_bytes={fbytes} block_count={blocks} "
    f"m11_count={m11} m12_count={m12} m13_count={m13} m13_stage_dir_bytes={N*6144}\n")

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
state_empty = not [p for p in (RF / 'state').rglob('*') if p.is_file()]
range_scratch_empty = not any(list((RF / 'full' / f'range.{g}' / 'scratch').rglob('*')) for g in range(N))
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
    f"state_empty={state_empty}",
    f"range_scratch_empty={range_scratch_empty}",
    f"contexts_text_at_calls_zero={ctx_zero}/{N}",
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

print('evidence collected:', len(lines), 'columns', 'contexts_ok', ctx_zero)
print('\n'.join(checks))
print((L / 'fragment-v3.txt').read_text().strip())
print((L / 'chunks.txt').read_text().strip())
