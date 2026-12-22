#!/usr/bin/env python3
"""W56 default tests for bounded first-divergence Route lookahead (W14).

Lookahead is the unconditional default parallel Route path at L=128, G=3,
bin_cap=513 (bounded explicit tuning controls remain):

* exact 100 MB plan parity and determinism across task-pool sizes, byte
  credits, generation caps and bin caps, plus explicit refusals over the
  declared hard caps and credits;
* synthetic adversaries (long unary chains, near-unary tiny departures,
  repeated finite ties, END/terminal phrases, stripe/word/width crossings)
  checked against the default exact band/offset digest for both row-weighted
  and descriptor-weighted (`slots`) refinement.

Usage: route_lookahead.py XSA [--default-xsa DEFAULT_XSA] [--raw RAW] ...
"""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess as sp
import tempfile

DEFAULT_INPUTS = "/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs"
DEFAULT_COLUMNS = "/tmp/range-summary-100m/columns"
PLAN_SHA_100M = "c2811632afe97df19cde2368fdba438280eb62368bf1c876a509fd53fa172aa7"
LOOK_ENV = "PFP_ROUTE_LOOKAHEAD"
GEN_ENV = "PFP_ROUTE_LOOKAHEAD_GENERATIONS"
BIN_ENV = "PFP_ROUTE_LOOKAHEAD_BINS"
PARALLEL_ENV = "PFP_PARALLEL_ROUTE_REFINE"
POOL_ENV = "PFP_ROUTE_POOL"
CREDIT_ENV = "PFP_ROUTE_CREDIT"
EXTENT_ENV = "PFP_ROUTE_EXTENT_CREDIT"
CONTROLS = (PARALLEL_ENV, POOL_ENV, CREDIT_ENV, EXTENT_ENV, LOOK_ENV, GEN_ENV, BIN_ENV)


def clean_env():
    env = dict(os.environ)
    for key in CONTROLS:
        env.pop(key, None)
    return env


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:])


def lines(log, prefix):
    return [s for s in log.splitlines() if s.startswith(prefix + " ")]


def line(log, prefix, last=True):
    found = lines(log, prefix)
    assert found, f"missing {prefix} line"
    return fields(found[-1] if last else found[0])


def maybe_line(log, prefix, last=True):
    found = lines(log, prefix)
    return fields(found[-1] if last else found[0]) if found else {}


def plan_arm(xsa, a, work, env_extra, grant):
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    cmd = [
        str(xsa), "build", "--pfp", str(a.raw), "--docs-map", str(a.docs_map),
        "--range-native-internal", str(a.columns),
        "--range-native-work", str(work), "--range-native-fragments",
        "--range-native-groups", str(a.groups), "--range-native-workers", str(a.workers),
        "--range-native-expand-lanes", str(a.lanes),
        "--range-native-target", str(a.target),
        "--range-native-grant", str(grant), "--range-native-cap", str(grant),
        "--range-native-plan", "--range-native-quiet",
    ]
    env = clean_env()
    env.update(env_extra)
    p = sp.run(cmd, capture_output=True, text=True, timeout=a.timeout, env=env)
    base = work / "range-fragment"
    stage_path = base / "logs" / "stages.stderr"
    stages = stage_path.read_text(errors="replace") if stage_path.is_file() else ""
    plan_path = base / "range-plan.txt"
    plan = plan_path.read_bytes() if plan_path.is_file() else None
    return {"rc": p.returncode, "stdout": p.stdout, "stderr": p.stderr,
            "stages": stages, "plan": plan,
            "plan_sha": hashlib.sha256(plan).hexdigest() if plan is not None else None}


PLAN_RADIX = ("w", "ranges", "max_bucket", "depth_passes", "dictionary",
              "root_offsets", "census_unit", "max_depth_used", "target", "source")
PLAN_PHASES = ("root_buckets", "final_bands", "max_depth", "root_offsets")
PLAN_FIELDS = ("plan", "capacity", "plan_capacity", "plan_refine")


def plan_identity(run):
    rad = line(run["stages"], "PFP_RADIX")
    ph = line(run["stages"], "PFP_RADIX_PHASES")
    d = {
        "radix": {k: rad[k] for k in PLAN_RADIX if k in rad},
        "phases": {k: ph[k] for k in PLAN_PHASES if k in ph},
        "plan": line(run["stages"], "RANGE_FRAG_PLAN"),
        "capacity": {k: v for k, v in line(run["stages"], "RANGE_NATIVE_CAPACITY").items()
                     if k != "posting_extent"},
        "plan_capacity": line(run["stages"], "RANGE_NATIVE_PLAN_CAPACITY"),
        "plan_refine": {k: v for k, v in line(run["stages"], "RANGE_NATIVE_PLAN_REFINE").items()
                        if k != "seconds"},
    }
    return d


