#!/usr/bin/env python3
"""Build W46 metrics TSVs/JSON from the saved matrix and plan-only logs."""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MATRIX = ROOT / "matrix"
PLAN10G = ROOT / "plan10g"
PLAN100G = ROOT / "plan100g"
METRICS = ROOT / "metrics"
METRICS.mkdir(exist_ok=True)

def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])

def maybe(log, prefix, last=True):
    lines = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    if not lines:
        return {}
    return fields(lines[-1] if last else lines[0])

def first(log, prefix):
    lines = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    return fields(lines[0]) if lines else {}

def parse_time(path):
    out = {}
    if not path.is_file():
        return out
    for line in path.read_text(errors="replace").splitlines():
        m = re.match(r"^\s*(.*?):\s+(.*)$", line)
        if m:
            out[m.group(1).strip()] = m.group(2).strip()
    return out

rows = json.loads((MATRIX / "summary.json").read_text())
summary = []
for r in rows:
    cap = r.get("capacity", {})
    pcap = r.get("plan_capacity", {})
    floor = r.get("floor", {})
    budget = r.get("lane_budget", {})
    cp = r.get("construction_policy", {})
    cf = r.get("construction_final", {})
    rp = r.get("radix", {})
    ph = r.get("radix_phases", {})
    par = r.get("parallel", {})
    pool = r.get("pool", {})
    rec = {
        "label": r["label"], "fixture": r["fixture"], "workers": r["workers"],
        "lanes": r["lanes"], "rc": r["rc"], "wall_s": r["wall_s"],
        "maxrss_kib": r["maxrss_kib"], "pin_ok": r["pin_ok"],
        "plan_sha": r["plan_sha"],
        "slots_preliminary": pcap.get("slots"), "capacity_target": pcap.get("capacity_target"),
        "target_effective": pcap.get("target"), "target_action": pcap.get("action"),
        "slots_final": cap.get("slots"), "arena_bytes": cap.get("arena_bytes"),
        "marks_window_bytes_per_lane": cap.get("marks_window_bytes"),
        "budget_bytes": cap.get("budget_bytes"), "posting_ram": cap.get("posting_ram"),
        "posting_extent": cap.get("posting_extent"),
        "lane_budget_marks_bytes": budget.get("marks_window_bytes"),
        "lane_budget_fixed_bytes": budget.get("fixed_bytes"),
        "shared_once_bytes": budget.get("shared_once_bytes"),
        "shared_lane_bytes": budget.get("shared_lane_bytes"),
        "floor_anonymous_bytes": floor.get("anonymous_bytes"),
        "floor_pipes": floor.get("pipes"), "floor_radix": floor.get("radix"),
        "jobs": r["plan"].get("jobs"), "ranges": r["plan"].get("ranges"),
        "final_bands": ph.get("final_bands"), "max_depth": rp.get("max_depth_used"),
        "refine_parents": ph.get("refine_parents"), "refine_steps": ph.get("refine_steps"),
        "refine_splits": ph.get("refine_splits"),
        "refined_offsets": rp.get("refined_offsets"),
        "posting_peak": rp.get("posting_peak"),
        "route_build_wall_s": r.get("route_build", {}).get("wall_s"),
        "route_build_cpu_s": r.get("route_build", {}).get("cpu_s"),
        "root_bands": cp.get("root_bands"),
        "construction_frontier_reserved": cf.get("frontier_reserved"),
        "construction_frontier_peak": cf.get("frontier_peak"),
        "construction_wave_peak": cf.get("wave_peak"),
        "construction_cache_pages": cf.get("cache_pages"),
        "construction_page_bytes": cf.get("page_bytes"),
        "construction_window_credit": cf.get("window_credit_bytes"),
        "construction_work_credit": cf.get("work_credit_bytes"),
        "parallel_team": par.get("team"), "parallel_pool": par.get("pool"),
        "parallel_waves": par.get("waves"), "parallel_max_wave": par.get("max_wave"),
        "parallel_splits": par.get("splits"), "parallel_jobs": par.get("jobs"),
        "pool_lanes": pool.get("lanes"), "pool_slot_cap": pool.get("slot_cap"),
        "pool_total_slot_capacity": pool.get("total_slot_capacity"),
        "retain": r.get("retain", {}),
    }
    summary.append(rec)
