#!/usr/bin/env python3
"""Supplemental read-only per-thread schedstat/wchan sampler.

schedstat's wait_sum is time on a CPU runqueue (runnable but not running).
The residual of thread wall time minus schedstat run_time and wait_time is
sleep/other time.  wchan at the same instant helps separate futex/pipe sleeps
from page/block-I/O waits.  All values are cumulative kernel counters; short
lived threads can be missed and end-of-interval wchan attribution is coarse.
"""
import argparse
import collections
import gzip
import json
import os
import signal
import time
from datetime import datetime, timezone

from sampler import CLK, all_proc_stats, descendants, now_iso, proc_stat, read_text

STOP = False


def schedstat(pid, tid):
    s = read_text(f"/proc/{pid}/task/{tid}/schedstat")
    if not s:
        return None
    p = s.split()
    try:
        return {"run_ns": int(p[0]), "wait_ns": int(p[1]), "timeslices": int(p[2])}
    except (ValueError, IndexError):
        return None


def wchan(pid, tid):
    s = read_text(f"/proc/{pid}/task/{tid}/wchan")
    return (s or "").strip() or "0"


def stop(signum, frame):
    global STOP
    STOP = True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=int, required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--interval", type=float, default=0.5)
    ap.add_argument("--duration", type=float, default=1200)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    started = now_iso()
    mono0 = time.monotonic()
    deadline = mono0 + args.duration
    count = 0
    raw = gzip.open(os.path.join(args.outdir, "sched-trace.jsonl.gz"), "wt", compresslevel=3)
    while not STOP and time.monotonic() < deadline:
        tick = time.monotonic()
        stats = all_proc_stats()
        if args.root not in stats:
            break
        tree = descendants(args.root, stats)
        rows = []
        for pid in sorted(tree):
            taskdir = f"/proc/{pid}/task"
            try:
                tids = [int(x) for x in os.listdir(taskdir) if x.isdigit()]
            except OSError:
                continue
            for tid in tids:
                st = proc_stat(pid, tid)
                ss = schedstat(pid, tid)
                if st is None or ss is None:
                    continue
                rows.append([pid, tid, st["state"], ss["run_ns"], ss["wait_ns"],
                             ss["timeslices"], wchan(pid, tid), st["utime"], st["stime"]])
        raw.write(json.dumps({"t": tick - mono0, "utc": now_iso(), "rows": rows}, separators=(",", ":")) + "\n")
        count += 1
        time.sleep(max(0.0, args.interval - (time.monotonic() - tick)))
    raw.close()
    meta = {"root": args.root, "started_utc": started, "ended_utc": now_iso(),
            "interval_s": args.interval, "samples": count, "clk_tck": CLK}
    with open(os.path.join(args.outdir, "sched-metadata.json"), "w") as f:
        json.dump(meta, f, indent=2, sort_keys=True)
    print(json.dumps(meta))


if __name__ == "__main__":
    main()