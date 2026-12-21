#!/usr/bin/env python3
"""Build the W105 metrics.json/summary from the receipt's copied logs."""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"

def fields(line):
    d = {}
    for tok in line.split()[1:]:
        if "=" in tok:
            k, v = tok.split("=", 1)
            d[k] = v
    return d

def find_line(path, prefix):
    for line in path.read_text().splitlines():
        if line.startswith(prefix + " "):
            return fields(line)
    return None

def time_fields(path):
    out = {}
    for line in path.read_text().splitlines():
        if line.startswith("\tElapsed (wall clock)"):
            val = line.rsplit(": ", 1)[1].strip()
            parts = [float(x) for x in val.split(":")]
            sec = 0.0
            for p in parts:
                sec = sec * 60 + p
            out["elapsed_s"] = sec
        elif line.startswith("\tUser time"):
            out["user_s"] = float(line.split(":")[1])
        elif line.startswith("\tSystem time"):
            out["sys_s"] = float(line.split(":")[1])
        elif line.startswith("\tMaximum resident set size"):
            out["maxrss_kib"] = int(line.split(":")[1])
    return out

def loadavg(path):
    if not path.exists():
        return None
    m = re.search(r"load average: ([0-9.]+), ([0-9.]+), ([0-9.]+)", path.read_text())
    return [float(x) for x in m.groups()] if m else None

def arm(tag):
    d = LOGS / tag
    st = d / "stages.stderr"
    if not st.exists():
        st = d / "range-fragment-stages.stderr"
    rec = {"tag": tag, "time": time_fields(d / "time.txt"),
           "load_before": loadavg(d / "load-before.txt"),
           "load_after": loadavg(d / "load-after.txt")}
    for key, prefix in [
        ("job_pipeline", "RANGE_FRAG_JOB_PIPELINE"),
        ("overlap_phases", "RANGE_FRAG_OVERLAP_PHASES"),
        ("wires", "RANGE_FRAG_WIRES"),
        ("run", "RANGE_FRAG_RUN"),
        ("wires_phases", "RANGE_FRAG_WIRES_PHASES"),
        ("session_phases", "RANGE_FRAG_SESSION_PHASES"),
        ("route_build", "RANGE_FRAG_ROUTE_BUILD"),
        ("grid", "ONE_EXPANSION_GRID"),
        ("plan", "RANGE_FRAG_PLAN")]:
        rec[key] = find_line(st, prefix)
    for name, fn in [("sha256", "index.sha256"), ("cmp_rc", "cmp-rc.txt"),
                     ("size", "index-size.txt"), ("scratch_bytes", "scratch-bytes.txt")]:
        p = d / fn
        if p.exists():
            rec[name] = p.read_text().strip().split()[0]
    return rec

def ratio(a, b):
    try:
        if a is None or b in (None, 0, "0"):
            return None
        return float(a) / float(b)
    except Exception:
        return None

pairs = {}
for tag in ("100m", "1g"):
    base, cand = arm(f"base-session-{tag}"), arm(f"cand-session-{tag}")
    pairs[f"session-{tag}"] = {"base": base, "cand": cand,
        "ratios": {
            "stream_wall": ratio(cand["overlap_phases"]["stream_wall_s"], base["overlap_phases"]["stream_wall_s"]),
            "total_cpu": ratio(cand["overlap_phases"]["total_cpu_s"], base["overlap_phases"]["total_cpu_s"]),
            "order_s": ratio(cand["job_pipeline"]["order_s"], base["job_pipeline"]["order_s"]),
            "grid_s": ratio(cand["job_pipeline"]["grid_s"], base["job_pipeline"]["grid_s"]),
            "expand_s": ratio(cand["job_pipeline"]["expand_s"], base["job_pipeline"]["expand_s"]),
            "elapsed": ratio(cand["time"]["elapsed_s"], base["time"]["elapsed_s"]),
            "maxrss": ratio(cand["time"]["maxrss_kib"], base["time"]["maxrss_kib"]),
        }}

