#!/usr/bin/env python3
"""Collect W115 base/candidate metrics: default 100 MB/1 GB/10 GB + 1 GB
job-pipeline proxy arm, stages, grid counters, marker credit and load."""
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
W = Path("/mnt/nvme1n1/erikg/w115")
PINS = {
    "100m": "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
    "1g": "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b",
    "10g": "5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7",
}
SIZES = {"100m": 91598584, "1g": 846903896, "10g": 7780454408}


def kv(line):
    return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)


def find_line(lines, prefix):
    found = [kv(l) for l in lines if l.startswith(prefix + " ")]
    return found[-1] if found else None


def parse_time(p):
    txt = p.read_text() if p.exists() else ""

    def g(pat, cast=float):
        m = re.search(pat, txt)
        return cast(m.group(1)) if m else None

    el = g(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([\d:.]+)", str)
    secs = None
    if el:
        secs = 0.0
        for part in el.split(":"):
            secs = secs * 60 + float(part)
    return {
        "elapsed": el, "elapsed_s": secs,
        "user_s": g(r"User time \(seconds\): ([\d.]+)"),
        "sys_s": g(r"System time \(seconds\): ([\d.]+)"),
        "maxrss_kib": g(r"Maximum resident set size \(kbytes\): (\d+)", int),
        "exit_status": g(r"Exit status: (\d+)", int),
    }


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 22):
            h.update(b)
    return h.hexdigest()


def child_sums(rf):
    w, c = [], []
    if not rf or not rf.exists():
        return {}
    for ws in rf.glob("full/range.*/writer.stderr"):
        for line in ws.read_text(errors="replace").splitlines():
            if line.startswith("XSA_FINISH_TIME "):
                w.append(kv(line))
    for cs in rf.glob("full/range.*/context.stderr"):
        for line in cs.read_text(errors="replace").splitlines():
            if line.startswith("SIDEBAND_TIME "):
                c.append(kv(line))

    def agg(rows, keys):
        return {k: round(sum(float(r.get(k, 0)) for r in rows), 3)
                for k in keys} if rows else {}
    return {
        "writer_ranges": len(w),
        "writer_sum": agg(w, ["total", "read", "rows", "chi", "runs", "rows_n"]),
        "ctx_ranges": len(c),
        "ctx_sum": agg(c, ["rows", "bytes", "read", "feed", "write"]),
    }


def parse_run(d, fam, kind):
    out = {"kind": kind, "family": fam, "dir": str(d)}
    if not d.exists():
        return out
    out["time"] = parse_time(d / "time.txt")
    if (d / "load-before.txt").exists():
        out["load_before"] = (d / "load-before.txt").read_text().strip().split("load average: ")[-1]
    if (d / "load-after.txt").exists():
        out["load_after"] = (d / "load-after.txt").read_text().strip().split("load average: ")[-1]
    if (d / "index.sha256").exists() and (d / "index.sha256").read_text().strip():
        out["pin"] = (d / "index.sha256").read_text().split()[0]
    if (d / "index-size.txt").exists():
        out["size"] = int((d / "index-size.txt").read_text().strip())
    if (d / "cmp-rc.txt").exists():
        out["cmp_rc"] = int((d / "cmp-rc.txt").read_text().strip())
    if (d / "rc.txt").exists():
        out["rc"] = (d / "rc.txt").read_text().strip()
    rf = d / "range-fragment"
    if not rf.is_dir():
        for cand in d.glob("scratch/.xsa-pfp-*/range-fragment-work/range-fragment"):
            rf = cand
            break
    if not rf.exists():
        rf = None
    out["rf_dir"] = str(rf) if rf else None
    if "pin" not in out and rf and (rf / "index").is_file():
        out["pin"] = sha_file(rf / "index")
        out["size"] = (rf / "index").stat().st_size
    lines = []
    for p in ([rf / "logs" / "stages.stderr"] if rf else []) + [d / "stages.stderr"]:
        if p.exists():
            lines += p.read_text(errors="replace").splitlines()
    for key, prefix in [
        ("session", "RANGE_FRAG_SESSION_PHASES"), ("wires_phases", "RANGE_FRAG_WIRES_PHASES"),
        ("wires", "RANGE_FRAG_WIRES"), ("run", "RANGE_FRAG_RUN"),
        ("job_pipeline", "RANGE_FRAG_JOB_PIPELINE"),
        ("overlap_phases", "RANGE_FRAG_OVERLAP_PHASES"),
        ("retain", "RANGE_FRAG_RETAIN"), ("grid", "ONE_EXPANSION_GRID"),
        ("marker", "KEY_GROUP_MARKER"), ("pool", "RANGE_NATIVE_POOL"),
        ("lane_budget", "RANGE_NATIVE_LANE_BUDGET"),
        ("route_build", "RANGE_FRAG_ROUTE_BUILD"),
    ]:
        out[key] = find_line(lines, prefix)
    out["children"] = child_sums(rf)
    return out


