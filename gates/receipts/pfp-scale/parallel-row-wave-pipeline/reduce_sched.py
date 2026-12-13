#!/usr/bin/env python3
"""Reduce sched_sampler.py traces to per-thread CPU/wait/wchan evidence."""
import collections, gzip, json, sys
from pathlib import Path

def main(root):
    root = Path(root)
    raw = root / "sched-trace.jsonl.gz"
    if not raw.exists():
        return
    per = {}
    wchan_samples = collections.Counter()
    samples = 0
    with gzip.open(raw, "rt") as f:
        for line in f:
            rec = json.loads(line)
            samples += 1
            seen = set()
            for row in rec["rows"]:
                pid, tid, state, run_ns, wait_ns, slices, wchan, utime, stime = row
                d = per.setdefault(tid, {"pid": pid, "run_ns": 0, "wait_ns": 0,
                                         "utime": 0, "stime": 0, "wchan": collections.Counter()})
                d["run_ns"] = max(d["run_ns"], run_ns)
                d["wait_ns"] = max(d["wait_ns"], wait_ns)
                d["utime"] = max(d["utime"], utime)
                d["stime"] = max(d["stime"], stime)
                if tid not in seen:
                    d["wchan"][wchan] += 1
                    seen.add(tid)
                wchan_samples[wchan] += 1
    threads = []
    for tid, d in per.items():
        threads.append({
            "tid": tid, "pid": d["pid"],
            "run_s": d["run_ns"] / 1e9, "wait_s": d["wait_ns"] / 1e9,
            "cpu_s": (d["utime"] + d["stime"]) / 100,
            "dominant_wchan": d["wchan"].most_common(3),
        })
    threads.sort(key=lambda x: x["cpu_s"], reverse=True)
    total_run = sum(t["run_s"] for t in threads)
    total_wait = sum(t["wait_s"] for t in threads)
    total_cpu = sum(t["cpu_s"] for t in threads)
    out = {
        "samples": samples,
        "threads_observed": len(threads),
        "run_s": total_run,
        "runnable_wait_s": total_wait,
        "thread_cpu_s": total_cpu,
        "sleep_or_other_s": max(0.0, total_cpu - total_run - total_wait),
        "wchan_samples": wchan_samples.most_common(),
        "top_threads": threads[:16],
        "thread_cpu_quantiles": {
            "max": threads[0]["cpu_s"] if threads else 0,
            "median": threads[len(threads)//2]["cpu_s"] if threads else 0,
            "min": threads[-1]["cpu_s"] if threads else 0,
        },
    }
    (root / "sched-summary.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: out[k] for k in ("samples","threads_observed","run_s","runnable_wait_s","thread_cpu_s","sleep_or_other_s")}, indent=2))

if __name__ == "__main__":
    for arg in sys.argv[1:]:
        main(arg)
