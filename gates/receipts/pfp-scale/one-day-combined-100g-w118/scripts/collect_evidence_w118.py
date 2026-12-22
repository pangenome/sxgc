#!/usr/bin/env python3
"""Collect derived W118 combined 100 GB gate evidence from the run scratch."""
import json, re, struct, subprocess
from pathlib import Path

R = Path(__file__).resolve().parents[1]
ROOT = R.parents[3]
W = Path('/mnt/nvme1n1/erikg/w118/100g-default')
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

# copy run/monitor logs and identity guard into the receipt
for name in ('arm-rc.txt','arm-stderr.log','arm-stdout.log','arm-time.txt',
             'start-epoch.txt','end-epoch.txt','start-utc-arm.txt','end-utc-arm.txt',
             'host-before-utc.txt','host-after-utc.txt','load-before-arm.txt','load-after-arm.txt',
             'mem-before-arm.txt','mem-after-arm.txt','free-before-arm.txt','free-after-arm.txt',
             'time-before-arm.txt','time-after-arm.txt','samples.tsv','pss-samples.tsv',
             'processes-before-arm.txt','processes-after-arm.txt','pids-captured.txt',
             'nproc.txt','waiter.log','wrapper.pid','time-taskset.pid','sampler.pid',
             'pss_sampler.pid','waiter.pid','sampler.err','pss_sampler.err','waiter.err'):
    src = W / 'logs' / name
    if src.is_file():
        (L / name).write_bytes(src.read_bytes())
if (R / 'identity' / 'default-fast-stack-guard.log').is_file():
    (L / 'default-fast-stack-guard.log').write_bytes((R / 'identity' / 'default-fast-stack-guard.log').read_bytes())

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

feat_prefixes = (
    'RANGE_FRAG_M1_DEFER', 'RANGE_FRAG_M1_HOLD', 'RANGE_FRAG_M1_DIRECT',
    'RANGE_FRAG_M1_ADOPT', 'RANGE_FRAG_M1_REBUILD',
    'RANGE_FRAG_ROUTE_BUILD', 'RANGE_FRAG_ROUTE_PHASES', 'PFP_RADIX_PHASES',
    'PFP_RADIX ', 'PFP_ROUTE_OCCUPANCY', 'PFP_VIEW_PHASES', 'PFP_VIEW_SCRATCH',
    'RANGE_FRAG_JOB_PIPELINE', 'RANGE_FRAG_OVERLAP ', 'RANGE_FRAG_OVERLAP_PHASES',
    'RANGE_FRAG_WIRES ', 'RANGE_FRAG_WIRES_PHASES', 'RANGE_FRAG_RUN ',
    'RANGE_FRAG_SESSION_PHASES', 'RANGE_FRAG_PLAN', 'RANGE_FRAG_RETAIN',
    'RANGE_FRAG_JOB_BOUNDARY', 'PFP_WIRES_RUN_POLICY', 'PFP_WIRES_RUN_CERT',
    'ONE_EXPANSION_GRID ', 'ONE_EXPANSION_GRID_CERT',
    'RANGE_NATIVE_SELF', 'RANGE_NATIVE_SHARED_PLAN', 'RANGE_NATIVE_POOL',
    'RANGE_NATIVE_CAPACITY', 'RANGE_NATIVE_PLAN_CAPACITY',
    'PFP_WIDE_LANE_POLICY', 'PFP_ROUTE_CONSTRUCTION', 'PFP_ROUTE_LOOKAHEAD',
    'PFP_ROUTE_PARALLEL', 'PFP_ROUTE_DIRECTORY',
    'BOUNDARY_CONCAT_PROFILE', 'BOUNDARY_ASSEMBLE_PROFILE', 'BOUNDARY_FULL_M5',
    'XSA_CHI_CHUNK_MERGE', 'XSA_CHI_CHUNKS_LAYOUT', 'XSA_CHI_UNION_EXTERNAL',
    'XSA_CHI_UNION_STREAM', 'XSA_CHI_UNION_SORTED', 'SXI2_PASS',
    'RANGE_FOLD_TRANSPORT', 'RANGE_FOLD ', 'BALANCED_FOLD ', 'REPAIR_LEDGER',
    'PFP_ROUTE_TAG_FALLBACK', 'PFP_ROUTE_REFINE_REFUSED', 'PFP_ROUTE_LOOKAHEAD',
    'PFP_ROUTE_PARALLEL', 'PFP_POSTING_NOTE', 'KEY_GROUP_MARKER', 'KEY_GROUP_MARKER_REFUSED',
    'RANGE_NATIVE_LANE_BUDGET', 'RANGE_FRAG_JOB_PIPELINE', 'RANGE_FRAG_JOB_BOUNDARY',
)
src_lines = []
for name in ('arm-stderr.log', 'stages.stderr', 'assemble.stderr'):
    p = L / name
    if p.is_file():
        src_lines += p.read_text(errors='replace').splitlines()
