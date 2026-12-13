#!/usr/bin/env python3
"""Combine the two polling windows into the final lane-normalized receipt."""
import json
import os
import re
from datetime import datetime, timezone

from analyze import epoch, kv
from lane_report import dt_records, intervals, sched_census, state_sums

D = os.path.dirname(os.path.abspath(__file__))
main = json.load(open(os.path.join(D, "lane-analysis.json")))
cont = json.load(open(os.path.join(D, "continuation", "lane-analysis.json")))
main_a = json.load(open(os.path.join(D, "analysis.json")))
cont_a = json.load(open(os.path.join(D, "continuation", "analysis.json")))
pid_stage = {}
for summary_path in ("summary.json", "continuation/summary.json"):
    for p in json.load(open(os.path.join(D, summary_path)))["processes"]:
        pid_stage[p["pid"]] = p["stage"]
sched = sched_census(os.path.join(D, "sched-trace.jsonl.gz"), pid_stage)
with open(os.path.join(D, "sched-analysis-combined.json"), "w") as f:
    json.dump(sched, f, indent=2, sort_keys=True)
ms = json.load(open(os.path.join(D, "summary.json")))
cs = json.load(open(os.path.join(D, "continuation", "summary.json")))
log_path = ms["metadata"]["log"]
lines = open(log_path, errors="replace").read().splitlines()


def iso(epoch_s):
    return datetime.fromtimestamp(epoch_s, timezone.utc).isoformat()


def start_epoch(summary, p):
    return summary["metadata"]["boot_epoch"] + p["kernel_starttime_ticks"] / summary["metadata"]["clk_tck"]


def last_epoch(p):
    return epoch(p["last_seen_utc"])


def by_stage(summary, stage):
    return [p for p in summary["processes"] if p["stage"] == stage]


driver_c = by_stage(cs, "xsa_driver")[0]
build_start = start_epoch(cs, driver_c)
build_wall_log = None
for line in lines:
    m = re.match(r"WALL ([0-9.]+) s", line)
    if m:
        build_wall_log = float(m.group(1))
build_end = build_start + build_wall_log
rows_p = by_stage(ms, "pfp_rows")[0]
rows_start, rows_end = start_epoch(ms, rows_p), last_epoch(rows_p)
ctx = by_stage(cs, "shard_context")
wr = by_stage(cs, "shard_writer")
asm = by_stage(cs, "assembler")[0]
ctx_start = min(start_epoch(cs, p) for p in ctx)
ctx_end = max(last_epoch(p) for p in ctx)
wr_start = min(start_epoch(cs, p) for p in wr)
wr_end = max(last_epoch(p) for p in wr)
asm_start, asm_end = start_epoch(cs, asm), last_epoch(asm)
context_log_walls = []
for line in lines:
    m = re.match(r"build --pfp: shard \d+ context ([0-9.]+)s", line)
    if m:
        context_log_walls.append(float(m.group(1)))
pre_spawn = max(context_log_walls) - cont["stages"]["shard_context"]["wall_s"]
scheduler_start = ctx_start - pre_spawn

timeline = {
    "build_start_utc": iso(build_start),
    "build_end_from_WALL_utc": iso(build_end),
    "build_wall_log_s": build_wall_log,
    "pfp_rows_start_utc": iso(rows_start),
    "pfp_rows_end_utc": iso(rows_end),
    "shard_children_first_start_utc": iso(ctx_start),
    "shard_context_last_end_utc": iso(ctx_end),
    "shard_writer_last_end_utc": iso(wr_end),
    "assembler_start_utc": iso(asm_start),
    "assembler_end_utc": iso(asm_end),
    "inferred_shard_scheduler_start_utc": iso(scheduler_start),
    "inferred_pre_spawn_input_setup_s": pre_spawn,
    "serial_intervals": [
        {"name": "post-vocab to pfp_rows spawn", "start_utc": iso(build_start + 111.949889 + 1.941 + 6.029 + 99.245),
         "end_utc": iso(rows_start), "wall_s": rows_start - (build_start + 111.949889 + 1.941 + 6.029 + 99.245),
         "evidence": "log phase walls + pfp_rows kernel start; setup/hash CPU not separable"},
        {"name": "pfp_rows exit to shard scheduler timer", "start_utc": iso(rows_end),
         "end_utc": iso(scheduler_start), "wall_s": scheduler_start - rows_end,
         "evidence": "xsa single-process setup before summary_band_driver"},
        {"name": "shard pre-spawn input/journal setup", "start_utc": iso(scheduler_start),
         "end_utc": iso(ctx_start), "wall_s": pre_spawn,
         "evidence": "max context log wall (common timer) minus direct child lifetime envelope"},
        {"name": "last shard child exit to assembler spawn", "start_utc": iso(ctx_end),
         "end_utc": iso(asm_start), "wall_s": asm_start - ctx_end,
         "evidence": "kernel starts/last-seen + log; fold/trailer/package work"},
        {"name": "assembler exit to build exit", "start_utc": iso(asm_end),
         "end_utc": iso(build_end), "wall_s": build_end - asm_end,
         "evidence": "assembler kernel last-seen + /usr/bin/time WALL"},
    ],
}

