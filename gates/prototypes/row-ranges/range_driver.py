#!/usr/bin/env python3
"""Drive independent whole-job row ranges and compare against a sequential reference.

The job fixture is metadata + the step-1 bounded descriptor feed, never a row
spool.  A range is a half-open interval of whole jobs [lo,hi); jobs are already
finite-equality/run-aligned at production's planner boundaries, so no equality
class is split.  The concatenation of range fragments in job order must be the
single row-43 stream.

For each requested partition this driver:
  1. runs one sequential reference, resetting only per-range accounting;
  2. runs each range as an independent process (at most --workers at once),
     each recovering its exact incoming state from the one preceding job;
  3. requires every independent summary to equal the corresponding sequential
     reference summary (apart from the metadata-scan provenance fields);
  4. streams the fragments in job order into SHA-256, with no full-row spool.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import resource
import struct
import subprocess
import sys
import time

N = 100_000_503
ROWS = 100_000_504
ROW_BYTES = 1_200_006_048
ROW_SHA = 'a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3'
HEADER = struct.Struct('<8sQQQQQ')
JOB = struct.Struct('<QQQQQQIIBB6s')
assert JOB.size == 64


def sha_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def job_index(path):
    """Read O(jobs) metadata; never read the descriptor records."""
    entries = []
    with open(path, 'rb') as f:
        head = f.read(HEADER.size)
        magic, jobs, descriptors, n, m, k = HEADER.unpack(head)
        assert magic == b'RSJOBS1\0', magic
        for _ in range(jobs):
            off = f.tell()
            jd = JOB.unpack(f.read(JOB.size))
            band, d, rows, ap, al, depth, lo, hi, filt, exact, pad = jd
            entries.append({'offset': off, 'd': d, 'rows': rows, 'exact': exact})
            f.seek(d * 8, os.SEEK_CUR)
        assert f.read(1) == b''
    return {'jobs': jobs, 'descriptors': descriptors, 'n': n, 'm': m, 'k': k,
            'entries': entries, 'bytes': os.path.getsize(path)}


def balanced_ranges(entries, ranges, n):
    """Whole-job contiguous ranges balanced by exact job row mass."""
    jobs = len(entries)
    assert ranges >= 1
    ranges = min(ranges, jobs)
    bounds = [0]
    cumulative = 0
    j = 0
    for r in range(1, ranges):
        target = n * r // ranges
        # Stop at the first job boundary at or past this share.  Leave enough
        # jobs for the remaining ranges.
        while j < jobs and cumulative < target:
            cumulative += entries[j]['rows']
            j += 1
        left = ranges - r
        j = min(j, jobs - left)
        if j <= bounds[-1]:
            j = bounds[-1] + 1
        # Recompute after any clamp so the next target starts from the exact
        # prefix at the chosen job boundary.
        cumulative = sum(e['rows'] for e in entries[:j])
        bounds.append(j)
    bounds.append(jobs)
    assert len(bounds) == ranges + 1 and bounds[-1] == jobs
    assert all(a < b for a, b in zip(bounds, bounds[1:])), bounds
    return list(zip(bounds, bounds[1:]))


def run_timed(cmd, log_path, time_path, env, vm_bytes):
    def limit():
        if vm_bytes:
            resource.setrlimit(resource.RLIMIT_AS, (vm_bytes, vm_bytes))
    start = time.monotonic()
    with open(log_path, 'wb') as log:
        p = subprocess.run(['/usr/bin/time', '-f',
                            'wall=%e user=%U system=%S maxrss_KiB=%M',
                            '-o', str(time_path), *map(str, cmd)],
                           stdout=log, stderr=subprocess.STDOUT, env=env,
                           preexec_fn=limit if vm_bytes else None)
    wall = time.monotonic() - start
    if p.returncode:
        raise RuntimeError(f'rc={p.returncode}: {cmd}\nsee {log_path}\n' +
                           Path(log_path).read_text()[-3000:])
    return {'wall_s': wall, 'time': Path(time_path).read_text().strip()}


def decode_row(raw):
    p0, h0, tag = struct.unpack('<III', raw)
    return {'p': p0 | ((tag >> 9) & 2047) << 32,
            'h': h0 | ((tag >> 20) & 2047) << 32,
            'b': tag & 511}


def _merge_interior(a, b):
    if not a.get('interior_valid', False):
        return dict(b)
    if not b.get('interior_valid', False):
        return dict(a)
    return {'interior_valid': True,
            'interior_lcp': min(a['interior_lcp'], b['interior_lcp'])}


def summarize_runs(summaries):
    """Global run index/continuity and the exact row/run carry chain.

    A range summary's first/last run is local.  If a range consists of one
    local run and continues the previous range's byte, the true trailing run
    is the merge of the previous trailing run with this whole range.  Keeping
    head/top from the earlier run and tail/min-interior from both reconstructs
    that state exactly.  A multi-run range's last run starts inside itself and
    is already global.
    """
    total = 0
    out = []
    carry_chain = []
    trailing = None
    for i, s in enumerate(summaries):
        assert s['runs_local'] >= 1
        assert s['first_run']['byte'] == s['first_byte']
        assert s['last_run']['byte'] == s['last_byte']
        assert s['first_run']['rows'] > 0 and s['last_run']['rows'] > 0
        if i:
            prev = summaries[i - 1]
            continued = prev['last_byte'] == s['first_byte']
            at = out[-1]['first_run_global'] + prev['runs_local'] - (1 if continued else 0)
        else:
            continued = False
            at = 0
        total += s['runs_local']
        if i and continued:
            total -= 1
        assert s['row_base'] == (0 if i == 0 else summaries[i - 1]['row_base'] + summaries[i - 1]['rows'])
        out.append({'range': i, 'first_run_global': at,
                    'continues_previous_run': continued,
                    'boundary_fresh': not continued,
                    'rows': s['rows'], 'runs_local': s['runs_local']})
        if s['runs_local'] == 1 and continued:
            assert trailing is not None
            merged = dict(trailing)
            merged['rows'] = trailing['rows'] + s['first_run']['rows']
            merged['tail_position'] = s['first_run']['tail_position']
            merged.update(_merge_interior(trailing, s['first_run']))
            trailing = merged
        elif s['runs_local'] == 1:
            trailing = dict(s['first_run'])
        else:
            trailing = dict(s['last_run'])
        if i + 1 < len(summaries):
            nxt = summaries[i + 1]
            fresh = s['last_byte'] != nxt['first_byte']
            next_first_run = at + s['runs_local'] - (0 if fresh else 1)
            carry = {
                'range': i,
                'next_row_base': s['row_base'] + s['rows'],
                'next_previous_key': s['carry_out_key'],
                'next_previous_position': s['last_row']['p'],
                'next_run_base': next_first_run,
                'boundary_fresh': fresh,
                # GroupCarry-like row/run subset.  The sweep and sampling
                # arrays are deliberately not claimed here.
                'open_run': None if fresh else {
                    'byte': trailing['byte'], 'rows': trailing['rows'],
                    'head': trailing['head_position'],
                    'tail': trailing['tail_position'],
                    'top': trailing['top_lcp'],
                    'interior_valid': trailing.get('interior_valid', False),
                    'interior': trailing.get('interior_lcp', 0),
                },
            }
            assert carry['next_row_base'] == nxt['row_base']
            assert carry['next_run_base'] == out[-1]['first_run_global'] + s['runs_local'] - (0 if fresh else 1)
            carry_chain.append(carry)
    return {'ranges': out, 'runs_total': total, 'carry_chain': carry_chain}


def check_carry(summaries):
    assert summaries[0]['carry_in_key'] is None
    for i, s in enumerate(summaries):
        assert s['carry_out_key'] == s['last_group_key'], (i, 'last key')
        assert s['carry_out_position'] == s['last_row']['p'], (i, 'last position')
        assert s['first_row'] == {'p': s['first_run']['head_position'],
                                  'h': s['first_run']['top_lcp'],
                                  'b': s['first_byte']}
        assert s['last_row'] == {'p': s['last_run']['tail_position'],
                                  'h': s['last_row']['h'],
                                  'b': s['last_byte']}
        assert s['last_run']['rows'] <= s['rows']
        assert s['first_run']['rows'] <= s['rows']
        if i:
            prev = summaries[i - 1]
            assert s['carry_in_key'] == prev['carry_out_key'], (i, 'key carry')
            assert s['carry_in_position'] == prev['carry_out_position'], (i, 'position carry')


def compare_reference(got, ref, label):
    ignored = {'metadata_previous_job', 'metadata_previous_rows'}
    g = {k: v for k, v in got.items() if k not in ignored}
    r = {k: v for k, v in ref.items() if k not in ignored}
    if g != r:
        keys = sorted(set(g) | set(r))
        diff = {k: {'worker': g.get(k), 'reference': r.get(k)} for k in keys if g.get(k) != r.get(k)}
        raise AssertionError(f'{label}: summary differs from sequential reference: {diff}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--raw', type=Path, required=True)
    ap.add_argument('--columns', type=Path, required=True)
    ap.add_argument('--jobs', type=Path, required=True)
    ap.add_argument('--row-ranges', type=Path, required=True)
    ap.add_argument('--workers', type=int, required=True)
    ap.add_argument('--ranges', type=int, required=True)
    ap.add_argument('--work-dir', type=Path, required=True)
    ap.add_argument('--receipt-dir', type=Path)
    ap.add_argument('--expected-sha', default=ROW_SHA)
    ap.add_argument('--cpus', default='44-47')
    ap.add_argument('--vm-gib', type=int, default=4)
    ap.add_argument('--vm-mib', type=int, help='override --vm-gib for a lower-ceiling probe')
    ap.add_argument('--keep-fragments', action='store_true')
    ap.add_argument('--skip-reference', action='store_true',
                    help='only for debugging; normal runs always compare')
    ap.add_argument('--reference-from', type=Path,
                    help='reuse summaries from the same partition (same job fixture)')
    a = ap.parse_args()
    assert a.workers >= 1 and a.ranges >= 1
    vm_bytes = (a.vm_mib << 20) if a.vm_mib else ((a.vm_gib << 30) if a.vm_gib else 0)
    a.work_dir.mkdir(parents=True, exist_ok=True)
    ref_dir = a.work_dir / 'reference'
    frag_dir = a.work_dir / 'fragments'
    ref_dir.mkdir(exist_ok=True)
    frag_dir.mkdir(exist_ok=True)
    idx = job_index(a.jobs)
    n = idx['n']
    ranges = balanced_ranges(idx['entries'], a.ranges, n)
    spec = ','.join(f'{lo}-{hi}' for lo, hi in ranges)
    commands = []
    result = {
        'raw': str(a.raw), 'columns': str(a.columns), 'jobs_fixture': str(a.jobs),
        'jobs_fixture_bytes': idx['bytes'], 'jobs_fixture_sha256': sha_file(a.jobs),
        'jobs': idx['jobs'], 'descriptors': idx['descriptors'],
        'workers': a.workers, 'ranges': len(ranges),
        'requested_ranges': a.ranges, 'partition': ranges,
        'range_spec': spec, 'vm_gib': a.vm_gib, 'vm_mib': a.vm_mib, 'cpus': a.cpus,
        'row_ranges_binary_sha256': sha_file(a.row_ranges),
        'descriptor_bytes_per_row': idx['descriptors'] * 8 / (n + 1),
        'job_fixture_bytes_per_row': idx['bytes'] / (n + 1),
        'no_full_row_spool': True,
    }
    base_env = dict(os.environ, ROW_STREAM_JOBS=str(a.jobs),
                    ROW_STREAM_NO_CERTIFY='1', OMP_NUM_THREADS='1')
    # 1. One sequential pass for this exact partition, or its exact reuse.
    if a.reference_from:
        for p in sorted(a.reference_from.glob('range.*.json')):
            (ref_dir / p.name).write_text(p.read_text())
        result['reference_time'] = 'reused ' + str(a.reference_from)
    elif not a.skip_reference:
        env = dict(base_env, ROW_STREAM_JOB_RANGES=spec,
                   ROW_STREAM_SUMMARY_PREFIX=str(ref_dir / 'range'))
        cmd = ['taskset', '-c', a.cpus, a.row_ranges, a.raw, a.columns,
               a.work_dir / 'reference-unused.row43'] if a.cpus else [
                   a.row_ranges, a.raw, a.columns, a.work_dir / 'reference-unused.row43']
        commands.append({'reference': [str(x) for x in cmd], 'env': {
            'ROW_STREAM_JOB_RANGES': spec,
            'ROW_STREAM_SUMMARY_PREFIX': str(ref_dir / 'range')}})
        result['reference_time'] = run_timed(
            cmd, ref_dir / 'reference.log', ref_dir / 'reference.time', env,
            vm_bytes)
    # 2. Independent range processes.
    def one(i_lo_hi):
        i, (lo, hi) = i_lo_hi
        out = frag_dir / f'range.{i}.row43'
        summary = frag_dir / f'range.{i}.json'
        env = dict(base_env, ROW_STREAM_JOB_RANGE=f'{lo}:{hi}',
                   ROW_STREAM_SUMMARY=str(summary))
        cmd = ['taskset', '-c', a.cpus, a.row_ranges, a.raw, a.columns, out] \
            if a.cpus else [a.row_ranges, a.raw, a.columns, out]
        timing = run_timed(cmd, frag_dir / f'range.{i}.log',
                           frag_dir / f'range.{i}.time', env,
                           vm_bytes)
        return i, cmd, timing
    started = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
        launched = list(pool.map(one, enumerate(ranges)))
    result['parallel_wall_s'] = time.monotonic() - started
    commands.append({'workers': [[str(x) for x in cmd] for _, cmd, _ in launched]})
    result['worker_times'] = {str(i): t for i, _, t in launched}
    # 3. Exact per-range and whole-stream reconciliation.
    refs, gots = [], []
    for i, (lo, hi) in enumerate(ranges):
        ref = json.loads((ref_dir / f'range.{i}.json').read_text())
        got = json.loads((frag_dir / f'range.{i}.json').read_text())
        assert got['job_begin'] == lo and got['job_end'] == hi
        compare_reference(got, ref, f'range {i} jobs {lo}..{hi}')
        frag = frag_dir / f'range.{i}.row43'
        assert frag.stat().st_size == got['row_bytes'] == got['rows'] * 12
        with frag.open('rb') as f:
            first = f.read(12)
            f.seek(-12, os.SEEK_END)
            last = f.read(12)
        assert decode_row(first) == got['first_row']
        assert decode_row(last) == got['last_row']
        refs.append(ref)
        gots.append(got)
    check_carry(gots)
    run_info = summarize_runs(gots)
    h = hashlib.sha256()
    total_rows = total_bytes = 0
    for i, (lo, hi) in enumerate(ranges):
        with (frag_dir / f'range.{i}.row43').open('rb') as f:
            while b := f.read(1 << 20):
                h.update(b)
                total_bytes += len(b)
        total_rows += gots[i]['rows']
        assert gots[i]['row_base'] + gots[i]['rows'] == (
            gots[i + 1]['row_base'] if i + 1 < len(gots) else n + 1)
    digest = h.hexdigest()
    assert total_rows == n + 1, (total_rows, n + 1)
    assert total_bytes == 12 * (n + 1), total_bytes
    assert digest == a.expected_sha, (digest, a.expected_sha)
    if n == N:
        assert total_rows == ROWS and total_bytes == ROW_BYTES
        assert idx['jobs'] == 96 and idx['descriptors'] == 95_434_516
    result.update({
        'status': 'PASS', 'sha256': digest, 'rows': total_rows,
        'row_bytes': total_bytes, 'global_runs': run_info['runs_total'],
        'run_boundaries': run_info['ranges'],
        'row_carry_chain': run_info['carry_chain'],
        'reference_summaries': refs, 'worker_summaries': gots,
        'commands': commands,
        'fragment_bytes_total': total_bytes,
        'extra_row_spool_bytes': 0,
    })
    text = json.dumps(result, indent=2) + '\n'
    (a.work_dir / 'result.json').write_text(text)
    if a.receipt_dir:
        a.receipt_dir.mkdir(parents=True, exist_ok=True)
        (a.receipt_dir / 'result.json').write_text(text)
        for p in sorted(ref_dir.glob('range.*.json')):
            (a.receipt_dir / ('reference-' + p.name)).write_text(p.read_text())
        for p in sorted(frag_dir.glob('range.*.json')):
            (a.receipt_dir / ('worker-' + p.name)).write_text(p.read_text())
        (a.receipt_dir / 'command.json').write_text(json.dumps({
            'argv': sys.argv, 'range_spec': spec, 'workers': a.workers,
            'ranges': a.ranges, 'vm_gib': a.vm_gib, 'vm_mib': a.vm_mib, 'cpus': a.cpus}, indent=2) + '\n')
    print(f'PASS workers={a.workers} ranges={a.ranges} jobs={idx["jobs"]} '
          f'rows={total_rows} row_bytes={total_bytes} runs={run_info["runs_total"]} '
          f'sha256={digest} partition={ranges}')
    if not a.keep_fragments:
        for p in frag_dir.glob('range.*.row43'):
            p.unlink()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
