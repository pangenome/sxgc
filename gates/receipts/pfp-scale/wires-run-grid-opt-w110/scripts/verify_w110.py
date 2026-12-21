#!/usr/bin/env python3
"""Verify the W110 Wires+Run GridAccum/seam/sink/occupancy receipt."""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = {
    "100m": "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
    "1g": "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b",
    "10g": "5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7",
}
SIZES = {"100m": 91598584, "1g": 846903896, "10g": 7780454408}
W = Path("/mnt/nvme1n1/erikg/w110")
checks = []
def ok(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    if not cond:
        print("FAIL", name, detail)

def grid_fields(d):
    p = d / "range-fragment" / "logs" / "stages.stderr"
    if not p.exists():
        for cand in d.glob("scratch/.xsa-pfp-*/range-fragment-work/range-fragment/logs/stages.stderr"):
            p = cand
            break
    if not p.exists():
        return {}
    for line in p.read_text(errors="replace").splitlines():
        if line.startswith("ONE_EXPANSION_GRID "):
            return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)
    return {}

EXCLUDE = {"grid_cpu_s", "cert_ops", "cert_bytes", "cert_cpu_s", "run_position_reads",
           "run_prev_lcp_calls", "sweep_witness_raises", "run_seam_slot_cached", "span",
           "run_lce_calls", "cache_verify", "cache_verify_probes", "cache_verify_mismatches",
           "position_reads", "sampled_tail_position_reads"}

for fam in ("100m", "1g", "10g"):
    for side in ("base", "cand"):
        d = W / f"{side}-{fam}"
        t = (d / "time.txt").read_text() if (d / "time.txt").exists() else ""
        m = re.search(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([\d:.]+)", t)
        ok(f"{side}-{fam}-ran", bool(m), str(d))
        if (d / "index.sha256").exists():
            sha = (d / "index.sha256").read_text().split()[0]
            ok(f"{side}-{fam}-pin", sha == PINS[fam], sha)
        if (d / "index-size.txt").exists():
            ok(f"{side}-{fam}-size", int((d / "index-size.txt").read_text()) == SIZES[fam])
        if (d / "cmp-rc.txt").exists():
            ok(f"{side}-{fam}-cmp", (d / "cmp-rc.txt").read_text().strip() == "0")
    gb, gc = grid_fields(W / f"base-{fam}"), grid_fields(W / f"cand-{fam}")
    if gb and gc:
        ok(f"{fam}-grid-present", True)
        diffs = []
        for k in sorted(set(gb) | set(gc)):
            if k in EXCLUDE:
                continue
            if gb.get(k) != gc.get(k):
                diffs.append((k, gb.get(k), gc.get(k)))
        ok(f"{fam}-grid-semantic-identical", not diffs, str(diffs[:6]))

for tag in ("wires-1g-2",):
    for side in ("base", "cand"):
        sid = side + "-" + tag
        d = W / sid
        ok(f"{sid}-ran", (d / "rc.txt").exists() and (d / "rc.txt").read_text().strip() == "rc=0", str(d))
        p = d / "range-fragment" / "logs" / "stages.stderr"
        if p.exists():
            txt = p.read_text(errors="replace")
            ok(f"{sid}-jobpipeline", "RANGE_FRAG_JOB_PIPELINE" in txt)
            ok(f"{sid}-overlap", "RANGE_FRAG_OVERLAP_PHASES" in txt)

for f in sorted((ROOT / "logs").glob("artifact-parity-*.log")):
    txt = f.read_text()
    m = re.search(r"compared=(\d+) mismatches=(\d+)", txt)
    ok(f"parity-{f.stem}", m and int(m.group(2)) == 0 and int(m.group(1)) > 0, txt.strip())

gates = ROOT / "logs" / "gates"
if (gates / "guard.log").exists():
    ok("guard", "DEFAULT_FAST_STACK_GUARD_PASS" in (gates / "guard.log").read_text())
if (gates / "selftest.log").exists():
    ok("selftest", "BOUNDARY_SELFTEST_PASS" in (gates / "selftest.log").read_text())
if (gates / "w49-unit.log").exists():
    ok("w49", "WIRES_RUN_TEST_PASS" in (gates / "w49-unit.log").read_text())
if (gates / "one-expansion-test.log").exists():
    ok("one-expansion", "ONE_EXPANSION_TEST_PASS" in (gates / "one-expansion-test.log").read_text())
if (gates / "w62-gate-1g-pipe256.log").exists():
    w62 = (gates / "w62-gate-1g-pipe256.log").read_text()
    ok("w62", "SINGLE_ORDER_PHASE_W62_GATE_PASS" in w62 and
       "baseline_artifacts=identical" in w62, w62.strip()[-300:])
if (gates / "range-fragment-journal.log").exists():
    ok("journal", "PASS range-fragment journal: exact=ee8d83b1" in
       (gates / "range-fragment-journal.log").read_text())
if (gates / "cargo-test.log").exists():
    ct = (gates / "cargo-test.log").read_text()
    ok("cargo-same5", "5 failed" in ct and ("passed; 5 failed" in ct or "5 failed;" in ct),
       ct.strip().splitlines()[-1] if ct.strip() else "")
ok("metrics", (ROOT / "metrics" / "metrics.json").exists())

bad = [c for c in checks if not c[1]]
print(f"W110_RECEIPT_VERIFY checks={len(checks)} failures={len(bad)}")
sys.exit(1 if bad else 0)
