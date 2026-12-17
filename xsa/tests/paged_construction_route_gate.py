#!/usr/bin/env python3
"""Private W24 gated construction-time paged Route metadata gate.

Exercises the compile/runtime-gated prototype (`PFP_PAGED_ROUTE_DIRECTORY`):
construction-time bands/layouts/refinement frontier are stored in a private
unlinked page file with a declared bounded page window and working credit.

Checks on the 100 MB fixture:
* gate-off exact plan SHA and unchanged flat accounting; gate-on exact plan
  bytes/logical fields/directory digest parity and bounded construction;
* deterministic construction output digest and directory digest across
  construction page-window sizes, with only cache accounting changing;
* explicit refusals for invalid controls, construction/working credits,
  frontier capacity and over-credit;
* the default-compiled binary ignores every construction control.

Usage: paged_construction_route_gate.py XSA [--default-xsa DEFAULT_XSA]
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
CPAGES_ENV = "PFP_ROUTE_CONSTRUCTION_PAGES"
CCREDIT_ENV = "PFP_ROUTE_CONSTRUCTION_CREDIT"
CWORK_ENV = "PFP_ROUTE_CONSTRUCTION_WORK_CREDIT"
CFRONTIER_ENV = "PFP_ROUTE_CONSTRUCTION_FRONTIER"
PLAN_SHA_100M = "84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2"
DIR_DIGEST_100M = "04c2982174a58478"


def clean_env():
    env = dict(os.environ)
    for key in (GATE_ENV, CPAGES_ENV, CCREDIT_ENV, CWORK_ENV, CFRONTIER_ENV):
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


def compare_plan_parity(base, other, label):
    assert other["rc"] == 0, (label, other["rc"], other["stderr"][-4000:])
    assert other["plan"] is not None, (label, "plan missing")
    assert other["plan"] == base["plan"], f"{label}: plan bytes differ"
    assert logical_radix(other) == logical_radix(base), (label, "radix fields differ")
    assert logical_phases(other) == logical_phases(base), (label, "route phase counters differ")
    assert plan_fields(other) == plan_fields(base), (label, "plan fields differ")


def assert_construction_active(run, label, pages=None):
    cons = line(run["stages"], "PFP_ROUTE_CONSTRUCTION phase=final")
    pub = line(run["stages"], "PFP_ROUTE_DIRECTORY phase=publish")
    fin = line(run["stages"], "PFP_ROUTE_DIRECTORY phase=final")
    shp = line(run["stages"], "RANGE_NATIVE_SHARED_PLAN")
    assert cons.get("version") == "1" and cons.get("magic") == "XRCONS01", (label, cons)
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
    # W21/W22 publication parity: the logical flat final metadata bytes are
    # preserved even though no flat vectors existed during refinement.
    flat_expected = bands * (48 + team * 80)
    assert int(pub["flat_metadata_bytes"]) == flat_expected, (label, pub, flat_expected)
    assert pub["digest"] == DIR_DIGEST_100M, (label, pub)
    assert fin["plan_builds"] == "1", (label, fin)
    assert shp.get("mode") == "immutable" and shp.get("publishes") == "1", (label, shp)
    # The bounded route floor records the construction window/working credit
    # in place of flat band/layout vectors.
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
        tmp = Path(tempfile.mkdtemp(prefix="xsa-paged-construction-"))
        root = tmp
    if a.evidence:
        if a.evidence.exists():
            shutil.rmtree(a.evidence)
        a.evidence.mkdir(parents=True)
    results = {"arms": {}, "checks": []}

    # Gate off: original flat construction path, no construction/directory lines.
    off = plan_arm(xsa, a, root / "gate-off", {})
    assert off["rc"] == 0, off["stderr"][-4000:]
    assert "PFP_ROUTE_CONSTRUCTION" not in off["stages"], "gate-off emitted construction line"
    assert not maybe_line(off["stages"], "PFP_ROUTE_DIRECTORY"), "gate-off emitted directory line"
    if a.raw == Path(DEFAULT_INPUTS) / "raw" and a.target == 1_048_576:
        assert off["plan_sha"] == PLAN_SHA_100M, (off["plan_sha"], PLAN_SHA_100M)
    results["arms"]["gate-off"] = {"plan_sha": off["plan_sha"], "radix": logical_radix(off)}
    results["checks"].append({"check": "gate-off", "ok": True})

    # Gate on: exact plan/logical/directory parity, construction paged active.
    on = plan_arm(xsa, a, root / "gate-on", {GATE_ENV: "1"})
    compare_plan_parity(off, on, "gate-on")
    cons, pub, fin, shp, rfloor = assert_construction_active(on, "gate-on")
    assert int(cons["output_digest"], 16) != 0, ("output digest", cons)
    results["arms"]["gate-on"] = {
        "plan_sha": on["plan_sha"], "construction": cons, "publish": pub,
        "final": fin, "shared_plan": shp, "route_floor": rfloor,
        "radix": logical_radix(on),
    }
    results["checks"].append({"check": "gate-on-parity", "ok": True})

    # Determinism across construction page-window sizes: plan, directory digest
    # and construction output digest are invariant; only cache accounting moves.
    base_digest = cons["output_digest"]
    for label, env_extra, pages in (
        ("cpages-1", {GATE_ENV: "1", CPAGES_ENV: "1"}, 1),
        ("cpages-2", {GATE_ENV: "1", CPAGES_ENV: "2"}, 2),
        ("cpages-16", {GATE_ENV: "1", CPAGES_ENV: "16"}, 16),
    ):
        run = plan_arm(xsa, a, root / label, env_extra)
        compare_plan_parity(off, run, label)
        c2, p2, f2, s2, rf2 = assert_construction_active(run, label, pages=pages)
        assert c2["output_digest"] == base_digest, (label, "construction output digest changed",
                                                    c2["output_digest"], base_digest)
        assert p2["digest"] == pub["digest"], (label, "directory digest changed")
        if pages == 1:
            assert int(c2["page_loads"]) >= int(cons["page_loads"]), (label, "tiny window must not load fewer pages")
        results["arms"][label] = {"plan_sha": run["plan_sha"], "construction": c2,
                                  "publish": p2, "route_floor": rf2}
        results["checks"].append({"check": label, "ok": True})

    # Gate-off must ignore construction controls entirely (fallback path).
    ignored = plan_arm(xsa, a, root / "gate-off-controls", {CPAGES_ENV: "0", CCREDIT_ENV: "0"})
    assert ignored["rc"] == 0, ignored["stderr"][-4000:]
    compare_plan_parity(off, ignored, "gate-off-controls")
    assert "PFP_ROUTE_CONSTRUCTION" not in ignored["stages"], "gate-off parsed construction controls"
    results["arms"]["gate-off-controls"] = {"plan_sha": ignored["plan_sha"]}
    results["checks"].append({"check": "gate-off-ignores-controls", "ok": True})

    # Refusal arms: invalid controls, under/over credits, working credit, frontier.
    page_bytes = int(cons["page_bytes"])
    window_credit = int(cons["window_credit_bytes"])
    work_required = int(cons["work_required_bytes"])
    for label, env_extra, token in (
        ("refuse-pages-0", {GATE_ENV: "1", CPAGES_ENV: "0"}, "kind=invalid_control"),
        ("refuse-pages-65", {GATE_ENV: "1", CPAGES_ENV: "65"}, "kind=invalid_control"),
        ("refuse-pages-invalid", {GATE_ENV: "1", CPAGES_ENV: "abc"}, "kind=invalid_control"),
        ("refuse-credit-0", {GATE_ENV: "1", CCREDIT_ENV: "0"}, "kind=invalid_control"),
        ("refuse-work-0", {GATE_ENV: "1", CWORK_ENV: "0"}, "kind=invalid_control"),
        ("refuse-frontier-0", {GATE_ENV: "1", CFRONTIER_ENV: "0"}, "kind=invalid_control"),
        ("refuse-frontier-over", {GATE_ENV: "1", CFRONTIER_ENV: "65537"}, "kind=invalid_control"),
        ("refuse-credit-under", {GATE_ENV: "1", CCREDIT_ENV: str(window_credit - 1)},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=construction_credit"),
        ("refuse-credit-over", {GATE_ENV: "1", CCREDIT_ENV: str(window_credit + 1)},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=construction_over_credit"),
        ("refuse-work-under", {GATE_ENV: "1", CWORK_ENV: "1"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=working_credit"),
        ("refuse-work-over", {GATE_ENV: "1", CWORK_ENV: str(work_required + 1)},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=working_over_credit"),
        ("refuse-frontier", {GATE_ENV: "1", CFRONTIER_ENV: "1"},
         "PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit"),
    ):
        run = plan_arm(xsa, a, root / label, env_extra)
        assert run["rc"] != 0, (label, "did not refuse", run["stderr"][-2000:])
        assert "PFP_ROUTE_CONSTRUCTION_REFUSED" in run["stages"], (label, run["stages"][-2000:])
        assert token in run["stages"], (label, token, run["stages"][-2000:])
        results["arms"][label] = {"rc": run["rc"], "refusal": [
            s for s in run["stages"].splitlines() if "PFP_ROUTE_CONSTRUCTION_REFUSED" in s][-1]}
        results["checks"].append({"check": label, "ok": True})

    # Default-compiled binary ignores the runtime gate and construction controls.
    if default_xsa:
        base_d = plan_arm(default_xsa, a, root / "default-off", {})
        assert base_d["rc"] == 0, base_d["stderr"][-4000:]
        env_d = plan_arm(default_xsa, a, root / "default-env-on",
                         {GATE_ENV: "1", CPAGES_ENV: "1", CCREDIT_ENV: "1"})
        compare_plan_parity(base_d, env_d, "default-compile-gate")
        assert "PFP_ROUTE_CONSTRUCTION" not in env_d["stages"], "default build emitted construction line"
        assert not maybe_line(env_d["stages"], "PFP_ROUTE_DIRECTORY"), "default build emitted directory line"
        results["arms"]["default-compile-gate"] = {"plan_sha": env_d["plan_sha"]}
        results["checks"].append({"check": "compile-gate-off", "ok": True})

    if a.evidence:
        (a.evidence / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"PASS paged construction route gate: arms={len(results['arms'])} "
          f"checks={len(results['checks'])} plan_sha={off['plan_sha']} "
          f"digest={pub['digest']} cons_out={cons['bands_out']} "
          f"window={cons['window_credit_bytes']} work={cons['work_credit_bytes']} "
          f"output_digest={cons['output_digest']} page_loads={cons['page_loads']}")
    if tmp:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
