#!/usr/bin/env python3
"""Measure the storage traffic one `xsa build --pfp` arm causes, per corpus byte.

Qualification instrument only: it drives the ordinary installed builder, samples
the builder's PROCESS TREE from /proc every --interval seconds, and reports
read amplification = read_bytes / corpus_bytes. It never rebuilds, never reads
the product except to size it, and never gates on the numbers.

  python3 gates/pfp_io_amplification.py XSA RAW MAP OUTDIR --grant 48G \
      --threads 8 --shards 1 [--interval 2] [--cpus 36-43] [--timeout S]

Why the tree and not one pid: `xsa build --pfp` execs helper binaries from
~/.cache/xsa/<key>/ (pfp_parse, pfp_rows, xsa_finish), each in several threads.
The corpus touches happen in the helpers, so a single-pid sample would report
almost nothing. /proc/<pid>/io counters are per task and NOT inherited across
fork, so a helper's counter starts at zero: the tree total sums each
thread-group's last observed counter. A helper that is born and exits entirely
between two samples is invisible to that sum; the cgroup io.stat delta (when the
arm runs inside a scope) is reported beside it as the cross-check.

WHAT THE NUMBER IS. read_bytes is "bytes the block layer fetched on behalf of
this cgroup/process" - page-cache fills included, so re-reading a file that
stayed resident costs nothing, and a page-cache miss costs a device read. The
same counters do not see every path equally: a mmap fault on a cold page may or
may not be attributed here depending on the kernel path, and reads served from
another cgroup's cached pages do not appear at all. So the figure is STORAGE
BYTES THIS PROCESS CAUSED TO BE READ - evidence about locality and refaulting -
not a purity claim about how many bytes were physically transferred.

stdout is exactly ONE machine-readable JSON line; the human summary is stderr.
The same JSON (pretty, plus the sample series) is written to OUTDIR.
Exit status: 0 when the build succeeded (whatever the IO numbers), 1 when the
build itself failed, timed out, or produced no index.
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess as sp
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PAGE = 4096


def parse():
    a = argparse.ArgumentParser(description='read-amplification instrument for one PFP build arm')
    a.add_argument('xsa', help='builder binary to drive')
    a.add_argument('raw', help='corpus bytes (unchanged input)')
    a.add_argument('map', help='XSEP document map directory (seps.bin)')
    a.add_argument('outdir', help='receipt directory; created if absent')
    a.add_argument('--grant', required=True, help='-m sort-memory grant, e.g. 48G / 2G / 2048M')
    a.add_argument('--threads', type=int, default=8, help='-j sort workers')
    a.add_argument('--shards', type=int, default=1, help='--shards (the instrument always passes it)')
    a.add_argument('--interval', type=float, default=2.0, help='sample period in seconds')
    a.add_argument('--cpus', default='', help='optional CPU list ("36-43") applied to the build tree')
    a.add_argument('--timeout', type=float, default=0.0, help='kill the arm after this many seconds (0: no limit)')
    a.add_argument('--label', default='', help='name recorded in the receipt')
    return a.parse_args()


def grant_bytes(text):
    m = re.fullmatch(r'\s*(\d+)\s*([KMGTP]?)i?[Bb]?\s*', text)
    if not m:
        raise SystemExit(f'unparsable grant {text!r}; use e.g. 48G')
    return int(m.group(1)) * 1024 ** 'BKMGTP'.index(m.group(2).upper() or 'B')


def cpuset(text):
    out = set()
    for part in text.split(','):
        part = part.strip()
        if not part:
            continue
        lo, _, hi = part.partition('-')
        out.update(range(int(lo), int(hi or lo) + 1))
    return sorted(out)


def proc_children(pid):
    try:
        text = Path(f'/proc/{pid}/task/{pid}/children').read_text()
    except OSError:
        return []
    return [int(x) for x in text.split()]


def tree(root):
    """Every live descendant pid of root (threads included; deduped by tgid later)."""
    seen, stack = set(), [root]
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        stack.extend(proc_children(pid))
    return sorted(seen)


def sample_pid(pid):
    """One live process: tgid, state, faults, RSS, cumulative io. None when it vanished."""
    try:
        stat = Path(f'/proc/{pid}/stat').read_text()
        status = Path(f'/proc/{pid}/status').read_text()
        io = Path(f'/proc/{pid}/io').read_text()
    except OSError:
        return None
    after = stat[stat.rindex(')') + 2:].split()  # field 3 onwards
    fields = {}
    for line in status.splitlines():
        key, _, rest = line.partition(':')
        if key in ('Tgid', 'VmRSS', 'VmHWM'):
            fields[key] = int(rest.split()[0]) * (1024 if key != 'Tgid' else 1)
    counters = {}
    for line in io.splitlines():
        key, _, rest = line.partition(':')
        if key in ('read_bytes', 'write_bytes', 'rchar', 'wchar'):
            counters[key] = int(rest.strip())
    return dict(tgid=fields.get('Tgid', pid), state=after[0],
                minflt=int(after[7]), majflt=int(after[9]),
                rss=fields.get('VmRSS', 0), hwm=fields.get('VmHWM', 0), **counters)


def cgroup_dir():
    """This process's cgroup v2 directory, when the arm runs inside a scope."""
    try:
        rel = Path('/proc/self/cgroup').read_text().strip().split('::', 1)[1]
    except (OSError, IndexError):
        return None
    d = Path('/sys/fs/cgroup') / rel.lstrip('/')
    return d if d.is_dir() else None


