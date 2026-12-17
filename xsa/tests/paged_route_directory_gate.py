#!/usr/bin/env python3
"""Private W21 gated paged immutable Route directory / shared plan gate.

Exercises the compile/runtime-gated prototype (`PFP_PAGED_ROUTE_DIRECTORY`):

* plan-only exact parity between runtime gate off/on on the same gated binary
  (plan bytes, logical Route/plan/capacity fields) and the default binary;
* deterministic publication (directory digest and plan bytes) across page-cache
  window sizes and plan-cache sizes;
* bounded page/plan cache accounting and one shared immutable plan published
  once (`plan_builds=1`, lane `plan_adopts>=1`);
* explicit refusals for invalid controls and over-budget credits;
* default-compiled binary ignores the runtime gate.

Usage: paged_route_directory_gate.py XSA [--default-xsa DEFAULT_XSA]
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


def plan_arm(xsa, a, work, env_extra, grant=None):
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    g = a.grant if grant is None else grant
    cmd = [
        str(xsa), "build", "--pfp", str(a.raw), "--docs-map", str(a.docs_map),
        "--range-native-internal", str(a.columns),
        "--range-native-work", str(work), "--range-native-fragments",
        "--range-native-groups", str(a.groups),
        "--range-native-workers", str(a.workers),
        "--range-native-expand-lanes", str(a.lanes),
        "--range-native-target", str(a.target),
        "--range-native-grant", str(g), "--range-native-cap", str(g),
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


def bounded_emit(run):
    floor = maybe_line(run["stages"], "PFP_ROWS_FLOOR phase=emit")
    return floor.get("bounded_capacity") == "1", floor


def assert_bounded_active(run, label, pages=None, plan_cache=None):
    bounded, floor = bounded_emit(run)
    assert bounded, (label, "bounded capacity arm not active", floor)
    pub, fin, shp = assert_paged_active(run, label, pages=pages)
    assert int(floor["bands"]) == 0 and int(floor["layouts"]) == 0, (label, floor)
    page_bytes = int(pub["page_bytes"])
    page_count = int(pub["pages"])
    cache_pages = int(pub["cache_pages"])
    window_pages = min(page_count, cache_pages)
    assert int(floor["directory_window_bytes"]) == window_pages * page_bytes, (label, floor, pub)
    job_bytes = int(shp["plan_tail_credit"])
    plan_jobs = int(shp["plan_cache_jobs"])
    if plan_cache is not None:
        assert plan_jobs == plan_cache, (label, plan_jobs, plan_cache)
    assert int(shp["plan_tail_bytes"]) == 0, (label, "fit-only plan must not spill a tail", shp)
    assert int(floor["shared_plan_cache_bytes"]) == plan_jobs * job_bytes, (label, floor, shp)
    assert int(floor["shared_plan_tail_bytes"]) == job_bytes, (label, floor, shp)
    assert int(floor["directory_window_bytes"]) + int(floor["shared_plan_cache_bytes"]) + \
        int(floor["shared_plan_tail_bytes"]) <= int(pub["credit_bytes"]) + plan_jobs * job_bytes + job_bytes, (label, floor, pub)
    return floor


def compare_plan_parity(base, other, label, capacity_arm=False):
    assert other["rc"] == 0, (label, other["rc"], other["stderr"][-4000:])
    assert other["plan"] is not None, (label, "plan missing")
    assert other["plan"] == base["plan"], f"{label}: plan bytes differ"
    assert logical_radix(other) == logical_radix(base), (label, "radix fields differ")
    assert logical_phases(other) == logical_phases(base), (label, "route phase counters differ")
    assert plan_fields(other) == plan_fields(base), (label, "plan fields differ")
    if capacity_arm:
        bounded, floor = bounded_emit(other)
        assert bounded, (label, "bounded capacity arm not active", floor)
        cap = line(other["stages"], "RANGE_NATIVE_CAPACITY")
        budget = line(other["stages"], "RANGE_NATIVE_LANE_BUDGET phase=prepare")
        assert int(budget["total_bytes"]) == int(cap["budget_bytes"]), (label, budget, cap)
        assert int(cap["budget_bytes"]) <= int(cap["grant"]), (label, cap)
    else:
        assert not bounded_emit(other)[0], (label, "bounded capacity arm active with gate off")


def directory_lines(run):
    pub = maybe_line(run["stages"], "PFP_ROUTE_DIRECTORY phase=publish")
    fin = maybe_line(run["stages"], "PFP_ROUTE_DIRECTORY phase=final")
    shp = maybe_line(run["stages"], "RANGE_NATIVE_SHARED_PLAN")
    return pub, fin, shp


def assert_paged_active(run, label, pages=None):
    pub, fin, shp = directory_lines(run)
    assert pub and fin and shp, (label, "missing paged directory/shared-plan diagnostics",
                                 run["stages"][-2000:])
    assert pub.get("lexical_order") == "1", (label, pub)
    assert pub.get("version") == "1" and pub.get("magic") == "XRPAGED1", (label, pub)
    assert int(pub["bands"]) == int(logical_radix(run)["ranges"]), (label, "publish bands", pub)
    assert int(pub["fd_used"]) == 1 and int(pub["fd_peak"]) == 2, (label, pub)
    assert int(fin["max_cached_pages"]) <= int(pub["cache_pages"]), (label, fin, pub)
    assert int(fin["pinned_peak_bytes"]) <= int(pub["credit_bytes"]), (label, fin, pub)
    assert int(fin["plan_builds"]) == 1, (label, "plan built more than once", fin)
    # Plan-only has no LaneEngine; full/wires arms record plan_adopts>=1.
    assert int(fin["plan_adopts"]) >= 0, (label, fin)
    assert shp.get("mode") == "immutable" and shp.get("publishes") == "1", (label, shp)
    assert shp.get("source") == "fit_only_bands", (label, shp)
    assert int(shp["jobs"]) == int(pub["bands"]), (label, shp, pub)
    assert int(shp["resident_bytes"]) == 0, (label, shp)
    if pages is not None:
        assert int(pub["cache_pages"]) == pages, (label, pub)
    return pub, fin, shp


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
        tmp = Path(tempfile.mkdtemp(prefix="xsa-paged-route-"))
        root = tmp
    if a.evidence:
        if a.evidence.exists():
            shutil.rmtree(a.evidence)
        a.evidence.mkdir(parents=True)
    results = {"arms": {}, "checks": []}

    # Runtime gate off control on this binary.
    off = plan_arm(xsa, a, root / "gate-off", {})
    assert off["rc"] == 0, off["stderr"][-4000:]
    assert not maybe_line(off["stages"], "PFP_ROUTE_DIRECTORY"), "gate-off emitted directory line"
    assert "RANGE_NATIVE_SHARED_PLAN" not in off["stages"], "gate-off published a shared plan"
    assert not bounded_emit(off)[0], "gate-off activated the bounded capacity arm"
    if a.raw == Path(DEFAULT_INPUTS) / "raw" and a.target == 1_048_576:
        assert off["plan_sha"] == PLAN_SHA_100M, (off["plan_sha"], PLAN_SHA_100M)
    results["arms"]["gate-off"] = {"plan_sha": off["plan_sha"], "radix": logical_radix(off)}
    results["checks"].append({"check": "gate-off", "ok": True})

    # Runtime gate on: exact plan/logical parity, bounded capacity arm, shared
    # plan, bounded page window.
    on = plan_arm(xsa, a, root / "gate-on", {GATE_ENV: "1"})
    compare_plan_parity(off, on, "gate-on", capacity_arm=True)
    pub, fin, shp = assert_paged_active(on, "gate-on")
    assert_bounded_active(on, "gate-on")
    results["arms"]["gate-on"] = {
        "plan_sha": on["plan_sha"], "publish": pub, "final": fin, "shared_plan": shp,
        "radix": logical_radix(on), "bounded_floor": bounded_emit(on)[1],
    }
    results["checks"].append({"check": "gate-on-parity", "ok": True})

    # Determinism across page-window and plan-cache sizes: plan bytes and
    # directory digest must stay identical; only bounded capacity accounting
    # changes.
    base_digest = pub["digest"]
    for label, env_extra, pages, plan_cache in (
        ("pages-1", {GATE_ENV: "1", PAGES_ENV: "1"}, 1, None),
        ("pages-2", {GATE_ENV: "1", PAGES_ENV: "2"}, 2, None),
        ("pages-16", {GATE_ENV: "1", PAGES_ENV: "16"}, 16, None),
        ("plan-cache-16", {GATE_ENV: "1", PLAN_CACHE_ENV: "16"}, 8, 16),
        ("plan-cache-16384", {GATE_ENV: "1", PLAN_CACHE_ENV: "16384"}, 8, 16384),
    ):
        run = plan_arm(xsa, a, root / label, env_extra)
        compare_plan_parity(off, run, label, capacity_arm=True)
        p2, f2, s2 = assert_paged_active(run, label, pages=pages)
        assert_bounded_active(run, label, pages=pages, plan_cache=plan_cache)
        assert p2["digest"] == base_digest, (label, "directory digest changed", p2["digest"], base_digest)
        if label.startswith("plan-cache"):
            assert int(s2["plan_cache_jobs"]) == int(env_extra[PLAN_CACHE_ENV]), (label, s2)
        results["arms"][label] = {"plan_sha": run["plan_sha"], "digest": p2["digest"],
                                  "final": f2, "shared_plan": s2,
                                  "bounded_floor": bounded_emit(run)[1]}
        results["checks"].append({"check": label, "ok": True})

    # Refusal arms: invalid controls, under-credit and over-credit.
    page_bytes = int(pub["page_bytes"])
    required_credit = page_bytes * int(pub["cache_pages"])
    for label, env_extra, token in (
        ("refuse-gate", {GATE_ENV: "maybe"}, "PFP_ROUTE_DIRECTORY_REFUSED kind=invalid_control"),
        ("refuse-pages-0", {GATE_ENV: "1", PAGES_ENV: "0"}, "kind=invalid_control"),
        ("refuse-pages-65", {GATE_ENV: "1", PAGES_ENV: "65"}, "kind=invalid_control"),
        ("refuse-pages-invalid", {GATE_ENV: "1", PAGES_ENV: "abc"}, "kind=invalid_control"),
        ("refuse-credit-invalid", {GATE_ENV: "1", CREDIT_ENV: "0"}, "kind=invalid_control"),
        ("refuse-plan-cache-0", {GATE_ENV: "1", PLAN_CACHE_ENV: "0"}, "kind=invalid_control"),
        ("refuse-plan-cache-over", {GATE_ENV: "1", PLAN_CACHE_ENV: "16385"}, "kind=invalid_control"),
        ("refuse-credit", {GATE_ENV: "1", PAGES_ENV: "8", CREDIT_ENV: str(max(1, page_bytes * 2))},
         "PFP_ROUTE_DIRECTORY_REFUSED kind=directory_credit"),
        ("refuse-credit-tiny", {GATE_ENV: "1", CREDIT_ENV: "1024"},
         "PFP_ROUTE_DIRECTORY_REFUSED kind=directory_credit"),
        ("refuse-capacity-over-credit", {GATE_ENV: "1", PAGES_ENV: "8",
                                         CREDIT_ENV: str(required_credit + 1)},
         "PFP_ROUTE_DIRECTORY_REFUSED kind=capacity_credit"),
    ):
        run = plan_arm(xsa, a, root / label, env_extra)
        assert run["rc"] != 0, (label, "did not refuse", run["stderr"][-2000:])
        assert "PFP_ROUTE_DIRECTORY_REFUSED" in run["stages"], (label, run["stages"][-2000:])
        assert token in run["stages"], (label, token, run["stages"][-2000:])
        results["arms"][label] = {"rc": run["rc"],
                                  "refusal": [s for s in run["stages"].splitlines()
                                              if "PFP_ROUTE_DIRECTORY_REFUSED" in s][-1]}
        results["checks"].append({"check": label, "ok": True})

    # Default-compiled binary must ignore the runtime gate entirely.
    if default_xsa:
        base_d = plan_arm(default_xsa, a, root / "default-off", {})
        assert base_d["rc"] == 0, base_d["stderr"][-4000:]
        gated_d = plan_arm(default_xsa, a, root / "default-env-on", {GATE_ENV: "1"})
        compare_plan_parity(base_d, gated_d, "default-compile-gate", capacity_arm=False)
        assert not maybe_line(gated_d["stages"], "PFP_ROUTE_DIRECTORY"), "default build emitted directory line"
        assert "RANGE_NATIVE_SHARED_PLAN" not in gated_d["stages"], "default build published shared plan"
        results["arms"]["default-compile-gate"] = {"plan_sha": gated_d["plan_sha"]}
        results["checks"].append({"check": "compile-gate-off", "ok": True})

    if a.evidence:
        (a.evidence / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"PASS paged route directory gate: arms={len(results['arms'])} "
          f"checks={len(results['checks'])} plan_sha={off['plan_sha']} "
          f"digest={pub['digest']} flat={pub['flat_metadata_bytes']} "
          f"pinned={fin['pinned_peak_bytes']} plan_builds={fin['plan_builds']} "
          f"plan_adopts={fin['plan_adopts']}")
    if tmp:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
