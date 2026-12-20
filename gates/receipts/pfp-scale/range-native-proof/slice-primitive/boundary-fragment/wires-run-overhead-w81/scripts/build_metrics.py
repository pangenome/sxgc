#!/usr/bin/env python3
"""Summarize W81 arm logs into metrics/metrics.json (plus projection)."""
import json, re
from pathlib import Path
R = Path(__file__).resolve().parent.parent
L = R / "logs"
ARMS = ["base-100m-pipe16","final-100m-pipe16","final-100m-pipe16-verify",
        "final-100m-ret16","final-100m-ret128","base-100m-ret16",
        "base-1g-pipe160-clean","final-1g-pipe160-clean","final-1g-pipe160-pair1",
        "base-1g-pipe160-rep1","final-1g-pipe160-rep1",
        "base-1g-pipe160-rep2","final-1g-pipe160-rep2",
        "base-1g-pipe256","final-1g-pipe256",
        "final-1g-ret160","base-1g-ret160","final-1g-ret142"]
def fields(line):
    return dict(x.split("=", 1) for x in line.split()[1:])
def one(lines, prefix):
    xs = [fields(l) for l in lines if l.startswith(prefix + " ")]
    return xs[0] if xs else {}
def secs(t):
    if ":" not in t: return float(t)
    p = t.split(":")
    return int(p[0])*60 + float(p[1]) if len(p) == 2 else int(p[0])*3600 + int(p[1])*60 + float(p[2])
def parse(name):
    d = L / name
    t = (d / "time.txt").read_text()
    def g(k):
        m = re.search(k + r"[^\d]*([\d:.]+)", t)
        return m.group(1) if m else None
    st = (d / "stages.stderr").read_text().splitlines()
    jp, op = one(st, "RANGE_FRAG_JOB_PIPELINE"), one(st, "RANGE_FRAG_OVERLAP_PHASES")
    rp, wp = one(st, "RANGE_FRAG_RETAIN"), one(st, "RANGE_FRAG_WIRES_PHASES")
    num = lambda x: float(x) if x not in (None, "") else None
    u, s = num(g(r"User time \(seconds\):")), num(g("System time"))
    return {
        "load_before": (d/"load-before.txt").read_text().split()[:3],
        "load_after": (d/"load-after.txt").read_text().split()[:3],
        "user_s": u, "sys_s": s, "total_cpu_s": round((u or 0)+(s or 0), 2),
        "wall": g("Elapsed"), "wall_s": secs(g("Elapsed")),
        "maxrss_kib": int(g("Maximum resident").replace(",", "")),
        "pin": (d/"index.sha256").read_text().split()[0],
        "stream_wall_s": num(op.get("stream_wall_s")),
        "stream_total_cpu_s": num(op.get("total_cpu_s")),
        "avg_cores": num(op.get("avg_cores")),
        "lane_occupancy": num(op.get("lane_occupancy")),
        "expand_threads": int(op.get("expand_threads") or 0),
        "order_workers": int(op.get("order_workers") or 0),
        "tiles": int(jp.get("tiles") or 0),
        "order_s": num(jp.get("order_s")), "grid_s": num(jp.get("grid_s")),
        "tile_plan_s": num(jp.get("tile_plan_s")), "expand_s": num(jp.get("expand_s")),
        "sink_s": num(jp.get("sink_s")), "pipe_block_s": num(jp.get("pipe_block_s")),
        "drain_wait_s": num(jp.get("drain_wait_s")), "merge_s": num(jp.get("merge_s")),
        "pool_cap": int(jp.get("pool_cap") or 0),
        "peak_retained_slots": int(jp.get("peak_retained_slots") or 0),
        "retain": rp, "wires_phases": wp,
    }
arms = {a: parse(a) for a in ARMS if (L/a/"time.txt").exists()}
m = {"arms": arms}
try:
    m["existing_metrics"] = json.loads((R/"metrics"/"metrics.json").read_text())
except Exception:
    pass
# projection basis: final 1g pipeline160 clean
f = arms["final-1g-pipe160-clean"]
desc_ratio = 84966237833 / 938179281.0
row_ratio = 100000000000 / 1000000665.0
stage = f["order_s"] + f["grid_s"] + f["tile_plan_s"]
exp_active = f["expand_s"] - f["pipe_block_s"]
sink_put = f["sink_s"] - f["drain_wait_s"]
cpu = stage*desc_ratio + (exp_active + sink_put)*row_ratio + f["merge_s"]*4.802
m["projection_100g"] = {
    "descriptor_ratio": desc_ratio, "row_ratio": row_ratio,
    "projected_stream_cpu_s": round(cpu, 1),
    "w69_stream_cpu_s": 588565.420151,
    "stream_wall_s_range": [round(cpu/140.0), round(cpu/104.455815)],
    "range_fragment_s_range": [round(4060.43 + cpu/140.0), round(4060.43 + cpu/104.455815)],
    "full_default_s_range": [round(13517 - (5752.096042 - cpu/140.0)),
                             round(13517 - (5752.096042 - cpu/104.455815))],
    "projected_tiles": round(f["tiles"]*desc_ratio),
    "pipe_memory_bound_bytes": 256*(4*4096*12 + 4*4096*9 + 4*4096),
    "pool_upper_bound_bytes": 5658841344*24,
}
print(json.dumps(m, indent=2))
