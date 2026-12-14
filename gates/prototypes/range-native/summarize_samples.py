#!/usr/bin/env python3
"""Aggregate sample_run.py JSONL by phase (CPU delta, wall, RSS, states)."""
import gzip
import json
from pathlib import Path
import sys

def read_text(path):
    p = Path(path)
    if p.suffix == ".gz":
        with gzip.open(p, "rt") as f:
            return f.read()
    return p.read_text()

samples = [json.loads(line) for line in read_text(sys.argv[1]).splitlines()]
summary = json.loads(read_text(sys.argv[2]))
phases = {}
prev = None
for s in samples:
    if prev is None:
        prev = s
        continue
    dt = s["t_s"] - prev["t_s"]
    cpu = max(0.0, s["tree_cpu_s"] - prev["tree_cpu_s"])
    # Attribute the interval to the phase in which it started.
    key = prev["phase"]
    p = phases.setdefault(key, {"samples": 0, "cpu_s": 0.0, "wall_s": 0.0,
                               "max_tree_rss_kib": 0, "max_contexts": 0,
                               "max_writers": 0, "thread_states": {}})
    p["samples"] += 1
    p["cpu_s"] += cpu
    p["wall_s"] += dt
    p["max_tree_rss_kib"] = max(p["max_tree_rss_kib"], s["tree_rss_kib"])
    for state, count in s["thread_states"].items():
        p["thread_states"][state] = p["thread_states"].get(state, 0) + count
    # Process/context counts belong to the sample's own phase.  Avoid the
    # one-sample boundary ambiguity in the phase label.
    own = phases.setdefault(s["phase"], {"samples": 0, "cpu_s": 0.0, "wall_s": 0.0,
                                       "max_tree_rss_kib": 0, "max_contexts": 0,
                                       "max_writers": 0, "thread_states": {}})
    own["max_contexts"] = max(own["max_contexts"], s["contexts"])
    own["max_writers"] = max(own["max_writers"], s["writers"])
    own["max_tree_rss_kib"] = max(own["max_tree_rss_kib"], s["tree_rss_kib"])
    prev = s
out = {"phases": phases, "transitions": summary["transitions"],
       "wall_s": summary["wall_s"], "returncode": summary["returncode"]}
for p in phases.values():
    if p["wall_s"]:
        p["avg_cores"] = p["cpu_s"] / p["wall_s"]
print(json.dumps(out, indent=2))
