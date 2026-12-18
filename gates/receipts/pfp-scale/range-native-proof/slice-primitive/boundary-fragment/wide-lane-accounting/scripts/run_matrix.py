#!/usr/bin/env python3
"""W46 full exact-pin width matrix (16/64/128/256) on 100 MB and 1 GB."""
import hashlib, json, os, shutil, subprocess as sp, time
from pathlib import Path

XSA = Path("/tmp/w46-target-gated/release/xsa")
OUT = Path("gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/wide-lane-accounting/matrix")
WORK = Path("/tmp/w46/matrix")
BASE_ENV = {
    "ONE_EXPANSION_PROTOTYPE": "1",
    "PFP_COMPRESSED_CHI_CHUNKS": "1",
    "PFP_PARALLEL_ROUTE_REFINE": "1",
    "PFP_ROUTE_LOOKAHEAD": "128",
    "PFP_PAGED_ROUTE_DIRECTORY": "1",
    "PFP_WIDE_LANE_ACCOUNTING": "1",
}
FIXTURES = {
    "100m": {
        "raw": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw",
        "map": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map",
        "cols": "/tmp/range-summary-100m/columns",
        "target": 400000,
        "sha": "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
        "size": 91598584,
    },
    "1g": {
        "raw": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw",
        "map": "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map",
        "cols": "/mnt/nvme2n1/erikg/ladder/d1g-scratch/.xsa-pfp-88afe00515761d2a/columns",
        "target": 4000000,
        "sha": "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b",
        "size": 846903896,
    },
}

def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()

def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])

def last(log, prefix):
    ls = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    return fields(ls[-1]) if ls else {}

def first(log, prefix):
    ls = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    return fields(ls[0]) if ls else {}

rows = []
for fname, fx in FIXTURES.items():
    for width in (16, 64, 128, 256):
        label = f"{fname}-w{width}"
        arm = OUT / label
        if arm.exists():
            shutil.rmtree(arm)
        arm.mkdir(parents=True)
        w = WORK / label
        if w.exists():
            shutil.rmtree(w)
        w.mkdir(parents=True)
        out_index = w / "index"
        cmd = ["taskset", "-c", f"0-{width-1}", "/usr/bin/time", "-v", "-o", str(arm / "time.txt"),
               str(XSA), "build", "--pfp", fx["raw"], "--docs-map", fx["map"],
               "--range-native-internal", fx["cols"], "--range-native-work", str(w),
               "--range-native-fragments", "--range-native-groups", "512",
               "--range-native-workers", str(width), "--range-native-expand-lanes", str(width),
               "--range-native-target", str(fx["target"]),
               "--range-native-grant", "1073741824", "--range-native-cap", "1073741824",
               "--expected-sha", fx["sha"], "--expected-size", str(fx["size"]),
               "-o", str(out_index)]
        (arm / "command.txt").write_text("env " + " ".join(f"{k}={v}" for k, v in BASE_ENV.items()) + "\n" + " ".join(cmd) + "\n")
        env = dict(os.environ, **BASE_ENV)
        t0 = time.monotonic()
        p = sp.run(cmd, capture_output=True, text=True, env=env, timeout=1200)
        wall = time.monotonic() - t0
        (arm / "stdout.log").write_text(p.stdout)
        (arm / "stderr.log").write_text(p.stderr)
        stages_path = w / "range-fragment" / "logs" / "stages.stderr"
        stages = stages_path.read_text(errors="replace") if stages_path.is_file() else ""
        (arm / "stages.stderr").write_text(stages)
        plan_path = w / "range-fragment" / "range-plan.txt"
        plan_sha = sha(plan_path) if plan_path.is_file() else None
        pin_ok = out_index.is_file() and out_index.stat().st_size == fx["size"] and sha(out_index) == fx["sha"]
        tm = (arm / "time.txt").read_text(errors="replace")
        elapsed = next((s.split(":", 1)[1].strip() for s in tm.splitlines() if "Elapsed (wall clock)" in s), "")
        maxrss = next((s.split(":", 1)[1].strip() for s in tm.splitlines() if "Maximum resident set size" in s), "")
        rec = {
            "label": label, "fixture": fname, "workers": width, "lanes": width,
            "rc": p.returncode, "wall_s": round(wall, 3), "gnu_elapsed": elapsed,
            "maxrss_kib": maxrss, "pin_ok": pin_ok, "plan_sha": plan_sha,
            "plan_capacity": first(stages, "RANGE_NATIVE_PLAN_CAPACITY"),
            "capacity": last(stages, "RANGE_NATIVE_CAPACITY"),
            "lane_budget": last(stages, "RANGE_NATIVE_LANE_BUDGET phase=prepare"),
            "floor": last(stages, "PFP_ROWS_FLOOR phase=emit"),
            "construction_policy": last(stages, "PFP_ROUTE_CONSTRUCTION_POLICY"),
            "construction_final": last(stages, "PFP_ROUTE_CONSTRUCTION phase=final"),
            "parallel": last(stages, "PFP_ROUTE_PARALLEL"),
            "lookahead": last(stages, "PFP_ROUTE_LOOKAHEAD"),
            "radix": last(stages, "PFP_RADIX"),
            "radix_phases": last(stages, "PFP_RADIX_PHASES"),
            "pool": last(stages, "RANGE_NATIVE_POOL"),
            "retain": last(stages, "RANGE_FRAG_RETAIN"),
            "route_build": last(stages, "RANGE_FRAG_ROUTE_BUILD"),
            "plan": last(stages, "RANGE_FRAG_PLAN"),
            "wide_policy": last(stages, "PFP_WIDE_LANE_POLICY"),
            "refusal_lines": [s for s in stages.splitlines() if "REFUSED" in s],
        }
        (arm / "summary.json").write_text(json.dumps(rec, indent=2) + "\n")
        rows.append(rec)
        print(f"{label}: rc={p.returncode} pin_ok={pin_ok} wall={wall:.2f}s plan={plan_sha[:12] if plan_sha else None} slots={rec['capacity'].get('slots')} target={rec['plan_capacity'].get('capacity_target')} frontier={rec['construction_policy'].get('frontier_frames')}", flush=True)
        if p.returncode != 0 or not pin_ok:
            print(p.stderr[-4000:], flush=True)
            raise SystemExit(1)
        if stages.count("PFP_WIDE_LANE_POLICY") < 1 or rec["construction_policy"].get("wide_lane") != "1":
            raise SystemExit(f"{label}: wide policy missing")
        if width == 256 and fname == "10g":
            pass
(OUT / "summary.json").write_text(json.dumps(rows, indent=2) + "\n")
print("MATRIX_PASS arms=" + str(len(rows)))