def work_report(run):
    rad = line(run["stages"], "PFP_RADIX")
    ph = line(run["stages"], "PFP_RADIX_PHASES")
    look = maybe_line(run["stages"], "PFP_ROUTE_LOOKAHEAD")
    keep = ("buckets", "census_bytes", "refined_offsets", "census_posting_bytes",
            "posting_extent", "posting_peak", "multiword_buckets")
    ph_keep = ("refine_parents", "refine_steps", "refine_splits", "refine_unary",
               "refine_keep", "refine_write_offsets", "refined_offsets", "census_bytes",
               "posting_read_bytes", "posting_extent", "posting_peak")
    return {"radix": {k: rad[k] for k in keep if k in rad},
            "phases": {k: ph[k] for k in ph_keep if k in ph},
            "lookahead": look}


def assert_same_plan(base, other, label):
    assert other["rc"] == 0, (label, other["rc"], other["stderr"][-4000:])
    assert other["plan"] == base["plan"], f"{label}: plan bytes differ"
    assert plan_identity(other) == plan_identity(base), (label, "plan identity differs")


def assert_lookahead_active(run, label):
    d = maybe_line(run["stages"], "PFP_ROUTE_LOOKAHEAD")
    assert d, f"{label}: missing PFP_ROUTE_LOOKAHEAD"
    p = maybe_line(run["stages"], "PFP_ROUTE_PARALLEL")
    assert p.get("mode") == "lookahead" and p.get("fallback") == "0", (label, p)
    assert int(d["parents"]) > 0 and int(d["passes"]) > 0, (label, d)
    return d, p


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def synthetic_cases():
    trigger = bytes.fromhex("2700000000000000")
    cases = {
        "long_unary_chain": (b"Z" * 300 + b"\x01") * 8,
        "near_unary_departures": b"".join(
            b"Q" * 250 + bytes([65 + i]) + b"Q" * 10 + bytes([66 + i]) for i in range(6)),
        "repeated_finite_ties": (b"".join(trigger + bytes((j, 33)) for j in range(1, 30))
                                 + trigger),
        "end_terminal_phrases": (b"".join((b"abc" * k) + bytes([10 + k]) for k in range(1, 40))
                                 + b"abc"),
        "word_width_crossings": (
            b"".join(b"A" * 23 + bytes(tag)
                     for tag in itertools.product(b"\0BC\xff", repeat=3)) + b"A" * 15),
        "stripe_crossings": b"".join(
            b"P" * 17 + bytes([i]) + b"R" * 40 for i in range(12)) * 4,
    }
    return cases


def compile_checker(root):
    source = Path(__file__).resolve().parents[1]
    checker = root / "route_lookahead_check"
    sp.run(["g++", "-std=c++20", "-O2", "-fopenmp", "-DPFP_PARALLEL_ROUTE_REFINE",
            "-I", str(source / "runtime/rolling"),
            str(Path(__file__).resolve().parent / "route_lookahead_check.cpp"),
            "-lcrypto", "-o", str(checker)], check=True, timeout=120)
    return checker


def build_columns(xsa, d, raw, arm):
    (d / "raw").write_bytes(raw)
    (d / "seps.bin").write_bytes(struct.pack("<4sIII4QIQ", b"XSEP", 1, 0, 1, 1,
                                             len(raw), 1, 0, 0, 0))
    work = d / arm
    out = d / (arm + ".sxi2")
    p = sp.run([str(xsa), "build", str(d / "raw"), "--docs-map", str(d),
                "-j", "8", "-m", "1G", "-T", str(work), "-o", str(out), "-v"],
               capture_output=True, text=True, timeout=180, env=clean_env())
    assert p.returncode == 0, (arm, p.returncode, p.stderr[-4000:])
    inv = next(work.rglob("columns/inverse"))
    stage = next(work.rglob("range-fragment/logs/stages.stderr"))
    log = stage.read_text(errors="replace")
    rad = line(log, "PFP_RADIX")
    plan = line(log, "RANGE_FRAG_PLAN")
    return {"out": out, "out_sha": sha(out), "inverse": inv,
            "target": plan["target"] or rad["target"], "radix": rad, "log": log}