whole = dict(cont["whole_build"])
main_w = main["whole_build"]
obs = main_w["observed_window_s"] + cont["whole_build"]["observed_window_s"]
high = main_w["high_parallel_time_s"] + cont["whole_build"]["high_parallel_time_s"]
whole.update({
    "wall_s": cont["whole_build"]["wall_s"],
    "cpu_time_s": cont["whole_build"]["cpu_time_s"],
    "avg_cores": cont["whole_build"]["cpu_time_s"] / cont["whole_build"]["wall_s"],
    "occupancy_avg_cores_div_L": cont["whole_build"]["cpu_time_s"] / cont["whole_build"]["wall_s"] / 64,
    "peak_interval_cores": max(main_w["peak_interval_cores"], cont["whole_build"]["peak_interval_cores"]),
    "peak_runnable_threads": max(main_w["peak_runnable_threads"], cont["whole_build"]["peak_runnable_threads"]),
    "high_parallel_time_s": high,
    "observed_window_s": obs,
    "high_parallel_fraction_observed": high / obs,
    "high_parallel_fraction_full_wall_lower_bound": high / cont["whole_build"]["wall_s"],
    "observation_windows": [
        {"name": "main", "started_utc": ms["metadata"]["started_utc"], "ended_utc": ms["metadata"]["ended_utc"],
         "samples": ms["metadata"]["sample_count"], "high_parallel_time_s": main_w["high_parallel_time_s"]},
        {"name": "continuation", "started_utc": cs["metadata"]["started_utc"], "ended_utc": cs["metadata"]["ended_utc"],
         "samples": cs["metadata"]["sample_count"], "high_parallel_time_s": cont["whole_build"]["high_parallel_time_s"]},
    ],
    "unobserved_gap_between_windows_s": epoch(cs["metadata"]["started_utc"]) - epoch(ms["metadata"]["ended_utc"]),
    "log_wall_crosscheck_s": build_wall_log,
})

stages = {}
for name in ("pfp_parse", "rank_lift_id_parse", "rank_lift", "vocab", "pfp_rows"):
    stages[name] = main["stages"][name]
for name in ("shard_context", "shard_writer", "assembler"):
    stages[name] = cont["stages"][name]
# summary-prepass is only a phase line in this build; attach the log's exact wall.
stages["summary_prepass"] = {
    "lanes_L": 1, "wall_s": main_a["early_log"]["phase_wall_s"].get("summary-prepass"),
    "cpu_time_s": None, "avg_cores": None, "occupancy_avg_cores_div_L": None,
    "high_parallel_fraction_observed": None, "high_parallel_fraction_full_wall_lower_bound": None,
    "peak_interval_cores": None, "peak_runnable_threads": None,
    "lane_basis": "one serial xsa_finish --summary-prepass process; 21 ms, shorter than polling interval",
    "evidence": "log wall only, no direct sample",
}

# Reconstruct every whole-build low/high interval (the lane JSON retains top 20).
def whole_records(Dname):
    s = json.load(open(os.path.join(D, Dname, "summary.json")))
    t = json.load(open(os.path.join(D, Dname, "timeseries.json")))
    pid_stage = {p["pid"]: p["stage"] for p in s["processes"]}
    out = []
    for x in dt_records(t["samples"]):
        out.append({"i": x["i"], "t": x["t"], "utc": x["utc"], "prev_utc": x.get("prev_utc"),
                    "dt": x["dt"], "cpu_cores": x.get("process_cpu_cores", 0),
                    **state_sums(x["processes"])})
    return out