for fam, g in (("100m-pipe16", 16), ("1g-pipe160", 160), ("1g-pipe256", 256)):
    base, cand = arm(f"base-full-{fam}"), arm(f"cand-full-{fam}")
    pairs[f"full-{fam}"] = {"base": base, "cand": cand,
        "ratios": {
            "stream_wall": ratio(cand["overlap_phases"]["stream_wall_s"], base["overlap_phases"]["stream_wall_s"]),
            "total_cpu": ratio(cand["overlap_phases"]["total_cpu_s"], base["overlap_phases"]["total_cpu_s"]),
            "order_s": ratio(cand["job_pipeline"]["order_s"], base["job_pipeline"]["order_s"]),
            "grid_s": ratio(cand["job_pipeline"]["grid_s"], base["job_pipeline"]["grid_s"]),
            "expand_s": ratio(cand["job_pipeline"]["expand_s"], base["job_pipeline"]["expand_s"]),
            "elapsed": ratio(cand["time"]["elapsed_s"], base["time"]["elapsed_s"]),
            "user_cpu": ratio(cand["time"]["user_s"], base["time"]["user_s"]),
            "maxrss": ratio(cand["time"]["maxrss_kib"], base["time"]["maxrss_kib"]),
        }}

for fam in ("100m", "1g", "10g"):
    base, cand = arm(f"base-default-{fam}"), arm(f"cand-default-{fam}")
    def helper_metric(rec, key):
        w = rec.get("wires") or {}
        r = rec.get("run") or {}
        wp = rec.get("wires_phases") or {}
        return w.get(key) or r.get(key) or wp.get(key)
    pairs[f"default-{fam}"] = {"base": base, "cand": cand,
        "ratios": {
            "elapsed": ratio(cand["time"]["elapsed_s"], base["time"]["elapsed_s"]),
            "user_cpu": ratio(cand["time"]["user_s"], base["time"]["user_s"]),
            "total_cpu_user_sys": ratio(cand["time"]["user_s"] + cand["time"]["sys_s"],
                                        base["time"]["user_s"] + base["time"]["sys_s"]),
            "maxrss": ratio(cand["time"]["maxrss_kib"], base["time"]["maxrss_kib"]),
            "wires_s": ratio((cand.get("wires") or {}).get("wires_s"),
                             (base.get("wires") or {}).get("wires_s")),
            "order_s": ratio((cand.get("wires") or {}).get("order_s"),
                             (base.get("wires") or {}).get("order_s")),
            "session_wall": ratio((cand.get("session_phases") or {}).get("session_wall_s"),
                                  (base.get("session_phases") or {}).get("session_wall_s")),
            "retained_scan_s": ratio((cand.get("wires_phases") or {}).get("retained_scan_s"),
                                     (base.get("wires_phases") or {}).get("retained_scan_s")),
            "oversize_scan_s": ratio((cand.get("wires_phases") or {}).get("oversize_scan_s"),
                                     (base.get("wires_phases") or {}).get("oversize_scan_s")),
            "run_s": (ratio((cand.get("session_phases") or {}).get("run_s"),
                            (base.get("session_phases") or {}).get("run_s"))
                      if float((base.get("session_phases") or {}).get("run_s", "0")) >= 1.0
                      else None),
        }}

out = {"receipt": "wires-run-opt-w105", "pins": {
    "100m": "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
    "1g": "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b",
    "10g": "5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7",
}, "pairs": pairs}
(ROOT / "metrics" / "metrics.json").write_text(json.dumps(out, indent=2) + "\n")
lines = []
for name, p in pairs.items():
    lines.append(f"[{name}]")
    for k, v in p["ratios"].items():
        if v is not None:
            lines.append(f"  {k}: {v:.4f}x")
(ROOT / "metrics" / "metrics-summary.txt").write_text("\n".join(lines) + "\n")
print("\n".join(lines))
