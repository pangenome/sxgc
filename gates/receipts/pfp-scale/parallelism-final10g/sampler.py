#!/usr/bin/env python3
"""Read-only /proc process-tree CPU/I/O census for an xsa build.

The sampler never writes to the observed processes.  It records cumulative
per-process and per-thread utime/stime, R/S/D state snapshots, per-process I/O
and context-switch counters, host CPU/disk counters, and selected build-log
markers.  It does not infer CPU from load average.
"""
import argparse
import collections
import gzip
import json
import os
import re
import signal
import socket
import sys
import time
from datetime import datetime, timezone

CLK = os.sysconf("SC_CLK_TCK")
STOP = False
EVENT_RE = re.compile(
    r"PFP_CHILD_USAGE|PFP_ORDER_WAVE|PFP_SHARD_|PFP_CONTEXT_SIDEBAND|"
    r"PFP_ROW_TIME|PFP_ROWS_FLOOR phase=(?:preplan|emit)|PFP_RADIX |"
    r"PFP_VOCAB |PFP_PARSE |PFP_GATHER |build --pfp:|XSA_ASSEMBLE|"
    r"FOLD_TOTAL|RANGE_SUMMARY|WALL |VOCAB_WRITER"
)


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def read_text(path):
    try:
        with open(path, "r", errors="replace") as f:
            return f.read()
    except (FileNotFoundError, ProcessLookupError, PermissionError, OSError):
        return None


def proc_stat(pid, tid=None):
    """Return selected fields; indexes after comm are documented in proc(5)."""
    path = f"/proc/{pid}/stat" if tid is None else f"/proc/{pid}/task/{tid}/stat"
    s = read_text(path)
    if not s:
        return None
    try:
        left = s.index("(")
        right = s.rindex(")")
        rest = s[right + 2 :].split()
        return {
            "comm": s[left + 1 : right],
            "state": rest[0],
            "ppid": int(rest[1]),
            "minflt": int(rest[7]),
            "majflt": int(rest[9]),
            "utime": int(rest[11]),
            "stime": int(rest[12]),
            "cutime": int(rest[13]),
            "cstime": int(rest[14]),
            "threads": int(rest[17]),
            "starttime": int(rest[19]),
            "processor": int(rest[36]) if len(rest) > 36 else -1,
        }
    except (ValueError, IndexError):
        return None


def proc_io(pid):
    s = read_text(f"/proc/{pid}/io")
    if s is None:
        return {}
    out = {}
    for line in s.splitlines():
        k, _, v = line.partition(":")
        if v.strip().isdigit():
            out[k] = int(v)
    return out


def proc_status(pid):
    s = read_text(f"/proc/{pid}/status")
    out = {}
    if not s:
        return out
    for line in s.splitlines():
        k, _, v = line.partition(":")
        if k in ("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches"):
            try:
                out[k] = int(v.strip())
            except ValueError:
                pass
    return out