def cgroup_io(d):
    """Sum rbytes/wbytes over every device the cgroup touched (covers exited helpers)."""
    if d is None:
        return None
    try:
        text = (d / 'io.stat').read_text()
    except OSError:
        return None
    totals = {'rbytes': 0, 'wbytes': 0}
    for line in text.splitlines():
        for token in line.split()[1:]:  # [1:] skips "maj:min"
            key, _, value = token.partition('=')
            if key in totals:
                totals[key] += int(value)
    return totals


def main():
    a = parse()
    xsa, raw, docs, outdir = (Path(v).resolve() for v in (a.xsa, a.raw, a.map, a.outdir))
    for path in (xsa, raw, docs):
        if not path.exists():
            raise SystemExit(f'missing input: {path}')
    outdir.mkdir(parents=True, exist_ok=True)
    scratch, out = outdir / 'scratch', outdir / 'index.sxi2'
    # The outdir belongs to this arm: a stale scratch would let the build resume
    # instead of re-reading, and a stale product would make the builder refuse the
    # run. A measurement must be repeatable into the same directory.
    if scratch.exists():
        shutil.rmtree(scratch)
    if out.exists():
        out.unlink()
    scratch.mkdir(mode=0o700)
    corpus_bytes = raw.stat().st_size
    grant = grant_bytes(a.grant)
    cpus = cpuset(a.cpus)
    if cpus:
        os.sched_setaffinity(0, cpus)
    binary_digest = sp.run(['sha256sum', str(xsa)], capture_output=True, text=True).stdout.split()[0] \
        if shutil.which('sha256sum') else ''
    cmd = [str(xsa), 'build', '--pfp', str(raw), '--docs-map', str(docs), '-T', str(scratch),
           '-j', str(a.threads), '-m', a.grant, '--shards', str(a.shards), '-v', '-o', str(out)]

    # per-thread-group totals: counters are monotone within a task, so the last
    # observation per tgid is that tgid's contribution.
    groups, series = {}, []
    peak_tree_rss = 0
    cg = cgroup_dir()
    # the cgroup delta is a cross-check for helpers that exit between samples; it needs the
    # cgroup v2 io controller (an io.stat file), which a --user scope does not always expose.
    cg_before, cg_peak_mem = cgroup_io(cg), None
    early = late = None
    start = datetime.now(timezone.utc)
    t0 = time.monotonic()
    last_tick = None
    state_hist = {}
    d_samples = d_tree_samples = samples = 0
    timed_out = False
    # samples are flushed per tick: a run killed by the wall clock still leaves the
    # trace (read_bytes is cumulative, so amplification-so-far is readable at any tick).
    sample_log = (outdir / 'samples.jsonl').open('w', buffering=1)
    with (outdir / 'build.log').open('wb') as log:
        p = sp.Popen(cmd, stdout=log, stderr=log, start_new_session=True)
        while True:
            pid, status, usage = os.wait4(p.pid, os.WNOHANG)
            if pid:
                p.returncode = os.waitstatus_to_exitcode(status)
                break
            now = time.monotonic()
            if a.timeout and now - t0 > a.timeout:
                timed_out = True
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
                usage = os.wait4(p.pid, os.WNOHANG)[2]
                p.returncode = -9
                break
            seen, tree_rss = {}, 0
            for pid_ in tree(p.pid):
                s = sample_pid(pid_)
                if s is None:
                    continue
                total = groups.setdefault(s['tgid'], dict(read_bytes=0, write_bytes=0, rchar=0, wchar=0,
                                                          minflt=0, majflt=0))
                for k in total:
                    total[k] = max(total[k], s[k])
                seen[s['tgid']] = s
                tree_rss += s['rss']
            root_state = seen.get(p.pid, {}).get('state', '?')
            any_d = any(s['state'] == 'D' for s in seen.values())
            peak_tree_rss = max(peak_tree_rss, tree_rss)
            read_now = sum(g['read_bytes'] for g in groups.values())
            write_now = sum(g['write_bytes'] for g in groups.values())
            rate = None
            if last_tick is not None and now > last_tick[0]:
                rate = (read_now - last_tick[1]) / (now - last_tick[0]) / 2 ** 20
            last_tick = (now, read_now)
            samples += 1
            d_samples += root_state == 'D'
            d_tree_samples += any_d
            state_hist[root_state] = state_hist.get(root_state, 0) + 1
            if early is None and rate is not None:  # first computable rate, not the pre-tick None
                early = (now - t0, rate)
            late = (now - t0, rate)
            series.append(dict(sec=round(now - t0, 3), root_state=root_state, any_d=any_d,
                               tgids=len(seen), tree_rss_bytes=tree_rss,
                               read_bytes=read_now, write_bytes=write_now,
                               read_mb_s=None if rate is None else round(rate, 2)))
            if series[-1]['read_mb_s'] is not None:
                series[-1]['read_mb_s'] = max(series[-1]['read_mb_s'], 0.0)
            sample_log.write(json.dumps(series[-1]) + '\n')
            time.sleep(a.interval)
    sample_log.close()
    wall = time.monotonic() - t0
    end = datetime.now(timezone.utc)
    read_total = sum(g['read_bytes'] for g in groups.values())
    write_total = sum(g['write_bytes'] for g in groups.values())
    rates = [s['read_mb_s'] for s in series if s['read_mb_s'] is not None]
    cg_after = cgroup_io(cg)
    if cg is not None:
        try:
            cg_peak_mem = int((cg / 'memory.peak').read_text())
        except (OSError, ValueError):
            cg_peak_mem = None
    cg_read = cg_write = None
    if cg_before and cg_after:
        cg_read, cg_write = cg_after['rbytes'] - cg_before['rbytes'], cg_after['wbytes'] - cg_before['wbytes']
    ok = p.returncode == 0 and out.exists()
    log_tail = (outdir / 'build.log').read_text(errors='replace')[-2000:] if not ok else ''

    def amp(n):
        return None if n is None else round(n / corpus_bytes, 3)

    result = dict(
        label=a.label or outdir.name, ok=ok, exit=p.returncode, timed_out=timed_out,
        argv=cmd, xsa=str(xsa), xsa_sha256=binary_digest,
        raw=str(raw), corpus_bytes=corpus_bytes, map=str(docs), outdir=str(outdir),
        out_bytes=out.stat().st_size if out.exists() else None,
        grant=a.grant, grant_bytes=grant, threads=a.threads, shards=a.shards,
        affinity=sorted(os.sched_getaffinity(0)), interval_s=a.interval,
        wall_s=round(wall, 2), cpu_s=round(usage.ru_utime + usage.ru_stime, 2),
        utc_start=start.isoformat(), utc_closed=end.isoformat(),
        samples=samples, sample_span_s=round(series[-1]['sec'], 2) if series else 0.0,
        peak_tree_rss_bytes=peak_tree_rss, rss_over_grant=round(peak_tree_rss / grant, 3),
        cgroup_memory_peak_bytes=cg_peak_mem, cgroup=str(cg) if cg else None,
        read_bytes=read_total, write_bytes=write_total,
        read_amplification=amp(read_total), write_amplification=amp(write_total),
        cgroup_read_bytes=cg_read, cgroup_write_bytes=cg_write,
        cgroup_read_amplification=amp(cg_read), cgroup_write_amplification=amp(cg_write),
        minor_faults=sum(g['minflt'] for g in groups.values()),
        major_faults=sum(g['majflt'] for g in groups.values()),
        state_d_fraction=round(d_samples / samples, 4) if samples else None,
        state_d_fraction_tree_any=round(d_tree_samples / samples, 4) if samples else None,
        root_state_histogram=state_hist,
        read_rate_mb_s=dict(first=early[1] if early else None, last=late[1] if late else None,
                            max=max(rates) if rates else None,
                            mean=round(sum(rates) / len(rates), 2) if rates else None),
        busiest_sample=[dict(sec=s['sec'], root_state=s['root_state'], read_mb_s=s['read_mb_s'])
                        for s in sorted(series, key=lambda s: -(s['read_mb_s'] or -1.0))[:3]] if rates else None,
        phase_lines=[l for l in (outdir / 'build.log').read_text(errors='replace').splitlines()
                     if l.startswith(('PFP_', 'HEAD rows=', 'build --pfp:'))] if ok else [],
        clock='sampled outside the build tree every %gs; per-thread-group /proc/<pid>/io counters '
              '(last value per tgid); helpers born and finished between two samples are absent from '
              'read_bytes and present in cgroup_read_bytes' % a.interval,
        measure_is='storage bytes this process caused to be read, including page-cache fills; '
                   'not every path attributes equally (mmap faults may or may not appear) so this is '
                   'evidence of refaulting and locality, not a purity claim',
        grant_is='-m is the sort-array budget, NOT a cap on RSS; rss_over_grant is informational',
    )
    (outdir / 'io-amplification.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, sort_keys=True))

    h = sys.stderr
    print(f'IO AMPLIFICATION  {result["label"]}  -j {a.threads} -m {a.grant} --shards {a.shards}', file=h)
    print(f'  corpus        {corpus_bytes / 2**30:.3f} GiB  (read amplification denominator)', file=h)
    print(f'  wall          {wall:.1f} s  cpu {result["cpu_s"]:.1f} s  samples {samples} @ {a.interval:g}s', file=h)
    print(f'  peak tree RSS {peak_tree_rss / 2**30:.2f} GiB = {result["rss_over_grant"]:.2f}x the -m {a.grant} grant', file=h)
    print(f'  read_bytes    {read_total / 2**30:.2f} GiB  ->  READ AMPLIFICATION {result["read_amplification"]}x', file=h)
    print(f'  write_bytes   {write_total / 2**30:.2f} GiB  ->  write amplification {result["write_amplification"]}x', file=h)
    if cg_read is not None:
        print(f'  cgroup rbytes {cg_read / 2**30:.2f} GiB  ->  {result["cgroup_read_amplification"]}x '
              f'(cross-check, also counts helpers that exited between samples)', file=h)
    print(f'  state D       {100 * (result["state_d_fraction"] or 0):.1f}% of samples (driver pid), '
          f'{100 * (result["state_d_fraction_tree_any"] or 0):.1f}% (any process in the tree)', file=h)
    print(f'  read rate     first {result["read_rate_mb_s"]["first"]} / mean {result["read_rate_mb_s"]["mean"]}'
          f' / max {result["read_rate_mb_s"]["max"]} / last {result["read_rate_mb_s"]["last"]} MB/s', file=h)
    print(f'  faults        minflt {result["minor_faults"]} majflt {result["major_faults"]}', file=h)
    print('  caveat        read_bytes counts page-cache fills, and mmap faults may or may not be '
          'attributed: this is storage bytes this process caused to be read, not an IO purity claim.', file=h)
    if not ok:
        print(f'  BUILD FAILED exit={p.returncode} timed_out={timed_out}\n{log_tail}', file=h)
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
