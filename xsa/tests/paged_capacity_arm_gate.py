#!/usr/bin/env python3
"""Private W22 gated bounded-window RowsFloor capacity-arm gate.

Under `XSA_BUILD_PAGED_ROUTE_DIRECTORY=1` + `PFP_PAGED_ROUTE_DIRECTORY=1`,
RowsFloor charges the declared bounded directory page window plus explicit
shared-plan cache/tail credits instead of the flat band x team layout vectors.
This gate verifies on the 100 MB fixture:

* gate-off and default-compiled binaries keep the flat accounting and the exact
  plan SHA unchanged;
* gate-on activates the bounded arm (`bounded_capacity=1`), its credits match
  the published directory geometry and plan-cache control, and the reported
  lane budget is the exact checked sum of fixed + marks + margin + slots +
  tiles;
* a declared window smaller than the flat metadata credits slots (capacity
  gain), while the larger default window at this small rung is reported
  honestly as no gain;
* invalid controls and an over-credit declared directory credit refuse by
  name (`kind=capacity_credit`).

Usage: paged_capacity_arm_gate.py XSA [--default-xsa DEFAULT_XSA]
       [--raw RAW] [--map MAP] [--columns DIR] [--work-root DIR]
       [--evidence DIR] [--groups N] [--workers N] [--lanes N]
       [--target N] [--grant BYTES]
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
GATE_ENV = "PFP_PAGED_ROUTE_DIRECTORY"
PAGES_ENV = "PFP_ROUTE_DIRECTORY_PAGES"
CREDIT_ENV = "PFP_ROUTE_DIRECTORY_CREDIT"
PLAN_CACHE_ENV = "PFP_ROUTE_DIRECTORY_PLAN_CACHE"
PLAN_SHA_100M = "84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2"


def clean_env():
    env = dict(os.environ)
    for key in (GATE_ENV, PAGES_ENV, CREDIT_ENV, PLAN_CACHE_ENV):
        env.pop(key, None)
    return env


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def maybe_line(log, prefix, last=True):
    lines = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    if not lines:
        return {}
    return fields(lines[-1] if last else lines[0])


def line(log, prefix):
    d = maybe_line(log, prefix)
    assert d, f"missing {prefix} line in stage log"
    return d


def plan_arm(xsa, a, work, env_extra):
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
        "--range-native-grant", str(a.grant),
        "--range-native-cap", str(a.grant),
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


def capacity(run):
    return line(run["stages"], "RANGE_NATIVE_CAPACITY")


def bounded_floor(run):
    d = maybe_line(run["stages"], "PFP_ROWS_FLOOR phase=emit")
    return d.get("bounded_capacity") == "1", d


def lane_budget(run):
    return line(run["stages"], "RANGE_NATIVE_LANE_BUDGET phase=prepare")


def assert_budget_arithmetic(run, label):
    floor = maybe_line(run["stages"], "PFP_ROWS_FLOOR phase=emit")
    budget = lane_budget(run)
    cap = capacity(run)
    grant = int(cap["grant"])
    slots = int(cap["slots"])
    assert int(budget["slots"]) == slots, (label, budget, cap)
    assert int(budget["grant"]) == grant == int(floor["grant"]), (label, budget, floor)
    fixed = int(budget["fixed_bytes"])
    marks = int(budget["marks_window_bytes"])
    margin = int(budget["margin_bytes"])
    tile = int(budget["tile_bytes"])
    arena = int(budget["arena_bytes"])
    total = int(budget["total_bytes"])
    assert arena == 2 * int(cap["slot_bytes"]) * slots, (label, budget, cap)
    assert total == fixed + marks + margin + arena + tile + int(cap["posting_ram"]), (label, budget, cap)
    assert total == int(cap["budget_bytes"]) <= grant, (label, budget, cap)
    assert int(cap["arena_bytes"]) == arena, (label, budget, cap)
    assert int(cap["marks_window_bytes"]) * int(cap["workers"]) == marks, (label, budget, cap)
    return floor, budget, cap


def assert_bounded_arm(run, label, pages=None, plan_cache=None):
    bounded, floor = bounded_floor(run)
    assert bounded, (label, "bounded capacity arm not active", floor)
    pub = line(run["stages"], "PFP_ROUTE_DIRECTORY phase=publish")
    fin = line(run["stages"], "PFP_ROUTE_DIRECTORY phase=final")
    shp = line(run["stages"], "RANGE_NATIVE_SHARED_PLAN")
    assert int(floor["bands"]) == 0 and int(floor["layouts"]) == 0, (label, floor)
    page_bytes = int(pub["page_bytes"])
    cache_pages = int(pub["cache_pages"])
    window_pages = min(int(pub["pages"]), cache_pages)
    assert int(floor["directory_window_bytes"]) == window_pages * page_bytes, (label, floor, pub)
    job_bytes = int(shp["plan_tail_credit"])
    plan_jobs = int(shp["plan_cache_jobs"])
    if pages is not None:
        assert cache_pages == pages, (label, pub)
    if plan_cache is not None:
        assert plan_jobs == plan_cache, (label, shp)
    assert int(floor["shared_plan_cache_bytes"]) == plan_jobs * job_bytes, (label, floor, shp)
    assert int(floor["shared_plan_tail_bytes"]) == job_bytes, (label, floor, shp)
    assert int(shp["resident_bytes"]) == 0 and int(shp["plan_tail_bytes"]) == 0, (label, shp)
    assert int(fin["max_cached_pages"]) <= cache_pages, (label, fin, pub)
    assert int(fin["pinned_peak_bytes"]) <= int(fin["credit_bytes"]), (label, fin)
    assert int(fin["plan_builds"]) == 1, (label, fin)
    floor, budget, cap = assert_budget_arithmetic(run, label)
    # The reported fixed floor is the checked sum of its own logged terms.
    terms = sum(int(floor[k]) for k in (
        "view_controls", "stripes", "bands", "layouts", "planner", "pipes", "radix",
        "directory_window_bytes", "shared_plan_cache_bytes", "shared_plan_tail_bytes"))
    assert int(budget["fixed_bytes"]) == terms, (label, floor, budget)
    credits = (int(floor["directory_window_bytes"]) + int(floor["shared_plan_cache_bytes"]) +
               int(floor["shared_plan_tail_bytes"]))
    return floor, budget, cap, credits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xsa", type=Path)
    ap.add_argument("--default-xsa", type=Path)
    ap.add_argument("--raw", type=Path, default=Path(DEFAULT_INPUTS) / "raw")
    ap.add_argument("--map", dest="docs_map", type=Path, default=Path(DEFAULT_INPUTS) / "map")
    ap.add_argument("--columns", type=Path, default=Path(DEFAULT_COLUMNS))
    ap.add_argument("--work-root", type=Path)
    ap.add_argument("--evidence", type=Path)
    ap.add_argument("--groups", type=int, default=16)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--lanes", type=int, default=16)
    ap.add_argument("--target", type=int, default=1_048_576)
    ap.add_argument("--grant", type=int, default=1 << 30)
    ap.add_argument("--timeout", type=int, default=600)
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
        tmp = Path(tempfile.mkdtemp(prefix="xsa-paged-capacity-"))
        root = tmp
    if a.evidence:
        if a.evidence.exists():
            shutil.rmtree(a.evidence)
        a.evidence.mkdir(parents=True)
    results = {"arms": {}, "checks": []}

    off = plan_arm(xsa, a, root / "gate-off", {})
    assert off["rc"] == 0, off["stderr"][-4000:]
    assert not bounded_floor(off)[0], "gate-off activated the bounded arm"
    if a.raw == Path(DEFAULT_INPUTS) / "raw" and a.target == 1_048_576:
        assert off["plan_sha"] == PLAN_SHA_100M, (off["plan_sha"], PLAN_SHA_100M)
    off_floor, off_budget, off_cap = assert_budget_arithmetic(off, "gate-off")
    results["arms"]["gate-off"] = {"plan_sha": off["plan_sha"], "capacity": off_cap,
                                   "floor": off_floor, "budget": off_budget}
    results["checks"].append({"check": "gate-off-flat", "ok": True})

    on = plan_arm(xsa, a, root / "gate-on", {GATE_ENV: "1"})
    assert on["rc"] == 0, on["stderr"][-4000:]
    assert on["plan"] == off["plan"], "gate-on plan bytes changed under bounded credits"
    deterministic = {
        "PFP_RADIX": ("w", "buckets", "ranges", "max_bucket", "depth_passes",
                      "grant", "dictionary", "census_bytes", "refined_offsets",
                      "census_posting_bytes", "source", "root_offsets",
                      "census_unit", "max_depth_used", "multiword_buckets", "target"),
        "PFP_RADIX_PHASES": ("refine_parents", "refine_steps", "refine_splits",
                             "refine_unary", "refine_keep", "refine_write_offsets",
                             "root_buckets", "final_bands", "max_depth",
                             "refined_offsets", "root_offsets", "census_bytes",
                             "posting_read_bytes"),
        "RANGE_FRAG_PLAN": ("n", "m", "jobs", "ranges", "requested", "target"),
    }
    for prefix, keys in deterministic.items():
        da, db = line(on["stages"], prefix), line(off["stages"], prefix)
        assert {k: da[k] for k in keys} == {k: db[k] for k in keys}, \
            f"gate-on {prefix} fields changed"
    on_floor, on_budget, on_cap, on_credits = assert_bounded_arm(on, "gate-on")
    results["arms"]["gate-on"] = {"plan_sha": on["plan_sha"], "capacity": on_cap,
                                  "floor": on_floor, "budget": on_budget,
                                  "credits": on_credits}
    results["checks"].append({"check": "gate-on-bounded", "ok": True})

    # A smaller declared window/plan-cache credits slots above the flat arm at
    # the same 100 MB geometry; the default larger window is reported as is.
    gain = plan_arm(xsa, a, root / "bounded-gain",
                    {GATE_ENV: "1", PAGES_ENV: "1", PLAN_CACHE_ENV: "1"})
    assert gain["rc"] == 0, gain["stderr"][-4000:]
    assert gain["plan"] == off["plan"], "bounded-gain plan bytes changed"
    g_floor, g_budget, g_cap, g_credits = assert_bounded_arm(
        gain, "bounded-gain", pages=1, plan_cache=1)
    assert g_credits < int(off_floor["bands"]) + int(off_floor["layouts"]), (g_floor, off_floor)
    assert int(g_cap["slots"]) > int(off_cap["slots"]), (g_cap, off_cap)
    results["arms"]["bounded-gain"] = {"plan_sha": gain["plan_sha"], "capacity": g_cap,
                                       "floor": g_floor, "budget": g_budget,
                                       "credits": g_credits}
    results["checks"].append({"check": "bounded-gain-slots", "ok": True})

    pub = line(on["stages"], "PFP_ROUTE_DIRECTORY phase=publish")
    page_bytes = int(pub["page_bytes"])
    required = page_bytes * int(pub["cache_pages"])
    for label, env_extra, token in (
        ("refuse-over-credit", {GATE_ENV: "1", PAGES_ENV: "8",
                                CREDIT_ENV: str(required + 1)},
         "PFP_ROUTE_DIRECTORY_REFUSED kind=capacity_credit"),
        ("refuse-under-credit", {GATE_ENV: "1", PAGES_ENV: "8",
                                 CREDIT_ENV: str(required - 1)},
         "PFP_ROUTE_DIRECTORY_REFUSED kind=directory_credit"),
        ("refuse-pages-invalid", {GATE_ENV: "1", PAGES_ENV: "abc"},
         "PFP_ROUTE_DIRECTORY_REFUSED kind=invalid_control"),
        ("refuse-plan-cache-invalid", {GATE_ENV: "1", PLAN_CACHE_ENV: "16385"},
         "PFP_ROUTE_DIRECTORY_REFUSED kind=invalid_control"),
    ):
        run = plan_arm(xsa, a, root / label, env_extra)
        assert run["rc"] != 0, (label, "did not refuse", run["stderr"][-2000:])
        assert token in run["stages"], (label, token, run["stages"][-2000:])
        results["arms"][label] = {"rc": run["rc"], "refusal": [
            s for s in run["stages"].splitlines() if "PFP_ROUTE_DIRECTORY_REFUSED" in s][-1]}
        results["checks"].append({"check": label, "ok": True})

    if default_xsa:
        base_d = plan_arm(default_xsa, a, root / "default-off", {})
        assert base_d["rc"] == 0, base_d["stderr"][-4000:]
        env_d = plan_arm(default_xsa, a, root / "default-env-on", {GATE_ENV: "1"})
        assert env_d["rc"] == 0, env_d["stderr"][-4000:]
        assert env_d["plan"] == base_d["plan"] == off["plan"], "default binary plan changed"
        assert not bounded_floor(env_d)[0], "default binary activated bounded arm"
        assert lane_budget(env_d) == lane_budget(off), "default binary budget changed"
        results["arms"]["default-compile-gate"] = {"plan_sha": env_d["plan_sha"]}
        results["checks"].append({"check": "compile-gate-off", "ok": True})

    if a.evidence:
        (a.evidence / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"PASS paged capacity arm gate: arms={len(results['arms'])} checks={len(results['checks'])} "
          f"plan_sha={off['plan_sha']} off_slots={off_cap['slots']} "
          f"on_slots={on_cap['slots']} credits={on_credits} "
          f"flat_metadata={int(off_floor['bands']) + int(off_floor['layouts'])} "
          f"gain_slots={g_cap['slots']} gain_credits={g_credits}")
    if tmp:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