def cmdline(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return f.read().replace(b"\0", b" ").decode(errors="replace").strip()
    except (FileNotFoundError, ProcessLookupError, PermissionError, OSError):
        return ""


def all_proc_stats():
    out = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        st = proc_stat(pid)
        if st is not None:
            out[pid] = st
    return out


def descendants(root, stats):
    children = collections.defaultdict(list)
    for pid, st in stats.items():
        children[st["ppid"]].append(pid)
    seen, todo = set(), [root]
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        todo.extend(children.get(p, ()))
    return seen


def global_cpu():
    s = read_text("/proc/stat")
    if not s:
        return {}
    first = s.splitlines()[0].split()
    names = ["user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal"]
    return {k: int(v) for k, v in zip(names, first[1:])}


def diskstats(device):
    s = read_text("/proc/diskstats")
    if not s:
        return {}
    for line in s.splitlines():
        p = line.split()
        if len(p) >= 14 and p[2] == device:
            # sectors are 512 bytes on Linux, irrespective of logical block size.
            return {
                "reads_completed": int(p[3]),
                "read_bytes": int(p[5]) * 512,
                "writes_completed": int(p[7]),
                "write_bytes": int(p[9]) * 512,
                "io_in_progress": int(p[11]),
                "io_ticks_ms": int(p[12]),
            }
    return {}


def pressure(name):
    s = read_text(f"/proc/pressure/{name}")
    if not s:
        return {}
    out = {}
    for line in s.splitlines():
        p = line.split()
        vals = {}
        for item in p[1:]:
            k, _, v = item.partition("=")
            try:
                vals[k] = float(v)
            except ValueError:
                pass
        out[p[0]] = vals
    return out


def loadavg():
    s = read_text("/proc/loadavg")
    if not s:
        return []
    p = s.split()
    try:
        return [float(p[0]), float(p[1]), float(p[2])]
    except (ValueError, IndexError):
        return []


def stage_for(comm, cmd):
    argv = cmd.split()
    base = os.path.basename(argv[0]) if argv else comm
    if base in ("time", "timeout"):
        return "wrapper"
    if "pfp_parse" in comm or "pfp_parse" in base:
        mode = argv[1] if len(argv) > 1 else ""
        if mode.startswith("vocab"):
            return "vocab"
        if mode == "ids":
            return "rank_lift_id_parse"
        return "pfp_parse"
    if "pfp_rows" in comm or "pfp_rows" in base:
        return "pfp_rows"
    if "stream_rank" in comm or "stream_rank" in base or "pfp_lift" in comm or "pfp_lift" in base:
        return "rank_lift"
    if comm == "xsa" or base == "xsa":
        sub = argv[1] if len(argv) > 1 else ""
        if sub == "build":
            return "xsa_driver"
        if sub == "stream-context":
            return "shard_context"
        if sub in ("stream-finish", "finish"):
            return "assembler"
        return "xsa:" + (sub or "unknown")
    if "xsa_finish" in comm or "xsa_finish" in base:
        if "--summary-prepass" in argv:
            return "summary_prepass"
        if "--from-rows" in argv:
            return "shard_writer"
        return "assembler"
    if "rank" in comm or "lift" in comm:
        return "rank_lift"
    if "vocab" in comm:
        return "vocab"
    if "assembl" in comm:
        return "assembler"
    return "child:" + (comm or base or "unknown")


def delta(new, old, keys):
    return {k: max(0, new.get(k, 0) - old.get(k, 0)) for k in keys}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=int, required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--device", default="nvme2n1")
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--duration", type=float, default=1200.0)
    ap.add_argument("--max-raw-thread-rows", type=int, default=240000)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    started_iso = now_iso()
    boot_epoch = None
    gs = read_text("/proc/stat") or ""
    for line in gs.splitlines():
        if line.startswith("btime "):
            boot_epoch = int(line.split()[1])
            break
    mono0 = time.monotonic()
    deadline = mono0 + args.duration
    prev_mono = None
    prev_global = None
    prev_disk = None
    prev_proc = {}
    raw_thread_rows = 0
    samples = []
    events = []
    births = []
    log_offset = 0
    processes = {}
    threads = {}
    seen_root = False
    exited = {}

    raw_path = os.path.join(args.outdir, "raw-trace.jsonl.gz")
    raw = gzip.open(raw_path, "wt", compresslevel=3)

    def handle_stop(signum, frame):
        global STOP
        STOP = True

    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)

    while not STOP and time.monotonic() < deadline:
        tick_start = time.monotonic()
        t = tick_start - mono0
        utc = now_iso()
        stats = all_proc_stats()
        tree = descendants(args.root, stats) if args.root in stats else set()
        if args.root in tree:
            seen_root = True
        g = global_cpu()
        d = diskstats(args.device)
        la = loadavg()
        pcpu = pressure("cpu")
        pio = pressure("io")
        dt = None if prev_mono is None else max(1e-6, tick_start - prev_mono)

        sample = {
            "t": round(t, 6),
            "utc": utc,
            "loadavg": la,
            "pressure_cpu_some_avg10": pcpu.get("some", {}).get("avg10"),
            "pressure_io_some_avg10": pio.get("some", {}).get("avg10"),
            "tree_pids": len(tree),
            "r_threads": 0,
            "d_threads": 0,
            "s_threads": 0,
            "cpu_active_threads": 0,
            "process_cpu_cores": 0.0,
            "host_busy_cores": None,
            "host_iowait_cores": None,
            "disk_read_Bps": None,
            "disk_write_Bps": None,
            "disk_io_in_progress": d.get("io_in_progress"),
            "disk_util_pct": None,
            "processes": [],
        }
        if prev_global and dt and g:
            gd = delta(g, prev_global, ["user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal"])
            total = sum(gd.values())
            if total:
                sample["host_busy_cores"] = (total - gd["idle"] - gd["iowait"]) / CLK / dt
                sample["host_iowait_cores"] = gd["iowait"] / CLK / dt
        if prev_disk and dt and d:
            dd = delta(d, prev_disk, ["read_bytes", "write_bytes", "io_ticks_ms"])
            sample["disk_read_Bps"] = dd["read_bytes"] / dt
            sample["disk_write_Bps"] = dd["write_bytes"] / dt
            sample["disk_util_pct"] = min(100.0, dd["io_ticks_ms"] / (dt * 1000.0) * 100.0)

        current_threads = set()
        raw_thread_batch = []
        for pid in sorted(tree):
            st = stats.get(pid)
            if st is None:
                continue
            if pid not in processes:
                cmd = cmdline(pid)
                stage = stage_for(st["comm"], cmd)
                processes[pid] = {
                    "pid": pid,
                    "ppid": st["ppid"],
                    "comm": st["comm"],
                    "cmdline": cmd,
                    "stage": stage,
                    "kernel_starttime_ticks": st["starttime"],
                    "first_seen_t": t,
                    "first_seen_utc": utc,
                    "last_seen_t": t,
                    "last_seen_utc": utc,
                    "samples": 0,
                    "state_samples": collections.Counter(),
                    "r_samples": 0,
                    "sum_r_threads": 0,
                    "max_r_threads_snapshot": 0,
                    "cpu_active_intervals": 0,
                    "sum_cpu_active_threads": 0,
                    "max_cpu_active_threads": 0,
                    "max_r_distinct_cpus": 0,
                    "sum_cpu_cores": 0.0,
                    "max_cpu_cores": 0.0,
                    "cpu_time_observed_delta_s": 0.0,
                }
                births.append({"t": t, "utc": utc, "pid": pid, "ppid": st["ppid"], "comm": st["comm"], "stage": stage})
                prev_proc[pid] = {"stat": st, "io": proc_io(pid), "status": proc_status(pid), "threads": {}}
            p = processes[pid]
            p["last_seen_t"] = t
            p["last_seen_utc"] = utc
            p["samples"] += 1
            io = proc_io(pid)
            status = proc_status(pid)
            old = prev_proc.get(pid)
            pstat_delta = {}
            if old and dt:
                pstat_delta = delta(st, old["stat"], ["utime", "stime", "minflt", "majflt", "cutime", "cstime"])
                cpu_s = (pstat_delta["utime"] + pstat_delta["stime"]) / CLK
                cores = cpu_s / dt
                p["cpu_time_observed_delta_s"] += cpu_s
                p["sum_cpu_cores"] += cores
                p["max_cpu_cores"] = max(p["max_cpu_cores"], cores)
                sample["process_cpu_cores"] += cores
                p["faults_observed_delta"] = p.get("faults_observed_delta", 0) + pstat_delta["minflt"] + pstat_delta["majflt"]
                p["minflt_observed_delta"] = p.get("minflt_observed_delta", 0) + pstat_delta["minflt"]
                p["majflt_observed_delta"] = p.get("majflt_observed_delta", 0) + pstat_delta["majflt"]
                for src, prefix, old_key in ((io, "io", "io"), (status, "ctxt", "status")):
                    dd = delta(src, old.get(old_key, {}), list(src))
                    for k, v in dd.items():
                        key = prefix + "_" + k + "_observed_delta"
                        p[key] = p.get(key, 0) + v
            p["last_stat"] = st
            p["last_io"] = io
            p["last_status"] = status

            # Every task contributes cumulative CPU and instantaneous state.
            task_root = f"/proc/{pid}/task"
            try:
                tids = [int(x) for x in os.listdir(task_root) if x.isdigit()]
            except (FileNotFoundError, ProcessLookupError, PermissionError, OSError):
                tids = []
            r_count = d_count = s_count = cpu_active = 0
            r_cpus = set()
            next_thread_stats = {}
            for tid in tids:
                ts = proc_stat(pid, tid)
                if ts is None:
                    continue
                next_thread_stats[tid] = {"utime": ts["utime"], "stime": ts["stime"]}
                key = f"{pid}:{tid}"
                current_threads.add(key)
                if key not in threads:
                    threads[key] = {
                        "pid": pid,
                        "tid": tid,
                        "comm": ts["comm"],
                        "first_seen_t": t,
                        "last_seen_t": t,
                        "samples": 0,
                        "state_samples": collections.Counter(),
                        "cpu_active_intervals": 0,
                        "observed_delta_cpu_s": 0.0,
                        "last_processor": ts["processor"],
                    }
                th = threads[key]
                th["last_seen_t"] = t
                th["samples"] += 1
                th["state_samples"][ts["state"]] += 1
                th["last_cumulative_utime_s"] = ts["utime"] / CLK
                th["last_cumulative_stime_s"] = ts["stime"] / CLK
                th["last_processor"] = ts["processor"]
                if ts["state"] == "R":
                    r_count += 1
                    r_cpus.add(ts["processor"])
                elif ts["state"] == "D":
                    d_count += 1
                elif ts["state"] in ("S", "I"):
                    s_count += 1
                du = ds = 0
                if old and tid in old.get("threads", {}):
                    ots = old["threads"][tid]
                    du = max(0, ts["utime"] - ots["utime"])
                    ds = max(0, ts["stime"] - ots["stime"])
                    if du + ds:
                        cpu_active += 1
                        th["cpu_active_intervals"] += 1
                        th["observed_delta_cpu_s"] += (du + ds) / CLK
                if raw_thread_rows < args.max_raw_thread_rows:
                    raw_thread_batch.append([pid, tid, ts["state"], ts["utime"], ts["stime"], ts["processor"], du, ds])
                    raw_thread_rows += 1
            sample["r_threads"] += r_count
            sample["d_threads"] += d_count
            sample["s_threads"] += s_count
            sample["cpu_active_threads"] += cpu_active
            pss = p["state_samples"]
            pss[st["state"]] += 1
            if st["state"] == "R":
                p["r_samples"] += 1
            p["sum_r_threads"] += r_count
            p["max_r_threads_snapshot"] = max(p["max_r_threads_snapshot"], r_count)
            if cpu_active:
                p["cpu_active_intervals"] += 1
            p["sum_cpu_active_threads"] += cpu_active
            p["max_cpu_active_threads"] = max(p["max_cpu_active_threads"], cpu_active)
            p["max_r_distinct_cpus"] = max(p["max_r_distinct_cpus"], len(r_cpus))
            sample["processes"].append({
                "pid": pid,
                "comm": st["comm"],
                "state": st["state"],
                "threads": len(tids),
                "r_threads": r_count,
                "d_threads": d_count,
                "s_threads": s_count,
                "cpu_active_threads": cpu_active,
                "cpu_cores_delta": (pstat_delta.get("utime", 0) + pstat_delta.get("stime", 0)) / CLK / dt if dt and pstat_delta else 0.0,
                "io": io,
                "voluntary_ctxt_switches": status.get("voluntary_ctxt_switches"),
                "nonvoluntary_ctxt_switches": status.get("nonvoluntary_ctxt_switches"),
            })
            # Keep only compact thread counters for the next delta.
            prev_proc[pid] = {"stat": st, "io": io, "status": status, "threads": next_thread_stats}

        # Mark processes that vanished since the previous tick.
        for pid in list(prev_proc):
            if pid not in tree:
                if pid not in exited:
                    exited[pid] = {"t": t, "utc": utc}
                del prev_proc[pid]

        raw.write(json.dumps({"kind": "sample", **sample}, separators=(",", ":")) + "\n")
        if raw_thread_batch:
            raw.write(json.dumps({"kind": "threads", "t": round(t, 6), "rows": raw_thread_batch}, separators=(",", ":")) + "\n")

        # Log markers give naming, not CPU accounting. Arrival time is bounded by poll interval.
        try:
            with open(args.log, "r", errors="replace") as lf:
                lf.seek(log_offset)
                new = lf.read()
                log_offset = lf.tell()
            for line in new.splitlines():
                if EVENT_RE.search(line):
                    events.append({"t": round(t, 6), "utc": utc, "line": line})
        except OSError:
            pass

        samples.append(sample)
        prev_mono, prev_global, prev_disk = tick_start, g, d
        elapsed = time.monotonic() - tick_start
        time.sleep(max(0.0, args.interval - elapsed))
        if seen_root and args.root not in stats:
            break

    raw.close()
    ended_iso = now_iso()

    # Convert counters to JSON and retain cumulative (not just sampled-delta) values.
    proc_out = []
    for pid, p in sorted(processes.items()):
        q = dict(p)
        q["state_samples"] = dict(q["state_samples"])
        st = q.pop("last_stat", {})
        q["last_cumulative"] = {
            "utime_s": st.get("utime", 0) / CLK,
            "stime_s": st.get("stime", 0) / CLK,
            "user_child_waited_s": st.get("cutime", 0) / CLK,
            "sys_child_waited_s": st.get("cstime", 0) / CLK,
            "minflt": st.get("minflt", 0),
            "majflt": st.get("majflt", 0),
            "threads": st.get("threads", 0),
        }
        q["observed_wall_s"] = max(0.0, q["last_seen_t"] - q["first_seen_t"])
        q["exit_observed"] = exited.get(pid)
        if q["samples"] > 1:
            q["avg_r_threads_snapshot"] = q["sum_r_threads"] / q["samples"]
            q["avg_cpu_active_threads"] = q["sum_cpu_active_threads"] / q["samples"]
            q["avg_cpu_cores_per_interval"] = q["sum_cpu_cores"] / (q["samples"] - 1)
        else:
            q["avg_r_threads_snapshot"] = q["sum_r_threads"]
            q["avg_cpu_active_threads"] = q["sum_cpu_active_threads"]
            q["avg_cpu_cores_per_interval"] = 0.0
        q.pop("sum_cpu_cores", None)
        proc_out.append(q)

    thread_out = []
    for th in threads.values():
        q = dict(th)
        q["state_samples"] = dict(q["state_samples"])
        thread_out.append(q)
    thread_out.sort(key=lambda x: (x["pid"], x["tid"]))

    summary = {
        "metadata": {
            "host": socket.gethostname(),
            "boot_epoch": boot_epoch,
            "root_pid": args.root,
            "log": args.log,
            "device": args.device,
            "clk_tck": CLK,
            "interval_requested_s": args.interval,
            "duration_limit_s": args.duration,
            "started_utc": started_iso,
            "ended_utc": ended_iso,
            "sample_count": len(samples),
            "raw_thread_rows_written": raw_thread_rows,
            "raw_thread_row_cap": args.max_raw_thread_rows,
            "root_observed": seen_root,
            "note": "R is runnable-or-running in Linux; CPU-active means a positive per-task CPU-time delta. Process CPU and I/O counters are cumulative from process creation when first observed.",
        },
        "process_births": births,
        "processes": proc_out,
        "threads": thread_out,
        "events": events,
    }
    with open(os.path.join(args.outdir, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2, sort_keys=True)
    with open(os.path.join(args.outdir, "timeseries.json"), "w") as f:
        json.dump({"metadata": summary["metadata"], "samples": samples}, f, separators=(",", ":"))
    print(json.dumps({"samples": len(samples), "processes": len(proc_out), "threads": len(thread_out),
                      "events": len(events), "raw_thread_rows": raw_thread_rows,
                      "out": args.outdir, "ended_utc": ended_iso}))


if __name__ == "__main__":
    main()