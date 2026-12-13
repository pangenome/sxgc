#!/usr/bin/env python3
"""Reduce sampler.py output and the build log into stage tables.

This reducer is deliberately conservative: cumulative process counters are kept
separate from sampled deltas, log self-times are named as such, and unavailable
pre-sampler stages remain gaps.
"""
import argparse
import collections
from datetime import datetime
import json
import os
import re

KV = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=([^\s]+)")


def kv(line):
    out = {}
    for k, v in KV.findall(line):
        try:
            out[k] = float(v) if any(c in v for c in ".") else int(v)
        except ValueError:
            out[k] = v
    return out


def epoch(iso):
    return datetime.fromisoformat(iso).timestamp()


def gib(n):
    return None if n is None else n / (1024 ** 3)


def avg(xs):
    return sum(xs) / len(xs) if xs else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--log")
    args = ap.parse_args()
    with open(os.path.join(args.dir, "summary.json")) as f:
        summary = json.load(f)
    with open(os.path.join(args.dir, "timeseries.json")) as f:
        timeseries = json.load(f)
    log_path = args.log or summary["metadata"]["log"]
    with open(log_path, "r", errors="replace") as f:
        lines = f.read().splitlines()

    child_usage = [kv(x) for x in lines if x.startswith("PFP_CHILD_USAGE ")]
    row_time = [kv(x) for x in lines if x.startswith("PFP_ROW_TIME ")]
    order_waves = [kv(x) for x in lines if x.startswith("PFP_ORDER_WAVE ")]
    shard_starts = [x for x in lines if x.startswith("PFP_SHARD_START ")]
    sideband_opens = [x for x in lines if x.startswith("PFP_CONTEXT_SIDEBAND shard=")]
    sideband_direct = [kv(x) for x in lines if x.startswith("PFP_CONTEXT_SIDEBAND_DIRECT ")]
    sideband_transport = [kv(x) for x in lines if x.startswith("PFP_SIDEBAND_TRANSPORT ")]
    phase_wall = {}
    for line in lines:
        m = re.match(r"build --pfp: (.+?) ([0-9]+(?:\.[0-9]+)?)s(?:\s|$)", line)
        if m:
            phase_wall[m.group(1)] = float(m.group(2))

    pid_stage = {p["pid"]: p["stage"] for p in summary["processes"]}
    first_status, last_status = {}, {}
    for sample in timeseries["samples"]:
        for p in sample["processes"]:
            first_status.setdefault(p["pid"], {
                "voluntary_ctxt_switches": p.get("voluntary_ctxt_switches") or 0,
                "nonvoluntary_ctxt_switches": p.get("nonvoluntary_ctxt_switches") or 0,
            })
            last_status[p["pid"]] = {
                "voluntary_ctxt_switches": p.get("voluntary_ctxt_switches") or 0,
                "nonvoluntary_ctxt_switches": p.get("nonvoluntary_ctxt_switches") or 0,
            }
    ctxt_delta = {}
    for pid in pid_stage:
        ctxt_delta[pid] = {
            k: max(0, last_status.get(pid, {}).get(k, 0) - first_status.get(pid, {}).get(k, 0))
            for k in ("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches")
        }
    stages = collections.defaultdict(list)
    for p in summary["processes"]:
        stages[p["stage"]].append(p)

    # Aggregate only samples on which the stage has at least one observed process.
    stage_series = collections.defaultdict(list)
    for s in timeseries["samples"]:
        by_stage = collections.defaultdict(lambda: {
            "cpu_cores": 0.0, "r_threads": 0, "d_threads": 0, "s_threads": 0,
            "cpu_active_threads": 0, "processes": 0,
        })
        for p in s["processes"]:
            st = pid_stage.get(p["pid"], "unknown")
            a = by_stage[st]
            a["cpu_cores"] += p.get("cpu_cores_delta", 0.0)
            a["r_threads"] += p.get("r_threads", 0)
            a["d_threads"] += p.get("d_threads", 0)
            a["s_threads"] += p.get("s_threads", 0)
            a["cpu_active_threads"] += p.get("cpu_active_threads", 0)
            a["processes"] += 1
        for st, a in by_stage.items():
            stage_series[st].append({"t": s["t"], "utc": s["utc"], **a})

    stage_out = {}
    for st, ps in sorted(stages.items()):
        ss = stage_series.get(st, [])
        cpu_cum = sum(p["last_cumulative"]["utime_s"] + p["last_cumulative"]["stime_s"] for p in ps)
        cpu_obs = sum(p.get("cpu_time_observed_delta_s", 0.0) for p in ps)
        start_epochs = []
        if summary["metadata"].get("boot_epoch"):
            start_epochs = [summary["metadata"]["boot_epoch"] + p["kernel_starttime_ticks"] / summary["metadata"]["clk_tck"] for p in ps]
        first_epoch = min(start_epochs) if start_epochs else min(epoch(p["first_seen_utc"]) for p in ps)
        last_epoch = max(epoch(p["last_seen_utc"]) for p in ps)
        wall = max(0.0, last_epoch - first_epoch)
        stage_out[st] = {
            "processes": len(ps),
            "pids": [p["pid"] for p in ps],
            "process_lifetime_envelope_s": wall,
            "cumulative_process_cpu_s": cpu_cum,
            "avg_cores_over_lifetime_envelope": cpu_cum / wall if wall else None,
            "observed_delta_cpu_s": cpu_obs,
            "avg_interval_cores_when_present": avg([x["cpu_cores"] for x in ss]),
            "max_interval_cores": max([x["cpu_cores"] for x in ss], default=0.0),
            "avg_r_threads_when_present": avg([x["r_threads"] for x in ss]),
            "max_r_threads_snapshot": max([x["r_threads"] for x in ss], default=0),
            "avg_cpu_active_threads_when_present": avg([x["cpu_active_threads"] for x in ss]),
            "max_cpu_active_threads": max([x["cpu_active_threads"] for x in ss], default=0),
            "max_d_threads_snapshot": max([x["d_threads"] for x in ss], default=0),
            "samples_with_stage": len(ss),
            "cumulative_io": {k: sum(p.get("last_io", {}).get(k, 0) for p in ps)
                              for k in ("rchar", "wchar", "syscr", "syscw", "read_bytes", "write_bytes", "cancelled_write_bytes")},
            "cumulative_minflt": sum(p["last_cumulative"]["minflt"] for p in ps),
            "cumulative_majflt": sum(p["last_cumulative"]["majflt"] for p in ps),
            "observed_minflt_delta": sum(p.get("minflt_observed_delta", 0) for p in ps),
            "observed_majflt_delta": sum(p.get("majflt_observed_delta", 0) for p in ps),
            "main_thread_ctxt_observed_delta": {
                k: sum(ctxt_delta[p["pid"]][k] for p in ps)
                for k in ("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches")
            },
        }

    row = {
        "usage": next((x for x in reversed(child_usage) if x.get("stage") == "pfp_rows"), None),
        "time": row_time[-1] if row_time else None,
        "order_wave_count": len(order_waves),
        "order_wave": {
            "lanes": sorted(set(x.get("lanes") for x in order_waves)),
            "ranges": sorted(set(x.get("ranges") for x in order_waves)),
            "wave_wall_sum_s": sum(x.get("wave_wall", 0) for x in order_waves),
            "wave_wall_max_s": max([x.get("wave_wall", 0) for x in order_waves], default=0),
            "cat_wait_sum_s": sum(x.get("cat_wait", 0) for x in order_waves),
            "cat_wait_max_s": max([x.get("cat_wait", 0) for x in order_waves], default=0),
            "units_sum": sum(x.get("units", 0) for x in order_waves),
            "refused_job_values": sorted(set(x.get("refused_job") for x in order_waves)),
        },
        "shard_start_markers": len(shard_starts),
        "sideband_open_markers": len(sideband_opens),
        "sideband_direct": sideband_direct[-1] if sideband_direct else None,
        "sideband_transport": sideband_transport[-1] if sideband_transport else None,
    }

    ts_samples = timeseries["samples"]
    def vals(key):
        return [x[key] for x in ts_samples if x.get(key) is not None]
    host = {
        "sample_span_s": (ts_samples[-1]["t"] - ts_samples[0]["t"]) if len(ts_samples) > 1 else 0.0,
        "loadavg_first": ts_samples[0]["loadavg"] if ts_samples else [],
        "loadavg_last": ts_samples[-1]["loadavg"] if ts_samples else [],
        "load1_min": min(vals("loadavg") and [x[0] for x in vals("loadavg")] or [0]),
        "load1_max": max([x[0] for x in vals("loadavg")] or [0]),
        "host_busy_cores_avg": avg(vals("host_busy_cores")),
        "host_busy_cores_max": max(vals("host_busy_cores") or [0]),
        "build_tree_cpu_cores_avg": avg(vals("process_cpu_cores")),
        "build_tree_cpu_cores_max": max(vals("process_cpu_cores") or [0]),
        "non_build_cpu_cores_avg_estimate": avg([x["host_busy_cores"] - x["process_cpu_cores"] for x in ts_samples if x.get("host_busy_cores") is not None]),
        "host_iowait_cores_avg": avg(vals("host_iowait_cores")),
        "host_iowait_cores_max": max(vals("host_iowait_cores") or [0]),
        "disk_read_Bps_avg": avg(vals("disk_read_Bps")),
        "disk_read_Bps_max": max(vals("disk_read_Bps") or [0]),
        "disk_write_Bps_avg": avg(vals("disk_write_Bps")),
        "disk_write_Bps_max": max(vals("disk_write_Bps") or [0]),
        "disk_util_pct_avg": avg(vals("disk_util_pct")),
        "disk_util_pct_max": max(vals("disk_util_pct") or [0]),
        "pressure_cpu_some_avg10_max": max(vals("pressure_cpu_some_avg10") or [0]),
        "pressure_io_some_avg10_max": max(vals("pressure_io_some_avg10") or [0]),
    }
    out = {
        "metadata": summary["metadata"],
        "host": host,
        "early_log": {
            "child_usage": child_usage,
            "phase_wall_s": phase_wall,
            "gather": [kv(x) for x in lines if x.startswith("PFP_GATHER ")],
            "vocab_buckets": [kv(x) for x in lines if x.startswith("PFP_VOCAB_BUCKETS ")],
            "vocab": [kv(x) for x in lines if x.startswith("PFP_VOCAB ")],
            "parse": [kv(x) for x in lines if x.startswith("PFP_PARSE ")],
        },
        "stages": stage_out,
        "pfp_rows": row,
        "sampler_limitations": [
            "Linux R means runnable-or-running, not necessarily on CPU at the instant.",
            "CPU-active thread means its utime+stime increased during the interval; interval peak cores are 0.5 s averages.",
            "Per-process voluntary/involuntary ctxt switches are from /proc/PID/status (thread-group leader), not a sum over all threads.",
            "Major faults are not disk-byte counters; mmap, readahead, reclaim and page-cache refaults prevent a direct conversion.",
            "Process read_bytes/write_bytes are block-layer attribution, while rchar/wchar include cache and pipe traffic.",
            "Short-lived processes and threads can fall between samples; cumulative counters are from first observation to last, not a complete job trace.",
        ],
    }
    with open(os.path.join(args.dir, "analysis.json"), "w") as f:
        json.dump(out, f, indent=2, sort_keys=True)
    with open(os.path.join(args.dir, "stage-timeseries.json"), "w") as f:
        json.dump({"metadata": summary["metadata"], "stages": stage_series}, f, separators=(",", ":"))

    # Flat per-process and per-thread tables make the large JSON auditable.
    with open(os.path.join(args.dir, "process-summary.tsv"), "w") as f:
        f.write("pid\tppid\tstage\tcomm\tobserved_wall_s\tcumulative_user_s\tcumulative_sys_s\tobserved_delta_cpu_s\tavg_interval_cores\tmax_interval_cores\tavg_r_threads\tmax_r_threads\tavg_cpu_active_threads\tmax_cpu_active_threads\trchar\twchar\tread_bytes\twrite_bytes\tminflt\tmajflt\tvoluntary_ctxt_delta\tnonvoluntary_ctxt_delta\n")
        for p in summary["processes"]:
            c = p["last_cumulative"]
            io = p.get("last_io", {})
            f.write("\t".join(map(str, [
                p["pid"], p["ppid"], p["stage"], p["comm"], p["observed_wall_s"],
                c["utime_s"], c["stime_s"], p.get("cpu_time_observed_delta_s", 0),
                p.get("avg_cpu_cores_per_interval", 0), p.get("max_cpu_cores", 0),
                p.get("avg_r_threads_snapshot", 0), p.get("max_r_threads_snapshot", 0),
                p.get("avg_cpu_active_threads", 0), p.get("max_cpu_active_threads", 0),
                io.get("rchar", 0), io.get("wchar", 0), io.get("read_bytes", 0), io.get("write_bytes", 0),
                c["minflt"], c["majflt"],
                ctxt_delta[p["pid"]]["voluntary_ctxt_switches"],
                ctxt_delta[p["pid"]]["nonvoluntary_ctxt_switches"],
            ])) + "\n")
    with open(os.path.join(args.dir, "thread-cpu.tsv"), "w") as f:
        f.write("pid\ttid\tcomm\tsamples\tfirst_seen_t\tlast_seen_t\tcumulative_user_s\tcumulative_sys_s\tobserved_delta_cpu_s\tcpu_active_intervals\tstate_samples\tlast_processor\n")
        for p in summary["threads"]:
            f.write("\t".join(map(str, [
                p["pid"], p["tid"], p["comm"], p["samples"], p["first_seen_t"], p["last_seen_t"],
                p.get("last_cumulative_utime_s", 0), p.get("last_cumulative_stime_s", 0),
                p.get("observed_delta_cpu_s", 0), p.get("cpu_active_intervals", 0),
                json.dumps(p["state_samples"], sort_keys=True), p.get("last_processor"),
            ])) + "\n")

    print(json.dumps({
        "stages": sorted(stage_out),
        "pfp_rows_usage": row["usage"],
        "pfp_rows_time_present": row["time"] is not None,
        "order_waves": len(order_waves),
        "shard_markers": len(shard_starts),
        "samples": len(timeseries["samples"]),
    }, indent=2))


if __name__ == "__main__":
    main()