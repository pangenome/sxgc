#!/usr/bin/env python3
"""Lane-normalized occupancy, high-parallel intervals, and wait-state census.

Uses L = configured/requested lanes for each stage.  It never substitutes load
average for occupancy.  High parallel means interval CPU time >= 0.8*L, not an
R-state count.  schedstat wait_sum is the runnable-but-descheduled measure.
"""
import argparse
import collections
from datetime import datetime
import gzip
import json
import os
import re

from analyze import avg, epoch, kv


def dt_records(samples):
    out = []
    for i, s in enumerate(samples):
        dt = 0.0 if i == 0 else max(0.0, s["t"] - samples[i - 1]["t"])
        out.append({**s, "i": i, "dt": dt,
                    "prev_utc": None if i == 0 else samples[i - 1]["utc"]})
    return out


def state_sums(processes):
    return {
        "r_threads": sum(p.get("r_threads", 0) for p in processes),
        "d_threads": sum(p.get("d_threads", 0) for p in processes),
        "s_threads": sum(p.get("s_threads", 0) for p in processes),
        "cpu_active_threads": sum(p.get("cpu_active_threads", 0) for p in processes),
    }


def intervals(records, predicate):
    """Contiguous time intervals satisfying predicate; boundaries are poll-bounded."""
    out = []
    cur = None
    for x in records:
        if x["i"] == 0:
            continue
        yes = predicate(x)
        if yes and cur is None:
            cur = {"start_t": x["t"] - x["dt"], "end_t": x["t"],
                   "start_utc": x.get("prev_utc"), "end_utc": x.get("utc"),
                   "samples": []}
        if yes:
            cur["end_t"] = x["t"]
            cur["end_utc"] = x.get("utc")
            cur["samples"].append(x)
        if cur is not None and (not yes or x is records[-1]):
            cur["duration_s"] = cur["end_t"] - cur["start_t"]
            ss = cur.pop("samples")
            w = sum(y["dt"] for y in ss)
            cur["weight_s"] = w
            for key in ("cpu_cores", "r_threads", "d_threads", "s_threads", "cpu_active_threads"):
                cur["avg_" + key] = sum(y.get(key, 0) * y["dt"] for y in ss) / w if w else 0.0
                cur["max_" + key] = max([y.get(key, 0) for y in ss] or [0])
            out.append(cur)
            cur = None
    return out


def lane_metrics(wall, cpu, lanes, records, lane_basis):
    m = {
        "lanes_L": lanes,
        "lane_basis": lane_basis,
        "wall_s": wall,
        "cpu_time_s": cpu,
        "avg_cores": (cpu / wall) if wall and cpu is not None else None,
        "occupancy_avg_cores_div_L": (cpu / wall / lanes) if wall and cpu is not None and lanes else None,
        "peak_interval_cores": None,
        "peak_runnable_threads": None,
        "avg_runnable_threads": None,
        "avg_cpu_active_threads": None,
        "high_parallel_threshold_cores": 0.8 * lanes if lanes else None,
        "high_parallel_time_s": None,
        "high_parallel_fraction_observed": None,
        "high_parallel_fraction_full_wall_lower_bound": None,
        "observed_window_s": None,
        "observed_coverage_fraction": None,
        "high_intervals": [],
        "low_parallel_intervals_top": [],
        "low_parallel_interval_count": 0,
    }
    if not records or not lanes:
        return m
    records = sorted(records, key=lambda x: (x["i"], x["t"]))
    t0, t1 = records[0]["t"], records[-1]["t"]
    observed = max(0.0, t1 - t0)
    m["observed_window_s"] = observed
    m["observed_coverage_fraction"] = min(1.0, observed / wall) if wall else None
    m["peak_interval_cores"] = max(x.get("cpu_cores", 0) for x in records)
    m["peak_runnable_threads"] = max(x.get("r_threads", 0) for x in records)
    w = sum(x["dt"] for x in records if x["i"] > 0)
    if w:
        m["avg_runnable_threads"] = sum(x.get("r_threads", 0) * x["dt"] for x in records) / w
        m["avg_cpu_active_threads"] = sum(x.get("cpu_active_threads", 0) * x["dt"] for x in records) / w
        m["avg_d_state_threads"] = sum(x.get("d_threads", 0) * x["dt"] for x in records) / w
        m["avg_s_state_threads"] = sum(x.get("s_threads", 0) * x["dt"] for x in records) / w
    threshold = 0.8 * lanes
    high = intervals(records, lambda x: x.get("cpu_cores", 0) >= threshold)
    low = intervals(records, lambda x: x.get("cpu_cores", 0) < threshold)
    high_time = sum(x["duration_s"] for x in high)
    m["high_parallel_time_s"] = high_time
    m["high_parallel_fraction_observed"] = high_time / observed if observed else None
    m["high_parallel_fraction_full_wall_lower_bound"] = high_time / wall if wall else None
    m["high_intervals"] = sorted(high, key=lambda x: -x["duration_s"])[:20]
    m["low_parallel_intervals_top"] = sorted(low, key=lambda x: -x["duration_s"])[:20]
    m["low_parallel_interval_count"] = len(low)
    return m


