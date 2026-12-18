#!/usr/bin/env python3
"""Private W25 gated paged parallel/lookahead construction gate.

Exercises construction-time paged Route metadata on the parallel independent
prefix wave and first-divergence lookahead paths (`PFP_PAGED_ROUTE_DIRECTORY`
+ `PFP_PARALLEL_ROUTE_REFINE` + `PFP_ROUTE_LOOKAHEAD`).

Checks on the 100 MB fixture at grant 200 MiB (parallel active):
* flat-lookahead vs paged-lookahead exact plan/logical/event parity and a
  paged construction summary (mode=wave, bounded credits/frontier);
* flat-wave vs paged-wave exact plan/logical parity;
* deterministic construction/directory/order digests and plan bytes across
  construction page-window sizes, frontier sizes, pools and byte credits;
* named refusals for invalid controls, under/over window and working credits,
  frontier capacity and parallel control preservation;
* the default-compiled binary ignores every gate.

Usage: paged_parallel_construction_gate.py XSA [--default-xsa DEFAULT_XSA]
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
PAR_ENV = "PFP_PARALLEL_ROUTE_REFINE"
LOOK_ENV = "PFP_ROUTE_LOOKAHEAD"
POOL_ENV = "PFP_ROUTE_POOL"
CREDIT_ENV = "PFP_ROUTE_CREDIT"
EXTENT_ENV = "PFP_ROUTE_EXTENT_CREDIT"
CPAGES_ENV = "PFP_ROUTE_CONSTRUCTION_PAGES"
CCREDIT_ENV = "PFP_ROUTE_CONSTRUCTION_CREDIT"
CWORK_ENV = "PFP_ROUTE_CONSTRUCTION_WORK_CREDIT"
CFRONTIER_ENV = "PFP_ROUTE_CONSTRUCTION_FRONTIER"
CONTROLS = (GATE_ENV, PAR_ENV, LOOK_ENV, POOL_ENV, CREDIT_ENV, EXTENT_ENV,
            CPAGES_ENV, CCREDIT_ENV, CWORK_ENV, CFRONTIER_ENV)
PLAN_SHA_100M = "c2811632afe97df19cde2368fdba438280eb62368bf1c876a509fd53fa172aa7"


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
        "--range-native-grant", str(a.grant), "--range-native-cap", str(a.grant),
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
    cap = line(run["stages"], "RANGE_NATIVE_CAPACITY")
    return {
        "plan": line(run["stages"], "RANGE_FRAG_PLAN"),
        "plan_capacity": line(run["stages"], "RANGE_NATIVE_PLAN_CAPACITY"),
        "plan_refine": {k: v for k, v in line(run["stages"], "RANGE_NATIVE_PLAN_REFINE").items()
                        if k not in ("seconds", "slots")},
        "capacity": {k: cap[k] for k in ("slot_bytes", "marks_window_bytes",
                                         "margin_bytes", "posting_ram", "grant",
                                         "workers") if k in cap},
    }


def parallel_fields(run):
    d = maybe_line(run["stages"], "PFP_ROUTE_PARALLEL")
    keep = ("mode", "team", "pool", "waves", "max_wave", "window", "windows",
            "max_window", "extent_reserve_peak", "extent_credit", "splits",
            "jobs", "log_events", "fallback")
    return {k: d[k] for k in keep if k in d}


def parallel_equiv(run):
    d = parallel_fields(run)
    return {k: v for k, v in d.items() if k not in ("pool", "extent_credit")}


def lookahead_fields(run):
    return maybe_line(run["stages"], "PFP_ROUTE_LOOKAHEAD")


def event_lines(run):
    return sorted(s for s in run["stages"].splitlines()
                  if s.startswith("PFP_RADIX_EXTEND ") or s.startswith("PFP_RADIX_NOTE "))


def compare_parity(base, other, label):
    assert other["rc"] == 0, (label, other["rc"], other["stderr"][-4000:])
    assert other["plan"] is not None, (label, "plan missing")
    assert other["plan"] == base["plan"], f"{label}: plan bytes differ"
    assert logical_radix(other) == logical_radix(base), (label, "radix fields differ")
    assert logical_phases(other) == logical_phases(base), (label, "route phase counters differ")
    assert plan_fields(other) == plan_fields(base), (label, "plan fields differ")
    assert parallel_equiv(other) == parallel_equiv(base), (label, "parallel fields differ")
    assert lookahead_fields(other) == lookahead_fields(base), (label, "lookahead fields differ")
    assert event_lines(other) == event_lines(base), (label, "event lines differ")


def assert_parallel_active(run, label, lookahead):
    p = line(run["stages"], "PFP_ROUTE_PARALLEL")
    assert p.get("fallback") == "0", (label, p)
    assert p.get("mode") == ("lookahead" if lookahead else "wave"), (label, p)
    assert "PFP_ROUTE_PARALLEL_FALLBACK" not in run["stages"], label
    if lookahead:
        d = line(run["stages"], "PFP_ROUTE_LOOKAHEAD")
        assert int(d["parents"]) > 0 and int(d["passes"]) > 0, (label, d)
    else:
        assert not maybe_line(run["stages"], "PFP_ROUTE_LOOKAHEAD"), (label, "wave arm reported lookahead")
    return p


def assert_construction_active(run, label, pages=None, frontier=None):
    cons = line(run["stages"], "PFP_ROUTE_CONSTRUCTION phase=final")
    pub = line(run["stages"], "PFP_ROUTE_DIRECTORY phase=publish")
    fin = line(run["stages"], "PFP_ROUTE_DIRECTORY phase=final")
    shp = line(run["stages"], "RANGE_NATIVE_SHARED_PLAN")
    assert cons.get("version") == "1" and cons.get("magic") == "XRCONS01", (label, cons)
    assert cons.get("mode") == "wave", (label, cons)
    assert cons.get("lexical_order") == "1", (label, cons)
    assert int(cons["fd_used"]) == 1 and int(cons["fd_peak"]) == 1, (label, cons)
    assert int(pub["fd_used"]) == 1 and int(pub["fd_peak"]) == 2, (label, pub)
    bands = int(logical_radix(run)["ranges"])
    team = int(pub["team"])
    assert int(cons["bands_out"]) == bands, (label, cons, bands)
    assert int(cons["team"]) == team, (label, cons, team)
    assert int(cons["page_bands"]) == 64, (label, cons)
    assert int(cons["page_bytes"]) == int(pub["page_bytes"]), (label, cons, pub)
    assert int(cons["pages_out"]) == (bands + 63) // 64, (label, cons)
    assert int(cons["pages_in"]) == (int(cons["bands_in"]) + 63) // 64, (label, cons)
    assert int(cons["frontier_peak"]) <= int(cons["frontier_reserved"]), (label, cons)
    assert int(cons["wave_peak"]) <= int(cons["frontier_reserved"]), (label, cons)
    assert int(cons["wave_peak"]) <= int(cons["frontier_peak"]), (label, cons)
    if frontier is not None:
        assert int(cons["frontier_reserved"]) == frontier, (label, cons, frontier)
    assert int(cons["order_digest"], 16) != 0, (label, cons)
    page_bytes = int(cons["page_bytes"])
    cache_pages = int(cons["cache_pages"])
    if pages is not None:
        assert cache_pages == pages, (label, cons)
    assert int(cons["window_credit_bytes"]) == cache_pages * page_bytes, (label, cons)
    assert int(cons["credit_bytes"]) == int(cons["window_credit_bytes"]), (label, cons)
    assert int(cons["work_credit_bytes"]) == int(cons["work_required_bytes"]), (label, cons)
    assert int(cons["work_credit_bytes"]) > 0, (label, cons)
    assert int(cons["max_cached_pages"]) <= cache_pages, (label, cons)
    assert int(cons["cached_peak_bytes"]) <= int(cons["credit_bytes"]), (label, cons)
    assert int(cons["pinned_peak_bytes"]) <= int(cons["credit_bytes"]), (label, cons)
    assert int(cons["page_hits"]) + int(cons["page_loads"]) > 0, (label, cons)
    flat_expected = bands * (48 + team * 80)
    assert int(pub["flat_metadata_bytes"]) == flat_expected, (label, pub, flat_expected)
    assert int(pub["digest"], 16) != 0, (label, pub)
    assert fin["plan_builds"] == "1", (label, fin)
    assert shp.get("mode") == "immutable" and shp.get("publishes") == "1", (label, shp)
    route_floor = None
    for s in run["stages"].splitlines():
        if s.startswith("PFP_ROWS_FLOOR phase=route ") and "construction_window=" in s:
            route_floor = fields(s)
    assert route_floor, (label, "no bounded construction route floor line")
    assert int(route_floor["bands"]) == 0 and int(route_floor["layouts"]) == 0, (label, route_floor)
    assert int(route_floor["construction_window"]) == int(cons["window_credit_bytes"]), (label, route_floor, cons)
    assert int(route_floor["construction_working"]) == int(cons["work_credit_bytes"]), (label, route_floor, cons)
    return cons, pub, fin, shp, route_floor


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
    ap.add_argument("--target", type=int, default=1_000_000)
    ap.add_argument("--grant", type=int, default=200 << 20)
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
        tmp = Path(tempfile.mkdtemp(prefix="xsa-paged-parallel-construction-"))
        root = tmp
    if a.evidence:
        if a.evidence.exists():
            shutil.rmtree(a.evidence)
        a.evidence.mkdir(parents=True)
    results = {"arms": {}, "checks": []}

    # Flat lookahead (gate off) and paged lookahead (gate on) arms.
    flat_look = plan_arm(xsa, a, root / "flat-lookahead",
                         {PAR_ENV: "1", POOL_ENV: "8", LOOK_ENV: "128"})
    assert flat_look["rc"] == 0, flat_look["stderr"][-4000:]
    if a.raw == Path(DEFAULT_INPUTS) / "raw" and a.target == 1_000_000 and a.grant == 200 << 20:
        assert flat_look["plan_sha"] == PLAN_SHA_100M, (flat_look["plan_sha"], PLAN_SHA_100M)
    assert_parallel_active(flat_look, "flat-lookahead", True)
    assert "PFP_ROUTE_CONSTRUCTION" not in flat_look["stages"], "gate-off emitted construction line"
    assert not maybe_line(flat_look["stages"], "PFP_ROUTE_DIRECTORY"), "gate-off emitted directory line"
    results["arms"]["flat-lookahead"] = {"plan_sha": flat_look["plan_sha"],
                                         "parallel": parallel_fields(flat_look),
                                         "lookahead": lookahead_fields(flat_look)}

    paged_look = plan_arm(xsa, a, root / "paged-lookahead",
                          {PAR_ENV: "1", POOL_ENV: "8", LOOK_ENV: "128", GATE_ENV: "1"})
    compare_parity(flat_look, paged_look, "paged-lookahead")
    assert_parallel_active(paged_look, "paged-lookahead", True)
    cons, pub, fin, shp, rfloor = assert_construction_active(paged_look, "paged-lookahead")
    results["arms"]["paged-lookahead"] = {
        "plan_sha": paged_look["plan_sha"], "construction": cons, "publish": pub,
        "final": fin, "shared_plan": shp, "route_floor": rfloor,
        "parallel": parallel_fields(paged_look), "lookahead": lookahead_fields(paged_look),
    }
    results["checks"].append({"check": "paged-lookahead-parity", "ok": True})

    # Flat wave (no lookahead) and paged wave arms.
    flat_wave = plan_arm(xsa, a, root / "flat-wave", {PAR_ENV: "1", POOL_ENV: "8"})
    assert flat_wave["rc"] == 0, flat_wave["stderr"][-4000:]
    assert_parallel_active(flat_wave, "flat-wave", False)
    paged_wave = plan_arm(xsa, a, root / "paged-wave",
                          {PAR_ENV: "1", POOL_ENV: "8", GATE_ENV: "1"})
    compare_parity(flat_wave, paged_wave, "paged-wave")
    assert_parallel_active(paged_wave, "paged-wave", False)
    cw, pw, fw, sw, rfw = assert_construction_active(paged_wave, "paged-wave")
    results["arms"]["paged-wave"] = {
        "plan_sha": paged_wave["plan_sha"], "construction": cw, "publish": pw,
        "route_floor": rfw, "parallel": parallel_fields(paged_wave),
    }
    results["checks"].append({"check": "paged-wave-parity", "ok": True})

    # Determinism across construction page-window sizes, frontier sizes, pools and credits.
    base_cons_digest = cons["output_digest"]
    base_order_digest = cons["order_digest"]
    base_dir_digest = pub["digest"]
    page_bytes = int(cons["page_bytes"])
    window_credit = int(cons["window_credit_bytes"])
    work_required = int(cons["work_required_bytes"])
    for label, env_extra, pages, frontier in (
        ("cpages-1", {PAR_ENV: "1", POOL_ENV: "8", LOOK_ENV: "128", GATE_ENV: "1", CPAGES_ENV: "1"}, 1, None),
        ("cpages-2", {PAR_ENV: "1", POOL_ENV: "8", LOOK_ENV: "128", GATE_ENV: "1", CPAGES_ENV: "2"}, 2, None),
        ("cpages-16", {PAR_ENV: "1", POOL_ENV: "8", LOOK_ENV: "128", GATE_ENV: "1", CPAGES_ENV: "16"}, 16, None),
        ("frontier-256", {PAR_ENV: "1", POOL_ENV: "8", LOOK_ENV: "128", GATE_ENV: "1", CFRONTIER_ENV: "256"},
         None, 256),
        ("pool-1", {PAR_ENV: "1", POOL_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1"}, None, None),
        ("pool-16", {PAR_ENV: "1", POOL_ENV: "16", LOOK_ENV: "128", GATE_ENV: "1"}, None, None),
        ("credit-256k", {PAR_ENV: "1", POOL_ENV: "8", LOOK_ENV: "128", GATE_ENV: "1",
                         CREDIT_ENV: "262144"}, None, None),
        ("extent-1g", {PAR_ENV: "1", POOL_ENV: "8", LOOK_ENV: "128", GATE_ENV: "1",
                       EXTENT_ENV: str(1 << 30)}, None, None),
    ):
        run = plan_arm(xsa, a, root / label, env_extra)
        compare_parity(flat_look, run, label)
        assert_parallel_active(run, label, True)
        c2, p2, f2, s2, rf2 = assert_construction_active(run, label, pages=pages, frontier=frontier)
        assert c2["output_digest"] == base_cons_digest, (label, "construction output digest changed")
        assert c2["order_digest"] == base_order_digest, (label, "order digest changed")
        assert p2["digest"] == base_dir_digest, (label, "directory digest changed")
        if pages == 1:
            assert int(c2["page_loads"]) >= int(cons["page_loads"]), (label, "tiny window must not load fewer pages")
        if label == "credit-256k":
            par = line(run["stages"], "PFP_ROUTE_PARALLEL")
            assert int(par["credit_peak"]) <= 262144, (label, par)
        if label == "extent-1g":
            par = line(run["stages"], "PFP_ROUTE_PARALLEL")
            assert int(par["extent_reserve_peak"]) <= 1 << 30, (label, par)
        results["arms"][label] = {"plan_sha": run["plan_sha"], "construction": c2, "publish": p2}
        results["checks"].append({"check": label, "ok": True})

    # Refusal arms.
    for label, env_extra, token in (
        ("refuse-pages-0", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", CPAGES_ENV: "0"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=invalid_control"),
        ("refuse-pages-65", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", CPAGES_ENV: "65"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=invalid_control"),
        ("refuse-pages-invalid", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", CPAGES_ENV: "abc"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=invalid_control"),
        ("refuse-credit-0", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", CCREDIT_ENV: "0"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=invalid_control"),
        ("refuse-work-0", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", CWORK_ENV: "0"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=invalid_control"),
        ("refuse-frontier-0", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", CFRONTIER_ENV: "0"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=invalid_control"),
        ("refuse-frontier-over", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", CFRONTIER_ENV: "65537"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=invalid_control"),
        ("refuse-credit-under", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1",
                                 CCREDIT_ENV: str(window_credit - 1)},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=construction_credit"),
        ("refuse-credit-over", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1",
                                CCREDIT_ENV: str(window_credit + 1)},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=construction_over_credit"),
        ("refuse-work-under", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", CWORK_ENV: "1"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=working_credit"),
        ("refuse-work-over", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1",
                              CWORK_ENV: str(work_required + 1)},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=working_over_credit"),
        ("refuse-frontier-credit", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", CFRONTIER_ENV: "1"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit"),
        ("refuse-pool", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", POOL_ENV: "0"},
         "PFP_ROUTE_REFINE_REFUSED kind=pool"),
        ("refuse-credit-invalid", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", CREDIT_ENV: "abc"},
         "PFP_ROUTE_REFINE_REFUSED kind=credit"),
        ("refuse-lookahead", {PAR_ENV: "1", GATE_ENV: "1", LOOK_ENV: "257"},
         "PFP_ROUTE_REFINE_REFUSED kind=lookahead"),
        ("refuse-extent-credit", {PAR_ENV: "1", LOOK_ENV: "128", GATE_ENV: "1", EXTENT_ENV: "1024"},
         "PFP_ROUTE_REFINE_REFUSED kind=extent_credit"),
    ):
        run = plan_arm(xsa, a, root / label, env_extra)
        assert run["rc"] != 0, (label, "did not refuse", run["stderr"][-2000:])
        assert "REFUSED" in run["stages"], (label, run["stages"][-2000:])
        assert token in run["stages"], (label, token, run["stages"][-2000:])
        results["arms"][label] = {"rc": run["rc"], "refusal": [
            s for s in run["stages"].splitlines() if "REFUSED" in s][-1]}
        results["checks"].append({"check": label, "ok": True})

    # Default-compiled binary ignores the parallel/lookahead/paged gates.
    if default_xsa:
        base_d = plan_arm(default_xsa, a, root / "default-off", {})
        assert base_d["rc"] == 0, base_d["stderr"][-4000:]
        env_d = plan_arm(default_xsa, a, root / "default-on",
                         {PAR_ENV: "1", POOL_ENV: "8", LOOK_ENV: "128", GATE_ENV: "1"})
        compare_parity(base_d, env_d, "default-compile-gate")
        assert "PFP_ROUTE_CONSTRUCTION" not in env_d["stages"], "default build emitted construction line"
        assert not maybe_line(env_d["stages"], "PFP_ROUTE_DIRECTORY"), "default build emitted directory line"
        assert not maybe_line(env_d["stages"], "PFP_ROUTE_PARALLEL"), "default build ran parallel code"
        assert not maybe_line(env_d["stages"], "PFP_ROUTE_LOOKAHEAD"), "default build ran lookahead code"
        results["arms"]["default-compile-gate"] = {"plan_sha": env_d["plan_sha"]}
        results["checks"].append({"check": "compile-gate-off", "ok": True})

    if a.evidence:
        (a.evidence / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"PASS paged parallel construction gate: arms={len(results['arms'])} "
          f"checks={len(results['checks'])} plan_sha={flat_look['plan_sha']} "
          f"digest={pub['digest']} cons_out={cons['bands_out']} "
          f"window={cons['window_credit_bytes']} work={cons['work_credit_bytes']} "
          f"frontier_peak={cons['frontier_peak']} order_digest={cons['order_digest']} "
          f"page_loads={cons['page_loads']}")
    if tmp:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