(METRICS / "matrix.json").write_text(json.dumps(summary, indent=2) + "\n")
cols = list(summary[0].keys())
with (METRICS / "matrix.tsv").open("w") as f:
    f.write("\t".join(cols) + "\n")
    for rec in summary:
        vals = []
        for k in cols:
            v = rec[k]
            vals.append(json.dumps(v, separators=(",", ":")) if isinstance(v, (dict, list)) else str(v))
        f.write("\t".join(vals) + "\n")

# Old W44 / W37 capacity references vs new wide matrix at 1 GiB grant.
old = [
    # fixture,width,old_slots,old_target,old_plan,old_frontier
    ("100m", 256, 13889911, 12594221, "d61977ca152c389a30a807ef5a6fee432b1facff0b3333f951665e9d3b996095", 50),
    ("1g", 256, 11177067, 8471040, "d049b88a34e48a46e198ab530474937333fbf5f4d64c4cda1294b2e4cfc55a0d", 55),
]
old_full = {"fixture": "100g", "width": 256, "old_slots": 11294720, "old_target": 8471040,
            "old_plan": "refused_before_plan", "old_frontier": "refused_1025/1024"}
cmp_rows = []
for (fx, w, os_, ot, op, ofw) in old:
    new = next(x for x in summary if x["fixture"] == fx and x["workers"] == w)
    ns = int(new["slots_final"]); nt = int(new["capacity_target"])
    cmp_rows.append({
        "fixture": fx, "workers": w,
        "old_slots": os_, "new_slots": ns,
        "slots_ratio": round(ns / os_, 4), "slots_gain_pct": round((ns / os_ - 1) * 100, 2),
        "old_target": ot, "new_target": nt,
        "target_ratio": round(nt / ot, 4), "target_gain_pct": round((nt / ot - 1) * 100, 2),
        "old_frontier_reserved": 1024, "new_frontier_reserved": int(new["construction_frontier_reserved"]),
        "old_frontier_peak": ofw, "new_frontier_peak": int(new["construction_frontier_peak"]),
        "old_plan_sha": op, "new_plan_sha": new["plan_sha"],
        "old_output_pin_exact": True, "new_output_pin_exact": new["pin_ok"],
    })
partial100_path = ROOT / "plan100g" / "wide100g-w256-g1G" / "partial-summary.json"
partial100 = json.loads(partial100_path.read_text()) if partial100_path.is_file() else {}
p100_slots = partial100.get("plan_capacity", {}).get("slots", 22105725)
p100_target = partial100.get("plan_capacity", {}).get("target", 16579293)
p100_frames = partial100.get("construction_policy", {}).get("frontier_frames", 6898)
cmp_rows.append({
    "fixture": "100g", "workers": 256,
    "old_slots": 11294720, "new_slots": p100_slots,
    "slots_ratio": round(p100_slots / 11294720, 4),
    "slots_gain_pct": round((p100_slots / 11294720 - 1) * 100, 2),
    "old_target": 8471040, "new_target": p100_target,
    "target_ratio": round(p100_target / 8471040, 4),
    "target_gain_pct": round((p100_target / 8471040 - 1) * 100, 2),
    "old_frontier_reserved": 1024, "new_frontier_reserved": p100_frames,
    "old_frontier_peak": "refused_1025/1024",
    "new_frontier_peak": "partial_29_floors_no_refusal",
    "old_plan_sha": "refused_before_plan",
    "new_plan_sha": "not_completed_stopped_partial",
    "old_output_pin_exact": False, "new_output_pin_exact": "plan_only_partial",
})
(METRICS / "compare-w44.json").write_text(json.dumps(cmp_rows, indent=2) + "\n")
with (METRICS / "compare-w44.tsv").open("w") as f:
    keys = list(cmp_rows[0].keys())
    f.write("\t".join(keys) + "\n")
    for r in cmp_rows:
        f.write("\t".join(str(r[k]) for k in keys) + "\n")

