#!/usr/bin/env python3
"""Occupancy and range-tail summary from a range-fragment session stderr.

Reads RANGE_FRAG_SCAN / RANGE_FRAG_RANGE lines (end_s + wall_s emitted by M3)
and prints per-phase makespan, sum/lane ideal time, serial tail, peak concurrent
ranges, and high-parallel fraction (fraction of the range-active span with at
least half of the configured lanes busy).  GNU time is read separately.
"""
import argparse
import json
import re
import sys
from pathlib import Path

SCAN_RE = re.compile(r"RANGE_FRAG_SCAN g=(\d+) rows=(\d+) wall_s=([0-9.]+) end_s=([0-9.]+) retained=(\d+)")
RUN_RE = re.compile(r"RANGE_FRAG_RANGE g=(\d+) rows=(\d+) .* wall_s=([0-9.]+) end_s=([0-9.]+)")


def summarize(events, lanes):
    if not events:
        return {}
    intervals = sorted(((e - w, e, w) for _, w, e in events))
    # Split into contiguous activity phases (between batches the collector is
    # silent while the next retained prefix is ordered).
    phases = []
    cur = []
    cur_end = None
    for a, b, w in intervals:
        if cur and a - cur_end > 1.0:
            phases.append(cur)
            cur = []
        cur.append((a, b, w))
        cur_end = b if cur_end is None or not cur[:-1] else max(cur_end, b)
    if cur:
        phases.append(cur)

    def phase_stats(items):
        t0 = min(a for a, _, _ in items)
        t1 = max(b for _, b, _ in items)
        total_wall = sum(w for _, _, w in items)
        ideal = total_wall / float(lanes)
        active = 0.0
        hp = 0.0
        times = sorted(set([t0, t1] + [a for a, _, _ in items] + [b for _, b, _ in items]))
        peak = 0
        for i in range(len(times) - 1):
            t = times[i]
            dt = times[i + 1] - t
            busy = sum(1 for a, b, _ in items if a <= t < b)
            peak = max(peak, busy)
            active += busy * dt
            if busy * 2 >= lanes:
                hp += dt
        makespan = t1 - t0
        return {
            "ranges": len(items),
            "makespan_s": round(makespan, 6),
            "sum_range_wall_s": round(total_wall, 6),
            "ideal_lane_wall_s": round(ideal, 6),
            "serial_tail_s": round(makespan - ideal, 6),
            "peak_concurrent_ranges": peak,
            "average_concurrent_ranges": round(active / max(makespan, 1e-9), 3),
            "high_parallel_fraction": round(hp / max(makespan, 1e-9), 4),
            "range_wall_min_s": round(min(w for _, _, w in items), 6),
            "range_wall_max_s": round(max(w for _, _, w in items), 6),
        }

    pstats = [phase_stats(items) for items in phases]
    t0 = min(p["makespan_s"] for p in pstats) * 0
    total_makespan = sum(p["makespan_s"] for p in pstats)
    total_ideal = sum(p["ideal_lane_wall_s"] for p in pstats)
    hp_weighted = sum(p["high_parallel_fraction"] * p["makespan_s"] for p in pstats) / max(total_makespan, 1e-9)
    out = phase_stats(intervals)
    out.update({
        "phases": len(pstats),
        "phase_active_makespan_s": round(total_makespan, 6),
        "phase_ideal_lane_wall_s": round(total_ideal, 6),
        "phase_serial_tail_s": round(total_makespan - total_ideal, 6),
        "high_parallel_fraction_active": round(hp_weighted, 4),
        "per_phase": pstats,
    })
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stages_stderr", type=Path)
    ap.add_argument("--lanes", type=int, default=16)
    ap.add_argument("--time-log", type=Path)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    text = a.stages_stderr.read_text(errors="replace")
    lanes = a.lanes
    m = re.search(r"RANGE_FRAG_RETAIN .*lanes=(\d+)", text)
    if m:
        lanes = int(m.group(1))
    scans = [(int(g), w, e) for g, rows, w, e, r in SCAN_RE.findall(text) for w, e in [(float(w), float(e))]]
    runs = [(int(g), w, e) for g, rows, w, e in RUN_RE.findall(text) for w, e in [(float(w), float(e))]]
    out = {
        "lanes": lanes,
        "scan": summarize(scans, lanes),
        "replay": summarize(runs, lanes),
    }
    if a.time_log and a.time_log.is_file():
        t = a.time_log.read_text(errors="replace")
        def grab(pat, cast=float):
            mm = re.search(pat, t)
            return cast(mm.group(1)) if mm else None
        user = grab(r"User time \(seconds\): ([0-9.]+)")
        sys_ = grab(r"System time \(seconds\): ([0-9.]+)")
        wall = grab(r"Elapsed \(wall clock\) time.*?: ([0-9:.]+)", str)
        if wall and ":" in wall:
            parts = [float(x) for x in wall.split(":")]
            wall = sum(x * (60 ** i) for i, x in enumerate(reversed(parts)))
        rss = grab(r"Maximum resident set size \(kbytes\): (\d+)", int)
        if user is not None and sys_ is not None and wall:
            out["process"] = {
                "user_s": user, "sys_s": sys_, "wall_s": round(wall, 3),
                "cpu_occupancy": round((user + sys_) / wall, 3),
                "occupancy_vs_lanes": round((user + sys_) / (wall * lanes), 4),
                "max_rss_kib": rss,
            }
    if a.json:
        print(json.dumps(out, sort_keys=True))
    else:
        print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