low_rows, high_rows = [], []
for window in (".", "continuation"):
    rec = whole_records(window)
    label = "main" if window == "." else "continuation"
    for kind, pred, dest in (("low", lambda x: x["cpu_cores"] < 0.8 * 64, low_rows),
                             ("high", lambda x: x["cpu_cores"] >= 0.8 * 64, high_rows)):
        for q in intervals(rec, pred):
            dest.append({"window": label, "kind": kind, **q})
for name in ("pfp_rows",):
    q = main["stages"][name]
    for kind, key in (("low", "low_parallel_intervals_top"), ("high", "high_intervals")):
        for x in q[key]:
            low_rows.append({"window": "pfp_rows:" + kind, **x}) if kind == "low" else high_rows.append({"window": "pfp_rows:" + kind, **x})
for name in ("shard_context", "shard_writer", "assembler"):
    q = cont["stages"][name]
    for kind, key in (("low", "low_parallel_intervals_top"), ("high", "high_intervals")):
        for x in q[key]:
            (low_rows if kind == "low" else high_rows).append({"window": name + ":" + kind, **x})

keys = ["window", "start_utc", "end_utc", "duration_s", "avg_cpu_cores", "max_cpu_cores",
        "avg_r_threads", "max_r_threads", "avg_d_threads", "avg_s_threads", "avg_cpu_active_threads"]
for filename, rows in (("low-parallel-intervals.tsv", low_rows), ("high-parallel-intervals.tsv", high_rows)):
    with open(os.path.join(D, filename), "w") as f:
        f.write("\t".join(keys) + "\n")
        for q in sorted(rows, key=lambda x: x.get("start_utc") or ""):
            f.write("\t".join(str(q.get(k)) for k in keys) + "\n")

summary = {
    "build": {
        "identity": next(x for x in lines if x.startswith("XSA_IDENTITY ")),
        "command": next(p["cmdline"] for p in ms["processes"] if p["stage"] == "xsa_driver"),
        "requested_j": 64,
        "shards": 64,
        "range_summaries": True,
        "final_log_wall_s": build_wall_log,
        "final_bytes": 7780454408,
        "final_sha256": "5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7",
        "parent_reported_rc": 0,
    },
    "timeline": timeline,
    "whole_build": whole,
    "stages": stages,
    "sched_wait": sched["stages"],
    "pfp_rows_timers": main_a["pfp_rows"],
    "host": {"main": main_a["host"], "continuation": cont_a["host"]},
    "note": "High fractions use CPU-time rates >=0.8L; early log-only stages have no identifiable high fraction.",
}
with open(os.path.join(D, "receipt-summary.json"), "w") as f:
    json.dump(summary, f, indent=2, sort_keys=True)

md = ["| stage | L | wall s | CPU s | avg cores | occupancy avg/L | peak interval cores | peak runnable threads | high fraction observed | high fraction full wall (lower bound) |",
      "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
rows = [("WHOLE BUILD", whole)] + [(x, stages[x]) for x in ("pfp_parse", "rank_lift_id_parse", "rank_lift", "vocab", "pfp_rows", "summary_prepass", "shard_context", "shard_writer", "assembler")]
def num(x, n=2):
    return "N/A" if x is None else f"{x:.{n}f}"
def pct(x):
    return "N/A" if x is None else f"{100*x:.1f}%"
for name, q in rows:
    md.append(f"| {name} | {q.get('lanes_L')} | {num(q.get('wall_s'))} | {num(q.get('cpu_time_s'))} | {num(q.get('avg_cores'))} | {pct(q.get('occupancy_avg_cores_div_L'))} | {num(q.get('peak_interval_cores'))} | {q.get('peak_runnable_threads')} | {pct(q.get('high_parallel_fraction_observed'))} | {pct(q.get('high_parallel_fraction_full_wall_lower_bound'))} |")
open(os.path.join(D, "stage-lane-table.md"), "w").write("\n".join(md) + "\n")
print("\n".join(md))
print(json.dumps(timeline, indent=2))
print("combined high", high, "observed", obs, high / obs, "full lower", high / cont["whole_build"]["wall_s"])
print("interval rows", len(low_rows), len(high_rows))
