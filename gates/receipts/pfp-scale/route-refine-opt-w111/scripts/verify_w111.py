#!/usr/bin/env python3
"""W111 receipt verification: exact pins/plans/artifacts, gates, units, cargo same-5."""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PINS = {
 "100m": ("ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c", 91598584, "84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2"),
 "1g": ("5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b", 846903896, "2cafff0fb902cac74e8c72f444650a99aed8c1bc3c37ad960f64c6146a0877f8"),
 "10g": ("5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7", 7780454408, "a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd"),
}
GATE_PASS = {
 "route_lookahead.log": "PASS route lookahead",
 "parallel_route_refine.log": "PASS parallel route refine gate",
 "wide_lane_accounting_gate.log": "PASS wide lane accounting gate",
 "paged_parallel_construction_gate.log": "PASS paged parallel construction gate",
 "paged_construction_route_gate.log": "PASS paged construction route gate",
 "paged_route_directory_gate.log": "PASS paged route directory gate",
 "paged_capacity_arm_gate.log": "PASS paged capacity arm gate",
 "default_fast_stack_guard.log": "DEFAULT_FAST_STACK_GUARD_PASS",
}
UNIT_PASS = {
 "unit-route-read-staging.log": "ROUTE_STAGING_TEST_PASS",
 "unit-wide-lane.log": "WIDE_LANE_TEST_PASS",
 "unit-paged-parallel.log": "PAGED_PARALLEL_TEST_PASS",
 "unit-paged-construction.log": "PAGED_CONSTRUCTION_TEST_PASS",
 "unit-paged-directory.log": "PAGED_ROUTE_DIRECTORY_TEST_PASS",
}
checks = []
def ok(name, cond, detail=""):
    checks.append((name, bool(cond), detail))

m = json.loads((ROOT/"metrics"/"metrics.json").read_text())
ok("metrics-present", True)
for fam, (pin, size, plan) in PINS.items():
    for side in ("base", "cand"):
        d = ROOT/"logs"/"default"/f"{side}-{fam}"
        sha = d.joinpath("index.sha256").read_text().split()[0]
        sz = int(d.joinpath("index-size.txt").read_text())
        psha = d.joinpath("plan.sha256").read_text().split()[0]
        crc = d.joinpath("cmp-rc.txt").read_text().strip()
        ok(f"{side}-{fam}-pin", sha == pin and sz == size, f"{sha[:16]}/{sz}")
        ok(f"{side}-{fam}-plan", psha == plan, psha[:16])
        ok(f"{side}-{fam}-cmp", crc == "0", crc)
        ok(f"{side}-{fam}-rc", d.joinpath("rc.txt").read_text().strip() == "rc=0")
    b, c = m["pins"][fam]["base"], m["pins"][fam]["cand"]
    ok(f"{fam}-plan-identical", b["plan_sha256"] == c["plan_sha256"])
    ok(f"{fam}-ranges-identical", b["ranges_sha256"] == c["ranges_sha256"])
    ok(f"{fam}-trailer-identical", b["trailer_sha256"] == c["trailer_sha256"])
    # geometry/credit counters must be identical base vs cand
    for key in ("PFP_ROUTE_PARALLEL", "PFP_ROUTE_OCCUPANCY"):
        bf, cf = b["route"].get(key, {}), c["route"].get(key, {})
        for k in ("credit_peak", "windows", "splits", "jobs", "refine_encode_batches", "refine_decode_chunk_tasks"):
            if k in bf and k in cf:
                ok(f"{fam}-{k}-identical", bf[k] == cf[k], f"{bf[k]} vs {cf[k]}")
for fam in PINS:
    par = m["artifact_parity"].get(fam, [])
    ok(f"{fam}-artifact-parity", bool(par) and all(x["identical"] and x["files_base"] == x["files_cand"] for x in par), str(par)[:120])
for f, tok in GATE_PASS.items():
    p = ROOT/"logs"/"gates"/f
    ok(f"gate-{f}", p.exists() and tok in p.read_text(errors="replace"), p.read_text(errors="replace").strip().splitlines()[-1][:120] if p.exists() else "missing")
for f, tok in UNIT_PASS.items():
    p = ROOT/"logs"/"units"/f
    ok(f"unit-{f}", p.exists() and tok in p.read_text(errors="replace"), p.read_text(errors="replace").strip().splitlines()[-1][:120] if p.exists() else "missing")
ct = (ROOT/"logs"/"units"/"cargo-test.log").read_text(errors="replace")
ok("cargo-same-5-failures", "145 passed; 5 failed; 2 ignored" in ct)
for n in ("build_pfp::forward::tests::forward_dense_starts_giant_and_end",
          "chain::tests::finish_as_gb_parses_and_defaults",
          "chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias",
          "chain::tests::wit_ram_over_the_memory_cap_is_refused",
          "qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2"):
    ok(f"baseline-failure-{n.split('::')[-1]}", n in ct)
# paired plans exact
for group in ("1g_pinned_40cpu", "10g_256cpu"):
    rows = m["plan_pairs"][group]
    plans = sorted(set(r["plan_sha256"] for r in rows))
    ok(f"plan-pairs-{group}-exact", len(plans) == 1 and plans[0] in (PINS["1g"][2], PINS["10g"][2]), str(plans))

bad = [c for c in checks if not c[1]]
for name, good, detail in checks:
    if not good: print(f"FAIL {name}: {detail}")
print(f"W111_VERIFY checks={len(checks)} failures={len(bad)}")
sys.exit(1 if bad else 0)