for name in ('errors.log', 'fold.stderr'):
    p = L / name
    if p.is_file():
        src_lines += p.read_text(errors='replace').splitlines()
feat = [l for l in src_lines if any(l == p or l.startswith(p) for p in feat_prefixes)]
(L / 'features-w92-w117.txt').write_text('\n'.join(feat) + '\n')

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
    ('W89 child pipe', 'xsa/runtime/pfp/range_fragment.cpp', ['grow_row_pipe', 'F_SETPIPE_SZ']),
    ('W90 packed rewrite', 'xsa/runtime/pfp/parse.cpp', ['pack_resolved_tape']),
    ('W90 lift count/route/finish', 'xsa/runtime/pfp/lift.cpp', ['offsets_range']),
    ('W90 batched finish', 'xsa/runtime/pfp/pages.hpp', ['finish']),
    ('W90 vocab raw-fd buffer', 'xsa/runtime/pfp/vocab_buckets.hpp', ['VocabBucket']),
    ('W90 hash fusion', 'xsa/src/build_pfp.rs', ['receipt_output_sha', 'VerifiedInputs']),
    ('W105 batched span lookup', 'xsa/runtime/rolling/raw_rank_view64.hpp', ['span_batch_offsets']),
    ('W105 batched planner visit', 'xsa/runtime/rolling/finite_emit_refine.hpp', ['span_batch', 'visit_batched']),
    ('W105 k2-first exact cached ties', 'xsa/runtime/rolling/finite_emit64.hpp',
     ['exact_sort_k12', 'EXACT_CACHE_MAX = 8192', 'exact_tie_sort']),
    ('W105 lazy singleton sideband', 'xsa/runtime/rolling/finite_emit64.hpp', ['key_ready']),
    ('W105 batched order_cached', 'xsa/runtime/bit6/one_expansion_grid.hpp', ['visit_batched']),
    ('W106 relaxed first-claim vocab', 'xsa/runtime/pfp/parse.cpp', ['claim_bit', 'popcount_bits']),
    ('W106 fixed-width load/store', 'xsa/runtime/pfp/columns.hpp', ['case 4: { uint32_t']),
    ('W106 worker-sized vocab sources', 'xsa/runtime/pfp/vocab_buckets.hpp', ['max_sources', 'base_sources']),
    ('W107 resolve memo', 'xsa/runtime/rolling/finite_route64.hpp', ['struct SpanMemo', 'memo.page']),
    ('W107 deterministic encode jobs', 'xsa/runtime/rolling/finite_route64.hpp',
     ['std::stable_sort(jobs.begin(),jobs.end()']),
    ('W108 fragment checksum pre-pass', 'xsa/runtime/pfp/range_fragment.cpp', ['next_fnv', 'verify_fnv']),
    ('W108 bulk m11/m12/m13 ingest', 'xsa/runtime/pfp/range_fragment.cpp', ['m11_buf', 'm13_buf']),
    ('W108 parallel chi validation', 'xsa/runtime/pfp/range_fragment.cpp',
     ['next_validate', 'workers_n = std::max<size_t>(1, std::min<size_t>(want, std::min<size_t>(nfrag, 64))']),
    ('W108 producer digest stamp reuse', 'xsa/src/build_pfp.rs',
     ['build_verified_single_output', 'published_product']),
    ('W108 producer verified sha', 'xsa/src/range_fragment.rs', ['PublishedProduct', 'struct FileStamp', 'verified_sha']),
    ('W108 concurrent in-memory fold/trailer', 'xsa/src/build_pfp.rs',
     ['finish_ref', 'write_trailer_bytes', 'durable_acc']),
    ('W108 concurrent fold borrow', 'xsa/src/ctx.rs', ['finish_ref']),
    ('W108 job-pipeline 512 KiB pipes', 'xsa/runtime/pfp/job_order_pipeline.hpp',
     ['grow_row_pipe(chi_writer.in)', 'grow_row_pipe(ctx.in)']),
    ('W110 GridAccum deferred witness', 'xsa/runtime/bit6/one_expansion_grid.hpp',
     ['defer_witness', 'WitnessRef', 'sweep_.s.rr_pos']),
    ('W110 cross-group span carry', 'xsa/runtime/bit6/one_expansion_grid.hpp',
     ['carry_next', 'next_key', 'known + 16']),
    ('W110 GridAccum tie scratch', 'xsa/runtime/bit6/one_expansion_grid.hpp',
     ['struct TieStream', 'struct Entry', 'homog_tie_block']),
    ('W110 deeper worker row pipe', 'xsa/runtime/pfp/job_order_pipeline.hpp',
     ['static constexpr U Q = 8', 'W110 raised Q 4 -> 8']),
    ('W110 fixed-width column loads', 'xsa/runtime/rolling/raw_rank_view64.hpp',
     ['W110: fixed-width column loads']),
    ('W110 group key span carry emit', 'xsa/runtime/rolling/finite_emit64.hpp',
     ['W110: keep the group key span']),
    ('W110 ctx inline sideband carry', 'xsa/src/ctx.rs',
     ['W110: the previous row', 'W110: `lcp_hint`', 'W110: caller already computed']),
    ('W110 m20 row frame lcp hint', 'xsa/src/build_pfp/m20.rs',
     ['W110: one bounded 1 MiB read buffer', 'W110: the row frame']),
    ('W111 dense next-page resolve', 'xsa/runtime/rolling/finite_route64.hpp',
     ['const bool dense=pages.base_ranks.empty()', 'pages.extra_page(stripe_base+page)']),
    ('W111 reusable lookahead scratch pools', 'xsa/runtime/rolling/finite_route64.hpp',
     ['void reset(U leff)', 'look_lane_pool', 'look_task_pool', 'Reusable bounded lookahead scratch']),
    ('W111 extra_page bit flag', 'xsa/runtime/rolling/finite_route_bits.hpp',
     ['bool extra_page(U page)']),
    ('W112 vocab parallel Phase A', 'xsa/runtime/pfp/vocab_buckets.hpp',
     ['chunk_occ', 'chunk_payload', 'source_counts(chunks*sources,0)', 'first_at(chunks*sources']),
    ('W112 lift parallel route/balanced waves', 'xsa/runtime/pfp/lift.cpp',
     ['U route_buf=std::min<U>(64<<20,memory/16)', 'view.offsets_range', 'const U per_wave=ceildiv(nonzero,U(workers))']),
    ('W112 lift default-init slab', 'xsa/runtime/pfp/pages.hpp',
     ['std::unique_ptr<IdPage[]> pages', 'never zero-filled']),
    ('W112 parallel ID packed decode', 'xsa/runtime/pfp/parse.cpp',
     ['std::make_unique_for_overwrite<U[]>(n)', 'materialize_vocab']),
    ('W112 raw digest overlap', 'xsa/src/build_pfp.rs',
     ['raw_hash = Some(std::thread::spawn', 'corpus_sha_pre', 'parse_inputs[0].1 = sha']),
    ('W112 fresh receipt digest reuse', 'xsa/src/build_pfp.rs',
     ['fresh=rank_tape', 'journal.adopt(&leaf', 'journal.adopt(&lift', 'Receipt::build_verified_single_output']),
    ('W87 band-local fold lab', 'lean/BandLocalFold.lean', ['BandLocalFold']),
    ('W114 stop divergence histograms (credit)', 'xsa/runtime/rolling/finite_route64.hpp',
     ['static constexpr unsigned STOP_HIST_K=3', 'const U stop_unit=U(team)*STOP_HIST_K*DIGITS*sizeof(Load)', 'kind=stop_hist_credit', 'struct StopLaneHist']),
    ('W114 bounded-window side array (credit)', 'xsa/runtime/rolling/finite_route64.hpp',
     ['static constexpr U ROUTE_TAG_WINDOW_BYTES=U(384)<<20', 'win_tag_enabled', 'tag_arena', 'win_tag_lane_off']),
    ('W117 per-parent exact fallback (credit)', 'xsa/runtime/rolling/finite_route64.hpp',
     ['PFP_ROUTE_TAG_FALLBACK', 'const U tag_reserve=', 'const U encoder_floor=', 'const U window_growth_floor=', 'fallback_parents', 'tag_parents', 'tag_windows', 'fallback_windows', 'action=exact']),
    ('W115 key-group marker credit', 'xsa/runtime/rolling/finite_emit64.hpp',
     ['static constexpr U GROUP_MARKER_MAX_SLOTS_PER_LANE=22104849ULL', 'static constexpr U GROUP_MARKER_MAX_BYTES_PER_LANE=2763107ULL', 'static constexpr U GROUP_MARKER_MAX_SLOTS_POOL=5658841344ULL', 'static constexpr U GROUP_MARKER_MAX_BYTES_POOL=707355168ULL', 'struct MarkerPool', 'struct MarkerCredit', 'KEY_GROUP_MARKER_REFUSED']),
    ('W115 job-pipeline marker pool', 'xsa/runtime/pfp/job_order_pipeline.hpp',
     ['allocate_pool', 'KEY_GROUP_MARKER path=pool', 'pool_marker']),
    ('W115 job-pipeline marker report', 'xsa/runtime/pfp/range_fragment.cpp',
     ['key_group_marker_pool_bytes', 'key_group_marker_peak_bytes']),
    ('W115 marker lane budget fields', 'xsa/runtime/rolling/finite_emit64.hpp',
     ['key_group_marker_bytes', 'key_group_marker_margin_slack', 'key_group_marker_slots']),
    ('W115 marker native capacity fields', 'xsa/runtime/pfp/range_native.cpp',
     ['key_group_marker_bytes', 'key_group_marker_slots']),
    ('W115 grid/expand marker consumption', 'xsa/runtime/bit6/one_expansion_grid.hpp',
     ['GroupMarker', 'next_start', 'seam_slots']),
]
src_out = []
for label, rel, needles in markers:
    q = ROOT / rel
    txt = q.read_text(errors='replace') if q.is_file() else ''
    found = [n for n in needles if n in txt]
    src_out.append(f"{label} file={rel} present={int(bool(found))} "
                   f"markers={','.join(found) if found else 'NONE'}")
(L / 'source-markers-w84-w117.txt').write_text('\n'.join(src_out) + '\n')
rem = ROOT / 'xsa/tests/key_group_marker_test.cpp'
(L / 'source-markers-w84-w117.txt').write_text(
    (L / 'source-markers-w84-w117.txt').read_text() +
    f"W115 marker unit test file=xsa/tests/key_group_marker_test.cpp present={int(rem.is_file())} "
    f"markers={'KEY_GROUP_MARKER_TEST_PASS' if rem.is_file() and 'KEY_GROUP_MARKER_TEST_PASS' in rem.read_text(errors='replace') else 'NONE'}\n")

print('evidence collected:', len(lines), 'columns', 'contexts_ok', ctx_zero)
print('\n'.join(checks))
print((L / 'fragment-v3.txt').read_text().strip())
print((L / 'chunks.txt').read_text().strip())
print((L / 'direct-m1.txt').read_text().strip())
