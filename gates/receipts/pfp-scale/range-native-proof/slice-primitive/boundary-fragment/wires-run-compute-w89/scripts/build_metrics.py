#!/usr/bin/env python3
"""Summarize W89 arm logs into metrics/metrics.json (and a 100 GB projection)."""
import json
import re
from pathlib import Path

R = Path(__file__).resolve().parent.parent
L = R / "logs"

ARMS = [
    "base-100m-pipe16", "final-100m-pipe16", "final-100m-pipe16-journal",
    "final-100m-pipe16-verify",
    "base-100m-ret16", "final-100m-ret16", "base-100m-ret128", "final-100m-ret128",
    "base-1g-pipe160", "final-1g-pipe160", "base-1g-pipe256", "final-1g-pipe256",
    "base-1g-ret142", "final-1g-ret142",
    "matched-100m-pipe16-base-r1", "matched-100m-pipe16-final-r1",
    "matched-100m-pipe16-final-r2", "matched-100m-pipe16-base-r2",
]
DEV = [
    "base-1g-pipe160", "a-1g-pipe160", "pair2-base-1g-pipe160", "pair2-a-1g-pipe160",
    "exp-c64-1g-pipe160", "exp-cd64-1g-pipe160", "exp-e32-1g-pipe160",
    "mp1g-f32-1", "mp1g-f32-2", "mp1g-e32-1", "mp1g-e32-2", "mp1g-cd64-1",
    "mp100-base-1", "mp100-base-2", "mp100-c64-1", "mp100-c64-2",
    "mp100-cd64-1", "mp100-cd64-2", "mp100-e32-1", "mp100-e32-2",
    "pair5-c64-100m-pipe16", "pair5-cd64-100m-pipe16",
    "exp-c64-100m-pipe16", "exp-e32-100m-pipe16",
]


def fields(line):
    return dict(x.split("=", 1) for x in line.split()[1:] if "=" in x)


def one(lines, prefix):
    for line in lines:
        if line.startswith(prefix + " "):
            return fields(line)
    return {}