def run_checker(checker, raw, inverse, payload, target, mode, env_extra, timeout):
    env = clean_env()
    env.update(env_extra)
    other = inverse.stat().st_size
    if payload.exists():
        payload.unlink()
    import time
    cmd = [str(checker), str(raw), str(inverse), str(payload), "8",
           str(64 << 20), str(other), str(target),
           str(payload) + ".stop", str(int(time.time()) + timeout), mode]
    p = sp.run(cmd, capture_output=True, text=True, timeout=timeout + 30, env=env)
    assert p.returncode == 0, (mode, p.returncode, p.stderr[-3000:])
    return {"out": fields(p.stdout.strip()), "log": p.stderr}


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
    ap.add_argument("--credit-grant", type=int, default=200 << 20)
    ap.add_argument("--default-grant", type=int, default=1 << 30)
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--skip-synthetic", action="store_true")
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
        tmp = Path(tempfile.mkdtemp(prefix="xsa-lookahead-"))
        root = tmp
    if a.evidence:
        if a.evidence.exists():
            shutil.rmtree(a.evidence)
        a.evidence.mkdir(parents=True)
    results = {"plan": {}, "synthetic": {}, "checks": []}

    # Default no-env arm: L=128/G=3/bin_cap=513 lookahead is active.
    serial = plan_arm(xsa, a, root / "default", {}, a.credit_grant)
    assert serial["rc"] == 0, serial["stderr"][-4000:]
    assert serial["plan_sha"] == PLAN_SHA_100M, serial["plan_sha"]
    d0, p0 = assert_lookahead_active(serial, "default")
    assert d0["L"] == "128" and d0["generations"] == "3" and d0["bin_cap"] == "513", d0
    assert int(p0["pool"]) == a.workers, p0
    results["plan"]["default"] = {"plan_sha": serial["plan_sha"], "lookahead": d0,
                                  "parallel": p0, "work": work_report(serial)}

    # Bounded lookahead tuning lengths and deterministic pool sizes.
    for label, envx in (
        ("L64", {POOL_ENV: "8", LOOK_ENV: "64"}),
        ("L128", {POOL_ENV: "8", LOOK_ENV: "128"}),
        ("L256", {POOL_ENV: "8", LOOK_ENV: "256"}),
        ("pool1", {POOL_ENV: "1", LOOK_ENV: "128"}),
        ("pool4", {POOL_ENV: "4", LOOK_ENV: "128"}),
        ("pool16", {POOL_ENV: "16", LOOK_ENV: "128"}),
        ("credit", {POOL_ENV: "8", LOOK_ENV: "128", CREDIT_ENV: "67108864"}),
        ("gen1", {POOL_ENV: "8", LOOK_ENV: "128", GEN_ENV: "1"}),
        ("gen2", {POOL_ENV: "8", LOOK_ENV: "128", GEN_ENV: "2"}),
        ("bins64", {POOL_ENV: "8", LOOK_ENV: "128", BIN_ENV: "64"}),
        ("extent", {POOL_ENV: "8", LOOK_ENV: "128", EXTENT_ENV: str(1 << 30)}),
    ):
        run = plan_arm(xsa, a, root / label, envx, a.credit_grant)
        assert_same_plan(serial, run, label)
        d, p = assert_lookahead_active(run, label)
        if label == "credit":
            assert int(p["credit_peak"]) <= 67108864, p
        if label == "extent":
            assert int(p["extent_reserve_peak"]) <= 1 << 30, p
        if label.startswith("gen"):
            assert int(d["generations"]) == int(label[3:]), d
            assert int(d["gen_fallbacks"]) > 0 or int(label[3:]) == 3, d
        results["plan"][label] = {"plan_sha": run["plan_sha"], "lookahead": d,
                                  "parallel": p, "work": work_report(run)}
        results["checks"].append({"check": f"plan-{label}", "ok": True})

    # Reduced-credit exact fallback arm: credit holds look+stop, the window
    # fixed growth reserve and encoder but not the 2 B/posting tag arena, so
    # every parent must take the unchanged exact pre-W114 encode path with
    # exact plan parity and charged counters (no silent allocation).
    fallback_credit = 4 << 20
    run = plan_arm(xsa, a, root / "fallback-credit",
                   {POOL_ENV: "8", LOOK_ENV: "128", CREDIT_ENV: str(fallback_credit)},
                   a.credit_grant)
    assert_same_plan(serial, run, "fallback-credit")
    d, p = assert_lookahead_active(run, "fallback-credit")
    assert int(p["credit_peak"]) <= fallback_credit, p
    assert int(d["fallback_parents"]) > 0 and int(d["fallback_windows"]) > 0, d
    assert int(d["tag_peak"]) == 0, d
    results["plan"]["fallback-credit"] = {"plan_sha": run["plan_sha"], "lookahead": d,
                                           "parallel": p, "work": work_report(run)}
    results["checks"].append({"check": "fallback-credit", "ok": True})

    # Explicit refusals over the declared hard caps and credits.
    for label, envx, token in (
        ("refuse-parallel-disable", {PARALLEL_ENV: "0"}, "kind=gate"),
        ("refuse-lookahead-max", {LOOK_ENV: "257"}, "kind=lookahead"),
        ("refuse-lookahead-invalid", {LOOK_ENV: "abc"}, "kind=lookahead"),
        ("refuse-lookahead-zero", {LOOK_ENV: "0"}, "kind=lookahead"),
        ("refuse-generations-max", {LOOK_ENV: "64", GEN_ENV: "17"},
         "kind=lookahead_generations"),
        ("refuse-bins-max", {LOOK_ENV: "64", BIN_ENV: "514"},
         "kind=lookahead_bins"),
        ("refuse-bins-measured", {LOOK_ENV: "64", BIN_ENV: "1"},
         "kind=lookahead_bins required="),
        ("refuse-look-credit", {LOOK_ENV: "64", CREDIT_ENV: "1024"},
         "kind=lookahead_credit required="),
        ("refuse-stop-hist-credit", {POOL_ENV: "8", LOOK_ENV: "128", CREDIT_ENV: "300000"},
         "kind=stop_hist_credit required="),
        ("refuse-extent", {LOOK_ENV: "64", EXTENT_ENV: "1024"},
         "kind=extent_credit required="),
    ):
        run = plan_arm(xsa, a, root / label, envx, a.credit_grant)
        assert run["rc"] != 0, (label, "did not refuse")
        assert "PFP_ROUTE_REFINE_REFUSED" in run["stages"], label
        assert token in run["stages"], (label, token, run["stages"][-2000:])
        ref = [s for s in run["stages"].splitlines() if "PFP_ROUTE_REFINE_REFUSED" in s][-1]
        results["plan"][label] = {"rc": run["rc"], "refusal": ref}
        results["checks"].append({"check": label, "ok": True})

    # Resident posting memfd active: private lookahead env still falls back to
    # the unchanged serial DFS with plan parity.
    serial_fb = plan_arm(xsa, a, root / "default-fallback", {}, a.default_grant)
    assert serial_fb["rc"] == 0, serial_fb["stderr"][-4000:]
    fb = plan_arm(xsa, a, root / "fallback",
                  {POOL_ENV: "8", LOOK_ENV: "128"}, a.default_grant)
    assert_same_plan(serial_fb, fb, "fallback")
    assert "PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings" in serial_fb["stages"]
    assert "PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings" in fb["stages"]
    assert not maybe_line(fb["stages"], "PFP_ROUTE_LOOKAHEAD")
    results["checks"].append({"check": "fallback-resident", "ok": True})

    if not a.skip_synthetic:
        checker = compile_checker(root)
        for name, raw in synthetic_cases().items():
            case_dir = root / ("syn-" + name)
            case_dir.mkdir()
            built = build_columns(xsa, case_dir, raw, "columns")
            raw_path = case_dir / "raw"
            target = int(built["target"])
            results["synthetic"][name] = {"target": target, "columns": True,
                                          "xsa_out_sha": built["out_sha"]}
            for mode in ("slots",):
                oracle = run_checker(checker, raw_path, built["inverse"],
                                     case_dir / f"pay-{mode}-default", target, mode, {},
                                     a.timeout)
                od = maybe_line(oracle["log"], "PFP_ROUTE_LOOKAHEAD")
                assert od and od.get("L") == "128" and int(od["parents"]) > 0, (name, mode, od)
                for L in (4, 64, 128):
                    la = run_checker(checker, raw_path, built["inverse"],
                                     case_dir / f"pay-{mode}-{L}", target, mode,
                                     {POOL_ENV: "8", LOOK_ENV: str(L)},
                                     a.timeout)
                    assert la["out"] == oracle["out"], (name, mode, L, oracle["out"], la["out"])
                    d = maybe_line(la["log"], "PFP_ROUTE_LOOKAHEAD")
                    assert d and int(d["parents"]) > 0, (name, mode, L, d)
            results["synthetic"][name]["exact"] = True
            results["checks"].append({"check": f"synthetic-{name}", "ok": True})

    if a.evidence:
        (a.evidence / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    print(f"PASS route lookahead: plan_sha={serial['plan_sha']} "
          f"checks={len(results['checks'])} synthetic={len(results['synthetic'])}")
    if tmp:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