# 10 GiB plan-only arms
plan_rows = []
for arm in sorted(PLAN10G.iterdir()):
    if not arm.is_dir():
        continue
    stages_p = arm / "work" / "range-fragment" / "logs" / "stages.stderr"
    if not stages_p.is_file():
        continue
    log = stages_p.read_text(errors="replace")
    tm = parse_time(arm / "time.txt")
    plan_p = arm / "work" / "range-fragment" / "range-plan.txt"
    import hashlib
    plan_sha = hashlib.sha256(plan_p.read_bytes()).hexdigest() if plan_p.is_file() else None
    pcap = first(log, "RANGE_NATIVE_PLAN_CAPACITY")
    cap = maybe(log, "RANGE_NATIVE_CAPACITY")
    rp = maybe(log, "PFP_RADIX")
    ph = maybe(log, "PFP_RADIX_PHASES")
    cp = maybe(log, "PFP_ROUTE_CONSTRUCTION_POLICY")
    cf = maybe(log, "PFP_ROUTE_CONSTRUCTION phase=final")
    par = maybe(log, "PFP_ROUTE_PARALLEL")
    rec = {
        "arm": arm.name, "plan_sha": plan_sha,
        "workers": pcap.get("workers"), "slots_preliminary": pcap.get("slots"),
        "capacity_target": pcap.get("capacity_target"), "target": pcap.get("target"),
        "slots_final": cap.get("slots"), "marks_window_bytes": cap.get("marks_window_bytes"),
        "budget_bytes": cap.get("budget_bytes"), "posting_peak": rp.get("posting_peak"),
        "final_bands": ph.get("final_bands"), "max_depth": rp.get("max_depth_used"),
        "refine_parents": ph.get("refine_parents"), "refine_steps": ph.get("refine_steps"),
        "refine_splits": ph.get("refine_splits"), "refined_offsets": rp.get("refined_offsets"),
        "census_bytes": rp.get("census_bytes"),
        "root_bands": cp.get("root_bands"), "frontier_frames": cp.get("frontier_frames"),
        "frontier_peak": cf.get("frontier_peak"), "cache_pages": cf.get("cache_pages"),
        "window_credit": cf.get("window_credit_bytes"), "work_credit": cf.get("work_credit_bytes"),
        "parallel_team": par.get("team"), "parallel_pool": par.get("pool"),
        "parallel_waves": par.get("waves"), "parallel_splits": par.get("splits"),
        "parallel_jobs": par.get("jobs"),
        "elapsed": tm.get("Elapsed (wall clock) time (h:mm:ss or m:ss)", ""),
        "maxrss_kib": tm.get("Maximum resident set size (kbytes)", ""),
    }
    plan_rows.append(rec)
(METRICS / "plan10g.json").write_text(json.dumps(plan_rows, indent=2) + "\n")
if plan_rows:
    keys = list(plan_rows[0].keys())
    with (METRICS / "plan10g.tsv").open("w") as f:
        f.write("\t".join(keys) + "\n")
        for rec in plan_rows:
            f.write("\t".join(str(rec[k]) for k in keys) + "\n")

