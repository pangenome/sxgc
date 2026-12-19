#!/usr/bin/env python3
"""Extract W48 Route occupancy metrics from receipt logs into metrics/."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
METRICS = ROOT / "metrics"

RUNS = [
    "base10g-plan", "prof10g-plan", "cand10g-plan", "base10g-plan2",
    "prof1g-full", "cand1g-full", "cand100m-full",
]
PREFIXES = {
    "radix": "PFP_RADIX ",
    "radix_phases": "PFP_RADIX_PHASES ",
    "route_parallel": "PFP_ROUTE_PARALLEL ",
    "occupancy": "PFP_ROUTE_OCCUPANCY ",
    "route_phases": "RANGE_FRAG_ROUTE_PHASES ",
    "plan_line": "RANGE_FRAG_PLAN ",
    "lookahead": "PFP_ROUTE_LOOKAHEAD ",
    "construction": "PFP_ROUTE_CONSTRUCTION ",
}


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:] if "=" in tok)


def last_line(stages, prefix):
    found = [s for s in stages.splitlines() if s.startswith(prefix)]
    return fields(found[-1]) if found else {}


def elapsed_seconds(path):
    for line in path.read_text(errors="replace").splitlines():
        if "Elapsed (wall clock)" in line:
            val = line.split(":")[-1].strip()
            if ":" in val:
                parts = [float(x) for x in val.split(":")]
                return parts[0] * 3600 + parts[1] * 60 + parts[2]
            return float(val)
    return None


def time_fields(path):
    out = {}
    if not path.is_file():
        return out
    for line in path.read_text(errors="replace").splitlines():
        if "Elapsed (wall clock)" in line:
            val = line.rsplit("):", 1)[-1].strip() if "):" in line else line.split(":")[-1].strip()
            parts = [float(x) for x in val.split(":")]
            out["wall_s"] = parts[0] * 3600 + parts[1] * 60 + parts[2] if len(parts) == 3 else parts[0] * 60 + parts[1]
            continue
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip()
        v = v.strip()
        if k == "User time (seconds)":
            out["user_s"] = float(v)
        elif k == "System time (seconds)":
            out["sys_s"] = float(v)
        elif k == "Percent of CPU this job got":
            out["percent_cpu"] = int(v.rstrip("%"))
        elif k == "Maximum resident set size (kbytes)":
            out["maxrss_kib"] = int(v)
        elif k == "Elapsed (wall clock) time (h:mm:ss or m:ss)":
            parts = [float(x) for x in v.split(":")]
            out["wall_s"] = parts[0] * 3600 + parts[1] * 60 + parts[2] if len(parts) == 3 else parts[0] * 60 + parts[1]
    if "user_s" in out and "sys_s" in out:
        out["cpu_s"] = out["user_s"] + out["sys_s"]
        if out.get("wall_s"):
            out["avg_cores"] = out["cpu_s"] / out["wall_s"]
    return out


def load_before(d):
    p = d / "load-before.txt"
    return p.read_text().strip() if p.is_file() else ""


def run_metrics(name):
    d = LOGS / name
    stages = (d / "stages.stderr").read_text(errors="replace") if (d / "stages.stderr").is_file() else ""
    m = {"run": name, "load_before": load_before(d)}
    m.update(time_fields(d / "time.txt"))
    m["plan_sha"] = (d / "plan.sha256").read_text().strip() if (d / "plan.sha256").is_file() else ""
    for key, prefix in PREFIXES.items():
        f = last_line(stages, prefix)
        if f:
            m[key] = f
    # convenience numeric extracts
    rp = m.get("route_phases", {})
    if rp:
        m["route_wall_s"] = float(rp.get("route_wall_s", 0))
        m["route_cpu_s"] = float(rp.get("route_cpu_s", 0))
        if m["route_wall_s"]:
            m["route_avg_cores"] = m["route_cpu_s"] / m["route_wall_s"]
    occ = m.get("occupancy", {})
    if occ:
        m["encode_occupancy"] = {
            k: float(occ[k]) for k in (
                "refine_encode_avg_cores", "refine_encode_wall_s", "refine_encode_cpu_s",
                "refine_decode_avg_cores", "refine_decode_wall_s", "refine_decode_cpu_s",
                "root_encode_avg_cores", "root_encode_wall_s", "root_encode_cpu_s",
                "refine_encode_threads_min", "refine_encode_batches",
                "refine_encode_direct", "root_encode_lanes",
            ) if k in occ
        }
    return m


def main():
    METRICS.mkdir(parents=True, exist_ok=True)
    runs = [run_metrics(n) for n in RUNS]
    (METRICS / "metrics.json").write_text(json.dumps(runs, indent=2, sort_keys=True) + "\n")
    cols = [
        "run", "load_before", "wall_s", "cpu_s", "avg_cores", "maxrss_kib",
        "route_wall_s", "route_cpu_s", "route_avg_cores",
        "root_encode_wall_s", "root_encode_avg_cores",
        "refine_s", "refine_decode_wall_s", "refine_decode_avg_cores",
        "refine_encode_wall_s", "refine_encode_avg_cores",
        "refine_encode_batches", "refine_encode_threads_min", "refine_encode_direct",
        "credit_peak", "credit_budget_min", "plan_sha",
    ]
    rows = []
    for r in runs:
        rp = r.get("route_phases", {})
        occ = r.get("occupancy", {})
        par = r.get("route_parallel", {})
        row = {
            "run": r["run"],
            "load_before": r.get("load_before", ""),
            "wall_s": r.get("wall_s", ""),
            "cpu_s": r.get("cpu_s", ""),
            "avg_cores": round(r.get("avg_cores", 0), 2) if r.get("avg_cores") else "",
            "maxrss_kib": r.get("maxrss_kib", ""),
            "route_wall_s": rp.get("route_wall_s", ""),
            "route_cpu_s": rp.get("route_cpu_s", ""),
            "route_avg_cores": round(r.get("route_avg_cores", 0), 2) if r.get("route_avg_cores") else "",
            "root_encode_wall_s": rp.get("root_encode_s", ""),
            "root_encode_avg_cores": occ.get("root_encode_avg_cores", ""),
            "refine_s": rp.get("refine_s", ""),
            "refine_decode_wall_s": rp.get("refine_decode_s", ""),
            "refine_decode_avg_cores": occ.get("refine_decode_avg_cores", ""),
            "refine_encode_wall_s": rp.get("refine_encode_s", ""),
            "refine_encode_avg_cores": occ.get("refine_encode_avg_cores", ""),
            "refine_encode_batches": occ.get("refine_encode_batches", ""),
            "refine_encode_threads_min": occ.get("refine_encode_threads_min", ""),
            "refine_encode_direct": occ.get("refine_encode_direct", ""),
            "credit_peak": par.get("credit_peak", ""),
            "credit_budget_min": par.get("credit_budget_min", ""),
            "plan_sha": r.get("plan_sha", ""),
        }
        rows.append(row)
    header = cols
    lines = ["\t".join(header)]
    for row in rows:
        lines.append("\t".join(str(row.get(c, "")) for c in header))
    (METRICS / "metrics.tsv").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
