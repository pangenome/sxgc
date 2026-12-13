#!/usr/bin/env python3
"""wait4/rusage + per-thread schedstat sampler for the pfp row-funnel A/B.

This is a measurement harness, not product code.  It reports CPU time and
occupancy against the REQUESTED lane width L, storage bytes, faults, context
switches, and where the sampled thread chains are runnable or sleeping.  A
thread state is sampled from /proc/<pid>/task/<tid>/{stat,schedstat,wchan};
wait4 supplies the authoritative process CPU/fault/context-switch totals.

Usage (library):
    from pfp_funnel_sampler import measure
    row = measure(cmd, env, L=16, json_path=Path("run.json"), pin=None)
"""
import json
import os
from pathlib import Path
import time


def _read(path):
    try:
        return Path(path).read_text()
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return ""


def _stat(path):
    """state, utime ticks, stime ticks (fields 3/14/15 of proc stat)."""
    text = _read(path)
    if not text:
        return None
    close = text.rfind(")")
    if close < 0:
        return None
    fields = text[close + 1:].split()
    if len(fields) < 13:
        return None
    return fields[0], int(fields[11]), int(fields[12])


def _sched(path):
    text = _read(path).split()
    if len(text) < 3:
        return 0, 0
    return int(text[0]), int(text[1])


def _io(path):
    out = {}
    for line in _read(path).splitlines():
        key, _, value = line.partition(":")
        if value.strip().isdigit():
            out[key] = int(value)
    return out


def _ctx(path):
    out = {}
    for line in _read(path).splitlines():
        if line.startswith("voluntary_ctxt_switches:"):
            out["voluntary"] = int(line.split()[1])
        elif line.startswith("nonvoluntary_ctxt_switches:"):
            out["nonvoluntary"] = int(line.split()[1])
    return out


def _load():
    try:
        return [float(x) for x in Path("/proc/loadavg").read_text().split()[:3]]
    except OSError:
        return []


