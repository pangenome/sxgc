#!/usr/bin/env python3
"""Verify the W105 receipt's deterministic evidence and exact pins."""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
PINS = {
    "100m": "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
    "1g": "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b",
    "10g": "5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7",
}
SIZES = {"100m": 91598584, "1g": 846903896, "10g": 7780454408}
checks = []
def ok(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    if not cond:
        print(f"FAIL {name} {detail}")

for fam in ("100m", "1g", "10g"):
    for side in ("base", "cand"):
        d = LOGS / f"{side}-default-{fam}"
        sha = (d / "index.sha256").read_text().split()[0]
        size = int((d / "index-size.txt").read_text().strip())
        cmp_rc = int((d / "cmp-rc.txt").read_text().strip())
        ok(f"default-{fam}-{side}-pin", sha == PINS[fam], sha)
        ok(f"default-{fam}-{side}-size", size == SIZES[fam], str(size))
        ok(f"default-{fam}-{side}-cmp", cmp_rc == 0, str(cmp_rc))

for f in sorted(LOGS.glob("artifact-parity-*.log")):
    txt = f.read_text()
    m = re.search(r"mismatches=(\d+)", txt)
    ok(f"parity-{f.stem}", m and int(m.group(1)) == 0, txt.strip())

for f in sorted(LOGS.glob("w62-gate-*.log")):
    txt = f.read_text()
    ok(f"w62-{f.stem}", "SINGLE_ORDER_PHASE_W62_GATE_PASS" in txt and
       ("baseline_artifacts=identical" in txt or "verify-wires" in f.name), txt.strip())
ok("verify-wires", "VERIFY_WIRES_EXACT=1" in
   (LOGS / "cand-full-100m-verify" / "stages.stderr").read_text())
journal = (LOGS / "range-fragment-journal.log").read_text()
ok("journal-100m", "PASS range-fragment journal: exact=ee8d83b1" in journal)
ok("journal-1g", "PASS range-fragment journal: exact=5aa10bac" in journal)
ok("guard", "DEFAULT_FAST_STACK_GUARD_PASS" in (LOGS / "guard.log").read_text())
ok("selftest", "BOUNDARY_SELFTEST_PASS" in (LOGS / "selftest.log").read_text())
ok("w49-unit", "WIRES_RUN_TEST_PASS" in (LOGS / "w49-unit.log").read_text())
ok("one-expansion-test", "ONE_EXPANSION_TEST_PASS" in (LOGS / "one-expansion-test.log").read_text())
metrics = json.loads((ROOT / "metrics" / "metrics.json").read_text())
for fam in ("full-100m-pipe16", "full-1g-pipe160", "full-1g-pipe256"):
    r = metrics["pairs"][fam]["ratios"]
    ok(f"{fam}-stream-win", r["stream_wall"] is not None and r["stream_wall"] < 0.95, str(r["stream_wall"]))
    ok(f"{fam}-cpu-win", r["total_cpu"] is not None and r["total_cpu"] < 0.90, str(r["total_cpu"]))
r10 = metrics["pairs"]["default-10g"]["ratios"]
ok("10g-wall-win", r10["elapsed"] < 0.99, str(r10["elapsed"]))
ok("10g-cpu-win", r10["total_cpu_user_sys"] < 0.90, str(r10["total_cpu_user_sys"]))

bad = [c for c in checks if not c[1]]
print(f"W105_RECEIPT_VERIFY checks={len(checks)} failures={len(bad)}")
sys.exit(1 if bad else 0)