def ratio(a, b):
    return round(b / a, 4) if a not in (None, 0) and b is not None else None


def wires_run_s(r):
    s = r.get("session") or {}
    w, run = s.get("wires_s"), s.get("run_s")
    if w is None:
        op = r.get("overlap_phases") or {}
        return float(op["stream_wall_s"]) if op.get("stream_wall_s") else None
    return float(w) + float(run or 0.0)


def main():
    m = {"pins": {}, "sizes": SIZES, "pairs": {}, "arms": {},
         "binary_sha256": {
             "base": sha_file(Path("/tmp/w115-target-base/release/xsa")),
             "cand": sha_file(Path("/tmp/w115-target-cand/release/xsa"))}}
    for fam in ("100m", "1g", "10g"):
        for side in ("base", "cand"):
            m["pins"][f"{side}-{fam}"] = parse_run(W / f"{side}-{fam}", fam, "default")
        b, c = m["pins"][f"base-{fam}"], m["pins"][f"cand-{fam}"]
        t = {}
        for k in ("session", "wires_phases", "wires", "run", "retain", "grid", "marker"):
            t[k] = {"base": b.get(k), "cand": c.get(k)}
        wb, wc = wires_run_s(b), wires_run_s(c)
        t["wires_run_wall_s"] = {"base": wb, "cand": wc, "ratio": ratio(wb, wc)}
        tb, tc = b.get("time") or {}, c.get("time") or {}
        t["gnu_wall_s"] = {"base": tb.get("elapsed_s"), "cand": tc.get("elapsed_s"),
                           "ratio": ratio(tb.get("elapsed_s"), tc.get("elapsed_s"))}
        t["gnu_cpu_s"] = {
            "base": None if tb.get("user_s") is None else tb["user_s"] + tb["sys_s"],
            "cand": None if tc.get("user_s") is None else tc["user_s"] + tc["sys_s"],
        }
        m["pairs"][fam] = t

    for side in ("base", "cand"):
        r = parse_run(W / f"{side}-wires-1g", "1g-pipe", "arm")
        m["arms"][f"{side}-wires-1g"] = r
    b, c = m["arms"]["base-wires-1g"], m["arms"]["cand-wires-1g"]
    arm = {}
    for k in ("job_pipeline", "overlap_phases", "grid", "marker", "pool", "lane_budget", "children"):
        arm[k] = {"base": b.get(k), "cand": c.get(k)}
    ob, oc = b.get("overlap_phases") or {}, c.get("overlap_phases") or {}
    for k in ("stream_wall_s", "proc_cpu_s", "child_cpu_s", "total_cpu_s",
              "avg_cores", "lane_occupancy", "scan_wall_sum", "emit_wall_sum"):
        arm[k] = {"base": ob.get(k), "cand": oc.get(k),
                  "ratio": ratio(ob.get(k) and float(ob[k]), oc.get(k) and float(oc[k]))}
    jb, jc = b.get("job_pipeline") or {}, c.get("job_pipeline") or {}
    for k in ("order_s", "grid_s", "tile_plan_s", "expand_s", "sink_s",
              "pipe_block_s", "drain_wait_s", "scan_wall_sum", "emit_wall_sum"):
        arm[k] = {"base": jb.get(k), "cand": jc.get(k),
                  "ratio": ratio(jb.get(k) and float(jb[k]), jc.get(k) and float(jc[k]))}
    arm["marker_pool_bytes"] = {"base": jb.get("key_group_marker_pool_bytes"),
                               "cand": jc.get("key_group_marker_pool_bytes")}
    arm["marker_peak_bytes"] = {"base": jb.get("key_group_marker_peak_bytes"),
                                "cand": jc.get("key_group_marker_peak_bytes")}
    m["arms"]["pair"] = arm
    (ROOT / "metrics" / "metrics.json").write_text(json.dumps(m, indent=2, sort_keys=True) + "\n")
    print("W115_METRICS_WRITE pins=%d pairs=%d" % (len(m["pins"]), len(m["pairs"])))


if __name__ == "__main__":
    main()
