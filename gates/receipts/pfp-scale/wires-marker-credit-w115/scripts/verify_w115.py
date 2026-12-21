#!/usr/bin/env python3
"""W115 bounded 1-bit key-group marker receipt verification.

Checks the ordinary-default 100 MB / 1 GB / 10 GB base-vs-candidate pins,
artifact parity, W62/guard/unit/journal gates, grid counter parity, marker
credit/refusal evidence and cargo baseline parity.  No private flags/env.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
W = Path("/mnt/nvme1n1/erikg/w115")
PINS = {
    "100m": "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
    "1g": "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b",
    "10g": "5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7",
}
SIZES = {"100m": 91598584, "1g": 846903896, "10g": 7780454408}
TIMING_KEYS = {
    "grid_cpu_s", "cert_cpu_s", "order_s", "expand_s", "wall_s", "tile_plan_s",
    "scan_wall_sum", "emit_wall_sum", "sink_s", "proc_cpu_s", "child_cpu_s",
    "total_cpu_s", "avg_cores", "lane_occupancy", "overlap_s",
    "first_emit_start_s", "last_scan_end_s", "last_emit_end_s",
    "replay_expand_s", "order_pass_s",
}

checks = []


def ok(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    if not cond:
        print("FAIL", name, detail)


def fields(line):
    return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)


def find_rf(d):
    rf = d / "range-fragment"
    if rf.is_dir():
        return rf
    for cand in d.glob("scratch/.xsa-pfp-*/range-fragment-work/range-fragment"):
        return cand
    return None


def stage_lines(rf, d=None):
    out = []
    for p in ([rf / "logs" / "stages.stderr"] if rf else []) + ([d / "stages.stderr"] if d else []):
        if p.exists():
            out += p.read_text(errors="replace").splitlines()
    return out


def pref(lines, prefix):
    return [fields(l) for l in lines if l.startswith(prefix + " ")]


def single(lines, prefix):
    xs = pref(lines, prefix)
    return xs[0] if len(xs) == 1 else (xs[0] if xs else None)


for fam in ("100m", "1g", "10g"):
    for side in ("base", "cand"):
        d = W / f"{side}-{fam}"
        ok(f"{side}-{fam}-exists", d.is_dir(), str(d))
        if (d / "rc.txt").exists():
            ok(f"{side}-{fam}-rc", (d / "rc.txt").read_text().strip() == "rc=0")
        sha = (d / "index.sha256").read_text().split()[0] if (d / "index.sha256").exists() else ""
        ok(f"{side}-{fam}-pin", sha == PINS[fam], sha)
        if (d / "index-size.txt").exists():
            ok(f"{side}-{fam}-size", int((d / "index-size.txt").read_text()) == SIZES[fam])
        if (d / "cmp-rc.txt").exists():
            ok(f"{side}-{fam}-cmp", (d / "cmp-rc.txt").read_text().strip() == "0")
    rb, rc = find_rf(W / f"base-{fam}"), find_rf(W / f"cand-{fam}")
    if rb and rc:
        lb, lc = stage_lines(rb, W / f"base-{fam}"), stage_lines(rc, W / f"cand-{fam}")
        gb, gc = single(lb, "ONE_EXPANSION_GRID"), single(lc, "ONE_EXPANSION_GRID")
        ok(f"{fam}-grid-present", bool(gb and gc))
        if gb and gc:
            diffs = [(k, gb.get(k), gc.get(k)) for k in sorted(set(gb) | set(gc))
                     if k not in TIMING_KEYS and gb.get(k) != gc.get(k)]
            ok(f"{fam}-grid-counter-parity", not diffs, str(diffs[:6]))
        mk = pref(lc, "KEY_GROUP_MARKER")
        ok(f"{fam}-marker-report", any(m.get("tag") == "wires_run" for m in mk), str(mk[:1]))
        if mk:
            m = [x for x in mk if x.get("tag") == "wires_run"][-1]
            ok(f"{fam}-marker-cap-lane", m.get("cap_per_lane_bytes") == "2763107", m)
            ok(f"{fam}-marker-cap-pool", m.get("cap_pool_bytes") == "707355168", m)
            ok(f"{fam}-marker-bits", m.get("bits_per_slot") == "1", m)
            ok(f"{fam}-marker-peak-le-cap", int(m.get("peak_bytes", "0")) <= 707355168, m)
            ok(f"{fam}-marker-groups", int(m.get("marker_groups", "0")) > 0, m)
        ok(f"{fam}-no-marker-refusal", "KEY_GROUP_MARKER_REFUSED" not in "\n".join(lc))

# 1 GB job-pipeline proxy arm
for side in ("base", "cand"):
    d = W / f"{side}-wires-1g"
    ok(f"{side}-wires-1g-rc", (d / "rc.txt").exists() and (d / "rc.txt").read_text().strip() == "rc=0",
       str(d))
    rf = d / "range-fragment"
    ok(f"{side}-wires-1g-pin", (rf / "index").exists() and
       __import__("hashlib").sha256((rf / "index").read_bytes()).hexdigest() == PINS["1g"])
    lines = stage_lines(rf, d)
    ok(f"{side}-wires-1g-jobpipeline", bool(single(lines, "RANGE_FRAG_JOB_PIPELINE")))
    ok(f"{side}-wires-1g-overlap", bool(single(lines, "RANGE_FRAG_OVERLAP_PHASES")))
rb, rc = W / "base-wires-1g" / "range-fragment", W / "cand-wires-1g" / "range-fragment"
lb, lc = stage_lines(rb), stage_lines(rc)
gb, gc = single(lb, "ONE_EXPANSION_GRID"), single(lc, "ONE_EXPANSION_GRID")
if gb and gc:
    diffs = [(k, gb.get(k), gc.get(k)) for k in sorted(set(gb) | set(gc))
             if k not in TIMING_KEYS and gb.get(k) != gc.get(k)]
    ok("wires-1g-grid-counter-parity", not diffs, str(diffs[:6]))
jc = single(lc, "RANGE_FRAG_JOB_PIPELINE")
ok("wires-1g-marker-pool-bytes", jc and jc.get("key_group_marker_pool_bytes") ==
   str(38580064), str(jc and jc.get("key_group_marker_pool_bytes")))
ok("wires-1g-marker-peak-le-cap",
   jc and 0 < int(jc.get("key_group_marker_peak_bytes", "0")) <= 707355168)
ok("wires-1g-no-marker-refusal", "KEY_GROUP_MARKER_REFUSED" not in "\n".join(lc))

# artifact parity logs
parities = {"default-100m": (84, 16), "default-1g": (714, 142),
            "default-10g": (2564, 512), "wires-1g": (2564, 512)}
for name, (want, ranges) in parities.items():
    p = ROOT / "logs" / f"artifact-parity-{name}.log"
    if not p.exists():
        ok(f"parity-{name}-present", False, str(p))
        continue
    txt = p.read_text()
    m = re.search(r"compared=(\d+) mismatches=(\d+)", txt)
    ok(f"parity-{name}", m and int(m.group(1)) == want and int(m.group(2)) == 0, txt.strip())

gates = ROOT / "logs" / "gates"
gate_tokens = {
    "guard.log": "DEFAULT_FAST_STACK_GUARD_PASS",
    "selftest.log": "BOUNDARY_SELFTEST_PASS",
    "w49-unit.log": "WIRES_RUN_TEST_PASS",
    "one-expansion-test.log": "ONE_EXPANSION_TEST_PASS",
    "marker-test.log": "KEY_GROUP_MARKER_TEST_PASS",
    "w62-gate-1g-pipe256.log": "SINGLE_ORDER_PHASE_W62_GATE_PASS",
    "range-fragment-journal.log": "PASS range-fragment journal: exact=ee8d83b1",
}
for fname, token in gate_tokens.items():
    p = gates / fname
    txt = p.read_text() if p.exists() else ""
    ok(f"gate-{fname}", token in txt, txt.strip()[-200:])
w62 = (gates / "w62-gate-1g-pipe256.log").read_text() if (gates / "w62-gate-1g-pipe256.log").exists() else ""
ok("w62-baseline-identical", "baseline_artifacts=identical" in w62)
ct = (gates / "cargo-test.log").read_text() if (gates / "cargo-test.log").exists() else ""
ok("cargo-same5", "5 failed" in ct and ("passed; 5 failed" in ct or "5 failed;" in ct),
   ct.strip().splitlines()[-1] if ct.strip() else "")
for rname, token in (("refuse-pool-slots.log", "KEY_GROUP_MARKER_REFUSED term=pool_slots"),
                     ("refuse-whole-pool.log", "KEY_GROUP_MARKER_REFUSED term=whole_pool_bytes")):
    p = gates / rname
    txt = p.read_text() if p.exists() else ""
    ok(f"refusal-{rname}", token in txt and "exit=75" in txt, txt.strip())

ok("metrics", (ROOT / "metrics" / "metrics.json").exists())
ident = ROOT / "identity"
for f in ("xsa-base.sha256", "xsa-cand.sha256", "build-base.log", "build-cand.log"):
    ok(f"identity-{f}", (ident / f).exists() and (ident / f).stat().st_size > 0)

bad = [c for c in checks if not c[1]]
print(f"W115_RECEIPT_VERIFY checks={len(checks)} failures={len(bad)}")
if bad:
    for n, _, d in bad:
        print("  FAILED", n, d)
sys.exit(1 if bad else 0)