def measure(cmd, env, L, json_path=None, pin=None, interval=0.025, tag=None):
    cmd = [str(x) for x in cmd]
    if pin is not None:
        cpus = sorted(set(pin))
        assert len(cpus) == L, (len(cpus), L)
        def place():
            os.sched_setaffinity(0, set(cpus))
    else:
        place = None
    stderr_path = Path(str(json_path) + ".stderr") if json_path else None
    stdout_path = Path(str(json_path) + ".stdout") if json_path else None
    out = open(stdout_path, "wb") if stdout_path else open(os.devnull, "wb")
    err = open(stderr_path, "wb") if stderr_path else open(os.devnull, "wb")
    start = time.monotonic()
    p = __import__("subprocess").Popen(cmd, stdout=out, stderr=err, env=env,
                                       preexec_fn=place, close_fds=True)
    rusage = None
    status = None
    interval = float(interval)
    per_thread = {}
    state_counts = {"R": 0, "S": 0, "D": 0, "other": 0}
    wchan_counts = {}
    role_counts = {}
    io_last = {}
    load_samples = []
    next_load = start
    samples = 0
    last = start
    while True:
        now = time.monotonic()
        if now >= next_load:
            load_samples.append({"t": round(now - start, 3), "load": _load()})
            next_load = now + 1.0
        dt = now - last
        last = now
        tasks = Path(f"/proc/{p.pid}/task")
        try:
            tids = [int(x.name) for x in tasks.iterdir()]
        except (FileNotFoundError, ProcessLookupError):
            tids = []
        seen = set()
        for tid in tids:
            st = _stat(f"/proc/{p.pid}/task/{tid}/stat")
            if not st:
                continue
            seen.add(tid)
            state, utime, stime = st
            run_ns, wait_ns = _sched(f"/proc/{p.pid}/task/{tid}/schedstat")
            wchan = _read(f"/proc/{p.pid}/task/{tid}/wchan").strip() or "running"
            comm = _read(f"/proc/{p.pid}/task/{tid}/comm").strip() or "?"
            rec = per_thread.get(tid)
            if rec is None:
                rec = per_thread[tid] = {"tid": tid, "comm": comm, "cpu_s": 0.0,
                                          "rq_wait_s": 0.0, "samples": 0,
                                          "last_wchan": wchan, "last_state": state,
                                          "last_run_ns": run_ns, "last_wait_ns": wait_ns}
            else:
                rec["cpu_s"] += max(0, run_ns - rec["last_run_ns"]) * 1e-9
                rec["rq_wait_s"] += max(0, wait_ns - rec["last_wait_ns"]) * 1e-9
                rec["last_run_ns"], rec["last_wait_ns"] = run_ns, wait_ns
            rec["samples"] += 1
            rec["last_wchan"] = wchan
            rec["last_state"] = state
            rec["comm"] = comm
            state_counts[state if state in state_counts else "other"] += 1
            role_counts[comm] = role_counts.get(comm, 0) + 1
            if state not in ("R", "D"):
                wchan_counts[wchan] = wchan_counts.get(wchan, 0) + 1
        if seen:
            samples += 1
        io_last = _io(f"/proc/{p.pid}/io") or io_last
        try:
            got, st, ru = os.wait4(p.pid, os.WNOHANG)
        except ChildProcessError:
            got, st, ru = p.pid, 0, None
        if got == p.pid:
            status, rusage = st, ru
            break
        time.sleep(interval)
    wall = time.monotonic() - start
    out.close()
    err.close()
    p.returncode = os.waitstatus_to_exitcode(status) if status is not None else 1
    cpu = (rusage.ru_utime + rusage.ru_stime) if rusage else 0.0
    # schedstat counters are cumulative nanoseconds, so recompute totals as
    # the sum of per-thread final values rather than sample increments.
    thread_rows = sorted(per_thread.values(), key=lambda r: r["cpu_s"], reverse=True)
    sched_cpu = sum(r["cpu_s"] for r in thread_rows)
    sched_rq = sum(r["rq_wait_s"] for r in thread_rows)
    result = {
        "tag": tag,
        "L": L,
        "command": cmd,
        "returncode": p.returncode,
        "wall_s": wall,
        "cpu_s": cpu,
        "cpu_cores": cpu / wall if wall else 0.0,
        "occupancy": cpu / (wall * L) if wall and L else 0.0,
        "maxrss_kib": rusage.ru_maxrss if rusage else 0,
        "major_faults": rusage.ru_majflt if rusage else 0,
        "minor_faults": rusage.ru_minflt if rusage else 0,
        "ctx_switches": (rusage.ru_nvcsw + rusage.ru_nivcsw) if rusage else 0,
        "voluntary_ctx": rusage.ru_nvcsw if rusage else 0,
        "involuntary_ctx": rusage.ru_nivcsw if rusage else 0,
        "io": io_last,
        "load_samples": load_samples,
        "thread_samples": samples,
        "thread_state_counts": state_counts,
        "runnable_threads_mean": state_counts["R"] / samples if samples else 0.0,
        "sleeping_threads_mean": (state_counts["S"] + state_counts["D"]) / samples if samples else 0.0,
        "wchan_sleep_samples": wchan_counts,
        "role_samples": role_counts,
        "schedstat_cpu_s": sched_cpu,
        "schedstat_runqueue_wait_s": sched_rq,
        "runqueue_fraction_of_L": sched_rq / (wall * L) if wall and L else 0.0,
        "threads": thread_rows,
    }
    if json_path:
        Path(json_path).write_text(json.dumps(result, indent=2) + "\n")
    return result


def summary(row):
    io = row.get("io", {})
    return (f"L={row['L']} wall={row['wall_s']:.3f}s cpu={row['cpu_s']:.3f}s "
            f"cores={row['cpu_cores']:.3f} occupancy={row['occupancy']:.3f} "
            f"rss={row['maxrss_kib']}KiB majflt={row['major_faults']} "
            f"ctx={row['ctx_switches']} read_bytes={io.get('read_bytes', 0)} "
            f"write_bytes={io.get('write_bytes', 0)} "
            f"runnable={row['runnable_threads_mean']:.2f} sleeping={row['sleeping_threads_mean']:.2f} "
            f"rq/L={row['runqueue_fraction_of_L']:.3f}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--L", type=int, required=True)
    ap.add_argument("--json", type=Path, required=True)
    ap.add_argument("--tag")
    ap.add_argument("--pin", help="comma-separated CPU list; length must equal L")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    pin = [int(x) for x in a.pin.split(",")] if a.pin else None
    row = measure(cmd, dict(os.environ), a.L, a.json, pin=pin, tag=a.tag)
    print(summary(row))
