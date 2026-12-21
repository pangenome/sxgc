#!/usr/bin/env python3
"""Collect W114 receipt metrics from the recorded arm logs into metrics/metrics.json."""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PINS = {
    "100m": ("ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c", 91598584,
             "84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2"),
    "1g": ("5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b", 846903896,
           "2cafff0fb902cac74e8c72f444650a99aed8c1bc3c37ad960f64c6146a0877f8"),
    "10g": ("5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7", 7780454408,
            "a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd"),
}
KEYS = ["root_encode_s", "refine_s", "refine_decode_s", "refine_encode_s", "refine_space_s",
        "refine_decode_cpu_s", "refine_encode_cpu_s", "root_encode_cpu_s",
        "refine_decode_avg_cores", "refine_encode_avg_cores", "root_encode_avg_cores",
        "credit_peak", "credit_budget_min", "credit_configured", "windows", "max_window", "splits", "jobs",
        "refine_encode_batches", "refine_decode_chunk_tasks", "refine_witness_s",
        "posting_extent", "posting_read_bytes", "census_bytes", "extent_reserve_peak",
        "tag_peak", "stop_hist_unit", "stop_hist_recon", "extra_decodes",
        "refine_decode_chunk_passes", "encode_direct", "team", "window",
        "refine_write_offsets", "refine_parents", "refine_steps", "refine_splits",
        "refined_offsets"]
ROUTE_PREFIX = ("PFP_RADIX_PHASES", "PFP_ROUTE_OCCUPANCY", "RANGE_FRAG_ROUTE_PHASES",
                "PFP_ROUTE_PARALLEL", "PFP_ROUTE_LOOKAHEAD")
ART_DIR = {"100m": "/mnt/nvme1n1/erikg/w114/base-100m/scratch",
           "1g": "/mnt/nvme1n1/erikg/w114/base-1g/scratch",
           "10g": "/mnt/nvme1n1/erikg/w114/base-10g/scratch"}


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:] if "=" in tok)


def route_fields(path):
    out = {}
    if not path.exists():
        return out
    txt = path.read_text(errors="replace")
    for pref in ROUTE_PREFIX:
        ls = [l for l in txt.splitlines() if l.startswith(pref + " ")]
        if ls:
            out[pref] = fields(ls[-1])
    return out


def time_fields(path):
    out = {}
    if not path.exists():
        return out
    for k, pat in (("wall", r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([\d:.]+)"),
                   ("user", r"User time \(seconds\): ([\d.]+)"),
                   ("sys", r"System time \(seconds\): ([\d.]+)"),
                   ("max_rss_kib", r"Maximum resident set size \(kbytes\): (\d+)")):
        m = re.search(pat, path.read_text(errors="replace"))
        if m:
            out[k] = m.group(1)
    return out


def load_pair(d):
    def last(p):
        if not p.exists():
            return None
        return re.sub(r".*load average: ", "", p.read_text().strip())
    return {"before": last(d / "load-before.txt"), "after": last(d / "load-after.txt")}


m = {"pins": {}, "default_arms": {}, "plan_pairs": {}, "gates": {}, "artifact_parity": {}}
for fam, (pin, size, plan) in PINS.items():
    arms = {}
    for side in ("base", "cand"):
        d = ROOT / "logs" / "default" / f"{side}-{fam}"
        sha = d.joinpath("index.sha256").read_text().split()[0]
        sz = int(d.joinpath("index-size.txt").read_text())
        psha = d.joinpath("plan.sha256").read_text().split()[0]
        arms[side] = {
            "index_sha256": sha, "size": sz, "pin_exact": sha == pin and sz == size,
            "cmp_rc": d.joinpath("cmp-rc.txt").read_text().strip() if d.joinpath("cmp-rc.txt").exists() else None,
            "plan_sha256": psha, "plan_exact": psha == plan,
            "ranges_sha256": d.joinpath("ranges.sha256").read_text().split()[0],
            "trailer_sha256": d.joinpath("trailer.sha256").read_text().split()[0],
            "time": time_fields(d / "time.txt"), "load": load_pair(d),
            "route": {k: (v if k == "PFP_ROUTE_LOOKAHEAD" else
                          {kk: vv for kk, vv in v.items() if kk in KEYS})
                      for k, v in route_fields(d / "stages.stderr").items()},
        }
    m["pins"][fam] = {"pin": pin, "size": size, "plan": plan,
                      "base": arms["base"], "cand": arms["cand"],
                      "plan_identical": arms["base"]["plan_sha256"] == arms["cand"]["plan_sha256"],
                      "ranges_identical": arms["base"]["ranges_sha256"] == arms["cand"]["ranges_sha256"],
                      "trailer_identical": arms["base"]["trailer_sha256"] == arms["cand"]["trailer_sha256"]}

for group, dirname in (("1g_pinned_40cpu", "plan-1g-pinned"), ("10g_256cpu", "plan-10g")):
    rows = []
    for d in sorted((ROOT / "logs" / dirname).iterdir()):
        if not d.is_dir():
            continue
        rf = route_fields(d / "stderr.log")
        row = {"arm": d.name, "plan_sha256": d.joinpath("plan.sha256").read_text().split()[0],
               "time": time_fields(d / "time.txt"), "load": load_pair(d)}
        for k in ("PFP_RADIX_PHASES", "PFP_ROUTE_OCCUPANCY", "PFP_ROUTE_PARALLEL", "PFP_ROUTE_LOOKAHEAD"):
            if k in rf:
                row[k] = (rf[k] if k == "PFP_ROUTE_LOOKAHEAD" else
                          {kk: vv for kk, vv in rf[k].items() if kk in KEYS})
        rows.append(row)
    m["plan_pairs"][group] = rows

for f in sorted((ROOT / "logs" / "gates").glob("*.log")) + sorted((ROOT / "logs" / "units").glob("*.log")):
    txt = f.read_text(errors="replace")
    m["gates"][f.name] = {"pass_line": txt.strip().splitlines()[-1] if txt.strip() else ""}

for fam in PINS:
    p = ROOT / "logs" / "default" / f"artifact-parity-{fam}.log"
    if p.exists():
        m["artifact_parity"][fam] = []
        for line in p.read_text().splitlines():
            d = dict(tok.split("=", 1) for tok in line.split())
            m["artifact_parity"][fam].append(
                {"pattern": d["pattern"], "files_base": int(d["files_base"]),
                 "files_cand": int(d["files_cand"]), "identical": d["identical"] == "1"})

(ROOT / "metrics" / "metrics.json").write_text(json.dumps(m, indent=1, sort_keys=True) + "\n")
print("W114_METRICS_WRITTEN", ROOT / "metrics" / "metrics.json")