def tolerant_gzip_lines(path):
    """Read complete lines while a sampler may still be writing its gzip trailer."""
    f = gzip.open(path, "rt")
    try:
        while True:
            try:
                line = f.readline()
            except EOFError:
                break
            if not line:
                break
            yield line
    finally:
        f.close()


def wchan_class(w):
    w = w or "0"
    if w == "0":
        return "running_at_sample_or_unattributed"
    if "futex" in w:
        return "futex_mutex_condvar"
    if "pipe" in w:
        return "pipe"
    if any(x in w for x in ("io_schedule", "wait_on_page", "folio_wait", "writeback", "xfs", "nvme", "blk", "reclaim", "swap", "sync")):
        return "page_block_io_reclaim"
    if any(x in w for x in ("poll", "epoll", "wait_woken", "skb")):
        return "poll_network"
    if "sleep" in w or "hrtimer" in w:
        return "sleep_timer"
    return "other_sleep:" + w


def sched_census(path, pid_stage):
    if not os.path.exists(path):
        return None
    prev = {}
    stages = collections.defaultdict(lambda: {
        "thread_interval_s": 0.0, "running_s": 0.0, "runnable_wait_s": 0.0,
        "sleep_other_s": 0.0, "stat_cpu_s": 0.0, "matched_intervals": 0,
        "state_R_s": 0.0, "state_S_s": 0.0, "state_D_s": 0.0,
        "r_state_no_run_s": 0.0, "end_wchan_residual_s": collections.Counter(),
        "wchan_snapshots": collections.Counter(),
    })
    series = collections.defaultdict(list)
    for line in tolerant_gzip_lines(path):
            x = json.loads(line)
            t = x["t"]
            per = collections.defaultdict(lambda: collections.Counter())
            for row in x["rows"]:
                pid, tid, state, run_ns, wait_ns, slices, wch, ut, st = row
                stage = pid_stage.get(pid, "unknown")
                a = stages[stage]
                a["wchan_snapshots"][wch] += 1
                key = (pid, tid)
                old = prev.get(key)
                if old:
                    dt = t - old[0]
                    dr = (run_ns - old[1]) / 1e9
                    dw = (wait_ns - old[2]) / 1e9
                    dcpu = ((ut - old[3]) + (st - old[4])) / 100.0
                    # A zombie's schedstat is frozen but its PID/task entries can
                    # remain until the parent reaps it.  Counting that interval as
                    # sleep would fabricate wait time after process exit.
                    if dt > 0 and dr >= 0 and dw >= 0 and state != "Z":
                        residual = dt - dr - dw
                        # Clock domains differ slightly; only negative values beyond
                        # a tick are a real accounting discrepancy.
                        if residual < -0.02:
                            a["negative_residual_s"] = a.get("negative_residual_s", 0.0) + (-residual)
                        residual = max(0.0, residual)
                        a["thread_interval_s"] += dt
                        a["running_s"] += dr
                        a["runnable_wait_s"] += dw
                        a["sleep_other_s"] += residual
                        a["stat_cpu_s"] += dcpu
                        a["matched_intervals"] += 1
                        a["state_" + state + "_s"] = a.get("state_" + state + "_s", 0.0) + dt
                        if state == "R" and dr < 0.001:
                            a["r_state_no_run_s"] += dt
                        cls = wchan_class(wch)
                        a["end_wchan_residual_s"][cls] += residual
                        b = per[stage]
                        b["thread_interval_s"] += dt
                        b["running_s"] += dr
                        b["runnable_wait_s"] += dw
                        b["sleep_other_s"] += residual
                        b["stat_cpu_s"] += dcpu
                        b["matched_intervals"] += 1
                        b["r_threads"] += state == "R"
                        b["d_threads"] += state == "D"
                        b["s_threads"] += state in ("S", "I")
                prev[key] = (t, run_ns, wait_ns, ut, st)
            for stage, b in per.items():
                series[stage].append({"t": t, "utc": x["utc"], **dict(b)})
    out = {}
    for stage, a in stages.items():
        q = dict(a)
        q["end_wchan_residual_s"] = dict(q["end_wchan_residual_s"])
        q["wchan_snapshots"] = dict(q["wchan_snapshots"])
        total = q["thread_interval_s"]
        if total:
            q["running_fraction_thread_time"] = q["running_s"] / total
            q["runnable_descheduled_fraction_thread_time"] = q["runnable_wait_s"] / total
            q["sleep_other_fraction_thread_time"] = q["sleep_other_s"] / total
            q["schedstat_vs_proc_stat_cpu_ratio"] = q["running_s"] / q["stat_cpu_s"] if q["stat_cpu_s"] else None
        out[stage] = q
    return {"stages": out, "series": series}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--log")
    ap.add_argument("--scaling-only-current", action="store_true", default=True)
    args = ap.parse_args()
    D = args.dir
    summary = json.load(open(os.path.join(D, "summary.json")))
    ts = json.load(open(os.path.join(D, "timeseries.json")))
    base = json.load(open(os.path.join(D, "analysis.json")))
    log_path = args.log or summary["metadata"]["log"]
    lines = open(log_path, errors="replace").read().splitlines()

    requested_j = 64
    m = re.search(r"(?:^|\s)-j\s+(\d+)(?:\s|$)", next((p["cmdline"] for p in summary["processes"] if p["stage"] == "xsa_driver"), ""))
    if m:
        requested_j = int(m.group(1))
    head = [kv(x) for x in lines if x.startswith("HEAD ")]
    rank_lanes = int(head[-1].get("team", requested_j)) if head else requested_j
    row_marks = [kv(x) for x in lines if x.startswith("PFP_ROW_MARKS ")]
    row_lanes = int(row_marks[-1].get("lanes", requested_j)) if row_marks else requested_j
    shard = [kv(x) for x in lines if x.startswith("build --pfp: SHARD_PROCESSES ")]
    shard_slots = int(shard[-1].get("concurrency", 0)) if shard else None
    basis = {
        "pfp_parse": f"-j {requested_j}; OpenMP worker argument, individual loops can use fewer active lanes",
        "rank_lift_id_parse": f"-j {requested_j}; recursive ID parse worker argument",
        "rank_lift": f"HEAD requested/team={rank_lanes}",
        "vocab": "single-threaded vocab-buckets implementation (no worker argument)",
        "pfp_rows": f"PFP_ROW_MARKS/order waves lanes={row_lanes}; additional band forwarder threads are support, not extra compute lanes",
        "summary_prepass": "one xsa_finish process, serial summary/carry implementation",
        "shard_context": f"one serial stream-context process per in-flight shard; SHARD_PROCESSES concurrency={shard_slots}",
        "shard_writer": f"one single-consumer xsa_finish --from-rows process per in-flight shard; SHARD_PROCESSES concurrency={shard_slots}",
        "assembler": "one xsa_finish --assemble process, serial implementation",
        "xsa_driver": "one Rust driver thread; mostly waits for children",
        "wrapper": "timeout wrapper, no build work",
    }
    lanes = {
        "pfp_parse": requested_j, "rank_lift_id_parse": requested_j,
        "rank_lift": rank_lanes, "vocab": 1, "pfp_rows": row_lanes,
        "summary_prepass": 1, "shard_context": shard_slots,
        "shard_writer": shard_slots, "assembler": 1,
        "xsa_driver": 1, "wrapper": 0,
    }
    assemble_groups = [kv(x) for x in lines if x.startswith("XSA_ASSEMBLE groups=")]
    if assemble_groups:
        inferred = int(assemble_groups[-1].get("groups", 1))
        lanes["assembler"] = inferred
        basis["assembler"] = (f"one xsa_finish --assemble process; XSA_ASSEMBLE groups={inferred}, "
                              "and /proc shows two 64-thread worker bursts (L inferred, not a CLI -j)")
    for p in summary["processes"]:
        lanes.setdefault(p["stage"], None)
        basis.setdefault(p["stage"], "no configured lane count; not used for high-parallel fraction")

    pid_stage = {p["pid"]: p["stage"] for p in summary["processes"]}
    records = dt_records(ts["samples"])
    stage_series = collections.defaultdict(list)
    whole_series = []
    for x in records:
        by = collections.defaultdict(list)
        for p in x["processes"]:
            by[pid_stage.get(p["pid"], "unknown")].append(p)
        for stage, ps in by.items():
            a = {"i": x["i"], "t": x["t"], "utc": x["utc"], "prev_utc": x.get("prev_utc"),
                 "dt": x["dt"], "cpu_cores": sum(p.get("cpu_cores_delta", 0) for p in ps),
                 **state_sums(ps)}
            stage_series[stage].append(a)
        whole_series.append({"i": x["i"], "t": x["t"], "utc": x["utc"],
                             "prev_utc": x.get("prev_utc"), "dt": x["dt"],
                             "cpu_cores": x.get("process_cpu_cores", 0), **state_sums(x["processes"])})

    lane_out = {}
    for stage, ps in base["stages"].items():
        lane_out[stage] = lane_metrics(
            ps["process_lifetime_envelope_s"], ps["cumulative_process_cpu_s"],
            lanes.get(stage), stage_series.get(stage, []), basis.get(stage, "unknown"))
        lane_out[stage]["direct_process_census"] = True
        lane_out[stage]["process_count"] = ps["processes"]
        lane_out[stage]["cumulative_io"] = ps["cumulative_io"]
        lane_out[stage]["cumulative_minflt"] = ps["cumulative_minflt"]
        lane_out[stage]["cumulative_majflt"] = ps["cumulative_majflt"]
        lane_out[stage]["main_thread_ctxt_observed_delta"] = ps["main_thread_ctxt_observed_delta"]

    # Pre-sampler stages have only log evidence.  Their average is reported but
    # a high-parallel fraction is left null (it is not identifiable from a mean).
    phase = base["early_log"]["phase_wall_s"]
    usage = base["early_log"]["child_usage"]
    parse_usage = next((x for x in usage if x.get("stage") == "pfp_parse"), None)
    early = [
        ("pfp_parse", phase.get("parse"), parse_usage.get("cpu_s") if parse_usage else None,
         lanes["pfp_parse"], basis["pfp_parse"], "PFP_CHILD_USAGE wait4 only (no direct samples)"),
        ("rank_lift_id_parse", phase.get("parse P1"), None, lanes["rank_lift_id_parse"],
         basis["rank_lift_id_parse"], "phase log only"),
        ("rank_lift", phase.get("rank P1"), None, lanes["rank_lift"], basis["rank_lift"],
         "phase log + HEAD team only"),
        ("vocab", phase.get("vocab"), None, 1, basis["vocab"], "phase log; serial source shape only"),
    ]
    early_names = set()
    for name, wall, cpu, L, why, evidence in early:
        if wall is None or name in lane_out:
            continue
        early_names.add(name)
        q = lane_metrics(wall, cpu, L, [], why)
        q["direct_process_census"] = False
        q["evidence"] = evidence
        if name == "pfp_parse" and parse_usage:
            q["log_cores_crosscheck"] = parse_usage.get("cores")
            q["peak_rss_kib"] = parse_usage.get("peak_rss_kib")
        lane_out[name] = q

    # Whole-build CPU: all live processes plus their already-reaped children.
    # xsa's cutime/cstime covers pre-sampler children; live children are added
    # once, not again through both their own and xsa's counters.
    # The final poll can catch the wrapper after xsa has exited.  Use the last
    # sample that still contains xsa, so its waited-child counters retain all
    # reaped stages, and add only children still live in that same sample.
    driver_samples = [x for x in ts["samples"]
                      if any(pid_stage.get(p["pid"]) == "xsa_driver" for p in x["processes"])]
    cpu_sample = driver_samples[-1] if driver_samples else (ts["samples"][-1] if ts["samples"] else {"processes": []})
    live_pids = {p["pid"] for p in cpu_sample["processes"]}
    proc_by_pid = {p["pid"]: p for p in summary["processes"]}
    whole_cpu = 0.0
    for pid in live_pids:
        p = proc_by_pid.get(pid)
        if not p:
            continue
        c = p["last_cumulative"]
        whole_cpu += c["utime_s"] + c["stime_s"] + c["user_child_waited_s"] + c["sys_child_waited_s"]
    driver = next((p for p in summary["processes"] if p["stage"] == "xsa_driver"), None)
    if driver and summary["metadata"].get("boot_epoch"):
        start = summary["metadata"]["boot_epoch"] + driver["kernel_starttime_ticks"] / summary["metadata"]["clk_tck"]
        whole_wall = max(0.0, epoch(driver["last_seen_utc"]) - start)
    else:
        whole_wall = base["host"]["sample_span_s"]
    whole = lane_metrics(whole_wall, whole_cpu, requested_j, whole_series,
                         f"build -j {requested_j}; this is the nominal whole-build denominator, not a cap on shard children")
    whole["note"] = ("Whole-build wall starts at xsa exec. CPU is live-process self+waited-child "
                     "counters at the last sample, so pre-sampler parse/rank/vocab CPU is retained. "
                     "High-parallel time is only measurable inside the sampler window; the full-wall "
                     "fraction is a lower bound with unobserved time not credited.")
    whole["cpu_counter"] = "xsa cutime/cstime + all live-process self and waited-child CPU; no double count of reaped children"

    sched = sched_census(os.path.join(D, "sched-trace.jsonl.gz"), pid_stage)
    sched_stages = sched["stages"] if sched else {}
    for stage, q in sched_stages.items():
        # Wall of supplemental sampling is needed to turn thread-time into average
        # runnable-waiting/sleeping thread counts.  It is not a CPU-time denominator.
        ss = sched["series"].get(stage, [])
        observed = max(0.0, ss[-1]["t"] - ss[0]["t"]) if len(ss) > 1 else 0.0
        q["sched_observed_wall_s"] = observed
        if observed:
            q["avg_runnable_waiting_threads"] = q["runnable_wait_s"] / observed
            q["avg_sleep_other_threads"] = q["sleep_other_s"] / observed
            q["avg_running_threads_schedstat"] = q["running_s"] / observed
        if stage in lane_out:
            lane_out[stage]["sched"] = q

    # Exact observed serial gaps (<1 core) and long sub-0.8L intervals.  These
    # are wall intervals, not CPU-time approximations.
    serial_gaps = [x for x in intervals(whole_series, lambda x: x.get("cpu_cores", 0) < 0.8)
                   if x["duration_s"] >= 1.0]
    low_all = intervals(whole_series, lambda x: x.get("cpu_cores", 0) < 0.8 * requested_j)
    out = {
        "definition": {
            "lanes": "L is per-stage configured/requested parallelism, not a fixed host-wide cap.",
            "avg_cores": "CPU_time/wall from /proc utime+stime (wait4 cross-check for early parse).",
            "occupancy": "avg_cores/L; values above 1 would mean the L model is too small.",
            "high_parallel": "interval CPU-time rate >=0.8*L. R-state alone is never counted as running.",
            "full_wall_lower_bound": "observed high-parallel seconds divided by full stage wall; unobserved time gets no credit.",
            "runnable_descheduled": "schedstat wait_sum delta; sleeping/other is thread wall minus run_time and wait_time.",
            "wchan_limit": "end-of-interval wchan attribution is approximate; futex/pipe/page classes are not additive CPU time.",
            "scaling": "Only L=64 is exercised by this build. No wall(L) scaling claim is made from unrelated historical ladders.",
        },
        "requested_build_lanes": requested_j,
        "shard_slots": shard_slots,
        "whole_build": whole,
        "stages": lane_out,
        "serial_gaps_under_0_8_cpu": sorted(serial_gaps, key=lambda x: -x["duration_s"])[:30],
        "serial_gap_count": len(serial_gaps),
        "serial_gap_total_s": sum(x["duration_s"] for x in serial_gaps),
        "low_parallel_intervals_top": sorted(low_all, key=lambda x: -x["duration_s"])[:20],
        "low_parallel_interval_count": len(low_all),
        "early_sampler_gap": {
            "note": "rank/vocab/parse-P1 predate the direct sampler; high-parallel fractions are null, not zero.",
            "xsa_last_cumulative_self_cpu_s": None,
            "pre_sampler_waited_child_cpu_s": None,
        },
        "scaling_points_current_build": [
            {"stage": k, "L": v.get("lanes_L"), "wall_s": v.get("wall_s"),
             "avg_cores": v.get("avg_cores"), "occupancy": v.get("occupancy_avg_cores_div_L")}
            for k, v in lane_out.items()
        ],
    }
    # Preserve exact pre-sampler child CPU facts rather than allocating them to stages.
    if driver:
        c = driver["last_cumulative"]
        out["early_sampler_gap"]["xsa_last_cumulative_self_cpu_s"] = c["utime_s"] + c["stime_s"]
        out["early_sampler_gap"]["xsa_last_cumulative_waited_child_cpu_s"] = c["user_child_waited_s"] + c["sys_child_waited_s"]
    with open(os.path.join(D, "lane-analysis.json"), "w") as f:
        json.dump(out, f, indent=2, sort_keys=True)
    if sched:
        with open(os.path.join(D, "sched-stage-timeseries.json"), "w") as f:
            json.dump({"stages": sched["series"]}, f, separators=(",", ":"))

    # Compact Markdown table.  Null high fractions are "not sampled", never 0.
    def pct(x):
        return "N/A" if x is None else f"{100*x:.1f}%"
    def num(x, n=2):
        return "N/A" if x is None else f"{x:.{n}f}"
    rows = [("WHOLE BUILD", whole)]
    order = ["pfp_parse", "rank_lift_id_parse", "rank_lift", "vocab", "pfp_rows",
             "summary_prepass", "shard_context", "shard_writer", "assembler", "xsa_driver", "wrapper"]
    for stage in order:
        if stage in lane_out:
            rows.append((stage, lane_out[stage]))
    for stage in sorted(set(lane_out) - set(order)):
        rows.append((stage, lane_out[stage]))
    md = ["| stage | L | wall s | CPU s | avg cores | occupancy avg/L | peak interval cores | peak runnable threads | high-parallel fraction (observed) | high fraction of full wall (lower bound) |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, q in rows:
        md.append(f"| {name} | {q.get('lanes_L')} | {num(q.get('wall_s'))} | {num(q.get('cpu_time_s'))} | {num(q.get('avg_cores'))} | {pct(q.get('occupancy_avg_cores_div_L'))} | {num(q.get('peak_interval_cores'))} | {q.get('peak_runnable_threads')} | {pct(q.get('high_parallel_fraction_observed'))} | {pct(q.get('high_parallel_fraction_full_wall_lower_bound'))} |")
    with open(os.path.join(D, "lane-table.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    print("serial gaps", len(serial_gaps), "total_s", out["serial_gap_total_s"],
          "low-L intervals", len(low_all), "sched stages", sorted(sched_stages))


if __name__ == "__main__":
    main()