def secs(t):
    if t is None:
        return None
    if ":" not in t:
        return float(t)
    p = t.split(":")
    return int(p[0]) * 3600 + int(p[1]) * 60 + float(p[2]) if len(p) == 3 else int(p[0]) * 60 + float(p[1])


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse(d):
    if not d.is_dir():
        return None
    t = (d / "time.txt").read_text() if (d / "time.txt").exists() else ""

    def g(k):
        m = re.search(k + r"[^\d]*([\d:,]+)", t)
        return m.group(1) if m else None

    st = None
    for name in ("helper-stages.stderr", "stages-file.stderr", "stages.stderr"):
        if (d / name).exists():
            st = (d / name).read_text().splitlines()
            break
    st = st or []
    jp = one(st, "RANGE_FRAG_JOB_PIPELINE")
    op = one(st, "RANGE_FRAG_OVERLAP_PHASES")
    sp = one(st, "RANGE_FRAG_SESSION_PHASES")
    og = one(st, "ONE_EXPANSION_GRID")
    md = one(st, "RANGE_FRAG_M1_DIRECT")
    wph = one(st, "RANGE_FRAG_WIRES_PHASES")
    rph = one(st, "RANGE_FRAG_RETAIN")
    expand_s = num(jp.get("expand_s"))
    pipe_block = num(jp.get("pipe_block_s"))
    active = None if expand_s is None or pipe_block is None else round(expand_s - pipe_block, 3)
    lam = num(op.get("lane_occupancy"))
    active_occ = None
    if op and jp:
        work = sum(num(jp.get(k)) or 0 for k in ("order_s", "grid_s", "tile_plan_s"))
        work += active or 0
        wall = num(op.get("stream_wall_s"))
        lanes = num(op.get("order_workers"))
        active_occ = round(min(1.0, work / (lanes * wall)), 6) if wall and lanes else None
    return {
        "load_before": (d / "load-before.txt").read_text().split()[0] if (d / "load-before.txt").exists() else None,
        "load_after": (d / "load-after.txt").read_text().split()[0] if (d / "load-after.txt").exists() else None,
        "wall_s": secs(g(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\):")),
        "user_s": num(g(r"User time \(seconds\):")),
        "sys_s": num(g("System time")),
        "maxrss_kib": int(g("Maximum resident").replace(",", "")) if g("Maximum resident") else None,
        "index_pin": (d / "index.sha256").read_text().split()[0] if (d / "index.sha256").exists() else None,
        "index_bytes": int((d / "index.size").read_text().strip()) if (d / "index.size").exists() else None,
        "stream_wall_s": num(op.get("stream_wall_s")),
        "total_cpu_s": num(op.get("total_cpu_s")),
        "proc_cpu_s": num(op.get("proc_cpu_s")),
        "child_cpu_s": num(op.get("child_cpu_s")),
        "avg_cores": num(op.get("avg_cores")),
        "lanes": int(op.get("order_workers") or 0) or None,
        "expand_threads": int(op.get("expand_threads") or 0) or None,
        "active_range_cap": int(op.get("active_range_cap") or 0) or None,
        "lane_occupancy_printed": lam,
        "active_occupancy_excl_pipe_block": active_occ,
        "order_s": num(jp.get("order_s")),
        "grid_s": num(jp.get("grid_s")),
        "tile_plan_s": num(jp.get("tile_plan_s")),
        "expand_s": expand_s,
        "expand_active_s": active,
        "pipe_block_s": pipe_block,
        "sink_s": num(jp.get("sink_s")),
        "drain_wait_s": num(jp.get("drain_wait_s")),
        "cat_wait_s": num(jp.get("cat_wait_s")),
        "merge_s": num(jp.get("merge_s")),
        "scan_wall_sum_s": num(jp.get("scan_wall_sum")),
        "emit_wall_sum_s": num(jp.get("emit_wall_sum")),
        "tiles": int(jp.get("tiles") or 0) or None,
        "jobs": int(jp.get("jobs") or 0) or None,
        "order_desc": int(jp.get("order_desc") or 0) or None,
        "expand_rows": int(jp.get("expand_rows") or 0) or None,
        "pool_cap": int(jp.get("pool_cap") or 0) or None,
        "peak_retained_slots": int(jp.get("peak_retained_slots") or 0) or None,
        "wires_s": num(wph.get("wires_s")),
        "session_wall_s": num(sp.get("session_wall_s")),
        "retained_ranges": int(rph.get("retained_ranges") or 0) if rph else None,
        "m1_direct": md or None,
        "grid_counters": {k: og[k] for k in (
            "rows", "local_runs", "closed_runs", "pos_singletons", "zero_singletons",
            "ties", "homog_ties", "mixed_ties", "successor_reads", "slot_cache_reads",
            "after_head", "heap_ops", "cache_verify_mismatches", "order_cached",
            "order_monotonic_checks", "run_seam_calls", "grid_cpu_s", "m11_samples_seed")
            if k in og} or None,
    }


arms = {}
for a in ARMS:
    v = parse(L / a)
    if v:
        arms[a] = v
dev = {a: parse(L / "dev" / a) for a in DEV if (L / "dev" / a).is_dir()}


def delta(base, final, keys):
    if not base or not final:
        return None
    out = {}
    for k in keys:
        b, f = base.get(k), final.get(k)
        if isinstance(b, (int, float)) and isinstance(f, (int, float)) and b:
            out[k] = {"base": b, "final": f, "ratio": round(f / b, 6),
                      "delta": round(f - b, 3)}
    return out


pairs = {
    "100m_pipe16_direct": ("base-100m-pipe16", "final-100m-pipe16"),
    "1g_pipe160": ("base-1g-pipe160", "final-1g-pipe160"),
    "1g_pipe256": ("base-1g-pipe256", "final-1g-pipe256"),
    "100m_ret16": ("base-100m-ret16", "final-100m-ret16"),
    "100m_ret128": ("base-100m-ret128", "final-100m-ret128"),
    "1g_ret142": ("base-1g-ret142", "final-1g-ret142"),
}
keys = ["stream_wall_s", "total_cpu_s", "avg_cores", "order_s", "grid_s",
        "expand_active_s", "sink_s", "pipe_block_s", "drain_wait_s",
        "emit_wall_sum_s", "scan_wall_sum_s", "tiles", "maxrss_kib",
        "peak_retained_slots", "active_range_cap", "expand_threads"]
matched = {name: delta(arms.get(b), arms.get(f), keys) for name, (b, f) in pairs.items()}

# Development ablation pairs (same session harness; no pin gate).
ablation = {
    "mp100_base_vs_c64": delta(dev.get("mp100-base-1"), dev.get("mp100-c64-1"), keys),
    "mp100_base_vs_cd64": delta(dev.get("mp100-base-1"), dev.get("mp100-cd64-1"), keys),
    "mp100_base_vs_e32": delta(dev.get("mp100-base-1"), dev.get("mp100-e32-1"), keys),
    "1g_base_vs_slot32_A": delta(dev.get("pair2-base-1g-pipe160"), dev.get("pair2-a-1g-pipe160"), keys),
    "1g_A_vs_64B": delta(dev.get("pair4-ab-1g-pipe160"), dev.get("pair4-b64-1g-pipe160"), keys),
    "1g_c64_vs_cd64": delta(dev.get("mp1g-cd64-1"), dev.get("mp1g-f32-1"), keys),
    "1g_f32_vs_e32": delta(dev.get("mp1g-f32-2"), dev.get("mp1g-e32-2"), keys),
    "1g_e32_load_matched_r2": delta(dev.get("mp1g-f32-2"), dev.get("mp1g-e32-2"), keys),
    "1g_base_vs_f32": delta(dev.get("base-1g-pipe160"), dev.get("mp1g-f32-2"), keys),
    "1g_base_vs_e32": delta(dev.get("base-1g-pipe160"), dev.get("mp1g-e32-2"), keys),
}

# Honest 100 GB projection.  W82 stage split (thread-wall sums, 100 GB):
w82 = {"order_s": 250784.510, "grid_s": 224010.187, "tile_plan_s": 5673.970,
       "expand_active_s": 1223711.345 - 945313.762, "sink_put_s": 49823.438,
       "drain_wait_s": 26170.196, "merge_s": 9.181, "total_cpu_s": 658096.297,
       "stream_wall_s": 5685.199, "avg_cores": 115.756}
# Conservative ratios from the matched 1 GB official pairs (higher host load).
cmp160 = matched["1g_pipe160"] or {}
cmp256 = matched["1g_pipe256"] or {}
grid_ratio = round(min(cmp160.get("grid_s", {}).get("ratio", 1.0),
                       cmp256.get("grid_s", {}).get("ratio", 1.0)), 6)
exp_ratio_official = round(min(cmp160.get("expand_active_s", {}).get("ratio", 1.0),
                               cmp256.get("expand_active_s", {}).get("ratio", 1.0)), 6)
exp_ratio_dev = 0.55  # C/D session ablation: active expand 1887 -> 784..828
order_ratio = 0.94   # D word_for_span removes one random psi read; 100 MB pair -6%
sink_ratio = 0.95    # pipe-capacity/drain_wait improvement, put work unchanged
wall_ratio = round(min(cmp160.get("stream_wall_s", {}).get("ratio", 1.0),
                       cmp256.get("stream_wall_s", {}).get("ratio", 1.0)), 6)
cpu_ratio = round((w82["order_s"] * order_ratio + w82["grid_s"] * grid_ratio +
                   w82["tile_plan_s"] + w82["expand_active_s"] * exp_ratio_dev +
                   w82["sink_put_s"] * sink_ratio + w82["drain_wait_s"] * sink_ratio +
                   w82["merge_s"]) /
                  (w82["order_s"] + w82["grid_s"] + w82["tile_plan_s"] +
                   w82["expand_active_s"] + w82["sink_put_s"] + w82["drain_wait_s"] +
                   w82["merge_s"]), 6)
def scenario(order_r, grid_r, expand_r, sink_r, cores_mul=1.0):
    terms = {
        "order_s": w82["order_s"] * order_r,
        "grid_s": w82["grid_s"] * grid_r,
        "tile_plan_s": w82["tile_plan_s"],
        "expand_active_s": w82["expand_active_s"] * expand_r,
        "sink_put_s": w82["sink_put_s"] * sink_r,
        "drain_wait_s": w82["drain_wait_s"] * sink_r,
        "merge_s": w82["merge_s"],
    }
    base_sum = sum(w82[k] for k in ("order_s", "grid_s", "tile_plan_s", "expand_active_s",
                                    "sink_put_s", "drain_wait_s", "merge_s"))
    r = sum(terms.values()) / base_sum
    cpu = round(w82["total_cpu_s"] * r, 1)
    wall = round(cpu / (w82["avg_cores"] * cores_mul), 1)
    return {"terms_s": {k: round(v, 1) for k, v in terms.items()},
            "cpu_ratio": round(r, 6), "stream_cpu_s": cpu,
            "stream_wall_s": wall,
            "wires_run_s": round(wall + 136, 1),
            "full_default_s": round(11102 - (5821.05 - (wall + 136)), 1),
            "full_vs_one_day": round((11102 - (5821.05 - (wall + 136))) / 6606, 3)}

# Conservative: only the deterministic grid fastkey reduction from the matched
# official pairs, no order/expand/sink/occupancy gain at 100 GB scale.
official = scenario(1.0, grid_ratio, exp_ratio_official, 1.0, 1.0)
# Session-scaled: C+D+E stage reductions and the measured +14.5% avg-core gain
# from the matched 1 GB pairs.
session = scenario(order_ratio, grid_ratio, exp_ratio_dev, sink_ratio, 1.145)
bases = {
    "w82_stage_split": w82,
    "ratios": {
        "order": order_ratio, "grid": grid_ratio,
        "expand_active_dev": exp_ratio_dev,
        "expand_active_official_floor": exp_ratio_official,
        "sink_put_drain": sink_ratio, "tile": 1.0,
        "official_1g_stream_wall_ratio_min": wall_ratio,
        "matched_1g_avg_cores_multiplier": 1.145,
    },
    "conservative_official_pairs": official,
    "session_ablation_scaled": session,
}
projection = {
    "basis": "W82 100 GB stage split scaled by matched 1 GB official pairs "
             "(base/final, f02623c3 vs final) and the session ablation; no 10 GB/100 GB run was launched.",
    "w82_wires_run_s": 5821.050,
    "w82_full_default_s": 11102,
    "one_day_budget_s": 6606,
    "scenarios": bases,
    "projected_stream_wall_s_range": [min(session["stream_wall_s"], official["stream_wall_s"]),
                                      max(session["stream_wall_s"], official["stream_wall_s"])],
    "projected_wires_run_s_range": [min(session["wires_run_s"], official["wires_run_s"]),
                                    max(session["wires_run_s"], official["wires_run_s"])],
    "projected_full_default_s_range": [min(session["full_default_s"], official["full_default_s"]),
                                       max(session["full_default_s"], official["full_default_s"])],
    "projected_full_vs_one_day_range": [min(session["full_vs_one_day"], official["full_vs_one_day"]),
                                        max(session["full_vs_one_day"], official["full_vs_one_day"])],
}

m = {"arms": arms, "dev_arms": dev, "matched_deltas": matched,
     "dev_ablation": ablation, "projection_100g": projection}
(R / "metrics").mkdir(exist_ok=True)
(R / "metrics" / "metrics.json").write_text(json.dumps(m, indent=2, sort_keys=True) + "\n")
print(json.dumps({"arms": list(arms), "matched": {k: {kk: vv["ratio"] for kk, vv in (v or {}).items() if kk in ("stream_wall_s","total_cpu_s","avg_cores","grid_s","expand_active_s","order_s","sink_s")} for k, v in matched.items() if v}, "projection": projection}, indent=2))
