#!/usr/bin/env python3
"""Private W46 gated wide-lane RowsFloor/Route construction accounting gate.

Exercises the private `PFP_WIDE_LANE_ACCOUNTING` compile+env gate on the 100 MB
fixture (`--range-native-plan`):

* default-compiled binary ignores the env gate and keeps the baseline plane;
* a gated binary with the env unset keeps the unchanged baseline plan/slots;
* with the gate on it charges shared structures once across the declared pool,
  scales per-lane Marks/radix/pipes once, recovers slot capacity, preserves the
  exact plan bytes/pins, and resolves adaptive bounded construction credits;
* explicit construction frontier/page/credit/work controls and named refusals
  (invalid gate, fused policy conflict, under/over window/work credits, explicit
  frontier) are preserved;
* the parallel Route pool defaults to `team` and honours explicit lower caps;
* the construction policy line arithmetic matches the declared rate bounds.

Usage: wide_lane_accounting_gate.py XSA [--default-xsa DEFAULT_XSA]
       [--raw RAW] [--map MAP] [--columns DIR] [--work-root DIR]
       [--evidence DIR] [--groups N] [--workers N] [--lanes N]
       [--target N] [--grant BYTES] [--timeout S]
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
WIDE_ENV = "PFP_WIDE_LANE_ACCOUNTING"
GATE_ENV = "PFP_PAGED_ROUTE_DIRECTORY"
PAR_ENV = "PFP_PARALLEL_ROUTE_REFINE"
LOOK_ENV = "PFP_ROUTE_LOOKAHEAD"
POOL_ENV = "PFP_ROUTE_POOL"
CPAGES_ENV = "PFP_ROUTE_CONSTRUCTION_PAGES"
CCREDIT_ENV = "PFP_ROUTE_CONSTRUCTION_CREDIT"
CWORK_ENV = "PFP_ROUTE_CONSTRUCTION_WORK_CREDIT"
CFRONTIER_ENV = "PFP_ROUTE_CONSTRUCTION_FRONTIER"
CONTROLS = (WIDE_ENV, GATE_ENV, PAR_ENV, LOOK_ENV, POOL_ENV, CPAGES_ENV,
            CCREDIT_ENV, CWORK_ENV, CFRONTIER_ENV)
WIDE_BASE = {GATE_ENV: "1", PAR_ENV: "1", LOOK_ENV: "128", WIDE_ENV: "1"}


def clean_env():
    env = dict(os.environ)
    for key in CONTROLS:
        env.pop(key, None)
    return env


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def maybe_line(log, prefix, last=True):
    lines = [s for s in log.splitlines() if s.startswith(prefix + " ")]
    return fields(lines[-1] if last else lines[0]) if lines else {}


def line(log, prefix):
    d = maybe_line(log, prefix)
    assert d, f"missing {prefix} line in stage log"
    return d


def ceil_div(a, b):
    return (a + b - 1) // b


def marks_bytes(m):
    while True:
        m = ceil_div(m, 64)
        total = 0
        size = m
        while True:
            total += 8 * size
            if size <= 1:
                return total
            size = ceil_div(size, 64)


def plan_arm(xsa, a, work, env_extra, target=None, grant=None):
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
        "--range-native-target", str(target or a.target),
        "--range-native-grant", str(grant or a.grant),
        "--range-native-cap", str(grant or a.grant),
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


def assert_plan_parity(base, other, label):
    assert other["rc"] == 0, (label, other["rc"], other["stderr"][-4000:])
    assert other["plan"] is not None, (label, "plan missing")
    assert other["plan"] == base["plan"], f"{label}: plan bytes differ"
    assert {k: v for k, v in maybe_line(base["stages"], "RANGE_FRAG_PLAN").items()
            if k != "seconds"} == {k: v for k, v in maybe_line(other["stages"], "RANGE_FRAG_PLAN").items()
                                   if k != "seconds"}, f"{label}: plan fields differ"


def assert_wide_floor(run, a, label):
    cap = line(run["stages"], "RANGE_NATIVE_CAPACITY")
    budget = line(run["stages"], "RANGE_NATIVE_LANE_BUDGET phase=prepare")
    floor = line(run["stages"], "PFP_ROWS_FLOOR phase=emit")
    pol = line(run["stages"], "PFP_WIDE_LANE_POLICY")
    assert pol.get("version") == "1" and pol.get("mode") == "one_thread_per_lane", (label, pol)
    assert pol.get("lane_threads") == "1" and pol.get("pool_lanes") == str(a.workers), (label, pol)
    assert pol.get("shared_structures") == "charged_once_across_pool", (label, pol)
    assert pol.get("parallel_route_pool") == "team_unless_explicit_cap", (label, pol)
    assert pol.get("default_activation") == "NO-GO", (label, pol)
    assert floor.get("wide_lane") == "1" and budget.get("wide_lane") == "1", (label, floor, budget)
    assert int(floor["wide_lane_threads"]) == 1 and int(budget["wide_lane_threads"]) == 1, (label, floor, budget)
    assert int(floor["wide_lane_pool"]) == a.workers and int(budget["wide_lane_pool"]) == a.workers, (label, floor, budget)
    shared_once = int(floor["shared_once_bytes"])
    assert shared_once == int(budget["shared_once_bytes"]), (label, floor, budget)
    shared_lane = int(floor["shared_lane_bytes"])
    assert shared_lane == ceil_div(shared_once, a.workers), (label, floor, budget)
    assert shared_lane == int(budget["shared_lane_bytes"]), (label, floor, budget)
    # Fixed charged terms in wide mode are the once-per-pool shared share plus
    # the declared one-thread-per-lane pipes and radix counters.
    assert int(budget["fixed_bytes"]) == shared_lane + int(floor["pipes"]) + int(floor["radix"]), (
        label, budget, floor)
    assert int(floor["pipes"]) == int(budget["fixed_bytes"]) - shared_lane - int(floor["radix"]), (label, floor)
    # Marks window charge is one declared emitter thread, not the team width.
    assert int(budget["marks_window_bytes"]) == int(cap["marks_window_bytes"]), (label, budget, cap)
    assert int(cap["slots"]) == int(budget["slots"]), (label, budget, cap)
    slot_bytes = int(cap["slot_bytes"])
    arena = int(budget["arena_bytes"])
    assert arena == 2 * slot_bytes * int(cap["slots"]), (label, budget, cap)
    total = int(budget["total_bytes"])
    assert total == (int(budget["fixed_bytes"]) + int(budget["marks_window_bytes"]) +
                     int(budget["margin_bytes"]) + arena + int(budget["tile_bytes"]) +
                     int(cap["posting_ram"])), (label, budget, cap)
    assert total == int(cap["budget_bytes"]) <= int(cap["grant"]), (label, budget, cap)
    # Floor line at one slot is the exact charged sum.
    floor_total = (int(budget["fixed_bytes"]) + int(floor["marks_window"]) +
                   int(floor["margin"]) + int(floor["minimum_slots"]) + int(floor["tile_controls"]))
    assert int(floor["anonymous_bytes"]) == floor_total, (label, floor, budget)
    assert line(run["stages"], "RANGE_FRAG_PLAN")["target"] == str(a.target), label
    return floor, budget, cap


def assert_construction_policy(run, a, label, expect_frontier=None, expect_pages=None,
                               frontier_source="adaptive", page_source="adaptive"):
    pol = line(run["stages"], "PFP_ROUTE_CONSTRUCTION_POLICY")
    fin = line(run["stages"], "PFP_ROUTE_CONSTRUCTION phase=final")
    assert pol.get("version") == "1" and pol.get("wide_lane") == "1", (label, pol)
    root_bands = int(pol["root_bands"])
    team = int(pol["team"])
    max_children = int(pol["max_children"])
    assert team == a.workers, (label, pol)
    assert pol["frontier_source"] == frontier_source, (label, pol)
    assert pol["page_source"] == page_source, (label, pol)
    if expect_frontier is None:
        expect_frontier = min(65536, max(1024, 4 * root_bands + 2 * max_children + team))
    assert int(pol["frontier_frames"]) == expect_frontier, (label, pol, expect_frontier)
    page_bytes = int(pol["page_bytes"])
    if expect_pages is None:
        root_pages = ceil_div(root_bands, 64) if root_bands else 0
        pages = min(8, max(2, root_pages))
        cap_pages = max(1, (8 << 20) // page_bytes)
        expect_pages = max(1, min(pages, cap_pages))
    assert int(pol["cache_pages"]) == expect_pages, (label, pol, expect_pages)
    assert int(pol["window_credit_bytes"]) == expect_pages * page_bytes, (label, pol)
    assert int(pol["work_required_bytes"]) == int(fin["work_credit_bytes"]), (label, pol, fin)
    assert int(fin["frontier_reserved"]) == expect_frontier, (label, fin, pol)
    assert int(fin["frontier_peak"]) <= expect_frontier, (label, fin)
    assert int(fin["wave_peak"]) <= expect_frontier, (label, fin)
    assert int(fin["cache_pages"]) == expect_pages, (label, fin)
    assert int(fin["credit_bytes"]) == expect_pages * page_bytes, (label, fin)
    assert int(fin["max_cached_pages"]) <= expect_pages, (label, fin)
    assert int(fin["frontier_peak"]) <= expect_frontier, (label, fin)
    return pol, fin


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
    ap.add_argument("--target", type=int, default=400_000)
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
        tmp = Path(tempfile.mkdtemp(prefix="xsa-wide-lane-"))
        root = tmp
    results = {"arms": {}, "checks": []}

    base_env = {GATE_ENV: "1", PAR_ENV: "1", LOOK_ENV: "128"}
    baseline = plan_arm(xsa, a, root / "baseline", base_env)
    assert baseline["rc"] == 0, baseline["stderr"][-4000:]
    assert "PFP_WIDE_LANE_POLICY" not in baseline["stages"], "wide policy active with env unset"
    base_capacity = line(baseline["stages"], "RANGE_NATIVE_PLAN_CAPACITY")
    base_final_cap = line(baseline["stages"], "RANGE_NATIVE_CAPACITY")
    base_floor = line(baseline["stages"], "PFP_ROWS_FLOOR phase=emit")
    assert "wide_lane" not in base_floor, "baseline floor reported wide_lane"
    results["arms"]["baseline"] = {"plan_sha": baseline["plan_sha"],
                                   "capacity": base_capacity, "final_capacity": base_final_cap,
                                   "floor": base_floor}

    wide = plan_arm(xsa, a, root / "wide", {**base_env, WIDE_ENV: "1"})
    assert_plan_parity(baseline, wide, "wide-parity")
    floor, budget, cap = assert_wide_floor(wide, a, "wide")
    assert int(cap["slots"]) > int(base_final_cap["slots"]), (
        "wide capacity did not recover", cap, base_final_cap)
    assert int(cap["marks_window_bytes"]) * a.workers > int(budget["marks_window_bytes"]), (
        "marks window still team-scaled", cap, budget)
    cpol, cfin = assert_construction_policy(wide, a, "wide")
    results["arms"]["wide"] = {
        "plan_sha": wide["plan_sha"], "floor": floor, "budget": budget,
        "capacity": cap, "construction_policy": cpol, "construction_final": cfin,
    }
    results["checks"].append({"check": "wide-parity-and-accounting", "ok": True})

    # Explicit additive gates ignore the wide compile+env gate.
    if default_xsa:
        off0 = plan_arm(default_xsa, a, root / "default-off", {})
        off1 = plan_arm(default_xsa, a, root / "default-on", {**base_env, WIDE_ENV: "1"})
        assert_plan_parity(off0, off1, "default-compile-gate")
        assert "PFP_WIDE_LANE_POLICY" not in off1["stages"], "default build honoured wide env"
        assert "wide_lane" not in line(off1["stages"], "PFP_ROWS_FLOOR phase=emit"), off1["stages"][-2000:]
        assert "PFP_ROUTE_CONSTRUCTION_POLICY" not in off1["stages"], "default build emitted construction policy"
        results["arms"]["default-compile-gate"] = {"plan_sha": off1["plan_sha"]}
        results["checks"].append({"check": "compile-gate-off", "ok": True})

    # Explicit construction controls override adaptive defaults and preserve
    # exact plan output.
    explicit_front = plan_arm(xsa, a, root / "explicit-frontier",
                              {**base_env, WIDE_ENV: "1", CFRONTIER_ENV: "1024"})
    assert_plan_parity(baseline, explicit_front, "explicit-frontier")
    assert_construction_policy(explicit_front, a, "explicit-frontier",
                               expect_frontier=1024, frontier_source="explicit")
    results["arms"]["explicit-frontier"] = {"plan_sha": explicit_front["plan_sha"]}

    explicit_pages = plan_arm(xsa, a, root / "explicit-pages",
                              {**base_env, WIDE_ENV: "1", CPAGES_ENV: "8"})
    assert_plan_parity(baseline, explicit_pages, "explicit-pages")
    assert_construction_policy(explicit_pages, a, "explicit-pages",
                               expect_pages=8, page_source="explicit")
    results["arms"]["explicit-pages"] = {"plan_sha": explicit_pages["plan_sha"]}
    results["checks"].append({"check": "explicit-controls", "ok": True})

    # Named refusals and credit checks against the resolved adaptive dollars.
    window = int(cpol["window_credit_bytes"])
    work = int(cpol["work_required_bytes"])
    for label, env_extra, token in (
        ("refuse-wide-invalid", {WIDE_ENV: "2"}, "PFP_WIDE_LANE_REFUSED kind=invalid_control"),
        ("refuse-wide-fused", {**base_env, WIDE_ENV: "1", "ONE_EXPANSION_FUSED_MULTIRANGE": "1"},
         "PFP_WIDE_LANE_REFUSED kind=policy_conflict"),
        ("refuse-credit-under", {**base_env, WIDE_ENV: "1", CCREDIT_ENV: str(window - 1)},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=construction_credit"),
        ("refuse-credit-over", {**base_env, WIDE_ENV: "1", CCREDIT_ENV: str(window + 1)},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=construction_over_credit"),
        ("refuse-work-under", {**base_env, WIDE_ENV: "1", CWORK_ENV: str(work - 1)},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=working_credit"),
        ("refuse-work-over", {**base_env, WIDE_ENV: "1", CWORK_ENV: str(work + 1)},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=working_over_credit"),
        ("refuse-frontier-explicit", {**base_env, WIDE_ENV: "1", CFRONTIER_ENV: "1"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit"),
        ("refuse-frontier-invalid", {**base_env, WIDE_ENV: "1", CFRONTIER_ENV: "65537"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=invalid_control"),
        ("refuse-pages-invalid", {**base_env, WIDE_ENV: "1", CPAGES_ENV: "0"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=invalid_control"),
    ):
        run = plan_arm(xsa, a, root / label, env_extra)
        assert run["rc"] != 0, (label, "did not refuse", run["stderr"][-2000:])
        assert token in run["stages"], (label, token, run["stages"][-3000:])
        results["arms"][label] = {
            "rc": run["rc"],
            "refusal": [s for s in run["stages"].splitlines() if "REFUSED" in s][-1],
        }
        results["checks"].append({"check": label, "ok": True})

    # Parallel Route pool: defaults to team, honours an explicit lower cap.
    small_grant = 192 << 20
    par_base = plan_arm(xsa, a, root / "pool-default",
                        {**base_env, WIDE_ENV: "1"}, grant=small_grant)
    assert par_base["rc"] == 0, par_base["stderr"][-4000:]
    par0 = line(par_base["stages"], "PFP_ROUTE_PARALLEL")
    assert int(par0["team"]) == a.workers and int(par0["pool"]) == a.workers, par0
    assert "PFP_ROUTE_PARALLEL_FALLBACK" not in par_base["stages"], par_base["stages"][-2000:]
    assert "PFP_ROUTE_PARALLEL_REFUSED" not in par_base["stages"], par_base["stages"][-2000:]
    par_cap = plan_arm(xsa, a, root / "pool-capped",
                       {**base_env, WIDE_ENV: "1", POOL_ENV: str(max(1, a.workers // 2))},
                       grant=small_grant)
    assert par_cap["rc"] == 0, par_cap["stderr"][-4000:]
    pc = line(par_cap["stages"], "PFP_ROUTE_PARALLEL")
    assert int(pc["team"]) == a.workers and int(pc["pool"]) == max(1, a.workers // 2), pc
    assert_plan_parity(par_base, par_cap, "pool-cap-parity")
    results["arms"]["pool-default"] = par0
    results["arms"]["pool-capped"] = pc
    results["checks"].append({"check": "parallel-pool-scaling", "ok": True})

    if a.evidence:
        if a.evidence.exists():
            shutil.rmtree(a.evidence)
        a.evidence.mkdir(parents=True)
        (a.evidence / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"PASS wide lane accounting gate: arms={len(results['arms'])} "
          f"checks={len(results['checks'])} plan_sha={wide['plan_sha']} "
          f"base_slots={base_final_cap['slots']} wide_slots={cap['slots']} "
          f"base_target={base_capacity['capacity_target']} "
          f"wide_target={line(wide['stages'], 'RANGE_NATIVE_PLAN_CAPACITY')['capacity_target']} "
          f"frontier={cpol['frontier_frames']} pages={cpol['cache_pages']} "
          f"work={cpol['work_required_bytes']} pool={par0['team']}/{par0['pool']}")
    if tmp:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