# 100 GiB plan-only arm(s) if complete
plan100_rows = []
if PLAN100G.is_dir():
    for arm in sorted(PLAN100G.iterdir()):
        if not arm.is_dir():
            continue
        stages_p = arm / "work" / "range-fragment" / "logs" / "stages.stderr"
        if not stages_p.is_file():
            continue
        log = stages_p.read_text(errors="replace")
        tm = parse_time(arm / "time.txt")
        plan_p = arm / "work" / "range-fragment" / "range-plan.txt"
        import hashlib
        plan_sha = hashlib.sha256(plan_p.read_bytes()).hexdigest() if plan_p.is_file() else None
        pcap = first(log, "RANGE_NATIVE_PLAN_CAPACITY")
        cap = maybe(log, "RANGE_NATIVE_CAPACITY")
        rp = maybe(log, "PFP_RADIX")
        ph = maybe(log, "PFP_RADIX_PHASES")
        cp = maybe(log, "PFP_ROUTE_CONSTRUCTION_POLICY")
        cf = maybe(log, "PFP_ROUTE_CONSTRUCTION phase=final")
        par = maybe(log, "PFP_ROUTE_PARALLEL")
        lk = maybe(log, "PFP_ROUTE_LOOKAHEAD")
        rj = {}
        rj_path = arm / "result.json"
        if rj_path.is_file():
            try:
                rj = json.loads(rj_path.read_text())
                if isinstance(rj, list) and rj:
                    rj = rj[0]
            except Exception:
                rj = {}
        rec = {
            "arm": arm.name, "plan_sha": plan_sha,
            "workers": pcap.get("workers"), "slots_preliminary": pcap.get("slots"),
            "capacity_target": pcap.get("capacity_target"), "target": pcap.get("target"),
            "slots_final": cap.get("slots"), "marks_window_bytes": cap.get("marks_window_bytes"),
            "budget_bytes": cap.get("budget_bytes"), "posting_peak": rp.get("posting_peak"),
            "final_bands": ph.get("final_bands"), "max_depth": rp.get("max_depth_used"),
            "refine_parents": ph.get("refine_parents"), "refine_steps": ph.get("refine_steps"),
            "refine_splits": ph.get("refine_splits"), "refined_offsets": rp.get("refined_offsets"),
            "census_bytes": rp.get("census_bytes"),
            "root_bands": cp.get("root_bands"), "frontier_frames": cp.get("frontier_frames"),
            "frontier_peak": cf.get("frontier_peak"), "cache_pages": cf.get("cache_pages"),
            "window_credit": cf.get("window_credit_bytes"), "work_credit": cf.get("work_credit_bytes"),
            "bounded_floor_bytes": cf.get("bounded_floor_bytes"),
            "parallel_team": par.get("team"), "parallel_pool": par.get("pool"),
            "parallel_waves": par.get("waves"), "parallel_splits": par.get("splits"),
            "parallel_jobs": par.get("jobs"),
            "lookahead": lk,
            "elapsed": tm.get("Elapsed (wall clock) time (h:mm:ss or m:ss)", ""),
            "maxrss_kib": tm.get("Maximum resident set size (kbytes)", ""),
            "sampled_peak": rj.get("sampled_peak", {}),
            "route_wall_s": rj.get("route_phases", {}).get("route_wall_s", ""),
        }
        partial_path = arm / "partial-summary.json"
        if partial_path.is_file():
            ps = json.loads(partial_path.read_text())
            rec["status"] = ps.get("status", "")
            rec["plan_capacity"] = ps.get("plan_capacity", {})
            rec["construction_policy"] = ps.get("construction_policy", {})
            rec["root_floor"] = ps.get("root_floor", {})
            rec["construction_progress"] = ps.get("construction_progress", {})
            rec["view_phases"] = ps.get("view_phases", {})
            rec["started_utc"] = ps.get("started_utc", "")
            rec["stopped_utc"] = ps.get("stopped_utc", "")
            rec["wall_before_stop_s"] = ps.get("wall_before_stop_s")
            rec["helper_elapsed_before_stop_s"] = ps.get("helper_elapsed_before_stop_s")
            pc = rec["plan_capacity"]
            rec["slots_preliminary"] = pc.get("slots")
            rec["capacity_target"] = pc.get("capacity_target")
            rec["target"] = pc.get("target")
            cp = rec["construction_policy"]
            rec["root_bands"] = cp.get("root_bands")
            rec["frontier_frames"] = cp.get("frontier_frames")
            rec["cache_pages"] = cp.get("cache_pages")
            rec["window_credit"] = cp.get("window_credit_bytes")
            rec["work_credit"] = cp.get("work_required_bytes")
            prog = rec["construction_progress"]
            rec["route_floor_lines"] = prog.get("route_floor_lines")
            rec["max_route_floor_anonymous_bytes"] = prog.get("max_route_floor_anonymous_bytes")
            rec["extent_map_bytes_last"] = prog.get("extent_map_bytes_last")
            rec["refusal_lines"] = prog.get("refusal_lines", [])
            rec["stopped_reason"] = ps.get("stopped_reason", "")
        plan100_rows.append(rec)
(METRICS / "plan100g.json").write_text(json.dumps(plan100_rows, indent=2) + "\n")
if plan100_rows:
    keys = list(plan100_rows[0].keys())
    with (METRICS / "plan100g.tsv").open("w") as f:
        f.write("\t".join(keys) + "\n")
        for rec in plan100_rows:
            vals = []
            for k in keys:
                v = rec[k]
                vals.append(json.dumps(v, separators=(",", ":")) if isinstance(v, (dict, list)) else str(v))
            f.write("\t".join(vals) + "\n")

print("W46_METRICS_WRITTEN matrix=%d compare=%d plan10g=%d plan100g=%d" % (len(summary), len(cmp_rows), len(plan_rows), len(plan100_rows)))
