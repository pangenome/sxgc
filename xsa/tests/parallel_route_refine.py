#!/usr/bin/env python3
"""Private gated tests for parallel Route refinement (W10/W13 window).

Exercises the compile/runtime-gated prototype (`PFP_PARALLEL_ROUTE_REFINE`):

* exact plan parity (plan bytes, capacity/planner/radix logical fields) against
  the same binary's serial path;
* determinism across task-pool sizes and credit caps;
* bounded byte credits (reported peak <= configured credit) and an explicit
  refusal when a fixed-window destination reservation exceeds
  `PFP_ROUTE_EXTENT_CREDIT`;
* explicit refusal when the configured credit/pool/extent credit is too small
  or invalid;
* fallback to the serial DFS when the resident posting memfd is active, and
  default-compiled binaries ignoring the runtime gate.

Usage: parallel_route_refine.py XSA [--default-xsa DEFAULT_XSA] [--raw RAW]
       [--map MAP] [--columns DIR] [--work-root DIR] [--evidence DIR]
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import tempfile

DEFAULT_INPUTS = "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs"
DEFAULT_COLUMNS = "/tmp/range-summary-100m/columns"
PARALLEL_ENV = "PFP_PARALLEL_ROUTE_REFINE"
POOL_ENV = "PFP_ROUTE_POOL"
CREDIT_ENV = "PFP_ROUTE_CREDIT"
EXTENT_CREDIT_ENV = "PFP_ROUTE_EXTENT_CREDIT"


def clean_env():
    env = dict(os.environ)
    for key in (PARALLEL_ENV, POOL_ENV, CREDIT_ENV, EXTENT_CREDIT_ENV):
        env.pop(key, None)
    return env


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def line(log, prefix, last=True):
    lines = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    assert lines, f"missing {prefix} line in stage log"
    return fields(lines[-1] if last else lines[0])


def maybe_line(log, prefix, last=True):
    lines = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    if not lines:
        return {}
    return fields(lines[-1] if last else lines[0])


def plan_arm(xsa, a, work, env_extra, grant):
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    cmd = [
        str(xsa), "build", "--pfp", str(a.raw), "--docs-map", str(a.docs_map),
        "--range-native-internal", str(a.columns),
        "--range-native-work", str(work), "--range-native-fragments",
        "--range-native-groups", str(a.groups),
        "--range-native-workers", str(a.workers),
        "--range-native-expand-lanes", str(a.lanes),
        "--range-native-target", str(a.target),
        "--range-native-grant", str(grant), "--range-native-cap", str(grant),
        "--range-native-plan", "--range-native-quiet",
    ]
    env = clean_env()
    env.update(env_extra)
    p = sp.run(cmd, capture_output=True, text=True, timeout=a.timeout, env=env)
    base = work / "range-fragment"
    stages_path = base / "logs" / "stages.stderr"
    stages = stages_path.read_text(errors="replace") if stages_path.is_file() else ""
    plan_path = base / "range-plan.txt"
    plan = plan_path.read_bytes() if plan_path.is_file() else None
    return {"rc": p.returncode, "stdout": p.stdout, "stderr": p.stderr,
            "stages": stages, "plan": plan,
            "plan_sha": hashlib.sha256(plan).hexdigest() if plan is not None else None}


def logical_radix(run):
    """Route plan/ranges/jobs/bands fields: exclude scratch extent placement and timings."""
    d = line(run["stages"], "PFP_RADIX")
    keep = ("w", "buckets", "ranges", "max_bucket", "depth_passes", "dictionary",
            "census_bytes", "refined_offsets", "census_posting_bytes", "source",
            "root_offsets", "census_unit", "max_depth_used", "multiword_buckets",
            "target", "grant")
    return {k: d[k] for k in keep if k in d}


def logical_phases(run):
    d = line(run["stages"], "PFP_RADIX_PHASES")
    keep = ("refine_parents", "refine_steps", "refine_splits", "refine_unary",
            "refine_keep", "refine_write_offsets", "root_buckets", "final_bands",
            "max_depth", "refined_offsets", "root_offsets", "census_bytes",
            "posting_read_bytes")
    return {k: d[k] for k in keep if k in d}


def plan_fields(run):
    return {
        "plan": line(run["stages"], "RANGE_FRAG_PLAN"),
        "capacity": line(run["stages"], "RANGE_NATIVE_CAPACITY"),
        "plan_capacity": line(run["stages"], "RANGE_NATIVE_PLAN_CAPACITY"),
        "plan_refine": line(run["stages"], "RANGE_NATIVE_PLAN_REFINE"),
    }


def check_policy_plan_parity(run):
    d = plan_fields(run)
    cap = d["capacity"]
    return {
        "plan": d["plan"],
        "plan_capacity": d["plan_capacity"],
        "plan_refine": {k: v for k, v in d["plan_refine"].items() if k != "seconds"},
        "capacity": {k: cap[k] for k in ("slots", "slot_bytes", "arena_bytes",
                                         "marks_window_bytes", "margin_bytes",
                                         "budget_bytes", "posting_ram", "grant",
                                         "workers") if k in cap},
    }


def compare_parity(base, other, label):
    assert other["rc"] == 0, (label, other["rc"], other["stderr"][-4000:])
    assert other["plan"] is not None, (label, "plan missing")
    assert other["plan"] == base["plan"], f"{label}: plan bytes differ"
    assert logical_radix(other) == logical_radix(base), (label, "radix fields differ")
    assert logical_phases(other) == logical_phases(base), (label, "route phase counters differ")
    assert check_policy_plan_parity(other) == check_policy_plan_parity(base), (label, "plan fields differ")


def parallel_line(run):
    return maybe_line(run["stages"], "PFP_ROUTE_PARALLEL")


def assert_parallel_active(run, label):
    d = parallel_line(run)
    assert d, f"{label}: missing PFP_ROUTE_PARALLEL"
    assert d.get("mode") == "wave" and d.get("fallback") == "0", (label, d)
    assert 0 < int(d["window"]), (label, d)
    assert int(d["max_window"]) <= int(d["window"]), (label, d)
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("--default-xsa", type=Path,
                    help="default-compiled binary (without the compile gate), if available")
    ap.add_argument("--raw", type=Path, default=Path(DEFAULT_INPUTS) / "raw")
    ap.add_argument("--map", dest="docs_map", type=Path, default=Path(DEFAULT_INPUTS) / "map")
    ap.add_argument("--columns", type=Path, default=Path(DEFAULT_COLUMNS))
    ap.add_argument("--work-root", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--groups", type=int, default=16)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--lanes", type=int, default=16)
    ap.add_argument("--target", type=int, default=1_000_000)
    ap.add_argument("--credit-grant", type=int, default=200 << 20,
                    help="grant with resident postings inactive (parallel path); must keep target unclamped")
    ap.add_argument("--default-grant", type=int, default=1 << 30,
                    help="grant with resident postings active (fallback path)")
    ap.add_argument("--timeout", type=int, default=300)
    a = ap.parse_args()
    xsa = a.xsa.resolve()
    default_xsa = a.default_xsa.resolve() if a.default_xsa else None
    tmp = None
    if a.work_root:
        root = a.work_root
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
    else:
        tmp = Path(tempfile.mkdtemp(prefix="xsa-par-route-"))
        root = tmp
    if a.evidence:
        if a.evidence.exists():
            shutil.rmtree(a.evidence)
        a.evidence.mkdir(parents=True)
    results = {"arms": {}, "checks": []}

    # Serial baseline on this binary (runtime gate off), resident-inactive grant.
    serial = plan_arm(xsa, a, root / "serial", {}, a.credit_grant)
    assert serial["rc"] == 0, serial["stderr"][-4000:]
    assert not maybe_line(serial["stages"], "PFP_ROUTE_PARALLEL"), "gated binary serial arm reported parallel"
    assert "PFP_ROUTE_PARALLEL_FALLBACK" not in serial["stages"], "serial arm reported fallback"
    results["arms"]["serial"] = {"plan_sha": serial["plan_sha"],
                                 "radix": logical_radix(serial),
                                 "phases": logical_phases(serial)}

    # Determinism across fixed-pool sizes.
    for pool in (1, 2, 4, 8, a.workers):
        label = f"pool-{pool}"
        run = plan_arm(xsa, a, root / label,
                       {PARALLEL_ENV: "1", POOL_ENV: str(pool)}, a.credit_grant)
        compare_parity(serial, run, label)
        pd = assert_parallel_active(run, label)
        assert int(pd["pool"]) == pool, (label, pd)
        results["arms"][label] = {"plan_sha": run["plan_sha"], "parallel": pd,
                                  "radix": logical_radix(run)}
        results["checks"].append({"check": f"determinism-{label}", "ok": True})

    # Budget arm: bounded byte credit smaller than default but enough for the work.
    configured = 262_144
    run = plan_arm(xsa, a, root / "budget",
                   {PARALLEL_ENV: "1", POOL_ENV: "8", CREDIT_ENV: str(configured)},
                   a.credit_grant)
    compare_parity(serial, run, "budget")
    pd = assert_parallel_active(run, "budget")
    assert int(pd["credit_peak"]) <= configured, ("credit_peak exceeds configured", pd)
    assert int(pd["credit_configured"]) == configured, ("credit_configured", pd)
    results["arms"]["budget"] = {"plan_sha": run["plan_sha"], "parallel": pd}
    results["checks"].append({"check": "budget", "ok": True})

    # Extent-credit arm: a bounded window reservation credit is honored and
    # does not change the deterministic window boundaries or logical output.
    extent_credit = 1 << 30
    run = plan_arm(xsa, a, root / "extent-budget",
                   {PARALLEL_ENV: "1", POOL_ENV: "8", EXTENT_CREDIT_ENV: str(extent_credit)},
                   a.credit_grant)
    compare_parity(serial, run, "extent-budget")
    pd = assert_parallel_active(run, "extent-budget")
    assert int(pd["extent_credit"]) == extent_credit, ("extent_credit", pd)
    assert int(pd["extent_reserve_peak"]) <= extent_credit, ("extent_reserve_peak", pd)
    results["arms"]["extent-budget"] = {"plan_sha": run["plan_sha"], "parallel": pd}
    results["checks"].append({"check": "extent-budget", "ok": True})

    # Refusal arms: explicit budget/pool refusals with no silent overflow.
    for label, env_extra, token in (
        ("refuse-credit", {PARALLEL_ENV: "1", CREDIT_ENV: "1024"}, "kind=classify_credit"),
        ("refuse-pool", {PARALLEL_ENV: "1", POOL_ENV: "0"}, "kind=pool"),
        ("refuse-credit-invalid", {PARALLEL_ENV: "1", CREDIT_ENV: "abc"}, "kind=credit"),
        ("refuse-extent-credit", {PARALLEL_ENV: "1", EXTENT_CREDIT_ENV: "1024"}, "kind=extent_credit"),
        ("refuse-extent-credit-invalid", {PARALLEL_ENV: "1", EXTENT_CREDIT_ENV: "abc"}, "kind=extent_credit"),
    ):
        run = plan_arm(xsa, a, root / label, env_extra, a.credit_grant)
        assert run["rc"] != 0, (label, "did not refuse", run["stderr"][-2000:])
        assert "PFP_ROUTE_REFINE_REFUSED" in run["stages"], (label, "no refusal diagnostic", run["stages"][-2000:])
        assert token in run["stages"], (label, f"missing {token}", run["stages"][-2000:])
        results["arms"][label] = {"rc": run["rc"],
                                  "refusal": [s for s in run["stages"].splitlines()
                                              if "PFP_ROUTE_REFINE_REFUSED" in s][-1]}
        results["checks"].append({"check": label, "ok": True})

    # Fallback: resident posting memfd active (1 GiB grant at 100 MB) must fall
    # back to serial with byte/plan parity against the serial arm at that grant.
    serial_fb = plan_arm(xsa, a, root / "serial-fallback", {}, a.default_grant)
    assert serial_fb["rc"] == 0, serial_fb["stderr"][-4000:]
    fb = plan_arm(xsa, a, root / "fallback",
                  {PARALLEL_ENV: "1", POOL_ENV: "8"}, a.default_grant)
    compare_parity(serial_fb, fb, "fallback")
    assert "PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings" in fb["stages"], fb["stages"][-2000:]
    assert not maybe_line(fb["stages"], "PFP_ROUTE_PARALLEL"), "fallback arm ran the parallel path"
    results["arms"]["fallback"] = {"plan_sha": fb["plan_sha"],
                                   "fallback": [s for s in fb["stages"].splitlines()
                                                if s.startswith("PFP_ROUTE_PARALLEL_FALLBACK")][-1]}
    results["checks"].append({"check": "fallback", "ok": True})

    # Default-compiled binary must ignore the runtime gate (compile gate off).
    if default_xsa:
        base_d = plan_arm(default_xsa, a, root / "default-off", {}, a.credit_grant)
        assert base_d["rc"] == 0, base_d["stderr"][-4000:]
        gated_d = plan_arm(default_xsa, a, root / "default-env-on",
                           {PARALLEL_ENV: "1", POOL_ENV: "8"}, a.credit_grant)
        compare_parity(base_d, gated_d, "default-compile-gate")
        assert not maybe_line(gated_d["stages"], "PFP_ROUTE_PARALLEL"), "default build ran parallel code"
        assert "PFP_ROUTE_PARALLEL_FALLBACK" not in gated_d["stages"], "default build reported gate fallback"
        results["arms"]["default-compile-gate"] = {"plan_sha": gated_d["plan_sha"]}
        results["checks"].append({"check": "compile-gate-off", "ok": True})

    if a.evidence:
        (a.evidence / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"PASS parallel route refine gate: arms={len(results['arms'])} checks={len(results['checks'])} "
          f"plan_sha={serial['plan_sha']}")
    if tmp:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
